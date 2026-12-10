# -*- coding: utf-8 -*-
"""ctypes 绑定。

数值数组优先走 numpy 零拷贝路径：只把底层缓冲区指针和长度交给 C，
整批数据只跨一次语言边界（返回值再跨一次），不做逐元素封送。
传入普通 list 时由 numpy 一次性批量转换，同样没有 Python 元素级循环。
"""
import ctypes
import os

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_LIB = None
for cand in (os.path.join(_ROOT, "build", "plain", "libperf2.so"),
             os.path.join(_ROOT, "build", "asan", "libperf2.so")):
    if os.path.exists(cand):
        _LIB = ctypes.CDLL(cand)
        break
if _LIB is None:
    raise RuntimeError("找不到 libperf2.so，先跑 make")

_D = ctypes.POINTER(ctypes.c_double)
_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t
_LG = ctypes.c_long

for n in ("p2_mean", "p2_variance", "p2_median", "p2_entropy", "p2_skewness", "p2_zscore_max"):
    getattr(_LIB, n).argtypes = [_D, _SZ]
    getattr(_LIB, n).restype = ctypes.c_double
for n in ("p2_percentile",):
    getattr(_LIB, n).argtypes = [_D, _SZ, ctypes.c_double]
    getattr(_LIB, n).restype = ctypes.c_double
_LIB.p2_mode.argtypes = [_I, _SZ]
_LIB.p2_mode.restype = ctypes.c_double
for n in ("p2_sum_int", "p2_min_int", "p2_max_int"):
    getattr(_LIB, n).argtypes = [_I, _SZ]
    getattr(_LIB, n).restype = _LG
_LIB.p2_count_eq.argtypes = [_I, _SZ, ctypes.c_int]
_LIB.p2_count_eq.restype = _SZ
_LIB.p2_count_range.argtypes = [_I, _SZ, ctypes.c_int, ctypes.c_int]
_LIB.p2_count_range.restype = _SZ
_LIB.p2_histogram.argtypes = [_I, _SZ, _I, _SZ, ctypes.c_int, ctypes.c_int]
_LIB.p2_histogram.restype = None
_LIB.p2_prefix_sum.argtypes = [_D, _SZ, _D]
_LIB.p2_prefix_sum.restype = None
_LIB.p2_moving_avg.argtypes = [_D, _SZ, _SZ, _D]
_LIB.p2_moving_avg.restype = None
_LIB.p2_corr.argtypes = [_D, _D, _SZ]
_LIB.p2_corr.restype = ctypes.c_double
# entropy 收的是 int 数组，此前漏配 argtypes 会让 ctypes 按默认 int 处理而报错
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double

# 封送计数器：每次 _ffi() 进入 C 记 1；返回值回 Python 不额外计数。
FFI_CALLS = 0


def reset_call_counter():
    """把 FFI 进入计数清零，便于核对"整批只过两次封送"。"""
    global FFI_CALLS
    FFI_CALLS = 0


def _ffi(fn, *args):
    global FFI_CALLS
    FFI_CALLS += 1
    return fn(*args)


def _as_f64(seq):
    """返回连续 float64 数组；已是该 dtype 的 numpy 数组时零拷贝。"""
    return np.ascontiguousarray(seq, dtype=np.float64)


def _as_i32(seq):
    return np.ascontiguousarray(seq, dtype=np.int32)


def _dptr(a):
    return a.ctypes.data_as(_D)


def _iptr(a):
    return a.ctypes.data_as(_I)


def mean(xs):
    a = _as_f64(xs)
    return _ffi(_LIB.p2_mean, _dptr(a), a.size)


def variance(xs):
    a = _as_f64(xs)
    return _ffi(_LIB.p2_variance, _dptr(a), a.size)


def median(xs):
    a = _as_f64(xs)
    return _ffi(_LIB.p2_median, _dptr(a), a.size)


def percentile(xs, q):
    a = _as_f64(xs)
    return _ffi(_LIB.p2_percentile, _dptr(a), a.size, q)


def mode(xs):
    a = _as_i32(xs)
    return _ffi(_LIB.p2_mode, _iptr(a), a.size)


def total(xs):
    a = _as_i32(xs)
    return _ffi(_LIB.p2_sum_int, _iptr(a), a.size)


def hist(xs, nbins, lo, hi, out=None):
    """直方图。

    xs 整块一次封送进 C（list/numpy/array 均可），结果整块取回。
    传入 numpy int32 数组 `out` 时复用该缓冲零拷贝写回；否则就地新分配。
    返回 int32 计数数组（numpy），`out` 不为空时返回同一个 `out`。
    """
    a = _as_i32(xs)
    if out is None:
        out = np.zeros(nbins, dtype=np.int32)
    else:
        out = np.ascontiguousarray(out)
        if out.dtype != np.int32 or out.size < nbins:
            raise ValueError("out 需为至少 nbins 个元素的 int32 连续数组")
        out.fill(0)
    _ffi(_LIB.p2_histogram, _iptr(a), a.size, _iptr(out), nbins, int(lo), int(hi))
    return out


def hist_list(xs, nbins, lo, hi):
    """兼容旧返回值：返回 Python list。"""
    return hist(xs, nbins, lo, hi).tolist()


def prefix(xs):
    a = _as_f64(xs)
    out = np.zeros(a.size, dtype=np.float64)
    _ffi(_LIB.p2_prefix_sum, _dptr(a), a.size, _dptr(out))
    return out


def moving(xs, w):
    a = _as_f64(xs)
    out = np.zeros(a.size, dtype=np.float64)
    _ffi(_LIB.p2_moving_avg, _dptr(a), a.size, w, _dptr(out))
    return out


def corr(x, y):
    xa, ya = _as_f64(x), _as_f64(y)
    return _ffi(_LIB.p2_corr, _dptr(xa), _dptr(ya), xa.size)


def entropy(xs):
    a = _as_i32(xs)
    return _ffi(_LIB.p2_entropy, _iptr(a), a.size)
