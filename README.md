# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test          # C 回归 + 线性拟合 C 单测 + Python 端到端测试
make test-py       # 仅 Python 绑定单测（list / array / numpy / ctypes 回退）
make bench         # 原有 bench.py
make bench-fit     # 线性拟合 2400 万对专项闸门（含 31ms 预算与零堆计量）
make verify        # test + bench-fit 全量闸门，任一不过以非零码退出
```

## 一元线性拟合 `p2_linear_fit`

最小二乘拟合 `y = slope*x + intercept`，返回斜率与截距。

### 为什么两批一起涨却得到负（错）斜率

单趟用原始求和 `Σx²、Σxy` 再套 `b = (Σxy − n·x̄·ȳ)/(Σx² − n·x̄²)`，
当数据是**大基数小波动**（如 x 在 1e9 附近只抖动几十）时，两个量级
~1e18 的数相减会发生灾难性抵消，分母/分子被舍入噪声主导，斜率符号
都可能算反。本实现改为**两趟中心化**：先求两列均值，再累加
`(x−x̄)(y−ȳ)` 与 `(x−x̄)²`，每一项都是小量，从根上消除抵消。

### 五条验收不变量（C/Python 测试与 bench 逐条核查）

1. 斜率与两批数走向一致：一起涨为正、一起降为负
2. 两批完全相同时残差为零（slope=1, intercept=0）
3. 截距过质心：`intercept = mean(y) − slope·mean(x)`
4. 整批平移后斜率不变，截距恰好平移同一常数
5. 大基数小波动下与高精度参考 `p2_linear_fit_ref` 符号/量级一致

### 性能与实现

- 两趟扫描，每趟 4 条独立浮点累加器，打破串行依赖并供编译器自动向量化
  （`-O3 -march=native`，packed-double SIMD）；tail 按 `n%4` 分块处理
- 零堆分配（bench 用 `--wrap=malloc/calloc/realloc` 计量，热路径 0 次 0 字节）
- 24,000,000 对求一次：本机最佳 ~20–25 ms，预算 31 ms
- 内存带宽受限：两列共 384 MB，单核实测带宽 ~26 GB/s，单遍读底限 ~15 ms；
  两趟中心化是数值正确前提下最贴近底限的方案（单趟原始求和虽 ~15 ms 但
  会触发上述抵消，不可用）

### Python 绑定

`perf2.linear_fit(x, y) -> (slope, intercept)`。numpy 连续 float64 数组
走零拷贝（仅传指针+长度，整批一次跨界）；普通 list / `array.array` 由
numpy 一次性批量转换；未安装 numpy 时回退到 ctypes 数组批量构造。
另附 `linear_fit_ref` 高精度参考，仅供测试对照。
