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

# ==================== Alpha Factory V2.0 收官验真 · 因策施策 + 真实事件驱动每日盯市仿真（20人投研委员会） ====================
# 核心升级（直接覆盖根目录 alpha_refine.py，alpha_refine.yml 无需修改，0秒复用本周6年1560日行情缓存，~2分钟出结果）：
# 1. 彻底告别一刀切 L6，给 4 大 6 年优胜核心各自穿上【真命安全层 + 最优买法 + 专属牛熊线】：
#    - F05 锁筹真龙首板：L4极纯筹码(获利75~96.5% + 压顶<15% + UDV10>=1.20) + >=4元/3000万 + M2绿吸(-1.5%) + X1卖7·T+5
#    - F01 底部VCP起爆：L5形态提纯(基础筹码70~96.5%压顶<35% + 振幅<=15.5% + 量比1.4~3.2x + 光头>=0.75) + >=4元/3000万 + M4突破 + X3破10线
#    - F12 中大盘机构趋势：L2排雷盾(基础筹码 + >=4元/3000万 + 20日0跌停 + 10日0避雷针) + 【恢复 M3开盘直买】 + X3破10线
#    - F07 企稳冰点狙击：基准(RSI6<=24 & BIAS20<=-10.5) + >=4元/3000万(严禁加0跌停) + 对比收阳承接 + M4突破 + X5_T3 / X1卖7
# 2. 17号专家重塑【100% 严格事件驱动·每日盯市账户仿真器】：
#    - 按真实交易日逐日推进：开盘按可用现金与专属物理槽位锁仓买入 -> 到达真实 exit_date 才平仓回笼现金并更新连亏计数 -> 每日收盘按持仓真实收盘价盯市估值，计算真实最大回撤、真实年化、真实夏普比、平均仓位利用率与 2020~2026 逐年收益！
# 3. 19号专家统一加装幸存者防线（全核强制 >=4.0元 且日额 >=3000万），并叠加 0.45% 双倍滑点极端压测！

DAYS = int(os.environ.get("ALPHA_DAYS", "1560"))
CACHE_DIR = os.path.expanduser(os.environ.get("ALPHA_CACHE_DIR", "~/.alpha_factory_cache"))
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25


