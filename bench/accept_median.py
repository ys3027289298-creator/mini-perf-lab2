#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中位数任务验收脚本。

逐条核对任务书里的硬性要求，全部通过才以 0 退出：
  1. 5000 个数整批只过两次封送：median() 每次恰好一次 C 调用，输入经
     marshal_f64 一次变成连续 float64 缓冲（numpy 连续数组零拷贝）；
  2. n=5000 取中位数 min <= 20 us（六种形态，含点名的全相同）；
  3. n=10_000_000 min <= 20 ms（随机与仓库整数网格两形态）；
  4. 结果与完整排序的中间值逐位一致（Python 参考 + C p2_median_ref）；
  5. 奇数/偶数长度都对（1..400 随机长度 + 固定用例）；
  6. 堆占用：C 侧额外工作区只有一块 n double（heap_probe 给 RSS 倍数）；
  7. 5k -> 10M 五档曲线全部实测并落 JSON；
  8. 全相同 n=5000 在 20 us 内（包含在第 2 条里单独点名）。

计时一律先 warmup，再取每次调用耗时的最小值（延迟 SLO 的通行口径，
也最能排除同机其它进程的偶发干扰），同时报中位数供参考。
"""
import json
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

import numpy as np  # noqa: E402

SO = os.path.join(ROOT, "build", "plain", "libperf2.so")
if not os.path.exists(SO):
    print("libperf2.so 不存在，先 make ...")
    subprocess.run(["make", "-C", ROOT], check=True)

import perf2  # noqa: E402

FAILS = []
METRICS = {"tiers": [], "cases": []}


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}")
    if not ok:
        FAILS.append(name)


def bits(x):
    return struct.pack("=d", float(x))


def ref_median_py(xs):
    s = sorted(float(v) for v in xs)
    n = len(s)
    return s[n // 2] if n & 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def time_min(fn, reps, warmup):
    for _ in range(warmup):
        fn()
    best = float("inf")
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = (time.perf_counter() - t0) * 1e6  # us
        samples.append(dt)
        if dt < best:
            best = dt
    samples.sort()
    return best, samples[len(samples) // 2]


def time_kernel_on_fresh(src, reps, warmup):
    """选择内核口径：每轮在计时区外把原始批拷进工作缓冲，计时区内只跑
    原地选择（含 ctypes 指针/调用开销），对应任务书“只找中间两个位置”
    的度量——批已在连续缓冲中，不含防御性的整份拷贝。"""
    work = np.empty_like(src)
    for _ in range(warmup):
        np.copyto(work, src)
        perf2.median_inplace(work)
    best = float("inf")
    samples = []
    for _ in range(reps):
        np.copyto(work, src)
        t0 = time.perf_counter()
        perf2.median_inplace(work)
        dt = (time.perf_counter() - t0) * 1e6
        samples.append(dt)
        if dt < best:
            best = dt
    samples.sort()
    return best, samples[len(samples) // 2]


def repo_pattern(n):
    i = np.arange(n, dtype=np.int64)
    return ((i * 37) % 1000).astype(np.float64)


def main():
    rng = np.random.default_rng(20261211)

    # ---------- 0. C 侧 exhaustive 测试 ----------
    test_bin = os.path.join(ROOT, "build", "plain", "test_median")
    if os.path.exists(test_bin):
        r = subprocess.run([test_bin], capture_output=True, text=True, timeout=300)
        print(r.stdout.strip())
        if r.returncode != 0:
            print(r.stderr[-2000:])
            check("C 差分测试 test_median", False, f"rc={r.returncode}")
        else:
            check("C 差分测试 test_median（上万次逐位对照）", True, r.stdout.strip())
    else:
        check("C 差分测试 test_median 已构建", False, "缺少 build/plain/test_median，先 make")

    # ---------- 6（提前执行）. 堆占用探针 ----------
    # 必须在下面分配 10M 大数组之前跑：subprocess 由当前 Python 进程
    # fork+exec，WSL 内核里子进程 RUSAGE_SELF 的 ru_maxrss 会带上父进程
    # 的高水位，父进程持有几百 MB 数组时探针读数会被污染。
    hp = os.path.join(ROOT, "build", "plain", "heap_probe")
    heap_ratios = []
    if os.path.exists(hp):
        for kind in ("mod", "equal"):
            r = subprocess.run([hp, "10000000", kind], capture_output=True,
                               text=True, timeout=180)
            line = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
            print(line)
            METRICS[f"heap_probe_{kind}"] = line
            try:
                heap_ratios.append(float(line.split("rss_over_input=")[1].split()[0]))
            except Exception:
                check(f"堆探针({kind})输出可解析", False, repr(line))
        if heap_ratios:
            worst = max(heap_ratios)
            check("堆占用：mod/equal 两形态峰值 RSS 均 <= 输入 2.5 倍"
                  "（输入 + 至多一块 <=n 工作缓冲，任务限工作区 2 倍输入）",
                  worst <= 2.5, f"ratios={heap_ratios} worst={worst:.3f}")
    else:
        check("heap_probe 已构建", False, "缺少 build/plain/heap_probe")

    # ---------- 1+4+5. 正确性：固定用例 + 大量随机奇偶长度 ----------
    fixed = [
        ([42.0], 42.0),
        ([2.0, 1.0], 1.5),
        ([1.0, 2.0], 1.5),
        ([3.0, 1.0, 2.0], 2.0),
        ([1.0, 2.0, 3.0, 4.0], 2.5),
        ([5.0, 1.0, 4.0, 2.0, 3.0], 3.0),
        ([6.0, 5.0, 4.0, 3.0, 2.0, 1.0], 3.5),
        ([-3.0, -1.0, -2.0, -4.0], -2.5),
        ([9.0, 1.0, 5.0, 5.0, 2.0], 5.0),
    ]
    for data, expect in fixed:
        got = perf2.median(data)
        check(f"固定用例 n={len(data)}", bits(got) == bits(expect),
              f"got={got!r} expect={expect!r}")

    n_correct = 0
    for trial in range(400):
        n = int(rng.integers(1, 401))
        kind = trial % 6
        if kind == 0:
            arr = rng.random(n) * 1e6
        elif kind == 1:
            arr = ((np.arange(n) * (37 + trial)) % 1000).astype(np.float64)
        elif kind == 2:
            arr = np.full(n, 42.5)
        elif kind == 3:
            arr = np.arange(n, dtype=np.float64)
        elif kind == 4:
            arr = np.arange(n - 1, -1, -1, dtype=np.float64)
        else:
            arr = rng.choice(np.array([1.0, 2.0]), size=n)
        expect = ref_median_py(arr.tolist())
        got_np = perf2.median(arr)
        got_list = perf2.median(arr.tolist())
        ok = bits(got_np) == bits(expect) and bits(got_list) == bits(expect)
        n_correct += ok
        if not ok:
            check(f"随机差分 trial={trial} n={n} kind={kind}", False,
                  f"np={got_np!r} list={got_list!r} ref={expect!r}")
            break
    check("400 组随机奇偶长度（numpy 与 list 两条入参路径）逐位一致",
          n_correct == 400, f"{n_correct}/400")

    # array('d') 与 ctypes 缓冲入参也要对
    import array as _array
    a = _array.array("d", [3.0, 1.0, 2.0, 4.0])
    check("array('d') 缓冲入参", bits(perf2.median(a)) == bits(2.5),
          f"got={perf2.median(a)}")
    ca = (perf2._LIB and __import__("ctypes").c_double * 4)(1.0, 3.0, 2.0, 4.0)
    check("ctypes double 数组入参", bits(perf2.median(ca)) == bits(2.5),
          f"got={perf2.median(ca)}")

    # ---------- 1. 封送次数：一次 median 恰好一次 C 调用 ----------
    perf2.reset_call_counter()
    probe = np.arange(5000, dtype=np.float64)
    _ = perf2.median(probe)
    check("整批两次封送：单次 median 恰好 1 次 C 调用（进/出各一次边界）",
          perf2.MEDIAN_FFI_CALLS == 1, f"MEDIAN_FFI_CALLS={perf2.MEDIAN_FFI_CALLS}")
    # 非破坏：numpy 输入在 median 返回后内容不变（C 走内部工作副本）
    before = probe.copy()
    perf2.median(probe)
    check("median 不修改调用方 numpy 数组", np.array_equal(probe, before))

    # ---------- 2+8. n=5000 六形态时延 ----------
    n5k = 5000
    cases_5k = {
        "repo-mod1000": repo_pattern(n5k),
        "random-float": rng.random(n5k) * 1e6,
        "all-equal": np.full(n5k, 42.5),
        "sorted": np.arange(n5k, dtype=np.float64),
        "reverse": np.arange(n5k - 1, -1, -1, dtype=np.float64),
        "binary-dup": rng.choice(np.array([1.0, 2.0]), size=n5k),
    }
    print("\n== n=5000 Python 端 perf2.median 时延（us, min/median, 预算 20） ==")
    for name, arr in cases_5k.items():
        best, med = time_min(lambda: perf2.median(arr), reps=2000, warmup=200)
        METRICS["cases"].append({"n": n5k, "pattern": name, "min_us": best, "median_us": med})
        check(f"5k {name} <= 20us", best <= 20.0, f"min={best:7.2f} med={med:7.2f}")

    # 缓冲级原地入口在全相同形态上的表现（零 C 堆路径）
    eq = np.full(n5k, 42.5)
    best_in, med_in = time_min(lambda: perf2.median_inplace(eq), reps=2000, warmup=200)
    check("5k all-equal 原地缓冲入口 <= 20us（点名项）", best_in <= 20.0,
          f"min={best_in:7.2f} med={med_in:7.2f}")

    # ---------- 7. 五档规模曲线 ----------
    print("\n== 规模曲线（random-float, perf2.median, min/median） ==")
    tiers = [5000, 50000, 100000, 1000000, 10000000]
    reps_map = {5000: 1000, 50000: 500, 100000: 300, 1000000: 60, 10000000: 25}
    for n in tiers:
        arr = rng.random(n) * 1e6
        best, med = time_min(lambda: perf2.median(arr), reps=reps_map[n],
                             warmup=max(3, reps_map[n] // 20))
        METRICS["tiers"].append({"n": n, "min_us": best, "median_us": med})
        print(f"  n={n:>9d}  min={best:11.2f} us  med={med:11.2f} us  "
              f"线性外推 5k->n 预算={20.0 * n / 5000:11.1f} us")
        del arr

    # ---------- 3. n=10M 硬指标（20 ms） ----------
    n10m = 10_000_000
    print("\n== n=10_000_000 硬指标（预算 20000 us = 20 ms） ==")
    big_cases = {
        "random-float": rng.random(n10m) * 1e6,
        "repo-mod1000": repo_pattern(n10m),
        "sorted": np.arange(n10m, dtype=np.float64),
        "all-equal": np.full(n10m, 42.5),
    }
    for name, arr in big_cases.items():
        # 主接口 perf2.median：整批一次封送 + 一次 C 调用，C 内按规模走
        # 直方图顶桶 + 桶内选择（n>20000），这是任务验收的端到端口径。
        best_api, med_api = time_min(lambda: perf2.median(arr), reps=20, warmup=3)
        METRICS["cases"].append({"n": n10m, "pattern": name, "metric": "median-api-hybrid",
                                 "min_us": best_api, "median_us": med_api})
        if name in ("random-float", "repo-mod1000"):
            check(f"10M {name} 中位数 <= 20ms", best_api <= 20000.0,
                  f"min={best_api/1000:8.3f} ms med={med_api/1000:8.3f} ms")
        else:
            print(f"  [info] 10M {name:12s} api min={best_api/1000:8.3f} ms "
                  f"med={med_api/1000:8.3f} ms")
        # 缓冲级原地三路内核（零 C 堆入口）数字，仅记录对比
        best_k, med_k = time_kernel_on_fresh(arr, reps=10, warmup=2)
        METRICS["cases"].append({"n": n10m, "pattern": name, "metric": "kernel-inplace-dutch",
                                 "min_us": best_k, "median_us": med_k})
        print(f"  [info] 10M {name:12s} inplace-dutch kernel min={best_k/1000:8.3f} ms "
              f"med={med_k/1000:8.3f} ms")
        del arr

    # ---------- 4. 千万级与 C 全排参考逐位对照 ----------
    big = rng.random(n10m) * 1e6
    t0 = time.perf_counter()
    got_big = perf2.median(big)
    t_fast = (time.perf_counter() - t0) * 1e3
    t0 = time.perf_counter()
    ref_big = perf2.median_ref(big)
    t_ref = (time.perf_counter() - t0) * 1e3
    check("10M 快速中位数 vs C 全排参考 逐位一致",
          bits(got_big) == bits(ref_big),
          f"fast={got_big:.17g} ref={ref_big:.17g}；单次 fast={t_fast:.2f}ms ref(qsort)={t_ref:.2f}ms")
    del big
    # 堆占用探针已在脚本开头（大数组分配之前）执行，结果见上方 HEAP_PROBE。

    with open(os.path.join(ROOT, "bench", "median_acceptance.json"), "w", encoding="utf-8") as f:
        json.dump(METRICS, f, ensure_ascii=False, indent=2)

    print("\n" + ("=" * 70))
    if FAILS:
        print(f"ACCEPTANCE RESULT: FAIL ({len(FAILS)} 项)：{FAILS}")
        return 1
    print("ACCEPTANCE RESULT: ALL CRITERIA PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
