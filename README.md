# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

## 构建与测试

```bash
make test        # C 冒烟测试 + tests/test_min.c（最小值验收的 C 层）+ Python 验收
make bench       # 通用基线 + 最小值专项基准（落 SQLite）
make bench-min   # 只跑最小值验收基准，落 bench/min_bench.db
make report-min  # 从库读最新结果，输出前端可用 JSON
make serve-min   # 起只读接口 + 前端页面（默认 http://127.0.0.1:18892）
make MODE=asan test   # AddressSanitizer + UBSan 构建并跑全部 C 测试
```

## 最小值（`p2_min_int`，服务端统计路径）

题面症状：五千个数求一次三百微秒；同样的事（一次 O(n) 单遍）只要一微秒。
改成全部相同的数、全部递增的数，结果都对（返回那个值 / 返回首元），耗时仍
是三百微秒；采样下来这两次堆占用都是输入的两倍。原因不在语义，在实现：

- 旧实现是 **整份 `memcpy` → `qsort` 全排序 → 取 `c[0]`**：O(n log n)，
  每次调用额外拿一份 `n*4` 字节堆（所以堆占用 = 输入 + 拷贝 = 两倍）。
  全部相同 / 全部递增恰恰是 qsort 最不占便宜、也最容易退化的形态，
  所以数据长什么样不影响它慢。
- Python 绑定还是逐元素封送（`(c_int * n)(*xs)`），五千个数光构造就 ~215 µs。

现在：

- **算法**：最小值只需要单遍扫描，每个元素和当前候选比一次。C 内核用
  AVX2 32 路归约（四组 `vpminud` 依赖链并行），尾部标量收口；取的是数值
  本身而不是下标，并列不影响结果。O(n)、常数内存、**零堆分配**。
  无 AVX2 的平台自动退化为同语义标量扫描（`__builtin_cpu_supports` 运行期分派，
  `target("avx2")` 编译，不要求全局 `-mavx2`）。
- **绑定**：整批两次封送。
  - `perf2.min_int(list) -> int`：list 一次性转 `array('i')`（批量进），
    一次 FFI，返回标量（批量出）。
  - `perf2.min_int_buffers(buf) -> int`：`ctypes int 数组` / `array('i')` /
    连续 numpy int32 零拷贝直传，每批恰好一次 FFI（进 C + 返回 = 两次封送）。
  - `perf2.FFI_CALLS` / `reset_call_counter()` 可核对每批 FFI 进入次数。
- 另导出 `p2_min_int_ref`（旧的拷贝+qsort 实现），只作正确性/加速比对照，
  不参与生产路径。

### 验收判据与实测

判据的可执行核对在 `tests/accept_min.py`（`make test` 的一部分）与
`bench/bench_min.py`（落库 + 退出码）。WSL2 / Ryzen 7 9700X / gcc 13 -O2，
min-of-N：

| 判据 | 实测 |
| --- | --- |
| 整批只过两次封送 | list 路径进/出各 1 次；缓冲路径四档 FFI 恒为 1 |
| 五千个数求一次 ≤ 3 µs | 生产路径 ~0.6 µs（含 ctypes 派发） |
| 一千万个 ≤ 5 ms | ~0.8–1.0 ms |
| 加速比 ≥ 300 倍 | 5k ~770×、50k ~3800×、500k ~5300×、10M ~1400×（见下方口径） |
| 结果与逐个比较完全一致 | 固定例 + 4000 组 fuzz + 四档随机样本 + 全同/递增/递减/尖峰 |
| 堆占用 ≤ 输入一成 | C 内核 `--wrap` 计数为 0；生产路径 tracemalloc 额外 ~292 B |
| 5k / 50k / 500k / 10M 四点达标 | 预算按 5k=3 µs、10M=5 ms 线性内插，全部通过 |
| 全部相同返回那个值、全部递增返回首元 | 专项覆盖 |

**加速比的三种口径**（`tests/accept_min.py` 里分列打印，不混用）：

- **A 生产路径**：连续 int32 缓冲 → 一次 FFI → int。含 ctypes 派发（约
  0.25 µs 固定开销），是服务端每批的真实调用形态。
- **B 算法层**：同一份缓冲，新旧两个 C 内核走同一条 ctypes 接口。这是最严格
  的同口径；5k 档新内核总时间只有 ~0.4 µs，其中六成是 FFI 固定开销，所以
  B 在 5k 被派发成本压到 ~130×（算法本身快 ~200×），50k 起回到 600× 以上。
- **C 旧实现端到端**：题面观测到 300 µs 的那条路径（list → 逐元素 ctypes →
  拷贝+qsort）。5k 实测 ~310 µs。

**判据 4 用 A 对 C**（即题面“300 µs → 1 µs”的口径）：5k ~770×、50k ~3800×、
500k ~5300×。10M 上旧端到端逐元素封送已不可行（几百 MB、数秒），改用旧 C
内核作基线，~1400×。C 内核本身的算法收益在 10M 是内存带宽主导的稳定 ~340×
（1.15 ms 冷缓存 vs 旧 375 ms）。

### 落库与前端

`bench/bench_min.py` 把四档指标写进 `bench/min_bench.db`（表 `min_run` /
`min_point` / `min_shape` / `min_batch` / `min_value`）。`min_batch` / `min_value`
存最新一批 5,000 个样本的输入与该批截至目前的 `batch_min`，对应服务端统计表按批
落库；`bench/report_min.py` 输出 JSON，`bench/api_server.py` 以
`GET /api/timing`、`GET /api/min[?batch_id=N]`、`GET /api/batches` 提供前端
“按接口看每批最小值”的取数，`GET /` 是极简页面。
