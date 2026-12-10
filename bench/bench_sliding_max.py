#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""滑动窗口最大值验收基准（mini-perf-lab2 · rolling-max 专题）。

对应题面五条：
  1. 每个输出 == 对应半开窗口 [i, i+w) 的最大；
  2. 输出个数 == n - w + 1；
  3. w == 1 与原序列相同（由 tests/accept_sliding_max.py 与 C 测试覆盖）；
  4. w=32..1024 每一档前三条成立（本脚本做 993 档全量计时 + 三序列全量正确性）；
  5. n=5000 监控序列上 C 内核算一遍中位 <= 80 us（全 993 档逐档判 ok）。

结果落 sqlite（bench/rolling_max.db）：
  rm_timing  —— 每个计时点的 C 内核 / list 端到端 / array 常驻耗时与 ok；
  rm_batch / rm_value —— 头条批次（n=5000, w=32/1024）的每个窗口最大值，
                         对应“算完写进数据库的统计表”，供 bench/report_max.py 取数。

用法：
  python3 bench/bench_sliding_max.py
退出码 0 = 五条全部达标。
"""
import array
import ctypes
import json
import os
import random
import sqlite3
import subprocess
import sys
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
import perf2  # noqa: E402

DB_PATH = os.path.join(HERE, "rolling_max.db")
BUDGET_US = 80.0
N_ANCHOR = 5000
W_LO, W_HI = 32, 1024
ANCHOR_WS = (32, 33, 64, 128, 256, 512, 1000, 1024)
SCALES = (1024, 2048, 5000, 10000, 50000)


# ---------------- 数据与参照 ----------------

def canonical(n):
    return [float((i * 37) % 1000) for i in range(n)]


def py_rolling_max(xs, w):
    q = deque()
    out = []
    for i, x in enumerate(xs):
        while q and xs[q[-1]] <= x:
            q.pop()
        q.append(i)
        if i >= w and q[0] <= i - w:
            q.popleft()
        if i >= w - 1:
            out.append(xs[q[0]])
    return out


# ---------------- 计时 ----------------

def stats(fn, reps):
    fn()
    s = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        s.append((time.perf_counter() - t0) * 1e6)
    s.sort()
    return dict(min=s[0], med=s[len(s) // 2], p95=s[int(len(s) * 0.95)])


def c_kernel_timing(n, w, reps):
    data = array.array("d", (float((i * 37) % 1000) for i in range(n)))
    m = n - w + 1
    out = array.array("d", [0.0]) * m
    iv = (ctypes.c_double * n).from_buffer(data)
    ov = (ctypes.c_double * m).from_buffer(out)
    fn = perf2._LIB.p2_sliding_max
    return stats(lambda: fn(iv, n, w, ov), reps)


def e2e_list_timing(xs, w, reps):
    return stats(lambda: perf2.sliding_max(xs, w), reps)


def e2e_array_timing(xs, w, reps):
    buf = array.array("d", xs)
    return stats(lambda: perf2.sliding_max(buf, w), reps)


# ---------------- 数据库 ----------------

def init_db(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS rm_timing(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL DEFAULT (datetime('now')),
            stage TEXT NOT NULL,
            tag TEXT,
            n INTEGER NOT NULL,
            w INTEGER,
            reps INTEGER NOT NULL,
            c_min_us REAL, c_med_us REAL, c_p95_us REAL,
            e2e_list_min_us REAL, e2e_list_med_us REAL,
            e2e_array_med_us REAL,
            budget_us REAL,
            mismatch INTEGER NOT NULL DEFAULT 0,
            ok INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS rm_batch(
            batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL DEFAULT (datetime('now')),
            n INTEGER NOT NULL, w INTEGER NOT NULL,
            source TEXT NOT NULL, note TEXT);
        CREATE TABLE IF NOT EXISTS rm_value(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL,
            idx INTEGER NOT NULL,
            value REAL NOT NULL,
            UNIQUE(batch_id, idx));
        """)


