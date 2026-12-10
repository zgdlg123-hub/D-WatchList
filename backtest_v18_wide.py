#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.10 25号组合数学专家 · 三大非跳空矿海(首板 × 超短圣杯 × 四核起势) 24,576组 SOS-DP 全排列组合穷举引擎
（20路并发 · 全6年~340万根防截断+防拼接缝 · 0未来函数 · 无numpy纯净合并 · 严格无杠杆锁槽仿真）

核心突破：将 V32.9 刚发现的「09:25 截面共振家数 K>=3」与「E4 收盘止损快刀 / E3 宽损防假摔」全面移植到三大经典阵营：
  1) 【矿海1 · 首板纯锁大海 (SEA1_ZT)】     : 彻底打破旧首板黑盒！12位首板专属原子基因(含10日吸筹udv10/换手带/低开分歧/避周一/截面共振K>=3) × 4,096组精确穷举 + 独立对照「盘中-2.5%深水低吸」
  2) 【矿海2 · 超短圣杯大海 (SEA2_GRAIL)】  : 彻底打破80~83分黑盒！12位圣杯专属原子基因(含深低位/近套<=10%/弹性SCR>=14/企稳非飞刀/缩量/钻石核低开/周四五/截面共振K>=3) × 4,096组精确穷举
  3) 【矿海3 · 四核起势大海 (SEA3_QUAD)】   : 12位四核纯血原子基因(含近套<=12%/距压>=4%/3~4灯/温和量换/绿开/截面共振K>=3) × 4,096组精确穷举
  * 共计 3大海 × 2卖法 × 4,096 = 24,576 组零遗漏精确穷举 + BH-FDR 多重检验校正 + 训/盲/熊三段全正 + 严格锁槽实盘 + 去924压测！
  * 【表五 · 终极四剑合璧跨策略联军仿真】：自动把「V32.9 跳空圣杯锚点」+ 本轮炼出的「首板/圣杯/四核」正期望王牌两两/三三组合，寻找全年高频、高卡玛、7/7年全正的全天候实盘终极联军！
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
DIP_PIERCE = 0.0010    # 低吸挂单穿价 0.10% 才算真实成交

SEAS_META = [
    ("SEA1_ZT",    "矿海1·首板纯锁海(非一字首板+日均>=5000万+无致命雷→次日竞价-4.5~+0.5%)"),
    ("SEA2_GRAIL", "矿海2·超短圣杯海(pos<=60%+g60<=25%+ov05<=16%+非涨停→次日竞价-3.5~+0.5%)"),
    ("SEA3_QUAD",  "矿海3·四核起势海(pos<=60%+g60<38%+pct3~8.5%+阳线站均价→次日竞价-3.5~+0.5%)"),
]
SEA_CODES = [s[0] for s in SEAS_META]
SEA_DESC = {s[0]: s[1] for s in SEAS_META}

EXITS_META = [
    ("E4_30_50_2D", "盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2.5%跑 / +5.0%跑 / 2日清"),
    ("E3_45_45_2D", "盘中-4.5%宽损 / 竞价>=+2.0%跑 / +4.5%快刀 / 2日清"),
]
EXITS_ORDER = [e[0] for e in EXITS_META]

# 每片矿海拥有自己独立的 12 位正交原子基因（含合并期统一注入的 09:25 截面共振 K>=3）
SEA_GENES = {
    0: [  # SEA1_ZT 首板专属12基因
        ("POS60",    "年线<=60%"),
        ("G60_25",   "60日涨<=25%"),
        ("OV15",     "近套<=15%"),
        ("UDV125",   "10日吸筹>=1.25"),
        ("TN_3_10",  "换手3~10%"),
        ("TN_6_12",  "活跃换6~12%"),
        ("MV_LE80",  "中小盘<=80亿"),
        ("LOW_OP",   "次日低开<=-1%"),
        ("NO_MON",   "避开周一买"),
        ("SH_MA20",  "上证>=MA20"),
        ("K_GE3",    "09:25共振K>=3"),
        ("MKT_CALM", "大盘开<=+0.4%"),
    ],
    1: [  # SEA2_GRAIL 圣杯专属12基因
        ("POS45",    "深低位<=45%"),
        ("G60_15",   "60日涨<=15%"),
        ("OV10",     "近套<=10%"),
        ("RES4",     "距压>=4%"),
        ("SCR14",    "弹性SCR>=14"),
        ("STABLE",   "5日企稳非飞刀"),
        ("SHRINK",   "缩量VR5<=1.05"),
        ("GRN_OP",   "次日绿开<=-0.5%"),
        ("DIAM_OP",  "钻石低开-2.8~-1%"),
        ("MKT_CALM", "大盘开<=+0.4%"),
        ("K_GE3",    "09:25共振K>=3"),
        ("THU_FRI",  "周四/周五买"),
    ],
    2: [  # SEA3_QUAD 四核起势专属12基因
        ("OV12",     "近套<=12%"),
        ("RES4",     "距压>=4%"),
        ("POS50",    "年线<=50%"),
        ("WIN70",    "获利<=70%"),
        ("SCR14",    "弹性SCR>=14"),
        ("L34",      "3~4灯起势位"),
        ("VR_OK",    "量1.05~2.0x"),
        ("TN_2_6",   "换手2~6%"),
        ("GRN_OP",   "次日绿开<=0%"),
        ("SH_MA20",  "上证>=MA20"),
        ("K_GE3",    "09:25共振K>=3"),
        ("NO_FRI",   "避开周五买"),
    ],
}
N_BITS = 12
N_MASKS = 1 << N_BITS  # 4,096


def mask_to_formula(s_id: int, mask: int) -> str:
    if mask == 0:
        return "ALL(矿海裸奔)"
    genes = SEA_GENES[s_id]
    return "+".join(genes[b][0] for b in range(N_BITS) if (mask & (1 << b)))


def mask_to_cn(s_id: int, mask: int) -> str:
    if mask == 0:
        return "矿海裸奔基准"
    genes = SEA_GENES[s_id]
    return " + ".join(genes[b][1] for b in range(N_BITS) if (mask & (1 << b)))


def popcount(x: int) -> int:
    return bin(x).count("1")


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


def one_sided_p_from_t(t_stat: float) -> float:
    if t_stat <= 0:
        return 0.5
    return 0.5 * math.erfc(t_stat / math.sqrt(2.0))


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


