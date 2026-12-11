# -*- coding: utf-8 -*-
"""给前端/接口的取数脚本：从 topfreq_bench.db 读 top_freq 验收结果与统计表。

用法：
  python3 bench/report_topfreq.py                # 计时验收 + 最新批次前 10
  python3 bench/report_topfreq.py --timing       # 只看计时达标行
  python3 bench/report_topfreq.py --items        # 只看最新批次的前十
  python3 bench/report_topfreq.py --batch-id N   # 指定统计批次
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topfreq_bench.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_timing(conn):
    rows = conn.execute(
        """SELECT stage, n, distinct_c, c_seconds, c_min_seconds, e2e_seconds,
                  budget_seconds, crossings, mem_ratio, mem_ok, ok, ts
           FROM benchmark_batch b
           WHERE id = (SELECT MAX(id) FROM benchmark_batch
                       WHERE stage=b.stage AND n=b.n AND distinct_c=b.distinct_c
                         AND algo='top_freq')
           ORDER BY stage, n, distinct_c""").fetchall()
    out = []
    for stage, n, d, c, cmin, e2e, bud, cross, memr, memok, ok, ts in rows:
        out.append(dict(
            stage=stage, n=n, distinct=d, ts=ts, ok=bool(ok),
            c_us=c * 1e6, c_min_us=(cmin * 1e6 if cmin is not None else None),
            e2e_us=(e2e * 1e6 if e2e is not None else None),
            budget_us=(bud * 1e6 if bud is not None else None),
            crossings=json.loads(cross) if cross else None,
            mem_ratio=memr, mem_ok=(bool(memok) if memok is not None else None)))
    return out


def latest_batch_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM topfreq_batch").fetchone()
    return row[0] if row else None


def batch_meta(conn, batch_id):
    row = conn.execute(
        "SELECT batch_id, ts, n, distinct_c, source, note "
        "FROM topfreq_batch WHERE batch_id=?", (batch_id,)).fetchone()
    if not row:
        return None
    return dict(batch_id=row[0], ts=row[1], n=row[2], distinct=row[3],
                source=row[4], note=row[5])


def batch_items(conn, batch_id):
    rows = conn.execute(
        "SELECT rank, value, freq FROM topfreq_item_stat "
        "WHERE batch_id=? ORDER BY rank", (batch_id,)).fetchall()
    return [dict(rank=i, value=v, freq=f) for i, v, f in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--items", action="store_true")
    ap.add_argument("--batch-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_topfreq.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    payload = {"algo": "top_freq"}
    if not args.items:
        payload["timing"] = latest_timing(conn)
    if not args.timing:
        bid = args.batch_id or latest_batch_id(conn)
        payload["latest_batch_id"] = bid
        payload["batch"] = batch_meta(conn, bid) if bid else None
        payload["items"] = batch_items(conn, bid) if bid else []
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
