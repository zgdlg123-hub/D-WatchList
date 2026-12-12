#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.1-Stage1 · 36人委员会「分段穷举第一战：12单字出现时刻精准度 × 四图正交拆解 × 提示词反事实打假」6年全主板20分片引擎
- 100% 无缝兼容现有 .github/workflows/backtest_wide.yml（--shard-idx / --shard-total / --merge / --max-stocks）
- 合并阶段(--merge) 100% 纯 Python 标准库零依赖，自动生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt
- 严格因果零未来函数 + 双轨复权校准（fqt=0 真实分币校准涨跌停/一字板/2.5元门槛/历史±5% ST戴帽期屏蔽 + qfq=True 前复权算趋势与筹码）
- 口径对齐线上 V41.1：保留财报亏损股(warn_only)并做分层对照，60日套牢带(ov05_fast/ov60_fast/sup60_fast)全历史逐K线100%精确复现 core_v98

【第一阶段（Stage 1）专攻三大核心靶区】：
  1) 12单字（正6：底/启/吸/推/突/攻；负6：压/撤/落/雷/炸/破）× 5大口径（图1纯价格 / 图2量资筹 / 图4强弱Alpha / ≥2图正交共振 / 主图合并回显）：
     - 出现时刻审计：触发前5日/20日已涨幅度、250日位置分位、距近20日低点滞后天数、盘中冲高回落假信号隐患
     - 正向字真实战力：次日09:25四档开盘带(-4.5~-1% / -3.5~0% / 0~+2% / <-4.5%接飞刀)的 T+1/T+2/T+5 胜率、均盈、Wilson下界、5日最大冲高(MFE5)与最大回撤(MAE5)、2021-2026逐年衰减
     - 负向字排雷与卖飞率：触发后5日真实下跌率、防大面(≤-6%)捕获率 vs 缩量洗盘误报卖飞牛股(5日反涨≥+6%)比例
     - 前后日序列与同柱打架：底→启、吸→启、启+推、启+突打架、正负同柱冲突等组合穷举
  2) 系统提示词与拦截规则「反事实打假」：
     - ⛔ 临压弃买（距第一硬压力 ≤1.5% / 1.5~3.0%现拦 / 3.0~5.0% / 5.0~8.0% / >8.0% / 创60日新高真空突破）真实收益对照
     - 毒药提示词逐项验真：2.0~3.2x倍量带、稳灯突 vs 升灯突、昨3↗今6突、获利盘>78%/>85%、⚠️财报亏分层(平时 vs 1/4月业绩雷窗)
  3) 三套止损标尺6年极值对决：
     - 盘中触线即砍(-2.8% / -3.5% hold_monitor线 / -4.5%)被主力深V洗盘扫损卖飞率 vs 14:55尾盘确认破-3.0%砍 + -6.5%防核熔断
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

VERSION_TAG = "V42.1_STAGE1_12WORDS_TIMING_AND_PROMPTS_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"

FEE_1X = 0.26
FEE_STOP = 0.33

POS_WORDS = ["底", "启", "吸", "推", "突", "攻"]
NEG_WORDS = ["压", "撤", "落", "雷", "炸", "破"]
ALL_12_WORDS = POS_WORDS + NEG_WORDS
WORD_SCOPES = ["C1_图1纯价格", "C2_图2量资筹", "C4_图4强弱", " ORTHO_2图共振", "MAIN_主图合并"]
OPEN_BANDS = [
    ("B1_深低吸(-4.5~-1%)", -4.5, -1.0),
    ("B2_绿开带(-3.5~0%)",  -3.5,  0.0),
    ("B3_微红带(0~+2.0%)",   0.0,  2.0),
    ("B4_核飞刀(<-4.5%)",   -9.5, -4.5001),
]
YEARS_TRACK = ["2021", "2022", "2023", "2024", "2025", "2026"]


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


def _new_pos_acc():
    # [n, sum_pre5, sum_pre20, sum_pos250, sum_lag_low20,
    #  b_n(4), b_w2(4), b_ret2(4), b_pos2(4), b_neg2(4), b_w5(4), b_ret5(4), b_mfe5(4), b_mae5(4),
    #  yr_n(6), yr_w2(6), yr_ret2(6)] -> flat list of length 5 + 4*9 + 6*3 = 59
    return [0.0] * 59


def _add_pos_acc(acc, pre5, pre20, p250, lag20, op1, r2_1x, r5_1x, mfe5, mae5, yr_idx):
    acc[0] += 1.0
    acc[1] += pre5
    acc[2] += pre20
    acc[3] += p250
    acc[4] += lag20
    for bi, (_, blo, bhi) in enumerate(OPEN_BANDS):
        if blo <= op1 <= bhi:
            base = 5 + bi * 9
            acc[base + 0] += 1.0
            if r2_1x > 0.0:
                acc[base + 1] += 1.0
                acc[base + 3] += r2_1x
            elif r2_1x < 0.0:
                acc[base + 4] += (-r2_1x)
            acc[base + 2] += r2_1x
            if r5_1x > 0.0:
                acc[base + 5] += 1.0
            acc[base + 6] += r5_1x
            acc[base + 7] += mfe5
            acc[base + 8] += mae5
            if 0 <= yr_idx < 6 and bi == 1:  # 以绿开基准带(-3.5~0%)统一追踪6年逐年衰减
                yb = 41 + yr_idx * 3
                acc[yb + 0] += 1.0
                if r2_1x > 0.0:
                    acc[yb + 1] += 1.0
                acc[yb + 2] += r2_1x


def _new_neg_acc():
    # [n, sum_pre20, sum_pos250, drop3_n, sum_c3, drop5_n, sum_c5, nuke6_hit_n, fly6_miss_n,
    #  yr_n(6), yr_drop5(6), yr_c5(6)] -> length 9 + 18 = 27
    return [0.0] * 27


def _add_neg_acc(acc, pre20, p250, c3_ret, c5_ret, min_l5_ret, max_h5_ret, yr_idx):
    acc[0] += 1.0
    acc[1] += pre20
    acc[2] += p250
    if c3_ret < 0.0:
        acc[3] += 1.0
    acc[4] += c3_ret
    if c5_ret < 0.0:
        acc[5] += 1.0
    acc[6] += c5_ret
    if min_l5_ret <= -6.0:
        acc[7] += 1.0
    if max_h5_ret >= 6.0 and c5_ret >= 3.0:
        acc[8] += 1.0
    if 0 <= yr_idx < 6:
        yb = 9 + yr_idx * 3
        acc[yb + 0] += 1.0
        if c5_ret < 0.0:
            acc[yb + 1] += 1.0
        acc[yb + 2] += c5_ret


