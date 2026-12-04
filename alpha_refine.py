import datetime
import gzip
import html
import json
import math
import os
import pickle
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

import alpha_factory as af
import core_v98 as v98

# ==================== Alpha Factory V2.0 第2批 · 6年全牛熊极致安全消融 + 牛熊线横评 + 物理分仓 ====================
# 设计目标（直接覆盖根目录 alpha_refine.py，0秒复用第1批 6年全主板缓存，约 2~3 分钟跑完）：
# 1. 锁定 6年海选四大主角：
#    - F12_BIG_INST  (中大盘机构趋势：6年891笔绝对王者，牛熊双正，盲测+2.11%)
#    - F01_BOTTOM_VCP(底部蓄势VCP起爆：验证6年周期叠加筹码真空后能否重现神级低回撤)
#    - F05_ZT1_LOCK  (低位锁筹真龙首板：6年9/12正常青现金牛，牛熊双正)
#    - F07_ICE_REV   (大盘企稳+冰点右侧突破狙击：6年52笔73.1%胜率/+2.59%惊艳奇兵，专测5档高原辨真伪！)
# 2. 三档牛熊线正面横评：MA20(G1) vs MA60季线 vs MA120半年线 vs MA250年线(牛熊分界)
# 3. L0~L7 八档极致安全防线逐层消融（排雷盾 / 防追高 / 极纯筹码<15%压顶 / 形态提纯 / 周线共振）+ 早保本窄损卖法对比
# 4. 真·物理分仓隔离 6年(2021~2026)逐年组合大决战（含连亏3笔半仓 + 回撤-8%双护盾 + 0.45%双倍滑点压测，专攻2026防回撤！）

DAYS = int(os.environ.get("ALPHA_DAYS", "1560"))
CACHE_DIR = os.path.expanduser(os.environ.get("ALPHA_CACHE_DIR", "~/.alpha_factory_cache"))
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25

CORE_TARGETS = [
    {"strat": "F12_BIG_INST",   "name": "F12·中大盘机构趋势", "base_gate": "B1_MA60", "entry_base": "M4_BREAK", "entry_safe": "M4_BREAK_SAFE", "exit_base": "X3_T20_MA10"},
    {"strat": "F01_BOTTOM_VCP", "name": "F01·底部VCP起爆",   "base_gate": "B1_MA60", "entry_base": "M4_BREAK", "entry_safe": "M4_BREAK_SAFE", "exit_base": "X3_T20_MA10"},
    {"strat": "F05_ZT1_LOCK",   "name": "F05·锁筹真龙首板",   "base_gate": "B1_MA60", "entry_base": "M2_DIP15", "entry_safe": "M2_DIP15_SAFE", "exit_base": "X1_T5_SELL7"},
    {"strat": "F07_ICE_REV",    "name": "F07·企稳冰点狙击",   "base_gate": "B0_MA20", "entry_base": "M4_BREAK", "entry_safe": "M4_BREAK_SAFE", "exit_base": "X5_T3_FAST"},
]

BULL_BEAR_GATES = [
    ("B0_MA20",     "仅20日线(无牛熊线刹车)"),
    ("B1_MA60",     "MA60季线牛熊刹车(SH≥MA60&20线不急跌)"),
    ("B2_MA120",    "MA120半年线牛熊刹车(SH≥MA120)"),
    ("B3_MA250",    "MA250年线牛熊总闸(SH≥MA250)"),
    ("B4_M60_M250", "双保险牛熊闸(SH≥MA60且≥MA250)"),
]

SAFETY_LAYERS = [
    ("L0_RAW",         "L0 裸形态(无筹码/无排雷·基线对照)"),
    ("L1_CHIP_BASE",   "L1 +基础筹码真空(获利70~96.5%+压顶<35%)"),
    ("L2_NO_MINE",     "L2 +排雷盾(≥4元+≥3000万+20日0跌停+10日0避雷针)"),
    ("L3_ANTI_CHASE",  "L3 +防追高垫(个股站MA60+BIAS5≤5.5%+前3日不过热+拒高开窗)"),
    ("L4_CHIP_ULTRA",  "L4 +极纯筹码(获利75~96.5%+压顶<15%+吸筹UDV≥1.20)"),
    ("L5_FORM_PURE",   "L5 +形态提纯(F05:0炸板+量比1.3~3.5x | F12:缩量≤0.88x)"),
    ("L6_SAFE_GOLD",   "L6 黄金安全组合(排雷L2 + 防追高L3 + 极纯筹码L4)"),
    ("L7_SAFE_MAX",    "L7 极限满防组合(L2 + L3 + L4 + L5 + 周线多头共振)"),
]

F07_PLATEAU_SCALES = [
    ("S_M20", -0.20, "收紧-20%(更严)"),
    ("S_M10", -0.10, "收紧-10%"),
    ("S_000",  0.00, "基准(RSI≤24/BIAS≤-10.5)"),
    ("S_P10", +0.10, "放宽+10%"),
    ("S_P20", +0.20, "放宽+20%(扩样本)"),
]


