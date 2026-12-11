#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V36.9 29人委员会 · 25号数学专家全主板 6~7 年「全可能性笛卡尔积穷举」20分片极速回测引擎
- 100% 兼容仓库现有 20 分片并发工作流：
    * 分片模式：python backtest_v18_wide.py --shard-idx 0 --shard-total 20
    * 合并模式：python backtest_v18_wide.py --merge --shards-dir bt_wide_shards --out backtest_t1_6y_report.txt
    * 单机模式：python backtest_v18_wide.py（不带 --shard-idx/--merge 时自动单机全跑）
- 合并模式(--merge) 100% 纯 Python 标准库零第三方依赖（无需 numpy/pandas/requests）
- 严格零未来函数（Strict Causal）：每根 T0 仅用 <= T0 历史数据；T+1 竞价严格按开盘价 O[t+1] 判定买带与全市场共振 K；T+2 起按严格 OHLC 保守顺序（先止损后止盈）执行
- 全可能性穷举矩阵：
    * 7 大选股池：P1首板低开 / P2跳空圣杯(含周四五低换极品细分) / P3圣杯钻石 / P4四核起势 / S1A四核1级精锐 / S1B四核2级正交启 / PRE_LAUNCH预启动池
    * 4 种买入区间：标准低吸带(IN_BAND) / 更深甜区(DEEP_SWEET) / 砸穿下沿接飞刀(BELOW_FLOOR) / 高于买带追红高开(CHASE_HIGH)
    * 12 种退出策略：现行E4/E3快刀(3种) · 严损小波段与卖半骑龙(5种) · 不设-3%损/纯无止损扛大跌(4种)
    * 双重摩擦压测：1x真实摩擦(正常0.26%/止损0.33%) vs 2x魔鬼摩擦(正常0.50%/止损0.65%)
    * 样本内外切分：训练期(<=2023) vs 样本外盲测(2024~2026) + 无杠杆 3仓/2仓锁槽复利与分年收益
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

VERSION_TAG = "V36.9_ALL_POSSIBILITIES_20SHARD"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"

FEE_1X_NORM = 0.26
FEE_1X_STOP = 0.33
FEE_2X_NORM = 0.50
FEE_2X_STOP = 0.65

EXIT_PROFILES = [
    {"key": "E4_2D_TP5",     "grp": "快刀基线", "cn": "现行E4·2日(+5%盈/竞+2.5%/收-3%砍/-6.5%核)", "max_d": 2,  "auc_tp": 2.5, "tp": 5.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "E4_2D_TP4",     "grp": "快刀基线", "cn": "稳健E4·2日(+4%盈/竞+2.0%/收-3%砍/-6.5%核)", "max_d": 2,  "auc_tp": 2.0, "tp": 4.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "E3_2D_W45",     "grp": "快刀基线", "cn": "现行E3·2日(+4.5%盈/竞+2.0%/-4.5%宽损)",     "max_d": 2,  "auc_tp": 2.0, "tp": 4.5,  "hard_stop": -4.5, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SW3_S3_TP7",    "grp": "严损波段", "cn": "3日短波段(收-3%砍/-6.5%核/+7%止盈)",        "max_d": 3,  "auc_tp": 5.5, "tp": 7.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SW5_S3_TP8",    "grp": "严损波段", "cn": "5日小波段(收-3%砍/-6.5%核/+8%止盈)",        "max_d": 5,  "auc_tp": 6.5, "tp": 8.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SW5_MA5_H35",   "grp": "卖半骑龙", "cn": "5日骑龙(+3.5%卖半保本·余半破5日线/-3%砍)",  "max_d": 5,  "auc_tp": 7.0, "tp": 12.0, "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "SW8_S4_TP12",   "grp": "严损波段", "cn": "8日中波段(收-4%砍/-7.0%核/+12%止盈)",       "max_d": 8,  "auc_tp": 8.0, "tp": 12.0, "hard_stop": -7.0, "close_stop": -4.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SW10_MA5_H35",  "grp": "卖半骑龙", "cn": "10日骑龙(+3.5%卖半保本·余半破5日线/-3.5%砍)","max_d": 10, "auc_tp": 8.0, "tp": 18.0, "hard_stop": -7.0, "close_stop": -3.5, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "HOLD5_S8_TP8",  "grp": "扛跌对照", "cn": "5日扛跌底线(-8%硬损/+8%盈·不设-3%砍)",      "max_d": 5,  "auc_tp": 7.0, "tp": 8.0,  "hard_stop": -8.0, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD5_NOSTOP",  "grp": "扛跌对照", "cn": "5日纯硬扛(无止损/+8%止盈·满5日清)",         "max_d": 5,  "auc_tp": 7.0, "tp": 8.0,  "hard_stop": None, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD10_S8_TP10","grp": "扛跌对照", "cn": "10日扛跌底线(-8%硬损/+10%盈·不设-3%砍)",    "max_d": 10, "auc_tp": 8.0, "tp": 10.0, "hard_stop": -8.0, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD10_NOSTOP", "grp": "扛跌对照", "cn": "10日纯硬扛(无止损/+10%止盈·满10日清)",      "max_d": 10, "auc_tp": 8.0, "tp": 10.0, "hard_stop": None, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
]
EXIT_KEYS = [x["key"] for x in EXIT_PROFILES]

POOL_ENTRY_CFG = {
    "P1_ZT_LOW":  {"cn": "P1首板低开", "lo": -4.5, "hi": -1.0, "sweet_lo": -4.5, "sweet_hi": -2.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "limit_dip": None},
    "P2_GAP_K3":  {"cn": "P2跳空圣杯", "lo": -3.5, "hi":  0.0, "sweet_lo": -3.0, "sweet_hi": -0.5, "wds": {2, 3, 4, 5},    "need_k": 3, "limit_dip": None},
    "P3_GRAIL_D": {"cn": "P3圣杯钻石", "lo": -2.8, "hi": -1.0, "sweet_lo": -2.8, "sweet_hi": -1.5, "wds": {4, 5},          "need_k": 0, "limit_dip": None},
    "P4_QUAD_K3": {"cn": "P4四核起势", "lo": -3.5, "hi":  0.5, "sweet_lo": -3.5, "sweet_hi": -0.5, "wds": {1, 2, 3, 4, 5}, "need_k": 3, "limit_dip": None},
    "S1A_ELITE":  {"cn": "四核1级精锐","lo": -3.5, "hi":  1.0, "sweet_lo": -3.5, "sweet_hi": -0.5, "wds": {1, 2, 3, 4},    "need_k": 0, "limit_dip": None},
    "S1B_ORTHO":  {"cn": "四核2级正交","lo": -3.5, "hi": -0.8, "sweet_lo": -3.5, "sweet_hi": -1.5, "wds": {1, 2, 3, 4},    "need_k": 0, "limit_dip": -1.2},
    "PRE_LAUNCH": {"cn": "预启动池",   "lo": -3.5, "hi":  0.5, "sweet_lo": -3.5, "sweet_hi": -1.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "limit_dip": None},
}
POOL_ORDER = ["P1_ZT_LOW", "P2_GAP_K3", "S1A_ELITE", "P3_GRAIL_D", "P4_QUAD_K3", "S1B_ORTHO", "PRE_LAUNCH"]
ENTRY_MODES = ("IN_BAND", "DEEP_SWEET", "BELOW_FLOOR", "CHASE_HIGH")
ENTRY_MODE_CN = {
    "IN_BAND":     "标准低吸带内",
    "DEEP_SWEET":  "更深低吸甜区",
    "BELOW_FLOOR": "砸穿下沿接飞刀",
    "CHASE_HIGH":  "高于买带追红高",
}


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
            "deep8": 0.0, "worst": 0.0, "dip4_n": 0, "dip4_rev": 0.0,
            "tr_n": 0, "tr_avg": 0.0, "bl_n": 0, "bl_avg": 0.0, "avg_d": 0.0,
        }
    wins = 0
    s_ret = 0.0
    s_pos = 0.0
    s_neg = 0.0
    deep8_n = 0
    worst = 999.0
    dip4_n = 0
    dip4_win = 0
    tr_n = 0
    tr_sum = 0.0
    bl_n = 0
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
        if it["dip4"]:
            dip4_n += 1
            if r > 0.0:
                dip4_win += 1
        yr = it["ed"][:4]
        if yr <= "2023":
            tr_n += 1
            tr_sum += r
        else:
            bl_n += 1
            bl_sum += r

    pf = (s_pos / s_neg) if s_neg > 1e-9 else (99.0 if s_pos > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lo(wins, n), 1),
        "avg": round(s_ret / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "deep8": round(deep8_n / n * 100.0, 1),
        "worst": round(worst if worst < 900.0 else 0.0, 1),
        "dip4_n": dip4_n,
        "dip4_rev": round((dip4_win / dip4_n * 100.0) if dip4_n > 0 else 0.0, 1),
        "tr_n": tr_n,
        "tr_avg": round((tr_sum / tr_n) if tr_n > 0 else 0.0, 2),
        "bl_n": bl_n,
        "bl_avg": round((bl_sum / bl_n) if bl_n > 0 else 0.0, 2),
        "avg_d": round(s_days / n, 1),
    }


