# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test      # C 单测：test_perf2 + tests/test_quartiles（20223 项分位逐位验收，plain/asan 均可）
make bench     # bench.py 基线 + bench_quartiles.py 四分位专项
make accept    # 四分位六条验收（python3 tests/accept_quartiles.py，失败退出码 1）
```

## 四分位：四个值挤成同一个数 + 120 µs 预算

任务判据（`tests/accept_quartiles.py` 逐条硬检查）：

1. 一批一万个账目数 `P25 < P50`；2. `P50 < P75`；3. `P75 < P90`；
4. `IQR == P75 - P25` 且 `> 0`；5. 换四批不同形状的数据前四条仍成立；
6. 算一次 `n=10000` 不超过 `120 µs`。

### 根因分两层

* **绑定层（“挤成同一个数”的直接原因）**：`p2_p25/p2_p75/p2_p90/p2_iqr`
  等第二批 C 函数在 `python/perf2.py` 里从来没有配置 `argtypes/restype`，
  也没有包装。ctypes 在无原型时把 double 返回值按默认 `c_int` 解释
  （只读整数返回寄存器），`size_t`/指针参数按默认规则压栈，多个分位于是被
  截断/读错，表现为 P25/P50/P75/P90 落回同一个数。顺带修了
  `p2_entropy` 收 `const int*` 却被误配成 double 指针组、`make bench`
  跑到 entropy 必抛 `ArgumentError` 的老问题。
* **算法层（预算超标）**：旧 `p2_percentile` 每次都
  `malloc + memcpy + qsort` 全排一遍，n=10000 单次 best 约 440 µs，
  四个分位四遍全排约 1.8 ms，远超 120 µs。统计口径本身（`q*(n-1)`
  线性插值）是对的，新内核保持同一表达式、与 `p2_percentile_ref`
  （保留的旧全排实现）逐位一致。

### 实现（`src/perf2.c` / `include/perf2.h`）

* `p2_percentile` 改为**拷贝一份 + 三路分区 quickselect** 取插值所需的
  两个相邻次序统计量；Dutch-flag 等值带对账目表的大量重复值不退化，
  分区深度超 `2 log2 n` 时整份 qsort 保底（正确性永不退化）。
* **整数账目快路径**：输入全为整数且跨度 ≤ 4096 时，计数桶一趟数完、
  按累计秩直接映射值（`p2_int_hist_percentile` /
  `p2_int_hist_percentiles`）。
* **窄值域桶收拢批量路径**：一批 q 共用一趟 min/max + 4096 桶计数与
  桶号记录，只把目标秩所在桶的实际元素收拢排序取秩——桶内不做近似，
  结果仍与全排参考逐位相同；目标桶超过 n/3 或含非有限值时自动退回选择树。
* 新增一次算齐接口：
  `int p2_percentiles(a,n,qs,m,out)` 与
  `int p2_quartiles(a,n,&p25,&p50,&p75,&p90,&iqr)`；
  `p2_median` 改为复用 `p2_percentile(a,n,0.5)`（偶数 n 仍是中间两数均值）。
* 输入数组只读，内核不修改调用方缓冲；无全局可变状态（计数缓冲均为
  调用内分配），ASan/UBSan 下 20223 项检查零失败。

### Python 接口（`python/perf2.py`）

所有 C 函数配齐原型；四分位面新增：

| 接口 | 说明 |
| --- | --- |
| `perf2.quartiles(xs)` | 一次 C 调用返回 `{p25,p50,p75,p90,iqr,n}`；`iqr` 在 Python 侧由 P75−P25 得到，保证判据 4 逐位成立 |
| `perf2.percentiles(xs, qs)` | 一批 q 一次算完 |
| `perf2.p25/p50/p75/p90/p10/p99/iqr` | 便捷函数；`p50` 走 q=0.5 同一内核 |
| `perf2.percentile_ref(xs, q)` | 旧全排参考，逐位对拍用 |

封送：numpy float64/int32 连续数组零拷贝（有 numpy 时）；`array('d'/'i')`
零拷贝视图；list/tuple 用缓存的 `struct.Struct` 一次性打包进 ctypes 缓冲
（1 万个 float 约 30 µs，远快于逐元素 ctypes 构造）。**numpy 不是硬依赖**，
纯标准库环境下验收同样全绿。

### 实测（本机 WSL2 / 16 核，n=10000，best-of 多次）

`python3 tests/accept_quartiles.py`：19 项检查全部 PASS、退出码 0；
连跑三次稳定。计算侧（数据在连续 float64 缓冲，只计一次调用）：

| 数据形状 | quartiles best |
| --- | --- |
| 账目整数 1..100 | ~16 µs（整数直方图） |
| 金额到分 | ~35 µs（桶收拢） |
| 宽分布含 9999 大额 | ~66 µs（桶收拢） |
| 指数偏斜（整数） | ~16 µs（整数直方图） |

Python list 输入下 `p25/p50/p75/p90` 各约 62–78 µs（含一次批量封送）；
`quartiles(list)` 端到端 best 约 59/78/110/59 µs。旧全排路径四个分位
约 1800 µs、单分位约 440 µs。

验收还把四个值写入内存 sqlite 再读回，确认“算完写库、前端按页面看区间”
后四个值仍严格分开；`tests/test_quartiles.c` 用 19 种规模 × 12 种分布 ×
43 个 q（含常量/有序/逆序/两值/大偏移/NaN/随机 q）共 20223 项逐位比对
`p2_percentile_ref`，并校验输入不被修改与非法参数返回 `-1`。

## 原有基线

`bench/bench.py` 演示 mean/variance/median/p90/prefix/moving/corr/entropy
等例程的旧绑定耗时；`bench/bench_quartiles.py` 是四分位专项（形状 ×
规模 × 缓冲/list 口径）。其余六十余个统计模板函数与绑定原型保持不变。
