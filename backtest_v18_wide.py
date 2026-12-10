#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.4 打破黑盒 · 10大原子基因消融 × 阶梯大样本提纯全景盲测引擎
（20路并发 · 自动补齐6年完整K线防腾讯640根截断 · 0未来函数 · 无numpy纯净合并）

解决两大核心痛点：
  1) 为什么之前 M01 只有 101 笔？因为 core_v98 的 m_qi/zj_qi/rs_di_qi 内部写死了 13 道硬闸门
     (scr<=15 + pct>=4% + 上影<20% + 3~4灯 + vr5>=1.15)，外面怎么放宽都放不开！
  2) 本轮彻底拆解出 10 个独立原子基因，从 4000~8000 笔超大样本底座出发：
     - 模块一（F00~F11）：单因子消融归因，看每个基因到底值多少胜率和PF（绝不靠猜）
     - 模块二（L1~L6）：阶梯提纯漏斗（2000笔 → 900笔 → 500笔 → 300笔 → 150笔），
       精准定位【大样本 >=300笔 + 训盲双正 + 回撤可控】的职业超短线黄金甜点区！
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
DIP_PIERCE = 0.0010    # 低吸挂单必须击穿0.10%才算真实成交

MODELS_META = [
    # ---- 模块一：大样本底座 + 10大原子基因单因子消融（看每个条件单独的真实含金量） ----
    ("F00_BASE_WIDE",      "【底座】低中位起势阳(pos<=60%+g60<38%+pct2.5~8.5%+量1~2.2x+站均价+无大压)→竞价"),
    ("F01_ADD_PCT35",      "【单基因+涨幅】底座 + 涨幅提高到 3.5%~8.5% → 竞价"),
    ("F02_ADD_BALD22",     "【单基因+光头】底座 + 上影线 < 22%(强收口) → 竞价"),
    ("F03_ADD_SCR18",      "【单基因+筹聚18】底座 + 筹码集中度 scr <= 18 → 竞价"),
    ("F04_ADD_SCR15",      "【单基因+筹聚15】底座 + 筹码严集中 scr <= 15 → 竞价"),
    ("F05_ADD_WIN70",      "【单基因+获利盘】底座 + 获利盘 winner <= 70% → 竞价"),
    ("F06_ADD_L34",        "【单基因+3~4灯】底座 + 六灯限定 3~4灯(起势位) → 竞价"),
    ("F07_ADD_FLOW_RS",    "【单基因+资雷】底座 + 资金流净入(net>=0.15/zj升) + 跑赢宽基(alpha>=0.8) → 竞价"),
    ("F08_ADD_NOWALL",     "【单基因+防撞墙】底座 + 距压>3% + 近0~5%套<20%(防伊戈尔) → 竞价"),
    ("F09_ADD_VACUUM",     "【单基因+黄金真空】底座 + 距压>=4% + 近0~5%套<=12% → 竞价"),
    ("F10_ADD_DUAL_BULL",  "【单基因+双指数】底座 + 上证>=MA20 且 中证1000>=MA20 → 竞价"),
    ("F11_BASE_DIP12",     "【单基因+改低吸】同底座不抢竞价 → 改次日盘中击穿 -1.2% 承接低吸"),
    # ---- 模块二：阶梯大样本提纯漏斗（2000笔 → 900笔 → 500笔 → 300笔 → 150笔 竞价 vs 低吸同台PK） ----
    ("L1_WIDE_AUC",        "【阶梯1·宽提纯·竞价】底座+上影<28%+资雷共振+防撞墙(不卡scr15/pct4)→竞价"),
    ("L1_WIDE_DIP",        "【阶梯1·宽提纯·低吸】同L1宽提纯 → 次日盘中击穿 -1.2% 低吸"),
    ("L2_MID_AUC",         "【阶梯2·中提纯·竞价】L1 + pct>=3.0% + scr<=18 + winner<=75% + 2~5灯 → 竞价"),
    ("L2_MID_DIP",         "【阶梯2·中提纯·低吸】同L2中提纯 → 次日盘中击穿 -1.2% 低吸"),
    ("L3_CORE_AUC",        "【阶梯3·精提纯·竞价】L2 + 上影<22% + 3~4灯 + 量1.05~2x + 上证MA20 → 竞价"),
    ("L3_CORE_DIP",        "【阶梯3·精提纯·低吸】同L3精提纯 → 次日盘中击穿 -1.2% 低吸"),
    ("L4_ELITE_AUC",       "【阶梯4·双指真空·竞价】L3 + pct>=3.5% + 双指数MA20 + 避周五(scr<=18) → 竞价"),
    ("L4_ELITE_DIP",       "【阶梯4·双指真空·低吸】L3 + pct>=3.5% + 上证MA20 + 黄金真空 → 盘中 -1.2% 低吸"),
    ("L5_VAC_ALL_AUC",     "【阶梯5·黄金真空·竞价】底座+上影<22%+pct>=3.2%+资雷+scr<=18+黄金真空+双指数→竞价"),
    ("L5_VAC_ALL_DIP",     "【阶梯5·黄金真空·低吸】同L5黄金真空(放宽单指数上证MA20) → 盘中 -1.2% 低吸"),
    ("L6_M01_REF_AUC",     "【原版对照·竞价】原版真三图2+启(A1) + 防撞墙 + 双指数 + 避周五 → 竞价"),
    ("L6_M01_REF_DIP",     "【原版对照·低吸】原版真三图2+启(A7) + 防撞墙 + 上证MA20 → 盘中 -1.2% 低吸"),
]
MODEL_CODES = [m[0] for m in MODELS_META]
MODEL_DESC = {m[0]: m[1] for m in MODELS_META}
EXITS_ORDER = ["X2_AUC20_B45", "X1_BITE35_2D"]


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


