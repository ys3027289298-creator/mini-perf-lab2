# -*- coding: utf-8 -*-
"""ctypes 绑定。"""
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
_LIB.p2_chi_square.argtypes = [_I, _I, _SZ]
_LIB.p2_chi_square.restype = ctypes.c_double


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


# ================= 卡方：整批一次进、一次出 =================
#
# ``chi_square(obs, exp)`` 整批只发起一次 FFI 调用：两个计数数组各以指针
# 进 C、一个 double 结果出 C。list/tuple 用 ``array.array('i')`` 在 C 层
# 一次性转换（避免 ctypes 逐元素构造）；已是 ``array('i')`` / 连续 int32
# numpy 数组 / ctypes c_int 数组时零拷贝复用同一块内存。
#
# 口径与 C 内核一致：E<=0 的桶跳过，不产生 inf；O==E 时结果为 0；结果非负。
# ``chi_square_cached`` 额外把最近一次结果按输入内容缓存在 Python 侧一份
# （单条，输入内容变了就覆盖），给前端/接口重复取数用。

FFI_CALLS = 0


def _ffi_chi(obs_ptr, exp_ptr, k):
    global FFI_CALLS
    FFI_CALLS += 1
    return _LIB.p2_chi_square(obs_ptr, exp_ptr, k)


def reset_call_counter():
    global FFI_CALLS
    FFI_CALLS = 0


def _numpy_int32_c(a):
    """连续 int32 numpy 数组判定（鸭子判断，热路径上不 import numpy）。"""
    t = type(a)
    if t.__module__ != "numpy" or t.__name__ != "ndarray":
        return False
    try:
        import numpy as np
    except ImportError:
        return False
    return a.dtype == np.int32 and a.flags.c_contiguous


def _int_buffer(xs):
    """把一批计数整块放进连续 int 缓冲；已是缓冲则原样复用。"""
    n = len(xs)
    if isinstance(xs, array.array) and xs.typecode == "i":
        return xs, n
    if isinstance(xs, ctypes.Array) and getattr(xs, "_type_", None) is ctypes.c_int:
        return xs, n
    if _numpy_int32_c(xs):
        return xs, n
    return array.array("i", xs), n


def chi_square(obs, exp):
    """整批卡方统计量 Σ(O-E)²/E；每次调用只过两次封送（进数组、出结果）。"""
    ob, k = _int_buffer(obs)
    eb, k2 = _int_buffer(exp)
    if k != k2:
        raise ValueError("obs 与 exp 的桶数不一致：%d vs %d" % (k, k2))
    if k == 0:
        return 0.0
    return _ffi_chi((ctypes.c_int * k).from_buffer(ob),
                    (ctypes.c_int * k).from_buffer(eb), k)


_CHI_CACHE_KEY = None
_CHI_CACHE_VAL = None


def chi_square_cached(obs, exp):
    """同 ``chi_square``，但按输入内容把最近一次结果缓存一份（单条）。"""
    global _CHI_CACHE_KEY, _CHI_CACHE_VAL
    ob, k = _int_buffer(obs)
    eb, k2 = _int_buffer(exp)
    if k != k2:
        raise ValueError("obs 与 exp 的桶数不一致：%d vs %d" % (k, k2))
    key = (k, bytes(ob), bytes(eb))
    if key == _CHI_CACHE_KEY:
        return _CHI_CACHE_VAL
    val = 0.0 if k == 0 else _ffi_chi(
        (ctypes.c_int * k).from_buffer(ob), (ctypes.c_int * k).from_buffer(eb), k)
    _CHI_CACHE_KEY = key
    _CHI_CACHE_VAL = val
    return val


def clear_cache():
    global _CHI_CACHE_KEY, _CHI_CACHE_VAL
    _CHI_CACHE_KEY = None
    _CHI_CACHE_VAL = None


def cache_info():
    """返回缓存是否命中过的当前条目（调试/前端取数用）。"""
    return {"cached": _CHI_CACHE_KEY is not None, "value": _CHI_CACHE_VAL}
