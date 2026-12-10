# -*- coding: utf-8 -*-
"""众数专项验收：四档规模 × 正确性 × 封送次数 × 堆占用。

用法：
    python3 bench/bench_mode.py            # 全量（含 10M，约十几秒）
    python3 bench/bench_mode.py --mem CASE # 子进程模式：单跑一个用例报峰值内存
"""
import array
import ctypes
import os
import resource
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2

LIB = perf2._LIB
HERE = os.path.dirname(os.path.abspath(__file__))


def ref_mode(xs):
    """完整统计的参考结果：并列取较小值。"""
    c = Counter(xs)
    top = max(c.values())
    return float(min(v for v, k in c.items() if k == top))


def make(case, n):
    return list(make_gen(case, n))


def make_gen(case, n):
    if case == "mod1k":      # 低基数，服务端统计路径的典型形状
        return ((i * 37) % 1000 for i in range(n))
    if case == "allsame":
        return iter([42] * n)
    if case == "tie":        # 两个并列最多，取较小
        return iter([7] * (n // 2) + [3] * (n - n // 2))
    if case == "wide":       # 值域贴近直接计数表上限（20% 预算边缘）
        return ((i * 2654435761) % 1_900_000 - 950_000 for i in range(n))
    if case == "sparse":     # 值域远超预算、不同值不多 -> 哈希路径
        return (((i % 5000) * 1_000_003) % 2_000_000_000 - 1_000_000_000 for i in range(n))
    if case == "hugecard":   # 值域和基数都超预算 -> 分块计数路径
        return ((i * 2654435761) % 20_000_000 - 10_000_000 for i in range(n))
    raise ValueError(case)


def c_array(xs):
    buf = array.array("i", xs)
    return (ctypes.c_int * len(buf)).from_buffer(buf), buf


def cside_us(arr, n, reps):
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        LIB.p2_mode(arr, n)
        dt = time.perf_counter() - t0
        if dt < best:
            best = dt
    return best * 1e6


def mem_case(case, n):
    """子进程：生成器直接灌进缓冲区（避免 list 抬高峰值）-> 记峰值 -> 调一次 -> 再记。"""
    buf = array.array("i", make_gen(case, n))
    arr = (ctypes.c_int * n).from_buffer(buf)
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    r = LIB.p2_mode(arr, n)
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    input_kb = n * 4 / 1024
    print(f"{case} n={n} mode={r:.0f} input={input_kb:.0f}KiB "
          f"heap_delta={(after - before)}KiB budget={0.2 * input_kb:.0f}KiB", flush=True)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--mem":
        mem_case(sys.argv[2], int(sys.argv[3]))
        return

    # ---- 正确性：六种形状，小档与参考实现逐一核对 ----
    print("== correctness (vs Counter, tie -> min) ==", flush=True)
    ok = True
    for case in ("mod1k", "allsame", "tie", "wide", "sparse", "hugecard"):
        for n in (1, 2, 3, 255, 256, 5000, 50000):
            xs = make(case, n)
            got = perf2.mode(xs)
            want = ref_mode(xs)
            if got != want:
                print(f"  FAIL {case} n={n}: got {got}, want {want}")
                ok = False
    print("  all pass" if ok else "  FAILURES", flush=True)
    if not ok:
        sys.exit(1)

    # ---- 封送次数：整批一次进缓冲、一次调用 ----
    print("== marshaling ==", flush=True)
    calls = []
    real = LIB.p2_mode
    class Probe:
        def __call__(self, *a):
            calls.append(1)
            return real(*a)
    LIB.p2_mode = Probe()
    perf2.mode(make("mod1k", 5000))
    LIB.p2_mode = real
    print(f"  p2_mode crossings per query: {len(calls)} (buffer build is the other one)")

    # ---- 性能：四档 ----
    print("== timing (C side, best of reps) ==", flush=True)
    tiers = [(5_000, 2000), (50_000, 300), (1_000_000, 20), (10_000_000, 5)]
    for n, reps in tiers:
        xs = make("mod1k", n)
        arr, buf = c_array(xs)
        us = cside_us(arr, n, reps)
        t0 = time.perf_counter()
        perf2.mode(xs)
        e2e_us = (time.perf_counter() - t0) * 1e6
        del xs, arr, buf
        flag = ""
        if n == 5_000:
            flag = "OK" if us <= 60 else "OVER 60us"
        if n == 10_000_000:
            flag = "OK" if us <= 40_000 else "OVER 40ms"
        print(f"  n={n:>9}: C {us:10.1f} us   end-to-end {e2e_us:10.1f} us  {flag}")

    # ---- 堆占用：10M 三档路径各跑一次子进程 ----
    print("== heap (10M, subprocess peak delta vs 20% of input) ==", flush=True)
    for case in ("mod1k", "wide", "sparse", "hugecard"):
        os.system(f"{sys.executable} {os.path.join(HERE, 'bench_mode.py')} --mem {case} 10000000")


if __name__ == "__main__":
    main()
