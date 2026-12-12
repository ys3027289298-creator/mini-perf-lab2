#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_moving_std.py —— p2_moving_std 的 Python/ctypes 验收台。

两路检查：
  A. 正确性：perf2.moving_std 封装与直接 ctypes 调用，对照 statistics.stdev
     （样本标准差 ddof=1，与 C 参考同口径）和逐窗朴素实现；覆盖五项不变量
     （逐窗一致 / w=1 全零 / w=n 一个值 / 常数全零）与大偏移 fuzz。
  B. 性能门禁：array('d') 零拷贝输入 + 预分配输出缓冲，best-of-51 计时，
     n=5000 与 n=50000、w=32 两档 best 均须 <= 120 us（与 C 门禁同口径）。

仅用标准库；可用 `python3 -I bench/bench_moving_std.py` 运行。
"""
import array
import ctypes
import os
import random
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))
import perf2  # noqa: E402

W = 32
LIMIT_US = 120.0
ITERS = int(os.environ.get("GATE_ITERS", "51"))
failures = 0
checks = 0


def check(cond, msg):
    global failures, checks
    checks += 1
    if not cond:
        failures += 1
        print("  FAIL:", msg)


def best_us(fn, iters):
    fn()  # 预热
    best = float("inf")
    total = 0.0
    for _ in range(iters):
        t0 = time.perf_counter()
        fn()
        dt = time.perf_counter() - t0
        best = min(best, dt)
        total += dt
    return best * 1e6, (total / iters) * 1e6


def naive_stdev(xs, w, i):
    window = xs[i:i + w]
    m = sum(window) / w
    s = sum((x - m) ** 2 for x in window)
    return (s / (w - 1 if w > 1 else 1)) ** 0.5


def main():
    lib = perf2._LIB
    ptr_d = ctypes.POINTER(ctypes.c_double)
    lib.p2_moving_std.argtypes = [ptr_d, ctypes.c_size_t, ctypes.c_size_t, ptr_d]
    lib.p2_moving_std.restype = None

    print("== A. 正确性（Python/ctypes） ==")

    # A1. 仓库生成器全量对照 statistics.stdev（n=2000, w=32，逐窗）
    n = 2000
    xs = [float((i * 37) % 1000) for i in range(n)]
    got = perf2.moving_std(xs, W)
    check(len(got) == n - W + 1, f"输出长度 {len(got)} != {n - W + 1}")
    max_err = 0.0
    for i in range(n - W + 1):
        ref = statistics.stdev(xs[i:i + W])
        max_err = max(max_err, abs(got[i] - ref))
        check(abs(got[i] - ref) <= 1e-9 * max(1.0, abs(ref)),
              f"generator window {i}: got {got[i]!r} ref {ref!r}")
    print(f"  [对拍] generator n={n} w={W} 全部 {n-W+1} 窗 vs statistics.stdev，max_err={max_err:.3e}")

    # A2. 判据 2：w=1 全零，长度 n
    r1 = perf2.moving_std([float(i % 7) for i in range(5000)], 1)
    check(len(r1) == 5000 and all(v == 0.0 for v in r1), "w=1 必须长度 n 且全为 0")
    print("  [判据2] w=1 -> 5000 个输出全部严格为 0")

    # A3. 判据 3：w=n 只输出一个值且正确
    rn = perf2.moving_std(xs, n)
    check(len(rn) == 1 and abs(rn[0] - statistics.stdev(xs)) < 1e-9,
          f"w=n 必须只输出一个正确值，got {rn}")
    print(f"  [判据3] w=n -> 单值 {rn[0]:.6f}（statistics.stdev {statistics.stdev(xs):.6f}）")

    # A4. 判据 4：常数全零（含非整数与大偏移常数）
    for c in (0.0, 1.0, 7.0, 0.5, 0.1, 1e9, 1e12):
        rc = perf2.moving_std([c] * 3000, W)
        check(len(rc) == 3000 - W + 1 and all(v == 0.0 for v in rc),
              f"常数 {c} w={W} 必须全零")
        rc_n = perf2.moving_std([c] * 3000, 3000)
        check(rc_n == [0.0], f"常数 {c} w=n 必须为 [0]")
    print("  [判据4] 7 种常数（含 0.1 / 1e12）在 w=32/n 下全部严格为 0")

    # A5. 随机 fuzz + 大偏移相消对抗（走 C 回退路径），对照朴素实现
    random.seed(20261212)
    for t in range(12):
        nn = random.randint(60, 800)
        ww = random.randint(2, min(80, nn))
        shape = t % 4
        if shape == 0:
            data = [float(random.randint(0, 999)) for _ in range(nn)]
        elif shape == 1:
            data = [random.uniform(-1000, 1000) for _ in range(nn)]
        elif shape == 2:
            data = [random.random() for _ in range(nn)]
        else:
            data = [1e9 + random.uniform(-1, 1) for _ in range(nn)]
        rg = perf2.moving_std(data, ww)
        for i in range(0, nn - ww + 1, max(1, (nn - ww) // 50)):
            ref = naive_stdev(data, ww, i)
            check(abs(rg[i] - ref) <= 1e-7 * max(1.0, abs(ref)) + 1e-10,
                  f"fuzz t={t} shape={shape} w={ww} i={i}: {rg[i]!r} vs {ref!r}")
    print("  [fuzz] 12 组随机/大偏移数据抽样对拍完成")

    # A6. 非法窗口契约
    check(perf2.moving_std([1.0, 2.0, 3.0], 5) == [], "w>n 应返回空列表")
    check(perf2.moving_std([1.0, 2.0, 3.0], 0) == [], "w=0 应返回空列表")

    print("== B. 性能门禁（ctypes 零拷贝缓冲，best-of-%d，limit %.0f us） ==" % (ITERS, LIMIT_US))
    gate_ok = True
    for nn in (5000, 50000):
        data = [float((i * 37) % 1000) for i in range(nn)]
        src = array.array("d", data)
        carr = (ctypes.c_double * nn).from_buffer(src)
        out = (ctypes.c_double * (nn - W + 1))()
        # 先校验这条计时路径本身正确
        lib.p2_moving_std(carr, nn, W, out)
        ref0 = statistics.stdev(data[:W])
        check(abs(out[0] - ref0) < 1e-9, f"计时路径 out[0]={out[0]} vs {ref0}")
        best, avg = best_us(lambda: lib.p2_moving_std(carr, nn, W, out), ITERS)
        ok = best <= LIMIT_US
        gate_ok &= ok
        print(f"  PYGATE n={nn:5d} w={W} best_us={best:8.2f} avg_us={avg:8.2f} "
              f"limit_us={LIMIT_US:.0f} pass={1 if ok else 0}")
        # 高层 list 封装仅作信息展示（含 Python float 物化，不计入内核门禁）
        wb, wa = best_us(lambda: perf2.moving_std(data, W), max(11, ITERS // 5))
        print(f"  INFO  perf2.moving_std(list)->list n={nn:5d}: best_us={wb:9.2f} avg_us={wa:9.2f}")

    print(f"\nPython/ctypes 验收：{checks} 项检查，{failures} 项失败；性能门禁 "
          f"{'PASS' if gate_ok else 'FAIL'}")
    if failures or not gate_ok:
        print("bench_moving_std.py FAILED")
        return 1
    print("bench_moving_std.py ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
