import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/v171_entry_lab.html"
JSON_OUT = "docs/v171_entry_lab.json"
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
INIT_CAPITAL = 100000.0
MAX_HOLD_DAYS = 8

ENTRY_ORDER = [
    "M1_B0_TAIL_FULL",
    "M2_B0_HALF_B3_HALF",
    "M3_B1_OPEN_FULL",
    "M4_B1_HALF_B3_HALF",
    "M5_B2_DIP08",
    "M6_B2_DIP10",
    "M7_B3_DIP15",
    "M8_TIER_SPLIT",
]
ENTRY_CN = {
    "M1_B0_TAIL_FULL": "⚡ M1·T0尾盘全仓直买（0踏空·当天就买）",
    "M2_B0_HALF_B3_HALF": "🔀 M2·T0尾盘买半 + 次日踩-1.5%补半（防踏空+降成本）",
    "M3_B1_OPEN_FULL": "🌅 M3·T+1平低开全仓直买（开盘-3%~+1%直接买）",
    "M4_B1_HALF_B3_HALF": "🎯 M4·T+1平低开买半 + 踩-1.5%补半（双枪防踏空）",
    "M5_B2_DIP08": "🟢 M5·T+1轻绿低吸-0.8%（+0.25%滑点）",
    "M6_B2_DIP10": "🟢 M6·T+1轻绿低吸-1.0%（+0.25%滑点）",
    "M7_B3_DIP15": "💎 M7·T+1温和低吸-1.5%（+0.25%滑点·原基准）",
    "M8_TIER_SPLIT": "🏆 M8·分级双枪（S级平低开买半+低吸补半 / A级纯低吸-1.5%）",
}


def _sf(v, d=0.0):
    try:
        x = float(v)
        return d if (np.isnan(x) or np.isinf(x)) else x
    except Exception:
        return d


def _ret(px, entry, fee_pct=0.20):
    return (px / max(entry, 1e-6) - 1.0) * 100.0 - fee_pct


def _calc_metrics(vals):
    arr = [float(v) for v in vals if v is not None]
    if not arr:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0, "worst": 0.0, "max_cl": 0, "sum_ret": 0.0}
    wins = [v for v in arr if v > 0]
    losses = [v for v in arr if v <= 0]
    pf = round(sum(wins) / max(abs(sum(losses)), 1e-6), 2) if losses else 9.99
    max_cl, cur = 0, 0
    for v in arr:
        if v <= 0:
            cur += 1
            if cur > max_cl:
                max_cl = cur
        else:
            cur = 0
    return {
        "cnt": len(arr),
        "win": round(len(wins) / len(arr) * 100.0, 1),
        "avg": round(float(np.mean(arr)), 2),
        "med": round(float(np.median(arr)), 2),
        "pf": min(pf, 9.99),
        "worst": round(float(np.min(arr)), 2),
        "max_cl": max_cl,
        "sum_ret": round(sum(arr), 1),
    }


def sim_sell7_t5(entry, s, buy_bar, bad_core, fee_pct=0.20):
    """V17.0 胜率总冠：对称 卖7·T+5（-4.5%防针损 / +3%卖半 / 余半保本+0.2% / +7%全清 / 最晚T+5清）"""
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    sold_half, r_a = False, 0.0
    last_d = min(5, n - 1 - buy_bar)
    if last_d < 1:
        return None, 1
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        is_zt = bool(s["zt"][idx])
        fl = be02 if sold_half else sl45
        if l <= fl and (not is_zt):
            rb = _ret(min(o, fl), entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry, fee_pct)
        if is_zt:
            if d == last_d:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
            continue
        if sold_half and h >= tp70 and d >= 2:
            return (0.5 * r_a + 0.5 * _ret(max(o, tp70), entry, fee_pct)), d
        if bool(bad_core[idx]):
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if d == last_d:
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
    rb = _ret(float(C[buy_bar + last_d]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), last_d


def sim_sell10_t5(entry, s, buy_bar, bad_core, fee_pct=0.20):
    """V17.0 收益总冠：对称 卖10·T+5（-4.5%防针损 / +2.5%收+0.5%抬保本 / +6%锁+5% / 最晚T+5清）"""
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp25, tp50, tp60 = round(entry * 1.025, 2), round(entry * 1.050, 2), round(entry * 1.060, 2)
    arm_be = False
    last_d = min(5, n - 1 - buy_bar)
    if last_d < 1:
        return None, 1
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        is_zt = bool(s["zt"][idx])
        fl = be02 if arm_be else sl45
        if l <= fl and (not is_zt):
            return _ret(min(o, fl), entry, fee_pct), d
        if d >= 2 and h >= tp60 and (not is_zt):
            return _ret(max(o, tp50 if c < tp50 else c), entry, fee_pct), d
        if bool(bad_core[idx]) and (not is_zt):
            return _ret(c, entry, fee_pct), d
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if d == last_d:
            return _ret(c, entry, fee_pct), d
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct), last_d


