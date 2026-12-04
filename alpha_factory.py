import datetime
import gzip
import html
import json
import math
import os
import pickle
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests

import core_v98 as v98

# ==================== Alpha Factory V2.0 · 6年全牛熊 + 三档牛熊线(MA60/120/250)全维度盲测 ====================
# 升级亮点（第1批 · 直接覆盖根目录 alpha_factory.py）：
# 1. 6年完整牛熊周期：默认拉取 1,560 交易日（约 2020-07 ~ 2026-12，正式评测覆盖 2021~2026 整整 6 个自然年），
#    指数额外多拉 260 日确保 250 日年线(牛熊分界线)从评测第 1 天即 100% 精确有效！
# 2. 修复 F05_ZT1_LOCK 换手率计算 Bug（用流通市值÷现价精确还原流通手数），12 大正交策略首次 100% 全员公平赛马。
# 3. 升级 8 档牛熊线宏观滤网：正面对比 裸跑 / V18(20线) / 季线(MA60) / 半年线(MA120) / 年线(MA250牛熊分界) / 纯熊市对照，
#    并分体统计每组策略在「年线上方(牛市) vs 年线下方(熊市)」的真实胜率与均益！
# 4. 升级 12 个半年度切片（前6个训练IS + 后6个纯盲测OOS）与 2021~2026 六年逐年组合收益表；
#    同步写入 6 年全主板行情缓存，供第 2 批 alpha_refine.py（极致安全 L0~L7 消融 + 物理5槽分仓）0 秒复用！

DAYS = int(os.environ.get("ALPHA_DAYS", "1560"))
MAX_STOCKS = int(os.environ.get("ALPHA_MAX_STOCKS", "5000"))
USE_CACHE = os.environ.get("ALPHA_USE_CACHE", "true").strip().lower() in ("1", "true", "yes", "on")
CACHE_DIR = os.path.expanduser(os.environ.get("ALPHA_CACHE_DIR", "~/.alpha_factory_cache"))
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25
HTML_OUT = "docs/alpha_factory.html"
JSON_OUT = "docs/alpha_factory.json"

STRATEGY_NAMES = {
    "F01_BOTTOM_VCP": "A1.底部蓄势VCP起爆(低位缩波放量)",
    "F02_ARC_BOTTOM": "A2.底部圆弧抬升启动(低点抬高+量价吸筹)",
    "F03_TREND_PB":   "B1.趋势主升缩量回踩(多头+RPS前25%+踩10/20线)",
    "F04_TREND_MA5":  "B2.强势主升浅踩5日线(RPS前15%+缩量急踩)",
    "F05_ZT1_LOCK":   "C1.低位锁筹换手首板(非一字+低波起板·已修复)",
    "F06_ZT_N_WAVE":  "C2.涨停基因·N字反包(涨停后回踩不破再启)",
    "F07_ICE_REV":    "D1.极端冰点错杀反弹(RSI6<24+BIAS<-10.5%+承接)",
    "F08_NEW_HIGH":   "E1.60日新高温和突破(RPS前20%+温和放量)",
    "F09_GAP_ENGULF": "F1.突破缺口/放量阳包阴(强洗盘反攻)",
    "F10_WEEK_RESON": "G1.周日多周期共振主升(周多头+周MACD+日放量)",
    "F11_SMALL_MOM":  "H1.小微盘高弹性动量(市值<50亿+RPS前20%)",
    "F12_BIG_INST":   "H2.中大盘机构稳健趋势(市值≥100亿+高ER+回踩)",
}

GATE_NAMES = {
    "G0_RAW":          "G0 裸跑(全牛熊无滤网)",
    "G1_V18_BULL":     "G1 V18经典(SH≥20线+广度≥45%+非周五)",
    "G2_MA60_G1":      "G2 季线牛熊闸+G1(SH≥MA60&20线不急跌+广度≥45%+非周五)",
    "G3_MA60_VOL":     "G3 季线牛熊闸+增量(SH≥MA60&MA20+量比≥0.95+跌停<30)",
    "G4_MA120_HALF":   "G4 半年线牛熊闸(SH≥MA120&MA20+跌停<25+大面<35%)",
    "G5_MA250_YEAR":   "G5 年线牛熊总闸(SH≥MA250牛熊线&MA20+跌停<30)",
    "G6_MA250_STRICT": "G6 年线+广度严闸(SH≥MA250&MA60&MA20+广度≥45%+非周五)",
    "G7_BEAR_ONLY":    "G7 纯熊市对照(SH<MA250年线下方检验抗揍力)",
}

ENTRY_NAMES = {
    "M1_T0_CLOSE": "M1 T0尾盘14:45确认买(零踏空)",
    "M2_T1_DIP15": "M2 T+1绿盘回踩-1.5%低吸",
    "M3_T1_OPEN":  "M3 T+1开盘直买(开盘-3~+2.5%)",
    "M4_T1_BREAK": "M4 T+1右侧突破+1.5%弱转强买",
}

EXIT_NAMES = {
    "X1_T5_SELL7":  "X1 短线T+5卖7(+3%卖半/保本冲+7%/-4.5%损)",
    "X2_T10_ATR":   "X2 中短T+10·ATR损(-1.8ATR/+7%保本/回撤5%)",
    "X3_T20_MA10":  "X3 波段趋势·破10日线走(-6%损/盈>5%破MA10/T+20)",
    "X4_T20_TRAIL": "X4 移动跟踪·T+20(-5%损/回撤6%走/3日亏换股)",
    "X5_T3_FAST":   "X5 超短T+3快进快出(+4.5%盈/-4.0%损/T+3清)",
}

# 6年穿越牛熊 OOS 硬红线
MIN_TOTAL_TRADES = 180
MIN_OOS_TRADES = 60
MIN_OOS_AVG = 0.80
MIN_OOS_WIN_STD = 55.0
MIN_OOS_WIN_RR = 48.0
MIN_OOS_PL_RR = 1.60
MIN_HALF_POS_ALL = 8   # 12个半年度至少8正
MIN_HALF_POS_OOS = 4   # 后6个OOS半年度至少4正


def _fetch_qq_segment(session, symbol, start_str, end_str, count=640):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start_str},{end_str},{count},qfq"
    try:
        r = session.get(url, timeout=9)
        if r.status_code != 200:
            return []
        js = r.json()
        node = (js.get("data") or {}).get(symbol) or {}
        raw = node.get("qfqday") or node.get("day") or []
        out = []
        for row in raw:
            if len(row) < 6:
                continue
            d = str(row[0])[:10]
            o, c, h, l, v = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
            if c <= 0 or h < l:
                continue
            out.append((d, o, h, l, c, v))
        return out
    except Exception:
        return []


def fetch_long_kline(symbol, days=1560):
    """分段拉取长达 6~7 年(1560~1820交易日)免费前复权日K，严格控制在每段<580根以内防腾讯640截断"""
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0"})
    today = v98.get_bj_now().date()
    cal_days = int(days * 1.56) + 80
    start_dt = today - datetime.timedelta(days=cal_days)

    rows_map = {}
    cur_end = today
    segs = max(3, math.ceil(days / 520.0))
    step_cal = math.ceil(cal_days / segs) + 10
    for _ in range(segs):
        cur_start = max(start_dt, cur_end - datetime.timedelta(days=step_cal))
        seg_rows = _fetch_qq_segment(sess, symbol, cur_start.isoformat(), cur_end.isoformat(), count=640)
        for rec in seg_rows:
            rows_map[rec[0]] = rec
        cur_end = cur_start - datetime.timedelta(days=1)
        if cur_end <= start_dt:
            break

    if len(rows_map) < 260:
        try:
            df_fb, _, _ = v98.fetch_daily_kline(symbol, days=min(days, 800), qfq=True)
            if not df_fb.empty:
                for t in df_fb[["date", "open", "high", "low", "close", "vol"]].itertuples(index=False, name=None):
                    rows_map[str(t[0])[:10]] = (str(t[0])[:10], float(t[1]), float(t[2]), float(t[3]), float(t[4]), float(t[5]))
        except Exception:
            pass

    if not rows_map:
        return None
    ordered = [rows_map[k] for k in sorted(rows_map.keys())]
    if len(ordered) > days + 40:
        ordered = ordered[-(days + 40):]
    return ordered


