#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V49.7 全池「可买成交区 vs 纪律放弃区」× 4套持有周期(SW2/SW3/SW5/SW8波段) 6年全主板穷举定标实验室
(lab_buy_abandon_zones_6y.py · 100% 物理隔离实盘配置与个人账本 · 零未来函数 · IS/OOS 双段盲测)

核心使命：彻底回答用户实盘最关心的 4 个核心问题，生成可直接贴在每只股票卡片上的「红绿灯买卖区间规范」：
1. 【纯三线 P1 首板 / P2 跳空 / P3 起势】：
   - 对比 9 种真实买点（09:25 深水破带 / 水下甜区 / 微绿平开 / 温和红开+0.5~+2.5% / 强势高开+2.5~+5.5% / 爆空>+5.5% / 红开后跳水砸绿接刀 / 14:50 缩量走低洗盘吸 / 14:50 放量砸绿吸）；
   - 横向 PK 4 套持有周期（SW2 2日快刀 / SW3 现行3日 / SW5 5日骑龙 / SW8_MA10 8日趋势波段），
     用 6 年 436 万股日验明“10:30 后/尾盘缩量走低买，过几天曲线更好”到底在哪个池、哪个周期成立！
2. 【独立猎手 · 深水低开猛吸专题】：
   - 全位置拆解深水核按钮区 [-9.5%,-5.0%] 与深水错杀区 [-5.0%,-2.0%]；
   - 对比：无支撑乱抄 vs 砸在 MA5/MA10/MA20 强支撑上 + 轻套 ov05<=15%；
   - 对比入场方式：① 09:25 竞价直接挂单吸 vs ② 盘中拐头反弹 +1.5%/+2.0% 企稳吸（过滤一路按跌停） vs ③ 尾盘承接收稳吸。
3. 【三线备选/预启动池 (Near-Launch)】：
   - 对比 09:25 提前买 vs 盘中放量点火(+2%~+4%)买 vs 尾盘确认买，配 4 套持有周期。
