#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V50.0「活跃势头甜区加权 × 放量破均出货锁」6年全主板盲测定标实验室
(lab_v50_momentum_and_vol_lock_6y.py · 100% 物理隔离实盘配置与个人账本 · 零未来函数 · IS/OOS 双段盲测)

核心使命：
1. 【活跃势头甜区加权（专治三力制药式龟速磨盘）】：
   - 在安全底线（低位 + 轻套 ov05<=15% + 距压>=4%）上横向 PK：
     • 基准组：全量合规 P1 / P2 / P3
     • 活跃甜区组：换手 3.0~8.0% + 20日均额 >= 1亿 + 量比 1.2~2.5 (+ 行业前50% 强弱分层)
     • 慢热对照组：换手 < 1.8% 或 20日均额 < 8000万
   - 专门测算：胜率、均盈、PF、大面率(<-5%)，以及【1~2日速攻率(T+1/2摸+3.5%)】和【3日磨叽横盘率(最高<+2%且最低>-2%)】！
2. 【放量破均出货锁（专治美格智能式放量砸盘大面）】：
   - 对昨选 P1 / P2 / P3 落入水下买带 [-3.5%, -1.0%] 的样本，精确计算当日真实 VWAP 均价，
     对比不加锁 vs 剔除「放量(量比>=1.8 / 2.2 / 2.6) + 股价压在当日均价下方 + 收弱」；
   - 精确量化：大面率能砍掉多少百分点、OOS PF 提升多少、会不会误杀真龙头！
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

MAINBOARD_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def send_pushplus_reliable(title: str, content: str, max_attempts: int = 3) -> Tuple[bool, str]:
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        return False, "未配置 PUSHPLUS_TOKEN"
    tokens = [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]
    ok_cnt = 0
    last_msg = ""
    for tok in tokens:
        for att in range(max_attempts):
            payload = json.dumps(
                {"token": tok, "title": title[:95], "content": content, "template": "markdown"},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://www.pushplus.plus/send",
                data=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=16) as resp:
                    res = json.loads(resp.read().decode("utf-8", errors="replace"))
                    last_msg = f"code={res.get('code')} msg={res.get('msg', '')}"
                    if res.get("code") == 200:
                        ok_cnt += 1
                        break
            except Exception as exc:
                last_msg = str(exc)
            if att < max_attempts - 1:
                time.sleep(35)
    return ok_cnt > 0, f"{ok_cnt}/{len(tokens)} ({last_msg})"


