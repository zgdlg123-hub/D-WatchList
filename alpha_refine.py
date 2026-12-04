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

# ==================== Alpha Factory V2.0-R5 · 6年全牛熊安全垫新策略大比武 + F05/F01升级验真（16人投研委员会） ====================
# 直接覆盖根目录 alpha_refine.py，.github/workflows/alpha_refine.yml 无需修改，0秒复用本周 6 年(1560日)缓存，约2分钟出结果！
# 本轮 3 大核心任务（100% 严格因果 + 真实每日收盘盯市 + 零未来函数）：
# 1. F05 / F01 升级验真：
#    - F05 A路线：拆掉 +7% 死天花板（+3%卖半锁利润，余半抬至保本线、封涨停不卖/收盘不破MA5一直格局，最长T+15）
#    - F05 砍掉 <50亿 小盘股 + 避开财报雷窗(1/15~31 & 4/15~30)
#    - F01 对比全主板 vs ≥50亿中大盘（T0尾盘直买 · 原版X3破MA10）
# 2. 4 套全新「低风险安全垫 + 稳吃肉」主板选股思路 6年首测（全核强制 ≥4元 & ≥3000万）：
#    - N1 底部小碎阳堆量（圆弧底/横盘微翘 · 10日连小阳堆量不暴涨）
#    - N2 放量突破后缩量回踩（不买起爆当天，只买缩量回踩MA10/MA20二次起跳点）
#    - N3 黄金坑挖坑反包（低位砸破20线洗出浮筹后，放量中阳反包站回20线）
#    - N4 低波大票趋势回踩（≥100亿大市值 + MA60>MA120 + 0跌停 + 缩量回踩MA20企稳；实盘可再叠加0<PE<25）
# 3. 6年真实每日盯市组合大决战 + 相关性矩阵 + 0.45% 双倍滑点压测（含最长水下天数 & 最大单月回撤）

DAYS = int(os.environ.get("ALPHA_DAYS", "1560"))
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25


def _is_report_mine_date(date_str):
    mmdd = date_str[5:10]
    return ("01-15" <= mmdd <= "01-31") or ("04-15" <= mmdd <= "04-30")


