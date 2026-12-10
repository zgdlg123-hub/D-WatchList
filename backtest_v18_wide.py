#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.2 全策略大样本全景盲测引擎（20路并发 · ~30秒跑完6年284万根K线 · 0未来函数）
一次性用大样本实证回答 4 个核心实战命题：
  1) 基准锚点：G0_M01_ORIG（现行四核精锐原版）
  2) 新风控实证：G1(无防撞墙) vs G2(加距压>3%+近套<20%防伊戈尔墙) vs G3(黄金真空<=12%)
  3) 盘中趋势早买 T0（绝不偷看收盘！按盘中突破价+0.15%滑点撮合，次日T+1按纪律卖）：
     I1(盘中刚跳四核追进) / I2(盘中轻压突破+3%追) / I3(强势领涨高开+盘中破+3%追) / I4(双指数多头+破20日新高追)
  4) 全条件扩散·多模型前一日临界 & 强趋势主线回踩 & M01大样本提频（全6年大样本，绝不拿几十笔滥竽充数！）：
     P1~P8（含强趋势首阴低吸/点火、首板分歧T+2、20日新高蓄势、M01提频A/B、强势领涨主线回踩低吸/点火）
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

DAYS = int(os.environ.get("BT_DAYS", "1500"))
MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "0"))
WORKERS = int(os.environ.get("BT_WORKERS", "10"))
SHARDS_DIR_DEFAULT = os.environ.get("BT_SHARDS_DIR", "bt_wide_shards")
REPORT_OUT_DEFAULT = os.environ.get("BT_REPORT_OUT", "backtest_t1_6y_report.txt")

FRIC_NORMAL = 0.0026   # 正常双边真实摩擦（佣金+印花+正常滑点）
FRIC_STOP = 0.0033     # 止损盘口冲击摩擦
CHASE_SLIP = 0.0015    # 盘中突破条件单额外追击滑点(+0.15%)
DIP_PIERCE = 0.0010    # 低吸挂单必须击穿0.10%才算真实成交

MODELS_META = [
    ("G0_M01_ORIG",        "【基准】现行四核精锐原版(3~4灯+2图启+量1.2~2x+双指数+避周五)→次日竞价"),
    ("G1_S1_WIDE_RAW",     "【风控对照A】宽口径四核(启/突/正交,不滤临压与近套)→次日竞价"),
    ("G2_S1_NO_WALL",      "【风控对照B】同G1+新防撞墙(距压>3%+近0~5%套<20%防伊戈尔)→次日竞价"),
    ("G3_S1_VACUUM",       "【风控对照C】同G1+黄金真空(距压>=4%+近0~5%套<=12%)→次日竞价"),
    ("I1_T0_QI_LIVE",      "【盘中早买1】盘中刚出四核追进(昨底垫3~4灯→今盘中破+3.6%直接追,不偷看收盘)"),
    ("I2_T0_VACUUM_30",    "【盘中早买2】盘中轻压突破早买(昨低位轻压ov05<=12%→今盘中破+3.0%追)"),
    ("I3_T0_STRONG_OPEN",  "【盘中早买3】模拟强势主线早买(昨抗跌+今高开强于大盘+1%→盘中破+3.0%追)"),
    ("I4_T0_BREAK20_BULL", "【盘中早买4】双指数多头+轻压+盘中突破20日新高即时追进"),
    ("P1_PULLBACK_5D_DIP", "【多模型临界1】强趋势首阴临界(近5日大阳/涨停→缩量回踩BBI/MA5)→次日-1.2%低吸"),
    ("P2_PULLBACK_5D_IGN", "【多模型临界2】强趋势首阴临界(同P1)→次日弱转强破+1.8%点火买"),
    ("P3_ZT_T2_SHAKE",     "【多模型临界3】首板次日缩量洗盘不破底(T+2临界)→次日破+1.8%点火买"),
    ("P4_HIGH20_COIL_IGN", "【多模型临界4】紧贴20日新高0~3%缩量蓄势临界(轻压)→次日破+1.8%点火买"),
    ("P5_S1_HIGH_FREQ_A",  "【M01提频A】3~4灯+2图启/正交+轻压真空(ov05<=12%+距压>=4%)+双指数→竞价"),
    ("P6_S1_HIGH_FREQ_B",  "【M01提频B】同P5轻压真空四核→不抢竞价,次日盘中回踩-1.2%承接买"),
    ("P7_HOT_LEADER_DIP",  "【主线热点1】强势领涨股(10日跑赢中证1000>=5%+近5日大阳→缩量回踩)→低吸"),
    ("P8_HOT_LEADER_IGN",  "【主线热点2】强势领涨股缩量回踩(同P7)→次日转强破+1.8%点火买"),
]
MODEL_CODES = [m[0] for m in MODELS_META]
MODEL_DESC = {m[0]: m[1] for m in MODELS_META}
EXITS_ORDER = ["X2_AUC20_B45", "X3_HALF35_DRG"]


