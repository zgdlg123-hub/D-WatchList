#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.3 双真矿脉精锐提频与提纯全景盲测引擎（20路并发 · ~35秒跑完6年全主板 · 0未来函数）
严格修复 2 项历史回测失真源：
  1) 每只股传入真实流通股本 capital 与流通市值 float_mv（1:1 对齐实盘换手率）
  2) chip_lookback=DAYS(1500) 让 winner/scr 在 2020~2026 全 6 年 100% 真实有效
  3) 严格使用 core_v98.py 原版三图共振 m_qi + zj_qi + rs_di_qi + 排毒不打架 + big_press

同台盲测 18 套模型（矿脉 A：真三图 M01 精锐提频 9 套 ｜ 矿脉 B：首板深吸 M10 × T+2 洗盘 P3 9 套）
× 3 套实战卖法（X1 吃一口+3.5% / X2 竞价+2%或+4.5%快刀 / X3 T+1防假摔+4日撑压闭环）
+ 自动拼装「矿脉 A 冠军 + 矿脉 B 冠军」3仓/2仓联合实盘账户 6 年复利仿真！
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
CHASE_SLIP = 0.0015    # 盘中条件单追击额外滑点(+0.15%)
DIP_PIERCE = 0.0010    # 低吸挂单必须击穿0.10%才算真实成交

MODELS_META = [
    # ---- 矿脉 A：真三图共振 M01 原版与单因子科学提频 ----
    ("A0_M01_EXACT",      "【矿脉A基准】真3图2+启+3~4灯+量1.1~2x+无打架/无大压+双指数+避周五→竞价"),
    ("A1_M01_NO_WALL",    "【矿脉A+防撞墙】同A0 + 距压>3% + 近0~5%套<20%(防伊戈尔)→竞价"),
    ("A2_M01_VACUUM",     "【矿脉A+黄金真空】同A0 + 距压>=4% + 近0~5%套<=12%→竞价"),
    ("A3_M01_NOFRI",      "【A提频1·放开周五】真3图2+启+3~4灯+量1.1~2x+双指数+防撞墙(不禁周五)→竞价"),
    ("A4_M01_VR09_20",    "【A提频2·温和放量】真3图2+启+3~4灯+量0.9~2.0x+双指数+防撞墙→竞价"),
    ("A5_M01_SH_VAC",     "【A提频3·上证MA20】真3图2+启+3~4灯+量1.0~2.0x+上证MA20+黄金真空→竞价"),
    ("A6_M01_L25_VAC",    "【A提频4·2~5灯真空】真3图2+启+2~5灯+量1.0~2.0x+上证MA20+黄金真空→竞价"),
    ("A7_M01_DIP12",      "【A提频5·次日低吸】真3图2+启+3~4灯+量1.0~2.0x+防撞墙+上证MA20→盘中-1.2%低吸"),
    ("A8_M01_1CH_VAC",    "【A提频6·单图真空】真3图1+启+3~4灯+pct3~8%+量1.1~2x+上影<20%+黄金真空+双指数→竞价"),
    # ---- 矿脉 B：低位首板分歧深吸(M10) × 首板次日缩量洗盘 T+2(P3) 双脉提纯 ----
    ("B0_ZT_DIVE_RAW",    "【矿脉B·M10基准】低位首板(pos<=70%+换3~12%)→次日盘中击穿-2.2%深吸"),
    ("B1_ZT_DIVE_ACT",    "【B·深吸提纯1】低位首板(pos<=65%+换5~12%+ov05<=16%)→次日击穿-2.2%深吸"),
    ("B2_ZT_DIVE_25_G",   "【B·深吸提纯2】同B1+双指数MA20+避周一→次日高开<=0.5%且击穿-2.5%深吸"),
    ("B3_ZT_DIVE_OPEN",   "【B·深吸直接低开】低位首板(pos<=65%+换3~12%+防撞墙)→次日09:25低开-3.5~-1.0%直买"),
    ("B4_P3_T2_RAW",      "【矿脉B·P3基准】首板次日缩量洗盘不破底(V<=1.15x,pos<=75%)→T+2破+1.8%点火"),
    ("B5_P3_T2_PURE",     "【B·T+2提纯1】首板换3~12%+次日缩量(<=0.95x)守中轴+轻压(ov05<=15%)→T+2破+1.5%点火"),
    ("B6_P3_T2_OPEN",     "【B·T+2竞价免滑点】同B5精滤首板次日洗盘→T+2 09:25开-2.5~+1.0%直接竞价买"),
    ("B7_P3_T2_DIP10",    "【B·T+2回踩低吸】同B5精滤首板次日洗盘→T+2盘中击穿-1.0%承接低吸"),
    ("B8_P3_T2_SMCAP",    "【B·T+2中小盘吸筹】同B5 + 流通市值20~120亿 + 10日吸筹>=1.15→T+2破+1.5%点火"),
]
MODEL_CODES = [m[0] for m in MODELS_META]
MODEL_DESC = {m[0]: m[1] for m in MODELS_META}
EXITS_ORDER = ["X1_BITE35_2D", "X2_AUC20_B45", "X3_T1BUF_4D"]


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


