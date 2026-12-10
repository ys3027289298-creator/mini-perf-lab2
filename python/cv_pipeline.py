# -*- coding: utf-8 -*-
"""离散系数上报管道：从上报文件读批次 -> C 实现算 CV -> 写入 SQLite。

用法（在仓库根目录）：
    python3 python/cv_pipeline.py
    python3 python/cv_pipeline.py --input data/report_batches.json \
                                 --db data/cv_results.db

上报文件支持两种格式：
  JSON（随仓库提供的 data/report_batches.json，schema cv-report/v1）：
    {"batches": [{"batch_id": "R1", "role": "reported",
                  "target_cv": 0.2, "values": [1.0, 2.0, ...]}, ...]}
  CSV 长表（首行表头 batch_id,value，每个数值一行）：
    batch_id,value
    R1,1.0
    R1,2.0

每个批次除原始轮(round=0)外，还按题面“整体放大五倍、连做五次”在内存里
逐轮 ×5（累计 ×5^r），把 6 轮结果全部落库，便于直接核对缩放不变性。
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
from array import array
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
import perf2  # noqa: E402

DEFAULT_INPUT = os.path.join(ROOT, "data", "report_batches.json")
DEFAULT_DB = os.path.join(ROOT, "data", "cv_results.db")

SCALE_FACTOR = 5
SCALE_ROUNDS = 5
SCALE_DELTA_MAX_PP = 0.01  # 0.01 个百分点 = |ΔCV| * 100 <= 0.01


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_report(path):
    """读取上报文件，返回 (meta, batches)；batches 每项含 id/role/target/values。"""
    if not os.path.exists(path):
        raise FileNotFoundError("上报文件不存在: %s" % path)
    if path.lower().endswith(".csv"):
        groups = {}
        order = []
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                bid = (row.get("batch_id") or "").strip()
                if not bid:
                    continue
                if bid not in groups:
                    groups[bid] = []
                    order.append(bid)
                groups[bid].append(float(row["value"]))
        batches = [{"batch_id": bid, "role": "csv", "target_cv": None,
                    "values": groups[bid]} for bid in order]
        return {"schema": "cv-report-csv/v1"}, batches

    with open(path, encoding="utf-8") as f:
        report = json.load(f)
    batches = []
    for b in report.get("batches", []):
        values = b.get("values")
        if not isinstance(values, list) or not values:
            raise ValueError("批次 %s 缺少非空 values 列表" % b.get("batch_id"))
        batches.append({
            "batch_id": str(b["batch_id"]),
            "role": str(b.get("role", "reported")),
            "target_cv": b.get("target_cv"),
            "values": [float(v) for v in values],
            "note": b.get("note"),
        })
    if not batches:
        raise ValueError("上报文件里没有任何批次: %s" % path)
    return report, batches


def cv_stats(values):
    """对一批数算一次离散系数。list 只在入算前整块转一次 array('d')，
    之后 C 侧拿到的是连续 double 缓冲（零拷贝），返回 (cv, mean, sd)。"""
    buf = values if isinstance(values, array) else array("d", values)
    return perf2.coef_var_stats(buf)


def scaling_series(values, factor=SCALE_FACTOR, rounds=SCALE_ROUNDS):
    """连做 rounds 次整体 ×factor；每一轮都独立算 CV，返回 0..rounds 的记录。

    缩放逐轮作用在上一轮结果上（与真实“连做五次”一致，舍入也逐轮累积），
    累计因子为 factor**r。
    """
    cur = list(values)
    series = []
    for r in range(rounds + 1):
        cv, mean, sd = cv_stats(cur)
        series.append({"round": r, "scale": float(factor ** r),
                       "cv": cv, "mean": mean, "std": sd})
        if r < rounds:
            cur = [v * factor for v in cur]
    return series


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS cv_results (
    batch_id   TEXT NOT NULL,
    round      INTEGER NOT NULL,
    scale      REAL NOT NULL,
    role       TEXT NOT NULL,
    n          INTEGER NOT NULL,
    mean       REAL NOT NULL,
    std        REAL NOT NULL,
    cv         REAL NOT NULL,
    cv_pct     REAL NOT NULL,
    target_cv  REAL,
    note       TEXT,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (batch_id, round)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS cv_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

UPSERT_SQL = """
INSERT OR REPLACE INTO cv_results
  (batch_id, round, scale, role, n, mean, std, cv, cv_pct, target_cv, note, computed_at)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
