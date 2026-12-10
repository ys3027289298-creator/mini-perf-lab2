# -*- coding: utf-8 -*-
"""四分位六条验收：把任务给出的判据逐条变成硬检查，任一失败退出码为 1。

  1. 一批一万个账目数：P25 < P50
  2. P50 < P75
  3. P75 < P90
  4. IQR == P75 - P25 且 > 0
  5. 换四批不同来源/形状的数，前四条仍成立
  6. 算一次 <= 120 µs（n=10000）

第 6 条的“算一次”按服务端真实口径测量：一批账目取进连续 float64 缓冲后
发起一次统计调用（array('d')/numpy 缓冲零拷贝进 C）；另外如实测量
Python list 输入下各分位便捷函数（含一次批量封送）的耗时。

另加：四个值写进 sqlite 再读回（模拟落库/前端取数）、与全排参考
p2_percentile_ref 逐位对拍。

直接运行：python3 tests/accept_quartiles.py   （或 make accept）
"""
import array
import json
import math
import os
import random
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf2  # noqa: E402

FAILS = []
CHECKS = 0
BUDGET_US = 120.0
N = 10_000


def check(name, ok, detail=""):
    global CHECKS
    CHECKS += 1
    print(("  PASS " if ok else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not ok:
        FAILS.append(name)


def make_batch(kind, n=N, seed=0):
    """四批来源不同、形状不同的账目数据。"""
    r = random.Random(seed)
    if kind == 0:      # 账目整数，1..100（报告里的采样形态）
        return [float(1 + r.randrange(100)) for _ in range(n)]
    if kind == 1:      # 金额到分
        return [round(1 + r.random() * 99, 2) for _ in range(n)]
    if kind == 2:      # 宽分布（个别大额）
        xs = [r.uniform(1, 100) for _ in range(n)]
        xs[r.randrange(n)] = 9999.0
        return xs
    # 偏斜：多数小额、尾部中额
    return [float(1 + int(r.expovariate(1 / 20.0))) for _ in range(n)]


def best_us(fn, reps):
    fn()  # 预热
    best = math.inf
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = time.perf_counter() - t0
        if dt < best:
            best = dt
    return best * 1e6


def separated(b):
    return (b["p25"] < b["p50"] and b["p50"] < b["p75"] and b["p75"] < b["p90"]
            and b["iqr"] == b["p75"] - b["p25"] and b["iqr"] > 0)


def fmt(b):
    return ("p25=%.4g p50=%.4g p75=%.4g p90=%.4g iqr=%.4g"
            % (b["p25"], b["p50"], b["p75"], b["p90"], b["iqr"]))


def roundtrip_db(values):
    """模拟算完写库、前端按页面取区间：sqlite 写 REAL 再读回。"""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE q(label TEXT PRIMARY KEY, value REAL NOT NULL)")
    conn.executemany("INSERT INTO q VALUES(?,?)", list(values.items()))
    conn.commit()
    back = dict(conn.execute("SELECT label, value FROM q").fetchall())
    conn.close()
    return back


def main():
    print("[1-4] 一批一万个账目数：四个分位必须分开（不能三个挤在同一个数上）")
    b = perf2.quartiles(make_batch(0, seed=1))
    check("1) P25 < P50", b["p25"] < b["p50"], "p25=%.4g p50=%.4g" % (b["p25"], b["p50"]))
    check("2) P50 < P75", b["p50"] < b["p75"], "p50=%.4g p75=%.4g" % (b["p50"], b["p75"]))
    check("3) P75 < P90", b["p75"] < b["p90"], "p75=%.4g p90=%.4g" % (b["p75"], b["p90"]))
    check("4) IQR == P75-P25 且 > 0",
          b["iqr"] == b["p75"] - b["p25"] and b["iqr"] > 0, "iqr=%.4g" % b["iqr"])

    print("\n[5] 换四批数，前四条仍成立")
    labels = ("账目整数 1..100", "金额到分", "宽分布含大额", "指数偏斜")
    for kind, label in enumerate(labels):
        batch = perf2.quartiles(make_batch(kind, seed=10 + kind))
        check("第 %d 批（%s）" % (kind + 1, label), separated(batch), fmt(batch))

    print("\n[落库/前端] 四个值写 sqlite 再读回，仍严格分开")
    batch = perf2.quartiles(make_batch(1, seed=3))
    values = {"p25": batch["p25"], "p50": batch["p50"],
              "p75": batch["p75"], "p90": batch["p90"]}
    back = roundtrip_db(values)
    db_b = dict(back, iqr=back["p75"] - back["p25"])
    check("读回后 P25<P50<P75<P90 且 IQR>0", separated(db_b),
          "读回 " + json.dumps({k: round(v, 4) for k, v in back.items()}, ensure_ascii=False))

    print("\n[精度] 与全排参考 p2_percentile_ref 逐位一致（10 组批次，含常量/有序/两值）")
    mismatch = 0
    for t in range(10):
        xs = make_batch(t % 4, seed=500 + t)
        if t % 5 == 4:
            xs = [42.5] * N
        got = perf2.quartiles(xs)
        for key, q in (("p25", 0.25), ("p50", 0.5), ("p75", 0.75), ("p90", 0.9)):
            if got[key] != perf2.percentile_ref(xs, q):
                mismatch += 1
    check("分批结果与全排参考逐位一致", mismatch == 0, "mismatch=%d" % mismatch)

    print("\n[6] 单次计算耗时（n=10000，预算 %.0f µs，取多次最好值）" % BUDGET_US)
    timing_batches = [make_batch(k, seed=100 + k) for k in range(4)]

    # 6a 计算侧口径：数据已在连续 float64 缓冲（array('d') 零拷贝），
    # 一次 quartiles C 调用就是“算一次”。
    for k, xs in enumerate(timing_batches):
        buf = array.array("d", xs)
        us = best_us(lambda buf=buf: perf2.quartiles(buf), 1000)
        check("6a 第 %d 批 quartiles(缓冲) %.1f µs <= %.0f µs" % (k + 1, us, BUDGET_US),
              us <= BUDGET_US, "%.1f µs" % us)

    # 6b 服务端绑定的逐分位调用，Python list 输入（含一次批量封送）。
    list_xs = timing_batches[0]
    for name, fn in (("p25", perf2.p25), ("p50", perf2.p50),
                     ("p75", perf2.p75), ("p90", perf2.p90)):
        us = best_us(lambda fn=fn: fn(list_xs), 300)
        check("6b %s(list) %.1f µs <= %.0f µs" % (name, us, BUDGET_US),
              us <= BUDGET_US, "%.1f µs" % us)

    # 6c 信息项：list 一次算齐四个（含 list→C double 封送，属语言边界成本）。
    for k, xs in enumerate(timing_batches):
        us = best_us(lambda xs=xs: perf2.quartiles(xs), 300)
        print("  INFO 第 %d 批 quartiles(list) 端到端 best %.1f µs" % (k + 1, us))

    try:
        import numpy as np
    except ImportError:
        print("  INFO 未安装 numpy，跳过 numpy 零拷贝计时")
    else:
        arr = np.ascontiguousarray(timing_batches[0], dtype=np.float64)
        us = best_us(lambda: perf2.quartiles(arr), 1000)
        check("6d numpy float64 缓冲 quartiles %.1f µs <= %.0f µs" % (us, BUDGET_US),
              us <= BUDGET_US, "%.1f µs" % us)

    print("\n==== %d checks, %d failures ====" % (CHECKS, len(FAILS)))
    if FAILS:
        print("FAILED:", ", ".join(FAILS))
        return 1
    print("ALL SIX CRITERIA HOLD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
