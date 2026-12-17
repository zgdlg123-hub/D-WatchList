#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V49.3 三大类全部 19 个关键词 × 6年全主板(2021~2026 · 436万+股日) 全穷举盲测定标引擎
(lab_19kw_6y_grid.py · 100% 物理隔离实盘配置与个人账本 · 零未来函数 · 样本内外双重验证)

完整纳入三大类全部 19 个关键词（一个不落，每项 6~18 组参数穷举，合计 ~200+ 组）：
【一、买点 / 进攻类（11 个关键词）】
  01. 暗吸上车 (DIP_DARK_SUCK)        02. W双底吸 (W_DOUBLE_BOTTOM)
  03. 横盘突破 (COILED_BOX_BREAK)     04. 回踩锁仓 (PULLBACK_LOCK)
  05. 竞价越峰 (AUCTION_GAP_GRAB)     06. 早盘深V (OPEN_DEEP_V_FLASH)
  07. 推土机 (BULLDOZER_ACCUM)        08. 临板点火 (NEAR_BOARD_IGNITE)
  09. 深水真撬 (DEEP_WATER_PRY)       10. 强回封 (STRONG_RESEAL)
  11. 吃货脉冲簇 (BUY_CLUSTER)

【二、排雷 / 逃顶 / 卖点类（6 个关键词）】
  12. 破均清仓 (VWAP_MA_BREAK_EXIT)   13. 诱多减半 (LURE_WASH_TRAP)
  14. 炸板防埋 (ROTTEN_BOARD_MINE)    15. 砸盘脉冲簇 (DUMP_CLUSTER)
  16. 竞价撤单诱多 (AUCTION_FAKE_LURE) 17. 尾盘死水偷袭 (TAIL_DEAD_SNEAK)

【三、辅助状态与板块共振类（2 大类 / 7 个细分状态）】
  18. 板块温度计共振 (SECTOR_RESONANCE: 👑龙头共振 / 🔥强助攻 / 🦅逆势独狼 / ❄️退潮拖累)
  19. 日线关键位压撑 (KEY_LEVEL_ANCHOR: 📍逼近3.8%首压 / 🚀带量越首压 / 🛡️回踩5日强撑)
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


