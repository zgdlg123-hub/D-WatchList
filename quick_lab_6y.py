#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ · GitHub 全自动 6 年量化实验室 (quick_lab_6y.py)
零手工操作：推送即自动直读云端 V2.2 6 年全主板 Parquet 库，完成样本外盲测、参数高原检验、
剔除样本验尸与 50 次蒙特卡洛压测，自动落盘战报并直推微信 PushPlus。

本期任务：K07(T0强收盘) × K11(低开<-3%破开盘提前砍 + 机械挂+7%全清) 合体终审（100% 严格因果零未来函数）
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
                    {
                        "token": tok,
                        "title": title[:95],
                        "content": content,
                        "template": "markdown",
                    },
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


def load_vault(vault_dir: Path, start_year: int = 2021):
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
    ind_cols = ["code", "date", "ma5", "ma20", "ma60", "r0_score", "eff_res_dist", "sig_bits", "ov05", "scr", "turn_pct"]
    idf = pd.concat([pd.read_parquet(f, columns=ind_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(subset=["code", "date"], keep="last")

    merged = kdf.merge(idf, on=["code", "date"], how="left").sort_values(["code", "date"]).reset_index(drop=True)

    fund_map = {}
    fp = vault_dir / "stock_fundamentals.parquet"
    if fp.exists():
        for row in pd.read_parquet(fp).to_dict(orient="records"):
            c = str(row.get("code") or "").strip()
            if c:
                fund_map[c] = {
                    "name": str(row.get("name") or c).strip(),
                    "industry": str(row.get("industry") or "").strip() or "未分类",
                    "float_mv": float(row.get("float_mv") or 0.0) if pd.notna(row.get("float_mv")) else 0.0,
                    "is_loss": bool(row.get("is_loss", False)),
                }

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
                "regime": "ICE_BREAK" if is_ice_break else ("RETREAT" if is_retreat else ("CLIMAX3" if is_climax3 else "NORMAL")),
            }

    all_dates = sorted(d for d in merged["date"].unique().tolist() if d >= f"{start_year}-01-01")
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    wd_by_idx = [datetime.strptime(d, "%Y-%m-%d").isoweekday() for d in all_dates]

    stock_arrays = {}
    daily_cands = defaultdict(list)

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
        ov05 = g["ov05"].fillna(10.0).to_numpy(dtype=np.float64)
        turn = g["turn_pct"].fillna(4.0).to_numpy(dtype=np.float64)

        stock_arrays[code] = (o, h, l, c, ma5, is_zt, is_dt)
        finfo = fund_map.get(code) or {}
        ind = str(finfo.get("industry") or "未分类")
        name = str(finfo.get("name") or code)
        not_weak_ind = ("机械" not in ind) and ("电子器件" not in ind)

        n = len(dates)
        for k in range(2, n - 1):
            bits = int(sig_bits[k])
            if (bits & 7) == 0 or is_st[k] or c[k] <= 0:
                continue
            d_sig, d_buy = str(dates[k]), str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None:
                continue
            gi_sig = date_to_idx.get(d_sig)
            if gi_sig is not None and (gi_buy - gi_sig) > 3:
                continue

            o1, h1, l1, c1 = o[k + 1], h[k + 1], l[k + 1], c[k + 1]
            if o1 <= 0 or c1 <= 0:
                continue
            if abs(h1 - l1) <= max(0.01, c1 * 0.001) and (is_zt[k + 1] or is_dt[k + 1]):
                continue

            c0 = c[k]
            open_pct = (o1 / c0 - 1.0) * 100.0
            wd = wd_by_idx[gi_buy]
            sent = sent_map.get(d_sig) or {"is_ice": False, "is_retreat": False, "is_climax3": False, "is_ice_break": False, "regime": "NORMAL"}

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
            if not elig:
                continue

            if has_p1p2 and wd in (1, 2, 3, 4):
                line_name, prio, b_lo, b_hi = "P1P2", 0, -2.5, -1.0
            else:
                line_name, prio, b_lo, b_hi = elig[0]

            close_pos = (c0 - l[k]) / max(h[k] - l[k], 0.01)
            daily_cands[gi_buy].append(
                {
                    "code": code,
                    "name": name,
                    "industry": ind,
                    "not_weak_ind": not_weak_ind,
                    "buy_local_idx": k + 1,
                    "buy_gidx": gi_buy,
                    "line": line_name,
                    "prio": prio,
                    "r0": float(r0[k]),
                    "ov05": float(ov05[k]),
                    "turn": float(turn[k]),
                    "c0": c0,
                    "o1": o1,
                    "open_pct": open_pct,
                    "b_lo": b_lo,
                    "b_hi": b_hi,
                    "in_band": bool(b_lo <= open_pct <= b_hi),
                    "close_pos": close_pos,
                    "is_retreat": sent["is_retreat"],
                    "is_climax3": sent["is_climax3"],
                    "is_ice_break": sent["is_ice_break"],
                    "regime": sent["regime"],
                }
            )

    print(f"✅ 本地库加载完成: {len(stock_arrays)}只主板 / {len(all_dates)}交易日 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return all_dates, stock_arrays, daily_cands


def sim_exit_sw3(
    st_tuple,
    buy_lidx,
    buy_gidx,
    entry_px,
    split_half=3.5,
    stop_pct=-3.0,
    nuke_pct=-6.5,
    max_days=3,
    friction=0.20,
    sell_slip=0.30,
    early_low_open_cut=False,
    tp7_full_exit=False,
):
    o, h, l, c, ma5, is_zt, is_dt = st_tuple
    n = len(c)
    rem, gross, half_sold = 1.0, 0.0, False
    be_px = entry_px * 1.003
    auc_px = entry_px * 1.07
    sp_px = entry_px * (1.0 + split_half / 100.0)
    nk_px = entry_px * (1.0 + nuke_pct / 100.0)
    st_px = entry_px * (1.0 + stop_pct / 100.0)
    sm = max(0.95, 1.0 - sell_slip / 100.0)

    mtm = {0: c[buy_lidx] / entry_px}
    exit_local = buy_lidx
    for step in range(1, max(max_days + 6, 12)):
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
                gross += rem * (oi * sm / entry_px - 1.0)
                rem = 0.0
                break
            # 100% 因果零未来：低开超-3%且盘中跌破开盘价-0.5%立刻砍
            if early_low_open_cut and (oi <= entry_px * 0.970) and (li <= oi * 0.995):
                gross += rem * (oi * 0.995 * sm / entry_px - 1.0)
                rem = 0.0
                break
            if li <= nk_px and oi < sp_px:
                gross += rem * (nk_px * sm / entry_px - 1.0)
                rem = 0.0
                break
            # 100% 因果零未来：机械挂单+7%全仓止盈
            if tp7_full_exit and (hi >= auc_px):
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0)
                rem = 0.0
                break

            if oi >= auc_px:
                gross += 0.5 * (oi * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True
            if (not half_sold) and hi >= sp_px:
                gross += 0.5 * (max(oi, sp_px) * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True

            if not half_sold:
                if (not zt_now) and (ci <= st_px or step >= max_days):
                    gross += rem * (ci * sm / entry_px - 1.0)
                    rem = 0.0
                    break
            else:
                if (not zt_now) and (step >= max_days or ci <= be_px or (m5 > 0 and ci < m5)):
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
            if tp7_full_exit and (hi >= auc_px):
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0)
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


def run_bt(
    all_dates,
    stock_arrays,
    daily_cands,
    name="策略",
    slots=2,
    buy_slip=0.30,
    sell_slip=0.30,
    friction=0.20,
    emotion_mode="E3",
    drop_weak_ind=False,
    r0_min=0.0,
    ov05_max=999.0,
    min_close_pos=0.0,
    early_low_open_cut=False,
    tp7_full_exit=False,
    miss_rate=0.0,
    seed=42,
):
    rng = random.Random(seed)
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
        if free > 0 and t in daily_cands:
            held = {p["code"] for p in active}
            p0 = []
            for cd in daily_cands[t]:
                if (not cd["in_band"]) or (cd["code"] in held):
                    continue
                if drop_weak_ind and not cd["not_weak_ind"]:
                    continue
                if cd["r0"] < r0_min or cd["ov05"] > ov05_max:
                    continue
                if cd["close_pos"] < min_close_pos:
                    continue
                if emotion_mode == "E3" and ((cd["is_retreat"] and not cd["is_ice_break"]) or cd["is_climax3"]):
                    continue
                rank = cd["r0"] + (20.0 if (emotion_mode == "E3" and cd["is_ice_break"]) else 0.0)
                p0.append((cd["prio"], -rank, cd, cd["o1"] * (1.0 + buy_slip / 100.0)))

            p0.sort(key=lambda x: (x[0], x[1]))
            for _, _, cd, epx in p0:
                if free <= 0:
                    break
                if miss_rate > 0 and rng.random() < miss_rate:
                    continue
                alloc = cash / free
                if alloc <= 100.0:
                    break
                eg, ret, mtm = sim_exit_sw3(
                    stock_arrays[cd["code"]],
                    cd["buy_local_idx"],
                    t,
                    epx,
                    friction=friction,
                    sell_slip=sell_slip,
                    early_low_open_cut=early_low_open_cut,
                    tp7_full_exit=tp7_full_exit,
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

    eq_s = pd.Series(eq, index=pd.to_datetime(all_dates))
    peaks = eq_s.cummax()
    dd_s = (eq_s / peaks - 1.0) * 100.0
    total_ret = (eq[-1] / init_cap - 1.0) * 100.0
    max_dd = float(dd_s.min())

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
    pf = float(wins.sum()) / abs(float(losses.sum())) if len(losses) and losses.sum() < 0 else 9.99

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
        "pf": round(pf, 2),
        "avg_wl": f"+{avg_w:.2f}/{avg_l:.2f}",
        "ret": round(total_ret, 1),
        "max_dd": round(max_dd, 1),
        "tr_ret": round(tr_ret, 1),
        "oos_ret": round(oo_ret, 1),
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "yr_rets": yr_rets,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault-dir", default="market_data_vault")
    ap.add_argument("--out-report", default="docs/quick_lab_6y_report.txt")
    ap.add_argument("--start-year", type=int, default=2021)
    args = ap.parse_args()

    t_all = time.time()
    all_dates, stock_arrays, daily_cands = load_vault(Path(args.vault_dir), args.start_year)

    B2 = dict(slots=2, buy_slip=0.30, sell_slip=0.30, emotion_mode="E3")
    B3 = dict(slots=3, buy_slip=0.30, sell_slip=0.30, emotion_mode="E3")
    M1 = dict(slots=2, buy_slip=0.00, sell_slip=0.30, emotion_mode="E3")

    exps = [
        ("C00_现役冠军基准(2仓+E3)", B2),
        ("C01_单K07_强收盘(>=0.65)", dict(**B2, min_close_pos=0.65)),
        ("C02_单K09_机械挂+7%全清", dict(**B2, tp7_full_exit=True)),
        ("C03_单K11_低开破开砍+挂+7%全清", dict(**B2, early_low_open_cut=True, tp7_full_exit=True)),
        ("C04_合体_K07(0.65)+K09(挂+7%清)", dict(**B2, min_close_pos=0.65, tp7_full_exit=True)),
        ("C05_👑合体主角_K07(0.65)+K11", dict(**B2, min_close_pos=0.65, early_low_open_cut=True, tp7_full_exit=True)),
        ("C06_合体+轻套_K07+K11+ov<=15+R0>=52", dict(**B2, min_close_pos=0.65, early_low_open_cut=True, tp7_full_exit=True, ov05_max=15.0, r0_min=52.0)),
        ("C07_合体+剔弱业_K07+K11+剔机械电件", dict(**B2, min_close_pos=0.65, early_low_open_cut=True, tp7_full_exit=True, drop_weak_ind=True)),
        ("C08_高原检验_K07(0.55)+K11", dict(**B2, min_close_pos=0.55, early_low_open_cut=True, tp7_full_exit=True)),
        ("C09_高原检验_K07(0.60)+K11", dict(**B2, min_close_pos=0.60, early_low_open_cut=True, tp7_full_exit=True)),
        ("C10_高原检验_K07(0.70)+K11", dict(**B2, min_close_pos=0.70, early_low_open_cut=True, tp7_full_exit=True)),
        ("C11_高原检验_K07(0.75)+K11", dict(**B2, min_close_pos=0.75, early_low_open_cut=True, tp7_full_exit=True)),
        ("C12_3仓基准(3仓+E3)", B3),
        ("C13_3仓合体_K07(0.65)+K11", dict(**B3, min_close_pos=0.65, early_low_open_cut=True, tp7_full_exit=True)),
        ("C14_限价0买滑_现役基准(2仓)", M1),
        ("C15_限价0买滑_K07(0.65)+K11合体", dict(**M1, min_close_pos=0.65, early_low_open_cut=True, tp7_full_exit=True)),
    ]

    results = [run_bt(all_dates, stock_arrays, daily_cands, nm, **kw) for nm, kw in exps]
    c00, c05, c13, c15 = results[0], results[5], results[13], results[15]

    rows = []
    for r in results:
        beat = "✅全面胜出" if (
            r["ret"] > c00["ret"]
            and r["pf"] >= c00["pf"]
            and r["tr_ret"] >= c00["tr_ret"] - 1.0
            and r["oos_ret"] > c00["oos_ret"]
            and r["max_dd"] >= c00["max_dd"] - 0.5
            and r["n"] >= 150
        ) else ("📌基准" if r["name"] == c00["name"] else "—")
        rows.append(
            {
                "实验组别": r["name"],
                "笔数": r["n"],
                "净胜率%": r["wr"],
                "均盈/均亏": r["avg_wl"],
                "PF": r["pf"],
                "6年复利%": r["ret"],
                "MaxDD%": r["max_dd"],
                "训练21-23%": r["tr_ret"],
                "盲测24-26%": r["oos_ret"],
                "正年": r["pos_yrs"],
                **r["yr_rets"],
                "终审": beat,
            }
        )
    df = pd.DataFrame(rows)

    weak_trades = []
    for t_idx, cands in daily_cands.items():
        for cd in cands:
            if not cd["in_band"]:
                continue
            if (cd["is_retreat"] and not cd["is_ice_break"]) or cd["is_climax3"]:
                continue
            if cd["close_pos"] < 0.65:
                epx = cd["o1"] * 1.003
                _, ret_w, _ = sim_exit_sw3(stock_arrays[cd["code"]], cd["buy_local_idx"], t_idx, epx, friction=0.20, sell_slip=0.30)
                weak_trades.append(ret_w)
    wk_arr = np.array(weak_trades, dtype=float)
    wk_wr = float((wk_arr > 0).mean() * 100.0) if len(wk_arr) else 0.0
    wk_avg = float(wk_arr.mean()) if len(wk_arr) else 0.0
    wk_pf = float(wk_arr[wk_arr > 0].sum() / abs(wk_arr[wk_arr <= 0].sum())) if (wk_arr <= 0).any() and wk_arr[wk_arr <= 0].sum() < 0 else 9.99

    mc0_r, mc0_d, mc5_r, mc5_d = [], [], [], []
    for sd in range(1, 51):
        r0 = run_bt(all_dates, stock_arrays, daily_cands, "mc0", **B2, miss_rate=0.25, seed=sd)
        r5 = run_bt(all_dates, stock_arrays, daily_cands, "mc5", **B2, min_close_pos=0.65, early_low_open_cut=True, tp7_full_exit=True, miss_rate=0.25, seed=sd)
        mc0_r.append(r0["ret"]); mc0_d.append(r0["max_dd"])
        mc5_r.append(r5["ret"]); mc5_d.append(r5["max_dd"])

    elapsed = time.time() - t_all
    wx_md = "\n".join(
        [
            f"### 🔬 K07(强收盘) × K11(提前砍+挂+7%全清) 6年全主板终审战报",
            f"> 全自动直读本地库 | {len(stock_arrays)}只主板 / {len(all_dates)}日 | 耗时 **{elapsed:.1f}s**",
            "",
            f"- **📌 现役冠军 C00（2仓+E3 · ±0.3滑）**：`{c00['n']}笔` ｜ 胜 `{c00['wr']}%` ｜ PF `{c00['pf']}` ｜ **6年 `{c00['ret']:+.1f}%`** ｜ 回撤 `{c00['max_dd']}%` ｜ 盲测24-26 `{c00['oos_ret']:+.1f}%`",
            f"- **👑 合体主角 C05（K07+K11 · ±0.3滑）**：`{c05['n']}笔` ｜ 胜 `{c05['wr']}%` ｜ PF `{c05['pf']}` ｜ **6年 `{c05['ret']:+.1f}%`** ｜ 回撤 `{c05['max_dd']}%` ｜ 盲测24-26 `{c05['oos_ret']:+.1f}%`",
            f"- **🛡️ 3仓合体 C13**：6年 **`{c13['ret']:+.1f}%`** ｜ PF `{c13['pf']}` ｜ 回撤 `{c13['max_dd']}%` ｜ 盲测 `{c13['oos_ret']:+.1f}%`",
            f"- **⚡ 限价0买滑 C15（实盘挂单）**：6年 **`{c15['ret']:+.1f}%`** ｜ PF `{c15['pf']}` ｜ 胜 `{c15['wr']}%` ｜ 回撤 `{c15['max_dd']}%`",
            f"- **🧪 被剔弱收盘票验尸**：`{len(wk_arr)}笔` ｜ 胜 `{wk_wr:.1f}%` ｜ 均盈 `{wk_avg:+.2f}%` ｜ PF `{wk_pf:.2f}`",
            f"- **🎲 漏单25%蒙特卡洛中位数**：基准 `{np.median(mc0_r):+.1f}%` → 合体 **`{np.median(mc5_r):+.1f}%`**",
            "",
            "> 👉 完整 16 组参数高原表已自动同步至云盘，回 Gemini 发 **「看报告」** 立刻拍板上线！",
        ]
    )
    wx_status = send_pushplus(f"🔬 K07×K11 6年终审：合体{c05['ret']:+.1f}% vs 基准{c00['ret']:+.1f}%", wx_md)

    lines = [
        "========================================================================",
        "🔬 D-WatchList GitHub 全自动实验室 · K07(T0强收盘) × K11(提前砍+挂+7%全清) 终审战报",
        "========================================================================",
        f"生成时间(北京) : {bj_now_str()} | 总耗时 {elapsed:.1f}s",
        f"数据区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {len(stock_arrays)}只主板",
        f"微信推送回执   : {wx_status}",
        "",
        "【一、16组 合体终审 + 参数高原(0.55~0.75) + 3仓 + 限价0买滑 总榜】",
        df.to_string(index=False),
        "",
        "【二、被 K07(close_pos<0.65) 剔除掉的「弱收盘票」6年真实成绩验尸】",
        f"剔除弱收盘候选总数={len(wk_arr)}笔 | 净胜率={wk_wr:.1f}% | 单笔均盈={wk_avg:+.2f}% | PF={wk_pf:.2f}",
        "",
        "【三、50次蒙特卡洛「手慢漏单25% + ±0.3%双边滑点」现役基准 vs 合体主角 对比】",
        f"现役基准 C00 : 6年复利 中位数={np.median(mc0_r):+.1f}% | 10%最惨={np.percentile(mc0_r, 10):+.1f}% | 90%分位={np.percentile(mc0_r, 90):+.1f}% | 回撤中位数={np.median(mc0_d):.1f}%",
        f"合体主角 C05 : 6年复利 中位数={np.median(mc5_r):+.1f}% | 10%最惨={np.percentile(mc5_r, 10):+.1f}% | 90%分位={np.percentile(mc5_r, 90):+.1f}% | 回撤中位数={np.median(mc5_d):.1f}%",
    ]
    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines), flush=True)


if __name__ == "__main__":
    main()