def _new_trade_acc():
    # [n, wins, sum_ret, sum_pos, sum_neg, deep8_n, tr_n, tr_sum, bl_n, bl_sum,
    #  yr_n(6), yr_w(6), yr_sum(6)] -> 10 + 18 = 28
    return [0.0] * 28


def _add_trade_acc(acc, ret, yr):
    acc[0] += 1.0
    acc[2] += ret
    if ret > 0.0:
        acc[1] += 1.0
        acc[3] += ret
    elif ret < 0.0:
        acc[4] += (-ret)
    if ret <= -8.0:
        acc[5] += 1.0
    if yr <= "2023":
        acc[6] += 1.0
        acc[7] += ret
    else:
        acc[8] += 1.0
        acc[9] += ret
    if yr in YEARS_TRACK:
        yi = YEARS_TRACK.index(yr)
        yb = 10 + yi * 3
        acc[yb + 0] += 1.0
        if ret > 0.0:
            acc[yb + 1] += 1.0
        acc[yb + 2] += ret


def _merge_vec(dst, src):
    for i in range(len(dst)):
        dst[i] += float(src[i])


def fast_strict_causal_chips_6y(O, H, L, C, V, cap, turn_hist, np):
    """严格零未来函数对数细网格筹码（锚定首根K线，绝不偷看未来高低点，单股1700根<120ms）"""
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
    """100% 精确复现 core_v98.py 第901~933行 60日时间加权量能套牢带（扩展至全6年全部K线，耗时~35ms）"""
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


def sim_exit_modes(O, H, L, C, ma5, zt, t1_idx, buy_px):
    """同时返回：
    1) E4快刀(2日 +5%盈/竞+2.5%/14:55收-3%砍/-6.5%核)
    2) SW5卖半骑龙(5日 +3.5%卖半保本/余半破5日线/14:55收-3%砍/-6.5%核)
    3) INTRADAY_28(盘中触-2.8%即砍 +5%盈 2日)
    4) INTRADAY_35(hold_monitor盘中触-3.5%即砍 +5%盈 2日)
    5) INTRADAY_45(盘中触-4.5%即砍 +5%盈 2日)
    以及盘中曾跌破-3.5%但收盘拉回并最终E4赚钱的「深V被扫损冤死」标记
    """
    n = len(C)

    def _run_e4(hard_s, close_s, max_d=2, tp=5.0, auc_tp=2.5):
        d = 1
        touched_35 = (float(L[t1_idx]) / buy_px - 1.0) * 100.0 <= -3.5
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                raw = (float(C[idx]) / buy_px - 1.0) * 100.0
                return round(raw - FEE_1X, 3), touched_35
            o_r = (float(O[idx]) / buy_px - 1.0) * 100.0
            h_r = (float(H[idx]) / buy_px - 1.0) * 100.0
            l_r = (float(L[idx]) / buy_px - 1.0) * 100.0
            c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
            if l_r <= -3.5:
                touched_35 = True
            if hard_s is not None and o_r <= hard_s:
                return round(o_r - FEE_STOP, 3), touched_35
            if auc_tp is not None and o_r >= auc_tp:
                return round(o_r - FEE_1X, 3), touched_35
            if hard_s is not None and l_r <= hard_s:
                return round(hard_s - FEE_STOP, 3), touched_35
            if tp is not None and h_r >= tp:
                return round(max(o_r, tp) - FEE_1X, 3), touched_35
            if close_s is not None and c_r <= close_s:
                return round(c_r - FEE_STOP, 3), touched_35
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                return round(c_r - FEE_1X, 3), touched_35
            d += 1

    def _run_sw5(hard_s=-6.5, close_s=-3.0):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                return round(raw - FEE_1X, 3)
            o_r = (float(O[idx]) / buy_px - 1.0) * 100.0
            h_r = (float(H[idx]) / buy_px - 1.0) * 100.0
            l_r = (float(L[idx]) / buy_px - 1.0) * 100.0
            c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
            eff_h = 0.3 if half_done else hard_s
            if eff_h is not None and o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
                return round(raw - FEE_STOP, 3)
            if (not half_done) and o_r >= 7.0:
                return round(o_r - FEE_1X, 3)
            if eff_h is not None and l_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * eff_h) if half_done else eff_h
                return round(raw - FEE_STOP, 3)
            if (not half_done) and h_r >= 3.5:
                half_done = True
                half_ret = max(o_r, 3.5)
            if h_r >= 12.0:
                px_r = max(o_r, 12.0)
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - FEE_1X, 3)
            if (not half_done) and close_s is not None and c_r <= close_s:
                return round(c_r - FEE_STOP, 3)
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                return round(0.5 * half_ret + 0.5 * c_r - FEE_1X, 3)
            if d >= 5:
                if bool(zt[idx]) and d < 10:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                return round(raw - FEE_1X, 3)
            d += 1

    r_e4, touched35 = _run_e4(-6.5, -3.0)
    r_sw5 = _run_sw5(-6.5, -3.0)
    r_i28, _ = _run_e4(-2.8, None)
    r_i35, _ = _run_e4(-3.5, None)
    r_i45, _ = _run_e4(-4.5, None)
    r_sw5_i35 = _run_sw5(-3.5, None)
    whipsaw_saved = (touched35 and r_e4 > 0.0 and r_i35 < 0.0)
    return r_e4, r_sw5, r_i28, r_i35, r_i45, r_sw5_i35, whipsaw_saved


