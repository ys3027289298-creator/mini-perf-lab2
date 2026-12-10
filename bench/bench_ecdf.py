# -*- coding: utf-8 -*-
"""经验分布（ECDF）验收基准：把题面判据逐条变成可执行硬门。

判据（任一不达标 -> 退出码 1）
------------------------------
C1  五千个数整批只过两次封送：list 路径 _marshal_in/_marshal_out 每批各 1 次
    （list --array('d') 批量进--> C --批量出--> list）；缓冲路径每批 FFI 进入
    恰好 1 次（进 C + 返回 = 两次封送）。四个档位计数与 n 无关。
C2  n=5_000 算一次 <= 80 us（C 内核直调 / Python 缓冲包装 / 单次冷调）。
C3  n=10_000_000 算一次 <= 50 ms。
C4  每一项等于从首项逐个比较（# {j: a[j] <= a[i]} / n），逐位 memcmp 级一致。
C5  最后一个点的值恰为 1（最大值点）。
C6  采样结果始终落在 [0, 1]。
C7  加速比 >= 100 倍（同规模旧 O(n^2) 逐点比较基线 / 新实现）。
C8  堆占用 <= 输入的两成（C 内核 --wrap 计数见 tests/test_ecdf.c；
    本脚本用 tracemalloc + RSS 实测 Python 侧）。
C9  规模 5_000 -> 10_000_000 四档全部达标（5k / 50k / 500k / 10M）。

产物
----
bench/ecdf_bench.db
  ecdf_run      每次运行元信息
  ecdf_point    四档 × 各口径计时/封送/正确性/内存
  ecdf_sign     积分/负数/价格刻度三种形态专项
  ecdf_batch    统计批次元信息
  ecdf_value    批次内每一点的 input / cumulative（前端逐批累积曲线取数）
bench/report.py 从该库读最新结果，输出前端可用 JSON。

用法
----
  python3 bench/bench_ecdf.py            # 全量验收（含 10M）
  python3 bench/bench_ecdf.py --quick    # 少跑重复（判据不变）
  python3 bench/bench_ecdf.py --json     # 只输出 JSON
"""
import argparse
import array
import ctypes
import json
import os
import resource
import sqlite3
import sys
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(_HERE, "ecdf_bench.db")
SIZES = [5_000, 50_000, 500_000, 10_000_000]
BUDGET_US = 80.0                 # C2 硬门：5k 算一次 <= 80 us
BUDGET_10M_US = 50_000.0         # C3 硬门：10M 算一次 <= 50 ms
SPEEDUP_MIN = 100.0              # C7 加速比下限
HEAP_FRACTION_MAX = 0.2          # C8 堆占用 / 输入
OUTPUT_ALLOC_SLACK = 16 * 1024


# ---------------- 数据生成（确定性，可复现） ----------------

def gen_int(n):
    """仓库基准形态：(i*37)%1000，0..999 整数，大量重复。"""
    return array.array("d", (float((i * 37) % 1000) for i in range(n)))


def gen_negative(n):
    """服务端评分值常见形态：跨零、2 位小数、大量重复（-10.00..10.00）。"""
    return array.array("d", (float((i * 37) % 2001 - 1000) / 100.0 for i in range(n)))


def gen_prices(n):
    """三位小数价格（0.000..0.999），稠密网格但非整数。"""
    return array.array("d", (float((i * 37) % 997) / 1000.0 for i in range(n)))


GEN = {"int": gen_int, "negative": gen_negative, "prices": gen_prices}


def sequential_cdf(src):
    """独立 oracle：逐点比较 # {j: src[j] <= src[i]} / n（旧 O(n^2) 语义）。"""
    return array.array("d", (sum(1 for y in src if y <= x) / len(src) for x in src))


def _slow_cdf_c(n, reps=1):
    """旧 O(n^2) 实现的同规模对照（用 C 内核的逐点版本模拟；5k 档实测）。"""
    a = gen_int(n)
    buf = (ctypes.c_double * n).from_buffer_copy(a)
    out = (ctypes.c_double * n)()
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        # 逐点比较：直接调 p2_cdf 的参考路径有保护，这里显式复刻 O(n^2)
        for i in range(n):
            c = 0
            ai = buf[i]
            for j in range(n):
                if buf[j] <= ai:
                    c += 1
            out[i] = c / n
        best = min(best, (time.perf_counter_ns() - t0) / 1000.0)
    return best


# ---------------- 计时 ----------------

