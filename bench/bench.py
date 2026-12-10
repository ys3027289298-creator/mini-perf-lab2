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
    ent_xs = [(i * 37) % 1000 for i in range(n)]
    print("n =", n)
    for name, fn, args in (
        ("mean", perf2.mean, (xs,)),
        ("variance", perf2.variance, (xs,)),
        ("median", perf2.median, (xs,)),
        ("p90", lambda a: perf2.percentile(a, 0.9), (xs,)),
        ("prefix", perf2.prefix, (xs,)),
        ("moving", lambda a: perf2.moving(a, 32), (xs,)),
        ("corr", perf2.corr, (xs, ys)),
        ("entropy", perf2.entropy, (ent_xs,)),
    ):
        print(f"  {name:10s} {timed(fn, *args)*1e3:8.4f} ms")
    h, m = perf2.entropy_detail(ent_xs)
    print(f"  entropy detail: H={h:.12f} bits, symbols={m}（O(n) 单遍频表）")


if __name__ == "__main__":
    main()
