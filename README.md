# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```
make test          # C 单测（含分组计数正确性 / 零堆分配核查）
make test-py       # Python 绑定与封送语义测试
make bench         # 原有基线 + 分组计数验收（bench/bench_group_count.py）
make bench-group   # 只跑分组计数验收（阈值不达标以非零码退出）
make verify        # test + test-py + bench-group 全量闸门
```

## 分组计数：O(n) 哈希表 + 整批两次封送

服务端统计路径上的分组计数原来走 `p2_group_count` 的逐组线性扫描（O(n·m)）：
每来一个键都把已出现的组从头扫一遍，值种类 m 从 100 加到 10000 时耗时从
1.2 ms 涨到 24 ms（本仓库基线：5k 输入、m=10000 约 2 ms 量级，m 越小越快）；
Python 绑定还用 `(c_int*n)(*seq)` 逐元素构造 ctypes 数组。

新增：

- `src/perf2.c` 的 `p2_group_count`（`_cap` 变体带输出容量）：开放寻址 +
  线性探测哈希表，装载率 3/4、翻倍扩容，单趟 O(n) 期望时间。槽表存组 id，
  组键/计数直接落在调用方给的 `uniq/counts`（即输出数组）里，内核自身堆占用
  只随组数、不随 n 增长。小表（≤ 16K 槽）走 `alloca` 栈数组，**完全不申请堆**；
  中等表用 2 字节/槽的 `uint16` 槽表（组数 ≤ 65533），更大退到 `uint32`。
  组按首次出现顺序排列，与旧实现逐组一致。`p2_group_count_slow` 保留旧
  O(n·m) 实现作正确性/加速比对照。
- `python/perf2.py` 的 `group_count(keys)`：整批只发起 **1 次 FFI 调用**——
  输入整块连续 `int` 缓冲进 C、输出缓冲出 C，即"两次封送"。支持
  `list/tuple`（`array.array('i')` 在 C 层一次性批量转换）、`array('i')`、
  `ctypes int` 数组、连续 int32 `numpy.ndarray`（后三者零拷贝）。
  `group_count_pairs` 返回有序对列表；`FFI_CALLS / MARSHAL_IN / MARSHAL_OUT`
  可核对每批封送次数。
- `tests/test_group_count.c`：手算/边界（n=0、单组、全不同、INT_MIN/INT_MAX、
  cap 不足语义）、1/2 的幂附近 × 六档值种类与旧实现及暴力统计逐组比对、
  计数守恒；`--wrap=malloc/calloc/realloc/free` 精确统计内核堆峰值与泄漏。
- `tests/test_group_count.py`：四种输入类型、首次出现顺序、封送计数、
  cap 重试、与旧内核一致。

### 验收指标（`make bench-group`，本机 AMD Ryzen 7 9700X）

| 场景 | 指标 | 预算 | 实测 |
|---|---|---|---|
| n=5000，值种类 1 / 100 / 1000 / 10000 每档 | C 侧一次（常驻缓冲，含 ctypes 派发） | ≤ 8 µs | 2.3–5.0 µs |
| n=10,000,000，值种类 10000 | C 侧一次（best-of-9） | ≤ 60 ms | 11–18 ms（中位受机器并发负载影响） |
| 加速比（n=5000，值种类 10000，对旧 O(n·m)） | ≥ 200× | — | ~500–540× |
| 封送 | 每批 `{in:1, out:1, ffi:1}` | 整批两次 | 四档全部 |
| 正确性 | 每组计数与逐个统计完全一致、计数总和 = n | 全等 | 全档 |
| 额外内存 | 内核堆峰值 / 输入（n×4 B） | ≤ 20% | 5k/10M 头条档均 0 B（栈表） |

> 说明：5k 档的槽表放在栈上（`alloca`），堆峰值 0；10M 头条档（值种类
> 10000、组数 1 万）也在 16K 槽栈表内，堆峰值同为 0；组数超过 1.2 万才转堆表，
> 此时表按需翻倍。加速比门槛按题面钉在值种类 10000 的头条档，其它档只报告
> （m 很小时旧实现本身亚毫秒，物理上限不足以到 200×）。

验收结果写入 `bench/group_bench.db`：计时行在 `group_timing`，
n=5000/值种类 10000 这批的每组键与计数在 `group_batch` / `group_stat`
统计表。

```
python3 bench/report_group.py               # 计时达标情况 + 最新批次每组计数 JSON
python3 bench/report_group.py --timing
python3 bench/api_group.py 18892            # 只读接口 + 前端页面
#   GET /api/timing  GET /api/batches  GET /api/groups[?batch_id=N]  GET /
```

## 原有基线

`bench/bench.py` 仍演示 mean/variance/median/p90/prefix/moving/corr/entropy
等例程的旧绑定耗时。
