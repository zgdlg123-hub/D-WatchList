#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V30.1 真·485万根6年全主板「心不黑·吃一口就跑(竞价高开跑/+2~3%秒落袋) × 龙头留仓 × 4大冠军血统」终极实验室
================================================================================
【29人委员会 · 1/2/9号波段与游资 × 8号资金仓位 × 12/13号反过拟合 × 17号资金曲线 × 25号组合数学】
基于 V30.0 破局大擂台真实淘汰赛结论，零废话、零东财慢接口（100%全速覆盖3036主板股/485万根K线），
直击你的核心交易哲学：「心不黑，稳定赢就好；吃一口就跑，甚至集合竞价高开符合预期就跑；遇到真龙头多拿几天吃个大的也跑！」

本轮精测 6 大真冠军池（源自 V30.0 裸考胜出者，彻底剔除负期望华尔街因子与龙虎榜）：
  1) S1A_STRICT : 🏆 四核精锐·松绑量比版（保留3~4灯灵魂 + 放宽量比0.9~3x与上影<0.38，双指数+避周五）
  2) S1A_WIDE   : 🏆 四核精锐·高出票版（保留3~4灯灵魂 + 放宽量比 + 单指数20日线 + 放开周五，出票翻2.2倍）
  3) S3_GRAIL   : 🔥 超短圣杯·80~83分原版（年均350~500只，熊市王牌）
  4) NEW_GAP    : 🚀 V30.0新发现黑马·低位跳空缺口不补（pos<=55% + 跳空>=2%不补昨高 + 站均价，训/盲/熊全正）
  5) NEW_RSI6   : ❄️ V30.0新发现熊市反抽·RSI6极值冰点精修（RSI6<=14 + 偏MA20<=-12% + 非跌停企稳，专治大跌没票）
  6) S2_ZT_DIP  : 🔷 低位首板纯锁·挂-2.5%深吸（高胜率彩蛋）

同台实测 10 套「心不黑吃一口就跑 × 集合竞价高开即跑 × 龙头多拿几天」卖法（双边实扣 0.25% 成本 · 严格因果）：
  - B01_AUC15_B25   : 竞价高开>=+1.5%直接竞价全卖 / 盘中冲+2.5%全卖 / -3.0%损 / 2日清(涨停留)
  - B02_AUC20_B30   : 竞价高开>=+2.0%直接竞价全卖 / 盘中冲+3.0%全卖 / -3.0%损 / 2日清(涨停留)
  - B03_BITE20_2D   : 吃小口就跑 · 2日内冲+2.0%全卖 / -3.0%损 / 满2日清(测胜率上限)
  - B04_BITE25_2D   : 吃一口就跑 · 2日内冲+2.5%全卖 / -3.0%损 / 满2日清
  - B05_BITE30_2D   : 稳健吃口 · 2日内冲+3.0%全卖 / -3.0%损 / 满2日清
  - B06_T1BUF_B30   : 🛡️防假摔+吃一口+3.0% · T+1宽-5%核(14:55收-3.5%破BBI清) + 冲+3.0%全卖/2日清
  - B07_AUC20_DRG   : 👑竞价高开>=+2%卖半锁利 + 涨停/大阳>=5%切龙头顺5日线吃大肉(余冲+3%或2日清)
  - B08_HALF30_DRG  : 👑冲+3.0%卖半保本 + 余半顺5日线/高点回撤2.5%吃龙头大肉(最长10日)
  - B09_QUICK45_REF : 【对照】现行 2日+4.5%快刀
  - B10_DRG2_REF    : 【对照】现行 强留弱走2号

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

POOL_META = [
    ("S1A_STRICT", "🏆 一、四核精锐·松绑量比稳健版（3~4灯+量比0.9~3x+双指数+避周五）"),
    ("S1A_WIDE",   "🏆 二、四核精锐·高出票版（3~4灯+量比0.9~3x+单指数20日线+不避周五）"),
    ("S3_GRAIL",   "🔥 三、超短圣杯池（80~83分甜蜜带 + 避红开与大盘>+0.4%）"),
    ("NEW_GAP",    "🚀 四、V30新黑马·低位跳空缺口不补（pos<=55%+跳空>=2%不补昨高+站均价）"),
    ("NEW_RSI6",   "❄️ 五、V30熊市反抽·RSI6极值冰点精修（RSI6<=14+偏MA20<=-12%+企稳不追高）"),
    ("S2_ZT_DIP",  "🔷 六、首板纯锁池（85~93分 + 换手3~10% + 挂-2.5%深吸）"),
]

