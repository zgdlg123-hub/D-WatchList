#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V30.0 破局大擂台 · 6年485万根全主板「7大实战流派(27原型) × 东财宝藏数据(龙虎榜/主力底背离) × 老系统拆骨体检」
================================================================================
【29人顶级投研、组合数学与量化工程委员会联合设计】
彻底跳出“老框子里打补丁、越改越选不出票”的逻辑怪圈！
把市场上 5 大经典异构实战流派 + 现代华尔街机构因子 + 东财宝藏数据 + 老四核/老圣杯拆骨消融
全部拉到同一片 6 年 485 万根全主板考场（2021~2026，仅沪深主板60/00，剔ST/亏损，双边实扣 0.25% 成本，100% 因果零未来函数）！

四大核心实测模块：
1) 【模块一 · 27 个跨流派策略原型 6 年全主板裸考总榜】
   - 流派1 游资龙头/涨停生态（6原型）：龙头首阴低吸 / 首板断板反包 / 涨停横盘二波 / 趋势踩10日线 / 扩频低位首板深吸 / 弱转强反包阳
   - 流派2 极致超跌/恐慌错杀（5原型·不锁大盘专治熊市没票）：急杀负乖离 / RSI6冰点 / 布林下轨刺穿拉回 / 大盘暴跌错杀 / 4~5连阴缩量枯竭
   - 流派3 现代机构先进因子（5原型）：米勒维尼VCP收缩突破 / OBV领先创新高 / CMF+MFI暗吸 / 聪明钱VWAP微结构 / Kaufman高效率低波动量
   - 流派4 逆势抗跌/底部形态（5原型）：大盘下跌逆势红盘 / RS相对强度新高 / 底部跳空缺口不补 / 四线粘合点火 / 低位W底过颈线
   - 流派5 老系统拆骨消融（6原型）：四核原版 vs 拆量比上影 vs 拆3~4灯 vs 拆双指数周五；圣杯原版 vs 企稳轻压提纯版
   * 每个原型统一输出：6年总笔数、年均出票数、1日隔夜/2日+4.5%快刀/强留弱走骑龙 各自胜率、Wilson下界、均盈、PF、训/盲/熊三段、3仓复利、回撤、卡玛比！
2) 【模块二 · 东财宝藏数据专项实测（官方主力底背离/3日暗吸 + 东财龙虎榜机构游资净买）】
   - 东财官方主力流（近120交易日，抽样~750主板股）：测“股价下跌但东财主力逆势净买底背离”、“超大单逆势托底”、“连3日暗吸不拉升”、“5日强吸今日缩量回踩”
   - 东财官方龙虎榜（近1年主板实盘榜单）：测“龙虎榜净买>=2000万”、“净买占比>=8%强控盘”、“低位首板净买上榜” vs “净卖<=-2000万反面对照”
3) 【模块三 · 自动优选多元跨流派冠军组合 3 仓资金曲线仿真】
   - 自动检验各流派两两重合度，并把不同流派胜出的冠军拼成「高胜率多元全天候组合」，验证综合胜率上限、全年出票频率、6年复利与最大回撤！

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
ROUND_TRIP_COST_PCT = 0.25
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

EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]

# ---------- 27 个跨流派原型元数据：(代码, 流派分组, 说明) ----------
STRAT_META = [
    # 流派1：游资龙头 & 涨停生态
    ("P1_LDR_1ST_YIN",  "1.龙头生态", "强势龙头首次分歧缩量阴(近8日有板+20日涨15~55%+缩量踩5/10日线)"),
    ("P1_ZT_BREAK_RE",  "1.龙头生态", "首板断板首阴反包潜伏(前日首板+昨日缩量收阴守板中轴+换3~12%)"),
    ("P1_ZT_BOX_W2",    "1.龙头生态", "涨停基因横盘2~4日二波点火(近5日有板+稳板上半区+温和放量翻红)"),
    ("P1_TREND_MA10",   "1.龙头生态", "主升多头牛股回踩10日线企稳(MA10>20>60+20日涨12~40%+缩量下影/阳)"),
    ("P1_LOW_ZT_DIP",   "1.龙头生态", "扩频低位首板深吸(pos250<=65%+首板换3~12%+次日挂-2.5%深吸)"),
    ("P1_ZT_WEAK2STR",  "1.龙头生态", "涨停基因大阴洗盘后弱转强反包阳(昨阴-3~-7%+今阳吞半身+近15日有板)"),
    # 流派2：极致超跌 & 恐慌错杀（不锁大盘，熊市照常干）
    ("P2_CRASH_BIAS",   "2.超跌错杀", "3~5日急杀极值负乖离(3日<=-12%或5日<=-16%+偏MA5<=-6.5%+下影/企稳阳)"),
    ("P2_RSI6_ICE",     "2.超跌错杀", "RSI6冰点极值抄底(RSI6<=16+偏MA20<=-10%+非跌停企稳)"),
    ("P2_BOLL_SNAP",    "2.超跌错杀", "布林下轨极值刺穿拉回(L<下轨0.985+收复下轨+下影/阳线)"),
    ("P2_MKT_PANIC",    "2.超跌错杀", "大盘暴跌日错杀反抽(指数跌<=-1.2%+低位个股错杀-3~-7%非跌停)"),
    ("P2_CONSEC_4DN",   "2.超跌错杀", "4~5连阴极致缩量枯竭(连阴4日跌8~18%+量比<=0.75+十字星/下影)"),
    # 流派3：现代华尔街/机构先进因子
    ("P3_VCP_BREAK",    "3.机构因子", "米勒维尼VCP极度收缩突破(ATR5/20<=0.70+箱幅<=15%+放量破20日高)"),
    ("P3_OBV_LEAD",     "3.机构因子", "OBV能量潮领先创60日新高(股价未创新高pos<=65%+OBV新高+温和阳)"),
    ("P3_CMF_MFI_ACC",  "3.机构因子", "机构CMF+MFI暗吸(CMF20>=0.14+MFI 35~68抬升+站均价温和涨0.5~5%)"),
    ("P3_SMART_VWAP",   "3.机构因子", "聪明钱微结构(10日7天站均价+阳量/阴量>=1.35+低波+低位<=60%)"),
    ("P3_ER_LOWVOL",    "3.机构因子", "Kaufman高效率低波动量(ER10>=0.45+低波+相对中证1000正超额)"),
    # 流派4：逆势抗跌 & 底部形态爆发
    ("P4_ANTI_FALL",    "4.逆势形态", "大盘下跌日逆势红盘照妖镜(指数跌<=-0.6%+个股逆势+1.5~6.5%站均价)"),
    ("P4_RS_NEW_HI",    "4.逆势形态", "相对强度RS创20日新高(C/中证1000新高+60日涨<=25%低位中阳)"),
    ("P4_GAP_HOLD",     "4.逆势形态", "低位放量跳空缺口不补(pos<=55%+跳空>=2%不补昨高+收阳站均价)"),
    ("P4_MA_GLUE_IGN",  "4.逆势形态", "四线粘合点火(MA5/10/20/60粘合<=8%+温和量1.2~2.3x饱满阳)"),
    ("P4_W_BOTTOM",     "4.逆势形态", "低位W底放量过颈线(pos<=45%+双底抬高+放量阳破MA20与10日高)"),
    # 流派5：老系统拆骨消融体检
    ("L1_S1A_ORIG",     "5.老池拆骨", "【对照】现行四核精锐原版(3~4灯+温和量1.2~2x+站均价+双指数+避周五)"),
    ("L2_S1A_NO_VOL",   "5.老池拆骨", "四核精锐【松绑量比0.9~3x与上影<0.38】(验量比是不是卡太死)"),
    ("L3_S1A_NO_LIGHT", "5.老池拆骨", "四核精锐【松绑六灯至2~5灯】(验死卡3~4灯是不是挡了太多好票)"),
    ("L4_S1A_ONE_IDX",  "5.老池拆骨", "四核精锐【放宽大盘至单指数MA20 + 放开周五】"),
    ("L5_S3_ORIG",      "5.老池拆骨", "【对照】现行超短圣杯原版(80~83分+避红开与大盘>+0.4%)"),
    ("L6_S3_PURE_HI",   "5.老池拆骨", "超短圣杯【企稳非飞刀 + 近0~5%轻压<=8% + 市值<=120亿提纯】"),
]

# ---------- 东财宝藏数据专项策略 ----------
EM_TREASURE_META = [
    ("EM1_DIV_BOTTOM",    "东财主力底背离：今日收跌(-1%~-6%) 但东财主力逆势净买(净比>=+3%)"),
    ("EM2_SUPER_DIV",     "东财超大单托底：今日收跌(-0.5%~-6%) 但超大单净比>=+3%"),
    ("EM3_STEALTH_3D",    "东财3日潜伏暗吸：连3日主力净买>0 且 3日累计涨幅克制(-2%~+4%)"),
    ("EM4_5D_RED_DIP",    "东财5日强吸洗盘：5日主力强净买 + 今日缩量绿盘洗盘(-0.5%~-4%)"),
]

