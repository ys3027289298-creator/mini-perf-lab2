# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test                       # C 单元测试
make bench                      # 通用基准
python3 bench/bench_variance.py # 方差专项基准（耗时/线性度/封送拆解）
python3 tests/accept_variance.py# 方差 8 条验收
```

## 方差（p2_variance）

旧实现是 O(n²)：每个点都重算一遍均值，5000 个数约 10 ms 且随规模二次增长。
现在改为 O(n) 两遍法，配套修复了 Python 绑定的逐元素封送：

- **算法**：第一遍求均值并记录 min/max，第二遍累加离差平方和，样本方差除以 n-1。
  正常路径全程 `double`，与朴素 double 两遍法逐位一致（误差 0 ULP）。
- **抗溢出**：任一遍 double 累加溢出时，自动退回 `long double` 重算，
  避免单个极大值（如 1e153）让中间平方项变成 inf；真实方差超出 double
  可表示范围时返回 inf 而非 NaN。
- **常量输入**：min == max 时直接返回 +0.0，绕开大数下 `(x-mean)` 的舍入噪声。
- **零堆分配**：纯标量累加，不申请额外数组；10M 输入的计算侧堆增量约为 0。
- **绑定**：numpy float64 数组零拷贝直传缓冲区指针，整批只跨两次语言边界
  （指针进、结果出），C 每次调用只触发一次；普通 list 由 numpy 一次性批量转换。
- 另导出 `p2_variance_ref`（独立 long double 参考实现），仅供测试比对。
