# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test        # C 单元测试 + 最大值 Python 侧验收
make bench       # 通用基线
make bench-max   # 最大值专项：qsort 基线 vs 线性扫描，五档计时/加速比/堆计量
```

## 最大值（p2_max_int）

慢实现是整份拷贝 + qsort（O(n log n)、堆上再吃一份输入）；现改为单趟线性扫描，
零堆分配，在 `-O3 -march=native` 下由编译器自动向量化（AVX-512 `vpmaxsd`）。

验收判据与实测（见 `make bench-max`、`tests/test_max.py`）：

| 判据 | 结果 |
| --- | --- |
| 整批只过两次封送 | 每次调用 C 函数恰好 1 次（数组进、标量出） |
| 5000 个求一次 ≤ 3µs | 0.15µs（C）/ 0.5µs（ctypes 缓冲路径） |
| 一千万个 ≤ 5ms | 2.0ms（C）/ 1.3ms（ctypes 缓冲路径） |
| 加速比 ≥ 300x | 五档 646x ~ 2862x（对 C 侧 qsort 基线） |
| 结果与逐个比较一致 | 随机/全相同/负数/空/INT 边界全部通过 |
| 堆占用 ≤ 输入一成 | C 侧 0 字节，Python 稳态热路径 0 分配 |

注意：从 Python list 调用时，ctypes 数组的构造（封送）本身约 220µs/5000 个，
与 C 侧计算无关；服务端统计路径应在常驻缓冲（`ctypes` 数组 / `array.array`）
上累积，整批零拷贝传入。可用 `make bench-max OPT=-O3` 验证不带本机指令集的
可移植构建（时间预算仍全过，小档加速比低于 300x）。

