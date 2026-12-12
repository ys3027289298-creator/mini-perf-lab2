# -*- coding: utf-8 -*-
"""p2_stratified_sample 的 Python/ctypes 侧五项验收。

与 tests/test_stratified.c 同一套硬指标：
  1. 每层抽到的比例与该层占比之差 <= 1 个百分点（多种层结构 x 多种子）
  2. 样本总数 == 请求的个数
  3. 层数不变（k >= 层数时每个输入层都出现，且无输入之外的值）
  4. 同一个种子两次结果逐项相同
  5. 抽 1000 个的 C 侧单次调用中位数 <= 220 微秒（常驻缓冲，只计 FFI 调用）

运行：python3 tests/test_stratified.py   （退出码 0 = 全部通过）
"""
import array
import ctypes
import os
import statistics
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

_passed = 0
_failed = 0


def check(name, ok, detail=""):
    global _passed, _failed
    _passed += 1 if ok else 0
    _failed += 0 if ok else 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))


def layer_order(keys):
    """按首次出现顺序返回层标签。"""
    order = []
    seen = set()
    for v in keys:
        if v not in seen:
            seen.add(v)
            order.append(v)
    return order


def audit(keys, k, seed, tol=0.01, require_cover=True):
    """返回 (ok, 最大偏差 pp, 结果列表)。"""
    n = len(keys)
    order = layer_order(keys)
    m = len(order)
    pop = Counter(keys)
    s = perf2.stratified_sample(keys, k, seed)
    ok = True
    if len(s) != k:
        print(f"  len={len(s)} != k={k}")
        ok = False
    cnt = Counter(s)
    worst = 0.0
    for g, lab in enumerate(order):
        share_s = cnt.get(lab, 0) / max(len(s), 1)
        share_p = pop[lab] / n
        dev_pp = abs(share_s - share_p) * 100.0
        worst = max(worst, dev_pp)
        if dev_pp > tol * 100 + 1e-9:
            print(f"  层 {lab}: 样本 {share_s*100:.3f}% vs 总体 {share_p*100:.3f}% "
                  f"偏差 {dev_pp:.3f} pp")
            ok = False
        if require_cover and k >= m and cnt.get(lab, 0) == 0:
            print(f"  层 {lab} 未被抽中")
            ok = False
    if any(v not in pop for v in s):
        print("  样本含输入之外的值")
        ok = False
    return ok, worst, s


