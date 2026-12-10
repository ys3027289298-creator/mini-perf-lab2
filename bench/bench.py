# -*- coding: utf-8 -*-
"""基线。"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2


def timed(fn, *a):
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
        ("rolling_max_w32", lambda a: perf2.sliding_max(a, 32), (xs,)),
        ("rolling_max_w1024", lambda a: perf2.sliding_max(a, 1024), (xs,)),
        ("corr", perf2.corr, (xs, ys)),
        ("entropy", lambda a: perf2.entropy([int(v) for v in a]), ([float(int(v)) for v in [int(x) for x in xs]],)),
    ):
        print(f"  {name:10s} {timed(fn, *args)*1e3:8.2f} ms")


if __name__ == "__main__":
    main()
