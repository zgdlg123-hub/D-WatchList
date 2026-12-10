#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.9 29人委员会 · 跳空圣杯终极照妖镜 × 8大实盘排序器 × 6大买法 × 截面共振K值 × 12新基因8,192组SOS-DP穷举引擎
（20路并发 · 全6年323万根K线防截断+防拼接缝 · 0未来函数 · 无numpy纯净合并 · 严格无杠杆锁槽仿真）

专攻 V32.8 战报暴露的 5 个顶级实战盲区：
  1) 【模块一 · 终极照妖镜审计】：
     - 破解「全样本胜70.8%/均+1.64% vs 3仓实盘胜57.4%/均+0.63%」的落差真相！
     - 按交易日等权均值(Daily-EW) + 截面共振家数K分档(K=1 / 2~3 / 4~7 / >=8) + 12个月份季节性 + 剔除2024年924暴涨段生存压测！
  2) 【模块二 · 8大实盘同日选股排序器 PK】：
     - 同日冒出多只跳空圣杯时，实盘3仓/2仓到底挑谁最赚？（深绿开/大跳空/低量比/低换手/小市值/大成交/高弹性/融合Alpha）
  3) 【模块三 · 6大实盘买法全谱系 PK】：
     - 09:25绿开[-3.5,0] / 甜区[-3,-0.5] / 深绿[-3.5,-1] / 不限开盘盘中回踩-1.2%低吸 / 精准回踩缺口上沿买 / 剔除周一绿开买
  4) 【模块四 · 12个全新进阶基因 SOS-DP 全排列组合穷举（8,192组）】：
     - 避周一 / 周四五 / 低量比<=1.5 / 换手2~6% / 深绿<=-0.8% / 截面共振K>=3 / 孤狼K<=4 / 20日活钱基因 / 中小盘<=80亿 / 精准跳空1~3.5% / SCR>=14 / 站20日线
  5) 【模块五 · 2026年最近15笔实盘真实成交明细打印】：
     - 输出真实股票代码、信号日、买入日、卖出日、跳空%、开盘%、净盈亏%，方便直接在通达信肉眼验真！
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
DIP_PIERCE = 0.0010    # 盘中限价挂单必须击穿0.10%才算真实成交

EXITS_META = [
    ("E4_30_50_2D", "【高抛+5%冠军】盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2.5%跑 / +5.0%跑 / 2日清"),
    ("E4_30_40_2D", "【稳健+4%基准】盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2.0%跑 / +4.0%跑 / 2日清"),
]
EXITS_ORDER = [e[0] for e in EXITS_META]

# 12 个全新进阶正交基因（含跨股截面共振 K 值，合并阶段统一注入！）
NEW_GENES = [
    ("NO_MON",   "避开周一买"),
    ("THU_FRI",  "周四/周五买"),
    ("VR_LE15",  "低量比<=1.5x"),
    ("TN_2_6",   "换手2%~6%"),
    ("DEEP_GRN", "次日低开<=-0.8%"),
    ("K_MULTI",  "当日共振K>=3"),
    ("K_SOLO",   "当日非扎堆K<=4"),
    ("ALIVE20",  "近20日有大阳/涨停"),
    ("MV_LE80",  "中小盘<=80亿"),
    ("GAP_1_35", "跳空1.0%~3.5%"),
    ("SCR_GE14", "弹性SCR>=14"),
    ("ABV_MA20", "站稳20日线"),
]
N_BITS = len(NEW_GENES)
N_MASKS = 1 << N_BITS  # 4,096


def mask_to_formula(mask: int) -> str:
    if mask == 0:
        return "ALL(大样本冠军底座)"
    return "+".join(NEW_GENES[b][0] for b in range(N_BITS) if (mask & (1 << b)))


