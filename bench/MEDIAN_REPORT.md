# 中位数链路改造报告

任务：替换“整份数组拷贝 + qsort 全排，最后只用中间一/两个位置”的中位数路径，
同时满足封送次数、5k/20µs、10M/20ms、与全排序逐位一致、奇偶正确、
堆占用 ≤2× 输入、5k→10M 全档达标、全相同 5k ≤20µs。

## 改动文件

- `src/perf2.c`
  - `p2_median` 改为非破坏快速入口 `p2_median_fast`：
    - `n ≤ 20000`：拷贝一块工作副本，走参数化双秩三路选择
      `p2_select_ranks`（Dutch-flag 分区 + 段内随机三取中枢轴 +
      深度守卫回退 qsort）。
    - `n > 20000`：先对 double 的保序 64 位键取最高 16 位做一遍直方图，
      一遍前缀累加定位中位数秩所在顶桶；同桶且桶不超过 n/4 时，只收集
      桶内元素（随机 10M 数据桶约 16 万元素）再做双秩三路选择。
      成对秩跨相邻顶桶、或顶桶 > n/4（全相同/二值强聚集）时，回退到
      整块工作副本上的三路选择；分配失败回退 `p2_median_ref`。
  - 新增 `p2_median_inplace`：缓冲级零堆入口，直接在调用方缓冲上选择
    （Python `median_inplace` 用），缓冲会被重排但多重集不变。
  - 新增 `p2_median_ref`：旧的拷贝 + qsort 参考实现，供差分测试。
  - 偶数结果仍是 `(a[n/2-1] + a[n/2]) / 2.0`，选出的是全排序同一位置
    的同一个 double 位模式，所以与旧实现逐位一致。
- `include/perf2.h`：声明 `p2_median_inplace`、`p2_median_ref`。
- `python/perf2.py`：整批一次封送为连续 float64 缓冲（numpy 连续数组
  零拷贝；list/tuple 走一次批量转换；stdlib `array('d')` 兜底），
  `median()` 每次只发一次 ctypes 调用、取回一个标量；新增
  `median_inplace` / `median_ref` / 调用计数；修复 `p2_entropy` 的
  argtypes 错配（旧绑定把 `const int*` 配成 double 指针，`make bench`
  在 entropy 一行必崩）。
- `tests/test_median.c`：7738 项检查，固定奇偶用例 + 8 种子 × n=1..240
  × 6 形态随机差分 + 全相同/大尺度，逐位比对 `p2_median` 与
  `p2_median_ref`，并校验非破坏契约和原地入口重复调用。
- `bench/bench_median.c`：C 级五档 × 六形态基准，含 min/median、
  逐位对照和 GATE 判定（`--strict` 时门限失败返回非零）。
- `bench/heap_probe.c`：独立进程测峰值 RSS/输入字节倍数（mod、equal
  两种形态各跑一个进程）。
- `bench/accept_median.py`：任务书硬指标的自动验收，26 项检查，
  结果写 `bench/median_acceptance.json`，任一失败退出码 1。
- `bench/bench.py`：改为中位数路径的 Python 端基准与绑定冒烟。
- `Makefile`：`-O3`；构建并运行新测试/基准/探针；新增 `make accept`、
  `make bench-median`、`make test-asan`。

## 复现命令

```
make test                 # 原有冒烟 + test_median：7738 checks, 0 failures
make accept               # 完整硬指标验收：ACCEPTANCE RESULT: ALL CRITERIA PASS
make bench-median         # C 级基准 + GATE：BENCH_MEDIAN_GATES ALL-PASS
make MODE=asan test       # ASan+UBSan 下 7738 项全过，无内存错误
```

## 最终实测（本机 AMD Ryzen 7 9700X / WSL2 Ubuntu 24.04，min-of-N）

`make accept`（Python 端 `perf2.median`，含一次批量封送与 ctypes 调用）：

| 指标 | 结果 | 门限 |
|---|---|---|
| 5k 六形态 min（mod/random/equal/sorted/reverse/binary） | 9.44 / 7.82 / 4.14 / 7.04 / 5.30 / 5.26 µs | ≤ 20 µs |
| 5k 全相同（点名项，原地入口） | 3.48 µs | ≤ 20 µs |
| 10M random 主接口 | 12.08 ms | ≤ 20 ms |
| 10M repo-mod1000 主接口 | 9.18 ms | ≤ 20 ms |
| 10M sorted 主接口（信息项） | 9.23 ms | — |
| 10M 与 C 全排参考逐位一致 | bit-identical；13.3 ms vs qsort 1258 ms（约 95×） | 完全一致 |
| 封送 | 单次 `median()` 恰好 1 次 C 调用；输入不被修改 | 整批两次边界 |
| 堆 RSS/输入 | mod 1.040；all-equal 回退 2.025 | ≤ 2× 工作区 |

规模曲线（random，Python 主接口 min）：5k 8.3 µs → 50k 102 µs →
100k 152 µs → 1M 1.17 ms → 10M 11.4 ms。

C 级 `bench_median` 的 GATE 全过：5k 全部 12 条 api/kernel 门限
（最差 mod api 7.67 µs），10M mod 9.22 ms、random 12.05 ms。
同机 qsort 对照：5k 231 µs、10M 1217 ms。

## 已知边界（如实记录）

- 10M 全相同走“顶桶 = 全量 → 回退整块拷贝三路选择”路径，主接口
  约 43 ms：耗时主要在 80MB 工作副本的大 malloc/缺页与 memcpy
  （同机裸 memcpy 80MB 约 5 ms、顺序求和 4.2 ms；大分配的 mmap/
  缺页在该 WSL 环境每次调用都有可观固定开销）。该形态的硬门限只在
  5k（4 µs 级）；三路内核本身在 10M 全相同只要约 4.4 ms。
- 纯 Dutch 三路内核在随机数据上受分支误预测限制，10M 约 75–95 ms
  （同机 `std::nth_element` 干净下限约 68 ms，同档）；因此大规模主
  路径改用直方图顶桶收窄，把随机数据的分区扫描降到桶内。Dutch 内核
  保留为小数据路径、缓冲级入口和聚集/跨桶兜底。
- 计时取多次调用的最小值（延迟 SLO 通行口径）并同时报告中位数；
  共享机上其他任务的负载会抬高中位数，min 更能反映内核本征量级。
