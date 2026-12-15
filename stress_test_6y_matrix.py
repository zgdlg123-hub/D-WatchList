#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ 6年全主板「三轮精测 · 视频实战心法三大因子量化验真 (24组PK矩阵)」
(stress_test_6y_matrix.py · V3.0 · 100% 物理隔离实盘代码与账本 · 纯本地 Parquet 秒读)

在二轮冠军 S04（纯09:25竞价直入带·不接盘中回踩）基础上，严格无未来函数验真 3 大实战心法：
  因子①【量线在水上 (视频2)】：T0 当日 5日均量线 > 60日均量线 (ma5_vol > ma60_vol)
       + 对照：量线在水下 (ma5_vol <= ma60_vol) / 站25日线+量线水上
  因子②【热点板块助攻 (视频1&4)】：T0 同行业非ST涨停家数 >= 2 只 (sector_zt >= 2) / >= 3 只
       + 对照：无板块助攻的孤狼票 (sector_zt <= 1)
  因子③【情绪周期节奏 (视频4)】：
       - 冰点次日破局 (前1~3日曾触发大盘冰点，T0止跌转暖)
       - 情绪高潮第3天 (连续3日普涨/高涨停情绪过热)
       - 剔除高潮第3天防接最后一棒
  因子④【两两组合 & 三因子合体 & 叠加二轮冠军(剔机械/电子器件 & 3仓稳健)】
       全部做「0滑点限价」与「±0.3%真实双边滑点」双口径对照！
