# -*- coding: utf-8 -*-
"""滑动均值验收基准（mini-perf-lab2 专题）。

验收条目（对应任务卡）：
  1. 五千个数整批只过两次封送：一次 FFI 调用，输入指针进 C、输出指针出 C
     （计数 {in:1, out:1, ffi:1}）；
  2. n=5000，窗口 w=8..1024 每一档，C 侧算一次（常驻 double 缓冲，含 ctypes
     派发）中位数 <= 30 us；
  3. n=10_000_000 算一次 <= 50 ms；5k..10M 各规模点按线性插值预算全部达标；
  4. 每一项等于对应窗口所有数的平均：与仓库基线 p2_moving_avg（逐窗口从左到右
     相加）以及独立的 Python 逐窗口参照比对；
  5. 精度：题目同款整数生成器（窗和 < 2^53，求和无舍入）下与逐窗口相加
     逐位一致（maxULP=0，即"差不超过最后一位"的最严格解释）；另做随机
     double 浮点应力并留档 ULP/相对误差；
  6. 额外内存：C 内核零堆分配（由 tests/test_sliding_mem 的 wrap 核查佐证），
     内核状态只有一个 double；输出 <= 一份输入；
  7. 结果落 sqlite 统计表：计时行写 benchmark_batch，n=5000/w=32 这批的
     每个均值写 sliding_batch / sliding_mean_stat，供 bench/report.py 与
     bench/api_server.py 按接口读取（对应服务端统计路径 + 前端展示）。

用法：python3 bench/bench_sliding.py
退出码 0 = 全部硬指标达标。
"""
import array
import ctypes
import json
import os
import random
import sqlite3
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(HERE, "benchmark.db")

WINDOWS = [8, 16, 32, 64, 128, 256, 512, 1024]
SCALES = [5_000, 50_000, 500_000, 1_000_000, 10_000_000]
HEAD_W = 32
N_ANCHOR = 5_000
N_BIG = 10_000_000
BUDGET_SMALL = 30e-6      # n=5000 单次 C 计算硬指标
BUDGET_BIG = 50e-3        # n=10M 单次 C 计算硬指标
FLOAT_REL_GATE = 1e-12    # 随机 double 应力的相对误差门（实测 < 1e-14）


# ---------------- 数据 ----------------

def gen_canonical(n, seed=20261210):
    """题目/bench.py 同款：(i*37) % 1000 的整数浮点（确定性，与 seed 无关序列）。"""
    return [float((i * 37) % 1000) for i in range(n)]


def gen_random_floats(n, seed):
    rng = random.Random(seed)
    return [rng.random() * 1000.0 for _ in range(n)]


# ---------------- 计时 ----------------

