# -*- coding: utf-8 -*-
"""perf3 ctypes 绑定：最大标准分（max |z|），O(n) 快路径。

封送约定：任意一次调用（单条或整批）只跨边界两次——
输入数组封送一次、输出数组回读一次，C 侧只有一次 FFI 调用。
"""
import array
import ctypes
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_LIB = None
for cand in (os.path.join(_ROOT, "build", "plain", "libperf3.so"),
             os.path.join(_ROOT, "build", "asan", "libperf3.so")):
    if os.path.exists(cand):
        _LIB = ctypes.CDLL(cand)
        break
if _LIB is None:
    raise RuntimeError("找不到 libperf3.so，先跑 make")

_D = ctypes.POINTER(ctypes.c_double)
_SZ = ctypes.c_size_t

_LIB.p3_zscore_max.argtypes = [_D, _SZ]
_LIB.p3_zscore_max.restype = ctypes.c_double
_LIB.p3_zscore_max_batch.argtypes = [_D, _SZ, _SZ, _D]
_LIB.p3_zscore_max_batch.restype = ctypes.c_int


def _as_cdouble_buffer(xs):
    """把输入封送成连续 double 缓冲，返回 (ctypes 数组, 长度)。

    array('d')/numpy ndarray/ctypes 数组等自带缓冲协议的对象零拷贝直传；
    普通 list/tuple 走 ctypes 数组构造，仍是一次性整体封送。
    """
    if isinstance(xs, array.array):
        if xs.typecode != "d":
            raise TypeError("array 必须是 typecode='d' 的 double 数组")
        n = len(xs)
        return (ctypes.c_double * n).from_buffer(xs), n
    if isinstance(xs, ctypes.Array):
        if xs._type_ is not ctypes.c_double:
            raise TypeError("ctypes 数组元素类型必须是 c_double")
        return xs, len(xs)
    if hasattr(xs, "__buffer__") or hasattr(xs, "buffer_info"):
        try:
            mv = memoryview(xs)
            if mv.format != "d":
                mv = mv.cast("d")   # 字节格式（byte/b/i 等）才能 cast
        except (TypeError, ValueError) as e:
            raise TypeError("无法把输入视作连续 double 缓冲: %s" % e)
        if not mv.c_contiguous:
            raise TypeError("输入必须是 C 连续的 double 缓冲")
        n = mv.nbytes // 8
        return (ctypes.c_double * n).from_buffer_copy(mv), n
    # 普通 list/tuple：先经 array 做 C 级整体转换，避免 (*xs) 逐个位置参数
    # 在万元规模下数百微秒的 ctypes 构造开销（仍是一次性整体封送）。
    n = len(xs)
    buf = (ctypes.c_double * n).from_buffer_copy(array.array("d", xs))
    return buf, n


def zscore_max(xs):
    """单条曲线的最大标准分。输入封送一次、结果按值返回一次。"""
    buf, n = _as_cdouble_buffer(xs)
    return _LIB.p3_zscore_max(buf, n)


def zscore_max_batch(curves, n=None):
    """整批曲线一次算完，返回长度 k 的 list[float]。

    两种入参：
    - curves 为 k 条等长曲线（list[array('d')] / list[list[float]] 等），
      每条 n 个点，n 自动取首条长度；
    - curves 为一块 k*n 行主序连续缓冲（array('d')/ctypes 数组），
      此时必须显式传 n，k = len/n。

    全程仅两次封送：整块输入一次、out 回读一次；无论 k 多大只有一次 FFI。
    """
    if n is not None:
        buf, total = _as_cdouble_buffer(curves)
        if total % n != 0:
            raise ValueError("扁平缓冲长度 %d 不是 n=%d 的整数倍" % (total, n))
        k = total // n
    else:
        k = len(curves)
        if k == 0:
            return []
        n = len(curves[0])
        if n == 0:
            raise ValueError("每条曲线至少要有 1 个点")
        # 整块输入一次封送：拼成一块 k*n 行主序扁平缓冲，再整体转 ctypes。
        # 逐行 memmove 会让封送次数随 k 增长，这里无论 k 多大都只转一次。
        flat = array.array("d")
        for i, c in enumerate(curves):
            if len(c) != n:
                raise ValueError("第 %d 条曲线长度 %d != %d，批量接口要求等长"
                                 % (i, len(c), n))
            if isinstance(c, array.array):
                if c.typecode != "d":
                    raise TypeError("array 必须是 typecode='d' 的 double 数组")
                flat.extend(c)
            else:
                flat.extend(c)
        buf = (ctypes.c_double * (k * n)).from_buffer_copy(flat)

    out = (ctypes.c_double * k)()                    # 输出缓冲：回读封送
    rc = _LIB.p3_zscore_max_batch(buf, k, n, out)    # 唯一一次 FFI
    if rc != 0:
        return [0.0] * k
    return list(out)
