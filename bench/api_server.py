# -*- coding: utf-8 -*-
"""直方图统计的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_server.py [端口，默认 18892]
接口：
  GET /                          前端页面：按批次展示每桶分布与验收状态
  GET /api/timing                规模档 / 桶数档的计时与达标情况
  GET /api/batches               统计批次列表
  GET /api/values?batch_id=N     某批次每个桶的 [lo_edge, hi_edge, count]
                                 （默认最新批次）

数据来自 bench/histogram.db（由 bench/bench_histogram.py 写入）。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report  # noqa: E402

DB_PATH = os.path.join(HERE, "histogram.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>直方图统计</title>
<style>
 body{font-family:system-ui,"Microsoft YaHei",sans-serif;margin:24px;color:#1a2233;background:#f7f8fa}
 h1{font-size:20px;margin:0 0 4px} .sub{color:#667085;font-size:13px;margin-bottom:16px}
 .cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
 .card{background:#fff;border:1px solid #e4e7ec;border-radius:10px;padding:12px 16px;min-width:140px}
 .card .k{font-size:12px;color:#667085} .card .v{font-size:20px;font-weight:650;margin-top:2px}
 .bars{display:flex;align-items:flex-end;gap:4px;height:220px;background:#fff;
       border:1px solid #e4e7ec;border-radius:10px;padding:16px 16px 8px}
 .bar{flex:1;background:#3b6fd4;border-radius:3px 3px 0 0;min-height:2px;position:relative}
 .bar:hover{background:#2a55a8} .bar span{display:none;position:absolute;left:50%;
       transform:translateX(-50%);bottom:calc(100% + 4px);background:#1a2233;color:#fff;
       font-size:11px;padding:2px 6px;border-radius:4px;white-space:nowrap}
 .bar:hover span{display:block}
 table{border-collapse:collapse;background:#fff;width:100%;max-width:760px;margin-top:16px}
 th,td{border:1px solid #e4e7ec;padding:5px 10px;font-size:13px;text-align:right}
 th{background:#f2f4f7} td:first-child,th:first-child{text-align:left}
 .ok{color:#067647}.bad{color:#b42318}
 .scroll{max-height:360px;overflow:auto;border:1px solid #e4e7ec;border-radius:10px}
</style></head><body>
<h1>直方图 · 批次分布</h1>
<div class="sub">服务端统计路径调用 <code>p2_histogram</code>（C，两遍 O(n)，与桶数无关），
结果落 SQLite 统计表 <code>histogram_value</code>，本页通过 <code>/api/values</code> 按批次读取。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="bars" id="bars"></div>
<div class="scroll"><table id="tbl">
 <thead><tr><th>桶</th><th>左边界</th><th>右边界</th><th>计数</th></tr></thead>
 <tbody></tbody></table></div>
<script>
async function get(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
(async()=>{
 try{
  const bid=new URLSearchParams(location.search).get("batch_id");
  const [v,t]=await Promise.all([get("/api/values"+(bid?("?batch_id="+bid):"")),get("/api/timing")]);
  const b=v.batch||{}, vals=v.values||[];
  const timing=t.timing||[];
  const allOk=timing.every(x=>x.ok);
  const worst10m=Math.max(...timing.filter(x=>x.stage==="scale"&&x.n===10000000).map(x=>x.us),0);
  const card=(k,val,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${val}</div></div>`;
  document.getElementById("cards").innerHTML=
    card("批次","#"+(b.batch_id??"-"))+
    card("n / 桶数",(b.n??"-")+" / "+(b.nbins??"-"))+
    card("桶和 / 总数",(vals.reduce((s,x)=>s+x.count,0).toLocaleString())+" / "+(b.total??"-").toLocaleString?.()??b.total)+
    card("10M 最慢档",worst10m?(worst10m/1000).toFixed(2)+" ms":"-")+
    card("验收总状态",allOk?"全部达标":"有未达标",allOk?"ok":"bad");
  const mx=Math.max(1,...vals.map(x=>x.count));
  document.getElementById("bars").innerHTML=vals.map(x=>
    `<div class="bar" style="height:${Math.max(2,100*x.count/mx)}%">
       <span>桶 ${x.bin}: ${x.count} (${x.lo_edge.toFixed(0)}..${x.hi_edge.toFixed(0)})</span></div>`).join("");
  document.querySelector("#tbl tbody").innerHTML=vals.map(x=>
    `<tr><td>${x.bin}</td><td>${x.lo_edge.toFixed(1)}</td><td>${x.hi_edge.toFixed(1)}</td><td>${x.count}</td></tr>`).join("");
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
        if not os.path.exists(DB_PATH):
            return self._send(404, {"error": "histogram.db 不存在，先运行 bench/bench_histogram.py"})
        conn = report.connect(DB_PATH)
        try:
            if u.path == "/api/timing":
                run_id = report.latest_run_id(conn)
                return self._send(200, {"algo": "histogram", "run_id": run_id,
                                        "run": report.run_meta(conn, run_id),
                                        "timing": report.timing(conn, run_id) if run_id else []})
            if u.path == "/api/batches":
                return self._send(200, report.batches(conn))
            if u.path == "/api/values":
                bid = int(q["batch_id"][0]) if "batch_id" in q else report.latest_batch_id(conn)
                meta = report.batch_meta(conn, bid) if bid else None
                if meta is None:
                    return self._send(404, {"error": "批次不存在", "batch_id": bid})
                return self._send(200, {"batch": meta,
                                        "values": report.batch_values(conn, bid)})
        finally:
            conn.close()
        return self._send(404, {"error": "not found", "routes": ["/", "/api/timing",
                                                                  "/api/batches", "/api/values"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18892
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("直方图统计接口: http://127.0.0.1:%d/  (Ctrl+C 停止)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