def _worker_r5_extract(args):
    """多核提取：一次性提取 F05 / F01 及 N1 / N2 / N3 / N4 六大策略 6 年全量事件"""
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
    ma120 = af._rolling_mean(C, 120)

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
    ma20_v = af._rolling_mean(V, 20)
    vr5 = V / np.maximum(ma5_v, 1e-6)
    dt_cnt20 = af._rolling_sum(dt.astype(np.float64), 20)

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

    # N1 辅助：近10日小碎阳计数 & 温和涨幅范围
    yang_day = ((C >= O) & (pct > 0.0)).astype(np.float64)
    yang_cnt10 = af._rolling_sum(yang_day, 10)
    mild_day = ((pct >= -2.5) & (pct <= 4.8)).astype(np.float64)
    mild_cnt10 = af._rolling_sum(mild_day, 10)

    # N2 辅助：放量突破信号（单日涨幅>=4% & 量比>=1.5 & 收盘创20日新高）
    prev_hhv20 = np.roll(hhv20, 1); prev_hhv20[0] = np.nan
    brk_day = ((pct >= 4.0) & (vr5 >= 1.5) & (C >= prev_hhv20 * 0.995)).astype(np.float64)

    # N3 辅助：挖坑日（最低价砸穿MA20下方至少3.5%）
    pit_day = (L < ma20 * 0.965).astype(np.float64)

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
        if c_i < 4.0 or np.isnan(pct[i]) or np.isnan(ma120[i]) or est_amt_wan[i] < 3000.0:
            continue

        m5, m10, m20, m60_v, m120_v = float(ma5[i]), float(ma10[i]), float(ma20[i]), float(ma60[i]), float(ma120[i])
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
        mv_hist = round(float(float_mv) * (c_i / max(last_c, 0.1)), 1) if float_mv > 0.5 else 0.0

        hits = []

        # 1) F05 锁筹真龙首板（极纯筹码）
        if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 and (2.0 <= t_i <= 16.0):
            if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20 and udv_i >= 1.20:
                hits.append(("F05", round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), "ULTRA"))

        # 2) F01 底部蓄势 VCP 起爆（形态提纯）
        ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
        if (not bool(zt[i])) and p120_i <= 0.42 and r60_i <= 22.0 and amp_i <= 15.5 and ma_spread <= 0.045:
            if (3.0 <= pct_i <= 8.2) and (1.4 <= vr5_i <= 3.2) and ch_i >= 0.75 and c_i > m20:
                hits.append(("F01", round(86.0 - amp_i + udv_i * 5.0 + pct_i, 2), "BASE"))

        # 3) N1 底部小碎阳堆量（圆弧底/横盘微翘，无暴涨暴跌）
        if (
            (not bool(zt[i])) and p120_i <= 0.45 and r60_i <= 20.0
            and yang_cnt10[i] >= 6.0 and mild_cnt10[i] >= 9.0
            and float(ma5_v[i]) > float(ma20_v[i]) * 1.15
            and (0.0 <= b20_i <= 6.0) and c_i > m20 and udv_i >= 1.10 and dt_cnt20[i] == 0
        ):
            hits.append(("N1", round(82.0 + yang_cnt10[i] * 1.5 + udv_i * 4.0 - amp_i * 0.3, 2), "BASE"))

        # 4) N2 放量突破后缩量回踩（前3~10日曾放量突破，当日缩量回踩MA10/MA20企稳）
        if (
            (not bool(zt[i])) and (not bool(dt[i])) and c_i > m60_v and dt_cnt20[i] == 0
            and np.sum(brk_day[i - 10:i - 2]) >= 1.0
            and (vr5_i <= 0.85) and (float(L[i]) <= m10 * 1.015) and (c_i >= m20 * 0.99)
            and (-2.5 <= pct_i <= 2.5) and ch_i >= 0.55 and udv_i >= 1.15
        ):
            hits.append(("N2", round(84.0 + udv_i * 5.0 + (1.0 - vr5_i) * 10.0, 2), "BASE"))

        # 5) N3 黄金坑挖坑反包（低位先砸穿MA20至少3.5%洗盘，当日放量中阳反包站回MA20）
        if (
            (not bool(zt[i])) and p120_i <= 0.50 and r60_i <= 18.0
            and np.sum(pit_day[i - 6:i]) >= 1.0 and float(C[i - 1]) < float(ma20[i - 1])
            and (3.0 <= pct_i <= 8.5) and (vr5_i >= 1.35) and ch_i >= 0.70 and c_i > m20
        ):
            hits.append(("N3", round(83.0 + pct_i + udv_i * 4.0, 2), "NONE"))

        # 6) N4 低波大票趋势回踩（≥100亿大市值 + MA60>MA120 + 0跌停 + 缩量回踩MA20企稳）
        if (
            mv_hist >= 100.0 and (not bool(zt[i])) and (not bool(dt[i])) and dt_cnt20[i] == 0
            and (m60_v > m120_v) and (c_i >= m60_v * 0.98)
            and (rsi6_i <= 35.0) and (float(L[i]) <= m20 * 1.015) and (c_i >= m20 * 0.97)
            and (-1.0 <= pct_i <= 3.0) and ch_i >= 0.55 and vr5_i <= 1.25
        ):
            hits.append(("N4", round(85.0 + (35.0 - rsi6_i) * 0.5 + udv_i * 4.0, 2), "NONE"))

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
                if not ((65.0 <= wc_i <= 96.5) and (ov_i < 35.0)):
                    continue
                sc_v = round(sc_v - ov_i * 0.25, 2)
            valid.append((sk, sc_v))

        if not valid:
            continue

        fut = []
        for k in range(i + 1, min(n, i + 23)):
            fut.append((
                dates[k], round(float(O[k]), 3), round(float(H[k]), 3), round(float(L[k]), 3),
                round(float(C[k]), 3), round(float(ma5[k]) if not np.isnan(ma5[k]) else float(C[k]), 3),
                round(float(ma10[k]) if not np.isnan(ma10[k]) else float(C[k]), 3),
                1 if bool(zt[k]) else 0, 1 if bool(one_word_zt[k]) else 0, 1 if bool(one_word_dt[k]) else 0,
            ))
        if not fut:
            continue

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