def _rolling_mean(arr, win):
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = (cs[win:] - cs[:-win]) / float(win)
    return out


def _rolling_sum(arr, win):
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = cs[win:] - cs[:-win]
    return out


def _rolling_max(arr, win):
    return pd.Series(arr).rolling(win, min_periods=win).max().to_numpy(dtype=np.float64)


def _rolling_min(arr, win):
    return pd.Series(arr).rolling(win, min_periods=win).min().to_numpy(dtype=np.float64)


def _ema(arr, span):
    return pd.Series(arr).ewm(span=span, adjust=False).mean().to_numpy(dtype=np.float64)


def _compute_weekly_causal(dates, C):
    """严格因果周线指标：每个交易日仅用截至当日收盘的周K序列，零未来函数"""
    n = len(dates)
    w_bull = np.zeros(n, dtype=bool)
    w_macd_up = np.zeros(n, dtype=bool)
    closed_w = []
    cur_wk = None
    cur_c = 0.0
    ema12 = ema26 = dea = 0.0
    prev_hist = 0.0
    has_ema = False

    for i in range(n):
        d = datetime.date.fromisoformat(dates[i])
        wk = (d.isocalendar()[0], d.isocalendar()[1])
        c_v = float(C[i])
        if cur_wk is not None and wk != cur_wk:
            closed_w.append(cur_c)
            if not has_ema:
                ema12 = ema26 = cur_c
                dea = 0.0
                prev_hist = 0.0
                has_ema = True
            else:
                ema12 = ema12 * (11.0 / 13.0) + cur_c * (2.0 / 13.0)
                ema26 = ema26 * (25.0 / 27.0) + cur_c * (2.0 / 27.0)
                dif_f = ema12 - ema26
                dea = dea * (8.0 / 10.0) + dif_f * (2.0 / 10.0)
                prev_hist = 2.0 * (dif_f - dea)
        cur_wk = wk
        cur_c = c_v

        if len(closed_w) >= 19:
            w10 = (sum(closed_w[-9:]) + c_v) / 10.0
            w20 = (sum(closed_w[-19:]) + c_v) / 20.0
            w_bull[i] = (c_v > w10) and (w10 > w20)
        if has_ema:
            e12_now = ema12 * (11.0 / 13.0) + c_v * (2.0 / 13.0)
            e26_now = ema26 * (25.0 / 27.0) + c_v * (2.0 / 27.0)
            dif_now = e12_now - e26_now
            dea_now = dea * (8.0 / 10.0) + dif_now * (2.0 / 10.0)
            hist_now = 2.0 * (dif_now - dea_now)
            w_macd_up[i] = (dif_now > dea_now) and (hist_now >= prev_hist)
    return w_bull, w_macd_up


