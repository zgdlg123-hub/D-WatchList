import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/recovery_report.html"
JSON_OUT = "docs/recovery_report.json"
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
MAX_HOLD_DAYS = 20  # 逐日精准追踪 T+1 ~ T+20 每一天！

POOL_ORDER = ["ELITE_ALL", "LOW_QI", "DI_TO_QI", "TU_RES", "XI_RES", "BOX_BREAK"]
POOL_CN = {
    "ELITE_ALL": "🏆 四大王牌+箱体合池",
    "LOW_QI": "👑 低灯启（0~4灯+启）",
    "DI_TO_QI": "🔥 底→启接力",
    "TU_RES": "🔵 提纯[突]共振",
    "XI_RES": "🟡 提纯[吸]共振",
    "BOX_BREAK": "📦 箱体倍阳出坑",
}

STRAT_ORDER = [
    "S1_SELL10_T3",
    "S2_SELL7_T3",
    "S3_HALF3_MA5",
    "S4_HALF4_BBI",
    "S5_FULL_MA5_WAIVE",
    "S6_HOLD_TO_RED_20D",
]
STRAT_CN = {
    "S1_SELL10_T3": "👑 现有主力·卖10（-4.5%损/T+3清）",
    "S2_SELL7_T3": "🎯 现有高胜率·卖7（+3%卖半/T+3清）",
    "S3_HALF3_MA5": "🚀 双轨A·+3%卖半+余半破5日线清(最长20日)",
    "S4_HALF4_BBI": "🌊 双轨B·+4%卖半+余半破生命线清(最长20日)",
    "S5_FULL_MA5_WAIVE": "🔥 满仓主升豁免（T+3盈≥5%站5日线解除T+3）",
    "S6_HOLD_TO_RED_20D": "💀 对照·不设止损死扛等变红(摸+0.5%走/满20日清)",
}


def _sf(v, d=0.0):
    try:
        x = float(v)
        return d if (np.isnan(x) or np.isinf(x)) else x
    except Exception:
        return d


def _ret(px, entry, fee_pct=0.20):
    return (px / max(entry, 1e-6) - 1.0) * 100.0 - fee_pct


def sim_sell10_t3(entry, s, buy_bar, bad_core, fee_pct=0.20):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp25 = round(entry * 1.025, 2)
    tp50 = round(entry * 1.050, 2)
    tp60 = round(entry * 1.060, 2)
    if buy_bar + 1 >= n:
        return None
    arm_be = False
    for d in range(1, 4):
        idx = buy_bar + d
        if idx >= n:
            return _ret(float(C[n - 1]), entry, fee_pct)
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        fl = be02 if arm_be else sl45
        if l <= fl:
            return _ret(min(o, fl), entry, fee_pct)
        if d >= 2 and h >= tp60:
            return _ret(max(o, tp50 if c < tp50 else c), entry, fee_pct)
        if bool(bad_core[idx]) and not bool(s["zt"][idx]):
            return _ret(c, entry, fee_pct)
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if d == 3:
            return _ret(c, entry, fee_pct)
    return _ret(float(C[min(buy_bar + 3, n - 1)]), entry, fee_pct)


def sim_sell7_t3(entry, s, buy_bar, bad_core, fee_pct=0.20):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl35 = round(entry * 0.965, 2)
    be02 = round(entry * 1.002, 2)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    if buy_bar + 1 >= n:
        return None
    sold_half = False
    r_a = 0.0
    for d in range(1, 4):
        idx = buy_bar + d
        if idx >= n:
            rb = _ret(float(C[n - 1]), entry, fee_pct)
            return (0.5 * r_a + 0.5 * rb) if sold_half else rb
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        fl = be02 if sold_half else sl35
        if l <= fl:
            rb = _ret(min(o, fl), entry, fee_pct)
            return (0.5 * r_a + 0.5 * rb) if sold_half else rb
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry, fee_pct)
        if sold_half and h >= tp70 and d >= 2:
            return 0.5 * r_a + 0.5 * _ret(max(o, tp70), entry, fee_pct)
        if bool(bad_core[idx]) and not bool(s["zt"][idx]):
            rb = _ret(c, entry, fee_pct)
            return (0.5 * r_a + 0.5 * rb) if sold_half else rb
        if d == 3:
            rb = _ret(c, entry, fee_pct)
            return (0.5 * r_a + 0.5 * rb) if sold_half else rb
    return None


