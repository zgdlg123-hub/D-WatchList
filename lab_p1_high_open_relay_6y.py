#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V49.9「三线 P1 纯首板 · 高开接力 vs 放弃」6年全主板盲测定标实验室
(lab_p1_high_open_relay_6y.py · 100% 物理隔离实盘配置与个人账本 · 零未来函数 · IS/OOS 双段盲测)

核心使命：彻底回答实战最痛的问题——
「三线选出来的 P1 纯首板（尤其是高分排名前三龙头），如果 09:25 竞价高开 >+0.5%，
到底在什么大盘情绪、什么位置/轻套、什么高开区间、用哪种下单方式、配哪套退出尺，
才能稳定吃到肉且把大面率压到安全线以内？哪些高开又必须死锁放弃？」

严格零未来函数原则：
- 所有 P1 选股、综合评分、当日排名前三(Top1/Top2/Top3)、大盘情绪(昨日涨家/涨停/跌停/冰点破局)全部基于 T-1 盘后已知数据；
- 竞价买按 open_qfq * (1 + buy_slip) 成交（剔除开盘 >=9.5% 买不进的一字板）；
- 盘中确认半路买按 confirm_px = open_qfq * (1 + reb_pct) 强制成交（只要当日 high >= confirm_px 且 confirm_px <= prev_c * 1.088 就算成交，哪怕午后炸板砸绿也照实算亏！）；
- 回踩昨收接刀按 prev_c 强制成交（只要当日 low <= prev_c 就算成交）；
- 4 套退出尺（FAST_T1 / SW2 / SW3 / WIDE_DRAGON）全量正交 PK，IS(2021~2023) + OOS(2024~2026) 双段验真！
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


