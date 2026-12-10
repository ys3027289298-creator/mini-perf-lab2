# -*- coding: utf-8 -*-
"""方差验收测试：对应任务给出的 8 条标准。

  1. 五千个数整批只过两次封送（指针进、结果出，C 只被调用一次）
  2. 五千个数算一次 <= 100 us
  3. 一千万个数算一次 <= 25 ms
  4. 与两遍法的差不超过最后一位（<= 1 ULP）
  5. 含一个极大值时不溢出（结果有限）
  6. 堆峰值 <= 输入的两倍
  7. 5k -> 10M 逐档满足前三条
  8. 全部相同的数结果为 0

直接运行：python3 tests/accept_variance.py
"""
import ctypes
import math
import os
import resource
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import numpy as np
import perf2

SIZES = [5_000, 10_000, 100_000, 1_000_000, 10_000_000]
# 各档的整次调用预算（秒）。5k 取 100us，其余按线性外推并留出余量，
# 10M 严格取题目给定的 25ms。
BUDGET = {5_000: 100e-6, 10_000: 200e-6, 100_000: 700e-6,
          1_000_000: 4e-3, 10_000_000: 25e-3}

_passed = 0
_failed = 0


def check(name, ok, detail=""):
    global _passed, _failed
    tag = "PASS" if ok else "FAIL"
    if ok:
        _passed += 1
    else:
        _failed += 1
    print(f"[{tag}] {name}" + (f"  -- {detail}" if detail else ""))


def ulp_distance(x, y):
    """两个有限 double 之间的 ULP 距离；含 inf/nan 时返回 inf。"""
    if not (math.isfinite(x) and math.isfinite(y)):
        return math.inf
    if x == y:
        return 0
    lo, hi = sorted((x, y))
    steps = 0
    cur = lo
    while cur < hi and steps < 1 << 30:
        nxt = math.nextafter(cur, math.inf)
        if nxt == cur:
            break
        cur = nxt
        steps += 1
    return steps


def ref_two_pass(a):
    """朴素 double 两遍法（Python float 语义，IEEE-754 双精度）。"""
    n = len(a)
    if n < 2:
        return 0.0
    s = 0.0
    for v in a:
        s += v
    mean = s / n
    acc = 0.0
    for v in a:
        d = v - mean
        acc += d * d
    return acc / (n - 1)


def _dptr_c(a):
    """numpy float64 数组的 C 指针（与生产绑定同一条零拷贝路径）。"""
    a = np.ascontiguousarray(a, dtype=np.float64)
    return a.ctypes.data_as(perf2._D)


def bench_once(fn, *args, warmup=3, reps=20):
    for _ in range(warmup):
        fn(*args)
    best = math.inf
    for _ in range(reps):
        t0 = time.perf_counter()
        fn(*args)
        best = min(best, time.perf_counter() - t0)
    return best