def sim_half_trend(entry, s, buy_bar, bad_core, half_tp_pct=3.0, line_key="ma5", max_days=20, fee_pct=0.20):
    """
    主升双轨卖法（解决“怎么抓住大高度牛股一直拿着不动”）：
    - 未卖半前：死守 -4.5% 防针止损；若 T+3 尾盘仍未触发卖半且浮盈 < 2% 且破线，则按 T+3 闭环不死耗；
    - 一旦盘中冲到 +half_tp_pct%：立刻先卖半落袋，剩余底仓解除 T+3 锁，保本线抬至 +0.2%；
    - 余半底仓只认日线硬线（收盘跌破 5 日线 / BBI 生命线，或出逃顶红牌，或从最高回撤 >= 7.5%）才清，最长拿满 20 天吃足主升浪！
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    line_arr = s.get(line_key)
    if line_arr is None:
        line_arr = s.get("bbi")
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp_half = round(entry * (1.0 + half_tp_pct / 100.0), 2)
    if buy_bar + 1 >= n:
        return None, 0
    sold_half = False
    r_a = 0.0
    peak_px = entry
    last_d = min(max_days, n - 1 - buy_bar)
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        if h > peak_px:
            peak_px = h
        is_zt = bool(s["zt"][idx])
        fl = be02 if sold_half else sl45
        if l <= fl and (not is_zt):
            rb = _ret(min(o, fl), entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if (not sold_half) and h >= tp_half:
            sold_half = True
            r_a = _ret(max(o, tp_half), entry, fee_pct)
        # 涨停封板绝不卖飞
        if is_zt:
            if d == last_d:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
            continue
        # 尚未脱离成本区：最晚 T+3 尾盘不强就按超短撤，绝不把弱股拖成20天长套
        if (not sold_half) and d >= 3:
            rb = _ret(c, entry, fee_pct)
            return rb, d
        # 已卖半底仓：启动主升浪趋势跟踪（不破5日线/生命线就拿着不动！）
        if sold_half and d >= 2:
            ln_v = _sf(line_arr[idx], 0.0) if line_arr is not None else 0.0
            dd_pct = ((peak_px - c) / peak_px * 100.0) if peak_px > 0 else 0.0
            if (ln_v > 0 and c < ln_v * 0.996) or bool(bad_core[idx]) or (peak_px >= entry * 1.12 and dd_pct >= 7.5) or d == last_d:
                rb = _ret(c, entry, fee_pct)
                return (0.5 * r_a + 0.5 * rb), d
    rb = _ret(float(C[buy_bar + last_d]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), last_d


def sim_full_ma5_waive(entry, s, buy_bar, bad_core, max_days=20, fee_pct=0.20):
    """
    满仓主升豁免版：
    - 前3日按卖10逻辑跑；
    - 到了 T+3 尾盘，如果浮盈 >= +5% 且收盘站稳 5 日线（或期间封过涨停），自动解除 T+3 强制清仓！
    - 之后只要收盘不破 5 日线、没出【雷/落/破】红牌、未从最高回撤 >= 7%，就一直拿着不动！
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s.get("ma5")
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp25 = round(entry * 1.025, 2)
    if buy_bar + 1 >= n:
        return None, 0
    arm_be = False
    waived = False
    had_zt = False
    peak_px = entry
    last_d = min(max_days, n - 1 - buy_bar)
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        if h > peak_px:
            peak_px = h
        is_zt = bool(s["zt"][idx])
        if is_zt:
            had_zt = True
        fl = be02 if arm_be else sl45
        if l <= fl and (not is_zt):
            return _ret(min(o, fl), entry, fee_pct), d
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if is_zt:
            if d == last_d:
                return _ret(c, entry, fee_pct), d
            continue
        if bool(bad_core[idx]):
            return _ret(c, entry, fee_pct), d
        m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
        if d == 3:
            pnl_c = (c / entry - 1.0) * 100.0
            if (pnl_c >= 5.0 or had_zt) and (m5v <= 0 or c >= m5v * 0.996):
                waived = True
            else:
                return _ret(c, entry, fee_pct), d
        elif d > 3 and waived:
            dd_pct = ((peak_px - c) / peak_px * 100.0) if peak_px > 0 else 0.0
            if (m5v > 0 and c < m5v * 0.996) or dd_pct >= 7.0 or d == last_d:
                return _ret(c, entry, fee_pct), d
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct), last_d


def sim_hold_to_red_20d(entry, s, buy_bar, max_days=20, fee_pct=0.20):
    """对照组：不设止损死扛等变红（盘中摸到 +0.5% 保本微红就跑，最多扛 20 天清仓）"""
    n = s["n"]
    O, H, C = s["O"], s["H"], s["C"]
    target_px = round(entry * 1.005, 2)
    last_d = min(max_days, n - 1 - buy_bar)
    if last_d < 1:
        return None
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, c = float(O[idx]), float(H[idx]), float(C[idx])
        if o >= target_px:
            return _ret(o, entry, fee_pct)
        if h >= target_px:
            return _ret(target_px, entry, fee_pct)
        if d == last_d:
            return _ret(c, entry, fee_pct)
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct)