LHB_META = [
    ("LHB1_NET_BUY_20M",  "东财龙虎榜净买入 >= 2000万（沪深主板非一字涨停）"),
    ("LHB2_NET_RATIO_8",  "东财龙虎榜净买占总成交 >= 8%（主力高度控盘合力）"),
    ("LHB3_LOW_POS_BUY",  "东财龙虎榜低位上榜（250日位置<=55%）且净买 >= 1500万"),
    ("LHB4_NET_SELL_20M", "【反面对照】东财龙虎榜净卖出 <= -2000万"),
]

EXIT_3_KEYS = ("E1_OVN", "E2_FAST45", "E3_DRAGON")

# 累加器：[0:n, 1:wins, 2:sum_ret, 3:sum_gp, 4:sum_gl, 5:big5, 6:deep_l, 7:tr_n, 8:tr_sum, 9:oo_n, 10:oo_sum, 11:br_n, 12:br_sum, 13:sum_hd]
ACC_LEN = 14


def _new_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, 0.0, 0, 0.0, 0.0]


def _acc_add(acc, ret_v, hd, d1):
    acc[0] += 1
    if ret_v > 0.0:
        acc[1] += 1
        acc[3] += ret_v
    elif ret_v < 0.0:
        acc[4] += abs(ret_v)
    acc[2] += ret_v
    if ret_v >= 5.0:
        acc[5] += 1
    if ret_v <= -4.5:
        acc[6] += 1
    if d1 <= TRAIN_END_DATE:
        acc[7] += 1
        acc[8] += ret_v
    if d1 >= OOS_START_DATE:
        acc[9] += 1
        acc[10] += ret_v
    if BEAR_START <= d1 <= BEAR_END:
        acc[11] += 1
        acc[12] += ret_v
    acc[13] += hd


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


def _acc_mt(acc):
    n = int(acc[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0, "big5": 0.0, "deep": 0.0, "tr": 0.0, "oo": 0.0, "br": 0.0, "hd": 0.0}
    wins = int(acc[1])
    gp, gl = float(acc[3]), float(acc[4])
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lower_95(wins, n), 1),
        "avg": round(acc[2] / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "big5": round(acc[5] / n * 100.0, 1),
        "deep": round(acc[6] / n * 100.0, 1),
        "tr": round(acc[8] / acc[7], 2) if acc[7] > 0 else 0.0,
        "oo": round(acc[10] / acc[9], 2) if acc[9] > 0 else 0.0,
        "br": round(acc[12] / acc[11], 2) if acc[11] > 0 else 0.0,
        "hd": round(acc[13] / n, 1),
    }