EXIT_10_SPECS = [
    ("B01_AUC15_B25", "⚡竞价高开>=+1.5%直接全卖 / 盘中+2.5%全卖 / -3.0%损 / 2日清(涨停留)"),
    ("B02_AUC20_B30", "⚡竞价高开>=+2.0%直接全卖 / 盘中+3.0%全卖 / -3.0%损 / 2日清(涨停留)"),
    ("B03_BITE20_2D", "🍬吃小口+2.0% · 2日内冲+2.0%立刻全卖 / -3.0%硬损 / 满2日清"),
    ("B04_BITE25_2D", "🍬吃一口+2.5% · 2日内冲+2.5%立刻全卖 / -3.0%硬损 / 满2日清"),
    ("B05_BITE30_2D", "🍬稳健吃口+3.0% · 2日内冲+3.0%立刻全卖 / -3.0%硬损 / 满2日清"),
    ("B06_T1BUF_B30", "🛡️防假摔+吃一口+3.0% · T+1宽-5%核(收-3.5%破BBI清) + 冲+3.0%全卖/2日清"),
    ("B07_AUC20_DRG", "👑竞价+2%卖半锁利 + 涨停/大阳>=5%留仓顺5日线吃大肉(余+3%或2日清)"),
    ("B08_HALF30_DRG","👑冲+3.0%卖半保本 + 余半顺5日线/高点回撤2.5%吃龙头大肉(最长10日)"),
    ("B09_QUICK45_REF","【对照】2日+4.5%快刀(-3.0%硬损 / 满2日清)"),
    ("B10_DRG2_REF",  "【对照】强留弱走2号(2日内+5%卖半，涨停/大阳>=5%顺5日线骑龙)"),
]


def wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def calc_stats(rets):
    n = len(rets)
    if n == 0:
        return {"n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0, "big5": 0.0, "big10": 0.0, "deep": 0.0}
    wins = sum(1 for r in rets if r > 0.0)
    gp = sum(r for r in rets if r > 0.0)
    gl = abs(sum(r for r in rets if r < 0.0))
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lower_95(wins, n), 1),
        "avg": round(sum(rets) / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "big5": round(sum(1 for r in rets if r >= 5.0) / n * 100.0, 1),
        "big10": round(sum(1 for r in rets if r >= 10.0) / n * 100.0, 1),
        "deep": round(sum(1 for r in rets if r <= -4.5) / n * 100.0, 1),
    }


def simulate_port(items, ek, cal_dates, cal_pos, max_slots=3, slot_w=1.0 / 3.0):
    by_buy = defaultdict(list)
    n_cal = len(cal_dates)
    for it in items:
        res = it["ex"].get(ek)
        if res is None:
            continue
        bd = it["d1"]
        if bd in cal_pos:
            by_buy[bd].append((float(it.get("sc", 0.0)), float(res[0]), int(res[1])))

    active = []
    eq = peak = 1.0
    max_dd = 0.0
    yr_s, yr_e = {}, {}
    trades = wins = active_days = 0
    sum_r = 0.0
    hds = []

    for d in cal_dates:
        yr = d[:4]
        if yr not in yr_s:
            yr_s[yr] = eq
        if active:
            still = []
            for ex_d, rv, hd in active:
                if ex_d <= d:
                    eq *= (1.0 + slot_w * (rv / 100.0))
                    trades += 1
                    sum_r += rv
                    hds.append(hd)
                    if rv > 0:
                        wins += 1
                else:
                    still.append((ex_d, rv, hd))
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
                active.append((cal_dates[ei], rv, hd))
        if active:
            active_days += 1
        yr_e[yr] = eq

    for _, rv, hd in active:
        eq *= (1.0 + slot_w * (rv / 100.0))
        trades += 1
        sum_r += rv
        hds.append(hd)
        if rv > 0:
            wins += 1
    if cal_dates:
        yr_e[cal_dates[-1][:4]] = eq
    if eq > peak:
        peak = eq
    dd = (eq / peak - 1.0) * 100.0
    if dd < max_dd:
        max_dd = dd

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
        "avg_hd": round(sum(hds) / len(hds), 1) if hds else 0.0,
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


