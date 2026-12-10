# -*- coding: utf-8 -*-
"""服务端分层落桶的端到端测试：起服务、走 API、核对分层计数守恒与桶号正确。

用临时数据库与独立端口，跑完即停。
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
import numpy as np  # noqa: E402
import bucket as bk  # noqa: E402

PORT = 8091
BASE = f"http://127.0.0.1:{PORT}"


def post(path, obj):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(obj).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(req))


def get(path):
    return json.load(urllib.request.urlopen(BASE + path))


def main():
    tmp = tempfile.mkdtemp(prefix="bucket_server_")
    db = os.path.join(tmp, "t.db")
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "server", "app.py"),
         "--db", db, "--port", str(PORT)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(BASE + "/api/edges", timeout=1)
                break
            except urllib.error.URLError:
                time.sleep(0.1)

        rng = np.random.default_rng(11)
        failures = []

        for uniform in (True, False):
            ne = 24
            if uniform:
                edges = np.linspace(0, 1000, ne + 2)[1:-1].tolist()
            else:
                edges = np.sort(np.cumsum(rng.integers(1, 40, ne))).tolist()
            width = 4
            eid = post("/api/edges", {"edges": edges,
                                      "coarse_width": width})["edge_id"]
            values = rng.uniform(-50, 1050, size=3000)
            values[::211] = np.nan
            b = post("/api/batches", {"edge_id": eid,
                                      "values": values.tolist()})
            # 策略路由
            expect_strategy = "uniform" if uniform else "lut"
            if b["strategy"] != expect_strategy:
                failures.append(f"策略 {b['strategy']} != {expect_strategy}")

            # 桶号与纯 Python 参考一致
            want = bk.reference_bucketize(values, np.asarray(edges))
            bins = get(f"/api/batches/{b['batch_id']}/bins")["bins"]
            got = np.zeros(ne + 1, dtype=np.int64)
            for row in bins:
                got[row["bucket"]] = row["count"]
            # 由参考桶号重建计数
            want_counts = np.bincount(want, minlength=ne + 1)
            if not np.array_equal(got, want_counts):
                failures.append(f"uniform={uniform} 细桶计数与参考不一致")

            # 分层：合计守恒 + 等于按 width 手工汇总
            layers = get(f"/api/batches/{b['batch_id']}/layers")["layers"]
            if sum(L["count"] for L in layers) != 3000:
                failures.append(f"uniform={uniform} 分层合计不为 n")
            for L in layers:
                manual = int(want_counts[L["layer"] * width:
                                         (L["layer"] + 1) * width].sum())
                if manual != L["count"]:
                    failures.append(f"uniform={uniform} 层 {L['layer']} 汇总错误")

        # 首页
        html = urllib.request.urlopen(BASE + "/").read().decode()
        if "落桶分层台" not in html:
            failures.append("前端页面缺少标题")

        if failures:
            print("server tests FAIL:")
            for f in failures:
                print("  -", f)
            return 1
        print("server tests: all ok")
        return 0
    finally:
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=5)


if __name__ == "__main__":
    sys.exit(main())
