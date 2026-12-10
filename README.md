# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
make bench-count   # 区间计数专项：整批两次封送，四个规模逐点验收
```

区间计数（`RangeCounter` / `p2_count_range_batch`）：数据建表时封送一次
驻留 native，之后整批查询进、结果出共两次封送；两端闭区间，空区间返回零，
C 侧零堆分配。