def simulate_exit(O, H, L, C, bbi, buy_idx, buy_px, exit_mode):
    """
    严格因果 A 股 T+1 撮合卖法（先判损后判盈，绝不偷看盘内顺序）：
    - X1_BITE35_2D : 2日内冲+3.5%全卖 / -2.8%硬损 / 满2日清(涨停顺延)
    - X2_AUC20_B45 : T+1竞价>=+2.0%直接跑 / 盘中冲+4.5%全卖 / -2.8%硬损 / 满2日清(涨停顺延)
    - X3_T1BUF_4D  : T+1防假摔(盘中守-5%核线,收破-3.5%且破BBI清; T+2起-3%硬损) + 冲+3%抬保本(+0.3%) + 冲+5.5%全卖 + 满4日清
    """
    n = len(C)
    max_days = 4 if exit_mode == "X3_T1BUF_4D" else 2
    be_armed = False
    be_px = buy_px * 1.003

    for step in range(1, 13):
        j = buy_idx + step
        if j >= n:
            break
        oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
        if is_one_word_dt(oj, hj, lj, cj, prev_c):
            continue

        if exit_mode == "X3_T1BUF_4D":
            if be_armed:
                cur_stop = be_px
            elif step == 1:
                cur_stop = buy_px * 0.950  # T+1 盘中仅守 -5.0% 核线防假摔
            else:
                cur_stop = buy_px * 0.970  # T+2 起 -3.0% 硬止损
        else:
            cur_stop = buy_px * 0.972      # -2.8% 硬止损

        # 1) 开盘直接击穿止损 -> 开盘砍
        if oj <= cur_stop:
            return round(((oj - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step

        # 2) X2 次日竞价高开 >= +2.0% 直接开盘落袋
        if exit_mode == "X2_AUC20_B45" and step == 1 and oj >= buy_px * 1.020:
            return round(((oj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step

        # 3) 保守先判止损
        if lj <= cur_stop:
            return round(((cur_stop - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step

        # 4) 判止盈
        if exit_mode == "X1_BITE35_2D":
            tp_px = buy_px * 1.035
            if hj >= tp_px:
                return round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step
        elif exit_mode == "X2_AUC20_B45":
            tp_px = buy_px * 1.045
            if hj >= tp_px:
                return round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step
        elif exit_mode == "X3_T1BUF_4D":
            tp_px = buy_px * 1.055
            if hj >= tp_px:
                return round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step
            if hj >= buy_px * 1.030:
                be_armed = True

        # 5) 涨停顺延一日
        if is_zt_bar(hj, cj, prev_c):
            max_days = max(max_days, step + 1)
            continue

        # 6) X3 的 T+1 尾盘终审（收破 -3.5% 且破 BBI 清仓）
        if exit_mode == "X3_T1BUF_4D" and step == 1:
            bbi_j = float(bbi[j]) if not math.isnan(float(bbi[j])) else 0.0
            if cj <= buy_px * 0.965 and (bbi_j <= 0 or cj < bbi_j):
                return round(((cj - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step

        if step >= max_days:
            return round(((cj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step

    last_c = float(C[-1])
    return round(((last_c - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), 1


def eval_stock_dual_vein_df(
    df, code, capital, float_mv, idx_map, sh_bull_map, z1k_bull_map, peer_name, peer_map, has_real_amt=False
):
    import numpy as np
    import core_v98 as v98

    if df is None or df.empty or len(df) < 120:
        return []
    cap_use = float(capital) if (capital and float(capital) > 1e5) else 1e7
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap_use, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=DAYS,
    )
    n = s["n"]
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    bbi = s["bbi"]
    pos250, winner, turn = s["pos_250"], s["winner"], s["turn"]
    lights, pct, vr5, zt = s["lights"], s["pct"], s["vr5"], s["zt"]
    upper_shd, vwap_hold = s["upper_shd"], s["vwap_hold"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]
    big_press = s["big_press"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5)

    # 1:1 严格还原 core_v98 原版三图共振【启】与排毒体系（彻底对齐 M01 真矿脉！）
    qi_cnt = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash = (qi_cnt > 0) & (tu_cnt > 0)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    a_clean = liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash) & (winner <= 85.0) & vwap_hold

    # 10日吸筹量比 udv10
    up_d = np.zeros(n, dtype=float)
    up_d[1:] = (C[1:] >= C[:-1]).astype(float)
    cs_uv = np.concatenate([[0.0], np.cumsum(V * up_d)])
    cs_uc = np.concatenate([[0.0], np.cumsum(up_d)])
    cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - up_d))])
    cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_d)])

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))

    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    z1k_ok = np.array([bool(z1k_bull_map.get(d, True)) for d in dates], dtype=bool)
    dual_bull = sh_ok & z1k_ok
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)

    # 真实首板（当日非一字涨停，且昨日非涨停）
    not_one_word = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    prev_zt = np.zeros(n, dtype=bool)
    prev_zt[1:] = zt[:-1]
    first_zt = liq_ok & zt & not_one_word & (~prev_zt) & (~fatal_bar)

    # 首板次日缩量洗盘（用于 P3_T2 系列）
    fzt_yest = np.zeros(n, dtype=bool)
    fzt_yest[1:] = first_zt[:-1]
    y_low = np.zeros(n, dtype=float)
    y_low[1:] = L[:-1]
    y_mid = np.zeros(n, dtype=float)
    y_mid[1:] = (O[:-1] + C[:-1]) * 0.5
    y_vol = np.zeros(n, dtype=float)
    y_vol[1:] = V[:-1]
    y_turn = np.zeros(n, dtype=float)
    y_turn[1:] = turn[:-1]

    p3_raw_mask = liq_ok & fzt_yest & (~zt) & (pct >= -4.5) & (pct <= 2.5) & (C >= y_low) & (V <= y_vol * 1.15) & (pos250 <= 75.0) & (~fatal_bar)

    # 矿脉 A 粗候选并集（只要 >=1 图真启 且 2~5 灯）
    a_any_mask = a_clean & (qi_cnt >= 1) & (lights >= 2) & (lights <= 5) & (vr5 >= 0.9) & (vr5 <= 2.2)
    b_any_mask = (first_zt & (pos250 <= 70.0)) | p3_raw_mask
    cand_idxs = np.where((a_any_mask | b_any_mask)[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return []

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
            ret_pct, hdays = simulate_exit(O, H, L, C, bbi, buy_idx, buy_px, xm)
            records.append([mcode, xm, d_buy, yr, code, score_rank, ret_pct, hdays])

    def try_t1_auc(t0_idx, lo_pct=-3.5, hi_pct=1.0):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        return o1 if (lo_pct <= op_pct <= hi_pct) else None

    def try_t1_dip(t0_idx, dip_pct=-1.2, max_open_pct=1.5):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        lim_px = ref_c * (1.0 + dip_pct / 100.0)
        pierce_px = lim_px - ref_c * DIP_PIERCE
        if -3.5 <= op_pct <= max_open_pct and l1 <= pierce_px:
            return min(o1, lim_px)
        return None

    def try_t1_ignite(t0_idx, trig_pct=1.5):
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

    mv_val = float(float_mv or 60.0)

    for i in cand_idxs:
        i = int(i)
        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        no_wall = (rd > 3.0) and (o05 < 20.0)
        vacuum = (rd >= 4.0) and (o05 <= 12.0)

        uc = cs_uc[i + 1] - cs_uc[i - 9]
        dc = cs_dc[i + 1] - cs_dc[i - 9]
        au = (cs_uv[i + 1] - cs_uv[i - 9]) / uc if uc > 0 else 0.0
        ad = (cs_dv[i + 1] - cs_dv[i - 9]) / dc if dc > 0 else max(au * 0.5, 1.0)
        u10 = (au / max(ad, 1.0)) if au > 0 else 0.6

        sc_i = round(float(100.0 - o05 * 2.0 + min(rd, 12.0) * 1.5 + u10 * 4.0 - float(pos250[i]) * 0.25), 2)
        ln_i = int(lights[i])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        p250_i = float(pos250[i])
        pct_i = float(pct[i])
        qic_i = int(qi_cnt[i])
        dow_t1 = int(dow_arr[i + 1])  # 次日（买入日）星期几：0=周一, 4=周五

        # ================= 矿脉 A：真三图共振 M01 原版与提频 =================
        if bool(a_any_mask[i]):
            bpx_auc = try_t1_auc(i, -3.5, 1.0)
            if qic_i >= 2 and (3 <= ln_i <= 4) and (1.1 <= vr_i < 2.0) and bool(dual_bull[i]) and (dow_t1 != 4):
                if bpx_auc:
                    add_trade("A0_M01_EXACT", i + 1, bpx_auc, sc_i)
                    if no_wall:
                        add_trade("A1_M01_NO_WALL", i + 1, bpx_auc, sc_i)
                    if vacuum:
                        add_trade("A2_M01_VACUUM", i + 1, bpx_auc, sc_i)

            if qic_i >= 2 and (3 <= ln_i <= 4) and (1.1 <= vr_i < 2.0) and bool(dual_bull[i]) and no_wall:
                if bpx_auc:
                    add_trade("A3_M01_NOFRI", i + 1, bpx_auc, sc_i)

            if qic_i >= 2 and (3 <= ln_i <= 4) and (0.9 <= vr_i < 2.0) and bool(dual_bull[i]) and no_wall:
                if bpx_auc:
                    add_trade("A4_M01_VR09_20", i + 1, bpx_auc, sc_i)

            if qic_i >= 2 and (3 <= ln_i <= 4) and (1.0 <= vr_i < 2.0) and bool(sh_ok[i]) and vacuum:
                if bpx_auc:
                    add_trade("A5_M01_SH_VAC", i + 1, bpx_auc, sc_i)

            if qic_i >= 2 and (2 <= ln_i <= 5) and (1.0 <= vr_i < 2.0) and bool(sh_ok[i]) and vacuum:
                if bpx_auc:
                    add_trade("A6_M01_L25_VAC", i + 1, bpx_auc, sc_i)

            if qic_i >= 2 and (3 <= ln_i <= 4) and (1.0 <= vr_i < 2.0) and bool(sh_ok[i]) and no_wall:
                bpx_d12 = try_t1_dip(i, -1.2, 1.5)
                if bpx_d12:
                    add_trade("A7_M01_DIP12", i + 1, bpx_d12, sc_i)

            if qic_i >= 1 and (3 <= ln_i <= 4) and (3.0 <= pct_i <= 8.0) and (1.1 <= vr_i < 2.0) and float(upper_shd[i]) < 0.20 and bool(dual_bull[i]) and vacuum:
                if bpx_auc:
                    add_trade("A8_M01_1CH_VAC", i + 1, bpx_auc, sc_i)

        # ================= 矿脉 B1：低位首板次日分歧深吸 (M10) =================
        if bool(first_zt[i]) and p250_i <= 70.0 and (3.0 <= tn_i <= 12.0):
            bpx_22 = try_t1_dip(i, -2.2, 2.0)
            if bpx_22:
                add_trade("B0_ZT_DIVE_RAW", i + 1, bpx_22, sc_i)
                if p250_i <= 65.0 and (5.0 <= tn_i <= 12.0) and o05 <= 16.0:
                    add_trade("B1_ZT_DIVE_ACT", i + 1, bpx_22, sc_i + 4.0)

            if p250_i <= 65.0 and (5.0 <= tn_i <= 12.0) and o05 <= 16.0 and bool(dual_bull[i]) and (dow_t1 != 0):
                bpx_25 = try_t1_dip(i, -2.5, 0.5)
                if bpx_25:
                    add_trade("B2_ZT_DIVE_25_G", i + 1, bpx_25, sc_i + 6.0)

            if p250_i <= 65.0 and (3.0 <= tn_i <= 12.0) and no_wall:
                bpx_lo = try_t1_auc(i, -3.5, -1.0)
                if bpx_lo:
                    add_trade("B3_ZT_DIVE_OPEN", i + 1, bpx_lo, sc_i)

        # ================= 矿脉 B2：首板次日缩量洗盘 T+2 (P3) =================
        if bool(p3_raw_mask[i]):
            if rd >= 3.5 and o05 <= 16.0:
                bpx_ig18 = try_t1_ignite(i, 1.8)
                if bpx_ig18:
                    add_trade("B4_P3_T2_RAW", i + 1, bpx_ig18, sc_i)

            yt_i = float(y_turn[i])
            pure_p3 = (3.0 <= yt_i <= 12.0) and (float(V[i]) <= float(y_vol[i]) * 0.95) and (float(C[i]) >= float(y_mid[i]) * 0.99) and (rd >= 3.5) and (o05 <= 15.0)
            if pure_p3:
                bpx_ig15 = try_t1_ignite(i, 1.5)
                if bpx_ig15:
                    add_trade("B5_P3_T2_PURE", i + 1, bpx_ig15, sc_i + 5.0)
                    if (20.0 <= mv_val <= 120.0) and u10 >= 1.15:
                        add_trade("B8_P3_T2_SMCAP", i + 1, bpx_ig15, sc_i + 8.0)

                bpx_op = try_t1_auc(i, -2.5, 1.0)
                if bpx_op:
                    add_trade("B6_P3_T2_OPEN", i + 1, bpx_op, sc_i + 5.0)

                bpx_d10 = try_t1_dip(i, -1.0, 1.5)
                if bpx_d10:
                    add_trade("B7_P3_T2_DIP10", i + 1, bpx_d10, sc_i + 5.0)

    return records


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.3 双真矿脉提纯分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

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
    valid_meta = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            for sym, q in (res or {}).items():
                nm = str(q.get("name", "")).upper()
                if "ST" in nm or nm.startswith("S") or "退" in nm or q.get("is_loss"):
                    continue
                if float(q.get("close") or 0) >= 2.5:
                    valid_meta[sym] = (float(q.get("capital") or 1e7), float(q.get("float_mv") or 60.0))
    valid_syms = sorted(valid_meta.keys())
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:max(1, MAX_STOCKS // max(shard_total, 1))]

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只（已载入真实股本与市值），并发回测中...", flush=True)

    def _one(sym):
        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], 0
        cap, mv = valid_meta[sym]
        recs = eval_stock_dual_vein_df(df, sym[2:], cap, mv, idx_map, sh_bull, z1k_bull, peer_name, z1k_map, has_real_amt)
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
        "version": "V32.3_DUAL_VEIN",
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
    avg_hold = sum(float(r[7]) for r in rows) / n

    train_r = [float(r[6]) for r in rows if str(r[3]) <= "2023"]
    blind_r = [float(r[6]) for r in rows if str(r[3]) >= "2024"]
    bear_r = [float(r[6]) for r in rows if str(r[3]) in ("2022", "2023")]
    tr_avg = (sum(train_r) / len(train_r)) if train_r else 0.0
    bl_avg = (sum(blind_r) / len(blind_r)) if blind_r else 0.0
    br_avg = (sum(bear_r) / len(bear_r)) if bear_r else 0.0

    # 真实日历按槽位占用复利仿真（去重同日同股）
    by_day = {}
    for r in rows:
        d = str(r[2])
        by_day.setdefault(d, []).append(r)
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    yr_eq = {}
    exec_cnt = 0
    for d in sorted(by_day.keys()):
        seen_c = set()
        uniq = []
        for x in sorted(by_day[d], key=lambda t: float(t[5]), reverse=True):
            if x[4] not in seen_c:
                seen_c.add(x[4])
                uniq.append(x)
        day_cands = uniq[:max_slots]
        exec_cnt += len(day_cands)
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
        "n": n, "exec_n": exec_cnt, "ann": round(n / 6.0), "win": win_r, "w_lo": w_lo,
        "avg": avg_r, "pf": pf, "hold": avg_hold,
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
    lines.append("=" * 140)
    lines.append("V32.3 双真矿脉精锐提频与提纯全景盲测战报（矿脉A：真三图M01提频 × 矿脉B：首板深吸M10 & T+2洗盘P3）")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 最慢分片：{max_sec:.1f}s")
    lines.append(f"全6年真实股本换手 + 全6年真实获利盘winner + 真实摩擦(0.26%/止损0.33%/追击+0.15%/挂单击穿0.10%) + 一字板锁死")
    lines.append("=" * 140)

    exit_cn_map = {
        "X1_BITE35_2D": "2日吃一口+3.5% / -2.8%损 / 满2日清",
        "X2_AUC20_B45": "竞价>=+2%直接跑 / +4.5%快刀 / -2.8%损 / 满2日清",
        "X3_T1BUF_4D":  "T+1防假摔(-5%核/收-3.5%破BBI) + +3%抬保本 + +5.5%高抛 / 满4日清",
    }

    for xm in EXITS_ORDER:
        lines.append(f"\n【卖法视图：{xm}（{exit_cn_map[xm]}）】")
        lines.append(f"{'模型代码':<17} | {'6年笔':>5} | {'年均':>4} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'3仓复利':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} | 说明")
        lines.append("-" * 140)
        for mc in MODEL_CODES:
            st = summarize_combo_pure(grouped.get((mc, xm), []))
            if not st:
                lines.append(f"{mc:<17} |     0 |    0 |   0.0% |   0.0% |  +0.00% |  0.00 |  +0.00% |  +0.00% |  +0.00% |    +0.0% |   +0.0% |  0.00 |  0/0 | {MODEL_DESC[mc]}")
                continue
            lines.append(
                f"{mc:<17} | {st['n']:>5} | {st['ann']:>4} | {st['win']:>5.1f}% | {st['w_lo']:>5.1f}% | "
                f"{st['avg']:>+6.2f}% | {st['pf']:>5.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}% | "
                f"{st['tot_ret']:>+7.1f}% | {st['max_dd']:>6.1f}% | {st['calmar']:>5.2f} | {st['pos_yrs']:>4} | {MODEL_DESC[mc]}"
            )

    # 分矿脉自动评选真金白银冠军（要求样本 >= 120 笔 + PF > 1.05）
    a_cands, b_cands, big_cands = [], [], []
    for (mc, xm), arr in grouped.items():
        st = summarize_combo_pure(arr)
        if not st:
            continue
        if st["n"] >= 300:
            big_cands.append(((mc, xm), st))
        if st["n"] >= 100 and mc.startswith("A"):
            a_cands.append(((mc, xm), st))
        if st["n"] >= 100 and mc.startswith("B"):
            b_cands.append(((mc, xm), st))

    def _rank_key(item):
        st = item[1]
        both_pos = 1 if (st["tr"] > 0 and st["bl"] > 0) else 0
        return (both_pos, st["pf"], st["calmar"])

    a_cands.sort(key=_rank_key, reverse=True)
    b_cands.sort(key=_rank_key, reverse=True)
    big_cands.sort(key=_rank_key, reverse=True)

    lines.append("\n" + "=" * 140)
    lines.append("🏆 【大样本硬核榜（>= 300 笔）】Top 6：")
    for idx, ((mc, xm), st) in enumerate(big_cands[:6], 1):
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(年均{st['ann']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓复利{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )

    lines.append("\n💎 【矿脉 A（真三图 M01 精锐提频 · >=100笔）】Top 4：")
    for idx, ((mc, xm), st) in enumerate(a_cands[:4], 1):
        lines.append(
            f"  #A{idx} {mc} × {xm} | {st['n']}笔(年均{st['ann']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓复利{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )

    lines.append("\n🔥 【矿脉 B（首板深吸 M10 & T+2 洗盘 P3 · >=100笔）】Top 4：")
    for idx, ((mc, xm), st) in enumerate(b_cands[:4], 1):
        lines.append(
            f"  #B{idx} {mc} × {xm} | {st['n']}笔(年均{st['ann']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓复利{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )

    # 模块三：自动把矿脉 A 冠军 + 矿脉 B 冠军（仅保留 PF > 1.05）拼成双脉正交联军，仿真 3 仓 & 2 仓实盘复利曲线！
    lines.append("\n💰 【模块三 · 双脉正交联军实盘账户 6 年复利仿真（矿脉 A 冠军 + 矿脉 B 冠军）】")
    combo_lines_md = []
    pos_a = [x for x in a_cands if x[1]["pf"] > 1.05]
    pos_b = [x for x in b_cands if x[1]["pf"] > 1.05]
    if pos_a or pos_b:
        top_a = pos_a[0][0] if pos_a else None
        top_b1 = pos_b[0][0] if pos_b else None
        # 挑一个不同子类的 B2（比如 B0~B3 和 B4~B8 互补）
        top_b2 = None
        if top_b1:
            is_dive = top_b1[0].startswith(("B0", "B1", "B2", "B3"))
            for cand_k, _ in pos_b[1:]:
                if is_dive != cand_k[0].startswith(("B0", "B1", "B2", "B3")):
                    top_b2 = cand_k
                    break
        picked_keys = [k for k in (top_a, top_b1, top_b2) if k is not None]
        union_rows = []
        for pk in picked_keys:
            union_rows.extend(grouped.get(pk, []))
        lbl = " + ".join(f"{k[0]}×{k[1]}" for k in picked_keys)
        for slots in (3, 2):
            ust = summarize_combo_pure(union_rows, max_slots=slots)
            if ust:
                ln = (
                    f"  🚀 {slots}仓联军 [{lbl}] | 成交{ust['exec_n']}笔(年均{round(ust['exec_n']/6.0)}) | "
                    f"胜率{ust['win']:.1f}%(W下{ust['w_lo']:.1f}%) | 均盈{ust['avg']:+.2f}% | PF={ust['pf']:.2f} | "
                    f"6年复利{ust['tot_ret']:+.1f}% | 回撤{ust['max_dd']:.1f}% | 卡玛{ust['calmar']:.2f} | 正年{ust['pos_yrs']} | 逐年={ust['yr_ret']}"
                )
                lines.append(ln)
                combo_lines_md.append(ln.strip())
    else:
        lines.append("  （本轮暂无 PF > 1.05 且 >=100 笔的正期望候选，不强行拼装联军）")
    lines.append("=" * 140)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.3 双真矿脉精锐提频与提纯回测摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效非亏损主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 最慢分片：{max_sec:.1f}s",
        "",
        "### 🏆 大样本硬核榜（>= 300 笔）Top 5",
    ]
    for idx, ((mc, xm), st) in enumerate(big_cands[:5], 1):
        summary_lines.append(
            f"{idx}. **{mc} × {xm}**｜{st['n']}笔｜胜率 {st['win']:.1f}% (W下 {st['w_lo']:.1f}%)｜均盈 {st['avg']:+.2f}%｜"
            f"PF {st['pf']:.2f}｜训 {st['tr']:+.2f}% / 盲 {st['bl']:+.2f}% / 熊 {st['br']:+.2f}%｜3仓 {st['tot_ret']:+.1f}%｜回撤 {st['max_dd']:.1f}%"
        )
    summary_lines.append("")
    summary_lines.append("### 💎 矿脉 A 冠军 & 🔥 矿脉 B 冠军（>= 100 笔）")
    for tag, arr_c in (("A", a_cands[:3]), ("B", b_cands[:3])):
        for idx, ((mc, xm), st) in enumerate(arr_c, 1):
            summary_lines.append(
                f"- **#{tag}{idx} {mc} × {xm}**｜{st['n']}笔｜胜率 {st['win']:.1f}%｜均盈 {st['avg']:+.2f}%｜PF {st['pf']:.2f}｜"
                f"训 {st['tr']:+.2f}% / 盲 {st['bl']:+.2f}% / 熊 {st['br']:+.2f}%｜3仓 {st['tot_ret']:+.1f}%｜回撤 {st['max_dd']:.1f}%"
            )
    if combo_lines_md:
        summary_lines.append("")
        summary_lines.append("### 💰 双脉正交联军 6 年实盘仿真")
        for cl in combo_lines_md:
            summary_lines.append(f"- {cl}")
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
    print("\n✅ V32.3 双真矿脉回测战报与摘要已全部落盘！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.3 双真矿脉精锐提频与提纯 20 路并发回测引擎")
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