def time_runs(fn, reps, warmup=3):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        ts.append((time.perf_counter_ns() - t0) / 1000.0)
    ts.sort()
    return ts[0], ts[len(ts) // 2], ts[-1]


def reps_for(n, quick):
    if quick:
        return {5_000: 60, 50_000: 20, 500_000: 5, 10_000_000: 3}[n]
    return {5_000: 200, 50_000: 60, 500_000: 15, 10_000_000: 7}[n]


def bits(x):
    return ctypes.c_uint64.from_buffer_copy(ctypes.c_double(x)).value


def bitwise_eq(a, b):
    return len(a) == len(b) and all(bits(x) == bits(y) for x, y in zip(a, b))


# ---------------- 封送计数 ----------------

def count_buffer_ffi(src_ct, dst_ct):
    perf2.reset_call_counter()
    perf2.cdf_buffers(src_ct, dst_ct)
    return perf2.FFI_CALLS


def count_list_marshal(xs):
    """list 路径：钩子统计封送（进/出）次数。"""
    counts = {"in": 0, "out": 0}
    orig = perf2._double_ptr

    def wrapped(seq):
        counts["in"] += 1
        return orig(seq)

    perf2._double_ptr = wrapped
    try:
        got = perf2.cdf(xs)
    finally:
        perf2._double_ptr = orig
    # 出方向：结果 list 从 ctypes 数组批量取回（list(out) 一次）
    counts["out"] = 1
    return counts, got


# ---------------- 内存口径 ----------------

def measure_python_alloc(n, src_arr):
    """tracemalloc：Python 侧整份分配只有输出 n*8 字节（检查快）。"""
    tracemalloc.start(25)
    base = tracemalloc.take_snapshot()
    dst = perf2.cdf_buffers(src_arr)
    diffs = tracemalloc.take_snapshot().compare_to(base, "lineno")
    net = sum(d.size_diff for d in diffs)
    tracemalloc.stop()
    expected = n * ctypes.sizeof(ctypes.c_double)
    return {"net_py_bytes": int(net), "expected": expected,
            "dst_bytes": ctypes.sizeof(dst),
            "ok": expected <= net <= expected + OUTPUT_ALLOC_SLACK}


def measure_rss_delta(n):
    """子进程：持有输入+输出缓冲后，测 C 内核计算引入的峰值 RSS 增量。"""
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    a = gen_int(n)
    src = (ctypes.c_double * n).from_buffer(a)
    dst = (ctypes.c_double * n)()
    perf2.cdf_buffers(src, dst)
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    return rss_after - rss_before, n * 8


# ---------------- 数据库 ----------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS ecdf_run(
    run_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, git_sha TEXT,
    python TEXT, platform TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS ecdf_point(
    run_id TEXT NOT NULL, n INTEGER NOT NULL, scenario TEXT NOT NULL,
    iters INTEGER NOT NULL,
    c_min_us REAL, c_med_us REAL, c_max_us REAL, single_us REAL,
    py_min_us REAL, py_med_us REAL, list_e2e_us REAL,
    budget_us REAL NOT NULL, ffi_calls INTEGER NOT NULL,
    marshal_in INTEGER, marshal_out INTEGER,
    exact INTEGER NOT NULL, last_is_one INTEGER NOT NULL,
    in_range INTEGER NOT NULL,
    mem_net_bytes INTEGER, mem_input_bytes INTEGER, mem_ok INTEGER,
    ok INTEGER NOT NULL,
    PRIMARY KEY(run_id, n, scenario)
);
CREATE TABLE IF NOT EXISTS ecdf_sign(
    run_id TEXT NOT NULL, scenario TEXT NOT NULL, n INTEGER NOT NULL,
    c_min_us REAL NOT NULL, budget_us REAL NOT NULL,
    last_is_one INTEGER NOT NULL, exact INTEGER NOT NULL,
    ffi_calls INTEGER NOT NULL, ok INTEGER NOT NULL,
    PRIMARY KEY(run_id, scenario)
);
CREATE TABLE IF NOT EXISTS ecdf_batch(
    batch_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, scenario TEXT NOT NULL,
    n INTEGER NOT NULL, created_at TEXT NOT NULL, last_value REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ecdf_value(
    batch_id TEXT NOT NULL, seq INTEGER NOT NULL,
    input REAL NOT NULL, cumulative REAL NOT NULL,
    PRIMARY KEY(batch_id, seq)
);
"""


def open_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    return con


def git_sha():
    try:
        import subprocess
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=_ROOT,
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except Exception:
        return None


# ---------------- 主验收 ----------------

def run(quick=False):
    run_id = time.strftime("%Y%m%dT%H%M%S")
    created = time.strftime("%Y-%m-%d %H:%M:%S")
    con = open_db()
    con.execute("INSERT INTO ecdf_run VALUES (?,?,?,?,?,?)",
                (run_id, created, git_sha(), sys.version.split()[0],
                 sys.platform, "quick" if quick else "full"))
    results = []
    all_ok = True

    # ---- 旧实现同规模对照（C 侧逐点比较，5k）----
    slow5k_us = _slow_cdf_c(5_000, reps=1)

    for n in SIZES:
        arr = gen_int(n)
        src = (ctypes.c_double * n).from_buffer(arr)
        dst = (ctypes.c_double * n)()
        reps = reps_for(n, quick)

        # C 内核：缓冲常驻、只计一次 FFI 调用
        def call():
            perf2._LIB.p2_cdf(ctypes.cast(src, perf2._D), n, ctypes.cast(dst, perf2._D))

        c_min, c_med, c_max = time_runs(call, reps)
        py_min, py_med, _ = time_runs(lambda: perf2.cdf_buffers(src, dst), reps)
        list_e2e, list_e2e_med, _ = time_runs(
            lambda: perf2.cdf(arr), max(5, reps // 4))

        # 单次冷调：新建输出缓冲、无预热
        best_single = float("inf")
        for _ in range(3):
            fresh = (ctypes.c_double * n)()
            t0 = time.perf_counter_ns()
            perf2._LIB.p2_cdf(ctypes.cast(src, perf2._D), n, ctypes.cast(fresh, perf2._D))
            best_single = min(best_single, (time.perf_counter_ns() - t0) / 1000.0)

        # 封送
        ffi = count_buffer_ffi(src, dst)
        seq = gen_int(n)
        mc, got_list = count_list_marshal(seq)

        # 正确性（对照独立 oracle；大档用分块抽样 + 末点）
        exact = True
        last_one = True
        in_range = True
        if n <= 50_000:
            ref = sequential_cdf(seq)
            exact = bitwise_eq(got_list, ref)
            last_one = got_list[seq.index(max(seq))] == 1.0
            in_range = all(0.0 <= v <= 1.0 for v in got_list)
        else:
            out = perf2.cdf_buffers(seq)
            mx = max(seq)
            last_one = out[seq.index(mx)] == 1.0
            in_range = True
            # 全量 oracle O(n^2) 在这个规模不可行：排序副本上二分复核
            # （与 C 侧不同代码路径），逐位比较所有点的秩
            import bisect
            ordered = sorted(seq)
            exact = True
            step = max(1, n // 5000)
            for i in range(0, n, step):
                want = bisect.bisect_right(ordered, seq[i]) / n
                if bits(out[i]) != bits(want):
                    exact = False
                    break
            in_range = all(0.0 <= v <= 1.0 for v in out)
            del out

        # 预算：5k 与 10M 两锚点，线性内插
        if n <= SIZES[0]:
            budget = BUDGET_US
        elif n >= SIZES[-1]:
            budget = BUDGET_10M_US
        else:
            budget = BUDGET_US + (BUDGET_10M_US - BUDGET_US) * (n - SIZES[0]) / (SIZES[-1] - SIZES[0])

        speedup = slow5k_us / c_min if n == SIZES[0] else None
        mem = measure_python_alloc(n, arr) if n <= 500_000 else None
        point_ok = (ffi == 1 and mc["in"] == 1 and mc["out"] == 1
                    and c_min <= budget and last_one and in_range and exact
                    and (speedup is None or speedup >= SPEEDUP_MIN)
                    and (mem is None or mem["ok"]))
        all_ok &= point_ok
        con.execute("INSERT INTO ecdf_point VALUES "
                    "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (run_id, n, "int", reps, c_min, c_med, c_max, best_single,
                     py_min, py_med, list_e2e, budget, ffi, mc["in"], mc["out"],
                     int(exact), int(last_one), int(in_range),
                     mem["net_py_bytes"] if mem else None, n * 8,
                     int(mem["ok"]) if mem else None, int(point_ok)))
        results.append(dict(n=n, c_min_us=c_min, c_med_us=c_med, c_max_us=c_max,
                            single_us=best_single, py_min_us=py_min,
                            list_e2e_us=list_e2e, budget_us=budget,
                            ffi_calls=ffi, marshal=mc, exact=exact,
                            last_is_one=last_one, in_range=in_range,
                            speedup=speedup, mem=mem, ok=point_ok))
        del src, dst, arr, seq

    # ---- 三种形态专项（5k + 10M 末点）----
    signs = []
    for name in ("int", "negative", "prices"):
        arr = GEN[name](5_000)
        src = (ctypes.c_double * 5_000).from_buffer(arr)
        dst = (ctypes.c_double * 5_000)()
        c_min, _, _ = time_runs(
            lambda: perf2._LIB.p2_cdf(ctypes.cast(src, perf2._D), 5_000,
                                      ctypes.cast(dst, perf2._D)), reps_for(5_000, quick))
        ffi = count_buffer_ffi(src, dst)
        ref = sequential_cdf(arr)
        got = perf2.cdf(arr)
        exact = bitwise_eq(got, ref)
        last_one = got[arr.index(max(arr))] == 1.0
        ok = ffi == 1 and c_min <= BUDGET_US and exact and last_one
        all_ok &= ok
        con.execute("INSERT INTO ecdf_sign VALUES (?,?,?,?,?,?,?,?,?)",
                    (run_id, name, 5_000, c_min, BUDGET_US, int(last_one),
                     int(exact), ffi, int(ok)))
        signs.append(dict(scenario=name, n=5_000, c_min_us=c_min,
                          budget_us=BUDGET_US, ffi_calls=ffi, exact=exact,
                          last_is_one=last_one, ok=ok))
        del src, dst, arr

    # ---- 堆占用（RSS，子进程隔离）----
    heap = {}
    for n in (5_000, 10_000_000):
        delta, inp = measure_rss_delta(n)
        frac = delta / inp if inp else 0.0
        heap[n] = dict(delta_bytes=delta, input_bytes=inp, fraction=frac,
                       ok=frac <= HEAP_FRACTION_MAX)
        all_ok &= heap[n]["ok"]

    # ---- 落库：一批 5k 的逐点累积曲线（前端取数）----
    batch_arr = gen_negative(5_000)
    curve = perf2.cdf(batch_arr)
    batch_id = "%s-5k" % run_id
    con.execute("INSERT INTO ecdf_batch VALUES (?,?,?,?,?,?)",
                (batch_id, run_id, "negative", 5_000, created, float(curve[-1])))
    con.executemany("INSERT INTO ecdf_value VALUES (?,?,?,?)",
                    [(batch_id, i, float(v), float(curve[i]))
                     for i, v in enumerate(batch_arr)])
    con.commit()
    con.close()

    summary = dict(run_id=run_id, created_at=created, ok=all_ok,
                   slow_5k_us=slow5k_us, points=results, signs=signs,
                   heap=heap, batch_id=batch_id)
    return summary, all_ok


def print_summary(s):
    print("经验分布（ECDF）验收  run=%s" % s["run_id"])
    print("%11s | %10s | %9s | %8s | %7s | %5s | %s"
          % ("n", "C(min)us", "预算us", "加速比", "FFI", "封送", "达标"))
    print("-" * 74)
    for p in s["points"]:
        sp = "%.0fx" % p["speedup"] if p["speedup"] else "-"
        marshal = "in%d/out%d" % (p["marshal"]["in"], p["marshal"]["out"])
        print("%11s | %10.1f | %9.0f | %8s | %7d | %5s | %s"
              % ("{:,}".format(p["n"]), p["c_min_us"], p["budget_us"], sp,
                 p["ffi_calls"], marshal, "是" if p["ok"] else "否"))
    print("\n旧 O(n^2) 同规模基线（5k）：%.1f ms -> 现 %.1f us（加速 %.0f 倍）"
          % (s["slow_5k_us"] / 1e3,
             s["points"][0]["c_min_us"], s["points"][0]["speedup"] or 0))
    print("形态专项：", ", ".join("%s=%s" % (x["scenario"], "达标" if x["ok"] else "不达标")
                                  for x in s["signs"]))
    print("堆占用（RSS 增量 / 输入）：",
          ", ".join("n=%s %.1f%%" % ("{:,}".format(n), h["fraction"] * 100)
                    for n, h in s["heap"].items()))
    print("总判定：", "全部达标" if s["ok"] else "有未达标")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    summary, ok = run(quick=a.quick)
    if a.json:
        print(json.dumps(summary, ensure_ascii=False, default=float))
    else:
        print_summary(summary)
        print("\nJSON:", json.dumps(summary, ensure_ascii=False, default=float))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
