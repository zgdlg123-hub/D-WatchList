import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/v172_zt_lab.html"
JSON_OUT = "docs/v172_zt_lab.json"
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
INIT_CAPITAL = 100000.0
MAX_HOLD_DAYS = 8

ZT_POOL_ORDER = ["ZT1_LOW_CLEAN", "ZT1_LOW_ALL", "ZT1_DRAGON_RES", "ZT2_LOW", "ZT_HIGH_TRAP"]
ZT_POOL_CN = {
    "ZT1_LOW_CLEAN": "👑 低位首板·V17滤毒（满血绿+周一~四+60日≤25%+非一字）",
    "ZT1_LOW_ALL": "🔥 低位首板·全天气（60日≤25%·首板非一字）",
    "ZT1_DRAGON_RES": "🐉 低位首板+高灯/共振（≥5灯或2图共振·对齐龙头引擎）",
    "ZT2_LOW": "⚡ 低位二连板（60日≤35%·二板非一字）",
    "ZT_HIGH_TRAP": "💀 高位连板对照（≥3板或60日>35%·验证追高风险）",
}

ZT_ENTRY_ORDER = ["Z1_DIP15", "Z2_WATER0", "Z3_OPEN_GREEN", "Z4_OPEN_MILD", "Z5_HIGH_CHASE"]
ZT_ENTRY_CN = {
    "Z1_DIP15": "🎯 Z1·次日回踩-1.5%分歧低吸（开盘-3%~+3% · +0.25%滑点）",
    "Z2_WATER0": "🟢 Z2·次日回踩0%水面承接吸（开盘-2.5%~+3% · +0.25%滑点）",
    "Z3_OPEN_GREEN": "💎 Z3·次日绿开直接买（开盘-2.5%~0% · 开盘价）",
    "Z4_OPEN_MILD": "🌅 Z4·次日微红开直接买（开盘0%~+3.0% · 开盘价）",
    "Z5_HIGH_CHASE": "🚨 Z5·次日高开>3.5%追买（对照验证高开接盘风险）",
}

ZT_EXIT_ORDER = ["X1_T1_NEXT_CLOSE", "X2_ZT_FAST_T2", "X3_S7_T3", "X4_S7_T5", "X5_S10_T5"]
ZT_EXIT_CN = {
    "X1_T1_NEXT_CLOSE": "⚡ X1·隔日快打（不封板则次日尾盘清·涨停格局）",
    "X2_ZT_FAST_T2": "🚀 X2·龙头快打T+2（-4.5%损/+4%卖半/涨停格局/T+2清）",
    "X3_S7_T3": "🎯 X3·卖7·T+3（-4.5%损/+3%卖半/涨停格局/T+3清）",
    "X4_S7_T5": "🏆 X4·卖7·T+5（-4.5%损/+3%卖半/涨停格局/T+5清）",
    "X5_S10_T5": "👑 X5·卖10·T+5（-4.5%损/+2.5%保本/+6%锁+5%/T+5清）",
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
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0, "big10": 0.0, "worst": 0.0, "max_cl": 0}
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
        "big10": round(sum(1 for v in arr if v >= 10.0) / len(arr) * 100.0, 1),
        "worst": round(float(np.min(arr)), 2),
        "max_cl": max_cl,
    }


def sim_zt_t1_fast(entry, s, buy_bar, fee_pct=0.20):
    """X1: 隔日快打——T+1(买日次日)跌破-4.5%止损，否则若封涨停继续格局至断板，未封板尾盘清"""
    n = s["n"]
    O, L, C = s["O"], s["L"], s["C"]
    sl45 = round(entry * 0.955, 2)
    last_d = min(5, n - 1 - buy_bar)
    if last_d < 1:
        return None, 1
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, l, c = float(O[idx]), float(L[idx]), float(C[idx])
        is_zt = bool(s["zt"][idx])
        if l <= sl45 and (not is_zt):
            return _ret(min(o, sl45), entry, fee_pct), d
        if is_zt and d < last_d:
            continue
        return _ret(c, entry, fee_pct), d
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct), last_d


