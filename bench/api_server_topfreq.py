# -*- coding: utf-8 -*-
"""top_freq 统计的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_server_topfreq.py [端口，默认 18892]
接口：
  GET /                      前端页面（按接口显示最新批次的前十高频值）
  GET /api/timing            验收计时与达标情况
  GET /api/batches           统计批次列表
  GET /api/items[?batch_id=N] 某批次的前十（默认最新批次）

数据来自 bench/topfreq_bench.db（由 bench/bench_topfreq.py 写入）。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report_topfreq as report  # noqa: E402

DB_PATH = os.path.join(HERE, "topfreq_bench.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>高频值 Top10 统计</title>
<style>
 body{font-family:system-ui,"Microsoft YaHei",sans-serif;margin:24px;color:#1a2233;background:#f7f8fa}
 h1{font-size:20px;margin:0 0 4px} .sub{color:#667085;font-size:13px;margin-bottom:16px}
 .cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
 .card{background:#fff;border:1px solid #e4e7ec;border-radius:10px;padding:12px 16px;min-width:150px}
 .card .k{font-size:12px;color:#667085} .card .v{font-size:20px;font-weight:650;margin-top:2px}
 table{border-collapse:collapse;background:#fff;width:100%;max-width:720px}
 th,td{border:1px solid #e4e7ec;padding:5px 10px;font-size:13px;text-align:right}
 th{background:#f2f4f7;position:sticky;top:0} td:first-child,th:first-child{text-align:left}
 .scroll{max-height:520px;overflow:auto;border:1px solid #e4e7ec;border-radius:10px}
 .ok{color:#067647}.bad{color:#b42318}
</style></head><body>
<h1>高频值 Top10 · 批次统计</h1>
<div class="sub">数据经 <code>p2_top_freq</code>（O(n) 哈希计数 + 定长最小堆，整批两次封送）计算，
落 SQLite 统计表，本页通过 <code>/api/items</code> 按接口读取。同频按值升序。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="scroll"><table id="tbl"><thead><tr><th>名次</th><th>值 value</th><th>频次 freq</th></tr></thead>
<tbody></tbody></table></div>
<script>
async function get(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
(async()=>{
 try{
  const [m,t]=await Promise.all([get("/api/items"),get("/api/timing")]);
  const b=m.batch||{}; const items=m.items||[];
  const scale=(t.timing||[]).filter(x=>x.stage==="scale");
  const allOk=(t.timing||[]).every(x=>x.ok);
  const card=(k,v,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${v}</div></div>`;
  document.getElementById("cards").innerHTML=
    card("批次", "#"+(b.batch_id??"-"))+
    card("n / 不同值", (b.n??"-")+" / "+(b.distinct??"-"))+
    card("返回项数", items.length)+
    card("规模点达标", scale.length? (scale.every(x=>x.ok)?"全部":"部分"):"-",
         scale.length&&scale.every(x=>x.ok)?"ok":"bad")+
    card("验收总状态", allOk?"全部达标":"有未达标", allOk?"ok":"bad");
  const tb=document.querySelector("#tbl tbody");
  tb.innerHTML=items.map(d=>`<tr><td>${d.rank+1}</td><td>${d.value}</td><td>${d.freq}</td></tr>`).join("");
 }catch(e){document.getElementById("cards").innerHTML=
   `<div class="card"><div class="k bad">${String(e)}</div></div>`;}
})();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        if u.path == "/api/timing":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "topfreq_bench.db 不存在，先运行 bench/bench_topfreq.py"})
            conn = report.connect(DB_PATH)
            try:
                return self._send(200, {"algo": "top_freq", "timing": report.latest_timing(conn)})
            finally:
                conn.close()
        if u.path == "/api/batches":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "topfreq_bench.db 不存在"})
            conn = report.connect(DB_PATH)
            try:
                rows = conn.execute(
                    "SELECT batch_id,ts,n,distinct_c,source,note FROM topfreq_batch "
                    "ORDER BY batch_id DESC").fetchall()
                return self._send(200, [dict(batch_id=r[0], ts=r[1], n=r[2], distinct=r[3],
                                             source=r[4], note=r[5]) for r in rows])
            finally:
                conn.close()
        if u.path == "/api/items":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "topfreq_bench.db 不存在"})
            bid = int(q["batch_id"][0]) if "batch_id" in q else None
            conn = report.connect(DB_PATH)
            try:
                bid = bid or report.latest_batch_id(conn)
                return self._send(200, {"batch": report.batch_meta(conn, bid),
                                        "items": report.batch_items(conn, bid)})
            finally:
                conn.close()
        return self._send(404, {"error": "not found", "routes": ["/", "/api/timing",
                                                                  "/api/batches", "/api/items"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18892
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("高频值 Top10 统计接口: http://127.0.0.1:%d/  (Ctrl+C 停止)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
