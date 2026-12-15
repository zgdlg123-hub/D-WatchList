#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ · GitHub 全自动 6 年量化实验室 (quick_lab_6y.py)
本期任务：【用户交易标准文档（1+2）全量 6 年全主板盲测验真】
- Part A（13 组）：现役方案 B (2仓 + E3 + K07强收盘>=0.60 + K11提前砍&+7%全清)
  叠加用户标准文档中的风控增强规则（高开不封板诱多止盈 / 顶部三指标共振止盈 /
  5日&10日乖离防追高 / 高位50%警戒 / 低开不翻红尾盘走 / 低开翻红豁免 / 破5日线走 / 10日连2日破位）
- Part B（13 组）：用户标准文档 7 套独立新战法全主板 6 年盲测验真
  （涨停5日线二波 / 10日线二三踩 / 10日线三日站稳 / 13周线+MACD+21日线小资金五步法 /
    低位倍量仙人指路 / 底部多头吞噬&贯穿&早晨之星 / 均线双金叉共振，并附 SW3+K11 退出对照）
- 全部 100% 严格因果零未来函数、100% 现金守恒、次晨腾槽、一字跌停顺延、逐日盯市 MaxDD、
  前 3 年训练(2021~2023) vs 后 3 年样本外盲测(2024~2026) 物理切分。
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


