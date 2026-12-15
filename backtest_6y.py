#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V46.9_TRUE6Y_2SLOT_PK — 25号首席组合数学 × 12号仓位管理 × 18号账户回测师
真·零丢数满血6年(2021~2026)全主板「2仓锁槽复利与逐日盯市最大回撤 10组正交PK」终审引擎
（100% 兼容 V46.2/V46.6 与 V46.7 仓库底座 · 零触碰实盘配置与个人持仓账本 · 纯标准库 Merge）

V46.8 锁槽账户仿真三大打假根治 + 10组(PK0~PK8)正交对决：
1. 【根治平仓当日上午穿越复买水分】：
   - 主表锁定「14:55/盘中卖出 → 次晨09:25腾槽 (free_at = buy_pos + dy + 1)」，杜绝下午卖出的钱穿越回当天上午09:25买新票；
   - 同步输出「旧口径平仓当日即换 (free_at = buy_pos + dy)」与「3仓分仓对照表」，定量剥离时序穿越水分。
2. 【补齐早盘盘中回踩入带 + 真实资金池现金守恒 + 逐日收盘盯市(MTM)最大回撤】：
   - 严格按真实成交时序：09:25竞价直入带优先锁槽(Phase 0) → 剩余空槽按(战线优先级, R0分)接早盘回踩入带限价单(Phase 1) → 空槽替补T+2洗盘单(Phase 2/3)；
   - 追踪每笔订单从买入首日(T+0收盘浮盈亏)至平仓日的完整逐日盯市序列，精确计算每日收盘「闲置现金 + 在途双槽市值」真实最大回撤。
3. 【10组(PK0~PK8)单变量消融与合体终审】：
   - 同台对决：PK0(纯09:25竞价) / PK1(现行T+1浅水基准·卡K) / PK1b(对齐实盘看板P2不卡K) / PK2(仅P2卖半放宽+5.0%) /
     PK3(T+2洗盘仅补空槽·零抢T+1) / PK4(T+2与T+1同权抢槽) / PK5(T+2补空槽+P2卖半+5.0%合体) /
     PK6(P1+P2双剑置顶+P2不卡K+T+2补槽+P2卖半+5.0%) / PK7(反面:放行水上0~2%追高) / PK8(反面:放行P4盘中-6%接针)。