4. 自动产出可直接挂载到股票卡片上的结构化规则 JSON (docs/lab_buy_abandon_zones_6y_spec.json) + 完整战报 + 4 联热力/对比高清图！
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
# 1. 加载 6 年全主板本地数据库 & 严格因果还原 P1 / P2 / P3 / 备选 / 未来 8 日行情
# ==============================================================================
def load_6y_zones_dataset(vault_dir: Path) -> pd.DataFrame:
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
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

    i_cols = ["code", "date", "ma5", "ma10", "ma20", "pos_250", "gain60", "vr5", "udv10", "winner", "scr", "ov05", "lights", "eff_res_dist"]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")
    df = df[~df["is_st_day"].fillna(False)].copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)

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

    # T-1 当日特征（全部在 T-1 盘后已锁定，供 T0 交易日严格因果使用！）
    g = df.groupby("code", sort=False)
    df["amt20_t0"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    df["amt_wan_t0"] = df["amount"].fillna(0.0) / 10000.0
    df["prev_c_for_t0"] = g["close_qfq"].shift(1)
    df["prev_h_for_t0"] = g["high_qfq"].shift(1)
    df["cpos_t0"] = np.where((df["high_qfq"] - df["low_qfq"]) > 1e-6, (df["close_qfq"] - df["low_qfq"]) / (df["high_qfq"] - df["low_qfq"]), 0.5)
    df["is_flat_zt_t0"] = df["is_zt"].fillna(False) & ((df["high_qfq"] - df["low_qfq"]) <= np.maximum(0.01, df["close_qfq"] * 0.0015))
    df["zt_prev1"] = g["is_zt"].shift(1).fillna(False)
    df["zt_prev2"] = g["is_zt"].shift(2).fillna(False)
    df["chg_prev1"] = g["_chg0"].shift(1).fillna(0.0)

    # 在每个交易日按 V48.0 SSOT 精确打标：是否入选 P1 / P2 / P3 / 备选预启动池（然后统一 shift(1) 成为次日可买的 T+1 池！）
    # 1) P1 纯首板回踩（四重纯首板硬隔离 + ov05<=22 + g60<=35 + turn 3~10 + amt20>=5000 + dist>=4）
    p1_day = (
        df["is_zt"].fillna(False) & (~df["is_flat_zt_t0"])
        & (~df["zt_prev1"]) & (~df["zt_prev2"]) & (df["chg_prev1"] < 9.5)
        & (df["close_qfq"] >= 2.5) & (df["amt_wan_t0"] >= 4000.0) & (df["amt20_t0"] >= 5000.0)
        & (df["gain60"].fillna(99.0) <= 35.0) & (df["ov05"].fillna(99.0) <= 22.0)
        & (df["turn_hist"].fillna(0.0) >= 3.0) & (df["turn_hist"].fillna(99.0) <= 10.0)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    # 2) P2 跳空强势（跳空>=1%不补昨高 + cpos>=0.60 + pos250<=50 + win<=70 + ov05<=18 + turn 2~8 + amt20>=8000 + dist>=4）
    gap_pct_t0 = np.where(df["prev_c_for_t0"] > 0, (df["open_qfq"] / df["prev_c_for_t0"] - 1.0) * 100.0, 0.0)
    p2_day = (
        (~df["is_zt"].fillna(False)) & (df["prev_h_for_t0"] > 0)
        & (gap_pct_t0 >= 1.0) & (df["low_qfq"] >= df["prev_h_for_t0"])
        & (df["cpos_t0"] >= 0.60) & (df["close_qfq"] >= 2.5)
        & (df["amt_wan_t0"] >= 6000.0) & (df["amt20_t0"] >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 50.0) & (df["winner"].fillna(99.0) <= 70.0)
        & (df["ov05"].fillna(99.0) <= 18.0)
        & (df["turn_hist"].fillna(0.0) >= 2.0) & (df["turn_hist"].fillna(99.0) <= 8.0)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    # 3) P3 起势主线(P4)（3.6~8.8% + cpos>=0.55 + turn 2.5~6.8 + amt20>=8000 + lights 3~4 + SCR>=14 + vr5 1.05~2.0 + dist>=4）
    p3_day = (
        (~df["is_zt"].fillna(False)) & (df["close_qfq"] > df["open_qfq"])
        & (df["_chg0"] >= 3.6) & (df["_chg0"] <= 8.8) & (df["cpos_t0"] >= 0.55)
        & (df["close_qfq"] >= 2.5) & (df["amt_wan_t0"] >= 6000.0) & (df["amt20_t0"] >= 8000.0)
        & (df["pos_250"].fillna(99.0) <= 60.0) & (df["gain60"].fillna(99.0) <= 38.0)
        & (df["scr"].fillna(0.0) >= 14.0) & (df["lights"].fillna(0) >= 3) & (df["lights"].fillna(9) <= 4)
        & (df["vr5"].fillna(0.0) >= 1.05) & (df["vr5"].fillna(9.0) <= 2.0)
        & (df["turn_hist"].fillna(0.0) >= 2.5) & (df["turn_hist"].fillna(99.0) <= 6.8)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )
    # 4) 三线备选/预启动池（差一步进启动区：未进正式三线，但涨幅1.0~3.6%、轻套ov05<=18%、距压>=4%、均额>=6000万、2~4灯、SCR>=12）
    near_day = (
        (~p1_day) & (~p2_day) & (~p3_day) & (~df["is_zt"].fillna(False))
        & (df["close_qfq"] >= df["open_qfq"]) & (df["_chg0"] >= 1.0) & (df["_chg0"] < 3.6)
        & (df["amt20_t0"] >= 6000.0) & (df["pos_250"].fillna(99.0) <= 55.0) & (df["gain60"].fillna(99.0) <= 35.0)
        & (df["ov05"].fillna(99.0) <= 18.0) & (df["scr"].fillna(0.0) >= 12.0)
        & (df["lights"].fillna(0) >= 2) & (df["vr5"].fillna(0.0) >= 0.85) & (df["vr5"].fillna(9.0) <= 1.8)
        & (df["eff_res_dist"].fillna(0.0) >= 4.0)
    )

    df["_p1_sig"] = p1_day
    df["_p2_sig"] = p2_day
    df["_p3_sig"] = p3_day
    df["_near_sig"] = near_day

    # 严格 shift(1) 映射到次日 T0（即昨选今战池！）
    df["t1_p1"] = g["_p1_sig"].shift(1).fillna(False)
    df["t1_p2"] = g["_p2_sig"].shift(1).fillna(False)
    df["t1_p3"] = g["_p3_sig"].shift(1).fillna(False)
    df["t1_near"] = g["_near_sig"].shift(1).fillna(False)

    df["prev_c"] = g["close_qfq"].shift(1)
    df["prev_v"] = g["vol"].shift(1)
    df["prev_chg"] = g["_chg0"].shift(1).fillna(0.0)
    df["prev_zt"] = g["is_zt"].shift(1).fillna(False)
    df["prev_g60"] = g["gain60"].shift(1).fillna(0.0)
    df["prev_ov05"] = g["ov05"].shift(1).fillna(15.0)
    df["prev_amt20"] = g["amt20_t0"].shift(1).fillna(0.0)
    df["prev_ma5"] = g["ma5"].shift(1).fillna(0.0)
    df["prev_ma10"] = g["ma10"].shift(1).fillna(0.0)
    df["prev_ma20"] = g["ma20"].shift(1).fillna(0.0)
    df["prev_udv10"] = g["udv10"].shift(1).fillna(1.0)
    df["prev2_chg"] = g["_chg0"].shift(2).fillna(0.0)

    # T0 当日特征
    pc = df["prev_c"].to_numpy(dtype=np.float64)
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    c = df["close_qfq"].to_numpy(dtype=np.float64)
    df["open_pct"] = np.where(pc > 0, (o / pc - 1.0) * 100.0, 0.0)
    df["hi_pct"] = np.where(pc > 0, (h / pc - 1.0) * 100.0, 0.0)
    df["lo_pct"] = np.where(pc > 0, (l / pc - 1.0) * 100.0, 0.0)
    df["chg_pct"] = np.where(pc > 0, (c / pc - 1.0) * 100.0, 0.0)
    df["vol_vs_prev"] = np.where(df["prev_v"] > 0, df["vol"] / df["prev_v"], 1.0)
    df["is_unbuyable_zt"] = df["is_zt"].fillna(False) & ((h - l) <= np.maximum(0.01, c * 0.0015)) & (df["open_pct"] >= 9.5)
    df["is_dt_open"] = (df["open_pct"] <= -9.5) & ((h - l) <= np.maximum(0.01, c * 0.0015))

    # 未来 8 个交易日完整行情 + MA5 / MA10（供 SW2 / SW3 / SW5 / SW8_MA10 精确结算）
    g2 = df.groupby("code", sort=False)
    for k in range(1, 9):
        df[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        df[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        df[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        df[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        df[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)
        df[f"n{k}_ma5"] = g2["ma5"].shift(-k)
        df[f"n{k}_ma10"] = g2["ma10"].shift(-k)

    df = df[(df["date"] >= "2021-01-01") & (df["prev_c"] > 0) & (df["open_qfq"] > 0) & (df["n1_c"] > 0) & (~df["is_unbuyable_zt"]) & (~df["is_dt_open"])].copy()
    df["year"] = df["date"].str.slice(0, 4).astype(int)
    df["is_oos"] = df["year"] >= 2024
    print(
        f"✅ 6年全池区间底座就绪: {len(df):,} 股日 | P1={int(df['t1_p1'].sum()):,} | P2={int(df['t1_p2'].sum()):,} | "
        f"P3={int(df['t1_p3'].sum()):,} | 备选={int(df['t1_near'].sum()):,} | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return df


# ==============================================================================
# 2. 4 套持有/退出周期精准向量化仿真器 (SW2 / SW3 / SW5骑龙 / SW8_MA10波段)
# ==============================================================================
HOLD_TRACKS = {
    "SW2": {"max_d": 2, "half": 1.035, "full": 1.070, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": None, "early_low": True},
    "SW3": {"max_d": 3, "half": 1.035, "full": 1.070, "be": 1.003, "stop_close": 0.970, "nuke": 0.935, "trail_ma": "ma5", "early_low": True},
    "SW5": {"max_d": 5, "half": 1.035, "full": 1.100, "be": 1.003, "stop_close": 0.950, "nuke": 0.935, "trail_ma": "ma5", "early_low": False},
    "SW8_MA10": {"max_d": 8, "half": 1.050, "full": 1.150, "be": 1.005, "stop_close": 0.945, "nuke": 0.935, "trail_ma": "ma10", "early_low": False},
}


def eval_zone_track(
    df: pd.DataFrame,
    mask: np.ndarray,
    entry_px_arr: np.ndarray,
    track_key: str = "SW3",
    buy_slip: float = 0.20,
    sell_slip: float = 0.20,
    fee: float = 0.20,
) -> Dict[str, Any]:
    idx = np.flatnonzero(np.asarray(mask, dtype=bool))
    n = len(idx)
    if n == 0:
        return {"n": 0, "t0_avg": 0.0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    raw_e = entry_px_arr[idx]
    ve = np.isfinite(raw_e) & (raw_e > 0.0)
    if not np.all(ve):
        idx = idx[ve]
        raw_e = raw_e[ve]
        n = len(idx)
        if n == 0:
            return {"n": 0, "t0_avg": 0.0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    cfg = HOLD_TRACKS[track_key]
    entry = raw_e * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0
    c0 = df["close_qfq"].to_numpy(dtype=np.float64)[idx]
    oos_f = df["is_oos"].to_numpy(dtype=bool)[idx]
    t0_avg = round(float(np.mean((c0 / entry - 1.0) * 100.0)), 2)

    split_px = entry * cfg["half"]
    full_px = entry * cfg["full"]
    be_px = entry * cfg["be"]
    nuke_px = entry * cfg["nuke"]
    stop_px = entry * cfg["stop_close"]
    low_open_px = entry * 0.970
    max_d = int(cfg["max_d"])
    trail_col = cfg["trail_ma"]

    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    half_sold = np.zeros(n, dtype=bool)
    last_valid_c = df["n1_c"].to_numpy(dtype=np.float64)[idx]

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

        # 未卖半分支
        m0 = valid & (~half_sold)
        if np.any(m0):
            c1 = m0 & (oi <= nuke_px)
            realized = np.where(c1, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c1, 0.0, rem)

            if cfg["early_low"]:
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
            c5 = m0 & (hi >= split_px)
            realized = np.where(c5, realized + 0.5 * (np.maximum(oi, split_px) * slip_s / entry - 1.0), realized)
            rem = np.where(c5, 0.5, rem)
            half_sold = np.where(c5, True, half_sold)

            # 收盘止损或满期清仓
            m0e = (rem > 0.0) & valid & (~half_sold) & (~is_zt) & ((ci <= stop_px) | (step == max_d))
            realized = np.where(m0e, realized + rem * (ci * slip_s / entry - 1.0), realized)
            rem = np.where(m0e, 0.0, rem)

        # 已卖半分支 (守保本 + 冲全清 + 破MA5/MA10趋势线清 + 满期清)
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
        "n": n, "t0_avg": t0_avg, "wr": wr, "avg": avg, "pf": pf,
        "is_n": is_n, "is_wr": is_wr, "is_pf": is_pf,
        "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
        "bl5": bl5,
    }


def classify_zone_light(st: Dict[str, Any]) -> str:
    if st["n"] < 30 or st["oos_n"] < 15:
        return "⚪样本偏少"
    is_pass = (st["is_n"] < 15) or (st["is_pf"] >= 1.15)
    if is_pass and st["pf"] >= 1.35 and st["oos_pf"] >= 1.35 and st["oos_wr"] >= 56.0 and st["bl5"] <= 16.5:
        return "🟢黄金可买区"
    if ((st["is_n"] < 15) or (st["is_pf"] >= 1.02)) and st["pf"] >= 1.10 and st["oos_pf"] >= 1.10 and st["oos_wr"] >= 52.0 and st["bl5"] <= 20.0:
        return "🟡控仓可选区"
    return "🔴纪律放弃区"


# ==============================================================================
# 3. 运行全部 5 大池子的「可买区 vs 放弃区」× 4套持有周期全穷举
# ==============================================================================
def run_all_zone_tests(df: pd.DataFrame) -> Dict[str, Any]:
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    c = df["close_qfq"].to_numpy(dtype=np.float64)
    pc = df["prev_c"].to_numpy(dtype=np.float64)
    op = df["open_pct"].to_numpy(dtype=np.float64)
    chg = df["chg_pct"].to_numpy(dtype=np.float64)
    vr = df["vol_vs_prev"].to_numpy(dtype=np.float64)
    ma5_p = df["prev_ma5"].to_numpy(dtype=np.float64)
    ma10_p = df["prev_ma10"].to_numpy(dtype=np.float64)
    ma20_p = df["prev_ma20"].to_numpy(dtype=np.float64)
    g60 = df["prev_g60"].to_numpy(dtype=np.float64)
    ov05 = df["prev_ov05"].to_numpy(dtype=np.float64)
    amt20 = df["prev_amt20"].to_numpy(dtype=np.float64)
    m1_ok = (~df["prev_climax3"].fillna(False).to_numpy(dtype=bool)) & (df["prev_dt_cnt"].fillna(0).to_numpy(dtype=np.float64) < 30)

    # 1) 纯三线 P1 / P2 / P3 各自 9 大真实买卖区间 × 4 套持有周期
    three_line_zones: Dict[str, List[Dict[str, Any]]] = {}
    for p_key, p_col in [("P1_首板回踩", "t1_p1"), ("P2_跳空强势", "t1_p2"), ("P3_起势主线", "t1_p3")]:
        p_base = df[p_col].to_numpy(dtype=bool) & m1_ok
        dip_px = pc * 0.980  # 红开跳水至 -2.0% 强制成交价
        zones_def = [
            ("Z1_09:25深水破带[-7,-3.5)%", p_base & (op >= -7.0) & (op < -3.5), o, 0.20),
            ("Z2_09:25水下甜区[-3.5,-1.0]%", p_base & (op >= -3.5) & (op <= -1.0), o, 0.20),
            ("Z3_09:25微绿平开(-1.0,+0.5]%", p_base & (op > -1.0) & (op <= 0.5), o, 0.20),
            ("Z4_09:25温和红开(+0.5,+2.5]%直买", p_base & (op > 0.5) & (op <= 2.5), o, 0.20),
            ("Z5_09:25强势高开(+2.5,+5.5]%直买", p_base & (op > 2.5) & (op <= 5.5), o, 0.20),
            ("Z6_09:25爆空高开(>+5.5%)直买", p_base & (op > 5.5) & (op <= 9.2), o, 0.25),
            ("Z7_红开(>+0.5%)后盘中跳水砸绿接刀(-2%)", p_base & (op > 0.5) & (l <= dip_px), dip_px, 0.20),
            ("Z8_14:50尾盘缩量走低买(跌-4~0%&缩量&守MA10)", p_base & (chg >= -4.0) & (chg <= 0.0) & (vr <= 0.95) & (ma10_p > 0) & (c >= ma10_p * 0.995), c, 0.15),
            ("Z9_14:50尾盘放量砸绿买(跌-5~-0.5%&放量>1.15x)", p_base & (chg >= -5.0) & (chg <= -0.5) & (vr > 1.15), c, 0.15),
        ]
        rows = []
        for z_lbl, z_m, e_px, slip in zones_def:
            track_res = {}
            best_tk = "SW3"
            best_score = -999.0
            for tk in ("SW2", "SW3", "SW5", "SW8_MA10"):
                st = eval_zone_track(df, z_m, e_px, tk, buy_slip=slip)
                track_res[tk] = st
                sc = min(st["is_pf"], st["oos_pf"]) if st["is_n"] >= 15 else st["oos_pf"]
                if st["n"] >= 30 and sc > best_score:
                    best_score = sc
                    best_tk = tk
            best_st = track_res[best_tk]
            rows.append({
                "zone": z_lbl,
                "best_track": best_tk,
                "best_stats": best_st,
                "light": classify_zone_light(best_st),
                "tracks": track_res,
            })
        three_line_zones[p_key] = rows

    # 2) 三线备选/预启动池 (Near-Launch) 5 大买点 × 4 套周期
    near_base = df["t1_near"].to_numpy(dtype=bool) & m1_ok
    p_ig2 = pc * 1.025
    near_defs = [
        ("N1_09:25水下低吸[-3.5,-0.5]%", near_base & (op >= -3.5) & (op <= -0.5), o, 0.20),
        ("N2_09:25温和红开(+0.5,+2.5]%直买", near_base & (op > 0.5) & (op <= 2.5), o, 0.20),
        ("N3_盘中放量点火拉穿+2.5%(强制成交)", near_base & (op >= -1.5) & (op <= 1.5) & (o < p_ig2) & (h >= p_ig2), p_ig2, 0.30),
        ("N4_14:50尾盘缩量走低埋伏(-3.5~0%&缩量)", near_base & (chg >= -3.5) & (chg <= 0.0) & (vr <= 0.90) & (c >= ma10_p * 0.995), c, 0.15),
        ("N5_14:50尾盘收阳确认(+2~+6%&放量>=1.2x)", near_base & (chg >= 2.0) & (chg <= 6.0) & (vr >= 1.20), c, 0.15),
    ]
    near_rows = []
    for z_lbl, z_m, e_px, slip in near_defs:
        track_res = {tk: eval_zone_track(df, z_m, e_px, tk, buy_slip=slip) for tk in ("SW2", "SW3", "SW5", "SW8_MA10")}
        best_tk = max(("SW2", "SW3", "SW5", "SW8_MA10"), key=lambda tk: min(track_res[tk]["is_pf"], track_res[tk]["oos_pf"]) if track_res[tk]["is_n"] >= 15 else track_res[tk]["oos_pf"])
        near_rows.append({"zone": z_lbl, "best_track": best_tk, "best_stats": track_res[best_tk], "light": classify_zone_light(track_res[best_tk]), "tracks": track_res})

    # 3) 独立猎手 · 深水低开猛吸全谱穷举 (核按钮 [-9.5%,-5.0%] vs 深水错杀 [-5.0%,-2.0%])
    # 对比：位置(低/中/高) × 支撑/轻套 × 入场时机(09:25直吸 vs 盘中企稳反弹+2%吸 vs 尾盘企稳吸)
    liq = (amt20 >= 8000.0) & m1_ok
    near_sup = (
        ((ma5_p > 0) & (o >= ma5_p * 0.97) & (o <= ma5_p * 1.02))
        | ((ma10_p > 0) & (o >= ma10_p * 0.97) & (o <= ma10_p * 1.02))
        | ((ma20_p > 0) & (o >= ma20_p * 0.97) & (o <= ma20_p * 1.02))
    )
    deep_rows = []
    pos_list = [
        ("低位(<15%)", g60 < 15.0),
        ("中位(15~45%)", (g60 >= 15.0) & (g60 < 45.0)),
        ("高位(>=45%反面)", g60 >= 45.0),
    ]
    for pos_lbl, pos_m in pos_list:
        for dp_lbl, dp_lo, dp_hi in [("深水核[-9.5,-5.0]%", -9.5, -5.0), ("深水错杀[-5.0,-2.0]%", -5.0, -2.0)]:
            base_d = liq & pos_m & (op >= dp_lo) & (op <= dp_hi)
            for flt_lbl, flt_m in [
                ("裸深水(无支撑过滤)", np.ones(len(df), bool)),
                ("砸在MA5/10/20支撑+轻套<=15%", near_sup & (ov05 <= 15.0)),
                ("昨大阴连杀超跌+轻套<=15%", (df["prev_chg"].to_numpy() <= -3.5) & (ov05 <= 15.0)),
                ("昨首板/强阳被错杀低开", (df["prev_chg"].to_numpy() >= 4.0) & (ov05 <= 18.0)),
            ]:
                # 入场A: 09:25 竞价直接挂单吸
                st_a_sw3 = eval_zone_track(df, base_d & flt_m, o, "SW3", buy_slip=0.25)
                st_a_sw5 = eval_zone_track(df, base_d & flt_m, o, "SW5", buy_slip=0.25)
                best_a_tk = "SW5" if min(st_a_sw5["is_pf"], st_a_sw5["oos_pf"]) > min(st_a_sw3["is_pf"], st_a_sw3["oos_pf"]) else "SW3"
                st_a = st_a_sw5 if best_a_tk == "SW5" else st_a_sw3
                if st_a["n"] >= 30:
                    deep_rows.append({
                        "entry_type": "①09:25直接吸", "pos": pos_lbl,
                        "label": f"{pos_lbl} | {dp_lbl} | {flt_lbl} | 09:25直吸",
                        "best_track": best_a_tk, "stats": st_a, "light": classify_zone_light(st_a),
                    })
                # 入场B: 盘中拐头反弹 +2.0% 企稳吸（强制按 o*1.02 成交，哪怕后续再砸也照实算亏！）
                p_reb = o * 1.020
                m_reb = base_d & flt_m & (h >= p_reb)
                st_b_sw3 = eval_zone_track(df, m_reb, p_reb, "SW3", buy_slip=0.30)
                st_b_sw5 = eval_zone_track(df, m_reb, p_reb, "SW5", buy_slip=0.30)
                best_b_tk = "SW5" if min(st_b_sw5["is_pf"], st_b_sw5["oos_pf"]) > min(st_b_sw3["is_pf"], st_b_sw3["oos_pf"]) else "SW3"
                st_b = st_b_sw5 if best_b_tk == "SW5" else st_b_sw3
                if st_b["n"] >= 30:
                    deep_rows.append({
                        "entry_type": "②盘中反弹+2%企稳吸", "pos": pos_lbl,
                        "label": f"{pos_lbl} | {dp_lbl} | {flt_lbl} | 盘中反弹+2%吸",
                        "best_track": best_b_tk, "stats": st_b, "light": classify_zone_light(st_b),
                    })

    deep_rows.sort(
        key=lambda x: (
            "🟢" in x["light"],
            "🟡" in x["light"],
            min(x["stats"]["is_pf"], x["stats"]["oos_pf"]) if x["stats"]["is_n"] >= 15 else x["stats"]["oos_pf"],
            -x["stats"]["bl5"],
        ),
        reverse=True,
    )

    return {"three_line_zones": three_line_zones, "near_rows": near_rows, "deep_rows": deep_rows}


# ==============================================================================
# 4. 生成高清 4 联实证图表（红绿灯买卖区间热力图 + 周期对比 + 深水猛吸榜）
# ==============================================================================
def render_zones_4panel_chart(res: Dict[str, Any], out_png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(16, 11), facecolor="#0a0e17")
    fig.suptitle("D-WatchList V49.7 全池「可买成交区 vs 纪律放弃区」× 4周期 × 深水猛吸 6年盲测定标", color="#f8cf5c", fontsize=15, fontweight="bold", y=0.975)

    for ax in axes.flat:
        ax.set_facecolor("#111726")
        ax.tick_params(colors="#cbd5e1", labelsize=8.5)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        ax.grid(True, linestyle="--", alpha=0.18, color="#94a3b8")

    # Panel 1: P1 / P2 / P3 在 9 大买点的最优 OOS PF 矩阵热力图
    ax1 = axes[0, 0]
    pools = ["P1_首板回踩", "P2_跳空强势", "P3_起势主线"]
    z_labels = [r["zone"].split("_", 1)[1][:13] for r in res["three_line_zones"]["P1_首板回踩"]]
    mat = np.zeros((len(z_labels), len(pools)))
    for j, pk in enumerate(pools):
        for i, r in enumerate(res["three_line_zones"][pk]):
            mat[i, j] = min(2.5, r["best_stats"]["oos_pf"])
    im = ax1.imshow(mat, cmap="RdYlGn", vmin=0.5, vmax=2.0, aspect="auto")
    ax1.set_xticks(range(len(pools)))
    ax1.set_xticklabels(pools, color="#fbf8f0", fontsize=9, fontweight="bold")
    ax1.set_yticks(range(len(z_labels)))
    ax1.set_yticklabels(z_labels, color="#fbf8f0", fontsize=8)
    for i in range(len(z_labels)):
        for j, pk in enumerate(pools):
            r = res["three_line_zones"][pk][i]
            st = r["best_stats"]
            ax1.text(j, i, f"{st['oos_pf']:.2f} ({st['oos_wr']:.0f}%)\n[{r['best_track']}]", ha="center", va="center", color="#05060a", fontsize=7.5, fontweight="bold")
    ax1.set_title("① 三线 9 大买点区间 OOS_PF 热力图 (绿=黄金可买 / 红=放弃)", color="#f8cf5c", fontsize=11, fontweight="bold")

    # Panel 2: P3 起势主线 4 大持有周期 (SW2 / SW3 / SW5 / SW8_MA10) 在关键买点上的 OOS 均盈对比
    ax2 = axes[0, 1]
    p3_rows = res["three_line_zones"]["P3_起势主线"]
    pick_idx = [1, 3, 6, 7]  # 水下甜区 / 温和红开 / 红开跳水 / 尾盘缩量走低
    x2 = np.arange(len(pick_idx))
    w = 0.2
    colors_tk = {"SW2": "#38bdf8", "SW3": "#f8cf5c", "SW5": "#22e58b", "SW8_MA10": "#c084fc"}
    for k_i, tk in enumerate(("SW2", "SW3", "SW5", "SW8_MA10")):
        vals = [p3_rows[idx]["tracks"][tk]["oos_pf"] for idx in pick_idx]
        ax2.bar(x2 + (k_i - 1.5) * w, vals, w, color=colors_tk[tk], label=tk)
    ax2.axhline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(["09:25水下甜区", "09:25温和红开", "红开跳水接刀", "14:50缩量走低"], color="#fbf8f0", fontsize=8.5)
    ax2.set_title("② P3起势 4 套持有周期(SW2/3/5/8)在不同买点的 OOS_PF 对比", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax2.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    # Panel 3: 独立猎手·深水低开猛吸 Top 8 + 最坑高位反面对比
    ax3 = axes[1, 0]
    deep_show = res["deep_rows"][:7] + [x for x in res["deep_rows"] if "高位" in x["pos"]][-2:]
    if deep_show:
        y3 = np.arange(len(deep_show))
        ax3.barh(y3 - 0.18, [x["stats"]["is_pf"] for x in deep_show], height=0.34, color="#38bdf8", label="IS(21~23) PF")
        ax3.barh(y3 + 0.18, [x["stats"]["oos_pf"] for x in deep_show], height=0.34, color="#f8cf5c", label="OOS(24~26) PF")
        ax3.axvline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
        ax3.set_yticks(y3)
        ax3.set_yticklabels([x["label"][:28] for x in deep_show], color="#fbf8f0", fontsize=7.5)
        ax3.invert_yaxis()
        for i, x in enumerate(deep_show):
            ax3.text(max(x["stats"]["is_pf"], x["stats"]["oos_pf"]) + 0.03, i, f"胜{x['stats']['oos_wr']:.0f}%/面{x['stats']['bl5']:.0f}%", va="center", color="#e2e8f0", fontsize=7.5)
    ax3.set_title("③ 深水低开猛吸：09:25直吸 vs 盘中反弹+2%企稳吸 (含高位反面)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax3.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    # Panel 4: 三线备选/预启动池 5 大买点 OOS PF & 胜率
    ax4 = axes[1, 1]
    nr = res["near_rows"]
    y4 = np.arange(len(nr))
    p4 = [x["best_stats"]["oos_pf"] for x in nr]
    c4 = ["#22e58b" if "🟢" in x["light"] else ("#f8cf5c" if "🟡" in x["light"] else "#ff4d5a") for x in nr]
    ax4.barh(y4, p4, color=c4)
    ax4.axvline(1.0, color="#94a3b8", linestyle="--", linewidth=1)
    ax4.set_yticks(y4)
    ax4.set_yticklabels([x["zone"][:22] for x in nr], color="#fbf8f0", fontsize=8.5)
    ax4.invert_yaxis()
    for i, x in enumerate(nr):
        st = x["best_stats"]
        ax4.text(st["oos_pf"] + 0.03, i, f"PF{st['oos_pf']:.2f} | 胜{st['oos_wr']:.0f}% [{x['best_track']}]", va="center", color="#fbf8f0", fontsize=8)
    ax4.set_title("④ 三线备选/预启动池 5 大买点最优周期 OOS_PF 对比", color="#f8cf5c", fontsize=11, fontweight="bold")

    plt.tight_layout(rect=[0, 0.01, 1, 0.945])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V49.7 全池可买区vs放弃区 × 4周期 × 深水猛吸 6年穷举定标")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/lab_buy_abandon_zones_6y_report.txt")
    parser.add_argument("--out-chart", default="docs/lab_buy_abandon_zones_6y_chart.png")
    parser.add_argument("--out-spec", default="docs/lab_buy_abandon_zones_6y_spec.json")
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    df = load_6y_zones_dataset(Path(args.vault_dir))
    res = run_all_zone_tests(df)
    elapsed = round(time.time() - t0, 1)

    try:
        render_zones_4panel_chart(res, Path(args.out_chart))
    except Exception as exc:
        print(f"[warn] 出图异常: {exc}", flush=True)

    # 写出可直接供前端股票卡片读取的「红绿灯买卖区间规范」JSON
    spec_obj = {
        "version": "V49.7_BUY_ABANDON_ZONES_6Y_SPEC",
        "generated_at": bj_now_str(),
        "total_stock_days": int(len(df)),
        "three_line_zones": {
            pk: [
                {
                    "zone": r["zone"], "light": r["light"], "best_track": r["best_track"],
                    "best_stats": r["best_stats"],
                    "tracks_summary": {tk: {"oos_wr": s["oos_wr"], "oos_avg": s["oos_avg"], "oos_pf": s["oos_pf"], "bl5": s["bl5"]} for tk, s in r["tracks"].items()},
                }
                for r in rlist
            ]
            for pk, rlist in res["three_line_zones"].items()
        },
        "near_launch_zones": [
            {"zone": r["zone"], "light": r["light"], "best_track": r["best_track"], "best_stats": r["best_stats"]}
            for r in res["near_rows"]
        ],
        "deep_water_hunter_top15": res["deep_rows"][:15],
    }
    Path(args.out_spec).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_spec).write_text(json.dumps(spec_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 组装直观可读的终审战报
    lines = [
        "====================================================================================================",
        "🎯 D-WatchList V49.7 全池「可买成交区 vs 纪律放弃区」× 4周期 × 深水猛吸 6年盲测定标终审战报",
        "====================================================================================================",
        f"生成时间(北京) : {bj_now_str()} (总耗时 {elapsed}s)",
        f"全量样本规模   : {len(df):,} 股日 ({df['code'].nunique():,} 只主板非ST · {df['date'].min()} ~ {df['date'].max()})",
        "红绿灯硬标准   : 🟢黄金可买(双段PF>=1.35 & OOS胜>=56% & 大面<=16.5%) | 🟡控仓可选(PF>=1.10 & 胜>=52%) | 🔴纪律放弃",
        "",
        "【一、纯三线 (P1 首板 / P2 跳空 / P3 起势) 9 大买卖区间 × 4 套持有周期(SW2/SW3/SW5/SW8) 全景红绿灯】",
    ]
    for pk in ("P1_首板回踩", "P2_跳空强势", "P3_起势主线"):
        lines.append(f"\n▶ {pk}")
        lines.append(f"{'买卖区间 / 时机':<40} | {'6年笔':>5} | {'最优尺':<8} | {'IS胜/PF':>11} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'SW3 vs SW5 vs SW8 (OOS_PF)':<26} | {'红绿灯裁决'}")
        lines.append("-" * 148)
        for r in res["three_line_zones"][pk]:
            st = r["best_stats"]
            tks = r["tracks"]
            cmp_s = f"{tks['SW3']['oos_pf']:.2f} / {tks['SW5']['oos_pf']:.2f} / {tks['SW8_MA10']['oos_pf']:.2f}"
            lines.append(
                f"{r['zone'][:40]:<40} | {st['n']:>5} | {r['best_track']:<8} | {st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | "
                f"{st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {cmp_s:<26} | {r['light']}"
            )

    lines.extend([
        "",
        "【二、三线备选/预启动池 (Near-Launch) 5 大买点 × 4 周期定标】",
        f"{'备选池买点方式':<40} | {'6年笔':>5} | {'最优尺':<8} | {'IS胜/PF':>11} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'SW3 / SW5 / SW8 PF':<20} | {'红绿灯裁决'}",
        "-" * 142,
    ])
    for r in res["near_rows"]:
        st = r["best_stats"]
        tks = r["tracks"]
        cmp_s = f"{tks['SW3']['oos_pf']:.2f}/{tks['SW5']['oos_pf']:.2f}/{tks['SW8_MA10']['oos_pf']:.2f}"
        lines.append(
            f"{r['zone'][:40]:<40} | {st['n']:>5} | {r['best_track']:<8} | {st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | "
            f"{st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {cmp_s:<20} | {r['light']}"
        )

    lines.extend([
        "",
        "【三、独立猎手 · 深水低开猛吸全谱穷举 Top 14 + 高位飞刀反面打假】",
        f"{'深水低开猛吸配方':<54} | {'6年笔':>5} | {'T0均%':>6} | {'最优尺':<5} | {'IS胜/PF':>11} | {'OOS胜/均/PF':>18} | {'大面5%':>6} | {'红绿灯裁决'}",
        "-" * 144,
    ])
    for x in res["deep_rows"][:14]:
        st = x["stats"]
        lines.append(
            f"{x['label'][:54]:<54} | {st['n']:>5} | {st['t0_avg']:>+5.2f}% | {x['best_track']:<5} | "
            f"{st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | {st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {x['light']}"
        )
    hi_bad = [x for x in res["deep_rows"] if "高位" in x["pos"]][-3:]
    if hi_bad:
        lines.append("-" * 144)
        for x in hi_bad:
            st = x["stats"]
            lines.append(
                f"[高位反面] {x['label'][:44]:<44} | {st['n']:>5} | {st['t0_avg']:>+5.2f}% | {x['best_track']:<5} | "
                f"{st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | {st['oos_wr']:>4.1f}%/{st['oos_avg']:>+5.2f}%/{st['oos_pf']:>4.2f} | {st['bl5']:>5.1f}% | {x['light']}"
            )

    rep_txt = "\n".join(lines) + "\n"
    Path(args.out_report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_report).write_text(rep_txt, encoding="utf-8")
    print(rep_txt, flush=True)

    if not args.skip_push:
        g_3l = []
        for pk in ("P1_首板回踩", "P2_跳空强势", "P3_起势主线"):
            greens = [r["zone"].split("_", 1)[1][:12] + f"({r['best_track']})" for r in res["three_line_zones"][pk] if "🟢" in r["light"]]
            g_3l.append(f"{pk[:2]}: {' / '.join(greens) if greens else '仅黄区控仓'}")
        d0 = res["deep_rows"][0] if res["deep_rows"] else None
        wx_md = (
            f"### 🎯 全池「可买区 vs 放弃区」6年盲测定标终审出炉 ({elapsed}s)\n"
            f"- **纯三线黄金可买区**：\n  - " + "\n  - ".join(g_3l) + "\n"
            f"- **深水低开猛吸榜首**：`{d0['label'] if d0 else '--'}` -> IS PF **{d0['stats']['is_pf'] if d0 else 0}** / OOS胜 **{d0['stats']['oos_wr'] if d0 else 0}%** / PF **{d0['stats']['oos_pf'] if d0 else 0}** / 大面 **{d0['stats']['bl5'] if d0 else 0}%**\n\n"
            f"> 👉 完整红绿灯区间表与4联热力图已回传云盘，回 Gemini 发 **「看红绿灯区间战报并挂上卡片」** 即可直接标到每只票上！"
        )
        send_pushplus_reliable("🎯 全池可买区vs放弃区×4周期×深水猛吸6年战报出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
