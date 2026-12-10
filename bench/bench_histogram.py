# -*- coding: utf-8 -*-
"""直方图专项基准：耗时、封送、正确性、堆占用、逐档放大，并落 SQLite 统计表。

产物 bench/histogram.db：
  histogram_run    每次运行的元信息（机器、规模档、判定结果）
  histogram_point  规模 × 值域 × 口径的计时/预算/封送/桶和/逐点一致/堆增量
  histogram_nbins  桶数 4..1024 逐档
  histogram_batch  服务端统计批次元数据（每批一条）
  histogram_value  批次内每个桶的计数（前端按接口取每批分布）

用法：
  python3 bench/bench_histogram.py            # 全量验收，落库，打印表格
  python3 bench/bench_histogram.py --quick    # 减少重复次数（判据不变）
  python3 bench/bench_histogram.py --json     # 只输出 JSON
任一硬判据不满足 -> 退出码 1。
"""
import argparse
import ctypes
import json
import os
import platform
import sqlite3
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))
import numpy as np  # noqa: E402
import perf2  # noqa: E402

DB_PATH = os.path.join(_HERE, "histogram.db")

SIZES = [10_000, 100_000, 1_000_000, 10_000_000]
NBINS = [4, 8, 16, 32, 64, 128, 256, 512, 1024]
RANGES = [("narrow", 0, 999), ("medium", -5, 99_999), ("wide", -2_000_000_000, 2_000_000_000)]
BUDGET_SMALL_S, BUDGET_LARGE_S = 50e-6, 30e-3


def budget(n):
    if n <= SIZES[0]:
        return BUDGET_SMALL_S
    if n >= SIZES[-1]:
        return BUDGET_LARGE_S
    f = (n - SIZES[0]) / (SIZES[-1] - SIZES[0])
    return BUDGET_SMALL_S + (BUDGET_LARGE_S - BUDGET_SMALL_S) * f


def reps_for(n, quick):
    if quick:
        return 3 if n >= 10_000_000 else 10
    return 5 if n >= 10_000_000 else 40


def time_min(fn, reps, warmup=3):
    for _ in range(warmup):
        fn()
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        best = min(best, time.perf_counter_ns() - t0)
    return best / 1e9


def ref_hist(a, nbins, lo, hi):
    """独立逐点参考（纯 Python，适合小规模）。"""
    a = list(a)
    mn, mx = lo, hi
    for v in a:
        if v < mn:
            mn = v
        if v > mx:
            mx = v
    out = [0] * nbins
    if nbins == 0 or len(a) == 0:
        return out
    if mx <= mn:
        out[0] = len(a)
        return out
    span = float(mx) - float(mn)
    k = float(nbins - 1)
    for v in a:
        b = int((float(v) - float(mn)) / span * k + 0.5)
        if b >= nbins:
            b = nbins - 1
        out[b] += 1
    return out


def ref_hist_np(a, nbins, lo, hi):
    """独立向量化参考（numpy，另一条实现路径）：同一落桶公式逐点计算。"""
    if nbins == 0:
        return []
    if a.size == 0:
        return [0] * nbins
    mn = min(int(a.min()), int(lo))
    mx = max(int(a.max()), int(hi))
    if mx <= mn:
        out = [0] * nbins
        out[0] = int(a.size)
        return out
    span = float(mx) - float(mn)
    k = float(nbins - 1)
    b = (a.astype(np.float64) - float(mn)) / span * k + 0.5
    idx = np.minimum(b.astype(np.int64), nbins - 1)
    return np.bincount(idx, minlength=nbins)[:nbins].tolist()


def heap_used():
    """glibc mallinfo2 的 in-use 字节数；不可用时返回 None。"""
    try:
        libc = ctypes.CDLL("libc.so.6")
        class _M(ctypes.Structure):
            _fields_ = [(f, ctypes.c_size_t) for f in (
                "arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks",
                "fsmblks", "uordblks", "fordblks", "keepcost")]
        libc.mallinfo2.restype = _M
        return libc.mallinfo2().uordblks
    except Exception:
        return None