def main():
    seeds = [0, 1, 2, 3, 42, 123, 9999, 0xDEADBEEF]
    # (名称, 各层人数)；层键用 0..m-1
    cases = [
        ("题面 30/70 n=1000", [300, 700]),
        ("30/70 n=10000", [3000, 7000]),
        ("键值 1/2 的 30/70", None),  # 单独构造
        ("15/85", [1500, 8500]),
        ("20/30/50", [2000, 3000, 5000]),
        ("10 层均分", [1000] * 10),
        ("四个层含三个单元素", [1, 1, 1, 9997]),
        ("极偏 100/9900", [100, 9900]),
        ("单层", [5000]),
        ("k>n 有放回", [30, 70]),
    ]

    print("== 1/2/3：层结构 x 8 种子 ==")
    ok_all = True
    worst_all = 0.0
    for name, parts in cases:
        if name == "键值 1/2 的 30/70":
            keys = [1] * 3000 + [2] * 7000
        else:
            keys = [g for g, c in enumerate(parts) for _ in range(c)]
        k = 1000
        w = 0.0
        for seed in seeds:
            ok, ww, _ = audit(keys, k, seed)
            ok_all &= ok
            w = max(w, ww)
        print(f"  {name:22s} 8 种子最大偏差 {w:.3f} pp")
        worst_all = max(worst_all, w)
    check("每个层占比偏差 <= 1pp，且总数=k、层数不变（8 种子）", ok_all,
          f"最大 {worst_all:.3f} pp")

    # 题面场景的直观打印：各种子第一层都应在 30% 附近（配额精确时恒为 300）。
    print("\n== 换种子：第一层（占 30%）计数 ==")
    keys3070 = [0] * 3000 + [1] * 7000
    first_counts = []
    for seed in range(12):
        s = perf2.stratified_sample(keys3070, 1000, seed)
        c0 = Counter(s)[0]
        first_counts.append(c0)
        print(f"  seed={seed:2d} 第一层 {c0:4d} ({c0/10:.1f}%)")
    check("换种子不再出现七成落第一层（全部 == 300）",
          all(c == 300 for c in first_counts),
          f"计数集合 {sorted(set(first_counts))}")

    print("\n== 4：同一种子两次结果逐项相同 ==")
    same = True
    for seed in seeds + [7, 123456]:
        a = perf2.stratified_sample(keys3070, 1000, seed)
        b = perf2.stratified_sample(keys3070, 1000, seed)
        if a != b:
            same = False
            print(f"  seed={seed} 两次结果不同")
    # 直接走 ctypes 的同一缓冲路径也核一遍
    buf = array.array("i", keys3070)
    ptr = (ctypes.c_int * len(buf)).from_buffer(buf)
    out = array.array("i", [0]) * 1000
    optr = (ctypes.c_int * 1000).from_buffer(out)
    fn = perf2._LIB.p2_stratified_sample
    fn(ptr, len(buf), optr, 1000, 31337)
    r1 = out[:].tolist()
    fn(ptr, len(buf), optr, 1000, 31337)
    r2 = out[:].tolist()
    same &= r1 == r2
    check("同一种子两次调用逐项相同（含 ctypes 直调）", same)

    print("\n== 3 补：层数不变的显式覆盖检查 ==")
    covered = True
    for name, parts in cases[:-1]:  # 去掉 k>n 也无妨，统一 k=1000
        if name == "键值 1/2 的 30/70":
            keys = [1] * 3000 + [2] * 7000
        else:
            keys = [g for g, c in enumerate(parts) for _ in range(c)]
        s = perf2.stratified_sample(keys, 1000, 5)
        if len(set(s)) != len(layer_order(keys)):
            covered = False
            print(f"  {name}: 覆盖 {len(set(s))} != {len(layer_order(keys))}")
    check("所有层都在样本中出现且无新层", covered)

    print("\n== 5：性能 k=1000，C 侧中位数 <= 220 us ==")
    ok_perf = True
    for n, L, gate in ((1000, 2, True), (10000, 2, True),
                      (100000, 2, True), (100000, 1000, True),
                      (1000000, 4, False)):
        first = n * 3 // 10
        if L == 2:
            keys = [0] * first + [1] * (n - first)
        else:
            keys = [i % L for i in range(n)]
        inptr, nn, _keep = perf2._i32_buffer(keys)
        outb = array.array("i", [0]) * 1000
        outp = (ctypes.c_int * 1000).from_buffer(outb)
        for _ in range(10):
            fn(inptr, nn, outp, 1000, 0)
        ts = []
        for r in range(31):
            t0 = time.perf_counter()
            fn(inptr, nn, outp, 1000, r + 1)
            ts.append((time.perf_counter() - t0) * 1e6)
        med = statistics.median(ts)
        # 端到端（含 list->array 封送）单独记录
        te = []
        for r in range(11):
            t0 = time.perf_counter()
            perf2.stratified_sample(keys, 1000, r + 1)
            te.append((time.perf_counter() - t0) * 1e6)
        tag = "PASS" if med <= 220 else ("FAIL" if gate else "记录")
        print(f"  n={n:<8d} L={L:<5d} C 中位 {med:8.1f} us   e2e 中位 "
              f"{statistics.median(te):9.1f} us   {tag}")
        if gate and med > 220:
            ok_perf = False
    check("抽 1000 个 C 侧调用 <= 220us（n<=1e5）", ok_perf)

    print(f"\n{_passed} passed, {_failed} failed（固定用例最大偏差 {worst_all:.3f} pp）")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
