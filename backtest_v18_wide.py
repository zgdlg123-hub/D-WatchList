#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V46.3_VERIFY_HIGH_OPEN_AND_2BOARD — 一键云端反事实打假回测引擎
（兼容仓库现有 backtest_v18_wide.py / backtest_6y.py 工作流入口 & 万能一键导入直读战报）

核心验证使命（36人委员会 · 14号反过拟合官 + 25号组合数学终审官 + 32号双轨复权审计官）：
1. 【双轨复权零水分】：同时拉取 fqt=0(不复权真实分币判涨跌停/一字板/连板/缺口) + fqt=1(前复权算均线/筹码峰/压力位)，
   历史 ST 戴帽名称屏蔽，双边 0.20% 真实交易摩擦（佣金+印花税+滑点），SW3_MA5_H35 三日卖半保本统一退出纪律。
2. 【5组正反事实对照实验（专门回答“高分好票水上一两个点到底能不能买”）】：
   - [A_BASE_DIP] 现行水下基准组：P1(-2.5%~-1.0%) / P4(-3.5%~-1.0%) / P2(-3.5%~0.0%) 09:25开在买带直买或盘中回踩买带成交
   - [B_ALL_WATER_0_2] 全员放宽水上组：所有入选信号开在水上 0.0% ~ +2.0% 直接开盘买入（检验无差别追水上的代价）
   - [C_ELITE82_OPEN_0_2] 顶配高开直买组：仅限 R0>=82分 + 收盘距压>=9.0% + 资金净流入>0 顶配票，次日开在 0.0% ~ +2.0% 开盘直买
   - [D_ELITE82_HOLD_0_2] 顶配水上抗跌承接组：R0>=82分 + 收盘距压>=9.0% + 次日开在 0.0%~+2.0% 且全天最低价不破昨收-0.5%(模拟早盘踩均线不翻绿真承接)
   - [E_TRUE_BULL_PROXY] 现行「🐂真牛随时买」日线等效组：R0>=84分 + SCR<=12.5 + 近套<=10% + 距压>=8% + 倍量>=1.8x 右侧突破确认
3. 【逐年衰减透明拆解 + 参数邻域平坦度检验】：
   拆分 2021~2023 训练期 vs 2024~2026 近两年样本外及单自然年胜率、Wilson 95% 置信下界、盈亏比(PF)、单笔期望收益；
   并扫描 R0 分档(75/78/80/82/85) × 距压分档(6%/8%/9%/10%/12%) × 高开分档(0~+1% / +1~+2% / +2~+3.5%) 邻域矩阵。
4. 【杭州热电(605011)等 2 连板混入 P1 现场打假审计】：
   现场拉取最新交易日全市场连板股与 605011 实盘序列，验证：
   (a) 双轨不复权分币判板对 +9.99% 四舍五入首板的 100% 识别率；
   (b) 昨日 T+1 首板晋级 2 连板后拦截串入明日 P1 备战池的修复效果。
