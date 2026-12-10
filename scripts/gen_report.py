# -*- coding: utf-8 -*-
"""生成“上报文件” data/report_batches.json。

题面给出的五个离散系数档位 0.2、0.1、0.4、0.16、0.06 各造一个上报批次：
用有界确定性序列做离差模式，再按样本标准差(n-1)把离差缩放到目标 CV，
因此文件里的批次真实具有题面要求的离散系数（生成时刻度即同一口径）。
另外三类边界批次对应验收条款：
  C_CONST  全相同（12.5，可精确表示）
  C_TENTH 全相同但常量 0.1 不能精确表示（浮点均值抖动陷阱）
  M_MIXED 负数与正数混合且均值为正
  T_TINY  含 1e-300 ～ 1e-3 的极小值，考验整体缩放不变性
纯标准库、固定种子、可重复生成：python3 scripts/gen_report.py
"""
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "report_batches.json")

CV_LEVELS = [0.2, 0.1, 0.4, 0.16, 0.06]
N_TARGET = 2048
SEED = 20261211
MU = 100.0  # 上报指标的基准量级，保证五个目标批次都是正数量级数据


def lcg_unit(n, seed):
    """确定性 LCG，返回 [0, 1) 的 n 个 float（与 C 侧采样器同一家族）。"""
    s = seed & 0x7FFFFFFF
    out = []
    for _ in range(n):
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(s / 0x7FFFFFFF)
    return out


def moments(xs):
    m = math.fsum(xs) / len(xs)
    var = math.fsum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return m, math.sqrt(var)


def make_target_batch(target, index):
    u = lcg_unit(N_TARGET, SEED + index * 1009)
    # 有界离差模式 [-1, 1]：LCG 噪声叠一个低频波，分布不像纯均匀那样死板
    t = [2.0 * u[i] - 1.0 + 0.25 * math.sin(i / 37.0) for i in range(N_TARGET)]
    mt, st = moments(t)
    scale = target * abs(MU) / st
    values = [MU + scale * (t[i] - mt) for i in range(N_TARGET)]
    m, sd = moments(values)
    return {
        "batch_id": "R%d" % (index + 1),
        "role": "reported",
        "target_cv": target,
        "n": len(values),
        "mean": round(m, 12),
        "sample_std": round(sd, 12),
        "cv_check": round(sd / abs(m), 12),
        "values": values,
    }


def make_edge_batches():
    mixed_pattern = [-12.0, -7.5, -3.0, -1.0, 2.0, 5.0, 9.0, 14.0, 22.0, 30.0]
    mixed = (mixed_pattern * 16)[:160]
    mm, msd = moments(mixed)
    assert min(mixed) < 0.0 and max(mixed) > 0.0 and mm > 0.0

    tiny_n = 512
    u = lcg_unit(tiny_n, SEED + 777)
    tiny = [1.0 + 0.1 * (2.0 * u[i] - 1.0) for i in range(tiny_n)]
    # 注入跨 12 个数量级的极小上报值（含接近双精度下溢的 1e-300）
    for i, v in enumerate((1e-12, 1e-9, 1e-6, 1e-3, 1e-300)):
        tiny[i] = v
    tm, tsd = moments(tiny)

    return [
        {"batch_id": "C_CONST", "role": "constant", "target_cv": 0.0,
         "n": 256, "values": [12.5] * 256},
        {"batch_id": "C_TENTH", "role": "constant_inexact", "target_cv": 0.0,
         "n": 128, "values": [0.1] * 128},
        {"batch_id": "M_MIXED", "role": "mixed_sign", "target_cv": None,
         "n": len(mixed), "mean": round(mm, 6), "sample_std": round(msd, 6),
         "values": mixed},
        {"batch_id": "T_TINY", "role": "tiny_values", "target_cv": None,
         "n": len(tiny), "mean": round(tm, 9), "sample_std": round(tsd, 9),
         "cv_check": round(tsd / abs(tm), 9), "values": tiny},
    ]


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else OUT
    batches = [make_target_batch(c, i) for i, c in enumerate(CV_LEVELS)]
    batches.extend(make_edge_batches())
    report = {
        "schema": "cv-report/v1",
        "title": "离散系数上报文件（mini-perf-lab2 验收数据）",
        "generated_by": "scripts/gen_report.py",
        "seed": SEED,
        "convention": "CV = 样本标准差(n-1) / |均值|",
        "cv_levels_in_prompt_order": CV_LEVELS,
        "scaling_protocol": {"factor": 5, "consecutive_rounds": 5,
                             "cumulative_factor": 5 ** 5,
                             "subject": "R1"},
        "acceptance": {"scale_delta_max_pp": 0.01,
                       "latency_budget_us": 60},
        "batches": batches,
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    print("wrote %s (%d batches, %d values)" % (
        out_path, len(batches), sum(len(b["values"]) for b in batches)))
    for b in batches:
        if b.get("target_cv") is not None and "cv_check" in b:
            extra = " target=%.2f achieved=%.10f" % (b["target_cv"], b["cv_check"])
        elif "cv_check" in b:
            extra = " cv=%.10f" % b["cv_check"]
        else:
            extra = ""
        print("  %-8s role=%-18s n=%-5d%s" % (b["batch_id"], b["role"], b["n"], extra))


if __name__ == "__main__":
    main()