def _build_entry_outcomes(c_i, i, s, bad_core, dates, is_v17_s):
    """
    针对单个 V17.0 切尽5毒瘤的 T0 信号，严格按无未来函数 A股 T+1 规则构造 8 大买法的真实成交结果。
    返回: (bucket_key, outcomes_dict)
    每个 outcome = {filled, buy_date, size_mult, s7_ret, s7_d, s10_ret, s10_d}
    size_mult = 1.0 表示满配仓位，0.5 表示分批买法只成交了首半底仓（绝不虚增收益！）
    """
    nb = i + 1
    O, H, L = s["O"], s["H"], s["L"]
    o1, h1, l1 = float(O[nb]), float(H[nb]), float(L[nb])
    zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
    d_t0, d_t1 = dates[i], dates[nb]
    not_one_line = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
    open_ok = bool(not_one_line and (-3.0 <= op1 <= 1.0))

    dip08 = round(c_i * 0.992, 2)
    dip10 = round(c_i * 0.990, 2)
    dip15 = round(c_i * 0.985, 2)

    # 1) 划分 4 个互斥次日走势桶（彻底解剖“踏空了谁、躲掉了谁”）
    if (not not_one_line) or op1 > 1.0:
        bucket = "B_HIGH_OPEN"       # 次日高开 > +1% 或一字板
    elif op1 < -3.0:
        bucket = "B_NUKE_OPEN"       # 次日低开核按 < -3%
    elif l1 > dip15:
        bucket = "B_STRAIGHT_UP"     # 开盘 -3%~+1% 但全天没踩到 -1.5%（真踏空直拉组！）
    else:
        bucket = "B_DIP15_FILLED"    # 开盘 -3%~+1% 且踩到 -1.5%（成功低吸组）

    def _sim_pair(px, bar_idx):
        r7, d7 = sim_sell7_t5(px, s, bar_idx, bad_core, FEE_PCT)
        r10, d10 = sim_sell10_t5(px, s, bar_idx, bad_core, FEE_PCT)
        return (round(r7, 2) if r7 is not None else None, d7, round(r10, 2) if r10 is not None else None, d10)

    # 预计算基础腿
    b0_r7, b0_d7, b0_r10, b0_d10 = _sim_pair(c_i, i)
    out = {}

    # M1: T0 尾盘全仓直买 (100%)
    out["M1_B0_TAIL_FULL"] = {
        "filled": b0_r7 is not None, "buy_date": d_t0, "size_mult": 1.0,
        "s7_ret": b0_r7, "s7_d": b0_d7, "s10_ret": b0_r10, "s10_d": b0_d10,
    }

    # B3 腿 (-1.5% + 0.25%滑点)
    b3_ok = bool(open_ok and l1 <= dip15)
    b3_px = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2)) if b3_ok else 0.0
    if b3_ok and b3_px > 0:
        b3_r7, b3_d7, b3_r10, b3_d10 = _sim_pair(b3_px, nb)
        out["M7_B3_DIP15"] = {
            "filled": b3_r7 is not None, "buy_date": d_t1, "size_mult": 1.0,
            "s7_ret": b3_r7, "s7_d": b3_d7, "s10_ret": b3_r10, "s10_d": b3_d10,
        }
    else:
        b3_r7 = b3_r10 = None
        b3_d7 = b3_d10 = 1
        out["M7_B3_DIP15"] = {"filled": False}

    # M2: T0 尾盘买半(50%) + 次日若踩 -1.5% 补半(50%)（严格遵守两腿独立 T+1 交收！）
    if b0_r7 is not None:
        if b3_r7 is not None:
            out["M2_B0_HALF_B3_HALF"] = {
                "filled": True, "buy_date": d_t0, "size_mult": 1.0,
                "s7_ret": round(0.5 * b0_r7 + 0.5 * b3_r7, 2), "s7_d": max(b0_d7, 1 + b3_d7),
                "s10_ret": round(0.5 * b0_r10 + 0.5 * b3_r10, 2), "s10_d": max(b0_d10, 1 + b3_d10),
            }
        else:
            # 没给低吸机会（直接向上或高开），依然吃到了 50% 底仓利润！
            out["M2_B0_HALF_B3_HALF"] = {
                "filled": True, "buy_date": d_t0, "size_mult": 0.5,
                "s7_ret": b0_r7, "s7_d": b0_d7, "s10_ret": b0_r10, "s10_d": b0_d10,
            }
    else:
        out["M2_B0_HALF_B3_HALF"] = {"filled": False}

    # M3: T+1 平低开全仓直买 (-3%~+1% 开盘价)
    if open_ok:
        b1_r7, b1_d7, b1_r10, b1_d10 = _sim_pair(o1, nb)
        out["M3_B1_OPEN_FULL"] = {
            "filled": b1_r7 is not None, "buy_date": d_t1, "size_mult": 1.0,
            "s7_ret": b1_r7, "s7_d": b1_d7, "s10_ret": b1_r10, "s10_d": b1_d10,
        }
        # M4: T+1 平低开买半(50%) + 盘中踩 -1.5% 补半(50%)
        if b3_ok and b3_px > 0:
            avg_px = round(0.5 * o1 + 0.5 * b3_px, 2)
            m4_r7, m4_d7, m4_r10, m4_d10 = _sim_pair(avg_px, nb)
            out["M4_B1_HALF_B3_HALF"] = {
                "filled": m4_r7 is not None, "buy_date": d_t1, "size_mult": 1.0,
                "s7_ret": m4_r7, "s7_d": m4_d7, "s10_ret": m4_r10, "s10_d": m4_d10,
            }
        else:
            # 次日直接向上不回踩：稳稳吃到 50% 开盘底仓，绝不踏空！
            out["M4_B1_HALF_B3_HALF"] = {
                "filled": b1_r7 is not None, "buy_date": d_t1, "size_mult": 0.5,
                "s7_ret": b1_r7, "s7_d": b1_d7, "s10_ret": b1_r10, "s10_d": b1_d10,
            }
    else:
        out["M3_B1_OPEN_FULL"] = {"filled": False}
        out["M4_B1_HALF_B3_HALF"] = {"filled": False}

    # M5 (-0.8%) & M6 (-1.0%)
    for mk, dpx in [("M5_B2_DIP08", dip08), ("M6_B2_DIP10", dip10)]:
        if open_ok and l1 <= dpx:
            epx = min(h1, round(min(o1, dpx) * (1.0 + SLIP_PCT / 100.0), 2))
            r7, d7, r10, d10 = _sim_pair(epx, nb)
            out[mk] = {"filled": r7 is not None, "buy_date": d_t1, "size_mult": 1.0, "s7_ret": r7, "s7_d": d7, "s10_ret": r10, "s10_d": d10}
        else:
            out[mk] = {"filled": False}

    # M8: 分级双枪（S级 3~4灯启 用 M4 平低开买半+低吸补半绝不踏空；A级 3~5灯底→启 用 M7 纯-1.5%低吸拿高胜率）
    out["M8_TIER_SPLIT"] = dict(out["M4_B1_HALF_B3_HALF"] if is_v17_s else out["M7_B3_DIP15"])
    return bucket, out