def simulate_r5_trade(ev, entry_mode, exit_mode):
    """严格因果 + 零未来函数 + 跌停锁死顺延 + 每日收盘盯市"""
    sig_close = ev["sig_close"]
    fut = ev["fut"]
    if not fut or sig_close <= 0:
        return None
    d1, o1, h1, l1, c1, ma5_1, ma10_1, zt1, ow_zt1, ow_dt1 = fut[0]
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

    if exit_mode == "X1_T5_SELL7":
        stop45 = entry_px * 0.955
        split30 = entry_px * 1.030
        tp70 = entry_px * 1.070
        half_sold = False
        half_px = 0.0
        for k in range(start_k, min(len(fut), start_k + 10)):
            dt, o, h, l, c, m5, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_k == 0 else 0)
            if pending:
                if not ow_dt:
                    return _pack(((half_px + o) / 2.0) if half_sold else o, dt, hd)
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
                    return _pack(((half_px + c) / 2.0) if half_sold else c, dt, hd)
                pending = True
            mtm.append((dt, (half_px + c) / 2.0 if half_sold else c))
        dt_l, _, _, _, c_l, _, _, _, _, _ = fut[-1]
        return _pack(((half_px + c_l) / 2.0) if half_sold else c_l, dt_l, len(fut))

    if exit_mode == "X1_NO_CAP_MA5":
        # A路线防卖飞：-4.5%硬损 | +3%先卖半锁利润 | 余半抬至保本线、取消+7%封顶，封涨停不卖、收盘不破MA5一直拿，最长T+15！
        stop45 = entry_px * 0.955
        split30 = entry_px * 1.030
        half_sold = False
        half_px = 0.0
        for k in range(start_k, min(len(fut), start_k + 17)):
            dt, o, h, l, c, m5, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_k == 0 else 0)
            if pending:
                if not ow_dt:
                    return _pack(((half_px + o) / 2.0) if half_sold else o, dt, hd)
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
                if hd >= 5 and (not half_sold) and (not is_zt):
                    if not ow_dt: return _pack(c, dt, hd)
                    pending = True
            else:
                if o <= be_px:
                    if not ow_dt: return _pack((half_px + o) / 2.0, dt, hd)
                    pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
                if l <= be_px and not is_zt:
                    if not ow_dt: return _pack((half_px + be_px) / 2.0, dt, hd)
                    pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
                # 封死涨停绝不卖；非涨停时收盘跌破MA5落袋
                if (not is_zt) and (c < m5):
                    if not ow_dt: return _pack((half_px + c) / 2.0, dt, hd)
                    pending = True; mtm.append((dt, (half_px + c) / 2.0)); continue
                if hd >= 15 and not is_zt:
                    if not ow_dt: return _pack((half_px + c) / 2.0, dt, hd)
                    pending = True
            mtm.append((dt, (half_px + c) / 2.0 if half_sold else c))
        dt_l, _, _, _, c_l, _, _, _, _, _ = fut[-1]
        return _pack(((half_px + c_l) / 2.0) if half_sold else c_l, dt_l, len(fut))

    # X3_SWING: 通用稳健波段卖法（-5.5%/-6%硬损 | 盈超+5%后收盘破MA10落袋 | 最长T+15/T+20）
    stop_r = 0.940 if exit_mode == "X3_T20_MA10" else 0.945
    max_d = 20 if exit_mode == "X3_T20_MA10" else 15
    hard_stop = entry_px * stop_r
    peak = entry_px if start_k == 0 else max(entry_px, h1)
    for k in range(start_k, len(fut)):
        dt, o, h, l, c, m5, m10, is_zt, ow_zt, ow_dt = fut[k]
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
        if hd >= max_d and not is_zt:
            if not ow_dt: return _pack(c, dt, hd)
            pending = True; mtm.append((dt, c)); continue
        mtm.append((dt, c))
    dt_l, _, _, _, c_l, _, _, _, _, _ = fut[-1]
    return _pack(c_l, dt_l, len(fut))


