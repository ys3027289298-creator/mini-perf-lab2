# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

```bash
make test          # C 单测：test_perf2（原有例程）+ test_count（计数正确性）
                   #         + test_count_mem（--wrap 核查计数内核零堆分配）
make test-py       # Python 绑定单测 tests/test_count.py（9 项，含四种缓冲类型/封送次数）
make bench         # 原有 bench/bench.py 基线 + 计数验收 bench/bench_count.py
make bench-count   # 只跑等值计数验收（六条硬线，任一不达标以非零码退出）
make verify        # test + test-py + bench-count 全量闸门
make MODE=asan test   # AddressSanitizer + UBSan 构建并跑全部 C 测试
python3 bench/report.py            # 从 count_bench.db 读计时与每批计数 JSON
python3 bench/api_server.py 18893  # 只读接口 + 前端页面（每批多少条）
```

## 等值计数：整批两次封送的 C 快路径（count_eq / count_batches）

任务卡口径：五千个数里数某个值出现几次，Python 逐个判断约 **80 µs**，
C 内核一遍约 **2 µs**（≈40×）；但旧绑定每次都用
`(c_int*n)(*seq)` 逐元素构造 ctypes 数组再发起 FFI，**连数一万次就过
一万次封送，整次约七成时间落在封送上**（本机实测旧 idiom 封送占比
约 99%）。要的线：整批只过两次封送、数一次 ≤ 3 µs、一千万个 ≤ 5 ms、
加速比 ≥ 40×、结果与逐个判断完全一致，5k / 50k / 1M / 10M 四档全达标；
计数用于服务端统计路径，结果落 SQLite 统计表，前端按接口看每批多少条。

### 实现

- `src/perf2.c` 的 `p2_count_eq`：O(n) 单遍等值计数。x86-64 上运行时
  派发 **AVX2 内核**（`vpcmpeqd` 一次比 8 个 int，4 个向量累加器展开
  32 元素打断依赖，车道计数不会溢出），不支持 AVX2 时回落到等价的
  可移植标量内核；**内核零堆分配**，空指针/ n=0 返回 0。
- `src/perf2.c` 的 `p2_count_batches(data, off, targets, B, counts)`：
  把 B 个 `(段, 目标值)` 请求按 CSR 偏移拼成一次调用，全部批次在
  **一次 FFI** 内完成；这是"连数一万次"的坍缩入口。
- `python/perf2.py`：
  - `count_eq(xs, v)`：整批数据用 `array('i')` 在 C 层一次性批量转换
    （list/tuple），对 `array('i')`、连续 int32 numpy、ctypes
    `c_int` 数组**零拷贝**复用；每批恰好 1 次 FFI（int 指针进、
    size_t 结果出，即"两次边界"）。
  - `count_batches(pairs)`：`[(records, target), ...]` 打包成一块连续
    int32 数据 + size_t 偏移表 + 目标表，**整批 B 次计数只发起 1 次
    FFI**，返回每批命中数 list。
  - `count_eq_legacy(xs, v)` 保留旧的逐元素 ctypes 构造路径作封送对照；
    `FFI_CALLS` / `reset_call_counter()` 与可 monkeypatch 的
    `_LIB.p2_count_eq` / `_LIB.p2_count_batches` 供验收核对封送次数。
  - 顺手修复了起始绑定里 `p2_entropy` 被错误挂到 double 指针表导致
    `bench/bench.py` entropy 行崩溃的 argtypes 问题。

### 验收指标（本机 AMD Ryzen 7 9700X / WSL2 / gcc 13 -O2 / Python 3.12，
`make bench-count` 确定性序列 `(i*37)%1000`，下表为交付库 `count_bench.db`
对应的一次干净复跑；并行负载下中位值有波动，结论不变）

