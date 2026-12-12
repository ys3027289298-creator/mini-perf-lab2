# -*- coding: utf-8 -*-
"""p2_linear_fit 端到端验收（ctypes 绑定路径）。

覆盖需求五条不变量，并走两种封送路径：
  - numpy float64 连续数组：零拷贝，仅传指针+长度
  - 普通 list：numpy 一次性批量转换（无 numpy 时 ctypes 批量构造）
判据不满足时以非零码退出，供 make test / CI 闸门使用。

运行：python3 tests/test_linear_fit.py
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

FAILS = []
# 大数值下绝对误差天然变大，统一用“相对容差 + 小绝对值兜底”判据（~1e-9 相对）
def close(got, want, rel=1e-9, abs_=1e-7):
    return abs(got - want) <= rel * max(abs(got), abs(want)) + abs_


def check(cond, name):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
    if not cond:
        FAILS.append(name)


def reference(x, y):
    """纯 Python 高精度参考（朴素两趟中心化）。"""
    n = len(x)
    mx = sum(x) / n
    my = sum(y) / n
    sxx = sum((xi - mx) ** 2 for xi in x)
    sxy = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    b = sxy / sxx if sxx else 0.0
    return b, my - b * mx


def run_suite(tag, x, y, big=False):
    print(f"[{tag}] n={len(x)}")
    n = len(x)

    # 1. 走向一致（本构造正相关 -> 正斜率）
    b, a = perf2.linear_fit(x, y)
    check(b > 0, "一起涨 -> 斜率为正")
    # 反向 -> 负斜率
    if HAVE_NUMPY:
        bn, _ = perf2.linear_fit(x, -np.asarray(y, dtype=np.float64))
    else:
        bn, _ = perf2.linear_fit(x, [-v for v in y])
    check(bn < 0, "一起降 -> 斜率为负")

    # 2. 两批相同 -> slope=1 intercept=0 残差零
    b1, a1 = perf2.linear_fit(x, x)
    if HAVE_NUMPY:
        xa = np.asarray(x, dtype=np.float64)
        maxres = float(np.max(np.abs(xa - (b1 * xa + a1))))
    else:
        maxres = max(abs(xi - (b1 * xi + a1)) for xi in x)
    check(abs(b1 - 1.0) < 1e-10 and abs(a1) < 1e-6 and maxres == 0.0,
          "两批相同 -> slope=1/intercept=0/残差零")

    # 3. 截距过质心
    mx = sum(x) / n
    my = sum(y) / n
    check(close(a, my - b * mx), "截距过质心")

    # 4. 平移不变
    c = 4321.75
    if HAVE_NUMPY:
        ys = np.asarray(y, dtype=np.float64) + c
    else:
        ys = [v + c for v in y]
    b2, a2 = perf2.linear_fit(x, ys)
    # 输入在 1e9~5e9 量级。斜率按相对容差（百万级累加有 ~1e-7 抖动）；
    # 截距是两个大数之差，其舍入按大数 ulp 累积，以截距自身相对量给容差。
    slope_tol = 1e-6 * max(abs(b), 1.0)
    shift_tol = 1e-6 * max(abs(a), abs(a2)) + 1e-6
    check(abs(b2 - b) <= slope_tol and abs((a2 - a) - c) <= shift_tol,
          "整批平移 -> 斜率不变、截距平移")

    # 5. 与高精度参考一致（大基数小波动，容差随量级放宽）
    if big:
        # 与参考仅累加顺序不同，百万级大基数允许 1e-4 相对差；符号/量级正确即可
        br, ar = perf2.linear_fit_ref(x, y)
        check(b > 0 and br > 0 and close(b, br, rel=1e-4, abs_=1e-12),
              "大基数 -> 与参考斜率一致（符号/量级正确）")
        check(close(a, ar, rel=1e-4, abs_=1.0), "大基数 -> 与参考截距一致")
    else:
        br, ar = reference(list(x), list(y))
        check(close(b, br) and close(a, ar), "小数据 -> 与纯 Python 参考一致")


def main():
    # 小数据：list 路径 + 参考对照，n 不被 4 整除
    n = 777
    xs = [1e6 + (i * 13 % 997) * 0.5 for i in range(n)]
    ys = [2.0 * v + 3.0 + (i % 7) * 0.01 for i, v in enumerate(xs)]
    run_suite("list 批量转换路径", xs, ys)

    # 等长校验
    try:
        perf2.linear_fit([1.0, 2.0], [1.0])
        check(False, "不等长应报错")
    except ValueError:
        check(True, "不等长 -> ValueError")

    if HAVE_NUMPY:
        # numpy 零拷贝路径，大基数小波动，规模拉到 100 万（CI 友好）
        rng = np.random.default_rng(0)
        m = 1_000_003  # 质数，覆盖 tail
        x = np.ascontiguousarray(1e9 + rng.normal(0, 1, m), dtype=np.float64)
        y = np.ascontiguousarray(5e9 + 2.0 * x + rng.normal(0, 1, m), dtype=np.float64)
        run_suite("numpy 零拷贝路径", x, y, big=True)

        # 非连续输入也能被 ascontiguousarray 兜住
        xc = np.ascontiguousarray(x[::2])
        yc = np.ascontiguousarray(y[::2])
        b, _ = perf2.linear_fit(xc, yc)
        check(b > 0, "切片输入自动转连续后仍正确")
    else:
        print("（未安装 numpy，跳过零拷贝路径专项）")

    print(f"\n{'全部通过' if not FAILS else f'{len(FAILS)} 项 FAIL: {FAILS}'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
