# -*- coding: utf-8 -*-
"""相关系数正确性、封送次数、性能与内存测试。

直接运行：python3 tests/test_corr.py
性能与内存类断言只在 CPython + numpy 环境生效；纯正确性测试不依赖 numpy。
"""
import ctypes
import math
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402
from array import array  # noqa: E402

try:
    import numpy as np
    HAVE_NP = True
except ImportError:
    HAVE_NP = False

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS " if cond else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def ref_corr(x, y):
    """朴素顺序逐对累加参考（题目口径），不含 Python 内置 sum 的补偿求和。"""
    n = len(x)
    if n < 2:
        return 0.0
    sx = sy = 0.0
    for a, b in zip(x, y):
        sx += float(a)
        sy += float(b)
    mx, my = sx / n, sy / n
    sxy = sxx = syy = 0.0
    for a, b in zip(x, y):
        dx = float(a) - mx
        dy = float(b) - my
        sxy += dx * dy
        sxx += dx * dx
        syy += dy * dy
    if sxx <= 0 or syy <= 0:
        return 0.0
    r = sxy / math.sqrt(sxx * syy)
    return min(1.0, max(-1.0, r))


def test_accuracy():
    print("[正确性] 与朴素逐对累加参考对比")
    rng_seed = 1
    worst = 0.0
    for _ in range(50):
        rng_seed = (rng_seed * 1103515245 + 12345) & 0x7fffffff
        n = 50 + rng_seed % 4000
        # 简单 LCG 造数据，避免依赖 numpy
        x, y, s = [], [], rng_seed
        for i in range(n):
            s = (s * 1103515245 + 12345) & 0x7fffffff
            x.append((s % 10000) / 100.0 - 50.0)
            s = (s * 1103515245 + 12345) & 0x7fffffff
            y.append((s % 10000) / 100.0 - 50.0 + (i % 3))
        got = perf2.corr(x, y)
        ref = ref_corr(x, y)
        spacing = math.ldexp(1.0, math.frexp(abs(ref))[1] - 53) if ref else 1e-16
        ulp = abs(got - ref) / spacing
        worst = max(worst, ulp)
    check("50 组随机数据最大 ULP 偏差在合理量级（< 2000）", worst < 2000, "worst=%.1f ULP" % worst)

    if HAVE_NP:
        # 与工业实现 numpy.corrcoef 对比，含大偏移/量纲悬殊等对抗数据
        ulps = []
        for seed in range(120):
            r = np.random.default_rng(seed)
            kind, n = seed % 4, int(r.integers(100, 5000))
            if kind == 0:
                x, y = r.normal(0, 1, n), r.normal(0, 1, n)
            elif kind == 1:
                x = r.normal(1e9, 1, n)
                y = x * 2 + r.normal(0, 1e-5, n)
            elif kind == 2:
                x, y = r.normal(0, 1e6, n), r.normal(0, 1e-6, n)
            else:
                x, y = r.integers(0, 10, n) + 0.0, r.integers(0, 10, n) + 0.0
            nr = float(np.corrcoef(x, y)[0, 1])
            sp = np.spacing(abs(nr)) if nr not in (0.0, -0.0) else 1e-16
            ulps.append(abs(perf2.corr(x, y) - nr) / sp)
        check("120 组含对抗数据对 numpy 最大 ULP < 2000", max(ulps) < 2000,
              "max=%.0f 中位=%.0f" % (max(ulps), np.median(ulps)))


def test_edges():
    print("[边界]")
    if HAVE_NP:
        z = np.arange(100000, dtype=np.float64) + 1e12
        check("完全正相关严格等于 1.0（含大偏移）", perf2.corr(z, z) == 1.0, repr(perf2.corr(z, z)))
        check("完全负相关严格等于 -1.0", perf2.corr(z, -z) == -1.0)
        check("零方差列返回 0.0（y 常量）", perf2.corr(z, np.zeros_like(z)) == 0.0)
    check("零方差列返回 0.0（x 常量）", perf2.corr([7.0] * 100, list(range(100))) == 0.0)
    check("n<2 返回 0.0", perf2.corr([1.0], [2.0]) == 0.0 and perf2.corr([], []) == 0.0)
    check("手工完全正相关 = 1.0", perf2.corr([1., 2., 3., 4., 5.], [2., 4., 6., 8., 10.]) == 1.0)
    check("手工完全负相关 = -1.0", perf2.corr(list(range(5)), list(range(4, -1, -1))) == -1.0)
    try:
        perf2.corr([1.0, 2.0], [1.0])
        check("长度不一致抛 ValueError", False)
    except ValueError:
        check("长度不一致抛 ValueError", True)


