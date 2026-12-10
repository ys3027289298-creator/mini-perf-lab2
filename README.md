# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## 组均值 p2_group_mean

按键分组求每组均值。旧实现逐组线性扫描（O(n·m)）且按 n 开计数数组；
现改为开放寻址哈希表单趟聚合（O(n)），工作内存只随组数 m 增长。

- C：`src/perf2.c` 的 `p2_group_mean`，开放寻址 + 线性探测，装载 3/4 自动扩容
- Python：`perf2.group_mean(keys, vals)`，整批只过两次封送（keys/vals 各一次），
  `array.array` / `ndarray` 走零拷贝；返回 `{键: 均值}`，组按首次出现顺序
- 正确性：`tests/test_group_mean.py`（位级比对逐组累加再除、单条组、四档值种类）
- 基准：`bench/bench_group_mean.c`（计时 + malloc 拦截测堆峰值 + 新旧加速比）、
  `bench/bench_group_mean.py`（封送计数 + 端到端耗时）

