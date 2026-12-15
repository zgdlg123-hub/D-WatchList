#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ 6年全主板「真实交易压力测试 × 22组多维正交PK矩阵」独立引擎
(stress_test_6y_matrix.py · 100% 物理隔离实盘代码与账本 · 纯本地 Parquet 秒读)

核心验证维度：
1. 仓位与基准对照：2仓(50%) / 3仓(33%) / 1仓(100%) / 纯09:25竞价
2. 真实交易地狱压力测试：标准0.20%费 vs 实盘滑点(买+0.3%/卖-0.3%) vs 地狱摩擦(费0.45%+±0.5%滑点)
   vs 手动漏单30%(5种子蒙特卡洛) vs 反面教材(高开接盘+死扛不止损)
3. 纯三线单线拆解：P1首板 / P2跳空 / P3起势(P4) / P1+P2掐尖
4. 止盈卖半与止损参数优化：卖半+2.5%/+3.5%/+5.0%/不卖半，止损-2.5%/-3.0%/-4.0%
5. V2.2 行业与财务基本面叠加：剔除财报亏损 / 低估值正ROE / 小盘(<50亿) / 中大盘(>=50亿)
6. 附：2021~2026 逐年牛熊收益明细 + 6年分行业胜率红黑榜（Top 15 高频行业）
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

    merged = kdf.merge(idf, on=["code", "date"], how="left")
    merged = merged.sort_values(["code", "date"]).reset_index(drop=True)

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

    ice_dates = set()
    bp = vault_dir / "market_breadth_6y.parquet"
    if bp.exists():
        bdf = pd.read_parquet(bp)
        for row in bdf.itertuples(index=False):
            d_s = str(row.date)[:10]
            if bool(getattr(row, "is_ice_point", False)) or int(getattr(row, "dt_cnt", 0) or 0) >= 25 or float(getattr(row, "up_ratio", 50.0) or 50.0) <= 30.0:
                ice_dates.add(d_s)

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
        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)
        sig_bits = g["sig_bits"].fillna(0).to_numpy(dtype=np.int32)
        r0 = g["r0_score"].fillna(50.0).to_numpy(dtype=np.float64)
        eff_res = g["eff_res_dist"].fillna(6.0).to_numpy(dtype=np.float64)

        n = len(dates)
        pos_by_gidx = {}
        for k in range(n):
            gi = date_to_idx.get(dates[k])
            if gi is not None:
                pos_by_gidx[gi] = k

        stock_arrays[code] = (o, h, l, c, ma5, is_zt, is_dt, pos_by_gidx)

        for k in range(1, n - 1):
            bits = int(sig_bits[k])
            if (bits & 7) == 0:
                continue
            if is_st[k] or c[k] <= 0:
                continue
            d_buy = dates[k + 1]
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None:
                continue
            gi_sig = date_to_idx.get(dates[k])
            if gi_sig is not None and (gi_buy - gi_sig) > 3:
                continue

            # 四重纯首板防二板硬闸：若 T0 前一日也是涨停或涨>=9.5%，绝不允许挂 P1
            prev_pct = (c[k - 1] / c[k - 2] - 1.0) * 100.0 if (k >= 2 and c[k - 2] > 0) else 0.0
            is_2b_or_more = bool(is_zt[k - 1]) or (prev_pct >= 9.5)
            has_p1 = bool(bits & 1) and (not is_2b_or_more)
            has_p2 = bool(bits & 2)
            has_p4 = bool(bits & 4)
            has_p1p2 = bool(bits & 8) and has_p1
            is_freeze_sig = bool(bits & 32) or (dates[k] in ice_dates)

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

            res_dist = float(eff_res[k]) if not np.isnan(eff_res[k]) else 6.0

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
                    "res_dist": res_dist,
                    "has_p1": has_p1,
                    "has_p2": has_p2,
                    "has_p4": has_p4,
                    "has_p1p2": has_p1p2,
                }
            )

    print(
        f"✅ 本地6年全维度量化库加载完毕: {len(stock_arrays)} 只股票 / {len(all_dates)} 交易日 / "
        f"基本面 {len(fund_map)} 只 / 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return all_dates, date_to_idx, stock_arrays, daily_candidates, fund_map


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
    allow_pullback: bool = True,
    max_open_pct: float = 0.5,
    split_half_pct: float = 3.5,
    use_split_half: bool = True,
    close_stop_pct: float = -3.0,
    hard_nuke_pct: float = -6.5,
    max_hold_days: int = 3,
    allowed_lines=None,
    fund_filter=None,
    miss_rate: float = 0.0,
    seed: int = 42,
    collect_industry_stats: bool = False,
):
    rng = random.Random(seed)
    n_days = len(all_dates)
    init_cap = 100000.0
    cash = init_cap
    active = []
    trades = []
    equity_curve = np.full(n_days, init_cap, dtype=np.float64)
    ind_stats = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])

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
            phase1 = []

            for cd in cands:
                code = cd["code"]
                if code in held_codes:
                    continue
                if allowed_lines is not None and cd["line"] not in allowed_lines:
                    continue
                if fund_filter is not None:
                    finfo = fund_map.get(code) or {}
                    if not fund_filter(finfo):
                        continue

                op = cd["open_pct"]
                lp = cd["low_pct"]
                b_lo, b_hi = cd["b_lo"], cd["b_hi"]

                if b_lo <= op <= b_hi:
                    entry_px = cd["o1"] * (1.0 + buy_slip_pct / 100.0)
                    phase0.append((cd["prio"], -cd["r0"], cd, entry_px))
                elif allow_pullback and (b_hi < op <= max_open_pct) and (lp <= b_hi):
                    lim_px = cd["c0"] * (1.0 + b_hi / 100.0)
                    entry_px = lim_px * (1.0 + buy_slip_pct / 100.0)
                    phase1.append((cd["prio"], -cd["r0"], cd, entry_px))

            phase0.sort(key=lambda x: (x[0], x[1]))
            phase1.sort(key=lambda x: (x[0], x[1]))
            ordered = phase0 + phase1

            for _, _, cd, entry_px in ordered:
                if free_slots <= 0:
                    break
                if miss_rate > 0.0 and rng.random() < miss_rate:
                    continue
                alloc = cash / free_slots
                if alloc <= 100.0:
                    break

                st_tuple = stock_arrays[cd["code"]]
                exit_gidx, net_ret, hdays, mtm_offsets = simulate_trade_exit(
                    stock_tuple=st_tuple,
                    buy_local_idx=cd["buy_local_idx"],
                    buy_gidx=t,
                    entry_px=entry_px,
                    split_half_pct=split_half_pct,
                    close_stop_pct=close_stop_pct,
                    hard_nuke_pct=hard_nuke_pct,
                    max_hold_days=max_hold_days,
                    use_split_half=use_split_half,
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

                if collect_industry_stats:
                    ind = (fund_map.get(cd["code"]) or {}).get("industry") or "未分类"
                    rec = ind_stats[ind]
                    rec[0] += 1
                    if net_ret > 0:
                        rec[1] += 1
                        rec[3] += net_ret
                    else:
                        rec[4] += abs(net_ret)
                    rec[2] += net_ret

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
        return {"name": name, "n": 0, "ind_stats": ind_stats}

    net_rets = np.array([x[4] for x in trades], dtype=np.float64)
    gross_rets = np.array([x[5] for x in trades], dtype=np.float64)
    wins = net_rets[net_rets > 0]
    losses = net_rets[net_rets <= 0]
    net_wr = len(wins) / n_tr * 100.0
    gross_wr = float(np.sum(gross_rets > 0)) / n_tr * 100.0
    avg_win = float(np.mean(wins)) if len(wins) else 0.0
    avg_loss = float(np.mean(losses)) if len(losses) else 0.0
    rr = (avg_win / abs(avg_loss)) if avg_loss < 0 else 9.99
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
    calmar = cagr / abs(max_dd) if max_dd < -1e-4 else 99.9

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
        "rr": round(rr, 2),
        "pf": round(pf, 2),
        "total_ret": round(total_ret, 1),
        "cagr": round(cagr, 1),
        "max_dd": round(max_dd, 1),
        "calmar": round(calmar, 2),
        "max_streak": max_streak,
        "worst_month": worst_month,
        "yr_rets": yr_rets,
        "pos_yrs": pos_yrs,
        "tot_yrs": len(yr_rets),
        "ind_stats": ind_stats,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="D-WatchList 6年全主板真实交易22组压力测试与正交PK引擎")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/stress_test_6y_report.txt")
    parser.add_argument("--start-year", type=int, default=2021)
    args = parser.parse_args(argv)

    t0 = time.time()
    vdir = Path(args.vault_dir)
    all_dates, date_to_idx, stock_arrays, daily_candidates, fund_map = load_vault_all(vdir, start_year=args.start_year)

    scenarios = [
        ("S01_基准_2仓50%_标准0.2%费", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.0, sell_slip_pct=0.0, collect_industry_stats=True)),
        ("S02_稳健_3仓33%_标准0.2%费", dict(slots=3, friction_pct=0.20, buy_slip_pct=0.0, sell_slip_pct=0.0)),
        ("S03_激进_1仓100%_标准0.2%费", dict(slots=1, friction_pct=0.20, buy_slip_pct=0.0, sell_slip_pct=0.0)),
        ("S04_纯0925竞价_2仓(不接回踩)", dict(slots=2, friction_pct=0.20, allow_pullback=False)),
        ("S05_真实手动滑点_2仓(买+0.3/卖-0.3)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30)),
        ("S06_真实手动滑点_3仓(买+0.3/卖-0.3)", dict(slots=3, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30)),
        ("S07_地狱摩擦_2仓(费0.45+±0.5滑点)", dict(slots=2, friction_pct=0.45, buy_slip_pct=0.50, sell_slip_pct=0.50)),
        ("S09_反面_手痒接红开(+3%)+死扛不砍", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, max_open_pct=3.0, close_stop_pct=-9.5)),
        ("S10_单跑P1首板回踩(2仓·含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, allowed_lines={"P1", "P1P2"})),
        ("S11_单跑P2跳空强势(2仓·含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, allowed_lines={"P2", "P1P2"})),
        ("S12_单跑P3起势(2仓·含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, allowed_lines={"P3"})),
        ("S13_掐尖P1+P2双剑与P2(2仓·含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, allowed_lines={"P1P2", "P2"})),
        ("S14_快卖半+2.5%_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, split_half_pct=2.5)),
        ("S15_宽卖半+5.0%_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, split_half_pct=5.0)),
        ("S16_不卖半持满3日_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, use_split_half=False)),
        ("S17_紧止损-2.5%_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, close_stop_pct=-2.5)),
        ("S18_宽止损-4.0%_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, close_stop_pct=-4.0)),
        ("S19_剔除财报亏损股_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, fund_filter=lambda f: not bool(f.get("is_loss", False)))),
        ("S20_低估值或正ROE_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, fund_filter=lambda f: bool(f.get("is_low_val", False)) or (not np.isnan(f.get("roe", np.nan)) and float(f.get("roe", 0)) > 0))),
        ("S21_仅做小盘(<50亿)_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, fund_filter=lambda f: 0 < float(f.get("float_mv", 0)) < 50.0)),
        ("S22_仅做中大盘(>=50亿)_2仓(含滑点)", dict(slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, fund_filter=lambda f: float(f.get("float_mv", 0)) >= 50.0)),
    ]

    results = []
    ind_stats_base = None
    for s_name, kwargs in scenarios:
        res = run_scenario(s_name, all_dates, stock_arrays, daily_candidates, fund_map, **kwargs)
        results.append(res)
        if kwargs.get("collect_industry_stats"):
            ind_stats_base = res.get("ind_stats")

    mc_runs = [
        run_scenario("S08_mc", all_dates, stock_arrays, daily_candidates, fund_map, slots=2, friction_pct=0.20, buy_slip_pct=0.30, sell_slip_pct=0.30, miss_rate=0.30, seed=sd)
        for sd in (11, 22, 33, 44, 55)
    ]
    mc_valid = [r for r in mc_runs if r.get("n", 0) > 0]
    if mc_valid:
        avg_yr = {}
        for yr in sorted(mc_valid[0]["yr_rets"].keys()):
            avg_yr[yr] = round(float(np.mean([r["yr_rets"].get(yr, 0.0) for r in mc_valid])), 1)
        s08 = {
            "name": "S08_手慢漏单30%+滑点_2仓(5次均值)",
            "n": int(round(np.mean([r["n"] for r in mc_valid]))),
            "gross_wr": round(float(np.mean([r["gross_wr"] for r in mc_valid])), 1),
            "net_wr": round(float(np.mean([r["net_wr"] for r in mc_valid])), 1),
            "avg_ret": round(float(np.mean([r["avg_ret"] for r in mc_valid])), 2),
            "avg_win": round(float(np.mean([r["avg_win"] for r in mc_valid])), 2),
            "avg_loss": round(float(np.mean([r["avg_loss"] for r in mc_valid])), 2),
            "rr": round(float(np.mean([r["rr"] for r in mc_valid])), 2),
            "pf": round(float(np.mean([r["pf"] for r in mc_valid])), 2),
            "total_ret": round(float(np.mean([r["total_ret"] for r in mc_valid])), 1),
            "cagr": round(float(np.mean([r["cagr"] for r in mc_valid])), 1),
            "max_dd": round(float(np.mean([r["max_dd"] for r in mc_valid])), 1),
            "calmar": round(float(np.mean([r["calmar"] for r in mc_valid])), 2),
            "max_streak": int(max(r["max_streak"] for r in mc_valid)),
            "worst_month": min((r["worst_month"] for r in mc_valid), key=lambda x: x[1]),
            "yr_rets": avg_yr,
            "pos_yrs": sum(1 for v in avg_yr.values() if v > 0),
            "tot_yrs": len(avg_yr),
        }
        results.insert(7, s08)

    elapsed = round(time.time() - t0, 1)

    lines = [
        "========================================================================",
        "🔥 D-WatchList V47.6+ 6年全主板「真实交易压力测试 × 22组正交PK矩阵」战报",
        "========================================================================",
        f"生成时间(北京) : {bj_now_str()}",
        f"测试区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {len(stock_arrays)}只主板 | 耗时 {elapsed}s",
        "核心打假约束   : 100%现金守恒 + 14:55卖出次晨09:25腾槽(零穿越) + 一字跌停卖不出顺延 + 逐日收盘盯市MaxDD + 四重纯首板去二板",
        "",
        "【一、22组多维正交PK总榜（胜率 / 盈亏比 / 6年复利 / 盯市最大回撤 / 最长连亏）】",
        f"{'实验组别':<32} | {'笔数':>5} | {'毛胜%':>5} | {'净胜%':>5} | {'均盈/均亏':>12} | {'PF':>4} | {'6年复利%':>8} | {'年化%':>6} | {'MaxDD%':>7} | {'连亏':>3} | {'最差单月':>12} | {'正年'}",
        "-" * 136,
    ]
    for r in results:
        if r.get("n", 0) == 0:
            lines.append(f"{r['name']:<32} |     0 | (无触发成交)")
            continue
        wm_s = f"{r['worst_month'][0]}({r['worst_month'][1]:+.1f}%)"
        wl_s = f"+{r['avg_win']:.2f}/{r['avg_loss']:.2f}"
        lines.append(
            f"{r['name']:<32} | {r['n']:>5} | {r['gross_wr']:>5.1f} | {r['net_wr']:>5.1f} | {wl_s:>12} | "
            f"{r['pf']:>4.2f} | {r['total_ret']:>+8.1f} | {r['cagr']:>+6.1f} | {r['max_dd']:>7.1f} | "
            f"{r['max_streak']:>3} | {wm_s:>12} | {r['pos_yrs']}/{r['tot_yrs']}"
        )

    lines.extend(["", "【二、核心组 2021~2026 逐年牛熊复利拆解（%）】"])
    yr_cols = sorted({d[:4] for d in all_dates})
    hdr = f"{'核心实验组':<32} | " + " | ".join(f"{y:>7}" for y in yr_cols)
    lines.append(hdr)
    lines.append("-" * len(hdr))
    key_prefixes = ("S01_", "S02_", "S05_", "S06_", "S07_", "S08_", "S09_", "S10_", "S11_", "S12_", "S19_", "S20_")
    for r in results:
        if r.get("n", 0) > 0 and r["name"].startswith(key_prefixes):
            vals = " | ".join(f"{r['yr_rets'].get(y, 0.0):>+7.1f}" for y in yr_cols)
            lines.append(f"{r['name']:<32} | {vals}")

    if ind_stats_base:
        ind_rows = []
        for ind, st in ind_stats_base.items():
            cnt, w, sret, psum, nsum = st
            if cnt >= 15 and ind != "未分类":
                wr = w / cnt * 100.0
                avg_r = sret / cnt
                pf_i = psum / nsum if nsum > 0 else 9.99
                ind_rows.append((ind, cnt, wr, avg_r, pf_i))
        ind_rows.sort(key=lambda x: (-x[3], -x[2]))
        lines.extend(["", "【三、6年分行业胜率红黑榜（样本>=15笔，基于S01基准2仓真实成交）】"])
        lines.append(f"{'行业板块':<14} | {'成交笔数':>6} | {'净胜率%':>7} | {'单笔均盈%':>8} | {'盈亏因子PF':>8}")
        lines.append("-" * 58)
        for ind, cnt, wr, avg_r, pf_i in ind_rows[:12]:
            lines.append(f"{ind:<14} | {cnt:>6} | {wr:>7.1f} | {avg_r:>+8.2f} | {pf_i:>8.2f}")
        if len(ind_rows) > 12:
            lines.append("--- 后5名警示行业 ---")
            for ind, cnt, wr, avg_r, pf_i in ind_rows[-5:]:
                lines.append(f"{ind:<14} | {cnt:>6} | {wr:>7.1f} | {avg_r:>+8.2f} | {pf_i:>8.2f}")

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
        return f"净胜**{r['net_wr']}%** | 6年**{r['total_ret']:+.1f}%** | 回撤{r['max_dd']}% | 连亏{r['max_streak']}笔"

    wx_md = (
        f"### 🔥 6年真实交易 22组地狱压力测试完工 ({elapsed}s)\n\n"
        f"- **基准2仓(0.2%费)**：{_fmt('S01')}\n"
        f"- **真实手动滑点2仓(±0.3%)**：{_fmt('S05')}\n"
        f"- **地狱摩擦2仓(0.45%费+±0.5%)**：{_fmt('S07')}\n"
        f"- **手慢漏单30%+滑点2仓**：{_fmt('S08')}\n"
        f"- **反面(接红开+死扛不止损)**：{_fmt('S09')}\n"
        f"- **剔除亏损股2仓(含滑点)**：{_fmt('S19')}\n\n"
        f"> 👉 完整 22 组总榜、逐年牛熊收益与分行业红黑榜已入库 `docs/stress_test_6y_report.txt` 并发布 Release，回 Gemini 发 **「看报告」** 立即深度解读！"
    )
    send_pushplus("🔥 6年真实交易22组压力测试战报出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
