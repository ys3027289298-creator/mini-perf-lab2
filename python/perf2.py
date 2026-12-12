# -*- coding: utf-8 -*-
"""ctypes 绑定。"""
import array
import ctypes
import os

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

for n in ("p2_mean", "p2_variance", "p2_median", "p2_skewness", "p2_zscore_max"):
    getattr(_LIB, n).argtypes = [_D, _SZ]
    getattr(_LIB, n).restype = ctypes.c_double
for n in ("p2_percentile",):
    getattr(_LIB, n).argtypes = [_D, _SZ, ctypes.c_double]
    getattr(_LIB, n).restype = ctypes.c_double
_LIB.p2_mode.argtypes = [_I, _SZ]
_LIB.p2_mode.restype = ctypes.c_double
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double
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
_LIB.p2_moving_std.argtypes = [_D, _SZ, _SZ, _D]
_LIB.p2_moving_std.restype = None
_LIB.p2_corr.argtypes = [_D, _SZ and _D, _SZ]
_LIB.p2_corr.argtypes = [_D, _D, _SZ]
_LIB.p2_corr.restype = ctypes.c_double


def _d(seq):
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    return (ctypes.c_int * len(seq))(*seq)


def mean(xs): return _LIB.p2_mean(_d(xs), len(xs))
def variance(xs): return _LIB.p2_variance(_d(xs), len(xs))
def median(xs): return _LIB.p2_median(_d(xs), len(xs))
def percentile(xs, q): return _LIB.p2_percentile(_d(xs), len(xs), q)
def mode(xs): return _LIB.p2_mode(_i(xs), len(xs))
def total(xs): return _LIB.p2_sum_int(_i(xs), len(xs))
def hist(xs, nbins, lo, hi):
    out = (ctypes.c_int * nbins)()
    _LIB.p2_histogram(_i(xs), len(xs), out, nbins, lo, hi)
    return list(out)
def prefix(xs):
    out = (ctypes.c_double * len(xs))()
    _LIB.p2_prefix_sum(_d(xs), len(xs), out)
    return list(out)
def moving(xs, w):
    out = (ctypes.c_double * len(xs))()
    _LIB.p2_moving_avg(_d(xs), len(xs), w, out)
    return list(out)
def moving_std(xs, w):
    """滑动样本标准差（O(n) 滚动和/平方和），返回长度 n-w+1 的 list。

    w == 1 时结果全为 0；w == n 时只有一个值；常数序列结果全为 0。
    输入经 array('d') 建缓冲再以 ctypes 数组视图零拷贝传入，
    避免 (c_double*n)(*xs) 展开上万个位置参数的封送开销。
    """
    w = int(w)
    n = len(xs)
    if w <= 0 or w > n:
        return []
    src = array.array("d", xs)
    view = (ctypes.c_double * n).from_buffer(src)
    out = (ctypes.c_double * (n - w + 1))()
    _LIB.p2_moving_std(view, n, w, out)
    return list(out)
def corr(x, y): return _LIB.p2_corr(_d(x), _d(y), len(x))
def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))
