# -*- coding: utf-8 -*-
"""python/perf2.py 计数快路径的单元测试。

直接运行：python3 tests/test_count.py
也可被 pytest 收集（test_* 函数均为 plain assert）。
性能硬指标与落库验收在 bench/bench_count.py。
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


def canon(n=5000):
    return [(i * 37) % 1000 for i in range(n)]


def py_count(xs, v):
    """独立的 Python 逐个判断参照。"""
    return sum(1 for x in xs if x == v)


def test_count_eq_matches_python_oracle():
    xs = canon(5000)
    for v in (0, 1, 2, 3, 37, 999, 1000, -1, 12345):
        assert perf2.count_eq(xs, v) == py_count(xs, v), v


def test_hand_examples_and_edges():
    iv = [3, 1, 4, 1, 5, 9, 2, 6, 5, 3]
    assert perf2.count_eq(iv, 3) == 2
    assert perf2.count_eq(iv, 1) == 2
    assert perf2.count_eq(iv, 77) == 0          # 一个都没有 -> 0
    assert perf2.count_eq([], 3) == 0           # 空批 -> 0
    assert perf2.count_eq([42], 42) == 1
    assert perf2.count_eq([42], 43) == 0
    assert perf2.count_eq([-1, -1, 0], -1) == 2
    assert perf2.count_eq([2 ** 31 - 1, -2 ** 31, 2 ** 31 - 1], 2 ** 31 - 1) == 2


def test_all_same_and_wide_domains():
    for n in (1, 2, 8, 33, 1000, 5000):
        xs = [42] * n
        assert perf2.count_eq(xs, 42) == n
        assert perf2.count_eq(xs, 43) == 0
    rng = __import__("random").Random(20261211)
    for domain in (3, 1000, 100000, 1 << 31):
        xs = [rng.randrange(-domain // 2, domain // 2 + 1) for _ in range(3000)]
        v = xs[0]
        assert perf2.count_eq(xs, v) == py_count(xs, v)


def test_buffer_inputs():
    xs = canon(2000)
    v = 3
    want = py_count(xs, v)

    assert perf2.count_eq(xs, v) == want                # list
    assert perf2.count_eq(tuple(xs), v) == want         # tuple
    ab = array.array("i", xs)
    assert perf2.count_eq(ab, v) == want                # array('i') 零拷贝
    ct = (ctypes.c_int * len(xs))(*xs)
    assert perf2.count_eq(ct, v) == want                # ctypes 数组

    if np is not None:
        na = np.asarray(xs, dtype=np.int32)
        assert perf2.count_eq(na, v) == want            # 连续 int32 零拷贝
        # 非 int32 / 非连续：整块批量转换路径，结果仍一致
        assert perf2.count_eq(np.asarray(xs, dtype=np.int64), v) == want
        assert perf2.count_eq(np.asarray(xs, dtype=np.int32)[::2], v) == \
            py_count(xs[::2], v)


def test_numpy_pointer_zero_copy():
    if np is None:
        return
    xs = np.ascontiguousarray(canon(5000), dtype=np.int32)
    real = perf2._LIB.p2_count_eq
    seen = {}

    def spy(ptr, n, v):
        seen["ptr"] = ctypes.cast(ptr, ctypes.c_void_p).value
        seen["n"] = n
        seen["v"] = v
        return real(ptr, n, v)

    perf2._LIB.p2_count_eq = spy
    try:
        got = perf2.count_eq(xs, 3)
    finally:
        perf2._LIB.p2_count_eq = real
    assert got == 5
    assert seen["ptr"] == xs.ctypes.data
    assert seen["n"] == len(xs) and seen["v"] == 3


def test_ffi_called_once_per_count():
    xs = canon(500)
    perf2.reset_call_counter()
    perf2.count_eq(xs, 3)
    assert perf2.FFI_CALLS == 1
    perf2.count_eq(array.array("i", xs), 3)
    assert perf2.FFI_CALLS == 2
    # 空序列不发起 FFI（直接返回 0）
    perf2.count_eq([], 3)
    assert perf2.FFI_CALLS == 2


def test_legacy_matches_fast_path():
    xs = canon(1000)
    for v in (3, 999, -1):
        assert perf2.count_eq_legacy(xs, v) == perf2.count_eq(xs, v)


def test_count_batches_matches_per_pair_oracle():
    xs = canon(5000)
    seg = array.array("i", xs)
    pairs = [
        (xs, 3), (xs, 999), (xs, -1), ([1, 1, 1, 2], 1), ([], 7),
        (seg, 3), ((ctypes.c_int * 10)(*[3, 1, 4, 1, 5, 9, 2, 6, 5, 3]), 3),
    ]
    got = perf2.count_batches(pairs)
    ref = [py_count(list(r) if not isinstance(r, list) else r, v)
           for r, v in pairs]
    assert got == ref
    assert isinstance(got, list) and all(isinstance(c, int) for c in got)

    assert perf2.count_batches([]) == []

    perf2.reset_call_counter()
    perf2.count_batches(pairs)
    assert perf2.FFI_CALLS == 1  # 整批 B 次计数只过一次 FFI


def test_count_batches_large_pack_exact():
    """10000 个段（每段 5000，同一份 canonical 缓冲复用）一次性计数。"""
    seg = array.array("i", canon(5000))
    freq = [0] * 1000
    for x in seg:
        freq[x] += 1
    B = 10000
    got = perf2.count_batches(((seg, b % 1000) for b in range(B)))
    assert len(got) == B
    assert all(got[b] == freq[b % 1000] for b in range(B))


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
        except Exception:
            failed += 1
            print(f"[FAIL] {fn.__name__}")
            traceback.print_exc()
    print(f"\n==== test_count.py: {len(fns) - failed}/{len(fns)} passed ====")
    sys.exit(1 if failed else 0)
