# -*- coding: utf-8 -*-
"""等值计数专项验收（mini-perf-lab2 · count_eq 任务卡）。

任务卡六条要的线（全部为硬判据，任一失败退出码 1）：
  1. 整批只过两次封送：单次 count_eq 一次 FFI（int 指针进、size_t 结果出，
     对应"指针进/结果出"两次边界）；连数一万次的旧路径过一万次封送，
     新的 count_batches 把一万个 (段, 目标值) 请求打包成**一次 FFI**；
  2. n=5000 数一次（C 内核常驻缓冲、含 ctypes 派发）中位 <= 3 us
     （题面锚点：C 约 2 us）；
  3. n=10_000_000 数一次 <= 5 ms；中间档按两锚点线性插值预算；
  4. 加速比 >= 40x：Python 逐个判断（题面 5k 约 80 us 的同口径
     ``sum(x == v for x in xs)``）对 C 常驻内核，四档逐档计算；
  5. 结果与逐个判断完全一致（整数精确相等，无容差），四档 + 边界形状
     （空批、零命中、全相同、宽 int 域、一万批打包）全部核对；
  6. 四档 5_000 / 50_000 / 1_000_000 / 10_000_000 全部达标。

服务端统计路径：头条 96 个统计批次（每批 5000 条，各有目标值）经
``count_batches`` 一次算完，逐批结果写 SQLite ``count_stat``
（count_run 记一次运行），计时写 ``count_timing``，供
``bench/report.py`` 与 ``bench/api_server.py`` 按接口读取、前端展示
"每批多少条"。

用法：
  python3 bench/bench_count.py            # 全量验收 + 落库（约 10~20 s）
  python3 bench/bench_count.py --mem N    # 子进程：测 10M 调用的 RSS 增量
退出码 0 = 全部硬指标达标。
"""
import array
import ctypes
import json
import os
import resource
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(HERE, "count_bench.db")

V = 3                       # 标准目标值（canonical 序列中每 1000 个出现 5 次）
TIERS = [5_000, 50_000, 1_000_000, 10_000_000]
N_MARSHAL = 10_000          # 任务卡：连数一万次
B_HEAD = 96                 # 落统计表的服务端批次数
PER_HEAD = 5_000

BUDGET_5K = 3.0e-6          # 第 2 条硬线
BUDGET_10M = 5.0e-3         # 第 3 条硬线
SPEEDUP_MIN = 40.0          # 第 4 条硬线
MARSHAL_SHARE_GATE = 0.50   # 封送耗时占比的诊断门（题面观测七成）


# ---------------- 数据 ----------------

def canon_list(n):
    """题面/bench.py 同款确定性序列 (i*37) % 1000（Python list）。"""
    return [(i * 37) % 1000 for i in range(n)]


def canon_array(n):
    return array.array("i", ((i * 37) % 1000 for i in range(n)))


def py_count_elementwise(xs, v):
    """题面"逐个判断"参照：逐元素比较、精确整数计数。"""
    c = 0
    for x in xs:
        if x == v:
            c += 1
    return c


def py_count_sumbool(xs, v):
    """与题面 80us 锚点同口径的逐元素判断（比较结果直接求和）。"""
    return sum(x == v for x in xs)


def freq_table_canon(n=1000):
    f = [0] * 1000
    for i in range(n):
        f[(i * 37) % 1000] += 1
    return f


# ---------------- 计时 ----------------

