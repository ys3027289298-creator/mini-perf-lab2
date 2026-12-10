# -*- coding: utf-8 -*-
"""ctypes 绑定。

经验分布（ECDF）走整批缓冲协议：输入、输出各是一块连续的 double 缓冲，
整批只发起一次 FFI 调用（指针进、指针出）。array('d')、连续 float64
numpy 数组、ctypes double 数组都零拷贝直传；list / tuple 只用 array('d')
整块转换一次，没有逐元素 ctypes 封送。
"""
import array as _array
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
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double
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
_LIB.p2_cdf.argtypes = [_D, _SZ, _D]
_LIB.p2_cdf.restype = None

# 每批 FFI 进入次数的计数钩子：服务端热路径可核对“整批只过两次封送”。
FFI_CALLS = 0


def reset_call_counter():
    global FFI_CALLS
    FFI_CALLS = 0


def _d(seq):
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    return (ctypes.c_int * len(seq))(*seq)


def _double_ptr(seq):
    """(C 指针, 元素数, 保活对象)：缓冲协议零拷贝，无协议整块一次转换。
    调用结束后调用方需持有保活对象，否则底层缓冲可能被回收。"""
    n = len(seq)
    if isinstance(seq, _array.array):
        if seq.typecode != "d":
            seq = _array.array("d", seq)          # 整块一次
        return ctypes.cast(seq.buffer_info()[0], _D), n, seq
    if isinstance(seq, ctypes.Array) and seq._type_ is ctypes.c_double:
        return ctypes.cast(seq, _D), n, seq
    if isinstance(seq, memoryview) and seq.format == "d" and not seq.readonly:
        addr = ctypes.addressof(ctypes.c_char.from_buffer(seq))
        return ctypes.cast(addr, _D), n, seq
    try:
        import numpy as _np
        if isinstance(seq, _np.ndarray):
            if seq.dtype != _np.float64:
                seq = seq.astype(_np.float64)       # 整块一次
            if not seq.flags.c_contiguous:
                seq = _np.ascontiguousarray(seq)
            return seq.ctypes.data_as(_D), n, seq
    except ImportError:
        pass
    # list / tuple / 其他序列：整块一次转换，绝不逐元素走 ctypes
    buf = _array.array("d", seq)
    return ctypes.cast(buf.buffer_info()[0], _D), n, buf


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


def cdf(xs):
    """整批经验分布：返回每个点“<= 它”的占比（0..1），与逐点比较逐位一致。

    list 路径：list --array('d') 批量进--> C --批量出--> list，
    每批两次封送、一次 FFI。
    """
    px, n, hx = _double_ptr(xs)
    out = (ctypes.c_double * n)()
    global FFI_CALLS
    FFI_CALLS += 1
    _LIB.p2_cdf(px, n, out)
    return list(out)


def cdf_buffers(src, dst=None):
    """服务端热路径：输入/输出都交给连续缓冲，零拷贝、一次 FFI。

    src 可为 array('d') / 连续 float64 numpy / ctypes double 数组 / 可写
    double memoryview；dst 缺省时新建 ctypes double 数组（n×8 字节，恰为
    输入一半）。返回输出缓冲（ctypes 数组）。dst 与 src 不得是同一块内存。
    """
    px, n, hx = _double_ptr(src)
    if dst is None:
        dst = (ctypes.c_double * n)()
    else:
        pd, nd, hd = _double_ptr(dst)
        if nd != n:
            raise ValueError("输出缓冲长度 %d != 输入 %d" % (nd, n))
        if ctypes.addressof(pd.contents) == ctypes.addressof(px.contents):
            raise ValueError("输入、输出不得是同一块缓冲")
    global FFI_CALLS
    FFI_CALLS += 1
    _LIB.p2_cdf(px, n, dst)
    return dst


def cdf_np(xs, out=None):
    """numpy 路径：连续 float64 输入/输出均零拷贝，返回到 out 的视图。"""
    import numpy as np
    px, n, hx = _double_ptr(xs)
    if out is None:
        out = np.empty(n, dtype=np.float64)
    global FFI_CALLS
    FFI_CALLS += 1
    _LIB.p2_cdf(px, n, out.ctypes.data_as(_D))
    return out
