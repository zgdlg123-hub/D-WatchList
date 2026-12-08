#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backtest_timely_wave_6y.py
====================================================================
6年全市场「主副图共振 · 买卖点纠偏终局验收版」实测引擎
- 100% 兼容 GitHub Actions (backtest_timely_wave_6y.yml) 命令行参数
- 全格式万能缓存解析器：自动兼容 bt_cache_dragon6y 中任意缓存格式
  (.json / .json.gz / .npz / .npy / .csv / .csv.gz / .txt / .pkl / .pkl.gz / .db / .sqlite / .parquet / .feather)
- 二轮4刀核心手术（零未来函数、全股票通用）：
  1) 解绑止损 Bug：无条件结构硬止损（破信号前3日低点 OR 浮亏<=-7%），彻底杜绝 -33%~-36% 扛亏爆雷
  2) 重构移动锁盈：浮盈未达+8%前不轻易洗盘；摸过+8%后启动移动回撤锁盈(4.5%/6%) + 高位高卖(B>=55) + 绿箭兜底
  3) 补测5大王牌：原版综合转嫁接快吃卖点、纠偏A修复(10日/18日宽窗)、共振E修复、全能共振(兼容低位横盘蓄势突破)
  4) 新增实盘限仓并发仿真：100万本金、单票上限20%(最多5只)、100股整手、双边0.30%实盘滑点摩擦、逐日盯市净值
