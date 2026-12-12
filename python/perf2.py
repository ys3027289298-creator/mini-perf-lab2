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
_LIB.p2_corr.argtypes = [_D, _SZ and _D, _SZ]
_LIB.p2_corr.argtypes = [_D, _D, _SZ]
_LIB.p2_corr.restype = ctypes.c_double
_LIB.p2_group_max.argtypes = [_I, _D, _SZ, _I, _D]
_LIB.p2_group_max.restype = ctypes.c_double
_LIB.p2_group_max_ref.argtypes = [_I, _D, _SZ, _I, _D]
_LIB.p2_group_max_ref.restype = ctypes.c_double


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


def _as_cbuf(seq, ctype):
    """整批一次封送：已是同类连续缓冲（array / 连续 ndarray / ctypes 数组）
    直接借用；普通 list/tuple 先转 array.array（C 层批量转换），再零拷贝
    转成 ctypes 数组——不用 ``(c_double*n)(*seq)`` 逐元素构造，
    8M 个数时后者要秒级。"""
    if isinstance(seq, ctypes.Array):
        if ctype is ctypes.c_int and seq._type_ is not ctypes.c_int:
            raise TypeError("keys 需要 c_int 缓冲")
        if ctype is ctypes.c_double and seq._type_ is not ctypes.c_double:
            raise TypeError("vals 需要 c_double 缓冲")
        return seq
    fmt = "i" if ctype is ctypes.c_int else "d"
    try:
        mv = memoryview(seq)
    except TypeError:
        buf = array.array(fmt, seq)
        return (ctype * len(buf)).from_buffer(buf)
    if mv.ndim == 1 and mv.contiguous and mv.format == fmt:
        return (ctype * len(seq)).from_buffer(seq)
    if ctype is ctypes.c_int and mv.format in ("f", "d"):
        raise TypeError("keys 需要整数缓冲（浮点键请先取整）")
    buf = array.array(fmt, mv.tolist() if mv.format != fmt else seq)
    return (ctype * len(buf)).from_buffer(buf)


def group_max(keys, vals):
    """按键分组求每组最大值。

    返回 {键: 最大值}，键插入顺序即键值升序（第 1..m 组稳定可读），
    组内最大值与 C 内核 p2_group_max 逐位一致。
    keys/vals 整批只封送一次，array('i'/'d') 与连续 numpy 数组零拷贝。
    """
    n = len(keys)
    if n != len(vals):
        raise ValueError("keys 与 vals 长度不一致")
    if n == 0:
        return {}
    kbuf = _as_cbuf(keys, ctypes.c_int)
    vbuf = _as_cbuf(vals, ctypes.c_double)
    ubuf = (ctypes.c_int * n)()
    mbuf = (ctypes.c_double * n)()
    m = int(_LIB.p2_group_max(kbuf, vbuf, n, ubuf, mbuf))
    return {ubuf[g]: mbuf[g] for g in range(m)}


def group_max_arrays(keys, vals, out_keys=None, out_vals=None):
    """同一内核的数组口径：返回 (组键 list, 最大值 list)，顺序按键升序。
    计时/服务端热路径用，避免 dict 构造；out_keys/out_vals 可传连续缓冲复用。"""
    n = len(keys)
    if n != len(vals):
        raise ValueError("keys 与 vals 长度不一致")
    if n == 0:
        return [], []
    kbuf = _as_cbuf(keys, ctypes.c_int)
    vbuf = _as_cbuf(vals, ctypes.c_double)
    if out_keys is None:
        ubuf = (ctypes.c_int * max(n, 1))()
    elif isinstance(out_keys, ctypes.Array):
        ubuf = out_keys
    else:
        ubuf = (ctypes.c_int * max(n, 1)).from_buffer(out_keys)
    if out_vals is None:
        mbuf = (ctypes.c_double * max(n, 1))()
    elif isinstance(out_vals, ctypes.Array):
        mbuf = out_vals
    else:
        mbuf = (ctypes.c_double * max(n, 1)).from_buffer(out_vals)
    m = int(_LIB.p2_group_max(kbuf, vbuf, n, ubuf, mbuf))
    return [ubuf[g] for g in range(m)], [mbuf[g] for g in range(m)]


def group_max_ref(keys, vals):
    """旧 O(n·m) 实现作参照，仅用于测试对拍。"""
    n = len(keys)
    if n == 0:
        return {}
    kbuf = _as_cbuf(keys, ctypes.c_int)
    vbuf = _as_cbuf(vals, ctypes.c_double)
    ubuf = (ctypes.c_int * n)()
    mbuf = (ctypes.c_double * n)()
    m = int(_LIB.p2_group_max_ref(kbuf, vbuf, n, ubuf, mbuf))
    return {ubuf[g]: mbuf[g] for g in range(m)}
