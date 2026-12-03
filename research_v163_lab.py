import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/v163_lab_report.html"
JSON_OUT = "docs/v163_lab_report.json"
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
INIT_CAPITAL = 100000.0
MAX_HOLD_DAYS = 20

POOL_ORDER = ["DUAL_CORE", "LOW_QI", "DI_TO_QI", "LOW_QI_PURE", "ALL_5POOLS"]
POOL_CN = {
    "DUAL_CORE": "🏆 V16.3双核池（低灯启+底→启）",
    "LOW_QI": "👑 S级·低灯启（0~4灯+启）",
    "DI_TO_QI": "🔥 A级·底→启接力",
    "LOW_QI_PURE": "💎 极致提纯·低灯启（低位+光头阳+温和量）",
    "ALL_5POOLS": "📊 旧版5模型全合池（对照组）",
}

EXIT_ORDER = [
    "M1_SELL10_T3",
    "M2_SELL7_T3",
    "M3_SHALLOW_ESC_08",
    "M4_SHALLOW_ESC_12",
    "M5_DUAL_A_MA5",
    "M6_HYBRID_KING",
    "M7_T2_FAST",
    "M8_T5_EXTEND",
    "M9_NO_SL_RED",
]
EXIT_CN = {
    "M1_SELL10_T3": "👑 M1·现有卖10（-4.5%损/+2.5%抬保本/T+3清）",
    "M2_SELL7_T3": "🎯 M2·现有卖7（-3.5%损/+3%卖半/T+3清）",
    "M3_SHALLOW_ESC_08": "🛡️ M3·浅套翻红逃生A（-4.5%损/+3%卖半/浅套T+2~3摸+0.8%跑）",
    "M4_SHALLOW_ESC_12": "🛡️ M4·浅套翻红逃生B（-4.5%损/+3%卖半/浅套T+2~3摸+1.2%跑）",
    "M5_DUAL_A_MA5": "🚀 M5·双轨A（-4.5%损/+3%卖半+余半破5日线/最长20日）",
    "M6_HYBRID_KING": "💎 M6·V16.3缝合王牌（浅套+1%逃生 + +3%卖半 + 强股余半破5日线）",
    "M7_T2_FAST": "⚡ M7·极速T+2清（-4.5%损/+3%卖半/T+2尾盘清）",
    "M8_T5_EXTEND": "📆 M8·宽限T+5清（-4.5%损/+3%卖半/T+5尾盘清）",
    "M9_NO_SL_RED": "💀 M9·对照死扛（无止损摸+0.5%走/满20日清）",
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


# ==================== 9 大卖出策略统一模拟器（均返回 (净收益%, 持有交易日数)） ====================
def sim_m1_sell10(entry, s, buy_bar, bad_core, fee_pct=0.20):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl45, be02 = round(entry * 0.955, 2), round(entry * 1.002, 2)
    tp25, tp50, tp60 = round(entry * 1.025, 2), round(entry * 1.050, 2), round(entry * 1.060, 2)
    arm_be = False
    for d in range(1, 4):
        idx = buy_bar + d
        if idx >= n:
            return _ret(float(C[n - 1]), entry, fee_pct), max(1, d - 1)
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        fl = be02 if arm_be else sl45
        if l <= fl and (not bool(s["zt"][idx])):
            return _ret(min(o, fl), entry, fee_pct), d
        if d >= 2 and h >= tp60:
            return _ret(max(o, tp50 if c < tp50 else c), entry, fee_pct), d
        if bool(bad_core[idx]) and (not bool(s["zt"][idx])):
            return _ret(c, entry, fee_pct), d
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if d == 3:
            return _ret(c, entry, fee_pct), d
    return _ret(float(C[min(buy_bar + 3, n - 1)]), entry, fee_pct), 3


def sim_m2_sell7(entry, s, buy_bar, bad_core, max_d=3, sl_mult=0.965, fee_pct=0.20):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    sl_px, be02 = round(entry * sl_mult, 2), round(entry * 1.002, 2)
    tp30, tp70 = round(entry * 1.030, 2), round(entry * 1.070, 2)
    sold_half, r_a = False, 0.0
    for d in range(1, max_d + 1):
        idx = buy_bar + d
        if idx >= n:
            rb = _ret(float(C[n - 1]), entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), max(1, d - 1)
        o, h, l, c = float(O[idx]), float(H[idx]), float(L[idx]), float(C[idx])
        fl = be02 if sold_half else sl_px
        if l <= fl and (not bool(s["zt"][idx])):
            rb = _ret(min(o, fl), entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry, fee_pct)
        if sold_half and h >= tp70 and d >= 2:
            return (0.5 * r_a + 0.5 * _ret(max(o, tp70), entry, fee_pct)), d
        if bool(bad_core[idx]) and (not bool(s["zt"][idx])):
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if d == max_d:
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
    return None, 1


def sim_shallow_escape(entry, s, buy_bar, bad_core, esc_pct=0.8, allow_trend_half=False, max_trend_days=20, fee_pct=0.20):
    """
    V16.3 核心新卖法：浅套翻红逃生（+可选：强股余半破5日线拿主升）
    - 保命硬闸：未卖半前跌破 -4.5% 防针止损立刻砍；
    - 强势分支：只要冲到 +3.0% 立刻先卖半落袋，余半抬保本 +0.2%：
        * 若 allow_trend_half=False：余半冲 +7% 或 T+3 尾盘清；
        * 若 allow_trend_half=True ：余半解除 T+3 锁，收盘破 5 日线 / 红牌 / 高位回撤>=7.5% 才清（最长20日）；
    - 浅套逃生分支：如果 T+1 收盘处于浅套（< +0.2% 且未触发过卖半），则在 T+2 / T+3 只要盘中反抽摸到 +esc_pct%
      直接保本微赚清仓，把原本拖到 T+3 尾盘亏损的单子转化为高胜率微赚单！
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s.get("ma5")
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    esc_px = round(entry * (1.0 + esc_pct / 100.0), 2)
    sold_half, r_a = False, 0.0
    shallow_mode = False
    peak_px = entry
    max_d = max_trend_days if allow_trend_half else 3
    last_d = min(max_d, n - 1 - buy_bar)
    if last_d < 1:
        return None, 1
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
        # 浅套逃生触发：T+1 收盘浅套的票，T+2/T+3 只要翻红摸到 +esc_pct% 直接微赚落袋！
        if shallow_mode and (not sold_half) and d in (2, 3):
            if o >= esc_px:
                return _ret(o, entry, fee_pct), d
            if h >= esc_px:
                return _ret(esc_px, entry, fee_pct), d
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry, fee_pct)
        if is_zt:
            if d == last_d:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
            continue
        if bool(bad_core[idx]):
            rb = _ret(c, entry, fee_pct)
            return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        if d == 1 and (not sold_half) and c < be02:
            shallow_mode = True
        if not allow_trend_half:
            if sold_half and h >= tp70 and d >= 2:
                return (0.5 * r_a + 0.5 * _ret(max(o, tp70), entry, fee_pct)), d
            if d == 3:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
        else:
            if (not sold_half) and d >= 3:
                return _ret(c, entry, fee_pct), d
            if sold_half and d >= 2:
                m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
                dd_pct = ((peak_px - c) / peak_px * 100.0) if peak_px > 0 else 0.0
                if (m5v > 0 and c < m5v * 0.996) or (peak_px >= entry * 1.12 and dd_pct >= 7.5) or d == last_d:
                    rb = _ret(c, entry, fee_pct)
                    return (0.5 * r_a + 0.5 * rb), d
    rb = _ret(float(C[buy_bar + last_d]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), last_d


def sim_dual_a_ma5(entry, s, buy_bar, bad_core, fee_pct=0.20):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s.get("ma5")
    sl45, be02, tp30 = round(entry * 0.955, 2), round(entry * 1.002, 2), round(entry * 1.030, 2)
    sold_half, r_a, peak_px = False, 0.0, entry
    last_d = min(MAX_HOLD_DAYS, n - 1 - buy_bar)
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
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry, fee_pct)
        if is_zt:
            if d == last_d:
                rb = _ret(c, entry, fee_pct)
                return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), d
            continue
        if (not sold_half) and d >= 3:
            return _ret(c, entry, fee_pct), d
        if sold_half and d >= 2:
            m5v = _sf(ma5[idx], 0.0) if ma5 is not None else 0.0
            dd_pct = ((peak_px - c) / peak_px * 100.0) if peak_px > 0 else 0.0
            if (m5v > 0 and c < m5v * 0.996) or bool(bad_core[idx]) or (peak_px >= entry * 1.12 and dd_pct >= 7.5) or d == last_d:
                rb = _ret(c, entry, fee_pct)
                return (0.5 * r_a + 0.5 * rb), d
    rb = _ret(float(C[buy_bar + last_d]), entry, fee_pct)
    return ((0.5 * r_a + 0.5 * rb) if sold_half else rb), last_d


def sim_no_sl_red(entry, s, buy_bar, fee_pct=0.20):
    n = s["n"]
    O, H, C = s["O"], s["H"], s["C"]
    target_px = round(entry * 1.005, 2)
    last_d = min(MAX_HOLD_DAYS, n - 1 - buy_bar)
    for d in range(1, last_d + 1):
        idx = buy_bar + d
        o, h, c = float(O[idx]), float(H[idx]), float(C[idx])
        if o >= target_px:
            return _ret(o, entry, fee_pct), d
        if h >= target_px:
            return _ret(target_px, entry, fee_pct), d
        if d == last_d:
            return _ret(c, entry, fee_pct), d
    return _ret(float(C[buy_bar + last_d]), entry, fee_pct), last_d


def _run_all_9_exits(entry, s, buy_bar, bad_core, fee_pct=0.20):
    r1, d1 = sim_m1_sell10(entry, s, buy_bar, bad_core, fee_pct)
    r2, d2 = sim_m2_sell7(entry, s, buy_bar, bad_core, 3, 0.965, fee_pct)
    r3, d3 = sim_shallow_escape(entry, s, buy_bar, bad_core, 0.8, False, 3, fee_pct)
    r4, d4 = sim_shallow_escape(entry, s, buy_bar, bad_core, 1.2, False, 3, fee_pct)
    r5, d5 = sim_dual_a_ma5(entry, s, buy_bar, bad_core, fee_pct)
    r6, d6 = sim_shallow_escape(entry, s, buy_bar, bad_core, 1.0, True, MAX_HOLD_DAYS, fee_pct)
    r7, d7 = sim_m2_sell7(entry, s, buy_bar, bad_core, 2, 0.955, fee_pct)
    r8, d8 = sim_m2_sell7(entry, s, buy_bar, bad_core, 5, 0.955, fee_pct)
    r9, d9 = sim_no_sl_red(entry, s, buy_bar, fee_pct)
    return {
        "M1_SELL10_T3": (round(r1, 2), d1),
        "M2_SELL7_T3": (round(r2, 2), d2),
        "M3_SHALLOW_ESC_08": (round(r3, 2), d3),
        "M4_SHALLOW_ESC_12": (round(r4, 2), d4),
        "M5_DUAL_A_MA5": (round(r5, 2), d5),
        "M6_HYBRID_KING": (round(r6, 2), d6),
        "M7_T2_FAST": (round(r7, 2), d7),
        "M8_T5_EXTEND": (round(r8, 2), d8),
        "M9_NO_SL_RED": (round(r9, 2), d9),
    }


def analyze_stock_v163(q, df, idx_map, sh_bull20_map, breadth_map, scissor_map):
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
    scr_arr = s.get("scr")

    events = []
    qi_audit_events = []  # 专门收集全部 qi_res_cnt >= 2（不论灯数高低、开盘高低）用于彻底解剖「启」关键词准确度！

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

        # 从原始日K独立算出 100% 精确的形态质量因子（零外部键依赖）
        o_i, h_i, l_i = float(O[i]), float(H[i]), float(L[i])
        prev_c = float(C[i - 1]) if i > 0 else o_i
        body_pct = ((c_i - o_i) / max(prev_c, 0.01)) * 100.0
        rng_i = max(h_i - l_i, 1e-4)
        up_shd_ratio = (h_i - max(o_i, c_i)) / rng_i
        v5_avg = float(np.mean(V[max(0, i - 5):i])) if i >= 5 else float(V[i])
        vol_ratio5 = (float(V[i]) / v5_avg) if v5_avg > 0 else 1.0
        c60 = float(C[max(0, i - 60)])
        gain60 = ((c_i / c60 - 1.0) * 100.0) if c60 > 0 else 0.0
        hi20 = float(np.max(H[max(0, i - 20):i]))
        lo20 = float(np.min(L[max(0, i - 20):i]))
        box_amp20 = ((hi20 - lo20) / max(lo20, 0.01) * 100.0) if lo20 > 0 else 99.0
        scr_v = _sf(scr_arr[i], 15.0) if scr_arr is not None else 15.0

        ln = int(s["lights"][i])
        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        xi_i = int(xi_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2

        nb = i + 1
        buy_date = dates[nb]
        o1, h1, l1, c1 = float(O[nb]), float(H[nb]), float(L[nb]), float(C[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        not_one_line = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
        dip15 = round(c_i * 0.985, 2)
        filled_dip15 = bool(not_one_line and (-3.0 <= op1 <= 1.0) and (l1 <= dip15))
        filled_dip15_wide = bool(not_one_line and (-3.0 <= op1 <= 3.0) and (l1 <= dip15))

        try:
            buy_wd = datetime.date.fromisoformat(buy_date[:10]).weekday()  # 0=Mon .. 4=Fri
        except Exception:
            buy_wd = 0

        # A) 全量「启」关键词深度解剖样本（含 0~6 灯 & 宽开盘窗，用于回答“关键词判定到底准不准”）
        if qi_i >= 2 and filled_dip15_wide:
            e_px = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
            if e_px > 0:
                ex_qi = _run_all_9_exits(e_px, s, nb, bad_core, FEE_PCT)
                qi_audit_events.append({
                    "date": d_str,
                    "buy_date": buy_date,
                    "buy_wd": buy_wd,
                    "qi_cnt": qi_i,
                    "lights": ln,
                    "prev_di2": prev_di2,
                    "gain60": round(gain60, 1),
                    "box_amp20": round(box_amp20, 1),
                    "scr": round(scr_v, 1),
                    "body_pct": round(body_pct, 2),
                    "up_shd": round(up_shd_ratio, 2),
                    "vol_ratio5": round(vol_ratio5, 2),
                    "op1": round(op1, 2),
                    "is_full_green": bool((not is_scis) and ma3_r >= 45.0),
                    "m1": ex_qi["M1_SELL10_T3"][0],
                    "m2": ex_qi["M2_SELL7_T3"][0],
                    "m6": ex_qi["M6_HYBRID_KING"][0],
                })

        # B) 主战池事件（严格按买法2实盘撮合：-3.0%~+1.0% 黄金开盘窗 + 踩 -1.5% + 0.25% 滑点）
        pools = []
        is_low_qi = (qi_i >= 2 and ln <= 4)
        is_di_qi = (qi_i >= 2 and prev_di2)
        is_low_qi_pure = (is_low_qi and gain60 <= 20.0 and body_pct >= 2.8 and up_shd_ratio <= 0.22 and (1.1 <= vol_ratio5 <= 3.2))
        if is_low_qi:
            pools.append("LOW_QI")
        if is_di_qi:
            pools.append("DI_TO_QI")
        if is_low_qi_pure:
            pools.append("LOW_QI_PURE")
        if tu_i >= 2:
            pools.append("TU_RES")
        if xi_i >= 2:
            pools.append("XI_RES")
        r_bb = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_bb.get("passed"):
            pools.append("BOX_BREAK")
        if not pools or (not filled_dip15):
            continue

        entry = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
        if entry <= 0:
            continue
        exits = _run_all_9_exits(entry, s, nb, bad_core, FEE_PCT)
        # 构造排序优先级分（仅用 T0 当天已知信息，绝无未来函数！）
        rank_prio = (
            (40 if is_low_qi else (32 if is_di_qi else (20 if "BOX_BREAK" in pools else 12)))
            + (8 if is_low_qi_pure else 0)
            + (6 if qi_i >= 3 else 0)
            + (5 if gain60 <= 15.0 else (-4 if gain60 > 35.0 else 0))
            + (4 if up_shd_ratio <= 0.20 else -3)
        )
        events.append({
            "sig_date": d_str,
            "buy_date": buy_date,
            "buy_wd": buy_wd,
            "code": q["code"],
            "pools": pools,
            "is_dual_core": bool(is_low_qi or is_di_qi),
            "is_low_qi": is_low_qi,
            "is_di_qi": is_di_qi,
            "is_low_qi_pure": is_low_qi_pure,
            "is_full_green": bool((not is_scis) and ma3_r >= 45.0),
            "rank_prio": rank_prio,
            "exits": exits,
        })
    return events, qi_audit_events


def simulate_100k_portfolio(events, all_trade_dates, name, filter_fn, exit_key, pos_fn, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True, friday_half=True):
    """
    真实 10 万元实盘账户逐日撮合模拟器（彻底消除无限本金幻觉与并发撞车）：
    - 按买日（buy_date）逐日顺序推进；
    - 先结算今日到期平仓的持仓，释放本金+盈亏回到现金池；
    - 再按 rank_prio 从高到低挑选今日新买标的（最多买 max_daily_buy 只、总持仓不超过 max_pos_cnt 只、同票不重复买）；
    - 支持 S级(35%)/A级(20%) 分级仓位、周五仓位减半、以及连亏3笔自动减半仓熔断！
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
    open_positions = []  # list of dict(code, exit_idx, alloc, ret_pct)
    closed_rets = []
    consec_losses = 0
    equity_curve = []
    peak_eq = INIT_CAPITAL
    max_dd = 0.0
    active_days = 0
    monthly_pnl = {}

    for d_idx, d_str in enumerate(all_trade_dates):
        # 1) 结算今日到期平仓
        still_open = []
        for pos in open_positions:
            if d_idx >= pos["exit_idx"]:
                pnl_val = pos["alloc"] * (pos["ret_pct"] / 100.0)
                cash += pos["alloc"] + pnl_val
                closed_rets.append(pos["ret_pct"])
                ym = d_str[:7]
                monthly_pnl[ym] = round(monthly_pnl.get(ym, 0.0) + pnl_val, 1)
                if pos["ret_pct"] <= 0:
                    consec_losses += 1
                else:
                    consec_losses = 0
            else:
                still_open.append(pos)
        open_positions = still_open

        # 2) 今日新开仓
        cands = by_buy_date.get(d_str) or []
        bought_today = 0
        held_codes = {p["code"] for p in open_positions}
        total_eq_now = cash + sum(p["alloc"] for p in open_positions)
        for e in cands:
            if len(open_positions) >= max_pos_cnt or bought_today >= max_daily_buy:
                break
            if e["code"] in held_codes:
                continue
            w = pos_fn(e)
            if friday_half and e.get("buy_wd") == 4:
                w *= 0.5
            if loss_streak_cut and consec_losses >= 3:
                w *= 0.5
            alloc = min(cash, total_eq_now * w)
            if alloc < 3000.0:
                continue
            ret_pct, hold_d = e["exits"][exit_key]
            cash -= alloc
            open_positions.append({
                "code": e["code"],
                "exit_idx": min(d_idx + max(1, int(hold_d)), len(all_trade_dates) - 1),
                "alloc": alloc,
                "ret_pct": float(ret_pct),
            })
            held_codes.add(e["code"])
            bought_today += 1

        if open_positions:
            active_days += 1
        eq = cash + sum(p["alloc"] for p in open_positions)
        if eq > peak_eq:
            peak_eq = eq
        dd = (peak_eq - eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        equity_curve.append((d_str, round(eq, 1)))

    # 期末强平残留持仓
    for pos in open_positions:
        pnl_val = pos["alloc"] * (pos["ret_pct"] / 100.0)
        cash += pos["alloc"] + pnl_val
        closed_rets.append(pos["ret_pct"])

    final_eq = round(cash, 1)
    total_ret = round((final_eq / INIT_CAPITAL - 1.0) * 100.0, 2)
    years = max(len(all_trade_dates) / 242.0, 0.25)
    cagr = round(((final_eq / INIT_CAPITAL) ** (1.0 / years) - 1.0) * 100.0, 2) if final_eq > 0 else -100.0
    m = _calc_metrics(closed_rets)
    # 采样约 90 个点给折线图
    step = max(1, len(equity_curve) // 90)
    sampled_curve = equity_curve[::step]
    if equity_curve and sampled_curve[-1][0] != equity_curve[-1][0]:
        sampled_curve.append(equity_curve[-1])

    pos_months = sum(1 for v in monthly_pnl.values() if v > 0)
    tot_months = len(monthly_pnl)
    return {
        "name": name,
        "final_eq": final_eq,
        "profit_rmb": round(final_eq - INIT_CAPITAL, 1),
        "total_ret": total_ret,
        "cagr": cagr,
        "max_dd": round(max_dd, 2),
        "trades": m["cnt"],
        "win": m["win"],
        "avg": m["avg"],
        "pf": m["pf"],
        "max_cl": m["max_cl"],
        "util_pct": round(active_days / max(len(all_trade_dates), 1) * 100.0, 1),
        "win_months": f"{pos_months}/{tot_months}",
        "curve": sampled_curve,
    }


def build_keyword_ablation(qi_audit_events):
    """模块一：彻底解剖「启」关键词 6 大维度，精准定位哪些条件是真金、哪些是杂音！"""
    def _group(rows, label):
        return {
            "label": label,
            "cnt": len(rows),
            "m1_win": _calc_metrics([r["m1"] for r in rows])["win"],
            "m1_avg": _calc_metrics([r["m1"] for r in rows])["avg"],
            "m2_win": _calc_metrics([r["m2"] for r in rows])["win"],
            "m2_avg": _calc_metrics([r["m2"] for r in rows])["avg"],
            "m6_win": _calc_metrics([r["m6"] for r in rows])["win"],
            "m6_avg": _calc_metrics([r["m6"] for r in rows])["avg"],
            "m6_pf": _calc_metrics([r["m6"] for r in rows])["pf"],
        }

    # 限定黄金开盘窗 (-3%~+1%) 做形态因子对比，避免高开干扰；维度5单独看全部开盘窗
    gold_open = [r for r in qi_audit_events if -3.0 <= r["op1"] <= 1.0]
    low_lights = [r for r in gold_open if r["lights"] <= 4]

    sections = [
        ("1. 灯数分层（验证为何「低灯启」碾压高灯启）", [
            _group([r for r in gold_open if r["lights"] <= 2], "0~2灯 + 启（极低位冰点拐头）"),
            _group([r for r in gold_open if 3 <= r["lights"] <= 4], "3~4灯 + 启（低位刚转强）"),
            _group([r for r in gold_open if r["lights"] >= 5], "5~6灯 + 启（高位多灯已显强）"),
        ]),
        ("2. 共振图数 & 底→启接力", [
            _group([r for r in gold_open if r["qi_cnt"] == 2], "2图[启]共振（全灯）"),
            _group([r for r in gold_open if r["qi_cnt"] >= 3], "3图[启]共振（全灯）"),
            _group([r for r in gold_open if r["prev_di2"]], "前1~5日有[底] + [启]接力"),
            _group([r for r in low_lights if r["prev_di2"]], "👑 低灯(≤4灯) + 底→启双重合体"),
        ]),
        ("3. 位置与筹码（仅在低灯启/底→启核心池内检验）", [
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["gain60"] <= 15.0], "低位起涨（60日涨幅 ≤ 15%）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and 15.0 < r["gain60"] <= 35.0], "中位波段（60日涨幅 15%~35%）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["gain60"] > 35.0], "高位接力（60日涨幅 > 35%）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["box_amp20"] <= 16.0], "横盘压紧（20日箱幅 ≤ 16%）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["box_amp20"] > 16.0], "宽幅震荡（20日箱幅 > 16%）"),
        ]),
        ("4. K线实体与量能质量（剔除假启动核心抓手）", [
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["up_shd"] <= 0.22 and r["body_pct"] >= 2.8], "光头实体中阳（上影≤22%且实体≥2.8%）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and (r["up_shd"] > 0.22 or r["body_pct"] < 2.8)], "长上影或小碎阳（上影>22%或实体<2.8%）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and 1.1 <= r["vol_ratio5"] <= 3.0], "温和放量启动（量比 1.1x~3.0x）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["vol_ratio5"] < 1.1], "缩量虚启动（量比 < 1.1x）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["vol_ratio5"] > 3.0], "爆天量启动（量比 > 3.0x）"),
        ]),
        ("5. 次日开盘窗精确切片（验证买点纪律）", [
            _group([r for r in qi_audit_events if (r["lights"] <= 4 or r["prev_di2"]) and -3.0 <= r["op1"] < -1.5], "次日直接低开 -3.0%~-1.5%（打折买）"),
            _group([r for r in qi_audit_events if (r["lights"] <= 4 or r["prev_di2"]) and -1.5 <= r["op1"] <= 0.0], "次日微低开 -1.5%~0.0%（回踩买）"),
            _group([r for r in qi_audit_events if (r["lights"] <= 4 or r["prev_di2"]) and 0.0 < r["op1"] <= 1.0], "次日平微红 +0.0%~+1.0%（砸绿买）"),
            _group([r for r in qi_audit_events if (r["lights"] <= 4 or r["prev_di2"]) and 1.0 < r["op1"] <= 3.0], "次日高开 +1.0%~+3.0%（砸绿接盘）"),
        ]),
        ("6. 天气过滤 & 周五效应验真", [
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["is_full_green"]], "满血绿灯日（3日广度≥45%且无剪刀差）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and (not r["is_full_green"])], "黄灯/剪刀差日（次优天气）"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["buy_wd"] < 4], "周一 ~ 周四买入"),
            _group([r for r in gold_open if (r["lights"] <= 4 or r["prev_di2"]) and r["buy_wd"] == 4], "周五买入（扛周末风险）"),
        ]),
    ]
    return sections


