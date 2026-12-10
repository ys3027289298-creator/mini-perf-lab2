# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

```
make test      # 编译 C 库，跑 C 断言 + tests/test_cv.py 六条验收（真实断言，失败退出非零）
make bench     # 原始基线计时 + 离散系数专项基准
make cv-check  # 只跑离散系数六条验收
make cv-pipeline  # 上报文件 -> 离散系数 -> SQLite
```

## 离散系数（CV）上报链路

题面任务：一批数整体放大五倍、连做五次，离散系数按定义不应变；数据从上报
文件读入，计算结果写进数据库；六条验收全部成立。

定义口径：**CV = 样本标准差 s(n−1) / |均值|**（与仓库原有 `p2_variance` 的
n−1 口径一致），结果恒非负。

### 代码改动

- `src/perf2.c`：重写 `p2_coef_var` 为两遍扫描 O(n)（旧实现每点重算一次
  均值、经由 O(n²) 的 `p2_variance`，n=5000 约 11 ms）。新实现
  `p2_coef_var_ex(a, n, &mean, &std)` 使用栈上成对求和累加器
  （pairwise summation，误差 O(ε·log n)，零堆分配），并保证：
  - 所有元素位级相同（含 `0.1` 这类不可精确表示的同一常量）时**严格返回 0**；
  - 分母取 `fabs(mean)`，正负混合（均值为负）结果非负；均值恰为 0 时沿用
    仓库旧约定返回 0；n<2 返回 0；
  - 整体缩放 k 时 s 与 |mean| 同乘 |k|，CV 在浮点 ulp 量级内不变。
- `include/perf2.h`：声明 `p2_coef_var_ex`。
- `python/perf2.py`：新增 `coef_var(xs)` 与 `coef_var_stats(xs)`；绑定层加入
  缓冲协议零拷贝视图（numpy float64 / `array('d')` / ctypes 数组 / C 连续
  memoryview 直接传指针，list/tuple 整块一次拷贝）；顺带修正基线里
  `p2_entropy` 指针类型误声明为 double、`p2_corr` 重复 argtypes 的问题。
- `python/cv_pipeline.py`：上报管道。读文件 → 每批算 CV，并对每批在内存中
  逐轮 ×5 连做五次（累计 ×5^r，r=0..5）→  upsert 进 SQLite。
- `scripts/gen_report.py`：确定性生成上报文件（固定种子、纯标准库，可重复）。
- `tests/test_cv.py`：六条验收的可执行断言（纯标准库，不依赖 numpy），并
  端到端校验数据库、CLI 子进程与 CSV 上报格式。
- `tests/test_perf2.c`：为 CV 增加带计数和非零退出码的 C 侧断言。
- `bench/bench.py`：增加 CV 专项延迟/缩放基准。

### 上报文件与数据库

上报文件：`data/report_batches.json`（schema `cv-report/v1`，304 KB）。

| 批次 | 角色 | n | 题面目标 CV | 实算 CV |
|---|---|---:|---:|---:|
| R1 | reported | 2048 | 0.20 | 0.200000000000 |
| R2 | reported | 2048 | 0.10 | 0.100000000000 |
| R3 | reported | 2048 | 0.40 | 0.400000000000 |
| R4 | reported | 2048 | 0.16 | 0.160000000000 |
| R5 | reported | 2048 | 0.06 | 0.060000000000 |
| C_CONST | 全相同 12.5 | 256 | 0 | 0（严格相等） |
| C_TENTH | 全相同 0.1（浮点陷阱） | 128 | 0 | 0（严格相等） |
| M_MIXED | 正负混合、均值为正 | 160 | — | 2.140389314226（非负） |
| T_TINY | 含 1e-300～1e-3 极小值 | 512 | — | 0.114530197167 |

重新生成上报文件：`python3 scripts/gen_report.py`

数据库：`data/cv_results.db`（SQLite，管道自动建表，重复运行幂等）。
表 `cv_results` 主键 `(batch_id, round)`，9 个批次 × 6 轮（round 0 原始，
round r 为第 r 次 ×5、scale=5^r）共 54 行，列含 n/mean/std/cv/cv_pct/
target_cv/role/computed_at；`cv_meta` 记录上报路径、口径与容差。

也支持 CSV 长表上报（表头 `batch_id,value`，每行一个数）：

```
python3 python/cv_pipeline.py --input /path/to/report.csv --db /path/to/out.db
```

### 六条验收的实测结果（本机 WSL2 Ubuntu 24.04，gcc 13 -O2）

完整输出见 `artifacts/cv_test.log`（`make test`）、`artifacts/cv_bench.log`
（`make bench`）、`artifacts/cv_pipeline.log`（管道）。

1. 整体 ×5 后 CV 变化：实测 Δ ≈ 0 ～ 2.8e-15 **个百分点**，限 0.01 pp。
2. 连做五次 ×5（累计 ×3125）：所有批次 Δ ≤ 2.8e-15 pp，限 0.01 pp。
3. 含极小值批次 T_TINY（跨度 1e-300..1）及更极端手工批次同样在线内。
4. 全相同（含 `[0.1]*200`、`[3.14159…]*200`）CV 严格 `== 0.0`。
5. 正负混合各用例 CV 均 `>= 0` 且有限；整体取负 CV 不变。
6. 单次计算延迟：n=5000 紧凑 double 缓冲过 ctypes 中位约 **8 µs**、
   千次持续均值约 8–13 µs（预算 60 µs）；上报最大批次 R1(n=2048) 的
   list 入算（含整块封送）中位约 21 µs。对照旧 O(n²) 路径 n=5000 约
   9.9–11 ms，修复后提升约三个数量级。

`make MODE=asan test`（AddressSanitizer+UndefinedBehaviorSanitizer）同样通过。

### 原始基线测试

`tests/test_perf2.c` 仍是三十余个函数的冒烟/断言程序；其中 CV 段带真实
断言，任一失败会以非零退出码结束，`make test` 会因此失败。
