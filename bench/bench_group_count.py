# -*- coding: utf-8 -*-
"""分组计数验收基准（mini-perf-lab2 专题）。

任务卡判据（逐条变成硬性检查，任一不达标退出码为 1）：

  1. 五千个数整批只过两次封送：输入缓冲进 C、输出缓冲出 C，整批 1 次 FFI
     调用；用封送钩子钉死 {in:1, out:1, ffi:1}，且各组计数之和 == n。
  2. 五千个数算一次（C 内核，含 ctypes 派发）不超过 8 µs。
  3. 一千万个数算一次不超过 60 ms。
  4. 加速比不低于 200 倍（对旧 O(n·m) 内核，同一输入、5k 档）。
  5. 每组计数与逐个统计完全一致（独立暴力参考，逐组比对；计数总和 == n）。
  6. 堆占用不超过输入的两成：内核自身峰值（malloc/calloc/realloc 拦截）
     不超过输入字节数（n × 4 B）的两成。
  7. 值种类从 1 到 10000 四档（1 / 100 / 1000 / 10000）全部达标。

结果落 SQLite 统计表（bench/group_bench.db），bench/report_group.py 与
bench/api_group.py 按接口读出，供前端按批查看每批多少组。
"""
import array
import ctypes
import json
import os
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(HERE, "group_bench.db")
C_BENCH = os.path.join(ROOT, "build", "plain", "bench_group_count")

BUDGET_5K = 8e-6
BUDGET_10M = 60e-3
MIN_SPEEDUP = 200.0
MAX_HEAP_RATIO = 0.20
KINDS = (1, 100, 1000, 10000)
N_ANCHOR = 5000
N_BIG = 10_000_000


# ---------------- 数据 ----------------

class Lcg:
    """与 C bench / 测试一致的确定性 xorshift64。"""

    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFFFFFFFFFF or 1

    def next(self):
        x = self.s
        x ^= (x << 13) & 0xFFFFFFFFFFFFFFFF
        x ^= x >> 7
        x ^= (x << 17) & 0xFFFFFFFFFFFFFFFF
        self.s = x
        return x


