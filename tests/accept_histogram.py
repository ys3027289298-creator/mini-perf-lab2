# -*- coding: utf-8 -*-
"""直方图验收：把任务给出的每条判据变成可执行断言。

判据（与任务逐条对应）
----------------------
C1  一万个数整批只过两次封送：一次 FFI 进 C（输入整块指针），一次返回
    （输出整块），Python 侧无逐元素循环；list 输入也只有一次批量转换。
C2  一万个数落 20 个桶 <= 50 us（缓冲常驻、C 侧一次计算）。
C3  一千万个数落桶 <= 30 ms。
C4  每个桶里的计数与逐个判断完全一致（独立逐点参考，逐桶相等）。
C5  落桶之后各桶计数之和等于总数。
C6  落桶本身的堆占用 <= 输入的两成（C 内核零堆分配，栈上查表除外）。
C7  10^4 .. 10^7 逐档放大都满足 C1..C6。
C8  桶数 4 / 8 / 16 / 32 / 64 / 128 / 256 / 512 / 1024 逐档放大都满足
    C2、C4、C5。

直接运行：python3 tests/accept_histogram.py
任一硬判据失败 -> 退出码 1。
"""
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import numpy as np  # noqa: E402
import perf2  # noqa: E402

SIZES = [10_000, 100_000, 1_000_000, 10_000_000]
NBINS = [4, 8, 16, 32, 64, 128, 256, 512, 1024]
BUDGET_10K_S = 50e-6
BUDGET_10M_S = 30e-3

_fails = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not ok:
        _fails.append(name)


def budget(n):
    """10k=50us、10M=30ms 两锚点线性内插；锚点外取锚点值。"""
    if n <= SIZES[0]:
        return BUDGET_10K_S
    if n >= SIZES[-1]:
        return BUDGET_10M_S
    f = (n - SIZES[0]) / (SIZES[-1] - SIZES[0])
    return BUDGET_10K_S + (BUDGET_10M_S - BUDGET_10K_S) * f


def best(fn, reps):
    for _ in range(3):
        fn()
    b = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        b = min(b, time.perf_counter_ns() - t0)
    return b / 1e9


def ref_hist(a, nbins, lo, hi):
    """独立逐点参考：每个点都按题面公式单独判桶（O(n) 但逐点重算端点）。"""
    mn, mx = lo, hi
    for v in a:
        if v < mn:
            mn = v
        if v > mx:
            mx = v
    out = [0] * nbins
    if nbins == 0 or len(a) == 0:
        return out
    if mx <= mn:
        out[0] = len(a)
        return out
    span = float(mx) - float(mn)
    k = float(nbins - 1)
    for v in a:
        b = int((float(v) - float(mn)) / span * k + 0.5)
        if b >= nbins:
            b = nbins - 1
        out[b] += 1
    return out


# ---------------- 堆计数 ----------------
# C 内核的零堆分配由 tests/test_histogram.c 用 -Wl,--wrap=malloc/... 直接
# 证明（宽值域逐点路径和窄值域查表路径各一次计数为 0，查表在栈上）。
# 这里在 Python 侧用 tracemalloc 核实包装层调用不额外分配整份数据。
import tracemalloc  # noqa: E402


class HeapTrace:
    """统计一次调用期间 Python 侧新增分配的峰值。"""

    def __enter__(self):
        tracemalloc.start()
        self._base, _ = tracemalloc.get_traced_memory()
        return self

    def __exit__(self, *exc):
        cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.peak_delta = max(0, peak - self._base)
        return False


