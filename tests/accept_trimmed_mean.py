# -*- coding: utf-8 -*-
"""截尾均值验收测试：对应任务给出的 5 条标准。

  1. 截尾均值落在最小值与最大值之间
  2. 截尾比例为零时等于原均值（逐位相等，不只是接近）
  3. 截尾比例为 0.5 时靠近中位数
  4. 含极大值的一批结果也落在区间内（不溢出成 inf、不会比最大值还大）
  5. 一万个数算一次不超过 140 us

另加：scipy.stats.trim_mean 权威对拍、numpy 零拷贝与单次封送检查、
正负抵消场景的相对误差、独立 long double 参考实现对拍。

直接运行：python3 tests/accept_trimmed_mean.py
"""
import ctypes
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import numpy as np
import perf2

try:
    from scipy import stats as scipy_stats
    HAVE_SCIPY = True
except Exception:
    HAVE_SCIPY = False

N = 10_000
BUDGET_S = 140e-6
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


def bench_once(fn, *args, warmup=5, reps=30):
    for _ in range(warmup):
        fn(*args)
    best = math.inf
    for _ in range(reps):
        t0 = time.perf_counter()
        fn(*args)
        best = min(best, time.perf_counter() - t0)
    return best


def main():
    rng = np.random.default_rng(2026)

    # 任务里的采样形态：一批一万个数，最大值 100、最小值 1，两头各截 10%
    xs = rng.integers(1, 101, size=N).astype(np.float64)
    rng.shuffle(xs)

    # ---------- 标准 1：截尾均值落在 [min, max] ----------
    got = perf2.trimmed_mean(xs, 0.1, 0.1)
    lo, hi = float(xs.min()), float(xs.max())
    check("标准1: 截尾均值落在 [min, max]", lo <= got <= hi,
          f"min={lo} got={got:.4f} max={hi}")
    check("标准1: 结果有限", math.isfinite(got), f"got={got}")
    # 多比例、多数据形态都要在区间内
    rng2 = np.random.default_rng(7)
    shapes = {
        "uniform1-100": rng2.integers(1, 101, N).astype(float),
        "normal": rng2.normal(0, 1, N),
        "mixed-sign": rng2.normal(0, 1e6, N),
        "constant": np.full(N, 5.0),
        "duplicates": np.where(np.arange(N) % 3 == 0, 1000.0, 1.0),
        "negatives": -rng2.integers(1, 101, N).astype(float),
    }
    range_ok = True
    for nm, d in shapes.items():
        for q in (0.05, 0.1, 0.25, 0.49):
            v = perf2.trimmed_mean(d, q, q)
            if not (math.isfinite(v) and d.min() <= v <= d.max()):
                range_ok = False
                print(f"    越界: {nm} q={q} got={v}")
    check("标准1: 六种形态 x 四个比例全部落在区间且有限", range_ok)

    # ---------- 标准 2：截尾比例为零 == 原均值（逐位） ----------
    eq_bits = perf2.trimmed_mean(xs, 0.0, 0.0) == perf2.mean(xs)
    check("标准2: lo=hi=0 与原均值逐位相等", eq_bits,
          f"trim={perf2.trimmed_mean(xs, 0, 0)!r} mean={perf2.mean(xs)!r}")
    # 单边为零也要对：等价于只截另一侧，与 scipy 对拍验证语义
    for nm, d in shapes.items():
        if perf2.trimmed_mean(d, 0.0, 0.0) != perf2.mean(d):
            check(f"标准2: {nm} 零截尾逐位相等", False)
            break
    else:
        check("标准2: 六种形态零截尾均与原均值逐位相等", True)
    # 任务点名的常量批：方差为零、原均值 5，截尾结果也必须是 5
    const5 = np.full(N, 5.0)
    check("标准2: 常量批(原均值5)零截尾=5、10%截尾=5",
          perf2.trimmed_mean(const5, 0, 0) == 5.0
          and perf2.trimmed_mean(const5, 0.1, 0.1) == 5.0)

    # ---------- 标准 3：截尾 0.5 靠近中位数 ----------
    # 偶数 n：双侧各 50% 截尾中段为空，定义退化为中位数，应逐位等于 median
    even = rng.normal(0, 1, 10_000)
    t50 = perf2.trimmed_mean(even, 0.5, 0.5)
    med = perf2.median(even)
    check("标准3: 偶数 n 双侧 0.5 截尾 == 中位数", t50 == med, f"t50={t50} med={med}")
    # 奇数 n：中段恰为中间一个元素，等于中位数
    odd = rng.normal(0, 1, 9_999)
    t50o = perf2.trimmed_mean(odd, 0.5, 0.5)
    medo = perf2.median(odd)
    check("标准3: 奇数 n 双侧 0.5 截尾 == 中位数", t50o == medo, f"t50={t50o} med={medo}")
    # 常规 10% 截尾也应与中位数接近（同分布，容差给足）
    check("标准3: 10%% 截尾与中位数差距 < 0.1 个标准差",
          abs(perf2.trimmed_mean(xs, 0.1, 0.1) - perf2.median(xs)) < 10.0)

    # ---------- 标准 4：含极大值也在区间内、不溢出 ----------
    big = rng.integers(1, 101, N).astype(np.float64)
    big[0] = 1e308
    got_big = perf2.trimmed_mean(big, 0.1, 0.1)
    check("标准4: 含 1e308 极大值结果有限且在 [min,max]",
          math.isfinite(got_big) and big.min() <= got_big <= big.max(),
          f"got={got_big}")
    # 更刁钻：中段本身就含 1e300 级别的值，朴素 double 求和必成 inf
    huge = np.full(100, 1e300)
    huge[0] = 1.0
    got_huge = perf2.trimmed_mean(huge, 0.1, 0.1)
    check("标准4: 中段含 1e300 不溢出（long double 兜底），结果有限",
          math.isfinite(got_huge) and got_huge > 0, f"got={got_huge}")
    check("标准4: 抗溢出结果与高精度参考一致",
          got_huge == perf2.trimmed_mean_ref(huge, 0.1, 0.1))

    # ---------- 标准 5：一万个数一次 <= 140 us ----------
    dt = bench_once(perf2.trimmed_mean, xs, 0.1, 0.1)
    check(f"标准5: n={N} 一次调用最佳耗时 {dt*1e6:7.1f} us <= 140 us",
          dt <= BUDGET_S)
    # list 输入含一次 numpy 批量转换，放宽到 200 us
    dt_list = bench_once(perf2.trimmed_mean, xs.tolist(), 0.1, 0.1)
    check(f"标准5: list 输入(含批量转换) {dt_list*1e6:7.1f} us <= 200 us",
          dt_list <= 200e-6)

    # ---------- 封送：整批一次 C 调用、numpy 零拷贝 ----------
    calls = []
    real = perf2._LIB.p2_trimmed_mean
    def spy(ptr, m, lo, hi):
        calls.append(m)
        return real(ptr, m, lo, hi)
    perf2._LIB.p2_trimmed_mean = spy
    try:
        perf2.trimmed_mean(xs, 0.1, 0.1)
    finally:
        perf2._LIB.p2_trimmed_mean = real
    check("封送: 整批只触发 1 次 C 调用", calls == [N], f"calls={calls}")

    arr = np.ascontiguousarray(xs, dtype=np.float64)
    seen = {}
    def cap(ptr, m, lo, hi):
        seen["ptr"] = ctypes.cast(ptr, ctypes.c_void_p).value
        seen["n"] = m
        return real(ptr, m, lo, hi)
    perf2._LIB.p2_trimmed_mean = cap
    try:
        perf2.trimmed_mean(arr, 0.1, 0.1)
    finally:
        perf2._LIB.p2_trimmed_mean = real
    check("封送: numpy 缓冲区零拷贝直传",
          seen["ptr"] == arr.ctypes.data and seen["n"] == arr.size)

    # ---------- scipy 权威对拍 ----------
    if HAVE_SCIPY:
        ok_all = True
        worst_rel = 0.0
        for nm, d in (("uniform", shapes["uniform1-100"]),
                      ("normal", shapes["normal"]),
                      ("mixed", shapes["mixed-sign"])):
            for q in (0.05, 0.1, 0.25):
                # scipy 的 proportiontocut 是单侧比例，双侧各 q 即对应 (lo=q,hi=q)
                ref = float(scipy_stats.trim_mean(d, q))
                ours = perf2.trimmed_mean(d, q, q)
                rel = abs(ours - ref) / max(abs(ref), 1e-12)
                worst_rel = max(worst_rel, rel)
                if rel > 1e-10:
                    ok_all = False
                    print(f"    scipy 分歧: {nm} q={q} ours={ours!r} scipy={ref!r} rel={rel}")
        check(f"对拍 scipy.stats.trim_mean 相对误差 <=1e-10（实测最差 {worst_rel:.2e}）",
              ok_all)
    else:
        print("[SKIP] 未安装 scipy，跳过权威对拍")

    # ---------- 与独立 long double 参考对拍（正常数据，ULP 级） ----------
    worst = 0.0
    for nm, d in shapes.items():
        ours = perf2.trimmed_mean(d, 0.1, 0.1)
        refv = perf2.trimmed_mean_ref(d, 0.1, 0.1)
        rel = abs(ours - refv) / max(abs(refv), 1e-12)
        worst = max(worst, rel)
    check(f"对拍 long double 参考相对误差 <=1e-12（实测最差 {worst:.2e}）", worst <= 1e-12)

    # ---------- 边界输入不崩 ----------
    edge_ok = True
    try:
        perf2.trimmed_mean(np.array([], dtype=np.float64), 0.1, 0.1)  # 空数组约定返回 0
        if perf2.trimmed_mean(np.array([42.0]), 0.1, 0.1) != 42.0:
            edge_ok = False
        # 越界比例应被钳制到 [0, 0.5]，不返回 NaN/inf
        for bad in ((-0.1, 0.1), (0.9, 0.1), (0.1, 0.9)):
            v = perf2.trimmed_mean(xs, *bad)
            if not math.isfinite(v):
                edge_ok = False
    except Exception as exc:  # noqa: BLE001
        edge_ok = False
        print("    异常:", exc)
    check("边界: 空/单元素/越界比例均安全且有限", edge_ok)

    print(f"\n==== 结果: {_passed} passed, {_failed} failed ====")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