"""


def init_db(db_path):
    parent = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL)
    return conn


def persist_batch(conn, batch, series, now=None):
    now = now or _now()
    rows = []
    n = len(batch["values"])
    for pt in series:
        rows.append((
            batch["batch_id"], pt["round"], pt["scale"], batch["role"], n,
            pt["mean"], pt["std"], pt["cv"], pt["cv"] * 100.0,
            batch.get("target_cv"), batch.get("note"), now,
        ))
    conn.executemany(UPSERT_SQL, rows)
    return rows


def run_pipeline(input_path=DEFAULT_INPUT, db_path=DEFAULT_DB, verbose=True):
    """读文件、算全部批次及其缩放序列、写库；返回 (conn, summary)。"""
    meta, batches = load_report(input_path)
    conn = init_db(db_path)
    now = _now()
    total_rows = 0
    summary = []
    for batch in batches:
        series = scaling_series(batch["values"])
        rows = persist_batch(conn, batch, series, now=now)
        total_rows += len(rows)
        cv0 = series[0]["cv"]
        cv5 = series[-1]["cv"]
        drift_pp = abs(cv5 - cv0) * 100.0
        summary.append({"batch": batch, "series": series,
                         "drift_pp_five": drift_pp})
    conn.execute("INSERT OR REPLACE INTO cv_meta(key,value) VALUES(?,?)",
                 ("report", os.path.abspath(input_path)))
    conn.execute("INSERT OR REPLACE INTO cv_meta(key,value) VALUES(?,?)",
                 ("schema", str(meta.get("schema", "cv-report/v1"))))
    conn.execute("INSERT OR REPLACE INTO cv_meta(key,value) VALUES(?,?)",
                 ("computed_at", now))
    conn.execute("INSERT OR REPLACE INTO cv_meta(key,value) VALUES(?,?)",
                 ("scale_delta_max_pp", str(SCALE_DELTA_MAX_PP)))
    conn.commit()
    if verbose:
        print_report(summary, db_path, total_rows)
    return conn, summary


def print_report(summary, db_path, total_rows):
    print("上报管道完成：%d 个批次，写入 %d 行 -> %s" % (
        len(summary), total_rows, db_path))
    print("%-8s %-18s %5s %10s %12s %12s %10s %12s" % (
        "batch", "role", "n", "round", "scale", "cv", "cv%", "Δ5(pp)"))
    for item in summary:
        b = item["batch"]
        for pt in item["series"]:
            if pt["round"] in (0, SCALE_ROUNDS) or pt["round"] == 1:
                drift = item["drift_pp_five"] if pt["round"] == SCALE_ROUNDS else 0.0
                print("%-8s %-18s %5d %10d %12.4g %12.9f %10.5f %12.3e" % (
                    b["batch_id"], b["role"], len(b["values"]), pt["round"],
                    pt["scale"], pt["cv"], pt["cv"] * 100.0, drift))
        ok = item["drift_pp_five"] <= SCALE_DELTA_MAX_PP
        print("  └ %s 连缩五次 ΔCV=%.3e 个百分点（上限 %.2f）%s" % (
            b["batch_id"], item["drift_pp_five"], SCALE_DELTA_MAX_PP,
            "OK" if ok else "超线！"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="离散系数上报文件 -> SQLite 管道")
    ap.add_argument("--input", default=DEFAULT_INPUT, help="上报文件路径（JSON/CSV）")
    ap.add_argument("--db", default=DEFAULT_DB, help="SQLite 数据库路径")
    args = ap.parse_args(argv)
    conn, summary = run_pipeline(args.input, args.db)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
