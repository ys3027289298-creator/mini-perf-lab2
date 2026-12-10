# -*- coding: utf-8 -*-
"""落桶快速路径的 ctypes 绑定。

封送模型（对应需求"整批只过两次封送"）：
  - 会话建立时边界一次性绑定到 C 侧，LUT 构建一次；
  - 每批 apply 只向 C 传输入数组、输出数组两个指针（输入一次、输出一次），
    不按点、不按边界逐次封送；
  - numpy 数组零拷贝，纯 Python 序列退化为一次整块构造。
"""
import ctypes
import os

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_LIB = None
# 允许通过环境变量指定库（如 ASAN 验证）；否则按 plain -> asan 顺序找已构建的库
_env_lib = os.environ.get("PERF2_LIB")
_candidates = ([_env_lib] if _env_lib else []) + [
    os.path.join(_ROOT, "build", "plain", "libperf2.so"),
    os.path.join(_ROOT, "build", "asan", "libperf2.so"),
]
for cand in _candidates:
    if cand and os.path.exists(cand):
        _LIB = ctypes.CDLL(cand)
        break
if _LIB is None:
    raise RuntimeError("找不到 libperf2.so，先跑 make")

_D = ctypes.POINTER(ctypes.c_double)
_I = ctypes.POINTER(ctypes.c_int)
_I32 = ctypes.POINTER(ctypes.c_int32)
_SZ = ctypes.c_size_t


class _Plan(ctypes.Structure):
    _fields_ = [("strategy", ctypes.c_int),
                ("edges", _SZ),
                ("lut_slots", _SZ),
                ("fallback", _SZ)]


# 不透明会话句柄
_SessionHandle = ctypes.c_void_p

_LIB.p2_bucketize_fast.argtypes = [_D, _SZ, _D, _SZ, _I, _I32]
_LIB.p2_bucketize_fast.restype = _Plan
_LIB.p2_bucket_counts.argtypes = [_D, _SZ, _D, _SZ, _I, ctypes.POINTER(_SZ), _I32]
_LIB.p2_bucket_counts.restype = _Plan
_LIB.p2_bucket_layer_counts.argtypes = [ctypes.POINTER(_SZ), _SZ, _SZ,
                                        ctypes.POINTER(_SZ)]
_LIB.p2_bucket_layer_counts.restype = _SZ
_LIB.p2_bucket_lut_slots.argtypes = [_SZ, _SZ]
_LIB.p2_bucket_lut_slots.restype = _SZ

_LIB.p2_bucket_session_create.argtypes = [_D, _SZ, _SZ]
_LIB.p2_bucket_session_create.restype = _SessionHandle
_LIB.p2_bucket_session_destroy.argtypes = [_SessionHandle]
_LIB.p2_bucket_session_destroy.restype = None
_LIB.p2_bucket_session_apply.argtypes = [_SessionHandle, _D, _SZ, _I]
_LIB.p2_bucket_session_apply.restype = _Plan
_LIB.p2_bucket_session_apply_counts.argtypes = [_SessionHandle, _D, _SZ, _I,
                                                ctypes.POINTER(_SZ)]
_LIB.p2_bucket_session_apply_counts.restype = _Plan
_LIB.p2_bucket_session_bytes.argtypes = [_SessionHandle]
_LIB.p2_bucket_session_bytes.restype = _SZ

STRATEGY_NAME = {0: "linear", 1: "uniform", 2: "lut"}


def _as_f64(x):
    """连续 double 数组。numpy 零拷贝，序列整块构造一次。"""
    if isinstance(x, np.ndarray):
        if x.dtype != np.float64 or not x.flags["C_CONTIGUOUS"]:
            x = np.ascontiguousarray(x, dtype=np.float64)
        return x
    return np.ascontiguousarray(x, dtype=np.float64)


