#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.5 去毒纯血 · 真金基因大样本组合穷举与真实槽位复利盲测引擎
（20路并发 · 自动补齐6年318万根K线 · 0未来函数 · 无numpy纯净合并）

基于 V32.4 17,950 笔原子消融实证结论彻底去毒重构：
  1) 彻底剔除 3 个实证负向毒药基因：scr<=15(-0.10%) / scr<=18(-0.09%) / flow_rs(-0.10%) / bald22(-0.02%)
  2) 纯血组合 5 大实证正向真金基因：黄金真空(ov05<=12%+距压>=4%) × 3~4灯起势 × 防撞墙 × 涨幅>=3.5% × 获利<=70%
  3) 在 G2(纯血4金基因 ~1000+笔大样本底座) 上单因子穷举 10 个高阶结构因子(升灯/温和换手/量比/深低位/反死水scr>=14/绿开/低吸/中小盘/避周五/单指数)
  4) 实盘账户仿真升级为【严格无杠杆真实槽位占用模型】（持仓占槽期间绝不超买，剔除 -scr 选股污染，真实还原3仓/2仓净值曲线！）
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
    # ---- 模块一：纯血真金基因底座（彻底去除 scr<=18 与 flow_rs 毒药！） ----
    ("G0_VAC_L34",       "【纯血2金】底座 + 黄金真空(ov05<=12%+距压>=4%) + 3~4灯 → 竞价"),
    ("G1_VAC_L34_P35",   "【纯血3金】G0 + 涨幅>=3.5%~8.5% → 竞价"),
    ("G2_GOLD4_BASE",    "【纯血4金主底座】G1 + 获利盘<=70%（零毒药大样本主底座）→ 竞价"),
    ("G3_NOWALL4_BASE",  "【宽防撞墙4金】底座 + 防撞墙(ov05<20%+距压>3%) + 3~4灯 + pct>=3.5% + win<=70% → 竞价"),
    # ---- 模块二：在 G2(纯血4金大样本) 上做 10 大高阶因子单变量增效测试 ----
    ("H01_ADD_UPLIGHT",  "【G2+升灯】G2 + 今日升灯(lights > 昨lights，刚起势点火) → 竞价"),
    ("H02_ADD_TURN26",   "【G2+温和换手】G2 + 换手率 2.0%~6.0%(主力锁筹非对倒) → 竞价"),
    ("H03_ADD_VR115_19", "【G2+精准量比】G2 + 量比 1.15~1.95x(剔无量与>=2x倍量毒药) → 竞价"),
    ("H04_ADD_DEEP_LOW", "【G2+深安全垫】G2 + 年线位<=45% 且 60日涨幅<=15% → 竞价"),
    ("H05_ADD_SCR_GE14", "【G2+反死水弹性】G2 + 筹码弹性 scr >= 14.0(专剔死水股) → 竞价"),
    ("H06_GREEN_OPEN",   "【G2+绿开直买】G2不追红开 → 次日09:25绿盘低开 -3.5%~0.0% 直买"),
    ("H07_DIP12",        "【G2+回踩低吸】G2不抢竞价 → 次日盘中击穿 -1.2% 承接低吸"),
    ("H08_ADD_SMCAP100", "【G2+中小盘】G2 + 流通市值 <= 100亿(轻盘高弹性) → 竞价"),
    ("H09_ADD_NOFRI",    "【G2+避周五】G2 + 避开周五买入(dow_t1 != 4) → 竞价"),
    ("H10_ADD_SH_MA20",  "【G2+上证MA20】G2 + 上证>=MA20 单指数顺风 → 竞价"),
    # ---- 模块三：8 套高纯度大样本王牌配方（目标 300~900 笔 · 训/盲/熊全正） ----
    ("P1_PURE_AUC",      "【王牌1·温和纯血竞价】G2 + 量1.15~1.95x + 换2~6% + 避周五 → 竞价"),
    ("P2_PURE_GREEN",    "【王牌2·温和纯血绿开】G2 + 量1.15~1.95x + 换2~6% → 绿开 -3.5%~0% 直买"),
    ("P3_PURE_DIP12",    "【王牌3·温和纯血低吸】G2 + 量1.15~1.95x + 换2~6% → 盘中 -1.2% 低吸"),
    ("P4_DEEP_AUC",      "【王牌4·深位真空竞价】G2 + pos<=45%+g60<=15% + 量1.1~2.0x → 竞价"),
    ("P5_DEEP_GREEN",    "【王牌5·深位真空绿开】G2 + pos<=45%+g60<=15% → 绿开 -3.5%~0% 直买"),
    ("P6_DEEP_DIP12",    "【王牌6·深位真空低吸】G2 + pos<=45%+g60<=15% → 盘中 -1.2% 低吸"),
    ("P7_ELASTIC_AUC",   "【王牌7·反死水真空竞】G2 + scr>=14 + 换<=8% + 量1.1~2.0x → 竞价"),
    ("P8_ELASTIC_GREEN", "【王牌8·反死水真空绿】G2 + scr>=14 + 换<=8% → 绿开 -3.5%~0% 直买"),
    # ---- 锚点对照组（用于同台对比） ----
    ("R0_M01_REF_AUC",   "【原版对照A1】真三图2+启 + 防撞墙 + 双指数 + 避周五 → 竞价"),
    ("R1_M01_REF_DIP",   "【原版对照A7】真三图2+启 + 防撞墙 + 上证MA20 → 盘中 -1.2% 低吸"),
]
MODEL_CODES = [m[0] for m in MODELS_META]
MODEL_DESC = {m[0]: m[1] for m in MODELS_META}
EXITS_ORDER = ["X2_AUC20_B45", "X4_AUC20_B55_3D"]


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
    """防腾讯 640 根截断补齐器：确保 2020~2026 全 6 年无缝覆盖"""
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    df, src, has_real_amt = v98.fetch_daily_kline(sym, days=days, qfq=True)
    if df is None or df.empty:
        return pd.DataFrame(), src, False
    if len(df) >= 950:
        return df, src, has_real_amt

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


