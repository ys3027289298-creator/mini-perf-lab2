# -*- coding: utf-8 -*-
"""p2_group_mean 正确性验证：
- 与逐组相加再除完全一致（按 IEEE-754 位级比较）
- 只有一条的组，均值等于那条
- 单组、空输入、首见顺序
- 值种类 1 / 100 / 1000 / 10000 四档
"""
import math
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2


def bits(x):
    return struct.pack(">d", x)


def ref_group_mean(keys, vals):
    """参考实现：逐组累加（同序），再除计数。"""
    sums, cnt, order = {}, {}, []
    for k, v in zip(keys, vals):
        if k not in sums:
            sums[k], cnt[k] = 0.0, 0
            order.append(k)
        sums[k] += v
        cnt[k] += 1
    return [(k, sums[k] / cnt[k]) for k in order]


def check(keys, vals, label):
    got = perf2.group_mean(keys, vals)
    exp = ref_group_mean(keys, vals)
    assert len(got) == len(exp), f"{label}: 组数 {len(got)} != {len(exp)}"
    assert list(got.keys()) == [k for k, _ in exp], f"{label}: 组顺序不符"
    for k, em in exp:
        gm = got[k]
        assert bits(gm) == bits(em), (
            f"{label}: 键 {k} 均值位级不一致 {gm!r} != {em!r}")
    print(f"  {label:28s} n={len(keys):>8d}  组数={len(exp):>5d}  OK")


def main():
    random.seed(20261211)

    # 工单示例
    check([1, 2, 1, 2, 3, 1], [1.0, 2.0, 3.0, 4.0, 5.0, 6.0], "工单示例")
    # 空输入
    assert perf2.group_mean([], []) == {}
    print("  空输入                       OK")
    # 单组
    check([7, 7, 7, 7], [1.5, -2.25, 3.75, 8.0], "单组")
    # 全是单条组：均值必须等于那条
    ks = list(range(1000))
    vs = [random.uniform(-1e6, 1e6) for _ in ks]
    check(ks, vs, "全单条组(1000)")
    got = perf2.group_mean(ks, vs)
    for k, v in zip(ks, vs):
        assert bits(got[k]) == bits(v), f"单条组 {k} 均值不等于原值"
    print("  单条组均值==原值             OK")
    # 负数键、含 0 键（哈希哨兵不能误伤真键 0）
    check([0, -1, 0, -1, -2], [1.0, 2.0, 3.0, 4.0, 5.0], "负键/零键")
    # 特殊浮点：NaN 与 Inf 也应位级一致（同序求和）
    check([1, 1, 2], [math.inf, -math.inf, math.nan], "Inf/NaN")

    # 四档值种类，同一大输入规模
    n = 200000
    for m in (1, 100, 1000, 10000):
        keys = [random.randrange(m) for _ in range(n)]
        vals = [random.uniform(-1000.0, 1000.0) for _ in range(n)]
        check(keys, vals, f"四档 m={m}")

    print("\n全部正确性检查通过。")


if __name__ == "__main__":
    main()
