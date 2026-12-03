import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/v170_verify_report.html"
JSON_OUT = "docs/v170_verify_report.json"
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
INIT_CAPITAL = 100000.0
MAX_HOLD_DAYS = 10

POOL_ORDER = ["V17_DUAL", "V17_S_LOW_QI", "V17_A_DI_TO_QI", "V164_WITH_6L"]
POOL_CN = {
    "V17_DUAL": "🏆 V17.0终极双核（切尽5毒瘤：3~4灯启 + 3~5灯底→启）",
    "V17_S_LOW_QI": "👑 S级·3~4灯启（已切5毒瘤）",
    "V17_A_DI_TO_QI": "🔥 A级·3~5灯底→启（已踢6灯过热）",
    "V164_WITH_6L": "📊 V16.4旧双核对照（含6灯底→启）",
}

EXIT_ORDER = [
    "E1_S7_T3",
    "E2_S7_T5",
    "E3_ASYM_S7_MA5",
    "E4_ASYM_S7_LOSS",
    "E5_S10_T3",
    "E6_S10_T5",
    "E7_ASYM_S10_MA5",
    "E8_ASYM_S10_LOSS",
]
EXIT_CN = {
    "E1_S7_T3": "🎯 E1·卖7·T+3（旧版3日基准）",
    "E2_S7_T5": "🏆 E2·卖7·T+5（对称5日基准：-4.5%损/+3%卖半/T+5清）",
    "E3_ASYM_S7_MA5": "⚡ E3·不对称卖7A（T+3浮亏且破5日线清 / 强股拿T+5）",
    "E4_ASYM_S7_LOSS": "💎 E4·不对称卖7B（T+3仍浮亏立刻清腾钱 / 盈利拿T+5）",
    "E5_S10_T3": "👑 E5·卖10·T+3（旧版全仓3日）",
    "E6_S10_T5": "👑 E6·卖10·T+5（全仓对称5日）",
    "E7_ASYM_S10_MA5": "🔥 E7·不对称卖10A（T+3浮亏且破5日线清 / 强股拿T+5）",
    "E8_ASYM_S10_LOSS": "🚀 E8·不对称卖10B（T+3仍浮亏立刻清腾钱 / 盈利拿T+5）",
}


def _sf(v, d=0.0):
    try:
        x = float(v)
        return d if (np.isnan(x) or np.isinf(x)) else x
    except Exception:
        return d


def _ret(px, entry, fee_pct=0.20):
    return (px / max(entry, 1e-6) - 1.0) * 100.0 - fee_pct


def _calc_metrics(ret_hold_pairs):
    """输入 [(ret_pct, hold_days), ...] 计算胜率、均益、盈亏比、平均持仓天数与日均资金效率"""
    clean = [(float(r), int(d)) for r, d in ret_hold_pairs if r is not None]
    if not clean:
        return {
            "cnt": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0,
            "big10": 0.0, "worst": 0.0, "max_cl": 0, "avg_days": 0.0, "ret_per_day": 0.0,
        }
    rets = [x[0] for x in clean]
    days = [max(1, x[1]) for x in clean]
    wins = [v for v in rets if v > 0]
    losses = [v for v in rets if v <= 0]
    pf = round(sum(wins) / max(abs(sum(losses)), 1e-6), 2) if losses else 9.99
    max_cl, cur = 0, 0
    for v in rets:
        if v <= 0:
            cur += 1
            if cur > max_cl:
                max_cl = cur
        else:
            cur = 0
    avg_r = float(np.mean(rets))
    avg_d = float(np.mean(days))
    return {
        "cnt": len(rets),
        "win": round(len(wins) / len(rets) * 100.0, 1),
        "avg": round(avg_r, 2),
        "med": round(float(np.median(rets)), 2),
        "pf": min(pf, 9.99),
        "big10": round(sum(1 for v in rets if v >= 10.0) / len(rets) * 100.0, 1),
        "worst": round(float(np.min(rets)), 2),
        "max_cl": max_cl,
        "avg_days": round(avg_d, 2),
        "ret_per_day": round(avg_r / max(avg_d, 0.1), 3),
    }