def _worker_stock_features(args):
    """多进程单股向量化特征提取（已彻底修复 turn_est 单位，F05 完整复活）"""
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
    prev_H = np.roll(H, 1); prev_H[0] = np.nan
    prev_O = np.roll(O, 1); prev_O[0] = np.nan
    prev_V = np.roll(V, 1); prev_V[0] = np.nan

    pct = (C - prev_C) / np.where(prev_C > 0, prev_C, np.nan) * 100.0
    zt_px = np.round(prev_C * 1.10 + 1e-8, 2)
    dt_px = np.round(prev_C * 0.90 + 1e-8, 2)
    zt = (C >= zt_px - 0.005) & (pct >= 9.5)
    dt = (C <= dt_px + 0.005) & (pct <= -9.5)
    touch_fail = (H >= zt_px - 0.005) & (~zt)
    is_flat = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    one_word_zt = zt & is_flat
    one_word_dt = dt & is_flat

    ma5 = _rolling_mean(C, 5)
    ma10 = _rolling_mean(C, 10)
    ma20 = _rolling_mean(C, 20)
    ma60 = _rolling_mean(C, 60)
    ma20_prev5 = np.roll(ma20, 5); ma20_prev5[:5] = np.nan

    c_lag20 = np.roll(C, 20); c_lag20[:20] = np.nan
    c_lag60 = np.roll(C, 60); c_lag60[:60] = np.nan
    ret20 = (C - c_lag20) / np.where(c_lag20 > 0, c_lag20, np.nan) * 100.0
    ret60 = (C - c_lag60) / np.where(c_lag60 > 0, c_lag60, np.nan) * 100.0

    tr = np.maximum(H - L, np.maximum(np.abs(H - prev_C), np.abs(L - prev_C)))
    tr[0] = H[0] - L[0]
    atr14 = _rolling_mean(tr, 14)

    diff_c = np.diff(C, prepend=C[0])
    avg_g6 = _ema(np.maximum(diff_c, 0.0), 6)
    avg_l6 = _ema(np.maximum(-diff_c, 0.0), 6)
    rsi6 = 100.0 - 100.0 / (1.0 + avg_g6 / np.maximum(avg_l6, 1e-8))
    bias20 = (C - ma20) / np.where(ma20 > 0, ma20, np.nan) * 100.0

    hl_rng = np.maximum(H - L, 1e-6)
    close_hard = (C - L) / hl_rng
    upper_shd = (H - np.maximum(O, C)) / hl_rng
    ma5_v = _rolling_mean(V, 5)
    vr5 = V / np.maximum(ma5_v, 1e-6)

    up_v = np.where(C >= prev_C, V, 0.0)
    dn_v = np.where(C < prev_C, V, 0.0)
    up_cnt10 = _rolling_sum((C >= prev_C).astype(np.float64), 10)
    dn_cnt10 = _rolling_sum((C < prev_C).astype(np.float64), 10)
    up_dn_vr10 = (_rolling_sum(up_v, 10) / np.maximum(up_cnt10, 1.0)) / np.maximum(_rolling_sum(dn_v, 10) / np.maximum(dn_cnt10, 1.0), 1e-6)

    er20 = np.abs(C - c_lag20) / np.maximum(_rolling_sum(np.abs(diff_c), 20), 1e-6)

    hhv20 = _rolling_max(H, 20)
    llv20 = _rolling_min(L, 20)
    amp20 = (hhv20 - llv20) / np.maximum(llv20, 1e-6) * 100.0
    hhv120 = _rolling_max(H, 120)
    llv120 = _rolling_min(L, 120)
    pos120 = (C - llv120) / np.maximum(hhv120 - llv120, 1e-6)
    hhv20_prev = np.roll(hhv20, 1); hhv20_prev[0] = np.nan
    hhv60_prev = np.roll(_rolling_max(C, 60), 1); hhv60_prev[0] = np.nan

    est_amt_wan = C * V * 100.0 / 10000.0

    # 修复后的精确换手率：流通市值(亿)÷最新收盘价 还原流通手数，彻底告别 capital 单位误差
    last_c = float(C[-1]) if C[-1] > 0 else 10.0
    if float_mv > 0.5:
        float_lots = (float(float_mv) * 1e6) / last_c
        turn_est = (V / max(float_lots, 1.0)) * 100.0
    elif capital > 0:
        turn_est = (V / max(float(capital), 1.0)) * 100.0
    else:
        turn_est = np.full(n, 5.0, dtype=np.float64)
    turn_est = np.clip(turn_est, 0.0, 80.0)

    w_bull, w_macd_up = _compute_weekly_causal(dates, C)

    prev_zt = np.roll(zt, 1); prev_zt[0] = False
    prev_strong = np.roll(pct >= 5.0, 1); prev_strong[0] = False

    raw_signals = []
    for i in range(130, n - 1):
        c_i = float(C[i])
        if c_i < 2.2 or np.isnan(pct[i]) or np.isnan(ma60[i]) or est_amt_wan[i] < 1500.0:
            continue
        m5, m10, m20, m60_v = float(ma5[i]), float(ma10[i]), float(ma20[i]), float(ma60[i])
        pct_i = float(pct[i])
        vr5_i = float(vr5[i]) if not np.isnan(vr5[i]) else 1.0
        ch_i = float(close_hard[i])
        ushd_i = float(upper_shd[i])
        udv_i = float(up_dn_vr10[i]) if not np.isnan(up_dn_vr10[i]) else 1.0
        er_i = float(er20[i]) if not np.isnan(er20[i]) else 0.0
        amp_i = float(amp20[i]) if not np.isnan(amp20[i]) else 30.0
        r20_i = float(ret20[i]) if not np.isnan(ret20[i]) else 0.0
        r60_i = float(ret60[i]) if not np.isnan(ret60[i]) else 0.0
        p120_i = float(pos120[i]) if not np.isnan(pos120[i]) else 0.5
        t_i = float(turn_est[i])
        atr_i = float(atr14[i]) if not np.isnan(atr14[i]) else c_i * 0.03
        rsi6_i = float(rsi6[i])
        bias_i = float(bias20[i]) if not np.isnan(bias20[i]) else 0.0
        ma20_up = (not np.isnan(ma20_prev5[i])) and (m20 > float(ma20_prev5[i]))

        hits = []

        # F01: 底部蓄势 VCP 起爆
        ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
        if (not bool(zt[i])) and p120_i <= 0.40 and r60_i <= 22.0 and amp_i <= 18.0 and ma_spread <= 0.045:
            if (3.0 <= pct_i <= 8.8) and (1.4 <= vr5_i <= 3.8) and ch_i >= 0.70 and c_i > m20:
                hits.append(("F01_BOTTOM_VCP", round(85.0 - amp_i + udv_i * 5.0 + pct_i, 2), False))

        # F02: 底部圆弧抬升启动
        if (not bool(zt[i])) and p120_i <= 0.45 and r60_i <= 28.0 and ma20_up and udv_i >= 1.20:
            low_recent10 = float(np.min(L[i - 10:i]))
            low_prev30 = float(np.min(L[i - 45:i - 10]))
            if low_recent10 > low_prev30 * 1.02 and (not np.isnan(hhv20_prev[i])) and c_i >= float(hhv20_prev[i]) * 0.99:
                if (2.5 <= pct_i <= 8.8) and (1.2 <= vr5_i <= 3.5) and ch_i >= 0.68:
                    hits.append(("F02_ARC_BOTTOM", round(84.0 + udv_i * 6.0 - p120_i * 20.0, 2), False))

        # F03: 趋势主升缩量回踩（RPS60前25%）
        if (not bool(zt[i])) and (m10 > m20 > m60_v) and ma20_up and c_i >= m20 * 0.99:
            if (float(L[i]) <= m10 * 1.015) and (c_i >= m10 * 0.985) and (vr5_i <= 0.88) and (-3.5 <= pct_i <= 2.5) and ch_i >= 0.58:
                hits.append(("F03_TREND_PB", round(80.0 + er_i * 20.0 + udv_i * 4.0, 2), True))

        # F04: 强势主升浅踩5日线（RPS20前15%）
        if (not bool(zt[i])) and (m5 > m10 > m20 > m60_v) and (float(L[i]) <= m5 * 1.01) and (c_i >= m10 * 0.995):
            if (vr5_i <= 0.92) and (-4.0 <= pct_i <= 1.8) and (not bool(touch_fail[i])):
                hits.append(("F04_TREND_MA5", round(82.0 + r20_i * 0.3 + er_i * 15.0, 2), True))

        # F05: 低位锁筹换手首板（修复换手率后完整复活！）
        if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 and (2.0 <= t_i <= 16.0):
            prev_amp = float(amp20[i - 1]) if not np.isnan(amp20[i - 1]) else 25.0
            if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20:
                hits.append(("F05_ZT1_LOCK", round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), False))

        # F06: 涨停基因·N字反包
        if (not bool(zt[i])) and r60_i <= 45.0:
            zt_win = [k for k in range(max(0, i - 9), i - 1) if bool(zt[k])]
            if zt_win:
                z_k = zt_win[-1]
                if 2 <= (i - z_k) <= 7 and float(np.min(L[z_k + 1:i])) >= float(L[z_k]) * 0.975:
                    if (3.0 <= pct_i <= 8.8) and (1.2 <= vr5_i <= 3.6) and ch_i >= 0.70 and ushd_i < 0.25:
                        hits.append(("F06_ZT_N_WAVE", round(83.0 + pct_i + udv_i * 4.0, 2), False))

        # F07: 极端冰点错杀反弹
        if (not bool(zt[i])) and (not bool(dt[i])) and rsi6_i <= 24.0 and bias_i <= -10.5 and float(pct[i - 1]) < 0:
            if (ch_i >= 0.60) and (vr5_i >= 1.10) and (pct_i >= -2.0):
                hits.append(("F07_ICE_REV", round(85.0 - bias_i + (24.0 - rsi6_i), 2), False))

        # F08: 60日新高温和突破（RPS60前20%）
        if (not bool(zt[i])) and (not np.isnan(hhv60_prev[i])) and c_i > float(hhv60_prev[i]):
            if r20_i <= 24.0 and (1.3 <= vr5_i <= 3.2) and (3.0 <= pct_i <= 8.8) and ushd_i < 0.20 and ch_i >= 0.72:
                hits.append(("F08_NEW_HIGH", round(85.0 + er_i * 15.0 + udv_i * 4.0, 2), True))

        # F09: 突破缺口 / 放量阳包阴
        is_gap = (float(O[i]) > float(prev_H[i]) * 1.008) and (c_i > float(O[i])) and (ch_i >= 0.68) and (1.3 <= vr5_i <= 3.8) and r60_i <= 35.0
        is_engulf = (float(pct[i - 1]) <= -2.5) and (c_i > float(prev_O[i])) and (float(O[i]) <= float(prev_C[i]) * 1.005) and (float(V[i]) >= float(prev_V[i]) * 1.15) and (ch_i >= 0.72) and p120_i <= 0.55
        if (not bool(zt[i])) and (is_gap or is_engulf):
            hits.append(("F09_GAP_ENGULF", round(82.0 + pct_i + (5.0 if is_gap else 2.0), 2), False))

        # F10: 周日多周期共振主升
        if (not bool(zt[i])) and bool(w_bull[i]) and bool(w_macd_up[i]) and (m5 > m10 > m20) and er_i >= 0.28 and udv_i >= 1.15:
            if (2.5 <= pct_i <= 8.5) and (1.2 <= vr5_i <= 3.4) and ch_i >= 0.68 and r20_i <= 22.0:
                hits.append(("F10_WEEK_RESON", round(86.0 + er_i * 20.0 + udv_i * 4.0, 2), False))

        # F11: 小微盘高弹性动量（RPS20前20%）
        if (not bool(zt[i])) and (0.0 < float_mv < 50.0) and (m5 > m20) and (-3.0 <= pct_i <= 4.0) and (vr5_i <= 1.2) and ch_i >= 0.55:
            hits.append(("F11_SMALL_MOM", round(80.0 + r20_i * 0.4 - float_mv * 0.1, 2), True))

        # F12: 中大盘机构稳健趋势（RPS60前30%）
        if (not bool(zt[i])) and (float_mv >= 100.0) and (m10 > m20 > m60_v) and ma20_up and er_i >= 0.32 and udv_i >= 1.15:
            if (float(L[i]) <= m10 * 1.015) and (c_i >= m20 * 0.995) and (-2.5 <= pct_i <= 3.5) and (vr5_i <= 1.1):
                hits.append(("F12_BIG_INST", round(84.0 + er_i * 25.0 + udv_i * 5.0, 2), True))

        if not hits:
            continue

        fut = []
        end_k = min(n, i + 23)
        for k in range(i + 1, end_k):
            fut.append((
                dates[k],
                round(float(O[k]), 3), round(float(H[k]), 3), round(float(L[k]), 3), round(float(C[k]), 3),
                round(float(ma10[k]) if not np.isnan(ma10[k]) else float(C[k]), 3),
                1 if bool(zt[k]) else 0, 1 if bool(one_word_zt[k]) else 0, 1 if bool(one_word_dt[k]) else 0,
            ))
        if not fut:
            continue

        for strat, sc_val, need_rps in hits:
            raw_signals.append({
                "strat": strat, "code": code, "date": dates[i],
                "sig_close": round(c_i, 3), "atr14": round(atr_i, 3),
                "is_zt0": bool(zt[i]), "score": sc_val, "need_rps": need_rps,
                "r20": round(r20_i, 2), "r60": round(r60_i, 2), "fut": fut,
            })

    daily_meta = []
    for i in range(60, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_zt_i = 1 if bool(zt[i]) else 0
        is_dt_i = 1 if bool(dt[i]) else 0
        is_bomb_i = 1 if bool(touch_fail[i]) else 0
        amt_i = float(est_amt_wan[i]) if not np.isnan(est_amt_wan[i]) else 0.0
        pzt_p = float(pct[i]) if (bool(prev_zt[i]) and not np.isnan(pct[i])) else None
        pstrong_nuke = (1 if (not np.isnan(pct[i]) and pct[i] <= -4.0) else 0) if bool(prev_strong[i]) else None
        r20_v = float(ret20[i]) if not np.isnan(ret20[i]) else None
        r60_v = float(ret60[i]) if not np.isnan(ret60[i]) else None
        daily_meta.append((d, is_up, is_zt_i, is_dt_i, is_bomb_i, amt_i, pzt_p, pstrong_nuke, r20_v, r60_v))

    return code, daily_meta, raw_signals


def simulate_alpha_trade(ev, entry_mode, exit_mode):
    """严格因果 + A股 T+1 + 一字涨停买不到 + 一字跌停卖不出顺延 + 滑点0.25% + 双边费0.20%"""
    sig_close = ev["sig_close"]
    fut = ev["fut"]
    atr14 = max(ev["atr14"], sig_close * 0.015)
    if not fut or sig_close <= 0:
        return None

    d1, o1, h1, l1, c1, ma10_1, zt1, ow_zt1, ow_dt1 = fut[0]
    open_pct = (o1 - sig_close) / sig_close * 100.0
    entry_px = None
    buy_date = None
    start_sell_idx = 1

    if entry_mode == "M1_T0_CLOSE":
        if ev["is_zt0"]:
            return None
        entry_px = sig_close * (1.0 + BUY_SLIP_PCT / 100.0)
        buy_date = ev["date"]
        start_sell_idx = 0
    else:
        if ow_zt1:
            return None
        buy_date = d1
        start_sell_idx = 1
        if entry_mode == "M2_T1_DIP15":
            if -3.5 <= open_pct <= 1.5:
                dip = round(sig_close * 0.985, 2)
                if l1 <= dip + 1e-4:
                    entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M3_T1_OPEN":
            if -3.0 <= open_pct <= 2.5:
                entry_px = o1 * (1.0 + BUY_SLIP_PCT / 100.0)
        elif entry_mode == "M4_T1_BREAK":
            if -1.5 <= open_pct <= 3.5:
                brk = round(sig_close * 1.015, 2)
                if h1 >= brk - 1e-4:
                    entry_px = max(o1, brk) * (1.0 + BUY_SLIP_PCT / 100.0)

    if entry_px is None or entry_px <= 0:
        return None

    def _try_exit(raw_px, dt, hold_days, ow_dt_flag):
        if ow_dt_flag:
            return None
        net = (raw_px - entry_px) / entry_px * 100.0 - FEE_PCT
        return {"buy_date": buy_date, "exit_date": dt, "net": round(net, 3), "days": hold_days}

    stop45 = entry_px * 0.955
    be_px = entry_px * 1.002
    pending = False

    if exit_mode == "X5_T3_FAST":
        stop40 = entry_px * 0.960
        tp45 = entry_px * 1.045
        for k in range(start_sell_idx, min(len(fut), start_sell_idx + 8)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_sell_idx == 0 else 0)
            if pending:
                r = _try_exit(o, dt, hd, ow_dt)
                if r: return r
                continue
            if o <= stop40:
                r = _try_exit(o, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if l <= stop40 and not is_zt:
                r = _try_exit(stop40, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if h >= tp45:
                return _try_exit(max(o, tp45), dt, hd, False)
            if hd >= 3 and not is_zt:
                r = _try_exit(c, dt, hd, ow_dt)
                if r: return r
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    if exit_mode == "X1_T5_SELL7":
        split30 = entry_px * 1.030
        tp70 = entry_px * 1.070
        half_sold = False
        half_px = 0.0
        for k in range(start_sell_idx, min(len(fut), start_sell_idx + 10)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_sell_idx == 0 else 0)
            if pending:
                if not ow_dt:
                    avg_ex = ((half_px + o) / 2.0) if half_sold else o
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
                continue
            if not half_sold:
                if o <= stop45:
                    if not ow_dt:
                        return {"buy_date": buy_date, "exit_date": dt, "net": round((o - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
                    pending = True; continue
                if l <= stop45 and h < split30:
                    if not ow_dt:
                        return {"buy_date": buy_date, "exit_date": dt, "net": round(-4.5 - FEE_PCT, 3), "days": hd}
                    pending = True; continue
                if h >= split30:
                    half_sold = True
                    half_px = max(o, split30)
                    if h >= tp70:
                        avg_ex = (half_px + max(o, tp70)) / 2.0
                        return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
            else:
                if o <= be_px:
                    if not ow_dt:
                        avg_ex = (half_px + o) / 2.0
                        return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
                    pending = True; continue
                if h >= tp70:
                    avg_ex = (half_px + tp70) / 2.0
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
                if l <= be_px and not is_zt:
                    if not ow_dt:
                        avg_ex = (half_px + be_px) / 2.0
                        return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
                    pending = True; continue
            if hd >= 5 and not is_zt:
                if not ow_dt:
                    avg_ex = ((half_px + c) / 2.0) if half_sold else c
                    return {"buy_date": buy_date, "exit_date": dt, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": hd}
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        avg_ex = ((half_px + c_l) / 2.0) if half_sold else c_l
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    if exit_mode == "X2_T10_ATR":
        atr_stop = max(entry_px - 1.8 * atr14, entry_px * 0.925)
        peak = entry_px if start_sell_idx == 0 else max(entry_px, h1)
        be_armed = peak >= entry_px * 1.07
        for k in range(start_sell_idx, min(len(fut), start_sell_idx + 14)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_sell_idx == 0 else 0)
            if pending:
                r = _try_exit(o, dt, hd, ow_dt)
                if r: return r
                continue
            peak = max(peak, h)
            floor_px = be_px if be_armed else atr_stop
            if peak >= entry_px * 1.10:
                floor_px = max(floor_px, peak * 0.95)
            if o <= floor_px:
                r = _try_exit(o, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if l <= floor_px and not is_zt:
                r = _try_exit(floor_px, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if h >= entry_px * 1.07:
                be_armed = True
            if hd >= 10 and not is_zt:
                r = _try_exit(c, dt, hd, ow_dt)
                if r: return r
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    if exit_mode == "X3_T20_MA10":
        hard_stop = entry_px * 0.940
        peak = entry_px if start_sell_idx == 0 else max(entry_px, h1)
        for k in range(start_sell_idx, len(fut)):
            dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
            hd = k + (1 if start_sell_idx == 0 else 0)
            if pending:
                r = _try_exit(o, dt, hd, ow_dt)
                if r: return r
                continue
            peak = max(peak, h)
            if o <= hard_stop:
                r = _try_exit(o, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if l <= hard_stop and not is_zt:
                r = _try_exit(hard_stop, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if peak >= entry_px * 1.05 and c < m10 and not is_zt:
                r = _try_exit(c, dt, hd, ow_dt)
                if r: return r
                pending = True; continue
            if hd >= 20 and not is_zt:
                r = _try_exit(c, dt, hd, ow_dt)
                if r: return r
                pending = True
        dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
        return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}

    # X4_T20_TRAIL
    hard_stop = entry_px * 0.950
    peak = entry_px if start_sell_idx == 0 else max(entry_px, h1)
    for k in range(start_sell_idx, len(fut)):
        dt, o, h, l, c, m10, is_zt, ow_zt, ow_dt = fut[k]
        hd = k + (1 if start_sell_idx == 0 else 0)
        if pending:
            r = _try_exit(o, dt, hd, ow_dt)
            if r: return r
            continue
        peak = max(peak, h)
        floor_px = max(hard_stop, peak * 0.940) if peak >= entry_px * 1.04 else hard_stop
        if o <= floor_px:
            r = _try_exit(o, dt, hd, ow_dt)
            if r: return r
            pending = True; continue
        if l <= floor_px and not is_zt:
            r = _try_exit(floor_px, dt, hd, ow_dt)
            if r: return r
            pending = True; continue
        if hd == 3 and c < entry_px * 0.995 and not is_zt:
            r = _try_exit(c, dt, hd, ow_dt)
            if r: return r
            pending = True; continue
        if hd >= 20 and not is_zt:
            r = _try_exit(c, dt, hd, ow_dt)
            if r: return r
            pending = True
    dt_l, _, _, _, c_l, _, _, _, _ = fut[-1]
    return {"buy_date": buy_date, "exit_date": dt_l, "net": round((c_l - entry_px) / entry_px * 100.0 - FEE_PCT, 3), "days": len(fut)}


def _calc_stats(trades):
    cnt = len(trades)
    if cnt == 0:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "pl": 0.0, "max_cl": 0, "sum": 0.0}
    nets = [t["net"] for t in trades]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    win_r = round(len(wins) / cnt * 100.0, 1)
    avg_n = round(sum(nets) / cnt, 2)
    avg_w = (sum(wins) / len(wins)) if wins else 0.0
    avg_l = abs(sum(losses) / len(losses)) if losses else 0.01
    pl = round(avg_w / max(avg_l, 0.01), 2)
    max_cl = cur = 0
    for x in nets:
        if x <= 0:
            cur += 1
            if cur > max_cl: max_cl = cur
        else:
            cur = 0
    return {"cnt": cnt, "win": win_r, "avg": avg_n, "pl": pl, "max_cl": max_cl, "sum": round(sum(nets), 1)}


def evaluate_wf_combo(events, gate_fn, entry_mode, exit_mode, split_date, slice_bounds, bull250_map=None):
    """严格 6年 Walk-Forward(60% IS + 40% OOS) + 12半年度切片 + 牛熊线上下分体统计"""
    by_day = {}
    for ev in events:
        if gate_fn(ev["date"]):
            by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:5]
        for ev in day_list:
            sim = simulate_alpha_trade(ev, entry_mode, exit_mode)
            if sim is not None:
                sim["code"] = ev["code"]
                sim["sig_date"] = d
                trades.append(sim)

    if len(trades) < 30:
        return None

    is_tr = [t for t in trades if t["sig_date"] <= split_date]
    oos_tr = [t for t in trades if t["sig_date"] > split_date]
    st_all = _calc_stats(trades)
    st_is = _calc_stats(is_tr)
    st_oos = _calc_stats(oos_tr)

    # 牛市期(SH>=MA250) vs 熊市期(SH<MA250) 分体统计
    if bull250_map:
        st_bull = _calc_stats([t for t in trades if bull250_map.get(t["sig_date"], True)])
        st_bear = _calc_stats([t for t in trades if not bull250_map.get(t["sig_date"], True)])
    else:
        st_bull = _calc_stats([])
        st_bear = _calc_stats([])

    half_n = len(slice_bounds)
    oos_start_idx = half_n // 2
    h_stats = []
    pos_all = 0
    pos_oos = 0
    for idx_h, (ds, de) in enumerate(slice_bounds):
        sub = [t["net"] for t in trades if ds <= t["sig_date"] <= de]
        av = round(sum(sub) / len(sub), 2) if sub else 0.0
        if sub and av > 0:
            pos_all += 1
            if idx_h >= oos_start_idx:
                pos_oos += 1
        h_stats.append({"h": f"H{idx_h + 1}", "cnt": len(sub), "avg": av})

    need_pos_all = MIN_HALF_POS_ALL if half_n >= 12 else 6
    need_pos_oos = MIN_HALF_POS_OOS if half_n >= 12 else 3
    c_n = (st_all["cnt"] >= MIN_TOTAL_TRADES) and (st_oos["cnt"] >= MIN_OOS_TRADES)
    c_ev = (st_is["avg"] > 0.0) and (st_oos["avg"] >= MIN_OOS_AVG)
    c_wr = (st_oos["win"] >= MIN_OOS_WIN_STD) or (st_oos["win"] >= MIN_OOS_WIN_RR and st_oos["pl"] >= MIN_OOS_PL_RR)
    c_st = (pos_all >= need_pos_all) and (pos_oos >= need_pos_oos)
    passed = bool(c_n and c_ev and c_wr and c_st)

    fails = []
    if not c_n: fails.append(f"样本不足(全{st_all['cnt']}/盲{st_oos['cnt']})")
    if not c_ev: fails.append(f"期望不达标(训{st_is['avg']:+.2f}%/盲{st_oos['avg']:+.2f}%)")
    if not c_wr: fails.append(f"盲测胜率/盈亏比不足(胜{st_oos['win']}%/比{st_oos['pl']})")
    if not c_st: fails.append(f"半年度不稳(全{pos_all}/{half_n}·盲{pos_oos}/{half_n - oos_start_idx})")

    return {
        "all": st_all, "is": st_is, "oos": st_oos, "bull": st_bull, "bear": st_bear,
        "pos_all": pos_all, "pos_oos": pos_oos, "half_n": half_n, "h_stats": h_stats,
        "passed": passed, "fails": fails, "trades": trades,
    }


def simulate_portfolio_curve(trade_lists_with_tags, all_dates, max_slots=5, start_date=None, use_cl_throttle=True):
    """多槽等权 + 连亏3笔自动半仓护盾资金曲线模拟（含2021~2026逐年收益）"""
    orders = []
    for tag, trs in trade_lists_with_tags:
        for t in trs:
            if start_date and t["buy_date"] <= start_date:
                continue
            orders.append((t["buy_date"], t["exit_date"], t["net"], tag))
    if not orders:
        return {"trades": 0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "yearly": {}}

    orders.sort(key=lambda x: x[0])
    base_w = 1.0 / float(max_slots)
    eq = peak = 1.0
    max_dd = 0.0
    active = []
    used = consec_loss = 0
    yr_s, yr_e = {}, {}

    for d_in, d_out, net_p, tag in orders:
        active = [ex for ex in active if ex > d_in]
        if len(active) >= max_slots:
            continue
        yr = d_in[:4]
        if yr not in yr_s: yr_s[yr] = eq
        w = (base_w * 0.5) if (use_cl_throttle and consec_loss >= 3) else base_w
        eq *= (1.0 + w * (net_p / 100.0))
        yr_e[yr] = eq
        active.append(d_out)
        used += 1
        consec_loss = 0 if net_p > 0 else (consec_loss + 1)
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
        "trades": used, "ret": round(tot_ret, 2), "cagr": round(cagr, 2),
        "dd": round(max_dd, 2), "calmar": round(cagr / max(max_dd, 0.5), 2), "yearly": yearly,
    }


def calc_pairwise_corr(named_trades, eval_dates):
    if len(named_trades) < 2:
        return {}
    df_c = pd.DataFrame(0.0, index=eval_dates, columns=[nm for nm, _ in named_trades])
    for nm, trs in named_trades:
        for t in trs:
            ed = t["exit_date"]
            if ed in df_c.index:
                df_c.at[ed, nm] += t["net"]
    cm = df_c.corr().fillna(0.0)
    out = {}
    names = list(cm.columns)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            out[f"{names[i]} vs {names[j]}"] = round(float(cm.iloc[i, j]), 3)
    return out


def build_copy_text(rep):
    g_days = rep.get("gate_day_counts") or {}
    lines = [
        "【🏭 Alpha Factory V2.0 · 6年全牛熊 + 三档牛熊线(MA60/120/250)全主板盲测成绩单】",
        f"生成时间：{rep['generated_at']} | 股票池：{rep['stock_count']}只全主板 | 区间：{rep['date_range']}",
        f"Walk-Forward切分：训练期(IS 60%) ≤ {rep['split_date']} | 纯盲测期(OOS 40%) > {rep['split_date']} | 年线(MA250)上方占 {rep.get('bull250_pct', 0)}% 交易日",
        f"牛熊线滤网有效天数：G0={g_days.get('G0_RAW','-')} | G1(20线)={g_days.get('G1_V18_BULL','-')} | G2(MA60+G1)={g_days.get('G2_MA60_G1','-')} | G3(MA60+量)={g_days.get('G3_MA60_VOL','-')} | G4(MA120)={g_days.get('G4_MA120_HALF','-')} | G5(MA250)={g_days.get('G5_MA250_YEAR','-')} | G6(MA250严)={g_days.get('G6_MA250_STRICT','-')} | G7(纯熊)={g_days.get('G7_BEAR_ONLY','-')}",
        f"总穷举：{rep['total_combos']}组(12策略×8牛熊线滤网×4买法×5卖法) | ✅通过6年OOS红线：{rep['passed_count']}组",
        "",
        "=== 一、6年全牛熊 Top3 优胜正交拼盘（5槽20% + 连亏3笔自动半仓） ===",
    ]
    pf = rep.get("ortho_portfolio") or {}
    if pf:
        lines.append(f"拼盘成员：{' + '.join(pf.get('members', []))}")
        f_all, f_oos = pf.get("full", {}), pf.get("oos", {})
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f_all.get("yearly") or {}).items())
        lines.append(f"- 6年全周期：{f_all.get('trades',0)}笔 | 累计 {f_all.get('ret',0):+.1f}% | 年化 {f_all.get('cagr',0):+.1f}% | 回撤 -{f_all.get('dd',0):.2f}% | 卡玛 {f_all.get('calmar',0)} [{yr_s}]")
        lines.append(f"- 纯盲测(后40%)：{f_oos.get('trades',0)}笔 | 累计 {f_oos.get('ret',0):+.1f}% | 年化 {f_oos.get('cagr',0):+.1f}% | 回撤 -{f_oos.get('dd',0):.2f}% | 卡玛 {f_oos.get('calmar',0)}")
        corrs = pf.get("corr") or {}
        if corrs:
            lines.append("- 日收益相关系数：" + " | ".join(f"{k}={v:+.2f}" for k, v in corrs.items()))

    lines.append("")
    lines.append("=== 二、12大策略家族 6年穿越牛熊最佳表现（含牛市线上下分体战绩） ===")
    for r in (rep.get("strat_bests") or []):
        st = "✅OOS通过" if r["passed"] else f"❌{r['fails'][0]}"
        b_s = f"年线上:{r['bull']['avg']:+.2f}%({r['bull']['cnt']}笔)/年线下:{r['bear']['avg']:+.2f}%({r['bear']['cnt']}笔)"
        lines.append(
            f"- {r['strat']}({r['strat_name']}) | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> 全{r['all']['cnt']}笔(胜{r['all']['win']}%/均{r['all']['avg']:+.2f}%) | 训均{r['is']['avg']:+.2f}% | "
            f"盲{r['oos']['cnt']}笔(胜{r['oos']['win']}%/均{r['oos']['avg']:+.2f}%/比{r['oos']['pl']}/连亏{r['oos']['max_cl']}) | "
            f"{r['pos_all']}/{r['half_n']}正(盲{r['pos_oos']}/{r['half_n']//2}) | {b_s} | {st}"
        )

    lines.append("")
    lines.append("=== 三、6年全牛熊 OOS 盲测总榜 TOP 25 ===")
    for idx, r in enumerate((rep.get("leaderboard") or [])[:25], 1):
        st = "✅PASS" if r["passed"] else f"❌{r['fails'][0]}"
        lines.append(
            f"{idx:02d}. {st} | {r['strat']} | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> 全{r['all']['cnt']}笔 训均{r['is']['avg']:+.2f}% | 盲{r['oos']['cnt']}笔 胜{r['oos']['win']}% 均{r['oos']['avg']:+.2f}% 比{r['oos']['pl']} 连亏{r['oos']['max_cl']} | {r['pos_all']}/{r['half_n']}正(盲{r['pos_oos']}/{r['half_n']//2})"
        )

    lines.append("")
    lines.append("请16人投研委员会基于以上6年完整牛熊 + 三档牛熊线盲测成绩单，裁决：1)哪几个家族真正穿越了2021~2026完整牛熊；2)MA60/MA120/MA250哪条牛熊线最有效；3)第2批6年极致安全消融应锁定哪些核心！")
    return "\n".join(lines)


def render_html(rep):
    esc = html.escape
    copy_txt = build_copy_text(rep)
    pf = rep.get("ortho_portfolio") or {}
    f_all, f_oos = pf.get("full", {}), pf.get("oos", {})
    yr_s = " / ".join(f"{y}:{v:+.1f}%" for y, v in (f_all.get("yearly") or {}).items()) or "-"
    corr_str = " ｜ ".join(f"{k}: <b>{v:+.2f}</b>" for k, v in (pf.get("corr") or {}).items()) or "-"

    rows_html = []
    for idx, r in enumerate(rep["leaderboard"][:45], 1):
        badge = '<span class="ok">✅ 6年PASS</span>' if r["passed"] else f'<span class="bad">❌ {esc(r["fails"][0])}</span>'
        bb = f"牛{r['bull']['avg']:+.1f}%({r['bull']['cnt']}) / 熊{r['bear']['avg']:+.1f}%({r['bear']['cnt']})"
        rows_html.append(
            f"<tr class='{'pass-row' if r['passed'] else ''}'>"
            f"<td>{idx}</td>"
            f"<td style='text-align:left;'><b>{esc(r['strat_name'])}</b><div class='sub'>{esc(r['gate_name'])}</div></td>"
            f"<td>{esc(r['entry_name'])}<div class='sub'>{esc(r['exit_name'])}</div></td>"
            f"<td><b>{r['all']['cnt']}</b><div class='sub'>盲{r['oos']['cnt']}笔</div></td>"
            f"<td><b>{r['oos']['win']}%</b><div class='sub'>全{r['all']['win']}%</div></td>"
            f"<td class='{'up' if r['oos']['avg'] > 0 else 'dn'}'><b>{r['oos']['avg']:+.2f}%</b><div class='sub'>训{r['is']['avg']:+.2f}%</div></td>"
            f"<td>{r['oos']['pl']}<div class='sub'>连亏{r['oos']['max_cl']}</div></td>"
            f"<td><b>{r['pos_all']}/{r['half_n']}正</b><div class='sub'>盲{r['pos_oos']}/{r['half_n']//2} · {esc(bb)}</div></td>"
            f"<td>{badge}</td>"
            f"</tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🏭 Alpha Factory V2.0 · 6年全牛熊+牛熊线盲测总榜</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1380px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 260px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; }}
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 12px; font-size: 12.5px; line-height: 1.7; }}
    .tbox {{ overflow-x: auto; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 1040px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    tr.pass-row td {{ background: rgba(20, 83, 45, 0.26); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🏭 Alpha Factory V2.0 · 6年全牛熊(2021~2026) + 三档牛熊线盲测总榜</h1>
      <a class="btn-sub" href="./index.html">← 返回主驾驶舱</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制6年全牛熊成绩单发给委员会</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制6年全牛熊成绩单！切回聊天框直接粘贴发给我即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="sum-box">
      • <b>样本与6年牛熊跨度</b>：{rep["stock_count"]} 只全主板非ST ｜ {esc(rep["date_range"])} ｜ <b>训练(60%) ≤ {esc(rep["split_date"])} ＜ 纯盲测(40%)</b> ｜ 上证在250日年线上方占比 <b>{rep.get("bull250_pct", 0)}%</b><br>
      • <b>全维度赛马规模</b>：<b>{rep["total_combos"]}</b> 组（12正交策略 × 8牛熊线滤网 × 4买法 × 5卖法，F05换手已修复），跨过 6年 OOS 红线共 <b style="color:#4ade80;">{rep["passed_count"]}</b> 组！<br>
      • <b>Top3 优胜正交拼盘（5槽20% + 连亏3笔自动半仓）</b>：{esc(" + ".join(pf.get("members", [])))}<br>
        ↳ 6年全周期：累计 <b class="up">{f_all.get("ret",0):+.1f}%</b> · 年化 <b>{f_all.get("cagr",0):+.1f}%</b> · 回撤 <b class="dn">-{f_all.get("dd",0):.2f}%</b> · 卡玛 <b>{f_all.get("calmar",0)}</b> ｜ 逐年：{esc(yr_s)}<br>
        ↳ 纯盲测(后40%)：累计 <b class="up">{f_oos.get("ret",0):+.1f}%</b> · 年化 <b>{f_oos.get("cagr",0):+.1f}%</b> · 回撤 <b class="dn">-{f_oos.get("dd",0):.2f}%</b> ｜ 相关性：{corr_str}
    </div>
    <div class="tbox">
      <table>
        <thead>
          <tr><th>#</th><th>策略家族 / 牛熊线滤网</th><th>买法 / 卖法</th><th>总/盲笔数</th><th>盲/全胜率</th><th>盲/训均益</th><th>盲盈亏比/连亏</th><th>12半年度 & 牛熊分体</th><th>6年验收</th></tr>
        </thead>
        <tbody>{"".join(rows_html)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 一键复制6年全牛熊成绩单发给委员会"; }}, 3500); }} showCopyToast("✅ 已复制6年全牛熊成绩单！切回聊天框直接粘贴发给我即可。"); }};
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


def load_or_download_dataset():
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_file = os.path.join(CACHE_DIR, f"mb_dataset_{DAYS}d.pkl.gz")
    if USE_CACHE and os.path.exists(cache_file):
        age_days = (time.time() - os.path.getmtime(cache_file)) / 86400.0
        if age_days <= 6.5:
            try:
                with gzip.open(cache_file, "rb") as f:
                    obj = pickle.load(f)
                if len(obj.get("stocks", [])) >= 1500:
                    print(f"⚡ 命中6年全主板行情缓存（{len(obj['stocks'])} 只 × {DAYS}日，缓存龄 {age_days:.1f}天），0秒跳过下载！", flush=True)
                    return obj
            except Exception as e:
                print(f"⚠️ 缓存读取失败将重下：{e}", flush=True)

    t0 = time.time()
    idx_days = DAYS + 260  # 指数额外多拉 260 日确保 250 日年线从评测首日即精确就绪！
    print(f"🌐 开始拉取全沪深主板非ST股票 × {DAYS} 日（6年完整牛熊）+ 指数 {idx_days} 日（预热250日年线）...", flush=True)
    sh_rows = fetch_long_kline("sh000001", days=idx_days)
    hs300_rows = fetch_long_kline("sh000300", days=idx_days)
    zz1000_rows = fetch_long_kline("sh000852", days=idx_days)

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
        if "ST" in nm or nm.startswith("S") or "退" in nm or float(q.get("close") or 0) < 2.0:
            continue
        targets.append({
            "code": str(q["code"]), "symbol": str(q["symbol"]),
            "float_mv": float(q.get("float_mv") or 0.0), "capital": float(q.get("capital") or 0.0),
        })
    targets.sort(key=lambda x: x["code"])
    targets = targets[:MAX_STOCKS]
    print(f"📊 沪深主板非ST共 {len(targets)} 只全覆盖，28线程并发 3 段拉取 ~{DAYS} 日前复权K线...", flush=True)

    stocks = []
    def _dl(item):
        rows = fetch_long_kline(item["symbol"], days=DAYS)
        if not rows or len(rows) < 260:
            return None
        return (item["code"], item["float_mv"], item["capital"], rows)

    with ThreadPoolExecutor(max_workers=28) as ex:
        for fut in as_completed([ex.submit(_dl, it) for it in targets]):
            r = fut.result()
            if r is not None:
                stocks.append(r)

    print(f"✅ 成功拉取 {len(stocks)} 只6年全主板日K（耗时 {time.time() - t0:.1f}s）", flush=True)
    dataset = {"sh": sh_rows or [], "hs300": hs300_rows or [], "zz1000": zz1000_rows or [], "stocks": stocks}
    if USE_CACHE and len(stocks) >= 1000:
        try:
            with gzip.open(cache_file, "wb") as f:
                pickle.dump(dataset, f, protocol=pickle.HIGHEST_PROTOCOL)
            print(f"💾 已写入6年行情缓存：{cache_file}（第2批安全消融将0秒加载）", flush=True)
        except Exception as e:
            print(f"⚠️ 写入缓存跳过：{e}", flush=True)
    return dataset


def _build_index_regime(rows):
    """构建上证 MA20 / MA60 / MA120 / MA250(年线牛熊分界线) 与 MA20 斜率表"""
    if not rows:
        return {}
    dates = [r[0] for r in rows]
    c = np.array([r[4] for r in rows], dtype=np.float64)
    m20 = _rolling_mean(c, 20)
    m60 = _rolling_mean(c, 60)
    m120 = _rolling_mean(c, 120)
    m250 = _rolling_mean(c, 250)
    m20_p5 = np.roll(m20, 5); m20_p5[:5] = np.nan
    out = {}
    for i, d in enumerate(dates):
        b20 = bool(not np.isnan(m20[i]) and c[i] >= m20[i])
        b60 = bool(not np.isnan(m60[i]) and c[i] >= m60[i])
        b120 = bool(not np.isnan(m120[i]) and c[i] >= m120[i])
        b250 = bool(not np.isnan(m250[i]) and c[i] >= m250[i])
        sl20 = ((m20[i] - m20_p5[i]) / m20_p5[i] * 100.0) if (not np.isnan(m20[i]) and not np.isnan(m20_p5[i]) and m20_p5[i] > 0) else 0.0
        out[d] = {
            "bull20": b20, "bull60": b60, "bull120": b120, "bull250": b250,
            "ma60_safe": bool(b60 and sl20 >= -0.40),
        }
    return out


def main():
    t0 = time.time()
    dataset = load_or_download_dataset()
    stocks = dataset["stocks"]
    if len(stocks) < 100:
        print("❌ 有效股票数量不足，退出。", flush=True)
        return

    sh_reg = _build_index_regime(dataset["sh"])

    t1 = time.time()
    day_stat = {}
    day_r20, day_r60 = {}, {}
    all_raw_events = []

    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_stock_features, stocks, chunksize=40):
            if res is None:
                continue
            code, d_meta, raw_evs = res
            all_raw_events.extend(raw_evs)
            for d, is_up, is_zt, is_dt, is_bomb, amt_i, pzt_p, ps_nk, r20_v, r60_v in d_meta:
                st = day_stat.get(d)
                if st is None:
                    st = [0, 0, 0, 0, 0, 0.0, 0.0, 0, 0, 0]
                    day_stat[d] = st
                st[0] += 1; st[1] += is_up; st[2] += is_zt; st[3] += is_dt; st[4] += is_bomb; st[5] += amt_i
                if pzt_p is not None: st[6] += pzt_p; st[7] += 1
                if ps_nk is not None: st[8] += ps_nk; st[9] += 1
                if r20_v is not None: day_r20.setdefault(d, []).append(r20_v)
                if r60_v is not None: day_r60.setdefault(d, []).append(r60_v)

    print(f"⚙️ 6年向量化特征提取完成（耗时 {time.time() - t1:.1f}s，候选事件 {len(all_raw_events)} 条）", flush=True)

    # 跳过开头70天(总预热约130天，使评测起点精准落在近6完整自然年)
    raw_valid_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(stocks) * 0.30))
    all_dates = raw_valid_dates[70:] if len(raw_valid_dates) > 350 else raw_valid_dates
    if len(all_dates) < 200:
        print("❌ 有效交易日不足 200 天，退出。", flush=True)
        return

    rps20_q80, rps20_q85 = {}, {}
    rps60_q70, rps60_q75, rps60_q80 = {}, {}, {}
    for d in all_dates:
        if d in day_r20:
            a20 = np.array(day_r20[d], dtype=np.float64)
            rps20_q80[d] = float(np.percentile(a20, 80)); rps20_q85[d] = float(np.percentile(a20, 85))
        if d in day_r60:
            a60 = np.array(day_r60[d], dtype=np.float64)
            rps60_q70[d] = float(np.percentile(a60, 70)); rps60_q75[d] = float(np.percentile(a60, 75)); rps60_q80[d] = float(np.percentile(a60, 80))

    eval_date_set = set(all_dates)
    ev_by_strat = {sk: [] for sk in STRATEGY_NAMES}
    for ev in all_raw_events:
        sk, d = ev["strat"], ev["date"]
        if d not in eval_date_set:
            continue
        if ev["need_rps"]:
            if sk == "F03_TREND_PB" and ev["r60"] < rps60_q75.get(d, 999): continue
            if sk == "F04_TREND_MA5" and ev["r20"] < rps20_q85.get(d, 999): continue
            if sk == "F08_NEW_HIGH" and ev["r60"] < rps60_q80.get(d, 999): continue
            if sk == "F11_SMALL_MOM" and ev["r20"] < rps20_q80.get(d, 999): continue
            if sk == "F12_BIG_INST" and ev["r60"] < rps60_q70.get(d, 999): continue
        ev_by_strat[sk].append(ev)

    mkt_day = {}
    bull250_map = {}
    up_hist, amt_hist = [], []
    for d in raw_valid_dates:
        tot, up, zt_c, dt_c, bomb_c, amt_sum, pzt_s, pzt_n, ps_nk_s, ps_nk_n = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3_up = sum(up_hist[-3:]) / len(up_hist[-3:])
        amt_hist.append(amt_sum)
        vol_ratio = amt_sum / max(sum(amt_hist[-20:]) / len(amt_hist[-20:]), 1.0)
        strong_loss_r = (ps_nk_s / ps_nk_n * 100.0) if ps_nk_n >= 5 else 0.0
        sh_m = sh_reg.get(d, {})
        b250 = sh_m.get("bull250", True)
        bull250_map[d] = b250
        mkt_day[d] = {
            "sh_bull20": sh_m.get("bull20", True),
            "sh_bull60": sh_m.get("bull60", True),
            "sh_ma60_safe": sh_m.get("ma60_safe", True),
            "sh_bull120": sh_m.get("bull120", True),
            "sh_bull250": b250,
            "up_r": up_r, "ma3_up": ma3_up, "vol_ratio": vol_ratio,
            "dt_cnt": dt_c, "strong_loss_r": strong_loss_r,
            "is_fri": (datetime.date.fromisoformat(d).weekday() == 4),
        }

    # 切分 60% IS + 40% OOS，构造 12 个等长半年度切片（6个IS + 6个OOS）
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

    slice12_bounds = _split_k(is_dates, 6) + _split_k(oos_dates, 6)

    def _gate_fn(gk):
        def _fn(d):
            m = mkt_day.get(d)
            if not m: return False
            if gk == "G0_RAW": return True
            if gk == "G1_V18_BULL":
                return m["sh_bull20"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if gk == "G2_MA60_G1":
                return m["sh_ma60_safe"] and m["sh_bull20"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if gk == "G3_MA60_VOL":
                return m["sh_ma60_safe"] and m["sh_bull20"] and m["vol_ratio"] >= 0.95 and m["dt_cnt"] < 30
            if gk == "G4_MA120_HALF":
                return m["sh_bull120"] and m["sh_bull20"] and m["dt_cnt"] < 25 and m["strong_loss_r"] < 35.0
            if gk == "G5_MA250_YEAR":
                return m["sh_bull250"] and m["sh_bull20"] and m["dt_cnt"] < 30
            if gk == "G6_MA250_STRICT":
                return m["sh_bull250"] and m["sh_bull60"] and m["sh_bull20"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            return not m["sh_bull250"]
        return _fn

    t2 = time.time()
    leaderboard = []
    total_combos = 0
    for sk, s_name in STRATEGY_NAMES.items():
        evs = ev_by_strat[sk]
        for gk, g_name in GATE_NAMES.items():
            gfn = _gate_fn(gk)
            for ek, e_name in ENTRY_NAMES.items():
                for xk, x_name in EXIT_NAMES.items():
                    total_combos += 1
                    res = evaluate_wf_combo(evs, gfn, ek, xk, split_date, slice12_bounds, bull250_map=bull250_map)
                    if res is None:
                        continue
                    leaderboard.append({
                        "strat": sk, "strat_name": s_name, "gate": gk, "gate_name": g_name,
                        "entry": ek, "entry_name": e_name, "exit": xk, "exit_name": x_name, **res,
                    })

    # 改进排序：OOS通过 > 训练&盲测双正(严防熊市狂亏伪优胜) > 盲测半年度正数 > 全周期半年度正数 > 盲测均益
    leaderboard.sort(
        key=lambda x: (
            1 if x["passed"] else 0,
            1 if (x["is"]["avg"] > 0.0 and x["oos"]["avg"] > 0.0) else 0,
            x["pos_oos"], x["pos_all"], x["oos"]["avg"], x["all"]["avg"],
        ),
        reverse=True,
    )

    strat_bests = []
    seen_s = set()
    for rec in leaderboard:
        if rec["strat"] not in seen_s:
            seen_s.add(rec["strat"])
            strat_bests.append(rec)

    top3_ortho = [r for r in strat_bests if r["gate"] != "G7_BEAR_ONLY"][:3]
    ortho_pf = {}
    if top3_ortho:
        named_tr = [(f"{r['strat']}|{r['gate']}|{r['entry']}|{r['exit']}", r["trades"]) for r in top3_ortho]
        ortho_pf = {
            "members": [f"{r['strat']}({r['gate']}/{r['entry']}/{r['exit']})" for r in top3_ortho],
            "full": simulate_portfolio_curve(named_tr, all_dates, max_slots=5, start_date=None, use_cl_throttle=True),
            "oos": simulate_portfolio_curve(named_tr, all_dates, max_slots=5, start_date=split_date, use_cl_throttle=True),
            "corr": calc_pairwise_corr([(r["strat"], r["trades"]) for r in top3_ortho], all_dates),
        }

    for rec in leaderboard:
        rec.pop("trades", None)
    strat_bests.sort(key=lambda x: list(STRATEGY_NAMES.keys()).index(x["strat"]))

    gate_day_counts = {gk: sum(1 for d in all_dates if _gate_fn(gk)(d)) for gk in GATE_NAMES}
    bull250_pct = round(sum(1 for d in all_dates if bull250_map.get(d, False)) / max(len(all_dates), 1) * 100.0, 1)

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "bull250_pct": bull250_pct,
        "gate_day_counts": gate_day_counts,
        "total_combos": total_combos,
        "passed_count": sum(1 for x in leaderboard if x["passed"]),
        "ortho_portfolio": ortho_pf,
        "strat_bests": strat_bests,
        "leaderboard": leaderboard[:60],
    }

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html(rep)
    print(f"🏁 Alpha Factory V2.0 (6年全牛熊) 完成！结算 {time.time() - t2:.1f}s，总耗时 {time.time() - t0:.1f}s，通过 {rep['passed_count']}/{total_combos} 组 -> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()