def _median_min(samples):
    s = sorted(samples)
    return s[len(s) // 2], s[0]


def time_c_resident(n, w, reps):
    """C 侧一次 p2_sliding_mean：缓冲常驻，只计时 FFI 调用本身。"""
    data = array.array("d", (float((i * 37) % 1000) for i in range(n)))
    m = n - w + 1
    out = array.array("d", [0.0]) * m
    iv = (ctypes.c_double * n).from_buffer(data)
    ov = (ctypes.c_double * m).from_buffer(out)
    lib = perf2._LIB.p2_sliding_mean
    lib(iv, n, w, ov)  # 预热
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        lib(iv, n, w, ov)
        ts.append(time.perf_counter() - t0)
    return _median_min(ts)


def time_e2e_list(data, w, reps):
    """端到端：Python list -> 整块 array 封送 -> C -> tolist（含两次批量封送）。"""
    perf2.sliding_mean(data, w)  # 预热（含惰性导入等一次性开销）
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        perf2.sliding_mean(data, w)
        ts.append(time.perf_counter() - t0)
    return _median_min(ts)


def reps_for(n):
    if n <= 5_000:
        return 2001
    if n <= 50_000:
        return 301
    if n <= 500_000:
        return 61
    if n <= 1_000_000:
        return 21
    return 7


def budget_for_n(n):
    if n <= N_ANCHOR:
        return BUDGET_SMALL
    if n >= N_BIG:
        return BUDGET_BIG
    return BUDGET_SMALL + (BUDGET_BIG - BUDGET_SMALL) * (n - N_ANCHOR) / (N_BIG - N_ANCHOR)


# ---------------- 封送计数 ----------------

def count_crossings(data, w):
    """包一层封送钩子，核实整批恰好 1 进 1 出、FFI 恰好 1 次。"""
    calls = {"in": 0, "out": 0, "ffi": 0}
    orig_in, orig_out, orig_ffi = perf2._marshal_in, perf2._marshal_out, perf2._ffi_sliding

    def wrap_in(xs):
        calls["in"] += 1
        return orig_in(xs)

    def wrap_out(buf):
        calls["out"] += 1
        return orig_out(buf)

    def wrap_ffi(*a):
        calls["ffi"] += 1
        return orig_ffi(*a)

    perf2._marshal_in = wrap_in
    perf2._marshal_out = wrap_out
    perf2._ffi_sliding = wrap_ffi
    try:
        perf2.sliding_mean(data, w)
    finally:
        perf2._marshal_in, perf2._marshal_out, perf2._ffi_sliding = (
            orig_in, orig_out, orig_ffi)
    return calls


# ---------------- 精度 ----------------

_MASK = (1 << 64) - 1


def ulp_dist(x, y):
    ux = struct.unpack("<Q", struct.pack("<d", x))[0]
    uy = struct.unpack("<Q", struct.pack("<d", y))[0]
    if (ux >> 63) != (uy >> 63):
        return (ux & _MASK) + (uy & _MASK) + 1
    return abs(ux - uy)


def max_ulp_and_rel(got, ref):
    max_ulp = 0
    max_rel = 0.0
    for x, y in zip(got, ref):
        d = ulp_dist(x, y)
        if d > max_ulp:
            max_ulp = d
        den = abs(y) if abs(y) > 1.0 else 1.0
        r = abs(x - y) / den
        if r > max_rel:
            max_rel = r
    return max_ulp, max_rel


def py_window_means(data, w):
    """独立的纯 Python 逐窗口相加参照（CPython sum 对 float 为左到右 double 累加）。"""
    n = len(data)
    return [sum(data[i:i + w]) / w for i in range(n - w + 1)]


# ---------------- 数据库 ----------------

def init_db(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS benchmark_batch(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             algo TEXT NOT NULL,
             stage TEXT NOT NULL,
             n INTEGER NOT NULL,
             w INTEGER NOT NULL,
             c_seconds REAL NOT NULL,
             c_min_seconds REAL,
             e2e_seconds REAL,
             budget_seconds REAL,
             max_ulp INTEGER,
             max_rel REAL,
             crossings TEXT,
             ok INTEGER NOT NULL)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS sliding_batch(
             batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             n INTEGER NOT NULL,
             w INTEGER NOT NULL,
             source TEXT NOT NULL,
             note TEXT)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS sliding_mean_stat(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             batch_id INTEGER NOT NULL,
             idx INTEGER NOT NULL,
             mean REAL NOT NULL,
             UNIQUE(batch_id, idx))""")


def insert_timing(conn, row):
    conn.execute(
        "INSERT INTO benchmark_batch(ts,algo,stage,n,w,c_seconds,c_min_seconds,"
        "e2e_seconds,budget_seconds,max_ulp,max_rel,crossings,ok)"
        " VALUES(datetime('now'),'sliding_mean',?,?,?,?,?,?,?,?,?,?,?)",
        (row["stage"], row["n"], row["w"], row["c_med"], row["c_min"],
         row.get("e2e_med"), row.get("budget"), row.get("max_ulp"),
         row.get("max_rel"), json.dumps(row.get("crossings"), ensure_ascii=False),
         int(row["ok"])))


def persist_means(conn, n, w, means, source, note):
    cur = conn.execute(
        "INSERT INTO sliding_batch(ts,n,w,source,note) VALUES(datetime('now'),?,?,?,?)",
        (n, w, source, note))
    bid = cur.lastrowid
    conn.executemany(
        "INSERT INTO sliding_mean_stat(batch_id,idx,mean) VALUES(?,?,?)",
        [(bid, i, m) for i, m in enumerate(means)])
    return bid


# ---------------- 主流程 ----------------

def main():
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    rows = []
    all_ok = True

    def record(row):
        nonlocal all_ok
        row["ok"] = bool(row["ok"])
        all_ok = all_ok and row["ok"]
        insert_timing(conn, row)
        rows.append(row)

    # 内存核查二进制（make test 构建；存在则佐证零堆分配）
    mem_bin = os.path.join(ROOT, "build", "plain", "test_sliding_mem")
    mem_ok = None
    if os.path.exists(mem_bin):
        p = subprocess.run([mem_bin], capture_output=True, text=True, timeout=120)
        mem_ok = (p.returncode == 0)
        print("内存核查 test_sliding_mem:",
              "通过" if mem_ok else "失败\n" + p.stdout + p.stderr)
        all_ok = all_ok and mem_ok

    print("== 窗口档扫描：n=%d，w=8..1024（硬指标 C 侧 <= %.0f us） =="
          % (N_ANCHOR, BUDGET_SMALL * 1e6))
    canonical = gen_canonical(N_ANCHOR)
    # 独立 Python 逐窗口参照只在代表性档位全量比对（全档也都与 C 基线逐位比对）
    py_ref_cache = {}
    for w in WINDOWS:
        c_med, c_min = time_c_resident(N_ANCHOR, w, 2001)
        e2e_med, _ = time_e2e_list(canonical, w, 51)
        crossings = count_crossings(canonical, w)
        got = perf2.sliding_mean(canonical, w)
        ref = perf2.moving_naive(canonical, w)
        assert len(got) == N_ANCHOR - w + 1 == len(ref)
        exact = got == ref
        max_ulp, max_rel = max_ulp_and_rel(got, ref)
        # 与独立 Python 逐窗口相加对照（w=32 与 w=1024 两档全量）
        py_exact = True
        if w in (32, 1024):
            py_ref = py_window_means(canonical, w)
            py_exact = (got == py_ref)
            py_ref_cache[w] = py_ref
        cross_ok = crossings == {"in": 1, "out": 1, "ffi": 1}
        ok = (c_med <= BUDGET_SMALL and exact and max_ulp == 0 and py_exact
              and cross_ok)
        record(dict(stage="window_sweep", n=N_ANCHOR, w=w, c_med=c_med, c_min=c_min,
                    e2e_med=e2e_med, budget=BUDGET_SMALL, max_ulp=max_ulp,
                    max_rel=max_rel, crossings=crossings, ok=ok))
        print("  w=%4d  C中位 %8.2f us (min %7.2f)  端到端 %8.2f us  "
              "ULP=%-3d 逐位=%s Py参照=%s 封送=%d进%d出%dFFI  %s"
              % (w, c_med * 1e6, c_min * 1e6, e2e_med * 1e6, max_ulp,
                 exact, py_exact if w in (32, 1024) else "-",
                 crossings["in"], crossings["out"], crossings["ffi"],
                 "达标" if ok else "不达标"))

    print("== 随机 double 浮点应力：n=%d，对照 C 逐窗口基线 ==" % N_ANCHOR)
    fr = gen_random_floats(N_ANCHOR, seed=20261210)
    for w in (8, 32, 1024):
        got = perf2.sliding_mean(fr, w)
        ref = perf2.moving_naive(fr, w)
        max_ulp, max_rel = max_ulp_and_rel(got, ref)
        ok = max_rel <= FLOAT_REL_GATE
        record(dict(stage="float_stress", n=N_ANCHOR, w=w,
                    c_med=time_c_resident(N_ANCHOR, w, 501)[0], c_min=None,
                    e2e_med=None, budget=None, max_ulp=max_ulp, max_rel=max_rel,
                    crossings=None, ok=ok))
        print("  w=%4d  maxULP=%-8d maxRel=%.3e  门=%.0e  %s"
              % (w, max_ulp, max_rel, FLOAT_REL_GATE, "通过" if ok else "不通过"))

    print("== 规模放大：w=%d，5k -> 10M（线性插值预算 + 封送 + 整数逐位） ==" % HEAD_W)
    headline_means = None
    for n in SCALES:
        data = gen_canonical(n)
        budget = budget_for_n(n)
        c_med, c_min = time_c_resident(n, HEAD_W, reps_for(n))
        e2e_med, _ = time_e2e_list(data, HEAD_W, max(3, reps_for(n) // 20))
        crossings = count_crossings(data, HEAD_W)
        got = perf2.sliding_mean(data, HEAD_W)
        ref = perf2.moving_naive(data, HEAD_W)
        exact = got == ref
        cross_ok = crossings == {"in": 1, "out": 1, "ffi": 1}
        ok = c_med <= budget and exact and cross_ok
        record(dict(stage="scale", n=n, w=HEAD_W, c_med=c_med, c_min=c_min,
                    e2e_med=e2e_med, budget=budget, max_ulp=0 if exact else None,
                    max_rel=None, crossings=crossings, ok=ok))
        if n == N_ANCHOR:
            headline_means = got
        print("  n=%9d  C中位 %10.3f ms (min %9.3f)  预算 %9.3f ms  "
              "端到端 %9.3f ms  逐位=%s 封送=%d进%d出%dFFI  %s"
              % (n, c_med * 1e3, c_min * 1e3, budget * 1e3, e2e_med * 1e3,
                 exact, crossings["in"], crossings["out"], crossings["ffi"],
                 "达标" if ok else "不达标"))
        del data, got, ref

    # 服务端统计路径：把头条批次（n=5000,w=32）的每批均值落统计表
    bid = persist_means(conn, N_ANCHOR, HEAD_W, headline_means,
                        source="bench_sliding.py canonical (i*37)%1000",
                        note="滑动均值验收头条批次；前端经 bench/report.py / api_server.py 读取")
    conn.commit()
    conn.close()
    print("== 统计落表 ==  batch_id=%d，%d 个均值写入 sliding_mean_stat -> %s"
          % (bid, len(headline_means), DB_PATH))
    print("  样例前 5 项:", [round(m, 6) for m in headline_means[:5]])
    print("  接口取数: python3 bench/report.py ；python3 bench/api_server.py")

    summary = {"algo": "sliding_mean", "all_ok": all_ok,
               "mem_zero_alloc": mem_ok, "points": rows,
               "db": DB_PATH, "stats_batch_id": bid}
    print(json.dumps(summary, ensure_ascii=False))
    print("基准表 ->", DB_PATH)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