def main():
    rng = np.random.default_rng(20240101)

    # ---------- C1：整批只过两次封送 ----------
    print("[C1] 封送")
    for n in (10_000, 100_000):
        a = rng.integers(-5, 1000, n, dtype=np.int32)
        buf = np.zeros(20, dtype=np.int32)
        perf2.reset_call_counter()
        perf2.hist(a, 20, 0, 999, out=buf)
        check(f"n={n} 整批 FFI 进入 C 恰好 1 次（进入+返回=两次封送）",
              perf2.FFI_CALLS == 1, f"FFI_CALLS={perf2.FFI_CALLS}")
    # numpy 输入零拷贝：传给 C 的指针就是输入缓冲地址
    a = np.ascontiguousarray(rng.integers(0, 100, 10_000, dtype=np.int32))
    seen = {}

    real = perf2._LIB.p2_histogram
    def spy(ptr_in, n, ptr_out, nb, lo, hi):
        seen["in"] = ctypes.cast(ptr_in, ctypes.c_void_p).value
        seen["out"] = ctypes.cast(ptr_out, ctypes.c_void_p).value
        return real(ptr_in, n, ptr_out, nb, lo, hi)
    perf2._LIB.p2_histogram = spy
    try:
        out = np.zeros(20, dtype=np.int32)
        perf2.hist(a, 20, 0, 99, out=out)
    finally:
        perf2._LIB.p2_histogram = real
    check("numpy 输入零拷贝（C 收到的就是输入缓冲地址）",
          seen.get("in") == a.ctypes.data, f"{seen.get('in')} vs {a.ctypes.data}")
    check("numpy 输出复用调用方缓冲（零拷贝写回）",
          seen.get("out") == out.ctypes.data)

    # list 输入：一次批量转换，C 只进 1 次；不能出现逐元素 ctypes 构造
    xs = [int(v) for v in rng.integers(0, 1000, 10_000)]
    perf2.reset_call_counter()
    r = perf2.hist(xs, 20, 0, 999)
    check("list 输入整批一次 FFI（批量转换）", perf2.FFI_CALLS == 1)
    check("list 输入结果与 numpy 输入一致",
          r.tolist() == perf2.hist(np.asarray(xs, dtype=np.int32), 20, 0, 999).tolist())

    # ---------- C2/C3 + C4/C5/C6 + C7：规模逐档 ----------
    print("[C7] 规模 10^4 .. 10^7 逐档")
    for n in SIZES:
        a = rng.integers(-5, 100_000, n, dtype=np.int32)
        # 覆盖三种值域：窄（查表路径）/ 中（逐点路径）/ 宽（极端）
        for lo, hi, label in ((-5, 99_999, "range100k"), (0, 999, "range1000"),
                              (-2_000_000_000, 2_000_000_000, "wide")):
            data = rng.integers(lo, min(hi, lo + 2**31 - 1), n, dtype=np.int32)
            data = np.clip(data, lo, hi)
            buf = np.zeros(20, dtype=np.int32)
            t = best(lambda: perf2.hist(data, 20, lo, hi, out=buf), 3 if n >= 10_000_000 else 30)
            with HeapTrace() as ht:
                perf2.hist(data, 20, lo, hi, out=buf)
            heap = ht.peak_delta
            limit = 0.2 * data.nbytes
            check(f"n={n:>9} {label:>9} 耗时 {t*1e3:8.3f} ms <= 预算 {budget(n)*1e3:.3f} ms",
                  t <= budget(n))
            check(f"n={n:>9} {label:>9} 桶和 == n", int(buf.sum()) == n,
                  f"sum={int(buf.sum())}")
            check(f"n={n:>9} {label:>9} 每桶计数 == 逐点参考",
                  buf.tolist() == ref_hist(data, 20, lo, hi))
            check(f"n={n:>9} {label:>9} 落桶堆增量 {heap:>10d} B <= 两成输入 {int(limit)} B",
                  heap <= limit, f"heap={heap} limit={limit}")

    # ---------- C8：桶数逐档 ----------
    print("[C8] 桶数 4..1024 逐档（n=10,000 与 n=10,000,000）")
    for n in (10_000, 10_000_000):
        a = rng.integers(-5, 100_000, n, dtype=np.int32)
        for nb in NBINS:
            buf = np.zeros(nb, dtype=np.int32)
            reps = 3 if n >= 10_000_000 else 30
            t = best(lambda: perf2.hist(a, nb, -5, 99_999, out=buf), reps)
            ok_time = t <= budget(n)
            ok_ref = buf.tolist() == ref_hist(a, nb, -5, 99_999)
            ok_sum = int(buf.sum()) == n
            check(f"n={n:>9} nbins={nb:>4} 耗时 {t*1e3:8.3f} ms 达标={ok_time} "
                  f"逐点一致={ok_ref} 桶和={ok_sum}",
                  ok_time and ok_ref and ok_sum)

    # ---------- 退化输入 ----------
    print("[边界]")
    check("nbins=0 不越界且不写输出",
          perf2.hist(np.zeros(10, dtype=np.int32), 0, 0, 9).size == 0)
    z = np.full(1000, 7, dtype=np.int32)
    check("全部相等（lo=hi=data）落 0 号桶", perf2.hist(z, 16, 7, 7)[0] == 1000)
    check("全部落在区间内：由逐点公式决定桶号",
          perf2.hist(z, 16, 0, 100).tolist() == ref_hist(z, 16, 0, 100))
    e = np.zeros(0, dtype=np.int32)
    check("n=0 全 0", int(perf2.hist(e, 16, 0, 100).sum()) == 0)
    check("lo > hi 退化不崩溃且桶和 == n",
          int(perf2.hist(np.arange(100, dtype=np.int32), 7, 10, 0).sum()) == 100)
    ext = np.array([-2**31, 2**31 - 1, 0], dtype=np.int32)
    check("INT_MIN/INT_MAX 不溢出且桶和 == 3",
          int(perf2.hist(ext, 8, -2**31, 2**31 - 1).sum()) == 3)

    if _fails:
        print(f"\n{len(_fails)} 条判据未达标")
        return 1
    print("\n全部判据通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
