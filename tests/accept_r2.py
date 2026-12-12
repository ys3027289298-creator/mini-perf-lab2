# -*- coding: utf-8 -*-
"""决定系数 R^2 验收：把题目给出的判据逐条变成硬检查，任一失败退出码为 1。

题目要求（同时满足才成立）：
  1. 结果按定义落在 [0, 1]，任何数据下都不得大于 1（旧实现采样到 1.7）；
  2. 两批完全一样时结果严格为 1.0；
  3. 两批完全不相干时结果接近 0（旧实现采样到 -0.3）；
  4. 整批平移（含两边各自加大偏移）后结果不变；
  5. 性能：900 万对 <= 53 ms，1800 万对 <= 106 ms（连续 float64 缓冲、
     一次 ctypes 调用的真实口径，best-of 计时）；
  6. 只有两个数时也对（n=2 的手工例 + 小样本逐点对拍）；
  7. 各输入形态（list / tuple / array('d') / ctypes / memoryview /
     numpy float64，含只读与 float32 转换）结果一致，并与 numpy 对拍。

直接运行：python3 tests/accept_r2.py   （或 make accept）
"""
import ctypes
import math
import os
import sys
import time
from array import array

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

try:
    import numpy as np
    HAVE_NP = True
except ImportError:
    HAVE_NP = False

FAILS = []
CHECKS = 0

N9 = 9_000_000
N18 = 18_000_000
BUDGET_9_MS = 53.0
BUDGET_18_MS = 106.0
INDEP_TOL = 1e-3          # 900 万独立样本的真 R^2 ~ 1e-7，这里只卡“接近零”
NP_TOL = 1e-9             # 与 numpy.corrcoef 平方的绝对容差


