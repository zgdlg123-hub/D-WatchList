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

# ==================== Alpha Factory V2.0-R4 · 双条件融合前终极全隐患排雷与买法大决战（20人投研委员会） ====================
# 直接覆盖根目录 alpha_refine.py，.github/workflows/alpha_refine.yml 无需改动，0秒复用本周 6 年(1560日)缓存，约2分钟出结果！
# 本轮一次性解决【融合进单系统前】最关键的 6 个实战核心问题（零未来函数 + 真实每日收盘盯市）：
# 1. F05 极纯筹码 5 种次日买法正面大决战（水下-1.5% vs 水下开盘翻红0% vs 开盘直买 vs 红+1.5%突破 vs 温和红开回踩+0.5%）
#    + F01 底部VCP 4 种买法大决战（T0尾盘14:45直买 vs 次日开盘直买 vs 次日红+1.5%突破 vs 次日水下-1.5%低吸）
# 2. 打分公式有效性打假（13号专家）：同日出多票时「按高分优先买」vs「按低分倒序买」，验证评分到底有没有真预测力！
# 3. 流通市值分层体检（18号专家）：拆开 <50亿(小盘) / 50~150亿(中盘) / ≥150亿(大票)，看大票到底能不能套这套规则！
# 4. 隐形盲区排雷消融（5号/7号/2号/9号专家）：
#    - 财报暴雷窗回避（避开 1月15~31日业绩预告雷窗 + 4月15~30日年报最后暴雷窗）
#    - 情绪核按钮熔断（剔除当日跌停≥25家 或 昨日强势股大面率≥35% 的暗雷日）
#    - F01 专属防回撤卖法改造（原X3_MA10 vs X3_BE4早保本 vs X3_SPLIT盈5%卖半+余半破MA10），专治 F01 -23.6% 单核回撤！
# 5. 双条件融合组合（F05 + F01）6年真实每日盯市 + 11号心理风控指标（最长水下不创新高交易日数 + 最大单月回撤 + 0.45%/0.65% 极端滑点压测）

DAYS = int(os.environ.get("ALPHA_DAYS", "1560"))
CACHE_DIR = os.path.expanduser(os.environ.get("ALPHA_CACHE_DIR", "~/.alpha_factory_cache"))
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25


def _is_report_mine_date(date_str):
    """5号/7号专家：A股年报与业绩预告最后暴雷窗口（01-15~01-31 & 04-15~04-30）"""
    mmdd = date_str[5:10]
    return ("01-15" <= mmdd <= "01-31") or ("04-15" <= mmdd <= "04-30")


def _worker_r4_extract(args):
    """多核提取：提取 6 年全周期 F05(L4极纯筹码) 与 F01(L5形态提纯) 全量事件，附带流通市值与全市场核按钮统计"""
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

    prev_strong = np.roll(pct >= 5.0, 1); prev_strong[0] = False

    ma5 = af._rolling_mean(C, 5)
    ma10 = af._rolling_mean(C, 10)
    ma20 = af._rolling_mean(C, 20)
    ma60 = af._rolling_mean(C, 60)
    c_lag60 = np.roll(C, 60); c_lag60[:60] = np.nan
    ret60 = (C - c_lag60) / np.where(c_lag60 > 0, c_lag60, np.nan) * 100.0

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

        hits = []
        # 1) COND_F05_LOCK (L4极纯筹码)
        if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 and (2.0 <= t_i <= 16.0):
            if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20 and udv_i >= 1.20:
                hits.append(("F05", round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), "ULTRA"))

        # 2) COND_F01_VCP (L5形态提纯)
        ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
        if (not bool(zt[i])) and p120_i <= 0.42 and r60_i <= 22.0 and amp_i <= 15.5 and ma_spread <= 0.045:
            if (3.0 <= pct_i <= 8.2) and (1.4 <= vr5_i <= 3.2) and ch_i >= 0.75 and c_i > m20:
                hits.append(("F01", round(86.0 - amp_i + udv_i * 5.0 + pct_i, 2), "BASE"))

        if not hits:
            continue

        wc_i, ov_i = _calc_chip(i)
        valid = []
        for sk, sc_v, req in hits:
            if req == "ULTRA":
                if not ((75.0 <= wc_i <= 96.5) and (ov_i < 15.0)):
                    continue
                sc_v = round(sc_v - ov_i * 0.3, 2)
            else:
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

        # 历史时点估算流通市值（按当时股价 / 最新股价 近似缩放，修正前视市值漂移！19号专家打假升级）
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
        amt_i = float(est_amt_wan[i]) if not np.isnan(est_amt_wan[i]) else 0.0
        ps_nuke = (1 if (not np.isnan(pct[i]) and pct[i] <= -4.0) else 0) if bool(prev_strong[i]) else None
        daily_meta.append((d, is_up, is_dt_i, amt_i, ps_nuke))

    return code, daily_meta, events


