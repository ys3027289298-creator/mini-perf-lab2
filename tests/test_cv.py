# -*- coding: utf-8 -*-
"""离散系数（CV）六条验收标准的可执行测试。

直接运行：python3 tests/test_cv.py   （或 make test，会先编译 C 库）
不依赖 numpy：参考实现用标准库 math.fsum 两遍求和，性能断言在任何环境都跑。

六条（题面原文口径）：
  1. 整体放大五倍后 CV 变化 <= 0.01 个百分点；
  2. 连做五次 ×5（累计 ×3125）后变化仍 <= 0.01 个百分点；
  3. 含极小值的批次同样在这条线内；
  4. 全相同的数算出来严格是 0；
  5. 负数与正数混合时结果非负；
  6. 算一次不超过 60 微秒（n=5000 的紧凑 double 缓冲，过 ctypes 边界）。
另含：五个题面档位 0.2/0.1/0.4/0.16/0.06 与上报文件一致、
      上报文件 -> SQLite 管道端到端与落库不变量、CSV 上报格式。
"""
import csv
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from array import array

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

_LIB_CANDIDATES = (
    os.path.join(ROOT, "build", "plain", "libperf2.so"),
    os.path.join(ROOT, "build", "asan", "libperf2.so"),
)
if not any(os.path.exists(p) for p in _LIB_CANDIDATES):
    subprocess.run(["make", "-C", ROOT, "build/plain/libperf2.so"], check=True)

import perf2  # noqa: E402
import cv_pipeline  # noqa: E402