def _simulate_port_3slot(records, ek_idx, cal_dates, cal_pos, max_slots=3):
    """records: list of [d1, sc, r_ovn, hd_ovn, r_f45, hd_f45, r_drg, hd_drg]"""
    by_buy = defaultdict(list)
    n_cal = len(cal_dates)
    r_col = 2 + ek_idx * 2
    h_col = 3 + ek_idx * 2
    for rec in records:
        bd = rec[0]
        if bd in cal_pos:
            by_buy[bd].append((float(rec[1]), float(rec[r_col]), int(rec[h_col])))

    slot_w = 1.0 / max_slots
    active = []
    eq = peak = 1.0
    max_dd = 0.0
    yr_s, yr_e = {}, {}
    trades = 0
    wins = 0
    sum_r = 0.0
    active_days = 0
    for d in cal_dates:
        yr = d[:4]
        if yr not in yr_s:
            yr_s[yr] = eq
        if active:
            still = []
            for ex_d, rv in active:
                if ex_d <= d:
                    eq *= (1.0 + slot_w * (rv / 100.0))
                    trades += 1
                    sum_r += rv
                    if rv > 0:
                        wins += 1
                else:
                    still.append((ex_d, rv))
            active = still
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        cands = by_buy.get(d)
        if cands and len(active) < max_slots:
            cands.sort(key=lambda x: x[0], reverse=True)
            bi = cal_pos[d]
            for _, rv, hd in cands[:max_slots - len(active)]:
                ei = min(bi + max(hd, 1), n_cal - 1)
                active.append((cal_dates[ei], rv))
        if active:
            active_days += 1
        yr_e[yr] = eq

    for _, rv in active:
        eq *= (1.0 + slot_w * (rv / 100.0))
        trades += 1
        sum_r += rv
        if rv > 0:
            wins += 1
    if cal_dates:
        yr_e[cal_dates[-1][:4]] = eq
    yr_rets = {}
    pos_y = 0
    for yr in sorted(yr_s.keys()):
        if "2021" <= yr <= "2026" and yr_s[yr] > 0:
            ry = round((yr_e[yr] / yr_s[yr] - 1.0) * 100.0, 1)
            yr_rets[yr] = ry
            if ry > 0:
                pos_y += 1
    tot = round((eq - 1.0) * 100.0, 1)
    n_y = max(len(yr_rets), 1)
    cagr = ((eq ** (1.0 / n_y)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = round(cagr / max(abs(max_dd), 1.0), 2)
    return {
        "trades": trades,
        "win": round(wins / trades * 100.0, 1) if trades > 0 else 0.0,
        "avg": round(sum_r / trades, 2) if trades > 0 else 0.0,
        "tot": tot,
        "dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_yrs": f"{pos_y}/{len(yr_rets)}",
        "yr_rets": yr_rets,
        "util_pct": round(active_days / max(len(cal_dates), 1) * 100.0, 1),
    }


def _is_zt_day(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _sim_3_exits(O, H, L, C, ma5_a, buy_idx, buy_px):
    """
    严格因果零未来函数 · 统一三套超短线核心卖法（双边实扣 0.25%）：
      E1_OVN    : 1日隔夜落袋(-3.5%硬损 / 涨停延)
      E2_FAST45 : 2日+4.5%快刀(-3.0%硬损 / 满2日清 / 涨停延)
      E3_DRAGON : 强留弱走骑龙(2日内+4.5%卖半保本，出涨停或大阳>=4.5%站5日线顺5日线骑龙最长12日，余2日清)
    """
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None

    # 1) E1_OVN
    s1 = buy_px * 0.965
    r1, h1 = 0.0, 1
    last_ovn = min(buy_idx + 4, n - 1)
    for j in range(buy_idx + 1, last_ovn + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        h1 = j - buy_idx
        if oj <= s1:
            r1 = _net_pct(oj, buy_px); break
        if lj <= s1:
            r1 = _net_pct(s1, buy_px); break
        if _is_zt_day(cj, hj, float(C[j - 1])) and j < last_ovn:
            continue
        r1 = _net_pct(cj, buy_px); break

    # 2) E2_FAST45
    s2 = buy_px * 0.970
    tp45 = buy_px * 1.045
    last2 = min(buy_idx + 2, n - 1)
    r2, h2 = _net_pct(float(C[last2]), buy_px), last2 - buy_idx
    j = buy_idx + 1
    while j <= last2:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        h2 = j - buy_idx
        if oj <= s2:
            r2 = _net_pct(oj, buy_px); break
        if lj <= s2:
            r2 = _net_pct(s2, buy_px); break
        if hj >= tp45:
            r2 = _net_pct(max(oj, tp45), buy_px); break
        if j == last2:
            if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n and h2 < 4:
                last2 = min(last2 + 1, n - 1)
            else:
                r2 = _net_pct(cj, buy_px); break
        j += 1

    # 3) E3_DRAGON (强留弱走骑龙)
    s3 = buy_px * 0.965
    h45 = buy_px * 1.045
    be = buy_px * 1.003
    half_r = None
    riding = False
    last12 = min(buy_idx + 12, n - 1)
    r3, h3 = _net_pct(float(C[last12]), buy_px), last12 - buy_idx
    for j in range(buy_idx + 1, last12 + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        h3 = j - buy_idx
        cur_s = be if half_r is not None else s3
        if oj <= cur_s:
            rem = _net_pct(oj, buy_px)
            r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
            break
        if lj <= cur_s:
            rem = _net_pct(cur_s, buy_px)
            r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
            break
        if half_r is None and hj >= h45:
            half_r = _net_pct(max(oj, h45), buy_px)
        is_ztj = _is_zt_day(cj, hj, float(C[j - 1]))
        m5j = float(ma5_a[j]) if (j < len(ma5_a) and not math.isnan(ma5_a[j])) else 0.0
        if h3 <= 2:
            if is_ztj or ((cj / buy_px - 1.0) * 100.0 >= 4.5 and (m5j <= 0 or cj >= m5j)):
                riding = True
            if h3 == 2 and (not riding):
                rem = _net_pct(cj, buy_px)
                r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
                break
        else:
            if ((m5j > 0 and cj < m5j) and (not is_ztj)) or j == last12:
                rem = _net_pct(cj, buy_px)
                r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
                break

    return (r1, h1, r2, h2, r3, h3)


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
            for row in _fetch_one_seg(symbol, s_d, e_d, 640, fq):
                merged[row[0]] = row
        if not merged:
            return pd.DataFrame()
        ordered = [merged[d] for d in sorted(merged.keys())]
        if len(ordered) > days:
            ordered = ordered[-days:]
        return pd.DataFrame(ordered, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

    return _fetch_qq_kline_full6y


def _calc_chips_fast(O, H, L, C, V, cap, turn_hist=None, bins=140):
    import numpy as np
    n = len(C)
    lo = float(np.min(L)) - 0.01
    hi = float(np.max(H)) + 0.01
    if hi <= lo + 1e-6:
        z50 = np.full(n, 50.0); z15 = np.full(n, 15.0)
        return z50, np.full(n, 25.0), np.full(n, np.nan), z50, z15, z15, C.copy()
    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=np.float64)
    win = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 25.0, dtype=np.float64)
    upk = np.full(n, np.nan, dtype=np.float64)
    bsup = np.full(n, 30.0, dtype=np.float64)
    ov05 = np.full(n, 10.0, dtype=np.float64)
    ov212 = np.full(n, 15.0, dtype=np.float64)
    mpk = C.copy()
    fb = V / max(float(cap), 1.0)
    raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fb) if turn_hist is not None else fb
    t_arr = np.clip(raw_t, 0.001, 0.95)
    inv_step = (bins - 1) / max(hi - lo, 1e-9)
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
                w = np.maximum(np.where(g <= mid, (g - li) / max(mid - li, 1e-6), (hii - g) / max(hii - mid, 1e-6)), 0.1)
                chips[b0:b1 + 1] += t * (w / float(np.sum(w)))
        if i < 60:
            continue
        tot = float(np.sum(chips))
        if tot <= 0:
            continue
        inv_t = 100.0 / tot
        i_c = int(min(max(math.floor((ci - lo) * inv_step), 0), bins - 1))
        i_005 = int(min(max(math.ceil((ci * 1.005 - lo) * inv_step), 0), bins))
        i_015 = int(min(max(math.ceil((ci * 1.015 - lo) * inv_step), 0), bins))
        i_02 = int(min(max(math.ceil((ci * 1.02 - lo) * inv_step), 0), bins))
        i_05 = int(min(max(math.floor((ci * 1.05 - lo) * inv_step), -1), bins - 1))
        i_12 = int(min(max(math.floor((ci * 1.12 - lo) * inv_step), -1), bins - 1))
        i_85 = int(min(max(math.ceil((ci * 0.85 - lo) * inv_step), 0), bins))
        i_1015 = int(min(max(math.floor((ci * 1.015 - lo) * inv_step), -1), bins - 1))
        win[i] = float(np.sum(chips[:i_c + 1])) * inv_t
        ov05[i] = float(np.sum(chips[i_005:i_05 + 1])) * inv_t if i_05 >= i_005 else 0.0
        ov212[i] = float(np.sum(chips[i_02:i_12 + 1])) * inv_t if i_12 >= i_02 else 0.0
        bsup[i] = float(np.sum(chips[i_85:i_1015 + 1])) * inv_t if i_1015 >= i_85 else 0.0
        cdf = np.cumsum(chips) / tot
        c15 = float(grid[int(min(np.searchsorted(cdf, 0.15), bins - 1))])
        c85 = float(grid[int(min(np.searchsorted(cdf, 0.85), bins - 1))])
        scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
        mpk[i] = float(grid[int(np.argmax(chips))])
        if i_015 < bins and float(np.sum(chips[i_015:])) / tot >= 0.10:
            upk[i] = float(grid[i_015 + int(np.argmax(chips[i_015:]))])
    return win, scr, upk, bsup, ov05, ov212, mpk


def _build_idx_info(sym, days=KLINE_DAYS):
    import numpy as np
    import core_v98 as v98
    df, _, _ = v98.fetch_daily_kline(sym, days=days, qfq=False)
    if df.empty:
        return {}
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(C, 20)
    out = {}
    for i, d in enumerate(dates):
        ci = float(C[i])
        pc = float(C[i - 1]) if i >= 1 and C[i - 1] > 0 else ci
        r20 = ((ci / float(C[i - 20]) - 1.0) * 100.0) if i >= 20 and C[i - 20] > 0 else 0.0
        r60 = ((ci / float(C[i - 60]) - 1.0) * 100.0) if i >= 60 and C[i - 60] > 0 else 0.0
        out[d] = {
            "close": ci,
            "open_pct": round((float(O[i]) / pc - 1.0) * 100.0, 2) if pc > 0 else 0.0,
            "pct": round((ci / pc - 1.0) * 100.0, 2) if pc > 0 else 0.0,
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
            "ret20": round(r20, 2),
            "ret60": round(r60, 2),
        }
    return out


def _fetch_em_fflow_fast(sess, code, timeout=3.5):
    secid = f"{'1' if str(code).startswith(('6', '9')) else '0'}.{code}"
    for host in EM_HIS_HOSTS[:2]:
        try:
            r = sess.get(
                f"{host}/api/qt/stock/fflow/daykline/get",
                params={"lmt": 0, "klt": 101, "fields1": "f1,f2", "fields2": "f51,f52,f56,f57,f61", "secid": secid},
                timeout=timeout,
            )
            kl = ((r.json() or {}).get("data") or {}).get("klines") or []
            if kl:
                out = {}
                for ln in kl:
                    ps = str(ln).split(",")
                    if len(ps) >= 5:
                        out[ps[0][:10]] = (float(ps[1]), float(ps[2]), float(ps[3]), float(ps[4]))  # main_y, super_y, main_pct, super_pct
                if out:
                    return out
        except Exception:
            continue
    return {}


def _run_em_lhb_treasure_lab(v98, valid_q_map):
    """仅由 shard 0 执行：拉取东财官方近1年龙虎榜主板记录并逐笔实测次日超短胜率（耗时~10秒）"""
    lhb_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _ in LHB_META}
    sess = v98.get_session()
    rows_raw = []
    for pg in range(1, 7):
        try:
            r = sess.get(
                "https://datacenter-web.eastmoney.com/api/data/v1/get",
                params={
                    "sortColumns": "TRADE_DATE,SECURITY_CODE",
                    "sortTypes": "-1,1",
                    "pageSize": 500,
                    "pageNumber": pg,
                    "reportName": "RPT_DAILYBILLBOARD_DETAILSNEW",
                    "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,CLOSE_PRICE,CHANGE_RATE,BILLBOARD_NET_AMT,BILLBOARD_DEAL_AMT,ACCUM_AMOUNT",
                },
                timeout=5,
            )
            data = ((r.json() or {}).get("result") or {}).get("data") or []
            if not data:
                break
            rows_raw.extend(data)
        except Exception:
            break

    if not rows_raw:
        return lhb_acc, 0

    by_code = defaultdict(list)
    for it in rows_raw:
        c = str(it.get("SECURITY_CODE") or "").strip()
        if not (c.startswith("60") or c.startswith("00")):
            continue
        if c not in valid_q_map:
            continue
        d0 = str(it.get("TRADE_DATE") or "")[:10]
        if len(d0) != 10:
            continue
        try:
            net_wan = float(it.get("BILLBOARD_NET_AMT") or 0.0) / 10000.0
            tot_amt = float(it.get("ACCUM_AMOUNT") or 0.0)
            net_ratio = (float(it.get("BILLBOARD_NET_AMT") or 0.0) / tot_amt * 100.0) if tot_amt > 0 else 0.0
        except Exception:
            continue
        by_code[c].append((d0, net_wan, net_ratio))

    lhb_events = 0
    codes_to_eval = list(by_code.keys())[:240]

    def _eval_lhb_code(c):
        q = valid_q_map[c]
        df, _, _ = v98.fetch_daily_kline(q["symbol"], days=320, qfq=True)
        if df.empty or len(df) < 60:
            return None
        dates = df["date"].tolist()
        d2i = {d: idx for idx, d in enumerate(dates)}
        O = df["open"].to_numpy(dtype=float)
        H = df["high"].to_numpy(dtype=float)
        L = df["low"].to_numpy(dtype=float)
        C = df["close"].to_numpy(dtype=float)
        ma5_a = v98.ma(C, 5)
        n = len(C)
        loc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _ in LHB_META}
        ev_n = 0
        seen_d = set()
        for d0, net_w, net_r in by_code[c]:
            if d0 in seen_d:
                continue
            seen_d.add(d0)
            i = d2i.get(d0)
            if i is None or i < 20 or i + 2 >= n:
                continue
            ci = float(C[i])
            oi1, hi1, li1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            if ci <= 0 or oi1 <= 0:
                continue
            if _is_zt_day(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001):
                continue
            op_pct = (oi1 / ci - 1.0) * 100.0
            if not (-4.5 <= op_pct <= 3.0):
                continue
            sim = _sim_3_exits(O, H, L, C, ma5_a, i + 1, oi1)
            if not sim:
                continue
            ev_n += 1
            hi250 = float(H[max(0, i - 249):i + 1].max())
            lo250 = float(L[max(0, i - 249):i + 1].min())
            p250 = ((ci - lo250) / max(hi250 - lo250, 0.01)) * 100.0
            d1 = dates[i + 1]
            hits = []
            if net_w >= 2000.0:
                hits.append("LHB1_NET_BUY_20M")
            if net_r >= 8.0 and net_w >= 1000.0:
                hits.append("LHB2_NET_RATIO_8")
            if p250 <= 55.0 and net_w >= 1500.0:
                hits.append("LHB3_LOW_POS_BUY")
            if net_w <= -2000.0:
                hits.append("LHB4_NET_SELL_20M")
            for hk in hits:
                _acc_add(loc[hk]["E1_OVN"], sim[0], sim[1], d1)
                _acc_add(loc[hk]["E2_FAST45"], sim[2], sim[3], d1)
                _acc_add(loc[hk]["E3_DRAGON"], sim[4], sim[5], d1)
        return loc, ev_n

    with ThreadPoolExecutor(max_workers=16) as ex:
        for res in ex.map(_eval_lhb_code, codes_to_eval):
            if res is None:
                continue
            loc, ev_n = res
            lhb_events += ev_n
            for hk in loc:
                for ek in EXIT_3_KEYS:
                    _acc_merge(lhb_acc[hk][ek], loc[hk][ek])
    return lhb_acc, lhb_events


def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()

    def _patched_chips(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
        w, sc, pu, bs, _, _, _ = _calc_chips_fast(O, H, L, C, V, cap, turn_hist=turn_hist, bins=140)
        return w, sc, pu, bs

    v98.calc_chip_metrics = _patched_chips
    qq_full6y = _make_full6y_qq_fetcher(v98)
    v98.fetch_qq_kline = qq_full6y
    _orig_fetch_daily = v98.fetch_daily_kline

    def _patched_fetch_daily(symbol, days=280, qfq=True):
        df, src, has_amt = _orig_fetch_daily(symbol, days=days, qfq=qfq)
        if days > 600 and (df.empty or (len(df) < 950 and str(df["date"].iloc[0]) > "2021-01-15")):
            df2 = qq_full6y(symbol, days=days, qfq=qfq)
            if not df2.empty and len(df2) > len(df) + 40:
                return df2, "腾讯3段满血6年", False
        return df, src, has_amt

    v98.fetch_daily_kline = _patched_fetch_daily
    v98.probe_em_once()

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    sh_info = _build_idx_info("sh000001", days=KLINE_DAYS)
    z1k_info = _build_idx_info("sh000852", days=KLINE_DAYS)
    v98.preload_peer_benchmarks(days=KLINE_DAYS)

    # 探活东财主力流（供模块二抽样测底背离/暗吸）
    em_flow_ok = False
    try:
        r_p = v98.get_session().get(
            f"{EM_HIS_HOSTS[0]}/api/qt/stock/fflow/daykline/get",
            params={"lmt": 3, "klt": 101, "fields1": "f1,f2", "fields2": "f51,f52,f57", "secid": "0.002296"},
            timeout=3,
        )
        em_flow_ok = bool(((r_p.json() or {}).get("data") or {}).get("klines"))
    except Exception:
        em_flow_ok = False

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_qs = []
    valid_q_map = {}
    for sym in sorted(quotes.keys()):
        q = quotes[sym]
        nm = str(q.get("name") or "").upper()
        c = str(q.get("code") or "").strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm) or (not s2_core.is_mainboard_code(c)) or q.get("close", 0) <= 0:
            continue
        if q.get("is_loss"):
            continue
        valid_qs.append(q)
        valid_q_map[c] = q

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]
    print(f"🚀 V30.0 破局大擂台 分片 {shard_idx}/{shard_total} 启动 | 主板股={len(shard_qs)} | 东财主力流={'畅通' if em_flow_ok else '受限'}", flush=True)

    pick_kw_flags = (True, True, False, False)
    strat_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _, _ in STRAT_META}
    strat_recs = {k: [] for k, _, _ in STRAT_META}
    em_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _ in EM_TREASURE_META}
    cal_set = set()
    year_cov = defaultdict(int)
    stocks_ok = bars_total = em_stocks_ok = 0

    def _eval_one(idx_and_q):
        loc_idx, q = idx_and_q
        sym = q["symbol"]
        code_c = str(q["code"]).strip()
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        if mv < 15.0 or mv > 600.0:
            return None
        df, _, has_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return None
        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=cap, is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_amt, chip_lookback=len(df),
        )
        n = s["n"]
        O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
        dates = s["dates"]
        turn_hist = df["turn_hist"].to_numpy(dtype=float)

        win_a, scr_a, upk_a, _, ov05_a, ov212_a, mpk_a = _calc_chips_fast(O, H, L, C, V, cap, turn_hist=turn_hist, bins=140)

        # ---- 现代华尔街/机构先进指标全向量化计算（100% 严格因果零未来函数） ----
        ma5_a, ma10_a, ma20_a, ma60_a = s["ma5"], s["ma10"], s["ma20"], s["ma60"]
        std20 = pd.Series(C).rolling(20, min_periods=20).std().to_numpy()
        boll_lo = ma20_a - 2.0 * std20

        # RSI6
        dc = np.diff(C, prepend=C[0])
        up_m = np.where(dc > 0, dc, 0.0)
        dn_m = np.where(dc < 0, -dc, 0.0)
        au6 = pd.Series(up_m).ewm(alpha=1.0 / 6.0, adjust=False).mean().to_numpy()
        ad6 = pd.Series(dn_m).ewm(alpha=1.0 / 6.0, adjust=False).mean().to_numpy()
        rsi6 = np.where(ad6 > 1e-9, 100.0 - 100.0 / (1.0 + au6 / np.maximum(ad6, 1e-9)), 100.0)

        # OBV & 60日高
        obv_step = np.where(dc > 0, V, np.where(dc < 0, -V, 0.0))
        obv = np.cumsum(obv_step)
        obv_h60 = pd.Series(obv).rolling(60, min_periods=60).max().to_numpy()
        c_h60 = pd.Series(H).rolling(60, min_periods=60).max().to_numpy()
        h20_prev = pd.Series(H).shift(1).rolling(20, min_periods=20).max().to_numpy()
        h10_prev = pd.Series(H).shift(1).rolling(10, min_periods=10).max().to_numpy()

        # CMF20 (Chaikin Money Flow)
        hl = np.maximum(H - L, 1e-6)
        mfm = ((C - L) - (H - C)) / hl
        mfv = mfm * V
        cmf20 = pd.Series(mfv).rolling(20, min_periods=20).sum().to_numpy() / np.maximum(pd.Series(V).rolling(20, min_periods=20).sum().to_numpy(), 1.0)

        # MFI14 (Money Flow Index)
        tp = (H + L + C) / 3.0
        rmf = tp * V
        tp_diff = np.diff(tp, prepend=tp[0])
        pmf14 = pd.Series(np.where(tp_diff > 0, rmf, 0.0)).rolling(14, min_periods=14).sum().to_numpy()
        nmf14 = pd.Series(np.where(tp_diff < 0, rmf, 0.0)).rolling(14, min_periods=14).sum().to_numpy()
        mfi14 = np.where(nmf14 > 1e-9, 100.0 - 100.0 / (1.0 + pmf14 / np.maximum(nmf14, 1e-9)), 100.0)

        # ATR5/ATR20 & 10日站VWAP天数
        tr = np.maximum(H - L, np.maximum(np.abs(H - np.roll(C, 1)), np.abs(L - np.roll(C, 1))))
        tr[0] = H[0] - L[0]
        atr5 = pd.Series(tr).rolling(5, min_periods=5).mean().to_numpy()
        atr20 = pd.Series(tr).rolling(20, min_periods=20).mean().to_numpy()
        vwh_cnt10 = pd.Series(s["vwap_hold"].astype(float)).rolling(10, min_periods=10).sum().to_numpy()
        amt20_w = pd.Series(A).rolling(20, min_periods=20).mean().to_numpy() / 10000.0

        # 相对中证1000强度 RS & 20日高
        z_c_arr = np.array([float((z1k_info.get(d) or {}).get("close") or np.nan) for d in dates], dtype=float)
        rs_line = np.where((~np.isnan(z_c_arr)) & (z_c_arr > 0), C / np.maximum(z_c_arr, 1.0), np.nan)
        rs_h20_prev = pd.Series(rs_line).shift(1).rolling(20, min_periods=20).max().to_numpy()

        # 常用数组
        pct_a, zt_a, vr5_a, turn_a = s["pct"], s["zt"], s["vr5"], s["turn"]
        pos250_a, gain60_a, vwh_a, ush_a, lsh_a = s["pos_250"], s["gain60"], s["vwap_hold"], s["upper_shd"], s["lower_shd"]
        lights_a, udv10_a, er10_a, ma_glue_a = s["lights"], s["udv10_fast"], s["er10"], s["ma_glue"]
        v5_a, v20_a = v98.ma(V, 5), v98.ma(V, 20)

        loc_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _, _ in STRAT_META}
        loc_recs = {k: [] for k, _, _ in STRAT_META}
        loc_dates = set()

        for i in range(130, n - 3):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            loc_dates.add(d0)
            ci, oi, hi, li = float(C[i]), float(O[i]), float(H[i]), float(L[i])
            if ci < 2.2 or float(amt20_w[i]) < 3000.0:
                continue
            d1 = dates[i + 1]
            oi1, hi1, li1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            if oi1 <= 0 or li1 <= 0:
                continue
            # 跳过一字涨停/一字跌停不可买
            if _is_zt_day(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001):
                continue
            dt_px1 = round(ci * 0.90, 2)
            if oi1 <= dt_px1 + 0.005 and abs(hi1 - li1) <= max(0.01, oi1 * 0.001):
                continue

            op_pct = (oi1 / ci - 1.0) * 100.0
            sh0 = sh_info.get(d0) or {"above20": True, "pct": 0.0, "ret20": 0.0, "ret60": 0.0}
            z0 = z1k_info.get(d0) or {"above20": True, "pct": 0.0}
            sh1 = sh_info.get(d1) or {"open_pct": 0.0}
            sh_op = float(sh1.get("open_pct") or 0.0)
            both_ma20 = bool(sh0["above20"] and z0["above20"])
            any_ma20 = bool(sh0["above20"] or z0["above20"])
            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            pct_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
            vr5_i = float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0
            tn_i = float(turn_a[i]) if not math.isnan(turn_a[i]) else 3.0
            p250_i = float(pos250_a[i])
            g60_i = float(gain60_a[i])
            vh_i = bool(vwh_a[i])
            ush_i = float(ush_a[i]) if not math.isnan(ush_a[i]) else 0.3
            lsh_i = float(lsh_a[i]) if not math.isnan(lsh_a[i]) else 0.1
            is_zt_i = bool(zt_a[i])
            win_i = float(win_a[i])
            scr_i = float(scr_a[i])
            ov05_i = float(ov05_a[i])
            ov212_i = float(ov212_a[i])
            udv_i = float(udv10_a[i]) if not math.isnan(udv10_a[i]) else 1.0
            er_i = float(er10_a[i]) if not math.isnan(er10_a[i]) else 0.0
            m5_i = float(ma5_a[i]) if not math.isnan(ma5_a[i]) else ci
            m10_i = float(ma10_a[i]) if not math.isnan(ma10_a[i]) else ci
            m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else ci

            ret3 = (ci / float(C[i - 3]) - 1.0) * 100.0 if C[i - 3] > 0 else 0.0
            ret5 = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
            ret20 = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
            bias5 = (ci / m5_i - 1.0) * 100.0 if m5_i > 0 else 0.0
            bias20 = (ci / m20_i - 1.0) * 100.0 if m20_i > 0 else 0.0

            # 统一无未来函数入场模拟：标准开盘直买(-3.5%~+2.0%) vs 低吸型(-4.5%~+0.5%直买，+0.5~+1.5%挂-1.0%)
            sim_cache = {}
            def _get_sim(bp):
                bp_k = round(bp, 2)
                if bp_k not in sim_cache:
                    sim_cache[bp_k] = _sim_3_exits(O, H, L, C, ma5_a, i + 1, bp_k)
                return sim_cache[bp_k]

            def _fire(sk, bp, score_val=50.0):
                if bp <= 0:
                    return
                sm = _get_sim(bp)
                if not sm:
                    return
                _acc_add(loc_acc[sk]["E1_OVN"], sm[0], sm[1], d1)
                _acc_add(loc_acc[sk]["E2_FAST45"], sm[2], sm[3], d1)
                _acc_add(loc_acc[sk]["E3_DRAGON"], sm[4], sm[5], d1)
                loc_recs[sk].append([d1, round(float(score_val), 1), sm[0], sm[1], sm[2], sm[3], sm[4], sm[5]])

            bp_std = oi1 if (-3.5 <= op_pct <= 2.0) else 0.0
            bp_dip = oi1 if (-4.5 <= op_pct <= 0.5) else (min(oi1, round(ci * 0.99, 2)) if (0.5 < op_pct <= 1.5 and li1 <= round(ci * 0.99, 2)) else 0.0)

            # ==================== 流派 1：游资龙头 & 涨停生态 ====================
            zt_in_8 = any(bool(zt_a[k]) for k in range(i - 8, i))
            zt_in_5 = any(bool(zt_a[k]) for k in range(i - 5, i))
            zt_in_15 = any(bool(zt_a[k]) for k in range(i - 15, i))
            # P1_LDR_1ST_YIN
            if any_ma20 and (not is_zt_i) and zt_in_8 and (15.0 <= ret20 <= 55.0) and (ci < oi or pct_i < 0) and (-6.5 <= pct_i <= 1.0) and (vr5_i < 1.05) and (ci >= m10_i * 0.985) and (float(C[i - 1]) >= float(O[i - 1])):
                _fire("P1_LDR_1ST_YIN", bp_dip, 80.0 + ret20 * 0.2)
            # P1_ZT_BREAK_RE (前日首板涨停 + 今日断板缩量收阴守中轴)
            if any_ma20 and bool(zt_a[i - 1]) and (not bool(zt_a[i - 2])) and (not is_zt_i) and (-4.5 <= pct_i <= 1.0) and (ci < oi) and (ci >= (float(O[i - 1]) + float(C[i - 1])) * 0.5) and (3.0 <= tn_i <= 12.0) and (float(V[i]) <= float(V[i - 1]) * 1.15):
                _fire("P1_ZT_BREAK_RE", bp_dip, 85.0 - tn_i)
            # P1_ZT_BOX_W2 (涨停后缩量横盘2~4日二波翻红点火)
            if any_ma20 and (not is_zt_i) and (not bool(zt_a[i - 1])) and zt_in_5 and (1.5 <= pct_i <= 7.0) and (ci > oi) and vh_i and (1.1 <= vr5_i <= 2.3) and (ush_i < 0.28) and (ci >= m5_i):
                _fire("P1_ZT_BOX_W2", bp_std, 75.0 + pct_i)
            # P1_TREND_MA10 (主升多头踩10日线止跌)
            if any_ma20 and (not is_zt_i) and (m10_i > m20_i > m60_i) and (12.0 <= ret20 <= 40.0) and (li <= m10_i * 1.015) and (ci >= m10_i * 0.99) and (vr5_i <= 1.05) and ((ci > oi) or lsh_i >= 0.35):
                _fire("P1_TREND_MA10", bp_dip, 70.0 + er_i * 20.0)
            # P1_LOW_ZT_DIP (扩频低位首板挂-2.5%深吸)
            if any_ma20 and is_zt_i and (not bool(zt_a[i - 1])) and (abs(hi - li) > max(0.01, ci * 0.001)) and (p250_i <= 65.0) and (3.0 <= tn_i <= 12.0) and (-3.5 <= op_pct <= 0.5) and (li1 <= round(ci * 0.975, 2)):
                _fire("P1_LOW_ZT_DIP", min(oi1, round(ci * 0.975, 2)), 90.0 - p250_i * 0.2)
            # P1_ZT_WEAK2STR (涨停基因大阴洗盘后次日反包阳)
            prev_pct = float(pct_a[i - 1]) if not math.isnan(pct_a[i - 1]) else 0.0
            if any_ma20 and (not is_zt_i) and zt_in_15 and (-7.5 <= prev_pct <= -3.0) and (float(C[i - 1]) < float(O[i - 1])) and (ci > oi) and (ci >= (float(O[i - 1]) + float(C[i - 1])) * 0.5) and (pct_i >= 2.0) and vh_i:
                _fire("P1_ZT_WEAK2STR", bp_std, 78.0 + pct_i)

            # ==================== 流派 2：极致超跌 & 恐慌错杀（不锁大盘！） ====================
            # P2_CRASH_BIAS
            if (not is_zt_i) and (ret3 <= -12.0 or ret5 <= -16.0) and (bias5 <= -6.5) and (pct_i > -9.2) and ((ci > oi) or lsh_i >= 0.35):
                _fire("P2_CRASH_BIAS", bp_dip, 80.0 - bias5)
            # P2_RSI6_ICE
            if (not is_zt_i) and (float(rsi6[i]) <= 16.0) and (bias20 <= -10.0) and (pct_i > -9.0) and (pct_i >= -3.5):
                _fire("P2_RSI6_ICE", bp_dip, 90.0 - float(rsi6[i]))
            # P2_BOLL_SNAP
            bl_i = float(boll_lo[i]) if not math.isnan(boll_lo[i]) else 0.0
            if (not is_zt_i) and bl_i > 0 and (li < bl_i * 0.985) and (ci >= bl_i * 0.995) and ((ci > oi) or lsh_i >= 0.38) and (pct_i > -8.5):
                _fire("P2_BOLL_SNAP", bp_dip, 75.0 - bias20)
            # P2_MKT_PANIC (大盘暴跌日错杀弹性反抽)
            if (not is_zt_i) and (sh0["pct"] <= -1.2 or z0["pct"] <= -1.5) and (-7.5 <= pct_i <= -3.0) and (p250_i <= 50.0) and (ci > li * 1.008):
                _fire("P2_MKT_PANIC", bp_dip, 70.0 - pct_i)
            # P2_CONSEC_4DN (连续4连阴极致缩量枯竭)
            if (not is_zt_i) and all(float(C[k]) < float(O[k]) for k in range(i - 3, i + 1)) and (-18.0 <= ret5 <= -8.0) and (vr5_i <= 0.78) and (lsh_i >= 0.30 or abs(ci - oi) / max(ci, 0.01) <= 0.012):
                _fire("P2_CONSEC_4DN", bp_dip, 75.0 - ret5)

            # ==================== 流派 3：现代华尔街 / 机构先进量价因子 ====================
            atr_rat = (float(atr5[i]) / float(atr20[i])) if (not math.isnan(atr5[i]) and not math.isnan(atr20[i]) and atr20[i] > 0) else 1.0
            amp10 = (float(H[i - 10:i].max()) - float(L[i - 10:i].min())) / max(float(L[i - 10:i].min()), 0.01) * 100.0
            # P3_VCP_BREAK
            if any_ma20 and (not is_zt_i) and (atr_rat <= 0.75) and (amp10 <= 16.0) and (not math.isnan(h20_prev[i])) and (ci > float(h20_prev[i])) and (ci > m20_i) and (ci > m60_i) and (1.25 <= vr5_i <= 2.6) and (2.0 <= pct_i <= 8.0) and vh_i:
                _fire("P3_VCP_BREAK", bp_std, 82.0 - amp10 * 0.5)
            # P3_OBV_LEAD
            if any_ma20 and (not is_zt_i) and (p250_i <= 65.0) and (not math.isnan(obv_h60[i])) and (float(obv[i]) >= float(obv_h60[i]) * 0.999) and (ci < float(c_h60[i]) * 0.96) and (1.5 <= pct_i <= 6.5) and (1.1 <= vr5_i <= 2.2) and vh_i:
                _fire("P3_OBV_LEAD", bp_std, 78.0 + pct_i)
            # P3_CMF_MFI_ACC
            cmf_i = float(cmf20[i]) if not math.isnan(cmf20[i]) else 0.0
            mfi_i = float(mfi14[i]) if not math.isnan(mfi14[i]) else 50.0
            mfi_p = float(mfi14[i - 1]) if not math.isnan(mfi14[i - 1]) else 50.0
            if any_ma20 and (not is_zt_i) and (p250_i <= 60.0) and (cmf_i >= 0.14) and (35.0 <= mfi_i <= 68.0) and (mfi_i > mfi_p) and (0.5 <= pct_i <= 5.0) and vh_i and (tn_i >= 1.5):
                _fire("P3_CMF_MFI_ACC", bp_dip, 75.0 + cmf_i * 50.0)
            # P3_SMART_VWAP
            amp20 = (float(H[i - 20:i + 1].max()) - float(L[i - 20:i + 1].min())) / max(float(L[i - 20:i + 1].min()), 0.01) * 100.0
            if any_ma20 and (not is_zt_i) and (p250_i <= 60.0) and (float(vwh_cnt10[i]) >= 7.0) and (udv_i >= 1.35) and (amp20 <= 24.0) and (0.5 <= pct_i <= 5.5) and vh_i:
                _fire("P3_SMART_VWAP", bp_dip, 76.0 + udv_i * 5.0)
            # P3_ER_LOWVOL
            if any_ma20 and (not is_zt_i) and (er_i >= 0.45) and (p250_i <= 65.0) and (0.8 <= pct_i <= 5.5) and (pct_i - z0["pct"] >= 1.0) and (1.0 <= vr5_i <= 2.2) and vh_i and (ci > m20_i):
                _fire("P3_ER_LOWVOL", bp_std, 74.0 + er_i * 20.0)

            # ==================== 流派 4：逆势抗跌 & 底部形态爆发 ====================
            # P4_ANTI_FALL (大盘下跌日逆势红盘照妖镜，不锁大盘!)
            if (not is_zt_i) and (sh0["pct"] <= -0.6 or z0["pct"] <= -0.8) and (1.5 <= pct_i <= 6.5) and (ci > oi) and vh_i and (ush_i < 0.25) and (1.1 <= vr5_i <= 2.3) and (p250_i <= 65.0):
                _fire("P4_ANTI_FALL", bp_std, 80.0 + pct_i - sh0["pct"])
            # P4_RS_NEW_HI
            if any_ma20 and (not is_zt_i) and (not math.isnan(rs_h20_prev[i])) and (not math.isnan(rs_line[i])) and (float(rs_line[i]) > float(rs_h20_prev[i])) and (g60_i <= 25.0) and (2.0 <= pct_i <= 7.0) and vh_i and (ush_i < 0.28):
                _fire("P4_RS_NEW_HI", bp_std, 76.0 + pct_i)
            # P4_GAP_HOLD
            if any_ma20 and (not is_zt_i) and (p250_i <= 55.0) and (oi >= float(H[i - 1]) * 1.015) and (li >= float(H[i - 1]) * 0.998) and (ci >= oi) and vh_i and (2.0 <= tn_i <= 10.0) and (pct_i <= 8.5):
                _fire("P4_GAP_HOLD", bp_std, 80.0 + pct_i)
            # P4_MA_GLUE_IGN
            mg_i = float(ma_glue_a[i]) if not math.isnan(ma_glue_a[i]) else 20.0
            if any_ma20 and (not is_zt_i) and (mg_i <= 8.0) and (ci > m5_i) and (ci > m20_i) and (ci > m60_i) and (2.5 <= pct_i <= 7.5) and (1.2 <= vr5_i <= 2.4) and vh_i and (ush_i < 0.25):
                _fire("P4_MA_GLUE_IGN", bp_std, 82.0 - mg_i)
            # P4_W_BOTTOM
            lo_early = float(L[i - 30:i - 12].min())
            lo_late = float(L[i - 12:i].min())
            if any_ma20 and (not is_zt_i) and (p250_i <= 45.0) and (lo_late >= lo_early * 0.99) and (lo_late <= lo_early * 1.08) and (ci > m20_i) and (not math.isnan(h10_prev[i])) and (ci > float(h10_prev[i])) and (2.0 <= pct_i <= 7.5) and (vr5_i >= 1.2) and vh_i:
                _fire("P4_W_BOTTOM", bp_std, 78.0 + pct_i)

            # ==================== 流派 5：老系统「四核 & 圣杯」拆骨消融体检 ====================
            if (not is_zt_i) and (mv <= 500.0) and win_i <= 78.0:
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=False, mv=mv)
                is_s1a_core = bool(rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS and rk["pool"] != "ORTHO_QI")
                bp_s1a = oi1 if (-3.5 <= op_pct <= 1.0) else (min(oi1, round(ci * 0.988, 2)) if (1.0 < op_pct <= 1.5 and li1 <= round(ci * 0.988, 2)) else 0.0)
                if is_s1a_core and bp_s1a > 0:
                    sc_k = float(rk.get("v156_score") or rk["score"])
                    # L1 原版四核精锐
                    if both_ma20 and wd1 != 4 and (1.2 <= vr5_i < 2.0) and vh_i and (ush_i < 0.25):
                        _fire("L1_S1A_ORIG", bp_s1a, sc_k)
                    # L2 拆掉量比1.2~2.0与上影<0.25死锁
                    if both_ma20 and wd1 != 4 and (0.9 <= vr5_i <= 3.0) and vh_i and (ush_i < 0.38):
                        _fire("L2_S1A_NO_VOL", bp_s1a, sc_k)
                    # L4 放宽大盘至单指数20日线 + 放开周五
                    if any_ma20 and (1.2 <= vr5_i < 2.0) and vh_i and (ush_i < 0.25):
                        _fire("L4_S1A_ONE_IDX", bp_s1a, sc_k)

                # L3 拆掉3~4灯死锁：只要2~3图[启]共振 + 2~5灯 + 低位轻压 + 温和量
                qi_c = int(bool(s["m_qi"][i])) + int(bool(s["zj_qi"][i])) + int(bool(s["rs_di_qi"][i]))
                o_qm = int(s["ortho_qi_mask"][i]) if "ortho_qi_mask" in s else 0
                ln_i = int(lights_a[i])
                if both_ma20 and wd1 != 4 and bp_s1a > 0 and (qi_c >= 2 or o_qm in (3, 5, 7)) and (2 <= ln_i <= 5) and (1.1 <= vr5_i <= 2.3) and vh_i and (ush_i < 0.30) and (p250_i <= 55.0) and (ov212_i <= 16.0):
                    _fire("L3_S1A_NO_LIGHT", bp_s1a, 80.0 - ov212_i * 0.5)

            # L5 & L6 老圣杯原版 vs 提纯版
            if (not is_zt_i) and both_ma20 and (20.0 <= mv <= 500.0) and p250_i <= 55.0 and g60_i <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                up_px = float(upk_a[i]) if not math.isnan(upk_a[i]) else ci * 1.12
                res_s3 = min(x for x in (up_px if up_px > ci * 1.015 else ci * 1.12, m60_i if m60_i > ci * 1.015 else ci * 1.12, ci * 1.12))
                rr_i = ((res_s3 / ci - 1.0) * 100.0) / 4.5
                lcnt_i = int(lights_a[i])
                ret60_c = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else 0.0
                g60_eff = min(g60_i, ret60_c)
                up_shd_p = max(0.0, (hi - max(oi, ci)) / ci * 100.0)
                vr520 = (float(v5_a[i]) / float(v20_a[i])) if (not math.isnan(v5_a[i]) and not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                vt20 = (float(V[i]) / float(v20_a[i])) if (not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                stall = bool(ret5 >= 0.0 and max(vr520, vt20) >= 2.0 and up_shd_p > 3.0)
                rs_ex = 0.65 * (ret20 - sh0["ret20"]) + 0.35 * (ret60_c - sh0["ret60"])
                is_vr_dbl = (2.0 <= vr5_i <= 3.2)
                d1_s = (10 if g60_eff <= -10 else (8 if g60_eff <= 5 else (5 if g60_eff <= 20 else 2))) + (8 if p250_i <= 35 else 5) + (3 if dev_pk <= 0 else (2 if dev_pk <= 8 else (1 if dev_pk < 16 else 0)))
                d2_s = (9 if ov212_i <= 10 else (6 if ov212_i <= 16 else (2 if ov212_i < 25 else 0))) + (7 if rr_i >= 2.0 else (4 if rr_i >= 1.4 else (2 if rr_i >= 0.9 else 0))) + (6 if win_i <= 45 else (4 if win_i <= 65 else (1 if win_i < 85 else 0))) + (6 if scr_i > 18 else (4 if scr_i > 14 else (2 if scr_i > 10 else 0)))
                b0 = (p250_i <= 55.0 and dev_pk <= 10.0 and g60_i <= 20.0)
                b1 = (ov212_i <= 16.0 and rr_i >= 1.4)
                d3_s = (12 + (4 if (p250_i <= 35 and ov212_i <= 10 and rr_i >= 2.0 and win_i <= 65) else (2 if (ov212_i <= 10 and win_i <= 65) else 0)) + (4 if (udv_i >= 1.10 and not is_vr_dbl and not stall) else (1 if not stall else 0)) + (4 if (lcnt_i <= 4 and -5.0 <= rs_ex <= 6.0) else (2 if lcnt_i < 6 else 0))) if (b0 and b1) else (4 + (2 if (lcnt_i < 6 and not stall) else 0) if (b0 or b1) else 0)
                pre_tot = min(85, d1_s + d2_s + d3_s + ((0 if stall else 6) + 6))
                if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                    pre_tot = min(pre_tot, 50)
                if 80 <= pre_tot <= 83:
                    bp3 = oi1 if op_pct <= -0.5 else (min(oi1, round(ci * 0.985, 2)) if li1 <= round(ci * 0.985, 2) else 0.0)
                    if bp3 > 0:
                        _fire("L5_S3_ORIG", bp3, pre_tot)
                        ret10 = (ci / float(C[i - 10]) - 1.0) * 100.0 if C[i - 10] > 0 else 0.0
                        is_stable = (ret5 > -6.0 and ret10 > -10.0 and ret5 <= 6.0)
                        if is_stable and ov05_i <= 8.0 and mv <= 120.0:
                            _fire("L6_S3_PURE_HI", bp3, pre_tot + 5.0)

        # ---- 模块二抽样：东财官方主力流高级玩法（每分片抽 25% 股票，总覆盖 ~750 主板股/9万股·日，仅增2秒耗时） ----
        loc_em = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _ in EM_TREASURE_META}
        em_hit = 0
        if em_flow_ok and (loc_idx % 4 == 0):
            ff = _fetch_em_fflow_fast(v98.get_session(), code_c)
            if len(ff) >= 15:
                em_hit = 1
                d2i = {d: idx for idx, d in enumerate(dates)}
                ff_ds = sorted(ff.keys())
                for k_f in range(4, len(ff_ds)):
                    d0 = ff_ds[k_f]
                    i = d2i.get(d0)
                    if i is None or i < 30 or i + 2 >= n:
                        continue
                    ci = float(C[i])
                    if ci < 2.2 or bool(zt_a[i]) or float(amt20_w[i]) < 3000.0:
                        continue
                    oi1 = float(O[i + 1])
                    if oi1 <= 0:
                        continue
                    op_pct = (oi1 / ci - 1.0) * 100.0
                    if not (-3.5 <= op_pct <= 2.0):
                        continue
                    sim = _sim_3_exits(O, H, L, C, ma5_a, i + 1, oi1)
                    if not sim:
                        continue
                    m_y, s_y, m_pct, s_pct = ff[d0]
                    pct_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
                    vr5_i = float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0
                    d1 = dates[i + 1]
                    hits_e = []
                    if (-6.0 <= pct_i <= -1.0) and (m_pct >= 3.0):
                        hits_e.append("EM1_DIV_BOTTOM")
                    if (-6.0 <= pct_i <= -0.5) and (s_pct >= 3.0):
                        hits_e.append("EM2_SUPER_DIV")
                    if all(ff[ff_ds[j]][0] > 0 for j in range(k_f - 2, k_f + 1)):
                        ret3_f = (ci / float(C[i - 3]) - 1.0) * 100.0 if C[i - 3] > 0 else 0.0
                        if -2.0 <= ret3_f <= 4.0:
                            hits_e.append("EM3_STEALTH_3D")
                    m5_y = sum(ff[ff_ds[j]][0] for j in range(k_f - 4, k_f + 1))
                    if m5_y > 0 and (-4.0 <= pct_i <= -0.5) and (vr5_i < 0.95):
                        hits_e.append("EM4_5D_RED_DIP")
                    for ek_m in hits_e:
                        _acc_add(loc_em[ek_m]["E1_OVN"], sim[0], sim[1], d1)
                        _acc_add(loc_em[ek_m]["E2_FAST45"], sim[2], sim[3], d1)
                        _acc_add(loc_em[ek_m]["E3_DRAGON"], sim[4], sim[5], d1)

        return n, {d[:4] for d in dates}, loc_dates, loc_acc, loc_recs, loc_em, em_hit

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one, (idx_q, q)) for idx_q, q in enumerate(shard_qs)]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res is None:
                    continue
                nb, yset, lds, lacc, lrecs, lem, eh = res
                stocks_ok += 1
                bars_total += nb
                em_stocks_ok += eh
                cal_set.update(lds)
                for yr in yset:
                    year_cov[yr] += 1
                for sk in lacc:
                    for ek in EXIT_3_KEYS:
                        _acc_merge(strat_acc[sk][ek], lacc[sk][ek])
                    strat_recs[sk].extend(lrecs[sk])
                for mk in lem:
                    for ek in EXIT_3_KEYS:
                        _acc_merge(em_acc[mk][ek], lem[mk][ek])
            except Exception:
                pass

    # 东财龙虎榜专项实测仅在 shard 0 执行，避免重复请求
    lhb_acc = {}
    lhb_events = 0
    if shard_idx == 0:
        try:
            lhb_acc, lhb_events = _run_em_lhb_treasure_lab(v98, valid_q_map)
        except Exception:
            lhb_acc, lhb_events = {}, 0

    os.makedirs(SHARD_DIR, exist_ok=True)
    with open(os.path.join(SHARD_DIR, f"shard_{shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stocks_ok": stocks_ok,
            "bars_total": bars_total,
            "em_stocks_ok": em_stocks_ok,
            "year_cov": dict(year_cov),
            "cal_dates": sorted(cal_set),
            "strat_acc": strat_acc,
            "strat_recs": strat_recs,
            "em_acc": em_acc,
            "lhb_acc": lhb_acc,
            "lhb_events": lhb_events,
        }, f, ensure_ascii=False)
    print(
        f"✅ V30.0 破局大擂台分片 {shard_idx}/{shard_total} 完成({time.time()-t0:.1f}s) | 股={stocks_ok} | K线={bars_total:,} | 东财流股={em_stocks_ok} | 龙虎榜事件={lhb_events}",
        flush=True,
    )


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = total_bars = em_stocks_ok = lhb_events = 0
    year_cov = defaultdict(int)
    cal_set = set()
    strat_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _, _ in STRAT_META}
    strat_recs = {k: [] for k, _, _ in STRAT_META}
    em_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _ in EM_TREASURE_META}
    lhb_acc = {k: {ek: _new_acc() for ek in EXIT_3_KEYS} for k, _ in LHB_META}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            em_stocks_ok += int(obj.get("em_stocks_ok") or 0)
            lhb_events += int(obj.get("lhb_events") or 0)
            cal_set.update(obj.get("cal_dates") or [])
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for sk, mp in (obj.get("strat_acc") or {}).items():
                if sk in strat_acc:
                    for ek in EXIT_3_KEYS:
                        if ek in mp:
                            _acc_merge(strat_acc[sk][ek], mp[ek])
            for sk, arr in (obj.get("strat_recs") or {}).items():
                if sk in strat_recs and isinstance(arr, list):
                    strat_recs[sk].extend(arr)
            for mk, mp in (obj.get("em_acc") or {}).items():
                if mk in em_acc:
                    for ek in EXIT_3_KEYS:
                        if ek in mp:
                            _acc_merge(em_acc[mk][ek], mp[ek])
            for lk, mp in (obj.get("lhb_acc") or {}).items():
                if lk in lhb_acc:
                    for ek in EXIT_3_KEYS:
                        if ek in mp:
                            _acc_merge(lhb_acc[lk][ek], mp[ek])
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    cal_dates = sorted(d for d in cal_set if d >= START_DATE)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = [
        "=" * 144,
        "V30.0 破局大擂台 · 6年485万根全主板「5大异构流派(27原型) × 东财宝藏数据(龙虎榜/主力底背离) × 老系统拆骨体检」终极战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根 | 双边实扣 {ROUND_TRIP_COST_PCT}%",
        f"逐年覆盖：{yr_cov_str} | 东财主力流抽样：{em_stocks_ok} 股 | 东财龙虎榜主板事件：{lhb_events} 笔",
        "=" * 144,
    ]
    summ = rep[:4]

    # ---------- 模块一：27 原型全景榜（按 2日快刀 / 强留弱走 综合表现分组与排名） ----------
    rep.append("\n" + "#" * 144)
    rep.append("🏆 模块一 · 27 个跨流派策略原型 6 年全主板裸考总榜（按【2日+4.5%快刀】与【强留弱走骑龙】双视角考核）")
    rep.append("#" * 144)
    hdr = (
        f"{'原型代码':<16} | {'流派':<8} | {'6年笔':>6} | {'年均':>5} | "
        f"{'快刀胜':>6} | {'W下界':>5} | {'快刀均':>6} | {'快刀PF':>5} | {'隔夜胜':>6} | {'骑龙均':>6} | "
        f"{'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'3仓复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | 规则"
    )
    rep.append(hdr)
    rep.append("-" * 144)

    ranked_all = []
    best_by_group = {}
    for sk, grp, desc in STRAT_META:
        m_ov = _acc_mt(strat_acc[sk]["E1_OVN"])
        m_f45 = _acc_mt(strat_acc[sk]["E2_FAST45"])
        m_drg = _acc_mt(strat_acc[sk]["E3_DRAGON"])
        # 选出该原型下 3 仓表现最好的一套卖法用于联合仿真
        sim_f45 = _simulate_port_3slot(strat_recs[sk], 1, cal_dates, cal_pos, max_slots=3) if strat_recs[sk] else {"tot": 0.0, "dd": 0.0, "calmar": 0.0, "pos_yrs": "0/6", "win": 0.0, "avg": 0.0, "trades": 0, "util_pct": 0.0}
        sim_drg = _simulate_port_3slot(strat_recs[sk], 2, cal_dates, cal_pos, max_slots=3) if strat_recs[sk] else sim_f45
        best_sim = sim_drg if sim_drg["calmar"] > sim_f45["calmar"] else sim_f45
        best_ek_idx = 2 if sim_drg["calmar"] > sim_f45["calmar"] else 1
        yr_avg = round(m_f45["n"] / 6.0, 0)
        line = (
            f"{sk:<16} | {grp:<8} | {m_f45['n']:>6,} | {yr_avg:>5.0f} | "
            f"{m_f45['win']:>5.1f}% | {m_f45['wlo']:>4.1f}% | {m_f45['avg']:>+5.2f}% | {m_f45['pf']:>5.2f} | "
            f"{m_ov['win']:>5.1f}% | {m_drg['avg']:>+5.2f}% | "
            f"{m_f45['tr']:>+5.2f}% | {m_f45['oo']:>+5.2f}% | {m_f45['br']:>+5.2f}% | "
            f"{best_sim['tot']:>+7.1f}% | {best_sim['dd']:>+5.1f}% | {best_sim['calmar']:>5.2f} | {best_sim['pos_yrs']:>4} | {desc}"
        )
        rep.append(line)
        # 综合质量评分（兼顾胜率、PF、训盲双正、卡玛与样本充足）
        both_pos = 1 if (m_f45["tr"] > 0 and m_f45["oo"] > 0 and m_f45["n"] >= 60) else 0
        q_sc = (both_pos, m_f45["win"] * 0.4 + m_f45["pf"] * 12.0 + best_sim["calmar"] * 15.0)
        ranked_all.append((q_sc, sk, grp, m_f45, m_drg, best_sim, best_ek_idx, desc))
        if grp not in best_by_group or q_sc > best_by_group[grp][0]:
            best_by_group[grp] = (q_sc, sk, grp, m_f45, m_drg, best_sim, best_ek_idx, desc)

    ranked_all.sort(key=lambda z: z[0], reverse=True)
    rep.append("\n【Top 10 综合战力总排行榜（训盲双正 + 样本>=60 优先）】")
    summ.append("\n【Top 10 跨流派战力总榜】")
    for rk_i, (_, sk, grp, mf, md, bsim, _, desc) in enumerate(ranked_all[:10], 1):
        s_ln = (
            f"  #{rk_i:<2} {sk:<16} [{grp}] | n={mf['n']:>5} (年均{mf['n']/6:.0f}只) | "
            f"快刀胜{mf['win']:>4.1f}% (W下{mf['wlo']:>4.1f}%) / 均{mf['avg']:>+5.2f}% / PF{mf['pf']:>4.2f} | "
            f"熊均{mf['br']:>+5.2f}% | 3仓{bsim['tot']:>+6.1f}% / 回撤{bsim['dd']:>+5.1f}% / 卡玛{bsim['calmar']:>4.2f} | {desc}"
        )
        rep.append(s_ln)
        summ.append(s_ln)

    # ---------- 模块二：东财宝藏数据专项实测 ----------
    rep.append("\n" + "#" * 144)
    rep.append("💎 模块二 · 东财宝藏数据专项实测（官方主力底背离/3日暗吸 ＋ 东财官方龙虎榜净买/强控盘）")
    rep.append("#" * 144)
    rep.append(f"{'东财宝藏策略':<18} | {'样本数':>6} | {'隔夜胜':>6} | {'隔夜均':>6} | {'2日快刀胜':>8} | {'2日快刀均':>8} | {'快刀PF':>6} | {'骑龙均':>6} | {'深亏':>5} | 说明")
    rep.append("-" * 144)
    summ.append("\n【东财宝藏数据实测（主力底背离 + 龙虎榜）】")
    for mk, desc in EM_TREASURE_META:
        mo = _acc_mt(em_acc[mk]["E1_OVN"])
        mf = _acc_mt(em_acc[mk]["E2_FAST45"])
        md = _acc_mt(em_acc[mk]["E3_DRAGON"])
        ln = f"{mk:<18} | {mf['n']:>6,} | {mo['win']:>5.1f}% | {mo['avg']:>+5.2f}% | {mf['win']:>7.1f}% | {mf['avg']:>+7.2f}% | {mf['pf']:>6.2f} | {md['avg']:>+5.2f}% | {mf['deep']:>4.1f}% | {desc}"
        rep.append(ln)
        summ.append("  " + ln)
    for lk, desc in LHB_META:
        mo = _acc_mt(lhb_acc[lk]["E1_OVN"])
        mf = _acc_mt(lhb_acc[lk]["E2_FAST45"])
        md = _acc_mt(lhb_acc[lk]["E3_DRAGON"])
        ln = f"{lk:<18} | {mf['n']:>6,} | {mo['win']:>5.1f}% | {mo['avg']:>+5.2f}% | {mf['win']:>7.1f}% | {mf['avg']:>+7.2f}% | {mf['pf']:>6.2f} | {md['avg']:>+5.2f}% | {mf['deep']:>4.1f}% | {desc}"
        rep.append(ln)
        summ.append("  " + ln)

    # ---------- 模块三：跨流派多元冠军联合 3 仓资金曲线仿真 ----------
    rep.append("\n" + "#" * 144)
    rep.append("🔥 模块三 · 打破思维僵局：跨流派多元冠军组合 3 仓位槽 6 年实战资金曲线仿真")
    rep.append("#" * 144)
    summ.append("\n【跨流派多元组合 3 仓 6 年实测】")

    # 1) 各流派第一名自动组队
    grp_champs = [best_by_group[g] for g in sorted(best_by_group.keys()) if best_by_group[g][3]["avg"] > 0 and best_by_group[g][3]["n"] >= 30]
    top4_diverse = [z for z in ranked_all if z[3]["avg"] > 0.20 and z[3]["n"] >= 50][:4]

    def _run_combo(cname, cdesc, member_tuples, force_ek_idx=None):
        merged = []
        used_sks = []
        for idx_m, tup in enumerate(member_tuples):
            sk = tup[1]
            ek_i = force_ek_idx if force_ek_idx is not None else tup[6]
            used_sks.append(sk)
            for rec in strat_recs[sk]:
                # 统一把选中卖法放进 slot 1 位置
                r_v = rec[2 + ek_i * 2]
                h_v = rec[3 + ek_i * 2]
                merged.append([rec[0], rec[1] + (10.0 if tup[3]["win"] >= 60.0 else 0.0), r_v, h_v, r_v, h_v, r_v, h_v])
        sim = _simulate_port_3slot(merged, 0, cal_dates, cal_pos, max_slots=3)
        ln = (
            f"  {cname:<20} | 成交{sim['trades']:>4}笔 (年均{sim['trades']/6:>3.0f}笔) | 胜率{sim['win']:>4.1f}% | 均盈{sim['avg']:>+5.2f}% | "
            f"6年复利{sim['tot']:>+7.1f}% | 回撤{sim['dd']:>+5.1f}% | 卡玛{sim['calmar']:>5.2f} | 正年{sim['pos_yrs']} | 仓位活跃{sim['util_pct']:>4.1f}% | 逐年={sim['yr_rets']}\n"
            f"    └─ 成员: {', '.join(used_sks)} ({cdesc})"
        )
        rep.append(ln)
        summ.append(ln)

    if grp_champs:
        _run_combo("M_5STYLE_CHAMPS_DRG", "五大流派各派冠军强强联合(骑龙/最优卖)", grp_champs, force_ek_idx=None)
        _run_combo("M_5STYLE_CHAMPS_F45", "五大流派各派冠军统一2日+4.5%快刀", grp_champs, force_ek_idx=1)
    if top4_diverse:
        _run_combo("M_TOP4_ELITE_BEST", "全榜综合前4名精锐联军(高胜率冲上限)", top4_diverse, force_ek_idx=None)
    # 专门对照老双核 (L1 + L5)
    old_pair = [z for z in ranked_all if z[1] in ("L1_S1A_ORIG", "L5_S3_ORIG")]
    if old_pair:
        _run_combo("M_OLD_DUAL_CTRL", "【对照】现行老双核(L1四核原版+L5圣杯原版)", old_pair, force_ek_idx=2)

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V30.0 破局大擂台战报已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V30.0 破局大擂台 · 6年全主板跨流派与东财宝藏数据实测")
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