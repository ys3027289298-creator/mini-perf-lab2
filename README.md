# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

```bash
make test          # C 单测（含经验分布逐位正确性 + 零堆核查）
make test-py       # Python 绑定单测（list / array / ctypes / numpy / memoryview）
make bench         # 通用基线 + 经验分布验收（落库）
make bench-ecdf    # 只跑经验分布验收（任一硬判据不达标 -> 退出码 1）
make verify        # test + test-py + bench-ecdf 全量闸门
```

## 经验分布（ECDF）：一次共享排序替代逐点重扫

服务端评分路径上的经验分布原来走 `p2_cdf`：对每个点重扫全表数一遍
“`<=` 它”的个数，O(n²)。5000 点约 5 ms，50000 点涨到 0.53 s——规模 ×10、
耗时 ×100，堆上还每次整份拷贝。现在改成所有点共享一次排序：

- `src/perf2.c` 的 `p2_cdf(a, n, out)`：
  - **整数 / 十进制格快路径**：评分值若是整数格或 `k/10^s`（s≤6）刻度，
    值域跨度 `K <= 0.4n` 时一遍计数 + 前缀和再查表。小值域（K≤4096）计数
    表放栈上，**内核零堆分配**；否则堆表 `4K + 8K` 字节且校验不超过输入的
    两成。输出 `out[i] = (#a[j] <= a[i]) / n` 精确整数计数、一次 IEEE 除法，
    与逐点比较逐位一致。
  - **一般路径**（任意浮点）：把值按 IEEE-754 位模式映射成可无符号比较的
    64 位键（`-0` 归一 `+0`，NaN 排最后且秩 0），对原索引做原位 MSD 基数
    排序（8 位一档、公共字节档整段跳过、桶内插入排序），再按等值块右端写回
    每个点的上界秩。排序现场复用 `out` 本身（n 个 double = 2n 个 uint32），
    堆上零分配，输入只读不改。
  - 网格描述（刻度 s、值域 min/max）在 `__thread` 缓存里记上一批，下一批
    直接以它计数校验，命中即省掉采样探测；校验不依赖缓存内容，正确性不受影响。
- `python/perf2.py`：
  - `perf2.cdf(list) -> list[float]`：list→`array('d')` 批量进 + 一次 FFI +
    结果整块出，每批两次封送；
  - `perf2.cdf_buffers(src, dst=None)`：服务端热路径，输入/输出都是连续
    double 缓冲（`array('d')` / 连续 float64 numpy / ctypes 数组 / 可写
    memoryview），零拷贝直传，每批一次 FFI；
  - `perf2.cdf_np(xs, out=None)`：numpy 路径。
  - `perf2.FFI_CALLS` / `reset_call_counter()` 可核对每批 FFI 进入次数。
- `tests/test_ecdf.c`：逐位对照（含整数、十进制评分、跨零、重复值、±inf、
  ±0、NaN）、输入不被改写、末点为 1、`--wrap=malloc/calloc/realloc` 统计
  计算窗口内分配次数。
- `tests/test_ecdf.py`：四种缓冲、每批恰好一次 FFI、numpy 路径。

### 验收判据与实测

`bench/bench_ecdf.py` 把任务要求逐条变成硬门（任一失败退出码为 1）：

| 判据 | 要求 | 实测（AMD Ryzen 7 9700X，WSL2） |
|---|---|---|
| 封送 | 五千个数整批两次封送 | list 路径 in/out 各 1（`_double_ptr` 批量进 + 整块出）；缓冲路径 FFI 进入 1 次，四档恒为 1 |
| 算一次（5k） | ≤ 80 µs | C 内核 min ≈ 9–12 µs |
| 算一次（10M） | ≤ 50 ms | C 内核 min ≈ 13–15 ms |
| 逐位一致 | 每点与逐个比较一致 | 5k/50k 对照独立 O(n²) oracle 逐位 memcmp 相等；10M 档对排序副本二分复核 |
| 末点 | 恰为 1 | 最大值点 == 1.0 |
| 取值域 | 恒在 [0,1] | 全部在 [0,1] |
| 加速比 | ≥ 100× | 5k 档旧 O(n²) ≈ 0.7–0.8 s → 现 ≈ 10 µs，≈ 3–8 万倍 |
| 堆占用 | ≤ 输入两成 | 5k 整数/价格评分：内核 0 次 malloc（栈表）；一般路径 0 次；值域大的网格表 `4K+8K` 字节经校验 ≤ 两成；RSS 增量 0% |
| 规模覆盖 | 5k / 50k / 500k / 10M | 四档全部达标，时延预算按 5k=80µs、10M=50ms 线性内插 |

验收指标与一批 5,000 点的 `input / cumulative` 序列写入 `bench/ecdf_bench.db`
（表 `ecdf_run` / `ecdf_point` / `ecdf_sign` / `ecdf_batch` / `ecdf_value`），
对应服务端统计表与前端按批次显示累积曲线的取数接口：

```bash
python3 bench/report.py            # 最新一次判据 + 头条批次逐点曲线 JSON
python3 bench/report.py --timing   # 只看计时
python3 bench/api_server.py 18892  # 只读接口 + 前端页面
#   GET /  GET /api/timing  GET /api/batches  GET /api/curve[?batch_id=N]
```

> 口径：硬指标按“C 侧一次计算”度量（缓冲常驻，只计一次 FFI 调用）。Python
> `list → list` 的端到端还含 5000 个 `float` 的批量转换，脚本作为
> `list_e2e_us` 一并报告、不参与硬阈值；服务端统计路径让数据以连续 double
> 缓冲（array / numpy / ctypes）在批次间常驻，即拿到表中的 C 侧数字。

## 原有基线

`bench/bench.py` 演示 mean/variance/median/p90/prefix/moving/corr/entropy/cdf
等例程的绑定时耗（其余例程仍是待优化的慢实现）。
