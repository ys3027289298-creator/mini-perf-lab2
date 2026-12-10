# -*- coding: utf-8 -*-
"""熵统计的只读/写入接口 + 前端仪表盘（标准库实现，无第三方依赖）。

启动：
    python3 bench/entropy_api_server.py [端口，默认 18931]
    ENTROPY_PORT=9000 python3 bench/entropy_api_server.py

接口：
    GET  /                        熵批次仪表盘（bench/entropy_dashboard.html）
    GET  /api/health              健康检查
    GET  /api/batches             统计表里的全部批次（按最近写入倒序）
    GET  /api/batches/<batch_id>  单个批次
    POST /api/batches             提交 {"batch_id": str, "data": [int,...]}，
                                  服务端算熵并落库，返回该行
    GET  /api/gate                读 tests/accept_entropy.py 写出的验收报告
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from entropy_stats import StatsStore, DB_PATH, seed_demo  # noqa: E402

DASHBOARD = os.path.join(HERE, "entropy_dashboard.html")
GATE_REPORT = os.path.join(ROOT, "bench", "entropy_gate_report.json")
DEFAULT_PORT = int(os.environ.get("ENTROPY_PORT", "18931"))

STORE = StatsStore(DB_PATH)
if STORE.count() == 0:
    print("[entropy-api] 统计表为空，先写入演示批次 …", flush=True)
    seed_demo(STORE, verbose=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "EntropyStats/1.0"

    def log_message(self, fmt, *args):  # 安静一点
        sys.stderr.write("[entropy-api] %s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, bytes):
            data = body
        elif isinstance(body, str):
            data = body.encode("utf-8")  # 调用方已序列化好的 JSON/HTML 文本
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            try:
                with open(DASHBOARD, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except OSError as exc:
                self._json(500, {"error": f"dashboard missing: {exc}"})
            return
        if path == "/api/health":
            self._json(200, {"ok": True, "batches": STORE.count(), "db": DB_PATH})
            return
        if path == "/api/batches":
            self._json(200, {"batches": STORE.list_batches(limit=300)})
            return
        if path == "/api/gate":
            try:
                with open(GATE_REPORT, "rb") as f:
                    self._send(200, f.read(), "application/json; charset=utf-8")
            except OSError:
                self._json(200, {"available": False,
                                 "hint": "运行 make accept 生成 bench/entropy_gate_report.json"})
            return
        if path.startswith("/api/batches/"):
            batch_id = path[len("/api/batches/"):]
            row = STORE.get(batch_id)
            if row is None:
                self._json(404, {"error": f"batch not found: {batch_id}"})
            else:
                self._json(200, row)
            return
        self._json(404, {"error": "not found", "path": path})

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/batches":
            self._json(404, {"error": "only POST /api/batches"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            self._json(400, {"error": f"invalid JSON: {exc}"})
            return
        batch_id = payload.get("batch_id")
        data = payload.get("data")
        source = str(payload.get("source", "api"))[:32]
        if not isinstance(batch_id, str) or not batch_id:
            self._json(400, {"error": "batch_id must be a non-empty string"})
            return
        if not isinstance(data, list) or not data:
            self._json(400, {"error": "data must be a non-empty list of ints"})
            return
        try:
            data = [int(x) for x in data]
        except (TypeError, ValueError) as exc:
            self._json(400, {"error": f"data must contain integers: {exc}"})
            return
        try:
            row = STORE.record(batch_id, data, source=source)
        except Exception as exc:  # noqa: BLE001 - 接口层把计算异常回给调用方
            self._json(500, {"error": f"entropy computation failed: {exc}"})
            return
        self._json(201, row)


def main(argv):
    port = DEFAULT_PORT
    if len(argv) > 1:
        try:
            port = int(argv[1])
        except ValueError:
            print(f"端口必须是整数，收到: {argv[1]}")
            return 1
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"熵统计接口: http://127.0.0.1:{port}/  (DB: {DB_PATH}, {STORE.count()} batches)")
    print("Ctrl-C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n停止")
    finally:
        server.server_close()
        STORE.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
