#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V30.3 真金白银实盘仿真「精准真实摩擦(0.25%) × 大样本高代表性提频(400~1200笔) × 吃一口/龙头留仓」终极实验室
================================================================================
【29人委员会联合定案 · 彻底解决“样本太少没代表性”与“V30.2重复扣3层滑点”两大痛点】
1) 校准至 A 股主板 10万~50万 账户 100% 真实摩擦（绝不造假，也绝不重复扣 0.75% 惩罚）：
   - 显性税费：卖出印花税 0.05% + 双向佣金 0.04% + 过户费 0.002% ≈ 0.10%
   - 真实冲击滑点：买单 +0.08% / 卖单 -0.08%（合计双边实扣 0.26%）；盘中止损额外恶化 -0.15%（合计 0.33%）
   - 真实挂单排队：盘中挂单买/止盈必须被真实高低价有效击穿 0.10%（1~2跳）才算成交
   - 流动性与跌停锁死：剔除日均成交 < 5000万 的冷清股；买入日一字涨停买不进跳过；卖出日一字跌停卖不出顺延至开板日！
2) 攻克“笔数太少没代表性”痛点（目标 6 年 400~1,200 笔，年均 70~200 笔，每周稳出 1.5~4 只顶顶好）：
   - 保留已验证的「3~4灯低位启动」灵魂，对过死的单一子阈值（如 pct>=4% / scr<=15 / 必须2图同时启）做 6 档外科手术式松绑提频
   - 对超短圣杯加入「每日截面前1/前2名择优」，彻底消灭同日集群踩踏
   - 增加「盘中回踩低吸」「启动后1~2日缩量回踩」两种不拘泥集合竞价的真人从容买点
3) 同台对比 6 套真金白银退出纪律（吃一口+3% / 竞价+2%跑 / 风吹草动早逃 / +3.5%卖半骑龙 / 防假摔骑龙）
   及「2仓(50%/仓) vs 3仓(33%/仓)」干净多元组合 6 年真实复利、最大回撤、卡玛比、Wilson 95% 胜率下界！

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

# 100% 贴合 A 股主板 10万~50万 真实账户摩擦（不美化、不重复扣）
EXPLICIT_FEE_PCT = 0.10   # 印花税0.05% + 双向佣金0.04% + 过户费0.01%
NORMAL_SLIP = 0.0008      # 买/卖各 0.08% 盘口滑点（正常双边总成本 = 0.26%）
STOP_EXTRA_SLIP = 0.0015  # 盘中止损触发额外恶化 0.15%（止损单双边总成本 = 0.33%）
TICK_PENETRATE = 0.0010   # 挂单买/卖须被盘中高低价有效击穿 0.10% (约1~2跳) 才算真成交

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

MODEL_12_SPECS = [
    ("M01_S1A_ORIG",   "【基准】现行四核精锐原版(3~4灯+2图启+量1.2~2x+双指数+避周五)"),
    ("M02_S1A_PCT25",  "🏆四核提频A·放宽中阳(3~4灯+2图启/正交+pct2.5~8.5%+scr<=18+站均价+双指数)"),
    ("M03_S1A_BROAD",  "🏆四核提频B·低位轻压宽网(3~4灯+pct2.5~8.5%+pos<=55%+scr<=20+ov<=16%+量1.1~2.4x+站均价)"),
    ("M04_UP_LIGHT",   "🏆升灯低位点火(昨<=3灯→今3~5升灯+pos<=55%+ov<=16%+pct2.5~8.5%+量1.1~2.4x+站均价)"),
    ("M05_1CHART_QI",  "🏆单图强启提频(任1图[启]+3~4灯+scr<=18+ov05<=12%+量1.1~2.4x+pct2.5~8%+站均价)"),
    ("M06_S1A_NOFRI",  "🏆四核提频A放宽大盘(M02改单指数MA20+放开周五，测高出票边界)"),
    ("M07_S3_TOP1",    "🔥超短圣杯(80~83分)·每日严选最强Top1(彻底消除同日踩踏)"),
    ("M08_S3_DIAMOND", "🔥超短圣杯·钻石低开(-2.8%~-0.5%+同步大盘)+每日限Top2"),
    ("M09_GAP_ELITE",  "🚀低位跳空缺口不补·轻压版(pos<=50%+跳空>=1.8%不补昨高+ov05<=12%+双指数)"),
    ("M10_ZT_DIVE",    "🔷低位首板分歧深吸(pos<=70%+首板换3~12%+次日盘中击穿-2.2%才买)"),
    ("M11_DIP_BUY",    "⏰不拘泥竞价A·四核次日盘中回踩-1.2%从容买(盘中回踩承接买，不抢竞价)"),
    ("M12_PB_2D_BUY",  "⏰不拘泥竞价B·启动阳后1~2日缩量回踩中轴不破5日线低吸(看清再买)"),
]