def build_halfyear_audit(events):
    """模块四：4 个半年分期打假，验证策略是否跨周期稳定盈利"""
    def _period_key(d_str):
        y = d_str[:4]
        mo = int(d_str[5:7])
        return f"{y}-{'H1' if mo <= 6 else 'H2'}"

    periods = sorted({_period_key(e["sig_date"]) for e in events})
    out = []
    for pk in periods:
        sub_dc = [e for e in events if e["is_dual_core"] and _period_key(e["sig_date"]) == pk]
        sub_lq = [e for e in events if e["is_low_qi"] and _period_key(e["sig_date"]) == pk]
        sub_dq = [e for e in events if e["is_di_qi"] and _period_key(e["sig_date"]) == pk]
        out.append({
            "period": pk,
            "dc_m1": _calc_metrics([e["exits"]["M1_SELL10_T3"][0] for e in sub_dc]),
            "dc_m6": _calc_metrics([e["exits"]["M6_HYBRID_KING"][0] for e in sub_dc]),
            "lq_m1": _calc_metrics([e["exits"]["M1_SELL10_T3"][0] for e in sub_lq]),
            "lq_m6": _calc_metrics([e["exits"]["M6_HYBRID_KING"][0] for e in sub_lq]),
            "dq_m6": _calc_metrics([e["exits"]["M6_HYBRID_KING"][0] for e in sub_dq]),
        })
    return out


