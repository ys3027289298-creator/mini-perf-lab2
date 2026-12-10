# -*- coding: utf-8 -*-
"""p2_group_mean Python 侧基准：
- 验证整批只过两次封送（keys 一次、vals 一次），用封送计数器钉死
- 端到端耗时（含封送 + C 调用 + 结果回收）
- 四档值种类 + 一千万条
"""
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2

# ---- 封送计数：包装 _as_cbuf，统计整批进入 C 的封送次数 ----
import ctypes  # noqa: E402


def main():
    import array
    import random

    random.seed(20261211)

    # 用 from_buffer/构造调用点计数：直接在 _as_cbuf 外包一层观察
    sentinel = {"calls": 0}
    orig = perf2._as_cbuf

    def counted(seq, ctype):
        sentinel["calls"] += 1
        return orig(seq, ctype)

    perf2._as_cbuf = counted

    print("== 封送次数验证 ==")
    n = 200000
    for m in (1, 100, 1000, 10000):
        sentinel["calls"] = 0
        keys = [random.randrange(m) for _ in range(n)]
        vals = [random.uniform(-1000, 1000) for _ in range(n)]
        res = perf2.group_mean(keys, vals)
        status = "OK" if sentinel["calls"] == 2 else "FAIL"
        print(f"  m={m:<6d} 封送次数={sentinel['calls']} (要求 2)  组数={len(res)}  {status}")

    print("\n== 零拷贝路径（array.array，仍是两次封送、无逐元素转换） ==")
    ka = array.array("i", (random.randrange(100) for _ in range(n)))
    va = array.array("d", (random.uniform(-1000, 1000) for _ in range(n)))
    sentinel["calls"] = 0
    t0 = time.perf_counter()
    res = perf2.group_mean(ka, va)
    t1 = time.perf_counter()
    print(f"  array.array 端到端 {(t1-t0)*1e3:.2f} ms，封送={sentinel['calls']}，组数={len(res)}")

    print("\n== 端到端耗时（list 输入，含封送），四档 ==")
    for m in (1, 100, 1000, 10000):
        keys = [random.randrange(m) for _ in range(n)]
        vals = [random.uniform(-1000, 1000) for _ in range(n)]
        best = min(_time(lambda: perf2.group_mean(keys, vals)) for _ in range(5))
        print(f"  m={m:<6d} 最好 {best*1e3:8.2f} ms")

    print("\n== 一千万条（array.array 零拷贝） ==")
    big_n = 10_000_000
    bk = array.array("i", (random.randrange(10000) for _ in range(big_n)))
    bv = array.array("d", (random.uniform(-1000, 1000) for _ in range(big_n)))
    best = min(_time(lambda: perf2.group_mean(bk, bv)) for _ in range(3))
    print(f"  n={big_n} 端到端最好 {best*1e3:.2f} ms（C 内预算 80 ms）")


def _time(fn):
    t0 = time.perf_counter()
    fn()
    return time.perf_counter() - t0


if __name__ == "__main__":
    main()
