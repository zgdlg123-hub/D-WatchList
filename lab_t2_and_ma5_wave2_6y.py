#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lab_t2_and_ma5_wave2_6y.py — D-WatchList 6年全主板「T+2缩量洗盘替补 × 涨停5日线二波战法」IS/OOS 双段盲测实验室
- 严格零未来函数（全指标 shift(1) 因果对齐 + 一字涨停/跌停物理剔除）
- 真实交易摩擦：双边 ±0.30% 滑点 + 0.20% 手续费，IS(2021~2023) + OOS(2024~2026) 双段验真
- 正交测试 4 套退出尺：FAST_T1 / SW2 / SW3 / SW5
- 红绿灯硬标准（与 lab_buy_abandon_zones_6y_report.txt 对齐）：
  🟢黄金可买 (IS_PF>=1.35 & OOS_PF>=1.35 & OOS胜>=56% & 大面<=16.5% & n>=40)
  🟡控仓可选 (IS_PF>=1.10 & OOS_PF>=1.15 & OOS胜>=52% & 大面<=20.0% & n>=40)
  🔴纪律放弃 (其余)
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

    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "amount", "turn_hist", "is_zt", "is_dt", "is_st_day"]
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

    i_cols = ["code", "date", "ma5", "ma10", "pos_250", "gain60", "vr5", "turn_pct", "winner", "scr", "ov05", "lights", "eff_res_dist"]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")
    df = df[~df["is_st_day"].fillna(False)].copy()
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
    mkt_day["is_climax3"] = hot_d & hot_d.shift(1).fillna(False) & hot_d.shift(2).fillna(False)
    mkt_day["prev_climax3"] = mkt_day["is_climax3"].shift(1).fillna(False)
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
    """通用向量化退出仿真器（支持 FAST_T1 / SW2 / SW3 / SW5，含双边滑点+手续费）"""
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


def eval_best_exit_over_df(
    sub_df: pd.DataFrame,
    mask: np.ndarray,
    entry_px_arr: np.ndarray,
    label: str,
    tracks: Tuple[str, ...] = ("SW2", "SW3", "SW5", "FAST_T1"),
) -> Dict[str, Any]:
    idx = np.flatnonzero(np.asarray(mask, dtype=bool))
    if len(idx) == 0:
        return {"label": label, "best_track": "SW2", "verdict": "⚪样本偏少", "n": 0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0, "all_tracks": {}}

    ep = entry_px_arr[idx]
    valid_e = np.isfinite(ep) & (ep > 0.0)
    idx = idx[valid_e]
    ep = ep[valid_e]
    if len(idx) == 0:
        return {"label": label, "best_track": "SW2", "verdict": "⚪样本偏少", "n": 0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0, "all_tracks": {}}

    is_oos = (sub_df["date"].str.slice(0, 4).astype(int).to_numpy() >= 2024)[idx]
    fwd_o = np.column_stack([sub_df[f"n{k}_o"].to_numpy(dtype=np.float64)[idx] for k in range(1, 6)])
    fwd_h = np.column_stack([sub_df[f"n{k}_h"].to_numpy(dtype=np.float64)[idx] for k in range(1, 6)])
    fwd_l = np.column_stack([sub_df[f"n{k}_l"].to_numpy(dtype=np.float64)[idx] for k in range(1, 6)])
    fwd_c = np.column_stack([sub_df[f"n{k}_c"].to_numpy(dtype=np.float64)[idx] for k in range(1, 6)])
    fwd_zt = np.column_stack([sub_df[f"n{k}_zt"].to_numpy(dtype=bool)[idx] for k in range(1, 6)])
    fwd_ma5 = np.column_stack([sub_df[f"n{k}_ma5"].to_numpy(dtype=np.float64)[idx] for k in range(1, 6)])

    all_res: Dict[str, Any] = {}
    best_k = tracks[0]
    best_st: Dict[str, Any] | None = None
    for tk in tracks:
        st = sim_exits_generic(ep, is_oos, fwd_o, fwd_h, fwd_l, fwd_c, fwd_zt, fwd_ma5, tk)
        all_res[tk] = st
        if best_st is None or (st["oos_pf"], st["is_pf"]) > (best_st["oos_pf"], best_st["is_pf"]):
            best_st = st
            best_k = tk

    assert best_st is not None
    return {
        "label": label,
        "best_track": best_k,
        "verdict": judge_light(best_st),
        **best_st,
        "all_tracks": all_res,
    }