EXIT_6_SPECS = [
    ("X1_BITE30_2D",  "🍬心不黑吃一口+3.0% · 2日内冲+3.0%全卖 / -2.8%损 / 满2日清"),
    ("X2_AUC20_B35",  "⚡竞价高开>=+2%直接跑 / 盘中冲+3.5%全卖 / -2.8%损 / 2日清"),
    ("X3_ESC_B35",    "🌬️风吹草动早逃(竞价弱逃+破均价浮亏14:50逃+大盘跌1%逃) + -2.8%损 + 吃+3.5%"),
    ("X4_QUICK45_2D", "🔪经典2日+4.5%快刀(-3.0%硬损 / 满2日清 / 涨停留)"),
    ("X5_HALF35_DRG", "👑吃一口+3.5%卖半保本 + 涨停/大阳>=5%留仓顺5日线骑龙(普通票2日清)"),
    ("X6_T1BUF_DRG",  "🛡️T+1防假摔(-5%核/收-3.5%破BBI清) + +4.5%卖半顺5日线骑龙(普通票2日清)"),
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


def simulate_port(items, ek, cal_dates, cal_pos, max_slots=3, max_new_per_day=2):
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
    cur_ls = max_ls = 0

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
                        cur_ls = 0
                    else:
                        cur_ls += 1
                        if cur_ls > max_ls:
                            max_ls = cur_ls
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
        "wlo": round(wilson_lower_95(wins, trades), 1) if trades > 0 else 0.0,
        "avg": round(sum_r / trades, 2) if trades > 0 else 0.0,
        "avg_hd": round(sum(hds) / len(hds), 1) if hds else 0.0,
        "tot": tot,
        "dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_yrs": f"{pos_y}/{len(yr_rets)}",
        "yr_rets": yr_rets,
        "util_pct": round(active_days / max(len(cal_dates), 1) * 100.0, 1),
        "max_ls": max_ls,
    }


