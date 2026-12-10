# -*- coding: utf-8 -*-
"""直方图统计的取数接口：从 bench/histogram.db 读验收指标与每批分布。

用法：
  python3 bench/report.py                 # 完整 JSON（指标 + 最新批次每个桶）
  python3 bench/report.py --timing        # 只看规模/桶数计时行
  python3 bench/report.py --batch 3       # 指定统计批次
  python3 bench/report.py --batch-id 3    # 同上（兼容）
"""
import argparse
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "histogram.db")


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_run_id(conn):
    row = conn.execute("SELECT run_id FROM histogram_run ORDER BY created_at DESC, run_id DESC LIMIT 1").fetchone()
    return row[0] if row else None


def run_meta(conn, run_id):
    row = conn.execute(
        "SELECT run_id,created_at,host,python,compiler,sizes,nbins,n_points,n_fail "
        "FROM histogram_run WHERE run_id=?", (run_id,)).fetchone()
    if not row:
        return None
    return dict(run_id=row[0], created_at=row[1], host=row[2], python=row[3],
                compiler=row[4], sizes=json.loads(row[5] or "[]"),
                nbins=json.loads(row[6] or "[]"), n_points=row[7], n_fail=row[8])


def timing(conn, run_id):
    rows = conn.execute(
        "SELECT n,range_label,lo,hi,seconds,budget_s,ffi_calls,sum_bins,exact,"
        "heap_bytes,heap_limit,ok FROM histogram_point WHERE run_id=? ORDER BY n,range_label",
        (run_id,)).fetchall()
    out = []
    for (n, label, lo, hi, sec, bud, ffi, total, exact, heap, hlim, ok) in rows:
        out.append(dict(stage="scale", n=n, range_label=label, lo=lo, hi=hi,
                        us=sec * 1e6, budget_us=bud * 1e6, ffi_calls=ffi,
                        sum_bins=total, exact=bool(exact), heap_bytes=heap,
                        heap_limit=hlim, ok=bool(ok)))
    rows = conn.execute(
        "SELECT n,nbins,seconds,budget_s,sum_bins,exact,ok FROM histogram_nbins "
        "WHERE run_id=? ORDER BY n,nbins", (run_id,)).fetchall()
    for (n, nb, sec, bud, total, exact, ok) in rows:
        out.append(dict(stage="nbins", n=n, nbins=nb, us=sec * 1e6,
                        budget_us=bud * 1e6, sum_bins=total,
                        exact=bool(exact), ok=bool(ok)))
    return out


def latest_batch_id(conn):
    row = conn.execute("SELECT MAX(batch_id) FROM histogram_batch").fetchone()
    return row[0] if row else None


def batch_meta(conn, batch_id):
    row = conn.execute(
        "SELECT batch_id,run_id,created_at,scenario,n,lo,hi,nbins,total,source,note "
        "FROM histogram_batch WHERE batch_id=?", (batch_id,)).fetchone()
    if not row:
        return None
    return dict(batch_id=row[0], run_id=row[1], created_at=row[2], scenario=row[3],
                n=row[4], lo=row[5], hi=row[6], nbins=row[7], total=row[8],
                source=row[9], note=row[10])


def batches(conn):
    rows = conn.execute(
        "SELECT batch_id,created_at,scenario,n,lo,hi,nbins,total "
        "FROM histogram_batch ORDER BY batch_id DESC").fetchall()
    cols = ["batch_id", "created_at", "scenario", "n", "lo", "hi", "nbins", "total"]
    return [dict(zip(cols, r)) for r in rows]


def batch_values(conn, batch_id):
    rows = conn.execute(
        "SELECT bin_idx, lo_edge, hi_edge, count FROM histogram_value "
        "WHERE batch_id=? ORDER BY bin_idx", (batch_id,)).fetchall()
    return [dict(bin=i, lo_edge=lo, hi_edge=hi, count=c) for i, lo, hi, c in rows]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--batch", type=int, default=None)
    ap.add_argument("--batch-id", type=int, default=None)
    ap.add_argument("--db", default=DB_PATH)
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(json.dumps({"error": "找不到基准库，先运行 python3 bench/bench_histogram.py",
                          "db": args.db}, ensure_ascii=False))
        return 1
    conn = connect(args.db)
    run_id = latest_run_id(conn)
    payload = {"algo": "histogram", "run_id": run_id, "run": run_meta(conn, run_id)}
    payload["timing"] = timing(conn, run_id) if run_id else []
    if not args.timing:
        bid = args.batch or args.batch_id or latest_batch_id(conn)
        payload["batch_id"] = bid
        payload["batch"] = batch_meta(conn, bid) if bid else None
        payload["values"] = batch_values(conn, bid) if bid else []
        payload["batches"] = batches(conn)
    conn.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
