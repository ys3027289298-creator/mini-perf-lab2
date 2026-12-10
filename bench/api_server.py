# -*- coding: utf-8 -*-
"""等值计数统计的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_server.py [端口，默认 18893]
接口：
  GET /                       前端页面（按接口显示最新统计运行里每批多少条）
  GET /api/timing             验收计时与达标情况
  GET /api/runs               统计运行列表
  GET /api/counts[?run_id=N]  某运行的每批计数（默认最新运行）

数据来自 bench/count_bench.db（由 bench/bench_count.py 写入）。
对应任务卡的服务端统计路径：计数在服务端跑 C 快路径，结果落统计表，
前端按接口看每批多少条。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report  # noqa: E402

DB_PATH = os.path.join(HERE, "count_bench.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>等值计数 · 批次统计</title>
<style>
 body{font-family:system-ui,"Microsoft YaHei",sans-serif;margin:24px;color:#1a2233;background:#f7f8fa}
 h1{font-size:20px;margin:0 0 4px} .sub{color:#667085;font-size:13px;margin-bottom:16px;line-height:1.6}
 code{background:#eef1f5;border-radius:4px;padding:1px 5px;font-size:12px}
 .cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
 .card{background:#fff;border:1px solid #e4e7ec;border-radius:10px;padding:12px 16px;min-width:150px}
 .card .k{font-size:12px;color:#667085} .card .v{font-size:20px;font-weight:650;margin-top:2px}
 .grid{display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start}
 table{border-collapse:collapse;background:#fff;width:100%;max-width:760px}
 th,td{border:1px solid #e4e7ec;padding:5px 10px;font-size:13px;text-align:right}
 th{background:#f2f4f7;position:sticky;top:0} td:first-child,th:first-child{text-align:left}
 .scroll{max-height:560px;overflow:auto;border:1px solid #e4e7ec;border-radius:10px}
 .ok{color:#067647}.bad{color:#b42318}.mut{color:#667085}
 h2{font-size:15px;margin:0 0 8px}
 .timing{max-width:900px;margin-top:20px}
 .bar{height:6px;background:#e4e7ec;border-radius:3px;overflow:hidden;margin-top:3px}
 .bar>i{display:block;height:100%;background:#12b76a}
</style></head><body>
<h1>等值计数 · 服务端批次统计</h1>
<div class="sub">计数经 <code>p2_count_eq</code>（AVX2 扫描 + 标量兜底，零堆分配）与
<code>p2_count_batches</code>（整批一次 FFI、两次封送）计算，落 SQLite 统计表，
本页通过 <code>/api/counts</code> 按接口读取每批命中条数。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="grid">
 <div>
  <h2>每批计数（最新运行 <span id="rid"></span>）</h2>
  <div class="scroll"><table id="tbl"><thead><tr>
    <th>批次 #</th><th>记录数 n</th><th>目标值 v</th><th>命中数</th><th>占比</th>
  </tr></thead><tbody></tbody></table></div>
 </div>
 <div class="timing">
  <h2>验收计时（最近一次各阶段）</h2>
  <div class="scroll"><table id="ttbl"><thead><tr>
    <th>阶段</th><th>规模 n/b</th><th>C 中位</th><th>预算</th><th>加速比</th><th>封送</th><th>状态</th>
  </tr></thead><tbody></tbody></table></div>
 </div>
</div>
<script>
async function get(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
const fmt=(x,d=2)=>x==null?"-":(x>=1000?x.toFixed(d):x.toFixed(d));
(async()=>{
 try{
  const [c,t]=await Promise.all([get("/api/counts"),get("/api/timing")]);
  const run=c.run||{}; const counts=c.counts||[]; const tot=c.totals||{};
  document.getElementById("rid").textContent="#"+(run.run_id??"-");
  const card=(k,v,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${v}</div></div>`;
  const allTimingOk=(t.timing||[]).every(x=>x.ok);
  document.getElementById("cards").innerHTML=
    card("统计运行", "#"+(run.run_id??"-"))+
    card("批次数", run.n_batches??counts.length)+
    card("总记录数", (tot.total_records??run.total_records??0).toLocaleString())+
    card("总命中数", (tot.total_hits??0).toLocaleString())+
    card("整批 FFI 次数", run.ffi_calls??"-", (run.ffi_calls===1?"ok":"bad"))+
    card("验收总状态", allTimingOk?"全部达标":"有未达标", allTimingOk?"ok":"bad");
  const tb=document.querySelector("#tbl tbody");
  tb.innerHTML=counts.map(d=>{
    const pct=(d.ratio*100).toFixed(2)+"%";
    return `<tr><td>${d.bidx}</td><td>${d.n.toLocaleString()}</td><td>${d.target}</td>`+
           `<td><b>${d.hits}</b></td><td>${pct}</td></tr>`;
  }).join("");
  const tt=document.querySelector("#ttbl tbody");
  const us=x=>x==null?"-":(x*1e6>=1000?(x*1e3).toFixed(3)+" ms":(x*1e6).toFixed(2)+" µs");
  tt.innerHTML=(t.timing||[]).map(x=>{
    const scale=x.n?x.n:(x.b?x.b:0);
    return `<tr><td>${x.stage}</td><td>${scale.toLocaleString()}</td>`+
      `<td>${us(x.seconds_s)}</td><td>${x.budget_s?us(x.budget_s):"-"}</td>`+
      `<td>${x.speedup?x.speedup.toFixed(1)+"×":"-"}</td>`+
      `<td>${x.crossings??"-"}</td>`+
      `<td class="${x.ok?"ok":"bad"}">${x.ok?"PASS":"FAIL"}</td></tr>`;
  }).join("");
 }catch(e){
  document.getElementById("cards").innerHTML=
    `<div class="card"><div class="k bad">${String(e)}<br>先运行 python3 bench/bench_count.py</div></div>`;
 }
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
                return self._send(404, {"error": "count_bench.db 不存在，先运行 bench/bench_count.py"})
            conn = report.connect(DB_PATH)
            try:
                return self._send(200, {"algo": "count_eq/count_batches",
                                        "timing": report.latest_timing(conn)})
            finally:
                conn.close()
        if u.path == "/api/runs":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "count_bench.db 不存在"})
            conn = report.connect(DB_PATH)
            try:
                rows = conn.execute(
                    "SELECT batch_id,ts,source,note,n_batches,per_n,total_records,ffi_calls"
                    " FROM count_run ORDER BY batch_id DESC").fetchall()
                return self._send(200, [dict(run_id=r[0], ts=r[1], source=r[2], note=r[3],
                                             n_batches=r[4], per_n=r[5], total_records=r[6],
                                             ffi_calls=r[7]) for r in rows])
            finally:
                conn.close()
        if u.path == "/api/counts":
            if not os.path.exists(DB_PATH):
                return self._send(404, {"error": "count_bench.db 不存在"})
            rid = int(q["run_id"][0]) if "run_id" in q else None
            conn = report.connect(DB_PATH)
            try:
                rid = rid or report.latest_run_id(conn)
                if rid is None:
                    return self._send(200, {"run": None, "counts": [], "totals": None})
                counts, totals = report.run_counts(conn, rid)
                return self._send(200, {"run": report.run_meta(conn, rid),
                                         "counts": counts, "totals": totals})
            finally:
                conn.close()
        return self._send(404, {"error": "not found", "routes": ["/", "/api/timing",
                                                                  "/api/runs", "/api/counts"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[count-api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18893
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("等值计数统计接口: http://127.0.0.1:%d/  (Ctrl+C 停止)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
