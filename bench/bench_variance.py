# -*- coding: utf-8 -*-
"""方差专项基准：耗时、线性度、封送拆解。

python3 bench/bench_variance.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import numpy as np
import perf2

SIZES = [5_000, 10_000, 100_000, 1_000_000, 10_000_000]
BUDGET_US = {5_000: 100, 10_000: 200, 100_000: 700,
             1_000_000: 4_000, 10_000_000: 25_000}


def best(fn, *a, reps=30):
    for _ in range(5):
        fn(*a)
    m = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        fn(*a)
        m = min(m, time.perf_counter() - t0)
    return m


def main():
    rng = np.random.default_rng(0)
    print(f"{'n':>11} | {'耗时(ms)':>10} | {'预算(ms)':>9} | {'ns/元素':>9} | 达标")
    print("-" * 60)
    base_t = base_n = None
    for n in SIZES:
        d = rng.normal(0, 1.0, n)
        dt = best(perf2.variance, d)
        if base_t is None:
            base_t, base_n = dt, n
        # 相对 5k 档：理想线性下耗时比应等于规模比
        ratio = dt / base_t
        linear = n / base_n
        ok = dt * 1e6 <= BUDGET_US[n]
        print(f"{n:>11,} | {dt*1e3:>10.3f} | {BUDGET_US[n]/1e3:>9.2f} | "
              f"{dt/n*1e9:>9.1f} | {'是' if ok else '否'}")
    print()
    print("线性度（耗时增长倍数 / 规模增长倍数，理想=1.0）：")
    d5 = rng.normal(0, 1.0, 5_000)
    t5 = best(perf2.variance, d5)
    for n in (10_000, 100_000, 1_000_000, 10_000_000):
        d = rng.normal(0, 1.0, n)
        t = best(perf2.variance, d)
        print(f"  5k -> {n:>11,}: 规模 x{n//5000:<6d} 耗时 x{t/t5:6.2f}  "
              f"偏离线性 {(t/t5)/(n/5000):.2f}x")

    # 封送拆解：numpy 零拷贝 vs list 批量转换
    xs = rng.normal(0, 1.0, 5_000)
    t_np = best(perf2.variance, xs)
    t_list = best(perf2.variance, xs.tolist())
    print()
    print(f"5k numpy 零拷贝整次: {t_np*1e6:7.1f} us")
    print(f"5k list(含批量转换): {t_list*1e6:7.1f} us")
    old_us = 10380.0  # 旧 O(n^2) 实现同规模实测基线
    print(f"对照旧 O(n^2) 实现同规模基线: ~{old_us:.0f} us（提升约 {old_us/(t_np*1e6):.0f} 倍）")


if __name__ == "__main__":
    main()
