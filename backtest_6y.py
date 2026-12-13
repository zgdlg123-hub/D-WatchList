#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.7-Stage6 · 36人委员会「纯正自家四线(V42.2)五大短板控制变量微调专项盲测引擎」
- 100% 兼容现有 .github/workflows/backtest_wide.yml（20路并发分片 + 纯标准库 --merge 合并）
- 100% 零触碰实盘文件（仅独立沙盒验证，严禁自动改动 strategy_rules.json / core_v98.py / 前端）
- 完整继承 Stage-5 全部 5 道严苛反作弊打假铁尺：
  1) 一字跌停(dt_ow) & 尾盘封跌停(dt_close) 严格锁死禁逃生；
  2) SW3/SW2 同日先冲高触发卖半后跳水收破+0.3%，按真实收盘价平后半仓 + 计额外分单摩擦；
  3) 保留当前 ST 股在 2021~2025 未戴帽期间真实历史样本（仅屏蔽历史 ±5% ST 期），零幸存者偏差；
  4) T+1 锁槽小账户严格隔日腾槽 (xd < d)，杜绝 14:55 卖钱穿越回 09:25 买新票；
  5) 主榜全员强制计入 09:30 连续竞价真实逆向抢筹滑点 (+0.30% 追涨买贵 / 砸盘零优惠) + 2x 魔鬼双倍摩擦压测！
- 五大短板单因子消融 + 15 套组合同台 PK + 4 条防过拟合自动晋级裁决 + 冠军真票交割晒单：
  1) 治 P3 拖后腿（关 P3 / 大盘健康盾 / 高 R0+距压+中小盘掐尖 / 严苛叠 C3 缩量企稳 / 2日快刀）
  2) 治 P4 空仓荒（独立深绿 K>=2 / K>=2 质量护栏 / K>=2 趋势市值护栏 / K>=1 极品单枪）
  3) 治 P1 2022 熊市微亏（非核按钮大盘盾 / 放开周五 / 买带邻域平坦度 / P1 内部 C8 静默拆层）
  4) 治 P2 2026 衰减与大面（剔 0% 平开假共振 / 市值弹性上限 / 前日炸板跌停防假共振盾 / K>=2 扩频）
  5) 治组合集中度与卖出节奏（同日同线限2槽 / 同日总新开限2槽 / SW3+3.5% vs SW3+3.0% vs SW3+2.8% vs SW2快锁 vs 混搭节奏）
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

VERSION_TAG = "V42.7_STAGE6_PURE4_WEAKNESS_TUNE_6Y"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1700"))
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "20"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
FIXED_STAGE6_REPORT = "docs/BT_V42_7_STAGE6_WEAKNESS_TUNE_6Y.txt"

FEE_1X = 0.26
FEE_STOP = 0.33
FEE_SPLIT_EXTRA = 0.08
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


def sim_exits_stage6(O, H, L, C, ma5, zt, dt_ow, dt_close, dates, t1_idx, buy_px):
    """
    Stage-6 严苛实盘退出撮合器（全部遵守 Stage-5 跌停锁死 + 同日炸回真实收盘结算 + 分单摩擦）：
    返回 8 套退出档案 × 4 字段 [r1x, r2x, xd, tag] = 32 元素数组：
      0:  sw3_std_adv   (SW3: +3.5%卖半 / 3日 / -3.0%尾 / -6.5%核 @ 09:30逆向滑点) [V42.2基线]
      4:  sw3_30_adv    (SW3_30: +3.0%提早卖半 / 3日 / -3.0%尾 / -6.5%核 @ 09:30逆向滑点)
      8:  sw3_28_adv    (SW3_28: +2.8%邻域检验 / 3日 / -3.0%尾 / -6.5%核 @ 09:30逆向滑点)
      12: sw2_35_adv    (SW2_35: +3.5%卖半 / 2日快清 / -3.0%尾 / -6.5%核 @ 09:30逆向滑点)
      16: sw2_30_adv    (SW2_30: +3.0%卖半 / 2日快清 / -3.0%尾 / -6.5%核 @ 09:30逆向滑点)
      20: sw3_tight_adv (SW3_TIGHT: +3.5%卖半 / 3日 / -2.5%紧尾 / -5.5%紧核 @ 09:30逆向滑点)
      24: e4_2d_adv     (E4_2D: 竞+2.5% / 盘+5.0% / 2日一笔清 @ 09:30逆向滑点)
      28: sw3_std_s25   (SW3_S25: 同V42.2但在09:25理想开盘价成交，供对比09:25 vs 09:30滑点)
    """
    n = len(C)

    def _e4_strict(bpx, tp=5.0, auc_tp=2.5, c_stop=-3.0, h_stop=-6.5, max_d=2):
        d = 1
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                raw = (float(C[idx]) / bpx - 1.0) * 100.0
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx], "END"
            if bool(dt_ow[idx]) and idx < n - 1:
                d += 1
                continue
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            if o_r <= h_stop:
                return round(o_r - FEE_STOP, 3), round(o_r - FEE_2X_STOP, 3), dates[idx], "竞核砍"
            if o_r >= auc_tp:
                return round(o_r - FEE_1X, 3), round(o_r - FEE_2X, 3), dates[idx], "竞高盈"
            if l_r <= h_stop:
                fill_stop = max(l_r, h_stop - 0.4) if l_r < h_stop else h_stop
                return round(fill_stop - FEE_STOP, 3), round(fill_stop - FEE_2X_STOP, 3), dates[idx], "盘中核"
            if h_r >= tp:
                px_r = max(o_r, tp)
                return round(px_r - FEE_1X, 3), round(px_r - FEE_2X, 3), dates[idx], "盘中盈"
            if c_r <= c_stop:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - FEE_STOP, 3), round(c_r - FEE_2X_STOP, 3), dates[idx], "尾盘砍"
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - FEE_1X, 3), round(c_r - FEE_2X, 3), dates[idx], "到期平"
            d += 1

    def _sw_strict(bpx, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3):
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
            eff_h = 0.3 if half_done else h_stop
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
            if (not half_done) and h_r >= split_p:
                half_done = True
                just_split = True
                half_ret = max(o_r, split_p)
            if h_r >= tp_p:
                px_r = max(o_r, tp_p)
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - FEE_1X - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X - FEE_SPLIT_EXTRA, 3), dates[idx], "骑龙满盈"
            if just_split and c_r <= 0.3:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_STOP - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X_STOP - FEE_SPLIT_EXTRA, 3), dates[idx], "同日炸回平"
            if (not half_done) and c_r <= c_stop:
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
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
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
    out = []
    out.extend(_sw_strict(adv_bpx, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3))   # 0..3: sw3_std_adv
    out.extend(_sw_strict(adv_bpx, split_p=3.0, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3))   # 4..7: sw3_30_adv
    out.extend(_sw_strict(adv_bpx, split_p=2.8, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3))   # 8..11: sw3_28_adv
    out.extend(_sw_strict(adv_bpx, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=2))   # 12..15: sw2_35_adv
    out.extend(_sw_strict(adv_bpx, split_p=3.0, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=2))   # 16..19: sw2_30_adv
    out.extend(_sw_strict(adv_bpx, split_p=3.5, tp_p=10.0, c_stop=-2.5, h_stop=-5.5, max_d=3))   # 20..23: sw3_tight_adv
    out.extend(_e4_strict(adv_bpx, tp=5.0, auc_tp=2.5, c_stop=-3.0, h_stop=-6.5, max_d=2))       # 24..27: e4_2d_adv
    out.extend(_sw_strict(buy_px, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3))    # 28..31: sw3_std_s25
    return out


