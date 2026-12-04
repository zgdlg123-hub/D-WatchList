import datetime
import html
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import core_v98 as v98

# ==================== V18.1 追龙副赛道 · 第二轮精调盲测（D1 + D2 + D5 多维参数网格搜索） ====================
DAYS = int(os.environ.get("DRAGON_LAB_DAYS", "600"))
MAX_STOCKS = int(os.environ.get("DRAGON_LAB_MAX_STOCKS", "4000"))
UNIVERSE_MODE = os.environ.get("DRAGON_LAB_UNIVERSE", "all_mb").strip().lower()
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25
HTML_OUT = "docs/dragon_lab_r2.html"
JSON_OUT = "docs/dragon_lab_r2.json"

VARIANT_NAMES = {
    "D1_TIGHT": "D1严苛锁筹首板(筹峰≤10·底峰≥55%)",
    "D1_BASE": "D1基准锁筹首板(筹峰≤12.5·底峰≥45%)",
    "D1_RELAX": "D1扩容锁筹首板(筹峰≤15·底峰≥35%)",
    "D2_TIGHT": "D2严苛二连板(换手3.5~16%·筹峰≤15)",
    "D2_BASE": "D2基准二连板(换手3.5~18%·筹峰≤18)",
    "D2_RELAX": "D2扩容二连板(60日涨≤55%·换手2.5~22%)",
    "D5_TIGHT": "D5严苛首板回踩(筹峰≤12·缩量≤0.75x)",
    "D5_BASE": "D5基准首板回踩(筹峰≤15·缩量≤0.85x)",
    "D5_RELAX": "D5扩容首板回踩(60日涨≤45%·缩量≤0.92x)",
}

GATE_R2_NAMES = {
    "G1_V18": "G1 V18总闸(20线+广度≥45%+非周五)",
    "G2_EMO": "G2 连板暖盘(炸板<35%+溢价>0+高≥3板)",
    "G4_SMART": "G4 精调双闸(20线+广度≥40%+炸板<40%+非周五)",
}

ENTRY_R2_NAMES = {
    "E1_DIP15": "E1 回踩-1.5%低吸",
    "E3_FLAT0": "E3 回踩0%水面吸",
    "E5_DIP15_SAFE": "E5 -1.5%吸+防当日深阴杀",
}

EXIT_R2_NAMES = {
    "X3_SELL7_T5": "X3 V18卖7·T+5(+3%卖半/+7%清)",
    "X2_LADDER_T5": "X2 阶梯锁利·T+5(+5%保本/+10%锁7%)",
    "X4_TP4_T5": "X4 稳健+4%止盈·T+5(-4.5%硬损)",
}

MIN_TRADES_2Y = 40
MIN_WIN_STD = 60.0
MIN_EV_STD = 1.50
MIN_WIN_HIGH_RR = 55.0
MIN_RR_HIGH_RR = 1.80
MAX_CONSEC_LOSS_LIMIT = 4