def _is_zt(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _is_flat_dt(o_j, h_j, l_j, prev_c):
    dt_p = round(prev_c * 0.90, 2)
    return bool(prev_c > 0 and o_j <= dt_p + 0.005 and abs(h_j - l_j) <= max(0.01, o_j * 0.001))


def _net(exit_px, buy_px, is_stop=False, is_limit_tp=False):
    # 挂单止盈本身零卖滑点，仅扣显性税费0.10%（买滑点已在 buy_px 中计入）
    # 市价/尾盘卖扣 NORMAL_SLIP(0.08%)；盘中止损再扣 STOP_EXTRA_SLIP(0.15%)
    eff_exit = exit_px if is_limit_tp else (exit_px * (1.0 - NORMAL_SLIP - (STOP_EXTRA_SLIP if is_stop else 0.0)))
    return round((eff_exit / buy_px - 1.0) * 100.0 - EXPLICIT_FEE_PCT, 2)


def _sim_6_real_exits(O, H, L, C, ma5_a, bbi_a, vwh_a, dates, sh_info, z1k_info, buy_idx, buy_px):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return {}

    def _safe(arr, idx, fb):
        v = float(arr[idx])
        return fb if (math.isnan(v) or v <= 0) else v

    def _run(stop_pct, tp_pct, auc_tp=None, use_esc=False, dragon=False, t1_buf=False):
        base_s = buy_px * (1.0 - stop_pct / 100.0)
        nuke_s = buy_px * 0.950
        t1c_s = buy_px * 0.965
        tp_px = buy_px * (1.0 + tp_pct / 100.0)
        tp_need = tp_px * (1.0 + TICK_PENETRATE)
        auc_px = buy_px * (1.0 + auc_tp / 100.0) if auc_tp is not None else None
        be_px = buy_px * 1.003

        half_r = None
        riding = False
        max_d = 12 if dragon else 2
        last_j = min(buy_idx + max_d, n - 1)
        j = buy_idx + 1
        while j <= last_j:
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            prev_c = float(C[j - 1])
            hd = j - buy_idx
            # 真实一字跌停卖不出！必须顺延到下一天
            if _is_flat_dt(oj, hj, lj, prev_c) and j < n - 1:
                if j == last_j:
                    last_j = min(last_j + 1, n - 1)
                j += 1
                continue

            is_zt_o = _is_zt(oj, hj, prev_c)
            is_zt_c = _is_zt(cj, hj, prev_c)
            dj = dates[j]
            sh_j = sh_info.get(dj) or {"open_pct": 0.0, "pct": 0.0}
            z_j = z1k_info.get(dj) or {"pct": 0.0}
            cur_s = be_px if (half_r is not None) else (nuke_s if (t1_buf and hd == 1) else base_s)

            if oj <= cur_s:
                rem = _net(oj, buy_px, is_stop=False)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]

            if use_esc and hd == 1 and half_r is None:
                op_b = (oj / buy_px - 1.0) * 100.0
                op_p = (oj / prev_c - 1.0) * 100.0 if prev_c > 0 else 0.0
                if op_b <= -1.5 and (op_p - float(sh_j["open_pct"])) <= -1.2:
                    return [_net(oj, buy_px, is_stop=False), hd]

            if auc_px is not None and hd == 1 and oj >= auc_px and (not is_zt_o):
                return [_net(oj, buy_px, is_stop=False), hd]

            if oj >= tp_px and (not dragon) and (not is_zt_o):
                return [_net(oj, buy_px, is_stop=False), hd]

            if lj <= cur_s:
                rem = _net(cur_s, buy_px, is_stop=True)
                return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]

            if hj >= tp_need:
                if dragon:
                    if half_r is None:
                        half_r = _net(tp_px, buy_px, is_limit_tp=True)
                else:
                    return [_net(tp_px, buy_px, is_limit_tp=True), hd]

            if t1_buf and hd == 1 and half_r is None and (not is_zt_c):
                bbij = _safe(bbi_a, j, buy_px)
                if cj <= t1c_s and cj < bbij:
                    return [_net(cj, buy_px, is_stop=False), hd]

            if use_esc and hd == 1 and (not is_zt_c) and (not riding):
                pnl_c = (cj / buy_px - 1.0) * 100.0
                vwh_j = bool(vwh_a[j])
                if ((not vwh_j) and pnl_c < -0.3) or ((float(sh_j["pct"]) <= -1.0 or float(z_j["pct"]) <= -1.5) and pnl_c < 0.0):
                    rem = _net(cj, buy_px, is_stop=False)
                    return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]

            m5j = _safe(ma5_a, j, 0.0)
            if dragon:
                if hd <= 2:
                    if is_zt_c or ((cj / buy_px - 1.0) * 100.0 >= 5.0 and (m5j <= 0 or cj >= m5j)):
                        riding = True
                    if hd == 2 and (not riding):
                        rem = _net(cj, buy_px, is_stop=False)
                        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
                else:
                    if ((m5j > 0 and cj < m5j) and (not is_zt_c)) or j == last_j:
                        rem = _net(cj, buy_px, is_stop=False)
                        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, hd]
            else:
                if j == last_j:
                    if is_zt_c and j + 1 < n and hd < 4:
                        last_j = min(last_j + 1, n - 1)
                    else:
                        return [_net(cj, buy_px, is_stop=False), hd]
            j += 1

        rem = _net(float(C[last_j]), buy_px, is_stop=False)
        return [round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem, last_j - buy_idx]

    return {
        "X1_BITE30_2D":  _run(2.8, 3.0),
        "X2_AUC20_B35":  _run(2.8, 3.5, auc_tp=2.0),
        "X3_ESC_B35":    _run(2.8, 3.5, use_esc=True),
        "X4_QUICK45_2D": _run(3.0, 4.5),
        "X5_HALF35_DRG": _run(2.8, 3.5, dragon=True),
        "X6_T1BUF_DRG":  _run(3.0, 4.5, dragon=True, t1_buf=True),
    }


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
    print(f"🚀 V30.3 真金白银提频大样本 分片 {shard_idx}/{shard_total} 启动 | 非亏损主板股={len(shard_qs)}", flush=True)

    pick_kw_flags = (True, True, False, False)
    pools_data = {mk: [] for mk, _ in MODEL_12_SPECS}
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
        # 追踪 M03 启动阳线标记，供 M12 启动后1~2日缩量回踩低吸使用
        m03_flag = np.zeros(n, dtype=bool)
        m03_mid = np.zeros(n, dtype=float)

        loc_pools = {mk: [] for mk, _ in MODEL_12_SPECS}
        loc_dates = set()

        for i in range(130, n - 3):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            loc_dates.add(d0)
            ci, oi, hi, li = float(C[i]), float(O[i]), float(H[i]), float(L[i])
            if ci < 2.2 or float(amt20_w[i]) < 5000.0:  # 真金白银流动性底线：日均成交>=5000万
                continue
            d1 = dates[i + 1]
            oi1, hi1, li1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            if oi1 <= 0 or li1 <= 0:
                continue
            if _is_zt(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001):
                continue
            if _is_flat_dt(oi1, hi1, li1, ci):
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
            m5_i = float(ma5_a[i]) if not math.isnan(ma5_a[i]) else ci
            m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else ci
            ln_i = int(lights_a[i])
            prev_ln = int(lights_a[i - 1])
            bad_fatal = bool(s["brk"][i] or s["nuke"][i] or s["mine_all"][i] or s["touch_fail"][i] or s["big_press"][i])

            sim_cache = {}
            def _buy_open():
                return round(oi1 * (1.0 + NORMAL_SLIP), 2)

            def _buy_limit(lim_ratio):
                lim_p = round(ci * lim_ratio, 2)
                if oi1 <= lim_p:
                    return round(oi1 * (1.0 + NORMAL_SLIP), 2)
                if li1 <= lim_p * (1.0 - TICK_PENETRATE):
                    return lim_p
                return 0.0

            def _add(mk, bp, sc_v):
                if bp <= 0:
                    return
                bpk = round(bp, 2)
                if bpk not in sim_cache:
                    sim_cache[bpk] = _sim_6_real_exits(
                        O, H, L, C, ma5_a, bbi_a, vwh_a, dates, sh_info, z1k_info, i + 1, bpk
                    )
                ex_d = sim_cache[bpk]
                if ex_d:
                    loc_pools[mk].append({"d0": d0, "d1": d1, "sc": round(float(sc_v), 1), "ex": ex_d})

            # ===== 1) M01 现行四核精锐原版对照 =====
            qi_c = int(bool(s["m_qi"][i])) + int(bool(s["zj_qi"][i])) + int(bool(s["rs_di_qi"][i]))
            o_qm = int(s["ortho_qi_mask"][i]) if "ortho_qi_mask" in s else 0
            if (not is_zt_i) and (not bad_fatal) and both_ma20 and wd1 != 4 and (win_i <= 78.0):
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=False, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS and rk["pool"] != "ORTHO_QI":
                    if (1.2 <= vr5_i < 2.0) and vh_i and (ush_i < 0.25):
                        bp1 = _buy_open() if (-3.5 <= op_pct <= 1.0) else (_buy_limit(0.988) if (1.0 < op_pct <= 1.5) else 0.0)
                        _add("M01_S1A_ORIG", bp1, float(rk.get("v156_score") or rk["score"]))

            # ===== 2) M02 / M03 / M04 / M05 / M06 四核核心DNA外科手术式提频 =====
            is_m03_bar = bool(
                (not is_zt_i) and (not bad_fatal) and (3 <= ln_i <= 4) and (p250_i <= 55.0) and (g60_i <= 35.0)
                and (win_i <= 75.0) and (scr_i <= 20.0) and (ov212_i <= 16.0)
                and (2.5 <= pct_i <= 8.5) and (ci > oi) and vh_i and (ush_i < 0.28)
                and (1.1 <= vr5_i <= 2.4) and (tn_i >= 2.0) and (tn_i <= 12.0)
            )
            if is_m03_bar:
                m03_flag[i] = True
                m03_mid[i] = (oi + ci) * 0.5

            bp_s1_std = _buy_open() if (-3.5 <= op_pct <= 1.0) else (_buy_limit(0.988) if (1.0 < op_pct <= 1.5) else 0.0)
            # M02: 3~4灯 + (2图启 或 正交2图启) + pct 2.5~8.5% + scr<=18 + 站均价饱满阳 + 双指数 + 避周五
            m02_core = bool(
                (not is_zt_i) and (not bad_fatal) and (3 <= ln_i <= 4) and (qi_c >= 2 or o_qm in (3, 5, 7))
                and (2.5 <= pct_i <= 8.5) and (ci > oi) and vh_i and (ush_i < 0.28)
                and (scr_i <= 18.0) and (win_i <= 78.0) and (1.1 <= vr5_i <= 2.4) and (tn_i >= 2.0)
            )
            if m02_core:
                sc_m2 = 85.0 - ov05_i * 0.6 + (4.0 if (1.2 <= vr5_i < 2.0) else 0.0) + (3.0 if ln_i > prev_ln else 0.0)
                if both_ma20 and wd1 != 4:
                    _add("M02_S1A_PCT25", bp_s1_std, sc_m2)
                if any_ma20:
                    _add("M06_S1A_NOFRI", bp_s1_std, sc_m2)

            # M03: 低位轻压宽网（不靠硬编码2图，直接提纯3~4灯核心物理DNA）
            if is_m03_bar and both_ma20 and wd1 != 4:
                sc_m3 = 82.0 - ov05_i * 0.7 - p250_i * 0.1 + udv_i * 3.0 + (4.0 if ln_i > prev_ln else 0.0)
                _add("M03_S1A_BROAD", bp_s1_std, sc_m3)
                # M11: 不拘泥竞价，次日盘中回踩-1.2%从容低吸
                if -3.5 <= op_pct <= 2.0:
                    _add("M11_DIP_BUY", _buy_limit(0.988), sc_m3)

            # M04: 升灯低位点火（昨<=3灯 -> 今3~5灯严格升灯）
            if (not is_zt_i) and (not bad_fatal) and both_ma20 and wd1 != 4 and (prev_ln <= 3) and (3 <= ln_i <= 5) and (ln_i > prev_ln) and (p250_i <= 55.0) and (ov212_i <= 16.0) and (win_i <= 75.0) and (2.5 <= pct_i <= 8.5) and (ci > oi) and vh_i and (ush_i < 0.28) and (1.1 <= vr5_i <= 2.4) and (tn_i >= 2.0):
                sc_m4 = 84.0 - ov05_i * 0.6 + (ln_i - prev_ln) * 2.5 + udv_i * 2.0
                _add("M04_UP_LIGHT", bp_s1_std, sc_m4)

            # M05: 单图强启提频（任意1图出启 + 3~4灯 + 轻压ov05<=12%）
            if (not is_zt_i) and (not bad_fatal) and both_ma20 and wd1 != 4 and (qi_c >= 1 or o_qm > 0) and (3 <= ln_i <= 4) and (scr_i <= 18.0) and (ov05_i <= 12.0) and (win_i <= 75.0) and (1.1 <= vr5_i <= 2.4) and (2.5 <= pct_i <= 8.0) and (ci > oi) and vh_i and (ush_i < 0.26) and (tn_i >= 2.0):
                sc_m5 = 83.0 - ov05_i * 0.7 + qi_c * 3.0
                _add("M05_1CHART_QI", bp_s1_std, sc_m5)

            # M12: 不拘泥竞价B · 启动阳后1~2日缩量回踩不破启动中轴且稳5日线
            if (not is_zt_i) and (not bad_fatal) and both_ma20 and (m03_flag[i - 1] or m03_flag[i - 2]):
                ref_mid = m03_mid[i - 1] if m03_flag[i - 1] else m03_mid[i - 2]
                if (-4.0 <= pct_i <= 1.2) and (vr5_i <= 1.15) and (ci >= ref_mid * 0.995) and (ci >= m5_i * 0.995) and (-3.0 <= op_pct <= 1.2):
                    _add("M12_PB_2D_BUY", _buy_open(), 80.0 - ov05_i * 0.5)

            # ===== 3) M07 / M08 超短圣杯（交由 merge 阶段做每日截面前1/前2择优） =====
            if (not is_zt_i) and both_ma20 and (20.0 <= mv <= 500.0) and p250_i <= 55.0 and g60_i <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                up_px = float(upk_a[i]) if not math.isnan(upk_a[i]) else ci * 1.12
                res_s3 = min(up_px if up_px > ci * 1.015 else ci * 1.12, m60_i if m60_i > ci * 1.015 else ci * 1.12, ci * 1.12)
                rr_i = ((res_s3 / ci - 1.0) * 100.0) / 4.5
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
                d3_s = (12 + (4 if (p250_i <= 35 and ov212_i <= 10 and rr_i >= 2.0 and win_i <= 65) else (2 if (ov212_i <= 10 and win_i <= 65) else 0)) + (4 if (udv_i >= 1.10 and not is_vr_dbl and not stall) else (1 if not stall else 0)) + (4 if (ln_i <= 4 and -5.0 <= rs_ex <= 6.0) else (2 if ln_i < 6 else 0))) if (b0 and b1) else (4 + (2 if (ln_i < 6 and not stall) else 0) if (b0 or b1) else 0)
                pre_tot = min(85, d1_s + d2_s + d3_s + ((0 if stall else 6) + 6))
                if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                    pre_tot = min(pre_tot, 50)
                if 80 <= pre_tot <= 83:
                    bp3 = _buy_open() if op_pct <= -0.5 else _buy_limit(0.985)
                    # 用 09:25 确定性 + 轻压 + 企稳 综合排序，保证每日只买前1~2只最稳标的
                    s3_rank = pre_tot + (4.0 if (-2.5 <= op_pct <= -0.8) else 0.0) - ov05_i * 0.4 + (3.0 if ret5 > -5.0 else -3.0)
                    _add("M07_S3_TOP1", bp3, s3_rank)
                    if (-2.8 <= op_pct <= -0.5) and (-1.5 <= rel_sh <= 0.6):
                        _add("M08_S3_DIAMOND", _buy_open(), s3_rank + 5.0)

            # ===== 4) M09 低位跳空缺口不补·轻压版 =====
            if (not is_zt_i) and (not bad_fatal) and both_ma20 and (p250_i <= 50.0) and (oi >= float(H[i - 1]) * 1.018) and (li >= float(H[i - 1]) * 0.998) and (ci >= oi) and vh_i and (ov05_i <= 12.0) and (2.0 <= tn_i <= 10.0) and (pct_i <= 8.5) and (-3.0 <= op_pct <= 1.0):
                bp_g = _buy_open() if op_pct <= 0.3 else _buy_limit(0.992)
                _add("M09_GAP_ELITE", bp_g, 84.0 - ov05_i * 0.5 + pct_i * 0.5)

            # ===== 5) M10 低位首板分歧深吸 =====
            is_flat_i = abs(hi - li) <= max(0.01, ci * 0.001)
            if is_zt_i and both_ma20 and wd1 != 0 and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0) and (not is_flat_i) and (not bool(zt_a[i - 1])) and (not s2_core.is_f05_report_mine_date(d0)):
                if ci > m20_i and (3.0 <= tn_i <= 12.0) and p250_i <= 70.0 and g60_i <= 30.0 and ov212_i < 15.0 and udv_i >= 1.10 and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5):
                    bp2 = _buy_limit(0.978)
                    _add("M10_ZT_DIVE", bp2, 90.0 - ov212_i * 0.4 + udv_i * 3.0)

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
                for mk in lps:
                    pools_data[mk].extend(lps[mk])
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
    print(f"✅ V30.3 分片 {shard_idx}/{shard_total} 完成({time.time()-t0:.1f}s) | 股={stocks_ok} | K线={bars_total:,}", flush=True)


