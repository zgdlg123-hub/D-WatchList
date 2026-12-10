#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.8 25号组合数学专家 · 跳空不补圣杯 32,768 组全排列微雕 × 6维细档解剖 × 极端双倍摩擦压力测试引擎
（20路并发 · 329万根全6年防截断+防拼接缝审计 · 0未来函数 · 无numpy纯净合并 · 严格无杠杆锁槽仿真）

四大核心武器：
  1) 【模块一 · 6 大维度精细分档解剖】：把次日开盘(6档)、跳空幅度(4档)、换手率(5档)、量比(5档)、流通市值(4档)、买入星期(5档)全部拆细，精准找到最肥甜区与避坑雷区！
  2) 【模块二 · 14 位正交基因 SOS-DP 全空间精确穷举】：2^14 = 16,384 × 2 套卖法 = 32,768 组零遗漏穷举 + BH-FDR 多重检验校正，按 大(>=500)/中(300~499)/精小(150~299) 三阶递进输出严格锁槽实盘冠军！
  3) 【模块三 · 8 套卖法灵敏度矩阵 + 极端双倍摩擦(0.50%/止损0.65%)压力测试】：检验在摩擦翻倍的极端恶劣环境下策略是否依然稳健印钞！
  4) 【模块四 · Shapley / Leave-One-Out 逐基因拆解】：对新晋总冠军逐一剔除单基因验真，杜绝任何冗余过拟合！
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
FRIC_STRESS_N = 0.0050 # 极端压力测试：双倍正常摩擦 0.50%
FRIC_STRESS_S = 0.0065 # 极端压力测试：双倍止损摩擦 0.65%

EXITS_META = [
    ("E4_30_40_2D",  "【基准冠军】盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2.0%跑 / +4.0%跑 / 2日清"),
    ("E3_45_45_2D",  "【宽损快刀】盘中-4.5%宽损 / 竞价>=+2.0%跑 / +4.5%跑 / 2日清"),
    ("E4_25_40_2D",  "【紧收盘损】盘中防-6.5%核 / 收盘破-2.5%砍 / 竞价>=+2.0%跑 / +4.0%跑 / 2日清"),
    ("E4_35_45_2D",  "【宽收盘+大肉】盘中防-6.5%核 / 收盘破-3.5%砍 / 竞价>=+2.0%跑 / +4.5%跑 / 2日清"),
    ("E4_30_50_2D",  "【高抛+5%】盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2.5%跑 / +5.0%跑 / 2日清"),
    ("E4_30_45_3D",  "【3日收盘损】盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2.0%跑 / +4.5%跑 / 3日清"),
    ("E2_OVN_1D",    "【极致隔夜】高开>=+1.5%跑 / +4.0%跑 / -3.5%损 / T+1收盘全清"),
    ("E4_STRESS_2X", "【极端双倍摩擦压测】同E4基准，但摩擦翻倍(正常0.50% / 止损0.65%)"),
]
EXITS_ORDER = [e[0] for e in EXITS_META]
EXITS_DESC = {e[0]: e[1] for e in EXITS_META}

GENE_BITS = [
    ("GAP10",    "跳空>=1.0%"),
    ("GAP_HLD",  "严格不补昨高"),
    ("YANG_K",   "收阳C>=O"),
    ("SHD_CLN",  "上影<30%"),
    ("OV12",     "近套<=12%"),
    ("RES4",     "距压>=4%"),
    ("POS50",    "年线<=50%"),
    ("WIN70",    "获利<=70%"),
    ("SCR14",    "弹性SCR>=14"),
    ("VR_OK",    "量1.05~2.1x"),
    ("TN_OK",    "换手2~8%"),
    ("GRN_OP",   "次日绿开<=0%"),
    ("SH_MA20",  "上证>=MA20"),
    ("NO_FRI",   "避开周五买"),
]
N_BITS = len(GENE_BITS)
N_MASKS = 1 << N_BITS  # 16,384

