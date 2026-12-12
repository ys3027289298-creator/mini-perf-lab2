# mini-perf-lab2

聚合与统计，二十个慢实现 + ctypes 绑定 + 基线。

```sh
make test            # 原有 C 自检 + 分层抽样五项验收（tests/test_stratified.c，含 3000 组随机压力）
make bench           # n=5000 的旧实现基线（bench/bench.py）
make verify-strat    # 分层抽样 C + Python/ctypes 全套验收
make bench-strat     # 分层抽样专项基准（占比/确定性/220us 预算）
make MODE=asan test  # ASan+UBSan 下跑全部 C 测试
```

## 分层抽样 `p2_stratified_sample`（采样题五项硬指标）

题面现象：30% 的第一层在一千个样本里占了七成，换种子依旧；根因是旧实现
虽然按层算了 `take = c[g]*k/n` 的配额，层内却从**全体下标** `s % n` 抽
`keys[idx]`，配额与实际落层脱节，且取整/补名额逻辑会凑不满 k。

修复（`src/perf2.c`）：

1. 一趟 O(n) 分层：动态扩容的层表 + 开址哈希（线性探测、装载率 ≤ 0.7、
   按需翻倍），层号按首次出现顺序，与 `p2_group_count` 一致；
2. 配额用**最大余数法（Hamilton）**：`q_g = floor(k·c_g/n)`，余量按
   `k·c_g mod n` 从大到小补（余数并列按层号升序，确定性）。
   `Σq_g == k` 且 `|q_g − k·c_g/n| < 1`，故各层样本占比与总体占比之差
   `< 1/k`（k=1000 时 < 0.1 个百分点，严于 1pp 线）；k≥层数时把零配额
   极小层从名额最多的层逐一座位调拨，保证每层至少 1 个（层数不变）；
3. 同层键值相同，按层写键即得正确多重集；最后用 splitmix64 + Lemire
   取模做种子驱动的 Fisher–Yates 确定性洗牌：同种子两次逐位相同，
   不同种子只换顺序、不动各层计数；
4. 边界：`n==0/k==0/NULL` 返回 0；`k==n` 原样普查返回 n；`k>n` 按有放回
   配额仍恰好返回 k。

五项验收对应：`tests/test_stratified.c`（固定层结构×8 种子、边界、
31 次计时中位数 ≤ 220us、3000 组随机压力）与
`tests/test_stratified.py`（经 `python/perf2.py` 的 `stratified_sample`
ctypes 绑定复跑同一套指标，另测 C 侧与端到端耗时）。实测题面
30/70 场景各种子均为精确的 300/700，C 侧单次中位数在 n=1000 时约 1µs、
n=10000 时约 9–25µs，远低于 220µs 预算。