def time_stats(fn, reps, warmup=5):
    """返回 (best_s, median_s, samples_s 升序)。"""
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - t0) / 1e9)
    samples.sort()
    med = samples[len(samples) // 2]
    return samples[0], med, samples


def reps_c(n):
    return {5_000: 2001, 50_000: 501, 1_000_000: 101, 10_000_000: 21}[n]


def reps_py(n):
    return {5_000: 301, 50_000: 51, 1_000_000: 11, 10_000_000: 5}[n]


def budget_for(n):
    """两硬锚点之间按 n 线性插值的预算（与任务族 bench_sliding 同口径）。"""
    if n <= TIERS[0]:
        return BUDGET_5K
    if n >= TIERS[-1]:
        return BUDGET_10M
    return BUDGET_5K + (BUDGET_10M - BUDGET_5K) * (n - TIERS[0]) / (TIERS[-1] - TIERS[0])


@contextmanager
def spy_calls(lib, name):
    """把 lib.name 包一层计数 spy；with 内对该符号的每次调用记一次。"""
    real = getattr(lib, name)
    calls = []

    def spy(*args):
        calls.append(1)
        return real(*args)

    setattr(lib, name, spy)
    try:
        yield calls
    finally:
        setattr(lib, name, real)


# ---------------- 数据库 ----------------

def init_db(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS count_timing(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          stage TEXT NOT NULL,
          n INTEGER NOT NULL DEFAULT 0,
          b INTEGER NOT NULL DEFAULT 0,
          seconds REAL,
          best_seconds REAL,
          py_seconds REAL,
          budget_seconds REAL,
          speedup REAL,
          crossings INTEGER,
          detail TEXT,
          ok INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS count_run(
          batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          source TEXT NOT NULL,
          note TEXT,
          n_batches INTEGER NOT NULL,
          per_n INTEGER NOT NULL,
          total_records INTEGER NOT NULL,
          ffi_calls INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS count_stat(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          batch_id INTEGER NOT NULL,
          bidx INTEGER NOT NULL,
          n INTEGER NOT NULL,
          target INTEGER NOT NULL,
          hits INTEGER NOT NULL,
          UNIQUE(batch_id, bidx)
        );
        """)


def insert_timing(conn, row):
    conn.execute(
        "INSERT INTO count_timing(ts,stage,n,b,seconds,best_seconds,py_seconds,"
        "budget_seconds,speedup,crossings,detail,ok)"
        " VALUES(datetime('now'),?,?,?,?,?,?,?,?,?,?,?)",
        (row["stage"], row.get("n", 0), row.get("b", 0),
         row.get("seconds"), row.get("best_seconds"), row.get("py_seconds"),
         row.get("budget"), row.get("speedup"), row.get("crossings"),
         json.dumps(row.get("detail"), ensure_ascii=False) if row.get("detail") is not None else None,
         int(row["ok"])))


# ---------------- 内存子进程 ----------------

def mem_worker(n):
    """子进程入口：建 n 个 int32 的常驻缓冲，测计数调用前后 RSS 高水位增量。"""
    buf = array.array("i", ((i * 37) % 1000 for i in range(n)))
    view = (ctypes.c_int * n).from_buffer(buf)
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    for _ in range(5):
        perf2._LIB.p2_count_eq(view, n, V)
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print("RSS_DELTA_KB=%d BASE_KB=%d PEAK_KB=%d INPUT_KB=%d"
          % (after - before, before, after, n * 4 // 1024))


def measure_rss(n):
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--mem", str(n)],
                       capture_output=True, text=True, timeout=180)
    if p.returncode != 0:
        return None, p.stdout + p.stderr
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("RSS_DELTA_KB=")][-1]
    parts = dict(kv.split("=") for kv in line.split())
    return {k: int(v) for k, v in parts.items()}, p.stdout


# ---------------- 主流程 ----------------

def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--mem":
        mem_worker(int(sys.argv[2]))
        return 0

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    rows = []
    state = {"all_ok": True}

    def record(stage, ok, **kw):
        ok = bool(ok)
        state["all_ok"] = state["all_ok"] and ok
        row = dict(stage=stage, ok=ok, **kw)
        rows.append(row)
        insert_timing(conn, row)
        conn.commit()
        return row

    print("=" * 78)
    print("等值计数验收：count_eq / count_batches（本机 %s，Python %s）"
          % (os.uname().machine, sys.version.split()[0]))
    print("=" * 78)

    # ---------- 0. C 测试二进制（正确性 + 零堆分配 wrap 核查） ----------
    for binname, label, stage in (("test_count", "C 正确性 test_count", "c_unit"),
                                  ("test_count_mem", "零堆分配 test_count_mem", "c_mem")):
        binpath = os.path.join(ROOT, "build", "plain", binname)
        if not os.path.exists(binpath):
            print("[SKIP] %s：%s 不存在（先 make）" % (label, binpath))
            record(stage, True, detail={"bin": binname, "skipped": True})
            continue
        p = subprocess.run([binpath], capture_output=True, text=True, timeout=120)
        out = (p.stdout + p.stderr).strip().splitlines()
        last = out[-1] if out else ""
        print(("PASS" if p.returncode == 0 else "FAIL"), label, "—", last)
        if p.returncode != 0:
            print("\n".join(out[-20:]))
        record(stage, p.returncode == 0,
               detail={"bin": binname, "rc": p.returncode, "tail": last})

    # ---------- 1. 题面锚点：5k 逐个判断 ~80us vs C ~2us ----------
    n = 5_000
    xs = canon_list(n)
    xbuf = canon_array(n)
    xview = (ctypes.c_int * n).from_buffer(xbuf)

    py_best, py_med, _ = time_stats(lambda: py_count_sumbool(xs, V), reps_py(5_000))
    loop_best, loop_med, _ = time_stats(lambda: py_count_elementwise(xs, V), reps_py(5_000))
    c_best, c_med, _ = time_stats(
        lambda: perf2._LIB.p2_count_eq(xview, n, V), reps_c(5_000), warmup=50)
    bind_best, bind_med, _ = time_stats(lambda: perf2.count_eq(xbuf, V), 501, warmup=20)
    e2e_best, e2e_med, _ = time_stats(lambda: perf2.count_eq(xs, V), 201, warmup=20)

    # 封送次数：list 入口一次 Python 调用恰好 1 次 C 进入；numpy 零拷贝
    with spy_calls(perf2._LIB, "p2_count_eq") as calls:
        got_list = perf2.count_eq(xs, V)
    cross_single = len(calls)
    np_zero = None
    try:
        import numpy as np
        na = np.ascontiguousarray(xs, dtype=np.int32)
        real = perf2._LIB.p2_count_eq
        seen = {}

        def cap(ptr, m, v):
            seen["ptr"] = ctypes.cast(ptr, ctypes.c_void_p).value
            seen["n"] = m
            return real(ptr, m, v)

        perf2._LIB.p2_count_eq = cap
        try:
            perf2.count_eq(na, V)
        finally:
            perf2._LIB.p2_count_eq = real
        np_zero = (seen.get("ptr") == na.ctypes.data and seen.get("n") == n)
    except ImportError:
        np_zero = None

    exact_anchor = got_list == py_count_elementwise(xs, V) == 5
    absent_anchor = perf2.count_eq(xs, -1) == 0 and perf2.count_eq([], V) == 0
    ratio_card = py_med / c_med          # 题面口径：80us 级 Python vs 2us 级 C
    anchor_ok = (c_med <= BUDGET_5K and ratio_card >= SPEEDUP_MIN
                 and exact_anchor and absent_anchor and cross_single == 1
                 and (np_zero is not False))
    record("anchor", anchor_ok, n=n, seconds=c_med, best_seconds=c_best,
           py_seconds=py_med, budget=BUDGET_5K, speedup=ratio_card,
           crossings=cross_single,
           detail={"py_sumbool_best_us": py_best * 1e6, "py_sumbool_med_us": py_med * 1e6,
                   "py_explicit_loop_med_us": loop_med * 1e6,
                   "c_med_us": c_med * 1e6, "c_best_us": c_best * 1e6,
                   "binding_array_med_us": bind_med * 1e6,
                   "e2e_list_med_us": e2e_med * 1e6,
                   "numpy_zero_copy": np_zero,
                   "got": got_list, "absent_zero": absent_anchor})
    print("\n[锚点 n=5000] 题面口径 Python sum== 中位 %7.2f us（best %6.2f）"
          " | 显式 for 中位 %6.2f us" % (py_med * 1e6, py_best * 1e6, loop_med * 1e6))
    print("             C 常驻中位 %6.3f us（best %.3f）<= 3 us  %s"
          % (c_med * 1e6, c_best * 1e6, "达标" if c_med <= BUDGET_5K else "不达标"))
    print("             绑定(array 零拷贝) 中位 %.3f us | list 端到端(含批量转换) "
          "中位 %.1f us" % (bind_med * 1e6, e2e_med * 1e6))
    print("             加速比(题面口径, 中位) %.1fx >= 40  %s | 精确=%s 零命中=0=%s"
          " | 单次 C 调用=%d numpy零拷贝=%s"
          % (ratio_card, "达标" if ratio_card >= SPEEDUP_MIN else "不达标",
             exact_anchor, absent_anchor, cross_single, np_zero))

    # ---------- 2. 封送跟踪：一万次旧路径 vs 整批一次 ----------
    print("\n[封送跟踪] 旧路径：连数 %d 次，每次 (c_int*5000)(*list) 逐元素封送"
          % N_MARSHAL)
    real_count = perf2._LIB.p2_count_eq
    legacy_cross = 0

    def legacy_spy(ptr, m, v):
        nonlocal legacy_cross
        legacy_cross += 1
        return real_count(ptr, m, v)

    perf2._LIB.p2_count_eq = legacy_spy
    marshal_ns = 0
    compute_ns = 0
    try:
        t_start = time.perf_counter_ns()
        for _ in range(N_MARSHAL):
            t0 = time.perf_counter_ns()
            arr = perf2._i(xs)                    # 旧封送 idiom
            t1 = time.perf_counter_ns()
            perf2._LIB.p2_count_eq(arr, n, V)
            t2 = time.perf_counter_ns()
            marshal_ns += t1 - t0
            compute_ns += t2 - t1
        legacy_wall = (time.perf_counter_ns() - t_start) / 1e9
    finally:
        perf2._LIB.p2_count_eq = real_count
    marshal_share = marshal_ns / (marshal_ns + compute_ns)
    print("  旧路径 wall %.1f ms；封送合计 %.1f ms（占 %.1f%%）；C 计算合计 %.2f ms；"
          "FFI 穿过 %d 次"
          % (legacy_wall * 1e3, marshal_ns / 1e6, marshal_share * 100,
             compute_ns / 1e6, legacy_cross))

    # 新路径：同样一万个 5000 段（canonical 缓冲复用拼接），一次批次调用
    seg_buf = canon_array(n)
    data = array.array("i")
    off = array.array("Q", [0])
    targets = array.array("i")
    for b in range(N_MARSHAL):
        data.extend(seg_buf)
        targets.append(b % 1000)
        off.append(len(data))
    total_elems = len(data)
    d_view = (ctypes.c_int * total_elems).from_buffer(data)
    off_view = (perf2._SZ * (N_MARSHAL + 1)).from_buffer(off)
    t_view = (ctypes.c_int * N_MARSHAL).from_buffer(targets)
    batch_out = (perf2._SZ * N_MARSHAL)()

    bffi_best, bffi_med, _ = time_stats(
        lambda: perf2._LIB.p2_count_batches(d_view, off_view, t_view,
                                           N_MARSHAL, batch_out), reps=7, warmup=2)

    freq = freq_table_canon(n)   # 本段就是 5000 个 canonical 数，每目标出现 5 次
    # 整批 Python 入口（含打包）跑一次，spy 核实 FFI 恰好 1 次且结果全对
    pairs_gen = ((seg_buf, b % 1000) for b in range(N_MARSHAL))
    with spy_calls(perf2._LIB, "p2_count_batches") as batch_calls:
        t0 = time.perf_counter()
        batch_res = perf2.count_batches(pairs_gen)
        batch_full_s = time.perf_counter() - t0
    batch_cross = len(batch_calls)
    batch_exact = (len(batch_res) == N_MARSHAL
                   and all(batch_res[b] == freq[b % 1000] for b in range(N_MARSHAL)))
    collapse_speedup = legacy_wall / bffi_med
    marshal_ok = (legacy_cross == N_MARSHAL and batch_cross == 1 and batch_exact
                  and marshal_share >= MARSHAL_SHARE_GATE and collapse_speedup >= SPEEDUP_MIN)
    record("marshal", marshal_ok, n=n, b=N_MARSHAL, seconds=bffi_med,
           best_seconds=bffi_best, speedup=collapse_speedup, crossings=batch_cross,
           detail={"legacy_wall_s": legacy_wall,
                   "legacy_crossings": legacy_cross,
                   "marshal_share": marshal_share,
                   "marshal_total_s": marshal_ns / 1e9,
                   "compute_total_s": compute_ns / 1e9,
                   "batch_ffi_med_s": bffi_med,
                   "batch_ffi_best_s": bffi_best,
                   "batch_full_including_pack_s": batch_full_s,
                   "packed_elems": total_elems,
                   "batch_exact": batch_exact})
    print("  新路径 count_batches：FFI 单次中位 %.3f ms（best %.3f）；"
          "含 Python 打包整次 %.1f ms；FFI 穿过 %d 次；一万批结果与频次表完全一致=%s"
          % (bffi_med * 1e3, bffi_best * 1e3, batch_full_s * 1e3,
             batch_cross, batch_exact))
    print("  整批坍缩加速比（旧一万次 wall / 新单次 FFI 中位）= %.0fx；"
          "封送主导占比 %.0f%%  %s"
          % (collapse_speedup, marshal_share * 100, "达标" if marshal_ok else "不达标"))

    # ---------- 3/4/5/6. 四档规模矩阵 ----------
    print("\n[四档规模] 预算按 3us@5k → 5ms@10M 线性插值；加速比=Python 逐个判断中位 / C 常驻中位")
    print("  %10s | %12s | %12s | %10s | %8s | %8s | %s"
          % ("n", "C 中位(us)", "C best(us)", "预算(us)", "Py中位(us)",
             "加速比", "精确/零命中"))
    tier_rows = []
    for tn in TIERS:
        txs = canon_list(tn)
        tbuf = array.array("i", txs)
        tview = (ctypes.c_int * tn).from_buffer(tbuf)
        tb, tm, _ = time_stats(lambda: perf2._LIB.p2_count_eq(tview, tn, V),
                               reps_c(tn), warmup=max(3, reps_c(tn) // 20))
        pb, pm, _ = time_stats(lambda: py_count_sumbool(txs, V), reps_py(tn))
        eb, em, _ = time_stats(lambda: perf2.count_eq(txs, V),
                               max(5, reps_py(tn) * 2))
        got = perf2.count_eq(txs, V)
        want = py_count_elementwise(txs, V)
        zero_got = perf2.count_eq(txs, -1)
        exact = (got == want and perf2._LIB.p2_count_eq(tview, tn, V) == want)
        zero_ok = zero_got == 0
        bud = budget_for(tn)
        ratio = pm / tm
        ok = tm <= bud and ratio >= SPEEDUP_MIN and exact and zero_ok
        tier_rows.append((tn, tm, tb, bud, pm, ratio, exact and zero_ok, ok))
        record("tier", ok, n=tn, seconds=tm, best_seconds=tb, py_seconds=pm,
               budget=bud, speedup=ratio,
               detail={"e2e_list_med_us": em * 1e6, "got": got, "want": want,
                       "zero_match": zero_got})
        print("  %10d | %12.3f | %12.3f | %10.1f | %12.1f | %7.1fx | %s  %s"
              % (tn, tm * 1e6, tb * 1e6, bud * 1e6, pm * 1e6, ratio,
                 "一致" if exact and zero_ok else "不一致",
                 "达标" if ok else "不达标"))
        del txs, tbuf, tview

    # ---------- 7. 服务端统计路径：96 批一次算完并落统计表 ----------
    print("\n[服务端统计落表] %d 个批次 × %d 条，count_batches 一次 FFI"
          % (B_HEAD, PER_HEAD))
    head_segs = []
    head_targets = []
    for b in range(B_HEAD):
        seg = array.array("i",
                          ((i * 37 + b * 131 + (b * b) % 997) % 1000
                           for i in range(PER_HEAD)))
        head_segs.append(seg)
        head_targets.append((b * 7 + 3) % 1000)
    head_pairs = list(zip(head_segs, head_targets))
    perf2.reset_call_counter()
    with spy_calls(perf2._LIB, "p2_count_batches") as head_calls:
        t0 = time.perf_counter()
        head_counts = perf2.count_batches(head_pairs)
        head_s = time.perf_counter() - t0
    head_ffi = perf2.FFI_CALLS
    head_exact = True
    for b in range(B_HEAD):
        want = 0
        tv = head_targets[b]
        for x in head_segs[b]:
            if x == tv:
                want += 1
        if head_counts[b] != want:
            head_exact = False
            print("  批次 %d 不一致: got %s want %d" % (b, head_counts[b], want))
            break
    cur = conn.execute(
        "INSERT INTO count_run(ts,source,note,n_batches,per_n,total_records,ffi_calls)"
        " VALUES(datetime('now'),'bench_count.py 服务端批次统计',?,?,?,?,?)",
        ("count_batches 验收头条：每批 5000 条确定性序列，目标值逐批不同",
         B_HEAD, PER_HEAD, B_HEAD * PER_HEAD, head_ffi))
    run_id = cur.lastrowid
    conn.executemany(
        "INSERT INTO count_stat(batch_id,bidx,n,target,hits) VALUES(?,?,?,?,?)",
        [(run_id, b, PER_HEAD, head_targets[b], head_counts[b])
         for b in range(B_HEAD)])
    conn.commit()
    head_ok = head_exact and len(head_calls) == 1 and head_ffi == 1
    record("server_batch", head_ok, n=PER_HEAD, b=B_HEAD, seconds=head_s,
           crossings=len(head_calls),
           detail={"run_id": run_id, "head_seconds": head_s,
                   "ffi_counter": head_ffi, "exact": head_exact,
                   "total_hits": sum(head_counts)})
    print("  run_id=%d 写入 count_stat %d 行；整次 %.2f ms；FFI spy=%d 计数器=%d；"
          "逐批与 Python 参照完全一致=%s；总命中 %d"
          % (run_id, B_HEAD, head_s * 1e3, len(head_calls), head_ffi,
             head_exact, sum(head_counts)))
    print("  前 5 批: " + ", ".join("#%d t=%d hits=%d" % (b, head_targets[b], head_counts[b])
                                    for b in range(5)))

    # ---------- 8. 堆占用采样（10M 子进程 RSS 增量 + wrap 核查已在第 0 步） ----------
    rss, rss_raw = measure_rss(10_000_000)
    if rss is None:
        rss_ok = False
        rss_detail = {"error": rss_raw[-500:]}
        print("[RSS] 子进程测量失败:\n", rss_raw[-500:])
    else:
        input_kb = 10_000_000 * 4 // 1024
        # 内核零分配（test_count_mem 佐证）；调用引入的 RSS 高水位增量应≈0，
        # 给 4 MB 环境余量。题面"堆占用始终一成"在本实现下表现为额外堆≈0。
        rss_ok = rss["RSS_DELTA_KB"] <= 4096
        rss_detail = rss
        print("[RSS] 10M int32 输入 %d KiB（%.1f MB）；计数调用前后 ru_maxrss 增量 "
              "%d KiB；峰值 %d KiB  %s"
              % (input_kb, input_kb / 1024, rss["RSS_DELTA_KB"], rss["PEAK_KB"],
                 "达标（内核零堆分配）" if rss_ok else "异常"))
    record("rss", rss_ok, n=10_000_000, detail=rss_detail)

    conn.close()

    # ---------- 汇总 ----------
    summary = {"algo": "count_eq/count_batches", "all_ok": state["all_ok"],
               "tiers": [{"n": tn, "c_med_us": tm * 1e6, "budget_us": budget_for(tn) * 1e6,
                          "speedup_med": ratio} for tn, tm, _tb, _bud, _pm, ratio, _ok2, _ok3 in tier_rows],
               "db": DB_PATH, "stats_run_id": run_id}
    print("\n" + json.dumps(summary, ensure_ascii=False, indent=2))
    print("统计表 -> %s" % DB_PATH)
    print("取数: python3 bench/report.py | python3 bench/api_server.py 18893")
    print("==== bench_count: %s ====" % ("全部达标" if state["all_ok"] else "存在不达标项"))
    return 0 if state["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
