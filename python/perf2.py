# -*- coding: utf-8 -*-
"""ctypes 绑定。

``top_freq`` 的快路径遵循"整批两次封送"：
  * 输入整块放进一块连续的 C int32 缓冲（list/tuple 用 ``array.array('i')``
    在 C 层一次性转换；已是 ``array('i')`` / 连续 int32 numpy 数组 / ctypes
    int 数组时零拷贝复用）；
  * 只发起一次 FFI 调用 ``p2_top_freq``，输入/输出各以指针过一次边界；
  * 输出只有前 k 项（默认 10），整块取回，不随 n 增长。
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

for n in ("p2_mean", "p2_variance", "p2_median", "p2_entropy", "p2_skewness", "p2_zscore_max"):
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


# ================= top_freq：整批两次封送快路径 =================

_LIB.p2_top_freq.argtypes = [_I, _SZ, _I, ctypes.POINTER(_SZ), _SZ]
_LIB.p2_top_freq.restype = _SZ

# 进入 C 的 FFI 调用次数。整批路径每批恰好 +1（一次调用携带输入指针和
# 两个定长输出指针，按"进一次、出一次"计为两次封送）。
FFI_CALLS = 0


def _numpy_i32_c(a):
    """判断是否为连续 int32 numpy 数组（鸭子判断，避免在热路径导入 numpy）。"""
    if type(a).__module__ != "numpy" or type(a).__name__ != "ndarray":
        return False
    try:
        import numpy as np
    except ImportError:
        return False
    return a.dtype == np.int32 and a.flags.c_contiguous


def _marshal_in_i(xs):
    """封送 1（进）：把整批数据放进一块连续的 C int32 缓冲。

    返回 ``(buf, kind)``，kind 为 ``'list'`` / ``'array'`` / ``'numpy'`` /
    ``'ctypes'``，决定回传形态。
    """
    if isinstance(xs, array.array) and xs.typecode == "i":
        return xs, "array"
    if isinstance(xs, ctypes.Array) and getattr(xs, "_type_", None) is ctypes.c_int:
        return xs, "ctypes"
    if type(xs).__module__ == "numpy" and type(xs).__name__ == "ndarray":
        if _numpy_i32_c(xs):
            return xs, "numpy"
        # 非 int32 或不连续：整块转成 array('i')，仍只做一次批量转换。
        return array.array("i", xs.tolist()), "list"
    # list/tuple 等：array 在 C 层一次性转换，避免 ctypes 逐元素构造。
    return array.array("i", xs), "list"


def _int_view(buf, n):
    """把连续 int32 缓冲包成 ctypes 指针视图（零拷贝）。"""
    return (ctypes.c_int * n).from_buffer(buf)


def _ffi_top_freq(in_ptr, n, vals_ptr, freqs_ptr, k):
    global FFI_CALLS
    FFI_CALLS += 1
    return _LIB.p2_top_freq(in_ptr, n, vals_ptr, freqs_ptr, k)


def top_freq(xs, k=10):
    """取频次最高的前 k 个值（O(n) 哈希计数 + O(m log k) 定长堆，一次 FFI）。

    返回 ``[(value, freq), ...]``，按频次降序；频次相同按值升序；
    不同值不足 k 个时返回全部。``k<=0`` 或空输入返回 ``[]``。

    整批只发起一次 FFI 调用：输入指针进 C 一次，定长结果（k 项）出 C 一次，
    与 n 无关；list/tuple 内部用 ``array.array('i')`` 整块封送，
    ``array('i')`` / 连续 int32 numpy / ctypes int 数组零拷贝复用。
    """
    n = len(xs)
    if n == 0 or k is None or k <= 0:
        return []
    in_buf, kind = _marshal_in_i(xs)
    m = k if k < n else n
    vals = (ctypes.c_int * m)()
    freqs = (_SZ * m)()
    in_ptr = _int_view(in_buf, n) if kind != "ctypes" else ctypes.cast(in_buf, _I)
    r = _ffi_top_freq(in_ptr, n, vals, freqs, k)
    return [(vals[i], freqs[i]) for i in range(r)]


def top_freq_naive(xs, k=10):
    """纯 Python 全统计参照（dict 计数 + 完整排序），用于正确性对照。

    与 C 快路径独立实现；排序键为（频次降序、值升序），与 C 的 tie-break 一致。
    """
    if not xs or k is None or k <= 0:
        return []
    cnt = {}
    for v in xs:
        cnt[v] = cnt.get(v, 0) + 1
    ordered = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))
    return ordered[:k]