| 硬线 | 实测 | 余量 |
|---|---|---|
| n=5000 数一次 C 常驻中位 ≤ 3 µs | **0.52 µs**（best 0.50；锚点同口径 0.53；绑定 array 零拷贝 1.14） | ~5.7× |
| n=10,000,000 数一次 ≤ 5 ms | **1.16 ms**（best 0.77） | 4.3× |
| 四档预算（3 µs@5k → 5 ms@10M 线性插值：25.5 / 500.5 / 5000 µs） | C 中位 0.52 / 1.38 / 36.0 / 1156 µs（best 0.50 / 1.22 / 28.7 / 772） | 各档 4–18× |
| 加速比 ≥ 40×（Python `sum(x==v ...)` 逐个判断中位 / C 常驻中位） | 四档 **129× / 500× / 410× / 138×**；5k 锚点同口径 128×（多轮复跑最低也有 84×） | 最低 >2× |
| 与逐个判断完全一致 | 四档 × 多目标（含缺席值 -1/1000）+ 手算/空批/全同/宽 int 域/随机数据，**整数精确相等** | — |
| 零命中返回 0 | 所有档位 `v=-1` 与空序列均为 0 | — |
| 封送次数 | 旧路径 10000 次计数 = **10000 次 FFI**、封送占 wall **99.0%**（wall 2.72 s，其中封送合计 2.69 s）；`count_batches` 一万批（5000 段 × 10000 = 5000 万元素）= **1 次 FFI**，结果与频次表全部一致，FFI 中位 6.8 ms（含 Python 打包整次 147 ms），坍缩加速 ≈ **397×** | — |
| 堆占用 | `test_count_mem` 用 `--wrap=malloc/free` 核查两个内核调用期间 **malloc/free 各 0 次、存活块不变**；10M 子进程 RSS 高水位增量 **0 KiB**（输入 38.1 MB） | 额外堆 O(1) |

> 计时口径沿用任务族约定：硬阈值量的是 **C 内核一次完整计算**（缓冲
> 常驻、只计 FFI 调用，对应题面"同样的事只要两微秒"）；Python
> list→list 端到端还包含一次 `array('i')` 批量转换（5000 个 Python
> int 约 50 µs 量级，无法逐元素避免），验收里作为 `e2e` 单独报告、
> 不参与硬判定。服务端统计路径应让数据以 `array('i')` / int32
> numpy / ctypes 连续缓冲在批次间常驻，即可拿到表中 C 侧数字；
> `count_batches` 的打包本身是 C 层 `array.extend` 整块拷贝。

### 统计落库与接口

`bench/bench_count.py` 把每次计时写入 `bench/count_bench.db`：

- `count_timing`：anchor / marshal / tier（四档）/ server_batch / rss /
  c_unit / c_mem 各阶段的中位/最佳耗时、Python 参照耗时、预算、加速比、
  封送次数、达标标志与明细 JSON；
- `count_run` + `count_stat`：头条服务端运行 **96 个批次 × 每批 5000 条**
  （共 480,000 条，目标值逐批不同）经一次 `count_batches` 算完，
  每批的 `n / target / hits` 落一行统计表。

```bash
python3 bench/report.py                 # 计时达标 + 最新运行每批计数 JSON
python3 bench/report.py --timing
python3 bench/report.py --run-id 1
python3 bench/api_server.py 18893       # http://127.0.0.1:18893/
#   GET /              前端页面：卡片（批次数/总记录/总命中/FFI 次数/总状态）
#                      + 每批计数表（批次、记录数、目标值、命中数、占比）
#                      + 各阶段验收计时表
#   GET /api/timing    各阶段最近计时与 ok
#   GET /api/runs      统计运行列表
#   GET /api/counts[?run_id=N]  某运行的每批计数（默认最新）
```

## 原有基线

`bench/bench.py` 仍演示 mean/variance/median/p90/prefix/moving/corr/
entropy 等例程的旧绑定耗时；`tests/test_perf2.c` 与 `python/perf2.py`
中既有六十余个模板的接口全部保留。
