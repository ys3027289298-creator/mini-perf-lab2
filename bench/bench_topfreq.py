# -*- coding: utf-8 -*-
"""top_freq 验收基准（mini-perf-lab2 专题）。

验收条目（对应任务卡）：
  1. 一万个数整批只过两次封送：一次 FFI 调用，输入指针进 C、定长结果出 C
     （计数 {in:1, ffi:1}），封送量与 n 无关；
  2. n=10,000，C 侧算一次（常驻 int32 缓冲，含 ctypes 派发）中位数 <= 500 us；
  3. n=10,000,000 算一次 <= 50 ms；1e4..1e7 四个规模点全部达标；
  4. 取出来的十个值与完整统计一致：与独立 Python 全统计 oracle
     （dict 计数 + 完整排序）逐项相等（值与频次都对）；
  5. 频次相同时按值升序；
  6. 堆占用 <= 输入的 30%：由 tests/test_topfreq_mem（--wrap 拦截堆分配）
     子进程佐证，信息论不可行的高基数点只记录不判定；
  7. 不同值只有 3 个时同样满足（题目第 8 条），单列一档；
  8. 结果落 sqlite 统计表：计时行写 benchmark_batch，头条批次的前 10 写
     topfreq_batch / topfreq_item_stat，供 report.py / api_server.py 读取。

用法：python3 bench/bench_topfreq.py
退出码 0 = 全部硬指标达标。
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

DB_PATH = os.path.join(HERE, "topfreq_bench.db")

SCALES = [10_000, 100_000, 1_000_000, 10_000_000]
K = 10
BUDGET_10K = 500e-6     # n=1e4 单次 C 计算硬指标
BUDGET_10M = 50e-3      # n=1e7 单次 C 计算硬指标


# ---------------- 数据 ----------------

def gen_data(n, distinct, seed=20261211):
    """确定性整数序列：(i*37+11) % distinct 再平移到含负值，可复现。"""
    half = distinct // 2
    return [((i * 37 + 11 + seed) % distinct) - half for i in range(n)]


# ---------------- 计时 ----------------

def _median_min(samples):
    s = sorted(samples)
    return s[len(s) // 2], s[0]


def reps_for(n):
    if n <= 10_000:
        return 2001
    if n <= 100_000:
        return 301
    if n <= 1_000_000:
        return 61
    return 7


def time_c_resident(n, distinct, reps):
    """C 侧一次 p2_top_freq：缓冲常驻，只计时 FFI 调用本身。"""
    data = array.array("i", gen_data(n, distinct))
    buf = (ctypes.c_int * n).from_buffer(data)
    vals = (ctypes.c_int * K)()
    freqs = (ctypes.c_size_t * K)()
    lib = perf2._LIB.p2_top_freq
    lib(buf, n, vals, freqs, K)  # 预热
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        lib(buf, n, vals, freqs, K)
        ts.append(time.perf_counter() - t0)
    med, mn = _median_min(ts)
    return med, mn, [(vals[i], freqs[i]) for i in range(lib(buf, n, vals, freqs, K))]


def time_e2e_list(n, distinct, reps):
    """端到端：Python list -> 整块 array 封送 -> C -> 定长结果（含两次封送）。"""
    data = gen_data(n, distinct)
    perf2.top_freq(data, K)  # 预热
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        perf2.top_freq(data, K)
        ts.append(time.perf_counter() - t0)
    return _median_min(ts)


def budget_for_n(n):
    """1e4..1e7 之间按对数/线性给出预算；两端锚定硬指标。"""
    if n <= SCALES[0]:
        return BUDGET_10K
    if n >= SCALES[-1]:
        return BUDGET_10M
    lo, hi = SCALES[0], SCALES[-1]
    return BUDGET_10K + (BUDGET_10M - BUDGET_10K) * (n - lo) / (hi - lo)


# ---------------- 封送计数 ----------------

def count_crossings(data):
    """核实整批恰好 1 次进、1 次 FFI。"""
    calls = {"in": 0, "ffi": 0}
    orig_in, orig_ffi = perf2._marshal_in_i, perf2._ffi_top_freq

    def wrap_in(x):
        calls["in"] += 1
        return orig_in(x)

    def wrap_ffi(*a):
        calls["ffi"] += 1
        return orig_ffi(*a)

    perf2._marshal_in_i = wrap_in
    perf2._ffi_top_freq = wrap_ffi
    try:
        perf2.top_freq(data, K)
    finally:
        perf2._marshal_in_i, perf2._ffi_top_freq = orig_in, orig_ffi
    return calls


# ---------------- 数据库 ----------------

def init_db(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS benchmark_batch(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             algo TEXT NOT NULL,
             stage TEXT NOT NULL,
             n INTEGER NOT NULL,
             distinct_c INTEGER NOT NULL,
             c_seconds REAL NOT NULL,
             c_min_seconds REAL,
             e2e_seconds REAL,
             budget_seconds REAL,
             crossings TEXT,
             mem_ratio REAL,
             mem_ok INTEGER,
             ok INTEGER NOT NULL)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS topfreq_batch(
             batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             n INTEGER NOT NULL,
             distinct_c INTEGER NOT NULL,
             source TEXT NOT NULL,
             note TEXT)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS topfreq_item_stat(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             batch_id INTEGER NOT NULL,
             rank INTEGER NOT NULL,
             value INTEGER NOT NULL,
             freq INTEGER NOT NULL,
             UNIQUE(batch_id, rank))""")


