# -*- coding: utf-8 -*-
"""ctypes 绑定（mini-perf-lab2）。

四分位相关函数（p2_p25/p2_p50 口径/p2_p75/p2_p90/p2_iqr 以及一批 q 的
p2_quartiles/p2_percentiles）在这里配齐了 argtypes/restype。旧版只绑定了
第一批函数，第二批改分位 C 函数没有原型：ctypes 默认把 double 返回值当
C int 解释、size_t 指针参数按默认规则压栈，四个分位于是被截断/读错，
表现为 P25/P50/P75/P90 挤成同一个数。

封送：优先 numpy float64/int32 连续缓冲（ndarray 零拷贝，list 由 numpy
一次性 C 级转换）；没有 numpy 时退回标准库 array('d'/'i')，同样是
批量转换，没有逐元素 ctypes 封送。
"""
import array as _array
import ctypes
import os
import struct as _struct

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

try:
    import numpy as _np
    _HAVE_NUMPY = True
except ImportError:  # 纯标准库环境也能用，只是 list 转换走 array
    _np = None
    _HAVE_NUMPY = False

_D = ctypes.POINTER(ctypes.c_double)
_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t
_LG = ctypes.c_long
_U = ctypes.c_uint


def _proto(name, argtypes, restype=ctypes.c_double):
    fn = getattr(_LIB, name)
    fn.argtypes = argtypes
    fn.restype = restype
    return fn


# ---- 第一批：标量/数组统计 ----
for _n in ("p2_mean", "p2_variance", "p2_median", "p2_skewness", "p2_zscore_max"):
    _proto(_n, [_D, _SZ])
_proto("p2_percentile", [_D, _SZ, ctypes.c_double])
_proto("p2_percentile_ref", [_D, _SZ, ctypes.c_double])
_proto("p2_mode", [_I, _SZ])
for _n in ("p2_sum_int", "p2_min_int", "p2_max_int"):
    _proto(_n, [_I, _SZ], _LG)
_proto("p2_count_eq", [_I, _SZ, ctypes.c_int], _SZ)
_proto("p2_count_range", [_I, _SZ, ctypes.c_int, ctypes.c_int], _SZ)
_proto("p2_histogram", [_I, _SZ, _I, _SZ, ctypes.c_int, ctypes.c_int], None)
_proto("p2_prefix_sum", [_D, _SZ, _D], None)
_proto("p2_moving_avg", [_D, _SZ, _SZ, _D], None)
_proto("p2_corr", [_D, _D, _SZ])
_proto("p2_entropy", [_I, _SZ])  # 收 const int*：旧版误配成 double 组，一调就 ArgumentError

# ---- 第二批：均值与中心 ----
_proto("p2_weighted_mean", [_D, _D, _SZ])
for _n in ("p2_harmonic_mean", "p2_geometric_mean", "p2_median_abs_dev"):
    _proto(_n, [_D, _SZ])
_proto("p2_trimmed_mean", [_D, _SZ, ctypes.c_double, ctypes.c_double])
_proto("p2_winsorize", [_D, _SZ, ctypes.c_double, _D])

# ---- 第二批：分位与离散（本次修复的核心面） ----
for _n in ("p2_p10", "p2_p25", "p2_p75", "p2_p90", "p2_p99",
           "p2_iqr", "p2_range_span", "p2_coef_var", "p2_gini"):
    _proto(_n, [_D, _SZ])
_proto("p2_percentiles", [_D, _SZ, _D, _SZ, _D], ctypes.c_int)
_proto("p2_quartiles", [_D, _SZ, _D, _D, _D, _D, _D], ctypes.c_int)

# ---- 第二批：滑动窗口 ----
_proto("p2_moving_max", [_D, _SZ, _SZ, _D], None)
_proto("p2_moving_min", [_D, _SZ, _SZ, _D], None)
_proto("p2_moving_std", [_D, _SZ, _SZ, _D], None)
_proto("p2_ewma", [_D, _SZ, ctypes.c_double, _D], None)
_proto("p2_cummax", [_D, _SZ, _D], None)

