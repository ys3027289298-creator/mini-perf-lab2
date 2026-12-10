# -*- coding: utf-8 -*-
"""ctypes 绑定。

分组计数 ``group_count`` 遵循"整批两次封送"：
  * 输入整块放进一块连续的 C int 缓冲（list/tuple 用 ``array.array('i')``
    在 C 层一次性批量转换；已是 ``array('i')`` / 连续 int32 numpy 数组 /
    ctypes int 数组时零拷贝复用）；
  * 只发起一次 FFI 调用 ``p2_group_count_cap``，输入缓冲与输出缓冲各以
    一个指针过一次边界；
  * 输出（键 + 计数两列）整块取回，list 输入时一次性 ``zip(...)`` 成 dict。

旧的逐元素 ctypes 构造 ``(c_int*n)(*seq)`` 不再用于分组计数。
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
_LIB.p2_corr.argtypes = [_D, _D, _SZ]
_LIB.p2_corr.restype = ctypes.c_double
_LIB.p2_group_count.argtypes = [_I, _SZ, _I, ctypes.POINTER(_SZ)]
_LIB.p2_group_count.restype = _SZ
_LIB.p2_group_count_cap.argtypes = [_I, _SZ, _I, ctypes.POINTER(_SZ), _SZ]
_LIB.p2_group_count_cap.restype = _SZ
_LIB.p2_group_count_slow.argtypes = [_I, _SZ, _I, ctypes.POINTER(_SZ)]
_LIB.p2_group_count_slow.restype = _SZ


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


# ================= 分组计数：整批两次封送快路径 =================

# 进入 C 的 FFI 调用次数。整批路径每批恰好 +1（一次调用携带输入/输出缓冲，
# 按"进一次、出一次"计为两次封送）；逐元素路径会按规模增长。
FFI_CALLS = 0
# 封送钩子：list/tuple 输入的批量转换、输出取回各计一次。
MARSHAL_IN = 0
MARSHAL_OUT = 0


def reset_call_counter():
    global FFI_CALLS, MARSHAL_IN, MARSHAL_OUT
    FFI_CALLS = MARSHAL_IN = MARSHAL_OUT = 0


def _ffi_group(keys_ptr, n, uniq_ptr, cnt_ptr, cap):
    global FFI_CALLS
    FFI_CALLS += 1
    return _LIB.p2_group_count_cap(keys_ptr, n, uniq_ptr, cnt_ptr, cap)


def _numpy_i32_c(a):
    """是否为连续 int32 numpy 数组（鸭子判断，避免在 list 热路径上 import numpy）。"""
    t = type(a)
    if t.__module__ != "numpy" or t.__name__ != "ndarray":
        return False
    try:
        import numpy as np
    except ImportError:
        return False
    return a.dtype == np.int32 and a.flags.c_contiguous


def _marshal_in(keys):
    """封送 1（进）：整批键放进一块连续的 C int 缓冲，返回 (buf, kind)。"""
    global MARSHAL_IN
    MARSHAL_IN += 1
    if isinstance(keys, array.array) and keys.typecode == "i":
        return keys, "array"
    if isinstance(keys, ctypes.Array) and getattr(keys, "_type_", None) is ctypes.c_int:
        return keys, "ctypes"
    if type(keys).__module__ == "numpy" and type(keys).__name__ == "ndarray":
        if _numpy_i32_c(keys):
            return keys, "numpy"
        # 其它 dtype/布局：逐元素取值一次批量转换（float 键按整数截断）。
        return array.array("i", (int(v) for v in keys)), "list"
    # list/tuple 等：array 在 C 层一次性转换，避免 ctypes 逐元素构造。
    return array.array("i", keys), "list"


def _marshal_out(uniq, counts, m):
    """封送 2（出）：整批一次性取回 {键: 计数}。"""
    global MARSHAL_OUT
    MARSHAL_OUT += 1


def group_count(keys, cap=None):
    """按键分组计数，返回 {键: 计数}（组按首次出现顺序）。

    整批只发起一次 FFI 调用：输入缓冲进 C、输出缓冲出 C（两次封送），
    不逐元素跨语言边界。``cap`` 是输出容量上限；缺省为 len(keys)（组数
    不可能超过它，因此不会重试）。显式给更小的 cap 而组数超过它时，按
    len(keys) 再拿一次。
    """
    n = len(keys)
    if n == 0:
        return {}
    buf, _kind = _marshal_in(keys)
    kp = buf if isinstance(buf, ctypes.Array) else (ctypes.c_int * n).from_buffer(buf)
    cap = n if cap is None else min(cap, n)
    if cap == 0:
        return {}
    # 输出用 array 整块缓冲（from_buffer 零拷贝转 ctypes），比逐个元素构造
    # ctypes 数组快得多；构造本身也是一次批量分配。
    ubuf = array.array("i", bytes(4 * cap))
    cbuf = array.array("Q", bytes(8 * cap))
    up = (ctypes.c_int * cap).from_buffer(ubuf)
    cp = (ctypes.c_size_t * cap).from_buffer(cbuf)
    m = _ffi_group(kp, n, up, cp, cap)
    if m == 0 and cap < n:            # 容量不足：按上限再拿一次
        ubuf = array.array("i", bytes(4 * n))
        cbuf = array.array("Q", bytes(8 * n))
        up = (ctypes.c_int * n).from_buffer(ubuf)
        cp = (ctypes.c_size_t * n).from_buffer(cbuf)
        m = _ffi_group(kp, n, up, cp, n)
    if m == 0:
        return {}
    _marshal_out(ubuf, cbuf, m)
    return dict(zip(ubuf[:m], cbuf[:m]))


def group_count_pairs(keys):
    """同 ``group_count``，但返回 [(键, 计数), ...]，避免大 m 时建 dict。"""
    n = len(keys)
    if n == 0:
        return []
    buf, _kind = _marshal_in(keys)
    kp = buf if isinstance(buf, ctypes.Array) else (ctypes.c_int * n).from_buffer(buf)
    ubuf = array.array("i", bytes(4 * n))
    cbuf = array.array("Q", bytes(8 * n))
    up = (ctypes.c_int * n).from_buffer(ubuf)
    cp = (ctypes.c_size_t * n).from_buffer(cbuf)
    m = _ffi_group(kp, n, up, cp, n)
    _marshal_out(ubuf, cbuf, m)
    return list(zip(ubuf[:m], cbuf[:m]))
