# -*- coding: utf-8 -*-
"""p2_group_max 专项基准：旧实现 vs 新实现、三档路径、8M 计时分布。

    python3 -I bench/bench_group_max.py            # 默认矩阵
    python3 -I bench/bench_group_max.py --big      # 追加 8M×8 组计时分布

口径：
  * “C 内核”= 数据已在常驻连续缓冲、只计一次 ctypes 调用的墙钟；
  * “list→list”= 含封送与 dict 构造的端到端，只留痕；
  * 旧实现（p2_group_max_ref，O(n·m)）只在 <= 20 万规模上跑，避免等太久。
"""
import array
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2

BIG = "--big" in sys.argv


def timed(fn, rounds=15):
    ts = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1e3)
    ts.sort()
    return ts[0], ts[len(ts) // 2]


def make(n, groups, layout, seed=1):
    rnd = random.Random(seed)
    k = array.array("i", [0]) * n
    v = array.array("d", [0.0]) * n
    for i in range(n):
        if layout == "interleaved":
            g = i % groups
        elif layout == "blocked":
            g = i * groups // n
        else:
            g = rnd.randrange(groups)
        k[i] = g
        v[i] = float((i * 37) % 1000) + g * 0.5
    return k, v


def bench_row(label, k, v, with_ref=True):
    n = len(k)
    uk = array.array("i", [0]) * n
    uv = array.array("d", [0.0]) * n
    perf2.group_max_arrays(k, v, uk, uv)          # warm
    new_best, new_p50 = timed(lambda: perf2.group_max_arrays(k, v, uk, uv))
    ref_best = ref_p50 = float("nan")
    if with_ref:
        perf2.group_max_ref(k, v)                  # warm 一次很贵，仅小规模
        ref_best, ref_p50 = timed(lambda: perf2.group_max_ref(k, v), rounds=5)
    speed = ref_p50 / new_p50 if ref_p50 == ref_p50 else float("nan")
    print(f"  {label:26s} n={n:>9d}  新 best {new_best:8.2f} / p50 {new_p50:8.2f} ms"
          f"   旧 p50 {ref_p50:10.2f} ms   {speed:6.1f}×")


def main():
    print("组最大值基准（本机共享 WSL2，p50 受外部负载影响；best 反映内核）")
    print("\n一、规模 × 排布（8 组）")
    for n in (10_000, 100_000, 1_000_000):
        for layout in ("interleaved", "blocked", "random"):
            k, v = make(n, 8, layout)
            bench_row(f"{layout}", k, v)
    print("\n二、组数扫描（n=1,000,000，交错）")
    for g in (1, 2, 8, 64, 1024, 65536):
        k, v = make(1_000_000, g, "interleaved")
        bench_row(f"G={g}", k, v, with_ref=(g <= 1024))
    if BIG:
        print("\n三、8,000,000 个数分 8 组（判据 5 口径，best-of-31）")
        for layout in ("interleaved", "blocked", "random"):
            k, v = make(8_000_000, 8, layout)
            uk = array.array("i", [0]) * 8_000_000
            uv = array.array("d", [0.0]) * 8_000_000
            perf2.group_max_arrays(k, v, uk, uv)
            best, p50 = timed(lambda: perf2.group_max_arrays(k, v, uk, uv), rounds=31)
            ok = best <= 11.0
            print(f"  {layout:12s} best {best:6.2f} ms  p50 {p50:6.2f} ms  预算 11 ms  "
                  f"{'达标' if ok else '超标'}")
        # 旧实现对照只跑一小段，按每次元素数线性外推，明确标注是外推
        k, v = make(200_000, 8, "interleaved")
        _, rp = timed(lambda: perf2.group_max_ref(k, v), rounds=3)
        print(f"  旧实现 n=200,000 p50 {rp:8.2f} ms（8M 线性外推约 {rp * 40:8.1f} ms，仅参照）")


if __name__ == "__main__":
    main()