def mask_to_cn(mask: int) -> str:
    if mask == 0:
        return "V32.8大样本冠军底座(跳空>=1%+严不补+近套<=12%+年线<=50%+获利<=70%+换2~8%+绿开)"
    return " + ".join(NEW_GENES[b][1] for b in range(N_BITS) if (mask & (1 << b)))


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
    """防腾讯 640 根截断补齐器 + 拼接缝边界返回"""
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
    """严格因果撮合 E4_30_50_2D (+5%高抛冠军) 与 E4_30_40_2D (+4%基准)"""
    n = len(C)
    out = []
    cfg_list = [
        (0.935, 1.050, 1.025, 2, 0.970),  # E4_30_50_2D
        (0.935, 1.040, 1.020, 2, 0.970),  # E4_30_40_2D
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
            if cj <= buy_px * close_stop:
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


def eval_stock_mirror_df(
    df, code, capital, float_mv, seam_dates, idx_map, sh_bull_map, peer_name, peer_map, has_real_amt=False
):
    import numpy as np
    import core_v98 as v98

    if df is None or df.empty or len(df) < 120:
        return [], [], {}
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

    pos250, winner, scr = s["pos_250"], s["winner"], s["scr"]
    vr5, zt, turn, pct = s["vr5"], s["zt"], s["turn"], s["pct"]
    ma20 = s["ma20"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5) & (~bad_seam)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    alive_bar = zt | ((pct >= 5.0) & (C > O) & (vr5 >= 1.25))
    alive_cnt20 = v98.count_cond(alive_bar, 20)

    # V32.8 实证冠军 T0 跳空核心条件：跳空>=1.0% + 严格不补昨高(L>=昨高) + 收盘不破开盘-2% + 非涨停 + 年线<=50% + 获利<=70% + 换手2~8%
    gap_core = (
        liq_ok & (~zt) & (~fatal_bar)
        & (prev_h_arr > 0) & (O >= prev_h_arr * 1.010) & (L >= prev_h_arr * 0.999)
        & (C >= O * 0.98) & (pos250 <= 50.0) & (winner <= 70.0)
        & (turn >= 2.0) & (turn <= 8.0)
    )
    cand_idxs = np.where(gap_core[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)
    mv_val = float(float_mv or 60.0)

    last_hit = -99
    core_recs = []   # 主绿开核心池（用于照妖镜、8大排序器、12新基因SOS-DP、2026明细）
    buy_recs = []    # 6大买法全谱系对照池

    for i in cand_idxs:
        i = int(i)
        if bool(bad_seam[i + 1]) or (i - last_hit < 5):
            continue
        t1 = i + 1
        d_sig = dates[i]
        d_buy = dates[t1]
        yr = d_buy[:4]
        if yr < "2020":
            continue

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        if o05 > 12.0:
            continue

        ref_c = float(C[i])
        prev_hi = float(prev_h_arr[i])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            continue
        op_pct = (o1 - ref_c) / ref_c * 100.0

        rd = float(eff_res_dist[i])
        p250_i = float(pos250[i])
        scr_i = float(scr[i])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        gap_pct = (float(O[i]) / prev_hi - 1.0) * 100.0
        amt_yi = float(A[i]) / 1e8
        dow_t1 = int(dow_arr[t1])
        abv_ma20 = (not math.isnan(float(ma20[i]))) and (ref_c >= float(ma20[i]))
        alive20 = int(alive_cnt20[i]) >= 1

        # 局部 10 位新基因（b5: K_MULTI 与 b6: K_SOLO 在 --merge 截面汇总阶段注入！）
        base_mask = 0
        if dow_t1 != 0:                    base_mask |= (1 << 0)   # NO_MON
        if dow_t1 in (3, 4):               base_mask |= (1 << 1)   # THU_FRI
        if vr_i <= 1.50:                   base_mask |= (1 << 2)   # VR_LE15
        if 2.0 <= tn_i <= 6.0:             base_mask |= (1 << 3)   # TN_2_6
        if op_pct <= -0.8:                 base_mask |= (1 << 4)   # DEEP_GRN
        if alive20:                        base_mask |= (1 << 7)   # ALIVE20
        if mv_val <= 80.0:                 base_mask |= (1 << 8)   # MV_LE80
        if 1.0 <= gap_pct <= 3.5:          base_mask |= (1 << 9)   # GAP_1_35
        if scr_i >= 14.0:                  base_mask |= (1 << 10)  # SCR_GE14
        if abv_ma20:                       base_mask |= (1 << 11)  # ABV_MA20

        # 9 种特征打包供 --merge 端 8 大排序器零失真重算
        feats = [
            round(o05, 1), round(rd, 1), round(p250_i, 1), round(scr_i, 1),
            round(op_pct, 2), round(gap_pct, 2), round(tn_i, 2), round(vr_i, 2),
            round(mv_val, 1), round(amt_yi, 2), dow_t1,
        ]

        # ---- 6 大买法撮合（仅针对 T0 通过跳空冠军核心的股票） ----
        hit_any_buy = False
        # B1: 09:25 绿开 [-3.5%, 0.0%]
        if -3.5 <= op_pct <= 0.0:
            ex2 = simulate_2_exits(O, H, L, C, dates, t1, o1)
            core_recs.append([base_mask, d_sig, d_buy, yr, code, feats, ex2])
            buy_recs.append([0, d_buy, yr, code, feats, ex2])
            if -3.0 <= op_pct <= -0.5:
                buy_recs.append([1, d_buy, yr, code, feats, ex2])  # B2: 精准甜区
            if -3.5 <= op_pct <= -1.0:
                buy_recs.append([2, d_buy, yr, code, feats, ex2])  # B3: 深度绿开
            if dow_t1 != 0:
                buy_recs.append([5, d_buy, yr, code, feats, ex2])  # B6: 剔周一绿开
            hit_any_buy = True

        # B4: 不限红绿开(-3.5%~+2.0%)，盘中回踩击穿 -1.2% 低吸
        if -3.5 <= op_pct <= 2.0:
            lim_12 = ref_c * 0.988
            pierce_12 = lim_12 - ref_c * DIP_PIERCE
            if l1 <= pierce_12:
                bpx_d = min(o1, lim_12)
                ex2_d = simulate_2_exits(O, H, L, C, dates, t1, bpx_d)
                buy_recs.append([3, d_buy, yr, code, feats, ex2_d])
                hit_any_buy = True

        # B5: 精准回踩缺口上沿（昨高 * 1.005，且穿价 0.10% 真实成交，开盘不低破昨高 -2%）
        gap_edge = prev_hi * 1.005
        if o1 >= prev_hi * 0.98 and l1 <= gap_edge - ref_c * DIP_PIERCE and gap_edge < ref_c * 1.005:
            bpx_g = min(o1, gap_edge)
            if bpx_g >= ref_c * 0.955:
                ex2_g = simulate_2_exits(O, H, L, C, dates, t1, bpx_g)
                buy_recs.append([4, d_buy, yr, code, feats, ex2_g])
                hit_any_buy = True

        if hit_any_buy:
            last_hit = i

    return core_recs, buy_recs, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.9 照妖镜×排序器×买法分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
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

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，深度解剖跳空圣杯...", flush=True)

    def _one(sym):
        df, _, has_real_amt, seam_d = fetch_full_6y_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], [], 0, {}
        cap, mv = valid_meta[sym]
        c_recs, b_recs, yc = eval_stock_mirror_df(df, sym[2:], cap, mv, seam_d, idx_map, sh_bull, peer_name, z1k_map, has_real_amt)
        return c_recs, b_recs, len(df), yc

    all_core, all_buy = [], []
    bars_cnt = 0
    yr_stock_cnt = {}
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(_one, sym): sym for sym in valid_syms}
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                cr, br, bc, yc = fut.result()
                bars_cnt += bc
                for yk in yc.keys():
                    yr_stock_cnt[yk] = yr_stock_cnt.get(yk, 0) + 1
                if cr:
                    all_core.extend(cr)
                if br:
                    all_buy.extend(br)
            except Exception:
                pass
            if done_cnt % 40 == 0 or done_cnt == len(valid_syms):
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 核心{len(all_core)} / 买法{len(all_buy)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.9_TRUTH_MIRROR",
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "stocks_cnt": len(valid_syms),
        "bars_cnt": bars_cnt,
        "yr_stock_cnt": yr_stock_cnt,
        "elapsed_sec": round(time.time() - t0, 1),
        "records": all_core,
        "buy_records": all_buy,
    }
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False)
    print(f"🎯 分片[{shard_idx}/{shard_total}] 完成 -> {out_path} ({len(all_core)}核心, 耗时 {time.time()-t0:.1f}s)", flush=True)
    return payload


