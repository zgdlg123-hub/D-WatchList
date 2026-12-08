#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backtest_timely_wave_6y.py
====================================================================
6年全市场「原指标基准 vs 买卖点纠偏提纯版」纯逐段对比回测脚本
- 核心底座：严格提取自原版主图第一梯队(CYS13超跌/KDJ反转/绿箭)与第四梯队(动力线B/G)
- 纠偏目标：全股票通用、零未来函数、修复原指标“买点偏早/高位乱买”与“卖点过慢吐利润”
- 撮合规则：T日收盘出信号 -> T+1日开盘买 -> 最早T+2日收盘卖(严格T+1)，双边扣费默认0.20%
====================================================================
"""

import argparse
import os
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
DEFAULT_END_DATE = "2026-12-09"
DEFAULT_FEE = 0.0020          # 双边总费用 0.20%（与原报告保持一致，实盘可调至0.004）
DEFAULT_SAMPLE_START = "2026-07-01"
DEFAULT_OUTPUT_MD = "timely_wave_corrected_report.md"

SAMPLE_STOCKS = {
    "002872": "天圣制药",
    "603004": "鼎龙科技",
    "601599": "浙文影业",
    "002579": "中京电子",
}

# 常见数据目录自动探测顺序（如你的GitHub目录名不同，用 --data-dir 指定即可）
AUTO_DATA_DIRS = [
    "./data",
    "./data/daily",
    "./data_daily",
    "./kline",
    "./kline_daily",
    "./stocks",
    "./stock_data",
    "./tdx_data",
]


# ========================== 通达信算子无未来精确实现 ==========================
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
    """CROSS(A, B): 今日A>B 且 昨日A<=B"""
    a_arr = np.asarray(a, dtype=np.float64)
    b_arr = np.asarray(b, dtype=np.float64)
    if b_arr.ndim == 0:
        b_arr = np.full_like(a_arr, float(b_arr))
    if a_arr.ndim == 0:
        a_arr = np.full_like(b_arr, float(a_arr))
    prev_a = tdx_ref(a_arr, 1)
    prev_b = tdx_ref(b_arr, 1)
    valid = (~np.isnan(a_arr)) & (~np.isnan(b_arr)) & (~np.isnan(prev_a)) & (~np.isnan(prev_b))
    return valid & (a_arr > b_arr) & (prev_a <= prev_b)


def tdx_filter(cond: np.ndarray, n: int) -> np.ndarray:
    """通达信 FILTER(X, N): X满足后，过滤其后连续N周期内的信号"""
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
    diff = close - lc
    diff = np.where(np.isnan(diff), 0.0, diff)
    up = tdx_sma(np.maximum(diff, 0.0), n, 1)
    dn = tdx_sma(np.abs(diff), n, 1)
    return np.where(dn > 1e-12, (up / dn) * 100.0, 50.0)


def calc_calibrated_vwap(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    vol: np.ndarray,
    amount: Optional[np.ndarray],
) -> np.ndarray:
    """
    自动校准通达信 VAR1:=AMOUNT/(100*VOL)
    - 兼容成交量单位(股/手)与成交额单位(元/千元/万元)差异
    - 防止前复权OHLC与未复权AMOUNT/VOL混用导致CYS13失真：
      若校准后VWAP大量偏离当日[low, high]，自动回退到同复权尺度的典型价(H+L+2C)/4
    """
    typ = (high + low + 2.0 * close) / 4.0
    if amount is None:
        return typ

    valid = (vol > 0) & (amount > 0) & (close > 0)
    if np.sum(valid) < 20:
        return typ

    raw = np.where(valid, amount / np.where(valid, vol, 1.0), np.nan)
    ratios = raw[valid] / close[valid]
    med_ratio = float(np.nanmedian(ratios))
    if not np.isfinite(med_ratio) or med_ratio <= 0:
        return typ

    # 匹配最接近的10的整数次幂(如 1, 100, 0.01, 1000 等)
    scale = 10.0 ** round(np.log10(med_ratio))
    vwap = np.where(valid, raw / scale, typ)

    # 复权一致性检验：真实日内均价必然落在 [low, high] 附近
    in_range = (vwap >= low * 0.97) & (vwap <= high * 1.03)
    if float(np.mean(in_range[valid])) < 0.85:
        return typ
    return vwap


# ========================== 指标计算引擎（原版 + 纠偏版） ==========================
def compute_indicators(df: pd.DataFrame) -> Dict[str, np.ndarray]:
    close = df["close"].to_numpy(dtype=np.float64)
    high = df["high"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    opn = df["open"].to_numpy(dtype=np.float64)
    vol = df["vol"].to_numpy(dtype=np.float64) if "vol" in df.columns else np.zeros_like(close)
    amount = df["amount"].to_numpy(dtype=np.float64) if "amount" in df.columns else None

    # ---- 1. 第一梯队：超跌临界 (CYS13) ----
    var1 = calc_calibrated_vwap(high, low, close, vol, amount)
    var2 = tdx_ma(var1, 13)
    cys13 = np.where((~np.isnan(var2)) & (var2 > 1e-12), 100.0 * (close - var2) / var2, np.nan)
    chaodie = (~np.isnan(cys13)) & (cys13 < -8.0) & (cys13 > -16.0)
    chaodie_10d = tdx_hhv(chaodie.astype(np.float64), 10) >= 1.0

    # ---- 2. 第一梯队：吸筹反转 KDJ ----
    llv18 = tdx_llv(low, 18)
    hhv18 = tdx_hhv(high, 18)
    denom18 = hhv18 - llv18
    rsv = np.where(denom18 > 1e-12, (close - llv18) / denom18 * 100.0, 50.0)
    k = tdx_ema(rsv, 3)
    d = tdx_ema(k, 3)
    j = 3.0 * k - 2.0 * d

    j_down = (j < tdx_ref(j, 1)).astype(np.float64)
    cnt_j_down5 = pd.Series(j_down).rolling(5, min_periods=5).sum().to_numpy()
    kdj1 = (tdx_ref(cnt_j_down5, 1) >= 3.0) & (tdx_ref(j, 1) < 20.0)
    kdj2 = j > tdx_ref(j, 1)
    fanzhuan = tdx_filter(kdj1 & kdj2, 3) & (k >= d)

    # 原版综合转（纯技术版，剥离无公告日财务字段）
    zonghe_zhuan = chaodie_10d & fanzhuan

    # ---- 3. 原版卖出：绿箭 & RSI顶 ----
    rsi3 = tdx_rsi(close, 3)
    rsi6 = tdx_rsi(close, 6)
    rsi7 = tdx_rsi(close, 7)

    sell1 = tdx_filter(tdx_cross(79.0, rsi7), 4)
    sell2 = tdx_cross(84.0, rsi6)
    sell3 = tdx_cross(90.0, rsi3)
    green_arrow = sell1 | sell2 | sell3
    rsi_top = tdx_cross(88.0, rsi3)

    # ---- 4. 第四梯队：动力线 趋势B / G（原版 2/2 与 去噪平滑 3/3） ----
    llv10 = tdx_llv(low, 10)
    hhv15 = tdx_hhv(high, 15)
    denom15 = hhv15 - llv10
    raw_pwr = np.where(denom15 > 1e-12, (close - llv10) / denom15 * 4.0, 0.0)
    pwr_line = tdx_ema(raw_pwr, 4) * 20.0  # 理论区间 0 ~ 80

    # 原版 2/2 节奏
    b2 = tdx_ma(pwr_line, 2)
    g2 = tdx_ma(b2, 2)
    dimai_2 = tdx_cross(b2, g2)
    gaomai_2 = tdx_cross(g2, b2)

    # 纠偏去噪 3/3 节奏（砍掉2日微抖假死叉）
    b3 = tdx_ma(pwr_line, 3)
    g3 = tdx_ma(b3, 3)
    dimai_3 = tdx_cross(b3, g3)
    gaomai_3 = tdx_cross(g3, b3)

    # ---- 5. 纠偏买点组合（全市场通用、零外部参数） ----
    # 纠偏B买点：10日内出现过超跌临界(锁位置) + 原版2/2低位低买(及时点火)
    buy_fix_b = chaodie_10d & dimai_2 & (b2 < 35.0)
    # 纠偏C买点：10日内出现过超跌临界(锁位置) + 平滑3/3低位低买(去毛刺点火)
    buy_fix_c = chaodie_10d & dimai_3 & (b3 < 35.0)

    # 辅助防一字板判断（严格A股撮合）
    prev_c = tdx_ref(close, 1)
    one_word_up = (
        (~np.isnan(prev_c))
        & (np.abs(opn - high) < 1e-6)
        & (np.abs(opn - low) < 1e-6)
        & (opn >= prev_c * 1.095)
    )
    one_word_dn = (
        (~np.isnan(prev_c))
        & (np.abs(opn - high) < 1e-6)
        & (np.abs(opn - low) < 1e-6)
        & (close <= prev_c * 0.905)
    )

    return {
        "open": opn,
        "high": high,
        "low": low,
        "close": close,
        "cys13": cys13,
        "chaodie": chaodie,
        "zonghe_zhuan": zonghe_zhuan,
        "green_arrow": green_arrow,
        "rsi_top": rsi_top,
        "b2": b2,
        "dimai_2": dimai_2,
        "gaomai_2": gaomai_2,
        "b3": b3,
        "dimai_3": dimai_3,
        "gaomai_3": gaomai_3,
        "buy_fix_b": buy_fix_b,
        "buy_fix_c": buy_fix_c,
        "one_word_up": one_word_up,
        "one_word_dn": one_word_dn,
    }


# ========================== 策略注册表（基准 vs 纠偏） ==========================
STRATEGIES = [
    # --- 原版基准组（直接对照你的原始报告） ---
    ("0_基准_原版·综合转 → 卖:绿箭", "base_zonghe"),
    ("0_基准_原版·超跌临界 → 卖:绿箭", "base_chaodie"),
    ("0_基准_原版·低买 → 卖:高卖", "base_dimai"),
    # --- 纠偏提纯组（纯第一+第四梯队重组，全股票通用） ---
    ("1_纠偏A_原综合转 → 卖:分层高卖(2/2)/绿箭", "fix_a"),
    ("2_纠偏B_超跌锁位+低位低买(2/2) → 卖:分层高卖(2/2)/绿箭", "fix_b"),
    ("3_纠偏C_超跌锁位+低位低买(3/3去噪) → 卖:分层高卖(3/3)/绿箭", "fix_c"),
    ("4_纠偏D_纠偏C + 通用结构防守(破3日低止损/15日无盈利换仓)", "fix_d"),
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
    """
    严格逐段回测（不重叠）：
    - T日收盘出买点 -> T+1日开盘买
    - 持仓后从 T+2日(buy_idx + 1) 起检查卖点 -> 触发当日收盘卖
    """
    opn = ind["open"]
    high = ind["high"]
    low = ind["low"]
    close = ind["close"]
    green = ind["green_arrow"]
    one_up = ind["one_word_up"]
    one_dn = ind["one_word_dn"]

    if mode == "base_zonghe":
        buy_sig = ind["zonghe_zhuan"]
    elif mode == "base_chaodie":
        buy_sig = ind["chaodie"]
    elif mode == "base_dimai":
        buy_sig = ind["dimai_2"]
    elif mode == "fix_a":
        buy_sig = ind["zonghe_zhuan"]
    elif mode == "fix_b":
        buy_sig = ind["buy_fix_b"]
    elif mode in ("fix_c", "fix_d"):
        buy_sig = ind["buy_fix_c"]
    else:
        raise ValueError(f"Unknown mode: {mode}")

    b2, gsell2 = ind["b2"], ind["gaomai_2"]
    b3, gsell3 = ind["b3"], ind["gaomai_3"]

    n = len(dates)
    # 锁定有效测试窗口索引（前留至少60根K线给指标预热）
    start_idx = int(np.searchsorted(dates, start_ts, side="left"))
    start_idx = max(start_idx, 60)
    end_idx = int(np.searchsorted(dates, end_ts, side="right")) - 1
    if end_idx <= start_idx + 1 or end_idx >= n:
        end_idx = min(end_idx, n - 1)
    if end_idx <= start_idx + 1:
        return [], []

    # stats tuple: (year, net_ret, hold_days, max_gain, max_dd, is_closed)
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

        # 严格A股：次日一字涨停无法买入，跳过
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
        peak_b = b3[buy_idx] if mode in ("fix_c", "fix_d") else b2[buy_idx]
        if np.isnan(peak_b):
            peak_b = 0.0

        sell_idx = end_idx
        status = "持仓中"

        # 严格T+1：最早只能从 buy_idx + 1 (即信号日T+2) 卖出
        for j in range(buy_idx + 1, end_idx + 1):
            if high[j] > max_high:
                max_high = high[j]
            if low[j] < min_low:
                min_low = low[j]

            cur_b = b3[j] if mode in ("fix_c", "fix_d") else b2[j]
            if np.isfinite(cur_b) and cur_b > peak_b:
                peak_b = cur_b

            # 判定是否触发卖点
            should_sell = False
            if mode in ("base_zonghe", "base_chaodie"):
                should_sell = bool(green[j])
            elif mode == "base_dimai":
                should_sell = bool(gsell2[j])
            elif mode in ("fix_a", "fix_b"):
                # 分层高卖(2/2)：
                # 1) 强势区(B>=50 或 持仓中B曾冲过55)出高卖 -> 及时锁盈，不再吐回76%利润
                # 2) 底部未起动区出高卖 + 收盘跌破信号日低点 -> 抄底失败及时止损
                # 3) 绿箭兜底
                take_profit = bool(gsell2[j]) and ((b2[j] >= 50.0) or (peak_b >= 55.0))
                fail_cut = bool(gsell2[j]) and (b2[j] < 50.0) and (close[j] < sig_low)
                should_sell = take_profit or fail_cut or bool(green[j])
            elif mode == "fix_c":
                # 分层高卖(3/3去噪)
                take_profit = bool(gsell3[j]) and ((b3[j] >= 50.0) or (peak_b >= 55.0))
                fail_cut = bool(gsell3[j]) and (b3[j] < 50.0) and (close[j] < sig_low)
                should_sell = take_profit or fail_cut or bool(green[j])
            elif mode == "fix_d":
                # 纠偏C + 通用结构防守（破信号前3日最低点硬止损 / 满15日仍未盈利主动换仓）
                hold_d = j - buy_idx
                take_profit = bool(gsell3[j]) and ((b3[j] >= 48.0) or (peak_b >= 55.0))
                fail_cut = bool(gsell3[j]) and (b3[j] < 48.0) and (close[j] < sig_low)
                struct_stop = close[j] < prev3_low
                time_stop = (hold_d >= 15) and (close[j] <= buy_price * 1.01)
                should_sell = take_profit or fail_cut or struct_stop or time_stop or bool(green[j])

            if should_sell:
                # 严格A股：一字跌停当天卖不出，顺延到下一个可成交交易日
                if strict_ashare and one_dn[j]:
                    continue
                sell_idx = j
                status = "出卖点"
                break

        sell_price = close[sell_idx]
        hold_days = sell_idx - buy_idx
        net_ret = (sell_price / buy_price) - 1.0 - fee
        max_gain = (max_high / buy_price) - 1.0
        max_dd = (min_low / buy_price) - 1.0
        buy_year = int(str(dates[buy_idx])[:4])

        segments.append((buy_year, float(net_ret), int(hold_days), float(max_gain), float(max_dd), status == "出卖点"))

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
                    "status": status,
                    "net_ret": float(net_ret),
                    "max_gain": float(max_gain),
                }
            )

        # 独立不重叠段：从卖出日下一天继续扫描新信号
        i = sell_idx + 1

    return segments, detail_trades


# ========================== 数据读取与清洗 ==========================
def extract_stock_code(filename: str) -> Optional[str]:
    m = re.search(r"(\d{6})", filename)
    return m.group(1) if m else None


def is_main_board(code: str) -> bool:
    """纯沪深主板：600/601/603/605/000/001/002/003"""
    return code.startswith(("600", "601", "603", "605", "000", "001", "002", "003"))


def load_kline_file(filepath: Path) -> Optional[pd.DataFrame]:
    try:
        if filepath.suffix.lower() == ".parquet":
            df = pd.read_parquet(filepath)
        else:
            df = pd.read_csv(filepath)
    except Exception:
        return None

    if df is None or len(df) < 80:
        return None

    # 统一列名映射（兼容 AkShare / Tushare / BaoStock / 通达信导出 / 自建CSV）
    col_map = {}
    for c in df.columns:
        cl = str(c).strip().lower()
        if cl in ("date", "trade_date", "datetime", "日期", "交易日期", "time"):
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
    req = {"date", "open", "high", "low", "close"}
    if not req.issubset(df.columns):
        return None

    # 如果表里有名称列且为ST/退市（兼容原报告排ST/退市口径）
    if "name" in df.columns:
        last_name = str(df["name"].dropna().iloc[-1]) if df["name"].notna().any() else ""
        if "ST" in last_name.upper() or "退" in last_name:
            return None

    df = df[["date", "open", "high", "low", "close"] + [c for c in ("vol", "amount") if c in df.columns]].copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ("open", "high", "low", "close", "vol", "amount"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["date", "open", "high", "low", "close"])
    df = df[df["close"] > 0].sort_values("date").drop_duplicates("date")
    if len(df) < 80:
        return None
    return df


def process_one_file(args_tuple) -> Optional[Tuple[str, Dict[str, List[Tuple]], Dict[str, List[Dict]]]]:
    filepath, code, start_ts, end_ts, fee, strict_ashare, sample_ts = args_tuple
    df = load_kline_file(filepath)
    if df is None:
        return None

    dates = df["date"].to_numpy(dtype="datetime64[D]")
    ind = compute_indicators(df)

    need_detail = code in SAMPLE_STOCKS
    rec_from = sample_ts if need_detail else None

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
        if need_detail and trades:
            trade_map[label] = trades

    return code, seg_map, trade_map


# ========================== 统计汇总与 Markdown 报告 ==========================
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


def build_report(
    stock_count: int,
    start_date: str,
    end_date: str,
    fee: float,
    strict_ashare: bool,
    all_market: bool,
    all_segs: Dict[str, List[Tuple]],
    sample_trades: Dict[str, Dict[str, List[Dict]]],
) -> str:
    lines: List[str] = []
    scope_txt = "全A股" if all_market else "纯沪深主板"
    ashare_txt = "开启（过滤一字涨停买不进/跌停顺延）" if strict_ashare else "关闭"

    lines.append("# 📊 6年实测对比报告：原版基准 vs 买卖点纠偏提纯版")
    lines.append("")
    lines.append(
        f"- **测试区间**：`{start_date}` ~ `{end_date}` ｜ **{scope_txt}**：**{stock_count}** 只"
    )
    lines.append(
        f"- **撮合口径**：`T`日收盘信号 → `T+1`开盘买 → 最早`T+2`收盘卖（严格T+1）｜双边费用 `{fee*100:.2f}%`｜A股涨跌停约束：{ashare_txt}"
    )
    lines.append(
        "- **纠偏逻辑**：零未来函数、全股票通用；用第一梯队 `CYS13超跌` 锁低位，用第四梯队 `动力线B/G` 重构精准买点与分层止盈/止损卖点"
    )
    lines.append("")

    # 一、总体成绩单（按日均收益排序，直看挣钱效率）
    lines.append("## 一、全样本逐段成绩单（原版基准 vs 纠偏提纯，按日均效率排序）")
    lines.append("")
    lines.append(
        "| 策略组合 | 独立段数 | 胜率 | 单段均益 | 中位收益 | PF | 均持天 | **日均收益** | 赚≥10% | 段内最高 | **浮盈留存率** | 最大浮亏 |"
    )
    lines.append(
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )

    rows = []
    for label, _ in STRATEGIES:
        st = summarize_segments(all_segs[label])
        rows.append((label, st))
    rows.sort(key=lambda x: x[1]["daily_ret"], reverse=True)

    for label, st in rows:
        lines.append(
            f"| {label} | {st['count']} | **{st['win_rate']*100:.1f}%** | **{st['avg_ret']*100:+.2f}%** | "
            f"{st['med_ret']*100:+.2f}% | **{st['pf']:.2f}** | {st['avg_hold']:.1f}天 | "
            f"**{st['daily_ret']*100:+.3f}%** | {st['ge10']*100:.1f}% | {st['avg_max_gain']*100:+.1f}% | "
            f"**{st['retention']*100:.1f}%** | {st['avg_max_dd']*100:.1f}% |"
        )

    # 二、分年度牛熊稳定性验证（重点看2022/2023熊市不崩）
    lines.append("")
    lines.append("## 二、2020 ~ 2026 分年度单段均益 / PF 拆解（检验牛熊全周期适用性）")
    lines.append("")
    years = sorted({s[0] for segs in all_segs.values() for s in segs})
    if years:
        header = "| 策略组合 | " + " | ".join(str(y) for y in years) + " |"
        sep = "| :--- | " + " | ".join("---:" for _ in years) + " |"
        lines.append(header)
        lines.append(sep)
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

    # 三、4只样本股逐笔对比（同原报告口径）
    lines.append("")
    lines.append(f"## 三、4 只对照股 · {DEFAULT_SAMPLE_START} 至今逐笔买卖点对比")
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
            lines.append("> 未在数据目录中找到该股或该区间无信号。")
            continue

        flat_trades.sort(key=lambda x: (x["sig_date"], x["strategy"]))
        lines.append("| 策略组合 | 信号日 | 买入日 | 买入价 | 卖出日 | 卖出价 | 持仓天 | 状态 | **净收益** | 段内最高 |")
        lines.append("| :--- | :---: | :---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |")
        for t in flat_trades:
            lines.append(
                f"| {t['strategy']} | {t['sig_date']} | {t['buy_date']} | {t['buy_price']:.2f} | "
                f"{t['sell_date']} | {t['sell_price']:.2f} | {t['hold_days']}天 | {t['status']} | "
                f"**{t['net_ret']*100:+.1f}%** | {t['max_gain']*100:+.1f}% |"
            )

    return "\n".join(lines) + "\n"


def discover_data_dir(user_dir: Optional[str]) -> Path:
    if user_dir:
        p = Path(user_dir)
        if p.exists() and p.is_dir():
            return p
        raise FileNotFoundError(f"指定数据目录不存在: {user_dir}")
    for cand in AUTO_DATA_DIRS:
        p = Path(cand)
        if p.exists() and p.is_dir():
            files = list(p.glob("*.csv")) + list(p.glob("*.parquet"))
            if files:
                return p
    raise FileNotFoundError(
        "未自动找到日线数据目录，请通过 --data-dir 指定包含个股 CSV/Parquet 文件的目录。"
    )


def main():
    parser = argparse.ArgumentParser(description="6年全市场原指标 vs 纠偏买卖点回测引擎")
    parser.add_argument("--data-dir", type=str, default=None, help="个股日线CSV/Parquet所在目录")
    parser.add_argument("--start", type=str, default=DEFAULT_START_DATE, help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=str, default=DEFAULT_END_DATE, help="结束日期 YYYY-MM-DD")
    parser.add_argument("--fee", type=float, default=DEFAULT_FEE, help="双边总交易费用，默认0.002")
    parser.add_argument("--all-market", action="store_true", help="默认纯沪深主板，加上此项则测全A股")
    parser.add_argument("--no-limit-check", action="store_true", help="关闭一字涨跌停限制（仅做纯理论对照）")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1), help="并发进程数")
    parser.add_argument("--output", type=str, default=DEFAULT_OUTPUT_MD, help="输出Markdown报告路径")
    args = parser.parse_args()

    t0 = time.time()
    data_dir = discover_data_dir(args.data_dir)
    files = sorted(list(data_dir.glob("*.csv")) + list(data_dir.glob("*.parquet")))

    start_ts = np.datetime64(args.start, "D")
    end_ts = np.datetime64(args.end, "D")
    sample_ts = np.datetime64(DEFAULT_SAMPLE_START, "D")
    strict_ashare = not args.no_limit_check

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

    if not tasks:
        print(f"[错误] 目录 {data_dir} 中未匹配到符合条件的股票文件。", file=sys.stderr)
        sys.exit(1)

    print(f"已扫描 {len(tasks)} 只股票（目录: {data_dir}），开始 6 年全量对比回测（workers={args.workers}）...")

    all_segs: Dict[str, List[Tuple]] = {label: [] for label, _ in STRATEGIES}
    sample_trades: Dict[str, Dict[str, List[Dict]]] = {}
    valid_stocks = 0

    if args.workers <= 1:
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
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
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

    report_md = build_report(
        stock_count=valid_stocks,
        start_date=args.start,
        end_date=args.end,
        fee=args.fee,
        strict_ashare=strict_ashare,
        all_market=args.all_market,
        all_segs=all_segs,
        sample_trades=sample_trades,
    )

    out_path = Path(args.output)
    out_path.write_text(report_md, encoding="utf-8")

    elapsed = time.time() - t0
    print(f"回测完成！有效股票 {valid_stocks} 只，耗时 {elapsed:.1f}s，报告已写入：{out_path}")
    print("\n" + "\n".join(report_md.splitlines()[:25]))


if __name__ == "__main__":
    main()