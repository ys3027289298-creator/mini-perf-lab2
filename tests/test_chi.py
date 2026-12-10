# -*- coding: utf-8 -*-
"""卡方绑定的验收：边界口径、缓冲类型、封送次数、缓存。

对应任务卡的五条：
  1. O 与 E 逐桶相等 -> 统计量为 0；
  2. E==0 的桶被跳过，不出现 inf/NaN；
  3. 统计量非负；
  4. 桶数 10..1000 时前两条都成立；
  5. 单次计算不超过 80 微秒（计时在 bench/bench_chi.py，硬闸在那边）。

用法：python3 tests/test_chi.py   退出码 0 = 全部通过。
"""
import array
import ctypes
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "python"))
import perf2  # noqa: E402

FAILS = []


def check(name, cond):
    print("  %-58s %s" % (name, "PASS" if cond else "FAIL"))
    if not cond:
        FAILS.append(name)


def ref_chi(obs, exp):
    return math.fsum((o - e) * (o - e) / e for o, e in zip(obs, exp) if e > 0)


def close(got, want):
    # 求和顺序不同带来的末位舍入；按相对误差判，量级 1e-15。
    return abs(got - want) <= 1e-12 * (1.0 + abs(want))


def main():
    print("== 边界口径（绑定层） ==")
    obs = [30] * 10
    exp = [30] * 10
    check("O==E（10 桶 x 30）== 0", perf2.chi_square(obs, exp) == 0.0)
    check("O==E 不是 -0.0", math.copysign(1.0, perf2.chi_square(obs, exp)) > 0)
    check("O==E 单桶 == 0", perf2.chi_square([7], [7]) == 0.0)

    zo = [5, 0, 0, 7, 9]
    ze = [0, 0, 10, 0, 9]
    z = perf2.chi_square(zo, ze)
    check("E==0 桶跳过（有限）", math.isfinite(z))
    check("E==0 桶不贡献（仅剩 i=2 的 10）", abs(z - 10.0) < 1e-15)
    check("全 E==0 -> 0 不是 inf", perf2.chi_square([1, 2, 3], [0, 0, 0]) == 0.0)

    check("O<E 非负", perf2.chi_square([0, 1, 0, 1], [10] * 4) >= 0)
    check("O>E 非负", perf2.chi_square([10] * 4, [0, 1, 0, 1]) >= 0)
    check("O=INT_MAX,E=1 非负不溢出",
          perf2.chi_square([2 ** 31 - 1], [1]) >= 0)
    check("O=INT_MIN,E=INT_MAX 非负",
          perf2.chi_square([-2 ** 31], [2 ** 31 - 1]) >= 0)

    print("== 桶数 10..1000 ==")
    bad = [0, 0, 0]
    for k in list(range(10, 101)) + [200, 300, 500, 700, 1000]:
        same = list(range(1, k + 1))
        bad[0] |= perf2.chi_square(same, same) != 0.0
        e0 = [0 if i % 7 == 0 else i + 1 for i in range(k)]
        r = perf2.chi_square(same, e0)
        bad[1] |= not (math.isfinite(r) and close(r, ref_chi(same, e0)))
        o2 = [(i * 37) % 11 for i in range(k)]
        e2 = [(i * 53) % 17 - 3 for i in range(k)]
        r2 = perf2.chi_square(o2, e2)
        bad[2] |= not (r2 >= 0 and math.isfinite(r2) and close(r2, ref_chi(o2, e2)))
    check("k=10..1000：O==E 全为 0", not bad[0])
    check("k=10..1000：E=0 跳过且与参考一致", not bad[1])
    check("k=10..1000：非负且与参考一致", not bad[2])

    print("== 缓冲类型 ==")
    try:
        import numpy as np
    except ImportError:
        np = None
        print("  （未安装 numpy，跳过 numpy 零拷贝用例）")
    if np is not None:
        o32 = np.array([30] * 1000, dtype=np.int32)
        e32 = np.array([30] * 1000, dtype=np.int32)
        check("连续 int32 numpy 零拷贝", perf2.chi_square(o32, e32) == 0.0)
    ao = array.array("i", [30] * 1000)
    ae = array.array("i", [30] * 1000)
    check("array('i') 零拷贝", perf2.chi_square(ao, ae) == 0.0)
    co = (ctypes.c_int * 1000)(*([30] * 1000))
    ce = (ctypes.c_int * 1000)(*([30] * 1000))
    check("ctypes c_int 数组零拷贝", perf2.chi_square(co, ce) == 0.0)
    check("tuple 输入可用", perf2.chi_square(tuple(obs), tuple(exp)) == 0.0)
    try:
        perf2.chi_square([1, 2], [1])
    except ValueError:
        check("桶数不一致 -> ValueError", True)
    else:
        check("桶数不一致 -> ValueError", False)
    check("空输入 -> 0", perf2.chi_square([], []) == 0.0)

    print("== 封送次数与缓存 ==")
    perf2.reset_call_counter()
    perf2.chi_square([1, 2, 3], [1, 2, 3])
    check("整批一次调用 = 一次 FFI 进/出", perf2.FFI_CALLS == 1)

    perf2.clear_cache()
    perf2.reset_call_counter()
    v1 = perf2.chi_square_cached([1, 2, 3], [2, 2, 2])
    v2 = perf2.chi_square_cached([1, 2, 3], [2, 2, 2])
    check("缓存命中只算一次", perf2.FFI_CALLS == 1 and v1 == v2)
    v3 = perf2.chi_square_cached([1, 2, 3], [3, 3, 3])
    check("输入变了重新算", perf2.FFI_CALLS == 2 and v3 != v1)
    check("缓存值与直接调用一致",
          perf2.cache_info()["value"] == perf2.chi_square([1, 2, 3], [3, 3, 3]))

    print()
    if FAILS:
        print("FAILED (%d 项)" % len(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
