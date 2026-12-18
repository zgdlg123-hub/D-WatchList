#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList 6年全主板【A股真实实盘交易】零未来函数全量穷举回测引擎 (lab_real_trade_exhaustive_6y.py)
========================================================================================================
严格对齐实盘硬约束与防过拟合双段盲测门禁：
1. 数据底座：GitHub Release market-data-6y-vault 6年全主板 Parquet（2021-01-04 ~ 2026-12-18，剔除ST及历史戴帽日）。
2. 真实交易硬约束：
   - 严格 2 仓(50%/仓) vs 3 仓(33.3%/仓) 对照，100% 现金守恒、满仓自动跳过新信号、卖出次晨 09:25 腾槽(free_at=exit+1)；
   - 双边 ±0.30% 滑点 + 0.20% 佣金印花税；一字涨停严禁买入，一字跌停强制顺延至开板日成交；
   - 严格执行 SW3 动态止盈止损尺，统计单笔大面(<=-5%)占比、最大连亏次数与逐日收盘盯市 MaxDD。
3. 四维交叉全穷举（4大盘 × 3买法 × 4提纯 × 2仓位 = 96组）：
   - 大盘风控：M0(零限制) / M1(仅避高潮第3天) / M5(弱市掐尖半仓) / M6(现役E3一刀切)
   - 买点模式：E0(09:25现役开盘买带) / E1(盘中回踩-1.8%挂单确认) / E2(盘中绿开翻红+0.5%转强确认)
   - 流动性/提纯：G00(基准) / G23(P3解振幅与剔[攻]) / G24(分线高流提纯) / G23+G24(双组合)
   - 仓位槽数：2仓 vs 3仓
4. 防过拟合门禁：IS(2021-2023)>0 & OOS(2024-2026)>0 & OOS PF>=1.35 & 正收益年份>=5/6 & MaxDD>=-22%。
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

MAINBOARD_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")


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
            except Exception as exc:
                last_msg = str(exc)
            if att < 2:
                time.sleep(30)
    return f"送达 {ok_cnt}/{len(tokens)} 个微信通道 ({last_msg})"


def sim_exit_sw3_strict(
    st_tuple,
    buy_lidx: int,
    buy_gidx: int,
    entry_px: float,
    sell_slip: float = 0.30,
    friction: float = 0.20,
):
    """
    严格 SW3 动态止盈止损尺（零未来函数）：
    - 买入已含 +0.30% 滑点，卖出扣 -0.30% 滑点 + 0.20% 佣金印花税；
    - 遇一字跌停强制顺延至首个开板日成交（最长顺延至 20 交易日）；
    - 完整记录每日收盘盯市净值倍数 mtm。
    """
    o, h, l, c, ma5, is_zt, is_dt = st_tuple
    n = len(c)
    rem, gross, half_sold = 1.0, 0.0, False
    be_px = entry_px * 1.003
    auc_px = entry_px * 1.070
    sp_px = entry_px * 1.035
    nk_px = entry_px * 0.935
    st_px = entry_px * 0.970
    sm = max(0.92, 1.0 - sell_slip / 100.0)

    mtm = {0: float(c[buy_lidx]) / entry_px}
    exit_local = buy_lidx

    for step in range(1, 21):
        idx = buy_lidx + step
        if idx >= n:
            gross += rem * (float(c[n - 1]) * sm / entry_px - 1.0)
            rem, exit_local = 0.0, n - 1
            break
        exit_local = idx
        oi, hi, li, ci = float(o[idx]), float(h[idx]), float(l[idx]), float(c[idx])
        m5 = float(ma5[idx]) if not np.isnan(ma5[idx]) else 0.0
        zt_now, dt_now = bool(is_zt[idx]), bool(is_dt[idx])

        # 一字跌停无法卖出，强制顺延至开板日
        if dt_now and abs(hi - li) <= max(0.01, ci * 0.001):
            mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)
            continue

        if not half_sold:
            if oi <= nk_px:
                gross += rem * (oi * sm / entry_px - 1.0)
                rem = 0.0
                break
            if (oi <= entry_px * 0.970) and (li <= oi * 0.995):
                gross += rem * (oi * 0.995 * sm / entry_px - 1.0)
                rem = 0.0
                break
            if li <= nk_px and oi < sp_px:
                gross += rem * (nk_px * sm / entry_px - 1.0)
                rem = 0.0
                break
            if hi >= auc_px:
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0)
                rem = 0.0
                break
            if hi >= sp_px:
                gross += 0.5 * (max(oi, sp_px) * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True

            if not half_sold:
                if (not zt_now) and (ci <= st_px or step >= 3):
                    gross += rem * (ci * sm / entry_px - 1.0)
                    rem = 0.0
                    break
            else:
                if (not zt_now) and (step >= 3 or ci <= be_px or (m5 > 0 and ci < m5)):
                    gross += rem * (ci * sm / entry_px - 1.0)
                    rem = 0.0
                    break
        else:
            if oi <= be_px:
                gross += rem * (oi * sm / entry_px - 1.0)
                rem = 0.0
                break
            if li <= be_px:
                gross += rem * (be_px * sm / entry_px - 1.0)
                rem = 0.0
                break
            if hi >= auc_px:
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0)
                rem = 0.0
                break
            if (not zt_now) and (step >= 3 or (m5 > 0 and ci < m5)):
                gross += rem * (ci * sm / entry_px - 1.0)
                rem = 0.0
                break

        mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)

    if rem > 0.0:
        gross += rem * (float(c[exit_local]) * sm / entry_px - 1.0)
    return buy_gidx + (exit_local - buy_lidx), gross * 100.0 - friction, mtm


