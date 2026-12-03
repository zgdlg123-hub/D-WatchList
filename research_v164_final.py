import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/v164_final_report.html"
JSON_OUT = "docs/v164_final_report.json"
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
INIT_CAPITAL = 100000.0
MAX_HOLD_DAYS = 15

POOL_ORDER = ["CLEAN_DUAL", "CLEAN_LOW_QI", "CLEAN_DI_TO_QI", "RAW_DUAL", "OLD_5POOLS"]
POOL_CN = {
    "CLEAN_DUAL": "🏆 V16.4封版双核（已切4大毒瘤）",
    "CLEAN_LOW_QI": "👑 S级·3~4灯启（已切4毒瘤）",
    "CLEAN_DI_TO_QI": "🔥 A级·底→启（已切4毒瘤）",
    "RAW_DUAL": "📊 原始双核（未切毒瘤对照）",
    "OLD_5POOLS": "📦 旧版5模型全合池（对照）",
}

BUY_ORDER = ["B0_TAIL_NOW", "B1_OPEN_FLAT", "B2_DIP10_REAL", "B3_DIP15_REAL", "B4_DIP20_REAL"]
BUY_CN = {
    "B0_TAIL_NOW": "⚡ B0·T0尾盘直买(14:55收稳·0踏空)",
    "B1_OPEN_FLAT": "🌅 B1·T+1平低开直买(-3%~+1%开盘价)",
    "B2_DIP10_REAL": "🟢 B2·T+1轻绿低吸-1.0%(+0.25%滑点)",
    "B3_DIP15_REAL": "🎯 B3·T+1温和低吸-1.5%(+0.25%滑点·主力)",
    "B4_DIP20_REAL": "💎 B4·T+1深绿低吸-2.0%(+0.25%滑点)",
}

EXIT_ORDER = [
    "X_S10_T3",
    "X_S10_T5",
    "X_S7_T3",
    "X_S7_T4",
    "X_S7_T5",
    "X_S7_T6",
    "X_S7_T7",
    "X_S7_T5_TP4",
    "X_S7_T5_WAIVE",
    "X_S7_T5_SL40",
    "X_S7_T5_SL50",
    "X_S7_T5_SL55",
]
EXIT_CN = {
    "X_S10_T3": "👑 卖10·T+3（旧主力：-4.5%损/+2.5%保本/+6%锁+5%）",
    "X_S10_T5": "👑 卖10·T+5（全仓宽限5天：-4.5%损/+2.5%保本/+6%锁+5%）",
    "X_S7_T3": "🎯 卖7·T+3（-4.5%损/+3%卖半/余半保本/T+3清）",
    "X_S7_T4": "📆 卖7·T+4（高原检验：最晚T+4清）",
    "X_S7_T5": "🏆 卖7·T+5（新王基准：-4.5%损/+3%卖半/余半保本/T+5清）",
    "X_S7_T6": "📆 卖7·T+6（高原检验：最晚T+6清）",
    "X_S7_T7": "📆 卖7·T+7（高原检验：最晚T+7清）",
    "X_S7_T5_TP4": "💰 卖7·T+5·+4%卖半（提高卖半门槛至+4%）",
    "X_S7_T5_WAIVE": "🚀 卖7·T+5+主升豁免（T+5盈≥8%站5日线破线才清）",
    "X_S7_T5_SL40": "🛡️ 止损检验·-4.0%损 + 卖7·T+5",
    "X_S7_T5_SL50": "🛡️ 止损检验·-5.0%损 + 卖7·T+5",
    "X_S7_T5_SL55": "🛡️ 止损检验·-5.5%损 + 卖7·T+5",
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
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0, "big10": 0.0, "worst": 0.0, "max_cl": 0, "sum_ret": 0.0}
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
        "sum_ret": round(sum(arr), 1),
    }


def sim_sell10(entry, s, buy_bar, bad_core, max_d=3, sl_pct=4.5, fee_pct=0.20):
    """全仓版卖10（支持 T+3 / T+5 对比）：返回 (净收益%, 持有天数, 退出原因)"""
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl_px = round(entry * (1.0 - sl_pct / 100.0), 2)
    be02 = round(entry * 1.002, 2)
    tp25, tp50, tp60 = round(entry * 1.025, 2), round(entry * 1.050, 2), round(entry * 1.060, 2)
    arm_be = False
    last_d = min(max_d, n - 1 - buy_bar)
    if last_d < 1:
        return None, 1, "DATA_END"
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        is_zt = bool(s["zt"][idx])
        fl = be02 if arm_be else sl_px
        if l <= fl and (not is_zt):
            return _ret(min(o, fl), entry, fee_pct), d, ("BE_EXIT" if arm_be else f"SL_{sl_pct:.1f}")
        if d >= 2 and h >= tp60 and (not is_zt):
            return _ret(max(o, tp50 if c < tp50 else c), entry, fee_pct), d, "LOCK_5"
        if bool(bad_core[idx]) and (not is_zt):
            return _ret(c, entry, fee_pct), d, "BAD_TAG"
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if d == last_d:
            return _ret(c, entry, fee_pct), d, f"T{max_d}_END"
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct), last_d, f"T{max_d}_END"


def sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=3.0, tp_all_pct=7.0, waive_trend=False, fee_pct=0.20):
    """
    卖7精细化家族（统一支持 T+3~T+7 高原、止损 -4.0%~-5.5%、卖半 +3%/+4%、以及强股主升豁免）：
    返回 (净收益%, 持有天数, 退出原因)
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s.get("ma5")
    sl_px = round(entry * (1.0 - sl_pct / 100.0), 2)
    be02 = round(entry * 1.002, 2)
    tp_h = round(entry * (1.0 + half_tp_pct / 100.0), 2)
    tp_all = round(entry * (1.0 + tp_all_pct / 100.0), 2)
    sold_half, r_a = False, 0.0
    waived = False
    peak_px = entry
    hard_cap = min(12 if waive_trend else max_d, n - 1 - buy_bar)
    if hard_cap < 1:
        return None, 1, "DATA_END"
    for d in range(1, hard_cap + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        if h > peak_px:
            peak_px = h
        is_zt = bool(s["zt"][idx])
        fl = be02 if sold_half else sl_px
        if l <= fl and (not is_zt):
            rb = _ret(min(o, fl), entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, ("HALF_BE" if sold_half else f"SL_{sl_pct:.1f}")
        if (not sold_half) and h >= tp_h:
            sold_half = True
            r_a = _ret(max(o, tp_h), entry, fee_pct)
        if is_zt:
            if d == hard_cap:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, "ZT_CAP"
            continue
        if (not waive_trend) and sold_half and h >= tp_all and d >= 2:
            return (0.5 * r_a + 0.5 * _ret(max(o, tp_all), entry, fee_pct)), d, f"TP_{tp_all_pct:.0f}"
        if bool(bad_core[idx]):
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, "BAD_TAG"
        if d == max_d:
            if waive_trend and sold_half:
                m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
                pnl_c = (c / entry - 1.0) * 100.0
                if pnl_c >= 8.0 and (m5v <= 0 or c >= m5v * 0.996):
                    waived = True
                    continue
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, f"T{max_d}_END"
        elif d > max_d and waived:
            m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
            dd_pct = ((peak_px - c) / peak_px * 100.0) if peak_px > 0 else 0.0
            if (m5v > 0 and c < m5v * 0.996) or dd_pct >= 7.5 or d == hard_cap:
                rb = _ret(c, entry, fee_pct)
                return (0.5 * r_a + 0.5 * rb), d, "WAIVE_MA5_EXIT"
    rb = _ret(float(C[buy_bar + hard_cap]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), hard_cap, "CAP_END"


def run_all_12_exits(entry, s, buy_bar, bad_core, fee_pct=0.20):
    specs = {
        "X_S10_T3": sim_sell10(entry, s, buy_bar, bad_core, max_d=3, sl_pct=4.5, fee_pct=fee_pct),
        "X_S10_T5": sim_sell10(entry, s, buy_bar, bad_core, max_d=5, sl_pct=4.5, fee_pct=fee_pct),
        "X_S7_T3": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=3, sl_pct=4.5, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T4": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=4, sl_pct=4.5, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T5": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T6": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=6, sl_pct=4.5, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T7": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=7, sl_pct=4.5, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T5_TP4": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=4.0, fee_pct=fee_pct),
        "X_S7_T5_WAIVE": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=3.0, waive_trend=True, fee_pct=fee_pct),
        "X_S7_T5_SL40": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=4.0, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T5_SL50": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=5.0, half_tp_pct=3.0, fee_pct=fee_pct),
        "X_S7_T5_SL55": sim_sell7_flex(entry, s, buy_bar, bad_core, max_d=5, sl_pct=5.5, half_tp_pct=3.0, fee_pct=fee_pct),
    }
    return {k: (round(v[0], 2) if v[0] is not None else None, v[1], v[2]) for k, v in specs.items()}


def analyze_stock_v164(q, df, idx_map, sh_bull20_map, breadth_map, scissor_map):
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
    is_loss = bool(q.get("is_loss", False))
    if is_loss:
        return [], []
    is_low_val = bool(q.get("is_low_val", False))
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)

    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    xi_cnt = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
    bad_core = (s["r_lei"] | s["m_luo"] | s["zj_luo"] | s["r_luo"] | s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)

    sig_events = []  # 每个 T0 信号记录 5 大买法撮合情况（用于买法矩阵 & 成交率统计）
    dip15_events = []  # B3_DIP15_REAL 成交事件（用于 12 卖法矩阵、4毒瘤瀑布、10万账户模拟、2026-H2尸检）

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
        is_full_green = bool((not is_scis) and ma3_r >= 45.0)

        ln = int(s["lights"][i])
        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        xi_i = int(xi_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2

        v5_avg = float(np.mean(V[max(0, i - 5):i])) if i >= 5 else float(V[i])
        vol_ratio5 = round((float(V[i]) / v5_avg) if v5_avg > 0 else 1.0, 2)
        c60 = float(C[max(0, i - 60)])
        gain60 = round(((c_i / c60 - 1.0) * 100.0) if c60 > 0 else 0.0, 1)

        is_raw_low_qi = (qi_i >= 2 and ln <= 4)
        is_clean_low_qi = (qi_i >= 2 and 3 <= ln <= 4)  # 切除毒瘤1：0~2灯
        is_raw_di_qi = (qi_i >= 2 and prev_di2)
        is_clean_di_qi = (qi_i >= 2 and prev_di2 and ln >= 3)  # 底→启同样剔除0~2灯极弱区
        is_raw_dual = bool(is_raw_low_qi or is_raw_di_qi)

        r_bb = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        is_old_5 = bool(is_raw_dual or tu_i >= 2 or xi_i >= 2 or r_bb.get("passed"))
        if not is_old_5:
            continue

        nb = i + 1
        buy_date = dates[nb]
        try:
            buy_wd = datetime.date.fromisoformat(buy_date[:10]).weekday()  # 0=Mon..4=Fri
        except Exception:
            buy_wd = 0
        o1, h1, l1, c1 = float(O[nb]), float(H[nb]), float(L[nb]), float(C[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        not_one_line = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
        open_win_ok = bool(not_one_line and (-3.0 <= op1 <= 1.0))

        # 4 大毒瘤逐一标记
        pass_p1_lights = bool(is_clean_low_qi or is_clean_di_qi)  # 毒瘤1：剔除 0~2灯
        pass_p2_weather = is_full_green                            # 毒瘤2：剔除黄灯/剪刀差
        pass_p3_weekday = (buy_wd < 4)                             # 毒瘤3：剔除周五买入
        pass_p4_vol = (1.1 <= vol_ratio5 <= 3.0)                   # 毒瘤4：剔除爆天量(>3.0x)
        is_clean_dual = bool(pass_p1_lights and pass_p2_weather and pass_p3_weekday and pass_p4_vol)

        # 排序分（仅用T0已知特征）
        rank_prio = (
            (50 if is_clean_low_qi else (36 if is_clean_di_qi else 18))
            + (10 if (is_clean_low_qi and is_clean_di_qi) else 0)
            + (6 if qi_i >= 3 else 0)
            + (4 if gain60 <= 18.0 else 0)
        )

        # A) 5 大买法撮合（针对 CLEAN_DUAL 信号全量记录成交率与收益）
        if is_clean_dual:
            buy_res = {}
            # B0: 尾盘直买（T0收盘买入，从T+1起算）
            ex_b0_s10 = sim_sell10(c_i, s, i, bad_core, max_d=5, sl_pct=4.5, fee_pct=FEE_PCT)
            ex_b0_s7 = sim_sell7_flex(c_i, s, i, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=3.0, fee_pct=FEE_PCT)
            buy_res["B0_TAIL_NOW"] = {
                "filled": True, "buy_date": d_str,
                "s10_t5": round(ex_b0_s10[0], 2) if ex_b0_s10[0] is not None else None,
                "s7_t5": round(ex_b0_s7[0], 2) if ex_b0_s7[0] is not None else None,
                "hold_d": ex_b0_s7[1],
            }
            # B1: 次日平低开直买
            if open_win_ok:
                ex_b1_s10 = sim_sell10(o1, s, nb, bad_core, max_d=5, sl_pct=4.5, fee_pct=FEE_PCT)
                ex_b1_s7 = sim_sell7_flex(o1, s, nb, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=3.0, fee_pct=FEE_PCT)
                buy_res["B1_OPEN_FLAT"] = {
                    "filled": True, "buy_date": buy_date,
                    "s10_t5": round(ex_b1_s10[0], 2) if ex_b1_s10[0] is not None else None,
                    "s7_t5": round(ex_b1_s7[0], 2) if ex_b1_s7[0] is not None else None,
                    "hold_d": ex_b1_s7[1],
                }
            else:
                buy_res["B1_OPEN_FLAT"] = {"filled": False}
            # B2 / B3 / B4: 次日回踩 -1.0% / -1.5% / -2.0% + 0.25%滑点
            for bk, dip_mult in [("B2_DIP10_REAL", 0.990), ("B3_DIP15_REAL", 0.985), ("B4_DIP20_REAL", 0.980)]:
                dip_px = round(c_i * dip_mult, 2)
                if open_win_ok and l1 <= dip_px:
                    epx = min(h1, round(min(o1, dip_px) * (1.0 + SLIP_PCT / 100.0), 2))
                    ex_s10 = sim_sell10(epx, s, nb, bad_core, max_d=5, sl_pct=4.5, fee_pct=FEE_PCT)
                    ex_s7 = sim_sell7_flex(epx, s, nb, bad_core, max_d=5, sl_pct=4.5, half_tp_pct=3.0, fee_pct=FEE_PCT)
                    buy_res[bk] = {
                        "filled": True, "buy_date": buy_date,
                        "s10_t5": round(ex_s10[0], 2) if ex_s10[0] is not None else None,
                        "s7_t5": round(ex_s7[0], 2) if ex_s7[0] is not None else None,
                        "hold_d": ex_s7[1],
                    }
                else:
                    buy_res[bk] = {"filled": False}
            sig_events.append({
                "sig_date": d_str, "buy_date": buy_date, "code": q["code"],
                "is_clean_low_qi": is_clean_low_qi, "is_clean_di_qi": is_clean_di_qi,
                "rank_prio": rank_prio, "buys": buy_res,
            })

        # B) B3_DIP15_REAL 主战成交事件
        dip15 = round(c_i * 0.985, 2)
        if not (open_win_ok and l1 <= dip15):
            continue
        entry = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
        if entry <= 0:
            continue
        exits = run_all_12_exits(entry, s, nb, bad_core, FEE_PCT)
        dip15_events.append({
            "sig_date": d_str,
            "buy_date": buy_date,
            "buy_wd": buy_wd,
            "code": q["code"],
            "name": str(q.get("name") or q["code"]),
            "lights": ln,
            "vol_ratio5": vol_ratio5,
            "op1": round(op1, 2),
            "up_r": up_r,
            "ma3_r": ma3_r,
            "is_scis": is_scis,
            "is_full_green": is_full_green,
            "is_raw_dual": is_raw_dual,
            "is_raw_low_qi": is_raw_low_qi,
            "is_raw_di_qi": is_raw_di_qi,
            "is_clean_dual": is_clean_dual,
            "is_clean_low_qi": bool(is_clean_low_qi and pass_p2_weather and pass_p3_weekday and pass_p4_vol),
            "is_clean_di_qi": bool(is_clean_di_qi and pass_p2_weather and pass_p3_weekday and pass_p4_vol),
            "pass_p1_lights": pass_p1_lights,
            "pass_p2_weather": pass_p2_weather,
            "pass_p3_weekday": pass_p3_weekday,
            "pass_p4_vol": pass_p4_vol,
            "rank_prio": rank_prio,
            "exits": exits,
        })
    return sig_events, dip15_events


def simulate_100k_port(events, all_trade_dates, name, filter_fn, get_ret_hold_fn, pos_fn, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True):
    date_to_idx = {d: idx for idx, d in enumerate(all_trade_dates)}
    by_buy_date = {}
    for e in events:
        if not filter_fn(e):
            continue
        ret_h = get_ret_hold_fn(e)
        if ret_h is None or ret_h[0] is None:
            continue
        bd = ret_h[2]
        if bd in date_to_idx:
            by_buy_date.setdefault(bd, []).append((e, ret_h[0], ret_h[1]))
    for bd in by_buy_date:
        by_buy_date[bd].sort(key=lambda x: (x[0]["rank_prio"], x[0]["code"]), reverse=True)

    cash = INIT_CAPITAL
    open_pos = []
    closed_rets = []
    consec_losses = 0
    eq_curve = []
    peak_eq, max_dd, active_days = INIT_CAPITAL, 0.0, 0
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

        cands = by_buy_date.get(d_str) or []
        bought = 0
        held = {p["code"] for p in open_pos}
        tot_eq = cash + sum(p["alloc"] for p in open_pos)
        for e, ret_pct, hold_d in cands:
            if len(open_pos) >= max_pos_cnt or bought >= max_daily_buy:
                break
            if e["code"] in held:
                continue
            w = pos_fn(e)
            if loss_streak_cut and consec_losses >= 3:
                w *= 0.5
            alloc = min(cash, tot_eq * w)
            if alloc < 3000.0:
                continue
            cash -= alloc
            open_pos.append({
                "code": e["code"],
                "exit_idx": min(d_idx + max(1, int(hold_d)), len(all_trade_dates) - 1),
                "alloc": alloc,
                "ret": float(ret_pct),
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
        "name": name, "final_eq": final_eq, "profit_rmb": round(final_eq - INIT_CAPITAL, 1),
        "total_ret": total_ret, "cagr": cagr, "max_dd": round(max_dd, 2),
        "trades": m["cnt"], "win": m["win"], "avg": m["avg"], "pf": m["pf"], "max_cl": m["max_cl"],
        "util_pct": round(active_days / max(len(all_trade_dates), 1) * 100.0, 1),
        "win_months": f"{pos_m}/{len(monthly_pnl)}", "curve": curve_s,
    }


def build_v164_report(sig_events, dip15_events, all_trade_dates, stock_cnt, elapsed_s):
    # 1) 4大毒瘤切除瀑布表（在 B3_DIP15_REAL + 卖7·T+5 & 卖10·T+3 上逐刀验证）
    raw_d = [e for e in dip15_events if e["is_raw_dual"]]
    step1 = [e for e in raw_d if e["pass_p1_lights"]]
    step2 = [e for e in step1 if e["pass_p2_weather"]]
    step3 = [e for e in step2 if e["pass_p3_weekday"]]
    step4 = [e for e in step3 if e["pass_p4_vol"]]
    waterfall = []
    for lbl, sub in [
        ("0. 原始双核（未切毒瘤）", raw_d),
        ("1. 切除毒瘤①：剔除0~2灯极弱启", step1),
        ("2. 切除毒瘤②：仅满血绿灯(0%黄灯/剪刀差)", step2),
        ("3. 切除毒瘤③：仅周一~周四(0%周五)", step3),
        ("4. 切除毒瘤④：量比1.1~3.0x(V16.4封版)", step4),
    ]:
        m_s10 = _calc_metrics([e["exits"]["X_S10_T3"][0] for e in sub])
        m_s7t5 = _calc_metrics([e["exits"]["X_S7_T5"][0] for e in sub])
        m_s10t5 = _calc_metrics([e["exits"]["X_S10_T5"][0] for e in sub])
        waterfall.append({"label": lbl, "cnt": len(sub), "s10_t3": m_s10, "s7_t5": m_s7t5, "s10_t5": m_s10t5})

    # 2) 5 大买法精细化矩阵（在 V16.4 封版双核信号全集上比较成交率、胜率、单笔均益、总产出）
    tot_sig = len(sig_events)
    buy_matrix = []
    for bk in BUY_ORDER:
        filled = [e["buys"][bk] for e in sig_events if e["buys"].get(bk, {}).get("filled")]
        m_s7 = _calc_metrics([x["s7_t5"] for x in filled])
        m_s10 = _calc_metrics([x["s10_t5"] for x in filled])
        buy_matrix.append({
            "key": bk, "name": BUY_CN[bk],
            "total_sig": tot_sig, "filled_cnt": len(filled),
            "fill_rate": round(len(filled) / max(tot_sig, 1) * 100.0, 1),
            "s7_t5": m_s7, "s10_t5": m_s10,
        })

    # 3) 12 大卖法精细化矩阵（含 T+3~T+7 高原 & 止损 -4.0%~-5.5% 高原）
    pools_data = {}
    for pk in POOL_ORDER:
        if pk == "CLEAN_DUAL":
            sub = [e for e in dip15_events if e["is_clean_dual"]]
        elif pk == "CLEAN_LOW_QI":
            sub = [e for e in dip15_events if e["is_clean_low_qi"]]
        elif pk == "CLEAN_DI_TO_QI":
            sub = [e for e in dip15_events if e["is_clean_di_qi"]]
        elif pk == "RAW_DUAL":
            sub = [e for e in dip15_events if e["is_raw_dual"]]
        else:
            sub = dip15_events
        pools_data[pk] = {
            "name": POOL_CN[pk], "cnt": len(sub),
            "exits": {ek: _calc_metrics([e["exits"][ek][0] for e in sub]) for ek in EXIT_ORDER},
        }

    # 4) 10 万元真实实盘账户 6 大方案对比
    portfolios = [
        simulate_100k_port(
            dip15_events, all_trade_dates, "P1·旧版5模型均分25% + 卖10·T+3（旧基准）",
            filter_fn=lambda e: True,
            get_ret_hold_fn=lambda e: (e["exits"]["X_S10_T3"][0], e["exits"]["X_S10_T3"][1], e["buy_date"]),
            pos_fn=lambda e: 0.25, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=False,
        ),
        simulate_100k_port(
            dip15_events, all_trade_dates, "P2·V16.4封版双核·稳健仓(S35/A20) + 卖7·T+5",
            filter_fn=lambda e: e["is_clean_dual"],
            get_ret_hold_fn=lambda e: (e["exits"]["X_S7_T5"][0], e["exits"]["X_S7_T5"][1], e["buy_date"]),
            pos_fn=lambda e: 0.35 if e["is_clean_low_qi"] else 0.20, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True,
        ),
        simulate_100k_port(
            dip15_events, all_trade_dates, "P3·V16.4封版双核·进取仓(S50/A30) + 卖7·T+5",
            filter_fn=lambda e: e["is_clean_dual"],
            get_ret_hold_fn=lambda e: (e["exits"]["X_S7_T5"][0], e["exits"]["X_S7_T5"][1], e["buy_date"]),
            pos_fn=lambda e: 0.50 if e["is_clean_low_qi"] else 0.30, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True,
        ),
        simulate_100k_port(
            dip15_events, all_trade_dates, "P4·V16.4封版双核·进取仓(S50/A30) + 卖10·T+5",
            filter_fn=lambda e: e["is_clean_dual"],
            get_ret_hold_fn=lambda e: (e["exits"]["X_S10_T5"][0], e["exits"]["X_S10_T5"][1], e["buy_date"]),
            pos_fn=lambda e: 0.50 if e["is_clean_low_qi"] else 0.30, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True,
        ),
        simulate_100k_port(
            dip15_events, all_trade_dates, "P5·V16.4封版双核·进取仓(S50/A30) + 卖7·T+5主升豁免",
            filter_fn=lambda e: e["is_clean_dual"],
            get_ret_hold_fn=lambda e: (e["exits"]["X_S7_T5_WAIVE"][0], e["exits"]["X_S7_T5_WAIVE"][1], e["buy_date"]),
            pos_fn=lambda e: 0.50 if e["is_clean_low_qi"] else 0.30, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True,
        ),
        simulate_100k_port(
            sig_events, all_trade_dates, "P6·V16.4封版双核·B1平低开直买(S40/A25) + 卖7·T+5",
            filter_fn=lambda e: e["buys"]["B1_OPEN_FLAT"].get("filled"),
            get_ret_hold_fn=lambda e: (e["buys"]["B1_OPEN_FLAT"]["s7_t5"], e["buys"]["B1_OPEN_FLAT"]["hold_d"], e["buys"]["B1_OPEN_FLAT"]["buy_date"]),
            pos_fn=lambda e: 0.40 if e["is_clean_low_qi"] else 0.25, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True,
        ),
    ]

    # 5) 4 个半年度分期打假 + 2026-H2 逐笔解剖尸检表
    def _pk(d_str):
        return f"{d_str[:4]}-{'H1' if int(d_str[5:7]) <= 6 else 'H2'}"

    periods = sorted({_pk(e["sig_date"]) for e in dip15_events if e["is_raw_dual"]})
    halfyear = []
    for p_k in periods:
        sub_raw = [e for e in dip15_events if e["is_raw_dual"] and _pk(e["sig_date"]) == p_k]
        sub_cln = [e for e in dip15_events if e["is_clean_dual"] and _pk(e["sig_date"]) == p_k]
        halfyear.append({
            "period": p_k,
            "raw_s10": _calc_metrics([e["exits"]["X_S10_T3"][0] for e in sub_raw]),
            "cln_s10_t3": _calc_metrics([e["exits"]["X_S10_T3"][0] for e in sub_cln]),
            "cln_s7_t5": _calc_metrics([e["exits"]["X_S7_T5"][0] for e in sub_cln]),
            "cln_s10_t5": _calc_metrics([e["exits"]["X_S10_T5"][0] for e in sub_cln]),
        })

    wd_cn = ["一", "二", "三", "四", "五", "六", "日"]
    autopsy_26h2 = []
    for e in sorted([x for x in dip15_events if x["is_raw_dual"] and _pk(x["sig_date"]) == "2026-H2"], key=lambda x: x["sig_date"]):
        poisons = []
        if not e["pass_p1_lights"]:
            poisons.append(f"{e['lights']}灯")
        if not e["pass_p2_weather"]:
            poisons.append("剪刀差" if e["is_scis"] else f"3日均{e['ma3_r']}%")
        if not e["pass_p3_weekday"]:
            poisons.append("周五")
        if not e["pass_p4_vol"]:
            poisons.append(f"量比{e['vol_ratio5']}x")
        pool_lbl = ("双合" if (e["is_raw_low_qi"] and e["is_raw_di_qi"]) else ("低灯启" if e["is_raw_low_qi"] else "底→启"))
        autopsy_26h2.append({
            "sig_date": e["sig_date"], "buy_date": e["buy_date"],
            "wd": "周" + wd_cn[e["buy_wd"]],
            "code": e["code"], "name": e["name"], "pool": pool_lbl,
            "lights": e["lights"], "vol_r": e["vol_ratio5"], "op1": e["op1"],
            "weather": "满血绿" if e["is_full_green"] else ("剪刀差" if e["is_scis"] else f"弱3日({e['ma3_r']}%)"),
            "clean_ok": e["is_clean_dual"],
            "poisons": " / ".join(poisons) if poisons else "✅通过",
            "s10_t3": e["exits"]["X_S10_T3"][0],
            "s7_t5": e["exits"]["X_S7_T5"][0],
            "s7_t5_why": e["exits"]["X_S7_T5"][2],
            "s10_t5": e["exits"]["X_S10_T5"][0],
        })

    return {
        "meta": {
            "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M"),
            "stock_cnt": stock_cnt,
            "date_min": all_trade_dates[0] if all_trade_dates else "",
            "date_max": all_trade_dates[-1] if all_trade_dates else "",
            "clean_sig_cnt": tot_sig,
            "clean_dip15_cnt": len(step4),
            "raw_dual_cnt": len(raw_d),
            "fee_pct": FEE_PCT, "slip_pct": SLIP_PCT, "elapsed_s": round(elapsed_s, 1),
        },
        "pool_order": POOL_ORDER, "exit_order": EXIT_ORDER, "exit_cn": EXIT_CN,
        "waterfall": waterfall, "buy_matrix": buy_matrix,
        "pools": pools_data, "portfolios": portfolios,
        "halfyear": halfyear, "autopsy_26h2": autopsy_26h2,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V16.4 封版定型实验室 · 4毒瘤切除 × 买卖法高原 × 2026-H2尸检</title>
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
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 11.8px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .tbl-box { overflow-x: auto; border: 1px solid #1e293b; border-radius: 9px; margin-bottom: 8px; }
    table { width: 100%; border-collapse: collapse; min-width: 600px; font-size: 11.8px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td.left, th.left { text-align: left; }
    .up { color: #f87171; font-weight: 800; }
    .down { color: #4ade80; font-weight: 800; }
    .gold { color: #facc15; font-weight: 800; }
    .chart-box { width: 100%; height: 280px; margin-bottom: 10px; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 240px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.2px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🏆 V16.4 封版定型实验室 · 4毒瘤切除 × 买卖法高原 × 10万实盘 × 2026-H2尸检</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>

    <div class="card">
      <h2>🔪 模块一：4 大毒瘤逐刀切除瀑布（验证每一刀是否真提胜率与收益）</h2>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">切除阶段</th><th>成交笔数</th><th>卖10·T+3(胜/均/PF)</th><th>🏆卖7·T+5(胜/均/PF/连亏)</th><th>👑卖10·T+5(胜/均/PF/连亏)</th></tr></thead>
        <tbody id="wfTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>🎯 模块二：5 大买法精细化 PK（在 V16.4 封版双核上验证成交率 × 单笔收益）</h2>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">买入方式</th><th>成交/总信号</th><th>成交率%</th><th>卖7·T+5 胜率/均益/PF</th><th>卖7·T+5 累计产出</th><th>卖10·T+5 胜率/均益/PF</th><th>卖10·T+5 累计产出</th></tr></thead>
        <tbody id="buyTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>🛡️ 模块三：12 大卖法精细化 &amp; 参数高原防过拟合检验（T+3~T+7 × 止损-4.0%~-5.5%）</h2>
      <div class="tabs" id="poolTabs"></div>
      <div id="platChart" class="chart-box" style="height:240px;"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">卖出规则</th><th>笔数</th><th>胜率%</th><th>单笔均益%</th><th>中位%</th><th>盈亏比</th><th>赚≥10%</th><th>最惨单笔</th><th>最大连亏</th></tr></thead>
        <tbody id="exitTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>💰 模块四：10 万元真实账户 6 大方案模拟（稳健仓 vs 进取仓 vs 平低开直买）</h2>
      <div id="eqChart" class="chart-box"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">10万元实盘方案</th><th>期末资产</th><th>净赚(元)</th><th>总收益%</th><th>年化%</th><th>最大回撤%</th><th>笔数</th><th>胜率%</th><th>盈亏比</th><th>盈利月</th><th>利用率</th></tr></thead>
        <tbody id="portTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>📆 模块五：4 个半年度分期打假 &amp; 2026-H2 滑铁卢逐笔解剖尸检</h2>
      <div class="tbl-box"><table>
        <thead><tr><th>半年度</th><th>原始双核·卖10T3</th><th>封版双核·卖10T3</th><th>🏆封版双核·卖7T5</th><th>👑封版双核·卖10T5</th></tr></thead>
        <tbody id="hyTbody"></tbody>
      </table></div>
      <div class="tbl-box"><table>
        <thead><tr><th>信号日</th><th>买日(星期)</th><th>股票</th><th>形态</th><th>灯/量比/开盘</th><th>天气</th><th>V16.4拦截</th><th>卖10·T3</th><th>卖7·T5(原因)</th><th>卖10·T5</th></tr></thead>
        <tbody id="autTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用完整封版定型数据摘要（底部双保险）</h2>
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
let CUR_POOL = "CLEAN_DUAL";
let EQ_CHART = null, PLAT_CHART = null;

function fp(v) {
  if (v === null || v === undefined) return "-";
  const n = Number(v);
  return `<span class="${n > 0 ? 'up' : (n < 0 ? 'down' : '')}">${n >= 0 ? '+' : ''}${n.toFixed(2)}%</span>`;
}
function setPool(pk) { CUR_POOL = pk; renderExits(); }

function renderExits() {
  document.getElementById("poolTabs").innerHTML = (RPT.pool_order || []).map(pk => {
    const p = RPT.pools[pk];
    return `<button class="tab ${CUR_POOL === pk ? 'active' : ''}" onclick="setPool('${pk}')">${p.name} (${p.cnt})</button>`;
  }).join("");
  const p = RPT.pools[CUR_POOL];
  document.getElementById("exitTbody").innerHTML = (RPT.exit_order || []).map(ek => {
    const m = p.exits[ek] || {};
    return `<tr><td class="left"><b>${RPT.exit_cn[ek]}</b></td><td>${m.cnt}</td><td><b class="gold">${m.win}%</b></td><td>${fp(m.avg)}</td><td>${fp(m.med)}</td><td>${m.pf}</td><td>${m.big10}%</td><td>${fp(m.worst)}</td><td>${m.max_cl}</td></tr>`;
  }).join("");
  if (typeof echarts !== "undefined") {
    if (PLAT_CHART) PLAT_CHART.dispose();
    PLAT_CHART = echarts.init(document.getElementById("platChart"));
    const keys = ["X_S7_T3", "X_S7_T4", "X_S7_T5", "X_S7_T6", "X_S7_T7"];
    const lbls = ["T+3", "T+4", "T+5", "T+6", "T+7"];
    PLAT_CHART.setOption({
      backgroundColor: "#0b0e14", tooltip: { trigger: "axis" },
      legend: { data: ["卖7胜率%", "卖7单笔均益%"], textStyle: { color: "#cbd5e1", fontSize: 11 } },
      grid: { left: 46, right: 46, top: 32, bottom: 24 },
      xAxis: { type: "category", data: lbls, axisLabel: { color: "#cbd5e1" } },
      yAxis: [
        { type: "value", name: "胜率%", min: 40, max: 90, axisLabel: { color: "#facc15" }, splitLine: { lineStyle: { color: "#1b2230" } } },
        { type: "value", name: "均益%", axisLabel: { color: "#4ade80" }, splitLine: { show: false } }
      ],
      series: [
        { name: "卖7胜率%", type: "line", yAxisIndex: 0, data: keys.map(k => (p.exits[k]||{}).win || 0), lineStyle: { width: 2.5, color: "#facc15" }, itemStyle: { color: "#facc15" } },
        { name: "卖7单笔均益%", type: "bar", yAxisIndex: 1, barWidth: 32, data: keys.map(k => (p.exits[k]||{}).avg || 0), itemStyle: { color: "rgba(74,222,128,0.7)" } },
      ]
    });
  }
}

function renderAll() {
  const m = RPT.meta || {};
  document.getElementById("metaLine").textContent =
    `生成：${m.generated_at} ｜ 样本：${m.stock_cnt}只主板非亏股 (${m.date_min}~${m.date_max}) ｜ 封版信号:${m.clean_sig_cnt}个 / -1.5%成交:${m.clean_dip15_cnt}笔 ｜ 扣费${m.fee_pct}%+滑点${m.slip_pct}% ｜ 耗时${m.elapsed_s}s`;

  const fmtM = (x, showCl=false) => x && x.cnt ? `<b class="gold">${x.win}%</b> / ${fp(x.avg)} / PF ${x.pf}${showCl ? ` / ${x.max_cl}连亏` : ""}` : "-";
  document.getElementById("wfTbody").innerHTML = (RPT.waterfall || []).map(w => `<tr>
    <td class="left"><b>${w.label}</b></td><td><b>${w.cnt}</b></td>
    <td>${fmtM(w.s10_t3)}</td><td>${fmtM(w.s7_t5, true)}</td><td>${fmtM(w.s10_t5, true)}</td>
  </tr>`).join("");

  document.getElementById("buyTbody").innerHTML = (RPT.buy_matrix || []).map(b => `<tr>
    <td class="left"><b>${b.name}</b></td><td>${b.filled_cnt}/${b.total_sig}</td><td><b>${b.fill_rate}%</b></td>
    <td>${fmtM(b.s7_t5)}</td><td>${fp(b.s7_t5.sum_ret)}</td>
    <td>${fmtM(b.s10_t5)}</td><td>${fp(b.s10_t5.sum_ret)}</td>
  </tr>`).join("");

  renderExits();

  const ports = RPT.portfolios || [];
  document.getElementById("portTbody").innerHTML = ports.map(p => `<tr>
    <td class="left"><b>${p.name}</b></td><td><b>¥${Number(p.final_eq).toLocaleString()}</b></td>
    <td class="${p.profit_rmb >= 0 ? 'up' : 'down'}">${p.profit_rmb >= 0 ? '+' : ''}${Number(p.profit_rmb).toLocaleString()}</td>
    <td>${fp(p.total_ret)}</td><td><b class="gold">${p.cagr >= 0 ? '+' : ''}${p.cagr}%</b></td>
    <td class="down">-${p.max_dd}%</td><td>${p.trades}</td><td><b>${p.win}%</b></td><td>${p.pf}</td><td>${p.win_months}</td><td>${p.util_pct}%</td>
  </tr>`).join("");

  if (typeof echarts !== "undefined" && ports.length) {
    if (EQ_CHART) EQ_CHART.dispose();
    EQ_CHART = echarts.init(document.getElementById("eqChart"));
    const dates = ports[0].curve.map(x => x[0]);
    const colors = ["#94a3b8", "#38bdf8", "#facc15", "#4ade80", "#f43f5e", "#a855f7"];
    EQ_CHART.setOption({
      backgroundColor: "#0b0e14", tooltip: { trigger: "axis" },
      legend: { data: ports.map(p => p.name), textStyle: { color: "#cbd5e1", fontSize: 10.5 }, type: "scroll" },
      grid: { left: 56, right: 16, top: 34, bottom: 24 },
      xAxis: { type: "category", data: dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
      yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8", formatter: v => (v/10000).toFixed(1)+"万" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: ports.map((p, idx) => ({ name: p.name, type: "line", showSymbol: false, lineStyle: { width: idx === 2 || idx === 3 ? 2.5 : 1.6, color: colors[idx % colors.length] }, data: p.curve.map(x => x[1]) }))
    });
  }

  const fmtH = (x) => x && x.cnt ? `${x.cnt}笔 / <b>${x.win}%</b> / ${fp(x.avg)}` : "0笔";
  document.getElementById("hyTbody").innerHTML = (RPT.halfyear || []).map(h => `<tr>
    <td><b>${h.period}</b></td><td>${fmtH(h.raw_s10)}</td><td>${fmtH(h.cln_s10_t3)}</td><td>${fmtH(h.cln_s7_t5)}</td><td>${fmtH(h.cln_s10_t5)}</td>
  </tr>`).join("");

  document.getElementById("autTbody").innerHTML = (RPT.autopsy_26h2 || []).map(a => `<tr>
    <td>${a.sig_date}</td><td>${a.buy_date}(${a.wd})</td><td><b>${a.name}(${a.code})</b></td><td>${a.pool}</td>
    <td>${a.lights}灯 / ${a.vol_r}x / ${a.op1 >= 0 ? '+' : ''}${a.op1}%</td><td>${a.weather}</td>
    <td>${a.clean_ok ? '<span class="down">✅通过</span>' : `<span class="up">🛑${a.poisons}</span>`}</td>
    <td>${fp(a.s10_t3)}</td><td>${fp(a.s7_t5)} (${a.s7_t5_why})</td><td>${fp(a.s10_t5)}</td>
  </tr>`).join("");

  document.getElementById("aiDigestBox").value = buildAiDigestText();
}

function buildAiDigestText() {
  const m = RPT.meta || {};
  const L = [];
  L.push(`# V16.4 封版定型实验室数据摘要`);
  L.push(`样本:${m.stock_cnt}只主板非亏股 | 区间:${m.date_min}~${m.date_max} | 封版信号:${m.clean_sig_cnt}个 | -1.5%成交:${m.clean_dip15_cnt}笔(原始双核${m.raw_dual_cnt}笔) | 扣费:${m.fee_pct}%+滑点:${m.slip_pct}%`);
  L.push(`\n## 1. 4大毒瘤逐刀切除瀑布`);
  (RPT.waterfall || []).forEach(w => {
    L.push(`- ${w.label}(${w.cnt}笔): 卖10T3=${w.s10_t3.win}%/${w.s10_t3.avg}%(PF${w.s10_t3.pf}) | 卖7T5=${w.s7_t5.win}%/${w.s7_t5.avg}%(PF${w.s7_t5.pf}/连亏${w.s7_t5.max_cl}) | 卖10T5=${w.s10_t5.win}%/${w.s10_t5.avg}%(PF${w.s10_t5.pf}/连亏${w.s10_t5.max_cl})`);
  });
  L.push(`\n## 2. 5大买法精细化PK（V16.4封版双核）`);
  (RPT.buy_matrix || []).forEach(b => {
    L.push(`- ${b.name}: 成交${b.filled_cnt}/${b.total_sig}(${b.fill_rate}%) | 卖7T5=${b.s7_t5.win}%/${b.s7_t5.avg}%(PF${b.s7_t5.pf}/总和${b.s7_t5.sum_ret}%) | 卖10T5=${b.s10_t5.win}%/${b.s10_t5.avg}%(PF${b.s10_t5.pf}/总和${b.s10_t5.sum_ret}%)`);
  });
  L.push(`\n## 3. 12大卖法高原检验`);
  (RPT.pool_order || []).forEach(pk => {
    const p = RPT.pools[pk];
    L.push(`### ${p.name}(${p.cnt}笔)`);
    (RPT.exit_order || []).forEach(ek => {
      const s = p.exits[ek];
      L.push(`- ${ek}: 胜${s.win}% | 均${s.avg >= 0 ? '+' : ''}${s.avg}% | PF${s.pf} | 赚≥10%:${s.big10}% | 最惨${s.worst}% | 连亏${s.max_cl}`);
    });
  });
  L.push(`\n## 4. 10万元真实账户6大方案`);
  (RPT.portfolios || []).forEach(p => {
    L.push(`- ${p.name}: 期末¥${p.final_eq}(赚${p.profit_rmb >= 0 ? '+' : ''}${p.profit_rmb}) | 总收益${p.total_ret}% | 年化${p.cagr}% | 回撤-${p.max_dd}% | ${p.trades}笔 | 胜${p.win}% | 均${p.avg}% | PF${p.pf} | 盈利月${p.win_months} | 利用率${p.util_pct}%`);
  });
  L.push(`\n## 5. 4个半年度分期打假`);
  (RPT.halfyear || []).forEach(h => {
    L.push(`- ${h.period}: 原始卖10T3(${h.raw_s10.cnt}笔/${h.raw_s10.win}%/${h.raw_s10.avg}%) | 封版卖10T3(${h.cln_s10_t3.cnt}笔/${h.cln_s10_t3.win}%/${h.cln_s10_t3.avg}%) | 封版卖7T5(${h.cln_s7_t5.cnt}笔/${h.cln_s7_t5.win}%/${h.cln_s7_t5.avg}%) | 封版卖10T5(${h.cln_s10_t5.cnt}笔/${h.cln_s10_t5.win}%/${h.cln_s10_t5.avg}%)`);
  });
  L.push(`\n## 6. 2026-H2 滑铁卢逐笔解剖（共${(RPT.autopsy_26h2||[]).length}笔）`);
  (RPT.autopsy_26h2 || []).forEach(a => {
    L.push(`- ${a.sig_date}→买${a.buy_date}(${a.wd}) ${a.name}(${a.code}) [${a.pool}|${a.lights}灯|量${a.vol_r}x|开${a.op1}%|${a.weather}] 过滤:${a.poisons} | 卖10T3=${a.s10_t3}% | 卖7T5=${a.s7_t5}%(${a.s7_t5_why}) | 卖10T5=${a.s10_t5}%`);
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
    toast.textContent = ok ? `✅ 已复制完整 V16.4 封版定型数据（${txt.length}字），直接粘贴发给 AI 即可！` : "⚠️ 浏览器拦截自动复制，已为你全选底部文本框，长按复制即可。";
  }
  if (!ok) selectAiBox();
  else ["btnCopyAi", "btnCopyAiBot"].forEach(id => { const b = document.getElementById(id); if (b) { const old = b.textContent; b.textContent = "✅ 已复制"; setTimeout(() => { b.textContent = old; }, 2200); } });
}

window.addEventListener("resize", () => { if (EQ_CHART) EQ_CHART.resize(); if (PLAT_CHART) PLAT_CHART.resize(); });
renderAll();
</script>
</body>
</html>
"""


