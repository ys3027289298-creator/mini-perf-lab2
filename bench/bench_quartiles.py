# -*- coding: utf-8 -*-
"""四分位专项基准：一次算齐 vs 逐分位全排旧路径、不同数据形状、规模。

用法：
  python3 bench/bench_quartiles.py
"""
import math
import os
import random
import array
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402


def data(kind, n=10000, seed=0):
    r = random.Random(seed)
    if kind == "ledger-int":      # 账目表：整数金额 1..100
        return [float(1 + r.randrange(100)) for _ in range(n)]
    if kind == "amount-cent":     # 到分：round(x, 2)
        return [round(1 + r.random() * 99, 2) for _ in range(n)]
    if kind == "wide-outlier":    # 宽分布 + 一个极端大额
        xs = [r.uniform(1, 100) for _ in range(n)]
        xs[r.randrange(n)] = 9999.0
        return xs
    if kind == "skewed":          # 指数偏斜
        return [float(1 + int(r.expovariate(1 / 20.0))) for _ in range(n)]
    return [r.uniform(1, 100) for _ in range(n)]


def timed(fn, reps):
    fn()  # 预热
    best = math.inf
    total = 0.0
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = time.perf_counter() - t0
        best = min(best, dt)
        total += dt
    return best * 1e6, total / reps * 1e6


def main():
    shapes = ("ledger-int", "amount-cent", "wide-outlier", "skewed")
    print("n = 10000；best/avg = 一次调用的最好/平均耗时（µs）")
    print(f"{'数据形状':<14}{'quartiles(list)':>24}{'4x percentile(list)':>26}")
    for kind in shapes:
        xs = data(kind, seed=7)
        b1, a1 = timed(lambda: perf2.quartiles(xs), 300)
        b4, a4 = timed(lambda: [perf2.percentile(xs, q) for q in (.25, .5, .75, .9)], 100)
        print(f"{kind:<14}{b1:10.1f} /{a1:10.1f}{b4:12.1f} /{a4:12.1f}")

    print("\n计算侧（数据已在连续 float64 缓冲里，只计一次 quartiles C 调用）：")
    for kind in shapes:
        xs = data(kind, seed=11)
        buf = array.array("d", xs)
        b, a = timed(lambda: perf2.quartiles(buf), 1000)
        print(f"  {kind:<14} best {b:7.1f} µs   avg {a:7.1f} µs")

    print("\n规模（ledger-int，缓冲计算侧 best）：")
    for n in (5000, 10000, 20000, 50000):
        xs = [float(1 + random.Random(n).randrange(100)) for _ in range(n)]
        buf = array.array("d", xs)
        b, a = timed(lambda: perf2.quartiles(buf), 200)
        print(f"  n={n:>7,}  best {b:8.1f} µs   avg {a:8.1f} µs")

    xs = data("amount-cent", seed=3)
    got = perf2.quartiles(xs)
    ref = [perf2.percentile_ref(xs, q) for q in (.25, .5, .75, .9)]
    same = [got["p25"], got["p50"], got["p75"], got["p90"]] == ref
    print("\n与全排参考逐位一致:", "是" if same else "否")
    print("quartiles:", {k: round(v, 4) if isinstance(v, float) else v for k, v in got.items()})
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
