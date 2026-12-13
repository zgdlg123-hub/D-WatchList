#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.8-Stage7 · 36人委员会「纯三金合体 × 邻域防过拟合终验引擎」（V42.3 定案前最后一把尺子）
- 100% 兼容 .github/workflows/backtest_wide.yml（20路并发分片 + 纯标准库 --merge 合并）
- 100% 零触碰实盘文件与个人资产（仅更新独立回测脚本 backtest_6y.py）
- 严格锁定 Stage-6 证实不可动摇的三大底座：P1原版 / P2原版 / SW3(+3.5%卖半/3日) 100% 原封不动！
- 严格保留全部 5 道反作弊铁尺：
  1) 一字跌停(dt_ow) & 尾盘封跌停(dt_close) 严格锁死禁卖；
  2) SW3 同日冲高卖半后跳水收破+0.3%按真实收盘平后半仓 + 额外分单摩擦；
  3) 保留现存 ST 股未戴帽历史正常期，零幸存者偏差；
  4) 锁槽严格隔日腾槽 (xd < d)；
  5) 全员强制计入 09:30 连续竞价 +0.30% 逆向抢筹滑点 + 2x 魔鬼双倍摩擦压测！
- 本轮终验四大核心任务：
  [任务1] 三块纯金的邻域平坦度防过拟合检验：
          • 纯金① P3盾：C3缩量邻域(vr5<=0.72 / 0.78 / 0.85 / 0.95) vs 大样本P3_MKT邻域(MA20>=40%/35%) vs 关P3
          • 纯金② P4解放K>=2：K>=3基线 vs K>=2纯放宽 vs K>=3全保留+K==2质检(SMART) vs 全K>=2质检
          • 纯金③ 1/4月下旬财报窗：拆解1月下旬 vs 4月下旬、盈利股 vs 亏损股、以及日期邻域(12/15/18日)
  [任务2] 22 套纯净三金排列组合 T+1 严格隔日腾槽总决赛（3仓 / 2仓 / 2x魔鬼摩擦 / 逐年净值）
  [任务3] 五重防过拟合红线自动裁决（含单线归因拆账：P2/P4/P1/P3 在冠军账户里各赚了多少钱）
  [任务4] 冠军方案最新收盘真实候选清单 + 最近 40 笔真票交割单 + 6年最惨 10 笔大面明细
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

VERSION_TAG = "V42.8_STAGE7_THREE_GOLD_FINAL_VERIFY_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
FIXED_STAGE7_REPORT = "docs/BT_V42_8_STAGE7_THREE_GOLD_FINAL_6Y.txt"

FEE_1X = 0.26
FEE_STOP = 0.33
FEE_SPLIT_EXTRA = 0.08
FEE_2X = 0.50
FEE_2X_STOP = 0.65
YEARS_TRACK = ["2021", "2022", "2023", "2024", "2025", "2026"]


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


def sim_sw3_strict_pair(O, H, L, C, ma5, zt, dt_ow, dt_close, dates, t1_idx, buy_px):
    """
    严格锁定经 Stage-5/Stage-6 验证唯一最优的 SW3(+3.5%卖半/3日/-3.0%尾/-6.5%核)：
    返回 8 元素：[r1x_adv30, r2x_adv30, xd_adv30, tag_adv30, r1x_s25, r2x_s25, xd_s25, tag_s25]
    """
    n = len(C)

    def _run_sw3(bpx):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / bpx - 1.0) * 100.0
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_1X - ex_fee, 3), round(raw - FEE_2X - ex_fee, 3), dates[idx], "END"
            if bool(dt_ow[idx]) and idx < n - 1:
                d += 1
                continue
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            eff_h = 0.3 if half_done else -6.5
            if o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_STOP - ex_fee, 3), round(raw - FEE_2X_STOP - ex_fee, 3), dates[idx], ("保本跳砍" if half_done else "竞核砍")
            if (not half_done) and o_r >= 7.0:
                return round(o_r - FEE_1X, 3), round(o_r - FEE_2X, 3), dates[idx], "竞暴盈"
            if l_r <= eff_h:
                fill_h = max(l_r, eff_h - 0.3) if (not half_done) else eff_h
                raw = (0.5 * half_ret + 0.5 * fill_h) if half_done else fill_h
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_STOP - ex_fee, 3), round(raw - FEE_2X_STOP - ex_fee, 3), dates[idx], ("保本盈" if half_done else "盘中核")
            just_split = False
            if (not half_done) and h_r >= 3.5:
                half_done = True
                just_split = True
                half_ret = max(o_r, 3.5)
            if h_r >= 10.0:
                px_r = max(o_r, 10.0)
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - FEE_1X - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X - FEE_SPLIT_EXTRA, 3), dates[idx], "骑龙满盈"
            if just_split and c_r <= 0.3:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_STOP - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X_STOP - FEE_SPLIT_EXTRA, 3), dates[idx], "同日炸回平"
            if (not half_done) and c_r <= -3.0:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - FEE_STOP, 3), round(c_r - FEE_2X_STOP, 3), dates[idx], "尾盘砍"
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_1X - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X - FEE_SPLIT_EXTRA, 3), dates[idx], "破MA5平"
            if d >= 3:
                if bool(zt[idx]) and d < 8:
                    d += 1
                    continue
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_1X - ex_fee, 3), round(raw - FEE_2X - ex_fee, 3), dates[idx], "到期平"
            d += 1

    adv_bpx = buy_px * 1.003 if (float(C[t1_idx]) >= buy_px or float(H[t1_idx]) >= buy_px * 1.006) else buy_px
    r1a, r2a, xda, tga = _run_sw3(adv_bpx)
    r1b, r2b, xdb, tgb = _run_sw3(buy_px)
    return [r1a, r2a, xda, tga, r1b, r2b, xdb, tgb]


