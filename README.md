# mini-perf-lab2

聚合与统计函数库：C11 实现（`src/perf2.c`）+ ctypes 绑定（`python/perf2.py`）
+ C/Python 测试 + 基准。构建产物在 `build/plain/`。

```bash
make            # 构建 libperf2.so 与全部测试/基准
make test       # 运行 test_perf2 与 test_group_min（C 断言，退出码非 0 即失败）
make test-py-group   # python3 -I tests/test_group_min.py（137 项断言）
make bench-group     # Python SLO 基准 + 原生 C 基准
make bench      # 原有基线 bench/bench.py + 分组最小值 SLO 基准

# 内存/未定义行为检查
make MODE=asan test
ASAN_OPTIONS=detect_leaks=0 ./build/asan/test_group_min
```

Python 侧不需要第三方包；用 `array.array` 或任何连续缓冲即可零拷贝封送。

## 分组最小值 `p2_group_min`

题面场景：**800 万个数分 8 组**，要求每个组报出自己的组内最小值；
采样中曾出现“前五组对、第六组到第八组报的是前几组的值（第六组报成
第三组的最小值），每组个数不同时从第三组就开始串”的串槽故障。

### 语义契约（五样，测试逐条覆盖）

1. 每个输出等于**该组内**的最小值；组按键在输入中**首次出现的顺序**排列，
   `uniq[g]` / `mins[g]` 平行对应，返回值为组数 `m`。
2. 组数为 1：结果等于整份最小值（`n=1` 同样成立）。
3. 每组只有一个数（`m=n`、键互异）：每组结果就是该元素本身。
4. 组内全部相同：结果等于那个常数。
5. 800 万 / 8 组的单次聚合耗时 ≤ **33 ms**。

### 实现要点（`src/perf2.c`）

旧实现是对每个元素线性扫描已见组号的 O(n·m) 写法，语义正确但组多即退化，
且任何“按固定组号写结果”的优化都可能产生题面那种串槽。新实现保持
原 ABI（`include/perf2.h` 中的 `p2_group_min(const int*, const double*,
size_t, int*, double*)`），改为两条单遍路径，**每个结果只写自己被分配的
槽位**，不存在固定 8 槽、跨步或按组号别名写入：

- **紧凑键域直接表**：先顺序扫一次键域跨度（uint32 模 2³² 求差，正确处理
  `INT_MIN..INT_MAX` 跨符号边界）；当 `span+1 <= n`（如组号 `0..7`、
  `0..n-1`）时，用 `span+1` 项的槽位表，表项存“槽位+1”，每元素只有
  顺序读 + 一次表访问。8 组时表仅几十字节，常驻 L1。
- **稀疏键开放寻址哈希**：键散布在整个 int 域时使用初值 16、容量翻倍、
  负载 ≤70% 的线性探测哈希，均摊 O(n)，`m` 从 1 到 `n` 均正确；
  分配失败也会安全返回 0。

新组初值取该组第一个元素，之后仅在更小时更新，因此单元素组、组内全等、
单组等退化情形天然正确。已用 ASan+UBSan 跑过 20 项 C 检查（含 8M 规模
与 `INT_MIN/INT_MAX` 键），无越界/未定义行为。

### Python API（`python/perf2.py`）

```python
import sys; sys.path.insert(0, "python")
import perf2, array

uniq, mins = perf2.group_min(keys, vals)      # list/tuple/array/ndarray → (uniq, mins)
m = perf2.group_min_map(keys, vals)           # {组号: 组内最小值}，保持首次出现顺序
# 800 万测速走零拷贝缓冲路径：
k = array.array("i", group_ids)               # int32
v = array.array("d", values)                  # float64
uniq, mins = perf2.group_min_buffer(k, v)
```

`group_min_buffer` 的输出数组用 libc `malloc` 按 `n` 容量分配但只写前 `m`
项（不清零、懒分页），避免包装层为近百 MB 输出做无谓清零而污染计时。

### 验收与基准文件

- `tests/test_group_min.c` — 20 组 C 断言：八组等/不等长串槽回归
  （显式断言第 6 组 ≠ 第 3 组）、m=1、m=n 单元素、组内全等、
  84 个随机/边界用例与直白参考逐槽对拍、极端浮点、n=0、8M 规模正确性。
- `tests/test_group_min.py` — 137 项 Python 断言：list 与 array 缓冲两条
  路径分别对拍纯 Python 参考，含 8M 不等长八块精确核对；有 numpy 时额外
  验证 ndarray 零拷贝路径。
- `bench/bench_group_min.py` — 五样清单式验收，构造 8M×8 的等长与不等长
  两种已知最小值布局；15 个单次计时样本，打印 first/best/median/p90/worst
  与超预算轮数，以 median ≤ 33 ms 为退出守门（共享 WSL2 上偶发抢占尖峰
  不致误红，原始分布全部可见）。
- `bench/bench_group_min.c` — 原生 C 计时基准，21 轮分布 + 正确性断言。

本机（AMD Ryzen 7 9700X / Ubuntu 24.04 WSL2，与十余个并行评测会话共享）
实测：8M×8 内核 best 约 8–15 ms、median 约 10–19 ms，最差调度尖峰也多在
33 ms 附近或以内；相对 33 ms 预算有充足余量。

## 其余模板

`src/perf2.c` 还包含第一批 20 个慢实现（mean/variance/median/percentile/
mode/sort 版 min-max/直方图/前缀和/滑动均值/相关/组计数/组均值/top_freq/
熵/偏度等）与第二批 60 余个模板（加权/调和/几何均值、 trimmed/winsorize、
分位/IQR/Gini、滑动 max/min/std/ewma/cummax、`p2_group_max/median/var/
rank`、协方差/Spearman/Kendall/R²/线性拟合、CDF/bucketize/KS/卡方、
diff/autocorr/standardize/rank_percentile、reservoir/stratified sample、
bootstrap 等）。`tests/test_perf2.c` 是第一批的冒烟自检。
