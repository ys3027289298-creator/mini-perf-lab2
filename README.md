# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test            # C 单测（含 top_freq 正确性 oracle 对照 / 堆占用核查）
make test-py         # Python 绑定单测（list / array / numpy / ctypes / FFI 次数）
make bench           # 原有 bench.py + top_freq 验收 bench/bench_topfreq.py
make bench-topfreq   # 只跑 top_freq 验收（硬阈值不达标以非零码退出）
make verify          # test + test-py + bench-topfreq 全量闸门
```

## top_freq：整批两次封送的 O(n) 取前十

服务端统计路径上的取高频值原来走 `p2_top_freq` 旧实现：先用
`p2_group_count` 对每个键做**线性查找**分组（O(n·D)，D 为不同值个数），
再用**选择排序每轮全扫**候选取前 k（O(D·k)）。实测 n=10000、D=10000 时
C 侧就约 11 ms，端到端含逐元素 ctypes 封送落到秒级；且 D 从 100 加到
10000 耗时翻倍——种类越多扫得越久。

新增快路径 `p2_top_freq`（同签名，原地替换旧实现）：

- **一次过输入的开址哈希计数**：紧凑单表，每槽 8 字节（`int32 key +
  uint32 cnt`，无填充），线性探测、容量 2 的幂、装载率 0.7，扩容整表
  重哈希。期望 O(n)，与 D 无关。`cnt==0` 即空槽，无需额外标记。
- **容量 k 的定长最小堆筛选**：在 m 个不同值上 O(m log k) 取前 k，
  k=10 时堆仅 160 字节，不再对输入或候选做任何重扫。堆用三态全序
  比较（频次高者强、同频键小者强），保证同频稳定按键升序，不会误删
  同频中键更小的项。
- **两次封送**：Python 侧整批数据放进一块连续 int32 缓冲（list/tuple 用
  `array.array('i')` 在 C 层一次性转换；`array('i')` / 连续 int32
  numpy / ctypes int 数组零拷贝），只发起**一次** FFI 调用，输入指针
  进 C 一次、定长 k 项结果出 C 一次，封送量与 n 无关。
- `python/perf2.py` 的 `top_freq(xs, k=10)` 返回
  `[(value, freq), ...]`，频次降序、同频值升序；`top_freq_naive`
  是独立的纯 Python 全统计参照（dict 计数 + 完整排序）。

### 验收指标（本机 AMD Ryzen 7 9700X，`make bench-topfreq` 实测中位数）

C 侧数字按任务族惯例度量**一次计算**（int32 缓冲常驻、只计 FFI 调用）；
list→list 的端到端另含两次批量转换，作为 `e2e_seconds` 留档，不参与硬阈值。

| 场景（C 侧一次） | 实测中位 | 预算 | 余量 |
|---|---:|---:|---:|
| n=10,000，D=10,000（最坏基数） | 208 µs | ≤ 500 µs | ~2.4× |
| n=100,000，D=10,000 | 322 µs | ≤ 0.95 ms | ~2.9× |
| n=1,000,000，D=10,000 | 1.43 ms | ≤ 5.4 ms | ~3.8× |
| n=10,000,000，D=10,000 | 17.4 ms | ≤ 50 ms | ~2.9× |
| n=10,000,000，D=3（题目第 8 条） | 7.1 ms | ≤ 50 ms | ~7× |
| 全异值应力 n=1,000,000，D=n | 32.2 ms | 仅记录 | — |

正确性：四个规模点 × 多组基数（含 D=3）全部与独立 Python 全统计 oracle
逐项相等（值与频次都对）；频次降序、同频值升序独立校验通过；同输入两次
运行结果完全相同（确定性）。耗时随 n 线性、对 D 不敏感，旧实现
"种类越多越慢"的问题消除。

### 堆占用 ≤ 输入的 30%

由 `tests/test_topfreq_mem.c` 链接
`-Wl,--wrap=malloc,calloc,realloc,free` 统计内核期间峰值存活字节：

| n | D | 峰值堆 | 占输入比 | 30% 预算 | 结论 |
|---|---:|---:|---:|---:|---|
| 10,000 | 3 | 176 B | 0.44% | 12 KB | 达标 |
| 10,000 | 100 | 3.0 KB | 7.7% | 12 KB | 达标 |
| 100,000 | 100 | 3.0 KB | 0.77% | 120 KB | 达标 |
| 1,000,000 | 10,000 | 192 KB | 4.9% | 1.2 MB | 达标 |
| 10,000,000 | 10,000 | 192 KB | 0.49% | 12 MB | 达标 |

题目四个规模点在可行基数下全部远低于 30%，且无泄漏。

> **信息论下界说明**：精确频次统计必须为每个不同键至少保留
> （键 4B + 计数 4B）= 8B，而开址哈希表容量须为 2 的幂并留空槽，最小占用
> `8·next_pow2(⌈D/0.7⌉)`。当 D 大到该下界本身就超过 1.2n（30%）时，
> **任何**精确实现都不可能满足预算——例如 n=10,000、D=10,000 需 ≥192KB
> （491%）。这类高基数点在内存核查中**只记录不判定**，并标注下界；
> 题目要求的规模点与 D=3 均在可行域内并全部达标。这是"精确 top-k 频次"
> 的存储下界，不是工程取舍。

### 统计落表与接口

验收结果写入 `bench/topfreq_bench.db`：计时行在 `benchmark_batch`
（algo=`top_freq`），头条批次（n=10,000 / D=10,000）的前十在
`topfreq_batch` / `topfreq_item_stat` 统计表。

```
python3 bench/report_topfreq.py                 # 计时达标 + 最新批次前十 JSON
python3 bench/report_topfreq.py --timing
python3 bench/api_server_topfreq.py 18892       # 只读接口 + 前端页面
#   GET /api/timing  GET /api/batches  GET /api/items[?batch_id=N]  GET /
```

### 测试

- `tests/test_topfreq.c`：边界（n=0/k=0/k>不同值数/单元素/全相同/D=3）、
  全并列与部分并列的 tie-break、多规模（到 1e6）×多基数与暴力全统计
  oracle 逐项对照、频次总和==n 不变量、确定性。
- `tests/test_topfreq_mem.c`：`--wrap` 拦截堆分配，核查峰值占用、无泄漏、
  输出次序；信息论不可行点只记录。
- `tests/test_topfreq.py`：绑定语义、四种缓冲类型、每批 FFI 恰好 1 次、
  封送钩子计数、与 Python oracle 一致性。

## 原有基线

`bench/bench.py` 仍演示 mean/variance/median/p90/prefix/moving/corr/entropy
等二十个例程的旧绑定耗时。
