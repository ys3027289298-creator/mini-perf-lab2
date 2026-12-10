# -*- coding: utf-8 -*-
"""python/perf2.sliding_mean 的单元测试。

直接运行：python3 tests/test_sliding.py
也可被 pytest 收集（test_* 函数均为 plain assert）。
性能硬指标在 bench/bench_sliding.py 里验收，这里只查语义、类型与封送次数。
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


def _canonical(n=5000):
    return [float((i * 37) % 1000) for i in range(n)]


def test_matches_naive_oracle_all_windows():
    xs = _canonical()
    for w in (1, 2, 8, 16, 32, 33, 64, 128, 256, 512, 1000, 1024):
        got = perf2.sliding_mean(xs, w)
        ref = perf2.moving_naive(xs, w)
        assert len(got) == len(ref) == len(xs) - w + 1, w
        assert got == ref, f"w={w} 与 C 逐窗口基线不一致"
        # 独立 Python 逐窗口参照（代表性档位全量）
        if w in (8, 32, 1024):
            py_ref = [sum(xs[i:i + w]) / w for i in range(len(xs) - w + 1)]
            assert got == py_ref, f"w={w} 与 Python 逐窗口相加不一致"


def test_hand_examples():
    v = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    assert perf2.sliding_mean(v, 3)[:3] == [2.0, 3.0, 4.0]
    assert perf2.sliding_mean(v, 3)[-1] == 9.0
    assert perf2.sliding_mean(v, 10) == [5.5]
    assert perf2.sliding_mean(v, 1) == v


def test_edge_cases():
    assert perf2.sliding_mean([], 32) == []
    assert perf2.sliding_mean([1.0, 2.0], 0) == []
    assert perf2.sliding_mean([1.0, 2.0], 5) == []
    assert perf2.sliding_mean([42.0], 1) == [42.0]
    # w == n：唯一窗口
    assert perf2.sliding_mean(list(range(1, 11)), 10) == [5.5]


def test_buffer_inputs_and_return_types():
    xs = _canonical(2000)
    w = 64
    ref = perf2.moving_naive(xs, w)

    got_list = perf2.sliding_mean(xs, w)
    assert isinstance(got_list, list) and got_list == ref

    ab = array.array("d", xs)
    got_arr = perf2.sliding_mean(ab, w)
    assert isinstance(got_arr, array.array) and got_arr.typecode == "d"
    assert list(got_arr) == ref

    ct = (ctypes.c_double * len(xs))(*xs)
    got_ct = perf2.sliding_mean(ct, w)
    assert isinstance(got_ct, ctypes.Array)
    assert list(got_ct[:len(ref)]) == ref

    if np is not None:
        na = np.asarray(xs, dtype=np.float64)
        got_np = perf2.sliding_mean(na, w)
        assert isinstance(got_np, np.ndarray) and got_np.dtype == np.float64
        assert got_np.shape == (len(xs) - w + 1,)
        assert np.array_equal(got_np, np.asarray(ref))
        # 非连续/非 float64 也能走批量转换路径
        got_f32 = perf2.sliding_mean(na.astype(np.float32), w)
        assert len(got_f32) == len(ref)


def test_ffi_called_once_per_batch():
    xs = _canonical(500)
    before = perf2.FFI_CALLS
    perf2.sliding_mean(xs, 32)
    assert perf2.FFI_CALLS - before == 1
    before = perf2.FFI_CALLS
    perf2.moving(xs, 32)  # 兼容入口走同一快路径
    assert perf2.FFI_CALLS - before == 1


def test_moving_compat_entry():
    xs = _canonical(1000)
    w = 128
    assert perf2.moving(xs, w) == perf2.sliding_mean(xs, w)
    assert perf2.moving(xs, w) == perf2.moving_naive(xs, w)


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
    print(f"\ntest_sliding.py: {len(fns) - failed}/{len(fns)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