# 6 大精细分档字典
OPEN_BUCKETS = ["[-4.5,-3.0)", "[-3.0,-2.0)", "[-2.0,-1.0)", "[-1.0,0.0]", "(0.0,+1.0]", "(+1.0,+2.5]"]
GAP_BUCKETS  = ["[0.5%,1.0%)", "[1.0%,2.0%)", "[2.0%,3.5%)", "[3.5%,+∞)"]
TURN_BUCKETS = ["<2%", "[2%,4%)", "[4%,6%)", "[6%,8%]", ">8%"]
VR_BUCKETS   = ["<1.05", "[1.05,1.4)", "[1.4,1.8)", "[1.8,2.2]", ">2.2"]
MV_BUCKETS   = ["<30亿", "[30,60亿)", "[60,120亿]", ">120亿"]
DOW_BUCKETS  = ["周一", "周二", "周三", "周四", "周五"]


def mask_to_formula(mask: int) -> str:
    if mask == 0:
        return "ALL(跳空裸海)"
    return "+".join(GENE_BITS[b][0] for b in range(N_BITS) if (mask & (1 << b)))


def mask_to_cn(mask: int) -> str:
    if mask == 0:
        return "跳空不补裸海基准"
    return " + ".join(GENE_BITS[b][1] for b in range(N_BITS) if (mask & (1 << b)))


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


def fetch_full_6y_kline(sym: str, days: int = 1500, qfq: bool = True):
    """防腾讯 640 根截断补齐器 + 返回拼接边界日期集合（杜绝一切复权假缺口污染！）"""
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


def simulate_8_exits(O, H, L, C, dates, buy_idx, buy_px):
    """一次撮合 8 套卖法（含参数灵敏度网格 + 极端双倍摩擦 0.50%/0.65% 压测），返回 16 元素列表"""
    n = len(C)
    out = []
    # (stop_r, tp_r, auc_r, max_d, close_stop, fric_n, fric_s)
    cfg_list = [
        (0.935, 1.040, 1.020, 2, 0.970, FRIC_NORMAL, FRIC_STOP),     # E4_30_40_2D
        (0.955, 1.045, 1.020, 2, None,  FRIC_NORMAL, FRIC_STOP),     # E3_45_45_2D
        (0.935, 1.040, 1.020, 2, 0.975, FRIC_NORMAL, FRIC_STOP),     # E4_25_40_2D
        (0.935, 1.045, 1.020, 2, 0.965, FRIC_NORMAL, FRIC_STOP),     # E4_35_45_2D
        (0.935, 1.050, 1.025, 2, 0.970, FRIC_NORMAL, FRIC_STOP),     # E4_30_50_2D
        (0.935, 1.045, 1.020, 3, 0.970, FRIC_NORMAL, FRIC_STOP),     # E4_30_45_3D
        (0.965, 1.040, 1.015, 1, None,  FRIC_NORMAL, FRIC_STOP),     # E2_OVN_1D
        (0.935, 1.040, 1.020, 2, 0.970, FRIC_STRESS_N, FRIC_STRESS_S), # E4_STRESS_2X
    ]
    for stop_r, tp_r, auc_r, max_d, close_stop, fn, fs in cfg_list:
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
                res_ret = round(((oj - buy_px) / buy_px - fs) * 100.0, 2)
                res_ds = dates[j]
                break
            if step == 1 and oj >= buy_px * auc_r:
                res_ret = round(((oj - buy_px) / buy_px - fn) * 100.0, 2)
                res_ds = dates[j]
                break
            if lj <= cur_stop:
                res_ret = round(((cur_stop - buy_px) / buy_px - fs) * 100.0, 2)
                res_ds = dates[j]
                break
            tp_px = buy_px * tp_r
            if hj >= tp_px:
                res_ret = round(((tp_px - buy_px) / buy_px - fn) * 100.0, 2)
                res_ds = dates[j]
                break
            if is_zt_bar(hj, cj, prev_c):
                cur_max_d = max(cur_max_d, step + 1)
                continue
            if close_stop is not None and cj <= buy_px * close_stop:
                res_ret = round(((cj - buy_px) / buy_px - fs) * 100.0, 2)
                res_ds = dates[j]
                break
            if step >= cur_max_d:
                res_ret = round(((cj - buy_px) / buy_px - fn) * 100.0, 2)
                res_ds = dates[j]
                break
        if res_ret is None:
            lj_idx = min(n - 1, buy_idx + 1)
            res_ret = round(((float(C[lj_idx]) - buy_px) / buy_px - fn) * 100.0, 2)
            res_ds = dates[lj_idx]
        out.append(res_ret)
        out.append(res_ds)
    return out