def build_lab_report(events, qi_audit_events, all_trade_dates, stock_cnt, elapsed_s):
    pools_data = {}
    for pk in POOL_ORDER:
        if pk == "DUAL_CORE":
            sub = [e for e in events if e["is_dual_core"]]
        elif pk == "LOW_QI":
            sub = [e for e in events if e["is_low_qi"]]
        elif pk == "DI_TO_QI":
            sub = [e for e in events if e["is_di_qi"]]
        elif pk == "LOW_QI_PURE":
            sub = [e for e in events if e["is_low_qi_pure"]]
        else:
            sub = events
        pools_data[pk] = {
            "name": POOL_CN[pk],
            "cnt": len(sub),
            "exits": {ek: _calc_metrics([e["exits"][ek][0] for e in sub]) for ek in EXIT_ORDER},
        }

    # 5 组 10 万元真实账户模拟对比
    portfolios = [
        simulate_100k_portfolio(
            events, all_trade_dates, "P1·旧版5模型均分25% + 卖10(对照)",
            filter_fn=lambda e: True, exit_key="M1_SELL10_T3",
            pos_fn=lambda e: 0.25, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=False, friday_half=False,
        ),
        simulate_100k_portfolio(
            events, all_trade_dates, "P2·V16.3双核(S35%/A20%) + 卖10",
            filter_fn=lambda e: e["is_dual_core"], exit_key="M1_SELL10_T3",
            pos_fn=lambda e: 0.35 if e["is_low_qi"] else 0.20, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True, friday_half=True,
        ),
        simulate_100k_portfolio(
            events, all_trade_dates, "P3·V16.3双核(S35%/A20%) + 浅套翻红逃生(M3)",
            filter_fn=lambda e: e["is_dual_core"], exit_key="M3_SHALLOW_ESC_08",
            pos_fn=lambda e: 0.35 if e["is_low_qi"] else 0.20, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True, friday_half=True,
        ),
        simulate_100k_portfolio(
            events, all_trade_dates, "P4·V16.3双核(S35%/A20%) + 缝合王牌(M6)",
            filter_fn=lambda e: e["is_dual_core"], exit_key="M6_HYBRID_KING",
            pos_fn=lambda e: 0.35 if e["is_low_qi"] else 0.20, max_pos_cnt=4, max_daily_buy=2, loss_streak_cut=True, friday_half=True,
        ),
        simulate_100k_portfolio(
            events, all_trade_dates, "P5·仅S级低灯启(单笔40%) + 缝合王牌(M6)",
            filter_fn=lambda e: e["is_low_qi"], exit_key="M6_HYBRID_KING",
            pos_fn=lambda e: 0.40, max_pos_cnt=3, max_daily_buy=2, loss_streak_cut=True, friday_half=True,
        ),
    ]

    return {
        "meta": {
            "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M"),
            "stock_cnt": stock_cnt,
            "total_events": len(events),
            "dual_core_events": sum(1 for e in events if e["is_dual_core"]),
            "qi_audit_cnt": len(qi_audit_events),
            "date_min": all_trade_dates[0] if all_trade_dates else "",
            "date_max": all_trade_dates[-1] if all_trade_dates else "",
            "fee_pct": FEE_PCT,
            "slip_pct": SLIP_PCT,
            "elapsed_s": round(elapsed_s, 1),
        },
        "pool_order": POOL_ORDER,
        "exit_order": EXIT_ORDER,
        "exit_cn": EXIT_CN,
        "pools": pools_data,
        "ablation": build_keyword_ablation(qi_audit_events),
        "portfolios": portfolios,
        "halfyear": build_halfyear_audit(events),
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V16.3 终极打磨实验室 · 关键词解剖 × 9大卖法 × 10万实盘账户模拟</title>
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
    .chart-box { width: 100%; height: 290px; margin-bottom: 10px; }
    .sec-hd { font-size: 12.2px; font-weight: 800; color: #38bdf8; margin: 10px 0 5px 0; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 240px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.2px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🧪 V16.3 终极打磨实验室 · 关键词解剖 × 浅套翻红逃生 × 10万实盘模拟</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>

    <div class="card">
      <h2>💰 模块一：10 万元真实实盘账户模拟器（防资金撞车 + 分级仓位 + 周五减半 + 连亏熔断）</h2>
      <div id="eqChart" class="chart-box"></div>
      <div class="tbl-box">
        <table>
          <thead><tr><th class="left">10万元实盘方案</th><th>期末资产</th><th>净赚(元)</th><th>总收益%</th><th>年化%</th><th>最大回撤%</th><th>成交笔数</th><th>实盘胜率</th><th>盈亏比</th><th>盈利月</th><th>资金利用率</th></tr></thead>
          <tbody id="portTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>⚔️ 模块二：9 大卖出策略同台 PK（含「浅套翻红逃生」&amp;「V16.3缝合王牌」）</h2>
      <div class="tabs" id="poolTabs"></div>
      <div class="tbl-box">
        <table>
          <thead><tr><th class="left">卖出策略</th><th>样本数</th><th>胜率%</th><th>单笔均益%</th><th>中位%</th><th>盈亏比</th><th>赚≥10%</th><th>最惨单笔</th><th>最大连亏</th></tr></thead>
          <tbody id="exitTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>🔬 模块三：关键词「启」到底准不准？6 大维度因子解剖（找出真金与漏水口）</h2>
      <div id="ablationWrap"></div>
    </div>

    <div class="card">
      <h2>📆 模块四：4 个半年度时间分段打假（确认跨周期稳健、非单一牛市刷分）</h2>
      <div class="tbl-box">
        <table>
          <thead><tr><th>半年度周期</th><th>双核·卖10(笔/胜/均)</th><th>双核·缝合M6(笔/胜/均)</th><th>👑低灯启·卖10</th><th>👑低灯启·缝合M6</th><th>🔥底→启·缝合M6</th></tr></thead>
          <tbody id="hyTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用完整打磨数据摘要（底部双保险 · 点按钮或长按全选）</h2>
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
let CUR_POOL = "DUAL_CORE";
let EQ_CHART = null;

function fp(v) {
  const n = Number(v || 0);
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
      <td class="left"><b>${RPT.exit_cn[ek]}</b></td>
      <td>${m.cnt}</td><td><b class="gold">${m.win}%</b></td><td>${fp(m.avg)}</td>
      <td>${fp(m.med)}</td><td>${m.pf}</td><td>${m.big10}%</td><td>${fp(m.worst)}</td><td>${m.max_cl}</td>
    </tr>`;
  }).join("");
}

function renderAll() {
  const m = RPT.meta || {};
  document.getElementById("metaLine").textContent =
    `生成：${m.generated_at} ｜ 样本：${m.stock_cnt}只主板非亏股 (${m.date_min}~${m.date_max}) ｜ 双核成交:${m.dual_core_events}笔 / 启解剖:${m.qi_audit_cnt}笔 ｜ 扣费${m.fee_pct}%+滑点${m.slip_pct}% ｜ 耗时${m.elapsed_s}s`;

  const ports = RPT.portfolios || [];
  document.getElementById("portTbody").innerHTML = ports.map(p => `<tr>
    <td class="left"><b>${p.name}</b></td>
    <td><b>¥${Number(p.final_eq).toLocaleString()}</b></td>
    <td class="${p.profit_rmb >= 0 ? 'up' : 'down'}">${p.profit_rmb >= 0 ? '+' : ''}${Number(p.profit_rmb).toLocaleString()}</td>
    <td>${fp(p.total_ret)}</td><td><b class="gold">${p.cagr >= 0 ? '+' : ''}${p.cagr}%</b></td>
    <td class="down">-${p.max_dd}%</td><td>${p.trades}</td><td><b>${p.win}%</b></td><td>${p.pf}</td><td>${p.win_months}</td><td>${p.util_pct}%</td>
  </tr>`).join("");

  if (typeof echarts !== "undefined" && ports.length) {
    if (EQ_CHART) EQ_CHART.dispose();
    EQ_CHART = echarts.init(document.getElementById("eqChart"));
    const dates = ports[0].curve.map(x => x[0]);
    const colors = ["#94a3b8", "#facc15", "#38bdf8", "#4ade80", "#f43f5e"];
    EQ_CHART.setOption({
      backgroundColor: "#0b0e14",
      tooltip: { trigger: "axis" },
      legend: { data: ports.map(p => p.name), textStyle: { color: "#cbd5e1", fontSize: 10.5 }, type: "scroll" },
      grid: { left: 56, right: 16, top: 34, bottom: 24 },
      xAxis: { type: "category", data: dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
      yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8", formatter: v => (v/10000).toFixed(1) + "万" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: ports.map((p, idx) => ({
        name: p.name, type: "line", showSymbol: false, smooth: false,
        lineStyle: { width: idx === 3 || idx === 4 ? 2.4 : 1.6, color: colors[idx % colors.length] },
        data: p.curve.map(x => x[1]),
      })),
    });
  }

  renderExits();

  document.getElementById("ablationWrap").innerHTML = (RPT.ablation || []).map(([title, rows]) => `
    <div class="sec-hd">${title}</div>
    <div class="tbl-box"><table>
      <thead><tr><th class="left">切片条件</th><th>样本笔数</th><th>卖10胜率</th><th>卖10均益</th><th>卖7胜率</th><th>卖7均益</th><th>缝合M6胜率</th><th>缝合M6均益</th><th>M6盈亏比</th></tr></thead>
      <tbody>${rows.map(r => `<tr>
        <td class="left"><b>${r.label}</b></td><td>${r.cnt}</td>
        <td>${r.m1_win}%</td><td>${fp(r.m1_avg)}</td>
        <td>${r.m2_win}%</td><td>${fp(r.m2_avg)}</td>
        <td><b class="gold">${r.m6_win}%</b></td><td>${fp(r.m6_avg)}</td><td>${r.m6_pf}</td>
      </tr>`).join("")}</tbody>
    </table></div>
  `).join("");

  const fmtCell = (x) => x && x.cnt ? `${x.cnt}笔 / <b>${x.win}%</b> / ${fp(x.avg)}` : "-";
  document.getElementById("hyTbody").innerHTML = (RPT.halfyear || []).map(h => `<tr>
    <td><b>${h.period}</b></td>
    <td>${fmtCell(h.dc_m1)}</td><td>${fmtCell(h.dc_m6)}</td>
    <td>${fmtCell(h.lq_m1)}</td><td>${fmtCell(h.lq_m6)}</td><td>${fmtCell(h.dq_m6)}</td>
  </tr>`).join("");

  document.getElementById("aiDigestBox").value = buildAiDigestText();
}

function buildAiDigestText() {
  const m = RPT.meta || {};
  const L = [];
  L.push(`# V16.3 终极打磨实验室数据摘要`);
  L.push(`样本:${m.stock_cnt}只主板非亏股 | 区间:${m.date_min}~${m.date_max} | 5池成交:${m.total_events}笔 | 双核:${m.dual_core_events}笔 | 启解剖:${m.qi_audit_cnt}笔 | 扣费:${m.fee_pct}%+滑点:${m.slip_pct}%`);
  L.push(`\n## 1. 10万元真实实盘账户模拟`);
  (RPT.portfolios || []).forEach(p => {
    L.push(`- ${p.name}: 期末¥${p.final_eq}(赚${p.profit_rmb >= 0 ? '+' : ''}${p.profit_rmb}) | 总收益${p.total_ret}% | 年化${p.cagr}% | 最大回撤-${p.max_dd}% | ${p.trades}笔 | 胜率${p.win}% | 均益${p.avg}% | 盈亏比${p.pf} | 盈利月${p.win_months} | 利用率${p.util_pct}%`);
  });
  L.push(`\n## 2. 9大卖出策略PK`);
  (RPT.pool_order || []).forEach(pk => {
    const p = RPT.pools[pk];
    L.push(`### ${p.name}(${p.cnt}笔)`);
    (RPT.exit_order || []).forEach(ek => {
      const s = p.exits[ek];
      L.push(`- ${ek}: 胜${s.win}% | 均${s.avg >= 0 ? '+' : ''}${s.avg}% | 盈亏比${s.pf} | 赚≥10%:${s.big10}% | 最惨${s.worst}% | 连亏${s.max_cl}`);
    });
  });
  L.push(`\n## 3. 关键词「启」6大维度因子解剖`);
  (RPT.ablation || []).forEach(([title, rows]) => {
    L.push(`### ${title}`);
    rows.forEach(r => L.push(`- ${r.label} (${r.cnt}笔): 卖10=${r.m1_win}%/${r.m1_avg}% | 卖7=${r.m2_win}%/${r.m2_avg}% | 缝合M6=${r.m6_win}%/${r.m6_avg}%(PF=${r.m6_pf})`));
  });
  L.push(`\n## 4. 4个半年度时间分段打假`);
  (RPT.halfyear || []).forEach(h => {
    L.push(`- ${h.period}: 双核M1(${h.dc_m1.cnt}笔/${h.dc_m1.win}%/${h.dc_m1.avg}%) | 双核M6(${h.dc_m6.cnt}笔/${h.dc_m6.win}%/${h.dc_m6.avg}%) | 低灯启M1(${h.lq_m1.cnt}笔/${h.lq_m1.win}%/${h.lq_m1.avg}%) | 低灯启M6(${h.lq_m6.cnt}笔/${h.lq_m6.win}%/${h.lq_m6.avg}%) | 底→启M6(${h.dq_m6.cnt}笔/${h.dq_m6.win}%/${h.dq_m6.avg}%)`);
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
    toast.textContent = ok ? `✅ 已复制完整 V16.3 实验室数据（${txt.length}字），直接粘贴发给 AI 即可！` : "⚠️ 浏览器拦截自动复制，已为你全选底部文本框，长按复制即可。";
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
    print(f"🧪 启动 V16.3 终极打磨实验室（{BT_MAX_STOCKS}只主板非亏股 × {BT_DAYS}日）...", flush=True)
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

    all_events, all_qi_audit = [], []
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_v163, q, df, idx_map, sh_bull20_map, breadth_map, scissor_map) for q, df in loaded_pairs]
        for fut in as_completed(futs):
            evs, qevs = fut.result()
            if evs:
                all_events.extend(evs)
            if qevs:
                all_qi_audit.extend(qevs)

    sim_dates = idx_dates[min(65, len(idx_dates) - 1):]
    report = build_lab_report(all_events, all_qi_audit, sim_dates, len(loaded_pairs), time.time() - t0)

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\n✅ V16.3 实验室报告已生成：{HTML_OUT}（双核 {report['meta']['dual_core_events']} 笔 / 启解剖 {report['meta']['qi_audit_cnt']} 笔）", flush=True)
    for p in report["portfolios"]:
        print(f"  💰 {p['name']} -> 期末¥{p['final_eq']} | 年化 {p['cagr']:+.2f}% | 回撤 -{p['max_dd']}% | 胜率 {p['win']}% ({p['trades']}笔)", flush=True)


if __name__ == "__main__":
    main()