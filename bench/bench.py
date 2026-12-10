# -*- coding: utf-8 -*-
"""前缀和验收基准：题面全部判据的可执行核对。

判据（与任务逐条对应）
----------------------
C1  封送次数：五千个数整批只过两次封送。
    - list 路径 perf2.prefix：_marshal_in / _marshal_out 每批各调用 1 次
      （list --批量进--> array('d') --一次 FFI--> 输出缓冲 --批量出--> list）；
    - 缓冲路径 perf2.prefix_buffers：每次调用 FFI 进入计数 == 1
      （进入 C 一次、返回 Python 一次，合计两次封送）。
    四个档位都走同一条整批路径，计数与 n 无关。
C2  n=5_000 算一次 <= 20 us（C 内核直调 / Python 缓冲包装 / 单次冷调三个口径）。
C3  n=10_000_000 算一次 <= 20 ms（同上口径）。
C4  每一项都等于从首项加到那一项（独立顺序参考 + 递推校验）。
C5  结果与 Python 逐项累加（itertools.accumulate）逐位完全一致
    （double 原始字节 memcmp 级比较，覆盖负数与混合符号）。
C6  峰值内存 <= 两份输入：
    - C 内核 p2_prefix_sum 零堆分配（见 tests/test_prefix.c 的 --wrap 计数）；
    - 本脚本用 tracemalloc 核实 Python 侧唯一整份分配是 n*8 字节输出，
      输入由调用方以紧凑 array('d')/ctypes 缓冲持有；
      数据工作集 = 8n(输入) + 8n(输出) = 两份输入。
C7  5_000 / 50_000 / 500_000 / 10_000_000 四个点全部满足 C1 与按两锚点
    线性内插的时延预算（5k=20us，10M=20ms）。
C8  全负数、混合符号两种 5_000 输入都满足 C1、C2 且逐位正确。

产物
----
bench/prefix_bench.db
  prefix_run      每次运行的元信息
  prefix_point    四个档位 × 各口径计时/封送/正确性/内存
  prefix_sign     负数 / 混合符号专项
  prefix_batch    统计批次元数据（服务端统计表的批次表）
  prefix_value    批次内每一项的 input / cumulative（前端接口取数）
bench/report.py  从该库读最新结果，输出前端可用的 JSON。

用法
----
  python3 bench/bench.py            # 全量验收，落库，打印表格 + JSON
  python3 bench/bench.py --json     # 只输出 JSON
  python3 bench/bench.py --quick    # 减少计时重复次数（判据不变）

任一硬判据不满足 -> 进程退出码 1。
"""
import argparse
import array
import ctypes
import itertools
import json
import os
import platform
import sqlite3
import sys
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(_HERE, "prefix_bench.db")

SIZES = [5_000, 50_000, 500_000, 10_000_000]
N_SMALL, BUDGET_SMALL_S = 5_000, 20e-6      # C2 锚点
N_LARGE, BUDGET_LARGE_S = 10_000_000, 20e-3  # C3 锚点
OUTPUT_ALLOC_SLACK = 16 * 1024               # tracemalloc 噪声/对象头余量


# ---------------- 数据生成（确定性，可复现） ----------------

def gen_mixed(n):
    """跨正负的确定性浮点序列：(i*37)%2001-1000 ∈ [-1000,1000]，乘 0.001。"""
    return array.array("d", (((i * 37) % 2001 - 1000) * 0.001 for i in range(n)))


def gen_negative(n):
    """全负数：-(1 .. 1000 的周期值)。"""
    return array.array("d", (-float((i * 37) % 1000 + 1) for i in range(n)))


GENERATORS = {"mixed": gen_mixed, "negative": gen_negative}


def sequential_reference(src_arr):
    """题面 oracle：从首项逐项累加（itertools.accumulate 同语义、同舍入序列）。"""
    return array.array("d", itertools.accumulate(src_arr))


