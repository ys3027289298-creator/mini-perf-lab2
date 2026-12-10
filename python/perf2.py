# -*- coding: utf-8 -*-
"""ctypes 绑定。

相关系数走缓冲协议零拷贝：numpy / array('d') / ctypes double 数组 /
C 连续 double memoryview 直接把同一块内存的指针交给 C，不复制数据；
没有缓冲协议的输入（list、tuple 等）退化为每列整块一次拷贝。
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
_LIB.p2_corr_batch.argtypes = [_D, _D, _SZ, _SZ, _D]
_LIB.p2_corr_batch.restype = None

try:
    import numpy as _np
except ImportError:  # numpy 是可选加速依赖，缺失时退化为整块拷贝，功能不变
    _np = None


def _double_view(seq):
    """把一列 double 数据变成 (C 指针, 元素数, 保活对象)。

    零拷贝（不产生数据副本，每列仅一次指针封送）：
      - C 连续 float64 numpy 数组（含只读；C 侧只读取，安全）
      - array('d')、ctypes double 数组、可写且 C 连续的 double memoryview
    其余输入整块构造一次拷贝——每列只过一次封送，而非逐元素 ctypes 转换。
    调用结束前必须持有保活对象，否则底层缓冲可能被回收。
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
            seq = memoryview(tmp)
            return ctypes.cast(tmp.buffer_info()[0], _D), n, tmp
        if seq.readonly:
            # 只读通用缓冲拿不到零拷贝指针（ctypes 安全限制），整块拷贝
            buf = (ctypes.c_double * n).from_buffer_copy(seq)
            return ctypes.cast(buf, _D), n, buf
        # 可写：取首元素地址即缓冲首地址，零拷贝；seq 保活到调用结束
        addr = ctypes.addressof(ctypes.c_char.from_buffer(seq))
        return ctypes.cast(addr, _D), n, seq
    # list / tuple / 生成器等无缓冲协议：整块一次拷贝
    buf = (ctypes.c_double * n).from_buffer_copy(array("d", seq))
    return ctypes.cast(buf, _D), n, buf


def _d(seq):
    """兼容旧调用：整块构造一个 ctypes double 数组（不再逐元素转换）。"""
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
    """两列的皮尔逊相关系数。两列各封送一次（缓冲路径为零拷贝）。"""
    if len(x) != len(y):
        raise ValueError("x、y 长度必须一致: %d != %d" % (len(x), len(y)))
    px, nx, hx = _double_view(x)
    py, ny, hy = _double_view(y)
    return _LIB.p2_corr(px, py, nx)


def corr_batch(x, y, n, m):
    """一次调用算 m 对、每对 n 个点的相关系数（列优先连续存放）。

    x、y 各为长度 n*m 的连续缓冲，第 k 对取 [k*n : (k+1)*n]。
    整批只过两次封送，C 侧一遍扫完不分配额外内存。返回长度 m 的 list。
    """
    total = n * m
    if len(x) != total or len(y) != total:
        raise ValueError("每对 %d 点、共 %d 对，需要长度 %d 的缓冲" % (n, m, total))
    px, _, hx = _double_view(x)
    py, _, hy = _double_view(y)
    out = (ctypes.c_double * m)()
    _LIB.p2_corr_batch(px, py, n, m, out)
    return list(out)


def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))