def score_by_ranker(feats, ranker_id: str) -> float:
    """8 套实盘同日多票选股排序器：feats = [o05, rd, p250, scr, op_pct, gap_pct, tn, vr, mv, amt_yi, dow]"""
    o05, rd, p250, scr, op_pct, gap_pct, tn, vr, mv, amt_yi, _ = feats
    if ranker_id == "R0_ORIG_SCORE":
        return 100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250 * 0.25 + min(scr, 24.0) * 0.40
    if ranker_id == "R1_DEEP_GREEN":
        return -op_pct * 10.0  # 低开越深（在-3.5~0内）越优先！
    if ranker_id == "R2_BIG_GAP":
        return gap_pct * 10.0  # T0跳空幅度越大越优先
    if ranker_id == "R3_LOW_TURN":
        return -tn * 10.0      # 换手越温和偏低越优先
    if ranker_id == "R4_LOW_VR5":
        return -vr * 10.0      # 量比越温和偏小越优先
    if ranker_id == "R5_SMALL_MV":
        return -mv             # 流通市值越小越优先
    if ranker_id == "R6_BIG_AMT":
        return amt_yi          # 成交额越大(中军)越优先
    if ranker_id == "R7_HIGH_SCR":
        return scr             # 反死水弹性越高越优先
    # R8_COMBO_ALPHA: V32.8细档黄金融合（深绿开 + 低量比 + 温和换手 + 高弹性 + 轻近套）
    return (-op_pct * 4.5) + (-vr * 5.0) + (-abs(tn - 3.5) * 1.2) + min(scr, 28.0) * 0.45 - o05 * 0.8