def gen(rng, n, lo, hi):
    return rng.integers(lo, min(hi, lo + 2**31 - 1), n, dtype=np.int32).clip(lo, hi)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rng = np.random.default_rng(42)

    points = []   # 规模 × 值域（nbins=20）
    nbins_rows = []
    fails = []

    # ---------- 规模 × 值域 ----------
    for n in SIZES:
        for label, lo, hi in RANGES:
            data = gen(rng, n, lo, hi)
            buf = np.zeros(20, dtype=np.int32)
            reps = reps_for(n, args.quick)
            t = time_min(lambda: perf2.hist(data, 20, lo, hi, out=buf), reps)
            perf2.reset_call_counter()
            perf2.hist(data, 20, lo, hi, out=buf)
            ffi = perf2.FFI_CALLS
            bud = budget(n)
            exact = buf.tolist() == ref_hist_np(data, 20, lo, hi)
            total = int(buf.sum())
            h0, h1 = heap_used(), None
            if h0 is not None:
                perf2.hist(data, 20, lo, hi, out=buf)
                h1 = heap_used()
            heap = None if (h0 is None or h1 is None) else max(0, h1 - h0)
            limit = 0.2 * data.nbytes
            ok = (t <= bud and exact and total == n and ffi == 1
                  and (heap is None or heap <= limit))
            rec = dict(n=n, range=label, lo=lo, hi=hi, seconds=t, budget_s=bud,
                       ffi_calls=ffi, sum_bins=total, exact=exact,
                       heap_bytes=heap, heap_limit=int(limit), ok=ok)
            points.append(rec)
            if not ok:
                fails.append(f"n={n} {label}")

    # ---------- 桶数逐档 ----------
    for n in (10_000, 10_000_000):
        data = rng.integers(-5, 100_000, n, dtype=np.int32)
        for nb in NBINS:
            buf = np.zeros(nb, dtype=np.int32)
            t = time_min(lambda: perf2.hist(data, nb, -5, 99_999, out=buf),
                         reps_for(n, args.quick))
            bud = budget(n)
            exact = buf.tolist() == ref_hist_np(data, nb, -5, 99_999)
            total = int(buf.sum())
            ok = t <= bud and exact and total == n
            nbins_rows.append(dict(n=n, nbins=nb, seconds=t, budget_s=bud,
                                   sum_bins=total, exact=exact, ok=ok))
            if not ok:
                fails.append(f"nbins={nb} n={n}")

    # ---------- 落库 ----------
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
      DROP TABLE IF EXISTS histogram_run;
      DROP TABLE IF EXISTS histogram_point;
      DROP TABLE IF EXISTS histogram_nbins;
      DROP TABLE IF EXISTS histogram_batch;
      DROP TABLE IF EXISTS histogram_value;
      CREATE TABLE histogram_run(
        run_id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, host TEXT,
        python TEXT, compiler TEXT, sizes TEXT, nbins TEXT, n_points INTEGER,
        n_fail INTEGER);
      CREATE TABLE histogram_point(
        run_id INTEGER, n INTEGER, range_label TEXT, lo INTEGER, hi INTEGER,
        seconds REAL, budget_s REAL, ffi_calls INTEGER, sum_bins INTEGER,
        exact INTEGER, heap_bytes INTEGER, heap_limit INTEGER, ok INTEGER);
      CREATE TABLE histogram_nbins(
        run_id INTEGER, n INTEGER, nbins INTEGER, seconds REAL, budget_s REAL,
        sum_bins INTEGER, exact INTEGER, ok INTEGER);
      CREATE TABLE histogram_batch(
        batch_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, created_at TEXT,
        scenario TEXT, n INTEGER, lo INTEGER, hi INTEGER, nbins INTEGER,
        total INTEGER, source TEXT, note TEXT);
      CREATE TABLE histogram_value(
        batch_id INTEGER, bin_idx INTEGER, lo_edge REAL, hi_edge REAL, count INTEGER);
      CREATE INDEX idx_hv_batch ON histogram_value(batch_id, bin_idx);
    """)
    cur = con.execute(
        "INSERT INTO histogram_run(created_at,host,python,compiler,sizes,nbins,n_points,n_fail)"
        " VALUES(datetime('now'),?,?,?,?,?,?,?)",
        (platform.node(), platform.python_version(),
         platform.libc_ver()[0] or "unknown", json.dumps(SIZES), json.dumps(NBINS),
         len(points), len(fails)))
    run_id = cur.lastrowid
    con.executemany(
        "INSERT INTO histogram_point VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(run_id, p["n"], p["range"], p["lo"], p["hi"], p["seconds"], p["budget_s"],
          p["ffi_calls"], p["sum_bins"], int(p["exact"]), p["heap_bytes"],
          p["heap_limit"], int(p["ok"])) for p in points])
    con.executemany(
        "INSERT INTO histogram_nbins VALUES(?,?,?,?,?,?,?,?)",
        [(run_id, r["n"], r["nbins"], r["seconds"], r["budget_s"], r["sum_bins"],
          int(r["exact"]), int(r["ok"])) for r in nbins_rows])

    # ---------- 统计批次：服务端统计路径的一批分布 ----------
    # 每批 10 万点、20 桶，落每个桶的计数与边界；前端按 /api/values 取。
    n = 100_000
    lo, hi = -5, 99_999
    data = gen(rng, n, lo, hi)
    counts = perf2.hist(data, 20, lo, hi)
    mn, mx = min(int(data.min()), lo), max(int(data.max()), hi)
    span = float(mx) - float(mn)
    cur = con.execute(
        "INSERT INTO histogram_batch(run_id,created_at,scenario,n,lo,hi,nbins,total,source,note)"
        " VALUES(?,datetime('now'),?,?,?,?,?,?,?,?)",
        (run_id, "histogram:20bins", n, lo, hi, 20, int(counts.sum()),
         "numpy int32", "10 万点、值域 [lo,hi] 的直方图，服务端统计表"))
    batch_id = cur.lastrowid
    con.executemany(
        "INSERT INTO histogram_value VALUES(?,?,?,?,?)",
        [(batch_id, i, mn + span * i / 20.0, mn + span * (i + 1) / 20.0, int(c))
         for i, c in enumerate(counts.tolist())])
    con.commit()
    con.close()

    payload = dict(run_id=run_id, ok=not fails, fails=fails,
                   points=[{k: v for k, v in p.items() if k != "seconds"} |
                           {"us": round(p["seconds"] * 1e6, 2)} for p in points],
                   nbins=[{**r, "us": round(r["seconds"] * 1e6, 2)} for r in nbins_rows],
                   batch_id=batch_id)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{'n':>11} {'值域':>8} {'耗时(us)':>10} {'预算(us)':>10} {'FFI':>4} "
              f"{'桶和':>10} {'逐点一致':>8} {'堆增量':>9} 达标")
        print("-" * 86)
        for p in points:
            print(f"{p['n']:>11,} {p['range']:>8} {p['seconds']*1e6:>10.1f} "
                  f"{p['budget_s']*1e6:>10.1f} {p['ffi_calls']:>4} {p['sum_bins']:>10,} "
                  f"{str(p['exact']):>8} {str(p['heap_bytes']):>9} "
                  f"{'是' if p['ok'] else '否'}")
        print()
        print(f"{'n':>11} {'桶数':>5} {'耗时(us)':>10} {'预算(us)':>10} {'桶和':>10} "
              f"{'逐点一致':>8} 达标")
        print("-" * 72)
        for r in nbins_rows:
            print(f"{r['n']:>11,} {r['nbins']:>5} {r['seconds']*1e6:>10.1f} "
                  f"{r['budget_s']*1e6:>10.1f} {r['sum_bins']:>10,} "
                  f"{str(r['exact']):>8} {'是' if r['ok'] else '否'}")
        print()
        print(f"run_id={run_id}  batch_id={batch_id}  -> {DB_PATH}")
        print("全部达标" if not fails else f"{len(fails)} 条未达标: {fails}")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
