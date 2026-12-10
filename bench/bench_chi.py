# -*- coding: utf-8 -*-
"""卡方拟合优度验收基准（mini-perf-lab2 专题）。

验收条目（对应任务卡，全部为硬判据，任一失败退出码 1）：
  1. O 与 E 逐桶相等时统计量为 0（精确 +0.0）；
  2. E==0 的桶被跳过，不出现 inf/NaN；
  3. 统计量非负；
  4. 桶数 10..1000 时前两条都成立；
  5. 单次计算不超过 80 微秒（三档口径：C 内核常驻缓冲、绑定零拷贝、
     端到端 list 整批封送）。

数据来源按服务端口径：计数表里的观测与期望按桶记成 int 数组。
验收结果与一批示例统计量落 sqlite（bench/chi_bench.db）：
  * chi_batch   —— 每次计时的阶段/桶数/耗时/预算/达标；
  * chi_stat    —— 头条批次（k=32）的逐桶 O/E/贡献，供货架页面取数；
  * chi_concl   —— 头条批次的统计量、自由度、结论。
bench/report.py 与 bench/api_server.py 从该库读 JSON，前端按页面看结论。

用法：python3 bench/bench_chi.py [--no-db]
退出码 0 = 全部硬指标达标。
"""
import array
import ctypes
import math
import os
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(HERE, "chi_bench.db")

BINS = [10, 16, 32, 50, 100, 200, 500, 1000]
BUDGET_US = 80.0          # 单次计算硬上界（任务卡第 5 条）
HEAD_K = 32               # 头条批次桶数（落统计表、前端展示）
SEED = 20261211


# ---------------- 数据 ----------------