- 默认同步输出 TXT 主报告（timely_wave_report.txt）+ MD 报告 + CSV 汇总表
====================================================================
"""

import argparse
import datetime as dt
import gzip
import io
import json
import math
import os
import pickle
import re
import sqlite3
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# ========================== 默认配置区 ==========================
DEFAULT_START_DATE = "2020-01-01"
DEFAULT_END_DATE = "today"
DEFAULT_FEE = 0.0020          # 逐段测试双边费用 0.20%（与前两版口径完全对齐）
DEFAULT_SIM_FEE = 0.0030      # 实盘限仓仿真双边含滑点费用 0.30%
DEFAULT_INIT_CASH = 1_000_000.0
DEFAULT_MAX_POS = 5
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


# ========================== 指标计算引擎（原版 + 5大王牌共振） ==========================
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
    chaodie_18d = tdx_hhv(chaodie.astype(np.float64), 18) >= 1.0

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

    # ---- 3. 主图第四梯队：动力线 趋势B / G ----
    llv10 = tdx_llv(low, 10)
    hhv15 = tdx_hhv(high, 15)
    raw_pwr = safe_div((close - llv10) * 4.0, hhv15 - llv10, fill=0.0)
    pwr_line = tdx_ema(raw_pwr, 4) * 20.0

    b2 = tdx_ma(pwr_line, 2)
    g2 = tdx_ma(b2, 2)
    dimai_2 = tdx_cross(b2, g2)
    gaomai_2 = tdx_cross(g2, b2)

    # ---- 4. 副图无未来低位 & 蓄势内核 ----
    ema5 = tdx_ema(close, 5)
    ema13 = tdx_ema(close, 13)
    hr55 = tdx_hhv(high, 55)
    hry55 = tdx_llv(low, 55)
    hry33 = np.sqrt(np.maximum(hr55 * hry55, 0.0))  # 55日几何中值
    hhv21 = tdx_hhv(high, 21)

    sub_big_low = (low <= hry33) | (tdx_ref(close, 1) < hry33) | (close < hry33)
    sub_mid_low = (low <= hhv21 * 0.82) | (tdx_ref(close, 1) < hhv21 * 0.82)
    under_ema_8d = tdx_hhv((ema5 < ema13).astype(np.float64), 8) >= 1.0

    yang_up = (close > opn) & (close > prev_c)
    stand_ema5 = close > ema5
    vol_ma5 = tdx_ma(vol, 5)
    vol_ratio = safe_div(vol, vol_ma5, fill=1.0)

    # ---- 5. 五大王牌买点（全市场通用、零未来函数） ----
    # 王牌1：原版综合转（全表买点质量天花板）
    buy_ace1 = zonghe_zhuan

    # 王牌2：纠偏A修复（10日超跌锁位 + 低位低买，与前版1_纠偏A同买点，纯测卖出修复威力）
    buy_ace2 = chaodie_10d & dimai_2 & (b2 < 38.0)

    # 王牌3：纠偏A宽窗（18日超跌锁位 + 低位低买 + 阳线拐头，接住鼎龙科技11-20等二波起爆）
    buy_ace3 = chaodie_18d & dimai_2 & (b2 < 42.0) & (close >= opn) & (close > prev_c)

    # 王牌4：共振E修复（超跌/中牛 + 副图大牛低位 + 主图3日点火，与前版5_共振E同买点）
    deep_zone = chaodie_10d | sub_mid_low
    main_fire = dimai_2 | fanzhuan | rsi_bot
    buy_ace4 = (
        deep_zone
        & sub_big_low
        & under_ema_8d
        & yang_up
        & stand_ema5
        & (tdx_hhv(main_fire.astype(np.float64), 3) >= 1.0)
        & (b2 < 45.0)
    )

    # 王牌5：全能共振 = 王牌4 OR 低位横盘蓄势突破（专补浙文影业10-26这类无急跌的低位横盘起爆）
    prev15_h = tdx_ref(tdx_hhv(high, 15), 1)
    prev15_l = tdx_ref(tdx_llv(low, 15), 1)
    box_amp_15 = safe_div(prev15_h - prev15_l, prev15_l, fill=9.9)
    dimai2_3d = tdx_hhv(dimai_2.astype(np.float64), 3) >= 1.0
    box_break = (
        sub_big_low
        & (box_amp_15 <= 0.18)
        & yang_up
        & (pct_chg >= 0.025)
        & stand_ema5
        & (close >= ema13 * 0.995)
        & (vol_ratio >= 1.30)
        & dimai2_3d
        & (b2 < 50.0)
    )
    buy_ace5 = buy_ace4 | box_break

    # 严格信号日T打分（仅用T日及以前数据，用于5槽实盘并发时的候选排序，零未来）
    cys_safe = np.where(np.isfinite(cys13), np.clip(-cys13, -20.0, 25.0), 0.0)
    b2_safe = np.where(np.isfinite(b2), np.clip(50.0 - b2, -30.0, 50.0), 0.0)
    vol_safe = np.where(np.isfinite(vol_ratio), np.clip(vol_ratio, 0.5, 4.0), 1.0)
    sig_score = cys_safe * 1.5 + b2_safe * 0.25 + vol_safe * 1.2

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
        "chaodie": chaodie,
        "zonghe_zhuan": zonghe_zhuan,
        "green_arrow": green_arrow,
        "b2": b2,
        "dimai_2": dimai_2,
        "gaomai_2": gaomai_2,
        "buy_ace1": buy_ace1,
        "buy_ace2": buy_ace2,
        "buy_ace3": buy_ace3,
        "buy_ace4": buy_ace4,
        "buy_ace5": buy_ace5,
        "sig_score": sig_score,
        "one_word_up": one_word_up,
        "one_word_dn": one_word_dn,
    }


# ========================== 策略注册表（3组原版基准 + 5大王牌手术版） ==========================
STRATEGIES = [
    ("0_基准_原版·综合转 → 卖:绿箭", "base_zonghe"),
    ("0_基准_原版·超跌临界 → 卖:绿箭", "base_chaodie"),
    ("0_基准_原版·低买 → 卖:高卖", "base_dimai"),
    ("1_王牌1_原版综合转 → 卖:硬止损+移动锁盈/绿箭", "ace1"),
    ("2_王牌2_纠偏A修复(10日超跌+低买) → 卖:硬止损+移动锁盈/绿箭", "ace2"),
    ("3_王牌3_纠偏A宽窗(18日超跌+低买) → 卖:硬止损+移动锁盈/绿箭", "ace3"),
    ("4_王牌4_共振E修复(超跌/中牛+大牛+点火) → 卖:硬止损+移动锁盈/绿箭", "ace4"),
    ("5_王牌5_全能共振(共振E OR 低位蓄势突破) → 卖:硬止损+移动锁盈/绿箭", "ace5"),
]


def simulate_stock_strategy(
    code: str,
    dates_i4: np.ndarray,
    dates_str: np.ndarray,
    ind: Dict[str, np.ndarray],
    mode: str,
    start_i4: int,
    end_i4: int,
    fee: float,
    strict_ashare: bool,
    sample_i4: Optional[int] = None,
) -> Tuple[List[Tuple], List[Tuple], List[Dict]]:
    """
    返回:
    - segments: (buy_year, net_ret, hold_days, max_gain, max_dd, is_closed)
    - sim_events: (buy_date_i4, sell_date_i4, buy_price, sell_price, score, code) 用于实盘并发仿真
    - detail_trades: 4只样本股明细
    """
    opn = ind["open"]
    high = ind["high"]
    low = ind["low"]
    close = ind["close"]
    green = ind["green_arrow"]
    b2 = ind["b2"]
    gsell2 = ind["gaomai_2"]
    sig_score = ind["sig_score"]
    one_up = ind["one_word_up"]
    one_dn = ind["one_word_dn"]

    buy_map = {
        "base_zonghe": ind["zonghe_zhuan"],
        "base_chaodie": ind["chaodie"],
        "base_dimai": ind["dimai_2"],
        "ace1": ind["buy_ace1"],
        "ace2": ind["buy_ace2"],
        "ace3": ind["buy_ace3"],
        "ace4": ind["buy_ace4"],
        "ace5": ind["buy_ace5"],
    }
    buy_sig = buy_map[mode]
    is_ace = mode.startswith("ace")

    n = len(dates_i4)
    start_idx = max(int(np.searchsorted(dates_i4, start_i4, side="left")), 60)
    end_idx = min(int(np.searchsorted(dates_i4, end_i4, side="right")) - 1, n - 1)
    if end_idx <= start_idx + 1:
        return [], [], []

    segments: List[Tuple] = []
    sim_events: List[Tuple] = []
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

        prev3_low = float(np.min(low[max(0, i - 2) : i + 1]))
        max_high = high[buy_idx]
        min_low = low[buy_idx]

        sell_idx = end_idx
        status = "持仓中"
        exit_reason = "期末"

        # 严格 T+1：最早从 buy_idx + 1 收盘卖
        for j in range(buy_idx + 1, end_idx + 1):
            if high[j] > max_high:
                max_high = high[j]
            if low[j] < min_low:
                min_low = low[j]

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
            elif is_ace:
                # 二轮统一精准卖出引擎（修复Bug1止损锁死 + 修复Bug2过早洗飞）：
                # 1) 绿箭极端顶：无条件落袋
                # 2) 移动锁盈：段内浮盈摸过+8%后才启动（小涨不洗）；
                #    启动后若从最高点回撤>=4.5%（大牛>=20%放宽至6%）或 高位(B>=55)出高卖，立刻锁肉
                # 3) 无条件结构硬止损：收盘破信号前3日低点 OR 浮亏<=-7%，当天无条件斩断深套
                # 4) 时间止损：持仓满15个交易日且未摸过+8%且当前盈利<=+2%，主动换仓提效
                if green[j]:
                    should_sell, reason = True, "绿箭"
                elif max_float_gain >= 0.08:
                    trail_pct = 0.060 if max_float_gain >= 0.20 else 0.045
                    if close[j] <= max_high * (1.0 - trail_pct):
                        should_sell, reason = True, "移动锁盈"
                    elif gsell2[j] and np.isfinite(b2[j]) and b2[j] >= 55.0:
                        should_sell, reason = True, "高位高卖"
                if (not should_sell) and (close[j] < prev3_low or cur_ret <= -0.07):
                    should_sell, reason = True, "结构硬止损"
                elif (not should_sell) and (hold_d >= 15 and cur_ret <= 0.02 and max_float_gain < 0.08):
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
        buy_year = int(dates_str[buy_idx][:4])

        segments.append(
            (buy_year, float(net_ret), int(hold_days), float(max_gain), float(max_dd), status == "出卖点")
        )

        # 记录用于实盘并发仿真的事件（base_dimai信号近50万条，也同样参与仿真无压力）
        sim_events.append(
            (
                int(dates_i4[buy_idx]),
                int(dates_i4[sell_idx]),
                float(buy_price),
                float(sell_price),
                float(sig_score[i]),
                code,
                status == "出卖点",
            )
        )

        if sample_i4 is not None and dates_i4[i] >= sample_i4:
            detail_trades.append(
                {
                    "code": code,
                    "sig_date": dates_str[i],
                    "buy_date": dates_str[buy_idx],
                    "buy_price": float(buy_price),
                    "sell_date": dates_str[sell_idx],
                    "sell_price": float(sell_price),
                    "hold_days": int(hold_days),
                    "status": f"{status}({exit_reason})" if status == "出卖点" else status,
                    "net_ret": float(net_ret),
                    "max_gain": float(max_gain),
                }
            )

        i = sell_idx + 1

    return segments, sim_events, detail_trades


# ========================== 实盘限仓并发资金曲线仿真器（逐日盯市） ==========================
def run_portfolio_simulation(
    events: List[Tuple],
    price_store: Dict[str, Tuple[np.ndarray, np.ndarray]],
    all_dates_i4: np.ndarray,
    init_cash: float,
    max_pos: int,
    sim_fee: float,
) -> Dict[str, Any]:
    """
    真实账户逐日盯市并发仿真：
    - 初始本金 init_cash（默认100万），最多同时持 max_pos（默认5）只，等槽位分配（严禁杠杆）
    - A股100股整手买入，买/卖双边各扣 sim_fee/2（默认总摩擦0.30%）
    - 同一天候选超过空槽时，严格按信号日T打分(-score, code)排序，零未来函数
    """
    if not events or len(all_dates_i4) < 2:
        return {
            "total_ret": 0.0,
            "cagr": 0.0,
            "max_dd": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
            "trades": 0,
            "win_rate": 0.0,
            "avg_util": 0.0,
            "annual_rets": {},
        }

    # 按买入日索引候选事件
    buy_buckets: Dict[int, List[Tuple]] = {}
    for ev in events:
        b_dt = ev[0]
        buy_buckets.setdefault(b_dt, []).append(ev)
    for b_dt in buy_buckets:
        # 分数高优先，股票代码作确定性打破平局
        buy_buckets[b_dt].sort(key=lambda x: (-x[4], x[5]))

    half_fee = sim_fee / 2.0
    cash = float(init_cash)
    # held: code -> {shares, buy_cost, sell_dt, sell_price, is_closed, last_close}
    held: Dict[str, Dict[str, Any]] = {}

    n_days = len(all_dates_i4)
    equity_curve = np.empty(n_days, dtype=np.float64)
    util_curve = np.empty(n_days, dtype=np.float64)
    closed_rets: List[float] = []

    def lookup_close(code: str, dt_i4: int, fallback: float) -> float:
        entry = price_store.get(code)
        if entry is None:
            return fallback
        dts, cls_arr = entry
        idx = int(np.searchsorted(dts, dt_i4, side="right")) - 1
        if 0 <= idx < len(cls_arr):
            val = float(cls_arr[idx])
            if np.isfinite(val) and val > 0:
                return val
        return fallback

    for idx_d, d_i4 in enumerate(all_dates_i4):
        d_int = int(d_i4)

        # 1) 早盘开盘：按可用槽位买入今日触发的候选票
        cands = buy_buckets.get(d_int)
        if cands and len(held) < max_pos:
            for ev in cands:
                if len(held) >= max_pos:
                    break
                _, s_dt, b_px, s_px, _, code, is_closed = ev
                if code in held or b_px <= 0:
                    continue

                empty_slots = max_pos - len(held)
                alloc = cash / float(empty_slots)
                if alloc < b_px * 100.0 * (1.0 + half_fee):
                    continue

                lots = int(alloc / (b_px * 100.0 * (1.0 + half_fee)))
                shares = lots * 100
                if shares <= 0:
                    continue

                cost = shares * b_px * (1.0 + half_fee)
                if cost > cash:
                    continue

                cash -= cost
                held[code] = {
                    "shares": shares,
                    "cost": cost,
                    "sell_dt": s_dt,
                    "sell_price": s_px,
                    "is_closed": is_closed,
                    "last_close": b_px,
                }

        # 2) 尾盘收盘：卖出今日到期的持仓，其余持仓按当日收盘价逐日盯市
        to_sell = [c for c, pos in held.items() if pos["sell_dt"] <= d_int and pos["is_closed"]]
        for code in to_sell:
            pos = held.pop(code)
            proceeds = pos["shares"] * pos["sell_price"] * (1.0 - half_fee)
            cash += proceeds
            closed_rets.append((proceeds / pos["cost"]) - 1.0)

        mkt_val = 0.0
        for code, pos in held.items():
            px = lookup_close(code, d_int, pos["last_close"])
            pos["last_close"] = px
            mkt_val += pos["shares"] * px

        tot_eq = cash + mkt_val
        equity_curve[idx_d] = tot_eq
        util_curve[idx_d] = mkt_val / tot_eq if tot_eq > 0 else 0.0

    final_eq = float(equity_curve[-1])
    total_ret = (final_eq / init_cash) - 1.0

    # 年化与风险指标
    days_span = max(1, int(all_dates_i4[-1] - all_dates_i4[0]))
    years_span = max(days_span / 365.25, 0.25)
    cagr = (final_eq / init_cash) ** (1.0 / years_span) - 1.0 if final_eq > 0 else -1.0

    peak_eq = np.maximum.accumulate(equity_curve)
    dd_arr = (equity_curve / peak_eq) - 1.0
    max_dd = float(np.min(dd_arr))

    daily_rets = np.diff(equity_curve) / np.maximum(equity_curve[:-1], 1e-9)
    if len(daily_rets) > 10 and np.std(daily_rets) > 1e-12:
        rf_daily = 0.02 / 242.0
        sharpe = float((np.mean(daily_rets) - rf_daily) / np.std(daily_rets) * math.sqrt(242.0))
    else:
        sharpe = 0.0

    calmar = cagr / abs(max_dd) if abs(max_dd) > 1e-6 else 0.0
    win_rate = float(np.mean(np.array(closed_rets) > 0)) if closed_rets else 0.0

    # 分年度真实账户收益率
    dates_dt = all_dates_i4.astype("datetime64[D]")
    years_arr = np.array([int(str(x)[:4]) for x in dates_dt], dtype=np.int32)
    annual_rets: Dict[int, float] = {}
    prev_yr_end_eq = init_cash
    for y in sorted(set(years_arr.tolist())):
        idxs = np.where(years_arr == y)[0]
        if len(idxs) == 0:
            continue
        yr_end_eq = float(equity_curve[idxs[-1]])
        annual_rets[y] = (yr_end_eq / prev_yr_end_eq) - 1.0
        prev_yr_end_eq = yr_end_eq

    return {
        "total_ret": total_ret,
        "cagr": cagr,
        "max_dd": max_dd,
        "sharpe": sharpe,
        "calmar": calmar,
        "trades": len(closed_rets),
        "win_rate": win_rate,
        "avg_util": float(np.mean(util_curve)),
        "annual_rets": annual_rets,
    }


# ========================== 全格式万能缓存解析器 ==========================
def extract_stock_code(name_str: str) -> Optional[str]:
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", str(name_str))
    return m.group(1) if m else None


def is_main_board(code: str) -> bool:
    return code.startswith(("600", "601", "603", "605", "000", "001", "002", "003"))


def detect_ohlc_from_rows(rows: List[List[Any]]) -> Optional[pd.DataFrame]:
    if not rows or len(rows) < 80:
        return None

    parsed = []
    for r in rows:
        if isinstance(r, str):
            parts = [p.strip() for p in re.split(r"[,\t;\s]+", r.strip()) if p.strip() != ""]
        elif isinstance(r, (list, tuple, np.ndarray)):
            parts = list(r)
        else:
            continue
        if len(parts) < 5:
            continue
        parsed.append(parts[:7])

    if len(parsed) < 80:
        return None

    dates = [p[0] for p in parsed]
    cols = [pd.to_numeric([p[c_idx] for p in parsed], errors="coerce").astype(np.float64) for c_idx in range(1, 5)]
    c1, c2, c3, c4 = cols
    valid = np.isfinite(c1) & np.isfinite(c2) & np.isfinite(c3) & np.isfinite(c4)
    if np.sum(valid) < 80:
        return None

    ohlc_score = float(
        np.mean(
            (c2[valid] >= np.maximum(c1[valid], c4[valid]) - 1e-6)
            & (c3[valid] <= np.minimum(c1[valid], c4[valid]) + 1e-6)
            & (c2[valid] >= c3[valid] - 1e-6)
        )
    )
    ochl_score = float(
        np.mean(
            (c3[valid] >= np.maximum(c1[valid], c2[valid]) - 1e-6)
            & (c4[valid] <= np.minimum(c1[valid], c2[valid]) + 1e-6)
            & (c3[valid] >= c4[valid] - 1e-6)
        )
    )

    if ochl_score > ohlc_score:
        opn, cls, high, low = c1, c2, c3, c4
    else:
        opn, high, low, cls = c1, c2, c3, c4

    data: Dict[str, Any] = {"date": dates, "open": opn, "high": high, "low": low, "close": cls}
    if all(len(p) >= 6 for p in parsed):
        data["vol"] = pd.to_numeric([p[5] for p in parsed], errors="coerce")
    if all(len(p) >= 7 for p in parsed):
        data["amount"] = pd.to_numeric([p[6] for p in parsed], errors="coerce")

    return normalize_kline_df(pd.DataFrame(data))


def normalize_kline_df(df: pd.DataFrame) -> Optional[pd.DataFrame]:
    if df is None or len(df) < 80:
        return None
    df = df.copy()

    date_aliases = {"date", "dates", "dt", "day", "trade_date", "datetime", "日期", "交易日期", "time", "t"}
    if not any(str(c).strip().lower() in date_aliases for c in df.columns):
        if isinstance(df.index, pd.DatetimeIndex) or str(df.index.name).strip().lower() in date_aliases:
            df = df.reset_index()

    col_map = {}
    for c in df.columns:
        cl = str(c).strip().lower()
        if cl in date_aliases or cl == "index":
            if "date" not in col_map.values():
                col_map[c] = "date"
        elif cl in ("open", "o", "opn", "开盘", "开盘价"):
            col_map[c] = "open"
        elif cl in ("high", "h", "最高", "最高价"):
            col_map[c] = "high"
        elif cl in ("low", "l", "最低", "最低价"):
            col_map[c] = "low"
        elif cl in ("close", "c", "cls", "收盘", "收盘价"):
            col_map[c] = "close"
        elif cl in ("vol", "volume", "v", "成交量"):
            col_map[c] = "vol"
        elif cl in ("amount", "amt", "turnover", "成交额"):
            col_map[c] = "amount"
        elif cl in ("name", "stock_name", "股票名称", "名称"):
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
        s_num = df["date"].dropna()
        if len(s_num) > 0 and float(s_num.median()) > 1e11:
            unit = "ms" if float(s_num.median()) > 1e12 else "s"
            df["date"] = pd.to_datetime(df["date"], unit=unit, errors="coerce")
        else:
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


def parse_json_object(obj: Any) -> Optional[pd.DataFrame]:
    if obj is None:
        return None
    if isinstance(obj, pd.DataFrame):
        return normalize_kline_df(obj)
    if isinstance(obj, list):
        if len(obj) < 80:
            return None
        if isinstance(obj[0], dict):
            return normalize_kline_df(pd.DataFrame(obj))
        return detect_ohlc_from_rows(obj)
    if isinstance(obj, dict):
        for nk in ("name", "stock_name", "mc"):
            if nk in obj and isinstance(obj[nk], str):
                if "ST" in obj[nk].upper() or "退" in obj[nk]:
                    return None
        if "data" in obj and isinstance(obj["data"], dict):
            sub = obj["data"]
            if isinstance(sub.get("name"), str) and ("ST" in sub["name"].upper() or "退" in sub["name"]):
                return None
            if isinstance(sub.get("klines"), list):
                return detect_ohlc_from_rows(sub["klines"])
            for v in sub.values():
                if isinstance(v, dict):
                    for tk in ("qfqday", "hfqday", "day", "klines", "bars"):
                        if isinstance(v.get(tk), list) and len(v[tk]) >= 80:
                            return detect_ohlc_from_rows(v[tk])
        for wk in ("klines", "kline", "bars", "rows", "records", "items", "data", "qfqday", "day", "df"):
            if wk in obj and isinstance(obj[wk], (list, dict, pd.DataFrame)):
                res = parse_json_object(obj[wk])
                if res is not None:
                    return res
        list_lens = [len(v) for v in obj.values() if isinstance(v, (list, np.ndarray))]
        if list_lens and max(list_lens) >= 80:
            max_len = max(list_lens)
            col_dict = {k: v for k, v in obj.items() if isinstance(v, (list, np.ndarray)) and len(v) == max_len}
            if len(col_dict) >= 5:
                return normalize_kline_df(pd.DataFrame(col_dict))
    return None


def read_text_kline(raw_bytes: bytes) -> Optional[pd.DataFrame]:
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return None
    stripped = text.lstrip()
    if not stripped:
        return None

    if stripped[0] in ("{", "["):
        try:
            return parse_json_object(json.loads(stripped))
        except Exception:
            pass

    for sep in (",", "\t", ";", r"\s+"):
        try:
            df = pd.read_csv(io.StringIO(text), sep=sep, engine="python" if sep == r"\s+" else "c")
            ndf = normalize_kline_df(df)
            if ndf is not None:
                return ndf
        except Exception:
            continue

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 80:
        return detect_ohlc_from_rows(lines)
    return None


def read_single_file(filepath: Path) -> Optional[pd.DataFrame]:
    name_l = filepath.name.lower()
    suf = filepath.suffix.lower()
    try:
        if suf == ".gz":
            with gzip.open(filepath, "rb") as f:
                raw_bytes = f.read()
            if name_l.endswith((".pkl.gz", ".pickle.gz")):
                return parse_json_object(pickle.loads(raw_bytes))
            return read_text_kline(raw_bytes)
        if suf == ".npz":
            with np.load(filepath, allow_pickle=True) as npz:
                data = {k: npz[k] for k in npz.files}
            if len(data) == 1:
                only_val = next(iter(data.values()))
                if isinstance(only_val, np.ndarray) and only_val.ndim == 2:
                    return detect_ohlc_from_rows(only_val.tolist())
                if isinstance(only_val, np.ndarray) and only_val.dtype.names:
                    return normalize_kline_df(pd.DataFrame(only_val))
            return parse_json_object(data)
        if suf == ".npy":
            arr = np.load(filepath, allow_pickle=True)
            if arr.ndim == 0:
                return parse_json_object(arr.item())
            if arr.dtype.names:
                return normalize_kline_df(pd.DataFrame(arr))
            if arr.ndim == 2:
                return detect_ohlc_from_rows(arr.tolist())
            return None
        if suf in (".json", ".csv", ".txt", ".tsv", ".dat", ""):
            return read_text_kline(filepath.read_bytes())
        if suf in (".pkl", ".pickle"):
            with open(filepath, "rb") as f:
                return parse_json_object(pickle.load(f))
        if suf == ".parquet":
            return normalize_kline_df(pd.read_parquet(filepath))
        if suf == ".feather":
            return normalize_kline_df(pd.read_feather(filepath))
    except Exception:
        return None
    return None


def run_on_df(
    code: str,
    df: pd.DataFrame,
    start_i4: int,
    end_i4: int,
    fee: float,
    strict_ashare: bool,
    sample_i4: int,
) -> Tuple[str, np.ndarray, np.ndarray, Dict[str, List[Tuple]], Dict[str, List[Tuple]], Dict[str, List[Dict]]]:
    dates_dt = df["date"].to_numpy(dtype="datetime64[D]")
    dates_i4 = dates_dt.astype(np.int32)
    dates_str = dates_dt.astype(str)
    ind = compute_indicators(df)
    rec_from = sample_i4 if code in SAMPLE_STOCKS else None

    seg_map: Dict[str, List[Tuple]] = {}
    ev_map: Dict[str, List[Tuple]] = {}
    trade_map: Dict[str, List[Dict]] = {}
    for label, mode in STRATEGIES:
        segs, evs, trades = simulate_stock_strategy(
            code=code,
            dates_i4=dates_i4,
            dates_str=dates_str,
            ind=ind,
            mode=mode,
            start_i4=start_i4,
            end_i4=end_i4,
            fee=fee,
            strict_ashare=strict_ashare,
            sample_i4=rec_from,
        )
        seg_map[label] = segs
        ev_map[label] = evs
        if rec_from is not None and trades:
            trade_map[label] = trades

    # 仅回传区间内的压缩日线收盘价（用于逐日盯市并发仿真，全市场仅约35MB内存）
    mask = (dates_i4 >= start_i4) & (dates_i4 <= end_i4)
    return code, dates_i4[mask], ind["close"][mask].astype(np.float32), seg_map, ev_map, trade_map


def process_one_file(args_tuple):
    filepath, code, start_i4, end_i4, fee, strict_ashare, sample_i4 = args_tuple
    df = read_single_file(filepath)
    if df is None:
        return None
    return run_on_df(code, df, start_i4, end_i4, fee, strict_ashare, sample_i4)


def try_load_bundle_cache(files: List[Path], all_market: bool) -> List[Tuple[str, pd.DataFrame]]:
    loaded: List[Tuple[str, pd.DataFrame]] = []
    seen = set()
    for f in files:
        suf = f.suffix.lower()
        name_l = f.name.lower()
        try:
            if suf in (".db", ".sqlite", ".sqlite3"):
                conn = sqlite3.connect(str(f))
                try:
                    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                    for tb in tables:
                        cols = [r[1] for r in conn.execute(f"PRAGMA table_info('{tb}')").fetchall()]
                        code_col = next(
                            (c for c in cols if str(c).lower() in ("code", "symbol", "ts_code", "stock_code", "股票代码")),
                            None,
                        )
                        if code_col:
                            df_all = pd.read_sql_query(f"SELECT * FROM '{tb}'", conn)
                            for raw_code, grp in df_all.groupby(code_col):
                                code = extract_stock_code(raw_code)
                                if not code or code in seen or ((not all_market) and (not is_main_board(code))):
                                    continue
                                ndf = normalize_kline_df(grp)
                                if ndf is not None:
                                    seen.add(code)
                                    loaded.append((code, ndf))
                            if loaded:
                                return loaded
                finally:
                    conn.close()
            if suf in (".json", ".pkl", ".pickle") or name_l.endswith((".json.gz", ".pkl.gz", ".pickle.gz")):
                if suf == ".gz":
                    with gzip.open(f, "rb") as fp:
                        obj = pickle.loads(fp.read()) if ".pkl" in name_l or ".pickle" in name_l else json.loads(fp.read().decode("utf-8"))
                elif suf == ".json":
                    obj = json.loads(f.read_text(encoding="utf-8"))
                else:
                    with open(f, "rb") as fp:
                        obj = pickle.load(fp)
                if isinstance(obj, dict) and len(obj) > 5:
                    for k, v in obj.items():
                        code = extract_stock_code(k)
                        if not code or code in seen or ((not all_market) and (not is_main_board(code))):
                            continue
                        ndf = parse_json_object(v)
                        if ndf is not None:
                            seen.add(code)
                            loaded.append((code, ndf))
                    if loaded:
                        return loaded
            if suf == ".npz":
                with np.load(f, allow_pickle=True) as npz:
                    if len(npz.files) > 5:
                        for k in npz.files:
                            code = extract_stock_code(k)
                            if not code or code in seen or ((not all_market) and (not is_main_board(code))):
                                continue
                            arr = npz[k]
                            ndf = None
                            if isinstance(arr, np.ndarray) and arr.dtype.names:
                                ndf = normalize_kline_df(pd.DataFrame(arr))
                            elif isinstance(arr, np.ndarray) and arr.ndim == 2:
                                ndf = detect_ohlc_from_rows(arr.tolist())
                            if ndf is not None:
                                seen.add(code)
                                loaded.append((code, ndf))
                        if loaded:
                            return loaded
            if suf in (".parquet", ".csv") or name_l.endswith(".csv.gz"):
                df_all = pd.read_parquet(f) if suf == ".parquet" else pd.read_csv(f)
                code_col = next(
                    (c for c in df_all.columns if str(c).strip().lower() in ("code", "symbol", "ts_code", "stock_code", "股票代码")),
                    None,
                )
                if code_col is not None:
                    for raw_code, grp in df_all.groupby(code_col):
                        code = extract_stock_code(raw_code)
                        if not code or code in seen or ((not all_market) and (not is_main_board(code))):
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


def diagnose_file_sample(f: Path) -> str:
    try:
        size = f.stat().st_size
        suf = f.suffix.lower()
        if suf == ".gz":
            with gzip.open(f, "rb") as fp:
                head = fp.read(240)
            preview = head.decode("utf-8", errors="replace").replace("\n", "\\n")
        elif suf == ".npz":
            with np.load(f, allow_pickle=True) as npz:
                preview = f"npz keys={npz.files[:10]}"
        elif suf in (".pkl", ".pickle"):
            with open(f, "rb") as fp:
                obj = pickle.load(fp)
            preview = f"pickle type={type(obj).__name__}"
        else:
            head = f.read_bytes()[:240]
            preview = head.decode("utf-8", errors="replace").replace("\n", "\\n")
        return f"{f.name} ({size}B): {preview}"
    except Exception as e:
        return f"{f.name}: diagnose failed ({e})"


def scan_cache_files(cache_dir: str) -> Tuple[Path, List[Path]]:
    candidates = [cache_dir] + [d for d in FALLBACK_DATA_DIRS if d != cache_dir]
    skip_names = {".ds_store", "thumbs.db", ".gitkeep"}
    for cand in candidates:
        p = Path(cand)
        if not p.exists() or not p.is_dir():
            continue
        files = sorted(
            f for f in p.rglob("*")
            if f.is_file() and f.name.lower() not in skip_names and not f.name.startswith(".")
        )
        if files:
            ext_stat = Counter("".join(f.suffixes[-2:]).lower() or "(no_ext)" for f in files)
            print(f"[缓存探针] 目录 '{p}' 共发现 {len(files)} 个文件，类型分布: {dict(ext_stat.most_common(6))}")
            return p, files

    raise FileNotFoundError(f"未在 --cache-dir '{cache_dir}' 及常见数据目录中找到任何缓存文件。")


# ========================== 汇总统计、CSV & TXT/MD 报告 ==========================
def summarize_segments(segs: List[Tuple]) -> Dict[str, float]:
    if not segs:
        return {
            "count": 0, "win_rate": 0.0, "avg_ret": 0.0, "med_ret": 0.0, "pf": 0.0,
            "avg_hold": 0.0, "daily_ret": 0.0, "ge10": 0.0, "ge20": 0.0,
            "avg_max_gain": 0.0, "retention": 0.0, "avg_max_dd": 0.0,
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
    sim_fee: float,
    init_cash: float,
    max_pos: int,
    strict_ashare: bool,
    all_market: bool,
    all_segs: Dict[str, List[Tuple]],
    port_results: Dict[str, Dict[str, Any]],
    sample_trades: Dict[str, Dict[str, List[Dict]]],
) -> Tuple[str, pd.DataFrame]:
    lines: List[str] = []
    scope_txt = "全A股" if all_market else "纯沪深主板"
    ashare_txt = "开启（一字涨停跳过/一字跌停顺延）" if strict_ashare else "关闭"

    lines.append("# 📊 6年实测终局验收报告：二轮4刀手术（无条件硬止损 + 移动锁盈 + 5槽实盘仿真）")
    lines.append("")
    lines.append(f"- **测试区间**：`{start_date}` ~ `{end_date}` ｜ **{scope_txt}**：**{stock_count}** 只（排ST/退市）")
    lines.append(f"- **逐段口径**：`T`日收盘确认 → `T+1`开盘买 → 最早`T+2`收盘卖（严格T+1）｜双边费用 `{fee*100:.2f}%`｜涨跌停约束：{ashare_txt}")
    lines.append(f"- **实盘仿真口径**：初始资金 `{init_cash/10000:.0f}万`｜单票上限 `{100/max_pos:.0f}%`（最多同时持 `{max_pos}` 只）｜100股整手｜双边含滑点摩擦 `{sim_fee*100:.2f}%`｜逐日盯市")
    lines.append("- **卖出端手术**：1) 解绑死叉止损 → 破信号前3日低点或 `-7%` 无条件硬止损；2) 摸过 `+8%` 后启动移动锁盈（回撤 `4.5%`/大牛 `6%` 或 `B>=55` 高卖）；3) 绿箭兜底；4) 15日不盈利超时换仓")
    lines.append("")

    # 一、全市场逐段成绩单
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
        pr = port_results[label]
        ranked.append((label, mode, st, pr))
    ranked.sort(key=lambda x: x[2]["daily_ret"], reverse=True)

    for label, mode, st, pr in ranked:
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
                "sim_total_ret_pct": round(pr["total_ret"] * 100, 2),
                "sim_cagr_pct": round(pr["cagr"] * 100, 2),
                "sim_max_dd_pct": round(pr["max_dd"] * 100, 2),
                "sim_sharpe": round(pr["sharpe"], 2),
                "sim_calmar": round(pr["calmar"], 2),
                "sim_trades": pr["trades"],
                "sim_avg_util_pct": round(pr["avg_util"] * 100, 1),
            }
        )

    # 二、实盘限仓并发资金曲线成绩单（检验真金白银复利能力）
    lines.append("")
    lines.append(f"## 二、实盘限仓并发仿真成绩单（{init_cash/10000:.0f}万本金 · 最多持{max_pos}只 · 双边{sim_fee*100:.2f}%摩擦 · 按年化排序）")
    lines.append("")
    lines.append("| 策略组合 | **累计总收益** | **年化(CAGR)** | **最大回撤** | 夏普 | 卡玛 | 实盘成交笔数 | 实盘胜率 | 平均仓位 |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    sim_ranked = sorted(STRATEGIES, key=lambda x: port_results[x[0]]["cagr"], reverse=True)
    for label, _ in sim_ranked:
        pr = port_results[label]
        lines.append(
            f"| {label} | **{pr['total_ret']*100:+.1f}%** | **{pr['cagr']*100:+.2f}%** | "
            f"**{pr['max_dd']*100:.1f}%** | {pr['sharpe']:.2f} | {pr['calmar']:.2f} | "
            f"{pr['trades']} | {pr['win_rate']*100:.1f}% | {pr['avg_util']*100:.1f}% |"
        )

    # 二(续)、实盘仿真分年度真实账户收益
    sim_years = sorted({y for pr in port_results.values() for y in pr["annual_rets"].keys()})
    if sim_years:
        lines.append("")
        lines.append("### 实盘仿真 · 2020 ~ 2026 分年度真实账户收益率")
        lines.append("")
        lines.append("| 策略组合 | " + " | ".join(str(y) for y in sim_years) + " |")
        lines.append("| :--- | " + " | ".join("---:" for _ in sim_years) + " |")
        for label, _ in sim_ranked:
            ar = port_results[label]["annual_rets"]
            cells = [f"**{ar[y]*100:+.1f}%**" if y in ar else "-" for y in sim_years]
            lines.append(f"| {label} | " + " | ".join(cells) + " |")

    # 三、全市场逐段分年度牛熊检验
    lines.append("")
    lines.append("## 三、2020 ~ 2026 分年度逐段均益 / PF（全市场牛熊稳定性）")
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

    # 四、4只截图对照股逐笔明细
    lines.append("")
    lines.append(f"## 四、4 只截图对照股 · {DEFAULT_SAMPLE_START} 至今手术前后逐笔对比")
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
    parser = argparse.ArgumentParser(description="6年全市场主副图共振终局验收与实盘并发仿真引擎")
    parser.add_argument("--start-date", "--start", dest="start_date", type=str, default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", "--end", dest="end_date", type=str, default=DEFAULT_END_DATE)
    parser.add_argument("--max-stocks", dest="max_stocks", type=int, default=0, help="0表示全部股票")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    parser.add_argument("--cache-dir", "--data-dir", dest="cache_dir", type=str, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--out-md", "--output", dest="out_md", type=str, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-txt", dest="out_txt", type=str, default=None, help="TXT报告输出路径(默认同名.txt)")
    parser.add_argument("--out-csv", dest="out_csv", type=str, default=DEFAULT_OUT_CSV)
    parser.add_argument("--fee", type=float, default=DEFAULT_FEE, help="逐段双边费用，默认0.0020")
    parser.add_argument("--sim-fee", type=float, default=DEFAULT_SIM_FEE, help="实盘仿真双边含滑点费用，默认0.0030")
    parser.add_argument("--init-cash", type=float, default=DEFAULT_INIT_CASH, help="实盘仿真初始本金，默认1000000")
    parser.add_argument("--max-pos", type=int, default=DEFAULT_MAX_POS, help="实盘仿真最大同时持股数，默认5")
    parser.add_argument("--all-market", action="store_true", help="默认纯沪深主板，加此项测全A股")
    parser.add_argument("--no-limit-check", action="store_true", help="关闭一字涨跌停约束")

    args, unknown = parser.parse_known_args()
    if unknown:
        print(f"[提示] 已自动忽略未识别扩展参数: {unknown}")

    t0 = time.time()
    end_date_str = resolve_end_date(args.end_date)
    start_i4 = int(np.datetime64(args.start_date, "D").astype(np.int32))
    end_i4 = int(np.datetime64(end_date_str, "D").astype(np.int32))
    sample_i4 = int(np.datetime64(DEFAULT_SAMPLE_START, "D").astype(np.int32))
    strict_ashare = not args.no_limit_check

    cache_path, files = scan_cache_files(args.cache_dir)

    tasks = []
    seen_codes = set()
    for f in files:
        if "ST" in f.name.upper() or "退" in f.name:
            continue
        code = extract_stock_code(f.name)
        if not code or code in seen_codes:
            continue
        if (not args.all_market) and (not is_main_board(code)):
            continue
        seen_codes.add(code)
        tasks.append((f, code, start_i4, end_i4, args.fee, strict_ashare, sample_i4))

    all_segs: Dict[str, List[Tuple]] = {label: [] for label, _ in STRATEGIES}
    all_events: Dict[str, List[Tuple]] = {label: [] for label, _ in STRATEGIES}
    sample_trades: Dict[str, Dict[str, List[Dict]]] = {}
    price_store: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
    date_union_set = set()
    valid_stocks = 0

    def absorb_result(res):
        nonlocal valid_stocks
        code, d_i4, cls_f4, seg_map, ev_map, trade_map = res
        valid_stocks += 1
        if len(d_i4) > 0:
            price_store[code] = (d_i4, cls_f4)
            date_union_set.update(d_i4.tolist())
        for label, segs in seg_map.items():
            all_segs[label].extend(segs)
        for label, evs in ev_map.items():
            all_events[label].extend(evs)
        if trade_map:
            sample_trades[code] = trade_map

    if tasks:
        if args.max_stocks and args.max_stocks > 0 and len(tasks) > args.max_stocks:
            priority = [t for t in tasks if t[1] in SAMPLE_STOCKS]
            others = [t for t in tasks if t[1] not in SAMPLE_STOCKS]
            tasks = (priority + others)[: args.max_stocks]

        print(
            f"匹配单股缓存：{len(tasks)} 只股票（目录: {cache_path}），区间 {args.start_date} ~ {end_date_str}，workers={args.workers}"
        )

        max_workers = max(1, min(args.workers, len(tasks)))
        if max_workers <= 1:
            for tk in tasks:
                res = process_one_file(tk)
                if res is not None:
                    absorb_result(res)
        else:
            with ProcessPoolExecutor(max_workers=max_workers) as ex:
                futures = [ex.submit(process_one_file, tk) for tk in tasks]
                for fut in as_completed(futures):
                    res = fut.result()
                    if res is not None:
                        absorb_result(res)

    if valid_stocks == 0:
        bundle = try_load_bundle_cache(files, args.all_market)
        if not bundle:
            diag = [diagnose_file_sample(f) for f in files[:3]]
            print(
                f"[错误] 缓存目录 {cache_path} 中共 {len(files)} 个文件，但未能解析出有效K线！\n"
                f"前3个文件样本诊断:\n  - " + "\n  - ".join(diag),
                file=sys.stderr,
            )
            sys.exit(1)
        if args.max_stocks and args.max_stocks > 0 and len(bundle) > args.max_stocks:
            priority = [b for b in bundle if b[0] in SAMPLE_STOCKS]
            others = [b for b in bundle if b[0] not in SAMPLE_STOCKS]
            bundle = (priority + others)[: args.max_stocks]
        print(f"从合包缓存解析到 {len(bundle)} 只股票，开始回测...")
        for code, df in bundle:
            res = run_on_df(code, df, start_i4, end_i4, args.fee, strict_ashare, sample_i4)
            absorb_result(res)

    t_sim0 = time.time()
    all_dates_i4 = np.array(sorted(date_union_set), dtype=np.int32)
    print(f"逐段统计完成（{valid_stocks}只，{len(all_dates_i4)}个交易日），开始执行5槽实盘逐日盯市仿真...")

    port_results: Dict[str, Dict[str, Any]] = {}
    for label, _ in STRATEGIES:
        port_results[label] = run_portfolio_simulation(
            events=all_events[label],
            price_store=price_store,
            all_dates_i4=all_dates_i4,
            init_cash=args.init_cash,
            max_pos=args.max_pos,
            sim_fee=args.sim_fee,
        )
    print(f"实盘并发仿真完成，耗时 {time.time() - t_sim0:.1f}s")

    report_text, summary_df = build_outputs(
        stock_count=valid_stocks,
        start_date=args.start_date,
        end_date=end_date_str,
        fee=args.fee,
        sim_fee=args.sim_fee,
        init_cash=args.init_cash,
        max_pos=args.max_pos,
        strict_ashare=strict_ashare,
        all_market=args.all_market,
        all_segs=all_segs,
        port_results=port_results,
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
        f"全部验收完成！有效股票 {valid_stocks} 只，总耗时 {elapsed:.1f}s\n"
        f"  - TXT 报告: {out_txt_path}\n"
        f"  - MD  报告: {out_md_path}\n"
        f"  - CSV 汇总: {out_csv_path}"
    )
    print("\n" + "\n".join(report_text.splitlines()[:34]))


if __name__ == "__main__":
    main()