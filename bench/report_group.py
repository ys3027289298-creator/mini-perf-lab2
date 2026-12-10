# -*- coding: utf-8 -*-
"""给前端/接口的取数脚本：从 bench/group_bench.db 读分组计数验收结果与统计表。

用法：
  python3 bench/report_group.py               # 计时验收 + 最新批次的每组计数（JSON）
  python3 bench/report_group.py --timing      # 只看计时达标行
  python3 bench/report_group.py --groups      # 只看最新统计批次的每组计数
  python3 bench/report_group.py --batch-id 3  # 指定统计批次
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "group_bench.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_timing(conn):
    """每个 (stage, n, kinds) 取最近一次计时行。"""
    rows = conn.execute(
        """SELECT stage, n, kinds, c_seconds, c_min_seconds, slow_seconds,
                  speedup, budget_seconds, peak_bytes, heap_ratio, crossings, ok, ts
           FROM group_timing b
           WHERE id = (SELECT MAX(id) FROM group_timing
                       WHERE stage=b.stage AND n=b.n AND kinds=b.kinds)
           ORDER BY stage, n, kinds""").fetchall()
    out = []
    for stage, n, kinds, c, cmin, slow, sp, bud, peak, ratio, cross, ok, ts in rows:
        out.append(dict(
            stage=stage, n=n, kinds=kinds, ts=ts, ok=bool(ok),
            us=(c * 1e6 if c is not None else None),
            min_us=(cmin * 1e6 if cmin is not None else None),
            slow_ms=(slow * 1e3 if slow is not None else None),
            speedup=sp,
            budget_us=(bud * 1e6 if bud is not None else None),
            peak_bytes=peak, heap_ratio=ratio,
            crossings=json.loads(cross) if cross else None))
    return out


def latest_batch_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM group_batch").fetchone()
    return row[0] if row else None


def batch_meta(conn, batch_id):
    row = conn.execute(
        "SELECT batch_id, ts, n, kinds, groups, source, note FROM group_batch WHERE batch_id=?",
        (batch_id,)).fetchone()
    if not row:
        return None
    return dict(batch_id=row[0], ts=row[1], n=row[2], kinds=row[3],
                groups=row[4], source=row[5], note=row[6])


def batch_groups(conn, batch_id):
    rows = conn.execute(
        "SELECT key, cnt FROM group_stat WHERE batch_id=? ORDER BY id",
        (batch_id,)).fetchall()
    return [dict(key=k, cnt=c) for k, c in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--groups", action="store_true")
    ap.add_argument("--batch-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_group_count.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    payload = {"algo": "group_count"}
    if not args.groups:
        payload["timing"] = latest_timing(conn)
    if not args.timing:
        bid = args.batch_id or latest_batch_id(conn)
        payload["latest_batch_id"] = bid
        payload["batch"] = batch_meta(conn, bid) if bid else None
        payload["groups"] = batch_groups(conn, bid) if bid else []
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