def sim_zt_s7_flex(entry, s, buy_bar, bad_core, max_d=5, half_tp=3.0, tp_all=7.0, fee_pct=0.20):
    """涨停股通用 卖7/快打家族（含昨板封板防卖飞护盾）"""
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl45, be02 = round(entry * 0.955, 2), round(entry * 1.002, 2)
    tp_h = round(entry * (1.0 + half_tp / 100.0), 2)
    tp_a = round(entry * (1.0 + tp_all / 100.0), 2)
    sold_half, r_a = False, 0.0
    last_d = min(max_d, n - 1 - buy_bar)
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
        if (not sold_half) and h >= tp_h and (not is_zt):
            sold_half = True
            r_a = _ret(max(o, tp_h), entry, fee_pct)
        if is_zt:
            if d == last_d:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
            continue
        if sold_half and h >= tp_a and d >= 2:
            return (0.5 * r_a + 0.5 * _ret(max(o, tp_a), entry, fee_pct)), d
        if bool(bad_core[idx]):
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if d == last_d:
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
    rb = _ret(float(C[buy_bar + last_d]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), last_d


def sim_zt_s10_t5(entry, s, buy_bar, bad_core, fee_pct=0.20):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl45, be02 = round(entry * 0.955, 2), round(entry * 1.002, 2)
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


def run_zt_5_exits(entry, s, buy_bar, bad_core, fee_pct=0.20):
    r1, d1 = sim_zt_t1_fast(entry, s, buy_bar, fee_pct)
    r2, d2 = sim_zt_s7_flex(entry, s, buy_bar, bad_core, max_d=2, half_tp=4.0, tp_all=8.0, fee_pct=fee_pct)
    r3, d3 = sim_zt_s7_flex(entry, s, buy_bar, bad_core, max_d=3, half_tp=3.0, tp_all=7.0, fee_pct=fee_pct)
    r4, d4 = sim_zt_s7_flex(entry, s, buy_bar, bad_core, max_d=5, half_tp=3.0, tp_all=7.0, fee_pct=fee_pct)
    r5, d5 = sim_zt_s10_t5(entry, s, buy_bar, bad_core, fee_pct)
    return {
        "X1_T1_NEXT_CLOSE": (round(r1, 2) if r1 is not None else None, d1),
        "X2_ZT_FAST_T2": (round(r2, 2) if r2 is not None else None, d2),
        "X3_S7_T3": (round(r3, 2) if r3 is not None else None, d3),
        "X4_S7_T5": (round(r4, 2) if r4 is not None else None, d4),
        "X5_S10_T5": (round(r5, 2) if r5 is not None else None, d5),
    }


def analyze_stock_v172(q, df, idx_map, sh_bull20_map, breadth_map, scissor_map):
    mv = float(q.get("float_mv") or 50.0)
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=BT_DAYS)
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=q["capital"], is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=False, chip_lookback=BT_DAYS,
    )
    n = s["n"]
    if n < 95:
        return [], []
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    V = df["vol"].to_numpy(dtype=float) if "vol" in df.columns else np.ones(n, dtype=float)
    dates = s["dates"]
    if bool(q.get("is_loss", False)):
        return [], []
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)

    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    bad_core = (s["r_lei"] | s["m_luo"] | s["zj_luo"] | s["r_luo"] | s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)

    zt_events = []
    v17_core_events = []

    for i in range(65, n - (MAX_HOLD_DAYS + 2)):
        c_i = float(C[i])
        if c_i < 2.2:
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
        is_full_green = bool((not is_scis) and ma3_r >= 45.0)

        nb = i + 1
        buy_date = dates[nb]
        try:
            buy_wd = datetime.date.fromisoformat(buy_date[:10]).weekday()
        except Exception:
            buy_wd = 0
        o1, h1, l1 = float(O[nb]), float(H[nb]), float(L[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        not_one_line_t1 = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
        if not not_one_line_t1:
            continue

        ln = int(s["lights"][i])
        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
        v5_avg = float(np.mean(V[max(0, i - 5):i])) if i >= 5 else float(V[i])
        vol_ratio5 = round((float(V[i]) / v5_avg) if v5_avg > 0 else 1.0, 2)
        c60 = float(C[max(0, i - 60)])
        gain60 = round(((c_i / c60 - 1.0) * 100.0) if c60 > 0 else 0.0, 1)

        # A) V17.0 主战双核事件（作为 10 万元实盘叠加涨停票的对照基座）
        if (not bool(s["zt"][i])) and is_full_green and buy_wd < 4 and (3 <= ln <= 5) and qi_i >= 2 and (1.1 <= vol_ratio5 <= 3.0):
            is_s = (3 <= ln <= 4)
            is_a = (prev_di2 and 3 <= ln <= 5)
            if is_s or is_a:
                dip15 = round(c_i * 0.985, 2)
                if (-3.0 <= op1 <= 1.0) and l1 <= dip15:
                    epx = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
                    if epx > 0:
                        r7, d7 = sim_zt_s7_flex(epx, s, nb, bad_core, max_d=5, half_tp=3.0, tp_all=7.0, fee_pct=FEE_PCT)
                        r10, d10 = sim_zt_s10_t5(epx, s, nb, bad_core, fee_pct=FEE_PCT)
                        if r7 is not None:
                            v17_core_events.append({
                                "sig_date": d_str, "buy_date": buy_date, "code": q["code"],
                                "kind": "V17_S" if is_s else "V17_A",
                                "rank_prio": 80 if is_s else 60,
                                "s7_ret": round(r7, 2), "s7_d": d7,
                                "s10_ret": round(r10, 2) if r10 is not None else round(r7, 2), "s10_d": d10,
                            })
            continue

        # B) 涨停票专项池（T0 当天收盘封涨停！）
        if not bool(s["zt"][i]):
            continue
        # 剔除一字涨停（T0 全天 L == H 的极端无换手板）
        is_t0_one_word = (abs(float(H[i]) - float(L[i])) <= max(0.01, c_i * 0.001))
        if is_t0_one_word:
            continue

        # 计算连板数（1=首板, 2=二板, 3+=高位连板）
        board_cnt = 1
        k = i - 1
        while k >= 0 and bool(s["zt"][k]) and board_cnt < 5:
            board_cnt += 1
            k -= 1

        # 判断涨停类型（实体板 vs 烂板炸过 / 换手强度）
        o_i, l_i = float(O[i]), float(L[i])
        open_low_pct = ((o_i - float(C[i - 1])) / max(float(C[i - 1]), 0.01) * 100.0) if i > 0 else 0.0
        is_entity_zt = (open_low_pct <= 5.5)  # 非大幅高开秒板，属换手实体首板

        pools = []
        if board_cnt == 1 and gain60 <= 25.0:
            pools.append("ZT1_LOW_ALL")
            if is_full_green and buy_wd < 4:
                pools.append("ZT1_LOW_CLEAN")
            if ln >= 5 or qi_i >= 2 or tu_i >= 2:
                pools.append("ZT1_DRAGON_RES")
        elif board_cnt == 2 and gain60 <= 35.0:
            pools.append("ZT2_LOW")
        else:
            pools.append("ZT_HIGH_TRAP")

        # 5 大次日进场方式撮合（无未来函数）
        dip15 = round(c_i * 0.985, 2)
        water0 = round(c_i, 2)
        entries = {}

        # Z1: 次日开盘 -3.0%~+3.0%，回踩 -1.5% 分歧低吸 (+0.25%滑点)
        if (-3.0 <= op1 <= 3.0) and l1 <= dip15:
            epx = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
            entries["Z1_DIP15"] = run_zt_5_exits(epx, s, nb, bad_core, FEE_PCT)

        # Z2: 次日开盘 -2.5%~+3.0%，回踩 0% 水面承接吸 (+0.25%滑点)
        if (-2.5 <= op1 <= 3.0) and l1 <= water0:
            epx = min(h1, round(min(o1, water0) * (1.0 + SLIP_PCT / 100.0), 2))
            entries["Z2_WATER0"] = run_zt_5_exits(epx, s, nb, bad_core, FEE_PCT)

        # Z3: 次日直接绿开 (-2.5%~0%) 开盘价买
        if -2.5 <= op1 <= 0.0:
            entries["Z3_OPEN_GREEN"] = run_zt_5_exits(o1, s, nb, bad_core, FEE_PCT)

        # Z4: 次日平~微红开 (0%~+3.0%) 开盘价买
        if 0.0 < op1 <= 3.0:
            entries["Z4_OPEN_MILD"] = run_zt_5_exits(o1, s, nb, bad_core, FEE_PCT)

        # Z5: 次日高开 > +3.5% 追买（负面对照组）
        if op1 > 3.5:
            entries["Z5_HIGH_CHASE"] = run_zt_5_exits(o1, s, nb, bad_core, FEE_PCT)

        if not entries:
            continue
        zt_events.append({
            "sig_date": d_str, "buy_date": buy_date, "buy_wd": buy_wd,
            "code": q["code"], "name": str(q.get("name") or q["code"]),
            "pools": pools, "board_cnt": board_cnt, "lights": ln,
            "gain60": gain60, "vol_ratio5": vol_ratio5, "op1": round(op1, 2),
            "is_full_green": is_full_green, "is_entity_zt": is_entity_zt,
            "has_kw": bool(qi_i >= 2 or tu_i >= 2),
            "rank_prio": (35 if "ZT1_LOW_CLEAN" in pools else 20) + (5 if ln <= 5 else 0),
            "entries": entries,
        })
    return zt_events, v17_core_events


def simulate_100k_combo(core_events, zt_events, all_trade_dates, name, include_zt=False, zt_pool="ZT1_LOW_CLEAN", zt_entry="Z1_DIP15", zt_exit="X4_S7_T5", zt_weight=0.15, core_sell="s7"):
    """10 万元真实账户对照：纯 V17.0 双核 vs V17.0 双核 + 15%轻仓低位首板分歧低吸"""
    date_to_idx = {d: idx for idx, d in enumerate(all_trade_dates)}
    by_buy = {}

    for e in core_events:
        bd = e["buy_date"]
        if bd in date_to_idx:
            ret_v = e["s7_ret"] if core_sell == "s7" else e["s10_ret"]
            d_v = e["s7_d"] if core_sell == "s7" else e["s10_d"]
            w = 0.45 if e["kind"] == "V17_S" else 0.25
            by_buy.setdefault(bd, []).append({"code": e["code"], "prio": e["rank_prio"], "w": w, "ret": ret_v, "d": d_v, "is_zt": False})

    if include_zt:
        for ze in zt_events:
            if zt_pool not in ze["pools"]:
                continue
            ex_map = ze["entries"].get(zt_entry)
            if not ex_map:
                continue
            rv, dv = ex_map.get(zt_exit, (None, 1))
            if rv is None:
                continue
            bd = ze["buy_date"]
            if bd in date_to_idx:
                by_buy.setdefault(bd, []).append({"code": ze["code"], "prio": ze["rank_prio"], "w": zt_weight, "ret": rv, "d": dv, "is_zt": True})

    for bd in by_buy:
        by_buy[bd].sort(key=lambda x: (x["prio"], x["code"]), reverse=True)

    cash = INIT_CAPITAL
    open_pos, closed_rets, eq_curve = [], [], []
    consec_losses, peak_eq, max_dd, active_days, zt_trades = 0, INIT_CAPITAL, 0.0, 0, 0
    monthly_pnl = {}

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

        cands = by_buy.get(d_str) or []
        bought = 0
        held = {p["code"] for p in open_pos}
        for c in cands:
            if len(open_pos) >= 4 or bought >= 2:
                break
            if c["code"] in held:
                continue
            tot_eq = cash + sum(p["alloc"] for p in open_pos)
            w = c["w"] * (0.5 if consec_losses >= 3 else 1.0)
            alloc = min(cash, tot_eq * w)
            if alloc < 2500.0:
                continue
            cash -= alloc
            open_pos.append({"code": c["code"], "exit_idx": min(d_idx + max(1, int(c["d"])), len(all_trade_dates) - 1), "alloc": alloc, "ret": float(c["ret"])})
            held.add(c["code"])
            bought += 1
            if c["is_zt"]:
                zt_trades += 1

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
    years = max(len(all_trade_dates) / 242.0, 0.25)
    cagr = round(((final_eq / INIT_CAPITAL) ** (1.0 / years) - 1.0) * 100.0, 2) if final_eq > 0 else -100.0
    m = _calc_metrics(closed_rets)
    step = max(1, len(eq_curve) // 90)
    curve_s = eq_curve[::step]
    if eq_curve and curve_s[-1][0] != eq_curve[-1][0]:
        curve_s.append(eq_curve[-1])
    pos_m = sum(1 for v in monthly_pnl.values() if v > 0)
    return {
        "name": name, "final_eq": final_eq, "profit_rmb": round(final_eq - INIT_CAPITAL, 1),
        "cagr": cagr, "max_dd": round(max_dd, 2), "calmar": round(cagr / max(max_dd, 0.5), 2),
        "trades": m["cnt"], "zt_trades": zt_trades, "win": m["win"], "avg": m["avg"], "pf": m["pf"],
        "win_months": f"{pos_m}/{len(monthly_pnl)}", "util_pct": round(active_days / max(len(all_trade_dates), 1) * 100.0, 1),
        "curve": curve_s,
    }


def build_zt_ablation(zt_events):
    """在「低位首板·全天气 + Z1(-1.5%分歧低吸)」上解剖 5 大过滤因子"""
    base = [e for e in zt_events if "ZT1_LOW_ALL" in e["pools"] and "Z1_DIP15" in e["entries"]]
    def _g(rows, lbl):
        m_t2 = _calc_metrics([r["entries"]["Z1_DIP15"]["X2_ZT_FAST_T2"][0] for r in rows])
        m_t5 = _calc_metrics([r["entries"]["Z1_DIP15"]["X4_S7_T5"][0] for r in rows])
        m_10 = _calc_metrics([r["entries"]["Z1_DIP15"]["X5_S10_T5"][0] for r in rows])
        return {"label": lbl, "cnt": len(rows), "t2": m_t2, "s7_t5": m_t5, "s10_t5": m_10}

    return [
        ("1. 灯数分层（低位首板 T0 亮灯数）", [
            _g([r for r in base if r["lights"] <= 4], "3~4灯首板（底部突发首板）"),
            _g([r for r in base if r["lights"] == 5], "5灯首板（趋势转强首板）"),
            _g([r for r in base if r["lights"] >= 6], "6灯满灯首板（情绪最热首板）"),
        ]),
        ("2. 位置与量能质量", [
            _g([r for r in base if r["gain60"] <= 15.0], "极低位首板（60日涨幅 ≤ 15%）"),
            _g([r for r in base if 15.0 < r["gain60"] <= 25.0], "低中位首板（60日涨幅 15%~25%）"),
            _g([r for r in base if 1.2 <= r["vol_ratio5"] <= 3.5], "温和倍量首板（量比 1.2x~3.5x）"),
            _g([r for r in base if r["vol_ratio5"] > 3.5], "爆天量首板（量比 > 3.5x）"),
        ]),
        ("3. 宏观天气 & 星期效应", [
            _g([r for r in base if r["is_full_green"]], "满血绿灯日（3日广度≥45%且无剪刀差）"),
            _g([r for r in base if not r["is_full_green"]], "黄灯/剪刀差日"),
            _g([r for r in base if r["buy_wd"] < 4], "周一 ~ 周四低吸"),
            _g([r for r in base if r["buy_wd"] == 4], "周五低吸"),
        ]),
        ("4. 涨停形态与共振叠加", [
            _g([r for r in base if r["is_entity_zt"]], "实体换手首板（T0开盘 ≤ +5.5%）"),
            _g([r for r in base if not r["is_entity_zt"]], "大幅高开秒板（T0开盘 > +5.5%）"),
            _g([r for r in base if r["has_kw"]], "首板 + 叠加多图关键词[启/突]共振"),
            _g([r for r in base if not r["has_kw"]], "纯首板（无多图关键词共振）"),
        ]),
    ]


def build_v172_report(zt_events, core_events, all_trade_dates, stock_cnt, elapsed_s):
    # 1) 模块一：涨停池 × 5 大次日买法矩阵（以 X4 卖7·T+5 与 X2 快打T+2 展示）
    pool_entry_matrix = {}
    for pk in ZT_POOL_ORDER:
        sub_p = [e for e in zt_events if pk in e["pools"]]
        rows = []
        for ek in ZT_ENTRY_ORDER:
            sub_e = [e for e in sub_p if ek in e["entries"]]
            rows.append({
                "key": ek, "name": ZT_ENTRY_CN[ek],
                "cnt": len(sub_e),
                "x1": _calc_metrics([e["entries"][ek]["X1_T1_NEXT_CLOSE"][0] for e in sub_e]),
                "x2": _calc_metrics([e["entries"][ek]["X2_ZT_FAST_T2"][0] for e in sub_e]),
                "x3": _calc_metrics([e["entries"][ek]["X3_S7_T3"][0] for e in sub_e]),
                "x4": _calc_metrics([e["entries"][ek]["X4_S7_T5"][0] for e in sub_e]),
                "x5": _calc_metrics([e["entries"][ek]["X5_S10_T5"][0] for e in sub_e]),
            })
        pool_entry_matrix[pk] = {"name": ZT_POOL_CN[pk], "total_zt": len(sub_p), "rows": rows}

    # 2) 模块二：低位首板·V17滤毒（ZT1_LOW_CLEAN）在 Z1(-1.5%) 与 Z2(0%水面) 上的 5 大卖法详表
    exit_pk = {}
    clean_zt = [e for e in zt_events if "ZT1_LOW_CLEAN" in e["pools"]]
    for ek in ["Z1_DIP15", "Z2_WATER0", "Z3_OPEN_GREEN"]:
        sub_e = [e for e in clean_zt if ek in e["entries"]]
        exit_pk[ek] = {
            "name": ZT_ENTRY_CN[ek], "cnt": len(sub_e),
            "exits": {xk: _calc_metrics([e["entries"][ek][xk][0] for e in sub_e]) for xk in ZT_EXIT_ORDER},
        }

    # 3) 模块三：10 万元实盘叠加验真（纯 V17.0 双核 vs 叠加 15% 低位首板）
    portfolios = [
        simulate_100k_combo(core_events, zt_events, all_trade_dates, "P1·纯V17.0双核(卖7·T+5 · 基准)", include_zt=False, core_sell="s7"),
        simulate_100k_combo(core_events, zt_events, all_trade_dates, "P2·V17双核 + 15%低位首板Z1(-1.5%低吸·卖7T5)", include_zt=True, zt_pool="ZT1_LOW_CLEAN", zt_entry="Z1_DIP15", zt_exit="X4_S7_T5", zt_weight=0.15, core_sell="s7"),
        simulate_100k_combo(core_events, zt_events, all_trade_dates, "P3·V17双核 + 15%低位首板Z1(-1.5%低吸·快打T2)", include_zt=True, zt_pool="ZT1_LOW_CLEAN", zt_entry="Z1_DIP15", zt_exit="X2_ZT_FAST_T2", zt_weight=0.15, core_sell="s7"),
        simulate_100k_combo(core_events, zt_events, all_trade_dates, "P4·V17双核 + 15%低位首板Z2(0%水面吸·卖7T5)", include_zt=True, zt_pool="ZT1_LOW_CLEAN", zt_entry="Z2_WATER0", zt_exit="X4_S7_T5", zt_weight=0.15, core_sell="s7"),
        simulate_100k_combo(core_events, zt_events, all_trade_dates, "P5·纯V17.0双核(卖10·T+5 · 收益基准)", include_zt=False, core_sell="s10"),
        simulate_100k_combo(core_events, zt_events, all_trade_dates, "P6·V17双核(卖10T5) + 15%低位首板Z1(卖10T5)", include_zt=True, zt_pool="ZT1_LOW_CLEAN", zt_entry="Z1_DIP15", zt_exit="X5_S10_T5", zt_weight=0.15, core_sell="s10"),
    ]

    # 4) 模块四：4 个半年度跨周期打假（低位首板·V17滤毒）
    def _pk(d_str):
        return f"{d_str[:4]}-{'H1' if int(d_str[5:7]) <= 6 else 'H2'}"

    periods = sorted({_pk(e["sig_date"]) for e in zt_events})
    halfyear = []
    for p_k in periods:
        sub = [e for e in clean_zt if _pk(e["sig_date"]) == p_k]
        z1_s = [e["entries"]["Z1_DIP15"] for e in sub if "Z1_DIP15" in e["entries"]]
        z2_s = [e["entries"]["Z2_WATER0"] for e in sub if "Z2_WATER0" in e["entries"]]
        halfyear.append({
            "period": p_k,
            "z1_t2": _calc_metrics([x["X2_ZT_FAST_T2"][0] for x in z1_s]),
            "z1_s7": _calc_metrics([x["X4_S7_T5"][0] for x in z1_s]),
            "z1_s10": _calc_metrics([x["X5_S10_T5"][0] for x in z1_s]),
            "z2_s7": _calc_metrics([x["X4_S7_T5"][0] for x in z2_s]),
        })

    return {
        "meta": {
            "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M"),
            "stock_cnt": stock_cnt, "total_zt_events": len(zt_events),
            "clean_zt1_cnt": len(clean_zt), "v17_core_cnt": len(core_events),
            "date_min": all_trade_dates[0] if all_trade_dates else "",
            "date_max": all_trade_dates[-1] if all_trade_dates else "",
            "fee_pct": FEE_PCT, "slip_pct": SLIP_PCT, "elapsed_s": round(elapsed_s, 1),
        },
        "pool_order": ZT_POOL_ORDER, "exit_order": ZT_EXIT_ORDER, "exit_cn": ZT_EXIT_CN,
        "pool_entry_matrix": pool_entry_matrix, "exit_pk": exit_pk,
        "ablation": build_zt_ablation(zt_events), "portfolios": portfolios, "halfyear": halfyear,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V17.2 涨停低位首板次日分歧低吸专项打假实验室</title>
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
    .tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 9px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 11.6px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .tbl-box { overflow-x: auto; border: 1px solid #1e293b; border-radius: 9px; margin-bottom: 8px; }
    table { width: 100%; border-collapse: collapse; min-width: 620px; font-size: 11.8px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td.left, th.left { text-align: left; }
    .up { color: #f87171; font-weight: 800; }
    .down { color: #4ade80; font-weight: 800; }
    .gold { color: #facc15; font-weight: 800; }
    .sec-hd { font-size: 12.2px; font-weight: 800; color: #38bdf8; margin: 10px 0 5px 0; }
    .chart-box { width: 100%; height: 285px; margin-bottom: 10px; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 240px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.2px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🐉 V17.2 涨停低位首板次日分歧低吸专项打假实验室</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>

    <div class="card">
      <h2>🎯 模块一：涨停分层 × 5 大次日进场方式矩阵（谁真能赚钱、谁是接盘坑）</h2>
      <div class="tabs" id="poolTabs"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">次日(T+1)进场方式</th><th>成交笔数</th><th>隔日快打(X1)</th><th>快打T+2(X2)</th><th>卖7·T+3(X3)</th><th>🏆卖7·T+5(X4)</th><th>👑卖10·T+5(X5)</th></tr></thead>
        <tbody id="peTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>💰 模块二：10 万元实盘叠加验真（纯 V17.0 双核 vs 叠加 15% 低位首板）</h2>
      <div id="eqChart" class="chart-box"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">10万元实盘组合</th><th>期末资产</th><th>净赚(元)</th><th>年化%</th><th>最大回撤%</th><th>年化/回撤</th><th>总笔(含涨停)</th><th>胜率%</th><th>盈亏比</th><th>盈利月</th><th>利用率</th></tr></thead>
        <tbody id="portTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>🔬 模块三：低位首板 -1.5% 分歧低吸 4 大维度因子解剖</h2>
      <div id="abWrap"></div>
    </div>

    <div class="card">
      <h2>📆 模块四：低位首板·V17滤毒 4 个半年度跨周期打假</h2>
      <div class="tbl-box"><table>
        <thead><tr><th>半年度</th><th>Z1(-1.5%)·快打T+2</th><th>Z1(-1.5%)·卖7T+5</th><th>Z1(-1.5%)·卖10T+5</th><th>Z2(0%水面)·卖7T+5</th></tr></thead>
        <tbody id="hyTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用 V17.2 涨停首板专项数据摘要（底部双保险）</h2>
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
let CUR_POOL = "ZT1_LOW_CLEAN";
let EQ_CHART = null;

function fp(v) {
  if (v === null || v === undefined) return "-";
  const n = Number(v);
  return `<span class="${n > 0 ? 'up' : (n < 0 ? 'down' : '')}">${n >= 0 ? '+' : ''}${n.toFixed(2)}%</span>`;
}
function fm(x) { return x && x.cnt ? `<b class="gold">${x.win}%</b> / ${fp(x.avg)} (PF${x.pf})` : "-"; }
function fh(x) { return x && x.cnt ? `${x.cnt}笔/<b>${x.win}%</b>/${fp(x.avg)}` : "0笔"; }
function setPool(pk) { CUR_POOL = pk; renderMatrix(); }

function renderMatrix() {
  document.getElementById("poolTabs").innerHTML = (RPT.pool_order || []).map(pk => {
    const p = RPT.pool_entry_matrix[pk];
    return `<button class="tab ${CUR_POOL === pk ? 'active' : ''}" onclick="setPool('${pk}')">${p.name} (${p.total_zt})</button>`;
  }).join("");
  const p = RPT.pool_entry_matrix[CUR_POOL];
  document.getElementById("peTbody").innerHTML = (p.rows || []).map(r => `<tr>
    <td class="left"><b>${r.name}</b></td><td><b>${r.cnt}</b></td>
    <td>${fm(r.x1)}</td><td>${fm(r.x2)}</td><td>${fm(r.x3)}</td><td>${fm(r.x4)}</td><td>${fm(r.x5)}</td>
  </tr>`).join("");
}

function renderAll() {
  const m = RPT.meta || {};
  document.getElementById("metaLine").textContent =
    `生成：${m.generated_at} ｜ 样本：${m.stock_cnt}只主板非亏股 (${m.date_min}~${m.date_max}) ｜ 有效涨停样本:${m.total_zt_events}笔(低位首板V17滤毒:${m.clean_zt1_cnt}笔) ｜ 扣费${m.fee_pct}%+滑点${m.slip_pct}% ｜ 耗时${m.elapsed_s}s`;

  renderMatrix();

  const ports = RPT.portfolios || [];
  document.getElementById("portTbody").innerHTML = ports.map(p => `<tr>
    <td class="left"><b>${p.name}</b></td><td><b>¥${Number(p.final_eq).toLocaleString()}</b></td>
    <td class="${p.profit_rmb >= 0 ? 'up' : 'down'}">${p.profit_rmb >= 0 ? '+' : ''}${Number(p.profit_rmb).toLocaleString()}</td>
    <td><b class="gold">${p.cagr >= 0 ? '+' : ''}${p.cagr}%</b></td>
    <td class="down">-${p.max_dd}%</td><td><b>${p.calmar}x</b></td>
    <td>${p.trades} (板${p.zt_trades})</td><td><b>${p.win}%</b></td><td>${p.pf}</td><td>${p.win_months}</td><td>${p.util_pct}%</td>
  </tr>`).join("");

  if (typeof echarts !== "undefined" && ports.length) {
    if (EQ_CHART) EQ_CHART.dispose();
    EQ_CHART = echarts.init(document.getElementById("eqChart"));
    const dates = ports[0].curve.map(x => x[0]);
    const colors = ["#38bdf8", "#4ade80", "#f59e0b", "#a855f7", "#facc15", "#f43f5e"];
    EQ_CHART.setOption({
      backgroundColor: "#0b0e14", tooltip: { trigger: "axis" },
      legend: { data: ports.map(p => p.name), textStyle: { color: "#cbd5e1", fontSize: 10 }, type: "scroll" },
      grid: { left: 56, right: 16, top: 34, bottom: 24 },
      xAxis: { type: "category", data: dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
      yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8", formatter: v => (v/10000).toFixed(1)+"万" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: ports.map((p, idx) => ({ name: p.name, type: "line", showSymbol: false, lineStyle: { width: [0, 1, 4, 5].includes(idx) ? 2.2 : 1.5, color: colors[idx % colors.length] }, data: p.curve.map(x => x[1]) }))
    });
  }

  document.getElementById("abWrap").innerHTML = (RPT.ablation || []).map(([t, rows]) => `
    <div class="sec-hd">${t}</div>
    <div class="tbl-box"><table>
      <thead><tr><th class="left">切片条件</th><th>成交笔数</th><th>快打T+2(胜/均/PF)</th><th>卖7·T+5(胜/均/PF)</th><th>卖10·T+5(胜/均/PF)</th></tr></thead>
      <tbody>${rows.map(r => `<tr><td class="left"><b>${r.label}</b></td><td>${r.cnt}</td><td>${fm(r.t2)}</td><td>${fm(r.s7_t5)}</td><td>${fm(r.s10_t5)}</td></tr>`).join("")}</tbody>
    </table></div>
  `).join("");

  document.getElementById("hyTbody").innerHTML = (RPT.halfyear || []).map(h => `<tr>
    <td><b>${h.period}</b></td><td>${fh(h.z1_t2)}</td><td>${fh(h.z1_s7)}</td><td>${fh(h.z1_s10)}</td><td>${fh(h.z2_s7)}</td>
  </tr>`).join("");

  document.getElementById("aiDigestBox").value = buildAiDigestText();
}

function buildAiDigestText() {
  const m = RPT.meta || {};
  const L = [];
  L.push(`# V17.2 涨停低位首板次日分歧低吸专项打假摘要`);
  L.push(`样本:${m.stock_cnt}只主板非亏股 | 区间:${m.date_min}~${m.date_max} | 有效涨停:${m.total_zt_events}笔 | 低位首板V17滤毒:${m.clean_zt1_cnt}笔 | 扣费:${m.fee_pct}%+滑点:${m.slip_pct}%`);
  L.push(`\n## 1. 涨停分层 × 5大次日进场方式`);
  (RPT.pool_order || []).forEach(pk => {
    const p = RPT.pool_entry_matrix[pk];
    L.push(`### ${p.name}(总${p.total_zt}笔)`);
    (p.rows || []).forEach(r => {
      L.push(`- ${r.key}(${r.cnt}笔): 快打T1=${r.x1.win}%/${r.x1.avg}% | 快打T2=${r.x2.win}%/${r.x2.avg}%(PF${r.x2.pf}) | 卖7T3=${r.x3.win}%/${r.x3.avg}% | 卖7T5=${r.x4.win}%/${r.x4.avg}%(PF${r.x4.pf}/连亏${r.x4.max_cl}) | 卖10T5=${r.x5.win}%/${r.x5.avg}%(PF${r.x5.pf})`);
    });
  });
  L.push(`\n## 2. 10万元实盘叠加验真（纯V17双核 vs 叠加15%低位首板）`);
  (RPT.portfolios || []).forEach(p => {
    L.push(`- ${p.name}: 期末¥${p.final_eq}(赚${p.profit_rmb >= 0 ? '+' : ''}${p.profit_rmb}) | 年化${p.cagr}% | 回撤-${p.max_dd}% | 年化/回撤=${p.calmar}x | ${p.trades}笔(含首板${p.zt_trades}笔) | 胜${p.win}% | 均${p.avg}% | PF${p.pf} | 盈利月${p.win_months} | 利用率${p.util_pct}%`);
  });
  L.push(`\n## 3. 低位首板 -1.5% 分歧低吸4维解剖`);
  (RPT.ablation || []).forEach(([t, rows]) => {
    L.push(`### ${t}`);
    rows.forEach(r => L.push(`- ${r.label}(${r.cnt}笔): 快打T2=${r.t2.win}%/${r.t2.avg}% | 卖7T5=${r.s7_t5.win}%/${r.s7_t5.avg}%(PF${r.s7_t5.pf}) | 卖10T5=${r.s10_t5.win}%/${r.s10_t5.avg}%`));
  });
  L.push(`\n## 4. 低位首板V17滤毒4个半年度打假`);
  (RPT.halfyear || []).forEach(h => {
    L.push(`- ${h.period}: Z1快打T2(${h.z1_t2.cnt}笔/${h.z1_t2.win}%/${h.z1_t2.avg}%) | Z1卖7T5(${h.z1_s7.cnt}笔/${h.z1_s7.win}%/${h.z1_s7.avg}%) | Z1卖10T5(${h.z1_s10.cnt}笔/${h.z1_s10.win}%/${h.z1_s10.avg}%) | Z2卖7T5(${h.z2_s7.cnt}笔/${h.z2_s7.win}%/${h.z2_s7.avg}%)`);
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
    toast.textContent = ok ? `✅ 已复制完整 V17.2 涨停首板专项数据（${txt.length}字），直接粘贴发给 AI 即可！` : "⚠️ 浏览器拦截自动复制，已为你全选底部文本框，长按复制即可。";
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
    print(f"🐉 启动 V17.2 涨停低位首板次日分歧低吸专项打假（{BT_MAX_STOCKS}只主板非亏股 × {BT_DAYS}日）...", flush=True)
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

    all_zt, all_core = [], []
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_v172, q, df, idx_map, sh_bull20_map, breadth_map, scissor_map) for q, df in loaded_pairs]
        for fut in as_completed(futs):
            ze, ce = fut.result()
            if ze:
                all_zt.extend(ze)
            if ce:
                all_core.extend(ce)

    sim_dates = idx_dates[min(65, len(idx_dates) - 1):]
    report = build_v172_report(all_zt, all_core, sim_dates, len(loaded_pairs), time.time() - t0)

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\n✅ V17.2 涨停首板专项报告已生成：{HTML_OUT}（有效涨停 {len(all_zt)} 笔 / 低位首板V17滤毒 {report['meta']['clean_zt1_cnt']} 笔）", flush=True)
    for p in report["portfolios"]:
        print(f"  💰 {p['name']} -> 期末¥{p['final_eq']} | 年化 {p['cagr']:+.2f}% | 回撤 -{p['max_dd']}% | 胜率 {p['win']}% ({p['trades']}笔含板{p['zt_trades']})", flush=True)


if __name__ == "__main__":
    main()