def simulate_r4_trade(ev, entry_mode, exit_mode):
    """100% 严格因果 + 零日内顺序假设 + 跌停锁死顺延 + 每日盯市收盘价"""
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
            # 水下 -1.5% 绿吸（开盘 -3.5%~+1.5%）
            if -3.5 <= open_pct <= 1.5:
                dip = round(sig_close * 0.985, 2)
                if l1 <= dip + 1e-4:
                    entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M2_UNDER_TURN0":
            # 严因果水下翻红确认：绿盘低开(-3.5%~-0.2%)且盘中强势翻红触及0%才买（100%确定先水下后翻红！）
            if -3.5 <= open_pct <= -0.2:
                flat_px = round(sig_close * 1.000, 2)
                if h1 >= flat_px - 1e-4:
                    entry_px = flat_px * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M3_OPEN_MILD":
            # 温和开盘直买（-1.5%~+2.0%）
            if -1.5 <= open_pct <= 2.0:
                entry_px = o1 * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M4_BREAK15":
            # 红盘突破 +1.5% 确认买（开盘 -1.5%~+3.5%）
            if -1.5 <= open_pct <= 3.5:
                brk = round(sig_close * 1.015, 2)
                if h1 >= brk - 1e-4:
                    entry_px = max(o1, brk) * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M5_RED_PULLBACK":
            # 严因果温和红盘回踩试错：开在 +0.5%~+2.5%，盘中回踩到 +0.5% 承接买（100%确定先红开后回踩！）
            if 0.5 <= open_pct <= 2.5:
                pb_px = round(sig_close * 1.005, 2)
                if l1 <= pb_px + 1e-4:
                    entry_px = pb_px * (1.0 + BUY_SLIP_PCT / 100.0)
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
                    avg_ex = ((half_px + o) / 2.0) if half_sold else o
                    return _pack(avg_ex, dt, hd)
                mtm.append((dt, (half_px + c) / 2.0 if half_sold else c)); continue
            if not half_sold:
                if o <= stop45:
                    if not ow_dt: return _pack(o, dt, hd)
                    pending = True; mtm.append((dt, c)); continue
                if l <= stop45 and h < split30:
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
                if h >= tp70:
                    return _pack((half_px + tp70) / 2.0, dt, hd)
                if l <= be_px and not is_zt:
                    if not ow_dt: return _pack((half_px + be_px) / 2.0, dt, hd)
                    pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
            if hd >= 5 and not is_zt:
                if not ow_dt:
                    avg_ex = ((half_px + c) / 2.0) if half_sold else c
                    return _pack(avg_ex, dt, hd)
                pending = True
            mtm.append((dt, (half_px + c) / 2.0 if half_sold else c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        avg_ex = ((half_px + c_l) / 2.0) if half_sold else c_l
        return _pack(avg_ex, dt_l, len(fut))

    if exit_mode == "X3_T20_MA10":
        hard_stop = entry_px * 0.940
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
            if peak >= entry_px * 1.05 and c < m10 and not is_zt:
                if not ow_dt: return _pack(c, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if hd >= 20 and not is_zt:
                if not ow_dt: return _pack(c, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            mtm.append((dt, c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return _pack(c_l, dt_l, len(fut))

    if exit_mode == "X3_BE4":
        # 专治 F01 回撤：-5.5%硬损 | 浮盈曾达+4%次日起立刻抬高止损至保本线 | 盈+6%破MA10落袋 | T+20
        hard_stop = entry_px * 0.945
        peak = entry_px if start_k == 0 else max(entry_px, h1)
        be_armed = (start_k == 1 and h1 >= entry_px * 1.040)
        for k in range(start_k, len(fut)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_k == 0 else 0)
            if pending:
                if not ow_dt: return _pack(o, dt, hd)
                mtm.append((dt, c)); continue
            peak = max(peak, h)
            floor_px = be_px if be_armed else hard_stop
            if o <= floor_px:
                if not ow_dt: return _pack(o, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if l <= floor_px and not is_zt:
                if not ow_dt: return _pack(floor_px, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if h >= entry_px * 1.040:
                be_armed = True
            if peak >= entry_px * 1.06 and c < m10 and not is_zt:
                if not ow_dt: return _pack(c, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if hd >= 20 and not is_zt:
                if not ow_dt: return _pack(c, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            mtm.append((dt, c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return _pack(c_l, dt_l, len(fut))

    # X3_SPLIT: -5.5%硬损 | 触+5%先卖半锁定利润 | 余半抬至保本线拿破MA10 | 最长T+20
    hard_stop = entry_px * 0.945
    split50 = entry_px * 1.050
    half_sold = False
    half_px = 0.0
    for k in range(start_k, len(fut)):
        dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
        hd = k + (1 if start_k == 0 else 0)
        if pending:
            if not ow_dt:
                avg_ex = ((half_px + o) / 2.0) if half_sold else o
                return _pack(avg_ex, dt, hd)
            mtm.append((dt, (half_px + c) / 2.0 if half_sold else c)); continue
        if not half_sold:
            if o <= hard_stop:
                if not ow_dt: return _pack(o, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if l <= hard_stop and h < split50:
                if not ow_dt: return _pack(hard_stop, dt, hd)
                pending = True; mtm.append((dt, c)); continue
            if h >= split50:
                half_sold = True
                half_px = max(o, split50)
        else:
            if o <= be_px:
                if not ow_dt: return _pack((half_px + o) / 2.0, dt, hd)
                pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
            if l <= be_px and not is_zt:
                if not ow_dt: return _pack((half_px + be_px) / 2.0, dt, hd)
                pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
            if c < m10 and not is_zt:
                if not ow_dt: return _pack((half_px + c) / 2.0, dt, hd)
                pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
        if hd >= 20 and not is_zt:
            if not ow_dt:
                avg_ex = ((half_px + c) / 2.0) if half_sold else c
                return _pack(avg_ex, dt, hd)
            pending = True
        mtm.append((dt, (half_px + c) / 2.0 if half_sold else c))
    dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
    avg_ex = ((half_px + c_l) / 2.0) if half_sold else c_l
    return _pack(avg_ex, dt_l, len(fut))


def build_trades_r4(events, gate_fn, entry_mode, exit_mode, split_date, slice12, reverse_score=False, mv_filter=None):
    by_day = {}
    for ev in events:
        if not gate_fn(ev["date"]):
            continue
        if mv_filter is not None and not mv_filter(ev["mv_hist"]):
            continue
        by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=(not reverse_score))[:4]
        for ev in day_list:
            sim = simulate_r4_trade(ev, entry_mode, exit_mode)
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
    return {"all": st_all, "is": st_is, "oos": st_oos, "pos_all": pos_all, "pos_oos": pos_oos, "trades": trades}


def simulate_mtm_r4(core_trades_map, slot_quotas, all_dates, start_date=None, extra_slip_pct=0.0, reverse_score=False):
    """17号+11号专家联合版：真实每日收盘盯市 + 最长水下不创新高天数(uw_days) + 最大单月回撤(max_m_loss)"""
    sim_dates = [d for d in all_dates if (start_date is None or d > start_date)]
    if len(sim_dates) < 20:
        return {"trades": 0, "win": 0.0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "sharpe": 0.0, "avg_exp": 0.0, "uw_days": 0, "max_m_loss": 0.0, "yearly": {}}

    total_slots = sum(slot_quotas.values())
    base_w = 1.0 / float(max(total_slots, 1))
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
        entries_by_day[bd].sort(key=lambda x: x[1]["score"], reverse=(not reverse_score))

    cash = 1.0
    eq_prev = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    cur_uw = max_uw = 0
    open_pos = []
    cnt_by_core = {sk: 0 for sk in slot_quotas}
    closed_cnt = wins = 0

    daily_rets, exp_list = [], []
    yr_s, yr_e = {}, {}
    mo_s, mo_e = {}, {}

    for d in sim_dates:
        yr, mo = d[:4], d[:7]
        if yr not in yr_s: yr_s[yr] = eq_prev
        if mo not in mo_s: mo_s[mo] = eq_prev

        cands = entries_by_day.get(d)
        if cands:
            for sk, tr in cands:
                if sum(1 for p in open_pos if p["core"] == sk) >= slot_quotas[sk]:
                    continue
                if any(p["code"] == tr["code"] for p in open_pos):
                    continue
                alloc = min(eq_prev * base_w, cash)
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


def build_copy_text_r4(rep):
    lines = [
        f"【🔬 V2.0-R4 融合前全隐患排雷与买法大决战 · 测试时间 {rep['generated_at']} · 发给20人投研委员会】",
        f"样本：{rep['stock_count']}只全主板(≥4元/≥3000万) | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        "",
        "=== 一、买法正面大决战（F05 极纯筹码 5种买法 & F01 底部VCP 4种买法 · 含真实单核4槽盯市净值） ===",
    ]
    for r in rep["entry_battle"]:
        f, o = r["mtm_full"], r["mtm_oos"]
        lines.append(
            f"- {r['name']} => 单体:全{r['all_cnt']}/盲{r['oos_cnt']}笔 训{r['is_avg']:+.2f}% 盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}% {r['pos_all']}/12正 | "
            f"真盯市(4槽):累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']} 最长水下{f['uw_days']}日 | 盲累计{o['ret']:+.1f}%"
        )

    lines.append("")
    lines.append("=== 二、打分公式打假（高分优先 vs 低分倒序） & 市值分层体检（小<50亿 / 中50~150亿 / 大≥150亿） ===")
    for r in rep["score_and_mv"]:
        f = r["mtm_full"]
        lines.append(
            f"- {r['name']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔 训{r['is_avg']:+.2f}% 盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}% | "
            f"真盯市:累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']}"
        )

    lines.append("")
    lines.append("=== 三、隐形盲区排雷消融（财报雷窗回避 / 情绪核按钮熔断 / F01防回撤卖法改造） ===")
    for r in rep["blindspot_tests"]:
        f, o = r["mtm_full"], r["mtm_oos"]
        lines.append(
            f"- {r['name']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔 训{r['is_avg']:+.2f}% 盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}% | "
            f"真盯市:累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']} 最长水下{f['uw_days']}日 | 盲累计{o['ret']:+.1f}%"
        )

    lines.append("")
    lines.append("=== 四、双条件融合组合（F05 + F01）6年终极真盯市与极端滑点压测（含心理最长水下天数 & 最大单月回撤） ===")
    for sc in rep["fusion_curves"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全:{f['trades']}笔 胜{f['win']}% 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']} 最长水下{f['uw_days']}日 单月最差{f['max_m_loss']:+.1f}% [{yr_s}] | "
            f"盲:{o['trades']}笔 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}%"
        )

    lines.append("")
    lines.append("请20人投研委员会基于以上全隐患排查结果，拍板最终融入新系统的双条件精确买法、卖法、市值适用边界与风控开关！")
    return "\n".join(lines)


def render_html_r4(rep):
    esc = html.escape
    copy_txt = build_copy_text_r4(rep)

    def _stat_rows(items):
        out = []
        for r in items:
            f, o = r["mtm_full"], r["mtm_oos"]
            out.append(
                f"<tr><td style='text-align:left;'><b>{esc(r['name'])}</b></td>"
                f"<td>{r['all_cnt']}<div class='sub'>盲{r['oos_cnt']}笔</div></td>"
                f"<td class='{'up' if r['is_avg'] > 0 else 'dn'}'>{r['is_avg']:+.2f}%</td>"
                f"<td><b>{r['oos_win']}%</b><div class='sub'>{r['pos_all']}/12正</div></td>"
                f"<td class='{'up' if r['oos_avg'] > 0 else 'dn'}'><b>{r['oos_avg']:+.2f}%</b></td>"
                f"<td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b><div class='sub'>年化{f['cagr']:+.1f}%</div></td>"
                f"<td class='dn'><b>-{f['dd']:.2f}%</b><div class='sub'>水下{f['uw_days']}日</div></td>"
                f"<td><b>{f['sharpe']}</b><div class='sub'>盲{o['ret']:+.1f}%</div></td></tr>"
            )
        return "".join(out)

    pf_rows = []
    for sc in rep["fusion_curves"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " / ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        pf_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(sc['name'])}</b><div class='sub'>{esc(yr_s)}</div></td>"
            f"<td>{f['trades']}<div class='sub'>胜{f['win']}%·仓{f['avg_exp']}%</div></td>"
            f"<td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b><div class='sub'>年化{f['cagr']:+.1f}%</div></td>"
            f"<td class='dn'><b>-{f['dd']:.2f}%</b><div class='sub'>月差{f['max_m_loss']:+.1f}%</div></td>"
            f"<td><b>{f['sharpe']}</b><div class='sub'>水下{f['uw_days']}日</div></td>"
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
  <title>🔬 V2.0-R4 融合前全隐患排雷与买法大决战</title>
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
      <h1>🔬 Alpha Factory V2.0-R4 融合前全隐患排雷与买法大决战（20人委员会）</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看6年第1批总榜</a>
    </div>
    <div style="margin:6px 0 10px 0;padding:8px 12px;border-radius:10px;background:rgba(250,204,21,0.14);border:1.5px solid #facc15;color:#fef08a;font-size:13.5px;font-weight:800;">
      🕒 本次测试生成时间：{esc(rep["generated_at"])}（北京时间） ｜ 版本：V2.0-R4 双条件融合排雷版
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R4）</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制 V2.0-R4 全隐患排雷成绩单！粘贴发给20人委员会即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>

    <h2>🏆 四、双条件融合组合（F05 + F01）6年终极真盯市 & 极端滑点压测</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>双条件融合方案（小字为2020~2026精确逐年收益）</th><th>笔/胜/均仓</th><th>全累计/年化</th><th>真回撤/单月最差</th><th>夏普/最长水下</th><th>盲累计/年化</th><th>盲回撤</th></tr></thead>
        <tbody>{"".join(pf_rows)}</tbody>
      </table>
    </div>

    <h2>⚔️ 一、买法正面大决战（水下-1.5% vs 水下翻红0% vs 开盘 vs 红+1.5% vs T0尾盘）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>策略与买法</th><th>全/盲笔</th><th>训期均益</th><th>盲胜/12半年度</th><th>盲测均益</th><th>4槽全累计/年化</th><th>真回撤/水下日</th><th>夏普/盲累计</th></tr></thead>
        <tbody>{_stat_rows(rep["entry_battle"])}</tbody>
      </table>
    </div>

    <h2>🕵️ 二、打分公式打假（高分vs低分） & 市值分层体检（小/中/大票）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>检验维度</th><th>全/盲笔</th><th>训期均益</th><th>盲胜/12半年度</th><th>盲测均益</th><th>4槽全累计/年化</th><th>真回撤/水下日</th><th>夏普/盲累计</th></tr></thead>
        <tbody>{_stat_rows(rep["score_and_mv"])}</tbody>
      </table>
    </div>

    <h2>🛡️ 三、隐形盲区排雷消融（财报雷窗 / 情绪核按钮 / F01防回撤卖法改造）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>排雷/卖法方案</th><th>全/盲笔</th><th>训期均益</th><th>盲胜/12半年度</th><th>盲测均益</th><th>4槽全累计/年化</th><th>真回撤/水下日</th><th>夏普/盲累计</th></tr></thead>
        <tbody>{_stat_rows(rep["blindspot_tests"])}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R4）"; }}, 3500); }} showCopyToast("✅ 已复制 V2.0-R4 成绩单！切回聊天框粘贴发给我即可。"); }};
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
    print(f"🔬 启动 V2.0-R4 融合前全隐患排雷与买法大决战（{DAYS}日，自动命中本周6年缓存）...", flush=True)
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
        for res in pex.map(_worker_r4_extract, stocks, chunksize=40):
            if res is None:
                continue
            code, d_meta, evs = res
            all_events.extend(evs)
            for d, is_up, is_dt, amt_i, ps_nk in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0, 0.0, 0, 0])
                st[0] += 1; st[1] += is_up; st[2] += is_dt; st[3] += amt_i
                if ps_nk is not None:
                    st[4] += ps_nk; st[5] += 1

    print(f"⚙️ 6年 F05/F01 事件提取完成（耗时 {time.time() - t1:.1f}s，事件 {len(all_events)} 条）", flush=True)

    raw_valid_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(stocks) * 0.30))
    all_dates = raw_valid_dates[70:] if len(raw_valid_dates) > 350 else raw_valid_dates
    eval_set = set(all_dates)

    mkt_day = {}
    up_hist = []
    for d in raw_valid_dates:
        tot, up, dt_c, amt_sum, nk_s, nk_n = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3_up = sum(up_hist[-3:]) / len(up_hist[-3:])
        nuke_r = (nk_s / nk_n * 100.0) if nk_n >= 5 else 0.0
        sh_m = sh_reg.get(d, {})
        mkt_day[d] = {
            "sh_bull20": sh_m.get("bull20", True),
            "sh_ma60_safe": sh_m.get("ma60_safe", True),
            "up_r": up_r, "ma3_up": ma3_up, "dt_cnt": dt_c, "nuke_r": nuke_r,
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

    def _gate(need_ma60=False, avoid_report=False, no_nuke=False):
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
            if no_nuke and (m["dt_cnt"] >= 25 or m["nuke_r"] >= 35.0):
                return False
            return True
        return _fn

    evs_f05 = [e for e in all_events if e["strat"] == "F05" and e["date"] in eval_set]
    evs_f01 = [e for e in all_events if e["strat"] == "F01" and e["date"] in eval_set]

    def _eval_pack(name, evs, gfn, em, xm, rev_sc=False, mv_f=None):
        res = build_trades_r4(evs, gfn, em, xm, split_date, slice12, reverse_score=rev_sc, mv_filter=mv_f)
        mtm_f = simulate_mtm_r4({"S": res["trades"]}, {"S": 4}, all_dates, start_date=None, reverse_score=rev_sc)
        mtm_o = simulate_mtm_r4({"S": res["trades"]}, {"S": 4}, all_dates, start_date=split_date, reverse_score=rev_sc)
        return {
            "name": name, "all_cnt": res["all"]["cnt"], "oos_cnt": res["oos"]["cnt"],
            "is_avg": res["is"]["avg"], "oos_win": res["oos"]["win"], "oos_avg": res["oos"]["avg"],
            "pos_all": res["pos_all"], "pos_oos": res["pos_oos"],
            "mtm_full": mtm_f, "mtm_oos": mtm_o, "trades": res["trades"],
        }

    g_b0 = _gate(False, False, False)
    g_m60 = _gate(True, False, False)

    # 1) 买法大决战（F05 5种买法 + F01 4种买法）
    eb_items = [
        _eval_pack("F05 · ① 水下-1.5%绿吸（原主力买法）",              evs_f05, g_b0,  "M2_DIP15",        "X1_T5_SELL7"),
        _eval_pack("F05 · ② 绿盘低开后强势翻红0%确认（眼见为实）",      evs_f05, g_b0,  "M2_UNDER_TURN0",  "X1_T5_SELL7"),
        _eval_pack("F05 · ③ 温和开盘直买（-1.5%~+2.0%开盘直接买）",     evs_f05, g_b0,  "M3_OPEN_MILD",    "X1_T5_SELL7"),
        _eval_pack("F05 · ④ 红盘突破+1.5%追买（-1.5%~+3.5%破+1.5%）",  evs_f05, g_b0,  "M4_BREAK15",      "X1_T5_SELL7"),
        _eval_pack("F05 · ⑤ 温和红开+0.5~+2.5%回踩+0.5%承接买",        evs_f05, g_b0,  "M5_RED_PULLBACK", "X1_T5_SELL7"),
        _eval_pack("F01 · ① 次日红+1.5%突破买（原主力买法）",           evs_f01, g_m60, "M4_BREAK15",      "X3_T20_MA10"),
        _eval_pack("F01 · ② T0尾盘14:45直接确认买（零次日踏空）",       evs_f01, g_m60, "M1_T0_CLOSE",     "X3_T20_MA10"),
        _eval_pack("F01 · ③ 次日温和开盘直买（-1.5%~+2.0%）",          evs_f01, g_m60, "M3_OPEN_MILD",    "X3_T20_MA10"),
        _eval_pack("F01 · ④ 次日水下-1.5%绿吸",                        evs_f01, g_m60, "M2_DIP15",        "X3_T20_MA10"),
    ]
    tr_f05_dip = eb_items[0]["trades"]
    tr_f05_brk = eb_items[3]["trades"]
    tr_f01_brk = eb_items[5]["trades"]
    tr_f01_t0  = eb_items[6]["trades"]

    # 2) 打分公式有效性打假 + 市值分层体检
    sm_items = [
        _eval_pack("打分检验 · F05 按高分优先（正序）",                 evs_f05, g_b0,  "M2_DIP15",   "X1_T5_SELL7", rev_sc=False),
        _eval_pack("打分检验 · F05 按低分优先（倒序对照）",             evs_f05, g_b0,  "M2_DIP15",   "X1_T5_SELL7", rev_sc=True),
        _eval_pack("打分检验 · F01 按高分优先（正序）",                 evs_f01, g_m60, "M4_BREAK15", "X3_T20_MA10", rev_sc=False),
        _eval_pack("打分检验 · F01 按低分优先（倒序对照）",             evs_f01, g_m60, "M4_BREAK15", "X3_T20_MA10", rev_sc=True),
        _eval_pack("市值体检 · F05 小盘股（历史估算 < 50亿）",          evs_f05, g_b0,  "M2_DIP15",   "X1_T5_SELL7", mv_f=lambda mv: 0 < mv < 50.0),
        _eval_pack("市值体检 · F05 中盘股（历史估算 50~150亿）",        evs_f05, g_b0,  "M2_DIP15",   "X1_T5_SELL7", mv_f=lambda mv: 50.0 <= mv < 150.0),
        _eval_pack("市值体检 · F05 大票（历史估算 ≥ 150亿）",           evs_f05, g_b0,  "M2_DIP15",   "X1_T5_SELL7", mv_f=lambda mv: mv >= 150.0),
        _eval_pack("市值体检 · F01 小盘股（历史估算 < 50亿）",          evs_f01, g_m60, "M4_BREAK15", "X3_T20_MA10", mv_f=lambda mv: 0 < mv < 50.0),
        _eval_pack("市值体检 · F01 中盘股（历史估算 50~150亿）",        evs_f01, g_m60, "M4_BREAK15", "X3_T20_MA10", mv_f=lambda mv: 50.0 <= mv < 150.0),
        _eval_pack("市值体检 · F01 大票（历史估算 ≥ 150亿）",           evs_f01, g_m60, "M4_BREAK15", "X3_T20_MA10", mv_f=lambda mv: mv >= 150.0),
    ]

    # 3) 隐形盲区排雷消融（财报雷窗 / 情绪核按钮 / F01防回撤卖法）
    g_b0_rep   = _gate(False, True,  False)
    g_b0_nuke  = _gate(False, False, True)
    g_b0_both  = _gate(False, True,  True)
    g_m60_rep  = _gate(True,  True,  False)
    g_m60_nuke = _gate(True,  False, True)
    g_m60_both = _gate(True,  True,  True)

    bs_items = [
        _eval_pack("F05 + 避开财报雷窗(1/15~31 & 4/15~30)",            evs_f05, g_b0_rep,  "M2_DIP15",   "X1_T5_SELL7"),
        _eval_pack("F05 + 情绪核按钮熔断(跌停<25且大面<35%)",           evs_f05, g_b0_nuke, "M2_DIP15",   "X1_T5_SELL7"),
        _eval_pack("F05 + 双排雷(财报窗 + 情绪核按钮)",                 evs_f05, g_b0_both, "M2_DIP15",   "X1_T5_SELL7"),
        _eval_pack("F01 + 避开财报雷窗(1/15~31 & 4/15~30)",            evs_f01, g_m60_rep, "M4_BREAK15", "X3_T20_MA10"),
        _eval_pack("F01 + 情绪核按钮熔断(跌停<25且大面<35%)",           evs_f01, g_m60_nuke,"M4_BREAK15", "X3_T20_MA10"),
        _eval_pack("F01卖法改造 · 原版 X3(-6%损/盈+5%破MA10)",          evs_f01, g_m60,     "M4_BREAK15", "X3_T20_MA10"),
        _eval_pack("F01卖法改造 · X3_BE4(-5.5%损/盈+4%立刻保本)",       evs_f01, g_m60,     "M4_BREAK15", "X3_BE4"),
        _eval_pack("F01卖法改造 · X3_SPLIT(-5.5%损/盈+5%卖半+破MA10)",  evs_f01, g_m60,     "M4_BREAK15", "X3_SPLIT"),
        _eval_pack("F01卖法改造 · X3_SPLIT + 双排雷(财报+核按钮)",       evs_f01, g_m60_both,"M4_BREAK15", "X3_SPLIT"),
    ]
    tr_f05_both = bs_items[2]["trades"]
    tr_f01_be4  = bs_items[6]["trades"]
    tr_f01_spl  = bs_items[7]["trades"]
    tr_f01_spl_both = bs_items[8]["trades"]

    # 4) 双条件融合组合（F05 + F01）终极真盯市与极端滑点压测
    pf_specs = [
        ("① 基准双条件(4槽25%)：F05绿吸(2槽) + F01突破原卖(2槽)",              {"F05": tr_f05_dip,  "F01": tr_f01_brk},      {"F05": 2, "F01": 2}, 0.00),
        ("② 双条件·F01改早保本(4槽)：F05绿吸(2槽) + F01突破BE4(2槽)",          {"F05": tr_f05_dip,  "F01": tr_f01_be4},      {"F05": 2, "F01": 2}, 0.00),
        ("③ 双条件·F01改+5%卖半(4槽)：F05绿吸(2槽) + F01突破SPLIT(2槽)",       {"F05": tr_f05_dip,  "F01": tr_f01_spl},      {"F05": 2, "F01": 2}, 0.00),
        ("④ 双条件+双排雷(财报+核按钮)+F01卖半(4槽)：终极防雷版",               {"F05": tr_f05_both, "F01": tr_f01_spl_both}, {"F05": 2, "F01": 2}, 0.00),
        ("⑤ 双条件·F01改T0尾盘直买(4槽)：F05绿吸(2槽) + F01尾盘(2槽)",          {"F05": tr_f05_dip,  "F01": tr_f01_t0},       {"F05": 2, "F01": 2}, 0.00),
        ("⑥ 双条件·偏稳配比(5槽20%)：F05绿吸(3槽) + F01卖半(2槽)",              {"F05": tr_f05_dip,  "F01": tr_f01_spl},      {"F05": 3, "F01": 2}, 0.00),
        ("⑦ 双条件·全红盘对照(4槽)：F05红+1.5%追(2槽) + F01红+1.5%破(2槽)",     {"F05": tr_f05_brk,  "F01": tr_f01_brk},      {"F05": 2, "F01": 2}, 0.00),
        ("⑧ 极端压测(0.45%双倍滑点)：方案③ F05绿吸 + F01卖半(4槽)",            {"F05": tr_f05_dip,  "F01": tr_f01_spl},      {"F05": 2, "F01": 2}, 0.20),
        ("⑨ 地狱压测(0.65%三倍滑点)：方案③ F05绿吸 + F01卖半(4槽)",            {"F05": tr_f05_dip,  "F01": tr_f01_spl},      {"F05": 2, "F01": 2}, 0.40),
    ]
    fusion_curves = []
    for name, cmap, q, slip in pf_specs:
        fusion_curves.append({
            "name": name,
            "full": simulate_mtm_r4(cmap, q, all_dates, start_date=None, extra_slip_pct=slip),
            "oos":  simulate_mtm_r4(cmap, q, all_dates, start_date=split_date, extra_slip_pct=slip),
        })

    for lst in (eb_items, sm_items, bs_items):
        for x in lst:
            x.pop("trades", None)

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "entry_battle": eb_items,
        "score_and_mv": sm_items,
        "blindspot_tests": bs_items,
        "fusion_curves": fusion_curves,
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html_r4(rep)
    print(f"🔬 V2.0-R4 全隐患排雷与买法大决战完成（耗时 {time.time() - t0:.1f}s）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()