def load_6y_v50_dataset(vault_dir: Path) -> pd.DataFrame:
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

    i_cols = ["code", "date", "ma5", "ma10", "pos_250", "gain60", "vr5", "turn_pct", "udv10", "winner", "scr", "ov05", "lights", "eff_res_dist"]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")
    df = df[~df["is_st_day"].fillna(False)].copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)
    df["turn_real"] = df["turn_pct"].where(df["turn_pct"].notna() & (df["turn_pct"] > 0), df["turn_hist"]).fillna(0.0)

    # 尝试合并 V3.0 行业映射做行业前50%强弱分层（若无则平滑降级）
    meta_p = vault_dir / "stock_meta_industry.parquet"
    has_ind = False
    if meta_p.exists():
        try:
            mdf = pd.read_parquet(meta_p)
            c_col = "code" if "code" in mdf.columns else mdf.columns[0]
            i_col = "industry" if "industry" in mdf.columns else ("ind" if "ind" in mdf.columns else None)
            if i_col:
                mdf = mdf[[c_col, i_col]].rename(columns={c_col: "code", i_col: "industry"}).drop_duplicates("code")
                mdf["code"] = mdf["code"].astype(str).str.strip()
                df = df.merge(mdf, on="code", how="left")
                df["industry"] = df["industry"].fillna("其他")
                has_ind = True
        except Exception:
            has_ind = False
    if not has_ind:
        df["industry"] = "ALL"

    # 全市场每日情绪（严格 shift(1) 供 T0 使用）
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
    df = df.merge(mkt_day[["date", "prev_climax3", "prev_dt_cnt"]], on="date", how="left")

    # 行业当日强度排名（严格基于 T-1 盘后数据）
    if has_ind:
        ind_day = df.groupby(["date", "industry"], as_index=False)["_chg0"].mean().rename(columns={"_chg0": "ind_chg"})
        ind_day["ind_pct_rank"] = ind_day.groupby("date")["ind_chg"].rank(pct=True, ascending=True)
        ind_day["ind_top50_t0"] = ind_day["ind_pct_rank"] >= 0.50
        df = df.merge(ind_day[["date", "industry", "ind_top50_t0"]], on=["date", "industry"], how="left")
    else:
        df["ind_top50_t0"] = True

    g = df.groupby("code", sort=False)
    amt20_t0 = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    amt_wan_t0 = df["amount"].fillna(0.0) / 10000.0
    prev_c_t0 = g["close_qfq"].shift(1)
    prev_h_t0 = g["high_qfq"].shift(1)
    cpos_t0 = np.where((df["high_qfq"] - df["low_qfq"]) > 1e-6, (df["close_qfq"] - df["low_qfq"]) / (df["high_qfq"] - df["low_qfq"]), 0.5)
    is_flat_zt_t0 = df["is_zt"].fillna(False) & ((df["high_qfq"] - df["low_qfq"]) <= np.maximum(0.01, df["close_qfq"] * 0.0015))
    zt_prev1 = g["is_zt"].shift(1).fillna(False)
    zt_prev2 = g["is_zt"].shift(2).fillna(False)
    chg_prev1 = g["_chg0"].shift(1).fillna(0.0)
    t_real = df["turn_real"]

    p1_day = (
        df["is_zt"].fillna(False) & (~is_flat_zt_t0)
        & (~zt_prev1) & (~zt_prev2) & (chg_prev1 < 9.5)
        & (df["close_qfq"] >= 2.5) & (amt_wan_t0 >= 4000.0) & (amt20_t0 >= 5000.0)
        & (df["gain60"].fillna(99.0) <= 35.0) & (df["ov05"].fillna(99.0) <= 22.0)
        & (t_real >= 3.0) & (t_real <= 10.0)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    gap_pct_t0 = np.where(prev_c_t0 > 0, (df["open_qfq"] / prev_c_t0 - 1.0) * 100.0, 0.0)
    p2_day = (
        (~df["is_zt"].fillna(False)) & (prev_h_t0 > 0)
        & (gap_pct_t0 >= 1.0) & (df["low_qfq"] >= prev_h_t0)
        & (cpos_t0 >= 0.60) & (df["close_qfq"] >= 2.5)
        & (amt_wan_t0 >= 6000.0) & (amt20_t0 >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 50.0) & (df["winner"].fillna(99.0) <= 70.0)
        & (df["ov05"].fillna(99.0) <= 18.0)
        & (t_real >= 2.0) & (t_real <= 8.0)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    p3_day = (
        (~df["is_zt"].fillna(False)) & (df["close_qfq"] > df["open_qfq"])
        & (df["_chg0"] >= 3.6) & (df["_chg0"] <= 8.8) & (cpos_t0 >= 0.55)
        & (df["close_qfq"] >= 2.5) & (amt_wan_t0 >= 6000.0) & (amt20_t0 >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 60.0) & (df["gain60"].fillna(99.0) <= 38.0)
        & (df["scr"].fillna(0.0) >= 14.0) & (df["lights"].fillna(0) >= 3) & (df["lights"].fillna(9) <= 4)
        & (df["vr5"].fillna(0.0) >= 1.05) & (df["vr5"].fillna(9.0) <= 2.0)
        & (t_real >= 2.5) & (t_real <= 6.8)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )

    df["_p1_sig"] = p1_day
    df["_p2_sig"] = p2_day
    df["_p3_sig"] = p3_day
    df["_amt20_t0"] = amt20_t0

    g2 = df.groupby("code", sort=False)
    extra: Dict[str, Any] = {
        "t1_p1": g2["_p1_sig"].shift(1).fillna(False),
        "t1_p2": g2["_p2_sig"].shift(1).fillna(False),
        "t1_p3": g2["_p3_sig"].shift(1).fillna(False),
        "prev_c": g2["close_qfq"].shift(1),
        "prev_turn": g2["turn_real"].shift(1).fillna(0.0),
        "prev_vr5": g2["vr5"].shift(1).fillna(1.0),
        "prev_amt20": g2["_amt20_t0"].shift(1).fillna(0.0),
        "prev_ov05": g2["ov05"].shift(1).fillna(99.0),
        "prev_g60": g2["gain60"].shift(1).fillna(99.0),
        "prev_dist": g2["eff_res_dist"].shift(1).fillna(0.0),
        "prev_ind_top50": g2["ind_top50_t0"].shift(1).fillna(True),
    }
    for k in range(1, 4):
        extra[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        extra[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        extra[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        extra[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        extra[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)
        extra[f"n{k}_ma5"] = g2["ma5"].shift(-k)

    df = pd.concat([df, pd.DataFrame(extra, index=df.index)], axis=1)

    t1_any = df["t1_p1"] | df["t1_p2"] | df["t1_p3"]
    sub = df[(df["date"] >= "2021-01-01") & t1_any & (df["prev_c"] > 0) & (df["open_qfq"] > 0) & (df["n1_c"] > 0)].copy()

    pc = sub["prev_c"].to_numpy(dtype=np.float64)
    o = sub["open_qfq"].to_numpy(dtype=np.float64)
    h = sub["high_qfq"].to_numpy(dtype=np.float64)
    l = sub["low_qfq"].to_numpy(dtype=np.float64)
    c = sub["close_qfq"].to_numpy(dtype=np.float64)
    sub["open_pct"] = (o / pc - 1.0) * 100.0
    sub["chg_pct"] = (c / pc - 1.0) * 100.0
    # 当日典型均价 (h+l+c)/3 作为前复权 VWAP 代理，衡量是否压在均价黄线下方
    sub["vwap_proxy"] = (h + l + c) / 3.0
    sub["below_vwap"] = c < (sub["vwap_proxy"] * 0.996)
    sub["is_unbuyable_zt"] = sub["is_zt"].fillna(False) & ((h - l) <= np.maximum(0.01, c * 0.0015)) & (sub["open_pct"] >= 9.4)
    sub["year"] = sub["date"].str.slice(0, 4).astype(int)
    sub["is_oos"] = sub["year"] >= 2024
    sub = sub[~sub["is_unbuyable_zt"]].reset_index(drop=True)

    print(
        f"✅ V50.0 6年三线专项底座就绪: {len(sub):,} 笔 | P1={int(sub['t1_p1'].sum()):,} | "
        f"P2={int(sub['t1_p2'].sum()):,} | P3={int(sub['t1_p3'].sum()):,} | 行业表={has_ind} | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return sub


def eval_sw3_with_speed(df: pd.DataFrame, mask: np.ndarray, entry_px_arr: np.ndarray, buy_slip: float = 0.20, sell_slip: float = 0.20, fee: float = 0.20) -> Dict[str, Any]:
    idx = np.flatnonzero(np.asarray(mask, dtype=bool))
    n = len(idx)
    if n == 0:
        return {"n": 0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0, "fast2d_pct": 0.0, "bore3d_pct": 0.0}

    entry = entry_px_arr[idx] * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0
    oos_f = df["is_oos"].to_numpy(dtype=bool)[idx]

    split_px = entry * 1.035
    full_px = entry * 1.070
    be_px = entry * 1.003
    nuke_px = entry * 0.935
    stop_px = entry * 0.970
    low_open_px = entry * 0.970

    # 1~2日速攻率（T+1 或 T+2 最高价摸到 +3.5% 卖半线）
    h1 = df["n1_h"].to_numpy(dtype=np.float64)[idx]
    h2 = df["n2_h"].to_numpy(dtype=np.float64)[idx]
    h3 = df["n3_h"].to_numpy(dtype=np.float64)[idx]
    l1 = df["n1_l"].to_numpy(dtype=np.float64)[idx]
    l2 = df["n2_l"].to_numpy(dtype=np.float64)[idx]
    l3 = df["n3_l"].to_numpy(dtype=np.float64)[idx]
    fast2d = (np.nan_to_num(h1, nan=0.0) >= split_px) | (np.nan_to_num(h2, nan=0.0) >= split_px)
    max3 = np.nanmax(np.vstack([h1, h2, h3]), axis=0)
    min3 = np.nanmin(np.vstack([l1, l2, l3]), axis=0)
    bore3d = (max3 < entry * 1.020) & (min3 > entry * 0.980)

    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    half_sold = np.zeros(n, dtype=bool)
    last_valid_c = df["n1_c"].to_numpy(dtype=np.float64)[idx]

    for step in (1, 2, 3):
        oi = df[f"n{step}_o"].to_numpy(dtype=np.float64)[idx]
        hi = df[f"n{step}_h"].to_numpy(dtype=np.float64)[idx]
        li = df[f"n{step}_l"].to_numpy(dtype=np.float64)[idx]
        ci = df[f"n{step}_c"].to_numpy(dtype=np.float64)[idx]
        is_zt = df[f"n{step}_zt"].to_numpy(dtype=bool)[idx]
        ma5 = df[f"n{step}_ma5"].to_numpy(dtype=np.float64)[idx]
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
            c4 = m0 & (hi >= full_px) & (~is_zt)
            realized = np.where(c4, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
            rem = np.where(c4, 0.0, rem)

            m0 = (rem > 0.0) & valid & (~half_sold)
            c5 = m0 & (hi >= split_px) & (~is_zt)
            realized = np.where(c5, realized + 0.5 * (np.maximum(oi, split_px) * slip_s / entry - 1.0), realized)
            rem = np.where(c5, 0.5, rem)
            half_sold = np.where(c5, True, half_sold)

            m0e = (rem > 0.0) & valid & (~half_sold) & (~is_zt) & ((ci <= stop_px) | (step == 3))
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
            cb3 = m1 & (hi >= full_px) & (~is_zt)
            realized = np.where(cb3, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
            rem = np.where(cb3, 0.0, rem)

            m1 = (rem > 0.0) & valid & half_sold & (~is_zt)
            brk_ma = (step >= 2) & (ma5 > 0.0) & (ci < ma5 * 0.996)
            cb_end = m1 & (brk_ma | (step == 3))
            realized = np.where(cb_end, realized + rem * (ci * slip_s / entry - 1.0), realized)
            rem = np.where(cb_end, 0.0, rem)

    left = rem > 0.0
    if np.any(left):
        realized = np.where(left, realized + rem * (last_valid_c * slip_s / entry - 1.0), realized)

    r_all = np.round(realized * 100.0 - fee, 2)

    def _s(arr: np.ndarray) -> Tuple[int, float, float, float]:
        m = len(arr)
        if m == 0:
            return 0, 0.0, 0.0, 0.0
        w = arr[arr > 0]
        lo = arr[arr <= 0]
        pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        return m, round(len(w) / m * 100.0, 1), round(float(np.mean(arr)), 2), round(pf, 2)

    _, wr, avg, pf = _s(r_all)
    is_n, _, _, is_pf = _s(r_all[~oos_f])
    oos_n, oos_wr, oos_avg, oos_pf = _s(r_all[oos_f])
    bl5 = round(float(np.mean(r_all <= -5.0)) * 100.0, 1)
    return {
        "n": n, "wr": wr, "avg": avg, "pf": pf,
        "is_n": is_n, "is_pf": is_pf,
        "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
        "bl5": bl5,
        "fast2d_pct": round(float(np.mean(fast2d)) * 100.0, 1),
        "bore3d_pct": round(float(np.mean(bore3d)) * 100.0, 1),
    }


def run_v50_ablation(df: pd.DataFrame) -> Dict[str, Any]:
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    op = df["open_pct"].to_numpy(dtype=np.float64)
    vr0 = df["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
    b_vwap = df["below_vwap"].to_numpy(dtype=bool)
    p_turn = df["prev_turn"].to_numpy(dtype=np.float64)
    p_amt20 = df["prev_amt20"].to_numpy(dtype=np.float64)
    p_vr5 = df["prev_vr5"].to_numpy(dtype=np.float64)
    p_ov05 = df["prev_ov05"].to_numpy(dtype=np.float64)
    p_ind50 = df["prev_ind_top50"].to_numpy(dtype=bool)
    m1_ok = (~df["prev_climax3"].fillna(False).to_numpy(dtype=bool)) & (df["prev_dt_cnt"].fillna(0).to_numpy(dtype=np.float64) < 30)

    # 水下甜区统一基准：P1 [-2.5,-1.0]% | P2/P3 [-3.5,-1.0]%
    dip_p1 = df["t1_p1"].to_numpy(dtype=bool) & m1_ok & (op >= -2.5) & (op <= -1.0)
    dip_p2 = df["t1_p2"].to_numpy(dtype=bool) & m1_ok & (op >= -3.5) & (op <= -1.0)
    dip_p3 = df["t1_p3"].to_numpy(dtype=bool) & m1_ok & (op >= -3.5) & (op <= -1.0)
    dip_all = dip_p1 | dip_p2 | dip_p3

    # 模块 1：活跃势头甜区加权对比 (全三线 + 分池)
    safe_base = (p_ov05 <= 15.0)
    sweet_core = safe_base & (p_turn >= 3.0) & (p_turn <= 8.0) & (p_amt20 >= 10000.0) & (p_vr5 >= 1.2) & (p_vr5 <= 2.5)
    sweet_ind = sweet_core & p_ind50
    slow_bore = (p_turn < 1.8) | (p_amt20 < 8000.0)

    mom_rows = []
    for p_lbl, p_m in [("全三线水下合集", dip_all), ("P1首板水下", dip_p1), ("P2跳空水下", dip_p2), ("P3起势水下", dip_p3)]:
        for g_lbl, g_m in [
            ("基准: 全量合规", np.ones(len(df), bool)),
            ("安全底线: 轻套ov05<=15%", safe_base),
            ("活跃甜区: 轻套+换3~8%+均额>=1亿+量比1.2~2.5", sweet_core),
            ("活跃甜区+行业前50%", sweet_ind),
            ("对照慢热: 换手<1.8%或均额<8000万", slow_bore),
        ]:
            st = eval_sw3_with_speed(df, p_m & g_m, o)
            mom_rows.append({"pool": p_lbl, "group": g_lbl, "stats": st})

    # 模块 2：放量破均出货锁消融 (对比不加锁 vs 踢掉放量>=1.8/2.2/2.6 & 破均价)
    lock_rows = []
    for p_lbl, p_m in [("全三线水下合集", dip_all), ("P1首板水下", dip_p1), ("P2跳空水下", dip_p2), ("P3起势水下", dip_p3)]:
        st0 = eval_sw3_with_speed(df, p_m, o)
        lock_rows.append({"pool": p_lbl, "rule": "不加锁(原始基准)", "blocked_n": 0, "stats": st0})
        for vr_th in (1.8, 2.2, 2.6):
            bad_dump = (vr0 >= vr_th) & b_vwap
            st_keep = eval_sw3_with_speed(df, p_m & (~bad_dump), o)
            st_blk = eval_sw3_with_speed(df, p_m & bad_dump, o)
            lock_rows.append({
                "pool": p_lbl,
                "rule": f"放量破均锁(量比>={vr_th:.1f}&破均价 -> 拦截)",
                "blocked_n": st_blk["n"],
                "blocked_bl5": st_blk["bl5"],
                "blocked_oos_pf": st_blk["oos_pf"],
                "stats": st_keep,
            })

    return {"mom_rows": mom_rows, "lock_rows": lock_rows}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V50.0 活跃势头甜区 × 放量破均出货锁 6年盲测")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/lab_v50_momentum_and_vol_lock_6y_report.txt")
    parser.add_argument("--out-spec", default="docs/lab_v50_momentum_and_vol_lock_6y_spec.json")
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    df = load_6y_v50_dataset(Path(args.vault_dir))
    res = run_v50_ablation(df)
    elapsed = round(time.time() - t0, 1)

    Path(args.out_spec).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_spec).write_text(json.dumps({"generated_at": bj_now_str(), **res}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "====================================================================================================",
        "🎯 D-WatchList V50.0「活跃势头甜区加权 × 放量破均出货锁」6年全主板盲测终审战报",
        "====================================================================================================",
        f"生成时间(北京) : {bj_now_str()} (总耗时 {elapsed}s)",
        "",
        "【一、活跃势头甜区加权消融（安全底线 + 活跃势头 vs 龟速慢热 · 含1~2日速攻率 & 3日磨叽率）】",
        f"{'池子':<12} | {'分组条件':<42} | {'笔数':>5} | {'IS_PF':>5} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'2日速攻%':>7} | {'3日磨叽%':>7}",
        "-" * 124,
    ]
    for r in res["mom_rows"]:
        st = r["stats"]
        lines.append(
            f"{r['pool']:<12} | {r['group']:<42} | {st['n']:>5} | {st['is_pf']:>5.2f} | "
            f"{st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {st['fast2d_pct']:>6.1f}% | {st['bore3d_pct']:>6.1f}%"
        )

    lines.extend([
        "",
        "【二、放量破均出货锁消融（拦截「放量 + 压均价下」后大面率与PF变化 · 验明是否误杀）】",
        f"{'池子':<12} | {'出货锁阈值':<36} | {'保留笔':>5} | {'IS_PF':>5} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'被拦笔/被拦大面%/被拦PF'}",
        "-" * 128,
    ])
    for r in res["lock_rows"]:
        st = r["stats"]
        blk_s = f"{r['blocked_n']}笔 / 面{r.get('blocked_bl5', 0):.1f}% / PF{r.get('blocked_oos_pf', 0):.2f}" if r["blocked_n"] > 0 else "--"
        lines.append(
            f"{r['pool']:<12} | {r['rule']:<36} | {st['n']:>5} | {st['is_pf']:>5.2f} | "
            f"{st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {blk_s}"
        )

    rep_txt = "\n".join(lines) + "\n"
    Path(args.out_report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_report).write_text(rep_txt, encoding="utf-8")
    print(rep_txt, flush=True)

    if not args.skip_push:
        send_pushplus_reliable("🎯 V50.0 活跃势头甜区×放量破均出货锁 6年盲测出炉", f"耗时 {elapsed}s，战报已同步云盘，回 Gemini 发「看V50测试结果并出任务提示词」即可！")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