def analyze_stock_v171(q, df, idx_map, sh_bull20_map, breadth_map, scissor_map):
    mv = float(q.get("float_mv") or 50.0)
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=BT_DAYS)
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=q["capital"], is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=False, chip_lookback=BT_DAYS,
    )
    n = s["n"]
    if n < 95:
        return []
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    V = df["vol"].to_numpy(dtype=float) if "vol" in df.columns else np.ones(n, dtype=float)
    dates = s["dates"]
    if bool(q.get("is_loss", False)):
        return []
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)

    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    bad_core = (s["r_lei"] | s["m_luo"] | s["zj_luo"] | s["r_luo"] | s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)

    events = []
    for i in range(65, n - (MAX_HOLD_DAYS + 2)):
        c_i = float(C[i])
        if c_i < 2.2 or bool(s["zt"][i]):
            continue
        if _sf(s["est_amt"][i], 0.0) < dyn_liq_floor:
            continue
        d_str = dates[i]
        if not bool(sh_bull20_map.get(d_str, True)):
            continue
        up_r, dt_r, ma3_r = breadth_map.get(d_str, (50.0, 0.0, 50.0))
        if up_r < v98.BREADTH_DIVERGE_UP_RATIO or dt_r >= 0.60:
            continue
        is_scis = bool((scissor_map or {}).get(d_str, False))
        # 严格执行 V17.0 5 毒瘤全切！
        if is_scis or ma3_r < 45.0:  # 毒瘤②：仅满血绿灯
            continue
        nb = i + 1
        try:
            buy_wd = datetime.date.fromisoformat(dates[nb][:10]).weekday()
        except Exception:
            buy_wd = 0
        if buy_wd >= 4:  # 毒瘤③：剔除周五买入（周四选出周五买一律跳过）
            continue

        ln = int(s["lights"][i])
        if ln < 3 or ln > 5:  # 毒瘤① & ⑤：剔除 0~2灯 与 6灯过热
            continue
        qi_i = int(qi_cnt[i])
        if qi_i < 2:
            continue
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
        is_v17_s = (3 <= ln <= 4)
        is_v17_a = (prev_di2 and 3 <= ln <= 5)
        if not (is_v17_s or is_v17_a):
            continue

        v5_avg = float(np.mean(V[max(0, i - 5):i])) if i >= 5 else float(V[i])
        vol_ratio5 = (float(V[i]) / v5_avg) if v5_avg > 0 else 1.0
        if not (1.1 <= vol_ratio5 <= 3.0):  # 毒瘤④：剔除缩量与爆天量
            continue

        c60 = float(C[max(0, i - 60)])
        gain60 = ((c_i / c60 - 1.0) * 100.0) if c60 > 0 else 0.0
        rank_prio = (55 if is_v17_s else 38) + (12 if (is_v17_s and is_v17_a) else 0) + (6 if qi_i >= 3 else 0) + (4 if gain60 <= 18.0 else 0)

        bucket, outcomes = _build_entry_outcomes(c_i, i, s, bad_core, dates, is_v17_s)
        events.append({
            "sig_date": d_str,
            "t1_date": dates[nb],
            "code": q["code"],
            "name": str(q.get("name") or q["code"]),
            "is_v17_s": is_v17_s,
            "is_v17_a": is_v17_a,
            "op1": round(float(s["open_pct"][nb]), 2),
            "bucket": bucket,
            "rank_prio": rank_prio,
            "outcomes": outcomes,
        })
    return events