def build_trades_r5(events, gate_fn, entry_mode, exit_mode, split_date, slice12, mv_min=0.0):
    by_day = {}
    for ev in events:
        if not gate_fn(ev["date"]):
            continue
        if mv_min > 0 and ev["mv_hist"] < mv_min:
            continue
        by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:4]
        for ev in day_list:
            sim = simulate_r5_trade(ev, entry_mode, exit_mode)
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


def simulate_mtm_r5(core_trades_map, slot_quotas, all_dates, start_date=None, extra_slip_pct=0.0):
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
        entries_by_day[bd].sort(key=lambda x: x[1]["score"], reverse=True)

    cash = 1.0
    eq_prev = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    cur_uw = max_uw = 0
    open_pos = []
    cnt_by_core = {sk: 0 for sk in slot_quotas}
    closed_cnt = wins = 0

    daily_rets, exp_list = [], []
    yr_s, yr_e, mo_s, mo_e = {}, {}, {}, {}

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


def build_copy_text_r5(rep):
    lines = [
        f"【⚔️ V2.0-R5 安全垫新策略大比武 + F05/F01升级验真 · 测试时间 {rep['generated_at']} · 发给16人投研委员会】",
        f"样本：{rep['stock_count']}只全主板(≥4元/≥3000万) | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        "",
        "=== 一、F05 & F01 升级验真（A路线拆+7%封顶防卖飞 + 砍<50亿小盘） ===",
    ]
    for r in rep["upgrade_rows"]:
        f, o = r["mtm_full"], r["mtm_oos"]
        lines.append(
            f"- {r['name']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔 训{r['is_avg']:+.2f}% 盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}% {r['pos_all']}/12正 | "
            f"真盯市(4槽):累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']} 水下{f['uw_days']}日 | 盲累计{o['ret']:+.1f}%"
        )

    lines.append("")
    lines.append("=== 二、4套全新「低风险安全垫 + 稳吃肉」选股思路 6年首测（N1~N4） ===")
    for r in rep["new_strat_rows"]:
        f, o = r["mtm_full"], r["mtm_oos"]
        lines.append(
            f"- {r['name']} => 全{r['all_cnt']}/盲{r['oos_cnt']}笔 训{r['is_avg']:+.2f}% 盲胜{r['oos_win']}%/盲均{r['oos_avg']:+.2f}% {r['pos_all']}/12正 | "
            f"真盯市(4槽):累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']} 水下{f['uw_days']}日 | 盲累计{o['ret']:+.1f}%"
        )

    lines.append("")
    lines.append("=== 三、优胜策略联合编队（6年真实每日盯市 + 相关性 + 0.45%双倍滑点压测） ===")
    lines.append("日收益相关性：" + (" | ".join(f"{k}={v:+.2f}" for k, v in rep["corr_map"].items()) or "-"))
    for sc in rep["combo_curves"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全:{f['trades']}笔 胜{f['win']}% 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 夏普{f['sharpe']} 水下{f['uw_days']}日 月差{f['max_m_loss']:+.1f}% [{yr_s}] | "
            f"盲:{o['trades']}笔 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}%"
        )

    lines.append("")
    lines.append("请16人投研委员会基于以上6年大比武成绩单，裁决留下的最强安全垫选股组合与最终实盘参数！")
    return "\n".join(lines)


