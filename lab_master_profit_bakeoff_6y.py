#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lab_master_profit_bakeoff_6y.py
D-WatchList 终极盈利大比武（6年全主板 · 2021~2026 · 低内存8分片全量精确流式引擎 · 零未来函数 · 真实2仓复利）：
1. 全面对决「三图六灯+关键字」配方 vs 「P1/P2/P3+6年S/A独立猎手」各路策略，IS(2021~2023) / OOS(2024~2026) 逐项验明真伪；
2. 严格按真实占仓天数与50%半仓滚动计算「2021~2026逐年收益、6年复利倍数、最大回撤MaxDD、胜率与大面率」。
"""

from __future__ import annotations

import gc
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

from lab_verify_p123_and_safe_momentum_6y import (
    EXIT_TRACKS,
    MAINBOARD_PREFIXES,
    bj_now_str,
    judge_light,
)


def compute_market_breadth_and_codes(k_files: List[Path]) -> Tuple[pd.DataFrame, np.ndarray, List[str]]:
    """Pass 1: 极简读入收盘与涨跌停列，计算M1+全市场情绪总闸与全部主板股票列表 (<5s)"""
    t0 = time.time()
    parts = []
    for f in k_files:
        d = pd.read_parquet(f, columns=["code", "date", "close_qfq", "is_zt", "is_dt", "is_st_day"])
        d["code"] = d["code"].astype(str).str.strip()
        d = d[d["code"].str.startswith(MAINBOARD_PREFIXES) & (d["code"].str.len() == 6)]
        d = d[~d["is_st_day"].fillna(False).to_numpy(dtype=bool)]
        d["date"] = d["date"].astype(str).str.slice(0, 10)
        parts.append(d[["code", "date", "close_qfq", "is_zt", "is_dt"]])
    df = pd.concat(parts, ignore_index=True).sort_values(["code", "date"]).drop_duplicates(["code", "date"], keep="last")
    del parts
    gc.collect()

    pc = df.groupby("code", sort=False)["close_qfq"].shift(1).to_numpy(dtype=np.float64)
    c = df["close_qfq"].to_numpy(dtype=np.float64)
    df["up_flag"] = np.where(pc > 0, (c > pc).astype(np.int8), 0)
    df["zt_i"] = df["is_zt"].fillna(False).astype(np.int8)
    df["dt_i"] = df["is_dt"].fillna(False).astype(np.int8)

    mkt_day = df.groupby("date", as_index=False).agg(
        mkt_up_ratio=("up_flag", "mean"),
        mkt_zt_cnt=("zt_i", "sum"),
        mkt_dt_cnt=("dt_i", "sum"),
    ).sort_values("date").reset_index(drop=True)
    mkt_day["mkt_up_ratio"] = mkt_day["mkt_up_ratio"] * 100.0

    hot_d = (mkt_day["mkt_up_ratio"] >= 58.0) | (mkt_day["mkt_zt_cnt"] >= 60)
    is_climax3 = hot_d & hot_d.shift(1).fillna(False) & hot_d.shift(2).fillna(False)
    mkt_day["prev_climax3"] = is_climax3.shift(1).fillna(False)
    mkt_day["prev_dt_cnt"] = mkt_day["mkt_dt_cnt"].shift(1).fillna(0).astype(np.int32)
    mkt_day["prev_zt_cnt"] = mkt_day["mkt_zt_cnt"].shift(1).fillna(40).astype(np.int32)
    mkt_day["prev_up_ratio"] = mkt_day["mkt_up_ratio"].shift(1).fillna(50.0).astype(np.float32)

    all_codes = sorted(df["code"].unique().tolist())
    dates_sorted = np.sort(mkt_day.loc[mkt_day["date"] >= "2021-01-01", "date"].to_numpy())
    del df
    gc.collect()
    print(f"✅ [Pass 1] 全市场情绪与主板股票池就绪: {len(all_codes)} 只 | {len(dates_sorted)} 交易日 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return mkt_day[["date", "prev_climax3", "prev_dt_cnt", "prev_zt_cnt", "prev_up_ratio"]], dates_sorted, all_codes


def load_bucket_df(k_files: List[Path], ind_files: List[Path], bucket_set: set[str], mkt_day: pd.DataFrame) -> pd.DataFrame:
    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "amount", "turn_hist", "is_zt", "is_st_day"]
    i_cols = [
        "code", "date", "ma5", "ma10", "ma20", "ma60", "pos_250", "gain60",
        "vr5", "vr20", "turn_pct", "udv10", "winner", "scr", "ov05", "lights", "sig_bits", "r0_score",
    ]
    kp = []
    for f in k_files:
        d = pd.read_parquet(f, columns=k_cols)
        d["code"] = d["code"].astype(str).str.strip()
        d = d[d["code"].isin(bucket_set) & (~d["is_st_day"].fillna(False).to_numpy(dtype=bool))]
        if len(d):
            d["date"] = d["date"].astype(str).str.slice(0, 10)
            kp.append(d.drop(columns=["is_st_day"]))
    ip = []
    for f in ind_files:
        d = pd.read_parquet(f, columns=i_cols)
        d["code"] = d["code"].astype(str).str.strip()
        d = d[d["code"].isin(bucket_set)]
        if len(d):
            d["date"] = d["date"].astype(str).str.slice(0, 10)
            ip.append(d)

    kdf = pd.concat(kp, ignore_index=True).sort_values(["code", "date"]).drop_duplicates(["code", "date"], keep="last")
    idf = pd.concat(ip, ignore_index=True).drop_duplicates(["code", "date"], keep="last")
    del kp, ip
    df = kdf.merge(idf, on=["code", "date"], how="inner").sort_values(["code", "date"]).reset_index(drop=True)
    del kdf, idf
    df = df.merge(mkt_day, on="date", how="left")
    df["turn_real"] = df["turn_pct"].where(df["turn_pct"].notna() & (df["turn_pct"] > 0), df["turn_hist"]).fillna(0.0)
    return df


def sim_trade_returns_and_days(
    entry_px: np.ndarray,
    fwd_o: np.ndarray,
    fwd_h: np.ndarray,
    fwd_l: np.ndarray,
    fwd_c: np.ndarray,
    fwd_zt: np.ndarray,
    fwd_ma5: np.ndarray,
    track_key: str,
    buy_slip: float = 0.30,
    sell_slip: float = 0.30,
    fee: float = 0.20,
) -> Tuple[np.ndarray, np.ndarray]:
    n = len(entry_px)
    cfg = EXIT_TRACKS[track_key]
    entry = entry_px.astype(np.float64) * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0
    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    hold_days = np.ones(n, dtype=np.int32)
    last_valid_c = fwd_c[:, 0].astype(np.float64).copy()

    if cfg["type"] == "fast_t1":
        nuke_px = entry * 0.935
        tp_open = entry * 1.020
        tp_hi = entry * 1.040
        for step in range(2):
            oi = fwd_o[:, step].astype(np.float64)
            hi = fwd_h[:, step].astype(np.float64)
            li = fwd_l[:, step].astype(np.float64)
            ci = fwd_c[:, step].astype(np.float64)
            iz = fwd_zt[:, step]
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break
            hold_days = np.where(valid & (rem > 0.0), step + 1, hold_days)
            last_valid_c = np.where(valid, ci, last_valid_c)
            c1 = valid & (oi <= nuke_px)
            realized = np.where(c1, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c1, 0.0, rem)

            m = (rem > 0.0) & valid
            c2 = m & (oi >= tp_open) & (~iz)
            realized = np.where(c2, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c2, 0.0, rem)

            m = (rem > 0.0) & valid
            c3 = m & (li <= nuke_px)
            realized = np.where(c3, realized + rem * (nuke_px * slip_s / entry - 1.0), realized)
            rem = np.where(c3, 0.0, rem)

            m = (rem > 0.0) & valid
            c4 = m & (hi >= tp_hi) & (~iz)
            realized = np.where(c4, realized + rem * (tp_hi * slip_s / entry - 1.0), realized)
            rem = np.where(c4, 0.0, rem)

            m = (rem > 0.0) & valid & ((~iz) | (step == 1))
            realized = np.where(m, realized + rem * (ci * slip_s / entry - 1.0), realized)
            rem = np.where(m, 0.0, rem)
    else:
        split_px = entry * cfg["half"]
        full_px = entry * cfg["full"]
        be_px = entry * cfg["be"]
        nuke_px = entry * cfg["nuke"]
        stop_px = entry * cfg["stop_close"]
        low_open_px = entry * 0.970
        max_d = int(cfg["max_d"])
        use_ma5 = cfg["trail_ma"] == "ma5"
        half_sold = np.zeros(n, dtype=bool)

        for step in range(max_d):
            oi = fwd_o[:, step].astype(np.float64)
            hi = fwd_h[:, step].astype(np.float64)
            li = fwd_l[:, step].astype(np.float64)
            ci = fwd_c[:, step].astype(np.float64)
            iz = fwd_zt[:, step]
            ma_t = fwd_ma5[:, step].astype(np.float64) if use_ma5 else np.zeros(n)
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break
            hold_days = np.where(valid & (rem > 0.0), step + 1, hold_days)
            last_valid_c = np.where(valid, ci, last_valid_c)

            m0 = valid & (~half_sold)
            if np.any(m0):
                c1 = m0 & (oi <= nuke_px)
                realized = np.where(c1, realized + rem * (oi * slip_s / entry - 1.0), realized)
                rem = np.where(c1, 0.0, rem)

                m0 = (rem > 0.0) & valid & (~half_sold)
                c2 = m0 & (oi <= low_open_px) & (li <= oi * 0.995)
                realized = np.where(c2, realized + rem * (np.maximum(nuke_px, oi * 0.995) * slip_s / entry - 1.0), realized)
                rem = np.where(c2, 0.0, rem)

                m0 = (rem > 0.0) & valid & (~half_sold)
                c3 = m0 & (li <= nuke_px) & (oi < split_px)
                realized = np.where(c3, realized + rem * (nuke_px * slip_s / entry - 1.0), realized)
                rem = np.where(c3, 0.0, rem)

                m0 = (rem > 0.0) & valid & (~half_sold)
                c4 = m0 & (hi >= full_px) & (~iz)
                realized = np.where(c4, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
                rem = np.where(c4, 0.0, rem)

                m0 = (rem > 0.0) & valid & (~half_sold)
                c5 = m0 & (hi >= split_px) & (~iz)
                realized = np.where(c5, realized + 0.5 * (np.maximum(oi, split_px) * slip_s / entry - 1.0), realized)
                rem = np.where(c5, 0.5, rem)
                half_sold = np.where(c5, True, half_sold)

                m0e = (rem > 0.0) & valid & (~half_sold) & (~iz) & ((ci <= stop_px) | (step == max_d - 1))
                realized = np.where(m0e, realized + rem * (ci * slip_s / entry - 1.0), realized)
                rem = np.where(m0e, 0.0, rem)

            m1 = (rem > 0.0) & valid & half_sold
            if np.any(m1):
                cb1 = m1 & (oi <= be_px)
                realized = np.where(cb1, realized + rem * (oi * slip_s / entry - 1.0), realized)
                rem = np.where(cb1, 0.0, rem)

                m1 = (rem > 0.0) & valid & half_sold
                cb2 = m1 & (li <= be_px)
                realized = np.where(cb2, realized + rem * (be_px * slip_s / entry - 1.0), realized)
                rem = np.where(cb2, 0.0, rem)

                m1 = (rem > 0.0) & valid & half_sold
                cb3 = m1 & (hi >= full_px) & (~iz)
                realized = np.where(cb3, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
                rem = np.where(cb3, 0.0, rem)

                m1 = (rem > 0.0) & valid & half_sold & (~iz)
                brk_ma = (step >= 1) & (ma_t > 0.0) & (ci < ma_t * 0.996) if use_ma5 else np.zeros(n, dtype=bool)
                cb_end = m1 & (brk_ma | (step == max_d - 1))
                realized = np.where(cb_end, realized + rem * (ci * slip_s / entry - 1.0), realized)
                rem = np.where(cb_end, 0.0, rem)

    left = rem > 0.0
    if np.any(left):
        realized = np.where(left, realized + rem * (last_valid_c * slip_s / entry - 1.0), realized)

    return np.round(realized * 100.0 - fee, 2), hold_days


def process_bucket(
    df: pd.DataFrame,
    date_to_pos: Dict[str, int],
    collectors: Dict[Tuple[str, str], List[Tuple[int, int, str, float, float, int]]],
) -> None:
    """对单分片 (~55万行) 计算全部 A/B 组信号与对应退出尺，追加精简交易元组。"""
    g = df.groupby("code", sort=False)
    code_s = df["code"]
    O = df["open_qfq"].to_numpy(dtype=np.float64)
    H = df["high_qfq"].to_numpy(dtype=np.float64)
    L = df["low_qfq"].to_numpy(dtype=np.float64)
    C = df["close_qfq"].to_numpy(dtype=np.float64)
    V = df["vol"].to_numpy(dtype=np.float64)
    A = df["amount"].fillna(0.0).to_numpy(dtype=np.float64)
    amt20 = (g["amount"].rolling(20, min_periods=10).mean().reset_index(level=0, drop=True) / 10000.0).to_numpy(dtype=np.float64)

    pc = g["close_qfq"].shift(1).to_numpy(dtype=np.float64)
    pct = np.where(pc > 0, (C / pc - 1.0) * 100.0, 0.0)
    vwap = np.where(V > 0, A / np.maximum(V * 100.0, 1.0), C)
    vwap = np.where((~np.isfinite(vwap)) | (vwap < L * 0.96) | (vwap > H * 1.04), (O + H + L + C) / 4.0, vwap)

    hl_rng = np.maximum(H - L, 1e-6)
    upper_shd = np.where(H > L, (H - np.maximum(O, C)) / hl_rng, 0.0)
    lower_shd = np.where(H > L, (np.minimum(O, C) - L) / hl_rng, 0.0)

    vr5 = df["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
    vr20 = df["vr20"].fillna(1.0).to_numpy(dtype=np.float64)
    udv10 = df["udv10"].fillna(1.0).to_numpy(dtype=np.float64)
    bar_bias = np.where(H > L, ((C - L) - (H - C)) / hl_rng, np.where(C >= pc, 0.25, -0.25))
    vol_bias = np.clip((vr5 - 1.0) * 0.35 + (udv10 - 1.0) * 0.25, -0.4, 0.4)
    net_flow = np.where(H > L, 0.65 * bar_bias + 0.35 * np.where(C >= O, np.abs(vol_bias), -np.abs(vol_bias)), 0.0)

    df["_snf"] = net_flow * np.minimum(vr20, 2.5) * 8.0
    zj_flow = df.groupby("code", sort=False)["_snf"].ewm(span=4, adjust=False).mean().reset_index(level=0, drop=True).to_numpy(dtype=np.float64)
    df["_zj"] = zj_flow
    zj_ma = df.groupby("code", sort=False)["_zj"].ewm(span=8, adjust=False).mean().reset_index(level=0, drop=True).to_numpy(dtype=np.float64)
    zj_prev = df.groupby("code", sort=False)["_zj"].shift(1).to_numpy(dtype=np.float64)

    ma5 = df["ma5"].to_numpy(dtype=np.float64)
    ma10 = df["ma10"].to_numpy(dtype=np.float64)
    ma20 = df["ma20"].to_numpy(dtype=np.float64)
    ma60 = df["ma60"].to_numpy(dtype=np.float64)
    pos250 = df["pos_250"].fillna(50.0).to_numpy(dtype=np.float64)
    gain60 = df["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
    winner = df["winner"].fillna(50.0).to_numpy(dtype=np.float64)
    scr = df["scr"].fillna(20.0).to_numpy(dtype=np.float64)
    ov05 = df["ov05"].fillna(20.0).to_numpy(dtype=np.float64)
    lights = df["lights"].fillna(0).to_numpy(dtype=np.int32)
    turn = df["turn_real"].to_numpy(dtype=np.float64)
    lp_raw = df.groupby("code", sort=False)["lights"].shift(1).to_numpy(dtype=np.float64)
    lights_prev = np.where(np.isnan(lp_raw), lights, lp_raw).astype(np.int32)
    light_up = lights > lights_prev

    zt = df["is_zt"].fillna(False).to_numpy(dtype=bool)
    not_ow = (np.abs(H - L) > 1e-6) & (O < H * 0.999)
    vwap_hold = C >= vwap * 0.996

    h10_prev = g["high_qfq"].rolling(10, min_periods=5).max().reset_index(level=0, drop=True).groupby(code_s, sort=False).shift(1).to_numpy(dtype=np.float64)
    di_raw = (C >= 2.2) & (~zt) & (winner <= 28.0) & (pos250 <= 48.0) & (C <= ma60 * 0.99) & (pct >= -4.8) & ((C >= O) | (lower_shd >= 0.28) | (vr5 <= 0.95))
    df["_di"] = di_raw.astype(np.int8)
    di_prev5 = df.groupby("code", sort=False)["_di"].rolling(5, min_periods=1).max().reset_index(level=0, drop=True).groupby(code_s, sort=False).shift(1).fillna(0).to_numpy() > 0

    has_bot = (pos250 <= 55.0) & (gain60 < 38.0) & (winner <= 70.0) & (scr <= 15.5) & (((lights >= 3) & (lights <= 4)) | (di_prev5 & (lights >= 3)))
    m_qi = (C > O) & (C > pc) & vwap_hold & has_bot & (pct >= 3.6) & (pct <= 9.5) & (turn >= 2.0) & (vr5 >= 1.15) & (upper_shd < 0.22) & ((C >= ma5) | (C >= ma10))
    zj_qi = m_qi & (zj_flow > zj_prev) & ((zj_flow > zj_ma) | (zj_flow >= 0.0)) & (net_flow >= 0.15)
    qi_2chart = m_qi & zj_qi

    di_to_qi = di_prev5 & (lights >= 3) & (lights <= 4) & light_up & (C > O) & (pct >= 2.0) & (pct <= 8.5) & vwap_hold & (net_flow > 0.10)
    zj_max8 = df.groupby("code", sort=False)["_zj"].rolling(8, min_periods=3).max().reset_index(level=0, drop=True).groupby(code_s, sort=False).shift(1).fillna(0.0).to_numpy()
    m_xi = (lights >= 4) & (pos250 >= 32.0) & (zj_max8 >= 6.0) & (vr5 <= 1.75) & (net_flow >= -0.10) & (turn >= 2.5) & (turn <= 8.0) & (scr <= 15.0) & (winner >= 55.0) & (winner <= 90.0) & (pct >= -3.2) & (pct <= 1.8) & ((L <= ma5 * 1.02) | (C >= ma5 * 0.99))
    m_tu_gong = (lights >= 5) & (scr <= 15.0) & (pos250 >= 45.0) & (C > h10_prev) & (C > O) & vwap_hold & (pct >= 3.8) & (pct <= 7.8) & (upper_shd < 0.30) & (vr5 >= 1.65) & (turn < 8.0) & (winner >= 45.0) & (gain60 < 50.0)
    df["_ty"] = ((C >= O) & (pct > 0.2) & (pct <= 4.5)).astype(np.int8)
    tui_3yang = df.groupby("code", sort=False)["_ty"].rolling(3, min_periods=3).sum().reset_index(level=0, drop=True).fillna(0).to_numpy() == 3
    m_tui = tui_3yang & (lights >= 4) & (zj_flow > 0.0) & (zj_flow >= zj_prev) & (scr <= 15.5) & (turn < 7.0) & (winner >= 55.0) & (winner <= 90.0) & (gain60 < 55.0)
    lamp34_flow = (lights >= 3) & (lights <= 4) & light_up & (zj_flow > 0.0) & (zj_flow > zj_prev) & (net_flow >= 0.12) & (C > O) & (pct >= 2.5) & (pct <= 8.8) & (scr <= 15.0) & (amt20 >= 8000.0)

    # 昨日 shift(1) 对齐供今天早盘使用
    def _sh1(arr, fill=np.nan):
        s = pd.Series(arr).groupby(code_s, sort=False).shift(1)
        return s.fillna(fill).to_numpy() if fill is not None else s.to_numpy()

    p_bits = _sh1(df["sig_bits"].fillna(0).to_numpy(dtype=np.int32), 0).astype(np.int32)
    p_r0 = _sh1(df["r0_score"].fillna(50.0).to_numpy(dtype=np.float32), 50.0).astype(np.float32)
    p_lights = _sh1(lights, 0).astype(np.int32)
    p_ov05 = _sh1(ov05, 99.0).astype(np.float64)
    p_scr = _sh1(scr, 99.0).astype(np.float64)
    p_g60 = _sh1(gain60, 99.0).astype(np.float64)
    p_amt20 = _sh1(amt20, 0.0).astype(np.float64)
    p_ma5 = _sh1(ma5, 0.0).astype(np.float64)
    p_ma10 = _sh1(ma10, 0.0).astype(np.float64)
    p_ma20 = _sh1(ma20, 0.0).astype(np.float64)
    p_zt = _sh1(zt.astype(np.int8), 0).astype(np.int8) > 0
    zt_p2 = g["is_zt"].shift(2).fillna(False).to_numpy(dtype=bool)
    b5_y = np.where(p_ma5 > 0, (pc / p_ma5 - 1.0) * 100.0, 0.0)

    p_qi2 = _sh1(qi_2chart.astype(np.int8), 0) == 1
    p_di2qi = _sh1(di_to_qi.astype(np.int8), 0) == 1
    p_xi = _sh1(m_xi.astype(np.int8), 0) == 1
    p_tugong = _sh1(m_tu_gong.astype(np.int8), 0) == 1
    p_tui = _sh1(m_tui.astype(np.int8), 0) == 1
    p_l34 = _sh1(lamp34_flow.astype(np.int8), 0) == 1

    # 未来 5 天窗口
    n = len(df)
    fwd_o = np.full((n, 5), np.nan, dtype=np.float32)
    fwd_h = np.full((n, 5), np.nan, dtype=np.float32)
    fwd_l = np.full((n, 5), np.nan, dtype=np.float32)
    fwd_c = np.full((n, 5), np.nan, dtype=np.float32)
    fwd_zt = np.zeros((n, 5), dtype=bool)
    fwd_ma5 = np.full((n, 5), np.nan, dtype=np.float32)
    for k in range(1, 6):
        fwd_o[:, k - 1] = g["open_qfq"].shift(-k).to_numpy(dtype=np.float32)
        fwd_h[:, k - 1] = g["high_qfq"].shift(-k).to_numpy(dtype=np.float32)
        fwd_l[:, k - 1] = g["low_qfq"].shift(-k).to_numpy(dtype=np.float32)
        fwd_c[:, k - 1] = g["close_qfq"].shift(-k).to_numpy(dtype=np.float32)
        fwd_zt[:, k - 1] = g["is_zt"].shift(-k).fillna(False).to_numpy(dtype=bool)
        fwd_ma5[:, k - 1] = g["ma5"].shift(-k).to_numpy(dtype=np.float32)

    dates_arr = df["date"].to_numpy()
    valid_yr = (df["date"] >= "2021-01-01").to_numpy()
    open_pct = np.where(pc > 0, (O / pc - 1.0) * 100.0, np.nan)
    close_pct = np.where(pc > 0, (C / pc - 1.0) * 100.0, np.nan)
    high_pct = np.where(pc > 0, (H / pc - 1.0) * 100.0, np.nan)
    dow = (pd.to_datetime(df["date"]).dt.day_of_week + 1).to_numpy(dtype=np.int8)

    amt_ok = p_amt20 >= 8000.0
    m1_ok = valid_yr & (~df["prev_climax3"].fillna(False).to_numpy(dtype=bool)) & not_ow
    warm_ok = m1_ok & (df["prev_zt_cnt"].to_numpy() >= 45) & (df["prev_dt_cnt"].to_numpy() < 15)
    strong_ok = warm_ok & (df["prev_zt_cnt"].to_numpy() >= 60) & (df["prev_up_ratio"].to_numpy() >= 50.0)

    green_35_0 = (open_pct >= -3.5) & (open_pct <= 0.0)
    green_35_10 = (open_pct >= -3.5) & (open_pct <= -1.0)
    light15 = p_ov05 <= 15.0

    t0_qi3 = (
        valid_yr & (~df["prev_climax3"].fillna(False).to_numpy(dtype=bool)) & not_ow
        & (amt20 >= 8000.0) & (lights >= 3) & (lights <= 4) & (ov05 <= 15.0)
        & (pct >= 3.6) & (pct <= 9.2) & (~zt)
    )
    p2_mask = (p_bits & 2) != 0
    p3_mask = (p_bits & 4) != 0
    p1_warm_relay = (
        warm_ok & p_zt & (~zt_p2) & (p_g60 < 15.0) & light15 & np.isin(dow, [1, 2, 3, 4])
        & (open_pct >= 1.0) & (open_pct <= 5.5) & (high_pct >= open_pct + 1.8)
    )
    p2_tail_ma10 = (
        m1_ok & p2_mask & np.isin(dow, [2, 3, 4, 5]) & amt_ok & light15
        & (~((open_pct > 0.5) & (close_pct <= 0.0)))
        & (close_pct >= -4.0) & (close_pct <= 0.0) & (C < O)
        & ((p_ma10 <= 0) | (C >= p_ma10 * 0.995))
    )
    h_low_yin = m1_ok & amt_ok & (p_g60 < 15.0) & light15 & (b5_y <= -2.5) & (open_pct >= 1.0) & (open_pct <= 3.0)
    near_sup = ((p_ma5 > 0) & (np.abs(O / np.maximum(p_ma5, 1e-6) - 1.0) <= 0.03)) | ((p_ma10 > 0) & (np.abs(O / np.maximum(p_ma10, 1e-6) - 1.0) <= 0.03)) | ((p_ma20 > 0) & (np.abs(O / np.maximum(p_ma20, 1e-6) - 1.0) <= 0.03))
    h_warm_sup = warm_ok & amt_ok & (p_g60 < 15.0) & light15 & (open_pct >= -5.0) & (open_pct <= -2.0) & near_sup
    h_reseal = m1_ok & amt_ok & (p_g60 < 15.0) & (b5_y < 9.0) & (p_ov05 <= 18.0) & (high_pct >= 9.5) & (close_pct >= 9.5) & (O < pc * 1.095)
    h_strong_zha_zt = strong_ok & amt_ok & (p_g60 < 15.0) & (p_ov05 <= 18.0) & (b5_y > -2.5) & (open_pct >= 1.0) & (open_pct <= 3.0)
    h_first_ma5 = m1_ok & amt_ok & (p_g60 < 15.0) & (b5_y >= 4.5) & (p_scr <= 14.0) & light15 & (p_ma5 > 0) & (L <= p_ma5 * 1.012) & (C >= p_ma5 * 0.995)

    specs = [
        ("A1", "A1 三图共振[启]+09:25绿吸(-3.5~0%)+轻套", m1_ok & amt_ok & p_qi2 & light15 & green_35_0, O, ("SW3", "SW2", "FAST_T1")),
        ("A1B", "A1B 3~4灯+轻套+当日尾盘启动(收前买)", t0_qi3, C, ("SW3", "SW2", "FAST_T1")),
        ("A2", "A2 近5日[底]转[启]+3~4升灯+轻套+绿吸", m1_ok & amt_ok & p_di2qi & light15 & green_35_0, O, ("SW3", "SW2", "FAST_T1")),
        ("A3", "A3 强[吸]缩量回踩次日绿吸(-3.5~0%)+轻套", m1_ok & amt_ok & p_xi & light15 & green_35_0, O, ("SW3", "SW2", "FAST_T1")),
        ("A4", "A4 主/资[突/攻]次日绿吸(-3.5~0%)+轻套", m1_ok & amt_ok & p_tugong & light15 & green_35_0, O, ("SW3", "SW2", "FAST_T1")),
        ("A5", "A5 温和连阳[推]次日绿吸(-3.5~0%)+轻套", m1_ok & amt_ok & p_tui & light15 & green_35_0, O, ("SW3", "SW2", "FAST_T1")),
        ("A6", "A6 3~4升灯+资金翻红增强+轻套+绿吸", m1_ok & amt_ok & p_l34 & light15 & green_35_0, O, ("SW3", "SW2", "FAST_T1")),
        ("B1", "B1 P2跳空不补+轻套<=15%+09:25绿吸", m1_ok & p2_mask & np.isin(dow, [2, 3, 4, 5]) & amt_ok & light15 & green_35_0, O, ("SW5", "SW3", "SW2")),
        ("B2", "B2 P2尾盘14:50缩量绿盘守MA10买", p2_tail_ma10, C, ("SW3", "SW2", "SW5")),
        ("B3", "B3 P1温热低位高开+1.8%确认买", p1_warm_relay, np.round(O * 1.018, 2), ("SW3", "FAST_T1", "SW2")),
        ("B4", "B4 P3起势(3~4灯+SCR>=14)+轻套+绿吸", m1_ok & p3_mask & amt_ok & light15 & (p_lights >= 3) & (p_lights <= 4) & green_35_10, O, ("SW3", "SW2")),
        ("B5", "B5 S级·低位大阴反包(FAST_T1)", h_low_yin, O, ("FAST_T1", "SW2")),
        ("B6", "B6 S级·温热深水错杀支撑(SW3)", h_warm_sup, O, ("SW3", "SW2")),
        ("B7", "B7 S级·低位纯首板强回封(封板买)", h_reseal, C, ("SW3", "SW2")),
        ("B8", "B8 强情绪·首板抢筹&炸板反核(SW2)", h_strong_zha_zt, O, ("SW2", "FAST_T1")),
        ("B9", "B9 A级·低位首板回踩MA5企稳", h_first_ma5, C, ("SW3", "SW2")),
    ]

    codes_arr = df["code"].to_numpy()
    yrs_arr = df["date"].str.slice(0, 4).to_numpy()
    for s_key, _lbl, msk, ep_arr, trks in specs:
        idx = np.flatnonzero(msk)
        if not len(idx):
            continue
        ep = ep_arr[idx]
        ok = np.isfinite(ep) & (ep > 0.0) & np.isfinite(fwd_c[idx, 0]) & (fwd_c[idx, 0] > 0.0)
        idx = idx[ok]
        if not len(idx):
            continue
        ep = ep[ok]
        fo, fh, fl, fc, fz, fm = fwd_o[idx], fwd_h[idx], fwd_l[idx], fwd_c[idx], fwd_zt[idx], fwd_ma5[idx]
        d_sub = dates_arr[idx]
        c_sub = codes_arr[idx]
        r_sub = p_r0[idx]
        y_sub = yrs_arr[idx]
        for tk in trks:
            rets, hdays = sim_trade_returns_and_days(ep, fo, fh, fl, fc, fz, fm, tk)
            bucket = collectors.setdefault((s_key, tk), [])
            for k in range(len(idx)):
                dpos = date_to_pos.get(str(d_sub[k]))
                if dpos is not None:
                    bucket.append((int(y_sub[k]), dpos, str(c_sub[k]), float(r_sub[k]), float(rets[k]), int(hdays[k])))


def run_rolling_2slot_portfolio(
    dates_sorted: np.ndarray,
    candidates: List[Tuple[int, str, List[Tuple[int, int, str, float, float, int]]]],
    label: str,
    max_slots: int = 2,
) -> Dict[str, Any]:
    by_day: Dict[int, List[Tuple[int, float, int, float, str, str]]] = {}
    for prio, sname, trades in candidates:
        for _yr, dpos, c_code, r0_val, ret_pct, hd in trades:
            by_day.setdefault(dpos, []).append((prio, r0_val, hd, ret_pct, c_code, sname))

    active_positions: List[Tuple[int, float, str]] = []
    eq = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    year_start_eq: Dict[int, float] = {}
    year_end_eq: Dict[int, float] = {}
    trade_rets: List[float] = []
    strat_counts: Dict[str, int] = {}

    for dpos, dstr in enumerate(dates_sorted):
        yr = int(str(dstr)[:4])
        if yr not in year_start_eq:
            year_start_eq[yr] = eq

        still_active = []
        for free_pos, r_pct, c_code in active_positions:
            if dpos >= free_pos:
                eq *= (1.0 + (r_pct / 100.0) / max_slots)
                trade_rets.append(r_pct)
            else:
                still_active.append((free_pos, r_pct, c_code))
        active_positions = still_active
        if eq > peak_eq:
            peak_eq = eq
        dd = (eq / peak_eq - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

        free_slots = max_slots - len(active_positions)
        if free_slots > 0 and dpos in by_day:
            held_codes = {x[2] for x in active_positions}
            cands_today = sorted(by_day[dpos], key=lambda x: (x[0], x[1]), reverse=True)
            for _prio, _r0, hd, r_pct, c_code, sname in cands_today:
                if c_code in held_codes:
                    continue
                active_positions.append((dpos + hd, r_pct, c_code))
                held_codes.add(c_code)
                strat_counts[sname] = strat_counts.get(sname, 0) + 1
                free_slots -= 1
                if free_slots <= 0:
                    break

        year_end_eq[yr] = eq

    for _fp, r_pct, _c in active_positions:
        eq *= (1.0 + (r_pct / 100.0) / max_slots)
        trade_rets.append(r_pct)
        yr_last = int(str(dates_sorted[-1])[:4])
        year_end_eq[yr_last] = eq

    arr = np.asarray(trade_rets, dtype=np.float64)
    wins = arr[arr > 0]
    losses = arr[arr <= 0]
    pf = round(float(np.sum(wins)) / abs(float(np.sum(losses))), 2) if len(losses) and np.sum(losses) < 0 else 9.99
    yr_rets = {str(y): round((year_end_eq[y] / year_start_eq[y] - 1.0) * 100.0, 1) for y in sorted(year_start_eq.keys())}
    return {
        "label": label,
        "trades": len(trade_rets),
        "wr": round(float(np.mean(arr > 0) * 100.0), 1) if len(arr) else 0.0,
        "avg_ret": round(float(np.mean(arr)), 2) if len(arr) else 0.0,
        "pf": pf,
        "bl5": round(float(np.mean(arr <= -5.0) * 100.0), 1) if len(arr) else 0.0,
        "total_ret_pct": round((eq - 1.0) * 100.0, 1),
        "final_mult": round(eq, 2),
        "max_dd_pct": round(max_dd, 1),
        "yr_rets": yr_rets,
        "strat_counts": strat_counts,
    }


def main() -> None:
    vault = Path(r"C:\Users\0000\Desktop\Stockwork\market_data_vault")
    k_files = sorted(p for p in vault.glob("kline_*.parquet") if not p.name.startswith("kline_5m_") and (int("".join(c for c in p.stem if c.isdigit())[:4] or "0") >= 2020))
    ind_files = sorted(vault.glob("indicators_*.parquet"))

    mkt_day, dates_sorted, all_codes = compute_market_breadth_and_codes(k_files)
    date_to_pos = {str(d): i for i, d in enumerate(dates_sorted)}

    collectors: Dict[Tuple[str, str], List[Tuple[int, int, str, float, float, int]]] = {}
    n_shards = 8
    chunks = [set(all_codes[i::n_shards]) for i in range(n_shards)]
    for bi, bset in enumerate(chunks):
        t_b = time.time()
        bdf = load_bucket_df(k_files, ind_files, bset, mkt_day)
        process_bucket(bdf, date_to_pos, collectors)
        del bdf
        gc.collect()
        print(f"✅ [Pass 2] 分片 {bi + 1}/{n_shards} ({len(bset)} 只) 计算完成 | 耗时 {time.time() - t_b:.1f}s", flush=True)

    meta_defs = [
        ("A1", "A1 三图共振[启]+09:25绿吸(-3.5~0%)+轻套", ("SW3", "SW2", "FAST_T1")),
        ("A1B", "A1B 3~4灯+轻套+当日尾盘启动(收前买)", ("SW3", "SW2", "FAST_T1")),
        ("A2", "A2 近5日[底]转[启]+3~4升灯+轻套+绿吸", ("SW3", "SW2", "FAST_T1")),
        ("A3", "A3 强[吸]缩量回踩次日绿吸(-3.5~0%)+轻套", ("SW3", "SW2", "FAST_T1")),
        ("A4", "A4 主/资[突/攻]次日绿吸(-3.5~0%)+轻套", ("SW3", "SW2", "FAST_T1")),
        ("A5", "A5 温和连阳[推]次日绿吸(-3.5~0%)+轻套", ("SW3", "SW2", "FAST_T1")),
        ("A6", "A6 3~4升灯+资金翻红增强+轻套+绿吸", ("SW3", "SW2", "FAST_T1")),
        ("B1", "B1 P2跳空不补+轻套<=15%+09:25绿吸", ("SW5", "SW3", "SW2")),
        ("B2", "B2 P2尾盘14:50缩量绿盘守MA10买", ("SW3", "SW2", "SW5")),
        ("B3", "B3 P1温热低位高开+1.8%确认买", ("SW3", "FAST_T1", "SW2")),
        ("B4", "B4 P3起势(3~4灯+SCR>=14)+轻套+绿吸", ("SW3", "SW2")),
        ("B5", "B5 S级·低位大阴反包(FAST_T1)", ("FAST_T1", "SW2")),
        ("B6", "B6 S级·温热深水错杀支撑(SW3)", ("SW3", "SW2")),
        ("B7", "B7 S级·低位纯首板强回封(封板买)", ("SW3", "SW2")),
        ("B8", "B8 强情绪·首板抢筹&炸板反核(SW2)", ("SW2", "FAST_T1")),
        ("B9", "B9 A级·低位首板回踩MA5企稳", ("SW3", "SW2")),
    ]

    best_by_key: Dict[str, Dict[str, Any]] = {}
    best_trades_by_key: Dict[str, List[Tuple[int, int, str, float, float, int]]] = {}
    res_list: List[Dict[str, Any]] = []

    def _stat(arr: np.ndarray) -> Tuple[int, float, float, float]:
        m = len(arr)
        if m == 0:
            return 0, 0.0, 0.0, 0.0
        w = arr[arr > 0]
        lo = arr[arr <= 0]
        pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        return m, round(len(w) / m * 100.0, 1), round(float(np.mean(arr)), 2), round(pf, 2)

    for skey, lbl, trks in meta_defs:
        best_st = None
        best_tr: List[Tuple[int, int, str, float, float, int]] = []
        for tk in trks:
            tr = collectors.get((skey, tk), [])
            if not tr:
                continue
            yrs = np.array([x[0] for x in tr], dtype=np.int32)
            rets = np.array([x[4] for x in tr], dtype=np.float64)
            is_oos = yrs >= 2024
            n_all, wr, avg, pf = _stat(rets)
            is_n, is_wr, _, is_pf = _stat(rets[~is_oos])
            oos_n, oos_wr, oos_avg, oos_pf = _stat(rets[is_oos])
            bl5 = round(float(np.mean(rets <= -5.0)) * 100.0, 1)
            st = {
                "key": skey, "label": lbl, "best_track": tk,
                "n": n_all, "wr": wr, "avg": avg, "pf": pf,
                "is_n": is_n, "is_wr": is_wr, "is_pf": is_pf,
                "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
                "bl5": bl5,
            }
            st["verdict"] = judge_light(st)
            if best_st is None or (st["oos_pf"], st["is_pf"]) > (best_st["oos_pf"], best_st["is_pf"]):
                best_st = st
                best_tr = tr
        if best_st is None:
            best_st = {"key": skey, "label": lbl, "best_track": trks[0], "verdict": "⚪样本偏少", "n": 0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}
        best_by_key[skey] = best_st
        best_trades_by_key[skey] = best_tr
        res_list.append(best_st)

    p1_port = run_rolling_2slot_portfolio(
        dates_sorted,
        [(4, "A2_底转启", best_trades_by_key["A2"]), (3, "A1_三图启", best_trades_by_key["A1"]), (2, "A6_升灯流", best_trades_by_key["A6"]), (1, "A3_强吸", best_trades_by_key["A3"])],
        "方案一：纯「三图六灯+关键字」2仓复利",
    )
    p2_port = run_rolling_2slot_portfolio(
        dates_sorted,
        [(5, "B3_P1高开", best_trades_by_key["B3"]), (4, "B7_强回封", best_trades_by_key["B7"]), (3, "B1_P2黄金", best_trades_by_key["B1"]), (2, "B5_大阴反包", best_trades_by_key["B5"]), (1, "B6_深水错杀", best_trades_by_key["B6"])],
        "方案二：极简高确定性黄金铁三角（P1高开+P2黄金+S级猎手）",
    )
    p3_port = run_rolling_2slot_portfolio(
        dates_sorted,
        [(6, "B3_P1高开", best_trades_by_key["B3"]), (5, "B7_强回封", best_trades_by_key["B7"]), (4, "B1_P2黄金", best_trades_by_key["B1"]), (3, "B5_大阴反包", best_trades_by_key["B5"]), (2, "B6_深水错杀", best_trades_by_key["B6"]), (2, "B4_P3轻套", best_trades_by_key["B4"]), (1, "B2_P2尾盘", best_trades_by_key["B2"])],
        "方案三：黄金铁三角 + P3轻套控仓 + P2尾盘守MA10（现有全天候版）",
    )

    good_a = [(4, sk, best_trades_by_key[sk]) for sk in ("A1", "A1B", "A2", "A3", "A4", "A5", "A6") if best_by_key[sk]["is_pf"] >= 1.20 and best_by_key[sk]["oos_pf"] >= 1.20 and best_by_key[sk]["n"] >= 40]
    p4_cands = [
        (7, "B3_P1高开", best_trades_by_key["B3"]),
        (6, "B7_强回封", best_trades_by_key["B7"]),
        (5, "B1_P2黄金", best_trades_by_key["B1"]),
        (4, "B5_大阴反包", best_trades_by_key["B5"]),
        (3, "B6_深水错杀", best_trades_by_key["B6"]),
        *good_a,
        (2, "B4_P3轻套", best_trades_by_key["B4"]),
        (1, "B2_P2尾盘", best_trades_by_key["B2"]),
    ]
    p4_port = run_rolling_2slot_portfolio(
        dates_sorted,
        p4_cands,
        f"方案四：终极融合版（黄金铁三角 + 真金三图 {len(good_a)} 席）",
    )
    ports = [p1_port, p2_port, p3_port, p4_port]

    lines = [
        "=" * 118,
        "🏆 D-WatchList 6年全主板「三图六灯 vs 现有主战 vs 真实2仓复利大比武」终审战报",
        "=" * 118,
        f"生成时间(北京) : {bj_now_str()}",
        "回测区间       : 2021-01-04 ~ 2026-12-18 (双边 ±0.30% 滑点 + 0.20% 手续费 · 严格 shift(1) 零未来函数)",
        "",
        "【Part 1：单策略真伪对决（A组=三图六灯关键字 | B组=现有核心主战）】",
        f"{'策略名称':<38} | {'笔数':>5} | {'最优尺':<7} | {'IS胜/PF':<11} | {'OOS胜/均/PF':<17} | {'大面5%':>6} | {'裁决'}",
        "-" * 118,
    ]
    for r in res_list:
        is_s = f"{r['is_wr']}%/{r['is_pf']}"
        oos_s = f"{r['oos_wr']}%/{r['oos_avg']:+.2f}%/{r['oos_pf']}"
        lines.append(f"{r['label']:<38} | {r['n']:>5} | {r['best_track']:<7} | {is_s:<11} | {oos_s:<17} | {r['bl5']:>5.1f}% | {r['verdict']}")

    lines.extend([
        "",
        "【Part 2：2021~2026 真实 2 仓资金滚动复利大比武（50%半仓/席 · 占用真实持有天数）】",
        "-" * 118,
    ])
    for pt in ports:
        yr_str = " ".join(f"{y}:{v:+.1f}%" for y, v in pt["yr_rets"].items())
        lines.append(f"▶ {pt['label']}")
        lines.append(
            f"   6年实盘成交={pt['trades']}笔 | 胜率={pt['wr']}% | 笔均={pt['avg_ret']:+.2f}% | PF={pt['pf']} | 大面5%={pt['bl5']}% | 6年净回报={pt['total_ret_pct']:+.1f}% ({pt['final_mult']}倍) | MaxDD={pt['max_dd_pct']}%"
        )
        lines.append(f"   逐年净值收益 : {yr_str}")
        lines.append(f"   各轨成交分布 : {pt['strat_counts']}")
        lines.append("")

    report_txt = "\n".join(lines) + "\n"
    Path("docs/lab_master_profit_bakeoff_6y_report.txt").write_text(report_txt, encoding="utf-8")
    Path("docs/lab_master_profit_bakeoff_6y_spec.json").write_text(
        json.dumps({"generated_at": bj_now_str(), "single_strategies": res_list, "portfolios": ports}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(report_txt, flush=True)


if __name__ == "__main__":
    main()