def fetch_full_6y_kline(sym: str, days: int = 1500):
    """防腾讯 640 根截断补齐器：若回退到腾讯只拿到 2024~2026，则自动分段补拉 2020~2023 并无缝拼接！"""
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    df, src, has_real_amt = v98.fetch_daily_kline(sym, days=days, qfq=True)
    if df is None or df.empty:
        return pd.DataFrame(), src, False
    if len(df) >= 950:
        return df, src, has_real_amt

    # 检查最早日期，如果晚于 2021-06-01 且来自腾讯(约640根截断)，补拉 2020-01-01 ~ 最早日期前一日
    first_d = str(df["date"].iloc[0])
    if first_d <= "2021-06-01":
        return df, src, has_real_amt

    try:
        end_dt = (datetime.date.fromisoformat(first_d) - datetime.timedelta(days=1)).isoformat()
        sess = v98.get_session()
        extra_chunks = []
        for s_dt, e_dt in (("2020-01-01", min("2022-06-30", end_dt)), ("2022-07-01", end_dt)):
            if s_dt > e_dt:
                continue
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,{s_dt},{e_dt},640,qfq"
            r = sess.get(url, timeout=6).json()
            node = r.get("data", {}).get(sym, {})
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(v98.to_float, row[1:6])
                    if c <= 0:
                        continue
                    est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                    data.append((row[0], o, h, l, c, v, est_amt, np.nan))
                if data:
                    extra_chunks.append(pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]))
        if extra_chunks:
            full_df = pd.concat(extra_chunks + [df], ignore_index=True)
            full_df = full_df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
            return full_df, src + "+分段补齐", has_real_amt
    except Exception:
        pass
    return df, src, has_real_amt


