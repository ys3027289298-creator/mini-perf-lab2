# -*- coding: utf-8 -*-
"""分组计数统计的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_group.py [端口，默认 18892]
接口：
  GET /                       前端页面（按接口显示最新批次每组的键与计数）
  GET /api/timing             验收计时与达标情况
  GET /api/batches            统计批次列表
  GET /api/groups[?batch_id=N] 某批次的每组计数（默认最新批次）

数据来自 bench/group_bench.db（由 bench/bench_group_count.py 写入）。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report_group as report  # noqa: E402

DB_PATH = os.path.join(HERE, "group_bench.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>分组计数统计</title>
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
<h1>分组计数 · 批次统计</h1>
<div class="sub">数据经 <code>p2_group_count</code>（O(n) C 哈希表，整批两次封送）计算，
落 SQLite 统计表，本页通过 <code>/api/groups</code> 按接口读取。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="scroll"><table id="tbl"><thead><tr><th>键 key</th><th>计数 cnt</th></tr></thead>
<tbody></tbody></table></div>
<script>
async function get(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
(async()=>{
 try{
  const [g,t]=await Promise.all([get("/api/groups"),get("/api/timing")]);
  const b=g.batch||{}; const rows=g.groups||[];
  const allOk=(t.timing||[]).every(x=>x.ok);
  const card=(k,v,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${v}</div></div>`;
  document.getElementById("cards").innerHTML=
    card("批次", "#"+(b.batch_id??"-"))+
    card("n / 值种类", (b.n??"-")+" / "+(b.kinds??"-"))+
    card("组数", rows.length)+
    card("计数总和", rows.reduce((a,x)=>a+x.cnt,0))+
    card("验收总状态", allOk?"全部达标":"有未达标", allOk?"ok":"bad");
  const tb=document.querySelector("#tbl tbody");
  tb.innerHTML=rows.map(d=>`<tr><td>${d.key}</td><td>${d.cnt}</td></tr>`).join("");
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
                return self._send(404, {"error": "group_bench.db 不存在，先运行 bench/bench_group_count.py"})
            conn = report.connect(DB_PATH)
            try:
                return self._send(200, {"algo": "group_count", "timing": report.latest_timing(conn)})
            finally:
                conn.close()
        if u.path == "/api/batches":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "group_bench.db 不存在"})
            conn = report.connect(DB_PATH)
            try:
                rows = conn.execute(
                    "SELECT batch_id,ts,n,kinds,groups,source,note FROM group_batch ORDER BY batch_id DESC"
                ).fetchall()
                return self._send(200, [dict(batch_id=r[0], ts=r[1], n=r[2], kinds=r[3],
                                             groups=r[4], source=r[5], note=r[6]) for r in rows])
            finally:
                conn.close()
        if u.path == "/api/groups":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "group_bench.db 不存在"})
            bid = int(q["batch_id"][0]) if "batch_id" in q else None
            conn = report.connect(DB_PATH)
            try:
                bid = bid or report.latest_batch_id(conn)
                return self._send(200, {"batch": report.batch_meta(conn, bid),
                                        "groups": report.batch_groups(conn, bid)})
            finally:
                conn.close()
        return self._send(404, {"error": "not found", "routes": ["/", "/api/timing",
                                                                  "/api/batches", "/api/groups"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18892
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("分组计数统计接口: http://127.0.0.1:%d/  (Ctrl+C 停止)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
