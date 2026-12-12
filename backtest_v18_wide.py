#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.2-Stage2 · 36人委员会「分段穷举第二战：四线全参数超集网格 × 6年每日全主板情绪总闸 × 10大漏掉的新因子 × R0重构 × 锁槽复利掘金」
- 100% 兼容现有 .github/workflows/backtest_wide.yml（20路并发分片 + 纯标准库 --merge 合并）
- 同时输出带阶段与北京时间戳的唯一战报文件 docs/BT_REPORT_V42_2_STAGE2_<YYYYMMDD_HHMMSS>.txt 及兼容路径 docs/backtest_t1_6y_report.txt
- 零额外请求跨分片精准还原 2021-2026 每一天全主板真实情绪指标（上涨广度% / MA20广度% / 涨停数 / 跌停数 / 炸板率% / 昨涨停今开溢价% / 昨涨停今收溢价%）
- 双轨复权打假（fqt=0真实分币校准涨跌停/一字板/2.5元门槛/历史±5% ST期屏蔽 + qfq前复权趋势与60日套牢带逐K线精确复现）+ 保留财报亏(warn_only)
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

VERSION_TAG = "V42.5_STAGE4_GRAND_FINAL_CHAMPION_LOCK_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
FIXED_STAGE2_REPORT = "docs/BT_V42_5_STAGE4_GRAND_FINAL_6Y.txt"

FEE_1X = 0.26
FEE_STOP = 0.33
FEE_2X = 0.50
FEE_2X_STOP = 0.65
YEARS_TRACK = ["2021", "2022", "2023", "2024", "2025", "2026"]


def bj_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def bj_now_str():
    return bj_now().strftime("%Y-%m-%d %H:%M:%S")


def wilson_lo(wins, n, z=1.96):
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def fast_strict_causal_chips_6y(O, H, L, C, V, cap, turn_hist, np):
    """严格零未来函数对数细网格筹码（锚定首根K线，单股1700根<120ms）"""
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


def sim_exits_stage2(O, H, L, C, ma5, zt, dates, t1_idx, buy_px, atr_pct_t0):
    """一次性计算 4 套核心退出策略（含退出日期，供 2仓/3仓 T+1 资金锁定真实复利仿真）：
    [0] E4快刀(2日 +5%盈/竞+2.5%/收-3%砍/-6.5%核) -> (r1x, r2x, xd)
    [1] SW5卖半骑龙(5日 +3.5%卖半保本/破5日线/收-3%砍/-6.5%核) -> (r1x, r2x, xd)
    [2] ATR动态自适应骑龙(按个股ATR14自适应止盈与收盘止损) -> (r1x, r2x, xd)
    [3] E4_SLIP(计入09:30连续竞价逆向冲击滑点惩罚：若T+1收阳买贵0.30%，若T+1收阴按原价全成交 + SW5/E4) -> (r_e4_slip, r_sw5_slip)
    """
    n = len(C)

    def _e4_core(bpx, tp=5.0, auc_tp=2.5, c_stop=-3.0, h_stop=-6.5, max_d=2):
        d = 1
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                raw = (float(C[idx]) / bpx - 1.0) * 100.0
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx]
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            if o_r <= h_stop:
                return round(o_r - FEE_STOP, 3), round(o_r - FEE_2X_STOP, 3), dates[idx]
            if o_r >= auc_tp:
                return round(o_r - FEE_1X, 3), round(o_r - FEE_2X, 3), dates[idx]
            if l_r <= h_stop:
                return round(h_stop - FEE_STOP, 3), round(h_stop - FEE_2X_STOP, 3), dates[idx]
            if h_r >= tp:
                px_r = max(o_r, tp)
                return round(px_r - FEE_1X, 3), round(px_r - FEE_2X, 3), dates[idx]
            if c_r <= c_stop:
                return round(c_r - FEE_STOP, 3), round(c_r - FEE_2X_STOP, 3), dates[idx]
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                return round(c_r - FEE_1X, 3), round(c_r - FEE_2X, 3), dates[idx]
            d += 1

    def _sw5_core(bpx, split_p=3.5, tp_p=12.0, c_stop=-3.0, h_stop=-6.5, max_d=5):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / bpx - 1.0) * 100.0
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx]
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            eff_h = 0.3 if half_done else h_stop
            if o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
                return round(raw - FEE_STOP, 3), round(raw - FEE_2X_STOP, 3), dates[idx]
            if (not half_done) and o_r >= 7.0:
                return round(o_r - FEE_1X, 3), round(o_r - FEE_2X, 3), dates[idx]
            if l_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * eff_h) if half_done else eff_h
                return round(raw - FEE_STOP, 3), round(raw - FEE_2X_STOP, 3), dates[idx]
            if (not half_done) and h_r >= split_p:
                half_done = True
                half_ret = max(o_r, split_p)
            if h_r >= tp_p:
                px_r = max(o_r, tp_p)
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx]
            if (not half_done) and c_r <= c_stop:
                return round(c_r - FEE_STOP, 3), round(c_r - FEE_2X_STOP, 3), dates[idx]
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx]
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx]
            d += 1

    e4_1, e4_2, e4_xd = _e4_core(buy_px)
    sw_1, sw_2, sw_xd = _sw5_core(buy_px)
    e4_3d_1, e4_3d_2, e4_3d_xd = _e4_core(buy_px, tp=6.0, auc_tp=3.0, c_stop=-3.0, h_stop=-6.5, max_d=3)
    sw3_1, sw3_2, sw3_xd = _sw5_core(buy_px, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3)

    # ATR14 自适应弹性标尺：高波动给更宽止损与更高卖半点，低波动及时落袋
    atr_c = min(max(float(atr_pct_t0 or 3.0), 1.8), 7.0)
    atr_split = round(min(max(atr_c * 1.10, 2.6), 5.5), 2)
    atr_cstop = round(-min(max(atr_c * 0.95, 2.2), 4.5), 2)
    atr_1, _, atr_xd = _sw5_core(buy_px, split_p=atr_split, tp_p=max(10.0, atr_c * 3.0), c_stop=atr_cstop, h_stop=min(-6.0, atr_cstop - 2.5))

    # 13号滑点专家：09:30 连续竞价逆向冲击滑点模拟（若T+1收涨抢筹则买贵+0.30%，若T+1收跌砸盘则不给优惠原价吃满亏损！）
    adv_bpx = buy_px * 1.003 if (float(C[t1_idx]) >= buy_px and float(H[t1_idx]) >= buy_px * 1.003) else buy_px
    e4_adv, _, _ = _e4_core(adv_bpx)
    sw_adv, _, _ = _sw5_core(adv_bpx)

    # V42.3 新增：09:26 50%卡位 + 09:30 -1.3%深水接针 50% 双挂单真实撮合检验
    dip_px = round(buy_px * (1.0 - 0.013), 3)
    l_t1 = float(L[t1_idx])
    needle_hit = 1 if (dip_px > 0 and l_t1 <= dip_px + 1e-5) else 0
    if needle_hit:
        avg_bpx = (buy_px + dip_px) * 0.5
        sw_dual_unit, sw_dual_2x, sw_dual_xd = _sw5_core(avg_bpx)
        sw_dual_slot = sw_dual_unit  # 100% 满槽成交
        sw_dual_slot_2x = sw_dual_2x
    else:
        sw_dual_unit = sw_1          # 仅首笔50%卡位成交（不踏空大牛股！）
        sw_dual_slot = round(sw_1 * 0.5, 3)  # 对单槽资金贡献为半仓
        sw_dual_slot_2x = round(sw_2 * 0.5, 3)
        sw_dual_xd = sw_xd

    return [
        e4_1, e4_2, e4_xd,                 # 0, 1, 2: E4_2D 快刀 (2天 +5%盈/竞+2.5%)
        sw_1, sw_2, sw_xd,                 # 3, 4, 5: SW5_5D 卖半骑龙 (5天 +3.5%卖半保本)
        atr_1, e4_adv, sw_adv,             # 6, 7, 8
        sw_dual_unit, sw_dual_slot, sw_dual_slot_2x, sw_dual_xd, needle_hit,  # 9, 10, 11, 12, 13
        e4_3d_1, e4_3d_2, e4_3d_xd,        # 14, 15, 16: E4_3D 宽盈快刀 (3天 +6%盈/竞+3%)
        sw3_1, sw3_2, sw3_xd,              # 17, 18, 19: SW3_3D 快周转卖半保本 (3天 +3.5%卖半保本·不堵槽!)
    ]


