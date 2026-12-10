# -*- coding: utf-8 -*-
"""分组计数的 Python 绑定与封送语义测试。

直接运行：python3 tests/test_group_count.py
覆盖：list / array('i') / ctypes 数组 / numpy int32 四种输入；首次出现顺序；
整批恰好 1 次 FFI、1 进 1 出两次封送；容量不足的重试语义；计数守恒。
"""
import array
import ctypes
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

try:
    import numpy as np
    HAVE_NP = True
except ImportError:
    HAVE_NP = False

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS " if cond else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def ref(keys):
    order, cnt = [], {}
    for k in keys:
        if k in cnt:
            cnt[k] += 1
        else:
            cnt[k] = 1
            order.append(k)
    return order, cnt


def verify(name, keys, got, expect_calls=None):
    order, cnt = ref(keys)
    ok = list(got.keys()) == order and all(got[k] == cnt[k] for k in order)
    check(name + ": 分组与首次出现顺序正确", ok,
          "groups=%d total=%d" % (len(got), sum(got.values())))
    check(name + ": 计数总和等于元素个数", sum(got.values()) == len(keys))


def main():
    n = 5000
    keys = [(i * 37) % 10000 for i in range(n)]

    # ---- 四种输入类型 ----
    verify("list", keys, perf2.group_count(keys))

    arr = array.array("i", keys)
    verify("array('i')", keys, perf2.group_count(arr))

    cbuf = (ctypes.c_int * n)(*keys)
    verify("ctypes 数组", keys, perf2.group_count(cbuf))

    if HAVE_NP:
        nb = np.array(keys, dtype=np.int32)
        verify("numpy int32", keys, perf2.group_count(nb))
        # 非连续 / 非 int32 的 ndarray 走一次批量转换
        verify("numpy float64（转换）", keys,
               perf2.group_count(np.array(keys, dtype=np.float64)))

    # ---- 封送与 FFI 计数 ----
    for name, src in (("list", keys), ("array", arr)):
        perf2.reset_call_counter()
        perf2.group_count(src)
        check("%s: 恰好 1 次 FFI、1 进 1 出" % name,
              (perf2.MARSHAL_IN, perf2.MARSHAL_OUT, perf2.FFI_CALLS) == (1, 1, 1),
              "in=%d out=%d ffi=%d" % (perf2.MARSHAL_IN, perf2.MARSHAL_OUT, perf2.FFI_CALLS))

    # ---- 容量不足重试 ----
    perf2.reset_call_counter()
    got = perf2.group_count(keys, cap=100)
    verify("cap=100 不足时重试", keys, got)
    check("cap 不足：最多 2 次 FFI", perf2.FFI_CALLS <= 2, "ffi=%d" % perf2.FFI_CALLS)

    # ---- 边界 ----
    check("空输入返回空 dict", perf2.group_count([]) == {})
    check("单元素", perf2.group_count([7]) == {7: 1})
    check("全相同", perf2.group_count([5] * 1000) == {5: 1000})
    check("负值与极值", perf2.group_count([-1, 2**31 - 1, -(2**31), -1]) ==
          {-1: 2, 2**31 - 1: 1, -(2**31): 1})

    # ---- pairs 接口 ----
    pairs = perf2.group_count_pairs(arr)
    check("group_count_pairs 与 dict 一致",
          pairs == list(perf2.group_count(arr).items()))

    # ---- 与旧实现逐组一致（同 C 内核 slow 版）----
    u = (ctypes.c_int * n)()
    c = (ctypes.c_size_t * n)()
    kb = (ctypes.c_int * n).from_buffer(array.array("i", keys))
    m = perf2._LIB.p2_group_count_slow(kb, n, u, c)
    slow = {u[i]: c[i] for i in range(m)}
    check("与旧 O(n·m) 实现逐组一致", slow == perf2.group_count(arr))

    if FAILS:
        print("\n==== %d 项失败 ====" % len(FAILS))
        return 1
    print("\n==== 全部通过 ====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
