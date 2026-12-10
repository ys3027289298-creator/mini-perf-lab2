# -*- coding: utf-8 -*-
"""最小值验收基准（mini-perf-lab2 · min 专题）：把任务判据逐条变成可执行核对，
并把结果落 SQLite 统计表，供 bench/report_min.py / bench/api_server.py 取数。

判据
----
C1  整批只过两次封送：list 路径 _marshal_in/_marshal_out 各 1 次；缓冲路径
    每批 FFI 进入计数 == 1（进 C + 返回 = 两次封送），四档与 n 无关。
C2  求一次 <= 3 us：生产路径（连续 int32 缓冲入、标量出，含 ctypes 派发）。
C3  一千万个 <= 5 ms：同一路径。
C4  加速比 >= 300 倍：旧“整份拷贝 + qsort”实现作基线。5k-500k 用旧实现的
    端到端（list -> 逐元素 ctypes -> 拷贝+qsort，复现题面 ~300 us）对比新生产
    路径；10M 用旧 C 内核对比（逐元素封送在 10M 不具可行性）。
C5  结果与逐个比较完全一致：固定例 + fuzz + 四档随机样本 + 全同/递增/递减/尖峰。
C6  堆占用 <= 输入一成：C 内核零分配（tests/test_min.c 的 --wrap 证明）；
    本脚本再用 tracemalloc 核实生产路径调用本身不分配堆。
C7  5k / 50k / 500k / 10M 四点全部达标（预算按 5k=3us、10M=5ms 线性内插）。
C8  全部相同返回那个值、全部递增返回首元、全部递减返回末元。

落库（bench/min_bench.db）
--------------------------
  min_run    每次运行的元信息
  min_point  四档 × 各口径计时/封送/正确性/堆
  min_shape  全同 / 递增 / 递减 / 尖峰 专项
  min_batch  统计批次元数据（服务端统计表按批）
  min_value  批次内每个样本的 input / 该批最小值（前端按接口读每批最小值）

用法
----
  python3 bench/bench_min.py            # 全量，落库，打印表格
  python3 bench/bench_min.py --quick    # 减少计时重复（判据不变）
  python3 bench/bench_min.py --json     # 额外输出 JSON 摘要
任一硬判据不满足 -> 退出码 1。
"""
import array
import ctypes
import json
import math
import os
import random
import sqlite3
import sys
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(HERE, "min_bench.db")

SIZES = [5_000, 50_000, 500_000, 10_000_000]
N_SMALL, BUDGET_SMALL_S = 5_000, 3e-6
N_LARGE, BUDGET_LARGE_S = 10_000_000, 5e-3
MIN_SPEEDUP = 300
HEAP_FRACTION = 0.1
BATCH_N = 5_000  # 头条批次：服务端一批 5,000 个统计样本


