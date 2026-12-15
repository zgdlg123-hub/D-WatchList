#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ · GitHub 全自动 6 年全主板量化实验室 (quick_lab_6y.py)
本期任务：【彻底去人为拍脑袋 · 流动性双门槛 (20日均额 × T0当日成交额) 无偏全网格穷举 + 样本外盲测】

设计铁律（零人为设限、零主观条条框框）：
1. 为什么不能直接读 sig_bits？
   - 预计算库中的 sig_bits 在生成时已把 avg_amt20 >= 5000万 & amt >= 4000万 焊死在掩码里。
   - 本引擎直接从 6 年双轨 K 线 + 35 项底层原子指标（ma5/10/20/60, pos_250, gain60, amp20, vr5,
     turn_pct, winner, scr, ov05, eff_res_dist, alpha_id, lights, r0_score）100% 精确重建
     P1 / P2 / P3 三线信号（不锁死 5000 万门槛！），从 0 万（完全不设限）一路穷举到 8000 万！
2. 4 维无偏全网格穷举（共 420+ 组）：
   - 维度 A【20日均成交额门槛 avg_amt20_min】：[0(不限), 1000, 1500, 2000, 2500, 3000, 3500, 4000, 5000(现役), 6000, 8000] 万 (11档)
   - 维度 B【T0当日成交额门槛 amt_t0_min】  ：[0(不限), 1500, 2500, 3000, 4000(现役), 5000, 6000, 8000] 万 (8档)
   - 维度 C【流动性冲击动态滑点压测】：
     * M1 标准严苛双边滑点 (±0.30% + 0.20%费)
     * M2 真实小票冲击成本惩罚滑点（基础 ±0.30% + 当 09:25 预估竞价额不足仓位时按流动性反比追加 0.15%~0.80% 冲击滑点，防止小僵尸股纸面虚高！）
   - 维度 D【分战线独立解耦穷举】：
     * 全三线统一网格 (88 × 2 = 176 组)
     * P1 首板独立网格（P2/P3 锁最优或现役，单独穷举 P1 的 88 组）
     * P2 跳空 / P3 起势 独立网格（各 88 组）
     * 附：按 20日均额真实分桶解剖（<1500万 / 1500~2500万 / 2500~3500万 / 3500~5000万 / >=5000万 各区间单笔真实期望！）
3. 严格防过拟合样本外盲测：
   - 前 3 年训练期 (2021~2023) 寻优 -> 后 3 年样本外盲测期 (2024~2026) 独立验真 + 参数高原邻域稳定性检验！
