# -*- coding: utf-8 -*-
"""ctypes 绑定（perf lab 2）。

分位这批接口的封送约定：整批数据只做一次批量交接——
numpy float64 / ``array('d')`` / 连续的 ctypes double 数组直接零拷贝传指针；
普通 list/tuple 用标准库 ``struct.Struct`` 一次性打包成一段连续字节，
再一次性搬进 ctypes 缓冲。每次取分位只发起一次 C 调用，结果由 C 写进
一个 m 长的 double 数组后一次读回；不存在“每个分位一次 FFI”或
“每个元素一次 FFI”的封送。
"""
import array as _array
import ctypes
import os
import struct as _struct

try:  # numpy 只是推荐的批量缓冲；缺失时退到标准库 array，功能不变
    import numpy as _np
except Exception:  # pragma: no cover - 极简环境兜底
    _np = None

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

# ---- 分位族：全部配齐原型（旧绑定没配 p2_p10/p25/... 的 restype，
#      返回值会被按 c_int 截断，多个分位挤成同一个数。） ----
_LIB.p2_percentile.argtypes = [_D, _SZ, ctypes.c_double]
_LIB.p2_percentile.restype = ctypes.c_double
_LIB.p2_percentile_ref.argtypes = [_D, _SZ, ctypes.c_double]
_LIB.p2_percentile_ref.restype = ctypes.c_double
_LIB.p2_percentiles.argtypes = [_D, _SZ, _D, _SZ, _D]
_LIB.p2_percentiles.restype = ctypes.c_int
_LIB.p2_pct_mem_reset.argtypes = []
_LIB.p2_pct_mem_reset.restype = None
_LIB.p2_pct_mem_peak.argtypes = []
_LIB.p2_pct_mem_peak.restype = _SZ
_LIB.p2_pct_mem_live.argtypes = []
_LIB.p2_pct_mem_live.restype = _SZ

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
# 熵/偏度的第二签名：已有旧绑定把 p2_entropy 配成 double*，这里不再重复配置。


# ---- 批量封送 ------------------------------------------------------------
_PACKERS = {}


def _packer(n):
    """按长度缓存 ``struct.Struct``：'=' 标准紧凑布局，与 C double 数组逐字节同构。"""
    pk = _PACKERS.get(n)
    if pk is None:
        pk = _struct.Struct("=" + str(n) + "d")
        _PACKERS[n] = pk
    return pk


def as_f64(seq):
    """把一批数变成可传给 ``double*`` 的参数，返回 ``(arg, n, keepalive)``。

    - 已是 ``c_double`` 数组 / ``array('d')`` / 连续 numpy float64：零拷贝视图；
    - 普通 list/tuple：``struct`` 一次打包 + 一次 ``from_buffer_copy``；
    - 其他可迭代序列：``array('d')`` 一次批量转换。
    ``keepalive`` 必须在 C 调用期间持有，防止缓冲被提前回收。
    """
    if isinstance(seq, ctypes.Array) and getattr(seq, "_type_", None) is ctypes.c_double:
        return seq, len(seq), seq
    if isinstance(seq, _array.array) and seq.typecode == "d":
        buf = (ctypes.c_double * len(seq)).from_buffer(seq)
        return buf, len(seq), (seq, buf)
    if _np is not None and isinstance(seq, _np.ndarray):
        a = _np.ascontiguousarray(seq, dtype=_np.float64)
        return a.ctypes.data_as(_D), int(a.size), a
    if isinstance(seq, (list, tuple)):
        n = len(seq)
        if n == 0:
            empty = (ctypes.c_double * 0)()
            return empty, 0, empty
        raw = _packer(n).pack(*seq)
        buf = (ctypes.c_double * n).from_buffer_copy(raw)
        return buf, n, buf
    arr = _array.array("d", seq)
    buf = (ctypes.c_double * len(arr)).from_buffer(arr)
    return buf, len(arr), (arr, buf)


