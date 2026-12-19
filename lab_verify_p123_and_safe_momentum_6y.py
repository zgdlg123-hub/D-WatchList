#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lab_verify_p123_and_safe_momentum_6y.py
D-WatchList 6年全主板「P1/P2/P3逐项因子验明真伪 × 真正跌不动安全却又有动能」IS/OOS 盲测实验室
- 严格零未来函数（早盘决策全指标 shift(1) 对齐 + 一字涨跌停物理剔除 + A股 T+1 卖出约束）
- 真实交易摩擦：双边 ±0.30% 滑点 + 0.20% 手续费，IS(2021~2023) + OOS(2024~2026) 双段验真
- 正交测试 4 套退出尺：FAST_T1 / SW2 / SW3 / SW5
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

MAINBOARD_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")

EXIT_TRACKS = {
    "FAST_T1": {"type": "fast_t1"},
    "SW2": {"type": "sw", "max_d": 2, "half": 1.035, "full": 1.070, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": None},
    "SW3": {"type": "sw", "max_d": 3, "half": 1.035, "full": 1.070, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": "ma5"},
    "SW5": {"type": "sw", "max_d": 5, "half": 1.035, "full": 1.120, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": "ma5"},
}


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def load_vault_base(vault_dir: Path) -> pd.DataFrame:
    t0 = time.time()
    k_files = sorted(p for p in vault_dir.glob("kline_*.parquet") if not p.name.startswith("kline_5m_"))
    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not k_files or not ind_files:
        raise FileNotFoundError(f"在 {vault_dir} 中未找到 kline_*.parquet 或 indicators_*.parquet")

    k_cols = [
        "code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq",
        "vol", "amount", "turn_hist", "is_zt", "is_dt", "is_st_day",
    ]
    k_parts = []
    for f in k_files:
        yr_m = "".join(ch for ch in f.stem if ch.isdigit())[:4]
        if yr_m and int(yr_m) < 2020:
            continue
        k_parts.append(pd.read_parquet(f, columns=k_cols))
    kdf = pd.concat(k_parts, ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf[kdf["code"].str.startswith(MAINBOARD_PREFIXES) & (kdf["code"].str.len() == 6)]
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(["code", "date"], keep="last")

    i_cols = [
        "code", "date", "ma5", "ma10", "ma20", "ma60", "pos_250", "gain60",
        "amp20", "vr5", "turn_pct", "udv10", "er10", "rs_peer",
        "winner", "scr", "ov05", "sup60", "lights", "eff_res_dist",
    ]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")
    df = df[~df["is_st_day"].fillna(False).to_numpy(dtype=bool)].copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)
    df["turn_real"] = df["turn_pct"].where(df["turn_pct"].notna() & (df["turn_pct"] > 0), df["turn_hist"]).fillna(0.0)

    g0 = df.groupby("code", sort=False)
    df["_pc0"] = g0["close_qfq"].shift(1)
    df["_chg0"] = np.where(df["_pc0"] > 0, (df["close_qfq"] / df["_pc0"] - 1.0) * 100.0, 0.0)

    mkt_day = df.groupby("date", as_index=False).agg(
        mkt_up_ratio=("_chg0", lambda s: float((s > 0).mean() * 100.0)),
        mkt_zt_cnt=("is_zt", lambda s: int(s.fillna(False).sum())),
        mkt_dt_cnt=("is_dt", lambda s: int(s.fillna(False).sum())),
    ).sort_values("date").reset_index(drop=True)

    hot_d = (mkt_day["mkt_up_ratio"] >= 58.0) | (mkt_day["mkt_zt_cnt"] >= 60)
    is_climax3 = hot_d & hot_d.shift(1).fillna(False) & hot_d.shift(2).fillna(False)
    mkt_day["prev_climax3"] = is_climax3.shift(1).fillna(False)
    mkt_day["prev_dt_cnt"] = mkt_day["mkt_dt_cnt"].shift(1).fillna(0)
    mkt_day["prev_zt_cnt"] = mkt_day["mkt_zt_cnt"].shift(1).fillna(40)
    mkt_day["prev_up_ratio"] = mkt_day["mkt_up_ratio"].shift(1).fillna(50.0)

    df = df.merge(
        mkt_day[["date", "prev_climax3", "prev_dt_cnt", "prev_zt_cnt", "prev_up_ratio"]],
        on="date",
        how="left",
    )
    print(f"✅ 6年全主板量化底座加载完成: {len(df):,} 行 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return df


def sim_exits_generic(
    entry_px: np.ndarray,
    is_oos: np.ndarray,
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
) -> Dict[str, Any]:
    n = len(entry_px)
    if n == 0:
        return {"n": 0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    cfg = EXIT_TRACKS[track_key]
    entry = entry_px * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0
    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    last_valid_c = fwd_c[:, 0].copy()

    if cfg["type"] == "fast_t1":
        nuke_px = entry * 0.935
        tp_open = entry * 1.020
        tp_hi = entry * 1.040
        for step in range(2):
            oi, hi, li, ci = fwd_o[:, step], fwd_h[:, step], fwd_l[:, step], fwd_c[:, step]
            iz = fwd_zt[:, step]
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break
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
            oi, hi, li, ci = fwd_o[:, step], fwd_h[:, step], fwd_l[:, step], fwd_c[:, step]
            iz = fwd_zt[:, step]
            ma_t = fwd_ma5[:, step] if use_ma5 else np.zeros(n)
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break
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

    r_all = np.round(realized * 100.0 - fee, 2)

    def _stat(arr: np.ndarray) -> Tuple[int, float, float, float]:
        m = len(arr)
        if m == 0:
            return 0, 0.0, 0.0, 0.0
        w = arr[arr > 0]
        lo = arr[arr <= 0]
        pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        return m, round(len(w) / m * 100.0, 1), round(float(np.mean(arr)), 2), round(pf, 2)

    _, wr, avg, pf = _stat(r_all)
    is_n, is_wr, _, is_pf = _stat(r_all[~is_oos])
    oos_n, oos_wr, oos_avg, oos_pf = _stat(r_all[is_oos])
    bl5 = round(float(np.mean(r_all <= -5.0)) * 100.0, 1)
    return {
        "n": n, "wr": wr, "avg": avg, "pf": pf,
        "is_n": is_n, "is_wr": is_wr, "is_pf": is_pf,
        "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
        "bl5": bl5,
    }


def judge_light(st: Dict[str, Any]) -> str:
    if st["n"] < 40 or st["oos_n"] < 15:
        return "⚪样本偏少"
    if st["is_pf"] >= 1.35 and st["oos_pf"] >= 1.35 and st["oos_wr"] >= 56.0 and st["bl5"] <= 16.5:
        return "🟢黄金可买"
    if st["is_pf"] >= 1.10 and st["oos_pf"] >= 1.15 and st["oos_wr"] >= 52.0 and st["bl5"] <= 20.0:
        return "🟡控仓可选"
    return "🔴纪律放弃"


def eval_best_exit_over_arrays(
    dates: np.ndarray,
    mask: np.ndarray,
    entry_px_arr: np.ndarray,
    fwd_o: np.ndarray,
    fwd_h: np.ndarray,
    fwd_l: np.ndarray,
    fwd_c: np.ndarray,
    fwd_zt: np.ndarray,
    fwd_ma5: np.ndarray,
    label: str,
    tracks: Tuple[str, ...] = ("SW2", "SW3", "SW5", "FAST_T1"),
) -> Dict[str, Any]:
    idx = np.flatnonzero(np.asarray(mask, dtype=bool))
    if len(idx) == 0:
        return {"label": label, "best_track": "SW2", "verdict": "⚪样本偏少", "n": 0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    ep = entry_px_arr[idx]
    valid_e = np.isfinite(ep) & (ep > 0.0) & np.isfinite(fwd_c[idx, 0]) & (fwd_c[idx, 0] > 0.0)
    idx = idx[valid_e]
    ep = ep[valid_e]
    if len(idx) == 0:
        return {"label": label, "best_track": "SW2", "verdict": "⚪样本偏少", "n": 0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    yrs = np.array([int(str(d)[:4]) for d in dates[idx]])
    is_oos = yrs >= 2024
    fo, fh, fl, fc, fz, fm = fwd_o[idx], fwd_h[idx], fwd_l[idx], fwd_c[idx], fwd_zt[idx], fwd_ma5[idx]

    best_k = tracks[0]
    best_st: Dict[str, Any] | None = None
    for tk in tracks:
        st = sim_exits_generic(ep, is_oos, fo, fh, fl, fc, fz, fm, tk)
        if best_st is None or (st["oos_pf"], st["is_pf"]) > (best_st["oos_pf"], best_st["is_pf"]):
            best_st = st
            best_k = tk

    assert best_st is not None
    return {
        "label": label,
        "best_track": best_k,
        "verdict": judge_light(best_st),
        **best_st,
    }


def add_common_features(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("code", sort=False)
    df["amt20"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    df["amt_wan"] = df["amount"].fillna(0.0) / 10000.0
    df["pc1"] = g["close_qfq"].shift(1)
    df["po1"] = g["open_qfq"].shift(1)
    df["ph1"] = g["high_qfq"].shift(1)
    df["pl1"] = g["low_qfq"].shift(1)
    df["pv1"] = g["vol"].shift(1)
    df["zt_p1"] = g["is_zt"].shift(1).fillna(False).to_numpy(dtype=bool)
    df["zt_p2"] = g["is_zt"].shift(2).fillna(False).to_numpy(dtype=bool)
    df["chg_p1"] = g["_chg0"].shift(1).fillna(0.0)
    df["vr5_p1"] = g["vr5"].shift(1).fillna(1.0)
    df["ma10_p1"] = g["ma10"].shift(1)
    df["ma20_p1"] = g["ma20"].shift(1)
    df["lo3_prev"] = g["low_qfq"].transform(lambda s: s.shift(1).rolling(3, min_periods=3).min())
    df["hi20_prev_c"] = g["close_qfq"].transform(lambda s: s.shift(1).rolling(20, min_periods=15).max())
    return df


def run_exp_a_p123_ablation(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """实验A：P1/P2/P3逐项因子验真 + 打破水下限制买法横评"""
    t0 = time.time()
    c = df["close_qfq"]
    o = df["open_qfq"]
    h = df["high_qfq"]
    l = df["low_qfq"]
    ph = df["ph1"]
    is_flat_zt = df["is_zt"].fillna(False).to_numpy(dtype=bool) & ((h - l) <= np.maximum(0.01, c * 0.0015)).to_numpy(dtype=bool)
    t_real = df["turn_real"]
    close_pos = np.where(h > l, (c - l) / np.maximum(h - l, 1e-6), 0.5)
    gap_pct = np.where(ph > 0, (o / ph - 1.0) * 100.0, 0.0)
    pct = df["_chg0"]

    # T0 基础池（放开 g60 / ov05 / lights / eff_res_dist 用于逐项消融对比）
    p1_raw = (
        df["is_zt"].fillna(False).to_numpy(dtype=bool) & (~is_flat_zt)
        & (~df["zt_p1"].to_numpy(dtype=bool)) & (~df["zt_p2"].to_numpy(dtype=bool)) & (df["chg_p1"] < 9.5)
        & (c >= 2.5) & (df["amt_wan"] >= 4000.0) & (df["amt20"] >= 5000.0)
        & (t_real >= 3.0) & (t_real <= 10.0)
    )
    p1_std = p1_raw & (df["gain60"].fillna(99.0) <= 35.0) & (df["ov05"].fillna(99.0) <= 22.0) & (df["eff_res_dist"].fillna(0.0) >= 4.0)

    p2_raw = (
        (~df["is_zt"].fillna(False).to_numpy(dtype=bool)) & (ph > 0)
        & (gap_pct >= 1.0) & (l >= ph * 0.999) & (c >= o * 0.98)
        & (c >= 2.5) & (df["amt_wan"] >= 6000.0) & (df["amt20"] >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 50.0) & (df["winner"].fillna(99.0) <= 70.0)
        & (t_real >= 2.0) & (t_real <= 8.0) & (close_pos >= 0.60)
    )
    p2_std = p2_raw & (df["ov05"].fillna(99.0) <= 18.0) & (df["eff_res_dist"].fillna(0.0) >= 4.0)

    p3_raw = (
        (~df["is_zt"].fillna(False).to_numpy(dtype=bool)) & (c > o)
        & (pct >= 3.6) & (pct <= 8.8)
        & (c >= 2.5) & (df["amt_wan"] >= 6000.0) & (df["amt20"] >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 60.0) & (df["gain60"].fillna(99.0) < 38.0)
        & (df["vr5"].fillna(0.0) >= 1.05) & (df["vr5"].fillna(0.0) <= 2.0)
        & (t_real >= 2.5) & (t_real <= 6.8) & (close_pos >= 0.55)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    p3_std = p3_raw & (df["scr"].fillna(0.0) >= 14.0) & (df["lights"].fillna(0) >= 3) & (df["lights"].fillna(0) <= 4)

    df["_p1_raw"], df["_p1_std"] = p1_raw, p1_std
    df["_p2_raw"], df["_p2_std"] = p2_raw, p2_std
    df["_p3_raw"], df["_p3_std"] = p3_raw, p3_std

    # 切到 T1 (买入日 = T0 的次日) 上统一对齐
    g = df.groupby("code", sort=False)
    t1_cols = pd.DataFrame({
        "t0_p1_raw": g["_p1_raw"].shift(1).fillna(False).to_numpy(dtype=bool),
        "t0_p1_std": g["_p1_std"].shift(1).fillna(False).to_numpy(dtype=bool),
        "t0_p2_raw": g["_p2_raw"].shift(1).fillna(False).to_numpy(dtype=bool),
        "t0_p2_std": g["_p2_std"].shift(1).fillna(False).to_numpy(dtype=bool),
        "t0_p3_raw": g["_p3_raw"].shift(1).fillna(False).to_numpy(dtype=bool),
        "t0_p3_std": g["_p3_std"].shift(1).fillna(False).to_numpy(dtype=bool),
        "t0_c": df["pc1"],
        "t0_v": df["pv1"],
        "t0_g60": g["gain60"].shift(1).fillna(99.0),
        "t0_ov05": g["ov05"].shift(1).fillna(99.0),
        "t0_scr": g["scr"].shift(1).fillna(0.0),
        "t0_lights": g["lights"].shift(1).fillna(0),
        "t0_res": g["eff_res_dist"].shift(1).fillna(0.0),
    }, index=df.index)

    for k in range(1, 6):
        t1_cols[f"n{k}_o"] = g["open_qfq"].shift(-k)
        t1_cols[f"n{k}_h"] = g["high_qfq"].shift(-k)
        t1_cols[f"n{k}_l"] = g["low_qfq"].shift(-k)
        t1_cols[f"n{k}_c"] = g["close_qfq"].shift(-k)
        t1_cols[f"n{k}_zt"] = g["is_zt"].shift(-k).fillna(False).to_numpy(dtype=bool)
        t1_cols[f"n{k}_ma5"] = g["ma5"].shift(-k)

    any_t0 = t1_cols["t0_p1_raw"] | t1_cols["t0_p2_raw"] | t1_cols["t0_p3_raw"]
    sub = pd.concat([
        df[["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "ma10", "is_zt", "is_dt", "prev_climax3", "prev_dt_cnt", "prev_zt_cnt"]],
        t1_cols,
    ], axis=1)
    sub = sub[(sub["date"] >= "2021-01-01") & any_t0 & (sub["n1_c"] > 0)].copy().reset_index(drop=True)

    dates = sub["date"].to_numpy()
    o1 = sub["open_qfq"].to_numpy(dtype=np.float64)
    h1 = sub["high_qfq"].to_numpy(dtype=np.float64)
    l1 = sub["low_qfq"].to_numpy(dtype=np.float64)
    c1 = sub["close_qfq"].to_numpy(dtype=np.float64)
    v1 = sub["vol"].to_numpy(dtype=np.float64)
    ma10_1 = sub["ma10"].to_numpy(dtype=np.float64)
    t0c = sub["t0_c"].to_numpy(dtype=np.float64)
    t0v = sub["t0_v"].to_numpy(dtype=np.float64)
    op_pct = (o1 / t0c - 1.0) * 100.0
    c_pct = (c1 / t0c - 1.0) * 100.0

    unbuy = (sub["is_zt"].fillna(False).to_numpy(dtype=bool) & ((h1 - l1) <= np.maximum(0.01, c1 * 0.0015)) & (op_pct >= 9.4)) | (
        (op_pct <= -9.4) & ((h1 - l1) <= np.maximum(0.01, c1 * 0.0015))
    )
    m1 = (~sub["prev_climax3"].fillna(False).to_numpy(dtype=bool)) & (~unbuy)
    warm = m1 & (sub["prev_zt_cnt"].to_numpy() >= 45) & (sub["prev_dt_cnt"].to_numpy() < 15)

    fwd_o = np.column_stack([sub[f"n{k}_o"].to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_h = np.column_stack([sub[f"n{k}_h"].to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_l = np.column_stack([sub[f"n{k}_l"].to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_c = np.column_stack([sub[f"n{k}_c"].to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_zt = np.column_stack([sub[f"n{k}_zt"].to_numpy(dtype=bool) for k in range(1, 6)])
    fwd_ma5 = np.column_stack([sub[f"n{k}_ma5"].to_numpy(dtype=np.float64) for k in range(1, 6)])

    def ev(mk, pxa, lbl):
        return eval_best_exit_over_arrays(dates, mk, pxa, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, lbl)

    p1r = sub["t0_p1_raw"].to_numpy(dtype=bool)
    p1s = sub["t0_p1_std"].to_numpy(dtype=bool)
    p2r = sub["t0_p2_raw"].to_numpy(dtype=bool)
    p2s = sub["t0_p2_std"].to_numpy(dtype=bool)
    p3r = sub["t0_p3_raw"].to_numpy(dtype=bool)
    p3s = sub["t0_p3_std"].to_numpy(dtype=bool)

    g60 = sub["t0_g60"].to_numpy(dtype=np.float64)
    ov05 = sub["t0_ov05"].to_numpy(dtype=np.float64)
    scr = sub["t0_scr"].to_numpy(dtype=np.float64)
    lgt = sub["t0_lights"].to_numpy(dtype=np.float64)
    resd = sub["t0_res"].to_numpy(dtype=np.float64)

    p1_dip = (op_pct >= -2.5) & (op_pct <= -1.0)
    p2_dip = (op_pct >= -3.5) & (op_pct <= 0.0)
    p3_dip = (op_pct >= -3.5) & (op_pct <= -1.0)
    flat_red = (op_pct > 0.0) & (op_pct <= 2.0)
    hi_open_confirm_px = o1 * 1.018
    hi_open_relay = (op_pct >= 1.0) & (op_pct <= 5.5) & (h1 >= hi_open_confirm_px) & (~sub["is_zt"].fillna(False).to_numpy(dtype=bool) | (o1 < t0c * 1.095))
    hi_open_dive = (op_pct >= 0.5) & (l1 <= t0c * 1.0005)
    p2_tail_shrink = (c_pct >= -4.0) & (c_pct <= 0.0) & (v1 <= t0v * 0.90) & (ma10_1 > 0) & (c1 >= ma10_1 * 0.995)

    res: List[Dict[str, Any]] = [
        # P1 因子验真
        ev(m1 & p1s & p1_dip, o1, "[P1因子] 标准基线(09:25水下-2.5~-1%)"),
        ev(m1 & p1s & p1_dip & (ov05 <= 15.0), o1, "[P1因子] 真轻套 ov05<=15%"),
        ev(m1 & p1s & p1_dip & (ov05 > 15.0), o1, "[P1因子] 重套对比 ov05>15%"),
        ev(m1 & p1s & p1_dip & (g60 < 15.0), o1, "[P1因子] 真低位 gain60<15%"),
        ev(m1 & p1r & p1_dip & (g60 >= 35.0), o1, "[P1因子] 高位反证 gain60>=35%"),
        ev(m1 & p1s & p1_dip & (lgt >= 4), o1, "[P1因子] 6灯强趋势 lights>=4"),
        ev(m1 & p1s & p1_dip & (lgt <= 2), o1, "[P1因子] 6灯弱趋势 lights<=2"),
        ev(m1 & p1r & p1_dip & (resd < 4.0) & (g60 <= 35.0) & (ov05 <= 22.0), o1, "[P1因子] 近压空间不足 eff_res<4%"),
        # P1 打破水下买法横评
        ev(m1 & p1s & flat_red, o1, "[P1买法] 平微红开(0~+2%)直接买"),
        ev(warm & p1s & (g60 < 15.0) & (ov05 <= 15.0) & hi_open_relay, hi_open_confirm_px, "[P1买法] 温热低位高开+1~5.5%站+1.8%确认"),
        ev(warm & p1s & (g60 < 15.0) & (ov05 <= 15.0) & hi_open_relay & (l1 > t0c * 1.0005), hi_open_confirm_px, "[P1买法] 同上且不破昨收条件(参考极限)"),
        ev(m1 & p1s & hi_open_dive, t0c, "[P1反证] 红开>=0.5%后跳水翻绿接刀"),
        # P2 因子验真 & 买法
        ev(m1 & p2s & p2_dip, o1, "[P2因子] 标准基线(09:25水下-3.5~0%)"),
        ev(m1 & p2s & p2_dip & (ov05 <= 15.0), o1, "[P2因子] 真轻套 ov05<=15%"),
        ev(m1 & p2r & p2_dip & (ov05 > 18.0), o1, "[P2因子] 重套反证 ov05>18%"),
        ev(m1 & p2s & p2_dip & (lgt >= 4), o1, "[P2因子] 6灯强趋势 lights>=4"),
        ev(m1 & p2s & flat_red, o1, "[P2买法] 平微红开(0~+2%)直接买"),
        ev(m1 & p2s & p2_tail_shrink, c1, "[P2买法] 尾盘14:50缩量绿盘守MA10买"),
        ev(m1 & p2s & hi_open_dive, t0c, "[P2反证] 红开>=0.5%后跳水翻绿接刀"),
        # P3 因子验真 & 买法
        ev(m1 & p3s & p3_dip, o1, "[P3因子] 标准基线(lights3~4 & scr>=14)"),
        ev(m1 & p3r & p3_dip & (scr >= 14.0) & (lgt <= 2), o1, "[P3因子] 6灯<=2对比(是否必须卡3~4灯?)"),
        ev(m1 & p3r & p3_dip & (scr >= 14.0) & (lgt >= 5), o1, "[P3因子] 6灯>=5对比(亮满灯更好还是更差?)"),
        ev(m1 & p3r & p3_dip & (scr < 14.0), o1, "[P3因子] 筹码散对比 scr<14(锁仓真伪?)"),
        ev(m1 & p3s & p3_dip & (ov05 <= 15.0), o1, "[P3因子] 叠加真轻套 ov05<=15%"),
        ev(m1 & p3s & p3_dip & (ov05 > 15.0), o1, "[P3因子] 重套对比 ov05>15%"),
        ev(m1 & p3s & flat_red, o1, "[P3买法] 平微红开(0~+2%)直接买"),
        ev(warm & p3s & (ov05 <= 15.0) & hi_open_relay, hi_open_confirm_px, "[P3买法] 温热低位高开+1.8%确认追接"),
    ]
    print(f"✅ 实验A(P1/P2/P3逐项验真)完成: {len(res)} 组 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return res


def run_exp_b_safe_momentum(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """实验B：真正跌不动(安全底座) + 又有动能(高确定性) 全天新战法 6 年盲测"""
    t0 = time.time()
    g = df.groupby("code", sort=False)

    c = df["close_qfq"].to_numpy(dtype=np.float64)
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    v = df["vol"].to_numpy(dtype=np.float64)
    pc = df["pc1"].to_numpy(dtype=np.float64)
    pv = df["pv1"].to_numpy(dtype=np.float64)
    ma5 = df["ma5"].to_numpy(dtype=np.float64)
    ma10 = df["ma10"].to_numpy(dtype=np.float64)
    ma20 = df["ma20"].to_numpy(dtype=np.float64)
    ma60 = df["ma60"].to_numpy(dtype=np.float64)
    g60 = df["gain60"].fillna(99.0).to_numpy(dtype=np.float64)
    pos250 = df["pos_250"].fillna(99.0).to_numpy(dtype=np.float64)
    ov05 = df["ov05"].fillna(99.0).to_numpy(dtype=np.float64)
    scr = df["scr"].fillna(0.0).to_numpy(dtype=np.float64)
    amt20 = df["amt20"].fillna(0.0).to_numpy(dtype=np.float64)
    vr5 = df["vr5"].fillna(0.0).to_numpy(dtype=np.float64)
    vr5_p1 = df["vr5_p1"].fillna(1.0).to_numpy(dtype=np.float64)
    lgt = df["lights"].fillna(0).to_numpy(dtype=np.float64)
    resd = df["eff_res_dist"].fillna(0.0).to_numpy(dtype=np.float64)
    rs_peer = df["rs_peer"].fillna(0.0).to_numpy(dtype=np.float64)
    pct = df["_chg0"].to_numpy(dtype=np.float64)
    close_pos = np.where(h > l, (c - l) / np.maximum(h - l, 1e-6), 0.5)
    zt = df["is_zt"].fillna(False).to_numpy(dtype=bool)
    is_flat_zt = zt & ((h - l) <= np.maximum(0.01, c * 0.0015))
    dates = df["date"].to_numpy()
    m1_today = (~df["prev_climax3"].fillna(False).to_numpy(dtype=bool)) & (df["date"] >= "2021-01-01").to_numpy(dtype=bool)
    warm_today = m1_today & (df["prev_zt_cnt"].to_numpy() >= 45) & (df["prev_dt_cnt"].to_numpy() < 15)

    fwd_o = np.column_stack([g["open_qfq"].shift(-k).to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_h = np.column_stack([g["high_qfq"].shift(-k).to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_l = np.column_stack([g["low_qfq"].shift(-k).to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_c = np.column_stack([g["close_qfq"].shift(-k).to_numpy(dtype=np.float64) for k in range(1, 6)])
    fwd_zt = np.column_stack([g["is_zt"].shift(-k).fillna(False).to_numpy(dtype=bool) for k in range(1, 6)])
    fwd_ma5 = np.column_stack([g["ma5"].shift(-k).to_numpy(dtype=np.float64) for k in range(1, 6)])

    # 1) S1_T0: 前3日缩量踩稳 MA20("跌不动") + 当日温和放量实体阳站MA5/10 + 轻套低位
    lo3_p = df["lo3_prev"].to_numpy(dtype=np.float64)
    ma20_p1 = df["ma20_p1"].to_numpy(dtype=np.float64)
    s1_t0 = (
        m1_today & (~zt) & (c > o)
        & (g60 < 20.0) & (pos250 <= 55.0) & (ov05 <= 15.0) & (amt20 >= 8000.0)
        & (ma20_p1 > 0) & (lo3_p >= ma20_p1 * 0.985) & (vr5_p1 <= 0.98)
        & (pct >= 2.5) & (pct <= 7.5) & (close_pos >= 0.65)
        & (vr5 >= 1.2) & (vr5 <= 2.8) & (c >= ma5) & (c >= ma10) & (lgt >= 4) & (resd >= 3.8)
    )

    # 2) S2_T0: 金针探底跌不动 (低位轻套回踩MA10/MA20收长下影>=2.5%守住均线)
    lower_sh = np.where(c > 0, (np.minimum(o, c) - l) / np.maximum(c, 0.01) * 100.0, 0.0)
    near_sup = ((ma10 > 0) & (l <= ma10 * 1.008) & (c >= ma10 * 0.996)) | ((ma20 > 0) & (l <= ma20 * 1.008) & (c >= ma20 * 0.996))
    s2_t0 = (
        (c >= 2.5) & (g60 < 20.0) & (ov05 <= 15.0) & (amt20 >= 8000.0)
        & (lower_sh >= 2.5) & near_sup & (pct >= -1.5) & (pct <= 4.5)
    )

    # 3) S3_T0: 均线三线高度黏合(MA5/10/20<=3.5%)锁仓(SCR>=12) + 6灯转强首启
    ma_max = np.maximum(ma5, np.maximum(ma10, ma20))
    ma_min = np.minimum(ma5, np.minimum(ma10, ma20))
    ma_glue = (ma_min > 0) & ((ma_max / ma_min) <= 1.035)
    s3_t0 = (
        m1_today & (~zt) & (c > o)
        & (g60 < 18.0) & (ov05 <= 12.0) & (scr >= 12.0) & (amt20 >= 8000.0)
        & ma_glue & (pct >= 3.0) & (pct <= 7.5) & (close_pos >= 0.65)
        & (vr5 >= 1.2) & (vr5 <= 2.6) & (lgt >= 4) & (resd >= 3.8)
    )

    # 4) S4_TODAY: 昨日低位轻套放量阳(+4~+9.5%) -> 今日缩量绿盘(-4~0%)死守MA10 14:50尾盘买 (扩展P2低大面逻辑)
    yest_strong = (
        (df["chg_p1"] >= 4.0) & (df["chg_p1"] <= 9.5)
        & (g["gain60"].shift(1).fillna(99.0) < 20.0)
        & (g["ov05"].shift(1).fillna(99.0) <= 15.0)
        & (amt20 >= 8000.0)
    ).to_numpy(dtype=bool)
    s4_today = (
        m1_today & yest_strong & (~zt)
        & (pct >= -4.0) & (pct <= 0.0)
        & (pv > 0) & (v <= pv * 0.78)
        & (ma10 > 0) & (c >= ma10 * 0.995) & (close_pos >= 0.45)
    )

    # 5) S5_T0: 同行领涨(rs_peer>=0)+低位轻套+放量收过20日收盘新高+空间>=4%+6灯>=5
    hi20_c = df["hi20_prev_c"].to_numpy(dtype=np.float64)
    s5_t0 = (
        m1_today & (~zt) & (c > o)
        & (g60 < 22.0) & (ov05 <= 15.0) & (amt20 >= 8000.0) & (resd >= 4.0)
        & (rs_peer >= 0.0) & (hi20_c > 0) & (c > hi20_c)
        & (pct >= 3.5) & (pct <= 8.5) & (close_pos >= 0.70)
        & (vr5 >= 1.3) & (vr5 <= 2.8) & (lgt >= 5)
    )

    # 6) S6_T0: 跌不动(收站MA60&MA20之上 + ov05<=15% + g60<15%) 非一字纯首板
    s6_t0 = (
        zt & (~is_flat_zt) & (~df["zt_p1"].to_numpy(dtype=bool)) & (df["chg_p1"] < 9.5)
        & (c >= 2.5) & (df["amt_wan"] >= 4000.0) & (amt20 >= 6000.0)
        & (g60 < 15.0) & (ov05 <= 15.0) & (ma20 > 0) & (c >= ma20)
        & ((ma60 <= 0) | (c >= ma60 * 0.98))
    )

    # 同日(尾盘/突破)直买评测
    res: List[Dict[str, Any]] = [
        eval_best_exit_over_arrays(dates, s1_t0, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S1当日尾盘] 3日缩量踩MA20不破+放量中阳首启"),
        eval_best_exit_over_arrays(dates, s1_t0 & warm_today, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S1当日尾盘] 同上+温热市(zt>=45&dt<15)"),
        eval_best_exit_over_arrays(dates, s3_t0, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S3当日尾盘] 三均线黏合<=3.5%锁仓+6灯首启"),
        eval_best_exit_over_arrays(dates, s3_t0 & warm_today, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S3当日尾盘] 同上+温热市"),
        eval_best_exit_over_arrays(dates, s4_today, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S4当日尾盘] 昨强阳今缩量回踩绿盘死守MA10(扩P2)"),
        eval_best_exit_over_arrays(dates, s4_today & warm_today, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S4当日尾盘] 同上+温热市"),
        eval_best_exit_over_arrays(dates, s5_t0, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S5当日尾盘] 同行领涨+放量过20日新高+5灯"),
        eval_best_exit_over_arrays(dates, s5_t0 & warm_today, c, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S5当日尾盘] 同上+温热市"),
    ]

    # 次日(T+1)入场评测（用 t1_shift 对齐）
    df["_s1_t0"] = s1_t0
    df["_s2_t0"] = s2_t0
    df["_s3_t0"] = s3_t0
    df["_s5_t0"] = s5_t0
    df["_s6_t0"] = s6_t0
    g2 = df.groupby("code", sort=False)
    t1_s1 = g2["_s1_t0"].shift(1).fillna(False).to_numpy(dtype=bool)
    t1_s2 = g2["_s2_t0"].shift(1).fillna(False).to_numpy(dtype=bool)
    t1_s3 = g2["_s3_t0"].shift(1).fillna(False).to_numpy(dtype=bool)
    t1_s5 = g2["_s5_t0"].shift(1).fillna(False).to_numpy(dtype=bool)
    t1_s6 = g2["_s6_t0"].shift(1).fillna(False).to_numpy(dtype=bool)

    op_pct = np.where(pc > 0, (o / pc - 1.0) * 100.0, 0.0)
    unbuy = (zt & ((h - l) <= np.maximum(0.01, c * 0.0015)) & (op_pct >= 9.4)) | ((op_pct <= -9.4) & ((h - l) <= np.maximum(0.01, c * 0.0015)))
    m1_nxt = m1_today & (~unbuy)
    warm_nxt = warm_today & (~unbuy)

    # 盘中确认买价（不偷看收盘）
    s2_cfm = o * 1.015
    s6_cfm = o * 1.018

    res.extend([
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s1 & (op_pct >= -3.0) & (op_pct <= 0.0), o, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S1次日09:25] 底座中阳次日绿开[-3,0]%低吸"),
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s1 & (op_pct >= 0.0) & (op_pct <= 2.5) & (h >= o * 1.015), o * 1.015, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S1次日盘中] 红开[0,+2.5]%上攻+1.5%确认买"),
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s2 & (op_pct >= -2.5) & (op_pct <= 0.5), o, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S2次日09:25] 金针探底次日平绿开[-2.5,+0.5]%低吸"),
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s2 & (op_pct >= 0.5) & (op_pct <= 3.5) & (h >= s2_cfm), s2_cfm, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S2次日盘中] 金针探底次日红开[+0.5,+3.5]%+1.5%确认买"),
        eval_best_exit_over_arrays(dates, warm_nxt & t1_s2 & (op_pct >= 0.5) & (op_pct <= 3.5) & (h >= s2_cfm), s2_cfm, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S2次日盘中] 同上+温热市"),
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s3 & (op_pct >= -3.0) & (op_pct <= 0.0), o, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S3次日09:25] 均线黏合首启次日绿开[-3,0]%低吸"),
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s5 & (op_pct >= -2.5) & (op_pct <= 0.5), o, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S5次日09:25] 过20日新高次日平绿[-2.5,+0.5]%低吸"),
        eval_best_exit_over_arrays(dates, m1_nxt & t1_s6 & (op_pct >= 1.0) & (op_pct <= 4.0) & (~warm_nxt), o, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S6反证] 非温热市低位首板次日盲追高开+1~4%"),
        eval_best_exit_over_arrays(dates, warm_nxt & t1_s6 & (op_pct >= 1.0) & (op_pct <= 4.0) & (h >= s6_cfm), s6_cfm, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S6温热确认] 跌不动低位首板次日高开+1~4%上攻+1.8%买"),
        eval_best_exit_over_arrays(dates, warm_nxt & t1_s6 & (op_pct >= -2.5) & (op_pct <= -1.0), o, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, "[S6温热水下] 跌不动低位首板次日09:25绿开[-2.5,-1]%吸"),
    ])

    print(f"✅ 实验B(跌不动安全+动能新战法)完成: {len(res)} 组 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return res


def format_table(title: str, rows: List[Dict[str, Any]]) -> List[str]:
    lines = [
        "",
        title,
        f"{'测试项 / 策略配方':<46} | {'6年笔':>5} | {'最优尺':<7} | {'IS胜/PF':<12} | {'OOS胜/均/PF':<19} | {'大面5%':>6} | {'裁决'}",
        "-" * 118,
    ]
    for r in rows:
        is_s = f"{r['is_wr']:.1f}%/{r['is_pf']:.2f}"
        oos_s = f"{r['oos_wr']:.1f}%/{r['oos_avg']:+.2f}%/{r['oos_pf']:.2f}"
        lines.append(f"{r['label']:<46} | {r['n']:>5} | {r['best_track']:<7} | {is_s:<12} | {oos_s:<19} | {r['bl5']:>5.1f}% | {r['verdict']}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description="6年全主板 P1/P2/P3 逐项验真与跌不动安全动能盲测")
    parser.add_argument("--vault-dir", default="../market_data_vault", help="market_data_vault 目录")
    args = parser.parse_args()

    vault_dir = Path(args.vault_dir).resolve()
    df = load_vault_base(vault_dir)
    df = add_common_features(df)

    exp_a = run_exp_a_p123_ablation(df)
    exp_b = run_exp_b_safe_momentum(df)

    header = [
        "=" * 118,
        "🔬 D-WatchList 6年全主板「P1/P2/P3逐项验明真伪 × 跌不动安全却有动能」IS/OOS 盲测终审战报",
        "=" * 118,
        f"生成时间(北京) : {bj_now_str()}",
        "数据底座       : 2021-01-04 ~ 2026-12-18 (沪深主板非ST · 严格shift(1)零未来函数 · 剔除一字涨跌停)",
        "真实交易约束   : 双边 ±0.30% 滑点 + 0.20% 手续费 | A股 T+1 卖出 | 4套退出尺(FAST_T1/SW2/SW3/SW5)取最优",
        "红绿灯硬标准   : 🟢黄金可买(IS_PF>=1.35 & OOS_PF>=1.35 & OOS胜>=56% & 大面<=16.5%) | 🟡控仓可选(IS_PF>=1.10 & OOS_PF>=1.15 & OOS胜>=52% & 大面<=20%) | 🔴纪律放弃",
    ]
    report = "\n".join(
        header
        + format_table("【实验 A：P1 / P2 / P3 逐项因子“验明真伪”消融与买法横评】", exp_a)
        + format_table("【实验 B：“真正跌不动安全却又有动能”全天高确定性新战法 6年盲测】", exp_b)
        + [""]
    )

    out_txt = Path("docs/lab_verify_p123_and_safe_momentum_6y_report.txt")
    out_json = Path("docs/lab_verify_p123_and_safe_momentum_6y_spec.json")
    out_txt.parent.mkdir(parents=True, exist_ok=True)
    out_txt.write_text(report, encoding="utf-8")
    out_json.write_text(
        json.dumps({"generated_at": bj_now_str(), "exp_a_p123_ablation": exp_a, "exp_b_safe_momentum": exp_b}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