def audit_single_stock_stage1(q, df_qfq, df_raw, idx_map, peer_map, np, pd, v98, accum):
    n = len(df_qfq)
    if n < 120:
        return 0

    # 用 real raw 价格做双轨复权校准（真实2.5元门槛、真实1分钱涨跌停、真实跳空不补昨高、历史±5% ST期屏蔽）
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

    # 先让 core_v98 跑出全量技术序列，再将尾部截断的 calc_chip_metrics 和 ov05_fast 替换为全历史6年无截断精确序列
    orig_chip_fn = v98.calc_chip_metrics
    try:
        v98.calc_chip_metrics = lambda O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160: fast_strict_causal_chips_6y(
            O, H, L, C, V, cap, turn_hist, np
        )
        s = v98.compute_v10_series(
            df=df_qfq,
            idx_map=idx_map,
            peer_close_map=peer_map,
            peer_name="对标宽基",
            capital=q.get("capital", 1.0),
            is_valid_mb=True,
            is_live_intraday=False,
            from_open=240,
            has_real_amount=True,
            chip_lookback=300,
        )
    finally:
        v98.calc_chip_metrics = orig_chip_fn

    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    ov05_full, ov60_full, sup60_full = exact_ov60_all_bars(H, L, C, V, np, st_k=15)
    s["ov05_fast"] = ov05_full
    s["ov60_fast"] = ov60_full
    s["sup60_fast"] = sup60_full

    # 双轨校准涨停、炸板、一字板、历史ST戴帽期(±5%封板)与真实价格>=2.5元
    zt_true = s["zt"].copy()
    tf_true = s["touch_fail"].copy()
    not_ow_true = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    px25_true = C >= 2.5
    gap1_no_fill_true = np.zeros(n, dtype=bool)
    st_cap5_hit = np.zeros(n, dtype=bool)

    for k in range(1, n):
        rm = raw_map.get(dates[k])
        if rm is not None and rm[4] > 0:
            ro, rh, rl, rc, rpc = rm
            px25_true[k] = (rc >= 2.5)
            not_ow_true[k] = ((rh - rl) >= 0.01 - 1e-6)
            zt10 = math.floor(rpc * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
            dt10 = math.floor(rpc * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
            zt5 = math.floor(rpc * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
            dt5 = math.floor(rpc * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0
            zt_true[k] = (rc >= zt10 - 1e-4) and (abs(rc - rh) < 1e-4)
            tf_true[k] = (rh >= zt10 - 1e-4) and (rc < zt10 - 1e-4)
            # 历史 ST 期检测：收盘等于±5%限价且全天高低未超±5.1%且非一字假巧合(20日内出现>=2次±5%封板即锁定ST期)
            if ((abs(rc - zt5) < 1e-4 and abs(rh - zt5) < 1e-4) or (abs(rc - dt5) < 1e-4 and abs(rl - dt5) < 1e-4)):
                st_cap5_hit[k] = True
            rm_prev = raw_map.get(dates[k - 1])
            if rm_prev is not None and rm_prev[1] > 0:
                r_prev_h = rm_prev[1]
                gap1_no_fill_true[k] = ((ro / r_prev_h - 1.0) * 100.0 >= 1.0) and (rl >= r_prev_h - 1e-4)
        else:
            ph = H[k - 1]
            if ph > 0:
                gap1_no_fill_true[k] = ((O[k] / ph - 1.0) * 100.0 >= 1.0) and (L[k] >= ph * 0.999)

    hist_st_period = v98.count_cond(st_cap5_hit, 25) >= 2
    is_loss_now = bool(q.get("is_loss", False))

    # 预计算距离近20日最低点的滞后天数 & 前5/20日涨幅
    lag_low20 = np.zeros(n, dtype=np.float64)
    for k in range(20, n):
        sub_l = L[k - 19:k + 1]
        lag_low20[k] = float(19 - int(np.argmin(sub_l)))
    pre5 = np.where(np.arange(n) >= 5, (C / np.maximum(v98.ref(C, 5), 0.001) - 1.0) * 100.0, 0.0)
    pre20 = np.where(np.arange(n) >= 20, (C / np.maximum(v98.ref(C, 20), 0.001) - 1.0) * 100.0, 0.0)

    # 整理 12 单字 × 5 大口径布尔矩阵
    c1_pos = {"底": s["o1_di"], "启": s["o1_qi"], "吸": s["o1_xi"], "推": s["o1_tui"], "突": s["o1_tu"], "攻": s["o1_gong"]}
    c2_pos = {"底": s["o2_di"], "启": s["o2_qi"], "吸": s["o2_xi"], "推": s["o2_tui"], "突": s["o2_tu"], "攻": s["o2_gong"]}
    c4_pos = {"底": s["o4_di"], "启": s["o4_qi"], "吸": s["o4_xi"], "推": s["o4_tui"], "突": s["o4_tu"], "攻": s["o4_gong"]}
    ortho_pos = {w: (c1_pos[w].astype(int) + c2_pos[w].astype(int) + c4_pos[w].astype(int)) >= 2 for w in POS_WORDS}
    tu_res_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    main_pos = {
        "底": s["o1_di"] | (s["o2_di"] & s["o4_di"]) | (s["di_res_cnt"] >= 2),
        "启": s["o1_qi"] | np.isin(s["ortho_qi_mask"], [3, 5, 6, 7]) | (s["qi_res_cnt"] >= 2),
        "吸": s["o1_xi"],
        "推": s["o1_tui"],
        "突": s["o1_tu"] | (tu_res_cnt >= 2),
        "攻": s["o1_gong"],
    }

    c1_neg = {"压": s["o1_ya"], "撤": s["o1_che"], "落": s["o1_luo"], "雷": s["o1_lei"], "炸": s["o1_zha"], "破": s["o1_po"]}
    c2_neg = {"压": s["o2_ya"], "撤": s["o2_che"], "落": s["o2_luo"], "雷": s["o2_lei"], "炸": s["o2_zha"], "破": s["o2_po"]}
    c4_neg = {"压": s["o4_ya"], "撤": s["o4_che"], "落": s["o4_luo"], "雷": s["o4_lei"], "炸": s["o4_zha"], "破": s["o4_po"]}
    ortho_neg = {w: (c1_neg[w].astype(int) + c2_neg[w].astype(int) + c4_neg[w].astype(int)) >= 2 for w in NEG_WORDS}
    strong_up_arr = (s["pct"] >= 2.5) & (C >= O) & (~tf_true)
    main_neg = {
        "压": s["o1_ya"] | ortho_neg["压"],
        "撤": s["o1_che"] | s["zj_che"] | s["r_che"] | ortho_neg["撤"],
        "落": s["o1_luo"] | ((s["m_luo"] | s["zj_luo"] | s["r_luo"] | ortho_neg["落"]) & (~strong_up_arr)),
        "雷": s["o1_lei"] | ((s["r_lei"] | s["mine_all"] | ortho_neg["雷"]) & (~strong_up_arr)),
        "炸": s["o1_zha"] | s["r_zha"] | tf_true | ortho_neg["炸"],
        "破": s["o1_po"] | s["m_po"] | s["zj_po"] | s["r_po"] | ortho_neg["破"],
    }

    pos_scopes = [c1_pos, c2_pos, c4_pos, ortho_pos, main_pos]
    neg_scopes = [c1_neg, c2_neg, c4_neg, ortho_neg, main_neg]

    # ================= 1. 12单字全口径时刻与收益扫描 =================
    ma5 = s["ma5"]
    pos250 = s["pos_250"]
    for k in range(65, n - 6):
        d_t0 = dates[k]
        if d_t0 < "2021-01-01" or bool(hist_st_period[k]) or (not bool(px25_true[k])):
            continue
        yr = d_t0[:4]
        yr_idx = YEARS_TRACK.index(yr) if yr in YEARS_TRACK else -1
        c0 = float(C[k])
        if c0 <= 0:
            continue

        t1 = k + 1
        o1 = float(O[t1])
        h1, l1 = float(H[t1]), float(L[t1])
        op1 = (o1 / c0 - 1.0) * 100.0
        # 剔除T+1一字涨停根本买不进的虚高假样本
        t1_one_word_up = bool(zt_true[t1]) and (not bool(not_ow_true[t1]))

        # 正向字扫描
        any_pos_hit = False
        for sc_i, sc_dict in enumerate(pos_scopes):
            for w in POS_WORDS:
                if bool(sc_dict[w][k]):
                    any_pos_hit = True
                    break
            if any_pos_hit:
                break

        if any_pos_hit and (not t1_one_word_up) and o1 > 0:
            c2_ret = (float(C[min(k + 2, n - 1)]) / o1 - 1.0) * 100.0 - FEE_1X
            c5_ret = (float(C[min(k + 5, n - 1)]) / o1 - 1.0) * 100.0 - FEE_1X
            mfe5 = (float(np.max(H[t1:min(k + 6, n)])) / o1 - 1.0) * 100.0
            mae5 = (float(np.min(L[t1:min(k + 6, n)])) / o1 - 1.0) * 100.0
            for sc_i, sc_dict in enumerate(pos_scopes):
                sc_name = WORD_SCOPES[sc_i]
                for w in POS_WORDS:
                    if bool(sc_dict[w][k]):
                        key = f"{w}|{sc_name}"
                        acc = accum["pos_words"].setdefault(key, _new_pos_acc())
                        _add_pos_acc(acc, float(pre5[k]), float(pre20[k]), float(pos250[k]), float(lag_low20[k]),
                                     op1, c2_ret, c5_ret, mfe5, mae5, yr_idx)

            # 递进序列与同柱冲突组合审计（以主图合并口径 + 正交口径检验）
            any_main_neg_k = any(bool(main_neg[nw][k]) for nw in NEG_WORDS)
            prev5_di = bool(np.any(main_pos["底"][max(0, k - 5):k]))
            prev3_xi = bool(np.any(main_pos["吸"][max(0, k - 3):k]))
            combos_hit = []
            if bool(main_pos["启"][k]) and prev5_di and (not any_main_neg_k):
                combos_hit.append("SEQ_近5日[底]→今[启](无负字)")
            if bool(main_pos["启"][k]) and (not prev5_di) and (not any_main_neg_k):
                combos_hit.append("SEQ_无近底纯[启](无负字)")
            if bool(main_pos["启"][k]) and prev3_xi:
                combos_hit.append("SEQ_近3日[吸]→今[启]")
            if bool(main_pos["推"][k]) and bool(np.any(main_pos["启"][max(0, k - 4):k])):
                combos_hit.append("SEQ_近4日[启]→今[推]接力")
            if bool(main_pos["启"][k]) and bool(main_pos["突"][k]):
                combos_hit.append("CLASH_同日[启+突]打架")
            if (bool(main_pos["启"][k]) or bool(main_pos["突"][k]) or bool(main_pos["攻"][k])) and any_main_neg_k:
                combos_hit.append("CLASH_同柱[正字+负字]冲突")
            if bool(ortho_pos["启"][k]) and (3 <= int(s["lights"][k]) <= 4) and (int(s["lights"][k]) > int(s["lights"][k - 1])):
                combos_hit.append("GOLD_正交[启]+3~4灯升灯")
            if bool(ortho_pos["启"][k]) and (int(s["lights"][k]) >= 5):
                combos_hit.append("HOT_正交[启]+5~6灯高位过热")
            for ck_name in combos_hit:
                if -3.5 <= op1 <= 0.5:
                    tacc = accum["word_combos"].setdefault(ck_name, _new_trade_acc())
                    _add_trade_acc(tacc, c2_ret, yr)

        # 负向字扫描（衡量T0收盘触发负向字后，如果持仓不卖在接下来3~5天会亏多少 vs 卖飞多少）
        any_neg_hit = False
        for sc_i, sc_dict in enumerate(neg_scopes):
            for w in NEG_WORDS:
                if bool(sc_dict[w][k]):
                    any_neg_hit = True
                    break
            if any_neg_hit:
                break

        if any_neg_hit:
            c3_from_c0 = (float(C[min(k + 3, n - 1)]) / c0 - 1.0) * 100.0
            c5_from_c0 = (float(C[min(k + 5, n - 1)]) / c0 - 1.0) * 100.0
            min_l5_c0 = (float(np.min(L[t1:min(k + 6, n)])) / c0 - 1.0) * 100.0
            max_h5_c0 = (float(np.max(H[t1:min(k + 6, n)])) / c0 - 1.0) * 100.0
            for sc_i, sc_dict in enumerate(neg_scopes):
                sc_name = WORD_SCOPES[sc_i]
                for w in NEG_WORDS:
                    if bool(sc_dict[w][k]):
                        key = f"{w}|{sc_name}"
                        nacc = accum["neg_words"].setdefault(key, _new_neg_acc())
                        _add_neg_acc(nacc, float(pre20[k]), float(pos250[k]), c3_from_c0, c5_from_c0, min_l5_c0, max_h5_c0, yr_idx)

            # 重点排查负向字「缩量良性洗盘误报 vs 放量真派发」
            vr5_k = float(s["vr5"][k])
            for w in ("撤", "落", "压", "破"):
                if bool(main_neg[w][k]):
                    sub_tag = f"NEG_{w}_缩量(<0.95x洗盘)" if vr5_k < 0.95 else f"NEG_{w}_放量(>=1.3x真砸)"
                    if vr5_k < 0.95 or vr5_k >= 1.30:
                        nacc2 = accum["neg_sub"].setdefault(sub_tag, _new_neg_acc())
                        _add_neg_acc(nacc2, float(pre20[k]), float(pos250[k]), c3_from_c0, c5_from_c0, min_l5_c0, max_h5_c0, yr_idx)

    # ================= 2. 提示词反事实打假 & 三套止损标尺正面对决 =================
    # 在「不加距压3%拦截」的基础上检验 P1/P2/P3/P4/S1A，才能测出被 `⛔临压弃买` 拦掉的票真实赚还是亏！
    avg_a20 = v98.ma(A, 20)
    bad_g = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    liq_ok = (np.nan_to_num(avg_a20, nan=0.0) >= 5e7) & (A >= 4e7) & px25_true & (~bad_g) & (~hist_st_period)
    prev_zt = v98.ref(zt_true, 1)
    ret5d = np.where(np.arange(n) >= 5, (C / np.maximum(v98.ref(C, 5), 0.001) - 1.0) * 100.0, 0.0)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(s["ma10"])) & (C >= s["ma10"]))
    clash_g = (s["qi_res_cnt"] > 0) & (tu_res_cnt > 0)

    raw_p1 = liq_ok & zt_true & not_ow_true & (~prev_zt) & (s["gain60"] <= 25.0) & (ov05_full <= 15.0) & (s["turn"] >= 3.0) & (s["turn"] <= 10.0)
    raw_p2 = liq_ok & (~zt_true) & gap1_no_fill_true & (C >= O * 0.98) & (pos250 <= 50.0) & (s["winner"] <= 70.0) & (ov05_full <= 12.0) & (s["turn"] >= 2.0) & (s["turn"] <= 8.0)
    raw_p3 = liq_ok & (~zt_true) & (pos250 <= 60.0) & (s["gain60"] <= 25.0) & (s["lights"] <= 4) & (s["pct"] >= -4.0) & (s["pct"] <= 4.0) & (ov05_full <= 10.0) & (s["scr"] >= 14.0) & (ret5d >= -5.0) & (ret5d <= 5.0)
    raw_p4 = liq_ok & (~zt_true) & (~s["big_press"]) & (~clash_g) & (C > O) & s["vwap_hold"] & abv_short & (pos250 <= 60.0) & (s["gain60"] < 38.0) & (s["pct"] >= 3.0) & (s["pct"] <= 8.5) & (s["scr"] >= 14.0) & (s["lights"] >= 3) & (s["lights"] <= 4) & (s["vr5"] >= 1.05) & (s["vr5"] <= 2.0) & (s["turn"] >= 2.0) & (s["turn"] <= 6.0)

    line_defs = [
        ("P1首板低开", raw_p1, -4.5, -1.0, {1, 2, 3, 4, 5}, True),
        ("P2跳空圣杯", raw_p2, -3.5,  0.0, {2, 3, 4, 5},    False),
        ("P3圣杯钻石", raw_p3, -2.8, -1.0, {4, 5},          False),
        ("P4四核起势", raw_p4, -3.5,  0.5, {1, 2, 3, 4, 5}, False),
    ]

    eff_rd = s["eff_res_dist_arr"]
    h60_prev = v98.ref(s["h60"], 1)

    for lname, lmask, blo, bhi, wds, use_e4 in line_defs:
        idxs = np.where(lmask)[0]
        for i in idxs:
            if i < 65 or i >= n - 2:
                continue
            t1 = int(i) + 1
            d_t1 = dates[t1]
            if d_t1 < "2021-01-01":
                continue
            try:
                wd = datetime.date.fromisoformat(d_t1[:10]).isoweekday()
            except Exception:
                continue
            if wd not in wds:
                continue
            if bool(zt_true[t1]) and (not bool(not_ow_true[t1])):
                continue
            c0 = float(C[i])
            o1 = float(O[t1])
            if c0 <= 0 or o1 <= 0:
                continue
            op1 = (o1 / c0 - 1.0) * 100.0
            if not (blo <= op1 <= bhi):
                continue

            yr = d_t1[:4]
            rd_v = float(eff_rd[i])
            is_new_hi60 = (not math.isnan(float(h60_prev[i]))) and (c0 > float(h60_prev[i]))
            r_e4, r_sw5, r_i28, r_i35, r_i45, r_sw5_i35, ws_saved = sim_exit_modes(O, H, L, C, ma5, zt_true, t1, o1)
            main_ret = r_e4 if use_e4 else r_sw5

            # (A) ⛔ 临压弃买反事实分档打假
            if rd_v <= 1.5:
                rb_key = f"{lname}|1_极近压(<=1.5%·现被拦)"
            elif rd_v <= 3.0:
                rb_key = f"{lname}|2_临界压(1.5~3.0%·现被拦)"
            elif rd_v <= 5.0:
                rb_key = f"{lname}|3_过关近带(3.0~5.0%·现放行)"
            elif rd_v <= 8.0:
                rb_key = f"{lname}|4_适中空间(5.0~8.0%·现放行)"
            else:
                rb_key = f"{lname}|5_开阔空间(>8.0%·现放行)"
            _add_trade_acc(accum["res_veto"].setdefault(rb_key, _new_trade_acc()), main_ret, yr)
            if is_new_hi60:
                _add_trade_acc(accum["res_veto"].setdefault(f"{lname}|6_创60日新高(真空突破)", _new_trade_acc()), main_ret, yr)

            # 仅对现行过关样本(rd_v > 3.0)检验：止损标尺对决、R0分档、财报亏损日历窗
            if rd_v > 3.0:
                # (B) 三套止损标尺正面对决
                for st_lbl, st_r in [
                    (f"{lname}|S1_盘中-2.8%即砍(旧池线)", r_i28),
                    (f"{lname}|S2_盘中-3.5%即砍(hold_monitor报警线)", r_i35 if use_e4 else r_sw5_i35),
                    (f"{lname}|S3_盘中-4.5%宽损(E3线)", r_i45),
                    (f"{lname}|S4_14:55收破-3%砍+防-6.5%核(现行E4快刀)", r_e4),
                    (f"{lname}|S5_卖半保本+14:55收破-3%砍(现行SW5骑龙)", r_sw5),
                ]:
                    _add_trade_acc(accum["stop_duel"].setdefault(st_lbl, _new_trade_acc()), st_r, yr)
                ws_rec = accum["whipsaw"].setdefault(lname, [0, 0])
                ws_rec[0] += 1
                if ws_saved:
                    ws_rec[1] += 1

                # (C) R0 综合安全分单调性分档检验
                r0_v = float(s["r0_score_arr"][i])
                r0_band = "R0_低分(<65)" if r0_v < 65.0 else ("R0_中分(65~78)" if r0_v < 78.0 else ("R0_高分(78~88)" if r0_v < 88.0 else "R0_极高分(>=88)"))
                _add_trade_acc(accum["r0_bands"].setdefault(f"{lname}|{r0_band}", _new_trade_acc()), main_ret, yr)

                # (D) ⚠️财报亏损 warn_only vs 1月下旬/4月中下旬业绩暴雷时间窗
                md = d_t1[5:10]
                in_earn_danger = ("01-15" <= md <= "01-31") or ("04-15" <= md <= "04-30")
                loss_key = (
                    "LOSS_盈利股_常规期" if (not is_loss_now and not in_earn_danger)
                    else ("LOSS_盈利股_1月4月业绩期" if (not is_loss_now and in_earn_danger)
                          else ("LOSS_财报亏股_常规期(warn_only验证)" if not in_earn_danger
                                else "LOSS_财报亏股_1月4月业绩暴雷窗"))
                )
                _add_trade_acc(accum["loss_audit"].setdefault(loss_key, _new_trade_acc()), main_ret, yr)

                # (E) 四线触发当日/前3日身上挂着哪个「12单字」胜率最高 vs 一票否决
                for w in POS_WORDS:
                    if bool(main_pos[w][i]) or bool(ortho_pos[w][i]):
                        _add_trade_acc(accum["line_x_word"].setdefault(f"{lname}+当日带正字[{w}]", _new_trade_acc()), main_ret, yr)
                if bool(np.any(main_pos["底"][max(0, i - 5):i + 1])):
                    _add_trade_acc(accum["line_x_word"].setdefault(f"{lname}+近5日曾出[底]", _new_trade_acc()), main_ret, yr)
                if bool(np.any(main_pos["吸"][max(0, i - 3):i + 1])):
                    _add_trade_acc(accum["line_x_word"].setdefault(f"{lname}+近3日曾出[吸]", _new_trade_acc()), main_ret, yr)
                for nw in ("压", "撤", "落"):
                    if bool(np.any(main_neg[nw][max(0, i - 2):i + 1])):
                        _add_trade_acc(accum["line_x_word"].setdefault(f"{lname}+近3日带负字[{nw}]", _new_trade_acc()), main_ret, yr)

    # ================= 3. 专项毒药提示词验真（2.0~3.2x毒药倍量 / 稳灯突 / 昨3↗今6突 / 获利盘>78%） =================
    qi_2plus = s["qi_res_cnt"] >= 2
    tu_2plus = tu_res_cnt >= 2
    for k in range(65, n - 2):
        if not (bool(qi_2plus[k]) or bool(tu_2plus[k])):
            continue
        if bool(hist_st_period[k]) or (not bool(px25_true[k])) or bool(bad_g[k]):
            continue
        t1 = k + 1
        d_t1 = dates[t1]
        if d_t1 < "2021-01-01":
            continue
        if bool(zt_true[t1]) and (not bool(not_ow_true[t1])):
            continue
        c0, o1 = float(C[k]), float(O[t1])
        if c0 <= 0 or o1 <= 0:
            continue
        op1 = (o1 / c0 - 1.0) * 100.0
        if not (-3.5 <= op1 <= 1.0):
            continue
        yr = d_t1[:4]
        r_e4, r_sw5, _, _, _, _, _ = sim_exit_modes(O, H, L, C, ma5, zt_true, t1, o1)
        vr5_v = float(s["vr5"][k])
        ln = int(s["lights"][k])
        pln = int(s["lights"][k - 1])
        win_v = float(s["winner"][k])

        if bool(qi_2plus[k]):
            v_lbl = "启_量比<1.1x(缩量)" if vr5_v < 1.1 else ("启_量比1.1~2.0x(温和黄金量)" if vr5_v < 2.0 else ("启_量比2.0~3.2x(现标毒药倍量)" if vr5_v <= 3.2 else "启_量比>3.2x(爆量)"))
            _add_trade_acc(accum["toxin_audit"].setdefault(v_lbl, _new_trade_acc()), r_sw5, yr)
            w_lbl = "启_获利盘<=65%(低筹)" if win_v <= 65.0 else ("启_获利盘65~78%" if win_v <= 78.0 else ("启_获利盘78~85%(预警带)" if win_v <= 85.0 else "启_获利盘>85%(现硬拦截)"))
            _add_trade_acc(accum["toxin_audit"].setdefault(w_lbl, _new_trade_acc()), r_sw5, yr)

        if bool(tu_2plus[k]):
            if ln <= pln:
                t_lbl = "突_稳灯/掉灯突(现硬拦截)"
            elif pln == 3 and ln == 6:
                t_lbl = "突_昨3灯↗今6灯突(现硬拦截)"
            else:
                t_lbl = "突_正常升灯突(现放行)"
            _add_trade_acc(accum["toxin_audit"].setdefault(t_lbl, _new_trade_acc()), r_sw5, yr)

    return n


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 36人委员会第一阶段全量扫描...", flush=True)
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
    loss_included = 0
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        code = str(q.get("code", "")).strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not (code.startswith("60") or code.startswith("00")):
            continue
        # V42.1 对齐实盘 warn_only：绝不再提前剔除财报亏损股，消除跨期幸存者偏差！
        if bool(q.get("is_loss")):
            loss_included += 1
        valid_q.append(q)

    valid_q.sort(key=lambda x: str(x.get("code", "")))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    my_q = [q for idx, q in enumerate(valid_q) if (idx % shard_total) == shard_idx]
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板(含财报亏{loss_included}只)共 {len(valid_q)} 只 -> 本片处理 {len(my_q)} 只", flush=True)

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

    accum = {
        "pos_words": {},
        "neg_words": {},
        "neg_sub": {},
        "word_combos": {},
        "res_veto": {},
        "stop_duel": {},
        "whipsaw": {},
        "r0_bands": {},
        "loss_audit": {},
        "line_x_word": {},
        "toxin_audit": {},
    }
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
                nb = audit_single_stock_stage1(q_i, df_q, df_r, idx_map, pmap, np, pd, v98, accum)
                if nb > 0:
                    ok_stocks += 1
                    total_bars += nb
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
        "accum": accum,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {elapsed}s -> {out_path}", flush=True)
    return out_path


def _fmt_trade_row(label, acc, w_lbl=36):
    n = int(acc[0])
    if n <= 0:
        return f"{label:<{w_lbl}} | {'0':>6} | {'-':>11} | {'-':>6} | {'-':>5} | {'-':>6} | {'-':>7} | {'-':>6} | -"
    wins = acc[1]
    win_p = wins / n * 100.0
    wlo = wilson_lo(wins, n)
    avg = acc[2] / n
    pf = (acc[3] / acc[4]) if acc[4] > 1e-9 else (99.0 if acc[3] > 0 else 0.0)
    pf = min(pf, 99.0)
    deep8 = acc[5] / n * 100.0
    tr_avg = (acc[7] / acc[6]) if acc[6] > 0 else 0.0
    bl_avg = (acc[9] / acc[8]) if acc[8] > 0 else 0.0
    yr_parts = []
    for yi, y in enumerate(YEARS_TRACK):
        yn = int(acc[10 + yi * 3])
        yw = acc[10 + yi * 3 + 1]
        ys = acc[10 + yi * 3 + 2]
        if yn > 0:
            yr_parts.append(f"{y[2:]}:{yw/yn*100:.0f}%({ys/yn:+.2f})")
    return (
        f"{label:<{w_lbl}} | {n:>6} | {win_p:>4.1f}%({wlo:>4.1f}) | {avg:>+6.2f} | {pf:>5.2f} | "
        f"{tr_avg:>+6.2f} | {bl_avg:>+7.2f} | {deep8:>5.1f}% | {' '.join(yr_parts)}"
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
    merged = {
        "pos_words": {}, "neg_words": {}, "neg_sub": {}, "word_combos": {},
        "res_veto": {}, "stop_duel": {}, "whipsaw": {}, "r0_bands": {},
        "loss_audit": {}, "line_x_word": {}, "toxin_audit": {},
    }

    for fp_path in cand_files:
        with open(fp_path, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        total_stocks += int(d.get("ok_stocks") or 0)
        total_bars += int(d.get("total_bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed_s") or 0.0))
        acc_in = d.get("accum") or {}
        for dict_k, vec_factory in [
            ("pos_words", _new_pos_acc),
            ("neg_words", _new_neg_acc),
            ("neg_sub", _new_neg_acc),
            ("word_combos", _new_trade_acc),
            ("res_veto", _new_trade_acc),
            ("stop_duel", _new_trade_acc),
            ("r0_bands", _new_trade_acc),
            ("loss_audit", _new_trade_acc),
            ("line_x_word", _new_trade_acc),
            ("toxin_audit", _new_trade_acc),
        ]:
            src_map = acc_in.get(dict_k) or {}
            dst_map = merged[dict_k]
            for k, v in src_map.items():
                if k not in dst_map:
                    dst_map[k] = vec_factory()
                _merge_vec(dst_map[k], v)
        for k, v in (acc_in.get("whipsaw") or {}).items():
            ws = merged["whipsaw"].setdefault(k, [0, 0])
            ws[0] += int(v[0])
            ws[1] += int(v[1])

    lines = []
    W = 158
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 36人委员会【分段穷举第一战】全主板 6 年真实数据审计报告")
    lines.append(f"生成时间：{bj_now_str()} | 分片数：{len(cand_files)} 片 | 覆盖全主板(含财报亏warn_only)：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 分片峰值耗时：{max_elapsed:.1f}s")
    lines.append("双轨复权打假：fqt=0真实分币校准涨跌停/一字板/2.5元门槛/历史±5%ST期屏蔽 + qfq前复权趋势与60日套牢带逐K线100%精确复现 | 已扣双边摩擦(0.26%/止损0.33%)")
    lines.append("=" * W)

    # 模块 1：6 正向单字出现时刻精准度与四图正交战力
    lines.append("\n🔥 【模块 1A · 正向 6 单字（底/启/吸/推/突/攻）出现时刻位置审计 × 绿开基准带(-3.5%~0%)真实战力 & 6年逐年衰减】")
    hdr_p = f"{'单字|口径':<20} | {'总触发':>7} | {'前5日涨':>7} | {'前20涨':>7} | {'年分位':>6} | {'距低点天':>7} | {'绿开N':>6} | {'T+2胜(W下)':>11} | {'T+2均':>6} | {'PF':>5} | {'T+5胜':>6} | {'5日冲高':>7} | {'5日回撤':>7} | 21-26逐年T+2胜率(均盈)"
    lines.append(hdr_p)
    lines.append("-" * len(hdr_p))
    for w in POS_WORDS:
        for sc_name in WORD_SCOPES:
            key = f"{w}|{sc_name}"
            acc = merged["pos_words"].get(key)
            if not acc or acc[0] <= 0:
                continue
            ntot = int(acc[0])
            p5, p20, p250, lag = acc[1] / ntot, acc[2] / ntot, acc[3] / ntot, acc[4] / ntot
            # B2 绿开基准带 (-3.5~0%) index = 1 -> base = 5 + 9 = 14
            b = 14
            bn = int(acc[b])
            w2 = (acc[b + 1] / bn * 100.0) if bn > 0 else 0.0
            wlo = wilson_lo(acc[b + 1], bn) if bn > 0 else 0.0
            r2 = (acc[b + 2] / bn) if bn > 0 else 0.0
            pf2 = min((acc[b + 3] / acc[b + 4]) if acc[b + 4] > 1e-9 else 0.0, 99.0)
            w5 = (acc[b + 5] / bn * 100.0) if bn > 0 else 0.0
            mfe = (acc[b + 7] / bn) if bn > 0 else 0.0
            mae = (acc[b + 8] / bn) if bn > 0 else 0.0
            yr_s = []
            for yi, y in enumerate(YEARS_TRACK):
                yn = int(acc[41 + yi * 3])
                yw = acc[41 + yi * 3 + 1]
                yr_sum = acc[41 + yi * 3 + 2]
                if yn > 0:
                    yr_s.append(f"{y[2:]}:{yw/yn*100:.0f}%({yr_sum/yn:+.2f})")
            lines.append(
                f"{key:<20} | {ntot:>7} | {p5:>+6.2f}% | {p20:>+6.2f}% | {p250:>5.1f}% | {lag:>6.1f}天 | "
                f"{bn:>6} | {w2:>4.1f}%({wlo:>4.1f}) | {r2:>+6.2f} | {pf2:>5.2f} | {w5:>5.1f}% | {mfe:>+6.2f}% | {mae:>+6.2f}% | {' '.join(yr_s)}"
            )
        lines.append("-" * len(hdr_p))

    lines.append("\n🎯 【模块 1B · 正向 6 单字（主图合并口径 vs ≥2图正交共振）在次日 09:25 四档不同开盘带下的盈亏真相】")
    hdr_b = f"{'单字|口径':<20} | {'次日09:25开盘带':<20} | {'样本N':>7} | {'T+2胜(W下)':>11} | {'T+2均%':>7} | {'T+2PF':>5} | {'T+5胜%':>7} | {'T+5均%':>7} | {'5日冲高MFE':>9} | {'5日最深MAE':>9}"
    lines.append(hdr_b)
    lines.append("-" * len(hdr_b))
    for w in POS_WORDS:
        for sc_name in (" ORTHO_2图共振", "MAIN_主图合并"):
            key = f"{w}|{sc_name}"
            acc = merged["pos_words"].get(key)
            if not acc or acc[0] <= 0:
                continue
            for bi, (bnm, _, _) in enumerate(OPEN_BANDS):
                b = 5 + bi * 9
                bn = int(acc[b])
                if bn <= 0:
                    continue
                w2 = acc[b + 1] / bn * 100.0
                wlo = wilson_lo(acc[b + 1], bn)
                r2 = acc[b + 2] / bn
                pf2 = min((acc[b + 3] / acc[b + 4]) if acc[b + 4] > 1e-9 else 0.0, 99.0)
                w5 = acc[b + 5] / bn * 100.0
                r5 = acc[b + 6] / bn
                mfe = acc[b + 7] / bn
                mae = acc[b + 8] / bn
                lines.append(
                    f"{key:<20} | {bnm:<20} | {bn:>7} | {w2:>4.1f}%({wlo:>4.1f}) | {r2:>+7.2f} | {pf2:>5.2f} | "
                    f"{w5:>6.1f}% | {r5:>+7.2f} | {mfe:>+8.2f}% | {mae:>+8.2f}%"
                )
        lines.append("-" * len(hdr_b))

    # 模块 2：负向 6 单字排雷真伪与卖飞牛股率审计
    lines.append("\n🛡️ 【模块 2 · 负向 6 单字（压/撤/落/雷/炸/破）排雷准确率 vs 误报卖飞牛股率审计】")
    hdr_n = f"{'负单字|口径':<24} | {'总触发':>7} | {'前20涨':>7} | {'年分位':>6} | {'T+3真跌率':>8} | {'T+3均涨跌':>8} | {'T+5真跌率':>8} | {'T+5均涨跌':>8} | {'5日防大面(≤-6%)':>14} | {'5日卖飞牛股(≥+6%)':>15}"
    lines.append(hdr_n)
    lines.append("-" * len(hdr_n))
    for w in NEG_WORDS:
        for sc_name in WORD_SCOPES:
            key = f"{w}|{sc_name}"
            acc = merged["neg_words"].get(key)
            if not acc or acc[0] <= 0:
                continue
            ntot = int(acc[0])
            lines.append(
                f"{key:<24} | {ntot:>7} | {acc[1]/ntot:>+6.2f}% | {acc[2]/ntot:>5.1f}% | "
                f"{acc[3]/ntot*100:>7.1f}% | {acc[4]/ntot:>+7.2f}% | {acc[5]/ntot*100:>7.1f}% | {acc[6]/ntot:>+7.2f}% | "
                f"{acc[7]/ntot*100:>13.1f}% | {acc[8]/ntot*100:>14.1f}%"
            )
        lines.append("-" * len(hdr_n))

    lines.append("\n🔬 【模块 2B · 负向字「缩量良性洗盘 vs 放量真砸盘」剥离检验（解决主升浪被吓跑卖飞痛点）】")
    for k in sorted(merged["neg_sub"].keys()):
        acc = merged["neg_sub"][k]
        ntot = int(acc[0])
        if ntot > 0:
            lines.append(
                f"• {k:<28} | N={ntot:>7} | T+3真跌 {acc[3]/ntot*100:>5.1f}%({acc[4]/ntot:>+6.2f}%) | "
                f"T+5真跌 {acc[5]/ntot*100:>5.1f}%({acc[6]/ntot:>+6.2f}%) | 防大面率 {acc[7]/ntot*100:>5.1f}% | ⚠️卖飞大牛率 {acc[8]/ntot*100:>5.1f}%"
            )

    # 模块 3：单字序列递进与同柱打架 + 四线×12单字交叉加成
    hdr_tr = f"{'审计项':<36} | {'样本N':>6} | {'胜率(W下界)':>11} | {'均盈%':>6} | {'PF':>5} | {'训<=23':>6} | {'盲24-26':>7} | {'深亏≥8':>6} | 21-26逐年胜率(均盈)"
    lines.append("\n🧬 【模块 3A · 单字前后日递进序列 vs 同柱打架冲突真相（绿开低吸带 T+2）】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["word_combos"].keys()):
        lines.append(_fmt_trade_row(k, merged["word_combos"][k], 36))

    lines.append("\n⚔️ 【模块 3B · 四线(P1~P4) × 12单字交叉生死矩阵（挂哪个字大赚？挂哪个字必亏需一票否决？）】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["line_x_word"].keys()):
        lines.append(_fmt_trade_row(k, merged["line_x_word"][k], 36))

    # 模块 4：提示词反事实打假（临压弃买 / R0单调性 / 毒药提示词 / 财报亏损日历窗）
    lines.append("\n🚧 【模块 4A · 「⛔ 临压弃买(距压≤3.0%)」反事实打假：被系统拦掉的票到底是大面还是突破真龙？】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["res_veto"].keys()):
        lines.append(_fmt_trade_row(k, merged["res_veto"][k], 36))

    lines.append("\n📐 【模块 4B · R0 综合安全分排序单调性审计（高分票是否真比低分票更赚钱？）】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["r0_bands"].keys()):
        lines.append(_fmt_trade_row(k, merged["r0_bands"][k], 36))

    lines.append("\n🧪 【模块 4C · 既往毒药提示词（2.0~3.2x倍量带 / 稳灯突 / 昨3↗今6突 / 高获利盘）6年全样本逐项验真】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["toxin_audit"].keys()):
        lines.append(_fmt_trade_row(k, merged["toxin_audit"][k], 36))

    lines.append("\n📅 【模块 4D · ⚠️财报亏损股 warn_only 口径验证 vs 1月下旬/4月中下旬业绩暴雷窗日历避险】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["loss_audit"].keys()):
        lines.append(_fmt_trade_row(k, merged["loss_audit"][k], 36))

    # 模块 5：三套止损标尺 6 年极值正面对决
    lines.append("\n🛡️ 【模块 5 · 三套止损标尺正面对决：盘中触-2.8%/-3.5%(hold_monitor)即砍 vs 14:55收盘破-3%确认砍】")
    lines.append(hdr_tr)
    lines.append("-" * len(hdr_tr))
    for k in sorted(merged["stop_duel"].keys()):
        lines.append(_fmt_trade_row(k, merged["stop_duel"][k], 36))
    for lname, (tot_n, saved_n) in sorted(merged["whipsaw"].items()):
        if tot_n > 0:
            lines.append(f"  👉 {lname} 主力盘中急杀破-3.5%洗盘、尾盘拉回并最终E4止盈救活样本：{saved_n}/{tot_n} 笔（盘中硬砍冤死率 {saved_n/tot_n*100:.1f}%）")

    lines.append("\n" + "=" * W)
    lines.append("✅ 【分段穷举第一战 Stage-1】报告生成完毕！请将本 TXT 直接上传发给 36人委员会，解读完立刻开启【第二战：四线全参数网格 × 12大漏掉的新因子 × 情绪总闸掘金】！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_txt = (
        f"## 📊 {VERSION_TAG} · 36人委员会分段穷举第一战摘要\n"
        f"- 生成时间：{bj_now_str()} | 分片：{len(cand_files)} 片 | 全主板：{total_stocks} 只 | 日K：{total_bars:,} 根\n"
        f"- 涵盖：12单字×5口径时刻与逐年衰减 + 正负同柱/递进序列 + 临压弃买反事实打假 + R0单调性 + 财报雷窗 + 三套止损对决\n"
        f"- 请下载附件 `backtest_t1_6y_report.txt` 发回对话交由 36人委员会裁决并推进第二段穷举。\n"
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
    p = argparse.ArgumentParser(description="V42.1 Stage-1 12单字时刻与提示词反事实穷举回测引擎")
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