def load_vault_and_precompute(vault_dir: Path, start_year: int = 2021):
    """直读本地 6 年全主板 Parquet 库，剔除 ST 及历史戴帽日，预计算三类零未来函数买点的 SW3 退出轨迹。"""
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    k_files = [f for f in k_files if not f.name.startswith("kline_5m_") and int(f.stem.replace("kline_", "")[:4]) >= start_year - 1]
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
    kdf = kdf[kdf["code"].str.len() == 6]
    kdf = kdf[kdf["code"].str.startswith(MAINBOARD_PREFIXES)]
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

    all_dates = sorted(d for d in merged["date"].unique().tolist() if d >= f"{start_year}-01-01")
    n_days = len(all_dates)
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    wd_by_idx = np.array([datetime.strptime(d, "%Y-%m-%d").isoweekday() for d in all_dates], dtype=np.int16)

    # 构建逐日大盘情绪向量（完全因果，T日收盘已知，指导T+1买入）
    day_climax3 = np.zeros(n_days, dtype=bool)
    day_ice_break = np.zeros(n_days, dtype=bool)
    day_retreat35 = np.zeros(n_days, dtype=bool)
    day_crash30 = np.zeros(n_days, dtype=bool)
    day_ice_raw = np.zeros(n_days, dtype=bool)

    bp = vault_dir / "market_breadth_6y.parquet"
    if bp.exists():
        bdf = pd.read_parquet(bp).sort_values("date").reset_index(drop=True)
        b_dates = bdf["date"].astype(str).str.slice(0, 10).tolist()
        dt_arr = bdf["dt_cnt"].fillna(0).to_numpy(dtype=int) if "dt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        zt_arr = bdf["zt_cnt"].fillna(0).to_numpy(dtype=int) if "zt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        up_arr = bdf["up_ratio"].fillna(50.0).to_numpy(dtype=float) if "up_ratio" in bdf.columns else np.full(len(bdf), 50.0)
        ice_arr = bdf["is_ice_point"].fillna(False).to_numpy(dtype=bool) if "is_ice_point" in bdf.columns else ((dt_arr >= 25) | (up_arr <= 30.0))
        for i, d_s in enumerate(b_dates):
            gi = date_to_idx.get(d_s)
            if gi is None:
                continue
            is_hot = lambda j: (j >= 0) and (up_arr[j] >= 58.0 or zt_arr[j] >= 60)
            day_climax3[gi] = bool(i >= 2 and is_hot(i) and is_hot(i - 1) and is_hot(i - 2))
            had_ice = any((i - lag >= 0) and (ice_arr[i - lag] or dt_arr[i - lag] >= 20 or up_arr[i - lag] <= 32.0) for lag in (1, 2, 3))
            day_ice_break[gi] = bool(had_ice and (up_arr[i] >= 45.0) and (dt_arr[i] < 15))
            day_retreat35[gi] = bool(dt_arr[i] >= 15 or up_arr[i] < 35.0)
            day_crash30[gi] = bool(dt_arr[i] >= 30)
            day_ice_raw[gi] = bool(ice_arr[i] or dt_arr[i] >= 25 or up_arr[i] <= 30.0)

    stock_cnt = 0
    wide_cands = []

    for code, g in merged.groupby("code", sort=False):
        dates = g["date"].to_numpy()
        n = len(dates)
        if n < 65:
            continue
        stock_cnt += 1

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
        ma120 = g["ma120"].fillna(0.0).to_numpy(dtype=np.float64)
        ma250 = g["ma250"].fillna(0.0).to_numpy(dtype=np.float64)
        bbi = g["bbi"].to_numpy(dtype=np.float64)

        pos250 = g["pos_250"].fillna(50.0).to_numpy(dtype=np.float64)
        gain60 = g["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
        amp20 = g["amp20"].fillna(0.0).to_numpy(dtype=np.float64)
        vr5 = g["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
        turn = g["turn_pct"].fillna(0.0).to_numpy(dtype=np.float64)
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

        st_ref = (o, h, l, c, ma5, is_zt, is_dt)

        amt_wan = amt / 10000.0
        avg_amt20_wan = pd.Series(amt_wan).rolling(20, min_periods=20).mean().fillna(0.0).to_numpy(dtype=np.float64)

        prev_c = np.zeros(n, dtype=np.float64)
        prev_c[1:] = c[:-1]
        prev_h = np.zeros(n, dtype=np.float64)
        prev_h[1:] = h[:-1]
        pct = np.where(prev_c > 1e-6, (c - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        prev_pct = np.zeros(n, dtype=np.float64)
        prev_pct[1:] = pct[:-1]
        open_pct_t0 = np.where(prev_c > 1e-6, (o - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        gap_vs_prev_h = np.where(prev_h > 1e-6, (o / np.maximum(prev_h, 1e-6) - 1.0) * 100.0, -99.0)

        amp_diff = np.maximum(h - l, 0.001)
        hold_rate = (c - l) / amp_diff
        upper_shd = (h - np.maximum(o, c)) / amp_diff
        raw_vwap = np.where((vol > 0) & (amt > 0), amt / np.maximum(vol * 100.0, 1e-6), -1.0)
        vwap = np.where((raw_vwap >= l * 0.99) & (raw_vwap <= h * 1.01), raw_vwap, (h + l + o + c) * 0.25)

        pos_flow = np.where(h > l, ((c - l) - (h - c)) / amp_diff, np.where(c >= prev_c, 1.0, -1.0))
        vwap_flow = np.where(h > l, np.clip((c - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(c >= prev_c, 1.0, -1.0))
        net_flow = pos_flow * 0.6 + vwap_flow * 0.4

        zt_like = is_zt | ((pct >= 9.5) & (np.abs(c - h) <= np.maximum(0.02, c * 0.002)))
        zt_cnt3 = pd.Series(zt_like.astype(np.int16)).rolling(3, min_periods=1).sum().to_numpy(dtype=np.int16)
        zt_prev90 = pd.Series(is_zt.astype(np.int16)).shift(1).rolling(90, min_periods=1).sum().fillna(0).to_numpy(dtype=np.int16)

        ref_h60 = pd.Series(h).shift(1).rolling(60, min_periods=20).max().fillna(999999.0).to_numpy(dtype=np.float64)
        ref_h20 = pd.Series(h).shift(1).rolling(20, min_periods=10).max().fillna(999999.0).to_numpy(dtype=np.float64)
        ref_hhv_c5 = pd.Series(c).shift(1).rolling(5, min_periods=3).max().fillna(999999.0).to_numpy(dtype=np.float64)
        new_hi60 = c > ref_h60

        prev_c_raw = np.zeros(n, dtype=np.float64)
        prev_c_raw[1:] = c_raw[:-1]
        zt_px_raw = np.floor(prev_c_raw * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
        touch_fail = (prev_c_raw > 0) & (h_raw >= zt_px_raw - 1e-4) & (c_raw < zt_px_raw - 1e-4)
        prev_bbi = np.zeros(n, dtype=np.float64)
        prev_bbi[1:] = bbi[:-1]
        brk = (prev_c >= prev_bbi) & (c < bbi) & (c < o) & ((pct <= -2.0) | ((c < bbi * 0.982) & (vr5 >= 1.35)))
        nuke = (prev_c >= prev_bbi) & (open_pct_t0 <= -2.5) & (c < vwap) & (c < prev_c * 0.985)
        ho_brk = (~is_zt) & (~touch_fail) & (open_pct_t0 >= 4.0) & (c < o) & (c < vwap)
        div1 = (~is_zt) & (turn >= 20.0) & ((c < o) | (upper_shd >= 0.38) | (pct < 3.0))
        div2 = (~is_zt) & (
            (((h - l) / np.maximum(prev_c, 0.001) * 100.0 >= 4.5) & (upper_shd >= 0.48) & (c < vwap) & (vr5 >= 1.5))
            | ((c < o) & (pct <= -2.5) & (vr5 >= 1.4) & (c < vwap))
        )
        bad_g = brk | nuke | touch_fail | ho_brk | div1 | div2

        has_gong = (~is_zt) & (c > o) & (pct >= 4.5) & (upper_shd < 0.22) & (hold_rate >= 0.72) & (c > ref_hhv_c5) & (c > ma5) & (ma5 >= ma10) & (ma10 >= ma20)
        has_tu = (~is_zt) & (c > o) & (pct >= 2.5) & (pct <= 6.8) & (upper_shd < 0.25) & (c > ref_h20) & (gain60 <= 32.0)
        m120_prev5 = np.concatenate((ma120[:5], ma120[:-5])) if n > 5 else ma120.copy()
        m250_prev5 = np.concatenate((ma250[:5], ma250[:-5])) if n > 5 else ma250.copy()
        big_press = (
            ((ma120 > c) & (ma120 < m120_prev5) & ((ma120 - c) / np.maximum(c, 0.01) < 0.05))
            | ((ma250 > c) & (ma250 < m250_prev5) & ((ma250 - c) / np.maximum(c, 0.01) < 0.05))
        )

        not_ow = np.abs(h - l) > np.maximum(0.01, c * 0.001)
        prev_zt = np.zeros(n, dtype=bool)
        prev_zt[1:] = zt_like[:-1]
        abv_short = ((~np.isnan(ma5)) & (c >= ma5)) | ((~np.isnan(ma10)) & (c >= ma10))

        phys_base = (~is_st) & (c_raw >= 2.5) & (avg_amt20_wan >= 5000.0) & (amt_wan >= 4000.0) & (~bad_g)

        p1_wide = phys_base & is_zt & not_ow & (~prev_zt) & (prev_pct < 9.5) & (zt_cnt3 <= 1) & (turn >= 2.5) & (turn <= 11.0)
        p2_wide = phys_base & (~is_zt) & (prev_h > 0) & (gap_vs_prev_h >= 0.9) & (l >= prev_h * 0.998) & (c >= o * 0.98) & (turn >= 1.8) & (turn <= 9.0)
        p3_wide = phys_base & (~is_zt) & (c > o) & (c >= vwap) & abv_short & (pct >= 3.5) & (pct <= 9.0) & (turn >= 2.5) & (turn <= 7.0) & (vr5 >= 1.0) & (vr5 <= 2.2)

        any_wide = np.where(p1_wide | p2_wide | p3_wide)[0]
        if len(any_wide) == 0:
            continue

        for k in any_wide:
            if k < 60 or k >= n - 1:
                continue
            if bool(is_st[k]) or bool(is_st[k + 1]):
                continue
            d_sig = str(dates[k])
            gi_sig = date_to_idx.get(d_sig)
            if gi_sig is None:
                continue
            d_buy = str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None or (gi_buy - gi_sig) > 3:
                continue
            o1, h1, l1, c1 = float(o[k + 1]), float(h[k + 1]), float(l[k + 1]), float(c[k + 1])
            ck = float(c[k])
            if o1 <= 0 or c1 <= 0 or ck <= 0:
                continue
            is_ow_up_next = bool(is_zt[k + 1]) and abs(h1 - l1) <= max(0.01, c1 * 0.001)
            is_ow_dn_next = bool(is_dt[k + 1]) and abs(h1 - l1) <= max(0.01, c1 * 0.001)
            if is_ow_up_next or is_ow_dn_next:
                continue
            open_pct_next = (o1 / ck - 1.0) * 100.0

            # 买法 E0: 09:25 现役开盘买带
            e0_ok = (-4.2 <= open_pct_next <= 0.5)
            e0_eg, e0_ret, e0_mtm = 0, 0.0, None
            if e0_ok:
                eg_raw, e0_ret, e0_mtm = sim_exit_sw3_strict(st_ref, k + 1, gi_buy, o1 * 1.003, sell_slip=0.30, friction=0.20)
                e0_eg = min(n_days - 1, eg_raw)

            # 买法 E1: 盘中回踩 -1.8% 挂单确认（严格因果：开盘未崩未过热，且盘中低点触及昨收*0.982）
            dip_target = ck * 0.982
            e1_ok = (-4.2 <= open_pct_next <= 2.0) and (l1 <= dip_target)
            e1_eg, e1_ret, e1_mtm = 0, 0.0, None
            if e1_ok:
                fill_px1 = min(o1, dip_target)
                eg_raw, e1_ret, e1_mtm = sim_exit_sw3_strict(st_ref, k + 1, gi_buy, fill_px1 * 1.003, sell_slip=0.30, friction=0.20)
                e1_eg = min(n_days - 1, eg_raw)

            # 买法 E2: 盘中绿开翻红 +0.5% 右侧确认（严格因果：绿/平开且盘中高点突破昨收*1.005，冲高回落全计入）
            red_target = ck * 1.005
            e2_ok = (-4.0 <= open_pct_next <= 0.2) and (h1 >= red_target)
            e2_eg, e2_ret, e2_mtm = 0, 0.0, None
            if e2_ok:
                fill_px2 = max(o1, red_target)
                eg_raw, e2_ret, e2_mtm = sim_exit_sw3_strict(st_ref, k + 1, gi_buy, fill_px2 * 1.003, sell_slip=0.30, friction=0.20)
                e2_eg = min(n_days - 1, eg_raw)

            wide_cands.append({
                "code": code,
                "gi_sig": gi_sig,
                "gi_buy": gi_buy,
                "wd_buy": int(wd_by_idx[gi_buy]),
                "open_next": float(open_pct_next),
                "e0_ok": e0_ok, "e0_eg": e0_eg, "e0_ret": e0_ret, "e0_mtm": e0_mtm,
                "e1_ok": e1_ok, "e1_eg": e1_eg, "e1_ret": e1_ret, "e1_mtm": e1_mtm,
                "e2_ok": e2_ok, "e2_eg": e2_eg, "e2_ret": e2_ret, "e2_mtm": e2_mtm,
                "a20": float(avg_amt20_wan[k]),
                "a0": float(amt_wan[k]),
                "r0": float(r0[k]),
                "w_p1": bool(p1_wide[k]),
                "w_p2": bool(p2_wide[k]),
                "w_p3": bool(p3_wide[k]),
                "sb_frz": bool((sig_bits[k] & 32) != 0) or bool(day_ice_raw[gi_sig]),
                "pct": float(pct[k]),
                "turn": float(turn[k]),
                "vr5": float(vr5[k]),
                "amp20": float(amp20[k]),
                "gain60": float(gain60[k]),
                "pos250": float(pos250[k]),
                "winner": float(winner[k]),
                "scr": float(scr[k]),
                "ov05": float(ov05[k]),
                "eff_rd": float(eff_rd[k]),
                "lights": int(lights[k]),
                "hold_rate": float(hold_rate[k]),
                "net_flow": float(net_flow[k]),
                "zt90": int(zt_prev90[k]),
                "new_hi60": bool(new_hi60[k]),
                "gap_h": float(gap_vs_prev_h[k]),
                "hold_prev_h_strict": bool(l[k] >= prev_h[k] * 0.999),
                "has_gong": bool(has_gong[k]),
                "has_tu": bool(has_tu[k]),
                "big_press": bool(big_press[k]),
            })

    m = len(wide_cands)
    vec = {
        "m": m,
        "codes": [x["code"] for x in wide_cands],
        "e0_eg": [x["e0_eg"] for x in wide_cands], "e0_ret": [x["e0_ret"] for x in wide_cands], "e0_mtm": [x["e0_mtm"] for x in wide_cands],
        "e1_eg": [x["e1_eg"] for x in wide_cands], "e1_ret": [x["e1_ret"] for x in wide_cands], "e1_mtm": [x["e1_mtm"] for x in wide_cands],
        "e2_eg": [x["e2_eg"] for x in wide_cands], "e2_ret": [x["e2_ret"] for x in wide_cands], "e2_mtm": [x["e2_mtm"] for x in wide_cands],
        "e0_ok": np.array([x["e0_ok"] for x in wide_cands], dtype=bool),
        "e1_ok": np.array([x["e1_ok"] for x in wide_cands], dtype=bool),
        "e2_ok": np.array([x["e2_ok"] for x in wide_cands], dtype=bool),
        "gi_sig": np.array([x["gi_sig"] for x in wide_cands], dtype=np.int32),
        "gi_buy": np.array([x["gi_buy"] for x in wide_cands], dtype=np.int32),
        "wd_buy": np.array([x["wd_buy"] for x in wide_cands], dtype=np.int16),
        "open_next": np.array([x["open_next"] for x in wide_cands], dtype=np.float64),
        "a20": np.array([x["a20"] for x in wide_cands], dtype=np.float64),
        "a0": np.array([x["a0"] for x in wide_cands], dtype=np.float64),
        "r0": np.array([x["r0"] for x in wide_cands], dtype=np.float64),
        "w_p1": np.array([x["w_p1"] for x in wide_cands], dtype=bool),
        "w_p2": np.array([x["w_p2"] for x in wide_cands], dtype=bool),
        "w_p3": np.array([x["w_p3"] for x in wide_cands], dtype=bool),
        "sb_frz": np.array([x["sb_frz"] for x in wide_cands], dtype=bool),
        "pct": np.array([x["pct"] for x in wide_cands], dtype=np.float64),
        "turn": np.array([x["turn"] for x in wide_cands], dtype=np.float64),
        "vr5": np.array([x["vr5"] for x in wide_cands], dtype=np.float64),
        "amp20": np.array([x["amp20"] for x in wide_cands], dtype=np.float64),
        "gain60": np.array([x["gain60"] for x in wide_cands], dtype=np.float64),
        "pos250": np.array([x["pos250"] for x in wide_cands], dtype=np.float64),
        "winner": np.array([x["winner"] for x in wide_cands], dtype=np.float64),
        "scr": np.array([x["scr"] for x in wide_cands], dtype=np.float64),
        "ov05": np.array([x["ov05"] for x in wide_cands], dtype=np.float64),
        "eff_rd": np.array([x["eff_rd"] for x in wide_cands], dtype=np.float64),
        "rd_r": np.round(np.array([x["eff_rd"] for x in wide_cands], dtype=np.float64), 1),
        "lights": np.array([x["lights"] for x in wide_cands], dtype=np.int16),
        "hold_rate": np.array([x["hold_rate"] for x in wide_cands], dtype=np.float64),
        "net_flow": np.array([x["net_flow"] for x in wide_cands], dtype=np.float64),
        "zt90": np.array([x["zt90"] for x in wide_cands], dtype=np.int16),
        "new_hi60": np.array([x["new_hi60"] for x in wide_cands], dtype=bool),
        "gap_h": np.array([x["gap_h"] for x in wide_cands], dtype=np.float64),
        "hold_prev_h_strict": np.array([x["hold_prev_h_strict"] for x in wide_cands], dtype=bool),
        "has_gong": np.array([x["has_gong"] for x in wide_cands], dtype=bool),
        "has_tu": np.array([x["has_tu"] for x in wide_cands], dtype=bool),
        "big_press": np.array([x["big_press"] for x in wide_cands], dtype=bool),
    }

    day_macro = {
        "climax3": day_climax3,
        "ice_break": day_ice_break,
        "retreat35": day_retreat35,
        "crash30": day_crash30,
    }

    print(
        f"✅ 6年真实实盘向量底座就绪: {stock_cnt}只主板 / {n_days}交易日 | 宽候选={m}条 | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return all_dates, stock_cnt, vec, day_macro


def run_real_portfolio_sim(
    all_dates: list,
    vec: dict,
    day_macro: dict,
    macro_code: str,
    entry_code: str,
    g_code: str,
    slots: int,
    tr_end_idx: int,
    return_detail: bool = False,
) -> dict:
    """100% 现金守恒 + 满仓跳过 + 次晨09:25腾槽 + 逐日盯市 MaxDD + 大面率/连亏统计。"""
    n_days = len(all_dates)
    rd = vec["eff_rd"]
    rd_r = vec["rd_r"]

    # 流动性与提纯档位 (G00 / G23 / G24 / G23+G24)
    use_g23 = "G23" in g_code
    use_g24 = "G24" in g_code
    p1_a20, p1_a0 = 5000.0, 4000.0
    p2_a20, p2_a0 = (8000.0, 4000.0) if use_g24 else (5000.0, 4000.0)
    p3_a20, p3_a0 = (8000.0, 4000.0) if use_g24 else (5000.0, 4000.0)

    # 1) P1 首板回踩
    sp1 = np.round((100.0 + rd) / (1.0 + (-2.5 - 1.0) / 200.0) - 100.0, 1)
    ok1 = (
        vec["w_p1"]
        & (vec["a20"] >= p1_a20) & (vec["a0"] >= p1_a0)
        & (vec["gain60"] <= 25.0)
        & (vec["ov05"] <= 15.0)
        & (vec["turn"] >= 3.0) & (vec["turn"] <= 10.0)
        & (rd_r >= 4.0) & (sp1 >= 6.0)
        & ((vec["zt90"] >= 1) | (vec["scr"] <= 16.0) | (vec["net_flow"] > 0.0))
        & ((~vec["new_hi60"]) | ((vec["pos250"] <= 52.0) & (vec["scr"] <= 16.0)))
    )

    # 2) P2 跳空强势
    sp2 = np.round((100.0 + rd) / (1.0 + (-3.5 + 0.0) / 200.0) - 100.0, 1)
    ok2 = (
        vec["w_p2"]
        & (vec["gap_h"] >= 1.0) & vec["hold_prev_h_strict"]
        & (vec["a20"] >= p2_a20) & (vec["a0"] >= p2_a0)
        & (vec["pos250"] <= 50.0)
        & (vec["winner"] <= 70.0)
        & (vec["ov05"] <= 12.0)
        & (vec["turn"] >= 2.0) & (vec["turn"] <= 8.0)
        & (rd_r >= 4.0) & (sp2 >= 6.0)
        & (vec["net_flow"] > -0.25)
        & (vec["hold_rate"] >= 0.60)
        & (~(vec["has_gong"] | vec["has_tu"]))
    )

    # 3) P3 起势主线
    sp3 = np.round((100.0 + rd) / (1.0 + (-3.5 - 1.0) / 200.0) - 100.0, 1)
    ok3 = (
        vec["w_p3"]
        & (vec["a20"] >= p3_a20) & (vec["a0"] >= p3_a0)
        & (vec["pct"] >= 4.2) & (vec["pct"] <= 8.5)
        & (vec["lights"] >= 3) & (vec["lights"] <= 4)
        & (vec["vr5"] >= 1.05) & (vec["vr5"] <= 2.00)
        & (vec["turn"] >= 3.0) & (vec["turn"] <= 6.0)
        & (vec["pos250"] <= 60.0)
        & (vec["gain60"] < 38.0)
        & (rd_r >= 4.0) & (sp3 >= 6.0)
        & (vec["hold_rate"] >= 0.60)
        & (vec["scr"] >= 14.0)
        & (~vec["big_press"])
        & (vec["net_flow"] >= 0.0)
    )
    if not use_g23:
        ok3 = ok3 & (vec["amp20"] >= 4.0) & (~vec["has_gong"])
    if macro_code == "M6":
        ok3 = ok3 & (~vec["sb_frz"])

    # 星期限行（对齐现役：P1避周五、P2避周一）
    u1 = ok1 & (vec["wd_buy"] <= 4)
    u2 = ok2 & (vec["wd_buy"] >= 2)
    u3 = ok3

    any_pool = u1 | u2 | u3
    pool_counts = np.bincount(vec["gi_sig"][any_pool], minlength=n_days)
    eff_days = max(1, n_days - 1)
    non_empty_pct = round(float((pool_counts[:-1] > 0).sum()) / eff_days * 100.0, 1)
    avg_daily_pool = round(float(pool_counts[:-1].sum()) / eff_days, 2)

    # 大盘风控档位 (M0 / M1 / M5 / M6)
    c3 = day_macro["climax3"]
    ib = day_macro["ice_break"]
    r35 = day_macro["retreat35"]
    cr30 = day_macro["crash30"]

    day_pos_scale = np.ones(n_days, dtype=np.float64)
    day_min_r0 = np.zeros(n_days, dtype=np.float64)
    if macro_code == "M0":
        day_allow = np.ones(n_days, dtype=bool)
    elif macro_code == "M1":
        day_allow = ~c3
    elif macro_code == "M5":
        day_allow = ~(c3 | (cr30 & (~ib)))
        weak_mask = r35 & (~ib)
        day_pos_scale[weak_mask] = 0.5
        day_min_r0[weak_mask] = 60.0
    else:  # M6 现役 E3 一刀切
        day_allow = ~(c3 | (r35 & (~ib)))

    gs = vec["gi_sig"]
    macro_ok = day_allow[gs] & (vec["r0"] >= day_min_r0[gs])
    op = vec["open_next"]

    # 买入执行模式 (E0 / E1 / E2)
    if entry_code == "E0":
        ce = vec["e0_ok"] & macro_ok
        e1 = ce & u1 & (op >= -2.5) & (op <= -1.0)
        e2 = ce & u2 & (op >= -3.5) & (op <= 0.0)
        e3 = ce & u3 & (op >= -3.5) & (op <= -1.0)
        eg_l, ret_l, mtm_l = vec["e0_eg"], vec["e0_ret"], vec["e0_mtm"]
    elif entry_code == "E1":
        ce = vec["e1_ok"] & macro_ok
        e1 = ce & u1
        e2 = ce & u2
        e3 = ce & u3
        eg_l, ret_l, mtm_l = vec["e1_eg"], vec["e1_ret"], vec["e1_mtm"]
    else:  # E2 盘中绿开翻红确认
        ce = vec["e2_ok"] & macro_ok
        e1 = ce & u1
        e2 = ce & u2
        e3 = ce & u3
        eg_l, ret_l, mtm_l = vec["e2_eg"], vec["e2_ret"], vec["e2_mtm"]

    hit_idxs = np.flatnonzero(e1 | e2 | e3)
    exec_by_buy = defaultdict(list)
    gi_buy_arr = vec["gi_buy"]
    for idx in hit_idxs:
        exec_by_buy[int(gi_buy_arr[idx])].append(int(idx))

    init_cap = 100000.0
    cash = init_cap
    active = []
    rets, tr_rets, oos_rets = [], [], []
    line_rets = {"P1": [], "P2": [], "P3": []}
    eq = np.full(n_days, init_cap, dtype=np.float64)

    codes_l = vec["codes"]
    r0_arr = vec["r0"]
    gap_h_arr = vec["gap_h"]
    h_strict_arr = vec["hold_prev_h_strict"]
    p250_arr = vec["pos250"]
    ov05_arr = vec["ov05"]

    for t in range(n_days):
        # 1) 卖出次晨 09:25 腾槽资金回笼 (free_at = exit_idx + 1)
        if active:
            still = []
            for pos in active:
                if t >= pos[2]:
                    cash += pos[1] * (1.0 + pos[3] / 100.0)
                else:
                    still.append(pos)
            active = still

        # 2) 满仓自动跳过；有空槽则按优先级 + R0 择优开仓
        free = slots - len(active)
        if free > 0 and t in exec_by_buy:
            d_idxs = exec_by_buy[t]
            held = {pos[0] for pos in active}
            p0 = []
            for ix in d_idxs:
                cd_code = codes_l[ix]
                if cd_code in held:
                    continue
                v1, v2, v3 = bool(e1[ix]), bool(e2[ix]), bool(e3[ix])
                if not (v1 or v2 or v3):
                    continue
                is_dual = v1 and (gap_h_arr[ix] >= 1.0) and bool(h_strict_arr[ix]) and (p250_arr[ix] <= 50.0) and (ov05_arr[ix] <= 12.0)
                prio = 0 if is_dual else (1 if v2 else (2 if v3 else 3))
                line_tag = "P2" if v2 else ("P3" if v3 else "P1")
                gs_i = int(gs[ix])
                rank = float(r0_arr[ix]) + (20.0 if ib[gs_i] else 0.0)
                p0.append((prio, -rank, ix, float(day_pos_scale[gs_i]), line_tag))

            if p0:
                p0.sort(key=lambda x: (x[0], x[1]))
                for _, _, ix, p_scale, line_tag in p0:
                    if free <= 0:
                        break
                    alloc = (cash / free) * p_scale
                    if alloc <= 100.0:
                        break
                    cd_code = codes_l[ix]
                    eg_i, ret_i, mtm_i = eg_l[ix], float(ret_l[ix]), mtm_l[ix]
                    cash -= alloc
                    free -= 1
                    held.add(cd_code)
                    active.append((cd_code, alloc, eg_i + 1, ret_i, t, eg_i, mtm_i, line_tag))
                    rets.append(ret_i)
                    line_rets[line_tag].append(ret_i)
                    if t <= tr_end_idx:
                        tr_rets.append(ret_i)
                    else:
                        oos_rets.append(ret_i)

        # 3) 逐日收盘盯市估值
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
    yrs_span = max(n_days / 242.0, 1.0)
    ann_ret = ((eq[-1] / init_cap) ** (1.0 / yrs_span) - 1.0) * 100.0
    calmar = ann_ret / abs(max_dd) if max_dd < -0.1 else 0.0

    tr_eq = eq[tr_end_idx]
    tr_ret = (tr_eq / init_cap - 1.0) * 100.0
    oos_ret = (eq[-1] / max(tr_eq, 1.0) - 1.0) * 100.0

    def _stats(arr_l):
        if not arr_l:
            return 0.0, 0.0, 0.0, 0.0
        a = np.asarray(arr_l, dtype=np.float64)
        w, ls = a[a > 0], a[a <= 0]
        wr = len(w) / len(a) * 100.0
        pf = float(w.sum() / abs(ls.sum())) if (len(ls) and ls.sum() < 0) else (9.99 if len(w) else 0.0)
        big_loss_pct = float((a <= -5.0).sum()) / len(a) * 100.0
        avg_r = float(a.mean())
        return round(wr, 1), round(pf, 2), round(big_loss_pct, 1), round(avg_r, 2)

    wr, pf, big_loss_pct, avg_ret = _stats(rets)
    _, tr_pf, _, _ = _stats(tr_rets)
    oos_wr, oos_pf, oos_bl, _ = _stats(oos_rets)

    # 最大连亏次数
    max_consec_loss, cur_cl = 0, 0
    for r in rets:
        if r <= 0:
            cur_cl += 1
            if cur_cl > max_consec_loss:
                max_consec_loss = cur_cl
        else:
            cur_cl = 0

    # 逐年收益与正收益年份数
    yr_rets = {}
    pos_yrs = 0
    prev_e = init_cap
    for yr in ("2021", "2022", "2023", "2024", "2025", "2026"):
        idxs = [i for i, d in enumerate(all_dates) if d.startswith(yr)]
        if not idxs:
            continue
        end_e = float(eq[idxs[-1]])
        y_r = round((end_e / prev_e - 1.0) * 100.0, 1)
        yr_rets[yr] = y_r
        if y_r > 0:
            pos_yrs += 1
        prev_e = end_e

    # 防过拟合硬门禁审核
    fail_reasons = []
    if tr_ret <= 0:
        fail_reasons.append("IS<=0")
    if oos_ret <= 0:
        fail_reasons.append("OOS<=0")
    if oos_pf < 1.35:
        fail_reasons.append("OOS_PF<1.35")
    if pos_yrs < 5:
        fail_reasons.append("PosYrs<5/6")
    if max_dd < -22.0:
        fail_reasons.append("MaxDD<-22%")
    gate_pass = len(fail_reasons) == 0

    out = {
        "combo_id": f"{macro_code}_{entry_code}_{g_code}_{slots}S",
        "macro": macro_code,
        "entry": entry_code,
        "g_tier": g_code,
        "slots": slots,
        "daily_pool": avg_daily_pool,
        "non_empty_pct": non_empty_pct,
        "n": len(rets),
        "wr": wr,
        "pf": pf,
        "avg_ret": avg_ret,
        "ret": round(tot_ret, 1),
        "ann_ret": round(ann_ret, 1),
        "max_dd": round(max_dd, 1),
        "calmar": round(calmar, 2),
        "big_loss_pct": big_loss_pct,
        "max_consec_loss": max_consec_loss,
        "tr_ret": round(tr_ret, 1),
        "tr_pf": tr_pf,
        "oos_ret": round(oos_ret, 1),
        "oos_wr": oos_wr,
        "oos_pf": oos_pf,
        "oos_bl": oos_bl,
        "pos_yrs": f"{pos_yrs}/6",
        "pos_yrs_n": pos_yrs,
        "yr_rets": yr_rets,
        "gate_pass": gate_pass,
        "gate_note": "PASS" if gate_pass else ",".join(fail_reasons),
    }
    if return_detail:
        line_stats = {}
        for lk in ("P1", "P2", "P3"):
            lwr, lpf, lbl, lavg = _stats(line_rets[lk])
            line_stats[lk] = {"n": len(line_rets[lk]), "wr": lwr, "pf": lpf, "big_loss_pct": lbl, "avg_ret": lavg}
        out["eq"] = eq
        out["rets"] = rets
        out["line_stats"] = line_stats
    return out


def render_4panel_chart(
    out_png: Path,
    vault_dir: Path,
    all_dates: list,
    curves: list,
    champ_eq: np.ndarray,
    champ_rets: list,
    champ_title: str,
) -> bool:
    """高清 4 联实盘终审图：1.净值曲线对比 / 2.逐日盯市回撤 / 3.冠军逐月热力图 / 4.单笔净盈亏与大面分布"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        from matplotlib.colors import TwoSlopeNorm
    except Exception as exc:
        print(f"ℹ️ matplotlib 不可用，跳过出图: {exc}", flush=True)
        return False

    try:
        avail_fonts = {f.name for f in font_manager.fontManager.ttflist}
        cjk_candidates = [
            "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Noto Sans CJK SC",
            "Droid Sans Fallback", "SimHei", "Microsoft YaHei", "PingFang SC",
        ]
        chosen_font = next((fn for fn in cjk_candidates if fn in avail_fonts), None)
        plt.rcParams["font.sans-serif"] = [chosen_font, "DejaVu Sans"] if chosen_font else ["DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

        dates_dt = pd.to_datetime(all_dates)
        bg_fig, bg_ax = "#0b0f17", "#121826"
        fg_txt, fg_sub, grid_c = "#f3efe2", "#9aa6b8", "#243045"

        fig, axes = plt.subplots(2, 2, figsize=(16, 10), dpi=180, facecolor=bg_fig)
        fig.suptitle(
            f"D-WatchList 6年全主板【A股真实实盘】96组穷举终审 · {champ_title} (±0.3%滑点+0.2%费·次晨腾槽)",
            fontsize=13.5,
            fontweight="bold",
            color="#f8cf5c",
            y=0.985,
        )

        # 上证基准
        sh_norm = None
        bmp = vault_dir / "benchmarks_6y.parquet"
        if bmp.exists():
            try:
                bmk = pd.read_parquet(bmp)
                c_col = next((c for c in ("symbol", "code") if c in bmk.columns), None)
                p_col = next((c for c in ("close", "close_raw", "close_qfq") if c in bmk.columns), None)
                if c_col and p_col:
                    sh = bmk[bmk[c_col].astype(str).str.contains("000001")].copy()
                    sh["date"] = sh["date"].astype(str).str.slice(0, 10)
                    sh_map = dict(zip(sh["date"], sh[p_col].astype(float)))
                    sh_s = pd.Series([sh_map.get(d, np.nan) for d in all_dates], dtype=float).ffill().bfill()
                    if len(sh_s) == len(all_dates) and sh_s.iloc[0] > 0:
                        sh_norm = (sh_s / sh_s.iloc[0]).to_numpy(dtype=np.float64)
            except Exception:
                sh_norm = None

        # Panel 1: 净值曲线
        ax1 = axes[0, 0]
        ax1.set_facecolor(bg_ax)
        for lbl, eq_arr, color, lw, ls in curves:
            nav = eq_arr / max(float(eq_arr[0]), 1.0)
            ax1.plot(dates_dt, nav, label=lbl, color=color, linewidth=lw, linestyle=ls)
        if sh_norm is not None:
            sh_ret = (sh_norm[-1] - 1.0) * 100.0
            ax1.plot(dates_dt, sh_norm, label=f"上证指数 ({sh_ret:+.1f}%)", color="#7c8a9e", linewidth=1.2, linestyle="--", alpha=0.85)
        ax1.axvline(pd.to_datetime("2024-01-01"), color="#f59e0b", linewidth=1.0, linestyle=":", alpha=0.8)
        ax1.axhline(1.0, color="#475569", linewidth=0.8, linestyle=":")
        ax1.set_title("1. 6年真实实盘复利净值对比（虚线右侧为2024-2026盲测OOS）", color=fg_txt, fontsize=10.8, fontweight="bold", pad=8)
        ax1.set_ylabel("账户净值倍数", color=fg_sub, fontsize=9.5)
        ax1.grid(True, color=grid_c, linestyle="--", linewidth=0.6, alpha=0.7)
        ax1.tick_params(colors=fg_sub, labelsize=8.5)
        ax1.legend(loc="upper left", fontsize=8.0, facecolor="#0e1420", edgecolor="#334155", labelcolor=fg_txt)

        # Panel 2: 逐日盯市回撤
        ax2 = axes[0, 1]
        ax2.set_facecolor(bg_ax)
        for idx_c, (lbl, eq_arr, color, lw, ls) in enumerate(curves):
            peaks = np.maximum.accumulate(eq_arr)
            dd = (eq_arr / np.maximum(peaks, 1.0) - 1.0) * 100.0
            short_lbl = lbl.split("(")[0].strip() + f" (MaxDD {dd.min():.1f}%)"
            ax2.plot(dates_dt, dd, label=short_lbl, color=color, linewidth=lw, linestyle=ls)
            if idx_c == 0:
                ax2.fill_between(dates_dt, dd, 0.0, color=color, alpha=0.14)
        ax2.axhline(-22.0, color="#ef4444", linewidth=1.0, linestyle="--", alpha=0.8, label="防过拟合红线 (-22%)")
        ax2.axhline(0.0, color="#475569", linewidth=0.8)
        ax2.set_title("2. 逐日收盘盯市最大回撤曲线 (%)", color=fg_txt, fontsize=10.8, fontweight="bold", pad=8)
        ax2.set_ylabel("回撤幅度 (%)", color=fg_sub, fontsize=9.5)
        ax2.grid(True, color=grid_c, linestyle="--", linewidth=0.6, alpha=0.7)
        ax2.tick_params(colors=fg_sub, labelsize=8.5)
        ax2.legend(loc="lower left", fontsize=8.0, facecolor="#0e1420", edgecolor="#334155", labelcolor=fg_txt)

        # Panel 3: 月度收益热力图
        ax3 = axes[1, 0]
        ax3.set_facecolor(bg_ax)
        eq_s = pd.Series(champ_eq, index=all_dates)
        years = sorted({d[:4] for d in all_dates})
        mat = np.full((len(years), 12), np.nan, dtype=np.float64)
        prev_m_eq = float(champ_eq[0])
        for yi, yr in enumerate(years):
            for mo in range(1, 13):
                ym = f"{yr}-{mo:02d}"
                sub = eq_s[eq_s.index.str.startswith(ym)]
                if len(sub) > 0:
                    end_e = float(sub.iloc[-1])
                    mat[yi, mo - 1] = (end_e / max(prev_m_eq, 1.0) - 1.0) * 100.0
                    prev_m_eq = end_e
        vmax = max(8.0, float(np.nanmax(np.abs(mat)))) if np.any(~np.isnan(mat)) else 12.0
        vmax = min(vmax, 25.0)
        norm = TwoSlopeNorm(vmin=-vmax, vcenter=0.0, vmax=vmax)
        cmap = plt.get_cmap("RdYlGn_r").copy()
        cmap.set_bad(color="#1a2234")
        ax3.imshow(mat, cmap=cmap, norm=norm, aspect="auto")
        ax3.set_xticks(range(12))
        ax3.set_xticklabels([f"{m}月" for m in range(1, 13)], color=fg_sub, fontsize=8.5)
        ax3.set_yticks(range(len(years)))
        ax3.set_yticklabels(years, color=fg_txt, fontsize=9, fontweight="bold")
        for yi in range(len(years)):
            for mo in range(12):
                val = mat[yi, mo]
                if not np.isnan(val):
                    txt_col = "#ffffff" if abs(val) >= vmax * 0.45 else "#111827"
                    ax3.text(mo, yi, f"{val:+.1f}", ha="center", va="center", color=txt_col, fontsize=7.6, fontweight="bold")
        ax3.set_title("3. 达标总冠军逐月收益热力图 (% · 红赚绿亏)", color=fg_txt, fontsize=10.8, fontweight="bold", pad=8)

        # Panel 4: 单笔盈亏与大面(<= -5%)分布
        ax4 = axes[1, 1]
        ax4.set_facecolor(bg_ax)
        r_arr = np.asarray(champ_rets, dtype=np.float64) if champ_rets else np.array([0.0])
        pos_r = r_arr[r_arr > 0]
        neg_r = r_arr[r_arr <= 0]
        bl_cnt = int((r_arr <= -5.0).sum())
        bl_pct = bl_cnt / max(len(r_arr), 1) * 100.0
        lo_b = max(-15.0, float(np.floor(r_arr.min() - 1.0)))
        hi_b = min(30.0, float(np.ceil(r_arr.max() + 1.0)))
        bins = np.linspace(lo_b, max(hi_b, lo_b + 2.0), 32)
        if len(pos_r) > 0:
            ax4.hist(pos_r, bins=bins, color="#ef4444", alpha=0.82, edgecolor="#7f1d1d", label=f"盈利单 ({len(pos_r)}笔 · 均+{pos_r.mean():.2f}%)")
        if len(neg_r) > 0:
            ax4.hist(neg_r, bins=bins, color="#22c55e", alpha=0.80, edgecolor="#14532d", label=f"亏损单 ({len(neg_r)}笔 · 均{neg_r.mean():.2f}%)")
        ax4.axvline(0.0, color="#f8cf5c", linewidth=1.2, linestyle="--")
        ax4.axvline(-5.0, color="#a855f7", linewidth=1.2, linestyle=":", label=f"大面线<=-5% ({bl_cnt}笔 · {bl_pct:.1f}%)")
        ax4.axvline(float(r_arr.mean()), color="#38bdf8", linewidth=1.2, linestyle="-", label=f"全笔均值 ({r_arr.mean():+.2f}%)")
        ax4.set_title("4. 达标总冠军单笔净盈亏与大面分布 (%)", color=fg_txt, fontsize=10.8, fontweight="bold", pad=8)
        ax4.set_xlabel("单笔净收益率 (%)", color=fg_sub, fontsize=9.5)
        ax4.set_ylabel("成交笔数", color=fg_sub, fontsize=9.5)
        ax4.grid(True, color=grid_c, linestyle="--", linewidth=0.6, alpha=0.7)
        ax4.tick_params(colors=fg_sub, labelsize=8.5)
        ax4.legend(loc="upper right", fontsize=8.0, facecolor="#0e1420", edgecolor="#334155", labelcolor=fg_txt)

        for ax in axes.flat:
            for sp in ax.spines.values():
                sp.set_color("#334155")

        fig.tight_layout(rect=[0.0, 0.01, 1.0, 0.955])
        out_png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_png, dpi=180, facecolor=bg_fig)
        plt.close(fig)
        print(f"📊 高清 4 联实盘图谱已生成: {out_png}", flush=True)
        return True
    except Exception as exc:
        print(f"⚠️ 自动出图异常(不影响战报): {exc}", flush=True)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault-dir", default="market_data_vault")
    ap.add_argument("--out-report", default="docs/lab_real_trade_exhaustive_6y_report.txt")
    ap.add_argument("--out-chart", default="docs/lab_real_trade_exhaustive_6y_chart.png")
    ap.add_argument("--out-spec", default="docs/lab_real_trade_exhaustive_6y_spec.json")
    ap.add_argument("--start-year", type=int, default=2021)
    ap.add_argument("--skip-push", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    vault_dir = Path(args.vault_dir)
    all_dates, n_stocks, vec, day_macro = load_vault_and_precompute(vault_dir, args.start_year)
    tr_end_idx = max(i for i, d in enumerate(all_dates) if d <= "2023-12-31")

    macro_list = ["M0", "M1", "M5", "M6"]
    entry_list = ["E0", "E1", "E2"]
    g_list = ["G00", "G23", "G24", "G23+G24"]
    slots_list = [2, 3]

    macro_cn = {
        "M0": "M0_零限制",
        "M1": "M1_避高潮3",
        "M5": "M5_弱市掐尖半仓",
        "M6": "M6_现役E3一刀切",
    }
    entry_cn = {
        "E0": "E0_0925开盘买带",
        "E1": "E1_盘中回踩-1.8%",
        "E2": "E2_盘中翻红+0.5%",
    }
    g_cn = {
        "G00": "G00_现役基准",
        "G23": "G23_P3解振攻",
        "G24": "G24_分线高流8千万",
        "G23+G24": "G23+G24_双提纯",
    }

    all_rows = []
    for mc in macro_list:
        for ec in entry_list:
            for gc in g_list:
                for sl in slots_list:
                    res = run_real_portfolio_sim(all_dates, vec, day_macro, mc, ec, gc, sl, tr_end_idx=tr_end_idx)
                    all_rows.append(res)

    df_all = pd.DataFrame(all_rows)
    df_pass = df_all[df_all["gate_pass"]].copy()

    # 排序：达标池优先按 综合稳健分(OOS_PF*35 + Calmar*12 + 6年复利*0.08 - 大面率*1.2) 降序
    def _score_df(df_in):
        if df_in.empty:
            return df_in
        d = df_in.copy()
        d["score"] = d["oos_pf"] * 35.0 + d["calmar"] * 12.0 + d["ret"] * 0.08 - d["big_loss_pct"] * 1.2
        return d.sort_values(["score", "oos_pf", "ret"], ascending=[False, False, False])

    df_pass_s = _score_df(df_pass)
    df_all_s = _score_df(df_all)

    champ_row = df_pass_s.iloc[0] if not df_pass_s.empty else df_all_s.iloc[0]
    champ_det = run_real_portfolio_sim(
        all_dates, vec, day_macro,
        champ_row["macro"], champ_row["entry"], champ_row["g_tier"], int(champ_row["slots"]),
        tr_end_idx=tr_end_idx, return_detail=True,
    )
    # 对照曲线：同参数另一仓位（2仓 vs 3仓） + 现役基准(M6_E0_G00_2S) + 现役3仓(M6_E0_G00_3S)
    alt_slots = 3 if int(champ_row["slots"]) == 2 else 2
    alt_det = run_real_portfolio_sim(
        all_dates, vec, day_macro,
        champ_row["macro"], champ_row["entry"], champ_row["g_tier"], alt_slots,
        tr_end_idx=tr_end_idx, return_detail=True,
    )
    base2_det = run_real_portfolio_sim(
        all_dates, vec, day_macro, "M6", "E0", "G00", 2, tr_end_idx=tr_end_idx, return_detail=True
    )
    base3_det = run_real_portfolio_sim(
        all_dates, vec, day_macro, "M6", "E0", "G00", 3, tr_end_idx=tr_end_idx, return_detail=True
    )

    curves = [
        (f"总冠军 {champ_det['combo_id']} ({champ_det['ret']:+.1f}% | OOS PF {champ_det['oos_pf']:.2f})", champ_det["eq"], "#f59e0b", 2.4, "-"),
        (f"同参对照 {alt_det['combo_id']} ({alt_det['ret']:+.1f}% | OOS PF {alt_det['oos_pf']:.2f})", alt_det["eq"], "#38bdf8", 1.9, "-"),
        (f"现役2仓基准 M6_E0_G00_2S ({base2_det['ret']:+.1f}%)", base2_det["eq"], "#22c55e", 1.5, "-."),
        (f"现役3仓基准 M6_E0_G00_3S ({base3_det['ret']:+.1f}%)", base3_det["eq"], "#a78bfa", 1.4, ":"),
    ]
    chart_ok = render_4panel_chart(
        Path(args.out_chart), vault_dir, all_dates, curves,
        champ_det["eq"], champ_det["rets"], champ_det["combo_id"],
    )

    elapsed = round(time.time() - t0, 1)

    # 组装四维边际均值表
    marg_rows = []
    for dim_lbl, col_k, name_map in [
        ("大盘风控", "macro", macro_cn),
        ("买入模式", "entry", entry_cn),
        ("提纯组合", "g_tier", g_cn),
        ("仓位槽数", "slots", {2: "2仓(各50%)", 3: "3仓(各33%)"}),
    ]:
        for val, gdf in df_all.groupby(col_k, sort=True):
            marg_rows.append({
                "维度": dim_lbl,
                "档位": name_map.get(val, str(val)),
                "组数": len(gdf),
                "达标数": int(gdf["gate_pass"].sum()),
                "均笔数": round(float(gdf["n"].mean()), 1),
                "均胜率%": round(float(gdf["wr"].mean()), 1),
                "均PF": round(float(gdf["pf"].mean()), 2),
                "均6年%": round(float(gdf["ret"].mean()), 1),
                "均MaxDD%": round(float(gdf["max_dd"].mean()), 1),
                "均大面%": round(float(gdf["big_loss_pct"].mean()), 1),
                "均盲测%": round(float(gdf["oos_ret"].mean()), 1),
                "均盲测PF": round(float(gdf["oos_pf"].mean()), 2),
            })
    df_marg = pd.DataFrame(marg_rows)

    # 组装战报 TXT
    lines = [
        "=" * 106,
        "🔬 D-WatchList 6年全主板【A股真实实盘交易】零未来函数全量穷举回测终审战报",
        "=" * 106,
        f"生成时间(北京) : {bj_now_str()} | 总耗时 {elapsed}s (共跑 {len(df_all)} 组完整6年现金守恒锁槽仿真)",
        f"数据区间与底座 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {n_stocks}只主板(剔ST及历史戴帽日) | 宽候选={vec['m']}条",
        "真实交易硬约束 : 2仓(50%) vs 3仓(33%) | 100%现金守恒 | 满仓跳过 | 次晨09:25腾槽 | ±0.30%滑点+0.20%费 | 一字涨停禁买/跌停顺延 | SW3动态止盈止损",
        "防过拟合硬门禁 : IS(2021-2023)>0 & OOS(2024-2026)>0 & OOS_PF>=1.35 & 正收益年份>=5/6 & 逐日盯市MaxDD>=-22%",
        f"门禁通过统计   : {len(df_pass)} / {len(df_all)} 组通过全部硬门禁 | 高清4联图: {args.out_chart} ({'✅ 已生成' if chart_ok else '⚠️ 跳过'})",
        "",
        "【一、达标总冠军与同参 2仓 vs 3仓 / 现役基准 核心体检】",
    ]
    for tag_lbl, d_obj in [
        ("🏆 达标总冠军", champ_det),
        ("⚖️ 同参另一仓", alt_det),
        ("📌 现役2仓基准", base2_det),
        ("📌 现役3仓基准", base3_det),
    ]:
        yr_str = " | ".join(f"{k}:{v:+.1f}%" for k, v in d_obj["yr_rets"].items())
        lines.append(
            f"  {tag_lbl} [{d_obj['combo_id']}] ({d_obj['gate_note']}): "
            f"6年{d_obj['ret']:+.1f}% (年化{d_obj['ann_ret']:+.1f}%) | MaxDD {d_obj['max_dd']:.1f}% | Calmar {d_obj['calmar']:.2f} | "
            f"{d_obj['n']}笔 胜率{d_obj['wr']:.1f}% PF {d_obj['pf']:.2f} | 大面(<=-5%){d_obj['big_loss_pct']:.1f}% 最大连亏{d_obj['max_consec_loss']}次 | "
            f"IS {d_obj['tr_ret']:+.1f}%(PF {d_obj['tr_pf']:.2f}) -> OOS {d_obj['oos_ret']:+.1f}%(PF {d_obj['oos_pf']:.2f}) | 正年 {d_obj['pos_yrs']}"
        )
        lines.append(f"      逐年收益: {yr_str}")

    lines.append("")
    lines.append("【二、达标总冠军分战线 (P1/P2/P3) 归因拆解】")
    for lk, lnm in [("P1", "P1_首板回踩"), ("P2", "P2_跳空强势"), ("P3", "P3_起势主线")]:
        ls = champ_det["line_stats"][lk]
        lines.append(
            f"  - {lnm}: 成交 {ls['n']} 笔 | 胜率 {ls['wr']:.1f}% | PF {ls['pf']:.2f} | 笔均净收益 {ls['avg_ret']:+.2f}% | 大面(<=-5%)占比 {ls['big_loss_pct']:.1f}%"
        )

    lines.append("")
    lines.append("【三、四维边际均值对照表（大盘风控 × 买入模式 × 提纯组合 × 2仓vs3仓）】")
    lines.append(df_marg.to_string(index=False))

    top_cols = [
        "combo_id", "slots", "n", "wr", "pf", "ret", "max_dd", "big_loss_pct", "max_consec_loss",
        "tr_ret", "oos_ret", "oos_pf", "pos_yrs", "gate_note",
    ]
    lines.append("")
    lines.append("【四、通过防过拟合门禁 Top 20（按稳健综合分排序）】")
    if not df_pass_s.empty:
        lines.append(df_pass_s[top_cols].head(20).to_string(index=False))
    else:
        lines.append("  ⚠️ 无组合同时通过全部 5 项硬门禁，以下展示全量 Top 15 供诊断：")
        lines.append(df_all_s[top_cols].head(15).to_string(index=False))

    lines.append("")
    lines.append("【五、全量 96 组穷举明细总表（按综合稳健分排序）】")
    lines.append(df_all_s[top_cols].to_string(index=False))
    lines.append("")

    report_text = "\n".join(lines) + "\n"
    out_rep = Path(args.out_report)
    out_rep.parent.mkdir(parents=True, exist_ok=True)
    out_rep.write_text(report_text, encoding="utf-8")
    print(f"💾 战报已写入: {out_rep}", flush=True)

    # 写出结构化 JSON 规范
    spec_obj = {
        "generated_at": bj_now_str(),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]}",
        "trade_days": len(all_dates),
        "mainboard_stocks": n_stocks,
        "total_combos": len(df_all),
        "passed_combos": len(df_pass),
        "gates": {"IS_ret_gt": 0.0, "OOS_ret_gt": 0.0, "OOS_pf_ge": 1.35, "pos_yrs_ge": 5, "max_dd_ge": -22.0},
        "champion": {k: v for k, v in champ_det.items() if k not in ("eq", "rets")},
        "alt_slots_compare": {k: v for k, v in alt_det.items() if k not in ("eq", "rets")},
        "baseline_2s": {k: v for k, v in base2_det.items() if k not in ("eq", "rets")},
        "baseline_3s": {k: v for k, v in base3_det.items() if k not in ("eq", "rets")},
        "all_results": df_all_s.drop(columns=["score"], errors="ignore").to_dict(orient="records"),
    }
    out_spec = Path(args.out_spec)
    out_spec.parent.mkdir(parents=True, exist_ok=True)
    out_spec.write_text(json.dumps(spec_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"💾 结构化结果已写入: {out_spec}", flush=True)

    if not args.skip_push:
        wx_md = (
            f"### 🔬 6年A股真实实盘96组全量穷举完成（达标 {len(df_pass)}/{len(df_all)} 组）\n\n"
            f"- **数据区间**：{all_dates[0]} ~ {all_dates[-1]}（{n_stocks}只主板·剔ST）\n"
            f"- **🏆 达标总冠军**：`{champ_det['combo_id']}`（{champ_det['gate_note']}）\n"
            f"- **6年实盘复利**：**{champ_det['ret']:+.1f}%**（年化 {champ_det['ann_ret']:+.1f}%）｜MaxDD **{champ_det['max_dd']:.1f}%**｜正年 **{champ_det['pos_yrs']}**\n"
            f"- **双段盲测验真**：IS {champ_det['tr_ret']:+.1f}%(PF {champ_det['tr_pf']:.2f}) → OOS **{champ_det['oos_ret']:+.1f}% (PF {champ_det['oos_pf']:.2f})**\n"
            f"- **风控体检**：{champ_det['n']}笔｜胜率 {champ_det['wr']:.1f}%｜大面(<=-5%) {champ_det['big_loss_pct']:.1f}%｜最大连亏 {champ_det['max_consec_loss']}次\n"
            f"- **⚖️ 同参另一仓**：`{alt_det['combo_id']}` 6年 {alt_det['ret']:+.1f}% / MaxDD {alt_det['max_dd']:.1f}% / OOS PF {alt_det['oos_pf']:.2f}\n"
            f"- **📌 现役2仓基准**：`M6_E0_G00_2S` 6年 {base2_det['ret']:+.1f}% / MaxDD {base2_det['max_dd']:.1f}% / OOS PF {base2_det['oos_pf']:.2f}\n\n"
            f"> 👉 完整 TXT 战报与高清 4 联图已自动发布 Releases 并同步回云盘 `05_自动战报与测试报告`！"
        )
        push_res = send_pushplus(f"🔬 6年真实实盘96组穷举完成: {champ_det['combo_id']} ({champ_det['ret']:+.1f}%)", wx_md)
        print(f"📣 微信推送回执: {push_res}", flush=True)


if __name__ == "__main__":
    main()
