# -*- coding: utf-8 -*-
"""ctypes 绑定。

计数快路径 ``count_eq`` / ``count_batches`` 遵循"整批两次封送"：
list/tuple 用 ``array('i')`` 一次性批量转换，连续 int32 缓冲零拷贝，
整批只发起一次 FFI。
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
_PZ = ctypes.POINTER(ctypes.c_size_t)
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
_LIB.p2_count_batches.argtypes = [_I, _PZ, _I, _SZ, _PZ]
_LIB.p2_count_batches.restype = _SZ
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


# ================= 等值计数：整批两次封送快路径 =================
#
# 任务卡的瓶颈口径：五千个数逐个判断约 80 us，C 内核一遍约 2 us（~40x）；
# 若每次计数都用 ``(c_int*n)(*xs)`` 逐元素构造 ctypes 数组再发起一次 FFI，
# 连数一万次就是一万次封送，七成以上时间耗在封送上。这里提供两层入口：
#   * count_eq(xs, v)       —— 单次计数：整批数据一次批量进 C、标量结果出，
#                              每批恰好 1 次 FFI；list/tuple 走 array('i')
#                              一次性 C 层转换，array/int32 numpy/ctypes 零拷贝；
#   * count_batches(pairs)  —— 批次计数：把 B 个 (记录, 目标值) 请求打包成
#                              一块连续 int32 数据 + 偏移/目标块，**整批 B 次
#                              计数只发起 1 次 FFI**（数据块进、计数块出）。
# count_eq_legacy 保留旧的逐元素 ctypes 构造路径，专供封送开销对照。

# 进入计数 FFI 的次数；验收脚本用它（或 monkeypatch _LIB 符号）核对封送次数。
FFI_CALLS = 0


def reset_call_counter():
    global FFI_CALLS
    FFI_CALLS = 0


def _numpy_i32_c(a):
    t = type(a)
    if t.__module__ != "numpy" or t.__name__ != "ndarray":
        return False
    try:
        import numpy as np
    except ImportError:
        return False
    return a.dtype == np.int32 and a.flags.c_contiguous


def _marshal_i(xs):
    """封送（进）：把整批整数放进一块连续的 C int 缓冲。

    返回 ``(buf, kind)``；kind 为 ``'list'`` / ``'array'`` / ``'numpy'`` /
    ``'ctypes'``。list/tuple 用 ``array('i')`` 在 C 层一次性批量转换，
    不走 ``(c_int*n)(*seq)`` 的逐元素构造。
    """
    if isinstance(xs, array.array) and xs.typecode == "i":
        return xs, "array"
    if isinstance(xs, ctypes.Array) and getattr(xs, "_type_", None) is ctypes.c_int:
        return xs, "ctypes"
    if type(xs).__module__ == "numpy" and type(xs).__name__ == "ndarray":
        if _numpy_i32_c(xs):
            return xs, "numpy"
        # int64 / 非连续等：整块批量转成 array('i')，仍只做一次批量转换。
        return array.array("i", xs), "list"
    return array.array("i", xs), "list"


def _i_view(buf, n, kind):
    """把连续 int 缓冲包成 ctypes 指针视图（array/ctypes 为零拷贝）。"""
    if kind == "numpy":
        return buf.ctypes.data_as(_I)
    if kind == "ctypes":
        return ctypes.cast(buf, _I)
    return (ctypes.c_int * n).from_buffer(buf)


def _ffi_count_eq(ptr, n, v):
    global FFI_CALLS
    FFI_CALLS += 1
    return _LIB.p2_count_eq(ptr, n, v)


def _ffi_count_batches(dptr, optr, tptr, B, cptr):
    global FFI_CALLS
    FFI_CALLS += 1
    return _LIB.p2_count_batches(dptr, optr, tptr, B, cptr)


def count_eq(xs, v):
    """数 ``xs`` 中等于 ``v`` 的元素个数（与 Python 逐个判断完全一致）。

    整批只发起一次 FFI：数据整块进 C，返回一个 Python int（结果出边界）。
    空序列或一个都没有时返回 0。
    """
    buf, kind = _marshal_i(xs)
    n = len(buf)
    if n == 0:
        return 0
    ptr = _i_view(buf, n, kind)
    return int(_ffi_count_eq(ptr, n, int(v)))


def count_eq_legacy(xs, v):
    """旧封送方式对照：每次 ``(c_int*n)(*xs)`` 逐元素构造 + 一次 FFI。

    结果与 :func:`count_eq` 相同，但单次有明显的逐元素转换开销；
    连调一万次即对应任务卡的"一万次封送"。
    """
    return int(_LIB.p2_count_eq(_i(xs), len(xs), int(v)))


def count_batches(batches):
    """整批分段计数：``batches`` 为可迭代的 ``(records, target)``。

    所有批次的记录拼接进一块连续 int32 缓冲，偏移表（B+1 个 size_t）与
    目标值表各成一块，一次 ``p2_count_batches`` 调用返回每批命中数
    （``list[int]``，长度 B）。每个 records 本身走 :func:`_marshal_i`
    的整块转换；整个批次任务只有 1 次 FFI 进入。
    """
    data = array.array("i")
    off = array.array("Q", [0])          # Linux x86_64 上与 size_t 同宽
    targets = array.array("i")
    for recs, target in batches:
        buf, _kind = _marshal_i(recs)
        data.extend(buf)
        targets.append(int(target))
        off.append(len(data))

    B = len(targets)
    if B == 0:
        return []
    if ctypes.sizeof(_SZ) != array.array("Q").itemsize:
        # 理论上只在非 LP64 平台触发；退回 ctypes 原生 size_t 数组构造。
        off_view = (_SZ * (B + 1))(*off)
    else:
        off_view = (_SZ * (B + 1)).from_buffer(off)
    t_view = (ctypes.c_int * B).from_buffer(targets)
    d_view = (ctypes.c_int * len(data)).from_buffer(data) if len(data) else None
    out = (_SZ * B)()
    _ffi_count_batches(d_view, off_view, t_view, B, out)
    return [int(out[b]) for b in range(B)]
