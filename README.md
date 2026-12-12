# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
make accept
```

`make accept` 运行 `tests/accept_r2.py`，把决定系数 `perf2.r2(x, y)`
（C 内核 `p2_r2`）的判据逐条硬检查：结果恒在 [0,1]、两批完全相同严格
为 1、不相干接近 0、整批平移不变、n=2 正确、900 万对 <= 53 ms、
1800 万对 <= 106 ms，并与 numpy 对拍。

`corr` / `r2` 的 Python 绑定对 numpy float64 连续数组、`array('d')`、
ctypes double 数组与 C 连续 `memoryview` 零拷贝进 C；list / tuple
退化为每列整块一次拷贝。C 侧矩计算为单趟锚定中心化 O(n)，不再有
“每个点重算一次均值”的 O(n²) 路径。