def sim_portfolio_pure(items, slots=3, key_ret="r1", prio_fn=None):
    if not items:
        return {"tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "pos_y": "0/0", "yearly": {}, "exec_n": 0, "max_ls": 0}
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
    cur_ls = 0
    max_ls = 0

    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq
        still = []
        for xd, rp, w in active:
            if xd <= d:
                eq *= (1.0 + w * (rp / 100.0))
                if rp <= 0.0:
                    cur_ls += 1
                    if cur_ls > max_ls:
                        max_ls = cur_ls
                else:
                    cur_ls = 0
            else:
                still.append((xd, rp, w))
        active = still

        free = slots - len(active)
        if free > 0 and d in by_ed:
            cands = by_ed[d]
            if prio_fn is not None:
                cands = sorted(cands, key=prio_fn, reverse=True)
            else:
                cands = sorted(cands, key=lambda x: x["r0"], reverse=True)
            for c in cands[:free]:
                active.append((c["xd"], float(c[key_ret]), 1.0 / slots))
                exec_n += 1

        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq

    for xd, rp, w in active:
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
    return {
        "tot": tot, "ann": ann, "dd": round(max_dd, 1), "calmar": calmar,
        "pos_y": f"{pos_cnt}/{len(yearly)}", "yearly": yearly, "exec_n": exec_n, "max_ls": max_ls,
    }


def simulate_exit_one(O, H, L, C, ma5, zt, entry_idx, buy_px, ex_cfg):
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
    max_dd = min(0.0, (float(L[entry_idx]) / buy_px - 1.0) * 100.0)
    d = 1
    while True:
        idx = entry_idx + d
        if idx >= n:
            idx = n - 1
            rem_ret = (float(C[idx]) / buy_px - 1.0) * 100.0
            raw = (0.5 * half_ret + 0.5 * rem_ret) if half_done else rem_ret
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), max(1, idx - entry_idx), (max_dd <= -4.0), idx

        o_r = (float(O[idx]) / buy_px - 1.0) * 100.0
        h_r = (float(H[idx]) / buy_px - 1.0) * 100.0
        l_r = (float(L[idx]) / buy_px - 1.0) * 100.0
        c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
        if l_r < max_dd:
            max_dd = l_r

        eff_hard = 0.3 if half_done else hard_stop
        if eff_hard is not None and o_r <= eff_hard:
            raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
            return round(raw - FEE_1X_STOP, 3), round(raw - FEE_2X_STOP, 3), d, (max_dd <= -4.0), idx

        if (not half_done) and (auc_tp is not None) and (o_r >= auc_tp):
            return round(o_r - FEE_1X_NORM, 3), round(o_r - FEE_2X_NORM, 3), d, (max_dd <= -4.0), idx

        if eff_hard is not None and l_r <= eff_hard:
            raw = (0.5 * half_ret + 0.5 * eff_hard) if half_done else eff_hard
            return round(raw - FEE_1X_STOP, 3), round(raw - FEE_2X_STOP, 3), d, (max_dd <= -4.0), idx

        if (not half_done) and (split_half is not None) and (h_r >= split_half):
            half_done = True
            half_ret = max(o_r, split_half)

        if (tp_pct is not None) and (h_r >= tp_pct):
            px_r = max(o_r, tp_pct)
            raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, (max_dd <= -4.0), idx

        if (not half_done) and (close_stop is not None) and (c_r <= close_stop):
            return round(c_r - FEE_1X_STOP, 3), round(c_r - FEE_2X_STOP, 3), d, (max_dd <= -4.0), idx

        m5_v = float(ma5[idx])
        if half_done and trail_ma5 and (not math.isnan(m5_v)) and (float(C[idx]) < m5_v) and (not bool(zt[idx])):
            raw = 0.5 * half_ret + 0.5 * c_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, (max_dd <= -4.0), idx

        if d >= max_d:
            if zt_ext and bool(zt[idx]) and d < max_d + 6:
                d += 1
                continue
            raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, (max_dd <= -4.0), idx

        d += 1


