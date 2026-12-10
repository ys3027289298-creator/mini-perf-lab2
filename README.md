# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

## 构建与测试

```bash
make test      # 构建 libperf2.so 并运行 C 测试（含 tests/test_prefix.c 前缀和验收）
make bench     # 运行 bench/bench.py：前缀和题面全部判据的验收基准，落库 + JSON
```

也可以只跑前缀和验收：

```bash
python3 bench/bench.py            # 全量（5k / 50k / 500k / 10M 四档 + 负数/混合符号专项）
python3 bench/bench.py --json     # 只输出 JSON
python3 bench/report.py           # 从 bench/prefix_bench.db 读最新结果，输出前端可用 JSON
```

`make MODE=asan test` 可用 AddressSanitizer + UBSan 构建并运行全部 C 测试。

## 前缀和（服务端统计路径）

`p2_prefix_sum`（`src/perf2.c`）是严格顺序的 O(n) 累加：每一步都是普通
IEEE-754 double 加法，舍入序列与 Python 逐项累加 / `itertools.accumulate`
逐位一致；C 侧零分配，数据工作集只有输入 + 输出两份。

Python 绑定（`python/perf2.py`）提供三条入口：

| 入口 | 用途 | 封送 |
| --- | --- | --- |
| `perf2.prefix(list[float]) -> list[float]` | 旧接口，签名不变 | list→`array('d')`（批量进）+ 一次 FFI + 结果 `tolist()`（批量出），每批两次封送 |
| `perf2.prefix_buffers(src, dst=None)` | 服务端热路径/计时 | 接受 ctypes double 数组 / `array('d')` / 连续 numpy float64，零拷贝传指针，每批一次 FFI |
| `perf2.prefix_np(xs, out=None)` | numpy 路径 | 输入输出均为 float64 连续数组时零拷贝 |

`perf2.FFI_CALLS` / `perf2.reset_call_counter()` 可核对每批 FFI 进入次数
（整批路径恒为 1）。

## 验收判据与实测口径

`bench/bench.py` 把任务要求逐条变成硬判据（任一失败退出码为 1）：

1. 五千个数整批只过两次封送：list 路径进/出批量封送钩子各 1 次；缓冲路径
   每批 FFI 进入 1 次（进入 C + 返回 = 两次封送），四档计数与 n 无关。
2. 5,000 个数算一次 ≤ 20 µs（C 内核直调、Python 缓冲包装、无预热单次三个口径）。
3. 10,000,000 个数算一次 ≤ 20 ms。
4. 每一项等于从首项加到那一项（独立顺序参考 + 末项递推核对）。
5. 结果与逐项累加**逐位完全一致**（double 原始字节比较；含随机宽范围、
   极端舍入、全负数、混合符号、零/-0 等用例）。
6. 峰值内存 ≤ 两份输入：C 内核 `--wrap=malloc/calloc/realloc` 计数为 0；
   tracemalloc 核实 Python 侧唯一整份分配是 n×8 字节输出。
7. 5k / 50k / 500k / 10M 四个点走同一条整批路径，时延预算按 5k=20µs、
   10M=20ms 两锚点线性内插，全部达标。
8. 全负数与混合符号两种 5,000 输入都满足封送次数与 20 µs 预算且逐位正确。

验收指标与一批 5,000 点的 `input / cumulative` 序列写入
`bench/prefix_bench.db`（表 `prefix_point` / `prefix_sign` / `prefix_batch`
/ `prefix_value`），`bench/report.py` 以 JSON 输出，对应服务端统计表与
前端按批次显示累加的取数接口。