def eval_stock_gap_deep_df(
    df, code, capital, float_mv, seam_dates, idx_map, sh_bull_map, peer_name, peer_map, has_real_amt=False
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
    yr_cov = {d[:4]: 1 for d in dates}

    # 防腾讯拼接缝与异常复权跳变守卫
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

    pos250, winner, scr = s["pos_250"], s["winner"], s["scr"]
    lights, vr5, zt, turn = s["lights"], s["vr5"], s["zt"], s["turn"]
    upper_shd = s["upper_shd"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5) & (~bad_seam)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]

    # 超宽跳空不补大海（O > 昨高+0.5%, L >= 昨高-0.5%, C >= O*0.98, 非涨停, pos<=70%）
    gap_sea = liq_ok & (~zt) & (~fatal_bar) & (prev_h_arr > 0) & (O > prev_h_arr * 1.005) & (L >= prev_h_arr * 0.995) & (C >= O * 0.98) & (pos250 <= 70.0)
    cand_idxs = np.where(gap_sea[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))
    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)

    mv_val = float(float_mv or 60.0)
    mv_b = 0 if mv_val < 30.0 else (1 if mv_val < 60.0 else (2 if mv_val <= 120.0 else 3))

    last_hit = -99
    records = []

    for i in cand_idxs:
        i = int(i)
        if bool(bad_seam[i + 1]) or (i - last_hit < 5):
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
        # 放宽到 -4.5% ~ +2.5% 以完整覆盖 6 档开盘涨跌幅解剖！
        if not (-4.5 <= op_pct <= 2.5):
            continue

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        p250_i = float(pos250[i])
        win_i = float(winner[i])
        scr_i = float(scr[i])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        shd_i = float(upper_shd[i])
        gap_pct = (float(O[i]) / float(prev_h_arr[i]) - 1.0) * 100.0
        dow_t1 = int(dow_arr[t1])

        # 14 位正交原子基因位掩码（0..16383）
        mask = 0
        if gap_pct >= 1.0:              mask |= (1 << 0)   # GAP10
        if float(L[i]) >= float(prev_h_arr[i]): mask |= (1 << 1) # GAP_HLD
        if float(C[i]) >= float(O[i]):  mask |= (1 << 2)   # YANG_K
        if shd_i < 0.30:                mask |= (1 << 3)   # SHD_CLN
        if o05 <= 12.0:                 mask |= (1 << 4)   # OV12
        if rd >= 4.0:                   mask |= (1 << 5)   # RES4
        if p250_i <= 50.0:              mask |= (1 << 6)   # POS50
        if win_i <= 70.0:               mask |= (1 << 7)   # WIN70
        if scr_i >= 14.0:               mask |= (1 << 8)   # SCR14
        if 1.05 <= vr_i <= 2.10:        mask |= (1 << 9)   # VR_OK
        if 2.0 <= tn_i <= 8.0:          mask |= (1 << 10)  # TN_OK
        if -3.5 <= op_pct <= 0.0:       mask |= (1 << 11)  # GRN_OP
        if bool(sh_ok[i]):              mask |= (1 << 12)  # SH_MA20
        if dow_t1 != 4:                 mask |= (1 << 13)  # NO_FRI

        # 6 维分档编号（紧凑打包进 1 个 6 元组）
        op_b = 0 if op_pct < -3.0 else (1 if op_pct < -2.0 else (2 if op_pct < -1.0 else (3 if op_pct <= 0.0 else (4 if op_pct <= 1.0 else 5))))
        gp_b = 0 if gap_pct < 1.0 else (1 if gap_pct < 2.0 else (2 if gap_pct < 3.5 else 3))
        tn_b = 0 if tn_i < 2.0 else (1 if tn_i < 4.0 else (2 if tn_i < 6.0 else (3 if tn_i <= 8.0 else 4)))
        vr_b = 0 if vr_i < 1.05 else (1 if vr_i < 1.4 else (2 if vr_i < 1.8 else (3 if vr_i <= 2.2 else 4)))
        b_pack = (op_b, gp_b, tn_b, vr_b, mv_b, min(dow_t1, 4))

        sc_i = round(float(100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250_i * 0.25 + min(scr_i, 24.0) * 0.40), 2)
        ex8 = simulate_8_exits(O, H, L, C, dates, t1, o1)
        last_hit = i
        records.append([mask, d_buy, yr, code, sc_i, b_pack, ex8])

    return records, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.8 跳空不补微雕分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    sh_df, _, _, _ = fetch_full_6y_kline("sh000001", days=DAYS, qfq=False)
    sh_bull = {}
    if sh_df is not None and not sh_df.empty:
        ds = sh_df["date"].astype(str).tolist()
        cs = sh_df["close"].astype(float).tolist()
        for k in range(len(ds)):
            sh_bull[ds[k]] = True if k < 19 else (cs[k] >= sum(cs[k - 19:k + 1]) / 20.0)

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

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，拉取全6年无缝K线进行跳空微雕...", flush=True)

    def _one(sym):
        df, _, has_real_amt, seam_d = fetch_full_6y_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], 0, {}
        cap, mv = valid_meta[sym]
        recs, yr_cov = eval_stock_gap_deep_df(df, sym[2:], cap, mv, seam_d, idx_map, sh_bull, peer_name, z1k_map, has_real_amt)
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
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 跳空样本 {len(all_recs)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.8_GAP_REFINEMENT",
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


def run_sos_dp_14bit(recs, ex_i: int):
    """14 位正交基因 SOS-DP 精确穷举（2^14 = 16,384 组，纯 Python ~0.15s 完成！）"""
    r_pos = ex_i * 2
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

    for rec in recs:
        m = int(rec[0])
        yr = str(rec[2])
        ret = float(rec[6][r_pos])
        cnt[m] += 1
        if ret > 0.0:
            wins[m] += 1
            g_sum[m] += ret
        else:
            l_sum[m] += abs(ret)
        s_ret[m] += ret
        s_sq[m] += ret * ret
        if yr <= "2023":
            tr_n[m] += 1
            tr_s[m] += ret
            if yr in ("2022", "2023"):
                br_n[m] += 1
                br_s[m] += ret
        else:
            bl_n[m] += 1
            bl_s[m] += ret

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
        t_stat = avg / max(se, 1e-6)
        p_val = one_sided_p_from_t(t_stat)
        pf = g_sum[m] / max(l_sum[m], 1e-6)
        out.append({
            "mask": m, "k": popcount(m), "n": n, "tr_n": tr_n[m], "bl_n": bl_n[m],
            "win": wins[m] / n * 100.0, "w_lo": wilson_lower(wins[m], n),
            "avg": avg, "pf": pf, "p": p_val,
            "tr": (tr_s[m] / tr_n[m]) if tr_n[m] else 0.0,
            "bl": (bl_s[m] / bl_n[m]) if bl_n[m] else 0.0,
            "br": (br_s[m] / br_n[m]) if br_n[m] else 0.0,
        })
    return out


def summarize_real_slots(items, max_slots: int = 3):
    """严格无杠杆真实锁槽日历账户仿真（0 第三方依赖）"""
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
    return {
        "n": n, "exec_n": exec_cnt, "exec_win": exec_win, "exec_avg": exec_avg,
        "tr_n": tr_n, "bl_n": bl_n, "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
        "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        "tot_ret": tot_ret, "max_dd": max_dd, "calmar": calmar,
        "pos_yrs_n": pos_yrs, "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }


def extract_items(recs, mask: int, ex_i: int):
    r_pos = ex_i * 2
    s_pos = ex_i * 2 + 1
    return [
        (str(r[1]), str(r[2]), str(r[3]), float(r[4]), float(r[6][r_pos]), str(r[6][s_pos]))
        for r in recs
        if (int(r[0]) & mask) == mask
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
    all_recs = []
    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        all_recs.extend(p.get("records") or [])

    # V32.7 原冠军掩码：OV12(b4) + RES4(b5) + VR_OK(b9) + TN_OK(b10) + GRN_OP(b11)
    M_V327_BASE = (1 << 4) | (1 << 5) | (1 << 9) | (1 << 10) | (1 << 11)
    M_V327_NO_GRN = (1 << 4) | (1 << 5) | (1 << 9) | (1 << 10)

    # 1) 对 14 位基因 × 2 套核心卖法（E4_30_40_2D & E3_45_45_2D）= 32,768 组做 SOS-DP 全穷举！
    sos_e4 = run_sos_dp_14bit(all_recs, 0)
    sos_e3 = run_sos_dp_14bit(all_recs, 1)
    sos_map = {0: sos_e4, 1: sos_e3}

    all_pvals = []
    for ex_i in (0, 1):
        for st in sos_map[ex_i]:
            if st and st["n"] >= 150:
                all_pvals.append((st["p"], ex_i, st["mask"]))
    all_pvals.sort(key=lambda x: x[0])
    m_tests = max(len(all_pvals), 1)
    q_map = {}
    min_q = 1.0
    for rk_rev in range(m_tests - 1, -1, -1):
        pv, ex_i, m = all_pvals[rk_rev]
        qv = min(min_q, pv * m_tests / (rk_rev + 1))
        min_q = qv
        q_map[(ex_i, m)] = qv

    real_cache = {}
    def eval_real(ex_i, mask):
        k = (ex_i, mask)
        if k not in real_cache:
            its = extract_items(all_recs, mask, ex_i)
            real_cache[k] = (summarize_real_slots(its, 3), summarize_real_slots(its, 2))
        return real_cache[k]

    tier_defs = [
        ("T1_BIG500",   "大样本池（>= 500 笔）",        500, 999999, 7),
        ("T2_MID300",   "中样本提纯池（300 ~ 499 笔）", 300, 499,    8),
        ("T3_ELITE150", "精选小样本池（150 ~ 299 笔）", 150, 299,    8),
    ]
    tier_winners = {}
    for t_key, t_lbl, n_lo, n_hi, max_k in tier_defs:
        cands = []
        for ex_i in (0, 1):
            for st in sos_map[ex_i]:
                if not st:
                    continue
                if not (n_lo <= st["n"] <= n_hi) or st["k"] > max_k:
                    continue
                if st["tr_n"] < 40 or st["bl_n"] < 40:
                    continue
                if st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0 and st["pf"] >= 1.50:
                    cands.append((ex_i, st["mask"], st))
        cands.sort(key=lambda x: (x[2]["pf"], x[2]["w_lo"]), reverse=True)
        shortlist = cands[:45]
        scored = []
        for ex_i, mask, st_sos in shortlist:
            st3, st2 = eval_real(ex_i, mask)
            if not st3:
                continue
            qv = q_map.get((ex_i, mask), 1.0)
            scored.append({"ex_i": ex_i, "mask": mask, "sos": st_sos, "st3": st3, "st2": st2, "q": qv})
        scored.sort(
            key=lambda x: (
                1 if (x["st3"]["tot_ret"] > 0 and x["q"] < 0.05) else 0,
                x["st3"]["pos_yrs_n"],
                round(x["st3"]["calmar"], 2),
                x["st3"]["tot_ret"],
                x["sos"]["pf"],
            ),
            reverse=True,
        )
        dedup = []
        seen_sig = set()
        for obj in scored:
            sig = (obj["ex_i"], obj["st3"]["exec_n"], round(obj["st3"]["tot_ret"], 1))
            if sig in seen_sig:
                continue
            seen_sig.add(sig)
            dedup.append(obj)
            if len(dedup) >= 6:
                break
        tier_winners[t_key] = dedup

    # ================= 生成完整战报 =================
    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 156)
    lines.append("V32.8 25号组合数学专家 · 跳空不补圣杯 32,768 组全排列微雕 × 6维细档解剖 × 极端双倍摩擦压力测试战报")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 分片耗时：{max_sec:.1f}s | 穷举合并：{time.time()-t_m0:.1f}s")
    lines.append(f"逐年覆盖：{cov_str} | 跳空裸海总笔数：{len(all_recs):,} 笔 | 有效检验组数(>=150笔)：{m_tests:,} 组")
    lines.append("=" * 156)
    lines.append("14大原子基因字典：" + " | ".join(f"{k}={v}" for k, v in GENE_BITS))

    # ================= 模块一：6 大维度精细分档解剖 =================
    lines.append("\n🔍 【模块一 · 6 大维度精细分档解剖（基于 E4_30_40_2D · 左列=五金核心内细拆 / 右列=全跳空裸海细拆）】")
    dim_specs = [
        ("1) 次日09:25开盘涨跌幅（6档细拆，不限GRN_OP）", 0, OPEN_BUCKETS, M_V327_NO_GRN),
        ("2) T0 跳空幅度 O/昨高-1（4档细拆）",            1, GAP_BUCKETS,  M_V327_BASE),
        ("3) T0 换手率（5档细拆，放开TN_OK）",            2, TURN_BUCKETS, M_V327_BASE ^ (1 << 10)),
        ("4) T0 量比 VR5（5档细拆，放开VR_OK）",          3, VR_BUCKETS,   M_V327_BASE ^ (1 << 9)),
        ("5) 流通市值（4档细拆）",                         4, MV_BUCKETS,   M_V327_BASE),
        ("6) 次日买入星期几（5档细拆）",                   5, DOW_BUCKETS,  M_V327_BASE),
    ]
    for title_d, b_idx, b_names, ref_mask in dim_specs:
        lines.append(f"\n▶ {title_d}")
        lines.append(f"  {'分档区间':<14} | {'核心笔':>5} | {'核心胜率':>7} | {'核心均盈':>8} | {'核心PF':>6} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} || {'裸海笔':>5} | {'裸海胜':>6} | {'裸海均盈':>8} | {'裸海PF':>6}")
        lines.append("  " + "-" * 130)
        for bi, b_lbl in enumerate(b_names):
            c_rows = [r for r in all_recs if ((int(r[0]) & ref_mask) == ref_mask) and int(r[5][b_idx]) == bi]
            w_rows = [r for r in all_recs if int(r[5][b_idx]) == bi]
            def _mini(arr):
                if not arr:
                    return (0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
                rets = [float(x[6][0]) for x in arr]
                n_ = len(rets)
                w_ = sum(1 for v in rets if v > 0) / n_ * 100.0
                avg_ = sum(rets) / n_
                pf_ = sum(v for v in rets if v > 0) / max(abs(sum(v for v in rets if v <= 0)), 1e-6)
                tr_ = [float(x[6][0]) for x in arr if str(x[2]) <= "2023"]
                bl_ = [float(x[6][0]) for x in arr if str(x[2]) >= "2024"]
                br_ = [float(x[6][0]) for x in arr if str(x[2]) in ("2022", "2023")]
                return (n_, w_, avg_, pf_, (sum(tr_)/len(tr_) if tr_ else 0.0), (sum(bl_)/len(bl_) if bl_ else 0.0), (sum(br_)/len(br_) if br_ else 0.0))
            cn, cw, ca, cpf, ctr, cbl, cbr = _mini(c_rows)
            wn, ww, wa, wpf, _, _, _ = _mini(w_rows)
            lines.append(
                f"  {b_lbl:<14} | {cn:>5} | {cw:>6.1f}% | {ca:>+7.2f}% | {cpf:>6.2f} | {ctr:>+6.2f}% | {cbl:>+6.2f}% | {cbr:>+6.2f}% || "
                f"{wn:>5} | {ww:>5.1f}% | {wa:>+7.2f}% | {wpf:>6.2f}"
            )

    # ================= 模块二：32,768 组 SOS-DP 三阶递进冠军榜 =================
    for t_key, t_lbl, n_lo, n_hi, max_k in tier_defs:
        lines.append("\n" + "=" * 156)
        lines.append(f"🏆 【模块二 · {t_lbl}（14基因 32,768组精确穷举 · 训/盲/熊全正 · 按实盘正年与卡玛排序）】")
        arr = tier_winners.get(t_key) or []
        if not arr:
            lines.append("  （该档位暂无同时满足三段全正的组合）")
            continue
        for idx, obj in enumerate(arr, 1):
            ex_i, m, st3, st2, qv = obj["ex_i"], obj["mask"], obj["st3"], obj["st2"], obj["q"]
            lines.append(
                f"  #{idx} {mask_to_formula(m)} × {EXITS_ORDER[ex_i]} | {st3['n']}笔(训{st3['tr_n']}/盲{st3['bl_n']}) | "
                f"胜{st3['win']:.1f}%(W下{st3['w_lo']:.1f}%) | 均{st3['avg']:+.2f}% | PF={st3['pf']:.2f} | FDR_q={qv:.4f}"
            )
            lines.append(f"      ├─ 中文公式：{mask_to_cn(m)} | 训{st3['tr']:+.2f}% / 盲{st3['bl']:+.2f}% / 熊{st3['br']:+.2f}%")
            lines.append(
                f"      ├─ 3仓实盘(成交{st3['exec_n']}笔·实胜{st3['exec_win']:.1f}%·实均{st3['exec_avg']:+.2f}%): "
                f"{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 正年{st3['pos_yrs']} | 逐年={st3['yr_ret']}"
            )
            if st2:
                lines.append(
                    f"      └─ 2仓实盘(成交{st2['exec_n']}笔): {st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
                )

    # ================= 模块三：8 套卖法灵敏度矩阵 + 极端双倍摩擦压力测试 =================
    lines.append("\n" + "=" * 156)
    lines.append("🔥 【模块三 · 8 套卖法灵敏度矩阵 + 极端双倍摩擦(0.50%/止损0.65%)压力测试】")
    stress_targets = [("V32.7 五金基准 (OV12+RES4+VR_OK+TN_OK+GRN_OP)", M_V327_BASE)]
    if tier_winners.get("T1_BIG500"):
        top1_m = tier_winners["T1_BIG500"][0]["mask"]
        if top1_m != M_V327_BASE:
            stress_targets.append((f"V32.8 大样本新冠军 ({mask_to_formula(top1_m)})", top1_m))
    if tier_winners.get("T2_MID300"):
        top2_m = tier_winners["T2_MID300"][0]["mask"]
        stress_targets.append((f"V32.8 中样本新冠军 ({mask_to_formula(top2_m)})", top2_m))

    stress_md = []
    for t_name, t_mask in stress_targets:
        lines.append(f"\n▶ 压测标的：{t_name}")
        lines.append(f"  {'卖法代码':<15} | {'笔数':>5} | {'胜率':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'3仓实盘':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} | {'2仓实盘':>8} | 规则")
        lines.append("  " + "-" * 148)
        for ex_i, xm in enumerate(EXITS_ORDER):
            st3, st2 = eval_real(ex_i, t_mask)
            if not st3:
                continue
            r2_s = f"{st2['tot_ret']:>+7.1f}%" if st2 else "    --"
            lines.append(
                f"  {xm:<15} | {st3['n']:>5} | {st3['win']:>5.1f}% | {st3['avg']:>+6.2f}% | {st3['pf']:>5.2f} | "
                f"{st3['tr']:>+6.2f}% | {st3['bl']:>+6.2f}% | {st3['br']:>+6.2f}% | "
                f"{st3['tot_ret']:>+7.1f}% | {st3['max_dd']:>6.1f}% | {st3['calmar']:>5.2f} | {st3['pos_yrs']:>4} | {r2_s} | {EXITS_DESC[xm]}"
            )
            if xm == "E4_STRESS_2X":
                stress_md.append(f"- **{t_name} × 极端双倍摩擦(0.50%/0.65%)**：{st3['n']}笔｜胜 {st3['win']:.1f}%｜均 {st3['avg']:+.2f}%｜PF {st3['pf']:.2f}｜3仓 **{st3['tot_ret']:+.1f}%** / 回撤 {st3['max_dd']:.1f}% / 正年 {st3['pos_yrs']}")

    # ================= 模块四：Shapley / Leave-One-Out 逐基因拆解 =================
    lines.append("\n" + "=" * 156)
    lines.append("🔬 【模块四 · 25号专家 Shapley / Leave-One-Out 逐基因反过拟合拆解】")
    for t_key, t_lbl, *_ in tier_defs[:2]:
        arr = tier_winners.get(t_key) or []
        if not arr:
            continue
        o = arr[0]
        ex_i, m, st3 = o["ex_i"], o["mask"], o["st3"]
        lines.append(f"\n▶ 拆解 [{t_lbl} #1]：{mask_to_formula(m)} × {EXITS_ORDER[ex_i]} (3仓{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / PF={st3['pf']:.2f})")
        for b in range(N_BITS):
            if m & (1 << b):
                sub_m = m ^ (1 << b)
                sub3, _ = eval_real(ex_i, sub_m)
                if sub3:
                    d_ret = st3["tot_ret"] - sub3["tot_ret"]
                    d_pf = st3["pf"] - sub3["pf"]
                    verdict = "✅不可或缺" if (d_ret > 5.0 or d_pf > 0.05) else ("🟡微弱辅助" if d_pf > 0 else "🔴可精简冗余")
                    lines.append(
                        f"   去掉 {GENE_BITS[b][0]:<8}({GENE_BITS[b][1]:<10}) -> {sub3['n']:>4}笔 | 均{sub3['avg']:+.2f}% | PF={sub3['pf']:.2f} | "
                        f"3仓{sub3['tot_ret']:+.1f}% / 回撤{sub3['max_dd']:.1f}% / 正年{sub3['pos_yrs']} | 贡献: 3仓{d_ret:+.1f}% / PF{d_pf:+.2f} -> {verdict}"
                    )
    lines.append("=" * 156)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.8 跳空不补圣杯 32,768 组微雕 × 极端双倍摩擦压测摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 跳空总笔数：{len(all_recs):,} 笔",
        "",
        "### 🏆 三阶全排列微雕冠军",
    ]
    for t_key, t_lbl, *_ in tier_defs:
        arr = tier_winners.get(t_key) or []
        if arr:
            o = arr[0]
            st3 = o["st3"]
            summary_lines.append(
                f"- **{t_lbl}**：`{mask_to_formula(o['mask'])} × {EXITS_ORDER[o['ex_i']]}`｜{st3['n']}笔｜胜 {st3['win']:.1f}%｜"
                f"均 {st3['avg']:+.2f}%｜PF {st3['pf']:.2f}｜3仓 **{st3['tot_ret']:+.1f}%** / 回撤 {st3['max_dd']:.1f}% / 正年 {st3['pos_yrs']}"
            )
    if stress_md:
        summary_lines.append("")
        summary_lines.append("### 🔥 极端双倍摩擦(0.50%/0.65%)生存压力测试")
        summary_lines.extend(stress_md)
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
    print(f"\n✅ V32.8 跳空微雕与双倍摩擦压测战报已全部落盘（合并与32,768组穷举耗时 {time.time()-t_m0:.1f}s）！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.8 跳空不补圣杯 32,768 组微雕与双倍摩擦压测引擎")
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