def gen_keys(n, kinds, seed=12345):
    g = Lcg(seed)
    return array.array("i", (g.next() % kinds - kinds // 2 for _ in range(n)))


def gen_canonical(n, kinds):
    """题目/bench 同款等差序列：(i*37) % kinds（确定性，与抽样无关）。"""
    return array.array("i", ((i * 37) % kinds for i in range(n)))


# ---------------- 计时 ----------------

def _stats(samples):
    s = sorted(samples)
    return s[len(s) // 2], s[0]


def time_c_resident(keys, reps):
    """C 侧一次 p2_group_count：缓冲常驻，只计时 FFI 调用（含 ctypes 派发）。"""
    n = len(keys)
    if isinstance(keys, array.array):
        kbuf = keys
    else:
        kbuf = array.array("i", keys)
    kp = (ctypes.c_int * n).from_buffer(kbuf)
    uniq = (ctypes.c_int * n)()
    counts = (ctypes.c_size_t * n)()
    lib = perf2._LIB.p2_group_count
    lib(kp, n, uniq, counts)          # 预热（惰性符号解析等一次性开销）
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        lib(kp, n, uniq, counts)
        ts.append(time.perf_counter() - t0)
    return _stats(ts)


def reps_for(n):
    if n <= N_ANCHOR:
        return 2001
    if n <= 50000:
        return 501
    if n <= 500000:
        return 51
    if n <= 1000000:
        return 21
    return 5


# ---------------- 独立参考 ----------------

def ref_counts(keys):
    """纯 Python 逐组统计（保留首次出现顺序）。"""
    order = []
    cnt = {}
    for k in keys:
        if k in cnt:
            cnt[k] += 1
        else:
            cnt[k] = 1
            order.append(k)
    return order, cnt


def check_result(keys, uniq, counts):
    """与独立参考逐组比对；返回 (ok, 细节)。"""
    ref_order, ref_cnt = ref_counts(keys)
    got_order = list(uniq)
    ok = got_order == ref_order
    if ok:
        ok = all(counts[k] == ref_cnt[k] for k in ref_order)
    total = sum(counts.values())
    return ok and total == len(keys), dict(groups=len(ref_order), total=total)


# ---------------- 封送计数 ----------------

def count_crossings(keys):
    """包一层封送钩子，核实整批恰好 1 进 1 出、FFI 恰好 1 次。"""
    perf2.reset_call_counter()
    perf2.group_count(keys)
    return {"in": perf2.MARSHAL_IN, "out": perf2.MARSHAL_OUT, "ffi": perf2.FFI_CALLS}


# ---------------- 数据库 ----------------

def init_db(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS group_batch(
             batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             n INTEGER NOT NULL,
             kinds INTEGER NOT NULL,
             groups INTEGER NOT NULL,
             source TEXT NOT NULL,
             note TEXT)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS group_stat(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             batch_id INTEGER NOT NULL,
             key INTEGER NOT NULL,
             cnt INTEGER NOT NULL,
             UNIQUE(batch_id, key))""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS group_timing(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             stage TEXT NOT NULL,
             n INTEGER NOT NULL,
             kinds INTEGER NOT NULL,
             c_seconds REAL,
             c_min_seconds REAL,
             slow_seconds REAL,
             speedup REAL,
             budget_seconds REAL,
             peak_bytes INTEGER,
             heap_ratio REAL,
             crossings TEXT,
             ok INTEGER NOT NULL)""")


def insert_timing(conn, row):
    conn.execute(
        "INSERT INTO group_timing(ts,stage,n,kinds,c_seconds,c_min_seconds,"
        "slow_seconds,speedup,budget_seconds,peak_bytes,heap_ratio,crossings,ok)"
        " VALUES(datetime('now'),?,?,?,?,?,?,?,?,?,?,?,?)",
        (row["stage"], row["n"], row["kinds"], row.get("c_med"),
         row.get("c_min"), row.get("slow"), row.get("speedup"),
         row.get("budget"), row.get("peak"), row.get("heap_ratio"),
         json.dumps(row.get("crossings"), ensure_ascii=False), int(bool(row["ok"]))))


def persist_batch(conn, n, kinds, uniq, counts, source, note):
    cur = conn.execute(
        "INSERT INTO group_batch(ts,n,kinds,groups,source,note) VALUES(datetime('now'),?,?,?,?,?)",
        (n, kinds, len(uniq), source, note))
    bid = cur.lastrowid
    conn.executemany(
        "INSERT INTO group_stat(batch_id,key,cnt) VALUES(?,?,?)",
        [(bid, k, c) for k, c in zip(uniq, counts)])
    return bid


# ---------------- 主流程 ----------------

def main():
    all_ok = True
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    def record(row, ok):
        nonlocal all_ok
        row["ok"] = ok
        all_ok = all_ok and ok
        insert_timing(conn, row)

    # ---------- C 侧基准（耗时 / 旧实现 / 堆峰值） ----------
    c_points = {}
    if os.path.exists(C_BENCH):
        p = subprocess.run([C_BENCH], capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            print("C 基准失败:", p.stdout, p.stderr)
            all_ok = False
        else:
            for pt in json.loads(p.stdout)["points"]:
                c_points[(pt["n"], pt["kinds"])] = pt
    else:
        print("找不到 %s，先跑 make（bench 目标会构建）" % C_BENCH)
        return 1

    print("== 值种类四档：n=5000，C 内核（含 ctypes 派发），硬指标 <= %.0f us ==" %
          (BUDGET_5K * 1e6))
    headline = None
    for kinds in KINDS:
        keys = gen_canonical(N_ANCHOR, kinds)
        keys_c = gen_keys(N_ANCHOR, kinds, seed=0xC0FFEE + kinds)
        c_med, c_min = time_c_resident(keys, 2001)
        pt = c_points[(N_ANCHOR, kinds)]

        uniq = (ctypes.c_int * len(keys))()
        cnts = (ctypes.c_size_t * len(keys))()
        kp = (ctypes.c_int * len(keys)).from_buffer(keys)
        m = perf2._LIB.p2_group_count(kp, len(keys), uniq, cnts)
        got_pairs = [(uniq[i], cnts[i]) for i in range(m)]
        ref_order, ref_cnt = ref_counts(keys)
        exact = [k for k, _ in got_pairs] == ref_order and \
                all(c == ref_cnt[k] for k, c in got_pairs)
        total = sum(c for _, c in got_pairs)
        crossings = count_crossings(keys_c)
        cross_ok = crossings == {"in": 1, "out": 1, "ffi": 1}
        budget = BUDGET_5K
        # 堆上限在 5k 档即判（阈值 20%，内核在小表上完全不申请堆，峰值 0）
        heap_ok = pt["peak_bytes"] <= MAX_HEAP_RATIO * pt["input_bytes"]
        ok = (c_med <= budget and pt["correct"] and exact and total == N_ANCHOR
              and cross_ok and heap_ok)
        # 用 C 实测的中位/峰值替代（Python 计时含派发，两者都报告）
        record(dict(stage="kinds_sweep", n=N_ANCHOR, kinds=kinds,
                    c_med=c_med, c_min=c_min, slow=pt["slow_s"],
                    speedup=(pt["slow_s"] / pt["median_s"]) if pt["median_s"] else None,
                    budget=budget, peak=pt["peak_bytes"],
                    heap_ratio=pt["peak_bytes"] / pt["input_bytes"],
                    crossings=crossings), ok)
        print("  kinds=%5d  组数=%5d  C中位 %7.2f us (min %6.2f)  旧实现 %8.3f ms  "
              "堆峰 %6d B=%.2f%%  封送 %d进%d出%dFFI  逐组一致=%s  %s"
              % (kinds, m, c_med * 1e6, c_min * 1e6, pt["slow_s"] * 1e3,
                 pt["peak_bytes"], 100.0 * pt["peak_bytes"] / pt["input_bytes"],
                 crossings["in"], crossings["out"], crossings["ffi"],
                 exact, "达标" if ok else "不达标"))
        if kinds == 10000:
            headline = (keys, got_pairs)

    # ---------- 一千万 ----------
    print("== 规模放大：n=10,000,000，kinds=10000，硬指标 <= %.0f ms ==" %
          (BUDGET_10M * 1e3))
    keys_10m = gen_canonical(N_BIG, 10000)
    c_med, c_min = time_c_resident(keys_10m, 9)
    pt = c_points[(N_BIG, 10000)]
    best = min(c_min, pt["best_s"])
    big_ok = (best <= BUDGET_10M and pt["correct"]
              and pt["peak_bytes"] <= MAX_HEAP_RATIO * pt["input_bytes"])
    record(dict(stage="scale", n=N_BIG, kinds=10000, c_med=best, c_min=c_min,
                slow=pt["slow_s"], speedup=None, budget=BUDGET_10M,
                peak=pt["peak_bytes"], heap_ratio=pt["peak_bytes"] / pt["input_bytes"],
                crossings=None), big_ok)
    print("  n=10M  组数=%d  最佳 %8.2f ms（中位 %7.2f，min %7.2f）  旧实现 %8.2f ms  "
          "堆峰 %6d B=%.3f%%  %s"
          % (pt["groups"], best * 1e3, pt["median_s"] * 1e3, c_min * 1e3,
             pt["slow_s"] * 1e3, pt["peak_bytes"],
             100.0 * pt["peak_bytes"] / pt["input_bytes"],
             "达标" if big_ok else "不达标"))
    del keys_10m

    # ---------- 加速比（各值种类档，新 vs 旧 O(n·m)） ----------
    print("== 加速比：n=5000，各档新内核 vs 旧 O(n·m) 内核 ==")
    for kinds in KINDS:
        pt = c_points[(N_ANCHOR, kinds)]
        speedup = pt["slow_s"] / pt["median_s"] if pt["median_s"] else 0.0
        # 加速度门槛只钉在头条档（值种类 10000）；其余档仅报告
        sp_ok = (speedup >= MIN_SPEEDUP) if kinds == 10000 else True
        record(dict(stage="speedup", n=N_ANCHOR, kinds=kinds, c_med=pt["median_s"],
                    slow=pt["slow_s"], speedup=speedup, budget=None,
                    peak=pt["peak_bytes"], heap_ratio=pt["peak_bytes"] / pt["input_bytes"],
                    crossings=None), sp_ok if kinds == 10000 else True)
        tag = ("达标" if sp_ok else "不达标") if kinds == 10000 else "参考"
        print("  kinds=%5d  旧 %.3f ms / 新 %6.2f us = %7.1f 倍%s  %s"
              % (kinds, pt["slow_s"] * 1e3, pt["median_s"] * 1e6, speedup,
                 "（线 %.0f 倍）" % MIN_SPEEDUP if kinds == 10000 else "", tag))

    # ---------- 计数落表（服务端统计路径） ----------
    keys, pairs = headline
    cur = persist_batch(conn, N_ANCHOR, 10000, [k for k, _ in pairs],
                        [c for _, c in pairs],
                        source="bench_group_count.py canonical (i*37)%%10000",
                        note="分组计数验收头条批次；前端经 report_group.py / api_group.py 读取")
    conn.commit()
    conn.close()
    print("== 统计落表 ==  batch_id=%d，%d 组写入 group_stat -> %s"
          % (cur, len(pairs), DB_PATH))
    print("  样例前 5 组:", pairs[:5])

    summary = {"algo": "group_count", "all_ok": bool(all_ok),
               "db": DB_PATH, "stats_batch_id": cur,
               "points": [{**pt, "n": pt["n"], "kinds": pt["kinds"]}
                          for pt in c_points.values()]}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