def fetch_full_6y_kline(sym: str, days: int = 1500, qfq: bool = True):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    df, src, has_real_amt = v98.fetch_daily_kline(sym, days=days, qfq=qfq)
    if df is None or df.empty:
        return pd.DataFrame(), src, False, set()
    if len(df) >= 950:
        return df, src, has_real_amt, set()

    first_d = str(df["date"].iloc[0])
    if first_d <= "2021-06-01":
        return df, src, has_real_amt, set()

    fq = "qfq" if qfq else ""
    seam_dates = {first_d}
    try:
        end_dt = (datetime.date.fromisoformat(first_d) - datetime.timedelta(days=1)).isoformat()
        sess = v98.get_session()
        extra_chunks = []
        for s_dt, e_dt in (("2020-01-01", min("2022-06-30", end_dt)), ("2022-07-01", end_dt)):
            if s_dt > e_dt:
                continue
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,{s_dt},{e_dt},640,{fq}"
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
                    seam_dates.add(str(data[0][0]))
                    seam_dates.add(str(data[-1][0]))
                    extra_chunks.append(pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]))
        if extra_chunks:
            full_df = pd.concat(extra_chunks + [df], ignore_index=True)
            full_df = full_df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
            return full_df, src + "+分段补齐", has_real_amt, seam_dates
    except Exception:
        pass
    return df, src, has_real_amt, set()


