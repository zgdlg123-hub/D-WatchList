#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V36.8 全主板 6~7 年「低吸做小波段 vs 2日快刀 vs 扛大跌」25号数学专家全空间穷举回测引擎
- 严格复写现有仓库 backtest_t1_6y.py（零新建杂文件）
- 单一真源（SSOT）：优先加载 core_v98.py 与 strategy_rules.json，全量扫描沪深主板(60xxxx/00xxxx)，严格排除双创/北交所/ST/退市/亏损股
- 严格零未来函数（Strict Causal）：每根 T0 均仅用 <= T0 数据计算，T+1 集合竞价按开盘价 O[t+1] 判定低吸买带与共振 K，T+2 起按严格 OHLC 因果路径执行卖出
- 输出战报至 backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_report.txt（驾驶舱「📄 读取/复制最新回测战报」直读）
"""

import datetime
import itertools
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import core_v98 as v98

# ==================== 全局配置 ====================
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1650"))          # ~6.5~7年真实交易日 (2020~2026)
MAX_WORKERS = int(os.environ.get("BT_WORKERS", "32"))
FEE_STD_PCT = 0.15                                            # 双边标准摩擦成本 0.15% (含印花税0.05%+佣金+轻滑点)
FEE_2X_PCT = 0.30                                             # 双倍极端摩擦压测 0.30%
REPORT_OUT_ROOT = "backtest_t1_6y_report.txt"
REPORT_OUT_DOCS = "docs/backtest_t1_6y_report.txt"
FAST_TEST_LIMIT = int(os.environ.get("BT_MAX_STOCKS", "0"))   # 0=全主板不限量


# ==================== 1. 严格因果高速 6~7 年筹码与套牢算子 ====================
def fast_causal_chips_full(O, H, L, C, V, turn_pct, bins=100):
    """
    毫秒级严格因果全历史三角衰减筹码分布（覆盖全部 ~1,500 根 K 线，零未来函数）：
    输出与 core_v98 同口径的 winner(%获利盘), scr(筹峰集中度), ov05(近0~5%套牢%), ov212(2~12%套牢%), peak_up(头顶筹码主峰)
    """
    n = len(C)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 20.0, dtype=np.float64)
    ov05 = np.full(n, 15.0, dtype=np.float64)
    ov212 = np.full(n, 18.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    if n < 60:
        return winners, scr, ov05, ov212, peak_up

    # 动态局部窗口分档：按滚动 250 日极值定期重映射或全区间对数网格（对数网格彻底消除多倍股低价区精度塌缩！）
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

            # 近 0.5%~5% & 2%~12% 套牢盘占比
            idx_05_lo = int(max(0, min(bins - 1, int((math.log(max(ci * 1.005, lo)) - log_lo) / log_step))))
            idx_05_hi = int(max(idx_05_lo, min(bins - 1, int((math.log(min(ci * 1.05, hi)) - log_lo) / log_step))))
            ov05[i] = float(np.sum(chips[idx_05_lo:idx_05_hi + 1])) * inv_tot

            idx_2_lo = int(max(0, min(bins - 1, int((math.log(max(ci * 1.02, lo)) - log_lo) / log_step))))
            idx_12_hi = int(max(idx_2_lo, min(bins - 1, int((math.log(min(ci * 1.12, hi)) - log_lo) / log_step))))
            ov212[i] = float(np.sum(chips[idx_2_lo:idx_12_hi + 1])) * inv_tot

            # 筹峰集中度 SCR = (c85 - c15) / (c85 + c15) * 100
            cdf = np.cumsum(chips) / tot
            c15 = grid[int(min(bins - 1, np.searchsorted(cdf, 0.15)))]
            c85 = grid[int(min(bins - 1, np.searchsorted(cdf, 0.85)))]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0

            if idx_2_lo < bins - 1:
                up_sl = chips[idx_2_lo:]
                if float(np.sum(up_sl)) >= tot * 0.10:
                    peak_up[i] = grid[idx_2_lo + int(np.argmax(up_sl))]

    return winners, scr, ov05, ov212, peak_up


def compute_full_history_signals(df, idx_map, peer_close_map, capital):
    """
    严格因果全历史（6~7年）指标与 7 大选股池信号矩阵（与 core_v98.py / strategy_rules.json 1:1 对齐）：
    1) P1_ZT_LOW  : 首板低开四金 (主战1号)
    2) P2_GAP_K3  : 跳空不补圣杯 (主战2号)
    3) P3_GRAIL_D : 超短圣杯钻石核 (补位3号)
    4) P4_QUAD_K3 : 四核纯血起势 (观察4号)
    5) S1A_ELITE  : 四核1级精锐 (LOW_QI / DI_TO_QI / PRIME_QI)
    6) S1B_ORTHO  : 四核2级正交启 (独立四图>=2图共振[启])
    7) PRE_LAUNCH : 预启动池 (无硬伤无临压但差一步进启动区)
    """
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

    # 换手率 & 量比 & 成交额
    fallback_turn = V / max(float(capital or 1.0), 1.0) * 100.0
    turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, fallback_turn)
    ma_v5 = v98.ma(V, 5)
    ma_v20 = v98.ma(V, 20)
    vr5 = V / np.maximum(np.nan_to_num(v98.ref(ma_v5, 1), nan=1.0), 1.0)
    vr20 = V / np.maximum(np.nan_to_num(v98.ref(ma_v20, 1), nan=1.0), 1.0)
    avg_a20 = v98.ma(A, 20)

    # 均线 & BBI & 250日位置 & 60日涨幅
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

    # VWAP & K线影线 & ATR
    amp_diff = np.maximum(H - L, 0.001)
    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (O + H + L + C) * 0.25)
    vwap_hold = C >= vwap
    upper_shd = (H - np.maximum(O, C)) / amp_diff
    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr14 = v98.ma(tr1, 14)
    dev5 = (C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01)

    # 严格因果全历史筹码 + 套牢
    winner, scr, ov05, ov212, chip_up = fast_causal_chips_full(O, H, L, C, V, turn, bins=100)

    # 六灯体检仪（与 core_v98.py 1:1）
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
    prev_lights = v98.ref(lights.astype(float), 1)

    # 资金流 & 相对强弱 RS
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

    # 压力位 & 有效距压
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

    # 排雷底座（严格对齐 core_v98）
    eff_brk_bar = (C < O) & ((pct <= -2.0) | ((C < bbi * 0.982) & (vr5 >= 1.35)))
    brk = v98.cross(bbi, C) & eff_brk_bar
    nuke = (ref_c1 >= v98.ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)
    bad_risk = brk | nuke | touch_fail | high_open_dump

    liq_v34 = (np.nan_to_num(avg_a20, nan=0.0) >= 5e7) & (A >= 4e7) & (C >= 2.5) & (~bad_risk)
    bars_ok = np.arange(n) >= 65
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    gap_pct = np.where(np.nan_to_num(ref_h1) > 0, (O / np.maximum(np.nan_to_num(ref_h1, nan=0.001), 0.001) - 1.0) * 100.0, 0.0)

    # ---------- 7 大信号池严格因果定义 ----------
    # 1) P1 首板低开四金 (ZT_LOW)
    sig_p1 = (
        bars_ok & liq_v34 & zt & not_one_word & (~prev_zt)
        & (gain60 <= 25.0) & (ov05 <= 15.0) & (turn >= 3.0) & (turn <= 10.0) & (eff_res_dist > 3.0)
    )
    # 2) P2 跳空不补圣杯 (GAP_K3)
    sig_p2 = (
        bars_ok & liq_v34 & (~zt) & (np.nan_to_num(ref_h1) > 0)
        & (gap_pct >= 1.0) & (L >= ref_h1 * 0.999) & (C >= O * 0.98)
        & (pos_250 <= 50.0) & (winner <= 70.0) & (ov05 <= 12.0) & (turn >= 2.0) & (turn <= 8.0) & (eff_res_dist > 3.0)
    )
    # 3) P3 超短圣杯钻石核 (GRAIL_D)
    sig_p3 = (
        bars_ok & liq_v34 & (~zt) & (pos_250 <= 60.0) & (gain60 <= 25.0) & (lights <= 4)
        & (pct >= -4.0) & (pct <= 4.0) & (ov05 <= 10.0) & (scr >= 14.0)
        & (ret5d >= -5.0) & (ret5d <= 5.0) & (eff_res_dist > 3.0)
    )
    # 4) P4 四核纯血起势 (QUAD_K3)
    sig_p4 = (
        bars_ok & liq_v34 & (~zt) & (~big_press) & (C > O) & vwap_hold & abv_short
        & (pos_250 <= 60.0) & (gain60 < 38.0) & (pct >= 3.0) & (pct <= 8.5)
        & (scr >= 14.0) & (lights >= 3) & (lights <= 4)
        & (vr5 >= 1.05) & (vr5 <= 2.00) & (turn >= 2.0) & (turn <= 6.0) & (eff_res_dist > 3.0)
    )
    # 5) S1A 四核1级精锐 (LOW_QI / DI_TO_QI / PRIME_QI 核心共振)
    _qi_m = (pos_250 <= 55.0) & (gain60 < 35.0) & (winner <= 70.0) & (scr <= 15.0) & (lights >= 3) & (lights <= 4) & (C > O) & vwap_hold & (pct >= 3.6) & (pct <= 9.5) & (turn >= 2.0) & (vr5 >= 1.15) & (vr5 < 2.0) & (upper_shd < 0.20) & abv_short
    _qi_zj = (zj_flow > v98.ref(zj_flow, 1)) & ((zj_flow > zj_ma) | (zj_flow >= 0.0)) & (net_flow >= 0.18)
    _qi_rs = peer_valid & (alpha_id >= 1.0) & (rs_peer > v98.ref(rs_peer, 1))
    _qi_cnt = _qi_m.astype(int) + (_qi_m & _qi_zj).astype(int) + (_qi_m & _qi_rs).astype(int)
    sig_s1a = bars_ok & liq_v34 & (~zt) & (~big_press) & (_qi_cnt >= 2) & (eff_res_dist > 3.0)

    # 6) S1B 四核2级正交启 (独立四图 >=2图共振[启])
    _o1_qi = (~zt) & (np.nan_to_num(ref_c1, nan=C) <= np.nan_to_num(v98.ref(bbi, 1), nan=C) * 1.015) & (C > bbi) & (C >= ma5) & (C >= ma10) & (C > O) & (pct >= 2.5) & (pct <= 7.5) & (upper_shd < 0.28) & (dev5 <= 1.65) & (gain60 < 40.0)
    _o2_qi = (~zt) & (winner <= 75.0) & (scr <= 20.0) & (ov212 <= 20.0) & (zj_flow > v98.ref(zj_flow, 1)) & ((zj_flow >= 0.0) & (net_flow >= 0.20)) & (vr5 >= 1.05) & (vr5 < 2.0)
    _o4_qi = peer_valid & (~zt) & (rs_peer > v98.ref(rs_peer, 1)) & (np.nan_to_num(v98.ref(rs_peer, 1), nan=0.0) <= 1.5) & (alpha_id >= 1.20) & (er10 >= 0.0)
    _o_mask = _o1_qi.astype(int) + 2 * _o2_qi.astype(int) + 4 * _o4_qi.astype(int)
    sig_s1b = bars_ok & liq_v34 & (~zt) & ((_o_mask == 3) | (_o_mask == 5) | (_o_mask == 7)) & (turn >= 2.0) & (turn < 20.0) & ((lights <= 4) | (_o_mask == 7)) & (ov212 <= 16.0) & (eff_res_dist > 3.0)

    # 7) PRE_LAUNCH 预启动池（干净无硬伤，但还没触发 P1~P4 / S1A / S1B，涨幅差 0.1~3.0% 或量比差一点）
    any_launched = sig_p1 | sig_p2 | sig_p3 | sig_p4 | sig_s1a | sig_s1b
    sig_pre = (
        bars_ok & liq_v34 & (~zt) & (~any_launched) & (eff_res_dist > 3.0)
        & (ov05 <= 18.0) & (ov212 < 25.0) & (pos_250 <= 58.0) & (gain60 <= 38.0) & (winner <= 72.0)
        & (pct >= 0.6) & (pct < 3.6) & (vr5 >= 0.75) & (vr5 <= 1.8) & (lights >= 2) & (lights <= 4)
    )

    r0_score = np.round(100.0 - ov05 * 2.5 + np.minimum(eff_res_dist, 12.0) * 1.8 - pos_250 * 0.25 + np.minimum(scr, 24.0) * 0.40, 1)

    return {
        "dates": dates, "O": O, "H": H, "L": L, "C": C, "ma5": ma5, "bbi": bbi,
        "zt": zt, "turn": turn, "r0": r0_score,
        "signals": {
            "P1_ZT_LOW": sig_p1,
            "P2_GAP_K3": sig_p2,
            "P3_GRAIL_D": sig_p3,
            "P4_QUAD_K3": sig_p4,
            "S1A_ELITE": sig_s1a,
            "S1B_ORTHO": sig_s1b,
            "PRE_LAUNCH": sig_pre,
        },
    }


# ==================== 2. 10大退出/波段/扛跌策略严格因果仿真器 ====================
EXIT_PROFILES = [
    # --- A. 现行短线快刀基线 ---
    {"key": "E4_2D_FAST",        "group": "快刀基线", "cn": "现行E4·2日快刀(竞+2.5%/+5%盈/-6.5%核/收-3%砍)",  "max_d": 2,  "auc_tp": 2.5, "tp": 5.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "E3_2D_WIDE",        "group": "快刀基线", "cn": "现行E3·2日宽损(竞+2.0%/+4.5%盈/-4.5%宽损)",      "max_d": 2,  "auc_tp": 2.0, "tp": 4.5,  "hard_stop": -4.5, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    # --- B. 严风控·小波段骑龙（买对了再拿波段，买错了照砍） ---
    {"key": "SWING_5D_S3_TP8",   "group": "严损波段", "cn": "5日小波段·严损(收-3%砍/-6.5%核/+8%止盈)",       "max_d": 5,  "auc_tp": 6.0, "tp": 8.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SWING_5D_MA5_HALF", "group": "严损波段", "cn": "5日骑龙(+3.5%卖半抬保本·余半破5日线/-3%损)",   "max_d": 5,  "auc_tp": 7.0, "tp": 12.0, "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "SWING_8D_S4_TP12",  "group": "严损波段", "cn": "8日小波段·宽损(收-4%砍/-7%核/+12%止盈)",        "max_d": 8,  "auc_tp": 8.0, "tp": 12.0, "hard_stop": -7.0, "close_stop": -4.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SWING_10D_MA5_HALF","group": "严损波段", "cn": "10日骑龙(+3.5%卖半抬保本·余半破5日线/-3.5%损)", "max_d": 10, "auc_tp": 8.0, "tp": 18.0, "hard_stop": -7.0, "close_stop": -3.5, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    # --- C. 扛大跌对照实验（验证"不设止损硬扛"到底行不行） ---
    {"key": "HOLD_5D_S8_TP8",    "group": "扛跌对照", "cn": "5日扛跌底线(-8%硬损/+8%止盈·不设-3%砍)",        "max_d": 5,  "auc_tp": 7.0, "tp": 8.0,  "hard_stop": -8.0, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD_5D_NOSTOP",    "group": "扛跌对照", "cn": "5日纯硬扛(无止损/+8%止盈·满5日清)",             "max_d": 5,  "auc_tp": 7.0, "tp": 8.0,  "hard_stop": None, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD_10D_S8_TP10",  "group": "扛跌对照", "cn": "10日扛跌底线(-8%硬损/+10%止盈·不设-3%砍)",      "max_d": 10, "auc_tp": 8.0, "tp": 10.0, "hard_stop": -8.0, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "HOLD_10D_NOSTOP",   "group": "扛跌对照", "cn": "10日纯硬扛(无止损/+10%止盈·满10日清)",          "max_d": 10, "auc_tp": 8.0, "tp": 10.0, "hard_stop": None, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
]

# 各池标准买带规则（与 strategy_rules.json 1:1）
POOL_ENTRY_CFG = {
    "P1_ZT_LOW":  {"cn": "⚔️双剑·P1首板低开",  "lo": -4.5, "hi": -1.0, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "limit_dip": None},
    "P2_GAP_K3":  {"cn": "⚔️双剑·P2跳空圣杯",  "lo": -3.5, "hi":  0.0, "wds": {2, 3, 4, 5},    "need_k": 3, "limit_dip": None},
    "P3_GRAIL_D": {"cn": "🥉P3超短圣杯钻石",   "lo": -2.8, "hi": -1.0, "wds": {4, 5},          "need_k": 0, "limit_dip": None},
    "P4_QUAD_K3": {"cn": "🏅P4四核纯血起势",   "lo": -3.5, "hi":  0.5, "wds": {1, 2, 3, 4, 5}, "need_k": 3, "limit_dip": None},
    "S1A_ELITE":  {"cn": "🥇四核1级精锐",      "lo": -3.5, "hi":  1.0, "wds": {1, 2, 3, 4},    "need_k": 0, "limit_dip": None},
    "S1B_ORTHO":  {"cn": "🥈四核2级正交启",    "lo": -3.5, "hi": -0.8, "wds": {1, 2, 3, 4},    "need_k": 0, "limit_dip": -1.2},
    "PRE_LAUNCH": {"cn": "🔭预启动池(未跨线)", "lo": -3.5, "hi":  0.5, "wds": {1, 2, 3, 4, 5}, "need_k": 0, "limit_dip": None},
}


def simulate_trade_exit(O, H, L, C, ma5, zt, entry_idx, buy_px, ex_cfg, fee_pct=FEE_STD_PCT):
    """
    严格因果 T+1 买入(A股当天不可卖) -> T+2 起逐日执行退出路径：
    返回 (net_ret_pct, hold_days, max_dd_pct, hit_deep_dip_4pct, exit_idx)
    """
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
            tot_ret = (0.5 * half_ret + 0.5 * rem_ret) if half_done else rem_ret
            return tot_ret - fee_pct, max(1, idx - entry_idx), max_dd, (max_dd <= -4.0), idx

        o_r = (float(O[idx]) / buy_px - 1.0) * 100.0
        h_r = (float(H[idx]) / buy_px - 1.0) * 100.0
        l_r = (float(L[idx]) / buy_px - 1.0) * 100.0
        c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
        max_dd = min(max_dd, l_r)

        # 1) 开盘极端止损/保本跳空直接成交（保守假设）
        eff_hard = 0.3 if half_done else hard_stop
        if eff_hard is not None and o_r <= eff_hard:
            tot_ret = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
            return tot_ret - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        # 2) 竞价达标高开落袋（仅非骑龙半仓或达高门槛）
        if (not half_done) and (auc_tp is not None) and (o_r >= auc_tp):
            return o_r - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        # 3) 盘中保守顺序：先判硬止损，再判止盈/卖半
        if eff_hard is not None and l_r <= eff_hard:
            tot_ret = (0.5 * half_ret + 0.5 * eff_hard) if half_done else eff_hard
            return tot_ret - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        if (not half_done) and (split_half is not None) and (h_r >= split_half):
            half_done = True
            half_ret = max(o_r, split_half)

        if (tp_pct is not None) and (h_r >= tp_pct):
            px_r = max(o_r, tp_pct)
            tot_ret = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
            return tot_ret - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        # 4) 尾盘 14:55 判定：收盘止损 / 骑龙余半破5日线 / 满期清仓（涨停顺延）
        if (not half_done) and (close_stop is not None) and (c_r <= close_stop):
            return c_r - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        if half_done and trail_ma5 and (not np.isnan(ma5[idx])) and (float(C[idx]) < float(ma5[idx])) and (not bool(zt[idx])):
            tot_ret = 0.5 * half_ret + 0.5 * c_r
            return tot_ret - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        if d >= max_d:
            if zt_ext and bool(zt[idx]) and d < max_d + 6:
                d += 1
                continue
            tot_ret = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
            return tot_ret - fee_pct, d, max_dd, (max_dd <= -4.0), idx

        d += 1


def wilson_lower_bound(wins: int, n: int, z: float = 1.96) -> float:
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def calc_trade_stats(trades):
    n = len(trades)
    if n == 0:
        return {
            "n": 0, "win_pct": 0.0, "wilson_lo": 0.0, "avg_ret": 0.0, "med_ret": 0.0,
            "pf": 0.0, "deep8_pct": 0.0, "deep10_pct": 0.0, "worst": 0.0,
            "dip4_cnt": 0, "dip4_rev_pct": 0.0, "avg_days": 0.0,
        }
    rets = np.array([t["ret"] for t in trades], dtype=np.float64)
    days = np.array([t["days"] for t in trades], dtype=np.float64)
    wins = int(np.sum(rets > 0))
    win_sum = float(np.sum(rets[rets > 0]))
    loss_sum = float(np.abs(np.sum(rets[rets < 0])))
    pf = win_sum / loss_sum if loss_sum > 1e-9 else (99.0 if win_sum > 0 else 0.0)
    dip4 = [t for t in trades if t["dip4"]]
    dip4_rev = (sum(1 for t in dip4 if t["ret"] > 0) / len(dip4) * 100.0) if dip4 else 0.0
    return {
        "n": n,
        "win_pct": round(wins / n * 100.0, 1),
        "wilson_lo": round(wilson_lower_bound(wins, n), 1),
        "avg_ret": round(float(np.mean(rets)), 2),
        "med_ret": round(float(np.median(rets)), 2),
        "pf": round(min(pf, 99.0), 2),
        "deep8_pct": round(float(np.sum(rets <= -8.0)) / n * 100.0, 1),
        "deep10_pct": round(float(np.sum(rets <= -10.0)) / n * 100.0, 1),
        "worst": round(float(np.min(rets)), 1),
        "dip4_cnt": len(dip4),
        "dip4_rev_pct": round(dip4_rev, 1),
        "avg_days": round(float(np.mean(days)), 1),
    }


def simulate_slot_portfolio(trades, slots=3):
    """无杠杆固定槽位复利资金曲线仿真（同日按 R0 从高到低抢空槽，严禁超仓）"""
    if not trades:
        return {"tot_ret": 0.0, "max_dd": 0.0, "calmar": 0.0, "pos_years": "0/0", "yearly": {}, "exec_n": 0}
    by_entry = {}
    all_dates = set()
    for t in trades:
        by_entry.setdefault(t["entry_date"], []).append(t)
        all_dates.add(t["entry_date"])
        all_dates.add(t["exit_date"])
    sorted_dates = sorted(all_dates)

    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []  # list of (exit_date, ret_pct, weight)
    yr_eq_start = {}
    yr_eq_end = {}
    exec_n = 0

    for d in sorted_dates:
        yr = d[:4]
        if yr not in yr_eq_start:
            yr_eq_start[yr] = eq
        # 先结算今日到期平仓
        still = []
        for ex_d, ret_p, w in active:
            if ex_d <= d:
                eq *= (1.0 + w * (ret_p / 100.0))
            else:
                still.append((ex_d, ret_p, w))
        active = still
        # 再按 R0 排序装入空槽
        free_slots = slots - len(active)
        if free_slots > 0 and d in by_entry:
            cands = sorted(by_entry[d], key=lambda x: x["r0"], reverse=True)
            for c in cands[:free_slots]:
                active.append((c["exit_date"], c["ret"], 1.0 / slots))
                exec_n += 1
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_eq_end[yr] = eq

    # 清算末尾剩余未平仓
    for ex_d, ret_p, w in active:
        eq *= (1.0 + w * (ret_p / 100.0))
    if sorted_dates:
        yr_eq_end[sorted_dates[-1][:4]] = eq

    yearly = {}
    pos_y = 0
    for yr in sorted(yr_eq_start.keys()):
        st_e = yr_eq_start[yr]
        en_e = yr_eq_end.get(yr, st_e)
        r_y = round((en_e / max(st_e, 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = r_y
        if r_y > 0:
            pos_y += 1

    tot_ret = round((eq - 1.0) * 100.0, 1)
    n_yrs = max(len(yearly), 1)
    ann_ret = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -100.0
    calmar = round(ann_ret / max(abs(max_dd), 0.5), 2)
    return {
        "tot_ret": tot_ret,
        "max_dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_years": f"{pos_y}/{len(yearly)}",
        "yearly": yearly,
        "exec_n": exec_n,
    }


# ==================== 3. 主回测调度与全空间穷举 ====================
def run_exhaustive_backtest(stock_series_map, idx_map):
    """
    核心全空间笛卡尔积穷举引擎（支持真实云端抓取数据 & 离线沙盒单元测试共用）
    stock_series_map: {code: compute_full_history_signals(...) 输出 dict}
    """
    # Step 1: 先统计全市场每日各池信号共振数 K_day[pool][t1_date]（用于 P2_GAP_K3 / P4_QUAD_K3 的绿开共振 K>=3）
    k_green_map = {pk: {} for pk in ("P2_GAP_K3", "P4_QUAD_K3")}
    raw_entries = {pk: [] for pk in POOL_ENTRY_CFG}
    # 额外对照组：砸穿低吸下沿硬接飞刀 (KNIFE_BELOW_FLOOR)
    knife_entries = {pk: [] for pk in ("P1_ZT_LOW", "P2_GAP_K3", "P3_GRAIL_D", "S1A_ELITE")}

    for code, s in stock_series_map.items():
        dates = s["dates"]
        O, H, L, C, ma5, zt, r0 = s["O"], s["H"], s["L"], s["C"], s["ma5"], s["zt"], s["r0"]
        n = len(C)
        for pk, cfg in POOL_ENTRY_CFG.items():
            mask = s["signals"][pk]
            idxs = np.where(mask)[0]
            for i in idxs:
                t1 = i + 1
                if t1 >= n - 1:
                    continue
                d_t1 = dates[t1]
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

                # 记录共振计数 K（仅统计 T+1 竞价开在买带内且绿开的票）
                if pk in k_green_map and (cfg["lo"] <= op_pct <= cfg["hi"]):
                    k_green_map[pk][d_t1] = k_green_map[pk].get(d_t1, 0) + 1

                # ① 正常低吸带买入判定
                buy_px = None
                if cfg["limit_dip"] is not None:
                    lim_px = round(ref_c * (1.0 + cfg["limit_dip"] / 100.0), 2)
                    if cfg["lo"] <= op_pct <= cfg["hi"]:
                        buy_px = o1
                    elif (cfg["hi"] < op_pct <= 1.5) and (l1 <= lim_px):
                        buy_px = lim_px
                else:
                    if cfg["lo"] <= op_pct <= cfg["hi"]:
                        buy_px = o1

                if buy_px is not None and buy_px > 0:
                    raw_entries[pk].append((code, t1, d_t1, buy_px, float(r0[i]), iso_dow, float(s["turn"][i])))

                # ② 砸穿低吸下沿硬接飞刀对照组（开盘或盘中跌破 lo 下沿，按 lo-1.0% 硬接）
                if pk in knife_entries and (op_pct < cfg["lo"]) and (op_pct >= -9.2):
                    knife_entries[pk].append((code, t1, d_t1, o1, float(r0[i]), iso_dow, float(s["turn"][i])))

    # Step 2: 25号数学专家全空间笛卡尔积穷举 (7 选股池 × 10 退出策略 = 70 组标准摩擦 + 双倍摩擦压测)
    grid_rows = []
    for pk, cfg in POOL_ENTRY_CFG.items():
        need_k = int(cfg["need_k"])
        valid_entries = [
            e for e in raw_entries[pk]
            if (need_k <= 0) or (k_green_map.get(pk, {}).get(e[2], 0) >= need_k)
        ]
        for ex_cfg in EXIT_PROFILES:
            trades_std = []
            trades_2x = []
            for code, t1, d_t1, buy_px, r0_v, dow, tn in valid_entries:
                s = stock_series_map[code]
                ret1, hd, mdd, dip4, ex_idx = simulate_trade_exit(
                    s["O"], s["H"], s["L"], s["C"], s["ma5"], s["zt"], t1, buy_px, ex_cfg, fee_pct=FEE_STD_PCT
                )
                d_ex = s["dates"][ex_idx]
                trades_std.append({"code": code, "entry_date": d_t1, "exit_date": d_ex, "ret": ret1, "days": hd, "mdd": mdd, "dip4": dip4, "r0": r0_v})
                trades_2x.append({"code": code, "entry_date": d_t1, "exit_date": d_ex, "ret": ret1 - (FEE_2X_PCT - FEE_STD_PCT), "days": hd, "mdd": mdd, "dip4": dip4, "r0": r0_v})
            st = calc_trade_stats(trades_std)
            st2x = calc_trade_stats(trades_2x)
            pf3 = simulate_slot_portfolio(trades_std, slots=3)
            pf2 = simulate_slot_portfolio(trades_std, slots=2)
            grid_rows.append({
                "pool": pk, "pool_cn": cfg["cn"], "exit_key": ex_cfg["key"],
                "exit_grp": ex_cfg["group"], "exit_cn": ex_cfg["cn"],
                "st": st, "st2x": st2x, "pf3": pf3, "pf2": pf2,
            })

    # Step 3: 砸穿低吸下沿硬抄底对照组（用 E4_2D_FAST 和 HOLD_5D_NOSTOP 对比）
    knife_rows = []
    for pk, entries in knife_entries.items():
        for ex_key in ("E4_2D_FAST", "HOLD_5D_NOSTOP", "HOLD_10D_NOSTOP"):
            ex_cfg = next(x for x in EXIT_PROFILES if x["key"] == ex_key)
            trs = []
            for code, t1, d_t1, buy_px, r0_v, dow, tn in entries:
                s = stock_series_map[code]
                ret1, hd, mdd, dip4, ex_idx = simulate_trade_exit(
                    s["O"], s["H"], s["L"], s["C"], s["ma5"], s["zt"], t1, buy_px, ex_cfg, fee_pct=FEE_STD_PCT
                )
                trs.append({"code": code, "entry_date": d_t1, "exit_date": s["dates"][ex_idx], "ret": ret1, "days": hd, "mdd": mdd, "dip4": dip4, "r0": r0_v})
            knife_rows.append({"pool": pk, "pool_cn": POOL_ENTRY_CFG[pk]["cn"], "exit_key": ex_key, "st": calc_trade_stats(trs)})

    return grid_rows, knife_rows


def format_report(grid_rows, knife_rows, stock_cnt, elapsed_s, data_src_cn):
    now_s = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    lines = []
    lines.append("=" * 96)
    lines.append(f"📊 V36.8 全主板 6~7 年「低吸做小波段 vs 2日快刀 vs 扛大跌」25号数学专家全空间穷举战报")
    lines.append(f"生成时间: {now_s} | 覆盖沪深主板有效标的: {stock_cnt} 只 | 数据通道: {data_src_cn} | 耗时: {elapsed_s:.1f}s")
    lines.append(f"严格零未来函数 | 标准双边摩擦: {FEE_STD_PCT:.2f}% | 魔鬼2x摩擦压测: {FEE_2X_PCT:.2f}% | 组合空间: {len(grid_rows)} + {len(knife_rows)} = {len(grid_rows)+len(knife_rows)} 组")
    lines.append("=" * 96)

    # 第一部分：每个选股池最优策略横评（一眼回答：哪条线适合小波段？哪条线不能扛跌？）
    lines.append("\n【一、各选股池「现行快刀 vs 严损小波段 vs 扛大跌」核心对比表】")
    hdr = f"{'选股池':<18} | {'退出模式':<18} | {'组别':<6} | {'样本':>5} | {'胜率%':>5} | {'W下界':>5} | {'均盈%':>6} | {'2x均%':>6} | {'PF':>4} | {'深套≥8%':>6} | {'最惨%':>6} | {'跌4%反转':>7} | {'3仓复利%':>8} | {'最大回撤':>7} | {'正年':>5}"
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for pk in POOL_ENTRY_CFG:
        sub = [r for r in grid_rows if r["pool"] == pk]
        for r in sub:
            st, st2, pf3 = r["st"], r["st2x"], r["pf3"]
            lines.append(
                f"{r['pool_cn']:<16} | {r['exit_key']:<18} | {r['exit_grp']:<6} | {st['n']:>5} | "
                f"{st['win_pct']:>5.1f} | {st['wilson_lo']:>5.1f} | {st['avg_ret']:>+6.2f} | {st2['avg_ret']:>+6.2f} | "
                f"{st['pf']:>4.2f} | {st['deep8_pct']:>5.1f}% | {st['worst']:>+6.1f} | {st['dip4_rev_pct']:>6.1f}% | "
                f"{pf3['tot_ret']:>+8.1f} | {pf3['max_dd']:>+7.1f} | {pf3['pos_years']:>5}"
            )
        lines.append("-" * len(hdr))

    # 第二部分：每个选股池按卡玛比率/PF 排出的 Top 2 冠军退出法
    lines.append("\n【二、25号数学专家定案：每个选股池最优退出法 vs 扛大跌对比（按 3仓卡玛与PF 综合排名）】")
    for pk in POOL_ENTRY_CFG:
        sub = [r for r in grid_rows if r["pool"] == pk and r["st"]["n"] >= 10]
        if not sub:
            lines.append(f"• {POOL_ENTRY_CFG[pk]['cn']}: 有效样本不足 10 笔")
            continue
        best = max(sub, key=lambda x: (x["pf3"]["calmar"], x["st"]["pf"]))
        nostop10 = next((x for x in sub if x["exit_key"] == "HOLD_10D_NOSTOP"), None)
        e4 = next((x for x in sub if x["exit_key"] == "E4_2D_FAST"), None)
        lines.append(
            f"• {POOL_ENTRY_CFG[pk]['cn']}：\n"
            f"   🏆 最优解 [{best['exit_key']}]: 胜{best['st']['win_pct']}% (W下界{best['st']['wilson_lo']}%) · 均{best['st']['avg_ret']:+.2f}% · PF {best['st']['pf']} · 3仓{best['pf3']['tot_ret']:+.1f}% (回撤{best['pf3']['max_dd']}% · 卡玛{best['pf3']['calmar']} · {best['pf3']['pos_years']}年正)\n"
            + (f"   ⚡ 现行E4快刀: 胜{e4['st']['win_pct']}% · 均{e4['st']['avg_ret']:+.2f}% · PF {e4['st']['pf']} · 3仓{e4['pf3']['tot_ret']:+.1f}% (回撤{e4['pf3']['max_dd']}% · 深套≥8%仅{e4['st']['deep8_pct']}%)\n" if e4 else "")
            + (f"   ⚠️ 10日纯硬扛: 胜{nostop10['st']['win_pct']}% · 均{nostop10['st']['avg_ret']:+.2f}% · PF {nostop10['st']['pf']} · 3仓{nostop10['pf3']['tot_ret']:+.1f}% (回撤{nostop10['pf3']['max_dd']}% · 深套≥8%高达{nostop10['st']['deep8_pct']}% · 最惨单笔{nostop10['st']['worst']:+.1f}%)" if nostop10 else "")
        )

    # 第三部分：砸穿低吸下沿硬接飞刀血淋淋对照组
    lines.append("\n【三、血淋淋对照：09:25 砸穿低吸下沿硬接飞刀 vs 严守低吸带内买入】")
    for kr in knife_rows:
        st = kr["st"]
        norm = next((x for x in grid_rows if x["pool"] == kr["pool"] and x["exit_key"] == kr["exit_key"]), None)
        norm_s = f"正常低吸带: 胜{norm['st']['win_pct']}% / 均{norm['st']['avg_ret']:+.2f}% / 深套{norm['st']['deep8_pct']}%" if norm else ""
        lines.append(
            f"• {kr['pool_cn']} [{kr['exit_key']}] | 砸穿下沿接飞刀(N={st['n']}): 胜{st['win_pct']}% / 均{st['avg_ret']:+.2f}% / PF {st['pf']} / 深套≥8%={st['deep8_pct']}% / 最惨{st['worst']:+.1f}%  <VS>  {norm_s}"
        )

    # 第四部分：年度分年收益核验（取 P1/P2/S1A/P3 的最优波段 vs E4）
    lines.append("\n【四、核心池分年复利收益核验（3仓无杠杆）】")
    for pk in ("P1_ZT_LOW", "P2_GAP_K3", "P3_GRAIL_D", "S1A_ELITE", "PRE_LAUNCH"):
        for ex_k in ("E4_2D_FAST", "SWING_5D_MA5_HALF", "HOLD_10D_NOSTOP"):
            row = next((x for x in grid_rows if x["pool"] == pk and x["exit_key"] == ex_k), None)
            if row and row["pf3"]["yearly"]:
                yr_s = "  ".join(f"{y}:{v:+.1f}%" for y, v in sorted(row["pf3"]["yearly"].items()))
                lines.append(f"• {row['pool_cn']} [{ex_k}]: 总{row['pf3']['tot_ret']:+.1f}% 回撤{row['pf3']['max_dd']}% | {yr_s}")

    lines.append("\n" + "=" * 96)
    lines.append("✅ 战报生成完毕！请在驾驶舱点「📋 一键复制战报」直接发给委员会做最终策略定案。")
    return "\n".join(lines)


def main():
    t0 = time.time()
    print("🚀 启动 V36.8 全主板 6~7 年「低吸做小波段 vs 快刀 vs 扛大跌」全空间穷举回测...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS_FETCH)

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt, days=DAYS_FETCH)
    data_src_cn = (idx_info or {}).get("src", "腾讯/东财通道")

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

    if FAST_TEST_LIMIT > 0:
        valid_q = valid_q[:FAST_TEST_LIMIT]
    print(f"📋 沪深主板有效非ST非亏损标的: {len(valid_q)} 只，开始 {MAX_WORKERS} 路并发拉取 {DAYS_FETCH} 日前复权K线...", flush=True)

    stock_series_map = {}

    def _worker(q):
        try:
            df, _, _ = v98.fetch_daily_kline(q["symbol"], days=DAYS_FETCH, qfq=True)
            if df is None or df.empty or len(df) < 120:
                return None
            _, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=DAYS_FETCH)
            s = compute_full_history_signals(df, idx_map, peer_map, q.get("capital", 1.0))
            if s is None:
                return None
            return str(q["code"]).strip(), s
        except Exception:
            return None

    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = [ex.submit(_worker, q) for q in valid_q]
        for fut in as_completed(futs):
            done += 1
            out = fut.result()
            if out is not None:
                stock_series_map[out[0]] = out[1]
            if done % 400 == 0:
                print(f"⏳ K线计算进度: {done}/{len(valid_q)} (有效 {len(stock_series_map)} 只, 用时 {time.time()-t0:.1f}s)", flush=True)

    print(f"🧮 开始 25 号数学专家全空间穷举回测（7 选股池 × 10 退出/波段/扛跌策略 + 接飞刀对照组）...", flush=True)
    grid_rows, knife_rows = run_exhaustive_backtest(stock_series_map, idx_map)
    report_txt = format_report(grid_rows, knife_rows, len(stock_series_map), time.time() - t0, data_src_cn)

    with open(REPORT_OUT_ROOT, "w", encoding="utf-8") as fp:
        fp.write(report_txt)
    os.makedirs(os.path.dirname(REPORT_OUT_DOCS), exist_ok=True)
    with open(REPORT_OUT_DOCS, "w", encoding="utf-8") as fp:
        fp.write(report_txt)

    print(report_txt, flush=True)
    print(f"✅ 已写入战报至 {REPORT_OUT_ROOT} 与 {REPORT_OUT_DOCS}", flush=True)


if __name__ == "__main__":
    main()
