#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.0 36人委员会 · 独立新测试链 (backtest_6y.py)
- 零覆盖保护：不修改、不覆盖仓库原有的 backtest_v18_wide.py / core_v98.py / strategy_rules.json / 持仓账本
- 跨任务防撞护航：若检测到在途旧版 V36.9 分片进入 --merge，自动无缝转发给 backtest_v18_wide.merge_shards_and_report
- 全量实测内容：
    1) 最新收盘截面「三大外部模型 vs 现行四线 vs V42融合系统」各自真实选出的主板股票名单
    2) 2020~2026 (6~7年) 全主板 3000+ 只股票双轨复权(fqt=0分币涨跌停/跳空 + fqt=1固定对数因果筹码)回测
    3) 历史ST戴帽期(±5%)自动屏蔽、除权送转日防假缺口、T+1一字涨停禁买、T+2一字跌停顺延卖出
    4) 财报亏损股 warn_only 全量纳入并拆解「正常盈利股 vs 常态月财报亏股 vs 1月/4月业绩雷窗」
    5) 反事实打假：检验「⛔临压≤3%」与「⛔烂板/高炸板/暗砸」两大被拒池若强行买入的真实吃面率
"""

import argparse
import datetime
import glob
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

VERSION_TAG = "V42.0_NEWCHAIN_3MODELS_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
DEFAULT_WORKERS = int(os.environ.get("BT_WORKERS", "28"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
NEWCHAIN_REPORT_OUT = "docs/backtest_v42_newchain_report.txt"

FEE_1X_NORM = 0.26
FEE_1X_STOP = 0.33
FEE_2X_NORM = 0.50
FEE_2X_STOP = 0.65

EXIT_PROFILES = [
    {"key": "E4_2D_TP5",     "grp": "快刀主战", "cn": "现行E4·2日(+5%盈/竞+2.5%/收-3%砍/-6.5%核)",    "max_d": 2,  "auc_tp": 2.5,  "tp": 5.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SW5_MA5_H35",   "grp": "卖半骑龙", "cn": "现行SW5·5日(+3.5%卖半保本·余半破MA5/-3%砍)",  "max_d": 5,  "auc_tp": 7.0,  "tp": 12.0, "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "SW8_MA5_H35",   "grp": "卖半骑龙", "cn": "波段SW8·8日(+3.5%卖半保本·余半破MA5/-3.5%砍)", "max_d": 8,  "auc_tp": 8.0,  "tp": 16.0, "hard_stop": -6.5, "close_stop": -3.5, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "PLAIN_3D",      "grp": "外部原版", "cn": "外部朴素3日(+9%止盈/-7%硬损·满3日收盘平)",     "max_d": 3,  "auc_tp": None, "tp": 9.0,  "hard_stop": -7.0, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD10_NOSTOP", "grp": "硬扛对照", "cn": "10日无止损硬扛(+10%止盈·不设止损·满10日清)",   "max_d": 10, "auc_tp": 8.0,  "tp": 10.0, "hard_stop": None, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
]
EXIT_KEYS = [x["key"] for x in EXIT_PROFILES]

POOL_ENTRY_CFG = {
    "EXT1_STP":    {"cn": "外1·短线多头原版", "lo": -4.5, "hi":  3.5, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
    "EXT2_ALPHA":  {"cn": "外2·Alpha静默板",  "lo": -4.5, "hi":  4.5, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
    "EXT3_GOSTK":  {"cn": "外3·GoStock拐点",  "lo": -3.5, "hi":  1.5, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
    "P1_BASE":     {"cn": "现行P1·首板低开",  "lo": -4.5, "hi": -1.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
    "P1_FUSED":    {"cn": "融合P1·纯封排雷",  "lo": -4.5, "hi": -1.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
    "P2_BASE":     {"cn": "现行P2·跳空圣杯",  "lo": -3.5, "hi":  0.0, "wds": {2, 3, 4, 5},    "need_k": 3, "k_ref": "P2_BASE"},
    "P2_FUSED":    {"cn": "融合P2·基因压缩",  "lo": -3.5, "hi":  0.0, "wds": {2, 3, 4, 5},    "need_k": 3, "k_ref": "P2_BASE"},
    "P3_BASE":     {"cn": "现行P3·圣杯钻石",  "lo": -2.8, "hi": -1.0, "wds": {4, 5},          "need_k": 0, "k_ref": None},
    "P3_FUSED":    {"cn": "融合P3·梅斯拐点",  "lo": -2.8, "hi": -1.0, "wds": {4, 5},          "need_k": 0, "k_ref": None},
    "P4_BASE":     {"cn": "现行P4·四核起势",  "lo": -3.5, "hi":  0.5, "wds": {1, 2, 3, 4, 5}, "need_k": 3, "k_ref": "P4_BASE"},
    "P4_FUSED":    {"cn": "融合P4·多头集筹",  "lo": -3.5, "hi":  0.5, "wds": {1, 2, 3, 4, 5}, "need_k": 3, "k_ref": "P4_BASE"},
    "S1A_BASE":    {"cn": "现行S1A·四核精锐", "lo": -3.5, "hi":  1.0, "wds": {1, 2, 3, 4},    "need_k": 0, "k_ref": None},
    "S1A_FUSED":   {"cn": "融合S1A·基因精锐", "lo": -3.5, "hi":  1.0, "wds": {1, 2, 3, 4},    "need_k": 0, "k_ref": None},
    "VETO_PRESS":  {"cn": "拦截池·临压≤3%",   "lo": -4.5, "hi":  0.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
    "VETO_ROTTEN": {"cn": "拦截池·烂板暗砸",  "lo": -4.5, "hi": -1.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None},
}

MAIN_POOLS = [
    "EXT1_STP", "EXT2_ALPHA", "EXT3_GOSTK",
    "P1_BASE", "P1_FUSED", "P2_BASE", "P2_FUSED",
    "P3_BASE", "P3_FUSED", "P4_BASE", "P4_FUSED",
    "S1A_BASE", "S1A_FUSED",
]
ALL_POOLS = MAIN_POOLS + ["VETO_PRESS", "VETO_ROTTEN"]


def bj_now_str():
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def wilson_lo(wins, n, z=1.96):
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def calc_stats_pure(items, key_ret="r1"):
    n = len(items)
    if n == 0:
        return {
            "n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0,
            "deep8": 0.0, "worst": 0.0, "tr_n": 0, "tr_win": 0.0, "tr_avg": 0.0,
            "bl_n": 0, "bl_win": 0.0, "bl_avg": 0.0, "avg_d": 0.0,
        }
    wins = 0
    s_ret = 0.0
    s_pos = 0.0
    s_neg = 0.0
    deep8_n = 0
    worst = 999.0
    tr_n = 0
    tr_w = 0
    tr_sum = 0.0
    bl_n = 0
    bl_w = 0
    bl_sum = 0.0
    s_days = 0.0
    for it in items:
        r = float(it[key_ret])
        s_ret += r
        s_days += float(it["d"])
        if r > 0.0:
            wins += 1
            s_pos += r
        elif r < 0.0:
            s_neg += (-r)
        if r <= -8.0:
            deep8_n += 1
        if r < worst:
            worst = r
        yr = it["ed"][:4]
        if yr <= "2023":
            tr_n += 1
            tr_sum += r
            if r > 0.0:
                tr_w += 1
        else:
            bl_n += 1
            bl_sum += r
            if r > 0.0:
                bl_w += 1
    pf = (s_pos / s_neg) if s_neg > 1e-9 else (99.0 if s_pos > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lo(wins, n), 1),
        "avg": round(s_ret / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "deep8": round(deep8_n / n * 100.0, 1),
        "worst": round(worst if worst < 900.0 else 0.0, 1),
        "tr_n": tr_n,
        "tr_win": round((tr_w / tr_n * 100.0) if tr_n > 0 else 0.0, 1),
        "tr_avg": round((tr_sum / tr_n) if tr_n > 0 else 0.0, 2),
        "bl_n": bl_n,
        "bl_win": round((bl_w / bl_n * 100.0) if bl_n > 0 else 0.0, 1),
        "bl_avg": round((bl_sum / bl_n) if bl_n > 0 else 0.0, 2),
        "avg_d": round(s_days / n, 1),
    }


def sim_portfolio_pure(items, slots=3, key_ret="r1", prio_fn=None):
    if not items:
        return {"tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "pos_y": "0/0", "yearly": {}, "exec_n": 0, "exec_win": 0.0, "max_ls": 0}
    by_ed = {}
    all_d = set()
    for it in items:
        by_ed.setdefault(it["ed"], []).append(it)
        all_d.add(it["ed"])
        all_d.add(it["xd"])
    s_dates = sorted(all_d)
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []
    yr_st = {}
    yr_en = {}
    exec_n = 0
    exec_w = 0
    cur_ls = 0
    max_ls = 0
    held_codes = set()
    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq
        still = []
        for xd, rp, w, cd in active:
            if xd <= d:
                eq *= (1.0 + w * (rp / 100.0))
                held_codes.discard(cd)
                if rp <= 0.0:
                    cur_ls += 1
                    if cur_ls > max_ls:
                        max_ls = cur_ls
                else:
                    cur_ls = 0
            else:
                still.append((xd, rp, w, cd))
        active = still
        free = slots - len(active)
        if free > 0 and d in by_ed:
            cands = by_ed[d]
            if prio_fn is not None:
                cands = sorted(cands, key=prio_fn, reverse=True)
            else:
                cands = sorted(cands, key=lambda x: x["r0"], reverse=True)
            for c in cands:
                if free <= 0:
                    break
                if c["c"] in held_codes:
                    continue
                rp_val = float(c[key_ret])
                active.append((c["xd"], rp_val, 1.0 / slots, c["c"]))
                held_codes.add(c["c"])
                exec_n += 1
                if rp_val > 0.0:
                    exec_w += 1
                free -= 1
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq
    for xd, rp, w, cd in active:
        eq *= (1.0 + w * (rp / 100.0))
    if s_dates:
        yr_en[s_dates[-1][:4]] = eq
    yearly = {}
    pos_cnt = 0
    for yr in sorted(yr_st.keys()):
        r_y = round((yr_en.get(yr, yr_st[yr]) / max(yr_st[yr], 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = r_y
        if r_y > 0.0:
            pos_cnt += 1
    n_yrs = max(len(yearly), 1)
    tot = round((eq - 1.0) * 100.0, 1)
    ann = round(((eq ** (1.0 / n_yrs)) - 1.0) * 100.0, 1) if eq > 0 else -100.0
    calmar = round(ann / max(abs(max_dd), 0.5), 2)
    ew = round(exec_w / exec_n * 100.0, 1) if exec_n > 0 else 0.0
    return {
        "tot": tot, "ann": ann, "dd": round(max_dd, 1), "calmar": calmar,
        "pos_y": f"{pos_cnt}/{len(yearly)}", "yearly": yearly, "exec_n": exec_n, "exec_win": ew, "max_ls": max_ls,
    }


def simulate_exit_one(O, H, L, C, ma5, zt, dt_ow, entry_idx, buy_px, ex_cfg):
    n = len(C)
    max_d = int(ex_cfg["max_d"])
    auc_tp = ex_cfg["auc_tp"]
    tp_pct = ex_cfg["tp"]
    hard_stop = ex_cfg["hard_stop"]
    close_stop = ex_cfg["close_stop"]
    trail_ma5 = bool(ex_cfg["trail_ma5"])
    split_half = ex_cfg["split_half"]
    zt_ext = bool(ex_cfg["zt_ext"])
    half_done = False
    half_ret = 0.0
    d = 1
    while True:
        idx = entry_idx + d
        if idx >= n:
            idx = n - 1
            rem_ret = (float(C[idx]) / buy_px - 1.0) * 100.0
            raw = (0.5 * half_ret + 0.5 * rem_ret) if half_done else rem_ret
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), max(1, idx - entry_idx), idx
        if idx < n - 1 and bool(dt_ow[idx]):
            d += 1
            continue
        o_r = (float(O[idx]) / buy_px - 1.0) * 100.0
        h_r = (float(H[idx]) / buy_px - 1.0) * 100.0
        l_r = (float(L[idx]) / buy_px - 1.0) * 100.0
        c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
        eff_hard = 0.3 if half_done else hard_stop
        if eff_hard is not None and o_r <= eff_hard:
            raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
            return round(raw - FEE_1X_STOP, 3), round(raw - FEE_2X_STOP, 3), d, idx
        if (not half_done) and (auc_tp is not None) and (o_r >= auc_tp) and (not bool(zt[idx])):
            return round(o_r - FEE_1X_NORM, 3), round(o_r - FEE_2X_NORM, 3), d, idx
        if eff_hard is not None and l_r <= eff_hard:
            raw = (0.5 * half_ret + 0.5 * eff_hard) if half_done else eff_hard
            return round(raw - FEE_1X_STOP, 3), round(raw - FEE_2X_STOP, 3), d, idx
        if (not half_done) and (split_half is not None) and (h_r >= split_half):
            half_done = True
            half_ret = max(o_r, split_half)
        if (tp_pct is not None) and (h_r >= tp_pct) and (not bool(zt[idx])):
            px_r = max(o_r, tp_pct)
            raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, idx
        if (not half_done) and (close_stop is not None) and (c_r <= close_stop):
            return round(c_r - FEE_1X_STOP, 3), round(c_r - FEE_2X_STOP, 3), d, idx
        m5_v = float(ma5[idx])
        if half_done and trail_ma5 and (not math.isnan(m5_v)) and (float(C[idx]) < m5_v) and (not bool(zt[idx])):
            raw = (0.5 * half_ret + 0.5 * c_r)
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, idx
        if d >= max_d:
            if zt_ext and bool(zt[idx]) and d < max_d + 6:
                d += 1
                continue
            raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, idx
        d += 1


def causal_fixed_grid_chips(O, H, L, C, turn_pct, np, bins=200):
    """固定对数价格网格(0.35~2500元)，100%消除全历史高低点分箱未来函数。"""
    n = len(C)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 20.0, dtype=np.float64)
    ov05 = np.full(n, 15.0, dtype=np.float64)
    ov212 = np.full(n, 18.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    if n < 60:
        return winners, scr, ov05, ov212, peak_up
    lo = 0.35
    hi = 2500.0
    grid = np.geomspace(lo, hi, bins)
    log_lo = math.log(lo)
    log_step = (math.log(hi) - log_lo) / (bins - 1)
    chips = np.zeros(bins, dtype=np.float64)
    t_arr = np.clip(np.nan_to_num(turn_pct, nan=2.5) / 100.0, 0.002, 0.90)
    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        ci = float(C[i])
        hi_i = float(H[i])
        li = float(L[i])
        if ci <= lo or li <= lo or hi_i <= lo:
            continue
        i_lo = int(max(0, min(bins - 1, math.floor((math.log(min(max(li, lo), hi)) - log_lo) / log_step))))
        i_hi = int(max(i_lo, min(bins - 1, math.ceil((math.log(min(max(hi_i, lo), hi)) - log_lo) / log_step))))
        if i_hi <= i_lo:
            chips[i_lo] += t
        else:
            mid = (float(O[i]) + hi_i + li + ci) * 0.25
            g_sl = grid[i_lo:i_hi + 1]
            w = np.where(
                g_sl <= mid,
                (g_sl - li) / max(mid - li, 1e-6),
                (hi_i - g_sl) / max(hi_i - mid, 1e-6),
            )
            w = np.maximum(w, 0.12)
            chips[i_lo:i_hi + 1] += t * (w / float(np.sum(w)))
        if i >= 60:
            tot = float(np.sum(chips))
            if tot <= 1e-9:
                continue
            inv_tot = 100.0 / tot
            idx_c = int(max(0, min(bins - 1, int((math.log(min(max(ci, lo), hi)) - log_lo) / log_step))))
            winners[i] = float(np.sum(chips[:idx_c + 1])) * inv_tot
            idx_05_lo = int(max(0, min(bins - 1, int((math.log(min(max(ci * 1.005, lo), hi)) - log_lo) / log_step))))
            idx_05_hi = int(max(idx_05_lo, min(bins - 1, int((math.log(min(max(ci * 1.05, lo), hi)) - log_lo) / log_step))))
            ov05[i] = float(np.sum(chips[idx_05_lo:idx_05_hi + 1])) * inv_tot
            idx_2_lo = int(max(0, min(bins - 1, int((math.log(min(max(ci * 1.02, lo), hi)) - log_lo) / log_step))))
            idx_12_hi = int(max(idx_2_lo, min(bins - 1, int((math.log(min(max(ci * 1.12, lo), hi)) - log_lo) / log_step))))
            ov212[i] = float(np.sum(chips[idx_2_lo:idx_12_hi + 1])) * inv_tot
            cdf = np.cumsum(chips) / tot
            c15 = grid[int(min(bins - 1, np.searchsorted(cdf, 0.15)))]
            c85 = grid[int(min(bins - 1, np.searchsorted(cdf, 0.85)))]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
            if idx_2_lo < bins - 1:
                up_sl = chips[idx_2_lo:]
                if float(np.sum(up_sl)) >= tot * 0.10:
                    peak_up[i] = grid[idx_2_lo + int(np.argmax(up_sl))]
    return winners, scr, ov05, ov212, peak_up


def causal_mass_smi(H, L, C, np, pd, v98):
    """吸纳 go-stock-dev: MassIndex(9,9,25) 因果P90波幅凸起回落反转 + SMI(14,3,3) 因果P20超卖双确认拐头。"""
    n = len(C)
    rng = np.maximum(H - L, 1e-4)
    e1 = v98.ema(rng, 9)
    e2 = v98.ema(np.nan_to_num(e1, nan=1e-4), 9)
    rat = np.nan_to_num(e1, nan=1.0) / np.maximum(np.nan_to_num(e2, nan=1.0), 1e-6)
    re = v98.ema(rat, 9)
    mi = v98.rsum(np.nan_to_num(re, nan=1.0), 25)
    mi_q90 = pd.Series(mi, dtype=float).rolling(300, min_periods=120).quantile(0.90).clip(24.0, 31.0).fillna(27.0).to_numpy()
    mass_rev = np.zeros(n, dtype=bool)
    armed = False
    for i in range(25, n):
        v = float(mi[i])
        if math.isnan(v):
            continue
        th = float(mi_q90[i])
        if v >= th:
            armed = True
        elif armed and v < (th - 0.5):
            mass_rev[i] = True
            armed = False
    hh14 = v98.hhv(H, 14)
    ll14 = v98.llv(L, 14)
    sp14 = np.nan_to_num(hh14 - ll14, nan=0.0)
    mid14 = 0.5 * np.nan_to_num(hh14 + ll14, nan=C)
    raw_smi = np.where(sp14 > 1e-5, 200.0 * (C - mid14) / np.maximum(sp14, 1e-5), 0.0)
    smi = v98.ema(raw_smi, 3)
    smi_sig = v98.ema(smi, 3)
    smi_p20 = pd.Series(smi, dtype=float).rolling(300, min_periods=120).quantile(0.20).fillna(-40.0).to_numpy()
    smi_turn = np.zeros(n, dtype=bool)
    arm_i = -999
    for i in range(16, n):
        sv = float(smi[i])
        sg = float(smi_sig[i])
        bt = float(smi_p20[i])
        if sv <= bt:
            arm_i = i
        elif arm_i >= 0:
            if (i - arm_i) <= 5 and (sv > bt) and (sv > sg):
                smi_turn[i] = True
                arm_i = -999
            elif (i - arm_i) > 5:
                arm_i = -999
    return mass_rev, smi_turn


def compute_stock_events(code, name, df, raw_map, peer_close_map, capital, float_mv, is_loss, np, pd, v98):
    n = len(df)
    if n < 120:
        return None
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=np.float64)
    H = df["high"].to_numpy(dtype=np.float64)
    L = df["low"].to_numpy(dtype=np.float64)
    C = df["close"].to_numpy(dtype=np.float64)
    V = df["vol"].to_numpy(dtype=np.float64)
    A = df["amount"].to_numpy(dtype=np.float64)
    T_hist = df["turn_hist"].to_numpy(dtype=np.float64) if "turn_hist" in df.columns else np.full(n, np.nan)

    O_raw = np.empty(n, dtype=np.float64)
    H_raw = np.empty(n, dtype=np.float64)
    L_raw = np.empty(n, dtype=np.float64)
    C_raw = np.empty(n, dtype=np.float64)
    for idx_d, d_key in enumerate(dates):
        tup = raw_map.get(str(d_key))
        if tup is not None and tup[3] > 0:
            O_raw[idx_d], H_raw[idx_d], L_raw[idx_d], C_raw[idx_d] = tup
        else:
            O_raw[idx_d], H_raw[idx_d], L_raw[idx_d], C_raw[idx_d] = O[idx_d], H[idx_d], L[idx_d], C[idx_d]

    ref_c1 = v98.ref(C, 1)
    ref_h1 = v98.ref(H, 1)
    ref_c1_raw = v98.ref(C_raw, 1)
    ref_h1_raw = v98.ref(H_raw, 1)
    safe_c1 = np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001)
    safe_c1_raw = np.maximum(np.nan_to_num(ref_c1_raw, nan=0.001), 0.001)

    ret_qfq_1d = C / safe_c1
    ret_raw_1d = C_raw / safe_c1_raw
    is_split_day = np.abs(ret_qfq_1d - ret_raw_1d) > 0.025

    pct = (C - ref_c1) / safe_c1 * 100.0
    open_pct = np.where(is_split_day, (O - ref_c1) / safe_c1 * 100.0, (O_raw - ref_c1_raw) / safe_c1_raw * 100.0)

    zt5_px = np.floor(np.nan_to_num(ref_c1_raw) * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
    dt5_px = np.floor(np.nan_to_num(ref_c1_raw) * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0
    st_hit_day = (
        (~is_split_day)
        & (np.nan_to_num(ref_c1_raw) > 0)
        & (
            ((np.abs(C_raw - zt5_px) < 1.5e-3) & (np.abs(H_raw - C_raw) < 1.5e-3))
            | ((np.abs(C_raw - dt5_px) < 1.5e-3) & (np.abs(L_raw - C_raw) < 1.5e-3))
        )
    )
    hist_st_mask = pd.Series(st_hit_day.astype(float)).rolling(25, min_periods=1).max().to_numpy() > 0.5

    zt_px_raw = np.floor(np.nan_to_num(ref_c1_raw) * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
    dt_px_raw = np.floor(np.nan_to_num(ref_c1_raw) * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
    zt_qfq_fallback = (pct >= 9.82) & (np.abs(C - H) <= np.maximum(0.01, C * 0.0015))
    zt = (~hist_st_mask) & np.where(
        is_split_day,
        zt_qfq_fallback,
        (C_raw >= zt_px_raw - 1e-4) & (np.abs(C_raw - H_raw) < 1.5e-3) & (zt_px_raw > 0),
    )
    prev_zt = v98.ref(zt, 1)
    one_word_up = zt & (np.abs(H_raw - L_raw) <= np.maximum(0.01, C_raw * 0.0012))
    not_one_word = ~one_word_up
    dt_ow = (~is_split_day) & (C_raw <= dt_px_raw + 1e-4) & (np.abs(H_raw - L_raw) <= np.maximum(0.01, C_raw * 0.0012)) & (dt_px_raw > 0)
    touch_fail = (~hist_st_mask) & (~is_split_day) & (H_raw >= zt_px_raw - 1e-4) & (C_raw < zt_px_raw - 1e-4) & (zt_px_raw > 0)

    last_c_raw = float(C_raw[-1]) if float(C_raw[-1]) > 0 else 10.0
    cur_fmv = float(float_mv or 50.0)
    hist_fmv_yi = cur_fmv * (C_raw / last_c_raw)

    fallback_turn = V / max(float(capital or 1.0), 1.0) * 100.0
    turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, fallback_turn)
    ma_v5 = v98.ma(V, 5)
    ma_v20 = v98.ma(V, 20)
    vr5 = V / np.maximum(np.nan_to_num(v98.ref(ma_v5, 1), nan=1.0), 1.0)
    vr20 = V / np.maximum(np.nan_to_num(v98.ref(ma_v20, 1), nan=1.0), 1.0)
    vol_5_vs_prev5 = ma_v5 / np.maximum(np.nan_to_num(v98.ref(ma_v5, 5), nan=1.0), 1.0)
    avg_a20 = v98.ma(A, 20)

    ma5, ma10, ma20, ma60 = v98.ma(C, 5), v98.ma(C, 10), v98.ma(C, 20), v98.ma(C, 60)
    m120 = np.nan_to_num(v98.ma(C, 120), nan=0.0)
    m250 = np.nan_to_num(v98.ma(C, 250), nan=0.0)
    bbi = (v98.ma(C, 3) + v98.ma(C, 6) + v98.ma(C, 12) + v98.ma(C, 24)) / 4.0
    h20, h60, h120 = v98.hhv(H, 20), v98.hhv(H, 60), v98.hhv(H, 120)
    h250 = pd.Series(H, dtype=float).rolling(250, min_periods=60).max().to_numpy()
    l250 = pd.Series(L, dtype=float).rolling(250, min_periods=60).min().to_numpy()
    pos_250 = np.clip(np.nan_to_num((C - l250) / np.maximum(h250 - l250, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    llv60 = v98.llv(L, 60)
    gain60 = (C - llv60) / np.maximum(np.nan_to_num(llv60, nan=0.001), 0.001) * 100.0
    ret5d = (C / np.maximum(np.nan_to_num(v98.ref(C, 5), nan=0.001), 0.001) - 1.0) * 100.0

    zt_f = zt.astype(float)
    zt_cnt20_inc = pd.Series(zt_f).rolling(20, min_periods=1).sum().to_numpy()
    zt_cnt25_prev = pd.Series(zt_f).shift(1).rolling(25, min_periods=1).sum().fillna(0.0).to_numpy()
    touch_fail_cnt15 = pd.Series(touch_fail.astype(float)).shift(1).rolling(15, min_periods=1).sum().fillna(0.0).to_numpy()

    pre25_hi = pd.Series(H, dtype=float).shift(1).rolling(25, min_periods=20).max().to_numpy()
    pre25_lo = pd.Series(L, dtype=float).shift(1).rolling(25, min_periods=20).min().to_numpy()
    pre25_mc = pd.Series(C, dtype=float).shift(1).rolling(25, min_periods=20).mean().to_numpy()
    pre25_amp_pct = (pre25_hi - pre25_lo) / np.maximum(np.nan_to_num(pre25_mc, nan=1.0), 0.01) * 100.0
    pre25_v_std = pd.Series(V, dtype=float).shift(1).rolling(25, min_periods=20).std().to_numpy()
    pre25_v_avg = pd.Series(V, dtype=float).shift(1).rolling(25, min_periods=20).mean().to_numpy()
    pre25_vol_cv = np.nan_to_num(pre25_v_std / np.maximum(np.nan_to_num(pre25_v_avg, nan=1.0), 1.0), nan=1.0)
    vol_spike_25 = V / np.maximum(np.nan_to_num(pre25_v_avg, nan=1.0), 1.0)

    mass_rev, smi_turn = causal_mass_smi(H, L, C, np, pd, v98)

    amp_diff = np.maximum(H - L, 0.001)
    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (O + H + L + C) * 0.25)
    vwap_hold = C >= vwap
    upper_shd = (H - np.maximum(O, C)) / amp_diff
    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr14 = v98.ma(tr1, 14)

    winner, scr, ov05, ov212, chip_up = causal_fixed_grid_chips(O, H, L, C, turn, np, bins=200)

    diff = v98.ema(C, 8) - v98.ema(C, 13)
    dea = v98.ema(diff, 5)
    rsv = (C - v98.llv(L, 8)) / np.maximum(np.nan_to_num(v98.hhv(H, 8) - v98.llv(L, 8), nan=0.001), 0.001) * 100.0
    k1 = v98.tdx_sma(rsv, 3, 1)
    d1 = v98.tdx_sma(k1, 3, 1)
    high_open_dump = (~zt) & (open_pct >= 3.5) & (C < vwap) & ((H - C) / np.maximum(H, 0.001) >= 0.025)
    l1 = C >= ma60
    l2 = C >= bbi
    good_vol = (C > O) & vwap_hold & (turn < 15.0) & (upper_shd < 0.35) & (vr5 < 6.0)
    vol_hot = (~zt) & ((turn >= 18.0) | ((vr5 >= 4.0) & (~good_vol)))
    vol_shrink = (A >= 1e8) & (~vol_hot) & (vr20 < 0.85)
    l3 = (zt | (A >= 1e8)) & (~vol_hot) & (~vol_shrink)
    l4 = zt | ((C >= vwap) & (upper_shd < 0.40) & (L >= ref_c1 * 0.96) & (~high_open_dump))
    l5 = diff >= dea
    l6 = k1 >= d1
    lights = l1.astype(int) + l2.astype(int) + l3.astype(int) + l4.astype(int) + l5.astype(int) + l6.astype(int)

    pos_flow = np.where(H > L, ((C - L) - (H - C)) / amp_diff, np.where(C >= ref_c1, 1.0, -1.0))
    vwap_flow = np.where(H > L, np.clip((C - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(C >= ref_c1, 1.0, -1.0))
    net_flow = pos_flow * 0.6 + vwap_flow * 0.4
    zj_raw = v98.rsum(net_flow * V, 10) / np.maximum(np.nan_to_num(v98.rsum(V, 10), nan=1.0), 1.0) * 100.0
    zj_flow = v98.ema(np.nan_to_num(zj_raw, nan=0.0), 3)
    zj_ma = v98.ema(zj_flow, 8)

    if peer_close_map:
        peer_raw = np.array([peer_close_map.get(d, np.nan) for d in dates], dtype=np.float64)
        peer_c = pd.Series(peer_raw).ffill(limit=3).to_numpy(dtype=np.float64)
        peer_valid = (~np.isnan(peer_c)) & (peer_c > 0) & (np.nan_to_num(v98.ref(peer_c, 1)) > 0)
        peer_pct = np.where(peer_valid, (peer_c - v98.ref(peer_c, 1)) / np.maximum(np.nan_to_num(v98.ref(peer_c, 1), nan=0.001), 0.001) * 100.0, 0.0)
    else:
        peer_c = np.ones(n, dtype=np.float64)
        peer_valid = np.zeros(n, dtype=bool)
        peer_pct = np.zeros(n, dtype=np.float64)

    peer_ratio = np.where(peer_valid & (peer_c > 0), C / np.maximum(peer_c, 0.001) * 1000.0, 1.0)
    rs_peer = (peer_ratio / np.maximum(np.nan_to_num(v98.ma(peer_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    alpha_id = pct - peer_pct

    def _min_above(arrs, thresh):
        out = np.full(n, 999999.0, dtype=np.float64)
        for a in arrs:
            ac = np.nan_to_num(a, nan=-1.0)
            out = np.minimum(out, np.where(ac > thresh, ac, 999999.0))
        return out

    m_hard = _min_above([m120, m250, h60, h120, chip_up], C * 1.005)
    m_soft = _min_above([ma60, h20], C * 1.038)
    m_res = np.minimum(m_hard, m_soft)
    eff_res_dist = np.where(m_res < 900000.0, (m_res - C) / np.maximum(C, 0.001) * 100.0, 15.0)
    big_press = (
        ((m120 > C) & (m120 < v98.ref(m120, 5)) & ((m120 - C) < atr14 * 1.2))
        | ((m250 > C) & (m250 < v98.ref(m250, 5)) & ((m250 - C) < atr14 * 1.2))
    )
    eff_brk_bar = (C < O) & ((pct <= -2.0) | ((C < bbi * 0.982) & (vr5 >= 1.35)))
    brk = v98.cross(bbi, C) & eff_brk_bar
    nuke = (ref_c1 >= v98.ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)
    bad_risk = brk | nuke | touch_fail | high_open_dump

    bars_ok = (np.arange(n) >= 65) & (~hist_st_mask)
    liq_v34 = (np.nan_to_num(avg_a20, nan=0.0) >= 5e7) & (A >= 4e7) & (C_raw >= 2.5) & (~bad_risk)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    gap_pct = np.where(
        is_split_day,
        np.where(np.nan_to_num(ref_h1) > 0, (O / np.maximum(np.nan_to_num(ref_h1, nan=0.001), 0.001) - 1.0) * 100.0, 0.0),
        np.where(np.nan_to_num(ref_h1_raw) > 0, (O_raw / np.maximum(np.nan_to_num(ref_h1_raw, nan=0.001), 0.001) - 1.0) * 100.0, 0.0),
    )
    no_fill_gap = np.where(is_split_day, L >= np.nan_to_num(ref_h1, nan=0.0) * 0.9995, L_raw >= np.nan_to_num(ref_h1_raw, nan=0.0) * 0.9995)

    # A组: 三大外部选股模型原版
    ma_bull = (~np.isnan(ma20)) & (C >= ma5) & (ma5 > ma10) & (ma10 > ma20)
    sig_ext1_stp = bars_ok & (hist_fmv_yi <= 150.0) & (zt_cnt20_inc >= 1.0) & ma_bull & (turn >= 0.5) & (turn <= 10.0) & (vol_5_vs_prev5 >= 1.05)
    sig_ext2_alpha = bars_ok & zt & not_one_word & (pre25_amp_pct <= 22.0) & (pre25_vol_cv <= 0.45) & (vol_spike_25 >= 2.5)
    bias20 = (C - np.nan_to_num(ma20, nan=C)) / np.maximum(np.nan_to_num(ma20, nan=1.0), 0.01) * 100.0
    sig_ext3_gostk = bars_ok & (np.nan_to_num(avg_a20, nan=0.0) >= 4e7) & (mass_rev | smi_turn) & (winner <= 45.0) & (bias20 <= -2.0) & (turn >= 1.0) & (turn <= 10.0)

    # B组: 现行 V41.1 四线 + S1A 四核精锐基线
    p1_core_no_press = bars_ok & liq_v34 & zt & not_one_word & (~prev_zt) & (gain60 <= 25.0) & (ov05 <= 15.0) & (turn >= 3.0) & (turn <= 10.0)
    p2_core_no_press = bars_ok & liq_v34 & (~zt) & (gap_pct >= 1.0) & no_fill_gap & (C >= O * 0.98) & (pos_250 <= 50.0) & (winner <= 70.0) & (ov05 <= 12.0) & (turn >= 2.0) & (turn <= 8.0)

    sig_p1_base = p1_core_no_press & (eff_res_dist > 3.0)
    sig_p2_base = p2_core_no_press & (eff_res_dist > 3.0)
    sig_p3_base = bars_ok & liq_v34 & (~zt) & (pos_250 <= 60.0) & (gain60 <= 25.0) & (lights <= 4) & (pct >= -4.0) & (pct <= 4.0) & (ov05 <= 10.0) & (scr >= 14.0) & (ret5d >= -5.0) & (ret5d <= 5.0) & (eff_res_dist > 3.0)
    sig_p4_base = bars_ok & liq_v34 & (~zt) & (~big_press) & (C > O) & vwap_hold & abv_short & (pos_250 <= 60.0) & (gain60 < 38.0) & (pct >= 3.0) & (pct <= 8.5) & (scr >= 14.0) & (lights >= 3) & (lights <= 4) & (vr5 >= 1.05) & (vr5 <= 2.00) & (turn >= 2.0) & (turn <= 6.0) & (eff_res_dist > 3.0)

    _qi_m = (pos_250 <= 55.0) & (gain60 < 35.0) & (winner <= 70.0) & (scr <= 15.0) & (lights >= 3) & (lights <= 4) & (C > O) & vwap_hold & (pct >= 3.6) & (pct <= 9.5) & (turn >= 2.0) & (vr5 >= 1.15) & (vr5 < 2.0) & (upper_shd < 0.20) & abv_short
    _qi_zj = (zj_flow > v98.ref(zj_flow, 1)) & ((zj_flow > zj_ma) | (zj_flow >= 0.0)) & (net_flow >= 0.18)
    _qi_rs = peer_valid & (alpha_id >= 1.0) & (rs_peer > v98.ref(rs_peer, 1))
    _qi_cnt = _qi_m.astype(int) + (_qi_m & _qi_zj).astype(int) + (_qi_m & _qi_rs).astype(int)
    sig_s1a_base = bars_ok & liq_v34 & (~zt) & (~big_press) & (_qi_cnt >= 2) & (eff_res_dist > 3.0)

    # C组: V42 吸纳三家真金算子融合增强
    body_pct = (C - O) / np.maximum(O, 0.01) * 100.0
    seal_pure = (body_pct >= 4.2) & (net_flow >= 0.35) & (touch_fail_cnt15 <= 1.0) & (turn <= 8.8) & (alpha_id >= 2.0) & (zj_flow >= zj_ma)
    sig_p1_fused = sig_p1_base & seal_pure

    gene_and_comp = ((zt_cnt25_prev >= 1.0) | (vol_5_vs_prev5 >= 1.08)) & (pre25_amp_pct <= 28.0) & (zj_flow > v98.ref(zj_flow, 1)) & (alpha_id >= 1.0)
    sig_p2_fused = sig_p2_base & gene_and_comp

    zj_turn_up = (zj_flow > v98.ref(zj_flow, 1)) & (net_flow >= 0.15)
    sig_p3_fused = sig_p3_base & (mass_rev | smi_turn | zj_turn_up)

    sig_p4_fused = sig_p4_base & (C >= ma5) & (ma5 >= ma10) & (vol_5_vs_prev5 >= 1.05) & ((~peer_valid) | (rs_peer >= v98.ref(rs_peer, 1)))
    sig_s1a_fused = sig_s1a_base & ((zt_cnt25_prev >= 1.0) | (vol_5_vs_prev5 >= 1.08)) & (pre25_amp_pct <= 28.0) & (touch_fail_cnt15 <= 1.0)

    # D组: 反事实风控排雷检验池
    sig_veto_press = (p1_core_no_press | p2_core_no_press) & (eff_res_dist <= 3.0)
    sig_veto_rotten = sig_p1_base & (~seal_pure)

    r0_base = 100.0 - ov05 * 2.5 + np.minimum(eff_res_dist, 12.0) * 1.8 - pos_250 * 0.25
    r0_bonus = seal_pure.astype(float) * 5.0 + (zt_cnt25_prev >= 1.0).astype(float) * 3.0 + (mass_rev | smi_turn).astype(float) * 3.5
    r0_arr = np.round(r0_base + r0_bonus, 1)

    sig_map = {
        "EXT1_STP": sig_ext1_stp, "EXT2_ALPHA": sig_ext2_alpha, "EXT3_GOSTK": sig_ext3_gostk,
        "P1_BASE": sig_p1_base, "P1_FUSED": sig_p1_fused,
        "P2_BASE": sig_p2_base, "P2_FUSED": sig_p2_fused,
        "P3_BASE": sig_p3_base, "P3_FUSED": sig_p3_fused,
        "P4_BASE": sig_p4_base, "P4_FUSED": sig_p4_fused,
        "S1A_BASE": sig_s1a_base, "S1A_FUSED": sig_s1a_fused,
        "VETO_PRESS": sig_veto_press, "VETO_ROTTEN": sig_veto_rotten,
    }

    # 提取最新收盘日(T_last)各模型真实选出的股票名单
    last_i = n - 1
    latest_picks = []
    if last_i >= 65:
        c_last = float(C_raw[last_i])
        d_last = str(dates[last_i])
        for pk in MAIN_POOLS:
            if bool(sig_map[pk][last_i]):
                cfg_p = POOL_ENTRY_CFG[pk]
                lo_px = round(c_last * (1.0 + cfg_p["lo"] / 100.0), 2)
                hi_px = round(c_last * (1.0 + cfg_p["hi"] / 100.0), 2)
                latest_picks.append({
                    "p": pk, "c": code, "nm": name, "dt": d_last,
                    "cl": round(c_last, 2), "pct": round(float(pct[last_i]), 2),
                    "tn": round(float(turn[last_i]), 1), "r0": float(r0_arr[last_i]),
                    "res": round(float(eff_res_dist[last_i]), 1),
                    "band": f"{lo_px:.2f}~{hi_px:.2f}",
                    "ls": 1 if is_loss else 0,
                })

    events = []
    k_counts = {"P2_BASE": {}, "P4_BASE": {}}
    yrs_seen = set(d[:4] for d in dates if len(d) >= 4)
    ls_flag = 1 if is_loss else 0

    for pk in ALL_POOLS:
        cfg = POOL_ENTRY_CFG[pk]
        idxs = np.where(sig_map[pk])[0]
        for i in idxs:
            t1 = int(i) + 1
            if t1 >= n - 1:
                continue
            d_t1 = dates[t1]
            if d_t1 < "2020-01-01":
                continue
            if bool(one_word_up[t1]):
                continue
            try:
                dt_obj = datetime.date.fromisoformat(d_t1[:10])
                iso_dow = dt_obj.isoweekday()
            except Exception:
                continue
            if iso_dow not in cfg["wds"]:
                continue
            op_pct = float(open_pct[t1])
            if pk in k_counts and (cfg["lo"] <= op_pct <= cfg["hi"]):
                k_counts[pk][d_t1] = k_counts[pk].get(d_t1, 0) + 1
            if not (cfg["lo"] <= op_pct <= cfg["hi"]):
                continue
            buy_px = float(O[t1])
            if buy_px <= 0:
                continue
            tm_flag = 1 if ((dt_obj.month == 1 and dt_obj.day >= 18) or (dt_obj.month == 4 and dt_obj.day >= 12)) else 0
            res_list = []
            for ex_cfg in EXIT_PROFILES:
                r1, r2, hd, ex_idx = simulate_exit_one(O, H, L, C, ma5, zt, dt_ow, t1, buy_px, ex_cfg)
                res_list.append([r1, r2, hd, dates[ex_idx]])
            events.append({
                "p": pk, "c": code, "ed": d_t1, "r0": float(r0_arr[i]),
                "wd": iso_dow, "ls": ls_flag, "tm": tm_flag, "ex": res_list,
            })

    return {
        "bars": n,
        "years": sorted(yrs_seen),
        "events": events,
        "k_counts": k_counts,
        "latest_picks": latest_picks,
    }


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0, workers=28):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 独立新测试链启动分片 {shard_idx}/{shard_total} | 双轨复权 + 三模型选股直出 + 6年实证...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS_FETCH)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_q = []
    loss_cnt = 0
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        code = str(q.get("code", "")).strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not (code.startswith("60") or code.startswith("00")):
            continue
        if bool(q.get("is_loss")):
            loss_cnt += 1
        valid_q.append(q)

    valid_q.sort(key=lambda x: str(x.get("code", "")))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    my_q = [q for idx, q in enumerate(valid_q) if (idx % shard_total) == shard_idx]
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板(含财报亏{loss_cnt}只)共 {len(valid_q)} 只 -> 本片处理 {len(my_q)} 只", flush=True)

    all_events = []
    all_latest_picks = []
    k_counts = {"P2_BASE": {}, "P4_BASE": {}}
    yr_stock_cnt = {}
    total_bars = 0
    ok_stocks = 0

    def _one(q):
        try:
            df_qfq, _, _ = v98.fetch_daily_kline(q["symbol"], days=DAYS_FETCH, qfq=True)
            if df_qfq is None or df_qfq.empty or len(df_qfq) < 120:
                return None
            df_raw, _, _ = v98.fetch_daily_kline(q["symbol"], days=DAYS_FETCH, qfq=False)
            raw_map = {}
            if df_raw is not None and (not df_raw.empty):
                for r_row in df_raw.itertuples(index=False):
                    raw_map[str(r_row.date)] = (float(r_row.open), float(r_row.high), float(r_row.low), float(r_row.close))
            _, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=DAYS_FETCH)
            return compute_stock_events(
                str(q["code"]).strip(), str(q.get("name", "")), df_qfq, raw_map, peer_map,
                q.get("capital", 1.0), q.get("float_mv", 50.0), bool(q.get("is_loss")), np, pd, v98,
            )
        except Exception:
            return None

    eff_w = max(4, min(int(workers or DEFAULT_WORKERS), 32))
    with ThreadPoolExecutor(max_workers=eff_w) as ex:
        futs = [ex.submit(_one, q) for q in my_q]
        for fut in as_completed(futs):
            out = fut.result()
            if not out:
                continue
            ok_stocks += 1
            total_bars += out["bars"]
            for y in out["years"]:
                if "2020" <= y <= "2026":
                    yr_stock_cnt[y] = yr_stock_cnt.get(y, 0) + 1
            all_events.extend(out["events"])
            all_latest_picks.extend(out.get("latest_picks") or [])
            for pk, dmap in out["k_counts"].items():
                for dk, cnt in dmap.items():
                    k_counts[pk][dk] = k_counts[pk].get(dk, 0) + cnt

    elapsed = round(time.time() - t0, 1)
    payload = {
        "version": VERSION_TAG,
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "ok_stocks": ok_stocks,
        "total_bars": total_bars,
        "yr_stock_cnt": yr_stock_cnt,
        "elapsed_s": elapsed,
        "k_counts": k_counts,
        "latest_picks": all_latest_picks,
        "events": all_events,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条历史事件 / 最新选股{len(all_latest_picks)}条 / {elapsed}s", flush=True)
    return out_path


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, "**", "shard_*.json"), recursive=True))
    if not cand_files:
        cand_files = sorted(glob.glob(os.path.join(shards_dir, "shard_*.json")))
    if not cand_files:
        raise FileNotFoundError(f"未在 {shards_dir} 下找到任何 shard_*.json 分片文件！")

    # 跨任务零干扰护航：若检测到在途旧版 backtest_v18_wide 分片，自动原样转发合并，绝不破坏旧任务！
    with open(cand_files[0], "r", encoding="utf-8") as fp0:
        head_meta = json.load(fp0)
    shard_ver = str(head_meta.get("version") or "")
    if not shard_ver.startswith("V42"):
        print(f"🛡️ 检测到旧测试链分片 ({shard_ver})，自动转发至 backtest_v18_wide 合并输出...", flush=True)
        import backtest_v18_wide as legacy_bt
        return legacy_bt.merge_shards_and_report(shards_dir, out_path)

    total_stocks = 0
    total_bars = 0
    max_elapsed = 0.0
    yr_cnt = {}
    k_total = {"P2_BASE": {}, "P4_BASE": {}}
    all_events = []
    all_latest_picks = []

    for fp_path in cand_files:
        with open(fp_path, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        total_stocks += int(d.get("ok_stocks") or 0)
        total_bars += int(d.get("total_bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed_s") or 0.0))
        for y, c in (d.get("yr_stock_cnt") or {}).items():
            yr_cnt[y] = yr_cnt.get(y, 0) + int(c)
        for pk, dmap in (d.get("k_counts") or {}).items():
            tgt = k_total.setdefault(pk, {})
            for dk, cnt in dmap.items():
                tgt[dk] = tgt.get(dk, 0) + int(cnt)
        all_events.extend(d.get("events") or [])
        all_latest_picks.extend(d.get("latest_picks") or [])

    def _extract_trades(pool_key, ex_idx, extra_filter=None):
        cfg = POOL_ENTRY_CFG[pool_key]
        need_k = int(cfg["need_k"])
        k_ref = cfg.get("k_ref")
        kmap = k_total.get(k_ref, {}) if k_ref else {}
        out = []
        for ev in all_events:
            if ev["p"] != pool_key:
                continue
            if need_k > 0 and kmap.get(ev["ed"], 0) < need_k:
                continue
            if extra_filter is not None and not extra_filter(ev):
                continue
            ex_row = ev["ex"][ex_idx]
            out.append({
                "p": pool_key, "c": ev["c"], "ed": ev["ed"], "xd": ex_row[3],
                "r0": ev["r0"], "r1": ex_row[0], "r2": ex_row[1],
                "d": ex_row[2], "wd": ev["wd"], "ls": ev.get("ls", 0), "tm": ev.get("tm", 0),
            })
        return out

    lines = []
    W = 150
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 独立新测试链（零覆盖原版）· 三大外部选股模型 vs 现行V41 vs V42提纯融合 全主板6年实盘总战报")
    yr_str = " | ".join(f"{y}:{yr_cnt[y]}股" for y in sorted(yr_cnt.keys()))
    lines.append(f"生成时间：{bj_now_str()} | 合并分片：{len(cand_files)}片 | 全主板覆盖(含财报亏warn_only)：{total_stocks}只 | 日K总量：{total_bars:,}根 | 最慢分片：{max_elapsed:.1f}s")
    lines.append(f"年度覆盖：{yr_str}")
    lines.append(f"打假红线：双轨复权(fqt=0分币涨跌停/跳空 + fqt=1固定对数因果筹码) | 历史ST期屏蔽 | 一字板禁买/一字跌停顺延 | 1x真实摩擦({FEE_1X_NORM}%/{FEE_1X_STOP}%) & 2x魔鬼摩擦({FEE_2X_NORM}%/{FEE_2X_STOP}%)")
    lines.append("=" * W)

    # 模块零：最新收盘截面真实选出股票清单
    max_pick_dt = max((x["dt"] for x in all_latest_picks), default="无")
    latest_only = [x for x in all_latest_picks if x["dt"] == max_pick_dt]
    lines.append("")
    lines.append(f"🎯 【模块零 · 最新收盘截面 ({max_pick_dt}) 三大外部模型 & V42融合系统真实选出主板股票清单（按R0安全分排序 Top12）】")
    for show_pk in ["EXT1_STP", "EXT2_ALPHA", "EXT3_GOSTK", "P1_FUSED", "P2_FUSED", "P3_FUSED", "P4_FUSED", "S1A_FUSED"]:
        p_hits = sorted([x for x in latest_only if x["p"] == show_pk], key=lambda z: z["r0"], reverse=True)
        if not p_hits:
            lines.append(f"• {POOL_ENTRY_CFG[show_pk]['cn']:<15} (共  0只): 当日收盘无满足严苛门槛标的")
        else:
            top_s = " | ".join(
                f"{x['c']} {x['nm']}({'⚠️亏 ' if x['ls'] else ''}收{x['cl']} 涨{x['pct']:+.1f}% 换{x['tn']}% 距压{x['res']}% R0={x['r0']} 次日带[{x['band']}])"
                for x in p_hits[:12]
            )
            lines.append(f"• {POOL_ENTRY_CFG[show_pk]['cn']:<15} (共{len(p_hits):>3}只): {top_s}")

    default_ex_map = {
        "EXT1_STP": "PLAIN_3D", "EXT2_ALPHA": "PLAIN_3D", "EXT3_GOSTK": "SW5_MA5_H35",
        "P1_BASE": "E4_2D_TP5", "P1_FUSED": "E4_2D_TP5",
        "P2_BASE": "SW5_MA5_H35", "P2_FUSED": "SW5_MA5_H35",
        "P3_BASE": "SW5_MA5_H35", "P3_FUSED": "SW5_MA5_H35",
        "P4_BASE": "SW5_MA5_H35", "P4_FUSED": "SW5_MA5_H35",
        "S1A_BASE": "SW5_MA5_H35", "S1A_FUSED": "SW5_MA5_H35",
        "VETO_PRESS": "E4_2D_TP5", "VETO_ROTTEN": "E4_2D_TP5",
    }

    lines.append("")
    lines.append("🔥 【模块一 · 外部三模型 vs 现行V41基线 vs V42融合增强 6~7年全矩阵对比（训练<=2023 vs 样本外盲测2024~2026）】")
    hdr1 = f"{'策略池':<16} | {'退出纪律':<13} | {'样本':>5} | {'1x胜(W下)':>11} | {'1x均盈':>6} | {'1xPF':>4} | {'训<=23均':>7} | {'盲24-26胜/均':>13} | {'2x均盈':>6} | {'深套≥8%':>6} | {'3仓总盈':>8} | {'3仓回撤':>7} | {'卡玛':>5} | {'正年':>4}"
    lines.append(hdr1)
    lines.append("-" * len(hdr1))

    pool_grid = {}
    for pk in ALL_POOLS:
        pool_grid[pk] = {}
        for ei, ex_cfg in enumerate(EXIT_PROFILES):
            trs = _extract_trades(pk, ei)
            st1 = calc_stats_pure(trs, "r1")
            st2 = calc_stats_pure(trs, "r2")
            pf3 = sim_portfolio_pure(trs, slots=3, key_ret="r1")
            pf2 = sim_portfolio_pure(trs, slots=2, key_ret="r1")
            pf3_2x = sim_portfolio_pure(trs, slots=3, key_ret="r2")
            pool_grid[pk][ex_cfg["key"]] = {"ex": ex_cfg, "st1": st1, "st2": st2, "pf3": pf3, "pf2": pf2, "pf3_2x": pf3_2x, "trs": trs}

    for pk in MAIN_POOLS:
        cand_keys = [default_ex_map[pk]]
        for k_alt in ("E4_2D_TP5", "SW5_MA5_H35", "SW8_MA5_H35"):
            if k_alt not in cand_keys:
                cand_keys.append(k_alt)
        for ex_k in cand_keys:
            rec = pool_grid[pk][ex_k]
            st1, st2, pf3 = rec["st1"], rec["st2"], rec["pf3"]
            bl_str = f"{st1['bl_win']:>4.1f}%/{st1['bl_avg']:>+5.2f}"
            lines.append(
                f"{POOL_ENTRY_CFG[pk]['cn']:<15} | {ex_k:<13} | {st1['n']:>5} | "
                f"{st1['win']:>4.1f}%({st1['wlo']:>4.1f}) | {st1['avg']:>+6.2f} | {st1['pf']:>4.2f} | "
                f"{st1['tr_avg']:>+7.2f} | {bl_str:>13} | {st2['avg']:>+6.2f} | {st1['deep8']:>5.1f}% | "
                f"{pf3['tot']:>+7.1f}% | {pf3['dd']:>+6.1f}% | {pf3['calmar']:>5.2f} | {pf3['pos_y']:>4}"
            )
        lines.append("-" * len(hdr1))

    lines.append("")
    lines.append("🔬 【模块二 · 逐线融合净增益 & 反事实风控排雷打假账单（验证提纯因子真伪 · 淘汰拖后腿因子）】")
    for base_k, fuse_k, ex_k in [
        ("P1_BASE", "P1_FUSED", "E4_2D_TP5"),
        ("P2_BASE", "P2_FUSED", "SW5_MA5_H35"),
        ("P3_BASE", "P3_FUSED", "SW5_MA5_H35"),
        ("P4_BASE", "P4_FUSED", "SW5_MA5_H35"),
        ("S1A_BASE", "S1A_FUSED", "SW5_MA5_H35"),
    ]:
        rb = pool_grid[base_k][ex_k]
        rf = pool_grid[fuse_k][ex_k]
        d_win = round(rf["st1"]["win"] - rb["st1"]["win"], 1)
        d_avg = round(rf["st1"]["avg"] - rb["st1"]["avg"], 2)
        d_bl = round(rf["st1"]["bl_avg"] - rb["st1"]["bl_avg"], 2)
        lines.append(
            f"• {POOL_ENTRY_CFG[base_k]['cn']} -> {POOL_ENTRY_CFG[fuse_k]['cn']} [{ex_k}]: "
            f"样本 {rb['st1']['n']}->{rf['st1']['n']} | 胜率 {rb['st1']['win']}%->{rf['st1']['win']}% ({d_win:+.1f}pp) | "
            f"单笔均盈 {rb['st1']['avg']:+.2f}%->{rf['st1']['avg']:+.2f}% ({d_avg:+.2f}%) | "
            f"24-26盲测均盈 {rb['st1']['bl_avg']:+.2f}%->{rf['st1']['bl_avg']:+.2f}% ({d_bl:+.2f}%) | "
            f"3仓回撤 {rb['pf3']['dd']}%->{rf['pf3']['dd']}%"
        )
    for vk in ("VETO_PRESS", "VETO_ROTTEN"):
        rv = pool_grid[vk]["E4_2D_TP5"]["st1"]
        lines.append(
            f"• ⛔ 反事实被拒池 [{POOL_ENTRY_CFG[vk]['cn']}] 若强行买入(E4): 样本N={rv['n']} | 胜率仅 {rv['win']}% | 单笔均盈 {rv['avg']:+.2f}% (24-26盲测:{rv['bl_avg']:+.2f}%) | 深套≥8%占比 {rv['deep8']}%"
        )

    lines.append("")
    lines.append("⚔️ 【模块三 · 9大选股系统 T+1 锁槽账户复利大对决（无杠杆3仓 & 2仓 · 1x真实摩擦 vs 2x魔鬼摩擦 · 2020~2026逐年净值）】")
    weapons = [
        ("W1_外部模型1_短线多头原版",      [("EXT1_STP",   "PLAIN_3D",    1)], None),
        ("W2_外部模型2_Alpha静默首板",     [("EXT2_ALPHA", "PLAIN_3D",    1)], None),
        ("W3_外部模型3_GoStock拐点",       [("EXT3_GOSTK", "SW5_MA5_H35", 1)], None),
        ("W4_现行V41四线基线全系",         [("P1_BASE",  "E4_2D_TP5", 5), ("P2_BASE",  "SW5_MA5_H35", 4), ("P3_BASE",  "SW5_MA5_H35", 2), ("P4_BASE",  "SW5_MA5_H35", 1)], None),
        ("W5_V42三家融合四线全系",         [("P1_FUSED", "E4_2D_TP5", 5), ("P2_FUSED", "SW5_MA5_H35", 4), ("P3_FUSED", "SW5_MA5_H35", 2), ("P4_FUSED", "SW5_MA5_H35", 1)], None),
        ("W6_V42融合铁血双剑(P1+P2)",      [("P1_FUSED", "E4_2D_TP5", 5), ("P2_FUSED", "SW5_MA5_H35", 4)], None),
        ("W7_V42融合双剑+四核精锐S1A",     [("P1_FUSED", "E4_2D_TP5", 5), ("P2_FUSED", "SW5_MA5_H35", 4), ("S1A_FUSED", "SW5_MA5_H35", 3)], None),
        ("W8_V42融合+波段SW8骑龙版",       [("P1_FUSED", "E4_2D_TP5", 5), ("P2_FUSED", "SW8_MA5_H35", 4), ("S1A_FUSED", "SW8_MA5_H35", 3), ("P3_FUSED", "SW8_MA5_H35", 2)], None),
        ("W9_V42融合(若剔除财报亏对照)",   [("P1_FUSED", "E4_2D_TP5", 5), ("P2_FUSED", "SW5_MA5_H35", 4), ("S1A_FUSED", "SW5_MA5_H35", 3)], lambda x: x.get("ls", 0) == 0),
    ]

    w7_all_trs = []
    summary_weapon_lines = []
    for wname, specs, flt_fn in weapons:
        merged_trs = []
        prio_map = {}
        for pk, ex_k, pr in specs:
            prio_map[pk] = pr
            src_trs = pool_grid[pk][ex_k]["trs"]
            if flt_fn is not None:
                src_trs = [x for x in src_trs if flt_fn(x)]
            merged_trs.extend(src_trs)
        if wname == "W7_V42融合双剑+四核精锐S1A":
            w7_all_trs = list(merged_trs)
        pfn = lambda x, pm=prio_map: (pm.get(x["p"], 0), x["r0"])
        pf3 = sim_portfolio_pure(merged_trs, slots=3, key_ret="r1", prio_fn=pfn)
        pf2 = sim_portfolio_pure(merged_trs, slots=2, key_ret="r1", prio_fn=pfn)
        pf3_2x = sim_portfolio_pure(merged_trs, slots=3, key_ret="r2", prio_fn=pfn)
        st1 = calc_stats_pure(merged_trs, "r1")
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in sorted(pf3["yearly"].items()))
        lines.append(
            f"• {wname:<28} | 实盘成交{pf3['exec_n']:>4}笔(实胜{pf3['exec_win']:>4.1f}%/池胜{st1['win']:>4.1f}%·盲胜{st1['bl_win']:>4.1f}%) | "
            f"3仓总盈{pf3['tot']:>+7.1f}% (年化{pf3['ann']:>+5.1f}% 回撤{pf3['dd']:>+6.1f}% 卡玛{pf3['calmar']:>4.2f} {pf3['pos_y']}年正 连亏{pf3['max_ls']}) || "
            f"2仓{pf2['tot']:>+7.1f}%(回撤{pf2['dd']:>+6.1f}%) || 2x摩擦3仓{pf3_2x['tot']:>+7.1f}%"
        )
        lines.append(f"    └─ 3仓逐年净值：{yr_s}")
        summary_weapon_lines.append(
            f"- **{wname}**：3仓总盈 `{pf3['tot']:+.1f}%`（年化 `{pf3['ann']:+.1f}%` · 回撤 `{pf3['dd']}%` · 卡玛 `{pf3['calmar']}` · `{pf3['pos_y']}`年正 · 24-26盲测胜率 `{st1['bl_win']}%`）"
        )

    lines.append("")
    lines.append("🛡️ 【模块四 · ⚠️财报亏 warn_only 分层实证（正常盈利股 vs 常态月财报亏股 vs 1月下/4月中下雷窗财报亏股）】")
    tr_norm = [x for x in w7_all_trs if x.get("ls", 0) == 0]
    tr_loss_ok = [x for x in w7_all_trs if x.get("ls", 0) == 1 and x.get("tm", 0) == 0]
    tr_loss_tm = [x for x in w7_all_trs if x.get("ls", 0) == 1 and x.get("tm", 0) == 1]
    for lbl, sub in [
        ("正常盈利主板股 (ls=0)", tr_norm),
        ("⚠️财报亏股·非财报雷月 (warn_only)", tr_loss_ok),
        ("⚠️财报亏股·1月下/4月中下雷窗", tr_loss_tm),
    ]:
        s_sub = calc_stats_pure(sub, "r1")
        lines.append(
            f"• {lbl:<32} | 样本N={s_sub['n']:>4} | 1x胜率 {s_sub['win']:>4.1f}% (W下界{s_sub['wlo']:>4.1f}%) | "
            f"均盈 {s_sub['avg']:>+6.2f}% | 24-26盲测均盈 {s_sub['bl_avg']:>+6.2f}% | 深套≥8%={s_sub['deep8']:>4.1f}% | 最惨={s_sub['worst']:>+5.1f}%"
        )

    lines.append("")
    lines.append("=" * W)
    lines.append("✅ V42.0 独立新测试链 (backtest_6y.py) 全主板6~7年回测完成！原有 backtest_v18_wide.py 毫发无损。请点驾驶舱「📋 一键复制战报」发回定案！")
    report_txt = "\n".join(lines)

    seen_abs = set()
    for target_p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, NEWCHAIN_REPORT_OUT):
        ap = os.path.abspath(target_p)
        if ap in seen_abs:
            continue
        seen_abs.add(ap)
        t_dir = os.path.dirname(ap)
        if t_dir:
            os.makedirs(t_dir, exist_ok=True)
        with open(ap, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_lines = [
        f"## 📊 {VERSION_TAG} 独立新测试链（零覆盖）· 三模型选股清单 + 6年全主板回测摘要",
        f"- 生成时间：{bj_now_str()} | 最新选股截面：`{max_pick_dt}` | 合并分片：{len(cand_files)}片 | 全主板覆盖：{total_stocks}只 | 日K总量：{total_bars:,}根",
        "",
        "### ⚔️ 9大选股系统 3仓锁槽战绩速览",
    ] + summary_weapon_lines
    summary_txt = "\n".join(summary_lines) + "\n"
    for sum_p in ("docs/backtest_t1_6y_summary.txt", "backtest_t1_6y_summary.txt"):
        s_dir = os.path.dirname(os.path.abspath(sum_p))
        if s_dir:
            os.makedirs(s_dir, exist_ok=True)
        with open(sum_p, "w", encoding="utf-8") as fp:
            fp.write(summary_txt)

    print(report_txt, flush=True)
    return report_txt


def parse_args():
    p = argparse.ArgumentParser(description="V42.0 独立新测试链 20分片全主板6年回测引擎")
    p.add_argument("--shard-idx", "--shard", dest="shard_idx", type=int, default=None)
    p.add_argument("--shard-total", "--shards", dest="shard_total", type=int, default=20)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--merge", action="store_true")
    p.add_argument("--shards-dir", "--out-dir", dest="shards_dir", type=str, default=DEFAULT_SHARDS_DIR)
    p.add_argument("--out", "--report", dest="out_path", type=str, default=DEFAULT_REPORT_OUT)
    p.add_argument("--max-stocks", type=int, default=int(os.environ.get("BT_MAX_STOCKS", "0")))
    args, _unknown = p.parse_known_args()
    if args.shard_idx is None and os.environ.get("SHARD_IDX", "").strip() != "":
        args.shard_idx = int(os.environ["SHARD_IDX"])
    if os.environ.get("SHARD_TOTAL", "").strip() != "":
        args.shard_total = int(os.environ["SHARD_TOTAL"])
    return args


def main():
    args = parse_args()
    if args.merge:
        merge_shards_and_report(args.shards_dir, args.out_path)
    elif args.shard_idx is not None:
        run_shard_worker(args.shard_idx, args.shard_total, args.shards_dir, max_stocks=args.max_stocks, workers=args.workers)
    else:
        run_shard_worker(0, 1, args.shards_dir, max_stocks=args.max_stocks, workers=args.workers)
        merge_shards_and_report(args.shards_dir, args.out_path)


if __name__ == "__main__":
    main()