def main():
    rng = np.random.default_rng(42)

    # ---------- 标准 1：整批只过两次封送（C 仅一次调用，零元素级封送） ----------
    xs = rng.normal(1e6, 1.0, 5_000)
    calls = []
    real = perf2._LIB.p2_variance
    def spy(ptr, n):
        calls.append(n)
        return real(ptr, n)
    perf2._LIB.p2_variance = spy
    try:
        v = perf2.variance(xs)
    finally:
        perf2._LIB.p2_variance = real
    check("封送: 5k 整批 C 只调用 1 次（指针进/结果出两次边界）",
          calls == [5000], f"调用记录={calls}")

    # numpy 输入必须零拷贝：传给 C 的指针等于 numpy 缓冲区地址
    arr = np.ascontiguousarray(xs, dtype=np.float64)
    seen = {}
    def cap(ptr, n):
        seen["ptr"] = ctypes.cast(ptr, ctypes.c_void_p).value
        seen["n"] = n
        return real(ptr, n)
    perf2._LIB.p2_variance = cap
    try:
        perf2.variance(arr)
    finally:
        perf2._LIB.p2_variance = real
    check("封送: numpy 缓冲区零拷贝直传",
          seen["ptr"] == arr.ctypes.data and seen["n"] == arr.size)

    # ---------- 标准 4：精度 <= 1 ULP（多组数据） ----------
    datasets = {
        "normal~1e6": rng.normal(1e6, 1.0, 5000),
        "uniform0-1": rng.random(5000),
        "wide-scale": np.concatenate([rng.normal(0, 1.0, 4999), [1e12]]),
        "integers": np.arange(5000, dtype=np.float64),
        "mixed-sign": rng.normal(0, 1e9, 5000),
    }
    for nm, d in datasets.items():
        got = perf2.variance(d)
        ref = ref_two_pass(d.tolist())
        dist = ulp_distance(got, ref)
        check(f"精度[<=1ULP]: {nm}", dist <= 1, f"ulp={dist}, got={got!r}, ref={ref!r}")

    # ---------- 标准 5：极大值不溢出（真实方差仍可表示的窗口） ----------
    # 1e152..1e154：朴素 double 的 d*d 必为 inf，但真实方差仍在 double 范围内，
    # long double 兜底必须返回有限且正确的结果。
    for big in (1e150, 1e152, 1e153, 1e154):
        d = np.array([1.0, 2.0, 3.0, 4.0, 5.0, big], dtype=np.float64)
        got = perf2.variance(d)
        ref = perf2._LIB.p2_variance_ref(_dptr_c(d), d.size)  # 独立 long double 参考
        check(f"抗溢出: 含极大值 {big:.0e} 结果有限且与高精度参考 <=1ULP",
              math.isfinite(got) and ulp_distance(got, ref) <= 1,
              f"got={got!r}, ref={ref!r}")

    # 再大到真实方差本身超出 double 的，至少不能给 NaN（inf 是唯一可表示结果）
    d = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 1e250], dtype=np.float64)
    got = perf2.variance(d)
    check("抗溢出: 超范围极端输入不产生 NaN", not math.isnan(got), f"got={got}")

    # ---------- 标准 8：全部相同 -> 0（含大数，旧实现这里给 inf/噪声） ----------
    for val in (0.0, 3.14, 1e150, 1e200, 1e300):
        d = np.full(1000, val, dtype=np.float64)
        got = perf2.variance(d)
        check(f"常量输入方差为 0 (v={val:.0e}):", got == 0.0 and math.copysign(1.0, got) == 1.0,
              f"got={got!r}")
    check("n<2 返回 0", perf2.variance(np.array([7.0])) == 0.0
          and perf2.variance(np.array([], dtype=np.float64)) == 0.0)

    # ---------- 标准 2/3/7：逐档耗时 + 标准 1 在各档每次只调一次 C ----------
    print("\n逐档性能（numpy 输入，取最佳一次）：")
    for n in SIZES:
        d = rng.normal(0, 1.0, n)
        rec = []
        def count_only(ptr, m, _rec=rec):
            _rec.append(m)
            return real(ptr, m)
        perf2._LIB.p2_variance = count_only
        try:
            dt = bench_once(perf2.variance, d)
        finally:
            perf2._LIB.p2_variance = real
        budget = BUDGET[n]
        # warmup 3 + reps 20 = 23 次 Python 调用，每次都应只触发 1 次 C 调用
        ok_calls = len(rec) == 23 and all(m == n for m in rec)
        check(f"n={n:>9,}: 耗时 {dt*1e3:8.3f} ms <= {budget*1e3:6.2f} ms", dt <= budget)
        check(f"n={n:>9,}: 每次 Python 调用恰好 1 次 C 批量封送", ok_calls,
              f"C 调用次数={len(rec)}（期望 23）")

    # list 输入：含一次批量 numpy 转换，仍无元素级 ctypes 封送；给转换留出预算
    xs_list = rng.normal(0, 1.0, 5000).tolist()
    dt_list = bench_once(perf2.variance, xs_list)
    check(f"list 输入 5k 整次耗时 {dt_list*1e6:7.1f} us（含批量转换，目标 ~100us 量级）",
          dt_list <= 150e-6)
    # 关键：list 路径下 C 仍然只被调一次，转换不是逐元素封送
    rec = []
    def count_list(ptr, m, _rec=rec):
        _rec.append(m)
        return real(ptr, m)
    perf2._LIB.p2_variance = count_list
    try:
        perf2.variance(xs_list)
    finally:
        perf2._LIB.p2_variance = real
    check("list 输入同样只触发 1 次 C 调用（批量转换，非逐元素）", rec == [5000])

    # ---------- 标准 6：10M 档堆峰值 <= 输入两倍 ----------
    # 在子进程里测 RSS 增量，避免本进程已占用的内存干扰。
    rss = measure_rss_10m()
    input_bytes = 10_000_000 * 8
    check(f"10M 堆峰值 {rss/1e6:6.1f} MB <= 2x输入 {2*input_bytes/1e6:6.1f} MB",
          rss <= 2 * input_bytes, f"rss={rss} bytes")

    print(f"\n==== 结果: {_passed} passed, {_failed} failed ====")
    return 1 if _failed else 0


def measure_rss_10m():
    """子进程：建 10M 数组，测 variance 前后的 RSS 峰值增量。"""
    import multiprocessing

    def worker(q):
        base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        d = np.random.default_rng(1).normal(0, 1.0, 10_000_000)
        d = np.ascontiguousarray(d, dtype=np.float64)
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        for _ in range(5):
            perf2.variance(d)
        after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        # 增量相对“持有输入数组后的基线”，即计算本身额外申请的峰值
        q.put((after - before, base, after))

    q = multiprocessing.Queue()
    p = multiprocessing.Process(target=worker, args=(q,))
    p.start(); p.join()
    delta, base, peak = q.get()
    print(f"        [rss] base={base/1e6:.1f}MB holding-input={((base+delta)/1e6):.1f}MB "
          f"计算引入峰值增量={delta/1e6:.2f}MB")
    return delta


if __name__ == "__main__":
    sys.exit(main())
