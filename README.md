# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## 滑动标准差 `p2_moving_std` 优化

旧实现对每个窗口都两遍重算均值与离差平方和，复杂度 O(n·w)：
w=32、n=5000 的 Python/ctypes 端到端约 470 µs（其中还包含
`(c_double*n)(*xs)` 逐参数封送与 `list(out)` 的开销），且耗时随 w 线性增长、
随 n 十倍同比增长。

`src/perf2.c` 中的新实现：

- O(n) 滚动维护窗口内的 `sum` 与 `sq`，用
  `Σ(x-mean)² = sq - sum²/w` 逐窗 O(1) 求样本标准差（分母 w-1，语义与旧版一致）；
  除法全部换成乘倒数，循环内无除法。
- 常数序列入口线性扫描（生成数据第二个元素即退出），命中后输出严格全零；
  w=1 直接输出 n 个零；w=n 只写一个值；w=0 / w>n 不写输出。
- 当恒等式遇到大偏移量灾难性相消（残差被舍入噪声淹没）时，该窗自动回退到
  与旧版同构的稳定两趟实现，任意数据下都与“该窗口内独立算出的结果”一致。
- `python/perf2.py` 新增 `moving_std(xs, w)`，用 `array('d')` 缓冲视图零拷贝
  传参；并修复了 `p2_entropy` 被误声明为 double 指针导致 `make bench` 崩溃的
  旧绑定问题。

实测（AMD Ryzen 7 9700X，gcc 13.3 `-O2`，best-of-51，缓冲预分配复用）：

| 档位 | 旧朴素 C 内核 | 新 C 内核 | 门禁 |
|---|---|---|---|
| n=5000, w=32 | ~93 µs | **~7–9 µs** | ≤ 120 µs |
| n=50000, w=32 | ~952 µs | **~71–73 µs**（avg ~85–95，机器高负载时） | ≤ 120 µs |

正确性：C 侧 44744 项检查（含仓库生成器全量对拍、24 组随机/边界/大偏移 fuzz、
手算值、五项不变量、金丝雀契约）全部通过；Python/ctypes 侧 2646 项检查，
与 `statistics.stdev` 逐窗对拍最大误差 5.7e-14；ASan/UBSan 干净。

## 一键五项验收

```
./verify.sh            # 默认 best-of-51；也可 ./verify.sh 101
```

依次执行：release 干净构建 + `make test`（`test_perf2` + `test_moving_std`）
→ ASan/UBSan 构建与测试 → `bench_moving_std gate` 两档 120 µs 硬门禁
→ `bench/bench_moving_std.py`（对拍 + ctypes 零拷贝门禁）→ `make bench`。
报告落盘 `artifacts/moving_std_acceptance_report.txt`，任一步失败立即非零退出。

单独使用：

```
make test                      # 含 tests/test_moving_std.c
make bench-mstd                # C 门禁（5000/50000, w=32, best-of-51）
./build/plain/bench_moving_std check
python3 -I bench/bench_moving_std.py
```