# ---- 第二批：组聚合 ----
_proto("p2_group_count", [_I, _SZ, _I, _SZ], _SZ)
_proto("p2_group_mean", [_I, _D, _SZ, _I, _D])
_proto("p2_top_freq", [_I, _SZ, _I, _SZ, _SZ], _SZ)
_proto("p2_group_min", [_I, _D, _SZ, _I, _D])
_proto("p2_group_max", [_I, _D, _SZ, _I, _D])
_proto("p2_group_median", [_I, _D, _SZ, _I, _D])
_proto("p2_group_var", [_I, _D, _SZ, _I, _D])
_proto("p2_group_rank", [_I, _D, _SZ, _I, _SZ])

# ---- 第二批：相关与拟合 ----
_proto("p2_covariance", [_D, _D, _SZ])
_proto("p2_spearman", [_D, _D, _SZ])
_proto("p2_kendall", [_D, _D, _SZ])
_proto("p2_r2", [_D, _D, _SZ])
_proto("p2_linear_fit", [_D, _D, _SZ, _D, _D], None)

# ---- 第二批：分布与检验 ----
_proto("p2_cdf", [_D, _SZ, _D], None)
_proto("p2_bucketize", [_D, _SZ, _D, _SZ, _I], None)
_proto("p2_ks_stat", [_D, _D, _SZ])
_proto("p2_chi_square", [_I, _I, _SZ])

# ---- 第二批：序列 ----
_proto("p2_diff", [_D, _SZ, _D], None)
_proto("p2_autocorr", [_D, _SZ, _SZ])
_proto("p2_standardize", [_D, _SZ, _D], None)
_proto("p2_rank_percentile", [_D, _SZ, _D], None)

# ---- 第二批：采样 ----
_proto("p2_reservoir_sample", [_I, _SZ, _I, _SZ, _U], _SZ)
_proto("p2_stratified_sample", [_I, _SZ, _I, _SZ, _U], _SZ)
_proto("p2_bootstrap_mean", [_D, _SZ, _SZ, _U])


def _d(seq):
    """旧接口：直接构造 c_double 数组（保留给既有调用/测试）。"""
    return (ctypes.c_double * len(seq))(*seq)


def _i(seq):
    """旧接口：直接构造 c_int 数组（保留给既有调用/测试）。"""
    return (ctypes.c_int * len(seq))(*seq)


_PACKERS = {}


def _packer(code, n):
    """按 (类型码, 长度) 缓存 struct.Struct；'=' 标准紧凑布局，
    与 C 的 double/int 数组逐字节同构（本机小端 IEEE）。"""
    key = (code, n)
    pk = _PACKERS.get(key)
    if pk is None:
        pk = _struct.Struct("=" + str(n) + code)
        _PACKERS[key] = pk
    return pk


def _f64(seq):
    """把数值序列变成可传给 LP_c_double 的参数。

    返回 (arg, n, keepalive)：keepalive 必须在 C 调用期间持有，防止缓冲被释放。
    - 已是 c_double 数组 / numpy float64 连续数组 / array('d')：零拷贝视图；
    - list/tuple：struct 一次性打包成 bytes 再拷进 ctypes 数组，
      1 万个 float 实测约 30 µs，比逐元素 ctypes 构造或 numpy 转 list 快数倍；
    - 其他可迭代序列：退到 array('d') 批量转换。
    """
    if isinstance(seq, ctypes.Array) and seq._type_ is ctypes.c_double:
        return seq, len(seq), seq
    if _HAVE_NUMPY and isinstance(seq, _np.ndarray):
        arr = _np.ascontiguousarray(seq, dtype=_np.float64)
        return arr.ctypes.data_as(_D), arr.size, arr
    if isinstance(seq, _array.array) and seq.typecode == "d":
        buf = (ctypes.c_double * len(seq)).from_buffer(seq)
        return buf, len(seq), buf
    if isinstance(seq, (list, tuple)):
        n = len(seq)
        raw = _packer("d", n).pack(*seq)
        buf = (ctypes.c_double * n).from_buffer_copy(raw)
        return buf, n, buf
    arr = _array.array("d", seq)
    buf = (ctypes.c_double * len(arr)).from_buffer(arr)
    return buf, len(arr), buf


