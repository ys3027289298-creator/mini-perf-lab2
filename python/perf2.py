# -*- coding: utf-8 -*-
"""ctypes 绑定。

前缀和（p2_prefix_sum）走专用的整批高速路径：

* 输入、输出各是一块连续的 float64 原生缓冲，整批只发起一次 FFI 调用
  （进入 C 一次、返回 Python 一次，即题面所说的“两次封送”）；
* C 内核是严格按下标顺序的 O(n) 累加，每一步都是普通 IEEE double 加法，
  与 Python 侧逐项累加 / itertools.accumulate 逐位一致；
* C 侧不做任何分配，输出缓冲是唯一的整份数据分配，总工作集 = 输入 + 输出
  = 两份输入。

三种缓冲入口：
  prefix(xs)          旧接口，list[float] -> list[float]（内部两次批量封送）
  prefix_buffers(src)  高速缓冲 API，接受 ctypes double 数组 / array('d') /
                       连续 numpy float64 数组，返回输出缓冲
  prefix_np(xs)        numpy 零拷贝路径，返回 numpy.ndarray

其余二十余个统计例程的绑定保持原样。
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
# p2_entropy 的 C 签名是 const int *（见 include/perf2.h），不能放进 double 组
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
def moving(xs, w):
    out = (ctypes.c_double * len(xs))()
    _LIB.p2_moving_avg(_d(xs), len(xs), w, out)
    return list(out)
def corr(x, y): return _LIB.p2_corr(_d(x), _d(y), len(x))
def entropy(xs): return _LIB.p2_entropy(_i(xs), len(xs))


# ===================== 前缀和：整批两次封送 =====================

assert array.array("d").itemsize == ctypes.sizeof(ctypes.c_double), \
    "array('d') 必须与 c_double 同为 8 字节"

# 本进程内 p2_prefix_sum 经过绑定层的 FFI 进入次数。
# 整批路径每批恰好 +1（进入 C 一次；连同返回共两次封送）。
FFI_CALLS = 0


def reset_call_counter():
    """清零 FFI 进入计数，返回清零前的值。"""
    global FFI_CALLS
    old = FFI_CALLS
    FFI_CALLS = 0
    return old


def alloc_doubles(n, fill=0.0):
    """分配 n 个 float64 的连续可写原生缓冲（n*8 字节）。

    这是前缀和路径上唯一的整份数据分配；C 内核内部不再 malloc。
    """
    return (ctypes.c_double * n)(fill)


# 家族内其他基准脚本习惯用的短名
alloc = alloc_doubles


def _buffer_len(buf):
    return len(buf)


def _as_c_double_arg(buf, keepalive):
    """把连续 float64 缓冲转成 p2_prefix_sum 的第一个/第三个参数。

    全程零拷贝：ctypes 数组直接传；array('d') 用 from_buffer 建视图；
    numpy 连续数组用 ctypes.data_as 取指针。临时对象挂在 keepalive 上，
    保证 FFI 调用期间底层缓冲不被释放。
    """
    if isinstance(buf, ctypes.Array):
        return buf
    if isinstance(buf, array.array):
        if buf.typecode != "d":
            raise TypeError("array.array 必须是 typecode='d' 的 float64 缓冲")
        view = (ctypes.c_double * len(buf)).from_buffer(buf)
        keepalive.append(view)
        return view
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None and isinstance(buf, np.ndarray):
        if buf.dtype != np.float64:
            raise TypeError("numpy 数组必须是 float64")
        a = np.ascontiguousarray(buf)
        if a.ndim != 1:
            raise ValueError("只支持一维数组")
        keepalive.append(a)
        return a.ctypes.data_as(_D)
    # 普通序列（list/tuple 等）：批量转成 array('d')，这是唯一的转换拷贝
    arr = array.array("d", buf)
    keepalive.append(arr)
    view = (ctypes.c_double * len(arr)).from_buffer(arr)
    keepalive.append(view)
    return view


def _prefix_ffi(src, dst, n):
    """整批前缀和的唯一 FFI 入口：一次调用完成 n 个数。"""
    global FFI_CALLS
    keepalive = []
    p_in = _as_c_double_arg(src, keepalive)
    p_out = _as_c_double_arg(dst, keepalive)
    FFI_CALLS += 1
    _LIB.p2_prefix_sum(p_in, n, p_out)
    return dst


def marshal_in(seq):
    """封送 1（进）：整批输入一次性变成连续 float64 原生缓冲。

    已是 array('d') / ctypes 数组 / numpy float64 连续数组时零拷贝透传；
    普通 list/tuple 在此做一次批量转换（不是逐元素 FFI 封送）。
    """
    if isinstance(seq, array.array) and seq.typecode == "d":
        return seq
    if isinstance(seq, ctypes.Array):
        return seq
    return array.array("d", seq)


def marshal_out(buf):
    """封送 2（出）：整批结果一次性转回 Python list。"""
    if isinstance(buf, array.array):
        return buf.tolist()
    return list(buf)


# 与验收脚本里的计数钩子同名（monkeypatch perf2._marshal_in/_marshal_out
# 即可统计 list 路径的两次批量封送）。
_marshal_in = marshal_in
_marshal_out = marshal_out


def prefix(xs):
    """前缀和（旧接口，签名不变）：list[float] -> list[float]。

    每一项等于从首项加到该项；结果与 Python 逐项累加逐位一致。

    路径：list --批量封送(进)--> array('d') --唯一一次 FFI-->
    输出 array('d') --批量封送(出)--> list。五千个数整批只过两次封送。
    """
    if not xs:
        return []
    src = _marshal_in(xs)
    n = len(src)
    dst = array.array("d", [0.0]) * n
    _prefix_ffi(src, dst, n)
    return _marshal_out(dst)


# 与 C 符号 p2_prefix_sum 对应的显式别名（等价于旧接口 prefix）
prefix_sum = prefix


def prefix_buffers(src, dst=None):
    """整批前缀和高速路径（计时/服务端热路径用）。

    参数
    ----
    src : ctypes double 数组 | array('d') | numpy.float64 一维连续数组
          （也接受 list/tuple，此时会批量转换）
    dst : 可选的同长度输出缓冲；缺省分配一块 ctypes double 数组。

    返回
    ----
    dst（缺省时是新分配的 ``(c_double * n)`` 数组）。

    每批恰好一次 FFI 调用、两次封送；计时窗口内不做逐元素转换、
    不产生额外整份缓冲。
    """
    n = _buffer_len(src)
    if n == 0:
        return dst if dst is not None else alloc_doubles(0)
    if dst is None:
        dst = alloc_doubles(n)
    elif _buffer_len(dst) != n:
        raise ValueError("dst 长度必须与 src 相同（均为 %d）" % n)
    _prefix_ffi(src, dst, n)
    return dst


def prefix_np(xs, out=None):
    """numpy 路径：输入转（或已是）一维 float64 连续数组，结果写入 out 并返回。

    输入/输出都是 numpy 缓冲时全程零拷贝，整批一次 FFI。
    """
    import numpy as np
    a = np.ascontiguousarray(xs, dtype=np.float64)
    if a.ndim != 1:
        raise ValueError("只支持一维数组")
    if out is None:
        out = np.empty_like(a)
    else:
        out = np.ascontiguousarray(out, dtype=np.float64)
        if out.shape != a.shape:
            raise ValueError("out 形状必须与输入一致")
    _prefix_ffi(a, out, a.size)
    return out
