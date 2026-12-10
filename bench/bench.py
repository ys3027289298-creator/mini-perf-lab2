# -*- coding: utf-8 -*-
"""基线基准 + 离散系数专项。

常规 8 个慢实现沿用最初的基线计时；离散系数部分测量新的两遍 O(n)
p2_coef_var：紧凑 double 缓冲（array('d')，零拷贝过 ctypes）在
n=5000 下对照题面 60us 预算，并给出 list 入口（含整块封送）的参照。
"""
import json
import os
import sys
import time
from array import array

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def timed(fn, *a):
    fn(*a)  # warm
    t0 = time.perf_counter()
    fn(*a)
    return time.perf_counter() - t0


def avg_us(fn, reps):
    fn()
    t0 = time.perf_counter()
    for _ in range(reps):
        fn()
    return (time.perf_counter() - t0) / reps * 1e6


def main():
    n = 5000
    xs = [float((i * 37) % 1000) for i in range(n)]
    ys = [float((i * 53) % 1000) for i in range(n)]
    print("n =", n)
    for name, fn, args in (
        ("mean", perf2.mean, (xs,)),
        ("variance", perf2.variance, (xs,)),
        ("median", perf2.median, (xs,)),
        ("p90", lambda a: perf2.percentile(a, 0.9), (xs,)),
        ("prefix", perf2.prefix, (xs,)),
        ("moving", lambda a: perf2.moving(a, 32), (xs,)),
        ("corr", perf2.corr, (xs, ys)),
        ("entropy", perf2.entropy, ([int(v) for v in xs],)),
    ):
        print(f"  {name:10s} {timed(fn, *args)*1e3:8.2f} ms")

    print("\n离散系数专项（p2_coef_var_ex，两遍 O(n)、成对求和）")
    budget_us = 60.0
    # 计算路径：紧凑 double 缓冲零拷贝过 ctypes，n=5000 对照题面 60us 预算
    for nn in (2048, 5000, 50000):
        data = [100.0 + 20.0 * (((i * 2654435761) % 1000) / 1000.0 - 0.5)
                + 2.0 * ((i % 7) - 3) for i in range(nn)]
        buf = array("d", data)
        reps = max(200, 2_000_000 // nn)
        t_buf = avg_us(lambda: perf2.coef_var(buf), reps)
        verdict = ""
        if nn == 5000:
            verdict = "  预算60us: %s" % ("PASS" if t_buf <= budget_us else "FAIL")
        print(f"  计算路径 n={nn:>6d}  紧凑缓冲 {t_buf:9.2f} us/次{verdict}")
    # 真实管道形态：上报文件读入是 list，n=2048（上报最大批次）含一次整块封送
    report_path = os.path.join(ROOT, "data", "report_batches.json")
    if os.path.exists(report_path):
        with open(report_path, encoding="utf-8") as f:
            report = json.load(f)
        r1 = report["batches"][0]["values"]
        t_list = avg_us(lambda: perf2.coef_var(r1), 500)
        print(f"  管道形态 n={len(r1):>6d}  list 入算(含封送) {t_list:9.2f} us/次"
              f"  预算60us: {'PASS' if t_list <= budget_us else 'FAIL'}")
        print("  上报文件五档 CV 与五次 ×5 漂移：")
        for b in report["batches"][:5]:
            vals = b["values"]
            cv0 = perf2.coef_var(array("d", vals))
            cur = vals
            cv5 = cv0
            for _ in range(5):
                cur = [v * 5.0 for v in cur]
                cv5 = perf2.coef_var(array("d", cur))
            print(f"    {b['batch_id']} target={b['target_cv']:.2f} "
                  f"cv={cv0:.12f}  五轮Δ={abs(cv5-cv0)*100:.3e} pp")


if __name__ == "__main__":
    main()
