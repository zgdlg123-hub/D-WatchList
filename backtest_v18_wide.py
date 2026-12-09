#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V28.4 真·485万根6年全主板「早盘/盘口爆量 × 换手率 × 主力承接」宽网全因子大样本实验室
================================================================================
【29人委员会 · 1/2/3号盘口与游资 × 12/13号反过拟合 × 17号资金曲线 × 19号无未来打假 × 25号组合数学】
严格贯彻「先跑6年宽网大样本测试 → 筛出真有效因子与甜蜜区间 → 再写入实盘单一真源」铁律！

核心四大实验模块（100% 严格因果零未来函数 · 双边实扣 0.25% 滑点与税费）：
1) 【模块一 · 百万级全主板宽网单因子自由分箱体检（不提前卡死任何参数）】
   放宽底盘纳入全沪深主板（非ST/非一字板/日均成交>=3000万）近6年全部红盘与活跃样本，
   对 12 大连续因子（5日量比vr5 / 20日量比vr20 / 换手率turn / 主动买盘流net_flow / 10日吸筹量比udv10 /
   T0涨幅带 / T+1开盘涨幅 / T+1相对大盘开盘差 / 250日位置 / 近0~5%吃肉套牢 / 获利盘 / 市值与大盘环境）
   在「T0尾盘隔夜」「T+1开盘4日撑压」「T+1挂-1.2%低吸4日撑压」3套实盘买法下做全光谱单调性扫描！
2) 【模块二 · 5张双因子交叉二维热力矩阵（精准定位黄金甜蜜区与放量出货坑）】
   ① 爆量倍数(vr5) × 换手率(turn)   ② 主力主动买流(net_flow) × 换手率(turn)
   ③ 250日位置(pos250) × 爆量(vr5)  ④ 近0~5%套牢(ov05) × 换手率(turn)
   ⑤ T+1开盘涨幅(op_t1) × T0换手率(turn)
3) 【模块三 · 28套独立宽网「爆量 × 换手 × 盘口」新策略配方同台大PK】
   脱离现有四核/圣杯框架，横向覆盖 A组纯爆量换手 / B组主力流与防骗炮 / C组低位轻压骨架 /
   D组次日09:25竞价协同（含反向死水/高位出货对照组），以「超短吃肉<=10%就跑」的 3 套卖法
   （隔夜落袋 / 4日撑压 / 超短+5%卖半+8%全卖）+ 真实6年3仓复利 + 卡玛比 + 训/盲/熊校验 + BH-FDR校正终审！
4) 【模块四 · 现有 V28.3 四大冠军池（S1A精锐 / S1B正交启 / S3圣杯 / S2首板）叠加 12 项辅助条件边际增量体检】
   逐一检验「剔除低换死水 / 锁定换手甜蜜区 / 叠加爆量 / 主力强承接 / 吸筹量比 / 均价承接 /
   次日相对大盘抗跌 / 近0~5%轻套牢」能否给现有实盘体系带来显著正向增量（含 500 次日聚类置换 p_Perm 与 q_FDR）！

