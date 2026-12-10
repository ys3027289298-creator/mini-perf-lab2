# -*- coding: utf-8 -*-
"""前缀和统计结果的取数接口（前端按批次显示每批累加）。

从 bench/prefix_bench.db 读最新一次验收运行：
  - points：四个规模档的时延/封送/正确性指标（验收表）；
  - batch：最新落库的统计批次元数据；
  - values：该批次每一项的 input / cumulative（即“从首项加到那一项”的序列）。

用法：
  python3 bench/report.py                 # 输出完整 JSON（指标 + 批次序列）
  python3 bench/report.py --metrics-only  # 只要四档指标，不要逐点序列
  python3 bench/report.py --batch <id>    # 取指定批次的序列
"""
import argparse
import json
import os
import sqlite3

_HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_HERE, "prefix_bench.db")


def latest_run_id(con):
    row = con.execute("SELECT run_id FROM prefix_run ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
    return row[0] if row else None


def metrics(con, run_id):
    rows = con.execute(
        """SELECT n, scenario, c_min_us, c_med_us, single_us, py_min_us,
                  list_e2e_us, budget_us, ffi_calls, marshal_in, marshal_out,
                  exact, mem_ok, ok
           FROM prefix_point WHERE run_id=? ORDER BY n""", (run_id,)).fetchall()
    cols = ["n", "scenario", "c_min_us", "c_med_us", "single_us", "py_min_us",
            "list_e2e_us", "budget_us", "ffi_calls", "marshal_in", "marshal_out",
            "exact", "mem_ok", "ok"]
    return [dict(zip(cols, r)) for r in rows]


def sign_cases(con, run_id):
    rows = con.execute(
        """SELECT scenario, n, c_min_us, c_med_us, budget_us, ffi_calls,
                  marshal_in, marshal_out, exact, ok
           FROM prefix_sign WHERE run_id=? ORDER BY scenario""", (run_id,)).fetchall()
    cols = ["scenario", "n", "c_min_us", "c_med_us", "budget_us", "ffi_calls",
            "marshal_in", "marshal_out", "exact", "ok"]
    return [dict(zip(cols, r)) for r in rows]


def batch_meta(con, batch_id=None, run_id=None):
    if batch_id:
        row = con.execute(
            "SELECT batch_id,run_id,scenario,n,created_at,last_value FROM prefix_batch WHERE batch_id=?",
            (batch_id,)).fetchone()
    else:
        sql = ("SELECT batch_id,run_id,scenario,n,created_at,last_value FROM prefix_batch"
               + (" WHERE run_id=?" if run_id else "")
               + " ORDER BY created_at DESC, rowid DESC LIMIT 1")
        row = con.execute(sql, (run_id,) if run_id else ()).fetchone()
    if not row:
        return None
    return dict(zip(["batch_id", "run_id", "scenario", "n", "created_at", "last_value"], row))


def batch_values(con, batch_id):
    rows = con.execute(
        "SELECT seq, input, cumulative FROM prefix_value WHERE batch_id=? ORDER BY seq",
        (batch_id,)).fetchall()
    return [{"seq": s, "input": i, "cumulative": c} for s, i, c in rows]


def main(argv=None):
    ap = argparse.ArgumentParser(description="前缀和统计表 JSON 取数接口")
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--metrics-only", action="store_true")
    ap.add_argument("--batch", default=None, help="指定 batch_id；默认最新批次")
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(json.dumps({"error": "数据库不存在，先运行 python3 bench/bench.py", "db": args.db},
                         ensure_ascii=False))
        return 2
    con = sqlite3.connect(args.db)
    run_id = latest_run_id(con)
    out = {"run_id": run_id, "metrics": metrics(con, run_id) if run_id else [],
           "sign_cases": sign_cases(con, run_id) if run_id else []}
    meta = batch_meta(con, batch_id=args.batch, run_id=run_id)
    if meta:
        out["batch"] = meta
        if not args.metrics_only:
            out["values"] = batch_values(con, meta["batch_id"])
    con.close()
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
