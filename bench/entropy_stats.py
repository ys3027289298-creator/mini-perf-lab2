# -*- coding: utf-8 -*-
"""熵的服务端统计路径：整批经 ctypes 调一次快速 C 熵，结果落 SQLite 统计表。

前端/接口层（bench/entropy_api_server.py）只读这张表按批次展示。
无第三方依赖（numpy 仅用于更快地构造演示批次；绑定本身有 array 兜底）。

用法：
    python3 bench/entropy_stats.py seed     # 写入四个规模点 + 字母表/特殊批次
    python3 bench/entropy_stats.py list     # 列出统计表
    python3 bench/entropy_stats.py get <id> # 查单个批次
"""
import os
import sqlite3
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf2  # noqa: E402

try:
    import numpy as np
    HAVE_NP = True
except Exception:
    np = None
    HAVE_NP = False

DB_PATH = os.environ.get("ENTROPY_DB", os.path.join(HERE, "entropy_stats.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_entropy (
    batch_id     TEXT PRIMARY KEY,
    n            INTEGER NOT NULL,
    symbols      INTEGER NOT NULL,
    entropy_bits REAL NOT NULL,
    entropy_nats REAL NOT NULL,
    elapsed_ms   REAL,
    source       TEXT NOT NULL DEFAULT 'api',
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

UPSERT = """
INSERT INTO batch_entropy
    (batch_id, n, symbols, entropy_bits, entropy_nats, elapsed_ms, source, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now','localtime'))
ON CONFLICT(batch_id) DO UPDATE SET
    n=excluded.n, symbols=excluded.symbols, entropy_bits=excluded.entropy_bits,
    entropy_nats=excluded.entropy_nats, elapsed_ms=excluded.elapsed_ms,
    source=excluded.source, created_at=datetime('now','localtime');
"""


def lab_batch(n):
    """任务采样形态 (i*37) % 1000，连续 int32 缓冲。"""
    if HAVE_NP:
        return (np.arange(n, dtype=np.int64) * 37 % 1000).astype(np.int32)
    import array
    return array.array("i", ((i * 37) % 1000 for i in range(n)))


def uniform_alphabet(n, k):
    """n 个符号均匀取自 0..k-1（n 是 k 倍数时严格均匀，熵=log2 k）。"""
    if HAVE_NP:
        return (np.arange(n, dtype=np.int64) % k).astype(np.int32)
    import array
    return array.array("i", (i % k for i in range(n)))


class StatsStore:
    """batch_entropy 统计表的读写；record 是“服务端统计路径”的唯一入口。"""

    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def record(self, batch_id, data, source="api", elapsed_ms=None):
        """计算一批的熵并落库，返回该行 dict。整批只发起一次 C 调用。"""
        t0 = time.perf_counter()
        h_bits, symbols = perf2.entropy_detail(data)
        if elapsed_ms is None:
            elapsed_ms = (time.perf_counter() - t0) * 1e3
        h_nats = h_bits * math_ln2()
        row = (batch_id, int(len(data)), int(symbols), float(h_bits),
               float(h_nats), float(elapsed_ms), source)
        with self._lock:
            self.conn.execute(UPSERT, row)
            self.conn.commit()
        return self.get(batch_id)

    def get(self, batch_id):
        cur = self.conn.execute(
            "SELECT batch_id, n, symbols, entropy_bits, entropy_nats, "
            "elapsed_ms, source, created_at FROM batch_entropy WHERE batch_id=?",
            (batch_id,))
        r = cur.fetchone()
        return dict(r) if r else None

    def list_batches(self, limit=200):
        cur = self.conn.execute(
            "SELECT batch_id, n, symbols, entropy_bits, entropy_nats, "
            "elapsed_ms, source, created_at FROM batch_entropy "
            "ORDER BY rowid DESC LIMIT ?", (limit,))
        return [dict(r) for r in cur.fetchall()]

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM batch_entropy").fetchone()[0]

    def close(self):
        self.conn.close()


def math_ln2():
    import math
    return math.log(2.0)


def seed_demo(store=None, verbose=True):
    """写入演示/验收用批次：字母表梯度、四个规模点、两个点名特殊输入。"""
    own = store is None
    store = store or StatsStore()
    try:
        specs = []
        for k in (1, 2, 4, 8, 16, 64, 256, 1000):
            specs.append((f"alpha-k{k}", uniform_alphabet(5000, k), "seed-alpha"))
        for n in (5_000, 50_000, 500_000, 10_000_000):
            specs.append((f"scale-{n}", lab_batch(n), "seed-scale"))
        if HAVE_NP:
            distinct = np.arange(5000, dtype=np.int32)
        else:
            import array
            distinct = array.array("i", range(5000))
        specs.append(("special-distinct-5000", distinct, "seed-special"))

        for batch_id, data, source in specs:
            row = store.record(batch_id, data, source=source)
            if verbose:
                print(f"  {batch_id:24s} n={row['n']:>9,d} symbols={row['symbols']:>6d} "
                      f"H={row['entropy_bits']:12.9f} bits  {row['elapsed_ms']:9.3f} ms")
        if verbose:
            print(f"已写入 {store.count()} 个批次 -> {store.db_path}")
        return store.list_batches()
    finally:
        if own:
            store.close()


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "list"
    store = StatsStore()
    try:
        if cmd == "seed":
            seed_demo(store)
        elif cmd == "list":
            rows = store.list_batches()
            print(f"batch_entropy @ {store.db_path}（{len(rows)} 行）")
            for r in rows:
                print(f"  {r['batch_id']:24s} n={r['n']:>9,d} sym={r['symbols']:>6d} "
                      f"H={r['entropy_bits']:.9f} bits {r['elapsed_ms'] or 0:9.3f} ms "
                      f"{r['created_at']} [{r['source']}]")
        elif cmd == "get" and len(argv) > 2:
            import json
            print(json.dumps(store.get(argv[2]), ensure_ascii=False, indent=2))
        else:
            print(__doc__)
            return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
