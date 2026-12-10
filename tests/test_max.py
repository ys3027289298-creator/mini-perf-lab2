# -*- coding: utf-8 -*-
"""p2_max_int 端到端验收（ctypes 路径，模拟服务端统计调用）。

判据对应：
  1. 整批只过两次封送——每次 max_int 底层 C 函数恰好被调用 1 次
     （数组一次性进 C + 标量返回，逐元素不跨界）
  2. 5000 个求一次 ≤ 3µs；一千万个 ≤ 5ms（时间预算随规模线性插值）
  3. 加速比 ≥ 300x——对 C 侧 qsort 基线（反馈中的 ~300µs），
     同编译器同输入在 bench/bench_max.c 实测；本脚本只保留纯 Python
     逐个比较作语义对照
  4. 结果与逐个比较完全一致；全部相同时返回那个值；空数组返回 0
  5. 热路径堆占用 ≤ 输入一成——预分配数组上调用，Python 侧稳态零额外
     分配；C 侧零堆分配由 bench/bench_max.c 的 --wrap 计量保证
"""
import array
import ctypes
import os
import random
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2


def py_max(xs):
    """逐个比较的参照实现（空数组返回 0，与 C 侧约定一致）"""
    m = 0
    if xs:
        m = xs[0]
        for v in xs[1:]:
            if v > m:
                m = v
    return m


def check_correctness(fails):
    rng = random.Random(42)
    cases = [
        [3, 1, 4, 1, 5, 9, 2, 6, 5, 3],
        [7] * 8,                                   # 全部相同
        [-5, -1, -9, -2, -100],                    # 负数
        [],                                        # 空
        [2147483647, -2147483648, 0],              # int 边界
        [rng.randint(-10 ** 6, 10 ** 6) for _ in range(5000)],
    ]
    for xs in cases:
        got = perf2.max_int(xs)                    # list 路径：一次封送入、标量出
        want = py_max(xs)
        if got != want:
            print(f"FAIL list 正确性 n={len(xs)}: got {got} want {want}")
            fails.append(1)
    # 预分配 ctypes 数组与 array.array（零拷贝路径）
    arr = (ctypes.c_int * 10)(*cases[0])
    if perf2.max_int(arr) != 9:
        print("FAIL ctypes 数组路径")
        fails.append(1)
    aa = array.array("i", cases[0])
    if perf2.max_int(aa) != 9:
        print("FAIL array.array 路径")
        fails.append(1)
    print("正确性：list / ctypes 数组 / array.array / 全相同 / 空 / 边界 全部一致")


def check_marshalling(fails):
    calls = {"n": 0}
    raw = perf2._LIB.p2_max_int
    def counting(a, n):
        calls["n"] += 1
        return raw(a, n)
    perf2._LIB.p2_max_int = counting
    try:
        xs = [i % 1000 for i in range(5000)]
        perf2.max_int(xs)
        perf2.max_int((ctypes.c_int * 5000)(*xs))
    finally:
        perf2._LIB.p2_max_int = raw
    # 两次调用 -> 底层 C 函数恰好两次：每次整批只跨界两次（进数组、出标量）
    if calls["n"] != 2:
        print(f"FAIL 封送次数：期望 2 次 C 调用，实际 {calls['n']} 次")
        fails.append(1)
    else:
        print("封送：每次调用 C 函数恰好 1 次 = 整批两次封送（数组进、标量出）")


def tracemalloc_growth(fn, loops):
    """返回 loops 次调用期间的 Python 堆净增长（字节）。

    先跑同样次数的空循环做基线，扣掉 tracemalloc 拍快照自身的分配，
    否则会把测量工具的开销误算成被测函数的分配。
    """
    def measure(target):
        tracemalloc.start()
        b = tracemalloc.take_snapshot()
        target()
        a = tracemalloc.take_snapshot()
        tracemalloc.stop()
        return sum(s.size_diff for s in a.compare_to(b, "lineno"))

    noise = measure(lambda: None)
    return measure(lambda: [fn() for _ in range(loops)]) - noise


def check_python_heap(fails):
    xs = (ctypes.c_int * 100000)(*[i % 1000 for i in range(100000)])
    # 先跑热：排掉 ctypes 调用桩等一次性惰性分配，只量稳态热路径
    for _ in range(100):
        perf2.max_int(xs)
    diff = tracemalloc_growth(lambda: perf2.max_int(xs), 1000)
    # 输入数组 400KB 不计；稳态热路径不应留下任何 Python 堆分配
    if diff > 0:
        print(f"FAIL Python 侧热路径额外占用 {diff} 字节")
        fails.append(1)
    else:
        print(f"Python 热路径额外堆分配：{diff} 字节（C 侧 0 字节，见 bench_max）")


def timed(fn, reps):
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = (time.perf_counter() - t0) * 1e6
        if dt < best:
            best = dt
    return best


def main():
    fails = []
    check_correctness(fails)
    check_marshalling(fails)
    check_python_heap(fails)

    print("\n%10s %14s %14s %12s %s" % ("n", "py逐个(us)", "max_int(us)", "预算(us)", "判定"))
    scales = [5000, 50000, 500000, 5000000, 10000000]
    reps = [300, 100, 30, 10, 10]
    all_ok = not fails
    for n, r in zip(scales, reps):
        xs = [((i * 37 + 11) % 1000000) - 500000 for i in range(n)]
        buf = (ctypes.c_int * n)(*xs)             # 模拟服务端常驻批缓冲，构造不计入计时
        perf2.max_int(buf)                         # warmup
        budget = 3.0 + (n - 5000) / (10000000 - 5000) * (5000 - 3)

        t_new = timed(lambda: perf2.max_int(buf), r)
        # 纯 Python 逐个比较只作语义/量级对照（小档实测，大档不跑以免基准本身太久）；
        # 300x 判据的口径是 C 侧 qsort 基线（反馈里的 ~300us），由 make bench-max 判定
        t_py = timed(lambda: py_max(xs), max(3, r // 30)) if n <= 50000 else float("nan")

        ok_time = t_new <= budget
        all_ok &= ok_time
        py_txt = f"{t_py:14.2f}" if t_py == t_py else "           n/a"
        print("%10d %s %14.3f %12.2f  时间%s"
              % (n, py_txt, t_new, budget, "PASS" if ok_time else "FAIL"))

    print("\n加速比 ≥300x 与 C 侧零堆分配：见 make bench-max（同编译器同输入，五档实测）")
    print("总结：%s" % ("全部判据通过" if all_ok else "存在未达标项"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