def render_html_r5(rep):
    esc = html.escape
    copy_txt = build_copy_text_r5(rep)
    corr_s = " ｜ ".join(f"{k}: <b>{v:+.2f}</b>" for k, v in (rep.get("corr_map") or {}).items()) or "-"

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
    for sc in rep["combo_curves"]:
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
  <title>⚔️ V2.0-R5 安全垫新策略大比武 + F05/F01升级验真</title>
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
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 10px 12px; margin-bottom: 12px; font-size: 12.5px; line-height: 1.7; }}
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
      <h1>⚔️ Alpha Factory V2.0-R5 安全垫新策略大比武 + F05/F01升级验真</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看6年第1批总榜</a>
    </div>
    <div style="margin:6px 0 10px 0;padding:8px 12px;border-radius:10px;background:rgba(250,204,21,0.14);border:1.5px solid #facc15;color:#fef08a;font-size:13.5px;font-weight:800;">
      🕒 本次测试生成时间：{esc(rep["generated_at"])}（北京时间） ｜ 版本：V2.0-R5 安全垫新策略大比武
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R5）</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制 V2.0-R5 大比武成绩单！粘贴发给16人委员会即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="sum-box">
      • <b>样本</b>：{rep["stock_count"]} 只全主板（全核强制 ≥4元/≥3000万） ｜ {esc(rep["date_range"])} ｜ <b>纯盲测期 ＞ {esc(rep["split_date"])}</b><br>
      • <b>日收益相关性</b>：{corr_s}
    </div>

    <h2>🏆 三、优胜策略联合编队（6年真实每日盯市 + 0.45%双倍滑点压测）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>组合方案（小字为2020~2026精确逐年收益）</th><th>笔/胜/均仓</th><th>全累计/年化</th><th>真回撤/单月最差</th><th>夏普/最长水下</th><th>盲累计/年化</th><th>盲回撤</th></tr></thead>
        <tbody>{"".join(pf_rows)}</tbody>
      </table>
    </div>

    <h2>🚀 一、F05 & F01 升级验真（A路线拆+7%封顶防卖飞 + 砍小盘）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>升级方案</th><th>全/盲笔</th><th>训期均益</th><th>盲胜/12半年度</th><th>盲测均益</th><th>4槽全累计/年化</th><th>真回撤/水下日</th><th>夏普/盲累计</th></tr></thead>
        <tbody>{_stat_rows(rep["upgrade_rows"])}</tbody>
      </table>
    </div>

    <h2>🛡️ 二、4套全新「安全垫 + 稳吃肉」主板选股思路 6年首测（N1~N4）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>全新安全垫策略</th><th>全/盲笔</th><th>训期均益</th><th>盲胜/12半年度</th><th>盲测均益</th><th>4槽全累计/年化</th><th>真回撤/水下日</th><th>夏普/盲累计</th></tr></thead>
        <tbody>{_stat_rows(rep["new_strat_rows"])}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 复制成绩单（{esc(rep["generated_at"])} · V2.0-R5）"; }}, 3500); }} showCopyToast("✅ 已复制 V2.0-R5 成绩单！切回聊天框粘贴发给我即可。"); }};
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
    print(f"⚔️ 启动 V2.0-R5 安全垫新策略大比武 + F05/F01升级验真（{DAYS}日，自动命中本周6年缓存）...", flush=True)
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
        for res in pex.map(_worker_r5_extract, stocks, chunksize=40):
            if res is None:
                continue
            code, d_meta, evs = res
            all_events.extend(evs)
            for d, is_up, is_dt in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0])
                st[0] += 1; st[1] += is_up; st[2] += is_dt

    print(f"⚙️ 6年六大策略事件提取完成（耗时 {time.time() - t1:.1f}s，事件 {len(all_events)} 条）", flush=True)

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

    ev_by = {k: [] for k in ("F05", "F01", "N1", "N2", "N3", "N4")}
    for e in all_events:
        if e["date"] in eval_set and e["strat"] in ev_by:
            ev_by[e["strat"]].append(e)

    def _pack(name, sk, gfn, em, xm, mv_min=0.0):
        res = build_trades_r5(ev_by[sk], gfn, em, xm, split_date, slice12, mv_min=mv_min)
        mtm_f = simulate_mtm_r5({"S": res["trades"]}, {"S": 4}, all_dates, start_date=None)
        mtm_o = simulate_mtm_r5({"S": res["trades"]}, {"S": 4}, all_dates, start_date=split_date)
        return {
            "name": name, "all_cnt": res["all"]["cnt"], "oos_cnt": res["oos"]["cnt"],
            "is_avg": res["is"]["avg"], "oos_win": res["oos"]["win"], "oos_avg": res["oos"]["avg"],
            "pos_all": res["pos_all"], "pos_oos": res["pos_oos"],
            "mtm_full": mtm_f, "mtm_oos": mtm_o, "trades": res["trades"],
        }

    g_b0 = _gate(False, False)
    g_b0_rep = _gate(False, True)
    g_m60 = _gate(True, False)

    # 1) F05 & F01 升级验真
    upg_rows = [
        _pack("F05 · 原版(全主板 · 水下-1.5% · 卖7封顶)",                   "F05", g_b0,     "M2_DIP15",   "X1_T5_SELL7",   0.0),
        _pack("F05 · A路线(拆+7%封顶防卖飞 · +3%卖半余半破MA5)",            "F05", g_b0,     "M2_DIP15",   "X1_NO_CAP_MA5", 0.0),
        _pack("F05 · 砍小盘(≥50亿中大盘 + 避财报窗 · 原卖7)",               "F05", g_b0_rep, "M2_DIP15",   "X1_T5_SELL7",   50.0),
        _pack("F05 · 终极版(≥50亿 + 避财报窗 + 拆+7%封顶防卖飞)",           "F05", g_b0_rep, "M2_DIP15",   "X1_NO_CAP_MA5", 50.0),
        _pack("F01 · 原版(全主板 · T0尾盘直买 · X3破MA10)",                 "F01", g_m60,    "M1_T0_CLOSE","X3_T20_MA10",   0.0),
        _pack("F01 · 中大盘版(≥50亿 · T0尾盘直买 · X3破MA10)",              "F01", g_m60,    "M1_T0_CLOSE","X3_T20_MA10",   50.0),
    ]

    # 2) 4 套全新安全垫选股思路 6年首测
    new_rows = [
        _pack("N1 · 底部小碎阳堆量(圆弧微翘 · T0尾盘 · 20线G1 · X3_T15)",   "N1", g_b0,  "M1_T0_CLOSE", "X3_T15_MA10", 0.0),
        _pack("N1 · 底部小碎阳堆量(圆弧微翘 · T0尾盘 · MA60季线 · X3_T15)", "N1", g_m60, "M1_T0_CLOSE", "X3_T15_MA10", 0.0),
        _pack("N2 · 放量突破缩量回踩(T0尾盘 · 20线G1 · X3_T15)",            "N2", g_b0,  "M1_T0_CLOSE", "X3_T15_MA10", 0.0),
        _pack("N2 · 放量突破缩量回踩(次日破+1.5% · 20线G1 · X3_T15)",       "N2", g_b0,  "M4_BREAK15",  "X3_T15_MA10", 0.0),
        _pack("N3 · 黄金坑挖坑反包(T0尾盘 · 20线G1 · X3_T15)",              "N3", g_b0,  "M1_T0_CLOSE", "X3_T15_MA10", 0.0),
        _pack("N3 · 黄金坑挖坑反包(T0尾盘 · MA60季线 · X3_T15)",            "N3", g_m60, "M1_T0_CLOSE", "X3_T15_MA10", 0.0),
        _pack("N4 · 低波大票趋势回踩(≥100亿 · T0尾盘 · 20线G1 · X3_T20)",   "N4", g_b0,  "M1_T0_CLOSE", "X3_T20_MA10", 100.0),
        _pack("N4 · 低波大票趋势回踩(≥100亿 · T0尾盘 · MA60季线 · X3_T20)", "N4", g_m60, "M1_T0_CLOSE", "X3_T20_MA10", 100.0),
    ]

    tr_f05_orig  = upg_rows[0]["trades"]
    tr_f05_nocap = upg_rows[1]["trades"]
    tr_f05_mv50  = upg_rows[2]["trades"]
    tr_f05_ult   = upg_rows[3]["trades"]
    tr_f01_t0    = upg_rows[4]["trades"]
    tr_n1        = new_rows[0]["trades"]
    tr_n2        = new_rows[2]["trades"]
    tr_n3        = new_rows[4]["trades"]
    tr_n4        = new_rows[6]["trades"]

    corr_map = af.calc_pairwise_corr([
        ("F05", tr_f05_orig), ("F01", tr_f01_t0),
        ("N1", tr_n1), ("N2", tr_n2), ("N3", tr_n3), ("N4", tr_n4),
    ], all_dates)

    # 3) 联合编队 6年真实每日盯市大决战
    pf_specs = [
        ("① 基准双核(4槽)：F05原卖7(2槽) + F01尾盘(2槽)",                            {"F05": tr_f05_orig,  "F01": tr_f01_t0},                      {"F05": 2, "F01": 2}, 0.00),
        ("② A路线防卖飞双核(4槽)：F05拆+7%封顶(2槽) + F01尾盘(2槽)",                 {"F05": tr_f05_nocap, "F01": tr_f01_t0},                      {"F05": 2, "F01": 2}, 0.00),
        ("③ 砍小盘升级双核(4槽)：F05(≥50亿·避雷·卖7)(2槽) + F01尾盘(2槽)",           {"F05": tr_f05_mv50,  "F01": tr_f01_t0},                      {"F05": 2, "F01": 2}, 0.00),
        ("④ 双核+N1小碎阳(5槽)：F05(2槽) + F01(2槽) + N1(1槽)",                      {"F05": tr_f05_orig,  "F01": tr_f01_t0, "N1": tr_n1},         {"F05": 2, "F01": 2, "N1": 1}, 0.00),
        ("⑤ 双核+N2缩量回踩(5槽)：F05(2槽) + F01(2槽) + N2(1槽)",                    {"F05": tr_f05_orig,  "F01": tr_f01_t0, "N2": tr_n2},         {"F05": 2, "F01": 2, "N2": 1}, 0.00),
        ("⑥ 双核+N3黄金坑(5槽)：F05(2槽) + F01(2槽) + N3(1槽)",                      {"F05": tr_f05_orig,  "F01": tr_f01_t0, "N3": tr_n3},         {"F05": 2, "F01": 2, "N3": 1}, 0.00),
        ("⑦ 双核+N4低波大票(5槽)：F05(2槽) + F01(2槽) + N4(1槽)",                    {"F05": tr_f05_orig,  "F01": tr_f01_t0, "N4": tr_n4},         {"F05": 2, "F01": 2, "N4": 1}, 0.00),
        ("⑧ 纯低位无首板三核(4槽)：F01(2槽) + N1小碎阳(1槽) + N4大票(1槽)",           {"F01": tr_f01_t0,    "N1": tr_n1,      "N4": tr_n4},         {"F01": 2, "N1": 1,  "N4": 1}, 0.00),
        ("⑨ 极端压测(0.45%双倍滑点)：方案② A路线防卖飞双核(4槽)",                     {"F05": tr_f05_nocap, "F01": tr_f01_t0},                      {"F05": 2, "F01": 2}, 0.20),
    ]
    combo_curves = []
    for name, cmap, q, slip in pf_specs:
        combo_curves.append({
            "name": name,
            "full": simulate_mtm_r5(cmap, q, all_dates, start_date=None, extra_slip_pct=slip),
            "oos":  simulate_mtm_r5(cmap, q, all_dates, start_date=split_date, extra_slip_pct=slip),
        })

    for lst in (upg_rows, new_rows):
        for x in lst:
            x.pop("trades", None)

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "upgrade_rows": upg_rows,
        "new_strat_rows": new_rows,
        "corr_map": corr_map,
        "combo_curves": combo_curves,
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html_r5(rep)
    print(f"⚔️ V2.0-R5 安全垫新策略大比武完成（耗时 {time.time() - t0:.1f}s）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()