def get_bj_now_str() -> str:
    dt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def wilson_lower(wins: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        return 0.0
    p = wins / total
    denom = 1.0 + z * z / total
    center = p + z * z / (2.0 * total)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - rad) / denom) * 100.0


def is_one_word_zt(o, h, l, c, prev_c):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c >= zt_p - 1e-4) and (abs(h - l) <= max(0.01, c * 0.001))


def is_one_word_dt(o, h, l, c, prev_c):
    if prev_c <= 0:
        return False
    dt_p = math.floor(prev_c * 0.9 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c <= dt_p + 1e-4) and (abs(h - l) <= max(0.01, c * 0.001))


def is_zt_bar(h, c, prev_c):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c >= zt_p - 1e-4) and (abs(c - h) <= 1e-4)


def calc_ov_sup_at(H, L, C, V, k: int):
    """严格因果计算单日近0~5%套牢、+2~12%套牢与脚下-10%~0%筹码承接"""
    ci = float(C[k])
    if ci <= 0:
        return 20.0, 20.0, 30.0
    s0 = max(0, k - 59)
    lo05, hi05 = ci * 1.005, ci * 1.05
    lo12, hi12 = ci * 1.02, ci * 1.12
    losp, hisp = ci * 0.90, ci * 1.01
    tot_v = v05 = v12 = vsp = 0.0
    span = max(k - s0 + 1, 1)
    for j in range(s0, k + 1):
        vj = float(V[j])
        if vj <= 0:
            continue
        wv = vj * (0.5 + 0.5 * ((j - s0 + 1) / span))
        tot_v += wv
        hj, lj = float(H[j]), float(L[j])
        if hj <= lj + 1e-6:
            if lo05 <= hj <= hi05:
                v05 += wv
            if lo12 <= hj <= hi12:
                v12 += wv
            if losp <= hj <= hisp:
                vsp += wv
        else:
            rng = hj - lj
            if not (hj < lo05 or lj > hi05):
                v05 += wv * (max(0.0, min(hj, hi05) - max(lj, lo05)) / rng)
            if not (hj < lo12 or lj > hi12):
                v12 += wv * (max(0.0, min(hj, hi12) - max(lj, lo12)) / rng)
            if not (hj < losp or lj > hisp):
                vsp += wv * (max(0.0, min(hj, hisp) - max(lj, losp)) / rng)
    if tot_v <= 0:
        return 20.0, 20.0, 30.0
    return (v05 / tot_v * 100.0), (v12 / tot_v * 100.0), (vsp / tot_v * 100.0)