def analyze_stock_recovery(q, df, idx_map, sh_bull20_map, breadth_map):
    mv = float(q.get("float_mv") or 50.0)
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=BT_DAYS)
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=False,
        chip_lookback=BT_DAYS,
    )
    n = s["n"]
    if n < 95:
        return []
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    if is_loss:
        return []  # V16.2 铁律：只统计非亏盈利主板股
    is_low_val = bool(q.get("is_low_val", False))
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)
    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    xi_cnt = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
    bad_core = (s["r_lei"] | s["m_luo"] | s["zj_luo"] | s["r_luo"] | s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)

    events = []
    # 留足未来 20 个交易日窗口，保证 1~20 天逐日统计 100% 样本齐整无截断偏差！
    for i in range(65, n - (MAX_HOLD_DAYS + 2)):
        c_i = float(C[i])
        if c_i < 2.2 or bool(s["zt"][i]):
            continue
        if _sf(s["est_amt"][i], 0.0) < dyn_liq_floor:
            continue
        d_str = dates[i]
        if not bool(sh_bull20_map.get(d_str, True)):
            continue
        up_r, dt_r, _ = breadth_map.get(d_str, (50.0, 0.0, 50.0))
        if up_r < v98.BREADTH_DIVERGE_UP_RATIO or dt_r >= 0.60:
            continue

        ln = int(s["lights"][i])
        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        xi_i = int(xi_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
        pools = []
        if qi_i >= 2 and ln <= 4:
            pools.append("LOW_QI")
        if qi_i >= 2 and prev_di2:
            pools.append("DI_TO_QI")
        if tu_i >= 2:
            pools.append("TU_RES")
        if xi_i >= 2:
            pools.append("XI_RES")
        r_bb = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_bb.get("passed"):
            pools.append("BOX_BREAK")
        if not pools:
            continue

        # 严格按买法2实盘撮合（T+1 开盘 -3.0%~+1.0%，盘中踩 -1.5%，加 +0.25% 实盘滑点）
        nb = i + 1
        o1, h1, l1, c1 = float(O[nb]), float(H[nb]), float(L[nb]), float(C[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        not_one_line = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
        dip15 = round(c_i * 0.985, 2)
        if not (not_one_line and (-3.0 <= op1 <= 1.0) and (l1 <= dip15)):
            continue
        entry_opt = min(o1, dip15)
        entry = min(h1, round(entry_opt * (1.0 + SLIP_PCT / 100.0), 2))
        if entry <= 0:
            continue

        # 买日收盘净盈亏（扣0.20%费用，判断买入当天收盘是不是已经亏了）
        be_px = entry * (1.0 + FEE_PCT / 100.0)
        buy_day_ret = round(_ret(c1, entry, FEE_PCT), 2)
        is_loss_day0 = bool(c1 < be_px)

        # 逐日精准记录买后第 1 天 ~ 第 20 天（T+1 ~ T+20）的每一天变红与回撤轨迹
        first_red_intraday = 0  # 1..20, 0=20天内从未盘中变红
        first_red_close = 0     # 1..20, 0=20天内从未收盘变红
        daily_close_rets = []
        max_up_20d = -99.0
        max_dn_20d = 99.0
        t1_ret = round(_ret(float(C[nb + 1]), entry, FEE_PCT), 2)
        is_loss_t1 = bool(float(C[nb + 1]) < be_px)
        first_red_after_t1 = 0  # 针对 T+1 收盘仍浮亏的样本，从第 2 天起算哪一天首次变红

        for d in range(1, MAX_HOLD_DAYS + 1):
            idx = nb + d
            hd, ld, cd = float(H[idx]), float(L[idx]), float(C[idx])
            up_d = (hd / entry - 1.0) * 100.0 - FEE_PCT
            dn_d = (ld / entry - 1.0) * 100.0 - FEE_PCT
            cl_d = (cd / entry - 1.0) * 100.0 - FEE_PCT
            if up_d > max_up_20d:
                max_up_20d = up_d
            if dn_d < max_dn_20d:
                max_dn_20d = dn_d
            daily_close_rets.append(round(cl_d, 2))
            if first_red_intraday == 0 and hd >= be_px:
                first_red_intraday = d
            if first_red_close == 0 and cd >= be_px:
                first_red_close = d
            if d >= 2 and first_red_after_t1 == 0 and hd >= be_px:
                first_red_after_t1 = d

        # 6 大卖出/主升浪拿住策略实盘对比
        r_s10 = sim_sell10_t3(entry, s, nb, bad_core, FEE_PCT)
        r_s7 = sim_sell7_t3(entry, s, nb, bad_core, FEE_PCT)
        r_h3_ma5, d_h3 = sim_half_trend(entry, s, nb, bad_core, 3.0, "ma5", MAX_HOLD_DAYS, FEE_PCT)
        r_h4_bbi, d_h4 = sim_half_trend(entry, s, nb, bad_core, 4.0, "bbi", MAX_HOLD_DAYS, FEE_PCT)
        r_full_w, d_fw = sim_full_ma5_waive(entry, s, nb, bad_core, MAX_HOLD_DAYS, FEE_PCT)
        r_hold20 = sim_hold_to_red_20d(entry, s, nb, MAX_HOLD_DAYS, FEE_PCT)

        # 检测 T+1~T+3 内是否封板/站5日线（用于大牛股特征统计）
        had_zt_3d = any(bool(s["zt"][nb + d]) for d in range(1, 4))
        stay_ma5_3d = all(float(C[nb + d]) >= _sf(s["ma5"][nb + d], 0.0) * 0.996 for d in range(1, 4))

        events.append({
            "date": d_str,
            "code": q["code"],
            "pools": pools,
            "buy_day_ret": buy_day_ret,
            "t1_ret": t1_ret,
            "is_loss_day0": is_loss_day0,
            "is_loss_t1": is_loss_t1,
            "is_deep_loss_t1": bool(t1_ret <= -4.5),
            "first_red_intraday": first_red_intraday,
            "first_red_close": first_red_close,
            "first_red_after_t1": first_red_after_t1,
            "daily_close_rets": daily_close_rets,
            "max_up_20d": round(max_up_20d, 2),
            "max_dn_20d": round(max_dn_20d, 2),
            "had_zt_3d": had_zt_3d,
            "stay_ma5_3d": stay_ma5_3d,
            "strats": {
                "S1_SELL10_T3": round(r_s10, 2) if r_s10 is not None else None,
                "S2_SELL7_T3": round(r_s7, 2) if r_s7 is not None else None,
                "S3_HALF3_MA5": round(r_h3_ma5, 2) if r_h3_ma5 is not None else None,
                "S4_HALF4_BBI": round(r_h4_bbi, 2) if r_h4_bbi is not None else None,
                "S5_FULL_MA5_WAIVE": round(r_full_w, 2) if r_full_w is not None else None,
                "S6_HOLD_TO_RED_20D": round(r_hold20, 2) if r_hold20 is not None else None,
            },
            "hold_days_trend": {"S3": d_h3, "S4": d_h4, "S5": d_fw},
        })
    return events


def _calc_day_by_day_curve(sub_events, mode="day0"):
    """
    精准计算第 1 天 ~ 第 20 天（每一天！）的变红人数、当天新增%、累计变红%、仍未变红平均亏%与最深坑%
    mode='day0': 买入当天收盘就浮亏的样本，统计 T+1..T+20 每天变红
    mode='t1_shallow': T+1 收盘浮亏在 0%~-4.5%（浅套）的样本，统计 T+2..T+20 每天变红
    mode='t1_deep': T+1 收盘已破 -4.5%（深套）的样本，统计 T+2..T+20 每天变红
    """
    if mode == "day0":
        cohort = [e for e in sub_events if e["is_loss_day0"]]
        start_d = 1
        key_intra = "first_red_intraday"
    elif mode == "t1_shallow":
        cohort = [e for e in sub_events if e["is_loss_t1"] and (not e["is_deep_loss_t1"])]
        start_d = 2
        key_intra = "first_red_after_t1"
    else:
        cohort = [e for e in sub_events if e["is_deep_loss_t1"]]
        start_d = 2
        key_intra = "first_red_after_t1"

    total = len(cohort)
    if total == 0:
        return {
            "total": 0, "recovered_cnt": 0, "recovered_pct": 0.0,
            "unrecovered_cnt": 0, "unrecovered_avg_ret": 0.0, "unrecovered_worst_ret": 0.0,
            "avg_days": 0.0, "median_days": 0.0, "peak_day": 0, "days": [],
        }

    hit_days = [e[key_intra] for e in cohort if e[key_intra] >= start_d]
    unrec = [e for e in cohort if e[key_intra] == 0]
    unrec_rets = [e["daily_close_rets"][-1] for e in unrec if e["daily_close_rets"]]
    unrec_dns = [e["max_dn_20d"] for e in unrec]

    cum_intra = 0
    cum_close = 0
    days_out = []
    peak_day = start_d
    peak_cnt = -1

    for d in range(1, MAX_HOLD_DAYS + 1):
        if d < start_d:
            days_out.append({
                "day": d, "new_intra_cnt": 0, "new_intra_pct": 0.0,
                "cum_intra_pct": 0.0, "cum_close_pct": 0.0,
                "still_red_cnt": total, "still_loss_avg": 0.0, "still_loss_worst": 0.0,
            })
            continue
        new_i = sum(1 for e in cohort if e[key_intra] == d)
        if new_i > peak_cnt:
            peak_cnt = new_i
            peak_day = d
        cum_intra += new_i
        # 收盘首次变红（按当日收盘 >= 成本+费用）
        new_c = sum(1 for e in cohort if e["first_red_close"] == d and d >= start_d)
        cum_close += new_c
        still_loss = [e["daily_close_rets"][d - 1] for e in cohort if (e[key_intra] == 0 or e[key_intra] > d)]
        days_out.append({
            "day": d,
            "new_intra_cnt": new_i,
            "new_intra_pct": round(new_i / total * 100.0, 1),
            "cum_intra_pct": round(cum_intra / total * 100.0, 1),
            "cum_close_pct": round(cum_close / total * 100.0, 1),
            "still_loss_cnt": len(still_loss),
            "still_loss_avg": round(float(np.mean(still_loss)), 2) if still_loss else 0.0,
            "still_loss_worst": round(float(np.min(still_loss)), 2) if still_loss else 0.0,
        })

    return {
        "total": total,
        "recovered_cnt": len(hit_days),
        "recovered_pct": round(len(hit_days) / total * 100.0, 1),
        "unrecovered_cnt": len(unrec),
        "unrecovered_pct": round(len(unrec) / total * 100.0, 1),
        "unrecovered_avg_ret": round(float(np.mean(unrec_rets)), 2) if unrec_rets else 0.0,
        "unrecovered_worst_ret": round(float(np.min(unrec_dns)), 2) if unrec_dns else 0.0,
        "avg_days": round(float(np.mean(hit_days)), 1) if hit_days else 0.0,
        "median_days": round(float(np.median(hit_days)), 1) if hit_days else 0.0,
        "peak_day": peak_day,
        "days": days_out,
    }


def _calc_strat_stats(sub_events, strat_key):
    vals = [float(e["strats"][strat_key]) for e in sub_events if e["strats"].get(strat_key) is not None]
    if not vals:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "big15_cnt": 0, "worst": 0.0, "max_consec_loss": 0, "profit_factor": 0.0}
    wins = [v for v in vals if v > 0]
    losses = [v for v in vals if v <= 0]
    pf = round(sum(wins) / max(abs(sum(losses)), 1e-6), 2) if losses else 9.99
    max_cl, cur_cl = 0, 0
    for v in vals:
        if v <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0
    return {
        "cnt": len(vals),
        "win": round(len(wins) / len(vals) * 100.0, 1),
        "avg": round(float(np.mean(vals)), 2),
        "big15_cnt": sum(1 for v in vals if v >= 15.0),
        "big10_pct": round(sum(1 for v in vals if v >= 10.0) / len(vals) * 100.0, 1),
        "worst": round(float(np.min(vals)), 2),
        "max_consec_loss": max_cl,
        "profit_factor": min(pf, 9.99),
    }


def build_recovery_report(all_events, stock_cnt, date_min, date_max, elapsed_s):
    pools_data = {}
    for pk in POOL_ORDER:
        sub = all_events if pk == "ELITE_ALL" else [e for e in all_events if pk in e["pools"]]
        big_bulls = [e for e in sub if e["max_up_20d"] >= 15.0]
        super_bulls = [e for e in sub if e["max_up_20d"] >= 25.0]
        pools_data[pk] = {
            "name": POOL_CN[pk],
            "total_trades": len(sub),
            "loss_day0": _calc_day_by_day_curve(sub, "day0"),
            "loss_t1_shallow": _calc_day_by_day_curve(sub, "t1_shallow"),
            "loss_t1_deep": _calc_day_by_day_curve(sub, "t1_deep"),
            "strats": {sk: _calc_strat_stats(sub, sk) for sk in STRAT_ORDER},
            "bull_profile": {
                "big15_cnt": len(big_bulls),
                "big15_pct": round(len(big_bulls) / len(sub) * 100.0, 1) if sub else 0.0,
                "super25_cnt": len(super_bulls),
                "super25_pct": round(len(super_bulls) / len(sub) * 100.0, 1) if sub else 0.0,
                "big15_zt3d_pct": round(sum(1 for e in big_bulls if e["had_zt_3d"]) / len(big_bulls) * 100.0, 1) if big_bulls else 0.0,
                "big15_ma5_3d_pct": round(sum(1 for e in big_bulls if e["stay_ma5_3d"]) / len(big_bulls) * 100.0, 1) if big_bulls else 0.0,
                "big15_s10_avg": round(float(np.mean([e["strats"]["S1_SELL10_T3"] for e in big_bulls if e["strats"]["S1_SELL10_T3"] is not None])), 2) if big_bulls else 0.0,
                "big15_s3_avg": round(float(np.mean([e["strats"]["S3_HALF3_MA5"] for e in big_bulls if e["strats"]["S3_HALF3_MA5"] is not None])), 2) if big_bulls else 0.0,
                "big15_s5_avg": round(float(np.mean([e["strats"]["S5_FULL_MA5_WAIVE"] for e in big_bulls if e["strats"]["S5_FULL_MA5_WAIVE"] is not None])), 2) if big_bulls else 0.0,
            },
        }
    return {
        "meta": {
            "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M"),
            "stock_cnt": stock_cnt,
            "total_events": len(all_events),
            "date_min": date_min,
            "date_max": date_max,
            "fee_pct": FEE_PCT,
            "slip_pct": SLIP_PCT,
            "max_hold_days": MAX_HOLD_DAYS,
            "elapsed_s": round(elapsed_s, 1),
        },
        "pool_order": POOL_ORDER,
        "strat_order": STRAT_ORDER,
        "strat_cn": STRAT_CN,
        "pools": pools_data,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V16.2 逐日解套(T+1~T+20)与主升浪拿住专项回测</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #070b14; color: #e2e8f0; padding: 10px; }
    .wrap { max-width: 1280px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 12px 14px; background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; margin-bottom: 10px; }
    h1 { font-size: 17px; margin: 0; color: #facc15; }
    .meta { font-size: 11.8px; color: #94a3b8; margin-top: 3px; }
    .btn { border: none; border-radius: 8px; padding: 7px 11px; font-size: 12px; font-weight: 700; cursor: pointer; text-decoration: none; background: #2563eb; color: #fff; display: inline-flex; align-items: center; gap: 4px; }
    .btn-ai { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; box-shadow: 0 2px 8px rgba(5,150,105,0.35); }
    .top-acts { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .copy-toast { display: none; padding: 8px 11px; margin-bottom: 10px; border-radius: 9px; background: rgba(22,163,74,0.2); border: 1px solid #4ade80; color: #bbf7d0; font-size: 12px; font-weight: 700; }
    .copy-toast.show { display: block; }
    .tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 6px 11px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .sub-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 9px; }
    .stab { border: 1px solid #334155; background: #0b111e; color: #94a3b8; border-radius: 8px; padding: 5px 10px; font-size: 11.6px; font-weight: 700; cursor: pointer; }
    .stab.active { background: #2563eb; color: #fff; border-color: #60a5fa; }
    .card { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 10px; }
    .card h2 { margin: 0 0 8px 0; font-size: 14.5px; color: #f8fafc; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    @media (max-width: 720px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #141d2e; border: 1px solid #26344d; border-radius: 10px; padding: 9px 10px; }
    .kpi .k { font-size: 11px; color: #94a3b8; font-weight: 700; }
    .kpi .v { font-size: 19px; font-weight: 900; margin: 3px 0; color: #facc15; }
    .kpi .s { font-size: 10.6px; color: #cbd5e1; line-height: 1.4; }
    .chart-box { width: 100%; height: 270px; margin-bottom: 10px; }
    .tbl-box { overflow-x: auto; border: 1px solid #1e293b; border-radius: 9px; }
    table { width: 100%; border-collapse: collapse; min-width: 580px; font-size: 12px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td.left, th.left { text-align: left; }
    .up { color: #f87171; font-weight: 800; }
    .down { color: #4ade80; font-weight: 800; }
    .gold { color: #facc15; font-weight: 800; }
    .note { background: rgba(30,58,138,0.22); border: 1px solid #263859; border-radius: 9px; padding: 8px 11px; font-size: 12px; color: #cbd5e1; line-height: 1.6; margin-bottom: 10px; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 220px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.5px; line-height: 1.55; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; resize: vertical; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 亏损逐日变红(T+1~T+20精确到每一天) &amp; 大牛股拿住专项回测</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>
    <div class="tabs" id="poolTabs"></div>
    <div class="card">
      <h2>📅 模块一：亏损后“精确到每一天(第1天~第20天)”变红概率与代价</h2>
      <div class="sub-tabs" id="cohortTabs">
        <button class="stab active" id="st_day0" onclick="setCohort('day0')">买入当天收盘即浮亏（测 T+1~T+20）</button>
        <button class="stab" id="st_shallow" onclick="setCohort('t1_shallow')">T+1 收盘浅套 0%~-4.5%（测 T+2~T+20）</button>
        <button class="stab" id="st_deep" onclick="setCohort('t1_deep')">T+1 收盘深套破 -4.5%（测 T+2~T+20）</button>
      </div>
      <div class="kpis" id="recKpis"></div>
      <div id="recChart" class="chart-box"></div>
      <div class="tbl-box">
        <table>
          <thead>
            <tr>
              <th>第 N 天</th>
              <th>当天首次变红(笔)</th>
              <th>当天新增变红%</th>
              <th>截至当日累计变红%(盘中)</th>
              <th>截至当日累计收盘红%</th>
              <th>当日仍套住(笔)</th>
              <th>未解套平均浮亏</th>
              <th>未解套最深坑</th>
            </tr>
          </thead>
          <tbody id="recTbody"></tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <h2>🚀 模块二：大高度牛股怎么抓住一直拿住？（T+3超短 vs 主升浪破线拿着 vs 死扛对比）</h2>
      <div class="note" id="bullNote">--</div>
      <div class="tbl-box">
        <table>
          <thead>
            <tr>
              <th class="left">持仓与卖出策略</th>
              <th>成交笔数</th>
              <th>胜率%</th>
              <th>单笔实盘均益%</th>
              <th>赚≥10%占比</th>
              <th>盈亏比</th>
              <th>最惨单笔坑</th>
              <th>最大连亏</th>
            </tr>
          </thead>
          <tbody id="stratTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card" id="aiDigestCard">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用完整数据摘要（底部双保险 · 点按钮或长按全选复制）</h2>
        <div class="top-acts">
          <button class="btn btn-ai" id="btnCopyAiBot" onclick="copyAiDigest()">📋 一键复制全部</button>
          <button class="btn" style="background:#334155;" onclick="selectAiDigestBox()">✅ 全选文本框</button>
        </div>
      </div>
      <textarea id="aiDigestBox" class="ai-textarea" readonly onclick="this.select()"></textarea>
    </div>
  </div>
<script>
const RPT = __REPORT_JSON__;
let CUR_POOL = "ELITE_ALL";
let CUR_COHORT = "day0";
let CHART_INST = null;

function fmtPct(v) {
  const n = Number(v || 0);
  const cls = n > 0 ? "up" : (n < 0 ? "down" : "");
  return `<span class="${cls}">${n >= 0 ? "+" : ""}${n.toFixed(2)}%</span>`;
}
function setPool(pk) { CUR_POOL = pk; renderAll(); }
function setCohort(ck) { CUR_COHORT = ck; renderAll(); }

function renderAll() {
  const m = RPT.meta || {};
  document.getElementById("metaLine").textContent =
    `生成：${m.generated_at} ｜ 样本：${m.stock_cnt}只主板非亏股 × ${m.date_min}~${m.date_max}（共 ${m.total_events} 笔买法2实盘成交 · 已扣${m.fee_pct}%费+${m.slip_pct}%滑点 · 耗时${m.elapsed_s}s）`;

  document.getElementById("poolTabs").innerHTML = (RPT.pool_order || []).map(pk => {
    const p = RPT.pools[pk];
    return `<button class="tab ${CUR_POOL === pk ? 'active' : ''}" onclick="setPool('${pk}')">${p.name} (${p.total_trades})</button>`;
  }).join("");

  ["day0", "t1_shallow", "t1_deep"].forEach(k => {
    const id = k === "day0" ? "st_day0" : (k === "t1_shallow" ? "st_shallow" : "st_deep");
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", CUR_COHORT === k);
  });

  const p = RPT.pools[CUR_POOL];
  const rec = CUR_COHORT === "day0" ? p.loss_day0 : (CUR_COHORT === "t1_shallow" ? p.loss_t1_shallow : p.loss_t1_deep);
  document.getElementById("recKpis").innerHTML = `
    <div class="kpi"><div class="k">浮亏样本总数</div><div class="v">${rec.total} 笔</div><div class="s">最密集解套日：第 <b>${rec.peak_day}</b> 天</div></div>
    <div class="kpi"><div class="k">20天内变红概率</div><div class="v" style="color:#4ade80;">${rec.recovered_pct}%</div><div class="s">共 ${rec.recovered_cnt} 笔成功翻红</div></div>
    <div class="kpi"><div class="k">变红中位 / 平均天数</div><div class="v">${rec.median_days} / ${rec.avg_days} 天</div><div class="s">精确到交易日（不含周末）</div></div>
    <div class="kpi"><div class="k">20天仍死套率 / 均亏</div><div class="v" style="color:#f87171;">${rec.unrecovered_pct || 0}%</div><div class="s">20日末均亏 ${fmtPct(rec.unrecovered_avg_ret)} · 最深 ${fmtPct(rec.unrecovered_worst_ret)}</div></div>
  `;

  const days = rec.days || [];
  document.getElementById("recTbody").innerHTML = days.map(d => `
    <tr>
      <td><b>第 ${d.day} 天 (T+${d.day})</b></td>
      <td>${d.new_intra_cnt}</td>
      <td>${d.new_intra_pct}%</td>
      <td><b class="gold">${d.cum_intra_pct}%</b></td>
      <td>${d.cum_close_pct}%</td>
      <td>${d.still_loss_cnt}</td>
      <td>${fmtPct(d.still_loss_avg)}</td>
      <td>${fmtPct(d.still_loss_worst)}</td>
    </tr>
  `).join("");

  if (typeof echarts !== "undefined") {
    if (CHART_INST) CHART_INST.dispose();
    CHART_INST = echarts.init(document.getElementById("recChart"));
    CHART_INST.setOption({
      backgroundColor: "#0b0e14",
      tooltip: { trigger: "axis" },
      legend: { data: ["累计变红概率%(盘中)", "累计收盘站红%", "当天新增变红%"], textStyle: { color: "#cbd5e1", fontSize: 11 } },
      grid: { left: 42, right: 16, top: 34, bottom: 26 },
      xAxis: { type: "category", data: days.map(x => `T+${x.day}`), axisLabel: { color: "#94a3b8", fontSize: 10.5 } },
      yAxis: { type: "value", max: 100, axisLabel: { color: "#94a3b8", formatter: "{value}%" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: [
        { name: "累计变红概率%(盘中)", type: "line", smooth: true, data: days.map(x => x.cum_intra_pct), lineStyle: { width: 2.4, color: "#facc15" }, itemStyle: { color: "#facc15" } },
        { name: "累计收盘站红%", type: "line", smooth: true, data: days.map(x => x.cum_close_pct), lineStyle: { width: 1.8, color: "#4ade80" }, itemStyle: { color: "#4ade80" } },
        { name: "当天新增变红%", type: "bar", data: days.map(x => x.new_intra_pct), itemStyle: { color: "rgba(56,189,248,0.65)" } },
      ]
    });
  }

  const bp = p.bull_profile || {};
  document.getElementById("bullNote").innerHTML =
    `🌟 <b>大高度牛股基因统计（20日内最高冲破 +15%）：</b>本池共诞生 <b>${bp.big15_cnt}</b> 只大牛（占比 <b>${bp.big15_pct}%</b>），其中冲破 +25% 超级牛 <b>${bp.super25_cnt}</b> 只（${bp.super25_pct}%）。`
    + `这些大牛股前3天有 <b>${bp.big15_zt3d_pct}%</b> 封过涨停、<b>${bp.big15_ma5_3d_pct}%</b> 连续站稳 5 日线！`
    + `同样这批大牛股，老卖10(T+3清)平均只吃到 <b>${fmtPct(bp.big15_s10_avg)}</b>，而切到<b>双轨A(+3%卖半+破5日线)</b>能吃到 <b>${fmtPct(bp.big15_s3_avg)}</b>，<b>满仓主升豁免</b>能吃到 <b>${fmtPct(bp.big15_s5_avg)}</b>！`;

  document.getElementById("stratTbody").innerHTML = (RPT.strat_order || []).map(sk => {
    const st = p.strats[sk] || {};
    return `<tr>
      <td class="left"><b>${RPT.strat_cn[sk]}</b></td>
      <td>${st.cnt || 0}</td>
      <td><b>${st.win || 0}%</b></td>
      <td>${fmtPct(st.avg || 0)}</td>
      <td>${st.big10_pct || 0}%</td>
      <td>${st.profit_factor || 0}</td>
      <td>${fmtPct(st.worst || 0)}</td>
      <td>${st.max_consec_loss || 0}连亏</td>
    </tr>`;
  }).join("");
  const box = document.getElementById("aiDigestBox");
  if (box) box.value = buildAiDigestText();
}


function buildAiDigestText() {
  const m = RPT.meta || {};
  const lines = [];
  lines.push(`# V16.2 专项回测数据摘要（逐日解套T+1~T+20 & 主升浪拿住对比）`);
  lines.push(`样本: ${m.stock_cnt}只主板非亏股 | 区间: ${m.date_min}~${m.date_max} | 买法2实盘成交: ${m.total_events}笔 | 扣费:${m.fee_pct}%+滑点:${m.slip_pct}%`);
  lines.push(``);
  (RPT.pool_order || []).forEach(pk => {
    const p = RPT.pools[pk];
    if (!p) return;
    lines.push(`## ${p.name}（共${p.total_trades}笔）`);
    const bp = p.bull_profile || {};
    lines.push(`大牛基因(20日冲≥15%): ${bp.big15_cnt}只(${bp.big15_pct}%) | 超级牛(≥25%): ${bp.super25_cnt}只(${bp.super25_pct}%) | 前3日封板:${bp.big15_zt3d_pct}% | 前3日站5日线:${bp.big15_ma5_3d_pct}% | 大牛均益: 卖10=${bp.big15_s10_avg}% / 双轨A=${bp.big15_s3_avg}% / 满仓豁免=${bp.big15_s5_avg}%`);
    lines.push(`[6大策略对比]`);
    (RPT.strat_order || []).forEach(sk => {
      const st = (p.strats && p.strats[sk]) || {};
      lines.push(`- ${RPT.strat_cn[sk]}: 胜率${st.win}% | 均益${st.avg >= 0 ? '+' : ''}${st.avg}% | 赚≥10%占${st.big10_pct}% | 盈亏比${st.profit_factor} | 最惨${st.worst}% | 最大连亏${st.max_consec_loss}`);
    });
    const cohorts = [
      ["买入当日收盘浮亏(T+1~T+20)", p.loss_day0, 1],
      ["T+1浅套0%~-4.5%(T+2~T+20)", p.loss_t1_shallow, 2],
      ["T+1深套破-4.5%(T+2~T+20)", p.loss_t1_deep, 2],
    ];
    cohorts.forEach(([lbl, rec, startD]) => {
      if (!rec || !rec.total) return;
      lines.push(`[${lbl}] 共${rec.total}笔 | 20日变红${rec.recovered_pct}% | 中位${rec.median_days}天/平均${rec.avg_days}天 | 峰值第${rec.peak_day}天 | 20日仍死套${rec.unrecovered_pct}%(均亏${rec.unrecovered_avg_ret}%/最深${rec.unrecovered_worst_ret}%)`);
      const dayTokens = (rec.days || []).filter(d => d.day >= startD).map(d =>
        `T+${d.day}:+${d.new_intra_pct}%/累${d.cum_intra_pct}%(收${d.cum_close_pct}%/套均${d.still_loss_avg}%)`
      );
      lines.push(`  逐日: ${dayTokens.join(" | ")}`);
    });
    lines.push(``);
  });
  return lines.join("\n");
}

async function copyAiDigest() {
  const txt = buildAiDigestText();
  const toast = document.getElementById("copyToast");
  const btn = document.getElementById("btnCopyAi");
  let ok = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(txt);
      ok = true;
    }
  } catch (_) {}
  if (!ok) {
    try {
      const ta = document.createElement("textarea");
      ta.value = txt;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      ok = document.execCommand("copy");
      ta.remove();
    } catch (_) {}
  }
  if (toast) {
    toast.className = "copy-toast show";
    toast.textContent = ok
      ? `✅ 已复制完整 AI 专用数据摘要（${txt.length}字，含全部形态 T+1~T+20 逐日变红率与 6 大策略对比），直接粘贴发给 AI 即可！`
      : "⚠️ 浏览器拦截了自动复制，请重试或升级浏览器权限。";
  }
  if (!ok) selectAiDigestBox();
  if (ok) {
    ["btnCopyAi", "btnCopyAiBot"].forEach(id => {
      const b = document.getElementById(id);
      if (!b) return;
      const old = b.textContent;
      b.textContent = "✅ 已复制";
      setTimeout(() => { b.textContent = old; }, 2200);
    });
  }
}

function selectAiDigestBox() {
  const box = document.getElementById("aiDigestBox");
  if (!box) return;
  box.scrollIntoView({ behavior: "smooth", block: "center" });
  box.focus();
  box.select();
  try { box.setSelectionRange(0, box.value.length); } catch (_) {}
}

window.addEventListener("resize", () => { if (CHART_INST) CHART_INST.resize(); });
renderAll();
</script>
</body>
</html>
"""


def main():
    t0 = time.time()
    print(f"🔬 启动 V16.2 逐日解套(T+1~T+20精确到每一天) + 主升浪拿住专项回测（{BT_MAX_STOCKS}只 × {BT_DAYS}日）...", flush=True)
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

    loaded_pairs = []
    day_stat = {}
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
                    d_str = d_list[k]
                    st = day_stat.setdefault(d_str, [0, 0, 0])
                    st[0] += 1
                    if pct_v > 0.05:
                        st[1] += 1
                    if pct_v <= -9.80:
                        st[2] += 1
            if idx_f % 400 == 0 or idx_f == len(target_q):
                print(f"  K线拉取进度：{idx_f}/{len(target_q)} ｜ 有效 {len(loaded_pairs)} 只（{time.time() - t0:.1f}s）", flush=True)

    breadth_map = {}
    up_hist = []
    for d in sorted(day_stat.keys()):
        tot, up_c, dt_c = day_stat[d]
        up_r = round(up_c / tot * 100.0, 1) if tot >= 150 else 50.0
        dt_r = round(dt_c / tot * 100.0, 2) if tot >= 150 else 0.0
        up_hist.append(up_r)
        breadth_map[d] = (up_r, dt_r, round(sum(up_hist[-3:]) / len(up_hist[-3:]), 1))

    all_events = []
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_recovery, q, df, idx_map, sh_bull20_map, breadth_map) for q, df in loaded_pairs]
        for fut in as_completed(futs):
            evs = fut.result()
            if evs:
                all_events.extend(evs)

    date_min = idx_dates[min(65, len(idx_dates) - 1)] if idx_dates else ""
    date_max = idx_dates[-1] if idx_dates else ""
    report = build_recovery_report(all_events, len(loaded_pairs), date_min, date_max, time.time() - t0)

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    # 在 Actions 日志里也直接打印合池 1~20 天精确表格，方便手机直接看
    el = report["pools"]["ELITE_ALL"]
    d0 = el["loss_day0"]
    print(f"\n✅ 报告已生成：{HTML_OUT}（共 {len(all_events)} 笔买法2实盘样本）", flush=True)
    print(f"📊 【买入当天收盘浮亏】共 {d0['total']} 笔 ｜ 20天内变红 {d0['recovered_pct']}% ｜ 中位 {d0['median_days']} 天 / 平均 {d0['avg_days']} 天 ｜ 20天仍死套 {d0['unrecovered_pct']}% (均亏 {d0['unrecovered_avg_ret']}%)", flush=True)
    for row in d0["days"]:
        print(f"  T+{row['day']:02d}: 新增变红 {row['new_intra_pct']:4.1f}% | 累计盘中变红 {row['cum_intra_pct']:5.1f}% | 累计收盘红 {row['cum_close_pct']:5.1f}% | 仍套均亏 {row['still_loss_avg']:+6.2f}%", flush=True)
    print("\n🚀 【6 大持仓/主升浪策略对比（合池）】", flush=True)
    for sk in STRAT_ORDER:
        st = el["strats"][sk]
        print(f"  {STRAT_CN[sk]} -> 胜率 {st['win']}% | 均益 {st['avg']:+.2f}% | 盈亏比 {st['profit_factor']} | 最惨 {st['worst']:+.2f}% | 连亏 {st['max_consec_loss']}", flush=True)


if __name__ == "__main__":
    main()