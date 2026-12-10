# -*- coding: utf-8 -*-
"""等值计数验收结果的取数脚本：从 bench/count_bench.db 读计时与批次统计表。

用法：
  python3 bench/report.py                 # 计时验收 + 最新统计批次的每批计数（JSON）
  python3 bench/report.py --timing        # 只看计时达标行
  python3 bench/report.py --counts        # 只看最新统计运行的每批计数
  python3 bench/report.py --run-id 3      # 指定统计运行
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "count_bench.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_timing(conn):
    """每个 (stage, n, b) 取最近一次计时行。"""
    rows = conn.execute(
        """SELECT stage, n, b, seconds, best_seconds, py_seconds,
                  budget_seconds, speedup, crossings, detail, ok, ts
           FROM count_timing t
           WHERE id = (SELECT MAX(id) FROM count_timing x
                       WHERE x.stage=t.stage AND x.n=t.n AND x.b=t.b)
           ORDER BY CASE stage
                      WHEN 'c_unit' THEN 0 WHEN 'c_mem' THEN 1
                      WHEN 'anchor' THEN 2 WHEN 'marshal' THEN 3
                      WHEN 'tier' THEN 4 WHEN 'server_batch' THEN 5
                      WHEN 'rss' THEN 6 ELSE 9 END, n, b""").fetchall()
    out = []
    for (stage, n, b, sec, best, py, bud, sp, cross, detail, ok, ts) in rows:
        out.append(dict(
            stage=stage, n=n, b=b, ts=ts, ok=bool(ok),
            seconds_s=sec, best_s=best, py_s=py, budget_s=bud,
            speedup=sp, crossings=cross,
            detail=json.loads(detail) if detail else None))
    return out


def latest_run_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM count_run").fetchone()
    return row[0] if row else None


def run_meta(conn, run_id):
    row = conn.execute(
        "SELECT batch_id, ts, source, note, n_batches, per_n, total_records, ffi_calls"
        " FROM count_run WHERE batch_id=?", (run_id,)).fetchone()
    if not row:
        return None
    return dict(run_id=row[0], ts=row[1], source=row[2], note=row[3],
                n_batches=row[4], per_n=row[5], total_records=row[6],
                ffi_calls=row[7])


def run_counts(conn, run_id):
    rows = conn.execute(
        "SELECT bidx, n, target, hits FROM count_stat WHERE batch_id=?"
        " ORDER BY bidx", (run_id,)).fetchall()
    total_n = sum(r[1] for r in rows)
    total_hits = sum(r[3] for r in rows)
    return [dict(bidx=b, n=n, target=t, hits=h,
                 ratio=(h / n if n else 0.0)) for b, n, t, h in rows], \
        dict(total_batches=len(rows), total_records=total_n, total_hits=total_hits,
             overall_ratio=(total_hits / total_n if total_n else 0.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--counts", action="store_true")
    ap.add_argument("--run-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_count.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    payload = {"algo": "count_eq/count_batches"}
    if not args.counts:
        payload["timing"] = latest_timing(conn)
    if not args.timing:
        run_id = args.run_id or latest_run_id(conn)
        payload["latest_run_id"] = run_id
        payload["run"] = run_meta(conn, run_id) if run_id else None
        if run_id:
            counts, totals = run_counts(conn, run_id)
            payload["counts"] = counts
            payload["totals"] = totals
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
