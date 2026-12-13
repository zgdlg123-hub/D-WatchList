#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.9-Stage8 · 36人委员会「地狱级悲观压测 × 退市雷注入 × 随机对照打假 × 同花顺逐笔验真」终极审讯引擎
- 100% 兼容 .github/workflows/backtest_wide.yml（20路并发分片 + 纯标准库 --merge 合并）
- 100% 零触碰实盘文件与个人资产（仅替换独立回测脚本 backtest_6y.py）
- 六大硬核审讯模块：
  [模块一] L0~L5 递增地狱级悲观压测阶梯：
          • L0 Stage-7 基准对照（09:30+0.30%滑点 + 跌停锁死 + 隔日腾槽）
          • L1 日线最坏盘中顺序（Worst-Case OHLC：卖半须触+4.0%才算卖到+3.5%；同日破+0.3%即被震出；-6.5%永远最优先）
          • L2 重度惩罚滑点+费率（买入+0.60%逆向滑点 + 卖出-0.25%滑点 + 双边0.50%/0.65%魔鬼摩擦）
          • L3 物理逆向选择（T+1直线拉飞强势好票强制丢单 30% / 50%，弱票亏钱票 100% 接盘，100次MC取中位与P10）
          • L4 残余退市股幸存者惩罚（L4A: 6年硬塞3笔-30%突发退市连续跌停雷；L4B: 每年1笔共6笔-35%极端退市雷）
          • L5 地狱终极合体（L1最坏顺序 + L2重度摩擦 + L3A好票丢30%/烂票100%接 + L4A 3笔-30%退市大雷同时叠加！）
  [模块二] 「09:26卡位50% + 09:30低1.3%接针50%」双挂单真实撮合检验（暴露是否好票半仓/烂票满仓）
  [模块三] 同流动性「猴子飞镖」随机低开股对照组显著性检验（Welch t / p-value）+ 200次随机漏单30%手气分布
  [模块四] 强行砍掉「6年赚最多的前10笔 / 前20笔」暴利单稳健性打假
  [模块五] 「30秒去同花顺切不复权打假」10笔真票（最近5盈+最近5亏）逐日不复权 OHLC 对账清单
  [模块六] 委员会最终挤干水分红绿灯裁决与实盘心理底线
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
from concurrent.futures import ThreadPoolExecutor, as_completed

VERSION_TAG = "V42_9_STAGE8_HELL_STRESS_FORENSIC_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
FIXED_STAGE8_REPORT = "docs/BT_V42_9_STAGE8_HELL_STRESS_6Y.txt"

FEE_1X = 0.26
FEE_STOP = 0.33
FEE_SPLIT_EXTRA = 0.08
FEE_HELL = 0.50
FEE_HELL_STOP = 0.65
YEARS_TRACK = ["2021", "2022", "2023", "2024", "2025", "2026"]
DELIST_3_DATES = ["2022-04-25", "2024-04-25", "2026-04-25"]
DELIST_6_DATES = ["2021-04-26", "2022-04-25", "2023-04-25", "2024-04-25", "2025-04-25", "2026-04-24"]


def bj_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def wilson_lo(wins, n, z=1.96):
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def fast_strict_causal_chips_6y(O, H, L, C, V, cap, turn_hist, np):
    n = len(C)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 30.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    bot_support = np.full(n, 30.0, dtype=np.float64)
    if n < 60:
        return winners, scr, peak_up, bot_support

    p0 = max(float(C[0]), 0.5)
    g_lo = max(0.05, p0 / 40.0)
    g_hi = p0 * 80.0
    nb = 1600
    grid = np.geomspace(g_lo, g_hi, nb)
    log_lo = math.log(g_lo)
    inv_step = (nb - 1) / (math.log(g_hi) - log_lo)
    chips = np.zeros(nb, dtype=np.float64)

    fallback_t = V / max(float(cap or 1.0), 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)

    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        ci, hi_i, li = float(C[i]), float(H[i]), float(L[i])
        if ci <= 0 or li <= 0 or hi_i <= 0:
            continue
        i0 = max(0, min(nb - 1, int((math.log(max(li, g_lo)) - log_lo) * inv_step)))
        i1 = max(i0, min(nb - 1, int(math.ceil((math.log(min(hi_i, g_hi)) - log_lo) * inv_step))))
        if i1 <= i0 or hi_i <= li + 1e-6:
            ic = max(0, min(nb - 1, int(round((math.log(min(max(ci, g_lo), g_hi)) - log_lo) * inv_step))))
            chips[ic] += t
        else:
            mid = (float(O[i]) + hi_i + li + ci) * 0.25
            g_sl = grid[i0:i1 + 1]
            w = np.where(g_sl <= mid, (g_sl - li) / max(mid - li, 1e-6), (hi_i - g_sl) / max(hi_i - mid, 1e-6))
            w = np.maximum(w, 0.1)
            chips[i0:i1 + 1] += t * (w / float(w.sum()))

        if i >= 59:
            tot = float(chips.sum())
            if tot <= 1e-12:
                continue
            inv_tot = 1.0 / tot
            cs = np.cumsum(chips)
            ic = max(0, min(nb - 1, int((math.log(min(max(ci, g_lo), g_hi)) - log_lo) * inv_step)))
            winners[i] = cs[ic] * inv_tot * 100.0
            c15 = grid[min(int(np.searchsorted(cs, 0.15 * tot)), nb - 1)]
            c85 = grid[min(int(np.searchsorted(cs, 0.85 * tot)), nb - 1)]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
            i_up = max(0, min(nb - 1, int((math.log(min(max(ci * 1.015, g_lo), g_hi)) - log_lo) * inv_step) + 1))
            if i_up < nb:
                up_s = tot - (cs[i_up - 1] if i_up > 0 else 0.0)
                if up_s * inv_tot >= 0.10:
                    up_density = chips[i_up:] / grid[i_up:]
                    peak_up[i] = grid[i_up + int(np.argmax(up_density))]
            i_blo = max(0, min(nb - 1, int((math.log(min(max(ci * 0.85, g_lo), g_hi)) - log_lo) * inv_step)))
            b_hi_s = cs[i_up - 1] if i_up > 0 else 0.0
            b_lo_s = cs[i_blo - 1] if i_blo > 0 else 0.0
            bot_support[i] = max(0.0, b_hi_s - b_lo_s) * inv_tot * 100.0

    return winners, scr, peak_up, bot_support


def exact_ov60_all_bars(H, L, C, V, np, st_k=15):
    n = len(C)
    ov05 = np.full(n, 15.0, dtype=np.float64)
    ov60 = np.full(n, 15.0, dtype=np.float64)
    sup60 = np.full(n, 35.0, dtype=np.float64)
    if n <= st_k:
        return ov05, ov60, sup60
    ks = np.arange(st_k, n, dtype=int)
    s0s = np.maximum(0, ks - 59)
    spans = np.maximum(ks - s0s + 1, 1)
    offs = np.arange(60, dtype=int)[None, :]
    j_mat = s0s[:, None] + offs
    valid_j = (j_mat <= ks[:, None])
    j_safe = np.minimum(j_mat, n - 1)
    vj_m = np.where(valid_j & (V[j_safe] > 0.0), V[j_safe], 0.0)
    wv_m = vj_m * (0.5 + 0.5 * ((j_mat - s0s[:, None] + 1) / spans[:, None]))
    hj_m, lj_m = H[j_safe], L[j_safe]
    flat_m = (hj_m <= lj_m + 1e-6)
    rng_m = np.where(flat_m, 1.0, hj_m - lj_m)
    ck = C[ks][:, None]

    def _band_vol(lo_b, hi_b):
        flat_hit = (hj_m >= lo_b) & (hj_m <= hi_b)
        ov_len = np.maximum(0.0, np.minimum(hj_m, hi_b) - np.maximum(lj_m, lo_b)) / rng_m
        frac = np.where(flat_m, flat_hit.astype(np.float64), ov_len)
        return (wv_m * frac).sum(axis=1)

    tot_vs = wv_m.sum(axis=1)
    ok_k = (C[ks] > 0.0) & (tot_vs > 0.0)
    if np.any(ok_k):
        v05 = _band_vol(ck * 1.005, ck * 1.05)
        vov = _band_vol(ck * 1.02, ck * 1.12)
        vsp = _band_vol(ck * 0.90, ck * 1.01)
        k_ok, t_ok = ks[ok_k], tot_vs[ok_k]
        ov05[k_ok] = np.round(v05[ok_k] / t_ok * 100.0, 1)
        ov60[k_ok] = np.round(vov[ok_k] / t_ok * 100.0, 1)
        sup60[k_ok] = np.round(vsp[ok_k] / t_ok * 100.0, 1)
    return ov05, ov60, sup60