def simulate_exit(O, H, L, C, buy_idx, buy_px, exit_mode):
    """严格因果 A 股 T+1 撮合（先判止损后判止盈，绝不偷看盘内顺序）"""
    n = len(C)
    stop_px = buy_px * 0.972  # -2.8% 硬止损
    max_days = 2

    for step in range(1, 13):
        j = buy_idx + step
        if j >= n:
            break
        oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
        if is_one_word_dt(oj, hj, lj, cj, prev_c):
            continue

        if oj <= stop_px:
            return round(((oj - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step

        if exit_mode == "X2_AUC20_B45" and step == 1 and oj >= buy_px * 1.020:
            return round(((oj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step

        if lj <= stop_px:
            return round(((stop_px - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step

        tp_px = buy_px * (1.045 if exit_mode == "X2_AUC20_B45" else 1.035)
        if hj >= tp_px:
            return round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step

        if is_zt_bar(hj, cj, prev_c):
            max_days = max(max_days, step + 1)
            continue

        if step >= max_days:
            return round(((cj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step

    last_c = float(C[-1])
    return round(((last_c - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), 1


def eval_stock_ablation_df(
    df, code, capital, idx_map, sh_bull_map, z1k_bull_map, peer_name, peer_map, has_real_amt=False
):
    import numpy as np
    import core_v98 as v98

    if df is None or df.empty or len(df) < 120:
        return [], {}
    cap_use = float(capital) if (capital and float(capital) > 1e5) else 1e7
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap_use, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=DAYS,
    )
    n = s["n"]
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    yr_cov = {}
    for d in dates:
        yr_cov[d[:4]] = 1

    pos250, gain60, winner, scr = s["pos_250"], s["gain60"], s["winner"], s["scr"]
    lights, pct, vr5, zt, turn = s["lights"], s["pct"], s["vr5"], s["zt"], s["turn"]
    upper_shd, vwap_hold = s["upper_shd"], s["vwap_hold"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]
    big_press = s["big_press"]
    net_flow, zj_flow, alpha_id, rs_peer = s["net_flow"], s["zj_flow"], s["alpha_id"], s["rs_peer"]
    ma5, ma10 = s["ma5"], s["ma10"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5)

    qi_cnt_ref = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
    tu_cnt_ref = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_ref = (qi_cnt_ref > 0) & (tu_cnt_ref > 0)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]

    # 资金流向上 & 强于宽基原子因子（独立于 m_qi/zj_qi 黑盒，可自由组合！）
    zj_up = np.zeros(n, dtype=bool)
    zj_up[1:] = zj_flow[1:] > zj_flow[:-1]
    rs_up = np.zeros(n, dtype=bool)
    rs_up[1:] = rs_peer[1:] > rs_peer[:-1]
    flow_rs_ok = (net_flow >= 0.15) & zj_up & (alpha_id >= 0.8) & rs_up

    above_short_ma = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    # 大样本干净起势底座（打破黑盒！不写死 scr<=15 / pct>=4% / 上影<20% / 3~4灯）
    base_wide = (
        liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref)
        & (C > O) & vwap_hold & above_short_ma
        & (pos250 <= 60.0) & (gain60 < 38.0) & (winner <= 85.0)
        & (pct >= 2.5) & (pct <= 8.5) & (vr5 >= 1.0) & (vr5 <= 2.2) & (turn >= 2.0)
    )
    m01_ref_cand = (
        liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref) & (winner <= 85.0) & vwap_hold
        & (qi_cnt_ref >= 2) & (lights >= 3) & (lights <= 4) & (vr5 >= 1.0) & (vr5 < 2.0)
    )

    cand_idxs = np.where((base_wide | m01_ref_cand)[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))

    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    z1k_ok = np.array([bool(z1k_bull_map.get(d, True)) for d in dates], dtype=bool)
    dual_bull = sh_ok & z1k_ok
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)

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
            ret_pct, hdays = simulate_exit(O, H, L, C, buy_idx, buy_px, xm)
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

    for i in cand_idxs:
        i = int(i)
        bpx_auc = try_t1_auc(i, -3.5, 1.0)
        bpx_dip = try_t1_dip(i, -1.2, 1.5)
        if (bpx_auc is None) and (bpx_dip is None):
            continue

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        no_wall = (rd > 3.0) and (o05 < 20.0)
        vacuum = (rd >= 4.0) and (o05 <= 12.0)

        pct_i = float(pct[i])
        shd_i = float(upper_shd[i])
        scr_i = float(scr[i])
        win_i = float(winner[i])
        ln_i = int(lights[i])
        vr_i = float(vr5[i])
        fr_i = bool(flow_rs_ok[i])
        sh_i = bool(sh_ok[i])
        db_i = bool(dual_bull[i])
        dow_t1 = int(dow_arr[i + 1])

        sc_i = round(float(100.0 - o05 * 2.0 + min(rd, 12.0) * 1.5 - scr_i * 0.5 - float(pos250[i]) * 0.2), 2)

        # ---- 模块一：底座 + 10 大原子基因单因子消融 ----
        if bool(base_wide[i]):
            if bpx_auc:
                add_trade("F00_BASE_WIDE", i + 1, bpx_auc, sc_i)
                if pct_i >= 3.5:
                    add_trade("F01_ADD_PCT35", i + 1, bpx_auc, sc_i)
                if shd_i < 0.22:
                    add_trade("F02_ADD_BALD22", i + 1, bpx_auc, sc_i)
                if scr_i <= 18.0:
                    add_trade("F03_ADD_SCR18", i + 1, bpx_auc, sc_i)
                if scr_i <= 15.0:
                    add_trade("F04_ADD_SCR15", i + 1, bpx_auc, sc_i)
                if win_i <= 70.0:
                    add_trade("F05_ADD_WIN70", i + 1, bpx_auc, sc_i)
                if 3 <= ln_i <= 4:
                    add_trade("F06_ADD_L34", i + 1, bpx_auc, sc_i)
                if fr_i:
                    add_trade("F07_ADD_FLOW_RS", i + 1, bpx_auc, sc_i)
                if no_wall:
                    add_trade("F08_ADD_NOWALL", i + 1, bpx_auc, sc_i)
                if vacuum:
                    add_trade("F09_ADD_VACUUM", i + 1, bpx_auc, sc_i)
                if db_i:
                    add_trade("F10_ADD_DUAL_BULL", i + 1, bpx_auc, sc_i)
            if bpx_dip:
                add_trade("F11_BASE_DIP12", i + 1, bpx_dip, sc_i)

            # ---- 模块二：阶梯提纯漏斗（L1 ~ L5） ----
            hit_l1 = (shd_i < 0.28) and fr_i and no_wall
            if hit_l1:
                if bpx_auc:
                    add_trade("L1_WIDE_AUC", i + 1, bpx_auc, sc_i)
                if bpx_dip:
                    add_trade("L1_WIDE_DIP", i + 1, bpx_dip, sc_i)

                hit_l2 = (pct_i >= 3.0) and (scr_i <= 18.0) and (win_i <= 75.0) and (2 <= ln_i <= 5)
                if hit_l2:
                    if bpx_auc:
                        add_trade("L2_MID_AUC", i + 1, bpx_auc, sc_i)
                    if bpx_dip:
                        add_trade("L2_MID_DIP", i + 1, bpx_dip, sc_i)

                    hit_l3 = (shd_i < 0.22) and (3 <= ln_i <= 4) and (1.05 <= vr_i < 2.0) and sh_i
                    if hit_l3:
                        if bpx_auc:
                            add_trade("L3_CORE_AUC", i + 1, bpx_auc, sc_i)
                        if bpx_dip:
                            add_trade("L3_CORE_DIP", i + 1, bpx_dip, sc_i)

                        if pct_i >= 3.5 and db_i and (dow_t1 != 4) and bpx_auc:
                            add_trade("L4_ELITE_AUC", i + 1, bpx_auc, sc_i)
                        if pct_i >= 3.5 and vacuum and bpx_dip:
                            add_trade("L4_ELITE_DIP", i + 1, bpx_dip, sc_i)

            # L5: 绕开 3~4 灯硬限制，专注【光头 + 涨幅>=3.2% + 资雷 + scr<=18 + 黄金真空】
            if (shd_i < 0.22) and (pct_i >= 3.2) and fr_i and (scr_i <= 18.0) and vacuum:
                if db_i and bpx_auc:
                    add_trade("L5_VAC_ALL_AUC", i + 1, bpx_auc, sc_i)
                if sh_i and bpx_dip:
                    add_trade("L5_VAC_ALL_DIP", i + 1, bpx_dip, sc_i)

        # ---- 原版对照 L6（A1 / A7） ----
        if bool(m01_ref_cand[i]) and no_wall:
            if (vr_i >= 1.1) and db_i and (dow_t1 != 4) and bpx_auc:
                add_trade("L6_M01_REF_AUC", i + 1, bpx_auc, sc_i)
            if sh_i and bpx_dip:
                add_trade("L6_M01_REF_DIP", i + 1, bpx_dip, sc_i)

    return records, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.4 原子基因消融分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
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
                    valid_meta[sym] = float(q.get("capital") or 1e7)
    valid_syms = sorted(valid_meta.keys())
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:max(1, MAX_STOCKS // max(shard_total, 1))]

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，开始全6年无截断拉取与消融回测...", flush=True)

    def _one(sym):
        df, _, has_real_amt = fetch_full_6y_kline(sym, days=DAYS)
        if df is None or df.empty or len(df) < 120:
            return [], 0, {}
        recs, yr_cov = eval_stock_ablation_df(df, sym[2:], valid_meta[sym], idx_map, sh_bull, z1k_bull, peer_name, z1k_map, has_real_amt)
        return recs, len(df), yr_cov

    all_recs = []
    bars_cnt = 0
    yr_stock_cnt = {}
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(_one, sym): sym for sym in valid_syms}
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                recs, bc, yc = fut.result()
                bars_cnt += bc
                for yk in yc.keys():
                    yr_stock_cnt[yk] = yr_stock_cnt.get(yk, 0) + 1
                if recs:
                    all_recs.extend(recs)
            except Exception:
                pass
            if done_cnt % 40 == 0 or done_cnt == len(valid_syms):
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 样本 {len(all_recs)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.4_FACTOR_ABLATION",
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "stocks_cnt": len(valid_syms),
        "bars_cnt": bars_cnt,
        "yr_stock_cnt": yr_stock_cnt,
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
    tr_n, bl_n = len(train_r), len(blind_r)
    tr_avg = (sum(train_r) / tr_n) if tr_n else 0.0
    bl_avg = (sum(blind_r) / bl_n) if bl_n else 0.0
    br_avg = (sum(bear_r) / len(bear_r)) if bear_r else 0.0

    by_day = {}
    for r in rows:
        by_day.setdefault(str(r[2]), []).append(r)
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
        "n": n, "exec_n": exec_cnt, "ann": round(n / 6.0), "tr_n": tr_n, "bl_n": bl_n,
        "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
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
    yr_cov_tot = {}
    all_recs = []
    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        all_recs.extend(p.get("records") or [])

    grouped = {}
    for r in all_recs:
        grouped.setdefault((r[0], r[1]), []).append(r)

    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 146)
    lines.append("V32.4 打破黑盒 · 10大原子基因消融 × 阶梯大样本提纯全景盲测战报（全6年防截断补齐）")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 最慢分片：{max_sec:.1f}s")
    lines.append(f"逐年股票覆盖：{cov_str}")
    lines.append(f"真实摩擦：正常{FRIC_NORMAL*100:.2f}% / 止损{FRIC_STOP*100:.2f}% / 低吸穿价{DIP_PIERCE*100:.2f}% / 一字涨跌停锁死 / 全6年真实股本+获利盘")
    lines.append("=" * 146)

    for xm in EXITS_ORDER:
        xm_cn = "竞价>=+2%直接跑 / +4.5%快刀 / -2.8%损 / 2日清" if xm == "X2_AUC20_B45" else "2日吃一口+3.5% / -2.8%损 / 2日清"
        lines.append(f"\n【卖法视图：{xm}（{xm_cn}）】")
        lines.append(f"{'模型代码':<17} | {'6年笔':>5} | {'训/盲笔':>9} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'3仓复利':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} | 说明")
        lines.append("-" * 146)
        base_st = summarize_combo_pure(grouped.get(("F00_BASE_WIDE", xm), []))
        for mc in MODEL_CODES:
            if mc == "L1_WIDE_AUC":
                lines.append("-" * 146)
            st = summarize_combo_pure(grouped.get((mc, xm), []))
            if not st:
                lines.append(f"{mc:<17} |     0 |       0/0 |   0.0% |   0.0% |  +0.00% |  0.00 |  +0.00% |  +0.00% |  +0.00% |    +0.0% |   +0.0% |  0.00 |  0/0 | {MODEL_DESC[mc]}")
                continue
            tb_s = f"{st['tr_n']}/{st['bl_n']}"
            lines.append(
                f"{mc:<17} | {st['n']:>5} | {tb_s:>9} | {st['win']:>5.1f}% | {st['w_lo']:>5.1f}% | "
                f"{st['avg']:>+6.2f}% | {st['pf']:>5.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}% | "
                f"{st['tot_ret']:>+7.1f}% | {st['max_dd']:>6.1f}% | {st['calmar']:>5.2f} | {st['pos_yrs']:>4} | {MODEL_DESC[mc]}"
            )

    # 原子基因边际贡献排行榜（相对 F00_BASE_WIDE 在 X2 卖法下的均盈与PF净增量）
    xm_main = "X2_AUC20_B45"
    base_m = summarize_combo_pure(grouped.get(("F00_BASE_WIDE", xm_main), []))
    lines.append("\n" + "=" * 146)
    lines.append("🔬 【模块一 · 10大原子基因单因子边际贡献排行榜（基于 X2 卖法 · 相对大样本底座 F00 的真实提升）】")
    if base_m:
        lines.append(f"  底座 F00_BASE_WIDE：{base_m['n']}笔 | 胜率{base_m['win']:.1f}% | 均盈{base_m['avg']:+.2f}% | PF={base_m['pf']:.2f} | 训{base_m['tr']:+.2f}% / 盲{base_m['bl']:+.2f}%")
        f_deltas = []
        for mc in MODEL_CODES:
            if not mc.startswith("F") or mc == "F00_BASE_WIDE":
                continue
            st = summarize_combo_pure(grouped.get((mc, xm_main), []))
            if not st:
                continue
            f_deltas.append((mc, st, st["avg"] - base_m["avg"], st["pf"] - base_m["pf"], st["win"] - base_m["win"]))
        f_deltas.sort(key=lambda x: x[2], reverse=True)
        for idx, (mc, st, d_avg, d_pf, d_win) in enumerate(f_deltas, 1):
            verdict = "✅真金基因" if (d_avg >= 0.08 and d_pf >= 0.05) else ("🟡温和正向" if d_avg > 0 else "🔴负向/噪声")
            lines.append(
                f"  #{idx:>2} {mc:<17} | 留存{st['n']:>5}笔({st['n']/max(base_m['n'],1)*100:>4.1f}%) | "
                f"均盈{st['avg']:+.2f}%({d_avg:+.2f}%) | PF={st['pf']:.2f}({d_pf:+.2f}) | 胜率{st['win']:.1f}%({d_win:+.1f}%) | {verdict}"
            )

    # 大样本阶梯冠军榜（>= 300 笔 & >= 500 笔）
    big300 = []
    big500 = []
    for (mc, xm), arr in grouped.items():
        if not mc.startswith("L"):
            continue
        st = summarize_combo_pure(arr)
        if not st:
            continue
        if st["n"] >= 300:
            big300.append(((mc, xm), st))
        if st["n"] >= 500:
            big500.append(((mc, xm), st))

    def _rk(item):
        st = item[1]
        both_pos = 1 if (st["tr"] > 0 and st["bl"] > 0) else 0
        return (both_pos, st["pf"], st["calmar"])

    big300.sort(key=_rk, reverse=True)
    big500.sort(key=_rk, reverse=True)

    lines.append("\n🏆 【大样本甜点区冠军榜（阶梯模型 L1~L6 · 强制样本 >= 300 笔）】Top 6：")
    for idx, ((mc, xm), st) in enumerate(big300[:6], 1):
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(训{st['tr_n']}/盲{st['bl_n']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )
    if not big300:
        lines.append("  （暂无 >=300 笔阶梯组合）")

    lines.append("\n💪 【超大样本压力榜（阶梯模型 L1~L6 · 强制样本 >= 500 笔）】Top 4：")
    for idx, ((mc, xm), st) in enumerate(big500[:4], 1):
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(训{st['tr_n']}/盲{st['bl_n']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )
    lines.append("=" * 146)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.4 10大原子基因消融 × 阶梯大样本提纯摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效非亏损主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 最慢分片：{max_sec:.1f}s",
        f"- 逐年覆盖：{cov_str}",
        "",
        "### 🏆 大样本甜点区冠军榜（>= 300 笔）Top 5",
    ]
    for idx, ((mc, xm), st) in enumerate(big300[:5], 1):
        summary_lines.append(
            f"{idx}. **{mc} × {xm}**｜{st['n']}笔(训{st['tr_n']}/盲{st['bl_n']})｜胜率 {st['win']:.1f}% (W下 {st['w_lo']:.1f}%)｜"
            f"均盈 {st['avg']:+.2f}%｜PF {st['pf']:.2f}｜训 {st['tr']:+.2f}% / 盲 {st['bl']:+.2f}% / 熊 {st['br']:+.2f}%｜3仓 {st['tot_ret']:+.1f}%｜回撤 {st['max_dd']:.1f}%"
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
    print("\n✅ V32.4 原子基因消融与阶梯提纯战报已全部落盘！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.4 原子基因消融 × 阶梯大样本提纯 20 路并发回测引擎")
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