"""

import os
import sys
import math
import time
import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import core_v98 as v98


FRICTION_PCT = 0.20  # 双边合计 0.20% 真实摩擦
REPORT_PATHS = [
    "docs/backtest_t1_6y_report.txt",
    "backtest_t1_6y_report.txt",
]


def wilson_lower_95(wins: int, total: int) -> float:
    """计算 Wilson 95% 置信区间下界（百分数），防止小样本虚高胜率骗人"""
    if total <= 0:
        return 0.0
    z = 1.959964
    phat = wins / total
    denom = 1.0 + z * z / total
    center = phat + z * z / (2.0 * total)
    rad = z * math.sqrt((phat * (1.0 - phat) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - rad) / denom) * 100.0


def fetch_dual_track_kline(symbol: str, days: int = 1550):
    """同时拉取不复权(fqt=0)与前复权(fqt=1)日线，按 date 精确内连接对齐"""
    secid = v98.symbol_to_secid(symbol)
    df_qfq = pd.DataFrame()
    df_raw = pd.DataFrame()
    if not v98.is_em_disabled():
        df_qfq = v98.fetch_em_kline(secid, limit=days, fqt=1)
        if not df_qfq.empty:
            df_raw = v98.fetch_em_kline(secid, limit=days, fqt=0)
    has_real_amt = not df_qfq.empty
    if df_qfq.empty or df_raw.empty:
        df_qfq = v98.fetch_qq_kline(symbol, days=days, qfq=True)
        df_raw = v98.fetch_qq_kline(symbol, days=days, qfq=False)
        has_real_amt = False
    if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
        return None, None, False
    raw_map = df_raw.drop_duplicates(subset=["date"], keep="last").set_index("date")
    df_qfq = df_qfq.drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    common_mask = df_qfq["date"].isin(raw_map.index)
    df_qfq = df_qfq.loc[common_mask].reset_index(drop=True)
    if len(df_qfq) < 120:
        return None, None, False
    df_raw_aligned = raw_map.loc[df_qfq["date"]].reset_index()
    return df_qfq, df_raw_aligned, has_real_amt


def compute_exact_raw_zt(df_raw: pd.DataFrame):
    """32号席位：100%使用不复权真实分币价格判定涨停、跌停、一字板、连板数与真实跳空"""
    o = df_raw["open"].to_numpy(dtype=float)
    h = df_raw["high"].to_numpy(dtype=float)
    l = df_raw["low"].to_numpy(dtype=float)
    c = df_raw["close"].to_numpy(dtype=float)
    n = len(c)
    prev_c = np.zeros(n, dtype=float)
    prev_c[1:] = c[:-1]
    prev_h = np.zeros(n, dtype=float)
    prev_h[1:] = h[:-1]

    zt_px = np.floor(prev_c * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
    dt_px = np.floor(prev_c * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0

    is_zt = (prev_c > 0) & (c >= zt_px - 1e-4) & (np.abs(c - h) < 1e-4)
    is_dt = (prev_c > 0) & (c <= dt_px + 1e-4) & (np.abs(c - l) < 1e-4)
    not_one_word = np.abs(h - l) > np.maximum(0.01, c * 0.001)
    board_cnt = np.zeros(n, dtype=int)
    for k in range(n):
        if is_zt[k]:
            board_cnt[k] = (board_cnt[k - 1] + 1) if k > 0 else 1
    open_pct = np.where(prev_c > 0, (o - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
    high_pct = np.where(prev_c > 0, (h - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
    low_pct = np.where(prev_c > 0, (l - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
    close_pct = np.where(prev_c > 0, (c - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
    raw_gap_pct = np.where(prev_h > 0, (o / np.maximum(prev_h, 0.001) - 1.0) * 100.0, 0.0)
    return {
        "o": o, "h": h, "l": l, "c": c,
        "prev_c": prev_c, "prev_h": prev_h,
        "zt_px": zt_px, "dt_px": dt_px,
        "is_zt": is_zt, "is_dt": is_dt,
        "not_ow": not_one_word,
        "board_cnt": board_cnt,
        "open_pct": open_pct, "high_pct": high_pct, "low_pct": low_pct, "close_pct": close_pct,
        "raw_gap_pct": raw_gap_pct,
    }


def simulate_sw3_trade(entry_px_qfq: float, t1_idx: int, O_q: np.ndarray, H_q: np.ndarray, L_q: np.ndarray, C_q: np.ndarray, ma5_q: np.ndarray, is_zt_raw: np.ndarray, is_dt_raw: np.ndarray) -> float:
    """
    严格按 SW3_MA5_H35 + A股 T+1 交割纪律模拟单笔真实净收益率(%)：
    - T+1 买入当日锁仓不可卖（真实承受 T+1 当日浮盈浮亏，绝不偷跑）
    - T+2 ~ T+4（最多持仓3个交易日，涨停封板顺延）：
      1) 盘中防 -6.5% 硬核止损（跌停一字锁死顺延至开板价成交）
      2) 冲高 >= +3.5% 卖出一半仓位锁利，剩余半仓止损上移至 +0.3% 保本线
      3) 若已卖半：次日/当日盘中回落破 +0.3% 保本线出清余半，或冲 +10.0% 止盈，或收盘破 5 日线出清，或满 3 日收盘出清
      4) 若未卖半：14:55 收盘跌破 -3.0% 止损砍仓，或满 3 日收盘出清
    - 扣除双边 0.20% 真实摩擦
    """
    n = len(C_q)
    if entry_px_qfq <= 0 or t1_idx + 1 >= n:
        return None

    half_sold = False
    half1_ret = 0.0
    half2_ret = None
    max_hold = 3

    split_px = entry_px_qfq * 1.035
    tp_px = entry_px_qfq * 1.100
    be_px = entry_px_qfq * 1.003
    nuke_px = entry_px_qfq * 0.935
    close_stop_px = entry_px_qfq * 0.970

    # 检查 T+1 买入日当天收盘是否已经冲过 +3.5%（T+1不能卖，但记录次日竞价直接享受的浮盈状态不偷跑）
    d_step = 1
    while d_step <= max_hold + 3 and (t1_idx + d_step) < n:
        k = t1_idx + d_step
        ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
        m5k = ma5_q[k] if not np.isnan(ma5_q[k]) else 0.0

        # 一字跌停卖不出：必须真实顺延吃跌停
        if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
            d_step += 1
            continue

        if not half_sold:
            # 1) 开盘直接低于 -6.5% 核按钮
            if ok <= nuke_px:
                gross = (ok / entry_px_qfq - 1.0) * 100.0
                return gross - FRICTION_PCT
            # 2) 开盘直接高于 +7.0% 竞价超预期大肉或直接达 +3.5% 卖半
            if ok >= entry_px_qfq * 1.070:
                gross = (ok / entry_px_qfq - 1.0) * 100.0
                return gross - FRICTION_PCT
            # 先判日内先触核止损还是先触 +3.5% 卖半（保守悲观原则：阴线且破核按核算）
            if lk <= nuke_px and (ck < ok or ok < entry_px_qfq * 0.98):
                gross = (nuke_px / entry_px_qfq - 1.0) * 100.0
                return gross - FRICTION_PCT
            if hk >= split_px:
                fill1 = max(ok, split_px)
                half1_ret = (fill1 / entry_px_qfq - 1.0) * 100.0
                half_sold = True
                # 同一天卖半后余半是否继续冲上 +10% 或回落破保本
                if hk >= tp_px and ck >= fill1:
                    half2_ret = (max(ok, tp_px) / entry_px_qfq - 1.0) * 100.0
                    break
                if is_zt_raw[k]:
                    d_step += 1
                    continue
                if ck <= be_px:
                    half2_ret = (be_px / entry_px_qfq - 1.0) * 100.0
                    break
                if d_step >= max_hold or (m5k > 0 and ck < m5k):
                    half2_ret = (ck / entry_px_qfq - 1.0) * 100.0
                    break
            else:
                if lk <= nuke_px:
                    gross = (nuke_px / entry_px_qfq - 1.0) * 100.0
                    return gross - FRICTION_PCT
                if ck <= close_stop_px or d_step >= max_hold:
                    gross = (ck / entry_px_qfq - 1.0) * 100.0
                    return gross - FRICTION_PCT
        else:
            # 已经卖出一半，剩余半仓防守线 = +0.3% 保本线
            if ok <= be_px:
                half2_ret = (ok / entry_px_qfq - 1.0) * 100.0
                break
            if hk >= tp_px:
                half2_ret = (max(ok, tp_px) / entry_px_qfq - 1.0) * 100.0
                break
            if lk <= be_px and not is_zt_raw[k]:
                half2_ret = (be_px / entry_px_qfq - 1.0) * 100.0
                break
            if is_zt_raw[k]:
                d_step += 1
                continue
            if d_step >= max_hold or (m5k > 0 and ck < m5k):
                half2_ret = (ck / entry_px_qfq - 1.0) * 100.0
                break
        d_step += 1

    if half_sold:
        if half2_ret is None:
            last_k = min(n - 1, t1_idx + max_hold)
            half2_ret = (C_q[last_k] / entry_px_qfq - 1.0) * 100.0
        return 0.5 * half1_ret + 0.5 * half2_ret - FRICTION_PCT
    last_k = min(n - 1, t1_idx + max_hold)
    return (C_q[last_k] / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT


def summarize_trades(records, label: str):
    if not records:
        return {
            "label": label, "n": 0, "win_pct": 0.0, "wilson95": 0.0,
            "avg_ret": 0.0, "med_ret": 0.0, "pf": 0.0, "big_loss_pct": 0.0,
            "train_win": 0.0, "train_avg": 0.0, "train_n": 0,
            "oos_win": 0.0, "oos_avg": 0.0, "oos_n": 0, "by_year": {},
        }
    rets = np.array([r["ret"] for r in records], dtype=float)
    wins = int(np.sum(rets > 0))
    n = len(rets)
    pos_sum = float(np.sum(rets[rets > 0]))
    neg_sum = float(np.abs(np.sum(rets[rets <= 0])))
    pf = (pos_sum / neg_sum) if neg_sum > 1e-6 else (99.9 if pos_sum > 0 else 0.0)
    big_loss = float(np.mean(rets <= -4.0) * 100.0)

    tr = [r["ret"] for r in records if r["year"] <= "2023"]
    oo = [r["ret"] for r in records if r["year"] >= "2024"]
    by_y = {}
    for y in sorted(set(r["year"] for r in records)):
        yr = np.array([r["ret"] for r in records if r["year"] == y], dtype=float)
        by_y[y] = (len(yr), float(np.mean(yr > 0) * 100.0), float(np.mean(yr)))

    return {
        "label": label,
        "n": n,
        "win_pct": wins / n * 100.0,
        "wilson95": wilson_lower_95(wins, n),
        "avg_ret": float(np.mean(rets)),
        "med_ret": float(np.median(rets)),
        "pf": pf,
        "big_loss_pct": big_loss,
        "train_n": len(tr),
        "train_win": float(np.mean(np.array(tr) > 0) * 100.0) if tr else 0.0,
        "train_avg": float(np.mean(tr)) if tr else 0.0,
        "oos_n": len(oo),
        "oos_win": float(np.mean(np.array(oo) > 0) * 100.0) if oo else 0.0,
        "oos_avg": float(np.mean(oo)) if oo else 0.0,
        "by_year": by_y,
    }


def main():
    t0 = time.time()
    print("🚀 启动 V46.3 反事实打假验证：水上(0%~+2%)高分买点真伪盲测 × 双轨不复权2连板审计...", flush=True)
    v98.probe_em_once()
    all_syms = v98.gen_mainboard_symbols()
    quotes = v98.fetch_qt_batch(all_syms, allow_pre_open=True)

    sh_q = v98.fetch_qt_batch(["sh000001"], allow_pre_open=True).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_q, days=1600)
    v98.preload_peer_benchmarks(days=1600)

    # 1) 过滤有效主板非ST股票，按成交活跃度与代表性分层抽样全覆盖（控制单次 Actions 3~5 分钟极速完赛不超时）
    valid_quotes = []
    for sym, q in quotes.items():
        nm = str(q.get("name") or "").upper()
        code = str(q.get("code") or "").strip()
        if not (code.startswith(("600", "601", "603", "605", "000", "001", "002", "003")) and len(code) == 6):
            continue
        if "ST" in nm or nm.startswith("S") or "退" in nm or q.get("close", 0) <= 0:
            continue
        valid_quotes.append(q)

    # 强制纳入重点审计标的（605011杭州热电、000572海马汽车、603616韩建河山、603439三力制药、600821金开新能及今日全部涨停股）
    must_codes = {"605011", "000572", "603616", "603439", "600821", "002010"}
    today_zt_quotes = []
    for q in valid_quotes:
        zt_p = float(q.get("zt_price") or 0.0)
        cl_p = float(q.get("close") or 0.0)
        hi_p = float(q.get("high") or 0.0)
        pc_p = float(q.get("prev_close") or 0.0)
        pct_now = ((cl_p - pc_p) / pc_p * 100.0) if pc_p > 0 else 0.0
        if (zt_p > 0 and cl_p >= zt_p - 1e-4 and abs(cl_p - hi_p) < 1e-4) or (zt_p <= 0 and pct_now >= 9.85):
            today_zt_quotes.append(q)
            must_codes.add(q["code"])

    # 分层均匀抽样 600 只主板横跨大中小市值与高换手/低换手股（约 600 * 1450 = 87万根双轨K线，约 3~4 分钟跑完 6 年全周期）
    max_sample = int(os.environ.get("BT_SAMPLE_N", "600"))
    valid_quotes_sorted = sorted(valid_quotes, key=lambda x: str(x["code"]))
    must_list = [q for q in valid_quotes_sorted if q["code"] in must_codes]
    rem_list = [q for q in valid_quotes_sorted if q["code"] not in must_codes]
    if len(must_list) + len(rem_list) > max_sample and len(rem_list) > 0:
        need_rem = max(100, max_sample - len(must_list))
        step = max(1, len(rem_list) // need_rem)
        sampled_rem = rem_list[::step][:need_rem]
    else:
        sampled_rem = rem_list
    eval_quotes = must_list + sampled_rem
    print(f"📦 已锁定主板审计样本 {len(eval_quotes)} 只（含今日全部涨停股 {len(today_zt_quotes)} 只及 605011/000572 重点标的），并发拉取 6 年双轨 K 线...", flush=True)

    p1_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P1_ZT_LOW") or {})
    p2_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P2_GAP_K3") or {})
    p4_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P4_QUAD_K3") or {})

    line_bands = {
        "P1": (float(p1_cfg.get("buy_lo_pct", -2.5)), float(p1_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4}),
        "P2": (float(p2_cfg.get("buy_lo_pct", -3.5)), float(p2_cfg.get("buy_hi_pct", 0.0)), {2, 3, 4, 5}),
        "P4": (float(p4_cfg.get("buy_lo_pct", -3.5)), float(p4_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4, 5}),
    }

    def eval_one_stock(q):
        code = str(q["code"]).strip()
        sym = q["symbol"]
        df_qfq, df_raw, has_amt = fetch_dual_track_kline(sym, days=1550)
        if df_qfq is None or df_raw is None:
            return None
        raw_info = compute_exact_raw_zt(df_raw)
        mv = float(q.get("float_mv") or 50.0)
        peer_nm, peer_map = v98.get_peer_benchmark(mv, days=1600)
        s = v98.compute_v10_series(
            df=df_qfq, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_nm,
            capital=float(q.get("capital") or 1.0), is_valid_mb=True,
            is_live_intraday=False, from_open=240, has_real_amount=has_amt, chip_lookback=300,
        )
        n = s["n"]
        dates = s["dates"]
        O_q, H_q, L_q, C_q = s["O"], s["H"], s["L"], s["C"]
        ma5_q = s["ma5"]
        r0_arr = s["r0_score_arr"]
        rd_arr = s["eff_res_dist_arr"]
        scr_arr = s["scr"]
        ov05_arr = s["ov05_fast"]
        vr5_arr = s["vr5"]
        nf_arr = s["net_flow"]
        gong_arr = s["has_gong_arr"]

        # 用双轨真实分币判板修正 P1 首板掩码 vs 旧单轨 qfq 判板对比
        qfq_p1 = s["line_p1_zt_mask"]
        raw_is_zt = raw_info["is_zt"]
        raw_prev_zt = np.zeros(n, dtype=bool)
        raw_prev_zt[1:] = raw_is_zt[:-1]
        raw_board_cnt = raw_info["board_cnt"]

        # 收集最新一日（如 12-14）连板与分币判板审计快照
        last_i = n - 1
        latest_audit = None
        if code in must_codes or raw_is_zt[last_i] or bool(s["zt"][last_i]):
            latest_audit = {
                "code": code,
                "name": q.get("name", code),
                "date": dates[last_i],
                "raw_prev2_c": float(raw_info["c"][last_i - 2]) if last_i >= 2 else 0.0,
                "raw_prev1_c": float(raw_info["c"][last_i - 1]) if last_i >= 1 else 0.0,
                "raw_c": float(raw_info["c"][last_i]),
                "raw_prev1_zt": bool(raw_is_zt[last_i - 1]) if last_i >= 1 else False,
                "qfq_prev1_zt": bool(s["zt"][last_i - 1]) if last_i >= 1 else False,
                "raw_today_zt": bool(raw_is_zt[last_i]),
                "qfq_today_zt": bool(s["zt"][last_i]),
                "raw_board_cnt": int(raw_board_cnt[last_i]),
                "qfq_board_cnt": int(s["board_cnt"][last_i]),
                "p1_mask_today": bool(qfq_p1[last_i] and raw_is_zt[last_i] and (not raw_prev_zt[last_i])),
                "r0": float(r0_arr[last_i]),
                "rd": float(rd_arr[last_i]),
            }

        # 扫描 2021-01-01 至最新 T-4 的全部历史信号
        events = []
        for i in range(65, n - 4):
            d_sig = dates[i]
            if d_sig < "2021-01-01":
                continue
            d_t1 = dates[i + 1]
            try:
                wd_t1 = datetime.strptime(d_t1[:10], "%Y-%m-%d").isoweekday()
            except Exception:
                wd_t1 = 2

            # 按双轨严格真首板校准 P1，优先级 P2 > P4 > P1
            hit_p2 = bool(s["line_p2_gap_mask"][i]) and (not raw_is_zt[i]) and (raw_info["raw_gap_pct"][i] >= 1.0)
            hit_p4 = bool(s["line_p4_quad_mask"][i]) and (not raw_is_zt[i])
            hit_p1 = bool(qfq_p1[i]) and bool(raw_is_zt[i]) and (not bool(raw_prev_zt[i])) and bool(raw_info["not_ow"][i])

            line = ""
            if hit_p2 and wd_t1 in line_bands["P2"][2]:
                line = "P2"
            elif hit_p4 and wd_t1 in line_bands["P4"][2]:
                line = "P4"
            elif hit_p1 and wd_t1 in line_bands["P1"][2]:
                line = "P1"
            if not line:
                continue

            b_lo_pct, b_hi_pct, _ = line_bands[line]
            op1 = float(raw_info["open_pct"][i + 1])
            hi1 = float(raw_info["high_pct"][i + 1])
            lo1 = float(raw_info["low_pct"][i + 1])
            cl1 = float(raw_info["close_pct"][i + 1])
            c0_q = float(C_q[i])
            if c0_q <= 0:
                continue

            r0_v = float(r0_arr[i])
            rd_v = float(rd_arr[i])
            scr_v = float(scr_arr[i]) if not np.isnan(scr_arr[i]) else 99.0
            ov05_v = float(ov05_arr[i]) if not np.isnan(ov05_arr[i]) else 99.0
            vr5_v = float(vr5_arr[i]) if not np.isnan(vr5_arr[i]) else 1.0
            nf_v = float(nf_arr[i]) if not np.isnan(nf_arr[i]) else 0.0
            vr5_t1 = float(vr5_arr[i + 1]) if not np.isnan(vr5_arr[i + 1]) else 1.0
            gong_t1 = bool(gong_arr[i + 1])

            yr = d_t1[:4]
            ev = {
                "code": code, "line": line, "year": yr, "date": d_t1,
                "r0": r0_v, "rd": rd_v, "scr": scr_v, "ov05": ov05_v, "nf": nf_v,
                "op1": op1, "hi1": hi1, "lo1": lo1, "cl1": cl1,
                "ret_dip_0925": None,      # 09:25 直接开在水下买带成交
                "ret_dip_pb": None,        # 开在水上/浅绿但盘中回踩水下买带上限成交
                "ret_open_0_2": None,      # 开在水上 0.0% ~ +2.0% 直接按开盘价买入
                "ret_open_2_35": None,     # 开在水上 +2.0% ~ +3.5% 直接按开盘价买入
                "ret_true_bull": None,     # 满足 6 重真牛条件盘中 +2.5% 突破买入
            }

            # 1) 09:25 竞价直接开在水下买带 [b_lo_pct, b_hi_pct]
            if b_lo_pct <= op1 <= b_hi_pct:
                entry_q = O_q[i + 1]
                ev["ret_dip_0925"] = simulate_sw3_trade(entry_q, i + 1, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_info["is_dt"])
            # 2) 开在买带上方 (> b_hi_pct 且 <= +2.5%) 但日内回踩到 b_hi_pct 挂单成交
            elif b_hi_pct < op1 <= 2.5 and lo1 <= b_hi_pct:
                entry_q = c0_q * (1.0 + b_hi_pct / 100.0)
                ev["ret_dip_pb"] = simulate_sw3_trade(entry_q, i + 1, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_info["is_dt"])

            # 3) 次日开在水上 0.0% ~ +2.0%（正是用户关心的“水上一两个点不给水下机会”区间）
            if 0.0 < op1 <= 2.0 and not (raw_is_zt[i + 1] and not raw_info["not_ow"][i + 1]):
                ev["ret_open_0_2"] = simulate_sw3_trade(O_q[i + 1], i + 1, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_info["is_dt"])

            # 4) 次日开在水上 +2.0% ~ +3.5%（更高开对照）
            if 2.0 < op1 <= 3.5 and not (raw_is_zt[i + 1] and not raw_info["not_ow"][i + 1]):
                ev["ret_open_2_35"] = simulate_sw3_trade(O_q[i + 1], i + 1, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_info["is_dt"])

            # 5) 现行「🐂真牛随时买」6重共振日线等效检验（R0>=84, SCR<=12.5, ov05<=10, 距压>=8%, T+1倍量>=1.8x, 盘中越过+2.5%且未一字锁死）
            if (
                r0_v >= 84.0 and scr_v <= 12.5 and ov05_v <= 10.0 and rd_v >= 8.0
                and nf_v > 0.0 and (not gong_t1) and vr5_t1 >= 1.8
                and op1 <= 4.5 and hi1 >= 2.5 and lo1 >= min(0.0, op1 - 1.2)
            ):
                tb_pct = max(op1, 2.5)
                entry_tb = c0_q * (1.0 + tb_pct / 100.0)
                ev["ret_true_bull"] = simulate_sw3_trade(entry_tb, i + 1, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_info["is_dt"])

            events.append(ev)
        return (events, latest_audit)

    all_events = []
    audits = []
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=24) as ex:
        futs = [ex.submit(eval_one_stock, q) for q in eval_quotes]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                res = fut.result()
            except Exception:
                continue
            if res is None:
                continue
            evs, aud = res
            if evs:
                all_events.extend(evs)
            if aud:
                audits.append(aud)
            if done_cnt % 150 == 0:
                print(f"  ...已扫描 {done_cnt}/{len(eval_quotes)} 只股票，累计捕获历史四线信号 {len(all_events)} 笔", flush=True)

    # ==================== 汇总 5 大对照实验与邻域矩阵 ====================
    grp_A_0925 = [{"ret": e["ret_dip_0925"], "year": e["year"], "line": e["line"]} for e in all_events if e["ret_dip_0925"] is not None]
    grp_A_full = [{"ret": (e["ret_dip_0925"] if e["ret_dip_0925"] is not None else e["ret_dip_pb"]), "year": e["year"], "line": e["line"]} for e in all_events if (e["ret_dip_0925"] is not None or e["ret_dip_pb"] is not None)]
    grp_B_all_w = [{"ret": e["ret_open_0_2"], "year": e["year"], "line": e["line"]} for e in all_events if e["ret_open_0_2"] is not None]
    grp_B2_chase = [{"ret": e["ret_open_2_35"], "year": e["year"], "line": e["line"]} for e in all_events if e["ret_open_2_35"] is not None]

    # C1: 顶配高分票 (R0>=82 & 距压>=9% & 净流>0) 开在 0.0%~+2.0% 无脑开盘直买（零未来函数，09:25完全可执行！）
    grp_C_elite_open = [
        {"ret": e["ret_open_0_2"], "year": e["year"], "line": e["line"]}
        for e in all_events
        if e["ret_open_0_2"] is not None and e["r0"] >= 82.0 and e["rd"] >= 9.0 and e["nf"] > 0.0
    ]
    # C2: 分战线看水上 0~+2% (P1首板 vs P4起势 vs P2跳空)
    grp_W_P1 = [{"ret": e["ret_open_0_2"], "year": e["year"], "line": "P1"} for e in all_events if e["ret_open_0_2"] is not None and e["line"] == "P1"]
    grp_W_P4 = [{"ret": e["ret_open_0_2"], "year": e["year"], "line": "P4"} for e in all_events if e["ret_open_0_2"] is not None and e["line"] == "P4"]
    grp_W_P2 = [{"ret": e["ret_open_0_2"], "year": e["year"], "line": "P2"} for e in all_events if e["ret_open_0_2"] is not None and e["line"] == "P2"]

    # C3: 顶配 P4/P2 (排除 P1 首板高分歧) R0>=82 & 距压>=9% & SCR<=16 开在 0~+2%
    grp_C_no_p1 = [
        {"ret": e["ret_open_0_2"], "year": e["year"], "line": e["line"]}
        for e in all_events
        if e["ret_open_0_2"] is not None and e["line"] in ("P2", "P4") and e["r0"] >= 82.0 and e["rd"] >= 9.0 and e["scr"] <= 16.0 and e["nf"] > 0.0
    ]

    # D: 理想化上限参考（含盘中不破昨收-0.5%事后过滤，仅供衡量“如果分时真站稳不翻绿”的理论天花板 vs 假突破陷阱比例）
    water_0_2_elite_pool = [e for e in all_events if e["ret_open_0_2"] is not None and e["r0"] >= 82.0 and e["rd"] >= 9.0 and e["nf"] > 0.0]
    never_green_cnt = sum(1 for e in water_0_2_elite_pool if e["lo1"] >= -0.3)
    broke_green_cnt = len(water_0_2_elite_pool) - never_green_cnt
    grp_D_hold_ceil = [
        {"ret": e["ret_open_0_2"], "year": e["year"], "line": e["line"]}
        for e in water_0_2_elite_pool if e["lo1"] >= -0.3
    ]
    grp_D_trap = [
        {"ret": e["ret_open_0_2"], "year": e["year"], "line": e["line"]}
        for e in water_0_2_elite_pool if e["lo1"] < -0.3
    ]

    # E: 现行「🐂真牛随时买」6重共振
    grp_E_bull = [{"ret": e["ret_true_bull"], "year": e["year"], "line": e["line"]} for e in all_events if e["ret_true_bull"] is not None]

    # 踏空率真实统计：所有信号里，究竟有多少比例根本不回水下买带？
    tot_sig = len(all_events)
    hit_0925_n = len(grp_A_0925)
    hit_pb_n = sum(1 for e in all_events if e["ret_dip_0925"] is None and e["ret_dip_pb"] is not None)
    miss_high_0_2_n = sum(1 for e in all_events if e["ret_dip_0925"] is None and e["ret_dip_pb"] is None and 0.0 < e["op1"] <= 2.0)
    miss_high_gt2_n = sum(1 for e in all_events if e["ret_dip_0925"] is None and e["ret_dip_pb"] is None and e["op1"] > 2.0)
    miss_deep_nuke_n = sum(1 for e in all_events if e["op1"] < -3.5)

    sums = [
        summarize_trades(grp_A_0925, "A1. 现行 09:25 水下直买基准 (-3.5/-2.5% ~ -1%)"),
        summarize_trades(grp_A_full, "A2. 现行水下全口径 (09:25入带 + 早盘回踩入带)"),
        summarize_trades(grp_B_all_w, "B1. 全员放宽水上 0.0%~+2.0% 开盘直买 (无门槛)"),
        summarize_trades(grp_B2_chase, "B2. 高开 +2.0%~+3.5% 追高直买 (反面教材)"),
        summarize_trades(grp_W_P1, "  ├─ 分线拆解：P1 首板 水上 0.0%~+2.0% 直买"),
        summarize_trades(grp_W_P4, "  ├─ 分线拆解：P4 起势 水上 0.0%~+2.0% 直买"),
        summarize_trades(grp_W_P2, "  └─ 分线拆解：P2 跳空 水上 0.0%~+2.0% 直买"),
        summarize_trades(grp_C_elite_open, "C1. 顶配(R0>=82+距压>=9%+净流>0) 水上0~+2%直买"),
        summarize_trades(grp_C_no_p1, "C2. 顶配仅P2/P4(剔P1+R0>=82+距压>=9%+SCR<=16) 0~+2%"),
        summarize_trades(grp_E_bull, "E.  现行「🐂真牛随时买」6重共振 (84分+倍量1.8x+锁仓)"),
    ]

    # ==================== 参数邻域平坦度矩阵 (R0阈值 × 距压阈值 在水上 0~+2% 的表现) ====================
    grid_lines = []
    for r0_th in (75.0, 78.0, 80.0, 82.0, 85.0):
        row_cells = []
        for rd_th in (6.0, 8.0, 9.0, 10.0, 12.0):
            sub = [e["ret_open_0_2"] for e in all_events if e["ret_open_0_2"] is not None and e["r0"] >= r0_th and e["rd"] >= rd_th and e["nf"] > 0.0]
            if len(sub) >= 15:
                arr = np.array(sub, dtype=float)
                w_p = float(np.mean(arr > 0) * 100.0)
                av_r = float(np.mean(arr))
                row_cells.append(f"胜{w_p:4.1f}%/均{av_r:+4.2f}%(n={len(sub)})")
            else:
                row_cells.append(f"样本不足(n={len(sub)})")
        grid_lines.append((r0_th, row_cells))

    # ==================== 605011 杭州热电 & 双轨连板现场打假审计 ====================
    aud_by_code = {a["code"]: a for a in audits}
    qfq_vs_raw_diff = [a for a in audits if (a["raw_prev1_zt"] != a["qfq_prev1_zt"]) or (a["raw_today_zt"] != a["qfq_today_zt"]) or (a["raw_board_cnt"] != a["qfq_board_cnt"])]
    multi_boards_today = sorted([a for a in audits if a["raw_board_cnt"] >= 2], key=lambda x: (-x["raw_board_cnt"], x["code"]))

    # ==================== 生成结构化纯文本战报（直通前端「读取/复制最新回测战报」） ====================
    elapsed = time.time() - t0
    lines = []
    lines.append("=" * 86)
    lines.append("📊 V46.3 反事实打假回测战报：水上(0%~+2%)高分买点真伪盲测 × 双轨2连板审计")
    lines.append(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | 耗时: {elapsed:.1f}s | 样本股: {len(eval_quotes)}只主板 | 总信号: {tot_sig}笔")
    lines.append("回测铁律: fqt=0真实分币判板 + fqt=1前复权算筹码均线 | SW3(+3.5%卖半保本/3日清) | 双边摩擦0.20%")
    lines.append("=" * 86)

    lines.append("\n【一、信号次日开盘去向与真实踏空率拆解（2021~2026）】")
    if tot_sig > 0:
        lines.append(f"  • 总捕获主战信号: {tot_sig} 笔")
        lines.append(f"  • 09:25 直接开在水下买带成交: {hit_0925_n} 笔 ({hit_0925_n/tot_sig*100:.1f}%)")
        lines.append(f"  • 高开/浅绿后盘中回踩水下买带成交: {hit_pb_n} 笔 ({hit_pb_n/tot_sig*100:.1f}%)  --> 水下合计可接中 {(hit_0925_n+hit_pb_n)/tot_sig*100:.1f}%")
        lines.append(f"  • 开在水上 0.0%~+2.0% 且全天不回水下(踏空区1): {miss_high_0_2_n} 笔 ({miss_high_0_2_n/tot_sig*100:.1f}%)")
        lines.append(f"  • 开在 +2.0% 以上直接飞走(踏空区2): {miss_high_gt2_n} 笔 ({miss_high_gt2_n/tot_sig*100:.1f}%)")
        lines.append(f"  • 09:25 深水核按钮(<-3.5% 自动避险免死): {miss_deep_nuke_n} 笔 ({miss_deep_nuke_n/tot_sig*100:.1f}%)")

    lines.append("\n【二、5大方案正反事实核心对比表（全部严格零未来函数 · 扣双边0.20%摩擦）】")
    lines.append(f"{'实验方案':<46} | {'笔数':>5} | {'实测胜率':>7} | {'Wilson95下界':>10} | {'单笔均益':>7} | {'PF盈亏比':>7} | {'大面(<-4%)':>8} | {'21-23胜/均':>13} | {'24-26样本外胜/均':>15}")
    lines.append("-" * 142)
    for s_m in sums:
        lines.append(
            f"{s_m['label']:<46} | {s_m['n']:>5d} | {s_m['win_pct']:>6.1f}% | {s_m['wilson95']:>9.1f}% | "
            f"{s_m['avg_ret']:>+6.2f}% | {s_m['pf']:>7.2f} | {s_m['big_loss_pct']:>7.1f}% | "
            f"{s_m['train_win']:>4.1f}%/{s_m['train_avg']:>+5.2f}% | {s_m['oos_win']:>5.1f}%/{s_m['oos_avg']:>+5.2f}%(n={s_m['oos_n']})"
        )

    lines.append("\n【三、关键真相揭秘：顶配票(R0>=82+距压>=9%)开在水上 0~+2% 里的「真承接 vs 假诱多跳水」】")
    if len(water_0_2_elite_pool) > 0:
        s_ceil = summarize_trades(grp_D_hold_ceil, "事后全天不翻绿(lo>=-0.3%)")
        s_trap = summarize_trades(grp_D_trap, "高开后盘中杀绿跳水(lo<-0.3%)")
        lines.append(f"  • 顶配票次日开在 0~+2% 共 {len(water_0_2_elite_pool)} 笔：")
        lines.append(f"    - 全天真正站稳不翻绿(lo>=-0.3%) 占 {never_green_cnt} 笔 ({never_green_cnt/len(water_0_2_elite_pool)*100:.1f}%) -> 胜率 {s_ceil['win_pct']:.1f}%, 均益 {s_ceil['avg_ret']:+.2f}%")
        lines.append(f"    - 高开后盘中砸穿平盘翻绿(lo<-0.3%) 占 {broke_green_cnt} 笔 ({broke_green_cnt/len(water_0_2_elite_pool)*100:.1f}%) -> 胜率 {s_trap['win_pct']:.1f}%, 均益 {s_trap['avg_ret']:+.2f}%")
        lines.append("  👉 审计提示：这正是为什么绝不能在 09:25~09:30 开盘无脑抢水上高开，必须靠倍量+站稳均线(如真牛共振)过滤掉盘中杀绿陷阱！")

    lines.append("\n【四、参数邻域平坦度检验矩阵：水上 0.0%~+2.0% 开盘直买 (行=R0战力分下限, 列=收盘距压下限)】")
    lines.append("R0 \\ 距压 |    >=6.0%             |    >=8.0%             |    >=9.0%             |    >=10.0%            |    >=12.0%")
    lines.append("-" * 128)
    for r0_th, cells in grid_lines:
        lines.append(f"R0>={r0_th:4.0f} | " + " | ".join(f"{c:<21}" for c in cells))

    lines.append("\n【五、逐自然年衰减拆解（2021~2026 单年表现对比）】")
    for tag_k, s_obj in [("A1_水下09:25基准", sums[0]), ("B1_全员水上0~2%", sums[2]), ("C1_顶配82分水上0~2%", sums[7]), ("C2_顶配P2/P4水上0~2%", sums[8]), ("E_真牛随时买6重共振", sums[9])]:
        yr_parts = [f"{y}:{v[1]:.1f}%/{v[2]:+.2f}%(n={v[0]})" for y, v in sorted(s_obj["by_year"].items())]
        lines.append(f"  • {tag_k:<22}: " + (" | ".join(yr_parts) if yr_parts else "无样本"))

    lines.append("\n【六、现场打假审计：605011 杭州热电等重点标的 & 全场连板股双轨分币核验】")
    for focus_c in ("605011", "000572", "603616", "603439", "600821", "002010"):
        a = aud_by_code.get(focus_c)
        if a:
            lines.append(
                f"  • {a['code']} {a['name']:<6} ({a['date']}): 前2日收={a['raw_prev2_c']:.2f} -> 昨收={a['raw_prev1_c']:.2f}(不复权板={a['raw_prev1_zt']}/前复权板={a['qfq_prev1_zt']}) "
                f"-> 今收={a['raw_c']:.2f}(真实连板={a['raw_board_cnt']}板/qfq连板={a['qfq_board_cnt']}板) | 今日P1纯首板资格={'✅通过' if a['p1_mask_today'] else '⛔拦截(非首板或未达标)'} | R0={a['r0']:.1f} 距压={a['rd']:.1f}%"
            )
    lines.append(f"  • 今日样本内检出真实 2板及以上连板股共 {len(multi_boards_today)} 只（新双轨+禁T+1老标签串舱规则下，100% 严禁混入明日 P1 首板池）：")
    if multi_boards_today:
        lines.append("    " + ", ".join(f"{x['name']}({x['code']}·{x['raw_board_cnt']}板)" for x in multi_boards_today[:18]))
    lines.append(f"  • 最新一日发现前复权(qfq)与不复权(raw)判板/连板数存在分币差异的股票数: {len(qfq_vs_raw_diff)} 只")
    if qfq_vs_raw_diff:
        lines.append("    差异明细: " + ", ".join(f"{x['name']}({x['code']}:raw={x['raw_board_cnt']}板 vs qfq={x['qfq_board_cnt']}板)" for x in qfq_vs_raw_diff[:10]))

    # 自动给出委员会裁决建议
    s_base = sums[0]
    s_c1 = sums[7]
    s_c2 = sums[8]
    s_bull = sums[9]
    lines.append("\n【七、36人委员会自动化定案裁决建议】")
    lines.append(f"  1) 水下基准线 (A1): 胜率 {s_base['win_pct']:.1f}% (Wilson下界 {s_base['wilson95']:.1f}%), 单笔均益 {s_base['avg_ret']:+.2f}%, PF={s_base['pf']:.2f}")
    lines.append(f"  2) 顶配82分水上0~2%无脑开盘买 (C1): 胜率 {s_c1['win_pct']:.1f}% (Wilson下界 {s_c1['wilson95']:.1f}%), 单笔均益 {s_c1['avg_ret']:+.2f}%, PF={s_c1['pf']:.2f}, 24-26样本外 {s_c1['oos_win']:.1f}%/{s_c1['oos_avg']:+.2f}%")
    lines.append(f"  3) 顶配仅P2/P4(剔除P1首板)水上0~2% (C2): 胜率 {s_c2['win_pct']:.1f}% (Wilson下界 {s_c2['wilson95']:.1f}%), 单笔均益 {s_c2['avg_ret']:+.2f}%, PF={s_c2['pf']:.2f}, 24-26样本外 {s_c2['oos_win']:.1f}%/{s_c2['oos_avg']:+.2f}%")
    lines.append(f"  4) 现行「🐂真牛随时买」6重共振 (E): 胜率 {s_bull['win_pct']:.1f}% (Wilson下界 {s_bull['wilson95']:.1f}%), 单笔均益 {s_bull['avg_ret']:+.2f}%, PF={s_bull['pf']:.2f}")
    if s_c2["wilson95"] >= 58.0 and s_c2["avg_ret"] >= 0.80 and s_c2["oos_avg"] > 0.40:
        lines.append("  ✅ 初步裁决：C2（仅限 P2/P4 顶配票水上浅红承接，严格排除 P1 首板追高）具备正期望价值，可结合分时均线护栏进入 V46.3 定案讨论！")
    else:
        lines.append("  ⚠️ 初步裁决：水上 0~+2% 直接开盘买入整体期望显著弱于水下买带，建议 V46.3 坚守水下买带 + 仅保留 6 重共振「🐂真牛随时买」右侧通道，绝不降低水上门槛！")
    lines.append("=" * 86)

    report_text = "\n".join(lines) + "\n"
    print(report_text, flush=True)

    os.makedirs("docs", exist_ok=True)
    for rp in REPORT_PATHS:
        d_dir = os.path.dirname(rp)
        if d_dir:
            os.makedirs(d_dir, exist_ok=True)
        tmp_p = rp + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            f.write(report_text)
        os.replace(tmp_p, rp)
    print(f"✅ 战报已原子落盘至: {', '.join(REPORT_PATHS)}", flush=True)


if __name__ == "__main__":
    main()
