# -*- coding: utf-8 -*-
"""ctypes 绑定。

滑动窗口最大值走 ``sliding_max`` 快路径（C 单调队列 O(n)），遵循
"整批一次 FFI"：list/tuple 用 ``array.array('d')`` 在 C 层一次性转换，
已是 ``array('d')`` / 连续 float64 numpy 数组 / ctypes double 数组时零拷贝
复用；输入、输出各只过一次 ctypes 边界。``moving_max_naive`` 调 C 里的
O(n*w) 逐窗口基线 ``p2_moving_max``，用作差分参照。
"""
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
# p2_entropy 的形参是 const int*（见 perf2.h），不能套用 double 指针表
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
_LIB.p2_moving_max.argtypes = [_D, _SZ, _SZ, _D]
_LIB.p2_moving_max.restype = None
_LIB.p2_sliding_max.argtypes = [_D, _SZ, _SZ, _D]
_LIB.p2_sliding_max.restype = None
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


# ================= 滑动窗口最大值：整批一次 FFI 的 O(n) 快路径 =================

# 进入 C 的 FFI 调用次数；整批路径每批恰好 +1（一次调用携带输入/输出两个指针）。
FFI_CALLS = 0


def _numpy_f64_c(a):
    """是否为连续 float64 numpy 数组。鸭子判断，避免在 list 热路径上导入 numpy。"""
    t = type(a)
    if t.__module__ != "numpy" or t.__name__ != "ndarray":
        return False
    try:
        import numpy as np
    except ImportError:
        return False
    return a.dtype == np.float64 and a.flags.c_contiguous


def _marshal_in(xs):
    """把整批输入放进一块连续 C double 缓冲，返回 ``(buf, kind)``。"""
    if isinstance(xs, array.array) and xs.typecode == "d":
        return xs, "array"
    if isinstance(xs, ctypes.Array) and getattr(xs, "_type_", None) is ctypes.c_double:
        return xs, "ctypes"
    if type(xs).__module__ == "numpy" and type(xs).__name__ == "ndarray":
        if _numpy_f64_c(xs):
            return xs, "numpy"
        # 非 float64 或不连续：整块转 array('d')，仍只做一次批量转换。
        return array.array("d", xs), "list"
    # list/tuple/其它可迭代：array 在 C 层一次性转换，避免逐元素 ctypes 构造。
    return array.array("d", xs), "list"


def _alloc_out(m, kind):
    if kind == "numpy":
        import numpy as np
        return np.empty(m, dtype=np.float64), "numpy"
    if kind == "ctypes":
        return (ctypes.c_double * m)(), "ctypes"
    return array.array("d", [0.0]) * m, "array"


def _empty_of_kind(kind):
    if kind == "numpy":
        import numpy as np
        return np.empty(0, dtype=np.float64)
    if kind == "ctypes":
        return (ctypes.c_double * 0)()
    return array.array("d")


def _ptr(buf, n, kind):
    if kind == "numpy":
        return buf.ctypes.data_as(_D)
    if kind == "ctypes":
        return ctypes.cast(buf, _D)
    return (ctypes.c_double * n).from_buffer(buf)


def _ffi_sliding_max(in_ptr, n, w, out_ptr):
    global FFI_CALLS
    FFI_CALLS += 1
    _LIB.p2_sliding_max(in_ptr, n, w, out_ptr)


def sliding_max(xs, w, out=None):
    """滑动窗口最大值（C 单调队列，O(n)，整批一次 FFI）。

    每个输出 ``r[i]`` 等于 ``max(xs[i:i+w])``——半开区间、恰好 w 个元素，
    共 ``n - w + 1`` 项；``w == 0`` 或 ``w > n`` 时返回空结果。
    ``w == 1`` 时结果与原序列逐值相同。

    返回类型随输入缓冲而定：list/tuple -> list[float]；
    ``array.array('d')`` -> array.array('d')；连续 float64 numpy -> ndarray；
    ctypes double 数组 -> ctypes 数组。也可用 ``out`` 传入长度 ``n-w+1``
    的同类型输出缓冲。
    """
    if w is None or w == 0:
        return [] if isinstance(xs, (list, tuple)) else _empty_of_kind(
            "numpy" if _numpy_f64_c(xs)
            else "ctypes" if isinstance(xs, ctypes.Array)
            else "array" if isinstance(xs, array.array) else "array")
    in_buf, kind = _marshal_in(xs)
    n = len(in_buf)
    if w > n:
        return [] if kind == "list" else _empty_of_kind(kind)
    m = n - w + 1
    if out is None:
        out_buf, out_kind = _alloc_out(m, kind)
    else:
        out_buf, out_kind = out, kind
    _ffi_sliding_max(_ptr(in_buf, n, kind), n, w, _ptr(out_buf, m, out_kind))
    if kind == "list":
        return out_buf.tolist()
    return out_buf


def moving_max(xs, w):
    """滑动最大值入口（与 C 头文件 ``p2_moving_max`` 同名的 Python 侧入口）。

    走 O(n) 单调队列快路径；list 输入返回 list，长度恒为 ``n-w+1``。
    """
    return sliding_max(xs, w)


def moving_max_naive(xs, w):
    """逐窗口重扫的 C 基线 ``p2_moving_max``（O(n*w)），整块缓冲版本。

    仅用于正确性差分与性能对照；语义与 ``sliding_max`` 完全一致。
    """
    in_buf, kind = _marshal_in(xs)
    n = len(in_buf)
    if w == 0 or w > n:
        return []
    m = n - w + 1
    out_buf = array.array("d", [0.0]) * m
    _LIB.p2_moving_max(_ptr(in_buf, n, kind), n, w,
                       (ctypes.c_double * m).from_buffer(out_buf))
    return out_buf.tolist()