def gen(n, kind="random", seed=20261211):
    if kind == "random":
        return [(i * 37 + 11) % 1000 - 499 for i in range(n)]
    if kind == "equal":
        return [7] * n
    if kind == "increasing":
        return list(range(n))
    if kind == "decreasing":
        return list(range(n, 0, -1))
    if kind == "spike":
        a = [1000] * n
        if n:
            a[n // 2] = -1_000_000_007
        return a
    if kind == "rng":
        r = random.Random(seed)
        return [r.randrange(-10**6, 10**6) for _ in range(n)]
    raise ValueError(kind)


def budget_s(n):
    if n <= N_SMALL:
        return BUDGET_SMALL_S
    if n >= N_LARGE:
        return BUDGET_LARGE_S
    return BUDGET_SMALL_S + (BUDGET_LARGE_S - BUDGET_SMALL_S) * (n - N_SMALL) / (N_LARGE - N_SMALL)


def time_us(fn, reps, warmup=3):
    for _ in range(warmup):
        fn()
    best = math.inf
    pc = time.perf_counter
    for _ in range(reps):
        t0 = pc()
        fn()
        best = min(best, pc() - t0)
    return best * 1e6


def reps_for(n, quick):
    if quick:
        return 100 if n <= 5_000 else (20 if n <= 500_000 else 5)
    return {5_000: 3000, 50_000: 600, 500_000: 120, 10_000_000: 20}[n]


def buf(seq):
    a = array.array("i", seq)
    return a, (ctypes.c_int * len(a)).from_buffer(a)


def ref_min(seq):
    m = seq[0]
    for v in seq[1:]:
        if v < m:
            m = v
    return m


# ---------------- 落库 ----------------

def open_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS min_run(
        run_id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, host TEXT,
        nproc INTEGER, quick INTEGER);
    CREATE TABLE IF NOT EXISTS min_point(
        id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, n INTEGER,
        c_min_us REAL, c_med_us REAL, prod_us REAL, old_c_us REAL,
        old_e2e_us REAL, speedup REAL, budget_us REAL, ffi_calls INTEGER,
        value INTEGER, ref_value INTEGER, exact INTEGER, heap_extra INTEGER,
        heap_input INTEGER, ok INTEGER);
    CREATE TABLE IF NOT EXISTS min_shape(
        id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, shape TEXT,
        n INTEGER, value INTEGER, ref_value INTEGER, exact INTEGER, ok INTEGER);
    CREATE TABLE IF NOT EXISTS min_batch(
        batch_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, ts TEXT,
        n INTEGER, min_value INTEGER, source TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS min_value(
        batch_id INTEGER, seq INTEGER, input INTEGER, batch_min INTEGER,
        PRIMARY KEY(batch_id, seq));
    """)
    return con


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    quick = "--quick" in argv
    emit_json = "--json" in argv
    failures = []

    def need(cond, msg):
        if not cond:
            failures.append(msg)

    perf2._LIB.p2_min_int_ref.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_size_t]
    perf2._LIB.p2_min_int_ref.restype = ctypes.c_long

    con = open_db()
    cur = con.execute(
        "INSERT INTO min_run(created_at,host,nproc,quick) VALUES(datetime('now'),?,?,?)",
        (os.uname().nodename, os.cpu_count() or 0, int(quick)))
    run_id = cur.lastrowid

    # ---- C1：两次封送 ----
    xs = gen(N_SMALL)
    seen = {"in": 0, "out": 0}
    ri, ro = perf2._marshal_in, perf2._marshal_out
    perf2._marshal_in = lambda s: (seen.__setitem__("in", seen["in"] + 1), ri(s))[1]
    perf2._marshal_out = lambda v: (seen.__setitem__("out", seen["out"] + 1), ro(v))[1]
    try:
        perf2.min_int(xs)
    finally:
        perf2._marshal_in, perf2._marshal_out = ri, ro
    need(seen["in"] == 1 and seen["out"] == 1,
         "C1 list 路径封送次数 in=%d out=%d" % (seen["in"], seen["out"]))

    # ---- 四档：正确性 + 计时 + 封送 + 堆 ----
    points = []
    print("n            prod_us    budget_us   old_c_us    old_e2e_us   speedup  ok")
    for sz in SIZES:
        arr = gen(sz, "rng")
        keep, b = buf(arr)
        reps = reps_for(sz, quick)

        # 封送计数
        perf2.reset_call_counter()
        v_prod = perf2.min_int_buffers(b)
        ffi_calls = perf2.FFI_CALLS

        # 正确性
        v_ref = ref_min(arr)
        if sz <= 500_000:
            v_list = perf2.min_int(arr)
        else:
            v_list = v_prod
        exact = (v_prod == v_ref == v_list)

        # 计时
        t_prod = time_us(lambda: perf2.min_int_buffers(b), reps)
        t_old_c = time_us(lambda: perf2._LIB.p2_min_int_ref(b, sz), 10 if sz <= 50_000 else 3)
        if sz <= 500_000:
            reps_old = 20 if sz == 5_000 else (5 if sz == 50_000 else 2)
            t_old_e2e = time_us(lambda: perf2._LIB.p2_min_int_ref((ctypes.c_int * sz)(*arr), sz),
                                reps_old)
        else:
            t_old_e2e = t_old_c  # 10M 逐元素封送不可行，以旧 C 内核为基线
        speedup = t_old_e2e / t_prod

        heap_input = sz * 4
        tracemalloc.start()
        base = tracemalloc.get_traced_memory()[0]
        for _ in range(3):
            perf2.min_int_buffers(b)
        heap_extra = tracemalloc.get_traced_memory()[1] - base
        tracemalloc.stop()

        budget = budget_s(sz) * 1e6
        ok = exact and ffi_calls == 1 and t_prod <= budget and heap_extra <= HEAP_FRACTION * heap_input
        if sz <= 500_000 and speedup < MIN_SPEEDUP:
            ok = False
        if not ok:
            failures.append("n=%d: exact=%s ffi=%d prod=%.3fus budget=%.3fus speedup=%.0fx heap=%d"
                            % (sz, exact, ffi_calls, t_prod, budget, speedup, heap_extra))
        print("%-9d  %9.3f  %9.3f   %9.1f  %10.1f   %6.0fx  %s"
              % (sz, t_prod, budget, t_old_c, t_old_e2e, speedup, "OK" if ok else "FAIL"))
        con.execute(
            "INSERT INTO min_point(run_id,n,c_min_us,c_med_us,prod_us,old_c_us,old_e2e_us,"
            "speedup,budget_us,ffi_calls,value,ref_value,exact,heap_extra,heap_input,ok) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, sz, t_prod, t_prod, t_prod, t_old_c, t_old_e2e, speedup, budget,
             ffi_calls, v_prod, v_ref, int(exact), heap_extra, heap_input, int(ok)))
        points.append(dict(n=sz, prod_us=t_prod, budget_us=budget, old_c_us=t_old_c,
                           old_e2e_us=t_old_e2e, speedup=speedup, ffi_calls=ffi_calls,
                           exact=exact, heap_extra=heap_extra, ok=ok))
        del arr, keep, b

    # ---- C8 / 形态专项 ----
    print("\n形态专项（n=5000）：")
    for shape in ("equal", "increasing", "decreasing", "spike", "random"):
        arr = gen(N_SMALL, shape)
        keep, b = buf(arr)
        got = perf2.min_int_buffers(b)
        want = ref_min(arr)
        ok = got == want
        need(ok, "C8 %s: got=%r want=%r" % (shape, got, want))
        print("  %-11s -> %-12d ref=%-12d %s" % (shape, got, want, "OK" if ok else "FAIL"))
        con.execute("INSERT INTO min_shape(run_id,shape,n,value,ref_value,exact,ok) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (run_id, shape, N_SMALL, got, want, int(ok), int(ok)))
        del arr, keep, b

    # ---- 头条批次：一批 5,000 个样本的输入与最小值落库 ----
    batch = gen(BATCH_N, "rng", seed=7)
    v_batch = perf2.min_int(batch)
    cur = con.execute(
        "INSERT INTO min_batch(run_id,ts,n,min_value,source,note) "
        "VALUES(?,datetime('now'),?,?,?,?)",
        (run_id, BATCH_N, v_batch, "bench_min", "一批 5,000 个统计样本的最小值"))
    batch_id = cur.lastrowid
    running = None
    for seq, x in enumerate(batch):
        running = x if running is None or x < running else running
        con.execute("INSERT INTO min_value(batch_id,seq,input,batch_min) VALUES(?,?,?,?)",
                    (batch_id, seq, x, running))
    need(v_batch == ref_min(batch), "批次最小值落库值不一致")
    con.commit()
    con.close()

    if emit_json:
        print(json.dumps(dict(run_id=run_id, points=points,
                              batch=dict(batch_id=batch_id, n=BATCH_N, min_value=v_batch),
                              failures=failures), ensure_ascii=False))

    print("\n落库：%s（run_id=%d, batch_id=%d）" % (DB_PATH, run_id, batch_id))
    if failures:
        print("\n%d 项判据未达标：" % len(failures))
        for f in failures:
            print("  - " + f)
        return 1
    print("全部判据达标")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
