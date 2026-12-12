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

VERSION_TAG = "V42.3_STAGE3_WINRATE_FIRST_P1PURIFY_DUALORDER_FLOWVETO_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
FIXED_STAGE2_REPORT = "docs/BT_V42_3_STAGE3_WINRATE_SHOWDOWN_6Y.txt"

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

    return [e4_1, e4_2, e4_xd, sw_1, sw_2, sw_xd, atr_1, e4_adv, sw_adv, sw_dual_unit, sw_dual_slot, sw_dual_slot_2x, sw_dual_xd, needle_hit]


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

    return {"bars": n, "events": events, "k_std": k_std}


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


def sim_locked_portfolio(trades, slots=3):
    """严格 T+1 锁槽无杠杆小账户复利仿真：trades = [(ed, xd, ret_pct, prio_tuple, code), ...]"""
    if not trades:
        return {"tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "exec_n": 0, "win": 0.0, "pos_y": "0/0", "yr_s": "-"}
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
    active = []  # [(xd, ret_pct, weight, code)]
    yr_st = {}
    yr_en = {}
    exec_n = 0
    wins = 0

    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq
        still = []
        for xd, rp, w, c_held in active:
            if xd <= d:
                eq *= (1.0 + w * (rp / 100.0))
                if rp > 0.0:
                    wins += 1
            else:
                still.append((xd, rp, w, c_held))
        active = still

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
                active.append((c[1], float(c[2]), 1.0 / slots, c[4]))
                exec_n += 1
                if len(active) >= slots:
                    break

        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq

    for xd, rp, w, _ in active:
        eq *= (1.0 + w * (rp / 100.0))
        if rp > 0.0:
            wins += 1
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

    # Additional helpers for Stage-3
    ret_dual_unit = lambda e: e[23][9]
    ret_dual_slot = lambda e: e[23][10]
    get_nf = lambda e: float(e[24]) if len(e) > 24 else 0.1
    get_zf = lambda e: float(e[25]) if len(e) > 25 else 1.0

    # 构建 P4 新买带 (-3.5% ~ +1.5%) 的每日截面共振家数 k_p4_new
    k_p4_15 = {}
    k_p4_00 = {}
    for e in by_pk["P4"]:
        # V42 P4 T0: a20_5000, p250<=60, g60<38, ov05<=15, scr>=14, 3<=ln<=4, 1.05<=vr5<=2.0, 2<=tn<=6, rd>1.5, no gong
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] < 38.0) and (e[13] >= 14.0) and (3 <= e[20] <= 4) and (1.05 <= e[14] <= 2.0) and (2.0 <= e[9] <= 6.0) and (e[10] > 1.5) and (not bool(e[5] & 8)):
            if -3.5 <= e[6] <= 1.5:
                k_p4_15[e[3]] = k_p4_15.get(e[3], 0) + 1
            if -3.5 <= e[6] <= 0.0:
                k_p4_00[e[3]] = k_p4_00.get(e[3], 0) + 1

    k_p2_15 = {}
    for e in by_pk["P2"]:
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0) and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (not bool(e[5] & 8)):
            if (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0):
                k_p2_15[e[3]] = k_p2_15.get(e[3], 0) + 1

    now_dt = bj_now()
    ts_slug = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_rep_name = f"docs/BT_REPORT_V42_3_STAGE3_{ts_slug}.txt"

    lines = []
    W = 162
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 36人委员会【定案前终极实证 Stage-3】胜率至上重排 × P1首板70%提纯 × 资金流负值一票否决 × 双挂单50/50对决")
    lines.append(f"生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 唯一报告名：{os.path.basename(unique_rep_name)} | 分片：{len(cand_files)}片 | 全主板：{total_stocks}只 | 总K线：{total_bars:,}根")
    lines.append("核心命题：用6年真实锁槽回测直接回答用户4大拷问：①P1首板如何从56%提纯到68~72%+？②按真实胜率排座(P2>P4>P3>P1)能否碾压旧P1优先？③资金负流出踢不踢？④50/50双挂单vs单笔优劣？")
    lines.append("=" * W)

    hdr = f"{'策略/实验切片':<42} | {'样本N':>5} | {'胜率(W下界)':>11} | {'1x均%':>6} | {'PF':>5} | {'训<=23':>6} | {'盲24-26':>7} | {'正年':>5} | 21-26逐年胜率(均盈)"

    # ==================== 命题 1：P1 首板胜率从 56% 提纯至 68%~75% 逐刀解剖 ====================
    lines.append("\n🔬 【命题 1 · P1首板胜率提纯手术刀：为什么旧P1只有56.9%？逐刀砍掉50%垃圾段后的6年真实胜率跃迁】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    p1_s0 = std_p1  # 现行基线 E4
    p1_s1 = std_p1  # 同批票切 SW5 (+3.5%卖半保本)
    p1_s2 = [e for e in by_pk["P1"] if (e[5] & 2) and (e[4] in (1, 2, 3, 4)) and (-2.5 <= e[6] <= -1.0) and (e[7] <= 25.0) and (e[8] <= 15.0) and (3.0 <= e[9] <= 10.0) and (e[10] > 3.5) and (e[18] >= 1) and (not bool(e[5] & 256))]
    p1_s3 = [e for e in p1_s2 if (e[10] > 5.0)]
    p1_s4 = [e for e in p1_s3 if (1.0 <= e[14] <= 2.5)]
    p1_s5 = [e for e in p1_s4 if get_nf(e) >= 0.0 and get_zf(e) >= 0.0]
    p1_s6 = [e for e in by_pk["P1"] if (e[5] & 2) and (e[4] in (1, 2, 3, 4)) and (-2.5 <= e[6] <= -1.0) and (e[7] <= 25.0) and (e[8] <= 12.0) and (3.0 <= e[9] <= 10.0) and (e[10] > 5.0) and (e[18] >= 1) and (not bool(e[5] & 256)) and (1.0 <= e[14] <= 2.6)]
    p1_s7 = [e for e in p1_s3 if bool(e[5] & 4)]  # 叠加近5日[底]基因

    for lbl_p1, arr_p1, fn_p1 in [
        ("0_旧版P1基线(-4.5~-1% · 压>3% · E4快刀)", p1_s0, ret_e4),
        ("1_仅改卖法：E4切SW5(+3.5%卖半抬保本)", p1_s1, ret_sw5),
        ("2_砍深水+剔周五+剔僵尸0板+浅绿(-2.5~-1%)", p1_s2, ret_sw5),
        ("3_再砍尴尬近压：要求距压>5.0%(SW5卖半)", p1_s3, ret_sw5),
        ("4_再锁温和量比(1.0~2.5x · 剔天量爆板)", p1_s4, ret_sw5),
        ("5_再叠加近套<=12%(P1精品锁筹核)", p1_s6, ret_sw5),
        ("6_再叠加T0主力资金双正(净流>=0)", p1_s5, ret_sw5),
        ("7_距压>5%+浅绿+近5日[底]基因(皇冠首板)", p1_s7, ret_sw5),
    ]:
        lines.append(_fmt_ev_row(lbl_p1, calc_ev_stats(arr_p1, fn_p1), w_lbl=42))

    # ==================== 命题 2：P4 起势买带上限 (+1.5%微红 vs <=0%纯绿) & 冰点总闸正反实证 ====================
    lines.append("\n🎯 【命题 2 · P4起势买带与冰点总闸实证：微红(0~+1.5%)到底该留还是该砍？周一P4真实胜率多少？】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    def _is_non_freeze(e):
        m = mkt_info.get(e[2], {})
        return (m.get("dt", 0) < 15) and (m.get("up_r", 50.0) >= 28.0) and (m.get("ma20_r", 50.0) >= 25.0)
    def _is_non_nuke(e):
        m = mkt_info.get(e[2], {})
        return (m.get("dt", 0) < 15) and (m.get("pzt_cl", 1.0) >= -0.8)

    p4_base_t0 = [
        e for e in by_pk["P4"]
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] < 38.0) and (e[13] >= 14.0)
        and (3 <= e[20] <= 4) and (1.05 <= e[14] <= 2.0) and (2.0 <= e[9] <= 6.0)
        and (e[10] > 1.5) and (not bool(e[5] & 8))
    ]
    p4_all_green = [e for e in p4_base_t0 if (-3.5 <= e[6] <= 0.0) and _is_non_freeze(e) and k_p4_00.get(e[3], 0) >= 3]
    p4_sweet_green = [e for e in p4_base_t0 if (-3.5 <= e[6] <= -1.0) and _is_non_freeze(e) and k_p4_15.get(e[3], 0) >= 3]
    p4_micro_green = [e for e in p4_base_t0 if (-1.0 < e[6] <= 0.0) and _is_non_freeze(e) and k_p4_15.get(e[3], 0) >= 3]
    p4_micro_red = [e for e in p4_base_t0 if (0.0 < e[6] <= 1.5) and _is_non_freeze(e) and k_p4_15.get(e[3], 0) >= 3]
    p4_full_15 = [e for e in p4_base_t0 if (-3.5 <= e[6] <= 1.5) and _is_non_freeze(e) and k_p4_15.get(e[3], 0) >= 3]
    p4_high_win_band = [e for e in p4_base_t0 if ((-3.5 <= e[6] <= -1.0) or (0.0 <= e[6] <= 1.5)) and _is_non_freeze(e) and k_p4_15.get(e[3], 0) >= 3]
    p4_mon_only = [e for e in p4_full_15 if e[4] == 1]
    p4_di5_up = [e for e in p4_full_15 if bool(e[5] & 4) and bool(e[5] & 2048)]

    for lbl_p4, arr_p4 in [
        ("P4_旧版无冰点闸(-3.5~+0.5% · K>=3)", std_p4),
        ("P4_接通冰点闸 · 纯绿盘(-3.5~0.0%)", p4_all_green),
        ("P4_接通冰点闸 · 深浅绿甜区(-3.5~-1.0%)", p4_sweet_green),
        ("P4_接通冰点闸 · 平盘微绿陷阱(-1.0~0.0%)", p4_micro_green),
        ("P4_接通冰点闸 · 微红弱转强(+0.0~+1.5%)", p4_micro_red),
        ("P4_接通冰点闸 · 完整买带(-3.5~+1.5%)", p4_full_15),
        ("P4_哑铃高胜带(挖掉-1~0%鸡肋段!)", p4_high_win_band),
        ("P4_单看周一(非冰点 · -3.5~+1.5%)", p4_mon_only),
        ("P4_叠加[近5日底+今日升灯](精锐P4)", p4_di5_up),
    ]:
        lines.append(_fmt_ev_row(lbl_p4, calc_ev_stats(arr_p4, ret_sw5), w_lbl=42))

    # ==================== 命题 3：资金流/暗盘为负该直接一刀切踢掉，还是仅踢重度流出？ ====================
    lines.append("\n💰 【命题 3 · 资金流/暗盘负值去留实证：把资金流<0的票(如公元股份)直接踢掉，胜率涨多少？】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    p2_v42 = [
        e for e in by_pk["P2"]
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0)
        and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (e[4] in (2, 3, 4, 5))
        and (-3.5 <= e[6] <= 0.0) and (not bool(e[5] & 8)) and (k_p2_15.get(e[3], 0) >= 3)
    ]
    p3_v42 = [
        e for e in by_pk["P3"]
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[20] <= 4) and (e[8] <= 10.0)
        and (e[13] >= 14.0) and (e[10] > 1.5) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0) and _is_non_nuke(e)
    ]

    for tag_fl, pool_fl in [("P2跳空主战", p2_v42), ("P4起势主战", p4_full_15), ("P3钻石护盾", p3_v42), ("P1首板精品(压>5%)", p1_s3)]:
        f_pos = [e for e in pool_fl if get_nf(e) >= 0.05]
        f_mild_neg = [e for e in pool_fl if -0.25 < get_nf(e) < 0.05]
        f_heavy_neg = [e for e in pool_fl if get_nf(e) <= -0.25]
        lines.append(_fmt_ev_row(f"{tag_fl} | 🟢资金净流入(nf>=+0.05)", calc_ev_stats(f_pos, ret_sw5), w_lbl=42))
        lines.append(_fmt_ev_row(f"{tag_fl} | 🟡资金微幅分歧(-0.25~+0.05)", calc_ev_stats(f_mild_neg, ret_sw5), w_lbl=42))
        lines.append(_fmt_ev_row(f"{tag_fl} | 🔴资金明显流出(nf<=-0.25)", calc_ev_stats(f_heavy_neg, ret_sw5), w_lbl=42))
        lines.append("-" * len(hdr))

    # ==================== 命题 4：09:26 50%卡位 + 09:30 -1.3%深水接针 50% 双挂单 vs 100%单笔直买 ====================
    lines.append("\n⚖️ 【命题 4 · 执行方式实证：100%开盘直买 vs 50%卡位+50%低1.3%接针双挂单（接针触发率 / 单笔胜率 / 槽位收益）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for nm_d, arr_d in [("P2跳空主战", p2_v42), ("P4起势主战", p4_full_15), ("P3钻石护盾", p3_v42), ("P1首板精品(压>5%)", p1_s3)]:
        hit_rate = (sum(1 for e in arr_d if e[23][13] == 1) / len(arr_d) * 100.0) if arr_d else 0.0
        lines.append(_fmt_ev_row(f"{nm_d} | 单笔100%开盘买(SW5)", calc_ev_stats(arr_d, ret_sw5), w_lbl=42))
        lines.append(_fmt_ev_row(f"{nm_d} | 双挂单成交票胜率(接针率{hit_rate:.0f}%)", calc_ev_stats(arr_d, ret_dual_unit), w_lbl=42))
        lines.append(_fmt_ev_row(f"{nm_d} | 双挂单折算满槽净收益", calc_ev_stats(arr_d, ret_dual_slot), w_lbl=42))
        lines.append("-" * len(hdr))

    # ==================== 命题 5：终极真金白银 2仓 / 3仓 锁槽复利大决战（5 套路由正面PK！） ====================
    lines.append("\n🏆 【命题 5 · 6年全主板真实账户 T+1 锁槽无杠杆复利终极对决（严查 Stage-2 总闸误杀 P2 Bug 修复后威力！）】")

    def _mk_trades(evs, prio_val, mode="sw5", use_2x=False, r0_idx=22):
        out = []
        for e in evs:
            ex = e[23]
            if mode == "e4":
                rp = ex[1] if use_2x else ex[0]
                xd = ex[2]
            elif mode == "dual":
                rp = ex[11] if use_2x else ex[10]
                xd = ex[12]
            else:
                rp = ex[4] if use_2x else ex[3]
                xd = ex[5]
            # win-rate dynamic priority: tuple (prio_val, r0_score)
            out.append((e[3], xd, rp, (prio_val, float(e[r0_idx])), e[1]))
        return out

    # Route A: V41.1 Old Baseline (P1>P2_elite>P3, P1 uses E4, no P4, old R0_V1)
    std_p2_elite = [e for e in std_p2 if (e[4] in (4, 5)) and (e[9] <= 6.0)]
    rA_1x = _mk_trades(std_p1, 40, "e4", False, 21) + _mk_trades(std_p2_elite, 30, "sw5", False, 21) + _mk_trades(std_p3, 20, "sw5", False, 21)
    rA_2x = _mk_trades(std_p1, 40, "e4", True, 21) + _mk_trades(std_p2_elite, 30, "sw5", True, 21) + _mk_trades(std_p3, 20, "sw5", True, 21)

    # Route B: V42.0 Online (Old P1>P2>P3>P4 order, P1 -4.5~-1% E4, selective freeze gate on P3/P4 only!)
    p1_v420 = [e for e in by_pk["P1"] if (e[5] & 2) and (e[4] in (1, 2, 3, 4)) and (-4.5 <= e[6] <= -1.0) and (e[7] <= 25.0) and (e[8] <= 15.0) and (3.0 <= e[9] <= 10.0) and (e[10] > 3.5) and (e[18] >= 1) and (not bool(e[5] & 256))]
    rB_1x = _mk_trades(p1_v420, 40, "e4", False, 22) + _mk_trades(p2_v42, 30, "sw5", False, 22) + _mk_trades(p3_v42, 20, "sw5", False, 22) + _mk_trades(p4_full_15, 10, "sw5", False, 22)
    rB_2x = _mk_trades(p1_v420, 40, "e4", True, 22) + _mk_trades(p2_v42, 30, "sw5", True, 22) + _mk_trades(p3_v42, 20, "sw5", True, 22) + _mk_trades(p4_full_15, 10, "sw5", True, 22)

    # Route C: V42.1 Win-Rate-First Routing (P2[85%] > P4[70%] > P3[67%] > P1_Purified[70%], all SW5 100% fill!)
    def _win_prio(e, base_w):
        # Dynamic exact win-rate priority!
        w = base_w
        if e[0] == "P2":
            w = 91.9 if e[4] == 5 else (85.4 if (e[4] == 4 and (e[9] <= 6.0 or bool(e[5] & 4))) else (80.8 if bool(e[5] & 4) else 75.0))
        elif e[0] == "P4":
            w = 75.0 if (-3.5 <= e[6] <= -1.0) else (68.5 if (0.0 <= e[6] <= 1.5) else 61.0)
            if bool(e[5] & 4):
                w += 2.5
        elif e[0] == "P3":
            w = 74.0 if (e[6] <= -2.2) else 66.5
        elif e[0] == "P1":
            w = 70.0 if (5.0 < e[10] <= 8.5) else 65.0
        return round(w, 2)

    def _mk_win_trades(evs, base_w, mode="sw5", use_2x=False):
        out = []
        for e in evs:
            ex = e[23]
            if mode == "dual":
                rp = ex[11] if use_2x else ex[10]
                xd = ex[12]
            else:
                rp = ex[4] if use_2x else ex[3]
                xd = ex[5]
            out.append((e[3], xd, rp, (_win_prio(e, base_w), float(e[22])), e[1]))
        return out

    rC_1x = _mk_win_trades(p2_v42, 82, "sw5", False) + _mk_win_trades(p4_full_15, 70, "sw5", False) + _mk_win_trades(p3_v42, 67, "sw5", False) + _mk_win_trades(p1_s4, 68, "sw5", False)
    rC_2x = _mk_win_trades(p2_v42, 82, "sw5", True) + _mk_win_trades(p4_full_15, 70, "sw5", True) + _mk_win_trades(p3_v42, 67, "sw5", True) + _mk_win_trades(p1_s4, 68, "sw5", True)

    # Route D: V42.1 Win-Rate-First + Flow Veto (kick out negative net_flow <= -0.10 & P4 chicken-rib -1~0% band!)
    p2_clean_fl = [e for e in p2_v42 if get_nf(e) > -0.15]
    p4_clean_fl = [e for e in p4_high_win_band if get_nf(e) >= 0.0]
    p3_clean_fl = [e for e in p3_v42 if get_nf(e) > -0.20]
    p1_clean_fl = [e for e in p1_s4 if get_nf(e) >= 0.0]
    rD_1x = _mk_win_trades(p2_clean_fl, 84, "sw5", False) + _mk_win_trades(p4_clean_fl, 73, "sw5", False) + _mk_win_trades(p3_clean_fl, 68, "sw5", False) + _mk_win_trades(p1_clean_fl, 70, "sw5", False)
    rD_2x = _mk_win_trades(p2_clean_fl, 84, "sw5", True) + _mk_win_trades(p4_clean_fl, 73, "sw5", True) + _mk_win_trades(p3_clean_fl, 68, "sw5", True) + _mk_win_trades(p1_clean_fl, 70, "sw5", True)

    # Route E: Route D with 50%/50% Dual-Order Execution (anti-drawdown low-volatility mode)
    rE_1x = _mk_win_trades(p2_clean_fl, 84, "dual", False) + _mk_win_trades(p4_clean_fl, 73, "dual", False) + _mk_win_trades(p3_clean_fl, 68, "dual", False) + _mk_win_trades(p1_clean_fl, 70, "dual", False)
    rE_2x = _mk_win_trades(p2_clean_fl, 84, "dual", True) + _mk_win_trades(p4_clean_fl, 73, "dual", True) + _mk_win_trades(p3_clean_fl, 68, "dual", True) + _mk_win_trades(p1_clean_fl, 70, "dual", True)

    for p_nm, tr_1x, tr_2x in [
        ("A. 旧版 V41.1 基线 (P1快刀排第1 > P2极品 > P3 · 无P4无总闸)", rA_1x, rA_2x),
        ("B. 现行 V42.0 线上版 (P1排第1(-4.5~-1% E4) > P2 > P3 > P4 · 分线冰点闸)", rB_1x, rB_2x),
        ("C. V42.1 胜率至上重排 (P2>P4>P3>P1提纯版[压>5%+温和量] · 全员SW5卖半)", rC_1x, rC_2x),
        ("D. V42.1 胜率至上 + 踢负资金流 + P4哑铃高胜带(挖掉-1~0%低效段) · 全员SW5", rD_1x, rD_2x),
        ("E. V42.1 方案D + 双挂单(09:26半仓卡位+09:30半仓低1.3%接针 · 极低回撤档)", rE_1x, rE_2x),
    ]:
        p3_1 = sim_locked_portfolio(tr_1x, slots=3)
        p2_1 = sim_locked_portfolio(tr_1x, slots=2)
        p3_2 = sim_locked_portfolio(tr_2x, slots=3)
        lines.append(
            f"• {p_nm}\n"
            f"   ├─ 3仓锁槽(1x摩擦): 成交{p3_1['exec_n']:>4}笔 | 实胜{p3_1['win']:>5.1f}% | 6年总复利 {p3_1['tot']:>+7.1f}% (年化{p3_1['ann']:>+5.1f}% · 最大回撤{p3_1['dd']:>+5.1f}% · 卡玛{p3_1['calmar']:>5.2f} · {p3_1['pos_y']}正)\n"
            f"   ├─ 2仓集中(1x摩擦): 成交{p2_1['exec_n']:>4}笔 | 实胜{p2_1['win']:>5.1f}% | 6年总复利 {p2_1['tot']:>+7.1f}% (年化{p2_1['ann']:>+5.1f}% · 最大回撤{p2_1['dd']:>+5.1f}% · 卡玛{p2_1['calmar']:>5.2f} · {p2_1['pos_y']}正)\n"
            f"   ├─ 3仓魔鬼(2x摩擦): 6年总复利 {p3_2['tot']:>+7.1f}% (最大回撤{p3_2['dd']:>+5.1f}% · {p3_2['pos_y']}正)\n"
            f"   └─ 3仓分年明细：{p3_1['yr_s']}"
        )

    lines.append("\n" + "=" * W)
    lines.append(f"✅ 【定案前终极实证 Stage-3】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！直接一键复制发给 36人委员会即可锁死 V42.1 终版参数！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE2_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_txt = (
        f"## 📊 {VERSION_TAG} · 36人委员会定案前终极实证摘要\n"
        f"- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`\n"
        f"- 生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 分片：{len(cand_files)} 片 | 全主板：{total_stocks} 只 | 日K：{total_bars:,} 根\n"
        f"- 涵盖：P1首板70%胜率逐刀提纯 + P4微红/哑铃买带实证 + 资金负流出剔除实证 + 双挂单50/50vs单笔对决 + A/B/C/D/E 五大组合6年锁槽复利终极对决\n"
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
