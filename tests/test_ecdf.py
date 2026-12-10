# -*- coding: utf-8 -*-
"""经验分布 Python 绑定验收：逐位正确性 + 四种缓冲 + 每批一次 FFI。

直接运行：python3 tests/test_ecdf.py
"""
import array
import ctypes
import itertools
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

_fails = 0
_checks = 0


def check(what, ok, detail=""):
    global _fails, _checks
    _checks += 1
    if not ok:
        _fails += 1
        print("  FAIL %s %s" % (what, detail))


def bits(x):
    return ctypes.c_uint64.from_buffer_copy(ctypes.c_double(x)).value


def pairwise_ref(xs):
    """独立参考：逐点比较 # {j: xs[j] <= xs[i]} / n（与 C 的逐位语义一致）。"""
    n = len(xs)
    return [sum(1 for y in xs if y <= x) / n for x in xs]


def bitwise_eq(a, b):
    return len(a) == len(b) and all(bits(x) == bits(y) for x, y in zip(a, b))


def gen(kind, n):
    if kind == "int":
        return [float((i * 37) % 1000) for i in range(n)]
    if kind == "prices":
        return [float((i * 37) % 997) / 1000.0 for i in range(n)]
    if kind == "float":
        return [((i * 2654435761) % 1000003) / 1000.0 for i in range(n)]
    if kind == "neg":
        return [float((i * 37) % 2001 - 1000) for i in range(n)]
    if kind == "same":
        return [7.25] * n
    raise ValueError(kind)


def main():
    setbuf = sys.stdout.flush

    # ---- 1) list 路径：逐位一致、末点为 1、结果在 [0,1] ----
    for kind in ("int", "prices", "float", "neg", "same"):
        for n in (1, 2, 3, 64, 255, 1000, 5000):
            xs = gen(kind, n)
            got = perf2.cdf(xs)
            ref = pairwise_ref(xs)
            check("bitwise %s n=%d" % (kind, n), bitwise_eq(got, ref))
            check("range %s n=%d" % (kind, n),
                  all(0.0 <= v <= 1.0 for v in got))
            check("max-one %s n=%d" % (kind, n), got[xs.index(max(xs))] == 1.0)
            check("input-unchanged %s n=%d" % (kind, n), xs == gen(kind, n))

    # ---- 2) 每批只一次 FFI ----
    xs = gen("int", 5000)
    perf2.reset_call_counter()
    perf2.cdf(xs)
    check("cdf list -> FFI 1 次", perf2.FFI_CALLS == 1, "got %d" % perf2.FFI_CALLS)
    perf2.reset_call_counter()
    perf2.cdf_buffers(array.array("d", xs))
    check("cdf_buffers -> FFI 1 次", perf2.FFI_CALLS == 1, "got %d" % perf2.FFI_CALLS)

    # ---- 3) 四种缓冲输入与 list 路径逐位一致 ----
    arr = array.array("d", xs)
    ct = (ctypes.c_double * len(xs))(*xs)
    ref = perf2.cdf(xs)
    for name, buf in (("array", arr), ("ctypes", ct)):
        out = perf2.cdf_buffers(buf)
        check("buffer %s == list" % name,
              bitwise_eq(list(out), ref))
    mv = memoryview(array.array("d", xs))
    out = perf2.cdf_buffers(mv)
    check("memoryview == list", bitwise_eq(list(out), ref))

    # 调用方给输出缓冲：原地复用，结果正确且地址不变
    dst = (ctypes.c_double * len(xs))()
    got = perf2.cdf_buffers(arr, dst)
    check("reuse dst", got is dst and bitwise_eq(list(dst), ref))

    # 输入输出同一块缓冲：拒绝
    try:
        perf2.cdf_buffers(arr, arr)
        check("same-buffer rejected", False)
    except ValueError:
        check("same-buffer rejected", True)

    # numpy（可选）
    try:
        import numpy as np
        nx = np.asarray(xs, dtype=np.float64)
        perf2.reset_call_counter()
        got = perf2.cdf_np(nx)
        check("numpy FFI 1 次", perf2.FFI_CALLS == 1)
        check("numpy == list", bitwise_eq(list(got), ref))
        # 非连续 / 非 float64 输入会自动整块转换，结果仍一致
        perm = nx.reshape(-1, 2).T.reshape(-1)   # 改变元素顺序（可能非连续）
        got2 = perf2.cdf_np(perm)
        check("numpy reordered == pairwise of reordered",
              bitwise_eq(list(got2), pairwise_ref([float(v) for v in perm])))
        got3 = perf2.cdf_np([int(v) for v in xs])
        check("numpy int -> float == list", bitwise_eq(list(got3), ref))
    except ImportError:
        print("  (numpy 不可用，跳过 numpy 路径)")

    # ---- 4) 与 itertools.accumulate 无关的独立参考：单独验证价格形态的末点 ----
    prices = gen("prices", 5000)
    got = perf2.cdf(prices)
    top = max(prices)
    check("prices top-rank", got[prices.index(top)] == 1.0)

    print("test_ecdf.py: %d checks, %d fails -> %s"
          % (_checks, _fails, "PASS" if _fails == 0 else "FAIL"))
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
