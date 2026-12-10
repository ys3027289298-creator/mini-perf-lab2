# -*- coding: utf-8 -*-
"""最小值统计结果的取数接口（前端按接口看每批的最小值）。

从 bench/min_bench.db 读最新一次验收运行：
  - metrics：四档（5k/50k/500k/10M）的时延 / 加速比 / 封送 / 正确性 / 堆指标；
  - shapes：全同 / 递增 / 递减 / 尖峰 专项；
  - batch：最新落库的统计批次元数据；
  - values：该批次每个样本的 input 与该批截至目前的 batch_min。

用法：
  python3 bench/report_min.py                 # 完整 JSON
  python3 bench/report_min.py --metrics-only  # 只要指标
  python3 bench/report_min.py --batch <id>    # 指定批次
"""
import argparse
import json
import os
import sqlite3

_HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_HERE, "min_bench.db")

_METRIC_COLS = ["n", "prod_us", "budget_us", "old_c_us", "old_e2e_us", "speedup",
                "ffi_calls", "value", "ref_value", "exact", "heap_extra", "heap_input", "ok"]


def connect(db_path=DB_PATH):
    return sqlite3.connect(db_path)


def latest_run_id(con):
    row = con.execute("SELECT run_id FROM min_run ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
    return row[0] if row else None


def metrics(con, run_id):
    rows = con.execute(
        "SELECT %s FROM min_point WHERE run_id=? ORDER BY n" % ",".join(_METRIC_COLS),
        (run_id,)).fetchall()
    return [dict(zip(_METRIC_COLS, r)) for r in rows]


def shapes(con, run_id):
    rows = con.execute(
        "SELECT shape,n,value,ref_value,exact,ok FROM min_shape WHERE run_id=? ORDER BY id",
        (run_id,)).fetchall()
    return [dict(zip(["shape", "n", "value", "ref_value", "exact", "ok"], r)) for r in rows]


def latest_batch_id(con):
    row = con.execute("SELECT MAX(batch_id) FROM min_batch").fetchone()
    return row[0] if row else None


def batch_meta(con, batch_id):
    row = con.execute(
        "SELECT batch_id,run_id,ts,n,min_value,source,note FROM min_batch WHERE batch_id=?",
        (batch_id,)).fetchone()
    if not row:
        return None
    return dict(zip(["batch_id", "run_id", "ts", "n", "min_value", "source", "note"], row))


def batch_values(con, batch_id):
    return [dict(seq=s, input=i, batch_min=m) for s, i, m in con.execute(
        "SELECT seq,input,batch_min FROM min_value WHERE batch_id=? ORDER BY seq", (batch_id,))]


def main(argv=None):
    ap = argparse.ArgumentParser(description="最小值统计表 JSON 取数接口")
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--metrics-only", action="store_true")
    ap.add_argument("--batch", type=int, default=None, help="指定 batch_id；默认最新批次")
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(json.dumps({"error": "数据库不存在，先运行 python3 bench/bench_min.py",
                          "db": args.db}, ensure_ascii=False))
        return 2
    con = connect(args.db)
    run_id = latest_run_id(con)
    out = {"run_id": run_id,
           "metrics": metrics(con, run_id) if run_id else [],
           "shapes": shapes(con, run_id) if run_id else []}
    bid = args.batch or latest_batch_id(con)
    meta = batch_meta(con, bid) if bid else None
    if meta:
        out["batch"] = meta
        if not args.metrics_only:
            out["values"] = batch_values(con, meta["batch_id"])
    con.close()
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