工程特性：100% 兼容现有 backtest_wide.yml 20路并发分片（--shard-idx / --shard-total / --merge），
--merge 阶段纯 Python 标准库零依赖，自动生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt！
================================================================================
"""

import argparse
import datetime
import glob
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

SHARD_DIR = "bt_wide_shards"
REPORT_OUT = "docs/backtest_t1_6y_report.txt"
SUMMARY_OUT = "docs/backtest_t1_6y_summary.txt"
ROUND_TRIP_COST_PCT = 0.25  # 双边滑点+印花税+佣金共 0.25%（零水分）
START_DATE = "2021-01-01"
TRAIN_END_DATE = "2023-12-31"
OOS_START_DATE = "2024-01-01"
BEAR_START = "2022-01-01"
BEAR_END = "2024-09-23"
KLINE_DAYS = 1680

QQ_SEGMENTS = [
    ("2020-01-01", "2022-04-30"),
    ("2022-05-01", "2024-08-31"),
    ("2024-09-01", "2027-12-31"),
]

# 3 套超短买法键（用于模块一全主板百万级宽网单因子体检）
WIDE_MODES = [
    ("T0_OVN",    "T0尾盘14:55买 → T+1隔夜落袋(-3.5%硬损/涨停延)"),
    ("T1_OP_4D",  "T+1 09:25开盘买 → 4日撑压闭环(-3.0%损/+3%保本/+6%高抛)"),
    ("T1_DIP_4D", "T+1挂-1.2%低吸买(高开<=+1.5%) → 4日撑压闭环"),
]

# 28 套宽网独立候选策略配方说明
RECIPE_SPECS = [
    # A组：纯爆量与换手全光谱对照（T0尾盘买，测试最纯粹的量能与换手效应）
    ("R01_wide_base",       "T0", "【A基线】全主板红阳基准(+0.5~+7% · 换手1~15% · 双MA20上)"),
    ("R02_vr15_t3_10",      "T0", "【A温和爆量】vr5 1.5~2.5x + 换手3~10% + 涨+1~+6%"),
    ("R03_vr25_t5_15",      "T0", "【A强势爆量】vr5 >=2.5x + 换手5~15% + 涨+2~+8%"),
    ("R04_vr12_20_t3_8",    "T0", "【A排毒温和】vr5 1.2~2.0x + 换手3~8% + 涨+1~+5.5%"),
    ("R05_vr32_super",      "T0", "【A超级爆量】vr5 >3.2x + 换手5~18% + 涨+2~+9%"),
    ("R06_dead_low_ctrl",   "T0", "【A反向对照】缩量低换死水(vr5<1.0 + 换手<2% + 涨+0.5~+4%)"),
    # B组：主力主动买流 + 分时均价承接 + 吸筹 + 相对强弱
    ("R07_flow45_t3_10",    "T0", "【B主力强买】主动流>=0.45 + 换手3~10% + 站均价"),
    ("R08_flow_burst_cln",  "T0", "【B爆量饱满】vr5>=1.5 + 主动流>=0.45 + 上影<0.25 + 换手3~10%"),
    ("R09_udv125_t3_10",    "T0", "【B吸筹放量】10日吸筹udv>=1.25 + vr5>=1.3 + 换手3~10%"),
    ("R10_flow50_t5_12",    "T0", "【B活跃强攻】主动流>=0.50 + 换手5~12% + 涨+2~+6% + 站均价"),
    ("R11_trap_upper_ctrl", "T0", "【B反向对照】放量冲高回落骗炮(vr5>=2.0 + 破均价或上影>=0.40)"),
    ("R12_alpha2_burst",    "T0", "【B逆势领涨】vr5>=1.5 + 超额Alpha>=+2.0% + 换手3~10% + 站均价"),
    # C组：爆量换手 × 低位轻压骨架 × 市值分层
    ("R13_low_ov10_t3_10",  "T0", "【C低位轻压】年位<=50% + 近套<=10% + vr5>=1.3 + 换手3~10%"),
    ("R14_low_ov_vr12_20",  "T0", "【C低位温和】年位<=50% + 近套<=10% + vr5 1.2~2.0 + 换手3~8% + 站均价"),
    ("R15_low_ov_vr32",     "T0", "【C低位超爆】年位<=55% + 近套<=10% + vr5>3.2 + 换手4~15%"),
    ("R16_low_flow_udv",    "T0", "【C低位全优】年位<=55% + 近套<=12% + 主动流>=0.45 + udv>=1.2 + 换3~10%"),
    ("R17_small_cap_burst", "T0", "【C小中盘爆】市值20~120亿 + 年位<=55% + 近套<=10% + vr5>=1.5 + 换3~10%"),
    ("R18_high_pos_ctrl",   "T0", "【C反向对照】高位爆量高换(年位>70% + vr5>=2.0 + 换手>=8%)"),
    ("R19_vcp_coil_burst",  "T0", "【C蓄势点火】近20日窄幅<=22%/缩幅 + vr5>=1.5 + 换手3~10% + 站均价"),
    ("R20_bbi_cross_burst", "T0", "【C放量穿线】放量站上BBI(vr5>=1.3) + 主动流>=0.35 + 换手3~10%"),
    # D组：T0 爆量换手初筛 → 次日 09:25 竞价定型买进（完全贴合 09:25~09:35 临盘节奏）
    ("R21_t1_flat_burst",   "T1", "【D平开直买】T0低位轻压放量换3~10% → T+1开-1.5~+1.5%开盘直买"),
    ("R22_t1_dip_op",       "T1", "【D低开直买】T0低位轻压放量换3~10% → T+1低开-3.5~-0.5%开盘直买"),
    ("R23_t1_high_op",      "T1", "【D高开抢筹】T0放量换3~10%主动流强 → T+1高开+1.0~+3.5%开盘直买"),
    ("R24_t1_rel_sh_anti",  "T1", "【D逆势抗跌】T0低位轻压放量换3~10% → T+1相对沪>=+0.5%(开-2~+2%)直买"),
    ("R25_t1_dip12_limit",  "T1", "【D挂单低吸】T0低位轻压放量换3~10% → T+1挂-1.2%低吸(高开<=+1.5%)"),
    ("R26_t1_dip15_flow",   "T1", "【D深吸主力】T0低位轻压+主动流>=0.45+udv>=1.2 → T+1挂-1.5%低吸"),
    ("R27_t1_calm_mkt",     "T1", "【D静盘低吸】T0低位轻压放量换3~10% → T+1沪开<=+0.4%且股开-3~0%直买"),
    ("R28_t1_dead_ctrl",    "T1", "【D反向对照】T0缩量低换死水(vr5<1.0, 换<2%) → T+1开-1.5~+1.5%直买"),
]

# 模块四：给现有 V28.3 四大冠军池叠加的 12 项辅助过滤条件
AUX_FILTERS = [
    ("f00_baseline",     "现行V28.3基准（不叠加任何新增辅助过滤）"),
    ("f01_no_dead_t2",   "剔除低换死水：换手率 >= 2.0%"),
    ("f02_no_dead_t3",   "剔除偏冷换手：换手率 >= 3.0%"),
    ("f03_sweet_t3_10",  "锁定换手甜蜜区：3.0% <= 换手率 <= 10.0%"),
    ("f04_sweet_t2_8",   "锁定低中换手区：2.0% <= 换手率 <= 8.0%"),
    ("f05_ban_hot_t12",  "剔除过热爆换：换手率 <= 12.0%"),
    ("f06_vr_mild_12_20","温和放量过滤：1.2 <= vr5 < 2.0（避缩量与2~3.2毒量）"),
    ("f07_vr_burst_15",  "放量点火过滤：vr5 >= 1.5"),
    ("f08_flow_strong",  "主力主动买流强：net_flow >= 0.35"),
    ("f09_udv_120",      "10日吸筹量比强：udv10 >= 1.20"),
    ("f10_vwap_clean",   "均价承接饱满阳：站稳分时均价 且 上影线 < 0.25"),
    ("f11_rel_sh_anti",  "次日09:25抗跌抢筹：相对上证开盘差 >= -0.5%"),
    ("f12_ov05_light",   "近0~5%吃肉路畅通：ov05 <= 10.0%"),
    ("f13_combo_t3_flow","组合过滤：换手3~10% + 主动买流>=0.30 + 近套<=12%"),
    ("f14_dead_only",    "【反向对照】仅看换手<2.0%的冷清死水股表现"),
]


# ==============================================================================
# 第一部分：纯标准库流式聚合器、BH-FDR校正、置换检验与账户仿真（--merge 零三方依赖）
# ==============================================================================

# 流式桶数组布局 (16元素，全标准库JSON极速合并):
# 0:n, 1:wins, 2:sum_r, 3:gp, 4:gl, 5:big5, 6:big10, 7:deep_l,
# 8:sum_m1(T+1冲高), 9:hit_m1_3(T+1冲高>=3%), 10:hit_m1_5(T+1冲高>=5%), 11:sum_dd1(T+1最大回撤),
# 12:tr_n, 13:tr_sum, 14:oo_n, 15:oo_sum, 16:br_n, 17:br_sum
ACC_LEN = 18


def _new_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, 0, 0.0, 0, 0.0, 0, 0.0, 0, 0.0]


def _acc_add(acc, ret_v, m1_v, dd1_v, dt_str):
    acc[0] += 1
    if ret_v > 0.0:
        acc[1] += 1
        acc[3] += ret_v
    elif ret_v < 0.0:
        acc[4] += abs(ret_v)
    acc[2] += ret_v
    if ret_v >= 5.0:
        acc[5] += 1
    if ret_v >= 10.0:
        acc[6] += 1
    if ret_v <= -4.5:
        acc[7] += 1
    acc[8] += m1_v
    if m1_v >= 3.0:
        acc[9] += 1
    if m1_v >= 5.0:
        acc[10] += 1
    acc[11] += dd1_v
    if dt_str <= TRAIN_END_DATE:
        acc[12] += 1
        acc[13] += ret_v
    if dt_str >= OOS_START_DATE:
        acc[14] += 1
        acc[15] += ret_v
    if BEAR_START <= dt_str <= BEAR_END:
        acc[16] += 1
        acc[17] += ret_v


def _acc_merge(dst, src):
    for k in range(ACC_LEN):
        dst[k] += src[k]


def wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def _acc_to_metrics(acc):
    n = int(acc[0])
    if n <= 0:
        return {
            "n": 0, "win": 0.0, "w_lo": 0.0, "avg": 0.0, "pf": 0.0,
            "big5": 0.0, "big10": 0.0, "deep_l": 0.0,
            "m1": 0.0, "m1_3": 0.0, "m1_5": 0.0, "dd1": 0.0,
            "tr_avg": 0.0, "oo_avg": 0.0, "br_avg": 0.0,
        }
    wins = int(acc[1])
    gp, gl = float(acc[3]), float(acc[4])
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "w_lo": round(wilson_lower_95(wins, n), 1),
        "avg": round(acc[2] / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "big5": round(acc[5] / n * 100.0, 1),
        "big10": round(acc[6] / n * 100.0, 1),
        "deep_l": round(acc[7] / n * 100.0, 1),
        "m1": round(acc[8] / n, 2),
        "m1_3": round(acc[9] / n * 100.0, 1),
        "m1_5": round(acc[10] / n * 100.0, 1),
        "dd1": round(acc[11] / n, 2),
        "tr_avg": round(acc[13] / acc[12], 2) if acc[12] > 0 else 0.0,
        "oo_avg": round(acc[15] / acc[14], 2) if acc[14] > 0 else 0.0,
        "br_avg": round(acc[17] / acc[16], 2) if acc[16] > 0 else 0.0,
    }


def bh_fdr_adjust(p_vals):
    """Benjamini-Hochberg 多重检验 FDR 校正 q 值"""
    m = len(p_vals)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_vals), key=lambda x: x[1])
    q = [1.0] * m
    prev_q = 1.0
    for rank_rev in range(m, 0, -1):
        orig_idx, pv = indexed[rank_rev - 1]
        cur_q = min(prev_q, float(pv) * m / rank_rev, 1.0)
        q[orig_idx] = round(cur_q, 4)
        prev_q = cur_q
    return q


def day_cluster_perm_p_zero(day_ret_lists, n_perm=500, seed=42):
    """按买入日聚类做符号翻转置换检验（H0: 策略单笔均值 <= 0）"""
    day_sums = []
    tot_n = 0
    tot_s = 0.0
    for arr in day_ret_lists.values():
        if not arr:
            continue
        s = sum(arr)
        day_sums.append(s)
        tot_s += s
        tot_n += len(arr)
    if tot_n < 15 or not day_sums:
        return 1.0
    obs = tot_s / tot_n
    if obs <= 0.0:
        return 1.0
    rng = random.Random(seed)
    exceed = 0
    for _ in range(n_perm):
        sv = 0.0
        for ds in day_sums:
            sv += ds if rng.random() < 0.5 else -ds
        if (sv / tot_n) >= obs:
            exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def filter_perm_p_vs_base(items, keep_flags, n_perm=500, seed=42):
    """按日聚类置换检验：检验辅助条件过滤后的均值是否显著高于未过滤基准均值"""
    n_all = len(items)
    n_keep = sum(1 for f in keep_flags if f)
    if n_all < 20 or n_keep < 12 or n_keep == n_all:
        return 1.0
    base_avg = sum(it["r"] for it in items) / n_all
    keep_avg = sum(it["r"] for it, f in zip(items, keep_flags) if f) / n_keep
    obs_delta = keep_avg - base_avg
    if obs_delta <= 0.0:
        return 1.0
    by_day = defaultdict(list)
    for it, f in zip(items, keep_flags):
        if f:
            by_day[it["d1"]].append(it["r"] - base_avg)
    day_sums = [sum(v) for v in by_day.values()]
    rng = random.Random(seed)
    exceed = 0
    for _ in range(n_perm):
        sv = 0.0
        for ds in day_sums:
            sv += ds if rng.random() < 0.5 else -ds
        if (sv / n_keep) >= obs_delta:
            exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def simulate_portfolio_from_day_cands(by_buy_day, cal_dates, cal_pos, exit_idx=0, max_slots=3, slot_weight=1.0 / 3.0):
    """
    严格因果 3 仓固定槽位真实 6 年复利仿真。
    by_buy_day[date] = list of (score, ovn_ret, tp6_ret, tp6_hd, q8_ret, q8_hd)
    exit_idx: 0 -> E_OVN(1日), 1 -> E_TP6(tp6_hd), 2 -> E_QUICK8(q8_hd)
    """
    n_cal = len(cal_dates)
    active = []
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    yr_start = {}
    yr_end = {}
    trades_done = 0
    hds = []

    for d in cal_dates:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = eq
        if active:
            still = []
            for ex_d, r_pct, hd in active:
                if ex_d <= d:
                    eq *= (1.0 + slot_weight * (r_pct / 100.0))
                    trades_done += 1
                    hds.append(hd)
                else:
                    still.append((ex_d, r_pct, hd))
            active = still
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

        cands = by_buy_day.get(d)
        if cands and len(active) < max_slots:
            cands_sorted = sorted(cands, key=lambda x: x[0], reverse=True)
            free = max_slots - len(active)
            bi = cal_pos.get(d, 0)
            for row in cands_sorted[:free]:
                if exit_idx == 0:
                    rv, hd = float(row[1]), 1
                elif exit_idx == 1:
                    rv, hd = float(row[2]), int(row[3])
                else:
                    rv, hd = float(row[4]), int(row[5])
                ei = min(bi + max(hd, 1), n_cal - 1)
                active.append((cal_dates[ei], rv, hd))
        yr_end[yr] = eq

    for _, r_pct, hd in active:
        eq *= (1.0 + slot_weight * (r_pct / 100.0))
        trades_done += 1
        hds.append(hd)
    if cal_dates:
        yr_end[cal_dates[-1][:4]] = eq
    if eq > peak:
        peak = eq
    dd = (eq / peak - 1.0) * 100.0
    if dd < max_dd:
        max_dd = dd

    yr_rets = {}
    pos_yrs = 0
    for yr in sorted(yr_start.keys()):
        if "2021" <= yr <= "2026" and yr_start[yr] > 0:
            ry = round((yr_end[yr] / yr_start[yr] - 1.0) * 100.0, 1)
            yr_rets[yr] = ry
            if ry > 0:
                pos_yrs += 1
    tot_ret = round((eq - 1.0) * 100.0, 1)
    n_yrs = max(len(yr_rets), 1)
    cagr = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = round(cagr / max(abs(max_dd), 1.0), 2)
    avg_hd = round(sum(hds) / len(hds), 2) if hds else 0.0
    return {
        "trades": trades_done,
        "tot": tot_ret,
        "cagr": round(cagr, 1),
        "dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "yr_rets": yr_rets,
        "avg_hd": avg_hd,
    }


def simulate_pool_subset(items, cal_dates, cal_pos, max_slots=3, slot_weight=1.0 / 3.0):
    by_buy = defaultdict(list)
    for it in items:
        by_buy[it["d1"]].append((float(it["sc"]), float(it["r"]), float(it["r"]), int(it["hd"]), float(it["r"]), int(it["hd"])))
    return simulate_portfolio_from_day_cands(by_buy, cal_dates, cal_pos, exit_idx=1, max_slots=max_slots, slot_weight=slot_weight)


# ==============================================================================
# 第二部分：因子分箱定义（全光谱不卡死）
# ==============================================================================

FACTOR_GROUPS = [
    ("vr5",      "① 5日量比 vr5（爆量倍数）",       ["<0.7", "0.7~1.0", "1.0~1.5", "1.5~2.0", "2.0~3.2", "3.2~5.0", ">=5.0"]),
    ("vr20",     "② 20日量比 vr20（突兀放量）",      ["<0.8", "0.8~1.2", "1.2~1.8", "1.8~2.8", "2.8~4.5", ">=4.5"]),
    ("turn",     "③ 换手率 turn（冷清→黄金→过热）",   ["<1%", "1~2%", "2~3%", "3~5%", "5~8%", "8~12%", "12~18%", ">=18%"]),
    ("net_flow", "④ 主力主动买盘流代理 net_flow",     ["<-0.3", "-0.3~0", "0~0.25", "0.25~0.50", "0.50~0.75", ">=0.75"]),
    ("udv10",    "⑤ 10日涨跌吸筹量比 udv10",         ["<0.85", "0.85~1.10", "1.10~1.35", "1.35~1.70", ">=1.70"]),
    ("pct0",     "⑥ 信号日涨幅带 pct_t0",            ["-2~0%", "0~2%", "2~4%", "4~6%", "6~8.5%", ">=8.5%"]),
    ("op1",      "⑦ 次日09:25开盘涨幅 op_t1",        ["<-3.5%", "-3.5~-1.5%", "-1.5~-0.5%", "-0.5~+0.5%", "+0.5~+1.5%", "+1.5~+3.5%", ">=+3.5%"]),
    ("rel_sh",   "⑧ 次日相对上证开盘强弱 rel_sh",     ["<-2.0%", "-2.0~-0.5%", "-0.5~+0.5%", "+0.5~+2.0%", ">=+2.0%"]),
    ("pos250",   "⑨ 250日结构位置 pos250",           ["<=30%", "30~50%", "50~70%", ">70%"]),
    ("ov05",     "⑩ 近0~5%吃肉路套牢 ov05",          ["<=5%", "5~10%", "10~18%", ">18%"]),
    ("win",      "⑪ 获利盘比例 winner",              ["<=35%", "35~60%", "60~80%", ">80%"]),
    ("mv_env",   "⑫ 市值 · 均价承接 · 大盘环境",      ["市值15~40亿", "市值40~80亿", "市值80~150亿", "市值150~500亿", "均价上+短上影", "破均价或长上影", "双MA20上·暖盘", "双MA20上·分化", "破20日线·弱市", "财报盈利", "财报亏损"]),
]

HEATMAP_SPECS = [
    ("hm_vr5_turn",   "热力矩阵1 · 爆量倍数(vr5) × 换手率(turn)",
     ["<1.0", "1.0~1.5", "1.5~2.0", "2.0~3.2", ">=3.2"],
     ["<2%", "2~3%", "3~5%", "5~8%", "8~12%", ">=12%"]),
    ("hm_flow_turn",  "热力矩阵2 · 主力主动买盘(net_flow) × 换手率(turn)",
     ["<0", "0~0.35", "0.35~0.60", ">=0.60"],
     ["<2%", "2~5%", "5~8%", "8~12%", ">=12%"]),
    ("hm_pos_vr5",    "热力矩阵3 · 250日位置(pos250) × 爆量倍数(vr5)",
     ["<=35%", "35~55%", "55~75%", ">75%"],
     ["<1.0", "1.0~1.5", "1.5~2.0", "2.0~3.2", ">=3.2"]),
    ("hm_ov05_turn",  "热力矩阵4 · 近0~5%吃肉套牢(ov05) × 换手率(turn)",
     ["<=5%", "5~10%", "10~18%", ">18%"],
     ["<2%", "2~5%", "5~8%", "8~12%", ">=12%"]),
    ("hm_op1_turn",   "热力矩阵5 · 次日开盘涨幅(op_t1) × T0换手率(turn)",
     ["<-1.5%", "-1.5~0%", "0~+1.5%", "+1.5~+3.5%", ">=+3.5%"],
     ["<2%", "2~5%", "5~8%", "8~12%", ">=12%"]),
]


def _bin_vr5(v):
    return "<0.7" if v < 0.7 else ("0.7~1.0" if v < 1.0 else ("1.0~1.5" if v < 1.5 else ("1.5~2.0" if v < 2.0 else ("2.0~3.2" if v < 3.2 else ("3.2~5.0" if v < 5.0 else ">=5.0")))))

def _bin_vr5_hm(v):
    return "<1.0" if v < 1.0 else ("1.0~1.5" if v < 1.5 else ("1.5~2.0" if v < 2.0 else ("2.0~3.2" if v < 3.2 else ">=3.2")))

def _bin_vr20(v):
    return "<0.8" if v < 0.8 else ("0.8~1.2" if v < 1.2 else ("1.2~1.8" if v < 1.8 else ("1.8~2.8" if v < 2.8 else ("2.8~4.5" if v < 4.5 else ">=4.5"))))

def _bin_turn(v):
    return "<1%" if v < 1.0 else ("1~2%" if v < 2.0 else ("2~3%" if v < 3.0 else ("3~5%" if v < 5.0 else ("5~8%" if v < 8.0 else ("8~12%" if v < 12.0 else ("12~18%" if v < 18.0 else ">=18%"))))))

def _bin_turn_hm6(v):
    return "<2%" if v < 2.0 else ("2~3%" if v < 3.0 else ("3~5%" if v < 5.0 else ("5~8%" if v < 8.0 else ("8~12%" if v < 12.0 else ">=12%"))))

def _bin_turn_hm5(v):
    return "<2%" if v < 2.0 else ("2~5%" if v < 5.0 else ("5~8%" if v < 8.0 else ("8~12%" if v < 12.0 else ">=12%")))

def _bin_flow(v):
    return "<-0.3" if v < -0.3 else ("-0.3~0" if v < 0.0 else ("0~0.25" if v < 0.25 else ("0.25~0.50" if v < 0.50 else ("0.50~0.75" if v < 0.75 else ">=0.75"))))

def _bin_flow_hm(v):
    return "<0" if v < 0.0 else ("0~0.35" if v < 0.35 else ("0.35~0.60" if v < 0.60 else ">=0.60"))

def _bin_udv(v):
    return "<0.85" if v < 0.85 else ("0.85~1.10" if v < 1.10 else ("1.10~1.35" if v < 1.35 else ("1.35~1.70" if v < 1.70 else ">=1.70")))

def _bin_pct0(v):
    return "-2~0%" if v < 0.0 else ("0~2%" if v < 2.0 else ("2~4%" if v < 4.0 else ("4~6%" if v < 6.0 else ("6~8.5%" if v < 8.5 else ">=8.5%"))))

def _bin_op1(v):
    return "<-3.5%" if v < -3.5 else ("-3.5~-1.5%" if v < -1.5 else ("-1.5~-0.5%" if v < -0.5 else ("-0.5~+0.5%" if v < 0.5 else ("+0.5~+1.5%" if v < 1.5 else ("+1.5~+3.5%" if v < 3.5 else ">=+3.5%")))))

def _bin_op1_hm(v):
    return "<-1.5%" if v < -1.5 else ("-1.5~0%" if v < 0.0 else ("0~+1.5%" if v < 1.5 else ("+1.5~+3.5%" if v < 3.5 else ">=+3.5%")))

def _bin_rel_sh(v):
    return "<-2.0%" if v < -2.0 else ("-2.0~-0.5%" if v < -0.5 else ("-0.5~+0.5%" if v < 0.5 else ("+0.5~+2.0%" if v < 2.0 else ">=+2.0%")))

def _bin_pos250(v):
    return "<=30%" if v <= 30.0 else ("30~50%" if v <= 50.0 else ("50~70%" if v <= 70.0 else ">70%"))

def _bin_pos_hm(v):
    return "<=35%" if v <= 35.0 else ("35~55%" if v <= 55.0 else ("55~75%" if v <= 75.0 else ">75%"))

def _bin_ov05(v):
    return "<=5%" if v <= 5.0 else ("5~10%" if v <= 10.0 else ("10~18%" if v <= 18.0 else ">18%"))

def _bin_win(v):
    return "<=35%" if v <= 35.0 else ("35~60%" if v <= 60.0 else ("60~80%" if v <= 80.0 else ">80%"))


# ==============================================================================
# 第三部分：报告合并生成器（纯标准库，--merge 模式）
# ==============================================================================

def _eval_aux_filter(fk, it):
    tn = float(it["tn"])
    vr5 = float(it["vr5"])
    nf = float(it["nf"])
    udv = float(it["udv"])
    vh = bool(it["vh"])
    ush = float(it["ush"])
    rsh = float(it["rsh"])
    o5 = float(it["o5"])
    if fk == "f00_baseline":
        return True
    if fk == "f01_no_dead_t2":
        return tn >= 2.0
    if fk == "f02_no_dead_t3":
        return tn >= 3.0
    if fk == "f03_sweet_t3_10":
        return 3.0 <= tn <= 10.0
    if fk == "f04_sweet_t2_8":
        return 2.0 <= tn <= 8.0
    if fk == "f05_ban_hot_t12":
        return tn <= 12.0
    if fk == "f06_vr_mild_12_20":
        return 1.2 <= vr5 < 2.0
    if fk == "f07_vr_burst_15":
        return vr5 >= 1.5
    if fk == "f08_flow_strong":
        return nf >= 0.35
    if fk == "f09_udv_120":
        return udv >= 1.20
    if fk == "f10_vwap_clean":
        return vh and (ush < 0.25)
    if fk == "f11_rel_sh_anti":
        return rsh >= -0.5
    if fk == "f12_ov05_light":
        return o5 <= 10.0
    if fk == "f13_combo_t3_flow":
        return (3.0 <= tn <= 10.0) and (nf >= 0.30) and (o5 <= 12.0)
    if fk == "f14_dead_only":
        return tn < 2.0
    return True


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = 0
    total_bars = 0
    year_cov = defaultdict(int)
    daily_mkt = defaultdict(lambda: [0, 0, 0])
    cal_set = set()

    # 模块一：wide_fac[mode][group][bin] -> acc
    wide_fac = {m: {g: {b: _new_acc() for b in bins} for g, _, bins in FACTOR_GROUPS} for m, _ in WIDE_MODES}
    # 模块二：heatmaps[hm_key][mode][r_bin|c_bin] -> acc
    hm_modes = ("T0_OVN", "T1_DIP_4D")
    heatmaps = {hk: {m: defaultdict(_new_acc) for m in hm_modes} for hk, _, _, _ in HEATMAP_SPECS}
    # 模块三：recipe_acc[rid][exit_k] -> acc, recipe_day_top[rid][d] -> list of tuples
    recipe_acc = {rid: {ek: _new_acc() for ek in ("E_OVN", "E_TP6", "E_Q8")} for rid, _, _ in RECIPE_SPECS}
    recipe_day_top = {rid: defaultdict(list) for rid, _, _ in RECIPE_SPECS}
    # 模块四：pools
    pools_data = {"S1A": [], "S1B": [], "S3": [], "S2": []}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for d, vec in (obj.get("daily_mkt") or {}).items():
                cal_set.add(d)
                acc = daily_mkt[d]
                for k in range(3):
                    acc[k] += int(vec[k])

            wf_in = obj.get("wide_fac") or {}
            for m, gmap in wf_in.items():
                if m not in wide_fac:
                    continue
                for g, bmap in gmap.items():
                    if g not in wide_fac[m]:
                        continue
                    for b, arr in bmap.items():
                        if b in wide_fac[m][g]:
                            _acc_merge(wide_fac[m][g][b], arr)

            hm_in = obj.get("heatmaps") or {}
            for hk, mmap in hm_in.items():
                if hk not in heatmaps:
                    continue
                for m, cellmap in mmap.items():
                    if m not in heatmaps[hk]:
                        continue
                    for ck, arr in cellmap.items():
                        _acc_merge(heatmaps[hk][m][ck], arr)

            ra_in = obj.get("recipe_acc") or {}
            for rid, emap in ra_in.items():
                if rid not in recipe_acc:
                    continue
                for ek, arr in emap.items():
                    if ek in recipe_acc[rid]:
                        _acc_merge(recipe_acc[rid][ek], arr)

            rt_in = obj.get("recipe_day_top") or {}
            for rid, dmap in rt_in.items():
                if rid not in recipe_day_top:
                    continue
                for d, rows in dmap.items():
                    recipe_day_top[rid][d].extend(rows)

            for pk in ("S1A", "S1B", "S3", "S2"):
                pools_data[pk].extend(obj.get(pk) or [])
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    cal_dates = sorted(cal_set)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = []
    summ = []
    rep.append("=" * 116)
    rep.append("V28.4 真·485万根6年全主板「爆量 × 换手率 × 主力承接 × 开盘强弱」宽网全因子大样本实验室战报")
    rep.append(f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} (北京时间) | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根")
    rep.append(f"逐年覆盖：{yr_cov_str}")
    rep.append(f"样本内(训)：{START_DATE}~{TRAIN_END_DATE} | 样本外(盲)：{OOS_START_DATE}~最新 | 熊市段：{BEAR_START}~{BEAR_END}")
    rep.append("严苛底线：双边实扣 0.25% 滑点与税费 · 零未来函数 · 百万级全光谱不卡死分箱 · 500次日聚类置换 + BH-FDR校正")
    rep.append("=" * 116)
    summ.append("V28.4 6年全主板「爆量 × 换手 × 主力承接」宽网实验室 · 决策摘要")
    summ.append(f"有效主板股={total_stocks} | K线={total_bars:,} | 时间={now_bj.strftime('%Y-%m-%d %H:%M:%S')}")

    # -------------------- 模块一输出 --------------------
    rep.append("\n" + "#" * 116)
    rep.append("🔬 模块一 · 全主板百万级宽网单因子自由分箱体检（不提前卡死阈值，全光谱找有效因子与毒药坑）")
    rep.append("#" * 116)
    summ.append("\n【一、单因子全光谱最亮发现（按 T1挂-1.2%低吸4日撑压 vs T0尾盘隔夜）】")

    for g_key, g_title, g_bins in FACTOR_GROUPS:
        rep.append(f"\n【{g_title}】")
        for m_key, m_desc in WIDE_MODES:
            rep.append(f"  ▸ 买法 [{m_key}] {m_desc}")
            rep.append(
                f"    {'区间分箱':<14} | {'样本数':>8} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'PF':>5} | "
                f"{'T1冲>=3%':>7} | {'T1冲>=5%':>7} | {'深亏':>5} | {'训均':>6} | {'盲均':>6} | {'熊均':>6}"
            )
            rep.append("    " + "-" * 108)
            best_b, best_avg = None, -999.0
            worst_b, worst_avg = None, 999.0
            for b in g_bins:
                mt = _acc_to_metrics(wide_fac[m_key][g_key][b])
                rep.append(
                    f"    {b:<14} | {mt['n']:>8,} | {mt['win']:>4.1f}% | {mt['w_lo']:>4.1f}% | {mt['avg']:>+5.2f}% | "
                    f"{mt['pf']:>5.2f} | {mt['m1_3']:>6.1f}% | {mt['m1_5']:>6.1f}% | {mt['deep_l']:>4.1f}% | "
                    f"{mt['tr_avg']:>+5.2f}% | {mt['oo_avg']:>+5.2f}% | {mt['br_avg']:>+5.2f}%"
                )
                if mt["n"] >= 300:
                    if mt["avg"] > best_avg:
                        best_avg, best_b = mt["avg"], (b, mt)
                    if mt["avg"] < worst_avg:
                        worst_avg, worst_b = mt["avg"], (b, mt)
            if m_key == "T1_DIP_4D" and best_b and worst_b:
                summ.append(
                    f"  · {g_title:<22} | 最优=[{best_b[0]}] 胜{best_b[1]['win']}%/均{best_b[1]['avg']:+.2f}%/PF{best_b[1]['pf']}(训{best_b[1]['tr_avg']:+.2f}/盲{best_b[1]['oo_avg']:+.2f}) "
                    f"| 最差=[{worst_b[0]}] 均{worst_b[1]['avg']:+.2f}%"
                )

    # -------------------- 模块二输出：5 张二维交叉热力矩阵 --------------------
    rep.append("\n" + "#" * 116)
    rep.append("🔥 模块二 · 5 张双因子交叉二维热力矩阵（每格格式：均盈% / 胜率% (样本数)，直接定位黄金甜蜜区）")
    rep.append("#" * 116)
    for hk, h_title, row_bins, col_bins in HEATMAP_SPECS:
        rep.append(f"\n【{h_title}】")
        for m_key in hm_modes:
            rep.append(f"  ▸ 模式={m_key}")
            rc_lbl = "行/列"
            hdr = f"    {rc_lbl:<10} | " + " | ".join(f"{cb:^19}" for cb in col_bins)
            rep.append(hdr)
            rep.append("    " + "-" * (len(hdr) - 4))
            for rb in row_bins:
                cells = []
                for cb in col_bins:
                    mt = _acc_to_metrics(heatmaps[hk][m_key].get(f"{rb}|{cb}", _new_acc()))
                    if mt["n"] < 30:
                        cells.append(f"{'--':^19}")
                    else:
                        star = "★" if (mt["avg"] >= 0.80 and mt["tr_avg"] > 0 and mt["oo_avg"] > 0) else (" " if mt["avg"] >= 0 else "!")
                        cells.append(f"{star}{mt['avg']:>+5.2f}%/{mt['win']:>4.1f}%({mt['n']:>5})"[:19].center(19))
                rep.append(f"    {rb:<10} | " + " | ".join(cells))

    # -------------------- 模块三输出：28 套独立宽网新策略大 PK --------------------
    rep.append("\n" + "#" * 116)
    rep.append("🏆 模块三 · 28 套独立宽网「爆量 × 换手 × 盘口」候选配方同台大 PK（含 6 年 3 仓复利 + 卡玛 + BH-FDR）")
    rep.append("#" * 116)
    summ.append("\n【二、28 套独立宽网配方 Top 8（4日撑压闭环 · 按卡玛比与样本外稳健度排序）】")

    r_rows_eval = []
    raw_p_list = []
    for idx_r, (rid, m_tag, r_desc) in enumerate(RECIPE_SPECS):
        m_ovn = _acc_to_metrics(recipe_acc[rid]["E_OVN"])
        m_tp6 = _acc_to_metrics(recipe_acc[rid]["E_TP6"])
        m_q8 = _acc_to_metrics(recipe_acc[rid]["E_Q8"])
        # 用日 Top 候选做精确 3 仓仿真 + 日聚类置换 p 值
        day_top = recipe_day_top[rid]
        sim_ovn = simulate_portfolio_from_day_cands(day_top, cal_dates, cal_pos, exit_idx=0, max_slots=3, slot_weight=1.0 / 3.0)
        sim_tp6 = simulate_portfolio_from_day_cands(day_top, cal_dates, cal_pos, exit_idx=1, max_slots=3, slot_weight=1.0 / 3.0)
        sim_q8 = simulate_portfolio_from_day_cands(day_top, cal_dates, cal_pos, exit_idx=2, max_slots=3, slot_weight=1.0 / 3.0)
        # 取每个交易日最高分前3只的 E_TP6 净收益做日聚类置换检验
        day_rets_tp6 = {}
        for d, arr in day_top.items():
            top3 = sorted(arr, key=lambda x: x[0], reverse=True)[:3]
            day_rets_tp6[d] = [float(x[2]) for x in top3]
        p_val = day_cluster_perm_p_zero(day_rets_tp6, n_perm=500, seed=100 + idx_r)
        raw_p_list.append(p_val)
        r_rows_eval.append((rid, m_tag, r_desc, m_ovn, m_tp6, m_q8, sim_ovn, sim_tp6, sim_q8, p_val))

    q_fdr_list = bh_fdr_adjust(raw_p_list)

    rep.append(
        f"{'配方代码':<20} | {'总样本':>7} | {'隔夜胜/均':>12} | {'4日胜/均/PF':>17} | {'超短8胜/均':>12} | "
        f"{'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'4日6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | {'q_FDR':>6} | 规则"
    )
    rep.append("-" * 168)
    ranked_r = []
    for (rid, m_tag, r_desc, m_ovn, m_tp6, m_q8, sim_ovn, sim_tp6, sim_q8, p_val), qv in zip(r_rows_eval, q_fdr_list):
        rep.append(
            f"{rid:<20} | {m_tp6['n']:>7,} | {m_ovn['win']:>4.1f}%/{m_ovn['avg']:>+5.2f}% | "
            f"{m_tp6['win']:>4.1f}%/{m_tp6['avg']:>+5.2f}%/{m_tp6['pf']:>4.2f} | "
            f"{m_q8['win']:>4.1f}%/{m_q8['avg']:>+5.2f}% | "
            f"{m_tp6['tr_avg']:>+5.2f}% | {m_tp6['oo_avg']:>+5.2f}% | {m_tp6['br_avg']:>+5.2f}% | "
            f"{sim_tp6['tot']:>+7.1f}% | {sim_tp6['dd']:>+5.1f}% | {sim_tp6['calmar']:>5.2f} | "
            f"{sim_tp6['pos_yrs']:>4} | {qv:>6.4f} | {r_desc}"
        )
        if m_tp6["n"] >= 80:
            ranked_r.append((sim_tp6["calmar"], m_tp6["oo_avg"], rid, m_tp6, sim_tp6, m_ovn, sim_ovn, qv, r_desc))

    ranked_r.sort(key=lambda x: (1 if (x[3]["tr_avg"] > 0 and x[3]["oo_avg"] > 0 and x[7] <= 0.10) else 0, x[0], x[1]), reverse=True)
    for idx_k, (_, _, rid, m_tp6, sim_tp6, m_ovn, sim_ovn, qv, r_desc) in enumerate(ranked_r[:8], 1):
        summ.append(
            f"  #{idx_k} {rid:<19} | 4日6年{sim_tp6['tot']:>+6.1f}% / 回撤{sim_tp6['dd']:>+5.1f}% / 卡玛{sim_tp6['calmar']:.2f} / 正年{sim_tp6['pos_yrs']} "
            f"| 训{m_tp6['tr_avg']:+.2f}% / 盲{m_tp6['oo_avg']:+.2f}% / q={qv:.4f} | 隔夜6年{sim_ovn['tot']:>+6.1f}% | {r_desc}"
        )

    # -------------------- 模块四输出：给现有 V28.3 四大冠军池叠加 12 项辅助条件 --------------------
    rep.append("\n" + "#" * 116)
    rep.append("⚡ 模块四 · 现有 V28.3 四大冠军池叠加「爆量 × 换手 × 主力流 × 开盘强弱」辅助过滤边际增量体检")
    rep.append("#" * 116)
    summ.append("\n【三、现有 V28.3 四大实盘池叠加辅助条件 · 数学裁决】")

    pool_meta = [
        ("S1A", "🏆 一、四核精锐池 (S1A · T+1防假摔+4日撑压)", 3, 1.0 / 3.0),
        ("S1B", "🥈 二、正交高频【启】池 (S1B · 挂-1.2%+4日撑压)", 3, 1.0 / 3.0),
        ("S3",  "🔥 三、超短圣杯池 (S3 · 80~83分+强留弱走骑龙)", 3, 1.0 / 3.0),
        ("S2",  "🔷 四、首板纯锁池 (S2 · 挂-2.5%+卖半骑龙·20%轻仓)", 2, 0.20),
    ]

    for pk, p_title, slots, sw in pool_meta:
        items = pools_data[pk]
        rep.append(f"\n{p_title} | 基准有效样本={len(items)} 笔")
        if not items:
            rep.append("  (无样本)")
            continue
        base_avg = sum(x["r"] for x in items) / len(items)
        base_sim = simulate_pool_subset(items, cal_dates, cal_pos, max_slots=slots, slot_weight=sw)
        f_evals = []
        p_vals_f = []
        for idx_f, (fk, f_desc) in enumerate(AUX_FILTERS):
            flags = [_eval_aux_filter(fk, x) for x in items]
            sub = [x for x, fl in zip(items, flags) if fl]
            acc_f = _new_acc()
            for x in sub:
                _acc_add(acc_f, x["r"], x["m1"], x["dd1"], x["d1"])
            mt = _acc_to_metrics(acc_f)
            sim_f = simulate_pool_subset(sub, cal_dates, cal_pos, max_slots=slots, slot_weight=sw)
            pv = 1.0 if fk in ("f00_baseline", "f14_dead_only") else filter_perm_p_vs_base(items, flags, n_perm=500, seed=300 + idx_f)
            p_vals_f.append(pv)
            f_evals.append((fk, f_desc, mt, sim_f, pv))

        q_vals_f = bh_fdr_adjust(p_vals_f)
        rep.append(
            f"  {'过滤条件':<19} | {'保留率':>12} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'Δ均盈':>6} | {'PF':>5} | "
            f"{'训均':>6} | {'盲均':>6} | {'6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'p_Perm':>6} | {'q_FDR':>6} | 裁决 · 说明"
        )
        rep.append("  " + "-" * 160)
        best_pos = []
        for (fk, f_desc, mt, sim_f, pv), qv in zip(f_evals, q_vals_f):
            keep_p = (mt["n"] / max(len(items), 1)) * 100.0
            d_avg = round(mt["avg"] - base_avg, 2) if mt["n"] > 0 else 0.0
            if fk == "f00_baseline":
                verdict = "[基准]"
            elif fk == "f14_dead_only":
                verdict = "[死水对照]"
            elif mt["n"] < 20:
                verdict = "⚪样本过少"
            elif d_avg >= 0.25 and mt["tr_avg"] > 0 and mt["oo_avg"] > 0 and sim_f["calmar"] >= base_sim["calmar"] * 0.95 and pv <= 0.15:
                verdict = "✅推荐集成"
                best_pos.append((sim_f["calmar"] - base_sim["calmar"], d_avg, fk, f_desc, mt, sim_f, pv, qv))
            elif d_avg > 0 and mt["oo_avg"] > 0:
                verdict = "🟡观察备选"
            else:
                verdict = "❌淘汰/误杀"
            rep.append(
                f"  {fk:<19} | {mt['n']:>4}({keep_p:>5.1f}%) | {mt['win']:>4.1f}% | {mt['w_lo']:>4.1f}% | {mt['avg']:>+5.2f}% | "
                f"{d_avg:>+5.2f}% | {mt['pf']:>5.2f} | {mt['tr_avg']:>+5.2f}% | {mt['oo_avg']:>+5.2f}% | "
                f"{sim_f['tot']:>+7.1f}% | {sim_f['dd']:>+5.1f}% | {sim_f['calmar']:>5.2f} | {pv:>6.4f} | {qv:>6.4f} | {verdict} {f_desc}"
            )
        best_pos.sort(key=lambda z: (z[0], z[1]), reverse=True)
        if best_pos:
            top_f = best_pos[0]
            summ.append(
                f"  · {pk} 基准(6年{base_sim['tot']:+.1f}%/卡玛{base_sim['calmar']:.2f}) -> 最强增量 [{top_f[2]}]: "
                f"Δ均{top_f[1]:+.2f}% / 6年{top_f[5]['tot']:+.1f}% / 回撤{top_f[5]['dd']:+.1f}% / 卡玛{top_f[5]['calmar']:.2f} (p={top_f[6]:.4f})"
            )
        else:
            summ.append(f"  · {pk} 基准(6年{base_sim['tot']:+.1f}%/卡玛{base_sim['calmar']:.2f}) -> 暂无显著超越基准的硬过滤(维持现行最稳)")

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V28.4 宽网全因子大样本实验室报告已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


# ==============================================================================
# 第四部分：全历史160档因果筹码 + 3段满血6年抓取 + 超短卖法模拟引擎
# ==============================================================================

def _make_full6y_qq_fetcher(v98):
    import numpy as np
    import pandas as pd

    def _fetch_one_seg(symbol, s_date, e_date, limit, fq):
        urls = [
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{s_date},{e_date},{limit},{fq}",
            f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{s_date},{e_date},{limit},{fq}",
        ]
        sess = v98.get_session()
        for url in urls:
            try:
                r = sess.get(url, timeout=8).json()
                node = (r.get("data") or {}).get(symbol) or {}
                rows = node.get("qfqday") or node.get("day") or []
                if rows:
                    out = []
                    for row in rows:
                        if len(row) < 6:
                            continue
                        o, c, h, l, v = map(v98.to_float, row[1:6])
                        if c <= 0:
                            continue
                        est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                        out.append((str(row[0])[:10], o, h, l, c, v, est_amt, np.nan))
                    return out
            except Exception:
                continue
        return []

    def _fetch_qq_kline_full6y(symbol, days=280, qfq=True):
        fq = "qfq" if qfq else ""
        if days <= 600:
            rows = _fetch_one_seg(symbol, "", "", days, fq)
            if not rows:
                return pd.DataFrame()
            return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

        merged = {}
        for s_d, e_d in QQ_SEGMENTS:
            seg_rows = _fetch_one_seg(symbol, s_d, e_d, 640, fq)
            for row in seg_rows:
                merged[row[0]] = row
        if not merged:
            return pd.DataFrame()
        ordered = [merged[d] for d in sorted(merged.keys())]
        if len(ordered) > days:
            ordered = ordered[-days:]
        return pd.DataFrame(ordered, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

    return _fetch_qq_kline_full6y


def _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=None, bins=160):
    import numpy as np
    n = len(C)
    lo = float(np.min(L)) - 0.01
    hi = float(np.max(H)) + 0.01
    if hi <= lo + 1e-6:
        z50 = np.full(n, 50.0, dtype=float)
        z15 = np.full(n, 15.0, dtype=float)
        return z50, np.full(n, 25.0), np.full(n, np.nan), z50, z15, z15, z15, z50, C.copy()

    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=np.float64)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 25.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    bot_sup = np.full(n, 30.0, dtype=np.float64)
    ov05 = np.full(n, 10.0, dtype=np.float64)
    ov512 = np.full(n, 12.0, dtype=np.float64)
    ov212 = np.full(n, 15.0, dtype=np.float64)
    sup010 = np.full(n, 35.0, dtype=np.float64)
    main_pk = C.copy()

    fallback_t = V / max(float(cap), 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)
    step = (hi - lo) / (bins - 1)
    inv_step = 1.0 / max(step, 1e-9)

    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        li, hii, ci, oi = float(L[i]), float(H[i]), float(C[i]), float(O[i])
        if hii <= li + 1e-6:
            idx = int(min(max(round((ci - lo) * inv_step), 0), bins - 1))
            chips[idx] += t
        else:
            mid = (oi + hii + li + ci) * 0.25
            b0 = int(min(max(math.floor((li - lo) * inv_step), 0), bins - 1))
            b1 = int(min(max(math.ceil((hii - lo) * inv_step), 0), bins - 1))
            if b1 <= b0:
                chips[b0] += t
            else:
                g = grid[b0:b1 + 1]
                w = np.where(
                    g <= mid,
                    (g - li) / max(mid - li, 1e-6),
                    (hii - g) / max(hii - mid, 1e-6),
                )
                w = np.maximum(w, 0.1)
                chips[b0:b1 + 1] += t * (w / float(np.sum(w)))

        if i < 55:
            continue
        tot = float(np.sum(chips))
        if tot <= 0:
            continue
        inv_tot = 100.0 / tot

        i_c = int(min(max(math.floor((ci - lo) * inv_step), 0), bins - 1))
        i_005 = int(min(max(math.ceil((ci * 1.005 - lo) * inv_step), 0), bins))
        i_015 = int(min(max(math.ceil((ci * 1.015 - lo) * inv_step), 0), bins))
        i_02 = int(min(max(math.ceil((ci * 1.02 - lo) * inv_step), 0), bins))
        i_05 = int(min(max(math.floor((ci * 1.05 - lo) * inv_step), -1), bins - 1))
        i_12 = int(min(max(math.floor((ci * 1.12 - lo) * inv_step), -1), bins - 1))
        i_85 = int(min(max(math.ceil((ci * 0.85 - lo) * inv_step), 0), bins))
        i_90 = int(min(max(math.ceil((ci * 0.90 - lo) * inv_step), 0), bins))
        i_101 = int(min(max(math.floor((ci * 1.01 - lo) * inv_step), -1), bins - 1))
        i_1015 = int(min(max(math.floor((ci * 1.015 - lo) * inv_step), -1), bins - 1))

        winners[i] = float(np.sum(chips[:i_c + 1])) * inv_tot
        ov05[i] = float(np.sum(chips[i_005:i_05 + 1])) * inv_tot if i_05 >= i_005 else 0.0
        ov512[i] = float(np.sum(chips[max(i_05 + 1, 0):i_12 + 1])) * inv_tot if i_12 > i_05 else 0.0
        ov212[i] = float(np.sum(chips[i_02:i_12 + 1])) * inv_tot if i_12 >= i_02 else 0.0
        sup010[i] = float(np.sum(chips[i_90:i_101 + 1])) * inv_tot if i_101 >= i_90 else 0.0
        bot_sup[i] = float(np.sum(chips[i_85:i_1015 + 1])) * inv_tot if i_1015 >= i_85 else 0.0

        cdf = np.cumsum(chips) / tot
        c15 = float(grid[int(min(np.searchsorted(cdf, 0.15), bins - 1))])
        c85 = float(grid[int(min(np.searchsorted(cdf, 0.85), bins - 1))])
        scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
        main_pk[i] = float(grid[int(np.argmax(chips))])
        if i_015 < bins and float(np.sum(chips[i_015:])) / tot >= 0.10:
            peak_up[i] = float(grid[i_015 + int(np.argmax(chips[i_015:]))])

    return winners, scr, peak_up, bot_sup, ov05, ov512, ov212, sup010, main_pk


def _calc_first_res_px(i, ci, H, ma60_v, up_pk_v):
    cands = []
    if not math.isnan(up_pk_v) and up_pk_v > ci * 1.015:
        cands.append(up_pk_v)
    if ma60_v > ci * 1.015:
        cands.append(ma60_v)
    if i >= 21:
        h20 = float(H[i - 20:i].max())
        if h20 > ci * 1.02:
            cands.append(h20)
    if i >= 61:
        h60 = float(H[i - 60:i].max())
        if h60 > ci * 1.025:
            cands.append(h60)
    return min(cands) if cands else ci * 1.12


def _is_zt_day(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _sim_ovn(O, H, L, C, buy_idx, buy_px, stop_pct=-3.5):
    """隔夜落袋：T+1 盘中硬损 -3.5%，涨停延持最多3天，其余收盘落袋"""
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * (1.0 + stop_pct / 100.0)
    last_j = min(buy_idx + 4, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        if oj <= s_px:
            return _net_pct(oj, buy_px), j - buy_idx
        if lj <= s_px:
            return _net_pct(s_px, buy_px), j - buy_idx
        if _is_zt_day(cj, hj, float(C[j - 1])) and j < last_j:
            continue
        return _net_pct(cj, buy_px), j - buy_idx
    return _net_pct(float(C[last_j]), buy_px), last_j - buy_idx


def _sim_supres_4d(O, H, L, C, bbi_a, buy_idx, buy_px, res_px, stop_pct=-3.0, t1_buf=False):
    """4日撑压闭环（可选 S1A 首日防假摔缓冲：T+1守-5%核线 & 14:55收破-3.5%且破BBI清）"""
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    base_stop = buy_px * (1.0 + stop_pct / 100.0)
    nuke_stop = buy_px * 0.950
    t1_c_stop = buy_px * 0.965
    be_arm = buy_px * 1.030
    be_px = buy_px * 1.003
    tp_px = min(res_px * 0.995, buy_px * 1.060) if (res_px > buy_px * 1.030) else (buy_px * 1.060)
    armed_be = False
    last_j = min(buy_idx + 4, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_stop = be_px if armed_be else (nuke_stop if (t1_buf and hd == 1) else base_stop)
        if oj <= cur_stop:
            return _net_pct(oj, buy_px), hd
        if lj <= cur_stop:
            return _net_pct(cur_stop, buy_px), hd
        if hj >= tp_px:
            return _net_pct(max(oj, tp_px), buy_px), hd
        if hj >= be_arm:
            armed_be = True
        if t1_buf and hd == 1 and (not armed_be):
            bbi_j = float(bbi_a[j]) if not math.isnan(bbi_a[j]) else buy_px
            if cj <= t1_c_stop and cj < bbi_j:
                return _net_pct(cj, buy_px), hd
        if j == last_j:
            if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n:
                last_j = min(last_j + 1, n - 1)
                continue
            return _net_pct(cj, buy_px), hd
    return _net_pct(float(C[last_j]), buy_px), last_j - buy_idx


def _sim_quick8_2d(O, H, L, C, buy_idx, buy_px):
    """超短吃肉即跑（专为<=10%止盈目标设计）：-3.5%硬损 / 冲+5%卖半保本 / 冲+8%全卖 / 满2日收盘平"""
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * 0.965
    p5 = buy_px * 1.050
    p8 = buy_px * 1.080
    be_px = buy_px * 1.003
    half_ret = None
    last_j = min(buy_idx + 2, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = be_px if half_ret is not None else s_px
        if oj <= cur_s:
            r2 = _net_pct(oj, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if lj <= cur_s:
            r2 = _net_pct(cur_s, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if half_ret is None and hj >= p5:
            half_ret = _net_pct(max(oj, p5), buy_px)
        if hj >= p8:
            r2 = _net_pct(max(oj, p8), buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if j == last_j:
            if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n and hd < 4:
                last_j = min(last_j + 1, n - 1)
                continue
            r2 = _net_pct(cj, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
    r2 = _net_pct(float(C[last_j]), buy_px)
    return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), last_j - buy_idx


def _sim_s3_dragon(O, H, L, C, ma5_a, buy_idx, buy_px):
    """圣杯 V28.3 强留弱走骑龙：-3.5%硬损 / T+1涨停或大阳>=+4%站5日线激活骑龙(高点回撤-3.5%) / 其余隔夜"""
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * 0.965
    riding = False
    peak_px = buy_px
    last_j = min(buy_idx + 8, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = max(s_px, peak_px * 0.965) if riding else s_px
        if oj <= cur_s:
            return _net_pct(oj, buy_px), hd
        if lj <= cur_s:
            return _net_pct(cur_s, buy_px), hd
        if hj > peak_px:
            peak_px = hj
        if hd == 1:
            m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else buy_px
            is_zt1 = _is_zt_day(cj, hj, float(C[j - 1]))
            if is_zt1 or ((cj / buy_px - 1.0) * 100.0 >= 4.0 and cj >= m5j):
                riding = True
                continue
            return _net_pct(cj, buy_px), hd
        else:
            m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else 0.0
            if (m5j > 0 and cj < m5j) or j == last_j:
                return _net_pct(cj, buy_px), hd
    return _net_pct(float(C[last_j]), buy_px), last_j - buy_idx


def _sim_s2_half5_ma5(O, H, L, C, ma5_a, buy_idx, buy_px):
    """首板 V28.3 卖半骑龙：-3.5%硬损 / +5%卖半余半保本顺5日线(最长8日)"""
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * 0.965
    p5 = buy_px * 1.050
    be_px = buy_px * 1.003
    half_ret = None
    last_j = min(buy_idx + 8, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = be_px if half_ret is not None else s_px
        if oj <= cur_s:
            r2 = _net_pct(oj, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if lj <= cur_s:
            r2 = _net_pct(cur_s, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if half_ret is None and hj >= p5:
            half_ret = _net_pct(max(oj, p5), buy_px)
        m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else 0.0
        if (half_ret is not None and m5j > 0 and cj < m5j) or (half_ret is None and hd >= 4) or j == last_j:
            if _is_zt_day(cj, hj, float(C[j - 1])) and j < last_j:
                continue
            r2 = _net_pct(cj, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
    r2 = _net_pct(float(C[last_j]), buy_px)
    return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), last_j - buy_idx


def _build_idx_open_and_ma_map(sym, days=KLINE_DAYS):
    import numpy as np
    import core_v98 as v98
    df, _, _ = v98.fetch_daily_kline(sym, days=days, qfq=False)
    if df.empty:
        return {}, {}
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(C, 20)
    ma60 = v98.ma(C, 60)
    info, cmap = {}, {}
    for i, d in enumerate(dates):
        ci = float(C[i])
        cmap[d] = ci
        pc = float(C[i - 1]) if i >= 1 and C[i - 1] > 0 else ci
        op = ((float(O[i]) / pc - 1.0) * 100.0) if pc > 0 else 0.0
        dpct = ((ci / pc - 1.0) * 100.0) if pc > 0 else 0.0
        r20 = ((ci / float(C[i - 20]) - 1.0) * 100.0) if i >= 20 and C[i - 20] > 0 else 0.0
        r60 = ((ci / float(C[i - 60]) - 1.0) * 100.0) if i >= 60 and C[i - 60] > 0 else 0.0
        info[d] = {
            "open_pct": round(op, 2),
            "pct": round(dpct, 2),
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
            "above60": bool(not np.isnan(ma60[i]) and ci >= float(ma60[i])),
            "ret20": round(r20, 2),
            "ret60": round(r60, 2),
        }
    return info, cmap


# ==============================================================================
# 第五部分：20 路分片并发扫描主核（run_shard）
# ==============================================================================

def _keep_top3_by_day(day_dict, d_key, item_tuple):
    arr = day_dict[d_key]
    arr.append(item_tuple)
    if len(arr) > 3:
        arr.sort(key=lambda x: x[0], reverse=True)
        del arr[3:]


def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()

    def _patched_calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
        w, sc, pu, bs, _, _, _, _, _ = _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=turn_hist, bins=bins)
        return w, sc, pu, bs

    v98.calc_chip_metrics = _patched_calc_chip_metrics
    qq_full6y = _make_full6y_qq_fetcher(v98)
    v98.fetch_qq_kline = qq_full6y
    _orig_fetch_daily = v98.fetch_daily_kline

    def _patched_fetch_daily_kline(symbol, days=280, qfq=True):
        df, src, has_amt = _orig_fetch_daily(symbol, days=days, qfq=qfq)
        if days > 600 and (df.empty or (len(df) < 950 and str(df["date"].iloc[0]) > "2021-01-15")):
            df2 = qq_full6y(symbol, days=days, qfq=qfq)
            if not df2.empty and len(df2) > len(df) + 40:
                return df2, "腾讯3段满血6年", False
        return df, src, has_amt

    v98.fetch_daily_kline = _patched_fetch_daily_kline
    v98.probe_em_once()

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    sh_info, _ = _build_idx_open_and_ma_map("sh000001", days=KLINE_DAYS)
    z1k_info, _ = _build_idx_open_and_ma_map("sh000852", days=KLINE_DAYS)
    v98.preload_peer_benchmarks(days=KLINE_DAYS)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_qs = []
    for sym in sorted(quotes.keys()):
        q = quotes[sym]
        nm = str(q.get("name") or "").upper()
        c = str(q.get("code") or "").strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not s2_core.is_mainboard_code(c):
            continue
        if q.get("close", 0) <= 0:
            continue
        valid_qs.append(q)

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]
    print(f"🚀 V28.4 宽网爆量×换手实验室 分片 {shard_idx}/{shard_total} 启动：待测主板股 {len(shard_qs)} 只", flush=True)

    pick_kw_flags = (True, True, False, False)

    def _eval_one_stock(q):
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))

        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return None

        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=cap, is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
        )
        n = s["n"]
        O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
        dates = s["dates"]
        yrs_present = {d[:4] for d in dates}
        turn_hist = df["turn_hist"].to_numpy(dtype=float)

        win_a, scr_a, upk_a, _, ov05_a, ov512_a, ov212_a, _, mpk_a = _calc_full_causal_chips_fast(
            O, H, L, C, V, cap, turn_hist=turn_hist, bins=160
        )

        udv10_a = s["udv10_fast"]
        amt20_w = np.zeros(n, dtype=float)
        cs_a = np.concatenate([[0.0], np.cumsum(A)])
        for k in range(20, n):
            amt20_w[k] = (cs_a[k + 1] - cs_a[k - 19]) / 200000.0

        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pos250_a, gain60_a, vr5_a, vr20_a, turn_a = s["pos_250"], s["gain60"], s["vr5"], s["vr20"], s["turn"]
        lights_a, zt_a, pct_a = s["lights"], s["zt"], s["pct"]
        nf_a, vwh_a, ush_a, aid_a, vcr_a, bamp_a = s["net_flow"], s["vwap_hold"], s["upper_shd"], s["alpha_id"], s["vcr"], s["box_amp20"]
        v5_a = v98.ma(V, 5)
        v20_a = v98.ma(V, 20)

        local_mkt = {}
        l_wf = {m: {g: {b: _new_acc() for b in bins} for g, _, bins in FACTOR_GROUPS} for m, _ in WIDE_MODES}
        l_hm = {hk: {m: defaultdict(_new_acc) for m in ("T0_OVN", "T1_DIP_4D")} for hk, _, _, _ in HEATMAP_SPECS}
        l_racc = {rid: {ek: _new_acc() for ek in ("E_OVN", "E_TP6", "E_Q8")} for rid, _, _ in RECIPE_SPECS}
        l_rtop = {rid: defaultdict(list) for rid, _, _ in RECIPE_SPECS}
        s1a_tr, s1b_tr, s3_tr, s2_tr = [], [], [], []

        mv_bin = "市值15~40亿" if mv < 40 else ("市值40~80亿" if mv < 80 else ("市值80~150亿" if mv < 150 else "市值150~500亿"))
        fin_bin = "财报亏损" if is_loss else "财报盈利"

        def _rec_recipe(rid, dt_buy, sc_val, buy_idx, bp, res_px):
            r_o = _sim_ovn(O, H, L, C, buy_idx, bp, stop_pct=-3.5)
            r_4 = _sim_supres_4d(O, H, L, C, bbi_a, buy_idx, bp, res_px, stop_pct=-3.0, t1_buf=False)
            r_8 = _sim_quick8_2d(O, H, L, C, buy_idx, bp)
            if not (r_o and r_4 and r_8):
                return
            m1_v = round((float(H[buy_idx + 1]) / bp - 1.0) * 100.0, 2)
            dd1_v = round((float(L[buy_idx + 1]) / bp - 1.0) * 100.0, 2)
            _acc_add(l_racc[rid]["E_OVN"], r_o[0], m1_v, dd1_v, dt_buy)
            _acc_add(l_racc[rid]["E_TP6"], r_4[0], m1_v, dd1_v, dt_buy)
            _acc_add(l_racc[rid]["E_Q8"],  r_8[0], m1_v, dd1_v, dt_buy)
            _keep_top3_by_day(l_rtop[rid], dt_buy, (round(float(sc_val), 2), r_o[0], r_4[0], r_4[1], r_8[0], r_8[1]))

        for i in range(130, n - 3):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            ci = float(C[i])
            if ci < 2.2:
                continue
            pct_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
            mk = local_mkt.get(d0)
            if mk is None:
                mk = [0, 0, 0]
                local_mkt[d0] = mk
            mk[0] += 1
            if pct_i > 0.0:
                mk[1] += 1
            if pct_i <= -9.5:
                mk[2] += 1

            if amt20_w[i] < 3000.0 or mv < 15.0 or mv > 500.0:
                continue

            d1 = dates[i + 1]
            sh0, z0 = sh_info.get(d0), z1k_info.get(d0)
            if not sh0 or not z0:
                continue
            dual_ma20 = bool(sh0["above20"] and z0["above20"])
            sh1 = sh_info.get(d1) or {}
            sh_op = float(sh1.get("open_pct") or 0.0)
            env_bin = ("双MA20上·暖盘" if float(sh0.get("pct") or 0.0) >= 0.0 else "双MA20上·分化") if dual_ma20 else "破20日线·弱市"

            oi1, hi1, li1, ci1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1]), float(C[i + 1])
            if oi1 <= 0 or li1 <= 0:
                continue
            op_pct = (oi1 / ci - 1.0) * 100.0
            rel_sh = op_pct - sh_op
            is_zt_i = bool(zt_a[i])
            is_flat_i = abs(float(H[i]) - float(L[i])) <= max(0.01, ci * 0.001)
            is_flat_zt1 = _is_zt_day(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001)

            vr5_i = float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0
            vr20_i = float(vr20_a[i]) if not math.isnan(vr20_a[i]) else 1.0
            tn_i = float(turn_a[i]) if not math.isnan(turn_a[i]) else 3.0
            nf_i = float(nf_a[i]) if not math.isnan(nf_a[i]) else 0.0
            udv_i = float(udv10_a[i]) if not math.isnan(udv10_a[i]) else 1.0
            vh_i = bool(vwh_a[i])
            ush_i = float(ush_a[i]) if not math.isnan(ush_a[i]) else 0.3
            aid_i = float(aid_a[i]) if not math.isnan(aid_a[i]) else 0.0
            vcr_i = float(vcr_a[i]) if not math.isnan(vcr_a[i]) else 1.0
            bamp_i = float(bamp_a[i]) if not math.isnan(bamp_a[i]) else 25.0
            p250_i = float(pos250_a[i])
            o5_i = float(ov05_a[i])
            win_i = float(win_a[i])
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))
            vwap_bin = "均价上+短上影" if (vh_i and ush_i < 0.25) else "破均价或长上影"

            # ---------------- 模块一 & 模块二：全主板百万级宽网单因子 & 热力图 ----------------
            # 宽网入口：非一字板、T日涨幅在 -2% ~ +10.2%
            if (not is_flat_i) and (-2.0 <= pct_i <= 10.2):
                b_vr5 = _bin_vr5(vr5_i)
                b_vr20 = _bin_vr20(vr20_i)
                b_tn = _bin_turn(tn_i)
                b_nf = _bin_flow(nf_i)
                b_udv = _bin_udv(udv_i)
                b_pct0 = _bin_pct0(pct_i)
                b_op1 = _bin_op1(op_pct)
                b_rsh = _bin_rel_sh(rel_sh)
                b_p250 = _bin_pos250(p250_i)
                b_o5 = _bin_ov05(o5_i)
                b_win = _bin_win(win_i)

                b_vr5_h = _bin_vr5_hm(vr5_i)
                b_tn_h6 = _bin_turn_hm6(tn_i)
                b_tn_h5 = _bin_turn_hm5(tn_i)
                b_nf_h = _bin_flow_hm(nf_i)
                b_p_h = _bin_pos_hm(p250_i)
                b_op1_h = _bin_op1_hm(op_pct)

                def _push_wide(m_key, ret_v, m1_v, dd1_v, dt_s):
                    wf_m = l_wf[m_key]
                    _acc_add(wf_m["vr5"][b_vr5], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["vr20"][b_vr20], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["turn"][b_tn], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["net_flow"][b_nf], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["udv10"][b_udv], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["pct0"][b_pct0], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["op1"][b_op1], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["rel_sh"][b_rsh], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["pos250"][b_p250], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["ov05"][b_o5], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["win"][b_win], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["mv_env"][mv_bin], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["mv_env"][vwap_bin], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["mv_env"][env_bin], ret_v, m1_v, dd1_v, dt_s)
                    _acc_add(wf_m["mv_env"][fin_bin], ret_v, m1_v, dd1_v, dt_s)
                    if m_key in ("T0_OVN", "T1_DIP_4D") and (not is_loss) and dual_ma20:
                        _acc_add(l_hm["hm_vr5_turn"][m_key][f"{b_vr5_h}|{b_tn_h6}"], ret_v, m1_v, dd1_v, dt_s)
                        _acc_add(l_hm["hm_flow_turn"][m_key][f"{b_nf_h}|{b_tn_h5}"], ret_v, m1_v, dd1_v, dt_s)
                        _acc_add(l_hm["hm_pos_vr5"][m_key][f"{b_p_h}|{b_vr5_h}"], ret_v, m1_v, dd1_v, dt_s)
                        _acc_add(l_hm["hm_ov05_turn"][m_key][f"{b_o5}|{b_tn_h5}"], ret_v, m1_v, dd1_v, dt_s)
                        _acc_add(l_hm["hm_op1_turn"][m_key][f"{b_op1_h}|{b_tn_h5}"], ret_v, m1_v, dd1_v, dt_s)

                # 买法1: T0 尾盘买（未涨停）
                if not is_zt_i:
                    r_t0 = _sim_ovn(O, H, L, C, i, ci, stop_pct=-3.5)
                    if r_t0:
                        m1_0 = (hi1 / ci - 1.0) * 100.0
                        dd1_0 = (li1 / ci - 1.0) * 100.0
                        _push_wide("T0_OVN", r_t0[0], m1_0, dd1_0, d0)

                # 买法2: T+1 开盘买（未一字涨停且非跌停）
                if (not is_flat_zt1) and op_pct > -9.2:
                    r_op = _sim_supres_4d(O, H, L, C, bbi_a, i + 1, oi1, res_px, stop_pct=-3.0, t1_buf=False)
                    if r_op and i + 2 < n:
                        m1_1 = (float(H[i + 2]) / oi1 - 1.0) * 100.0
                        dd1_1 = (float(L[i + 2]) / oi1 - 1.0) * 100.0
                        _push_wide("T1_OP_4D", r_op[0], m1_1, dd1_1, d1)

                # 买法3: T+1 挂 -1.2% 低吸买（开盘不超+1.5%且不破-3.5%）
                lim12 = round(ci * 0.988, 2)
                if (-3.5 <= op_pct <= 1.5) and li1 <= lim12 and (not is_flat_zt1):
                    bp_dip = min(oi1, lim12)
                    r_dp = _sim_supres_4d(O, H, L, C, bbi_a, i + 1, bp_dip, res_px, stop_pct=-3.0, t1_buf=False)
                    if r_dp and i + 2 < n:
                        m1_d = (float(H[i + 2]) / bp_dip - 1.0) * 100.0
                        dd1_d = (float(L[i + 2]) / bp_dip - 1.0) * 100.0
                        _push_wide("T1_DIP_4D", r_dp[0], m1_d, dd1_d, d1)

            # ---------------- 模块三：28 套独立宽网新策略配方（双MA20上 + 盈利股） ----------------
            if dual_ma20 and (not is_loss) and (not is_zt_i) and (not is_flat_i):
                # 综合排序分（纯事前因果：低位+轻压+主动流+温和放量）
                sc_gen = (100.0 - p250_i) * 0.3 + max(0.0, 20.0 - o5_i) * 1.5 + nf_i * 20.0 + min(vr5_i, 4.0) * 5.0
                # A组
                if (0.5 <= pct_i <= 7.0) and (1.0 <= tn_i <= 15.0):
                    _rec_recipe("R01_wide_base", d0, sc_gen, i, ci, res_px)
                if (1.5 <= vr5_i <= 2.5) and (3.0 <= tn_i <= 10.0) and (1.0 <= pct_i <= 6.0):
                    _rec_recipe("R02_vr15_t3_10", d0, sc_gen, i, ci, res_px)
                if (vr5_i >= 2.5) and (5.0 <= tn_i <= 15.0) and (2.0 <= pct_i <= 8.0):
                    _rec_recipe("R03_vr25_t5_15", d0, sc_gen, i, ci, res_px)
                if (1.2 <= vr5_i < 2.0) and (3.0 <= tn_i <= 8.0) and (1.0 <= pct_i <= 5.5):
                    _rec_recipe("R04_vr12_20_t3_8", d0, sc_gen, i, ci, res_px)
                if (vr5_i > 3.2) and (5.0 <= tn_i <= 18.0) and (2.0 <= pct_i <= 9.0):
                    _rec_recipe("R05_vr32_super", d0, sc_gen, i, ci, res_px)
                if (vr5_i < 1.0) and (tn_i < 2.0) and (0.5 <= pct_i <= 4.0):
                    _rec_recipe("R06_dead_low_ctrl", d0, sc_gen, i, ci, res_px)
                # B组
                if (nf_i >= 0.45) and (3.0 <= tn_i <= 10.0) and vh_i and (pct_i >= 1.0):
                    _rec_recipe("R07_flow45_t3_10", d0, sc_gen, i, ci, res_px)
                if (vr5_i >= 1.5) and (nf_i >= 0.45) and (ush_i < 0.25) and (3.0 <= tn_i <= 10.0) and vh_i:
                    _rec_recipe("R08_flow_burst_cln", d0, sc_gen, i, ci, res_px)
                if (udv_i >= 1.25) and (vr5_i >= 1.3) and (3.0 <= tn_i <= 10.0) and (pct_i >= 1.0):
                    _rec_recipe("R09_udv125_t3_10", d0, sc_gen, i, ci, res_px)
                if (nf_i >= 0.50) and (5.0 <= tn_i <= 12.0) and (2.0 <= pct_i <= 6.0) and vh_i:
                    _rec_recipe("R10_flow50_t5_12", d0, sc_gen, i, ci, res_px)
                if (vr5_i >= 2.0) and ((not vh_i) or ush_i >= 0.40) and (pct_i >= 0.5):
                    _rec_recipe("R11_trap_upper_ctrl", d0, sc_gen, i, ci, res_px)
                if (vr5_i >= 1.5) and (aid_i >= 2.0) and (3.0 <= tn_i <= 10.0) and vh_i:
                    _rec_recipe("R12_alpha2_burst", d0, sc_gen, i, ci, res_px)
                # C组
                if (p250_i <= 50.0) and (o5_i <= 10.0) and (vr5_i >= 1.3) and (3.0 <= tn_i <= 10.0) and (pct_i >= 1.0):
                    _rec_recipe("R13_low_ov10_t3_10", d0, sc_gen, i, ci, res_px)
                if (p250_i <= 50.0) and (o5_i <= 10.0) and (1.2 <= vr5_i < 2.0) and (3.0 <= tn_i <= 8.0) and vh_i and (pct_i >= 1.0):
                    _rec_recipe("R14_low_ov_vr12_20", d0, sc_gen, i, ci, res_px)
                if (p250_i <= 55.0) and (o5_i <= 10.0) and (vr5_i > 3.2) and (4.0 <= tn_i <= 15.0) and (pct_i >= 1.5):
                    _rec_recipe("R15_low_ov_vr32", d0, sc_gen, i, ci, res_px)
                if (p250_i <= 55.0) and (o5_i <= 12.0) and (nf_i >= 0.45) and (udv_i >= 1.2) and (3.0 <= tn_i <= 10.0) and vh_i:
                    _rec_recipe("R16_low_flow_udv", d0, sc_gen, i, ci, res_px)
                if (20.0 <= mv <= 120.0) and (p250_i <= 55.0) and (o5_i <= 10.0) and (vr5_i >= 1.5) and (3.0 <= tn_i <= 10.0) and (pct_i >= 1.0):
                    _rec_recipe("R17_small_cap_burst", d0, sc_gen, i, ci, res_px)
                if (p250_i > 70.0) and (vr5_i >= 2.0) and (tn_i >= 8.0) and (pct_i >= 1.0):
                    _rec_recipe("R18_high_pos_ctrl", d0, sc_gen, i, ci, res_px)
                if ((vcr_i <= 0.85) or (bamp_i <= 22.0)) and (vr5_i >= 1.5) and (3.0 <= tn_i <= 10.0) and vh_i and (pct_i >= 1.5):
                    _rec_recipe("R19_vcp_coil_burst", d0, sc_gen, i, ci, res_px)
                bbi_i = float(bbi_a[i]) if not math.isnan(bbi_a[i]) else 0.0
                bbi_p = float(bbi_a[i - 1]) if not math.isnan(bbi_a[i - 1]) else 0.0
                if bbi_i > 0 and bbi_p > 0 and ci > bbi_i and float(C[i - 1]) <= bbi_p * 1.02 and vr5_i >= 1.3 and nf_i >= 0.35 and (3.0 <= tn_i <= 10.0):
                    _rec_recipe("R20_bbi_cross_burst", d0, sc_gen, i, ci, res_px)

                # D组（T+1 09:25 竞价定型后买进）
                t0_core_low = (p250_i <= 55.0) and (o5_i <= 10.0) and (vr5_i >= 1.3) and (3.0 <= tn_i <= 10.0) and (1.0 <= pct_i <= 7.0) and vh_i
                if (not is_flat_zt1) and i + 2 < n:
                    if t0_core_low and (-1.5 <= op_pct <= 1.5):
                        _rec_recipe("R21_t1_flat_burst", d1, sc_gen, i + 1, oi1, res_px)
                    if t0_core_low and (-3.5 <= op_pct <= -0.5):
                        _rec_recipe("R22_t1_dip_op", d1, sc_gen, i + 1, oi1, res_px)
                    if (vr5_i >= 1.5) and (3.0 <= tn_i <= 10.0) and (nf_i >= 0.45) and vh_i and (1.0 <= op_pct <= 3.5):
                        _rec_recipe("R23_t1_high_op", d1, sc_gen, i + 1, oi1, res_px)
                    if t0_core_low and (rel_sh >= 0.5) and (-2.0 <= op_pct <= 2.0):
                        _rec_recipe("R24_t1_rel_sh_anti", d1, sc_gen, i + 1, oi1, res_px)
                    if t0_core_low and (-3.5 <= op_pct <= 1.5) and li1 <= round(ci * 0.988, 2):
                        _rec_recipe("R25_t1_dip12_limit", d1, sc_gen, i + 1, min(oi1, round(ci * 0.988, 2)), res_px)
                    if (p250_i <= 55.0) and (o5_i <= 12.0) and (nf_i >= 0.45) and (udv_i >= 1.2) and (-3.5 <= op_pct <= 1.0) and li1 <= round(ci * 0.985, 2):
                        _rec_recipe("R26_t1_dip15_flow", d1, sc_gen, i + 1, min(oi1, round(ci * 0.985, 2)), res_px)
                    if t0_core_low and (sh_op <= 0.4) and (-3.0 <= op_pct <= 0.0):
                        _rec_recipe("R27_t1_calm_mkt", d1, sc_gen, i + 1, oi1, res_px)
                    if (vr5_i < 1.0) and (tn_i < 2.0) and (0.5 <= pct_i <= 4.0) and (-1.5 <= op_pct <= 1.5):
                        _rec_recipe("R28_t1_dead_ctrl", d1, sc_gen, i + 1, oi1, res_px)

            # ---------------- 模块四：现有 V28.3 四大实盘冠军池收集（带完整盘口辅助特征） ----------------
            if not dual_ma20 or is_flat_zt1 or i + 2 >= n:
                continue
            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            def _make_pool_rec(sc_v, bp, sim_res):
                if not sim_res:
                    return None
                return {
                    "d1": d1, "sc": round(float(sc_v), 1),
                    "r": sim_res[0], "hd": sim_res[1],
                    "m1": round((float(H[i + 2]) / bp - 1.0) * 100.0, 2),
                    "dd1": round((float(L[i + 2]) / bp - 1.0) * 100.0, 2),
                    "tn": round(tn_i, 2), "vr5": round(vr5_i, 2), "nf": round(nf_i, 2),
                    "udv": round(udv_i, 2), "vh": 1 if vh_i else 0, "ush": round(ush_i, 2),
                    "rsh": round(rel_sh, 2), "o5": round(o5_i, 1),
                }

            # 1) S1A & S1B
            if (not is_loss) and (not is_zt_i) and wd1 != 4 and win_i <= 78.0:
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=is_low_val, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                    if rk["pool"] != "ORTHO_QI":
                        bp1 = oi1 if (-3.5 <= op_pct <= 1.0) else (min(oi1, round(ci * 0.988, 2)) if (1.0 < op_pct <= 1.5 and li1 <= round(ci * 0.988, 2)) else 0.0)
                        if bp1 > 0:
                            rec = _make_pool_rec(rk.get("v156_score") or rk["score"], bp1, _sim_supres_4d(O, H, L, C, bbi_a, i + 1, bp1, res_px, stop_pct=-3.0, t1_buf=True))
                            if rec:
                                s1a_tr.append(rec)
                    else:
                        if (-3.5 <= op_pct <= 1.5) and (rel_sh >= -2.0):
                            bp1b = oi1 if op_pct <= -0.8 else (min(oi1, round(ci * 0.988, 2)) if li1 <= round(ci * 0.988, 2) else 0.0)
                            if bp1b > 0:
                                rec = _make_pool_rec(rk.get("v156_score") or rk["score"], bp1b, _sim_supres_4d(O, H, L, C, bbi_a, i + 1, bp1b, res_px, stop_pct=-3.0, t1_buf=False))
                                if rec:
                                    s1b_tr.append(rec)

            # 2) S3 超短圣杯
            if (not is_loss) and (not is_zt_i) and (20.0 <= mv <= 500.0) and p250_i <= 55.0 and float(gain60_a[i]) <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                g60 = float(gain60_a[i])
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                ov_i = float(ov212_a[i])
                rr_i = ((res_px / ci - 1.0) * 100.0) / 4.5
                scr_i = float(scr_a[i])
                lcnt_i = int(lights_a[i])
                ret5_i = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                ret60_c = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else 0.0
                g60_eff = min(g60, ret60_c)
                up_shd_p = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
                vr520 = (float(v5_a[i]) / float(v20_a[i])) if (not math.isnan(v5_a[i]) and not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                vt20 = (float(V[i]) / float(v20_a[i])) if (not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                stall = bool(ret5_i >= 0.0 and max(vr520, vt20) >= 2.0 and up_shd_p > 3.0)
                ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
                rs_ex = 0.65 * (ret20_s - sh0["ret20"]) + 0.35 * (ret60_c - sh0["ret60"])
                is_vr_dbl = (2.0 <= vr5_i <= 3.2)

                d1_s = (10 if g60_eff <= -10 else (8 if g60_eff <= 5 else (5 if g60_eff <= 20 else 2))) + (8 if p250_i <= 35 else 5) + (3 if dev_pk <= 0 else (2 if dev_pk <= 8 else (1 if dev_pk < 16 else 0)))
                d2_s = (9 if ov_i <= 10 else (6 if ov_i <= 16 else (2 if ov_i < 25 else 0))) + (7 if rr_i >= 2.0 else (4 if rr_i >= 1.4 else (2 if rr_i >= 0.9 else 0))) + (6 if win_i <= 45 else (4 if win_i <= 65 else (1 if win_i < 85 else 0))) + (6 if scr_i > 18 else (4 if scr_i > 14 else (2 if scr_i > 10 else 0)))
                b0 = (p250_i <= 55.0 and dev_pk <= 10.0 and g60 <= 20.0)
                b1 = (ov_i <= 16.0 and rr_i >= 1.4)
                if b0 and b1:
                    d3_s = 12 + (4 if (p250_i <= 35 and ov_i <= 10 and rr_i >= 2.0 and win_i <= 65) else (2 if (ov_i <= 10 and win_i <= 65) else 0)) + (4 if (udv_i >= 1.10 and not is_vr_dbl and not stall) else (1 if not stall else 0)) + (4 if (lcnt_i <= 4 and -5.0 <= rs_ex <= 6.0) else (2 if lcnt_i < 6 else 0))
                elif b0 or b1:
                    d3_s = 4 + (2 if (lcnt_i < 6 and not stall) else 0)
                else:
                    d3_s = 0
                pre_tot = min(85, d1_s + d2_s + d3_s + ((0 if stall else 6) + 6))
                if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                    pre_tot = min(pre_tot, 50)
                if 80 <= pre_tot <= 83:
                    bp3 = oi1 if op_pct <= -0.5 else (min(oi1, round(ci * 0.985, 2)) if li1 <= round(ci * 0.985, 2) else 0.0)
                    if bp3 > 0:
                        rec = _make_pool_rec(pre_tot, bp3, _sim_s3_dragon(O, H, L, C, ma5_a, i + 1, bp3))
                        if rec:
                            s3_tr.append(rec)

            # 3) S2 首板纯锁
            if is_zt_i and wd1 != 0 and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0) and (not is_flat_i) and (not bool(zt_a[i - 1])) and (not s2_core.is_f05_report_mine_date(d0)):
                m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci * 2.0
                if ci > m20_i and (3.0 <= tn_i <= 10.0) and p250_i <= 78.0 and float(gain60_a[i]) <= 30.0:
                    prev_amp = (float(H[i - 20:i].max()) - float(L[i - 20:i].min())) / max(float(L[i - 20:i].min()), 1e-6) * 100.0
                    w_v = V[i - 59:i + 1]
                    tot_v = float(np.sum(w_v))
                    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) * 0.25
                    wc60 = (float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    ov60 = (float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    if (75.0 <= wc60 <= 96.5) and ov60 < 15.0 and prev_amp <= 26.0 and udv_i >= 1.15:
                        sc2 = min(round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov60 * 0.35, 2), 99.0)
                        if (85.0 <= sc2 < 93.0) and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5) and li1 <= round(ci * 0.975, 2):
                            bp2 = min(oi1, round(ci * 0.975, 2))
                            rec = _make_pool_rec(sc2, bp2, _sim_s2_half5_ma5(O, H, L, C, ma5_a, i + 1, bp2))
                            if rec:
                                s2_tr.append(rec)

        return (n, yrs_present, local_mkt, l_wf, l_hm, l_racc, l_rtop, s1a_tr, s1b_tr, s3_tr, s2_tr)

    shard_wf = {m: {g: {b: _new_acc() for b in bins} for g, _, bins in FACTOR_GROUPS} for m, _ in WIDE_MODES}
    shard_hm = {hk: {m: defaultdict(_new_acc) for m in ("T0_OVN", "T1_DIP_4D")} for hk, _, _, _ in HEATMAP_SPECS}
    shard_racc = {rid: {ek: _new_acc() for ek in ("E_OVN", "E_TP6", "E_Q8")} for rid, _, _ in RECIPE_SPECS}
    shard_rtop = {rid: defaultdict(list) for rid, _, _ in RECIPE_SPECS}
    s1a_all, s1b_all, s3_all, s2_all = [], [], [], []
    shard_mkt = defaultdict(lambda: [0, 0, 0])
    year_cov = defaultdict(int)
    stocks_ok = 0
    bars_total = 0

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one_stock, q) for q in shard_qs]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res is None:
                    continue
                nb, yset, lmkt, lwf, lhm, lracc, lrtop, r1a, r1b, r3, r2 = res
                stocks_ok += 1
                bars_total += nb
                for yr in yset:
                    year_cov[yr] += 1
                for d, vec in lmkt.items():
                    acc = shard_mkt[d]
                    for k in range(3):
                        acc[k] += vec[k]
                for m, gmap in lwf.items():
                    for g, bmap in gmap.items():
                        for b, arr in bmap.items():
                            _acc_merge(shard_wf[m][g][b], arr)
                for hk, mmap in lhm.items():
                    for m, cmap in mmap.items():
                        for ck, arr in cmap.items():
                            _acc_merge(shard_hm[hk][m][ck], arr)
                for rid, emap in lracc.items():
                    for ek, arr in emap.items():
                        _acc_merge(shard_racc[rid][ek], arr)
                for rid, dmap in lrtop.items():
                    for d, rows in dmap.items():
                        for row in rows:
                            _keep_top3_by_day(shard_rtop[rid], d, row)
                s1a_all.extend(r1a)
                s1b_all.extend(r1b)
                s3_all.extend(r3)
                s2_all.extend(r2)
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    out_path = os.path.join(SHARD_DIR, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stocks_ok": stocks_ok,
            "bars_total": bars_total,
            "year_cov": dict(year_cov),
            "daily_mkt": dict(shard_mkt),
            "wide_fac": shard_wf,
            "heatmaps": {hk: {m: dict(cm) for m, cm in mm.items()} for hk, mm in shard_hm.items()},
            "recipe_acc": shard_racc,
            "recipe_day_top": {rid: dict(dm) for rid, dm in shard_rtop.items()},
            "S1A": s1a_all,
            "S1B": s1b_all,
            "S3": s3_all,
            "S2": s2_all,
        }, f, ensure_ascii=False)
    print(
        f"✅ V28.4 宽网实验室分片 {shard_idx}/{shard_total} 完成（{time.time() - t0:.1f}s）| "
        f"股={stocks_ok} | K线={bars_total:,} | S1A={len(s1a_all)} / S1B={len(s1b_all)} / S3={len(s3_all)} / S2={len(s2_all)}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="V28.4 485万根6年全主板爆量×换手×盘口宽网大样本实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=20)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--max-stocks", type=int, default=0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()

    if args.merge:
        merge_and_generate_report()
    else:
        run_shard(args.shard_idx, args.shard_total, workers=args.workers, max_stocks=args.max_stocks)


if __name__ == "__main__":
    main()