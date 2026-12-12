# -*- coding: utf-8 -*-
"""p2_group_min 验收测试。直接运行：python3 -I tests/test_group_min.py

用纯 Python 的“按首次出现分组取 min”作为独立参考，逐项覆盖题面五样：
  1. 每组最小值等于该组内最小值（含八组、第六组不串第三组、不等长布局）
  2. 组数为一 → 整份最小值
  3. 每组只有一个数 → 等于那个数
  4. 组内全部相同 → 等于那个数
  5. 800 万 / 8 组规模下结果正确（耗时守门在 bench/bench_group_min.py）
list 路径与 array 零拷贝缓冲路径都必须与参考一致。
"""
import array
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import perf2  # noqa: E402

_failures = 0
_checks = 0


def check(cond, msg):
    global _failures, _checks
    _checks += 1
    if cond:
        print("  ok:", msg)
    else:
        _failures += 1
        raise AssertionError(msg)


def ref_group_min(keys, vals):
    """题面定义的参考实现：返回 (uniq 首次出现顺序, mins)。"""
    uniq, mins = [], []
    pos = {}
    for k, v in zip(keys, vals):
        if k in pos:
            g = pos[k]
            if v < mins[g]:
                mins[g] = v
        else:
            pos[k] = len(uniq)
            uniq.append(k)
            mins.append(v)
    return uniq, mins


def both_paths(keys, vals):
    """list 封送路径 + array('i'/'d') 零拷贝缓冲路径。"""
    u1, m1 = perf2.group_min(list(keys), list(vals))
    kb = array.array("i", keys)
    vb = array.array("d", vals)
    u2, m2 = perf2.group_min_buffer(kb, vb)
    return (u1, m1), (u2, m2)


