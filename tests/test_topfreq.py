# -*- coding: utf-8 -*-
"""python/perf2.top_freq 的单元测试。

直接运行：python3 tests/test_topfreq.py
也可被 pytest 收集（test_* 函数均为 plain assert）。
性能硬指标在 bench/bench_topfreq.py 里验收，这里只查语义、类型、
封送次数（每批恰好 1 次 FFI）以及与独立 Python oracle 的一致性。
"""
import array
import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf2  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None


def test_hand_example_and_tie_break():
    # 1:2 3:2 5:2，2/4/6/9 各 1；前 5 同频取小键 -> 1,3,5,2,4
    iv = [3, 1, 4, 1, 5, 9, 2, 6, 5, 3]
    assert perf2.top_freq(iv, 5) == [(1, 2), (3, 2), (5, 2), (2, 1), (4, 1)]
    # 全并列 -> 值升序
    assert perf2.top_freq([30, 10, 20, 30, 10, 20], 3) == [(10, 2), (20, 2), (30, 2)]
    # 默认 k=10，不同值不足时返回全部
    assert perf2.top_freq([7, 7, 7]) == [(7, 3)]


def test_edge_cases():
    assert perf2.top_freq([], 10) == []
    assert perf2.top_freq([1, 2, 3], 0) == []
    assert perf2.top_freq([1, 2, 3], -1) == []
    assert perf2.top_freq([42], 10) == [(42, 1)]
    # k 大于不同值数
    assert perf2.top_freq([1, 1, 2], 100) == [(1, 2), (2, 1)]


def test_three_distinct_cardinality():
    # 题目第 8 条：不同值只有 3 个也要正确（这里 k=10 返回 3 项）
    xs = [5, -2, 5, 9, -2, 5] * 5
    got = perf2.top_freq(xs, 10)
    assert got == [(5, 15), (-2, 10), (9, 5)]


def test_matches_python_oracle_many_cases():
    import random
    rng = random.Random(20261211)
    for n in (1, 2, 7, 100, 1000, 10000):
        for d in (1, 2, 3, 7, 100, 1000):
            if d > n:
                continue
            xs = [rng.randrange(d) - d // 2 for _ in range(n)]
            for k in (1, 3, 10):
                got = perf2.top_freq(xs, k)
                exp = perf2.top_freq_naive(xs, k)
                assert got == exp, f"n={n} d={d} k={k}\n{got}\n{exp}"


def test_buffer_inputs_and_return_types():
    xs = [((i * 37 + 11) % 97) for i in range(5000)]
    ref = perf2.top_freq_naive(xs, 10)

    # list -> list[tuple]
    assert perf2.top_freq(xs) == ref

    # array('i') 零拷贝路径，结果一致
    ab = array.array("i", xs)
    assert perf2.top_freq(ab) == ref

    # ctypes int 数组零拷贝路径
    ct = (ctypes.c_int * len(xs))(*xs)
    assert perf2.top_freq(ct) == ref

    if np is not None:
        na = np.asarray(xs, dtype=np.int32)
        got_np = perf2.top_freq(na)
        assert got_np == ref
        # 非 int32 也能走批量转换路径
        got_i64 = perf2.top_freq(na.astype(np.int64))
        assert got_i64 == ref


def test_ffi_called_once_per_batch():
    xs = [i % 50 for i in range(2000)]
    before = perf2.FFI_CALLS
    perf2.top_freq(xs, 10)
    assert perf2.FFI_CALLS - before == 1
    # 大数组仍是一次
    before = perf2.FFI_CALLS
    perf2.top_freq(list(range(1000)) * 10, 10)
    assert perf2.FFI_CALLS - before == 1


def test_marshal_hooks_two_crossings():
    """封送计数：整批恰好 1 次进、1 次 FFI（结果定长出 C，与 n 无关）。"""
    calls = {"in": 0, "ffi": 0}
    orig_in, orig_ffi = perf2._marshal_in_i, perf2._ffi_top_freq

    def wrap_in(x):
        calls["in"] += 1
        return orig_in(x)

    def wrap_ffi(*a):
        calls["ffi"] += 1
        return orig_ffi(*a)

    perf2._marshal_in_i = wrap_in
    perf2._ffi_top_freq = wrap_ffi
    try:
        xs = [i % 37 for i in range(3000)]
        perf2.top_freq(xs, 10)
    finally:
        perf2._marshal_in_i, perf2._ffi_top_freq = orig_in, orig_ffi
    assert calls == {"in": 1, "ffi": 1}, calls


def test_deterministic():
    xs = [((i * 13) % 211) for i in range(8000)]
    assert perf2.top_freq(xs, 10) == perf2.top_freq(xs, 10)


def _run_all():
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\ntest_topfreq.py: {len(fns) - failed}/{len(fns)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
