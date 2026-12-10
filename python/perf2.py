# -*- coding: utf-8 -*-
"""ctypes 绑定。

滑动均值的快路径 ``sliding_mean`` 遵循"整批两次封送"：
  * 输入整块放进一块连续的 C double 缓冲（list/tuple 用 ``array.array('d')``
    在 C 层一次性转换；已是 ``array('d')`` / 连续 float64 numpy 数组 / ctypes
    double 数组时零拷贝复用）；
  * 只发起一次 FFI 调用 ``p2_sliding_mean``，输入/输出各以指针过一次边界；
  * 输出整块取回（list 输入时一次性 ``tolist()``）。
旧的逐元素 ctypes 数组构造（``(c_double*n)(*seq)``）不再用于滑动均值。
"""
import array
import ctypes
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_LIB = None
for cand in (os.path.join(_ROOT, "build", "plain", "libperf2.so"),
             os.path.join(_ROOT, "build", "asan", "libperf2.so"),
             os.path.join(_ROOT, "libperf2.so")):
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
_LIB.p2_sliding_mean.argtypes = [_D, _SZ, _SZ, _D]
_LIB.p2_sliding_mean.restype = None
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
def corr(x, y): return _LIB.p2_corr(_d(x), _d(y), len(x))
def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))


# ================= 滑动均值：整批两次封送快路径 =================

# 进入 C 的 FFI 调用次数。整批路径每批恰好 +1（一次调用携带输入/输出两个指针，
# 按"进一次、出一次"计为两次封送）；逐窗口/逐元素路径会按规模增长。
FFI_CALLS = 0


def _ffi_sliding(in_ptr, n, w, out_ptr):
    global FFI_CALLS
    FFI_CALLS += 1
    _LIB.p2_sliding_mean(in_ptr, n, w, out_ptr)


def _numpy_f64_c(a):
    """判断是否为连续 float64 numpy 数组。

    先用类型名/模块名鸭子判断，避免在 list 热路径上触发 ``import numpy``
    （首次导入约两百微秒到毫秒级，会污染单次计时）；确认是 ndarray 后才导入。
    """
    t = type(a)
    if t.__module__ != "numpy" or t.__name__ != "ndarray":
        return False
    try:
        import numpy as np
    except ImportError:
        return False
    return a.dtype == np.float64 and a.flags.c_contiguous


def _marshal_in(xs):
    """封送 1（进）：把整批数据放进一块连续的 C double 缓冲。

    返回 ``(buf, kind)``，kind 为 ``'list'`` / ``'array'`` / ``'numpy'`` /
    ``'ctypes'``，决定输出缓冲的分配与回传类型。
    """
    if isinstance(xs, array.array) and xs.typecode == "d":
        return xs, "array"
    if isinstance(xs, ctypes.Array) and getattr(xs, "_type_", None) is ctypes.c_double:
        return xs, "ctypes"
    if type(xs).__module__ == "numpy" and type(xs).__name__ == "ndarray":
        if _numpy_f64_c(xs):
            return xs, "numpy"
        # 非 float64 或不连续：整块转成 array('d')，仍只做一次批量转换。
        return array.array("d", xs), "list"
    # list/tuple 等：array 在 C 层一次性转换，避免 ctypes 逐元素构造的开销。
    return array.array("d", xs), "list"


def _marshal_out(out_buf):
    """封送 2（出）：整批一次性从 C double 缓冲取回 Python list。"""
    return out_buf.tolist()


def _double_view(buf, n):
    """把连续 double 缓冲包成 ctypes 指针视图（零拷贝）。"""
    return (ctypes.c_double * n).from_buffer(buf)


def _alloc_out(m, kind):
    if kind == "numpy":
        import numpy as np
        return np.empty(m, dtype=np.float64), "numpy"
    if kind == "ctypes":
        return (ctypes.c_double * m)(), "ctypes"
    return array.array("d", [0.0]) * m, "array"


def _as_ptr(buf, n, kind):
    if kind == "numpy":
        return buf.ctypes.data_as(_D)
    if kind == "ctypes":
        return ctypes.cast(buf, _D)
    return _double_view(buf, n)


def sliding_mean(xs, w, out=None):
    """整批滑动均值（O(n) C 增量和，一次 FFI 调用）。

    每个输出 ``r[i]`` 等于 ``xs[i:i+w]`` 这 w 个数的平均，共 ``n-w+1`` 项；
    ``w==0`` 或 ``w>n`` 时返回空结果。

    返回类型随输入缓冲而定：
      * list/tuple           -> list[float]（内部整块 array 封送，出参 tolist）
      * array.array('d')     -> array.array('d')
      * 连续 float64 numpy    -> numpy.ndarray(float64)
      * ctypes double 数组    -> ctypes double 数组
    也可通过 ``out`` 传入同类型、长度 ``n-w+1`` 的输出缓冲。

    整批只发起一次 FFI 调用：输入指针进 C 一次、输出指针出 C 一次。
    """
    if w is None or w == 0:
        return [] if isinstance(xs, (list, tuple)) else _empty_like(xs)
    in_buf, kind = _marshal_in(xs)
    n = len(in_buf)
    if w > n:
        return [] if kind == "list" else _empty_of_kind(kind)
    m = n - w + 1
    if out is None:
        out_buf, out_kind = _alloc_out(m, kind)
    else:
        out_buf = out
        out_kind = kind
    in_ptr = _as_ptr(in_buf, n, kind)
    out_ptr = _as_ptr(out_buf, m, out_kind)
    _ffi_sliding(in_ptr, n, w, out_ptr)
    if kind == "list":
        return _marshal_out(out_buf)
    return out_buf


def _empty_like(xs):
    if isinstance(xs, array.array):
        return array.array("d")
    if _numpy_f64_c(xs):
        import numpy as np
        return np.empty(0, dtype=np.float64)
    if isinstance(xs, ctypes.Array):
        return (ctypes.c_double * 0)()
    return []


def _empty_of_kind(kind):
    if kind == "numpy":
        import numpy as np
        return np.empty(0, dtype=np.float64)
    if kind == "ctypes":
        return (ctypes.c_double * 0)()
    return array.array("d")


def moving(xs, w):
    """滑动均值快路径（``sliding_mean`` 的兼容入口）。

    历史上这里走逐元素 ctypes 封送 + O(n*w) 重算；现在直接走
    ``p2_sliding_mean`` 的整批 O(n) 路径。list 输入仍返回 list，
    长度为 n-w+1（旧实现返回长度 n、末尾 w-1 个零，属封送占位，已修正）。
    """
    return sliding_mean(xs, w)


def moving_naive(xs, w):
    """逐窗口重新求和的 C 基线 ``p2_moving_avg``（O(n*w)），整块缓冲版本。

    用作数值与性能的对照参照（即题目里"逐窗口相加"的实现）。
    """
    in_buf, _ = _marshal_in(xs)
    n = len(in_buf)
    if w == 0 or w > n:
        return []
    m = n - w + 1
    out_buf = array.array("d", [0.0]) * m
    iv = _double_view(in_buf, n)
    ov = _double_view(out_buf, m)
    _LIB.p2_moving_avg(iv, n, w, ov)
    return out_buf.tolist()