def summarize_real_slots(items, max_slots: int = 3, return_exec_log: bool = False):
    """
    严格无杠杆真实锁槽日历账户仿真（0 第三方依赖）
    items: [(d_buy, yr, code, score, ret_pct, d_sell, meta_tuple_or_None), ...]
    """
    if not items:
        return (None, []) if return_exec_log else None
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

    # 按日等权均值（彻底剥离单日扎堆幻觉的照妖镜指标！）
    by_buy_day = {}
    all_dates = set()
    for x in items:
        by_buy_day.setdefault(x[0], []).append(x)
        all_dates.add(x[0])
        all_dates.add(x[5])
    day_avgs = [sum(z[4] for z in arr) / len(arr) for arr in by_buy_day.values()]
    daily_ew_avg = sum(day_avgs) / len(day_avgs) if day_avgs else 0.0
    daily_ew_win = sum(1 for v in day_avgs if v > 0.0) / len(day_avgs) * 100.0 if day_avgs else 0.0

    cash = 1.0
    active_pos = []
    peak = 1.0
    max_dd = 0.0
    exec_cnt = 0
    exec_rets = []
    exec_log = []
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
                    if return_exec_log:
                        exec_log.append(x)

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
    st = {
        "n": n, "days": len(by_buy_day), "daily_ew_avg": daily_ew_avg, "daily_ew_win": daily_ew_win,
        "exec_n": exec_cnt, "exec_win": exec_win, "exec_avg": exec_avg, "exec_pf": exec_pf,
        "tr_n": tr_n, "bl_n": bl_n, "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
        "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        "tot_ret": tot_ret, "max_dd": max_dd, "calmar": calmar,
        "pos_yrs_n": pos_yrs, "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }
    return (st, exec_log) if return_exec_log else st


def run_sos_dp_12bit(recs, ex_i: int):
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

    for r in recs:
        m = int(r[0])
        yr = str(r[3])
        ret = float(r[6][r_pos])
        cnt[m] += 1
        if ret > 0.0:
            wins[m] += 1
            g_sum[m] += ret
        else:
            l_sum[m] += abs(ret)
        s_ret[m] += ret
        s_sq[m] += ret * ret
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
    all_core = []
    all_buy = []
    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        all_core.extend(p.get("records") or [])
        all_buy.extend(p.get("buy_records") or [])

    # 关键截面统计：计算每个交易日全市场触发跳空圣杯的真实家数 K，并写入位掩码 b5(K>=3) / b6(K<=4)！
    day_k_cnt = {}
    for r in all_core:
        db = str(r[2])
        day_k_cnt[db] = day_k_cnt.get(db, 0) + 1
    for r in all_core:
        k_val = day_k_cnt.get(str(r[2]), 1)
        m = int(r[0])
        if k_val >= 3:
            m |= (1 << 5)   # K_MULTI
        if k_val <= 4:
            m |= (1 << 6)   # K_SOLO
        r[0] = m

    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 156)
    lines.append("V32.9 29人委员会 · 跳空圣杯终极照妖镜 × 8大实盘排序器 × 6大买法 × 截面共振K值 × 12新基因8,192组SOS-DP穷举战报")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 分片耗时：{max_sec:.1f}s")
    lines.append(f"逐年覆盖：{cov_str} | 核心冠军底座总样本：{len(all_core)} 笔（覆盖 {len(day_k_cnt)} 个独立交易日）")
    lines.append("=" * 156)

    # ================= 模块一：终极照妖镜（彻底破解 70.8% vs 57.4% 落差之谜！） =================
    lines.append("\n🪞 【模块一 · 终极照妖镜审计（基于 E4_30_50_2D +5%高抛冠军，彻底剥离单日扎堆与924暴涨幻觉）】")
    # 1.1 按截面共振家数 K 分档
    k_bins = [("K=1(孤狼单票)", 1, 1), ("K=2~3(温和共振)", 2, 3), ("K=4~7(板块联动)", 4, 7), ("K>=8(全盘普涨日)", 8, 9999)]
    lines.append("\n▶ 1) 同日信号家数 K 分档解剖（看清是孤狼跳空赚，还是全盘集体跳空赚！）")
    lines.append(f"  {'同日信号数K':<16} | {'交易日数':>6} | {'总笔数':>5} | {'按日等权均盈':>10} | {'全笔胜率':>7} | {'全笔均盈':>8} | {'全笔PF':>6} | {'训均':>7} | {'盲均':>7} | {'熊均':>7}")
    lines.append("  " + "-" * 116)
    for k_lbl, klo, khi in k_bins:
        sub = [r for r in all_core if klo <= day_k_cnt.get(str(r[2]), 1) <= khi]
        if not sub:
            continue
        its = [(str(r[2]), str(r[3]), str(r[4]), score_by_ranker(r[5], "R0_ORIG_SCORE"), float(r[6][0]), str(r[6][1])) for r in sub]
        st = summarize_real_slots(its, 3)
        lines.append(
            f"  {k_lbl:<16} | {st['days']:>6} | {st['n']:>5} | {st['daily_ew_avg']:>+9.2f}% | {st['win']:>6.1f}% | {st['avg']:>+7.2f}% | "
            f"{st['pf']:>6.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}%"
        )

    # 1.2 剔除 2024-09-24 ~ 2024-10-15 史诗暴涨段压测 + 按日等权均值对照
    its_full = [(str(r[2]), str(r[3]), str(r[4]), score_by_ranker(r[5], "R0_ORIG_SCORE"), float(r[6][0]), str(r[6][1])) for r in all_core]
    its_no924 = [x for x in its_full if not ("2024-09-24" <= x[0] <= "2024-10-15")]
    st_full = summarize_real_slots(its_full, 3)
    st_no924 = summarize_real_slots(its_no924, 3)
    lines.append("\n▶ 2) 全量 vs 彻底挖掉「2024-09-24 ~ 10-15」史诗暴涨段生存对比：")
    for lbl_s, st_s in (("完整 2020~2026 全样本", st_full), ("剔除 924 超级行情压测", st_no924)):
        if st_s:
            lines.append(
                f"  • {lbl_s:<20} | {st_s['n']}笔({st_s['days']}天) | 按日等权均盈={st_s['daily_ew_avg']:+.2f}%(日胜{st_s['daily_ew_win']:.1f}%) | "
                f"实盘3仓(成交{st_s['exec_n']}笔·实胜{st_s['exec_win']:.1f}%·实均{st_s['exec_avg']:+.2f}%·实PF={st_s['exec_pf']:.2f}): "
                f"{st_s['tot_ret']:+.1f}% / 回撤{st_s['max_dd']:.1f}% / 正年{st_s['pos_yrs']}"
            )

    # 1.3 12 个自然月季节性分布（检验是否只吃 4/8/10 月财报跳空）
    lines.append("\n▶ 3) 12 个自然月分布（检验全年通用性 vs 财报季效应）：")
    mo_parts = []
    for mo in range(1, 13):
        ms = f"{mo:02d}"
        m_rets = [float(r[6][0]) for r in all_core if str(r[2])[5:7] == ms]
        if m_rets:
            mo_parts.append(f"{mo}月:{len(m_rets)}笔/{sum(m_rets)/len(m_rets):+.2f}%")
    lines.append("  " + " | ".join(mo_parts[:6]))
    lines.append("  " + " | ".join(mo_parts[6:]))

    # ================= 模块二：8 大实盘同日多票选股排序器 PK =================
    lines.append("\n" + "=" * 156)
    lines.append("🎯 【模块二 · 8 大实盘同日多票选股排序器 PK（解决实盘 3 仓挑前 3 只到底按谁排最赚！）】")
    rankers_meta = [
        ("R0_ORIG_SCORE", "原默认综合分(轻套+距压+低位+弹性)"),
        ("R1_DEEP_GREEN", "次日09:25绿开最深优先(专挑-3~-1%错杀)"),
        ("R2_BIG_GAP",    "T0跳空幅度最大优先(主力抢筹最决绝)"),
        ("R3_LOW_TURN",   "换手最温和偏低优先(2~4%锁筹最稳)"),
        ("R4_LOW_VR5",    "量比最小/缩量跳空优先(VR5<=1.4x)"),
        ("R5_SMALL_MV",   "流通市值最小优先(轻盘高弹性)"),
        ("R6_BIG_AMT",    "成交额最大优先(机构核心中军)"),
        ("R7_HIGH_SCR",   "反死水弹性SCR最高优先"),
        ("R8_COMBO_ALPHA","V32.8细档融合排序(深绿+低量比+温和换+高弹性)"),
    ]
    lines.append(f"  {'排序器代码':<15} | {'3仓成交':>6} | {'实盘胜率':>7} | {'实盘均盈':>8} | {'实盘PF':>6} | {'3仓6年复利':>9} | {'3仓回撤':>7} | {'3仓卡玛':>6} | {'正年':>4} | {'2仓复利':>8} | {'2仓回撤':>7} | 说明")
    lines.append("  " + "-" * 144)
    best_ranker_id = "R0_ORIG_SCORE"
    best_ranker_key = (-999, -999.0, -999.0)
    ranker_md = []
    for rk_id, rk_desc in rankers_meta:
        its_r = [(str(r[2]), str(r[3]), str(r[4]), score_by_ranker(r[5], rk_id), float(r[6][0]), str(r[6][1])) for r in all_core]
        st3 = summarize_real_slots(its_r, 3)
        st2 = summarize_real_slots(its_r, 2)
        if not st3:
            continue
        k_cmp = (st3["pos_yrs_n"], round(st3["calmar"], 2), st3["tot_ret"])
        if k_cmp > best_ranker_key:
            best_ranker_key = k_cmp
            best_ranker_id = rk_id
        r2_s = f"{st2['tot_ret']:>+7.1f}%" if st2 else "    --"
        d2_s = f"{st2['max_dd']:>6.1f}%" if st2 else "    --"
        lines.append(
            f"  {rk_id:<15} | {st3['exec_n']:>6} | {st3['exec_win']:>6.1f}% | {st3['exec_avg']:>+7.2f}% | {st3['exec_pf']:>6.2f} | "
            f"{st3['tot_ret']:>+8.1f}% | {st3['max_dd']:>6.1f}% | {st3['calmar']:>6.2f} | {st3['pos_yrs']:>4} | {r2_s} | {d2_s} | {rk_desc}"
        )
        ranker_md.append((k_cmp, f"**{rk_id}**（{rk_desc}）：实盘胜 {st3['exec_win']:.1f}% / 实均 {st3['exec_avg']:+.2f}% / 3仓 **{st3['tot_ret']:+.1f}%** (回撤 {st3['max_dd']:.1f}% / 正年 {st3['pos_yrs']}) / 2仓 **{st2['tot_ret']:+.1f}%**"))

    # ================= 模块三：6 大实盘买法全谱系 PK（使用上面胜出的最强排序器） =================
    lines.append("\n" + "=" * 156)
    lines.append(f"⚡ 【模块三 · 6 大实盘买法全谱系 PK（统一使用最优排序器 {best_ranker_id} × E4_30_50_2D）】")
    buys_meta = [
        (0, "B1_AUC_GREEN_35",  "09:25 绿开 [-3.5%, 0.0%] 直接买（现行基准）"),
        (1, "B2_AUC_SWEET_30",  "09:25 精准甜区 [-3.0%, -0.5%] 直接买"),
        (2, "B3_AUC_DEEP_10",   "09:25 深度绿开 [-3.5%, -1.0%] 狙击"),
        (3, "B4_INTRADAY_DIP",  "不限红绿开(-3.5~+2%) · 盘中击穿 -1.2% 挂单低吸"),
        (4, "B5_GAP_EDGE_BUY",  "精准回踩 T0 跳空缺口上沿(昨高+0.5%) 承接低吸"),
        (5, "B6_NO_MON_GREEN",  "避开周一(仅周二~周五) + 09:25 绿开 [-3.5%, 0.0%] 买"),
    ]
    lines.append(f"  {'买法代码':<16} | {'总笔':>5} | {'按日均盈':>8} | {'3仓成交':>6} | {'实盘胜率':>7} | {'实盘均盈':>8} | {'实盘PF':>6} | {'3仓复利':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} | {'2仓复利':>8} | 买法说明")
    lines.append("  " + "-" * 148)
    buy_md = []
    for bid, bcode, bdesc in buys_meta:
        sub_b = [r for r in all_buy if int(r[0]) == bid]
        if not sub_b:
            continue
        its_b = [(str(r[1]), str(r[2]), str(r[3]), score_by_ranker(r[4], best_ranker_id), float(r[5][0]), str(r[5][1])) for r in sub_b]
        st3 = summarize_real_slots(its_b, 3)
        st2 = summarize_real_slots(its_b, 2)
        r2_s = f"{st2['tot_ret']:>+7.1f}%" if st2 else "    --"
        lines.append(
            f"  {bcode:<16} | {st3['n']:>5} | {st3['daily_ew_avg']:>+7.2f}% | {st3['exec_n']:>6} | {st3['exec_win']:>6.1f}% | {st3['exec_avg']:>+7.2f}% | "
            f"{st3['exec_pf']:>6.2f} | {st3['tot_ret']:>+7.1f}% | {st3['max_dd']:>6.1f}% | {st3['calmar']:>5.2f} | {st3['pos_yrs']:>4} | {r2_s} | {bdesc}"
        )
        buy_md.append(f"- **{bcode}**（{bdesc}）：3仓成交{st3['exec_n']}笔｜实胜 {st3['exec_win']:.1f}%｜实均 {st3['exec_avg']:+.2f}%｜3仓 **{st3['tot_ret']:+.1f}%** (回撤 {st3['max_dd']:.1f}% / 正年 {st3['pos_yrs']})｜2仓 **{st2['tot_ret']:+.1f}%**")

    # ================= 模块四：12 个全新进阶基因 SOS-DP 全排列组合穷举（8,192 组） =================
    sos0 = run_sos_dp_12bit(all_core, 0)
    sos1 = run_sos_dp_12bit(all_core, 1)
    sos_m = {0: sos0, 1: sos1}
    pvals = []
    for ex_i in (0, 1):
        for st in sos_m[ex_i]:
            if st and st["n"] >= 150:
                pvals.append((st["p"], ex_i, st["mask"]))
    pvals.sort(key=lambda x: x[0])
    m_tests = max(len(pvals), 1)
    q_map = {}
    min_q = 1.0
    for rk_rev in range(m_tests - 1, -1, -1):
        pv, ex_i, m = pvals[rk_rev]
        qv = min(min_q, pv * m_tests / (rk_rev + 1))
        min_q = qv
        q_map[(ex_i, m)] = qv

    cands = []
    for ex_i in (0, 1):
        for st in sos_m[ex_i]:
            if not st or st["n"] < 200 or st["k"] > 5:
                continue
            if st["tr_n"] < 45 or st["bl_n"] < 45:
                continue
            if st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0 and st["pf"] >= 2.0:
                cands.append((ex_i, st["mask"], st))
    cands.sort(key=lambda x: (x[2]["pf"], x[2]["w_lo"]), reverse=True)
    shortlist = cands[:50]

    adv_scored = []
    for ex_i, mask, st_sos in shortlist:
        r_pos, s_pos = ex_i * 2, ex_i * 2 + 1
        its_m = [
            (str(r[2]), str(r[3]), str(r[4]), score_by_ranker(r[5], best_ranker_id), float(r[6][r_pos]), str(r[6][s_pos]), (str(r[1]), r[5]))
            for r in all_core if (int(r[0]) & mask) == mask
        ]
        st3 = summarize_real_slots(its_m, 3)
        st2 = summarize_real_slots(its_m, 2)
        if not st3:
            continue
        qv = q_map.get((ex_i, mask), 1.0)
        adv_scored.append({"ex_i": ex_i, "mask": mask, "st3": st3, "st2": st2, "q": qv, "its": its_m})

    adv_scored.sort(
        key=lambda x: (
            1 if (x["st3"]["tot_ret"] > 0 and x["q"] < 0.05) else 0,
            x["st3"]["pos_yrs_n"],
            round(x["st3"]["calmar"], 2),
            x["st3"]["tot_ret"],
            x["st3"]["exec_pf"],
        ),
        reverse=True,
    )

    lines.append("\n" + "=" * 156)
    lines.append(f"👑 【模块四 · 12个全新进阶基因 8,192组 SOS-DP 精确全穷举冠军榜（配合最优排序器 {best_ranker_id} · >=200笔 · 训/盲/熊全正）】")
    lines.append("12新基因字典：" + " | ".join(f"{k}={v}" for k, v in NEW_GENES))
    adv_md = []
    seen_s = set()
    top_champ = None
    rk_a = 0
    for obj in adv_scored:
        sig = (obj["ex_i"], obj["st3"]["exec_n"], round(obj["st3"]["tot_ret"], 1))
        if sig in seen_s:
            continue
        seen_s.add(sig)
        rk_a += 1
        if top_champ is None:
            top_champ = obj
        st3, st2, m, ex_i = obj["st3"], obj["st2"], obj["mask"], obj["ex_i"]
        lines.append(
            f"  #{rk_a} {mask_to_formula(m)} × {EXITS_ORDER[ex_i]} | {st3['n']}笔(训{st3['tr_n']}/盲{st3['bl_n']}) | "
            f"按日均{st3['daily_ew_avg']:+.2f}% | 全胜{st3['win']:.1f}% / PF={st3['pf']:.2f} | FDR_q={obj['q']:.4f}"
        )
        lines.append(f"      ├─ 新增条件：{mask_to_cn(m)} | 训{st3['tr']:+.2f}% / 盲{st3['bl']:+.2f}% / 熊{st3['br']:+.2f}%")
        lines.append(
            f"      ├─ 3仓实盘(成交{st3['exec_n']}笔·实胜{st3['exec_win']:.1f}%·实均{st3['exec_avg']:+.2f}%·实PF={st3['exec_pf']:.2f}): "
            f"{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 正年{st3['pos_yrs']} | 逐年={st3['yr_ret']}"
        )
        if st2:
            lines.append(
                f"      └─ 2仓实盘(成交{st2['exec_n']}笔·实胜{st2['exec_win']:.1f}%): {st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
            )
        adv_md.append(f"{rk_a}. `{mask_to_formula(m)} × {EXITS_ORDER[ex_i]}`｜{st3['n']}笔｜实胜 {st3['exec_win']:.1f}%｜实均 {st3['exec_avg']:+.2f}%｜3仓 **{st3['tot_ret']:+.1f}%** (回撤 {st3['max_dd']:.1f}% / 卡玛 {st3['calmar']:.2f} / 正年 {st3['pos_yrs']})｜2仓 **{st2['tot_ret']:+.1f}%**")
        if rk_a >= 8:
            break

    # ================= 模块五：2026年最近 15 笔真实实盘成交明细（通达信肉眼打假校验！） =================
    lines.append("\n" + "=" * 156)
    lines.append("🧾 【模块五 · 2026年最新 15 笔真实实盘 3 仓成交明细（可直接打开通达信核对每一根K线，0未来函数验真）】")
    target_its = top_champ["its"] if top_champ else [
        (str(r[2]), str(r[3]), str(r[4]), score_by_ranker(r[5], best_ranker_id), float(r[6][0]), str(r[6][1]), (str(r[1]), r[5]))
        for r in all_core
    ]
    _, exec_log = summarize_real_slots(target_its, 3, return_exec_log=True)
    recent_log = [x for x in exec_log if x[1] >= "2026"][-15:]
    if not recent_log:
        recent_log = exec_log[-15:]
    lines.append(f"  {'股票代码':<8} | {'T0信号日':<10} | {'T1买入日':<10} | {'卖出日':<10} | {'T0跳空':>7} | {'T1开盘':>7} | {'T0换手':>6} | {'T0量比':>6} | {'净盈亏':>8}")
    lines.append("  " + "-" * 96)
    for x in recent_log:
        d_buy, yr, code, sc, ret_p, d_sell, meta = x
        d_sig, ft = meta
        lines.append(
            f"  {code:<8} | {d_sig:<10} | {d_buy:<10} | {d_sell:<10} | {ft[5]:>+6.2f}% | {ft[4]:>+6.2f}% | {ft[6]:>5.1f}% | {ft[7]:>5.2f}x | {ret_p:>+7.2f}%"
        )
    lines.append("=" * 156)

    report = "\n".join(lines)
    ranker_md.sort(key=lambda x: x[0], reverse=True)
    summary_lines = [
        f"## V32.9 终极照妖镜 × 8大排序器 × 6大买法 × 12新基因穷举摘要 ({get_bj_now_str()})",
        f"- 有效主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 核心样本：{len(all_core)} 笔({len(day_k_cnt)}交易日)",
        f"- 剔除924超级行情压测：3仓 **{st_no924['tot_ret']:+.1f}%** / 回撤 {st_no924['max_dd']:.1f}% / 正年 {st_no924['pos_yrs']} / 按日等权均盈 {st_no924['daily_ew_avg']:+.2f}%" if st_no924 else "",
        "",
        "### 🎯 最强实盘同日选股排序器 Top 3",
    ] + [f"- {txt}" for _, txt in ranker_md[:3]] + [
        "",
        "### ⚡ 6大实盘买法 PK",
    ] + buy_md + [
        "",
        "### 👑 12新基因 8,192组 SOS-DP 冠军 Top 3",
    ] + adv_md[:3]
    summary_txt = "\n".join(x for x in summary_lines if x is not None) + "\n"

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
    print(f"\n✅ V32.9 终极照妖镜与排序器战报已落盘（合并耗时 {time.time()-t_m0:.1f}s）！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.9 终极照妖镜×排序器×买法×新基因穷举引擎")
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
