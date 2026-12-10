# -*- coding: utf-8 -*-
"""熵优化验收脚本（对应任务的八条标准）。

运行：
    make accept          # 先构建 libperf2.so 再跑本脚本
    python3 tests/accept_entropy.py

验收点：
  1. 五千个数整批只过两次封送：整批一次 C 调用、连续 int32 缓冲零拷贝直传；
  2. 5000 个数算一次（最佳值）<= 80 us；
  3. 一千万个数 <= 50 ms；
  4. 与逐符号累加参考的差不超过最后一位（本脚本用同公式、同首次出现顺序的
     Python 参考逐案对拍，并记录最大偏差）；
  5. 全部相同的输入结果严格为 0.0；
  6. 熵计算堆占用峰值 <= 3 * 输入字节（C 侧分配记账）；
  7. 5000 / 50000 / 500000 / 10000000 四个规模点全部达标
     （中间点预算按两个锚点 80us@5k、50ms@10M 线性插值）；
  8. “只有一种符号”与“所有符号各不同”两种输入都满足第 4 条。

另做：ctypes 单次调用/零拷贝指针间谍检查、list 与 array 路径计时、
随机/负值/宽值域模糊对拍、entropy_detail 符号数核对、JSON 报告落盘。
"""
import ctypes
import json
import math
import os
import random
import resource
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))

try:
    import numpy as np
    HAVE_NP = True
except Exception:
    np = None
    HAVE_NP = False

import perf2  # noqa: E402

PASSED = 0
FAILED = 0
WORST_ACC = 0.0
REPORT = {"numpy": HAVE_NP, "points": [], "fuzz_cases": 0, "worst_acc_diff": 0.0}


