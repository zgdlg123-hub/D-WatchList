#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V30.2 真实人类实盘仿真「拒绝空中楼阁(扣0.35%+有效击穿成交) × 风吹草动早逃 × 顶顶好精益提纯」终极实验室
================================================================================
【29人委员会联合操刀 · 严格贴合真实人类操作习惯】
彻底告别“最低买、最高卖”的理想型回测幻觉！全套采用【真实人类可100%执行】的严苛撮合引擎：
  1) 买单真实化：
     - 09:25 集合竞价开盘买：真实成交价 = O[i+1] * (1 + 0.10%滑点)（9:24挂单人人能买到）
     - 挂单低吸买：只有当次日盘中最低价 **有效击穿挂单价 0.30% 以上**（L <= limit * 0.997）才算排上队成交！
  2) 卖单真实化：
     - 盘中挂单止盈：只有当盘中最高价 **有效越过止盈价 0.30% 以上**（H >= tp * 1.003）才算真成交！
     - 盘中触发止损：触发后按 **止损价再恶化 0.30% 滑点** 成交（绝不按刚好触碰价理想成交）！
     - 09:25 竞价卖 / 14:50 尾盘卖：分别按 O[j] / C[j] 真实成交，双边另实扣 0.35% 综合税费与滑点！

三大核心实战实验模块（6年 2021~2026 全主板 · 仅60/00 · 剔ST/亏损 · 严格因果零未来函数）：
1) 【模块一 · 12 套「风吹草动就跑」多维主动逃生纪律大PK】（彻底告别死扛到 -5%！）
   覆盖：
   - E01_TIGHT_20     : 紧防守-2.0%硬损 + 竞价+2%跑 / 盘中+3%吃一口 / 2日清
   - E02_TIGHT_25     : 紧防守-2.5%硬损 + 竞价+2%跑 / 盘中+3.5%吃一口 / 2日清
   - E03_AUC_WEAK_ESC : 【风吹草动1·竞价弱势早逃】T+1竞价低开<=-1.5%且弱于上证(rel<=-1.2%)直接开盘跑！绝不等-5%！
   - E04_VWAP_ESC     : 【风吹草动2·盘口破均价早逃】T+1收盘压在当日均价线下且浮亏，14:50直接走不留过夜！
   - E05_STALL_ESC    : 【风吹草动3·放量滞涨/长上影早逃】冲高留长上影(>=0.42)或放量收阴，14:50直接走！
   - E06_MKT_ESC      : 【风吹草动4·大盘转弱联防早逃】上证或中证1000大跌<=-1.0%且个股浮亏，14:50先撤防系统性大面！
   - E07_TIME_ESC     : 【风吹草动5·不涨就是弱】T+1全天最高连+1.2%都冲不到且收绿，14:50果断换现金！
   - E08_MULTI_ESC_B3 : 🏆【风吹草动多维联防 + 吃一口+3%】竞价弱逃 + 破均价逃 + 滞涨逃 + 大盘联防逃 + 硬损-2.5% + 吃+3%跑！
   - E09_MULTI_ESC_DRG: 🏆【风吹草动多维联防 + 龙头留几天】不行就秒逃，真龙头(封板或大阳>=5%站5日线)卖半保本顺5日线吃大肉！
   - E10_AUC2_DRG_ESC : 🏆【竞价高开>=+2%先吃一半 + 龙头留仓 + 风吹草动早逃】心不黑稳落袋 + 不卖飞真龙 + 不死扛！
   - E11_REF_OLD_30   : 【老对照】机械-3.0%硬损 + 2日+4.5%快刀
   - E12_REF_OLD_50   : 【老对照】T+1扛-5%核线防假摔 + 2日+4.5%快刀（正面验证死扛-5%到底坑不坑！）

2) 【模块二 · 广撒网 → 重点培养提纯：16 套「顶顶好」高确定性选股模型 6 年真实人类裸考】
   - 专门筛选「宁缺毋滥、选出来顶顶好」的高确定性标准（多维共振 + 09:25确定性验证 + 防同日踩踏），
   - 全部用 **真实人类口径(扣0.35%+有效击穿)** + **风吹草动多维联防** 考核，自动按「3仓真实卡玛 × 真实胜率 × 6年正年率」排总榜！

3) 【模块三 · 真实人类 3 仓实盘账户仿真（含资金利用率、最大连亏、逐年真实收益）】
   - 强制检测日聚类踩踏风险：单日最多只买前 2~3 只最高确定性标的，彻底杜绝虚高单笔收益欺骗！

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

# 严苛真实人类交易成本：双边佣金+印花税+盘口冲击共 0.35%（绝不美化！）
REAL_COST_PCT = 0.35
BUY_SLIP = 0.0010      # 竞价/市价买入额外滑点 +0.10%
STOP_SLIP = 0.0030     # 盘中止损触发额外滑点 -0.30%
LIMIT_PENETRATE = 0.0030  # 盘中挂单买入/止盈必须被真实价格有效击穿 0.30% 才算排上队成交！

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

