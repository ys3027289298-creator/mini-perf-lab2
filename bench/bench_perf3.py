# -*- coding: utf-8 -*-
"""perf3 基线对照：慢路径 O(n^2) vs 快路径 O(n)，含批量与逐档扩展。"""
import array
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2
import perf3


def timed(fn, reps):
    fn()
    t0 = time.perf_counter()
    for _ in range(reps):
        fn()
    return (time.perf_counter() - t0) / reps


def main():
    n = 5000
    xs = [float((i * 37) % 1000) for i in range(n)]
    xd = array.array("d", xs)

    slow = timed(lambda: perf2._LIB.p2_zscore_max(perf2._d(xs), n), 10)
    fast_list = timed(lambda: perf3.zscore_max(xs), 100)
    fast_buf = timed(lambda: perf3.zscore_max(xd), 100)
    print("n = %d" % n)
    print("  慢路径 p2_zscore_max (O(n^2)) : %8.2f ms" % (slow * 1e3))
    print("  快路径 list 封送  (端到端)     : %8.2f us" % (fast_list * 1e6))
    print("  快路径 array 封送 (端到端)     : %8.2f us" % (fast_buf * 1e6))
    print("  加速比 (慢/快 list)            : %8.1fx" % (slow / fast_list))

    # 批量：k 条曲线，整批一次 FFI、两次封送
    k = 100
    curves = [array.array("d", [float((i * 7 + j) % 97) for j in range(n)])
              for i in range(k)]
    tb = timed(lambda: perf3.zscore_max_batch(curves), 20)
    print("批量 k=%d 条 x %d 点（共 %d 点）  : %8.2f ms，每条摊 %.1f us"
          % (k, n, k * n, tb * 1e3, tb * 1e6 / k))

    print("\n逐档扩展（array 零拷贝封送，端到端 us）：")
    for m in (5_000, 10_000, 100_000, 1_000_000, 10_000_000):
        a = array.array("d", (float((i * 37) % 1000) for i in range(m)))
        reps = 100 if m <= 100_000 else (10 if m <= 1_000_000 else 3)
        us = timed(lambda: perf3.zscore_max(a), reps) * 1e6
        print("  n=%-9d %10.1f us   (%.1f ns/点)" % (m, us, us * 1000 / m))


if __name__ == "__main__":
    main()
