# -*- coding: utf-8 -*-
"""ctypes 绑定。"""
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
# p2_entropy 的 C 签名是 const int *（见 include/perf2.h），不能放进 double 循环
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
_LIB.p2_corr.argtypes = [_D, _SZ and _D, _SZ]
_LIB.p2_corr.argtypes = [_D, _D, _SZ]
_LIB.p2_corr.restype = ctypes.c_double
_LIB.p2_group_min.argtypes = [_I, _D, _SZ, _I, _D]
_LIB.p2_group_min.restype = ctypes.c_double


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


# ---- 分组最小值 ----

# 输出缓冲按 n 容量分配但只写前 m 项；用 libc malloc 而不是
# (c_int*n)()：后者会把近百 MB 输出全部清零并触发缺页，800 万规模下
# 单次包装调用会平白多出几十毫秒，污染 33ms 的耗时口径。
_LIBC = ctypes.CDLL("libc.so.6")
_LIBC.malloc.restype = ctypes.c_void_p
_LIBC.malloc.argtypes = [ctypes.c_size_t]
_LIBC.free.argtypes = [ctypes.c_void_p]


def _as_cbuf(seq, ctype):
    """整批一次封送：已经是连续同型 C 缓冲（array.array / numpy ndarray /
    memoryview）就零拷贝借用，否则只构造一次 ctypes 数组。"""
    try:
        mv = memoryview(seq)
    except TypeError:
        return (ctype * len(seq))(*seq)
    if mv.format == ctype._type_ and mv.ndim == 1 and mv.contiguous:
        return (ctype * len(seq)).from_buffer(seq)
    return (ctype * len(seq))(*seq)


def group_min_buffer(keys, vals):
    """按键分组求最小值（缓冲路径，800 万规模测速走这里）。

    keys 为连续 int32 序列，vals 为连续 float64 序列，长度相同。
    返回 (uniq, mins) 两个 Python list：uniq 是各键按首次出现排列的
    组号，mins[i] 是 uniq[i] 这一组的组内最小值。
    """
    if len(keys) != len(vals):
        raise ValueError("keys 与 vals 长度不一致：%d != %d" % (len(keys), len(vals)))
    n = len(keys)
    kbuf = _as_cbuf(keys, ctypes.c_int)
    vbuf = _as_cbuf(vals, ctypes.c_double)
    up = _LIBC.malloc(n * ctypes.sizeof(ctypes.c_int))
    mp = _LIBC.malloc(n * ctypes.sizeof(ctypes.c_double))
    if not up or not mp:
        if up:
            _LIBC.free(up)
        if mp:
            _LIBC.free(mp)
        raise MemoryError("分配 group_min 输出缓冲失败（n=%d）" % n)
    try:
        ubuf = ctypes.cast(up, _I)
        mbuf = ctypes.cast(mp, _D)
        m = int(_LIB.p2_group_min(kbuf, vbuf, n, ubuf, mbuf))
        return [ubuf[i] for i in range(m)], [mbuf[i] for i in range(m)]
    finally:
        _LIBC.free(up)
        _LIBC.free(mp)


def group_min(keys, vals):
    """分组最小值的通用入口，接受 list/tuple/array/ndarray。

    返回 (uniq, mins)，组按键在输入中首次出现的顺序排列；
    第 i 个组的最小值即 mins[i]，与 C 侧 p2_group_min 的输出一致。
    """
    return group_min_buffer(keys, vals)


def group_min_map(keys, vals):
    """同上，但返回 {组号: 组内最小值} 字典（保持首次出现顺序）。"""
    uniq, mins = group_min(keys, vals)
    return dict(zip(uniq, mins))