def sim_sell7_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="none", sl_pct=4.5, fee_pct=0.20):
    """
    V17.0 卖7（对称 & 不对称）统一模拟器：
    - asym_mode='none': 常规卖7（-4.5%损 / +3%卖半 / 余半保本 / +7%全清 / 最晚 max_d 清）
    - asym_mode='loss_ma5': T+3 尾盘若尚未触发卖半，且收盘浮亏(<0%)且压在5日线下方 -> T+3立刻清仓腾钱！
    - asym_mode='loss_all': T+3 尾盘若尚未触发卖半，且收盘仍浮亏(<0%) -> T+3无条件清仓腾钱！已盈利或已卖半继续飞到T+5！
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s.get("ma5")
    sl_px = round(entry * (1.0 - sl_pct / 100.0), 2)
    be02 = round(entry * 1.002, 2)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    sold_half, r_a = False, 0.0
    last_d = min(max_d, n - 1 - buy_bar)
    if last_d < 1:
        return None, 1, "DATA_END"
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        is_zt = bool(s["zt"][idx])
        fl = be02 if sold_half else sl_px
        if l <= fl and (not is_zt):
            rb = _ret(min(o, fl), entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, ("HALF_BE" if sold_half else "SL_45")
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry, fee_pct)
        if is_zt:
            if d == last_d:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, "ZT_END"
            continue
        if sold_half and h >= tp70 and d >= 2:
            return (0.5 * r_a + 0.5 * _ret(max(o, tp70), entry, fee_pct)), d, "TP_7"
        if bool(bad_core[idx]):
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, "BAD_TAG"
        # 不对称汰弱检查（严格在 T+3 尾盘执行）
        if d == 3 and max_d > 3 and (not sold_half) and asym_mode != "none":
            pnl_c = _ret(c, entry, fee_pct)
            m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
            if asym_mode == "loss_all" and pnl_c < 0.0:
                return pnl_c, d, "T3_CUT_LOSS"
            if asym_mode == "loss_ma5" and pnl_c < 0.0 and (m5v > 0 and c < m5v * 0.998):
                return pnl_c, d, "T3_CUT_MA5"
        if d == last_d:
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d, f"T{max_d}_END"
    rb = _ret(float(C[buy_bar + last_d]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), last_d, f"T{max_d}_END"


def sim_sell10_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="none", sl_pct=4.5, fee_pct=0.20):
    """V17.0 卖10（全仓对称 & 不对称汰弱）统一模拟器"""
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s.get("ma5")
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
            return _ret(min(o, fl), entry, fee_pct), d, ("BE_EXIT" if arm_be else "SL_45")
        if d >= 2 and h >= tp60 and (not is_zt):
            return _ret(max(o, tp50 if c < tp50 else c), entry, fee_pct), d, "LOCK_5"
        if bool(bad_core[idx]) and (not is_zt):
            return _ret(c, entry, fee_pct), d, "BAD_TAG"
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if d == 3 and max_d > 3 and (not is_zt) and asym_mode != "none":
            pnl_c = _ret(c, entry, fee_pct)
            m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
            if asym_mode == "loss_all" and pnl_c < 0.0:
                return pnl_c, d, "T3_CUT_LOSS"
            if asym_mode == "loss_ma5" and pnl_c < 0.0 and (m5v > 0 and c < m5v * 0.998):
                return pnl_c, d, "T3_CUT_MA5"
        if d == last_d:
            return _ret(c, entry, fee_pct), d, f"T{max_d}_END"
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct), last_d, f"T{max_d}_END"


def run_all_8_exits(entry, s, buy_bar, bad_core, fee_pct=0.20):
    specs = {
        "E1_S7_T3": sim_sell7_asym(entry, s, buy_bar, bad_core, max_d=3, asym_mode="none", fee_pct=fee_pct),
        "E2_S7_T5": sim_sell7_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="none", fee_pct=fee_pct),
        "E3_ASYM_S7_MA5": sim_sell7_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="loss_ma5", fee_pct=fee_pct),
        "E4_ASYM_S7_LOSS": sim_sell7_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="loss_all", fee_pct=fee_pct),
        "E5_S10_T3": sim_sell10_asym(entry, s, buy_bar, bad_core, max_d=3, asym_mode="none", fee_pct=fee_pct),
        "E6_S10_T5": sim_sell10_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="none", fee_pct=fee_pct),
        "E7_ASYM_S10_MA5": sim_sell10_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="loss_ma5", fee_pct=fee_pct),
        "E8_ASYM_S10_LOSS": sim_sell10_asym(entry, s, buy_bar, bad_core, max_d=5, asym_mode="loss_all", fee_pct=fee_pct),
    }
    return {k: (round(v[0], 2) if v[0] is not None else None, v[1], v[2]) for k, v in specs.items()}


def _build_mtm_path(entry, s, buy_bar, max_d=6, fee_pct=0.20):
    """记录买入后第 0..max_d 天的收盘盈亏轨迹（用于实盘账户模拟「汰弱换强」按当日真实价平仓！）"""
    n = s["n"]
    C = s["C"]
    out = {}
    for d in range(0, max_d + 1):
        idx = buy_bar + d
        if idx < n:
            out[d] = round(_ret(float(C[idx]), entry, fee_pct), 2)
    return out


def analyze_stock_v170(q, df, idx_map, sh_bull20_map, breadth_map, scissor_map):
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

    dip15_events = []
    open_events = []  # B1平低开直买事件（用于混合买法：S级B1防踏空 / A级B3低吸）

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
        is_raw_di_qi = (qi_i >= 2 and prev_di2)
        is_raw_dual = bool(is_raw_low_qi or is_raw_di_qi)

        r_bb = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        is_old_5 = bool(is_raw_dual or tu_i >= 2 or xi_i >= 2 or r_bb.get("passed"))
        if not is_old_5:
            continue

        nb = i + 1
        buy_date = dates[nb]
        try:
            buy_wd = datetime.date.fromisoformat(buy_date[:10]).weekday()
        except Exception:
            buy_wd = 0
        o1, h1, l1 = float(O[nb]), float(H[nb]), float(L[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        not_one_line = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
        open_win_ok = bool(not_one_line and (-3.0 <= op1 <= 1.0))
        if not open_win_ok:
            continue

        # 5 大毒瘤逐一标记
        p1_no_low = bool((qi_i >= 2 and 3 <= ln <= 4) or (qi_i >= 2 and prev_di2 and ln >= 3))  # 毒瘤① 剔0~2灯
        p2_green = is_full_green                                                                # 毒瘤② 仅满血绿灯
        p3_mon_thu = (buy_wd < 4)                                                               # 毒瘤③ 剔周五
        p4_vol = (1.1 <= vol_ratio5 <= 3.0)                                                     # 毒瘤④ 剔爆天量>3x
        p5_no_6l = (ln <= 5)                                                                    # 毒瘤⑤ 剔6灯过热！

        is_v164_dual = bool(p1_no_low and p2_green and p3_mon_thu and p4_vol)
        is_v17_dual = bool(is_v164_dual and p5_no_6l)
        is_v17_s = bool(is_v17_dual and (3 <= ln <= 4))
        is_v17_a = bool(is_v17_dual and prev_di2 and (3 <= ln <= 5))

        rank_prio = (
            (55 if is_v17_s else (38 if is_v17_a else 16))
            + (12 if (is_v17_s and is_v17_a) else 0)
            + (6 if qi_i >= 3 else 0)
            + (4 if gain60 <= 18.0 else 0)
        )

        # B1 平低开直买事件（针对 V17 双核）
        if is_v17_dual:
            ex_open = run_all_8_exits(o1, s, nb, bad_core, FEE_PCT)
            mtm_open = _build_mtm_path(o1, s, nb, max_d=6, fee_pct=FEE_PCT)
            open_events.append({
                "sig_date": d_str, "buy_date": buy_date, "code": q["code"],
                "name": str(q.get("name") or q["code"]),
                "is_v17_dual": True, "is_v17_s": is_v17_s, "is_v17_a": is_v17_a,
                "rank_prio": rank_prio, "exits": ex_open, "mtm": mtm_open,
            })

        # B3 温和低吸 -1.5% + 0.25% 滑点事件
        dip15 = round(c_i * 0.985, 2)
        if l1 <= dip15:
            entry = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
            if entry > 0:
                ex_dip = run_all_8_exits(entry, s, nb, bad_core, FEE_PCT)
                mtm_dip = _build_mtm_path(entry, s, nb, max_d=6, fee_pct=FEE_PCT)
                dip15_events.append({
                    "sig_date": d_str, "buy_date": buy_date, "buy_wd": buy_wd,
                    "code": q["code"], "name": str(q.get("name") or q["code"]),
                    "lights": ln, "vol_ratio5": vol_ratio5, "op1": round(op1, 2),
                    "is_raw_dual": is_raw_dual, "is_v164_dual": is_v164_dual,
                    "is_v17_dual": is_v17_dual, "is_v17_s": is_v17_s, "is_v17_a": is_v17_a,
                    "p1_no_low": p1_no_low, "p2_green": p2_green, "p3_mon_thu": p3_mon_thu,
                    "p4_vol": p4_vol, "p5_no_6l": p5_no_6l,
                    "rank_prio": rank_prio, "exits": ex_dip, "mtm": mtm_dip,
                })
    return dip15_events, open_events


def simulate_100k_v170(events, all_trade_dates, name, filter_fn, exit_key, pos_fn, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=False):
    """
    10 万元实盘账户逐日模拟器（升级版：支持「汰弱换强」+ 精准统计踏空笔数与换仓次数）：
    - 当现金不足或满仓时，若遇到新出来的 **S级 (3~4灯启)** 标的且开启 enable_force_swap：
      自动扫描当前持仓中「已持 >= 2 天且当日仍处于浮亏 (<0%)」的最弱仓位，按当日真实收盘价平仓释放现金换进新 S 级票！
    """
    date_to_idx = {d: idx for idx, d in enumerate(all_trade_dates)}
    by_buy_date = {}
    for e in events:
        if not filter_fn(e):
            continue
        bd = e["buy_date"]
        if bd in date_to_idx:
            by_buy_date.setdefault(bd, []).append(e)
    for bd in by_buy_date:
        by_buy_date[bd].sort(key=lambda x: (x["rank_prio"], x["code"]), reverse=True)

    cash = INIT_CAPITAL
    open_pos = []  # dict(code, buy_idx, exit_idx, alloc, ret, is_s, mtm)
    closed_pairs = []
    consec_losses = 0
    eq_curve = []
    peak_eq, max_dd, active_days = INIT_CAPITAL, 0.0, 0
    monthly_pnl = {}
    missed_no_cash = 0
    swap_cnt = 0

    for d_idx, d_str in enumerate(all_trade_dates):
        # 1) 结算到期平仓
        still = []
        for pos in open_pos:
            if d_idx >= pos["exit_idx"]:
                pnl_v = pos["alloc"] * (pos["ret"] / 100.0)
                cash += pos["alloc"] + pnl_v
                closed_pairs.append((pos["ret"], max(1, d_idx - pos["buy_idx"])))
                ym = d_str[:7]
                monthly_pnl[ym] = round(monthly_pnl.get(ym, 0.0) + pnl_v, 1)
                consec_losses = (consec_losses + 1) if pos["ret"] <= 0 else 0
            else:
                still.append(pos)
        open_pos = still

        # 2) 今日新开仓（支持遇 S 级票触发「汰弱换强」）
        cands = by_buy_date.get(d_str) or []
        bought = 0
        held = {p["code"] for p in open_pos}
        for e in cands:
            if bought >= max_daily_buy:
                break
            if e["code"] in held:
                continue
            ret_pct, hold_d, _ = e["exits"][exit_key]
            if ret_pct is None:
                continue
            tot_eq = cash + sum(p["alloc"] for p in open_pos)
            w = pos_fn(e)
            if loss_streak_cut and consec_losses >= 3:
                w *= 0.5
            need_alloc = tot_eq * w

            # 若现金不足或持仓数已满，且新票是 S级 3~4灯启，尝试「汰弱换强」
            if enable_force_swap and e.get("is_v17_s") and (cash < need_alloc * 0.65 or len(open_pos) >= max_pos_cnt):
                weak_idx = -1
                weak_ret = 0.0
                for pi, p in enumerate(open_pos):
                    age = d_idx - p["buy_idx"]
                    if age >= 2:
                        cur_mtm = p["mtm"].get(age)
                        if cur_mtm is not None and cur_mtm < 0.0 and cur_mtm < weak_ret:
                            weak_ret = cur_mtm
                            weak_idx = pi
                if weak_idx >= 0:
                    wp = open_pos.pop(weak_idx)
                    held.discard(wp["code"])
                    pnl_w = wp["alloc"] * (weak_ret / 100.0)
                    cash += wp["alloc"] + pnl_w
                    closed_pairs.append((weak_ret, max(1, d_idx - wp["buy_idx"])))
                    ym = d_str[:7]
                    monthly_pnl[ym] = round(monthly_pnl.get(ym, 0.0) + pnl_w, 1)
                    consec_losses += 1
                    swap_cnt += 1

            if len(open_pos) >= max_pos_cnt:
                missed_no_cash += 1
                continue
            tot_eq = cash + sum(p["alloc"] for p in open_pos)
            alloc = min(cash, tot_eq * w)
            if alloc < 3000.0:
                missed_no_cash += 1
                continue
            cash -= alloc
            open_pos.append({
                "code": e["code"], "buy_idx": d_idx,
                "exit_idx": min(d_idx + max(1, int(hold_d)), len(all_trade_dates) - 1),
                "alloc": alloc, "ret": float(ret_pct), "is_s": bool(e.get("is_v17_s")), "mtm": e.get("mtm") or {},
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
        closed_pairs.append((pos["ret"], max(1, len(all_trade_dates) - 1 - pos["buy_idx"])))

    final_eq = round(cash, 1)
    total_ret = round((final_eq / INIT_CAPITAL - 1.0) * 100.0, 2)
    years = max(len(all_trade_dates) / 242.0, 0.25)
    cagr = round(((final_eq / INIT_CAPITAL) ** (1.0 / years) - 1.0) * 100.0, 2) if final_eq > 0 else -100.0
    m = _calc_metrics(closed_pairs)
    step = max(1, len(eq_curve) // 90)
    curve_s = eq_curve[::step]
    if eq_curve and curve_s[-1][0] != eq_curve[-1][0]:
        curve_s.append(eq_curve[-1])
    pos_m = sum(1 for v in monthly_pnl.values() if v > 0)
    return {
        "name": name, "final_eq": final_eq, "profit_rmb": round(final_eq - INIT_CAPITAL, 1),
        "total_ret": total_ret, "cagr": cagr, "max_dd": round(max_dd, 2),
        "trades": m["cnt"], "win": m["win"], "avg": m["avg"], "pf": m["pf"],
        "max_cl": m["max_cl"], "avg_days": m["avg_days"],
        "util_pct": round(active_days / max(len(all_trade_dates), 1) * 100.0, 1),
        "win_months": f"{pos_m}/{len(monthly_pnl)}",
        "missed_cnt": missed_no_cash, "swap_cnt": swap_cnt, "curve": curve_s,
    }


def build_v170_report(dip15_events, open_events, all_trade_dates, stock_cnt, elapsed_s):
    # 1) 5大毒瘤切除瀑布（新增第5刀：踢掉6灯过热底→启！）
    raw_d = [e for e in dip15_events if e["is_raw_dual"]]
    s1 = [e for e in raw_d if e["p1_no_low"]]
    s2 = [e for e in s1 if e["p2_green"]]
    s3 = [e for e in s2 if e["p3_mon_thu"]]
    s4 = [e for e in s3 if e["p4_vol"]]
    s5 = [e for e in s4 if e["p5_no_6l"]]
    waterfall = []
    for lbl, sub in [
        ("0. 原始双核（未切毒瘤）", raw_d),
        ("1. 切毒瘤①：剔0~2灯极弱启", s1),
        ("2. 切毒瘤②：仅满血绿灯", s2),
        ("3. 切毒瘤③：仅周一~周四", s3),
        ("4. 切毒瘤④：量比1.1~3.0x（V16.4）", s4),
        ("5. 切毒瘤⑤：剔6灯过热底→启（🏆V17.0终极）", s5),
    ]:
        waterfall.append({
            "label": lbl, "cnt": len(sub),
            "s7_t5": _calc_metrics([(e["exits"]["E2_S7_T5"][0], e["exits"]["E2_S7_T5"][1]) for e in sub]),
            "s7_asym": _calc_metrics([(e["exits"]["E4_ASYM_S7_LOSS"][0], e["exits"]["E4_ASYM_S7_LOSS"][1]) for e in sub]),
            "s10_t5": _calc_metrics([(e["exits"]["E6_S10_T5"][0], e["exits"]["E6_S10_T5"][1]) for e in sub]),
            "s10_asym": _calc_metrics([(e["exits"]["E8_ASYM_S10_LOSS"][0], e["exits"]["E8_ASYM_S10_LOSS"][1]) for e in sub]),
        })

    # 2) 8大卖法（对称 vs 不对称弱T+3/强T+5）完整对比（含平均持仓天数与日均资金效率）
    pools_data = {}
    for pk in POOL_ORDER:
        if pk == "V17_DUAL":
            sub = [e for e in dip15_events if e["is_v17_dual"]]
        elif pk == "V17_S_LOW_QI":
            sub = [e for e in dip15_events if e["is_v17_s"]]
        elif pk == "V17_A_DI_TO_QI":
            sub = [e for e in dip15_events if e["is_v17_a"]]
        else:
            sub = [e for e in dip15_events if e["is_v164_dual"]]
        pools_data[pk] = {
            "name": POOL_CN[pk], "cnt": len(sub),
            "exits": {
                ek: _calc_metrics([(e["exits"][ek][0], e["exits"][ek][1]) for e in sub])
                for ek in EXIT_ORDER
            },
        }

    # 构造混合买法事件集：S级用 B1 平低开直买防踏空，A级用 B3 温和低吸 -1.5% 拿高胜率
    hybrid_events = [e for e in open_events if e["is_v17_s"]] + [e for e in dip15_events if e["is_v17_a"] and (not e["is_v17_s"])]

    # 3) 10万元真实账户 7 大方案终极对比（验证不对称卖法 + 汰弱换强 + 混合买法）
    portfolios = [
        simulate_100k_v170(
            dip15_events, all_trade_dates, "P1·旧基准（5模型均分25% + 卖10·T+3）",
            filter_fn=lambda e: True, exit_key="E5_S10_T3",
            pos_fn=lambda e: 0.25, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=False, enable_force_swap=False,
        ),
        simulate_100k_v170(
            dip15_events, all_trade_dates, "P2·V17双核 B3低吸(S45/A25) + 对称卖7·T+5",
            filter_fn=lambda e: e["is_v17_dual"], exit_key="E2_S7_T5",
            pos_fn=lambda e: 0.45 if e["is_v17_s"] else 0.25, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=False,
        ),
        simulate_100k_v170(
            dip15_events, all_trade_dates, "P3·V17双核 B3低吸(S45/A25) + 不对称E4(弱T+3/强T+5)",
            filter_fn=lambda e: e["is_v17_dual"], exit_key="E4_ASYM_S7_LOSS",
            pos_fn=lambda e: 0.45 if e["is_v17_s"] else 0.25, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=False,
        ),
        simulate_100k_v170(
            dip15_events, all_trade_dates, "P4·V17双核 B3低吸(S50/A30) + 不对称E4 + 汰弱换强",
            filter_fn=lambda e: e["is_v17_dual"], exit_key="E4_ASYM_S7_LOSS",
            pos_fn=lambda e: 0.50 if e["is_v17_s"] else 0.30, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=True,
        ),
        simulate_100k_v170(
            hybrid_events, all_trade_dates, "P5·🏆V17混合买(S平低开/A低吸) S45/A25 + 不对称E4 + 换强",
            filter_fn=lambda e: True, exit_key="E4_ASYM_S7_LOSS",
            pos_fn=lambda e: 0.45 if e["is_v17_s"] else 0.25, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=True,
        ),
        simulate_100k_v170(
            open_events, all_trade_dates, "P6·V17全B1平低开直买(S40/A25) + 不对称E4 + 换强",
            filter_fn=lambda e: e["is_v17_dual"], exit_key="E4_ASYM_S7_LOSS",
            pos_fn=lambda e: 0.40 if e["is_v17_s"] else 0.25, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=True,
        ),
        simulate_100k_v170(
            hybrid_events, all_trade_dates, "P7·👑V17收益版 混合买(S45/A25) + 不对称卖10(E8) + 换强",
            filter_fn=lambda e: True, exit_key="E8_ASYM_S10_LOSS",
            pos_fn=lambda e: 0.45 if e["is_v17_s"] else 0.25, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, enable_force_swap=True,
        ),
    ]

    # 4) 4个半年度跨周期验真（验证剔除第5毒瘤6灯后，是否 4 个半年度 100% 全正收益！）
    def _pk(d_str):
        return f"{d_str[:4]}-{'H1' if int(d_str[5:7]) <= 6 else 'H2'}"

    periods = sorted({_pk(e["sig_date"]) for e in dip15_events if e["is_raw_dual"]})
    halfyear = []
    for p_k in periods:
        sub_v164 = [e for e in dip15_events if e["is_v164_dual"] and _pk(e["sig_date"]) == p_k]
        sub_v17 = [e for e in dip15_events if e["is_v17_dual"] and _pk(e["sig_date"]) == p_k]
        halfyear.append({
            "period": p_k,
            "v164_s7t5": _calc_metrics([(e["exits"]["E2_S7_T5"][0], e["exits"]["E2_S7_T5"][1]) for e in sub_v164]),
            "v17_s7t5": _calc_metrics([(e["exits"]["E2_S7_T5"][0], e["exits"]["E2_S7_T5"][1]) for e in sub_v17]),
            "v17_e4": _calc_metrics([(e["exits"]["E4_ASYM_S7_LOSS"][0], e["exits"]["E4_ASYM_S7_LOSS"][1]) for e in sub_v17]),
            "v17_s10t5": _calc_metrics([(e["exits"]["E6_S10_T5"][0], e["exits"]["E6_S10_T5"][1]) for e in sub_v17]),
            "v17_e8": _calc_metrics([(e["exits"]["E8_ASYM_S10_LOSS"][0], e["exits"]["E8_ASYM_S10_LOSS"][1]) for e in sub_v17]),
        })

    return {
        "meta": {
            "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M"),
            "stock_cnt": stock_cnt,
            "date_min": all_trade_dates[0] if all_trade_dates else "",
            "date_max": all_trade_dates[-1] if all_trade_dates else "",
            "v17_dip15_cnt": len(s5),
            "v17_open_cnt": len(open_events),
            "v17_hybrid_cnt": len(hybrid_events),
            "fee_pct": FEE_PCT, "slip_pct": SLIP_PCT, "elapsed_s": round(elapsed_s, 1),
        },
        "pool_order": POOL_ORDER, "exit_order": EXIT_ORDER, "exit_cn": EXIT_CN,
        "waterfall": waterfall, "pools": pools_data,
        "portfolios": portfolios, "halfyear": halfyear,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V17.0 上线前终极验收 · 5毒瘤切除 × 弱T+3/强T+5不对称 × 汰弱换强</title>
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
    table { width: 100%; border-collapse: collapse; min-width: 620px; font-size: 11.8px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td.left, th.left { text-align: left; }
    .up { color: #f87171; font-weight: 800; }
    .down { color: #4ade80; font-weight: 800; }
    .gold { color: #facc15; font-weight: 800; }
    .chart-box { width: 100%; height: 290px; margin-bottom: 10px; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 240px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.2px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🛡️ V17.0 上线前终极验收 · 5毒瘤切除 × 弱股T+3/强股T+5 × 汰弱换强</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>

    <div class="card">
      <h2>🔪 模块一：5 大毒瘤完整切除瀑布（重点验收第 5 刀：剔除 6 灯过热底→启）</h2>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">切除阶段</th><th>成交笔数</th><th>🏆卖7·T+5(胜/均/PF/连亏)</th><th>💎不对称卖7·E4(胜/均/天)</th><th>👑卖10·T+5(胜/均/PF)</th><th>🚀不对称卖10·E8(胜/均/天)</th></tr></thead>
        <tbody id="wfTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>⚡ 模块二：8 大卖法（对称 vs 不对称「弱股T+3清/强股T+5飞」资金效率对比）</h2>
      <div class="tabs" id="poolTabs"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">卖出规则</th><th>笔数</th><th>胜率%</th><th>单笔均益%</th><th>平均持仓(天)</th><th>日均效率(%/天)</th><th>盈亏比</th><th>最惨单笔</th><th>最大连亏</th></tr></thead>
        <tbody id="exitTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>💰 模块三：10 万元真实账户 7 大方案终极 PK（含「汰弱换强」与「S平低开/A低吸」混合买法）</h2>
      <div id="eqChart" class="chart-box"></div>
      <div class="tbl-box"><table>
        <thead><tr><th class="left">10万元实盘方案</th><th>期末资产</th><th>净赚(元)</th><th>年化%</th><th>最大回撤%</th><th>成交</th><th>胜率%</th><th>盈亏比</th><th>盈利月</th><th>利用率</th><th>换强/踏空</th></tr></thead>
        <tbody id="portTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <h2>📆 模块四：4 个半年度跨周期终极验真（验收是否 4/4 半年度全正！）</h2>
      <div class="tbl-box"><table>
        <thead><tr><th>半年度</th><th>V16.4(含6灯)·卖7T5</th><th>🏆V17.0·卖7T5</th><th>💎V17.0·不对称E4</th><th>👑V17.0·卖10T5</th><th>🚀V17.0·不对称E8</th></tr></thead>
        <tbody id="hyTbody"></tbody>
      </table></div>
    </div>

    <div class="card">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用 V17.0 终极验收数据摘要（底部双保险）</h2>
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
let CUR_POOL = "V17_DUAL";
let EQ_CHART = null;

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
    return `<tr>
      <td class="left"><b>${RPT.exit_cn[ek]}</b></td><td>${m.cnt}</td>
      <td><b class="gold">${m.win}%</b></td><td>${fp(m.avg)}</td>
      <td>${m.avg_days}天</td><td><b class="up">${m.ret_per_day >= 0 ? '+' : ''}${m.ret_per_day}%/天</b></td>
      <td>${m.pf}</td><td>${fp(m.worst)}</td><td>${m.max_cl}</td>
    </tr>`;
  }).join("");
}

function renderAll() {
  const m = RPT.meta || {};
  document.getElementById("metaLine").textContent =
    `生成：${m.generated_at} ｜ 样本：${m.stock_cnt}只主板非亏股 (${m.date_min}~${m.date_max}) ｜ V17双核 -1.5%成交:${m.v17_dip15_cnt}笔 / 混合买:${m.v17_hybrid_cnt}笔 / B1平低开:${m.v17_open_cnt}笔 ｜ 扣费${m.fee_pct}%+滑点${m.slip_pct}% ｜ 耗时${m.elapsed_s}s`;

  const fmtW = (x, showDays=false) => x && x.cnt ? `<b class="gold">${x.win}%</b> / ${fp(x.avg)} / ${showDays ? (x.avg_days + "天") : ("PF " + x.pf + " / " + x.max_cl + "连亏")}` : "-";
  document.getElementById("wfTbody").innerHTML = (RPT.waterfall || []).map(w => `<tr>
    <td class="left"><b>${w.label}</b></td><td><b>${w.cnt}</b></td>
    <td>${fmtW(w.s7_t5, false)}</td><td>${fmtW(w.s7_asym, true)}</td>
    <td>${fmtW(w.s10_t5, false)}</td><td>${fmtW(w.s10_asym, true)}</td>
  </tr>`).join("");

  renderExits();

  const ports = RPT.portfolios || [];
  document.getElementById("portTbody").innerHTML = ports.map(p => `<tr>
    <td class="left"><b>${p.name}</b></td><td><b>¥${Number(p.final_eq).toLocaleString()}</b></td>
    <td class="${p.profit_rmb >= 0 ? 'up' : 'down'}">${p.profit_rmb >= 0 ? '+' : ''}${Number(p.profit_rmb).toLocaleString()}</td>
    <td><b class="gold">${p.cagr >= 0 ? '+' : ''}${p.cagr}%</b></td>
    <td class="down">-${p.max_dd}%</td><td>${p.trades}</td><td><b>${p.win}%</b></td>
    <td>${p.pf}</td><td>${p.win_months}</td><td>${p.util_pct}%</td><td>换${p.swap_cnt} / 缺钱${p.missed_cnt}</td>
  </tr>`).join("");

  if (typeof echarts !== "undefined" && ports.length) {
    if (EQ_CHART) EQ_CHART.dispose();
    EQ_CHART = echarts.init(document.getElementById("eqChart"));
    const dates = ports[0].curve.map(x => x[0]);
    const colors = ["#94a3b8", "#38bdf8", "#a855f7", "#f59e0b", "#4ade80", "#f43f5e", "#facc15"];
    EQ_CHART.setOption({
      backgroundColor: "#0b0e14", tooltip: { trigger: "axis" },
      legend: { data: ports.map(p => p.name), textStyle: { color: "#cbd5e1", fontSize: 10 }, type: "scroll" },
      grid: { left: 56, right: 16, top: 34, bottom: 24 },
      xAxis: { type: "category", data: dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
      yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8", formatter: v => (v/10000).toFixed(1)+"万" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: ports.map((p, idx) => ({ name: p.name, type: "line", showSymbol: false, lineStyle: { width: idx === 4 || idx === 6 ? 2.5 : 1.5, color: colors[idx % colors.length] }, data: p.curve.map(x => x[1]) }))
    });
  }

  const fmtH = (x) => x && x.cnt ? `${x.cnt}笔 / <b>${x.win}%</b> / ${fp(x.avg)}` : "0笔";
  document.getElementById("hyTbody").innerHTML = (RPT.halfyear || []).map(h => `<tr>
    <td><b>${h.period}</b></td><td>${fmtH(h.v164_s7t5)}</td><td>${fmtH(h.v17_s7t5)}</td>
    <td>${fmtH(h.v17_e4)}</td><td>${fmtH(h.v17_s10t5)}</td><td>${fmtH(h.v17_e8)}</td>
  </tr>`).join("");

  document.getElementById("aiDigestBox").value = buildAiDigestText();
}

function buildAiDigestText() {
  const m = RPT.meta || {};
  const L = [];
  L.push(`# V17.0 上线前终极验收数据摘要`);
  L.push(`样本:${m.stock_cnt}只主板非亏股 | 区间:${m.date_min}~${m.date_max} | V17双核-1.5%成交:${m.v17_dip15_cnt}笔 | 混合买:${m.v17_hybrid_cnt}笔 | B1平低开:${m.v17_open_cnt}笔 | 扣费:${m.fee_pct}%+滑点:${m.slip_pct}%`);
  L.push(`\n## 1. 5大毒瘤切除瀑布`);
  (RPT.waterfall || []).forEach(w => {
    L.push(`- ${w.label}(${w.cnt}笔): 卖7T5=${w.s7_t5.win}%/${w.s7_t5.avg}%(PF${w.s7_t5.pf}/连亏${w.s7_t5.max_cl}) | 不对称E4=${w.s7_asym.win}%/${w.s7_asym.avg}%(${w.s7_asym.avg_days}天) | 卖10T5=${w.s10_t5.win}%/${w.s10_t5.avg}%(PF${w.s10_t5.pf}) | 不对称E8=${w.s10_asym.win}%/${w.s10_asym.avg}%(${w.s10_asym.avg_days}天)`);
  });
  L.push(`\n## 2. 8大卖法（对称 vs 不对称弱T+3/强T+5）`);
  (RPT.pool_order || []).forEach(pk => {
    const p = RPT.pools[pk];
    L.push(`### ${p.name}(${p.cnt}笔)`);
    (RPT.exit_order || []).forEach(ek => {
      const s = p.exits[ek];
      L.push(`- ${ek}: 胜${s.win}% | 均${s.avg >= 0 ? '+' : ''}${s.avg}% | 均持${s.avg_days}天 | 日均${s.ret_per_day}%/天 | PF${s.pf} | 最惨${s.worst}% | 连亏${s.max_cl}`);
    });
  });
  L.push(`\n## 3. 10万元真实账户7大方案（含汰弱换强）`);
  (RPT.portfolios || []).forEach(p => {
    L.push(`- ${p.name}: 期末¥${p.final_eq}(赚${p.profit_rmb >= 0 ? '+' : ''}${p.profit_rmb}) | 年化${p.cagr}% | 回撤-${p.max_dd}% | ${p.trades}笔 | 胜${p.win}% | 均${p.avg}% | PF${p.pf} | 盈利月${p.win_months} | 利用率${p.util_pct}% | 换强${p.swap_cnt}次/缺钱踏空${p.missed_cnt}次`);
  });
  L.push(`\n## 4. 4个半年度跨周期验真`);
  (RPT.halfyear || []).forEach(h => {
    L.push(`- ${h.period}: V16.4卖7T5(${h.v164_s7t5.cnt}笔/${h.v164_s7t5.win}%/${h.v164_s7t5.avg}%) | V17卖7T5(${h.v17_s7t5.cnt}笔/${h.v17_s7t5.win}%/${h.v17_s7t5.avg}%) | V17不对称E4(${h.v17_e4.cnt}笔/${h.v17_e4.win}%/${h.v17_e4.avg}%) | V17卖10T5(${h.v17_s10t5.cnt}笔/${h.v17_s10t5.win}%/${h.v17_s10t5.avg}%) | V17不对称E8(${h.v17_e8.cnt}笔/${h.v17_e8.win}%/${h.v17_e8.avg}%)`);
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
    toast.textContent = ok ? `✅ 已复制完整 V17.0 终极验收数据（${txt.length}字），直接粘贴发给 AI 即可！` : "⚠️ 浏览器拦截自动复制，已为你全选底部文本框，长按复制即可。";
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
    print(f"🛡️ 启动 V17.0 上线前终极验收（{BT_MAX_STOCKS}只主板非亏股 × {BT_DAYS}日）...", flush=True)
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

    all_dip15, all_open = [], []
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_v170, q, df, idx_map, sh_bull20_map, breadth_map, scissor_map) for q, df in loaded_pairs]
        for fut in as_completed(futs):
            de, oe = fut.result()
            if de:
                all_dip15.extend(de)
            if oe:
                all_open.extend(oe)

    sim_dates = idx_dates[min(65, len(idx_dates) - 1):]
    report = build_v170_report(all_dip15, all_open, sim_dates, len(loaded_pairs), time.time() - t0)

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\n✅ V17.0 终极验收报告已生成：{HTML_OUT}", flush=True)
    for w in report["waterfall"]:
        print(f"  🔪 {w['label']} ({w['cnt']}笔) -> 卖7T5: {w['s7_t5']['win']}% / {w['s7_t5']['avg']:+.2f}% | 不对称E4: {w['s7_asym']['win']}% / {w['s7_asym']['avg']:+.2f}%({w['s7_asym']['avg_days']}天)", flush=True)
    for p in report["portfolios"]:
        print(f"  💰 {p['name']} -> 期末¥{p['final_eq']} | 年化 {p['cagr']:+.2f}% | 回撤 -{p['max_dd']}% | 胜率 {p['win']}% ({p['trades']}笔 · 换强{p['swap_cnt']}/缺钱{p['missed_cnt']})", flush=True)


if __name__ == "__main__":
    main()