def _is_calendar_earnings_window(date_s):
    """A股1月下旬(年报预告雷窗01-15~01-31) & 4月下旬(年报一季报雷窗04-15~04-30)"""
    if not date_s or len(date_s) < 10:
        return False
    md = date_s[5:10]
    return ("01-15" <= md <= "01-31") or ("04-15" <= md <= "04-30")


def scan_stock_stage6(q, df_qfq, df_raw, idx_map, peer_map, np, pd, v98, mkt_tape):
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

    # 全市场每日情绪磁带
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
    ma20_up = (~np.isnan(ma20)) & (ma20 >= np.nan_to_num(v98.ref(ma20, 5), nan=0.0) * 0.998)
    abv_ma20 = (~np.isnan(ma20)) & (C >= ma20 * 0.985)
    main_di = s["o1_di"] | (s["o2_di"] & s["o4_di"]) | (s["di_res_cnt"] >= 2)
    di5_flag = v98.count_cond(main_di, 6) >= 1
    gong_flag = s["o1_gong"] | s["o2_gong"] | s["o4_gong"]
    tu_flag = (tu_res_cnt > 0) | s["o1_tu"] | s["o2_tu"] | s["o4_tu"]
    h60_prev = v98.ref(s["h60"], 1)

    # C8 25日静默压缩基因（仅用于 P1 内部拆层检验）
    hh25_prev = np.full(n, np.nan, dtype=np.float64)
    ll25_prev = np.full(n, np.nan, dtype=np.float64)
    for k_w in range(26, n):
        hh25_prev[k_w] = float(np.max(H[k_w - 25:k_w]))
        ll25_prev[k_w] = float(np.min(L[k_w - 25:k_w]))
    c8_amp25 = np.where(ll25_prev > 0, (hh25_prev / np.maximum(ll25_prev, 0.001) - 1.0) * 100.0, 999.0)
    c8_silent_flag = (c8_amp25 <= 22.0) & (s["vr5"] >= 1.8)

    # C3 缩量企稳护盾标志（仅用于 P3 反向收紧叠加检验，绝不放宽原条件）
    c3_shield_flag = abv_ma20 & (s["vr5"] <= 0.78) & (pct_arr >= -3.0) & (pct_arr <= 2.5)

    eff_rd = s["eff_res_dist_arr"]
    pos250 = s["pos_250"]
    scr_arr = s["scr"]
    r0_v1 = s["r0_score_arr"]

    # 严格贴合 V42.2 纯正自家四线超集（仅在四线本体内部做短板微调消融，零外部污染）
    base_sup = (np.nan_to_num(avg_a20, nan=0.0) >= 5.0e7) & (A >= 4.0e7) & px25_true & (~bad_g) & (~hist_st_period)

    sup_p1 = (
        base_sup & zt_true & not_ow_true & (~prev_zt)
        & (s["gain60"] <= 25.0) & (ov05_full <= 15.0) & (s["turn"] >= 3.0) & (s["turn"] <= 10.0)
        & (eff_rd > 3.0)
    )
    sup_p2 = (
        base_sup & (~zt_true) & (real_gap_pct >= 1.0) & real_hold_prev_h
        & (C >= O * 0.98) & (pos250 <= 50.0) & (s["winner"] <= 70.0) & (ov05_full <= 12.0)
        & (s["turn"] >= 2.0) & (s["turn"] <= 8.0) & (eff_rd > 1.5) & (~gong_flag)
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
        ("P1", sup_p1, -4.5, 0.0),
        ("P2", sup_p2, -3.5, 0.0),
        ("P3", sup_p3, -2.8, -1.0),
        ("P4", sup_p4, -3.5, -1.0),
    ]

    events = []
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

            rd_v = float(eff_rd[i])
            tn_v = float(s["turn"][i])
            vr5_v = float(s["vr5"][i])
            pct_v = float(pct_arr[i])
            nf_v = float(s["net_flow"][i])
            r0_v = float(r0_v1[i])
            is_nh60 = (not math.isnan(float(h60_prev[i]))) and (c0 > float(h60_prev[i]))
            ex_res = sim_exits_stage6(O, H, L, C, ma5, zt_true, dt_ow, dt_true, dates, t1, o1)

            fbits = (
                1
                | (2 if bool(di5_flag[i]) else 0)
                | (4 if bool(gong_flag[i]) else 0)
                | (8 if bool(tu_flag[i]) else 0)
                | (16 if bool(ma20_up[i]) else 0)
                | (32 if bool(real_hold_prev_h[i]) else 0)
                | (64 if is_nh60 else 0)
                | (128 if bool(c8_silent_flag[i]) else 0)
                | (256 if bool(c3_shield_flag[i]) else 0)
                | (512 if is_loss_now else 0)
                | (1024 if is_curr_st else 0)
                | (2048 if _is_calendar_earnings_window(d_t1) else 0)
                | (4096 if bool(abv_ma20[i]) else 0)
            )

            raw_bpx = round(float(raw_open_arr[t1]), 2)
            events.append([
                pk,                                # 0
                code_s,                            # 1
                d_t0,                              # 2
                d_t1,                              # 3
                wd,                                # 4
                fbits,                             # 5
                round(op1, 2),                     # 6: T+1开盘涨幅%
                round(rd_v, 2),                    # 7: 有效距压%
                round(tn_v, 1),                    # 8: 换手%
                round(vr5_v, 2),                   # 9: 量比vr5
                round(pct_v, 2),                   # 10: T0涨幅%
                int(zt_prev90[i]),                 # 11: 近90日涨停数
                round(float(hist_mv_yi[i]), 1),    # 12: 当时真实自由流通市值(亿)
                round(r0_v, 1),                    # 13: R0战力分
                round(nf_v, 3),                    # 14: 资金净流
                raw_bpx,                           # 15: 不复权买入开盘价(元)
                ex_res,                            # 16: 32元素退出数组
            ])

    return {"bars": n, "code": code_s, "name": nm_s, "events": events}


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | V42.2纯正自家四线五大短板控制变量盲测扫描...", flush=True)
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
        code = str(q.get("code", "")).strip()
        if not (code.startswith("60") or code.startswith("00")):
            continue
        valid_q.append(q)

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
                res = scan_stock_stage6(q_i, df_q, df_r, idx_map, pmap, np, pd, v98, mkt_tape)
                if res:
                    ok_stocks += 1
                    total_bars += res["bars"]
                    name_map[res["code"]] = res["name"]
                    all_events.extend(res["events"])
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
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条事件 / {elapsed}s", flush=True)
    return out_path