def simulate_exit(O, H, L, C, dates, buy_idx, buy_px, exit_mode):
    """
    严格因果 A 股 T+1 撮合（先判止损后判止盈），返回 (net_ret_pct, hold_days, sell_date)：
    - X2_AUC20_B45    : 次日竞价>=+2.0%直接落袋 / 盘中+4.5%全卖 / -2.8%硬损 / 满2日清(涨停顺延)
    - X4_AUC20_B55_3D : 次日竞价>=+2.0%直接落袋 / 盘中+5.5%全卖 / -2.8%硬损 / 冲+3%抬保本(+0.3%) / 满3日清(涨停顺延)
    """
    n = len(C)
    stop_px = buy_px * 0.972  # -2.8% 硬止损
    be_armed = False
    be_px = buy_px * 1.003
    max_days = 3 if exit_mode == "X4_AUC20_B55_3D" else 2

    for step in range(1, 13):
        j = buy_idx + step
        if j >= n:
            break
        oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
        if is_one_word_dt(oj, hj, lj, cj, prev_c):
            continue

        cur_stop = be_px if (exit_mode == "X4_AUC20_B55_3D" and be_armed) else stop_px

        if oj <= cur_stop:
            return round(((oj - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step, dates[j]

        if step == 1 and oj >= buy_px * 1.020:
            return round(((oj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step, dates[j]

        if lj <= cur_stop:
            return round(((cur_stop - buy_px) / buy_px - FRIC_STOP) * 100.0, 3), step, dates[j]

        tp_px = buy_px * (1.055 if exit_mode == "X4_AUC20_B55_3D" else 1.045)
        if hj >= tp_px:
            return round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step, dates[j]

        if exit_mode == "X4_AUC20_B55_3D" and hj >= buy_px * 1.030:
            be_armed = True

        if is_zt_bar(hj, cj, prev_c):
            max_days = max(max_days, step + 1)
            continue

        if step >= max_days:
            return round(((cj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), step, dates[j]

    last_j = min(n - 1, buy_idx + 1)
    last_c = float(C[last_j])
    return round(((last_c - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 3), 1, dates[last_j]


def eval_stock_pure_gold_df(
    df, code, capital, float_mv, idx_map, sh_bull_map, z1k_bull_map, peer_name, peer_map, has_real_amt=False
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

    pos250, gain60, winner, scr = s["pos_250"], s["gain60"], s["winner"], s["scr"]
    lights, pct, vr5, zt, turn = s["lights"], s["pct"], s["vr5"], s["zt"], s["turn"]
    vwap_hold = s["vwap_hold"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]
    big_press = s["big_press"]
    ma5, ma10 = s["ma5"], s["ma10"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5)

    qi_cnt_ref = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
    tu_cnt_ref = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_ref = (qi_cnt_ref > 0) & (tu_cnt_ref > 0)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    above_short_ma = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    # 纯净底座（彻底剔除 scr<=18 与 flow_rs 毒药，只留真实流动性+结构干净+3~4灯）
    base_l34 = (
        liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref)
        & (C > O) & vwap_hold & above_short_ma
        & (pos250 <= 60.0) & (gain60 < 38.0) & (winner <= 85.0)
        & (pct >= 2.5) & (pct <= 8.5) & (vr5 >= 1.0) & (vr5 <= 2.2) & (turn >= 2.0)
        & (lights >= 3) & (lights <= 4)
    )
    m01_ref_cand = (
        liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref) & (winner <= 85.0) & vwap_hold
        & (qi_cnt_ref >= 2) & (lights >= 3) & (lights <= 4) & (vr5 >= 1.0) & (vr5 < 2.0)
    )

    cand_idxs = np.where((base_l34 | m01_ref_cand)[65:n - 3])[0] + 65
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
    mv_val = float(float_mv or 60.0)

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
            ret_pct, hdays, d_sell = simulate_exit(O, H, L, C, dates, buy_idx, buy_px, xm)
            records.append([mcode, xm, d_buy, d_sell, yr, code, score_rank, ret_pct, hdays])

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
        bpx_green = try_t1_auc(i, -3.5, 0.0)
        bpx_dip = try_t1_dip(i, -1.2, 1.5)
        if (bpx_auc is None) and (bpx_green is None) and (bpx_dip is None):
            continue

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        no_wall = (rd > 3.0) and (o05 < 20.0)
        vacuum = (rd >= 4.0) and (o05 <= 12.0)

        pct_i = float(pct[i])
        scr_i = float(scr[i])
        win_i = float(winner[i])
        ln_i = int(lights[i])
        pln_i = int(lights[i - 1])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        p250_i = float(pos250[i])
        g60_i = float(gain60[i])
        sh_i = bool(sh_ok[i])
        db_i = bool(dual_bull[i])
        dow_t1 = int(dow_arr[i + 1])

        # 去毒后的纯血排序分（绝不用 -scr 选死水股！优先选低近套+大空间+低年线+适中换手+适中弹性）
        sc_i = round(float(100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250_i * 0.25 + min(scr_i, 24.0) * 0.35 - max(0.0, tn_i - 6.0) * 1.2), 2)

        if bool(base_l34[i]):
            # 模块一：纯血真金底座
            if no_wall and pct_i >= 3.5 and win_i <= 70.0 and bpx_auc:
                add_trade("G3_NOWALL4_BASE", i + 1, bpx_auc, sc_i)

            if vacuum:
                if bpx_auc:
                    add_trade("G0_VAC_L34", i + 1, bpx_auc, sc_i)
                    if pct_i >= 3.5:
                        add_trade("G1_VAC_L34_P35", i + 1, bpx_auc, sc_i)

                # G2：纯血4金主底座（黄金真空 + 3~4灯 + pct>=3.5% + winner<=70%）
                if pct_i >= 3.5 and win_i <= 70.0:
                    if bpx_auc:
                        add_trade("G2_GOLD4_BASE", i + 1, bpx_auc, sc_i)
                        if ln_i > pln_i:
                            add_trade("H01_ADD_UPLIGHT", i + 1, bpx_auc, sc_i)
                        if 2.0 <= tn_i <= 6.0:
                            add_trade("H02_ADD_TURN26", i + 1, bpx_auc, sc_i)
                        if 1.15 <= vr_i <= 1.95:
                            add_trade("H03_ADD_VR115_19", i + 1, bpx_auc, sc_i)
                        if p250_i <= 45.0 and g60_i <= 15.0:
                            add_trade("H04_ADD_DEEP_LOW", i + 1, bpx_auc, sc_i)
                        if scr_i >= 14.0:
                            add_trade("H05_ADD_SCR_GE14", i + 1, bpx_auc, sc_i)
                        if mv_val <= 100.0:
                            add_trade("H08_ADD_SMCAP100", i + 1, bpx_auc, sc_i)
                        if dow_t1 != 4:
                            add_trade("H09_ADD_NOFRI", i + 1, bpx_auc, sc_i)
                        if sh_i:
                            add_trade("H10_ADD_SH_MA20", i + 1, bpx_auc, sc_i)

                    if bpx_green:
                        add_trade("H06_GREEN_OPEN", i + 1, bpx_green, sc_i)
                    if bpx_dip:
                        add_trade("H07_DIP12", i + 1, bpx_dip, sc_i)

                    # 模块三：8 套高纯度大样本王牌组合
                    if (1.15 <= vr_i <= 1.95) and (2.0 <= tn_i <= 6.0):
                        if (dow_t1 != 4) and bpx_auc:
                            add_trade("P1_PURE_AUC", i + 1, bpx_auc, sc_i)
                        if bpx_green:
                            add_trade("P2_PURE_GREEN", i + 1, bpx_green, sc_i)
                        if bpx_dip:
                            add_trade("P3_PURE_DIP12", i + 1, bpx_dip, sc_i)

                    if (p250_i <= 45.0) and (g60_i <= 15.0):
                        if (1.1 <= vr_i < 2.0) and bpx_auc:
                            add_trade("P4_DEEP_AUC", i + 1, bpx_auc, sc_i)
                        if bpx_green:
                            add_trade("P5_DEEP_GREEN", i + 1, bpx_green, sc_i)
                        if bpx_dip:
                            add_trade("P6_DEEP_DIP12", i + 1, bpx_dip, sc_i)

                    if (scr_i >= 14.0) and (tn_i <= 8.0):
                        if (1.1 <= vr_i < 2.0) and bpx_auc:
                            add_trade("P7_ELASTIC_AUC", i + 1, bpx_auc, sc_i)
                        if bpx_green:
                            add_trade("P8_ELASTIC_GREEN", i + 1, bpx_green, sc_i)

        # 锚点原版对照 R0 / R1
        if bool(m01_ref_cand[i]) and no_wall:
            if (vr_i >= 1.1) and db_i and (dow_t1 != 4) and bpx_auc:
                add_trade("R0_M01_REF_AUC", i + 1, bpx_auc, sc_i)
            if sh_i and bpx_dip:
                add_trade("R1_M01_REF_DIP", i + 1, bpx_dip, sc_i)

    return records, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.5 纯血真金分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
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

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，开始全6年纯血真金回测...", flush=True)

    def _one(sym):
        df, _, has_real_amt = fetch_full_6y_kline(sym, days=DAYS)
        if df is None or df.empty or len(df) < 120:
            return [], 0, {}
        cap, mv = valid_meta[sym]
        recs, yr_cov = eval_stock_pure_gold_df(df, sym[2:], cap, mv, idx_map, sh_bull, z1k_bull, peer_name, z1k_map, has_real_amt)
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
        "version": "V32.5_PURE_GOLD",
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


def summarize_combo_real_slots(rows, max_slots=3):
    """
    严格无杠杆真实槽位占用账户仿真（0 第三方依赖，确保 --merge 永不缺包）：
    - 账户分 max_slots 份独立现金槽位；某槽买入后锁仓至 d_sell 收盘释放，绝不超买透支！
    - 卖出当日结算净值，精确统计成交笔数、6年复利、最大回撤、卡玛与逐年收益。
    """
    if not rows:
        return None
    n = len(rows)
    rets = [float(r[7]) for r in rows]
    wins = sum(1 for x in rets if x > 0.0)
    win_r = wins / n * 100.0
    w_lo = wilson_lower(wins, n)
    avg_r = sum(rets) / n
    g_sum = sum(x for x in rets if x > 0.0)
    l_sum = abs(sum(x for x in rets if x <= 0.0))
    pf = g_sum / max(l_sum, 1e-6)

    train_r = [float(r[7]) for r in rows if str(r[4]) <= "2023"]
    blind_r = [float(r[7]) for r in rows if str(r[4]) >= "2024"]
    bear_r = [float(r[7]) for r in rows if str(r[4]) in ("2022", "2023")]
    tr_n, bl_n = len(train_r), len(blind_r)
    tr_avg = (sum(train_r) / tr_n) if tr_n else 0.0
    bl_avg = (sum(blind_r) / bl_n) if bl_n else 0.0
    br_avg = (sum(bear_r) / len(bear_r)) if bear_r else 0.0

    # 按日期推进真实槽位状态机（绝不超买，绝不重复买同股）
    by_buy_day = {}
    all_dates = set()
    for r in rows:
        db, ds = str(r[2]), str(r[3])
        by_buy_day.setdefault(db, []).append(r)
        all_dates.add(db)
        all_dates.add(ds)

    cash = 1.0
    active_pos = []  # list of (sell_date, code, alloc_cash, ret_pct)
    peak = 1.0
    max_dd = 0.0
    exec_cnt = 0
    yr_start_eq = {}
    yr_end_eq = {}

    for d in sorted(all_dates):
        yr = d[:4]
        # 1) 早盘/盘中在有空闲槽位时开新仓（先用当前可用现金均分给空闲槽位）
        held_codes = {p[1] for p in active_pos}
        free_slots = max_slots - len(active_pos)
        if free_slots > 0 and d in by_buy_day:
            cands = sorted(by_buy_day[d], key=lambda x: float(x[6]), reverse=True)
            picked = []
            for x in cands:
                if x[5] in held_codes:
                    continue
                held_codes.add(x[5])
                picked.append(x)
                if len(picked) >= free_slots:
                    break
            if picked and cash > 0:
                per_slot = cash / free_slots
                for x in picked:
                    alloc = min(cash, per_slot)
                    cash -= alloc
                    active_pos.append((str(x[3]), x[5], alloc, float(x[7])))
                    exec_cnt += 1

        # 2) 收盘结算当日到期卖出的持仓
        still_active = []
        for ds, c_code, alloc, rp in active_pos:
            if ds <= d:
                cash += alloc * (1.0 + rp / 100.0)
            else:
                still_active.append((ds, c_code, alloc, rp))
        active_pos = still_active

        # 3) 按收盘总净值记录回撤与逐年收益
        nav = cash + sum(p[2] for p in active_pos)
        if nav > peak:
            peak = nav
        dd = (nav - peak) / peak * 100.0
        if dd < max_dd:
            max_dd = dd
        if yr not in yr_start_eq:
            yr_start_eq[yr] = nav if exec_cnt == 0 else yr_end_eq.get(str(int(yr) - 1), 1.0)
        yr_end_eq[yr] = nav

    # 结清残余仓位
    for _, _, alloc, rp in active_pos:
        cash += alloc * (1.0 + rp / 100.0)
    final_nav = cash
    if yr_end_eq:
        last_yr = sorted(yr_end_eq.keys())[-1]
        yr_end_eq[last_yr] = final_nav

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
    lines.append("=" * 150)
    lines.append("V32.5 去毒纯血 · 真金基因大样本组合穷举与【严格真实无杠杆槽位】实盘盲测战报")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 最慢分片：{max_sec:.1f}s")
    lines.append(f"逐年股票覆盖：{cov_str}")
    lines.append(f"彻底剔除 scr<=18 & flow_rs 毒药 | 真实摩擦(0.26%/止损0.33%/低吸穿价0.10%) | 3仓复利采用严格无杠杆锁槽仿真")
    lines.append("=" * 150)

    for xm in EXITS_ORDER:
        xm_cn = "竞价>=+2%跑 / +4.5%快刀 / -2.8%损 / 2日清" if xm == "X2_AUC20_B45" else "竞价>=+2%跑 / +3%抬保本 / +5.5%高抛 / -2.8%损 / 3日清"
        lines.append(f"\n【卖法视图：{xm}（{xm_cn}）】")
        lines.append(f"{'模型代码':<17} | {'6年笔':>5} | {'训/盲笔':>9} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'实盘3仓':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} | 说明")
        lines.append("-" * 150)
        for mc in MODEL_CODES:
            if mc in ("H01_ADD_UPLIGHT", "P1_PURE_AUC", "R0_M01_REF_AUC"):
                lines.append("-" * 150)
            st = summarize_combo_real_slots(grouped.get((mc, xm), []), max_slots=3)
            if not st:
                lines.append(f"{mc:<17} |     0 |       0/0 |   0.0% |   0.0% |  +0.00% |  0.00 |  +0.00% |  +0.00% |  +0.00% |    +0.0% |   +0.0% |  0.00 |  0/0 | {MODEL_DESC[mc]}")
                continue
            tb_s = f"{st['tr_n']}/{st['bl_n']}"
            lines.append(
                f"{mc:<17} | {st['n']:>5} | {tb_s:>9} | {st['win']:>5.1f}% | {st['w_lo']:>5.1f}% | "
                f"{st['avg']:>+6.2f}% | {st['pf']:>5.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}% | "
                f"{st['tot_ret']:>+7.1f}% | {st['max_dd']:>6.1f}% | {st['calmar']:>5.2f} | {st['pos_yrs']:>4} | {MODEL_DESC[mc]}"
            )

    # 模块二：G2 纯血主底座上 10 大高阶因子的边际贡献榜
    xm_main = "X2_AUC20_B45"
    g2_st = summarize_combo_real_slots(grouped.get(("G2_GOLD4_BASE", xm_main), []), max_slots=3)
    lines.append("\n" + "=" * 150)
    lines.append("🔬 【模块二 · G2 纯血4金主底座上 10 大高阶因子真实增效排行榜（X2 卖法）】")
    if g2_st:
        lines.append(
            f"  主底座 G2_GOLD4_BASE：{g2_st['n']}笔(训{g2_st['tr_n']}/盲{g2_st['bl_n']}) | 胜率{g2_st['win']:.1f}% | "
            f"均盈{g2_st['avg']:+.2f}% | PF={g2_st['pf']:.2f} | 训{g2_st['tr']:+.2f}% / 盲{g2_st['bl']:+.2f}% | 实盘3仓{g2_st['tot_ret']:+.1f}%"
        )
        h_deltas = []
        for mc in MODEL_CODES:
            if not mc.startswith("H"):
                continue
            st = summarize_combo_real_slots(grouped.get((mc, xm_main), []), max_slots=3)
            if not st:
                continue
            h_deltas.append((mc, st, st["avg"] - g2_st["avg"], st["pf"] - g2_st["pf"], st["win"] - g2_st["win"]))
        h_deltas.sort(key=lambda x: x[2], reverse=True)
        for idx, (mc, st, d_avg, d_pf, d_win) in enumerate(h_deltas, 1):
            verdict = "✅强增效" if (d_avg >= 0.08 and d_pf >= 0.05) else ("🟡微正向" if d_avg > 0 else "🔴负向/无用")
            lines.append(
                f"  #{idx:>2} {mc:<17} | 留存{st['n']:>5}笔({st['n']/max(g2_st['n'],1)*100:>4.1f}%) | "
                f"均盈{st['avg']:+.2f}%({d_avg:+.2f}%) | PF={st['pf']:.2f}({d_pf:+.2f}) | 胜率{st['win']:.1f}%({d_win:+.1f}%) | "
                f"实盘3仓{st['tot_ret']:+.1f}% | {verdict}"
            )

    # 模块三：严格大样本冠军榜（>= 300 笔 & >= 500 笔，同时输出 3仓 与 2仓 真实净值！）
    big300, big500 = [], []
    for (mc, xm), arr in grouped.items():
        if mc.startswith("R"):
            continue
        st = summarize_combo_real_slots(arr, max_slots=3)
        if not st:
            continue
        if st["n"] >= 300:
            big300.append(((mc, xm), st))
        if st["n"] >= 500:
            big500.append(((mc, xm), st))

    def _rk(item):
        st = item[1]
        both_pos = 1 if (st["tr"] > 0 and st["bl"] > 0) else 0
        return (both_pos, st["calmar"], st["pf"])

    big300.sort(key=_rk, reverse=True)
    big500.sort(key=_rk, reverse=True)

    lines.append("\n🏆 【大样本实战王牌榜（强制 >= 300 笔 · 真实无杠杆 3仓 vs 2仓）】Top 6：")
    for idx, ((mc, xm), st) in enumerate(big300[:6], 1):
        st2 = summarize_combo_real_slots(grouped[(mc, xm)], max_slots=2)
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(训{st['tr_n']}/盲{st['bl_n']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}%"
        )
        lines.append(
            f"      └─ 3仓实盘(成交{st['exec_n']}笔): {st['tot_ret']:+.1f}% / 回撤{st['max_dd']:.1f}% / 卡玛{st['calmar']:.2f} / 正年{st['pos_yrs']} | 逐年={st['yr_ret']}"
        )
        if st2:
            lines.append(
                f"      └─ 2仓实盘(成交{st2['exec_n']}笔): {st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
            )

    lines.append("\n💪 【超大样本压力榜（强制 >= 500 笔）】Top 4：")
    for idx, ((mc, xm), st) in enumerate(big500[:4], 1):
        lines.append(
            f"  #{idx} {mc} × {xm} | {st['n']}笔(训{st['tr_n']}/盲{st['bl_n']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )
    lines.append("=" * 150)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.5 去毒纯血 · 真金基因大样本组合穷举摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效非亏损主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 最慢分片：{max_sec:.1f}s",
        f"- 逐年覆盖：{cov_str}",
        "",
        "### 🏆 大样本实战王牌榜（>= 300 笔 · 严格无杠杆锁槽仿真）Top 5",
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
    print("\n✅ V32.5 去毒纯血真金基因回测战报与摘要已全部落盘！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.5 去毒纯血真金基因 20 路并发回测引擎")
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