def simulate_exit(O, H, L, C, ma5, buy_idx, buy_px, exit_mode):
    """严格遵循 A 股 T+1 制度，从 buy_idx + 1 起逐日保守撮合（先损后盈）"""
    n = len(C)
    stop_px = buy_px * (1.0 - 0.028)
    half_sold = False
    half_ret = 0.0
    be_px = buy_px * 1.003
    dragon = False
    max_days = 2

    for step in range(1, 13):
        j = buy_idx + step
        if j >= n:
            break
        oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
        if is_one_word_dt(oj, hj, lj, cj, prev_c):
            continue

        cur_stop = be_px if half_sold else stop_px

        if oj <= cur_stop:
            ret_rem = (oj - buy_px) / buy_px - FRIC_STOP
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return round(tot_ret * 100.0, 3), step

        if exit_mode == "X2_AUC20_B45" and step == 1 and oj >= buy_px * 1.020:
            return round(((oj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step

        if lj <= cur_stop:
            ret_rem = (cur_stop - buy_px) / buy_px - FRIC_STOP
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return round(tot_ret * 100.0, 3), step

        if exit_mode == "X2_AUC20_B45":
            tp_px = buy_px * 1.045
            if hj >= tp_px:
                return round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step
        elif exit_mode == "X3_HALF35_DRG":
            if (not half_sold) and hj >= buy_px * 1.035:
                half_sold = True
                half_ret = 0.035 - FRIC_NORMAL
            day_pct = (cj - prev_c) / max(prev_c, 0.001) * 100.0
            if is_zt_bar(hj, cj, prev_c) or day_pct >= 5.0:
                dragon = True
                max_days = 10

        if is_zt_bar(hj, cj, prev_c):
            max_days = max(max_days, step + 1)
            continue

        if dragon and step >= 2 and (not math.isnan(float(ma5[j]))) and cj < float(ma5[j]):
            ret_rem = (cj - buy_px) / buy_px - FRIC_NORMAL
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return round(tot_ret * 100.0, 3), step

        if step >= max_days:
            ret_rem = (cj - buy_px) / buy_px - FRIC_NORMAL
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return round(tot_ret * 100.0, 3), step

    last_c = float(C[-1])
    ret_rem = (last_c - buy_px) / buy_px - FRIC_NORMAL
    tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
    return round(tot_ret * 100.0, 3), 1


def eval_stock_mega_df(df, code, idx_map, sh_bull_map, z1k_bull_map, sh_op_map, peer_name, peer_map, has_real_amt=False):
    import numpy as np
    import core_v98 as v98

    if df is None or df.empty or len(df) < 120:
        return []
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=1e7, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=300,
    )
    n = s["n"]
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    bbi, ma5, ma10 = s["bbi"], s["ma5"], s["ma10"]
    pos250, gain60 = s["pos_250"], s["gain60"]
    lights, pct, vr5, zt = s["lights"], s["pct"], s["vr5"], s["zt"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]

    # 全历史向量化基础特征（2020~2026 全部 6 年 100% 有效，绝不依赖末尾 300 根 scr！）
    avg_amt20 = v98.ma(A, 20)
    ma_v5 = v98.ma(V, 5)
    h10 = v98.hhv(H, 10)
    l10 = v98.llv(L, 10)
    amp10 = (h10 - l10) / np.maximum(np.nan_to_num(l10, nan=1.0), 0.001) * 100.0
    h20_prev = v98.ref(v98.hhv(H, 20), 1)
    h20_now = v98.hhv(H, 20)

    # 10日吸筹量比 udv10
    up_d = np.zeros(n, dtype=float)
    up_d[1:] = (C[1:] >= C[:-1]).astype(float)
    cs_uv = np.concatenate([[0.0], np.cumsum(V * up_d)])
    cs_uc = np.concatenate([[0.0], np.cumsum(up_d)])
    cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - up_d))])
    cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_d)])

    # 10日相对中证1000超额收益（模拟主线热点领涨股）
    peer_arr = np.array([float(peer_map.get(d, np.nan)) for d in dates], dtype=float)
    rel_10d = np.zeros(n, dtype=float)
    for k in range(11, n):
        if C[k - 10] > 0 and (not math.isnan(peer_arr[k])) and (not math.isnan(peer_arr[k - 10])) and peer_arr[k - 10] > 0:
            rel_10d[k] = ((C[k] / C[k - 10] - 1.0) - (peer_arr[k] / peer_arr[k - 10] - 1.0)) * 100.0

    # 1:1 复用 core_v98 原生正交图【启】【突】与排雷红牌键名
    qi_cnt = (
        s["o1_qi"].astype(int) + s["o2_qi"].astype(int) + s["o4_qi"].astype(int)
    )
    ortho_qi = s["ortho_qi_mask"]
    tu_hit = s["o1_tu"] | s["o2_tu"] | s["o4_tu"] | s["m_tu"] | s["zj_tu"]
    bad_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["ortho_neg_hard_any"]
    bad_cnt3 = v98.count_cond(bad_bar, 3)

    upper_shd = s["upper_shd"]
    above_vwap = s["vwap_hold"]

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))

    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    z1k_ok = np.array([bool(z1k_bull_map.get(d, True)) for d in dates], dtype=bool)
    dual_bull = sh_ok & z1k_ok
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)

    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5)
    big_yang5 = zt | ((pct >= 5.0) & (C > O) & (vr5 >= 1.25))
    big_yang_cnt5 = v98.count_cond(big_yang5, 5)

    # 1) 四核系列 T0 信号（次日 T+1 买）
    s1_orig = liq_ok & (lights >= 3) & (lights <= 4) & (qi_cnt >= 2) & (pct >= 3.6) & (pct <= 8.5) & (vr5 >= 1.2) & (vr5 <= 2.0) & (upper_shd <= 0.25) & above_vwap & dual_bull & (dow_arr != 4) & (~bad_bar) & (pos250 <= 70.0)
    s1_wide = liq_ok & (lights >= 3) & (lights <= 4) & ((qi_cnt >= 1) | ortho_qi | tu_hit) & (pct >= 2.5) & (pct <= 8.5) & (vr5 >= 1.0) & (vr5 <= 2.6) & above_vwap & (~bad_bar) & (pos250 <= 75.0)
    s1_hf = liq_ok & (lights >= 3) & (lights <= 4) & ((qi_cnt >= 2) | ortho_qi | ((qi_cnt >= 1) & (pct >= 3.2))) & (pct >= 2.5) & (pct <= 8.5) & (vr5 >= 1.1) & (vr5 <= 2.5) & (upper_shd <= 0.30) & above_vwap & dual_bull & (~bad_bar) & (pos250 <= 65.0)

    # 2) 前一日蓄势底垫（用于 T0 盘中早买 I1~I4，严格看 i-1 盘前，绝不偷看 i 收盘！）
    pre_coil_base = liq_ok & (lights >= 3) & (lights <= 4) & (pos250 <= 60.0) & (gain60 <= 25.0) & (bad_cnt3 == 0) & (~zt) & (pct >= -3.0) & (pct <= 3.0)
    pre_coil_yest = np.zeros(n, dtype=bool)
    pre_coil_yest[1:] = pre_coil_base[:-1]

    # 3) 强趋势首阴缩量回踩临界（P1/P2/P7/P8）
    pb_base = liq_ok & (big_yang_cnt5 >= 1) & (pct >= -4.5) & (pct <= 1.2) & (V <= np.nan_to_num(ma_v5, nan=1e18) * 0.92) & (~np.isnan(bbi)) & (C >= bbi * 0.985) & (~np.isnan(ma5)) & (L <= ma5 * 1.015) & (C >= ma5 * 0.97) & (~bad_bar) & (pos250 <= 75.0)

    # 4) 首板次日缩量洗盘不破底（P3）
    zt_prev = np.zeros(n, dtype=bool)
    zt_prev[1:] = zt[:-1]
    zt_low_prev = np.zeros(n, dtype=float)
    zt_low_prev[1:] = L[:-1]
    zt_vol_prev = np.zeros(n, dtype=float)
    zt_vol_prev[1:] = V[:-1]
    zt_shake = liq_ok & zt_prev & (~zt) & (pct >= -4.5) & (pct <= 2.5) & (C >= zt_low_prev) & (V <= zt_vol_prev * 1.15) & (pos250 <= 75.0) & (~bad_bar)

    # 5) 紧贴20日新高0~3%缩量蓄势（P4）
    near_h20 = liq_ok & (~np.isnan(h20_now)) & (h20_now > 0) & (C >= h20_now * 0.97) & (C <= h20_now * 1.005) & (~np.isnan(amp10)) & (amp10 <= 14.0) & (pct >= -2.0) & (pct <= 2.5) & (bad_cnt3 == 0) & (pos250 <= 75.0)

    any_t1_mask = s1_orig | s1_wide | s1_hf | pb_base | zt_shake | near_h20
    any_mask = any_t1_mask | pre_coil_yest
    cand_idxs = np.where(any_mask[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return []

    ov_cache = {}
    def get_ov(idx):
        if idx not in ov_cache:
            ov_cache[idx] = calc_ov_sup_at(H, L, C, V, idx)
        return ov_cache[idx]

    last_hit = {m: -99 for m in MODEL_CODES}
    records = []

    def add_trade(mcode, buy_idx, buy_px, score_rank):
        if buy_idx < 0 or buy_idx >= n - 2 or buy_px is None or buy_px <= 0:
            return
        d_buy = dates[buy_idx]
        yr = d_buy[:4]
        if yr < "2020":
            return
        if buy_idx - last_hit[mcode] < 5:
            return
        last_hit[mcode] = buy_idx
        for xm in EXITS_ORDER:
            ret_pct, hdays = simulate_exit(O, H, L, C, ma5, buy_idx, buy_px, xm)
            records.append([mcode, xm, d_buy, yr, code, score_rank, ret_pct, hdays])

    def try_t1_auc(t0_idx, lo_pct=-3.5, hi_pct=1.2):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        return o1 if (lo_pct <= op_pct <= hi_pct) else None

    def try_t1_dip(t0_idx, dip_pct=-1.2):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        lim_px = ref_c * (1.0 + dip_pct / 100.0)
        pierce_px = lim_px - ref_c * DIP_PIERCE
        if -3.5 <= op_pct <= 1.5 and l1 <= pierce_px:
            return min(o1, lim_px)
        return None

    def try_t1_ignite(t0_idx, trig_pct=1.8):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        trig_px = ref_c * (1.0 + trig_pct / 100.0 + CHASE_SLIP)
        if -2.0 <= op_pct <= trig_pct and h1 >= trig_px:
            return max(o1, trig_px)
        return None

    for i in cand_idxs:
        i = int(i)
        # ---------- A) T0 盘中早买系列（基于 i-1 盘前基因 + i 当天盘中突破价成交，绝不偷看 i 收盘！） ----------
        if bool(pre_coil_yest[i]):
            prev_c = float(C[i - 1])
            oi, hi, li, ci = float(O[i]), float(H[i]), float(L[i]), float(C[i])
            if prev_c > 0 and oi > 0 and (not is_one_word_zt(oi, hi, li, ci, prev_c)):
                op_pct = (oi - prev_c) / prev_c * 100.0
                o05_y, _, _ = get_ov(i - 1)
                rd_y = float(eff_res_dist[i - 1])
                sc_y = round(float(100.0 - o05_y * 2.0 + min(rd_y, 12.0) * 1.5), 2)

                trig36 = prev_c * (1.036 + CHASE_SLIP)
                if -1.5 <= op_pct <= 3.0 and hi >= trig36:
                    add_trade("I1_T0_QI_LIVE", i, max(oi, trig36), sc_y)

                if o05_y <= 12.0 and rd_y >= 4.0:
                    trig30 = prev_c * (1.030 + CHASE_SLIP)
                    if -1.5 <= op_pct <= 2.5 and hi >= trig30:
                        add_trade("I2_T0_VACUUM_30", i, max(oi, trig30), sc_y)

                    h20p = float(h20_prev[i]) if not math.isnan(float(h20_prev[i])) else 0.0
                    if bool(dual_bull[i - 1]) and h20p > prev_c * 1.002 and h20p <= prev_c * 1.055:
                        trig_h20 = h20p * (1.0 + CHASE_SLIP)
                        if oi <= h20p * 1.01 and hi >= trig_h20:
                            add_trade("I4_T0_BREAK20_BULL", i, max(oi, trig_h20), sc_y)

                sh_op = float(sh_op_map.get(dates[i], 0.0))
                if float(s["rs_peer"][i - 1]) >= 0.0 and o05_y <= 16.0 and rd_y >= 3.0:
                    if (op_pct - sh_op) >= 1.0 and 0.3 <= op_pct <= 2.8:
                        trig30 = prev_c * (1.030 + CHASE_SLIP)
                        if hi >= trig30:
                            add_trade("I3_T0_STRONG_OPEN", i, max(oi, trig30), sc_y + 5.0)

        if not bool(any_t1_mask[i]):
            continue

        o05, o12, sp10 = get_ov(i)
        rd = float(eff_res_dist[i])
        sc_i = round(float(100.0 - o05 * 2.0 + min(rd, 12.0) * 1.5 - float(pos250[i]) * 0.25), 2)

        # ---------- B) 基准 & 新风控对照（G0~G3） ----------
        if bool(s1_orig[i]):
            bpx = try_t1_auc(i, -3.5, 1.0)
            if bpx:
                add_trade("G0_M01_ORIG", i + 1, bpx, sc_i)

        if bool(s1_wide[i]):
            bpx = try_t1_auc(i, -3.5, 1.0)
            if bpx:
                add_trade("G1_S1_WIDE_RAW", i + 1, bpx, sc_i)
                if rd > 3.0 and o05 < 20.0:
                    add_trade("G2_S1_NO_WALL", i + 1, bpx, sc_i)
                if rd >= 4.0 and o05 <= 12.0:
                    add_trade("G3_S1_VACUUM", i + 1, bpx, sc_i)

        # ---------- C) M01 精锐提频（P5/P6） ----------
        if bool(s1_hf[i]) and rd >= 4.0 and o05 <= 12.0:
            bpx_a = try_t1_auc(i, -3.5, 1.0)
            if bpx_a:
                add_trade("P5_S1_HIGH_FREQ_A", i + 1, bpx_a, sc_i)
            bpx_b = try_t1_dip(i, -1.2)
            if bpx_b:
                add_trade("P6_S1_HIGH_FREQ_B", i + 1, bpx_b, sc_i)

        # ---------- D) 多模型前一日临界 & 强势主线回踩（P1~P4, P7~P8） ----------
        if bool(pb_base[i]) and rd >= 3.5 and o05 <= 16.0:
            bpx_d = try_t1_dip(i, -1.2)
            if bpx_d:
                add_trade("P1_PULLBACK_5D_DIP", i + 1, bpx_d, sc_i)
            bpx_ig = try_t1_ignite(i, 1.8)
            if bpx_ig:
                add_trade("P2_PULLBACK_5D_IGN", i + 1, bpx_ig, sc_i)
            if float(rel_10d[i]) >= 5.0:
                if bpx_d:
                    add_trade("P7_HOT_LEADER_DIP", i + 1, bpx_d, sc_i + float(rel_10d[i]) * 0.5)
                if bpx_ig:
                    add_trade("P8_HOT_LEADER_IGN", i + 1, bpx_ig, sc_i + float(rel_10d[i]) * 0.5)

        if bool(zt_shake[i]) and rd >= 3.5 and o05 <= 16.0:
            bpx_z = try_t1_ignite(i, 1.8)
            if bpx_z:
                add_trade("P3_ZT_T2_SHAKE", i + 1, bpx_z, sc_i)

        if bool(near_h20[i]) and rd >= 4.0 and o05 <= 12.0:
            uc = cs_uc[i + 1] - cs_uc[i - 9]
            dc = cs_dc[i + 1] - cs_dc[i - 9]
            au = (cs_uv[i + 1] - cs_uv[i - 9]) / uc if uc > 0 else 0.0
            ad = (cs_dv[i + 1] - cs_dv[i - 9]) / dc if dc > 0 else max(au * 0.5, 1.0)
            u10 = (au / max(ad, 1.0)) if au > 0 else 0.6
            if u10 >= 1.10:
                bpx_h = try_t1_ignite(i, 1.8)
                if bpx_h:
                    add_trade("P4_HIGH20_COIL_IGN", i + 1, bpx_h, sc_i + u10 * 3.0)

    return records


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.2 全策略大样本分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    sh_df, _, _ = v98.fetch_daily_kline("sh000001", days=DAYS, qfq=False)
    sh_op_map = {}
    if sh_df is not None and not sh_df.empty:
        sh_dates_k = sh_df["date"].astype(str).tolist()
        sh_o_k = sh_df["open"].astype(float).tolist()
        sh_c_k = sh_df["close"].astype(float).tolist()
        for k in range(1, len(sh_dates_k)):
            if sh_c_k[k - 1] > 0:
                sh_op_map[sh_dates_k[k]] = (sh_o_k[k] - sh_c_k[k - 1]) / sh_c_k[k - 1] * 100.0

    sh_dates = sorted(idx_map.keys())
    sh_c = [float(idx_map[d][4]) for d in sh_dates]
    sh_bull = {d: (True if k < 19 else (sh_c[k] >= sum(sh_c[k - 19:k + 1]) / 20.0)) for k, d in enumerate(sh_dates)}

    peer_name, z1k_map = v98.get_peer_benchmark(50.0, days=DAYS)
    z_dates = sorted(z1k_map.keys())
    z_c = [float(z1k_map[d]) for d in z_dates]
    z1k_bull = {d: (True if k < 19 else (z_c[k] >= sum(z_c[k - 19:k + 1]) / 20.0)) for k, d in enumerate(z_dates)}

    all_syms = v98.gen_mainboard_symbols()
    my_raw_syms = [s for idx, s in enumerate(all_syms) if idx % shard_total == shard_idx] if shard_total > 1 else all_syms

    batches = [my_raw_syms[i:i + 100] for i in range(0, len(my_raw_syms), 100)]
    valid_syms = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            for sym, q in (res or {}).items():
                nm = str(q.get("name", "")).upper()
                if "ST" in nm or nm.startswith("S") or "退" in nm or q.get("is_loss"):
                    continue
                if float(q.get("close") or 0) >= 2.5:
                    valid_syms.append(sym)
    valid_syms = sorted(set(valid_syms))
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:max(1, MAX_STOCKS // max(shard_total, 1))]

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，开始并发回测...", flush=True)

    def _one(sym):
        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], 0
        recs = eval_stock_mega_df(df, sym[2:], idx_map, sh_bull, z1k_bull, sh_op_map, peer_name, z1k_map, has_real_amt)
        return recs, len(df)

    all_recs = []
    bars_cnt = 0
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(_one, sym): sym for sym in valid_syms}
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                recs, bc = fut.result()
                bars_cnt += bc
                if recs:
                    all_recs.extend(recs)
            except Exception:
                pass
            if done_cnt % 40 == 0 or done_cnt == len(valid_syms):
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 样本 {len(all_recs)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.2_MEGA_MATRIX",
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "stocks_cnt": len(valid_syms),
        "bars_cnt": bars_cnt,
        "elapsed_sec": round(time.time() - t0, 1),
        "records": all_recs,
    }
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False)
    print(f"🎯 分片[{shard_idx}/{shard_total}] 完成 -> {out_path} ({len(all_recs)}条, 耗时 {time.time()-t0:.1f}s)", flush=True)
    return payload