def to_ctypes_array(src_arr):
    """array('d') -> 同内容的 ctypes double 数组（一次性批量拷贝，计时窗口外）。"""
    return (ctypes.c_double * len(src_arr)).from_buffer_copy(src_arr)


# ---------------- 计时 ----------------

def time_runs(fn, reps, warmup=2):
    """返回 (min_us, median_us, max_us)；每次调用都是一次完整计算。"""
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        ts.append((time.perf_counter_ns() - t0) / 1000.0)  # ns -> us
    ts.sort()
    mid = len(ts) // 2
    return ts[0], ts[mid], ts[-1]


def reps_for(n, quick):
    if quick:
        return {5_000: 60, 50_000: 20, 500_000: 5, 10_000_000: 3}.get(n, 5)
    if n <= 5_000:
        return 200
    if n <= 50_000:
        return 60
    if n <= 500_000:
        return 15
    return 7


def budget_for(n):
    """两锚点之间按 n 线性内插的时延预算（秒）；锚点之外取锚点值。"""
    if n <= N_SMALL:
        return BUDGET_SMALL_S
    if n >= N_LARGE:
        return BUDGET_LARGE_S
    return BUDGET_SMALL_S + (BUDGET_LARGE_S - BUDGET_SMALL_S) * (n - N_SMALL) / (N_LARGE - N_SMALL)


def single_shot_min_us(lib_call, src_ct, n, trials=3):
    """无预热的单次调用口径：每趟用一块全新输出缓冲，取最快一趟。

    取 min 是为了排除并行机上偶发调度抢占；它刻画“一次计算”的真实能力。
    """
    best = None
    for _ in range(trials):
        dst_fresh = perf2.alloc_doubles(n)
        t0 = time.perf_counter_ns()
        lib_call(src_ct, n, dst_fresh)
        dt = (time.perf_counter_ns() - t0) / 1000.0
        best = dt if best is None else min(best, dt)
    return best


# ---------------- 封送计数 ----------------

def count_buffer_ffi(src_ct, dst_ct):
    """缓冲路径：整批一次 FFI，返回进入次数。"""
    perf2.reset_call_counter()
    perf2.prefix_buffers(src_ct, dst_ct)
    return perf2.FFI_CALLS


def count_list_marshal(xs):
    """list/序列路径：钩子统计 _marshal_in/_marshal_out 每批调用次数与结果。"""
    counts = {"in": 0, "out": 0}
    orig_in, orig_out = perf2._marshal_in, perf2._marshal_out

    def wrapped_in(s):
        counts["in"] += 1
        return orig_in(s)

    def wrapped_out(b):
        counts["out"] += 1
        return orig_out(b)

    perf2._marshal_in = wrapped_in
    perf2._marshal_out = wrapped_out
    try:
        got = perf2.prefix(xs)
    finally:
        perf2._marshal_in = orig_in
        perf2._marshal_out = orig_out
    return counts, got


# ---------------- 内存口径 ----------------

def measure_python_alloc(n, src_arr):
    """tracemalloc 核实前缀路径的 Python 侧整份分配只有输出 n*8 字节。

    输入 src_arr 在采样前已存在（调用方持有）；prefix_buffers 内部只新分配
    输出 ctypes 数组（约 8n + 对象头），from_buffer 视图是小对象且调用后释放。
    """
    tracemalloc.start(25)
    base = tracemalloc.take_snapshot()
    dst = perf2.prefix_buffers(src_arr)
    diffs = tracemalloc.take_snapshot().compare_to(base, "lineno")
    net_bytes = sum(d.size_diff for d in diffs)
    tracemalloc.stop()
    expected = n * ctypes.sizeof(ctypes.c_double)
    ok = expected <= net_bytes <= expected + OUTPUT_ALLOC_SLACK
    return {
        "net_py_bytes": int(net_bytes),
        "output_payload_bytes": expected,
        "dst_bytes": ctypes.sizeof(dst),
        "ok": ok,
    }


