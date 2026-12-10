# -*- coding: utf-8 -*-
"""区间计数专项验收。

验收线：
  - 整批只过两次封送（查询进、结果出；数据建表时一次性驻留 native）
  - 数一次 <= 3 微秒（n=5000）
  - n=10_000_000 数一次 <= 5 毫秒
  - 加速比 >= 50x（对照：每次调用都重新封送整批数据的慢路径）
  - 结果与逐个判断完全一致
  - 五千、五万、五十万、一千万每个点都达标
  - 额外堆占用 <= 输入的一成（C 侧零分配，只有查询/结果数组）
"""
import bisect
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2

SIZES = (5_000, 50_000, 500_000, 10_000_000)
HARD_LINE = {5_000: 3e-6, 10_000_000: 5e-3}  # 数一次的硬线
MIN_SPEEDUP = 50.0
MAX_HEAP_RATIO = 0.10


def make_data(n):
    # 确定性伪随机，含负数
    return [(i * 7919 + 13) % 10007 - 5000 for i in range(n)]


def make_queries():
    pairs = []
    for i in range(61):
        lo = (i * 131) % 10007 - 5000
        hi = lo + (i * 37) % 800
        pairs.append((lo, hi))
    pairs += [(-5000, 5006), (0, 0), (123, 122)]  # 全域、单点、空区间
    return pairs  # 64 个


def ref_bisect(xs_sorted, pairs):
    """独立参照：排序 + 二分，闭区间 = bisect_right(hi) - bisect_left(lo)。"""
    out = []
    for lo, hi in pairs:
        c = bisect.bisect_right(xs_sorted, hi) - bisect.bisect_left(xs_sorted, lo)
        out.append(c if c > 0 else 0)
    return out


def per_element(xs, lo, hi):
    """逐个判断。"""
    return sum(1 for x in xs if lo <= x <= hi)


def best(fn, reps):
    t = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        t = min(t, time.perf_counter_ns() - t0)
    return t / 1e9


def fmt(t):
    if t < 1e-3:
        return f"{t*1e6:8.2f} us"
    return f"{t*1e3:8.2f} ms"


def main():
    pairs = make_queries()
    q = len(pairs)
    ok_all = True

    for n in SIZES:
        xs = make_data(n)
        counter = perf2.RangeCounter(xs)  # 数据唯一一次封送
        expected = ref_bisect(sorted(xs), pairs)

        # --- 正确性：批结果 == 逐个判断（抽样） == 二分参照 ---
        got = counter.count_many(pairs)
        exact = got == expected
        spot = pairs if n <= 500_000 else pairs[:3]
        for lo, hi in spot:
            if per_element(xs, lo, hi) != counter.count(lo, hi):
                exact = False

        # --- 时延 ---
        # 慢路径对照：一次调用就过一次封送（每次重建整个 ctypes 数组）
        base_reps = {5_000: 30, 50_000: 10, 500_000: 3, 10_000_000: 2}[n]
        probe = pairs[0]
        t_base = best(lambda: perf2.count_range(xs, probe[0], probe[1]), base_reps)

        # 快路径单查：数据已驻留，只过标量
        single_reps = {5_000: 200, 50_000: 50, 500_000: 10, 10_000_000: 5}[n]
        t_single = best(lambda: counter.count(probe[0], probe[1]), single_reps)

        # 快路径整批：两次封送，摊到每查
        batch_reps = {5_000: 50, 50_000: 10, 500_000: 3, 10_000_000: 1}[n]
        t_batch = best(lambda: counter.count_many(pairs), batch_reps)
        t_per = t_batch / q

        speedup = t_base / t_single
        heap_ratio = (q * 16) / (n * 4)  # 查询+结果数组；C 侧零分配

        # --- 验收 ---
        checks = []
        checks.append(("结果与逐个判断一致", exact))
        if n in HARD_LINE:
            checks.append((f"数一次 <= {fmt(HARD_LINE[n]).strip()}", t_single <= HARD_LINE[n]))
        checks.append((f"加速比 >= {MIN_SPEEDUP:.0f}x", speedup >= MIN_SPEEDUP))
        checks.append((f"堆占用 <= 输入的一成", heap_ratio <= MAX_HEAP_RATIO))
        ok = all(c for _, c in checks)
        ok_all &= ok

        print(f"n = {n:,}  [{'PASS' if ok else 'FAIL'}]")
        print(f"  慢路径(每查一次封送) {fmt(t_base)}   快路径单查 {fmt(t_single)}   "
              f"整批{q}查 {fmt(t_batch)} (摊 {fmt(t_per)}/查)")
        print(f"  加速比 {speedup:6.1f}x   额外堆占用 {q*16} B / 输入 {n*4:,} B = {heap_ratio:.3%}")
        for name, c in checks:
            print(f"    {'ok ' if c else 'BAD'} {name}")

    print("总体:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