# ==================== 纯标准库汇总：5 大短板单线消融 + 15 套组合 PK + 4 红线自动晋级裁决 ====================
def calc_ev_stats(evs, ret_fn):
    n = len(evs)
    if n == 0:
        return {"n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0, "tr": 0.0, "bl": 0.0, "r2526": 0.0, "pos_y": 0, "tot_y": 0, "yr_s": "-"}
    wins = 0
    s_ret = s_pos = s_neg = 0.0
    tr_n = bl_n = r25_n = 0
    tr_s = bl_s = r25_s = 0.0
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
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lo(wins, n), 1),
        "avg": round(s_ret / n, 2),
        "pf": round(pf, 2),
        "tr": round(tr_s / tr_n, 2) if tr_n > 0 else 0.0,
        "bl": round(bl_s / bl_n, 2) if bl_n > 0 else 0.0,
        "r2526": round(r25_s / r25_n, 2) if r25_n > 0 else 0.0,
        "pos_y": pos_y,
        "tot_y": tot_y,
        "yr_s": yr_s,
    }


def _fmt_ev_row(lbl, st, w_lbl=46):
    if st["n"] == 0:
        return f"{lbl:<{w_lbl}} | {'0':>5} | {'-':>11} | {'-':>6} | {'-':>5} | {'-':>6} | {'-':>7} | {'-':>6} | {'-':>4} | -"
    return (
        f"{lbl:<{w_lbl}} | {st['n']:>5} | {st['win']:>4.1f}%({st['wlo']:>4.1f}) | {st['avg']:>+6.2f} | {st['pf']:>5.2f} | "
        f"{st['tr']:>+6.2f} | {st['bl']:>+7.2f} | {st['r2526']:>+6.2f} | {st['pos_y']}/{st['tot_y']}年 | {st['yr_s']}"
    )