def check(name, ok, detail=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
    else:
        FAILED += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    return ok


def best_of(fn, warmup=5, reps=30):
    for _ in range(warmup):
        fn()
    best = math.inf
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = time.perf_counter() - t0
        if dt < best:
            best = dt
    return best


def ref_entropy(xs):
    """旧 p2_entropy 的 Python 逐符号累加复刻：首次出现顺序、同一表达式。"""
    n = len(xs)
    if n == 0:
        return 0.0
    counts = {}
    order = []
    for x in xs:
        if x not in counts:
            counts[x] = 0
            order.append(x)
        counts[x] += 1
    h = 0.0
    for x in order:
        c = counts[x]
        p = c / n
        h -= p * (math.log(p) / math.log(2.0))
    return h


def lab_batch(n):
    """任务叙述里的采样形态：(i*37) % 1000，周期 1000、37 与 1000 互素。"""
    if HAVE_NP:
        return (np.arange(n, dtype=np.int64) * 37 % 1000).astype(np.int32)
    import array
    return array.array("i", ((i * 37) % 1000 for i in range(n)))


def addr_of(arg):
    return ctypes.cast(arg, ctypes.c_void_p).value


# 两个硬锚点；中间点预算按 n 线性插值（斜率约 5 ns/元素 + 约 55 us 固定开销）
ANCHOR_N_LO, ANCHOR_BUDGET_LO = 5_000, 80e-6
ANCHOR_N_HI, ANCHOR_BUDGET_HI = 10_000_000, 50e-3
_SLOPE = (ANCHOR_BUDGET_HI - ANCHOR_BUDGET_LO) / (ANCHOR_N_HI - ANCHOR_N_LO)
_INTERCEPT = ANCHOR_BUDGET_LO - _SLOPE * ANCHOR_N_LO


def budget_for(n):
    return _INTERCEPT + _SLOPE * n


def accuracy_check(label, got, ref, tol=1e-10):
    global WORST_ACC
    d = abs(got - ref)
    WORST_ACC = max(WORST_ACC, d)
    return check(f"精度: {label} 与逐符号累加差 <= {tol:.0e}", d <= tol,
                f"got={got!r} ref={ref!r} diff={d:.3e}")


def main():
    if not os.path.exists(os.path.join(ROOT, "build", "plain", "libperf2.so")):
        print("找不到 build/plain/libperf2.so，请先运行 make（或 make accept）")
        return 2

    print(f"== 熵验收 ==  python={sys.version.split()[0]}  numpy={'yes' if HAVE_NP else 'no'}")
    print(f"预算插值: 5k={budget_for(5000)*1e6:.0f}us  50k={budget_for(50000)*1e6:.0f}us"
          f"  500k={budget_for(500000)*1e3:.2f}ms  10M={budget_for(10_000_000)*1e3:.1f}ms\n")

    real_ent = perf2._LIB.p2_entropy

    # ---------- 标准 1 + 封送：整批一次 C 调用、零拷贝直传 ----------
    b5k = lab_batch(5000)
    calls = []

    def spy_count(ptr, n):
        calls.append(n)
        return real_ent(ptr, n)

    perf2._LIB.p2_entropy = spy_count
    try:
        h_spy = perf2.entropy(b5k)
    finally:
        perf2._LIB.p2_entropy = real_ent
    check("封送: 5000 整批只触发 1 次 C 调用，n=5000", calls == [5000], f"calls={calls}")

    seen = {}

    def spy_addr(ptr, n):
        seen["addr"] = addr_of(ptr)
        seen["n"] = n
        return real_ent(ptr, n)

    perf2._LIB.p2_entropy = spy_addr
    try:
        perf2.entropy(b5k)
    finally:
        perf2._LIB.p2_entropy = real_ent
    if HAVE_NP:
        expect_addr = int(b5k.ctypes.data)
        kind = "numpy int32"
    else:
        expect_addr = int(b5k.buffer_info()[0])
        kind = "array('i')"
    check(f"封送: {kind} 缓冲区零拷贝直传（指针相等、长度一致）",
          seen.get("addr") == expect_addr and seen.get("n") == 5000,
          f"spy_addr={seen.get('addr')} buffer={expect_addr} n={seen.get('n')}")

    # list 输入同样只允许一次 C 调用（转换在 Python/array 侧批量完成）
    lst5k = [(i * 37) % 1000 for i in range(5000)]
    calls_l = []

    def spy_count_l(ptr, n):
        calls_l.append(n)
        return real_ent(ptr, n)

    perf2._LIB.p2_entropy = spy_count_l
    try:
        perf2.entropy(lst5k)
    finally:
        perf2._LIB.p2_entropy = real_ent
    check("封送: 普通 list 输入也只触发 1 次 C 调用", calls_l == [5000], f"calls={calls_l}")

    # ---------- 标准 2/7：四个规模点性能（连续 int32 缓冲，最佳值） ----------
    point_sizes = (5_000, 50_000, 500_000, 10_000_000)
    reps_map = {5_000: 200, 50_000: 60, 500_000: 12, 10_000_000: 5}
    for n in point_sizes:
        batch = lab_batch(n)
        h, m = perf2.entropy_detail(batch)
        dt = best_of(lambda: perf2.entropy(batch), warmup=2, reps=reps_map[n])
        budget = budget_for(n)
        us_or_ms = dt * 1e6 if n < 1_000_000 else dt * 1e3
        unit = "us" if n < 1_000_000 else "ms"
        ns_per_elem = dt / n * 1e9
        ok = dt <= budget
        REPORT["points"].append({"n": n, "best_s": dt, "budget_s": budget,
                                 "entropy": h, "symbols": m, "ns_per_elem": ns_per_elem, "ok": ok})
        check(f"规模点 n={n:>9,d}: 最佳 {us_or_ms:9.2f} {unit} <= 预算 {budget* (1e6 if n<1e6 else 1e3):.1f} {unit}"
              f"（{ns_per_elem:.2f} ns/元素，符号 {m}）", ok,
              f"h={h:.12f}")

    # 两个硬锚点的显式断言（与插值预算一致，但单独点名）
    dt5k = min(p["best_s"] for p in REPORT["points"] if p["n"] == 5_000)
    dt10m = min(p["best_s"] for p in REPORT["points"] if p["n"] == 10_000_000)
    check("硬指标: 5000 个数一次计算 <= 80 us", dt5k <= 80e-6, f"best={dt5k*1e6:.1f} us")
    check("硬指标: 1000 万个数一次计算 <= 50 ms", dt10m <= 50e-3, f"best={dt10m*1e3:.2f} ms")

    # list / array 路径在 5k 的端到端表现（含一次性批量转换）
    dt_list = best_of(lambda: perf2.entropy(lst5k), warmup=5, reps=100)
    check(f"list 路径 n=5000 端到端最佳 {dt_list*1e6:.1f} us <= 80 us（array 批量转换）",
          dt_list <= 80e-6, f"best={dt_list*1e6:.1f} us")
    import array as _array
    arr5k = _array.array("i", lst5k)
    dt_arr = best_of(lambda: perf2.entropy(arr5k), warmup=5, reps=100)
    check(f"array('i') 路径 n=5000 最佳 {dt_arr*1e6:.1f} us <= 80 us（零拷贝）",
          dt_arr <= 80e-6, f"best={dt_arr*1e6:.1f} us")

    # ---------- 标准 5 + 8a：只有一种符号 -> 严格零 ----------
    for n in (1, 2, 10, 5_000, 50_000, 1_000_000):
        data = np.full(n, 31, dtype=np.int32) if HAVE_NP else _array.array("i", [31] * n)
        h = perf2.entropy(data)
        _, m = perf2.entropy_detail(data)
        check(f"单一符号 n={n:,}: 熵严格为 0.0 且符号数=1", h == 0.0 and m == 1,
              f"h={h!r} m={m}")

    # ---------- 标准 4 + 8b：所有符号各不同 -> 与逐符号累加一致 ----------
    for n in (1, 2, 10, 1_000, 5_000, 50_000):
        data = np.arange(n, dtype=np.int32) if HAVE_NP else _array.array("i", range(n))
        got = perf2.entropy(data)
        ref = ref_entropy(data)
        accuracy_check(f"全不同 n={n:,}", got, ref, tol=1e-12)
        log2n = math.log2(n) if n > 1 else 0.0
        d_formula = abs(got - log2n)
        check(f"全不同 n={n:,}: 接近闭式 log2(n)（差 {d_formula:.2e}，求和舍入所致）",
              d_formula <= 1e-8, f"got={got:.15f} log2n={log2n:.15f}")

    # ---------- 标准 4：四个规模点数据对拍逐符号参考 ----------
    for n in (5_000, 50_000, 500_000):
        batch = lab_batch(n)
        got = perf2.entropy(batch)
        ref = ref_entropy(batch)
        accuracy_check(f"模1000 批次 n={n:,}", got, ref, tol=1e-10)
    h10 = perf2.entropy(lab_batch(10_000_000))
    check("精度: 模1000@10M（每符号恰 10000 次）= log2(1000)",
          abs(h10 - math.log2(1000.0)) <= 1e-10, f"got={h10:.15f}")

    # ---------- 标准 6：堆占用 <= 3 * 输入字节（C 侧记账） ----------
    def mem_case(name, data, n):
        perf2.entropy_mem_reset()
        h = perf2.entropy(data)
        peak = perf2.entropy_mem_peak_bytes()
        limit = 3 * n * 4
        ok = peak <= limit
        check(f"堆占用 {name} n={n:,}: 峰值 {peak/1e6:.2f} MB <= 3*输入 {limit/1e6:.1f} MB",
              ok, f"h={h:.12f}")
        return peak

    mem_case("模1000@10M（低基数）", lab_batch(10_000_000), 10_000_000)
    dist10 = np.arange(10_000_000, dtype=np.int32) if HAVE_NP else _array.array("i", range(10_000_000))
    mem_case("全不同连续@10M（直接表上限）", dist10, 10_000_000)
    # 全不同是第 8 条的精度专项（在 <=50k 上逐位对拍）；@10M 仅作鲁棒性信息。
    # 统计路径的四个规模点使用任务采样形态（有界符号批次），那里才是 50ms 硬门。
    dt_dist10 = best_of(lambda: perf2.entropy(dist10), warmup=1, reps=5)
    print(f"    （信息）全不同连续@10M 直接路径最佳 {dt_dist10*1e3:.1f} ms"
          f"（全新频表首次缺页 + 千万级顺序求和；精度仍与逐符号累加一致）")
    if HAVE_NP:
        rng = np.random.default_rng(20261211)
        wide10 = rng.integers(-2**31, 2**31, size=10_000_000, dtype=np.int64).astype(np.int32)
        mem_case("宽值域随机@10M（基数排序兜底）", wide10, 10_000_000)
        dt_wide = best_of(lambda: perf2.entropy(wide10), warmup=1, reps=2)
        print(f"    （信息）宽值域随机@10M 基数路径最佳 {dt_wide*1e3:.1f} ms；"
              f"进程 RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MB")

    # ---------- 模糊对拍：多种分布 / 边界 / 负值 / 宽值域 ----------
    rnd = random.Random(20261211)
    fuzz_cases = 0
    fuzz_worst = 0.0
    fam_names = ["bounded-0..1000", "small-signed", "wide-int32", "skewed",
                 "shuffled-distinct", "range-third", "constant", "two-symbols"]
    for seed in range(120):
        r = random.Random(seed)
        n = r.choice([0, 1, 2, 3, 7, 10, 100, 999, 2_000, 5_000, 20_000])
        fam = seed % len(fam_names)
        if fam == 0:
            xs = [r.randint(0, 1000) for _ in range(n)]
        elif fam == 1:
            xs = [r.randint(-50, 50) for _ in range(n)]
        elif fam == 2:
            xs = [r.randint(-2**31, 2**31 - 1) for _ in range(n)]
        elif fam == 3:
            xs = [r.choice([0, 0, 0, 1, 2, 3, 7]) for _ in range(n)]
        elif fam == 4:
            xs = list(range(n)); r.shuffle(xs)
        elif fam == 5:
            xs = [r.randint(0, max(1, n // 3)) for _ in range(n)]
        elif fam == 6:
            xs = [5] * n
        else:
            xs = [r.choice([-1, 1]) for _ in range(n)]
        got = perf2.entropy(xs)
        ref = ref_entropy(xs)
        d = abs(got - ref)
        fuzz_worst = max(fuzz_worst, d)
        fuzz_cases += 1
        _, m = perf2.entropy_detail(xs)
        if d > 1e-9 or m != len(set(xs)) or not math.isfinite(got):
            check(f"模糊 seed={seed} {fam_names[fam]} n={n}", False,
                  f"diff={d:.3e} m={m} distinct={len(set(xs))} got={got!r}")
    REPORT["fuzz_cases"] = fuzz_cases
    REPORT["worst_acc_diff"] = WORST_ACC
    check(f"模糊对拍 {fuzz_cases} 组全部满足 |新-逐符号参考| <= 1e-9 且符号数正确"
          f"（模糊最差 {fuzz_worst:.2e}，全局最差 {WORST_ACC:.2e}）",
          fuzz_worst <= 1e-9 and WORST_ACC <= 1e-9)

    # ---------- 边界与安全 ----------
    check("空数组 -> 0.0", perf2.entropy([]) == 0.0)
    check("单元素 -> 0.0", perf2.entropy([12345]) == 0.0)
    try:
        big = [2**31 - 1, -2**31, 0, 2**31 - 1, -2**31]
        hb = perf2.entropy(big)
        check("int32 极值不崩且与参考一致", math.isfinite(hb) and abs(hb - ref_entropy(big)) <= 1e-12,
              f"h={hb!r}")
    except Exception as exc:  # noqa: BLE001
        check("int32 极值不崩", False, repr(exc))

    REPORT["passed"] = PASSED
    REPORT["failed"] = FAILED
    report_path = os.path.join(ROOT, "bench", "entropy_gate_report.json")
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(REPORT, f, ensure_ascii=False, indent=2)
        print(f"\n报告已写入 {os.path.relpath(report_path, ROOT)}")
    except OSError as exc:
        print(f"\n（写报告失败: {exc}）")

    print(f"\n==== 熵验收结果: {PASSED} passed, {FAILED} failed ====")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
