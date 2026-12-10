# -*- coding: utf-8 -*-
"""从 bench/ecdf_bench.db 读最新一次验收，输出前端可用的 JSON。

用法：
  python3 bench/report.py            # 最新一次运行的判据 + 头条批次逐点曲线
  python3 bench/report.py --timing   # 只看四档计时与达标
  python3 bench/report.py --batch ID # 指定批次
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "ecdf_bench.db")


def connect(path=DB_PATH):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def latest_run(con):
    r = con.execute("SELECT * FROM ecdf_run ORDER BY created_at DESC, run_id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


def latest_timing(con, run_id=None):
    run_id = run_id or (latest_run(con) or {}).get("run_id")
    rows = con.execute(
        "SELECT n, c_min_us, c_med_us, c_max_us, single_us, py_min_us,"
        " list_e2e_us, budget_us, ffi_calls, marshal_in, marshal_out,"
        " exact, last_is_one, in_range, mem_net_bytes, mem_input_bytes, mem_ok, ok"
        " FROM ecdf_point WHERE run_id=? ORDER BY n", (run_id,)).fetchall()
    return [dict(r) for r in rows]


def signs(con, run_id=None):
    run_id = run_id or (latest_run(con) or {}).get("run_id")
    rows = con.execute(
        "SELECT scenario, n, c_min_us, budget_us, last_is_one, exact, ffi_calls, ok"
        " FROM ecdf_sign WHERE run_id=? ORDER BY scenario", (run_id,)).fetchall()
    return [dict(r) for r in rows]


def latest_batch_id(con):
    r = con.execute("SELECT batch_id FROM ecdf_batch ORDER BY created_at DESC, batch_id DESC LIMIT 1").fetchone()
    return r[0] if r else None


def batch_meta(con, batch_id):
    r = con.execute("SELECT * FROM ecdf_batch WHERE batch_id=?", (batch_id,)).fetchone()
    return dict(r) if r else None


def batch_values(con, batch_id):
    rows = con.execute(
        "SELECT seq, input, cumulative FROM ecdf_value WHERE batch_id=? ORDER BY seq",
        (batch_id,)).fetchall()
    return [dict(r) for r in rows]


def summary(con, batch_id=None):
    run = latest_run(con)
    batch_id = batch_id or latest_batch_id(con)
    return {
        "run": run,
        "timing": latest_timing(con),
        "signs": signs(con),
        "batch": batch_meta(con, batch_id) if batch_id else None,
        "curve": batch_values(con, batch_id) if batch_id else [],
        "all_ok": bool(run) and all(p["ok"] for p in latest_timing(con)) and all(s["ok"] for s in signs(con)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--batch", default=None)
    a = ap.parse_args()
    if not os.path.exists(DB_PATH):
        print("ecdf_bench.db 不存在，先运行 python3 bench/bench_ecdf.py", file=sys.stderr)
        return 2
    con = connect()
    try:
        if a.timing:
            out = {"timing": latest_timing(con), "signs": signs(con)}
        else:
            out = summary(con, a.batch)
    finally:
        con.close()
    print(json.dumps(out, ensure_ascii=False, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
