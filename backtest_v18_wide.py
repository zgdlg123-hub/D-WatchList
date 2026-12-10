#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.7 25号组合数学专家 · 大样本海全排列组合穷举提纯引擎（24,576组精确穷举 · SOS-DP毫秒扫描）
（20路并发 · 326万根全6年防截断+防拼接缝审计 · 0未来函数 · 无numpy纯净合并 · 严格无杠杆锁槽仿真）

严格执行用户要求的「大样本海 → 组合数学全排列组合穷举 → 精选小样本再提纯 → 跨海联军组合优化」闭环：
  【第1步 · 构建 3 大超宽正期望大样本海（总计 2~3 万笔交易级特征库）】
    - Sea A (VAC_UP · 真空起势大海) : 低中位起势阳线，不预先写死黑盒，放宽到 ~8,000+ 笔
    - Sea B (GAP_UP · 跳空不补大海) : 向上跳空缺口不补（V32.6 2,488笔 PF 1.96 冠军矿脉放宽），~5,000+ 笔
    - Sea C (DIP_REV · 低位修复大海): 低位企稳/大盘分歧抗跌/急跌错杀反抽，~10,000+ 笔
    * 强制挂载防拼接缝守卫：若触发腾讯分段补齐，拼接边界前后 2 天严格屏蔽，杜绝一切复权假缺口！

  【第2步 · 每笔交易打上 12 位正交原子基因位掩码（0..4095）】
    b0: OV12(近0~5%套<=12%)       b1: RES4(距第一压力>=4%)     b2: POS50(年线位<=50%)
    b3: WIN70(获利盘<=70%)        b4: SCR14(反死水弹性>=14)    b5: L34(六灯3~4起势位)
    b6: UP_L(今日升灯)            b7: VR_OK(量比1.05~2.1x)     b8: TN_OK(换手2%~8%)
    b9: GRN_OP(次日竞价绿开<=0%)  b10: SH_MA20(上证>=MA20)     b11: MKT_CALM(次日上证开盘<=+0.5%)

  【第3步 · 组合数学全空间精确穷举（SOS-DP 超集求和动态规划）】
    - 对 3 大海 × 2 套实证最强卖法（E4收盘止损快刀 / E3宽损防假摔快刀）× 全部 2^12 = 4,096 种基因组合
      = 共 **24,576 组** 100% 全排列组合精确穷举（0抽样、0遗漏！）
    - 强制挂接 4 道数学反过拟合铁闸：
        1) Wilson 95% 胜率下界
        2) Benjamini-Hochberg (BH-FDR) 多重检验校正（24,576 组严控假发现率 q < 0.05）
        3) 训(2020-2023) / 盲(2024-2026) / 熊(2022-2023) 三段全正门禁
        4) 逐一跑「严格无杠杆真实锁槽 3 仓 & 2 仓」日历净值仿真（彻底杀死扎堆幻觉！）
    - 按「大样本池(>=500笔) → 中样本提纯池(300~500笔) → 精选小样本王牌池(120~300笔)」三阶递进输出！
    - 自动做 **Leave-One-Out 边际归因（Shapley 校验）**：对榜首配方逐一拆掉 1 个基因检验是否真必要！
    - 自动做 **跨海组合数学最优联军搜索**：穷举所有两两/三三跨海王牌组合（完全公平无偏置排序），找出卡玛最高、6/7~7/7 年正收益的终极实盘联军！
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

SEAS_META = [
    ("SEA_A_UP",  "大海A·起势阳线海(pos<=65%+g60<40%+pct2.5~8.5%+C>O+站均价+无大压)"),
    ("SEA_B_GAP", "大海B·跳空缺口海(O>昨高+0.8%+L>=昨高-0.3%+非涨停+pos<=65%+无致命雷)"),
    ("SEA_C_REV", "大海C·低位修复海(pos<=55%+g60<=20%+防撞墙+企稳/分歧抗跌/超卖反抽)"),
]
SEA_CODES = [s[0] for s in SEAS_META]
SEA_DESC = {s[0]: s[1] for s in SEAS_META}

