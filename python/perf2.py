# -*- coding: utf-8 -*-
"""ctypes 绑定。

双列统计（corr / r2）走缓冲协议零拷贝：numpy float64 连续数组、
array('d')、ctypes double 数组、C 连续 double memoryview 直接把同一块
内存的指针交给 C，不复制数据；list / tuple 等无缓冲输入退化为每列
整块一次拷贝。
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
_LIB.p2_r2.argtypes = [_D, _D, _SZ]
_LIB.p2_r2.restype = ctypes.c_double

try:
    import numpy as _np
except ImportError:  # numpy 可选；缺失时 list/array 路径功能不变
    _np = None


def _double_view(seq):
    """把一列 double 数据变成 (C 指针, 元素数, 保活对象)。

    零拷贝路径（不产生数据副本）：C 连续 float64 numpy 数组（含只读，
    C 侧只读取）、array('d')、ctypes double 数组、C 连续 double
    memoryview。其余输入整块构造一次拷贝。返回的保活对象必须在 C 调用
    期间持有，避免底层缓冲被回收。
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
        if seq._type_ is not ctypes.c_double:
            seq = (ctypes.c_double * n)(*seq)  # 整块一次
        return ctypes.cast(seq, _D), n, seq
    if isinstance(seq, memoryview):
        if seq.format != "d" or not seq.c_contiguous:
            tmp = array("d", seq)  # 整块一次
            return ctypes.cast(tmp.buffer_info()[0], _D), n, tmp
        if seq.readonly:
            buf = (ctypes.c_double * n).from_buffer_copy(seq)
            return ctypes.cast(buf, _D), n, buf
        addr = ctypes.addressof(ctypes.c_char.from_buffer(seq))
        return ctypes.cast(addr, _D), n, seq
    # list / tuple / 生成器等：整块一次拷贝（array 构造在 C 层转换）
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
def _pair_views(x, y):
    if len(x) != len(y):
        raise ValueError("x、y 长度必须一致: %d != %d" % (len(x), len(y)))
    px, nx, hx = _double_view(x)
    py, ny, hy = _double_view(y)
    return px, py, nx, hx, hy


def corr(x, y):
    """两批数的皮尔逊相关系数（-1..1）。缓冲路径零拷贝，一次 C 调用。"""
    px, py, n, _hx, _hy = _pair_views(x, y)
    return _LIB.p2_corr(px, py, n)


def r2(x, y):
    """两批数线性拟合（y ~ x，含截距）的决定系数 R^2。

    满足：按定义在 [0,1]；两批逐位相同严格返回 1.0；不相干时接近 0；
    任一批整批平移结果不变；n>=2 均可，n<2 或零方差列返回 0.0。
    缓冲路径零拷贝，C 侧单趟 O(n)。
    """
    px, py, n, _hx, _hy = _pair_views(x, y)
    return _LIB.p2_r2(px, py, n)


def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))