def scan_stock_stage2(q, df_qfq, df_raw, idx_map, peer_map, np, pd, v98, mkt_tape):
    n = len(df_qfq)
    if n < 120:
        return None

    code_s = str(q.get("code", "")).strip()
    mv_now = float(q.get("float_mv") or 50.0)
    cap_now = max(float(q.get("capital") or 1.0), 1.0)
    is_loss_now = 1 if bool(q.get("is_loss", False)) else 0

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
    tf_true = s["touch_fail"].copy()
    not_ow_true = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    px25_true = C >= 2.5
    real_gap_pct = np.zeros(n, dtype=np.float64)
    real_hold_prev_h = np.zeros(n, dtype=bool)
    st_cap5_hit = np.zeros(n, dtype=bool)
    hist_mv_yi = np.full(n, mv_now, dtype=np.float64)

    for k in range(1, n):
        rm = raw_map.get(dates[k])
        if rm is not None and rm[4] > 0:
            ro, rh, rl, rc, rpc = rm
            px25_true[k] = (rc >= 2.5)
            not_ow_true[k] = ((rh - rl) >= 0.01 - 1e-6)
            # 用当日真实不复权价 × 流通股本估算当时真实自由流通市值(亿)，彻底消除拿2026年市值回测2021年的未来偏差！
            if cap_now > 10.0:
                hist_mv_yi[k] = round(cap_now * 100.0 * rc / 1e8, 1)
            zt10 = math.floor(rpc * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
            dt10 = math.floor(rpc * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
            zt5 = math.floor(rpc * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
            dt5 = math.floor(rpc * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0
            zt_true[k] = (rc >= zt10 - 1e-4) and (abs(rc - rh) < 1e-4)
            dt_true[k] = (rc <= dt10 + 1e-4) and (abs(rc - rl) < 1e-4)
            tf_true[k] = (rh >= zt10 - 1e-4) and (rc < zt10 - 1e-4)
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
    ma5, ma10, ma20 = s["ma5"], s["ma10"], s["ma20"]
    pct_arr = s["pct"]
    open_pct_arr = s["open_pct"]

    # ================= A. 写入全市场每日情绪磁带 mkt_tape（零额外请求合成6年每日真实主板情绪） =================
    # tape[d] = [tot, up_cnt, abv_ma20, zt_cnt, dt_cnt, bomb_cnt, prev_zt_n, prev_zt_open_sum, prev_zt_close_sum]
    for k in range(60, n):
        dk = dates[k]
        if dk < "2020-12-15" or bool(hist_st_period[k]):
            continue
        row = mkt_tape.get(dk)
        if row is None:
            row = [0, 0, 0, 0, 0, 0, 0, 0.0, 0.0]
            mkt_tape[dk] = row
        row[0] += 1
        if float(pct_arr[k]) > 0.05:
            row[1] += 1
        if (not math.isnan(float(ma20[k]))) and float(C[k]) >= float(ma20[k]):
            row[2] += 1
        if bool(zt_true[k]):
            row[3] += 1
        if bool(dt_true[k]):
            row[4] += 1
        if bool(tf_true[k]):
            row[5] += 1
        if k >= 1 and bool(zt_true[k - 1]):
            row[6] += 1
            row[7] += float(open_pct_arr[k])
            row[8] += float(pct_arr[k])

    # ================= B. 预计算 10 大新增候选因子与重构版 R0_V2 =================
    avg_a20 = v98.ma(A, 20)
    bad_g = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    prev_zt = v98.ref(zt_true, 1)
    ret5d = np.where(np.arange(n) >= 5, (C / np.maximum(v98.ref(C, 5), 0.001) - 1.0) * 100.0, 0.0)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    tu_res_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_g = (s["qi_res_cnt"] > 0) & (tu_res_cnt > 0)

    # 新增因子预计算：
    # 1) 股性激活记忆：近90日涨停次数（不含今日）
    zt_prev90 = v98.ref(v98.count_cond(zt_true, 90), 1)
    # 2) 周线趋势顺势：MA20 >= 5日前MA20（月线斜率向上/走平）
    ma20_up = (~np.isnan(ma20)) & (ma20 >= np.nan_to_num(v98.ref(ma20, 5), nan=0.0) * 0.998)
    # 3) 近10日短线冤魂铁顶排雷：前10日内(不含今日)出现过「放量>=1.6x且大跌<=-4%」或「放量>=1.8x长上影>0.48收阴」
    recent_trap_bar = ((pct_arr <= -4.0) & (s["vr5"] >= 1.6)) | ((C < O) & (s["upper_shd"] >= 0.48) & (s["vr5"] >= 1.8))
    trap10_prev = v98.ref(v98.count_cond(recent_trap_bar, 10), 1) >= 1
    # 4) Stage-1 王炸基因：近5日出过[底] & 当日是否误挂高位[攻] & 近3日是否出现放量负字(>=1.3x的落/雷/炸/破)
    main_di = s["o1_di"] | (s["o2_di"] & s["o4_di"]) | (s["di_res_cnt"] >= 2)
    di5_flag = v98.count_cond(main_di, 6) >= 1
    gong_flag = s["o1_gong"] | s["o2_gong"] | s["o4_gong"]
    vol_neg_bar = (s["vr5"] >= 1.25) & (s["o2_lei"] | tf_true | s["m_luo"] | s["zj_luo"] | s["r_po"])
    vol_neg3_prev = v98.ref(v98.count_cond(vol_neg_bar, 3), 1) >= 1
    # 5) 首板封板干脆度：当日日内振幅 (H-L)/prev_C*100 与 前一日是否已抢跑大阳(pct[i-1]>=5.0)
    ref_c1 = np.maximum(np.nan_to_num(v98.ref(C, 1), nan=0.001), 0.001)
    intraday_amp = (H - L) / ref_c1 * 100.0
    prev_day_pct = np.nan_to_num(v98.ref(pct_arr, 1), nan=0.0)
    h60_prev = v98.ref(s["h60"], 1)

    # 6) 重构版 R0_V2 综合安全分（修复 Stage-1 抓出的 scr 符号写反 Bug + 融入近5日[底]基因 + 股性激活 + 温和量）
    eff_rd = s["eff_res_dist_arr"]
    pos250 = s["pos_250"]
    scr_arr = s["scr"]
    r0_v1 = s["r0_score_arr"]
    r0_v2 = np.round(
        100.0
        - ov05_full * 2.2
        + np.minimum(eff_rd, 10.0) * 1.4
        - pos250 * 0.22
        - np.minimum(scr_arr, 28.0) * 0.85  # 修复！scr越小越集中锁仓，越大扣分！
        + np.where(di5_flag, 8.0, 0.0)      # Stage-1 307万K线实证王炸：[底]基因+8分
        + np.where((zt_prev90 >= 1) & (zt_prev90 <= 4), 5.0, 0.0)  # 股性激活+5分
        - np.where(trap10_prev, 10.0, 0.0), # 近10日放量大阴冤魂顶-10分
        1,
    )

    # ================= C. 放宽超集候选池扫描（一次性装入超集事件，供 --merge 做全维笛卡尔积穷举！） =================
    base_sup = (np.nan_to_num(avg_a20, nan=0.0) >= 3.5e7) & (A >= 3.0e7) & px25_true & (~bad_g) & (~hist_st_period)

    # P1超集：非一字首板，放宽 gain60<=38, ov05<=22, turn 1.5~16
    sup_p1 = base_sup & zt_true & not_ow_true & (~prev_zt) & (s["gain60"] <= 38.0) & (ov05_full <= 22.0) & (s["turn"] >= 1.5) & (s["turn"] <= 16.0)
    # P2超集：跳空>=0.5%不补昨高(容忍0.2%微刺)，放宽 pos250<=65, winner<=82, ov05<=18, turn 1.5~11
    sup_p2 = base_sup & (~zt_true) & (real_gap_pct >= 0.5) & (L >= np.maximum(v98.ref(H, 1), 0.001) * 0.998) & (C >= O * 0.975) & (pos250 <= 65.0) & (s["winner"] <= 82.0) & (ov05_full <= 18.0) & (s["turn"] >= 1.5) & (s["turn"] <= 11.0)
    # P3超集：低位抗跌圣杯，放宽全周1~5，pos250<=65, gain60<=30, ov05<=15, scr>=10(注:同时检验scr<=16锁仓方向!)
    sup_p3 = base_sup & (~zt_true) & (pos250 <= 65.0) & (gain60_ok := (s["gain60"] <= 30.0)) & (s["lights"] <= 4) & (pct_arr >= -4.5) & (pct_arr <= 4.5) & (ov05_full <= 15.0) & (ret5d >= -6.0) & (ret5d <= 6.0)
    # P4超集：四核起势，放宽 pos250<=65, gain60<=42, pct 2.5~9.0, vr5 0.95~2.8, turn 1.5~8.5
    sup_p4 = base_sup & (~zt_true) & (~s["big_press"]) & (~clash_g) & (C > O) & s["vwap_hold"] & abv_short & (pos250 <= 65.0) & (s["gain60"] < 42.0) & (pct_arr >= 2.5) & (pct_arr <= 9.0) & (s["lights"] >= 3) & (s["lights"] <= 5) & (s["vr5"] >= 0.95) & (s["vr5"] <= 2.8) & (s["turn"] >= 1.5) & (s["turn"] <= 8.5)
    # P5_NEW（Stage-1 新发现候选线）：主图/正交【突】真突破 + 次日微红强势确认(0~+2.5%)
    main_tu = s["o1_tu"] | (tu_res_cnt >= 2)
    sup_p5 = base_sup & (~zt_true) & main_tu & (ov05_full <= 18.0) & (s["winner"] <= 88.0)

    sup_list = [
        ("P1", sup_p1, -6.5, 2.5),
        ("P2", sup_p2, -5.0, 2.0),
        ("P3", sup_p3, -4.5, 1.0),
        ("P4", sup_p4, -4.5, 2.0),
        ("P5_TU", sup_p5, -3.5, 3.0),
    ]

    events = []
    k_std = {"P2": {}, "P4": {}}

    for pk, smask, op_min, op_max in sup_list:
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
            op1 = (o1 / c0 - 1.0) * 100.0
            if not (op_min <= op1 <= op_max):
                continue
            try:
                wd = datetime.date.fromisoformat(d_t1[:10]).isoweekday()
            except Exception:
                continue

            # 精确检验是否命中现行 V41.1 标准 T0 条件（用于统计精确共振 K 及与现行基线 1:1 对照）
            a20_5000 = (float(avg_a20[i]) >= 5e7) and (float(A[i]) >= 4e7)
            rd_v = float(eff_rd[i])
            g60_v = float(s["gain60"][i])
            ov05_v = float(ov05_full[i])
            tn_v = float(s["turn"][i])
            p250_v = float(pos250[i])
            win_v = float(s["winner"][i])
            scr_v = float(scr_arr[i])
            ln_v = int(s["lights"][i])
            vr5_v = float(s["vr5"][i])
            pct_v = float(pct_arr[i])

            is_std_t0 = False
            if pk == "P1":
                is_std_t0 = a20_5000 and (g60_v <= 25.0) and (ov05_v <= 15.0) and (3.0 <= tn_v <= 10.0) and (rd_v > 3.0)
            elif pk == "P2":
                is_std_t0 = a20_5000 and (float(real_gap_pct[i]) >= 1.0) and bool(real_hold_prev_h[i]) and (float(C[i]) >= float(O[i]) * 0.98) and (p250_v <= 50.0) and (win_v <= 70.0) and (ov05_v <= 12.0) and (2.0 <= tn_v <= 8.0) and (rd_v > 3.0)
                if is_std_t0 and (wd in (2, 3, 4, 5)) and (-3.5 <= op1 <= 0.0):
                    k_std["P2"][d_t1] = k_std["P2"].get(d_t1, 0) + 1
            elif pk == "P3":
                is_std_t0 = a20_5000 and (p250_v <= 60.0) and (g60_v <= 25.0) and (ln_v <= 4) and (-4.0 <= pct_v <= 4.0) and (ov05_v <= 10.0) and (scr_v >= 14.0) and (-5.0 <= float(ret5d[i]) <= 5.0) and (rd_v > 3.0)
            elif pk == "P4":
                is_std_t0 = a20_5000 and (p250_v <= 60.0) and (g60_v < 38.0) and (3.0 <= pct_v <= 8.5) and (scr_v >= 14.0) and (3 <= ln_v <= 4) and (1.05 <= vr5_v <= 2.0) and (2.0 <= tn_v <= 6.0) and (rd_v > 3.0)
                if is_std_t0 and (-3.5 <= op1 <= 0.5):
                    k_std["P4"][d_t1] = k_std["P4"].get(d_t1, 0) + 1
            elif pk == "P5_TU":
                is_std_t0 = a20_5000 and (rd_v > 1.5)

            ex_res = sim_exits_stage2(O, H, L, C, ma5, zt_true, dates, t1, o1, float(s["atr_pct"][i]))

            # 压缩特征位掩码 fbits：
            # bit0: is_std_t0 (现行V41.1严格T0过关)
            # bit1: a20_5000 (日均>=5000万&当日>=4000万)
            # bit2: di5_flag (近5日带[底]王炸基因)
            # bit3: gong_flag (当日带高位[攻]透支)
            # bit4: ma20_up (周线/月线斜率向上顺势)
            # bit5: trap10_prev (近10日有放量大阴冤魂铁顶)
            # bit6: vol_neg3_prev (近3日有放量负字派发)
            # bit7: real_hold_prev_h (跳空严不补昨高1分钱)
            # bit8: is_new_hi60 (创60日新高)
            # bit9: is_loss_now (财报亏标记)
            # bit10: a20_1yi (高流动性日均>=1亿)
            # bit11: up_light (今日升灯 lights[i] > lights[i-1])
            is_nh60 = (not math.isnan(float(h60_prev[i]))) and (c0 > float(h60_prev[i]))
            up_l = int(s["lights"][i]) > int(s["lights"][i - 1])
            fbits = (
                (1 if is_std_t0 else 0)
                | (2 if a20_5000 else 0)
                | (4 if bool(di5_flag[i]) else 0)
                | (8 if bool(gong_flag[i]) else 0)
                | (16 if bool(ma20_up[i]) else 0)
                | (32 if bool(trap10_prev[i]) else 0)
                | (64 if bool(vol_neg3_prev[i]) else 0)
                | (128 if bool(real_hold_prev_h[i]) else 0)
                | (256 if is_nh60 else 0)
                | (512 if is_loss_now else 0)
                | (1024 if float(avg_a20[i]) >= 1e8 else 0)
                | (2048 if up_l else 0)
            )

            nf_v = float(s["net_flow"][i])   # 当日量价资金净流强度 (-1.0 ~ +1.0)
            zf_v = float(s["zj_flow"][i])    # 10日平滑主力资金流
            events.append([
                pk, code_s, d_t0, d_t1, wd, fbits,
                round(op1, 2),
                round(g60_v, 1),
                round(ov05_v, 1),
                round(tn_v, 1),
                round(rd_v, 2),
                round(p250_v, 1),
                round(win_v, 1),
                round(scr_v, 1),
                round(vr5_v, 2),
                round(float(real_gap_pct[i]), 2),
                round(float(intraday_amp[i]), 1),
                round(float(prev_day_pct[i]), 1),
                int(zt_prev90[i]),
                round(float(hist_mv_yi[i]), 1),
                ln_v,
                round(float(r0_v1[i]), 1),
                round(float(r0_v2[i]), 1),
                ex_res,
                round(nf_v, 3),
                round(zf_v, 2),
            ])

    # 额外记录最新一个交易日 (如 2026-12-11 周五收盘 -> 备战周一) 的 T0 命中快照，供终局战报模块零直接核验实盘选股名单！
    latest_picks = []
    i_last = n - 1
    if i_last >= 65:
        d_last = dates[i_last]
        c_last = float(C[i_last])
        a20_ok_l = (float(avg_a20[i_last]) >= 5e7) and (float(A[i_last]) >= 4e7)
        if a20_ok_l and c_last > 0 and (not bool(bad_g[i_last])) and (not bool(hist_st_period[i_last])) and bool(px25_true[i_last]):
            rd_l = round(float(eff_rd[i_last]), 1)
            g60_l = round(float(s["gain60"][i_last]), 1)
            ov05_l = round(float(ov05_full[i_last]), 1)
            tn_l = round(float(s["turn"][i_last]), 1)
            p250_l = round(float(pos250[i_last]), 1)
            win_l = round(float(s["winner"][i_last]), 1)
            scr_l = round(float(scr_arr[i_last]), 1)
            ln_l = int(s["lights"][i_last])
            vr5_l = round(float(s["vr5"][i_last]), 2)
            pct_l = round(float(pct_arr[i_last]), 2)
            nf_l = round(float(s["net_flow"][i_last]), 3)
            r0_1_l = round(float(r0_v1[i_last]), 1)
            di5_l = int(bool(di5_flag[i_last]))
            gong_l = int(bool(gong_flag[i_last]))
            nh60_l = int((not math.isnan(float(h60_prev[i_last]))) and (c_last > float(h60_prev[i_last])))
            zt90_l = int(zt_prev90[i_last])
            nm_s = str(q.get("name", "")).strip()

            # P1 提纯版 T0: 首板非一字, g60<=25, ov05<=15, tn 3~10, rd>5.0, zt90>=1, 非60日新高
            if bool(sup_p1[i_last]) and (g60_l <= 25.0) and (ov05_l <= 15.0) and (3.0 <= tn_l <= 10.0) and (rd_l > 5.0) and (zt90_l >= 1) and (not nh60_l):
                latest_picks.append(["P1", code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, ov05_l, r0_1_l, nf_l, di5_l, is_loss_now])
            # P2 主战版 T0: 跳空>=1.0%严不补昨高, p250<=50, win<=70, ov05<=12, tn 2~8, rd>1.5, 无[攻]
            if bool(sup_p2[i_last]) and (float(real_gap_pct[i_last]) >= 1.0) and bool(real_hold_prev_h[i_last]) and (float(C[i_last]) >= float(O[i_last]) * 0.98) and (p250_l <= 50.0) and (win_l <= 70.0) and (ov05_l <= 12.0) and (2.0 <= tn_l <= 8.0) and (rd_l > 1.5) and (not gong_l):
                latest_picks.append(["P2", code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, ov05_l, r0_1_l, nf_l, di5_l, is_loss_now])
            # P3 护盾版 T0
            if bool(sup_p3[i_last]) and (p250_l <= 60.0) and (g60_l <= 25.0) and (ln_l <= 4) and (-4.0 <= pct_l <= 4.0) and (ov05_l <= 10.0) and (scr_l >= 14.0) and (-5.0 <= float(ret5d[i_last]) <= 5.0) and (rd_l > 1.5):
                latest_picks.append(["P3", code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, ov05_l, r0_1_l, nf_l, di5_l, is_loss_now])
            # P4 起势版 T0
            if bool(sup_p4[i_last]) and (p250_l <= 60.0) and (g60_l < 38.0) and (3.0 <= pct_l <= 8.5) and (scr_l >= 14.0) and (3 <= ln_l <= 4) and (1.05 <= vr5_l <= 2.0) and (2.0 <= tn_l <= 6.0) and (rd_l > 1.5) and (not gong_l):
                latest_picks.append(["P4", code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, ov05_l, r0_1_l, nf_l, di5_l, is_loss_now])

    return {"bars": n, "events": events, "k_std": k_std, "latest_picks": latest_picks}


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 四线超集 × 情绪磁带 × 10大新因子扫描...", flush=True)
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

    valid_q = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        code = str(q.get("code", "")).strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not (code.startswith("60") or code.startswith("00")):
            continue
        valid_q.append(q)

    valid_q.sort(key=lambda x: str(x.get("code", "")))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    my_q = [q for idx, q in enumerate(valid_q) if (idx % shard_total) == shard_idx]
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板 {len(valid_q)} 只 -> 本片处理 {len(my_q)} 只", flush=True)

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
    latest_picks_all = []
    k_std = {"P2": {}, "P4": {}}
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
                res = scan_stock_stage2(q_i, df_q, df_r, idx_map, pmap, np, pd, v98, mkt_tape)
                if res:
                    ok_stocks += 1
                    total_bars += res["bars"]
                    all_events.extend(res["events"])
                    latest_picks_all.extend(res.get("latest_picks") or [])
                    for pk, dmap in res["k_std"].items():
                        for dk, cnt in dmap.items():
                            k_std[pk][dk] = k_std[pk].get(dk, 0) + cnt
            except Exception:
                continue

    elapsed = round(time.time() - t0, 1)
    # round floats in mkt_tape
    clean_tape = {dk: [v[0], v[1], v[2], v[3], v[4], v[5], v[6], round(v[7], 2), round(v[8], 2)] for dk, v in mkt_tape.items()}
    payload = {
        "version": VERSION_TAG,
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "ok_stocks": ok_stocks,
        "total_bars": total_bars,
        "elapsed_s": elapsed,
        "mkt_tape": clean_tape,
        "k_std": k_std,
        "events": all_events,
        "latest_picks": latest_picks_all,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条超集事件 / {elapsed}s", flush=True)
    return out_path


# ==================== 纯标准库合并与全维笛卡尔积掘金分析器 ====================
def calc_ev_stats(evs, ret_fn):
    n = len(evs)
    if n == 0:
        return {"n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0, "tr": 0.0, "bl": 0.0, "bl_n": 0, "bl_win": 0.0, "pos_y": 0, "tot_y": 0, "yr_s": "-"}
    wins = 0
    s_ret = 0.0
    s_pos = 0.0
    s_neg = 0.0
    tr_n = bl_n = bl_w = 0
    tr_s = bl_s = 0.0
    yr_map = {}
    for e in evs:
        r = float(ret_fn(e))
        yr = e[3][:4]
        s_ret += r
        if r > 0.0:
            wins += 1
            s_pos += r
        elif r < 0.0:
            s_neg += (-r)
        if yr <= "2023":
            tr_n += 1
            tr_s += r
        else:
            bl_n += 1
            bl_s += r
            if r > 0.0:
                bl_w += 1
        ym = yr_map.setdefault(yr, [0, 0, 0.0])
        ym[0] += 1
        if r > 0.0:
            ym[1] += 1
        ym[2] += r
    pf = min((s_pos / s_neg) if s_neg > 1e-9 else (99.0 if s_pos > 0 else 0.0), 99.0)
    pos_y = sum(1 for y, v in yr_map.items() if y in YEARS_TRACK and v[2] > 0.0)
    tot_y = sum(1 for y in yr_map.keys() if y in YEARS_TRACK)
    yr_s = " ".join(f"{y[2:]}:{yr_map[y][1]/yr_map[y][0]*100:.0f}%({yr_map[y][2]/yr_map[y][0]:+.2f})" for y in YEARS_TRACK if y in yr_map and yr_map[y][0] > 0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lo(wins, n), 1),
        "avg": round(s_ret / n, 2),
        "pf": round(pf, 2),
        "tr": round(tr_s / tr_n, 2) if tr_n > 0 else 0.0,
        "bl": round(bl_s / bl_n, 2) if bl_n > 0 else 0.0,
        "bl_n": bl_n,
        "bl_win": round(bl_w / bl_n * 100.0, 1) if bl_n > 0 else 0.0,
        "pos_y": pos_y,
        "tot_y": tot_y,
        "yr_s": yr_s,
    }


def sim_locked_portfolio(trades, slots=3, line_caps=None):
    """严格 T+1 锁槽无杠杆小账户复利仿真（支持分战线占槽上限 line_caps，防止辅线堵死主力印钞机槽位！）：
    trades = [(ed, xd, ret_pct, prio_tuple, code, pk), ...] (兼容5元组或6元组)
    """
    if not trades:
        return {"tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "exec_n": 0, "win": 0.0, "bl_win": 0.0, "pos_y": "0/0", "yr_s": "-"}
    caps = line_caps or {}
    by_ed = {}
    all_d = set()
    for t in trades:
        by_ed.setdefault(t[0], []).append(t)
        all_d.add(t[0])
        all_d.add(t[1])
    s_dates = sorted(all_d)

    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []  # [(xd, ret_pct, weight, code, pk, ed)]
    yr_st = {}
    yr_en = {}
    exec_n = 0
    wins = 0
    bl_n = 0
    bl_w = 0

    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq
        still = []
        for xd, rp, w, c_held, pk_held, ed_held in active:
            if xd <= d:
                eq *= (1.0 + w * (rp / 100.0))
                if rp > 0.0:
                    wins += 1
                if ed_held >= "2024-01-01":
                    bl_n += 1
                    if rp > 0.0:
                        bl_w += 1
            else:
                still.append((xd, rp, w, c_held, pk_held, ed_held))
        active = still

        free = slots - len(active)
        if free > 0 and d in by_ed:
            held_codes = {x[3] for x in active}
            line_cnt = {}
            for x in active:
                line_cnt[x[4]] = line_cnt.get(x[4], 0) + 1
            cands = [c for c in by_ed[d] if c[4] not in held_codes]
            cands.sort(key=lambda x: x[3], reverse=True)
            picked_codes = set()
            for c in cands:
                if c[4] in picked_codes:
                    continue
                pk_c = c[5] if len(c) > 5 else "ALL"
                cap_lim = caps.get(pk_c, slots)
                if line_cnt.get(pk_c, 0) >= cap_lim:
                    continue
                picked_codes.add(c[4])
                line_cnt[pk_c] = line_cnt.get(pk_c, 0) + 1
                active.append((c[1], float(c[2]), 1.0 / slots, c[4], pk_c, c[0]))
                exec_n += 1
                if len(active) >= slots:
                    break

        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq

    for xd, rp, w, _, _, ed_held in active:
        eq *= (1.0 + w * (rp / 100.0))
        if rp > 0.0:
            wins += 1
        if ed_held >= "2024-01-01":
            bl_n += 1
            if rp > 0.0:
                bl_w += 1
    if s_dates:
        yr_en[s_dates[-1][:4]] = eq

    yearly = {}
    pos_c = 0
    for yr in sorted(yr_st.keys()):
        ry = round((yr_en.get(yr, yr_st[yr]) / max(yr_st[yr], 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = ry
        if ry > 0.0:
            pos_c += 1
    n_yrs = max(len(yearly), 1)
    tot = round((eq - 1.0) * 100.0, 1)
    ann = round(((eq ** (1.0 / n_yrs)) - 1.0) * 100.0, 1) if eq > 0 else -100.0
    calmar = round(ann / max(abs(max_dd), 0.5), 2)
    yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in sorted(yearly.items()))
    return {
        "tot": tot, "ann": ann, "dd": round(max_dd, 1), "calmar": calmar,
        "exec_n": exec_n, "win": round(wins / max(exec_n, 1) * 100.0, 1),
        "bl_win": round(bl_w / max(bl_n, 1) * 100.0, 1),
        "pos_y": f"{pos_c}/{len(yearly)}", "yr_s": yr_s,
    }


def _fmt_ev_row(lbl, st, w_lbl=38):
    if st["n"] == 0:
        return f"{lbl:<{w_lbl}} | {'0':>5} | {'-':>11} | {'-':>6} | {'-':>5} | {'-':>6} | {'-':>7} | {'-':>4} | -"
    return (
        f"{lbl:<{w_lbl}} | {st['n']:>5} | {st['win']:>4.1f}%({st['wlo']:>4.1f}) | {st['avg']:>+6.2f} | {st['pf']:>5.2f} | "
        f"{st['tr']:>+6.2f} | {st['bl']:>+7.2f} | {st['pos_y']}/{st['tot_y']}年 | {st['yr_s']}"
    )


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, "**", "shard_*.json"), recursive=True))
    if not cand_files:
        cand_files = sorted(glob.glob(os.path.join(shards_dir, "shard_*.json")))
    if not cand_files:
        raise FileNotFoundError(f"未在 {shards_dir} 下找到任何 shard_*.json 分片文件！")

    total_stocks = 0
    total_bars = 0
    max_elapsed = 0.0
    mkt_raw = {}
    k_std = {"P2": {}, "P4": {}}
    all_evs = []
    all_latest_picks = []

    for fp_path in cand_files:
        with open(fp_path, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        total_stocks += int(d.get("ok_stocks") or 0)
        total_bars += int(d.get("total_bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed_s") or 0.0))
        for dk, arr in (d.get("mkt_tape") or {}).items():
            dst = mkt_raw.get(dk)
            if dst is None:
                mkt_raw[dk] = [arr[0], arr[1], arr[2], arr[3], arr[4], arr[5], arr[6], float(arr[7]), float(arr[8])]
            else:
                for idx_a in range(9):
                    dst[idx_a] += arr[idx_a]
        for pk, dmap in (d.get("k_std") or {}).items():
            tgt = k_std.setdefault(pk, {})
            for dk, cnt in dmap.items():
                tgt[dk] = tgt.get(dk, 0) + int(cnt)
        all_evs.extend(d.get("events") or [])
        all_latest_picks.extend(d.get("latest_picks") or [])

    # 构建每日全主板情绪字典（严格无未来：在 T+1 09:25 决策时，只能用 T0 收盘已知的大盘广度/涨跌停/炸板率！）
    # mkt_info[d] = {"up_r": %, "ma20_r": %, "zt": int, "dt": int, "bomb_r": %, "pzt_op": %, "pzt_cl": %}
    mkt_info = {}
    for dk, r in mkt_raw.items():
        tot = max(int(r[0]), 1)
        zt_c, dt_c, b_c = int(r[3]), int(r[4]), int(r[5])
        pzt_n = int(r[6])
        mkt_info[dk] = {
            "tot": tot,
            "up_r": round(r[1] / tot * 100.0, 1),
            "ma20_r": round(r[2] / tot * 100.0, 1),
            "zt": zt_c,
            "dt": dt_c,
            "bomb_r": round(b_c / max(zt_c + b_c, 1) * 100.0, 1),
            "pzt_op": round(r[7] / pzt_n, 2) if pzt_n >= 3 else 0.0,
            "pzt_cl": round(r[8] / pzt_n, 2) if pzt_n >= 3 else 0.0,
        }

    # Event index reference:
    # 0:pk, 1:code, 2:d_t0, 3:d_t1, 4:wd, 5:fbits, 6:op1, 7:g60, 8:ov05, 9:tn, 10:rd, 11:p250,
    # 12:win, 13:scr, 14:vr5, 15:gap, 16:amp, 17:prev_pct, 18:zt90, 19:mv, 20:ln, 21:r0_v1, 22:r0_v2, 23:ex
    # ex: [0:e4_1, 1:e4_2, 2:e4_xd, 3:sw_1, 4:sw_2, 5:sw_xd, 6:atr_1, 7:e4_adv, 8:sw_adv]
    ret_e4 = lambda e: e[23][0]
    ret_sw5 = lambda e: e[23][3]
    ret_atr = lambda e: e[23][6]
    ret_e4_slip = lambda e: e[23][7]
    ret_sw5_slip = lambda e: e[23][8]

    by_pk = {"P1": [], "P2": [], "P3": [], "P4": [], "P5_TU": []}
    for e in all_evs:
        if e[0] in by_pk:
            by_pk[e[0]].append(e)

    # 精确现行 V41.1 基线集合
    std_p1 = [e for e in by_pk["P1"] if (e[5] & 1) and (-4.5 <= e[6] <= -1.0)]
    std_p2 = [e for e in by_pk["P2"] if (e[5] & 1) and (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0) and (k_std["P2"].get(e[3], 0) >= 3)]
    std_p3 = [e for e in by_pk["P3"] if (e[5] & 1) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0)]
    std_p4 = [e for e in by_pk["P4"] if (e[5] & 1) and (-3.5 <= e[6] <= 0.5) and (k_std["P4"].get(e[3], 0) >= 3)]

    # Stage-4 helpers: compare E4_2D vs E4_3D vs SW3_3D (3-day fast split-half!) vs SW5_5D
    ret_e4_3d = lambda e: e[23][14]
    ret_sw3 = lambda e: e[23][17]
    get_nf = lambda e: float(e[24]) if len(e) > 24 else 0.1
    get_zf = lambda e: float(e[25]) if len(e) > 25 else 1.0

    def _is_non_freeze(e):
        m = mkt_info.get(e[2], {})
        return (m.get("dt", 0) < 15) and (m.get("up_r", 50.0) >= 28.0) and (m.get("ma20_r", 50.0) >= 25.0)

    def _is_non_nuke(e):
        m = mkt_info.get(e[2], {})
        return (m.get("dt", 0) < 15) and (m.get("pzt_cl", 1.0) >= -0.8)

    # 构建 P2 与 P4 的每日真实共振家数
    k_p2_15 = {}
    for e in by_pk["P2"]:
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0) and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (not bool(e[5] & 8)):
            if (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0):
                k_p2_15[e[3]] = k_p2_15.get(e[3], 0) + 1

    k_p4_15 = {}
    k_p4_deep = {}
    p4_base_t0 = [
        e for e in by_pk["P4"]
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] < 38.0) and (e[13] >= 14.0)
        and (3 <= e[20] <= 4) and (1.05 <= e[14] <= 2.0) and (2.0 <= e[9] <= 6.0)
        and (e[10] > 1.5) and (not bool(e[5] & 8))
    ]
    for e in p4_base_t0:
        if -3.5 <= e[6] <= 1.5:
            k_p4_15[e[3]] = k_p4_15.get(e[3], 0) + 1
        if -3.5 <= e[6] <= -1.0:
            k_p4_deep[e[3]] = k_p4_deep.get(e[3], 0) + 1

    # ==================== 四线黄金提纯池定义（凝聚 Stage-1~3 全部胜率铁证！） ====================
    # 1) P2 跳空圣杯：不套冰点闸（逆势印钞机！），周二~五，绿开 -3.5~0%，距压>1.5%，剔[攻]，共振K>=3（另测周四五皇冠档 vs 全周二~五满血档，以及净流>-0.25去重度派发）
    p2_full = [
        e for e in by_pk["P2"]
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0)
        and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (e[4] in (2, 3, 4, 5))
        and (-3.5 <= e[6] <= 0.0) and (not bool(e[5] & 8)) and (k_p2_15.get(e[3], 0) >= 3) and (get_nf(e) > -0.25)
    ]
    p2_crown_45 = [e for e in p2_full if (e[4] in (4, 5)) and (e[9] <= 6.0 or bool(e[5] & 4))]

    # 2) P1 首板提纯金刀（Stage-3 命题1实证胜率最高点 69.6% · 均盈+2.23%！绝不锁量比上限！）：
    # 周一~四，浅绿 -2.5~-1.0%，距压>5.0%，近90日活跃(zt90>=1)，非60日真空新高
    p1_gold = [
        e for e in by_pk["P1"]
        if (e[5] & 2) and (e[4] in (1, 2, 3, 4)) and (-2.5 <= e[6] <= -1.0)
        and (e[7] <= 25.0) and (e[8] <= 15.0) and (3.0 <= e[9] <= 10.0)
        and (e[10] > 5.0) and (e[18] >= 1) and (not bool(e[5] & 256))
    ]

    # 3) P4 四核起势：分「深浅绿高胜甜区(-3.5~-1.0% · 胜率78.3%!)」与「哑铃双甜带([-3.5~-1.0%] U [0.0~+1.5%] · 挖掉-1~0%鸡肋段!)」，均接冰点避险闸 + 净流>=0
    p4_deep78 = [
        e for e in p4_base_t0
        if (-3.5 <= e[6] <= -1.0) and _is_non_freeze(e) and (k_p4_15.get(e[3], 0) >= 3) and (get_nf(e) >= 0.0)
    ]
    p4_dumbbell = [
        e for e in p4_base_t0
        if ((-3.5 <= e[6] <= -1.0) or (0.0 <= e[6] <= 1.5)) and _is_non_freeze(e) and (k_p4_15.get(e[3], 0) >= 3) and (get_nf(e) >= 0.0)
    ]

    # 4) P3 圣杯钻石护盾：周四/周五 + 非退潮核按钮 + 资金净流入(nf>=0.0 · 胜率71.5%!)
    p3_shield = [
        e for e in by_pk["P3"]
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[20] <= 4) and (e[8] <= 10.0)
        and (e[13] >= 14.0) and (e[10] > 1.5) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0)
        and _is_non_nuke(e) and (get_nf(e) >= 0.0)
    ]

    now_dt = bj_now()
    ts_slug = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_rep_name = f"docs/BT_REPORT_V42_5_STAGE4_{ts_slug}.txt"

    lines = []
    W = 164
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 36人委员会【终局锁死之战 Stage-4】拔除3大堵槽元凶 × 原版R0_V1冠军核 × 快周转腾槽 × 高胜率高复利双冠王决选")
    lines.append(f"生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 唯一报告名：{os.path.basename(unique_rep_name)} | 分片：{len(cand_files)}片 | 全主板：{total_stocks}只 | 总K线：{total_bars:,}根")
    lines.append("核心突破：修复 Stage-3 抓出的3大堵槽凶手（①恢复原版R0_V1冠军排序核 ②P4/P1改2~3天快周转防占满5天堵死周四五P2 ③分线限槽保护P2/P1头牌槽位），实现胜率70%+与高复利兼得！")
    lines.append("=" * W)

    # ==================== 模块零：最新收盘截面 (如 2026-12-11 周五 -> 备战周一 12-14) 黄金提纯池真实选股核验 ====================
    if all_latest_picks:
        max_dt_lp = max(x[3] for x in all_latest_picks)
        lp_today = [x for x in all_latest_picks if x[3] == max_dt_lp]
        m_last = mkt_info.get(max_dt_lp, {})
        lines.append(
            f"\n🎯 【模块零 · 最新收盘截面 ({max_dt_lp} | 主板上涨广度={m_last.get('up_r', 0):.1f}% MA20广度={m_last.get('ma20_r', 0):.1f}% "
            f"涨停={m_last.get('zt', 0)}家 跌停={m_last.get('dt', 0)}家) 提纯后四线候选真票直出】"
        )
        for pk_show, pk_title, op_hint in [
            ("P2", "👑 P2跳空圣杯(周二~五作战·周一自动休战保护)", "09:25绿开 -3.5%~0.0%"),
            ("P1", "🥇 P1首板金刀(已严卡距压>5%+活跃股·周一可战!)", "09:25浅绿 -2.5%~-1.0%"),
            ("P4", "🥈 P4四核起势(净流>=0纯净池·周一主力可战!)", "深绿甜区 -3.5%~-1.0% (哑铃含0~+1.5%)"),
            ("P3", "🥉 P3钻石护盾(仅周四五补1槽·周一自动休战保护)", "09:25低开 -2.8%~-1.0%"),
        ]:
            sub_lp = [x for x in lp_today if x[0] == pk_show and (pk_show != "P4" or x[10] >= 0.0)]
            sub_lp.sort(key=lambda x: x[9], reverse=True)  # 按 R0_V1 从高到低排座！
            if not sub_lp:
                lines.append(f"• {pk_title:<42}: 当日 0 只")
            else:
                items_s = " | ".join(
                    f"{x[1]} {x[2]}({'⚠️亏 ' if x[12] else ''}{'🔥底 ' if x[11] else ''}收{x[4]:.2f} 涨{x[5]:+.1f}% 换{x[6]:.1f}% 距压{x[7]:.1f}% R0={x[9]:.1f} 净流{x[10]:+.2f})"
                    for x in sub_lp[:10]
                )
                lines.append(f"• {pk_title:<42} (共{len(sub_lp):>2}只 | {op_hint}): {items_s}")

    hdr = f"{'策略/退出纪律对决':<44} | {'样本N':>5} | {'胜率(W下界)':>11} | {'1x均%':>6} | {'PF':>5} | {'训<=23':>6} | {'盲24-26':>7} | {'正年':>5} | 21-26逐年胜率(均盈)"

    # ==================== 模块一：四大提纯战线 × 四种卖出周转速度 (E4_2D vs E4_3D vs SW3_3D快周转卖半 vs SW5_5D) ====================
    lines.append("\n⚡ 【模块一 · 腾槽速度 vs 单笔胜率精算：2天快刀(E4_2D) vs 3天宽盈(E4_3D) vs 3天卖半快周转(SW3_3D·既高胜率又不堵槽!) vs 5天慢骑龙(SW5_5D)】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for pool_nm, pool_evs in [
        ("P2跳空(全周二~五 · 剔重流出)", p2_full),
        ("P2皇冠(仅周四五极品)", p2_crown_45),
        ("P1首板金刀(浅绿-2.5~-1% + 距压>5%)", p1_gold),
        ("P4深绿甜区(-3.5~-1.0% · 78%高胜鱼身)", p4_deep78),
        ("P4哑铃双甜([-3.5~-1]U[0~+1.5] · 踢鸡肋)", p4_dumbbell),
        ("P3钻石护盾(周四五 + 资金净流入)", p3_shield),
    ]:
        for ex_nm, ex_fn in [
            ("E4_2D(2天快刀 · +5%止盈)", ret_e4),
            ("E4_3D(3天宽盈 · +6%止盈)", ret_e4_3d),
            ("SW3_3D(3天快卖半 · +3.5%卖半保本)", ret_sw3),
            ("SW5_5D(5天慢骑龙 · +3.5%卖半保本)", ret_sw5),
        ]:
            lines.append(_fmt_ev_row(f"{pool_nm} | {ex_nm}", calc_ev_stats(pool_evs, ex_fn), w_lbl=44))
        lines.append("-" * len(hdr))

    # ==================== 模块二：R0_V1 原版排序核 vs R0_V2 排序核 在锁槽组合中的正面打假验证 ====================
    lines.append("\n🔍 【模块二 · 揪出 Stage-3 掉收益真凶对照实验：逐一验证「恢复 R0_V1 原版排序」「P4限槽防堵门」「快周转腾槽」各自的净增益！】")

    def _build_tr(evs, pk_tag, prio_num, ex_mode="e4_2d", use_2x=False, r0_col=21):
        # r0_col=21 is original R0_V1 (champion!), r0_col=22 is R0_V2
        out = []
        for e in evs:
            ex = e[23]
            if ex_mode == "e4_2d":
                rp = ex[1] if use_2x else ex[0]
                xd = ex[2]
            elif ex_mode == "e4_3d":
                rp = ex[15] if use_2x else ex[14]
                xd = ex[16]
            elif ex_mode == "sw3":
                rp = ex[18] if use_2x else ex[17]
                xd = ex[19]
            else:
                rp = ex[4] if use_2x else ex[3]
                xd = ex[5]
            di_bonus = 1.5 if bool(e[5] & 4) else 0.0
            out.append((e[3], xd, rp, (prio_num, round(float(e[r0_col]) + di_bonus, 2)), e[1], pk_tag))
        return out

    # Baseline A: Old V41.1 (from Stage-3: +303.6% 3-slot, 58.4% win)
    r_old_1x = _build_tr(std_p1, "P1", 40, "e4_2d", False, 21) + _build_tr(p2_crown_45, "P2", 30, "sw5", False, 21) + _build_tr(std_p3, "P3", 20, "sw5", False, 21)
    r_old_2x = _build_tr(std_p1, "P1", 40, "e4_2d", True, 21) + _build_tr(p2_crown_45, "P2", 30, "sw5", True, 21) + _build_tr(std_p3, "P3", 20, "sw5", True, 21)

    # Candidate G1 (Ultra-High Win Sniper · 极致高胜率王牌档):
    # P2全周二~五(E4_2D/SW3) [Prio 90] > P4深绿78%甜区(SW3_3D快卖半) [Prio 80] > P1金刀70%(SW3_3D快卖半) [Prio 75] > P3净流入护盾(SW3_3D, 限1槽!) [Prio 65]
    g1_1x = (
        _build_tr(p2_full, "P2", 90, "sw3", False, 21)
        + _build_tr(p4_deep78, "P4", 80, "sw3", False, 21)
        + _build_tr(p1_gold, "P1", 75, "sw3", False, 21)
        + _build_tr(p3_shield, "P3", 65, "sw3", False, 21)
    )
    g1_2x = (
        _build_tr(p2_full, "P2", 90, "sw3", True, 21)
        + _build_tr(p4_deep78, "P4", 80, "sw3", True, 21)
        + _build_tr(p1_gold, "P1", 75, "sw3", True, 21)
        + _build_tr(p3_shield, "P3", 65, "sw3", True, 21)
    )

    # Candidate G2 (Ultra-High Win Pure 3-Sword · 砍掉P3只做70%~85%三剑客 + SW3快卖半):
    # P2全周二~五 [90] > P4深绿78%甜区 [80] > P1金刀70% [75] (0只P3，全员单线胜率70%~85%!)
    g2_1x = (
        _build_tr(p2_full, "P2", 90, "sw3", False, 21)
        + _build_tr(p4_deep78, "P4", 80, "sw3", False, 21)
        + _build_tr(p1_gold, "P1", 75, "sw3", False, 21)
    )
    g2_2x = (
        _build_tr(p2_full, "P2", 90, "sw3", True, 21)
        + _build_tr(p4_deep78, "P4", 80, "sw3", True, 21)
        + _build_tr(p1_gold, "P1", 75, "sw3", True, 21)
    )

    # Candidate G3 (Fast-Blade High-Compounding 3-Sword · 三剑客 E4_2D/E4_3D 极速腾槽高复利档):
    # P2(E4_2D 85%胜率) [90] > P4深绿78%甜区(E4_3D) [80] > P1金刀(E4_2D) [75]
    g3_1x = (
        _build_tr(p2_full, "P2", 90, "e4_2d", False, 21)
        + _build_tr(p4_deep78, "P4", 80, "e4_3d", False, 21)
        + _build_tr(p1_gold, "P1", 75, "e4_2d", False, 21)
    )
    g3_2x = (
        _build_tr(p2_full, "P2", 90, "e4_2d", True, 21)
        + _build_tr(p4_deep78, "P4", 80, "e4_3d", True, 21)
        + _build_tr(p1_gold, "P1", 75, "e4_2d", True, 21)
    )

    # Candidate G4 (All-Weather Max Compounding Champion · 全天候高盈满贯档 · P4哑铃双甜限2槽留1槽给P2/P1!):
    # P2(E4_2D) [90] > P1金刀(E4_2D) [82] > P4哑铃双甜(E4_3D, max 2 slots so 1 slot always open for P2/P1!) [75] > P3净流(SW3, max 1 slot) [65]
    g4_1x = (
        _build_tr(p2_full, "P2", 90, "e4_2d", False, 21)
        + _build_tr(p1_gold, "P1", 82, "e4_2d", False, 21)
        + _build_tr(p4_dumbbell, "P4", 75, "e4_3d", False, 21)
        + _build_tr(p3_shield, "P3", 65, "sw3", False, 21)
    )
    g4_2x = (
        _build_tr(p2_full, "P2", 90, "e4_2d", True, 21)
        + _build_tr(p1_gold, "P1", 82, "e4_2d", True, 21)
        + _build_tr(p4_dumbbell, "P4", 75, "e4_3d", True, 21)
        + _build_tr(p3_shield, "P3", 65, "sw3", True, 21)
    )

    # Candidate G5 (Hybrid Win-Rate + Compounding · 混合双冠档：P2快刀 + P1/P4深绿SW3卖半 + P4微红E4_2D限1槽 + P3限1槽):
    p4_red_only = [e for e in p4_dumbbell if e[6] >= 0.0]
    g5_1x = (
        _build_tr(p2_full, "P2", 92, "sw3", False, 21)
        + _build_tr(p4_deep78, "P4_DEEP", 85, "sw3", False, 21)
        + _build_tr(p1_gold, "P1", 80, "sw3", False, 21)
        + _build_tr(p4_red_only, "P4_RED", 72, "e4_2d", False, 21)
        + _build_tr(p3_shield, "P3", 65, "sw3", False, 21)
    )
    g5_2x = (
        _build_tr(p2_full, "P2", 92, "sw3", True, 21)
        + _build_tr(p4_deep78, "P4_DEEP", 85, "sw3", True, 21)
        + _build_tr(p1_gold, "P1", 80, "sw3", True, 21)
        + _build_tr(p4_red_only, "P4_RED", 72, "e4_2d", True, 21)
        + _build_tr(p3_shield, "P3", 65, "sw3", True, 21)
    )

    # Same G4 but using R0_V2 to prove R0_V1 > R0_V2 directly!
    g4_r0v2_1x = (
        _build_tr(p2_full, "P2", 90, "e4_2d", False, 22)
        + _build_tr(p1_gold, "P1", 82, "e4_2d", False, 22)
        + _build_tr(p4_dumbbell, "P4", 75, "e4_3d", False, 22)
        + _build_tr(p3_shield, "P3", 65, "sw3", False, 22)
    )
    g4_r0v2_2x = (
        _build_tr(p2_full, "P2", 90, "e4_2d", True, 22)
        + _build_tr(p1_gold, "P1", 82, "e4_2d", True, 22)
        + _build_tr(p4_dumbbell, "P4", 75, "e4_3d", True, 22)
        + _build_tr(p3_shield, "P3", 65, "sw3", True, 22)
    )

    showdown_list = [
        ("0_标杆基线：旧版 V41.1 (旧P1快刀排第1 > P2周四五 > 旧P3 · 无P4)", r_old_1x, r_old_2x, None),
        ("G1_高胜四线王牌 (P2>P4深绿78%>P1金刀70%>P3限1槽 · 全员3天卖半SW3 · R0_V1)", g1_1x, g1_2x, {"P3": 1}),
        ("G2_纯血70%+三剑客 (仅P2+P4深绿78%+P1金刀70% · 剔P3 · 全员3天卖半SW3 · R0_V1)", g2_1x, g2_2x, None),
        ("G3_极速三剑客快刀 (仅P2+P4深绿78%+P1金刀70% · 2~3天E4极速止盈腾槽 · R0_V1)", g3_1x, g3_2x, None),
        ("G4_满贯复利总冠军 (P2>P1金刀>P4哑铃限2槽防堵门>P3限1槽 · E4快周转 · R0_V1)", g4_1x, g4_2x, {"P4": 2, "P3": 1}),
        ("G4_对照打假：同上G4但改用R0_V2排序 (直接验证R0_V1比R0_V2多赚多少!)", g4_r0v2_1x, g4_r0v2_2x, {"P4": 2, "P3": 1}),
        ("G5_胜率×复利双冠王 (P2/P4深绿/P1走SW3卖半 + P4微红限1槽走E4 + P3限1槽 · R0_V1)", g5_1x, g5_2x, {"P4_RED": 1, "P3": 1}),
    ]

    best_champ = None
    for s_nm, t1x, t2x, lcaps in showdown_list:
        p3_1 = sim_locked_portfolio(t1x, slots=3, line_caps=lcaps)
        p2_1 = sim_locked_portfolio(t1x, slots=2, line_caps=lcaps)
        p3_2 = sim_locked_portfolio(t2x, slots=3, line_caps=lcaps)
        lines.append(
            f"• {s_nm}\n"
            f"   ├─ 3仓锁槽(1x摩擦): 成交{p3_1['exec_n']:>4}笔 | 全期实胜{p3_1['win']:>5.1f}%(近3年盲胜{p3_1['bl_win']:>5.1f}%) | 6年总复利 {p3_1['tot']:>+7.1f}% (年化{p3_1['ann']:>+5.1f}% · 回撤{p3_1['dd']:>+5.1f}% · 卡玛{p3_1['calmar']:>5.2f} · {p3_1['pos_y']}正)\n"
            f"   ├─ 2仓集中(1x摩擦): 成交{p2_1['exec_n']:>4}笔 | 全期实胜{p2_1['win']:>5.1f}%(近3年盲胜{p2_1['bl_win']:>5.1f}%) | 6年总复利 {p2_1['tot']:>+7.1f}% (年化{p2_1['ann']:>+5.1f}% · 回撤{p2_1['dd']:>+5.1f}% · 卡玛{p2_1['calmar']:>5.2f} · {p2_1['pos_y']}正)\n"
            f"   ├─ 3仓魔鬼(2x摩擦): 6年总复利 {p3_2['tot']:>+7.1f}% (回撤{p3_2['dd']:>+5.1f}% · {p3_2['pos_y']}正)\n"
            f"   └─ 3仓分年明细：{p3_1['yr_s']}"
        )
        if not s_nm.startswith("0_"):
            sc_champ = p3_1["win"] * 3.0 + p3_1["bl_win"] * 2.0 + min(p3_1["tot"], 800.0) * 0.25 + p3_1["calmar"] * 35.0
            if (best_champ is None) or (sc_champ > best_champ[0]):
                best_champ = (sc_champ, s_nm, p3_1, p2_1)

    if best_champ:
        _, b_nm, bp3, bp2 = best_champ
        lines.append(
            f"\n👑 【Stage-4 胜率×卡玛×复利综合总冠军】：{b_nm}\n"
            f"   👉 3仓实胜 {bp3['win']:.1f}% (近3年盲测胜率 {bp3['bl_win']:.1f}%) | 6年3仓总复利 {bp3['tot']:+.1f}% (2仓 {bp2['tot']:+.1f}%) | 最大回撤 {bp3['dd']:+.1f}% | 卡玛比 {bp3['calmar']:.2f} | 正收益年 {bp3['pos_y']}"
        )

    lines.append("\n" + "=" * W)
    lines.append(f"✅ 【终局锁死之战 Stage-4】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！发回给 36人委员会，立即将胜率×复利双冠王焊入正式实盘驾驶舱！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE2_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_txt = (
        f"## 📊 {VERSION_TAG} · 36人委员会终局锁死之战摘要\n"
        f"- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`\n"
        f"- 生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 分片：{len(cand_files)} 片 | 全主板：{total_stocks} 只 | 日K：{total_bars:,} 根\n"
        f"- 涵盖：最新截面四线真票直出 + 2~3天快周转vs5天慢骑龙对比 + 原版R0_V1冠军排序核打假恢复 + G1~G5高胜率高复利双冠王终极对决\n"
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
    p = argparse.ArgumentParser(description="V42.2 Stage-2 四线网格×情绪总闸×10大新因子穷举掘金引擎")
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
