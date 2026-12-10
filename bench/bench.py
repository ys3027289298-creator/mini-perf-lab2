# -*- coding: utf-8 -*-
"""Python 侧快速基准：中位数新路径的端到端时延（含一次批量封送与
ctypes 调用），以及绑定冒烟。硬性验收与逐条判定见 bench/accept_median.py，
C 级内核基准见 ./build/plain/bench_median（make bench-median）。"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))

import numpy as np  # noqa: E402
import perf2  # noqa: E402


def timed(fn, *a, repeat=1):
    t0 = time.perf_counter()
    r = None
    for _ in range(repeat):
        r = fn(*a)
    return (time.perf_counter() - t0) / repeat, r


def min_us(fn, reps=500, warmup=50):
    for _ in range(warmup):
        fn()
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = (time.perf_counter() - t0) * 1e6
        if dt < best:
            best = dt
    return best


def repo_pattern(n):
    i = np.arange(n, dtype=np.int64)
    return ((i * 37) % 1000).astype(np.float64)


def main():
    print("== perf2.median Python 端到端基准（min us） ==")
    n = 5000
    cases = [
        ("repo-pattern(mod1000)", repo_pattern(n)),
        ("random-float", np.random.default_rng(1).random(n) * 1e6),
        ("all-equal", np.full(n, 42.5)),
        ("sorted", np.arange(n, dtype=np.float64)),
    ]
    for name, arr in cases:
        us = min_us(lambda: perf2.median(arr))
        print(f"  n={n:5d} {name:22s} min={us:8.2f} us  median={perf2.median(arr):.4f}")

    print("\n== 规模曲线（random） ==")
    for n in (5000, 50000, 100000, 1000000, 10000000):
        arr = np.random.default_rng(n).random(n) * 1e6
        reps = 200 if n <= 100000 else (40 if n == 1000000 else 10)
        us = min_us(lambda: perf2.median(arr), reps=reps, warmup=max(3, reps // 10))
        print(f"  n={n:9d} min={us/1000:10.3f} ms")
        del arr

    print("\n== 绑定冒烟（旧接口仍可用） ==")
    xs = [float((i * 37) % 1000) for i in range(5000)]
    dt, mean = timed(perf2.mean, xs)
    print(f"  mean      {dt*1e3:8.3f} ms -> {mean:.3f}")
    iv = [int(v) for v in xs]
    dt, ent = timed(perf2.entropy, iv)
    print(f"  entropy   {dt*1e3:8.3f} ms -> {ent:.3f}")
    dt, med = timed(perf2.median, xs)
    print(f"  median(list, 含批量转换) {dt*1e6:8.2f} us -> {med:.3f}")
    print("\n严格验收运行：make accept")


if __name__ == "__main__":
    main()
