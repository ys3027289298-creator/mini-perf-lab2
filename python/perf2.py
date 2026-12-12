# -*- coding: utf-8 -*-
"""ctypes 绑定。

数值数组优先走 numpy 零拷贝路径：只把底层缓冲区指针和长度交给 C，
整批数据只跨一次语言边界（结果再跨一次），不做逐元素封送。
传入普通 list / array.array 时由 numpy 一次性批量转换，同样没有
Python 元素级循环。未安装 numpy 时回退到 ctypes 数组的批量构造。
"""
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

for n in ("p2_mean", "p2_variance", "p2_median", "p2_entropy", "p2_skewness", "p2_zscore_max"):
    getattr(_LIB, n).argtypes = [_D, _SZ]
    getattr(_LIB, n).restype = ctypes.c_double
for n in ("p2_percentile",):
    getattr(_LIB, n).argtypes = [_D, _SZ, ctypes.c_double]
    getattr(_LIB, n).restype = ctypes.c_double
_LIB.p2_mode.argtypes = [_I, _SZ]
_LIB.p2_mode.restype = ctypes.c_double
# entropy 收 int 数组：漏配 argtypes 时 ctypes 会按默认 double 指针处理而报错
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
# 此前这一行误写成 [_D, _SZ and _D, _SZ]（_SZ and _D 求值成 _D，签名错位）
_LIB.p2_corr.argtypes = [_D, _D, _SZ]
_LIB.p2_corr.restype = ctypes.c_double
# 线性拟合：两列指针 + 长度进，slope/intercept 经两个出参标量带回
_LIB.p2_linear_fit.argtypes = [_D, _D, _SZ,
                               ctypes.POINTER(ctypes.c_double),
                               ctypes.POINTER(ctypes.c_double)]
_LIB.p2_linear_fit.restype = None
_LIB.p2_linear_fit_ref.argtypes = _LIB.p2_linear_fit.argtypes
_LIB.p2_linear_fit_ref.restype = None

try:
    import numpy as np
    _HAVE_NUMPY = True
except ImportError:  # 无 numpy 时退回 ctypes 批量数组
    _HAVE_NUMPY = False


def _as_f64(seq):
    """连续 float64 缓冲区；numpy 数组同 dtype 时零拷贝。返回 (数组, 指针)。"""
    if _HAVE_NUMPY:
        a = np.ascontiguousarray(seq, dtype=np.float64)
        return a, a.ctypes.data_as(_D)
    a = (ctypes.c_double * len(seq))(*seq)
    return a, ctypes.cast(a, _D)


def _as_i32(seq):
    if _HAVE_NUMPY:
        a = np.ascontiguousarray(seq, dtype=np.int32)
        return a, a.ctypes.data_as(_I)
    a = (ctypes.c_int * len(seq))(*seq)
    return a, ctypes.cast(a, _I)


def mean(xs):
    _, p = _as_f64(xs)
    return _LIB.p2_mean(p, len(xs))


def variance(xs):
    _, p = _as_f64(xs)
    return _LIB.p2_variance(p, len(xs))


def median(xs):
    _, p = _as_f64(xs)
    return _LIB.p2_median(p, len(xs))


def percentile(xs, q):
    _, p = _as_f64(xs)
    return _LIB.p2_percentile(p, len(xs), q)


def mode(xs):
    _, ip = _as_i32(xs)
    return _LIB.p2_mode(ip, len(xs))


def total(xs):
    _, ip = _as_i32(xs)
    return _LIB.p2_sum_int(ip, len(xs))


def hist(xs, nbins, lo, hi):
    _, ip = _as_i32(xs)
    out = (ctypes.c_int * nbins)()
    _LIB.p2_histogram(ip, len(xs), out, nbins, lo, hi)
    return list(out)


def prefix(xs):
    n = len(xs)
    _, p = _as_f64(xs)
    out = (ctypes.c_double * n)()
    _LIB.p2_prefix_sum(p, n, out)
    return list(out)


def moving(xs, w):
    n = len(xs)
    _, p = _as_f64(xs)
    out = (ctypes.c_double * n)()
    _LIB.p2_moving_avg(p, n, w, out)
    return list(out)


def corr(x, y):
    if len(x) != len(y):
        raise ValueError("corr 要求两列等长")
    _, px = _as_f64(x)
    _, py = _as_f64(y)
    return _LIB.p2_corr(px, py, len(x))


def linear_fit(x, y):
    """最小二乘拟合 y = slope*x + intercept，返回 (slope, intercept)。

    两列各一次性封送入 C，结果以两个标量出参带回，逐元素不跨语言边界。
    """
    if len(x) != len(y):
        raise ValueError("linear_fit 要求两列等长")
    n = len(x)
    _, px = _as_f64(x)
    _, py = _as_f64(y)
    slope = ctypes.c_double()
    intercept = ctypes.c_double()
    _LIB.p2_linear_fit(px, py, n, ctypes.byref(slope), ctypes.byref(intercept))
    return slope.value, intercept.value


def linear_fit_ref(x, y):
    """高精度参考实现，仅供测试对照。"""
    if len(x) != len(y):
        raise ValueError("linear_fit_ref 要求两列等长")
    n = len(x)
    _, px = _as_f64(x)
    _, py = _as_f64(y)
    slope = ctypes.c_double()
    intercept = ctypes.c_double()
    _LIB.p2_linear_fit_ref(px, py, n, ctypes.byref(slope), ctypes.byref(intercept))
    return slope.value, intercept.value


def entropy(xs):
    _, ip = _as_i32(xs)
    return _LIB.p2_entropy(ip, len(xs))
