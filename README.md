# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

中位数路径（`p2_median` / `python/perf2.py` 的 `median`）已从
“整份拷贝 + qsort 全排”换成**双中间秩三路快速选择**：

- C 内核 `src/perf2.c` 的 `p2_median_inplace` 在可变缓冲上迭代做
  Dutch-flag 三路分区，一次路由同时定位奇数的正中秩或偶数的两个中间秩；
  枢轴取段内三个随机位置的中位（确定性 xorshift 采样），重复值/全相同
  一遍收敛，有序/逆序不退化；分区过深时回退全排保底。
- `p2_median` 保留 `const double *` 非破坏契约：只申请一块 `n*sizeof(double)`
  工作副本（额外堆 = 1 倍输入），结果与旧全排实现逐位一致（偶数仍是
  `(c[n/2-1] + c[n/2]) / 2.0`）。
- Python 绑定 `python/perf2.py` 把整批一次封送成连续 float64 缓冲
  （numpy 连续数组零拷贝，list 走一次批量转换），每次 `median()` 只发
  一次 ctypes 调用、取回一个标量——整批只过两次封送，没有逐元素封送。
  `median_inplace(buf)` 是零 C 堆的缓冲级入口。
- 对照参考 `p2_median_ref` 保留旧的拷贝 + qsort 实现。

## 命令

```
make test            # 原有 C 冒烟 + tests/test_median（7738 项逐位差分检查）
make                 # 构建 libperf2.so 与全部 C 测试/基准
make bench           # Python 端 median 快速基准与绑定冒烟（bench/bench.py）
make bench-median    # C 级五档规模 × 六形态基准，带 GATE 判定（bench/bench_median.c）
make accept          # 验收脚本：正确性/奇偶/封送次数/5k 20us/10M 20ms/堆探针
make MODE=asan test  # AddressSanitizer + UBSan 下跑全部 C 测试
```

`make accept` 的实测数值落在 `bench/median_acceptance.json`，C 基准的
完整输出见会话记录；关键指标的测量口径写在 `bench/accept_median.py` 开头。

其余六十余个统计函数仍是模板里的教学型慢实现，本次只替换中位数链路，
既有 C 测试与绑定接口保持可用（顺带修了 `p2_entropy` 的 argtypes 错配，
旧 `make bench` 在 entropy 一行崩溃的问题一并解决）。