def simulate_100k_entry(events, all_trade_dates, name, entry_key, sell_mode="s7", s_weight=0.45, a_weight=0.25, max_pos_cnt=3, max_daily_buy=2):
    """
    真实 10 万元实盘账户逐日模拟器（支持分批买法 size_mult=0.5 精确资金占用！）
    """
    date_to_idx = {d: idx for idx, d in enumerate(all_trade_dates)}
    by_buy_date = {}
    ret_k = "s7_ret" if sell_mode == "s7" else "s10_ret"
    day_k = "s7_d" if sell_mode == "s7" else "s10_d"

    for e in events:
        oc = e["outcomes"].get(entry_key)
        if not (oc and oc.get("filled") and oc.get(ret_k) is not None):
            continue
        bd = oc["buy_date"]
        if bd in date_to_idx:
            by_buy_date.setdefault(bd, []).append((e, oc))
    for bd in by_buy_date:
        by_buy_date[bd].sort(key=lambda x: (x[0]["rank_prio"], x[0]["code"]), reverse=True)

    cash = INIT_CAPITAL
    open_pos = []
    closed_rets = []
    consec_losses = 0
    eq_curve = []
    peak_eq, max_dd, active_days = INIT_CAPITAL, 0.0, 0
    monthly_pnl = {}
    missed_cnt = 0

    for d_idx, d_str in enumerate(all_trade_dates):
        still = []
        for pos in open_pos:
            if d_idx >= pos["exit_idx"]:
                pnl_v = pos["alloc"] * (pos["ret"] / 100.0)
                cash += pos["alloc"] + pnl_v
                closed_rets.append(pos["ret"])
                ym = d_str[:7]
                monthly_pnl[ym] = round(monthly_pnl.get(ym, 0.0) + pnl_v, 1)
                consec_losses = (consec_losses + 1) if pos["ret"] <= 0 else 0
            else:
                still.append(pos)
        open_pos = still

        cands = by_buy_date.get(d_str) or []
        bought = 0
        held = {p["code"] for p in open_pos}
        for e, oc in cands:
            if bought >= max_daily_buy:
                break
            if e["code"] in held:
                continue
            if len(open_pos) >= max_pos_cnt:
                missed_cnt += 1
                continue
            tot_eq = cash + sum(p["alloc"] for p in open_pos)
            w = (s_weight if e["is_v17_s"] else a_weight) * float(oc.get("size_mult", 1.0))
            if consec_losses >= 3:
                w *= 0.5
            alloc = min(cash, tot_eq * w)
            if alloc < 2500.0:
                missed_cnt += 1
                continue
            cash -= alloc
            open_pos.append({
                "code": e["code"],
                "exit_idx": min(d_idx + max(1, int(oc[day_k])), len(all_trade_dates) - 1),
                "alloc": alloc,
                "ret": float(oc[ret_k]),
            })
            held.add(e["code"])
            bought += 1

        if open_pos:
            active_days += 1
        eq = cash + sum(p["alloc"] for p in open_pos)
        if eq > peak_eq:
            peak_eq = eq
        dd = (peak_eq - eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        eq_curve.append((d_str, round(eq, 1)))

    for pos in open_pos:
        pnl_v = pos["alloc"] * (pos["ret"] / 100.0)
        cash += pos["alloc"] + pnl_v
        closed_rets.append(pos["ret"])

    final_eq = round(cash, 1)
    total_ret = round((final_eq / INIT_CAPITAL - 1.0) * 100.0, 2)
    years = max(len(all_trade_dates) / 242.0, 0.25)
    cagr = round(((final_eq / INIT_CAPITAL) ** (1.0 / years) - 1.0) * 100.0, 2) if final_eq > 0 else -100.0
    m = _calc_metrics(closed_rets)
    step = max(1, len(eq_curve) // 90)
    curve_s = eq_curve[::step]
    if eq_curve and curve_s[-1][0] != eq_curve[-1][0]:
        curve_s.append(eq_curve[-1])
    pos_m = sum(1 for v in monthly_pnl.values() if v > 0)
    return {
        "name": name, "entry_key": entry_key, "sell_mode": sell_mode,
        "final_eq": final_eq, "profit_rmb": round(final_eq - INIT_CAPITAL, 1),
        "total_ret": total_ret, "cagr": cagr, "max_dd": round(max_dd, 2),
        "calmar": round(cagr / max(max_dd, 0.5), 2),
        "trades": m["cnt"], "win": m["win"], "avg": m["avg"], "pf": m["pf"], "max_cl": m["max_cl"],
        "util_pct": round(active_days / max(len(all_trade_dates), 1) * 100.0, 1),
        "win_months": f"{pos_m}/{len(monthly_pnl)}", "missed_cnt": missed_cnt, "curve": curve_s,
    }


def build_v171_report(events, all_trade_dates, stock_cnt, elapsed_s):
    tot = len(events)
    # 1) 模块一：踏空大解剖（4 个互斥次日走势桶）
    bucket_defs = [
        ("B_HIGH_OPEN", "🚀 次日高开 > +1.0% / 一字板（B1~B3主动放弃）"),
        ("B_STRAIGHT_UP", "🔥 次日开 -3%~+1% 且直接向上未踩 -1.5%（纯低吸踏空组！）"),
        ("B_DIP15_FILLED", "🎯 次日开 -3%~+1% 且回踩到 -1.5%（纯低吸成功成交组）"),
        ("B_NUKE_OPEN", "💣 次日低开核按 < -3.0%（B1~B3成功躲雷组）"),
    ]
    buckets = []
    for bk, lbl in bucket_defs:
        sub = [e for e in events if e["bucket"] == bk]
        m_b0_s7 = _calc_metrics([e["outcomes"]["M1_B0_TAIL_FULL"]["s7_ret"] for e in sub if e["outcomes"]["M1_B0_TAIL_FULL"].get("filled")])
        m_b0_s10 = _calc_metrics([e["outcomes"]["M1_B0_TAIL_FULL"]["s10_ret"] for e in sub if e["outcomes"]["M1_B0_TAIL_FULL"].get("filled")])
        m_b1_s7 = _calc_metrics([e["outcomes"]["M3_B1_OPEN_FULL"]["s7_ret"] for e in sub if e["outcomes"]["M3_B1_OPEN_FULL"].get("filled")])
        m_b3_s7 = _calc_metrics([e["outcomes"]["M7_B3_DIP15"]["s7_ret"] for e in sub if e["outcomes"]["M7_B3_DIP15"].get("filled")])
        avg_op = round(float(np.mean([e["op1"] for e in sub])), 2) if sub else 0.0
        buckets.append({
            "key": bk, "label": lbl, "cnt": len(sub),
            "pct": round(len(sub) / max(tot, 1) * 100.0, 1),
            "avg_op1": avg_op,
            "b0_s7": m_b0_s7, "b0_s10": m_b0_s10, "b1_s7": m_b1_s7, "b3_s7": m_b3_s7,
        })

    # 2) 模块二：8 大买法全维度指标（全部配对称 卖7·T+5 与 卖10·T+5）
    entry_table = []
    for ek in ENTRY_ORDER:
        filled_e = [e for e in events if e["outcomes"].get(ek, {}).get("filled")]
        full_cnt = sum(1 for e in filled_e if float(e["outcomes"][ek].get("size_mult", 1.0)) >= 0.99)
        half_cnt = len(filled_e) - full_cnt
        # 有效投入权重加权产出（半仓单按 0.5 权重算累计产出，绝不虚报！）
        w_sum_s7 = round(sum(float(e["outcomes"][ek]["s7_ret"]) * float(e["outcomes"][ek].get("size_mult", 1.0)) for e in filled_e), 1)
        w_sum_s10 = round(sum(float(e["outcomes"][ek]["s10_ret"]) * float(e["outcomes"][ek].get("size_mult", 1.0)) for e in filled_e), 1)
        m_s7 = _calc_metrics([e["outcomes"][ek]["s7_ret"] for e in filled_e])
        m_s10 = _calc_metrics([e["outcomes"][ek]["s10_ret"] for e in filled_e])
        entry_table.append({
            "key": ek, "name": ENTRY_CN[ek],
            "filled_cnt": len(filled_e), "full_cnt": full_cnt, "half_cnt": half_cnt,
            "fill_rate": round(len(filled_e) / max(tot, 1) * 100.0, 1),
            "s7": m_s7, "s10": m_s10, "w_sum_s7": w_sum_s7, "w_sum_s10": w_sum_s10,
        })

    # 3) 模块三：10万元真实账户 10 大方案同台决战（8种买法配 卖7·T+5 + 2种王牌配 卖10·T+5）
    portfolios = [
        simulate_100k_entry(events, all_trade_dates, "P1·M1 尾盘全仓直买 + 卖7·T+5", "M1_B0_TAIL_FULL", "s7", 0.40, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P2·M2 尾盘买半+次日-1.5%补半 + 卖7·T+5", "M2_B0_HALF_B3_HALF", "s7", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P3·M3 次日平低开全仓买 + 卖7·T+5", "M3_B1_OPEN_FULL", "s7", 0.40, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P4·🎯M4 次日平低开买半+踩-1.5%补半 + 卖7·T+5", "M4_B1_HALF_B3_HALF", "s7", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P5·M5 轻绿低吸-0.8% + 卖7·T+5", "M5_B2_DIP08", "s7", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P6·M6 轻绿低吸-1.0% + 卖7·T+5", "M6_B2_DIP10", "s7", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P7·💎M7 温和低吸-1.5%(原冠军) + 卖7·T+5", "M7_B3_DIP15", "s7", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P8·🏆M8 分级双枪(S平低开半+补/A低吸) + 卖7·T+5", "M8_TIER_SPLIT", "s7", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P9·👑M4 双枪防踏空 + 卖10·T+5（收益冲刺）", "M4_B1_HALF_B3_HALF", "s10", 0.45, 0.25),
        simulate_100k_entry(events, all_trade_dates, "P10·👑M7 纯低吸-1.5% + 卖10·T+5（低回撤收益）", "M7_B3_DIP15", "s10", 0.45, 0.25),
    ]

    # 4) 模块四：4个半年度跨周期验真（对比 M2尾盘双枪 / M3平低开 / M4次日双枪 / M6-1.0% / M7-1.5% / M8分级双枪）
    def _pk(d_str):
        return f"{d_str[:4]}-{'H1' if int(d_str[5:7]) <= 6 else 'H2'}"

    periods = sorted({_pk(e["sig_date"]) for e in events})
    halfyear = []
    for p_k in periods:
        sub = [e for e in events if _pk(e["sig_date"]) == p_k]
        row = {"period": p_k, "sig_cnt": len(sub)}
        for ek in ["M2_B0_HALF_B3_HALF", "M3_B1_OPEN_FULL", "M4_B1_HALF_B3_HALF", "M6_B2_DIP10", "M7_B3_DIP15", "M8_TIER_SPLIT"]:
            row[ek] = _calc_metrics([e["outcomes"][ek]["s7_ret"] for e in sub if e["outcomes"][ek].get("filled")])
        halfyear.append(row)

    return {
        "meta": {
            "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M"),
            "stock_cnt": stock_cnt, "total_v17_signals": tot,
            "s_signals": sum(1 for e in events if e["is_v17_s"]),
            "a_only_signals": sum(1 for e in events if e["is_v17_a"] and (not e["is_v17_s"])),
            "date_min": all_trade_dates[0] if all_trade_dates else "",
            "date_max": all_trade_dates[-1] if all_trade_dates else "",
            "fee_pct": FEE_PCT, "slip_pct": SLIP_PCT, "elapsed_s": round(elapsed_s, 1),
        },
        "buckets": buckets, "entry_table": entry_table,
        "portfolios": portfolios, "halfyear": halfyear,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V17.1 防踏空买法终极实验室 · 踏空解剖 × 分批双枪 × 10万实盘对决</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #070b14; color: #e2e8f0; padding: 10px; }
    .wrap { max-width: 1320px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 12px 14px; background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; margin-bottom: 10px; }
    h1 { font-size: 16.5px; margin: 0; color: #facc15; }
    .meta { font-size: 11.6px; color: #94a3b8; margin-top: 3px; }
    .btn { border: none; border-radius: 8px; padding: 7px 11px; font-size: 12px; font-weight: 700; cursor: pointer; text-decoration: none; background: #2563eb; color: #fff; display: inline-flex; align-items: center; gap: 4px; }
    .btn-ai { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; }
    .top-acts { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .copy-toast { display: none; padding: 8px 11px; margin-bottom: 10px; border-radius: 9px; background: rgba(22,163,74,0.2); border: 1px solid #4ade80; color: #bbf7d0; font-size: 12px; font-weight: 700; }
    .copy-toast.show { display: block; }
    .card { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 10px; }
    .card h2 { margin: 0 0 8px 0; font-size: 14.5px; color: #f8fafc; }
    .tbl-box { overflow-x: auto; border: 1px solid #1e293b; border-radius: 9px; margin-bottom: 8px; }
    table { width: 100%; border-collapse: collapse; min-width: 620px; font-size: 11.8px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td.left, th.left { text-align: left; }
    .up { color: #f87171; font-weight: 800; }
    .down { color: #4ade80; font-weight: 800; }
    .gold { color: #facc15; font-weight: 800; }
    .chart-box { width: 100%; height: 295px; margin-bottom: 10px; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 240px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.2px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🎯 V17.1 防踏空买法终极实验室 · 踏空解剖 × 尾盘/次日分批双枪 × 10万实盘</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>

    <div class="card">
      <h2>🔍 模块一：无上帝视角「踏空大解剖」—— 没踩到 -1.5% 的票到底飞了还是坑了？</h2>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">次日(T+1)真实走势分桶</th><th>信号数(占比)</th><th>次日均开盘</th><th>若T0尾盘买(卖7T5)</th><th>若T0尾盘买(卖10T5)</th><th>若T+1开盘买(卖7T5)</th><th>若-1.5%低吸(卖7T5)</th></tr></thead>
        <tbody id="bkTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>⚔️ 模块二：8 大无未来函数买法终极 PK（全部配对称 卖7·T+5 &amp; 卖10·T+5）</h2>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">买入方式（严格无未来函数）</th><th>成交(满/半)</th><th>成交率</th><th>卖7·T+5(胜/均/PF)</th><th>卖7加权产出</th><th>卖10·T+5(胜/均/PF)</th><th>卖10加权产出</th><th>最大连亏(卖7)</th></tr></thead>
        <tbody id="enTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>💰 模块三：10 万元真实账户 10 大方案决战（验证收益、回撤与收益回撤比）</h2>
      <div id="eqChart" class="chart-box"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">10万元实盘方案</th><th>期末资产</th><th>净赚(元)</th><th>年化%</th><th>最大回撤%</th><th>年化/回撤</th><th>成交</th><th>胜率%</th><th>盈亏比</th><th>盈利月</th><th>利用率</th></tr></thead>
        <tbody id="portTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>📆 模块四：4 个半年度跨周期验真（全部配对称 卖7·T+5）</h2>
      <div class="tbl-box"><table>
        <thead><tr><th>半年度(总信号)</th><th>M2尾盘双枪</th><th>M3次日平低开</th><th>🎯M4次日双枪</th><th>M6轻绿-1.0%</th><th>💎M7温和-1.5%</th><th>🏆M8分级双枪</th></tr></thead>
        <tbody id="hyTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用 V17.1 防踏空买法数据摘要（底部双保险）</h2>
        <div class="top-acts">
          <button class="btn btn-ai" id="btnCopyAiBot" onclick="copyAiDigest()">📋 一键复制全部</button>
          <button class="btn" style="background:#334155;" onclick="selectAiBox()">✅ 全选文本框</button>
        </div>
      </div>
      <textarea id="aiDigestBox" class="ai-textarea" readonly onclick="this.select()"></textarea>
    </div>
  </div>
<script>
const RPT = __REPORT_JSON__;
let EQ_CHART = null;

function fp(v) {
  if (v === null || v === undefined) return "-";
  const n = Number(v);
  return `<span class="${n > 0 ? 'up' : (n < 0 ? 'down' : '')}">${n >= 0 ? '+' : ''}${n.toFixed(2)}%</span>`;
}
function fm(x) { return x && x.cnt ? `<b class="gold">${x.win}%</b> / ${fp(x.avg)} (PF${x.pf})` : "-"; }
function fh(x) { return x && x.cnt ? `${x.cnt}笔/<b>${x.win}%</b>/${fp(x.avg)}` : "0笔"; }

function renderAll() {
  const m = RPT.meta || {};
  document.getElementById("metaLine").textContent =
    `生成：${m.generated_at} ｜ 样本：${m.stock_cnt}只主板非亏股 (${m.date_min}~${m.date_max}) ｜ V17切尽5毒瘤总信号:${m.total_v17_signals}个(S级${m.s_signals} / 纯A级${m.a_only_signals}) ｜ 扣费${m.fee_pct}%+滑点${m.slip_pct}% ｜ 耗时${m.elapsed_s}s`;

  document.getElementById("bkTbody").innerHTML = (RPT.buckets || []).map(b => `<tr>
    <td class="left"><b>${b.label}</b></td><td><b>${b.cnt}</b> (${b.pct}%)</td>
    <td>${fp(b.avg_op1)}</td><td>${fm(b.b0_s7)}</td><td>${fm(b.b0_s10)}</td><td>${fm(b.b1_s7)}</td><td>${fm(b.b3_s7)}</td>
  </tr>`).join("");

  document.getElementById("enTbody").innerHTML = (RPT.entry_table || []).map(r => `<tr>
    <td class="left"><b>${r.name}</b></td><td>${r.filled_cnt} (${r.full_cnt}满/${r.half_cnt}半)</td>
    <td><b>${r.fill_rate}%</b></td><td>${fm(r.s7)}</td><td>${fp(r.w_sum_s7)}</td>
    <td>${fm(r.s10)}</td><td>${fp(r.w_sum_s10)}</td><td>${r.s7.max_cl}连亏</td>
  </tr>`).join("");

  const ports = RPT.portfolios || [];
  document.getElementById("portTbody").innerHTML = ports.map(p => `<tr>
    <td class="left"><b>${p.name}</b></td><td><b>¥${Number(p.final_eq).toLocaleString()}</b></td>
    <td class="${p.profit_rmb >= 0 ? 'up' : 'down'}">${p.profit_rmb >= 0 ? '+' : ''}${Number(p.profit_rmb).toLocaleString()}</td>
    <td><b class="gold">${p.cagr >= 0 ? '+' : ''}${p.cagr}%</b></td>
    <td class="down">-${p.max_dd}%</td><td><b>${p.calmar}x</b></td>
    <td>${p.trades}</td><td><b>${p.win}%</b></td><td>${p.pf}</td><td>${p.win_months}</td><td>${p.util_pct}%</td>
  </tr>`).join("");

  if (typeof echarts !== "undefined" && ports.length) {
    if (EQ_CHART) EQ_CHART.dispose();
    EQ_CHART = echarts.init(document.getElementById("eqChart"));
    const dates = ports[0].curve.map(x => x[0]);
    const colors = ["#94a3b8", "#f59e0b", "#38bdf8", "#4ade80", "#a855f7", "#2dd4bf", "#facc15", "#f43f5e", "#fb923c", "#e879f9"];
    EQ_CHART.setOption({
      backgroundColor: "#0b0e14", tooltip: { trigger: "axis" },
      legend: { data: ports.map(p => p.name), textStyle: { color: "#cbd5e1", fontSize: 10 }, type: "scroll" },
      grid: { left: 56, right: 16, top: 34, bottom: 24 },
      xAxis: { type: "category", data: dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
      yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8", formatter: v => (v/10000).toFixed(1)+"万" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: ports.map((p, idx) => ({ name: p.name, type: "line", showSymbol: false, lineStyle: { width: [3, 6, 7, 8].includes(idx) ? 2.4 : 1.4, color: colors[idx % colors.length] }, data: p.curve.map(x => x[1]) }))
    });
  }

  document.getElementById("hyTbody").innerHTML = (RPT.halfyear || []).map(h => `<tr>
    <td><b>${h.period}</b> (${h.sig_cnt})</td>
    <td>${fh(h.M2_B0_HALF_B3_HALF)}</td><td>${fh(h.M3_B1_OPEN_FULL)}</td><td>${fh(h.M4_B1_HALF_B3_HALF)}</td>
    <td>${fh(h.M6_B2_DIP10)}</td><td>${fh(h.M7_B3_DIP15)}</td><td>${fh(h.M8_TIER_SPLIT)}</td>
  </tr>`).join("");

  document.getElementById("aiDigestBox").value = buildAiDigestText();
}

function buildAiDigestText() {
  const m = RPT.meta || {};
  const L = [];
  L.push(`# V17.1 防踏空买法终极实验室数据摘要`);
  L.push(`样本:${m.stock_cnt}只主板非亏股 | 区间:${m.date_min}~${m.date_max} | V17总信号:${m.total_v17_signals}个(S级${m.s_signals}/纯A级${m.a_only_signals}) | 扣费:${m.fee_pct}%+滑点:${m.slip_pct}%`);
  L.push(`\n## 1. 无上帝视角踏空大解剖（4个互斥次日走势桶）`);
  (RPT.buckets || []).forEach(b => {
    L.push(`- ${b.label}: ${b.cnt}个(${b.pct}%) 均开${b.avg_op1}% | T0尾盘买(卖7T5)=${b.b0_s7.win}%/${b.b0_s7.avg}% | T0尾盘买(卖10T5)=${b.b0_s10.win}%/${b.b0_s10.avg}% | T+1开盘买(卖7T5)=${b.b1_s7.win}%/${b.b1_s7.avg}% | -1.5%低吸(卖7T5)=${b.b3_s7.win}%/${b.b3_s7.avg}%`);
  });
  L.push(`\n## 2. 8大无未来函数买法终极PK`);
  (RPT.entry_table || []).forEach(r => {
    L.push(`- ${r.name}: 成交${r.filled_cnt}(${r.fill_rate}%, ${r.full_cnt}满/${r.half_cnt}半) | 卖7T5=${r.s7.win}%/${r.s7.avg}%(PF${r.s7.pf}/连亏${r.s7.max_cl}/加权产出${r.w_sum_s7}%) | 卖10T5=${r.s10.win}%/${r.s10.avg}%(PF${r.s10.pf}/加权产出${r.w_sum_s10}%)`);
  });
  L.push(`\n## 3. 10万元真实账户10大方案决战`);
  (RPT.portfolios || []).forEach(p => {
    L.push(`- ${p.name}: 期末¥${p.final_eq}(赚${p.profit_rmb >= 0 ? '+' : ''}${p.profit_rmb}) | 年化${p.cagr}% | 回撤-${p.max_dd}% | 年化/回撤=${p.calmar}x | ${p.trades}笔 | 胜${p.win}% | 均${p.avg}% | PF${p.pf} | 盈利月${p.win_months} | 利用率${p.util_pct}% | 缺钱${p.missed_cnt}`);
  });
  L.push(`\n## 4. 4个半年度跨周期验真(卖7·T+5)`);
  (RPT.halfyear || []).forEach(h => {
    L.push(`- ${h.period}(总${h.sig_cnt}): M2尾盘双枪(${h.M2_B0_HALF_B3_HALF.cnt}笔/${h.M2_B0_HALF_B3_HALF.win}%/${h.M2_B0_HALF_B3_HALF.avg}%) | M3平低开(${h.M3_B1_OPEN_FULL.cnt}笔/${h.M3_B1_OPEN_FULL.win}%/${h.M3_B1_OPEN_FULL.avg}%) | M4次日双枪(${h.M4_B1_HALF_B3_HALF.cnt}笔/${h.M4_B1_HALF_B3_HALF.win}%/${h.M4_B1_HALF_B3_HALF.avg}%) | M6轻绿1.0(${h.M6_B2_DIP10.cnt}笔/${h.M6_B2_DIP10.win}%/${h.M6_B2_DIP10.avg}%) | M7温和1.5(${h.M7_B3_DIP15.cnt}笔/${h.M7_B3_DIP15.win}%/${h.M7_B3_DIP15.avg}%) | M8分级双枪(${h.M8_TIER_SPLIT.cnt}笔/${h.M8_TIER_SPLIT.win}%/${h.M8_TIER_SPLIT.avg}%)`);
  });
  return L.join("\n");
}

function selectAiBox() {
  const box = document.getElementById("aiDigestBox");
  if (!box) return;
  box.scrollIntoView({ behavior: "smooth", block: "center" });
  box.focus(); box.select();
  try { box.setSelectionRange(0, box.value.length); } catch (_) {}
}

async function copyAiDigest() {
  const txt = buildAiDigestText();
  let ok = false;
  try { if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(txt); ok = true; } } catch (_) {}
  if (!ok) {
    try { const ta = document.createElement("textarea"); ta.value = txt; ta.style.position = "fixed"; ta.style.opacity = "0"; document.body.appendChild(ta); ta.focus(); ta.select(); ok = document.execCommand("copy"); ta.remove(); } catch (_) {}
  }
  const toast = document.getElementById("copyToast");
  if (toast) {
    toast.className = "copy-toast show";
    toast.textContent = ok ? `✅ 已复制完整 V17.1 防踏空买法数据（${txt.length}字），直接粘贴发给 AI 即可！` : "⚠️ 浏览器拦截自动复制，已为你全选底部文本框，长按复制即可。";
  }
  if (!ok) selectAiBox();
  else ["btnCopyAi", "btnCopyAiBot"].forEach(id => { const b = document.getElementById(id); if (b) { const old = b.textContent; b.textContent = "✅ 已复制"; setTimeout(() => { b.textContent = old; }, 2200); } });
}

window.addEventListener("resize", () => { if (EQ_CHART) EQ_CHART.resize(); });
renderAll();
</script>
</body>
</html>
"""


def main():
    t0 = time.time()
    print(f"🎯 启动 V17.1 防踏空买法终极实验室（{BT_MAX_STOCKS}只主板非亏股 × {BT_DAYS}日）...", flush=True)
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return
    idx_dates = sorted(idx_map.keys())
    idx_closes = [float(idx_map[d][4]) for d in idx_dates]
    sh_bull20_map = {
        d: (True if idx_i < 19 else bool(idx_closes[idx_i] >= sum(idx_closes[idx_i - 19:idx_i + 1]) / 20.0))
        for idx_i, d in enumerate(idx_dates)
    }
    v98.preload_peer_benchmarks(days=BT_DAYS)
    _, z1000_map = v98.get_peer_benchmark(50.0, days=BT_DAYS)
    scissor_map = {}
    z_dates = sorted(z1000_map.keys()) if isinstance(z1000_map, dict) else []
    z_pct_map = {}
    for zi in range(1, len(z_dates)):
        c0, c1 = float(z1000_map.get(z_dates[zi - 1]) or 0.0), float(z1000_map.get(z_dates[zi]) or 0.0)
        if c0 > 0 and c1 > 0:
            z_pct_map[z_dates[zi]] = (c1 - c0) / c0 * 100.0
    for d in idx_dates:
        z_p = z_pct_map.get(d)
        scissor_map[d] = v13.check_scissor_guard(float(idx_map[d][3]), z_p) if z_p is not None else False

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)
    pool_q = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if 15.0 <= mv <= 500.0 and q.get("close", 0.0) >= 2.2 and (not bool(q.get("is_loss", False))):
            pool_q.append(q)
    random.Random(42).shuffle(pool_q)
    target_q = pool_q[:BT_MAX_STOCKS]

    loaded_pairs, day_stat = [], {}
    def _fetch_one(q):
        df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
        return None if (df.empty or len(df) < 95) else (q, df)

    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(_fetch_one, q) for q in target_q]
        for idx_f, fut in enumerate(as_completed(futs), start=1):
            pair = fut.result()
            if pair is not None:
                q, df = pair
                loaded_pairs.append(pair)
                c_arr = df["close"].to_numpy(dtype=float)
                d_list = df["date"].tolist()
                for k in range(1, len(c_arr)):
                    pc = c_arr[k - 1]
                    if pc <= 0:
                        continue
                    pct_v = (c_arr[k] - pc) / pc * 100.0
                    st = day_stat.setdefault(d_list[k], [0, 0, 0])
                    st[0] += 1
                    if pct_v > 0.05:
                        st[1] += 1
                    if pct_v <= -9.80:
                        st[2] += 1
            if idx_f % 400 == 0 or idx_f == len(target_q):
                print(f"  K线进度：{idx_f}/{len(target_q)} ｜ 有效 {len(loaded_pairs)} 只（{time.time() - t0:.1f}s）", flush=True)

    breadth_map, up_hist = {}, []
    for d in sorted(day_stat.keys()):
        tot, up_c, dt_c = day_stat[d]
        up_r = round(up_c / tot * 100.0, 1) if tot >= 150 else 50.0
        dt_r = round(dt_c / tot * 100.0, 2) if tot >= 150 else 0.0
        up_hist.append(up_r)
        breadth_map[d] = (up_r, dt_r, round(sum(up_hist[-3:]) / len(up_hist[-3:]), 1))

    all_events = []
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_v171, q, df, idx_map, sh_bull20_map, breadth_map, scissor_map) for q, df in loaded_pairs]
        for fut in as_completed(futs):
            evs = fut.result()
            if evs:
                all_events.extend(evs)

    sim_dates = idx_dates[min(65, len(idx_dates) - 1):]
    report = build_v171_report(all_events, sim_dates, len(loaded_pairs), time.time() - t0)

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\n✅ V17.1 防踏空买法报告已生成：{HTML_OUT}（V17总信号 {report['meta']['total_v17_signals']} 个）", flush=True)
    for b in report["buckets"]:
        print(f"  🔍 {b['label']}: {b['cnt']}个({b['pct']}%) | T0尾盘买={b['b0_s7']['win']}%/{b['b0_s7']['avg']:+.2f}% | T+1开盘买={b['b1_s7']['win']}%/{b['b1_s7']['avg']:+.2f}%", flush=True)
    for p in report["portfolios"]:
        print(f"  💰 {p['name']} -> 期末¥{p['final_eq']} | 年化 {p['cagr']:+.2f}% | 回撤 -{p['max_dd']}% | 胜率 {p['win']}% ({p['trades']}笔)", flush=True)


if __name__ == "__main__":
    main()