def _filter_daily_top_k(items, top_k):
    by_d = defaultdict(list)
    for it in items:
        by_d[it["d1"]].append(it)
    out = []
    for d in sorted(by_d.keys()):
        arr = sorted(by_d[d], key=lambda x: float(x.get("sc", 0.0)), reverse=True)
        out.extend(arr[:top_k])
    return out


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到分片：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = total_bars = 0
    year_cov = defaultdict(int)
    cal_set = set()
    pools = {mk: [] for mk, _ in MODEL_12_SPECS}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            cal_set.update(obj.get("cal_dates") or [])
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for mk, arr in (obj.get("pools") or {}).items():
                if mk in pools and isinstance(arr, list):
                    pools[mk].extend(arr)
        except Exception:
            pass

    # 对 M07 / M08 做每日截面择优 Top-1 / Top-2（彻底解决同日踩踏！）
    pools["M07_S3_TOP1"] = _filter_daily_top_k(pools["M07_S3_TOP1"], 1)
    pools["M08_S3_DIAMOND"] = _filter_daily_top_k(pools["M08_S3_DIAMOND"], 2)

    cal_dates = sorted(d for d in cal_set if d >= START_DATE)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = [
        "=" * 144,
        "V30.3 真金白银实盘仿真「精准真实摩擦(0.26%/止损0.33%) × 大样本高代表性提频 × 吃一口/龙头留仓」终极战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根",
        f"逐年覆盖：{yr_cov_str} | 流动性底线>=5000万 | 挂单击穿0.10% | 一字涨跌停锁死仿真",
        "=" * 144,
    ]
    summ = rep[:4]

    # ---------- 模块一：12 大高样本提频模型全景榜（对比 X2竞价吃口 vs X5卖半骑龙 vs X6防假摔骑龙） ----------
    rep.append("\n" + "#" * 144)
    rep.append("🏆 模块一 · 12 套真金白银选股模型 6 年全景大PK（重点看【样本数 >=300 笔的高代表性真强池】！）")
    rep.append("#" * 144)
    rep.append(
        f"{'模型代码':<15} | {'6年笔':>5} | {'年均':>4} | {'X2竞价胜':>7} | {'X2均盈':>7} | "
        f"{'X5骑龙胜':>7} | {'W下界':>5} | {'X5均盈':>7} | {'X5PF':>5} | {'训均':>6} | {'盲均':>6} | {'熊均':>6} | "
        f"{'3仓复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | 说明"
    )
    rep.append("-" * 144)
    summ.append("\n【一、12 套真金白银提频模型总榜（按 X5 吃一口+3.5%卖半骑龙 & X2 竞价跑考核）】")

    ranked_m = []
    for mk, mdesc in MODEL_12_SPECS:
        items = pools[mk]
        r2 = [float(x["ex"]["X2_AUC20_B35"][0]) for x in items if "X2_AUC20_B35" in x["ex"]]
        r5 = [float(x["ex"]["X5_HALF35_DRG"][0]) for x in items if "X5_HALF35_DRG" in x["ex"]]
        st2, st5 = calc_stats(r2), calc_stats(r5)
        tr5 = [float(x["ex"]["X5_HALF35_DRG"][0]) for x in items if "X5_HALF35_DRG" in x["ex"] and x["d1"] <= TRAIN_END_DATE]
        oo5 = [float(x["ex"]["X5_HALF35_DRG"][0]) for x in items if "X5_HALF35_DRG" in x["ex"] and x["d1"] >= OOS_START_DATE]
        br5 = [float(x["ex"]["X5_HALF35_DRG"][0]) for x in items if "X5_HALF35_DRG" in x["ex"] and BEAR_START <= x["d1"] <= BEAR_END]
        tr_a = round(sum(tr5) / len(tr5), 2) if tr5 else 0.0
        oo_a = round(sum(oo5) / len(oo5), 2) if oo5 else 0.0
        br_a = round(sum(br5) / len(br5), 2) if br5 else 0.0
        sim5 = simulate_port(items, "X5_HALF35_DRG", cal_dates, cal_pos, max_slots=3, max_new_per_day=2) if items else {"tot": 0, "dd": 0, "calmar": 0, "pos_yrs": "0/6", "win": 0, "avg": 0, "trades": 0, "avg_hd": 0}
        ln = (
            f"{mk:<15} | {len(items):>5,} | {len(items)/6.0:>4.0f} | {st2['win']:>6.1f}% | {st2['avg']:>+6.2f}% | "
            f"{st5['win']:>6.1f}% | {st5['wlo']:>4.1f}% | {st5['avg']:>+6.2f}% | {st5['pf']:>5.2f} | "
            f"{tr_a:>+5.2f}% | {oo_a:>+5.2f}% | {br_a:>+5.2f}% | "
            f"{sim5['tot']:>+7.1f}% | {sim5['dd']:>+5.1f}% | {sim5['calmar']:>5.2f} | {sim5['pos_yrs']:>4} | {mdesc}"
        )
        rep.append(ln)
        ranked_m.append((1 if (tr_a > 0 and oo_a > 0 and len(items) >= 100) else 0, sim5["calmar"], st5["win"], mk, st2, st5, sim5, mdesc))

    ranked_m.sort(reverse=True)
    for rk_i, (_, _, _, mk, st2, st5, sim5, mdesc) in enumerate(ranked_m[:8], 1):
        summ.append(
            f"  #{rk_i} {mk:<14} | n={st5['n']:>4}(年均{st5['n']/6:.0f}) | 竞价胜{st2['win']}% | 骑龙胜{st5['win']}%(W下{st5['wlo']}%)/均{st5['avg']:+.2f}%/PF{st5['pf']} | "
            f"3仓{sim5['tot']:+.1f}%/回撤{sim5['dd']:+.1f}%/卡玛{sim5['calmar']}/正年{sim5['pos_yrs']}"
        )

    # ---------- 模块二：在最有代表性的高样本提频池上，6 套卖法详细对比 ----------
    rep.append("\n" + "#" * 144)
    rep.append("🎯 模块二 · 6 套真金白银卖法详细对比（吃一口+3% / 竞价+2%跑 / 风吹草动早逃 / +3.5%卖半骑龙 / 防假摔骑龙）")
    rep.append("#" * 144)
    for show_mk, show_lbl in [
        ("M02_S1A_PCT25", "🏆 四核提频A（放宽中阳）"),
        ("M03_S1A_BROAD", "🏆 四核提频B（低位轻压宽网）"),
        ("M04_UP_LIGHT",  "🏆 升灯低位点火"),
        ("M05_1CHART_QI", "🏆 单图强启提频"),
        ("M07_S3_TOP1",   "🔥 圣杯每日Top1"),
    ]:
        items = pools[show_mk]
        rep.append(f"\n▶ {show_lbl}（{show_mk} | 6年样本={len(items)}笔 / 年均{len(items)/6.0:.0f}笔）")
        rep.append(f"  {'卖法代码':<15} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'PF':>5} | {'大赚5+':>6} | {'深亏':>5} | {'均持':>4} | {'3仓复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | 规则")
        rep.append("  " + "-" * 124)
        for ek, edesc in EXIT_6_SPECS:
            rv = [float(x["ex"][ek][0]) for x in items if ek in x["ex"]]
            st = calc_stats(rv)
            sim = simulate_port(items, ek, cal_dates, cal_pos, max_slots=3, max_new_per_day=2) if items else {"tot": 0, "dd": 0, "calmar": 0, "pos_yrs": "0/6", "avg_hd": 0}
            rep.append(
                f"  {ek:<15} | {st['win']:>4.1f}% | {st['wlo']:>4.1f}% | {st['avg']:>+5.2f}% | {st['pf']:>5.2f} | "
                f"{st['big5']:>5.1f}% | {st['deep']:>4.1f}% | {sim['avg_hd']:>4.1f} | "
                f"{sim['tot']:>+7.1f}% | {sim['dd']:>+5.1f}% | {sim['calmar']:>5.2f} | {sim['pos_yrs']:>4} | {edesc}"
            )

    # ---------- 模块三：干净真金白银联合账户（无老鼠屎！2仓50% vs 3仓33% 同台实测） ----------
    rep.append("\n" + "#" * 144)
    rep.append("💰 模块三 · 干净真金白银实盘账户 6 年复利仿真（无负期望杂池！3仓 vs 2仓同台对比）")
    rep.append("#" * 144)
    summ.append("\n【三、干净真金白银实盘联合账户 6 年成绩单（高样本 + 真滑点）】")

    combos = [
        ("G1_3SLOT_X5_DRG", 3, "👑3仓·提频四核(M02+M04) + 圣杯Top1(M07) + 首板深吸(M10) × 吃一口+3.5%卖半骑龙(X5)",
         {"M02_S1A_PCT25": ("X5_HALF35_DRG", 25.0), "M04_UP_LIGHT": ("X5_HALF35_DRG", 20.0), "M10_ZT_DIVE": ("X5_HALF35_DRG", 30.0), "M07_S3_TOP1": ("X5_HALF35_DRG", 10.0)}),
        ("G2_2SLOT_X5_DRG", 2, "🚀2仓(50%/仓)·同上干净联军 × 吃一口+3.5%卖半骑龙(X5)",
         {"M02_S1A_PCT25": ("X5_HALF35_DRG", 25.0), "M04_UP_LIGHT": ("X5_HALF35_DRG", 20.0), "M10_ZT_DIVE": ("X5_HALF35_DRG", 30.0), "M07_S3_TOP1": ("X5_HALF35_DRG", 10.0)}),
        ("G3_3SLOT_X2_AUC", 3, "⚡3仓·同上干净联军 × 竞价高开>=+2%直接跑 / +3.5%吃一口(X2)",
         {"M02_S1A_PCT25": ("X2_AUC20_B35", 25.0), "M04_UP_LIGHT": ("X2_AUC20_B35", 20.0), "M10_ZT_DIVE": ("X2_AUC20_B35", 30.0), "M07_S3_TOP1": ("X2_AUC20_B35", 10.0)}),
        ("G4_3SLOT_X3_ESC", 3, "🌬️3仓·同上干净联军 × 风吹草动早逃 + 吃一口+3.5%(X3)",
         {"M02_S1A_PCT25": ("X3_ESC_B35", 25.0), "M04_UP_LIGHT": ("X3_ESC_B35", 20.0), "M10_ZT_DIVE": ("X3_ESC_B35", 30.0), "M07_S3_TOP1": ("X3_ESC_B35", 10.0)}),
        ("G5_3SLOT_X6_BUF", 3, "🛡️3仓·同上干净联军 × T+1防假摔+卖半骑龙(X6)",
         {"M02_S1A_PCT25": ("X6_T1BUF_DRG", 25.0), "M04_UP_LIGHT": ("X6_T1BUF_DRG", 20.0), "M10_ZT_DIVE": ("X6_T1BUF_DRG", 30.0), "M07_S3_TOP1": ("X5_HALF35_DRG", 10.0)}),
        ("G6_PURE_S1_2SL",  2, "💎2仓·纯四核提频精锐(M02+M05+M10 · 不混圣杯) × 吃一口+3.5%卖半骑龙(X5)",
         {"M02_S1A_PCT25": ("X5_HALF35_DRG", 25.0), "M05_1CHART_QI": ("X5_HALF35_DRG", 15.0), "M10_ZT_DIVE": ("X5_HALF35_DRG", 30.0)}),
    ]

    for cid, slots, cdesc, cfg in combos:
        merged = []
        seen_day_sig = set()
        for mk, (ek, boost) in cfg.items():
            for it in pools[mk]:
                if ek in it["ex"]:
                    # 去重同一日同一只票被M02/M04/M05重复触发
                    k_dedup = (it["d1"], round(float(it["ex"][ek][0]), 2), int(it["ex"][ek][1]))
                    if k_dedup in seen_day_sig:
                        continue
                    seen_day_sig.add(k_dedup)
                    merged.append({"d1": it["d1"], "sc": it["sc"] + boost, "ex": {"c": it["ex"][ek]}})
        sim = simulate_port(merged, "c", cal_dates, cal_pos, max_slots=slots, max_new_per_day=2)
        ln = (
            f"  {cid:<16} | 成交{sim['trades']:>4}笔(年均{sim['trades']/6:>3.0f}笔) | 胜率{sim['win']:>4.1f}%(W下{sim['wlo']:>4.1f}%) | "
            f"均盈{sim['avg']:>+5.2f}% | 均持{sim['avg_hd']:>3.1f}天 | 6年复利{sim['tot']:>+7.1f}% | 回撤{sim['dd']:>+5.1f}% | "
            f"卡玛{sim['calmar']:>5.2f} | 正年{sim['pos_yrs']} | 活跃{sim['util_pct']:>4.1f}% | 逐年={sim['yr_rets']}\n    └─ {cdesc}"
        )
        rep.append(ln)
        summ.append(ln)

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V30.3 真金白银大样本战报已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V30.3 真金白银校准摩擦 × 高样本高胜率提频实验室")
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