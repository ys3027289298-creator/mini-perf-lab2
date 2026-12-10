# mini-perf-lab2

聚合与统计，六十余个慢实现模板 + C 实现 + ctypes 绑定 + 基线。

本分支的任务是**熵（Shannon entropy, bits）的性能与精度改造**：
旧 `p2_entropy` 对每个符号重新全量扫描（外加 O(n²) 去重），
5k→50k 耗时 6.2 ms→600 ms 级、超线性上涨，而真正的除法/取对数只占千分之一。
新实现改为**单遍频表**，并打通「服务端统计路径 → SQLite 统计表 → HTTP 接口 → 前端仪表盘」。

## 构建与验收

```bash
make test      # 构建并运行 C 测试（含熵的逐符号参考对拍与断言，失败返回非零）
make accept    # 构建并运行 tests/accept_entropy.py：八条验收标准（见下）
make bench     # 运行 bench/bench.py（n=5000 的各模板计时，熵不再报错）
make serve     # 启动熵统计接口与仪表盘 http://127.0.0.1:18931/
```

`make test MODE=asan` 可在 AddressSanitizer+UBSan 下构建运行。

### 验收标准（`tests/accept_entropy.py`，当前 40 项检查全过）

| # | 标准 | 实测（本机 AMD Ryzen 7 9700X，含并行负载） |
|---|------|-------------------------------------------|
| 1 | 5000 个数整批只过两次封送 | 一次 C 调用；numpy int32 / `array('i')` 零拷贝直传指针，间谍检查调用数 `[5000]`、指针相等 |
| 2 | 5000 个数算一次 ≤ 80 µs | 连续缓冲最佳 **≈ 7 µs**；普通 list 端到端（含批量转换）≈ 54 µs |
| 3 | 1000 万个数 ≤ 50 ms | 模 1000 批次最佳 **≈ 11 ms**（≈ 1.1 ns/元素） |
| 4 | 与逐符号累加差不超过最后一位 | 同公式、同首次出现顺序，直接路径**逐位相同**；120 组模糊对拍最差 6.2e-14 |
| 5 | 全部相同输入算出来是零 | `p2_entropy` 对 `span==1` 直接返回 `+0.0`，多规模严格 `== 0.0` |
| 6 | 堆占用 ≤ 输入的三倍 | C 侧分配记账：模1000@10M 峰值 8 KB；全不同@10M（直接表上限）80 MB = 2× 输入（限 120 MB）；宽值域基数路径同为 80 MB |
| 7 | 5k / 50k / 500k / 10M 四点达标 | 最佳 7.2 µs / 51.9 µs / 504 µs / 10.8 ms，预算按 80 µs@5k 与 50 ms@10M 线性插值（80 / 305 µs / 2.55 ms / 50 ms） |
| 8 | 单一符号、所有符号各不同两种输入都满足第 4 条 | 常数批 n∈{1..1e6} 严格零；全不同 n∈{1..50k} 与逐符号参考逐位一致 |

报告写入 `bench/entropy_gate_report.json`，仪表盘 `/api/gate` 读取。

## 实现要点

- `src/perf2.c` 中 `p2_entropy` / `p2_entropy_ex`（`include/perf2.h`）：
  - 一遍求 min/max；值域跨度 `span <= n` 走**直接计数表 + 首次出现顺序表**
    （`uint32_t` 计数，验收规模 ≤ 1e7 远小于 2³²）；
    任意 int32 宽值域走 **11/11/10 三路 LSD 基数排序副本 + 游程计数**兜底。
  - 累加沿用旧公式 `h -= p * (log(p) / log(2.0))` 与首次出现顺序；
    单项按计数 `c` 记忆化（开放寻址小缓存），`log/div` 只在不同计数取值上发生
    （不同计数取值数至多 O(√n)）；相邻相同计数走快路径。
  - 暂存峰值记账 `p2_entropy_mem_reset/peak/live`，供第 6 条核对。
  - 所有暂存 ≤ 8n 字节（两块 4 字节数组），即 ≤ 2× 输入字节（输入为 4n 字节）。
- `python/perf2.py`：修正旧绑定把 `p2_entropy` 误配成 `double*` 参数导致的
  `ArgumentError`；`entropy(xs)` / `entropy_detail(xs)` 对 numpy int32、
  `array('i')`、ctypes 数组、可缓冲对象零拷贝，普通 list/tuple 用标准库
  `array('i')` 一次性批量转换；每批只发起一次 C 调用。

## 服务端统计路径

- `bench/entropy_stats.py`：`StatsStore` 把每批 `(batch_id, n, symbols,
  entropy_bits, entropy_nats, elapsed_ms, source, created_at)` upsert 进
  SQLite 表 `batch_entropy`（默认 `bench/entropy_stats.db`，`ENTROPY_DB` 可覆盖）。
  - `python3 bench/entropy_stats.py seed` 写入字母表梯度
    k∈{1,2,4,8,16,64,256,1000}、四个规模点与 `special-distinct-5000` 共 13 批。
- `bench/entropy_api_server.py`（标准库 `http.server`，默认端口 18931）：
  - `GET /` 仪表盘 `bench/entropy_dashboard.html`（四规模点状态卡 + 熵条形图 + 统计表，
    含悬停提示、深色模式、15s 自动刷新）；
  - `GET /api/batches`、`GET /api/batches/<id>`、`POST /api/batches`、`GET /api/gate`。

```bash
python3 bench/entropy_stats.py seed
python3 bench/entropy_api_server.py 18931
# 浏览器打开 http://127.0.0.1:18931/
curl -s http://127.0.0.1:18931/api/batches
```

## 目录

```
include/perf2.h          C 接口（含 p2_entropy_ex 与堆记账）
src/perf2.c              六十余个慢实现模板 + 新的 O(n) 熵引擎
python/perf2.py          ctypes 绑定（零拷贝批量缓冲）
tests/test_perf2.c       C 测试 + 熵断言（make test）
tests/accept_entropy.py  八条验收标准（make accept）
bench/bench.py           原 n=5000 模板计时基线（make bench）
bench/entropy_stats.py   服务端统计路径 + SQLite
bench/entropy_api_server.py / entropy_dashboard.html  接口与前端
```
