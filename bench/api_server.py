# -*- coding: utf-8 -*-
"""最小值统计的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_server.py [端口，默认 18892]
接口：
  GET /                        前端页面（按接口显示最新批次每个样本与批次最小值）
  GET /api/timing              四档验收计时 / 加速比 / 达标情况
  GET /api/shapes              全同 / 递增 / 递减 / 尖峰 专项
  GET /api/batches             统计批次列表
  GET /api/min[?batch_id=N]    某批次的每个 input 与该批最小值（默认最新批次）

数据来自 bench/min_bench.db（由 bench/bench_min.py 写入）。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report_min  # noqa: E402

DB_PATH = os.path.join(HERE, "min_bench.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>批次最小值统计</title>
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
 .ok{color:#067647}.bad{color:#b42318} .mono{font-family:ui-monospace,monospace}
</style></head><body>
<h1>批次最小值 · 统计</h1>
<div class="sub">数据经 <code>p2_min_int</code>（O(n) 单遍 AVX2 归约，整批两次封送）计算，
落 SQLite 统计表，本页通过 <code>/api/min</code> 按接口读取每批的最小值。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="scroll"><table id="tbl"><thead><tr><th>序号 seq</th><th>输入 input</th><th>该批最小值 batch_min</th></tr></thead>
<tbody></tbody></table></div>
<script>
async function get(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
(async()=>{
 try{
  const [m,t]=await Promise.all([get("/api/min"),get("/api/timing")]);
  const b=m.batch||{}; const vals=m.values||[];
  const timing=t.timing||[]; const allOk=timing.every(x=>x.ok)&&(t.shapes||[]).every(x=>x.ok);
  const p5=timing.find(x=>x.n===5000)||{};
  const card=(k,v,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${v}</div></div>`;
  document.getElementById("cards").innerHTML=
    card("批次", "#"+(b.batch_id??"-"))+
    card("样本数 n", b.n??"-")+
    card("批次最小值", b.min_value??"-")+
    card("5k 生产路径", p5.prod_us!=null?p5.prod_us.toFixed(3)+" µs":"-")+
    card("5k 加速比", p5.speedup!=null?Math.round(p5.speedup)+"×":"-")+
    card("验收总状态", allOk?"全部达标":"有未达标", allOk?"ok":"bad");
  const tb=document.querySelector("#tbl tbody");
  tb.innerHTML=vals.map(d=>`<tr><td>${d.seq}</td><td class="mono">${d.input}</td><td class="mono">${d.batch_min}</td></tr>`).join("");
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

    def _need_db(self):
        if os.path.exists(DB_PATH):
            return True
        self._send(404, {"error": "min_bench.db 不存在，先运行 bench/bench_min.py"})
        return False

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        if u.path == "/api/timing":
            if not self._need_db():
                return
            con = report_min.connect(DB_PATH)
            try:
                rid = report_min.latest_run_id(con)
                return self._send(200, {"algo": "min_int",
                                        "run_id": rid,
                                        "timing": report_min.metrics(con, rid) if rid else [],
                                        "shapes": report_min.shapes(con, rid) if rid else []})
            finally:
                con.close()
        if u.path == "/api/shapes":
            if not self._need_db():
                return
            con = report_min.connect(DB_PATH)
            try:
                rid = report_min.latest_run_id(con)
                return self._send(200, report_min.shapes(con, rid) if rid else [])
            finally:
                con.close()
        if u.path == "/api/batches":
            if not self._need_db():
                return
            con = report_min.connect(DB_PATH)
            try:
                rows = con.execute(
                    "SELECT batch_id,ts,n,min_value,source,note FROM min_batch ORDER BY batch_id DESC"
                ).fetchall()
                return self._send(200, [dict(batch_id=r[0], ts=r[1], n=r[2],
                                             min_value=r[3], source=r[4], note=r[5])
                                        for r in rows])
            finally:
                con.close()
        if u.path == "/api/min":
            if not self._need_db():
                return
            bid = int(q["batch_id"][0]) if "batch_id" in q else None
            con = report_min.connect(DB_PATH)
            try:
                bid = bid or report_min.latest_batch_id(con)
                return self._send(200, {"batch": report_min.batch_meta(con, bid),
                                        "values": report_min.batch_values(con, bid)})
            finally:
                con.close()
        return self._send(404, {"error": "not found",
                                "routes": ["/", "/api/timing", "/api/shapes",
                                           "/api/batches", "/api/min"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18892
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("serving on http://127.0.0.1:%d" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