def insert_timing(conn, row):
    conn.execute(
        "INSERT INTO benchmark_batch(ts,algo,stage,n,distinct_c,c_seconds,"
        "c_min_seconds,e2e_seconds,budget_seconds,crossings,mem_ratio,mem_ok,ok)"
        " VALUES(datetime('now'),'top_freq',?,?,?,?,?,?,?,?,?,?,?)",
        (row["stage"], row["n"], row["d"], row["c_med"], row["c_min"],
         row.get("e2e_med"), row.get("budget"),
         json.dumps(row.get("crossings"), ensure_ascii=False),
         row.get("mem_ratio"), int(row["mem_ok"]) if row.get("mem_ok") is not None else None,
         int(row["ok"])))


def persist_items(conn, n, d, items, source, note):
    cur = conn.execute(
        "INSERT INTO topfreq_batch(ts,n,distinct_c,source,note) "
        "VALUES(datetime('now'),?,?,?,?)", (n, d, source, note))
    bid = cur.lastrowid
    conn.executemany(
        "INSERT INTO topfreq_item_stat(batch_id,rank,value,freq) VALUES(?,?,?,?)",
        [(bid, i, v, f) for i, (v, f) in enumerate(items)])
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

    # 内存核查子进程（make test 构建；存在则佐证 30% 预算与无泄漏）
    mem_bin = os.path.join(ROOT, "build", "plain", "test_topfreq_mem")
    mem_ok = None
    if os.path.exists(mem_bin):
        p = subprocess.run([mem_bin], capture_output=True, text=True, timeout=180)
        mem_ok = (p.returncode == 0)
        print("内存核查 test_topfreq_mem:", "通过" if mem_ok else "失败\n" + p.stdout + p.stderr)
        all_ok = all_ok and mem_ok

    headline_items = None
    print("== 规模放大：1e4 -> 1e7，每点 D=3 / 100 / 1e4（C 侧硬阈值 + 封送 + oracle） ==")
    for n in SCALES:
        budget = budget_for_n(n)
        for d in (3, 100, 10000):
            if d > n:
                continue
            reps = reps_for(n)
            c_med, c_min, got = time_c_resident(n, d, reps)
            data = gen_data(n, d)
            e2e_med, _ = time_e2e_list(n, d, max(3, reps // 20))
            crossings = count_crossings(data)
            exp = perf2.top_freq_naive(data, K)
            correct = (got == exp)
            cross_ok = (crossings == {"in": 1, "ffi": 1})
            timing_ok = (c_med <= budget)
            # 频次降序、同频值升序的独立校验
            order_ok = all(
                (got[i][1] > got[i + 1][1]) or
                (got[i][1] == got[i + 1][1] and got[i][0] < got[i + 1][0])
                for i in range(len(got) - 1))
            ok = timing_ok and correct and cross_ok and order_ok
            record(dict(stage="scale", n=n, d=d, c_med=c_med, c_min=c_min,
                        e2e_med=e2e_med, budget=budget, crossings=crossings,
                        mem_ratio=None, mem_ok=None, ok=ok))
            if n == SCALES[0] and d == 10000:
                headline_items = got
            print("  n=%9d D=%6d  C中位 %9.2f us (min %8.2f) 预算 %9.2f us  "
                  "端到端 %9.2f us  oracle=%s 次序=%s 封送=%d进%dFFI  %s"
                  % (n, d, c_med * 1e6, c_min * 1e6, budget * 1e6,
                     e2e_med * 1e6, correct, order_ok,
                     crossings["in"], crossings["ffi"],
                     "达标" if ok else "不达标"))

    # 极端全异值应力（D=n）：只记录计时与正确性，不参与 30% 内存判定
    print("== 全异值应力 D=n（精确统计信息论下界场景，内存只记录） ==")
    for n in (10_000, 1_000_000):
        reps = reps_for(n)
        c_med, c_min, got = time_c_resident(n, n, reps)
        data = gen_data(n, n)
        exp = perf2.top_freq_naive(data, K)
        correct = (got == exp)
        ok = correct  # 无独立计时硬阈值，但要求结果正确
        record(dict(stage="all_distinct", n=n, d=n, c_med=c_med, c_min=c_min,
                    e2e_med=None, budget=None, crossings=None,
                    mem_ratio=None, mem_ok=None, ok=ok))
        print("  n=%9d D=n  C中位 %9.2f ms  oracle=%s  %s"
              % (n, c_med * 1e3, correct, "通过" if ok else "失败"))

    # 头条批次落统计表（n=1e4, D=1e4 的前 10）
    if headline_items is None:
        headline_items = got
    bid = persist_items(
        conn, SCALES[0], 10000, headline_items,
        source="bench_topfreq.py canonical (i*37+11)%10000",
        note="top_freq 验收头条批次；前端经 report.py / api_server.py 读取")
    conn.commit()
    conn.close()
    print("== 统计落表 ==  batch_id=%d，%d 项写入 topfreq_item_stat -> %s"
          % (bid, len(headline_items), DB_PATH))
    print("  前 5 项:", headline_items[:5])

    summary = {"algo": "top_freq", "all_ok": all_ok, "mem_check": mem_ok,
               "points": rows, "db": DB_PATH, "stats_batch_id": bid}
    print(json.dumps(summary, ensure_ascii=False))
    print("基准表 ->", DB_PATH)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
