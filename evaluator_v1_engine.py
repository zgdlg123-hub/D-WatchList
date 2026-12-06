#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
天平 V1.0 (EquityEvaluator V1.0) · 极速防卡死版
- 强制 socket.setdefaulttimeout(10) + spawn 进程隔离 + 20只微批实时进度日志
- 7分钟软熔断 + 共享断点续传缓存池 (mainboard_pool_{years}y.parquet)，永不白跑
- 位置中立六维正交评分 + 6年盲测验真 + 分维度独立IC + 三通道一键复制 AI 复盘包
"""

import argparse
import concurrent.futures
import datetime as dt
import html
import multiprocessing as mp
import os
import socket
import time
import warnings
from typing import Dict, List, Optional, Tuple

import baostock as bs
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

# 全局默认 Socket 超时（彻底消灭 BaoStock 静默死等）
SOCKET_TIMEOUT_SEC = 10.0
socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)

MAINBOARD_SH_PREFIXES = ("sh.600", "sh.601", "sh.603", "sh.605")
MAINBOARD_SZ_PREFIXES = ("sz.000", "sz.001", "sz.002", "sz.003")
FRICTION_ROUNDTRIP = 0.0025
EVAL_STEP_DAYS = 20
HORIZONS = (10, 20, 40, 60)

# 每个 spawn 子进程内部常驻的 BaoStock 登录状态
_WORKER_BS_LOGGED_IN = False


def log(msg: str) -> None:
    print(msg, flush=True)


def is_mainboard_code(code: str) -> bool:
    return code.startswith(MAINBOARD_SH_PREFIXES) or code.startswith(MAINBOARD_SZ_PREFIXES)


def normalize_stock_code(raw: str) -> str:
    s = raw.strip().lower()
    if s.startswith(("sh.", "sz.")):
        return s
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) != 6:
        raise ValueError(f"无法识别的股票代码: {raw}")
    if digits.startswith(("600", "601", "603", "605")):
        return f"sh.{digits}"
    if digits.startswith(("000", "001", "002", "003")):
        return f"sz.{digits}"
    raise ValueError(f"代码 {digits} 不属于沪深主板（已按硬红线屏蔽科创/创业/北交所）")


def _bs_safe_relogin() -> bool:
    global _WORKER_BS_LOGGED_IN
    socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)
    try:
        bs.logout()
    except Exception:
        pass
    try:
        lg = bs.login()
        _WORKER_BS_LOGGED_IN = (lg.error_code == "0")
        return _WORKER_BS_LOGGED_IN
    except Exception:
        _WORKER_BS_LOGGED_IN = False
        return False


def get_latest_trade_date(today: Optional[dt.date] = None) -> str:
    if today is None:
        today = dt.date.today()
    start = (today - dt.timedelta(days=25)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")
    rs = bs.query_trade_dates(start_date=start, end_date=end)
    trade_days = []
    while rs.error_code == "0" and rs.next():
        row = rs.get_row_data()
        if len(row) >= 2 and row[1] == "1":
            trade_days.append(row[0])
    return trade_days[-1] if trade_days else end


def fetch_mainboard_universe() -> pd.DataFrame:
    socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"BaoStock 登录失败: {lg.error_msg}")
    try:
        latest_day = get_latest_trade_date(dt.date.today())
        df = pd.DataFrame()
        for offset in range(10):
            check_day = (
                dt.datetime.strptime(latest_day, "%Y-%m-%d").date() - dt.timedelta(days=offset)
            ).strftime("%Y-%m-%d")
            rs = bs.query_all_stock(day=check_day)
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            if rows:
                df = pd.DataFrame(rows, columns=rs.fields)
                break
        if df.empty:
            raise RuntimeError("未能从 BaoStock 获取全市场股票列表")
        df = df[df["code"].apply(is_mainboard_code)].copy()
        df = df.drop_duplicates(subset=["code"]).sort_values("code").reset_index(drop=True)
        return df[["code", "code_name"]]
    finally:
        try:
            bs.logout()
        except Exception:
            pass


def fetch_benchmark(start_date: str, end_date: str) -> pd.DataFrame:
    socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)
    lg = bs.login()
    try:
        rs = bs.query_history_k_data_plus(
            "sh.000001",
            "date,close,pctChg",
            start_date=start_date,
            end_date=end_date,
            frequency="d",
            adjustflag="3",
        )
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        df = pd.DataFrame(rows, columns=rs.fields)
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        df["pctChg"] = pd.to_numeric(df["pctChg"], errors="coerce")
        df = df.dropna(subset=["close"]).sort_values("date").reset_index(drop=True)
        df["bm_ret_20"] = df["close"].pct_change(20)
        df["bm_ret_60"] = df["close"].pct_change(60)
        return df
    finally:
        try:
            bs.logout()
        except Exception:
            pass


def _fetch_batch_worker(args: Tuple[List[str], str, str, str, float]) -> Tuple[List[pd.DataFrame], int, int]:
    """
    微批抓取 worker（每批约 20 只，常驻连接 + 10 秒硬超时 + 超时自动重连 + 软截止时间）
    """
    global _WORKER_BS_LOGGED_IN
    codes, start_date, end_date, adjustflag, deadline_ts = args
    socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)

    if not _WORKER_BS_LOGGED_IN:
        if not _bs_safe_relogin():
            return [], 0, len(codes)

    fields = (
        "date,code,open,high,low,close,preclose,volume,amount,"
        "turn,tradestatus,pctChg,peTTM,pbMRQ,psTTM,pcfNcfTTM,isST"
    )
    out: List[pd.DataFrame] = []
    ok_cnt = 0
    fail_cnt = 0

    for code in codes:
        if time.time() >= deadline_ts:
            break
        df_one = None
        for attempt in range(2):
            try:
                rs = bs.query_history_k_data_plus(
                    code,
                    fields,
                    start_date=start_date,
                    end_date=end_date,
                    frequency="d",
                    adjustflag=adjustflag,
                )
                if rs.error_code == "0":
                    rows = []
                    while rs.next():
                        rows.append(rs.get_row_data())
                    if rows:
                        df_one = pd.DataFrame(rows, columns=rs.fields)
                    break
                else:
                    _bs_safe_relogin()
            except Exception:
                _bs_safe_relogin()
                time.sleep(0.2 * (attempt + 1))

        if df_one is not None and len(df_one) >= 60:
            out.append(df_one)
            ok_cnt += 1
        else:
            fail_cnt += 1

    return out, ok_cnt, fail_cnt


def clean_kline_df(df: pd.DataFrame) -> pd.DataFrame:
    num_cols = [
        "open", "high", "low", "close", "preclose", "volume", "amount",
        "turn", "tradestatus", "pctChg", "peTTM", "pbMRQ", "psTTM", "pcfNcfTTM", "isST"
    ]
    for col in num_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df["date"] = df["date"].astype(str)
    df["code"] = df["code"].astype(str)
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[df["close"] > 0].copy()
    return df


def fetch_latest_raw_prices(codes: List[str]) -> Dict[str, float]:
    if not codes:
        return {}
    socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)
    prices: Dict[str, float] = {}
    try:
        lg = bs.login()
        if lg.error_code != "0":
            return prices
        end_date = dt.date.today().strftime("%Y-%m-%d")
        start_date = (dt.date.today() - dt.timedelta(days=20)).strftime("%Y-%m-%d")
        for code in codes:
            try:
                rs = bs.query_history_k_data_plus(
                    code, "date,close", start_date=start_date, end_date=end_date,
                    frequency="d", adjustflag="3"
                )
                rows = []
                while rs.error_code == "0" and rs.next():
                    rows.append(rs.get_row_data())
                if rows:
                    prices[code] = float(rows[-1][1])
            except Exception:
                continue
    finally:
        try:
            bs.logout()
        except Exception:
            pass
    return prices


def load_or_fetch_market_data(
    cache_dir: str,
    scan_mode: str,
    sample_size: int,
    years: int,
    workers: int,
    max_fetch_sec: int,
    single_code: Optional[str] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, str], str]:
    """
    共享断点续传缓存池：fast_sample / full_mainboard / single_stock 共用同一个 Parquet 池，
    缺失的股票才去拉，到软时间上限立刻落盘保存，绝不白跑。
    """
    os.makedirs(cache_dir, exist_ok=True)
    end_date = dt.date.today().strftime("%Y-%m-%d")
    start_date = (dt.date.today() - dt.timedelta(days=int(years * 365.25))).strftime("%Y-%m-%d")

    universe_path = os.path.join(cache_dir, "mainboard_universe.parquet")
    bm_path = os.path.join(cache_dir, "benchmark_sh000001.parquet")
    pool_path = os.path.join(cache_dir, f"mainboard_pool_{years}y.parquet")

    if os.path.exists(universe_path):
        uni_df = pd.read_parquet(universe_path)
        log(f"[Cache] 复用主板名单 ({len(uni_df)} 只)")
    else:
        log("[Fetch] 拉取沪深主板股票名单...")
        uni_df = fetch_mainboard_universe()
        uni_df.to_parquet(universe_path, index=False)
        log(f"[Fetch] 获取沪深主板名单完成: {len(uni_df)} 只")
    name_map = dict(zip(uni_df["code"], uni_df["code_name"]))

    if os.path.exists(bm_path):
        bm_df = pd.read_parquet(bm_path)
    else:
        log("[Fetch] 拉取上证指数基准...")
        bm_df = fetch_benchmark(start_date, end_date)
        bm_df.to_parquet(bm_path, index=False)

    # 读取已有共享缓存池
    pool_df = pd.read_parquet(pool_path) if os.path.exists(pool_path) else pd.DataFrame()
    cached_codes = set(pool_df["code"].unique()) if not pool_df.empty else set()
    log(f"[Cache] 当前缓存池已有 {len(cached_codes)} 只主板股票")

    all_codes = uni_df["code"].tolist()
    if scan_mode == "single_stock" and single_code:
        norm_code = normalize_stock_code(single_code)
        target_codes = [norm_code]
    elif scan_mode == "fast_sample":
        if len(all_codes) > sample_size:
            idx = np.linspace(0, len(all_codes) - 1, sample_size, dtype=int)
            target_codes = [all_codes[i] for i in idx]
        else:
            target_codes = all_codes
    else:
        target_codes = all_codes

    missing_codes = [c for c in target_codes if c not in cached_codes]
    fetch_note = "100%命中缓存"

    if missing_codes:
        t0 = time.time()
        deadline_ts = t0 + max_fetch_sec
        batch_size = 20
        batches = [missing_codes[i:i + batch_size] for i in range(0, len(missing_codes), batch_size)]
        n_workers = max(1, min(workers, len(batches)))
        log(
            f"[Fetch] 需补抓 {len(missing_codes)} 只股票 (共 {len(batches)} 批, 并发={n_workers}, "
            f"单连接超时={int(SOCKET_TIMEOUT_SEC)}s, 软熔断={max_fetch_sec}s)..."
        )

        new_frames: List[pd.DataFrame] = []
        done_batches = 0
        ok_total = 0
        fail_total = 0
        hit_deadline = False

        ctx = mp.get_context("spawn")
        ex = concurrent.futures.ProcessPoolExecutor(max_workers=n_workers, mp_context=ctx)
        try:
            future_map = {
                ex.submit(_fetch_batch_worker, (b, start_date, end_date, "1", deadline_ts)): b
                for b in batches
            }
            for fut in concurrent.futures.as_completed(future_map):
                done_batches += 1
                try:
                    part_frames, ok_c, fail_c = fut.result(timeout=60)
                    new_frames.extend(part_frames)
                    ok_total += ok_c
                    fail_total += fail_c
                except Exception as exc:
                    fail_total += len(future_map[fut])
                    log(f"[Fetch Warn] 某批次异常跳过: {exc}")

                elapsed = time.time() - t0
                if done_batches % 2 == 0 or done_batches == len(batches):
                    pct = done_batches / len(batches) * 100.0
                    speed = max(ok_total + fail_total, 1) / max(elapsed, 0.1)
                    rem_stocks = max(len(missing_codes) - (ok_total + fail_total), 0)
                    eta = rem_stocks / max(speed, 0.1)
                    log(
                        f"[Fetch 进度] {done_batches}/{len(batches)} 批 ({pct:.0f}%) | "
                        f"成功={ok_total} 跳过={fail_total} | 耗时={elapsed:.0f}s | 预计剩余={eta:.0f}s"
                    )

                if time.time() >= deadline_ts:
                    hit_deadline = True
                    log(f"[Fetch 软熔断] 达到 {max_fetch_sec}s 安全上限，立即落盘当前已拉取数据并进入评估...")
                    for f_rem in future_map:
                        f_rem.cancel()
                    break
        finally:
            ex.shutdown(wait=False, cancel_futures=True)

        if new_frames:
            added_df = clean_kline_df(pd.concat(new_frames, ignore_index=True))
            if not pool_df.empty:
                pool_df = pd.concat([pool_df, added_df], ignore_index=True)
                pool_df = pool_df.drop_duplicates(subset=["code", "date"], keep="last")
            else:
                pool_df = added_df
            pool_df.to_parquet(pool_path, index=False)
            log(f"[Cache Saved] 缓存池已更新至 {pool_df['code'].nunique()} 只主板股，写入耗时 {time.time()-t0:.1f}s")

        if hit_deadline:
            fetch_note = f"触达{max_fetch_sec}s软熔断(已缓存{pool_df['code'].nunique()}只，再跑1次自动续传补齐)"
        else:
            fetch_note = f"补抓完成(新增{ok_total}只，跳过{fail_total}只，耗时{time.time()-t0:.0f}s)"

    if pool_df.empty:
        raise RuntimeError("未能获取到任何有效行情数据，请检查 BaoStock 网络状态")

    if scan_mode == "single_stock" and single_code:
        return pool_df, bm_df, name_map, fetch_note

    target_set = set(target_codes)
    work_df = pool_df[pool_df["code"].isin(target_set)].copy()
    if work_df.empty:
        work_df = pool_df.copy()
    return work_df, bm_df, name_map, fetch_note


# ============================================================
# 极速单股特征 + 筹码衰减 + 六维打分（严格无未来函数）
# ============================================================
def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _lin_score(val: float, low_v: float, high_v: float, max_pts: float) -> float:
    if np.isnan(val) or high_v == low_v:
        return max_pts * 0.5
    return _clamp((val - low_v) / (high_v - low_v), 0.0, 1.0) * max_pts


def evaluate_single_stock_history(
    args: Tuple[str, pd.DataFrame, Dict[str, Tuple[float, float]], List[str]]
) -> List[Dict]:
    code, df, bm_map, eval_dates_set_list = args
    eval_dates_set = set(eval_dates_set_list)

    df = df.sort_values("date").reset_index(drop=True)
    n = len(df)
    if n < 130:
        return []

    dates = df["date"].values
    opens = df["open"].values.astype(np.float64)
    highs = df["high"].values.astype(np.float64)
    lows = df["low"].values.astype(np.float64)
    closes = df["close"].values.astype(np.float64)
    precloses = df["preclose"].values.astype(np.float64)
    amounts = df["amount"].fillna(0.0).values.astype(np.float64)
    turns = df["turn"].fillna(0.0).values.astype(np.float64)
    tradestatus = df["tradestatus"].fillna(1).values.astype(np.int32)
    pct_chg = df["pctChg"].fillna(0.0).values.astype(np.float64)
    pe = df["peTTM"].values.astype(np.float64)
    pb = df["pbMRQ"].values.astype(np.float64)
    ps = df["psTTM"].values.astype(np.float64)
    pcf = df["pcfNcfTTM"].values.astype(np.float64)
    is_st = df["isST"].fillna(0).values.astype(np.int32)

    s_close = pd.Series(closes)
    ma5 = s_close.rolling(5).mean().values
    ma10 = s_close.rolling(10).mean().values
    ma20 = s_close.rolling(20).mean().values
    ma60 = s_close.rolling(60).mean().values
    ma120 = s_close.rolling(120).mean().values

    amt_ma20 = pd.Series(amounts).rolling(20).mean().values
    turn_ma20 = pd.Series(turns).rolling(20).mean().values
    turn_ma5 = pd.Series(turns).rolling(5).mean().values

    ret_20 = s_close.pct_change(20).values
    ret_60 = s_close.pct_change(60).values
    ret_120 = s_close.pct_change(120).values

    high_40_prev = pd.Series(highs).shift(1).rolling(40).max().values
    low_40_prev = pd.Series(lows).shift(1).rolling(40).min().values
    high_120 = pd.Series(highs).rolling(120).max().values
    low_250 = pd.Series(lows).rolling(250, min_periods=120).min().values
    high_250 = pd.Series(highs).rolling(250, min_periods=120).max().values

    # 量化长上影收割日
    body_top = np.maximum(opens, closes)
    safe_pre = np.where(precloses > 0, precloses, closes)
    upper_shadow_pct = (highs - body_top) / safe_pre
    quant_spike = (
        (upper_shadow_pct > 0.025)
        & (turns > np.nan_to_num(turn_ma20, nan=999.0) * 1.3)
        & (closes < highs * 0.975)
    ).astype(np.float64)
    quant_spike_40 = pd.Series(quant_spike).rolling(40).sum().values
    crash_20 = pd.Series((pct_chg <= -8.5).astype(np.float64)).rolling(20).sum().values

    up_mask = (pct_chg > 0.2).astype(np.float64)
    dn_mask = (pct_chg < -0.2).astype(np.float64)
    up_avg_amt = pd.Series(amounts * up_mask).rolling(20).sum().values / np.maximum(
        pd.Series(up_mask).rolling(20).sum().values, 1.0
    )
    dn_avg_amt = pd.Series(amounts * dn_mask).rolling(20).sum().values / np.maximum(
        pd.Series(dn_mask).rolling(20).sum().values, 1.0
    )
    up_dn_vol_ratio = up_avg_amt / np.maximum(dn_avg_amt, 1.0)

    up_gain_20 = pd.Series(np.maximum(pct_chg, 0.0)).rolling(20).sum().values
    up_turn_20 = pd.Series(turns * (pct_chg > 0).astype(np.float64)).rolling(20).sum().values
    push_efficiency = up_gain_20 / np.maximum(up_turn_20, 0.5)

    # PIT 财务恒等式（去掉慢速全量 rolling.rank，改为仅在评估截面日瞬算）
    valid_pe = np.where((pe > 0) & (pe < 500), pe, np.nan)
    valid_pb = np.where((pb > 0) & (pb < 50), pb, np.nan)
    valid_ps = np.where((ps > 0) & (ps < 100), ps, np.nan)
    roe_ttm = (valid_pb / valid_pe) * 100.0
    net_margin_ttm = (valid_ps / valid_pe) * 100.0

    s_roe = pd.Series(roe_ttm)
    s_nm = pd.Series(net_margin_ttm)
    roe_delta_60 = (s_roe - s_roe.shift(60)).values
    roe_delta_120 = (s_roe - s_roe.shift(120)).values
    nm_delta_60 = (s_nm - s_nm.shift(60)).values

    # 80 档对数网格筹码模型（预分配 grid_idx 消除内存分配抖动）
    n_bins = 80
    p_min = max(float(np.nanmin(lows)) * 0.95, 1e-4)
    p_max = float(np.nanmax(highs)) * 1.05
    if p_max <= p_min * 1.01:
        p_max = p_min * 1.5
    bins = np.geomspace(p_min, p_max, n_bins)
    grid_idx = np.arange(n_bins, dtype=np.float64)
    idx_l = np.clip(np.searchsorted(bins, lows), 0, n_bins - 1)
    idx_h = np.clip(np.searchsorted(bins, highs), 0, n_bins - 1)
    idx_m = np.clip(np.searchsorted(bins, (highs + lows + 2.0 * closes) * 0.25), 0, n_bins - 1)

    chips = np.zeros(n_bins, dtype=np.float64)
    latest_idx = n - 1
    results: List[Dict] = []

    for i in range(n):
        if tradestatus[i] == 1:
            t_rate = turns[i] * 0.01
            if np.isnan(t_rate) or t_rate <= 0.0:
                t_rate = 0.005
            elif t_rate > 0.92:
                t_rate = 0.92
            chips *= (1.0 - t_rate)
            lo_b = idx_l[i]
            hi_b = idx_h[i]
            if lo_b >= hi_b:
                chips[lo_b] += t_rate
            else:
                inv_span = 1.0 / (hi_b - lo_b + 1)
                w = 1.0 - np.abs(grid_idx[lo_b:hi_b + 1] - idx_m[i]) * inv_span
                np.maximum(w, 0.15, out=w)
                chips[lo_b:hi_b + 1] += w * (t_rate / w.sum())

        if i < 125:
            continue
        d_str = dates[i]
        is_latest = (i == latest_idx)
        if (d_str not in eval_dates_set) and (not is_latest):
            continue
        if tradestatus[i] != 1 and not is_latest:
            continue

        c_sum = chips.sum()
        if c_sum <= 1e-12:
            continue
        c_dist = chips / c_sum
        px = closes[i]

        # 维度 1：筹码结构与上方阻力真空度 (22)
        overhead_ratio = float(c_dist[(bins > px * 1.03) & (bins <= px * 1.30)].sum())
        support_ratio = float(c_dist[(bins >= px * 0.85) & (bins <= px * 1.03)].sum())
        winner_ratio = float(c_dist[bins <= px].sum())
        cdf = np.cumsum(c_dist)
        p10 = float(bins[min(int(np.searchsorted(cdf, 0.10)), n_bins - 1)])
        p90 = float(bins[min(int(np.searchsorted(cdf, 0.90)), n_bins - 1)])
        chip_conc = (p90 - p10) / (p90 + p10 + 1e-9)

        below_mask = bins <= px * 1.01
        if np.any(below_mask) and c_dist[below_mask].sum() > 0.05:
            below_bins = bins[below_mask]
            support_peak_px = float(below_bins[int(np.argmax(c_dist[below_mask]))])
            dist_to_support = (px - support_peak_px) / px
        else:
            dist_to_support = 0.15

        dim1_chip = round(
            _lin_score(0.45 - overhead_ratio, 0.0, 0.43, 9.0)
            + _lin_score(support_ratio, 0.08, 0.55, 7.0)
            + _lin_score(0.32 - chip_conc, 0.0, 0.24, 6.0),
            2,
        )

        # 维度 2：趋势结构与生命周期 6 阶段 (20)
        m5, m10, m20, m60, m120 = ma5[i], ma10[i], ma20[i], ma60[i], ma120[i]
        m20_slope = (m20 / ma20[i - 10] - 1.0) if ma20[i - 10] > 0 else 0.0
        m60_slope = (m60 / ma60[i - 20] - 1.0) if ma60[i - 20] > 0 else 0.0

        s_trend = (
            (1.5 if px > m20 else 0.0)
            + (1.5 if m20 > m60 else 0.0)
            + (1.5 if (m60 > m120 or m60_slope > -0.01) else 0.0)
            + (1.5 if m20_slope > 0.005 else 0.0)
        )

        ma_max = max(m5, m10, m20, m60)
        ma_min = min(m5, m10, m20, m60)
        ma_spread = (ma_max - ma_min) / (m20 + 1e-9)
        s_ma_tight = _lin_score(0.18 - ma_spread, 0.0, 0.14, 3.0)
        if px > m5 and m5 >= m10 and m20_slope >= 0:
            s_ma_tight += 2.0
        elif px > m20 and m20_slope >= -0.005:
            s_ma_tight += 1.0
        s_ma_tight = _clamp(s_ma_tight, 0.0, 5.0)

        pos_250 = (px - low_250[i]) / max(high_250[i] - low_250[i], 1e-6)
        box_amp_40 = (
            (high_40_prev[i] - low_40_prev[i]) / max(low_40_prev[i], 1e-6)
            if not np.isnan(low_40_prev[i]) else 0.3
        )
        vol_ratio_5_20 = (
            turn_ma5[i] / max(turn_ma20[i], 1e-4)
            if not np.isnan(turn_ma20[i]) else 1.0
        )
        r20 = float(ret_20[i]) if not np.isnan(ret_20[i]) else 0.0
        r60 = float(ret_60[i]) if not np.isnan(ret_60[i]) else 0.0
        bias_20 = (px / m20 - 1.0) if m20 > 0 else 0.0

        is_distributing = (
            (pos_250 > 0.78 and quant_spike_40[i] >= 4 and up_dn_vol_ratio[i] < 0.95)
            or (r60 > 0.45 and px < m10 and turn_ma5[i] > turn_ma20[i] * 1.4 and r20 < 0.02)
        )
        is_downtrend = (px < m20 and m20 < m60 and m60_slope < -0.015)
        is_first_step = (
            (box_amp_40 <= 0.24 or ma_spread <= 0.09)
            and (px >= high_40_prev[i] * 0.97 or (px > m20 and m20_slope > 0.003))
            and (0.02 <= r20 <= 0.20)
            and (1.05 <= vol_ratio_5_20 <= 2.6)
            and (overhead_ratio <= 0.28)
            and (not is_distributing)
        )
        is_high_vacuum = (
            (px > m20 and m20 > m60 and m20_slope > 0.01)
            and (px >= high_120[i] * 0.92)
            and (overhead_ratio <= 0.14)
            and (not is_distributing)
        )
        is_pullback = (
            (m20 > m60 and m60_slope >= -0.005)
            and (-0.03 <= bias_20 <= 0.04)
            and (vol_ratio_5_20 <= 1.0)
            and (not is_distributing)
        )
        is_bottom_base = (pos_250 <= 0.40 and box_amp_40 <= 0.22 and m20_slope >= -0.015)

        if is_distributing:
            stage, s_stage = "高位派发警示", 1.0
        elif is_first_step:
            stage, s_stage = "第一步启动", 9.0
        elif is_high_vacuum:
            stage, s_stage = "新高主升无压", 7.5
        elif is_pullback:
            stage, s_stage = "上升中继回踩", 7.0
        elif is_bottom_base:
            stage, s_stage = "底部横盘蓄势", 5.0
        elif is_downtrend:
            stage, s_stage = "下降通道压制", 1.5
        else:
            stage, s_stage = "震荡整理", 3.5

        dim2_trend = round(s_trend + s_ma_tight + s_stage, 2)

        # 维度 3：量价微结构与量化指纹 (18)
        s_vol_health = _lin_score(up_dn_vol_ratio[i], 0.75, 1.55, 5.0)
        s_push_eff = _lin_score(push_efficiency[i], 0.35, 2.2, 5.0)
        q_cnt = float(quant_spike_40[i]) if not np.isnan(quant_spike_40[i]) else 0.0
        s_quant = _clamp(5.0 - max(q_cnt - 1.0, 0.0) * 1.15, 0.0, 5.0)
        amt_yi = (amt_ma20[i] / 1e8) if not np.isnan(amt_ma20[i]) else 0.0
        s_liq = 0.0 if amt_yi < 0.30 else (1.5 if amt_yi < 0.80 else 3.0)
        dim3_micro = round(s_vol_health + s_push_eff + s_quant + s_liq, 2)

        # 维度 4：PIT 基本面含金量与边际拐点 (18) — 仅在截面日瞬算 3 年历史分位
        cur_pe, cur_pb, cur_pcf = pe[i], pb[i], pcf[i]
        cur_roe, cur_nm = roe_ttm[i], net_margin_ttm[i]
        d_roe = roe_delta_60[i] if not np.isnan(roe_delta_60[i]) else roe_delta_120[i]
        d_nm = nm_delta_60[i]

        w_start = max(0, i - 749)
        w_pb = valid_pb[w_start:i + 1]
        w_pb_ok = w_pb[~np.isnan(w_pb)]
        cur_pb_pct = float(np.mean(w_pb_ok <= cur_pb)) if (not np.isnan(cur_pb) and cur_pb > 0 and len(w_pb_ok) >= 60) else 0.5

        w_pe = valid_pe[w_start:i + 1]
        w_pe_ok = w_pe[~np.isnan(w_pe)]
        cur_pe_pct = float(np.mean(w_pe_ok <= cur_pe)) if (not np.isnan(cur_pe) and cur_pe > 0 and len(w_pe_ok) >= 60) else cur_pb_pct

        if not np.isnan(cur_roe) and cur_roe >= 10.0 and not np.isnan(cur_pe) and 0 < cur_pe <= 20:
            profile = "稳健核心资产"
        elif cur_pb_pct <= 0.30 and (np.isnan(cur_pe) or cur_pe <= 0 or cur_pe > 35):
            profile = "周期/低PB资产"
        elif (not np.isnan(d_roe) and d_roe > 0.8) or (not np.isnan(d_nm) and d_nm > 1.0):
            profile = "盈利边际拐点"
        else:
            profile = "均衡/博弈标的"

        s_quality = _lin_score(cur_roe, 0.0, 15.0, 3.5) if not np.isnan(cur_roe) else 0.5
        if not np.isnan(cur_pcf) and cur_pcf > 0:
            s_quality += 1.5
        elif not np.isnan(cur_nm) and cur_nm > 5.0:
            s_quality += 0.8
        if not np.isnan(cur_nm) and cur_nm > 0:
            s_quality += _lin_score(cur_nm, 0.0, 18.0, 1.0)
        s_quality = _clamp(s_quality, 0.0, 6.0)

        s_inflect = _lin_score(d_roe, -2.5, 2.5, 4.5) if not np.isnan(d_roe) else 2.25
        s_inflect += _lin_score(d_nm, -3.0, 3.0, 2.5) if not np.isnan(d_nm) else 1.25
        s_inflect = _clamp(s_inflect, 0.0, 7.0)

        if profile == "周期/低PB资产":
            s_val = _lin_score(1.0 - cur_pb_pct, 0.1, 0.9, 5.0)
        else:
            s_val = _lin_score(1.0 - (0.5 * cur_pb_pct + 0.5 * cur_pe_pct), 0.1, 0.9, 5.0)
        dim4_fund = round(s_quality + s_inflect + s_val, 2)

        # 维度 5：相对大盘超额 (5) + 跨截面 RPS (7)
        bm_r20, bm_r60 = bm_map.get(d_str, (0.0, 0.0))
        s_excess = _lin_score(r20 - bm_r20, -0.08, 0.15, 2.5) + _lin_score(r60 - bm_r60, -0.15, 0.25, 2.5)

        # 维度 6：稳健风控扣分 (10)
        dim6_risk = 10.0
        red_flags: List[str] = []
        if is_st[i] == 1:
            dim6_risk -= 6.0
            red_flags.append("ST/退市风险警示股")
        if amt_yi < 0.30:
            dim6_risk -= 3.0
            red_flags.append(f"流动性枯竭(20日均成交{amt_yi:.2f}亿)")
        if crash_20[i] >= 1:
            dim6_risk -= min(crash_20[i] * 2.0, 4.0)
            red_flags.append(f"近20日出现{int(crash_20[i])}次跌停/暴跌冲击")
        if is_distributing:
            dim6_risk -= 3.0
            red_flags.append("高位放量滞涨/派发结构")
        if not np.isnan(cur_pe) and cur_pe < 0 and (np.isnan(d_roe) or d_roe <= 0):
            dim6_risk -= 1.5
            red_flags.append("当前滚动亏损且未见盈利拐点")
        dim6_risk = round(_clamp(dim6_risk, 0.0, 10.0), 2)

        if is_distributing or bias_20 > 0.15 or r20 > 0.30:
            temp_tag = "过热/高乖离"
        elif bias_20 > 0.08 or dist_to_support > 0.12:
            temp_tag = "温热(偏离支撑)"
        elif -0.02 <= bias_20 <= 0.08 and dist_to_support <= 0.10:
            temp_tag = "舒适区间"
        elif amt_yi < 0.40 and abs(r20) < 0.04:
            temp_tag = "冰点缩量"
        else:
            temp_tag = "温和震荡"

        fwd_data: Dict[str, float] = {}
        tradable_next = 0
        if not is_latest and i + 1 < n and tradestatus[i + 1] == 1:
            next_open = opens[i + 1]
            next_high = highs[i + 1]
            open_gap = (next_open / px - 1.0) if px > 0 else 0.0
            is_one_word_up = (next_open >= next_high * 0.999) and (open_gap >= 0.095)
            if not is_one_word_up and next_open > 0:
                tradable_next = 1
                for h in HORIZONS:
                    exit_idx = i + 1 + h
                    if exit_idx < n:
                        fwd_data[f"fwd_{h}d"] = (closes[exit_idx] / next_open - 1.0) - FRICTION_ROUNDTRIP
                        fwd_data[f"mdd_{h}d"] = float(np.min(lows[i + 1:exit_idx + 1])) / next_open - 1.0

        rec = {
            "date": d_str,
            "code": code,
            "is_latest": int(is_latest),
            "is_st": int(is_st[i]),
            "profile": profile,
            "stage": stage,
            "temp_tag": temp_tag,
            "pos_250": round(float(pos_250) * 100.0, 1),
            "overhead_pct": round(overhead_ratio * 100.0, 1),
            "support_pct": round(support_ratio * 100.0, 1),
            "winner_pct": round(winner_ratio * 100.0, 1),
            "dist_support_pct": round(dist_to_support * 100.0, 1),
            "bias_20_pct": round(bias_20 * 100.0, 1),
            "amt_yi": round(amt_yi, 2),
            "quant_spikes": int(q_cnt),
            "up_dn_vol": round(float(up_dn_vol_ratio[i]), 2),
            "roe_ttm": round(float(cur_roe), 1) if not np.isnan(cur_roe) else np.nan,
            "d_roe": round(float(d_roe), 2) if not np.isnan(d_roe) else np.nan,
            "pb_mrq": round(float(cur_pb), 2) if not np.isnan(cur_pb) else np.nan,
            "pe_ttm": round(float(cur_pe), 1) if not np.isnan(cur_pe) else np.nan,
            "ret_20": float(r20),
            "ret_60": float(r60),
            "ret_120": float(ret_120[i]) if not np.isnan(ret_120[i]) else 0.0,
            "dim1_chip": dim1_chip,
            "dim2_trend": dim2_trend,
            "dim3_micro": dim3_micro,
            "dim4_fund": dim4_fund,
            "dim5_excess": round(s_excess, 2),
            "dim6_risk": dim6_risk,
            "red_flags": "；".join(red_flags),
            "tradable_next": tradable_next,
        }
        rec.update(fwd_data)
        results.append(rec)

    return results


def build_devil_and_bull_notes(row: pd.Series) -> Tuple[List[str], List[str]]:
    bulls: List[str] = []
    devils: List[str] = []

    if row["overhead_pct"] <= 12.0:
        bulls.append(f"头顶阻力真空：上方3%~30%套牢筹码仅{row['overhead_pct']:.1f}%，拉升阻力极轻。")
    elif row["support_pct"] >= 35.0:
        bulls.append(f"脚下支撑扎实：下方15%区间沉淀{row['support_pct']:.1f}%筹码支撑垫。")
    if row["stage"] == "第一步启动":
        bulls.append("黄金生命周期：判定为【第一步启动】，平台刚完成收敛放量，赔率甜点。")
    elif row["stage"] == "新高主升无压":
        bulls.append("强势主升结构：判定为【新高主升无压】，多周期趋势顺畅且无显著套牢盘。")
    if row["rps_score"] >= 5.5:
        bulls.append("全市场强共振：20/60日跨截面 RPS 排位突出，相对强度位于主板前列。")
    if row["up_dn_vol"] >= 1.25 and row["quant_spikes"] <= 1:
        bulls.append(f"量价健康：近20日阳阴量能比{row['up_dn_vol']:.2f}（涨放跌缩），量化砸盘上影极少。")
    if pd.notna(row["d_roe"]) and row["d_roe"] >= 0.5:
        bulls.append(f"盈利边际改善：PIT滚动ROE({row['roe_ttm']:.1f}%)较60日前提升+{row['d_roe']:.2f}pct。")
    if len(bulls) < 2:
        bulls.append(f"处于近1年价格{row['pos_250']:.0f}%水位，20日均额{row['amt_yi']:.2f}亿元，流动性正常。")

    if row["red_flags"]:
        devils.append(f"硬风控警示：{row['red_flags']}。")
    if row["quant_spikes"] >= 2:
        devils.append(f"量化砸盘指纹：近40日出现{int(row['quant_spikes'])}次放量长上影冲高回落。")
    if row["overhead_pct"] >= 18.0:
        devils.append(f"上方套牢压力：上方3%~30%仍压着约{row['overhead_pct']:.1f}%套牢筹码。")
    if row["bias_20_pct"] >= 8.0 or row["dist_support_pct"] >= 11.0:
        devils.append(f"止损距离偏远：偏离20日线{row['bias_20_pct']:+.1f}%，距下方支撑峰约{row['dist_support_pct']:.1f}%。")
    if pd.isna(row["roe_ttm"]) or row["roe_ttm"] < 5.0:
        roe_txt = "亏损/缺失" if pd.isna(row["roe_ttm"]) else f"{row['roe_ttm']:.1f}%"
        devils.append(f"基本面安全垫偏薄：PIT滚动ROE仅{roe_txt}。")
    if row["up_dn_vol"] < 1.0:
        devils.append(f"量能配合瑕疵：近20日阳阴量能比仅{row['up_dn_vol']:.2f}。")
    if row["amt_yi"] < 0.8:
        devils.append(f"资金容量偏小：近20日均额仅{row['amt_yi']:.2f}亿元。")

    if len(devils) < 2:
        ratios = [
            (row["dim1_chip"] / 22.0, f"筹码维度{row['dim1_chip']:.1f}/22，留意密集成交区换手"),
            (row["dim3_micro"] / 18.0, f"量价维度{row['dim3_micro']:.1f}/18，关注量能持续性"),
            (row["dim4_fund"] / 18.0, f"基本面维度{row['dim4_fund']:.1f}/18，人工复核需查最新公告/解禁"),
        ]
        ratios.sort(key=lambda x: x[0])
        for _, txt in ratios:
            if len(devils) < 3:
                devils.append(f"相对短板：{txt}。")

    return bulls[:3], devils[:3]


def finalize_cross_section_scores(panel: pd.DataFrame) -> pd.DataFrame:
    cnt_per_date = panel.groupby("date")["code"].transform("count")
    r20_rk = panel.groupby("date")["ret_20"].rank(pct=True)
    r60_rk = panel.groupby("date")["ret_60"].rank(pct=True)
    r120_rk = panel.groupby("date")["ret_120"].rank(pct=True)
    rps_blend = 0.45 * r20_rk + 0.35 * r60_rk + 0.20 * r120_rk
    panel["rps_score"] = np.where(cnt_per_date >= 10, np.round(rps_blend * 7.0, 2), 3.5)
    panel["dim5_rps"] = np.round(panel["dim5_excess"] + panel["rps_score"], 2)

    panel["total_score"] = np.round(
        panel["dim1_chip"]
        + panel["dim2_trend"]
        + panel["dim3_micro"]
        + panel["dim4_fund"]
        + panel["dim5_rps"]
        + panel["dim6_risk"],
        1,
    )

    short_board = (
        (panel["dim1_chip"] < 22 * 0.32)
        | (panel["dim2_trend"] < 20 * 0.32)
        | (panel["dim3_micro"] < 18 * 0.32)
        | (panel["dim4_fund"] < 18 * 0.30)
        | (panel["is_st"] == 1)
    )
    panel["short_board"] = short_board.astype(int)

    def assign_grade(row) -> str:
        sc = row["total_score"]
        if row["is_st"] == 1:
            return "D(高危ST)"
        if sc >= 85:
            return "B(短板降档)" if row["short_board"] == 1 else "S级"
        if sc >= 75:
            return "B(短板降档)" if row["short_board"] == 1 else "A级"
        if sc >= 65:
            return "B级"
        if sc >= 50:
            return "C级"
        return "D级"

    panel["grade"] = panel.apply(assign_grade, axis=1)
    return panel


def _calc_factor_ic(hist: pd.DataFrame, col: str, target: str) -> Tuple[float, float]:
    ics = []
    for _, grp in hist.groupby("date"):
        sub = grp[[col, target]].dropna()
        if len(sub) >= 20 and sub[col].nunique() > 3:
            c = sub[col].rank().corr(sub[target].rank())
            if pd.notna(c):
                ics.append(float(c))
    if not ics:
        return 0.0, 0.0
    return round(float(np.mean(ics)), 4), round(float(np.mean([x > 0 for x in ics])) * 100.0, 1)


def run_backtest_audit(panel: pd.DataFrame) -> Dict:
    hist = panel[(panel["is_latest"] == 0) & (panel["tradable_next"] == 1)].copy()
    if hist.empty or "fwd_20d" not in hist.columns:
        return {"has_backtest": False}

    ic_20, ic20_win = _calc_factor_ic(hist, "total_score", "fwd_20d")
    ic_40, ic40_win = _calc_factor_ic(hist, "total_score", "fwd_40d")

    bins_edges = [-1, 50, 65, 75, 85, 101]
    labels = ["D档(<50)", "C档(50-65)", "B档(65-75)", "A档(75-85)", "S档(85-100)"]
    hist["score_bucket"] = pd.cut(hist["total_score"], bins=bins_edges, labels=labels, right=False)

    tier_rows = []
    for lbl in reversed(labels):
        sub = hist[hist["score_bucket"] == lbl]
        if sub.empty:
            continue
        row = {"tier": lbl, "count": int(len(sub))}
        for h in HORIZONS:
            col, mcol = f"fwd_{h}d", f"mdd_{h}d"
            v = sub[col].dropna() if col in sub.columns else pd.Series(dtype=float)
            mv = sub[mcol].dropna() if mcol in sub.columns else pd.Series(dtype=float)
            row[f"avg_{h}d"] = round(float(v.mean()) * 100.0, 2) if len(v) else np.nan
            row[f"med_{h}d"] = round(float(v.median()) * 100.0, 2) if len(v) else np.nan
            row[f"win_{h}d"] = round(float((v > 0).mean()) * 100.0, 1) if len(v) else np.nan
            row[f"mdd_{h}d"] = round(float(mv.mean()) * 100.0, 2) if len(mv) else np.nan
        tier_rows.append(row)

    stage_order = ["第一步启动", "新高主升无压", "上升中继回踩", "底部横盘蓄势", "震荡整理", "下降通道压制", "高位派发警示"]
    stage_rows = []
    for st in stage_order:
        sub = hist[hist["stage"] == st]
        if sub.empty:
            continue
        v20, v40, m20 = sub["fwd_20d"].dropna(), sub["fwd_40d"].dropna(), sub["mdd_20d"].dropna()
        stage_rows.append({
            "stage": st,
            "count": int(len(sub)),
            "avg_score": round(float(sub["total_score"].mean()), 1),
            "avg_20d": round(float(v20.mean()) * 100.0, 2) if len(v20) else np.nan,
            "win_20d": round(float((v20 > 0).mean()) * 100.0, 1) if len(v20) else np.nan,
            "avg_40d": round(float(v40.mean()) * 100.0, 2) if len(v40) else np.nan,
            "mdd_20d": round(float(m20.mean()) * 100.0, 2) if len(m20) else np.nan,
        })

    diag_factors = [
        ("total_score", "总分(100)"),
        ("dim1_chip", "维1-筹码阻力(22)"),
        ("dim2_trend", "维2-趋势阶段(20)"),
        ("dim3_micro", "维3-量价微结构(18)"),
        ("dim4_fund", "维4-PIT基本面(18)"),
        ("dim5_rps", "维5-板块RPS(12)"),
        ("dim6_risk", "维6-稳健风控(10)"),
        ("overhead_pct", "子项-上方套牢%(期望负IC)"),
        ("support_pct", "子项-下方支撑%"),
        ("quant_spikes", "子项-量化上影次(期望负IC)"),
        ("pos_250", "子项-1年价格水位%"),
        ("up_dn_vol", "子项-阳阴量能比"),
        ("roe_ttm", "子项-PIT_ROE"),
        ("d_roe", "子项-ROE60日边际变化"),
    ]
    factor_rows = []
    for col, label in diag_factors:
        if col not in hist.columns:
            continue
        f_ic20, f_w20 = _calc_factor_ic(hist, col, "fwd_20d")
        f_ic40, f_w40 = _calc_factor_ic(hist, col, "fwd_40d")
        factor_rows.append({
            "col": col, "label": label,
            "ic20": f_ic20, "win20": f_w20,
            "ic40": f_ic40, "win40": f_w40,
        })

    hist["year"] = hist["date"].str.slice(0, 4)
    yearly_rows = []
    for yr, grp in hist.groupby("year"):
        y_ic20, y_w20 = _calc_factor_ic(grp, "total_score", "fwd_20d")
        hi = grp[grp["total_score"] >= 75]["fwd_20d"].dropna()
        lo = grp[grp["total_score"] < 50]["fwd_20d"].dropna()
        hi_m = round(float(hi.mean()) * 100.0, 2) if len(hi) else np.nan
        lo_m = round(float(lo.mean()) * 100.0, 2) if len(lo) else np.nan
        sp = round(hi_m - lo_m, 2) if (pd.notna(hi_m) and pd.notna(lo_m)) else np.nan
        yearly_rows.append({
            "year": yr,
            "samples": int(len(grp)),
            "ic20": y_ic20,
            "ic20_win": y_w20,
            "hi_20d": hi_m,
            "lo_20d": lo_m,
            "spread_20d": sp,
        })

    top_sub = hist[hist["total_score"] >= 75]["fwd_20d"].dropna()
    bot_sub = hist[hist["total_score"] < 50]["fwd_20d"].dropna()
    spread_20d = round((float(top_sub.mean()) - float(bot_sub.mean())) * 100.0, 2) if (len(top_sub) and len(bot_sub)) else 0.0

    return {
        "has_backtest": True,
        "date_min": str(hist["date"].min()),
        "date_max": str(hist["date"].max()),
        "n_dates": int(hist["date"].nunique()),
        "n_samples": int(len(hist)),
        "n_stocks": int(hist["code"].nunique()),
        "ic_20d": ic_20,
        "ic_40d": ic_40,
        "ic20_pos_rate": ic20_win,
        "ic40_pos_rate": ic40_win,
        "spread_20d": spread_20d,
        "tiers": tier_rows,
        "stages": stage_rows,
        "factors": factor_rows,
        "yearly": yearly_rows,
    }


def build_ai_readable_text(
    audit: Dict,
    latest_df: pd.DataFrame,
    name_map: Dict[str, str],
    raw_prices: Dict[str, float],
    scan_mode: str,
    fetch_note: str,
    focus_code: Optional[str],
) -> str:
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    latest_date = str(latest_df["date"].max()) if not latest_df.empty else "-"
    lines: List[str] = [
        "=== 天平V1.0_AI直读复盘数据包 ===",
        f"[META] 模式={scan_mode} | 数据状态={fetch_note} | 最新数据日={latest_date} | 生成={now_str} | 摩擦=0.25%(T+1开盘进,剔除一字板/停牌)",
    ]

    if audit.get("has_backtest"):
        lines.append(
            f"[CORE] 区间={audit['date_min']}~{audit['date_max']} | 截面={audit['n_dates']}期 | "
            f"股票={audit['n_stocks']}只 | 有效样本={audit['n_samples']} | "
            f"20日IC={audit['ic_20d']:+.4f}(正胜率{audit['ic20_pos_rate']}%) | "
            f"40日IC={audit['ic_40d']:+.4f}(正胜率{audit['ic40_pos_rate']}%) | "
            f"高分(>=75)减低分(<50)20日差={audit['spread_20d']:+.2f}%"
        )

        lines.append("\n[TIERS 五档评分单调性] 档位 | 样本 | 10日均 | 20日均(中位) | 20日胜率 | 40日均 | 60日均 | 20日均回撤")
        for r in audit["tiers"]:
            lines.append(
                f"- {r['tier']} | n={r['count']} | 10d={r['avg_10d']:+.2f}% | "
                f"20d={r['avg_20d']:+.2f}%(med={r['med_20d']:+.2f}%) | win20={r['win_20d']:.1f}% | "
                f"40d={r['avg_40d']:+.2f}% | 60d={r['avg_60d']:+.2f}% | mdd20={r['mdd_20d']:.2f}%"
            )

        lines.append("\n[STAGES 生命周期6阶段] 阶段 | 样本 | 均分 | 20日均 | 20日胜率 | 40日均 | 20日均回撤")
        for r in audit["stages"]:
            lines.append(
                f"- {r['stage']} | n={r['count']} | score={r['avg_score']:.1f} | "
                f"20d={r['avg_20d']:+.2f}% | win20={r['win_20d']:.1f}% | "
                f"40d={r['avg_40d']:+.2f}% | mdd20={r['mdd_20d']:.2f}%"
            )

        lines.append("\n[FACTORS 各维度与子因子独立IC] 因子 | 20日IC(正胜率) | 40日IC(正胜率)")
        for r in audit["factors"]:
            lines.append(
                f"- {r['label']} | IC20={r['ic20']:+.4f}({r['win20']:.0f}%) | IC40={r['ic40']:+.4f}({r['win40']:.0f}%)"
            )

        lines.append("\n[YEARLY 分年度牛熊检验] 年份 | 样本 | 20日IC | 高分(>=75)20日 | 低分(<50)20日 | 高低差")
        for r in audit["yearly"]:
            hi_s = f"{r['hi_20d']:+.2f}%" if pd.notna(r["hi_20d"]) else "-"
            lo_s = f"{r['lo_20d']:+.2f}%" if pd.notna(r["lo_20d"]) else "-"
            sp_s = f"{r['spread_20d']:+.2f}%" if pd.notna(r["spread_20d"]) else "-"
            lines.append(
                f"- {r['year']} | n={r['samples']} | IC20={r['ic20']:+.4f}({r['ic20_win']:.0f}%) | "
                f"高={hi_s} | 低={lo_s} | 差={sp_s}"
            )
    else:
        lines.append("[CORE] 单票模式无全市场历史截面盲测数据。")

    def fmt_stock_line(r: pd.Series) -> str:
        c = r["code"]
        nm = name_map.get(c, c)
        px = raw_prices.get(c)
        px_s = f"{px:.2f}" if px is not None else "-"
        _, devils = build_devil_and_bull_notes(r)
        roe_s = f"{r['roe_ttm']:.1f}%" if pd.notna(r["roe_ttm"]) else "缺/亏"
        return (
            f"- {c} {nm} 现价={px_s} | 总分={r['total_score']:.1f}({r['grade']}) | "
            f"阶段={r['stage']} | 画像={r['profile']} | 体温={r['temp_tag']} | "
            f"六维=[筹{r['dim1_chip']:.1f}/趋{r['dim2_trend']:.1f}/量{r['dim3_micro']:.1f}/"
            f"基{r['dim4_fund']:.1f}/强{r['dim5_rps']:.1f}/风{r['dim6_risk']:.1f}] | "
            f"水位={r['pos_250']:.0f}% 套牢={r['overhead_pct']:.1f}% 支撑={r['support_pct']:.1f}% "
            f"距支撑={r['dist_support_pct']:.1f}% 上影={int(r['quant_spikes'])}次 "
            f"均额={r['amt_yi']:.2f}亿 ROE={roe_s} | 挑刺:{devils[0]}"
        )

    if focus_code:
        norm = normalize_stock_code(focus_code)
        sub_f = latest_df[latest_df["code"] == norm]
        if not sub_f.empty:
            lines.append(f"\n[FOCUS 单票深度体检 {norm}]")
            lines.append(fmt_stock_line(sub_f.iloc[0]))

    if not latest_df.empty:
        top10 = latest_df[latest_df["is_st"] == 0].sort_values("total_score", ascending=False).head(10)
        lines.append(f"\n[LATEST 最新日 Top10 ({latest_date})]")
        for _, r in top10.iterrows():
            lines.append(fmt_stock_line(r))

    lines.append("=== END OF REPORT ===")
    return "\n".join(lines)


def render_html_report(
    audit: Dict,
    latest_df: pd.DataFrame,
    name_map: Dict[str, str],
    raw_prices: Dict[str, float],
    ai_text: str,
    scan_mode: str,
    fetch_note: str,
    focus_code: Optional[str],
    output_path: str,
) -> None:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    latest_date = str(latest_df["date"].max()) if not latest_df.empty else "-"

    def fmt_pct(v) -> str:
        if pd.isna(v):
            return "-"
        cls = "pos" if v > 0 else ("neg" if v < 0 else "")
        return f'<span class="{cls}">{v:+.2f}%</span>'

    def fmt_ic(v) -> str:
        cls = "pos" if v >= 0.015 else ("neg" if v <= -0.015 else "")
        return f'<span class="{cls}">{v:+.4f}</span>'

    def grade_badge(g: str) -> str:
        if g.startswith("S"):
            return f'<span class="badge b-s">{html.escape(g)}</span>'
        if g.startswith("A"):
            return f'<span class="badge b-a">{html.escape(g)}</span>'
        if g.startswith("B"):
            return f'<span class="badge b-b">{html.escape(g)}</span>'
        return f'<span class="badge b-d">{html.escape(g)}</span>'

    def render_stock_card(row: pd.Series) -> str:
        code = row["code"]
        name = name_map.get(code, code)
        px = raw_prices.get(code)
        px_str = f"¥{px:.2f}" if px is not None else "待核对"
        bulls, devils = build_devil_and_bull_notes(row)
        dims = [
            ("筹码阻力", row["dim1_chip"], 22),
            ("趋势阶段", row["dim2_trend"], 20),
            ("量价微结构", row["dim3_micro"], 18),
            ("PIT基本面", row["dim4_fund"], 18),
            ("板块/RPS", row["dim5_rps"], 12),
            ("稳健风控", row["dim6_risk"], 10),
        ]
        bars_html = ""
        for lbl, val, mx in dims:
            pct = min(max(val / mx * 100.0, 0.0), 100.0)
            bar_cls = "bar-hi" if pct >= 75 else ("bar-mid" if pct >= 45 else "bar-lo")
            bars_html += f"""
            <div class="dim-row">
              <span class="dim-lbl">{lbl}</span>
              <div class="bar-bg"><div class="bar-fg {bar_cls}" style="width:{pct:.0f}%"></div></div>
              <span class="dim-val">{val:.1f}/{mx}</span>
            </div>"""

        bull_li = "".join(f"<li>{html.escape(x)}</li>" for x in bulls)
        devil_li = "".join(f"<li>{html.escape(x)}</li>" for x in devils)
        return f"""
        <div class="card stock-card">
          <div class="sc-head">
            <div>
              <div class="sc-title">{html.escape(name)} <span class="mono">{code}</span> <span class="px">{px_str}</span></div>
              <div class="sc-tags">
                <span class="tag">{html.escape(row['stage'])}</span>
                <span class="tag">{html.escape(row['profile'])}</span>
                <span class="tag">{html.escape(row['temp_tag'])}</span>
                <span class="tag">1年水位 {row['pos_250']:.0f}%</span>
              </div>
            </div>
            <div class="sc-score-box">
              <div class="sc-score">{row['total_score']:.1f}</div>
              <div>{grade_badge(row['grade'])}</div>
            </div>
          </div>
          <div class="dim-grid">{bars_html}</div>
          <div class="metrics-strip">
            <span>上方套牢 <b>{row['overhead_pct']:.1f}%</b></span>
            <span>下方支撑 <b>{row['support_pct']:.1f}%</b></span>
            <span>距支撑 <b>{row['dist_support_pct']:.1f}%</b></span>
            <span>量化上影 <b>{int(row['quant_spikes'])}次</b></span>
            <span>20日均额 <b>{row['amt_yi']:.2f}亿</b></span>
          </div>
          <div class="notes-grid">
            <div class="note-box bull-box">
              <div class="note-title">✅ 硬核亮点（数据证据）</div>
              <ul>{bull_li}</ul>
            </div>
            <div class="note-box devil-box">
              <div class="note-title">⚠️ 魔鬼代言人（反向挑刺）</div>
              <ul>{devil_li}</ul>
            </div>
          </div>
        </div>"""

    focus_html = ""
    if focus_code:
        norm = normalize_stock_code(focus_code)
        sub_f = latest_df[latest_df["code"] == norm]
        if not sub_f.empty:
            focus_html = f'<h2 class="sec-title">🎯 单票深度体检结果 ({norm})</h2>' + render_stock_card(sub_f.iloc[0])

    audit_html = ""
    if audit.get("has_backtest"):
        tier_trs = "".join(
            f"""<tr><td><b>{html.escape(r['tier'])}</b></td><td>{r['count']:,}</td>
                <td>{fmt_pct(r['avg_10d'])}</td><td>{fmt_pct(r['avg_20d'])}</td>
                <td>{r['win_20d']:.1f}%</td><td>{fmt_pct(r['avg_40d'])}</td>
                <td>{fmt_pct(r['avg_60d'])}</td><td class="neg">{r['mdd_20d']:.2f}%</td></tr>"""
            for r in audit["tiers"]
        )
        stage_trs = "".join(
            f"""<tr><td><b>{html.escape(r['stage'])}</b></td><td>{r['count']:,}</td>
                <td>{r['avg_score']:.1f}</td><td>{fmt_pct(r['avg_20d'])}</td>
                <td>{r['win_20d']:.1f}%</td><td>{fmt_pct(r['avg_40d'])}</td>
                <td class="neg">{r['mdd_20d']:.2f}%</td></tr>"""
            for r in audit["stages"]
        )
        factor_trs = "".join(
            f"""<tr><td><b>{html.escape(r['label'])}</b></td><td>{fmt_ic(r['ic20'])}</td>
                <td>{r['win20']:.0f}%</td><td>{fmt_ic(r['ic40'])}</td><td>{r['win40']:.0f}%</td></tr>"""
            for r in audit["factors"]
        )
        yearly_trs = "".join(
            f"""<tr><td><b>{html.escape(r['year'])}</b></td><td>{r['samples']:,}</td>
                <td>{fmt_ic(r['ic20'])}</td><td>{fmt_pct(r['hi_20d'])}</td>
                <td>{fmt_pct(r['lo_20d'])}</td><td>{fmt_pct(r['spread_20d'])}</td></tr>"""
            for r in audit["yearly"]
        )
        verdict_txt = (
            "单调性有效：高分段显著跑赢低分段"
            if audit["spread_20d"] > 0.5 and audit["ic_20d"] > 0.015
            else "提示：部分维度区分度偏弱，复制上方文本给AI直接做因子消融调参"
        )
        audit_html = f"""
        <h2 class="sec-title">🔬 6年跨截面盲测验真（T+1开盘进场 · 扣0.25%双边摩擦）</h2>
        <div class="kpi-grid">
          <div class="kpi"><div class="kpi-l">覆盖区间 / 截面</div><div class="kpi-v">{audit['date_min'][:7]} ~ {audit['date_max'][:7]}</div><div class="kpi-s">{audit['n_dates']} 期 · {audit['n_stocks']} 只主板 · {audit['n_samples']:,} 样本</div></div>
          <div class="kpi"><div class="kpi-l">20日 Rank IC</div><div class="kpi-v {'pos' if audit['ic_20d']>0 else 'neg'}">{audit['ic_20d']:+.4f}</div><div class="kpi-s">正IC胜率 {audit['ic20_pos_rate']:.1f}% · 40日IC {audit['ic_40d']:+.4f}</div></div>
          <div class="kpi"><div class="kpi-l">高分(≥75) vs 低分(&lt;50) 20日差</div><div class="kpi-v {'pos' if audit['spread_20d']>0 else 'neg'}">{audit['spread_20d']:+.2f}%</div><div class="kpi-s">{html.escape(verdict_txt)}</div></div>
        </div>
        <div class="card"><div class="card-h">一、五档评分单调性验真表</div><div class="tbl-wrap"><table><thead><tr><th>评分档位</th><th>样本数</th><th>10日均收</th><th>20日均收</th><th>20日胜率</th><th>40日均收</th><th>60日均收</th><th>20日均回撤</th></tr></thead><tbody>{tier_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">二、生命周期 6 阶段客观对比</div><div class="tbl-wrap"><table><thead><tr><th>生命周期阶段</th><th>样本数</th><th>平均总分</th><th>20日均收</th><th>20日胜率</th><th>40日均收</th><th>20日均回撤</th></tr></thead><tbody>{stage_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">三、各维度与核心子因子独立预测力（外科手术调参依据）</div><div class="tbl-wrap"><table><thead><tr><th>维度 / 子因子</th><th>20日 Rank IC</th><th>20日正胜率</th><th>40日 Rank IC</th><th>40日正胜率</th></tr></thead><tbody>{factor_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">四、分年度全牛熊稳定性检验</div><div class="tbl-wrap"><table><thead><tr><th>年份</th><th>样本数</th><th>20日 IC</th><th>高分(≥75)20日</th><th>低分(&lt;50)20日</th><th>高低差</th></tr></thead><tbody>{yearly_trs}</tbody></table></div></div>"""

    top_cards_html = ""
    if not latest_df.empty:
        top_df = latest_df[latest_df["is_st"] == 0].sort_values("total_score", ascending=False).head(15)
        for _, r in top_df.iterrows():
            top_cards_html += render_stock_card(r)

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>天平 V1.0 · 位置中立全景股票评价与盲测报告</title>
<style>
  :root {{
    --bg:#0b0f17; --card:#131a26; --border:#232f45; --txt:#e6edf7; --mut:#8fa0bc;
    --pos:#ff5d6c; --neg:#26c281; --accent:#4ea1ff; --warn:#f5a623;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:14px; background:var(--bg); color:var(--txt); font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif; line-height:1.5; }}
  .wrap {{ max-width:980px; margin:0 auto; }}
  .hero {{ background:linear-gradient(135deg,#162238,#0f1624); border:1px solid var(--border); border-radius:14px; padding:16px; margin-bottom:14px; }}
  .hero h1 {{ margin:0 0 6px; font-size:20px; }}
  .hero p {{ margin:0; font-size:13px; color:var(--mut); }}
  .copy-panel {{ background:#111d30; border:1px solid #2d4d7a; border-radius:12px; padding:12px; margin-bottom:14px; }}
  .copy-bar {{ display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; margin-bottom:8px; }}
  .copy-title {{ font-size:14px; font-weight:700; color:#8cc5ff; }}
  .copy-btns {{ display:flex; gap:8px; flex-wrap:wrap; }}
  .btn-copy {{ background:linear-gradient(135deg,#2563eb,#3b82f6); color:#fff; border:none; border-radius:8px; padding:9px 16px; font-size:13px; font-weight:700; cursor:pointer; }}
  .btn-copy:active {{ transform:scale(0.98); }}
  .btn-sec {{ background:#1b263b; color:#cbd8ee; border:1px solid #334666; border-radius:8px; padding:9px 12px; font-size:12px; cursor:pointer; text-decoration:none; }}
  .copy-status {{ font-size:12px; color:#26c281; font-weight:600; }}
  textarea.ai-box {{ width:100%; height:170px; background:#090d14; color:#cfe1ff; border:1px solid #25344d; border-radius:8px; padding:10px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:11.5px; line-height:1.45; resize:vertical; }}
  .sec-title {{ font-size:16px; margin:20px 0 10px; padding-left:10px; border-left:4px solid var(--accent); }}
  .kpi-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:10px; margin-bottom:14px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:12px; }}
  .kpi-l {{ font-size:12px; color:var(--mut); }}
  .kpi-v {{ font-size:20px; font-weight:700; margin:4px 0; }}
  .kpi-s {{ font-size:11px; color:var(--mut); }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px; margin-bottom:12px; }}
  .card-h {{ font-size:14px; font-weight:600; margin-bottom:10px; color:#cfe1ff; }}
  .tbl-wrap {{ overflow-x:auto; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; white-space:nowrap; }}
  th, td {{ padding:8px; border-bottom:1px solid #1e283b; text-align:right; }}
  th:first-child, td:first-child {{ text-align:left; }}
  th {{ color:var(--mut); font-weight:600; }}
  .pos {{ color:var(--pos); font-weight:600; }}
  .neg {{ color:var(--neg); font-weight:600; }}
  .sc-head {{ display:flex; justify-content:space-between; align-items:flex-start; gap:10px; margin-bottom:10px; }}
  .sc-title {{ font-size:16px; font-weight:700; }}
  .mono {{ font-family:ui-monospace,monospace; font-size:12px; color:var(--mut); margin-left:4px; }}
  .px {{ font-size:14px; color:#ffd166; margin-left:6px; }}
  .sc-tags {{ display:flex; flex-wrap:wrap; gap:6px; margin-top:6px; }}
  .tag {{ font-size:11px; padding:2px 7px; border-radius:999px; background:#1b263b; color:#cbd8ee; border:1px solid #2b3a55; }}
  .sc-score-box {{ text-align:right; min-width:74px; }}
  .sc-score {{ font-size:26px; font-weight:800; line-height:1.1; color:#fff; }}
  .badge {{ display:inline-block; font-size:11px; padding:2px 8px; border-radius:6px; font-weight:700; margin-top:4px; }}
  .b-s {{ background:#4a1625; color:#ff7b89; border:1px solid #ff5d6c; }}
  .b-a {{ background:#16354d; color:#69c0ff; border:1px solid #4ea1ff; }}
  .b-b {{ background:#3d2f12; color:#ffd166; border:1px solid #f5a623; }}
  .b-d {{ background:#262c38; color:#9aa7bd; border:1px solid #485469; }}
  .dim-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:6px 16px; margin-bottom:10px; }}
  .dim-row {{ display:flex; align-items:center; gap:8px; font-size:12px; }}
  .dim-lbl {{ width:68px; color:var(--mut); flex-shrink:0; }}
  .bar-bg {{ flex:1; height:8px; background:#1d2739; border-radius:999px; overflow:hidden; }}
  .bar-fg {{ height:100%; border-radius:999px; }}
  .bar-hi {{ background:linear-gradient(90deg,#3b82f6,#ff5d6c); }}
  .bar-mid {{ background:linear-gradient(90deg,#3b82f6,#22c55e); }}
  .bar-lo {{ background:#64748b; }}
  .dim-val {{ width:48px; text-align:right; font-variant-numeric:tabular-nums; color:#cbd8ee; }}
  .metrics-strip {{ display:flex; flex-wrap:wrap; gap:10px; padding:8px 10px; background:#0e141f; border-radius:8px; font-size:12px; color:var(--mut); margin-bottom:10px; }}
  .metrics-strip b {{ color:var(--txt); }}
  .notes-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:10px; }}
  .note-box {{ padding:10px; border-radius:8px; font-size:12px; }}
  .bull-box {{ background:#10221d; border:1px solid #1d4d3e; }}
  .devil-box {{ background:#26161b; border:1px solid #592532; }}
  .note-title {{ font-weight:700; margin-bottom:5px; }}
  .note-box ul {{ margin:0; padding-left:16px; }}
  .note-box li {{ margin-bottom:3px; }}
  .foot {{ text-align:center; font-size:11px; color:var(--mut); margin:20px 0 8px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h1>⚖️ 天平 V1.0 · 位置中立全景股票评价与 6 年盲测报告</h1>
    <p>模式：<b>{html.escape(scan_mode)}</b> ｜ 数据：<b>{html.escape(fetch_note)}</b> ｜ 最新日：<b>{html.escape(latest_date)}</b> ｜ 生成：{now_str}</p>
  </div>

  <div class="copy-panel">
    <div class="copy-bar">
      <div class="copy-title">🤖 AI 直读复盘数据包（含六维独立 IC + 分年度牛熊 + 最新 Top10）</div>
      <div class="copy-btns">
        <button class="btn-copy" onclick="copyAiReport()">📋 一键复制发给 AI 复盘</button>
        <button class="btn-sec" onclick="toggleBox()">展开/收起文本</button>
        <a class="btn-sec" href="evaluator_v1_ai_report.txt" target="_blank">打开纯文本</a>
      </div>
    </div>
    <div id="copyStatus" class="copy-status"></div>
    <textarea id="aiReportText" class="ai-box" readonly>{html.escape(ai_text)}</textarea>
  </div>

  {focus_html}
  {audit_html}
  <h2 class="sec-title">🏆 最新交易日客观高分榜 Top 15（位置中立 · 含魔鬼代言人挑刺）</h2>
  {top_cards_html}
  <div class="foot">天平 V1.0 极速防卡死版 · 纯免费 PIT 数据源 · 零侵入并行 · 仅供投研体检，买卖人工终审</div>
</div>
<script>
function copyAiReport() {{
  const box = document.getElementById('aiReportText');
  const st = document.getElementById('copyStatus');
  const txt = box.value;
  function ok() {{
    st.textContent = '✅ 已复制全部复盘数据（共 ' + txt.length + ' 字），直接粘贴发给 AI 即可！';
  }}
  function fallback() {{
    box.style.display = 'block';
    box.focus();
    box.select();
    box.setSelectionRange(0, txt.length);
    try {{
      document.execCommand('copy');
      ok();
    }} catch (e) {{
      st.textContent = '⚠️ 浏览器限制自动复制，已为你全选下方文本框，长按点击复制即可。';
    }}
  }}
  if (navigator.clipboard && window.isSecureContext) {{
    navigator.clipboard.writeText(txt).then(ok).catch(fallback);
  }} else {{
    fallback();
  }}
}}
function toggleBox() {{
  const box = document.getElementById('aiReportText');
  box.style.display = (box.style.display === 'none') ? 'block' : 'none';
}}
</script>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(page)
    log(f"[Report] 手机端报告已生成: {output_path}")


def main():
    parser = argparse.ArgumentParser(description="天平 V1.0 极速防卡死版")
    parser.add_argument("--mode", choices=["fast_sample", "full_mainboard", "single_stock"], default="fast_sample")
    parser.add_argument("--sample-size", type=int, default=300)
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-fetch-sec", type=int, default=420, help="抓取阶段软熔断秒数(默认420秒=7分钟)")
    parser.add_argument("--stock", type=str, default="")
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v1")
    parser.add_argument("--output", type=str, default="docs/evaluator_v1_test.html")
    parser.add_argument("--text-output", type=str, default="docs/evaluator_v1_ai_report.txt")
    args = parser.parse_args()

    t_start = time.time()
    single_code = args.stock.strip() if args.stock else None
    if args.mode == "single_stock" and not single_code:
        raise ValueError("single_stock 模式下必须传入 --stock 股票代码（如 600519）")

    data_df, bm_df, name_map, fetch_note = load_or_fetch_market_data(
        cache_dir=args.cache_dir,
        scan_mode=args.mode,
        sample_size=args.sample_size,
        years=args.years,
        workers=args.workers,
        max_fetch_sec=args.max_fetch_sec,
        single_code=single_code,
    )

    bm_map = {
        r["date"]: (
            0.0 if pd.isna(r["bm_ret_20"]) else float(r["bm_ret_20"]),
            0.0 if pd.isna(r["bm_ret_60"]) else float(r["bm_ret_60"]),
        )
        for _, r in bm_df.iterrows()
    }

    all_bm_dates = bm_df["date"].tolist()
    eval_dates = all_bm_dates[130:-15:EVAL_STEP_DAYS] if len(all_bm_dates) > 160 else []

    t_eval = time.time()
    grouped = [(code, grp.copy(), bm_map, eval_dates) for code, grp in data_df.groupby("code")]
    log(f"[Eval] 开始极速计算 {len(grouped)} 只主板股 (截面={len(eval_dates)}期)...")

    all_records: List[Dict] = []
    cpu_workers = max(1, min(os.cpu_count() or 2, 4, len(grouped)))
    if cpu_workers == 1 or len(grouped) < 20:
        for item in grouped:
            all_records.extend(evaluate_single_stock_history(item))
    else:
        ctx = mp.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=cpu_workers, mp_context=ctx) as ex:
            for recs in ex.map(evaluate_single_stock_history, grouped, chunksize=12):
                all_records.extend(recs)

    if not all_records:
        raise RuntimeError("未能产出有效评估记录，请检查数据长度或日期范围")
    log(f"[Eval Done] 评估计算完成: {len(all_records):,} 条截面记录，耗时 {time.time() - t_eval:.1f}s")

    panel = finalize_cross_section_scores(pd.DataFrame(all_records))
    audit = run_backtest_audit(panel)
    latest_df = panel[panel["is_latest"] == 1].copy()

    display_codes = latest_df[latest_df["is_st"] == 0].sort_values("total_score", ascending=False).head(15)["code"].tolist()
    if single_code:
        norm_c = normalize_stock_code(single_code)
        if norm_c not in display_codes:
            display_codes.insert(0, norm_c)
    raw_prices = fetch_latest_raw_prices(display_codes)

    ai_text = build_ai_readable_text(
        audit=audit,
        latest_df=latest_df,
        name_map=name_map,
        raw_prices=raw_prices,
        scan_mode=args.mode,
        fetch_note=fetch_note,
        focus_code=single_code,
    )

    os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write("### 🤖 天平 V1.0 · AI 直读复盘文本（点右上角复制直接发给 AI）\n\n")
                sf.write("```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    render_html_report(
        audit=audit,
        latest_df=latest_df,
        name_map=name_map,
        raw_prices=raw_prices,
        ai_text=ai_text,
        scan_mode=args.mode,
        fetch_note=fetch_note,
        focus_code=single_code,
        output_path=args.output,
    )
    log(f"[Done] 全部流程完成，总耗时 {time.time() - t_start:.1f}s")


if __name__ == "__main__":
    main()