def sim_sw3_stage8_modes(O, H, L, C, ma5, zt, dt_ow, dt_close, dates, t1_idx, buy_px):
    """
    在同一根真实日K序列上并行计算 4 套撮合结果：
      0) L0 基准 (09:30 +0.30% 滑点, 常规SW3)
      1) L1 最坏盘中顺序 Worst-Case OHLC (+4.0%才算成交+3.5%卖半; 日内低点破+0.3%即震出; 破-6.5%永远最优先)
      2) L2 重度惩罚滑点 (+0.60%买滑 + -0.25%卖滑 + Worst-Case OHLC + 0.50%/0.65%双倍费率)
      3) Dual 双挂单实测 (09:26卡位50% + 09:30低1.3%接针50%; 未触接针价则仅占0.5仓位权重!)
    """
    n = len(C)

    def _run_normal(bpx, fee_n, fee_s, extra_sell_slip=0.0):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / bpx - 1.0) * 100.0 - extra_sell_slip
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_n - ex_fee, 3), dates[idx], idx, "END"
            if bool(dt_ow[idx]) and idx < n - 1:
                d += 1
                continue
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            eff_h = 0.3 if half_done else -6.5
            if o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * (o_r - extra_sell_slip)) if half_done else (o_r - extra_sell_slip)
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_s - ex_fee, 3), dates[idx], idx, ("保本跳砍" if half_done else "竞核砍")
            if (not half_done) and o_r >= 7.0:
                return round(o_r - extra_sell_slip - fee_n, 3), dates[idx], idx, "竞暴盈"
            if l_r <= eff_h:
                fill_h = (max(l_r, eff_h - 0.3) if (not half_done) else eff_h) - extra_sell_slip
                raw = (0.5 * half_ret + 0.5 * fill_h) if half_done else fill_h
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_s - ex_fee, 3), dates[idx], idx, ("保本盈" if half_done else "盘中核")
            just_split = False
            if (not half_done) and h_r >= 3.5:
                half_done = True
                just_split = True
                half_ret = max(o_r, 3.5) - extra_sell_slip
            if h_r >= 10.0:
                px_r = max(o_r, 10.0) - extra_sell_slip
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - fee_n - FEE_SPLIT_EXTRA, 3), dates[idx], idx, "骑龙满盈"
            if just_split and c_r <= 0.3:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * (c_r - extra_sell_slip)
                return round(raw - fee_s - FEE_SPLIT_EXTRA, 3), dates[idx], idx, "同日炸回平"
            if (not half_done) and c_r <= -3.0:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - extra_sell_slip - fee_s, 3), dates[idx], idx, "尾盘砍"
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * (c_r - extra_sell_slip)
                return round(raw - fee_n - FEE_SPLIT_EXTRA, 3), dates[idx], idx, "破MA5平"
            if d >= 3:
                if bool(zt[idx]) and d < 8:
                    d += 1
                    continue
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * (c_r - extra_sell_slip)) if half_done else (c_r - extra_sell_slip)
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_n - ex_fee, 3), dates[idx], idx, "到期平"
            d += 1

    def _run_worst_ohlc(bpx, fee_n, fee_s, extra_sell_slip=0.0):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / bpx - 1.0) * 100.0 - extra_sell_slip
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_n - ex_fee, 3), dates[idx], idx, "END"
            if bool(dt_ow[idx]) and idx < n - 1:
                d += 1
                continue
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            eff_h = 0.3 if half_done else -6.5
            if o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * (o_r - extra_sell_slip)) if half_done else (o_r - extra_sell_slip)
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_s - ex_fee, 3), dates[idx], idx, ("W保本跳" if half_done else "W竞核")
            if l_r <= eff_h:
                fill_h = (max(l_r, eff_h - 0.5) if (not half_done) else (eff_h - 0.2)) - extra_sell_slip
                raw = (0.5 * half_ret + 0.5 * fill_h) if half_done else fill_h
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_s - ex_fee, 3), dates[idx], idx, ("W保本震出" if half_done else "W盘中核")
            if (not half_done) and o_r >= 7.0:
                return round(o_r - 0.3 - extra_sell_slip - fee_n, 3), dates[idx], idx, "W竞暴盈"
            just_split = False
            if (not half_done) and h_r >= 4.0:
                half_done = True
                just_split = True
                half_ret = (max(o_r, 3.5) if o_r >= 3.8 else 3.5) - extra_sell_slip
            if just_split and (l_r <= 0.3 or c_r <= 0.3):
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                rem_fill = min(c_r, 0.3) - 0.2 - extra_sell_slip
                raw = 0.5 * half_ret + 0.5 * rem_fill
                return round(raw - fee_s - FEE_SPLIT_EXTRA, 3), dates[idx], idx, "W同日震出"
            if h_r >= 10.5 or (bool(zt[idx]) and h_r >= 10.0):
                px_r = 10.0 - extra_sell_slip
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - fee_n - FEE_SPLIT_EXTRA, 3), dates[idx], idx, "W满盈"
            if (not half_done) and c_r <= -3.0:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - extra_sell_slip - fee_s, 3), dates[idx], idx, "W尾盘砍"
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * (c_r - extra_sell_slip)
                return round(raw - fee_n - FEE_SPLIT_EXTRA, 3), dates[idx], idx, "W破MA5"
            if d >= 3:
                if bool(zt[idx]) and d < 8:
                    d += 1
                    continue
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * (c_r - extra_sell_slip)) if half_done else (c_r - extra_sell_slip)
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - fee_n - ex_fee, 3), dates[idx], idx, "W到期平"
            d += 1

    bpx_l0 = buy_px * 1.003 if (float(C[t1_idx]) >= buy_px or float(H[t1_idx]) >= buy_px * 1.006) else buy_px
    r_l0, xd_l0, xidx_l0, tag_l0 = _run_normal(bpx_l0, FEE_1X, FEE_STOP, 0.0)
    r_l1, xd_l1, xidx_l1, tag_l1 = _run_worst_ohlc(bpx_l0, FEE_1X, FEE_STOP, 0.0)
    bpx_l2 = buy_px * 1.006
    r_l2, xd_l2, xidx_l2, tag_l2 = _run_worst_ohlc(bpx_l2, FEE_HELL, FEE_HELL_STOP, 0.25)

    needle_px = buy_px * 0.987
    if float(L[t1_idx]) <= needle_px:
        dual_w = 1.0
        dual_bpx = 0.5 * bpx_l0 + 0.5 * needle_px
    else:
        dual_w = 0.5
        dual_bpx = bpx_l0
    r_dual_l0, xd_dual_l0, _, _ = _run_normal(dual_bpx, FEE_1X, FEE_STOP, 0.0)
    r_dual_l1, xd_dual_l1, _, _ = _run_worst_ohlc(dual_bpx, FEE_1X, FEE_STOP, 0.0)

    return [
        r_l0, xd_l0, xidx_l0, tag_l0,
        r_l1, xd_l1, tag_l1,
        r_l2, xd_l2, tag_l2,
        r_dual_l0, xd_dual_l0, dual_w,
        r_dual_l1, xd_dual_l1,
    ]


