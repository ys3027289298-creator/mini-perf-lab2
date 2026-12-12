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
def corr(x, y): return _LIB.p2_corr(_d(x), _d(y), len(x))
def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))


# ---- 采样：分层抽样 ----
_LIB.p2_stratified_sample.argtypes = [_I, _SZ, _I, _SZ, ctypes.c_uint]
_LIB.p2_stratified_sample.restype = _SZ


def _i32_buffer(seq):
    """把整数序列变成连续 int32 缓冲的 ctypes 指针。

    list/tuple 走一次 array.array('i') 批量转换（约 13 ns/元素，没有逐元素
    ctypes 构造）；array('i') 与连续 int32 numpy 数组零拷贝复用。返回
    (指针, 长度, 需保活的缓冲)。
    """
    if isinstance(seq, array.array) and seq.typecode == "i":
        buf = seq
    elif (type(seq).__module__ == "numpy"
          and type(seq).__name__ == "ndarray"
          and seq.dtype.name == "int32"
          and seq.flags["C_CONTIGUOUS"]):
        return seq.ctypes.data_as(_I), len(seq), seq
    else:
        buf = array.array("i", seq)
    ptr = (ctypes.c_int * len(buf)).from_buffer(buf)
    return ptr, len(buf), buf


def stratified_sample(keys, k, seed=0):
    """按 keys 的不同取值分层，抽 k 个样本，返回 list[int]。

    各层配额按层人数占比用最大余数法分配，sum(配额)==k，且每层样本占比
    与总体占比之差 < 1/k（k=1000 时 < 0.1 个百分点）；k>=层数时每层至少
    一个。同一种子两次调用结果逐项相同（输出顺序由种子确定性洗牌），
    不同种子只改变顺序、不改变各层计数。
    """
    n = len(keys)
    k = int(k)
    seed = int(seed) & 0xFFFFFFFF
    if n == 0 or k == 0:
        return []
    inptr, nn, _keep = _i32_buffer(keys)
    out = array.array("i", [0]) * k
    outptr = (ctypes.c_int * k).from_buffer(out)
    got = _LIB.p2_stratified_sample(inptr, nn, outptr, k, seed)
    return out[:got].tolist()