def _call_percentiles(seq, qs):
    """一次 C 调用算齐全部 qs；返回 Python float 列表。"""
    p, n, ka = as_f64(seq)
    m = len(qs)
    qbuf = (ctypes.c_double * m)(*[float(q) for q in qs]) if m else (ctypes.c_double * 0)()
    out = (ctypes.c_double * m)()
    rc = _LIB.p2_percentiles(p, n, qbuf, m, out)
    if rc != 0:
        raise MemoryError("p2_percentiles 失败（参数非法或分配失败）")
    return [out[j] for j in range(m)]


def _call_single(seq, q):
    p, n, ka = as_f64(seq)
    return _LIB.p2_percentile(p, n, float(q))


# ---- 旧接口 --------------------------------------------------------------
def _d(seq):
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    return (ctypes.c_int * len(seq))(*seq)


def _i32(seq):
    if isinstance(seq, ctypes.Array) and getattr(seq, "_type_", None) is ctypes.c_int:
        return seq, len(seq), seq
    arr = _array.array("i", seq)
    buf = (ctypes.c_int * len(arr)).from_buffer(arr)
    return buf, len(arr), (arr, buf)


def mean(xs):
    p, n, ka = as_f64(xs)
    return _LIB.p2_mean(p, n)


def variance(xs):
    p, n, ka = as_f64(xs)
    return _LIB.p2_variance(p, n)


def median(xs):
    p, n, ka = as_f64(xs)
    return _LIB.p2_median(p, n)


def mode(xs):
    p, n, ka = _i32(xs)
    return _LIB.p2_mode(p, n)


def total(xs):
    p, n, ka = _i32(xs)
    return _LIB.p2_sum_int(p, n)


def hist(xs, nbins, lo, hi):
    p, n, ka = _i32(xs)
    out = (ctypes.c_int * nbins)()
    _LIB.p2_histogram(p, n, out, nbins, lo, hi)
    return list(out)


def prefix(xs):
    p, n, ka = as_f64(xs)
    out = (ctypes.c_double * n)()
    _LIB.p2_prefix_sum(p, n, out)
    return list(out)


def moving(xs, w):
    p, n, ka = as_f64(xs)
    out = (ctypes.c_double * n)()
    _LIB.p2_moving_avg(p, n, w, out)
    return list(out)


def corr(x, y):
    px, nx, kx = as_f64(x)
    py, ny, ky = as_f64(y)
    return _LIB.p2_corr(px, py, min(nx, ny))


def entropy(xs):
    p, n, ka = _i32(xs)
    return _LIB.p2_entropy(p, n)


# ---- 分位接口 ------------------------------------------------------------
def percentile(xs, q):
    """单个分位（线性插值，与全排参考逐位一致）。"""
    return _call_single(xs, q)


def percentiles(xs, qs):
    """一批 q 一次算齐：一次 C 调用、一份数据拷贝、一棵共享选择树。"""
    return _call_percentiles(xs, list(qs))


def percentile_ref(xs, q):
    """旧全排 + 线性插值参考实现，仅供逐位对拍。"""
    p, n, ka = as_f64(xs)
    return _LIB.p2_percentile_ref(p, n, float(q))


def p10(xs): return _call_single(xs, 0.10)
def p25(xs): return _call_single(xs, 0.25)
def p50(xs): return _call_single(xs, 0.50)
def p75(xs): return _call_single(xs, 0.75)
def p90(xs): return _call_single(xs, 0.90)
def p99(xs): return _call_single(xs, 0.99)


def quartiles(xs):
    """P25/P50/P75/P90 一次算齐。IQR 用 Python 侧 P75-P25，保证逐位一致。"""
    v = _call_percentiles(xs, [0.25, 0.50, 0.75, 0.90])
    return {"p25": v[0], "p50": v[1], "p75": v[2], "p90": v[3],
            "iqr": v[2] - v[0], "n": len(xs)}


def iqr(xs):
    v = _call_percentiles(xs, [0.25, 0.75])
    return v[1] - v[0]


def pct_mem_reset():
    _LIB.p2_pct_mem_reset()


def pct_mem_peak():
    return _LIB.p2_pct_mem_peak()


def pct_mem_live():
    return _LIB.p2_pct_mem_live()
