#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 bench/rolling_max.db 读滑动窗口最大值的验收计时与头条批次曲线。

用法：
  python3 bench/report_max.py                # 计时达标行 + 最新批次曲线（JSON）
  python3 bench/report_max.py --timing       # 只看计时行
  python3 bench/report_max.py --values       # 只看最新批次每个窗口最大值
  python3 bench/report_max.py --batch-id 2   # 指定 rm_batch 批次
  python3 bench/report_max.py --db <path>
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rolling_max.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_timing(conn):
    """每个 (stage, tag, n, w) 取最近一次计时行。"""
    rows = conn.execute(
        """SELECT stage, tag, n, w, c_min_us, c_med_us, c_p95_us,
                  e2e_list_min_us, e2e_list_med_us, e2e_array_med_us,
                  budget_us, mismatch, ok, ts
           FROM rm_timing
           WHERE id IN (SELECT MAX(id) FROM rm_timing
                        GROUP BY stage, COALESCE(tag,''), n, COALESCE(w,-1))
           ORDER BY stage, tag, n, w""").fetchall()
    return [dict(stage=s, tag=tag, n=n, w=w, ts=ts, ok=bool(ok), mismatch=mismatch,
                 c_min_us=cmin, c_med_us=cmed, c_p95_us=cp95,
                 e2e_list_min_us=emin, e2e_list_med_us=emed,
                 e2e_array_med_us=amed, budget_us=bud)
            for (s, tag, n, w, cmin, cmed, cp95, emin, emed, amed, bud,
                 mismatch, ok, ts) in rows]


def latest_batch_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM rm_batch").fetchone()
    return row[0] if row else None


def batch_meta(conn, batch_id):
    row = conn.execute(
        "SELECT batch_id, ts, n, w, source, note FROM rm_batch WHERE batch_id=?",
        (batch_id,)).fetchone()
    if not row:
        return None
    return dict(batch_id=row[0], ts=row[1], n=row[2], w=row[3],
                source=row[4], note=row[5])


def batch_values(conn, batch_id):
    return [dict(idx=i, value=v) for i, v in conn.execute(
        "SELECT idx, value FROM rm_value WHERE batch_id=? ORDER BY idx",
        (batch_id,)).fetchall()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--values", action="store_true")
    ap.add_argument("--batch-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_sliding_max.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    payload = {"algo": "sliding_max"}
    if not args.values:
        payload["timing"] = latest_timing(conn)
        payload["timing_all_ok"] = all(t["ok"] for t in payload["timing"])
    if not args.timing:
        bid = args.batch_id or latest_batch_id(conn)
        payload["latest_batch_id"] = bid
        payload["batch"] = batch_meta(conn, bid) if bid else None
        payload["values"] = batch_values(conn, bid) if bid else []
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
