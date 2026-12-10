# -*- coding: utf-8 -*-
"""基线与相关系数专项基准。"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

try:
    import numpy as np
    HAVE_NP = True
except ImportError:
    HAVE_NP = False


def timed(fn, *a):
    fn(*a)  # warm
    t0 = time.perf_counter()
    fn(*a)
    return time.perf_counter() - t0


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
        print(f"  {name:10s} {timed(fn, *args)*1e3:8.3f} ms")

    print("\n相关系数专项（零拷贝缓冲路径）")
    if not HAVE_NP:
        print("  未安装 numpy，跳过大规模基准")
        return
    for n in (5000, 50_000, 500_000, 5_000_000, 10_000_000):
        r = np.random.default_rng(0)
        x = np.ascontiguousarray(r.normal(0, 1, n))
        y = np.ascontiguousarray(r.normal(0, 1, n))
        rep = max(5, 2_000_000 // n)
        t0 = time.perf_counter()
        for _ in range(rep):
            perf2.corr(x, y)
        dt = (time.perf_counter() - t0) / rep
        budget = 100e-6 if n == 5000 else 80e-3
        flag = "PASS" if dt <= budget else "FAIL"
        print(f"  n={n:>10,}: {dt*1e6:>10.1f} us  ({dt/n*1e9:5.2f} ns/点) 预算 "
              f"{'100us' if n == 5000 else '80ms'} {flag}")


if __name__ == "__main__":
    main()