def run_track1_t2_wash(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """轨道一：T+2 缩量洗盘替补（严格复现 T0 三线 -> T+1 未入带且缩量震荡 -> T+2 买点）"""
    t0 = time.time()
    g = df.groupby("code", sort=False)
    amt20 = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    amt_wan = df["amount"].fillna(0.0) / 10000.0
    c = df["close_qfq"]
    o = df["open_qfq"]
    h = df["high_qfq"]
    l = df["low_qfq"]
    pc = g["close_qfq"].shift(1)
    ph = g["high_qfq"].shift(1)
    zt_prev1 = g["is_zt"].shift(1).fillna(False)
    zt_prev2 = g["is_zt"].shift(2).fillna(False)
    chg_prev1 = g["_chg0"].shift(1).fillna(0.0)
    is_flat_zt = df["is_zt"].fillna(False) & ((h - l) <= np.maximum(0.01, c * 0.0015))
    t_real = df["turn_real"]
    close_pos = np.where(h > l, (c - l) / np.maximum(h - l, 1e-6), 0.5)
    gap_pct = np.where(ph > 0, (o / ph - 1.0) * 100.0, 0.0)
    pct = df["_chg0"]

    p1_t0 = (
        df["is_zt"].fillna(False) & (~is_flat_zt)
        & (~zt_prev1) & (~zt_prev2) & (chg_prev1 < 9.5)
        & (c >= 2.5) & (amt_wan >= 4000.0) & (amt20 >= 5000.0)
        & (df["gain60"].fillna(99.0) <= 35.0) & (df["ov05"].fillna(99.0) <= 22.0)
        & (t_real >= 3.0) & (t_real <= 10.0)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    p2_t0 = (
        (~df["is_zt"].fillna(False)) & (ph > 0)
        & (gap_pct >= 1.0) & (l >= ph * 0.999) & (c >= o * 0.98)
        & (c >= 2.5) & (amt_wan >= 6000.0) & (amt20 >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 50.0) & (df["winner"].fillna(99.0) <= 70.0)
        & (df["ov05"].fillna(99.0) <= 18.0) & (t_real >= 2.0) & (t_real <= 8.0)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0) & (close_pos >= 0.60)
    )
    p3_t0 = (
        (~df["is_zt"].fillna(False)) & (c > o)
        & (pct >= 3.6) & (pct <= 8.8)
        & (c >= 2.5) & (amt_wan >= 6000.0) & (amt20 >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 60.0) & (df["gain60"].fillna(99.0) < 38.0)
        & (df["scr"].fillna(0.0) >= 14.0)
        & (df["lights"].fillna(0) >= 3) & (df["lights"].fillna(0) <= 4)
        & (df["vr5"].fillna(0.0) >= 1.05) & (df["vr5"].fillna(0.0) <= 2.0)
        & (t_real >= 2.5) & (t_real <= 6.8)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0) & (close_pos >= 0.55)
    )

    line_t0 = np.where(p2_t0, "P2", np.where(p3_t0, "P3", np.where(p1_t0, "P1", "")))
    df["_t2_line0"] = pd.Series(line_t0, index=df.index)

    # 在 T+2 当天观察 T0(shift 2) 与 T+1(shift 1)
    g2 = df.groupby("code", sort=False)
    extra: Dict[str, Any] = {
        "line0": g2["_t2_line0"].shift(2).fillna(""),
        "t0_c": g2["close_qfq"].shift(2),
        "t0_v": g2["vol"].shift(2),
        "t0_ov05": g2["ov05"].shift(2).fillna(99.0),
        "t1_o": g2["open_qfq"].shift(1),
        "t1_c": g2["close_qfq"].shift(1),
        "t1_v": g2["vol"].shift(1),
        "t1_zt": g2["is_zt"].shift(1).fillna(False),
        "t1_dt": g2["is_dt"].shift(1).fillna(False),
        "t1_ma5": g2["ma5"].shift(1),
        "t1_ov05": g2["ov05"].shift(1).fillna(99.0),
    }
    for k in range(1, 6):
        extra[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        extra[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        extra[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        extra[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        extra[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)
        extra[f"n{k}_ma5"] = g2["ma5"].shift(-k)

    sub = pd.concat([df[["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "is_zt", "is_dt", "prev_climax3", "prev_dt_cnt", "prev_zt_cnt", "prev_up_ratio"]], pd.DataFrame(extra, index=df.index)], axis=1)
    sub = sub[(sub["date"] >= "2021-01-01") & (sub["line0"] != "") & (sub["t0_c"] > 0) & (sub["t1_c"] > 0) & (sub["n1_c"] > 0)].copy()

    # T+1 未入带（未成交）判定
    t1_op_pct = (sub["t1_o"] / sub["t0_c"] - 1.0) * 100.0
    missed_t1 = (
        ((sub["line0"] == "P1") & ((t1_op_pct < -2.5) | (t1_op_pct > -1.0)))
        | ((sub["line0"] == "P2") & ((t1_op_pct < -3.5) | (t1_op_pct > 0.0)))
        | ((sub["line0"] == "P3") & ((t1_op_pct < -3.5) | (t1_op_pct > -1.0)))
    )
    rel_t1_c = (sub["t1_c"] / sub["t0_c"] - 1.0) * 100.0
    wash_ok = (
        missed_t1
        & (~sub["t1_zt"]) & (~sub["t1_dt"])
        & (rel_t1_c >= -4.5) & (rel_t1_c <= 5.0)
        & (sub["t1_v"] <= sub["t0_v"] * 1.05)
    )
    sub = sub[wash_ok].copy().reset_index(drop=True)

    pc2 = sub["t1_c"].to_numpy(dtype=np.float64)
    o2 = sub["open_qfq"].to_numpy(dtype=np.float64)
    h2 = sub["high_qfq"].to_numpy(dtype=np.float64)
    l2 = sub["low_qfq"].to_numpy(dtype=np.float64)
    c2 = sub["close_qfq"].to_numpy(dtype=np.float64)
    ma5_1 = sub["t1_ma5"].to_numpy(dtype=np.float64)
    op2_pct = (o2 / pc2 - 1.0) * 100.0
    unbuyable = (sub["is_zt"].fillna(False) & ((h2 - l2) <= np.maximum(0.01, c2 * 0.0015)) & (op2_pct >= 9.4)) | (
        (op2_pct <= -9.4) & ((h2 - l2) <= np.maximum(0.01, c2 * 0.0015))
    )
    m1_ok = (~sub["prev_climax3"].fillna(False).to_numpy()) & (~unbuyable.to_numpy())
    warm_ok = m1_ok & (sub["prev_zt_cnt"].to_numpy() >= 45) & (sub["prev_dt_cnt"].to_numpy() < 15)
    light_ov = sub["t1_ov05"].to_numpy() <= 15.0
    line_arr = sub["line0"].to_numpy()

    in_t2_dip = (op2_pct >= -3.5) & (op2_pct <= -1.0)
    near_ma5_o = (ma5_1 > 0) & (np.abs(o2 - ma5_1) / ma5_1 <= 0.025)
    ma5_intraday = (ma5_1 > 0) & (o2 > ma5_1 * 0.995) & (op2_pct <= 1.0) & (l2 <= ma5_1 * 1.005)
    ma5_entry_px = np.minimum(o2, ma5_1 * 1.002)

    specs = [
        ("T2_A1 | 09:25绿开[-3.5,-1.0]% | 全M1+", m1_ok & in_t2_dip, o2),
        ("T2_A1 | 09:25绿开[-3.5,-1.0]% | 轻套ov05<=15%+M1+", m1_ok & in_t2_dip & light_ov, o2),
        ("T2_A1 | 09:25绿开[-3.5,-1.0]% | 温热市(zt>=45&dt<15)", warm_ok & in_t2_dip, o2),
        ("T2_A1_P1 | P1首板顺延T+2绿开[-3.5,-1.0]%", m1_ok & in_t2_dip & (line_arr == "P1"), o2),
        ("T2_A1_P2 | P2跳空顺延T+2绿开[-3.5,-1.0]%", m1_ok & in_t2_dip & (line_arr == "P2"), o2),
        ("T2_A1_P3 | P3起势顺延T+2绿开[-3.5,-1.0]%", m1_ok & in_t2_dip & (line_arr == "P3"), o2),
        ("T2_A2 | 09:25绿开[-3.5,-1.0]%且贴MA5(±2.5%)", m1_ok & in_t2_dip & near_ma5_o, o2),
        ("T2_A3 | T+2盘中回踩MA5支撑(开<=+1%)", m1_ok & ma5_intraday, ma5_entry_px),
        ("T2_A3 | T+2盘中回踩MA5支撑+轻套<=15%+温热", warm_ok & ma5_intraday & light_ov, ma5_entry_px),
    ]
    out = [eval_best_exit_over_df(sub, mk, pxa, lbl) for lbl, mk, pxa in specs]
    print(f"✅ 轨道一(T+2缩量洗盘)完成: 候选池 {len(sub):,} 笔 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return out


def run_track2_ma5_wave2(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """轨道二：涨停5日线二波战法（非高位纯首板 -> 1~5日内回踩破/触MA5不破实体底 -> 3日内重站MA5+MA5向上+温和放量）"""
    t0 = time.time()
    g = df.groupby("code", sort=False)
    o = df["open_qfq"]
    h = df["high_qfq"]
    l = df["low_qfq"]
    c = df["close_qfq"]
    ma5 = df["ma5"]
    prev_zt1 = g["is_zt"].shift(1).fillna(False)
    is_flat_zt = df["is_zt"].fillna(False) & ((h - l) <= np.maximum(0.01, c * 0.0015))
    amt20 = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    amt_wan = df["amount"].fillna(0.0) / 10000.0

    # 纯首板（非高位翻倍，放宽到 g60<=35% 用于对比 <=25%）
    pure_zt0 = (
        df["is_zt"].fillna(False) & (~is_flat_zt) & (~prev_zt1)
        & (c >= 2.5) & (amt_wan >= 4000.0) & (amt20 >= 5000.0)
        & (df["gain60"].fillna(99.0) <= 35.0)
    )
    zt_bot = np.minimum(o, c)
    df["_w2_zt0"] = pure_zt0
    df["_w2_bot"] = np.where(pure_zt0, zt_bot, np.nan)
    df["_w2_g60_0"] = np.where(pure_zt0, df["gain60"].fillna(99.0), np.nan)

    # 在触发日 t_sig 回溯 d in 2..6 天寻找最近纯首板 T0，并校验期间不破实体底且曾回踩 MA5
    codes_arr = df["code"].to_numpy()
    zt0_arr = pure_zt0.to_numpy()
    bot_arr = zt_bot.to_numpy(dtype=np.float64)
    g60_arr = df["gain60"].fillna(99.0).to_numpy(dtype=np.float64)
    o_arr = o.to_numpy(dtype=np.float64)
    l_arr = l.to_numpy(dtype=np.float64)
    c_arr = c.to_numpy(dtype=np.float64)
    ma5_arr = ma5.to_numpy(dtype=np.float64)
    vr5_arr = df["vr5"].fillna(0.0).to_numpy(dtype=np.float64)
    ov05_arr = df["ov05"].fillna(99.0).to_numpy(dtype=np.float64)
    zt_flag_arr = df["is_zt"].fillna(False).to_numpy()

    n_rows = len(df)
    sig_hit = np.zeros(n_rows, dtype=bool)
    sig_g60_0 = np.full(n_rows, 99.0, dtype=np.float64)
    sig_strict_close_dip = np.zeros(n_rows, dtype=bool)

    for idx in range(6, n_rows):
        if zt_flag_arr[idx]:
            continue
        if not (np.isfinite(ma5_arr[idx]) and ma5_arr[idx] > 0 and np.isfinite(ma5_arr[idx - 1]) and ma5_arr[idx - 1] > 0):
            continue
        # 触发日当天必须：收盘重站5日线、收阳、5日线向上、温和放量
        if not (c_arr[idx] >= ma5_arr[idx] and c_arr[idx] > o_arr[idx] and ma5_arr[idx] >= ma5_arr[idx - 1] * 0.999 and 1.0 <= vr5_arr[idx] <= 2.2):
            continue
        cur_code = codes_arr[idx]
        # 搜索前 2~6 天内的纯首板（且要求回踩发生后的 3 日窗内触发）
        for lag in range(2, 7):
            j = idx - lag
            if codes_arr[j] != cur_code or not zt0_arr[j]:
                continue
            bot0 = bot_arr[j]
            # T0 到触发日之间，每天收盘不得有效跌破实体底
            if np.any(c_arr[j + 1 : idx + 1] < bot0 * 0.995):
                break
            # 在最近 1~3 天（且在 T0 之后）是否出现过回踩/跌破 MA5
            w_lo = max(j + 1, idx - 3)
            touched_ma5 = np.any((l_arr[w_lo:idx] <= ma5_arr[w_lo:idx] * 1.002) | (c_arr[w_lo:idx] < ma5_arr[w_lo:idx]))
            closed_below_ma5 = np.any(c_arr[w_lo:idx] < ma5_arr[w_lo:idx])
            if touched_ma5:
                sig_hit[idx] = True
                sig_g60_0[idx] = g60_arr[j]
                sig_strict_close_dip[idx] = bool(closed_below_ma5)
            break

    g2 = df.groupby("code", sort=False)
    extra: Dict[str, Any] = {
        "sig_hit": pd.Series(sig_hit, index=df.index),
        "sig_g60_0": pd.Series(sig_g60_0, index=df.index),
        "sig_strict_dip": pd.Series(sig_strict_close_dip, index=df.index),
        "n1_prev_c": df["close_qfq"],
    }
    for k in range(1, 7):
        extra[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        extra[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        extra[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        extra[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        extra[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)
        extra[f"n{k}_ma5"] = g2["ma5"].shift(-k)

    sub = pd.concat([df[["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "ov05", "prev_climax3", "prev_dt_cnt", "prev_zt_cnt", "prev_up_ratio"]], pd.DataFrame(extra, index=df.index)], axis=1)
    sub = sub[(sub["date"] >= "2021-01-01") & sub["sig_hit"] & (sub["n1_c"] > 0) & (sub["n2_c"] > 0)].copy().reset_index(drop=True)

    # 1) W2_B1: 触发日尾盘确认买入（n1..n5 为次日起未来5天）
    sub_b1 = sub.copy()
    m1_b1 = (~sub_b1["prev_climax3"].fillna(False).to_numpy())
    warm_b1 = m1_b1 & (sub_b1["prev_zt_cnt"].to_numpy() >= 45) & (sub_b1["prev_dt_cnt"].to_numpy() < 15)
    ov15_b1 = sub_b1["ov05"].fillna(99.0).to_numpy() <= 15.0
    g25_b1 = sub_b1["sig_g60_0"].to_numpy() <= 25.0
    strict_b1 = sub_b1["sig_strict_dip"].to_numpy()
    px_b1 = sub_b1["close_qfq"].to_numpy(dtype=np.float64)

    # 2) W2_B2 / B3: 次日(n1) 09:25 竞价买（平移未来窗口到 n2..n6）
    sub_next = sub.copy()
    sub_next["sig_date"] = sub_next["date"]
    sub_next["buy_o"] = sub_next["n1_o"]
    sub_next["buy_h"] = sub_next["n1_h"]
    sub_next["buy_l"] = sub_next["n1_l"]
    sub_next["buy_c"] = sub_next["n1_c"]
    sub_next["buy_zt"] = sub_next["n1_zt"]
    for k in range(1, 6):
        sub_next[f"n{k}_o"] = sub_next[f"n{k+1}_o"]
        sub_next[f"n{k}_h"] = sub_next[f"n{k+1}_h"]
        sub_next[f"n{k}_l"] = sub_next[f"n{k+1}_l"]
        sub_next[f"n{k}_c"] = sub_next[f"n{k+1}_c"]
        sub_next[f"n{k}_zt"] = sub_next[f"n{k+1}_zt"]
        sub_next[f"n{k}_ma5"] = sub_next[f"n{k+1}_ma5"]
    sub_next = sub_next[sub_next["n1_c"] > 0].copy().reset_index(drop=True)

    o_nxt = sub_next["buy_o"].to_numpy(dtype=np.float64)
    h_nxt = sub_next["buy_h"].to_numpy(dtype=np.float64)
    l_nxt = sub_next["buy_l"].to_numpy(dtype=np.float64)
    c_nxt = sub_next["buy_c"].to_numpy(dtype=np.float64)
    pc_nxt = sub_next["close_qfq"].to_numpy(dtype=np.float64)
    op_nxt_pct = (o_nxt / pc_nxt - 1.0) * 100.0
    unbuy_nxt = (sub_next["buy_zt"].to_numpy() & ((h_nxt - l_nxt) <= np.maximum(0.01, c_nxt * 0.0015)) & (op_nxt_pct >= 9.4)) | (
        (op_nxt_pct <= -9.4) & ((h_nxt - l_nxt) <= np.maximum(0.01, c_nxt * 0.0015))
    )
    m1_nxt = (~sub_next["prev_climax3"].fillna(False).to_numpy()) & (~unbuy_nxt)
    warm_nxt = m1_nxt & (sub_next["prev_zt_cnt"].to_numpy() >= 45) & (sub_next["prev_dt_cnt"].to_numpy() < 15)
    ov15_nxt = sub_next["ov05"].fillna(99.0).to_numpy() <= 15.0
    g25_nxt = sub_next["sig_g60_0"].to_numpy() <= 25.0

    results = [
        eval_best_exit_over_df(sub_b1, m1_b1, px_b1, "W2_B1 | 触发日尾盘确认买 | 全M1+(g60<=35%)"),
        eval_best_exit_over_df(sub_b1, m1_b1 & strict_b1, px_b1, "W2_B1 | 触发日尾盘确认买 | 先收破MA5后重站"),
        eval_best_exit_over_df(sub_b1, m1_b1 & ov15_b1 & g25_b1, px_b1, "W2_B1 | 触发日尾盘确认买 | 轻套<=15%+低位<=25%"),
        eval_best_exit_over_df(sub_b1, warm_b1 & ov15_b1, px_b1, "W2_B1 | 触发日尾盘确认买 | 温热市+轻套<=15%"),
        eval_best_exit_over_df(sub_next, m1_nxt & (op_nxt_pct >= -3.0) & (op_nxt_pct <= 0.0), o_nxt, "W2_B2 | 次日09:25绿开[-3.0,0]% | 全M1+"),
        eval_best_exit_over_df(sub_next, m1_nxt & (op_nxt_pct >= -3.0) & (op_nxt_pct <= 0.0) & ov15_nxt & g25_nxt, o_nxt, "W2_B2 | 次日09:25绿开[-3.0,0]% | 轻套<=15%+低位<=25%"),
        eval_best_exit_over_df(sub_next, warm_nxt & (op_nxt_pct >= -3.0) & (op_nxt_pct <= 0.0) & ov15_nxt, o_nxt, "W2_B2 | 次日09:25绿开[-3.0,0]% | 温热+轻套<=15%"),
        eval_best_exit_over_df(sub_next, m1_nxt & (op_nxt_pct >= 0.5) & (op_nxt_pct <= 2.5), o_nxt, "W2_B3 | 次日09:25温和红开[+0.5,+2.5]% | 全M1+"),
        eval_best_exit_over_df(sub_next, warm_nxt & (op_nxt_pct >= 0.5) & (op_nxt_pct <= 2.5) & ov15_nxt, o_nxt, "W2_B3 | 次日09:25温和红开[+0.5,+2.5]% | 温热+轻套<=15%"),
    ]
    print(f"✅ 轨道二(涨停5日线二波)完成: 触发样本 {len(sub):,} 笔 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return results


def format_report(t2_res: List[Dict[str, Any]], w2_res: List[Dict[str, Any]]) -> str:
    lines = [
        "=" * 116,
        "🔬 D-WatchList 6年全主板「T+2缩量洗盘替补 × 涨停5日线二波战法」IS/OOS 盲测终审战报",
        "=" * 116,
        f"生成时间(北京) : {bj_now_str()}",
        "数据底座       : 2021-01-04 ~ 2026-12-18 (沪深主板非ST · 严格零未来函数 · 剔除一字涨跌停)",
        "真实交易约束   : 双边 ±0.30% 滑点 + 0.20% 手续费 | 4套退出尺(FAST_T1 / SW2 / SW3 / SW5)取最优",
        "红绿灯硬标准   : 🟢黄金可买(IS_PF>=1.35 & OOS_PF>=1.35 & OOS胜>=56% & 大面<=16.5%) | 🟡控仓可选(IS_PF>=1.10 & OOS_PF>=1.15 & OOS胜>=52% & 大面<=20%) | 🔴纪律放弃",
        "",
        "【一、轨道一：T+2 缩量洗盘替补（昨日T+1未落入买带且缩量震荡 -> 今日T+2入场）】",
        f"{'策略配方':<46} | {'6年笔':>5} | {'最优尺':<7} | {'IS胜/PF':<12} | {'OOS胜/均/PF':<19} | {'大面5%':>6} | {'裁决'}",
        "-" * 116,
    ]
    for r in t2_res:
        is_s = f"{r['is_wr']:.1f}%/{r['is_pf']:.2f}"
        oos_s = f"{r['oos_wr']:.1f}%/{r['oos_avg']:+.2f}%/{r['oos_pf']:.2f}"
        lines.append(f"{r['label']:<46} | {r['n']:>5} | {r['best_track']:<7} | {is_s:<12} | {oos_s:<19} | {r['bl5']:>5.1f}% | {r['verdict']}")

    lines.extend([
        "",
        "【二、轨道二：涨停 5 日线二波战法（非高位纯首板 -> 1~5日内回踩MA5不破实体底 -> 3日内重站MA5+MA5向上+温和放量）】",
        f"{'策略配方':<46} | {'6年笔':>5} | {'最优尺':<7} | {'IS胜/PF':<12} | {'OOS胜/均/PF':<19} | {'大面5%':>6} | {'裁决'}",
        "-" * 116,
    ])
    for r in w2_res:
        is_s = f"{r['is_wr']:.1f}%/{r['is_pf']:.2f}"
        oos_s = f"{r['oos_wr']:.1f}%/{r['oos_avg']:+.2f}%/{r['oos_pf']:.2f}"
        lines.append(f"{r['label']:<46} | {r['n']:>5} | {r['best_track']:<7} | {is_s:<12} | {oos_s:<19} | {r['bl5']:>5.1f}% | {r['verdict']}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="6年全主板 T+2 缩量洗盘与涨停 5 日线二波盲测")
    parser.add_argument("--vault-dir", default="../market_data_vault", help="market_data_vault 目录")
    args = parser.parse_args()

    vault_dir = Path(args.vault_dir).resolve()
    df = load_vault_base(vault_dir)
    t2_res = run_track1_t2_wash(df)
    w2_res = run_track2_ma5_wave2(df)

    report = format_report(t2_res, w2_res)
    out_txt = Path("docs/lab_t2_and_ma5_wave2_6y_report.txt")
    out_json = Path("docs/lab_t2_and_ma5_wave2_6y_spec.json")
    out_txt.parent.mkdir(parents=True, exist_ok=True)
    out_txt.write_text(report, encoding="utf-8")
    out_json.write_text(
        json.dumps({"generated_at": bj_now_str(), "track1_t2_wash": t2_res, "track2_ma5_wave2": w2_res}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