"""

import argparse
import json
import os
import random
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def send_pushplus(title: str, content: str):
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        return
    for tok in [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]:
        try:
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
            with urllib.request.urlopen(req, timeout=15) as resp:
                print("[PushPlus]", resp.read().decode("utf-8", errors="replace")[:120], flush=True)
        except Exception as exc:
            print(f"[warn] 微信推送跳过: {exc}", flush=True)


def load_vault_all(vault_dir: Path, start_year: int = 2021):
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    k_files = [f for f in k_files if int(f.stem.replace("kline_", "")[:4]) >= start_year - 1]
    if not k_files:
        raise FileNotFoundError(f"在 {vault_dir} 未找到 kline_*.parquet")

    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "is_zt", "is_dt", "is_st_day"]
    kdf = pd.concat([pd.read_parquet(f, columns=k_cols) for f in k_files], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)

    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not ind_files:
        raise FileNotFoundError(f"在 {vault_dir} 未找到 indicators_*.parquet")
    ind_cols = ["code", "date", "ma5", "r0_score", "eff_res_dist", "sig_bits", "ov05", "scr", "turn_pct"]
    idf = pd.concat([pd.read_parquet(f, columns=ind_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(subset=["code", "date"], keep="last")

    # 加载基本面与行业
    fund_map = {}
    fp = vault_dir / "stock_fundamentals.parquet"
    if fp.exists():
        fdf = pd.read_parquet(fp)
        for row in fdf.to_dict(orient="records"):
            c = str(row.get("code") or "").strip()
            if c:
                fund_map[c] = {
                    "name": str(row.get("name") or c).strip(),
                    "industry": str(row.get("industry") or "").strip() or "未分类",
                    "float_mv": float(row.get("float_mv") or 0.0) if pd.notna(row.get("float_mv")) else 0.0,
                    "pe_ttm": float(row.get("pe_ttm")) if pd.notna(row.get("pe_ttm")) else np.nan,
                    "pb": float(row.get("pb")) if pd.notna(row.get("pb")) else np.nan,
                    "roe": float(row.get("roe")) if pd.notna(row.get("roe")) else np.nan,
                    "is_loss": bool(row.get("is_loss", False)),
                    "is_low_val": bool(row.get("is_low_val", False)),
                }

    # 因子②预计算：每日各真实行业(非未分类)的非ST涨停家数 (严格因果：仅用 T0 当日全市场收盘截面)
    code_to_ind = {c: v["industry"] for c, v in fund_map.items() if v.get("industry") and v["industry"] != "未分类"}
    k_zt_sub = kdf[(kdf["is_zt"].fillna(False)) & (~kdf["is_st_day"].fillna(False))][["code", "date"]].copy()
    k_zt_sub["ind"] = k_zt_sub["code"].map(code_to_ind)
    k_zt_sub = k_zt_sub[k_zt_sub["ind"].notna()]
    sector_zt_map = {}
    if not k_zt_sub.empty:
        grp_sec = k_zt_sub.groupby(["date", "ind"]).size()
        for (d_s, ind_s), cnt_v in grp_sec.items():
            sector_zt_map[(str(d_s), str(ind_s))] = int(cnt_v)

    # 因子③预计算：大盘冰点日 / 冰点后1~3日破局日 / 情绪连续3日高潮日 (严格因果：仅看 T0 及之前)
    ice_dates = set()
    post_ice_dates = set()
    climax_day3_dates = set()
    regime_stats = {"ice": 0, "post_ice": 0, "climax3": 0, "total_days": 0}
    bp = vault_dir / "market_breadth_6y.parquet"
    if bp.exists():
        bdf = pd.read_parquet(bp).copy()
        bdf["date"] = bdf["date"].astype(str).str.slice(0, 10)
        bdf = bdf.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
        b_dates = bdf["date"].tolist()
        b_dt = bdf["dt_cnt"].fillna(0).to_numpy(dtype=int) if "dt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        b_zt = bdf["zt_cnt"].fillna(0).to_numpy(dtype=int) if "zt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        b_up = bdf["up_ratio"].fillna(50.0).to_numpy(dtype=float) if "up_ratio" in bdf.columns else np.full(len(bdf), 50.0)
        b_ice_col = bdf["is_ice_point"].fillna(False).to_numpy(dtype=bool) if "is_ice_point" in bdf.columns else np.zeros(len(bdf), dtype=bool)

        is_ice_arr = b_ice_col | (b_dt >= 25) | (b_up <= 30.0)
        # 情绪暖热日：上涨占比>=55% 或 主板涨停>=50家，且跌停<=10家
        is_hot_arr = ((b_up >= 55.0) | (b_zt >= 50)) & (b_dt <= 10)
        hot_streak = 0
        for i, d_s in enumerate(b_dates):
            if is_ice_arr[i]:
                ice_dates.add(d_s)
            else:
                # 冰点后1~3个交易日内止跌转暖（当日非冰点且涨比>35%）
                prev_win = is_ice_arr[max(0, i - 3):i]
                if len(prev_win) > 0 and bool(np.any(prev_win)) and b_up[i] > 35.0:
                    post_ice_dates.add(d_s)

            if is_hot_arr[i]:
                hot_streak += 1
            else:
                hot_streak = 0
            if hot_streak >= 3:
                climax_day3_dates.add(d_s)

            if d_s >= f"{start_year}-01-01":
                regime_stats["total_days"] += 1
                if d_s in ice_dates:
                    regime_stats["ice"] += 1
                if d_s in post_ice_dates:
                    regime_stats["post_ice"] += 1
                if d_s in climax_day3_dates:
                    regime_stats["climax3"] += 1

    merged = kdf.merge(idf, on=["code", "date"], how="left")
    merged = merged.sort_values(["code", "date"]).reset_index(drop=True)

    all_dates = sorted(d for d in merged["date"].unique().tolist() if d >= f"{start_year}-01-01")
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    weekday_by_idx = [datetime.strptime(d, "%Y-%m-%d").isoweekday() for d in all_dates]

    stock_arrays = {}
    daily_candidates = defaultdict(list)

    for code, g in merged.groupby("code", sort=False):
        dates = g["date"].to_numpy()
        o = g["open_qfq"].to_numpy(dtype=np.float64)
        h = g["high_qfq"].to_numpy(dtype=np.float64)
        l = g["low_qfq"].to_numpy(dtype=np.float64)
        c = g["close_qfq"].to_numpy(dtype=np.float64)
        v = g["vol"].fillna(0.0).to_numpy(dtype=np.float64)
        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)
        sig_bits = g["sig_bits"].fillna(0).to_numpy(dtype=np.int32)
        r0 = g["r0_score"].fillna(50.0).to_numpy(dtype=np.float64)
        eff_res = g["eff_res_dist"].fillna(6.0).to_numpy(dtype=np.float64)

        # 因子①预计算（严格因果）：5日均量线、60日均量线、25日均价线
        v_s = pd.Series(v)
        c_s = pd.Series(c)
        ma5_vol = v_s.rolling(5, min_periods=5).mean().to_numpy(dtype=np.float64)
        ma60_vol = v_s.rolling(60, min_periods=30).mean().to_numpy(dtype=np.float64)
        ma25_close = c_s.rolling(25, min_periods=20).mean().to_numpy(dtype=np.float64)

        n = len(dates)
        pos_by_gidx = {}
        for k in range(n):
            gi = date_to_idx.get(dates[k])
            if gi is not None:
                pos_by_gidx[gi] = k

        stock_arrays[code] = (o, h, l, c, ma5, is_zt, is_dt, pos_by_gidx)
        ind_name = code_to_ind.get(code, "未分类")

        for k in range(1, n - 1):
            bits = int(sig_bits[k])
            if (bits & 7) == 0:
                continue
            if is_st[k] or c[k] <= 0:
                continue
            d_sig = str(dates[k])
            d_buy = str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None:
                continue
            gi_sig = date_to_idx.get(d_sig)
            if gi_sig is not None and (gi_buy - gi_sig) > 3:
                continue

            # 四重纯首板防二板硬闸
            prev_pct = (c[k - 1] / c[k - 2] - 1.0) * 100.0 if (k >= 2 and c[k - 2] > 0) else 0.0
            is_2b_or_more = bool(is_zt[k - 1]) or (prev_pct >= 9.5)
            has_p1 = bool(bits & 1) and (not is_2b_or_more)
            has_p2 = bool(bits & 2)
            has_p4 = bool(bits & 4)
            has_p1p2 = bool(bits & 8) and has_p1
            is_freeze_sig = bool(bits & 32) or (d_sig in ice_dates)

            if not (has_p1 or has_p2 or has_p4):
                continue

            c0 = c[k]
            o1, h1, l1, c1 = o[k + 1], h[k + 1], l[k + 1], c[k + 1]
            if o1 <= 0 or c1 <= 0:
                continue
            if abs(h1 - l1) <= max(0.01, c1 * 0.001) and (is_zt[k + 1] or is_dt[k + 1]):
                continue

            open_pct = (o1 / c0 - 1.0) * 100.0
            low_pct = (l1 / c0 - 1.0) * 100.0
            wd_buy = weekday_by_idx[gi_buy]

            elig_lines = []
            if has_p2 and wd_buy in (2, 3, 4, 5):
                elig_lines.append(("P2", 1, -3.5, 0.0))
            if has_p4 and (not is_freeze_sig):
                elig_lines.append(("P3", 2, -3.5, -1.0))
            if has_p1 and wd_buy in (1, 2, 3, 4):
                elig_lines.append(("P1", 3, -2.5, -1.0))

            if not elig_lines:
                continue

            if has_p1p2 and wd_buy in (1, 2, 3, 4):
                line_name, prio, b_lo, b_hi = "P1P2", 0, -2.5, -1.0
            else:
                line_name, prio, b_lo, b_hi = elig_lines[0]

            vol_above = bool((not np.isnan(ma5_vol[k])) and (not np.isnan(ma60_vol[k])) and (ma60_vol[k] > 0) and (ma5_vol[k] > ma60_vol[k]))
            above_ma25 = bool((not np.isnan(ma25_close[k])) and (c0 >= ma25_close[k]))
            sec_zt = sector_zt_map.get((d_sig, ind_name), 0) if ind_name != "未分类" else 0
            is_post_ice = d_sig in post_ice_dates
            is_climax3 = d_sig in climax_day3_dates

            daily_candidates[gi_buy].append(
                {
                    "code": code,
                    "buy_local_idx": k + 1,
                    "buy_gidx": gi_buy,
                    "line": line_name,
                    "prio": prio,
                    "r0": float(r0[k]),
                    "c0": c0,
                    "o1": o1,
                    "l1": l1,
                    "open_pct": open_pct,
                    "low_pct": low_pct,
                    "b_lo": b_lo,
                    "b_hi": b_hi,
                    "industry": ind_name,
                    "vol_above": vol_above,
                    "above_ma25": above_ma25,
                    "sec_zt": sec_zt,
                    "is_post_ice": is_post_ice,
                    "is_climax3": is_climax3,
                }
            )

    print(
        f"✅ 本地6年库加载完毕: {len(stock_arrays)} 只主板 / {len(all_dates)} 交易日 / "
        f"情绪天数[冰点={regime_stats['ice']}, 冰点后破局={regime_stats['post_ice']}, 高潮第3天={regime_stats['climax3']}] / "
        f"耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return all_dates, stock_arrays, daily_candidates, fund_map, regime_stats


def simulate_trade_exit(
    stock_tuple,
    buy_local_idx: int,
    buy_gidx: int,
    entry_px: float,
    split_half_pct: float = 3.5,
    close_stop_pct: float = -3.0,
    hard_nuke_pct: float = -6.5,
    max_hold_days: int = 3,
    use_split_half: bool = True,
    friction_pct: float = 0.20,
    sell_slip_pct: float = 0.0,
):
    """真实 T+1 卖出仿真（含一字跌停卖不出顺延 + 卖半保本 + 顺5日线 + 尾盘止损 + 核按钮）"""
    o, h, l, c, ma5, is_zt, is_dt, pos_by_gidx = stock_tuple
    n = len(c)
    rem_ratio = 1.0
    realized_gross = 0.0
    half_sold = False
    be_px = entry_px * 1.003
    auc_tp_px = entry_px * 1.07
    split_px = entry_px * (1.0 + split_half_pct / 100.0)
    nuke_px = entry_px * (1.0 + hard_nuke_pct / 100.0)
    stop_px = entry_px * (1.0 + close_stop_pct / 100.0)
    slip_mult = max(0.95, 1.0 - sell_slip_pct / 100.0)

    mtm_offsets = {0: c[buy_local_idx] / entry_px}
    hold_days = 0
    exit_local = buy_local_idx
    max_ext = max(max_hold_days + 5, 8)

    for step in range(1, max_ext + 1):
        idx = buy_local_idx + step
        if idx >= n:
            sell_px = c[n - 1] * slip_mult
            realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
            rem_ratio = 0.0
            exit_local = n - 1
            hold_days = max(1, step - 1)
            break

        hold_days = step
        exit_local = idx
        oi, hi, li, ci = o[idx], h[idx], l[idx], c[idx]
        m5 = ma5[idx] if not np.isnan(ma5[idx]) else 0.0
        zt_now = bool(is_zt[idx])
        dt_now = bool(is_dt[idx])
        oneword_dt = dt_now and (abs(hi - li) <= max(0.01, ci * 0.001))

        if oneword_dt:
            mtm_offsets[step] = 1.0 + realized_gross + rem_ratio * (ci / entry_px - 1.0)
            continue

        if not half_sold:
            if oi <= nuke_px:
                sell_px = oi * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if li <= nuke_px and oi < split_px:
                sell_px = nuke_px * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break

            if oi >= auc_tp_px:
                if not use_split_half:
                    sell_px = oi * slip_mult
                    realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.0
                    break
                else:
                    sell_px = oi * slip_mult
                    realized_gross += 0.5 * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.5
                    half_sold = True

            if (not half_sold) and use_split_half and hi >= split_px:
                exec_px = max(oi, split_px) * slip_mult
                realized_gross += 0.5 * (exec_px / entry_px - 1.0)
                rem_ratio = 0.5
                half_sold = True

            if not half_sold:
                if (not zt_now) and (ci <= stop_px or step >= max_hold_days):
                    sell_px = ci * slip_mult
                    realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.0
                    break
            else:
                if (not zt_now) and (step >= max_hold_days or ci <= be_px or (m5 > 0 and ci < m5)):
                    sell_px = ci * slip_mult
                    realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.0
                    break
        else:
            if oi <= be_px:
                sell_px = oi * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if li <= be_px:
                sell_px = be_px * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if (not zt_now) and (step >= max_hold_days or (m5 > 0 and ci < m5)):
                sell_px = ci * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break

        mtm_offsets[step] = 1.0 + realized_gross + rem_ratio * (ci / entry_px - 1.0)

    if rem_ratio > 0:
        sell_px = c[exit_local] * slip_mult
        realized_gross += rem_ratio * (sell_px / entry_px - 1.0)

    net_ret_pct = realized_gross * 100.0 - friction_pct
    exit_gidx = buy_gidx + (exit_local - buy_local_idx)
    return exit_gidx, net_ret_pct, max(1, hold_days), mtm_offsets


def run_scenario(
    name: str,
    all_dates: list,
    stock_arrays: dict,
    daily_candidates: dict,
    fund_map: dict,
    slots: int = 2,
    friction_pct: float = 0.20,
    buy_slip_pct: float = 0.0,
    sell_slip_pct: float = 0.0,
    cand_filter=None,
    priority_boost=None,
):
    n_days = len(all_dates)
    init_cap = 100000.0
    cash = init_cap
    active = []
    trades = []
    equity_curve = np.full(n_days, init_cap, dtype=np.float64)

    for t in range(n_days):
        still_active = []
        for pos in active:
            if t >= pos["free_at"]:
                cash += pos["alloc"] * (1.0 + pos["net_ret_pct"] / 100.0)
            else:
                still_active.append(pos)
        active = still_active

        free_slots = slots - len(active)
        if free_slots > 0 and t in daily_candidates:
            cands = daily_candidates[t]
            held_codes = {p["code"] for p in active}
            phase0 = []

            for cd in cands:
                code = cd["code"]
                if code in held_codes:
                    continue
                if cand_filter is not None and (not cand_filter(cd)):
                    continue

                op = cd["open_pct"]
                b_lo, b_hi = cd["b_lo"], cd["b_hi"]
                # 严格纯 09:25 竞价直入带（不接盘中回踩）
                if b_lo <= op <= b_hi:
                    entry_px = cd["o1"] * (1.0 + buy_slip_pct / 100.0)
                    boost = priority_boost(cd) if priority_boost is not None else 0
                    phase0.append((boost, cd["prio"], -cd["r0"], cd, entry_px))

            phase0.sort(key=lambda x: (x[0], x[1], x[2]))

            for _, _, _, cd, entry_px in phase0:
                if free_slots <= 0:
                    break
                alloc = cash / free_slots
                if alloc <= 100.0:
                    break

                st_tuple = stock_arrays[cd["code"]]
                exit_gidx, net_ret, hdays, mtm_offsets = simulate_trade_exit(
                    stock_tuple=st_tuple,
                    buy_local_idx=cd["buy_local_idx"],
                    buy_gidx=t,
                    entry_px=entry_px,
                    friction_pct=friction_pct,
                    sell_slip_pct=sell_slip_pct,
                )
                exit_gidx = min(n_days - 1, exit_gidx)
                cash -= alloc
                free_slots -= 1
                held_codes.add(cd["code"])
                active.append(
                    {
                        "code": cd["code"],
                        "alloc": alloc,
                        "buy_gidx": t,
                        "exit_gidx": exit_gidx,
                        "free_at": exit_gidx + 1,
                        "net_ret_pct": net_ret,
                        "mtm_offsets": mtm_offsets,
                    }
                )
                gross_ret = net_ret + friction_pct
                trades.append((all_dates[t], all_dates[exit_gidx], cd["code"], cd["line"], net_ret, gross_ret, hdays))

        pos_val = 0.0
        for pos in active:
            if t >= pos["exit_gidx"]:
                pos_val += pos["alloc"] * (1.0 + pos["net_ret_pct"] / 100.0)
            else:
                off = t - pos["buy_gidx"]
                ratio = pos["mtm_offsets"].get(off)
                if ratio is None:
                    prev_keys = [k for k in pos["mtm_offsets"].keys() if k <= off]
                    ratio = pos["mtm_offsets"][max(prev_keys)] if prev_keys else 1.0
                pos_val += pos["alloc"] * ratio
        equity_curve[t] = cash + pos_val

    n_tr = len(trades)
    if n_tr == 0:
        return {"name": name, "n": 0}

    net_rets = np.array([x[4] for x in trades], dtype=np.float64)
    gross_rets = np.array([x[5] for x in trades], dtype=np.float64)
    wins = net_rets[net_rets > 0]
    losses = net_rets[net_rets <= 0]
    net_wr = len(wins) / n_tr * 100.0
    gross_wr = float(np.sum(gross_rets > 0)) / n_tr * 100.0
    avg_win = float(np.mean(wins)) if len(wins) else 0.0
    avg_loss = float(np.mean(losses)) if len(losses) else 0.0
    pf = (float(np.sum(wins)) / abs(float(np.sum(losses)))) if np.sum(losses) < 0 else 9.99

    max_streak = 0
    cur_streak = 0
    for r in net_rets:
        if r <= 0:
            cur_streak += 1
            if cur_streak > max_streak:
                max_streak = cur_streak
        else:
            cur_streak = 0

    peaks = np.maximum.accumulate(equity_curve)
    dds = (equity_curve / np.maximum(peaks, 1e-6) - 1.0) * 100.0
    max_dd = float(np.min(dds))
    total_ret = (equity_curve[-1] / init_cap - 1.0) * 100.0
    years_span = max(1.0, len(all_dates) / 243.0)
    cagr = ((equity_curve[-1] / init_cap) ** (1.0 / years_span) - 1.0) * 100.0

    eq_s = pd.Series(equity_curve, index=all_dates)
    yr_rets = {}
    prev_eq = init_cap
    pos_yrs = 0
    for yr in sorted({d[:4] for d in all_dates}):
        sub = eq_s[eq_s.index.str.startswith(yr)]
        if len(sub) == 0:
            continue
        end_eq = float(sub.iloc[-1])
        r_yr = (end_eq / prev_eq - 1.0) * 100.0
        yr_rets[yr] = round(r_yr, 1)
        if r_yr > 0:
            pos_yrs += 1
        prev_eq = end_eq

    m_prev = init_cap
    worst_month = ("", 0.0)
    for ym in sorted({d[:7] for d in all_dates}):
        sub = eq_s[eq_s.index.str.startswith(ym)]
        if len(sub) == 0:
            continue
        m_end = float(sub.iloc[-1])
        mr = (m_end / m_prev - 1.0) * 100.0
        if mr < worst_month[1]:
            worst_month = (ym, round(mr, 2))
        m_prev = m_end

    return {
        "name": name,
        "n": n_tr,
        "gross_wr": round(gross_wr, 1),
        "net_wr": round(net_wr, 1),
        "avg_ret": round(float(np.mean(net_rets)), 2),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "pf": round(pf, 2),
        "total_ret": round(total_ret, 1),
        "cagr": round(cagr, 1),
        "max_dd": round(max_dd, 1),
        "max_streak": max_streak,
        "worst_month": worst_month,
        "yr_rets": yr_rets,
        "pos_yrs": pos_yrs,
        "tot_yrs": len(yr_rets),
    }


def _not_weak_ind(cd: dict) -> bool:
    ind = str(cd.get("industry") or "")
    return ("机械" not in ind) and ("电子器件" not in ind)


def main(argv=None):
    parser = argparse.ArgumentParser(description="D-WatchList 三轮精测 · S04纯竞价×三大视频因子24组量化验真")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/stress_test_6y_report.txt")
    parser.add_argument("--start-year", type=int, default=2021)
    args = parser.parse_args(argv)

    t0 = time.time()
    vdir = Path(args.vault_dir)
    all_dates, stock_arrays, daily_candidates, fund_map, regime_stats = load_vault_all(vdir, start_year=args.start_year)

    scenarios = [
        # 基准对照组
        ("T01_S04基准_2仓(0滑限价)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0)),
        ("T02_S04基准_2仓(±0.3%双边滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30)),
        ("T03_S04基准_3仓(0滑限价)", dict(slots=3, buy_slip_pct=0.0, sell_slip_pct=0.0)),
        ("T04_S04基准_3仓(±0.3%双边滑)", dict(slots=3, buy_slip_pct=0.30, sell_slip_pct=0.30)),

        # 因子①：视频2「量线在水上 (5日均量 > 60日均量)」vs「量线在水下(反面)」
        ("T05_①量线水上(MA5V>MA60V·0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: cd["vol_above"])),
        ("T06_①量线水上(MA5V>MA60V·±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"])),
        ("T07_①反面_量线水下(MA5V<=60V·0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: not cd["vol_above"])),
        ("T08_①量线水上+站25日线(±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"] and cd["above_ma25"])),

        # 因子②：视频1&4「热点板块助攻 (同行业当日涨停>=2只)」vs「孤狼票(<=1只)」
        ("T09_②热点板块(同业涨停>=2·0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: cd["sec_zt"] >= 2)),
        ("T10_②热点板块(同业涨停>=2·±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["sec_zt"] >= 2)),
        ("T11_②强热点(同业涨停>=3·±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["sec_zt"] >= 3)),
        ("T12_②对照_孤狼票(同业涨停<=1·0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: cd["sec_zt"] <= 1)),
        ("T13_②软优先_热点>=2置顶不强删(±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, priority_boost=lambda cd: 0 if cd["sec_zt"] >= 2 else 1)),

        # 因子③：视频4「情绪周期：冰点次日破局 vs 情绪高潮第3天」
        ("T14_③仅做冰点后1~3日破局(0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: cd["is_post_ice"])),
        ("T15_③仅做冰点后1~3日破局(±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["is_post_ice"])),
        ("T16_③反面_仅做情绪高潮第3天(0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: cd["is_climax3"])),
        ("T17_③剔除高潮第3天防接棒(0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: not cd["is_climax3"])),
        ("T18_③剔除高潮第3天防接棒(±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: not cd["is_climax3"])),

        # 因子④：多因子正交组合 & 叠加二轮冠军(剔机械/电子器件 & 3仓)
        ("T19_组合①+②(量水上+热点>=2·0滑)", dict(slots=2, buy_slip_pct=0.0, sell_slip_pct=0.0, cand_filter=lambda cd: cd["vol_above"] and cd["sec_zt"] >= 2)),
        ("T20_组合①+②(量水上+热点>=2·±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"] and cd["sec_zt"] >= 2)),
        ("T21_组合①+③(量水上+剔高潮3·±0.3滑)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"] and (not cd["is_climax3"]))),
        ("T22_三合体①+②+③(水上+热点+剔高潮·±0.3)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"] and cd["sec_zt"] >= 2 and (not cd["is_climax3"]))),
        ("T23_终极2仓(量水上+剔高潮+剔机械电件·±0.3)", dict(slots=2, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"] and (not cd["is_climax3"]) and _not_weak_ind(cd))),
        ("T24_终极3仓(量水上+剔高潮+剔机械电件·±0.3)", dict(slots=3, buy_slip_pct=0.30, sell_slip_pct=0.30, cand_filter=lambda cd: cd["vol_above"] and (not cd["is_climax3"]) and _not_weak_ind(cd))),
    ]

    results = []
    for s_name, kwargs in scenarios:
        res = run_scenario(s_name, all_dates, stock_arrays, daily_candidates, fund_map, **kwargs)
        results.append(res)

    elapsed = round(time.time() - t0, 1)

    lines = [
        "========================================================================",
        "🔬 D-WatchList V47.6+ 三轮精测 · 视频心法三大因子 × S04纯竞价 24组PK战报",
        "========================================================================",
        f"生成时间(北京) : {bj_now_str()}",
        f"测试区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {len(stock_arrays)}只主板 | 耗时 {elapsed}s",
        f"情绪周期分布   : 冰点日={regime_stats['ice']}天 | 冰点后1~3日破局={regime_stats['post_ice']}天 | 情绪高潮第3天+={regime_stats['climax3']}天",
        "核心打假约束   : 严格纯09:25竞价直入带(零盘中回踩) + 100%现金守恒 + 次晨腾槽 + 一字跌停顺延 + 逐日盯市MaxDD + 四重纯首板",
        "",
        "【一、24组三大视频因子量化验真总榜（胜率 / 均盈均亏 / PF / 6年复利 / 盯市MaxDD / 连亏）】",
        f"{'实验组别':<38} | {'笔数':>5} | {'毛胜%':>5} | {'净胜%':>5} | {'均盈/均亏':>12} | {'PF':>4} | {'6年复利%':>8} | {'年化%':>6} | {'MaxDD%':>7} | {'连亏':>3} | {'最差单月':>12} | {'正年'}",
        "-" * 142,
    ]
    for r in results:
        if r.get("n", 0) == 0:
            lines.append(f"{r['name']:<38} |     0 | (无触发成交)")
            continue
        wm_s = f"{r['worst_month'][0]}({r['worst_month'][1]:+.1f}%)"
        wl_s = f"+{r['avg_win']:.2f}/{r['avg_loss']:.2f}"
        lines.append(
            f"{r['name']:<38} | {r['n']:>5} | {r['gross_wr']:>5.1f} | {r['net_wr']:>5.1f} | {wl_s:>12} | "
            f"{r['pf']:>4.2f} | {r['total_ret']:>+8.1f} | {r['cagr']:>+6.1f} | {r['max_dd']:>7.1f} | "
            f"{r['max_streak']:>3} | {wm_s:>12} | {r['pos_yrs']}/{r['tot_yrs']}"
        )

    lines.extend(["", "【二、全 24 组 2021~2026 逐年牛熊复利拆解（%）】"])
    yr_cols = sorted({d[:4] for d in all_dates})
    hdr = f"{'实验组别':<38} | " + " | ".join(f"{y:>7}" for y in yr_cols)
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for r in results:
        if r.get("n", 0) > 0:
            vals = " | ".join(f"{r['yr_rets'].get(y, 0.0):>+7.1f}" for y in yr_cols)
            lines.append(f"{r['name']:<38} | {vals}")

    report_text = "\n".join(lines) + "\n"
    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(report_text, encoding="utf-8")
    print(report_text, flush=True)

    by_pref = {r["name"][:3]: r for r in results if r.get("n", 0) > 0}
    def _fmt(k):
        r = by_pref.get(k)
        if not r:
            return "无数据"
        return f"笔{r['n']} 净胜**{r['net_wr']}%** | PF {r['pf']} | 6年**{r['total_ret']:+.1f}%** | 回撤{r['max_dd']}%"

    wx_md = (
        f"### 🔬 三轮精测 · 视频心法三大因子 24组验真出炉 ({elapsed}s)\n\n"
        f"- **基准 S04 2仓(±0.3滑)**：{_fmt('T02')}\n"
        f"- **① 量线水上(±0.3滑)**：{_fmt('T06')}\n"
        f"- **② 热点板块>=2(±0.3滑)**：{_fmt('T10')}\n"
        f"- **③ 冰点破局(±0.3滑)**：{_fmt('T15')}\n"
        f"- **③ 剔高潮第3天(±0.3滑)**：{_fmt('T18')}\n"
        f"- **组合①+②(±0.3滑)**：{_fmt('T20')}\n"
        f"- **终极2仓(量水上+剔高潮+剔弱行业)**：{_fmt('T23')}\n"
        f"- **终极3仓(量水上+剔高潮+剔弱行业)**：{_fmt('T24')}\n\n"
        f"> 👉 完整 24 组总榜与 2021~2026 逐年牛熊拆解已入库 `docs/stress_test_6y_report.txt`，回 Gemini 发 **「看报告」** 立即深度解读！"
    )
    send_pushplus("🔬 三轮精测：视频三大因子24组验真出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