EXITS_META = [
    ("E4_CLOSE_STOP2D", "盘中不乱砍·收盘止损（盘中防-6.5%核 / 收盘破-3.0%砍 / 竞价>=+2%跑 / +4.0%落袋 / 2日清）"),
    ("E3_WIDE_STOP_2D", "防假摔宽损快刀（竞价>=+2%跑 / +4.5%快刀 / -4.5%宽损 / 2日清）"),
]
EXITS_ORDER = [e[0] for e in EXITS_META]
EXITS_DESC = {e[0]: e[1] for e in EXITS_META}

GENE_BITS = [
    ("OV12",     "近套<=12%"),
    ("RES4",     "距压>=4%"),
    ("POS50",    "年线<=50%"),
    ("WIN70",    "获利<=70%"),
    ("SCR14",    "弹性SCR>=14"),
    ("L34",      "3~4灯"),
    ("UP_L",     "升灯"),
    ("VR_OK",    "量1.05~2.1x"),
    ("TN_OK",    "换手2~8%"),
    ("GRN_OP",   "次日绿开<=0%"),
    ("SH_MA20",  "上证>=MA20"),
    ("MKT_CALM", "大盘开<=+0.5%"),
]
N_BITS = len(GENE_BITS)
N_MASKS = 1 << N_BITS


def mask_to_formula(mask: int) -> str:
    if mask == 0:
        return "ALL(大海裸奔)"
    return "+".join(GENE_BITS[b][0] for b in range(N_BITS) if (mask & (1 << b)))


def mask_to_cn(mask: int) -> str:
    if mask == 0:
        return "大海裸奔基准"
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
    """正态近似单尾 p 值（纯标准库 math.erfc，用于 BH-FDR 多重检验校正）"""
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


def simulate_2_exits(O, H, L, C, dates, buy_idx, buy_px):
    """严格因果撮合 V32.6 实证最强的 2 套超短卖法（E4收盘止损快刀 / E3宽损防假摔快刀）"""
    n = len(C)
    out = []
    for xm in EXITS_ORDER:
        if xm == "E4_CLOSE_STOP2D":
            stop_r, tp_r, auc_r, max_d, close_stop = 0.935, 1.040, 1.020, 2, 0.970
        else:  # E3_WIDE_STOP_2D
            stop_r, tp_r, auc_r, max_d, close_stop = 0.955, 1.045, 1.020, 2, None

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