def insert_timing(conn, **r):
    conn.execute(
        "INSERT INTO rm_timing(stage,tag,n,w,reps,c_min_us,c_med_us,c_p95_us,"
        "e2e_list_min_us,e2e_list_med_us,e2e_array_med_us,budget_us,mismatch,ok)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (r["stage"], r.get("tag"), r["n"], r.get("w"), r["reps"],
         r.get("c_min"), r.get("c_med"), r.get("c_p95"),
         r.get("e_min"), r.get("e_med"), r.get("a_med"),
         r.get("budget"), r.get("mismatch", 0), int(r["ok"])))


def persist_batch(conn, n, w, values, source, note):
    cur = conn.execute("INSERT INTO rm_batch(n,w,source,note) VALUES(?,?,?,?)",
                       (n, w, source, note))
    bid = cur.lastrowid
    conn.executemany("INSERT INTO rm_value(batch_id,idx,value) VALUES(?,?,?)",
                     [(bid, i, v) for i, v in enumerate(values)])
    return bid


# ---------------- 主流程 ----------------

def main():
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    all_ok = True
    summary_rows = []

    def record(**r):
        nonlocal all_ok
        r["ok"] = bool(r["ok"])
        all_ok = all_ok and r["ok"]
        insert_timing(conn, **r)
        summary_rows.append({k: r.get(k) for k in
                              ("stage", "n", "w", "c_med", "c_min", "e_med", "ok")})

    # C 层验收二进制（make all 已构建）：五条的 C 侧独立核查
    c_bin = os.path.join(ROOT, "build", "plain", "test_sliding_max")
    c_ok = None
    if os.path.exists(c_bin):
        p = subprocess.run([c_bin], capture_output=True, text=True, timeout=300)
        c_ok = (p.returncode == 0)
        tail = "\n".join(p.stdout.strip().splitlines()[-3:])
        print("C 层 test_sliding_max:", "通过" if c_ok else "失败")
        print(tail)
        all_ok = all_ok and c_ok
    else:
        print("[警告] 未找到 %s，先 make" % c_bin)
        all_ok = False

    xs = canonical(N_ANCHOR)

    print("\n== 1) 锚点窗口：正确性三方一致 + 计时（n=%d） ==" % N_ANCHOR)
    headline = {}
    for w in ANCHOR_WS:
        got = perf2.sliding_max(xs, w)
        ref_c = perf2.moving_max_naive(xs, w)
        ref_py = py_rolling_max(xs, w)
        mismatch = sum(1 for i in range(len(got)) if got[i] != ref_c[i] or got[i] != ref_py[i])
        len_ok = len(got) == N_ANCHOR - w + 1 == len(ref_c) == len(ref_py)
        ct = c_kernel_timing(N_ANCHOR, w, 1001)
        et = e2e_list_timing(xs, w, 201)
        at = e2e_array_timing(xs, w, 201)
        ok = (mismatch == 0 and len_ok and ct["med"] <= BUDGET_US)
        record(stage="anchor_window", n=N_ANCHOR, w=w, reps=1001,
               c_min=ct["min"], c_med=ct["med"], c_p95=ct["p95"],
               e_min=et["min"], e_med=et["med"], a_med=at["med"],
               budget=BUDGET_US, mismatch=mismatch, ok=ok)
        headline[w] = got
        print("  w=%4d m=%5d  C med=%6.2f us(min %6.2f)  listE2E med=%7.2f  "
              "array med=%6.2f  mismatch=%d  %s"
              % (w, len(got), ct["med"], ct["min"], et["med"], at["med"], mismatch,
                 "达标" if ok else "不达标"))

    print("\n== 2) 第 4/5 条全档：w=32..1024 每一档 C 计时中位 <= 80us ==")
    worst = (-1, None)
    fail_ws = []
    for w in range(W_LO, W_HI + 1):
        ct = c_kernel_timing(N_ANCHOR, w, 31)
        if ct["med"] > worst[0]:
            worst = (ct["med"], w)
        if ct["med"] > BUDGET_US:
            fail_ws.append((w, ct["med"]))
        record(stage="range_w", n=N_ANCHOR, w=w, reps=31,
               c_min=ct["min"], c_med=ct["med"], c_p95=ct["p95"],
               budget=BUDGET_US, ok=ct["med"] <= BUDGET_US)
    print("  共 %d 档；最差中位 w=%s %.2f us；超线档 %s"
          % (W_HI - W_LO + 1, worst[1], worst[0], fail_ws[:5] or "无"))
    all_ok = all_ok and not fail_ws

    print("\n== 3) 第 1/2/4 条全量正确性：n=1100 × 3 序列 × 993 档，对独立 Python 队列 ==")
    rnd = random.Random(4242)
    seqs = {
        "canonical": canonical(1100),
        "random-float": [rnd.uniform(-1000, 1000) for _ in range(1100)],
        "random-int": [float(rnd.randint(-10 ** 6, 10 ** 6)) for _ in range(1100)],
    }
    for name, data in seqs.items():
        bad = 0
        for w in range(W_LO, W_HI + 1):
            got = perf2.sliding_max(data, w)
            want = py_rolling_max(data, w)
            if len(got) != 1100 - w + 1 or got != want:
                bad += 1
        record(stage="correctness_range", tag=name, n=1100, w=None, reps=0,
               mismatch=bad, ok=bad == 0)
        print("  %-14s 993 档不一致数=%d  %s" % (name, bad, "通过" if bad == 0 else "失败"))
        all_ok = all_ok and bad == 0

    print("\n== 4) 题面 off-by-one 症状回归（首窗必须恰好 w 个元素） ==")
    for w in (32, 1024):
        a = [float(i + 1) for i in range(w)] + [1e9] + [1.0] * 16
        got = perf2.sliding_max(a, w)
        ok = got[0] == float(w) and got == py_rolling_max(a, w)
        record(stage="story_regression", n=len(a), w=w, reps=0,
               mismatch=0 if ok else 1, ok=ok)
        print("  w=%4d out[0]=%s（正确 %s；w+1 闭区间 bug 会得 1e9）  %s"
              % (w, got[0], float(w), "通过" if ok else "失败"))
        all_ok = all_ok and ok

    print("\n== 5) 规模旁证：w=1024，n=1024..50000，正确性对 C 基线 ==")
    for n in SCALES:
        data = canonical(n)
        reps = 201 if n <= 5000 else (51 if n <= 10000 else 11)
        ct = c_kernel_timing(n, 1024, reps)
        got = perf2.sliding_max(data, 1024)
        ref = perf2.moving_max_naive(data, 1024)
        mismatch = sum(1 for i in range(len(got)) if got[i] != ref[i])
        # 80us 硬门只对题面锚点 n=5000 生效；更大规模只记录与正确性
        gate = BUDGET_US if n == N_ANCHOR else None
        ok = mismatch == 0 and (gate is None or ct["med"] <= gate)
        record(stage="scale", n=n, w=1024, reps=reps,
               c_min=ct["min"], c_med=ct["med"], c_p95=ct["p95"],
               budget=gate, mismatch=mismatch, ok=ok)
        print("  n=%6d  C med=%9.2f us (min %9.2f)  mismatch=%d  %s"
              % (n, ct["med"], ct["min"], mismatch, "通过" if ok else "失败"))
        all_ok = all_ok and ok

    print("\n== 6) 头条批次落库（rm_batch / rm_value） ==")
    bids = []
    for w in (32, 1024):
        bid = persist_batch(conn, N_ANCHOR, w, headline[w],
                            source="bench_sliding_max.py canonical (i*37)%1000",
                            note="滑动窗口最大值五条验收头条批次；bench/report_max.py 取数")
        bids.append(bid)
        print("  batch_id=%d n=%d w=%d 写入 %d 个最大值" % (bid, N_ANCHOR, w, len(headline[w])))
    conn.commit()
    conn.close()

    summary = {"algo": "sliding_max", "budget_us": BUDGET_US,
               "all_ok": all_ok, "c_test_bin_ok": c_ok,
               "db": DB_PATH, "batch_ids": bids,
               "worst_range_median_us": worst[0], "worst_range_w": worst[1]}
    print("\n" + json.dumps(summary, ensure_ascii=False, indent=2))
    print("基准库 ->", DB_PATH)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
