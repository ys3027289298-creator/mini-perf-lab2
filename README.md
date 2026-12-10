# mini-perf-lab2

聚合与统计，六十余个慢实现 + ctypes 绑定 + 基线。

## 构建与测试

```bash
make test        # C 单测（test_perf2 + 卡方 test_chi：边界/溢出/参考比对）
make test-py     # Python 绑定验收（tests/test_chi.py）
make bench       # bench/bench.py 基线 + 卡方验收 bench/bench_chi.py
make bench-chi   # 只跑卡方验收（任一硬指标不达标以非零码退出）
make verify      # test + test-py + bench-chi 全量闸门
make MODE=asan test   # AddressSanitizer + UBSan 构建并跑全部 C 测试
```

## 卡方拟合优度（p2_chi_square）

服务端计数表给出每桶的观测 `O` 与期望 `E`，统计量按定义
`X² = Σ (O−E)² / E`，经 `python/perf2.py` 的 `chi_square(obs, exp)` 整批
进 C（两个数组各以指针进、一个 double 结果出，每批一次 FFI 调用）。

边界口径（任务卡五条判据）：

1. **O == E 时为 0**：逐桶差为 0，结果精确 `+0.0`（不是 `-0.0`）。
2. **E == 0 的桶跳过**：比值无定义，直接 `continue`，不产生 `inf/NaN`，也不把
   误差摊到别的桶；全为 0 时结果为 0。
3. **结果非负**：每项 `(O−E)²/E ≥ 0`，累加非负；差值在 `double` 里算，
   即使计数顶到 `INT_MIN/INT_MAX` 也不会因整型相减回绕而出现负数。
4. **桶数 10..1000**：前三条在每一档都验过（C 侧与绑定层各一套）。
5. **单次 ≤ 80 µs**：`make bench-chi` 对 10/16/32/50/100/200/500/1000 桶，
   按 C 内核直调、绑定零拷贝、端到端 list 封送三个口径各测一次，实测最大
   端到端约 20 µs（k=1000），余量约 4×。

实现是 O(k) 的顺序累加，零堆分配；`chi_square` 对 list/tuple 用
`array('i')` 一次性整块转换，对 `array('i')`、连续 int32 numpy、ctypes
`c_int` 数组零拷贝复用缓冲。`chi_square_cached` 在 Python 侧按输入内容留
一份最近结果（单条），给前端/接口重复取数用；`FFI_CALLS` /
`reset_call_counter()` 可核对每批只有一次 FFI 进入。

验收与统计落库：`bench/bench_chi.py` 把计时写入 `bench/chi_bench.db` 的
`chi_batch`，头条批次（k=32）的逐桶 `O/E/贡献` 写 `chi_stat`，结论（统计量、
自由度、跳过的 0 桶数）写 `chi_concl`。`bench/report.py` 输出 JSON，
`bench/api_server.py` 提供只读接口与前端页面：

```bash
python3 bench/bench_chi.py
python3 bench/report.py            # 计时 + 最新批次逐桶统计量
python3 bench/api_server.py        # http://127.0.0.1:18892/
```
