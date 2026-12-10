# -*- coding: utf-8 -*-
"""Python 绑定正确性：与纯 Python 逐个判断参考逐桶比对，覆盖各类边界。"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import bucket as bk  # noqa: E402

# 黄金标准：直接调 C 参考实现 p2_bucketize（逐点线性全扫），即"逐个判断"的权威语义
_lib = bk._LIB
_lib.p2_bucketize.argtypes = [bk._D, bk._SZ, bk._D, bk._SZ, bk._I]
_lib.p2_bucketize.restype = None


def reference(values, edges):
    values = np.ascontiguousarray(values, dtype=np.float64)
    edges = np.ascontiguousarray(edges, dtype=np.float64)
    out = np.zeros(values.size, dtype=np.int32)
    _lib.p2_bucketize(
        values.ctypes.data_as(bk._D), values.size,
        edges.ctypes.data_as(bk._D), edges.size,
        out.ctypes.data_as(bk._I),
    )
    return out.tolist()


def check_case(name, values, edges):
    values = np.asarray(values, dtype=np.float64)
    res = bk.bucketize(values, edges, counts=True)
    want = reference(values, edges)
    got = res.out.tolist()
    assert got == want, f"{name}: 桶号不一致\n got={got[:10]}\nwant={want[:10]}"
    # 计数守恒
    assert int(res.counts.sum()) == len(values), f"{name}: 计数总数不为 n"
    # 逐桶计数与桶号一致
    recount = np.bincount(got, minlength=len(edges) + 1)
    assert list(res.counts) == list(recount), f"{name}: 分层计数不一致"
    return res.strategy


def main():
    rng = np.random.default_rng(20261211)

    # 固定样例（含 NaN、越界、恰好压边）
    edges = [10.0, 20.0, 30.0]
    vals = [-5.0, 10.0, 15.0, 20.0, 30.0, 100.0, math.nan]
    strat = check_case("fixed", vals, edges)
    assert strat == "uniform", strat

    # 等距边界各档
    for ne in (1, 2, 3, 10, 100, 1000):
        e = np.linspace(0.0, 1000.0, ne + 2)[1:-1].copy()
        v = rng.uniform(-100, 1100, size=5000)
        v[::371] = np.nan
        v[::523] = e[rng.integers(0, ne)]
        strat = check_case(f"uniform ne={ne}", v, e)
        # ne==1 无间距定义，走 LUT 退化分支；ne>=2 走算术路径
        assert strat == ("lut" if ne == 1 else "uniform"), (ne, strat)

    # 非均匀（随机间距、含重复）边界各档
    for ne in (1, 2, 5, 10, 100, 500, 1000):
        gaps = rng.integers(0, 100, size=ne) + 1
        e = np.cumsum(gaps).astype(np.float64)
        e[::7] = e[np.minimum(np.arange(ne)[::7] + 1, ne - 1)]  # 制造重复边
        e = np.sort(e)
        v = rng.uniform(float(e[0]) - 50, float(e[-1]) + 50, size=5000)
        v[::211] = np.nan
        strat = check_case(f"nonuniform ne={ne}", v, e)
        assert strat in ("lut", "linear"), (ne, strat)

    # 全等边（退化）
    e = np.full(50, 7.0)
    v = rng.uniform(-5, 20, size=2000)
    check_case("all-equal edges", v, e)

    # 乱序边：必须退回 linear 且结果仍正确
    e = rng.uniform(0, 100, size=200)
    strat = check_case("unsorted", rng.uniform(-10, 110, size=3000), e)
    assert strat == "linear", strat

    # 纯 Python 序列输入（非 numpy）
    res = bk.bucketize([1.0, 15.0, 25.0, 99.0], [10.0, 20.0, 30.0])
    assert res.out.tolist() == [0, 1, 2, 3]

    # 分层汇总
    counts = np.array([2, 3, 4, 5, 6], dtype=np.uintp)
    coarse = bk.layer_counts(counts, coarse_width=2)
    assert coarse.tolist() == [5, 9, 6]

    print("python bucket tests: all ok")


if __name__ == "__main__":
    main()