REPORT = os.path.join(ROOT, "data", "report_batches.json")
PP_TOL = 0.01          # 0.01 个百分点（CV 是比值，Δpp = |ΔCV| * 100）
BUDGET_US = 60.0
CV_LEVELS = [0.2, 0.1, 0.4, 0.16, 0.06]

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS " if cond else "  FAIL ") + name +
          (("  -- " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def ref_cv(xs):
    """独立参考：样本标准差(n-1)/|均值|，math.fsum 高精度两遍；全相同 -> 0。"""
    n = len(xs)
    if n < 2:
        return 0.0
    first = xs[0]
    if all(v == first for v in xs):
        return 0.0
    mean = math.fsum(xs) / n
    if mean == 0.0:
        return 0.0
    var = math.fsum((v - mean) ** 2 for v in xs) / (n - 1)
    return math.sqrt(var) / abs(mean)


def cv_of(values):
    return perf2.coef_var(array("d", values))


def scaled_rounds(values, factor=5, rounds=5):
    """逐轮整体 ×factor，返回 0..rounds 各轮的列表（缩放逐轮累积）。"""
    cur = list(values)
    rounds_list = [list(cur)]
    for _ in range(rounds):
        cur = [v * factor for v in cur]
        rounds_list.append(cur)
    return rounds_list


def drift_pp(cv_a, cv_b):
    return abs(cv_a - cv_b) * 100.0


def latency_stats(fn, samples=400, sustained_reps=2000):
    fn()  # warmup
    ts = []
    for _ in range(samples):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1e6)
    ts.sort()
    t0 = time.perf_counter()
    for _ in range(sustained_reps):
        fn()
    avg_us = (time.perf_counter() - t0) / sustained_reps * 1e6
    return {"min": ts[0], "median": ts[len(ts) // 2],
            "p95": ts[int(samples * 0.95)], "mean": sum(ts) / len(ts),
            "sustained_avg": avg_us}


def synth_batch(n, seed=0, mu=100.0, cv_target=0.2):
    """确定性有界序列造一个目标 CV 批次（与 gen_report 同思路）。"""
    s = seed & 0x7FFFFFFF
    u = []
    for _ in range(n):
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        u.append(s / 0x7FFFFFFF)
    t = [2.0 * u[i] - 1.0 + 0.25 * math.sin(i / 37.0) for i in range(n)]
    mt = math.fsum(t) / n
    st = math.sqrt(math.fsum((v - mt) ** 2 for v in t) / (n - 1))
    k = cv_target * abs(mu) / st
    return [mu + k * (v - mt) for v in t]


def test_report_levels_and_reference(report):
    print("[A] 上报文件：五个题面档位 + 与独立参考实现一致")
    batches = report["batches"]
    ids = [b["batch_id"] for b in batches[:5]]
    targets = [b["target_cv"] for b in batches[:5]]
    check("前五个批次编号 R1..R5", ids == ["R%d" % i for i in range(1, 6)], str(ids))
    check("五个目标 CV 依次为 0.2/0.1/0.4/0.16/0.06", targets == CV_LEVELS, str(targets))
    for b in batches[:5]:
        got = cv_of(b["values"])
        ref = ref_cv(b["values"])
        check("%s 计算 CV=%.10f 命中目标 %s" % (b["batch_id"], got, b["target_cv"]),
              abs(got - b["target_cv"]) < 1e-9,
              "got=%.12f target=%s" % (got, b["target_cv"]))
        check("%s 与 math.fsum 参考一致（相对差 < 1e-12）" % b["batch_id"],
              abs(got - ref) <= 1e-12 * max(1.0, abs(ref)),
              "c=%.15g ref=%.15g" % (got, ref))


def test_scale_invariance(batches_by_id):
    print("[B] 条款 1/2：×5 一次与连做五次的缩放不变性")
    subjects = [("R1(上报 0.2 档)", batches_by_id["R1"]["values"]),
                ("SYNTH(n=2048)", synth_batch(2048, seed=42))]
    for name, xs in subjects:
        rounds = scaled_rounds(xs)
        cvs = [cv_of(r) for r in rounds]
        d1 = drift_pp(cvs[0], cvs[1])
        d5 = drift_pp(cvs[0], cvs[5])
        max_each = max(drift_pp(cvs[0], c) for c in cvs[1:])
        print("    %s 各轮 CV: %s" % (name, " ".join("%.12f" % c for c in cvs)))
        print("    %s Δ一次=%.3e pp  Δ五次=%.3e pp  各轮最大=%.3e pp"
              % (name, d1, d5, max_each))
        check("条款1 %s 整体 ×5 变化 <= 0.01pp" % name, d1 <= PP_TOL,
              "delta=%.3e pp" % d1)
        check("条款2 %s 连缩五次变化 <= 0.01pp" % name, d5 <= PP_TOL,
              "delta=%.3e pp" % d5)
        check("条款2 %s 每一轮相对原始都 <= 0.01pp" % name, max_each <= PP_TOL,
              "max=%.3e pp" % max_each)


def test_tiny_values(batches_by_id):
    print("[C] 条款 3：含极小值批次的缩放线")
    tiny = batches_by_id["T_TINY"]["values"]
    rounds = scaled_rounds(tiny)
    cvs = [cv_of(r) for r in rounds]
    d1 = drift_pp(cvs[0], cvs[1])
    d5 = drift_pp(cvs[0], cvs[5])
    print("    T_TINY 量级跨度 1e-300..1，CV=%.12f，Δ一次=%.3e pp，Δ五次=%.3e pp"
          % (cvs[0], d1, d5))
    check("条款3 T_TINY ×5 一次 <= 0.01pp", d1 <= PP_TOL, "delta=%.3e" % d1)
    check("条款3 T_TINY 连缩五次 <= 0.01pp", d5 <= PP_TOL, "delta=%.3e" % d5)
    # 更极端的手工对抗批次：极小值与常规值混在一起
    extreme = [1e-300, 1e-200, 1e-100, 1e-12, 1e-6, 1e-3, 0.01, 0.5, 1.0, 2.0, 3.0]
    er = scaled_rounds(extreme)
    ec = [cv_of(r) for r in er]
    ed5 = drift_pp(ec[0], ec[5])
    check("条款3 极端跨量级批次连缩五次 <= 0.01pp", ed5 <= PP_TOL,
          "cv0=%.6g cv5=%.6g delta=%.3e pp" % (ec[0], ec[5], ed5))


def test_constant_zero(batches_by_id):
    print("[D] 条款 4：全相同的数严格为零")
    for v in (0.1, 3.14159265358979, 12.5, 42.0, 0.0, -7.0):
        got = perf2.coef_var([v] * 200)
        check("常量 %r ×200 -> CV == 0.0（严格相等）" % v, got == 0.0,
              "got=%.3e" % got)
    for bid in ("C_CONST", "C_TENTH"):
        cv, mean, sd = perf2.coef_var_stats(array("d", batches_by_id[bid]["values"]))
        check("上报批次 %s 经 coef_var_stats 得 cv=0/sd=0" % bid,
              cv == 0.0 and sd == 0.0, "cv=%r sd=%r" % (cv, sd))
    check("空批次与单点批次返回 0", perf2.coef_var([]) == 0.0 and
          perf2.coef_var([5.0]) == 0.0)


def test_mixed_sign(batches_by_id):
    print("[E] 条款 5：正负混合结果非负")
    cases = {
        "M_MIXED(上报)": batches_by_id["M_MIXED"]["values"],
        "手工混合": [-10.0, -8.0, -3.0, -1.0, 1.0, 2.0, 4.0, 7.0, 11.0],
        "正负对称(均值0)": [-3.0, -2.0, -1.0, 1.0, 2.0, 3.0],
        "含一个负数的正批量": [1.0, 2.0, 3.0, 4.0, 5.0, -20.0, 6.0, 7.0],
    }
    for name, xs in cases.items():
        got = perf2.coef_var(xs)
        check("%s CV=%r 非负" % (name, got), got >= 0.0 and not math.isnan(got))
        mean = sum(xs) / len(xs)
        if mean != 0.0:
            check("%s 结果有限" % name, math.isfinite(got), repr(got))
    # 整体取负（均值与离差同时变号）CV 必须不变：符号对称性
    for name, xs in (("M_MIXED", cases["M_MIXED(上报)"]),
                     ("R1", batches_by_id["R1"]["values"])):
        a = cv_of(xs)
        b = cv_of([-v for v in xs])
        check("%s 整体取负后 CV 一致" % name,
              abs(a - b) <= 1e-12 * max(1.0, abs(a)), "%.15g vs %.15g" % (a, b))


def test_latency():
    print("[F] 条款 6：单次计算 <= 60 微秒")
    n = 5000
    xs = synth_batch(n, seed=7)
    buf = array("d", xs)
    st = latency_stats(lambda: perf2.coef_var(buf))
    print("    n=5000 紧凑 double 缓冲（过 ctypes）: min=%.2f med=%.2f "
          "p95=%.2f mean=%.2f us；千次持续均值=%.2f us"
          % (st["min"], st["median"], st["p95"], st["mean"], st["sustained_avg"]))
    check("条款6 n=5000 中位延迟 <= 60us", st["median"] <= BUDGET_US,
          "median=%.2f us" % st["median"])
    check("条款6 n=5000 持续平均延迟 <= 60us", st["sustained_avg"] <= BUDGET_US,
          "avg=%.2f us" % st["sustained_avg"])
    # 真实管道形态：上报文件最大批次 R1(n=2048) 是 Python list，
    # cv_pipeline.cv_stats 负责入算前转一次 array('d')，计时包含该次整块封送。
    r1 = cv_pipeline.load_report(REPORT)[1][0]["values"]
    st2 = latency_stats(lambda: cv_pipeline.cv_stats(r1), samples=300)
    print("    R1(n=2048) list 入算（含整块封送）: min=%.2f med=%.2f "
          "p95=%.2f mean=%.2f us"
          % (st2["min"], st2["median"], st2["p95"], st2["mean"]))
    check("条款6 上报最大批次(n=2048)一次计算（含封送）中位 <= 60us",
          st2["median"] <= BUDGET_US, "median=%.2f us" % st2["median"])
    # 对照：旧实现 p2_variance 走 O(n^2)，n=5000 是毫秒级，证明性能修复真实
    t0 = time.perf_counter()
    perf2.variance(xs)
    old_ms = (time.perf_counter() - t0) * 1e3
    print("    对照：旧 O(n^2) 方差路径 n=5000 单次约 %.2f ms" % old_ms)
    check("性能修复相对旧 O(n^2) 路径有数量级提升（>100x）",
          old_ms * 1000.0 / max(st["median"], 1e-6) > 100.0,
          "old=%.2fms new_med=%.2fus" % (old_ms, st["median"]))


def test_pipeline_and_db():
    print("[G] 管道：上报文件 -> 计算 -> SQLite，及 CLI/CSV 入口")
    db_path = os.path.join(ROOT, "build", "cv_acceptance_test.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn, summary = cv_pipeline.run_pipeline(REPORT, db_path, verbose=False)
    cur = conn.cursor()
    n_rows = cur.execute("SELECT COUNT(*) FROM cv_results").fetchone()[0]
    check("9 批次 × 6 轮 = 54 行落库", n_rows == 54, "rows=%d" % n_rows)
    r1r0 = cur.execute(
        "SELECT cv FROM cv_results WHERE batch_id='R1' AND round=0").fetchone()[0]
    r5r0 = cur.execute(
        "SELECT cv FROM cv_results WHERE batch_id='R5' AND round=0").fetchone()[0]
    check("库内 R1/R5 原始轮 CV = 0.2/0.06",
          abs(r1r0 - 0.2) < 1e-9 and abs(r5r0 - 0.06) < 1e-9,
          "R1=%.12f R5=%.12f" % (r1r0, r5r0))
    n_const_bad = cur.execute(
        "SELECT COUNT(*) FROM cv_results WHERE batch_id IN ('C_CONST','C_TENTH') "
        "AND cv <> 0.0").fetchone()[0]
    check("库内两个全相同批次所有轮次 CV 严格为 0", n_const_bad == 0,
          "bad=%d" % n_const_bad)
    n_neg = cur.execute("SELECT COUNT(*) FROM cv_results WHERE cv < 0").fetchone()[0]
    check("库内全部 54 个 CV 均非负", n_neg == 0, "negative=%d" % n_neg)
    # 从落库的六轮值直接复核缩放线（管道自己的证据链）
    bad_series = []
    for (bid,) in cur.execute("SELECT DISTINCT batch_id FROM cv_results"):
        cvs = [r[0] for r in cur.execute(
            "SELECT cv FROM cv_results WHERE batch_id=? ORDER BY round", (bid,))]
        if max(drift_pp(cvs[0], c) for c in cvs[1:]) > PP_TOL:
            bad_series.append(bid)
    check("库内每条批次的六轮缩放序列都在 0.01pp 线内", not bad_series,
          "bad=%s" % bad_series)
    meta = dict(cur.execute("SELECT key,value FROM cv_meta").fetchall())
    check("cv_meta 记录了上报路径与容差",
          meta.get("scale_delta_max_pp") == "0.01" and
          os.path.abspath(REPORT) == meta.get("report"), str(meta)[:120])
    conn.close()

    # CLI 子进程入口（平台验证脚本可能直接调命令）
    cli_db = os.path.join(ROOT, "build", "cv_cli_test.db")
    if os.path.exists(cli_db):
        os.remove(cli_db)
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "python", "cv_pipeline.py"),
         "--input", REPORT, "--db", cli_db],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    check("python3 python/cv_pipeline.py CLI 退出码 0", proc.returncode == 0,
          (proc.stderr or proc.stdout)[-300:] if proc.returncode else "")
    if proc.returncode == 0:
        c2 = sqlite3.connect(cli_db)
        check("CLI 产出的数据库有 54 行",
              c2.execute("SELECT COUNT(*) FROM cv_results").fetchone()[0] == 54)
        c2.close()

    # CSV 长表上报格式
    with tempfile.TemporaryDirectory() as td:
        csv_path = os.path.join(td, "report.csv")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["batch_id", "value"])
            for i, v in enumerate([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]):
                w.writerow(["CSV1", v])
        _meta, batches = cv_pipeline.load_report(csv_path)
        got = perf2.coef_var(batches[0]["values"])
        check("CSV 长表上报可读取且 CV 与参考一致",
              batches[0]["batch_id"] == "CSV1" and
              abs(got - ref_cv([1, 2, 3, 4, 5, 6])) < 1e-12, "cv=%.12f" % got)


def main():
    print("=" * 72)
    print("离散系数六条验收（C 实现 p2_coef_var_ex + ctypes + 文件/数据库管道）")
    print("=" * 72)
    _meta, batches = cv_pipeline.load_report(REPORT)
    report = {"batches": batches}
    by_id = {b["batch_id"]: b for b in batches}
    test_report_levels_and_reference(report)
    test_scale_invariance(by_id)
    test_tiny_values(by_id)
    test_constant_zero(by_id)
    test_mixed_sign(by_id)
    test_latency()
    test_pipeline_and_db()
    print("=" * 72)
    if FAILS:
        print("验收未通过：%d 项失败 -> %s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("六条验收标准全部成立：缩放不变(≤0.01pp) ×1/×5、极小值在线内、")
    print("全相同为 0、正负混合非负、单次计算 ≤60us；五档数据与数据库链路核验通过。")
    sys.exit(0)


if __name__ == "__main__":
    main()
