# -*- coding: utf-8 -*-
"""ctypes 绑定。

离散系数走两遍 O(n) 的 C 实现（p2_coef_var_ex），输入缓冲按缓冲协议
零拷贝封送：numpy float64 连续数组、array('d')、ctypes double 数组、
C 连续 double memoryview 直接把同一块内存的指针交给 C；list/tuple 等
无缓冲协议的输入整块构造一次拷贝，而不是逐元素转换。
"""
import ctypes
import os
from array import array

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
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double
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
_LIB.p2_coef_var.argtypes = [_D, _SZ]
_LIB.p2_coef_var.restype = ctypes.c_double
_LIB.p2_coef_var_ex.argtypes = [_D, _SZ, _D, _D]
_LIB.p2_coef_var_ex.restype = ctypes.c_double

try:
    import numpy as _np
except ImportError:  # numpy 是可选加速依赖，缺失时退化为整块拷贝，功能不变
    _np = None


def _double_view(seq):
    """把一列 double 数据变成 (C 指针, 元素数, 保活对象)。

    零拷贝路径（每列仅一次指针封送）：C 连续 float64 numpy 数组（含只读，
    C 侧只读取）、array('d')、ctypes double 数组、可写且 C 连续的 double
    memoryview。其余输入整块构造一次拷贝。调用结束前必须持有保活对象。
    """
    n = len(seq)
    if _np is not None and isinstance(seq, _np.ndarray):
        if seq.dtype != _np.float64 or not seq.flags.c_contiguous:
            seq = _np.ascontiguousarray(seq, dtype=_np.float64)  # 整块一次
        return seq.ctypes.data_as(_D), n, seq
    if isinstance(seq, array):
        if seq.typecode != "d":
            seq = array("d", seq)  # 整块一次
        return ctypes.cast(seq.buffer_info()[0], _D), n, seq
    if isinstance(seq, ctypes.Array):
        if seq._type_ != ctypes.c_double:
            seq = (ctypes.c_double * n)(*seq)  # 整块一次
        return ctypes.cast(seq, _D), n, seq
    if isinstance(seq, memoryview):
        if seq.format != "d" or not seq.c_contiguous:
            tmp = array("d", seq)  # 整块一次
            return ctypes.cast(tmp.buffer_info()[0], _D), n, tmp
        if seq.readonly:
            buf = (ctypes.c_double * n).from_buffer_copy(seq)  # 只读：整块拷贝
            return ctypes.cast(buf, _D), n, buf
        addr = ctypes.addressof(ctypes.c_char.from_buffer(seq))
        return ctypes.cast(addr, _D), n, seq
    # list / tuple / 生成器等无缓冲协议：array 在 C 层迭代转换，再整块复制
    buf = (ctypes.c_double * n).from_buffer_copy(array("d", seq))
    return ctypes.cast(buf, _D), n, buf


def _d(seq):
    """兼容旧调用：整块构造一个 ctypes double 数组。"""
    return (ctypes.c_double * len(seq)).from_buffer_copy(array("d", seq))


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
def corr(x, y):
    if len(x) != len(y):
        raise ValueError("x、y 长度必须一致: %d != %d" % (len(x), len(y)))
    px, nx, _hx = _double_view(x)
    py, ny, _hy = _double_view(y)
    return _LIB.p2_corr(px, py, nx)
def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))


def coef_var(xs):
    """离散系数 CV = 样本标准差 / |均值|；全相同严格返回 0，结果恒非负。"""
    px, n, _keep = _double_view(xs)
    return _LIB.p2_coef_var(px, n)


def coef_var_stats(xs):
    """同 coef_var 的一次扫描，额外返回 (cv, mean, sample_std)。"""
    px, n, _keep = _double_view(xs)
    m = ctypes.c_double(0.0)
    sd = ctypes.c_double(0.0)
    cv = _LIB.p2_coef_var_ex(px, n, ctypes.byref(m), ctypes.byref(sd))
    return cv, m.value, sd.value