def check(name, ok, detail=""):
    global CHECKS
    CHECKS += 1
    print(("  PASS " if ok else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not ok:
        FAILS.append(name)


def ref_r2(x, y):
    """题目口径的纯 Python 参考：含截距一元拟合，R^2 = Cxy^2/(Cxx*Cyy)。"""
    n = len(x)
    if n < 2:
        return 0.0
    mx = sum(float(a) for a in x) / n
    my = sum(float(b) for b in y) / n
    sxy = sxx = syy = 0.0
    for a, b in zip(x, y):
        dx = float(a) - mx
        dy = float(b) - my
        sxy += dx * dy
        sxx += dx * dx
        syy += dy * dy
    if sxx <= 0.0 or syy <= 0.0:
        return 0.0
    return min(1.0, max(0.0, (sxy * sxy) / (sxx * syy)))


def lcg_batch(n, seed):
    """确定性 LCG 造一批 [0,100) 的 double，不依赖 numpy。"""
    out = array("d")
    s = seed & 0xFFFFFFFF
    for _ in range(n):
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        out.append((s % 10000) / 100.0)
    return out


def best_ms(fn, reps):
    fn()  # 预热
    best = math.inf
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = (time.perf_counter() - t0) * 1e3
        samples.append(dt)
        best = min(best, dt)
    return best, samples


def test_definition_and_edges():
    print("[1] 定义区间与边界")
    # 任意随机小批：必须在 [0,1]
    rng = _Rng(1234)
    bad = []
    for t in range(300):
        n = 2 + rng.next() % 200
        x = [rng.uniform(-10, 10) for _ in range(n)]
        y = [rng.uniform(-10, 10) for _ in range(n)]
        r = perf2.r2(x, y)
        if not (0.0 <= r <= 1.0) or math.isnan(r):
            bad.append((n, r))
    check("300 组随机小批结果全部落在 [0,1]", not bad, repr(bad[:3]))

    check("n=0 返回 0.0", perf2.r2([], []) == 0.0)
    check("n=1 返回 0.0", perf2.r2([1.0], [2.0]) == 0.0)
    check("x 零方差返回 0.0", perf2.r2([7.0] * 5, [1, 2, 3, 4, 5]) == 0.0)
    check("y 零方差返回 0.0", perf2.r2([1, 2, 3, 4, 5], [3.0] * 5) == 0.0)
    try:
        perf2.r2([1.0, 2.0], [1.0])
        check("长度不一致抛 ValueError", False)
    except ValueError:
        check("长度不一致抛 ValueError", True)


def test_two_points():
    print("[2] 只有两个数时也对")
    cases = [
        ([1.0, 2.0], [1.0, 2.0], 1.0, "完全相同"),
        ([1.0, 2.0], [2.0, 4.0], 1.0, "严格线性 y=2x"),
        ([1.0, 2.0], [2.0, 1.0], 1.0, "严格反相关"),
        ([0.0, 1.0], [0.0, 1.0], 1.0, "0/1 相同"),
        ([1e9, 1e9 + 1.0], [1e9, 1e9 + 2.0], 1.0, "大偏移两点"),
    ]
    for x, y, expect, label in cases:
        got = perf2.r2(x, y)
        check("n=2 %s -> 1.0 严格相等" % label, got == expect, "got=%r" % got)

    # n=2..60 的随机批与纯 Python 参考逐位/近位对拍
    rng = _Rng(98765)
    worst = 0.0
    for _ in range(200):
        n = 2 + rng.next() % 59
        x = [rng.uniform(-5, 5) for _ in range(n)]
        kind = rng.next() % 3
        if kind == 0:
            y = [v + rng.uniform(-0.01, 0.01) for v in x]
        elif kind == 1:
            y = [rng.uniform(-5, 5) for _ in range(n)]
        else:
            y = [2.0 * v + rng.uniform(-0.5, 0.5) for v in x]
        got = perf2.r2(x, y)
        ref = ref_r2(x, y)
        worst = max(worst, abs(got - ref))
        if abs(got - ref) > 1e-12:
            check("n=%d 对拍参考" % n, False, "got=%.17g ref=%.17g" % (got, ref))
            return
    check("200 组 n=2..60 与题目口径参考最大偏差 < 1e-12", worst < 1e-12,
          "worst=%.2e" % worst)


def test_sampling_scenarios_at_9m():
    print("[3] 九百万采样场景（题目原始观测）")
    if HAVE_NP:
        rng = np.random.default_rng(20261212)
        x = np.ascontiguousarray(rng.normal(0.0, 1.0, N9), dtype=np.float64)
        y_ind = np.ascontiguousarray(rng.normal(0.0, 1.0, N9), dtype=np.float64)
        x_same_copy = x.copy()
    else:
        x = lcg_batch(N9, 11)
        y_ind = lcg_batch(N9, 22)
        x_same_copy = array("d", x)

    r_buf = perf2.r2(x, x)
    r_copy = perf2.r2(x, x_same_copy)
    check("两批完全一样（同一缓冲）严格 = 1.0", r_buf == 1.0, repr(r_buf))
    check("两批完全一样（两份相同数据）严格 = 1.0", r_copy == 1.0, repr(r_copy))

    r_ind = perf2.r2(x, y_ind)
    check("两批完全不相干结果接近零（|R2| < %.0e）" % INDEP_TOL,
          abs(r_ind) < INDEP_TOL and 0.0 <= r_ind <= 1.0, "R2=%.6e" % r_ind)
    check("不相干场景不再出现 1.7 / -0.3 类越界",
          r_ind != 1.7 and r_ind != -0.3 and r_ind <= 1.0, "R2=%.6e" % r_ind)

    if HAVE_NP:
        ref = float(np.corrcoef(x, y_ind)[0, 1]) ** 2
        check("900 万独立批与 numpy.corrcoef 平方一致（< %.0e）" % NP_TOL,
              abs(r_ind - ref) <= NP_TOL, "got=%.12e numpy=%.12e diff=%.2e"
              % (r_ind, ref, abs(r_ind - ref)))
    return x, y_ind


def test_shift_invariance():
    print("[4] 整批平移不变")
    base_x = [float((i * 37) % 1000) - 500.0 for i in range(20000)]
    base_y = [float((i * 53) % 1000) - 500.0 + (i % 7) * 0.25 for i in range(20000)]
    r0 = perf2.r2(base_x, base_y)
    shifts = [0.0, 1.0, 123456.0, 1e6, -1e9, 1e12]
    worst = 0.0
    for sx in shifts:
        for sy in shifts:
            xs = [v + sx for v in base_x]
            ys = [v + sy for v in base_y]
            r = perf2.r2(xs, ys)
            worst = max(worst, abs(r - r0))
    check("20000 点 × 6×6 组独立平移（含 ±1e9/1e12）结果不变（< 1e-10）",
          worst < 1e-10, "r0=%.15g worst_drift=%.2e" % (r0, worst))

    # 极端对抗：arange + 1e12，完全相同的两批必须仍严格为 1
    if HAVE_NP:
        z = np.arange(200_000, dtype=np.float64) + 1e12
        check("大偏移等差序列自比严格 = 1.0", perf2.r2(z, z.copy()) == 1.0,
              repr(perf2.r2(z, z.copy())))
        w = z * 2.0 + 3.0
        check("大偏移下严格线性 y=2x+3 的 R2 ≈ 1（< 1e-12）",
              abs(perf2.r2(z, w) - 1.0) < 1e-12, repr(perf2.r2(z, w)))


def test_input_forms():
    print("[5] 输入形态一致")
    base = [float((i * 37) % 97) for i in range(2000)]
    other = [float((i * 53) % 89) + (i % 2) for i in range(2000)]
    expected = perf2.r2(base, other)
    forms = {
        "list": (base, other),
        "tuple": (tuple(base), tuple(other)),
        "array('d')": (array("d", base), array("d", other)),
        "ctypes double 数组": ((ctypes.c_double * 2000)(*base),
                                (ctypes.c_double * 2000)(*other)),
        "memoryview": (memoryview(array("d", base)), memoryview(array("d", other))),
    }
    if HAVE_NP:
        xn = np.array(base)
        yn = np.array(other)
        ro = yn.copy()
        ro.setflags(write=False)
        forms["numpy float64 C 连续"] = (xn, yn)
        forms["numpy 只读"] = (xn, ro)
        forms["numpy float32 整块转"] = (np.array(base, np.float32),
                                          np.array(other, np.float32))
    ok_all = True
    detail = []
    for name, (a, b) in forms.items():
        got = perf2.r2(a, b)
        good = math.isfinite(got) and abs(got - expected) <= 1e-12
        ok_all &= good
        detail.append("%s=%.12g" % (name, got))
    check("全部输入形态结果一致（容差 1e-12）", ok_all, "; ".join(detail[:4]) + " ...")

    # 零拷贝地址核对：numpy / array 路径 C 收到原缓冲地址
    if HAVE_NP:
        xn = np.arange(100.0)
        ya = array("d", range(100))
        seen = {}
        real = perf2._LIB.p2_r2

        def spy(px, py, n):
            seen["x"] = ctypes.cast(px, ctypes.c_void_p).value
            seen["y"] = ctypes.cast(py, ctypes.c_void_p).value
            return real(px, py, n)

        perf2._LIB.p2_r2 = spy
        perf2.r2(xn, ya)
        perf2._LIB.p2_r2 = real
        check("numpy/array 缓冲零拷贝进 C（地址一致）",
              seen["x"] == xn.ctypes.data and seen["y"] == ya.buffer_info()[0],
              "x=%s y=%s" % (hex(seen["x"] or 0), hex(seen["y"] or 0)))


def test_numpy_accuracy():
    print("[6] 与 numpy 工业实现对拍（含对抗数据）")
    if not HAVE_NP:
        check("numpy 对拍（环境无 numpy，跳过）", True)
        return
    worst = 0.0
    rng = np.random.default_rng(424242)
    for seed in range(120):
        r = np.random.default_rng(seed)
        kind = seed % 5
        n = int(r.integers(2, 5000))
        if kind == 0:
            x, y = r.normal(0, 1, n), r.normal(0, 1, n)
        elif kind == 1:
            x = r.normal(1e9, 1, n)
            y = x * 2.0 + r.normal(0, 1e-5, n)
        elif kind == 2:
            x, y = r.normal(0, 1e6, n), r.normal(0, 1e-6, n)
        elif kind == 3:
            x = r.integers(0, 10, n).astype(np.float64)
            y = r.integers(0, 10, n).astype(np.float64)
        else:
            x = r.uniform(-1e12, 1e12, n)
            y = 0.37 * x + r.normal(0, 1.0, n)
        got = perf2.r2(x, y)
        ref = float(np.corrcoef(x, y)[0, 1]) ** 2
        worst = max(worst, abs(got - ref))
        if abs(got - ref) > 1e-9:
            check("seed=%d kind=%d 对拍 numpy" % (seed, kind), False,
                  "got=%.17g ref=%.17g" % (got, ref))
            return
    check("120 组随机/对抗数据与 numpy 最大偏差 < 1e-9", worst < 1e-9,
          "worst=%.2e" % worst)


def test_perf():
    print("[7] 性能预算（连续 float64 缓冲，一次 ctypes 调用）")
    if HAVE_NP:
        rng = np.random.default_rng(777)
        x9 = np.ascontiguousarray(rng.normal(0, 1, N9), dtype=np.float64)
        y9 = np.ascontiguousarray(rng.normal(0, 1, N9), dtype=np.float64)
        x18 = np.ascontiguousarray(rng.normal(0, 1, N18), dtype=np.float64)
        y18 = np.ascontiguousarray(rng.normal(0, 1, N18), dtype=np.float64)
        form = "numpy float64"
    else:
        print("  （无 numpy，用 array('d')+LCG 造数，路径同样零拷贝）")
        x9, y9 = lcg_batch(N9, 7), lcg_batch(N9, 8)
        x18, y18 = lcg_batch(N18, 7), lcg_batch(N18, 8)
        form = "array('d')"

    b9, s9 = best_ms(lambda: perf2.r2(x9, y9), 7)
    b18, s18 = best_ms(lambda: perf2.r2(x18, y18), 4)
    print("  输入形态 %s" % form)
    print("  n=%d best=%.2f ms samples=%s" % (N9, b9, ["%.1f" % v for v in s9]))
    print("  n=%d best=%.2f ms samples=%s" % (N18, b18, ["%.1f" % v for v in s18]))
    check("900 万对 <= %.0f ms（best-of-7）" % BUDGET_9_MS, b9 <= BUDGET_9_MS,
          "best=%.2f ms，余量 %.1fx" % (b9, BUDGET_9_MS / b9))
    check("1800 万对 <= %.0f ms（best-of-4）" % BUDGET_18_MS, b18 <= BUDGET_18_MS,
          "best=%.2f ms，余量 %.1fx" % (b18, BUDGET_18_MS / b18))
    # 线性扩展：每点耗时两倍数据应同量级（防 O(n^2) 复发）
    per9 = b9 / N9
    per18 = b18 / N18
    check("9M→18M 线性扩展（每点耗时漂移 < 2x）", per18 <= 2.0 * per9,
          "%.3f ns/点 vs %.3f ns/点" % (per9 * 1e6, per18 * 1e6))


class _Rng:
    """极简确定性 LCG，供纯 Python 小批造数。"""

    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFF

    def next(self):
        self.s = (self.s * 1103515245 + 12345) & 0x7FFFFFFF
        return self.s

    def uniform(self, lo, hi):
        return lo + (self.next() / 0x7FFFFFFF) * (hi - lo)


def main():
    print("== perf2.r2 验收 ==")
    test_definition_and_edges()
    test_two_points()
    test_sampling_scenarios_at_9m()
    test_shift_invariance()
    test_input_forms()
    test_numpy_accuracy()
    test_perf()
    print("\n共 %d 项检查，%d 项失败" % (CHECKS, len(FAILS)))
    if FAILS:
        print("❌ 失败: %s" % " | ".join(FAILS))
        sys.exit(1)
    print("✅ 全部通过：区间/全等=1/不相干≈0/平移不变/n=2/性能预算 全部满足")


if __name__ == "__main__":
    main()