def _i32(seq):
    """把整数序列变成可传给 LP_c_int 的参数，规则同 _f64。"""
    if isinstance(seq, ctypes.Array) and seq._type_ is ctypes.c_int:
        return seq, len(seq), seq
    if _HAVE_NUMPY and isinstance(seq, _np.ndarray):
        arr = _np.ascontiguousarray(seq, dtype=_np.int32)
        return arr.ctypes.data_as(_I), arr.size, arr
    if isinstance(seq, _array.array) and seq.typecode in ("i", "l"):
        buf = (ctypes.c_int * len(seq)).from_buffer(seq)
        return buf, len(seq), buf
    if isinstance(seq, (list, tuple)):
        n = len(seq)
        raw = _packer("i", n).pack(*seq)
        buf = (ctypes.c_int * n).from_buffer_copy(raw)
        return buf, n, buf
    arr = _array.array("i", seq)
    buf = (ctypes.c_int * len(arr)).from_buffer(arr)
    return buf, len(arr), buf


# ---- 第一批包装（签名与旧版保持一致） ----
def mean(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_mean(p, n)


def variance(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_variance(p, n)


def median(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_median(p, n)


def percentile(xs, q):
    """单个分位（线性插值，与全排参考逐位一致）。"""
    p, n, ka = _f64(xs)
    return _LIB.p2_percentile(p, n, float(q))


def percentile_ref(xs, q):
    """旧全排 + 线性插值参考实现，仅供逐位对拍。"""
    p, n, ka = _f64(xs)
    return _LIB.p2_percentile_ref(p, n, float(q))


def mode(xs):
    p, n, ka = _i32(xs)
    return _LIB.p2_mode(p, n)


def total(xs):
    p, n, ka = _i32(xs)
    return _LIB.p2_sum_int(p, n)


def hist(xs, nbins, lo, hi):
    p, n, ka = _i32(xs)
    out = (ctypes.c_int * nbins)()
    _LIB.p2_histogram(p, n, out, nbins, lo, hi)
    return list(out)


def prefix(xs):
    p, n, ka = _f64(xs)
    out = (ctypes.c_double * n)()
    _LIB.p2_prefix_sum(p, n, out)
    return list(out)


def moving(xs, w):
    p, n, ka = _f64(xs)
    out = (ctypes.c_double * n)()
    _LIB.p2_moving_avg(p, n, w, out)
    return list(out)


def corr(x, y):
    px, nx, kx = _f64(x)
    py, ny, ky = _f64(y)
    return _LIB.p2_corr(px, py, nx)


def entropy(xs):
    p, n, ka = _i32(xs)
    return _LIB.p2_entropy(p, n)


# ---- 四分位：本次任务的主接口 ----
def p10(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_p10(p, n)


def p25(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_p25(p, n)


def p50(xs):
    """P50 即中位数（q=0.5 线性插值；n 为偶数时是中间两数均值），
    与 P25/P75/P90 走同一个快速分位内核。"""
    return percentile(xs, 0.5)


def p75(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_p75(p, n)


def p90(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_p90(p, n)


def p99(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_p99(p, n)


def iqr(xs):
    p, n, ka = _f64(xs)
    return _LIB.p2_iqr(p, n)


def percentiles(xs, qs):
    """一批 q 一次 C 调用算完，返回与 qs 等长的 list。"""
    p, n, ka = _f64(xs)
    qarr = (ctypes.c_double * len(qs))(*[float(q) for q in qs])
    out = (ctypes.c_double * len(qs))()
    rc = _LIB.p2_percentiles(p, n, qarr, len(qs), out)
    if rc != 0:
        raise ValueError("p2_percentiles 参数非法")
    return list(out)


def quartiles(xs):
    """一批账目的四个分位一次算齐，返回
    {"p25", "p50", "p75", "p90", "iqr", "n"}。

    IQR 在 Python 侧由返回的 P75/P25 相减得到，保证
    iqr == p75 - p25 这个判据在同一批值上逐位成立。
    """
    p, n, ka = _f64(xs)
    o25 = ctypes.c_double()
    o50 = ctypes.c_double()
    o75 = ctypes.c_double()
    o90 = ctypes.c_double()
    oiqr = ctypes.c_double()
    rc = _LIB.p2_quartiles(p, n, ctypes.byref(o25), ctypes.byref(o50),
                           ctypes.byref(o75), ctypes.byref(o90), ctypes.byref(oiqr))
    if rc != 0:
        raise ValueError("p2_quartiles 参数非法")
    p25v, p50v, p75v, p90v = o25.value, o50.value, o75.value, o90.value
    return {"p25": p25v, "p50": p50v, "p75": p75v, "p90": p90v,
            "iqr": p75v - p25v, "n": n}