class BucketSession:
    """边界绑定一次、整批两次封送的落桶会话。

    用法：
        sess = BucketSession(edges)
        result = sess.apply(values)          # 每批只传输入/输出两个指针
        result = sess.apply(values, counts=True)
    """

    def __init__(self, edges, typical_n=5000):
        self._edges = _as_f64(edges)
        self.ne = self._edges.size
        self._edge_ptr = self._edges.ctypes.data_as(_D)
        self._handle = _LIB.p2_bucket_session_create(
            self._edge_ptr, self.ne, typical_n
        )
        if not self._handle:
            raise MemoryError("p2_bucket_session_create 分配失败")
        plan = self._probe_plan()
        self.strategy = STRATEGY_NAME.get(plan.strategy, str(plan.strategy))
        self.lut_slots = plan.lut_slots
        self._out_cache = None              # 复用输出缓冲，避免每批分配
        self._cached = None                 # (values, out, 输入指针, 输出指针)

    def _probe_plan(self):
        # 用一个最小输入取一次 plan（同边界策略恒定），不参与计时路径
        probe = np.zeros(1, dtype=np.float64)
        out = np.zeros(1, dtype=np.int32)
        return _LIB.p2_bucket_session_apply(
            self._handle,
            probe.ctypes.data_as(_D), 1,
            out.ctypes.data_as(_I),
        )

    def _output_buffer(self, n):
        if self._out_cache is None or self._out_cache.size < n:
            self._out_cache = np.empty(n, dtype=np.int32)
        return self._out_cache

    def apply(self, values, counts=False):
        a = _as_f64(values)
        n = a.size
        out = self._output_buffer(n)
        a_ptr = a.ctypes.data_as(_D)
        out_ptr = out.ctypes.data_as(_I)

        if counts:
            c_counts = (ctypes.c_size_t * (self.ne + 1))()
            plan = _LIB.p2_bucket_session_apply_counts(
                self._handle, a_ptr, n, out_ptr, c_counts
            )
            bucket_counts = np.fromiter(c_counts, dtype=np.uintp,
                                        count=self.ne + 1).copy()
            return BucketResult(out[:n].copy(), plan, bucket_counts)

        plan = _LIB.p2_bucket_session_apply(self._handle, a_ptr, n, out_ptr)
        # 拷贝是因为输出缓冲在会话内复用；调用方拥有返回数组
        return BucketResult(out[:n].copy(), plan)

    def bind_buffers(self, values, out):
        """绑定本批重复使用的输入/输出缓冲（校验只做一次）。

        返回一个零参数闭包，稳态批次循环体里只剩一次 ctypes 调用，
        把 Python 包装开销压到 ctypes 固定税本身。缓冲身份变化才需重新绑定。
        """
        a = _as_f64(values)
        if not (isinstance(out, np.ndarray) and out.dtype == np.int32
                and out.flags["C_CONTIGUOUS"] and out.size >= a.size):
            raise ValueError("out 必须是容量足够的连续 int32 numpy 数组")
        handle = self._handle
        a_ptr = a.ctypes.data_as(_D)
        out_ptr = out.ctypes.data_as(_I)
        n = a.size
        apply_fn = _LIB.p2_bucket_session_apply
        return lambda: apply_fn(handle, a_ptr, n, out_ptr)

    def apply_into(self, values, out):
        """零拷贝落桶：结果直接写入调用方提供的 int32 数组，无每批堆分配。
        整批仅向 C 传输入、输出两个指针。返回策略描述 _Plan。

        热路径对同一 (values, out) 缓冲缓存其 C 指针，重复批次只承担一次
        ctypes 调用的固定成本，不重复做 data_as 转换与类型校验。
        """
        a = _as_f64(values)
        if not (isinstance(out, np.ndarray) and out.dtype == np.int32
                and out.flags["C_CONTIGUOUS"] and out.size >= a.size):
            raise ValueError("out 必须是容量足够的连续 int32 numpy 数组")
        cached = self._cached
        if cached is None or cached[0] is not a or cached[1] is not out:
            cached = (a, out,
                      a.ctypes.data_as(_D), out.ctypes.data_as(_I))
            self._cached = cached
        return _LIB.p2_bucket_session_apply(
            self._handle, cached[2], a.size, cached[3]
        )

    def apply_counts_into(self, values, out, counts):
        """零拷贝落桶并顺带分层计数：out 为 int32、counts 为 uintp，长度 ne+1。"""
        a = _as_f64(values)
        if not (isinstance(out, np.ndarray) and out.dtype == np.int32
                and out.flags["C_CONTIGUOUS"] and out.size >= a.size):
            raise ValueError("out 必须是容量足够的连续 int32 numpy 数组")
        if not (isinstance(counts, np.ndarray) and counts.dtype == np.uintp
                and counts.flags["C_CONTIGUOUS"]
                and counts.size >= self.ne + 1):
            raise ValueError("counts 必须是容量足够的连续 uintp numpy 数组")
        c_counts = counts.ctypes.data_as(ctypes.POINTER(_SZ))
        return _LIB.p2_bucket_session_apply_counts(
            self._handle,
            a.ctypes.data_as(_D), a.size,
            out.ctypes.data_as(_I), c_counts,
        )

    def work_bytes(self):
        return _LIB.p2_bucket_session_bytes(self._handle)

    def close(self):
        if self._handle:
            _LIB.p2_bucket_session_destroy(self._handle)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


class BucketResult:
    """一次整批落桶的结果。out 为 numpy int32 数组，counts 为各桶条数（可选）。"""

    def __init__(self, out, plan, counts=None):
        self.out = out
        self.strategy = STRATEGY_NAME.get(plan.strategy, str(plan.strategy))
        self.lut_slots = plan.lut_slots
        self.fallback = plan.fallback
        self.counts = counts

    def __repr__(self):
        return (f"BucketResult(strategy={self.strategy!r}, n={len(self.out)}, "
                f"lut_slots={self.lut_slots}, fallback={self.fallback})")


def bucketize(values, edges, counts=False):
    """无状态便捷接口：内部建一次性会话。批量场景请直接用 BucketSession。"""
    with BucketSession(edges, typical_n=len(values)) as sess:
        return sess.apply(values, counts=counts)


def layer_counts(counts, coarse_width):
    """把细桶计数按 coarse_width 个一桶汇总成粗层，返回 numpy size_t 数组。"""
    counts = np.ascontiguousarray(counts, dtype=np.uintp)
    nbins = counts.size
    nlayers = (nbins + coarse_width - 1) // coarse_width
    coarse = np.empty(nlayers, dtype=np.uintp)
    _LIB.p2_bucket_layer_counts(
        counts.ctypes.data_as(ctypes.POINTER(_SZ)), nbins,
        coarse_width,
        coarse.ctypes.data_as(ctypes.POINTER(_SZ)),
    )
    return coarse


def reference_bucketize(values, edges):
    """纯 Python 参考：逐个判断，与 C 参考 p2_bucketize 同语义。
    NaN 的所有比较为 False，自然落 0 号桶。供校验与基线对比。"""
    edges = list(edges)

    def one(x):
        b = 0
        for ed in edges:
            if x >= ed:
                b += 1
        return b

    return np.fromiter((one(x) for x in values), dtype=np.int32, count=len(values))