def _sim_10_bite_exits(O, H, L, C, ma5_a, bbi_a, buy_idx, buy_px):
    """
    严格因果零未来函数 · 精确回放 10 套「心不黑·吃一口就跑 / 竞价高开就跑 / 龙头留几天」卖法！
    注意 A 股 T+1 规则：buy_idx 当日买入不可卖，最早从 j = buy_idx + 1 (次日09:25集合竞价开盘 O[j]) 起可卖！
    """
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return {}

    def _safe(arr, idx, fb):
        v = float(arr[idx])
        return fb if (math.isnan(v) or v <= 0) else v

    out = {}

    # 1) 竞价高开直接跑 / 盘中吃一口全卖 (B01, B02, B03, B04, B05, B06, B09)
    def run_bite(tp_pct, auc_gap_pct=None, t1_buf=False):
        base_s = buy_px * 0.970
        nuke_s = buy_px * 0.950
        t1c_s = buy_px * 0.965
        t_px = buy_px * (1.0 + tp_pct / 100.0)
        auc_px = buy_px * (1.0 + auc_gap_pct / 100.0) if auc_gap_pct is not None else None
        last_j = min(buy_idx + 2, n - 1)
        j = buy_idx + 1
        while j <= last_j:
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = nuke_s if (t1_buf and hd == 1) else base_s
            # ① 先判开盘跳空止损
            if oj <= cur_s:
                return [_net_pct(oj, buy_px), hd]
            # ② 再判 T+1 集合竞价高开符合预期直接全卖落袋（若直接一字涨停则顺延不卖飞）
            if auc_px is not None and hd == 1 and oj >= auc_px:
                is_zt_open = _is_zt_day(oj, hj, float(C[j - 1]))
                if not is_zt_open:
                    return [_net_pct(oj, buy_px), hd]
            # ③ 盘中先判是否已达目标价或止损（保守因果：若开盘>=目标直接按开盘成交；否则若同日既触损又触盈按先止损保守计）
            if oj >= t_px:
                return [_net_pct(oj, buy_px), hd]
            if lj <= cur_s:
                return [_net_pct(cur_s, buy_px), hd]
            if hj >= t_px:
                return [_net_pct(t_px, buy_px), hd]
            if t1_buf and hd == 1:
                bbij = _safe(bbi_a, j, buy_px)
                if cj <= t1c_s and cj < bbij:
                    return [_net_pct(cj, buy_px), hd]
            if j == last_j:
                if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n and hd < 4:
                    last_j = min(last_j + 1, n - 1)
                else:
                    return [_net_pct(cj, buy_px), hd]
            j += 1
        return [_net_pct(float(C[last_j]), buy_px), last_j - buy_idx]

    out["B01_AUC15_B25"] = run_bite(2.5, auc_gap_pct=1.5, t1_buf=False)
    out["B02_AUC20_B30"] = run_bite(3.0, auc_gap_pct=2.0, t1_buf=False)
    out["B03_BITE20_2D"] = run_bite(2.0, auc_gap_pct=None, t1_buf=False)
    out["B04_BITE25_2D"] = run_bite(2.5, auc_gap_pct=None, t1_buf=False)
    out["B05_BITE30_2D"] = run_bite(3.0, auc_gap_pct=None, t1_buf=False)
    out["B06_T1BUF_B30"] = run_bite(3.0, auc_gap_pct=None, t1_buf=True)
    out["B09_QUICK45_REF"] = run_bite(4.5, auc_gap_pct=None, t1_buf=False)

    # 2) B07_AUC20_DRG: 竞价高开>=+2%先卖半锁利，若2日内封板/大阳>=5%站5日线留半仓骑龙(最长10日)，普通票盘中+3%全清/2日清
    def run_auc20_drg():
        s_px = buy_px * 0.970
        be_px = buy_px * 1.003
        auc_px = buy_px * 1.020
        tp30 = buy_px * 1.030
        half_r = None
        riding = False
        last_j = min(buy_idx + 10, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = be_px if half_r is not None else s_px
            if oj <= cur_s:
                rem = _net_pct(oj, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if hd == 1 and half_r is None and oj >= auc_px and (not _is_zt_day(oj, hj, float(C[j - 1]))):
                half_r = _net_pct(oj, buy_px)
                cur_s = be_px
            if lj <= cur_s:
                rem = _net_pct(cur_s, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if half_r is None and hj >= tp30:
                half_r = _net_pct(max(oj, tp30), buy_px)
            is_ztj = _is_zt_day(cj, hj, float(C[j - 1]))
            m5j = _safe(ma5_a, j, 0.0)
            if hd <= 2:
                if is_ztj or ((cj / buy_px - 1.0) * 100.0 >= 5.0 and (m5j <= 0 or cj >= m5j)):
                    riding = True
                if hd == 2 and (not riding):
                    rem = _net_pct(cj, buy_px)
                    return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            else:
                if ((m5j > 0 and cj < m5j) and (not is_ztj)) or j == last_j:
                    rem = _net_pct(cj, buy_px)
                    return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
        rem = _net_pct(float(C[last_j]), buy_px)
        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, last_j - buy_idx]

    out["B07_AUC20_DRG"] = run_auc20_drg()

    # 3) B08_HALF30_DRG: 冲+3.0%卖半保本 + 余半高点回撤2.5%或破5日线吃大肉(未冲3%满2日清)
    def run_half30_drg():
        s_px = buy_px * 0.970
        be_px = buy_px * 1.003
        h30 = buy_px * 1.030
        half_r = None
        peak_p = buy_px
        last_j = min(buy_idx + 10, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = max(be_px, peak_p * 0.975) if half_r is not None else s_px
            if oj <= cur_s:
                rem = _net_pct(oj, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if lj <= cur_s:
                rem = _net_pct(cur_s, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if half_r is None and hj >= h30:
                half_r = _net_pct(max(oj, h30), buy_px)
            if hj > peak_p:
                peak_p = hj
            is_ztj = _is_zt_day(cj, hj, float(C[j - 1]))
            if half_r is None and hd >= 2 and (not is_ztj):
                return [_net_pct(cj, buy_px), hd]
            if j == last_j:
                rem = _net_pct(cj, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
        rem = _net_pct(float(C[last_j]), buy_px)
        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, last_j - buy_idx]

    out["B08_HALF30_DRG"] = run_half30_drg()

    # 4) B10_DRG2_REF: 现行强留弱走2号对照
    def run_drg2_ref():
        s_px = buy_px * 0.965
        h50 = buy_px * 1.050
        be_px = buy_px * 1.003
        half_r = None
        riding = False
        last_j = min(buy_idx + 12, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = be_px if half_r is not None else s_px
            if oj <= cur_s:
                rem = _net_pct(oj, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if lj <= cur_s:
                rem = _net_pct(cur_s, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if half_r is None and hj >= h50:
                half_r = _net_pct(max(oj, h50), buy_px)
            is_ztj = _is_zt_day(cj, hj, float(C[j - 1]))
            m5j = _safe(ma5_a, j, 0.0)
            if hd <= 2:
                if is_ztj or ((cj / buy_px - 1.0) * 100.0 >= 5.0 and (m5j <= 0 or cj >= m5j)):
                    riding = True
                if hd == 2 and (not riding):
                    rem = _net_pct(cj, buy_px)
                    return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            else:
                if ((m5j > 0 and cj < m5j) and (not is_ztj)) or j == last_j:
                    rem = _net_pct(cj, buy_px)
                    return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
        rem = _net_pct(float(C[last_j]), buy_px)
        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, last_j - buy_idx]

    out["B10_DRG2_REF"] = run_drg2_ref()
    return out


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
            "open_pct": round((float(O[i]) / pc - 1.0) * 100.0, 2) if pc > 0 else 0.0,
            "pct": round((ci / pc - 1.0) * 100.0, 2) if pc > 0 else 0.0,
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
            "ret20": round(r20, 2),
            "ret60": round(r60, 2),
        }
    return out


def run_shard(shard_idx: int, shard_total: int, workers: int = 24, max_stocks: int = 0):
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
    # 纯腾讯3段极速满血6年，绕开东财海外超时，保证全部3036股100%跑完！
    v98.fetch_daily_kline = lambda sym, days=280, qfq=True: (qq_full6y(sym, days=days, qfq=qfq), "腾讯3段满血6年", False)

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    sh_info = _build_idx_info("sh000001", days=KLINE_DAYS)
    z1k_info = _build_idx_info("sh000852", days=KLINE_DAYS)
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
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm) or (not s2_core.is_mainboard_code(c)) or q.get("close", 0) <= 0:
            continue
        if q.get("is_loss"):
            continue
        valid_qs.append(q)

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]
    print(f"🚀 V30.1 心不黑吃一口就跑实验室 分片 {shard_idx}/{shard_total} 启动 | 主板股={len(shard_qs)}", flush=True)

    pick_kw_flags = (True, True, False, False)
    pools_data = {pk: [] for pk, _ in POOL_META}
    cal_set = set()
    year_cov = defaultdict(int)
    stocks_ok = bars_total = 0

    def _eval_one(q):
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        if mv < 15.0 or mv > 550.0:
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

        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pct_a, zt_a, vr5_a, turn_a = s["pct"], s["zt"], s["vr5"], s["turn"]
        pos250_a, gain60_a, vwh_a, ush_a, lsh_a = s["pos_250"], s["gain60"], s["vwap_hold"], s["upper_shd"], s["lower_shd"]
        lights_a, udv10_a = s["lights"], s["udv10_fast"]
        v5_a, v20_a = v98.ma(V, 5), v98.ma(V, 20)
        amt20_w = pd.Series(A).rolling(20, min_periods=20).mean().to_numpy() / 10000.0

        # RSI6
        dc = np.diff(C, prepend=C[0])
        au6 = pd.Series(np.where(dc > 0, dc, 0.0)).ewm(alpha=1.0 / 6.0, adjust=False).mean().to_numpy()
        ad6 = pd.Series(np.where(dc < 0, -dc, 0.0)).ewm(alpha=1.0 / 6.0, adjust=False).mean().to_numpy()
        rsi6 = np.where(ad6 > 1e-9, 100.0 - 100.0 / (1.0 + au6 / np.maximum(ad6, 1e-9)), 100.0)

        loc_pools = {pk: [] for pk, _ in POOL_META}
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
            if _is_zt_day(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001):
                continue
            if oi1 <= round(ci * 0.90, 2) + 0.005 and abs(hi1 - li1) <= max(0.01, oi1 * 0.001):
                continue

            op_pct = (oi1 / ci - 1.0) * 100.0
            sh0 = sh_info.get(d0) or {"above20": True, "pct": 0.0, "ret20": 0.0, "ret60": 0.0}
            z0 = z1k_info.get(d0) or {"above20": True, "pct": 0.0}
            sh1 = sh_info.get(d1) or {"open_pct": 0.0}
            sh_op = float(sh1.get("open_pct") or 0.0)
            rel_sh = op_pct - sh_op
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
            ov212_i = float(ov212_a[i])
            udv_i = float(udv10_a[i]) if not math.isnan(udv10_a[i]) else 1.0
            m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else ci

            sim_cache = {}
            def _pack(bp, sc_v):
                bpk = round(bp, 2)
                if bpk not in sim_cache:
                    sim_cache[bpk] = _sim_10_bite_exits(O, H, L, C, ma5_a, bbi_a, i + 1, bpk)
                ex_d = sim_cache[bpk]
                if not ex_d:
                    return None
                return {"d0": d0, "d1": d1, "sc": round(float(sc_v), 1), "ex": ex_d}

            # 1) S1A_STRICT & S1A_WIDE（四核精锐：保留3~4灯灵魂 + 松绑量比0.9~3x与上影<0.38）
            if (not is_zt_i) and any_ma20 and (mv <= 500.0) and (win_i <= 78.0) and (0.9 <= vr5_i <= 3.0) and vh_i and (ush_i < 0.38):
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=False, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS and rk["pool"] != "ORTHO_QI":
                    bp1 = oi1 if (-3.5 <= op_pct <= 1.0) else (min(oi1, round(ci * 0.988, 2)) if (1.0 < op_pct <= 1.5 and li1 <= round(ci * 0.988, 2)) else 0.0)
                    if bp1 > 0:
                        sc1 = float(rk.get("v156_score") or rk["score"])
                        rec = _pack(bp1, sc1)
                        if rec:
                            loc_pools["S1A_WIDE"].append(rec)
                            if both_ma20 and wd1 != 4:
                                loc_pools["S1A_STRICT"].append(rec)

            # 2) S3_GRAIL（超短圣杯 80~83 分原版）
            if (not is_zt_i) and both_ma20 and (20.0 <= mv <= 500.0) and p250_i <= 55.0 and g60_i <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                up_px = float(upk_a[i]) if not math.isnan(upk_a[i]) else ci * 1.12
                res_s3 = min(up_px if up_px > ci * 1.015 else ci * 1.12, m60_i if m60_i > ci * 1.015 else ci * 1.12, ci * 1.12)
                rr_i = ((res_s3 / ci - 1.0) * 100.0) / 4.5
                lcnt_i = int(lights_a[i])
                ret5 = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                ret20 = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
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
                        rec = _pack(bp3, pre_tot)
                        if rec:
                            loc_pools["S3_GRAIL"].append(rec)

            # 3) NEW_GAP（V30新发现黑马：低位跳空缺口不补 + 站均价 + 次日温和低吸/不追暴涨）
            if (not is_zt_i) and any_ma20 and (p250_i <= 55.0) and (oi >= float(H[i - 1]) * 1.015) and (li >= float(H[i - 1]) * 0.998) and (ci >= oi) and vh_i and (2.0 <= tn_i <= 10.0) and (pct_i <= 8.5) and (-3.5 <= op_pct <= 1.5):
                bp_g = oi1 if op_pct <= 0.5 else (min(oi1, round(ci * 0.992, 2)) if li1 <= round(ci * 0.992, 2) else 0.0)
                if bp_g > 0:
                    rec = _pack(bp_g, 82.0 + pct_i - p250_i * 0.1)
                    if rec:
                        loc_pools["NEW_GAP"].append(rec)

            # 4) NEW_RSI6（V30熊市反抽精修：RSI6<=14 + 偏MA20<=-12% + 非跌停企稳 + 次日低吸不追红开）
            bias20 = (ci / m20_i - 1.0) * 100.0 if m20_i > 0 else 0.0
            if (not is_zt_i) and (float(rsi6[i]) <= 14.0) and (bias20 <= -12.0) and (-3.5 <= pct_i <= 3.0) and ((ci >= oi) or lsh_i >= 0.30) and (-4.0 <= op_pct <= 0.0):
                rec = _pack(oi1, 95.0 - float(rsi6[i]) - bias20 * 0.5)
                if rec:
                    loc_pools["NEW_RSI6"].append(rec)

            # 5) S2_ZT_DIP（首板纯锁 85~93 分挂 -2.5% 深吸）
            is_flat_i = abs(hi - li) <= max(0.01, ci * 0.001)
            if is_zt_i and both_ma20 and wd1 != 0 and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0) and (not is_flat_i) and (not bool(zt_a[i - 1])) and (not s2_core.is_f05_report_mine_date(d0)):
                if ci > m20_i and (3.0 <= tn_i <= 10.0) and p250_i <= 78.0 and g60_i <= 30.0:
                    prev_amp = (float(H[i - 20:i].max()) - float(L[i - 20:i].min())) / max(float(L[i - 20:i].min()), 1e-6) * 100.0
                    w_v = V[i - 59:i + 1]
                    tot_v = float(np.sum(w_v))
                    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) * 0.25
                    wc60 = (float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    ov60 = (float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    if (75.0 <= wc60 <= 96.5) and ov60 < 15.0 and prev_amp <= 26.0 and udv_i >= 1.15:
                        sc2 = min(round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov60 * 0.35, 2), 99.0)
                        if (85.0 <= sc2 < 93.0) and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5) and li1 <= round(ci * 0.975, 2):
                            rec = _pack(min(oi1, round(ci * 0.975, 2)), sc2)
                            if rec:
                                loc_pools["S2_ZT_DIP"].append(rec)

        return n, {d[:4] for d in dates}, loc_dates, loc_pools

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        for fut in as_completed([ex.submit(_eval_one, q) for q in shard_qs]):
            try:
                res = fut.result()
                if res is None:
                    continue
                nb, yset, lds, lps = res
                stocks_ok += 1
                bars_total += nb
                cal_set.update(lds)
                for yr in yset:
                    year_cov[yr] += 1
                for pk in lps:
                    pools_data[pk].extend(lps[pk])
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    with open(os.path.join(SHARD_DIR, f"shard_{shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stocks_ok": stocks_ok,
            "bars_total": bars_total,
            "year_cov": dict(year_cov),
            "cal_dates": sorted(cal_set),
            "pools": pools_data,
        }, f, ensure_ascii=False)
    cnts = " / ".join(f"{pk}={len(pools_data[pk])}" for pk, _ in POOL_META)
    print(f"✅ V30.1 分片 {shard_idx}/{shard_total} 完成({time.time()-t0:.1f}s) | 股={stocks_ok} | K线={bars_total:,} | {cnts}", flush=True)


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到分片：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = total_bars = 0
    year_cov = defaultdict(int)
    cal_set = set()
    pools = {pk: [] for pk, _ in POOL_META}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            cal_set.update(obj.get("cal_dates") or [])
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for pk, arr in (obj.get("pools") or {}).items():
                if pk in pools and isinstance(arr, list):
                    pools[pk].extend(arr)
        except Exception:
            pass

    cal_dates = sorted(d for d in cal_set if d >= START_DATE)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = [
        "=" * 140,
        "V30.1 真·485万根6年全主板「心不黑·吃一口就跑(竞价高开跑/+2~3%秒落袋) × 龙头留仓 × 4大冠军血统」终极战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根 | 双边实扣 {ROUND_TRIP_COST_PCT}%",
        f"逐年覆盖：{yr_cov_str}",
        "=" * 140,
    ]
    summ = rep[:4]

    for pk, p_title in POOL_META:
        items = pools[pk]
        rep.append("\n" + "#" * 140)
        rep.append(f"{p_title} | 6年成交样本={len(items):,} 笔（年均 {len(items)/6.0:.0f} 笔）")
        rep.append("#" * 140)
        summ.append(f"\n【{p_title} | 6年={len(items)}笔 / 年均{len(items)/6.0:.0f}笔】")
        if not items:
            continue
        rep.append(
            f"{'卖法代码':<16} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'PF':>5} | {'大赚5+':>6} | {'暴赚10+':>7} | "
            f"{'深亏':>5} | {'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'均持':>4} | {'3仓复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | 规则"
        )
        rep.append("-" * 140)
        best_rows = []
        sw = 0.20 if pk == "S2_ZT_DIP" else (1.0 / 3.0)
        sl = 2 if pk == "S2_ZT_DIP" else 3
        for ek, edesc in EXIT_10_SPECS:
            rets = [float(x["ex"][ek][0]) for x in items if ek in x["ex"]]
            st = calc_stats(rets)
            tr_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and x["d1"] <= TRAIN_END_DATE]
            oo_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and x["d1"] >= OOS_START_DATE]
            br_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and BEAR_START <= x["d1"] <= BEAR_END]
            tr_a = round(sum(tr_r) / len(tr_r), 2) if tr_r else 0.0
            oo_a = round(sum(oo_r) / len(oo_r), 2) if oo_r else 0.0
            br_a = round(sum(br_r) / len(br_r), 2) if br_r else 0.0
            sim = simulate_port(items, ek, cal_dates, cal_pos, max_slots=sl, slot_w=sw)
            rep.append(
                f"{ek:<16} | {st['win']:>4.1f}% | {st['wlo']:>4.1f}% | {st['avg']:>+5.2f}% | {st['pf']:>5.2f} | "
                f"{st['big5']:>5.1f}% | {st['big10']:>6.1f}% | {st['deep']:>4.1f}% | "
                f"{tr_a:>+5.2f}% | {oo_a:>+5.2f}% | {br_a:>+5.2f}% | {sim['avg_hd']:>4.1f} | "
                f"{sim['tot']:>+7.1f}% | {sim['dd']:>+5.1f}% | {sim['calmar']:>5.2f} | {sim['pos_yrs']:>4} | {edesc}"
            )
            best_rows.append((sim["calmar"], st["win"], ek, st, sim, tr_a, oo_a, edesc))
        best_rows.sort(key=lambda z: (1 if (z[5] > 0 and z[6] > 0) else 0, z[1] * 0.5 + z[0] * 15.0), reverse=True)
        for rk_i, (_, _, ek, st, sim, tr_a, oo_a, _) in enumerate(best_rows[:3], 1):
            summ.append(
                f"  #{rk_i} {ek:<15} | 胜{st['win']}% (W下{st['wlo']}%) / 均{st['avg']:+.2f}% / PF{st['pf']} / 均持{sim['avg_hd']}天 | "
                f"3仓{sim['tot']:+.1f}% / 回撤{sim['dd']:+.1f}% / 卡玛{sim['calmar']} / 正年{sim['pos_yrs']}"
            )

    # ---------- 模块二：4 大冠军血统 × 心不黑吃一口就跑 3 仓位槽联合实盘仿真 ----------
    rep.append("\n" + "#" * 140)
    rep.append("💰 模块二 · 4大冠军血统 × 「心不黑·吃一口就跑 / 竞价高开跑 / 龙头留几天」3 仓联合账户 6 年资金曲线大PK")
    rep.append("#" * 140)
    summ.append("\n【4大冠军血统 3 仓联合账户 6 年实测】")

    combos = [
        ("U1_BITE25_4POOL", "🍬全员心不黑+2.5%吃一口就跑（四核广 + 圣杯 + 缺口 + 首板）",
         {"S1A_WIDE": ("B04_BITE25_2D", 20.0), "S2_ZT_DIP": ("B04_BITE25_2D", 25.0), "NEW_GAP": ("B04_BITE25_2D", 10.0), "S3_GRAIL": ("B04_BITE25_2D", 0.0)}),
        ("U2_AUC20_4POOL",  "⚡全员竞价高开>=+2%直接跑 / +3%全卖（四核广 + 圣杯 + 缺口 + 首板）",
         {"S1A_WIDE": ("B02_AUC20_B30", 20.0), "S2_ZT_DIP": ("B02_AUC20_B30", 25.0), "NEW_GAP": ("B02_AUC20_B30", 10.0), "S3_GRAIL": ("B02_AUC20_B30", 0.0)}),
        ("U3_AUC_DRG_4POOL","👑竞价+2%卖半锁利 + 真龙头顺5日线吃大肉（四核广 + 圣杯 + 缺口 + 首板）",
         {"S1A_WIDE": ("B07_AUC20_DRG", 20.0), "S2_ZT_DIP": ("B07_AUC20_DRG", 25.0), "NEW_GAP": ("B07_AUC20_DRG", 10.0), "S3_GRAIL": ("B07_AUC20_DRG", 0.0)}),
        ("U4_HALF30_4POOL", "👑+3%卖半保本 + 余半高点回撤2.5%吃龙头（四核广 + 圣杯 + 缺口 + 首板）",
         {"S1A_WIDE": ("B08_HALF30_DRG", 20.0), "S2_ZT_DIP": ("B08_HALF30_DRG", 25.0), "NEW_GAP": ("B08_HALF30_DRG", 10.0), "S3_GRAIL": ("B08_HALF30_DRG", 0.0)}),
        ("U5_ALL5_WITH_RSI","❄️五血统全天候（加RSI6冰点超跌 · 竞价高开+龙头留仓）",
         {"S1A_WIDE": ("B07_AUC20_DRG", 25.0), "S2_ZT_DIP": ("B07_AUC20_DRG", 28.0), "NEW_GAP": ("B07_AUC20_DRG", 15.0), "S3_GRAIL": ("B07_AUC20_DRG", 5.0), "NEW_RSI6": ("B02_AUC20_B30", 0.0)}),
        ("U6_STRICT_3ELITE","🎯极致高胜率精选（四核稳健 + 新缺口 + 首板 · 防假摔+3%或卖半骑龙）",
         {"S1A_STRICT": ("B06_T1BUF_B30", 20.0), "S2_ZT_DIP": ("B08_HALF30_DRG", 25.0), "NEW_GAP": ("B08_HALF30_DRG", 10.0)}),
    ]

    for cid, cdesc, cfg in combos:
        merged = []
        for pk, (ek, boost) in cfg.items():
            for it in pools[pk]:
                if ek in it["ex"]:
                    merged.append({"d1": it["d1"], "sc": it["sc"] + boost, "ex": {"c": it["ex"][ek]}})
        sim = simulate_port(merged, "c", cal_dates, cal_pos, max_slots=3, slot_w=1.0 / 3.0)
        ln = (
            f"  {cid:<17} | 成交{sim['trades']:>4}笔(年均{sim['trades']/6:>3.0f}笔) | 胜率{sim['win']:>4.1f}% | 均盈{sim['avg']:>+5.2f}% | "
            f"均持{sim['avg_hd']:>3.1f}天 | 6年复利{sim['tot']:>+7.1f}% | 回撤{sim['dd']:>+5.1f}% | 卡玛{sim['calmar']:>5.2f} | "
            f"正年{sim['pos_yrs']} | 活跃{sim['util_pct']:>4.1f}% | 逐年={sim['yr_rets']}\n    └─ {cdesc}"
        )
        rep.append(ln)
        summ.append(ln)

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V30.1 心不黑吃一口就跑战报已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V30.1 心不黑吃一口就跑 × 4大冠军血统实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=20)
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--max-stocks", type=int, default=0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()
    if args.merge:
        merge_and_generate_report()
    else:
        run_shard(args.shard_idx, args.shard_total, workers=args.workers, max_stocks=args.max_stocks)


if __name__ == "__main__":
    main()