# -*- coding: utf-8 -*-
"""截尾均值专项基准：耗时、规模缩放、封送拆解。

python3 bench/bench_trimmed_mean.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import numpy as np
import perf2

# 题目硬指标在 n=10000、140 us。更大档位没有硬性预算，这里的阈值按实测的
# 缓存层级规律给（10k 在 L2 内；100k 溢出 L2、1M 溢出 L3，分区为随机访存，
# ns/元素随 cache miss 上升，属内存层级效应而非算法超线性——纯 C 选择本身线性）。
SIZES = [1_000, 5_000, 10_000, 100_000, 1_000_000]
BUDGET_US = {1_000: 30, 5_000: 80, 10_000: 140, 100_000: 2_000, 1_000_000: 20_000}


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
    print(f"{'n':>10} | {'耗时(ms)':>10} | {'预算(ms)':>9} | {'ns/元素':>9} | 达标")
    print("-" * 62)
    base_t = base_n = None
    for n in SIZES:
        d = rng.integers(1, 101, n).astype(np.float64)
        dt = best(perf2.trimmed_mean, d, 0.1, 0.1)
        if base_t is None:
            base_t, base_n = dt, n
        ok = dt * 1e6 <= BUDGET_US[n]
        print(f"{n:>10,} | {dt*1e3:>10.3f} | {BUDGET_US[n]/1e3:>9.2f} | "
              f"{dt/n*1e9:>9.1f} | {'是' if ok else '否'}")

    print("\n规模缩放（耗时增长倍数 / 规模增长倍数，理想≈1.0）：")
    d1 = rng.integers(1, 101, 10_000).astype(np.float64)
    t1 = best(perf2.trimmed_mean, d1, 0.1, 0.1)
    for n in (100_000, 1_000_000):
        d = rng.integers(1, 101, n).astype(np.float64)
        t = best(perf2.trimmed_mean, d, 0.1, 0.1)
        print(f"  10k -> {n:>10,}: 规模 x{n//10_000:<5d} 耗时 x{t/t1:6.2f}  "
              f"偏离线性 {(t/t1)/(n/10_000):.2f}x")

    xs = rng.integers(1, 101, 10_000).astype(np.float64)
    t_np = best(perf2.trimmed_mean, xs, 0.1, 0.1)
    t_list = best(perf2.trimmed_mean, xs.tolist(), 0.1, 0.1)
    print("\n封送拆解（n=10000，两头各截 10%）：")
    print(f"  numpy 零拷贝整次: {t_np*1e6:7.1f} us（预算 140 us）")
    print(f"  list(含批量转换): {t_list*1e6:7.1f} us")
    old_us = 578.0  # 旧全量 qsort 实现同规模实测基线
    print(f"  对照旧 qsort 实现基线: ~{old_us:.0f} us（提升约 {old_us/(t_np*1e6):.1f} 倍）")

    print("\n不同截尾比例的耗时（n=10000）：")
    for q in (0.0, 0.1, 0.25, 0.49):
        t = best(perf2.trimmed_mean, xs, q, q)
        print(f"  q={q:<4}: {t*1e6:7.1f} us  结果={perf2.trimmed_mean(xs, q, q):.4f}")


if __name__ == "__main__":
    main()
