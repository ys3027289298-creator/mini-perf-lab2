# -*- coding: utf-8 -*-
"""落桶分层 HTTP 服务。

分层路径（服务端）：
  POST /api/edges                 登记边界与粗层粒度，建立落桶会话（LUT 构建一次）
  POST /api/batches               提交一批数据 -> C 侧落桶 + 细桶计数 + 粗层汇总
                                  桶号写入分层表（SQLite layer_counts/bin_counts）
  GET  /api/batches               列出最近批次
  GET  /api/batches/{id}/layers   看该批每个粗层多少条（前端主用）
  GET  /api/batches/{id}/bins     细桶计数（下钻）
  GET  /                          前端页面

仅用标准库，前端为静态 HTML+JS，按接口拉取每批各层条数。
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "python"))
import numpy as np  # noqa: E402

import bucket as bk  # noqa: E402
from store import Store  # noqa: E402

_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class AppState:
    def __init__(self, db_path):
        self.store = Store(db_path)
        self.sessions = {}          # edge_id -> BucketSession
        self.meta = {}              # edge_id -> (coarse_width, ne)
        self.lock = threading.Lock()
        for edge_id, _name, ne, coarse_width in self.store.list_edges():
            edges = self._load_edges(edge_id)
            self.sessions[edge_id] = bk.BucketSession(edges, typical_n=5000)
            self.meta[edge_id] = (coarse_width, ne)

    def _load_edges(self, edge_id):
        row = self.store.get_edge(edge_id)
        return np.ascontiguousarray(json.loads(row[4]), dtype=np.float64)


class Handler(BaseHTTPRequestHandler):
    state = None                # 由 main 注入

    def log_message(self, fmt, *args):
        sys.stderr.write("[server] " + fmt % args + "\n")

    def _send(self, code, payload, ctype="application/json"):
        body = payload if isinstance(payload, bytes) else json.dumps(
            payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            with open(os.path.join(_WEB, "index.html"), "rb") as f:
                self._send(200, f.read(), ctype="text/html")
            return
        if path == "/api/edges":
            rows = self.state.store.list_edges()
            self._send(200, [{"edge_id": r[0], "name": r[1], "ne": r[2],
                              "coarse_width": r[3]} for r in rows])
            return
        if path == "/api/batches":
            rows = self.state.store.list_batches()
            self._send(200, [self._batch_dict(r) for r in rows])
            return
        if path.startswith("/api/batches/"):
            parts = path.strip("/").split("/")
            # /api/batches/{id}/layers | .../bins
            if len(parts) == 4 and parts[1] == "batches":
                try:
                    batch_id = int(parts[2])
                except ValueError:
                    self._send(400, {"error": "bad batch id"}); return
                if parts[3] == "layers":
                    rows = self.state.store.get_layers(batch_id)
                    self._send(200, {"batch_id": batch_id,
                                     "layers": [{"layer": r[0], "count": r[1]}
                                                for r in rows]})
                    return
                if parts[3] == "bins":
                    rows = self.state.store.get_bins(batch_id)
                    self._send(200, {"batch_id": batch_id,
                                     "bins": [{"bucket": r[0], "count": r[1]}
                                              for r in rows]})
                    return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/edges":
                self._create_edges()
            elif path == "/api/batches":
                self._create_batch()
            else:
                self._send(404, {"error": "not found"})
        except Exception as exc:  # noqa: BLE001 - 统一错误响应
            self._send(400, {"error": str(exc)})

    def _create_edges(self):
        data = self._read_json()
        edges = np.ascontiguousarray(data["edges"], dtype=np.float64)
        coarse_width = int(data.get("coarse_width", 8))
        name = str(data.get("name", "edges"))
        now = time.time()
        edge_id = self.state.store.create_edge(
            name, edges.size, coarse_width, json.dumps(list(edges)), now)
        with self.state.lock:
            self.state.sessions[edge_id] = bk.BucketSession(edges, typical_n=5000)
            self.state.meta[edge_id] = (coarse_width, edges.size)
        self._send(201, {"edge_id": edge_id, "ne": edges.size,
                         "coarse_width": coarse_width})

    def _create_batch(self):
        data = self._read_json()
        edge_id = int(data["edge_id"])
        with self.state.lock:
            sess = self.state.sessions.get(edge_id)
            coarse_width, ne = self.state.meta.get(edge_id, (8, 0))
        if sess is None:
            self._send(404, {"error": "edge_id 不存在"}); return

        values = np.ascontiguousarray(data["values"], dtype=np.float64)
        n = values.size
        out = np.empty(n, dtype=np.int32)
        counts = np.empty(ne + 1, dtype=np.uintp)

        t0 = time.perf_counter()
        plan = sess.apply_counts_into(values, out, counts)
        elapsed_us = (time.perf_counter() - t0) * 1e6

        coarse = bk.layer_counts(counts, coarse_width)
        work_ratio = sess.work_bytes() / (values.nbytes + ne * 8)
        now = time.time()
        batch_id = self.state.store.save_batch(
            edge_id, sess.strategy, n, elapsed_us, work_ratio,
            counts, coarse, now)
        self._send(201, {
            "batch_id": batch_id,
            "strategy": sess.strategy,
            "n": n,
            "elapsed_us": round(elapsed_us, 3),
            "work_ratio": round(work_ratio, 4),
            "layers": [{"layer": i, "count": int(c)}
                       for i, c in enumerate(coarse)],
        })

    @staticmethod
    def _batch_dict(r):
        return {"batch_id": r[0], "edge_id": r[1], "strategy": r[2],
                "n": r[3], "elapsed_us": r[4], "work_ratio": r[5],
                "created_at": r[6]}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "buckets.db"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8077)
    args = ap.parse_args()

    Handler.state = AppState(args.db)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"落桶分层服务监听 http://{args.host}:{args.port} （库 {args.db}）")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        Handler.state.store.close()


if __name__ == "__main__":
    main()