def sim_locked_portfolio(trades, slots=3, line_caps=None, daily_line_cap=None, daily_total_cap=None):
    """
    严格 T+1 隔日腾槽(xd < d)锁槽小账户复利仿真（支持同日同线限开 / 同日总新开上限风控）
    trades: [(ed, xd, ret_pct, prio_tuple, code, pk, meta_dict)]
    """
    if not trades:
        return {
            "tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "exec_n": 0,
            "win": 0.0, "bl_win": 0.0, "r2526": 0.0, "pos_y": "0/0", "pos_c": 0,
            "tot_y": 0, "yr_s": "-", "yearly": {}, "ledger": []
        }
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
    active = []
    ledger = []
    yr_st = {}
    yr_en = {}
    exec_n = wins = bl_n = bl_w = 0

    def _settle_one(item):
        nonlocal eq, wins, bl_n, bl_w
        xd, rp, w, c_held, pk_held, ed_held, meta = item
        eq *= (1.0 + w * (rp / 100.0))
        if rp > 0.0:
            wins += 1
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

        # 1) 早盘 09:25/09:30 开仓前：严格仅释放 xd < d 已平仓旧单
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

        # 2) 早盘选股入槽（含同日同线限开 & 同日总新开限开风控）
        free = slots - len(active)
        if free > 0 and d in by_ed:
            held_codes = {x[3] for x in active}
            line_cnt = {}
            for x in active:
                line_cnt[x[4]] = line_cnt.get(x[4], 0) + 1
            cands = [c for c in by_ed[d] if c[4] not in held_codes]
            cands.sort(key=lambda x: x[3], reverse=True)
            picked_codes = set()
            day_line_new = {}
            day_tot_new = 0
            for c in cands:
                if daily_total_cap is not None and day_tot_new >= daily_total_cap:
                    break
                if c[4] in picked_codes:
                    continue
                pk_c = c[5] if len(c) > 5 else "ALL"
                if line_cnt.get(pk_c, 0) >= caps.get(pk_c, slots):
                    continue
                if daily_line_cap is not None and day_line_new.get(pk_c, 0) >= daily_line_cap:
                    continue
                picked_codes.add(c[4])
                line_cnt[pk_c] = line_cnt.get(pk_c, 0) + 1
                day_line_new[pk_c] = day_line_new.get(pk_c, 0) + 1
                day_tot_new += 1
                meta_c = c[6] if len(c) > 6 else {}
                active.append((c[1], float(c[2]), 1.0 / slots, c[4], pk_c, c[0], meta_c))
                exec_n += 1
                if len(active) >= slots:
                    break

        # 3) 当日收盘后结算当日平仓单 (xd == d)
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
        "tot_y": len(yearly), "yr_s": yr_s, "yearly": yearly, "ledger": ledger,
    }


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
    name_map = {}
    all_evs = []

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

    # 退出收益提取器（全部为 09:30 逆向滑点严苛撮合，除最后一项 s25 对照）
    EXIT_OFF = {
        "sw3_std": 0,
        "sw3_30": 4,
        "sw3_28": 8,
        "sw2_35": 12,
        "sw2_30": 16,
        "sw3_tight": 20,
        "e4_2d": 24,
        "sw3_s25": 28,
    }
    fn_ret = lambda key: (lambda e: e[16][EXIT_OFF[key]])

    # 全市场情绪过滤器（仅用 T0 收盘已知数据，绝对零未来函数）
    def _m(e):
        return mkt_info.get(e[2], {})

    def _is_non_freeze(e):
        m = _m(e)
        return (m.get("dt", 0) < 15) and (m.get("up_r", 50.0) >= 28.0) and (m.get("ma20_r", 50.0) >= 25.0)

    def _is_non_nuke(e):
        m = _m(e)
        return (m.get("dt", 0) < 15) and (m.get("pzt_cl", 1.0) >= -0.8)

    def _is_p3_mkt_healthy(e):
        m = _m(e)
        return (m.get("dt", 0) < 12) and (m.get("ma20_r", 50.0) >= 40.0) and (m.get("up_r", 50.0) >= 35.0) and (m.get("pzt_cl", 0.0) >= 0.0)

    def _is_p2_no_bomb(e):
        m = _m(e)
        return (m.get("dt", 0) < 20) and (m.get("bomb_r", 30.0) <= 45.0)

    # ==================== 构建严格独立的共振计数 K（绝不互相偷看） ====================
    # P2 原版(09:25绿开 -3.5~0.0%，周二~五，净流>-0.25) 与 去平开版(-3.5~-0.3%)
    p2_raw_v422 = [e for e in by_pk["P2"] if (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0) and (e[14] > -0.25)]
    k_p2_v422 = {}
    for e in p2_raw_v422:
        k_p2_v422[e[3]] = k_p2_v422.get(e[3], 0) + 1

    p2_raw_noflat = [e for e in by_pk["P2"] if (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= -0.3) and (e[14] > -0.25)]
    k_p2_noflat = {}
    for e in p2_raw_noflat:
        k_p2_noflat[e[3]] = k_p2_noflat.get(e[3], 0) + 1

    # P4 严格独立深绿计数(-3.5~-1.0%，绝不偷看红开)
    k_p4_deep = {}
    for e in by_pk["P4"]:
        if -3.5 <= e[6] <= -1.0:
            k_p4_deep[e[3]] = k_p4_deep.get(e[3], 0) + 1

    # ==================== 四线基线池（100% 对齐线上 V42.2） ====================
    p2_b0 = [e for e in p2_raw_v422 if k_p2_v422.get(e[3], 0) >= 3]
    p4_b0 = [e for e in by_pk["P4"] if _is_non_freeze(e) and k_p4_deep.get(e[3], 0) >= 3]
    p1_b0 = [e for e in by_pk["P1"] if (e[4] in (1, 2, 3, 4)) and (-2.5 <= e[6] <= -1.0) and (e[7] > 5.0) and (e[11] >= 1) and (not bool(e[5] & 64))]
    p3_b0 = [e for e in by_pk["P3"] if (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0) and _is_non_nuke(e)]

    # ==================== 1. P3 短板消融候选池 ====================
    p3_mkt = [e for e in p3_b0 if _is_p3_mkt_healthy(e)]
    p3_elite = [e for e in p3_b0 if (e[13] >= 78.0) and (e[7] > 3.5) and (e[12] <= 200.0)]
    p3_mkt_elite = [e for e in p3_mkt if (e[13] >= 78.0) and (e[7] > 3.5) and (e[12] <= 200.0)]
    p3_c3_shield = [e for e in p3_b0 if bool(e[5] & 256)]
    p3_c3_mkt = [e for e in p3_mkt if bool(e[5] & 256)]
    p3_no_cal = [e for e in p3_b0 if not bool(e[5] & 2048)]

    # ==================== 2. P4 短板消融候选池 ====================
    p4_k2_raw = [e for e in by_pk["P4"] if _is_non_freeze(e) and k_p4_deep.get(e[3], 0) >= 2]
    p4_k2_qual = [e for e in p4_k2_raw if (e[13] >= 75.0) and (e[7] > 3.0) and (_m(e).get("ma20_r", 50.0) >= 32.0)]
    p4_k2_qual_lo = [e for e in p4_k2_raw if (e[13] >= 70.0) and (e[7] > 2.5) and (_m(e).get("ma20_r", 50.0) >= 30.0)]
    p4_k2_trend = [e for e in p4_k2_raw if bool(e[5] & 16) and (e[12] <= 250.0)]
    p4_k1_elite = [e for e in by_pk["P4"] if _is_non_freeze(e) and (e[13] >= 85.0) and (e[7] > 5.0) and bool(e[5] & 2)]

    # ==================== 3. P1 短板消融候选池 ====================
    p1_mkt = [e for e in p1_b0 if _is_non_nuke(e)]
    p1_all_wd = [e for e in by_pk["P1"] if (-2.5 <= e[6] <= -1.0) and (e[7] > 5.0) and (e[11] >= 1) and (not bool(e[5] & 64))]
    p1_band_32 = [e for e in by_pk["P1"] if (e[4] in (1, 2, 3, 4)) and (-3.2 <= e[6] <= -1.0) and (e[7] > 5.0) and (e[11] >= 1) and (not bool(e[5] & 64))]
    p1_band_08 = [e for e in by_pk["P1"] if (e[4] in (1, 2, 3, 4)) and (-2.5 <= e[6] <= -0.8) and (e[7] > 5.0) and (e[11] >= 1) and (not bool(e[5] & 64))]
    p1_with_c8 = [e for e in p1_b0 if bool(e[5] & 128)]
    p1_no_c8 = [e for e in p1_b0 if not bool(e[5] & 128)]

    # ==================== 4. P2 短板消融候选池 ====================
    p2_noflat_35 = [e for e in p2_b0 if e[6] <= -0.3]
    p2_noflat_strict_k = [e for e in p2_raw_noflat if k_p2_noflat.get(e[3], 0) >= 3]
    p2_noflat_30 = [e for e in p2_b0 if -3.0 <= e[6] <= -0.3]
    p2_ban_tu = [e for e in p2_b0 if not bool(e[5] & 8)]
    p2_mv250 = [e for e in p2_b0 if e[12] <= 250.0]
    p2_mv200 = [e for e in p2_b0 if e[12] <= 200.0]
    p2_nobomb = [e for e in p2_b0 if _is_p2_no_bomb(e)]
    p2_shield_all = [e for e in p2_b0 if (e[6] <= -0.3) and (e[12] <= 250.0) and _is_p2_no_bomb(e)]
    p2_shield_nomv = [e for e in p2_b0 if (e[6] <= -0.3) and _is_p2_no_bomb(e)]
    p2_k2 = [e for e in p2_raw_v422 if k_p2_v422.get(e[3], 0) >= 2]

    # ==================== 报告输出构建 ====================
    now_dt = bj_now()
    ts_slug = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_rep_name = f"docs/BT_REPORT_V42_7_STAGE6_WEAKNESS_TUNE_{ts_slug}.txt"

    lines = []
    W = 172
    lines.append("=" * W)
    lines.append(f"🔬 {VERSION_TAG} · 【纯正自家四线(V42.2)五大短板控制变量微调专项盲测报告】")
    lines.append(
        f"生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 唯一报告名：{os.path.basename(unique_rep_name)} | "
        f"分片：{len(cand_files)}片(最慢{max_elapsed:.1f}s) | 全主板(含现存ST历史还原)：{total_stocks}只 | 总K线：{total_bars:,}根"
    )
    lines.append("统一铁尺：①09:30连续竞价+0.30%逆向滑点 ②一字/尾盘跌停锁死禁卖 ③同日卖半跳水按真实收盘结算 ④锁槽严格隔日腾槽(xd<d) ⑤2x魔鬼摩擦+25~26近两年盲测一票否决")
    lines.append("=" * W)

    hdr = f"{'消融实验项 (全部统一09:30滑点+跌停锁死)':<46} | {'样本N':>5} | {'胜率(W下界)':>11} | {'单笔均%':>7} | {'PF':>5} | {'训<=23':>6} | {'盲24-26':>7} | {'近25-26':>7} | {'正年':>5} | 21-26逐年胜率(均盈)"

    # 模块一：P3 治拖后腿
    lines.append("\n🛡️ 【模块一 · 短板1消融：治 P3 拖后腿（2025年亏损 & 候选过泛）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool, ek in [
        ("P3_B0_V42.2基线 (周四五+净流>=0 · SW3)", p3_b0, "sw3_std"),
        ("P3_MKT大盘健康盾 (MA20广>=40%+涨广>=35%+昨板>=0)", p3_mkt, "sw3_std"),
        ("P3_ELITE高质量掐尖 (R0>=78+距压>3.5%+市值<=200亿)", p3_elite, "sw3_std"),
        ("P3_MKT+ELITE双盾 (大盘健康+高质量掐尖 · SW3)", p3_mkt_elite, "sw3_std"),
        ("P3_C3叠盾 (原P3不放宽+叠加C3缩量<=0.78站MA20)", p3_c3_shield, "sw3_std"),
        ("P3_C3+MKT双盾 (大盘健康+C3缩量企稳 · SW3)", p3_c3_mkt, "sw3_std"),
        ("P3_避1/4月财报雷窗 (排除01-15~31 & 04-15~30)", p3_no_cal, "sw3_std"),
        ("P3_B0改SW2快锁 (2日清仓不恋战 · +3.5%卖半)", p3_b0, "sw2_35"),
        ("P3_B0改E4_2D快刀 (2日一笔清 · 竞+2.5%/盘+5%)", p3_b0, "e4_2d"),
    ]:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool, fn_ret(ek)), w_lbl=46))
    lines.append("-" * len(hdr))

    # 模块二：P4 治空仓荒
    lines.append("\n⚡ 【模块二 · 短板2消融：治 P4 空仓荒（2023/2025年0成交 vs 堵死2021假共振）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool, ek in [
        ("P4_B0_V42.2基线 (独立深绿K>=3 · SW3)", p4_b0, "sw3_std"),
        ("P4_K2纯放宽 (独立深绿K>=2 · 无额外过滤)", p4_k2_raw, "sw3_std"),
        ("P4_K2_QUAL质检盾 (K>=2+R0>=75+距压>3%+MA20>=32%)", p4_k2_qual, "sw3_std"),
        ("P4_K2_QUAL邻域 (K>=2+R0>=70+距压>2.5%+MA20>=30%)", p4_k2_qual_lo, "sw3_std"),
        ("P4_K2_TREND趋势盾 (K>=2+MA20走平向上+市值<=250亿)", p4_k2_trend, "sw3_std"),
        ("P4_K2_QUAL改SW2快锁 (2日+3.0%卖半快速周转)", p4_k2_qual, "sw2_30"),
        ("P4_K1极品单枪 (K>=1+R0>=85+距压>5%+近底di5)", p4_k1_elite, "sw3_std"),
    ]:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool, fn_ret(ek)), w_lbl=46))
    lines.append("-" * len(hdr))

    # 模块三：P1 治 2022 熊市微亏 & 邻域 & C8 内部拆层
    lines.append("\n🗡️ 【模块三 · 短板3消融：治 P1 2022熊市微亏 + 买带邻域平坦度 + C8静默基因内部拆层】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool, ek in [
        ("P1_B0_V42.2基线 (周一~四 · -2.5~-1.0% · SW3)", p1_b0, "sw3_std"),
        ("P1_MKT避核盾 (避开跌停>=15或昨板溢价<-0.8%冰点)", p1_mkt, "sw3_std"),
        ("P1_ALL_WD放开周五 (全周作战对照)", p1_all_wd, "sw3_std"),
        ("P1_BAND邻域左扩 (-3.2%~-1.0% 平坦度验证)", p1_band_32, "sw3_std"),
        ("P1_BAND邻域右扩 (-2.5%~-0.8% 平坦度验证)", p1_band_08, "sw3_std"),
        ("P1内部拆层: 含C8静默压缩基因(25日振幅<=22%+放量)", p1_with_c8, "sw3_std"),
        ("P1内部拆层: 不含C8静默基因(常规活跃首板)", p1_no_c8, "sw3_std"),
    ]:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool, fn_ret(ek)), w_lbl=46))
    lines.append("-" * len(hdr))

    # 模块四：P2 治 2026 衰减与大面
    lines.append("\n👑 【模块四 · 短板4消融：治 P2 2026衰减与笨重周期股大面（含邻域验证）】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool, ek in [
        ("P2_B0_V42.2基线 (-3.5~0.0% · K>=3 · SW3)", p2_b0, "sw3_std"),
        ("P2_NO_FLAT去平开 (-3.5%~-0.3% 沿用原K>=3)", p2_noflat_35, "sw3_std"),
        ("P2_NO_FLAT严格独立K>=3 (-3.5%~-0.3% 独立计数)", p2_noflat_strict_k, "sw3_std"),
        ("P2_NO_FLAT邻域 (-3.0%~-0.3% 平坦度验证)", p2_noflat_30, "sw3_std"),
        ("P2_BAN_TU剔透支 (额外剔除当日[突]信号)", p2_ban_tu, "sw3_std"),
        ("P2_MV250弹性盾 (自由流通市值<=250亿)", p2_mv250, "sw3_std"),
        ("P2_MV200弹性邻域 (自由流通市值<=200亿)", p2_mv200, "sw3_std"),
        ("P2_BOMB防爆杀盾 (前日炸板率<=45%且跌停<20家)", p2_nobomb, "sw3_std"),
        ("P2_SHIELD无市值版 (去平开+防爆杀盾)", p2_shield_nomv, "sw3_std"),
        ("P2_SHIELD满配盾 (去平开+市值<=250亿+防爆杀盾)", p2_shield_all, "sw3_std"),
        ("P2_K2扩频对照 (K>=2 检验增收还是稀释)", p2_k2, "sw3_std"),
    ]:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool, fn_ret(ek)), w_lbl=46))
    lines.append("-" * len(hdr))

    # 模块五：全站 5 档卖出节奏 + 邻域平坦度 + 财报亏损/日历雷窗审计
    all_b0_evs = p2_b0 + p4_b0 + p1_b0 + p3_b0
    lines.append("\n⏱️ 【模块五 · 短板5消融：同一批V42.2四线信号在 7 档卖出节奏 & 财报亏损/1-4月雷窗下的分层真相】")
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for lbl, pool, ek in [
        ("卖出1: SW3原版 (+3.5%卖半/3日/-3.0%尾/-6.5%核)", all_b0_evs, "sw3_std"),
        ("卖出2: SW3_30提早卖半 (+3.0%卖半/3日 · 抗快轮动)", all_b0_evs, "sw3_30"),
        ("卖出3: SW3_28邻域校验 (+2.8%卖半/3日 · 防过拟合)", all_b0_evs, "sw3_28"),
        ("卖出4: SW2_35二日快锁 (+3.5%卖半/2日快腾槽)", all_b0_evs, "sw2_35"),
        ("卖出5: SW2_30二日提早 (+3.0%卖半/2日快腾槽)", all_b0_evs, "sw2_30"),
        ("卖出6: SW3_TIGHT紧损 (+3.5%卖半/3日/-2.5%/-5.5%)", all_b0_evs, "sw3_tight"),
        ("卖出7: E4_2D一笔清 (竞+2.5%/盘+5.0%/2日)", all_b0_evs, "e4_2d"),
        ("滑点对照: SW3原版 @ 09:25理想开盘价 (无09:30滑点)", all_b0_evs, "sw3_s25"),
        ("分层审计: 正常盈利股 (非亏损 · SW3_09:30)", [e for e in all_b0_evs if not bool(e[5] & 512)], "sw3_std"),
        ("分层审计: ⚠️财报亏损股 (warn_only · SW3_09:30)", [e for e in all_b0_evs if bool(e[5] & 512)], "sw3_std"),
        ("日历审计: 常规月份 (非1/4月下旬 · SW3_09:30)", [e for e in all_b0_evs if not bool(e[5] & 2048)], "sw3_std"),
        ("日历审计: 1/4月下旬财报暴雷窗 (01/04月15~31日)", [e for e in all_b0_evs if bool(e[5] & 2048)], "sw3_std"),
    ]:
        lines.append(_fmt_ev_row(lbl, calc_ev_stats(pool, fn_ret(ek)), w_lbl=46))
    lines.append("-" * len(hdr))

    # ==================== 模块六：16 套组合 T+1 严格隔日腾槽总决赛 ====================
    def _mk_tr(evs, pk_tag, prio_num, ex_key="sw3_std", use_2x=False):
        off = EXIT_OFF[ex_key]
        out = []
        for e in evs:
            ex = e[16]
            rp = ex[off + 1] if use_2x else ex[off]
            xd = ex[off + 2]
            tag = ex[off + 3]
            di_bonus = 1.5 if bool(e[5] & 2) else 0.0
            sc = round(float(e[13]) + di_bonus, 2)
            meta = {
                "nm": name_map.get(e[1], ""),
                "t0": e[2],
                "op": e[6],
                "bpx": e[15],
                "mv": e[12],
                "rd": e[7],
                "r0": e[13],
                "tag": tag,
                "loss": bool(e[5] & 512),
                "curr_st": bool(e[5] & 1024),
            }
            out.append((e[3], xd, rp, (prio_num, sc), e[1], pk_tag, meta))
        return out

    def _build_combo(p2_s, p4_s, p1_s, p3_s, ex_main="sw3_std", ex_sub=None, use_2x=False):
        es = ex_sub or ex_main
        tr = []
        tr.extend(_mk_tr(p2_s, "P2跳空", 95, ex_main, use_2x))
        tr.extend(_mk_tr(p4_s, "P4起势", 88, es, use_2x))
        tr.extend(_mk_tr(p1_s, "P1首板", 82, ex_main, use_2x))
        if p3_s:
            tr.extend(_mk_tr(p3_s, "P3钻石", 65, es, use_2x))
        return tr

    # (id, title, p2, p4, p1, p3, ex_main, ex_sub, line_caps, daily_line_cap, daily_total_cap)
    combo_specs = [
        ("B0",  "B0_V42.2现行基线 (P2>P4_K3>P1>P3限1槽 · SW3原版)",        p2_b0,          p4_b0,      p1_b0,  p3_b0,        "sw3_std", None,     {"P3钻石": 1}, None, None),
        ("T1",  "T1_单调: 关P3纯三剑 (P2>P4_K3>P1 · SW3原版)",              p2_b0,          p4_b0,      p1_b0,  [],           "sw3_std", None,     None,          None, None),
        ("T2",  "T2_单调: P3升级大盘健康+掐尖盾 (限1槽 · SW3)",              p2_b0,          p4_b0,      p1_b0,  p3_mkt_elite, "sw3_std", None,     {"P3钻石": 1}, None, None),
        ("T3",  "T3_单调: P3反向叠C3缩量企稳盾 (限1槽 · SW3)",              p2_b0,          p4_b0,      p1_b0,  p3_c3_shield, "sw3_std", None,     {"P3钻石": 1}, None, None),
        ("T4",  "T4_单调: P4升级K>=2质量护栏 (治23/25空仓荒 · SW3)",         p2_b0,          p4_k2_qual, p1_b0,  p3_b0,        "sw3_std", None,     {"P3钻石": 1}, None, None),
        ("T5",  "T5_单调: P1升级避核按钮大盘盾 (治22熊市微亏 · SW3)",        p2_b0,          p4_b0,      p1_mkt, p3_b0,        "sw3_std", None,     {"P3钻石": 1}, None, None),
        ("T6",  "T6_单调: P2升级防大面满配盾 (去平开+<=250亿+防炸板)",       p2_shield_all,  p4_b0,      p1_b0,  p3_b0,        "sw3_std", None,     {"P3钻石": 1}, None, None),
        ("T7",  "T7_单调: 组合分散风控 (同日同线限2槽+同日总新开限2槽)",      p2_b0,          p4_b0,      p1_b0,  p3_b0,        "sw3_std", None,     {"P3钻石": 1}, 2,    2),
        ("T8",  "T8_单调: 全线提早卖半 SW3_30 (+3.0%卖半保本/3日)",         p2_b0,          p4_b0,      p1_b0,  p3_b0,        "sw3_30",  None,     {"P3钻石": 1}, None, None),
        ("T9",  "T9_单调: 混搭卖出节奏 (P2/P1用SW3_30 + P4/P3用SW2_30)",    p2_b0,          p4_b0,      p1_b0,  p3_b0,        "sw3_30",  "sw2_30", {"P3钻石": 1}, None, None),
        ("T10", "T10_协同: 纯三剑精锐 (P2盾+P4_K2质检+P1盾 · 关P3 · 同日限2)", p2_shield_all,  p4_k2_qual, p1_mkt, [],           "sw3_std", None,     None,          2,    2),
        ("T11", "T11_协同: 四线精锐SW3 (P2盾+P4_K2质检+P1盾+P3双盾 · 限2)",   p2_shield_all,  p4_k2_qual, p1_mkt, p3_mkt_elite, "sw3_std", None,     {"P3钻石": 1}, 2,    2),
        ("T12", "T12_协同: 四线精锐SW3_30 (同T11 + 提早3.0%卖半保本)",       p2_shield_all,  p4_k2_qual, p1_mkt, p3_mkt_elite, "sw3_30",  None,     {"P3钻石": 1}, 2,    2),
        ("T13", "T13_协同: 四线精锐混搭快锁 (P2/P1_SW3_30 + P4/P3_SW2_30)", p2_shield_all,  p4_k2_qual, p1_mkt, p3_mkt_elite, "sw3_30",  "sw2_30", {"P3钻石": 1}, 2,    2),
        ("T14", "T14_协同: 纯三剑精锐SW3_30 (同T10 + 提早3.0%卖半)",         p2_shield_all,  p4_k2_qual, p1_mkt, [],           "sw3_30",  None,     None,          2,    2),
        ("T15", "T15_稳健邻域验真 (同T12去掉市值<=250亿限制 · 验无单参过拟合)", p2_shield_nomv, p4_k2_qual, p1_mkt, p3_mkt,       "sw3_30",  None,     {"P3钻石": 1}, 2,    2),
    ]

    lines.append("\n🏆 【模块六 · 16 套组合 T+1 严格隔日腾槽(xd<d) × 09:30逆向滑点 × 2x魔鬼摩擦 6年真实小账户总决选】")
    results_map = {}
    for cid, title, p2_s, p4_s, p1_s, p3_s, ex_m, ex_s, lcaps, dl_cap, dt_cap in combo_specs:
        tr_1x = _build_combo(p2_s, p4_s, p1_s, p3_s, ex_m, ex_s, use_2x=False)
        tr_2x = _build_combo(p2_s, p4_s, p1_s, p3_s, ex_m, ex_s, use_2x=True)
        r3 = sim_locked_portfolio(tr_1x, slots=3, line_caps=lcaps, daily_line_cap=dl_cap, daily_total_cap=dt_cap)
        r2 = sim_locked_portfolio(tr_1x, slots=2, line_caps=lcaps, daily_line_cap=dl_cap, daily_total_cap=dt_cap)
        r3_2x = sim_locked_portfolio(tr_2x, slots=3, line_caps=lcaps, daily_line_cap=dl_cap, daily_total_cap=dt_cap)
        results_map[cid] = {"title": title, "r3": r3, "r2": r2, "r3_2x": r3_2x}
        lines.append(
            f"• {title}\n"
            f"   ├─ 3仓实盘: 成交{r3['exec_n']:>3}笔 | 实胜 {r3['win']:>5.1f}% (盲24-26胜 {r3['bl_win']:>5.1f}%) | "
            f"6年净赚 {r3['tot']:>+7.1f}% (年化{r3['ann']:>+5.1f}% · 回撤{r3['dd']:>+5.1f}% · 卡玛{r3['calmar']:>5.2f} · {r3['pos_y']}正 · 近25-26:{r3['r2526']:>+6.1f}%)\n"
            f"   ├─ 2仓实盘: 成交{r2['exec_n']:>3}笔 | 实胜 {r2['win']:>5.1f}% | 6年净赚 {r2['tot']:>+7.1f}% (回撤{r2['dd']:>+5.1f}% · 卡玛{r2['calmar']:>5.2f}) "
            f"|| 2x魔鬼摩擦3仓: {r3_2x['tot']:>+7.1f}% (回撤{r3_2x['dd']:>+5.1f}% · {r3_2x['pos_y']}正)\n"
            f"   └─ 3仓逐年: {r3['yr_s']}"
        )

    # ==================== 模块七：4 条防过拟合自动晋级红线裁决 ====================
    b0 = results_map["B0"]
    b0_r3, b0_2x = b0["r3"], b0["r3_2x"]
    lines.append("\n⚖️ 【模块七 · 25号组合数学官 × 14号盲测官：4 条一票否决晋级红线自动裁决表】")
    lines.append(
        f"基线标杆 B0 (V42.2现行)：3仓总盈 {b0_r3['tot']:+.1f}% | 最大回撤 {b0_r3['dd']:+.1f}% | 卡玛 {b0_r3['calmar']:.2f} | "
        f"盲测胜率 {b0_r3['bl_win']:.1f}% | 近25-26两年 {b0_r3['r2526']:+.1f}% | 2x摩擦3仓 {b0_2x['tot']:+.1f}% | 正年 {b0_r3['pos_y']}"
    )
    g_hdr = f"{'编号':<4} | {'候选方案简称':<40} | {'G1收益&卡玛&回撤':<16} | {'G2近两年&盲测':<14} | {'G3_2x摩擦&6/6正':<16} | {'综合判定'}"
    lines.append(g_hdr)
    lines.append("-" * len(g_hdr))

    qualified = []
    for cid, title, *_ in combo_specs:
        if cid == "B0":
            continue
        it = results_map[cid]
        r3, r2x = it["r3"], it["r3_2x"]
        g1 = (r3["tot"] > b0_r3["tot"]) and (r3["calmar"] > b0_r3["calmar"]) and (r3["dd"] >= b0_r3["dd"] - 1.5)
        g2 = (r3["r2526"] > b0_r3["r2526"]) and (r3["bl_win"] >= b0_r3["bl_win"] - 1.0)
        g3 = (r2x["tot"] > b0_2x["tot"]) and (r3["pos_c"] >= b0_r3["pos_c"])
        ok_all = g1 and g2 and g3
        if ok_all:
            qualified.append((cid, it))
        lines.append(
            f"{cid:<4} | {title[:38]:<40} | {'✅PASS' if g1 else '❌FAIL':<16} | "
            f"{'✅PASS' if g2 else '❌FAIL':<14} | {'✅PASS' if g3 else '❌FAIL':<16} | "
            f"{'🏆 达标晋级候选' if ok_all else '⛔ 淘汰(不如基线/欠稳)'}"
        )

    lines.append("-" * len(g_hdr))
    best_cid = "B0"
    if qualified:
        qualified.sort(key=lambda x: (x[1]["r3"]["calmar"], x[1]["r3"]["tot"]), reverse=True)
        best_cid = qualified[0][0]
        bm = qualified[0][1]
        lines.append(
            f"👑 【自动裁决结论】：共 {len(qualified)} 套方案通过全部严苛红线！综合最优晋级冠军 -> {bm['title']}\n"
            f"   └─ 相对 V42.2 基线 B0 净提升：3仓总盈 {b0_r3['tot']:+.1f}% -> {bm['r3']['tot']:+.1f}% | "
            f"最大回撤 {b0_r3['dd']:+.1f}% -> {bm['r3']['dd']:+.1f}% | 卡玛 {b0_r3['calmar']:.2f} -> {bm['r3']['calmar']:.2f} | "
            f"近25-26两年 {b0_r3['r2526']:+.1f}% -> {bm['r3']['r2526']:+.1f}% | 2x摩擦 {b0_2x['tot']:+.1f}% -> {bm['r3_2x']['tot']:+.1f}%"
        )
    else:
        lines.append("🛡️ 【自动裁决结论】：本轮所有微调均未在「收益×卡玛×近两年盲测×2x摩擦」四重红线下同时打赢 V42.2 基线 -> 建议坚守 V42.2 原封不动！")

    # ==================== 模块八：冠军方案真实股票交割单晒单（最近40笔 + 历史最惨10笔） ====================
    show_cid = best_cid
    show_ledger = results_map[show_cid]["r3"]["ledger"]
    if show_ledger:
        lines.append(f"\n📜 【模块八 · 冠军方案 [{show_cid}] 真实股票交割单全透明抽检（严苛SW+09:30逆向滑点+严格隔日腾槽）】")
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
    lines.append(f"✅ 【Stage-6 纯正自家四线短板微调专项盲测】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！把这份真账发回对话框，我们按铁证决定是否小步精调 V42.2！")
    report_txt = "\n".join(lines) + "\n"

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE6_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    bm_sum = results_map[best_cid]
    summary_txt = (
        f"## 🔬 {VERSION_TAG} · 纯正自家四线(V42.2)五大短板控制变量微调盲测摘要\n"
        f"- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`\n"
        f"- 生成时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')} | 分片：{len(cand_files)} 片(最慢 {max_elapsed:.1f}s) | 全主板(含ST还原)：{total_stocks} 只 | 日K：{total_bars:,} 根\n"
        f"- V42.2 基线 B0：3仓 {b0_r3['tot']:+.1f}% | 回撤 {b0_r3['dd']:+.1f}% | 卡玛 {b0_r3['calmar']:.2f} | 近25-26 {b0_r3['r2526']:+.1f}% | 2x摩擦 {b0_2x['tot']:+.1f}%\n"
        f"- 最优裁决 [{best_cid}]：3仓 {bm_sum['r3']['tot']:+.1f}% | 回撤 {bm_sum['r3']['dd']:+.1f}% | 卡玛 {bm_sum['r3']['calmar']:.2f} | 近25-26 {bm_sum['r3']['r2526']:+.1f}% | 2x摩擦 {bm_sum['r3_2x']['tot']:+.1f}%\n"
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
    p = argparse.ArgumentParser(description="V42.7 Stage-6 纯正自家四线五大短板控制变量微调专项盲测引擎")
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
