import datetime
import html
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

import alpha_factory as af
import core_v98 as v98

# ==================== Alpha Factory V2.0-R7 · 纯超短(T+1/T+2) × 极致低回撤与风险平价专项压测（20人投研委员会） ====================
# 直接覆盖根目录 alpha_refine.py，.github/workflows/alpha_refine.yml 无需改动，0秒复用本周 6 年(1560日)全主板缓存，约2分钟出结果！
# 本轮【严禁修改任何选股参数（零过拟合）】，专门从「持股周期超短化 + 风险平价配权 + 低相关对冲 + 动态风控」4大维度压榨极致低回撤：
# 1. 纯超短周期改造单核横评：
#    - F05（≥30亿+避财报+≥50亿优先，水下-1.5%绿吸）：原版X1(T+5卖7) vs 超短T+2(+4.5%止盈) vs 极速T+1(+3.5%止盈)
#    - F01（T0尾盘14:45直买，今买明卖）：原版X3(T+20) vs T+6时间止损 vs 超短T+2(+4.5%止盈) vs 极速T+1(+3.5%止盈)
#    - F07（低相关冰点奇兵，20线G1）：次日突破+1.5%(T+3) vs T0尾盘直买(极速T+1)
# 2. 12 组极致降回撤与纯超短组合 6 年真实每日收盘盯市大决战（含 0.45% 双倍滑点压测 & 闲置现金 1.8% 逆回购底仓还原）：
#    - 风险平价配权（F05 2×25% + F01 2×12.5%）、单笔止损锁死≤0.75%轻仓护盾、F01 T+6时间止损
#    - 早尾双窗纯超短 T+2 快刀 / 极速 T+1 版、净值-5%动态刹车、破MA60弱势半仓、三核低波(F05+F01+F07)

DAYS = int(os.environ.get("ALPHA_DAYS", "1560"))
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25


def _is_report_mine_date(date_str):
    """5号/7号专家：A股年报与业绩预告最后暴雷窗口（01-15~01-31 & 04-15~04-30）"""
    mmdd = date_str[5:10]
    return ("01-15" <= mmdd <= "01-31") or ("04-15" <= mmdd <= "04-30")


