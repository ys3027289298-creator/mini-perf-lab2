# -*- coding: utf-8 -*-
"""落桶分层服务的存储层。

SQLite 表设计（库内即分层表）：
  edges        每个批处理任务的边界定义与分层粒度；
  batches      每批元数据（策略、点数、耗时、工作集占比）；
  layer_counts 分层表：每个 (batch_id, layer) 一行，记录该粗层条数；
  bin_counts   细桶计数，保留以便下钻，layer_counts 由它按粗层汇总而来。
"""
import sqlite3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS edges (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    ne           INTEGER NOT NULL,
    coarse_width INTEGER NOT NULL,
    edges_json   TEXT NOT NULL,
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS batches (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    edge_id      INTEGER NOT NULL REFERENCES edges(id),
    strategy     TEXT NOT NULL,
    n            INTEGER NOT NULL,
    elapsed_us   REAL NOT NULL,
    work_ratio   REAL NOT NULL,
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS layer_counts (
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    layer    INTEGER NOT NULL,
    count    INTEGER NOT NULL,
    PRIMARY KEY (batch_id, layer)
);

CREATE TABLE IF NOT EXISTS bin_counts (
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    bucket   INTEGER NOT NULL,
    count    INTEGER NOT NULL,
    PRIMARY KEY (batch_id, bucket)
);
"""


class Store:
    def __init__(self, path):
        # check_same_thread=False：HTTP 服务器每请求一个线程，用锁串行化写入
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def create_edge(self, name, ne, coarse_width, edges_json, now):
        cur = self.conn.execute(
            "INSERT INTO edges(name, ne, coarse_width, edges_json, created_at) "
            "VALUES (?,?,?,?,?)",
            (name, ne, coarse_width, edges_json, now),
        )
        self.conn.commit()
        return cur.lastrowid

    def get_edge(self, edge_id):
        cur = self.conn.execute(
            "SELECT id, name, ne, coarse_width, edges_json FROM edges WHERE id=?",
            (edge_id,),
        )
        row = cur.fetchone()
        return row

    def list_edges(self):
        return self.conn.execute(
            "SELECT id, name, ne, coarse_width FROM edges ORDER BY id"
        ).fetchall()

    def save_batch(self, edge_id, strategy, n, elapsed_us, work_ratio,
                   bin_counts, layer_counts, now):
        cur = self.conn.execute(
            "INSERT INTO batches(edge_id, strategy, n, elapsed_us, work_ratio, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (edge_id, strategy, n, elapsed_us, work_ratio, now),
        )
        batch_id = cur.lastrowid
        self.conn.executemany(
            "INSERT INTO bin_counts(batch_id, bucket, count) VALUES (?,?,?)",
            [(batch_id, b, int(c)) for b, c in enumerate(bin_counts)],
        )
        self.conn.executemany(
            "INSERT INTO layer_counts(batch_id, layer, count) VALUES (?,?,?)",
            [(batch_id, L, int(c)) for L, c in enumerate(layer_counts)],
        )
        self.conn.commit()
        return batch_id

    def list_batches(self, edge_id=None):
        if edge_id is None:
            return self.conn.execute(
                "SELECT id, edge_id, strategy, n, elapsed_us, work_ratio, created_at "
                "FROM batches ORDER BY id DESC LIMIT 100"
            ).fetchall()
        return self.conn.execute(
            "SELECT id, edge_id, strategy, n, elapsed_us, work_ratio, created_at "
            "FROM batches WHERE edge_id=? ORDER BY id DESC LIMIT 100",
            (edge_id,),
        ).fetchall()

    def get_layers(self, batch_id):
        return self.conn.execute(
            "SELECT layer, count FROM layer_counts WHERE batch_id=? ORDER BY layer",
            (batch_id,),
        ).fetchall()

    def get_bins(self, batch_id):
        return self.conn.execute(
            "SELECT bucket, count FROM bin_counts WHERE batch_id=? ORDER BY bucket",
            (batch_id,),
        ).fetchall()

    def close(self):
        self.conn.close()