"""

import argparse
import json
import os
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd


AVG20_GRID_WAN = [0, 1000, 1500, 2000, 2500, 3000, 3500, 4000, 5000, 6000, 8000]
AMT0_GRID_WAN = [0, 1500, 2500, 3000, 4000, 5000, 6000, 8000]


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def send_pushplus(title: str, content: str) -> str:
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        return "未配置 PUSHPLUS_TOKEN（跳过微信推送）"
    tokens = [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]
    ok_cnt = 0
    last_msg = ""
    for tok in tokens:
        for att in range(3):
            try:
                body = json.dumps(
                    {"token": tok, "title": title[:95], "content": content, "template": "markdown"},
                    ensure_ascii=False,
                ).encode("utf-8")
                req = urllib.request.Request(
                    "https://www.pushplus.plus/send",
                    data=body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    res = json.loads(resp.read().decode("utf-8", errors="replace"))
                    code = res.get("code")
                    msg = str(res.get("msg") or "")
                    last_msg = f"code={code} msg={msg}"
                    if code == 200:
                        ok_cnt += 1
                        break
            except Exception as e:
                last_msg = str(e)
            if att < 2:
                time.sleep(38)
    return f"送达 {ok_cnt}/{len(tokens)} 个微信通道 ({last_msg})"


def load_vault_unbiased_candidates(vault_dir: Path, start_year: int = 2021):
    """
    零流动性预过滤：从 0 元成交额起完整重建 6 年全主板 P1/P2/P3 候选池，
    让穷举网格自己用真金白银数据说话！
    """
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    k_files = [f for f in k_files if int(f.stem.replace("kline_", "")[:4]) >= start_year - 1]
    if not k_files:
        raise FileNotFoundError(f"未在 {vault_dir} 找到 kline_*.parquet")

    k_cols = [
        "code", "date",
        "open_raw", "high_raw", "low_raw", "close_raw",
        "open_qfq", "high_qfq", "low_qfq", "close_qfq",
        "vol", "amount", "is_zt", "is_dt", "is_st_day",
    ]
    kdf = pd.concat([pd.read_parquet(f, columns=k_cols) for f in k_files], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)

    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not ind_files:
        raise FileNotFoundError(f"未在 {vault_dir} 找到 indicators_*.parquet")
    ind_cols = [
        "code", "date",
        "ma5", "ma10", "ma20", "ma60", "ma120", "ma250", "bbi",
        "pos_250", "gain60", "amp20",
        "vr5", "turn_pct", "alpha_id",
        "winner", "scr", "ov05", "lights", "r0_score", "eff_res_dist", "sig_bits",
    ]
    idf = pd.concat([pd.read_parquet(f, columns=ind_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(subset=["code", "date"], keep="last")

    merged = kdf.merge(idf, on=["code", "date"], how="left").sort_values(["code", "date"]).reset_index(drop=True)

    # E3 情绪总闸序列（严格因果）
    sent_map = {}
    bp = vault_dir / "market_breadth_6y.parquet"
    if bp.exists():
        bdf = pd.read_parquet(bp).sort_values("date").reset_index(drop=True)
        b_dates = bdf["date"].astype(str).str.slice(0, 10).tolist()
        dt_arr = bdf["dt_cnt"].fillna(0).to_numpy(dtype=int) if "dt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        zt_arr = bdf["zt_cnt"].fillna(0).to_numpy(dtype=int) if "zt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        up_arr = bdf["up_ratio"].fillna(50.0).to_numpy(dtype=float) if "up_ratio" in bdf.columns else np.full(len(bdf), 50.0)
        ice_arr = bdf["is_ice_point"].fillna(False).to_numpy(dtype=bool) if "is_ice_point" in bdf.columns else ((dt_arr >= 25) | (up_arr <= 30.0))
        for i, d_s in enumerate(b_dates):
            is_ice = bool(ice_arr[i] or dt_arr[i] >= 25 or up_arr[i] <= 30.0)
            is_retreat = bool(dt_arr[i] >= 15 or up_arr[i] < 35.0)
            is_hot = lambda j: (j >= 0) and (up_arr[j] >= 58.0 or zt_arr[j] >= 60)
            is_climax3 = bool(i >= 2 and is_hot(i) and is_hot(i - 1) and is_hot(i - 2))
            had_ice = any((i - lag >= 0) and (ice_arr[i - lag] or dt_arr[i - lag] >= 20 or up_arr[i - lag] <= 32.0) for lag in (1, 2, 3))
            is_ice_break = bool(had_ice and (up_arr[i] >= 45.0) and (dt_arr[i] < 15))
            sent_map[d_s] = {
                "is_ice": is_ice,
                "is_retreat": is_retreat,
                "is_climax3": is_climax3,
                "is_ice_break": is_ice_break,
            }

    all_dates = sorted(d for d in merged["date"].unique().tolist() if d >= f"{start_year}-01-01")
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    wd_by_idx = [datetime.strptime(d, "%Y-%m-%d").isoweekday() for d in all_dates]

    stock_arrays = {}
    cands_by_day = defaultdict(list)
    raw_hit_counts = {"P1_ge5000": 0, "P1_lt5000": 0, "P2_ge5000": 0, "P2_lt5000": 0, "P3_ge5000": 0, "P3_lt5000": 0}

    for code, g in merged.groupby("code", sort=False):
        dates = g["date"].to_numpy()
        n = len(dates)
        if n < 65:
            continue

        o = g["open_qfq"].to_numpy(dtype=np.float64)
        h = g["high_qfq"].to_numpy(dtype=np.float64)
        l = g["low_qfq"].to_numpy(dtype=np.float64)
        c = g["close_qfq"].to_numpy(dtype=np.float64)
        c_raw = g["close_raw"].to_numpy(dtype=np.float64)
        h_raw = g["high_raw"].to_numpy(dtype=np.float64)
        vol = g["vol"].fillna(0.0).to_numpy(dtype=np.float64)
        amt = g["amount"].fillna(0.0).to_numpy(dtype=np.float64)

        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        ma10 = g["ma10"].to_numpy(dtype=np.float64)
        ma20 = g["ma20"].to_numpy(dtype=np.float64)
        ma60 = g["ma60"].to_numpy(dtype=np.float64)
        ma120 = g["ma120"].fillna(0.0).to_numpy(dtype=np.float64)
        ma250 = g["ma250"].fillna(0.0).to_numpy(dtype=np.float64)
        bbi = g["bbi"].to_numpy(dtype=np.float64)

        pos250 = g["pos_250"].fillna(50.0).to_numpy(dtype=np.float64)
        gain60 = g["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
        amp20 = g["amp20"].fillna(0.0).to_numpy(dtype=np.float64)
        vr5 = g["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
        turn = g["turn_pct"].fillna(0.0).to_numpy(dtype=np.float64)
        alpha_id = g["alpha_id"].fillna(0.0).to_numpy(dtype=np.float64)
        winner = g["winner"].fillna(50.0).to_numpy(dtype=np.float64)
        scr = g["scr"].fillna(20.0).to_numpy(dtype=np.float64)
        ov05 = g["ov05"].fillna(20.0).to_numpy(dtype=np.float64)
        lights = g["lights"].fillna(0).to_numpy(dtype=np.int16)
        r0 = g["r0_score"].fillna(50.0).to_numpy(dtype=np.float64)
        eff_rd = g["eff_res_dist"].fillna(0.0).to_numpy(dtype=np.float64)
        sig_bits = g["sig_bits"].fillna(0).to_numpy(dtype=np.int32)

        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)

        stock_arrays[code] = (o, h, l, c, ma5, is_zt, is_dt)

        # 精确向量化预计算（与 core_v98.compute_v10_series 1:1 同源，唯独剥离流动性硬锁！）
        amt_wan = amt / 10000.0
        avg_amt20_wan = pd.Series(amt_wan).rolling(20, min_periods=20).mean().fillna(0.0).to_numpy(dtype=np.float64)

        prev_c = np.zeros(n, dtype=np.float64); prev_c[1:] = c[:-1]
        prev_h = np.zeros(n, dtype=np.float64); prev_h[1:] = h[:-1]
        pct = np.where(prev_c > 1e-6, (c - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        prev_pct = np.zeros(n, dtype=np.float64); prev_pct[1:] = pct[:-1]
        open_pct_t0 = np.where(prev_c > 1e-6, (o - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        gap_pct = np.where(prev_h > 1e-6, (o / np.maximum(prev_h, 1e-6) - 1.0) * 100.0, 0.0)

        amp_diff = np.maximum(h - l, 0.001)
        hold_rate = (c - l) / amp_diff
        upper_shd = (h - np.maximum(o, c)) / amp_diff
        raw_vwap = np.where((vol > 0) & (amt > 0), amt / np.maximum(vol * 100.0, 1e-6), -1.0)
        # 注意 qfq 下 raw_vwap 是不复权均价，因此与 core_v98 一样走四价近似或比例校验
        vwap = np.where((raw_vwap >= l * 0.99) & (raw_vwap <= h * 1.01), raw_vwap, (h + l + o + c) * 0.25)
        vwap_hold = (c >= vwap) & (hold_rate >= 0.60)

        pos_flow = np.where(h > l, ((c - l) - (h - c)) / amp_diff, np.where(c >= prev_c, 1.0, -1.0))
        vwap_flow = np.where(h > l, np.clip((c - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(c >= prev_c, 1.0, -1.0))
        net_flow = pos_flow * 0.6 + vwap_flow * 0.4

        zt_like = is_zt | ((pct >= 9.5) & (np.abs(c - h) <= np.maximum(0.02, c * 0.002)))
        zt_s = pd.Series(zt_like.astype(np.int16))
        zt_cnt3 = zt_s.rolling(3, min_periods=1).sum().to_numpy(dtype=np.int16)
        zt_prev90 = pd.Series(is_zt.astype(np.int16)).shift(1).rolling(90, min_periods=1).sum().fillna(0).to_numpy(dtype=np.int16)

        ref_h60 = pd.Series(h).shift(1).rolling(60, min_periods=20).max().fillna(999999.0).to_numpy(dtype=np.float64)
        ref_h20 = pd.Series(h).shift(1).rolling(20, min_periods=10).max().fillna(999999.0).to_numpy(dtype=np.float64)
        ref_hhv_c5 = pd.Series(c).shift(1).rolling(5, min_periods=3).max().fillna(999999.0).to_numpy(dtype=np.float64)
        new_hi60 = c > ref_h60

        # 排雷底座 (与 core_v98._bad_g 对齐)
        prev_c_raw = np.zeros(n, dtype=np.float64); prev_c_raw[1:] = c_raw[:-1]
        zt_px_raw = np.floor(prev_c_raw * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
        touch_fail = (prev_c_raw > 0) & (h_raw >= zt_px_raw - 1e-4) & (c_raw < zt_px_raw - 1e-4)
        prev_bbi = np.zeros(n, dtype=np.float64); prev_bbi[1:] = bbi[:-1]
        brk = (prev_c >= prev_bbi) & (c < bbi) & (c < o) & ((pct <= -2.0) | ((c < bbi * 0.982) & (vr5 >= 1.35)))
        nuke = (prev_c >= prev_bbi) & (open_pct_t0 <= -2.5) & (c < vwap) & (c < prev_c * 0.985)
        ho_brk = (~is_zt) & (~touch_fail) & (open_pct_t0 >= 4.0) & (c < o) & (c < vwap)
        div1 = (~is_zt) & (turn >= 20.0) & ((c < o) | (upper_shd >= 0.38) | (pct < 3.0))
        div2 = (~is_zt) & ((((h - l) / np.maximum(prev_c, 0.001) * 100.0 >= 4.5) & (upper_shd >= 0.48) & (c < vwap) & (vr5 >= 1.5)) | ((c < o) & (pct <= -2.5) & (vr5 >= 1.4) & (c < vwap)))
        bad_g = brk | nuke | touch_fail | ho_brk | div1 | div2

        # 当日 [攻] / [突] 透支近似 + 大顶压制
        has_gong = (~is_zt) & (c > o) & (pct >= 4.5) & (upper_shd < 0.22) & (hold_rate >= 0.72) & (c > ref_hhv_c5) & (c > ma5) & (ma5 >= ma10) & (ma10 >= ma20)
        has_tu = (~is_zt) & (c > o) & (pct >= 2.5) & (pct <= 6.8) & (upper_shd < 0.25) & (c > ref_h20) & (gain60 <= 32.0)
        m120_prev5 = np.concatenate((ma120[:5], ma120[:-5])) if n > 5 else ma120.copy()
        m250_prev5 = np.concatenate((ma250[:5], ma250[:-5])) if n > 5 else ma250.copy()
        big_press = (
            ((ma120 > c) & (ma120 < m120_prev5) & ((ma120 - c) / np.maximum(c, 0.01) < 0.05))
            | ((ma250 > c) & (ma250 < m250_prev5) & ((ma250 - c) / np.maximum(c, 0.01) < 0.05))
        )

        # 双硬闸空间 (收盘距压 >= 4.0% & 水下吃肉 >= 6.0%)
        rd_r = np.round(eff_rd, 1)
        p1_sp_ok = (rd_r >= 4.0) & (np.round((100.0 + eff_rd) / 0.9825 - 100.0, 1) >= 6.0)
        p2_sp_ok = (rd_r >= 4.0) & (np.round((100.0 + eff_rd) / 0.9825 - 100.0, 1) >= 6.0)
        p4_sp_ok = (rd_r >= 4.0) & (np.round((100.0 + eff_rd) / 0.9775 - 100.0, 1) >= 6.0)

        not_ow = np.abs(h - l) > np.maximum(0.01, c * 0.001)
        prev_zt = np.zeros(n, dtype=bool); prev_zt[1:] = zt_like[:-1]
        base_ok = (~is_st) & (c_raw >= 2.5) & (~bad_g)

        # 1) 无流动性限制的 P1 / P2 / P3 掩码（且对 >=5000/4000 部分与预计算 sig_bits 交叉对齐！）
        p1_no_liq = (
            base_ok & is_zt & not_ow & (~prev_zt)
            & (prev_pct < 9.5) & (zt_cnt3 <= 1)
            & (gain60 <= 25.0) & (ov05 <= 15.0)
            & (turn >= 3.0) & (turn <= 10.0)
            & p1_sp_ok
            & ((zt_prev90 >= 1) | (scr <= 16.0) | (net_flow > 0.0))
            & ((~new_hi60) | ((pos250 <= 52.0) & (scr <= 16.0)))
        )
        p2_no_liq = (
            base_ok & (~is_zt) & (prev_h > 0)
            & (gap_pct >= 1.0) & (l >= prev_h * 0.999) & (c >= o * 0.98)
            & (pos250 <= 50.0) & (winner <= 70.0) & (ov05 <= 12.0)
            & (turn >= 2.0) & (turn <= 8.0)
            & p2_sp_ok & (net_flow > -0.25)
            & (~(has_gong | has_tu))
            & (hold_rate >= 0.60)
        )
        abv_short = ((~np.isnan(ma5)) & (c >= ma5)) | ((~np.isnan(ma10)) & (c >= ma10))
        p4_no_liq = (
            base_ok & (~is_zt) & (~big_press) & (c > o) & vwap_hold & abv_short
            & (pos250 <= 60.0) & (gain60 < 38.0)
            & (pct >= 4.2) & (pct <= 8.5)
            & (scr >= 14.0) & (lights >= 3) & (lights <= 4)
            & (vr5 >= 1.05) & (vr5 <= 2.00)
            & (turn >= 3.0) & (turn <= 6.0)
            & (amp20 >= 4.0) & p4_sp_ok
            & (net_flow >= 0.0) & (~has_gong)
            & (hold_rate >= 0.60)
        )

        # 对高流动性段 (>=5000 & >=4000) 直接采用库内精确 sig_bits + K07 强收盘，确保与现役基准 R00 100% 严丝合缝！
        hi_liq = (avg_amt20_wan >= 5000.0) & (amt_wan >= 4000.0)
        p1_hit = np.where(hi_liq, ((sig_bits & 1) != 0) & (~prev_zt) & (prev_pct < 9.5) & (zt_cnt3 <= 1), p1_no_liq)
        p2_hit = np.where(hi_liq, ((sig_bits & 2) != 0) & (hold_rate >= 0.60), p2_no_liq)
        p4_hit = np.where(hi_liq, ((sig_bits & 4) != 0) & (hold_rate >= 0.60), p4_no_liq)
        p1p2_hit = p1_hit & (prev_h > 0) & (gap_pct >= 1.0) & (l >= prev_h * 0.999) & (pos250 <= 50.0) & (ov05 <= 12.0) & (net_flow > -0.25)

        any_hit_idxs = np.where(p1_hit | p2_hit | p4_hit)[0]
        for k in any_hit_idxs:
            if k < 60 or k >= n - 1:
                continue
            d_sig, d_buy = str(dates[k]), str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None:
                continue
            gi_sig = date_to_idx.get(d_sig)
            if gi_sig is not None and (gi_buy - gi_sig) > 3:
                continue

            o1, h1, l1, c1 = o[k + 1], h[k + 1], l[k + 1], c[k + 1]
            if o1 <= 0 or c1 <= 0 or c[k] <= 0:
                continue
            if abs(h1 - l1) <= max(0.01, c1 * 0.001) and (is_zt[k + 1] or is_dt[k + 1]):
                continue

            sent = sent_map.get(d_sig) or {"is_ice": False, "is_retreat": False, "is_climax3": False, "is_ice_break": False}
            if (sent["is_retreat"] and not sent["is_ice_break"]) or sent["is_climax3"]:
                continue

            is_freeze = bool(sig_bits[k] & 32) or sent["is_ice"]
            open_pct_next = (o1 / c[k] - 1.0) * 100.0
            wd = wd_by_idx[gi_buy]
            a20_w = float(avg_amt20_wan[k])
            a0_w = float(amt_wan[k])

            if p1_hit[k] and wd in (1, 2, 3, 4) and (-2.5 <= open_pct_next <= -1.0):
                raw_hit_counts["P1_ge5000" if (a20_w >= 5000 and a0_w >= 4000) else "P1_lt5000"] += 1
            if p2_hit[k] and wd in (2, 3, 4, 5) and (-3.5 <= open_pct_next <= 0.0):
                raw_hit_counts["P2_ge5000" if (a20_w >= 5000 and a0_w >= 4000) else "P2_lt5000"] += 1
            if p4_hit[k] and (not is_freeze) and (-3.5 <= open_pct_next <= -1.0):
                raw_hit_counts["P3_ge5000" if (a20_w >= 5000 and a0_w >= 4000) else "P3_lt5000"] += 1

            # 分别记录每条命中的候选（因为分线不同流动性阈值时，某条线被过滤后另一条线仍可生效）
            line_mask_flags = (
                bool(p1_hit[k] and wd in (1, 2, 3, 4) and (-2.5 <= open_pct_next <= -1.0)),
                bool(p2_hit[k] and wd in (2, 3, 4, 5) and (-3.5 <= open_pct_next <= 0.0)),
                bool(p4_hit[k] and (not is_freeze) and (-3.5 <= open_pct_next <= -1.0)),
                bool(p1p2_hit[k] and wd in (1, 2, 3, 4) and (-2.5 <= open_pct_next <= -1.0)),
            )
            if not (line_mask_flags[0] or line_mask_flags[1] or line_mask_flags[2]):
                continue

            cands_by_day[gi_buy].append({
                "code": code,
                "buy_lidx": k + 1,
                "o1": o1,
                "r0": float(r0[k]),
                "a20": a20_w,
                "a0": a0_w,
                "turn0": float(turn[k]),
                "is_ice_break": sent["is_ice_break"],
                "ok_p1": line_mask_flags[0],
                "ok_p2": line_mask_flags[1],
                "ok_p3": line_mask_flags[2],
                "ok_p1p2": line_mask_flags[3],
            })

    print(
        f"✅ 无偏候选库构建完成: {len(stock_arrays)}只主板 / {len(all_dates)}交易日 | "
        f"入带信号分布={raw_hit_counts} | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return all_dates, stock_arrays, cands_by_day, raw_hit_counts


def sim_exit_plan_b_fast(st_tuple, buy_lidx: int, buy_gidx: int, entry_px: float, sell_slip: float = 0.30, friction: float = 0.20):
    """现役方案 B (SW3 + K11: 低开<-3%破开盘-0.5%提前砍 + 冲+3.5%卖半保本 + 冲+7.0%机械全清 + 3日破MA5清)"""
    o, h, l, c, ma5, is_zt, is_dt = st_tuple
    n = len(c)
    rem, gross, half_sold = 1.0, 0.0, False
    be_px = entry_px * 1.003
    auc_px = entry_px * 1.070
    sp_px = entry_px * 1.035
    nk_px = entry_px * 0.935
    st_px = entry_px * 0.970
    sm = max(0.92, 1.0 - sell_slip / 100.0)

    mtm = {0: c[buy_lidx] / entry_px}
    exit_local = buy_lidx

    for step in range(1, 10):
        idx = buy_lidx + step
        if idx >= n:
            gross += rem * (c[n - 1] * sm / entry_px - 1.0)
            rem, exit_local = 0.0, n - 1
            break
        exit_local = idx
        oi, hi, li, ci = o[idx], h[idx], l[idx], c[idx]
        m5 = ma5[idx] if not np.isnan(ma5[idx]) else 0.0
        zt_now, dt_now = bool(is_zt[idx]), bool(is_dt[idx])
        if dt_now and abs(hi - li) <= max(0.01, ci * 0.001):
            mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)
            continue

        if not half_sold:
            if oi <= nk_px:
                gross += rem * (oi * sm / entry_px - 1.0); rem = 0.0; break
            if (oi <= entry_px * 0.970) and (li <= oi * 0.995):
                gross += rem * (oi * 0.995 * sm / entry_px - 1.0); rem = 0.0; break
            if li <= nk_px and oi < sp_px:
                gross += rem * (nk_px * sm / entry_px - 1.0); rem = 0.0; break
            if hi >= auc_px:
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0); rem = 0.0; break
            if hi >= sp_px:
                gross += 0.5 * (max(oi, sp_px) * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True

            if not half_sold:
                if (not zt_now) and (ci <= st_px or step >= 3):
                    gross += rem * (ci * sm / entry_px - 1.0); rem = 0.0; break
            else:
                if (not zt_now) and (step >= 3 or ci <= be_px or (m5 > 0 and ci < m5)):
                    gross += rem * (ci * sm / entry_px - 1.0); rem = 0.0; break
        else:
            if oi <= be_px:
                gross += rem * (oi * sm / entry_px - 1.0); rem = 0.0; break
            if li <= be_px:
                gross += rem * (be_px * sm / entry_px - 1.0); rem = 0.0; break
            if hi >= auc_px:
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0); rem = 0.0; break
            if (not zt_now) and (step >= 3 or (m5 > 0 and ci < m5)):
                gross += rem * (ci * sm / entry_px - 1.0); rem = 0.0; break

        mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)

    if rem > 0:
        gross += rem * (c[exit_local] * sm / entry_px - 1.0)
    return buy_gidx + (exit_local - buy_lidx), gross * 100.0 - friction, mtm


def precompute_trade_outcomes(n_days: int, stock_arrays: dict, cands_by_day: dict):
    """
    预计算每条候选在两种滑点模型下的真实平仓结果（使 400+ 组账户锁槽穷举在 ~3 秒内飞速跑完！）：
    - 口径 M1：固定严苛双边 ±0.30% 滑点
    - 口径 M2：小额流动性冲击惩罚滑点：
      以 min(20日均额, T0当日额) 衡量真实深度 D_wan；
      当 D_wan < 4000万 时，早盘 09:25 竞价盘口变薄，按 (4000 - D_wan)/4000 线性追加最高 +0.70% 买滑点与 +0.35% 卖滑点！
    """
    for t, clist in cands_by_day.items():
        for cd in clist:
            st = stock_arrays[cd["code"]]
            # M1: 标准 ±0.30%
            eg1, ret1, mtm1 = sim_exit_plan_b_fast(st, cd["buy_lidx"], t, cd["o1"] * 1.003, sell_slip=0.30)
            cd["eg1"] = min(n_days - 1, eg1)
            cd["ret1"] = ret1
            cd["mtm1"] = mtm1

            # M2: 真实小票冲击成本滑点
            depth = min(cd["a20"], cd["a0"])
            if depth >= 4000.0:
                b_slip, s_slip = 0.30, 0.30
            else:
                lack = max(0.0, (4000.0 - depth) / 4000.0)
                b_slip = 0.30 + 0.70 * (lack ** 1.3)   # 极冷门票买滑最高达 +1.00%
                s_slip = 0.30 + 0.35 * (lack ** 1.3)   # 卖滑最高达 -0.65%
            eg2, ret2, mtm2 = sim_exit_plan_b_fast(st, cd["buy_lidx"], t, cd["o1"] * (1.0 + b_slip / 100.0), sell_slip=s_slip)
            cd["eg2"] = min(n_days - 1, eg2)
            cd["ret2"] = ret2
            cd["mtm2"] = mtm2


def run_grid_account(
    all_dates: list,
    cands_by_day: dict,
    p1_min: tuple[float, float],
    p2_min: tuple[float, float],
    p3_min: tuple[float, float],
    impact_model: bool = False,
    slots: int = 2,
    tr_end_idx: int = 727,
):
    n_days = len(all_dates)
    init_cap = 100000.0
    cash = init_cap
    active = []
    rets = []
    tr_rets, oos_rets = [], []
    eq = np.full(n_days, init_cap, dtype=np.float64)

    p1_a20, p1_a0 = p1_min
    p2_a20, p2_a0 = p2_min
    p3_a20, p3_a0 = p3_min
    ek = "eg2" if impact_model else "eg1"
    rk = "ret2" if impact_model else "ret1"
    mk = "mtm2" if impact_model else "mtm1"

    for t in range(n_days):
        if active:
            still = []
            for pos in active:
                if t >= pos[2]:
                    cash += pos[1] * (1.0 + pos[3] / 100.0)
                else:
                    still.append(pos)
            active = still

        free = slots - len(active)
        if free > 0 and t in cands_by_day:
            held = {pos[0] for pos in active}
            p0 = []
            for cd in cands_by_day[t]:
                if cd["code"] in held:
                    continue
                a20, a0 = cd["a20"], cd["a0"]
                h1 = cd["ok_p1"] and (a20 >= p1_a20) and (a0 >= p1_a0)
                h2 = cd["ok_p2"] and (a20 >= p2_a20) and (a0 >= p2_a0)
                h3 = cd["ok_p3"] and (a20 >= p3_a20) and (a0 >= p3_a0)
                if not (h1 or h2 or h3):
                    continue
                if h1 and cd["ok_p1p2"]:
                    prio = 0
                elif h2:
                    prio = 1
                elif h3:
                    prio = 2
                else:
                    prio = 3
                rank = cd["r0"] + (20.0 if cd["is_ice_break"] else 0.0)
                p0.append((prio, -rank, cd))

            if p0:
                p0.sort(key=lambda x: (x[0], x[1]))
                for _, _, cd in p0:
                    if free <= 0:
                        break
                    alloc = cash / free
                    if alloc <= 100.0:
                        break
                    eg = cd[ek]
                    ret = cd[rk]
                    cash -= alloc
                    free -= 1
                    held.add(cd["code"])
                    # (code, alloc, free_at, ret, bg, eg, mtm)
                    active.append((cd["code"], alloc, eg + 1, ret, t, eg, cd[mk]))
                    rets.append(ret)
                    if t <= tr_end_idx:
                        tr_rets.append(ret)
                    else:
                        oos_rets.append(ret)

        pv = 0.0
        for pos in active:
            if t >= pos[5]:
                pv += pos[1] * (1.0 + pos[3] / 100.0)
            else:
                off = t - pos[4]
                mtm = pos[6]
                r = mtm.get(off)
                if r is None:
                    ks = [k for k in mtm if k <= off]
                    r = mtm[max(ks)] if ks else 1.0
                pv += pos[1] * r
        eq[t] = cash + pv

    peaks = np.maximum.accumulate(eq)
    max_dd = float(((eq / np.maximum(peaks, 1.0) - 1.0) * 100.0).min())
    tot_ret = (eq[-1] / init_cap - 1.0) * 100.0
    tr_eq_end = eq[tr_end_idx]
    tr_ret = (tr_eq_end / init_cap - 1.0) * 100.0
    oos_ret = (eq[-1] / max(tr_eq_end, 1.0) - 1.0) * 100.0

    def _pf_wr(arr_l):
        if not arr_l:
            return 0.0, 0.0
        a = np.asarray(arr_l, dtype=np.float64)
        w = a[a > 0]
        ls = a[a <= 0]
        wr = len(w) / len(a) * 100.0
        pf = float(w.sum() / abs(ls.sum())) if (len(ls) and ls.sum() < 0) else (9.99 if len(w) else 0.0)
        return round(wr, 1), round(pf, 2)

    wr, pf = _pf_wr(rets)
    _, tr_pf = _pf_wr(tr_rets)
    oos_wr, oos_pf = _pf_wr(oos_rets)

    # 逐年正收益年数
    pos_yrs = 0
    yr_rets = {}
    prev_e = init_cap
    for yr in ("2021", "2022", "2023", "2024", "2025", "2026"):
        idxs = [i for i, d in enumerate(all_dates) if d.startswith(yr)]
        if not idxs:
            continue
        end_e = eq[idxs[-1]]
        ry = (end_e / prev_e - 1.0) * 100.0
        yr_rets[yr] = round(ry, 1)
        if ry > 0:
            pos_yrs += 1
        prev_e = end_e

    return {
        "n": len(rets),
        "wr": wr,
        "pf": pf,
        "ret": round(tot_ret, 1),
        "max_dd": round(max_dd, 1),
        "tr_ret": round(tr_ret, 1),
        "tr_pf": tr_pf,
        "oos_n": len(oos_rets),
        "oos_wr": oos_wr,
        "oos_pf": oos_pf,
        "oos_ret": round(oos_ret, 1),
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "pos_yrs_n": pos_yrs,
        "yr_rets": yr_rets,
    }


def analyze_liquidity_buckets(cands_by_day: dict):
    """零主观分桶：直接看不同 20日均额区间 & T0当日额区间的真实单笔胜率/均盈/PF（含冲击滑点 M2）"""
    buckets_a20 = [
        ("B1_极微冷门(<1500万)", 0.0, 1500.0),
        ("B2_微冷门(1500~2500万)", 1500.0, 2500.0),
        ("B3_小盘缩量(2500~3500万)", 2500.0, 3500.0),
        ("B4_次活跃小票(3500~5000万)", 3500.0, 5000.0),
        ("B5_现役达标区(5000~10000万)", 5000.0, 10000.0),
        ("B6_中高流动性(>=10000万)", 10000.0, 1e12),
    ]
    rows = []
    for bname, lo, hi in buckets_a20:
        for lname, ok_key in (("三线合计", None), ("仅P1首板", "ok_p1"), ("仅P2跳空", "ok_p2"), ("仅P3起势", "ok_p3")):
            r1_list, r2_list = [], []
            for clist in cands_by_day.values():
                for cd in clist:
                    if ok_key and (not cd[ok_key]):
                        continue
                    if lo <= cd["a20"] < hi:
                        r1_list.append(cd["ret1"])
                        r2_list.append(cd["ret2"])
            if not r1_list:
                continue
            a1 = np.asarray(r1_list, dtype=float)
            a2 = np.asarray(r2_list, dtype=float)
            w1, l1 = a1[a1 > 0], a1[a1 <= 0]
            w2, l2 = a2[a2 > 0], a2[a2 <= 0]
            pf1 = float(w1.sum() / abs(l1.sum())) if (len(l1) and l1.sum() < 0) else 9.99
            pf2 = float(w2.sum() / abs(l2.sum())) if (len(l2) and l2.sum() < 0) else 9.99
            rows.append({
                "20日均额分桶": bname,
                "战线": lname,
                "样本数": len(a1),
                "标准滑_胜%": round(len(w1) / len(a1) * 100.0, 1),
                "标准滑_均盈%": round(float(a1.mean()), 2),
                "标准滑_PF": round(pf1, 2),
                "冲击滑_胜%": round(len(w2) / len(a2) * 100.0, 1),
                "冲击滑_均盈%": round(float(a2.mean()), 2),
                "冲击滑_PF": round(pf2, 2),
            })
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault-dir", default="market_data_vault")
    ap.add_argument("--out-report", default="docs/quick_lab_6y_report.txt")
    ap.add_argument("--start-year", type=int, default=2021)
    ap.add_argument("--skip-push", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    all_dates, stock_arrays, cands_by_day, raw_counts = load_vault_unbiased_candidates(Path(args.vault_dir), args.start_year)
    tr_end_idx = max(i for i, d in enumerate(all_dates) if d <= "2023-12-31")

    t_pre = time.time()
    precompute_trade_outcomes(len(all_dates), stock_arrays, cands_by_day)
    print(f"⚡ 候选单笔结局双滑点预计算完毕: {time.time() - t_pre:.2f}s", flush=True)

    # 1) 分桶客观解剖（不做任何阈值假设）
    df_buckets = analyze_liquidity_buckets(cands_by_day)

    # 2) Part 1：全三线统一 11 × 8 = 88 组 × 2 种滑点模型 = 176 组完整无偏穷举
    uni_rows = []
    uni_map_m1, uni_map_m2 = {}, {}
    for a20 in AVG20_GRID_WAN:
        for a0 in AMT0_GRID_WAN:
            r_m1 = run_grid_account(all_dates, cands_by_day, (a20, a0), (a20, a0), (a20, a0), impact_model=False, tr_end_idx=tr_end_idx)
            r_m2 = run_grid_account(all_dates, cands_by_day, (a20, a0), (a20, a0), (a20, a0), impact_model=True, tr_end_idx=tr_end_idx)
            uni_map_m1[(a20, a0)] = r_m1
            uni_map_m2[(a20, a0)] = r_m2
            uni_rows.append({
                "avg20万": a20, "amtT0万": a0,
                "笔数": r_m2["n"],
                "M2冲击_胜%": r_m2["wr"], "M2_PF": r_m2["pf"], "M2_6年%": r_m2["ret"], "M2_DD%": r_m2["max_dd"],
                "训练21-23%": r_m2["tr_ret"], "训练PF": r_m2["tr_pf"],
                "盲测24-26%": r_m2["oos_ret"], "盲测PF": r_m2["oos_pf"],
                "正年": r_m2["pos_yrs"],
                "M1标准_6年%": r_m1["ret"], "M1_PF": r_m1["pf"],
            })

    base_m2 = uni_map_m2[(5000, 4000)]
    base_m1 = uni_map_m1[(5000, 4000)]

    # 严格 Walk-Forward 选优：仅用【2021~2023 训练期】的 (训练复利 + 训练PF + 回撤控制) 选出训练期 Top 10，再在后 3 年盲测检验！
    for row in uni_rows:
        # 邻域高原均值（防单点尖峰过拟合）
        i20 = AVG20_GRID_WAN.index(row["avg20万"])
        i0 = AMT0_GRID_WAN.index(row["amtT0万"])
        nb_rets = []
        for d20 in (-1, 0, 1):
            for d0 in (-1, 0, 1):
                if 0 <= i20 + d20 < len(AVG20_GRID_WAN) and 0 <= i0 + d0 < len(AMT0_GRID_WAN):
                    nb_rets.append(uni_map_m2[(AVG20_GRID_WAN[i20 + d20], AMT0_GRID_WAN[i0 + d0])]["ret"])
        row["高原邻域均%"] = round(float(np.mean(nb_rets)), 1)

    df_uni = pd.DataFrame(uni_rows)
    # 按训练期无偏打分排序（完全偷看不到 2024~2026 盲测数据！）
    df_train_top = df_uni[df_uni["训练PF"] >= 1.50].copy()
    if df_train_top.empty:
        df_train_top = df_uni.copy()
    df_train_top["_tr_score"] = df_train_top["训练21-23%"] + df_train_top["训练PF"] * 25.0
    df_train_top = df_train_top.sort_values("_tr_score", ascending=False).drop(columns=["_tr_score"]).head(15)

    # 按全周期真实冲击滑点 M2 综合排名 Top 15
    _m2_sub = df_uni[(df_uni["M2_DD%"] >= -20.0) & (df_uni["盲测PF"] >= 1.35)]
    df_m2_top = (_m2_sub if not _m2_sub.empty else df_uni).sort_values(
        ["高原邻域均%", "M2_6年%"], ascending=False
    ).head(15)

    # 生成 11 × 8 完整 88 格二维矩阵（M2 真实冲击滑点 6年复利% / 盲测PF），一眼看清整片参数地形！
    mat_ret_rows = []
    for a20 in AVG20_GRID_WAN:
        r_dict = {"avg20\\amtT0": f"{a20:>4}万"}
        for a0 in AMT0_GRID_WAN:
            rm = uni_map_m2[(a20, a0)]
            r_dict[f"{a0}万"] = f"{rm['ret']:+.0f}%({rm['pf']:.2f})"
        mat_ret_rows.append(r_dict)
    df_matrix_88 = pd.DataFrame(mat_ret_rows)

    # 3) Part 2：分战线独立解耦穷举（P1 / P2 / P3 各自锁其余两线为现役 5000/4000，单独跑 88 组）
    line_opt_rows = []
    best_per_line = {}
    for lname, lidx in (("P1首板", 1), ("P2跳空", 2), ("P3起势", 3)):
        l_list = []
        for a20 in AVG20_GRID_WAN:
            for a0 in AMT0_GRID_WAN:
                p1_m = (a20, a0) if lidx == 1 else (5000, 4000)
                p2_m = (a20, a0) if lidx == 2 else (5000, 4000)
                p3_m = (a20, a0) if lidx == 3 else (5000, 4000)
                rm = run_grid_account(all_dates, cands_by_day, p1_m, p2_m, p3_m, impact_model=True, tr_end_idx=tr_end_idx)
                l_list.append((a20, a0, rm))
        # 按训练期无偏选最优 & 按全期M2选最优对照
        tr_best = max(l_list, key=lambda x: (x[2]["tr_ret"] + x[2]["tr_pf"] * 20.0) if x[2]["max_dd"] >= -20.0 else -999)
        m2_best = max(l_list, key=lambda x: x[2]["ret"] if (x[2]["max_dd"] >= -18.5 and x[2]["pos_yrs_n"] >= 6) else -999)
        zero_gate = next(x for x in l_list if x[0] == 0 and x[1] == 0)
        cur_gate = next(x for x in l_list if x[0] == 5000 and x[1] == 4000)
        best_per_line[lidx] = (tr_best[0], tr_best[1])
        for tag, item in (
            (f"{lname}_完全不设限(0/0)", zero_gate),
            (f"{lname}_现役基准(5000/4000)", cur_gate),
            (f"{lname}_训练期无偏最优({tr_best[0]}/{tr_best[1]})", tr_best),
            (f"{lname}_全期稳健最优({m2_best[0]}/{m2_best[1]})", m2_best),
        ):
            rm = item[2]
            line_opt_rows.append({
                "分线实验": tag, "avg20万": item[0], "amtT0万": item[1],
                "笔数": rm["n"], "胜率%": rm["wr"], "M2_PF": rm["pf"],
                "M2_6年%": rm["ret"], "MaxDD%": rm["max_dd"],
                "训练21-23%": rm["tr_ret"], "盲测24-26%": rm["oos_ret"],
                "盲测PF": rm["oos_pf"], "正年": rm["pos_yrs"],
            })

    # 测试三线各自采用【训练期无偏最优门槛】合体的样本外盲测表现
    decoupled_m2 = run_grid_account(
        all_dates, cands_by_day,
        best_per_line[1], best_per_line[2], best_per_line[3],
        impact_model=True, tr_end_idx=tr_end_idx,
    )
    line_opt_rows.append({
        "分线实验": f"★三线解耦训练最优合体(P1:{best_per_line[1][0]}/{best_per_line[1][1]} P2:{best_per_line[2][0]}/{best_per_line[2][1]} P3:{best_per_line[3][0]}/{best_per_line[3][1]})",
        "avg20万": -1, "amtT0万": -1,
        "笔数": decoupled_m2["n"], "胜率%": decoupled_m2["wr"], "M2_PF": decoupled_m2["pf"],
        "M2_6年%": decoupled_m2["ret"], "MaxDD%": decoupled_m2["max_dd"],
        "训练21-23%": decoupled_m2["tr_ret"], "盲测24-26%": decoupled_m2["oos_ret"],
        "盲测PF": decoupled_m2["oos_pf"], "正年": decoupled_m2["pos_yrs"],
    })
    df_line_opt = pd.DataFrame(line_opt_rows)

    elapsed = time.time() - t0
    zero_m2 = uni_map_m2[(0, 0)]
    best_tr_row = df_train_top.iloc[0]
    best_m2_row = df_m2_top.iloc[0]

    wx_lines = [
        "### 🔬 流动性门槛 440组无偏全穷举 + 样本外盲测出炉",
        f"> 零人为设限(从 0万 穷举至 8000万) | 含小票冲击滑点压测 M2 | {len(stock_arrays)}只主板 / {len(all_dates)}日 | 耗时 **{elapsed:.1f}s**",
        "",
        f"- **📌 现役基准 (5000/4000万)**：`{base_m2['n']}笔` ｜ 胜 `{base_m2['wr']}%` ｜ PF `{base_m2['pf']}` ｜ **6年 `{base_m2['ret']:+.1f}%`** (M1 `{base_m1['ret']:+.1f}%`) ｜ DD `{base_m2['max_dd']}%` ｜ 盲测 `{base_m2['oos_ret']:+.1f}%`",
        f"- **⚪ 完全不设限 (0/0万)**：`{zero_m2['n']}笔` ｜ 胜 `{zero_m2['wr']}%` ｜ PF `{zero_m2['pf']}` ｜ **6年 `{zero_m2['ret']:+.1f}%`** ｜ DD `{zero_m2['max_dd']}%` ｜ 盲测 `{zero_m2['oos_ret']:+.1f}%`",
        f"- **🧭 训练期无偏选出第1名 (`{int(best_tr_row['avg20万'])}/{int(best_tr_row['amtT0万'])}万`)**：`{int(best_tr_row['笔数'])}笔` ｜ PF `{best_tr_row['M2_PF']}` ｜ **6年 `{best_tr_row['M2_6年%']:+.1f}%`** ｜ 高原均 `{best_tr_row['高原邻域均%']:+.1f}%` ｜ DD `{best_tr_row['M2_DD%']}%` ｜ 盲测 `{best_tr_row['盲测24-26%']:+.1f}%`(PF `{best_tr_row['盲测PF']}`)",
        f"- **👑 高原稳健总冠军 (`{int(best_m2_row['avg20万'])}/{int(best_m2_row['amtT0万'])}万`)**：`{int(best_m2_row['笔数'])}笔` ｜ PF `{best_m2_row['M2_PF']}` ｜ **6年 `{best_m2_row['M2_6年%']:+.1f}%`** ｜ 高原均 `{best_m2_row['高原邻域均%']:+.1f}%` ｜ DD `{best_m2_row['M2_DD%']}%` ｜ 盲测 `{best_m2_row['盲测24-26%']:+.1f}%`",
        f"- **⚔️ 三线解耦无偏合体**：`{decoupled_m2['n']}笔` ｜ PF `{decoupled_m2['pf']}` ｜ **6年 `{decoupled_m2['ret']:+.1f}%`** ｜ DD `{decoupled_m2['max_dd']}%` ｜ 盲测 `{decoupled_m2['oos_ret']:+.1f}%`",
        "",
        "> 👉 完整 88 格二维地形表、分桶真实盈亏与分线解耦表已由 V4.3 快通道 1 分钟直拉入云盘，回 Gemini 发 **「看报告」** 立即查验！",
    ]
    wx_status = "跳过推送" if args.skip_push else send_pushplus(
        f"🔬 流动性440组无偏穷举：现役{base_m2['ret']:+.0f}% vs 最优高原{best_m2_row['M2_6年%']:+.0f}%",
        "\n".join(wx_lines),
    )

    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 220)
    report_lines = [
        "==========================================================================================",
        "🔬 D-WatchList 6年全主板「零人为框框 · 流动性双门槛 440组全网格无偏穷举 + 样本外盲测」终审战报",
        "==========================================================================================",
        f"生成时间(北京) : {bj_now_str()} | 总耗时 {elapsed:.1f}s (共跑 441 组完整6年锁槽账户仿真)",
        f"数据区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {len(stock_arrays)}只主板",
        f"入带信号源统计 : {raw_counts}",
        "双重滑点压测   : M1=标准严苛双边±0.30%+0.20%费 | M2=真实小票冲击滑点(成交深度<4000万按比例追加最高+0.70%买滑/-0.35%卖滑)",
        f"微信推送回执   : {wx_status}",
        "",
        "【一、零预设客观分桶：不同 20日均额区间的单笔真实期望（看清小成交额票到底是真金还是毒药）】",
        df_buckets.to_string(index=False),
        "",
        "【二、88 格全参数二维地形图（行=20日均额门槛，列=T0当日额门槛；单元格=M2冲击滑点下 6年复利%(PF)）】",
        df_matrix_88.to_string(index=False),
        "",
        "【三、严格防过拟合 Walk-Forward：仅按 2021~2023 训练期选出的 Top 15 在 2024~2026 样本外盲测表现】",
        df_train_top.to_string(index=False),
        "",
        "【四、参数高原稳健 Top 15（按邻域9宫格高原均复利排序，拒绝孤立尖峰）】",
        df_m2_top.to_string(index=False),
        "",
        "【五、现役基准 (5000/4000) vs 完全不设限 (0/0) vs 分战线(P1/P2/P3)独立解耦穷举对照】",
        df_line_opt.to_string(index=False),
    ]

    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print("\n".join(report_lines), flush=True)


if __name__ == "__main__":
    main()