def _worker_r7_extract(args):
    """多核提取：严格 1:1 锁定定型选股公式（F05 / F01 / F07），零参数微调"""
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
    c_lag60 = np.roll(C, 60); c_lag60[:60] = np.nan
    ret60 = (C - c_lag60) / np.where(c_lag60 > 0, c_lag60, np.nan) * 100.0
    bias20 = (C - ma20) / np.where(ma20 > 0, ma20, np.nan) * 100.0

    diff_c = np.diff(C, prepend=C[0])
    avg_g6 = af._ema(np.maximum(diff_c, 0.0), 6)
    avg_l6 = af._ema(np.maximum(-diff_c, 0.0), 6)
    rsi6 = 100.0 - 100.0 / (1.0 + avg_g6 / np.maximum(avg_l6, 1e-8))

    hl_rng = np.maximum(H - L, 1e-6)
    close_hard = (C - L) / hl_rng
    ma5_v = af._rolling_mean(V, 5)
    vr5 = V / np.maximum(ma5_v, 1e-6)

    up_v = np.where(C >= prev_C, V, 0.0)
    dn_v = np.where(C < prev_C, V, 0.0)
    up_c10 = af._rolling_sum((C >= prev_C).astype(np.float64), 10)
    dn_c10 = af._rolling_sum((C < prev_C).astype(np.float64), 10)
    up_dn_vr10 = (af._rolling_sum(up_v, 10) / np.maximum(up_c10, 1.0)) / np.maximum(af._rolling_sum(dn_v, 10) / np.maximum(dn_c10, 1.0), 1e-6)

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
    for i in range(130, n - 1):
        c_i = float(C[i])
        if c_i < 4.0 or np.isnan(pct[i]) or np.isnan(ma60[i]) or est_amt_wan[i] < 3000.0:
            continue

        m5, m10, m20 = float(ma5[i]), float(ma10[i]), float(ma20[i])
        pct_i = float(pct[i])
        vr5_i = float(vr5[i]) if not np.isnan(vr5[i]) else 1.0
        ch_i = float(close_hard[i])
        udv_i = float(up_dn_vr10[i]) if not np.isnan(up_dn_vr10[i]) else 1.0
        amp_i = float(amp20[i]) if not np.isnan(amp20[i]) else 30.0
        prev_amp = float(amp20[i - 1]) if not np.isnan(amp20[i - 1]) else 30.0
        r60_i = float(ret60[i]) if not np.isnan(ret60[i]) else 0.0
        p120_i = float(pos120[i]) if not np.isnan(pos120[i]) else 0.5
        t_i = float(turn_est[i])
        b20_i = float(bias20[i]) if not np.isnan(bias20[i]) else 0.0
        rsi6_i = float(rsi6[i])

        hits = []
        # 1) F05 锁筹真龙首板 (L4极纯筹码，原公式锁定)
        if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 and (2.0 <= t_i <= 16.0):
            if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20 and udv_i >= 1.20:
                hits.append(("F05", round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), "ULTRA"))

        # 2) F01 底部蓄势 VCP 起爆 (L5形态提纯，原公式锁定)
        ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
        if (not bool(zt[i])) and p120_i <= 0.42 and r60_i <= 22.0 and amp_i <= 15.5 and ma_spread <= 0.045:
            if (3.0 <= pct_i <= 8.2) and (1.4 <= vr5_i <= 3.2) and ch_i >= 0.75 and c_i > m20:
                hits.append(("F01", round(86.0 - amp_i + udv_i * 5.0 + pct_i, 2), "BASE"))

        # 3) F07 企稳冰点狙击（低相关奇兵，原公式锁定，严禁加0跌停）
        if (
            (not bool(zt[i])) and (not bool(dt[i])) and float(pct[i - 1]) < 0.0 and pct_i >= -2.0
            and rsi6_i <= 24.0 and b20_i <= -10.5 and ch_i >= 0.60 and vr5_i >= 1.10
        ):
            hits.append(("F07", round(85.0 - b20_i + (24.0 - rsi6_i), 2), "NONE"))

        if not hits:
            continue

        wc_i, ov_i = _calc_chip(i)
        valid = []
        for sk, sc_v, req in hits:
            if req == "ULTRA":
                if not ((75.0 <= wc_i <= 96.5) and (ov_i < 15.0)):
                    continue
                sc_v = round(sc_v - ov_i * 0.3, 2)
            elif req == "BASE":
                if not ((70.0 <= wc_i <= 96.5) and (ov_i < 35.0)):
                    continue
                sc_v = round(sc_v - ov_i * 0.25, 2)
            valid.append((sk, sc_v))

        if not valid:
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

        mv_hist = round(float(float_mv) * (c_i / max(last_c, 0.1)), 1) if float_mv > 0.5 else 0.0
        for sk, sc_v in valid:
            events.append({
                "strat": sk, "code": code, "date": dates[i], "sig_close": round(c_i, 3),
                "is_zt0": bool(zt[i]), "score": sc_v, "mv_hist": mv_hist, "fut": fut,
            })

    daily_meta = []
    for i in range(60, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_dt_i = 1 if bool(dt[i]) else 0
        daily_meta.append((d, is_up, is_dt_i))

    return code, daily_meta, events


def simulate_r7_trade(ev, entry_mode, exit_mode):
    """100% 严格因果 + A股T+1 + 同日最坏顺序（先判止损再判止盈）+ 跌停锁死顺延 + 每日收盘盯市"""
    sig_close = ev["sig_close"]
    fut = ev["fut"]
    if not fut or sig_close <= 0:
        return None
    d1, o1, h1, l1, c1, ma10_1, zt1, ow_zt1, ow_dt1 = fut[0]
    open_pct = (o1 - sig_close) / sig_close * 100.0
    entry_px = None
    buy_date = d1
    start_k = 1
    mtm = []

    if entry_mode == "M1_T0_CLOSE":
        if ev["is_zt0"]:
            return None
        entry_px = sig_close * (1.0 + BUY_SLIP_PCT / 100.0)
        buy_date = ev["date"]
        start_k = 0
        mtm = [(ev["date"], sig_close)]
    else:
        if ow_zt1:
            return None
        if entry_mode == "M2_DIP15":
            if -3.5 <= open_pct <= 1.5:
                dip = round(sig_close * 0.985, 2)
                if l1 <= dip + 1e-4:
                    entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M4_BREAK15":
            if -1.5 <= open_pct <= 3.5:
                brk = round(sig_close * 1.015, 2)
                if h1 >= brk - 1e-4:
                    entry_px = max(o1, brk) * (1.0 + BUY_SLIP_PCT / 100.0)
        if entry_px is not None:
            mtm = [(d1, c1)]

    if entry_px is None or entry_px <= 0:
        return None

    be_px = entry_px * 1.002

    def _pack(px, dt, hd):
        net = round((px - entry_px) / entry_px * 100.0 - FEE_PCT, 3)
        return {
            "code": ev["code"], "sig_date": ev["date"], "score": ev["score"], "mv_hist": ev["mv_hist"],
            "buy_date": buy_date, "exit_date": dt, "entry_px": round(entry_px, 4),
            "net": net, "days": hd, "mtm": mtm,
        }

    pending = False

    # 1) 原版 F05 卖法：X1_T5_SELL7
    if exit_mode == "X1_T5_SELL7":
        stop45 = entry_px * 0.955
        split30 = entry_px * 1.030
        tp70 = entry_px * 1.070
        half_sold = False
        half_px = 0.0
        for k in range(start_k, min(len(fut), start_k + 10)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_k == 0 else 0)
            if pending:
                if not ow_dt:
                    return _pack(((half_px + o) / 2.0) if half_sold else o, dt, hd)
                mtm.append((dt, (half_px + c) / 2.0 if half_sold else c)); continue
            if not half_sold:
                if o <= stop45:
                    if not ow_dt: return _pack(o, dt, hd)
                    pending = True; mtm.append((dt, c)); continue
                if l <= stop45:
                    if not ow_dt: return _pack(stop45, dt, hd)
                    pending = True; mtm.append((dt, c)); continue
                if h >= split30:
                    half_sold = True
                    half_px = max(o, split30)
                    if h >= tp70:
                        return _pack((half_px + max(o, tp70)) / 2.0, dt, hd)
            else:
                if o <= be_px:
                    if not ow_dt: return _pack((half_px + o) / 2.0, dt, hd)
                    pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
                if l <= be_px and not is_zt:
                    if not ow_dt: return _pack((half_px + be_px) / 2.0, dt, hd)
                    pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
                if h >= tp70:
                    return _pack((half_px + tp70) / 2.0, dt, hd)
            if hd >= 5 and not is_zt:
                if not ow_dt:
                    return _pack(((half_px + c) / 2.0) if half_sold else c, dt, hd)
                pending = True
            mtm.append((dt, (half_px + c) / 2.0 if half_sold else c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return _pack(((half_px + c_l) / 2.0) if half_sold else c_l, dt_l, len(fut))

    # 2) 纯超短快刀系列（同日最坏顺序：先判止损，未破损再判止盈挂单，封涨停豁免清仓）
    if exit_mode in ("XS_T1_TP35", "XS_T2_TP45", "X5_T3_TP45"):
        cfg = {
            "XS_T1_TP35": (0.960, 1.035, 1),  # 极速T+1：-4.0%硬损 | 触+3.5%止盈 | 满T+1收盘清(封板豁免)
            "XS_T2_TP45": (0.955, 1.045, 2),  # 超短T+2：-4.5%硬损 | 触+4.5%止盈 | 满T+2收盘清(封板豁免)
            "X5_T3_TP45": (0.960, 1.045, 3),  # F07标准T+3：-4.0%硬损 | 触+4.5%止盈 | 满T+3收盘清(封板豁免)
        }[exit_mode]
        stop_px = entry_px * cfg[0]
        tp_px = entry_px * cfg[1]
        max_hd = cfg[2]
        for k in range(start_k, min(len(fut), start_k + max_hd + 5)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_k == 0 else 0)
            if pending:
                if not ow_dt: return _pack(o, dt, hd)
                mtm.append((dt, c)); continue
            if o <= stop_px:
                if not ow_dt: return _pack(o, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if l <= stop_px and not is_zt:
                if not ow_dt: return _pack(stop_px, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if o >= tp_px:
                return _pack(o, dt, hd)
            if h >= tp_px and not is_zt:
                return _pack(tp_px, dt, hd)
            if hd >= max_hd and not is_zt:
                if not ow_dt: return _pack(c, dt, hd)
                pending = True
            mtm.append((dt, c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return _pack(c_l, dt_l, len(fut))

    # 3) F01 原版波段 X3_T20_MA10 & 假突破时间止损 X3_TIME6
    hard_stop = entry_px * 0.940
    time_cut_day = 6 if exit_mode == "X3_TIME6" else 999
    peak = entry_px if start_k == 0 else max(entry_px, h1)
    for k in range(start_k, len(fut)):
        dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
        hd = k + (1 if start_k == 0 else 0)
        if pending:
            if not ow_dt: return _pack(o, dt, hd)
            mtm.append((dt, c)); continue
        peak = max(peak, h)
        if o <= hard_stop:
            if not ow_dt: return _pack(o, dt, hd)
            pending = True; mtm.append((dt, c)); continue
        if l <= hard_stop and not is_zt:
            if not ow_dt: return _pack(hard_stop, dt, hd)
            pending = True; mtm.append((dt, c)); continue
        # 9号专家：动能失灵时间止损——满T+6仍处于浮亏且收盘未站稳成本上方，提前认错砍僵尸单（盈利单完全不碰！）
        if hd == time_cut_day and c < entry_px and peak < entry_px * 1.05 and not is_zt:
            if not ow_dt: return _pack(c, dt, hd)
            pending = True; mtm.append((dt, c)); continue
        if peak >= entry_px * 1.05 and c < m10 and not is_zt:
            if not ow_dt: return _pack(c, dt, hd)
            pending = True; mtm.append((dt, c)); continue
        if hd >= 20 and not is_zt:
            if not ow_dt: return _pack(c, dt, hd)
            pending = True; mtm.append((dt, c)); continue
        mtm.append((dt, c))
    dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
    return _pack(c_l, dt_l, len(fut))


def build_trades_r7(events, gate_fn, entry_mode, exit_mode, split_date, slice12, ev_filter=None, priority_mv50=False):
    by_day = {}
    for ev in events:
        if not gate_fn(ev["date"]):
            continue
        if ev_filter is not None and not ev_filter(ev):
            continue
        by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        if priority_mv50:
            day_list = sorted(by_day[d], key=lambda x: (1 if x["mv_hist"] >= 50.0 else 0, x["score"]), reverse=True)[:4]
        else:
            day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:4]
        for ev in day_list:
            sim = simulate_r7_trade(ev, entry_mode, exit_mode)
            if sim is not None:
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
    avg_days = round(sum(t["days"] for t in trades) / max(len(trades), 1), 1)
    return {"all": st_all, "is": st_is, "oos": st_oos, "pos_all": pos_all, "pos_oos": pos_oos, "avg_days": avg_days, "trades": trades}


def simulate_mtm_r7(
    core_trades_map,
    slot_quotas,
    slot_weights,
    all_dates,
    start_date=None,
    extra_slip_pct=0.0,
    f05_priority_mv50=True,
    dd_brake_pct=0.0,
    mkt_day=None,
    weak_ma60_half=False,
    cash_annual_rate=0.0,
):
    """17号+8号+11号专家联合版：支持自定义单槽风控权重(Risk Parity) + 净值-5%动态护盾 + 弱势半仓 + 闲置现金逆回购"""
    sim_dates = [d for d in all_dates if (start_date is None or d > start_date)]
    if len(sim_dates) < 20:
        return {"trades": 0, "win": 0.0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "sharpe": 0.0, "avg_exp": 0.0, "uw_days": 0, "max_m_loss": 0.0, "yearly": {}}

    date_set = set(sim_dates)
    entries_by_day = {}
    for sk, trs in core_trades_map.items():
        if slot_quotas.get(sk, 0) <= 0:
            continue
        for t in trs:
            bd = t["buy_date"]
            if bd not in date_set:
                continue
            entries_by_day.setdefault(bd, []).append((sk, t))

    for bd in entries_by_day:
        if f05_priority_mv50:
            entries_by_day[bd].sort(
                key=lambda x: (1 if (x[0] == "F05" and x[1]["mv_hist"] >= 50.0) else (1 if x[0] != "F05" else 0), x[1]["score"]),
                reverse=True,
            )
        else:
            entries_by_day[bd].sort(key=lambda x: x[1]["score"], reverse=True)

    cash = 1.0
    eq_prev = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    cur_uw = max_uw = 0
    eq_hist = [1.0]
    brake_on = False
    open_pos = []
    cnt_by_core = {sk: 0 for sk in slot_quotas}
    closed_cnt = wins = 0

    daily_rets, exp_list = [], []
    yr_s, yr_e, mo_s, mo_e = {}, {}, {}, {}
    daily_cash_factor = 1.0 + (cash_annual_rate / 242.0) if cash_annual_rate > 0 else 1.0

    for d in sim_dates:
        yr, mo = d[:4], d[:7]
        if yr not in yr_s: yr_s[yr] = eq_prev
        if mo not in mo_s: mo_s[mo] = eq_prev

        # 闲置现金逆回购利息（仅作用于当日未入市现金）
        if daily_cash_factor > 1.0 and cash > 0:
            cash *= daily_cash_factor

        # 11号专家：无未来净值刹车状态判定（仅基于昨日及之前净值）
        if dd_brake_pct > 0:
            cur_dd_prev = (peak_eq - eq_prev) / max(peak_eq, 1e-9) * 100.0
            eq_ma20 = sum(eq_hist[-20:]) / len(eq_hist[-20:])
            if cur_dd_prev >= dd_brake_pct:
                brake_on = True
            elif brake_on and eq_prev >= eq_ma20:
                brake_on = False

        cands = entries_by_day.get(d)
        if cands:
            for sk, tr in cands:
                if brake_on and sk == "F01":
                    continue
                if sum(1 for p in open_pos if p["core"] == sk) >= slot_quotas[sk]:
                    continue
                if any(p["code"] == tr["code"] for p in open_pos):
                    continue
                w = slot_weights.get(sk, 0.25)
                if weak_ma60_half and sk == "F05" and mkt_day is not None:
                    sig_m = mkt_day.get(tr["sig_date"], {})
                    if not sig_m.get("sh_ma60_safe", True):
                        w *= 0.5
                alloc = min(eq_prev * w, cash)
                if alloc < eq_prev * 0.02:
                    continue
                cash -= alloc
                cnt_by_core[sk] += 1
                mtm_map = {dt_m: px_m for dt_m, px_m in tr["mtm"]}
                open_pos.append({
                    "core": sk, "code": tr["code"], "exit_date": tr["exit_date"],
                    "alloc": alloc, "entry_px": tr["entry_px"], "net": tr["net"] - extra_slip_pct,
                    "mtm_map": mtm_map, "last_px": mtm_map.get(d, tr["entry_px"]),
                })

        still = []
        for p in open_pos:
            if p["exit_date"] == d:
                cash += p["alloc"] * (1.0 + p["net"] / 100.0)
                closed_cnt += 1
                if p["net"] > 0: wins += 1
            else:
                still.append(p)
        open_pos = still

        pos_val = 0.0
        for p in open_pos:
            if d in p["mtm_map"]:
                p["last_px"] = p["mtm_map"][d]
            pos_val += p["alloc"] * (p["last_px"] / max(p["entry_px"], 1e-6))
        eq_close = cash + pos_val

        daily_rets.append(eq_close / max(eq_prev, 1e-9) - 1.0)
        exp_list.append(pos_val / max(eq_close, 1e-9) * 100.0)
        yr_e[yr] = eq_close
        mo_e[mo] = eq_close
        eq_hist.append(eq_close)

        if eq_close >= peak_eq:
            peak_eq = eq_close
            cur_uw = 0
        else:
            cur_uw += 1
            if cur_uw > max_uw: max_uw = cur_uw
        dd = (peak_eq - eq_close) / peak_eq * 100.0
        if dd > max_dd: max_dd = dd
        eq_prev = eq_close

    d0 = datetime.date.fromisoformat(sim_dates[0])
    d1 = datetime.date.fromisoformat(sim_dates[-1])
    yrs = max((d1 - d0).days / 365.25, 0.25)
    tot_ret = (eq_prev - 1.0) * 100.0
    cagr = ((eq_prev ** (1.0 / yrs)) - 1.0) * 100.0 if eq_prev > 0 else -100.0
    r_arr = np.array(daily_rets, dtype=np.float64)
    std_d = float(np.std(r_arr, ddof=1)) if len(r_arr) > 2 else 0.0
    sharpe = (float(np.mean(r_arr)) / std_d * math.sqrt(242.0)) if std_d > 1e-9 else 0.0
    yearly = {y: round((yr_e[y] / yr_s[y] - 1.0) * 100.0, 1) for y in sorted(yr_s.keys())}
    mo_rets = [(mo_e[m] / mo_s[m] - 1.0) * 100.0 for m in mo_s]
    max_m_loss = round(min(mo_rets), 2) if mo_rets else 0.0
    return {
        "trades": sum(cnt_by_core.values()), "win": round(wins / max(closed_cnt, 1) * 100.0, 1),
        "ret": round(tot_ret, 2), "cagr": round(cagr, 2), "dd": round(max_dd, 2),
        "calmar": round(cagr / max(max_dd, 0.5), 2), "sharpe": round(sharpe, 2),
        "avg_exp": round(sum(exp_list) / max(len(exp_list), 1), 1),
        "uw_days": max_uw, "max_m_loss": max_m_loss, "yearly": yearly,
    }


def build_copy_text_r7(rep):
    lines = [
        f"【⚡ V2.0-R7 纯超短(T+1/T+2) × 极致低回撤与风险平价压测 · 测试时间 {rep['generated_at']} · 发给20人投研委员会】",
        f"样本：{rep['stock_count']}只全主板(≥4元/≥3000万) | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        "",
        "=== 一、纯超短周期改造单核横评（零选股参数修改 · 仅改持股周期与止损机制） ===",
    ]
    for r in rep["single_ultra"]:
        f, o = r["mtm_full"], r["mtm_oos"]
        lines.append(
            f"- {r['name']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔(均持{r['avg_days']}日) 训{r['is_avg']:+.2f}% 盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}% {r['pos_all']}/12正 | "
            f"真盯市(4槽):累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} 夏普{f['sharpe']} 水下{f['uw_days']}日 | 盲累计{o['ret']:+.1f}%"
        )

    lines.append("")
    lines.append("=== 二、极致低回撤 & 纯超短组合 6年真实每日盯市大决战（含 0.45% 双倍滑点压测 & 闲置现金增强） ===")
    for sc in rep["dd_battle"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全:{f['trades']}笔 胜{f['win']}% 均仓{f['avg_exp']}% 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} 夏普{f['sharpe']} 水下{f['uw_days']}日 月差{f['max_m_loss']:+.1f}% [{yr_s}] | "
            f"盲:{o['trades']}笔 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}%"
        )

    lines.append("")
    lines.append("请20人投研委员会基于以上纯超短与极致降回撤数据，拍板最终实盘铁笼配置！")
    return "\n".join(lines)


def render_html_r7(rep):
    esc = html.escape
    copy_txt = build_copy_text_r7(rep)

    s_rows = []
    for r in rep["single_ultra"]:
        f, o = r["mtm_full"], r["mtm_oos"]
        s_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(r['name'])}</b></td>"
            f"<td>{r['all_cnt']}<div class='sub'>盲{r['oos_cnt']}·均{r['avg_days']}日</div></td>"
            f"<td class='{'up' if r['is_avg'] > 0 else 'dn'}'>{r['is_avg']:+.2f}%</td>"
            f"<td><b>{r['oos_win']}%</b><div class='sub'>{r['pos_all']}/12正</div></td>"
            f"<td class='{'up' if r['oos_avg'] > 0 else 'dn'}'><b>{r['oos_avg']:+.2f}%</b></td>"
            f"<td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b><div class='sub'>年化{f['cagr']:+.1f}%</div></td>"
            f"<td class='dn'><b>-{f['dd']:.2f}%</b><div class='sub'>水下{f['uw_days']}日</div></td>"
            f"<td><b>{f['calmar']}</b><div class='sub'>夏普{f['sharpe']}·盲{o['ret']:+.1f}%</div></td></tr>"
        )

    pf_rows = []
    for sc in rep["dd_battle"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " / ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        pf_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(sc['name'])}</b><div class='sub'>{esc(yr_s)}</div></td>"
            f"<td>{f['trades']}<div class='sub'>胜{f['win']}%·仓{f['avg_exp']}%</div></td>"
            f"<td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b><div class='sub'>年化{f['cagr']:+.1f}%</div></td>"
            f"<td class='dn'><b>-{f['dd']:.2f}%</b><div class='sub'>月差{f['max_m_loss']:+.1f}%</div></td>"
            f"<td><b>{f['calmar']}</b><div class='sub'>夏普{f['sharpe']}·水下{f['uw_days']}日</div></td>"
            f"<td class='{'up' if o['ret'] > 0 else 'dn'}'><b>{o['ret']:+.1f}%</b><div class='sub'>年化{o['cagr']:+.1f}%</div></td>"
            f"<td class='dn'><b>-{o['dd']:.2f}%</b></td></tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
  <meta http-equiv="Pragma" content="no-cache">
  <meta http-equiv="Expires" content="0">
  <title>⚡ V2.0-R7 纯超短 × 极致低回撤与风险平价压测</title>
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
    .tbox {{ overflow-x: auto; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; margin-bottom: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 920px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>⚡ Alpha Factory V2.0-R7 纯超短(T+1/T+2) × 极致低回撤压测（20人委员会）</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看6年第1批总榜</a>
    </div>
    <div style="margin:6px 0 10px 0;padding:8px 12px;border-radius:10px;background:rgba(250,204,21,0.14);border:1.5px solid #facc15;color:#fef08a;font-size:13.5px;font-weight:800;">
      🕒 本次测试生成时间：{esc(rep["generated_at"])}（北京时间） ｜ 版本：V2.0-R7 纯超短 × 极致低回撤
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R7）</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制 V2.0-R7 成绩单！粘贴发给20人委员会即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>

    <h2>🏆 二、极致低回撤 & 纯超短组合 6年真盯市大决战</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>组合风控与超短架构（小字为2020~2026精确逐年收益）</th><th>笔/胜/均仓</th><th>全累计/年化</th><th>真回撤/月差</th><th>卡玛/夏普/水下</th><th>盲累计/年化</th><th>盲回撤</th></tr></thead>
        <tbody>{"".join(pf_rows)}</tbody>
      </table>
    </div>

    <h2>⚡ 一、纯超短周期改造单核横评（零选股参数变动）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>单核与持股周期</th><th>全/盲笔/均持</th><th>训期均益</th><th>盲胜/12半年度</th><th>盲测均益</th><th>4槽全累计/年化</th><th>真回撤/水下日</th><th>卡玛/夏普/盲</th></tr></thead>
        <tbody>{"".join(s_rows)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R7）"; }}, 3500); }} showCopyToast("✅ 已复制 V2.0-R7 成绩单！切回聊天框粘贴发给我即可。"); }};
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
    print(f"⚡ 启动 V2.0-R7 纯超短(T+1/T+2) × 极致低回撤与风险平价压测（{DAYS}日，自动命中本周6年缓存）...", flush=True)
    af.DAYS = DAYS
    dataset = af.load_or_download_dataset()
    stocks = dataset["stocks"]
    if len(stocks) < 100:
        print("❌ 有效股票不足，退出。", flush=True)
        return

    sh_reg = af._build_index_regime(dataset["sh"])
    t1 = time.time()
    day_stat = {}
    all_events = []
    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_r7_extract, stocks, chunksize=40):
            if res is None:
                continue
            code, d_meta, evs = res
            all_events.extend(evs)
            for d, is_up, is_dt in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0])
                st[0] += 1; st[1] += is_up; st[2] += is_dt

    print(f"⚙️ 6年 F05/F01/F07 事件提取完成（耗时 {time.time() - t1:.1f}s，事件 {len(all_events)} 条）", flush=True)

    raw_valid_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(stocks) * 0.30))
    all_dates = raw_valid_dates[70:] if len(raw_valid_dates) > 350 else raw_valid_dates
    eval_set = set(all_dates)

    mkt_day = {}
    up_hist = []
    for d in raw_valid_dates:
        tot, up, dt_c = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3_up = sum(up_hist[-3:]) / len(up_hist[-3:])
        sh_m = sh_reg.get(d, {})
        mkt_day[d] = {
            "sh_bull20": sh_m.get("bull20", True),
            "sh_ma60_safe": sh_m.get("ma60_safe", True),
            "up_r": up_r, "ma3_up": ma3_up, "dt_cnt": dt_c,
            "is_fri": (datetime.date.fromisoformat(d).weekday() == 4),
            "is_rep_mine": _is_report_mine_date(d),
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

    def _gate(need_ma60=False, avoid_report=False):
        def _fn(d):
            m = mkt_day.get(d)
            if not m or (not m["sh_bull20"]):
                return False
            if not (m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])):
                return False
            if need_ma60 and (not m["sh_ma60_safe"]):
                return False
            if avoid_report and m["is_rep_mine"]:
                return False
            return True
        return _fn

    evs_f05 = [e for e in all_events if e["strat"] == "F05" and e["date"] in eval_set]
    evs_f01 = [e for e in all_events if e["strat"] == "F01" and e["date"] in eval_set]
    evs_f07 = [e for e in all_events if e["strat"] == "F07" and e["date"] in eval_set]

    g_b0 = _gate(False, False)
    g_b0_rep = _gate(False, True)
    g_m60 = _gate(True, False)
    flt_mv30 = lambda e: e["mv_hist"] >= 30.0

    def _pack_s(name, evs, gfn, em, xm, flt=None, p50=False):
        res = build_trades_r7(evs, gfn, em, xm, split_date, slice12, ev_filter=flt, priority_mv50=p50)
        mtm_f = simulate_mtm_r7({"S": res["trades"]}, {"S": 4}, {"S": 0.25}, all_dates, start_date=None, f05_priority_mv50=False)
        mtm_o = simulate_mtm_r7({"S": res["trades"]}, {"S": 4}, {"S": 0.25}, all_dates, start_date=split_date, f05_priority_mv50=False)
        return {
            "name": name, "all_cnt": res["all"]["cnt"], "oos_cnt": res["oos"]["cnt"], "avg_days": res["avg_days"],
            "is_avg": res["is"]["avg"], "oos_win": res["oos"]["win"], "oos_avg": res["oos"]["avg"],
            "pos_all": res["pos_all"], "pos_oos": res["pos_oos"],
            "mtm_full": mtm_f, "mtm_oos": mtm_o, "trades": res["trades"],
        }

    # 1) 纯超短周期改造单核横评
    single_ultra = [
        _pack_s("F05(≥30亿·避雷) · 原版卖7(T+5)",                     evs_f05, g_b0_rep, "M2_DIP15",   "X1_T5_SELL7", flt_mv30, True),
        _pack_s("F05(≥30亿·避雷) · 纯超短T+2(-4.5%损/+4.5%盈/T+2清)", evs_f05, g_b0_rep, "M2_DIP15",   "XS_T2_TP45",  flt_mv30, True),
        _pack_s("F05(≥30亿·避雷) · 极速T+1(-4.0%损/+3.5%盈/T+1清)",   evs_f05, g_b0_rep, "M2_DIP15",   "XS_T1_TP35",  flt_mv30, True),
        _pack_s("F01(T0尾盘14:45) · 原版波段X3(T+20·破MA10)",         evs_f01, g_m60,    "M1_T0_CLOSE","X3_T20_MA10", None,     False),
        _pack_s("F01(T0尾盘14:45) · 加T+6时间止损(砍假突破僵尸单)",    evs_f01, g_m60,    "M1_T0_CLOSE","X3_TIME6",    None,     False),
        _pack_s("F01(T0尾盘14:45) · 纯超短T+2(-4.5%损/+4.5%盈/T+2清)",evs_f01, g_m60,    "M1_T0_CLOSE","XS_T2_TP45",  None,     False),
        _pack_s("F01(T0尾盘14:45) · 极速T+1(-4.0%损/+3.5%盈/明收盘清)",evs_f01, g_m60,   "M1_T0_CLOSE","XS_T1_TP35",  None,     False),
        _pack_s("F07(低相关冰点) · 次日突破+1.5% · T+3快刀",           evs_f07, g_b0,     "M4_BREAK15", "X5_T3_TP45",  None,     False),
        _pack_s("F07(低相关冰点) · T0尾盘14:45直买 · 极速T+1",         evs_f07, g_b0,     "M1_T0_CLOSE","XS_T1_TP35",  None,     False),
    ]

    tr_f05_orig = single_ultra[0]["trades"]
    tr_f05_t2   = single_ultra[1]["trades"]
    tr_f05_t1   = single_ultra[2]["trades"]
    tr_f01_orig = single_ultra[3]["trades"]
    tr_f01_tm6  = single_ultra[4]["trades"]
    tr_f01_t2   = single_ultra[5]["trades"]
    tr_f01_t1   = single_ultra[6]["trades"]
    tr_f07_t3   = single_ultra[7]["trades"]
    tr_f07_t1   = single_ultra[8]["trades"]

    # 2) 13 组极致降回撤与纯超短组合大决战
    battle_specs = [
        ("基线G · 融合G原版：F05(2×25%) + F01原波段(2×25%)",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.25}, 0.0, 0.0, False, 0.0),
        ("降回撤① 风险平价配权(零改规则)：F05(2×25%) + F01砍半(2×12.5%)",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.125}, 0.0, 0.0, False, 0.0),
        ("降回撤② 单笔亏损锁死≤0.75%护盾：F05(2×16.7%) + F01(2×12.5%)",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.167, "F01": 0.125}, 0.0, 0.0, False, 0.0),
        ("降回撤③ 风险平价 + F01加T+6时间止损：F05(2×25%) + F01_TM6(2×12.5%)",
         {"F05": tr_f05_orig, "F01": tr_f01_tm6},  {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.125}, 0.0, 0.0, False, 0.0),
        ("纯超短④ 早尾双窗T+2快刀：F05_T2(2×25%) + F01尾盘_T2(2×15%)",
         {"F05": tr_f05_t2,   "F01": tr_f01_t2},   {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.15}, 0.0, 0.0, False, 0.0),
        ("纯超短⑤ 早尾双窗极速T+1：F05_T1(2×25%) + F01尾盘_T1(2×15%)",
         {"F05": tr_f05_t1,   "F01": tr_f01_t1},   {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.15}, 0.0, 0.0, False, 0.0),
        ("纯超短⑥ 混合快刀：F05原卖7(2×25%) + F01尾盘改T+2超短(2×15%)",
         {"F05": tr_f05_orig, "F01": tr_f01_t2},   {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.15}, 0.0, 0.0, False, 0.0),
        ("纯超短⑦ 全尾盘单窗对照(14:45买·次日卖)：F01_T1(2×20%) + F07_T1(2×20%)",
         {"F01": tr_f01_t1,   "F07": tr_f07_t1},   {"F01": 2, "F07": 2}, {"F01": 0.20, "F07": 0.20}, 0.0, 0.0, False, 0.0),
        ("风控⑧ 降回撤① + 净值-5%自动刹车(暂停F01，站回净值MA20恢复)",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.125}, 0.0, 5.0, False, 0.0),
        ("风控⑨ 降回撤① + 上证破MA60弱势期F05自动降半仓(12.5%)",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.125}, 0.0, 0.0, True, 0.0),
        ("三核超稳⑩ 请回F07低波三核：F05(2×20%) + F01(2×12.5%) + F07_T3(1×15%)",
         {"F05": tr_f05_orig, "F01": tr_f01_orig, "F07": tr_f07_t3}, {"F05": 2, "F01": 2, "F07": 1}, {"F05": 0.20, "F01": 0.125, "F07": 0.15}, 0.0, 0.0, False, 0.0),
        ("三核纯超短⑪ 全快刀三核：F05原卖7(2×20%) + F01_T2(2×15%) + F07_T3(1×15%)",
         {"F05": tr_f05_orig, "F01": tr_f01_t2,   "F07": tr_f07_t3}, {"F05": 2, "F01": 2, "F07": 1}, {"F05": 0.20, "F01": 0.15, "F07": 0.15}, 0.0, 0.0, False, 0.0),
        ("真实底仓⑫ 降回撤①(风险平价) + 闲置现金1.8%逆回购底仓还原",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.125}, 0.0, 0.0, False, 0.018),
        ("压测① 降回撤①(风险平价) · 0.45%双倍滑点压测",
         {"F05": tr_f05_orig, "F01": tr_f01_orig}, {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.125}, 0.20, 0.0, False, 0.0),
        ("压测② 纯超短⑥(F05卖7+F01改T+2) · 0.45%双倍滑点压测",
         {"F05": tr_f05_orig, "F01": tr_f01_t2},   {"F05": 2, "F01": 2}, {"F05": 0.25, "F01": 0.15}, 0.20, 0.0, False, 0.0),
    ]

    dd_battle = []
    for name, cmap, q, w, slip, brk, whalf, crate in battle_specs:
        dd_battle.append({
            "name": name,
            "full": simulate_mtm_r7(cmap, q, w, all_dates, start_date=None, extra_slip_pct=slip, dd_brake_pct=brk, mkt_day=mkt_day, weak_ma60_half=whalf, cash_annual_rate=crate),
            "oos":  simulate_mtm_r7(cmap, q, w, all_dates, start_date=split_date, extra_slip_pct=slip, dd_brake_pct=brk, mkt_day=mkt_day, weak_ma60_half=whalf, cash_annual_rate=crate),
        })

    for x in single_ultra:
        x.pop("trades", None)

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "single_ultra": single_ultra,
        "dd_battle": dd_battle,
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html_r7(rep)
    print(f"⚡ V2.0-R7 纯超短×极致低回撤压测完成（耗时 {time.time() - t0:.1f}s）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()
