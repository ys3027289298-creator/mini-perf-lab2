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
# 截尾均值：lo/hi 为低端、高端各自截掉的比例；ref 是独立高精度参考实现
for _n in ("p2_trimmed_mean", "p2_trimmed_mean_ref"):
    getattr(_LIB, _n).argtypes = [_D, _SZ, ctypes.c_double, ctypes.c_double]
    getattr(_LIB, _n).restype = ctypes.c_double


def _as_f64(seq):
    """返回连续 float64 数组；已是该 dtype 的 numpy 数组时零拷贝。"""
    return np.ascontiguousarray(seq, dtype=np.float64)


def _as_i32(seq):
    return np.ascontiguousarray(seq, dtype=np.int32)


def _dptr(a):
    return a.ctypes.data_as(_D)


def _iptr(a):
    return a.ctypes.data_as(_I)


def _d(seq):
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    return (ctypes.c_int * len(seq))(*seq)


def mean(xs):
    a = _as_f64(xs)
    return _LIB.p2_mean(_dptr(a), a.size)


def variance(xs):
    a = _as_f64(xs)
    return _LIB.p2_variance(_dptr(a), a.size)


def median(xs):
    a = _as_f64(xs)
    return _LIB.p2_median(_dptr(a), a.size)


def percentile(xs, q):
    a = _as_f64(xs)
    return _LIB.p2_percentile(_dptr(a), a.size, q)


def trimmed_mean(xs, lo=0.1, hi=0.1):
    """截尾均值：排序后丢掉低端 lo 比例、高端 hi 比例再求均值。

    numpy float64 输入零拷贝直传；普通 list 由 numpy 一次性批量转换。
    """
    a = _as_f64(xs)
    return _LIB.p2_trimmed_mean(_dptr(a), a.size, lo, hi)


def trimmed_mean_ref(xs, lo=0.1, hi=0.1):
    """独立 long double 高精度参考，仅供测试/校验。"""
    a = _as_f64(xs)
    return _LIB.p2_trimmed_mean_ref(_dptr(a), a.size, lo, hi)


def mode(xs):
    a = _as_i32(xs)
    return _LIB.p2_mode(_iptr(a), a.size)


def total(xs):
    a = _as_i32(xs)
    return _LIB.p2_sum_int(_iptr(a), a.size)


def hist(xs, nbins, lo, hi):
    a = _as_i32(xs)
    out = np.zeros(nbins, dtype=np.int32)
    _LIB.p2_histogram(_iptr(a), a.size, _iptr(out), nbins, lo, hi)
    return out.tolist()


def prefix(xs):
    a = _as_f64(xs)
    out = np.zeros(a.size, dtype=np.float64)
    _LIB.p2_prefix_sum(_dptr(a), a.size, _dptr(out))
    return out


def moving(xs, w):
    a = _as_f64(xs)
    out = np.zeros(a.size, dtype=np.float64)
    _LIB.p2_moving_avg(_dptr(a), a.size, w, _dptr(out))
    return out


def corr(x, y):
    xa, ya = _as_f64(x), _as_f64(y)
    return _LIB.p2_corr(_dptr(xa), _dptr(ya), xa.size)


def entropy(xs):
    a = _as_i32(xs)
    return _LIB.p2_entropy(_iptr(a), a.size)