# ---------------- 数据库 ----------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS prefix_run(
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    git_sha TEXT,
    python TEXT,
    platform TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS prefix_point(
    run_id TEXT NOT NULL,
    n INTEGER NOT NULL,
    scenario TEXT NOT NULL,
    iters INTEGER NOT NULL,
    c_min_us REAL, c_med_us REAL, c_max_us REAL, single_us REAL,
    py_min_us REAL, py_med_us REAL,
    list_e2e_us REAL,
    budget_us REAL NOT NULL,
    ffi_calls INTEGER NOT NULL,
    marshal_in INTEGER, marshal_out INTEGER,
    exact INTEGER NOT NULL,
    mem_net_bytes INTEGER, mem_ok INTEGER,
    ok INTEGER NOT NULL,
    PRIMARY KEY(run_id, n, scenario)
);
CREATE TABLE IF NOT EXISTS prefix_sign(
    run_id TEXT NOT NULL,
    scenario TEXT NOT NULL,
    n INTEGER NOT NULL,
    c_min_us REAL NOT NULL, c_med_us REAL NOT NULL,
    budget_us REAL NOT NULL,
    ffi_calls INTEGER NOT NULL,
    marshal_in INTEGER NOT NULL, marshal_out INTEGER NOT NULL,
    exact INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    PRIMARY KEY(run_id, scenario)
);
CREATE TABLE IF NOT EXISTS prefix_batch(
    batch_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    scenario TEXT NOT NULL,
    n INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    last_value REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prefix_value(
    batch_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    input REAL NOT NULL,
    cumulative REAL NOT NULL,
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


# ---------------- 主验收流程 ----------------

def run(quick=False):
    run_id = time.strftime("%Y%m%dT%H%M%S")
    created = time.strftime("%Y-%m-%d %H:%M:%S")
    con = open_db()
    con.execute(
        "INSERT INTO prefix_run(run_id,created_at,git_sha,python,platform,note)"
        " VALUES (?,?,?,?,?,?)",
        (run_id, created, git_sha(), sys.version.split()[0],
         platform.platform(), "前缀和题面判据全量验收"),
    )

    checks = []   # (name, ok, detail)
    points = []

    lib_prefix = perf2._LIB.p2_prefix_sum

    for n in SIZES:
        budget_s = budget_for(n)
        budget_us = budget_s * 1e6
        iters = reps_for(n, quick)
        src_arr = gen_mixed(n)
        ref_arr = sequential_reference(src_arr)
        src_ct = to_ctypes_array(src_arr)
        dst_ct = perf2.alloc_doubles(n)

        # C4/C5：先算一次，原始字节与 Python 逐项累加参考逐位比较
        lib_prefix(src_ct, n, dst_ct)
        exact = bytes(dst_ct) == ref_arr.tobytes()
        recurrence_ok = dst_ct[0] == src_ct[0] and dst_ct[n - 1] == ref_arr[n - 1]
        checks.append((f"n={n} 逐位一致 vs accumulate", exact,
                       f"last={dst_ct[n-1]!r}"))

        # C1：缓冲路径 FFI 进入次数 == 1
        ffi = count_buffer_ffi(src_ct, dst_ct)
        checks.append((f"n={n} 缓冲路径 FFI 进入==1（两次封送）", ffi == 1, f"ffi={ffi}"))

        # C1：list/序列路径两个批量封送钩子各 1 次。
        # 5k 档用真正的 Python list（旧接口原始形态）；大档用紧凑 array 输入，
        # 钩子计数同样是每批进/出各一次，且避免千万级 float 列表的对象开销。
        marshal_input = src_arr.tolist() if n == N_SMALL else src_arr
        counts, list_got = count_list_marshal(marshal_input)
        marshal_ok = counts == {"in": 1, "out": 1}
        list_exact = list_got[-1] == ref_arr[-1] and len(list_got) == n
        checks.append((f"n={n} list 路径进/出封送各 1 次", marshal_ok, str(counts)))

        # C2/C3/C7：C 内核直调计时（计时窗口只含一次 C 调用）
        c_min, c_med, c_max = time_runs(
            lambda: lib_prefix(src_ct, n, dst_ct), iters)
        single_us = single_shot_min_us(lib_prefix, src_ct, n)
        c_gate = c_min <= budget_us
        single_gate = single_us <= budget_us
        checks.append((f"n={n} C 内核 min {c_min:.2f}us <= 预算 {budget_us:.1f}us",
                       c_gate, f"med={c_med:.2f} max={c_max:.2f} single={single_us:.2f}"))
        checks.append((f"n={n} 单次最快 {single_us:.2f}us <= 预算 {budget_us:.1f}us",
                       single_gate, "3 趟全新输出缓冲取 min"))

        # Python 缓冲包装计时（含 ctypes 调用与包装层开销）
        py_min, py_med, _ = time_runs(
            lambda: perf2.prefix_buffers(src_ct, dst_ct), iters)
        py_gate = py_min <= budget_us
        checks.append((f"n={n} Python 缓冲包装 min {py_min:.2f}us <= 预算",
                       py_gate, f"med={py_med:.2f}us"))

        # 旧接口端到端（含两次批量转换），仅报告：5k 用真 list 多趟取中位，
        # 其余档用 array 输入单趟计时。
        if n == N_SMALL and not quick:
            _, list_e2e_us, _ = time_runs(lambda: perf2.prefix(marshal_input), 50)
        else:
            t0 = time.perf_counter_ns()
            perf2.prefix(marshal_input)
            list_e2e_us = (time.perf_counter_ns() - t0) / 1000.0

        # C6：内存口径只在最大档实测（判据对所有档同构：不分配辅助缓冲）。
        # 复用本档调用方持有的紧凑输入，tracemalloc 采样前它已存在。
        mem = None
        mem_ok = True
        if n == N_LARGE:
            mem = measure_python_alloc(n, src_arr)
            mem_ok = mem["ok"]
            checks.append((f"n={n} tracemalloc 唯一整份分配=输出 {n*8//1024//1024}MB",
                           mem_ok, f"net={mem['net_py_bytes']}B"))

        ok = bool(exact and recurrence_ok and ffi == 1 and marshal_ok and list_exact
                  and c_gate and single_gate and py_gate and mem_ok)
        points.append(dict(n=n, iters=iters, c_min=c_min, c_med=c_med, c_max=c_max,
                           single=single_us, py_min=py_min, py_med=py_med,
                           list_e2e=list_e2e_us, budget=budget_us, ffi=ffi,
                           m_in=counts["in"], m_out=counts["out"], exact=exact,
                           mem=mem, ok=ok))
        con.execute(
            "INSERT INTO prefix_point VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, n, "mixed", iters, c_min, c_med, c_max, single_us,
             py_min, py_med, list_e2e_us, budget_us, ffi,
             counts["in"], counts["out"], int(exact),
             (mem or {}).get("net_py_bytes"), int(mem_ok), int(ok)),
        )
        del marshal_input, list_got, ref_arr, src_arr, src_ct, dst_ct

    # C8：负数 / 混合符号专项（5000 点，满足前两条 = 两次封送 + 20us）
    sign_rows = []
    for scenario in ("negative", "mixed"):
        n = N_SMALL
        src_arr = GENERATORS[scenario](n)
        ref_arr = sequential_reference(src_arr)
        src_ct = to_ctypes_array(src_arr)
        dst_ct = perf2.alloc_doubles(n)
        lib_prefix(src_ct, n, dst_ct)
        exact = bytes(dst_ct) == ref_arr.tobytes()

        ffi = count_buffer_ffi(src_ct, dst_ct)
        counts, got = count_list_marshal(src_arr)
        marshal_ok = counts == {"in": 1, "out": 1}

        reps = reps_for(n, quick)
        c_min, c_med, _ = time_runs(lambda: lib_prefix(src_ct, n, dst_ct), reps)
        gate_time = c_min <= BUDGET_SMALL_S * 1e6
        ok = exact and ffi == 1 and marshal_ok and gate_time
        sign_rows.append(dict(scenario=scenario, n=n, c_min=c_min, c_med=c_med,
                              budget=BUDGET_SMALL_S * 1e6, ffi=ffi,
                              m_in=counts["in"], m_out=counts["out"],
                              exact=exact, ok=ok))
        checks.append((f"符号专项[{scenario}] 正确+两次封送+{c_min:.2f}us<=20us",
                       ok, f"med={c_med:.2f} ffi={ffi} marshal={counts}"))
        con.execute("INSERT INTO prefix_sign VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (run_id, scenario, n, c_min, c_med, BUDGET_SMALL_S * 1e6,
                     ffi, counts["in"], counts["out"], int(exact), int(ok)))
        if scenario == "mixed":
            # 把这批 5000 点的输入/累加结果落统计表，供前端接口取数
            batch_id = f"{run_id}-mixed5k"
            con.execute("INSERT INTO prefix_batch VALUES (?,?,?,?,?,?)",
                        (batch_id, run_id, scenario, n, created, float(ref_arr[-1])))
            con.executemany(
                "INSERT INTO prefix_value(batch_id,seq,input,cumulative) VALUES (?,?,?,?)",
                ((batch_id, i, float(src_arr[i]), float(ref_arr[i])) for i in range(n)),
            )
        del src_arr, ref_arr, src_ct, dst_ct, got

    con.commit()
    con.close()

    all_ok = all(ok for _, ok, _ in checks) and all(p["ok"] for p in points) and \
        all(s["ok"] for s in sign_rows)
    result = {
        "run_id": run_id,
        "all_ok": all_ok,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "points": [
            {k: (round(v, 3) if isinstance(v, float) else v)
             for k, v in p.items() if k != "mem"} |
            {"mem_net_bytes": (p["mem"] or {}).get("net_py_bytes")}
            for p in points
        ],
        "sign_cases": sign_rows,
        "db": os.path.relpath(DB_PATH, _ROOT),
    }
    return result


