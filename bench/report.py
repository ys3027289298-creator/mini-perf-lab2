# -*- coding: utf-8 -*-
"""给前端/接口的取数脚本：从 bench/benchmark.db 读滑动均值验收结果与统计表。

用法：
  python3 bench/report.py                # 计时验收 + 最新批次均值（JSON）
  python3 bench/report.py --timing       # 只看计时达标行
  python3 bench/report.py --means        # 只看最新统计批次的每个均值
  python3 bench/report.py --batch-id 3    # 指定统计批次
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_timing(conn):
    """每个 (stage, n, w) 取最近一次计时行。"""
    rows = conn.execute(
        """SELECT stage, n, w, c_seconds, c_min_seconds, e2e_seconds,
                  budget_seconds, max_ulp, max_rel, crossings, ok, ts
           FROM benchmark_batch b
           WHERE id = (SELECT MAX(id) FROM benchmark_batch
                       WHERE stage=b.stage AND n=b.n AND w=b.w AND algo='sliding_mean')
           ORDER BY stage, n, w""").fetchall()
    out = []
    for stage, n, w, c, cmin, e2e, bud, ulp, rel, cross, ok, ts in rows:
        out.append(dict(
            stage=stage, n=n, w=w, ts=ts, ok=bool(ok),
            c_us=c * 1e6, c_min_us=(cmin * 1e6 if cmin is not None else None),
            e2e_us=(e2e * 1e6 if e2e is not None else None),
            budget_us=(bud * 1e6 if bud is not None else None),
            max_ulp=ulp, max_rel=rel,
            crossings=json.loads(cross) if cross else None))
    return out


def latest_batch_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM sliding_batch").fetchone()
    return row[0] if row else None


def batch_meta(conn, batch_id):
    row = conn.execute(
        "SELECT batch_id, ts, n, w, source, note FROM sliding_batch WHERE batch_id=?",
        (batch_id,)).fetchone()
    if not row:
        return None
    return dict(batch_id=row[0], ts=row[1], n=row[2], w=row[3],
                source=row[4], note=row[5])


def batch_means(conn, batch_id):
    rows = conn.execute(
        "SELECT idx, mean FROM sliding_mean_stat WHERE batch_id=? ORDER BY idx",
        (batch_id,)).fetchall()
    return [dict(idx=i, mean=m) for i, m in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--means", action="store_true")
    ap.add_argument("--batch-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_sliding.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    payload = {"algo": "sliding_mean"}
    if not args.means:
        payload["timing"] = latest_timing(conn)
    if not args.timing:
        bid = args.batch_id or latest_batch_id(conn)
        payload["latest_batch_id"] = bid
        payload["batch"] = batch_meta(conn, bid) if bid else None
        payload["means"] = batch_means(conn, bid) if bid else []
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
