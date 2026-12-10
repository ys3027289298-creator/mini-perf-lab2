# -*- coding: utf-8 -*-
"""ctypes 绑定（perf lab 2）。

熵这条热路径的封送约定：整批 int32 数据只做一次批量交接——
numpy int32 / array('i') / ctypes int 数组走缓冲区零拷贝直传指针，
普通 list/tuple 由 numpy（或标准库 array）一次性批量转成连续 int32；
每次计算只发起一次 C 调用，标量结果再跨一次边界返回。
不存在“每个符号/每个元素一次 ctypes 调用”的封送。
"""
import array as _array
import ctypes
import os

try:  # numpy 是推荐的批量缓冲；缺失时退到标准库 array，功能不变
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
_CI = ctypes.c_int

for n in ("p2_mean", "p2_variance", "p2_median", "p2_skewness", "p2_zscore_max"):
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

# 熵收的是 int 数组：旧绑定误把 p2_entropy 放进 double 指针组，调用必报错。
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double
_LIB.p2_entropy_ex.argtypes = [_I, _SZ, ctypes.POINTER(_SZ)]
_LIB.p2_entropy_ex.restype = ctypes.c_double
_LIB.p2_entropy_mem_reset.argtypes = []
_LIB.p2_entropy_mem_reset.restype = None
_LIB.p2_entropy_mem_peak.argtypes = []
_LIB.p2_entropy_mem_peak.restype = _SZ
_LIB.p2_entropy_mem_live.argtypes = []
_LIB.p2_entropy_mem_live.restype = _SZ


def _d(seq):
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    return (ctypes.c_int * len(seq))(*seq)


def _as_i32_batch(seq):
    """把一批符号转成连续 int32 缓冲区。

    返回 (ctypes 指针/数组形参, n, keepalive)；keepalive 必须活到 C 调用结束。
    已是连续 int32 的 numpy/array/ctypes/memoryview 缓冲走零拷贝；
    普通 list/tuple 用标准库 array 做一次性批量转换（比 ctypes 逐元素
    构造快数倍），整个批次只产生一次缓冲区交接。
    """
    # numpy 数组（含 dtype 转换）走 numpy；已是 int32 连续时零拷贝
    if _np is not None and isinstance(seq, _np.ndarray):
        a = _np.ascontiguousarray(seq, dtype=_np.int32)
        return a.ctypes.data_as(_I), int(a.size), a
    # ctypes int 数组
    if isinstance(seq, ctypes.Array) and getattr(seq, "_type_", None) is _CI:
        return seq, len(seq), seq
    # array('i')：本平台 C int 为 4 字节时直接建 ctypes 视图，不拷贝
    if isinstance(seq, _array.array) and seq.typecode == "i" and seq.itemsize == ctypes.sizeof(_CI):
        view = (_CI * len(seq)).from_buffer(seq)
        return view, len(seq), (seq, view)
    # 其它支持缓冲区协议的 int32 连续对象（memoryview 等）
    try:
        mv = memoryview(seq)
        if mv.format == "i" and mv.itemsize == ctypes.sizeof(_CI) and mv.contiguous:
            n32 = mv.nbytes // ctypes.sizeof(_CI)
            try:
                view = (_CI * n32).from_buffer(seq)
                return view, n32, (seq, mv, view)
            except (TypeError, ValueError):
                pass  # 只读缓冲等情况落到批量转换
        mv.release()
    except (TypeError, ValueError):
        pass
    # 普通序列：一次性批量转成 array('i')，再零拷贝建视图
    try:
        arr = _array.array("i", seq)
    except (OverflowError, TypeError):
        buf = _i(seq)  # 含超出 int32 的值等极端情况：交给 ctypes 逐元素转换
        return buf, len(seq), buf
    if arr.itemsize == ctypes.sizeof(_CI):
        view = (_CI * len(arr)).from_buffer(arr)
        return view, len(arr), (arr, view)
    buf = _i(seq)
    return buf, len(seq), buf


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


def entropy(xs):
    """每批熵（bits）。任意整数序列；热路径对连续 int32 缓冲零拷贝。"""
    ptr, n, _keep = _as_i32_batch(xs)
    return _LIB.p2_entropy(ptr, n)


def entropy_detail(xs):
    """返回 (熵 bits, 不同符号数)，供统计落库。"""
    ptr, n, _keep = _as_i32_batch(xs)
    m = _SZ(0)
    h = _LIB.p2_entropy_ex(ptr, n, ctypes.byref(m))
    return h, int(m.value)


def entropy_mem_reset():
    _LIB.p2_entropy_mem_reset()


def entropy_mem_peak_bytes():
    return int(_LIB.p2_entropy_mem_peak())


def entropy_mem_live_bytes():
    return int(_LIB.p2_entropy_mem_live())