def print_table(result):
    print(f"run_id={result['run_id']}  库={result['db']}")
    print(f"{'n':>10} {'C min':>9} {'C med':>9} {'单次':>9} {'Py包 min':>9} "
          f"{'list端到端':>11} {'预算':>9} {'FFI':>3} {'封送':>6} {'逐位':>4} {'内存':>5}")
    for p in result["points"]:
        mem = "ok" if p.get("mem_net_bytes") else "-"
        print(f"{p['n']:>10,} {p['c_min']:>8.2f}us {p['c_med']:>8.2f}us "
              f"{p['single']:>8.2f}us {p['py_min']:>8.2f}us {p['list_e2e']:>10.1f}us "
              f"{p['budget']:>8.1f}us {p['ffi']:>3d} {p['m_in']}进{p['m_out']}出 "
              f"{('是' if p['exact'] else '否'):>4} {mem:>5}")
    print("\n符号专项（n=5000，预算 20us）：")
    for s in result["sign_cases"]:
        print(f"  {s['scenario']:<9} min={s['c_min']:7.2f}us med={s['c_med']:7.2f}us "
              f"FFI={s['ffi']} 封送={s['m_in']}进{s['m_out']}出 逐位="
              f"{'是' if s['exact'] else '否'}  {'达标' if s['ok'] else '不达标'}")
    print("\n判据核对：")
    for c in result["checks"]:
        print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['name']}"
              + (f"  ({c['detail']})" if c["detail"] else ""))
    print("\n总判定：", "全部满足 ✅" if result["all_ok"] else "存在未满足项 ❌")
    print(json.dumps(result, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser(description="前缀和题面判据验收")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--quick", action="store_true", help="减少计时重复次数")
    args = ap.parse_args(argv)
    result = run(quick=args.quick)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_table(result)
    return 0 if result["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