def _worker_tailored_extract(args):
    """多核向量化提取：精准捕获 F05 / F01 / F12 / F07 四大核心专属定制信号，并保留逐日收盘价供每日盯市估值"""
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
    bias20 = (C - ma20) / np.where(ma20 > 0, ma20, np.nan) * 100.0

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
        if c_i < 2.2 or np.isnan(pct[i]) or np.isnan(ma60[i]) or est_amt_wan[i] < 1500.0:
            continue

        # 19号专家防退市/流动底线标志（股价>=4元 & 日额>=3000万）
        liq_safe = (c_i >= 4.0) and (est_amt_wan[i] >= 3000.0)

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
        b20_i = float(bias20[i]) if not np.isnan(bias20[i]) else 0.0
        rsi6_i = float(rsi6[i])
        ma20_up = (not np.isnan(ma20_prev5[i])) and (m20 > float(ma20_prev5[i]))

        hits = []

        # 1) F05 锁筹真龙首板（真命安全层：L4极纯筹码 + 19号流动防线）
        if liq_safe and bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 and (2.0 <= t_i <= 16.0):
            if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20 and udv_i >= 1.20:
                hits.append(("F05_ZT1_LOCK", round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), False, "ULTRA_CHIP"))

        # 2) F01 底部VCP起爆（真命安全层：L5形态提纯 + 基础筹码真空 + 19号流动防线）
        ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
        if liq_safe and (not bool(zt[i])) and p120_i <= 0.42 and r60_i <= 22.0 and amp_i <= 15.5 and ma_spread <= 0.045:
            if (3.0 <= pct_i <= 8.2) and (1.4 <= vr5_i <= 3.2) and ch_i >= 0.75 and c_i > m20:
                hits.append(("F01_BOTTOM_VCP", round(86.0 - amp_i + udv_i * 5.0 + pct_i, 2), False, "BASE_CHIP"))

        # 3) F12 中大盘机构稳健趋势（真命安全层：L2排雷盾 + 基础筹码真空 + 19号流动防线 + 0跌停 + 0避雷针）
        if liq_safe and (dt_cnt20[i] == 0) and (needle_cnt10[i] == 0) and (not bool(zt[i])) and (float_mv >= 100.0):
            if (m10 > m20 > m60_v) and ma20_up and er_i >= 0.32 and udv_i >= 1.15:
                if (float(L[i]) <= m10 * 1.015) and (c_i >= m20 * 0.99) and (-2.5 <= pct_i <= 3.5) and (vr5_i <= 1.1):
                    hits.append(("F12_BIG_INST", round(84.0 + er_i * 25.0 + udv_i * 5.0, 2), True, "BASE_CHIP"))

        # 4) F07 企稳冰点狙击（真命安全层：严禁加0跌停！仅加 >=4元/3000万 流动防线；同步分流基准/收阳承接/放宽+10%）
        if liq_safe and (not bool(zt[i])) and (not bool(dt[i])) and float(pct[i - 1]) < 0 and pct_i >= -2.0:
            # 基准档 (RSI<=24, BIAS<=-10.5, ch>=0.60, vr5>=1.10)
            if rsi6_i <= 24.0 and b20_i <= -10.5 and ch_i >= 0.60 and vr5_i >= 1.10:
                hits.append(("F07_BASE", round(85.0 - b20_i + (24.0 - rsi6_i), 2), False, "NONE"))
                if pct_i >= 0.0 and ch_i >= 0.65:
                    hits.append(("F07_YANG", round(88.0 - b20_i + (24.0 - rsi6_i), 2), False, "NONE"))
            # 放宽+10% 扩样本收阳承接档 (RSI<=26.4, BIAS<=-9.45, 收阳+ch>=0.65)
            if rsi6_i <= 26.4 and b20_i <= -9.45 and pct_i >= 0.0 and ch_i >= 0.65 and vr5_i >= 1.05:
                hits.append(("F07_RELAX10_YANG", round(86.0 - b20_i + (26.4 - rsi6_i), 2), False, "NONE"))

        if not hits:
            continue

        wc_i, ov_i = _calc_chip(i)
        valid_hits = []
        for sk, sc_v, n_rps, chip_req in hits:
            if chip_req == "ULTRA_CHIP":
                if not ((75.0 <= wc_i <= 96.5) and (ov_i < 15.0)):
                    continue
                sc_v = round(sc_v - ov_i * 0.3, 2)
            elif chip_req == "BASE_CHIP":
                if not ((70.0 <= wc_i <= 96.5) and (ov_i < 35.0)):
                    continue
                sc_v = round(sc_v - ov_i * 0.25, 2)
            valid_hits.append((sk, sc_v, n_rps))

        if not valid_hits:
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

        for sk, sc_v, n_rps in valid_hits:
            events.append({
                "strat": sk, "code": code, "date": dates[i], "sig_close": round(c_i, 3),
                "score": sc_v, "need_rps": n_rps, "r60": round(r60_i, 2), "fut": fut,
            })

    daily_meta = []
    for i in range(60, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_dt_i = 1 if bool(dt[i]) else 0
        amt_i = float(est_amt_wan[i]) if not np.isnan(est_amt_wan[i]) else 0.0
        r60_v = float(ret60[i]) if not np.isnan(ret60[i]) else None
        daily_meta.append((d, is_up, is_dt_i, amt_i, r60_v))

    return code, daily_meta, events


def simulate_trade_with_mtm(ev, entry_mode, exit_mode):
    """严格因果 + A股T+1 + 跌停锁死顺延，并附带持仓期间逐日收盘价列表(mtm)供真实每日盯市估值"""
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

    if entry_px is None or entry_px <= 0:
        return None

    buy_date = d1
    be_px = entry_px * 1.002
    mtm = [(d1, c1)]  # T+1 买入当日收盘价

    def _pack(px, dt, hd):
        net = round((px - entry_px) / entry_px * 100.0 - FEE_PCT, 3)
        return {
            "code": ev["code"], "sig_date": ev["date"], "score": ev["score"],
            "buy_date": buy_date, "exit_date": dt, "entry_px": round(entry_px, 4),
            "net": net, "days": hd, "mtm": mtm,
        }

    pending = False

    if exit_mode == "X5_T3_FAST":
        stop40 = entry_px * 0.960
        tp45 = entry_px * 1.045
        for k in range(1, min(len(fut), 9)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            if pending:
                if not ow_dt: return _pack(o, dt, k)
                mtm.append((dt, c)); continue
            if o <= stop40:
                if not ow_dt: return _pack(o, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if l <= stop40 and not is_zt:
                if not ow_dt: return _pack(stop40, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if h >= tp45:
                return _pack(max(o, tp45), dt, k)
            if k >= 3 and not is_zt:
                if not ow_dt: return _pack(c, dt, k)
                pending = True; mtm.append((dt, c)); continue
            mtm.append((dt, c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return _pack(c_l, dt_l, len(fut))

    if exit_mode == "X3_T20_MA10":
        hard_stop = entry_px * 0.940
        peak = max(entry_px, h1)
        for k in range(1, len(fut)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            if pending:
                if not ow_dt: return _pack(o, dt, k)
                mtm.append((dt, c)); continue
            peak = max(peak, h)
            if o <= hard_stop:
                if not ow_dt: return _pack(o, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if l <= hard_stop and not is_zt:
                if not ow_dt: return _pack(hard_stop, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if peak >= entry_px * 1.05 and c < m10 and not is_zt:
                if not ow_dt: return _pack(c, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if k >= 20 and not is_zt:
                if not ow_dt: return _pack(c, dt, k)
                pending = True; mtm.append((dt, c)); continue
            mtm.append((dt, c))
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return _pack(c_l, dt_l, len(fut))

    # X1_T5_SELL7
    stop45 = entry_px * 0.955
    split30 = entry_px * 1.030
    tp70 = entry_px * 1.070
    half_sold = False
    half_px = 0.0
    for k in range(1, min(len(fut), 10)):
        dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
        if pending:
            if not ow_dt:
                avg_ex = ((half_px + o) / 2.0) if half_sold else o
                return _pack(avg_ex, dt, k)
            mtm.append((dt, (half_px + c) / 2.0 if half_sold else c)); continue
        if not half_sold:
            if o <= stop45:
                if not ow_dt: return _pack(o, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if l <= stop45 and h < split30:
                if not ow_dt: return _pack(stop45, dt, k)
                pending = True; mtm.append((dt, c)); continue
            if h >= split30:
                half_sold = True
                half_px = max(o, split30)
                if h >= tp70:
                    return _pack((half_px + max(o, tp70)) / 2.0, dt, k)
        else:
            if o <= be_px:
                if not ow_dt: return _pack((half_px + o) / 2.0, dt, k)
                pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
            if h >= tp70:
                return _pack((half_px + tp70) / 2.0, dt, k)
            if l <= be_px and not is_zt:
                if not ow_dt: return _pack((half_px + be_px) / 2.0, dt, k)
                pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
        if k >= 5 and not is_zt:
            if not ow_dt:
                avg_ex = ((half_px + c) / 2.0) if half_sold else c
                return _pack(avg_ex, dt, k)
            pending = True
        mtm.append((dt, (half_px + c) / 2.0 if half_sold else c))
    dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
    avg_ex = ((half_px + c_l) / 2.0) if half_sold else c_l
    return _pack(avg_ex, dt_l, len(fut))


def build_variant_trades(events, gate_fn, entry_mode, exit_mode, split_date, slice12):
    by_day = {}
    for ev in events:
        if gate_fn(ev["date"]):
            by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:4]
        for ev in day_list:
            sim = simulate_trade_with_mtm(ev, entry_mode, exit_mode)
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


def simulate_event_driven_mtm(core_trades_map, slot_quotas, all_dates, start_date=None, extra_slip_pct=0.0, use_cl_throttle=False, dd_brake_pct=None):
    """17号专家【严格因果·逐日事件驱动+每日收盘盯市】真实账户仿真器：
    - 现金真实扣减与回笼（无资金复用虚增）
    - 物理分仓槽位严格隔离（各核心互不抢槽，同日按评分高者优先）
    - 连亏计数(consec_losses)与回撤护盾(cur_dd) 100% 在真实平仓/每日盯市后才更新，零未来函数！
    - 返回：真实总收益、年化CAGR、真实每日盯市最大回撤、卡玛比、年化夏普比、平均仓位利用率、精确自然年收益
    """
    sim_dates = [d for d in all_dates if (start_date is None or d > start_date)]
    if len(sim_dates) < 20:
        return {"trades": 0, "win": 0.0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "sharpe": 0.0, "avg_exp": 0.0, "yearly": {}, "by_core": {}}

    total_slots = sum(slot_quotas.values())
    base_w = 1.0 / float(max(total_slots, 1))
    date_set = set(sim_dates)

    # 按买入日归集候选单，同日按评分降序排队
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
        entries_by_day[bd].sort(key=lambda x: x[1]["score"], reverse=True)

    cash = 1.0
    eq_prev = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    open_pos = []  # dicts
    cnt_by_core = {sk: 0 for sk in slot_quotas}
    closed_cnt = wins = consec_losses = 0

    daily_rets = []
    exp_list = []
    yr_start_eq = {}
    yr_end_eq = {}

    for d in sim_dates:
        yr = d[:4]
        if yr not in yr_start_eq:
            yr_start_eq[yr] = eq_prev

        # Step 1: 早盘/盘中买入（严格基于昨日收盘已知净值 eq_prev 与已平仓连亏 consec_losses，零未来函数）
        cands = entries_by_day.get(d)
        if cands:
            cur_dd = (peak_eq - eq_prev) / peak_eq * 100.0
            half_on = (use_cl_throttle and consec_losses >= 3) or (dd_brake_pct is not None and cur_dd >= dd_brake_pct)
            w_eff = base_w * 0.5 if half_on else base_w
            for sk, tr in cands:
                # 严防同股重复持有 + 严守专属核心槽位上限
                core_active = sum(1 for p in open_pos if p["core"] == sk)
                if core_active >= slot_quotas[sk]:
                    continue
                if any(p["code"] == tr["code"] for p in open_pos):
                    continue
                target_alloc = eq_prev * w_eff
                alloc = min(target_alloc, cash)
                if alloc < eq_prev * 0.02:
                    continue
                cash -= alloc
                cnt_by_core[sk] += 1
                mtm_map = {dt_m: px_m for dt_m, px_m in tr["mtm"]}
                open_pos.append({
                    "core": sk, "code": tr["code"], "buy_date": tr["buy_date"], "exit_date": tr["exit_date"],
                    "alloc": alloc, "entry_px": tr["entry_px"], "net": tr["net"] - extra_slip_pct,
                    "mtm_map": mtm_map, "last_px": mtm_map.get(d, tr["entry_px"]),
                })

        # Step 2: 到达真实平仓日 exit_date == d 才结算出局、回笼现金并更新真实连亏计数！
        still_open = []
        for p in open_pos:
            if p["exit_date"] == d:
                proceeds = p["alloc"] * (1.0 + p["net"] / 100.0)
                cash += proceeds
                closed_cnt += 1
                if p["net"] > 0:
                    wins += 1
                    consec_losses = 0
                else:
                    consec_losses += 1
            else:
                still_open.append(p)
        open_pos = still_open

        # Step 3: 每日收盘真实盯市估值（含所有未平仓浮盈浮亏，杜绝隐藏回撤）
        pos_val = 0.0
        for p in open_pos:
            if d in p["mtm_map"]:
                p["last_px"] = p["mtm_map"][d]
            pos_val += p["alloc"] * (p["last_px"] / max(p["entry_px"], 1e-6))
        eq_close = cash + pos_val

        daily_rets.append(eq_close / max(eq_prev, 1e-9) - 1.0)
        exp_list.append(pos_val / max(eq_close, 1e-9) * 100.0)
        yr_end_eq[yr] = eq_close

        if eq_close > peak_eq:
            peak_eq = eq_close
        dd = (peak_eq - eq_close) / peak_eq * 100.0
        if dd > max_dd:
            max_dd = dd
        eq_prev = eq_close

    d0 = datetime.date.fromisoformat(sim_dates[0])
    d1 = datetime.date.fromisoformat(sim_dates[-1])
    yrs = max((d1 - d0).days / 365.25, 0.25)
    tot_ret = (eq_prev - 1.0) * 100.0
    cagr = ((eq_prev ** (1.0 / yrs)) - 1.0) * 100.0 if eq_prev > 0 else -100.0

    r_arr = np.array(daily_rets, dtype=np.float64)
    std_d = float(np.std(r_arr, ddof=1)) if len(r_arr) > 2 else 0.0
    sharpe = (float(np.mean(r_arr)) / std_d * math.sqrt(242.0)) if std_d > 1e-9 else 0.0
    yearly = {y: round((yr_end_eq[y] / yr_start_eq[y] - 1.0) * 100.0, 1) for y in sorted(yr_start_eq.keys())}

    return {
        "trades": sum(cnt_by_core.values()),
        "win": round(wins / max(closed_cnt, 1) * 100.0, 1),
        "ret": round(tot_ret, 2),
        "cagr": round(cagr, 2),
        "dd": round(max_dd, 2),
        "calmar": round(cagr / max(max_dd, 0.5), 2),
        "sharpe": round(sharpe, 2),
        "avg_exp": round(sum(exp_list) / max(len(exp_list), 1), 1),
        "yearly": yearly,
        "by_core": cnt_by_core,
    }


def build_copy_text_final(rep):
    lines = [
        f"【🏆 V2.0-R3 收官真盯市版 · 测试时间 {rep['generated_at']} · 发给20人投研委员会】",
        f"生成时间：{rep['generated_at']} | 样本：{rep['stock_count']}只全主板(全核强制≥4元/≥3000万) | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        "",
        "=== 一、4大核心「因策施策」专属变体单体统计（6年全周期 + 训/盲分体） ===",
    ]
    for r in rep["variant_rows"]:
        lines.append(
            f"- {r['label']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔 | 训均{r['is_avg']:+.2f}% | "
            f"盲胜{r['oos_win']}% 盲均{r['oos_avg']:+.2f}% 比{r['oos_pl']} 连亏{r['oos_cl']} | {r['pos_all']}/12正(盲{r['pos_oos']}/6)"
        )

    lines.append("")
    lines.append("=== 二、4大定制核心各自6年独立实战净值（真·每日盯市仿真 · 单核4槽25%） ===")
    for sc in rep["standalone_curves"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全:{f['trades']}笔 胜{f['win']}% 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} 夏普{f['sharpe']} 均仓{f['avg_exp']}% [{yr_s}] | "
            f"盲(OOS):{o['trades']}笔 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}% 卡玛{o['calmar']}"
        )

    lines.append("")
    lines.append("=== 三、因策施策·多核物理分仓终极组合大决战（真实每日盯市 + 0.45%双倍滑点压测） ===")
    lines.append("4大定制核心日收益相关性：" + (" | ".join(f"{k}={v:+.2f}" for k, v in rep["core_corr"].items()) or "-"))
    for sc in rep["portfolio_curves"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全:{f['trades']}笔 胜{f['win']}% 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} 夏普{f['sharpe']} 均仓{f['avg_exp']}% [{yr_s}] | "
            f"盲(OOS):{o['trades']}笔 胜{o['win']}% 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}% 卡玛{o['calmar']}"
        )

    lines.append("")
    lines.append("请20人投研委员会基于以上6年真实每日盯市仿真成绩单，正式拍板最终定型的实盘核心架构、槽位配额与通达信1:1落地参数！")
    return "\n".join(lines)


def render_html_final(rep):
    esc = html.escape
    copy_txt = build_copy_text_final(rep)
    corr_s = " ｜ ".join(f"{k}: <b>{v:+.2f}</b>" for k, v in (rep.get("core_corr") or {}).items()) or "-"

    def _curve_rows(items):
        out = []
        for sc in items:
            f, o = sc["full"], sc["oos"]
            yr_s = " / ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
            out.append(
                f"<tr><td style='text-align:left;'><b>{esc(sc['name'])}</b><div class='sub'>{esc(yr_s)}</div></td>"
                f"<td>{f['trades']}<div class='sub'>胜{f['win']}%·仓{f['avg_exp']}%</div></td>"
                f"<td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b><div class='sub'>年化{f['cagr']:+.1f}%</div></td>"
                f"<td class='dn'><b>-{f['dd']:.2f}%</b></td>"
                f"<td><b>{f['calmar']}</b><div class='sub'>夏普{f['sharpe']}</div></td>"
                f"<td>{o['trades']}<div class='sub'>胜{o['win']}%</div></td>"
                f"<td class='{'up' if o['ret'] > 0 else 'dn'}'><b>{o['ret']:+.1f}%</b><div class='sub'>年化{o['cagr']:+.1f}%</div></td>"
                f"<td class='dn'><b>-{o['dd']:.2f}%</b></td>"
                f"<td><b>{o['calmar']}</b></td></tr>"
            )
        return "".join(out)

    v_rows = []
    for r in rep["variant_rows"]:
        v_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(r['label'])}</b></td>"
            f"<td><b>{r['all_cnt']}</b><div class='sub'>盲{r['oos_cnt']}笔</div></td>"
            f"<td class='{'up' if r['is_avg'] > 0 else 'dn'}'>{r['is_avg']:+.2f}%</td>"
            f"<td><b>{r['oos_win']}%</b></td>"
            f"<td class='{'up' if r['oos_avg'] > 0 else 'dn'}'><b>{r['oos_avg']:+.2f}%</b></td>"
            f"<td>{r['oos_pl']}<div class='sub'>连亏{r['oos_cl']}</div></td>"
            f"<td><b>{r['pos_all']}/12正</b><div class='sub'>盲{r['pos_oos']}/6</div></td></tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
  <meta http-equiv="Pragma" content="no-cache">
  <meta http-equiv="Expires" content="0">
  <title>🏆 Alpha Factory V2.0 收官验真 · 6年因策施策+真实每日盯市</title>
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
    table {{ width: 100%; border-collapse: collapse; min-width: 960px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🏆 Alpha Factory V2.0-R3 收官真盯市版（20人委员会）</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看6年第1批总榜</a>
    </div>
    <div style="margin:6px 0 10px 0;padding:8px 12px;border-radius:10px;background:rgba(250,204,21,0.14);border:1.5px solid #facc15;color:#fef08a;font-size:13.5px;font-weight:800;">
      🕒 本次测试生成时间：{esc(rep["generated_at"])}（北京时间） ｜ 版本：V2.0-R3 因策施策+真实每日盯市
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R3）</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制6年收官真实每日盯市成绩单！直接粘贴发给20人委员会拍板。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="sum-box">
      • <b>6年全牛熊样本</b>：{rep["stock_count"]} 只全主板（全核强制 ≥4元 且日额 ≥3000万） ｜ {esc(rep["date_range"])} ｜ <b>纯盲测期(OOS 40%) ＞ {esc(rep["split_date"])}</b><br>
      • <b>17号专家真实盯市引擎</b>：逐日现金锁仓、到达真实平仓日才回笼资金与更新连亏、每日收盘按持仓真实市价估值算最大回撤与夏普比！<br>
      • <b>4大定制核心日收益相关性</b>：{corr_s}
    </div>

    <h2>🏆 三、因策施策 · 多核物理分仓终极组合大决战（真实每日盯市 + 0.45%压测）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>终极组合方案（小字为2020~2026精确逐年收益）</th><th>全笔/胜/均仓</th><th>全累计/年化</th><th>全真回撤</th><th>卡玛/夏普</th><th>盲笔/胜</th><th>盲累计/年化</th><th>盲真回撤</th><th>盲卡玛</th></tr></thead>
        <tbody>{_curve_rows(rep["portfolio_curves"])}</tbody>
      </table>
    </div>

    <h2>💎 二、4大定制核心各自 6 年独立实战净值（单核独走 4 槽 25% · 真实每日盯市）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>单核独立实盘对照（小字为2020~2026逐年收益）</th><th>全笔/胜/均仓</th><th>全累计/年化</th><th>全真回撤</th><th>卡玛/夏普</th><th>盲笔/胜</th><th>盲累计/年化</th><th>盲真回撤</th><th>盲卡玛</th></tr></thead>
        <tbody>{_curve_rows(rep["standalone_curves"])}</tbody>
      </table>
    </div>

    <h2>📊 一、4大核心「因策施策」专属变体单体统计明细</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>专属核心配置</th><th>总/盲笔数</th><th>训期均益</th><th>盲测胜率</th><th>盲测均益</th><th>盲盈亏比/连亏</th><th>12半年度正数</th></tr></thead>
        <tbody>{"".join(v_rows)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R3）"; }}, 3500); }} showCopyToast("✅ 已复制6年收官成绩单！切回聊天框粘贴发给我即可。"); }};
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
    print(f"🏆 启动 Alpha Factory V2.0 收官验真（因策施策 + 真实事件驱动每日盯市 · {DAYS}日）...", flush=True)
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

    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_tailored_extract, stocks, chunksize=40):
            if res is None:
                continue
            code, d_meta, evs = res
            all_events.extend(evs)
            for d, is_up, is_dt, amt_i, r60_v in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0, 0.0])
                st[0] += 1; st[1] += is_up; st[2] += is_dt; st[3] += amt_i
                if r60_v is not None:
                    day_r60.setdefault(d, []).append(r60_v)

    print(f"⚙️ 因策施策信号提取完成（耗时 {time.time() - t1:.1f}s，事件 {len(all_events)} 条）", flush=True)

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

    def _gate(kind):
        def _fn(d):
            m = mkt_day.get(d)
            if not m or (not m["sh_bull20"]):
                return False
            if kind == "G1_B0":
                return m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if kind == "G1_MA60":
                return m["sh_ma60_safe"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if kind == "G1_DUAL":
                return m["sh_ma60_safe"] and m["sh_bull250"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if kind == "G3_MA60":
                return m["sh_ma60_safe"] and m["vol_ratio"] >= 0.95 and m["dt_cnt"] < 30
            if kind == "G3_DUAL":
                return m["sh_ma60_safe"] and m["sh_bull250"] and m["vol_ratio"] >= 0.95 and m["dt_cnt"] < 30
            return False
        return _fn

    ev_map = {k: [] for k in ("F05_ZT1_LOCK", "F01_BOTTOM_VCP", "F12_BIG_INST", "F07_BASE", "F07_YANG", "F07_RELAX10_YANG")}
    for ev in all_events:
        sk, d = ev["strat"], ev["date"]
        if d not in eval_date_set:
            continue
        if ev["need_rps"] and ev["r60"] < rps60_q70.get(d, 999):
            continue
        if sk in ev_map:
            ev_map[sk].append(ev)

    # 1) 构建 4 大核心因策施策专属变体
    variant_defs = [
        ("F05_B0",      "F05·锁筹首板(极纯筹码L4 + 20线G1 + M2绿吸 + X1卖7)",         "F05_ZT1_LOCK",   "G1_B0",   "M2_DIP15",     "X1_T5_SELL7"),
        ("F05_MA60",    "F05·锁筹首板(极纯筹码L4 + MA60季线 + M2绿吸 + X1卖7)",       "F05_ZT1_LOCK",   "G1_MA60", "M2_DIP15",     "X1_T5_SELL7"),
        ("F05_DUAL",    "F05·锁筹首板(极纯筹码L4 + MA60&250双线 + M2绿吸 + X1卖7)",   "F05_ZT1_LOCK",   "G1_DUAL", "M2_DIP15",     "X1_T5_SELL7"),
        ("F01_MA60",    "F01·底部VCP(形态提纯L5 + MA60季线 + M4突破 + X3破10线)",     "F01_BOTTOM_VCP", "G1_MA60", "M4_BREAK",     "X3_T20_MA10"),
        ("F01_B0",      "F01·底部VCP(形态提纯L5 + 20线G1 + M4突破 + X3破10线)",       "F01_BOTTOM_VCP", "G1_B0",   "M4_BREAK",     "X3_T20_MA10"),
        ("F01_DUAL",    "F01·底部VCP(形态提纯L5 + MA60&250双线 + M4突破 + X3破10线)", "F01_BOTTOM_VCP", "G1_DUAL", "M4_BREAK",     "X3_T20_MA10"),
        ("F12_M3_MA60", "F12·机构趋势(排雷L2 + 恢复M3开盘买 + MA60 + X3破10线)",      "F12_BIG_INST",   "G3_MA60", "M3_OPEN",      "X3_T20_MA10"),
        ("F12_M3S_M60", "F12·机构趋势(排雷L2 + M3拒高开[-2.5~+1%] + MA60 + X3)",      "F12_BIG_INST",   "G3_MA60", "M3_OPEN_SAFE", "X3_T20_MA10"),
        ("F12_M3_DUAL", "F12·机构趋势(排雷L2 + M3开盘买 + MA60&250双线 + X3)",        "F12_BIG_INST",   "G3_DUAL", "M3_OPEN",      "X3_T20_MA10"),
        ("F12_M4_MA60", "F12·机构趋势(排雷L2 + M4突破对照组 + MA60 + X3)",            "F12_BIG_INST",   "G3_MA60", "M4_BREAK",     "X3_T20_MA10"),
        ("F07_BASE_T3", "F07·冰点狙击(基准≥4元/3000万 + 20线G1 + M4突破 + X5_T3)",    "F07_BASE",       "G1_B0",   "M4_BREAK",     "X5_T3_FAST"),
        ("F07_YANG_T3", "F07·冰点狙击(收阳承接≥4元 + 20线G1 + M4突破 + X5_T3)",       "F07_YANG",       "G1_B0",   "M4_BREAK",     "X5_T3_FAST"),
        ("F07_BASE_S7", "F07·冰点狙击(基准≥4元/3000万 + 20线G1 + M4突破 + X1卖7)",    "F07_BASE",       "G1_B0",   "M4_BREAK",     "X1_T5_SELL7"),
        ("F07_R10_Y",   "F07·冰点狙击(放宽+10%扩样本收阳 + 20线G1 + M4 + X5_T3)",     "F07_RELAX10_YANG","G1_B0",  "M4_BREAK",     "X5_T3_FAST"),
    ]

    v_trades = {}
    variant_rows = []
    for vk, lbl, src_k, gk, em, xm in variant_defs:
        res = build_variant_trades(ev_map[src_k], _gate(gk), em, xm, split_date, slice12)
        v_trades[vk] = res["trades"]
        variant_rows.append({
            "key": vk, "label": lbl,
            "all_cnt": res["all"]["cnt"], "oos_cnt": res["oos"]["cnt"],
            "is_avg": res["is"]["avg"], "oos_win": res["oos"]["win"],
            "oos_avg": res["oos"]["avg"], "oos_pl": res["oos"]["pl"],
            "oos_cl": res["oos"]["max_cl"], "pos_all": res["pos_all"], "pos_oos": res["pos_oos"],
        })

    # 2) 4大核心各自独立跑 6 年真实每日盯市仿真（单核4槽25%，检验自身真实复利与回撤）
    standalone_defs = [
        ("单核 F05·锁筹首板(L4极纯筹码 · 20线G1)",          "F05_B0",      4),
        ("单核 F05·锁筹首板(L4极纯筹码 · MA60季线)",        "F05_MA60",    4),
        ("单核 F05·锁筹首板(L4极纯筹码 · MA60&250双线)",    "F05_DUAL",    4),
        ("单核 F01·底部VCP(L5形态提纯 · MA60季线)",         "F01_MA60",    4),
        ("单核 F01·底部VCP(L5形态提纯 · 20线G1)",           "F01_B0",      4),
        ("单核 F12·机构趋势(L2排雷 · 恢复M3开盘买 · MA60)", "F12_M3_MA60", 4),
        ("单核 F12·机构趋势(L2排雷 · M3拒高开 · MA60)",     "F12_M3S_M60", 4),
        ("单核 F12·机构趋势(L2排雷 · M3开盘买 · 双线)",     "F12_M3_DUAL", 4),
        ("单核 F07·冰点狙击(基准≥4元 · 20线G1 · X5_T3)",    "F07_BASE_T3", 2),
        ("单核 F07·冰点狙击(放宽+10%收阳 · 20线 · X5_T3)",  "F07_R10_Y",   2),
    ]
    standalone_curves = []
    for s_name, vk, sl in standalone_defs:
        cmap = {vk: v_trades[vk]}
        q = {vk: sl}
        standalone_curves.append({
            "name": s_name,
            "full": simulate_event_driven_mtm(cmap, q, all_dates, start_date=None, extra_slip_pct=0.0, use_cl_throttle=False),
            "oos":  simulate_event_driven_mtm(cmap, q, all_dates, start_date=split_date, extra_slip_pct=0.0, use_cl_throttle=False),
        })

    # 3) 4大定制核心相关性矩阵
    core_corr = af.calc_pairwise_corr([
        ("F05", v_trades["F05_MA60"]),
        ("F01", v_trades["F01_MA60"]),
        ("F12", v_trades["F12_M3_MA60"]),
        ("F07", v_trades["F07_BASE_T3"]),
    ], all_dates)

    # 4) 因策施策 · 多核物理分仓终极组合大决战（真实每日盯市 + 无未来函数风控 + 双倍滑点压测）
    pf_defs = [
        ("① 极稳三核(无F12)：F05(2槽·20线) + F01(2槽·MA60) + F07(1槽·20线) · 物理5槽",
         {"F05": v_trades["F05_B0"], "F01": v_trades["F01_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F07": 1}, 0.00, False, None),
        ("② 极稳三核(MA60)：F05(2槽·MA60) + F01(2槽·MA60) + F07(1槽·20线) · 物理5槽",
         {"F05": v_trades["F05_MA60"], "F01": v_trades["F01_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F07": 1}, 0.00, False, None),
        ("③ 全明星四核A：F05(2槽·20线) + F01(2槽·MA60) + F12(2槽·M3·MA60) + F07(1槽·20线) · 7槽",
         {"F05": v_trades["F05_B0"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F12": 2, "F07": 1}, 0.00, False, None),
        ("④ 全明星四核B(全MA60)：F05(2槽) + F01(2槽) + F12(2槽·M3) + F07(1槽·20线) · 7槽",
         {"F05": v_trades["F05_MA60"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F12": 2, "F07": 1}, 0.00, False, None),
        ("⑤ 全明星四核B + 真实平仓连亏3笔半仓护盾 · 7槽",
         {"F05": v_trades["F05_MA60"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F12": 2, "F07": 1}, 0.00, True, None),
        ("⑥ 全明星四核B + 真实盯市回撤-10%半仓护盾 · 7槽",
         {"F05": v_trades["F05_MA60"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F12": 2, "F07": 1}, 0.00, False, 10.0),
        ("⑦ 黄金三核(含F12·无F07)：F05(2槽·MA60) + F01(2槽·MA60) + F12(2槽·M3·MA60) · 6槽",
         {"F05": v_trades["F05_MA60"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_MA60"]},
         {"F05": 2, "F01": 2, "F12": 2}, 0.00, False, None),
        ("⑧ 低位双核(最契合偏好)：F05(2槽·20线) + F01(2槽·MA60) · 物理4槽",
         {"F05": v_trades["F05_B0"], "F01": v_trades["F01_MA60"]},
         {"F05": 2, "F01": 2}, 0.00, False, None),
        ("⑨ 极稳现金双核：F05(2槽·20线) + F07(1槽·20线) · 物理3槽",
         {"F05": v_trades["F05_B0"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F07": 1}, 0.00, False, None),
        ("⑩ 双牛熊线严控四核：F05(2槽·双线) + F01(2槽·MA60) + F12(2槽·M3安全·双线) + F07(1槽) · 7槽",
         {"F05": v_trades["F05_DUAL"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_DUAL"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F12": 2, "F07": 1}, 0.00, False, None),
        ("⑪ 极端压测(0.45%双倍滑点)：方案① 极稳三核(F05+F01+F07 · 5槽)",
         {"F05": v_trades["F05_B0"], "F01": v_trades["F01_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F07": 1}, 0.20, False, None),
        ("⑫ 极端压测(0.45%双倍滑点)：方案③ 全明星四核A(F05+F01+F12+F07 · 7槽)",
         {"F05": v_trades["F05_B0"], "F01": v_trades["F01_MA60"], "F12": v_trades["F12_M3_MA60"], "F07": v_trades["F07_BASE_T3"]},
         {"F05": 2, "F01": 2, "F12": 2, "F07": 1}, 0.20, False, None),
    ]

    portfolio_curves = []
    for p_name, cmap, q, slip, cl_th, dd_br in pf_defs:
        portfolio_curves.append({
            "name": p_name,
            "full": simulate_event_driven_mtm(cmap, q, all_dates, start_date=None, extra_slip_pct=slip, use_cl_throttle=cl_th, dd_brake_pct=dd_br),
            "oos":  simulate_event_driven_mtm(cmap, q, all_dates, start_date=split_date, extra_slip_pct=slip, use_cl_throttle=cl_th, dd_brake_pct=dd_br),
        })

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "variant_rows": variant_rows,
        "standalone_curves": standalone_curves,
        "core_corr": core_corr,
        "portfolio_curves": portfolio_curves,
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html_final(rep)
    print(f"🏆 Alpha Factory V2.0 收官验真完成（耗时 {time.time() - t0:.1f}s）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()