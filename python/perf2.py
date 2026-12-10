# -*- coding: utf-8 -*-
"""ctypes 绑定。

中位数路径的封送模型对应验收里的“五千个数整批只过两次封送”：

  1. 去的一次：整批输入一次性变成一块连续 float64 缓冲。已是 float64
     连续的 numpy 数组零拷贝（只把指针交给 C）；list/tuple 等由 numpy
     或标准库 array 做一次批量转换，不存在逐元素的 ctypes 封送。
  2. 回的一次：C 内核只返回一个 double 中位数标量。

整批数据不会按元素越过 Python/C 边界，C 每次调用只进入一次。
其它统计函数沿用同一套批量缓冲助手。
"""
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

try:
    import numpy as np
    _HAVE_NP = True
except Exception:  # 无 numpy 的环境退到 stdlib array，仍是一次批量转换
    import array as _array
    _HAVE_NP = False

for n in ("p2_mean", "p2_variance", "p2_skewness", "p2_zscore_max"):
    getattr(_LIB, n).argtypes = [_D, _SZ]
    getattr(_LIB, n).restype = ctypes.c_double

# 中位数：p2_median 是非破坏快速选择（C 内一块工作副本）；
# p2_median_inplace 是缓冲级零堆入口；p2_median_ref 是全排对照。
_LIB.p2_median.argtypes = [_D, _SZ]
_LIB.p2_median.restype = ctypes.c_double
_LIB.p2_median_inplace.argtypes = [_D, _SZ]
_LIB.p2_median_inplace.restype = ctypes.c_double
_LIB.p2_median_ref.argtypes = [_D, _SZ]
_LIB.p2_median_ref.restype = ctypes.c_double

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
# p2_entropy 的 C 签名收 const int*；旧绑定误配成 double 指针，
# 会让 bench 调 entropy 时 ctypes 报 ArgumentError。
_LIB.p2_entropy.argtypes = [_I, _SZ]
_LIB.p2_entropy.restype = ctypes.c_double

# 高层中位数接口触发的 C 调用计数（验收/排障用），reset_call_counter 清零。
MEDIAN_FFI_CALLS = 0


def reset_call_counter():
    global MEDIAN_FFI_CALLS
    MEDIAN_FFI_CALLS = 0


def _d(seq):
    """旧式 ctypes double 数组构造（逐元素可变参，保留给外部探针/小数据）。"""
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    return (ctypes.c_int * len(seq))(*seq)


def marshal_f64(seq):
    """整批输入封送成连续 float64 缓冲（“去”的一次边界）。

    返回缓冲对象；C 调用期间它必须保持存活，调用方持有即可。
    """
    if _HAVE_NP:
        return np.ascontiguousarray(seq, dtype=np.float64)
    return _array.array("d", seq)


def marshal_i32(seq):
    if _HAVE_NP:
        return np.ascontiguousarray(seq, dtype=np.int32)
    return _array.array("i", seq)


def f64_ptr(buf):
    """取连续 float64 缓冲的 C 指针。"""
    if _HAVE_NP and isinstance(buf, np.ndarray):
        return buf.ctypes.data_as(_D)
    return _D.from_buffer(buf)


def i32_ptr(buf):
    if _HAVE_NP and isinstance(buf, np.ndarray):
        return buf.ctypes.data_as(_I)
    return _I.from_buffer(buf)


def median(xs):
    """每批中位数（本任务主接口）。

    xs 可以是 list/tuple、numpy float64 数组、array('d') 或 ctypes
    double 数组。整批一次封送、C 一次调用，返回与完整排序中间值约定
    逐位一致的 float；奇偶长度都正确。不修改调用方的序列或数组。
    """
    global MEDIAN_FFI_CALLS
    buf = marshal_f64(xs)
    MEDIAN_FFI_CALLS += 1
    return _LIB.p2_median(f64_ptr(buf), len(buf))


def median_inplace(buf):
    """缓冲级零拷贝入口：直接在调用方已有的连续 float64 缓冲上选择。

    C 侧不分配工作副本（额外堆占用为 0），缓冲内元素会被分区重排，
    但多重集与中位数不变。适合服务端复用一块批缓冲的统计路径。
    """
    global MEDIAN_FFI_CALLS
    MEDIAN_FFI_CALLS += 1
    return _LIB.p2_median_inplace(f64_ptr(buf), len(buf))


def median_ref(xs):
    """对照参考：旧的整份拷贝 + 全量 qsort 实现。"""
    buf = marshal_f64(xs)
    return _LIB.p2_median_ref(f64_ptr(buf), len(buf))


def mean(xs):
    a = marshal_f64(xs)
    return _LIB.p2_mean(f64_ptr(a), len(a))


def variance(xs):
    a = marshal_f64(xs)
    return _LIB.p2_variance(f64_ptr(a), len(a))


def percentile(xs, q):
    a = marshal_f64(xs)
    return _LIB.p2_percentile(f64_ptr(a), len(a), float(q))


def mode(xs):
    a = marshal_i32(xs)
    return _LIB.p2_mode(i32_ptr(a), len(a))


def total(xs):
    a = marshal_i32(xs)
    return _LIB.p2_sum_int(i32_ptr(a), len(a))


def hist(xs, nbins, lo, hi):
    a = marshal_i32(xs)
    out = (ctypes.c_int * nbins)()
    _LIB.p2_histogram(i32_ptr(a), len(a), out, nbins, lo, hi)
    return list(out)


def prefix(xs):
    a = marshal_f64(xs)
    out = (ctypes.c_double * len(a))()
    _LIB.p2_prefix_sum(f64_ptr(a), len(a), out)
    return list(out)


def moving(xs, w):
    a = marshal_f64(xs)
    out = (ctypes.c_double * len(a))()
    _LIB.p2_moving_avg(f64_ptr(a), len(a), w, out)
    return list(out)


def corr(x, y):
    ax = marshal_f64(x)
    ay = marshal_f64(y)
    return _LIB.p2_corr(f64_ptr(ax), f64_ptr(ay), len(ax))


def entropy(xs):
    a = marshal_i32(xs)
    return _LIB.p2_entropy(i32_ptr(a), len(a))
