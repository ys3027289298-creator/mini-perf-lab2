#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""p2_moving_min 验收与采样脚本。

五条硬性要求：
  1. 每个窗口的最小值 == 该窗口内重新计算的最小值（暴力 oracle 全量对拍）；
  2. w == 1 时输出等于输入；
  3. 全部相同时输出全部等于那个数；
  4. 输出个数 == n - w + 1；
  5. n=5000 与 n=50000、w=32 两档，C 内核采样 best <= 110 us。

计时对象是“数组已建好、只调 C 函数”的内核时间（与 C 侧 clock_gettime 同口径），
另附 ctypes 完整包装（含 list 转换）的端到端时间作参考。
"""
import ctypes
import importlib.util
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIMIT_US = 110.0
REPS = 300

_lib = None
for cand in (os.path.join(ROOT, "build", "plain", "libperf2.so"),
             os.path.join(ROOT, "build", "asan", "libperf2.so")):
    if os.path.exists(cand):
        _lib = ctypes.CDLL(cand)
        break
if _lib is None:
    raise SystemExit("找不到 libperf2.so，先跑 make")

_D = ctypes.POINTER(ctypes.c_double)
_SZ = ctypes.c_size_t
_lib.p2_moving_min.argtypes = [_D, _SZ, _SZ, _D]
_lib.p2_moving_min.restype = None
_lib.p2_moving_max.argtypes = [_D, _SZ, _SZ, _D]
_lib.p2_moving_max.restype = None

failures = []


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        failures.append(msg)


def oracle_min(xs, w):
    return [min(xs[i:i + w]) for i in range(len(xs) - w + 1)]


def c_min_kernel(xs, w, reps=REPS):
    """返回 (best_us, median_us, result_list)；数组在计时区外建好。"""
    n = len(xs)
    a = (ctypes.c_double * n)(*xs) if n <= 20000 else (ctypes.c_double * n)()
    if n > 20000:
        a[:] = xs
    out = (ctypes.c_double * n)()
    _lib.p2_moving_min(a, n, w, out)  # 预热
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        _lib.p2_moving_min(a, n, w, out)
        ts.append((time.perf_counter() - t0) * 1e6)
    k = n - w + 1
    return min(ts), statistics.median(ts), [out[i] for i in range(k)]


def main():
    print(f"库: {_lib._name}")

    # ---- 要求 1/4：基准数据全量对拍 + 输出个数 ----
    for n in (5000, 50000):
        w = 32
        xs = [float((i * 37) % 1000) for i in range(n)]
        best, med, got = c_min_kernel(xs, w)
        expect = oracle_min(xs, w)
        check(len(got) == n - w + 1, f"n={n} w={w} 输出个数 {len(got)} == {n - w + 1}")
        check(got == expect, f"n={n} w={w} 全部 {len(expect)} 个窗口与暴力最小值一致")
        print(f"  TIMING n={n:5d} w={w:3d}  best={best:8.2f} us  median={med:8.2f} us  "
              f"limit={LIMIT_US:.0f} us  -> {'OK' if best <= LIMIT_US else '超限'}")
        check(best <= LIMIT_US, f"n={n} 内核 best {best:.2f} us <= {LIMIT_US:.0f} us")

    # ---- 要求 2：w=1 恒等 ----
    xs = [-2.5, 0.0, 7.25, -2.5, 1e-9, 100.0, 100.0, -3.0, 0.5, -0.5, 42.0, -1e6]
    best, med, got = c_min_kernel(xs, 1, reps=50)
    check(got == xs, f"w=1 输出逐点等于输入（{len(xs)} 点）")
    print(f"  TIMING n={len(xs)} w=1 best={best:.3f} us")

    # ---- 要求 3：全相等 ----
    for v in (0.0, 7.0, -3.25):
        xs = [v] * 1000
        _, _, got = c_min_kernel(xs, 32, reps=20)
        check(len(got) == 969 and all(x == v for x in got),
              f"全相等 v={v}：{len(got)} 个输出全部等于 {v}")

    # ---- 随机对拍（多种形态/窗口）----
    import random
    rng = random.Random(20261212)
    for t in range(60):
        n = rng.randint(1, 500)
        kind = t % 5
        if kind == 0:
            xs = [rng.uniform(-1000, 1000) for _ in range(n)]
        elif kind == 1:
            xs = [float((i * 37) % 1000) for i in range(n)]
        elif kind == 2:
            xs = [float(i) for i in range(n)]
        elif kind == 3:
            xs = [float(n - i) for i in range(n)]
        else:
            xs = [rng.choice([1.0, -1.0, 7.0]) for _ in range(n)]
        w = rng.randint(1, n)
        if t % 11 == 0:
            w = n
        _, _, got = c_min_kernel(xs, w, reps=5)
        expect = oracle_min(xs, w)
        if got != expect:
            check(False, f"随机对拍 t={t} n={n} w={w} 不一致")
            break
    else:
        check(True, "60 组随机/边界用例（含 w=n）全部与暴力一致")

    # ---- 窗口扫描：新实现应为 O(n) 平坦，不再随 w 线性暴涨 ----
    print("  窗口扫描 n=5000（best us，旧朴素实现约 n*w 增长）：")
    sweep_xs = [float((i * 37) % 1000) for i in range(5000)]
    for w in (1, 2, 8, 32, 128, 1024):
        best, med, _ = c_min_kernel(sweep_xs, w, reps=100)
        print(f"    w={w:4d}  best={best:8.2f}  median={med:8.2f} us")

    # ---- Python 绑定端到端（含 list<->c 转换）参考 ----
    spec = importlib.util.spec_from_file_location("perf2_repo", os.path.join(ROOT, "python", "perf2.py"))
    perf2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(perf2)
    wrap_xs = [float((i * 37) % 1000) for i in range(5000)]
    t0 = time.perf_counter()
    bound = perf2.moving_min(wrap_xs, 32)
    wrap_dt = (time.perf_counter() - t0) * 1e6
    check(bound == oracle_min(wrap_xs, 32), "python/perf2.moving_min 绑定结果正确")
    print(f"  INFO  Python 绑定端到端 n=5000 w=32 单次 {wrap_dt:8.2f} us（含列表转换，仅供参考）")

    print()
    if failures:
        print(f"RESULT: {len(failures)} 项未通过")
        for m in failures:
            print("  - " + m)
        return 1
    print("RESULT: 五条要求全部满足，性能档 <= 110 us")
    return 0


if __name__ == "__main__":
    sys.exit(main())