# ---------- 模块一：12 套「风吹草动就跑」退出纪律 ----------
EXIT_12_SPECS = [
    ("E01_TIGHT_20",     "紧损-2.0% + 竞价+2%跑/盘中+3%吃一口/2日清"),
    ("E02_TIGHT_25",     "紧损-2.5% + 竞价+2%跑/盘中+3.5%吃一口/2日清"),
    ("E03_AUC_WEAK_ESC", "🌬️风吹草动1·竞价弱逃(T+1低开<=-1.5%且弱于沪直接竞价跑) + 硬损-2.8% + 吃+3.5%"),
    ("E04_VWAP_ESC",     "🌬️风吹草动2·破均价早逃(T+1收破当日均价且浮亏14:50走) + 硬损-2.8% + 吃+3.5%"),
    ("E05_STALL_ESC",    "🌬️风吹草动3·放量滞涨/长上影早逃(上影>=0.42且放量14:50走) + 硬损-2.8% + 吃+3.5%"),
    ("E06_MKT_ESC",      "🌬️风吹草动4·大盘转弱联防早逃(指数跌<=-1.0%且浮亏14:50撤) + 硬损-2.8% + 吃+3.5%"),
    ("E07_TIME_ESC",     "🌬️风吹草动5·不涨就是弱(T+1最高<+1.2%且收绿14:50换现金) + 硬损-2.8% + 吃+3.5%"),
    ("E08_MULTI_ESC_B3", "🏆多维风吹草动联防 + 吃一口+3.0%(竞价弱/破均/滞涨/大盘/不涨任一触发即撤 · 硬损-2.5%)"),
    ("E09_MULTI_ESC_DRG","🏆多维风吹草动联防 + 龙头留几天(不行就秒撤 · 封板/大阳>=5%站5日线卖半顺5日线吃大肉)"),
    ("E10_AUC2_DRG_ESC", "👑竞价+2%先吃一半 + 龙头顺5日线留仓 + 多维风吹草动早逃(硬损-2.5%)"),
    ("E11_REF_OLD_30",   "【老对照】机械-3.0%硬损 + 2日+4.5%快刀(不看风吹草动)"),
    ("E12_REF_OLD_50",   "【老对照】T+1死扛-5.0%核线防假摔 + 2日+4.5%快刀(验证扛-5%真假)"),
]

# ---------- 模块二：16 套「顶顶好」精益提纯选股模型（广撒网 -> 重点提纯） ----------
ELITE_16_SPECS = [
    ("T01_S1A_BASE",     "四核精锐·基准(3~4灯+量比0.9~3x+站均价+双指数+避周五)"),
    ("T02_S1A_LIGHT_OV", "四核精锐·轻压提纯(T01 + 近0~5%吃肉路套牢<=10% + 距压>=5%)"),
    ("T03_S1A_LOW_POS",  "四核精锐·绝对低位提纯(T01 + 250日位置<=40% + 换手2~7%)"),
    ("T04_S1A_AUC_OK",   "四核精锐·09:25确定性提纯(T01 + 次日开-2.5%~+0.8%且强于上证rel>=-0.8%)"),
    ("T05_S1A_ULTRA",    "👑四核精锐·顶顶好双纯(T01 + 温和量1.1~2.2x + 近套<=12% + 09:25同步大盘)"),
    ("T06_S1A_HIGHFREQ", "四核扩频·稳健版(3~4灯+量比0.9~2.6x+单指数MA20+09:25开-2.5%~+0.8%强于大盘)"),
    ("T07_S3_BASE",      "超短圣杯·基准(80~83分 + 避红开与大盘>+0.4%)"),
    ("T08_S3_DIAMOND",   "👑超短圣杯·钻石核提纯(80~83分 + 09:25低开-2.5%~-0.8% + 同步大盘rel -1.2~+0.6%)"),
    ("T09_S3_STABLE",    "超短圣杯·企稳轻压提纯(80~83分 + 非飞刀企稳 + 250日<=35% + 换手>=1.5%)"),
    ("T10_S3_WARM_LOW",  "超短圣杯·暖盘强势提纯(80~83分 + 站均价阳线 + 近10日阳量>阴量udv>=1.15)"),
    ("T11_GAP_PURE",     "🚀低位跳空缺口·精纯版(pos<=45%+跳空>=2%不补昨高+轻压ov05<=10%+09:25不暴涨)"),
    ("T12_GAP_WARM",     "🚀低位跳空缺口·双指数共振版(T11 + 双指数>=MA20 + 换手2.5~8% + 站均价)"),
    ("T13_ZT_PURE",      "🔷首板纯锁·顶顶好(85~93分+换手3~10%+次日有效击穿-2.5%深吸)"),
    ("T14_ZT_EXPAND",    "🔷低位首板·扩频精纯(pos<=55%+首板换3~10%+轻压+双指数>=MA20+击穿-2.2%深吸)"),
    ("T15_CROSS_S1_S3",  "🔥跨血统双核共振(四核启/正交启 + 圣杯底分>=72 + 轻压 + 09:25确定性)"),
    ("T16_CROSS_4IN1",   "🔥多维共振打分Top(低位<=45% + 轻压ov05<=8% + 3~4灯 + udv>=1.2 + 温和阳1.2~2.3x + 09:25确定性)"),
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
        return {"n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0, "big5": 0.0, "deep": 0.0}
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
        "deep": round(sum(1 for r in rets if r <= -4.0) / n * 100.0, 1),
    }


def simulate_real_human_port(items, ek, cal_dates, cal_pos, max_slots=3, max_new_per_day=2):
    """真实人类 3 仓账户仿真：每天最多新开 max_new_per_day 只防同日踩踏，严格先卖后买"""
    by_buy = defaultdict(list)
    n_cal = len(cal_dates)
    for it in items:
        res = it["ex"].get(ek)
        if res is None:
            continue
        bd = it["d1"]
        if bd in cal_pos:
            by_buy[bd].append((float(it.get("sc", 0.0)), float(res[0]), int(res[1])))

    slot_w = 1.0 / max_slots
    active = []
    eq = peak = 1.0
    max_dd = 0.0
    yr_s, yr_e = {}, {}
    trades = wins = active_days = 0
    sum_r = 0.0
    hds = []
    cur_l_streak = max_l_streak = 0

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
                        cur_l_streak = 0
                    else:
                        cur_l_streak += 1
                        if cur_l_streak > max_l_streak:
                            max_l_streak = cur_l_streak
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
            can_open = min(max_slots - len(active), max_new_per_day)
            bi = cal_pos[d]
            for _, rv, hd in cands[:can_open]:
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
        "max_ls": max_l_streak,
    }