def main():
    rng = random.Random(20261212)
    print("[0] 绑定可用：", perf2._LIB is not None)

    # ---------- [1] 八组串槽回归：等长 + 不等长 ----------
    print("[1] 八组场景：第六组不得报第三组的值")
    for tag, sizes in (
        ("等长", [1000] * 8),
        ("不等长", [3, 7, 15, 31, 63, 127, 255, 511]),
        ("极端不等长", [1, 2, 3, 4, 5, 6, 7, 99991]),
    ):
        keys, vals, sent = [], [], []
        off = 0
        for g, s in enumerate(sizes):
            sent.append(100.0 + g)
            keys.extend([g] * s)
            vals.extend([5000.0] * s)
            vals[off + s // 2] = sent[g]
            off += s
        (u1, m1), (u2, m2) = both_paths(keys, vals)
        ru, rm = ref_group_min(keys, vals)
        check(u1 == list(range(8)) and m1 == sent, "%s list 路径八组最小值正确" % tag)
        check(u2 == list(range(8)) and m2 == sent, "%s buffer 路径八组最小值正确" % tag)
        check((u1, m1) == (ru, rm) and (u2, m2) == (ru, rm),
              "%s 两条路径都等于 Python 参考" % tag)
        check(m1[5] == sent[5] and m1[5] != sent[2],
              "%s 第 6 组 = %r，不串第 3 组（%r）" % (tag, m1[5], sent[2]))

    # 题面采样布局的放大版：8M 里用不等长八块 + 每组独立极小值
    print("[1b] 800 万 / 8 组不等长，已知最小值精确核对")
    n = 8_000_000
    sizes = [50_000, 120_000, 300_000, 700_000, 1_000_000,
             1_500_000, 1_800_000, 2_530_000]
    check(sum(sizes) == n, "八块长度之和 = 8,000,000")
    keys = array.array("i")
    vals = array.array("d", [5000.0]) * n
    sent = []
    off = 0
    for g, s in enumerate(sizes):
        keys.extend(array.array("i", [g]) * s)
        sval = -1000.0 - g * 17.0
        sent.append(sval)
        vals[off + s // 2] = sval
        off += s
    u, m = perf2.group_min_buffer(keys, vals)
    check(u == [0, 1, 2, 3, 4, 5, 6, 7], "8M 布局组序为 0..7")
    check(m == sent, "8M 不等长八组最小值全部各归各组：%s" % m)
    umap = perf2.group_min_map(keys, vals)
    check([umap[g] for g in range(8)] == sent, "group_min_map 字典路径一致")

    # ---------- [2] 组数为一 ----------
    print("[2] 组数为一 = 整份最小值")
    for n in (1, 2, 10, 5000):
        keys = [7] * n
        vals = [rng.uniform(-1000, 1000) for _ in range(n)]
        vals[rng.randrange(n)] = -12345.0 if n > 1 else vals[0]
        # n=1 时整份最小就是唯一值，单独构造确定值
        if n == 1:
            vals = [42.0]
        (u1, m1), (u2, m2) = both_paths(keys, vals)
        check(u1 == [7] and u2 == [7] and m1 == [min(vals)] and m2 == [min(vals)],
              "n=%d 单组返回整份最小 %r" % (n, min(vals)))

    # ---------- [3] 每组只有一个数 ----------
    print("[3] 每组只有一个数 = 那个数")
    for n in (1, 2, 3, 17, 1000):
        keys = list(range(n))
        rng.shuffle(keys)  # 键乱序，输出按首次出现顺序
        vals = [float(i) * 0.5 for i in range(n)]
        pairs = sorted(zip(keys, vals))
        val_of = dict(pairs)
        (u1, m1), (u2, m2) = both_paths(keys, vals)
        check(len(u1) == n and len(u2) == n, "n=%d m=n" % n)
        check(all(m1[g] == val_of[u1[g]] and m2[g] == val_of[u2[g]]
                  for g in range(n)), "n=%d 每个组的最小值就是其唯一元素" % n)
        ru, rm = ref_group_min(keys, vals)
        check((u1, m1) == (ru, rm), "n=%d 与参考的首次出现顺序一致" % n)

    # ---------- [4] 组内全部相同 ----------
    print("[4] 组内全部相同 = 那个数")
    for ng in (1, 2, 8, 33):
        expect = [rng.uniform(-100, 100) for _ in range(ng)]
        keys, vals = [], []
        for _ in range(3000):
            g = rng.randrange(ng)
            keys.append(1000 + g)
            vals.append(expect[g])
        (u1, m1), (u2, m2) = both_paths(keys, vals)
        got = dict(zip(u1, m1))
        check(len(u1) == ng and all(got[1000 + g] == expect[g] for g in range(ng)),
              "%d 个组、组内常数：输出等于该常数" % ng)

    # ---------- [5] 随机对拍 + 退化/错误输入 ----------
    print("[5] 随机多分布对拍与退化输入")
    dists = {
        "8组紧凑": lambda n: [rng.randrange(8) for _ in range(n)],
        "3组": lambda n: [rng.randrange(3) for _ in range(n)],
        "全int域稀疏": lambda n: [rng.randint(-(2 ** 31), 2 ** 31 - 1) for _ in range(n)],
        "互异连续": lambda n: list(range(n)),
        "极值键": lambda n: [(-2 ** 31 if i % 2 else 2 ** 31 - 1) for i in range(n)],
        "单组常数": lambda n: [42] * n,
    }
    cases = 0
    for dname, gen in dists.items():
        for n in (0, 1, 2, 3, 8, 33, 257, 2000):
            keys = gen(n) if n else []
            vals = [rng.uniform(-1e6, 1e6) for _ in range(n)]
            ru, rm = ref_group_min(keys, vals)
            u1, m1 = perf2.group_min(keys, vals)
            kb = array.array("i", keys)
            vb = array.array("d", vals)
            u2, m2 = perf2.group_min_buffer(kb, vb)
            check((u1, m1) == (ru, rm), "%s n=%d list 路径对拍" % (dname, n))
            check((u2, m2) == (ru, rm), "%s n=%d buffer 路径对拍" % (dname, n))
            cases += 1
    check(cases == 6 * 8, "48 组规模×分布 × 两条路径全部一致")

    try:
        perf2.group_min([1, 2], [1.0])
        check(False, "长度不一致应抛 ValueError")
    except ValueError:
        check(True, "keys/vals 长度不一致抛 ValueError")

    # numpy 缓冲路径（环境有 numpy 时额外验证零拷贝分支）
    try:
        import numpy as np
        karr = np.array([0, 1, 0, 2, 1], dtype=np.int32)
        varr = np.array([3.0, 9.0, 1.0, 7.0, 2.0], dtype=np.float64)
        u, m = perf2.group_min_buffer(karr, varr)
        check(u == [0, 1, 2] and m == [1.0, 2.0, 7.0],
              "numpy int32/float64 缓冲路径正确：%s %s" % (u, m))
    except ImportError:
        print("  skip: 未安装 numpy，跳过 ndarray 路径")

    print("\n==== test_group_min.py: %d checks, %d failures ====" % (_checks, _failures))
    if _failures == 0:
        print("ALL PYTHON TESTS PASSED")


if __name__ == "__main__":
    main()
