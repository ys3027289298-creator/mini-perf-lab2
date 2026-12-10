# -*- coding: utf-8 -*-
"""给前端/接口的取数脚本：从 bench/chi_bench.db 读卡方验收结果与统计表。

用法：
  python3 bench/report.py                 # 计时验收 + 最新批次逐桶统计量（JSON）
  python3 bench/report.py --timing        # 只看计时达标行
  python3 bench/report.py --stat          # 只看最新批次的逐桶 O/E/贡献
  python3 bench/report.py --batch-id N    # 指定批次
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chi_bench.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_timing(conn):
    """每个 (k, stage) 取最近一次计时行。"""
    rows = conn.execute(
        """SELECT batch_id, ts, k, stage, seconds, budget_seconds, ok
           FROM chi_batch b
           WHERE batch_id = (SELECT MAX(batch_id) FROM chi_batch
                             WHERE k=b.k AND stage=b.stage)
           ORDER BY k, stage""").fetchall()
    out = []
    for bid, ts, k, stage, sec, bud, ok in rows:
        out.append(dict(batch_id=bid, ts=ts, k=k, stage=stage,
                        us=sec * 1e6, budget_us=bud * 1e6, ok=bool(ok)))
    return out


def latest_batch_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM chi_concl").fetchone()
    return row[0] if row and row[0] is not None else None


def conclusion(conn, batch_id):
    row = conn.execute(
        "SELECT batch_id, stat, df, skipped, note FROM chi_concl WHERE batch_id=?",
        (batch_id,)).fetchone()
    if not row:
        return None
    return dict(batch_id=row[0], stat=row[1], df=row[2], skipped=row[3], note=row[4])


def stat_rows(conn, batch_id):
    rows = conn.execute(
        "SELECT idx, obs, exp, contrib FROM chi_stat WHERE batch_id=? ORDER BY idx",
        (batch_id,)).fetchall()
    return [dict(idx=i, obs=o, exp=e, contrib=c) for i, o, e, c in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--batch-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_chi.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    payload = {"algo": "chi_square"}
    if not args.stat:
        payload["timing"] = latest_timing(conn)
    if not args.timing:
        bid = args.batch_id or latest_batch_id(conn)
        payload["latest_batch_id"] = bid
        payload["conclusion"] = conclusion(conn, bid) if bid else None
        payload["stat"] = stat_rows(conn, bid) if bid else []
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