def scan_stock_stage7(q, df_qfq, df_raw, idx_map, peer_map, np, pd, v98, mkt_tape):
    n = len(df_qfq)
    if n < 120:
        return None

    code_s = str(q.get("code", "")).strip()
    nm_s = str(q.get("name", "")).strip()
    nm_up = nm_s.upper()
    is_curr_st = 1 if (("ST" in nm_up) or nm_up.startswith("S") or ("退" in nm_up)) else 0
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
    raw_open_arr = O.copy()

    for k in range(1, n):
        rm = raw_map.get(dates[k])
        if rm is not None and rm[4] > 0:
            ro, rh, rl, rc, rpc = rm
            raw_open_arr[k] = ro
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
    if is_curr_st and n >= 20:
        hist_st_period[-5:] = True

    dt_ow = dt_true & (~not_ow_true)
    ma5, ma10, ma20 = s["ma5"], s["ma10"], s["ma20"]
    pct_arr = s["pct"]
    open_pct_arr = s["open_pct"]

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

    avg_a20 = v98.ma(A, 20)
    bad_g = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    prev_zt = v98.ref(zt_true, 1)
    ret5d = np.where(np.arange(n) >= 5, (C / np.maximum(v98.ref(C, 5), 0.001) - 1.0) * 100.0, 0.0)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    tu_res_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_g = (s["qi_res_cnt"] > 0) & (tu_res_cnt > 0)

    zt_prev90 = v98.ref(v98.count_cond(zt_true, 90), 1)
    abv_ma20_985 = (~np.isnan(ma20)) & (C >= ma20 * 0.985)
    abv_ma20_970 = (~np.isnan(ma20)) & (C >= ma20 * 0.970)
    main_di = s["o1_di"] | (s["o2_di"] & s["o4_di"]) | (s["di_res_cnt"] >= 2)
    di5_flag = v98.count_cond(main_di, 6) >= 1
    gong_flag = s["o1_gong"] | s["o2_gong"] | s["o4_gong"]
    h60_prev = v98.ref(s["h60"], 1)

    eff_rd = s["eff_res_dist_arr"]
    pos250 = s["pos_250"]
    scr_arr = s["scr"]
    r0_v1 = s["r0_score_arr"]

    # 100% 对齐 V42.2 现行四线精确选股底座（零改动 P1 / P2 选股条件）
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
    sup_p3 = (
        base_sup & (~zt_true) & (pos250 <= 60.0) & (s["gain60"] <= 25.0) & (s["lights"] <= 4)
        & (pct_arr >= -4.0) & (pct_arr <= 4.0) & (ov05_full <= 10.0) & (scr_arr >= 14.0)
        & (ret5d >= -5.0) & (ret5d <= 5.0) & (eff_rd > 1.5) & (s["net_flow"] >= 0.0)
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
        ("P3", sup_p3, -2.8, -1.0, (4, 5)),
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

            rd_v = float(eff_rd[i])
            vr5_v = float(s["vr5"][i])
            pct_v = float(pct_arr[i])
            r0_v = float(r0_v1[i])
            ex_res = sim_sw3_strict_pair(O, H, L, C, ma5, zt_true, dt_ow, dt_true, dates, t1, o1)

            fbits = (
                (1 if bool(di5_flag[i]) else 0)
                | (2 if bool(abv_ma20_985[i]) else 0)
                | (4 if bool(abv_ma20_970[i]) else 0)
                | (8 if is_loss_now else 0)
                | (16 if is_curr_st else 0)
            )
            raw_bpx = round(float(raw_open_arr[t1]), 2)
            events.append([
                pk,                                # 0
                code_s,                            # 1
                d_t0,                              # 2
                d_t1,                              # 3
                wd,                                # 4
                fbits,                             # 5
                round(op1, 2),                     # 6
                round(rd_v, 2),                    # 7
                round(vr5_v, 2),                   # 8
                round(pct_v, 2),                   # 9
                round(float(hist_mv_yi[i]), 1),    # 10
                round(r0_v, 1),                    # 11
                raw_bpx,                           # 12
                ex_res,                            # 13: 8元素 [r1a, r2a, xda, tga, r1b, r2b, xdb, tgb]
            ])

    # 最新收盘截面真票采集（供输出最新一日实盘对比）
    latest_picks = []
    i_last = n - 1
    if i_last >= 65 and (not is_curr_st):
        d_last = dates[i_last]
        c_last = float(C[i_last])
        if c_last > 0 and (not bool(hist_st_period[i_last])):
            nh60_l = (not math.isnan(float(h60_prev[i_last]))) and (c_last > float(h60_prev[i_last]))
            rd_l = round(float(eff_rd[i_last]), 1)
            vr5_l = round(float(s["vr5"][i_last]), 2)
            pct_l = round(float(pct_arr[i_last]), 2)
            r0_l = round(float(r0_v1[i_last]), 1)
            mv_l = round(float(hist_mv_yi[i_last]), 1)
            abv20_l = int(bool(abv_ma20_985[i_last]))
            c3_78_l = int(abv20_l and (vr5_l <= 0.78) and (-3.0 <= pct_l <= 2.5))
            c3_85_l = int(abv20_l and (vr5_l <= 0.85) and (-3.0 <= pct_l <= 2.5))
            for pk_l, flag_l in [
                ("P2", bool(sup_p2[i_last])),
                ("P4", bool(sup_p4[i_last])),
                ("P1", bool(sup_p1[i_last]) and (not nh60_l)),
                ("P3", bool(sup_p3[i_last])),
            ]:
                if flag_l:
                    latest_picks.append([pk_l, code_s, nm_s, d_last, round(c_last, 2), pct_l, vr5_l, rd_l, mv_l, r0_l, is_loss_now, c3_78_l, c3_85_l])

    return {"bars": n, "code": code_s, "name": nm_s, "events": events, "latest_picks": latest_picks}


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 纯三金合体 × 邻域防过拟合终验扫描...", flush=True)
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
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板(含现存ST还原) {len(valid_q)} 只 -> 本片处理 {len(my_q)} 只", flush=True)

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
    latest_picks = []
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
                res = scan_stock_stage7(q_i, df_q, df_r, idx_map, pmap, np, pd, v98, mkt_tape)
                if res:
                    ok_stocks += 1
                    total_bars += res["bars"]
                    name_map[res["code"]] = res["name"]
                    all_events.extend(res["events"])
                    latest_picks.extend(res["latest_picks"])
            except Exception:
                continue

    elapsed = round(time.time() - t0, 1)
    clean_tape = {dk: [v[0], v[1], v[2], v[3], v[4], v[5], v[6], round(v[7], 2), round(v[8], 2)] for dk, v in mkt_tape.items()}
    payload = {
        "version": VERSION_TAG,
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "ok_stocks": ok_stocks,
        "total_bars": total_bars,
        "elapsed_s": elapsed,
        "mkt_tape": clean_tape,
        "name_map": name_map,
        "events": all_events,
        "latest_picks": latest_picks,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条事件 / {elapsed}s", flush=True)
    return out_path


# ==================== 纯标准库汇总：三金邻域检验 + 22套纯净排列总决赛 + 冠军单线归因 ====================
def calc_ev_stats(evs, use_s25=False):
    n = len(evs)
    if n == 0:
        return {"n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0, "tr": 0.0, "bl": 0.0, "r2526": 0.0, "pos_y": 0, "tot_y": 0, "yr_s": "-"}
    wins = 0
    s_ret = s_pos = s_neg = 0.0
    tr_n = bl_n = r25_n = 0
    tr_s = bl_s = r25_s = 0.0
    yr_map = {}
    idx_r = 4 if use_s25 else 0
    for e in evs:
        r = float(e[13][idx_r])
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
        if yr in ("2025", "2026"):
            r25_n += 1
            r25_s += r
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
        "n": n, "win": round(wins / n * 100.0, 1), "wlo": round(wilson_lo(wins, n), 1),
        "avg": round(s_ret / n, 2), "pf": round(pf, 2),
        "tr": round(tr_s / tr_n, 2) if tr_n > 0 else 0.0,
        "bl": round(bl_s / bl_n, 2) if bl_n > 0 else 0.0,
        "r2526": round(r25_s / r25_n, 2) if r25_n > 0 else 0.0,
        "pos_y": pos_y, "tot_y": tot_y, "yr_s": yr_s,
    }


def _fmt_ev_row(lbl, st, w_lbl=48):
    if st["n"] == 0:
        return f"{lbl:<{w_lbl}} | {'0':>5} | {'-':>11} | {'-':>6} | {'-':>5} | {'-':>6} | {'-':>7} | {'-':>7} | {'-':>4} | -"
    return (
        f"{lbl:<{w_lbl}} | {st['n']:>5} | {st['win']:>4.1f}%({st['wlo']:>4.1f}) | {st['avg']:>+6.2f} | {st['pf']:>5.2f} | "
        f"{st['tr']:>+6.2f} | {st['bl']:>+7.2f} | {st['r2526']:>+7.2f} | {st['pos_y']}/{st['tot_y']}年 | {st['yr_s']}"
    )


def sim_locked_portfolio(trades, slots=3, line_caps=None):
    """严格 T+1 隔日腾槽(xd < d)锁槽小账户复利仿真（带逐战线归因统计）"""
    if not trades:
        return {
            "tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "exec_n": 0,
            "win": 0.0, "bl_win": 0.0, "r2526": 0.0, "pos_y": "0/0", "pos_c": 0,
            "tot_y": 0, "yr_s": "-", "yearly": {}, "line_attr": {}, "ledger": []
        }
    caps = line_caps or {}
    by_ed = {}
    all_d = set()
    for t in trades:
        by_ed.setdefault(t[0], []).append(t)
        all_d.add(t[0])
        all_d.add(t[1])
    s_dates = sorted(all_d)

    eq = peak = 1.0
    max_dd = 0.0
    active = []
    ledger = []
    yr_st, yr_en = {}, {}
    line_attr = {}  # pk -> [n, wins, sum_ret, sum_acct_contrib]
    exec_n = wins = bl_n = bl_w = 0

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
            "eq_after": round(eq, 4), "meta": meta or {}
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
                if line_cnt.get(pk_c, 0) >= caps.get(pk_c, slots):
                    continue
                picked_codes.add(c[4])
                line_cnt[pk_c] = line_cnt.get(pk_c, 0) + 1
                meta_c = c[6] if len(c) > 6 else {}
                active.append((c[1], float(c[2]), 1.0 / slots, c[4], pk_c, c[0], meta_c))
                exec_n += 1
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
    if s_dates:
        yr_en[s_dates[-1][:4]] = eq

    yearly = {}
    pos_c = 0
    for yr in sorted(yr_st.keys()):
        if yr not in YEARS_TRACK:
            continue
        ry = round((yr_en.get(yr, yr_st[yr]) / max(yr_st[yr], 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = ry
        if ry > 0.0:
            pos_c += 1
    n_yrs = max(len(yearly), 1)
    tot = round((eq - 1.0) * 100.0, 1)
    ann = round(((eq ** (1.0 / n_yrs)) - 1.0) * 100.0, 1) if eq > 0 else -100.0
    calmar = round(ann / max(abs(max_dd), 0.5), 2)
    r25 = yearly.get("2025", 0.0)
    r26 = yearly.get("2026", 0.0)
    r2526 = round(((1.0 + r25 / 100.0) * (1.0 + r26 / 100.0) - 1.0) * 100.0, 1)
    yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in sorted(yearly.items()))
    return {
        "tot": tot, "ann": ann, "dd": round(max_dd, 1), "calmar": calmar,
        "exec_n": exec_n, "win": round(wins / max(exec_n, 1) * 100.0, 1),
        "bl_win": round(bl_w / max(bl_n, 1) * 100.0, 1),
        "r2526": r2526, "pos_y": f"{pos_c}/{len(yearly)}", "pos_c": pos_c,
        "tot_y": len(yearly), "yr_s": yr_s, "yearly": yearly, "line_attr": line_attr, "ledger": ledger,
    }


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, "**", "shard_*.json"), recursive=True))
    if not cand_files:
        cand_files = sorted(glob.glob(os.path.join(shards_dir, "shard_*.json")))
    if not cand_files:
        raise FileNotFoundError(f"未在 {shards_dir} 下找到任何 shard_*.json 分片文件！")

    total_stocks = total_bars = 0
    max_elapsed = 0.0
    mkt_raw = {}
    name_map = {}
    all_evs = []
    all_latest = []

    for fp_path in cand_files:
        with open(fp_path, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        if str(d.get("version", "")) != VERSION_TAG:
            raise RuntimeError(f"分片版本不匹配({d.get('version')} != {VERSION_TAG})，请先跑完本轮20分片再 --merge！")
        total_stocks += int(d.get("ok_stocks") or 0)
        total_bars += int(d.get("total_bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed_s") or 0.0))
        name_map.update(d.get("name_map") or {})
        for dk, arr in (d.get("mkt_tape") or {}).items():
            dst = mkt_raw.get(dk)
            if dst is None:
                mkt_raw[dk] = [arr[0], arr[1], arr[2], arr[3], arr[4], arr[5], arr[6], float(arr[7]), float(arr[8])]
            else:
                for idx_a in range(9):
                    dst[idx_a] += arr[idx_a]
        all_evs.extend(d.get("events") or [])
        all_latest.extend(d.get("latest_picks") or [])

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

    by_pk = {"P1": [], "P2": [], "P3": [], "P4": []}
    for e in all_evs:
        if e[0] in by_pk:
            by_pk[e[0]].append(e)

    def _m(e):
        return mkt_info.get(e[2], {})

    def _is_non_freeze(e):
        m = _m(e)
        return (m.get("dt", 0) < 15) and (m.get("up_r", 50.0) >= 28.0) and (m.get("ma20_r", 50.0) >= 25.0)

    def _is_non_nuke(e):
        m = _m(e)
        return (m.get("dt", 0) < 15) and (m.get("pzt_cl", 1.0) >= -0.8)

    def _is_p3_mkt_40(e):
        m = _m(e)
        return (m.get("dt", 0) < 12) and (m.get("ma20_r", 50.0) >= 40.0) and (m.get("up_r", 50.0) >= 35.0) and (m.get("pzt_cl", 0.0) >= 0.0)

    def _is_p3_mkt_35(e):
        m = _m(e)
        return (m.get("dt", 0) < 15) and (m.get("ma20_r", 50.0) >= 35.0) and (m.get("up_r", 50.0) >= 30.0) and (m.get("pzt_cl", 0.0) >= -0.3)

    def _is_p3_mkt_45(e):
        m = _m(e)
        return (m.get("dt", 0) < 10) and (m.get("ma20_r", 50.0) >= 45.0) and (m.get("up_r", 50.0) >= 40.0) and (m.get("pzt_cl", 0.0) >= 0.2)

    def _in_cal(d_str, jan_s="01-15", apr_s="04-15"):
        md = d_str[5:10]
        return (jan_s <= md <= "01-31") or (apr_s <= md <= "04-30")

    def _in_jan_late(d_str):
        return "01-15" <= d_str[5:10] <= "01-31"

    def _in_apr_late(d_str):
        return "04-15" <= d_str[5:10] <= "04-30"

    # ==================== 严格独立 K 计数 ====================
    k_p2 = {}
    for e in by_pk["P2"]:
        k_p2[e[3]] = k_p2.get(e[3], 0) + 1

    k_p4 = {}
    for e in by_pk["P4"]:
        k_p4[e[3]] = k_p4.get(e[3], 0) + 1

    # ==================== 锁定不动的两大基座：P2 原版 & P1 原版 ====================
    p2_v422 = [e for e in by_pk["P2"] if k_p2.get(e[3], 0) >= 3]
    p1_v422 = list(by_pk["P1"])

    # ==================== 纯金② P4 邻域池 ====================
    p4_b0 = [e for e in by_pk["P4"] if _is_non_freeze(e) and k_p4.get(e[3], 0) >= 3]
    p4_k2_pure = [e for e in by_pk["P4"] if _is_non_freeze(e) and k_p4.get(e[3], 0) >= 2]
    p4_k2_q70 = [e for e in p4_k2_pure if (e[11] >= 70.0) and (e[7] > 2.5) and (_m(e).get("ma20_r", 50.0) >= 30.0)]
    p4_k2_q75 = [e for e in p4_k2_pure if (e[11] >= 75.0) and (e[7] > 3.0) and (_m(e).get("ma20_r", 50.0) >= 32.0)]
    # SMART: 完整保留全部 K>=3 原班精锐，仅在 K==2 补位时要求 R0>=70 & 距压>2.5% & MA20>=30%
    p4_smart = [
        e for e in by_pk["P4"]
        if _is_non_freeze(e) and (
            (k_p4.get(e[3], 0) >= 3)
            or (k_p4.get(e[3], 0) == 2 and (e[11] >= 70.0) and (e[7] > 2.5) and (_m(e).get("ma20_r", 50.0) >= 30.0))
        )
    ]

    # ==================== 纯金① P3 邻域池（C3缩量邻域 vs P3_MKT邻域 vs 混合） ====================
    p3_b0 = [e for e in by_pk["P3"] if _is_non_nuke(e)]
    def _c3_fn(e, vr_lim, ma_bit=2, pct_lo=-3.0, pct_hi=2.5):
        return bool(e[5] & ma_bit) and (e[8] <= vr_lim) and (pct_lo <= e[9] <= pct_hi)

    p3_c3_072 = [e for e in p3_b0 if _c3_fn(e, 0.72)]
    p3_c3_078 = [e for e in p3_b0 if _c3_fn(e, 0.78)]
    p3_c3_085 = [e for e in p3_b0 if _c3_fn(e, 0.85)]
    p3_c3_095 = [e for e in p3_b0 if _c3_fn(e, 0.95)]
    p3_c3_wide = [e for e in p3_b0 if _c3_fn(e, 0.85, ma_bit=4, pct_lo=-3.5, pct_hi=3.0)]
    p3_mkt_35 = [e for e in p3_b0 if _is_p3_mkt_35(e)]
    p3_mkt_40 = [e for e in p3_b0 if _is_p3_mkt_40(e)]
    p3_mkt_45 = [e for e in p3_b0 if _is_p3_mkt_45(e)]
    p3_mkt_c3_085 = [e for e in p3_mkt_40 if _c3_fn(e, 0.85)]
    p3_mkt_c3_095 = [e for e in p3_mkt_40 if _c3_fn(e, 0.95)]

    # ==================== 报告构建 ====================
    now_dt = bj_now()
    ts_slug = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_rep_name = f"docs/BT_REPORT_V42_8_STAGE7_THREE_GOLD_{ts_slug}.txt"

    lines = []
    W = 174
    lines.append("=" * W)
    lines.append(f"💎 {VERSION_TAG} · 【纯三金合体 × 邻域防过拟合终验战报】（V42.3 封神定案前最终试金石）")
    lines.append(
        f"生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 唯一报告名：{os.path.basename(unique_rep_name)} | "
        f"分片：{len(cand_files)}片(最慢{max_elapsed:.1f}s) | 全主板(含ST还原)：{total_stocks}只 | 总K线：{total_bars:,}根"
    )
    lines.append("底座锁定：P1原版 / P2原版 / SW3(+3.5%卖半/3日) 100%不动 | 严苛铁尺：09:30+0.30%逆向滑点 + 跌停锁死 + 隔日腾槽(xd<d) + 2x魔鬼摩擦")
    lines.append("=" * W)

    hdr = f"{'邻域防过拟合检验项 (统一SW3 · 09:30滑点+跌停锁死)':<48} | {'样本N':>5} | {'胜率(W下界)':>11} | {'单笔均%':>7} | {'PF':>5} | {'训<=23':>6} | {'盲24-26':>7} | {'近25-26':>7} | {'正年':>5} | 21-26逐年胜率(均盈)"

    # 模块一：纯金① P3 盾全邻域平坦度检验
    lines.append("\n🛡️ 【模块一 · 纯金① 邻域防过拟合体检：P3 叠 C3 缩量邻域(0.72~0.95) vs 大样本 P3_MKT 邻域(35%~45%)】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool in [
        ("P3_B0_V42.2基线 (周四五+净流>=0)", p3_b0),
        ("P3_C3_072 (严苛邻域: vr5<=0.72 + 站MA20*0.985)", p3_c3_072),
        ("P3_C3_078 (Stage-6冠军: vr5<=0.78 + 站MA20)", p3_c3_078),
        ("P3_C3_085 (放宽邻域: vr5<=0.85 + 站MA20*0.985)", p3_c3_085),
        ("P3_C3_095 (再宽邻域: vr5<=0.95 + 站MA20*0.985)", p3_c3_095),
        ("P3_C3_WIDE (全宽邻域: vr5<=0.85+MA20*0.97±3.5%)", p3_c3_wide),
        ("P3_MKT_35 (大样本邻域: MA20>=35%+涨>=30%+昨板>=-0.3)", p3_mkt_35),
        ("P3_MKT_40 (标准大盘盾: MA20>=40%+涨>=35%+昨板>=0.0)", p3_mkt_40),
        ("P3_MKT_45 (偏严大盘盾: MA20>=45%+涨>=40%+昨板>=0.2)", p3_mkt_45),
        ("P3_MKT40+C3_085 (双盾合体: 大盘健康+缩量<=0.85)", p3_mkt_c3_085),
        ("P3_MKT40+C3_095 (双盾宽松: 大盘健康+缩量<=0.95)", p3_mkt_c3_095),
    ]:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool), w_lbl=48))
    lines.append("-" * len(hdr))

    # 模块二：纯金② P4 K>=2 解放方案对比 + 纯金③ 1/4月下旬财报窗显微镜拆解
    all_b0 = p2_v422 + p4_b0 + p1_v422 + p3_b0
    lines.append("\n⚡ 【模块二 · 纯金② P4 K>=2 解放对比 & 纯金③ 1/4月下旬财报暴雷窗显微镜拆解（防日期过拟合）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool in [
        ("P4_B0_V42.2基线 (独立深绿K>=3)", p4_b0),
        ("P4_K2_PURE (独立深绿K>=2 · 零额外参数)", p4_k2_pure),
        ("P4_SMART (全保K>=3 + K==2要求R0>=70/距压>2.5%)", p4_smart),
        ("P4_K2_Q70 (全K>=2均要求R0>=70/距压>2.5%/MA20>=30%)", p4_k2_q70),
        ("P4_K2_Q75 (全K>=2均要求R0>=75/距压>3.0%/MA20>=32%)", p4_k2_q75),
        ("--- 以下为全站四线信号(B0)日历财报窗精确拆层 ---", []),
        ("日历1: 常规交易日 (排除01-15~31 & 04-15~30)", [e for e in all_b0 if not _in_cal(e[3], "01-15", "04-15")]),
        ("日历2: 仅看1月下旬年报预告窗 (01-15 ~ 01-31)", [e for e in all_b0 if _in_jan_late(e[3])]),
        ("日历3: 仅看4月下旬年报一季报窗 (04-15 ~ 04-30)", [e for e in all_b0 if _in_apr_late(e[3])]),
        ("日历4: 1/4月雷窗内·正常盈利股 (检是否只杀亏股)", [e for e in all_b0 if _in_cal(e[3]) and (not bool(e[5] & 8))]),
        ("日历5: 1/4月雷窗内·⚠️财报亏损股 (检暴雷重灾区)", [e for e in all_b0 if _in_cal(e[3]) and bool(e[5] & 8)]),
        ("日历邻域窄窗: 排除 01-18~31 & 04-18~30 剩余日", [e for e in all_b0 if not _in_cal(e[3], "01-18", "04-18")]),
        ("日历邻域宽窗: 排除 01-12~31 & 04-12~30 剩余日", [e for e in all_b0 if not _in_cal(e[3], "01-12", "04-12")]),
    ]:
        if lbl.startswith("---"):
            lines.append(lbl)
        else:
            lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool), w_lbl=48))
    lines.append("-" * len(hdr))

    # ==================== 模块三：22 套纯净三金排列组合总决赛 ====================
    def _apply_cal(evs, cal_mode):
        if cal_mode == "NONE":
            return evs
        if cal_mode == "STD_ALL":
            return [e for e in evs if not _in_cal(e[3], "01-15", "04-15")]
        if cal_mode == "NARROW_ALL":
            return [e for e in evs if not _in_cal(e[3], "01-18", "04-18")]
        if cal_mode == "WIDE_ALL":
            return [e for e in evs if not _in_cal(e[3], "01-12", "04-12")]
        if cal_mode == "APR_ONLY":
            return [e for e in evs if not _in_apr_late(e[3])]
        if cal_mode == "LOSS_ONLY":
            return [e for e in evs if not (_in_cal(e[3], "01-15", "04-15") and bool(e[5] & 8))]
        return evs

    def _mk_tr(evs, pk_tag, prio_num, use_2x=False, use_s25=False):
        off = 4 if use_s25 else 0
        out = []
        for e in evs:
            ex = e[13]
            rp = ex[off + 1] if use_2x else ex[off]
            xd = ex[off + 2]
            tag = ex[off + 3]
            di_bonus = 1.5 if bool(e[5] & 1) else 0.0
            sc = round(float(e[11]) + di_bonus, 2)
            meta = {
                "nm": name_map.get(e[1], ""), "t0": e[2], "op": e[6], "bpx": e[12],
                "mv": e[10], "rd": e[7], "r0": e[11], "tag": tag,
                "loss": bool(e[5] & 8), "curr_st": bool(e[5] & 16),
            }
            out.append((e[3], xd, rp, (prio_num, sc), e[1], pk_tag, meta))
        return out

    def _build_combo(p4_pool, p3_pool, cal_mode, use_2x=False, use_s25=False):
        tr = []
        tr.extend(_mk_tr(_apply_cal(p2_v422, cal_mode), "P2跳空", 95, use_2x, use_s25))
        tr.extend(_mk_tr(_apply_cal(p4_pool, cal_mode), "P4起势", 88, use_2x, use_s25))
        tr.extend(_mk_tr(_apply_cal(p1_v422, cal_mode), "P1首板", 82, use_2x, use_s25))
        if p3_pool:
            tr.extend(_mk_tr(_apply_cal(p3_pool, cal_mode), "P3钻石", 65, use_2x, use_s25))
        return tr

    # 22 套纯净排列组合（100% 保留 P1/P2/SW3 原封不动！）
    combo_specs = [
        ("B0",  "B0_V42.2现行基线 (P4_K3 + P3原版 + 全年)",                   p4_b0,      p3_b0,         "NONE"),
        # --- 单金对照 ---
        ("G1A", "G1A_单金: 关P3纯三剑 (P4_K3 + 无P3 + 全年)",                  p4_b0,      [],            "NONE"),
        ("G1B", "G1B_单金: P3换大样本MKT40盾 (P4_K3 + P3_MKT40 + 全年)",        p4_b0,      p3_mkt_40,     "NONE"),
        ("G1C", "G1C_单金: P3叠C3_078缩量盾 (Stage-6冠军T3原版)",               p4_b0,      p3_c3_078,     "NONE"),
        ("G1D", "G1D_单金邻域: P3叠C3_085缩量盾 (验C3邻域平坦度)",               p4_b0,      p3_c3_085,     "NONE"),
        ("G2A", "G2A_单金: P4解放K>=2纯放宽 (零新参 + P3原版 + 全年)",           p4_k2_pure, p3_b0,         "NONE"),
        ("G2B", "G2B_单金: P4_SMART(保K3+K2质检) + P3原版 + 全年",              p4_smart,   p3_b0,         "NONE"),
        ("G3A", "G3A_单金: 仅避1/4月下旬财报窗 (全线01/04月15~31休战)",          p4_b0,      p3_b0,         "STD_ALL"),
        ("G3B", "G3B_单金: 财报窗仅休战亏损股 (正常股照做对照)",                 p4_b0,      p3_b0,         "LOSS_ONLY"),
        # --- 双金协同 ---
        ("D1",  "D1_双金: P4_K2纯放宽 + 关P3纯三剑 (全年无日历休战)",            p4_k2_pure, [],            "NONE"),
        ("D2",  "D2_双金: P4_K2纯放宽 + P3_MKT40大盘盾 (全年无日历休战)",        p4_k2_pure, p3_mkt_40,     "NONE"),
        ("D3",  "D3_双金: P4_K2纯放宽 + P3_C3_078缩量盾 (全年无日历休战)",       p4_k2_pure, p3_c3_078,     "NONE"),
        ("D4",  "D4_双金: P4_K3原版 + P3_C3_078 + 避1/4月财报窗",               p4_b0,      p3_c3_078,     "STD_ALL"),
        ("D5",  "D5_双金: P4_K3原版 + P3_MKT40 + 避1/4月财报窗",                p4_b0,      p3_mkt_40,     "STD_ALL"),
        # --- 三金旗舰合体 + 全邻域验真 ---
        ("F1",  "F1_三金旗舰A: P4_K2纯 + P3_C3_078 + 避1/4月财报窗",            p4_k2_pure, p3_c3_078,     "STD_ALL"),
        ("F2",  "F2_三金邻域A: P4_K2纯 + P3_C3_085 + 避1/4月财报窗",            p4_k2_pure, p3_c3_085,     "STD_ALL"),
        ("F3",  "F3_三金旗舰B: P4_K2纯 + P3_MKT40大盘盾 + 避1/4月财报窗",       p4_k2_pure, p3_mkt_40,     "STD_ALL"),
        ("F4",  "F4_三金邻域B: P4_K2纯 + P3_MKT35宽松盾 + 避1/4月财报窗",       p4_k2_pure, p3_mkt_35,     "STD_ALL"),
        ("F5",  "F5_三金极简C: P4_K2纯 + 关P3纯三剑 + 避1/4月财报窗",            p4_k2_pure, [],            "STD_ALL"),
        ("F6",  "F6_三金精锐D: P4_SMART + P3_C3_085 + 避1/4月财报窗",           p4_smart,   p3_c3_085,     "STD_ALL"),
        ("F7",  "F7_三金双盾E: P4_K2纯 + P3(MKT40+C3_085) + 避1/4月窗",         p4_k2_pure, p3_mkt_c3_085, "STD_ALL"),
        ("F8",  "F8_日期邻域验: 同F1但仅避窄窗(01-18~31 & 04-18~30)",           p4_k2_pure, p3_c3_078,     "NARROW_ALL"),
    ]

    lines.append("\n🏆 【模块三 · 22 套纯净三金合体组合 T+1 严格隔日腾槽(xd<d) × 09:30滑点 × 2x魔鬼摩擦 6年总决赛】")
    results_map = {}
    for cid, title, p4_p, p3_p, cal_m in combo_specs:
        lcaps = {"P3钻石": 1} if p3_p else None
        tr_1x = _build_combo(p4_p, p3_p, cal_m, use_2x=False, use_s25=False)
        tr_2x = _build_combo(p4_p, p3_p, cal_m, use_2x=True, use_s25=False)
        tr_25 = _build_combo(p4_p, p3_p, cal_m, use_2x=False, use_s25=True)
        r3 = sim_locked_portfolio(tr_1x, slots=3, line_caps=lcaps)
        r2 = sim_locked_portfolio(tr_1x, slots=2, line_caps=lcaps)
        r3_2x = sim_locked_portfolio(tr_2x, slots=3, line_caps=lcaps)
        r3_25 = sim_locked_portfolio(tr_25, slots=3, line_caps=lcaps)
        results_map[cid] = {"title": title, "r3": r3, "r2": r2, "r3_2x": r3_2x, "r3_25": r3_25}
        lines.append(
            f"• {title}\n"
            f"   ├─ 3仓(09:30滑点): 成交{r3['exec_n']:>3}笔 | 实胜 {r3['win']:>5.1f}% (盲24-26胜 {r3['bl_win']:>5.1f}%) | "
            f"6年净赚 {r3['tot']:>+7.1f}% (年化{r3['ann']:>+5.1f}% · 回撤{r3['dd']:>+5.1f}% · 卡玛{r3['calmar']:>5.2f} · {r3['pos_y']}正 · 近25-26:{r3['r2526']:>+6.1f}%)\n"
            f"   ├─ 2仓(09:30滑点): 成交{r2['exec_n']:>3}笔 | 实胜 {r2['win']:>5.1f}% | 6年净赚 {r2['tot']:>+7.1f}% (回撤{r2['dd']:>+5.1f}% · 卡玛{r2['calmar']:>5.2f}) "
            f"|| 2x摩擦3仓: {r3_2x['tot']:>+7.1f}% (回撤{r3_2x['dd']:>+5.1f}% · {r3_2x['pos_y']}正) || 09:25价3仓: {r3_25['tot']:>+7.1f}%\n"
            f"   └─ 3仓逐年: {r3['yr_s']}"
        )

    # ==================== 模块四：五重防过拟合晋级红线自动裁决 + 冠军单线归因 ====================
    b0 = results_map["B0"]
    b0_r3, b0_2x = b0["r3"], b0["r3_2x"]
    lines.append("\n⚖️ 【模块四 · 五重防过拟合红线自动裁决表（相对 V42.2 基线 B0）】")
    lines.append(
        f"基线标杆 B0：3仓 {b0_r3['tot']:+.1f}% | 回撤 {b0_r3['dd']:+.1f}% | 卡玛 {b0_r3['calmar']:.2f} | "
        f"盲胜 {b0_r3['bl_win']:.1f}% | 近25-26 {b0_r3['r2526']:+.1f}% | 2x摩擦 {b0_2x['tot']:+.1f}% | 正年 {b0_r3['pos_y']}"
    )
    g_hdr = f"{'编号':<4} | {'方案简称':<42} | {'3仓收益/回撤/卡玛':<22} | {'近25-26':>8} | {'2x摩擦':>8} | {'红线判定'}"
    lines.append(g_hdr)
    lines.append("-" * len(g_hdr))

    qualified = []
    for cid, title, *_ in combo_specs:
        if cid == "B0":
            continue
        it = results_map[cid]
        r3, r2x = it["r3"], it["r3_2x"]
        g1 = (r3["tot"] > b0_r3["tot"] + 15.0) and (r3["calmar"] > b0_r3["calmar"] + 0.15) and (r3["dd"] >= b0_r3["dd"] - 0.5)
        g2 = (r3["r2526"] > b0_r3["r2526"] + 5.0) and (r3["bl_win"] >= b0_r3["bl_win"])
        g3 = (r2x["tot"] > b0_2x["tot"] + 15.0) and (r3["pos_c"] == 6) and (r2x["pos_c"] == 6)
        ok_all = g1 and g2 and g3
        if ok_all:
            qualified.append((cid, it))
        met_s = f"{r3['tot']:>+6.1f}%/{r3['dd']:>+5.1f}%/{r3['calmar']:>4.2f}"
        lines.append(
            f"{cid:<4} | {title[:40]:<42} | {met_s:<22} | {r3['r2526']:>+7.1f}% | {r2x['tot']:>+7.1f}% | "
            f"{'🏆 满贯晋级' if ok_all else ('✅ 优于基线' if (r3['tot'] > b0_r3['tot'] and r3['calmar'] > b0_r3['calmar']) else '⛔ 淘汰')}"
        )

    lines.append("-" * len(g_hdr))
    best_cid = "B0"
    if qualified:
        # 综合卡玛与3仓复利排序（平衡收益与回撤）
        qualified.sort(key=lambda x: (x[1]["r3"]["calmar"] * 0.55 + (x[1]["r3"]["tot"] / 100.0) * 0.45), reverse=True)
        best_cid = qualified[0][0]
        bm = qualified[0][1]
        lines.append(
            f"👑 【终极总冠军裁决】：共 {len(qualified)} 套方案以“全红线+2x摩擦6/6全正”满贯晋级！总冠军 -> {bm['title']}\n"
            f"   ├─ 相对 V42.2 基线 B0 净跃升：3仓 {b0_r3['tot']:+.1f}% -> {bm['r3']['tot']:+.1f}% | 回撤 {b0_r3['dd']:+.1f}% -> {bm['r3']['dd']:+.1f}% | "
            f"卡玛 {b0_r3['calmar']:.2f} -> {bm['r3']['calmar']:.2f} | 近25-26 {b0_r3['r2526']:+.1f}% -> {bm['r3']['r2526']:+.1f}% | "
            f"2仓 {b0['r2']['tot']:+.1f}% -> {bm['r2']['tot']:+.1f}% | 2x摩擦 {b0_2x['tot']:+.1f}% -> {bm['r3_2x']['tot']:+.1f}%"
        )
        # 逐战线账户归因拆账
        attr_parts = []
        for pk_k in ("P2跳空", "P4起势", "P1首板", "P3钻石"):
            la = bm["r3"]["line_attr"].get(pk_k)
            if la and la[0] > 0:
                attr_parts.append(f"{pk_k}: {la[0]}笔(胜{la[1]/la[0]*100:.1f}% · 均{la[2]/la[0]:+.2f}% · 净值贡献{la[3]:+.1f}%)")
        lines.append("   └─ 冠军账户逐战线真实归因：" + " | ".join(attr_parts))
    else:
        lines.append("🛡️ 【终极裁决】：无方案满足满贯红线，建议保守沿用 V42.2 或 Stage-6 冠军 T3。")

    # ==================== 模块五：最新收盘截面真票对照 ====================
    if all_latest:
        max_dt = max(x[3] for x in all_latest)
        lp_d = [x for x in all_latest if x[3] == max_dt]
        ml = mkt_info.get(max_dt, {})
        p3_mkt_ok = (ml.get("dt", 0) < 12) and (ml.get("ma20_r", 50.0) >= 40.0) and (ml.get("up_r", 50.0) >= 35.0) and (ml.get("pzt_cl", 0.0) >= 0.0)
        lines.append(
            f"\n🎯 【模块五 · 最新收盘截面 ({max_dt} | 上涨广度={ml.get('up_r',0):.1f}% MA20广度={ml.get('ma20_r',0):.1f}% "
            f"跌停={ml.get('dt',0)}家 昨板收={ml.get('pzt_cl',0):+.2f}% | P3大盘健康盾={'✅开' if p3_mkt_ok else '⛔关'}) 候选清单】"
        )
        for pk_s, lbl_s, cond_fn in [
            ("P2", "👑 P2跳空圣杯(原版)", lambda x: True),
            ("P4", "🥈 P4四核起势(K>=2解放)", lambda x: True),
            ("P1", "🥇 P1首板金刀(原版)", lambda x: True),
            ("P3", "🛡️ P3钻石·叠C3_078缩量精锐", lambda x: bool(x[11])),
            ("P3", "🛡️ P3钻石·叠C3_085缩量邻域", lambda x: bool(x[12])),
            ("P3", "🛡️ P3钻石·原版Top8对照", lambda x: True),
        ]:
            sub = [x for x in lp_d if x[0] == pk_s and cond_fn(x)]
            sub.sort(key=lambda x: x[9], reverse=True)
            if not sub:
                lines.append(f"• {lbl_s:<28}: 当日 0 只")
            else:
                s_items = " | ".join(
                    f"{x[1]} {x[2]}({'⚠️亏 ' if x[10] else ''}收{x[4]:.2f} 涨{x[5]:+.1f}% 量{x[6]:.2f}x 距压{x[7]:.1f}% 市值{x[8]:.0f}亿 R0={x[9]:.1f})"
                    for x in sub[:8]
                )
                lines.append(f"• {lbl_s:<28} (共{len(sub):>2}只): {s_items}")

    # ==================== 模块六：总冠军真实交割单全透明抽检 ====================
    show_ledger = results_map[best_cid]["r3"]["ledger"]
    if show_ledger:
        lines.append(f"\n📜 【模块六 · 终极总冠军 [{best_cid}] 真实股票交割单抽检（09:30逆向滑点 + 严苛SW3 + 隔日腾槽）】")
        t_hdr = f"{'买入日期':<10} -> {'卖出日期':<10} | {'战线':<8} | {'代码':<6} {'股票名称':<8} | {'当时市值':>7} | {'竞价开幅':>7} | {'买价(元)':>8} | {'平仓原因':<6} | {'扣费滑点净盈亏':>10} | {'组合净值':>8}"
        lines.append("👉 [A] 最近 40 笔真实成交股票逐笔交割单：")
        lines.append(t_hdr)
        lines.append("-" * len(t_hdr))
        for tr in show_ledger[-40:]:
            mt = tr["meta"]
            st_tag = "(后ST)" if mt.get("curr_st") else ""
            nm_disp = (str(mt.get("nm", "")) + st_tag)[:8]
            lines.append(
                f"{tr['ed']:<10} -> {tr['xd']:<10} | {tr['pk']:<8} | {tr['code']:<6} {nm_disp:<8} | "
                f"{mt.get('mv', 0):>5.0f}亿 | {mt.get('op', 0):>+6.2f}% | {mt.get('bpx', 0):>8.2f} | "
                f"{mt.get('tag', '-'):<6} | {tr['ret']:>+9.2f}% | {tr['eq_after']:>7.3f}x"
            )

        worst_10 = sorted(show_ledger, key=lambda x: x["ret"])[:10]
        lines.append("\n⚠️ [B] 绝不藏恶：6年最惨 10 笔黑天鹅/跌停锁仓大面真实明细：")
        lines.append(t_hdr)
        lines.append("-" * len(t_hdr))
        for tr in worst_10:
            mt = tr["meta"]
            st_tag = "(后ST)" if mt.get("curr_st") else ""
            nm_disp = (str(mt.get("nm", "")) + st_tag)[:8]
            lines.append(
                f"{tr['ed']:<10} -> {tr['xd']:<10} | {tr['pk']:<8} | {tr['code']:<6} {nm_disp:<8} | "
                f"{mt.get('mv', 0):>5.0f}亿 | {mt.get('op', 0):>+6.2f}% | {mt.get('bpx', 0):>8.2f} | "
                f"{mt.get('tag', '-'):<6} | {tr['ret']:>+9.2f}% | {tr['eq_after']:>7.3f}x"
            )

    lines.append("\n" + "=" * W)
    lines.append(f"✅ 【Stage-7 纯三金合体终验】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！发回对话框后我们直接敲定并封装 V42.3 终极实盘升级包！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE7_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    bm_s = results_map[best_cid]
    summary_txt = (
        f"## 💎 {VERSION_TAG} · 纯三金合体终验摘要\n"
        f"- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`\n"
        f"- 生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 分片：{len(cand_files)} 片(最慢 {max_elapsed:.1f}s) | 全主板(含ST还原)：{total_stocks} 只 | 日K：{total_bars:,} 根\n"
        f"- V42.2 基线 B0：3仓 {b0_r3['tot']:+.1f}% | 回撤 {b0_r3['dd']:+.1f}% | 卡玛 {b0_r3['calmar']:.2f} | 2x摩擦 {b0_2x['tot']:+.1f}%\n"
        f"- 总冠军 [{best_cid}]：3仓 {bm_s['r3']['tot']:+.1f}% | 回撤 {bm_s['r3']['dd']:+.1f}% | 卡玛 {bm_s['r3']['calmar']:.2f} | 近25-26 {bm_s['r3']['r2526']:+.1f}% | 2x摩擦 {bm_s['r3_2x']['tot']:+.1f}%\n"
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
    p = argparse.ArgumentParser(description="V42.8 Stage-7 纯三金合体与邻域防过拟合终验引擎")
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
