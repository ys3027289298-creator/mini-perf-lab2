# -*- coding: utf-8 -*-
"""p2_stratified_sample 专项基准与五项指标速验。

口径：
  - 正确性：题面 30/70 场景（第一层占 30%）在多个种子下第一层恒为约 300/1000；
  - 性能：k=1000，C 侧一次调用（输入/输出缓冲常驻、只计 FFI 调用）取 51 次
    中位数；另列含 list->array 封送的端到端中位数。预算 220 us。

运行：python3 bench/bench_stratified.py   （预算档不达标退出码 1）
"""
import array
import ctypes
import os
import statistics
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

BUDGET_US = 220.0


def c_median(keys, k=1000, reps=51):
    inptr, nn, _keep = perf2._i32_buffer(keys)
    outb = array.array("i", [0]) * k
    outp = (ctypes.c_int * k).from_buffer(outb)
    fn = perf2._LIB.p2_stratified_sample
    for r in range(10):
        fn(inptr, nn, outp, k, 0)
    ts = []
    for r in range(reps):
        t0 = time.perf_counter()
        fn(inptr, nn, outp, k, r + 1)
        ts.append((time.perf_counter() - t0) * 1e6)
    return statistics.median(ts)


def e2e_median(keys, k=1000, reps=21):
    ts = []
    for r in range(reps):
        t0 = time.perf_counter()
        perf2.stratified_sample(keys, k, r + 1)
        ts.append((time.perf_counter() - t0) * 1e6)
    return statistics.median(ts)


def main():
    print("分层抽样 p2_stratified_sample 基准（k=1000，预算 %.0f us）" % BUDGET_US)

    print("\n[正确性] 题面场景：第一层 30%，抽 1000")
    keys = [0] * 3000 + [1] * 7000
    ok = True
    for seed in (1, 2, 3, 42, 12345):
        s = perf2.stratified_sample(keys, 1000, seed)
        c0 = Counter(s)[0]
        same = perf2.stratified_sample(keys, 1000, seed) == s
        good = len(s) == 1000 and abs(c0 / 1000 - 0.3) <= 0.01 and len(set(s)) == 2 and same
        ok &= good
        print(f"  seed={seed:6d} got={len(s)} 第一层={c0} ({c0/10:.1f}%) "
              f"层数={len(set(s))} 同种子复现={'是' if same else '否'} "
              f"{'OK' if good else 'BAD'}")
    print("  正确性:", "全部在线内" if ok else "存在违反")

    print("\n[性能] 各规模/层数（C 侧中位数 / 端到端中位数）")
    gate_ok = True
    for n, L, gate in ((1000, 2, True), (10000, 2, True),
                       (100000, 2, False), (100000, 1000, False),
                       (1_000_000, 4, False)):
        if L == 2:
            first = n * 3 // 10
            ks = [0] * first + [1] * (n - first)
        else:
            ks = [i % L for i in range(n)]
        cm = c_median(ks)
        em = e2e_median(ks) if n <= 100000 else float("nan")
        verdict = ""
        if gate:
            good = cm <= BUDGET_US
            gate_ok &= good
            verdict = "达标" if good else "未达标!"
        else:
            verdict = "记录"
        print(f"  n={n:>8d} L={L:<5d} C={cm:8.1f} us  e2e={em:9.1f} us  {verdict}")

    print("\n结论:", "五项指标全部满足" if ok and gate_ok else "存在不达标项")
    return 0 if ok and gate_ok else 1


if __name__ == "__main__":
    sys.exit(main())
