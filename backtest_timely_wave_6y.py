#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backtest_timely_wave_6y.py
====================================================================
6年全市场「主副图共振 · 买卖点时间纠偏」实测引擎
- 100% 兼容 GitHub Actions (Backtest_timely_wave_6y.yml) 命令行参数
- 默认同步输出 TXT 主报告（timely_wave_report.txt）+ MD 报告 + CSV 汇总表
- 核心纠偏逻辑（零未来函数、全市场通用）：
  1) 彻底剥离副图原版 DRAWLINE 未来函数，还原「55日几何中值低位 + 结束EMA5/13下压 + 阳线站均线」的实时启动内核
  2) 融合主图第一梯队(超跌临界/KDJ反转)与第四梯队(动力线B/G低买高卖)，捕捉主副图共振后的「中间最肥一小段」
  3) 严格 T+1（T日收盘确认 -> T+1开盘买 -> 最早T+2收盘卖）+ 一字涨跌停约束 + 复权均价自动校准
====================================================================
"""

import argparse
import datetime as dt
import os
import pickle
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# ========================== 默认配置区 ==========================
DEFAULT_START_DATE = "2020-01-01"
DEFAULT_END_DATE = "today"
DEFAULT_FEE = 0.0020          # 双边费用 0.20%（与原报告口径一致）
DEFAULT_SAMPLE_START = "2026-07-01"
DEFAULT_CACHE_DIR = "bt_cache_dragon6y"
DEFAULT_OUT_MD = "timely_wave_report.md"
DEFAULT_OUT_CSV = "timely_wave_summary.csv"

SAMPLE_STOCKS = {
    "002872": "天圣制药",
    "603004": "鼎龙科技",
    "601599": "浙文影业",
    "002579": "中京电子",
}

FALLBACK_DATA_DIRS = [
    "bt_cache_dragon6y",
    "./bt_cache_dragon6y",
    "./data",
    "./data/daily",
    "./data_daily",
    "./kline",
    "./kline_daily",
    "./stocks",
    "./stock_data",
    "./tdx_data",
]


# ========================== 无警告安全除法 & 通达信无未来算子 ==========================
def safe_div(num: np.ndarray, den: np.ndarray, fill: float = 0.0) -> np.ndarray:
    num_a = np.asarray(num, dtype=np.float64)
    den_a = np.asarray(den, dtype=np.float64)
    out = np.full(np.broadcast(num_a, den_a).shape, fill, dtype=np.float64)
    mask = np.isfinite(num_a) & np.isfinite(den_a) & (np.abs(den_a) > 1e-12)
    return np.divide(num_a, den_a, out=out, where=mask)


def tdx_ema(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr, dtype=np.float64).ewm(span=n, adjust=False).mean().to_numpy()


def tdx_sma(arr: np.ndarray, n: int, m: int = 1) -> np.ndarray:
    return pd.Series(arr, dtype=np.float64).ewm(alpha=m / float(n), adjust=False).mean().to_numpy()


def tdx_ma(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr, dtype=np.float64).rolling(n, min_periods=n).mean().to_numpy()


def tdx_llv(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr, dtype=np.float64).rolling(n, min_periods=1).min().to_numpy()


def tdx_hhv(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr, dtype=np.float64).rolling(n, min_periods=1).max().to_numpy()


def tdx_ref(arr: np.ndarray, n: int = 1) -> np.ndarray:
    out = np.empty_like(arr, dtype=np.float64)
    if n <= 0:
        return arr.astype(np.float64, copy=True)
    out[:n] = np.nan
    out[n:] = arr[:-n]
    return out


def tdx_cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a_arr = np.asarray(a, dtype=np.float64)
    b_arr = np.asarray(b, dtype=np.float64)
    if b_arr.ndim == 0:
        b_arr = np.full_like(a_arr, float(b_arr))
    if a_arr.ndim == 0:
        a_arr = np.full_like(b_arr, float(a_arr))
    prev_a = tdx_ref(a_arr, 1)
    prev_b = tdx_ref(b_arr, 1)
    valid = np.isfinite(a_arr) & np.isfinite(b_arr) & np.isfinite(prev_a) & np.isfinite(prev_b)
    return valid & (a_arr > b_arr) & (prev_a <= prev_b)


def tdx_filter(cond: np.ndarray, n: int) -> np.ndarray:
    c = np.asarray(cond, dtype=bool)
    out = np.zeros(len(c), dtype=bool)
    i = 0
    length = len(c)
    while i < length:
        if c[i]:
            out[i] = True
            i += n + 1
        else:
            i += 1
    return out


def tdx_rsi(close: np.ndarray, n: int) -> np.ndarray:
    lc = tdx_ref(close, 1)
    diff = np.where(np.isfinite(lc), close - lc, 0.0)
    up = tdx_sma(np.maximum(diff, 0.0), n, 1)
    dn = tdx_sma(np.abs(diff), n, 1)
    return safe_div(up * 100.0, dn, fill=50.0)


def calc_calibrated_vwap(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    vol: np.ndarray,
    amount: Optional[np.ndarray],
) -> np.ndarray:
    """自动校准 VAR1:=AMOUNT/(100*VOL)，兼容手/股、元/万元及前复权一致性"""
    typ = (high + low + 2.0 * close) / 4.0
    if amount is None:
        return typ

    valid = np.isfinite(vol) & np.isfinite(amount) & (vol > 0) & (amount > 0) & (close > 0)
    if np.sum(valid) < 20:
        return typ

    raw = safe_div(amount, vol, fill=np.nan)
    ratios = raw[valid] / close[valid]
    med_ratio = float(np.nanmedian(ratios))
    if not np.isfinite(med_ratio) or med_ratio <= 0:
        return typ

    scale = 10.0 ** round(np.log10(med_ratio))
    vwap = np.where(valid, raw / scale, typ)

    in_range = (vwap >= low * 0.97) & (vwap <= high * 1.03)
    if float(np.mean(in_range[valid])) < 0.85:
        return typ
    return vwap


# ========================== 指标引擎（原版 + 主副图无未来共振） ==========================
def compute_indicators(df: pd.DataFrame) -> Dict[str, np.ndarray]:
    close = df["close"].to_numpy(dtype=np.float64)
    high = df["high"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    opn = df["open"].to_numpy(dtype=np.float64)
    vol = df["vol"].to_numpy(dtype=np.float64) if "vol" in df.columns else np.zeros_like(close)
    amount = df["amount"].to_numpy(dtype=np.float64) if "amount" in df.columns else None

    prev_c = tdx_ref(close, 1)
    pct_chg = safe_div(close - prev_c, prev_c, fill=0.0)

    # ---- 1. 主图第一梯队：超跌临界 (CYS13) & KDJ反转 ----
    var1 = calc_calibrated_vwap(high, low, close, vol, amount)
    var2 = tdx_ma(var1, 13)
    cys13 = safe_div(100.0 * (close - var2), var2, fill=np.nan)
    chaodie = np.isfinite(cys13) & (cys13 < -8.0) & (cys13 > -16.0)
    chaodie_10d = tdx_hhv(chaodie.astype(np.float64), 10) >= 1.0

    llv18 = tdx_llv(low, 18)
    hhv18 = tdx_hhv(high, 18)
    rsv = safe_div((close - llv18) * 100.0, hhv18 - llv18, fill=50.0)
    k = tdx_ema(rsv, 3)
    d = tdx_ema(k, 3)
    j = 3.0 * k - 2.0 * d

    j_down = (j < tdx_ref(j, 1)).astype(np.float64)
    cnt_j_down5 = pd.Series(j_down).rolling(5, min_periods=5).sum().to_numpy()
    kdj1 = (tdx_ref(cnt_j_down5, 1) >= 3.0) & (tdx_ref(j, 1) < 20.0)
    kdj2 = j > tdx_ref(j, 1)
    fanzhuan = tdx_filter(kdj1 & kdj2, 3) & (k >= d)
    zonghe_zhuan = chaodie_10d & fanzhuan

    # ---- 2. 主图原版卖出：绿箭 & RSI底 ----
    rsi3 = tdx_rsi(close, 3)
    rsi6 = tdx_rsi(close, 6)
    rsi7 = tdx_rsi(close, 7)

    rsi_bot = tdx_cross(rsi3, 15.0)
    sell1 = tdx_filter(tdx_cross(79.0, rsi7), 4)
    sell2 = tdx_cross(84.0, rsi6)
    sell3 = tdx_cross(90.0, rsi3)
    green_arrow = sell1 | sell2 | sell3

    # ---- 3. 主图第四梯队：动力线 趋势B / G（原版2/2 & 去噪3/3） ----
    llv10 = tdx_llv(low, 10)
    hhv15 = tdx_hhv(high, 15)
    raw_pwr = safe_div((close - llv10) * 4.0, hhv15 - llv10, fill=0.0)
    pwr_line = tdx_ema(raw_pwr, 4) * 20.0

    b2 = tdx_ma(pwr_line, 2)
    g2 = tdx_ma(b2, 2)
    dimai_2 = tdx_cross(b2, g2)
    gaomai_2 = tdx_cross(g2, b2)

    b3 = tdx_ma(pwr_line, 3)
    g3 = tdx_ma(b3, 3)
    dimai_3 = tdx_cross(b3, g3)
    gaomai_3 = tdx_cross(g3, b3)

    # ---- 4. 副图「大牛买 / 中牛买」无未来内核（剔除 DRAWLINE 事后连线） ----
    ema5 = tdx_ema(close, 5)
    ema13 = tdx_ema(close, 13)
    hr55 = tdx_hhv(high, 55)
    hry55 = tdx_llv(low, 55)
    hry33 = np.sqrt(np.maximum(hr55 * hry55, 0.0))  # 55日几何中值
    hhv21 = tdx_hhv(high, 21)

    # 副图低位安全区
    sub_big_low = (low <= hry33) | (tdx_ref(close, 1) < hry33) | (close < hry33)
    sub_mid_low = (low <= hhv21 * 0.82) | (tdx_ref(close, 1) < hhv21 * 0.82)

    # 近8日内处于 EMA5 < EMA13 调整压制段（对应原版 DOWN 向下段）
    under_ema_8d = tdx_hhv((ema5 < ema13).astype(np.float64), 8) >= 1.0

    # 无未来实时转强动作（替代原版 DRAWLINE UP 事后连线）
    yang_up = (close > opn) & (close > prev_c)
    stand_ema5 = close > ema5
    ema5_turn = ema5 >= tdx_ref(ema5, 1) * 0.998
    vol_ma5 = tdx_ma(vol, 5)
    vol_ok = np.where(np.isfinite(vol_ma5) & (vol_ma5 > 0), vol >= vol_ma5 * 1.10, True)

    # ---- 5. 主副图共振买点矩阵（纠偏买卖点时间，专为抓「中间最肥一小段」设计） ----
    # 共振A：主图超跌锁位(10日内) + 主图低位低买(2/2)
    buy_res_a = chaodie_10d & dimai_2 & (b2 < 38.0)

    # 共振B：副图大牛低位 + 结束EMA5/13下压 + 主图低买(2/2)共振
    dimai2_3d = tdx_hhv(dimai_2.astype(np.float64), 3) >= 1.0
    main_ign_b = (dimai_2 & (b2 < 45.0)) | (dimai2_3d & yang_up & stand_ema5 & (b2 < 48.0))
    buy_res_b = sub_big_low & under_ema_8d & yang_up & stand_ema5 & main_ign_b

    # 共振C：精准抓“黄色起爆柱”——副图大牛低位 + 放量中阳穿/贴EMA13 + 主图低买/动能拐头共振
    break_trend = (close >= ema13 * 0.985) & (tdx_ref(close, 1) <= tdx_ref(ema13, 1) * 1.02)
    main_pwr_up = dimai2_3d | ((b2 > tdx_ref(b2, 1)) & (b2 < 52.0))
    buy_res_c = (
        sub_big_low
        & under_ema_8d
        & yang_up
        & (pct_chg >= 0.02)
        & stand_ema5
        & break_trend
        & vol_ok
        & main_pwr_up
    )

    # 共振D：去噪3/3版主副图共振
    dimai3_3d = tdx_hhv(dimai_3.astype(np.float64), 3) >= 1.0
    buy_res_d = sub_big_low & under_ema_8d & yang_up & stand_ema5 & (
        (dimai_3 & (b3 < 45.0)) | (dimai3_3d & ema5_turn & (b3 < 48.0))
    )

    # 共振E：超级共振（主图超跌临界 OR 副图中牛低位）+ 副图大牛低位 + 主图点火
    deep_zone = chaodie_10d | sub_mid_low
    main_fire = dimai_2 | fanzhuan | rsi_bot
    buy_res_e = deep_zone & sub_big_low & under_ema_8d & yang_up & stand_ema5 & (
        tdx_hhv(main_fire.astype(np.float64), 3) >= 1.0
    ) & (b2 < 45.0)

    # 严格A股一字涨跌停判定
    one_word_up = (
        np.isfinite(prev_c)
        & (np.abs(opn - high) < 1e-6)
        & (np.abs(opn - low) < 1e-6)
        & (opn >= prev_c * 1.095)
    )
    one_word_dn = (
        np.isfinite(prev_c)
        & (np.abs(opn - high) < 1e-6)
        & (np.abs(opn - low) < 1e-6)
        & (close <= prev_c * 0.905)
    )

    return {
        "open": opn,
        "high": high,
        "low": low,
        "close": close,
        "ema5": ema5,
        "ema13": ema13,
        "chaodie": chaodie,
        "zonghe_zhuan": zonghe_zhuan,
        "green_arrow": green_arrow,
        "b2": b2,
        "dimai_2": dimai_2,
        "gaomai_2": gaomai_2,
        "b3": b3,
        "dimai_3": dimai_3,
        "gaomai_3": gaomai_3,
        "buy_res_a": buy_res_a,
        "buy_res_b": buy_res_b,
        "buy_res_c": buy_res_c,
        "buy_res_d": buy_res_d,
        "buy_res_e": buy_res_e,
        "one_word_up": one_word_up,
        "one_word_dn": one_word_dn,
    }


# ========================== 策略注册表 ==========================
STRATEGIES = [
    ("0_基准_原版·综合转 → 卖:绿箭", "base_zonghe"),
    ("0_基准_原版·超跌临界 → 卖:绿箭", "base_chaodie"),
    ("0_基准_原版·低买 → 卖:高卖", "base_dimai"),
    ("1_纠偏A_超跌锁位+低位低买(2/2) → 卖:分层高卖/绿箭", "res_a"),
    ("2_共振B_副图大牛低位+主图低买共振 → 卖:分层高卖/绿箭", "res_b"),
    ("3_共振C_黄柱起爆(大牛低位+放量阳穿均线+低买) → 卖:快吃波段", "res_c"),
    ("4_共振D_副图大牛低位+3/3去噪低买 → 卖:平滑分层高卖/绿箭", "res_d"),
    ("5_共振E_超级共振(超跌/中牛+大牛低位+主图点火) → 卖:快吃波段", "res_e"),
]


def simulate_stock_strategy(
    code: str,
    dates: np.ndarray,
    ind: Dict[str, np.ndarray],
    mode: str,
    start_ts: np.datetime64,
    end_ts: np.datetime64,
    fee: float,
    strict_ashare: bool,
    record_trades_from: Optional[np.datetime64] = None,
) -> Tuple[List[Tuple], List[Dict]]:
    opn = ind["open"]
    high = ind["high"]
    low = ind["low"]
    close = ind["close"]
    ema5 = ind["ema5"]
    green = ind["green_arrow"]
    one_up = ind["one_word_up"]
    one_dn = ind["one_word_dn"]

    buy_map = {
        "base_zonghe": ind["zonghe_zhuan"],
        "base_chaodie": ind["chaodie"],
        "base_dimai": ind["dimai_2"],
        "res_a": ind["buy_res_a"],
        "res_b": ind["buy_res_b"],
        "res_c": ind["buy_res_c"],
        "res_d": ind["buy_res_d"],
        "res_e": ind["buy_res_e"],
    }
    buy_sig = buy_map[mode]
    b2, gsell2 = ind["b2"], ind["gaomai_2"]
    b3, gsell3 = ind["b3"], ind["gaomai_3"]

    n = len(dates)
    start_idx = max(int(np.searchsorted(dates, start_ts, side="left")), 60)
    end_idx = min(int(np.searchsorted(dates, end_ts, side="right")) - 1, n - 1)
    if end_idx <= start_idx + 1:
        return [], []

    segments: List[Tuple] = []
    detail_trades: List[Dict] = []

    i = start_idx
    while i < end_idx:
        if not buy_sig[i]:
            i += 1
            continue

        buy_idx = i + 1
        if buy_idx > end_idx:
            break

        if strict_ashare and one_up[buy_idx]:
            i += 1
            continue

        buy_price = opn[buy_idx]
        if not np.isfinite(buy_price) or buy_price <= 0:
            i += 1
            continue

        sig_low = low[i]
        prev3_low = float(np.min(low[max(0, i - 2) : i + 1]))

        max_high = high[buy_idx]
        min_low = low[buy_idx]
        peak_b = b3[buy_idx] if mode == "res_d" else b2[buy_idx]
        if not np.isfinite(peak_b):
            peak_b = 0.0

        sell_idx = end_idx
        status = "持仓中"
        exit_reason = "期末"

        # 严格 T+1：最早从 buy_idx + 1 收盘卖
        for j in range(buy_idx + 1, end_idx + 1):
            if high[j] > max_high:
                max_high = high[j]
            if low[j] < min_low:
                min_low = low[j]

            cur_b = b3[j] if mode == "res_d" else b2[j]
            if np.isfinite(cur_b) and cur_b > peak_b:
                peak_b = cur_b

            max_float_gain = (max_high / buy_price) - 1.0
            cur_ret = (close[j] / buy_price) - 1.0
            hold_d = j - buy_idx

            should_sell = False
            reason = ""

            if mode in ("base_zonghe", "base_chaodie"):
                if green[j]:
                    should_sell, reason = True, "绿箭"
            elif mode == "base_dimai":
                if gsell2[j]:
                    should_sell, reason = True, "高卖"
            elif mode in ("res_a", "res_b"):
                if green[j]:
                    should_sell, reason = True, "绿箭"
                elif gsell2[j] and ((b2[j] >= 50.0) or (peak_b >= 55.0)):
                    should_sell, reason = True, "高位高卖"
                elif gsell2[j] and (b2[j] < 50.0) and (close[j] < sig_low):
                    should_sell, reason = True, "破底止损"
            elif mode == "res_d":
                if green[j]:
                    should_sell, reason = True, "绿箭"
                elif gsell3[j] and ((b3[j] >= 50.0) or (peak_b >= 55.0)):
                    should_sell, reason = True, "高位高卖3"
                elif gsell3[j] and (b3[j] < 50.0) and (close[j] < sig_low):
                    should_sell, reason = True, "破底止损"
            elif mode in ("res_c", "res_e"):
                # 「快吃中间最肥一小段」专属卖点：
                # 1) 绿箭直接清仓
                # 2) 浮盈曾>=8% 或 动力线进强势区(>=50)后，一旦出高卖或收盘跌破EMA5，立刻锁盈不坐过山车
                # 3) 错买快撤：收盘跌破信号前3日低点 或 浮亏超-6.5%止损
                # 4) 磨盘换仓：持仓满10个交易日仍未站稳盈利(<=+1%)主动退出
                if green[j]:
                    should_sell, reason = True, "绿箭"
                elif (max_float_gain >= 0.08 or peak_b >= 55.0 or b2[j] >= 50.0) and (
                    gsell2[j] or close[j] < ema5[j]
                ):
                    should_sell, reason = True, "锁盈离场"
                elif close[j] < prev3_low or cur_ret <= -0.065:
                    should_sell, reason = True, "结构止损"
                elif hold_d >= 10 and cur_ret <= 0.01:
                    should_sell, reason = True, "超时换仓"

            if should_sell:
                if strict_ashare and one_dn[j]:
                    continue
                sell_idx = j
                status = "出卖点"
                exit_reason = reason
                break

        sell_price = close[sell_idx]
        hold_days = sell_idx - buy_idx
        net_ret = (sell_price / buy_price) - 1.0 - fee
        max_gain = (max_high / buy_price) - 1.0
        max_dd = (min_low / buy_price) - 1.0
        buy_year = int(str(dates[buy_idx])[:4])

        segments.append(
            (buy_year, float(net_ret), int(hold_days), float(max_gain), float(max_dd), status == "出卖点")
        )

        if record_trades_from is not None and dates[i] >= record_trades_from:
            detail_trades.append(
                {
                    "code": code,
                    "sig_date": str(dates[i])[:10],
                    "buy_date": str(dates[buy_idx])[:10],
                    "buy_price": float(buy_price),
                    "sell_date": str(dates[sell_idx])[:10],
                    "sell_price": float(sell_price),
                    "hold_days": int(hold_days),
                    "status": f"{status}({exit_reason})" if status == "出卖点" else status,
                    "net_ret": float(net_ret),
                    "max_gain": float(max_gain),
                }
            )

        i = sell_idx + 1

    return segments, detail_trades


# ========================== 万能缓存读取器（单股文件 + 合包文件全兼容） ==========================
def extract_stock_code(name_str: str) -> Optional[str]:
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", str(name_str))
    return m.group(1) if m else None


def is_main_board(code: str) -> bool:
    return code.startswith(("600", "601", "603", "605", "000", "001", "002", "003"))


def normalize_kline_df(df: pd.DataFrame) -> Optional[pd.DataFrame]:
    if df is None or len(df) < 80:
        return None
    df = df.copy()

    date_aliases = {"date", "trade_date", "datetime", "日期", "交易日期", "time"}
    if not any(str(c).strip().lower() in date_aliases for c in df.columns):
        if isinstance(df.index, pd.DatetimeIndex) or str(df.index.name).strip().lower() in date_aliases:
            df = df.reset_index()

    col_map = {}
    for c in df.columns:
        cl = str(c).strip().lower()
        if cl in date_aliases or cl == "index":
            if "date" not in col_map.values():
                col_map[c] = "date"
        elif cl in ("open", "开盘", "开盘价"):
            col_map[c] = "open"
        elif cl in ("high", "最高", "最高价"):
            col_map[c] = "high"
        elif cl in ("low", "最低", "最低价"):
            col_map[c] = "low"
        elif cl in ("close", "收盘", "收盘价"):
            col_map[c] = "close"
        elif cl in ("vol", "volume", "成交量"):
            col_map[c] = "vol"
        elif cl in ("amount", "turnover", "成交额"):
            col_map[c] = "amount"
        elif cl in ("name", "股票名称", "名称"):
            col_map[c] = "name"

    df = df.rename(columns=col_map)
    if not {"date", "open", "high", "low", "close"}.issubset(df.columns):
        return None

    if "name" in df.columns and df["name"].notna().any():
        last_name = str(df["name"].dropna().iloc[-1])
        if "ST" in last_name.upper() or "退" in last_name:
            return None

    keep_cols = ["date", "open", "high", "low", "close"] + [c for c in ("vol", "amount") if c in df.columns]
    df = df[keep_cols].copy()

    if pd.api.types.is_integer_dtype(df["date"]) or pd.api.types.is_float_dtype(df["date"]):
        df["date"] = pd.to_datetime(df["date"].astype("Int64").astype(str), errors="coerce")
    else:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")

    for col in ("open", "high", "low", "close", "vol", "amount"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["date", "open", "high", "low", "close"])
    df = df[df["close"] > 0].sort_values("date").drop_duplicates("date")
    if len(df) < 80:
        return None
    return df


def read_single_file(filepath: Path) -> Optional[pd.DataFrame]:
    suf = filepath.suffix.lower()
    try:
        if suf == ".parquet":
            raw = pd.read_parquet(filepath)
        elif suf == ".csv":
            raw = pd.read_csv(filepath)
        elif suf in (".pkl", ".pickle"):
            with open(filepath, "rb") as f:
                raw = pickle.load(f)
            if isinstance(raw, dict):
                for v in raw.values():
                    if isinstance(v, pd.DataFrame):
                        raw = v
                        break
        elif suf == ".feather":
            raw = pd.read_feather(filepath)
        else:
            return None
    except Exception:
        return None

    if not isinstance(raw, pd.DataFrame):
        return None
    return normalize_kline_df(raw)


def run_on_df(
    code: str,
    df: pd.DataFrame,
    start_ts: np.datetime64,
    end_ts: np.datetime64,
    fee: float,
    strict_ashare: bool,
    sample_ts: np.datetime64,
) -> Tuple[str, Dict[str, List[Tuple]], Dict[str, List[Dict]]]:
    dates = df["date"].to_numpy(dtype="datetime64[D]")
    ind = compute_indicators(df)
    rec_from = sample_ts if code in SAMPLE_STOCKS else None

    seg_map: Dict[str, List[Tuple]] = {}
    trade_map: Dict[str, List[Dict]] = {}
    for label, mode in STRATEGIES:
        segs, trades = simulate_stock_strategy(
            code=code,
            dates=dates,
            ind=ind,
            mode=mode,
            start_ts=start_ts,
            end_ts=end_ts,
            fee=fee,
            strict_ashare=strict_ashare,
            record_trades_from=rec_from,
        )
        seg_map[label] = segs
        if rec_from is not None and trades:
            trade_map[label] = trades
    return code, seg_map, trade_map


def process_one_file(args_tuple) -> Optional[Tuple[str, Dict[str, List[Tuple]], Dict[str, List[Dict]]]]:
    filepath, code, start_ts, end_ts, fee, strict_ashare, sample_ts = args_tuple
    df = read_single_file(filepath)
    if df is None:
        return None
    return run_on_df(code, df, start_ts, end_ts, fee, strict_ashare, sample_ts)


def try_load_bundle_cache(files: List[Path], all_market: bool) -> List[Tuple[str, pd.DataFrame]]:
    """兼容单个合包缓存文件（如 all_kline.pkl / market_data.parquet）"""
    loaded: List[Tuple[str, pd.DataFrame]] = []
    seen = set()
    for f in files:
        suf = f.suffix.lower()
        try:
            if suf in (".pkl", ".pickle"):
                with open(f, "rb") as fp:
                    obj = pickle.load(fp)
                if isinstance(obj, dict) and len(obj) > 5:
                    for k, v in obj.items():
                        code = extract_stock_code(k)
                        if not code or code in seen:
                            continue
                        if (not all_market) and (not is_main_board(code)):
                            continue
                        if isinstance(v, pd.DataFrame):
                            ndf = normalize_kline_df(v)
                            if ndf is not None:
                                seen.add(code)
                                loaded.append((code, ndf))
                    if loaded:
                        return loaded
            elif suf in (".parquet", ".csv"):
                df_all = pd.read_parquet(f) if suf == ".parquet" else pd.read_csv(f)
                code_col = next(
                    (c for c in df_all.columns if str(c).strip().lower() in ("code", "symbol", "ts_code", "股票代码")),
                    None,
                )
                if code_col is not None:
                    for raw_code, grp in df_all.groupby(code_col):
                        code = extract_stock_code(raw_code)
                        if not code or code in seen:
                            continue
                        if (not all_market) and (not is_main_board(code)):
                            continue
                        ndf = normalize_kline_df(grp)
                        if ndf is not None:
                            seen.add(code)
                            loaded.append((code, ndf))
                    if loaded:
                        return loaded
        except Exception:
            continue
    return loaded


def scan_cache_files(cache_dir: str) -> Tuple[Path, List[Path]]:
    candidates = [cache_dir] + [d for d in FALLBACK_DATA_DIRS if d != cache_dir]
    exts = {".parquet", ".csv", ".pkl", ".pickle", ".feather"}

    for cand in candidates:
        p = Path(cand)
        if not p.exists() or not p.is_dir():
            continue
        files = sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in exts)
        if files:
            return p, files

    cwd_files = [p.name for p in Path(".").iterdir()]
    raise FileNotFoundError(
        f"未在 --cache-dir '{cache_dir}' 及常见数据目录中找到日线缓存文件(.parquet/.csv/.pkl/.feather)。"
        f"当前目录内容: {cwd_files[:20]}"
    )


# ========================== 汇总统计、CSV & TXT/MD 报告 ==========================
def summarize_segments(segs: List[Tuple]) -> Dict[str, float]:
    if not segs:
        return {
            "count": 0,
            "win_rate": 0.0,
            "avg_ret": 0.0,
            "med_ret": 0.0,
            "pf": 0.0,
            "avg_hold": 0.0,
            "daily_ret": 0.0,
            "ge10": 0.0,
            "ge20": 0.0,
            "avg_max_gain": 0.0,
            "retention": 0.0,
            "avg_max_dd": 0.0,
        }

    rets = np.array([s[1] for s in segs], dtype=np.float64)
    holds = np.array([s[2] for s in segs], dtype=np.float64)
    max_gains = np.array([s[3] for s in segs], dtype=np.float64)
    max_dds = np.array([s[4] for s in segs], dtype=np.float64)

    win_sum = float(np.sum(rets[rets > 0]))
    loss_sum = float(np.abs(np.sum(rets[rets < 0])))
    pf = win_sum / loss_sum if loss_sum > 1e-12 else 99.0

    avg_ret = float(np.mean(rets))
    avg_hold = float(np.mean(holds))
    avg_max_gain = float(np.mean(max_gains))
    daily_ret = avg_ret / avg_hold if avg_hold > 1e-9 else 0.0
    retention = avg_ret / avg_max_gain if avg_max_gain > 1e-9 else 0.0

    return {
        "count": len(segs),
        "win_rate": float(np.mean(rets > 0)),
        "avg_ret": avg_ret,
        "med_ret": float(np.median(rets)),
        "pf": pf,
        "avg_hold": avg_hold,
        "daily_ret": daily_ret,
        "ge10": float(np.mean(rets >= 0.10)),
        "ge20": float(np.mean(rets >= 0.20)),
        "avg_max_gain": avg_max_gain,
        "retention": retention,
        "avg_max_dd": float(np.mean(max_dds)),
    }


def build_outputs(
    stock_count: int,
    start_date: str,
    end_date: str,
    fee: float,
    strict_ashare: bool,
    all_market: bool,
    all_segs: Dict[str, List[Tuple]],
    sample_trades: Dict[str, Dict[str, List[Dict]]],
) -> Tuple[str, pd.DataFrame]:
    lines: List[str] = []
    scope_txt = "全A股" if all_market else "纯沪深主板"
    ashare_txt = "开启（一字涨停跳过/一字跌停顺延）" if strict_ashare else "关闭"

    lines.append("# 📊 6年实测对比报告：原版基准 vs 主副图无未来共振纠偏（专抓启动肥肉段）")
    lines.append("")
    lines.append(f"- **测试区间**：`{start_date}` ~ `{end_date}` ｜ **{scope_txt}**：**{stock_count}** 只（排ST/退市）")
    lines.append(f"- **撮合口径**：`T`日收盘确认 → `T+1`开盘买 → 最早`T+2`收盘卖（严格T+1）｜双边费用 `{fee*100:.2f}%`｜涨跌停约束：{ashare_txt}")
    lines.append("- **纠偏核心**：彻底去除副图 `DRAWLINE` 未来函数，用「55日几何中值低位 + 结束EMA5/13下压 + 阳线站均线 + 主图低买/超跌共振」实时抓启动，用「分层高卖/破5日线锁盈 + 结构止损」吃下中间最肥一小段")
    lines.append("")

    lines.append("## 一、全市场逐段成绩单（按日均挣钱效率排序）")
    lines.append("")
    lines.append(
        "| 策略组合 | 独立段数 | 胜率 | 单段均益 | 中位收益 | PF | 均持天 | **日均收益** | 赚≥10% | 赚≥20% | 段内最高 | **浮盈留存率** | 最大浮亏 |"
    )
    lines.append(
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )

    summary_rows = []
    ranked = []
    for label, mode in STRATEGIES:
        st = summarize_segments(all_segs[label])
        ranked.append((label, mode, st))
    ranked.sort(key=lambda x: x[2]["daily_ret"], reverse=True)

    for label, mode, st in ranked:
        lines.append(
            f"| {label} | {st['count']} | **{st['win_rate']*100:.1f}%** | **{st['avg_ret']*100:+.2f}%** | "
            f"{st['med_ret']*100:+.2f}% | **{st['pf']:.2f}** | {st['avg_hold']:.1f}天 | "
            f"**{st['daily_ret']*100:+.3f}%** | {st['ge10']*100:.1f}% | {st['ge20']*100:.1f}% | "
            f"{st['avg_max_gain']*100:+.1f}% | **{st['retention']*100:.1f}%** | {st['avg_max_dd']*100:.1f}% |"
        )
        summary_rows.append(
            {
                "strategy": label,
                "mode": mode,
                "segments": st["count"],
                "win_rate_pct": round(st["win_rate"] * 100, 2),
                "avg_ret_pct": round(st["avg_ret"] * 100, 3),
                "med_ret_pct": round(st["med_ret"] * 100, 3),
                "pf": round(st["pf"], 3),
                "avg_hold_days": round(st["avg_hold"], 2),
                "daily_ret_pct": round(st["daily_ret"] * 100, 4),
                "ge10_pct": round(st["ge10"] * 100, 2),
                "ge20_pct": round(st["ge20"] * 100, 2),
                "avg_max_gain_pct": round(st["avg_max_gain"] * 100, 2),
                "retention_pct": round(st["retention"] * 100, 2),
                "avg_max_dd_pct": round(st["avg_max_dd"] * 100, 2),
            }
        )

    lines.append("")
    lines.append("## 二、2020 ~ 2026 分年度单段均益 / PF（牛熊稳定性验证）")
    lines.append("")
    years = sorted({s[0] for segs in all_segs.values() for s in segs})
    if years:
        lines.append("| 策略组合 | " + " | ".join(str(y) for y in years) + " |")
        lines.append("| :--- | " + " | ".join("---:" for _ in years) + " |")
        for label, _ in STRATEGIES:
            segs = all_segs[label]
            yr_cells = []
            for y in years:
                y_segs = [s for s in segs if s[0] == y]
                if not y_segs:
                    yr_cells.append("-")
                else:
                    yst = summarize_segments(y_segs)
                    yr_cells.append(f"{yst['avg_ret']*100:+.2f}% (PF {yst['pf']:.2f})")
            lines.append(f"| {label} | " + " | ".join(yr_cells) + " |")

    lines.append("")
    lines.append(f"## 三、4 只截图对照股 · {DEFAULT_SAMPLE_START} 至今主副图共振逐笔实测")
    for code, name in SAMPLE_STOCKS.items():
        lines.append("")
        lines.append(f"### 📌 `{code}` {name}")
        stock_dict = sample_trades.get(code, {})
        flat_trades = []
        for label, trades in stock_dict.items():
            for t in trades:
                t_copy = dict(t)
                t_copy["strategy"] = label
                flat_trades.append(t_copy)
        if not flat_trades:
            lines.append("> 缓存目录中未找到该股或该区间无信号。")
            continue

        flat_trades.sort(key=lambda x: (x["sig_date"], x["strategy"]))
        lines.append("| 策略组合 | 信号日 | 买入日 | 买入价 | 卖出日 | 卖出价 | 持仓天 | 离场状态 | **该段净收益** | 段内最高 |")
        lines.append("| :--- | :---: | :---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |")
        for t in flat_trades:
            lines.append(
                f"| {t['strategy']} | {t['sig_date']} | {t['buy_date']} | {t['buy_price']:.2f} | "
                f"{t['sell_date']} | {t['sell_price']:.2f} | {t['hold_days']}天 | {t['status']} | "
                f"**{t['net_ret']*100:+.1f}%** | {t['max_gain']*100:+.1f}% |"
            )

    return "\n".join(lines) + "\n", pd.DataFrame(summary_rows)


def resolve_end_date(end_str: str) -> str:
    if not end_str or str(end_str).strip().lower() in ("today", "now", "latest"):
        return dt.date.today().strftime("%Y-%m-%d")
    return str(end_str).strip()


def main():
    parser = argparse.ArgumentParser(description="6年全市场主副图共振与买卖点纠偏回测引擎")
    parser.add_argument("--start-date", "--start", dest="start_date", type=str, default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", "--end", dest="end_date", type=str, default=DEFAULT_END_DATE)
    parser.add_argument("--max-stocks", dest="max_stocks", type=int, default=0, help="0表示全部股票")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    parser.add_argument("--cache-dir", "--data-dir", dest="cache_dir", type=str, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--out-md", "--output", dest="out_md", type=str, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-txt", dest="out_txt", type=str, default=None, help="TXT报告输出路径(默认同名.txt)")
    parser.add_argument("--out-csv", dest="out_csv", type=str, default=DEFAULT_OUT_CSV)
    parser.add_argument("--fee", type=float, default=DEFAULT_FEE, help="双边费用，默认0.0020")
    parser.add_argument("--all-market", action="store_true", help="默认纯沪深主板，加此项测全A股")
    parser.add_argument("--no-limit-check", action="store_true", help="关闭一字涨跌停约束")

    args, unknown = parser.parse_known_args()
    if unknown:
        print(f"[提示] 已自动忽略未识别扩展参数: {unknown}")

    t0 = time.time()
    end_date_str = resolve_end_date(args.end_date)
    start_ts = np.datetime64(args.start_date, "D")
    end_ts = np.datetime64(end_date_str, "D")
    sample_ts = np.datetime64(DEFAULT_SAMPLE_START, "D")
    strict_ashare = not args.no_limit_check

    cache_path, files = scan_cache_files(args.cache_dir)

    tasks = []
    seen_codes = set()
    for f in files:
        if "ST" in f.stem.upper() or "退" in f.stem:
            continue
        code = extract_stock_code(f.stem)
        if not code or code in seen_codes:
            continue
        if (not args.all_market) and (not is_main_board(code)):
            continue
        seen_codes.add(code)
        tasks.append((f, code, start_ts, end_ts, args.fee, strict_ashare, sample_ts))

    all_segs: Dict[str, List[Tuple]] = {label: [] for label, _ in STRATEGIES}
    sample_trades: Dict[str, Dict[str, List[Dict]]] = {}
    valid_stocks = 0

    if tasks:
        if args.max_stocks and args.max_stocks > 0 and len(tasks) > args.max_stocks:
            priority = [t for t in tasks if t[1] in SAMPLE_STOCKS]
            others = [t for t in tasks if t[1] not in SAMPLE_STOCKS]
            tasks = (priority + others)[: args.max_stocks]

        print(
            f"扫描完成：{len(tasks)} 只股票（目录: {cache_path}），区间 {args.start_date} ~ {end_date_str}，workers={args.workers}"
        )

        max_workers = max(1, min(args.workers, len(tasks)))
        if max_workers <= 1:
            for tk in tasks:
                res = process_one_file(tk)
                if res is None:
                    continue
                code, seg_map, trade_map = res
                valid_stocks += 1
                for label, segs in seg_map.items():
                    all_segs[label].extend(segs)
                if trade_map:
                    sample_trades[code] = trade_map
        else:
            with ProcessPoolExecutor(max_workers=max_workers) as ex:
                futures = [ex.submit(process_one_file, tk) for tk in tasks]
                for fut in as_completed(futures):
                    res = fut.result()
                    if res is None:
                        continue
                    code, seg_map, trade_map = res
                    valid_stocks += 1
                    for label, segs in seg_map.items():
                        all_segs[label].extend(segs)
                    if trade_map:
                        sample_trades[code] = trade_map
    else:
        # 兼容单文件合包缓存模式
        bundle = try_load_bundle_cache(files, args.all_market)
        if not bundle:
            print(f"[错误] 缓存目录 {cache_path} 中未解析到有效股票数据（文件示例: {[f.name for f in files[:10]]}）。", file=sys.stderr)
            sys.exit(1)
        if args.max_stocks and args.max_stocks > 0 and len(bundle) > args.max_stocks:
            priority = [b for b in bundle if b[0] in SAMPLE_STOCKS]
            others = [b for b in bundle if b[0] not in SAMPLE_STOCKS]
            bundle = (priority + others)[: args.max_stocks]
        print(f"从合包缓存解析到 {len(bundle)} 只股票，开始回测...")
        for code, df in bundle:
            _, seg_map, trade_map = run_on_df(code, df, start_ts, end_ts, args.fee, strict_ashare, sample_ts)
            valid_stocks += 1
            for label, segs in seg_map.items():
                all_segs[label].extend(segs)
            if trade_map:
                sample_trades[code] = trade_map

    report_text, summary_df = build_outputs(
        stock_count=valid_stocks,
        start_date=args.start_date,
        end_date=end_date_str,
        fee=args.fee,
        strict_ashare=strict_ashare,
        all_market=args.all_market,
        all_segs=all_segs,
        sample_trades=sample_trades,
    )

    out_md_path = Path(args.out_md)
    out_md_path.parent.mkdir(parents=True, exist_ok=True)
    out_md_path.write_text(report_text, encoding="utf-8")

    out_txt_path = Path(args.out_txt) if args.out_txt else out_md_path.with_suffix(".txt")
    out_txt_path.parent.mkdir(parents=True, exist_ok=True)
    out_txt_path.write_text(report_text, encoding="utf-8")

    out_csv_path = Path(args.out_csv)
    out_csv_path.parent.mkdir(parents=True, exist_ok=True)
    summary_df.to_csv(out_csv_path, index=False, encoding="utf-8-sig")

    elapsed = time.time() - t0
    print(
        f"回测完成！有效股票 {valid_stocks} 只，耗时 {elapsed:.1f}s\n"
        f"  - TXT 报告: {out_txt_path}\n"
        f"  - MD  报告: {out_md_path}\n"
        f"  - CSV 汇总: {out_csv_path}"
    )
    print("\n" + "\n".join(report_text.splitlines()[:20]))


if __name__ == "__main__":
    main()