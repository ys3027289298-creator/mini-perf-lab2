# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

## 构建与测试

```bash
make test                     # C 单测：通用例程 + 直方图验收（含零堆分配核查）
make test-py                  # Python 绑定验收：直方图全部判据（硬阈值，不达标非零退出）
make bench                    # bench/bench.py 通用基线 + 直方图专项验收并落库
make bench-histogram          # 只跑直方图验收基准
make verify                   # test + test-py + bench-histogram
make MODE=asan test           # AddressSanitizer + UBSan 构建并运行全部 C 测试
```

## 直方图（服务端统计路径）

旧实现是 O(n·桶数)：**每落一个点都把整份数据的两端重扫一遍**，桶数越少
重复越狠——20 桶和 10 桶耗时几乎一样（都约等于 O(n²) 的重复扫描），
1 万点数下来要 0.5–1 ms，其中大头还在 Python 侧逐元素封送。现在：

### C 内核 `p2_histogram`（`src/perf2.c`）

- **两遍 O(n)，与桶数无关**：第一遍扫一次把 `lo/hi` 扩成实际两端 `mn/mx`，
  第二遍每个点只做一次映射落桶。无论 4 桶还是 1024 桶都只过两遍输入。
- **落桶判据逐位不变**：仍是
  `trunc((a[i]-mn)/(mx-mn)*(nbins-1)+0.5)`，越界夹到 `nbins-1`；整数先转
  double 再相减，避免 `INT_MIN/INT_MAX` 相减溢出。
- **窄值域查表**：`mx-mn+1 <= 8192` 且 `n >= 2×值域` 时，对每个可能的值只
  算一次桶号（表项与逐点公式同构），第二遍只查表 + 计数。表在栈上，最多
  16 KiB，**不占堆**。
- **零堆分配**：除调用方给的 `bins` 输出外不申请任何内存，`--wrap=malloc`
  计数为 0（`tests/test_histogram.c`）。
- **修掉两处越界**：`nbins == 0` 时旧实现会写 `bins[-1]`；宽值域下
  `int` 相减溢出在 `lo=-2^31, hi=2^31-1` 上是未定义行为。两者都已消除，
  退化输入（全相等、`lo > hi`、`n = 0`）语义明确。

### Python 绑定（`python/perf2.py`）

- `hist(xs, nbins, lo, hi, out=None)`：整块一次 FFI 进 C、结果整块出 C，
  **一批只过两次封送**；numpy 输入零拷贝，传入 `out` 缓冲时输出也零拷贝
  写回。`hist_list(...)` 保留旧接口返回 `list`。
- `perf2.FFI_CALLS` / `reset_call_counter()` 可核对每批 FFI 进入次数。
- 普通 list 输入也只有一次 numpy 批量转换，没有 Python 元素级循环。

### 验收判据与实测（本机 AMD Ryzen 7 9700X / WSL2）

`tests/accept_histogram.py` 与 `bench/bench_histogram.py` 把题面逐条变成硬判据
（任一失败退出码 1）：

| # | 判据 | 实测 |
|---|---|---|
| 1 | 一万个数整批只过两次封送 | 每批 FFI 进入 C 恰好 1 次（进+出=两次） |
| 2 | 一万个数落 20 桶 ≤ 50 µs | 约 13–17 µs |
| 3 | 一千万个数落桶 ≤ 30 ms | 10–22 ms（宽值域最慢） |
| 4 | 每桶计数与逐个判断完全一致 | 与独立逐点参考逐桶相等 |
| 5 | 各桶计数之和 == 总数 | 各档均成立 |
| 6 | 落桶堆占用 ≤ 输入两成 | C 内核零堆分配；包装层峰值约 2 KB |
| 7 | 10^4 .. 10^7 逐档达标 | 四档 × 三种值域全部通过 |
| 8 | 桶数 4..1024 逐档满足 2/4/5 | 9 档全部通过 |

> 时延预算按题面两个锚点（10k=50 µs、10M=30 ms）线性内插；10M 档按
> "C 侧一次计算、缓冲常驻"度量，Python 侧整块 numpy 包装在最慢的宽值域
> 档约多 1–2 ms，仍在 30 ms 内。

### 落库与接口

验收计时写入 `bench/histogram.db`（`histogram_run` / `histogram_point` /
`histogram_nbins`），统计批次与每桶计数写入 `histogram_batch` /
`histogram_value`：

```bash
python3 bench/report.py                 # 指标 + 最新批次每桶分布（JSON）
python3 bench/report.py --timing        # 只看计时达标行
python3 bench/api_server.py 18892       # 只读接口 + 前端页面
#   GET /api/timing  GET /api/batches  GET /api/values[?batch_id=N]  GET /
```

## 原有基线

`bench/bench.py` 仍演示 mean/variance/median/p90/prefix/moving/corr/entropy
等例程的旧绑定耗时。
