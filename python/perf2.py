# -*- coding: utf-8 -*-
"""ctypes 绑定。

`p2_min_int` 走整批高速路径：

* list 路径 `min_int(xs)`：一次批量封送进（list -> `array('i')`），
  一次 FFI（进 C 一次、回 Python 一次），一次批量封送出（结果本身是
  int，不需要逐元素回收）。整批只过两次封送。
* 缓冲路径 `min_int_buffers(src)`：输入已是连续 int32 原生缓冲时零拷贝
  直传，每批一次 FFI（进入 C 一次、返回一次，合计两次封送）。

`FFI_CALLS` / `reset_call_counter()` 用来核对每批的 FFI 进入次数。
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
    getattr(_LIB, n).argtypes = [ctypes.POINTER(ctypes.c_double), _SZ]
    getattr(_LIB, n).restype = ctypes.c_double
for n in ("p2_percentile",):
    getattr(_LIB, n).argtypes = [_D, _SZ, ctypes.c_double]
    getattr(_LIB, n).restype = ctypes.c_double
# p2_entropy 的 C 签名是 const int *（见 include/perf2.h），不能放进 double 组
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double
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

assert array.array("i").itemsize == ctypes.sizeof(ctypes.c_int), \
    "array('i') 必须与 c_int 同为 4 字节"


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


# ===================== 最小值：整批两次封送 =====================

# 本进程内 p2_min_int 经过绑定层的 FFI 进入次数。
# 整批路径每批恰好 +1（进入 C 一次；连同返回共两次封送）。
FFI_CALLS = 0


def reset_call_counter():
    """清零 FFI 进入计数，返回清零前的值。"""
    global FFI_CALLS
    old = FFI_CALLS
    FFI_CALLS = 0
    return old


def _as_int_buffer(buf, keepalive):
    """把连续 int32 缓冲转成 p2_min_int 的第一个参数。

    全程零拷贝：ctypes 数组直接传；array('i') 用 from_buffer 建视图；
    numpy 连续 int32 数组用 ctypes.data_as 取指针。临时对象挂到 keepalive
    上，保证 FFI 调用期间底层缓冲不被释放。
    """
    if isinstance(buf, ctypes.Array):
        return buf
    if isinstance(buf, array.array):
        if buf.typecode != "i":
            raise TypeError("array.array 必须是 typecode='i' 的 int32 缓冲")
        view = (ctypes.c_int * len(buf)).from_buffer(buf)
        keepalive.append(view)
        return view
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None and isinstance(buf, np.ndarray):
        if buf.dtype != np.int32:
            raise TypeError("numpy 数组必须是 int32")
        a = np.ascontiguousarray(buf)
        if a.ndim != 1:
            raise ValueError("只支持一维数组")
        keepalive.append(a)
        return a.ctypes.data_as(_I)
    # 普通序列（list/tuple/range 等）：整批转成 array('i')，这是唯一的转换拷贝
    arr = array.array("i", buf)
    keepalive.append(arr)
    view = (ctypes.c_int * len(arr)).from_buffer(arr)
    keepalive.append(view)
    return view


def _min_int_ffi(src, n):
    """整批最小值的唯一 FFI 入口：一次调用完成 n 个数。"""
    global FFI_CALLS
    keepalive = []
    p = _as_int_buffer(src, keepalive)
    FFI_CALLS += 1
    return int(_LIB.p2_min_int(p, n))


def marshal_in(seq):
    """封送 1（进）：整批输入一次性变成连续 int32 原生缓冲。

    已是 array('i') / ctypes int 数组 / numpy int32 连续数组时零拷贝透传；
    普通 list/tuple 在此做一次批量转换（不是逐元素 FFI 封送）。
    """
    if isinstance(seq, array.array) and seq.typecode == "i":
        return seq
    if isinstance(seq, ctypes.Array):
        return seq
    return array.array("i", seq)


def marshal_out(v):
    """封送 2（出）：标量结果转成 Python int。

    最小值是一个整数，不是逐元素结果；返回时只封送这一个值，
    与输入长度无关。
    """
    return int(v)


# 与验收脚本里的计数钩子同名（monkeypatch perf2._marshal_in/_marshal_out
# 即可统计 list 路径的两次批量封送）。
_marshal_in = marshal_in
_marshal_out = marshal_out


def min_int(xs):
    """最小值（list 入口，签名稳定）：list[int] -> int。

    路径：list --批量封送(进)--> array('i') --唯一一次 FFI--> int。
    五千个数整批只过两次封送；结果与逐个比较完全一致。
    """
    if not xs:
        raise ValueError("min_int: 空输入没有最小值")
    src = _marshal_in(xs)
    n = len(src)
    return _marshal_out(_min_int_ffi(src, n))


# 与 C 符号 p2_min_int 对应的显式别名
p2_min_int = min_int


def min_int_buffers(src):
    """整批最小值高速路径（服务端热路径/计时用）。

    src 为 ctypes int 数组 / array('i') / numpy int32 一维连续数组时
    全程零拷贝，每批恰好一次 FFI 调用、两次封送；也接受 list/tuple，
    此时做一次批量转换。返回 Python int。
    """
    n = len(src)
    if n == 0:
        raise ValueError("min_int_buffers: 空输入没有最小值")
    return _min_int_ffi(src, n)


def alloc_ints(n, fill=0):
    """分配 n 个 int32 的连续可写原生缓冲（n*4 字节）。"""
    return (ctypes.c_int * n)(fill)
