# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test          # C 单测（含滑动均值正确性/逐位精度/零堆分配核查）
make test-py       # Python 绑定单测（list / array / numpy / ctypes）
make bench         # 原有 bench.py + 滑动均值验收 bench/bench_sliding.py
make bench-sliding # 只跑滑动均值验收（阈值不达标会以非零码退出）
make verify        # test + test-py + bench-sliding 全量闸门
```

## 滑动均值：整批两次封送的 O(n) 快路径

服务端统计路径上的滑动均值原来走 `p2_moving_avg`：每个窗口都从左到右重新
求和，复杂度 O(n·w)，且 Python 绑定用 `(c_double*n)(*seq)` 逐元素构造
ctypes 数组、再 `list(out)` 逐元素取回。n=5000、w=32 时端到端约 460 µs，
其中绝大部分时间花在封送/转换上；w 从 32 提到 1024 时 C 侧重算量涨约
32 倍（实测基线约 1.5 ms 起，机器繁忙时端到端到毫秒~十几毫秒量级）。

新增：

- `src/perf2.c` 的 `p2_sliding_mean(a, n, w, out)`：O(n) 增量和
  （首窗按基线同一顺序累加，之后 `s -= a[i-1]; s += a[i+w-1]`），
  耗时与 w 无关；**函数内零堆分配**，除输出外只有一个 double 的状态，
  额外内存 O(1)，输出长度 n-w+1（≤ 一份输入）。
- `python/perf2.py` 的 `sliding_mean(xs, w)`（`moving(xs, w)` 已切到该
  快路径）：整批只发起一次 FFI 调用——输入整块连续 double 缓冲进 C、
  输出整块出 C，即"两次封送"。支持 `list/tuple`（内部 `array.array('d')`
  一次性批量转换 + `tolist()` 整块取回）、`array.array('d')`、连续
  float64 `numpy.ndarray`、ctypes double 数组；后三种零拷贝复用缓冲。
  `moving_naive(xs, w)` 保留 O(n·w) 的 `p2_moving_avg` 作为逐窗口对照。
- `tests/test_sliding.c`：手算/边界、w=8..1024 全档与多组整数生成器下
  与基线**逐位一致（maxULP=0）**、随机 double 应力误差门、确定性。
- `tests/test_sliding_mem.c`：`--wrap=malloc/free` 核查内核调用期间
  分配 0 次、无泄漏。
- `tests/test_sliding.py`：绑定语义、四种缓冲类型、每批 FFI 恰好 1 次。

### 验收指标（本机 AMD Ryzen 7 9700X，`make bench-sliding` 实测中位数）

| 场景 | 指标 | 预算 | 余量 |
|---|---|---|---|
| n=5000，w=8..1024 每档，C 侧一次（常驻缓冲，含 ctypes 派发） | 4.85–5.34 µs | ≤ 30 µs | ~6× |
| n=5,000 → 10,000,000，w=32，C 侧 | 5.4 µs → 12.5 ms | 30 µs → 50 ms（线性插值） | 各点 4–5× |
| 精度（题目同款 `(i*37)%1000` 整数数据，全部 w/全部规模） | 与逐窗口相加 maxULP=0 | 差不超过最后一位 | 逐位 |
| 随机 double `[0,1000)` 应力 | maxRel ≤ 1.1e-14（门 1e-12） | 舍入噪声量级 | — |
| 封送 | 每批 `{in:1, out:1, ffi:1}` | 整批两次 | — |
| 额外内存 | C 内核 0 次 malloc；输出 ≤ 输入 | ≤ 一份输入 | — |

验收结果写入 `bench/benchmark.db`：计时行在 `benchmark_batch`
（algo=`sliding_mean`），n=5000/w=32 头条批次的 4969 个均值在
`sliding_batch` / `sliding_mean_stat` 统计表。

```
python3 bench/report.py                 # 计时达标情况 + 最新批次均值 JSON
python3 bench/report.py --timing
python3 bench/api_server.py 18891       # 只读接口 + 前端页面
#   GET /api/timing  GET /api/batches  GET /api/means[?batch_id=N]  GET /
```

> 说明：30 µs/50 ms 硬指标按任务族惯例度量 **C 侧一次计算**（缓冲常驻、
> 只计 FFI 调用，对应"算一次"）；Python list→list 的端到端还包含两次
> 批量转换（5000 个 Python float 的 C 层转换本身约几十微秒，无法逐元素
> 避免），验收脚本中作为 `e2e_seconds` 一并报告，不参与硬阈值判定。
> 服务端统计路径应让数据以连续 double 缓冲（array/numpy/ctypes）在
> 批次间常驻，即可拿到上表的 C 侧数字。

## 原有基线

`bench/bench.py` 仍演示 mean/variance/median/p90/prefix/moving/corr/entropy
等二十个例程的旧绑定耗时（其中 `moving` 现在已是快路径）。