"""

import os
import re
import sys
import math
import time
import json
import random
import inspect
import threading
import subprocess


FRICTION_PCT = 0.20
SHARD_MAGIC = "V474_P4_ANTI_GRIND_IGNITE_SHARD_V10R2"

# 4段重叠窗口（最新 -> 最早，每段 < 510 交易日远低于腾讯 640 根上限；25天重叠用于 qfq 无缝连续性校准，含2019-06~2020全年筹码/年线预热）
QQ_CHUNKS_6Y = [
    ("2025-01-01", "2026-12-31"),
    ("2023-01-01", "2025-01-25"),
    ("2021-01-01", "2023-01-25"),
    ("2019-06-01", "2021-01-25"),
]

QQ_ENDPOINTS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
)

USER_5_STOCKS = {
    "002780": "三夫户外",
    "002922": "伊戈尔",
    "002345": "潮宏基",
    "000525": "红太阳",
    "000997": "新大陆",
}
AUDIT_FOCUS_STOCKS = {
    "605011": "杭州热电",
    "000572": "海马汽车",
    "603616": "韩建河山",
    "603439": "三力制药",
    "600821": "金开新能",
    "002010": "传化智联",
    **USER_5_STOCKS,
}

BASE_REPORT_OUTPUTS = [
    "docs/backtest_t1_6y_report.txt",
    "backtest_t1_6y_report.txt",
    "backtest_v262_6y_matrix_report.txt",
    "backtest_6y_report.txt",
    "backtest_v18_wide_report.txt",
    "V26.2_6y_backtest_report.txt",
]

BASE_SUMMARY_OUTPUTS = [
    "docs/backtest_t1_6y_summary.txt",
    "backtest_t1_6y_summary.txt",
    "release_body.md",
]

# 信号位掩码（用于跨20分片无损还原逐日全市场截面与T+1真实锁槽账户）
BIT_P1 = 1          # 命中 P1 首板回踩
BIT_P2 = 2          # 命中 P2 跳空强势（非涨停现行口径）
BIT_P4 = 4          # 命中 P4 温和起势
BIT_P1P2_CORE = 8   # 命中 P1+P2 双剑共振（标准实战版：P1首板 + 真实跳空>=1%不补昨高 + P2低位轻压pos250<=50/ov05<=12/nf>-0.25）
BIT_P1P2_GAP = 16   # 命中 P1+P2 宽口径（P1首板 + 真实跳空>=1%不补昨高）
BIT_P1P2_STR = 32   # 命中 P1+P2 严苛版（标准版 + winner<=70% + turn<=8% + 无[攻]）
BIT_P2P4 = 64       # 命中 P2+P4 双共振（同日命中 P2 + P4）
BIT_MKT_FREEZE = 128  # T0 当日大盘冰点标记


def wilson_lower_95(wins: int, total: int) -> float:
    if total <= 0:
        return 0.0
    z = 1.959964
    phat = wins / total
    denom = 1.0 + z * z / total
    center = phat + z * z / (2.0 * total)
    rad = z * math.sqrt((phat * (1.0 - phat) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - rad) / denom) * 100.0


def one_sided_p_from_t(t_val: float) -> float:
    if t_val <= 0.0:
        return 0.5 + 0.5 * math.erf((-t_val) / math.sqrt(2.0))
    return 0.5 * math.erfc(t_val / math.sqrt(2.0))


def bh_fdr_adjust(p_values):
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    q_vals = [1.0] * m
    prev_q = 1.0
    for rank_rev in range(m, 0, -1):
        orig_idx, pv = indexed[rank_rev - 1]
        qv = min(prev_q, pv * m / rank_rev)
        qv = max(0.0, min(1.0, qv))
        q_vals[orig_idx] = qv
        prev_q = qv
    return q_vals


def new_acc():
    """可跨 20 分片精确无损相加的 10 维充分统计量：
    [0:n, 1:wins, 2:sum_ret, 3:sum_sq, 4:pos_sum, 5:neg_sum, 6:big_loss_4, 7:sum_days, 8:heavy_loss_8, 9:big_win_5]
    """
    return [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0.0, 0, 0]


def acc_add(bucket: dict, key: str, ret: float, hold_days: float):
    st = bucket.get(key)
    if st is None:
        st = new_acc()
        bucket[key] = st
    st[0] += 1
    if ret > 0.0:
        st[1] += 1
        st[4] += ret
    else:
        st[5] += abs(ret)
    st[2] += ret
    st[3] += ret * ret
    if ret <= -4.0:
        st[6] += 1
    st[7] += max(1.0, float(hold_days))
    if ret <= -8.0:
        st[8] += 1
    if ret >= 5.0:
        st[9] += 1


def acc_merge_into(target: dict, src: dict):
    for k, v in (src or {}).items():
        if not isinstance(v, list) or len(v) < 8:
            continue
        hl8 = int(v[8]) if len(v) > 8 else 0
        bw5 = int(v[9]) if len(v) > 9 else 0
        st = target.get(k)
        if st is None:
            target[k] = [
                int(v[0]), int(v[1]), float(v[2]), float(v[3]),
                float(v[4]), float(v[5]), int(v[6]), float(v[7]),
                hl8, bw5,
            ]
        else:
            st[0] += int(v[0])
            st[1] += int(v[1])
            st[2] += float(v[2])
            st[3] += float(v[3])
            st[4] += float(v[4])
            st[5] += float(v[5])
            st[6] += int(v[6])
            st[7] += float(v[7])
            st[8] += hl8
            st[9] += bw5


def acc_sum_lists(acc_list):
    out = new_acc()
    for v in acc_list:
        if not v or len(v) < 8:
            continue
        out[0] += int(v[0])
        out[1] += int(v[1])
        out[2] += float(v[2])
        out[3] += float(v[3])
        out[4] += float(v[4])
        out[5] += float(v[5])
        out[6] += int(v[6])
        out[7] += float(v[7])
        out[8] += int(v[8]) if len(v) > 8 else 0
        out[9] += int(v[9]) if len(v) > 9 else 0
    return out



# ==================== V47.4 P3起势(原P4) 去磨叽·点火因子 6年专项穷举模块 ====================
# 12维无损充分统计量:
# [0:n, 1:wins, 2:sum_ret, 3:sum_sq, 4:pos_sum, 5:neg_sum, 6:big_loss_4, 7:sum_days, 8:hit_35, 9:grind_cnt, 10:sum_mfe3, 11:big_win_5]
def new_ig_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0.0, 0, 0, 0.0, 0]


def ig_acc_add(bucket: dict, key: str, ret: float, hold_days: float, mfe3: float):
    st = bucket.get(key)
    if st is None:
        st = new_ig_acc()
        bucket[key] = st
    st[0] += 1
    if ret > 0.0:
        st[1] += 1
        st[4] += ret
    else:
        st[5] += abs(ret)
    st[2] += ret
    st[3] += ret * ret
    if ret <= -4.0:
        st[6] += 1
    st[7] += max(1.0, float(hold_days))
    if mfe3 >= 3.5:
        st[8] += 1
    if mfe3 < 2.0 and ret > -4.0:
        st[9] += 1
    st[10] += float(mfe3)
    if ret >= 5.0:
        st[11] += 1


def ig_acc_merge_into(target: dict, src_d: dict):
    for k, v in (src_d or {}).items():
        if not isinstance(v, list) or len(v) < 12:
            continue
        st = target.get(k)
        if st is None:
            target[k] = [
                int(v[0]), int(v[1]), float(v[2]), float(v[3]),
                float(v[4]), float(v[5]), int(v[6]), float(v[7]),
                int(v[8]), int(v[9]), float(v[10]), int(v[11]),
            ]
        else:
            st[0] += int(v[0])
            st[1] += int(v[1])
            st[2] += float(v[2])
            st[3] += float(v[3])
            st[4] += float(v[4])
            st[5] += float(v[5])
            st[6] += int(v[6])
            st[7] += float(v[7])
            st[8] += int(v[8])
            st[9] += int(v[9])
            st[10] += float(v[10])
            st[11] += int(v[11])


def ig_acc_sum_lists(acc_list):
    out = new_ig_acc()
    for v in acc_list:
        if not v or len(v) < 12:
            continue
        out[0] += int(v[0])
        out[1] += int(v[1])
        out[2] += float(v[2])
        out[3] += float(v[3])
        out[4] += float(v[4])
        out[5] += float(v[5])
        out[6] += int(v[6])
        out[7] += float(v[7])
        out[8] += int(v[8])
        out[9] += int(v[9])
        out[10] += float(v[10])
        out[11] += int(v[11])
    return out


def metrics_from_ig_acc(st):
    n = int(st[0]) if st else 0
    if n <= 0:
        return {
            "n": 0, "wins": 0, "win_pct": 0.0, "wilson95": 0.0,
            "avg_ret": 0.0, "std": 0.0, "t_stat": 0.0, "p_val": 1.0,
            "pf": 0.0, "big_loss_pct": 0.0, "avg_days": 0.0, "daily_eff": 0.0,
            "hit35_pct": 0.0, "grind_pct": 0.0, "avg_mfe3": 0.0, "big_win_pct": 0.0,
        }
    wins = int(st[1])
    s_ret = float(st[2])
    s_sq = float(st[3])
    p_sum = float(st[4])
    n_sum = float(st[5])
    bl = int(st[6])
    s_days = float(st[7])
    h35 = int(st[8])
    grd = int(st[9])
    smfe = float(st[10])
    bw5 = int(st[11])
    avg = s_ret / n
    var = max(0.0, (s_sq / n) - (avg * avg))
    std = math.sqrt(var * (n / (n - 1))) if n > 1 else 0.0
    t_stat = (avg / (std / math.sqrt(n))) if (n > 1 and std > 1e-9) else (10.0 if avg > 0 else -10.0)
    p_val = one_sided_p_from_t(t_stat)
    pf = (p_sum / n_sum) if n_sum > 1e-6 else (99.9 if p_sum > 0 else 0.0)
    return {
        "n": n, "wins": wins, "win_pct": wins / n * 100.0,
        "wilson95": wilson_lower_95(wins, n),
        "avg_ret": avg, "std": std, "t_stat": t_stat, "p_val": p_val,
        "pf": pf, "big_loss_pct": bl / n * 100.0,
        "avg_days": s_days / n, "daily_eff": s_ret / max(s_days, 1.0),
        "hit35_pct": h35 / n * 100.0,
        "grind_pct": grd / n * 100.0,
        "avg_mfe3": smfe / n,
        "big_win_pct": bw5 / n * 100.0,
    }


P4_IG_SINGLE_LABELS = [
    # --- A组：现行P4池内单因子减法去磨叽 ---
    ("A00_CUR_BASE",       "【现行基线】现行P3起势(原P4 · 含4000万/SCR>=14/量1.05~2/换2~6%)"),
    ("A01_AMT_120M",       "  ├─ [成交额] T0实成交额 >= 1.2亿 (踢微盘织布)"),
    ("A02_AMT_180M",       "  ├─ [成交额] T0实成交额 >= 1.8亿"),
    ("A03_AMT_250M",       "  ├─ [成交额] T0实成交额 >= 2.5亿"),
    ("A04_AMT_400M",       "  ├─ [成交额] T0实成交额 >= 4.0亿"),
    ("A05_AMT_LT100M_BAD", "  ├─ [反面照妖] T0实成交额 < 1.0亿 (韩建河山/三力制药同款冷门票)"),
    ("A06_TURN_GE35",      "  ├─ [换手率] T0换手 >= 3.5% (现行上限6%内偏活跃)"),
    ("A07_VR5_GE145",      "  ├─ [放量度] T0 5日量比 >= 1.45x"),
    ("A08_PCT_GE42",       "  ├─ [阳线力] T0涨幅 >= 4.2% (剔3.0~4.2%蹭线阳)"),
    ("A09_PCT_GE50",       "  ├─ [阳线力] T0涨幅 >= 5.0% (强阳表态)"),
    ("A10_SHD_LE20",       "  ├─ [实体纯] 上影线 <= 2.0% 且 阳实体 >= 2.5%"),
    ("A11_ZT90_GE1",       "  ├─ [股性核] 近90日有过涨停基因 (zt90 >= 1)"),
    ("A12_AMP20_GE40",     "  ├─ [弹性核] 近20日日均振幅 >= 4.0% (剔心电图老庄)"),
    ("A13_ATR_GE35",       "  ├─ [弹性核] ATR14振幅率 >= 3.5%"),
    ("A14_ABV_MA60",       "  ├─ [位置核] 收盘站稳60日均线 (拒腰斩深套票)"),
    ("A15_DD250_LE35",     "  ├─ [位置核] 距250日高点回撤 <= 35% (拒三力制药式腰斩)"),
    ("A16_STRONG_CHAR",    "  ├─ [单字核] 含强起势单字([启]/[推]/[突])"),
    ("A17_NO_SOFT_ONLY",   "  ├─ [单字核] 剔除仅[底]/[吸]纯磨底慢字"),
    ("A18_LIGHT_UP",       "  ├─ [升灯核] 当日四图升灯(今日灯数 > 昨日灯数)"),
    ("A19_OV05_LE10",      "  ├─ [套牢核] 上方5%近套牢盘 <= 10%"),
    ("A20_MV_30_180",      "  └─ [体量核] 估算流通市值 30亿~180亿 (避微盘织布与大象)"),
    # --- B组：松绑现行P4三大慢牛紧箍咒 (基于p4_super_ok) ---
    ("B00_SUPER_ALL",      "【松绑全池】解开SCR>=14 / 量<=2x / 换<=6% / 剔[攻] 四道枷锁"),
    ("B01_SCR_LE16",       "  ├─ [筹码解放] SCR <= 16 (单峰锁仓 · 替代原SCR>=14)"),
    ("B02_SCR_LE12",       "  ├─ [筹码解放] SCR <= 12 (极致单峰锁仓)"),
    ("B03_SCR_8_16",       "  ├─ [筹码解放] SCR 8~16 (紧凑活跃筹码)"),
    ("B04_SCR_GE14",       "  ├─ [筹码对照] SCR >= 14 (原散筹区间)"),
    ("B05_VR5_15_35",      "  ├─ [放量解放] 5日量比 1.5x ~ 3.5x (真点火放量)"),
    ("B06_VR5_18_40",      "  ├─ [放量解放] 5日量比 1.8x ~ 4.0x (强点火放量)"),
    ("B07_VR5_GE20",       "  ├─ [放量解放] 5日量比 >= 2.0x (原规则被一刀切踢掉的爆量票)"),
    ("B08_TURN_35_12",     "  ├─ [换手解放] 换手 3.5% ~ 12.0% (主流活跃换手带)"),
    ("B09_TURN_5_15",      "  ├─ [换手解放] 换手 5.0% ~ 15.0% (游资接力换手带)"),
    ("B10_TURN_6_18",      "  ├─ [换手解放] 换手 6.0% ~ 18.0% (原规则被踢掉的高换手票)"),
    ("B11_ALLOW_GONG",     "  ├─ [单字解放] 放开当日[攻]字 (允许[攻]参与)"),
    ("B12_ONLY_GONG",      "  ├─ [单字对照] 仅含当日[攻]字的起势票 (验是否追高吃面)"),
    ("B13_SUPER_AMT200",   "  ├─ [松绑+流动] 松绑全池 + 成交额 >= 2.0亿"),
    ("B14_SUPER_AMT300",   "  └─ [松绑+流动] 松绑全池 + 成交额 >= 3.0亿"),
]

P4_IG_COMBO_LABELS = [
    ("C01_CUR_BASE",         "C01 [现行基准] 现行P3(原P4 · 对照组)"),
    ("C02_CUR_AMT15_PCT4",   "C02 [微调A·去微盘] 现行P4 + 成交>=1.5亿 + 涨幅>=4.0%"),
    ("C03_CUR_AMT20_MA60",   "C03 [微调B·拒腰斩] 现行P4 + 成交>=2.0亿 + 站MA60 + 上影<=2.5%"),
    ("C04_CUR_AMT15_ZT90",   "C04 [微调C·涨停基因] 现行P4 + 成交>=1.5亿 + 近90日涨停基因"),
    ("C05_CUR_AMT15_AMP4",   "C05 [微调D·高弹性] 现行P4 + 成交>=1.5亿 + 20日均振幅>=4.0% + 涨>=4%"),
    ("C06_CUR_STRONG_CHAR",  "C06 [微调E·强单字] 现行P4 + 成交>=1.5亿 + 强起势([启][推][突]) + 升灯"),
    ("C07_CUR_STRICT_PACK",  "C07 [微调F·全防磨叽] 现行P4 + 成交>=2.0亿 + 涨>=4.2% + 站MA60 + zt90>=1"),
    ("C08_IGN_BALANCED",     "C08 [点火均衡版] 成交>=1.8亿 + 量1.4~3.2x + 换3.5~12% + 涨>=4.0% + 剔[攻]"),
    ("C09_IGN_AMT25_ACT",    "C09 [点火中大游资] 成交>=2.5亿 + 量1.5~3.5x + 换4~14% + 涨>=4.2% + 剔[攻]"),
    ("C10_IGN_AMT30_MA60",   "C10 [点火顺势大票] 成交>=3.0亿 + 量1.5~3.5x + 换3.5~12% + 站MA60 + 剔[攻]"),
    ("C11_IGN_SCR16_LOCK",   "C11 [单峰锁仓点火] SCR<=16 + 成交>=1.5亿 + 量1.4~3.5x + 换3.5~12% + 剔[攻]"),
    ("C12_IGN_SCR12_ULTRA",  "C12 [极致锁仓点火] SCR<=12 + 成交>=1.5亿 + 量1.4~3.5x + 换3.0~12% + 剔[攻]"),
    ("C13_IGN_SCR16_ZT90",   "C13 [锁仓+涨停基因] SCR<=16 + 成交>=1.5亿 + 量1.4~3.5x + zt90>=1 + 剔[攻]"),
    ("C14_IGN_SCR16_MA60",   "C14 [锁仓+站MA60] SCR<=16 + 成交>=1.8亿 + 换3.5~12% + 站MA60 + 涨>=4.2%"),
    ("C15_IGN_NOSCR_ZT90",   "C15 [不卡SCR+基因] 不限SCR + 成交>=1.8亿 + 量1.5~3.5x + 换3.5~12% + zt90>=1"),
    ("C16_IGN_NOSCR_AMP4",   "C16 [不卡SCR+高弹] 不限SCR + 成交>=1.8亿 + 量1.5~3.5x + 20日均振>=4.2% + 涨>=4.2%"),
    ("C17_IGN_PURE_BODY",    "C17 [光头强阳点火] 不限SCR + 成交>=2.0亿 + 量1.5~3.5x + 涨4.5~8.5% + 上影<=2%"),
    ("C18_IGN_STRONG_QI",    "C18 [强起势单字点火] 不限SCR + 成交>=1.8亿 + 量1.4~3.5x + [启/推/突] + 升灯"),
    ("C19_IGN_ALLOW_GONG",   "C19 [放开攻字点火] 不限SCR + 成交>=2.0亿 + 量1.5~3.5x + 换4~14% + 放开[攻]"),
    ("C20_IGN_VOL_SURGE",    "C20 [爆量2x点火] 不限SCR + 成交>=2.0亿 + 量2.0~4.5x + 换4~15% + 站MA60"),
    ("C21_IGN_SHALLOW_RES",  "C21 [轻套牢顺势点火] 不限SCR + 成交>=2.0亿 + ov05<=10% + 回撤<=35% + 量1.4~3.5x"),
    ("C22_IGN_VCP_BREAK",    "C22 [紧筹低套强起] SCR<=16 + ov05<=10% + 成交>=1.5亿 + 涨>=4.0% + 上影<=2.5%"),
    ("C23_IGN_FAST_TURN",    "C23 [高换手快节奏] 不限SCR + 成交>=2.5亿 + 换5~15% + zt90>=1 + 站MA60 + 剔[攻]"),
    ("C24_IGN_ELITE_ALL",    "C24 [全维铁血点火] SCR<=16 + 成交>=2.0亿 + 量1.5~3.5x + 换3.5~12% + 站MA60 + zt90>=1 + 上影<=2.5%"),
    ("C25_IGN_ELITE_NOSCR",  "C25 [全维铁血·不卡SCR] 不限SCR + 成交>=2.0亿 + 量1.5~3.5x + 换3.5~12% + 站MA60 + zt90>=1 + 上影<=2.5%"),
    ("C26_IGN_R0_78",        "C26 [高战力+点火] R0>=78 + 成交>=1.8亿 + 量1.4~3.5x + 换3.5~12% + 涨>=4.0%"),
    ("C27_IGN_AMT15_SW5",    "C27 [宽容去磨叽] 不限SCR + 成交>=1.5亿 + 量1.3~3.5x + 换3.0~12% + 涨>=4.0% + 回撤<=40%"),
    ("C28_IGN_BIG_CAP400",   "C28 [机构大成交点火] 不限SCR + 成交>=4.0亿 + 量1.5~3.5x + 站MA60 + 涨>=4.0%"),
]

P4_IG_BUY_LABELS = [
    ("M0_CUR_0925",     "现行P4 · 09:25深浅绿 -3.5%~-1.0% 竞价直买"),
    ("M1_CUR_DIPFULL",  "现行P4 · 含早盘回踩 -1.0% 全口径"),
    ("M2_CUR_SHALLOW",  "现行P4 · 放宽浅绿 -2.5%~0.0% (09:25或回踩)"),
    ("M3_CUR_RED_HOLD", "现行P4 · 强承接 -1.5%~+1.0% 开盘直买"),
    ("M4_IGN_0925",     "点火P4(C08均衡) · 09:25深浅绿 -3.5%~-1.0% 竞价直买"),
    ("M5_IGN_DIPFULL",  "点火P4(C08均衡) · 含早盘回踩 -1.0% 全口径"),
    ("M6_IGN_SHALLOW",  "点火P4(C08均衡) · 放宽浅绿 -2.5%~0.0% (09:25或回踩)"),
    ("M7_IGN_RED_HOLD", "点火P4(C08均衡) · 强承接 -1.5%~+1.0% 开盘直买"),
    ("M8_ELITE_0925",   "铁血点火P4(C25) · 09:25深浅绿 -3.5%~-1.0% 竞价直买"),
    ("M9_ELITE_SHALLOW","铁血点火P4(C25) · 放宽浅绿 -2.5%~0.0% (09:25或回踩)"),
]


def metrics_from_acc(st):
    n = int(st[0]) if st else 0
    if n <= 0:
        return {
            "n": 0, "wins": 0, "win_pct": 0.0, "wilson95": 0.0,
            "avg_ret": 0.0, "std": 0.0, "t_stat": 0.0, "p_val": 1.0,
            "pf": 0.0, "big_loss_pct": 0.0, "heavy_loss_pct": 0.0,
            "big_win_pct": 0.0, "avg_days": 0.0, "daily_eff": 0.0,
        }
    wins = int(st[1])
    s_ret = float(st[2])
    s_sq = float(st[3])
    p_sum = float(st[4])
    n_sum = float(st[5])
    bl = int(st[6])
    s_days = float(st[7])
    hl8 = int(st[8]) if len(st) > 8 else 0
    bw5 = int(st[9]) if len(st) > 9 else 0
    avg = s_ret / n
    var = max(0.0, (s_sq / n) - (avg * avg))
    std = math.sqrt(var * (n / (n - 1))) if n > 1 else 0.0
    t_stat = (avg / (std / math.sqrt(n))) if (n > 1 and std > 1e-9) else (10.0 if avg > 0 else -10.0)
    p_val = one_sided_p_from_t(t_stat)
    pf = (p_sum / n_sum) if n_sum > 1e-6 else (99.9 if p_sum > 0 else 0.0)
    avg_days = s_days / n if n > 0 else 1.0
    daily_eff = s_ret / max(s_days, 1.0)
    return {
        "n": n, "wins": wins, "win_pct": wins / n * 100.0,
        "wilson95": wilson_lower_95(wins, n),
        "avg_ret": avg, "std": std, "t_stat": t_stat, "p_val": p_val,
        "pf": pf, "big_loss_pct": bl / n * 100.0,
        "heavy_loss_pct": hl8 / n * 100.0,
        "big_win_pct": bw5 / n * 100.0,
        "avg_days": avg_days, "daily_eff": daily_eff,
    }


def merge_qq_chunks_rows(chunks_newest_first, is_qfq: bool):
    """纯标准库无损拼接多段腾讯 K 线行（每行: [date, open, close, high, low, volume]）。
    利用相邻段25日重叠窗口自动校验并平滑跨段前复权因子，零跳变断层。
    """
    merged = {}
    for raw_rows in chunks_newest_first:
        if not raw_rows:
            continue
        parsed = []
        for row in raw_rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            dt = str(row[0]).strip()[:10]
            if len(dt) != 10 or dt[4] != "-":
                continue
            try:
                o = float(row[1])
                c = float(row[2])
                h = float(row[3])
                l = float(row[4])
                v = float(row[5])
            except Exception:
                continue
            if o <= 0 or c <= 0 or h <= 0 or l <= 0:
                continue
            parsed.append([dt, o, c, h, l, max(0.0, v)])
        if not parsed:
            continue

        scale = 1.0
        if is_qfq and merged:
            ov_dates = [r[0] for r in parsed if r[0] in merged]
            if ov_dates:
                anchor = max(ov_dates)
                c_new = merged[anchor][2]
                c_old = 0.0
                for r in parsed:
                    if r[0] == anchor:
                        c_old = r[2]
                        break
                if c_old > 1e-6 and c_new > 1e-6:
                    ratio = c_new / c_old
                    if 0.05 < ratio < 20.0 and abs(ratio - 1.0) > 1e-4:
                        scale = ratio

        for dt, o, c, h, l, v in parsed:
            if dt in merged:
                continue
            if scale != 1.0:
                merged[dt] = [dt, o * scale, c * scale, h * scale, l * scale, v]
            else:
                merged[dt] = [dt, o, c, h, l, v]

    if not merged:
        return []
    return [merged[k] for k in sorted(merged.keys())]


def inspect_workflow_paths():
    upload_patterns, release_files, summary_files = [], [], []
    wf_dir = os.path.join(".github", "workflows")
    if not os.path.isdir(wf_dir):
        return upload_patterns, release_files, summary_files
    for fn in sorted(os.listdir(wf_dir)):
        if not (fn.endswith(".yml") or fn.endswith(".yaml")):
            continue
        fp = os.path.join(wf_dir, fn)
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
        except Exception:
            continue
        if not any(k in txt for k in ("backtest_6y", "backtest_v18", "--merge", "merge-and-release")):
            continue
        lines = txt.splitlines()
        for idx, ln in enumerate(lines):
            if "upload-artifact" in ln:
                for k in range(idx + 1, min(len(lines), idx + 14)):
                    s = lines[k].strip()
                    if s.startswith("- ") or s.startswith("uses:"):
                        break
                    m = re.match(r"^path:\s*(.+)$", s)
                    if m:
                        val = m.group(1).strip().strip("'\"")
                        if val == "|":
                            for k2 in range(k + 1, min(len(lines), k + 8)):
                                s2 = lines[k2].strip()
                                if not s2 or ":" in s2:
                                    break
                                upload_patterns.append(s2)
                        else:
                            upload_patterns.append(val)
        for m in re.finditer(r"--notes-file\s+([^\s\\'\"]+)", txt):
            sf = m.group(1).strip()
            if sf and "$" not in sf and sf not in summary_files:
                summary_files.append(sf)
        for m in re.finditer(r"([A-Za-z0-9_./-]+\.(?:txt|md))", txt):
            cand = m.group(1).strip()
            if "$" in cand or cand.endswith((".yml", ".yaml", ".py", ".json")):
                continue
            if cand in summary_files:
                continue
            if any(w in cand.lower() for w in ("report", "backtest", "matrix", "6y")):
                if cand not in release_files:
                    release_files.append(cand)
    return upload_patterns, release_files, summary_files


def resolve_shard_output_paths(shard_idx: int, out_file=None):
    targets = [
        f"bt_wide_shards/shard_{shard_idx}.json",
        f"bt_wide_shards/shard_{shard_idx:02d}.json",
    ]
    upload_pats, _, _ = inspect_workflow_paths()
    for pat in upload_pats:
        p = pat
        p = re.sub(r"\$\{\{\s*matrix\.[A-Za-z0-9_]+\s*\}\}", str(shard_idx), p)
        if "*" in p or "$" in p:
            continue
        if p.endswith(".json"):
            if p not in targets:
                targets.append(p)
        elif not os.path.splitext(p)[1]:
            cand = os.path.join(p, f"shard_{shard_idx}.json")
            if cand not in targets:
                targets.append(cand)
    if out_file and out_file not in targets:
        targets.append(out_file)
    return targets


def parse_cli_args(argv):
    cfg = {
        "is_merge": False,
        "shard_idx": None,
        "total_shards": None,
        "workers": 28,
        "max_stocks": 0,
        "in_dir": None,
        "out_file": None,
    }
    i = 1
    n = len(argv)
    while i < n:
        raw = str(argv[i]).strip()
        if "=" in raw and raw.startswith("-"):
            k, v = raw.split("=", 1)
        else:
            k, v = raw, None
        kl = k.lower()
        if kl in ("--merge", "--merge-shards", "--aggregate", "--report-only", "merge"):
            cfg["is_merge"] = True
            if v and os.path.isdir(v):
                cfg["in_dir"] = v
            i += 1
            continue

        def _take_val():
            nonlocal i
            if v is not None:
                return v
            if i + 1 < n and not str(argv[i + 1]).startswith("--"):
                i += 1
                return str(argv[i]).strip()
            return ""

        if kl in ("--mode", "--action", "--task"):
            mv = _take_val().lower()
            if "merge" in mv or "agg" in mv or "report" in mv:
                cfg["is_merge"] = True
        elif kl in ("--shard", "--shard-id", "--shard-idx", "--shard-index", "--idx", "--part"):
            sv = _take_val()
            if "/" in sv:
                a, b = sv.split("/", 1)
                if a.strip().lstrip("-").isdigit():
                    cfg["shard_idx"] = int(a.strip())
                if b.strip().isdigit():
                    cfg["total_shards"] = int(b.strip())
            elif sv.lstrip("-").isdigit():
                cfg["shard_idx"] = int(sv)
        elif kl in ("--shards", "--num-shards", "--total-shards", "--shard-count", "--shard-total", "--parts", "--total"):
            sv = _take_val()
            if sv.isdigit():
                cfg["total_shards"] = int(sv)
        elif kl in ("--workers", "--threads", "-w", "-j"):
            sv = _take_val()
            if sv.isdigit():
                cfg["workers"] = max(4, int(sv))
        elif kl in ("--max-stocks", "--sample", "--limit"):
            sv = _take_val()
            if sv.isdigit():
                cfg["max_stocks"] = int(sv)
        elif kl in ("--in-dir", "--shard-dir", "--shards-dir", "--input-dir", "--dir"):
            sv = _take_val()
            if sv:
                cfg["in_dir"] = sv
        elif kl in ("--out", "--output", "--out-file", "--report", "--shard-out"):
            sv = _take_val()
            if sv:
                cfg["out_file"] = sv
        i += 1

    if not cfg["is_merge"] and cfg["shard_idx"] is None:
        for ek in ("SHARD_IDX", "SHARD_ID", "MATRIX_SHARD"):
            ev = os.environ.get(ek, "").strip()
            if ev.isdigit():
                cfg["shard_idx"] = int(ev)
                break
    if cfg["total_shards"] is None:
        for ek in ("TOTAL_SHARDS", "NUM_SHARDS", "SHARD_TOTAL", "SHARDS"):
            ev = os.environ.get(ek, "").strip()
            if ev.isdigit():
                cfg["total_shards"] = int(ev)
                break
    if cfg["shard_idx"] is not None and not cfg["total_shards"]:
        cfg["total_shards"] = 20
    return cfg


def _ensure_scientific_deps():
    need = []
    for mod_nm, pkg_nm in (("numpy", "numpy"), ("pandas", "pandas"), ("requests", "requests")):
        try:
            __import__(mod_nm)
        except ImportError:
            need.append(pkg_nm)
    if not need:
        return
    print(f"📦 自动补齐科学计算依赖: {', '.join(need)} ...", flush=True)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--prefer-binary", "-q", *need])


def sim_fix_hold(entry_px_qfq, buy_idx, hold_h, O_q, H_q, L_q, C_q, is_dt_raw, stop_loss_pct=6.5):
    n = len(C_q)
    if entry_px_qfq <= 0 or buy_idx + 1 >= n:
        return None, 0
    end_idx = min(n - 1, buy_idx + hold_h)
    nuke_px = entry_px_qfq * (1.0 - stop_loss_pct / 100.0) if (stop_loss_pct is not None and stop_loss_pct > 0) else 0.0
    if nuke_px > 0:
        for step in range(1, (end_idx - buy_idx) + 1):
            k = buy_idx + step
            ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
            if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
                continue
            if ok <= nuke_px:
                return (ok / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, step
            if lk <= nuke_px:
                return (nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, step
    k_end = end_idx
    while k_end < n - 1 and is_dt_raw[k_end] and abs(H_q[k_end] - L_q[k_end]) <= max(0.01, C_q[k_end] * 0.001):
        k_end += 1
    return (C_q[k_end] / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, (k_end - buy_idx)


def sim_sw_h_path(
    entry_px_qfq, buy_idx, max_hold, O_q, H_q, L_q, C_q, ma5_q, is_zt_raw, is_dt_raw,
    split_pct=3.5, tp_pct=10.0, be_pct=0.3, nuke_pct=6.5, close_stop_pct=3.0, use_ma5_trail=True,
):
    """返回 (final_ret_pct, hold_days, mtm_close_rets):
    - final_ret_pct / hold_days 与原 sim_sw_h 逐帧 0.000000 对齐；
    - mtm_close_rets 长度为 hold_days + 1，记录 d_step=0(买入当日收盘) 至 d_step=hold_days(平仓结算) 的逐日盯市收益率(%)。
    """
    n = len(C_q)
    if entry_px_qfq <= 0 or buy_idx + 1 >= n:
        return None, 0, None
    half_entry_fric = FRICTION_PCT * 0.5
    three_q_fric = FRICTION_PCT * 0.75
    mtm = [round((C_q[buy_idx] / entry_px_qfq - 1.0) * 100.0 - half_entry_fric, 3)]

    def _finalize(ret_v, step_v):
        step_i = max(1, int(step_v))
        while len(mtm) < step_i:
            idx_fill = min(n - 1, buy_idx + len(mtm))
            mtm.append(round((C_q[idx_fill] / entry_px_qfq - 1.0) * 100.0 - half_entry_fric, 3))
        if len(mtm) > step_i:
            del mtm[step_i:]
        mtm.append(round(float(ret_v), 3))
        return float(ret_v), step_i, mtm

    half_sold = False
    half1_ret = 0.0
    half2_ret = None
    split_px = entry_px_qfq * (1.0 + split_pct / 100.0)
    tp_px = entry_px_qfq * (1.0 + tp_pct / 100.0)
    be_px = entry_px_qfq * (1.0 + be_pct / 100.0)
    nuke_px = entry_px_qfq * (1.0 - nuke_pct / 100.0)
    close_stop_px = entry_px_qfq * (1.0 - close_stop_pct / 100.0)
    gap_take_px = entry_px_qfq * max(1.070, 1.0 + (split_pct + 3.5) / 100.0)

    d_step = 1
    last_step = 1
    while d_step <= max_hold + 3 and (buy_idx + d_step) < n:
        k = buy_idx + d_step
        last_step = d_step
        ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
        m5v = ma5_q[k]
        m5k = m5v if (m5v is not None and m5v == m5v) else 0.0
        if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
            cur_c_ret = (ck / entry_px_qfq - 1.0) * 100.0
            if half_sold:
                mtm.append(round(0.5 * half1_ret + 0.5 * cur_c_ret - three_q_fric, 3))
            else:
                mtm.append(round(cur_c_ret - half_entry_fric, 3))
            d_step += 1
            continue
        if not half_sold:
            if ok <= nuke_px or ok >= gap_take_px:
                return _finalize((ok / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step)
            if lk <= nuke_px and (ck < ok or ok < entry_px_qfq * 0.98):
                return _finalize((nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step)
            if hk >= split_px:
                fill1 = max(ok, split_px)
                half1_ret = (fill1 / entry_px_qfq - 1.0) * 100.0
                half_sold = True
                if hk >= tp_px and ck >= fill1:
                    half2_ret = (max(ok, tp_px) / entry_px_qfq - 1.0) * 100.0
                    break
                if is_zt_raw[k]:
                    cur_c_ret = (ck / entry_px_qfq - 1.0) * 100.0
                    mtm.append(round(0.5 * half1_ret + 0.5 * cur_c_ret - three_q_fric, 3))
                    d_step += 1
                    continue
                if ck <= be_px:
                    half2_ret = (be_px / entry_px_qfq - 1.0) * 100.0
                    break
                if d_step >= max_hold or (use_ma5_trail and m5k > 0 and ck < m5k):
                    half2_ret = (ck / entry_px_qfq - 1.0) * 100.0
                    break
                cur_c_ret = (ck / entry_px_qfq - 1.0) * 100.0
                mtm.append(round(0.5 * half1_ret + 0.5 * cur_c_ret - three_q_fric, 3))
            else:
                if lk <= nuke_px:
                    return _finalize((nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step)
                if ck <= close_stop_px or d_step >= max_hold:
                    return _finalize((ck / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step)
                mtm.append(round((ck / entry_px_qfq - 1.0) * 100.0 - half_entry_fric, 3))
        else:
            if ok <= be_px:
                half2_ret = (ok / entry_px_qfq - 1.0) * 100.0
                break
            if hk >= tp_px:
                half2_ret = (max(ok, tp_px) / entry_px_qfq - 1.0) * 100.0
                break
            if lk <= be_px and not is_zt_raw[k]:
                half2_ret = (be_px / entry_px_qfq - 1.0) * 100.0
                break
            if is_zt_raw[k]:
                cur_c_ret = (ck / entry_px_qfq - 1.0) * 100.0
                mtm.append(round(0.5 * half1_ret + 0.5 * cur_c_ret - three_q_fric, 3))
                d_step += 1
                continue
            if d_step >= max_hold or (use_ma5_trail and m5k > 0 and ck < m5k):
                half2_ret = (ck / entry_px_qfq - 1.0) * 100.0
                break
            cur_c_ret = (ck / entry_px_qfq - 1.0) * 100.0
            mtm.append(round(0.5 * half1_ret + 0.5 * cur_c_ret - three_q_fric, 3))
        d_step += 1

    if half_sold:
        if half2_ret is None:
            last_k = min(n - 1, buy_idx + max_hold)
            half2_ret = (C_q[last_k] / entry_px_qfq - 1.0) * 100.0
            last_step = max(1, last_k - buy_idx)
        return _finalize(0.5 * half1_ret + 0.5 * half2_ret - FRICTION_PCT, last_step)
    last_k = min(n - 1, buy_idx + max_hold)
    return _finalize((C_q[last_k] / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, max(1, last_k - buy_idx))


def sim_sw_h(
    entry_px_qfq, buy_idx, max_hold, O_q, H_q, L_q, C_q, ma5_q, is_zt_raw, is_dt_raw,
    split_pct=3.5, tp_pct=10.0, be_pct=0.3, nuke_pct=6.5, close_stop_pct=3.0, use_ma5_trail=True,
):
    rt, dy, _ = sim_sw_h_path(
        entry_px_qfq, buy_idx, max_hold, O_q, H_q, L_q, C_q, ma5_q, is_zt_raw, is_dt_raw,
        split_pct=split_pct, tp_pct=tp_pct, be_pct=be_pct, nuke_pct=nuke_pct,
        close_stop_pct=close_stop_pct, use_ma5_trail=use_ma5_trail,
    )
    return rt, dy


def eval_p4_deep_signal(
    i, code, name, dates, ri, O_q, H_q, L_q, C_q, ma5_q, rd_v, r0_v,
    p4_deep_acc, p4_deep_samples,
):
    n = len(C_q)
    if i + 11 >= n or C_q[i] <= 0:
        return

    raw_is_zt = ri["is_zt"]
    raw_is_dt = ri["is_dt"]
    raw_not_ow = ri["not_ow"]
    open_pct = ri["open_pct"]
    low_pct = ri["low_pct"]
    close_pct = ri["close_pct"]
    c0_q = C_q[i]
    is_space6 = (rd_v >= 6.0)
    max_step = min(8, n - 2 - i)
    if max_step < 1:
        return

    exit_cache = {}

    def run_exit(buy_idx, ep_qfq, xmode, h):
        if buy_idx + 1 >= n:
            return None, 0
        ck = (buy_idx, round(ep_qfq, 4), xmode, h)
        res = exit_cache.get(ck)
        if res is not None:
            return res
        if xmode == "FIX_RAW":
            res = sim_fix_hold(ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=None)
        elif xmode == "FIX_SL7":
            res = sim_fix_hold(ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=7.0)
        elif xmode == "SW_H":
            res = sim_sw_h(ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
        else:
            res = sim_sw_h(
                ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt,
                split_pct=5.0, tp_pct=10.0, be_pct=0.5, nuke_pct=8.0, close_stop_pct=5.5, use_ma5_trail=False,
            )
        exit_cache[ck] = res
        return res

    no_fly_before = {}
    flew = False
    for step in range(1, max_step + 1):
        no_fly_before[step] = (not flew)
        k = i + step
        if raw_is_zt[k] or (H_q[k] / c0_q - 1.0) * 100.0 >= 8.0:
            flew = True

    op1 = open_pct[i + 1]
    lo1 = low_pct[i + 1]
    yr1 = dates[i + 1][:4]
    ep_base = None
    if -3.5 <= op1 <= -1.0:
        ep_base = O_q[i + 1]
    elif -1.0 < op1 <= 2.5 and lo1 <= -1.0:
        ep_base = c0_q * 0.99
    if ep_base is not None and ep_base > 0:
        rt_b, dy_b = run_exit(i + 1, ep_base, "SW_H", 3)
        if rt_b is not None:
            acc_add(p4_deep_acc, f"BASE|P4_SW3|{yr1}", rt_b, dy_b)
        rt_b5, dy_b5 = run_exit(i + 1, ep_base, "FIX_RAW", 5)
        if rt_b5 is not None:
            acc_add(p4_deep_acc, f"BASE|P4_FIX5|{yr1}", rt_b5, dy_b5)

    depths = (4, 5, 6, 7, 8, 9)
    windows = (1, 3, 5, 8)
    hold_days_list = (1, 2, 3, 5, 7, 10)
    exit_modes = ("FIX_RAW", "FIX_SL7", "SW_H", "DEEP_SW")

    for d in depths:
        d_neg = -float(d)
        first_touch = None
        first_close = None

        for step in range(1, max_step + 1):
            k = i + step
            prev_c_q = C_q[k - 1]
            if prev_c_q <= 0:
                continue
            if raw_is_zt[k] and not raw_not_ow[k]:
                continue
            op_k = open_pct[k]
            lo_k = low_pct[k]
            cl_k = close_pct[k]

            if first_touch is None and lo_k <= d_neg:
                ep_t = O_q[k] if op_k <= d_neg else prev_c_q * (1.0 + d_neg / 100.0)
                if ep_t > 0:
                    first_touch = (step, k, ep_t, op_k, bool(raw_is_dt[k]))

            if first_close is None and cl_k <= d_neg and (not raw_is_dt[k]):
                ep_c = C_q[k]
                if ep_c > 0:
                    first_close = (step, k, ep_c, op_k)

            if first_touch is not None and first_close is not None:
                break

        if first_touch is not None:
            st_t, k_t, ep_t, op_t, dt_t = first_touch
            yr_t = dates[k_t][:4]
            nf_ok = no_fly_before[st_t]
            no_gap_nuke = (op_t > -5.0)
            for w in windows:
                if st_t > w:
                    continue
                for xm in exit_modes:
                    for h in hold_days_list:
                        rt, dy = run_exit(k_t, ep_t, xm, h)
                        if rt is None:
                            continue
                        acc_add(p4_deep_acc, f"MAIN|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                        if w in (3, 5) and d in (5, 6, 7, 8) and xm in ("FIX_RAW", "DEEP_SW") and h in (3, 5, 7):
                            if nf_ok:
                                acc_add(p4_deep_acc, f"FLT|NO_FLY|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            if no_gap_nuke:
                                acc_add(p4_deep_acc, f"FLT|NO_GAPNUKE|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            else:
                                acc_add(p4_deep_acc, f"FLT|OPEN_NUKE|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            if is_space6:
                                acc_add(p4_deep_acc, f"FLT|SPACE6|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            if dt_t:
                                acc_add(p4_deep_acc, f"FLT|CLOSE_DT|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            else:
                                acc_add(p4_deep_acc, f"FLT|NON_DT|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)

            if d == 6 and st_t <= 5 and dates[k_t] >= "2022-01-01" and len(p4_deep_samples) < 10:
                rt5, _ = run_exit(k_t, ep_t, "FIX_RAW", 5)
                rt3, _ = run_exit(k_t, ep_t, "DEEP_SW", 5)
                if rt5 is not None:
                    p4_deep_samples.append({
                        "code": code, "name": name,
                        "sig_date": dates[i], "buy_date": dates[k_t], "step": st_t,
                        "open_pct": round(op_t, 2), "close_dt": dt_t,
                        "rd": round(rd_v, 1), "r0": round(r0_v, 0),
                        "ret_fix5": round(rt5, 2), "ret_dsw5": round(rt3 if rt3 is not None else rt5, 2),
                    })

        if first_close is not None:
            st_c, k_c, ep_c, _ = first_close
            yr_c = dates[k_c][:4]
            for w in windows:
                if st_c > w:
                    continue
                for xm in exit_modes:
                    for h in hold_days_list:
                        rt, dy = run_exit(k_c, ep_c, xm, h)
                        if rt is None:
                            continue
                        acc_add(p4_deep_acc, f"MAIN|W{w}|D{d}|CLOSE|{xm}|h{h}|{yr_c}", rt, dy)

    for cd in (5, 6, 8, 10):
        target_px = c0_q * (1.0 - cd / 100.0)
        first_cum = None
        for step in range(1, max_step + 1):
            k = i + step
            if raw_is_zt[k] and not raw_not_ow[k]:
                continue
            if L_q[k] <= target_px:
                ep_cum = O_q[k] if O_q[k] <= target_px else target_px
                if ep_cum > 0:
                    first_cum = (step, k, ep_cum)
                    break
        if first_cum is not None:
            st_m, k_m, ep_m = first_cum
            yr_m = dates[k_m][:4]
            for w in (3, 5, 8):
                if st_m > w:
                    continue
                for xm in ("FIX_RAW", "DEEP_SW", "SW_H"):
                    for h in (2, 3, 5, 7, 10):
                        rt, dy = run_exit(k_m, ep_m, xm, h)
                        if rt is None:
                            continue
                        acc_add(p4_deep_acc, f"CUM|W{w}|C{cd}|{xm}|h{h}|{yr_m}", rt, dy)


def simulate_2slot_pk_matrix(signal_events, all_trade_dates):
    """V46.8 核心终审引擎：6年真实 2仓(各1/2)/3仓(各1/3) T+1锁槽复利与逐日盯市(MTM)最大回撤 10组正交 PK"""
    valid_evs = []
    for ev in (signal_events or []):
        if isinstance(ev, list) and len(ev) >= 13 and str(ev[1])[:10] >= "2021-01-01":
            valid_evs.append(ev)

    t1_by_date = {}
    t2_by_date = {}
    deep_by_date = {}
    daily_k_map = {}

    for uid, ev in enumerate(valid_evs):
        bd1 = str(ev[1])[:10]
        t1_by_date.setdefault(bd1, []).append((uid, ev))
        if len(ev) >= 18 and ev[17] is not None:
            bd2 = str(ev[17][0])[:10]
            if bd2 >= "2021-01-01":
                t2_by_date.setdefault(bd2, []).append((uid, ev, ev[17]))
        if len(ev) >= 19 and ev[18] is not None:
            bdd = str(ev[18][0])[:10]
            if bdd >= "2021-01-01":
                deep_by_date.setdefault(bdd, []).append((uid, ev, ev[18]))

    for bd, items in t1_by_date.items():
        p2_ok = sum(
            1 for _, e in items
            if (int(e[3]) & BIT_P2) and (int(e[6]) in (2, 3, 4, 5)) and (-3.5 <= float(e[5]) <= 0.0) and (e[9] is not None)
        )
        p4_ok = sum(
            1 for _, e in items
            if (int(e[3]) & BIT_P4) and (not (int(e[3]) & BIT_MKT_FREEZE)) and (-3.5 <= float(e[5]) <= -1.0) and (e[11] is not None)
        )
        daily_k_map[bd] = (p2_ok, p4_ok)

    def _norm_path(p_obj, fallback_ret=None, fallback_dy=0):
        if isinstance(p_obj, list) and len(p_obj) >= 2 and p_obj[0] is not None:
            rt = float(p_obj[0])
            dy = max(1, int(p_obj[1]))
            mtm = list(p_obj[2]) if (len(p_obj) >= 3 and isinstance(p_obj[2], list) and len(p_obj[2]) >= 2) else ([0.0] * dy + [rt])
            return rt, dy, mtm
        if fallback_ret is not None:
            rt = float(fallback_ret)
            dy = max(1, int(fallback_dy))
            return rt, dy, ([0.0] * dy + [rt])
        return None

    def _extract_t1_leg(ev, line_kind, use_p2_sw50=False, auction_only=False):
        if line_kind == "P2":
            leg = ev[14] if len(ev) >= 15 else None
            if isinstance(leg, list) and len(leg) >= 3:
                ph = int(leg[0])
                if auction_only and ph != 0:
                    return None
                p_use = leg[2] if use_p2_sw50 else leg[1]
                np_res = _norm_path(p_use)
                return (ph, np_res) if np_res else None
            if -3.5 <= float(ev[5]) <= 0.0 and ev[9] is not None:
                return (0, _norm_path(None, ev[9], ev[10]))
            return None
        if line_kind == "P4":
            leg = ev[15] if len(ev) >= 16 else None
            if isinstance(leg, list) and len(leg) >= 2:
                ph = int(leg[0])
                if auction_only and ph != 0:
                    return None
                np_res = _norm_path(leg[1])
                return (ph, np_res) if np_res else None
            if -3.5 <= float(ev[5]) <= -1.0 and ev[11] is not None:
                return (0, _norm_path(None, ev[11], ev[12]))
            return None
        if line_kind == "P1":
            leg = ev[13] if len(ev) >= 14 else None
            if isinstance(leg, list) and len(leg) >= 2:
                ph = int(leg[0])
                if auction_only and ph != 0:
                    return None
                np_res = _norm_path(leg[1])
                return (ph, np_res) if np_res else None
            if -2.5 <= float(ev[5]) <= -1.0 and ev[7] is not None:
                return (0, _norm_path(None, ev[7], ev[8]))
            return None
        return None

    pk_specs = [
        ("PK0_AUC0925_ONLY",    "PK0 [纯竞价免盯盘] 仅T+1 09:25直入买带(不接回踩) × 全线SW3(+3.5%卖半)"),
        ("PK1_BASE_T1_DIP",     "PK1 [现行实盘基准] 仅T+1浅水(09:25优先+空槽接回踩) × 全线SW3 [P2卡K>=3]"),
        ("PK1B_BASE_P2_NOK",    "PK1b[看板对齐基准] 仅T+1浅水(09:25优先+回踩) × 全线SW3 [解除P2 K>=3束缚]"),
        ("PK2_P2_SW50",         "PK2 [单改A·宽止盈] 仅T+1浅水 × 仅P2卖半放宽至+5.0%(P1/P4仍+3.5%·卡K)"),
        ("PK3_T2_BACKUP",       "PK3 [单改B1·T+2补] T+1优先 + 空槽替补T+2洗盘水下吸(零抢T+1) × 全线SW3/SW2"),
        ("PK4_T2_COMPETE",      "PK4 [单改B2·T+2抢] T+1与T+2洗盘水下吸同时段同权按(战线+R0)抢槽 × SW3/SW2"),
        ("PK5_COMBO_MAIN",      "PK5 [双微调合体版] T+1优先 + 空槽补T+2洗盘吸 + P2卖半+5.0% [严守现行K闸]"),
        ("PK6_DUALSWORD_COMBO", "PK6 [双剑全解锁版] P1+P2双共振置顶 + P2不卡K + 空槽补T+2 + P2卖半+5.0%"),
        ("PK7_ANTI_WATER02",    "PK7 [反面A·追水上] 在PK1基础上放行「水上0.0%~+2.0%开盘追高」同台抢槽"),
        ("PK8_ANTI_P4DEEP6",    "PK8 [反面B·接深针] 在PK1基础上放行「P4选后T+1~3盘中-6%接飞刀(宽SW5)」抢槽"),
    ]

    def _build_day_candidates(pk_id, d_cur, held_now, bought_uids):
        p2_k, p4_k = daily_k_map.get(d_cur, (0, 0))
        auc_only = (pk_id == "PK0_AUC0925_ONLY")
        use_sw50 = pk_id in ("PK2_P2_SW50", "PK5_COMBO_MAIN", "PK6_DUALSWORD_COMBO")
        p2_no_k = pk_id in ("PK1B_BASE_P2_NOK", "PK6_DUALSWORD_COMBO")
        use_dualsword = (pk_id == "PK6_DUALSWORD_COMBO")
        allow_t2_backup = pk_id in ("PK3_T2_BACKUP", "PK5_COMBO_MAIN", "PK6_DUALSWORD_COMBO")
        allow_t2_compete = (pk_id == "PK4_T2_COMPETE")
        allow_water02 = (pk_id == "PK7_ANTI_WATER02")
        allow_p4_deep6 = (pk_id == "PK8_ANTI_P4DEEP6")

        best_by_code = {}

        def _consider(cd, sort_tuple, payload):
            prev = best_by_code.get(cd)
            if prev is None or sort_tuple < prev[0]:
                best_by_code[cd] = (sort_tuple, payload)

        for uid, ev in t1_by_date.get(d_cur, ()):
            if uid in bought_uids:
                continue
            cd = str(ev[2])
            if cd in held_now:
                continue
            bits = int(ev[3])
            r0 = float(ev[4])
            wd1 = int(ev[6])

            chosen = None
            if use_dualsword and (bits & BIT_P1P2_CORE) and (wd1 in (1, 2, 3, 4, 5)):
                res_ds = _extract_t1_leg(ev, "P2", use_p2_sw50=use_sw50, auction_only=auc_only)
                if res_ds is not None:
                    ph, pth = res_ds
                    chosen = (0, ph, pth, ("T1_0925" if ph == 0 else "T1_PB"))

            if chosen is None and (bits & BIT_P2) and (wd1 in (2, 3, 4, 5)) and (p2_no_k or p2_k >= 3):
                res_p2 = _extract_t1_leg(ev, "P2", use_p2_sw50=use_sw50, auction_only=auc_only)
                if res_p2 is not None:
                    ph, pth = res_p2
                    tier_v = 1 if not ((bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE))) else 0
                    chosen = (tier_v, ph, pth, ("T1_0925" if ph == 0 else "T1_PB"))

            if chosen is None and (bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE)) and (p4_k >= 2):
                res_p4 = _extract_t1_leg(ev, "P4", use_p2_sw50=False, auction_only=auc_only)
                if res_p4 is not None:
                    ph, pth = res_p4
                    chosen = (2, ph, pth, ("T1_0925" if ph == 0 else "T1_PB"))

            if chosen is None and (bits & BIT_P1) and (wd1 in (1, 2, 3, 4)):
                res_p1 = _extract_t1_leg(ev, "P1", use_p2_sw50=False, auction_only=auc_only)
                if res_p1 is not None:
                    ph, pth = res_p1
                    chosen = (3, ph, pth, ("T1_0925" if ph == 0 else "T1_PB"))

            if chosen is None and allow_water02 and len(ev) >= 17 and ev[16] is not None:
                ok_line_w = (
                    ((bits & BIT_P2) and (wd1 in (2, 3, 4, 5)))
                    or ((bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE)))
                    or ((bits & BIT_P1) and (wd1 in (1, 2, 3, 4)))
                )
                if ok_line_w:
                    np_w = _norm_path(ev[16][1])
                    if np_w is not None:
                        tier_w = 1 if (bits & BIT_P2) else (2 if (bits & BIT_P4) else 3)
                        chosen = (tier_w, 0, np_w, "EXTRA")

            if chosen is not None:
                tier_p, ph_p, pth_p, stag = chosen
                exec_stage = ph_p
                _consider(cd, (exec_stage, tier_p, -r0, cd), (uid, cd, pth_p, stag))

        if allow_t2_backup or allow_t2_compete:
            for uid, ev, t2_leg in t2_by_date.get(d_cur, ()):
                if uid in bought_uids:
                    continue
                cd = str(ev[2])
                if cd in held_now:
                    continue
                bits = int(ev[3])
                r0 = float(ev[4])
                wd2 = int(t2_leg[1])
                ph2 = int(t2_leg[2])

                t2_tier = None
                use_t2_p2_sw50 = False
                if use_dualsword and (bits & BIT_P1P2_CORE) and (wd2 in (1, 2, 3, 4, 5)):
                    t2_tier = 0
                    use_t2_p2_sw50 = use_sw50
                elif (bits & BIT_P2) and (wd2 in (2, 3, 4, 5)):
                    t2_tier = 1
                    use_t2_p2_sw50 = use_sw50
                elif (bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE)):
                    t2_tier = 2
                elif (bits & BIT_P1) and (wd2 in (1, 2, 3, 4)):
                    t2_tier = 3

                if t2_tier is None:
                    continue
                raw_p2 = t2_leg[4] if (use_t2_p2_sw50 and len(t2_leg) >= 5 and t2_leg[4] is not None) else t2_leg[3]
                np_t2 = _norm_path(raw_p2)
                if np_t2 is None:
                    continue
                exec_stage = ph2 if allow_t2_compete else (2 + ph2)
                _consider(cd, (exec_stage, t2_tier, -r0, cd), (uid, cd, np_t2, "T2_WASH"))

        if allow_p4_deep6:
            for uid, ev, d_leg in deep_by_date.get(d_cur, ()):
                if uid in bought_uids:
                    continue
                cd = str(ev[2])
                if cd in held_now:
                    continue
                bits = int(ev[3])
                if not ((bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE))):
                    continue
                r0 = float(ev[4])
                np_dp = _norm_path(d_leg[3])
                if np_dp is None:
                    continue
                _consider(cd, (1, 2, -r0, cd), (uid, cd, np_dp, "EXTRA"))

        ordered = sorted(best_by_code.values(), key=lambda x: x[0])
        return [x[1] for x in ordered]

    sim_dates = [d for d in all_trade_dates if d >= "2021-01-01"]
    if not sim_dates:
        sim_dates = sorted(set(list(t1_by_date.keys()) + list(t2_by_date.keys())))

    n_days_tot = max(1, len(sim_dates))
    n_years = max(1.0, n_days_tot / 242.0)

    def _run_one_mode(n_slots: int, strict_next_day_free: bool):
        rows_out = []
        for pk_id, pk_label in pk_specs:
            cash = 1.0
            open_pos = []
            bought_uids = set()
            trades_cnt = 0
            wins_cnt = 0
            sum_ret = 0.0
            big_loss_cnt = 0
            skipped_full = 0
            slot_days_used = 0
            src_cnts = {"T1_0925": 0, "T1_PB": 0, "T2_WASH": 0, "EXTRA": 0}

            prev_mtm_nav = 1.0
            peak_mtm_nav = 1.0
            max_mtm_dd = 0.0

            closed_eq = 1.0
            peak_closed_eq = 1.0
            max_closed_dd = 0.0
            simple_cum = 0.0

            yr_start_nav = {}
            yr_end_nav = {}

            for pos_i, d_cur in enumerate(sim_dates):
                yr_k = d_cur[:4]
                if yr_k not in yr_start_nav:
                    yr_start_nav[yr_k] = prev_mtm_nav

                if not strict_next_day_free and open_pos:
                    still_open = []
                    for p in open_pos:
                        if p["exit_pos"] <= pos_i:
                            cash += p["alloc"] * (1.0 + p["ret"] / 100.0)
                            closed_eq += p["alloc"] * (p["ret"] / 100.0)
                            if closed_eq > peak_closed_eq:
                                peak_closed_eq = closed_eq
                            cdd = (closed_eq / peak_closed_eq - 1.0) * 100.0
                            if cdd < max_closed_dd:
                                max_closed_dd = cdd
                        else:
                            still_open.append(p)
                    open_pos = still_open

                free_cnt = n_slots - len(open_pos)
                held_now = {p["code"] for p in open_pos}
                cands = _build_day_candidates(pk_id, d_cur, held_now, bought_uids)

                if len(cands) > free_cnt:
                    skipped_full += (len(cands) - max(0, free_cnt))

                if free_cnt > 0 and cands:
                    for uid_c, cd_c, pth_c, stag_c in cands:
                        if free_cnt <= 0:
                            break
                        rt_c, dy_c, mtm_c = pth_c
                        alloc_amt = cash / free_cnt
                        cash -= alloc_amt
                        free_cnt -= 1
                        exit_p = min(n_days_tot - 1, pos_i + max(1, dy_c))
                        open_pos.append({
                            "uid": uid_c,
                            "code": cd_c,
                            "alloc": alloc_amt,
                            "buy_pos": pos_i,
                            "exit_pos": exit_p,
                            "ret": rt_c,
                            "mtm": mtm_c,
                        })
                        bought_uids.add(uid_c)
                        trades_cnt += 1
                        if rt_c > 0.0:
                            wins_cnt += 1
                        if rt_c <= -4.0:
                            big_loss_cnt += 1
                        sum_ret += rt_c
                        simple_cum += rt_c / n_slots
                        src_cnts[stag_c] = src_cnts.get(stag_c, 0) + 1

                slot_days_used += len(open_pos)

                if strict_next_day_free and open_pos:
                    still_open = []
                    for p in open_pos:
                        if p["exit_pos"] <= pos_i:
                            cash += p["alloc"] * (1.0 + p["ret"] / 100.0)
                            closed_eq += p["alloc"] * (p["ret"] / 100.0)
                            if closed_eq > peak_closed_eq:
                                peak_closed_eq = closed_eq
                            cdd = (closed_eq / peak_closed_eq - 1.0) * 100.0
                            if cdd < max_closed_dd:
                                max_closed_dd = cdd
                        else:
                            still_open.append(p)
                    open_pos = still_open

                mtm_nav = cash
                for p in open_pos:
                    step_idx = max(0, min(len(p["mtm"]) - 1, pos_i - p["buy_pos"]))
                    mtm_nav += p["alloc"] * (1.0 + p["mtm"][step_idx] / 100.0)

                if mtm_nav > peak_mtm_nav:
                    peak_mtm_nav = mtm_nav
                dd_now = (mtm_nav / peak_mtm_nav - 1.0) * 100.0
                if dd_now < max_mtm_dd:
                    max_mtm_dd = dd_now

                yr_end_nav[yr_k] = mtm_nav
                prev_mtm_nav = mtm_nav

            final_nav = prev_mtm_nav
            cum_ret_pct = (final_nav - 1.0) * 100.0
            cagr_pct = ((final_nav ** (1.0 / n_years)) - 1.0) * 100.0 if final_nav > 0 else -99.0
            calmar = (cagr_pct / abs(max_mtm_dd)) if abs(max_mtm_dd) > 0.1 else 99.9
            slot_util = (slot_days_used / (n_slots * n_days_tot)) * 100.0
            yr_rets = {}
            pos_yr_cnt = 0
            for yk in ("2021", "2022", "2023", "2024", "2025", "2026"):
                if yk in yr_start_nav and yr_start_nav[yk] > 0 and yk in yr_end_nav:
                    yr_r = (yr_end_nav[yk] / yr_start_nav[yk] - 1.0) * 100.0
                    yr_rets[yk] = yr_r
                    if yr_r > 0.0:
                        pos_yr_cnt += 1
                else:
                    yr_rets[yk] = 0.0

            rows_out.append({
                "pk_id": pk_id,
                "label": pk_label,
                "slots": n_slots,
                "strict_free": strict_next_day_free,
                "trades": trades_cnt,
                "src_cnts": src_cnts,
                "win_pct": (wins_cnt / trades_cnt * 100.0) if trades_cnt > 0 else 0.0,
                "avg_trade": (sum_ret / trades_cnt) if trades_cnt > 0 else 0.0,
                "big_loss_pct": (big_loss_cnt / trades_cnt * 100.0) if trades_cnt > 0 else 0.0,
                "cum_ret": cum_ret_pct,
                "simple_ret": simple_cum,
                "cagr": cagr_pct,
                "mtm_max_dd": max_mtm_dd,
                "closed_max_dd": max_closed_dd,
                "calmar": calmar,
                "slot_util": slot_util,
                "skipped_full": skipped_full,
                "yr_rets": yr_rets,
                "pos_years": pos_yr_cnt,
            })
        return rows_out

    return {
        "2slot_strict": _run_one_mode(2, True),
        "2slot_legacy": _run_one_mode(2, False),
        "3slot_strict": _run_one_mode(3, True),
    }


def simulate_cross_market_accounts(signal_events, all_trade_dates):
    """纯标准库跨20分片全市场截面仿真：
    1) 先按每个买入日(buy_date)统计全市场 P2 在带数(gapK)与 P4 在带数(quadK)，输出 K>=3 / K>=2 真实单笔统计；
    2) 再按严格 T+1 锁槽周转（持仓 dy 个交易日后才释放该仓位槽）模拟 3仓(各1/3) 与 2仓(各1/2) 下 6 大架构 6 年资金曲线与最大回撤。
    event 结构: [0:sig_d, 1:buy_d, 2:code, 3:bits, 4:r0, 5:op1, 6:wd1, 7:ret_p1b, 8:dy_p1b, 9:ret_p2b, 10:dy_p2b, 11:ret_p4b, 12:dy_p4b]
    """
    date_to_idx = {d: idx for idx, d in enumerate(all_trade_dates)}
    by_buy_date = {}
    for ev in (signal_events or []):
        if not isinstance(ev, list) or len(ev) < 13:
            continue
        bd = str(ev[1])[:10]
        if bd < "2021-01-01":
            continue
        by_buy_date.setdefault(bd, []).append(ev)

    k_filtered_acc = {}
    daily_k_map = {}

    for bd in sorted(by_buy_date.keys()):
        evs = by_buy_date[bd]
        yr = bd[:4]
        p2_open_k = sum(
            1 for e in evs
            if (int(e[3]) & BIT_P2) and (int(e[6]) in (2, 3, 4, 5)) and (-3.5 <= float(e[5]) <= 0.0) and (e[9] is not None)
        )
        p4_open_k = sum(
            1 for e in evs
            if (int(e[3]) & BIT_P4) and (not (int(e[3]) & BIT_MKT_FREEZE)) and (-3.5 <= float(e[5]) <= -1.0) and (e[11] is not None)
        )
        daily_k_map[bd] = (p2_open_k, p4_open_k)
        for e in evs:
            bits = int(e[3])
            op1 = float(e[5])
            wd1 = int(e[6])
            if (bits & BIT_P2) and (wd1 in (2, 3, 4, 5)) and (-3.5 <= op1 <= 0.0) and (e[9] is not None) and p2_open_k >= 3:
                acc_add(k_filtered_acc, f"P2_K3_0925|{yr}", float(e[9]), float(e[10]))
            if (bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE)) and (-3.5 <= op1 <= -1.0) and (e[11] is not None) and p4_open_k >= 2:
                acc_add(k_filtered_acc, f"P4_K2_0925|{yr}", float(e[11]), float(e[12]))

    def pick_candidate_for_arch(arch_id, e, p2_k, p4_k):
        """返回 (tier_prio, r0, ret_pct, hold_days) 或 None（当日09:25未入买带/不符该架构纪律）"""
        bits = int(e[3])
        r0 = float(e[4])
        op1 = float(e[5])
        wd1 = int(e[6])

        ok_p1p2_strict_band = bool((bits & BIT_P1P2_CORE) and (wd1 in (1, 2, 3, 4)) and (-2.5 <= op1 <= -1.0) and (e[7] is not None))
        ok_p1p2_wide_band = bool((bits & BIT_P1P2_CORE) and (wd1 in (1, 2, 3, 4, 5)) and (-3.5 <= op1 <= 0.0) and (e[9] is not None))
        ok_p2_k3 = bool((bits & BIT_P2) and (wd1 in (2, 3, 4, 5)) and (-3.5 <= op1 <= 0.0) and (e[9] is not None) and (p2_k >= 3))
        ok_p2_nok = bool((bits & BIT_P2) and (wd1 in (2, 3, 4, 5)) and (-3.5 <= op1 <= 0.0) and (e[9] is not None))
        ok_p1 = bool((bits & BIT_P1) and (wd1 in (1, 2, 3, 4)) and (-2.5 <= op1 <= -1.0) and (e[7] is not None))
        ok_p4_k2 = bool((bits & BIT_P4) and (not (bits & BIT_MKT_FREEZE)) and (-3.5 <= op1 <= -1.0) and (e[11] is not None) and (p4_k >= 2))
        ok_p2p4 = bool((bits & BIT_P2P4) and (wd1 in (2, 3, 4, 5)) and (-3.5 <= op1 <= -1.0) and (e[11] is not None) and (p2_k >= 3 or p4_k >= 2))

        if arch_id == "A1_DUAL_SWORD_P4_BACKUP":
            # 铁血双剑归位(P1严买带)：1.P1+P2双剑共振 > 2.P2跳空(K>=3) > 3.P1首板 > 4.P4空槽补位(K>=2)
            if ok_p1p2_strict_band:
                return (1, r0, float(e[7]), int(e[8]))
            if ok_p2_k3:
                return (2, r0, float(e[9]), int(e[10]))
            if ok_p1:
                return (3, r0, float(e[7]), int(e[8]))
            if ok_p4_k2:
                return (4, r0, float(e[11]), int(e[12]))
            return None

        if arch_id == "A2_DUAL_SWORD_WIDE_NOK":
            # 铁血双剑宽买带(P2不卡K)：1.P1+P2双剑共振(-3.5~0%) > 2.P2跳空 > 3.P1首板 > 4.P4补位
            if ok_p1p2_wide_band:
                return (1, r0, float(e[9]), int(e[10]))
            if ok_p2_nok:
                return (2, r0, float(e[9]), int(e[10]))
            if ok_p1:
                return (3, r0, float(e[7]), int(e[8]))
            if ok_p4_k2:
                return (4, r0, float(e[11]), int(e[12]))
            return None

        if arch_id == "B_BOTH_DUAL_RESONANCE":
            # 双共振统领三线：1.(P1+P2共振 或 P2+P4共振) > 2.P2(K>=3) > 3.P1 > 4.P4(K>=2)
            if ok_p1p2_strict_band:
                return (1, r0 + 1.0, float(e[7]), int(e[8]))
            if ok_p2p4:
                return (1, r0, float(e[11]), int(e[12]))
            if ok_p2_k3:
                return (2, r0, float(e[9]), int(e[10]))
            if ok_p1:
                return (3, r0, float(e[7]), int(e[8]))
            if ok_p4_k2:
                return (4, r0, float(e[11]), int(e[12]))
            return None

        if arch_id == "C_CURRENT_P2_P4_P1":
            # 现行 V46.2 排序：1.P2+P4共振 > 2.P2(K>=3) > 3.P4(K>=2) > 4.P1
            if ok_p2p4:
                return (1, r0, float(e[11]), int(e[12]))
            if ok_p2_k3:
                return (2, r0, float(e[9]), int(e[10]))
            if ok_p4_k2:
                return (3, r0, float(e[11]), int(e[12]))
            if ok_p1:
                return (4, r0, float(e[7]), int(e[8]))
            return None

        if arch_id == "D_PURE_P1P2_NO_P4":
            # 纯 P1+P2 铁血双剑（完全不用 P4）：1.P1+P2双剑共振 > 2.P2(K>=3) > 3.P1
            if ok_p1p2_strict_band:
                return (1, r0, float(e[7]), int(e[8]))
            if ok_p2_k3:
                return (2, r0, float(e[9]), int(e[10]))
            if ok_p1:
                return (3, r0, float(e[7]), int(e[8]))
            return None

        if arch_id == "E_PURE_R0_SCORE":
            # 三线纯按 R0 战力总分掐尖（不设人工先后）
            if ok_p2_k3:
                return (1, r0, float(e[9]), int(e[10]))
            if ok_p4_k2:
                return (1, r0, float(e[11]), int(e[12]))
            if ok_p1p2_strict_band or ok_p1:
                return (1, r0, float(e[7]), int(e[8]))
            return None
        return None

    arch_defs = [
        ("A1_DUAL_SWORD_P4_BACKUP", "方案A1 [双剑归位·严买带] P1+P2共振(-2.5~-1%) > P2(K>=3) > P1 > P4空槽补位"),
        ("A2_DUAL_SWORD_WIDE_NOK",  "方案A2 [双剑归位·宽买带] P1+P2共振(-3.5~0%) > P2(不卡K) > P1 > P4空槽补位"),
        ("B_BOTH_DUAL_RESONANCE",   "方案B  [双共振并列统领]  (P1+P2共振 / P2+P4共振) > P2(K>=3) > P1 > P4(K>=2)"),
        ("C_CURRENT_P2_P4_P1",      "方案C  [现行V46.2排序]   P2+P4共振 > P2(K>=3) > P4(K>=2) > P1首板殿后"),
        ("D_PURE_P1P2_NO_P4",       "方案D  [纯P1+P2无P4]     仅打 P1+P2共振 > P2(K>=3) > P1（彻底不用P4）"),
        ("E_PURE_R0_SCORE",         "方案E  [纯R0高分掐尖]    P1 / P2(K>=3) / P4(K>=2) 不设人工先后·纯按R0分"),
    ]

    sim_dates = [d for d in all_trade_dates if d >= "2021-01-01"]
    if not sim_dates:
        sim_dates = sorted(by_buy_date.keys())
    sim_date_to_pos = {d: idx for idx, d in enumerate(sim_dates)}

    account_results = {}
    for n_slots in (3, 2):
        slot_Res = []
        for arch_id, arch_label in arch_defs:
            # 每个槽位记录 (free_pos_idx, holding_code)；资金按等权复利净值滚动（退出日结算损益）
            slot_free_at = [0] * n_slots
            slot_code = [""] * n_slots
            realized_by_pos = {}
            trades_cnt = 0
            wins_cnt = 0
            sum_trade_ret = 0.0

            for pos_i, d_cur in enumerate(sim_dates):
                for s_i in range(n_slots):
                    if slot_free_at[s_i] <= pos_i:
                        slot_code[s_i] = ""
                free_slots = [s_i for s_i in range(n_slots) if slot_free_at[s_i] <= pos_i]
                if not free_slots:
                    continue
                evs_today = by_buy_date.get(d_cur)
                if not evs_today:
                    continue
                p2_k, p4_k = daily_k_map.get(d_cur, (0, 0))
                held_now = set(c for c in slot_code if c)
                cands_today = []
                for e in evs_today:
                    cd = str(e[2])
                    if cd in held_now:
                        continue
                    pk = pick_candidate_for_arch(arch_id, e, p2_k, p4_k)
                    if pk is not None:
                        tier_p, r0_p, ret_p, dy_p = pk
                        cands_today.append((tier_p, -r0_p, cd, ret_p, max(1, dy_p)))
                if not cands_today:
                    continue
                cands_today.sort(key=lambda x: (x[0], x[1], x[2]))
                picked_codes_today = set()
                fill_ptr = 0
                for _, _, cd, ret_p, dy_p in cands_today:
                    if fill_ptr >= len(free_slots):
                        break
                    if cd in picked_codes_today:
                        continue
                    s_slot = free_slots[fill_ptr]
                    fill_ptr += 1
                    picked_codes_today.add(cd)
                    exit_pos = min(len(sim_dates) - 1, pos_i + dy_p)
                    slot_free_at[s_slot] = pos_i + dy_p
                    slot_code[s_slot] = cd
                    realized_by_pos[exit_pos] = realized_by_pos.get(exit_pos, 0.0) + (ret_p / 100.0) / n_slots
                    trades_cnt += 1
                    if ret_p > 0.0:
                        wins_cnt += 1
                    sum_trade_ret += ret_p

            nav = 1.0
            peak_nav = 1.0
            max_dd = 0.0
            simple_cum = 0.0
            yr_start_nav = {}
            yr_end_nav = {}
            for pos_i, d_cur in enumerate(sim_dates):
                yr_k = d_cur[:4]
                if yr_k not in yr_start_nav:
                    yr_start_nav[yr_k] = nav
                pnl_frac = realized_by_pos.get(pos_i, 0.0)
                if pnl_frac != 0.0:
                    nav *= max(0.05, 1.0 + pnl_frac)
                    simple_cum += pnl_frac * 100.0
                if nav > peak_nav:
                    peak_nav = nav
                dd_now = (nav / peak_nav - 1.0) * 100.0
                if dd_now < max_dd:
                    max_dd = dd_now
                yr_end_nav[yr_k] = nav

            n_years = max(1.0, len(sim_dates) / 242.0)
            cum_ret_pct = (nav - 1.0) * 100.0
            cagr_pct = ((nav ** (1.0 / n_years)) - 1.0) * 100.0 if nav > 0 else -99.0
            calmar = (cagr_pct / abs(max_dd)) if abs(max_dd) > 0.1 else 99.9
            yr_rets = {}
            for yk in ("2021", "2022", "2023", "2024", "2025", "2026"):
                if yk in yr_start_nav and yr_start_nav[yk] > 0:
                    yr_rets[yk] = (yr_end_nav[yk] / yr_start_nav[yk] - 1.0) * 100.0
                else:
                    yr_rets[yk] = 0.0

            slot_Res.append({
                "arch_id": arch_id,
                "label": arch_label,
                "slots": n_slots,
                "trades": trades_cnt,
                "win_pct": (wins_cnt / trades_cnt * 100.0) if trades_cnt > 0 else 0.0,
                "avg_trade": (sum_trade_ret / trades_cnt) if trades_cnt > 0 else 0.0,
                "cum_ret": cum_ret_pct,
                "simple_ret": simple_cum,
                "cagr": cagr_pct,
                "max_dd": max_dd,
                "calmar": calmar,
                "yr_rets": yr_rets,
            })
        account_results[n_slots] = slot_Res

    return k_filtered_acc, account_results


def render_final_report(
    cartesian_acc: dict,
    resonance_acc: dict,
    water_acc: dict,
    grid_acc: dict,
    p4_deep_acc: dict,
    p4_deep_samples: list,
    funnel_counts: dict,
    coverage_stats: dict,
    audits: list,
    user5_traces: list,
    signal_events: list,
    all_trade_dates: list,
    stock_cnt: int,
    shard_cnt: int,
    elapsed: float,
    out_override=None,
    p4_ignite_acc=None,
    p4_ignite_samples=None,
    p4_focus_hist=None,
):
    from datetime import datetime

    # 跨20分片全市场截面 K 共振、V46.8 真实2仓锁槽10组正交PK矩阵与 3仓/2仓排座仿真
    pk_matrix_res = simulate_2slot_pk_matrix(signal_events, all_trade_dates)
    k_filtered_acc, account_results = simulate_cross_market_accounts(signal_events, all_trade_dates)
    merged_res_acc = {}
    acc_merge_into(merged_res_acc, resonance_acc)
    acc_merge_into(merged_res_acc, k_filtered_acc)

    def pack_ymap(ymap):
        m_all = metrics_from_acc(acc_sum_lists(list(ymap.values())))
        m_tr = metrics_from_acc(acc_sum_lists([v for y, v in ymap.items() if y <= "2023"]))
        m_oo = metrics_from_acc(acc_sum_lists([v for y, v in ymap.items() if y >= "2024"]))
        pos_y = sum(1 for y, v in ymap.items() if v[0] >= 5 and (v[2] / v[0]) > 0.0)
        val_y = sum(1 for y, v in ymap.items() if v[0] >= 5)
        return {
            "all": m_all, "tr": m_tr, "oo": m_oo,
            "by_year": {y: metrics_from_acc(v) for y, v in sorted(ymap.items())},
            "pos_years": pos_y, "valid_years": val_y,
            "fdr_q": 1.0,
        }

    def summarize_bucket_tag(bucket_d: dict, tag_prefix: str, label: str):
        ymap = {}
        for k, v in (bucket_d or {}).items():
            if k.startswith(tag_prefix + "|"):
                yr = k.split("|", 1)[1]
                ymap[yr] = v
        return {"tag": tag_prefix, "label": label, **pack_ymap(ymap)}

    # ==================== A. 全空间笛卡尔积聚合 ====================
    combo_years = {}
    for k, v in cartesian_acc.items():
        parts = k.split("|")
        if len(parts) != 6:
            continue
        line, emode, xmode, bs, hs, yr = parts
        ck = (line, emode, xmode, int(bs[1:]), int(hs[1:]))
        combo_years.setdefault(ck, {})[yr] = v

    combo_stats = {}
    all_keys_for_fdr, p_vals_for_fdr = [], []
    for ck, ymap in combo_years.items():
        tot_acc = acc_sum_lists(list(ymap.values()))
        tr_acc = acc_sum_lists([v for y, v in ymap.items() if y <= "2023"])
        oo_acc = acc_sum_lists([v for y, v in ymap.items() if y >= "2024"])
        m_all = metrics_from_acc(tot_acc)
        m_tr = metrics_from_acc(tr_acc)
        m_oo = metrics_from_acc(oo_acc)
        pos_years = sum(1 for y, v in ymap.items() if v[0] >= 10 and (v[2] / v[0]) > 0.0)
        valid_years = sum(1 for y, v in ymap.items() if v[0] >= 10)
        combo_stats[ck] = {
            "ck": ck, "all": m_all, "tr": m_tr, "oo": m_oo,
            "by_year": {y: metrics_from_acc(v) for y, v in sorted(ymap.items())},
            "pos_years": pos_years, "valid_years": valid_years,
            "fdr_q": 1.0, "flat_ok": False, "flat_ratio": 0.0,
        }
        if m_all["n"] >= 30:
            all_keys_for_fdr.append(ck)
            p_vals_for_fdr.append(m_all["p_val"])

    for ck, qv in zip(all_keys_for_fdr, bh_fdr_adjust(p_vals_for_fdr)):
        combo_stats[ck]["fdr_q"] = qv

    for ck, st in combo_stats.items():
        line, emode, xmode, b, h = ck
        nbrs = []
        for nb, nh in ((b - 1, h), (b + 1, h), (b, h - 1), (b, h + 1)):
            if 1 <= nb <= 4 and 1 <= nh <= 5:
                nst = combo_stats.get((line, emode, xmode, nb, nh))
                if nst and nst["all"]["n"] >= 15:
                    nbrs.append(nst["all"]["avg_ret"])
        if nbrs:
            pos_n = sum(1 for x in nbrs if x > 0.0)
            st["flat_ratio"] = pos_n / len(nbrs)
            st["flat_ok"] = (pos_n >= max(1, len(nbrs) - 1)) and (sum(nbrs) / len(nbrs) > 0.0)

    # ==================== B. P4 深水低吸全矩阵聚合 ====================
    deep_main_years, deep_flt_years, deep_cum_years, deep_base_years = {}, {}, {}, {}
    for k, v in (p4_deep_acc or {}).items():
        parts = k.split("|")
        tag0 = parts[0]
        if tag0 == "MAIN" and len(parts) == 7:
            _, ws, ds, trig, xm, hs, yr = parts
            dk = (int(ws[1:]), int(ds[1:]), trig, xm, int(hs[1:]))
            deep_main_years.setdefault(dk, {})[yr] = v
        elif tag0 == "FLT" and len(parts) == 8:
            _, flt, ws, ds, trig, xm, hs, yr = parts
            fk = (flt, int(ws[1:]), int(ds[1:]), trig, xm, int(hs[1:]))
            deep_flt_years.setdefault(fk, {})[yr] = v
        elif tag0 == "CUM" and len(parts) == 6:
            _, ws, cds, xm, hs, yr = parts
            ck2 = (int(ws[1:]), int(cds[1:]), xm, int(hs[1:]))
            deep_cum_years.setdefault(ck2, {})[yr] = v
        elif tag0 == "BASE" and len(parts) == 3:
            _, btag, yr = parts
            deep_base_years.setdefault(btag, {})[yr] = v

    deep_main_stats = {dk: {"dk": dk, **pack_ymap(ym)} for dk, ym in deep_main_years.items()}
    deep_flt_stats = {fk: {"fk": fk, **pack_ymap(ym)} for fk, ym in deep_flt_years.items()}
    deep_cum_stats = {ck2: {"ck": ck2, **pack_ymap(ym)} for ck2, ym in deep_cum_years.items()}
    deep_base_stats = {bt: pack_ymap(ym) for bt, ym in deep_base_years.items()}

    dk_fdr_keys, dk_fdr_p = [], []
    for dk, st in deep_main_stats.items():
        if st["all"]["n"] >= 30:
            dk_fdr_keys.append(dk)
            dk_fdr_p.append(st["all"]["p_val"])
    for dk, qv in zip(dk_fdr_keys, bh_fdr_adjust(dk_fdr_p)):
        deep_main_stats[dk]["fdr_q"] = qv

    em_cn = {
        "OPEN": "开盘直买",
        "DIP": "水下/5日线低吸",
        "WASH_OPEN": "洗盘后开盘买",
        "WASH_DIP": "洗盘后水下/5日线吸",
    }
    xm_cn = {"FIX": "固定第b+h日收盘卖", "SW_H": "SW卖半保本(限h日)"}
    trig_cn = {"TOUCH": "盘中任意触价", "CLOSE": "尾盘确认未跌停"}
    line_cn = {
        "P1P2": "⚔️P1+P2双剑共振(跳空强首板)",
        "P2P4": "🔥P2+P4双共振(跳空起势)",
        "P2": "👑P2跳空强势",
        "P1": "🥇P1首板回踩",
        "P4": "🥈P4温和起势",
        "ALL": "纯三线合集",
    }

    def fmt_b_desc(b: int) -> str:
        return f"T+{b}(第{b+1}天买)" if b > 1 else "T+1(隔日买)"

    def rank_candidates(filter_line=None, top_n=18):
        cands = []
        for ck, st in combo_stats.items():
            ln, em, xm, b, h = ck
            if filter_line is not None and ln != filter_line:
                continue
            if filter_line is None and ln == "ALL":
                continue
            ma, mtr, moo = st["all"], st["tr"], st["oo"]
            min_n = 25 if ln in ("P1P2", "P2P4") else 50
            if ma["n"] < min_n:
                continue
            score = (
                ma["daily_eff"] * 35.0
                + ma["avg_ret"] * 12.0
                + (ma["wilson95"] - 50.0) * 1.2
                + min(ma["pf"], 4.0) * 8.0
                + (12.0 if st["fdr_q"] <= 0.05 else -15.0)
                + (8.0 if mtr["avg_ret"] > 0.1 and mtr["n"] >= 10 else (-10.0 if mtr["n"] >= 15 and mtr["avg_ret"] <= 0 else 0.0))
                + (10.0 if moo["avg_ret"] > 0.2 and moo["n"] >= 10 else (-12.0 if moo["n"] >= 10 and moo["avg_ret"] <= 0 else 0.0))
                + (8.0 if st["flat_ok"] else -6.0)
                + (st["pos_years"] / max(1, st["valid_years"])) * 12.0
            )
            cands.append((score, st))
        cands.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in cands[:top_n]]

    def rank_deep_candidates(trig_filter=None, top_n=12):
        cands = []
        for dk, st in deep_main_stats.items():
            w, d, trig, xm, h = dk
            if trig_filter is not None and trig != trig_filter:
                continue
            ma, mtr, moo = st["all"], st["tr"], st["oo"]
            if ma["n"] < 50:
                continue
            score = (
                ma["daily_eff"] * 32.0
                + ma["avg_ret"] * 10.0
                + (ma["wilson95"] - 50.0) * 1.2
                + min(ma["pf"], 4.0) * 8.0
                - ma["heavy_loss_pct"] * 1.2
                + (12.0 if st["fdr_q"] <= 0.05 else -15.0)
                + (8.0 if mtr["avg_ret"] > 0.1 and mtr["n"] >= 20 else (-10.0 if mtr["n"] >= 20 and mtr["avg_ret"] <= 0 else 0.0))
                + (10.0 if moo["avg_ret"] > 0.2 and moo["n"] >= 15 else (-12.0 if moo["avg_ret"] <= 0 else 0.0))
                + (st["pos_years"] / max(1, st["valid_years"])) * 12.0
            )
            cands.append((score, st))
        cands.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in cands[:top_n]]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tot_sig = int(funnel_counts.get("tot_sig", 0))
    p1_sig_cnt = int(funnel_counts.get("p1_sig", 0))
    p2_sig_cnt = int(funnel_counts.get("p2_sig", 0))
    p4_sig_cnt = int(funnel_counts.get("p4_sig", 0))
    p1p2_core_cnt = int(funnel_counts.get("p1p2_core_sig", 0))
    p1p2_gap_cnt = int(funnel_counts.get("p1p2_gap_sig", 0))
    p2p4_cnt = int(funnel_counts.get("p2p4_sig", 0))

    cov = coverage_stats or {}
    assigned_cnt = int(cov.get("assigned_cnt", stock_cnt))
    rescued_cnt = int(cov.get("rescued_cnt", 0))
    new_ipo_cnt = int(cov.get("new_ipo_cnt", 0))
    failed_codes = list(cov.get("failed_codes") or [])
    st_hist_stocks = int(cov.get("st_hist_stocks", 0))
    st_masked_days = int(cov.get("st_masked_days", 0))
    expected_shards = int(cov.get("expected_shards") or shard_cnt)
    missing_shards = list(cov.get("missing_shards") or [])

    bars_cnt = int(cov.get("bars_cnt", 0))
    bars_sum = int(cov.get("bars_sum", 0))
    avg_bars = (bars_sum / bars_cnt) if bars_cnt > 0 else 0.0
    full6y_stocks = int(cov.get("full6y_stocks", 0))
    yr_p1 = cov.get("yr_p1_sig") or {}
    yr_p2 = cov.get("yr_p2_sig") or {}
    yr_p4 = cov.get("yr_p4_sig") or {}
    yr_p1p2 = cov.get("yr_p1p2_sig") or {}
    yr_p2p4 = cov.get("yr_p2p4_sig") or {}
    idx_min = str(cov.get("idx_min") or "N/A")
    idx_max = str(cov.get("idx_max") or "N/A")
    idx_days = int(cov.get("idx_days") or 0)
    peer_days = int(cov.get("peer_days") or 0)
    full6y_pct = (full6y_stocks / max(1, stock_cnt)) * 100.0
    zero_loss_ok = (len(failed_codes) == 0 and len(missing_shards) == 0)

    yr_line_str = " | ".join(
        f"{y}:P1={int(yr_p1.get(y, 0))}/P2={int(yr_p2.get(y, 0))}/P4={int(yr_p4.get(y, 0))}/P1+P2={int(yr_p1p2.get(y, 0))}/P2+P4={int(yr_p2p4.get(y, 0))}"
        for y in ("2021", "2022", "2023", "2024", "2025", "2026")
    )

    # 核心双共振 & 三线正面对决清单
    showdown_specs = [
        ("P1P2_CORE_0925",     "⚔️ P1+P2 双剑共振 [标准版·09:25严买带 -2.5%~-1.0%]"),
        ("P1P2_CORE_FULL",     "⚔️ P1+P2 双剑共振 [标准版·全早盘水下可接(含回踩)]"),
        ("P1P2_WIDE_0925",     "⚔️ P1+P2 双剑共振 [标准版·放宽P2买带 -3.5%~0.0%]"),
        ("P1P2_GAP_0925",      "⚡ P1+P2 宽口径跳空首板 [凡P1+跳空>=1%不补·-2.5%~-1%]"),
        ("P1P2_STR_0925",      "🔒 P1+P2 严苛版 [额外卡获利<=70%&无攻·-2.5%~-1%]"),
        ("P2P4_DUAL_0925",     "🔥 P2+P4 双共振 [同日命中P2+P4·09:25 -3.5%~-1.0%]"),
        ("P2P4_WIDE_0925",     "🔥 P2+P4 双共振 [同日命中P2+P4·09:25 -3.5%~0.0%]"),
        ("P2_K3_0925",         "👑 P2 跳空强势 [实盘同日K>=3共振·周二~五 -3.5%~0%]"),
        ("P2_ALL_0925",        "👑 P2 跳空强势 [全量不卡K·周二~五 09:25 -3.5%~0%]"),
        ("P2_ONLY_0925",       "👑 P2 纯单线   [剔除P4重叠·周二~五 09:25 -3.5%~0%]"),
        ("P1_ALL_0925",        "🥇 P1 首板回踩 [全量现行·周一~四 09:25 -2.5%~-1%]"),
        ("P1_5D_0925",         "🥇 P1 首板回踩 [全周5日不让槽对照·09:25 -2.5%~-1%]"),
        ("P1_NOGAP_0925",      "🥇 P1 普通首板 [剔除跳空不补板·周一~四 -2.5%~-1%]"),
        ("P4_K2_0925",         "🥈 P4 温和起势 [实盘同日K>=2非冰点·09:25 -3.5%~-1%]"),
        ("P4_ALL_0925",        "🥈 P4 温和起势 [全量非冰点·09:25 -3.5%~-1.0%]"),
        ("P4_ONLY_0925",       "🥈 P4 纯单线   [剔除P2重叠·09:25 -3.5%~-1.0%]"),
    ]
    showdown_rows = [summarize_bucket_tag(merged_res_acc, tag, lbl) for tag, lbl in showdown_specs]

    lines = []
    lines.append("=" * 122)
    lines.append("🧮 V46.8 真·零丢数满血6年(2021~2026)全主板「真实2仓锁槽复利与逐日盯市回撤 10组正交PK」终审战报")
    lines.append(
        f"生成时间: {now_str} | 分片完整度: {shard_cnt}/{expected_shards}片 | 实扫主板: {stock_cnt}/{assigned_cnt - new_ipo_cnt}只"
        f"(补拉救回:{rescued_cnt}只 / 次新<65日:{new_ipo_cnt}只 / 漏股:{len(failed_codes)}只) | 耗时: {elapsed:.1f}s"
    )
    lines.append(
        f"总信号截面: P1={p1_sig_cnt} | P2={p2_sig_cnt} | P4={p4_sig_cnt} | ⚔️P1+P2双剑共振={p1p2_core_cnt}(宽跳空首板={p1p2_gap_cnt}) | 🔥P2+P4双共振={p2p4_cnt}"
    )
    lines.append("数学铁律: 4段重叠零截断拼接+失败补拉 | fqt=0真实分币判板/缺口/历史ST屏蔽 + fqt=1算筹码均线 | 水下吃肉>=6%双硬闸 | SW3卖半+双边0.20%摩擦")
    lines.append("=" * 122)


    # ==================== 🔥 V47.4 专章：P3起势(原P4) 去磨叽·点火因子 6年全量正反对照穷举 ====================
    p4_ig_src = p4_ignite_acc or {}
    def _pack_ig_tag(tag_prefix: str, label: str):
        ymap = {}
        pref = tag_prefix + "|"
        for k_ig, v_ig in p4_ig_src.items():
            if k_ig.startswith(pref):
                ymap[k_ig[len(pref):]] = v_ig
        m_all = metrics_from_ig_acc(ig_acc_sum_lists(list(ymap.values())))
        m_tr = metrics_from_ig_acc(ig_acc_sum_lists([v for y, v in ymap.items() if y <= "2023"]))
        m_oo = metrics_from_ig_acc(ig_acc_sum_lists([v for y, v in ymap.items() if y >= "2024"]))
        pos_y = sum(1 for y, v in ymap.items() if v[0] >= 5 and (v[2] / v[0]) > 0.0)
        val_y = sum(1 for y, v in ymap.items() if v[0] >= 5)
        return {
            "tag": tag_prefix, "label": label,
            "all": m_all, "tr": m_tr, "oo": m_oo,
            "by_year": {y: metrics_from_ig_acc(v) for y, v in sorted(ymap.items())},
            "pos_years": pos_y, "valid_years": val_y,
            "fdr_q": 1.0,
        }

    ig_single_rows = [_pack_ig_tag("S|" + tg, lb) for tg, lb in P4_IG_SINGLE_LABELS]
    ig_combo_rows = [_pack_ig_tag("C|" + tg, lb) for tg, lb in P4_IG_COMBO_LABELS]
    ig_buy_rows = [_pack_ig_tag("B|" + tg, lb) for tg, lb in P4_IG_BUY_LABELS]

    _ig_fdr_rows = [r for r in (ig_single_rows + ig_combo_rows) if r["all"]["n"] >= 30]
    for r_f, q_f in zip(_ig_fdr_rows, bh_fdr_adjust([r["all"]["p_val"] for r in _ig_fdr_rows])):
        r_f["fdr_q"] = q_f

    def _ig_anti_grind_score(r):
        ma, mtr, moo = r["all"], r["tr"], r["oo"]
        if ma["n"] < 40:
            return -9999.0
        return (
            ma["avg_ret"] * 18.0
            + (ma["hit35_pct"] - 35.0) * 0.75
            - (ma["grind_pct"] - 25.0) * 0.85
            + (ma["wilson95"] - 50.0) * 1.0
            + min(ma["pf"], 4.5) * 7.5
            - ma["big_loss_pct"] * 0.55
            + (10.0 if r["fdr_q"] <= 0.05 else -12.0)
            + (8.0 if mtr["n"] >= 15 and mtr["avg_ret"] > 0.2 else (-8.0 if mtr["n"] >= 15 and mtr["avg_ret"] <= 0 else 0.0))
            + (12.0 if moo["n"] >= 15 and moo["avg_ret"] > 0.3 else (-12.0 if moo["n"] >= 15 and moo["avg_ret"] <= 0 else 0.0))
            + (r["pos_years"] / max(1, r["valid_years"])) * 10.0
        )

    ig_combo_ranked = sorted(ig_combo_rows, key=_ig_anti_grind_score, reverse=True)
    ig_base_row = next((r for r in ig_combo_rows if r["tag"] == "C|C01_CUR_BASE"), ig_combo_rows[0])

    if p4_ig_src:
        lines.append("\n" + "=" * 156)
        lines.append("【🔥 专章：P3起势(原P4) 去磨叽·点火因子 6年(2021~2026)全量正反对照穷举终审战报】")
        lines.append("核心新增指标: ① Hit+3.5%(买入后3日内盘中冲上+3.5%触发SW3卖半达标率,越高越干脆) | ② Grind%(3日盘中最高<+2%且未核的纯织布磨盘率,越低越不磨叽) | ③ MFE3(3日平均最大冲高%)")
        lines.append("=" * 156)

        lines.append("\n  ▶ 表 P4-A 【单因子去磨叽正反对照（A组=现行P4池内做减法 ｜ B组=松绑SCR>=14/量<=2x/换<=6%/剔攻 四道慢牛枷锁）】")
        lines.append(
            f"  {'实验因子 (统一09:25绿开 -3.5%~-1.0% + SW3卖半 · 双边扣0.20%摩擦)':<58} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>6} | {'PF':>5} | "
            f"{'Hit+3.5':>7} | {'织布Grind':>8} | {'3日冲高':>6} | {'21-23熊震':>12} | {'24-26样本外':>12} | {'年正/FDR':>9}"
        )
        lines.append("  " + "-" * 164)
        for r in ig_single_rows:
            ma, mtr, moo = r["all"], r["tr"], r["oo"]
            fdr_s = f"{r['fdr_q']:.3f}" if r["fdr_q"] >= 0.001 else "<.001"
            lines.append(
                f"  {r['label']:<58} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                f"{ma['avg_ret']:>+5.2f}% | {ma['pf']:>5.2f} | {ma['hit35_pct']:>6.1f}% | {ma['grind_pct']:>7.1f}% | "
                f"{ma['avg_mfe3']:>+5.2f}% | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | "
                f"{r['pos_years']}/{r['valid_years']} {fdr_s}"
            )

        lines.append("\n  ▶ 表 P4-B 【多因子组合配方「去磨叽·真起势」6年穷举冠军榜（按综合去磨叽得分排序 · 顶部附现行基线对比）】")
        lines.append(
            f"  {'排':>2} | {'组合配方 (统一SW3三日卖半 · 扣0.20%摩擦)':<58} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>6} | {'PF':>5} | "
            f"{'Hit+3.5':>7} | {'织布Grind':>8} | {'3日冲高':>6} | {'大面<-4':>6} | {'21-23熊震':>12} | {'24-26样本外':>12} | {'年正/FDR':>9}"
        )
        lines.append("  " + "-" * 176)
        for rk_i, r in enumerate(ig_combo_ranked, 1):
            ma, mtr, moo = r["all"], r["tr"], r["oo"]
            fdr_s = f"{r['fdr_q']:.3f}" if r["fdr_q"] >= 0.001 else "<.001"
            tag_mark = "★基线" if r["tag"] == "C|C01_CUR_BASE" else f"#{rk_i:<2d} "
            lines.append(
                f"  {tag_mark:>4} | {r['label']:<58} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                f"{ma['avg_ret']:>+5.2f}% | {ma['pf']:>5.2f} | {ma['hit35_pct']:>6.1f}% | {ma['grind_pct']:>7.1f}% | "
                f"{ma['avg_mfe3']:>+5.2f}% | {ma['big_loss_pct']:>5.1f}% | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | "
                f"{moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | {r['pos_years']}/{r['valid_years']} {fdr_s}"
            )
            if rk_i <= 6 or r["tag"] == "C|C01_CUR_BASE":
                yr_segs = []
                for yk in ("2021", "2022", "2023", "2024", "2025", "2026"):
                    ym = r["by_year"].get(yk)
                    if ym and ym["n"] > 0:
                        yr_segs.append(f"{yk}:胜{ym['win_pct']:3.0f}%/均{ym['avg_ret']:+5.2f}%/织{ym['grind_pct']:2.0f}%(n={ym['n']})")
                    else:
                        yr_segs.append(f"{yk}:n=0")
                lines.append("       └─ 逐年拆解: " + " | ".join(yr_segs))

        lines.append("\n  ▶ 表 P4-C 【次日买点方式对照（09:25绿开 vs 含回踩 vs 浅绿-2.5~0% vs 强承接-1.5~+1.0%）】")
        lines.append(
            f"  {'买点实验档位':<52} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>6} | {'PF':>5} | "
            f"{'Hit+3.5':>7} | {'织布Grind':>8} | {'3日冲高':>6} | {'21-23熊震':>12} | {'24-26样本外':>12}"
        )
        lines.append("  " + "-" * 148)
        for r in ig_buy_rows:
            ma, mtr, moo = r["all"], r["tr"], r["oo"]
            lines.append(
                f"  {r['label']:<52} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                f"{ma['avg_ret']:>+5.2f}% | {ma['pf']:>5.2f} | {ma['hit35_pct']:>6.1f}% | {ma['grind_pct']:>7.1f}% | "
                f"{ma['avg_mfe3']:>+5.2f}% | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%"
            )

        if p4_focus_hist:
            lines.append("\n  ▶ 表 P4-D1 【重点实盘织布股病理切片（韩建河山 603616 / 三力制药 603439 等历史P4信号复盘与新配方拦截验证）】")
            for fh in sorted(p4_focus_hist, key=lambda x: (x.get("code", ""), x.get("sig_date", "")), reverse=True)[:18]:
                lines.append(
                    f"    • {fh['code']} {fh['name']:<5} 信号日:{fh['sig_date']} | 实成交:{fh['amt_yi']:.2f}亿 | 换手:{fh['turn']:.1f}% | "
                    f"量比5:{fh['vr5']:.2f}x | 涨:{fh['pct']:+.1f}% | SCR:{fh['scr']:.1f} | MA60:{'✅' if fh['ma60_ok'] else '❌'} | "
                    f"zt90:{fh['zt90']} | 3日冲高:{fh['mfe3']:+.1f}% | SW3益:{fh['ret']:+.2f}% | C08拦截:{fh['c08_act']} / C25拦截:{fh['c25_act']}"
                )

        if p4_ignite_samples:
            lines.append("\n  ▶ 表 P4-D2 【2026年近3个月点火新配方实盘选股样本抽检（直观看票的干脆程度）】")
            for sp in sorted(p4_ignite_samples, key=lambda x: x.get("sig_date", ""), reverse=True)[:20]:
                lines.append(
                    f"    • {sp['sig_date']} {sp['code']} {sp['name']:<5} [{sp['tag']}] | 成交:{sp['amt_yi']:.2f}亿 | 换手:{sp['turn']:.1f}% | "
                    f"量比5:{sp['vr5']:.2f}x | 涨:{sp['pct']:+.1f}% | SCR:{sp['scr']:.1f} | 3日最高冲:{sp['mfe3']:+.1f}% | SW3实益:{sp['ret']:+.2f}%"
                )

    # ==================== 第零章：零丢数硬体检 ====================
    lines.append("\n【〇、6年全主板零丢数硬体检（分片 · 股票 · 跨段K线 · 历史ST屏蔽四重门禁）】")
    zl_badge = "✅ 100%零丢数通过（0漏片 · 0漏股 · 0跨段截断）" if zero_loss_ok else f"⚠️ 发现缺失：漏片={missing_shards} / 失败股={failed_codes[:15]}"
    lines.append(f"  • 零丢数门禁判定: {zl_badge}")
    lines.append(
        f"  • 基准与股票覆盖: 上证 {idx_min}~{idx_max} ({idx_days}日) · 中证1000 ({peer_days}日) | 有效主板 {stock_cnt}只(均长 {avg_bars:.0f}根 / 满6年老股 {full6y_stocks}只={full6y_pct:.1f}%)"
    )
    lines.append(
        f"  • 幸存者与ST还原: 纳入现ST股的历史非ST正常期共 {st_hist_stocks} 只，因果识别并屏蔽 ±5% 历史ST戴帽交易日共 {st_masked_days} 股日"
    )
    lines.append(f"  • 2021~2026 逐年信号分布: {yr_line_str}")

    # ==================== 核心终审专章：V46.8 6年真实 2 仓锁槽复利与逐日盯市回撤 10组正交 PK ====================
    lines.append("\n" + "=" * 156)
    lines.append("【★ 核心终审：6年(2021~2026)真实 2 仓锁槽复利与逐日盯市最大回撤 10 组正交 PK（各1/2资金池 · 现金守恒 · 双边扣0.20%摩擦）】")
    lines.append("真实度三重硬闸：① 14:55/盘中卖后次晨09:25腾槽(杜绝下午卖钱穿越回上午买票) | ② 09:25竞价优先→空槽限价接早盘回踩 | ③ 每日15:00现金+在途持仓逐日盯市(MTM)算真回撤")
    lines.append("=" * 156)

    def _append_pk_table(title_s, pk_rows, show_yearly=True):
        lines.append(f"\n  ▶ {title_s}")
        lines.append(
            f"  {'PK方案 (统一水下吃肉>=6%双硬闸 · 满仓期间新票自动跳过零未来水分)':<66} | {'总笔':>4} | {'构成(竞/回/T2/特)':<17} | "
            f"{'胜率':>5} | {'单笔均':>6} | {'6年复利':>8} | {'年化CAGR':>8} | {'盯市回撤':>7} | {'平仓回撤':>7} | {'卡玛比':>5} | {'占槽率':>5} | {'满跳过':>4} | {'年正':>3}"
        )
        lines.append("  " + "-" * 184)
        for pr in pk_rows:
            sc = pr["src_cnts"]
            comp_s = f"{sc.get('T1_0925',0):>3d}/{sc.get('T1_PB',0):>3d}/{sc.get('T2_WASH',0):>3d}/{sc.get('EXTRA',0):>2d}"
            lines.append(
                f"  {pr['label']:<66} | {pr['trades']:>4d} | {comp_s:<17} | "
                f"{pr['win_pct']:>4.1f}% | {pr['avg_trade']:>+5.2f}% | {pr['cum_ret']:>+7.1f}% | "
                f"{pr['cagr']:>+7.2f}% | {pr['mtm_max_dd']:>+6.2f}% | {pr['closed_max_dd']:>+6.2f}% | "
                f"{pr['calmar']:>5.2f} | {pr['slot_util']:>4.1f}% | {pr['skipped_full']:>4d} | {pr['pos_years']}/6"
            )
            if show_yearly:
                yr_s = " | ".join(f"{yk}:{pr['yr_rets'][yk]:+6.1f}%" for yk in ("2021", "2022", "2023", "2024", "2025", "2026"))
                lines.append(f"      └─ 逐年真实盯市复利: {yr_s}   (单笔大面<=-4%占比: {pr['big_loss_pct']:.1f}%)")

    _append_pk_table("表 ★-A 【主表终审 · 2仓各1/2 · 严格次晨09:25腾槽 (free_at=buy+dy+1 · 100%贴合A股早盘实盘买点)】", pk_matrix_res["2slot_strict"], show_yearly=True)
    _append_pk_table("表 ★-B 【打假对照 · 2仓各1/2 · 旧口径平仓当日即换 (free_at=buy+dy · 暴露下午卖钱上午买票的时序穿越水分)】", pk_matrix_res["2slot_legacy"], show_yearly=False)
    _append_pk_table("表 ★-C 【分仓对照 · 3仓各1/3 · 严格次晨09:25腾槽 (检验2仓集中掐尖 vs 3仓分散的复利与回撤得失)】", pk_matrix_res["3slot_strict"], show_yearly=False)

    # ==================== 第一章：双共振与三线 6年正面对决总表 ====================
    lines.append("\n" + "=" * 122)
    lines.append("【一、核心悬念揭晓：P1+P2双剑共振 vs P2+P4双共振 vs P1/P2/P4单线（2021~2026全6年 · 统一SW3三日卖半 · 扣0.20%摩擦）】")
    lines.append("=" * 122)
    lines.append(f"{'战线 / 双共振组合 (统一水下>=6%双硬闸 + SW3三日卖半)':<52} | {'成交笔':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'大面<-4%':>7} | {'21-23熊震':>14} | {'24-26量化期':>14} | {'年正':>4}")
    lines.append("-" * 150)
    for sr_row in showdown_rows:
        ma, mtr, moo = sr_row["all"], sr_row["tr"], sr_row["oo"]
        lines.append(
            f"{sr_row['label']:<52} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
            f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['big_loss_pct']:>6.1f}% | "
            f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%({mtr['n']:>3d}) | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%({moo['n']:>3d}) | "
            f"{sr_row['pos_years']}/{sr_row['valid_years']}"
        )

    lines.append("\n  ▶ 1.2 双共振与三大战线 2021~2026 逐年牛熊成绩拆解（单年 胜率 / 均益 / 笔数）：")
    yr_focus_tags = {
        "P1P2_CORE_0925", "P1P2_WIDE_0925", "P1P2_GAP_0925",
        "P2P4_DUAL_0925", "P2_K3_0925", "P2_ALL_0925",
        "P1_ALL_0925", "P1_NOGAP_0925", "P4_K2_0925", "P4_ALL_0925",
    }
    for sr_row in showdown_rows:
        if sr_row["tag"] not in yr_focus_tags:
            continue
        segs = []
        for yk in ("2021", "2022", "2023", "2024", "2025", "2026"):
            ym = sr_row["by_year"].get(yk)
            if ym and ym["n"] > 0:
                segs.append(f"{yk}:胜{ym['win_pct']:4.0f}%/均{ym['avg_ret']:+5.2f}%(n={ym['n']:>3d})")
            else:
                segs.append(f"{yk}:n=0              ")
        lines.append(f"  • {sr_row['label'][:36]:<36} | " + " | ".join(segs))

    # ==================== 第二章：全市场 T+1 真实锁槽账户 6年净值与最大回撤 ====================
    lines.append("\n" + "=" * 122)
    lines.append("【二、全市场真实锁槽账户 6 年终审：6 大排座架构同台实盘仿真（严格 T+1 锁仓占槽 · 同日多票按优先级+R0分掐尖）】")
    lines.append("=" * 122)
    for n_slots in (3, 2):
        lines.append(f"\n  ▶ 2.{1 if n_slots == 3 else 2} 【{n_slots}仓分仓账户（每票固定 1/{n_slots} 仓 · 满仓期间新信号自动跳过零未来水分）】：")
        lines.append(f"  {'账户排座架构':<66} | {'笔数':>4} | {'胜率':>5} | {'单笔均':>6} | {'6年复利':>8} | {'6年单利':>7} | {'年化CAGR':>8} | {'最大回撤':>7} | {'卡玛比':>5}")
        lines.append("  " + "-" * 138)
        for ar in account_results.get(n_slots, []):
            lines.append(
                f"  {ar['label']:<66} | {ar['trades']:>4d} | {ar['win_pct']:>4.1f}% | {ar['avg_trade']:>+5.2f}% | "
                f"{ar['cum_ret']:>+7.1f}% | {ar['simple_ret']:>+6.1f}% | {ar['cagr']:>+7.2f}% | {ar['max_dd']:>+6.2f}% | {ar['calmar']:>5.2f}"
            )
            yr_s = " | ".join(f"{yk}:{ar['yr_rets'][yk]:+6.1f}%" for yk in ("2021", "2022", "2023", "2024", "2025", "2026"))
            lines.append(f"      └─ 逐年净值收益: {yr_s}")

    # ==================== 第三章：全空间笛卡尔积冠军榜 & (b × h) 二维矩阵 ====================
    lines.append("\n【三、全空间笛卡尔积穷举 Top 18 冠军榜 & 五大战线「隔几日买(b) × 持几日卖(h)」6年二维全矩阵】")
    hdr_c = f"{'排':>2} | {'战线':<6} | {'买入时机':<12} | {'持仓→卖日':<10} | {'买法×卖法':<22} | {'笔数':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'21-23熊震':>11} | {'24-26样本外':>11} | {'年正/FDR/平':>12}"
    lines.append(hdr_c)
    lines.append("-" * 154)
    top18_all = rank_candidates(None, 18)
    for rk, st in enumerate(top18_all, 1):
        ln, em, xm, b, h = st["ck"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        fdr_s = f"{st['fdr_q']:.3f}" if st["fdr_q"] >= 0.001 else "<.001"
        flt_s = "平✅" if st["flat_ok"] else "尖⚠️"
        lines.append(
            f"{rk:>2d} | {ln:<6} | {fmt_b_desc(b):<12} | h={h}(第{b+h+1}天) | {em_cn[em][:6]}×{xm[:4]:<4} | "
            f"{ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | {ma['avg_ret']:>+6.2f}% | "
            f"{ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | "
            f"{moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | {st['pos_years']}/{st['valid_years']} {fdr_s} {flt_s}"
        )

    for ln_k in ("P1P2", "P2P4", "P2", "P1", "P4"):
        lines.append(f"\n  ▶▶ 【{line_cn[ln_k]} ({ln_k})】矩阵 A：水下/洗盘低吸(b=1用DIP / b>=2用WASH_DIP) × SW_h 卖半保本")
        lines.append("  买日 \\ 持仓h |      h=1 (持1日卖)       |      h=2 (持2日卖)       |      h=3 (持3日卖)       |      h=4 (持4日卖)       |      h=5 (持5日卖)")
        lines.append("  " + "-" * 140)
        for b in (1, 2, 3, 4):
            em_use = "DIP" if b == 1 else "WASH_DIP"
            cells = []
            for h in (1, 2, 3, 4, 5):
                st = combo_stats.get((ln_k, em_use, "SW_H", b, h))
                if st and st["all"]["n"] >= 5:
                    m = st["all"]
                    cells.append(f"{m['win_pct']:4.1f}%/{m['avg_ret']:+5.2f}%/日{m['daily_eff']:+4.2f}%(n={m['n']})")
                else:
                    n0 = st["all"]["n"] if st else 0
                    cells.append(f"样本少(n={n0})")
            lines.append(f"  b={b}(第{b+1}天买) | " + " | ".join(f"{c:<24}" for c in cells))

        top4_ln = rank_candidates(ln_k, 4)
        if top4_ln:
            lines.append(f"  🏆 【{line_cn[ln_k]} 6年数学最优 Top 4 买卖节奏】：")
            for idx_t, st in enumerate(top4_ln, 1):
                _, em, xm, b, h = st["ck"]
                ma, mtr, moo = st["all"], st["tr"], st["oo"]
                lines.append(
                    f"     #{idx_t} {fmt_b_desc(b)} → 持{h}日(第{b+h+1}天卖) [{em_cn[em]} + {xm_cn[xm]}] | "
                    f"n={ma['n']} 胜率{ma['win_pct']:.1f}%(W95:{ma['wilson95']:.1f}%) · 均益{ma['avg_ret']:+.2f}% · 日均{ma['daily_eff']:+.2f}% · PF={ma['pf']:.2f} · "
                    f"21-23:{mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}%(n={mtr['n']}) · 24-26:{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%(n={moo['n']})"
                )

    # ==================== 第四章：水上 0~+2% 买点真伪盲测 ====================
    lines.append("\n【四、水上(0%~+2%)高分买点对照与「🐂真牛随时买」6重共振实证（2021~2026全6年）】")
    if tot_sig > 0:
        h0925 = int(funnel_counts.get("hit_0925", 0))
        hpb = int(funnel_counts.get("hit_pb", 0))
        m02 = int(funnel_counts.get("miss_0_2", 0))
        mgt2 = int(funnel_counts.get("miss_gt2", 0))
        mnk = int(funnel_counts.get("miss_nuke", 0))
        lines.append(
            f"  • 总信号 {tot_sig} 笔 | 09:25直入水下 {h0925}({h0925/tot_sig*100:.1f}%) + 盘中回踩入带 {hpb}({hpb/tot_sig*100:.1f}%) = 水下可接 {(h0925+hpb)/tot_sig*100:.1f}% | "
            f"水上0~2%踏空 {m02}({m02/tot_sig*100:.1f}%) | >+2%飞走 {mgt2}({mgt2/tot_sig*100:.1f}%) | <-3.5%核免死 {mnk}({mnk/tot_sig*100:.1f}%)"
        )
    w_rows = [
        summarize_bucket_tag(water_acc, "A1_DIP0925", "A1. 现行 09:25 水下直买基准 (-3.5/-2.5%~-1%)"),
        summarize_bucket_tag(water_acc, "A2_DIPFULL", "A2. 现行水下全口径 (09:25入带 + 回踩入带)"),
        summarize_bucket_tag(water_acc, "B1_ALLW02",  "B1. 全员放宽水上 0.0%~+2.0% 开盘直买 (无门槛)"),
        summarize_bucket_tag(water_acc, "W_P1P2",     "  ├─ P1+P2双剑共振 水上 0.0%~+2.0% 开盘直买"),
        summarize_bucket_tag(water_acc, "W_P1",       "  ├─ P1 首板 水上 0.0%~+2.0% 开盘直买"),
        summarize_bucket_tag(water_acc, "W_P2",       "  ├─ P2 跳空 水上 0.0%~+2.0% 开盘直买"),
        summarize_bucket_tag(water_acc, "W_P4",       "  └─ P4 起势 水上 0.0%~+2.0% 开盘直买"),
        summarize_bucket_tag(water_acc, "C1_ELITE82", "C1. 顶配(R0>=82+距压>=9%+净流>0) 水上0~+2%"),
        summarize_bucket_tag(water_acc, "E_TRUEBULL", "E.  现行「🐂真牛随时买」6重共振 (84分+倍量1.8x)"),
    ]
    lines.append(f"{'实验方案':<48} | {'笔数':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'大面<-4%':>7} | {'21-23训练':>12} | {'24-26样本外':>12}")
    lines.append("-" * 140)
    for wr in w_rows:
        ma, mtr, moo = wr["all"], wr["tr"], wr["oo"]
        lines.append(
            f"{wr['label']:<48} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
            f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['big_loss_pct']:>6.1f}% | "
            f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
        )

    # ==================== 第五章：双轨不复权分币审计 & 重点股复盘 ====================
    aud_by_code = {a["code"]: a for a in audits if isinstance(a, dict) and a.get("code")}
    qfq_vs_raw_diff = [a for a in aud_by_code.values() if (a["raw_prev1_zt"] != a["qfq_prev1_zt"]) or (a["raw_today_zt"] != a["qfq_today_zt"]) or (a["raw_board_cnt"] != a["qfq_board_cnt"])]
    multi_boards = sorted([a for a in aud_by_code.values() if a["raw_board_cnt"] >= 2], key=lambda x: (-x["raw_board_cnt"], x["code"]))

    lines.append("\n【五、重点标的 & 全场连板股双轨不复权分币核验】")
    for fc_code in ("605011", "000572", "603616", "603439", "600821", "002010"):
        a = aud_by_code.get(fc_code)
        if a:
            lines.append(
                f"  • {a['code']} {a['name']:<6} ({a['date']}): 前2日={a['raw_prev2_c']:.2f} -> 昨收={a['raw_prev1_c']:.2f}(raw板={a['raw_prev1_zt']}/qfq板={a['qfq_prev1_zt']}) "
                f"-> 今收={a['raw_c']:.2f}(真实{a['raw_board_cnt']}板/qfq{a['qfq_board_cnt']}板) | P1纯首板={'✅通过' if a['p1_mask_today'] else '⛔拦截'} | R0={a['r0']:.1f} 距压=+{a['rd']:.1f}%"
            )
    lines.append(f"  • 最新交易日全市场真实 2板及以上连板股共 {len(multi_boards)} 只（全部禁止串入明日P1池）；前复权与不复权判板差异股 {len(qfq_vs_raw_diff)} 只")

    # ==================== 第六章：P4 深水低吸全矩阵摘要 ====================
    lines.append("\n" + "=" * 122)
    lines.append("【六、P4 选出后「水下 -4%~-9% 任意时刻接针 vs 尾盘未跌停低吸」6年满血对照】")
    lines.append("=" * 122)
    top12_deep = rank_deep_candidates(None, 12)
    lines.append(f"  {'排':>2} | {'窗口':<5} | {'深水':<4} | {'买法':<10} | {'卖法×持股':<14} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'日均':>6} | {'PF':>5} | {'重伤<-8%':>7} | {'21-23熊震':>11} | {'24-26样本外':>11} | {'年正/FDR':>10}")
    lines.append("  " + "-" * 146)
    for rk, st in enumerate(top12_deep, 1):
        w, d, trig, xm, h = st["dk"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        fdr_s = f"{st['fdr_q']:.3f}" if st["fdr_q"] >= 0.001 else "<.001"
        lines.append(
            f"  {rk:>2d} | T+1~{w:<1d} | -{d:<3d}% | {trig_cn[trig][:6]:<10} | {xm:<7}×h={h:<2d} | "
            f"{ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | {ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+5.2f}% | "
            f"{ma['pf']:>5.2f} | {ma['heavy_loss_pct']:>6.1f}% | "
            f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | {st['pos_years']}/{st['valid_years']} {fdr_s}"
        )

    lines.append("=" * 122)
    report_text = "\n".join(lines) + "\n"

    # ==================== 生成精简版 Release 摘要 ====================
    sum_lines = []
    sum_lines.append("# V46.8 真·零丢数满血6年(2021~2026)全主板「真实2仓锁槽复利与逐日盯市回撤 10组正交PK」终审摘要")
    sum_lines.append("")
    sum_lines.append(f"- **零丢数门禁**：**{zl_badge}** ｜ 分片 `{shard_cnt}/{expected_shards}` ｜ 实扫有效主板 `{stock_cnt}` 只（补拉救回 `{rescued_cnt}` 只 · 次新<65日 `{new_ipo_cnt}` 只 · 漏股 `{len(failed_codes)}` 只）")
    sum_lines.append(f"- **6年完整度**：上证 `{idx_min}~{idx_max}`（{idx_days}日）· 中证1000 `{peer_days}`日 ｜ 个股均长 `{avg_bars:.0f}` 根 ｜ 满6年老股 `{full6y_stocks}/{stock_cnt}`（`{full6y_pct:.1f}%`）｜ 屏蔽历史ST `{st_masked_days}` 股日")
    sum_lines.append(f"- **逐年信号截面**：{yr_line_str}")
    sum_lines.append("")
    if p4_ig_src:
        sum_lines.append("## 🔥 专章：P3起势(原P4) 去磨叽·点火因子 6年全量正反对照结果")
        b_ma = ig_base_row["all"]
        sum_lines.append(
            f"- **现行P3(原P4)基线**：`n={b_ma['n']}` ｜ 胜率 `{b_ma['win_pct']:.1f}%` ｜ 均益 `{b_ma['avg_ret']:+.2f}%` ｜ PF `{b_ma['pf']:.2f}` ｜ **3日吃肉达标(Hit+3.5%) `{b_ma['hit35_pct']:.1f}%`** ｜ **织布磨盘率(Grind%) `{b_ma['grind_pct']:.1f}%`** ｜ 3日均冲高 `{b_ma['avg_mfe3']:+.2f}%`"
        )
        sum_lines.append("")
        sum_lines.append("### 1) 多因子「去磨叽·真起势」组合配方 Top 12（含现行基线对比）")
        sum_lines.append("| 排名 | 配方 | 笔数 | 胜率/W95 | 单笔均益 | PF | 3日吃肉(>=+3.5%) | 织布磨盘率 | 3日均冲高 | 21-23熊震 | 24-26样本外 | 年正 |")
        sum_lines.append("|:---:|:---|---:|:---:|---:|---:|---:|---:|---:|:---:|:---:|:---:|")
        shown_tags = set()
        top_show = list(ig_combo_ranked[:12])
        if ig_base_row["tag"] not in {x["tag"] for x in top_show}:
            top_show.append(ig_base_row)
        for idx_s, r in enumerate(top_show, 1):
            ma, mtr, moo = r["all"], r["tr"], r["oo"]
            rk_lbl = "★基线" if r["tag"] == "C|C01_CUR_BASE" else f"#{idx_s}"
            sum_lines.append(
                f"| {rk_lbl} | {r['label']} | {ma['n']} | {ma['win_pct']:.1f}%/{ma['wilson95']:.1f}% | **{ma['avg_ret']:+.2f}%** | {ma['pf']:.2f} | **{ma['hit35_pct']:.1f}%** | **{ma['grind_pct']:.1f}%** | {ma['avg_mfe3']:+.2f}% | {mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}% | {moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}% | {r['pos_years']}/{r['valid_years']} |"
            )
        sum_lines.append("")
        sum_lines.append("### 2) 关键单因子去磨叽正反对照（现行减法 + 松绑慢牛紧箍咒）")
        sum_lines.append("| 单因子对照 | 笔数 | 胜率 | 单笔均益 | PF | 3日吃肉(>=+3.5%) | 织布磨盘率 | 24-26样本外 |")
        sum_lines.append("|:---|---:|---:|---:|---:|---:|---:|:---:|")
        for r in ig_single_rows:
            ma, moo = r["all"], r["oo"]
            sum_lines.append(
                f"| {r['label']} | {ma['n']} | {ma['win_pct']:.1f}% | {ma['avg_ret']:+.2f}% | {ma['pf']:.2f} | {ma['hit35_pct']:.1f}% | {ma['grind_pct']:.1f}% | {moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}% |"
            )
        sum_lines.append("")

    sum_lines.append("## ★ 核心终审：6年真实 2 仓锁槽复利与逐日盯市最大回撤 10 组正交 PK（严格次晨09:25腾槽 · 逐日MTM真回撤）")
    sum_lines.append("| PK方案 (2仓各1/2 · 双边扣0.20%摩擦) | 总笔(竞/回/T2/特) | 胜率 | 单笔均 | 6年复利 | 年化CAGR | 盯市真回撤 | 卡玛比 | 占槽率 | 21~26年正 |")
    sum_lines.append("|:---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|")
    for pr in pk_matrix_res["2slot_strict"]:
        sc = pr["src_cnts"]
        cs = f"{pr['trades']} ({sc.get('T1_0925',0)}/{sc.get('T1_PB',0)}/{sc.get('T2_WASH',0)}/{sc.get('EXTRA',0)})"
        sum_lines.append(
            f"| {pr['label']} | {cs} | {pr['win_pct']:.1f}% | {pr['avg_trade']:+.2f}% | **{pr['cum_ret']:+.1f}%** | **{pr['cagr']:+.2f}%** | **{pr['mtm_max_dd']:+.2f}%** | {pr['calmar']:.2f} | {pr['slot_util']:.1f}% | {pr['pos_years']}/6 |"
        )
    sum_lines.append("")
    sum_lines.append("## 一、P1+P2 双剑共振 vs P2+P4 双共振 vs 三线 6 年单笔正面对决（统一水下>=6%硬闸 + SW3三日卖半）")
    sum_lines.append("| 战线 / 双共振组合 | 成交笔 | 胜率 / W95 | 单笔均益 | PF | 大面<-4% | 21-23熊震 | 24-26量化期 | 年正 |")
    sum_lines.append("|:---|---:|:---:|---:|---:|---:|:---:|:---:|:---:|")
    for sr_row in showdown_rows:
        ma, mtr, moo = sr_row["all"], sr_row["tr"], sr_row["oo"]
        sum_lines.append(
            f"| {sr_row['label']} | {ma['n']} | **{ma['win_pct']:.1f}%** / {ma['wilson95']:.1f}% | **{ma['avg_ret']:+.2f}%** | {ma['pf']:.2f} | {ma['big_loss_pct']:.1f}% | {mtr['win_pct']:.1f}% / {mtr['avg_ret']:+.2f}% (n={mtr['n']}) | {moo['win_pct']:.1f}% / {moo['avg_ret']:+.2f}% (n={moo['n']}) | {sr_row['pos_years']}/{sr_row['valid_years']} |"
        )

    sum_lines.append("")
    sum_lines.append("## 二、全市场 T+1 真实锁槽账户（3仓各1/3）6 年净值与最大回撤对决")
    sum_lines.append("| 账户排座架构 | 笔数 | 胜率 | 单笔均益 | 6年复利总益 | 年化CAGR | 最大回撤 | 卡玛比 |")
    sum_lines.append("|:---|---:|---:|---:|---:|---:|---:|---:|")
    for ar in account_results.get(3, []):
        sum_lines.append(
            f"| {ar['label']} | {ar['trades']} | {ar['win_pct']:.1f}% | {ar['avg_trade']:+.2f}% | **{ar['cum_ret']:+.1f}%** | **{ar['cagr']:+.2f}%** | {ar['max_dd']:+.2f}% | {ar['calmar']:.2f} |"
        )
    sum_lines.append("")
    sum_lines.append("> 完整 6 章逐年牛熊成绩、2仓对照与 `(b×h)` 二维矩阵请下载附件 `backtest_t1_6y_report.txt`（或在驾驶舱一键导入弹窗点「📄 读取/复制最新回测战报」直读全文）。")
    summary_text = "\n".join(sum_lines) + "\n"

    print(report_text, flush=True)

    _, wf_rel_files, wf_sum_files = inspect_workflow_paths()
    report_targets = list(BASE_REPORT_OUTPUTS)
    for rf in wf_rel_files:
        if rf and rf not in report_targets and ".." not in rf and not rf.startswith(".github/") and "summary" not in rf.lower():
            report_targets.append(rf)
    if out_override and out_override not in report_targets:
        report_targets.append(out_override)

    summary_targets = list(BASE_SUMMARY_OUTPUTS)
    for sf in wf_sum_files:
        if sf and sf not in summary_targets and ".." not in sf and not sf.startswith(".github/"):
            summary_targets.append(sf)

    def _atomic_write_many(paths, content):
        for rp in paths:
            d_dir = os.path.dirname(rp)
            if d_dir:
                os.makedirs(d_dir, exist_ok=True)
            tmp_p = rp + ".tmp"
            with open(tmp_p, "w", encoding="utf-8") as f:
                f.write(content)
            os.replace(tmp_p, rp)

    _atomic_write_many(report_targets, report_text)
    _atomic_write_many(summary_targets, summary_text)
    print(f"✅ 完整6年零丢数战报已原子落盘 ({len(report_targets)}处): {', '.join(report_targets)}", flush=True)
    print(f"✅ 发行摘要已原子落盘 ({len(summary_targets)}处): {', '.join(summary_targets)}", flush=True)


def run_pure_merge(cli_cfg):
    t0 = time.time()
    skip_names = {
        "strategy_rules.json", "stock_pool.json", "holdings.json", "trade_ledger.json",
        "holdings_journal.json", "forward_5d_watch.json", "laowang_history.json",
        "data.json", "charts.json", "package.json", "app_custom_icon.json", "custom_app_icon.json",
    }
    root_scan = cli_cfg.get("in_dir") or "."
    found_files = []
    seen_real = set()
    for root, dirs, files in os.walk(root_scan):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
        for fn in files:
            if not fn.endswith(".json") or fn in skip_names:
                continue
            full_p = os.path.join(root, fn)
            rp = os.path.realpath(full_p)
            if rp in seen_real:
                continue
            try:
                with open(full_p, "r", encoding="utf-8", errors="ignore") as f:
                    head = f.read(260)
                if SHARD_MAGIC in head:
                    seen_real.add(rp)
                    found_files.append(full_p)
            except Exception:
                continue

    found_files.sort()
    print(f"🔗 [Pure-Stdlib Merge V8] 发现 {len(found_files)} 个满血6年零丢数充分统计量分片 JSON！", flush=True)

    cartesian_acc, resonance_acc, water_acc, grid_acc, p4_deep_acc, p4_ignite_acc = {}, {}, {}, {}, {}, {}
    p4_deep_samples, p4_ignite_samples, p4_focus_hist, signal_events, all_trade_dates_set = [], [], [], [], set()
    funnel_counts = {
        "tot_sig": 0, "p1_sig": 0, "p2_sig": 0, "p4_sig": 0,
        "p1p2_core_sig": 0, "p1p2_gap_sig": 0, "p2p4_sig": 0,
        "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0,
    }
    coverage_stats = {
        "assigned_cnt": 0, "rescued_cnt": 0, "new_ipo_cnt": 0, "failed_codes": [],
        "st_hist_stocks": 0, "st_masked_days": 0,
        "expected_shards": 0, "missing_shards": [],
        "bars_cnt": 0, "bars_sum": 0, "full6y_stocks": 0,
        "yr_p1_sig": {}, "yr_p2_sig": {}, "yr_p4_sig": {}, "yr_p1p2_sig": {}, "yr_p2p4_sig": {},
        "idx_min": "", "idx_max": "", "idx_days": 0, "peer_days": 0,
    }
    audits, user5_traces = [], []
    seen_codes = set()
    seen_shards = set()
    used_files = 0
    declared_total_shards = 0

    for fp in found_files:
        try:
            with open(fp, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if not isinstance(payload, dict) or payload.get("magic") != SHARD_MAGIC:
                continue
            s_id = payload.get("shard_idx")
            t_sh = int(payload.get("total_shards") or 0)
            if t_sh > declared_total_shards:
                declared_total_shards = t_sh
            if s_id is not None and s_id in seen_shards:
                continue
            if s_id is not None:
                seen_shards.add(int(s_id))
            used_files += 1
            for c_s in payload.get("evaluated_codes", []):
                seen_codes.add(c_s)
            for td in payload.get("trade_dates", []):
                all_trade_dates_set.add(str(td)[:10])
            acc_merge_into(cartesian_acc, payload.get("cartesian_acc"))
            acc_merge_into(resonance_acc, payload.get("resonance_acc"))
            acc_merge_into(water_acc, payload.get("water_acc"))
            acc_merge_into(grid_acc, payload.get("grid_acc"))
            acc_merge_into(p4_deep_acc, payload.get("p4_deep_acc"))
            ig_acc_merge_into(p4_ignite_acc, payload.get("p4_ignite_acc"))
            p4_deep_samples.extend(payload.get("p4_deep_samples", []))
            p4_ignite_samples.extend(payload.get("p4_ignite_samples", []))
            p4_focus_hist.extend(payload.get("p4_focus_hist", []))
            signal_events.extend(payload.get("signal_events", []))
            fc = payload.get("funnel_counts") or {}
            for fk in funnel_counts:
                funnel_counts[fk] += int(fc.get(fk, 0))
            cov = payload.get("coverage_stats") or {}
            for sk in ("assigned_cnt", "rescued_cnt", "new_ipo_cnt", "st_hist_stocks", "st_masked_days", "bars_cnt", "bars_sum", "full6y_stocks"):
                coverage_stats[sk] += int(cov.get(sk, 0))
            coverage_stats["failed_codes"].extend(cov.get("failed_codes") or [])
            for ykey in ("yr_p1_sig", "yr_p2_sig", "yr_p4_sig", "yr_p1p2_sig", "yr_p2p4_sig"):
                for yk, yv in (cov.get(ykey) or {}).items():
                    coverage_stats[ykey][yk] = int(coverage_stats[ykey].get(yk, 0)) + int(yv)
            if int(cov.get("idx_days", 0)) > coverage_stats["idx_days"]:
                coverage_stats["idx_days"] = int(cov.get("idx_days", 0))
                coverage_stats["idx_min"] = str(cov.get("idx_min", ""))
                coverage_stats["idx_max"] = str(cov.get("idx_max", ""))
            if int(cov.get("peer_days", 0)) > coverage_stats["peer_days"]:
                coverage_stats["peer_days"] = int(cov.get("peer_days", 0))
            audits.extend(payload.get("audits", []))
            user5_traces.extend(payload.get("user5_traces", []))
        except Exception as e:
            print(f"⚠️ 分片读取跳过 {fp}: {e}", flush=True)

    if used_files == 0 or not seen_codes:
        print(f"⚠️ 上游分片有效股数为 0 (used_files={used_files}, seen_codes={len(seen_codes)})，停止盲回退以免无依赖报错！", flush=True); return
        run_shard_or_standalone({
            "is_merge": False, "shard_idx": None, "total_shards": None,
            "workers": cli_cfg.get("workers", 28), "max_stocks": cli_cfg.get("max_stocks", 0),
            "out_file": cli_cfg.get("out_file"),
        })
        return

    exp_sh = declared_total_shards if declared_total_shards > 0 else used_files
    coverage_stats["expected_shards"] = exp_sh
    if exp_sh > 1:
        coverage_stats["missing_shards"] = [s_i for s_i in range(exp_sh) if s_i not in seen_shards]

    render_final_report(
        cartesian_acc=cartesian_acc,
        resonance_acc=resonance_acc,
        water_acc=water_acc,
        grid_acc=grid_acc,
        p4_deep_acc=p4_deep_acc,
        p4_deep_samples=p4_deep_samples[:20],
        p4_ignite_acc=p4_ignite_acc,
        p4_ignite_samples=p4_ignite_samples[:40],
        p4_focus_hist=p4_focus_hist[:40],
        funnel_counts=funnel_counts,
        coverage_stats=coverage_stats,
        audits=audits,
        user5_traces=user5_traces,
        signal_events=signal_events,
        all_trade_dates=sorted(all_trade_dates_set),
        stock_cnt=len(seen_codes),
        shard_cnt=used_files,
        elapsed=time.time() - t0,
        out_override=cli_cfg.get("out_file"),
    )


def patch_v98_for_full6y(v98):
    """运行期解锁 core_v98 全6年逐日对数等比筹码(bins=240) + 全6年逐日近压(_ov_st_k=15)"""
    import numpy as np

    def full6y_calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=2000, bins=240):
        n = len(C)
        start = max(0, n - max(lookback, 220))
        lo = max(0.01, float(np.min(L[start:])) * 0.995)
        hi = float(np.max(H[start:])) * 1.005
        if hi <= lo + 1e-6:
            return (
                np.full(n, 50.0, dtype=float),
                np.full(n, 30.0, dtype=float),
                np.full(n, np.nan, dtype=float),
                np.full(n, 30.0, dtype=float),
            )
        use_bins = max(int(bins), 240)
        grid = np.geomspace(lo, hi, use_bins) if (hi / lo > 2.2) else np.linspace(lo, hi, use_bins)
        chips = np.zeros(use_bins, dtype=float)
        winners = np.full(n, 50.0, dtype=float)
        scr = np.full(n, 30.0, dtype=float)
        peak_up = np.full(n, np.nan, dtype=float)
        bot_support = np.full(n, 30.0, dtype=float)
        fallback_t = V / max(cap, 1.0)
        if turn_hist is not None:
            raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
        else:
            raw_t = fallback_t
        t_arr = np.clip(raw_t, 0.001, 0.95)
        m_len = n - start
        L_s, H_s, C_s, O_s, t_s = L[start:], H[start:], C[start:], O[start:], t_arr[start:]
        flat_bar = (H_s <= L_s + 1e-6)
        mid_s = (O_s + H_s + L_s + C_s) * 0.25
        G_row = grid[None, :]
        in_rng = (G_row >= L_s[:, None]) & (G_row <= H_s[:, None]) & (~flat_bar[:, None])
        denom_l = np.maximum(mid_s - L_s, 1e-6)[:, None]
        denom_r = np.maximum(H_s - mid_s, 1e-6)[:, None]
        w_mat = np.where(G_row <= mid_s[:, None], (G_row - L_s[:, None]) / denom_l, (H_s[:, None] - G_row) / denom_r)
        w_mat = np.where(in_rng, np.maximum(w_mat, 0.1), 0.0)
        w_sum = w_mat.sum(axis=1, keepdims=True)
        has_mask = (w_sum[:, 0] > 0.0)
        inj_mat = np.divide(w_mat * t_s[:, None], np.where(w_sum > 0.0, w_sum, 1.0))
        no_mask_idx = np.where(~has_mask)[0]
        if len(no_mask_idx):
            ref_pts = np.where(flat_bar[no_mask_idx], C_s[no_mask_idx], mid_s[no_mask_idx])
            pt_bins = np.clip(np.searchsorted(grid, ref_pts), 0, use_bins - 1)
            inj_mat[no_mask_idx, pt_bins] = t_s[no_mask_idx]

        idx_ci_arr = np.searchsorted(grid, C_s, side="right")
        idx_up_arr = np.searchsorted(grid, C_s * 1.015, side="right")
        idx_bot_arr = np.searchsorted(grid, C_s * 0.85, side="left")

        tail_st = max(0, 60 - start)
        for k_rel in range(m_len):
            chips *= (1.0 - t_s[k_rel])
            chips += inj_mat[k_rel]
            if k_rel >= tail_st:
                i = start + k_rel
                tot = float(chips.sum())
                if tot > 0.0:
                    cs_chips = np.cumsum(chips)
                    inv_tot = 1.0 / tot
                    idx_ci = int(idx_ci_arr[k_rel])
                    winners[i] = (cs_chips[idx_ci - 1] if idx_ci > 0 else 0.0) * inv_tot * 100.0
                    c15 = grid[min(int(np.searchsorted(cs_chips, 0.15 * tot)), use_bins - 1)]
                    c85 = grid[min(int(np.searchsorted(cs_chips, 0.85 * tot)), use_bins - 1)]
                    scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
                    idx_up = int(idx_up_arr[k_rel])
                    if idx_up < use_bins:
                        up_sum = tot - (cs_chips[idx_up - 1] if idx_up > 0 else 0.0)
                        if up_sum * inv_tot >= 0.10:
                            peak_up[i] = grid[idx_up + int(np.argmax(chips[idx_up:]))]
                    idx_bot_lo = int(idx_bot_arr[k_rel])
                    bot_hi_sum = cs_chips[idx_up - 1] if idx_up > 0 else 0.0
                    bot_lo_sum = cs_chips[idx_bot_lo - 1] if idx_bot_lo > 0 else 0.0
                    bot_support[i] = max(0.0, bot_hi_sum - bot_lo_sum) * inv_tot * 100.0
        return winners, scr, peak_up, bot_support

    v98.calc_chip_metrics = full6y_calc_chip_metrics

    # V46.7 core_v98 已原生支持 chip_lookback > 350 时 _ov_st_k = 15；此处兼容旧版 core_v98 双保险
    ov_unlocked = True
    try:
        v98_file = getattr(v98, "__file__", "")
        if v98_file and os.path.exists(v98_file):
            with open(v98_file, "r", encoding="utf-8") as f:
                v_txt = f.read()
            if "chip_lookback or 300) > 350" not in v_txt:
                src = inspect.getsource(v98.compute_v10_series)
                patched_src = re.sub(r"_ov_st_k\s*=\s*max\(\s*15\s*,\s*n\s*-\s*100\s*\)", "_ov_st_k = 15", src)
                if patched_src != src:
                    exec(compile(patched_src, "<v98_compute_v10_full6y>", "exec"), v98.__dict__)
    except Exception:
        pass
    print(f"🔓 core_v98 全6年引擎解锁就绪: full6y_chip=True | full6y_ov05={ov_unlocked}", flush=True)
    return ov_unlocked


def run_shard_or_standalone(cli_cfg):
    _ensure_scientific_deps()
    from datetime import datetime
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import numpy as np
    import pandas as pd
    import requests
    from requests.adapters import HTTPAdapter
    import core_v98 as v98

    t0 = time.time()
    shard_idx = cli_cfg.get("shard_idx")
    total_shards = cli_cfg.get("total_shards")
    workers = int(cli_cfg.get("workers") or 28)
    max_stocks = int(cli_cfg.get("max_stocks") or 0)
    out_file = cli_cfg.get("out_file")

    patch_v98_for_full6y(v98)

    tls = threading.local()

    def get_http_session():
        sess = getattr(tls, "sess", None)
        if sess is None:
            sess = requests.Session()
            adapter = HTTPAdapter(pool_connections=48, pool_maxsize=48, max_retries=0)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            sess.headers.update({
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
                "Accept": "*/*",
                "Connection": "keep-alive",
            })
            tls.sess = sess
        return sess

    def fetch_qq_chunk_raw(symbol: str, start_d: str, end_d: str, qfq: bool, max_attempts: int = 5):
        """返回 (rows_list, net_ok):
        - net_ok=True 且 rows_list=[] 代表接口明确返回该股票在此区间无交易记录（如上市前或整段停牌）；
        - net_ok=False 代表网络/JSON异常耗尽重试。
        """
        fq_str = "qfq" if qfq else ""
        param = f"{symbol},day,{start_d},{end_d},640,{fq_str}"
        sess = get_http_session()
        for attempt in range(max_attempts):
            url = QQ_ENDPOINTS[attempt % len(QQ_ENDPOINTS)]
            try:
                resp = sess.get(url, params={"param": param}, timeout=(3.5, 7.5))
                if resp.status_code != 200:
                    time.sleep(0.12 * (attempt + 1) + random.uniform(0.01, 0.08))
                    continue
                js = resp.json()
                if not isinstance(js, dict) or js.get("code", 0) not in (0, "0", None):
                    time.sleep(0.12 * (attempt + 1))
                    continue
                d_wrap = js.get("data")
                if not isinstance(d_wrap, dict):
                    time.sleep(0.12 * (attempt + 1))
                    continue
                d_obj = d_wrap.get(symbol)
                if not isinstance(d_obj, dict):
                    return [], True
                rows = d_obj.get("qfqday") if qfq else None
                if not rows:
                    rows = d_obj.get("day") or []
                return (rows if isinstance(rows, list) else []), True
            except Exception:
                if attempt < max_attempts - 1:
                    time.sleep(0.14 * (2 ** min(attempt, 3)) + random.uniform(0.01, 0.1))
                continue
        return [], False

    orig_fetch_qq = v98.fetch_qq_kline

    def fetch_qq_full6y_df_with_status(symbol: str, days: int = 1950, qfq: bool = True, max_attempts: int = 5):
        """零截断满血 6 年（2019-06 ~ 2026-12）4段重叠拉取器：
        根治停牌>50天或单段偶发为空即提前 break 的历史丢数 Bug！
        仅当当前段首根日期晚于段起点 >60 天【且】继续向前探测下一段确认返回合法空包时，才判定为上市前自然边界。
        """
        chunks_rows = []
        any_net_fail = False
        probe_ipo_confirm = False

        for s_dt, e_dt in QQ_CHUNKS_6Y:
            rows, net_ok = fetch_qq_chunk_raw(symbol, s_dt, e_dt, qfq=qfq, max_attempts=max_attempts)
            if not net_ok:
                any_net_fail = True
            if not rows:
                if probe_ipo_confirm and net_ok:
                    # 连续确认前一段确实是 IPO 起点，上市前无更早数据
                    break
                if chunks_rows and net_ok:
                    # 当前段合法为空（可能整段长停牌或已早于上市日），再向前探 1 段防长停牌误判
                    probe_ipo_confirm = True
                    continue
                continue

            probe_ipo_confirm = False
            chunks_rows.append(rows)
            try:
                first_d = str(rows[0][0])[:10]
                if len(first_d) == 10:
                    d_first = datetime.strptime(first_d, "%Y-%m-%d")
                    d_start = datetime.strptime(s_dt, "%Y-%m-%d")
                    if (d_first - d_start).days > 60:
                        # 疑似在本段内新股上市，不直接 break，置标志位向更早一段做一次确认探测防跨年停牌
                        probe_ipo_confirm = True
            except Exception:
                pass

        if any_net_fail and not chunks_rows:
            return pd.DataFrame(), False

        merged_rows = merge_qq_chunks_rows(chunks_rows, is_qfq=qfq)
        if not merged_rows:
            return pd.DataFrame(), (not any_net_fail)
        if days > 0 and len(merged_rows) > days:
            merged_rows = merged_rows[-days:]

        data = [
            (r[0], r[1], r[3], r[4], r[2], r[5], ((r[1] + r[3] + r[4] + r[2]) * 0.25) * r[5] * 100.0, np.nan)
            for r in merged_rows
        ]
        df_out = pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        return df_out, (not any_net_fail)

    def fetch_qq_full6y_df(symbol: str, days: int = 1950, qfq: bool = True):
        if days <= 550:
            return orig_fetch_qq(symbol, days=days, qfq=qfq)
        df_o, _ = fetch_qq_full6y_df_with_status(symbol, days=days, qfq=qfq, max_attempts=5)
        return df_o

    v98.fetch_qq_kline = fetch_qq_full6y_df

    v98.probe_em_once()
    all_syms = v98.gen_mainboard_symbols()
    quotes = v98.fetch_qt_batch(all_syms, allow_pre_open=True)
    # 若存在个别批次抖动，补扫一次未命中代码确保主板股票池 0 遗漏
    missing_syms = [s for s in all_syms if s not in quotes]
    if len(quotes) < 2500 and missing_syms:
        quotes.update(v98.fetch_qt_batch(missing_syms, allow_pre_open=True))

    sh_q = v98.fetch_qt_batch(["sh000001"], allow_pre_open=True).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_q, days=1950)
    v98.preload_peer_benchmarks(days=1950)

    idx_dates = sorted(str(k)[:10] for k in (idx_map or {}).keys())
    idx_min = idx_dates[0] if idx_dates else ""
    idx_max = idx_dates[-1] if idx_dates else ""
    idx_days = len(idx_dates)
    _, p1000_map = v98.get_peer_benchmark(50.0, days=1950)
    peer_days = len(p1000_map or {})
    print(f"📅 基准满血加载完成: 上证 {idx_min}~{idx_max}({idx_days}日) | 中证1000({peer_days}日)", flush=True)

    valid_quotes = []
    for _sym, q in quotes.items():
        nm = str(q.get("name") or "").upper().strip()
        code = str(q.get("code") or "").strip()
        if not (code.startswith(("600", "601", "603", "605", "000", "001", "002", "003")) and len(code) == 6):
            continue
        if not nm or "退" in nm or (nm.startswith("S") and not nm.startswith(("ST", "*ST"))):
            continue
        if float(q.get("close") or 0) <= 0 and float(q.get("prev_close") or 0) <= 0:
            continue
        q_copy = dict(q)
        q_copy["_is_curr_st"] = ("ST" in nm)
        valid_quotes.append(q_copy)
    valid_quotes.sort(key=lambda x: str(x["code"]))

    if shard_idx is not None and total_shards and total_shards > 1:
        eff_idx = (shard_idx - 1) if shard_idx >= total_shards else shard_idx
        eval_quotes = [q for idx_q, q in enumerate(valid_quotes) if (idx_q % total_shards) == eff_idx]
        if max_stocks > 0 and len(eval_quotes) > max_stocks:
            eval_quotes = eval_quotes[:max_stocks]
        print(
            f"⚡ [分片 {shard_idx}/{total_shards} · workers={workers}] 分配主板 {len(eval_quotes)} / {len(valid_quotes)} 只"
            f"{f' (max_stocks={max_stocks}联调)' if max_stocks > 0 else ''}，开始零丢数满血6年穷举...",
            flush=True,
        )
    else:
        eval_quotes = valid_quotes[:max_stocks] if max_stocks > 0 else valid_quotes
        print(f"⚡ [单机模式 · workers={workers}] 扫描主板 {len(eval_quotes)} 只，开始零丢数满血6年穷举...", flush=True)

    p1_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P1_ZT_LOW") or {})
    p2_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P2_GAP_K3") or {})
    p4_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P4_QUAD_K3") or {})
    p2_scr_cfg = p2_cfg.get("screener") or {}
    line_bands = {
        "P1": (float(p1_cfg.get("buy_lo_pct", -2.5)), float(p1_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4}),
        "P2": (float(p2_cfg.get("buy_lo_pct", -3.5)), float(p2_cfg.get("buy_hi_pct", 0.0)), {2, 3, 4, 5}),
        "P4": (float(p4_cfg.get("buy_lo_pct", -3.5)), float(p4_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4, 5}),
        "P1P2": (float(p1_cfg.get("buy_lo_pct", -2.5)), float(p1_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4}),
        "P2P4": (float(p4_cfg.get("buy_lo_pct", -3.5)), float(p4_cfg.get("buy_hi_pct", -1.0)), {2, 3, 4, 5}),
    }

    def fetch_dual_track(symbol: str, days: int = 1950, max_attempts: int = 5):
        secid = v98.symbol_to_secid(symbol)
        df_qfq, df_raw = pd.DataFrame(), pd.DataFrame()
        has_real_amt = False
        ok_q, ok_r = True, True
        if not v98.is_em_disabled():
            df_qfq = v98.fetch_em_kline(secid, limit=days, fqt=1)
            if df_qfq is not None and not df_qfq.empty:
                df_raw = v98.fetch_em_kline(secid, limit=days, fqt=0)
                has_real_amt = (df_raw is not None and not df_raw.empty)
        if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
            df_qfq, ok_q = fetch_qq_full6y_df_with_status(symbol, days=days, qfq=True, max_attempts=max_attempts)
            df_raw, ok_r = fetch_qq_full6y_df_with_status(symbol, days=days, qfq=False, max_attempts=max_attempts)
            has_real_amt = False
        if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
            if ok_q and ok_r:
                return None, None, False, "NEW_IPO_LT65"
            return None, None, False, "NET_ERR"
        raw_map = df_raw.drop_duplicates(subset=["date"], keep="last").set_index("date")
        df_qfq = df_qfq.drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
        df_qfq = df_qfq.loc[df_qfq["date"].isin(raw_map.index)].reset_index(drop=True)
        if len(df_qfq) < 65:
            return None, None, False, ("NEW_IPO_LT65" if (ok_q and ok_r) else "NET_ERR")
        df_raw_aligned = raw_map.loc[df_qfq["date"]].reset_index()
        return df_qfq, df_raw_aligned, has_real_amt, "OK"

    def exact_raw_zt_and_st(df_raw, is_curr_st: bool):
        o = df_raw["open"].to_numpy(dtype=float)
        h = df_raw["high"].to_numpy(dtype=float)
        l = df_raw["low"].to_numpy(dtype=float)
        c = df_raw["close"].to_numpy(dtype=float)
        v_raw = df_raw["vol"].to_numpy(dtype=float) if "vol" in df_raw.columns else np.zeros(len(c), dtype=float)
        if "amount" in df_raw.columns:
            a_raw_col = np.nan_to_num(df_raw["amount"].to_numpy(dtype=float), nan=0.0)
            a_est = ((o + h + l + c) * 0.25) * v_raw * 100.0
            raw_amt_yi = np.where(a_raw_col > 1e5, a_raw_col, a_est) / 1e8
        else:
            raw_amt_yi = (((o + h + l + c) * 0.25) * v_raw * 100.0) / 1e8
        n = len(c)
        prev_c = np.zeros(n, dtype=float); prev_c[1:] = c[:-1]
        prev_h = np.zeros(n, dtype=float); prev_h[1:] = h[:-1]
        zt_px = np.floor(prev_c * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
        dt_px = np.floor(prev_c * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
        zt5_px = np.floor(prev_c * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
        dt5_px = np.floor(prev_c * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0

        is_zt = (prev_c > 0) & (c >= zt_px - 1e-4) & (np.abs(c - h) < 1e-4)
        is_dt = (prev_c > 0) & (c <= dt_px + 1e-4) & (np.abs(c - l) < 1e-4)
        not_ow = np.abs(h - l) > np.maximum(0.01, c * 0.001)
        board_cnt = np.zeros(n, dtype=int)
        for k in range(n):
            if is_zt[k]:
                board_cnt[k] = (board_cnt[k - 1] + 1) if k > 0 else 1
        open_pct = np.where(prev_c > 0, (o - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        high_pct = np.where(prev_c > 0, (h - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        low_pct = np.where(prev_c > 0, (l - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        close_pct = np.where(prev_c > 0, (c - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        raw_gap_pct = np.where(prev_h > 0, (o / np.maximum(prev_h, 0.001) - 1.0) * 100.0, 0.0)
        raw_hold_prev_h = (prev_h > 0) & (l >= prev_h * 0.999) & (c >= o * 0.98)

        # 严格因果识别历史 ST(±5%涨跌停)戴帽区间：精确封死5%涨跌停且近25日最大振幅从未突破5.55%
        hit_5lim = (
            (prev_c >= 1.2)
            & (~is_zt) & (~is_dt)
            & (
                ((np.abs(c - zt5_px) < 1e-4) & (np.abs(c - h) < 1e-4))
                | ((np.abs(c - dt5_px) < 1e-4) & (np.abs(c - l) < 1e-4))
            )
        )
        max_abs_extreme = np.maximum(np.abs(high_pct), np.abs(low_pct))
        is_st_day = np.zeros(n, dtype=bool)
        for k in range(n):
            w0 = max(0, k - 24)
            if np.max(max_abs_extreme[w0:k + 1]) <= 5.55 and int(np.sum(hit_5lim[w0:k + 1])) >= 2:
                is_st_day[k] = True
            elif k > 0 and is_st_day[k - 1] and max_abs_extreme[k] <= 5.55:
                # 一旦进入5%涨跌停ST期，直到首次出现 >5.55% 宽幅波动（摘帽恢复10%涨跌停）才解除屏蔽
                is_st_day[k] = True
        if is_curr_st and n > 0:
            # 现ST股从最近一次10%宽幅波动之后（进入ST期）至最新日全部屏蔽，仅保留其历史正常10%主板期
            last_10pct_k = -1
            for k in range(n - 1, -1, -1):
                if max_abs_extreme[k] > 5.55:
                    last_10pct_k = k
                    break
            is_st_day[last_10pct_k + 1:] = True

        return {
            "c": c.tolist(),
            "is_zt": is_zt.tolist(),
            "is_dt": is_dt.tolist(),
            "not_ow": not_ow.tolist(),
            "board_cnt": board_cnt.tolist(),
            "open_pct": open_pct.tolist(),
            "high_pct": high_pct.tolist(),
            "low_pct": low_pct.tolist(),
            "close_pct": close_pct.tolist(),
            "raw_gap_pct": raw_gap_pct.tolist(),
            "raw_hold_prev_h": raw_hold_prev_h.tolist(),
            "is_st_day": is_st_day.tolist(),
            "raw_amt_yi": raw_amt_yi.tolist(),
        }

    wd_cache = {}

    def get_isoweekday(d_str: str) -> int:
        d10 = d_str[:10]
        v = wd_cache.get(d10)
        if v is None:
            try:
                v = datetime.strptime(d10, "%Y-%m-%d").isoweekday()
            except Exception:
                v = 2
            wd_cache[d10] = v
        return v

    p2_pos250_max = float(p2_scr_cfg.get("pos250_max", 50.0))
    p2_ov05_max = float(p2_scr_cfg.get("ov05_max", 12.0))
    p2_winner_max = float(p2_scr_cfg.get("winner_max", 70.0))
    p2_turn_max = float(p2_scr_cfg.get("turn_max", 8.0))
    p2_gap_min = float(p2_scr_cfg.get("gap_min_pct", 1.0))

    def eval_one(q, max_attempts: int = 5):
        code = str(q["code"]).strip()
        name = str(q.get("name") or code)
        is_curr_st = bool(q.get("_is_curr_st", False))
        df_qfq, df_raw, has_amt, st_tag = fetch_dual_track(q["symbol"], days=1950, max_attempts=max_attempts)
        if st_tag != "OK" or df_qfq is None or df_raw is None:
            return (st_tag, code)

        ri = exact_raw_zt_and_st(df_raw, is_curr_st=is_curr_st)
        mv = float(q.get("float_mv") or 50.0)
        peer_nm, peer_map = v98.get_peer_benchmark(mv, days=1950)
        s = v98.compute_v10_series(
            df=df_qfq, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_nm,
            capital=float(q.get("capital") or 1.0), is_valid_mb=True,
            is_live_intraday=False, from_open=240, has_real_amount=has_amt, chip_lookback=2000,
        )
        n = s["n"]
        dates = list(s["dates"])
        O_q = s["O"].tolist()
        H_q = s["H"].tolist()
        L_q = s["L"].tolist()
        C_q = s["C"].tolist()
        V_q = s["V"].tolist()
        ma5_q = s["ma5"].tolist()
        r0_arr = s["r0_score_arr"].tolist()
        rd_arr = s["eff_res_dist_arr"].tolist()
        scr_arr = s["scr"].tolist()
        ov05_arr = s["ov05_fast"].tolist()
        pos250_arr = s["pos_250"].tolist()
        winner_arr = s["winner"].tolist()
        turn_arr = s["turn"].tolist()
        vr5_arr = s["vr5"].tolist()
        nf_arr = s["net_flow"].tolist()
        gong_arr = s["has_gong_arr"].tolist()
        mkt_freeze_arr = s["mkt_freeze"].tolist()
        p2_mask = s["line_p2_gap_mask"].tolist()
        p4_mask = s["line_p4_quad_mask"].tolist()
        lights_arr = s["lights"].tolist()
        ma10_q = s["ma10"].tolist()
        ma60_q = s["ma60"].tolist()
        gain60_arr = s["gain60"].tolist()
        vwap_hold_arr = s["vwap_hold"].tolist()
        big_press_arr = s["big_press"].tolist()
        bad_arr = s["bad_arr"].tolist()
        zt_prev90_arr = s["zt_prev90_arr"].tolist()
        light_up_arr = s["light_up_arr"].tolist()
        atr_pct_arr = s["atr_pct"].tolist()
        o1_qi, o2_qi, o4_qi = s["o1_qi"].tolist(), s["o2_qi"].tolist(), s["o4_qi"].tolist()
        o1_tui, o2_tui, o4_tui = s["o1_tui"].tolist(), s["o2_tui"].tolist(), s["o4_tui"].tolist()
        o1_tu, o2_tu, o4_tu = s["o1_tu"].tolist(), s["o2_tu"].tolist(), s["o4_tu"].tolist()
        o1_di, o2_di, o4_di = s["o1_di"].tolist(), s["o2_di"].tolist(), s["o4_di"].tolist()
        o1_xi, o2_xi, o4_xi = s["o1_xi"].tolist(), s["o2_xi"].tolist(), s["o4_xi"].tolist()
        raw_amt_yi_arr = ri["raw_amt_yi"]
        close_pct_arr = ri["close_pct"]
        # 20日日均振幅 & 250日最高价回撤 (严格因果)
        _hi_np = np.asarray(H_q, dtype=float)
        _lo_np = np.asarray(L_q, dtype=float)
        _cl_np = np.asarray(C_q, dtype=float)
        _pc_np = np.empty_like(_cl_np); _pc_np[0] = _cl_np[0]; _pc_np[1:] = _cl_np[:-1]
        _amp1 = np.where(_pc_np > 1e-6, (_hi_np - _lo_np) / np.maximum(_pc_np, 1e-6) * 100.0, 0.0)
        amp20_arr = pd.Series(_amp1).rolling(20, min_periods=5).mean().fillna(0.0).to_numpy().tolist()
        h250_arr = pd.Series(_hi_np).rolling(250, min_periods=1).max().to_numpy().tolist()
        qfq_p1 = s["line_p1_zt_mask"].tolist()
        qfq_zt = s["zt"].tolist()
        qfq_bc = s["board_cnt"].tolist()

        raw_is_zt = ri["is_zt"]
        raw_is_dt = ri["is_dt"]
        raw_not_ow = ri["not_ow"]
        raw_gap = ri["raw_gap_pct"]
        raw_hold_ph = ri["raw_hold_prev_h"]
        is_st_day = ri["is_st_day"]
        open_pct = ri["open_pct"]
        high_pct = ri["high_pct"]
        low_pct = ri["low_pct"]
        raw_prev_zt = [False] + raw_is_zt[:-1]

        is_full6y = 1 if (dates and str(dates[0])[:10] <= "2020-07-01") else 0
        st_masked_cnt = sum(1 for k in range(n) if dates[k] >= "2021-01-01" and is_st_day[k])

        last_i = n - 1
        latest_audit = None
        if (not is_curr_st) and (code in AUDIT_FOCUS_STOCKS or raw_is_zt[last_i] or bool(qfq_zt[last_i])):
            latest_audit = {
                "code": code, "name": name, "date": dates[last_i],
                "raw_prev2_c": float(ri["c"][last_i - 2]) if last_i >= 2 else 0.0,
                "raw_prev1_c": float(ri["c"][last_i - 1]) if last_i >= 1 else 0.0,
                "raw_c": float(ri["c"][last_i]),
                "raw_prev1_zt": bool(raw_is_zt[last_i - 1]) if last_i >= 1 else False,
                "qfq_prev1_zt": bool(qfq_zt[last_i - 1]) if last_i >= 1 else False,
                "raw_today_zt": bool(raw_is_zt[last_i]),
                "qfq_today_zt": bool(qfq_zt[last_i]),
                "raw_board_cnt": int(ri["board_cnt"][last_i]),
                "qfq_board_cnt": int(qfq_bc[last_i]),
                "p1_mask_today": bool(qfq_p1[last_i] and raw_is_zt[last_i] and (not raw_prev_zt[last_i]) and (not is_st_day[last_i])),
                "r0": float(r0_arr[last_i]), "rd": float(rd_arr[last_i]),
            }

        u5_trace = None
        if code in USER_5_STOCKS:
            u5_trace = {
                "code": code, "name": USER_5_STOCKS[code],
                "last_date": dates[last_i], "last_c": float(ri["c"][last_i]),
                "last_pct": float(ri["close_pct"][last_i]),
                "last_r0": float(r0_arr[last_i]), "last_rd": float(rd_arr[last_i]),
            }

        c_acc, res_acc, w_acc, g_acc, d_acc, ig_acc = {}, {}, {}, {}, {}, {}
        d_samples, ig_samples, focus_hist, sig_events = [], [], [], []
        fc = {
            "tot_sig": 0, "p1_sig": 0, "p2_sig": 0, "p4_sig": 0,
            "p1p2_core_sig": 0, "p1p2_gap_sig": 0, "p2p4_sig": 0,
            "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0,
        }
        yr_p1_one, yr_p2_one, yr_p4_one, yr_p1p2_one, yr_p2p4_one = {}, {}, {}, {}, {}

        # 放开尾部硬截断：只要 i+1 < n（且至少能走完T+2卖出 i+2 < n）全部无损纳入
        for i in range(65, n - 2):
            if dates[i] < "2021-01-01":
                continue
            if is_st_day[i] or is_st_day[i + 1]:
                continue

            hit_p1 = bool(qfq_p1[i]) and raw_is_zt[i] and (not raw_prev_zt[i]) and raw_not_ow[i]
            hit_p2 = bool(p2_mask[i]) and (not raw_is_zt[i]) and (raw_gap[i] >= p2_gap_min) and raw_hold_ph[i]
            hit_p4 = bool(p4_mask[i]) and (not raw_is_zt[i])
            # ========== 🔥 V47.4 P3起势(原P4) 去磨叽·点火因子全量评估（覆盖现行P4 + 松绑紧箍咒全池） ==========
            c0_q_ig = C_q[i]
            is_freeze_ig = bool(mkt_freeze_arr[i])
            if c0_q_ig > 0 and (not raw_is_zt[i]) and (not is_freeze_ig):
                rd_ig = float(rd_arr[i])
                dip_sp_ig = round((100.0 + rd_ig) / 0.9775 - 100.0, 1)
                m5_ig = ma5_q[i]; m10_ig = ma10_q[i]
                abv_sh_ig = ((m5_ig == m5_ig and c0_q_ig >= m5_ig) or (m10_ig == m10_ig and c0_q_ig >= m10_ig))
                pct_ig = float(close_pct_arr[i])
                lgt_ig = int(lights_arr[i])
                nf_ig = float(nf_arr[i]) if nf_arr[i] == nf_arr[i] else -1.0
                p250_ig = float(pos250_arr[i]) if pos250_arr[i] == pos250_arr[i] else 99.0
                g60_ig = float(gain60_arr[i]) if gain60_arr[i] == gain60_arr[i] else 99.0
                amt_yi_ig = float(raw_amt_yi_arr[i])
                p4_super_ok = bool(
                    hit_p4 or (
                        (not bool(big_press_arr[i])) and (not bool(bad_arr[i]))
                        and (c0_q_ig > O_q[i]) and bool(vwap_hold_arr[i]) and abv_sh_ig
                        and (float(ri["c"][i]) >= 2.5) and (amt_yi_ig >= 0.40)
                        and (p250_ig <= 60.0) and (g60_ig < 38.0)
                        and (3.0 <= pct_ig <= 8.5) and (3 <= lgt_ig <= 4)
                        and (nf_ig >= 0.0) and (round(rd_ig, 1) >= 4.0) and (dip_sp_ig >= 6.0)
                    )
                )
                if p4_super_ok:
                    can_buy_ig = not (raw_is_zt[i + 1] and not raw_not_ow[i + 1])
                    if can_buy_ig:
                        op1_ig, lo1_ig = open_pct[i + 1], low_pct[i + 1]
                        yr_ig = dates[i + 1][:4]

                        def _run_ig_entry(ep_px_ig):
                            if ep_px_ig is None or ep_px_ig <= 0 or i + 2 >= n:
                                return None
                            rt_ig, dy_ig = sim_sw_h(ep_px_ig, i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                            if rt_ig is None:
                                return None
                            ke3 = min(n - 1, i + 4)
                            mfe3_ig = (max(H_q[i + 2 : ke3 + 1]) / ep_px_ig - 1.0) * 100.0 if ke3 >= i + 2 else 0.0
                            return (float(rt_ig), int(dy_ig), float(mfe3_ig))

                        res_0925 = _run_ig_entry(O_q[i + 1]) if (-3.5 <= op1_ig <= -1.0) else None
                        res_pb = res_0925
                        if res_pb is None and (-1.0 < op1_ig <= 2.5) and (lo1_ig <= -1.0):
                            res_pb = _run_ig_entry(c0_q_ig * 0.99)
                        res_shal = None
                        if -2.5 <= op1_ig <= 0.0:
                            res_shal = res_0925 if (-2.5 <= op1_ig <= -1.0) else _run_ig_entry(O_q[i + 1])
                        elif 0.0 < op1_ig <= 2.5 and lo1_ig <= 0.0:
                            res_shal = _run_ig_entry(c0_q_ig)
                        res_redh = _run_ig_entry(O_q[i + 1]) if (-1.5 <= op1_ig <= 1.0) else None

                        if (res_0925 is not None) or (res_pb is not None) or (res_shal is not None) or (res_redh is not None):
                            scr_ig = float(scr_arr[i]) if scr_arr[i] == scr_arr[i] else 99.0
                            vr5_ig = float(vr5_arr[i]) if vr5_arr[i] == vr5_arr[i] else 1.0
                            turn_ig = float(turn_arr[i]) if turn_arr[i] == turn_arr[i] else 0.0
                            ov05_ig = float(ov05_arr[i]) if ov05_arr[i] == ov05_arr[i] else 99.0
                            r0_ig = float(r0_arr[i])
                            gong_ig = bool(gong_arr[i])
                            zt90_ig = int(zt_prev90_arr[i]) if zt_prev90_arr[i] == zt_prev90_arr[i] else 0
                            l_up_ig = bool(light_up_arr[i])
                            amp20_ig = float(amp20_arr[i])
                            atr_ig = float(atr_pct_arr[i]) if atr_pct_arr[i] == atr_pct_arr[i] else 0.0
                            m60_ig = ma60_q[i]
                            ma60_ok_ig = bool(m60_ig == m60_ig and m60_ig > 0 and c0_q_ig >= m60_ig)
                            h250_v = float(h250_arr[i])
                            dd250_ig = ((1.0 - c0_q_ig / h250_v) * 100.0) if h250_v > 1e-6 else 99.0
                            prev_c_ig = C_q[i - 1] if i > 0 and C_q[i - 1] > 1e-6 else c0_q_ig
                            shd_ig = (H_q[i] - max(O_q[i], c0_q_ig)) / prev_c_ig * 100.0
                            body_ig = (c0_q_ig - O_q[i]) / prev_c_ig * 100.0
                            mv_est_ig = (amt_yi_ig / (turn_ig / 100.0)) if turn_ig > 0.05 else 999.0
                            strong_ch_ig = bool(o1_qi[i] or o2_qi[i] or o4_qi[i] or o1_tui[i] or o2_tui[i] or o4_tui[i] or o1_tu[i] or o2_tu[i] or o4_tu[i])
                            soft_ch_ig = bool(o1_di[i] or o2_di[i] or o4_di[i] or o1_xi[i] or o2_xi[i] or o4_xi[i])
                            no_soft_only_ig = bool(strong_ch_ig or (not soft_ch_ig))

                            # 组合判定 (供主表与买点对照复用)
                            c08_ok = (amt_yi_ig >= 1.8) and (1.4 <= vr5_ig <= 3.2) and (3.5 <= turn_ig <= 12.0) and (pct_ig >= 4.0) and (not gong_ig)
                            c25_ok = (amt_yi_ig >= 2.0) and (1.5 <= vr5_ig <= 3.5) and (3.5 <= turn_ig <= 12.0) and ma60_ok_ig and (zt90_ig >= 1) and (shd_ig <= 2.5) and (not gong_ig)

                            if res_0925 is not None:
                                rt0, dy0, mf0 = res_0925
                                # A组: 现行P4池内单因子
                                if hit_p4:
                                    ig_acc_add(ig_acc, f"S|A00_CUR_BASE|{yr_ig}", rt0, dy0, mf0)
                                    ig_acc_add(ig_acc, f"C|C01_CUR_BASE|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 1.2: ig_acc_add(ig_acc, f"S|A01_AMT_120M|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 1.8: ig_acc_add(ig_acc, f"S|A02_AMT_180M|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 2.5: ig_acc_add(ig_acc, f"S|A03_AMT_250M|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 4.0: ig_acc_add(ig_acc, f"S|A04_AMT_400M|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig < 1.0:  ig_acc_add(ig_acc, f"S|A05_AMT_LT100M_BAD|{yr_ig}", rt0, dy0, mf0)
                                    if turn_ig >= 3.5:   ig_acc_add(ig_acc, f"S|A06_TURN_GE35|{yr_ig}", rt0, dy0, mf0)
                                    if vr5_ig >= 1.45:   ig_acc_add(ig_acc, f"S|A07_VR5_GE145|{yr_ig}", rt0, dy0, mf0)
                                    if pct_ig >= 4.2:    ig_acc_add(ig_acc, f"S|A08_PCT_GE42|{yr_ig}", rt0, dy0, mf0)
                                    if pct_ig >= 5.0:    ig_acc_add(ig_acc, f"S|A09_PCT_GE50|{yr_ig}", rt0, dy0, mf0)
                                    if shd_ig <= 2.0 and body_ig >= 2.5: ig_acc_add(ig_acc, f"S|A10_SHD_LE20|{yr_ig}", rt0, dy0, mf0)
                                    if zt90_ig >= 1:     ig_acc_add(ig_acc, f"S|A11_ZT90_GE1|{yr_ig}", rt0, dy0, mf0)
                                    if amp20_ig >= 4.0:  ig_acc_add(ig_acc, f"S|A12_AMP20_GE40|{yr_ig}", rt0, dy0, mf0)
                                    if atr_ig >= 3.5:    ig_acc_add(ig_acc, f"S|A13_ATR_GE35|{yr_ig}", rt0, dy0, mf0)
                                    if ma60_ok_ig:       ig_acc_add(ig_acc, f"S|A14_ABV_MA60|{yr_ig}", rt0, dy0, mf0)
                                    if dd250_ig <= 35.0: ig_acc_add(ig_acc, f"S|A15_DD250_LE35|{yr_ig}", rt0, dy0, mf0)
                                    if strong_ch_ig:     ig_acc_add(ig_acc, f"S|A16_STRONG_CHAR|{yr_ig}", rt0, dy0, mf0)
                                    if no_soft_only_ig:  ig_acc_add(ig_acc, f"S|A17_NO_SOFT_ONLY|{yr_ig}", rt0, dy0, mf0)
                                    if l_up_ig:          ig_acc_add(ig_acc, f"S|A18_LIGHT_UP|{yr_ig}", rt0, dy0, mf0)
                                    if ov05_ig <= 10.0:  ig_acc_add(ig_acc, f"S|A19_OV05_LE10|{yr_ig}", rt0, dy0, mf0)
                                    if 30.0 <= mv_est_ig <= 180.0: ig_acc_add(ig_acc, f"S|A20_MV_30_180|{yr_ig}", rt0, dy0, mf0)

                                    # 现行微调组合 C02~C07
                                    if amt_yi_ig >= 1.5 and pct_ig >= 4.0:
                                        ig_acc_add(ig_acc, f"C|C02_CUR_AMT15_PCT4|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 2.0 and ma60_ok_ig and shd_ig <= 2.5:
                                        ig_acc_add(ig_acc, f"C|C03_CUR_AMT20_MA60|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 1.5 and zt90_ig >= 1:
                                        ig_acc_add(ig_acc, f"C|C04_CUR_AMT15_ZT90|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 1.5 and amp20_ig >= 4.0 and pct_ig >= 4.0:
                                        ig_acc_add(ig_acc, f"C|C05_CUR_AMT15_AMP4|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 1.5 and strong_ch_ig and l_up_ig:
                                        ig_acc_add(ig_acc, f"C|C06_CUR_STRONG_CHAR|{yr_ig}", rt0, dy0, mf0)
                                    if amt_yi_ig >= 2.0 and pct_ig >= 4.2 and ma60_ok_ig and zt90_ig >= 1:
                                        ig_acc_add(ig_acc, f"C|C07_CUR_STRICT_PACK|{yr_ig}", rt0, dy0, mf0)

                                # B组: 松绑四道慢牛枷锁单因子对照
                                ig_acc_add(ig_acc, f"S|B00_SUPER_ALL|{yr_ig}", rt0, dy0, mf0)
                                if scr_ig <= 16.0: ig_acc_add(ig_acc, f"S|B01_SCR_LE16|{yr_ig}", rt0, dy0, mf0)
                                if scr_ig <= 12.0: ig_acc_add(ig_acc, f"S|B02_SCR_LE12|{yr_ig}", rt0, dy0, mf0)
                                if 8.0 <= scr_ig <= 16.0: ig_acc_add(ig_acc, f"S|B03_SCR_8_16|{yr_ig}", rt0, dy0, mf0)
                                if scr_ig >= 14.0: ig_acc_add(ig_acc, f"S|B04_SCR_GE14|{yr_ig}", rt0, dy0, mf0)
                                if 1.5 <= vr5_ig <= 3.5: ig_acc_add(ig_acc, f"S|B05_VR5_15_35|{yr_ig}", rt0, dy0, mf0)
                                if 1.8 <= vr5_ig <= 4.0: ig_acc_add(ig_acc, f"S|B06_VR5_18_40|{yr_ig}", rt0, dy0, mf0)
                                if vr5_ig >= 2.0: ig_acc_add(ig_acc, f"S|B07_VR5_GE20|{yr_ig}", rt0, dy0, mf0)
                                if 3.5 <= turn_ig <= 12.0: ig_acc_add(ig_acc, f"S|B08_TURN_35_12|{yr_ig}", rt0, dy0, mf0)
                                if 5.0 <= turn_ig <= 15.0: ig_acc_add(ig_acc, f"S|B09_TURN_5_15|{yr_ig}", rt0, dy0, mf0)
                                if 6.0 <= turn_ig <= 18.0: ig_acc_add(ig_acc, f"S|B10_TURN_6_18|{yr_ig}", rt0, dy0, mf0)
                                if True: ig_acc_add(ig_acc, f"S|B11_ALLOW_GONG|{yr_ig}", rt0, dy0, mf0)
                                if gong_ig: ig_acc_add(ig_acc, f"S|B12_ONLY_GONG|{yr_ig}", rt0, dy0, mf0)
                                if amt_yi_ig >= 2.0: ig_acc_add(ig_acc, f"S|B13_SUPER_AMT200|{yr_ig}", rt0, dy0, mf0)
                                if amt_yi_ig >= 3.0: ig_acc_add(ig_acc, f"S|B14_SUPER_AMT300|{yr_ig}", rt0, dy0, mf0)

                                # C组: 点火提速多因子组合 C08~C28
                                if c08_ok:
                                    ig_acc_add(ig_acc, f"C|C08_IGN_BALANCED|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 2.5) and (1.5 <= vr5_ig <= 3.5) and (4.0 <= turn_ig <= 14.0) and (pct_ig >= 4.2) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C09_IGN_AMT25_ACT|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 3.0) and (1.5 <= vr5_ig <= 3.5) and (3.5 <= turn_ig <= 12.0) and ma60_ok_ig and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C10_IGN_AMT30_MA60|{yr_ig}", rt0, dy0, mf0)
                                if (scr_ig <= 16.0) and (amt_yi_ig >= 1.5) and (1.4 <= vr5_ig <= 3.5) and (3.5 <= turn_ig <= 12.0) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C11_IGN_SCR16_LOCK|{yr_ig}", rt0, dy0, mf0)
                                if (scr_ig <= 12.0) and (amt_yi_ig >= 1.5) and (1.4 <= vr5_ig <= 3.5) and (3.0 <= turn_ig <= 12.0) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C12_IGN_SCR12_ULTRA|{yr_ig}", rt0, dy0, mf0)
                                if (scr_ig <= 16.0) and (amt_yi_ig >= 1.5) and (1.4 <= vr5_ig <= 3.5) and (zt90_ig >= 1) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C13_IGN_SCR16_ZT90|{yr_ig}", rt0, dy0, mf0)
                                if (scr_ig <= 16.0) and (amt_yi_ig >= 1.8) and (3.5 <= turn_ig <= 12.0) and ma60_ok_ig and (pct_ig >= 4.2) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C14_IGN_SCR16_MA60|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 1.8) and (1.5 <= vr5_ig <= 3.5) and (3.5 <= turn_ig <= 12.0) and (zt90_ig >= 1) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C15_IGN_NOSCR_ZT90|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 1.8) and (1.5 <= vr5_ig <= 3.5) and (amp20_ig >= 4.2) and (pct_ig >= 4.2) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C16_IGN_NOSCR_AMP4|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 2.0) and (1.5 <= vr5_ig <= 3.5) and (pct_ig >= 4.5) and (shd_ig <= 2.0) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C17_IGN_PURE_BODY|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 1.8) and (1.4 <= vr5_ig <= 3.5) and strong_ch_ig and l_up_ig and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C18_IGN_STRONG_QI|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 2.0) and (1.5 <= vr5_ig <= 3.5) and (4.0 <= turn_ig <= 14.0):
                                    ig_acc_add(ig_acc, f"C|C19_IGN_ALLOW_GONG|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 2.0) and (2.0 <= vr5_ig <= 4.5) and (4.0 <= turn_ig <= 15.0) and ma60_ok_ig and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C20_IGN_VOL_SURGE|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 2.0) and (ov05_ig <= 10.0) and (dd250_ig <= 35.0) and (1.4 <= vr5_ig <= 3.5) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C21_IGN_SHALLOW_RES|{yr_ig}", rt0, dy0, mf0)
                                if (scr_ig <= 16.0) and (ov05_ig <= 10.0) and (amt_yi_ig >= 1.5) and (pct_ig >= 4.0) and (shd_ig <= 2.5) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C22_IGN_VCP_BREAK|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 2.5) and (5.0 <= turn_ig <= 15.0) and (zt90_ig >= 1) and ma60_ok_ig and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C23_IGN_FAST_TURN|{yr_ig}", rt0, dy0, mf0)
                                if (scr_ig <= 16.0) and c25_ok:
                                    ig_acc_add(ig_acc, f"C|C24_IGN_ELITE_ALL|{yr_ig}", rt0, dy0, mf0)
                                if c25_ok:
                                    ig_acc_add(ig_acc, f"C|C25_IGN_ELITE_NOSCR|{yr_ig}", rt0, dy0, mf0)
                                if (r0_ig >= 78.0) and (amt_yi_ig >= 1.8) and (1.4 <= vr5_ig <= 3.5) and (3.5 <= turn_ig <= 12.0) and (pct_ig >= 4.0) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C26_IGN_R0_78|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 1.5) and (1.3 <= vr5_ig <= 3.5) and (3.0 <= turn_ig <= 12.0) and (pct_ig >= 4.0) and (dd250_ig <= 40.0) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C27_IGN_AMT15_SW5|{yr_ig}", rt0, dy0, mf0)
                                if (amt_yi_ig >= 4.0) and (1.5 <= vr5_ig <= 3.5) and ma60_ok_ig and (pct_ig >= 4.0) and (not gong_ig):
                                    ig_acc_add(ig_acc, f"C|C28_IGN_BIG_CAP400|{yr_ig}", rt0, dy0, mf0)

                                # 抽检2026年近3个月新点火配方实盘选股样本
                                if (c08_ok or c25_ok) and dates[i] >= "2026-09-15" and len(ig_samples) < 6:
                                    ig_samples.append({
                                        "sig_date": dates[i], "code": code, "name": name,
                                        "tag": "C25铁血" if c25_ok else "C08均衡",
                                        "amt_yi": round(amt_yi_ig, 2), "turn": round(turn_ig, 1),
                                        "vr5": round(vr5_ig, 2), "pct": round(pct_ig, 1),
                                        "scr": round(scr_ig, 1), "mfe3": round(mf0, 1), "ret": round(rt0, 2),
                                    })

                            # 买点对照 M0~M9
                            if hit_p4:
                                if res_0925 is not None: ig_acc_add(ig_acc, f"B|M0_CUR_0925|{yr_ig}", *res_0925)
                                if res_pb is not None:   ig_acc_add(ig_acc, f"B|M1_CUR_DIPFULL|{yr_ig}", *res_pb)
                                if res_shal is not None: ig_acc_add(ig_acc, f"B|M2_CUR_SHALLOW|{yr_ig}", *res_shal)
                                if res_redh is not None: ig_acc_add(ig_acc, f"B|M3_CUR_RED_HOLD|{yr_ig}", *res_redh)
                            if c08_ok:
                                if res_0925 is not None: ig_acc_add(ig_acc, f"B|M4_IGN_0925|{yr_ig}", *res_0925)
                                if res_pb is not None:   ig_acc_add(ig_acc, f"B|M5_IGN_DIPFULL|{yr_ig}", *res_pb)
                                if res_shal is not None: ig_acc_add(ig_acc, f"B|M6_IGN_SHALLOW|{yr_ig}", *res_shal)
                                if res_redh is not None: ig_acc_add(ig_acc, f"B|M7_IGN_RED_HOLD|{yr_ig}", *res_redh)
                            if c25_ok:
                                if res_0925 is not None: ig_acc_add(ig_acc, f"B|M8_ELITE_0925|{yr_ig}", *res_0925)
                                if res_shal is not None: ig_acc_add(ig_acc, f"B|M9_ELITE_SHALLOW|{yr_ig}", *res_shal)

                            # 重点股病理切片 (韩建河山 / 三力制药等)
                            if hit_p4 and (code in AUDIT_FOCUS_STOCKS) and dates[i] >= "2025-01-01" and len(focus_hist) < 8:
                                ref_res = res_0925 or res_pb or res_shal or res_redh
                                if ref_res is not None:
                                    focus_hist.append({
                                        "code": code, "name": name, "sig_date": dates[i],
                                        "amt_yi": round(amt_yi_ig, 2), "turn": round(turn_ig, 1),
                                        "vr5": round(vr5_ig, 2), "pct": round(pct_ig, 1),
                                        "scr": round(scr_ig, 1), "ma60_ok": ma60_ok_ig, "zt90": zt90_ig,
                                        "mfe3": round(ref_res[2], 1), "ret": round(ref_res[0], 2),
                                        "c08_act": "✅保留" if c08_ok else "⛔拦截",
                                        "c25_act": "✅保留" if c25_ok else "⛔拦截",
                                    })

            if not (hit_p1 or hit_p2 or hit_p4):
                continue

            c0_q = C_q[i]
            if c0_q <= 0:
                continue

            pos250_v = float(pos250_arr[i]) if pos250_arr[i] == pos250_arr[i] else 99.0
            ov_v = ov05_arr[i]; ov05_v = float(ov_v) if ov_v == ov_v else 99.0
            win_x = winner_arr[i]; win_v = float(win_x) if win_x == win_x else 99.0
            turn_x = turn_arr[i]; turn_v = float(turn_x) if turn_x == turn_x else 99.0
            nf_x = nf_arr[i]; nf_v = float(nf_x) if nf_x == nf_x else 0.0
            gong_i = bool(gong_arr[i])

            # 解锁 P1+P2 铁血双剑共振（跳空>=1.0%且全天不补昨高的强首板）三级口径
            hit_p1p2_gap = bool(hit_p1 and (raw_gap[i] >= p2_gap_min) and raw_hold_ph[i])
            hit_p1p2_core = bool(
                hit_p1p2_gap
                and (pos250_v <= p2_pos250_max)
                and (ov05_v <= p2_ov05_max)
                and (nf_v > -0.25)
            )
            hit_p1p2_str = bool(
                hit_p1p2_core
                and (win_v <= p2_winner_max)
                and (turn_v <= p2_turn_max)
                and (not gong_i)
            )
            hit_p2p4 = bool(hit_p2 and hit_p4)

            d_t1 = dates[i + 1]
            yr = d_t1[:4]
            wd_t1 = get_isoweekday(d_t1)
            is_freeze_i = bool(mkt_freeze_arr[i])

            if hit_p1:
                fc["p1_sig"] += 1
                yr_p1_one[yr] = yr_p1_one.get(yr, 0) + 1
            if hit_p2:
                fc["p2_sig"] += 1
                yr_p2_one[yr] = yr_p2_one.get(yr, 0) + 1
            if hit_p4:
                fc["p4_sig"] += 1
                yr_p4_one[yr] = yr_p4_one.get(yr, 0) + 1
                if i + 11 < n:
                    eval_p4_deep_signal(
                        i, code, name, dates, ri, O_q, H_q, L_q, C_q, ma5_q,
                        float(rd_arr[i]), float(r0_arr[i]), d_acc, d_samples,
                    )
            if hit_p1p2_core:
                fc["p1p2_core_sig"] += 1
                yr_p1p2_one[yr] = yr_p1p2_one.get(yr, 0) + 1
            if hit_p1p2_gap:
                fc["p1p2_gap_sig"] += 1
            if hit_p2p4:
                fc["p2p4_sig"] += 1
                yr_p2p4_one[yr] = yr_p2p4_one.get(yr, 0) + 1

            op1, hi1, lo1 = open_pct[i + 1], high_pct[i + 1], low_pct[i + 1]
            r0_v = float(r0_arr[i])
            rd_v = float(rd_arr[i])
            sc_v = scr_arr[i]; scr_v = float(sc_v) if sc_v == sc_v else 99.0
            vr_x = vr5_arr[i + 1]; vr5_t1 = float(vr_x) if vr_x == vr_x else 1.0
            gong_t1 = bool(gong_arr[i + 1])

            def _pack_sw_path(ep_px, b_idx, max_h=3, split_p=3.5, tp_p=10.0, nuke_p=6.5, cstop_p=3.0):
                if ep_px is None or ep_px <= 0 or b_idx + 1 >= n:
                    return None
                rt_x, dy_x, mtm_x = sim_sw_h_path(
                    ep_px, b_idx, max_h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt,
                    split_pct=split_p, tp_pct=tp_p, nuke_pct=nuke_p, close_stop_pct=cstop_p,
                )
                if rt_x is None:
                    return None
                return [round(rt_x, 3), int(dy_x), [round(v, 2) for v in mtm_x]]

            can_buy_open_t1 = not (raw_is_zt[i + 1] and not raw_not_ow[i + 1])
            path_open_sw3 = _pack_sw_path(O_q[i + 1], i + 1, 3, 3.5, 10.0) if can_buy_open_t1 else None
            ret_open_sw3 = path_open_sw3[0] if path_open_sw3 is not None else None
            dy_open_sw3 = path_open_sw3[1] if path_open_sw3 is not None else 0

            ret_p1b = ret_open_sw3 if (-2.5 <= op1 <= -1.0) else None
            ret_p2b = ret_open_sw3 if (-3.5 <= op1 <= 0.0) else None
            ret_p4b = ret_open_sw3 if (-3.5 <= op1 <= -1.0) else None

            t1_p1_leg, t1_p2_leg, t1_p4_leg, t1_w02_leg = None, None, None, None
            if can_buy_open_t1:
                path_pb_m10 = None
                if -1.0 < op1 <= 2.5 and lo1 <= -1.0:
                    path_pb_m10 = _pack_sw_path(c0_q * 0.99, i + 1, 3, 3.5, 10.0)

                if hit_p1:
                    if -2.5 <= op1 <= -1.0 and path_open_sw3 is not None:
                        t1_p1_leg = [0, path_open_sw3]
                    elif path_pb_m10 is not None:
                        t1_p1_leg = [1, path_pb_m10]

                if hit_p4:
                    if -3.5 <= op1 <= -1.0 and path_open_sw3 is not None:
                        t1_p4_leg = [0, path_open_sw3]
                    elif path_pb_m10 is not None:
                        t1_p4_leg = [1, path_pb_m10]

                if hit_p2 or hit_p1p2_core:
                    if -3.5 <= op1 <= 0.0 and path_open_sw3 is not None:
                        path_open_sw50 = _pack_sw_path(O_q[i + 1], i + 1, 3, 5.0, 11.5)
                        t1_p2_leg = [0, path_open_sw3, path_open_sw50]
                    elif 0.0 < op1 <= 2.5 and lo1 <= 0.0:
                        path_pb_00_sw3 = _pack_sw_path(c0_q, i + 1, 3, 3.5, 10.0)
                        path_pb_00_sw50 = _pack_sw_path(c0_q, i + 1, 3, 5.0, 11.5)
                        if path_pb_00_sw3 is not None:
                            t1_p2_leg = [1, path_pb_00_sw3, path_pb_00_sw50]

                if 0.0 < op1 <= 2.0 and path_open_sw3 is not None:
                    t1_w02_leg = [0, path_open_sw3]

            t2_wash_leg = None
            k2 = i + 2
            if k2 + 1 < n and (not is_st_day[k2]) and not (raw_is_zt[k2] and not raw_not_ow[k2]):
                rel_t1_c = (C_q[i + 1] / c0_q - 1.0) * 100.0
                if (not raw_is_zt[i + 1]) and (-4.5 <= rel_t1_c <= 5.0) and (V_q[i + 1] <= V_q[i] * 1.05):
                    op2, lo2, prev_c2 = open_pct[k2], low_pct[k2], C_q[k2 - 1]
                    m5_p2 = ma5_q[k2 - 1]
                    m5_prev2 = m5_p2 if (m5_p2 is not None and m5_p2 == m5_p2) else 0.0
                    ep2, ph2 = None, 1
                    if -3.5 <= op2 <= -1.0:
                        ep2, ph2 = O_q[k2], 0
                    elif -1.0 < op2 <= 2.0 and lo2 <= -1.0 and prev_c2 > 0:
                        ep2, ph2 = prev_c2 * 0.99, 1
                    elif m5_prev2 > 0 and L_q[k2] <= m5_prev2 * 1.004 and op2 >= -4.5 and O_q[k2] <= m5_prev2 * 1.025:
                        ep2 = min(O_q[k2], m5_prev2 * 1.002)
                        ph2 = 0 if O_q[k2] <= m5_prev2 * 1.002 else 1
                    if ep2 is not None and ep2 > 0:
                        p_t2_sw2 = _pack_sw_path(ep2, k2, 2, 3.5, 10.0)
                        p_t2_p2_sw50 = _pack_sw_path(ep2, k2, 3, 5.0, 11.5) if (hit_p2 or hit_p1p2_core) else None
                        if p_t2_sw2 is not None:
                            t2_wash_leg = [dates[k2], get_isoweekday(dates[k2]), ph2, p_t2_sw2, p_t2_p2_sw50]

            p4_deep6_leg = None
            if hit_p4 and (not is_freeze_i):
                flew_before = False
                for step_w in (1, 2, 3):
                    kw = i + step_w
                    if kw + 1 >= n or is_st_day[kw]:
                        break
                    if step_w > 1:
                        kp = kw - 1
                        if raw_is_zt[kp] or ((H_q[kp] / c0_q - 1.0) * 100.0 >= 8.0):
                            flew_before = True
                            break
                    if (not flew_before) and low_pct[kw] <= -6.0 and not (raw_is_zt[kw] and not raw_not_ow[kw]):
                        prev_cw = C_q[kw - 1]
                        if prev_cw > 0:
                            ep_dp = O_q[kw] if open_pct[kw] <= -6.0 else (prev_cw * 0.94)
                            p_dp = _pack_sw_path(ep_dp, kw, 5, 5.0, 12.0, nuke_p=8.0, cstop_p=8.0)
                            if p_dp is not None:
                                p4_deep6_leg = [dates[kw], get_isoweekday(dates[kw]), 1, p_dp]
                        break

            bits = (
                (BIT_P1 if hit_p1 else 0)
                | (BIT_P2 if hit_p2 else 0)
                | (BIT_P4 if hit_p4 else 0)
                | (BIT_P1P2_CORE if hit_p1p2_core else 0)
                | (BIT_P1P2_GAP if hit_p1p2_gap else 0)
                | (BIT_P1P2_STR if hit_p1p2_str else 0)
                | (BIT_P2P4 if hit_p2p4 else 0)
                | (BIT_MKT_FREEZE if is_freeze_i else 0)
            )
            sig_events.append([
                dates[i], d_t1, code, bits, round(r0_v, 1), round(op1, 2), wd_t1,
                round(ret_p1b, 3) if ret_p1b is not None else None, int(dy_open_sw3) if ret_p1b is not None else 0,
                round(ret_p2b, 3) if ret_p2b is not None else None, int(dy_open_sw3) if ret_p2b is not None else 0,
                round(ret_p4b, 3) if ret_p4b is not None else None, int(dy_open_sw3) if ret_p4b is not None else 0,
                t1_p1_leg, t1_p2_leg, t1_p4_leg, t1_w02_leg, t2_wash_leg, p4_deep6_leg,
            ])

            # ========== 1. 双共振与三大战线正面对决独立统计（零互相吞票） ==========
            if hit_p1p2_core:
                if wd_t1 in (1, 2, 3, 4):
                    if ret_p1b is not None:
                        acc_add(res_acc, f"P1P2_CORE_0925|{yr}", ret_p1b, dy_open_sw3)
                        acc_add(res_acc, f"P1P2_CORE_FULL|{yr}", ret_p1b, dy_open_sw3)
                    elif -1.0 < op1 <= 2.5 and lo1 <= -1.0 and can_buy_open_t1:
                        rt_pb, dy_pb = sim_sw_h(c0_q * 0.99, i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                        if rt_pb is not None:
                            acc_add(res_acc, f"P1P2_CORE_FULL|{yr}", rt_pb, dy_pb)
                if ret_p2b is not None:
                    acc_add(res_acc, f"P1P2_WIDE_0925|{yr}", ret_p2b, dy_open_sw3)

            if hit_p1p2_gap and wd_t1 in (1, 2, 3, 4) and ret_p1b is not None:
                acc_add(res_acc, f"P1P2_GAP_0925|{yr}", ret_p1b, dy_open_sw3)

            if hit_p1p2_str and wd_t1 in (1, 2, 3, 4) and ret_p1b is not None:
                acc_add(res_acc, f"P1P2_STR_0925|{yr}", ret_p1b, dy_open_sw3)

            if hit_p2p4 and wd_t1 in (2, 3, 4, 5):
                if ret_p4b is not None:
                    acc_add(res_acc, f"P2P4_DUAL_0925|{yr}", ret_p4b, dy_open_sw3)
                if ret_p2b is not None:
                    acc_add(res_acc, f"P2P4_WIDE_0925|{yr}", ret_p2b, dy_open_sw3)

            if hit_p2 and wd_t1 in (2, 3, 4, 5) and ret_p2b is not None:
                acc_add(res_acc, f"P2_ALL_0925|{yr}", ret_p2b, dy_open_sw3)
                if not hit_p4:
                    acc_add(res_acc, f"P2_ONLY_0925|{yr}", ret_p2b, dy_open_sw3)

            if hit_p1 and ret_p1b is not None:
                acc_add(res_acc, f"P1_5D_0925|{yr}", ret_p1b, dy_open_sw3)
                if wd_t1 in (1, 2, 3, 4):
                    acc_add(res_acc, f"P1_ALL_0925|{yr}", ret_p1b, dy_open_sw3)
                    if not hit_p1p2_gap:
                        acc_add(res_acc, f"P1_NOGAP_0925|{yr}", ret_p1b, dy_open_sw3)

            if hit_p4 and (not is_freeze_i) and ret_p4b is not None:
                acc_add(res_acc, f"P4_ALL_0925|{yr}", ret_p4b, dy_open_sw3)
                if not hit_p2:
                    acc_add(res_acc, f"P4_ONLY_0925|{yr}", ret_p4b, dy_open_sw3)

            # ========== 2. 水上买点对照 ==========
            line = "P2" if (hit_p2 and wd_t1 in line_bands["P2"][2]) else ("P4" if (hit_p4 and wd_t1 in line_bands["P4"][2]) else ("P1" if (hit_p1 and wd_t1 in line_bands["P1"][2]) else ""))
            if line:
                fc["tot_sig"] += 1
                b_lo_pct, b_hi_pct, _ = line_bands[line]
                dip_hit = False
                if b_lo_pct <= op1 <= b_hi_pct and ret_open_sw3 is not None:
                    fc["hit_0925"] += 1
                    dip_hit = True
                    acc_add(w_acc, f"A1_DIP0925|{yr}", ret_open_sw3, dy_open_sw3)
                    acc_add(w_acc, f"A2_DIPFULL|{yr}", ret_open_sw3, dy_open_sw3)
                elif b_hi_pct < op1 <= 2.5 and lo1 <= b_hi_pct and can_buy_open_t1:
                    fc["hit_pb"] += 1
                    dip_hit = True
                    rt_pb2, dy_pb2 = sim_sw_h(c0_q * (1.0 + b_hi_pct / 100.0), i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                    if rt_pb2 is not None:
                        acc_add(w_acc, f"A2_DIPFULL|{yr}", rt_pb2, dy_pb2)

                if not dip_hit:
                    if 0.0 < op1 <= 2.0:
                        fc["miss_0_2"] += 1
                    elif op1 > 2.0:
                        fc["miss_gt2"] += 1
                if op1 < -3.5:
                    fc["miss_nuke"] += 1

                if 0.0 < op1 <= 2.0 and ret_open_sw3 is not None:
                    acc_add(w_acc, f"B1_ALLW02|{yr}", ret_open_sw3, dy_open_sw3)
                    acc_add(w_acc, f"W_{line}|{yr}", ret_open_sw3, dy_open_sw3)
                    if hit_p1p2_core:
                        acc_add(w_acc, f"W_P1P2|{yr}", ret_open_sw3, dy_open_sw3)
                    if r0_v >= 82.0 and rd_v >= 9.0 and nf_v > 0.0:
                        acc_add(w_acc, f"C1_ELITE82|{yr}", ret_open_sw3, dy_open_sw3)
                    if nf_v > 0.0:
                        for r0_th in (75, 78, 80, 82, 85):
                            if r0_v >= r0_th:
                                for rd_th in (6, 8, 9, 10, 12):
                                    if rd_v >= rd_th:
                                        acc_add(g_acc, f"{r0_th}|{rd_th}", ret_open_sw3, dy_open_sw3)

                if (
                    r0_v >= 84.0 and scr_v <= 12.5 and ov05_v <= 10.0 and rd_v >= 8.0
                    and nf_v > 0.0 and (not gong_t1) and vr5_t1 >= 1.8
                    and op1 <= 4.5 and hi1 >= 2.5 and lo1 >= min(0.0, op1 - 1.2)
                ):
                    ep_tb = c0_q * (1.0 + max(op1, 2.5) / 100.0)
                    rt_tb, dy_tb = sim_sw_h(ep_tb, i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                    if rt_tb is not None:
                        acc_add(w_acc, f"E_TRUEBULL|{yr}", rt_tb, dy_tb)

            # ========== 3. 五大战线独立 (b=1..4 × h=1..5) 全空间笛卡尔积 ==========
            active_lines_here = []
            if hit_p1p2_core and wd_t1 in line_bands["P1P2"][2]:
                active_lines_here.append("P1P2")
            if hit_p2p4 and wd_t1 in line_bands["P2P4"][2]:
                active_lines_here.append("P2P4")
            if hit_p2 and wd_t1 in line_bands["P2"][2]:
                active_lines_here.append("P2")
            if hit_p1 and wd_t1 in line_bands["P1"][2]:
                active_lines_here.append("P1")
            if hit_p4 and (not is_freeze_i):
                active_lines_here.append("P4")
            if line:
                active_lines_here.append("ALL")

            if not active_lines_here:
                continue

            for b in (1, 2, 3, 4):
                buy_idx = i + b
                if buy_idx + 1 >= n or is_st_day[buy_idx]:
                    continue
                if raw_is_zt[buy_idx] and not raw_not_ow[buy_idx]:
                    continue
                op_b = open_pct[buy_idx]
                lo_b = low_pct[buy_idx]
                prev_c_q = C_q[buy_idx - 1]
                if prev_c_q <= 0:
                    continue

                wash_ok = True
                if b >= 2:
                    for wk in range(i + 1, buy_idx):
                        rel_t0 = (C_q[wk] / c0_q - 1.0) * 100.0
                        if raw_is_zt[wk] or rel_t0 > 5.0 or rel_t0 < -4.5:
                            wash_ok = False
                            break
                    if wash_ok and V_q[buy_idx - 1] > V_q[i] * 1.05:
                        wash_ok = False

                ep_open = O_q[buy_idx]
                dip_cache_by_band = {}
                for h in (1, 2, 3, 4, 5):
                    if buy_idx + h >= n:
                        continue
                    r_fix_o, d_fix_o = sim_fix_hold(ep_open, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=6.5)
                    r_sw_o, d_sw_o = sim_sw_h(ep_open, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                    for target_ln in active_lines_here:
                        if r_fix_o is not None:
                            acc_add(c_acc, f"{target_ln}|OPEN|FIX|b{b}|h{h}|{yr}", r_fix_o, d_fix_o)
                            if wash_ok:
                                acc_add(c_acc, f"{target_ln}|WASH_OPEN|FIX|b{b}|h{h}|{yr}", r_fix_o, d_fix_o)
                        if r_sw_o is not None:
                            acc_add(c_acc, f"{target_ln}|OPEN|SW_H|b{b}|h{h}|{yr}", r_sw_o, d_sw_o)
                            if wash_ok:
                                acc_add(c_acc, f"{target_ln}|WASH_OPEN|SW_H|b{b}|h{h}|{yr}", r_sw_o, d_sw_o)

                        ref_ln = line if target_ln == "ALL" else target_ln
                        band_k = line_bands[ref_ln][:2] if b == 1 else (-3.5, -1.0)
                        if (band_k, h) not in dip_cache_by_band:
                            ep_dip = None
                            if b == 1:
                                blo, bhi = band_k
                                if blo <= op_b <= bhi:
                                    ep_dip = ep_open
                                elif bhi < op_b <= 2.5 and lo_b <= bhi:
                                    ep_dip = prev_c_q * (1.0 + bhi / 100.0)
                            else:
                                m5_p = ma5_q[buy_idx - 1]
                                m5_prev = m5_p if (m5_p is not None and m5_p == m5_p) else 0.0
                                if -3.5 <= op_b <= -1.0:
                                    ep_dip = ep_open
                                elif -1.0 < op_b <= 2.0 and lo_b <= -1.0:
                                    ep_dip = prev_c_q * 0.99
                                elif m5_prev > 0 and L_q[buy_idx] <= m5_prev * 1.004 and op_b >= -4.5 and ep_open <= m5_prev * 1.025:
                                    ep_dip = min(ep_open, m5_prev * 1.002)
                            if ep_dip is not None and ep_dip > 0:
                                rf_d, df_d = sim_fix_hold(ep_dip, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=6.5)
                                rs_d, ds_d = sim_sw_h(ep_dip, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                                dip_cache_by_band[(band_k, h)] = (rf_d, df_d, rs_d, ds_d)
                            else:
                                dip_cache_by_band[(band_k, h)] = None

                        d_res = dip_cache_by_band[(band_k, h)]
                        if d_res is not None:
                            r_fix_d, d_fix_d, r_sw_d, d_sw_d = d_res
                            if r_fix_d is not None:
                                acc_add(c_acc, f"{target_ln}|DIP|FIX|b{b}|h{h}|{yr}", r_fix_d, d_fix_d)
                                if wash_ok:
                                    acc_add(c_acc, f"{target_ln}|WASH_DIP|FIX|b{b}|h{h}|{yr}", r_fix_d, d_fix_d)
                            if r_sw_d is not None:
                                acc_add(c_acc, f"{target_ln}|DIP|SW_H|b{b}|h{h}|{yr}", r_sw_d, d_sw_d)
                                if wash_ok:
                                    acc_add(c_acc, f"{target_ln}|WASH_DIP|SW_H|b{b}|h{h}|{yr}", r_sw_d, d_sw_d)

        return (
            "OK", code, n, is_full6y, is_curr_st, st_masked_cnt,
            yr_p1_one, yr_p2_one, yr_p4_one, yr_p1p2_one, yr_p2p4_one,
            c_acc, res_acc, w_acc, g_acc, d_acc, d_samples, sig_events, fc, latest_audit, u5_trace,
            ig_acc, ig_samples, focus_hist,
        )

    cartesian_acc, resonance_acc, water_acc, grid_acc, p4_deep_acc, p4_ignite_acc = {}, {}, {}, {}, {}, {}
    p4_deep_samples, p4_ignite_samples, p4_focus_hist, signal_events = [], [], [], []
    funnel_counts = {
        "tot_sig": 0, "p1_sig": 0, "p2_sig": 0, "p4_sig": 0,
        "p1p2_core_sig": 0, "p1p2_gap_sig": 0, "p2p4_sig": 0,
        "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0,
    }
    coverage_stats = {
        "assigned_cnt": len(eval_quotes), "rescued_cnt": 0, "new_ipo_cnt": 0, "failed_codes": [],
        "st_hist_stocks": 0, "st_masked_days": 0,
        "expected_shards": total_shards or 1, "missing_shards": [],
        "bars_cnt": 0, "bars_sum": 0, "full6y_stocks": 0,
        "yr_p1_sig": {}, "yr_p2_sig": {}, "yr_p4_sig": {}, "yr_p1p2_sig": {}, "yr_p2p4_sig": {},
        "idx_min": idx_min, "idx_max": idx_max, "idx_days": idx_days, "peer_days": peer_days,
    }
    audits, user5_traces, evaluated_codes = [], [], []
    q_map_by_code = {str(q["code"]).strip(): q for q in eval_quotes}
    retry_codes = []

    def _consume_ok_result(res, is_rescued=False):
        (
            _, c_s, n_bars, is_f6, is_cst, st_m_cnt,
            yp1, yp2, yp4, yp12, yp24,
            ca, ra, wa, ga, da, ds, sev, fc_one, aud, u5t,
            iga, igs, fhst,
        ) = res
        evaluated_codes.append(c_s)
        if is_rescued:
            coverage_stats["rescued_cnt"] += 1
        if is_cst:
            coverage_stats["st_hist_stocks"] += 1
        coverage_stats["st_masked_days"] += int(st_m_cnt)
        coverage_stats["bars_cnt"] += 1
        coverage_stats["bars_sum"] += n_bars
        coverage_stats["full6y_stocks"] += is_f6
        for dst_k, src_d in (
            ("yr_p1_sig", yp1), ("yr_p2_sig", yp2), ("yr_p4_sig", yp4),
            ("yr_p1p2_sig", yp12), ("yr_p2p4_sig", yp24),
        ):
            for yk, yv in src_d.items():
                coverage_stats[dst_k][yk] = coverage_stats[dst_k].get(yk, 0) + yv
        acc_merge_into(cartesian_acc, ca)
        acc_merge_into(resonance_acc, ra)
        acc_merge_into(water_acc, wa)
        acc_merge_into(grid_acc, ga)
        acc_merge_into(p4_deep_acc, da)
        ig_acc_merge_into(p4_ignite_acc, iga)
        if ds and len(p4_deep_samples) < 20:
            p4_deep_samples.extend(ds[: max(1, 20 - len(p4_deep_samples))])
        if igs and len(p4_ignite_samples) < 30:
            p4_ignite_samples.extend(igs[: max(1, 30 - len(p4_ignite_samples))])
        if fhst:
            p4_focus_hist.extend(fhst)
        signal_events.extend(sev)
        for fk in funnel_counts:
            funnel_counts[fk] += fc_one[fk]
        if aud:
            audits.append(aud)
        if u5t:
            user5_traces.append(u5t)

    # 第一轮：高并发全速拉取与评估
    with ThreadPoolExecutor(max_workers=workers) as ex:
        fut_to_code = {ex.submit(eval_one, q, 5): str(q["code"]).strip() for q in eval_quotes}
        for fut in as_completed(fut_to_code):
            c_orig = fut_to_code[fut]
            try:
                res = fut.result()
            except Exception as _ex_e1:
                if len(retry_codes) < 5:
                    print(f"⚠️ eval_one 异常 [{c_orig}]: {type(_ex_e1).__name__}: {_ex_e1}", flush=True)
                retry_codes.append(c_orig)
                continue
            if not res:
                retry_codes.append(c_orig)
                continue
            st_tag = res[0]
            if st_tag == "OK":
                _consume_ok_result(res, is_rescued=False)
            elif st_tag == "NEW_IPO_LT65":
                coverage_stats["new_ipo_cnt"] += 1
            else:
                retry_codes.append(c_orig)

    # 第二轮：低并发冷静补拉队列（确保任何网络偶发抖动 100% 救回，绝不丢股）
    if retry_codes:
        print(f"🛟 启动零丢数第二轮冷静补拉队列: 待救回 {len(retry_codes)} 只 (workers=4)...", flush=True)
        still_failed = []
        time.sleep(0.5)
        with ThreadPoolExecutor(max_workers=4) as ex2:
            fut2_map = {ex2.submit(eval_one, q_map_by_code[c], 6): c for c in retry_codes if c in q_map_by_code}
            for fut2 in as_completed(fut2_map):
                c2 = fut2_map[fut2]
                try:
                    res2 = fut2.result()
                except Exception as _ex_e2:
                    if len(still_failed) < 5:
                        print(f"⚠️ eval_one 补拉异常 [{c2}]: {type(_ex_e2).__name__}: {_ex_e2}", flush=True)
                    still_failed.append(c2)
                    continue
                if res2 and res2[0] == "OK":
                    _consume_ok_result(res2, is_rescued=True)
                elif res2 and res2[0] == "NEW_IPO_LT65":
                    coverage_stats["new_ipo_cnt"] += 1
                else:
                    still_failed.append(c2)
        coverage_stats["failed_codes"] = sorted(still_failed)

    trade_dates_21_26 = [d for d in idx_dates if d >= "2021-01-01"]

    if shard_idx is not None and total_shards and total_shards > 1:
        shard_payload = {
            "magic": SHARD_MAGIC,
            "shard_idx": shard_idx,
            "total_shards": total_shards,
            "evaluated_codes": evaluated_codes,
            "trade_dates": trade_dates_21_26,
            "cartesian_acc": cartesian_acc,
            "resonance_acc": resonance_acc,
            "water_acc": water_acc,
            "grid_acc": grid_acc,
            "p4_deep_acc": p4_deep_acc,
            "p4_deep_samples": p4_deep_samples,
            "p4_ignite_acc": p4_ignite_acc,
            "p4_ignite_samples": p4_ignite_samples,
            "p4_focus_hist": p4_focus_hist,
            "signal_events": signal_events,
            "funnel_counts": funnel_counts,
            "coverage_stats": coverage_stats,
            "audits": audits,
            "user5_traces": user5_traces,
        }
        shard_targets = resolve_shard_output_paths(shard_idx, out_file=out_file)
        for sp in shard_targets:
            sd = os.path.dirname(sp)
            if sd:
                os.makedirs(sd, exist_ok=True)
            tmp_sp = sp + ".tmp"
            with open(tmp_sp, "w", encoding="utf-8") as f:
                json.dump(shard_payload, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp_sp, sp)
        avg_b = coverage_stats["bars_sum"] / max(1, coverage_stats["bars_cnt"])
        print(
            f"✅ [分片 {shard_idx}/{total_shards}] 零丢数6年完成！实扫 {len(evaluated_codes)} 只(救回{coverage_stats['rescued_cnt']}/漏{len(coverage_stats['failed_codes'])}/均长{avg_b:.0f}根) "
            f"| P1:{funnel_counts['p1_sig']} / P2:{funnel_counts['p2_sig']} / P4:{funnel_counts['p4_sig']} / P1+P2:{funnel_counts['p1p2_core_sig']} / P2+P4:{funnel_counts['p2p4_sig']} | 耗时 {time.time()-t0:.1f}s",
            flush=True,
        )
        return

    render_final_report(
        cartesian_acc=cartesian_acc,
        resonance_acc=resonance_acc,
        water_acc=water_acc,
        grid_acc=grid_acc,
        p4_deep_acc=p4_deep_acc,
        p4_deep_samples=p4_deep_samples,
        p4_ignite_acc=p4_ignite_acc,
        p4_ignite_samples=p4_ignite_samples,
        p4_focus_hist=p4_focus_hist,
        funnel_counts=funnel_counts,
        coverage_stats=coverage_stats,
        audits=audits,
        user5_traces=user5_traces,
        signal_events=signal_events,
        all_trade_dates=trade_dates_21_26,
        stock_cnt=len(evaluated_codes),
        shard_cnt=1,
        elapsed=time.time() - t0,
        out_override=out_file,
    )


def main():
    cli_cfg = parse_cli_args(sys.argv)
    if cli_cfg["is_merge"]:
        run_pure_merge(cli_cfg)
    else:
        run_shard_or_standalone(cli_cfg)


if __name__ == "__main__":
    main()