def _worker_6y_safety_extract(args):
    """多核向量化提取：6年全周期一次性为 F12/F01/F05/F07 打齐全部安全标签 + F07 5档高原信号"""
    code, float_mv, capital, rows = args
    n = len(rows)
    if n < 260:
        return None
    dates = [r[0] for r in rows]
    O = np.array([r[1] for r in rows], dtype=np.float64)
    H = np.array([r[2] for r in rows], dtype=np.float64)
    L = np.array([r[3] for r in rows], dtype=np.float64)
    C = np.array([r[4] for r in rows], dtype=np.float64)
    V = np.array([r[5] for r in rows], dtype=np.float64)

    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    pct = (C - prev_C) / np.where(prev_C > 0, prev_C, np.nan) * 100.0

    zt_px = np.round(prev_C * 1.10 + 1e-8, 2)
    dt_px = np.round(prev_C * 0.90 + 1e-8, 2)
    zt = (C >= zt_px - 0.005) & (pct >= 9.5)
    dt = (C <= dt_px + 0.005) & (pct <= -9.5)
    touch_fail = (H >= zt_px - 0.005) & (~zt)
    is_flat = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    one_word_zt = zt & is_flat
    one_word_dt = dt & is_flat

    ma5 = af._rolling_mean(C, 5)
    ma10 = af._rolling_mean(C, 10)
    ma20 = af._rolling_mean(C, 20)
    ma60 = af._rolling_mean(C, 60)
    ma20_prev5 = np.roll(ma20, 5); ma20_prev5[:5] = np.nan

    c_lag20 = np.roll(C, 20); c_lag20[:20] = np.nan
    c_lag60 = np.roll(C, 60); c_lag60[:60] = np.nan
    ret60 = (C - c_lag60) / np.where(c_lag60 > 0, c_lag60, np.nan) * 100.0

    bias5 = (C - ma5) / np.where(ma5 > 0, ma5, np.nan) * 100.0
    bias20 = (C - ma20) / np.where(ma20 > 0, ma20, np.nan) * 100.0
    c_l1 = np.roll(C, 1); c_l1[0] = np.nan
    c_l4 = np.roll(C, 4); c_l4[:4] = np.nan
    pre3_ret = (c_l1 - c_l4) / np.where(c_l4 > 0, c_l4, np.nan) * 100.0

    diff_c = np.diff(C, prepend=C[0])
    avg_g6 = af._ema(np.maximum(diff_c, 0.0), 6)
    avg_l6 = af._ema(np.maximum(-diff_c, 0.0), 6)
    rsi6 = 100.0 - 100.0 / (1.0 + avg_g6 / np.maximum(avg_l6, 1e-8))

    hl_rng = np.maximum(H - L, 1e-6)
    close_hard = (C - L) / hl_rng
    upper_shd = (H - np.maximum(O, C)) / hl_rng
    ma5_v = af._rolling_mean(V, 5)
    vr5 = V / np.maximum(ma5_v, 1e-6)

    dt_cnt20 = af._rolling_sum(dt.astype(np.float64), 20)
    bomb_cnt20 = af._rolling_sum(touch_fail.astype(np.float64), 20)
    needle_cnt10 = af._rolling_sum(((upper_shd >= 0.45) & (vr5 >= 2.0)).astype(np.float64), 10)

    up_v = np.where(C >= prev_C, V, 0.0)
    dn_v = np.where(C < prev_C, V, 0.0)
    up_c10 = af._rolling_sum((C >= prev_C).astype(np.float64), 10)
    dn_c10 = af._rolling_sum((C < prev_C).astype(np.float64), 10)
    up_dn_vr10 = (af._rolling_sum(up_v, 10) / np.maximum(up_c10, 1.0)) / np.maximum(af._rolling_sum(dn_v, 10) / np.maximum(dn_c10, 1.0), 1e-6)

    er20 = np.abs(C - c_lag20) / np.maximum(af._rolling_sum(np.abs(diff_c), 20), 1e-6)
    hhv20 = af._rolling_max(H, 20)
    llv20 = af._rolling_min(L, 20)
    amp20 = (hhv20 - llv20) / np.maximum(llv20, 1e-6) * 100.0
    hhv120 = af._rolling_max(H, 120)
    llv120 = af._rolling_min(L, 120)
    pos120 = (C - llv120) / np.maximum(hhv120 - llv120, 1e-6)

    est_amt_wan = C * V * 100.0 / 10000.0
    last_c = float(C[-1]) if C[-1] > 0 else 10.0
    if float_mv > 0.5:
        float_lots = (float(float_mv) * 1e6) / last_c
        turn_est = (V / max(float_lots, 1.0)) * 100.0
    elif capital > 0:
        turn_est = (V / max(float(capital), 1.0)) * 100.0
    else:
        turn_est = np.full(n, 5.0, dtype=np.float64)
    turn_est = np.clip(turn_est, 0.0, 80.0)

    w_bull, _ = af._compute_weekly_causal(dates, C)

    # 仅在候选触发日按需计算近60日筹码获利盘与上方压顶（加速 5x，避免非信号日白算）
    typ_p = (H + L + 2.0 * C) / 4.0

    def _calc_chip(idx_bar):
        w_v = V[idx_bar - 59:idx_bar + 1]
        tot_v = float(np.sum(w_v))
        if tot_v <= 0:
            return 50.0, 50.0
        c_now = float(C[idx_bar])
        p_win = typ_p[idx_bar - 59:idx_bar + 1]
        wc = float(np.sum(w_v[p_win <= c_now * 1.005])) / tot_v * 100.0
        ov = float(np.sum(w_v[(p_win > c_now * 1.02) & (p_win <= c_now * 1.12)])) / tot_v * 100.0
        return wc, ov

    events = []
    f07_plateau_evs = []

    for i in range(130, n - 1):
        c_i = float(C[i])
        if c_i < 2.2 or np.isnan(pct[i]) or np.isnan(ma60[i]) or est_amt_wan[i] < 1500.0:
            continue

        m5, m10, m20, m60_v = float(ma5[i]), float(ma10[i]), float(ma20[i]), float(ma60[i])
        pct_i = float(pct[i])
        vr5_i = float(vr5[i]) if not np.isnan(vr5[i]) else 1.0
        ch_i = float(close_hard[i])
        udv_i = float(up_dn_vr10[i]) if not np.isnan(up_dn_vr10[i]) else 1.0
        er_i = float(er20[i]) if not np.isnan(er20[i]) else 0.0
        amp_i = float(amp20[i]) if not np.isnan(amp20[i]) else 30.0
        prev_amp = float(amp20[i - 1]) if not np.isnan(amp20[i - 1]) else 30.0
        r60_i = float(ret60[i]) if not np.isnan(ret60[i]) else 0.0
        p120_i = float(pos120[i]) if not np.isnan(pos120[i]) else 0.5
        t_i = float(turn_est[i])
        b5_i = float(bias5[i]) if not np.isnan(bias5[i]) else 0.0
        b20_i = float(bias20[i]) if not np.isnan(bias20[i]) else 0.0
        p3_i = float(pre3_ret[i]) if not np.isnan(pre3_ret[i]) else 0.0
        rsi6_i = float(rsi6[i])
        ma20_up = (not np.isnan(ma20_prev5[i])) and (m20 > float(ma20_prev5[i]))

        hits = []
        f07_scales_hit = []

        # 1) F12 中大盘机构稳健趋势
        if (not bool(zt[i])) and (float_mv >= 100.0) and (m10 > m20 > m60_v) and ma20_up and er_i >= 0.32 and udv_i >= 1.15:
            if (float(L[i]) <= m10 * 1.015) and (c_i >= m20 * 0.99) and (-2.5 <= pct_i <= 3.5) and (vr5_i <= 1.1):
                l3 = (c_i >= m60_v) and (b5_i <= 4.0) and (b20_i <= 11.0) and (p3_i <= 8.0)
                l5 = (vr5_i <= 0.88) and (-2.5 <= pct_i <= 2.2) and (er_i >= 0.36)
                hits.append(("F12_BIG_INST", round(84.0 + er_i * 25.0 + udv_i * 5.0, 2), True, l3, l5))

        # 2) F01 底部蓄势 VCP 起爆
        ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
        if (not bool(zt[i])) and p120_i <= 0.42 and r60_i <= 22.0 and amp_i <= 18.0 and ma_spread <= 0.045:
            if (3.0 <= pct_i <= 8.8) and (1.4 <= vr5_i <= 3.8) and ch_i >= 0.70 and c_i > m20:
                l3 = (c_i >= m60_v) and (b5_i <= 5.5) and (b20_i <= 12.0) and (p3_i <= 9.0)
                l5 = (amp_i <= 15.5) and (1.4 <= vr5_i <= 3.2) and (ch_i >= 0.75) and (pct_i <= 8.2)
                hits.append(("F01_BOTTOM_VCP", round(85.0 - amp_i + udv_i * 5.0 + pct_i, 2), False, l3, l5))

        # 3) F05 低位锁筹真龙首板
        if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 and (2.0 <= t_i <= 16.0):
            if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20:
                l3 = (c_i >= m60_v) and (p3_i <= 8.0) and (r60_i <= 35.0)
                l5 = (bomb_cnt20[i] == 0) and (prev_amp <= 20.0) and (2.5 <= t_i <= 14.0) and (1.3 <= vr5_i <= 3.5)
                hits.append(("F05_ZT1_LOCK", round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), False, l3, l5))

        # 4) F07 企稳冰点右侧狙击（同步采集 5 档高原扰动，验证 73.1% 胜率是真金还是偶然！）
        if (not bool(zt[i])) and (not bool(dt[i])) and float(pct[i - 1]) < 0 and pct_i >= -2.5:
            for sk_p, delta, _ in F07_PLATEAU_SCALES:
                rsi_th = 24.0 * (1.0 + delta)
                bias_th = -10.5 * (1.0 - delta)
                ch_th = 0.60 - delta * 0.15
                vr_th = 1.10 * (1.0 - delta * 0.5)
                if rsi6_i <= rsi_th and b20_i <= bias_th and ch_i >= ch_th and vr5_i >= vr_th:
                    f07_scales_hit.append((sk_p, round(85.0 - b20_i + (30.0 - rsi6_i), 2)))
            if any(x[0] == "S_000" for x in f07_scales_hit):
                # 对冰点超跌股：防追高=低价安全且未破位暴跌(pct>=-1.0)，形态提纯=放量实体阳线承接
                l3 = (pct_i >= 0.0) and (ch_i >= 0.65)
                l5 = (vr5_i >= 1.25) and (float(C[i]) > float(O[i]))
                hits.append(("F07_ICE_REV", round(85.0 - b20_i + (24.0 - rsi6_i), 2), False, l3, l5))

        if not hits and not f07_scales_hit:
            continue

        fut = []
        for k in range(i + 1, min(n, i + 23)):
            fut.append((
                dates[k], round(float(O[k]), 3), round(float(H[k]), 3), round(float(L[k]), 3),
                round(float(C[k]), 3), round(float(ma10[k]) if not np.isnan(ma10[k]) else float(C[k]), 3),
                1 if bool(zt[k]) else 0, 1 if bool(one_word_zt[k]) else 0, 1 if bool(one_word_dt[k]) else 0,
            ))
        if not fut:
            continue

        wc_i, ov_i = _calc_chip(i)
        l1_chip_base = (70.0 <= wc_i <= 96.5) and (ov_i < 35.0)
        l2_no_mine = (c_i >= 4.0) and (est_amt_wan[i] >= 3000.0) and (dt_cnt20[i] == 0) and (needle_cnt10[i] == 0)
        l4_chip_ultra = (75.0 <= wc_i <= 96.5) and (ov_i < 15.0) and (udv_i >= 1.20)
        w_b = bool(w_bull[i])

        for sk, sc_v, n_rps, l3_ok, l5_ok in hits:
            # F07 为超跌反弹，不套用“获利盘75%高位筹码真空”，而是用“未跌停+无避雷针+阳线承接”
            is_f07 = (sk == "F07_ICE_REV")
            events.append({
                "strat": sk, "code": code, "date": dates[i], "sig_close": round(c_i, 3),
                "score": round(sc_v - (0.0 if is_f07 else ov_i * 0.3), 2),
                "need_rps": n_rps, "r60": round(r60_i, 2),
                "l1": True if is_f07 else l1_chip_base,
                "l2": l2_no_mine,
                "l3": l3_ok,
                "l4": (udv_i >= 0.90) if is_f07 else l4_chip_ultra,
                "l5": l5_ok,
                "wb": True if is_f07 else w_b,
                "fut": fut,
            })

        for sk_p, sc_p in f07_scales_hit:
            f07_plateau_evs.append({
                "pkey": sk_p, "code": code, "date": dates[i], "sig_close": round(c_i, 3),
                "score": sc_p, "fut": fut,
            })

    daily_meta = []
    for i in range(60, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_dt_i = 1 if bool(dt[i]) else 0
        amt_i = float(est_amt_wan[i]) if not np.isnan(est_amt_wan[i]) else 0.0
        r60_v = float(ret60[i]) if not np.isnan(ret60[i]) else None
        daily_meta.append((d, is_up, is_dt_i, amt_i, r60_v))

    return code, daily_meta, events, f07_plateau_evs


def simulate_safe_trade(ev, entry_mode, exit_mode):
    sig_close = ev["sig_close"]
    fut = ev["fut"]
    if not fut or sig_close <= 0:
        return None
    d1, o1, h1, l1, c1, ma10_1, zt1, ow_zt1, ow_dt1 = fut[0]
    if ow_zt1:
        return None
    open_pct = (o1 - sig_close) / sig_close * 100.0
    entry_px = None

    if entry_mode == "M4_BREAK":
        if -1.5 <= open_pct <= 3.5:
            brk = round(sig_close * 1.015, 2)
            if h1 >= brk - 1e-4:
                entry_px = max(o1, brk) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "M4_BREAK_SAFE":
        if -1.5 <= open_pct <= 2.0:
            brk = round(sig_close * 1.015, 2)
            if h1 >= brk - 1e-4:
                entry_px = max(o1, brk) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "M3_OPEN":
        if -3.0 <= open_pct <= 2.5:
            entry_px = o1 * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "M3_OPEN_SAFE":
        if -2.5 <= open_pct <= 1.0:
            entry_px = o1 * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "M2_DIP15":
        if -3.5 <= open_pct <= 1.5:
            dip = round(sig_close * 0.985, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "M2_DIP15_SAFE":
        if -2.5 <= open_pct <= 1.0:
            dip = round(sig_close * 0.985, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)

    if entry_px is None or entry_px <= 0:
        return None

    buy_date = d1
    be_px = entry_px * 1.002

    def _try_ex(px, dt, hd, ow_dt):
        if ow_dt:
            return None
        return {"buy_date": buy_date, "exit_date": dt, "net": round((px - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}

    pending = False

    if exit_mode == "X5_T3_FAST":
        stop40 = entry_px * 0.960
        tp45 = entry_px * 1.045
        for k in range(1, min(len(fut), 9)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            if pending:
                r = _try_ex(o, dt, k, ow_dt)
                if r: return r
                continue
            if o <= stop40:
                r = _try_ex(o, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if l <= stop40 and not is_zt:
                r = _try_ex(stop40, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if h >= tp45:
                return _try_ex(max(o, tp45), dt, k, False)
            if k >= 3 and not is_zt:
                r = _try_ex(c, dt, k, ow_dt)
                if r: return r
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    if exit_mode == "X3_T20_MA10":
        hard_stop = entry_px * 0.940
        peak = max(entry_px, h1)
        for k in range(1, len(fut)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            if pending:
                r = _try_ex(o, dt, k, ow_dt)
                if r: return r
                continue
            peak = max(peak, h)
            if o <= hard_stop:
                r = _try_ex(o, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if l <= hard_stop and not is_zt:
                r = _try_ex(hard_stop, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if peak >= entry_px * 1.05 and c < m10 and not is_zt:
                r = _try_ex(c, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if k >= 20 and not is_zt:
                r = _try_ex(c, dt, k, ow_dt)
                if r: return r
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    if exit_mode == "X_SAFE_BE3":
        hard_stop = entry_px * 0.955
        peak = max(entry_px, h1)
        be_armed = h1 >= entry_px * 1.035
        for k in range(1, len(fut)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            if pending:
                r = _try_ex(o, dt, k, ow_dt)
                if r: return r
                continue
            peak = max(peak, h)
            floor_px = be_px if be_armed else hard_stop
            if o <= floor_px:
                r = _try_ex(o, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if l <= floor_px and not is_zt:
                r = _try_ex(floor_px, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if h >= entry_px * 1.035:
                be_armed = True
            if peak >= entry_px * 1.07 and c < m10 and not is_zt:
                r = _try_ex(c, dt, k, ow_dt)
                if r: return r
                pending = True; continue
            if k >= 20 and not is_zt:
                r = _try_ex(c, dt, k, ow_dt)
                if r: return r
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    # X1_T5_SELL7 / X_SAFE_T5
    stop_px = entry_px * (0.960 if exit_mode == "X_SAFE_T5" else 0.955)
    split30 = entry_px * 1.030
    tp_top = entry_px * (1.060 if exit_mode == "X_SAFE_T5" else 1.070)
    half_sold = False
    half_px = 0.0
    for k in range(1, min(len(fut), 10)):
        dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
        if pending:
            if not ow_dt:
                avg_ex = ((half_px + o) / 2.0) if half_sold else o
                return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
            continue
        if not half_sold:
            if o <= stop_px:
                if not ow_dt:
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((o - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
                pending = True; continue
            if l <= stop_px and h < split30:
                if not ow_dt:
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((stop_px - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
                pending = True; continue
            if h >= split30:
                half_sold = True
                half_px = max(o, split30)
                if h >= tp_top:
                    avg_ex = (half_px + max(o, tp_top)) / 2.0
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
        else:
            if o <= be_px:
                if not ow_dt:
                    avg_ex = (half_px + o) / 2.0
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
                pending = True; continue
            if h >= tp_top:
                avg_ex = (half_px + tp_top) / 2.0
                return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
            if l <= be_px and not is_zt:
                if not ow_dt:
                    avg_ex = (half_px + be_px) / 2.0
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
                pending = True; continue
        if k >= 5 and not is_zt:
            if not ow_dt:
                avg_ex = ((half_px + c) / 2.0) if half_sold else c
                return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": k}
            pending = True
    dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
    avg_ex = ((half_px + c_l) / 2.0) if half_sold else c_l
    return {"buy_date": buy_date, "exit_date": dt_l, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}


def _pass_layer(ev, lk):
    if lk == "L0_RAW":        return True
    if lk == "L1_CHIP_BASE":  return ev["l1"]
    if lk == "L2_NO_MINE":    return ev["l1"] and ev["l2"]
    if lk == "L3_ANTI_CHASE": return ev["l1"] and ev["l3"]
    if lk == "L4_CHIP_ULTRA": return ev["l4"]
    if lk == "L5_FORM_PURE":  return ev["l1"] and ev["l5"]
    if lk == "L6_SAFE_GOLD":  return ev["l2"] and ev["l3"] and ev["l4"]
    return ev["l2"] and ev["l3"] and ev["l4"] and ev["l5"] and ev["wb"]


def eval_trades(events, gate_fn, lk, entry_mode, exit_mode, split_date, slice12):
    by_day = {}
    for ev in events:
        if gate_fn(ev["date"]) and (lk is None or _pass_layer(ev, lk)):
            by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:4]
        for ev in day_list:
            sim = simulate_safe_trade(ev, entry_mode, exit_mode)
            if sim is not None:
                sim["code"] = ev["code"]
                sim["sig_date"] = d
                trades.append(sim)

    st_all = af._calc_stats(trades)
    st_is = af._calc_stats([t for t in trades if t["sig_date"] <= split_date])
    st_oos = af._calc_stats([t for t in trades if t["sig_date"] > split_date])
    pos_all = pos_oos = 0
    for idx_h, (ds, de) in enumerate(slice12):
        sub = [t["net"] for t in trades if ds <= t["sig_date"] <= de]
        if sub and (sum(sub) / len(sub)) > 0:
            pos_all += 1
            if idx_h >= 6: pos_oos += 1
    return {"all": st_all, "is": st_is, "oos": st_oos, "pos_all": pos_all, "pos_oos": pos_oos, "trades": trades}


def simulate_physical_quota_portfolio(core_trades_map, slot_quotas, start_date=None, extra_slip_pct=0.0, use_cl_throttle=True, dd_brake_pct=None):
    """真·物理分仓隔离模拟：各核心严守专属槽位配额，绝不抢槽；支持连亏3笔半仓 + 净值回撤护盾 + 6年逐年统计"""
    total_slots = sum(slot_quotas.values())
    base_w = 1.0 / float(max(total_slots, 1))
    orders = []
    for sk, trs in core_trades_map.items():
        if slot_quotas.get(sk, 0) <= 0:
            continue
        for t in trs:
            if start_date and t["buy_date"] <= start_date:
                continue
            orders.append((t["buy_date"], t["exit_date"], t["net"] - extra_slip_pct, sk))
    if not orders:
        return {"trades": 0, "win": 0.0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "yearly": {}, "by_core": {}}

    orders.sort(key=lambda x: x[0])
    active_by_core = {sk: [] for sk in slot_quotas}
    cnt_by_core = {sk: 0 for sk in slot_quotas}
    eq = peak = 1.0
    max_dd = 0.0
    used = wins = consec_loss = 0
    yr_s, yr_e = {}, {}

    for d_in, d_out, net_p, sk in orders:
        for ks in active_by_core:
            active_by_core[ks] = [ex for ex in active_by_core[ks] if ex > d_in]
        if len(active_by_core[sk]) >= slot_quotas[sk]:
            continue
        yr = d_in[:4]
        if yr not in yr_s: yr_s[yr] = eq
        cur_dd = (peak - eq) / peak * 100.0
        half_on = (use_cl_throttle and consec_loss >= 3) or (dd_brake_pct is not None and cur_dd >= dd_brake_pct)
        w = base_w * 0.5 if half_on else base_w
        eq *= (1.0 + w * (net_p / 100.0))
        yr_e[yr] = eq
        active_by_core[sk].append(d_out)
        cnt_by_core[sk] += 1
        used += 1
        if net_p > 0:
            wins += 1; consec_loss = 0
        else:
            consec_loss += 1
        if eq > peak: peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > max_dd: max_dd = dd

    d0 = datetime.date.fromisoformat(orders[0][0])
    d1 = datetime.date.fromisoformat(orders[-1][1])
    yrs = max((d1 - d0).days / 365.25, 0.25)
    tot_ret = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / yrs)) - 1.0) * 100.0 if eq > 0 else -100.0
    yearly = {y: round((yr_e[y] / yr_s[y] - 1.0) * 100.0, 1) for y in sorted(yr_s.keys())}
    return {
        "trades": used, "win": round(wins / max(used, 1) * 100.0, 1),
        "ret": round(tot_ret, 2), "cagr": round(cagr, 2),
        "dd": round(max_dd, 2), "calmar": round(cagr / max(max_dd, 0.5), 2),
        "yearly": yearly, "by_core": cnt_by_core,
    }


def build_copy_text_6y(rep):
    lines = [
        "【🛡️ Alpha Factory V2.0 第2批 · 6年全牛熊极致安全消融 + 牛熊线横评 + 物理5槽分仓成绩单】",
        f"生成时间：{rep['generated_at']} | 样本：{rep['stock_count']}只全主板 | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        "",
        "=== 一、F07 企稳冰点狙击 5档参数高原验真（辨别73%胜率是真金还是偶然） ===",
    ]
    fp = rep["f07_plateau"]
    pts_s = " | ".join(f"{x['label']}:全{x['all_cnt']}/盲{x['oos_cnt']}笔·训{x['is_avg']:+.2f}%·盲胜{x['oos_win']}%/盲均{x['oos_avg']:+.2f}%" for x in fp["points"])
    lines.append(f"- F07高原判定：[{'✅真高原' if fp['is_plateau'] else '❌疑过拟合'} · {fp['pos_cnt']}/5档盲正] => {pts_s}")

    lines.append("")
    lines.append("=== 二、三档牛熊线横评（在 L1基础筹码真空 上：MA20 vs MA60 vs MA120 vs MA250 vs 双线） ===")
    for blk in rep["gate_shootout"]:
        items = " | ".join(
            f"{r['gk']}:全{r['all_cnt']}/盲{r['oos_cnt']}·训{r['is_avg']:+.2f}%·盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}%·{r['pos_all']}/12正"
            for r in blk["rows"]
        )
        lines.append(f"- {blk['name']} => {items}")

    lines.append("")
    lines.append("=== 三、4大核心 × 8档极致安全防线逐层消融（L0裸形态 -> L7极限满防 · 6年全周期） ===")
    for blk in rep["ablation_blocks"]:
        lines.append(f"【{blk['name']}】")
        for r in blk["rows"]:
            lines.append(
                f"  - {r['lk']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔 | 训均{r['is_avg']:+.2f}% | "
                f"盲胜{r['oos_win']}% 盲均{r['oos_avg']:+.2f}% 比{r['oos_pl']} 连亏{r['oos_cl']} | {r['pos_all']}/12正(盲{r['pos_oos']}/6)"
            )

    lines.append("")
    lines.append("=== 四、真·物理分仓隔离 6年(2020~2026)逐年组合大决战（含双护盾与0.45%双倍滑点压测） ===")
    for sc in rep["portfolio_scenarios"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全:{f['trades']}笔 胜{f['win']}% 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} [{yr_s}] | "
            f"盲(OOS):{o['trades']}笔 胜{o['win']}% 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}% 卡玛{o['calmar']}"
        )

    lines.append("")
    lines.append("请16人投研委员会基于以上6年完整牛熊消融与物理分仓压测成绩单，裁决最终定型的独家策略、牛熊线档位与安全防线层级！")
    return "\n".join(lines)


def render_html_6y(rep):
    esc = html.escape
    copy_txt = build_copy_text_6y(rep)

    fp = rep["f07_plateau"]
    f07_cells = "".join(
        f"<td class='{'up' if x['oos_avg'] > 0 else 'dn'}'><b>{x['oos_avg']:+.2f}%</b><div class='sub'>胜{x['oos_win']}% · 全{x['all_cnt']}/盲{x['oos_cnt']}</div><div class='sub'>训{x['is_avg']:+.2f}%</div></td>"
        for x in fp["points"]
    )
    f07_badge = '<span class="ok">✅ 真高原</span>' if fp["is_plateau"] else '<span class="bad">❌ 敏感/样本偏薄</span>'

    gs_rows = []
    for blk in rep["gate_shootout"]:
        for r in blk["rows"]:
            gs_rows.append(
                f"<tr><td style='text-align:left;'><b>{esc(blk['name'])}</b></td><td style='text-align:left;'>{esc(r['label'])}</td>"
                f"<td>{r['all_cnt']}<div class='sub'>盲{r['oos_cnt']}笔</div></td>"
                f"<td class='{'up' if r['is_avg'] > 0 else 'dn'}'>{r['is_avg']:+.2f}%</td>"
                f"<td><b>{r['oos_win']}%</b></td><td class='{'up' if r['oos_avg'] > 0 else 'dn'}'><b>{r['oos_avg']:+.2f}%</b></td>"
                f"<td><b>{r['pos_all']}/12正</b><div class='sub'>盲{r['pos_oos']}/6</div></td></tr>"
            )

    ab_html = []
    for blk in rep["ablation_blocks"]:
        trs = []
        for r in blk["rows"]:
            hi = " class='hi-row'" if r["lk"] in ("L1_CHIP_BASE", "L6_SAFE_GOLD", "L7_SAFE_MAX") else ""
            trs.append(
                f"<tr{hi}><td style='text-align:left;'><b>{esc(r['lk'])}</b><div class='sub'>{esc(r['label'])}</div></td>"
                f"<td><b>{r['all_cnt']}</b><div class='sub'>盲{r['oos_cnt']}笔</div></td>"
                f"<td class='{'up' if r['is_avg'] > 0 else 'dn'}'>{r['is_avg']:+.2f}%</td>"
                f"<td><b>{r['oos_win']}%</b></td><td class='{'up' if r['oos_avg'] > 0 else 'dn'}'><b>{r['oos_avg']:+.2f}%</b></td>"
                f"<td>{r['oos_pl']}<div class='sub'>连亏{r['oos_cl']}</div></td>"
                f"<td><b>{r['pos_all']}/12正</b><div class='sub'>盲{r['pos_oos']}/6</div></td></tr>"
            )
        ab_html.append(
            f"<h2>📌 {esc(blk['name'])}（6年 × 8档安全防线消融对比）</h2>"
            f"<div class='tbox'><table><thead><tr><th>安全防线层</th><th>总/盲笔数</th><th>训期均益(20-24)</th><th>盲测胜率</th><th>盲测均益</th><th>盲盈亏比/连亏</th><th>12半年度正数</th></tr></thead><tbody>{''.join(trs)}</tbody></table></div>"
        )

    pf_rows = []
    for sc in rep["portfolio_scenarios"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " / ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        pf_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(sc['name'])}</b><div class='sub'>{esc(yr_s)}</div></td>"
            f"<td>{f['trades']}<div class='sub'>胜{f['win']}%</div></td><td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b></td><td>{f['cagr']:+.1f}%</td><td class='dn'><b>-{f['dd']:.2f}%</b></td><td><b>{f['calmar']}</b></td>"
            f"<td>{o['trades']}<div class='sub'>胜{o['win']}%</div></td><td class='{'up' if o['ret'] > 0 else 'dn'}'><b>{o['ret']:+.1f}%</b></td><td>{o['cagr']:+.1f}%</td><td class='dn'><b>-{o['dd']:.2f}%</b></td><td><b>{o['calmar']}</b></td></tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🛡️ Alpha Factory V2.0 第2批 · 6年全牛熊安全消融与物理分仓</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1380px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    h2 {{ font-size: 14.5px; color: #38bdf8; margin: 16px 0 8px 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 240px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; }}
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 12px; font-size: 12.5px; line-height: 1.7; }}
    .tbox {{ overflow-x: auto; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; margin-bottom: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 940px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    tr.hi-row td {{ background: rgba(20, 83, 45, 0.22); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🛡️ Alpha Factory V2.0 第2批 · 6年全牛熊极致安全消融 + 牛熊线 + 物理分仓</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看6年第1批总榜</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制6年极致安全与物理分仓成绩单</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制6年第2批极致安全与物理分仓成绩单！粘贴发我立刻拍板。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="sum-box">
      • <b>6年全牛熊样本</b>：{rep["stock_count"]} 只全主板 ｜ {esc(rep["date_range"])} ｜ <b>纯盲测期(OOS 40%) ＞ {esc(rep["split_date"])}</b><br>
      • <b>本轮4大验真目标</b>：① 验真 F07 企稳冰点狙击 73% 胜率是否真高原；② 横评 MA20 / MA60 / MA120 / MA250 牛熊线谁最稳；③ 消融 L0~L7 找出最优安全防线；④ 真·物理分仓隔离 + 双护盾压测 2020~2026 逐年收益与回撤！
    </div>

    <h2>🏆 四、真·物理分仓隔离 6年(2020~2026)逐年组合大决战</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>物理分仓组合方案（小字为2020~2026逐年收益）</th><th>全笔/胜</th><th>全累计</th><th>全年化</th><th>全回撤</th><th>全卡玛</th><th>盲笔/胜</th><th>盲累计</th><th>盲年化</th><th>盲回撤</th><th>盲卡玛</th></tr></thead>
        <tbody>{"".join(pf_rows)}</tbody>
      </table>
    </div>

    <h2>🎯 一、F07 企稳冰点狙击 5 档参数高原验真（-20% ~ +20% 盲测均益）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>策略</th><th>收紧-20%</th><th>收紧-10%</th><th>基准(0%)</th><th>放宽+10%</th><th>放宽+20%</th><th>正档数</th><th>高原结论</th></tr></thead>
        <tbody><tr><td><b>F07·企稳冰点狙击</b><div class="sub">G1(20线)/M4突破/X5_T3</div></td>{f07_cells}<td><b>{fp['pos_cnt']}/5</b></td><td>{f07_badge}</td></tr></tbody>
      </table>
    </div>

    <h2>🧭 二、三档牛熊线横评（MA20 vs MA60 vs MA120 vs MA250 vs 双线）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>策略核心</th><th>牛熊线总闸</th><th>总/盲笔数</th><th>训期均益</th><th>盲测胜率</th><th>盲测均益</th><th>12半年度正数</th></tr></thead>
        <tbody>{"".join(gs_rows)}</tbody>
      </table>
    </div>

    {"".join(ab_html)}
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 一键复制6年极致安全与物理分仓成绩单"; }}, 3500); }} showCopyToast("✅ 已复制6年第2批成绩单！切回聊天框粘贴发我即可。"); }};
      var failFn = function() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.add("show"); selectAllRaw(); showCopyToast("⚠️ 已展开下方纯文本框并全选，请手动点复制。"); }};
      if (navigator.clipboard && window.isSecureContext) {{ navigator.clipboard.writeText(text).then(okFn).catch(function(){{ if (fallbackCopy(text)) okFn(); else failFn(); }}); }}
      else {{ if (fallbackCopy(text)) okFn(); else failFn(); }}
    }}
    function toggleRawText() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.toggle("show"); }}
    function selectAllRaw() {{ var box = document.getElementById("aiCopyBox"); if (!box) return; box.focus(); box.select(); try {{ box.setSelectionRange(0, box.value.length); }} catch(e){{}} }}
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    t0 = time.time()
    print(f"🛡️ 启动 Alpha Factory V2.0 第2批（6年全牛熊 {DAYS}日极致安全消融 + 牛熊线横评 + 物理分仓）...", flush=True)
    af.DAYS = DAYS
    dataset = af.load_or_download_dataset()
    stocks = dataset["stocks"]
    if len(stocks) < 100:
        print("❌ 有效股票不足，退出。", flush=True)
        return

    sh_reg = af._build_index_regime(dataset["sh"])

    t1 = time.time()
    day_stat = {}
    day_r60 = {}
    all_events = []
    all_f07_plat = []

    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_6y_safety_extract, stocks, chunksize=40):
            if res is None:
                continue
            code, d_meta, evs, f07_p = res
            all_events.extend(evs)
            all_f07_plat.extend(f07_p)
            for d, is_up, is_dt, amt_i, r60_v in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0, 0.0])
                st[0] += 1; st[1] += is_up; st[2] += is_dt; st[3] += amt_i
                if r60_v is not None:
                    day_r60.setdefault(d, []).append(r60_v)

    print(f"⚙️ 6年全周期安全标签提取完成（耗时 {time.time() - t1:.1f}s，事件 {len(all_events)} 条）", flush=True)

    raw_valid_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(stocks) * 0.30))
    all_dates = raw_valid_dates[70:] if len(raw_valid_dates) > 350 else raw_valid_dates
    eval_date_set = set(all_dates)
    rps60_q70 = {d: float(np.percentile(np.array(day_r60[d], dtype=np.float64), 70)) for d in all_dates if d in day_r60}

    mkt_day = {}
    up_hist, amt_hist = [], []
    for d in raw_valid_dates:
        tot, up, dt_c, amt_sum = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3_up = sum(up_hist[-3:]) / len(up_hist[-3:])
        amt_hist.append(amt_sum)
        vol_ratio = amt_sum / max(sum(amt_hist[-20:]) / len(amt_hist[-20:]), 1.0)
        sh_m = sh_reg.get(d, {})
        mkt_day[d] = {
            "sh_bull20": sh_m.get("bull20", True),
            "sh_ma60_safe": sh_m.get("ma60_safe", True),
            "sh_bull120": sh_m.get("bull120", True),
            "sh_bull250": sh_m.get("bull250", True),
            "up_r": up_r, "ma3_up": ma3_up, "vol_ratio": vol_ratio, "dt_cnt": dt_c,
            "is_fri": (datetime.date.fromisoformat(d).weekday() == 4),
        }

    split_idx = int(len(all_dates) * 0.60)
    split_date = all_dates[split_idx]
    is_dates, oos_dates = all_dates[:split_idx + 1], all_dates[split_idx + 1:]

    def _split_k(arr, k_parts):
        out_b = []
        n_a = len(arr)
        for j in range(k_parts):
            i0 = int(j * n_a / k_parts)
            i1 = max(i0, int((j + 1) * n_a / k_parts) - 1)
            out_b.append((arr[min(i0, n_a - 1)], arr[min(i1, n_a - 1)]))
        return out_b
    slice12 = _split_k(is_dates, 6) + _split_k(oos_dates, 6)

    def _make_gate(strat_k, bb_key):
        def _fn(d):
            m = mkt_day.get(d)
            if not m or (not m["sh_bull20"]):
                return False
            if bb_key == "B1_MA60" and (not m["sh_ma60_safe"]): return False
            if bb_key == "B2_MA120" and (not m["sh_bull120"]): return False
            if bb_key == "B3_MA250" and (not m["sh_bull250"]): return False
            if bb_key == "B4_M60_M250" and (not (m["sh_ma60_safe"] and m["sh_bull250"])): return False
            if strat_k == "F12_BIG_INST":
                return m["vol_ratio"] >= 0.95 and m["dt_cnt"] < 30
            return m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
        return _fn

    ev_by_core = {c["strat"]: [] for c in CORE_TARGETS}
    for ev in all_events:
        sk, d = ev["strat"], ev["date"]
        if d not in eval_date_set:
            continue
        if ev["need_rps"] and ev["r60"] < rps60_q70.get(d, 999):
            continue
        if sk in ev_by_core:
            ev_by_core[sk].append(ev)

    # 1) F07 5档参数高原验真
    f07_by_p = {}
    for e in all_f07_plat:
        if e["date"] in eval_date_set:
            f07_by_p.setdefault(e["pkey"], []).append(e)
    f07_gfn = _make_gate("F07_ICE_REV", "B0_MA20")
    f07_pts = []
    f07_pos = 0
    for pk, _, lbl in F07_PLATEAU_SCALES:
        r = eval_trades(f07_by_p.get(pk, []), f07_gfn, None, "M4_BREAK", "X5_T3_FAST", split_date, slice12)
        if r["oos"]["avg"] > 0.0 and r["oos"]["cnt"] >= 15:
            f07_pos += 1
        f07_pts.append({
            "pkey": pk, "label": lbl, "all_cnt": r["all"]["cnt"], "oos_cnt": r["oos"]["cnt"],
            "is_avg": r["is"]["avg"], "oos_win": r["oos"]["win"], "oos_avg": r["oos"]["avg"],
        })
    f07_plateau = {"points": f07_pts, "pos_cnt": f07_pos, "is_plateau": bool(f07_pos >= 4 and f07_pts[2]["oos_avg"] > 0)}

    # 2) 三档牛熊线横评（在 L1 基础筹码真空层上横向比较 B0~B4）
    gate_shootout = []
    trades_gate_store = {}  # (sk, bb_key, lk, exit_mode) -> trades
    for cfg in CORE_TARGETS:
        sk = cfg["strat"]
        evs = ev_by_core[sk]
        rows_g = []
        for bb_k, bb_lbl in BULL_BEAR_GATES:
            gfn = _make_gate(sk, bb_k)
            r = eval_trades(evs, gfn, "L1_CHIP_BASE", cfg["entry_base"], cfg["exit_base"], split_date, slice12)
            trades_gate_store[(sk, bb_k, "L1_CHIP_BASE", cfg["exit_base"])] = r["trades"]
            rows_g.append({
                "gk": bb_k, "label": bb_lbl, "all_cnt": r["all"]["cnt"], "oos_cnt": r["oos"]["cnt"],
                "is_avg": r["is"]["avg"], "oos_win": r["oos"]["win"], "oos_avg": r["oos"]["avg"],
                "pos_all": r["pos_all"], "pos_oos": r["pos_oos"],
            })
        gate_shootout.append({"strat": sk, "name": cfg["name"], "rows": rows_g})

    # 3) 4大核心 × 8档极致安全防线逐层消融（在各自默认基准牛熊线上 + 额外保存 B3_MA250 与 B4_M60_M250 的 L6 组合供物理分仓决战）
    ablation_blocks = []
    for cfg in CORE_TARGETS:
        sk = cfg["strat"]
        evs = ev_by_core[sk]
        gfn = _make_gate(sk, cfg["base_gate"])
        rows_a = []
        for lk, l_lbl in SAFETY_LAYERS:
            use_safe_e = lk in ("L3_ANTI_CHASE", "L6_SAFE_GOLD", "L7_SAFE_MAX")
            em = cfg["entry_safe"] if use_safe_e else cfg["entry_base"]
            r = eval_trades(evs, gfn, lk, em, cfg["exit_base"], split_date, slice12)
            trades_gate_store[(sk, cfg["base_gate"], lk, cfg["exit_base"])] = r["trades"]
            rows_a.append({
                "lk": lk, "label": l_lbl, "all_cnt": r["all"]["cnt"], "oos_cnt": r["oos"]["cnt"],
                "is_avg": r["is"]["avg"], "oos_win": r["oos"]["win"], "oos_avg": r["oos"]["avg"],
                "oos_pl": r["oos"]["pl"], "oos_cl": r["oos"]["max_cl"], "pos_all": r["pos_all"], "pos_oos": r["pos_oos"],
            })
        ablation_blocks.append({"strat": sk, "name": cfg["name"], "rows": rows_a})

        # 额外计算 L6_SAFE_GOLD 在 B3_MA250 / B4_M60_M250 以及 早保本窄损卖法 下的交易集合
        for bb_extra in ("B1_MA60", "B3_MA250", "B4_M60_M250"):
            g_ex = _make_gate(sk, bb_extra)
            r_l6 = eval_trades(evs, g_ex, "L6_SAFE_GOLD", cfg["entry_safe"], cfg["exit_base"], split_date, slice12)
            trades_gate_store[(sk, bb_extra, "L6_SAFE_GOLD", cfg["exit_base"])] = r_l6["trades"]
            alt_ex = "X_SAFE_BE3" if sk in ("F12_BIG_INST", "F01_BOTTOM_VCP") else ("X_SAFE_T5" if sk == "F05_ZT1_LOCK" else "X5_T3_FAST")
            r_alt = eval_trades(evs, g_ex, "L6_SAFE_GOLD", cfg["entry_safe"], alt_ex, split_date, slice12)
            trades_gate_store[(sk, bb_extra, "L6_SAFE_GOLD", alt_ex)] = r_alt["trades"]

    # 4) 真·物理分仓隔离 6年(2020~2026)组合大决战
    q3 = {"F01_BOTTOM_VCP": 2, "F12_BIG_INST": 2, "F05_ZT1_LOCK": 1}
    q4_sniper = {"F01_BOTTOM_VCP": 2, "F12_BIG_INST": 2, "F05_ZT1_LOCK": 1, "F07_ICE_REV": 1}

    def _cmap(bb_k, lk, safe_exit=False, f07_gate="B0_MA20"):
        return {
            "F12_BIG_INST":   trades_gate_store.get(("F12_BIG_INST",   bb_k, lk, "X_SAFE_BE3" if safe_exit else "X3_T20_MA10"), []),
            "F01_BOTTOM_VCP": trades_gate_store.get(("F01_BOTTOM_VCP", bb_k, lk, "X_SAFE_BE3" if safe_exit else "X3_T20_MA10"), []),
            "F05_ZT1_LOCK":   trades_gate_store.get(("F05_ZT1_LOCK",   bb_k, lk, "X_SAFE_T5"  if safe_exit else "X1_T5_SELL7"), []),
            "F07_ICE_REV":    trades_gate_store.get(("F07_ICE_REV",    f07_gate, lk, "X5_T3_FAST"), []),
        }

    pf_specs = [
        ("① L1基线 + MA60季线 · 物理5槽(F01:2+F12:2+F05:1)+连亏半仓",     _cmap("B1_MA60", "L1_CHIP_BASE"), q3, 0.00, True, None),
        ("② L1基线 + MA250年线 · 物理5槽(F01:2+F12:2+F05:1)+连亏半仓",    _cmap("B3_MA250", "L1_CHIP_BASE"), q3, 0.00, True, None),
        ("③ L6黄金安全 + MA60季线 · 物理5槽+连亏半仓",                     _cmap("B1_MA60", "L6_SAFE_GOLD"), q3, 0.00, True, None),
        ("④ L6黄金安全 + MA250年线 · 物理5槽+连亏半仓",                    _cmap("B3_MA250", "L6_SAFE_GOLD"), q3, 0.00, True, None),
        ("⑤ L6黄金安全 + MA60&MA250双保险 · 物理5槽+连亏半仓",             _cmap("B4_M60_M250", "L6_SAFE_GOLD"), q3, 0.00, True, None),
        ("⑥ L6黄金安全 + MA60季线 + 回撤-8%自动半仓双护盾 · 物理5槽",       _cmap("B1_MA60", "L6_SAFE_GOLD"), q3, 0.00, True, 8.0),
        ("⑦ L6黄金安全 + MA250年线 + 回撤-8%自动半仓双护盾 · 物理5槽",      _cmap("B3_MA250", "L6_SAFE_GOLD"), q3, 0.00, True, 8.0),
        ("⑧ L6黄金安全 + MA60季线 + 早保本窄损卖法 · 物理5槽",              _cmap("B1_MA60", "L6_SAFE_GOLD", True), q3, 0.00, True, 8.0),
        ("⑨ L6黄金安全 + MA60季线 + F07冰点狙击1槽(物理6槽)+双护盾",        _cmap("B1_MA60", "L6_SAFE_GOLD", False, "B0_MA20"), q4_sniper, 0.00, True, 8.0),
        ("⑩ L6黄金安全 + MA250年线 + F07冰点狙击1槽(物理6槽)+双护盾",       _cmap("B3_MA250", "L6_SAFE_GOLD", False, "B0_MA20"), q4_sniper, 0.00, True, 8.0),
        ("⑪ 极端压测：L6+MA60物理5槽双护盾 · 0.45%双倍滑点",                _cmap("B1_MA60", "L6_SAFE_GOLD"), q3, 0.20, True, 8.0),
        ("⑫ 极端压测：L6+MA250物理5槽双护盾 · 0.45%双倍滑点",               _cmap("B3_MA250", "L6_SAFE_GOLD"), q3, 0.20, True, 8.0),
    ]

    pf_out = []
    for name, cmap, quotas, slip, cl_th, dd_br in pf_specs:
        pf_out.append({
            "name": name,
            "full": simulate_physical_quota_portfolio(cmap, quotas, start_date=None, extra_slip_pct=slip, use_cl_throttle=cl_th, dd_brake_pct=dd_br),
            "oos":  simulate_physical_quota_portfolio(cmap, quotas, start_date=split_date, extra_slip_pct=slip, use_cl_throttle=cl_th, dd_brake_pct=dd_br),
        })

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "f07_plateau": f07_plateau,
        "gate_shootout": gate_shootout,
        "ablation_blocks": ablation_blocks,
        "portfolio_scenarios": pf_out,
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html_6y(rep)
    print(f"🛡️ Alpha Factory V2.0 第2批(6年极致安全消融+牛熊线+物理分仓)完成，耗时 {time.time() - t0:.1f}s -> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()