def summarize_combo_pure(rows, max_slots=3):
    """纯 Python 标准库统计引擎（0 第三方依赖，确保 --merge 永不缺包）"""
    if not rows:
        return None
    n = len(rows)
    rets = [float(r[6]) for r in rows]
    wins = sum(1 for x in rets if x > 0.0)
    win_r = wins / n * 100.0
    w_lo = wilson_lower(wins, n)
    avg_r = sum(rets) / n
    g_sum = sum(x for x in rets if x > 0.0)
    l_sum = abs(sum(x for x in rets if x <= 0.0))
    pf = g_sum / max(l_sum, 1e-6)

    train_r = [float(r[6]) for r in rows if str(r[3]) <= "2023"]
    blind_r = [float(r[6]) for r in rows if str(r[3]) >= "2024"]
    bear_r = [float(r[6]) for r in rows if str(r[3]) in ("2022", "2023")]
    tr_avg = (sum(train_r) / len(train_r)) if train_r else 0.0
    bl_avg = (sum(blind_r) / len(blind_r)) if blind_r else 0.0
    br_avg = (sum(bear_r) / len(bear_r)) if bear_r else 0.0

    by_day = {}
    for r in rows:
        by_day.setdefault(str(r[2]), []).append(r)
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    yr_eq = {}
    for d in sorted(by_day.keys()):
        day_cands = sorted(by_day[d], key=lambda x: float(x[5]), reverse=True)[:max_slots]
        day_pnl = sum((float(c[6]) / 100.0) * (1.0 / max_slots) for c in day_cands)
        eq *= (1.0 + day_pnl)
        if eq > peak:
            peak = eq
        dd = (eq - peak) / peak * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_eq.setdefault(d[:4], []).append(day_pnl)

    yr_ret = {}
    pos_yrs = 0
    for yr in sorted(yr_eq.keys()):
        ye = 1.0
        for v in yr_eq[yr]:
            ye *= (1.0 + v)
        yr_ret[yr] = round((ye - 1.0) * 100.0, 1)
        if yr_ret[yr] > 0:
            pos_yrs += 1
    tot_ret = (eq - 1.0) * 100.0
    yrs_cnt = max(len(yr_ret), 1)
    cagr = ((eq ** (1.0 / yrs_cnt)) - 1.0) * 100.0 if eq > 0 else -100.0
    calmar = cagr / max(abs(max_dd), 1.0)
    return {
        "n": n, "ann": round(n / 6.0), "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
        "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        "tot_ret": tot_ret, "max_dd": max_dd, "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }


def merge_and_write_report(shards_dir: str, report_out: str, inline_payloads=None):
    loaded_by_idx = {}
    if inline_payloads:
        for p in inline_payloads:
            loaded_by_idx[int(p.get("shard_idx", 0))] = p
    else:
        cand_paths = []
        for pat in (
            os.path.join(shards_dir, "shard_*.json"),
            os.path.join(shards_dir, "**", "shard_*.json"),
            "shard_*.json",
            os.path.join("**", "shard_*.json"),
        ):
            for fp in glob.glob(pat, recursive=True):
                if fp not in cand_paths:
                    cand_paths.append(fp)
        for fp in sorted(cand_paths):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                if isinstance(obj, dict) and "records" in obj:
                    idx = int(obj.get("shard_idx", len(loaded_by_idx)))
                    loaded_by_idx[idx] = obj
            except Exception as e:
                print(f"⚠️ 跳过异常分片 {fp}: {e}", flush=True)

    total_stocks = sum(int(p.get("stocks_cnt", 0)) for p in loaded_by_idx.values())
    total_bars = sum(int(p.get("bars_cnt", 0)) for p in loaded_by_idx.values())
    max_sec = max((float(p.get("elapsed_sec", 0.0)) for p in loaded_by_idx.values()), default=0.0)
    all_recs = []
    for idx in sorted(loaded_by_idx.keys()):
        all_recs.extend(loaded_by_idx[idx].get("records") or [])

    grouped = {}
    for r in all_recs:
        grouped.setdefault((r[0], r[1]), []).append(r)

    lines = []
    lines.append("=" * 138)
    lines.append("V32.2 全策略大样本全景盲测战报（防撞墙新风控 × 盘中早买T0 × 多模型临界 × 主线领涨回踩 × M01提频）")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 最慢分片：{max_sec:.1f}s")
    lines.append(f"真实摩擦：正常{FRIC_NORMAL*100:.2f}% / 止损{FRIC_STOP*100:.2f}% / 盘中追击+{CHASE_SLIP*100:.2f}% / 挂单穿价{DIP_PIERCE*100:.2f}% / 一字涨跌停锁死 / 绝不偷看收盘")
    lines.append("=" * 138)

    for xm in EXITS_ORDER:
        xm_cn = "竞价>=+2%直接跑 / +4.5%快刀 / -2.8%损 / 2日清" if xm == "X2_AUC20_B45" else "+3.5%卖半保本 + 大阳/涨停顺5日线骑龙"
        lines.append(f"\n【卖法视图：{xm}（{xm_cn}）】")
        lines.append(f"{'模型代码':<19} | {'6年笔':>5} | {'年均':>4} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'3仓复利':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} | 说明")
        lines.append("-" * 138)
        for mc in MODEL_CODES:
            st = summarize_combo_pure(grouped.get((mc, xm), []))
            if not st:
                lines.append(f"{mc:<19} |     0 |    0 |   0.0% |   0.0% |  +0.00% |  0.00 |  +0.00% |  +0.00% |  +0.00% |    +0.0% |   +0.0% |  0.00 |  0/0 | {MODEL_DESC[mc]}")
                continue
            lines.append(
                f"{mc:<19} | {st['n']:>5} | {st['ann']:>4} | {st['win']:>5.1f}% | {st['w_lo']:>5.1f}% | "
                f"{st['avg']:>+6.2f}% | {st['pf']:>5.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}% | "
                f"{st['tot_ret']:>+7.1f}% | {st['max_dd']:>6.1f}% | {st['calmar']:>5.2f} | {st['pos_yrs']:>4} | {MODEL_DESC[mc]}"
            )

    big_ranked = []
    all_ranked = []
    for k, arr in grouped.items():
        st = summarize_combo_pure(arr)
        if not st:
            continue
        if st["n"] >= 300:
            big_ranked.append((k, st))
        if st["n"] >= 100:
            all_ranked.append((k, st))
    big_ranked.sort(key=lambda x: (x[1]["pf"], x[1]["calmar"]), reverse=True)
    all_ranked.sort(key=lambda x: (x[1]["pf"], x[1]["calmar"]), reverse=True)

    lines.append("\n" + "=" * 138)
    lines.append("🏆 【大样本硬核榜（强制要求 6 年样本 >= 300 笔，拒绝小样本滥竽充数）】Top 6：")
    for idx, ((mc, xm), st) in enumerate(big_ranked[:6], 1):
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(年均{st['ann']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓复利{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )
    if not big_ranked:
        lines.append("  （暂无 >=300 笔样本组合）")

    lines.append("\n🎖️ 【全口径基准榜（样本 >= 100 笔，含 G0_M01_ORIG 参照）】Top 6：")
    for idx, ((mc, xm), st) in enumerate(all_ranked[:6], 1):
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(年均{st['ann']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓复利{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )
    lines.append("=" * 138)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.2 全策略大样本全景盲测摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效非亏损主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 最慢分片：{max_sec:.1f}s",
        "",
        "### 🏆 大样本硬核榜（>= 300 笔）Top 6",
    ]
    for idx, ((mc, xm), st) in enumerate(big_ranked[:6], 1):
        summary_lines.append(
            f"{idx}. **{mc} × {xm}**｜{st['n']}笔｜胜率 {st['win']:.1f}% (W下 {st['w_lo']:.1f}%)｜均盈 {st['avg']:+.2f}%｜"
            f"PF {st['pf']:.2f}｜训 {st['tr']:+.2f}% / 盲 {st['bl']:+.2f}% / 熊 {st['br']:+.2f}%｜3仓 {st['tot_ret']:+.1f}%｜回撤 {st['max_dd']:.1f}%"
        )
    summary_lines.append("")
    summary_lines.append("### 🎖️ 全口径基准对照（>= 100 笔）Top 5")
    for idx, ((mc, xm), st) in enumerate(all_ranked[:5], 1):
        summary_lines.append(
            f"{idx}. **{mc} × {xm}**｜{st['n']}笔｜胜率 {st['win']:.1f}%｜均盈 {st['avg']:+.2f}%｜PF {st['pf']:.2f}｜盲 {st['bl']:+.2f}%｜熊 {st['br']:+.2f}%｜3仓 {st['tot_ret']:+.1f}%"
        )
    summary_txt = "\n".join(summary_lines) + "\n"

    for tp in list(dict.fromkeys([report_out, os.path.join("docs", "backtest_t1_6y_report.txt")])):
        d_dir = os.path.dirname(tp)
        if d_dir:
            os.makedirs(d_dir, exist_ok=True)
        with open(tp, "w", encoding="utf-8") as fp:
            fp.write(report)
    for stp in [os.path.join("docs", "backtest_t1_6y_summary.txt"), "backtest_t1_6y_summary.txt"]:
        d_dir = os.path.dirname(stp)
        if d_dir:
            os.makedirs(d_dir, exist_ok=True)
        with open(stp, "w", encoding="utf-8") as fp:
            fp.write(summary_txt)

    print(report, flush=True)
    print("\n✅ V32.2 全策略大样本战报与摘要已全部落盘！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.2 全策略大样本 20 路并发回测引擎")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--shard-idx", "--shard-id", "--shard", dest="shard_idx", type=int, default=None)
    ap.add_argument("--shard-total", "--shards", "--total", dest="shard_total", type=int, default=None)
    ap.add_argument("--shards-dir", dest="shards_dir", type=str, default=SHARDS_DIR_DEFAULT)
    ap.add_argument("--out", dest="report_out", type=str, default=REPORT_OUT_DEFAULT)
    args, _ = ap.parse_known_args()

    if args.merge:
        merge_and_write_report(args.shards_dir, args.report_out)
        return

    s_idx = args.shard_idx if args.shard_idx is not None else int(os.environ.get("SHARD_IDX", os.environ.get("SHARD_ID", "0")))
    s_tot = args.shard_total if args.shard_total is not None else int(os.environ.get("SHARD_TOTAL", "1"))
    if s_tot > 1:
        run_shard(s_idx, s_tot, args.shards_dir)
    else:
        payload = run_shard(0, 1, args.shards_dir)
        merge_and_write_report(args.shards_dir, args.report_out, inline_payloads=[payload])


if __name__ == "__main__":
    main()