def _worker_extract_r2(args):
    q, df_records, idx_map, peer_close_map, peer_name = args
    if not df_records or len(df_records) < 85:
        return None
    df = pd.DataFrame(df_records, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_close_map,
        peer_name=peer_name,
        capital=float(q["capital"]),
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=bool(q.get("has_real_amt", False)),
        chip_lookback=min(len(df), 300),
    )
    n = s["n"]
    dates = s["dates"]
    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
    zt = s["zt"]
    touch_fail = s["touch_fail"]
    board_cnt = s["board_cnt"]
    pct = s["pct"]
    open_pct = s["open_pct"]
    lights = s["lights"]
    scr = s["scr"]
    bot_sup = s["bot_support"]
    g60 = s["gain60"]
    turn = s["real_turn"]
    vr5 = s["vr5"]
    aid = s["alpha_id"]
    ma5 = s["ma5"]
    bbi = s["bbi"]
    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    est_amt = s["est_amt"]

    daily_contrib = []
    for i in range(1, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_zt_i = 1 if bool(zt[i]) else 0
        is_bomb_i = 1 if bool(touch_fail[i]) else 0
        bc_i = int(board_cnt[i]) if is_zt_i else 0
        prev_zt_p = float(pct[i]) if (bool(zt[i - 1]) and not np.isnan(pct[i])) else None
        daily_contrib.append((d, is_up, is_zt_i, is_bomb_i, bc_i, prev_zt_p))

    events = []
    core_events = []
    code = str(q["code"])
    mv = float(q.get("float_mv") or 50.0)
    liq_floor = v98.calc_dynamic_liq_floor(mv)

    for i in range(65, n - 1):
        c_i = float(C[i])
        if c_i < 2.5 or np.isnan(pct[i]):
            continue
        fatal = v98._has_common_fatal_risk(s, i)
        ln = int(lights[i])
        vr5_v = float(vr5[i]) if not np.isnan(vr5[i]) else 1.5
        scr_v = float(scr[i]) if not np.isnan(scr[i]) else 25.0
        bs_v = float(bot_sup[i]) if not np.isnan(bot_sup[i]) else 20.0
        g60_v = float(g60[i]) if not np.isnan(g60[i]) else 50.0
        t_v = float(turn[i]) if not np.isnan(turn[i]) else 5.0
        aid_v = float(aid[i]) if not np.isnan(aid[i]) else 0.0
        is_one_word = abs(float(H[i]) - float(L[i])) <= max(0.01, c_i * 0.001)
        bc_i = int(board_cnt[i])

        fut = []
        for k in range(i + 1, min(n, i + 8)):
            fut.append((
                dates[k],
                round(float(O[k]), 3),
                round(float(H[k]), 3),
                round(float(L[k]), 3),
                round(float(C[k]), 3),
                1 if bool(zt[k]) else 0,
            ))
        if not fut:
            continue

        if (not fatal) and (not bool(zt[i])) and (float(est_amt[i]) >= liq_floor) and (1.1 <= vr5_v <= 3.0):
            if int(qi_cnt[i]) >= 2:
                prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
                if 3 <= ln <= 4:
                    core_events.append({
                        "code": code, "date": dates[i], "tier": "S", "sig_close": round(c_i, 3),
                        "score": round(v98.calc_v156_pick_score(s, i, "LOW_QI", int(qi_cnt[i])), 1),
                        "fut": fut,
                    })
                elif prev_di2 and (3 <= ln <= 5):
                    core_events.append({
                        "code": code, "date": dates[i], "tier": "A", "sig_close": round(c_i, 3),
                        "score": round(v98.calc_v156_pick_score(s, i, "DI_TO_QI", int(qi_cnt[i])), 1),
                        "fut": fut,
                    })

        # --- D1 variants ---
        if bool(zt[i]) and bc_i == 1 and (not is_one_word) and (not fatal) and ln >= 5 and (2.5 <= t_v <= 17.0):
            if g60_v <= 32.0 and scr_v <= 10.0 and bs_v >= 55.0 and vr5_v >= 1.4:
                events.append({"var": "D1_TIGHT", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(95.0 - scr_v + bs_v * 0.25, 1), "fut": fut})
            if g60_v <= 35.0 and scr_v <= 12.5 and bs_v >= 45.0:
                events.append({"var": "D1_BASE", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(90.0 - scr_v + bs_v * 0.2 + aid_v, 1), "fut": fut})
            if g60_v <= 42.0 and scr_v <= 15.0 and bs_v >= 35.0:
                events.append({"var": "D1_RELAX", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(85.0 - scr_v + bs_v * 0.15 + aid_v, 1), "fut": fut})

        # --- D2 variants ---
        prev_one_word = abs(float(H[i - 1]) - float(L[i - 1])) <= max(0.01, float(C[i - 1]) * 0.001)
        if bool(zt[i]) and bc_i == 2 and (not is_one_word) and (not prev_one_word) and (not fatal) and ln >= 5:
            if g60_v <= 38.0 and scr_v <= 15.0 and (3.5 <= t_v <= 16.0):
                events.append({"var": "D2_TIGHT", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(90.0 - scr_v * 0.5 + aid_v * 1.5, 1), "fut": fut})
            if g60_v <= 40.0 and scr_v <= 18.0 and (3.5 <= t_v <= 18.0):
                events.append({"var": "D2_BASE", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(85.0 - scr_v * 0.5 + aid_v * 1.5, 1), "fut": fut})
            if g60_v <= 55.0 and scr_v <= 22.0 and (2.5 <= t_v <= 22.0):
                events.append({"var": "D2_RELAX", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(80.0 - scr_v * 0.4 + aid_v * 1.2, 1), "fut": fut})

        # --- D5 variants ---
        if bool(zt[i - 1]) and int(board_cnt[i - 1]) == 1 and (not prev_one_word) and (not bool(zt[i])) and (not bool(touch_fail[i])) and float(open_pct[i]) < 3.5:
            scr_prev = float(scr[i - 1]) if not np.isnan(scr[i - 1]) else 25.0
            ma5_v = float(ma5[i]) if not np.isnan(ma5[i]) else 0.0
            hold_base = (c_i >= float(L[i - 1]) * 0.995) and (ma5_v <= 0 or c_i >= ma5_v * 0.985)
            v_ratio_pull = (float(V[i]) / float(V[i - 1])) if float(V[i - 1]) > 0 else 1.0
            if hold_base and (-3.5 <= float(pct[i]) <= 1.0):
                if g60_v <= 30.0 and scr_prev <= 12.0 and v_ratio_pull <= 0.75:
                    events.append({"var": "D5_TIGHT", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(88.0 - scr_prev + bs_v * 0.2, 1), "fut": fut})
                if g60_v <= 35.0 and scr_prev <= 15.0 and v_ratio_pull <= 0.85:
                    events.append({"var": "D5_BASE", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(82.0 - scr_prev + bs_v * 0.15, 1), "fut": fut})
                if g60_v <= 45.0 and scr_prev <= 18.0 and v_ratio_pull <= 0.92:
                    events.append({"var": "D5_RELAX", "code": code, "date": dates[i], "sig_close": round(c_i, 3), "score": round(78.0 - scr_prev * 0.7 + bs_v * 0.1, 1), "fut": fut})

    return daily_contrib, events, core_events


def simulate_trade_r2(sig_close, fut, entry_mode, exit_mode):
    if not fut or sig_close <= 0:
        return None
    d1, o1, h1, l1, c1, zt1 = fut[0]
    open_pct = (o1 - sig_close) / sig_close * 100.0
    day1_chg = (c1 - sig_close) / sig_close * 100.0

    entry_px = None
    if entry_mode == "E1_DIP15":
        if -3.0 <= open_pct <= 1.0:
            dip = round(sig_close * 0.985, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E3_FLAT0":
        if -1.0 <= open_pct <= 2.5:
            if l1 <= sig_close + 1e-4:
                entry_px = min(o1, sig_close) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E5_DIP15_SAFE":
        # 避开 T+1 当日大幅放量阴跌收在 -2.5% 以下的真派发日
        if -3.0 <= open_pct <= 1.0 and day1_chg >= -2.5:
            dip = round(sig_close * 0.985, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)

    if entry_px is None or entry_px <= 0:
        return None

    stop45 = entry_px * 0.955
    be_px = entry_px * 1.002

    if exit_mode == "X3_SELL7_T5":
        split30 = entry_px * 1.030
        tp70 = entry_px * 1.070
        half_sold = False
        half_px = 0.0
        for d_idx, (dt, o, h, l, c, is_zt) in enumerate(fut, 1):
            if d_idx == 1:
                continue
            if not half_sold:
                if o <= stop45:
                    return {"net": (o - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
                if l <= stop45 and h < split30:
                    return {"net": -4.5 - FEE_PCT, "days": d_idx, "exit_date": dt}
                if h >= split30:
                    half_sold = True
                    half_px = max(o, split30)
                    if h >= tp70:
                        avg_ex = (half_px + max(o, tp70)) / 2.0
                        return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            else:
                if o <= be_px:
                    avg_ex = (half_px + o) / 2.0
                    return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
                if h >= tp70:
                    avg_ex = (half_px + tp70) / 2.0
                    return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
                if l <= be_px:
                    avg_ex = (half_px + be_px) / 2.0
                    return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if d_idx >= 5 and not is_zt:
                avg_ex = ((half_px + c) / 2.0) if half_sold else c
                return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        dt_last, _, _, _, c_last, _ = fut[-1]
        avg_ex = ((half_px + c_last) / 2.0) if half_sold else c_last
        return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": len(fut), "exit_date": dt_last}

    if exit_mode == "X2_LADDER_T5":
        be_armed = h1 >= entry_px * 1.05
        lock7_armed = h1 >= entry_px * 1.10
        peak = max(entry_px, h1)
        for d_idx, (dt, o, h, l, c, is_zt) in enumerate(fut, 1):
            if d_idx == 1:
                continue
            peak = max(peak, h)
            floor_px = entry_px * 1.07 if lock7_armed else (be_px if be_armed else stop45)
            if peak >= entry_px * 1.10:
                floor_px = max(floor_px, peak * 0.955)
            if o <= floor_px:
                return {"net": (o - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if l <= floor_px and not is_zt:
                return {"net": (floor_px - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if h >= entry_px * 1.10:
                lock7_armed = True
            if h >= entry_px * 1.05:
                be_armed = True
            if d_idx >= 5 and not is_zt:
                return {"net": (c - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        dt_last, _, _, _, c_last, _ = fut[-1]
        return {"net": (c_last - entry_px) / entry_px * 100.0 - FEE_PCT, "days": len(fut), "exit_date": dt_last}

    # X4_TP4_T5: 冲 +4.0% 全仓止盈落袋，跌破 -4.5% 止损，最晚 T+5 清仓
    tp40 = entry_px * 1.040
    for d_idx, (dt, o, h, l, c, is_zt) in enumerate(fut, 1):
        if d_idx == 1:
            continue
        if o <= stop45:
            return {"net": (o - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        if l <= stop45 and not is_zt:
            return {"net": -4.5 - FEE_PCT, "days": d_idx, "exit_date": dt}
        if h >= tp40:
            ex_p = max(o, tp40)
            return {"net": (ex_p - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        if d_idx >= 5 and not is_zt:
            return {"net": (c - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
    dt_last, _, _, _, c_last, _ = fut[-1]
    return {"net": (c_last - entry_px) / entry_px * 100.0 - FEE_PCT, "days": len(fut), "exit_date": dt_last}


def evaluate_r2(events, gate_fn, entry_mode, exit_mode, half_bounds):
    by_day = {}
    for ev in events:
        if gate_fn(ev["date"]):
            by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:2]
        for ev in day_list:
            sim = simulate_trade_r2(ev["sig_close"], ev["fut"], entry_mode, exit_mode)
            if sim is not None:
                trades.append({"date": d, "code": ev["code"], "net": round(sim["net"], 3), "days": sim["days"], "exit_date": sim["exit_date"]})

    cnt = len(trades)
    if cnt == 0:
        return None
    nets = [t["net"] for t in trades]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    win_rate = round(len(wins) / cnt * 100.0, 1)
    avg_net = round(sum(nets) / cnt, 2)
    avg_win = (sum(wins) / len(wins)) if wins else 0.0
    avg_loss = abs(sum(losses) / len(losses)) if losses else 0.01
    pl_ratio = round(avg_win / max(avg_loss, 0.01), 2)

    max_cl = cur_cl = 0
    for x in nets:
        if x <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0

    h_stats = []
    h_pos = 0
    for idx_h, (d_s, d_e) in enumerate(half_bounds):
        sub = [t["net"] for t in trades if d_s <= t["date"] <= d_e]
        if sub:
            av = round(sum(sub) / len(sub), 2)
            wr = round(sum(1 for x in sub if x > 0) / len(sub) * 100.0, 1)
            if av > 0:
                h_pos += 1
            h_stats.append({"h": f"H{idx_h + 1}", "cnt": len(sub), "avg": av, "wr": wr})
        else:
            h_stats.append({"h": f"H{idx_h + 1}", "cnt": 0, "avg": 0.0, "wr": 0.0})

    c1 = cnt >= MIN_TRADES_2Y
    c2 = (win_rate >= MIN_WIN_STD and avg_net >= MIN_EV_STD) or (win_rate >= MIN_WIN_HIGH_RR and pl_ratio >= MIN_RR_HIGH_RR and avg_net >= MIN_EV_STD)
    c3 = h_pos >= 3
    c4 = max_cl <= MAX_CONSEC_LOSS_LIMIT
    passed = bool(c1 and c2 and c3 and c4)
    fails = []
    if not c1:
        fails.append(f"样本不足({cnt}<{MIN_TRADES_2Y})")
    if not c2:
        fails.append(f"胜率/期望不达标(胜{win_rate}%/均{avg_net:+.2f}%/盈亏比{pl_ratio})")
    if not c3:
        fails.append(f"半年度不稳({h_pos}/4正)")
    if not c4:
        fails.append(f"连亏超标({max_cl}次>{MAX_CONSEC_LOSS_LIMIT})")

    return {
        "cnt": cnt, "win_rate": win_rate, "avg_net": avg_net, "sum_net": round(sum(nets), 2),
        "pl_ratio": pl_ratio, "max_cl": max_cl, "worst_trade": round(min(nets), 2),
        "best_trade": round(max(nets), 2), "h_pos": h_pos, "h_stats": h_stats,
        "passed": passed, "fail_reasons": fails, "trades": trades,
    }


def simulate_overlay_r2(core_events, core_gate_fn, dragon_trades=None, dragon_weight=0.15):
    all_orders = []
    by_day = {}
    for ev in core_events:
        if core_gate_fn(ev["date"]):
            by_day.setdefault(ev["date"], []).append(ev)
    for d in sorted(by_day.keys()):
        day_ev = sorted(by_day[d], key=lambda x: (1 if x["tier"] == "S" else 0, x["score"]), reverse=True)[:2]
        for ev in day_ev:
            sim = simulate_trade_r2(ev["sig_close"], ev["fut"], "E1_DIP15", "X3_SELL7_T5")
            if sim is not None:
                w = 0.45 if ev["tier"] == "S" else 0.25
                all_orders.append((ev["date"], sim["exit_date"], w, sim["net"], "CORE"))
    if dragon_trades:
        for tr in dragon_trades:
            all_orders.append((tr["date"], tr["exit_date"], dragon_weight, tr["net"], "DRAGON"))
    all_orders.sort(key=lambda x: (x[0], 0 if x[4] == "CORE" else 1))
    equity = peak_eq = 1.0
    max_dd = 0.0
    active = []
    used_cnt = 0
    for dt_in, dt_out, w, net_pct, kind in all_orders:
        active = [(ex, aw) for ex, aw in active if ex > dt_in]
        avail_w = max(0.0, 1.0 - sum(aw for _, aw in active))
        real_w = min(w, avail_w)
        if real_w < 0.05:
            continue
        equity *= (1.0 + real_w * (net_pct / 100.0))
        active.append((dt_out, real_w))
        used_cnt += 1
        if equity > peak_eq:
            peak_eq = equity
        dd = (peak_eq - equity) / peak_eq * 100.0
        if dd > max_dd:
            max_dd = dd
    tot_ret = round((equity - 1.0) * 100.0, 2)
    return {"trades": used_cnt, "total_ret_pct": tot_ret, "max_dd_pct": round(max_dd, 2), "calmar": round(tot_ret / max(max_dd, 0.1), 2)}


def build_r2_copy_text(rep):
    base = rep.get("portfolio_base") or {}
    hbs = rep.get("half_bounds") or []
    hb_str = " | ".join(f"H{i+1}:{s}~{e}" for i, (s, e) in enumerate(hbs))
    lines = [
        "【🔬 V18.1 追龙副赛道 · 第二轮精调盲测成绩单 · 发给16人委员会分析】",
        f"生成时间：{rep.get('generated_at', '-')} | 样本：{rep.get('stock_count', 0)}只主板股 | 区间：{rep.get('date_range', '-')}",
        f"4半年度切片：{hb_str}",
        f"V18.0主战基准：{base.get('trades', 0)}笔 | 累计收益 {base.get('total_ret_pct', 0):+.2f}% | 最大回撤 -{base.get('max_dd_pct', 0):.2f}% | 收益回撤比 {base.get('calmar', 0)}",
        f"第二轮总组合：{rep.get('total_combos', 0)}组 | ✅通过全部4条硬红线：{rep.get('passed_count', 0)}组",
        "",
        "=== 一、9个精调变体各自最佳表现（D1/D2/D5全覆盖） ===",
    ]
    for r in (rep.get("variant_bests") or []):
        ov = r.get("overlay") or {}
        ov_s = f"叠加V18:{ov.get('total_ret_pct', 0):+.1f}%/回撤-{ov.get('max_dd_pct', 0):.2f}%" if ov else "叠加:-"
        hs = "/".join(f"{x['h']}:{x['avg']:+.1f}%({x['cnt']})" for x in (r.get("h_stats") or []))
        st = "✅PASS" if r.get("passed") else f"❌{' ; '.join(r.get('fail_reasons') or [])}"
        lines.append(
            f"- {r['var']}({r['var_name']}) | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> {r['cnt']}笔 胜{r['win_rate']}% 均{r['avg_net']:+.2f}% 盈亏比{r['pl_ratio']} 连亏{r['max_cl']} {r['h_pos']}/4正({hs}) | {ov_s} | {st}"
        )
    lines.append("")
    lines.append("=== 二、第二轮总榜 TOP 25 ===")
    for idx, r in enumerate((rep.get("leaderboard") or [])[:25], 1):
        ov = r.get("overlay") or {}
        ov_s = f"叠加:{ov.get('total_ret_pct', 0):+.1f}%/DD-{ov.get('max_dd_pct', 0):.2f}%" if ov else ""
        hs = "/".join(f"{x['h']}:{x['avg']:+.1f}%({x['cnt']})" for x in (r.get("h_stats") or []))
        st = "✅PASS" if r.get("passed") else f"❌{(r.get('fail_reasons') or ['未达标'])[0]}"
        lines.append(
            f"{idx:02d}. {st} | {r['var']} | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> {r['cnt']}笔 胜{r['win_rate']}% 均{r['avg_net']:+.2f}% 盈亏比{r['pl_ratio']} 连亏{r['max_cl']} {r['h_pos']}/4正({hs}) {ov_s}"
        )
    lines.append("")
    lines.append("请16人委员会结合第一轮与第二轮数据，最终拍板哪些追龙副赛道及参数正式写入 V18.1！")
    return "\n".join(lines)


def render_r2_html(rep):
    esc = html.escape
    passed = [x for x in rep["leaderboard"] if x["passed"]]
    base_pf = rep["portfolio_base"]
    copy_txt = build_r2_copy_text(rep)

    def _h_str(hs):
        return " / ".join(f"{x['h']}:{x['avg']:+.1f}%({x['cnt']})" for x in hs)

    rows_html = []
    for idx, r in enumerate(rep["leaderboard"][:35], 1):
        st_b = '<span class="ok">✅ 通过4红线</span>' if r["passed"] else f'<span class="bad">❌ {esc(r["fail_reasons"][0])}</span>'
        ov = r.get("overlay") or {}
        ov_t = f"收益 {ov.get('total_ret_pct', 0):+.1f}% / 回撤 -{ov.get('max_dd_pct', 0):.2f}%" if ov else "-"
        rows_html.append(
            f"<tr class='{'pass-row' if r['passed'] else ''}'>"
            f"<td>{idx}</td>"
            f"<td style='text-align:left;'><b>{esc(r['var_name'])}</b><div class='sub'>{esc(r['gate_name'])}</div></td>"
            f"<td>{esc(r['entry_name'])}<div class='sub'>{esc(r['exit_name'])}</div></td>"
            f"<td><b>{r['cnt']}</b></td>"
            f"<td><b>{r['win_rate']}%</b></td>"
            f"<td class='{'up' if r['avg_net'] > 0 else 'dn'}'><b>{r['avg_net']:+.2f}%</b></td>"
            f"<td>{r['pl_ratio']}</td>"
            f"<td>{r['max_cl']}次</td>"
            f"<td><b>{r['h_pos']}/4正</b><div class='sub'>{esc(_h_str(r['h_stats']))}</div></td>"
            f"<td>{ov_t}</td>"
            f"<td>{st_b}</td>"
            f"</tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🔬 V18.1 追龙副赛道第二轮精调盲测成绩单</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1320px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; display: inline-flex; align-items: center; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 240px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; }}
    .meta {{ font-size: 12px; color: #94a3b8; margin-bottom: 10px; line-height: 1.6; }}
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 12px; font-size: 12.6px; line-height: 1.65; }}
    .tbox {{ overflow-x: auto; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 980px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    tr.pass-row td {{ background: rgba(20, 83, 45, 0.25); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🔬 V18.1 追龙副赛道 · 第二轮精调盲测成绩单（D1 + D2 + D5）</h1>
      <a class="btn-sub" href="./index.html">← 返回 V18.0 主驾驶舱</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制第二轮成绩单发给委员会</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制第二轮精调成绩单！直接切回聊天框粘贴发给我即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如浏览器拦截剪贴板，可全选下方文本手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="meta">
      生成时间：{esc(rep["generated_at"])} ｜ 样本：{rep["stock_count"]} 只主板股 · {rep["date_range"]}<br>
      硬成本：买滑点 +0.25% + 双边费 0.20%（严格 T+1 卖出） ｜ 验收4红线：≥40笔 · 胜率≥60%&均益≥+1.5%(或胜≥55%&盈亏比≥1.8) · ≥3/4半年度为正 · 最大连亏≤4次
    </div>
    <div class="sum-box">
      • <b>V18.0 主战双核基准</b>：{base_pf["trades"]} 笔 ｜ 累计收益 <b class="up">{base_pf["total_ret_pct"]:+.2f}%</b> ｜ 最大回撤 <b class="dn">-{base_pf["max_dd_pct"]:.2f}%</b> ｜ 收益/回撤比 <b>{base_pf["calmar"]}</b><br>
      • <b>第二轮精调结果</b>：共测 <b>{rep["total_combos"]}</b> 组（9变体 × 3滤网 × 3买法 × 3卖法），通过全部 4 条硬红线共 <b style="color:#4ade80;">{len(passed)}</b> 组！
    </div>
    <div class="tbox">
      <table>
        <thead>
          <tr><th>#</th><th>精调变体 / 滤网</th><th>买法 / 卖法</th><th>笔数</th><th>胜率</th><th>扣费均益</th><th>盈亏比</th><th>最大连亏</th><th>4半年度切片</th><th>+15%副仓叠加V18</th><th>验收结论</th></tr>
        </thead>
        <tbody>{"".join(rows_html)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(msg) {{
      var el = document.getElementById("copyToast");
      if (!el) return;
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(window._copyToastTimer);
      window._copyToastTimer = setTimeout(function() {{ el.classList.remove("show"); }}, 6000);
    }}
    function fallbackCopy(text) {{
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed"; ta.style.top = "-9999px"; ta.style.left = "-9999px";
      ta.setAttribute("readonly", "");
      document.body.appendChild(ta); ta.focus(); ta.select();
      try {{ ta.setSelectionRange(0, ta.value.length); }} catch (e) {{}}
      var ok = false;
      try {{ ok = document.execCommand("copy"); }} catch (e) {{ ok = false; }}
      document.body.removeChild(ta);
      return ok;
    }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox");
      var btn = document.getElementById("btnCopyAi");
      var text = box ? box.value : "";
      if (!text) return;
      var onOk = function() {{
        if (btn) {{ btn.textContent = "✅ 已复制！快去聊天框粘贴"; setTimeout(function() {{ btn.textContent = "📋 一键复制第二轮成绩单发给委员会"; }}, 3500); }}
        showCopyToast("✅ 已复制第二轮精调成绩单！直接切回聊天框粘贴发给我即可。");
      }};
      var onFail = function() {{
        var rw = document.getElementById("rawWrap");
        if (rw) rw.classList.add("show");
        selectAllRaw();
        showCopyToast("⚠️ 浏览器限制自动剪贴板，已为你展开纯文本框并全选，请点一下「复制」。");
      }};
      if (navigator.clipboard && window.isSecureContext) {{
        navigator.clipboard.writeText(text).then(onOk).catch(function() {{ if (fallbackCopy(text)) onOk(); else onFail(); }});
      }} else {{
        if (fallbackCopy(text)) onOk(); else onFail();
      }}
    }}
    function toggleRawText() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.toggle("show"); }}
    function selectAllRaw() {{ var box = document.getElementById("aiCopyBox"); if (!box) return; box.focus(); box.select(); try {{ box.setSelectionRange(0, box.value.length); }} catch (e) {{}} }}
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    t0 = time.time()
    print(f"🔬 启动 V18.1 第二轮精调盲测（days={DAYS}, max_stocks={MAX_STOCKS}, universe={UNIVERSE_MODE}）...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt, days=DAYS)
    if not idx_map:
        print("❌ 获取上证指数历史失败，退出。", flush=True)
        return
    idx_dates = sorted(idx_map.keys())
    sh_c_list = [float(idx_map[d][4]) for d in idx_dates]
    sh_ma20_arr = v98.ma(np.array(sh_c_list, dtype=float), 20)
    sh_bull20_map = {idx_dates[k]: bool(not np.isnan(sh_ma20_arr[k]) and sh_c_list[k] >= sh_ma20_arr[k]) for k in range(len(idx_dates))}

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    targets = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm or q["close"] < 2.0:
            continue
        if UNIVERSE_MODE == "non_loss_15_500":
            mv = float(q.get("float_mv") or 0.0)
            if q.get("is_loss") or not (15.0 <= mv <= 500.0):
                continue
        targets.append(q)
    targets.sort(key=lambda x: x["code"])
    targets = targets[:MAX_STOCKS]

    tasks = []
    def _dl_one(q):
        df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=DAYS, qfq=True)
        if df.empty or len(df) < 85:
            return None
        q_copy = dict(q)
        q_copy["has_real_amt"] = has_real_amt
        peer_name, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=DAYS)
        recs = list(df[["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]].itertuples(index=False, name=None))
        return (q_copy, recs, idx_map, peer_map, peer_name)

    with ThreadPoolExecutor(max_workers=24) as ex:
        for fut in as_completed([ex.submit(_dl_one, q) for q in targets]):
            res = fut.result()
            if res is not None:
                tasks.append(res)

    day_stat = {}
    all_events = []
    all_core_events = []
    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_extract_r2, tasks, chunksize=20):
            if res is None:
                continue
            d_contrib, evs, c_evs = res
            all_events.extend(evs)
            all_core_events.extend(c_evs)
            for d, is_up, is_zt, is_bomb, bc, pzt_p in d_contrib:
                st = day_stat.setdefault(d, [0, 0, 0, 0, 0, 0.0, 0])
                st[0] += 1; st[1] += is_up; st[2] += is_zt; st[3] += is_bomb
                if bc > st[4]:
                    st[4] = bc
                if pzt_p is not None:
                    st[5] += pzt_p; st[6] += 1

    all_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(tasks) * 0.4))
    mkt_day = {}
    up_hist = []
    for d in all_dates:
        tot, up, zt_c, bomb_c, max_b, pzt_sum, pzt_n = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3 = sum(up_hist[-3:]) / len(up_hist[-3:])
        bomb_r = (bomb_c / (zt_c + bomb_c) * 100.0) if (zt_c + bomb_c) > 0 else 50.0
        pzt_prem = (pzt_sum / pzt_n) if pzt_n > 0 else 0.0
        mkt_day[d] = {
            "sh_bull20": sh_bull20_map.get(d, True), "up_ratio": up_r, "ma3_up": ma3,
            "bomb_rate": bomb_r, "max_board": max_b, "pzt_prem": pzt_prem,
            "is_friday": (datetime.date.fromisoformat(d).weekday() == 4),
        }

    eval_dates = all_dates[65:] if len(all_dates) > 100 else all_dates
    q_len = max(1, len(eval_dates) // 4)
    half_bounds = [
        (eval_dates[0], eval_dates[min(len(eval_dates) - 1, q_len - 1)]),
        (eval_dates[min(len(eval_dates) - 1, q_len)], eval_dates[min(len(eval_dates) - 1, 2 * q_len - 1)]),
        (eval_dates[min(len(eval_dates) - 1, 2 * q_len)], eval_dates[min(len(eval_dates) - 1, 3 * q_len - 1)]),
        (eval_dates[min(len(eval_dates) - 1, 3 * q_len)], eval_dates[-1]),
    ]

    def _gate_fn(gk):
        def _fn(d):
            m = mkt_day.get(d)
            if not m:
                return False
            if gk == "G1_V18":
                return m["sh_bull20"] and (m["up_ratio"] >= 45.0) and (m["ma3_up"] >= 45.0) and (not m["is_friday"])
            if gk == "G2_EMO":
                return (m["bomb_rate"] < 35.0) and (m["pzt_prem"] > 0.0) and (m["max_board"] >= 3) and (not m["is_friday"])
            return m["sh_bull20"] and (m["up_ratio"] >= 40.0) and (m["bomb_rate"] < 40.0) and (not m["is_friday"])
        return _fn

    base_pf = simulate_overlay_r2(all_core_events, _gate_fn("G1_V18"), dragon_trades=None)
    ev_by_var = {vk: [] for vk in VARIANT_NAMES}
    for ev in all_events:
        ev_by_var[ev["var"]].append(ev)

    leaderboard = []
    total_combos = 0
    for vk, v_name in VARIANT_NAMES.items():
        evs = ev_by_var[vk]
        for gk, g_name in GATE_R2_NAMES.items():
            gfn = _gate_fn(gk)
            for ek, e_name in ENTRY_R2_NAMES.items():
                for xk, x_name in EXIT_R2_NAMES.items():
                    total_combos += 1
                    res = evaluate_r2(evs, gfn, ek, xk, half_bounds)
                    if not res or res["cnt"] < 12:
                        continue
                    leaderboard.append({
                        "var": vk, "var_name": v_name, "gate": gk, "gate_name": g_name,
                        "entry": ek, "entry_name": e_name, "exit": xk, "exit_name": x_name, **res,
                    })

    leaderboard.sort(key=lambda x: (1 if x["passed"] else 0, x["h_pos"], x["avg_net"], x["win_rate"]), reverse=True)
    best_by_var_idx = {}
    for idx, rec in enumerate(leaderboard):
        if rec["var"] not in best_by_var_idx:
            best_by_var_idx[rec["var"]] = idx

    for idx, rec in enumerate(leaderboard):
        if rec["passed"] or idx < 25 or idx in set(best_by_var_idx.values()):
            ov = simulate_overlay_r2(all_core_events, _gate_fn("G1_V18"), dragon_trades=rec["trades"], dragon_weight=0.15)
            rec["overlay"] = ov
            if rec["passed"] and (ov["total_ret_pct"] <= base_pf["total_ret_pct"] or (ov["max_dd_pct"] - base_pf["max_dd_pct"]) > 1.0):
                rec["passed"] = False
                rec["fail_reasons"].append(f"叠加V18后回撤放大(+{ov['max_dd_pct'] - base_pf['max_dd_pct']:.2f}%)")
        rec.pop("trades", None)

    leaderboard.sort(key=lambda x: (1 if x["passed"] else 0, x["h_pos"], x["avg_net"], x["win_rate"]), reverse=True)
    variant_bests = []
    seen_vb = set()
    for rec in leaderboard:
        if rec["var"] not in seen_vb:
            seen_vb.add(rec["var"])
            variant_bests.append(rec)
    variant_bests.sort(key=lambda x: list(VARIANT_NAMES.keys()).index(x["var"]))

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(tasks),
        "date_range": f"{eval_dates[0]} ~ {eval_dates[-1]} ({len(eval_dates)}交易日)",
        "half_bounds": half_bounds,
        "total_combos": total_combos,
        "portfolio_base": base_pf,
        "passed_count": sum(1 for x in leaderboard if x["passed"]),
        "variant_bests": variant_bests,
        "leaderboard": leaderboard[:60],
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_r2_html(rep)
    print(f"✅ 第二轮盲测完成（耗时 {time.time() - t0:.1f}s），通过 {rep['passed_count']}/{total_combos} 组 -> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()