#!/usr/bin/env bash
#
# verify.sh —— p2_moving_std（窗口 32 滑动标准差）任务五项门禁一键验收。
#
# 任务原文五项（同时满足才成立）：
#   1. 每个窗口的标准差等于该窗口内独立算出来的结果（全量对拍 + fuzz）；
#   2. 窗口为 1 时结果全为零（输出长度 n）；
#   3. 窗口等于长度时只输出一个值；
#   4. 全部相同时结果全为零（含 0.1 / 1e12 等常数）；
#   5. 五千与五万两档（w=32）耗时 best-of-N 都不超过 120 微秒
#      （C 内核门禁 + Python/ctypes 零拷贝门禁双路）。
#
# 流程：release(-O2) 干净构建 + make test（含 test_moving_std 五项/fuzz）
#       -> ASan/UBSan 干净构建 + make test MODE=asan
#       -> release C 验收台 gate（5k/50k best-of-${GATE_ITERS:-51} <= 120us）
#       -> Python/ctypes 验收（statistics.stdev 对拍 + 零拷贝 120us 门禁）
#       -> 仓库自带 make bench（含 mstd32 行，展示端到端基线对比）
# 任一步失败立即非零退出；报告落盘 artifacts/moving_std_acceptance_report.txt。
# 平台验证或人工均可直接执行： ./verify.sh [gate_iters]
set -euo pipefail
cd "$(dirname "$0")"

GATE_ITERS="${1:-${GATE_ITERS:-51}}"
export GATE_ITERS
ART=artifacts
REPORT="$ART/moving_std_acceptance_report.txt"
mkdir -p "$ART" build
: > "$REPORT"

say() { printf '%s\n' "$@" | tee -a "$REPORT"; }
stage() { say ""; say "########## $* ##########"; }

{
  echo "p2_moving_std 滑动标准差五项验收报告"
  echo "时间(UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "主机: $(uname -a)"
  echo "CPU: $(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | sed 's/^model name[[:space:]]*: //')"
  echo "在线逻辑核: $(nproc)；负载: $(cat /proc/loadavg)"
  echo "gcc: $(gcc --version | head -1)"
  echo "git: $(git rev-parse --short HEAD 2>/dev/null || echo n/a)"
  echo "GATE_ITERS: $GATE_ITERS；门禁阈值: 120 us（best-of-N）"
} | tee -a "$REPORT"

stage "[1/5] release(-O2) 干净构建 + make test（仓库自测 + 五项正确性/fuzz）"
make clean
make -j"$(nproc)"
make test 2>&1 | tee -a "$REPORT"

stage "[2/5] ASan/UBSan 干净构建 + make test MODE=asan"
make clean
make -j"$(nproc)" MODE=asan
make test MODE=asan 2>&1 | tee -a "$REPORT"

stage "[3/5] C 性能硬门禁：bench_moving_std gate（n=5000/50000, w=32, <=120us）"
make clean
make bench-mstd GATE_ITERS="$GATE_ITERS" 2>&1 | tee -a "$REPORT"

stage "[4/5] Python/ctypes 验收：statistics.stdev 对拍 + 零拷贝双档 120us 门禁"
python3 -I bench/bench_moving_std.py 2>&1 | tee -a "$REPORT"

stage "[5/5] 仓库基准 make bench（含 mstd32 端到端封装耗时，仅信息展示）"
make bench 2>&1 | tee -a "$REPORT"

say ""
say "全部验收通过：五项判据齐全（逐窗一致 / w=1 全零 / w=n 单值 / 常数全零 /"
say "5000 与 50000 两档 w=32 best-of-${GATE_ITERS} <= 120us，C 与 ctypes 双路）。"
say "报告: $REPORT"