def make_counts(k, seed=SEED):
    """服务端计数表形状：期望每桶按总量均摊，观测带小幅偏差，部分桶允许为 0。

    返回 (obs, exp)。用确定性生成器，两个分支（正态偏差 / 有零桶）都覆盖。
    """
    rng = _lcg(seed)
    total = 3000 + (k * 37) % 500           # 每个用例的总计数
    exp = [total // k + (1 if i < total % k else 0) for i in range(k)]
    obs = []
    for i in range(k):
        d = int(_uniform(rng) * 0.2 * exp[i]) - int(0.1 * exp[i])
        obs.append(max(0, exp[i] + d))
    return obs, exp


def make_zero_bins(k, seed=SEED):
    """带 0 期望的边界形状：每第 7 个桶期望为 0，观测也选 0/非 0 两种。"""
    rng = _lcg(seed)
    exp = [0 if i % 7 == 0 else 1 + (i * 13) % 97 for i in range(k)]
    obs = [0 if i % 7 == 0 else (1 + (i * 17) % 97) for i in range(k)]
    _ = rng
    return obs, exp


def _lcg(seed):
    s = seed & 0xFFFFFFFF

    def nxt():
        nonlocal s
        s = (s * 1103515245 + 12345) & 0xFFFFFFFF
        return s
    return nxt


def _uniform(nxt):
    return nxt() / 4294967296.0


def ref_chi(obs, exp):
    return math.fsum((o - e) ** 2 / e for o, e in zip(obs, exp) if e > 0)


# ---------------- 计时 ----------------

def best_us(fn, reps):
    for _ in range(5):
        fn()
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        dt = time.perf_counter_ns() - t0
        if dt < best:
            best = dt
    return best / 1000.0


def reps_for(k):
    return 501 if k <= 100 else (201 if k <= 500 else 101)


def c_resident(obs, exp):
    """C 内核直调：缓冲区常驻，只计 p2_chi_square 一次（含 ctypes 派发）。"""
    o = array.array("i", obs)
    e = array.array("i", exp)
    k = len(o)
    ov = (ctypes.c_int * k).from_buffer(o)
    ev = (ctypes.c_int * k).from_buffer(e)
    lib = perf2._LIB.p2_chi_square
    return lambda: lib(ov, ev, k)


def summary():
    rows = []
    print("%11s | %10s | %10s | %10s | %8s | 达标" % (
        "桶数 k", "C 内核(us)", "零拷贝(us)", "端到端(us)", "预算(us)"))
    print("-" * 78)
    for k in BINS:
        obs, exp = make_counts(k)
        t_c = best_us(c_resident(obs, exp), reps_for(k))
        t_zc = best_us(lambda: perf2.chi_square(
            array.array("i", obs), array.array("i", exp)), reps_for(k))
        t_e2e = best_us(lambda: perf2.chi_square(obs, exp), reps_for(k))
        ok = max(t_c, t_zc, t_e2e) <= BUDGET_US
        rows.append(dict(k=k, c_us=t_c, zero_copy_us=t_zc, e2e_us=t_e2e,
                         budget_us=BUDGET_US, ok=ok))
        print("%11d | %10.2f | %10.2f | %10.2f | %8.0f | %s" % (
            k, t_c, t_zc, t_e2e, BUDGET_US, "是" if ok else "否"))
    return rows


# ---------------- 落库 --------------

def write_db(rows, head_obs, head_exp, head_stat, head_concl):
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS chi_batch (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER NOT NULL,
                ts TEXT NOT NULL, algo TEXT NOT NULL, k INTEGER NOT NULL,
                stage TEXT NOT NULL, seconds REAL NOT NULL,
                budget_seconds REAL NOT NULL, ok INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS chi_stat (
                batch_id INTEGER NOT NULL, idx INTEGER NOT NULL,
                obs INTEGER NOT NULL, exp INTEGER NOT NULL, contrib REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS chi_concl (
                batch_id INTEGER PRIMARY KEY, stat REAL NOT NULL,
                df INTEGER NOT NULL, skipped INTEGER NOT NULL,
                note TEXT NOT NULL);
        """)
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        row = conn.execute("SELECT MAX(batch_id) FROM chi_batch").fetchone()
        batch_id = (row[0] or 0) + 1
        for r in rows:
            for stage, sec in (("c_kernel", r["c_us"]), ("zero_copy", r["zero_copy_us"]),
                               ("e2e_list", r["e2e_us"])):
                conn.execute(
                    "INSERT INTO chi_batch(batch_id,ts,algo,k,stage,seconds,budget_seconds,ok)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (batch_id, ts, "chi_square", r["k"], stage, sec * 1e-6,
                     r["budget_us"] * 1e-6, int(r["ok"])))
        contrib = [((o - e) ** 2 / e) if e > 0 else 0.0 for o, e in zip(head_obs, head_exp)]
        conn.executemany("INSERT INTO chi_stat(batch_id,idx,obs,exp,contrib) VALUES(?,?,?,?,?)",
                         [(batch_id, i, head_obs[i], head_exp[i], contrib[i])
                          for i in range(len(head_obs))])
        conn.execute("INSERT INTO chi_concl(batch_id,stat,df,skipped,note) VALUES(?,?,?,?,?)",
                     (batch_id, head_stat, head_concl["df"], head_concl["skipped"],
                      head_concl["note"]))
        conn.commit()
        return batch_id
    finally:
        conn.close()


def prob_ok(stat, df, alpha=0.05):
    """Wilson–Hilferty 近似卡方上分位；返回 (是否拒绝 H0, 临界值)。

    只用标准库，给出前端页面可以直接展示的拟合优度结论。
    """
    if df <= 0:
        return stat == 0.0, 0.0
    z = 1.6448536269514722          # 单侧 alpha=0.05
    h = 2.0 / (9.0 * df)
    crit = df * (1.0 - h + z * math.sqrt(h)) ** 3
    return stat <= crit, crit


def main():
    no_db = "--no-db" in sys.argv
    print("== 边界判据（硬闸，明细见 tests/test_chi.py） ==")
    obs0, exp0 = make_counts(HEAD_K)
    gates = {
        "O==E -> 0": perf2.chi_square([30] * 10, [30] * 10) == 0.0,
        "E=0 桶跳过（非 inf）": math.isfinite(
            perf2.chi_square([5, 0, 0, 7, 9], [0, 0, 10, 0, 9])),
        "统计量非负": all(
            perf2.chi_square(o, e) >= 0
            for o, e in (([0, 1, 0, 1], [10] * 4), ([10] * 4, [0, 1, 0, 1]))),
        "k=10..1000 前两条成立": True,
    }
    sweep_ok = True
    for k in BINS:
        same = list(range(1, k + 1))
        s_ok = perf2.chi_square(same, same) == 0.0
        o0, e0 = make_zero_bins(k)
        z_ok = math.isfinite(perf2.chi_square(o0, e0))
        if not (s_ok and z_ok):
            sweep_ok = False
            print("  FAIL k=%d: same=%s zero=%s" % (k, s_ok, z_ok))
    gates["k=10..1000 前两条成立"] = sweep_ok
    for name, ok in gates.items():
        print("  %-40s %s" % (name, "PASS" if ok else "FAIL"))

    print("\n== 计时 ==")
    rows = summary()
    all_ok = all(v for v in gates.values()) and all(r["ok"] for r in rows)

    # 头条批次：落逐桶统计量与结论
    head_stat = perf2.chi_square(obs0, exp0)
    skipped = sum(1 for e in exp0 if e <= 0)
    good, crit = prob_ok(head_stat, max(1, len(exp0) - 1 - skipped))
    concl = dict(df=max(1, len(exp0) - 1 - skipped), skipped=skipped,
                 note=("与期望一致，接受 H0" if good else "偏离期望，拒绝 H0")
                 + "（临界值 %.3f，统计量 %.3f）" % (crit, head_stat))
    print("\n头条批次 k=%d：统计量 %.6f，df=%d，%s" % (
        HEAD_K, head_stat, concl["df"], concl["note"]))

    if not no_db:
        bid = write_db(rows, obs0, exp0, head_stat, concl)
        print("已写入 %s（批次 #%d）" % (DB_PATH, bid))
    else:
        print("（--no-db：未落库）")

    print("\n%s" % ("全部达标" if all_ok else "有未达标项"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