def fast_causal_chips_full(O, H, L, C, V, turn_pct, np, bins=100):
    n = len(C)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 20.0, dtype=np.float64)
    ov05 = np.full(n, 15.0, dtype=np.float64)
    ov212 = np.full(n, 18.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    if n < 60:
        return winners, scr, ov05, ov212, peak_up

    valid_l = L[L > 0]
    valid_h = H[H > 0]
    if len(valid_l) == 0 or len(valid_h) == 0:
        return winners, scr, ov05, ov212, peak_up
    lo = float(np.min(valid_l)) * 0.98
    hi = float(np.max(valid_h)) * 1.02
    if hi <= lo * 1.01:
        return winners, scr, ov05, ov212, peak_up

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
        if ci <= 0 or li <= 0 or hi_i <= 0:
            continue
        i_lo = int(max(0, min(bins - 1, math.floor((math.log(max(li, lo)) - log_lo) / log_step))))
        i_hi = int(max(i_lo, min(bins - 1, math.ceil((math.log(min(hi_i, hi)) - log_lo) / log_step))))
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
            idx_c = int(max(0, min(bins - 1, int((math.log(max(ci, lo)) - log_lo) / log_step))))
            winners[i] = float(np.sum(chips[:idx_c + 1])) * inv_tot

            idx_05_lo = int(max(0, min(bins - 1, int((math.log(max(ci * 1.005, lo)) - log_lo) / log_step))))
            idx_05_hi = int(max(idx_05_lo, min(bins - 1, int((math.log(min(ci * 1.05, hi)) - log_lo) / log_step))))
            ov05[i] = float(np.sum(chips[idx_05_lo:idx_05_hi + 1])) * inv_tot

            idx_2_lo = int(max(0, min(bins - 1, int((math.log(max(ci * 1.02, lo)) - log_lo) / log_step))))
            idx_12_hi = int(max(idx_2_lo, min(bins - 1, int((math.log(min(ci * 1.12, hi)) - log_lo) / log_step))))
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


def compute_stock_events(code, name, df, peer_close_map, capital, np, pd, v98):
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

    ref_c1 = v98.ref(C, 1)
    ref_h1 = v98.ref(H, 1)
    safe_c1 = np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001)
    pct = (C - ref_c1) / safe_c1 * 100.0
    open_pct = (O - ref_c1) / safe_c1 * 100.0
    zt_price = np.floor(np.nan_to_num(ref_c1) * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    zt = (C >= zt_price - 1e-4) & (np.abs(C - H) < 1e-4) & (zt_price > 0)
    prev_zt = v98.ref(zt, 1)
    not_one_word = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    touch_fail = (H >= zt_price - 1e-4) & (C < zt_price - 1e-4) & (zt_price > 0)

    fallback_turn = V / max(float(capital or 1.0), 1.0) * 100.0
    turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, fallback_turn)
    ma_v5 = v98.ma(V, 5)
    ma_v20 = v98.ma(V, 20)
    vr5 = V / np.maximum(np.nan_to_num(v98.ref(ma_v5, 1), nan=1.0), 1.0)
    vr20 = V / np.maximum(np.nan_to_num(v98.ref(ma_v20, 1), nan=1.0), 1.0)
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

    amp_diff = np.maximum(H - L, 0.001)
    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (O + H + L + C) * 0.25)
    vwap_hold = C >= vwap
    upper_shd = (H - np.maximum(O, C)) / amp_diff
    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr14 = v98.ma(tr1, 14)
    dev5 = (C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01)

    winner, scr, ov05, ov212, chip_up = fast_causal_chips_full(O, H, L, C, V, turn, np, bins=100)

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
    dc = np.nan_to_num(C - ref_c1, nan=0.0)
    path10 = v98.rsum(np.abs(dc), 10)
    er10 = np.clip(np.nan_to_num(np.where(path10 > 1e-6, (C - v98.ref(C, 10)) / np.maximum(path10, 1e-6), 0.0), nan=0.0), -1.0, 1.0)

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

    liq_v34 = (np.nan_to_num(avg_a20, nan=0.0) >= 5e7) & (A >= 4e7) & (C >= 2.5) & (~bad_risk)
    bars_ok = np.arange(n) >= 65
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    gap_pct = np.where(np.nan_to_num(ref_h1) > 0, (O / np.maximum(np.nan_to_num(ref_h1, nan=0.001), 0.001) - 1.0) * 100.0, 0.0)

    sig_p1 = bars_ok & liq_v34 & zt & not_one_word & (~prev_zt) & (gain60 <= 25.0) & (ov05 <= 15.0) & (turn >= 3.0) & (turn <= 10.0) & (eff_res_dist > 3.0)
    sig_p2 = bars_ok & liq_v34 & (~zt) & (np.nan_to_num(ref_h1) > 0) & (gap_pct >= 1.0) & (L >= ref_h1 * 0.999) & (C >= O * 0.98) & (pos_250 <= 50.0) & (winner <= 70.0) & (ov05 <= 12.0) & (turn >= 2.0) & (turn <= 8.0) & (eff_res_dist > 3.0)
    sig_p3 = bars_ok & liq_v34 & (~zt) & (pos_250 <= 60.0) & (gain60 <= 25.0) & (lights <= 4) & (pct >= -4.0) & (pct <= 4.0) & (ov05 <= 10.0) & (scr >= 14.0) & (ret5d >= -5.0) & (ret5d <= 5.0) & (eff_res_dist > 3.0)
    sig_p4 = bars_ok & liq_v34 & (~zt) & (~big_press) & (C > O) & vwap_hold & abv_short & (pos_250 <= 60.0) & (gain60 < 38.0) & (pct >= 3.0) & (pct <= 8.5) & (scr >= 14.0) & (lights >= 3) & (lights <= 4) & (vr5 >= 1.05) & (vr5 <= 2.00) & (turn >= 2.0) & (turn <= 6.0) & (eff_res_dist > 3.0)

    _qi_m = (pos_250 <= 55.0) & (gain60 < 35.0) & (winner <= 70.0) & (scr <= 15.0) & (lights >= 3) & (lights <= 4) & (C > O) & vwap_hold & (pct >= 3.6) & (pct <= 9.5) & (turn >= 2.0) & (vr5 >= 1.15) & (vr5 < 2.0) & (upper_shd < 0.20) & abv_short
    _qi_zj = (zj_flow > v98.ref(zj_flow, 1)) & ((zj_flow > zj_ma) | (zj_flow >= 0.0)) & (net_flow >= 0.18)
    _qi_rs = peer_valid & (alpha_id >= 1.0) & (rs_peer > v98.ref(rs_peer, 1))
    _qi_cnt = _qi_m.astype(int) + (_qi_m & _qi_zj).astype(int) + (_qi_m & _qi_rs).astype(int)
    sig_s1a = bars_ok & liq_v34 & (~zt) & (~big_press) & (_qi_cnt >= 2) & (eff_res_dist > 3.0)

    _o1_qi = (~zt) & (np.nan_to_num(ref_c1, nan=C) <= np.nan_to_num(v98.ref(bbi, 1), nan=C) * 1.015) & (C > bbi) & (C >= ma5) & (C >= ma10) & (C > O) & (pct >= 2.5) & (pct <= 7.5) & (upper_shd < 0.28) & (dev5 <= 1.65) & (gain60 < 40.0)
    _o2_qi = (~zt) & (winner <= 75.0) & (scr <= 20.0) & (ov212 <= 20.0) & (zj_flow > v98.ref(zj_flow, 1)) & (zj_flow >= 0.0) & (net_flow >= 0.20) & (vr5 >= 1.05) & (vr5 < 2.0)
    _o4_qi = peer_valid & (~zt) & (rs_peer > v98.ref(rs_peer, 1)) & (np.nan_to_num(v98.ref(rs_peer, 1), nan=0.0) <= 1.5) & (alpha_id >= 1.20) & (er10 >= 0.0)
    _o_mask = _o1_qi.astype(int) + 2 * _o2_qi.astype(int) + 4 * _o4_qi.astype(int)
    sig_s1b = bars_ok & liq_v34 & (~zt) & ((_o_mask == 3) | (_o_mask == 5) | (_o_mask == 7)) & (turn >= 2.0) & (turn < 20.0) & ((lights <= 4) | (_o_mask == 7)) & (ov212 <= 16.0) & (eff_res_dist > 3.0)

    any_launched = sig_p1 | sig_p2 | sig_p3 | sig_p4 | sig_s1a | sig_s1b
    sig_pre = (
        bars_ok & liq_v34 & (~zt) & (~any_launched) & (eff_res_dist > 3.0)
        & (ov05 <= 18.0) & (ov212 < 25.0) & (pos_250 <= 58.0) & (gain60 <= 38.0) & (winner <= 72.0)
        & (pct >= 0.6) & (pct < 3.6) & (vr5 >= 0.75) & (vr5 <= 1.8) & (lights >= 2) & (lights <= 4)
    )

    r0_arr = np.round(100.0 - ov05 * 2.5 + np.minimum(eff_res_dist, 12.0) * 1.8 - pos_250 * 0.25 + np.minimum(scr, 24.0) * 0.40, 1)
    sig_map = {
        "P1_ZT_LOW": sig_p1, "P2_GAP_K3": sig_p2, "P3_GRAIL_D": sig_p3,
        "P4_QUAD_K3": sig_p4, "S1A_ELITE": sig_s1a, "S1B_ORTHO": sig_s1b, "PRE_LAUNCH": sig_pre,
    }

    events = []
    k_counts = {"P2_GAP_K3": {}, "P4_QUAD_K3": {}}
    yrs_seen = set(d[:4] for d in dates if len(d) >= 4)

    for pk in POOL_ORDER:
        cfg = POOL_ENTRY_CFG[pk]
        idxs = np.where(sig_map[pk])[0]
        last_pre_i = -99
        for i in idxs:
            if pk == "PRE_LAUNCH" and (i - last_pre_i) < 4:
                continue
            t1 = int(i) + 1
            if t1 >= n - 1:
                continue
            d_t1 = dates[t1]
            if d_t1 < "2020-01-01":
                continue
            try:
                iso_dow = datetime.date.fromisoformat(d_t1[:10]).isoweekday()
            except Exception:
                continue
            if iso_dow not in cfg["wds"]:
                continue
            ref_c = float(C[i])
            if ref_c <= 0:
                continue
            o1 = float(O[t1])
            l1 = float(L[t1])
            op_pct = (o1 / ref_c - 1.0) * 100.0

            if pk in k_counts and (cfg["lo"] <= op_pct <= cfg["hi"]):
                k_counts[pk][d_t1] = k_counts[pk].get(d_t1, 0) + 1

            modes_hit = []
            buy_px_in = None
            if cfg["limit_dip"] is not None:
                lim_px = round(ref_c * (1.0 + cfg["limit_dip"] / 100.0), 2)
                if cfg["lo"] <= op_pct <= cfg["hi"]:
                    buy_px_in = o1
                elif (cfg["hi"] < op_pct <= 1.5) and (l1 <= lim_px):
                    buy_px_in = lim_px
            else:
                if cfg["lo"] <= op_pct <= cfg["hi"]:
                    buy_px_in = o1

            if buy_px_in is not None and buy_px_in > 0:
                modes_hit.append(("IN_BAND", buy_px_in))
                if cfg["sweet_lo"] <= op_pct <= cfg["sweet_hi"]:
                    modes_hit.append(("DEEP_SWEET", buy_px_in))
            elif (op_pct < cfg["lo"]) and (op_pct >= -9.2):
                modes_hit.append(("BELOW_FLOOR", o1))
            elif (op_pct > cfg["hi"]) and (op_pct <= 5.0):
                modes_hit.append(("CHASE_HIGH", o1))

            if not modes_hit:
                continue
            if pk == "PRE_LAUNCH":
                last_pre_i = int(i)

            ex_cache = {}
            for em, bpx in modes_hit:
                if bpx not in ex_cache:
                    res_list = []
                    for ex_cfg in EXIT_PROFILES:
                        r1, r2, hd, dip4, ex_idx = simulate_exit_one(O, H, L, C, ma5, zt, t1, bpx, ex_cfg)
                        res_list.append([r1, r2, hd, 1 if dip4 else 0, dates[ex_idx]])
                    ex_cache[bpx] = res_list

            if len(ex_cache) == 1:
                bpx0 = modes_hit[0][1]
                m_bits = 0
                for em, _ in modes_hit:
                    m_bits |= (1 if em == "IN_BAND" else (2 if em == "DEEP_SWEET" else (4 if em == "BELOW_FLOOR" else 8)))
                events.append({
                    "p": pk, "m": m_bits, "c": code, "ed": d_t1,
                    "r0": float(r0_arr[i]), "wd": iso_dow, "tn": round(float(turn[i]), 1),
                    "op": round(op_pct, 2), "ex": ex_cache[bpx0],
                })
            else:
                for em, bpx in modes_hit:
                    m_bits = 1 if em == "IN_BAND" else (2 if em == "DEEP_SWEET" else (4 if em == "BELOW_FLOOR" else 8))
                    events.append({
                        "p": pk, "m": m_bits, "c": code, "ed": d_t1,
                        "r0": float(r0_arr[i]), "wd": iso_dow, "tn": round(float(turn[i]), 1),
                        "op": round(op_pct, 2), "ex": ex_cache[bpx],
                    })

    return {
        "bars": n,
        "years": sorted(yrs_seen),
        "events": events,
        "k_counts": k_counts,
    }


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 拉取主板快照与 {DAYS_FETCH} 日前复权K线...", flush=True)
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
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        code = str(q.get("code", "")).strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not (code.startswith("60") or code.startswith("00")):
            continue
        if bool(q.get("is_loss")):
            continue
        valid_q.append(q)

    valid_q.sort(key=lambda x: str(x.get("code", "")))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    my_q = [q for idx, q in enumerate(valid_q) if (idx % shard_total) == shard_idx]
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板有效非亏 {len(valid_q)} 只 -> 本片处理 {len(my_q)} 只", flush=True)

    all_events = []
    k_counts = {"P2_GAP_K3": {}, "P4_QUAD_K3": {}}
    yr_stock_cnt = {}
    total_bars = 0
    ok_stocks = 0

    def _one(q):
        try:
            df, _, _ = v98.fetch_daily_kline(q["symbol"], days=DAYS_FETCH, qfq=True)
            if df is None or df.empty or len(df) < 120:
                return None
            _, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=DAYS_FETCH)
            return compute_stock_events(str(q["code"]).strip(), str(q.get("name", "")), df, peer_map, q.get("capital", 1.0), np, pd, v98)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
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
        "events": all_events,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条事件 / {elapsed}s -> {out_path}", flush=True)
    return out_path


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, "**", "shard_*.json"), recursive=True))
    if not cand_files:
        cand_files = sorted(glob.glob(os.path.join(shards_dir, "shard_*.json")))
    if not cand_files:
        raise FileNotFoundError(f"未在 {shards_dir} 下找到任何 shard_*.json 分片文件！")

    total_stocks = 0
    total_bars = 0
    max_elapsed = 0.0
    yr_cnt = {}
    k_total = {"P2_GAP_K3": {}, "P4_QUAD_K3": {}}
    all_events = []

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

    def _extract_trades(pool_key, mode_bit, ex_idx, extra_filter=None, bypass_k=False):
        need_k = 0 if bypass_k else int(POOL_ENTRY_CFG[pool_key]["need_k"])
        kmap = k_total.get(pool_key, {})
        out = []
        for ev in all_events:
            if ev["p"] != pool_key:
                continue
            if not (ev["m"] & mode_bit):
                continue
            if need_k > 0 and kmap.get(ev["ed"], 0) < need_k:
                continue
            if extra_filter is not None and not extra_filter(ev):
                continue
            ex_row = ev["ex"][ex_idx]
            out.append({
                "p": pool_key, "c": ev["c"], "ed": ev["ed"], "xd": ex_row[4],
                "r0": ev["r0"], "r1": ex_row[0], "r2": ex_row[1],
                "d": ex_row[2], "dip4": bool(ex_row[3]), "wd": ev["wd"], "tn": ev["tn"],
            })
        return out

    lines = []
    W = 152
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 25号数学专家全主板 6~7 年「低吸小波段 vs 快刀 vs 扛大跌 vs 接飞刀」全可能性穷举战报")
    yr_str = " | ".join(f"{y}:{yr_cnt[y]}股" for y in sorted(yr_cnt.keys()))
    lines.append(f"生成时间：{bj_now_str()} | 合并分片：{len(cand_files)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 最大分片耗时：{max_elapsed:.1f}s")
    lines.append(f"逐年覆盖：{yr_str}")
    lines.append(f"严格零未来函数 | 1x真实摩擦(正常{FEE_1X_NORM}%/止损{FEE_1X_STOP}%) | 2x魔鬼摩擦(正常{FEE_2X_NORM}%/止损{FEE_2X_STOP}%) | 全空间穷举：7池×12退出(84组) + 4买区对照(60组) + P2深解 + 联合路由")
    lines.append("=" * W)

    lines.append("\n🔥 【模块一 · 7 大选股池 × 12 种退出策略全穷举矩阵（严格标准低吸带 IN_BAND · 1x vs 2x 摩擦 · 训练<=23 vs 盲测24~26）】")
    hdr1 = f"{'选股池':<10} | {'退出策略':<14} | {'类别':<6} | {'样本':>5} | {'1x胜(W下)':>11} | {'1x均盈':>6} | {'1xPF':>4} | {'训均%':>6} | {'盲24-26':>7} | {'2x均%':>6} | {'深套≥8%':>6} | {'最惨%':>6} | {'跌4%反':>6} | {'3仓复利':>8} | {'3仓回撤':>7} | {'卡玛':>5} | {'正年':>4}"
    lines.append(hdr1)
    lines.append("-" * len(hdr1))

    best_by_pool = {}
    pool_grid = {}
    for pk in POOL_ORDER:
        pool_grid[pk] = {}
        for ei, ex_cfg in enumerate(EXIT_PROFILES):
            trs = _extract_trades(pk, 1, ei)
            st1 = calc_stats_pure(trs, "r1")
            st2 = calc_stats_pure(trs, "r2")
            pf3 = sim_portfolio_pure(trs, slots=3, key_ret="r1")
            pf2 = sim_portfolio_pure(trs, slots=2, key_ret="r1")
            pf3_2x = sim_portfolio_pure(trs, slots=3, key_ret="r2")
            rec = {"ex": ex_cfg, "ei": ei, "st1": st1, "st2": st2, "pf3": pf3, "pf2": pf2, "pf3_2x": pf3_2x, "trs": trs}
            pool_grid[pk][ex_cfg["key"]] = rec
            lines.append(
                f"{POOL_ENTRY_CFG[pk]['cn']:<9} | {ex_cfg['key']:<14} | {ex_cfg['grp']:<4} | {st1['n']:>5} | "
                f"{st1['win']:>4.1f}%({st1['wlo']:>4.1f}) | {st1['avg']:>+6.2f} | {st1['pf']:>4.2f} | "
                f"{st1['tr_avg']:>+6.2f} | {st1['bl_avg']:>+7.2f} | {st2['avg']:>+6.2f} | {st1['deep8']:>5.1f}% | "
                f"{st1['worst']:>+6.1f} | {st1['dip4_rev']:>5.1f}% | {pf3['tot']:>+7.1f}% | {pf3['dd']:>+6.1f}% | "
                f"{pf3['calmar']:>5.2f} | {pf3['pos_y']:>4}"
            )
        lines.append("-" * len(hdr1))
        cands = [v for v in pool_grid[pk].values() if v["st1"]["n"] >= 15]
        if cands:
            best_by_pool[pk] = max(cands, key=lambda x: (x["pf3"]["calmar"], x["st1"]["pf"], x["st1"]["bl_avg"]))

    lines.append("\n🏆 【模块二 · 25号数学专家定案：各池「现行E4快刀 vs 最优小波段/骑龙 vs 10日纯硬扛」正面交锋】")
    for pk in POOL_ORDER:
        g = pool_grid[pk]
        e4 = g["E4_2D_TP5"]
        sw5 = g["SW5_MA5_H35"]
        sw10 = g["SW10_MA5_H35"]
        h10 = g["HOLD10_NOSTOP"]
        best = best_by_pool.get(pk)
        lines.append(f"• {POOL_ENTRY_CFG[pk]['cn']} (样本N={e4['st1']['n']})：")
        if best:
            lines.append(
                f"   👑 全空间最优 [{best['ex']['key']}]: 胜{best['st1']['win']}% · 均{best['st1']['avg']:+.2f}% (盲24-26:{best['st1']['bl_avg']:+.2f}% · 2x:{best['st2']['avg']:+.2f}%) · PF {best['st1']['pf']} · 3仓{best['pf3']['tot']:+.1f}% (回撤{best['pf3']['dd']}% · 卡玛{best['pf3']['calmar']} · {best['pf3']['pos_y']}年正)"
            )
        lines.append(
            f"   ⚡ 现行E4快刀 [E4_2D_TP5]:   胜{e4['st1']['win']}% · 均{e4['st1']['avg']:+.2f}% (盲:{e4['st1']['bl_avg']:+.2f}% · 2x:{e4['st2']['avg']:+.2f}%) · 深套≥8%={e4['st1']['deep8']}% · 3仓{e4['pf3']['tot']:+.1f}% (回撤{e4['pf3']['dd']}% · {e4['pf3']['pos_y']}正)"
        )
        lines.append(
            f"   🌊 5日卖半骑龙 [SW5_MA5_H35]: 胜{sw5['st1']['win']}% · 均{sw5['st1']['avg']:+.2f}% (盲:{sw5['st1']['bl_avg']:+.2f}% · 2x:{sw5['st2']['avg']:+.2f}%) · 深套≥8%={sw5['st1']['deep8']}% · 3仓{sw5['pf3']['tot']:+.1f}% (回撤{sw5['pf3']['dd']}% · {sw5['pf3']['pos_y']}正)"
        )
        lines.append(
            f"   🐉 10日卖半骑龙[SW10_MA5_H35]:胜{sw10['st1']['win']}% · 均{sw10['st1']['avg']:+.2f}% (盲:{sw10['st1']['bl_avg']:+.2f}% · 2x:{sw10['st2']['avg']:+.2f}%) · 深套≥8%={sw10['st1']['deep8']}% · 3仓{sw10['pf3']['tot']:+.1f}% (回撤{sw10['pf3']['dd']}% · {sw10['pf3']['pos_y']}正)"
        )
        lines.append(
            f"   ⚠️ 10日纯硬扛  [HOLD10_NOSTOP]:胜{h10['st1']['win']}% · 均{h10['st1']['avg']:+.2f}% (盲:{h10['st1']['bl_avg']:+.2f}% · 2x:{h10['st2']['avg']:+.2f}%) · 深套≥8%高达{h10['st1']['deep8']}% · 最惨{h10['st1']['worst']:+.1f}% · 3仓{h10['pf3']['tot']:+.1f}% (回撤{h10['pf3']['dd']}%)"
        )

    lines.append("\n🎯 【模块三 · 买入区间真相矩阵：标准低吸带 vs 更深甜区 vs 砸穿下沿接飞刀 vs 追红高开（各取 E4快刀 / SW5骑龙 / 10日硬扛）】")
    hdr3 = f"{'选股池':<10} | {'买入区模式':<14} | {'退出法':<13} | {'样本':>5} | {'1x胜率':>6} | {'1x均盈':>6} | {'盲24-26':>7} | {'1xPF':>4} | {'深套≥8%':>6} | {'最惨%':>6}"
    lines.append(hdr3)
    lines.append("-" * len(hdr3))
    mode_bit_map = {"IN_BAND": 1, "DEEP_SWEET": 2, "BELOW_FLOOR": 4, "CHASE_HIGH": 8}
    for pk in ("P1_ZT_LOW", "P2_GAP_K3", "S1A_ELITE", "P3_GRAIL_D", "PRE_LAUNCH"):
        for mk in ENTRY_MODES:
            mb = mode_bit_map[mk]
            for ex_k in ("E4_2D_TP5", "SW5_MA5_H35", "HOLD10_NOSTOP"):
                ei = EXIT_KEYS.index(ex_k)
                trs = _extract_trades(pk, mb, ei, bypass_k=(mk in ("BELOW_FLOOR", "CHASE_HIGH")))
                st = calc_stats_pure(trs, "r1")
                lines.append(
                    f"{POOL_ENTRY_CFG[pk]['cn']:<9} | {ENTRY_MODE_CN[mk]:<12} | {ex_k:<13} | {st['n']:>5} | "
                    f"{st['win']:>5.1f}% | {st['avg']:>+6.2f} | {st['bl_avg']:>+7.2f} | {st['pf']:>4.2f} | {st['deep8']:>5.1f}% | {st['worst']:>+6.1f}"
                )
        lines.append("-" * len(hdr3))

    lines.append("\n🔬 【模块四 · P2 跳空圣杯深度解剖：全周二~五 vs 周四五低换≤6%极品档（检验盲测与骑龙是否救活）】")
    for lbl, flt in [
        ("P2全量(周二~五 K≥3)", None),
        ("P2极品(周四/五+换手≤6% K≥3)", lambda ev: (ev["wd"] in (4, 5)) and (ev["tn"] <= 6.0)),
        ("P2普通(非极品档 K≥3)", lambda ev: not ((ev["wd"] in (4, 5)) and (ev["tn"] <= 6.0))),
    ]:
        for ex_k in ("E4_2D_TP5", "SW5_MA5_H35", "SW10_MA5_H35", "HOLD10_NOSTOP"):
            ei = EXIT_KEYS.index(ex_k)
            trs = _extract_trades("P2_GAP_K3", 1, ei, extra_filter=flt)
            st1 = calc_stats_pure(trs, "r1")
            st2 = calc_stats_pure(trs, "r2")
            pf3 = sim_portfolio_pure(trs, slots=3, key_ret="r1")
            lines.append(
                f"• {lbl:<26} | {ex_k:<13} | N={st1['n']:>4} | 胜{st1['win']:>4.1f}% | 1x均{st1['avg']:>+6.2f}% (训:{st1['tr_avg']:>+5.2f}% / 盲:{st1['bl_avg']:>+5.2f}%) | 2x均{st2['avg']:>+5.2f}% | PF {st1['pf']:>4.2f} | 3仓{pf3['tot']:>+7.1f}% 回撤{pf3['dd']:>+6.1f}%"
            )

    lines.append("\n⚔️ 【模块五 · 终极武器库实盘组合对决（无杠杆锁槽 · 1x真实摩擦 vs 2x魔鬼摩擦 · 分年战绩）】")
    combos = [
        ("C1_P1单核_E4快刀",          [("P1_ZT_LOW", "E4_2D_TP5", 3)]),
        ("C2_P1单核_SW5卖半骑龙",      [("P1_ZT_LOW", "SW5_MA5_H35", 3)]),
        ("C3_P1+P2双剑_统一E4快刀",    [("P1_ZT_LOW", "E4_2D_TP5", 3), ("P2_GAP_K3", "E4_2D_TP5", 2)]),
        ("C4_P1快刀+P2卖半骑龙",       [("P1_ZT_LOW", "E4_2D_TP5", 3), ("P2_GAP_K3", "SW5_MA5_H35", 2)]),
        ("C5_P1+四核1级_统一E4快刀",   [("P1_ZT_LOW", "E4_2D_TP5", 3), ("S1A_ELITE", "E4_2D_TP5", 2)]),
        ("C6_P1快刀+四核1级骑龙",      [("P1_ZT_LOW", "E4_2D_TP5", 3), ("S1A_ELITE", "SW5_MA5_H35", 2)]),
        ("C7_P1+P2+四核1级_全E4快刀",  [("P1_ZT_LOW", "E4_2D_TP5", 3), ("P2_GAP_K3", "E4_2D_TP5", 2), ("S1A_ELITE", "E4_2D_TP5", 1)]),
        ("C8_P1快刀+P2/四核1级骑龙",   [("P1_ZT_LOW", "E4_2D_TP5", 3), ("P2_GAP_K3", "SW5_MA5_H35", 2), ("S1A_ELITE", "SW5_MA5_H35", 1)]),
        ("C9_P1+P2+P3三剑_全10日硬扛", [("P1_ZT_LOW", "HOLD10_NOSTOP", 3), ("P2_GAP_K3", "HOLD10_NOSTOP", 2), ("P3_GRAIL_D", "HOLD10_NOSTOP", 1)]),
    ]
    for cname, specs in combos:
        merged_trs = []
        prio_map = {}
        for pk, ex_k, pr in specs:
            prio_map[pk] = pr
            merged_trs.extend(pool_grid[pk][ex_k]["trs"])
        pfn = lambda x, pm=prio_map: (pm.get(x["p"], 0), x["r0"])
        pf3 = sim_portfolio_pure(merged_trs, slots=3, key_ret="r1", prio_fn=pfn)
        pf2 = sim_portfolio_pure(merged_trs, slots=2, key_ret="r1", prio_fn=pfn)
        pf3_2x = sim_portfolio_pure(merged_trs, slots=3, key_ret="r2", prio_fn=pfn)
        st1 = calc_stats_pure(merged_trs, "r1")
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in sorted(pf3["yearly"].items()))
        lines.append(
            f"• {cname:<22} | 成交{pf3['exec_n']:>4}笔 | 胜{st1['win']:>4.1f}% | 3仓{pf3['tot']:>+7.1f}% (年{pf3['ann']:>+5.1f}% 回撤{pf3['dd']:>+6.1f}% 卡玛{pf3['calmar']:>4.2f} {pf3['pos_y']}正 连亏{pf3['max_ls']}) "
            f"|| 2仓{pf2['tot']:>+7.1f}% (回撤{pf2['dd']:>+6.1f}%) || 2x摩擦3仓{pf3_2x['tot']:>+7.1f}% (回撤{pf3_2x['dd']:>+6.1f}%)"
        )
        lines.append(f"    └─ 3仓分年：{yr_s}")

    pre_e4 = pool_grid["PRE_LAUNCH"]["E4_2D_TP5"]
    pre_sw5 = pool_grid["PRE_LAUNCH"]["SW5_MA5_H35"]
    pre_h10 = pool_grid["PRE_LAUNCH"]["HOLD10_NOSTOP"]
    lines.append("\n🔭 【模块六 · 预启动池（未跨启动线提前买）6~7 年真实全主板硬数据定案】")
    lines.append(f"• 预启动池直接低吸 [E4_2D_TP5]:    N={pre_e4['st1']['n']} | 胜{pre_e4['st1']['win']}% | 1x均{pre_e4['st1']['avg']:+.2f}% (盲:{pre_e4['st1']['bl_avg']:+.2f}%) | 2x均{pre_e4['st2']['avg']:+.2f}% | PF {pre_e4['st1']['pf']} | 3仓{pre_e4['pf3']['tot']:+.1f}% (回撤{pre_e4['pf3']['dd']}%)")
    lines.append(f"• 预启动池卖半骑龙 [SW5_MA5_H35]:  N={pre_sw5['st1']['n']} | 胜{pre_sw5['st1']['win']}% | 1x均{pre_sw5['st1']['avg']:+.2f}% (盲:{pre_sw5['st1']['bl_avg']:+.2f}%) | 2x均{pre_sw5['st2']['avg']:+.2f}% | PF {pre_sw5['st1']['pf']} | 3仓{pre_sw5['pf3']['tot']:+.1f}% (回撤{pre_sw5['pf3']['dd']}%)")
    lines.append(f"• 预启动池10日硬扛 [HOLD10_NOSTOP]:N={pre_h10['st1']['n']} | 胜{pre_h10['st1']['win']}% | 1x均{pre_h10['st1']['avg']:+.2f}% (盲:{pre_h10['st1']['bl_avg']:+.2f}%) | 深套≥8%={pre_h10['st1']['deep8']}% | 最惨{pre_h10['st1']['worst']:+.1f}% | 3仓{pre_h10['pf3']['tot']:+.1f}% (回撤{pre_h10['pf3']['dd']}%)")

    lines.append("\n" + "=" * W)
    lines.append("✅ V36.9 全可能性 20 分片穷举战报生成完毕！请在驾驶舱点「📋 一键复制战报」发给委员会做最终定案并同步升级三层专属图标。")
    report_txt = "\n".join(lines)

    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fp:
        fp.write(report_txt)
    os.makedirs(os.path.dirname(DOCS_REPORT_OUT), exist_ok=True)
    with open(DOCS_REPORT_OUT, "w", encoding="utf-8") as fp:
        fp.write(report_txt)
    if os.path.abspath(out_path) != os.path.abspath(DEFAULT_REPORT_OUT):
        with open(DEFAULT_REPORT_OUT, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    # 同步生成 Release 摘要文件 docs/backtest_t1_6y_summary.txt & backtest_t1_6y_summary.txt（兼容 gh release create --notes-file）
    summary_lines = [
        f"## 📊 {VERSION_TAG} 全主板 6~7 年全可能性穷举战报摘要",
        f"- 生成时间：{bj_now_str()} | 合并分片：{len(cand_files)} 片 | 有效主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根",
        f"- 覆盖范围：7 大选股池 × 12 种退出(快刀/严损波段/卖半骑龙/扛跌) × 4 种买区 + P2极品解剖 + 9 套武器库路由",
        "",
        "### 🏆 核心池冠军退出法速览",
    ]
    for pk in POOL_ORDER:
        best = best_by_pool.get(pk)
        if best:
            summary_lines.append(
                f"- **{POOL_ENTRY_CFG[pk]['cn']}** 最优 `{best['ex']['key']}`：胜率 {best['st1']['win']}% · 均盈 {best['st1']['avg']:+.2f}% (盲测24-26: {best['st1']['bl_avg']:+.2f}%) · PF {best['st1']['pf']} · 3仓 {best['pf3']['tot']:+.1f}% (回撤 {best['pf3']['dd']}% · {best['pf3']['pos_y']}正)"
            )
    summary_txt = "\n".join(summary_lines) + "\n"
    for sum_p in ("docs/backtest_t1_6y_summary.txt", "backtest_t1_6y_summary.txt"):
        s_dir = os.path.dirname(os.path.abspath(sum_p))
        if s_dir:
            os.makedirs(s_dir, exist_ok=True)
        with open(sum_p, "w", encoding="utf-8") as fp:
            fp.write(summary_txt)

    print(report_txt, flush=True)
    print(f"✅ 已同步写入战报：{out_path}、{DOCS_REPORT_OUT} 与 docs/backtest_t1_6y_summary.txt", flush=True)
    return report_txt


def parse_args():
    p = argparse.ArgumentParser(description="V36.9 20分片全主板全可能性穷举回测引擎")
    p.add_argument("--shard-idx", "--shard", dest="shard_idx", type=int, default=None)
    p.add_argument("--shard-total", "--shards", dest="shard_total", type=int, default=20)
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
        run_shard_worker(args.shard_idx, args.shard_total, args.shards_dir, max_stocks=args.max_stocks)
    else:
        run_shard_worker(0, 1, args.shards_dir, max_stocks=args.max_stocks)
        merge_shards_and_report(args.shards_dir, args.out_path)


if __name__ == "__main__":
    main()