def test_input_forms():
    print("[输入形态] 各缓冲/容器结果一致")
    base = [float((i * 37) % 97) for i in range(2000)]
    other = [float((i * 53) % 89) + (i % 2) for i in range(2000)]
    expected = perf2.corr(base, other)
    forms = {
        "tuple": (tuple(base), tuple(other)),
        "array('d')": (array("d", base), array("d", other)),
        "ctypes 数组": ((ctypes.c_double * 2000)(*base), (ctypes.c_double * 2000)(*other)),
        "memoryview": (memoryview(array("d", base)), memoryview(array("d", other))),
    }
    if HAVE_NP:
        ro = np.array(other)
        ro.setflags(write=False)
        forms["numpy 连续 float64"] = (np.array(base), np.array(other))
        forms["numpy 只读"] = (np.array(base), ro)
        forms["numpy float32 整块转"] = (np.array(base, np.float32), np.array(other, np.float32))
    for name, (a, b) in forms.items():
        got = perf2.corr(a, b)
        check(name, got == expected or abs(got - expected) <= 2 * np.spacing(abs(expected))
              if HAVE_NP else got == expected, repr(got))


def test_zero_copy_and_crossings():
    print("[封送] 整批两次封送、零拷贝地址一致")
    if not HAVE_NP:
        check("零拷贝验证需要 numpy（跳过）", True)
        return
    xn = np.arange(100.0)
    ya = array("d", range(100))
    seen = {}
    real = perf2._LIB.p2_corr

    def spy(px, py, n):
        seen["x"] = ctypes.cast(px, ctypes.c_void_p).value
        seen["y"] = ctypes.cast(py, ctypes.c_void_p).value
        return real(px, py, n)

    perf2._LIB.p2_corr = spy
    perf2.corr(xn, ya)
    perf2._LIB.p2_corr = real
    check("numpy 零拷贝（C 收到原缓冲地址）", seen["x"] == xn.ctypes.data)
    check("array 零拷贝（C 收到原缓冲地址）", seen["y"] == ya.buffer_info()[0])

    count = {"n": 0}

    def counting(px, py, n):
        count["n"] += 1
        return real(px, py, n)

    perf2._LIB.p2_corr = counting
    perf2.corr(xn, xn)
    perf2._LIB.p2_corr = real
    check("一次 corr 恰好一次 C 跨界调用", count["n"] == 1, "got %d" % count["n"])

    bc = {"n": 0}
    real_b = perf2._LIB.p2_corr_batch

    def spy_b(px, py, n, m, out):
        bc["n"] += 1
        return real_b(px, py, n, m, out)

    perf2._LIB.p2_corr_batch = spy_b
    m, n = 5, 100
    xb = np.arange(n * m, dtype=float)
    yb = np.arange(n * m, dtype=float) * 0.5
    out = perf2.corr_batch(xb, yb, n, m)
    perf2._LIB.p2_corr_batch = real_b
    check("corr_batch 一次 C 跨界、结果逐对一致",
          bc["n"] == 1 and all(out[k] == perf2.corr(xb[k * n:(k + 1) * n],
                                                    yb[k * n:(k + 1) * n]) for k in range(m)))


def test_perf_and_memory():
    print("[性能/内存]")
    if not HAVE_NP:
        check("性能/内存基准需要 numpy（跳过）", True)
        return

    def timed(fn, rep):
        fn()
        t0 = time.perf_counter()
        for _ in range(rep):
            fn()
        return (time.perf_counter() - t0) / rep

    # n=5000：算一次 <= 100us
    n = 5000
    x = np.ascontiguousarray(np.random.default_rng(0).normal(0, 1, n))
    y = np.ascontiguousarray(np.random.default_rng(1).normal(0, 1, n))
    t5k = timed(lambda: perf2.corr(x, y), 2000)
    check("5000 对算一次 <= 100us", t5k <= 100e-6, "%.1f us" % (t5k * 1e6))

    # n=10M：算一次 <= 80ms
    n = 10_000_000
    x = np.ascontiguousarray(np.random.default_rng(2).normal(0, 1, n))
    y = np.ascontiguousarray(np.random.default_rng(3).normal(0, 1, n))
    data_bytes = 2 * n * 8
    t10m = timed(lambda: perf2.corr(x, y), 10)
    check("1000 万对算一次 <= 80ms", t10m <= 80e-3, "%.1f ms" % (t10m * 1e3))

    # 内存：corr 内 Python 峰值分配远小于数据本身（零拷贝，应仅几 KB）
    tracemalloc.start()
    perf2.corr(x, y)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    check("峰值内存 <= 数据两倍（零拷贝路径实测应≈0）",
          peak < data_bytes, "peak=%.1f KB, 数据=%.0f MB" % (peak / 1024, data_bytes / 1e6))

    # 线性扩展：10M 每点耗时不应比 5k 差一个数量级（防 O(n^2) 复发）
    check("从 5k 到 10M 线性扩展（每点耗时漂移 < 5x）",
          (t10m / 10_000_000) / (t5k / 5000) < 5.0,
          "%.2fx" % ((t10m / 10_000_000) / (t5k / 5000)))


def main():
    test_accuracy()
    test_edges()
    test_input_forms()
    test_zero_copy_and_crossings()
    test_perf_and_memory()
    print("\n" + ("全部通过 ✅" if not FAILS else "%d 项失败 ❌: %s" % (len(FAILS), FAILS)))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