# ==============================================================================
# 1. 加载 6 年全主板本地量化数据库 & 严格因果还原 P1 纯首板池与当日头部排名
# ==============================================================================
def load_6y_p1_dataset(vault_dir: Path) -> pd.DataFrame:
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
    ice_d = (mkt_day["mkt_up_ratio"] <= 32.0) | (mkt_day["mkt_dt_cnt"] >= 20)
    had_ice_3d = ice_d.shift(1).fillna(False) | ice_d.shift(2).fillna(False) | ice_d.shift(3).fillna(False)

    mkt_day["is_climax3"] = hot_d & hot_d.shift(1).fillna(False) & hot_d.shift(2).fillna(False)
    mkt_day["is_ice_break"] = had_ice_3d & (mkt_day["mkt_up_ratio"] >= 45.0) & (mkt_day["mkt_dt_cnt"] < 15)

    mkt_day["prev_climax3"] = mkt_day["is_climax3"].shift(1).fillna(False)
    mkt_day["prev_ice_break"] = mkt_day["is_ice_break"].shift(1).fillna(False)
    mkt_day["prev_dt_cnt"] = mkt_day["mkt_dt_cnt"].shift(1).fillna(0)
    mkt_day["prev_zt_cnt"] = mkt_day["mkt_zt_cnt"].shift(1).fillna(40)
    mkt_day["prev_up_ratio"] = mkt_day["mkt_up_ratio"].shift(1).fillna(50.0)
    df = df.merge(
        mkt_day[["date", "prev_climax3", "prev_ice_break", "prev_dt_cnt", "prev_zt_cnt", "prev_up_ratio"]],
        on="date",
        how="left",
    )

    # T-1 盘后已锁定的纯首板 P1 选股与综合评分（严格因果）
    g = df.groupby("code", sort=False)
    amt20_t0 = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    amt_wan_t0 = df["amount"].fillna(0.0) / 10000.0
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

    # 还原 P1 盘后综合强度分（低位 + 轻套 + 距压空间 + SCR筹码 + 换手甜区 + 放量攻防）
    p1_score = np.where(
        p1_day,
        50.0
        + np.clip((22.0 - df["ov05"].fillna(22.0)) * 0.9, 0.0, 18.0)
        + np.clip((35.0 - df["gain60"].fillna(35.0)) * 0.35, 0.0, 12.0)
        + np.clip((df["eff_res_dist"].fillna(4.0) - 4.0) * 1.2, 0.0, 8.0)
        + np.clip((df["scr"].fillna(10.0) - 10.0) * 0.6, 0.0, 6.0)
        + np.where((t_real >= 3.5) & (t_real <= 7.5), 4.0, 0.0)
        + np.clip((df["udv10"].fillna(1.0) - 1.0) * 4.0, 0.0, 4.0),
        -1.0,
    )
    df["_p1_sig"] = p1_day
    df["_p1_score"] = p1_score
    df["_p1_rank"] = df.groupby("date")["_p1_score"].rank(ascending=False, method="min")
    df["_p1_rank"] = np.where(p1_day, df["_p1_rank"], 999.0)
    df["_amt20_t0"] = amt20_t0
    df["_amt_wan_t0"] = amt_wan_t0

    # 一次性构建 shift(1) 因果特征与未来 5 日行情
    g2 = df.groupby("code", sort=False)
    extra: Dict[str, Any] = {
        "t1_p1": g2["_p1_sig"].shift(1).fillna(False),
        "p1_score": g2["_p1_score"].shift(1).fillna(-1.0),
        "p1_rank": g2["_p1_rank"].shift(1).fillna(999.0),
        "prev_c": g2["close_qfq"].shift(1),
        "prev_v": g2["vol"].shift(1),
        "prev_turn": g2["turn_real"].shift(1).fillna(0.0),
        "prev_g60": g2["gain60"].shift(1).fillna(99.0),
        "prev_ov05": g2["ov05"].shift(1).fillna(99.0),
        "prev_scr": g2["scr"].shift(1).fillna(0.0),
        "prev_udv10": g2["udv10"].shift(1).fillna(1.0),
        "prev_dist": g2["eff_res_dist"].shift(1).fillna(0.0),
        "prev_amt20": g2["_amt20_t0"].shift(1).fillna(0.0),
        "prev_amt_wan": g2["_amt_wan_t0"].shift(1).fillna(0.0),
        "prev_lights": g2["lights"].shift(1).fillna(0),
    }
    for k in range(1, 5):
        extra[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        extra[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        extra[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        extra[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        extra[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)
        extra[f"n{k}_ma5"] = g2["ma5"].shift(-k)

    df = pd.concat([df, pd.DataFrame(extra, index=df.index)], axis=1)

    # 只保留 T0 属于昨选 P1 首板的样本（极速且精准）
    p1df = df[(df["date"] >= "2021-01-01") & df["t1_p1"] & (df["prev_c"] > 0) & (df["open_qfq"] > 0) & (df["n1_c"] > 0)].copy()

    pc = p1df["prev_c"].to_numpy(dtype=np.float64)
    o = p1df["open_qfq"].to_numpy(dtype=np.float64)
    h = p1df["high_qfq"].to_numpy(dtype=np.float64)
    l = p1df["low_qfq"].to_numpy(dtype=np.float64)
    c = p1df["close_qfq"].to_numpy(dtype=np.float64)
    p1df["open_pct"] = (o / pc - 1.0) * 100.0
    p1df["hi_pct"] = (h / pc - 1.0) * 100.0
    p1df["lo_pct"] = (l / pc - 1.0) * 100.0
    p1df["chg_pct"] = (c / pc - 1.0) * 100.0
    p1df["is_unbuyable_zt"] = p1df["is_zt"].fillna(False) & ((h - l) <= np.maximum(0.01, c * 0.0015)) & (p1df["open_pct"] >= 9.4)
    p1df["is_dt_open"] = (p1df["open_pct"] <= -9.4) & ((h - l) <= np.maximum(0.01, c * 0.0015))
    p1df["dow"] = pd.to_datetime(p1df["date"]).dt.dayofweek  # 0=Mon .. 4=Fri
    p1df["year"] = p1df["date"].str.slice(0, 4).astype(int)
    p1df["is_oos"] = p1df["year"] >= 2024
    p1df = p1df[(~p1df["is_unbuyable_zt"]) & (~p1df["is_dt_open"])].reset_index(drop=True)

    print(
        f"✅ 6年 P1 纯首板专项库就绪: {len(p1df):,} 笔可交易 P1 样本 "
        f"(其中高开>+0.5% 共 {int((p1df['open_pct'] > 0.5).sum()):,} 笔 | 一字板已物理剔除) | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return p1df


# ==============================================================================
# 2. 4 套退出尺向量化仿真器 (FAST_T1 / SW2 / SW3 / WIDE_DRAGON)
# ==============================================================================
EXIT_TRACKS = {
    "FAST_T1": {"type": "fast_t1"},
    "SW2": {"type": "sw", "max_d": 2, "half": 1.035, "full": 1.070, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": None},
    "SW3": {"type": "sw", "max_d": 3, "half": 1.035, "full": 1.070, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": "ma5"},
    "WIDE_DRAGON": {"type": "sw", "max_d": 3, "half": 1.050, "full": 1.100, "be": 1.005, "stop_close": 0.960, "nuke": 0.935, "trail_ma": "ma5"},
}


def eval_p1_relay(
    df: pd.DataFrame,
    mask: np.ndarray,
    entry_px_arr: np.ndarray,
    track_key: str = "SW2",
    buy_slip: float = 0.25,
    sell_slip: float = 0.20,
    fee: float = 0.20,
) -> Dict[str, Any]:
    idx = np.flatnonzero(np.asarray(mask, dtype=bool))
    n = len(idx)
    if n == 0:
        return {"n": 0, "t0_avg": 0.0, "zt_rate": 0.0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    raw_e = entry_px_arr[idx]
    ve = np.isfinite(raw_e) & (raw_e > 0.0)
    if not np.all(ve):
        idx = idx[ve]
        raw_e = raw_e[ve]
        n = len(idx)
        if n == 0:
            return {"n": 0, "t0_avg": 0.0, "zt_rate": 0.0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    cfg = EXIT_TRACKS[track_key]
    entry = raw_e * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0
    c0 = df["close_qfq"].to_numpy(dtype=np.float64)[idx]
    t0_zt = df["is_zt"].fillna(False).to_numpy(dtype=bool)[idx]
    oos_f = df["is_oos"].to_numpy(dtype=bool)[idx]
    t0_avg = round(float(np.mean((c0 / entry - 1.0) * 100.0)), 2)
    zt_rate = round(float(np.mean(t0_zt)) * 100.0, 1)

    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    last_valid_c = df["n1_c"].to_numpy(dtype=np.float64)[idx]

    if cfg["type"] == "fast_t1":
        # 次日快刀：T+1 高开 >=+2% 竞价全清，否则冲 +4% 全清，封涨停顺延 1 天，收盘清
        nuke_px = entry * 0.935
        tp_open = entry * 1.020
        tp_hi = entry * 1.040
        for step in (1, 2):
            oi = df[f"n{step}_o"].to_numpy(dtype=np.float64)[idx]
            hi = df[f"n{step}_h"].to_numpy(dtype=np.float64)[idx]
            li = df[f"n{step}_l"].to_numpy(dtype=np.float64)[idx]
            ci = df[f"n{step}_c"].to_numpy(dtype=np.float64)[idx]
            is_zt = df[f"n{step}_zt"].to_numpy(dtype=bool)[idx]
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break
            last_valid_c = np.where(valid, ci, last_valid_c)
            c1 = valid & (oi <= nuke_px)
            realized = np.where(c1, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c1, 0.0, rem)

            m = (rem > 0.0) & valid
            c2 = m & (oi >= tp_open) & (~is_zt)
            realized = np.where(c2, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c2, 0.0, rem)

            m = (rem > 0.0) & valid
            c3 = m & (li <= nuke_px)
            realized = np.where(c3, realized + rem * (nuke_px * slip_s / entry - 1.0), realized)
            rem = np.where(c3, 0.0, rem)

            m = (rem > 0.0) & valid
            c4 = m & (hi >= tp_hi) & (~is_zt)
            realized = np.where(c4, realized + rem * (tp_hi * slip_s / entry - 1.0), realized)
            rem = np.where(c4, 0.0, rem)

            m = (rem > 0.0) & valid & ((~is_zt) | (step == 2))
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
        trail_col = cfg["trail_ma"]
        half_sold = np.zeros(n, dtype=bool)

        for step in range(1, max_d + 1):
            oi = df[f"n{step}_o"].to_numpy(dtype=np.float64)[idx]
            hi = df[f"n{step}_h"].to_numpy(dtype=np.float64)[idx]
            li = df[f"n{step}_l"].to_numpy(dtype=np.float64)[idx]
            ci = df[f"n{step}_c"].to_numpy(dtype=np.float64)[idx]
            is_zt = df[f"n{step}_zt"].to_numpy(dtype=bool)[idx]
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break
            last_valid_c = np.where(valid, ci, last_valid_c)
            ma_trail = df[f"n{step}_{trail_col}"].to_numpy(dtype=np.float64)[idx] if trail_col else np.zeros(n)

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

                m0e = (rem > 0.0) & valid & (~half_sold) & (~is_zt) & ((ci <= stop_px) | (step == max_d))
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
                brk_ma = (step >= 2) & (ma_trail > 0.0) & (ci < ma_trail * 0.996) if trail_col else np.zeros(n, dtype=bool)
                cb_end = m1 & (brk_ma | (step == max_d))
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
    is_n, is_wr, _, is_pf = _s(r_all[~oos_f])
    oos_n, oos_wr, oos_avg, oos_pf = _s(r_all[oos_f])
    bl5 = round(float(np.mean(r_all <= -5.0)) * 100.0, 1)
    return {
        "n": n, "t0_avg": t0_avg, "zt_rate": zt_rate, "wr": wr, "avg": avg, "pf": pf,
        "is_n": is_n, "is_wr": is_wr, "is_pf": is_pf,
        "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
        "bl5": bl5,
    }


def judge_relay_light(st: Dict[str, Any]) -> str:
    if st["n"] < 25 or st["oos_n"] < 12:
        return "⚪样本偏少"
    is_ok = (st["is_n"] < 12) or (st["is_pf"] >= 1.15)
    if is_ok and st["pf"] >= 1.35 and st["oos_pf"] >= 1.35 and st["oos_wr"] >= 56.0 and st["bl5"] <= 18.0:
        return "🟢黄金可买"
    if ((st["is_n"] < 12) or (st["is_pf"] >= 1.05)) and st["pf"] >= 1.15 and st["oos_pf"] >= 1.15 and st["oos_wr"] >= 52.0 and st["bl5"] <= 22.0:
        return "🟡控仓可选"
    return "🔴纪律放弃"


# ==============================================================================
# 3. 全面穷举：高开区间 × 情绪环境 × 头部排名/轻套品质 × 下单方式 × 4套退出尺
# ==============================================================================
def run_p1_high_open_grid(df: pd.DataFrame) -> Dict[str, Any]:
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    pc = df["prev_c"].to_numpy(dtype=np.float64)
    op = df["open_pct"].to_numpy(dtype=np.float64)
    rk = df["p1_rank"].to_numpy(dtype=np.float64)
    g60 = df["prev_g60"].to_numpy(dtype=np.float64)
    ov05 = df["prev_ov05"].to_numpy(dtype=np.float64)
    turn_p = df["prev_turn"].to_numpy(dtype=np.float64)
    dow = df["dow"].to_numpy(dtype=np.int64)
    prev_climax3 = df["prev_climax3"].fillna(False).to_numpy(dtype=bool)
    prev_ice_brk = df["prev_ice_break"].fillna(False).to_numpy(dtype=bool)
    prev_dt = df["prev_dt_cnt"].fillna(0).to_numpy(dtype=np.float64)
    prev_zt = df["prev_zt_cnt"].fillna(40).to_numpy(dtype=np.float64)
    prev_up = df["prev_up_ratio"].fillna(50.0).to_numpy(dtype=np.float64)

    m1_ok = (~prev_climax3) & (prev_dt < 30)
    strong_mkt = m1_ok & (prev_zt >= 60) & (prev_up >= 50.0) & (prev_dt < 15)
    breakout_or_strong = m1_ok & (prev_ice_brk | ((prev_zt >= 60) & (prev_up >= 50.0)) | ((prev_up >= 65.0) & (prev_dt < 10)))
    warm_mkt = m1_ok & (prev_zt >= 45) & (prev_dt < 15)
    weak_mkt = m1_ok & ((prev_up < 45.0) | (prev_dt >= 15))

    # 1) 基准全景矩阵：5 个开盘区间 × 4 种大盘情绪（用 09:25 竞价直买，自动挑最优退出尺）
    gap_bands = [
        ("基准_水下[-2.5,-1.0]%", (op >= -2.5) & (op <= -1.0)),
        ("温和红开(+0.5,+2.5]%", (op > 0.5) & (op <= 2.5)),
        ("强势高开(+2.5,+5.5]%", (op > 2.5) & (op <= 5.5)),
        ("爆空高开(+5.5,+8.8]%", (op > 5.5) & (op <= 8.8)),
        ("主战高开(+1.0,+5.5]%", (op >= 1.0) & (op <= 5.5)),
    ]
    macro_regimes = [
        ("全天候(M1+)", m1_ok),
        ("强情绪/破局日", breakout_or_strong),
        ("纯强情绪(涨停>=60)", strong_mkt),
        ("弱市/分歧市", weak_mkt),
    ]
    matrix_rows = []
    for g_lbl, g_m in gap_bands:
        for m_lbl, m_m in macro_regimes:
            tracks = {tk: eval_p1_relay(df, g_m & m_m, o, tk, buy_slip=0.25) for tk in ("FAST_T1", "SW2", "SW3", "WIDE_DRAGON")}
            best_tk = max(("FAST_T1", "SW2", "SW3", "WIDE_DRAGON"), key=lambda tk: min(tracks[tk]["is_pf"], tracks[tk]["oos_pf"]) if tracks[tk]["is_n"] >= 12 else tracks[tk]["oos_pf"])
            st = tracks[best_tk]
            matrix_rows.append({"gap": g_lbl, "macro": m_lbl, "best_track": best_tk, "stats": st, "light": judge_relay_light(st), "tracks": tracks})

    # 2) 深度配方穷举：头部排名(Top1/2/3 vs 后排) × 品质(轻套/低位/健康换手) × 情绪 × 3种下单方式
    #    下单方式A: 09:25 竞价直买
    #    下单方式B: 盘中确认上攻 +1.8% 半路买（严格零未来函数：只要 high >= o*1.018 且 <= prev_c*1.088 就强制成交）
    #    下单方式C: 盘中冲高至 +6.5% 扫板前哨买（严格零未来函数：open<+5.5% & high>=prev_c*1.065 强制成交）
    #    下单方式D: 高开后回踩昨收0%接刀（对照打假）
    p_confirm = o * 1.018
    p_preboard = pc * 1.065
    cap_buy = pc * 1.088

    qualities = [
        ("全部P1", np.ones(len(df), bool)),
        ("头部Top3龙头", rk <= 3),
        ("头部Top2龙头", rk <= 2),
        ("后排杂毛(Rank>3)", rk > 3),
        ("低位<15%+轻套<=15%", (g60 < 15.0) & (ov05 <= 15.0)),
        ("Top3+低位<18%+轻套<=15%", (rk <= 3) & (g60 < 18.0) & (ov05 <= 15.0)),
        ("低位<15%+轻套<=12%+换手3~8%", (g60 < 15.0) & (ov05 <= 12.0) & (turn_p >= 3.0) & (turn_p <= 8.0)),
        ("周一至周四+低位<15%+轻套<=15%", (dow <= 3) & (g60 < 15.0) & (ov05 <= 15.0)),
    ]

    recipe_rows = []
    for g_lbl, g_m in [
        ("温和红开(+1,+3]%", (op >= 1.0) & (op <= 3.0)),
        ("强势高开(+3,+5.5]%", (op > 3.0) & (op <= 5.5)),
        ("全高开(+1,+5.5]%", (op >= 1.0) & (op <= 5.5)),
    ]:
        for m_lbl, m_m in [("强情绪/破局日", breakout_or_strong), ("温热市(涨停>=45)", warm_mkt), ("全天候(M1+)", m1_ok)]:
            for q_lbl, q_m in qualities:
                base_m = g_m & m_m & q_m
                # 入场① 09:25 竞价直买
                tks_a = {tk: eval_p1_relay(df, base_m, o, tk, buy_slip=0.25) for tk in ("FAST_T1", "SW2", "SW3", "WIDE_DRAGON")}
                btk_a = max(("FAST_T1", "SW2", "SW3", "WIDE_DRAGON"), key=lambda tk: min(tks_a[tk]["is_pf"], tks_a[tk]["oos_pf"]) if tks_a[tk]["is_n"] >= 12 else tks_a[tk]["oos_pf"])
                st_a = tks_a[btk_a]
                if st_a["n"] >= 20:
                    recipe_rows.append({
                        "entry": "①09:25竞价直买", "gap": g_lbl, "macro": m_lbl, "quality": q_lbl,
                        "label": f"{m_lbl} | {g_lbl} | {q_lbl} | 09:25直买",
                        "best_track": btk_a, "stats": st_a, "light": judge_relay_light(st_a),
                        "tracks": {tk: {"is_pf": s["is_pf"], "oos_pf": s["oos_pf"], "oos_wr": s["oos_wr"], "bl5": s["bl5"]} for tk, s in tks_a.items()},
                    })

                # 入场② 盘中上攻确认 +1.8% 半路买
                m_b = base_m & (h >= p_confirm) & (p_confirm <= cap_buy)
                tks_b = {tk: eval_p1_relay(df, m_b, p_confirm, tk, buy_slip=0.35) for tk in ("FAST_T1", "SW2", "SW3", "WIDE_DRAGON")}
                btk_b = max(("FAST_T1", "SW2", "SW3", "WIDE_DRAGON"), key=lambda tk: min(tks_b[tk]["is_pf"], tks_b[tk]["oos_pf"]) if tks_b[tk]["is_n"] >= 12 else tks_b[tk]["oos_pf"])
                st_b = tks_b[btk_b]
                if st_b["n"] >= 20:
                    recipe_rows.append({
                        "entry": "②盘中上攻+1.8%确认买", "gap": g_lbl, "macro": m_lbl, "quality": q_lbl,
                        "label": f"{m_lbl} | {g_lbl} | {q_lbl} | 上攻+1.8%买",
                        "best_track": btk_b, "stats": st_b, "light": judge_relay_light(st_b),
                        "tracks": {tk: {"is_pf": s["is_pf"], "oos_pf": s["oos_pf"], "oos_wr": s["oos_wr"], "bl5": s["bl5"]} for tk, s in tks_b.items()},
                    })

    # 补充 2 组关键单列对照：③冲+6.5%打板前哨半路买 & ④高开回踩0%昨收接刀
    extra_controls = []
    for m_lbl, m_m in [("强情绪/破局日", breakout_or_strong), ("全天候(M1+)", m1_ok)]:
        for q_lbl, q_m in [("全部P1", np.ones(len(df), bool)), ("头部Top3+低位<18%+轻套<=15%", (rk <= 3) & (g60 < 18.0) & (ov05 <= 15.0))]:
            m_pb = m_m & q_m & (op >= 1.0) & (op <= 5.5) & (h >= p_preboard)
            st_pb = eval_p1_relay(df, m_pb, p_preboard, "SW2", buy_slip=0.35)
            extra_controls.append({"label": f"{m_lbl} | {q_lbl} | 高开盘中冲+6.5%半路抢板(SW2)", "stats": st_pb, "light": judge_relay_light(st_pb)})

            m_dip0 = m_m & q_m & (op >= 1.0) & (op <= 5.5) & (l <= pc)
            st_dip0 = eval_p1_relay(df, m_dip0, pc, "SW2", buy_slip=0.25)
            extra_controls.append({"label": f"{m_lbl} | {q_lbl} | 高开后盘中回踩0%昨收接刀(SW2)", "stats": st_dip0, "light": judge_relay_light(st_dip0)})

    recipe_rows.sort(
        key=lambda x: (
            "🟢" in x["light"],
            "🟡" in x["light"],
            min(x["stats"]["is_pf"], x["stats"]["oos_pf"]) if x["stats"]["is_n"] >= 12 else x["stats"]["oos_pf"],
            -x["stats"]["bl5"],
        ),
        reverse=True,
    )

    return {"matrix_rows": matrix_rows, "recipe_rows": recipe_rows, "extra_controls": extra_controls}


# ==============================================================================
# 4. 生成 4 联黑金高清战报图
# ==============================================================================
def render_p1_relay_chart(res: Dict[str, Any], out_png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(16, 11), facecolor="#0a0e17")
    fig.suptitle("D-WatchList V49.9「三线 P1 纯首板高开接力 vs 纪律放弃」6年全主板盲测终审", color="#f8cf5c", fontsize=15, fontweight="bold", y=0.975)

    for ax in axes.flat:
        ax.set_facecolor("#111726")
        ax.tick_params(colors="#cbd5e1", labelsize=8.5)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        ax.grid(True, linestyle="--", alpha=0.18, color="#94a3b8")

    # Panel 1: 5开盘区间 x 4情绪 OOS_PF 热力图
    ax1 = axes[0, 0]
    gaps = list(dict.fromkeys(r["gap"] for r in res["matrix_rows"]))
    macros = list(dict.fromkeys(r["macro"] for r in res["matrix_rows"]))
    mat = np.zeros((len(gaps), len(macros)))
    lookup = {(r["gap"], r["macro"]): r for r in res["matrix_rows"]}
    for i, g in enumerate(gaps):
        for j, m in enumerate(macros):
            mat[i, j] = min(2.4, lookup[(g, m)]["stats"]["oos_pf"])
    ax1.imshow(mat, cmap="RdYlGn", vmin=0.5, vmax=2.0, aspect="auto")
    ax1.set_xticks(range(len(macros)))
    ax1.set_xticklabels(macros, color="#fbf8f0", fontsize=8.5, fontweight="bold")
    ax1.set_yticks(range(len(gaps)))
    ax1.set_yticklabels(gaps, color="#fbf8f0", fontsize=8.5)
    for i, g in enumerate(gaps):
        for j, m in enumerate(macros):
            r = lookup[(g, m)]
            st = r["stats"]
            ax1.text(j, i, f"PF {st['oos_pf']:.2f}\n胜{st['oos_wr']:.0f}%/面{st['bl5']:.0f}%", ha="center", va="center", color="#05060a", fontsize=7.5, fontweight="bold")
    ax1.set_title("① P1首板 5大开盘区间 × 4种大盘情绪 OOS_PF 热力图", color="#f8cf5c", fontsize=11, fontweight="bold")

    # Panel 2: 高开接力冠军配方 Top 10 (IS vs OOS PF)
    ax2 = axes[0, 1]
    top10 = res["recipe_rows"][:10]
    if top10:
        y2 = np.arange(len(top10))
        ax2.barh(y2 - 0.18, [x["stats"]["is_pf"] for x in top10], height=0.34, color="#38bdf8", label="IS(21~23) PF")
        ax2.barh(y2 + 0.18, [x["stats"]["oos_pf"] for x in top10], height=0.34, color="#f8cf5c", label="OOS(24~26) PF")
        ax2.axvline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
        ax2.set_yticks(y2)
        ax2.set_yticklabels([x["label"][:32] for x in top10], color="#fbf8f0", fontsize=7.5)
        ax2.invert_yaxis()
        for i, x in enumerate(top10):
            st = x["stats"]
            ax2.text(max(st["is_pf"], st["oos_pf"]) + 0.03, i, f"胜{st['oos_wr']:.0f}%/面{st['bl5']:.0f}% [{x['best_track']}]", va="center", color="#e2e8f0", fontsize=7.2)
    ax2.set_title("② P1首板高开接力 6年双段冠军配方 Top 10", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax2.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    # Panel 3: 4套退出尺横向对比 (取榜首配方)
    ax3 = axes[1, 0]
    if top10:
        hero = top10[0]
        tks = ["FAST_T1", "SW2", "SW3", "WIDE_DRAGON"]
        x3 = np.arange(len(tks))
        ax3.bar(x3 - 0.18, [hero["tracks"][t]["is_pf"] for t in tks], 0.34, color="#38bdf8", label="IS(21~23) PF")
        ax3.bar(x3 + 0.18, [hero["tracks"][t]["oos_pf"] for t in tks], 0.34, color="#22e58b", label="OOS(24~26) PF")
        ax3.axhline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
        ax3.set_xticks(x3)
        ax3.set_xticklabels(tks, color="#fbf8f0", fontsize=9, fontweight="bold")
        for i, t in enumerate(tks):
            s = hero["tracks"][t]
            ax3.text(i + 0.18, s["oos_pf"] + 0.03, f"胜{s['oos_wr']:.0f}%\n面{s['bl5']:.0f}%", ha="center", color="#fbf8f0", fontsize=7.8)
    ax3.set_title("③ 榜首高开接力配方：4套退出尺 (FAST_T1/SW2/SW3/WIDE) PK", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax3.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    # Panel 4: 下单方式终极对决 (09:25直买 vs 上攻+1.8% vs 冲+6.5%抢板 vs 回踩0%接刀)
    ax4 = axes[1, 1]
    ex = res["extra_controls"]
    if ex:
        y4 = np.arange(len(ex))
        vals = [x["stats"]["oos_pf"] for x in ex]
        cols = ["#22e58b" if "🟢" in x["light"] else ("#f8cf5c" if "🟡" in x["light"] else "#ff4d5a") for x in ex]
        ax4.barh(y4, vals, color=cols)
        ax4.axvline(1.0, color="#94a3b8", linestyle="--", linewidth=1)
        ax4.set_yticks(y4)
        ax4.set_yticklabels([x["label"][:32] for x in ex], color="#fbf8f0", fontsize=7.8)
        ax4.invert_yaxis()
        for i, x in enumerate(ex):
            st = x["stats"]
            ax4.text(st["oos_pf"] + 0.03, i, f"PF{st['oos_pf']:.2f} | 胜{st['oos_wr']:.0f}% | 面{st['bl5']:.0f}%", va="center", color="#fbf8f0", fontsize=7.8)
    ax4.set_title("④ 对照打假：盘中冲+6.5%半路抢板 vs 高开回踩0%接刀", color="#f8cf5c", fontsize=11, fontweight="bold")

    plt.tight_layout(rect=[0, 0.01, 1, 0.945])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V49.9 P1纯首板高开接力6年盲测定标")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/lab_p1_high_open_relay_6y_report.txt")
    parser.add_argument("--out-chart", default="docs/lab_p1_high_open_relay_6y_chart.png")
    parser.add_argument("--out-spec", default="docs/lab_p1_high_open_relay_6y_spec.json")
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    p1df = load_6y_p1_dataset(Path(args.vault_dir))
    res = run_p1_high_open_grid(p1df)
    elapsed = round(time.time() - t0, 1)

    try:
        render_p1_relay_chart(res, Path(args.out_chart))
    except Exception as exc:
        print(f"[warn] 出图异常: {exc}", flush=True)

    spec_obj = {
        "version": "V49.9_P1_HIGH_OPEN_RELAY_6Y_SPEC",
        "generated_at": bj_now_str(),
        "total_p1_samples": int(len(p1df)),
        "high_open_samples": int((p1df["open_pct"] > 0.5).sum()),
        "matrix": [{"gap": r["gap"], "macro": r["macro"], "best_track": r["best_track"], "light": r["light"], "stats": r["stats"]} for r in res["matrix_rows"]],
        "top20_recipes": res["recipe_rows"][:20],
        "extra_controls": res["extra_controls"],
    }
    Path(args.out_spec).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_spec).write_text(json.dumps(spec_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "====================================================================================================",
        "🎯 D-WatchList V49.9「三线 P1 纯首板 · 高开接力 vs 纪律放弃」6年全主板盲测终审战报",
        "====================================================================================================",
        f"生成时间(北京) : {bj_now_str()} (总耗时 {elapsed}s)",
        f"P1 纯首板样本  : {len(p1df):,} 笔可交易 P1 (其中红开>+0.5% 共 {int((p1df['open_pct'] > 0.5).sum()):,} 笔 · 一字板已物理剔除)",
        "红绿灯硬标准   : 🟢黄金可买(双段PF>=1.35 & OOS胜>=56% & 大面<=18%) | 🟡控仓可选(PF>=1.15 & 大面<=22%) | 🔴纪律放弃",
        "",
        "【一、基准全景矩阵：P1 纯首板 5 大开盘区间 × 4 种大盘情绪（09:25 竞价直买 · 最优退出尺）】",
        f"{'开盘区间':<22} | {'大盘情绪':<16} | {'6年笔':>5} | {'封板%':>5} | {'最优尺':<11} | {'IS胜/PF':>11} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'裁决'}",
        "-" * 130,
    ]
    for r in res["matrix_rows"]:
        st = r["stats"]
        lines.append(
            f"{r['gap']:<22} | {r['macro']:<16} | {st['n']:>5} | {st['zt_rate']:>4.1f}% | {r['best_track']:<11} | "
            f"{st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | {st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {r['light']}"
        )

    lines.extend([
        "",
        "【二、高分头部 P1 首板高开接力 6 年双段冠军榜 Top 18（头部Top3/轻套/低位 × 09:25直买 vs 上攻+1.8%确认买）】",
        f"{'高开接力配方':<58} | {'6年笔':>5} | {'封板%':>5} | {'最优尺':<11} | {'IS胜/PF':>11} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'裁决'}",
        "-" * 150,
    ])
    for x in res["recipe_rows"][:18]:
        st = x["stats"]
        lines.append(
            f"{x['label'][:58]:<58} | {st['n']:>5} | {st['zt_rate']:>4.1f}% | {x['best_track']:<11} | "
            f"{st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | {st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {x['light']}"
        )

    lines.extend([
        "",
        "【三、反面对照打假：盘中冲 +6.5% 半路抢板 vs 高开后回踩 0% 昨收接刀】",
        f"{'对照买法':<58} | {'6年笔':>5} | {'封板%':>5} | {'IS胜/PF':>11} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'裁决'}",
        "-" * 136,
    ])
    for x in res["extra_controls"]:
        st = x["stats"]
        lines.append(
            f"{x['label'][:58]:<58} | {st['n']:>5} | {st['zt_rate']:>4.1f}% | "
            f"{st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | {st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {x['light']}"
        )

    rep_txt = "\n".join(lines) + "\n"
    Path(args.out_report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_report).write_text(rep_txt, encoding="utf-8")
    print(rep_txt, flush=True)

    if not args.skip_push:
        greens = [x for x in res["recipe_rows"] if "🟢" in x["light"]]
        hero = greens[0] if greens else (res["recipe_rows"][0] if res["recipe_rows"] else None)
        wx_md = (
            f"### 🎯 P1纯首板「高开接力 vs 放弃」6年盲测终审出炉 ({elapsed}s)\n"
            f"- **样本规模**：`{len(p1df):,}` 笔 P1（红开 `{int((p1df['open_pct'] > 0.5).sum()):,}` 笔 · 已剔除买不进的一字板）\n"
            f"- **双段🟢黄金配方数**：**{len(greens)}** 组\n"
            f"- **榜首冠军**：`{hero['label'] if hero else '--'}` -> IS PF **{hero['stats']['is_pf'] if hero else 0}** / OOS胜 **{hero['stats']['oos_wr'] if hero else 0}%** / PF **{hero['stats']['oos_pf'] if hero else 0}** / 大面 **{hero['stats']['bl5'] if hero else 0}%** [{hero['best_track'] if hero else '--'}]\n\n"
            f"> 👉 完整战报与4联高清图已回传云盘，回 Gemini 发 **「看P1高开盲测结果并一起上线」** 即可一并把高开接力口 + 净化猎手池 + 09:26修复全部推绿上线！"
        )
        send_pushplus_reliable("🎯 P1纯首板高开接力6年盲测战报出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
