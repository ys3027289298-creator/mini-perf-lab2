# -*- coding: utf-8 -*-
"""卡方拟合优度结论的只读接口 + 极简前端页面（标准库实现，无第三方依赖）。

启动：python3 bench/api_server.py [端口，默认 18892]
接口：
  GET /                       前端页面（最新批次的结论 + 逐桶 O/E/贡献）
  GET /api/timing             验收计时与达标情况
  GET /api/conclusion[?batch_id=N]  某批次的统计量/自由度/结论
  GET /api/stat[?batch_id=N]  某批次的逐桶观测/期望/贡献

数据来自 bench/chi_bench.db（由 bench/bench_chi.py 写入）。
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import report  # noqa: E402

DB_PATH = os.path.join(HERE, "chi_bench.db")

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>卡方拟合优度</title>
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
<h1>卡方拟合优度 · 最新批次</h1>
<div class="sub">数据经 <code>p2_chi_square</code>（Σ(O−E)²/E，E=0 桶跳过）计算，
落 SQLite 统计表，本页通过 <code>/api/conclusion</code> 与 <code>/api/stat</code> 读取。</div>
<div class="cards" id="cards"><div class="card"><div class="k">加载中…</div></div></div>
<div class="scroll"><table id="tbl"><thead><tr><th>桶 i</th><th>观测 O</th><th>期望 E</th>
<th>贡献 (O−E)²/E</th></tr></thead><tbody></tbody></table></div>
<script>
async function j(u){const r=await fetch(u);if(!r.ok)throw new Error(u+" "+r.status);return r.json();}
(async()=>{
 try{
  const [c,s,t]=await Promise.all([j("/api/conclusion"),j("/api/stat"),j("/api/timing")]);
  const concl=c.conclusion||{}; const rows=s.stat||[];
  const allOk=(t.timing||[]).every(x=>x.ok);
  const rejected=(concl.note||"").startsWith("偏离");
  const card=(k,v,cls)=>`<div class="card"><div class="k">${k}</div><div class="v ${cls||""}">${v}</div></div>`;
  document.getElementById("cards").innerHTML=
    card("批次", "#"+(c.latest_batch_id??"-"))+
    card("桶数 / 自由度", rows.length+" / "+(concl.df??"-"))+
    card("统计量", (concl.stat??0).toFixed(3))+
    card("跳过的 E=0 桶", concl.skipped??"-")+
    card("结论", rejected?"拒绝 H0":"接受 H0", rejected?"bad":"ok")+
    card("80us 验收", allOk?"全部达标":"有未达标", allOk?"ok":"bad");
  document.getElementById("tbl").querySelector("tbody").innerHTML=
    rows.map(d=>`<tr><td>${d.idx}</td><td>${d.obs}</td><td>${d.exp}</td>
      <td>${d.contrib.toFixed(6)}</td></tr>`).join("");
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
            return self._send(404, {"error": "chi_bench.db 不存在，先运行 bench/bench_chi.py"})
        conn = report.connect(DB_PATH)
        try:
            if u.path == "/api/timing":
                return self._send(200, {"algo": "chi_square", "timing": report.latest_timing(conn)})
            if u.path in ("/api/conclusion", "/api/stat"):
                bid = int(q["batch_id"][0]) if "batch_id" in q else report.latest_batch_id(conn)
                payload = {"latest_batch_id": bid}
                if u.path == "/api/conclusion":
                    payload["conclusion"] = report.conclusion(conn, bid)
                else:
                    payload["stat"] = report.stat_rows(conn, bid)
                return self._send(200, payload)
        finally:
            conn.close()
        return self._send(404, {"error": "not found",
                                "routes": ["/", "/api/timing", "/api/conclusion", "/api/stat"]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18892
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("卡方拟合优度接口: http://127.0.0.1:%d/  (Ctrl+C 停止)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