def load_vault_and_extract(vault_dir: Path, start_year: int = 2021):
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    k_files = [f for f in k_files if int(f.stem.replace("kline_", "")[:4]) >= start_year - 1]
    if not k_files:
        raise FileNotFoundError(f"未在 {vault_dir} 找到 kline_*.parquet")
    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "is_zt", "is_dt", "is_st_day"]
    kdf = pd.concat([pd.read_parquet(f, columns=k_cols) for f in k_files], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)

    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not ind_files:
        raise FileNotFoundError(f"未在 {vault_dir} 找到 indicators_*.parquet")
    ind_cols = [
        "code", "date", "ma5", "ma10", "ma20", "ma60",
        "pos_250", "gain60", "macd_dif", "macd_dea",
        "vr5", "turn_pct", "winner", "scr", "ov05", "r0_score", "sig_bits",
    ]
    idf = pd.concat([pd.read_parquet(f, columns=ind_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(subset=["code", "date"], keep="last")

    merged = kdf.merge(idf, on=["code", "date"], how="left").sort_values(["code", "date"]).reset_index(drop=True)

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
    main_cands = defaultdict(list)
    new_cands = defaultdict(lambda: defaultdict(list))

    for code, g in merged.groupby("code", sort=False):
        dates = g["date"].to_numpy()
        o = g["open_qfq"].to_numpy(dtype=np.float64)
        h = g["high_qfq"].to_numpy(dtype=np.float64)
        l = g["low_qfq"].to_numpy(dtype=np.float64)
        c = g["close_qfq"].to_numpy(dtype=np.float64)
        vol = g["vol"].to_numpy(dtype=np.float64)
        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        ma10 = g["ma10"].to_numpy(dtype=np.float64)
        ma20 = g["ma20"].to_numpy(dtype=np.float64)
        ma60 = g["ma60"].to_numpy(dtype=np.float64)
        pos250 = g["pos_250"].fillna(50.0).to_numpy(dtype=np.float64)
        gain60 = g["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
        dif = g["macd_dif"].to_numpy(dtype=np.float64)
        dea = g["macd_dea"].to_numpy(dtype=np.float64)
        vr5 = g["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
        turn = g["turn_pct"].fillna(4.0).to_numpy(dtype=np.float64)
        winner = g["winner"].fillna(50.0).to_numpy(dtype=np.float64)
        scr = g["scr"].fillna(18.0).to_numpy(dtype=np.float64)
        ov05 = g["ov05"].fillna(10.0).to_numpy(dtype=np.float64)
        r0 = g["r0_score"].fillna(50.0).to_numpy(dtype=np.float64)
        sig_bits = g["sig_bits"].fillna(0).to_numpy(dtype=np.int32)
        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)

        s_c = pd.Series(c)
        s_v = pd.Series(vol)
        ma21 = s_c.rolling(21, min_periods=21).mean().to_numpy(dtype=np.float64)
        ma65 = s_c.rolling(65, min_periods=60).mean().to_numpy(dtype=np.float64)
        vma5 = s_v.rolling(5, min_periods=5).mean().to_numpy(dtype=np.float64)
        hi20_prev = pd.Series(h).shift(1).rolling(20, min_periods=15).max().to_numpy(dtype=np.float64)

        stock_arrays[code] = (o, h, l, c, ma5, ma10, ma21, is_zt, is_dt, vr5, turn, gain60, winner)

        n = len(dates)
        ma10_touch_cnt = 0
        ma10_in_touch = False
        zt_wave_active = False
        zt_body_low = 0.0
        zt_below_days = 0
        zt_adj_vol_sum = 0.0
        zt_adj_vol_cnt = 0
        zt_obs_left = 0

        for k in range(2, n - 1):
            c0, o0, h0, l0 = c[k], o[k], h[k], l[k]
            if is_st[k] or c0 <= 0 or c[k - 1] <= 0:
                zt_wave_active = False
                ma10_touch_cnt = 0
                ma10_in_touch = False
                continue

            d_sig, d_buy = str(dates[k]), str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            gi_sig = date_to_idx.get(d_sig)
            valid_buy = (
                gi_buy is not None
                and (gi_sig is None or (gi_buy - gi_sig) <= 3)
                and o[k + 1] > 0
                and c[k + 1] > 0
                and not (abs(h[k + 1] - l[k + 1]) <= max(0.01, c[k + 1] * 0.001) and (is_zt[k + 1] or is_dt[k + 1]))
            )

            sent = sent_map.get(d_sig) or {"is_ice": False, "is_retreat": False, "is_climax3": False, "is_ice_break": False}
            e3_ok = not ((sent["is_retreat"] and not sent["is_ice_break"]) or sent["is_climax3"])
            m5 = ma5[k]
            m10 = ma10[k]
            m20 = ma20[k]
            m65 = ma65[k]
            pct0 = (c0 / c[k - 1] - 1.0) * 100.0
            rng0 = max(h0 - l0, 0.01)
            close_pos = (c0 - l0) / rng0
            upper_shd = (h0 - max(o0, c0)) / rng0
            bias5 = (c0 / m5 - 1.0) * 100.0 if (not np.isnan(m5) and m5 > 0) else 0.0
            bias10 = (c0 / m10 - 1.0) * 100.0 if (not np.isnan(m10) and m10 > 0) else 0.0

            bits = int(sig_bits[k])
            if valid_buy and (bits & 7) != 0:
                o1 = o[k + 1]
                open_pct = (o1 / c0 - 1.0) * 100.0
                wd = wd_by_idx[gi_buy]
                prev_pct = (c[k - 1] / c[k - 2] - 1.0) * 100.0 if c[k - 2] > 0 else 0.0
                is_2b = bool(is_zt[k - 1]) or (prev_pct >= 9.5)
                has_p1 = bool(bits & 1) and (not is_2b)
                has_p2 = bool(bits & 2)
                has_p4 = bool(bits & 4)
                has_p1p2 = bool(bits & 8) and has_p1
                is_freeze = bool(bits & 32) or sent["is_ice"]

                elig = []
                if has_p2 and wd in (2, 3, 4, 5):
                    elig.append(("P2", 1, -3.5, 0.0))
                if has_p4 and (not is_freeze):
                    elig.append(("P3", 2, -3.5, -1.0))
                if has_p1 and wd in (1, 2, 3, 4):
                    elig.append(("P1", 3, -2.5, -1.0))

                if elig:
                    if has_p1p2 and wd in (1, 2, 3, 4):
                        line_name, prio, b_lo, b_hi = "P1P2", 0, -2.5, -1.0
                    else:
                        line_name, prio, b_lo, b_hi = elig[0]
                    if b_lo <= open_pct <= b_hi:
                        main_cands[gi_buy].append({
                            "code": code,
                            "buy_lidx": k + 1,
                            "line": line_name,
                            "prio": prio,
                            "r0": float(r0[k]),
                            "ov05": float(ov05[k]),
                            "o1": o1,
                            "open_pct": open_pct,
                            "close_pos": close_pos,
                            "bias5": bias5,
                            "bias10": bias10,
                            "gain60": float(gain60[k]),
                            "is_retreat": sent["is_retreat"],
                            "is_climax3": sent["is_climax3"],
                            "is_ice_break": sent["is_ice_break"],
                        })

            liq_ok = (c0 >= 2.5) and (1.5 <= turn[k] <= 18.0) and (not np.isnan(m5)) and (not np.isnan(m10)) and (not np.isnan(m20))
            o1 = o[k + 1] if valid_buy else 0.0
            open_pct_next = (o1 / c0 - 1.0) * 100.0 if (valid_buy and c0 > 0) else 99.0

            def _push_new(skey: str, score_val: float, extra_ok: bool = True):
                if valid_buy and extra_ok and (-4.0 <= open_pct_next <= 3.5):
                    new_cands[skey][gi_buy].append({
                        "code": code,
                        "buy_lidx": k + 1,
                        "o1": o1,
                        "score": float(score_val),
                        "e3_ok": e3_ok,
                        "is_ice_break": sent["is_ice_break"],
                        "zt_base": zt_body_low if zt_body_low > 0 else l0,
                    })

            if zt_wave_active:
                if l0 < zt_body_low * 0.995:
                    zt_wave_active = False
                    zt_below_days = 0
                    zt_obs_left = 0
                elif not np.isnan(m5):
                    if c0 < m5:
                        zt_below_days += 1
                        zt_adj_vol_sum += vol[k]
                        zt_adj_vol_cnt += 1
                        if zt_below_days > 5:
                            zt_wave_active = False
                        else:
                            zt_obs_left = 3
                    else:
                        if zt_below_days >= 1 and zt_obs_left > 0:
                            m5_up = (not np.isnan(ma5[k - 1])) and (m5 > ma5[k - 1])
                            avg_adj_v = zt_adj_vol_sum / max(zt_adj_vol_cnt, 1)
                            vol_up = vol[k] >= avg_adj_v * 1.15
                            if m5_up and vol_up and (c0 > o0) and (not is_zt[k]) and liq_ok:
                                _push_new("N_ZT_MA5", float(r0[k]) + (10.0 - zt_below_days))
                                zt_wave_active = False
                            else:
                                zt_obs_left -= 1
                                if zt_obs_left <= 0:
                                    zt_wave_active = False
                        elif zt_below_days == 0:
                            zt_adj_vol_cnt += 1
                            if zt_adj_vol_cnt > 6:
                                zt_wave_active = False

            if is_zt[k] and (abs(h0 - l0) > max(0.01, c0 * 0.001)) and (c0 > o0 * 1.03) and (gain60[k] <= 45.0) and (pos250[k] <= 70.0):
                zt_wave_active = True
                zt_body_low = min(o0, c0)
                zt_below_days = 0
                zt_adj_vol_sum = 0.0
                zt_adj_vol_cnt = 0
                zt_obs_left = 0

            if not liq_ok or k < 65:
                continue

            up_trend_10 = (m10 > m20) and (not np.isnan(ma10[k - 1])) and (m10 >= ma10[k - 1])
            if not up_trend_10 or c0 < m10 * 0.97:
                ma10_touch_cnt = 0
                ma10_in_touch = False
            else:
                touching = (l0 <= m10 * 1.015) and (c0 >= m10 * 0.995)
                if touching and not ma10_in_touch:
                    ma10_touch_cnt += 1
                    ma10_in_touch = True
                    shrink_ok = (not np.isnan(vma5[k])) and (vma5[k] > 0) and (vol[k] < vma5[k] * 0.95)
                    if ma10_touch_cnt in (2, 3) and shrink_ok and (not is_zt[k]) and (gain60[k] <= 40.0):
                        _push_new("N_MA10_DIP23", float(r0[k]) + (5.0 if ma10_touch_cnt == 2 else 2.0))
                elif c0 > m10 * 1.03:
                    ma10_in_touch = False

            if k >= 15 and (not np.isnan(ma10[k - 3])):
                stand3 = (
                    (c[k] > ma10[k]) and (c[k - 1] > ma10[k - 1]) and (c[k - 2] > ma10[k - 2])
                    and (c[k - 3] <= ma10[k - 3])
                    and (c[k] >= c[k - 1] * 0.995) and (c[k - 1] >= c[k - 2] * 0.995)
                    and (-8.0 <= gain60[k] <= 25.0)
                    and (1.05 <= vr5[k] <= 2.2)
                    and (not is_zt[k])
                    and (bias10 <= 8.0)
                )
                if stand3:
                    _push_new("N_MA10_STAND3", float(r0[k]))

            if (not np.isnan(m65)) and (not np.isnan(ma65[k - 5])) and (not np.isnan(dif[k])) and (not np.isnan(dea[k])) and (not np.isnan(dif[k - 1])) and (not np.isnan(dea[k - 1])):
                w13_up = (m65 > ma65[k - 5]) and (c0 >= m65)
                macd_gc = (dif[k] > dea[k]) and (dif[k - 1] <= dea[k - 1]) and (-0.02 * c0 <= dif[k] <= 0.05 * c0)
                vol_yang = (c0 > o0) and (pct0 >= 2.0) and (not is_zt[k]) and (vr5[k] >= 1.25) and (gain60[k] <= 35.0)
                if w13_up and macd_gc and vol_yang:
                    _push_new("N_SMALL5", float(r0[k]) + (10.0 if dif[k] >= 0 else 0.0))

            if (not np.isnan(hi20_prev[k])) and (vol[k - 1] > 0):
                xr_ok = (
                    (pos250[k] <= 45.0)
                    and (gain60[k] <= 25.0)
                    and (upper_shd >= 0.45)
                    and (h0 >= hi20_prev[k] * 0.985)
                    and (vol[k] >= vol[k - 1] * 2.0)
                    and (pct0 >= -1.0) and (pct0 <= 5.5)
                    and (not is_zt[k])
                )
                if xr_ok:
                    _push_new("N_XIANREN", float(r0[k]))

            if k >= 12 and c[k - 10] > 0:
                ret10 = (c[k - 1] / c[k - 10] - 1.0) * 100.0
                if ret10 <= -8.0 and (pos250[k] <= 50.0) and (not is_zt[k]):
                    prev_bear = (c[k - 1] < o[k - 1] * 0.975)
                    engulf = prev_bear and (c0 > o0) and (o0 <= c[k - 1] * 1.005) and (c0 >= (o[k - 1] + c[k - 1]) * 0.5) and (pct0 >= 3.0)
                    mstar = (
                        (c[k - 2] < o[k - 2] * 0.97)
                        and (abs(c[k - 1] - o[k - 1]) / max(c[k - 1], 0.01) <= 0.02)
                        and (c0 > o0) and (c0 > max(h[k - 1], (o[k - 2] + c[k - 2]) * 0.5))
                        and (pct0 >= 3.0)
                    )
                    if engulf or mstar:
                        _push_new("N_REVERSAL6", float(r0[k]) + (5.0 if engulf else 3.0))

            if (not np.isnan(ma5[k - 1])) and (not np.isnan(ma10[k - 1])) and (not np.isnan(ma20[k - 1])):
                gc510 = (m5 > m10) and (ma5[k - 1] <= ma10[k - 1]) and (c0 > m20) and (m10 >= ma10[k - 1])
                gc1020 = (m10 > m20) and (ma10[k - 1] <= ma20[k - 1]) and (m5 > m10)
                not_flat = (pct0 >= 2.5) and (vr5[k] >= 1.2) and (not is_zt[k]) and (gain60[k] <= 30.0) and (bias5 <= 7.0)
                if (gc510 or gc1020) and not_flat:
                    _push_new("N_MA_GC", float(r0[k]) + (4.0 if gc1020 else 0.0))

    print(
        f"✅ 本地库加载完成: {len(stock_arrays)}只主板 / {len(all_dates)}日 | "
        f"主池日={len(main_cands)} | 新战法池="
        + ", ".join(f"{k}:{sum(len(v) for v in d.values())}" for k, d in new_cands.items())
        + f" | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return all_dates, stock_arrays, main_cands, new_cands


def sim_exit_plan_b(
    st_tuple,
    buy_lidx: int,
    buy_gidx: int,
    entry_px: float,
    sell_slip: float = 0.30,
    friction: float = 0.20,
    max_days: int = 3,
    early_low_open_cut: bool = True,
    tp7_full_exit: bool = True,
    high_open_no_zt_rule: bool = False,
    top3_res_tp: bool = False,
    low_open_no_red_close_cut: bool = False,
    low_open_red_exempt: bool = False,
    tail_ma5_strict: bool = False,
    ma10_2d_stop: bool = False,
):
    o, h, l, c, ma5, ma10, ma21, is_zt, is_dt, vr5, turn, gain60, winner = st_tuple
    n = len(c)
    rem, gross, half_sold = 1.0, 0.0, False
    be_px = entry_px * 1.003
    auc_px = entry_px * 1.07
    sp_px = entry_px * 1.035
    nk_px = entry_px * 0.935
    st_px = entry_px * 0.970
    sm = max(0.95, 1.0 - sell_slip / 100.0)

    mtm = {0: c[buy_lidx] / entry_px}
    exit_local = buy_lidx
    below_ma10_streak = 0

    for step in range(1, max(max_days + 6, 12)):
        idx = buy_lidx + step
        if idx >= n:
            gross += rem * (c[n - 1] * sm / entry_px - 1.0)
            rem, exit_local = 0.0, n - 1
            break
        exit_local = idx
        oi, hi, li, ci = o[idx], h[idx], l[idx], c[idx]
        prev_c = c[idx - 1] if idx > 0 else entry_px
        m5 = ma5[idx] if not np.isnan(ma5[idx]) else 0.0
        m10 = ma10[idx] if not np.isnan(ma10[idx]) else 0.0
        zt_now, dt_now = bool(is_zt[idx]), bool(is_dt[idx])
        if dt_now and abs(hi - li) <= max(0.01, ci * 0.001):
            mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)
            continue

        day_open_pct = (oi / prev_c - 1.0) * 100.0 if prev_c > 0 else 0.0
        day_chg_pct = (ci / prev_c - 1.0) * 100.0 if prev_c > 0 else 0.0

        rng_i = max(hi - li, 0.01)
        ushd_i = (hi - max(oi, ci)) / rng_i
        sig_top_cnt = 0
        if (ushd_i >= 0.45) and ((hi / prev_c - 1.0) * 100.0 >= 5.0):
            sig_top_cnt += 1
        if (vr5[idx] >= 2.0) and (day_chg_pct <= 2.0):
            sig_top_cnt += 1
        if (gain60[idx] >= 40.0 or turn[idx] >= 15.0 or winner[idx] >= 85.0) and (ci < hi * 0.97):
            sig_top_cnt += 1

        if m10 > 0 and ci < m10:
            below_ma10_streak += 1
        else:
            below_ma10_streak = 0

        if not half_sold:
            if oi <= nk_px:
                gross += rem * (oi * sm / entry_px - 1.0)
                rem = 0.0
                break
            if early_low_open_cut and (oi <= entry_px * 0.970) and (li <= oi * 0.995):
                gross += rem * (oi * 0.995 * sm / entry_px - 1.0)
                rem = 0.0
                break
            if li <= nk_px and oi < sp_px:
                gross += rem * (nk_px * sm / entry_px - 1.0)
                rem = 0.0
                break

            if high_open_no_zt_rule and (not zt_now):
                if day_open_pct >= 5.0:
                    gross += rem * (ci * sm / entry_px - 1.0)
                    rem = 0.0
                    break
                if 2.0 <= day_open_pct < 5.0 and ci < hi * 0.985:
                    gross += 0.5 * (ci * sm / entry_px - 1.0)
                    rem, half_sold = 0.5, True

            if tp7_full_exit and (not zt_now) and (hi >= auc_px):
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0)
                rem = 0.0
                break
            if oi >= auc_px and (not zt_now):
                gross += 0.5 * (oi * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True
            if (not half_sold) and hi >= sp_px and (not zt_now):
                gross += 0.5 * (max(oi, sp_px) * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True

            if top3_res_tp and (not zt_now) and (ci > entry_px):
                if sig_top_cnt >= 3:
                    gross += rem * (ci * sm / entry_px - 1.0)
                    rem = 0.0
                    break
                elif sig_top_cnt == 2 and (not half_sold):
                    gross += 0.5 * (ci * sm / entry_px - 1.0)
                    rem, half_sold = 0.5, True

            if low_open_no_red_close_cut and (not zt_now) and (day_open_pct <= -3.0) and (ci < prev_c):
                gross += rem * (ci * sm / entry_px - 1.0)
                rem = 0.0
                break

            exempt_red = bool(low_open_red_exempt and (-5.0 <= day_open_pct <= -3.0) and (ci >= prev_c))

            if not half_sold:
                if not zt_now and not exempt_red:
                    hit_stop = (below_ma10_streak >= 2) if ma10_2d_stop else (ci <= st_px)
                    hit_m5 = tail_ma5_strict and (m5 > 0 and ci < m5)
                    if hit_stop or hit_m5 or step >= max_days:
                        gross += rem * (ci * sm / entry_px - 1.0)
                        rem = 0.0
                        break
            else:
                if not zt_now and not exempt_red:
                    if step >= max_days or ci <= be_px or (m5 > 0 and ci < m5):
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
            if high_open_no_zt_rule and (not zt_now) and day_open_pct >= 5.0:
                gross += rem * (ci * sm / entry_px - 1.0)
                rem = 0.0
                break
            if tp7_full_exit and (not zt_now) and (hi >= auc_px):
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0)
                rem = 0.0
                break
            if top3_res_tp and (not zt_now) and sig_top_cnt >= 2:
                gross += rem * (ci * sm / entry_px - 1.0)
                rem = 0.0
                break
            if (not zt_now) and (step >= max_days or (m5 > 0 and ci < m5)):
                gross += rem * (ci * sm / entry_px - 1.0)
                rem = 0.0
                break
        mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)

    if rem > 0:
        gross += rem * (c[exit_local] * sm / entry_px - 1.0)
    return buy_gidx + (exit_local - buy_lidx), gross * 100.0 - friction, mtm


def sim_exit_native(st_tuple, buy_lidx: int, buy_gidx: int, entry_px: float, mode: str, sell_slip: float = 0.30, friction: float = 0.20):
    if mode == "SW3_K11":
        return sim_exit_plan_b(st_tuple, buy_lidx, buy_gidx, entry_px, sell_slip=sell_slip, friction=friction)

    o, h, l, c, ma5, ma10, ma21, is_zt, is_dt, *_ = st_tuple
    n = len(c)
    sm = max(0.95, 1.0 - sell_slip / 100.0)
    mtm = {0: c[buy_lidx] / entry_px}
    exit_local = buy_lidx
    peak_px = max(entry_px, h[buy_lidx])
    below_streak = 0
    max_hold = 15 if mode == "SMALL5" else 8

    for step in range(1, max_hold + 6):
        idx = buy_lidx + step
        if idx >= n:
            exit_local = n - 1
            break
        exit_local = idx
        oi, hi, li, ci = o[idx], h[idx], l[idx], c[idx]
        zt_now, dt_now = bool(is_zt[idx]), bool(is_dt[idx])
        peak_px = max(peak_px, hi)
        if dt_now and abs(hi - li) <= max(0.01, ci * 0.001):
            mtm[step] = ci / entry_px
            continue

        if mode == "MA5_WAVE":
            if oi <= entry_px * 0.95:
                return buy_gidx + step, (oi * sm / entry_px - 1.0) * 100.0 - friction, mtm
            if li <= entry_px * 0.95:
                return buy_gidx + step, (entry_px * 0.95 * sm / entry_px - 1.0) * 100.0 - friction, mtm
            m5 = ma5[idx] if not np.isnan(ma5[idx]) else 0.0
            if (not zt_now) and ((m5 > 0 and ci < m5) or step >= 8):
                return buy_gidx + step, (ci * sm / entry_px - 1.0) * 100.0 - friction, mtm

        elif mode == "MA10_2D":
            if oi <= entry_px * 0.935:
                return buy_gidx + step, (oi * sm / entry_px - 1.0) * 100.0 - friction, mtm
            m10 = ma10[idx] if not np.isnan(ma10[idx]) else 0.0
            below_streak = (below_streak + 1) if (m10 > 0 and ci < m10) else 0
            if (not zt_now) and hi >= entry_px * 1.10:
                return buy_gidx + step, (max(oi, entry_px * 1.10) * sm / entry_px - 1.0) * 100.0 - friction, mtm
            if (not zt_now) and (below_streak >= 2 or step >= 8):
                return buy_gidx + step, (ci * sm / entry_px - 1.0) * 100.0 - friction, mtm

        elif mode == "SMALL5":
            if oi <= entry_px * 0.95:
                return buy_gidx + step, (oi * sm / entry_px - 1.0) * 100.0 - friction, mtm
            if li <= entry_px * 0.95:
                return buy_gidx + step, (entry_px * 0.95 * sm / entry_px - 1.0) * 100.0 - friction, mtm
            trail_px = peak_px * 0.90
            if peak_px >= entry_px * 1.05 and (not zt_now) and li <= trail_px:
                ex_p = min(oi, trail_px) if oi <= trail_px else trail_px
                return buy_gidx + step, (ex_p * sm / entry_px - 1.0) * 100.0 - friction, mtm
            m21 = ma21[idx] if not np.isnan(ma21[idx]) else 0.0
            below_streak = (below_streak + 1) if (m21 > 0 and ci < m21) else 0
            if (not zt_now) and (below_streak >= 2 or step >= 15):
                return buy_gidx + step, (ci * sm / entry_px - 1.0) * 100.0 - friction, mtm

        mtm[step] = ci / entry_px

    ret = (c[exit_local] * sm / entry_px - 1.0) * 100.0 - friction
    return buy_gidx + (exit_local - buy_lidx), ret, mtm


def summarize_equity(name, all_dates, eq, rets_list):
    init_cap = 100000.0
    eq_s = pd.Series(eq, index=pd.to_datetime(all_dates))
    peaks = eq_s.cummax()
    max_dd = float(((eq_s / peaks - 1.0) * 100.0).min())
    total_ret = (eq[-1] / init_cap - 1.0) * 100.0

    eq_tr = eq_s[eq_s.index.year <= 2023]
    eq_oo = eq_s[eq_s.index.year >= 2024]
    tr_ret = (eq_tr.iloc[-1] / init_cap - 1.0) * 100.0 if len(eq_tr) else 0.0
    oo_base = eq_tr.iloc[-1] if len(eq_tr) else init_cap
    oo_ret = (eq_oo.iloc[-1] / oo_base - 1.0) * 100.0 if len(eq_oo) else 0.0

    rets = np.array(rets_list, dtype=float)
    wins = rets[rets > 0]
    losses = rets[rets <= 0]
    wr = len(wins) / len(rets) * 100.0 if len(rets) else 0.0
    avg_w = float(wins.mean()) if len(wins) else 0.0
    avg_l = float(losses.mean()) if len(losses) else 0.0
    pf = float(wins.sum()) / abs(float(losses.sum())) if len(losses) and losses.sum() < 0 else (9.99 if len(wins) else 0.0)

    yr_rets = {}
    prev_e = init_cap
    pos_yrs = 0
    for yr in sorted(eq_s.index.year.unique()):
        end_e = float(eq_s[eq_s.index.year == yr].iloc[-1])
        ry = (end_e / prev_e - 1.0) * 100.0
        yr_rets[str(yr)] = round(ry, 1)
        if ry > 0:
            pos_yrs += 1
        prev_e = end_e

    return {
        "name": name,
        "n": len(rets),
        "wr": round(wr, 1),
        "avg_wl": f"+{avg_w:.2f}/{avg_l:.2f}",
        "pf": round(pf, 2),
        "ret": round(total_ret, 1),
        "max_dd": round(max_dd, 1),
        "tr_ret": round(tr_ret, 1),
        "oos_ret": round(oo_ret, 1),
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "yr_rets": yr_rets,
    }


def run_bt_plan_b(
    all_dates,
    stock_arrays,
    main_cands,
    name: str,
    slots: int = 2,
    buy_slip: float = 0.30,
    sell_slip: float = 0.30,
    min_close_pos: float = 0.60,
    max_bias5: float = 999.0,
    max_bias10: float = 999.0,
    max_gain60: float = 999.0,
    exit_kw: dict = None,
):
    exit_kw = exit_kw or {}
    n_days = len(all_dates)
    init_cap = 100000.0
    cash = init_cap
    active = []
    rets_list = []
    eq = np.full(n_days, init_cap, dtype=np.float64)

    for t in range(n_days):
        still = []
        for pos in active:
            if t >= pos["free_at"]:
                cash += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
            else:
                still.append(pos)
        active = still

        free = slots - len(active)
        if free > 0 and t in main_cands:
            held = {p["code"] for p in active}
            p0 = []
            for cd in main_cands[t]:
                if cd["code"] in held:
                    continue
                if (cd["is_retreat"] and not cd["is_ice_break"]) or cd["is_climax3"]:
                    continue
                if cd["close_pos"] < min_close_pos:
                    continue
                if cd["bias5"] > max_bias5 or cd["bias10"] > max_bias10 or cd["gain60"] > max_gain60:
                    continue
                rank = cd["r0"] + (20.0 if cd["is_ice_break"] else 0.0)
                p0.append((cd["prio"], -rank, cd, cd["o1"] * (1.0 + buy_slip / 100.0)))
            p0.sort(key=lambda x: (x[0], x[1]))
            for _, _, cd, epx in p0:
                if free <= 0:
                    break
                alloc = cash / free
                if alloc <= 100.0:
                    break
                eg, ret, mtm = sim_exit_plan_b(
                    stock_arrays[cd["code"]],
                    cd["buy_lidx"],
                    t,
                    epx,
                    sell_slip=sell_slip,
                    **exit_kw,
                )
                eg = min(n_days - 1, eg)
                cash -= alloc
                free -= 1
                held.add(cd["code"])
                active.append({"code": cd["code"], "alloc": alloc, "bg": t, "eg": eg, "free_at": eg + 1, "ret": ret, "mtm": mtm})
                rets_list.append(ret)

        pv = 0.0
        for pos in active:
            if t >= pos["eg"]:
                pv += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
            else:
                off = t - pos["bg"]
                r = pos["mtm"].get(off)
                if r is None:
                    ks = [k for k in pos["mtm"] if k <= off]
                    r = pos["mtm"][max(ks)] if ks else 1.0
                pv += pos["alloc"] * r
        eq[t] = cash + pv

    return summarize_equity(name, all_dates, eq, rets_list)


def run_bt_standalone(
    all_dates,
    stock_arrays,
    cand_dict,
    name: str,
    exit_mode: str,
    use_e3: bool = False,
    slots: int = 2,
    buy_slip: float = 0.30,
    sell_slip: float = 0.30,
):
    n_days = len(all_dates)
    init_cap = 100000.0
    cash = init_cap
    active = []
    rets_list = []
    eq = np.full(n_days, init_cap, dtype=np.float64)

    for t in range(n_days):
        still = []
        for pos in active:
            if t >= pos["free_at"]:
                cash += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
            else:
                still.append(pos)
        active = still

        free = slots - len(active)
        if free > 0 and t in cand_dict:
            held = {p["code"] for p in active}
            p0 = []
            for cd in cand_dict[t]:
                if cd["code"] in held:
                    continue
                if use_e3 and (not cd["e3_ok"]):
                    continue
                rk = cd["score"] + (15.0 if (use_e3 and cd["is_ice_break"]) else 0.0)
                p0.append((-rk, cd, cd["o1"] * (1.0 + buy_slip / 100.0)))
            p0.sort(key=lambda x: x[0])
            for _, cd, epx in p0:
                if free <= 0:
                    break
                alloc = cash / free
                if alloc <= 100.0:
                    break
                eg, ret, mtm = sim_exit_native(
                    stock_arrays[cd["code"]],
                    cd["buy_lidx"],
                    t,
                    epx,
                    mode=exit_mode,
                    sell_slip=sell_slip,
                )
                eg = min(n_days - 1, eg)
                cash -= alloc
                free -= 1
                held.add(cd["code"])
                active.append({"code": cd["code"], "alloc": alloc, "bg": t, "eg": eg, "free_at": eg + 1, "ret": ret, "mtm": mtm})
                rets_list.append(ret)

        pv = 0.0
        for pos in active:
            if t >= pos["eg"]:
                pv += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
            else:
                off = t - pos["bg"]
                r = pos["mtm"].get(off)
                if r is None:
                    ks = [k for k in pos["mtm"] if k <= off]
                    r = pos["mtm"][max(ks)] if ks else 1.0
                pv += pos["alloc"] * r
        eq[t] = cash + pv

    return summarize_equity(name, all_dates, eq, rets_list)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault-dir", default="market_data_vault")
    ap.add_argument("--out-report", default="docs/quick_lab_6y_report.txt")
    ap.add_argument("--start-year", type=int, default=2021)
    ap.add_argument("--skip-push", action="store_true")
    args = ap.parse_args()

    t_all = time.time()
    all_dates, stock_arrays, main_cands, new_cands = load_vault_and_extract(Path(args.vault_dir), args.start_year)

    part_a_specs = [
        ("R00_📌现役方案B基准(2仓+E3+K07+K11)", dict()),
        ("R01_叠高开不封板诱多止盈(口诀3&4)", dict(exit_kw=dict(high_open_no_zt_rule=True))),
        ("R02_叠顶部三指标共振止盈(中2半/中3清)", dict(exit_kw=dict(top3_res_tp=True))),
        ("R03_叠5日乖离防追高(bias5<=7%)", dict(max_bias5=7.0)),
        ("R04_叠10日乖离防追高(bias10<=9%)", dict(max_bias10=9.0)),
        ("R05_叠高位警戒过滤(gain60<=35%)", dict(max_gain60=35.0)),
        ("R06_叠低开<-3%不翻红尾盘清(口诀1)", dict(exit_kw=dict(low_open_no_red_close_cut=True))),
        ("R07_叠低开翻红豁免持有(口诀5)", dict(exit_kw=dict(low_open_red_exempt=True))),
        ("R08_叠尾盘破5日线即清(5日线纪律)", dict(exit_kw=dict(tail_ma5_strict=True))),
        ("R09_叠10日线连2日破位止损(替代-3%)", dict(exit_kw=dict(ma10_2d_stop=True))),
        ("R10_三合一风控合体(R01+R02+R04)", dict(max_bias10=9.0, exit_kw=dict(high_open_no_zt_rule=True, top3_res_tp=True))),
        ("R11_现役方案B基准_3仓(33%)", dict(slots=3)),
        ("R12_现役方案B基准_限价0买滑(2仓)", dict(buy_slip=0.0)),
    ]
    res_a = [run_bt_plan_b(all_dates, stock_arrays, main_cands, nm, **kw) for nm, kw in part_a_specs]
    base_a = res_a[0]

    rows_a = []
    for r in res_a:
        if r["name"] == base_a["name"]:
            verdict = "📌基准"
        elif r["ret"] > base_a["ret"] and r["pf"] >= base_a["pf"] and r["oos_ret"] >= base_a["oos_ret"] and r["max_dd"] >= base_a["max_dd"] - 0.5:
            verdict = "🟢推荐落地"
        elif r["ret"] >= base_a["ret"] * 0.92 and r["max_dd"] > base_a["max_dd"] + 1.0 and r["oos_ret"] > 0:
            verdict = "🟡降回撤可选"
        else:
            verdict = "🔴否决(拖累)"
        rows_a.append({
            "风控实验组": r["name"], "笔数": r["n"], "净胜%": r["wr"], "均盈/均亏": r["avg_wl"],
            "PF": r["pf"], "6年%": r["ret"], "MaxDD%": r["max_dd"],
            "训练21-23%": r["tr_ret"], "盲测24-26%": r["oos_ret"], "正年": r["pos_yrs"],
            **r["yr_rets"], "判定": verdict,
        })
    df_a = pd.DataFrame(rows_a)

    part_b_specs = [
        ("N01_涨停5日线二波(原生MA5卖)", "N_ZT_MA5", "MA5_WAVE", False),
        ("N02_涨停5日线二波+E3(原生MA5卖)", "N_ZT_MA5", "MA5_WAVE", True),
        ("N03_涨停5日线二波+E3(SW3·K11卖)", "N_ZT_MA5", "SW3_K11", True),
        ("N04_10日线二三踩缩量低吸(MA10卖)", "N_MA10_DIP23", "MA10_2D", False),
        ("N05_10日线二三踩+E3(SW3·K11卖)", "N_MA10_DIP23", "SW3_K11", True),
        ("N06_10日线三日站稳突破(MA10卖)", "N_MA10_STAND3", "MA10_2D", False),
        ("N07_小资金五步法(13周+MACD+21线)", "N_SMALL5", "SMALL5", False),
        ("N08_小资金五步法+E3情绪总闸", "N_SMALL5", "SMALL5", True),
        ("N09_低位倍量仙人指路(原生MA5卖)", "N_XIANREN", "MA5_WAVE", False),
        ("N10_低位倍量仙人指路+E3(SW3·K11)", "N_XIANREN", "SW3_K11", True),
        ("N11_底部6种止跌反转(MA10卖)", "N_REVERSAL6", "MA10_2D", False),
        ("N12_底部6种止跌反转+E3(SW3·K11)", "N_REVERSAL6", "SW3_K11", True),
        ("N13_均线双金叉共振+E3(SW3·K11)", "N_MA_GC", "SW3_K11", True),
    ]
    res_b = [
        run_bt_standalone(all_dates, stock_arrays, new_cands[sk], nm, em, use_e3=ue)
        for nm, sk, em, ue in part_b_specs
    ]
    rows_b = []
    for r in res_b:
        pass_ok = (r["n"] >= 80 and r["pf"] >= 1.35 and r["ret"] >= 60.0 and r["tr_ret"] > 0 and r["oos_ret"] > 0 and r["max_dd"] >= -25.0)
        verdict = "🟢真金可立项" if pass_ok else ("🟡弱正待提纯" if (r["pf"] >= 1.10 and r["ret"] > 20.0 and r["oos_ret"] > 0) else "🔴伪命题/负期望")
        rows_b.append({
            "独立战法组": r["name"], "笔数": r["n"], "净胜%": r["wr"], "均盈/均亏": r["avg_wl"],
            "PF": r["pf"], "6年%": r["ret"], "MaxDD%": r["max_dd"],
            "训练21-23%": r["tr_ret"], "盲测24-26%": r["oos_ret"], "正年": r["pos_yrs"],
            **r["yr_rets"], "判定": verdict,
        })
    df_b = pd.DataFrame(rows_b)

    elapsed = time.time() - t_all
    best_a_list = [x for x in rows_a if x["判定"] in ("🟢推荐落地", "🟡降回撤可选")]
    best_b_list = [x for x in rows_b if x["判定"] in ("🟢真金可立项", "🟡弱正待提纯")]
    top_b = max(res_b, key=lambda x: x["pf"] if x["n"] >= 50 else -1)

    wx_lines = [
        "### 🔬 用户交易标准(1+2) 6年全主板盲测终审战报",
        f"> 严格双边±0.3%滑点+0.2%费 | {len(stock_arrays)}只主板 / {len(all_dates)}日 | 耗时 **{elapsed:.1f}s**",
        "",
        f"- **📌 现役方案B基准 R00**：`{base_a['n']}笔` ｜ 胜 `{base_a['wr']}%` ｜ PF `{base_a['pf']}` ｜ **6年 `{base_a['ret']:+.1f}%`** ｜ 回撤 `{base_a['max_dd']}%` ｜ 盲测 `{base_a['oos_ret']:+.1f}%`",
        f"- **🛡️ 风控增量体检**：共 `{len(best_a_list)}` 项通过增量筛选"
        + ("（" + "、".join(f"{x['风控实验组'][:12]}:{x['6年%']:+.1f}%/DD{x['MaxDD%']}%" for x in best_a_list[:3]) + "）" if best_a_list else "（其余叠加均弱于方案B基准，避免过拟合）"),
        f"- **🧪 7套新战法盲测**：通过立项/观察 `{len(best_b_list)}/13` 组；最强单组 **`{top_b['name']}`**（`{top_b['n']}笔` / 胜 `{top_b['wr']}%` / PF `{top_b['pf']}` / 6年 `{top_b['ret']:+.1f}%` / 盲测 `{top_b['oos_ret']:+.1f}%` / 回撤 `{top_b['max_dd']}%`）",
        "",
        "> 👉 完整 26 组 6 年逐年战报已同步云盘，回 Gemini 发 **「看报告」** 立即按数据拍板落地真金项！",
    ]
    wx_status = "跳过推送(--skip-push)" if args.skip_push else send_pushplus(
        f"🔬 标准文档26组6年盲测出炉：风控胜出{len(best_a_list)}项/新战法最优PF{top_b['pf']}",
        "\n".join(wx_lines),
    )

    report_lines = [
        "==============================================================================",
        "🔬 D-WatchList GitHub 6年全主板实验室 · 用户交易标准文档(1+2) 全量盲测终审战报",
        "==============================================================================",
        f"生成时间(北京) : {bj_now_str()} | 总耗时 {elapsed:.1f}s",
        f"数据区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {len(stock_arrays)}只主板",
        "统一打假约束   : 严格双边±0.3%滑点+0.20%费用(除R12限价对照) + 100%现金守恒 + 次晨腾槽 + 一字跌停顺延 + 逐日盯市MaxDD",
        f"微信推送回执   : {wx_status}",
        "",
        "【Part A：现役方案B(2仓+E3+K07+K11) × 文档风控增量 13 组盲测 PK】",
        df_a.to_string(index=False),
        "",
        "【Part B：文档 7 套独立新战法(涨停5日线/10日线/小资金五步/仙人指路/止跌反转/双金叉) 13 组盲测验真】",
        df_b.to_string(index=False),
        "",
        "【Part C：落地决策摘要（严格只落地真金，拒绝负期望与过拟合）】",
        f"- 风控增量推荐落地/可选 ({len(best_a_list)}项): " + (", ".join(x["风控实验组"] for x in best_a_list) if best_a_list else "无（现役方案B已最优，无需硬加）"),
        f"- 独立新战法过关/可观察 ({len(best_b_list)}项): " + (", ".join(f"{x['独立战法组']}(PF={x['PF']},6年={x['6年%']:+.1f}%)" for x in best_b_list) if best_b_list else "无（均未通过严苛双边滑点盲测，建议仅作辅助看盘参考）"),
    ]
    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print("\n".join(report_lines), flush=True)


if __name__ == "__main__":
    main()
