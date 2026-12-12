# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
make bench-mm
```

`p2_moving_min` / `p2_moving_max` 已改为单调队列 O(n)（旧实现逐窗重扫为 O(nw)）。
`make test` 含 `tests/test_moving_min.c` 的五条验收与随机对拍；
`make bench-mm` 跑 `bench/bench_moving_min.py`，对 n=5000/50000、w=32 做正确性全量对拍与 110 µs 采样门槛。