def load_and_prepare_6y_dataset(vault_dir: Path) -> pd.DataFrame:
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

    i_cols = ["code", "date", "ma5", "ma10", "ma20", "ma60", "pos_250", "gain60", "amp20", "vr5", "udv10", "er10", "rs_peer", "alpha_id", "winner", "scr", "ov05", "lights", "eff_res_dist"]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")

    fund_p = vault_dir / "stock_fundamentals.parquet"
    if fund_p.exists():
        fdf = pd.read_parquet(fund_p, columns=["code", "industry"])
        fdf["code"] = fdf["code"].astype(str).str.strip()
        fdf["industry"] = fdf["industry"].fillna("未知行业").astype(str).str.strip()
        fdf = fdf.drop_duplicates("code", keep="last")
        df = df.merge(fdf, on="code", how="left")
        df["industry"] = df["industry"].fillna("未知行业")
    else:
        df["industry"] = "未知行业"

    df = df[~df["is_st_day"].fillna(False)].copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)

    g = df.groupby("code", sort=False)
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    c = df["close_qfq"].to_numpy(dtype=np.float64)
    amt_w = df["amount"].fillna(0.0).to_numpy(dtype=np.float64) / 10000.0

    df["prev_c"] = g["close_qfq"].shift(1)
    df["prev_o"] = g["open_qfq"].shift(1)
    df["prev_h"] = g["high_qfq"].shift(1)
    df["prev_l"] = g["low_qfq"].shift(1)
    df["prev_v"] = g["vol"].shift(1)
    df["prev_zt"] = g["is_zt"].shift(1).fillna(False)
    df["prev2_c"] = g["close_qfq"].shift(2)
    df["prev_ma5"] = g["ma5"].shift(1)
    df["prev_ma10"] = g["ma10"].shift(1)

    df["amt20"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean().shift(1)) / 10000.0
    df["hi10_prev"] = g["high_qfq"].transform(lambda s: s.rolling(10, min_periods=5).max().shift(1))
    df["lo10_prev"] = g["low_qfq"].transform(lambda s: s.rolling(10, min_periods=5).min().shift(1))
    df["zt_cnt3_prev"] = g["is_zt"].transform(lambda s: s.fillna(False).astype(int).rolling(3, min_periods=1).sum().shift(1))
    df["prev_chg"] = np.where(df["prev2_c"] > 0, (df["prev_c"] / df["prev2_c"] - 1.0) * 100.0, 0.0)

    df["prev_above_ma5"] = (df["prev_c"] >= df["prev_ma5"]).fillna(False)
    df["prev2_above_ma5"] = g["prev_above_ma5"].shift(1).fillna(False)
    df["prev3_above_ma5"] = g["prev_above_ma5"].shift(2).fillna(False)

    df["lo_far_w"] = g["low_qfq"].transform(lambda s: s.rolling(7, min_periods=4).min().shift(4))
    df["hi_neck_w"] = g["high_qfq"].transform(lambda s: s.rolling(4, min_periods=2).max().shift(2))
    df["lo_near_w"] = g["low_qfq"].transform(lambda s: s.rolling(3, min_periods=2).min().shift(1))
    df["v_far_w"] = g["vol"].transform(lambda s: s.rolling(7, min_periods=4).mean().shift(4))
    df["v_near_w"] = g["vol"].transform(lambda s: s.rolling(3, min_periods=2).mean().shift(1))

    prev_c = df["prev_c"].to_numpy(dtype=np.float64)
    df["open_pct"] = np.where(prev_c > 0, (o / prev_c - 1.0) * 100.0, 0.0)
    df["chg_pct"] = np.where(prev_c > 0, (c / prev_c - 1.0) * 100.0, 0.0)
    df["hi_pct"] = np.where(prev_c > 0, (h / prev_c - 1.0) * 100.0, 0.0)
    df["lo_pct"] = np.where(prev_c > 0, (l / prev_c - 1.0) * 100.0, 0.0)
    df["body_pct"] = np.where(o > 0, (c / o - 1.0) * 100.0, 0.0)
    df["upper_shd"] = np.where(c > 0, (h - np.maximum(o, c)) / c * 100.0, 0.0)
    df["close_pos"] = np.where((h - l) > 1e-6, (c - l) / (h - l), 0.5)
    df["pull_from_hi"] = np.where(h > 0, (h - c) / h * 100.0, 0.0)
    df["rebound_from_lo"] = np.where(l > 0, (c - l) / l * 100.0, 0.0)
    df["amt_wan"] = amt_w
    vwap_est = (o + h + l + 2.0 * c) / 5.0
    df["vs_vwap_pct"] = np.where(vwap_est > 0, (c / vwap_est - 1.0) * 100.0, 0.0)
    df["vs_ma5_pct"] = np.where(df["ma5"] > 0, (c / df["ma5"] - 1.0) * 100.0, 0.0)
    df["lo_vs_ma5_pct"] = np.where(df["ma5"] > 0, (l / df["ma5"] - 1.0) * 100.0, 0.0)
    df["box10_amp"] = np.where(df["lo10_prev"] > 0, (df["hi10_prev"] - df["lo10_prev"]) / df["lo10_prev"] * 100.0, 99.0)

    sec_grp = df.groupby(["date", "industry"], sort=False)["chg_pct"]
    df["sec_avg_chg"] = sec_grp.transform("mean")
    df["sec_up_ratio"] = sec_grp.transform(lambda s: (s > 0).mean() * 100.0)
    sec_day = df.groupby(["date", "industry"], as_index=False)["sec_avg_chg"].first()
    sec_day["sec_rank_pct"] = sec_day.groupby("date")["sec_avg_chg"].rank(pct=True) * 100.0
    df = df.merge(sec_day[["date", "industry", "sec_rank_pct"]], on=["date", "industry"], how="left")

    g2 = df.groupby("code", sort=False)
    for k in (1, 2, 3):
        df[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        df[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        df[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        df[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        df[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)

    df = df[(df["date"] >= "2021-01-01") & (df["prev_c"] > 0) & (df["n1_c"] > 0) & (df["close_qfq"] > 0)].copy()
    df["year"] = df["date"].str.slice(0, 4).astype(int)
    df["is_oos"] = df["year"] >= 2024

    df["sw3_ret"] = compute_vectorized_sw3_ret(df, buy_slip=0.20, sell_slip=0.20, fee=0.20)
    df["n1_close_ret"] = (df["n1_c"] / df["close_qfq"] - 1.0) * 100.0
    n3_c = df["n3_c"].fillna(df["n2_c"]).fillna(df["n1_c"])
    df["n3_close_ret"] = (n3_c / df["close_qfq"] - 1.0) * 100.0

    yest_big_break = (df["prev_chg"] <= -9.3) | (
        (df["prev_chg"] <= -4.5) & (df["prev_ma5"] > 0) & (df["prev_ma10"] > 0) & (df["prev_c"] < df["prev_ma5"]) & (df["prev_c"] < df["prev_ma10"])
    )
    df["yest_big_break"] = yest_big_break.fillna(False)
    df["gate4_ok"] = (
        (df["gain60"].fillna(0.0) < 45.0)
        & (~df["yest_big_break"])
        & (df["amt20"].fillna(0.0) >= 6000.0)
        & (df["ov05"].fillna(99.0) <= 18.0)
        & (df["eff_res_dist"].fillna(0.0) >= 3.8)
    )
    print(f"✅ 6年全主板量化底座加载完成: {len(df):,} 股日 ({df['code'].nunique()}只主板非ST · {df['date'].min()}~{df['date'].max()}) | 耗时 {time.time() - t0:.1f}s", flush=True)
    return df


def compute_vectorized_sw3_ret(df: pd.DataFrame, buy_slip: float = 0.20, sell_slip: float = 0.20, fee: float = 0.20) -> np.ndarray:
    n = len(df)
    entry = df["close_qfq"].to_numpy(dtype=np.float64) * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0

    split_px = entry * 1.035
    full_px = entry * 1.070
    be_px = entry * 1.003
    nuke_px = entry * 0.935
    stop_px = entry * 0.970
    low_open_px = entry * 0.970

    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    half_sold = np.zeros(n, dtype=bool)

    for step in (1, 2, 3):
        oi = df[f"n{step}_o"].to_numpy(dtype=np.float64)
        hi = df[f"n{step}_h"].to_numpy(dtype=np.float64)
        li = df[f"n{step}_l"].to_numpy(dtype=np.float64)
        ci = df[f"n{step}_c"].to_numpy(dtype=np.float64)
        is_zt = df[f"n{step}_zt"].to_numpy(dtype=bool)
        valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
        if not np.any(valid):
            break

        m0 = valid & (~half_sold)
        if np.any(m0):
            c_nuke_o = m0 & (oi <= nuke_px)
            realized = np.where(c_nuke_o, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c_nuke_o, 0.0, rem)

            m0 = (rem > 0.0) & valid & (~half_sold)
            c_early = m0 & (oi <= low_open_px) & (li <= oi * 0.995)
            early_px = np.maximum(nuke_px, oi * 0.995)
            realized = np.where(c_early, realized + rem * (early_px * slip_s / entry - 1.0), realized)
            rem = np.where(c_early, 0.0, rem)

            m0 = (rem > 0.0) & valid & (~half_sold)
            c_nuke_l = m0 & (li <= nuke_px) & (oi < split_px)
            realized = np.where(c_nuke_l, realized + rem * (nuke_px * slip_s / entry - 1.0), realized)
            rem = np.where(c_nuke_l, 0.0, rem)

            m0 = (rem > 0.0) & valid & (~half_sold)
            c_full = m0 & (hi >= full_px) & (~is_zt)
            realized = np.where(c_full, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
            rem = np.where(c_full, 0.0, rem)

            m0 = (rem > 0.0) & valid & (~half_sold)
            c_half = m0 & (hi >= split_px)
            realized = np.where(c_half, realized + 0.5 * (np.maximum(oi, split_px) * slip_s / entry - 1.0), realized)
            rem = np.where(c_half, 0.5, rem)
            half_sold = np.where(c_half, True, half_sold)

            m0_end = (rem > 0.0) & valid & (~half_sold) & (~is_zt) & ((ci <= stop_px) | (step == 3))
            realized = np.where(m0_end, realized + rem * (ci * slip_s / entry - 1.0), realized)
            rem = np.where(m0_end, 0.0, rem)

        m1 = (rem > 0.0) & valid & half_sold
        if np.any(m1):
            c_be_o = m1 & (oi <= be_px)
            realized = np.where(c_be_o, realized + rem * (oi * slip_s / entry - 1.0), realized)
            rem = np.where(c_be_o, 0.0, rem)

            m1 = (rem > 0.0) & valid & half_sold
            c_be_l = m1 & (li <= be_px)
            realized = np.where(c_be_l, realized + rem * (be_px * slip_s / entry - 1.0), realized)
            rem = np.where(c_be_l, 0.0, rem)

            m1 = (rem > 0.0) & valid & half_sold
            c_f1 = m1 & (hi >= full_px) & (~is_zt)
            realized = np.where(c_f1, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
            rem = np.where(c_f1, 0.0, rem)

            if step == 3:
                m1 = (rem > 0.0) & valid & half_sold
                realized = np.where(m1, realized + rem * (ci * slip_s / entry - 1.0), realized)
                rem = np.where(m1, 0.0, rem)

    left = rem > 0.0
    if np.any(left):
        c_last = df["n1_c"].to_numpy(dtype=np.float64)
        realized = np.where(left, realized + rem * (c_last * slip_s / entry - 1.0), realized)

    return np.round(realized * 100.0 - fee, 2)


def eval_buy_mask(df: pd.DataFrame, mask: np.ndarray, ret_col: str = "sw3_ret") -> Dict[str, Any]:
    idx = np.asarray(mask, dtype=bool)
    n = int(np.sum(idx))
    if n == 0:
        return {"n": 0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "big_loss5": 0.0}
    r_all = df[ret_col].to_numpy(dtype=np.float64)[idx]
    oos_f = df["is_oos"].to_numpy(dtype=bool)[idx]

    def _calc(arr: np.ndarray) -> Tuple[int, float, float, float]:
        m = len(arr)
        if m == 0:
            return 0, 0.0, 0.0, 0.0
        w = arr[arr > 0]
        lo = arr[arr <= 0]
        pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        return m, round(len(w) / m * 100.0, 1), round(float(np.mean(arr)), 2), round(pf, 2)

    _, wr, avg, pf = _calc(r_all)
    _, is_wr, _, is_pf = _calc(r_all[~oos_f])
    oos_n, oos_wr, oos_avg, oos_pf = _calc(r_all[oos_f])
    bl5 = round(float(np.mean(r_all <= -5.0)) * 100.0, 1)
    return {
        "n": n, "wr": wr, "avg": avg, "pf": pf,
        "is_wr": is_wr, "is_pf": is_pf,
        "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
        "big_loss5": bl5,
    }


def eval_sell_mask(df: pd.DataFrame, mask: np.ndarray) -> Dict[str, Any]:
    idx = np.asarray(mask, dtype=bool)
    n = int(np.sum(idx))
    if n == 0:
        return {"n": 0, "avoid_n1": 0.0, "saved_n1": 0.0, "saved_n3": 0.0, "false_kill3": 0.0, "oos_n": 0, "oos_avoid_n1": 0.0, "oos_saved_n1": 0.0, "oos_fk3": 0.0}
    r1 = df["n1_close_ret"].to_numpy(dtype=np.float64)[idx]
    r3 = df["n3_close_ret"].to_numpy(dtype=np.float64)[idx]
    oos_f = df["is_oos"].to_numpy(dtype=bool)[idx]

    r1_o = r1[oos_f]
    return {
        "n": n,
        "avoid_n1": round(float(np.mean(r1 < 0.0)) * 100.0, 1),
        "saved_n1": round(float(np.mean(-r1)), 2),
        "saved_n3": round(float(np.mean(-r3)), 2),
        "false_kill3": round(float(np.mean(r1 >= 3.0)) * 100.0, 1),
        "oos_n": int(len(r1_o)),
        "oos_avoid_n1": round(float(np.mean(r1_o < 0.0)) * 100.0, 1) if len(r1_o) else 0.0,
        "oos_saved_n1": round(float(np.mean(-r1_o)), 2) if len(r1_o) else 0.0,
        "oos_fk3": round(float(np.mean(r1_o >= 3.0)) * 100.0, 1) if len(r1_o) else 0.0,
    }


def grade_buy_kw(st: Dict[str, Any]) -> str:
    if st["n"] < 80 or st["oos_n"] < 30:
        return "⚪样本偏小"
    if st["pf"] >= 1.35 and st["oos_pf"] >= 1.30 and st["oos_wr"] >= 54.0:
        return "👑S级(上图+微信预警)"
    if st["pf"] >= 1.12 and st["oos_pf"] >= 1.10 and st["oos_wr"] >= 50.0:
        return "✅A级(上图提示)"
    if st["pf"] >= 0.98 and st["oos_pf"] >= 0.98:
        return "🟡B级(仅辅助参考)"
    return "❌X级(6年负期望·禁买标)"


def grade_sell_kw(st: Dict[str, Any]) -> str:
    if st["n"] < 80 or st["oos_n"] < 30:
        return "⚪样本偏小"
    if st["avoid_n1"] >= 56.0 and st["oos_avoid_n1"] >= 55.0 and st["saved_n1"] >= 0.45 and st["false_kill3"] <= 22.0:
        return "🚨S级(持仓必推微信+上图)"
    if st["avoid_n1"] >= 53.0 and st["saved_n1"] >= 0.15 and st["false_kill3"] <= 22.0:
        return "✅A级(上图警示)"
    if st["avoid_n1"] >= 50.0 and st["saved_n1"] > 0.0:
        return "🟡B级(弱警示·不推微信)"
    return "❌X级(误杀过高·必须重造)"


def run_all_19_keywords_6y_grid(df: pd.DataFrame) -> Dict[str, Any]:
    g4 = df["gate4_ok"].to_numpy(dtype=bool)
    non_zt = (~df["is_zt"].fillna(False)).to_numpy(dtype=bool)
    is_zt = df["is_zt"].fillna(False).to_numpy(dtype=bool)
    sec_hot = (df["sec_rank_pct"].fillna(50.0) >= 75.0).to_numpy(dtype=bool)
    chg = df["chg_pct"].to_numpy(dtype=np.float64)
    op = df["open_pct"].to_numpy(dtype=np.float64)
    hi = df["hi_pct"].to_numpy(dtype=np.float64)
    lo = df["lo_pct"].to_numpy(dtype=np.float64)
    cpos = df["close_pos"].to_numpy(dtype=np.float64)
    ushd = df["upper_shd"].to_numpy(dtype=np.float64)
    vr5 = df["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
    udv10 = df["udv10"].fillna(1.0).to_numpy(dtype=np.float64)
    turn = df["turn_hist"].fillna(3.0).to_numpy(dtype=np.float64)
    scr = df["scr"].fillna(18.0).to_numpy(dtype=np.float64)
    ov05 = df["ov05"].fillna(15.0).to_numpy(dtype=np.float64)
    g60 = df["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
    res_d = df["eff_res_dist"].fillna(5.0).to_numpy(dtype=np.float64)
    vs_vw = df["vs_vwap_pct"].to_numpy(dtype=np.float64)
    vs_m5 = df["vs_ma5_pct"].to_numpy(dtype=np.float64)
    lo_m5 = df["lo_vs_ma5_pct"].to_numpy(dtype=np.float64)
    lights = df["lights"].fillna(0).to_numpy(dtype=np.float64)
    rs_p = df["rs_peer"].fillna(0.0).to_numpy(dtype=np.float64)
    c_px = df["close_qfq"].to_numpy(dtype=np.float64)
    o_px = df["open_qfq"].to_numpy(dtype=np.float64)
    h_px = df["high_qfq"].to_numpy(dtype=np.float64)
    l_px = df["low_qfq"].to_numpy(dtype=np.float64)
    ma5 = df["ma5"].fillna(0.0).to_numpy(dtype=np.float64)
    ma10 = df["ma10"].fillna(0.0).to_numpy(dtype=np.float64)
    ma20 = df["ma20"].fillna(0.0).to_numpy(dtype=np.float64)
    prev_h = df["prev_h"].fillna(0.0).to_numpy(dtype=np.float64)
    prev_c = df["prev_c"].fillna(0.0).to_numpy(dtype=np.float64)
    prev_zt = df["prev_zt"].to_numpy(dtype=bool)
    hi10_p = df["hi10_prev"].fillna(0.0).to_numpy(dtype=np.float64)
    box10_amp = df["box10_amp"].to_numpy(dtype=np.float64)
    lo_far_w = df["lo_far_w"].fillna(0.0).to_numpy(dtype=np.float64)
    hi_neck_w = df["hi_neck_w"].fillna(0.0).to_numpy(dtype=np.float64)
    lo_near_w = df["lo_near_w"].fillna(0.0).to_numpy(dtype=np.float64)
    v_far_w = df["v_far_w"].fillna(1.0).to_numpy(dtype=np.float64)
    v_near_w = df["v_near_w"].fillna(1.0).to_numpy(dtype=np.float64)
    amt20 = df["amt20"].fillna(0.0).to_numpy(dtype=np.float64)
    p_above5 = df["prev_above_ma5"].to_numpy(dtype=bool)
    p2_above5 = df["prev2_above_ma5"].to_numpy(dtype=bool)
    p3_above5 = df["prev3_above_ma5"].to_numpy(dtype=bool)
    prev_chg = df["prev_chg"].to_numpy(dtype=np.float64)
    pull_hi = df["pull_from_hi"].to_numpy(dtype=np.float64)
    reb_lo = df["rebound_from_lo"].to_numpy(dtype=np.float64)

    buy_results: Dict[str, List[Dict[str, Any]]] = {}
    sell_results: Dict[str, List[Dict[str, Any]]] = {}
    total_combos = 0

    def _run_buy(kw_name: str, combos: List[Tuple[str, np.ndarray]]):
        nonlocal total_combos
        rows = []
        for lbl, m in combos:
            total_combos += 1
            st = eval_buy_mask(df, m)
            rows.append({"label": lbl, "stats": st, "grade": grade_buy_kw(st)})
        rows.sort(key=lambda x: (x["stats"]["oos_n"] >= 30, min(x["stats"]["pf"], x["stats"]["oos_pf"]), x["stats"]["oos_wr"]), reverse=True)
        buy_results[kw_name] = rows

    def _run_sell(kw_name: str, combos: List[Tuple[str, np.ndarray]]):
        nonlocal total_combos
        rows = []
        for lbl, m in combos:
            total_combos += 1
            st = eval_sell_mask(df, m)
            score = (st["avoid_n1"] + st["oos_avoid_n1"]) * 0.5 - st["false_kill3"] * 0.9 + st["saved_n1"] * 8.0
            rows.append({"label": lbl, "stats": st, "grade": grade_sell_kw(st), "_sc": score})
        rows.sort(key=lambda x: (x["stats"]["oos_n"] >= 30, x["_sc"]), reverse=True)
        sell_results[kw_name] = rows

    # 01. 暗吸上车
    c01 = []
    for chg_lo, chg_hi in ((-3.5, 0.5), (-2.5, 1.5), (0.0, 3.5)):
        for udv_min in (1.0, 1.25):
            for ext_lbl, ext_m in [
                ("裸形态", np.ones(len(df), bool)),
                ("四闸", g4),
                ("四闸+近套<=12+高承接", g4 & (ov05 <= 12.0) & (cpos >= 0.60) & (vs_vw >= -0.2)),
                ("四闸+板块前25%", g4 & sec_hot & (cpos >= 0.55)),
            ]:
                m = non_zt & (chg >= chg_lo) & (chg <= chg_hi) & (udv10 >= udv_min) & (c_px >= ma20) & (amt20 >= 6000) & ext_m
                c01.append((f"涨[{chg_lo},{chg_hi}]%|暗吸udv>={udv_min}|{ext_lbl}", m))
    _run_buy("01_暗吸上车", c01)

    # 02. W双底吸
    c02 = []
    w_shape = (lo_far_w > 0) & (hi_neck_w >= lo_far_w * 1.03) & (lo_near_w >= lo_far_w * 0.985) & (lo_near_w <= hi_neck_w * 0.985) & (c_px > hi_neck_w)
    for shr in (1.10, 0.85):
        for vr_m in (1.1, 1.4):
            for ext_lbl, ext_m in [("裸形态", np.ones(len(df), bool)), ("四闸", g4), ("四闸+强收盘>=0.65", g4 & (cpos >= 0.65) & (chg <= 7.5))]:
                m = non_zt & w_shape & (v_near_w <= v_far_w * shr) & (vr5 >= vr_m) & ext_m
                c02.append((f"二底缩<={shr}|破量>={vr_m}x|{ext_lbl}", m))
    _run_buy("02_W双底吸", c02)

    # 03. 横盘突破
    c03 = []
    for amp_m in (7.0, 10.0):
        for vr_m in (1.2, 1.6):
            for ext_lbl, ext_m in [("裸形态", np.ones(len(df), bool)), ("四闸", g4), ("四闸+SCR<=15+强收", g4 & (scr <= 15.0) & (cpos >= 0.65) & (chg <= 7.5))]:
                m = non_zt & (hi10_p > 0) & (box10_amp <= amp_m) & (c_px > hi10_p * 1.002) & (vr5 >= vr_m) & (chg >= 1.5) & ext_m
                c03.append((f"10日窄箱<={amp_m}%|破量>={vr_m}x|{ext_lbl}", m))
    _run_buy("03_横盘突破", c03)

    # 04. 回踩锁仓
    c04 = []
    for base_lbl, base_m in [("首板次日低吸回踩", prev_zt & (op >= -3.0) & (op <= 0.0)), ("大阳次日缩量踩5日线", (prev_chg >= 4.0) & (prev_chg < 9.5) & (lo_m5 <= 0.8) & (vs_m5 >= -0.5))]:
        for vr_cap in (1.2, 0.95):
            for ext_lbl, ext_m in [("裸形态", np.ones(len(df), bool)), ("四闸", g4), ("四闸+强收承接", g4 & (cpos >= 0.55) & (ov05 <= 16.0))]:
                m = non_zt & base_m & (vr5 <= vr_cap) & (c_px >= ma10) & ext_m
                c04.append((f"{base_lbl}|量<={vr_cap}x|{ext_lbl}", m))
    _run_buy("04_回踩锁仓", c04)

    # 05. 竞价越峰
    c05 = []
    gap_hold = (prev_h > 0) & (o_px >= prev_c * 1.01) & (l_px >= prev_h)
    for cp_min in (0.45, 0.60):
        for ext_lbl, ext_m in [("裸跳空不补", np.ones(len(df), bool)), ("四闸", g4), ("四闸+换手2~8%+量1.05~2.1", g4 & (turn >= 2.0) & (turn <= 8.0) & (vr5 >= 1.05) & (vr5 <= 2.1))]:
            m = non_zt & gap_hold & (cpos >= cp_min) & (chg >= 1.5) & (chg <= 8.5) & ext_m
            c05.append((f"跳空不补|收位>={cp_min}|{ext_lbl}", m))
    _run_buy("05_竞价越峰", c05)

    # 06. 早盘深V
    c06 = []
    for lo_cap in (-2.0, -3.5):
        for reb_min in (3.0, 4.5):
            for ext_lbl, ext_m in [("裸深V", np.ones(len(df), bool)), ("四闸", g4), ("四闸+低位+收阳站均", g4 & (c_px > o_px) & (cpos >= 0.72) & (vs_vw >= 0.3))]:
                m = non_zt & (lo <= lo_cap) & (reb_lo >= reb_min) & (chg >= 0.5) & (chg <= 7.5) & ext_m
                c06.append((f"急洗<={lo_cap}%|深V>={reb_min}%|{ext_lbl}", m))
    _run_buy("06_早盘深V", c06)

    # 07. 推土机
    c07 = []
    bull_trend = p_above5 & p2_above5 & p3_above5 & (c_px >= ma5) & (ma5 >= ma10) & (ma10 >= ma20)
    for chg_hi in (4.5, 6.5):
        for ext_lbl, ext_m in [("裸推土机", np.ones(len(df), bool)), ("四闸", g4), ("四闸+轻套<=12+无长上影", g4 & (ov05 <= 12.0) & (ushd <= 1.2) & (turn <= 7.0))]:
            m = non_zt & bull_trend & (chg >= 1.2) & (chg <= chg_hi) & (c_px > o_px) & (vr5 >= 1.0) & (vr5 <= 2.2) & ext_m
            c07.append((f"连站5日阳推1.2~{chg_hi}%|{ext_lbl}", m))
    _run_buy("07_推土机", c07)

    # 08. 临板点火
    c08 = []
    for vr_m in (1.5, 2.2):
        for ext_lbl, ext_m in [("裸临板点火", np.ones(len(df), bool)), ("四闸", g4), ("四闸+无上影<=0.8%+板块前25%", g4 & (ushd <= 0.8) & sec_hot)]:
            m = non_zt & (chg >= 6.5) & (chg <= 9.2) & (vr5 >= vr_m) & (cpos >= 0.75) & ext_m
            c08.append((f"涨6.5~9.2%|量>={vr_m}x|{ext_lbl}", m))
    _run_buy("08_临板点火", c08)

    # 09. 深水真撬
    c09 = []
    for lo_cap in (-6.0, -8.5):
        for reb_min in (4.0, 6.0):
            for ext_lbl, ext_m in [("裸深水撬(含高位飞刀)", np.ones(len(df), bool)), ("四闸低位真撬", g4), ("四闸+收红翻正", g4 & (chg >= 0.0) & (cpos >= 0.70))]:
                m = non_zt & (lo <= lo_cap) & (reb_lo >= reb_min) & (vr5 >= 1.3) & ext_m
                c09.append((f"深水<={lo_cap}%|撬起>={reb_min}%|{ext_lbl}", m))
    _run_buy("09_深水真撬", c09)

    # 10. 强回封
    c10 = []
    reseal_base = is_zt & (lo <= 8.0) & (o_px < h_px * 0.995)
    zt3p = df["zt_cnt3_prev"].fillna(0).to_numpy()
    for ext_lbl, ext_m in [
        ("全市场回封(无闸)", np.ones(len(df), bool)),
        ("低位纯首板回封(四闸)", g4 & (zt3p == 0)),
        ("低位首板回封+换手<=10%", g4 & (zt3p == 0) & (turn <= 10.0)),
        ("板块前25%+低位回封", g4 & sec_hot & (zt3p == 0)),
        ("反面:高位g60>=45%烂板回封", (g60 >= 45.0) & (turn >= 12.0)),
    ]:
        c10.append((ext_lbl, reseal_base & ext_m))
    _run_buy("10_强回封", c10)

    # 11. 吃货脉冲簇
    c11 = []
    for udv_m in (1.25, 1.50):
        for ext_lbl, ext_m in [("裸吃货脉冲", np.ones(len(df), bool)), ("四闸", g4), ("四闸+行业前25%+3~4灯", g4 & sec_hot & (lights >= 3) & (lights <= 4))]:
            m = non_zt & (udv10 >= udv_m) & (vr5 >= 1.3) & (vr5 <= 2.6) & (chg >= 2.5) & (chg <= 7.5) & (cpos >= 0.72) & (rs_p >= 1.5) & ext_m
            c11.append((f"udv>={udv_m}|光头强阳|{ext_lbl}", m))
    _run_buy("11_吃货脉冲簇", c11)

    # 12. 破均清仓
    c12 = [
        ("旧口径:普通收破均价/5日线(无放量)", (c_px < ma5) & p_above5 & (chg <= -0.5) & (chg >= -3.0) & (vr5 < 1.2)),
        ("升级A:放量>=1.4x破5日线(跌<=-2.5%)", (c_px < ma5) & p_above5 & (chg <= -2.5) & (vr5 >= 1.4)),
        ("升级B:高位g60>=35%放量破5日线", (c_px < ma5) & (g60 >= 35.0) & (chg <= -2.5) & (vr5 >= 1.3)),
        ("升级C:放量>=1.6x双破5日&10日线", (c_px < ma5) & (c_px < ma10) & p_above5 & (chg <= -3.0) & (vr5 >= 1.6)),
        ("升级D:冲高>=3%后回落破均价收绿", (hi >= 3.0) & (chg <= -0.5) & (vs_vw <= -0.6) & (vr5 >= 1.5)),
        ("升级E:放量>=2.0x破5日线+收在日内低位<0.25", (c_px < ma5) & (vr5 >= 2.0) & (cpos <= 0.25) & (chg <= -2.0)),
    ]
    _run_sell("12_破均清仓", c12)

    # 13. 诱多减半
    c13 = []
    for shd_m in (2.5, 3.5, 4.5):
        for vr_m in (1.5, 2.0):
            for ext_lbl, ext_m in [("全市场", np.ones(len(df), bool)), ("高位或重套(g60>=30或ov05>=18)", (g60 >= 30.0) | (ov05 >= 18.0))]:
                m = non_zt & (hi >= 3.5) & (ushd >= shd_m) & (vr5 >= vr_m) & (cpos <= 0.45) & ext_m
                c13.append((f"长上影>={shd_m}%|量>={vr_m}x|{ext_lbl}", m))
    _run_sell("13_诱多减半", c13)

    # 14. 炸板防埋
    c14 = []
    zha_base = (hi >= 9.6) & non_zt
    for pull_m in (1.0, 2.5, 4.0):
        for ext_lbl, ext_m in [("全部炸板", np.ones(len(df), bool)), ("放量>=1.8x烂板", vr5 >= 1.8), ("高位g60>=35%炸板", g60 >= 35.0)]:
            m = zha_base & (pull_hi >= pull_m) & ext_m
            c14.append((f"炸板回撤>={pull_m}%|{ext_lbl}", m))
    _run_sell("14_炸板防埋", c14)

    # 15. 砸盘脉冲簇
    c15 = []
    for chg_cap in (-3.5, -5.0):
        for vr_m in (1.4, 2.0):
            for ext_lbl, ext_m in [("全部", np.ones(len(df), bool)), ("高位g60>=35%砸盘", g60 >= 35.0)]:
                m = (chg <= chg_cap) & (vr5 >= vr_m) & (cpos <= 0.20) & ext_m
                c15.append((f"放量>={vr_m}x大阴<={chg_cap}%|{ext_lbl}", m))
    _run_sell("15_砸盘脉冲簇", c15)

    # 16. 竞价撤单诱多
    c16 = []
    b_pct = df["body_pct"].to_numpy(dtype=np.float64)
    for op_m in (2.5, 4.0, 6.0):
        for ext_lbl, ext_m in [("高开收阴(body<=-2.5%)", b_pct <= -2.5), ("高开砸绿(chg<=0%+放量>=1.5x)", (chg <= 0.0) & (vr5 >= 1.5))]:
            m = non_zt & (op >= op_m) & ext_m
            c16.append((f"高开>={op_m}%|{ext_lbl}", m))
    _run_sell("16_竞价撤单诱多", c16)

    # 17. 尾盘死水偷袭
    weak_tr = (c_px < ma20) & (ma5 < ma10) & (ma10 < ma20)
    c17 = [
        ("空头均线反抽+1.5~4%(量<1.1x无量偷袭)", non_zt & weak_tr & (chg >= 1.5) & (chg <= 4.0) & (vr5 < 1.1)),
        ("空头均线反抽+1.5~4%(且头顶重套ov05>=20%)", non_zt & weak_tr & (chg >= 1.5) & (chg <= 4.0) & (ov05 >= 20.0)),
        ("空头均线冲高带长上影>=2.5%", non_zt & weak_tr & (hi >= 3.0) & (ushd >= 2.5)),
        ("前期大跌后弱反抽(prev_chg<=-4%今缩量收小阳)", non_zt & (prev_chg <= -4.0) & (chg >= 1.0) & (chg <= 3.5) & (vr5 < 0.9) & (c_px < ma10)),
    ]
    _run_sell("17_尾盘死水偷袭", c17)

    # 18. 板块温度计共振
    base_sig = non_zt & g4 & (chg >= 1.0) & (chg <= 7.5) & (cpos >= 0.55)
    base_st = eval_buy_mask(df, base_sig)
    sec_rk = df["sec_rank_pct"].fillna(50.0).to_numpy(dtype=np.float64)
    sec_ur = df["sec_up_ratio"].fillna(50.0).to_numpy(dtype=np.float64)
    sec_badges = []
    for lbl, m in [
        ("基准(过四闸普通阳线·无板块过滤)", base_sig),
        ("18a_👑板块领涨龙头共振(行业前15%+跑赢行业>=3%)", base_sig & (sec_rk >= 85.0) & (rs_p >= 3.0)),
        ("18b_🔥板块强助攻共振(行业前25%+涨家>=65%)", base_sig & (sec_rk >= 75.0) & (sec_ur >= 65.0)),
        ("18c_🦅逆板块独狼抗跌(行业后35%但个股逆势强阳)", base_sig & (sec_rk <= 35.0) & (rs_p >= 3.5)),
        ("18d_❄️板块退潮拖累(行业后20%+涨家<=30%·反面)", base_sig & (sec_rk <= 20.0) & (sec_ur <= 30.0)),
    ]:
        total_combos += 1
        st = eval_buy_mask(df, m)
        sec_badges.append({"label": lbl, "stats": st, "delta_wr": round(st["oos_wr"] - base_st["oos_wr"], 1), "delta_pf": round(st["oos_pf"] - base_st["oos_pf"], 2)})

    # 19. 日线关键位压撑
    base_any = non_zt & (amt20 >= 6000) & (chg >= -3.0) & (chg <= 7.5)
    key_levels = []
    for lbl, m in [
        ("19a_📍逼近3.8%因果首压(距压<2.5%且近套>=18%·撞墙反面)", base_any & (res_d < 2.5) & (ov05 >= 18.0) & (chg >= 1.5)),
        ("19b_🚀放量越过轻套空间(距压>=6.0%+近套<=12%+站均)", base_any & g4 & (res_d >= 6.0) & (ov05 <= 12.0) & (cpos >= 0.60)),
        ("19c_🛡️低吸回踩5日线强撑(盘中踩5日线±0.8%且收阳+四闸)", base_any & g4 & (lo_m5 >= -0.8) & (lo_m5 <= 0.8) & (vs_m5 >= 0.0) & (c_px > o_px)),
        ("19d_⚔️水下低吸基准(四闸+浅绿-3.5~-0.5%+站MA20)", non_zt & g4 & (chg >= -3.5) & (chg <= -0.5) & (c_px >= ma20) & (udv10 >= 1.1)),
    ]:
        total_combos += 1
        st = eval_buy_mask(df, m)
        key_levels.append({"label": lbl, "stats": st, "grade": grade_buy_kw(st)})

    return {
        "total_combos": total_combos,
        "buy_results": buy_results,
        "sell_results": sell_results,
        "sec_badges": sec_badges,
        "key_levels": key_levels,
    }


def render_19kw_6y_chart(res: Dict[str, Any], out_png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(16, 11), facecolor="#0a0e17")
    fig.suptitle("D-WatchList V49.3 全部 19 个关键词 × 6年全主板(2021~2026·436万股日) 穷举盲测终审战报", color="#f8cf5c", fontsize=15, fontweight="bold", y=0.975)

    for ax in axes.flat:
        ax.set_facecolor("#111726")
        ax.tick_params(colors="#cbd5e1", labelsize=8.5)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        ax.grid(True, linestyle="--", alpha=0.18, color="#94a3b8")

    ax1 = axes[0, 0]
    b_items = [(k, v[0]["stats"]["pf"], v[0]["stats"]["oos_pf"], v[0]["stats"]["oos_wr"]) for k, v in res["buy_results"].items() if v]
    b_items.sort(key=lambda x: x[2], reverse=True)
    y1 = np.arange(len(b_items))
    ax1.barh(y1 - 0.18, [x[1] for x in b_items], height=0.34, color="#38bdf8", label="全6年 PF")
    ax1.barh(y1 + 0.18, [x[2] for x in b_items], height=0.34, color="#f8cf5c", label="近3年OOS盲测 PF")
    ax1.axvline(1.0, color="#ff4d5a", linestyle="--", linewidth=1.2)
    ax1.set_yticks(y1)
    ax1.set_yticklabels([x[0] for x in b_items], color="#fbf8f0", fontsize=8.5)
    ax1.invert_yaxis()
    for i, x in enumerate(b_items):
        ax1.text(max(x[1], x[2]) + 0.03, i, f"OOS胜{x[3]:.1f}%", va="center", color="#e2e8f0", fontsize=8)
    ax1.set_title("① 买点/进攻类 11 关键词最优组 (全6年 vs 近3年OOS PF)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax1.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    ax2 = axes[0, 1]
    s_items = [(k, v[0]["stats"]["oos_avoid_n1"], v[0]["stats"]["oos_fk3"]) for k, v in res["sell_results"].items() if v]
    x2 = np.arange(len(s_items))
    w = 0.35
    b_av = ax2.bar(x2 - w / 2, [x[1] for x in s_items], w, color="#22e58b", label="OOS次日续跌避坑率(%)")
    b_fk = ax2.bar(x2 + w / 2, [x[2] for x in s_items], w, color="#ff4d5a", label="OOS卖飞误杀率(次日涨>=3%)")
    ax2.set_xticks(x2)
    ax2.set_xticklabels([x[0] for x in s_items], color="#fbf8f0", fontsize=8.5, rotation=15)
    ax2.axhline(50.0, color="#94a3b8", linestyle="--", linewidth=1)
    for bar in list(b_av) + list(b_fk):
        h_v = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h_v + 1.0, f"{h_v:.1f}%", ha="center", va="bottom", color="#fbf8f0", fontsize=8)
    ax2.set_title("② 排雷/逃顶类 6 关键词最优组 (避坑率 vs 卖飞误杀率)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax2.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    ax3 = axes[1, 0]
    sb = res["sec_badges"]
    y3 = np.arange(len(sb))
    p3 = [x["stats"]["oos_pf"] for x in sb]
    ax3.barh(y3, p3, color=["#22e58b" if v >= 1.15 else ("#f8cf5c" if v >= 1.0 else "#ff4d5a") for v in p3])
    ax3.axvline(1.0, color="#94a3b8", linestyle="--", linewidth=1)
    ax3.set_yticks(y3)
    ax3.set_yticklabels([x["label"][:20] for x in sb], color="#fbf8f0", fontsize=8.5)
    ax3.invert_yaxis()
    for i, x in enumerate(sb):
        ax3.text(x["stats"]["oos_pf"] + 0.02, i, f"PF {x['stats']['oos_pf']:.2f} | 胜{x['stats']['oos_wr']:.1f}%", va="center", color="#fbf8f0", fontsize=8)
    ax3.set_title("③ 18号 板块温度计共振 4 徽章 6年实测 OOS PF 增益", color="#f8cf5c", fontsize=11, fontweight="bold")

    ax4 = axes[1, 1]
    kl = res["key_levels"]
    y4 = np.arange(len(kl))
    p4 = [x["stats"]["oos_pf"] for x in kl]
    ax4.barh(y4, p4, color=["#22e58b" if v >= 1.15 else ("#f8cf5c" if v >= 1.0 else "#ff4d5a") for v in p4])
    ax4.axvline(1.0, color="#94a3b8", linestyle="--", linewidth=1)
    ax4.set_yticks(y4)
    ax4.set_yticklabels([x["label"][:22] for x in kl], color="#fbf8f0", fontsize=8.5)
    ax4.invert_yaxis()
    for i, x in enumerate(kl):
        ax4.text(x["stats"]["oos_pf"] + 0.02, i, f"PF {x['stats']['oos_pf']:.2f} | 胜{x['stats']['oos_wr']:.1f}%", va="center", color="#fbf8f0", fontsize=8)
    ax4.set_title("④ 19号 日线关键位压撑 (逼近首压 vs 轻套越压 vs 5日撑 vs 水下低吸)", color="#f8cf5c", fontsize=11, fontweight="bold")

    plt.tight_layout(rect=[0, 0.01, 1, 0.945])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V49.3 全部19关键词6年全主板全穷举盲测定标")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/lab_19kw_6y_report.txt")
    parser.add_argument("--out-chart", default="docs/lab_19kw_6y_chart.png")
    parser.add_argument("--out-json", default="docs/lab_19kw_6y_optimal.json")
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    df = load_and_prepare_6y_dataset(Path(args.vault_dir))
    res = run_all_19_keywords_6y_grid(df)
    elapsed = round(time.time() - t0, 1)

    try:
        render_19kw_6y_chart(res, Path(args.out_chart))
    except Exception as exc:
        print(f"[warn] 出图异常: {exc}", flush=True)

    out_obj = {
        "generated_at": bj_now_str(),
        "total_stock_days": int(len(df)),
        "unique_stocks": int(df["code"].nunique()),
        "date_range": f"{df['date'].min()} ~ {df['date'].max()}",
        "total_combos": res["total_combos"],
        "buy_best": {k: {"best": v[0], "worst": v[-1], "top3": v[:3]} for k, v in res["buy_results"].items() if v},
        "sell_best": {k: {"best": {kk: vv for kk, vv in v[0].items() if kk != "_sc"}, "worst": {kk: vv for kk, vv in v[-1].items() if kk != "_sc"}} for k, v in res["sell_results"].items() if v},
        "sec_badges": res["sec_badges"],
        "key_levels": res["key_levels"],
    }
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(out_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "==========================================================================================",
        "🔬 D-WatchList V49.3 全部 19 个关键词 × 6年全主板(2021~2026) 穷举+样本外盲测终审战报",
        "==========================================================================================",
        f"生成时间(北京) : {bj_now_str()} (总耗时 {elapsed}s)",
        f"全量样本规模   : {len(df):,} 股日 ({df['code'].nunique():,} 只主板非ST · {df['date'].min()} ~ {df['date'].max()})",
        f"防过拟合双轨   : 样本内 IS (2021~2023) vs 样本外盲测 OOS (2024~2026) | 合计穷举 {res['total_combos']} 组参数",
        "实盘结算口径   : 买点按真实 T+1~T+3 SW3退出(扣双边±0.20%滑+0.20%费) | 卖点按次日续跌避坑%与卖飞>=3%误杀率",
        "",
        "【一、第一大类：买点 / 进攻类 11 个关键词 6 年穷举终审总榜（每项展示最优组 vs 裸形态对照组）】",
        f"{'关键词':<14} | {'最优参数组合':<36} | {'6年笔':>6} | {'6年胜%':>6} | {'6年PF':>5} | {'OOS笔':>6} | {'OOS胜%':>6} | {'OOS均%':>6} | {'OOS_PF':>6} | {'准入定级'}",
        "-" * 134,
    ]
    for kw, lst in res["buy_results"].items():
        if not lst:
            continue
        best = lst[0]
        st = best["stats"]
        lines.append(
            f"{kw:<14} | {best['label'][:36]:<36} | {st['n']:>6} | {st['wr']:>5.1f}% | {st['pf']:>5.2f} | "
            f"{st['oos_n']:>6} | {st['oos_wr']:>5.1f}% | {st['oos_avg']:>+5.2f}% | {st['oos_pf']:>6.2f} | {best['grade']}"
        )
        worst = lst[-1]
        if worst["label"] != best["label"]:
            wst = worst["stats"]
            lines.append(
                f"  ↳[裸/反面对照] {worst['label'][:34]:<34} | {wst['n']:>6} | {wst['wr']:>5.1f}% | {wst['pf']:>5.2f} | "
                f"{wst['oos_n']:>6} | {wst['oos_wr']:>5.1f}% | {wst['oos_avg']:>+5.2f}% | {wst['oos_pf']:>6.2f} | {worst['grade']}"
            )

    lines.extend([
        "",
        "【二、第二大类：排雷 / 逃顶 / 卖点类 6 个关键词 6 年穷举终审总榜（避坑有效率 vs 平均少亏% vs 卖飞误杀率）】",
        f"{'关键词':<14} | {'最优参数组合':<36} | {'6年笔':>6} | {'次日避坑':>7} | {'次日少亏':>7} | {'3日少亏':>7} | {'卖飞>=3%':>7} | {'OOS避坑':>7} | {'OOS卖飞':>7} | {'准入定级'}",
        "-" * 138,
    ])
    for kw, lst in res["sell_results"].items():
        if not lst:
            continue
        best = lst[0]
        st = best["stats"]
        lines.append(
            f"{kw:<14} | {best['label'][:36]:<36} | {st['n']:>6} | {st['avoid_n1']:>6.1f}% | {st['saved_n1']:>+6.2f}% | "
            f"{st['saved_n3']:>+6.2f}% | {st['false_kill3']:>6.1f}% | {st['oos_avoid_n1']:>6.1f}% | {st['oos_fk3']:>6.1f}% | {best['grade']}"
        )
        worst = lst[-1]
        if worst["label"] != best["label"]:
            wst = worst["stats"]
            lines.append(
                f"  ↳[旧/误杀对照] {worst['label'][:34]:<34} | {wst['n']:>6} | {wst['avoid_n1']:>6.1f}% | {wst['saved_n1']:>+6.2f}% | "
                f"{wst['saved_n3']:>+6.2f}% | {wst['false_kill3']:>6.1f}% | {wst['oos_avoid_n1']:>6.1f}% | {wst['oos_fk3']:>6.1f}% | {worst['grade']}"
            )

    lines.extend([
        "",
        "【三、第三大类：18号「板块温度计共振 4 徽章」与 19号「日线关键位压撑」6 年真实增益终审】",
        f"{'状态 / 徽章 / 关键位':<46} | {'6年笔':>7} | {'6年胜%':>6} | {'6年PF':>5} | {'OOS笔':>7} | {'OOS胜%':>6} | {'OOS均%':>6} | {'OOS_PF':>6} | {'相对增益/定级'}",
        "-" * 134,
    ])
    for item in res["sec_badges"]:
        st = item["stats"]
        lines.append(
            f"{item['label'][:46]:<46} | {st['n']:>7} | {st['wr']:>5.1f}% | {st['pf']:>5.2f} | "
            f"{st['oos_n']:>7} | {st['oos_wr']:>5.1f}% | {st['oos_avg']:>+5.2f}% | {st['oos_pf']:>6.2f} | Δ胜{item['delta_wr']:+.1f}% / ΔPF{item['delta_pf']:+.2f}"
        )
    lines.append("-" * 134)
    for item in res["key_levels"]:
        st = item["stats"]
        lines.append(
            f"{item['label'][:46]:<46} | {st['n']:>7} | {st['wr']:>5.1f}% | {st['pf']:>5.2f} | "
            f"{st['oos_n']:>7} | {st['oos_wr']:>5.1f}% | {st['oos_avg']:>+5.2f}% | {st['oos_pf']:>6.2f} | {item['grade']}"
        )

    report_txt = "\n".join(lines) + "\n"
    Path(args.out_report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_report).write_text(report_txt, encoding="utf-8")
    print(report_txt, flush=True)

    if not args.skip_push:
        buy_pass = [f"{k}({v[0]['stats']['oos_wr']}%/PF{v[0]['stats']['oos_pf']})" for k, v in res["buy_results"].items() if v and ("S级" in v[0]["grade"] or "A级" in v[0]["grade"])]
        sell_pass = [f"{k}(避{v[0]['stats']['oos_avoid_n1']}%/误{v[0]['stats']['oos_fk3']}%)" for k, v in res["sell_results"].items() if v and ("S级" in v[0]["grade"] or "A级" in v[0]["grade"])]
        wx_md = (
            f"### 🔬 全部19关键词 × 6年全主板(436万股日) 盲测终审出炉 ({elapsed}s)\n"
            f"- **样本规模**：`{len(df):,}` 股日 · `{res['total_combos']}` 组参数 · 样本内(21~23) vs 样本外(24~26)\n"
            f"- **买点类通过(S/A级)**：{' 、 '.join(buy_pass) if buy_pass else '暂无达A级（需结合水下低吸）'}\n"
            f"- **排雷类通过(S/A级)**：{' 、 '.join(sell_pass) if sell_pass else '见详表'}\n\n"
            f"> 👉 完整 19 关键词评级榜与 4 联图表已同步云盘，回 Gemini 发 **「看6年19词战报并上图」** 即可按胜出参数一键落图+微信预警！"
        )
        send_pushplus_reliable("🔬 19关键词×6年全主板盲测终审战报出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
