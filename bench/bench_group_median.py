# -*- coding: utf-8 -*-
"""p2_group_median 端到端基线（含 ctypes 封送）。

对九百万个数分九组的中位数计时，并与逐组排序的 Python oracle 对照。
"""
import ctypes
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))
import perf2  # noqa: E402

_LIB = perf2._LIB
_LIB.p2_group_median.argtypes = [perf2._I, perf2._D, perf2._SZ, perf2._I, perf2._D]
_LIB.p2_group_median.restype = ctypes.c_double


def build(n_per=1_000_000, groups=9):
    n = n_per * groups
    keys = [i % groups for i in range(n)]
    vals = [float((i * 2654435761) % 1_000_000) + (i % groups) * 1e6 for i in range(n)]
    return keys, vals


def group_median_py(keys, vals):
    """纯 Python oracle：dict 分组 + 每组排序。"""
    buckets = {}
    for k, v in zip(keys, vals):
        buckets.setdefault(k, []).append(v)
    out = {}
    for k, b in buckets.items():
        b.sort()
        c = len(b)
        out[k] = b[c // 2] if c % 2 else (b[c // 2 - 1] + b[c // 2]) / 2.0
    return out


def main():
    n_per = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
    groups = int(sys.argv[2]) if len(sys.argv) > 2 else 9
    keys, vals = build(n_per, groups)
    n = len(keys)
    ck = perf2._i(keys)
    cv = perf2._d(vals)
    cu = (ctypes.c_int * groups)()
    cm = (ctypes.c_double * groups)()

    best = float("inf")
    total = 0.0
    rounds = 9
    for _ in range(rounds):
        t0 = time.perf_counter()
        m = _LIB.p2_group_median(ck, cv, n, cu, cm)
        dt = time.perf_counter() - t0
        best = min(best, dt)
        total += dt
        assert int(m) == groups, m
    ref = group_median_py(keys, vals)
    bad = [k for k in ref if ref[k] != cm[k]]

    print(f"n = {n}，组数 = {groups}")
    print(f"  最快 {best * 1e3:7.2f} ms    均值 {total / rounds * 1e3:7.2f} ms"
          f"    预算 47.00 ms    {'达标' if best * 1e3 <= 47 else '超时'}")
    print("  逐组中位数与 Python oracle 全部相等" if not bad
          else f"  与 oracle 不一致的组：{bad[:5]}")
    return 0 if not bad and best * 1e3 <= 47 else 1


if __name__ == "__main__":
    raise SystemExit(main())
