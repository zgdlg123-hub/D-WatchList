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

VERSION_TAG = "V42.2_STAGE2_4LINES_SENTIMENT_10FACTORS_MINER_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
FIXED_STAGE2_REPORT = "docs/BT_V42_2_STAGE2_FACTORS_6Y.txt"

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

    return [e4_1, e4_2, e4_xd, sw_1, sw_2, sw_xd, atr_1, e4_adv, sw_adv]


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

    now_dt = bj_now()
    ts_slug = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_rep_name = f"docs/BT_REPORT_V42_2_STAGE2_{ts_slug}.txt"

    lines = []
    W = 160
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 36人委员会【分段穷举第二战】四线全网格 × 情绪总闸 × 10大新因子掘金战报")
    lines.append(f"生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 唯一报告名：{os.path.basename(unique_rep_name)} | 分片：{len(cand_files)}片 | 全主板：{total_stocks}只 | 日K：{total_bars:,}根 | 超集事件：{len(all_evs):,}条 | 峰值耗时：{max_elapsed:.1f}s")
    lines.append("口径：双轨复权(fqt=0真实分币校准涨跌停/缺口/2.5元/历史ST期屏蔽) + 全量含财报亏(warn_only) + 严格零未来(情绪指标仅取T0收盘已知值)")
    lines.append("=" * W)

    hdr = f"{'策略/因子切片':<38} | {'样本N':>5} | {'胜率(W下界)':>11} | {'1x均%':>6} | {'PF':>5} | {'训<=23':>6} | {'盲24-26':>7} | {'正年':>5} | 21-26逐年胜率(均盈)"

    # ==================== 模块 1：现行 V41.1 基线 + 星期逐日 + 开盘带精细解剖 ====================
    lines.append("\n🔥 【模块 1A · 四线现行 V41.1 基线 + 09:30连续竞价逆向滑点压测 + ATR动态止盈止损对比】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for nm, sub, r_main, r_alt, r_slip in [
        ("P1首板_现行基线(E4快刀)", std_p1, ret_e4, ret_sw5, ret_e4_slip),
        ("P2跳空_现行基线(SW5骑龙 K>=3)", std_p2, ret_sw5, ret_e4, ret_sw5_slip),
        ("P3钻石_现行基线(SW5骑龙 周四五)", std_p3, ret_sw5, ret_e4, ret_sw5_slip),
        ("P4起势_现行基线(SW5骑龙 K>=3)", std_p4, ret_sw5, ret_e4, ret_sw5_slip),
    ]:
        lines.append(_fmt_ev_row(nm, calc_ev_stats(sub, r_main)))
        lines.append(_fmt_ev_row(nm.split("_")[0] + "_切另一卖法(P1切SW5/余切E4)", calc_ev_stats(sub, r_alt)))
        lines.append(_fmt_ev_row(nm.split("_")[0] + "_ATR14波动率自适应止盈损", calc_ev_stats(sub, ret_atr)))
        lines.append(_fmt_ev_row(nm.split("_")[0] + "_计入09:30抢筹逆向滑点(+0.3%)", calc_ev_stats(sub, r_slip)))
        lines.append("-" * len(hdr))

    lines.append("\n📅 【模块 1B · 星期效应逐日打假（周一~周五 ISO 1~5 真实表现：严查 P2避周一、P3仅周四五 是否6年恒成立）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    wd_cn = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五"}
    for pk, base_flt, rfn in [
        ("P1首板", lambda e: (e[5] & 1) and (-4.5 <= e[6] <= -1.0), ret_e4),
        ("P2跳空(不限星期)", lambda e: (e[5] & 1) and (-3.5 <= e[6] <= 0.0), ret_sw5),
        ("P3钻石(不限星期)", lambda e: (e[5] & 1) and (-2.8 <= e[6] <= -1.0), ret_sw5),
        ("P4起势", lambda e: (e[5] & 1) and (-3.5 <= e[6] <= 0.5), ret_sw5),
    ]:
        pk_key = pk[:2]
        for w in (1, 2, 3, 4, 5):
            sub = [e for e in by_pk[pk_key] if base_flt(e) and e[4] == w]
            lines.append(_fmt_ev_row(f"{pk} · {wd_cn[w]}(WD={w})", calc_ev_stats(sub, rfn)))
        lines.append("-" * len(hdr))

    lines.append("\n🎯 【模块 1C · 次日 09:25 集合竞价开盘幅度 1%~1.5% 精细步长甜区扫描（含 P5【突】微红确认新战线！）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    op_slices = [
        ("深水带(-6.0~-4.5%·现弃)", -6.0, -4.501),
        ("下甜区(-4.5~-2.5%)", -4.5, -2.501),
        ("浅绿带(-2.5~-1.0%)", -2.5, -1.001),
        ("微绿带(-1.0~0.0%)", -1.0, 0.0),
        ("微红弱转强(0.0~+1.8%)", 0.001, 1.8),
    ]
    for pk_key, pk_nm, t0_flt, rfn in [
        ("P1", "P1首板(标准T0)", lambda e: bool(e[5] & 1), ret_e4),
        ("P2", "P2跳空(标准T0·周二~五)", lambda e: bool(e[5] & 1) and (e[4] in (2, 3, 4, 5)), ret_sw5),
        ("P3", "P3钻石(标准T0·周四五)", lambda e: bool(e[5] & 1) and (e[4] in (4, 5)), ret_sw5),
        ("P4", "P4起势(标准T0)", lambda e: bool(e[5] & 1), ret_sw5),
        ("P5_TU", "P5新线·真突破[突](距压>1.5%)", lambda e: bool(e[5] & 1), ret_sw5),
    ]:
        for b_cn, blo, bhi in op_slices:
            sub = [e for e in by_pk[pk_key] if t0_flt(e) and (blo <= e[6] <= bhi)]
            if sub:
                lines.append(_fmt_ev_row(f"{pk_nm[:12]}|{b_cn}", calc_ev_stats(sub, rfn)))
        lines.append("-" * len(hdr))

    # ==================== 模块 2：跨分片 6 年每日真实全主板情绪总闸接通测试 ====================
    lines.append("\n🌡️ 【模块 2 · 重大补缺：将「全主板每日真实情绪温度总闸(T0收盘已知)」接通到四线（检验退潮熔断与暖盘共振）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for nm, sub, rfn in [
        ("P1首板", std_p1, ret_e4),
        ("P2跳空", std_p2, ret_sw5),
        ("P3钻石", std_p3, ret_sw5),
        ("P4起势", std_p4, ret_sw5),
    ]:
        # 严格用 T0 (e[2]) 收盘已知的大盘情绪，零未来函数决定 T+1 早盘是否允许开仓！
        s_ice = [e for e in sub if mkt_info.get(e[2], {}).get("dt", 0) >= 15 or mkt_info.get(e[2], {}).get("ma20_r", 50.0) < 25.0]
        s_nuke = [e for e in sub if mkt_info.get(e[2], {}).get("pzt_cl", 1.0) < -0.5 or mkt_info.get(e[2], {}).get("bomb_r", 20.0) >= 42.0]
        s_clean = [e for e in sub if mkt_info.get(e[2], {}).get("dt", 0) < 15 and mkt_info.get(e[2], {}).get("ma20_r", 50.0) >= 25.0 and mkt_info.get(e[2], {}).get("pzt_cl", 1.0) >= -0.5]
        s_hot = [e for e in sub if mkt_info.get(e[2], {}).get("ma20_r", 50.0) > 78.0]
        lines.append(_fmt_ev_row(f"{nm}|E1_退潮冰点(T0跌停>=15或MA20广度<25%)", calc_ev_stats(s_ice, rfn)))
        lines.append(_fmt_ev_row(f"{nm}|E2_接力亏钱期(昨板今收<-0.5%或炸板>=42%)", calc_ev_stats(s_nuke, rfn)))
        lines.append(_fmt_ev_row(f"{nm}|E3_情绪总闸放行(剔除冰点与亏钱期)", calc_ev_stats(s_clean, rfn)))
        lines.append(_fmt_ev_row(f"{nm}|E4_极度高潮过热(MA20广度>78%)", calc_ev_stats(s_hot, rfn)))
        lines.append("-" * len(hdr))

    # ==================== 模块 3：10 大以前漏掉的新增候选因子逐项穷举 ====================
    lines.append("\n💎 【模块 3A · P1首板主力线：以前漏掉的 6 大微观新因子穷举（封板干脆度/前日抢跑/股性基因/市值/周线/冤魂顶）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    # 在放宽了距压(>1.5%或<=1.5%贴顶)的 P1 池上测，同时看新因子对现行 std_p1 的提纯力
    p1_slices = [
        ("P1|封板纯度_早盘干脆硬板(日振幅<=10.5%)", [e for e in std_p1 if e[16] <= 10.5]),
        ("P1|封板纯度_盘中分歧烂板(日振幅>12.5%)", [e for e in std_p1 if e[16] > 12.5]),
        ("P1|首板量比_温和放量(1.0~2.4x)", [e for e in std_p1 if 1.0 <= e[14] <= 2.4]),
        ("P1|首板量比_天量爆板(>3.0x)", [e for e in std_p1 if e[14] > 3.0]),
        ("P1|前日未抢跑(T-1涨幅<3.5%真首起)", [e for e in std_p1 if e[17] < 3.5]),
        ("P1|前日已大阳抢跑(T-1涨幅>=4.5%双阳透支)", [e for e in std_p1 if e[17] >= 4.5]),
        ("P1|股性记忆_近90日0涨停(僵尸首板)", [e for e in std_p1 if e[18] == 0]),
        ("P1|股性记忆_近90日1~3次涨停(活跃基因)", [e for e in std_p1 if 1 <= e[18] <= 3]),
        ("P1|股性记忆_近90日>=4次涨停(老妖透支)", [e for e in std_p1 if e[18] >= 4]),
        ("P1|真实流通市值_小盘(<45亿)", [e for e in std_p1 if e[19] < 45.0]),
        ("P1|真实流通市值_中盘甜区(45~150亿)", [e for e in std_p1 if 45.0 <= e[19] <= 150.0]),
        ("P1|真实流通市值_大盘大象(>150亿)", [e for e in std_p1 if e[19] > 150.0]),
        ("P1|周线顺势(MA20斜率向上)", [e for e in std_p1 if bool(e[5] & 16)]),
        ("P1|周线逆势(MA20空头下行)", [e for e in std_p1 if not bool(e[5] & 16)]),
        ("P1|近10日无放量大阴冤魂顶", [e for e in std_p1 if not bool(e[5] & 32)]),
        ("P1|近10日有放量大阴冤魂顶(排雷靶)", [e for e in std_p1 if bool(e[5] & 32)]),
        ("P1|月末最后3日流动性抽血期(28~31号)", [e for e in std_p1 if e[3][8:10] >= "28"]),
        ("P1|非月末常规流动性期(01~27号)", [e for e in std_p1 if e[3][8:10] < "28"]),
    ]
    for lbl, sub in p1_slices:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(sub, ret_e4)))

    lines.append("\n💎 【模块 3B · P2跳空 / P3钻石 / P4起势：以前漏掉的新因子与核心参数重标定（共振K上下界 / SCR方向反转验证 / 周线 / [底]基因）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    p234_slices = [
        # P2 共振 K 值检验（K=1,2 独狼 vs K=3..7 黄金共振 vs K>=8 全市场过热一致）
        ("P2跳空|共振K=1~2(独狼现被拦)", [e for e in by_pk["P2"] if (e[5] & 1) and (e[4] in (2,3,4,5)) and (-3.5 <= e[6] <= 0.0) and (1 <= k_std["P2"].get(e[3], 0) <= 2)], ret_sw5),
        ("P2跳空|共振K=3~7(适度共振黄金区)", [e for e in by_pk["P2"] if (e[5] & 1) and (e[4] in (2,3,4,5)) and (-3.5 <= e[6] <= 0.0) and (3 <= k_std["P2"].get(e[3], 0) <= 7)], ret_sw5),
        ("P2跳空|共振K>=8(全市场普跳一致过热)", [e for e in by_pk["P2"] if (e[5] & 1) and (e[4] in (2,3,4,5)) and (-3.5 <= e[6] <= 0.0) and (k_std["P2"].get(e[3], 0) >= 8)], ret_sw5),
        ("P2跳空|放宽距压>1.5%+近5日带[底]王炸", [e for e in by_pk["P2"] if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0) and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (e[4] in (2,3,4,5)) and (-3.5 <= e[6] <= 0.0) and bool(e[5] & 4) and not bool(e[5] & 8)], ret_sw5),
        ("P2跳空|极品档(周四五+换手<=6%)+放宽距压>1.5%", [e for e in by_pk["P2"] if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0) and (e[8] <= 12.0) and (2.0 <= e[9] <= 6.0) and (e[10] > 1.5) and (e[4] in (4,5)) and (-3.5 <= e[6] <= 0.0) and not bool(e[5] & 8)], ret_sw5),
        ("P2跳空|周线顺势(MA20向上)", [e for e in std_p2 if bool(e[5] & 16)], ret_sw5),
        ("P2跳空|周线逆势(MA20下行)", [e for e in std_p2 if not bool(e[5] & 16)], ret_sw5),
        # P3 & P4 的 SCR 筹码集中度真相大检验（现行写的是 scr>=14 发散，对比 scr<14 高度锁仓！）
        ("P3钻石|超集_筹码高度集中锁仓(SCR<14·现被拦!)", [e for e in by_pk["P3"] if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[8] <= 10.0) and (e[10] > 1.5) and (e[13] < 14.0) and (e[4] in (4,5)) and (-2.8 <= e[6] <= -1.0)], ret_sw5),
        ("P3钻石|超集_筹码中等(SCR 14~20·现放行)", [e for e in by_pk["P3"] if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[8] <= 10.0) and (e[10] > 1.5) and (14.0 <= e[13] <= 20.0) and (e[4] in (4,5)) and (-2.8 <= e[6] <= -1.0)], ret_sw5),
        ("P3钻石|超集_筹码极度发散(SCR>20·现放行!)", [e for e in by_pk["P3"] if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[8] <= 10.0) and (e[10] > 1.5) and (e[13] > 20.0) and (e[4] in (4,5)) and (-2.8 <= e[6] <= -1.0)], ret_sw5),
        ("P4起势|超集_筹码高度集中锁仓(SCR<14·现被拦!)", [e for e in by_pk["P4"] if (e[5] & 2) and (e[11] <= 60.0) and (e[7] < 38.0) and (3.0 <= e[20] <= 4) and (1.05 <= e[14] <= 2.0) and (2.0 <= e[9] <= 6.0) and (e[10] > 1.5) and (e[13] < 14.0) and (-3.5 <= e[6] <= 0.5)], ret_sw5),
        ("P4起势|超集_筹码发散(SCR>20·现放行!)", [e for e in by_pk["P4"] if (e[5] & 2) and (e[11] <= 60.0) and (e[7] < 38.0) and (3.0 <= e[20] <= 4) and (1.05 <= e[14] <= 2.0) and (2.0 <= e[9] <= 6.0) and (e[10] > 1.5) and (e[13] > 20.0) and (-3.5 <= e[6] <= 0.5)], ret_sw5),
        ("P4起势|叠加今日升灯+近5日[底]+剔[攻]", [e for e in std_p4 if bool(e[5] & 2048) and bool(e[5] & 4) and not bool(e[5] & 8)], ret_sw5),
    ]
    for lbl, sub, rfn in p234_slices:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(sub, rfn)))

    # ==================== 模块 4：重构版 R0_V2 vs 现行 R0_V1 同日选 Top 1 单调性正面对决 ====================
    lines.append("\n📐 【模块 4 · R0 排序重构正面对决：同日多票竞选时，按旧版 R0_V1 挑第1名 vs 按修复版 R0_V2 挑第1名】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for nm, sub, rfn in [("P1首板", std_p1, ret_e4), ("P2跳空", std_p2, ret_sw5), ("P3钻石", std_p3, ret_sw5), ("P4起势", std_p4, ret_sw5)]:
        by_d = {}
        for e in sub:
            by_d.setdefault(e[3], []).append(e)
        top1_v1 = [max(arr, key=lambda x: x[21]) for arr in by_d.values()]
        top1_v2 = [max(arr, key=lambda x: x[22]) for arr in by_d.values()]
        lines.append(_fmt_ev_row(f"{nm}|同日按旧R0_V1挑Top1", calc_ev_stats(top1_v1, rfn)))
        lines.append(_fmt_ev_row(f"{nm}|同日按新R0_V2挑Top1(修scr符号+底基因)", calc_ev_stats(top1_v2, rfn)))

    # ==================== 模块 5：25号+35号专家全空间自动规则掘金榜（防过拟合盲测门禁 Top 20） ====================
    lines.append("\n🏆 【模块 5 · 全空间笛卡尔积自动掘金榜 Top 20（硬门禁：N>=100 · 24-26盲测均盈>0 · 正年>=5/6 · 按盲测×W下界×PF综合排序）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))

    mined_rules = []
    # 穷举 P1 候选规则网格 (gain60 x ov05 x 距压策略 x 封板振幅 x 股性/底基因 x 情绪闸门 x 卖法)
    for g_max in (20.0, 25.0, 32.0):
        for ov_m in (12.0, 15.0):
            for rd_mode, rd_fn in [
                ("距压>5或<=1.5贴顶", lambda e: (e[10] > 5.0 or e[10] <= 1.5) and not bool(e[5] & 256)),
                ("距压>3(现)", lambda e: e[10] > 3.0),
            ]:
                for extra_nm, extra_fn in [
                    ("硬板振幅<=11+无前抢", lambda e: e[16] <= 11.0 and e[17] < 4.0),
                    ("近5日[底]或活跃股性", lambda e: bool(e[5] & 4) or (1 <= e[18] <= 3)),
                    ("无冤魂顶+非老妖", lambda e: (not bool(e[5] & 32)) and e[18] <= 3),
                ]:
                    for gate_nm, gate_fn in [
                        ("带情绪闸", lambda e: mkt_info.get(e[2], {}).get("dt", 0) < 15 and mkt_info.get(e[2], {}).get("pzt_cl", 1.0) >= -0.5),
                        ("无闸", lambda e: True),
                    ]:
                        sub = [
                            e for e in by_pk["P1"]
                            if (e[5] & 2) and (-4.5 <= e[6] <= -1.0) and (3.0 <= e[9] <= 10.0)
                            and (e[7] <= g_max) and (e[8] <= ov_m) and rd_fn(e) and extra_fn(e) and gate_fn(e)
                        ]
                        if len(sub) >= 100:
                            for ex_nm, rfn in [("E4", ret_e4), ("SW5", ret_sw5)]:
                                st = calc_ev_stats(sub, rfn)
                                if st["bl"] > 0.5 and st["pos_y"] >= 5 and st["wlo"] >= 53.0:
                                    score_m = st["bl"] * 1.5 + st["avg"] + (st["wlo"] - 50.0) * 0.18 + min(st["pf"], 5.0) * 0.6
                                    mined_rules.append((score_m, f"P1(涨<={int(g_max)}/套<={int(ov_m)}/{rd_mode[:7]}/{extra_nm[:8]}/{gate_nm}/{ex_nm})", st))

    # 穷举 P2 候选规则网格
    for gap_m in (0.8, 1.0, 1.5):
        for rd_m in (1.5, 3.0):
            for wd_nm, wds in [("周二~五", (2, 3, 4, 5)), ("周三~五", (3, 4, 5)), ("周四五", (4, 5))]:
                for extra_nm, extra_fn in [
                    ("剔[攻]+带[底]", lambda e: (not bool(e[5] & 8)) and bool(e[5] & 4)),
                    ("剔[攻]+换<=6%", lambda e: (not bool(e[5] & 8)) and e[9] <= 6.0),
                    ("剔[攻]+无冤魂+情绪闸", lambda e: (not bool(e[5] & 8)) and (not bool(e[5] & 32)) and mkt_info.get(e[2], {}).get("dt", 0) < 15),
                ]:
                    sub = [
                        e for e in by_pk["P2"]
                        if (e[5] & 2) and (e[5] & 128) and (e[15] >= gap_m) and (e[11] <= 50.0) and (e[12] <= 70.0)
                        and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > rd_m) and (e[4] in wds)
                        and (-3.5 <= e[6] <= 0.0) and extra_fn(e)
                    ]
                    if len(sub) >= 100:
                        st = calc_ev_stats(sub, ret_sw5)
                        if st["bl"] > 0.8 and st["pos_y"] >= 5 and st["wlo"] >= 62.0:
                            score_m = st["bl"] * 1.5 + st["avg"] + (st["wlo"] - 50.0) * 0.18 + min(st["pf"], 5.0) * 0.6
                            mined_rules.append((score_m, f"P2(跳>={gap_m}/压>{rd_m}/{wd_nm}/{extra_nm})", st))

    # 穷举 P3 / P4 / P5_TU 候选规则
    for scr_nm, scr_fn in [("锁仓SCR<=18", lambda e: e[13] <= 18.0), ("全SCR", lambda e: True)]:
        for rd_m in (1.5, 3.0):
            sub3 = [
                e for e in by_pk["P3"]
                if (e[5] & 2) and (e[11] <= 55.0) and (e[7] <= 25.0) and (e[8] <= 10.0) and (e[10] > rd_m)
                and scr_fn(e) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0) and bool(e[5] & 4)
                and mkt_info.get(e[2], {}).get("dt", 0) < 15
            ]
            if len(sub3) >= 100:
                st3 = calc_ev_stats(sub3, ret_sw5)
                if st3["bl"] > 0.4 and st3["pos_y"] >= 5:
                    score_m = st3["bl"] * 1.5 + st3["avg"] + (st3["wlo"] - 50.0) * 0.18 + min(st3["pf"], 5.0) * 0.6
                    mined_rules.append((score_m, f"P3钻石(压>{rd_m}/{scr_nm}/带[底]/情绪闸)", st3))

    sub5 = [
        e for e in by_pk["P5_TU"]
        if (e[5] & 2) and (e[10] > 1.5) and (0.0 <= e[6] <= 2.0) and (not bool(e[5] & 32))
        and bool(e[5] & 16) and mkt_info.get(e[2], {}).get("dt", 0) < 15
    ]
    if len(sub5) >= 80:
        st5 = calc_ev_stats(sub5, ret_sw5)
        score_m = st5["bl"] * 1.5 + st5["avg"] + (st5["wlo"] - 50.0) * 0.18 + min(st5["pf"], 5.0) * 0.6
        mined_rules.append((score_m, "P5新线·真突破[突](微红0~+2%/周线顺/情绪闸)", st5))

    mined_rules.sort(key=lambda x: x[0], reverse=True)
    seen_sigs = set()
    shown = 0
    for _, r_lbl, r_st in mined_rules:
        sig_id = (r_lbl[:4], r_st["n"], r_st["avg"])
        if sig_id in seen_sigs:
            continue
        seen_sigs.add(sig_id)
        lines.append(_fmt_ev_row(r_lbl[:38], r_st))
        shown += 1
        if shown >= 22:
            break

    # ==================== 模块 6：真实小账户 2仓 / 3仓 T+1 锁槽复利终极对决 ====================
    lines.append("\n⚔️ 【模块 6 · 真实小账户 T+1 锁槽无杠杆复利对决：现行 V41.1 四线基线 vs V42.2 新因子升级体系（1x真实摩擦 vs 2x魔鬼摩擦）】")

    def _to_port_trades(evs, prio_lvl, use_sw5=True, use_r0_v2=False, use_2x=False):
        out_t = []
        for e in evs:
            ex = e[23]
            if use_sw5:
                rp = ex[4] if use_2x else ex[3]
                xd = ex[5]
            else:
                rp = ex[1] if use_2x else ex[0]
                xd = ex[2]
            r0_s = e[22] if use_r0_v2 else e[21]
            out_t.append((e[3], xd, rp, (prio_lvl, r0_s), e[1]))
        return out_t

    # 现行 V41.1 实战路由（P1走E4>P2极品走SW5>P3补位走SW5>P4观察）
    std_p2_elite = [e for e in std_p2 if (e[4] in (4, 5)) and (e[9] <= 6.0)]
    base_1x = (
        _to_port_trades(std_p1, 4, use_sw5=False, use_r0_v2=False, use_2x=False)
        + _to_port_trades(std_p2_elite, 3, use_sw5=True, use_r0_v2=False, use_2x=False)
        + _to_port_trades(std_p3, 2, use_sw5=True, use_r0_v2=False, use_2x=False)
    )
    base_2x = (
        _to_port_trades(std_p1, 4, use_sw5=False, use_r0_v2=False, use_2x=True)
        + _to_port_trades(std_p2_elite, 3, use_sw5=True, use_r0_v2=False, use_2x=True)
        + _to_port_trades(std_p3, 2, use_sw5=True, use_r0_v2=False, use_2x=True)
    )

    # 升级版 V42.2 候选体系（接通情绪总闸 + R0_V2排序 + P1剔冤魂顶&尴尬压&前抢 + P2放宽距压>1.5%&剔[攻]&[底]优先 + P3放宽距压>1.5%）
    def _gate_ok(e):
        m = mkt_info.get(e[2], {})
        return (m.get("dt", 0) < 15) and (m.get("ma20_r", 50.0) >= 25.0) and (m.get("pzt_cl", 1.0) >= -0.5)

    v42_p1 = [
        e for e in by_pk["P1"]
        if (e[5] & 2) and (-4.5 <= e[6] <= -1.0) and (e[7] <= 25.0) and (e[8] <= 15.0) and (3.0 <= e[9] <= 10.0)
        and ((e[10] > 5.0) or (e[10] <= 1.5)) and (not bool(e[5] & 256)) and (not bool(e[5] & 32))
        and (e[17] < 4.5) and (e[18] <= 3) and _gate_ok(e)
    ]
    v42_p2 = [
        e for e in by_pk["P2"]
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0)
        and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (e[4] in (2, 3, 4, 5))
        and (-3.5 <= e[6] <= 0.0) and (not bool(e[5] & 8)) and (not bool(e[5] & 32))
        and ((e[4] in (4, 5) and e[9] <= 6.0) or bool(e[5] & 4)) and _gate_ok(e)
    ]
    v42_p3 = [
        e for e in by_pk["P3"]
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[8] <= 10.0) and (e[10] > 1.5)
        and (e[13] <= 20.0) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0) and bool(e[5] & 4) and _gate_ok(e)
    ]

    up_1x = (
        _to_port_trades(v42_p1, 4, use_sw5=True, use_r0_v2=True, use_2x=False)
        + _to_port_trades(v42_p2, 3, use_sw5=True, use_r0_v2=True, use_2x=False)
        + _to_port_trades(v42_p3, 2, use_sw5=True, use_r0_v2=True, use_2x=False)
    )
    up_2x = (
        _to_port_trades(v42_p1, 4, use_sw5=True, use_r0_v2=True, use_2x=True)
        + _to_port_trades(v42_p2, 3, use_sw5=True, use_r0_v2=True, use_2x=True)
        + _to_port_trades(v42_p3, 2, use_sw5=True, use_r0_v2=True, use_2x=True)
    )

    for p_nm, tr_1x, tr_2x in [
        ("现行 V41.1 主战路由 (P1快刀+P2极品+P3补位 · 旧R0无总闸)", base_1x, base_2x),
        ("新挖 V42.2 提纯路由 (情绪总闸+新R0_V2+底基因+放宽P2压+排冤魂顶)", up_1x, up_2x),
    ]:
        p3_1 = sim_locked_portfolio(tr_1x, slots=3)
        p2_1 = sim_locked_portfolio(tr_1x, slots=2)
        p3_2 = sim_locked_portfolio(tr_2x, slots=3)
        lines.append(
            f"• {p_nm}\n"
            f"   ├─ 3仓锁槽(1x摩擦): 成交{p3_1['exec_n']:>4}笔 | 实胜{p3_1['win']:>4.1f}% | 6年总复利 {p3_1['tot']:>+7.1f}% (年化{p3_1['ann']:>+5.1f}% · 最大回撤{p3_1['dd']:>+5.1f}% · 卡玛{p3_1['calmar']:>5.2f} · {p3_1['pos_y']}正)\n"
            f"   ├─ 2仓集中(1x摩擦): 成交{p2_1['exec_n']:>4}笔 | 实胜{p2_1['win']:>4.1f}% | 6年总复利 {p2_1['tot']:>+7.1f}% (年化{p2_1['ann']:>+5.1f}% · 最大回撤{p2_1['dd']:>+5.1f}% · 卡玛{p2_1['calmar']:>5.2f} · {p2_1['pos_y']}正)\n"
            f"   ├─ 3仓魔鬼(2x摩擦): 6年总复利 {p3_2['tot']:>+7.1f}% (最大回撤{p3_2['dd']:>+5.1f}% · {p3_2['pos_y']}正)\n"
            f"   └─ 3仓分年明细：{p3_1['yr_s']}"
        )

    lines.append("\n" + "=" * W)
    lines.append(f"✅ 【分段穷举第二战 Stage-2】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！请发给 36人委员会做最终全栈定案升级！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE2_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_txt = (
        f"## 📊 {VERSION_TAG} · 36人委员会分段穷举第二战摘要\n"
        f"- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`\n"
        f"- 生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 分片：{len(cand_files)} 片 | 全主板：{total_stocks} 只 | 日K：{total_bars:,} 根\n"
        f"- 涵盖：四线星期与开盘带精细解剖 + 全主板6年每日真实情绪总闸接通 + 10大漏掉的新因子穷举 + 新旧R0排序对决 + 自动掘金榜Top20 + 2仓/3仓锁槽复利终极对决\n"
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