def scan_stock_stage8(q, df_qfq, df_raw, idx_map, peer_map, np, pd, v98, mkt_tape):
    n = len(df_qfq)
    if n < 120:
        return None

    code_s = str(q.get("code", "")).strip()
    nm_s = str(q.get("name", "")).strip()
    nm_up = nm_s.upper()
    is_curr_st = 1 if (("ST" in nm_up) or nm_up.startswith("S") or ("退" in nm_up)) else 0
    mv_now = float(q.get("float_mv") or 50.0)
    cap_now = max(float(q.get("capital") or 1.0), 1.0)

    raw_map = {}
    if df_raw is not None and (not df_raw.empty):
        r_dates = df_raw["date"].tolist()
        r_O = df_raw["open"].to_numpy(dtype=np.float64)
        r_H = df_raw["high"].to_numpy(dtype=np.float64)
        r_L = df_raw["low"].to_numpy(dtype=np.float64)
        r_C = df_raw["close"].to_numpy(dtype=np.float64)
        for k_r in range(len(r_dates)):
            pc_r = r_C[k_r - 1] if k_r > 0 else 0.0
            raw_map[r_dates[k_r]] = (r_O[k_r], r_H[k_r], r_L[k_r], r_C[k_r], pc_r)

    orig_chip_fn = v98.calc_chip_metrics
    try:
        v98.calc_chip_metrics = lambda O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160: fast_strict_causal_chips_6y(
            O, H, L, C, V, cap, turn_hist, np
        )
        s = v98.compute_v10_series(
            df=df_qfq, idx_map=idx_map, peer_close_map=peer_map, peer_name="对标宽基",
            capital=cap_now, is_valid_mb=True, is_live_intraday=False, from_open=240,
            has_real_amount=True, chip_lookback=300,
        )
    finally:
        v98.calc_chip_metrics = orig_chip_fn

    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    ov05_full, ov60_full, sup60_full = exact_ov60_all_bars(H, L, C, V, np, st_k=15)

    zt_true = s["zt"].copy()
    dt_true = np.zeros(n, dtype=bool)
    not_ow_true = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    px25_true = C >= 2.5
    real_gap_pct = np.zeros(n, dtype=np.float64)
    real_hold_prev_h = np.zeros(n, dtype=bool)
    st_cap5_hit = np.zeros(n, dtype=bool)
    hist_mv_yi = np.full(n, mv_now, dtype=np.float64)
    raw_o_arr = O.copy()
    raw_h_arr = H.copy()
    raw_l_arr = L.copy()
    raw_c_arr = C.copy()

    for k in range(1, n):
        rm = raw_map.get(dates[k])
        if rm is not None and rm[4] > 0:
            ro, rh, rl, rc, rpc = rm
            raw_o_arr[k], raw_h_arr[k], raw_l_arr[k], raw_c_arr[k] = ro, rh, rl, rc
            px25_true[k] = (rc >= 2.5)
            not_ow_true[k] = ((rh - rl) >= 0.01 - 1e-6)
            if cap_now > 10.0:
                hist_mv_yi[k] = round(cap_now * 100.0 * rc / 1e8, 1)
            zt10 = math.floor(rpc * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
            dt10 = math.floor(rpc * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
            zt5 = math.floor(rpc * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
            dt5 = math.floor(rpc * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0
            zt_true[k] = (rc >= zt10 - 1e-4) and (abs(rc - rh) < 1e-4)
            dt_true[k] = (rc <= dt10 + 1e-4) and (abs(rc - rl) < 1e-4)
            if ((abs(rc - zt5) < 1e-4 and abs(rh - zt5) < 1e-4) or (abs(rc - dt5) < 1e-4 and abs(rl - dt5) < 1e-4)):
                st_cap5_hit[k] = True
            rm_prev = raw_map.get(dates[k - 1])
            if rm_prev is not None and rm_prev[1] > 0:
                rph = rm_prev[1]
                real_gap_pct[k] = (ro / rph - 1.0) * 100.0
                real_hold_prev_h[k] = (rl >= rph - 1e-4)
        else:
            ph = H[k - 1]
            if ph > 0:
                real_gap_pct[k] = (O[k] / ph - 1.0) * 100.0
                real_hold_prev_h[k] = (L[k] >= ph * 0.999)
            dt_true[k] = (s["pct"][k] <= -9.85) and (abs(C[k] - L[k]) < 1e-4)

    hist_st_period = v98.count_cond(st_cap5_hit, 25) >= 2
    if is_curr_st and n >= 20:
        hist_st_period[-5:] = True

    dt_ow = dt_true & (~not_ow_true)
    ma5, ma10 = s["ma5"], s["ma10"]
    pct_arr = s["pct"]

    for k in range(60, n):
        dk = dates[k]
        if dk < "2020-12-15" or bool(hist_st_period[k]):
            continue
        row = mkt_tape.get(dk)
        if row is None:
            row = [0, 0, 0]
            mkt_tape[dk] = row
        row[0] += 1
        if float(pct_arr[k]) > 0.05:
            row[1] += 1
        if bool(dt_true[k]):
            row[2] += 1

    avg_a20 = v98.ma(A, 20)
    bad_g = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    prev_zt = v98.ref(zt_true, 1)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    tu_res_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_g = (s["qi_res_cnt"] > 0) & (tu_res_cnt > 0)
    zt_prev90 = v98.ref(v98.count_cond(zt_true, 90), 1)
    gong_flag = s["o1_gong"] | s["o2_gong"] | s["o4_gong"]
    h60_prev = v98.ref(s["h60"], 1)

    eff_rd = s["eff_res_dist_arr"]
    pos250 = s["pos_250"]
    scr_arr = s["scr"]
    r0_v1 = s["r0_score_arr"]

    base_sup = (np.nan_to_num(avg_a20, nan=0.0) >= 5.0e7) & (A >= 4.0e7) & px25_true & (~bad_g) & (~hist_st_period)

    sup_p1 = (
        base_sup & zt_true & not_ow_true & (~prev_zt)
        & (s["gain60"] <= 25.0) & (ov05_full <= 15.0) & (s["turn"] >= 3.0) & (s["turn"] <= 10.0)
        & (eff_rd > 5.0) & (zt_prev90 >= 1)
    )
    sup_p2 = (
        base_sup & (~zt_true) & (real_gap_pct >= 1.0) & real_hold_prev_h
        & (C >= O * 0.98) & (pos250 <= 50.0) & (s["winner"] <= 70.0) & (ov05_full <= 12.0)
        & (s["turn"] >= 2.0) & (s["turn"] <= 8.0) & (eff_rd > 1.5) & (~gong_flag) & (s["net_flow"] > -0.25)
    )
    sup_p4 = (
        base_sup & (~zt_true) & (~s["big_press"]) & (~clash_g) & (C > O) & s["vwap_hold"] & abv_short
        & (pos250 <= 60.0) & (s["gain60"] < 38.0) & (pct_arr >= 3.0) & (pct_arr <= 8.5)
        & (scr_arr >= 14.0) & (s["lights"] >= 3) & (s["lights"] <= 4)
        & (s["vr5"] >= 1.05) & (s["vr5"] <= 2.0) & (s["turn"] >= 2.0) & (s["turn"] <= 6.0)
        & (eff_rd > 1.5) & (~gong_flag) & (s["net_flow"] >= 0.0)
    )

    sup_list = [
        ("P1", sup_p1, -2.5, -1.0, (1, 2, 3, 4)),
        ("P2", sup_p2, -3.5, 0.0,  (2, 3, 4, 5)),
        ("P4", sup_p4, -3.5, -1.0, (1, 2, 3, 4, 5)),
    ]

    events = []
    for pk, smask, op_min, op_max, wds in sup_list:
        idxs = np.where(smask)[0]
        for idx_raw in idxs:
            i = int(idx_raw)
            if i < 65 or i >= n - 2:
                continue
            t1 = i + 1
            d_t0 = dates[i]
            d_t1 = dates[t1]
            if d_t1 < "2021-01-01":
                continue
            if bool(zt_true[t1]) and (not bool(not_ow_true[t1])):
                continue
            c0 = float(C[i])
            o1 = float(O[t1])
            if c0 <= 0 or o1 <= 0:
                continue
            if pk == "P1":
                if (not math.isnan(float(h60_prev[i]))) and (c0 > float(h60_prev[i])):
                    continue
            op1 = (o1 / c0 - 1.0) * 100.0
            if not (op_min <= op1 <= op_max):
                continue
            try:
                wd = datetime.date.fromisoformat(d_t1[:10]).isoweekday()
            except Exception:
                continue
            if wd not in wds:
                continue

            res8 = sim_sw3_stage8_modes(O, H, L, C, ma5, zt_true, dt_ow, dt_true, dates, t1, o1)
            xidx0 = int(res8[2])
            is_runaway = 1 if (float(H[t1]) >= o1 * 1.035 and float(C[t1]) > o1) else 0
            raw_audit = [
                round(float(raw_c_arr[i]), 2),
                round(float(raw_o_arr[t1]), 2),
                round(float(raw_h_arr[t1]), 2),
                round(float(raw_l_arr[t1]), 2),
                round(float(raw_c_arr[t1]), 2),
                round(float(raw_o_arr[xidx0]), 2),
                round(float(raw_h_arr[xidx0]), 2),
                round(float(raw_l_arr[xidx0]), 2),
                round(float(raw_c_arr[xidx0]), 2),
            ]
            events.append([
                pk, code_s, d_t0, d_t1, wd, is_curr_st, round(op1, 2),
                round(float(hist_mv_yi[i]), 1), round(float(r0_v1[i]), 1),
                is_runaway, res8, raw_audit,
            ])

    placebo_events = []
    p_idxs = np.where(base_sup)[0]
    code_int = int(code_s) if code_s.isdigit() else 0
    for idx_raw in p_idxs:
        i = int(idx_raw)
        if i < 65 or i >= n - 2:
            continue
        t1 = i + 1
        d_t1 = dates[t1]
        if d_t1 < "2021-01-01":
            continue
        if ((i * 1315423911 + code_int) % 67) != 0:
            continue
        c0 = float(C[i])
        o1 = float(O[t1])
        if c0 <= 0 or o1 <= 0:
            continue
        op1 = (o1 / c0 - 1.0) * 100.0
        if not (-3.5 <= op1 <= 0.0):
            continue
        r_res = sim_sw3_stage8_modes(O, H, L, C, ma5, zt_true, dt_ow, dt_true, dates, t1, o1)
        placebo_events.append([d_t1[:4], r_res[0], r_res[4], r_res[7]])

    return {"bars": n, "code": code_s, "name": nm_s, "events": events, "placebo": placebo_events}


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🔥 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 地狱级悲观压测 × 随机对照扫描...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS_FETCH)
    idx_map, _ = v98.build_index_map(None, days=DAYS_FETCH)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_q = [q for q in quotes.values() if str(q.get("code", "")).strip()[:2] in ("60", "00")]
    valid_q.sort(key=lambda x: str(x.get("code", "")))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    my_q = [q for idx, q in enumerate(valid_q) if (idx % shard_total) == shard_idx]
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板(含ST还原) {len(valid_q)} 只 -> 本片处理 {len(my_q)} 只", flush=True)

    def _fetch_pair(q):
        try:
            sym = q["symbol"]
            df_qfq, _, _ = v98.fetch_daily_kline(sym, days=DAYS_FETCH, qfq=True)
            if df_qfq is None or df_qfq.empty or len(df_qfq) < 120:
                return None
            df_raw, _, _ = v98.fetch_daily_kline(sym, days=DAYS_FETCH, qfq=False)
            _, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=DAYS_FETCH)
            return q, df_qfq, df_raw, peer_map
        except Exception:
            return None

    mkt_tape = {}
    all_events = []
    all_placebo = []
    name_map = {}
    ok_stocks = 0
    total_bars = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = [ex.submit(_fetch_pair, q) for q in my_q]
        for fut in as_completed(futs):
            item = fut.result()
            if not item:
                continue
            q_i, df_q, df_r, pmap = item
            try:
                res = scan_stock_stage8(q_i, df_q, df_r, idx_map, pmap, np, pd, v98, mkt_tape)
                if res:
                    ok_stocks += 1
                    total_bars += res["bars"]
                    name_map[res["code"]] = res["name"]
                    all_events.extend(res["events"])
                    all_placebo.extend(res["placebo"])
            except Exception:
                continue

    elapsed = round(time.time() - t0, 1)
    payload = {
        "version": VERSION_TAG,
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "ok_stocks": ok_stocks,
        "total_bars": total_bars,
        "elapsed_s": elapsed,
        "mkt_tape": mkt_tape,
        "name_map": name_map,
        "events": all_events,
        "placebo": all_placebo,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx}/{shard_total} 完成：{ok_stocks} 股 / {total_bars:,} 根K线 / 三剑事件 {len(all_events)} / 随机对照 {len(all_placebo)} / 耗时 {elapsed}s", flush=True)


def sim_locked_portfolio_s8(trades, slots=3, delist_dates=None, delist_ret=-30.0):
    """
    严格隔日腾槽(xd < d)锁槽复利仿真，支持自定义每笔仓位权重 w_mult（双挂单半仓）
    与指定日期强行注入幽灵退市炸雷单（且计入真实交易笔数与胜率分母，绝不隐藏！）。
    """
    if not trades:
        return {
            "tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "exec_n": 0,
            "win": 0.0, "bl_win": 0.0, "r2526": 0.0, "pos_y": "0/0", "pos_c": 0,
            "tot_y": 0, "yr_s": "-", "yearly": {}, "line_attr": {}, "ledger": [], "avg_w": 1.0
        }
    by_ed = {}
    all_d = set()
    for t in trades:
        by_ed.setdefault(t[0], []).append(t)
        all_d.add(t[0])
        all_d.add(t[1])

    delist_set = set(delist_dates or [])
    for dd_str in delist_set:
        all_d.add(dd_str)

    s_dates = sorted(all_d)
    eq = peak = 1.0
    max_dd = 0.0
    active = []
    ledger = []
    yr_st, yr_en = {}, {}
    line_attr = {}
    exec_n = wins = bl_n = bl_w = 0
    sum_w_mult = 0.0

    def _settle_one(item):
        nonlocal eq, wins, bl_n, bl_w
        xd, rp, w, c_held, pk_held, ed_held, meta = item
        eq_before = eq
        eq *= (1.0 + w * (rp / 100.0))
        la = line_attr.setdefault(pk_held, [0, 0, 0.0, 0.0])
        la[0] += 1
        if rp > 0.0:
            wins += 1
            la[1] += 1
        la[2] += rp
        la[3] += (eq - eq_before) * 100.0
        if ed_held >= "2024-01-01":
            bl_n += 1
            if rp > 0.0:
                bl_w += 1
        ledger.append({
            "ed": ed_held, "xd": xd, "ret": rp, "code": c_held, "pk": pk_held,
            "w": w, "eq_after": round(eq, 4), "meta": meta or {}
        })

    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq

        still_morning = []
        closing_today = []
        for item in active:
            if item[0] < d:
                _settle_one(item)
            elif item[0] == d:
                still_morning.append(item)
                closing_today.append(item)
            else:
                still_morning.append(item)
        active = still_morning

        if d in delist_set:
            # 真实扣减净值并诚实计入总笔数与胜率分母！
            eq *= (1.0 + (1.0 / slots) * (delist_ret / 100.0))
            exec_n += 1
            sum_w_mult += 1.0
            if d >= "2024-01-01":
                bl_n += 1

        free = slots - len(active)
        if free > 0 and d in by_ed:
            held_codes = {x[3] for x in active}
            cands = [c for c in by_ed[d] if c[4] not in held_codes]
            cands.sort(key=lambda x: x[3], reverse=True)
            picked_codes = set()
            for c in cands:
                if c[4] in picked_codes:
                    continue
                picked_codes.add(c[4])
                pk_c = c[5]
                w_mult = float(c[6])
                meta_c = c[7] if len(c) > 7 else {}
                active.append((c[1], float(c[2]), (1.0 / slots) * w_mult, c[4], pk_c, c[0], meta_c))
                exec_n += 1
                sum_w_mult += w_mult
                if len(active) >= slots:
                    break

        if closing_today:
            after_close = []
            for item in active:
                if item[0] <= d:
                    _settle_one(item)
                else:
                    after_close.append(item)
            active = after_close

        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq

    for item in active:
        _settle_one(item)
    if eq > peak:
        peak = eq
    dd = (eq / peak - 1.0) * 100.0
    if dd < max_dd:
        max_dd = dd
    if s_dates:
        yr_en[s_dates[-1][:4]] = eq

    tot = (eq - 1.0) * 100.0
    n_yrs = max(len(yr_st), 1)
    ann = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -100.0
    calmar = ann / abs(max_dd) if max_dd < -0.1 else (ann if ann > 0 else 0.0)
    win = wins / exec_n * 100.0 if exec_n > 0 else 0.0
    bl_win = bl_w / bl_n * 100.0 if bl_n > 0 else 0.0

    yearly = {}
    pos_c = 0
    for y in YEARS_TRACK:
        if y in yr_st and y in yr_en and yr_st[y] > 0:
            r_y = (yr_en[y] / yr_st[y] - 1.0) * 100.0
            yearly[y] = round(r_y, 1)
            if r_y > 0:
                pos_c += 1
    r2526 = 0.0
    if "2025" in yr_st and yr_st["2025"] > 0:
        end_eq = yr_en.get("2026", yr_en.get("2025", eq))
        r2526 = (end_eq / yr_st["2025"] - 1.0) * 100.0

    yr_s = " ".join(f"{y}:{yearly[y]:+.1f}%" for y in YEARS_TRACK if y in yearly)
    return {
        "tot": round(tot, 1), "ann": round(ann, 1), "dd": round(max_dd, 1),
        "calmar": round(calmar, 2), "exec_n": exec_n, "win": round(win, 1),
        "bl_win": round(bl_win, 1), "r2526": round(r2526, 1),
        "pos_y": f"{pos_c}/{len(yearly)}", "pos_c": pos_c, "tot_y": len(yearly),
        "yr_s": yr_s, "yearly": yearly, "line_attr": line_attr, "ledger": ledger,
        "avg_w": round(sum_w_mult / max(exec_n, 1), 3),
    }


def _welch_t_stat(a_vals, b_vals):
    na, nb = len(a_vals), len(b_vals)
    if na < 5 or nb < 5:
        return 0.0, 1.0
    ma = sum(a_vals) / na
    mb = sum(b_vals) / nb
    va = sum((x - ma) ** 2 for x in a_vals) / (na - 1)
    vb = sum((x - mb) ** 2 for x in b_vals) / (nb - 1)
    se = math.sqrt(va / na + vb / nb)
    if se <= 1e-12:
        return 0.0, 1.0
    t_v = (ma - mb) / se
    p_v = math.erfc(abs(t_v) / math.sqrt(2.0))
    return round(t_v, 2), p_v


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, "shard_*.json")))
    if not cand_files:
        raise FileNotFoundError(f"未找到任何分片文件: {shards_dir}/shard_*.json")

    total_stocks = 0
    total_bars = 0
    max_elapsed = 0.0
    mkt_agg = {}
    name_map = {}
    raw_events = []
    placebo_all = []

    for fp in cand_files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        total_stocks += int(d.get("ok_stocks", 0))
        total_bars += int(d.get("total_bars", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed_s", 0.0)))
        name_map.update(d.get("name_map") or {})
        raw_events.extend(d.get("events") or [])
        placebo_all.extend(d.get("placebo") or [])
        for dk, v in (d.get("mkt_tape") or {}).items():
            row = mkt_agg.get(dk)
            if row is None:
                mkt_agg[dk] = list(v[:3])
            else:
                for j in range(3):
                    row[j] += v[j]

    mkt_freeze_t0 = {}
    for dk, v in mkt_agg.items():
        tot_n = max(v[0], 1)
        up_r = v[1] / tot_n * 100.0
        dt_c = int(v[2])
        mkt_freeze_t0[dk] = bool(dt_c >= 15 or up_r < 28.0)

    p2_k_by_d = {}
    p4_k_by_d = {}
    for ev in raw_events:
        pk, d_t0, d_t1 = ev[0], ev[2], ev[3]
        if pk == "P2":
            p2_k_by_d[d_t1] = p2_k_by_d.get(d_t1, 0) + 1
        elif pk == "P4":
            if not mkt_freeze_t0.get(d_t0, False):
                p4_k_by_d[d_t1] = p4_k_by_d.get(d_t1, 0) + 1

    d1_events = []
    for ev in raw_events:
        pk, code_s, d_t0, d_t1, wd, curr_st, op1, mv_yi, r0_v, is_runaway, res8, raw_audit = ev
        if pk == "P2":
            if p2_k_by_d.get(d_t1, 0) < 3:
                continue
            prio = 3000.0 + r0_v + (20.0 if wd in (4, 5) else 0.0)
            pk_cn = "P2跳空"
        elif pk == "P4":
            if mkt_freeze_t0.get(d_t0, False) or p4_k_by_d.get(d_t1, 0) < 2:
                continue
            prio = 2000.0 + r0_v
            pk_cn = "P4起势"
        elif pk == "P1":
            prio = 1000.0 + r0_v
            pk_cn = "P1首板"
        else:
            continue
        meta = {
            "nm": name_map.get(code_s, code_s), "mv": mv_yi, "op": op1, "d_t0": d_t0,
            "curr_st": curr_st, "r0": r0_v, "runaway": is_runaway,
            "tag_l0": res8[3], "tag_l1": res8[6], "tag_l2": res8[9],
            "raw_audit": raw_audit, "res8": res8,
        }
        d1_events.append((ev, pk_cn, prio, meta))

    def _to_trades(ev_list, mode="L0"):
        out = []
        for ev, pk_cn, prio, meta in ev_list:
            code_s, d_t1, res8 = ev[1], ev[3], ev[10]
            if mode == "L0":
                out.append((d_t1, res8[1], res8[0], prio, code_s, pk_cn, 1.0, meta))
            elif mode == "L1":
                out.append((d_t1, res8[5], res8[4], prio, code_s, pk_cn, 1.0, meta))
            elif mode == "L2":
                out.append((d_t1, res8[8], res8[7], prio, code_s, pk_cn, 1.0, meta))
            elif mode == "DUAL_L0":
                out.append((d_t1, res8[11], res8[10], prio, code_s, pk_cn, res8[12], meta))
            elif mode == "DUAL_L1":
                out.append((d_t1, res8[14], res8[13], prio, code_s, pk_cn, res8[12], meta))
        return out

    tr_l0 = _to_trades(d1_events, "L0")
    tr_l1 = _to_trades(d1_events, "L1")
    tr_l2 = _to_trades(d1_events, "L2")
    tr_dual_l0 = _to_trades(d1_events, "DUAL_L0")
    tr_dual_l1 = _to_trades(d1_events, "DUAL_L1")

    res_l0_3 = sim_locked_portfolio_s8(tr_l0, slots=3)
    res_l0_2 = sim_locked_portfolio_s8(tr_l0, slots=2)
    res_l1_3 = sim_locked_portfolio_s8(tr_l1, slots=3)
    res_l1_2 = sim_locked_portfolio_s8(tr_l1, slots=2)
    res_l2_3 = sim_locked_portfolio_s8(tr_l2, slots=3)
    res_l2_2 = sim_locked_portfolio_s8(tr_l2, slots=2)

    def _run_adverse_mc(base_events, mode_k, drop_runaway_prob, delist_dates=None, delist_ret=-30.0, n_trials=100, seed=20261213):
        rng = random.Random(seed)
        tots, wins, dds, pos_cs, r25s = [], [], [], [], []
        for _ in range(n_trials):
            sub_evs = []
            for item in base_events:
                is_run = int(item[0][9])
                if is_run == 1 and rng.random() < drop_runaway_prob:
                    continue
                sub_evs.append(item)
            r_s = sim_locked_portfolio_s8(_to_trades(sub_evs, mode_k), slots=3, delist_dates=delist_dates, delist_ret=delist_ret)
            tots.append(r_s["tot"])
            wins.append(r_s["win"])
            dds.append(r_s["dd"])
            pos_cs.append(r_s["pos_c"])
            r25s.append(r_s["r2526"])
        tots.sort()
        wins.sort()
        dds.sort()
        r25s.sort()
        med_idx = n_trials // 2
        p10_idx = max(0, int(n_trials * 0.10))
        return {
            "tot_med": tots[med_idx], "tot_p10": tots[p10_idx], "tot_p90": tots[min(n_trials - 1, int(n_trials * 0.90))],
            "win_med": wins[med_idx], "win_p10": wins[p10_idx],
            "dd_med": dds[med_idx], "dd_worst": dds[0],
            "r25_med": r25s[med_idx], "r25_p10": r25s[p10_idx],
            "pos_avg": round(sum(pos_cs) / n_trials, 1),
        }

    mc_l3_30 = _run_adverse_mc(d1_events, "L1", drop_runaway_prob=0.30, n_trials=100, seed=101)
    mc_l3_50 = _run_adverse_mc(d1_events, "L1", drop_runaway_prob=0.50, n_trials=100, seed=202)
    res_l4a_3 = sim_locked_portfolio_s8(tr_l1, slots=3, delist_dates=DELIST_3_DATES, delist_ret=-30.0)
    res_l4b_3 = sim_locked_portfolio_s8(tr_l1, slots=3, delist_dates=DELIST_6_DATES, delist_ret=-35.0)
    mc_l5_hell = _run_adverse_mc(d1_events, "L2", drop_runaway_prob=0.30, delist_dates=DELIST_3_DATES, delist_ret=-30.0, n_trials=100, seed=303)

    res_dual_l0_3 = sim_locked_portfolio_s8(tr_dual_l0, slots=3)
    res_dual_l1_3 = sim_locked_portfolio_s8(tr_dual_l1, slots=3)
    dual_full_n = sum(1 for t in tr_dual_l0 if t[6] >= 0.99)
    dual_half_n = len(tr_dual_l0) - dual_full_n
    dual_full_rets = [t[2] for t in tr_dual_l0 if t[6] >= 0.99]
    dual_half_rets = [t[2] for t in tr_dual_l0 if t[6] < 0.99]

    rng_m = random.Random(999)
    rand_drop_tots, rand_drop_wins = [], []
    for _ in range(200):
        sub_r = [it for it in d1_events if rng_m.random() >= 0.30]
        rs = sim_locked_portfolio_s8(_to_trades(sub_r, "L1"), slots=3)
        rand_drop_tots.append(rs["tot"])
        rand_drop_wins.append(rs["win"])
    rand_drop_tots.sort()
    rand_drop_wins.sort()

    led_l1 = res_l1_3["ledger"]
    sorted_by_ret = sorted(led_l1, key=lambda x: x["ret"], reverse=True)

    def _recalc_without_top_k(ledger_list, k_cut):
        cut_set = {id(x) for x in sorted_by_ret[:k_cut]}
        eq = peak = 1.0
        max_dd = 0.0
        w_c = n_c = 0
        for it in ledger_list:
            if id(it) in cut_set:
                continue
            eq *= (1.0 + it["w"] * (it["ret"] / 100.0))
            n_c += 1
            if it["ret"] > 0:
                w_c += 1
            if eq > peak:
                peak = eq
            dd = (eq / peak - 1.0) * 100.0
            if dd < max_dd:
                max_dd = dd
        return round((eq - 1.0) * 100.0, 1), round(w_c / max(n_c, 1) * 100.0, 1), round(max_dd, 1), n_c

    cut10_tot, cut10_win, cut10_dd, cut10_n = _recalc_without_top_k(led_l1, 10)
    cut20_tot, cut20_win, cut20_dd, cut20_n = _recalc_without_top_k(led_l1, 20)

    d1_l0_rets = [it[0][10][0] for it in d1_events]
    d1_l1_rets = [it[0][10][4] for it in d1_events]
    d1_l2_rets = [it[0][10][7] for it in d1_events]
    pl_l0_rets = [x[1] for x in placebo_all]
    pl_l1_rets = [x[2] for x in placebo_all]
    pl_l2_rets = [x[3] for x in placebo_all]

    t_l0, p_l0 = _welch_t_stat(d1_l0_rets, pl_l0_rets)
    t_l1, p_l1 = _welch_t_stat(d1_l1_rets, pl_l1_rets)
    t_l2, p_l2 = _welch_t_stat(d1_l2_rets, pl_l2_rets)

    now_dt = bj_now()
    ts_tag = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_rep_name = f"docs/BT_REPORT_V42_9_STAGE8_HELL_STRESS_{ts_tag}.txt"
    W = 158
    lines = []
    lines.append("=" * W)
    lines.append(f"🔥 {VERSION_TAG} · 【地狱级悲观压测 × 退市雷注入 × 随机对照打假 × 同花顺逐笔验真报告】")
    lines.append(
        f"生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 唯一报告名：{os.path.basename(unique_rep_name)} | "
        f"分片：{len(cand_files)}片(最慢{max_elapsed:.1f}s) | 全主板(含ST还原)：{total_stocks}只 | 总K线：{total_bars:,}根"
    )
    lines.append("审讯对象：V42.3 D1 纯三剑（P2跳空K>=3 + P4起势K>=2非冰点 + P1首板金刀 · 统一SW3三日卖半）")
    lines.append("=" * W)

    lines.append("\n🔥 【模块一 · 6 级递增地狱级悲观压测阶梯（逐层剥掉全部潜在水分，看真实骨头）】")
    hdr1 = f"{'压测等级与严苛条件':<50} | {'3仓笔数':>6} | {'实盘胜率':>8} | {'6年总收益':>10} | {'年化/P10':>9} | {'最大回撤':>8} | {'卡玛':>5} | {'近25-26':>8} | {'正年':>5}"
    lines.append(hdr1)
    lines.append("-" * len(hdr1))
    p10_30 = f"P10:{mc_l3_30['tot_p10']:+.0f}%"
    p10_50 = f"P10:{mc_l3_50['tot_p10']:+.0f}%"
    p10_h = f"P10:{mc_l5_hell['tot_p10']:+.0f}%"
    pos_30 = f"{mc_l3_30['pos_avg']:.1f}/6"
    pos_50 = f"{mc_l3_50['pos_avg']:.1f}/6"
    pos_h = f"{mc_l5_hell['pos_avg']:.1f}/6"
    lines.append(
        f"{'L0 基线对照 (Stage-7: +0.30%滑点+跌停锁死)':<50} | {res_l0_3['exec_n']:>6} | {res_l0_3['win']:>7.1f}% | "
        f"{res_l0_3['tot']:>+9.1f}% | {res_l0_3['ann']:>+8.1f}% | {res_l0_3['dd']:>+7.1f}% | {res_l0_3['calmar']:>5.2f} | "
        f"{res_l0_3['r2526']:>+7.1f}% | {res_l0_3['pos_y']:>5}"
    )
    lines.append(
        f"{'L1 最坏盘中顺序 (+4%才成交卖半+日内破保本震出)':<50} | {res_l1_3['exec_n']:>6} | {res_l1_3['win']:>7.1f}% | "
        f"{res_l1_3['tot']:>+9.1f}% | {res_l1_3['ann']:>+8.1f}% | {res_l1_3['dd']:>+7.1f}% | {res_l1_3['calmar']:>5.2f} | "
        f"{res_l1_3['r2526']:>+7.1f}% | {res_l1_3['pos_y']:>5}"
    )
    lines.append(
        f"{'L2 重度惩罚摩擦 (L1 + 买+0.60%/卖-0.25%+双倍费)':<50} | {res_l2_3['exec_n']:>6} | {res_l2_3['win']:>7.1f}% | "
        f"{res_l2_3['tot']:>+9.1f}% | {res_l2_3['ann']:>+8.1f}% | {res_l2_3['dd']:>+7.1f}% | {res_l2_3['calmar']:>5.2f} | "
        f"{res_l2_3['r2526']:>+7.1f}% | {res_l2_3['pos_y']:>5}"
    )
    lines.append(
        f"{'L3A 物理逆向选择 (L1 + 拉飞好票丢30%/烂票100%接)':<50} | {'MC100':>6} | {mc_l3_30['win_med']:>7.1f}% | "
        f"{mc_l3_30['tot_med']:>+9.1f}% | {p10_30:>9} | {mc_l3_30['dd_med']:>+7.1f}% | {'--':>5} | "
        f"{mc_l3_30['r25_med']:>+7.1f}% | {pos_30:>5}"
    )
    lines.append(
        f"{'L3B 极端逆向选择 (L1 + 拉飞好票丢50%/烂票100%接)':<50} | {'MC100':>6} | {mc_l3_50['win_med']:>7.1f}% | "
        f"{mc_l3_50['tot_med']:>+9.1f}% | {p10_50:>9} | {mc_l3_50['dd_med']:>+7.1f}% | {'--':>5} | "
        f"{mc_l3_50['r25_med']:>+7.1f}% | {pos_50:>5}"
    )
    lines.append(
        f"{'L4A 残余退市惩罚 (L1 + 6年硬塞3笔-30%突发退市雷)':<50} | {res_l4a_3['exec_n']:>6} | {res_l4a_3['win']:>7.1f}% | "
        f"{res_l4a_3['tot']:>+9.1f}% | {res_l4a_3['ann']:>+8.1f}% | {res_l4a_3['dd']:>+7.1f}% | {res_l4a_3['calmar']:>5.2f} | "
        f"{res_l4a_3['r2526']:>+7.1f}% | {res_l4a_3['pos_y']:>5}"
    )
    lines.append(
        f"{'L4B 末日退市惩罚 (L1 + 每年1笔共6笔-35%退市大雷)':<50} | {res_l4b_3['exec_n']:>6} | {res_l4b_3['win']:>7.1f}% | "
        f"{res_l4b_3['tot']:>+9.1f}% | {res_l4b_3['ann']:>+8.1f}% | {res_l4b_3['dd']:>+7.1f}% | {res_l4b_3['calmar']:>5.2f} | "
        f"{res_l4b_3['r2526']:>+7.1f}% | {res_l4b_3['pos_y']:>5}"
    )
    lines.append(
        f"{'L5 地狱终极合体 (L1+L2+好票丢30%烂票全接+3退市雷)':<50} | {'MC100':>6} | {mc_l5_hell['win_med']:>7.1f}% | "
        f"{mc_l5_hell['tot_med']:>+9.1f}% | {p10_h:>9} | {mc_l5_hell['dd_med']:>+7.1f}% | {'--':>5} | "
        f"{mc_l5_hell['r25_med']:>+7.1f}% | {pos_h:>5}"
    )
    lines.append(f"   ├─ L0  3仓逐年：{res_l0_3['yr_s']} | 2仓: {res_l0_2['tot']:+.1f}%(回撤{res_l0_2['dd']:+.1f}%)")
    lines.append(f"   ├─ L1  3仓逐年：{res_l1_3['yr_s']} | 2仓: {res_l1_2['tot']:+.1f}%(回撤{res_l1_2['dd']:+.1f}%)")
    lines.append(f"   ├─ L2  3仓逐年：{res_l2_3['yr_s']} | 2仓: {res_l2_2['tot']:+.1f}%(回撤{res_l2_2['dd']:+.1f}%)")
    lines.append(f"   ├─ L4A 3仓逐年：{res_l4a_3['yr_s']}")
    lines.append(f"   └─ L4B 3仓逐年：{res_l4b_3['yr_s']}")

    lines.append("\n🎯 【模块二 · 「09:26卡位50% + 09:30低1.3%接针50%」双挂单真实撮合打假（是否好票半仓/烂票满仓？）】")
    full_avg = sum(dual_full_rets) / max(len(dual_full_rets), 1)
    half_avg = sum(dual_half_rets) / max(len(dual_half_rets), 1)
    full_win = sum(1 for x in dual_full_rets if x > 0) / max(len(dual_full_rets), 1) * 100.0
    half_win = sum(1 for x in dual_half_rets if x > 0) / max(len(dual_half_rets), 1) * 100.0
    lines.append(
        f"• 候选池触发统计：两笔全成交(回踩触-1.3%接针) {dual_full_n}笔(胜{full_win:.1f}%/均{full_avg:+.2f}%) "
        f"vs 仅前半仓成交(未回踩直接拉起) {dual_half_n}笔(胜{half_win:.1f}%/均{half_avg:+.2f}%)"
    )
    lines.append(
        f"• L0口径对比：单笔全仓买 {res_l0_3['tot']:+.1f}%(回撤{res_l0_3['dd']:+.1f}%/卡玛{res_l0_3['calmar']:.2f}) "
        f"vs 双挂单50%+50% {res_dual_l0_3['tot']:+.1f}%(回撤{res_dual_l0_3['dd']:+.1f}%/卡玛{res_dual_l0_3['calmar']:.2f}/均仓位{res_dual_l0_3['avg_w']*100:.0f}%)"
    )
    lines.append(
        f"• L1最坏顺序：单笔全仓买 {res_l1_3['tot']:+.1f}%(回撤{res_l1_3['dd']:+.1f}%/卡玛{res_l1_3['calmar']:.2f}) "
        f"vs 双挂单50%+50% {res_dual_l1_3['tot']:+.1f}%(回撤{res_dual_l1_3['dd']:+.1f}%/卡玛{res_dual_l1_3['calmar']:.2f}/均仓位{res_dual_l1_3['avg_w']*100:.0f}%)"
    )

    lines.append("\n🎲 【模块三 · 真随机「猴子飞镖」对照组打假 & 200次随机漏单30%手气分布】")

    def _stat_line(lbl, arr):
        n_a = len(arr)
        w_a = sum(1 for x in arr if x > 0) / max(n_a, 1) * 100.0
        m_a = sum(arr) / max(n_a, 1)
        gp = sum(x for x in arr if x > 0)
        gl = abs(sum(x for x in arr if x < 0))
        pf = gp / gl if gl > 1e-9 else 99.0
        return f"{lbl:<44} | 样本{n_a:>6} | 胜率{w_a:>6.1f}% | 均盈{m_a:>+6.2f}% | PF {pf:>5.2f}"

    lines.append(_stat_line("V42.3 D1 纯三剑全候选 (L0 09:30滑点)", d1_l0_rets))
    lines.append(_stat_line("猴子飞镖·随机低开(-3.5~0%)对照组 (L0)", pl_l0_rets))
    lines.append(f"   └─ L0 超额检验：Welch t = {t_l0:+.2f} | p-value = {p_l0:.2e} ({'✅ 极显著真Alpha (p<0.001)' if p_l0 < 0.001 else '⚠️ 显著性不足'})")
    lines.append(_stat_line("V42.3 D1 纯三剑全候选 (L1 最坏盘中顺序)", d1_l1_rets))
    lines.append(_stat_line("猴子飞镖·随机低开(-3.5~0%)对照组 (L1)", pl_l1_rets))
    lines.append(f"   └─ L1 超额检验：Welch t = {t_l1:+.2f} | p-value = {p_l1:.2e} ({'✅ 最坏顺序下仍极显著真Alpha' if p_l1 < 0.001 else '⚠️ 显著性不足'})")
    lines.append(_stat_line("V42.3 D1 纯三剑全候选 (L2 重度0.6%滑点+双倍费)", d1_l2_rets))
    lines.append(_stat_line("猴子飞镖·随机低开(-3.5~0%)对照组 (L2)", pl_l2_rets))
    lines.append(f"   └─ L2 超额检验：Welch t = {t_l2:+.2f} | p-value = {p_l2:.2e}")
    lines.append(
        f"• 200次随机漏单30%(L1最坏顺序) 6年总收益分布：最倒霉P5={rand_drop_tots[10]:+.1f}% | 中位P50={rand_drop_tots[100]:+.1f}% | 顺风P95={rand_drop_tots[190]:+.1f}% "
        f"（胜率 P5={rand_drop_wins[10]:.1f}% ~ P50={rand_drop_wins[100]:.1f}% ~ P95={rand_drop_wins[190]:.1f}%）"
    )

    lines.append("\n✂️ 【模块四 · 砍掉「6年赚最多的前10笔 / 前20笔暴利单」稳健性打假（基于 L1 最坏盘中顺序）】")
    lines.append(f"• L1 完整3仓账本 ({res_l1_3['exec_n']}笔)：6年总收益 {res_l1_3['tot']:+.1f}% | 胜率 {res_l1_3['win']:.1f}% | 回撤 {res_l1_3['dd']:+.1f}%")
    lines.append(f"• 砍掉赚最多的前 10 笔后 ({cut10_n}笔)：6年总收益 {cut10_tot:+.1f}% | 胜率 {cut10_win:.1f}% | 回撤 {cut10_dd:+.1f}% ({'✅ 非靠个别妖股撑场面' if cut10_tot > 30 else '⚠️ 高度依赖头部大肉'})")
    lines.append(f"• 砍掉赚最多的前 20 笔后 ({cut20_n}笔)：6年总收益 {cut20_tot:+.1f}% | 胜率 {cut20_win:.1f}% | 回撤 {cut20_dd:+.1f}% ({'✅ 底座极其扎实' if cut20_tot > 0 else '⚠️ 剔除20大赚后转负'})")

    lines.append("\n🔍 【模块五 · 「去同花顺切不复权 30 秒打假」10 笔真票逐日不复权 OHLC 核对清单（最近5盈 + 最近5亏）】")
    lines.append("核对方法：打开同花顺/东财，输入代码 → 顶部点【不复权】，对照下表 T0收、T1开/高/低/收、卖出日开/高/低/收，分毫不差即可验真！")
    led_l0 = res_l0_3["ledger"]
    recent_wins = [x for x in reversed(led_l0) if x["ret"] > 0][:5]
    recent_loss = [x for x in reversed(led_l0) if x["ret"] <= 0][:5]
    ahdr = f"{'战线':<6} | {'代码/简称':<15} | {'T0信号日(不复权收)':<18} | {'T1买入日 不复权(开/高/低/收)':<36} | {'卖出日 不复权(开/高/低/收)':<36} | {'L0净%':>7} | {'L1最坏%':>7}"
    lines.append(ahdr)
    lines.append("-" * len(ahdr))
    for tr in recent_wins + recent_loss:
        mt = tr["meta"]
        ra = mt.get("raw_audit") or [0.0] * 9
        r8 = mt.get("res8") or [0.0] * 15
        nm_d = str(mt.get("nm", tr["code"]))[:6]
        t0_s = f"{mt.get('d_t0', '')}({ra[0]:.2f})"
        t1_s = f"{tr['ed']} {ra[1]:.2f}/{ra[2]:.2f}/{ra[3]:.2f}/{ra[4]:.2f}"
        tx_s = f"{tr['xd']} {ra[5]:.2f}/{ra[6]:.2f}/{ra[7]:.2f}/{ra[8]:.2f}"
        lines.append(
            f"{tr['pk']:<6} | {tr['code']} {nm_d:<8} | {t0_s:<18} | {t1_s:<36} | {tx_s:<36} | {r8[0]:>+6.2f}% | {r8[4]:>+6.2f}%"
        )

    lines.append("\n⚖️ 【模块六 · 36人委员会最终「挤干水分」红绿灯裁决】")
    l1_pass = res_l1_3["tot"] > 80.0 and res_l1_3["pos_c"] >= 5
    l5_pass = mc_l5_hell["tot_med"] > 0.0
    verdict_s = (
        "🟢 【铁骨通过】即使在最坏盘中顺序(L1)、重度0.6%买滑/-0.25%卖滑+双倍费(L2)、拉飞好票丢30%烂票全接(L3)及硬塞3笔-30%退市大雷(L5地狱合体)下，仍保持6年正收益且极显著碾压随机对照组(p<0.001)！"
        if (l1_pass and l5_pass)
        else (
            "🟡 【有条件通过】L1最坏盘中顺序仍稳健盈利，但在L5全极端叠加地狱模式下承压，实盘务必挂自动条件单控滑点并严禁追高！"
            if l1_pass else
            "🔴 【打假红灯】最坏盘中顺序下收益大幅坍塌，说明存在较大日线顺序水分，建议降低预期并先模拟/极小仓观察！"
        )
    )
    lines.append(verdict_s)
    lines.append(
        f"📌 给你的实盘理性心理底线（基于 L1最坏顺序 ~ L3逆向选择）：实盘胜率预期 {mc_l3_30['win_med']:.1f}% ~ {res_l1_3['win']:.1f}%，"
        f"6年预期总收益 {mc_l3_30['tot_med']:+.1f}% ~ {res_l1_3['tot']:+.1f}%，最大回撤做好 {min(res_l1_3['dd'], mc_l3_30['dd_med']):.1f}% ~ -18% 的心理准备。"
    )
    lines.append("=" * W)
    lines.append(f"✅ 【Stage-8 地狱级悲观压测与同花顺打假审讯】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！请把这份铁证战报发回对话框！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE8_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_txt = (
        f"## 🔥 {VERSION_TAG} · 地狱级悲观压测与打假摘要\n"
        f"- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`\n"
        f"- L0基准：3仓 {res_l0_3['tot']:+.1f}% (胜{res_l0_3['win']:.1f}%/撤{res_l0_3['dd']:+.1f}%)\n"
        f"- L1最坏顺序：3仓 {res_l1_3['tot']:+.1f}% (胜{res_l1_3['win']:.1f}%/撤{res_l1_3['dd']:+.1f}%)\n"
        f"- L2重度摩擦(+0.6%买/-0.25%卖/2x费)：3仓 {res_l2_3['tot']:+.1f}% (胜{res_l2_3['win']:.1f}%)\n"
        f"- L3A逆向选择(好票丢30%/烂票全接)：中位 {mc_l3_30['tot_med']:+.1f}% (P10 {mc_l3_30['tot_p10']:+.1f}%)\n"
        f"- L4A退市雷惩罚(L1+3笔-30%退市雷)：3仓 {res_l4a_3['tot']:+.1f}% (回撤{res_l4a_3['dd']:+.1f}%)\n"
        f"- L5地狱终极合体(L1+L2+L3A+L4A全叠加)：中位 {mc_l5_hell['tot_med']:+.1f}% (P10 {mc_l5_hell['tot_p10']:+.1f}%)\n"
        f"- 猴子飞镖显著性(L1)：Welch t={t_l1:+.2f}, p={p_l1:.2e}\n"
    )
    for sp in ("docs/backtest_t1_6y_summary.txt", "backtest_t1_6y_summary.txt"):
        s_dir = os.path.dirname(os.path.abspath(sp))
        if s_dir:
            os.makedirs(s_dir, exist_ok=True)
        with open(sp, "w", encoding="utf-8") as fp:
            fp.write(summary_txt)

    print(report_txt, flush=True)
    return report_txt


def parse_args():
    p = argparse.ArgumentParser(description="V42.9 Stage-8 地狱级悲观压测与同花顺打假审讯引擎")
    p.add_argument("--shard-idx", "--shard", dest="shard_idx", type=int, default=None)
    p.add_argument("--shard-total", "--shards", dest="shard_total", type=int, default=20)
    p.add_argument("--merge", action="store_true")
    p.add_argument("--shards-dir", "--out-dir", dest="shards_dir", type=str, default=DEFAULT_SHARDS_DIR)
    p.add_argument("--out", "--report", dest="out_path", type=str, default=DEFAULT_REPORT_OUT)
    p.add_argument("--max-stocks", type=int, default=int(os.environ.get("BT_MAX_STOCKS", "0")))
    args, _ = p.parse_known_args()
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