def simulate_2_exits(O, H, L, C, dates, buy_idx, buy_px):
    """严格因果撮合 E4_30_50_2D (+5%收盘止损) 与 E3_45_45_2D (-4.5%宽损快刀)"""
    n = len(C)
    out = []
    cfg_list = [
        (0.935, 1.050, 1.025, 2, 0.970),  # E4_30_50_2D
        (0.955, 1.045, 1.020, 2, None),   # E3_45_45_2D
    ]
    for stop_r, tp_r, auc_r, max_d, close_stop in cfg_list:
        res_ret, res_ds = None, None
        cur_max_d = max_d
        for step in range(1, 13):
            j = buy_idx + step
            if j >= n:
                break
            oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            if is_one_word_dt(oj, hj, lj, cj, prev_c):
                continue
            cur_stop = buy_px * stop_r
            if oj <= cur_stop:
                res_ret = round(((oj - buy_px) / buy_px - FRIC_STOP) * 100.0, 2)
                res_ds = dates[j]
                break
            if step == 1 and oj >= buy_px * auc_r:
                res_ret = round(((oj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
                res_ds = dates[j]
                break
            if lj <= cur_stop:
                res_ret = round(((cur_stop - buy_px) / buy_px - FRIC_STOP) * 100.0, 2)
                res_ds = dates[j]
                break
            tp_px = buy_px * tp_r
            if hj >= tp_px:
                res_ret = round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
                res_ds = dates[j]
                break
            if is_zt_bar(hj, cj, prev_c):
                cur_max_d = max(cur_max_d, step + 1)
                continue
            if close_stop is not None and cj <= buy_px * close_stop:
                res_ret = round(((cj - buy_px) / buy_px - FRIC_STOP) * 100.0, 2)
                res_ds = dates[j]
                break
            if step >= cur_max_d:
                res_ret = round(((cj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
                res_ds = dates[j]
                break
        if res_ret is None:
            lj_idx = min(n - 1, buy_idx + 1)
            res_ret = round(((float(C[lj_idx]) - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
            res_ds = dates[lj_idx]
        out.append(res_ret)
        out.append(res_ds)
    return out


def eval_stock_3non_gap_df(
    df, code, capital, float_mv, seam_dates, idx_map, sh_bull_map, sh_op_map, peer_name, peer_map, has_real_amt=False
):
    import numpy as np
    import core_v98 as v98

    if df is None or df.empty or len(df) < 120:
        return [], [], [], {}
    cap_use = float(capital) if (capital and float(capital) > 1e5) else 1e7
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap_use, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=DAYS,
    )
    n = s["n"]
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    yr_cov = {d[:4]: 1 for d in dates}

    bad_seam = np.zeros(n, dtype=bool)
    if seam_dates:
        for k, d in enumerate(dates):
            if d in seam_dates:
                for dk in range(max(0, k - 2), min(n, k + 3)):
                    bad_seam[dk] = True
    prev_c_arr = np.zeros(n, dtype=float); prev_c_arr[1:] = C[:-1]
    prev_h_arr = np.zeros(n, dtype=float); prev_h_arr[1:] = H[:-1]
    anom = (
        np.where(prev_c_arr > 0, np.abs(C / np.maximum(prev_c_arr, 0.001) - 1.0), 0.0) > 0.106
    ) | (
        np.where(prev_c_arr > 0, np.abs(O / np.maximum(prev_c_arr, 0.001) - 1.0), 0.0) > 0.106
    )
    for k in np.where(anom)[0]:
        for dk in range(max(0, int(k) - 2), min(n, int(k) + 3)):
            bad_seam[dk] = True

    pos250, gain60, winner, scr = s["pos_250"], s["gain60"], s["winner"], s["scr"]
    lights, pct, vr5, zt, turn = s["lights"], s["pct"], s["vr5"], s["zt"], s["turn"]
    vwap_hold, big_press = s["vwap_hold"], s["big_press"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]
    ma5, ma10 = s["ma5"], s["ma10"]
    udv10 = s["udv10_fast"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5) & (~bad_seam)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    above_short_ma = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    ret5d = np.zeros(n, dtype=float)
    ret5d[5:] = (C[5:] / np.maximum(C[:-5], 0.001) - 1.0) * 100.0

    # 真实非一字首板
    not_one_word = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    prev_zt = np.zeros(n, dtype=bool); prev_zt[1:] = zt[:-1]
    sea1_zt = liq_ok & zt & not_one_word & (~prev_zt) & (~fatal_bar)

    # 超短圣杯宽底座（pos<=60%, g60<=25%, 非涨停, 1~4灯, 振幅平稳）
    sea2_grail = liq_ok & (~zt) & (~fatal_bar) & (pos250 <= 60.0) & (gain60 <= 25.0) & (lights <= 4) & (pct >= -4.0) & (pct <= 4.0)

    # 四核纯血起势宽底座（打破黑盒，不用 scr<=18 和 flow_rs）
    qi_cnt_ref = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
    tu_cnt_ref = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_ref = (qi_cnt_ref > 0) & (tu_cnt_ref > 0)
    sea3_quad = (
        liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref)
        & (C > O) & vwap_hold & above_short_ma
        & (pos250 <= 60.0) & (gain60 < 38.0) & (pct >= 3.0) & (pct <= 8.5)
    )

    # 锚点：V32.9 跳空不补冠军（用于最后表五四剑合璧联军仿真！）
    gap_anchor = (
        liq_ok & (~zt) & (~fatal_bar)
        & (prev_h_arr > 0) & (O >= prev_h_arr * 1.010) & (L >= prev_h_arr * 0.999)
        & (C >= O * 0.98) & (pos250 <= 50.0) & (winner <= 70.0) & (turn >= 2.0) & (turn <= 8.0)
    )

    cand_idxs = np.where((sea1_zt | sea2_grail | sea3_quad | gap_anchor)[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], [], [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))
    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    sh_op = np.array([float(sh_op_map.get(d, 0.0)) for d in dates], dtype=float)
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)
    mv_val = float(float_mv or 60.0)

    last_hit = [-99, -99, -99, -99]  # sea0, sea1, sea2, gap_anchor
    sea_recs = []    # [s_id, mask, d_buy, yr, code, score, r0, ds0, r1, ds1]
    zt_dip_recs = [] # 首板独立 -2.5% 深水低吸对照组
    gap_recs = []    # 跳空圣杯锚点

    for i in cand_idxs:
        i = int(i)
        if bool(bad_seam[i + 1]):
            continue
        t1 = i + 1
        d_buy = dates[t1]
        yr = d_buy[:4]
        if yr < "2020":
            continue

        ref_c = float(C[i])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            continue
        op_pct = (o1 - ref_c) / ref_c * 100.0

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        p250_i = float(pos250[i])
        g60_i = float(gain60[i])
        win_i = float(winner[i])
        scr_i = float(scr[i])
        ln_i = int(lights[i])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        udv_i = float(udv10[i])
        r5_i = float(ret5d[i])
        sh_i = bool(sh_ok[i])
        sh_op_t1 = float(sh_op[t1])
        dow_t1 = int(dow_arr[t1])

        sc_i = round(float(100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250_i * 0.25 + min(scr_i, 24.0) * 0.40), 2)
        ex2_auc = None

        # ---- 矿海 1：首板纯锁大海（次日竞价 -4.5% ~ +0.5% + 独立对照盘中 -2.5% 深吸） ----
        if bool(sea1_zt[i]) and (i - last_hit[0] >= 5):
            if -4.5 <= op_pct <= 0.5:
                m1 = 0
                if p250_i <= 60.0:        m1 |= (1 << 0)
                if g60_i <= 25.0:         m1 |= (1 << 1)
                if o05 <= 15.0:           m1 |= (1 << 2)
                if udv_i >= 1.25:         m1 |= (1 << 3)
                if 3.0 <= tn_i <= 10.0:   m1 |= (1 << 4)
                if 6.0 <= tn_i <= 12.0:   m1 |= (1 << 5)
                if mv_val <= 80.0:        m1 |= (1 << 6)
                if op_pct <= -1.0:        m1 |= (1 << 7)
                if dow_t1 != 0:           m1 |= (1 << 8)
                if sh_i:                  m1 |= (1 << 9)
                if sh_op_t1 <= 0.4:       m1 |= (1 << 11)
                ex2_auc = simulate_2_exits(O, H, L, C, dates, t1, o1)
                sea_recs.append([0, m1, d_buy, yr, code, sc_i, ex2_auc[0], ex2_auc[1], ex2_auc[2], ex2_auc[3]])
                last_hit[0] = i
            # 额外记录首板经典 -2.5% 深水低吸（F05核心特征：pos<=60%+g60<=25%+换3~10%+udv>=1.25+避周一）
            if p250_i <= 60.0 and g60_i <= 25.0 and (3.0 <= tn_i <= 10.0) and udv_i >= 1.25 and (-3.5 <= op_pct <= 0.5):
                lim25 = ref_c * 0.975
                if l1 <= lim25 - ref_c * DIP_PIERCE:
                    bpx_d = min(o1, lim25)
                    ex2_d = simulate_2_exits(O, H, L, C, dates, t1, bpx_d)
                    zt_dip_recs.append([dow_t1, d_buy, yr, code, sc_i, ex2_d[0], ex2_d[1], ex2_d[2], ex2_d[3]])

        # ---- 矿海 2：超短圣杯大海（次日竞价 -3.5% ~ +0.5%） ----
        if bool(sea2_grail[i]) and (o05 <= 16.0) and (-3.5 <= op_pct <= 0.5) and (i - last_hit[1] >= 5):
            m2 = 0
            if p250_i <= 45.0:              m2 |= (1 << 0)
            if g60_i <= 15.0:               m2 |= (1 << 1)
            if o05 <= 10.0:                 m2 |= (1 << 2)
            if rd >= 4.0:                   m2 |= (1 << 3)
            if scr_i >= 14.0:               m2 |= (1 << 4)
            if -5.0 <= r5_i <= 5.0:         m2 |= (1 << 5)
            if vr_i <= 1.05:                m2 |= (1 << 6)
            if op_pct <= -0.5:              m2 |= (1 << 7)
            if -2.8 <= op_pct <= -1.0:      m2 |= (1 << 8)
            if sh_op_t1 <= 0.4:             m2 |= (1 << 9)
            if dow_t1 in (3, 4):            m2 |= (1 << 11)
            if ex2_auc is None:
                ex2_auc = simulate_2_exits(O, H, L, C, dates, t1, o1)
            sea_recs.append([1, m2, d_buy, yr, code, sc_i, ex2_auc[0], ex2_auc[1], ex2_auc[2], ex2_auc[3]])
            last_hit[1] = i

        # ---- 矿海 3：四核纯血起势大海（次日竞价 -3.5% ~ +0.5%） ----
        if bool(sea3_quad[i]) and (-3.5 <= op_pct <= 0.5) and (i - last_hit[2] >= 5):
            m3 = 0
            if o05 <= 12.0:                 m3 |= (1 << 0)
            if rd >= 4.0:                   m3 |= (1 << 1)
            if p250_i <= 50.0:              m3 |= (1 << 2)
            if win_i <= 70.0:               m3 |= (1 << 3)
            if scr_i >= 14.0:               m3 |= (1 << 4)
            if 3 <= ln_i <= 4:              m3 |= (1 << 5)
            if 1.05 <= vr_i <= 2.00:        m3 |= (1 << 6)
            if 2.0 <= tn_i <= 6.0:          m3 |= (1 << 7)
            if op_pct <= 0.0:               m3 |= (1 << 8)
            if sh_i:                        m3 |= (1 << 9)
            if dow_t1 != 4:                 m3 |= (1 << 11)
            if ex2_auc is None:
                ex2_auc = simulate_2_exits(O, H, L, C, dates, t1, o1)
            sea_recs.append([2, m3, d_buy, yr, code, sc_i, ex2_auc[0], ex2_auc[1], ex2_auc[2], ex2_auc[3]])
            last_hit[2] = i

        # ---- 锚点：V32.9 跳空圣杯（用于表五跨策略联军拼装） ----
        if bool(gap_anchor[i]) and (o05 <= 12.0) and (-3.5 <= op_pct <= 0.0) and (i - last_hit[3] >= 5):
            if ex2_auc is None:
                ex2_auc = simulate_2_exits(O, H, L, C, dates, t1, o1)
            gap_recs.append([dow_t1, d_buy, yr, code, sc_i, ex2_auc[0], ex2_auc[1]])
            last_hit[3] = i

    return sea_recs, zt_dip_recs, gap_recs, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.10 三大非跳空矿海穷举分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    sh_df, _, _, _ = fetch_full_6y_kline("sh000001", days=DAYS, qfq=False)
    sh_bull, sh_op_map = {}, {}
    if sh_df is not None and not sh_df.empty:
        ds = sh_df["date"].astype(str).tolist()
        os_ = sh_df["open"].astype(float).tolist()
        cs = sh_df["close"].astype(float).tolist()
        for k in range(len(ds)):
            sh_bull[ds[k]] = True if k < 19 else (cs[k] >= sum(cs[k - 19:k + 1]) / 20.0)
            sh_op_map[ds[k]] = ((os_[k] - cs[k - 1]) / cs[k - 1] * 100.0) if (k >= 1 and cs[k - 1] > 0) else 0.0

    z1k_df, _, _, _ = fetch_full_6y_kline("sh000852", days=DAYS, qfq=False)
    z1k_map = {}
    if z1k_df is not None and not z1k_df.empty:
        for d, c_v in zip(z1k_df["date"].astype(str).tolist(), z1k_df["close"].astype(float).tolist()):
            z1k_map[d] = c_v
    peer_name = "中证1000"
    if not z1k_map:
        peer_name, z1k_map = v98.get_peer_benchmark(50.0, days=DAYS)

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

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效主板：{len(valid_syms)} 只，构建首板/圣杯/四核三大非跳空样本海...", flush=True)

    def _one(sym):
        df, _, has_real_amt, seam_d = fetch_full_6y_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], [], [], 0, {}
        cap, mv = valid_meta[sym]
        sr, zr, gr, yc = eval_stock_3non_gap_df(df, sym[2:], cap, mv, seam_d, idx_map, sh_bull, sh_op_map, peer_name, z1k_map, has_real_amt)
        return sr, zr, gr, len(df), yc

    all_sea, all_zdip, all_gap = [], [], []
    bars_cnt = 0
    yr_stock_cnt = {}
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(_one, sym): sym for sym in valid_syms}
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                sr, zr, gr, bc, yc = fut.result()
                bars_cnt += bc
                for yk in yc.keys():
                    yr_stock_cnt[yk] = yr_stock_cnt.get(yk, 0) + 1
                if sr:
                    all_sea.extend(sr)
                if zr:
                    all_zdip.extend(zr)
                if gr:
                    all_gap.extend(gr)
            except Exception:
                pass
            if done_cnt % 40 == 0 or done_cnt == len(valid_syms):
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 三海{len(all_sea)} / 跳空锚{len(all_gap)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.10_THREE_SEAS_SOSDP",
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "stocks_cnt": len(valid_syms),
        "bars_cnt": bars_cnt,
        "yr_stock_cnt": yr_stock_cnt,
        "elapsed_sec": round(time.time() - t0, 1),
        "records": all_sea,
        "zt_dip_records": all_zdip,
        "gap_records": all_gap,
    }
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False)
    print(f"🎯 分片[{shard_idx}/{shard_total}] 完成 -> {out_path} ({len(all_sea)}条, 耗时 {time.time()-t0:.1f}s)", flush=True)
    return payload


def run_sos_dp_12bit(sea_recs, ex_i: int):
    r_idx = 6 if ex_i == 0 else 8
    cnt   = [0] * N_MASKS
    wins  = [0] * N_MASKS
    s_ret = [0.0] * N_MASKS
    s_sq  = [0.0] * N_MASKS
    g_sum = [0.0] * N_MASKS
    l_sum = [0.0] * N_MASKS
    tr_n  = [0] * N_MASKS
    tr_s  = [0.0] * N_MASKS
    bl_n  = [0] * N_MASKS
    bl_s  = [0.0] * N_MASKS
    br_n  = [0] * N_MASKS
    br_s  = [0.0] * N_MASKS

    for rec in sea_recs:
        m = int(rec[1])
        yr = str(rec[3])
        ret = float(rec[r_idx])
        cnt[m] += 1
        if ret > 0.0:
            wins[m] += 1; g_sum[m] += ret
        else:
            l_sum[m] += abs(ret)
        s_ret[m] += ret; s_sq[m] += ret * ret
        if yr <= "2023":
            tr_n[m] += 1; tr_s[m] += ret
            if yr in ("2022", "2023"):
                br_n[m] += 1; br_s[m] += ret
        else:
            bl_n[m] += 1; bl_s[m] += ret

    for b in range(N_BITS):
        bit = 1 << b
        for m in range(N_MASKS):
            if (m & bit) == 0:
                sup = m | bit
                cnt[m]   += cnt[sup]
                wins[m]  += wins[sup]
                s_ret[m] += s_ret[sup]
                s_sq[m]  += s_sq[sup]
                g_sum[m] += g_sum[sup]
                l_sum[m] += l_sum[sup]
                tr_n[m]  += tr_n[sup]
                tr_s[m]  += tr_s[sup]
                bl_n[m]  += bl_n[sup]
                bl_s[m]  += bl_s[sup]
                br_n[m]  += br_n[sup]
                br_s[m]  += br_s[sup]

    out = []
    for m in range(N_MASKS):
        n = cnt[m]
        if n <= 0:
            out.append(None)
            continue
        avg = s_ret[m] / n
        var = max(0.0, s_sq[m] / n - avg * avg)
        se = math.sqrt(var / n) if n > 1 else 99.0
        p_val = one_sided_p_from_t(avg / max(se, 1e-6))
        out.append({
            "mask": m, "k": popcount(m), "n": n, "tr_n": tr_n[m], "bl_n": bl_n[m],
            "win": wins[m] / n * 100.0, "w_lo": wilson_lower(wins[m], n),
            "avg": avg, "pf": g_sum[m] / max(l_sum[m], 1e-6), "p": p_val,
            "tr": (tr_s[m] / tr_n[m]) if tr_n[m] else 0.0,
            "bl": (bl_s[m] / bl_n[m]) if bl_n[m] else 0.0,
            "br": (br_s[m] / br_n[m]) if br_n[m] else 0.0,
        })
    return out


def summarize_real_slots(items, max_slots: int = 3):
    if not items:
        return None
    n = len(items)
    rets = [x[4] for x in items]
    wins = sum(1 for v in rets if v > 0.0)
    win_r = wins / n * 100.0
    w_lo = wilson_lower(wins, n)
    avg_r = sum(rets) / n
    g_sum = sum(v for v in rets if v > 0.0)
    l_sum = abs(sum(v for v in rets if v <= 0.0))
    pf = g_sum / max(l_sum, 1e-6)

    tr_r = [x[4] for x in items if x[1] <= "2023"]
    bl_r = [x[4] for x in items if x[1] >= "2024"]
    br_r = [x[4] for x in items if x[1] in ("2022", "2023")]
    tr_n, bl_n = len(tr_r), len(bl_r)
    tr_avg = (sum(tr_r) / tr_n) if tr_n else 0.0
    bl_avg = (sum(bl_r) / bl_n) if bl_n else 0.0
    br_avg = (sum(br_r) / len(br_r)) if br_r else 0.0

    by_buy_day = {}
    all_dates = set()
    for x in items:
        by_buy_day.setdefault(x[0], []).append(x)
        all_dates.add(x[0])
        all_dates.add(x[5])
    day_avgs = [sum(z[4] for z in arr) / len(arr) for arr in by_buy_day.values()]
    daily_ew_avg = sum(day_avgs) / len(day_avgs) if day_avgs else 0.0

    cash = 1.0
    active_pos = []
    peak = 1.0
    max_dd = 0.0
    exec_cnt = 0
    exec_rets = []
    yr_end_eq = {}

    for d in sorted(all_dates):
        yr = d[:4]
        held_codes = {p[1] for p in active_pos}
        free_slots = max_slots - len(active_pos)
        if free_slots > 0 and d in by_buy_day:
            cands = sorted(by_buy_day[d], key=lambda t: t[3], reverse=True)
            picked = []
            for x in cands:
                if x[2] in held_codes:
                    continue
                held_codes.add(x[2])
                picked.append(x)
                if len(picked) >= free_slots:
                    break
            if picked and cash > 0:
                per_slot = cash / free_slots
                for x in picked:
                    alloc = min(cash, per_slot)
                    cash -= alloc
                    active_pos.append((x[5], x[2], alloc, x[4]))
                    exec_cnt += 1
                    exec_rets.append(x[4])

        still = []
        for ds, c_code, alloc, rp in active_pos:
            if ds <= d:
                cash += alloc * (1.0 + rp / 100.0)
            else:
                still.append((ds, c_code, alloc, rp))
        active_pos = still

        nav = cash + sum(p[2] for p in active_pos)
        if nav > peak:
            peak = nav
        dd = (nav - peak) / peak * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_end_eq[yr] = nav

    for _, _, alloc, rp in active_pos:
        cash += alloc * (1.0 + rp / 100.0)
    final_nav = cash
    if yr_end_eq:
        yr_end_eq[sorted(yr_end_eq.keys())[-1]] = final_nav

    yr_ret = {}
    pos_yrs = 0
    prev_nav = 1.0
    for yr in sorted(yr_end_eq.keys()):
        end_v = yr_end_eq[yr]
        r_y = ((end_v / prev_nav) - 1.0) * 100.0 if prev_nav > 0 else 0.0
        yr_ret[yr] = round(r_y, 1)
        if yr_ret[yr] > 0:
            pos_yrs += 1
        prev_nav = end_v

    tot_ret = (final_nav - 1.0) * 100.0
    yrs_cnt = max(len(yr_ret), 1)
    cagr = ((final_nav ** (1.0 / yrs_cnt)) - 1.0) * 100.0 if final_nav > 0 else -100.0
    calmar = cagr / max(abs(max_dd), 1.0)
    exec_win = (sum(1 for v in exec_rets if v > 0) / exec_cnt * 100.0) if exec_cnt else 0.0
    exec_avg = (sum(exec_rets) / exec_cnt) if exec_cnt else 0.0
    eg = sum(v for v in exec_rets if v > 0.0)
    el = abs(sum(v for v in exec_rets if v <= 0.0))
    exec_pf = eg / max(el, 1e-6)
    return {
        "n": n, "days": len(by_buy_day), "daily_ew_avg": daily_ew_avg,
        "exec_n": exec_cnt, "exec_win": exec_win, "exec_avg": exec_avg, "exec_pf": exec_pf,
        "tr_n": tr_n, "bl_n": bl_n, "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
        "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        "tot_ret": tot_ret, "max_dd": max_dd, "calmar": calmar,
        "pos_yrs_n": pos_yrs, "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }


def extract_items(sea_recs, mask: int, ex_i: int):
    r_idx = 6 if ex_i == 0 else 8
    s_idx = 7 if ex_i == 0 else 9
    return [
        (str(r[2]), str(r[3]), str(r[4]), float(r[5]), float(r[r_idx]), str(r[s_idx]))
        for r in sea_recs
        if (int(r[1]) & mask) == mask
    ]


def merge_and_write_report(shards_dir: str, report_out: str, inline_payloads=None):
    t_m0 = time.time()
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
    by_sea = [[], [], []]
    all_zdip = []
    all_gap = []
    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        for r in (p.get("records") or []):
            by_sea[int(r[0])].append(r)
        all_zdip.extend(p.get("zt_dip_records") or [])
        all_gap.extend(p.get("gap_records") or [])

    # 关键：为三大矿海各自精确计算每日 09:25 截面共振家数 K，并注入位掩码 b10 (K_GE3)！
    # 注意：用“高质量初筛子集”统计当日共振家数 K，避免被万级噪声稀释！
    # 首板 K：按当日满足 pos<=60%+换3~10% 的首板分歧家数；圣杯 K：按 pos<=45%+ov<=10%+绿开；四核 K：按 ov<=12%+3~4灯+绿开
    k_filter_masks = {
        0: (1 << 0) | (1 << 4),              # 首板：POS60 + TN_3_10
        1: (1 << 0) | (1 << 2) | (1 << 7),   # 圣杯：POS45 + OV10 + GRN_OP
        2: (1 << 0) | (1 << 5) | (1 << 8),   # 四核：OV12 + L34 + GRN_OP
    }
    sea_day_k = [{}, {}, {}]
    for s_id in range(3):
        km = k_filter_masks[s_id]
        dk = {}
        for r in by_sea[s_id]:
            if (int(r[1]) & km) == km:
                db = str(r[2])
                dk[db] = dk.get(db, 0) + 1
        sea_day_k[s_id] = dk
        for r in by_sea[s_id]:
            if dk.get(str(r[2]), 0) >= 3:
                r[1] = int(r[1]) | (1 << 10)  # 注入 b10: K_GE3

    # 跳空圣杯锚点同步过滤 K>=3 且避周一（对齐 V32.9 #5/#6 冠军）
    gap_day_k = {}
    for g in all_gap:
        db = str(g[1])
        gap_day_k[db] = gap_day_k.get(db, 0) + 1
    gap_anchor_items = [
        (str(g[1]), str(g[2]), str(g[3]), float(g[4]), float(g[5]), str(g[6]))
        for g in all_gap
        if int(g[0]) != 0 and gap_day_k.get(str(g[1]), 0) >= 3
    ]
    gap_anchor_st3 = summarize_real_slots(gap_anchor_items, 3)

    # 1) 对 3 大矿海 × 2 卖法 × 4,096 = 24,576 组执行 SOS-DP 全穷举 + BH-FDR 多重校正
    sos_all = {}
    all_pvals = []
    for s_id in range(3):
        for ex_i in range(2):
            arr = run_sos_dp_12bit(by_sea[s_id], ex_i)
            sos_all[(s_id, ex_i)] = arr
            for st in arr:
                if st and st["n"] >= 150:
                    all_pvals.append((st["p"], s_id, ex_i, st["mask"]))

    all_pvals.sort(key=lambda x: x[0])
    m_tests = max(len(all_pvals), 1)
    q_map = {}
    min_q = 1.0
    for rk_rev in range(m_tests - 1, -1, -1):
        pv, s_id, ex_i, m = all_pvals[rk_rev]
        qv = min(min_q, pv * m_tests / (rk_rev + 1))
        min_q = qv
        q_map[(s_id, ex_i, m)] = qv

    real_cache = {}
    def eval_real(s_id, ex_i, mask):
        k = (s_id, ex_i, mask)
        if k not in real_cache:
            its = extract_items(by_sea[s_id], mask, ex_i)
            real_cache[k] = (its, summarize_real_slots(its, 3), summarize_real_slots(its, 2))
        return real_cache[k]

    # 2) 为每片矿海独立选出真实锁槽 Top 5（强制样本>=180笔 + 训/盲/熊全正，若无三段全正则退回双正）
    sea_winners = {}
    for s_id in range(3):
        cands_strict, cands_soft = [], []
        for ex_i in (0, 1):
            for st in sos_all[(s_id, ex_i)]:
                if not st or st["n"] < 180 or st["k"] > 6:
                    continue
                if st["tr_n"] < 40 or st["bl_n"] < 40:
                    continue
                if st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0 and st["pf"] >= 1.25:
                    cands_strict.append((ex_i, st["mask"], st))
                elif st["tr"] > 0 and st["bl"] > 0 and st["pf"] >= 1.15:
                    cands_soft.append((ex_i, st["mask"], st))
        pool_c = cands_strict if len(cands_strict) >= 5 else (cands_strict + cands_soft)
        pool_c.sort(key=lambda x: (1 if (x[2]["tr"] > 0 and x[2]["bl"] > 0 and x[2]["br"] > 0) else 0, x[2]["pf"], x[2]["w_lo"]), reverse=True)
        shortlist = pool_c[:40]
        scored = []
        for ex_i, mask, st_sos in shortlist:
            its, st3, st2 = eval_real(s_id, ex_i, mask)
            if not st3:
                continue
            qv = q_map.get((s_id, ex_i, mask), 1.0)
            scored.append({"s_id": s_id, "ex_i": ex_i, "mask": mask, "st3": st3, "st2": st2, "q": qv, "its": its})
        scored.sort(
            key=lambda x: (
                1 if (x["st3"]["tot_ret"] > 0 and x["q"] < 0.05) else 0,
                x["st3"]["pos_yrs_n"],
                round(x["st3"]["calmar"], 2),
                x["st3"]["tot_ret"],
                x["st3"]["exec_pf"],
            ),
            reverse=True,
        )
        dedup = []
        seen_s = set()
        for o in scored:
            sig = (o["ex_i"], o["st3"]["exec_n"], round(o["st3"]["tot_ret"], 1))
            if sig in seen_s:
                continue
            seen_s.add(sig)
            dedup.append(o)
            if len(dedup) >= 6:
                break
        sea_winners[s_id] = dedup

    # ================= 生成战报 =================
    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 156)
    lines.append("V32.10 25号组合数学专家 · 三大非跳空矿海(首板 × 超短圣杯 × 四核起势) 24,576组 SOS-DP 精确全穷举战报")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 分片耗时：{max_sec:.1f}s | 穷举耗时：{time.time()-t_m0:.1f}s")
    lines.append(f"逐年覆盖：{cov_str} | 有效检验组数(>=150笔)：{m_tests:,} 组 | 全部注入 09:25 截面共振 K>=3 核基因")
    lines.append("=" * 156)

    # 表零：3 大非跳空矿海裸奔基准 + 截面共振 K>=3 单因子照妖镜对比 + 首板 -2.5% 深吸独立对照
    lines.append("\n🌊 【表零 · 三大矿海裸奔 vs 单加「09:25 截面共振 K>=3」单因子照妖镜对比（基于 E4_30_50_2D）】")
    lines.append(f"  {'矿海与切片':<28} | {'6年笔':>6} | {'独立日':>5} | {'按日均盈':>8} | {'全胜率':>6} | {'全均盈':>7} | {'全PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'3仓实盘':>8} | {'回撤':>7} | {'正年':>4}")
    lines.append("  " + "-" * 138)
    for s_id in range(3):
        for tag_k, m_k in (("裸奔大海", 0), ("+09:25共振K>=3", 1 << 10)):
            _, st3, _ = eval_real(s_id, 0, m_k)
            if not st3:
                continue
            lines.append(
                f"  {SEA_CODES[s_id] + ' ' + tag_k:<28} | {st3['n']:>6} | {st3['days']:>5} | {st3['daily_ew_avg']:>+7.2f}% | "
                f"{st3['win']:>5.1f}% | {st3['avg']:>+6.2f}% | {st3['pf']:>5.2f} | {st3['tr']:>+6.2f}% | {st3['bl']:>+6.2f}% | {st3['br']:>+6.2f}% | "
                f"{st3['tot_ret']:>+7.1f}% | {st3['max_dd']:>6.1f}% | {st3['pos_yrs']:>4}"
            )
    if all_zdip:
        zd_its = [(str(z[1]), str(z[2]), str(z[3]), float(z[4]), float(z[5]), str(z[6])) for z in all_zdip]
        zd_nomon = [x for z, x in zip(all_zdip, zd_its) if int(z[0]) != 0]
        for z_lbl, z_arr in (("首板F05经典 -2.5%深吸(全周)", zd_its), ("首板F05经典 -2.5%深吸(避周一)", zd_nomon)):
            zst = summarize_real_slots(z_arr, 3)
            if zst:
                lines.append(
                    f"  {z_lbl:<28} | {zst['n']:>6} | {zst['days']:>5} | {zst['daily_ew_avg']:>+7.2f}% | "
                    f"{zst['win']:>5.1f}% | {zst['avg']:>+6.2f}% | {zst['pf']:>5.2f} | {zst['tr']:>+6.2f}% | {zst['bl']:>+6.2f}% | {zst['br']:>+6.2f}% | "
                    f"{zst['tot_ret']:>+7.1f}% | {zst['max_dd']:>6.1f}% | {zst['pos_yrs']:>4}"
                )

    # 表一 ~ 表三：三大非跳空矿海各自 8,192 组 SOS-DP 独立冠军榜
    summary_champs = []
    for s_id in range(3):
        lines.append("\n" + "=" * 156)
        lines.append(f"🏆 【{SEA_DESC[SEA_CODES[s_id]]} · 8,192组 SOS-DP 精确全穷举冠军榜（>=180笔 · 按实盘正年与卡玛排序）】")
        lines.append("12专属基因：" + " | ".join(f"{k}={v}" for k, v in SEA_GENES[s_id]))
        arr = sea_winners.get(s_id) or []
        if not arr:
            lines.append("  （该矿海 8,192 组中无同时满足 >=180 笔且训/盲双正的组合，已彻底证伪！）")
            summary_champs.append(f"- **{SEA_CODES[s_id]}**：无 >=180 笔训盲双正组合")
            continue
        for idx, o in enumerate(arr, 1):
            st3, st2, m, ex_i = o["st3"], o["st2"], o["mask"], o["ex_i"]
            lines.append(
                f"  #{idx} {mask_to_formula(s_id, m)} × {EXITS_ORDER[ex_i]} | {st3['n']}笔(训{st3['tr_n']}/盲{st3['bl_n']}) | "
                f"按日均{st3['daily_ew_avg']:+.2f}% | 全胜{st3['win']:.1f}%(W下{st3['w_lo']:.1f}%) | 全PF={st3['pf']:.2f} | FDR_q={o['q']:.4f}"
            )
            lines.append(f"      ├─ 中文公式：{mask_to_cn(s_id, m)} | 训{st3['tr']:+.2f}% / 盲{st3['bl']:+.2f}% / 熊{st3['br']:+.2f}%")
            lines.append(
                f"      ├─ 3仓实盘(成交{st3['exec_n']}笔·实胜{st3['exec_win']:.1f}%·实均{st3['exec_avg']:+.2f}%·实PF={st3['exec_pf']:.2f}): "
                f"{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 正年{st3['pos_yrs']} | 逐年={st3['yr_ret']}"
            )
            if st2:
                lines.append(
                    f"      └─ 2仓实盘(成交{st2['exec_n']}笔·实胜{st2['exec_win']:.1f}%): {st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
                )
        o0 = arr[0]
        s0 = o0["st3"]
        summary_champs.append(
            f"- **{SEA_CODES[s_id]} #1**：`{mask_to_formula(s_id, o0['mask'])} × {EXITS_ORDER[o0['ex_i']]}`｜{s0['n']}笔｜实胜 {s0['exec_win']:.1f}%｜"
            f"实均 {s0['exec_avg']:+.2f}%｜3仓 **{s0['tot_ret']:+.1f}%** (回撤 {s0['max_dd']:.1f}% / 卡玛 {s0['calmar']:.2f} / 正年 {s0['pos_yrs']})"
        )

    # 表四：终极照妖镜 —— 对各矿海 #1 冠军做「剔除 924 暴涨段压测」+「Shapley 逐基因拆解」
    lines.append("\n" + "=" * 156)
    lines.append("🔬 【表四 · 三大矿海头号冠军「剔924压测 + Shapley 逐基因验真」】")
    for s_id in range(3):
        arr = sea_winners.get(s_id) or []
        if not arr:
            continue
        o0 = arr[0]
        m, ex_i, st3, its = o0["mask"], o0["ex_i"], o0["st3"], o0["its"]
        its_no924 = [x for x in its if not ("2024-09-24" <= x[0] <= "2024-10-15")]
        st_n924 = summarize_real_slots(its_no924, 3)
        lines.append(
            f"\n▶ [{SEA_CODES[s_id]} #1] {mask_to_formula(s_id, m)} × {EXITS_ORDER[ex_i]} | "
            f"完整3仓{st3['tot_ret']:+.1f}%(回撤{st3['max_dd']:.1f}%/正年{st3['pos_yrs']}) vs "
            f"剔924后3仓{st_n924['tot_ret']:+.1f}%(回撤{st_n924['max_dd']:.1f}%/正年{st_n924['pos_yrs']})"
        )
        for b in range(N_BITS):
            if m & (1 << b):
                sub_m = m ^ (1 << b)
                _, sub3, _ = eval_real(s_id, ex_i, sub_m)
                if sub3:
                    d_ret = st3["tot_ret"] - sub3["tot_ret"]
                    d_pf = st3["exec_pf"] - sub3["exec_pf"]
                    verdict = "✅不可或缺" if (d_ret > 5.0 or d_pf > 0.08) else ("🟡辅助" if d_pf > 0 else "🔴可精简")
                    lines.append(
                        f"   去掉 {SEA_GENES[s_id][b][0]:<9}({SEA_GENES[s_id][b][1]:<12}) -> 3仓{sub3['tot_ret']:+.1f}%/回撤{sub3['max_dd']:.1f}%/正年{sub3['pos_yrs']} | 贡献: 3仓{d_ret:+.1f}%/实PF{d_pf:+.2f} -> {verdict}"
                    )

    # 表五：四剑合璧跨策略全天候联军仿真（V32.9 跳空圣杯锚点 + 本轮实证过关的非跳空矿海冠军！）
    lines.append("\n" + "=" * 156)
    lines.append("💰 【表五 · 四剑合璧全天候跨策略联军仿真（跳空圣杯锚点 × 首板 × 超短圣杯 × 四核起势，严格无杠杆锁槽 3仓 & 2仓）】")
    if gap_anchor_st3:
        lines.append(
            f"  ⚓ 单核锚点 [V32.9 跳空圣杯(避周一+K>=3)] | 3仓成交{gap_anchor_st3['exec_n']}笔(实胜{gap_anchor_st3['exec_win']:.1f}%·实均{gap_anchor_st3['exec_avg']:+.2f}%) | "
            f"6年{gap_anchor_st3['tot_ret']:+.1f}% / 回撤{gap_anchor_st3['max_dd']:.1f}% / 卡玛{gap_anchor_st3['calmar']:.2f} / 正年{gap_anchor_st3['pos_yrs']} | 逐年={gap_anchor_st3['yr_ret']}"
        )

    valid_allies = []
    for s_id in range(3):
        arr = sea_winners.get(s_id) or []
        if arr and arr[0]["st3"]["tot_ret"] >= 25.0 and arr[0]["st3"]["pos_yrs_n"] >= 5 and arr[0]["q"] < 0.05:
            valid_allies.append((SEA_CODES[s_id], arr[0]))

    combo_md = []
    if gap_anchor_items and valid_allies:
        # 枚举「跳空圣杯 + 任意 1~3 个过关非跳空冠军」全部子集（最多 2^3 - 1 = 7 组）
        combos_out = []
        n_al = len(valid_allies)
        for cm in range(1, 1 << n_al):
            u_its = list(gap_anchor_items)
            names = ["跳空圣杯"]
            for bi in range(n_al):
                if cm & (1 << bi):
                    sn, obj = valid_allies[bi]
                    u_its.extend(obj["its"])
                    names.append(f"{sn}({mask_to_formula(obj['s_id'], obj['mask'])})")
            st3 = summarize_real_slots(u_its, 3)
            st2 = summarize_real_slots(u_its, 2)
            if st3:
                combos_out.append((" + ".join(names), st3, st2))
        combos_out.sort(key=lambda x: (x[1]["pos_yrs_n"], round(x[1]["calmar"], 2), x[1]["tot_ret"]), reverse=True)
        for idx, (lbl, st3, st2) in enumerate(combos_out[:6], 1):
            lines.append(f"  🚀 #{idx} 联军：{lbl}")
            lines.append(
                f"      ├─ 3仓实盘(成交{st3['exec_n']}笔/年均{round(st3['exec_n']/6.0)}笔 · 实胜{st3['exec_win']:.1f}% · 实均{st3['exec_avg']:+.2f}% · 实PF={st3['exec_pf']:.2f}): "
                f"6年{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 正年{st3['pos_yrs']} | 逐年={st3['yr_ret']}"
            )
            if st2:
                lines.append(
                    f"      └─ 2仓实盘(成交{st2['exec_n']}笔·实胜{st2['exec_win']:.1f}%): 6年{st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
                )
            combo_md.append(f"{idx}. **{lbl}**｜3仓成交{st3['exec_n']}笔｜实胜 {st3['exec_win']:.1f}%｜6年 **{st3['tot_ret']:+.1f}%** / 回撤 {st3['max_dd']:.1f}% / 卡玛 {st3['calmar']:.2f} / 正年 {st3['pos_yrs']}")
    else:
        lines.append("  （三大非跳空矿海暂无同时满足 3仓>=+25% + 正年>=5/7 + FDR<0.05 的强力盟友，不强行稀释跳空圣杯槽位！）")
    lines.append("=" * 156)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.10 三大非跳空矿海(首板 × 超短圣杯 × 四核起势) 24,576组全穷举摘要 ({get_bj_now_str()})",
        f"- 有效主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 检验组合数：{m_tests:,} 组",
        "",
        "### 🏆 三大非跳空矿海独立榜首",
    ] + summary_champs
    if combo_md:
        summary_lines += ["", "### 💰 四剑合璧跨策略联军 Top 3"] + [f"- {x}" for x in combo_md[:3]]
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
    print(f"\n✅ V32.10 三大非跳空矿海全穷举战报已落盘（合并耗时 {time.time()-t_m0:.1f}s）！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.10 三大非跳空矿海(首板×圣杯×四核) 24,576组SOS-DP全穷举引擎")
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