def _is_zt_day(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _real_net(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - REAL_COST_PCT, 2)


def _sim_12_real_exits(O, H, L, C, ma5_a, bbi_a, vwh_a, ush_a, vr5_a, dates, sh_info, z1k_info, buy_idx, buy_px):
    """
    真实人类可执行 12 套退出引擎（零理想撮合！）：
    - 盘中挂单止盈必须被 H[j] >= tp * (1 + 0.30%) 有效击穿才算排上队卖出！
    - 盘中硬止损按 stop * (1 - 0.30%) 恶化成交！
    - 09:25 竞价逃生/止盈按 O[j] 真实成交！
    - 14:50 尾盘风吹草动逃生按 C[j] 真实成交！
    - 双边实扣 0.35% 综合滑点与税费！
    """
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return {}

    def _safe(arr, idx, fb):
        v = float(arr[idx])
        return fb if (math.isnan(v) or v <= 0) else v

    def _run_esc(
        hard_stop_pct, tp_pct, auc_tp_pct=None,
        use_auc_weak=False, use_vwap=False, use_stall=False, use_mkt=False, use_time=False,
        t1_buf_5=False, dragon_mode=False, auc_half_drg=False,
    ):
        base_s = buy_px * (1.0 - hard_stop_pct / 100.0)
        nuke_s = buy_px * 0.950
        t1c_s = buy_px * 0.965
        tp_px = buy_px * (1.0 + tp_pct / 100.0)
        tp_fill_need = tp_px * (1.0 + LIMIT_PENETRATE)  # 必须有效越过0.3%才算挂单成交！
        auc_tp_px = buy_px * (1.0 + auc_tp_pct / 100.0) if auc_tp_pct is not None else None
        be_px = buy_px * 1.004

        half_r = None
        riding = False
        max_d = 10 if (dragon_mode or auc_half_drg) else 2
        last_j = min(buy_idx + max_d, n - 1)

        j = buy_idx + 1
        while j <= last_j:
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            prev_c = float(C[j - 1])
            hd = j - buy_idx
            is_zt_open = _is_zt_day(oj, hj, prev_c)
            is_zt_close = _is_zt_day(cj, hj, prev_c)
            dj = dates[j]
            sh_j = sh_info.get(dj) or {"open_pct": 0.0, "pct": 0.0}
            z_j = z1k_info.get(dj) or {"pct": 0.0}
            cur_s = be_px if (half_r is not None) else (nuke_s if (t1_buf_5 and hd == 1) else base_s)

            # ① 09:25 集合竞价：跳空破硬损直接竞价走
            if oj <= cur_s:
                rem = _real_net(oj, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]

            # ② 09:25 集合竞价：风吹草动之「竞价弱势早逃」（T+1低开<=-1.5%且明显弱于大盘，直接开盘跑！）
            if use_auc_weak and hd == 1 and half_r is None:
                op_from_buy = (oj / buy_px - 1.0) * 100.0
                op_from_prev = (oj / prev_c - 1.0) * 100.0 if prev_c > 0 else 0.0
                if op_from_buy <= -1.5 and (op_from_prev - float(sh_j["open_pct"])) <= -1.2:
                    return [_real_net(oj, buy_px), hd]

            # ③ 09:25 集合竞价：高开符合预期直接跑（或卖半锁利）
            if auc_tp_px is not None and hd == 1 and oj >= auc_tp_px and (not is_zt_open):
                if auc_half_drg:
                    if half_r is None:
                        half_r = _real_net(oj, buy_px)
                        cur_s = be_px
                else:
                    return [_real_net(oj, buy_px), hd]

            # ④ 盘中：先按保守原则判硬止损（加0.3%滑点恶化），再判挂单止盈（须有效击穿+0.3%）
            if oj >= tp_px and (not dragon_mode) and (not auc_half_drg) and (not is_zt_open):
                return [_real_net(oj, buy_px), hd]
            if lj <= cur_s:
                fill_s = cur_s * (1.0 - STOP_SLIP)
                rem = _real_net(fill_s, buy_px)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            if hj >= tp_fill_need:
                if dragon_mode or auc_half_drg:
                    if half_r is None:
                        half_r = _real_net(tp_px, buy_px)
                else:
                    return [_real_net(tp_px, buy_px), hd]

            # ⑤ 14:50 尾盘（真实人类100%零滑点可执行！）：多维风吹草动主动早逃判断
            if not is_zt_close:
                vwh_j = bool(vwh_a[j])
                ush_j = float(ush_a[j]) if not math.isnan(ush_a[j]) else 0.2
                vr5_j = float(vr5_a[j]) if not math.isnan(vr5_a[j]) else 1.0
                pnl_c = (cj / buy_px - 1.0) * 100.0
                hi_p = (hj / buy_px - 1.0) * 100.0

                if t1_buf_5 and hd == 1 and half_r is None:
                    bbij = _safe(bbi_a, j, buy_px)
                    if cj <= t1c_s and cj < bbij:
                        return [_real_net(cj, buy_px), hd]

                # 仅在尚未进入大牛骑龙态时，执行 T+1 风吹草动早逃
                if hd == 1 and (not riding):
                    esc_hit = False
                    if use_vwap and (not vwh_j) and pnl_c < -0.2:
                        esc_hit = True
                    if use_stall and ((ush_j >= 0.42 and vr5_j >= 1.5 and cj <= oj * 1.01) or (vr5_j >= 2.2 and cj < oj and pnl_c < 1.5)):
                        esc_hit = True
                    if use_mkt and (float(sh_j["pct"]) <= -1.0 or float(z_j["pct"]) <= -1.5) and pnl_c < 0.0:
                        esc_hit = True
                    if use_time and hi_p < 1.2 and pnl_c < 0.0:
                        esc_hit = True
                    if esc_hit:
                        rem = _real_net(cj, buy_px)
                        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]

            # ⑥ 龙头留仓 vs 2日清仓裁决
            m5j = _safe(ma5_a, j, 0.0)
            if dragon_mode or auc_half_drg:
                if hd <= 2:
                    if is_zt_close or ((cj / buy_px - 1.0) * 100.0 >= 5.0 and (m5j <= 0 or cj >= m5j)):
                        riding = True
                    if hd == 2 and (not riding):
                        rem = _real_net(cj, buy_px)
                        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
                else:
                    if ((m5j > 0 and cj < m5j) and (not is_zt_close)) or j == last_j:
                        rem = _real_net(cj, buy_px)
                        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            else:
                if j == last_j:
                    if is_zt_close and j + 1 < n and hd < 4:
                        last_j = min(last_j + 1, n - 1)
                    else:
                        return [_real_net(cj, buy_px), hd]
            j += 1

        rem = _real_net(float(C[last_j]), buy_px)
        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, last_j - buy_idx]

    out = {}
    out["E01_TIGHT_20"] = _run_esc(2.0, 3.0, auc_tp_pct=2.0)
    out["E02_TIGHT_25"] = _run_esc(2.5, 3.5, auc_tp_pct=2.0)
    out["E03_AUC_WEAK_ESC"] = _run_esc(2.8, 3.5, use_auc_weak=True)
    out["E04_VWAP_ESC"] = _run_esc(2.8, 3.5, use_vwap=True)
    out["E05_STALL_ESC"] = _run_esc(2.8, 3.5, use_stall=True)
    out["E06_MKT_ESC"] = _run_esc(2.8, 3.5, use_mkt=True)
    out["E07_TIME_ESC"] = _run_esc(2.8, 3.5, use_time=True)
    out["E08_MULTI_ESC_B3"] = _run_esc(2.5, 3.0, auc_tp_pct=2.0, use_auc_weak=True, use_vwap=True, use_stall=True, use_mkt=True, use_time=True)
    out["E09_MULTI_ESC_DRG"] = _run_esc(2.5, 4.5, use_auc_weak=True, use_vwap=True, use_stall=True, use_mkt=True, use_time=True, dragon_mode=True)
    out["E10_AUC2_DRG_ESC"] = _run_esc(2.5, 3.5, auc_tp_pct=2.0, use_auc_weak=True, use_vwap=True, use_stall=True, use_mkt=True, auc_half_drg=True)
    out["E11_REF_OLD_30"] = _run_esc(3.0, 4.5)
    out["E12_REF_OLD_50"] = _run_esc(3.0, 4.5, t1_buf_5=True)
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
    print(f"🚀 V30.2 真实人类实盘仿真 分片 {shard_idx}/{shard_total} 启动 | 非亏损主板股={len(shard_qs)}", flush=True)

    pick_kw_flags = (True, True, False, False)
    pools_data = {tk: [] for tk, _ in ELITE_16_SPECS}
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
        pos250_a, gain60_a, vwh_a, ush_a = s["pos_250"], s["gain60"], s["vwap_hold"], s["upper_shd"]
        lights_a, udv10_a = s["lights"], s["udv10_fast"]
        v5_a, v20_a = v98.ma(V, 5), v98.ma(V, 20)
        amt20_w = pd.Series(A).rolling(20, min_periods=20).mean().to_numpy() / 10000.0

        loc_pools = {tk: [] for tk, _ in ELITE_16_SPECS}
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
            is_zt_i = bool(zt_a[i])
            win_i = float(win_a[i])
            scr_i = float(scr_a[i])
            ov05_i = float(ov05_a[i])
            ov212_i = float(ov212_a[i])
            udv_i = float(udv10_a[i]) if not math.isnan(udv10_a[i]) else 1.0
            m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else ci
            ln_i = int(lights_a[i])

            up_px = float(upk_a[i]) if not math.isnan(upk_a[i]) else ci * 1.12
            res_px = min(up_px if up_px > ci * 1.015 else ci * 1.12, m60_i if m60_i > ci * 1.015 else ci * 1.12, ci * 1.12)
            dist_res_pct = (res_px / ci - 1.0) * 100.0

            # 真实人类成交价函数：
            # 1) 竞价直买：O[i+1] * (1 + 0.10%滑点)
            # 2) 挂单低吸：必须 L[i+1] <= limit * (1 - 0.30%) 有效击穿才算成交！
            sim_cache = {}
            def _real_buy_open():
                return round(oi1 * (1.0 + BUY_SLIP), 2)

            def _real_buy_limit(lim_ratio):
                lim_p = round(ci * lim_ratio, 2)
                if oi1 <= lim_p:
                    return round(oi1 * (1.0 + BUY_SLIP), 2)
                if li1 <= lim_p * (1.0 - LIMIT_PENETRATE):
                    return lim_p
                return 0.0

            def _add(tk, bp, sc_v):
                if bp <= 0:
                    return
                bpk = round(bp, 2)
                if bpk not in sim_cache:
                    sim_cache[bpk] = _sim_12_real_exits(
                        O, H, L, C, ma5_a, bbi_a, vwh_a, ush_a, vr5_a, dates, sh_info, z1k_info, i + 1, bpk
                    )
                ex_d = sim_cache[bpk]
                if ex_d:
                    loc_pools[tk].append({"d0": d0, "d1": d1, "sc": round(float(sc_v), 1), "ex": ex_d})

            # 计算圣杯底分（供 S3 与跨血统共振复用）
            s3_pre = 0
            ret5 = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
            ret10 = (ci / float(C[i - 10]) - 1.0) * 100.0 if C[i - 10] > 0 else 0.0
            if (not is_zt_i) and p250_i <= 55.0 and g60_i <= 20.0:
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                rr_i = dist_res_pct / 4.5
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
                d3_s = (12 + (4 if (p250_i <= 35 and ov212_i <= 10 and rr_i >= 2.0 and win_i <= 65) else (2 if (ov212_i <= 10 and win_i <= 65) else 0)) + (4 if (udv_i >= 1.10 and not is_vr_dbl and not stall) else (1 if not stall else 0)) + (4 if (ln_i <= 4 and -5.0 <= rs_ex <= 6.0) else (2 if ln_i < 6 else 0))) if (b0 and b1) else (4 + (2 if (ln_i < 6 and not stall) else 0) if (b0 or b1) else 0)
                s3_pre = min(85, d1_s + d2_s + d3_s + ((0 if stall else 6) + 6))
                if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                    s3_pre = min(s3_pre, 50)

            # ======== 1) 四核精锐提纯家族 (T01 ~ T06 & T15) ========
            rk_hit = False
            rk_pool = ""
            rk_sc = 0.0
            if (not is_zt_i) and any_ma20 and (mv <= 500.0) and (win_i <= 78.0):
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=False, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                    rk_hit = True
                    rk_pool = rk["pool"]
                    rk_sc = float(rk.get("v156_score") or rk["score"])

            if rk_hit and rk_pool != "ORTHO_QI" and (0.9 <= vr5_i <= 3.0) and vh_i and (ush_i < 0.38):
                bp_s1 = _real_buy_open() if (-3.5 <= op_pct <= 1.0) else (_real_buy_limit(0.988) if (1.0 < op_pct <= 1.5) else 0.0)
                if bp_s1 > 0:
                    if both_ma20 and wd1 != 4:
                        _add("T01_S1A_BASE", bp_s1, rk_sc)
                        if ov05_i <= 10.0 and dist_res_pct >= 5.0:
                            _add("T02_S1A_LIGHT_OV", bp_s1, rk_sc + 5.0)
                        if p250_i <= 40.0 and (2.0 <= tn_i <= 7.0):
                            _add("T03_S1A_LOW_POS", bp_s1, rk_sc + 5.0)
                        if (-2.5 <= op_pct <= 0.8) and (rel_sh >= -0.8):
                            _add("T04_S1A_AUC_OK", _real_buy_open(), rk_sc + 8.0)
                        if (1.1 <= vr5_i <= 2.2) and (ov05_i <= 12.0) and (-2.5 <= op_pct <= 0.8) and (rel_sh >= -1.0):
                            _add("T05_S1A_ULTRA", _real_buy_open(), rk_sc + 12.0)
                    if (0.9 <= vr5_i <= 2.6) and (-2.5 <= op_pct <= 0.8) and (rel_sh >= -0.8):
                        _add("T06_S1A_HIGHFREQ", _real_buy_open(), rk_sc)

            # T15 跨血统双核共振（四核/正交启 + 圣杯>=72 + 轻压 + 09:25确定性）
            if rk_hit and both_ma20 and s3_pre >= 72 and ov05_i <= 10.0 and (-2.8 <= op_pct <= 0.5) and (rel_sh >= -1.0) and vh_i:
                _add("T15_CROSS_S1_S3", _real_buy_open(), rk_sc + s3_pre * 0.3)

            # ======== 2) 超短圣杯提纯家族 (T07 ~ T10) ========
            if (80 <= s3_pre <= 83) and both_ma20 and (20.0 <= mv <= 500.0) and (sh_op <= 0.4) and (-3.5 <= op_pct <= 0.0):
                bp_s3 = _real_buy_open() if op_pct <= -0.5 else _real_buy_limit(0.985)
                if bp_s3 > 0:
                    _add("T07_S3_BASE", bp_s3, s3_pre)
                    if (-2.5 <= op_pct <= -0.8) and (-1.2 <= rel_sh <= 0.6):
                        _add("T08_S3_DIAMOND", _real_buy_open(), s3_pre + 10.0)
                    is_stable = (ret5 > -6.0 and ret10 > -10.0 and ret5 <= 6.0)
                    if is_stable and p250_i <= 35.0 and tn_i >= 1.5:
                        _add("T09_S3_STABLE", bp_s3, s3_pre + 6.0)
                    if vh_i and (ci >= oi) and udv_i >= 1.15:
                        _add("T10_S3_WARM_LOW", bp_s3, s3_pre + 8.0)

            # ======== 3) 低位跳空缺口不补精纯家族 (T11 ~ T12) ========
            if (not is_zt_i) and any_ma20 and (p250_i <= 45.0) and (oi >= float(H[i - 1]) * 1.02) and (li >= float(H[i - 1]) * 0.998) and (ci >= oi) and vh_i and (ov05_i <= 10.0) and (pct_i <= 8.5) and (-2.5 <= op_pct <= 1.0):
                bp_g = _real_buy_open() if op_pct <= 0.3 else _real_buy_limit(0.992)
                if bp_g > 0:
                    _add("T11_GAP_PURE", bp_g, 82.0 + pct_i)
                    if both_ma20 and (2.5 <= tn_i <= 8.0) and (rel_sh >= -0.8):
                        _add("T12_GAP_WARM", bp_g, 88.0 + pct_i)

            # ======== 4) 首板纯锁家族 (T13 ~ T14) ========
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
                        if (85.0 <= sc2 < 93.0) and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5):
                            bp2 = _real_buy_limit(0.975)
                            if bp2 > 0:
                                _add("T13_ZT_PURE", bp2, sc2)
                    if p250_i <= 55.0 and ov60 < 12.0 and udv_i >= 1.10 and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5):
                        bp2e = _real_buy_limit(0.978)
                        if bp2e > 0:
                            _add("T14_ZT_EXPAND", bp2e, 86.0 - ov60 * 0.3)

            # ======== 5) T16 多维共振顶顶好打分原型（不靠单一旧标签，纯客观多因子叠加） ========
            if (not is_zt_i) and both_ma20 and wd1 != 4 and (p250_i <= 45.0) and (ov05_i <= 8.0) and (3 <= ln_i <= 4) and (udv_i >= 1.20) and (1.2 <= vr5_i <= 2.3) and (2.0 <= pct_i <= 6.5) and vh_i and (ush_i < 0.25) and (win_i <= 68.0) and (-2.5 <= op_pct <= 0.8) and (rel_sh >= -0.8):
                _add("T16_CROSS_4IN1", _real_buy_open(), 90.0 - ov05_i + udv_i * 3.0)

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
                for tk in lps:
                    pools_data[tk].extend(lps[tk])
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
    print(f"✅ V30.2 分片 {shard_idx}/{shard_total} 完成({time.time()-t0:.1f}s) | 股={stocks_ok} | K线={bars_total:,}", flush=True)


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到分片：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = total_bars = 0
    year_cov = defaultdict(int)
    cal_set = set()
    pools = {tk: [] for tk, _ in ELITE_16_SPECS}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            cal_set.update(obj.get("cal_dates") or [])
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for tk, arr in (obj.get("pools") or {}).items():
                if tk in pools and isinstance(arr, list):
                    pools[tk].extend(arr)
        except Exception:
            pass

    cal_dates = sorted(d for d in cal_set if d >= START_DATE)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = [
        "=" * 144,
        "V30.2 真实人类实盘仿真「拒绝理想价(扣0.35%+有效击穿0.3%+止损恶化0.3%) × 风吹草动早逃 × 顶顶好精益提纯」终极战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 非亏损有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根",
        f"逐年覆盖：{yr_cov_str}",
        "=" * 144,
    ]
    summ = rep[:4]

    # ---------- 模块一：在四大代表池上，12 套「风吹草动就跑」退出纪律正面对决 ----------
    rep.append("\n" + "#" * 144)
    rep.append("🌬️ 模块一 · 12 套「风吹草动就跑」主动逃生纪律大PK（对比机械-3%与死扛-5%核线 · 全真实滑点撮合）")
    rep.append("#" * 144)
    summ.append("\n【一、12 套风吹草动早逃纪律在核心池上的真实对比】")

    for test_pk, test_lbl in [
        ("T01_S1A_BASE", "🏆 四核精锐基准池"),
        ("T06_S1A_HIGHFREQ", "🏆 四核扩频稳健池"),
        ("T07_S3_BASE", "🔥 超短圣杯基准池"),
        ("T16_CROSS_4IN1", "🔥 多维共振顶顶好池"),
    ]:
        items = pools[test_pk]
        rep.append(f"\n▶ {test_lbl}（{test_pk} | 真实可成交={len(items)}笔 / 年均{len(items)/6.0:.0f}笔）")
        rep.append(
            f"  {'退出纪律':<18} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'PF':>5} | {'深亏':>5} | "
            f"{'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'均持':>4} | {'3仓复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | {'最大连亏':>6} | 规则"
        )
        rep.append("  " + "-" * 138)
        if not items:
            continue
        scored_e = []
        for ek, edesc in EXIT_12_SPECS:
            rets = [float(x["ex"][ek][0]) for x in items if ek in x["ex"]]
            st = calc_stats(rets)
            tr_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and x["d1"] <= TRAIN_END_DATE]
            oo_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and x["d1"] >= OOS_START_DATE]
            br_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and BEAR_START <= x["d1"] <= BEAR_END]
            tr_a = round(sum(tr_r) / len(tr_r), 2) if tr_r else 0.0
            oo_a = round(sum(oo_r) / len(oo_r), 2) if oo_r else 0.0
            br_a = round(sum(br_r) / len(br_r), 2) if br_r else 0.0
            sim = simulate_real_human_port(items, ek, cal_dates, cal_pos, max_slots=3, max_new_per_day=2)
            rep.append(
                f"  {ek:<18} | {st['win']:>4.1f}% | {st['wlo']:>4.1f}% | {st['avg']:>+5.2f}% | {st['pf']:>5.2f} | {st['deep']:>4.1f}% | "
                f"{tr_a:>+5.2f}% | {oo_a:>+5.2f}% | {br_a:>+5.2f}% | {sim['avg_hd']:>4.1f} | "
                f"{sim['tot']:>+7.1f}% | {sim['dd']:>+5.1f}% | {sim['calmar']:>5.2f} | {sim['pos_yrs']:>4} | {sim['max_ls']:>6} | {edesc}"
            )
            scored_e.append((sim["calmar"], st["win"], ek, st, sim))
        scored_e.sort(reverse=True)
        summ.append(f"  {test_lbl}({len(items)}笔) 前2名：")
        for _, _, ek, st, sim in scored_e[:2]:
            summ.append(f"    · {ek:<18} | 胜{st['win']}% / 均{st['avg']:+.2f}% / PF{st['pf']} / 深亏{st['deep']}% | 3仓{sim['tot']:+.1f}% / 回撤{sim['dd']:+.1f}% / 卡玛{sim['calmar']} / 正年{sim['pos_yrs']}")

    # ---------- 模块二：16 套「顶顶好」选股模型真实人类总榜（双视角：E08风吹草动吃一口 vs E09风吹草动骑龙） ----------
    rep.append("\n" + "#" * 144)
    rep.append("👑 模块二 · 16 套「顶顶好」高确定性选股模型 6 年真实人类裸考总榜（宁缺毋滥 · 拒绝空中楼阁）")
    rep.append("#" * 144)
    rep.append(
        f"{'模型代码':<17} | {'6年笔':>5} | {'年均':>4} | {'E08吃口胜':>7} | {'E08均盈':>7} | {'E08PF':>5} | "
        f"{'E09骑龙胜':>7} | {'E09均盈':>7} | {'E09PF':>5} | {'熊均':>6} | {'最优3仓':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | {'说明'}"
    )
    rep.append("-" * 144)
    summ.append("\n【二、16 套顶顶好选股模型 Top 8（真实人类口径）】")

    ranked_16 = []
    for tk, tdesc in ELITE_16_SPECS:
        items = pools[tk]
        r8 = [float(x["ex"]["E08_MULTI_ESC_B3"][0]) for x in items if "E08_MULTI_ESC_B3" in x["ex"]]
        r9 = [float(x["ex"]["E09_MULTI_ESC_DRG"][0]) for x in items if "E09_MULTI_ESC_DRG" in x["ex"]]
        r10 = [float(x["ex"]["E10_AUC2_DRG_ESC"][0]) for x in items if "E10_AUC2_DRG_ESC" in x["ex"]]
        st8, st9 = calc_stats(r8), calc_stats(r9)
        br9 = [float(x["ex"]["E09_MULTI_ESC_DRG"][0]) for x in items if "E09_MULTI_ESC_DRG" in x["ex"] and BEAR_START <= x["d1"] <= BEAR_END]
        br_a = round(sum(br9) / len(br9), 2) if br9 else 0.0
        sim8 = simulate_real_human_port(items, "E08_MULTI_ESC_B3", cal_dates, cal_pos) if items else {"tot": 0, "dd": 0, "calmar": 0, "pos_yrs": "0/6", "win": 0, "avg": 0, "trades": 0, "avg_hd": 0, "util_pct": 0, "max_ls": 0}
        sim9 = simulate_real_human_port(items, "E09_MULTI_ESC_DRG", cal_dates, cal_pos) if items else sim8
        sim10 = simulate_real_human_port(items, "E10_AUC2_DRG_ESC", cal_dates, cal_pos) if items else sim8
        best_ek, best_sim = max([("E08_MULTI_ESC_B3", sim8), ("E09_MULTI_ESC_DRG", sim9), ("E10_AUC2_DRG_ESC", sim10)], key=lambda z: z[1]["calmar"])
        rep.append(
            f"{tk:<17} | {len(items):>5,} | {len(items)/6.0:>4.0f} | {st8['win']:>6.1f}% | {st8['avg']:>+6.2f}% | {st8['pf']:>5.2f} | "
            f"{st9['win']:>6.1f}% | {st9['avg']:>+6.2f}% | {st9['pf']:>5.2f} | {br_a:>+5.2f}% | "
            f"{best_sim['tot']:>+7.1f}% | {best_sim['dd']:>+5.1f}% | {best_sim['calmar']:>5.2f} | {best_sim['pos_yrs']:>4} | {tdesc}"
        )
        ranked_16.append((best_sim["calmar"], max(st8["win"], st9["win"]), tk, best_ek, st8, st9, best_sim, tdesc))

    ranked_16.sort(key=lambda z: (1 if z[6]["tot"] > 0 and z[4]["n"] >= 25 else 0, z[0], z[1]), reverse=True)
    for rk_i, (_, _, tk, bek, st8, st9, bsim, tdesc) in enumerate(ranked_16[:8], 1):
        summ.append(
            f"  #{rk_i} {tk:<16} | n={st8['n']:>4}(年均{st8['n']/6:.0f}) | 吃口胜{st8['win']}%/PF{st8['pf']} | 骑龙胜{st9['win']}%/PF{st9['pf']} | "
            f"3仓({bek[:3]}){bsim['tot']:+.1f}%/回撤{bsim['dd']:+.1f}%/卡玛{bsim['calmar']}/正年{bsim['pos_yrs']}"
        )

    # ---------- 模块三：真实人类「顶顶好精锐联军」3 仓联合账户仿真 ----------
    rep.append("\n" + "#" * 144)
    rep.append("💰 模块三 · 真实人类 3 仓实盘账户仿真（单日最多开2仓防踩踏 · 实扣0.35% · 有效击穿才算成交）")
    rep.append("#" * 144)
    summ.append("\n【三、真实人类 3 仓实盘联合账户 6 年成绩单】")

    port_combos = [
        ("R1_ELITE_MULTI_ESC", "🏆顶顶好精锐联军(四核双纯+圣杯钻石核+多维4合1+首板纯锁) × 多维风吹草动骑龙(E09)",
         {"T05_S1A_ULTRA": ("E09_MULTI_ESC_DRG", 30.0), "T13_ZT_PURE": ("E09_MULTI_ESC_DRG", 35.0), "T16_CROSS_4IN1": ("E09_MULTI_ESC_DRG", 25.0), "T08_S3_DIAMOND": ("E08_MULTI_ESC_B3", 15.0)}),
        ("R2_ELITE_AUC2_DRG",  "👑顶顶好精锐联军 × 竞价+2%卖半锁利+龙头留仓+风吹草动早逃(E10)",
         {"T05_S1A_ULTRA": ("E10_AUC2_DRG_ESC", 30.0), "T13_ZT_PURE": ("E10_AUC2_DRG_ESC", 35.0), "T16_CROSS_4IN1": ("E10_AUC2_DRG_ESC", 25.0), "T08_S3_DIAMOND": ("E08_MULTI_ESC_B3", 15.0)}),
        ("R3_BALANCED_ALL",    "⚡高出票稳健联军(四核扩频+圣杯企稳+低位跳空双指数+首板纯锁) × 风吹草动多维联防",
         {"T06_S1A_HIGHFREQ": ("E09_MULTI_ESC_DRG", 25.0), "T13_ZT_PURE": ("E09_MULTI_ESC_DRG", 35.0), "T12_GAP_WARM": ("E08_MULTI_ESC_B3", 20.0), "T09_S3_STABLE": ("E08_MULTI_ESC_B3", 10.0)}),
        ("R4_PURE_BITE30",     "🍬极致心不黑全员吃一口+3%+多维风吹草动(E08)：四核基准+圣杯钻石核+多维4合1+首板",
         {"T01_S1A_BASE": ("E08_MULTI_ESC_B3", 25.0), "T13_ZT_PURE": ("E08_MULTI_ESC_B3", 35.0), "T16_CROSS_4IN1": ("E08_MULTI_ESC_B3", 25.0), "T08_S3_DIAMOND": ("E08_MULTI_ESC_B3", 15.0)}),
        ("R5_OLD_CTRL_30",     "【对照】老四核+老圣杯 × 老机械-3%止损+4.5%快刀(E11 · 无风吹草动早逃)",
         {"T01_S1A_BASE": ("E11_REF_OLD_30", 25.0), "T07_S3_BASE": ("E11_REF_OLD_30", 10.0)}),
    ]

    for cid, cdesc, cfg in port_combos:
        merged = []
        for tk, (ek, boost) in cfg.items():
            for it in pools[tk]:
                if ek in it["ex"]:
                    merged.append({"d1": it["d1"], "sc": it["sc"] + boost, "ex": {"c": it["ex"][ek]}})
        sim = simulate_real_human_port(merged, "c", cal_dates, cal_pos, max_slots=3, max_new_per_day=2)
        ln = (
            f"  {cid:<19} | 成交{sim['trades']:>4}笔(年均{sim['trades']/6:>3.0f}笔) | 胜率{sim['win']:>4.1f}% | 均盈{sim['avg']:>+5.2f}% | "
            f"均持{sim['avg_hd']:>3.1f}天 | 6年复利{sim['tot']:>+7.1f}% | 回撤{sim['dd']:>+5.1f}% | 卡玛{sim['calmar']:>5.2f} | "
            f"正年{sim['pos_yrs']} | 最大连亏{sim['max_ls']} | 逐年={sim['yr_rets']}\n    └─ {cdesc}"
        )
        rep.append(ln)
        summ.append(ln)

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V30.2 真实人类实盘仿真战报已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V30.2 真实人类实盘仿真 × 风吹草动早逃 × 顶顶好提纯实验室")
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