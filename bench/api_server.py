# -*- coding: utf-8 -*-
"""经验分布统计的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_server.py [端口，默认 18892]
接口：
  GET /                       前端页面：按接口显示头条批次每一点的累积曲线
  GET /api/timing             四档计时、封送次数、预算与达标情况
  GET /api/batches            统计批次列表
  GET /api/curve[?batch_id=N] 某批次逐点的 input / cumulative（默认最新批次）

数据来自 bench/ecdf_bench.db（由 bench/bench_ecdf.py 写入）。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report  # noqa: E402

DB_PATH = os.path.join(HERE, "ecdf_bench.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>经验分布 · 每批累积曲线</title>
<style>
 body{font-family:system-ui,"Microsoft YaHei",sans-serif;margin:24px;color:#1a2233;background:#f7f8fa}
 h1{font-size:20px;margin:0 0 4px} .sub{color:#667085;font-size:13px;margin-bottom:16px}
 .cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
 .card{background:#fff;border:1px solid #e4e7ec;border-radius:10px;padding:12px 16px;min-width:150px}
 .card .k{font-size:12px;color:#667085} .card .v{font-size:20px;font-weight:650;margin-top:2px}
 table{border-collapse:collapse;background:#fff;width:100%;max-width:640px}
 th,td{border:1px solid #e4e7ec;padding:5px 10px;font-size:13px;text-align:right}
 th{background:#f2f4f7;position:sticky;top:0} td:first-child,th:first-child{text-align:left}
 .scroll{max-height:500px;overflow:auto;border:1px solid #e4e7ec;border-radius:10px}
 .ok{color:#067647}.bad{color:#b42318}
</style></head><body>
<h1>经验分布 · 批次累积曲线</h1>
<div class="sub">每点为“&lt;= 该值”的占比，整批经 <code>p2_cdf</code>（共享一次排序，
整批两次封送）计算，落 SQLite 统计表，本页通过 <code>/api/curve</code> 取数。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="scroll"><table id="tbl"><thead><tr><th>序号 i</th><th>输入值</th><th>累积占比</th></tr></thead>
<tbody></tbody></table></div>
<script>
async function get(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
(async()=>{
 try{
  const [c,t]=await Promise.all([get("/api/curve"),get("/api/timing")]);
  const b=c.batch||{}; const curve=c.curve||[];
  const pts=(t.timing||[]);
  const allOk=(t.timing||[]).every(x=>x.ok)&&(t.signs||[]).every(x=>x.ok);
  const card=(k,v,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${v}</div></div>`;
  document.getElementById("cards").innerHTML=
    card("批次", "#"+(b.batch_id??"-"))+
    card("n", b.n??"-")+
    card("曲线点数", curve.length)+
    card("末点", curve.length? curve[curve.length-1].cumulative.toFixed(6):"-")+
    card("验收总状态", allOk?"全部达标":"有未达标", allOk?"ok":"bad");
  const tb=document.querySelector("#tbl tbody");
  tb.innerHTML=curve.map(d=>`<tr><td>${d.seq}</td><td>${d.input}</td><td>${d.cumulative.toFixed(12)}</td></tr>`).join("");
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

    def _db_missing(self):
        return self._send(404, {"error": "ecdf_bench.db 不存在，先运行 bench/bench_ecdf.py"})

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        if not os.path.exists(DB_PATH):
            return self._db_missing()
        if u.path == "/api/timing":
            con = report.connect(DB_PATH)
            try:
                return self._send(200, {"timing": report.latest_timing(con),
                                        "signs": report.signs(con)})
            finally:
                con.close()
        if u.path == "/api/batches":
            con = report.connect(DB_PATH)
            try:
                rows = con.execute(
                    "SELECT batch_id, run_id, scenario, n, created_at, last_value"
                    " FROM ecdf_batch ORDER BY created_at DESC, batch_id DESC").fetchall()
                return self._send(200, [dict(r) for r in rows])
            finally:
                con.close()
        if u.path == "/api/curve":
            bid = q["batch_id"][0] if "batch_id" in q else None
            con = report.connect(DB_PATH)
            try:
                bid = bid or report.latest_batch_id(con)
                if not bid:
                    return self._send(404, {"error": "还没有批次"})
                return self._send(200, {"batch": report.batch_meta(con, bid),
                                        "curve": report.batch_values(con, bid)})
            finally:
                con.close()
        return self._send(404, {"error": "not found",
                                "routes": ["/", "/api/timing", "/api/batches", "/api/curve"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18892
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("经验分布累积曲线接口: http://127.0.0.1:%d/  (Ctrl+C 停止)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