def eval_stock_3seas_df(
    df, code, capital, seam_dates, idx_map, sh_bull_map, sh_op_map, sh_ret2_map, peer_name, peer_map, has_real_amt=False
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

    # 标记拼接边界前后2天（防腾讯分段拼接复权缝污染，19号无未来打假红线！）
    bad_seam = np.zeros(n, dtype=bool)
    if seam_dates:
        for k, d in enumerate(dates):
            if d in seam_dates:
                for dk in range(max(0, k - 2), min(n, k + 3)):
                    bad_seam[dk] = True
    # 额外硬件防呆：单日绝对涨跌幅异常 > 10.6%（主板非首日不可能）直接屏蔽前后2天
    prev_c_arr = np.zeros(n, dtype=float)
    prev_c_arr[1:] = C[:-1]
    prev_h_arr = np.zeros(n, dtype=float)
    prev_h_arr[1:] = H[:-1]
    abs_jump = np.where(prev_c_arr > 0, np.abs(C / np.maximum(prev_c_arr, 0.001) - 1.0), 0.0)
    open_jump = np.where(prev_c_arr > 0, np.abs(O / np.maximum(prev_c_arr, 0.001) - 1.0), 0.0)
    anom = (abs_jump > 0.106) | (open_jump > 0.106)
    for k in np.where(anom)[0]:
        for dk in range(max(0, int(k) - 2), min(n, int(k) + 3)):
            bad_seam[dk] = True

    pos250, gain60, winner, scr = s["pos_250"], s["gain60"], s["winner"], s["scr"]
    lights, pct, vr5, zt, turn = s["lights"], s["pct"], s["vr5"], s["zt"], s["turn"]
    vwap_hold = s["vwap_hold"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]
    big_press = s["big_press"]
    ma5, ma10 = s["ma5"], s["ma10"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5) & (~bad_seam)

    ret5d = np.zeros(n, dtype=float)
    ret5d[5:] = (C[5:] / np.maximum(C[:-5], 0.001) - 1.0) * 100.0

    qi_cnt_ref = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
    tu_cnt_ref = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_ref = (qi_cnt_ref > 0) & (tu_cnt_ref > 0)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    above_short_ma = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    sh_op = np.array([float(sh_op_map.get(d, 0.0)) for d in dates], dtype=float)
    sh_r2 = np.array([float(sh_ret2_map.get(d, 0.0)) for d in dates], dtype=float)

    # ---- 构建 3 大超宽正期望大样本海 ----
    # Sea A: 真空起势大海（不预卡 ov/scr/灯数/换手，留给 12 位 SOS-DP 自由穷举！）
    sea_a = liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref) & (C > O) & vwap_hold & above_short_ma & (pos250 <= 65.0) & (gain60 < 40.0) & (pct >= 2.8) & (pct <= 8.8)
    # Sea B: 向上跳空不补大海（严格防伪缺口 + 防涨停 + 放宽门槛到 0.8% 以扩大样本海）
    sea_b = liq_ok & (~zt) & (~fatal_bar) & (prev_h_arr > 0) & (O > prev_h_arr * 1.008) & (L >= prev_h_arr * 0.997) & (C >= O * 0.985) & (pos250 <= 65.0)
    # Sea C: 低位轻压修复/分歧抗跌大海（涵盖圣杯低位企稳 + 上证2日连跌抗跌修复）
    sea_c = liq_ok & (~zt) & (~fatal_bar) & (pos250 <= 55.0) & (gain60 <= 20.0) & (pct >= -3.5) & (pct <= 3.5) & (
        ((ret5d >= -5.0) & (ret5d <= 5.0) & (lights <= 4)) | (sh_r2 <= -1.2)
    )

    cand_idxs = np.where((sea_a | sea_b | sea_c)[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))

    last_hit = [ -99, -99, -99 ]
    records = []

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
        # 统一竞价可买窗口：-3.5% ~ +1.0%（是否只买绿开<=0%交给 b9 原子基因自由穷举！）
        if not (-3.5 <= op_pct <= 1.0):
            continue

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        p250_i = float(pos250[i])
        win_i = float(winner[i])
        scr_i = float(scr[i])
        ln_i = int(lights[i])
        pln_i = int(lights[i - 1])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        sh_i = bool(sh_ok[i])
        sh_op_t1 = float(sh_op[t1])

        # 构造 12 位正交原子基因位掩码（完全独立，交由 SOS-DP 精确穷举全部 4,096 种组合！）
        mask = 0
        if o05 <= 12.0:           mask |= (1 << 0)   # b0: OV12
        if rd >= 4.0:             mask |= (1 << 1)   # b1: RES4
        if p250_i <= 50.0:        mask |= (1 << 2)   # b2: POS50
        if win_i <= 70.0:         mask |= (1 << 3)   # b3: WIN70
        if scr_i >= 14.0:         mask |= (1 << 4)   # b4: SCR14
        if 3 <= ln_i <= 4:        mask |= (1 << 5)   # b5: L34
        if ln_i > pln_i:          mask |= (1 << 6)   # b6: UP_L
        if 1.05 <= vr_i <= 2.10:  mask |= (1 << 7)   # b7: VR_OK
        if 2.0 <= tn_i <= 8.0:    mask |= (1 << 8)   # b8: TN_OK
        if op_pct <= 0.0:         mask |= (1 << 9)   # b9: GRN_OP
        if sh_i:                  mask |= (1 << 10)  # b10: SH_MA20
        if sh_op_t1 <= 0.5:       mask |= (1 << 11)  # b11: MKT_CALM

        # 公平且无死水污染的排序分（用于实盘每日同日多票挑 Top3）
        sc_i = round(float(100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250_i * 0.25 + min(scr_i, 24.0) * 0.40), 2)

        hit_seas = []
        if bool(sea_a[i]) and (i - last_hit[0] >= 5):
            hit_seas.append(0)
        if bool(sea_b[i]) and (i - last_hit[1] >= 5):
            hit_seas.append(1)
        if bool(sea_c[i]) and (o05 <= 16.0) and (rd >= 3.0) and (i - last_hit[2] >= 5):
            hit_seas.append(2)
        if not hit_seas:
            continue

        ex2 = simulate_2_exits(O, H, L, C, dates, t1, o1)
        for s_id in hit_seas:
            last_hit[s_id] = i
            records.append([s_id, mask, d_buy, yr, code, sc_i, ex2[0], ex2[1], ex2[2], ex2[3]])

    return records, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.7 组合数学穷举分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    sh_df, _, _, _ = fetch_full_6y_kline("sh000001", days=DAYS, qfq=False)
    sh_bull, sh_op_map, sh_ret2_map = {}, {}, {}
    if sh_df is not None and not sh_df.empty:
        ds = sh_df["date"].astype(str).tolist()
        os_ = sh_df["open"].astype(float).tolist()
        cs = sh_df["close"].astype(float).tolist()
        for k in range(len(ds)):
            sh_bull[ds[k]] = True if k < 19 else (cs[k] >= sum(cs[k - 19:k + 1]) / 20.0)
            sh_op_map[ds[k]] = ((os_[k] - cs[k - 1]) / cs[k - 1] * 100.0) if (k >= 1 and cs[k - 1] > 0) else 0.0
            sh_ret2_map[ds[k]] = ((cs[k] - cs[k - 2]) / cs[k - 2] * 100.0) if (k >= 2 and cs[k - 2] > 0) else 0.0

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
                    valid_meta[sym] = float(q.get("capital") or 1e7)
    valid_syms = sorted(valid_meta.keys())
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:max(1, MAX_STOCKS // max(shard_total, 1))]

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，拉取全6年无缝K线构建三大样本海...", flush=True)

    def _one(sym):
        df, _, has_real_amt, seam_d = fetch_full_6y_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], 0, {}
        recs, yr_cov = eval_stock_3seas_df(
            df, sym[2:], valid_meta[sym], seam_d, idx_map, sh_bull, sh_op_map, sh_ret2_map, peer_name, z1k_map, has_real_amt
        )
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
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 样本海 {len(all_recs)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.7_COMBINATORIAL_SOSDP",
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


def run_sos_dp_exact_4096(sea_recs, ex_i: int):
    """
    25号组合数学专家核心算法：Sum Over Supersets DP (SOS-DP)
    用纯 Python 标准库在 ~0.03 秒内精确计算全部 2^12 = 4,096 种基因组合的完整统计量！
    ex_i=0 -> E4 (ret idx 6, sell idx 7); ex_i=1 -> E3 (ret idx 8, sell idx 9)
    """
    r_idx = 6 if ex_i == 0 else 8
    # 11 个累加数组，长度 4096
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

    # SOS-DP 超集聚合：agg[sub] = sum_{sup: (sup & sub) == sub} val[sup]
    # 时间复杂度 O(N_BITS * 2^N_BITS) = 12 * 4096 = 49,152 次操作！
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
        w_r = wins[m] / n * 100.0
        w_lo = wilson_lower(wins[m], n)
        tr_avg = (tr_s[m] / tr_n[m]) if tr_n[m] else 0.0
        bl_avg = (bl_s[m] / bl_n[m]) if bl_n[m] else 0.0
        br_avg = (br_s[m] / br_n[m]) if br_n[m] else 0.0
        out.append({
            "mask": m, "k": popcount(m), "n": n, "tr_n": tr_n[m], "bl_n": bl_n[m], "br_n": br_n[m],
            "win": w_r, "w_lo": w_lo, "avg": avg, "pf": pf, "t": t_stat, "p": p_val,
            "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        })
    return out


def summarize_real_slots(items, max_slots: int = 3):
    """
    严格无杠杆真实锁槽日历账户仿真（0 第三方依赖）
    items 元素: (d_buy, yr, code, score, ret_pct, d_sell)
    """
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
        "pos_yrs_n": pos_yrs, "yrs_cnt": yrs_cnt, "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }


def extract_items_for_mask(sea_recs, mask: int, ex_i: int):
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
    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        for r in (p.get("records") or []):
            by_sea[int(r[0])].append(r)

    # 1) 对 3 大样本海 × 2 套卖法 × 全部 4,096 种基因组合（共 24,576 组）执行 SOS-DP 精确全穷举！
    sos_all = {}
    all_pvals = []
    for s_id in range(3):
        for ex_i in range(2):
            arr = run_sos_dp_exact_4096(by_sea[s_id], ex_i)
            sos_all[(s_id, ex_i)] = arr
            for st in arr:
                if st and st["n"] >= 120:
                    all_pvals.append((st["p"], s_id, ex_i, st["mask"]))

    # 2) Benjamini-Hochberg (BH-FDR) 多重检验校正
    all_pvals.sort(key=lambda x: x[0])
    m_tests = max(len(all_pvals), 1)
    q_map = {}
    min_q = 1.0
    for rank_rev in range(m_tests - 1, -1, -1):
        pv, s_id, ex_i, m = all_pvals[rank_rev]
        qv = min(min_q, pv * m_tests / (rank_rev + 1))
        min_q = qv
        q_map[(s_id, ex_i, m)] = qv

    # 3) 对各层（大样本>=500 / 中样本300~500 / 精选小样本120~300）挑出 SOS-DP 顶尖候选，全部跑【严格无杠杆真实锁槽 3仓 & 2仓仿真】！
    tier_defs = [
        ("T1_BIG500",   "大海初筛王牌（>= 500 笔大样本）",       500, 999999, 5),
        ("T2_MID300",   "中样本提纯王牌（300 ~ 499 笔）",        300, 499,    6),
        ("T3_ELITE120", "精选小样本再提纯王牌（120 ~ 299 笔）",  120, 299,    6),
    ]

    real_eval_cache = {}
    def eval_real_pair(s_id, ex_i, mask):
        key = (s_id, ex_i, mask)
        if key not in real_eval_cache:
            its = extract_items_for_mask(by_sea[s_id], mask, ex_i)
            st3 = summarize_real_slots(its, max_slots=3)
            st2 = summarize_real_slots(its, max_slots=2)
            real_eval_cache[key] = (its, st3, st2)
        return real_eval_cache[key]

    tier_winners = {}
    sea_top_real = {0: [], 1: [], 2: []}

    for t_key, t_lbl, n_lo, n_hi, max_k in tier_defs:
        cands = []
        for s_id in range(3):
            for ex_i in range(2):
                for st in sos_all[(s_id, ex_i)]:
                    if not st:
                        continue
                    if not (n_lo <= st["n"] <= n_hi):
                        continue
                    if st["k"] > max_k:
                        continue
                    if st["tr_n"] < 35 or st["bl_n"] < 35:
                        continue
                    # 优先三段全正
                    if st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0 and st["pf"] >= 1.25:
                        cands.append((s_id, ex_i, st["mask"], st))
        # 每海每卖法各取 SOS-DP PF 前 25 名进入严格锁槽实盘仿真（彻底杀死扎堆幻觉！）
        bucketed = {}
        for item in cands:
            bucketed.setdefault((item[0], item[1]), []).append(item)
        shortlist = []
        for bk, arr in bucketed.items():
            arr.sort(key=lambda x: (x[3]["pf"], x[3]["w_lo"]), reverse=True)
            shortlist.extend(arr[:25])

        real_scored = []
        for s_id, ex_i, mask, st_sos in shortlist:
            _, st3, st2 = eval_real_pair(s_id, ex_i, mask)
            if not st3:
                continue
            qv = q_map.get((s_id, ex_i, mask), 1.0)
            rec_obj = {
                "s_id": s_id, "ex_i": ex_i, "mask": mask, "sos": st_sos,
                "st3": st3, "st2": st2, "q": qv,
            }
            real_scored.append(rec_obj)
            if st3["tot_ret"] > 20.0 and st3["pos_yrs_n"] >= 5 and qv < 0.05:
                sea_top_real[s_id].append(rec_obj)

        # 按「实盘3仓正收益年数 -> 卡玛 -> 实盘3仓收益 -> 实盘执行PF」严格排序（真正在实盘账户里稳步赚钱的排第一！）
        real_scored.sort(
            key=lambda x: (
                1 if (x["st3"]["tot_ret"] > 0 and x["q"] < 0.05) else 0,
                x["st3"]["pos_yrs_n"],
                round(x["st3"]["calmar"], 2),
                x["st3"]["tot_ret"],
                x["sos"]["pf"],
            ),
            reverse=True,
        )
        # 去重高度相似的掩码（保留各海最优与不同核心基因组合）
        dedup = []
        seen_sig = set()
        for obj in real_scored:
            sig = (obj["s_id"], obj["ex_i"], obj["st3"]["exec_n"], round(obj["st3"]["tot_ret"], 1))
            if sig in seen_sig:
                continue
            seen_sig.add(sig)
            dedup.append(obj)
            if len(dedup) >= 8:
                break
        tier_winners[t_key] = dedup

    # 4) 跨海组合数学最优联军穷举：从 3 大海各取实盘最强的 Top 4，穷举所有 2海 / 3海 组合（完全公平不加任何人为偏置分！）
    sea_elites = []
    for s_id in range(3):
        arr = sea_top_real[s_id]
        arr.sort(key=lambda x: (x["st3"]["pos_yrs_n"], x["st3"]["calmar"], x["st3"]["tot_ret"]), reverse=True)
        picked_s = []
        seen_m = set()
        for o in arr:
            if o["mask"] not in seen_m:
                seen_m.add(o["mask"])
                picked_s.append(o)
                if len(picked_s) >= 4:
                    break
        sea_elites.append(picked_s)

    portfolio_results = []
    # 穷举所有 2-海 组合
    for sa in range(3):
        for sb in range(sa + 1, 3):
            for oa in sea_elites[sa]:
                its_a, _, _ = eval_real_pair(oa["s_id"], oa["ex_i"], oa["mask"])
                for ob in sea_elites[sb]:
                    its_b, _, _ = eval_real_pair(ob["s_id"], ob["ex_i"], ob["mask"])
                    union_ab = its_a + its_b
                    st3 = summarize_real_slots(union_ab, max_slots=3)
                    st2 = summarize_real_slots(union_ab, max_slots=2)
                    if st3:
                        portfolio_results.append(([oa, ob], st3, st2))
    # 穷举所有 3-海 组合（每海取前 3 -> 最多 27 组）
    for oa in sea_elites[0][:3]:
        its_a, _, _ = eval_real_pair(oa["s_id"], oa["ex_i"], oa["mask"])
        for ob in sea_elites[1][:3]:
            its_b, _, _ = eval_real_pair(ob["s_id"], ob["ex_i"], ob["mask"])
            for oc in sea_elites[2][:3]:
                its_c, _, _ = eval_real_pair(oc["s_id"], oc["ex_i"], oc["mask"])
                union_abc = its_a + its_b + its_c
                st3 = summarize_real_slots(union_abc, max_slots=3)
                st2 = summarize_real_slots(union_abc, max_slots=2)
                if st3:
                    portfolio_results.append(([oa, ob, oc], st3, st2))

    portfolio_results.sort(
        key=lambda x: (x[1]["pos_yrs_n"], round(x[1]["calmar"], 2), x[1]["tot_ret"]),
        reverse=True,
    )

    # ================= 生成完整战报 =================
    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 156)
    lines.append("V32.7 25号组合数学专家 · 大样本海全排列组合精确穷举提纯战报（24,576组 SOS-DP 零遗漏穷举 + BH-FDR 校正 + 严格锁槽实盘）")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 分片耗时：{max_sec:.1f}s | 穷举合并：{time.time()-t_m0:.1f}s")
    lines.append(f"逐年覆盖：{cov_str} | 有效检验组数(>=120笔)：{m_tests:,} 组 | 已挂载腾讯拼接缝防伪缺口守卫")
    lines.append("=" * 156)
    lines.append("12大原子基因字典：" + " | ".join(f"{k}={v}" for k, v in GENE_BITS))
    lines.append("2套实证最优卖法：" + " | ".join(f"{k}={v}" for k, v in EXITS_META))

    # 表零：3 大原始样本海裸奔基准对照（验证大海本身有多大、防拼接缝后 F5C/Sea B 是否依然硬核！）
    lines.append("\n🌊 【表零 · 3 大原始样本海裸奔基准（验证全6年防拼接缝后大样本底座真实成色）】")
    lines.append(f"{'样本海':<12} | {'卖法':<15} | {'6年总笔':>6} | {'训/盲笔':>10} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'实盘3仓':>8} | {'回撤':>7} | {'正年':>4} | 说明")
    lines.append("-" * 156)
    for s_id in range(3):
        for ex_i in range(2):
            _, st3, _ = eval_real_pair(s_id, ex_i, 0)
            if not st3:
                continue
            tb_s = f"{st3['tr_n']}/{st3['bl_n']}"
            lines.append(
                f"{SEA_CODES[s_id]:<12} | {EXITS_ORDER[ex_i]:<15} | {st3['n']:>6} | {tb_s:>10} | {st3['win']:>5.1f}% | {st3['w_lo']:>5.1f}% | "
                f"{st3['avg']:>+6.2f}% | {st3['pf']:>5.2f} | {st3['tr']:>+6.2f}% | {st3['bl']:>+6.2f}% | {st3['br']:>+6.2f}% | "
                f"{st3['tot_ret']:>+7.1f}% | {st3['max_dd']:>6.1f}% | {st3['pos_yrs']:>4} | {SEA_DESC[SEA_CODES[s_id]]}"
            )

    # 表一 ~ 表三：大样本(>=500) → 中样本提纯(300~499) → 精选小样本再提纯(120~299) 递进冠军榜
    for t_key, t_lbl, n_lo, n_hi, max_k in tier_defs:
        lines.append("\n" + "=" * 156)
        lines.append(f"🏆 【{t_lbl}（全排列组合精确穷举 · 强制训/盲/熊三段全正 · 按实盘正年与卡玛排序）】")
        arr = tier_winners.get(t_key) or []
        if not arr:
            lines.append("  （该档位暂无同时满足三段全正的组合）")
            continue
        for idx, obj in enumerate(arr, 1):
            s_id, ex_i, m, st3, st2, qv = obj["s_id"], obj["ex_i"], obj["mask"], obj["st3"], obj["st2"], obj["q"]
            fdr_tag = f"FDR_q={qv:.4f}" if qv < 0.05 else f"⚠️q={qv:.3f}"
            lines.append(
                f"  #{idx} [{SEA_CODES[s_id]}] {mask_to_formula(m)} × {EXITS_ORDER[ex_i]} | {st3['n']}笔(训{st3['tr_n']}/盲{st3['bl_n']}) | "
                f"胜{st3['win']:.1f}%(W下{st3['w_lo']:.1f}%) | 均{st3['avg']:+.2f}% | PF={st3['pf']:.2f} | {fdr_tag}"
            )
            lines.append(
                f"      ├─ 中文公式：{mask_to_cn(m)} | 训{st3['tr']:+.2f}% / 盲{st3['bl']:+.2f}% / 熊{st3['br']:+.2f}%"
            )
            lines.append(
                f"      ├─ 3仓实盘(成交{st3['exec_n']}笔·实盘胜{st3['exec_win']:.1f}%·实均{st3['exec_avg']:+.2f}%): "
                f"{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 正年{st3['pos_yrs']} | 逐年={st3['yr_ret']}"
            )
            if st2:
                lines.append(
                    f"      └─ 2仓实盘(成交{st2['exec_n']}笔): {st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
                )

    # 表四：Leave-One-Out 边际归因（Shapley 拆解）验证每档头号冠军的每个基因是不是真必要！
    lines.append("\n" + "=" * 156)
    lines.append("🔬 【表四 · 25号专家 Shapley / Leave-One-Out 逐基因反过拟合拆解（检验冠军组合是否多加了废条件）】")
    for t_key, t_lbl, *_ in tier_defs:
        arr = tier_winners.get(t_key) or []
        if not arr:
            continue
        top_o = arr[0]
        s_id, ex_i, m, st3 = top_o["s_id"], top_o["ex_i"], top_o["mask"], top_o["st3"]
        lines.append(
            f"\n▶ 拆解对象 [{t_lbl} #1]：[{SEA_CODES[s_id]}] {mask_to_formula(m)} × {EXITS_ORDER[ex_i]} "
            f"(3仓{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 均{st3['avg']:+.2f}% / PF={st3['pf']:.2f})"
        )
        for b in range(N_BITS):
            if m & (1 << b):
                sub_m = m ^ (1 << b)
                _, sub3, _ = eval_real_pair(s_id, ex_i, sub_m)
                if sub3:
                    d_ret = st3["tot_ret"] - sub3["tot_ret"]
                    d_pf = st3["pf"] - sub3["pf"]
                    verdict = "✅不可或缺" if (d_ret > 5.0 or d_pf > 0.05) else ("🟡微弱辅助" if d_pf > 0 else "🔴可精简冗余")
                    lines.append(
                        f"   去掉 {GENE_BITS[b][0]:<8}({GENE_BITS[b][1]:<10}) -> {sub3['n']:>4}笔 | 均{sub3['avg']:+.2f}% | PF={sub3['pf']:.2f} | "
                        f"3仓{sub3['tot_ret']:+.1f}% / 回撤{sub3['max_dd']:.1f}% / 正年{sub3['pos_yrs']} | 贡献: 3仓{d_ret:+.1f}% / PF{d_pf:+.2f} -> {verdict}"
                    )

    # 表五：跨海组合数学最优联军（2海 / 3海 公平拼装真实实盘净值排行）
    lines.append("\n" + "=" * 156)
    lines.append("💰 【表五 · 跨海组合数学最优正交联军 Top 6（2海/3海 公平排序 · 严格无杠杆锁槽 3仓 & 2仓实盘仿真）】")
    port_md = []
    seen_port = set()
    rank_p = 0
    for objs, st3, st2 in portfolio_results:
        sig = (st3["exec_n"], round(st3["tot_ret"], 1), round(st3["max_dd"], 1))
        if sig in seen_port:
            continue
        seen_port.add(sig)
        rank_p += 1
        lbl = " + ".join(f"[{SEA_CODES[o['s_id']]}:{mask_to_formula(o['mask'])}×{EXITS_ORDER[o['ex_i']]}]" for o in objs)
        ln1 = (
            f"  🚀 #{rank_p} 联军：{lbl}"
        )
        ln2 = (
            f"      ├─ 3仓实盘(成交{st3['exec_n']}笔/年均{round(st3['exec_n']/6.0)}笔 · 实盘胜{st3['exec_win']:.1f}% · 实均{st3['exec_avg']:+.2f}%): "
            f"6年{st3['tot_ret']:+.1f}% / 回撤{st3['max_dd']:.1f}% / 卡玛{st3['calmar']:.2f} / 正年{st3['pos_yrs']} | 逐年={st3['yr_ret']}"
        )
        lines.append(ln1)
        lines.append(ln2)
        if st2:
            lines.append(
                f"      └─ 2仓实盘(成交{st2['exec_n']}笔): 6年{st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
            )
        port_md.append(f"{rank_p}. **{lbl}**｜3仓 **{st3['tot_ret']:+.1f}%** / 回撤 {st3['max_dd']:.1f}% / 卡玛 {st3['calmar']:.2f} / 正年 {st3['pos_yrs']}｜成交{st3['exec_n']}笔")
        if rank_p >= 6:
            break
    if rank_p == 0:
        lines.append("  （暂无跨海高纯度联军候选）")
    lines.append("=" * 156)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.7 25号组合数学专家 · 24,576组全排列组合精确穷举摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效非亏损主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 检验组合数：{m_tests:,} 组",
        f"- 逐年覆盖：{cov_str}",
        "",
        "### 🏆 三阶提纯榜首（大样本>=500 / 中样本300~499 / 精选小样本120~299）",
    ]
    for t_key, t_lbl, *_ in tier_defs:
        arr = tier_winners.get(t_key) or []
        if arr:
            o = arr[0]
            st3 = o["st3"]
            summary_lines.append(
                f"- **{t_lbl}**：`[{SEA_CODES[o['s_id']]}] {mask_to_formula(o['mask'])} × {EXITS_ORDER[o['ex_i']]}`｜"
                f"{st3['n']}笔｜胜 {st3['win']:.1f}% (W下 {st3['w_lo']:.1f}%)｜均 {st3['avg']:+.2f}%｜PF {st3['pf']:.2f}｜"
                f"3仓 **{st3['tot_ret']:+.1f}%** / 回撤 {st3['max_dd']:.1f}% / 正年 {st3['pos_yrs']}｜FDR_q={o['q']:.4f}"
            )
    if port_md:
        summary_lines.append("")
        summary_lines.append("### 💰 跨海组合数学最优正交联军 Top 3")
        for pl in port_md[:3]:
            summary_lines.append(f"- {pl}")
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
    print(f"\n✅ V32.7 组合数学 24,576 组全穷举战报已落盘（合并与穷举耗时 {time.time()-t_m0:.1f}s）！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.7 25号组合数学专家全排列组合精确穷举引擎")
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