def main():
    t0 = time.time()
    print(f"🏆 启动 V16.4 封版定型实验室（{BT_MAX_STOCKS}只主板非亏股 × {BT_DAYS}日）...", flush=True)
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

    all_sig, all_dip15 = [], []
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_v164, q, df, idx_map, sh_bull20_map, breadth_map, scissor_map) for q, df in loaded_pairs]
        for fut in as_completed(futs):
            se, de = fut.result()
            if se:
                all_sig.extend(se)
            if de:
                all_dip15.extend(de)

    sim_dates = idx_dates[min(65, len(idx_dates) - 1):]
    report = build_v164_report(all_sig, all_dip15, sim_dates, len(loaded_pairs), time.time() - t0)

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\n✅ V16.4 封版定型报告已生成：{HTML_OUT}", flush=True)
    for w in report["waterfall"]:
        print(f"  🔪 {w['label']} ({w['cnt']}笔) -> 卖7T5: {w['s7_t5']['win']}% / {w['s7_t5']['avg']:+.2f}% | 卖10T5: {w['s10_t5']['win']}% / {w['s10_t5']['avg']:+.2f}%", flush=True)
    for p in report["portfolios"]:
        print(f"  💰 {p['name']} -> 期末¥{p['final_eq']} | 年化 {p['cagr']:+.2f}% | 回撤 -{p['max_dd']}% | 胜率 {p['win']}% ({p['trades']}笔)", flush=True)


if __name__ == "__main__":
    main()