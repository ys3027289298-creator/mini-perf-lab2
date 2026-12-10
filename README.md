# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test        # 原有 C 冒烟测试 + tests/test_sliding_max.c（五条验收的 C 层）
make accept-max  # python3 tests/accept_sliding_max.py（题面五条，含 w=32..1024 全档）
make bench-max   # python3 bench/bench_sliding_max.py（计时矩阵 + 全档正确性 + 落 SQLite）
make bench       # 原有基线 bench/bench.py（含 rolling_max_w32/w1024 两行）
```

## 滑动窗口最大值（rolling max）

题面症状：窗口从 32 加到 1024 后，输出第一个值变成了“前 w+1 个元素”的最大
（w=32 时取了前 33 个、w=1024 时取了前 1025 个）——首窗右端点被写成了闭区间
`[i, i+w]`，多纳入下标 `i+w` 那个元素。正确口径是半开区间 `[i, i+w)`，
首窗恰好 `a[0..w-1]` 共 w 个元素，输出个数恒为 `n-w+1`。

- `src/perf2.c`
  - `p2_sliding_max`：单调递减下标队列，O(n) 时间、O(n) 下标缓冲，与 w 无关；
    每个下标至多入队/出队一次，队首即当前窗口最大值位置。只 malloc 一块队列，
    分配失败退回 `p2_moving_max` 暴力实现，语义不变。
  - `p2_moving_max`：原 O(n*w) 逐窗口基线，保留作差分 oracle（区间口径同样是
    半开 `[i, i+w)`）。
- `python/perf2.py`
  - `sliding_max(xs, w)`：整批一次 FFI；list/tuple 经 `array.array('d')`
    一次性转换，`array('d')` / 连续 float64 numpy / ctypes double 数组零拷贝
    复用；返回类型随输入缓冲而定，list 入 list 出，长度 `n-w+1`。
  - `moving_max(xs, w)`：同名兼容入口，走同一 O(n) 快路径。
  - `moving_max_naive(xs, w)`：调 C 基线做正确性/性能对照。
- `tests/test_sliding_max.c`：手算与边界（w=1/w=n/w=0/w>n/n=0、哨兵越界）、
  题面 off-by-one 回归构造（下标 w 放严格最大值）、小规模全 w=1..n × 6 形态、
  n=1025 上 w=32..1024 共 993 档对两个独立参照逐点比对、n=5000 多生成器、
  确定性复跑、80µs 计时门（2001 次中位）。ASan+UBSan 下同样通过。
- `tests/accept_sliding_max.py`：Python 侧五条总验收（4000+ 条断言），
  w=32..1024 每个整数档 × 3 序列对独立 `collections.deque` 参照全量核查；
  第 5 条以 n=5000 的 C 内核常驻缓冲计时为硬门（全 993 档中位 ≤ 80µs，
  实测最差约 20µs、锚点约 6–15µs），并透明记录 list↔list 端到端与
  array 常驻入口耗时。
- `bench/bench_sliding_max.py` + `bench/rolling_max.db`：计时点与头条批次
  （n=5000, w=32/1024 的每个最大值）落 SQLite；`python3 bench/report_max.py`
  输出 JSON（计时达标行 + 批次曲线），供服务端统计路径/前端按接口取数。

计时边界说明：80µs 的硬门量的是 C 内核一次完整计算（常驻连续缓冲、含 ctypes
派发），即监控表批量取数后服务端 C 统计路径的调用形态；Python list 表示下
float↔double 两次批量封送约占 60+µs，是 ctypes 表示成本，脚本中单独留痕，
不以封送时间替代算法时间，也不把 C 内核数字伪装成整条 list 调用的数字。
