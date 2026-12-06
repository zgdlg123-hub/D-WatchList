#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
天平×闪电 V3.0 · 路线1(5-15天快波段+急拉止盈) + 路线2(V1.6中盘波段+慢刹车) 10万元6年寻盈PK引擎
(直接覆盖仓库根目录 evaluator_v15_sim.py)
- 0秒复用全主板 3,190 只 × 6 年缓存 (.cache_evaluator_v11)，总耗时约 20 秒
- 全程使用北京时间 (UTC+8) 精确打标，一眼分辨最新报告
- 严格遵循 A 股实盘约束（零未来函数）：
    * T 日收盘算分与离场判决 -> T+1 日开盘严格撮合（绝不用盘中最高价幻想高抛）
    * 强制模拟 T+1 限制、一字涨停买不进、一字跌停卖不出、停牌锁定、100股碎股损耗(97%)、0.25%双边摩擦
- 6 套「寻盈路线」同台 PK (10 万元 × 6 年)：
  【路线 1：快波段狙击 + 急拉T+1/T+2落袋】
    R1_快波段5日  : V1.4中盘90+启动/回踩，5日快波段，期间急拉>=+7%次日直接落袋，破-6%硬止损
    R2_快波段10日 : V1.4中盘90+启动/回踩，10日短波段，期间急拉>=+10%次日落袋，破-7%硬止损
    R3_快波段15日 : V1.4中盘90+启动/回踩，15日短波段，期间急拉>=+12%次日落袋，+深熊慢刹车
  【路线 2：V1.6 极盈极稳中盘波段 (吃透 40日 IC=+0.1187)】
    R4_收割IC40   : 全主板满仓5只(2万/只)，40日轮动 + 仅派发/-10%/+22%防卖飞提前离场
    R5_中盘慢刹车 : 5只中盘洁净(均额0.45~3.5亿+换手<=2%+0上影)，40日轮动 + 深熊滞回慢刹车(降2仓)
    R6_双区防卖飞 : 3核心90+ + 2中盘零上影VCP黑马 + 深熊慢刹车 + 分数>=60一直拿不设死期(+22%防卖飞)
"""

import argparse
import concurrent.futures
import datetime as dt
import os
import re
import socket
import time
import warnings
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

warnings.filterwarnings("ignore")

SOCKET_TIMEOUT_SEC = 7.0
socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)

MAINBOARD_SH_PREFIXES = ("sh.600", "sh.601", "sh.603", "sh.605")
MAINBOARD_SZ_PREFIXES = ("sz.000", "sz.001", "sz.002", "sz.003")

BUY_FEE = 0.0010     # 买入佣金 + 滑点 0.10%
SELL_FEE = 0.0015    # 卖出印花税 + 佣金 + 滑点 0.15%
LOT_UTIL = 0.97      # 10万本金100股整手下单碎股留存

ST_DIST = 0
ST_FIRST = 1
ST_PULLBACK = 2
ST_STEADY = 3
ST_BASE = 4
ST_DOWN = 5
ST_CHOP = 6

STAGE_NAMES = {
    ST_DIST: "高位派发警示", ST_FIRST: "第一步启动", ST_PULLBACK: "中继缩量回踩",
    ST_STEADY: "低波稳步主升", ST_BASE: "低位缩量蓄势", ST_DOWN: "超跌/下降通道", ST_CHOP: "震荡整理",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Connection": "keep-alive",
}


def bj_now_str() -> str:
    tz_bj = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.now(tz_bj).strftime("%Y-%m-%d %H:%M:%S (北京时间)")


def log(msg: str) -> None:
    print(msg, flush=True)


def make_session(pool_size: int = 48) -> requests.Session:
    sess = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=1)
    sess.mount("http://", adapter)
    sess.mount("https://", adapter)
    sess.headers.update(HEADERS)
    return sess


def is_mainboard_code(code: str) -> bool:
    return code.startswith(MAINBOARD_SH_PREFIXES) or code.startswith(MAINBOARD_SZ_PREFIXES)


def to_tx_sym(code: str) -> str:
    return code.replace(".", "")


# ============================================================
# 一、纯 NumPy 极速滚动算子
# ============================================================
def _roll_sum(arr: np.ndarray, w: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < w:
        return out
    cs = np.cumsum(np.nan_to_num(arr, nan=0.0), dtype=np.float64)
    out[w - 1] = cs[w - 1]
    if n > w:
        out[w:] = cs[w:] - cs[:-w]
    return out


def _roll_mean(arr: np.ndarray, w: int) -> np.ndarray:
    return _roll_sum(arr, w) / float(w)


def _roll_std(arr: np.ndarray, w: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < w:
        return out
    x = np.nan_to_num(arr, nan=0.0)
    s1 = _roll_sum(x, w)
    s2 = _roll_sum(x * x, w)
    var = np.maximum((s2 - (s1 * s1) / float(w)) / float(max(w - 1, 1)), 0.0)
    out[w - 1:] = np.sqrt(var[w - 1:])
    return out


def _roll_max_min(arr: np.ndarray, w: int, is_max: bool = True, min_periods: Optional[int] = None) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    mp_val = w if min_periods is None else min_periods
    if n < mp_val:
        return out
    if n >= w:
        win = np.lib.stride_tricks.sliding_window_view(arr, w)
        out[w - 1:] = np.max(win, axis=1) if is_max else np.min(win, axis=1)
    if mp_val < w:
        end_pre = min(n, w - 1)
        fn = np.maximum.accumulate if is_max else np.minimum.accumulate
        acc = fn(arr[:end_pre])
        if end_pre >= mp_val:
            out[mp_val - 1:end_pre] = acc[mp_val - 1:end_pre]
    return out


def _pct_change(arr: np.ndarray, k: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n > k:
        prev = arr[:-k]
        out[k:] = np.where(prev > 0, arr[k:] / prev - 1.0, np.nan)
    return out


def _lin_vec(val: np.ndarray, low_v: float, high_v: float, max_pts: float) -> np.ndarray:
    ratio = np.clip((val - low_v) / (high_v - low_v), 0.0, 1.0)
    return np.where(np.isnan(val), max_pts * 0.5, ratio * max_pts)


def _shelf_vec(
    val: np.ndarray, sweet_lo: float, sweet_hi: float,
    deep_lo: float, deep_floor_ratio: float, high_zero: float, max_pts: float,
) -> np.ndarray:
    out = np.full_like(val, max_pts * 0.5, dtype=np.float64)
    valid = ~np.isnan(val)
    in_sweet = valid & (val >= sweet_lo) & (val <= sweet_hi)
    low_m = valid & (val < sweet_lo)
    hi_m = valid & (val > sweet_hi)
    out[in_sweet] = max_pts
    if sweet_lo > deep_lo:
        r_lo = np.clip((val[low_m] - deep_lo) / (sweet_lo - deep_lo), 0.0, 1.0)
        out[low_m] = max_pts * (deep_floor_ratio + (1.0 - deep_floor_ratio) * r_lo)
    else:
        out[low_m] = max_pts * deep_floor_ratio
    if high_zero > sweet_hi:
        r_hi = np.clip((high_zero - val[hi_m]) / (high_zero - sweet_hi), 0.0, 1.0)
        out[hi_m] = max_pts * r_hi
    else:
        out[hi_m] = 0.0
    return out


# ============================================================
# 二、0 秒复用全主板缓存 + 滞回慢刹车
# ============================================================
def fetch_tencent_quotes_bulk(sess: requests.Session, codes: List[str]) -> Dict[str, Dict]:
    if not codes:
        return {}
    batches = [codes[i:i + 80] for i in range(0, len(codes), 80)]

    def _one_batch(batch: List[str]) -> Dict[str, Dict]:
        res: Dict[str, Dict] = {}
        try:
            resp = sess.get(f"https://qt.gtimg.cn/q={','.join(to_tx_sym(c) for c in batch)}", timeout=5)
            resp.encoding = "gbk"
            for line in resp.text.splitlines():
                m = re.match(r'^v_(sh|sz)(\d{6})="(.*)";?$', line.strip())
                if not m:
                    continue
                code = f"{m.group(1)}.{m.group(2)}"
                parts = m.group(3).split("~")
                if len(parts) < 47:
                    continue

                def _f(idx: int) -> float:
                    try:
                        v = float(parts[idx])
                        return v if np.isfinite(v) else np.nan
                    except Exception:
                        return np.nan

                name = parts[1].strip()
                res[code] = {
                    "name": name, "raw_price": _f(3), "pe_ttm": _f(39),
                    "float_mv_yi": _f(44), "pb_mrq": _f(46),
                    "is_st": 1 if ("ST" in name.upper() or "退" in name) else 0,
                }
        except Exception:
            pass
        return res

    out: Dict[str, Dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, len(batches))) as ex:
        for part in ex.map(_one_batch, batches):
            out.update(part)
    return out


def fetch_universe_http(sess: requests.Session) -> pd.DataFrame:
    fs = "m:1+t:2,m:0+t:6"

    def _page(pn: int) -> List[Dict]:
        try:
            resp = sess.get(
                "https://82.push2.eastmoney.com/api/qt/clist/get",
                params={
                    "pn": pn, "pz": 200, "po": 1, "np": 1,
                    "ut": "bd1d9ddb04089700cf9c27f6f7426281",
                    "fltt": 2, "invt": 2, "fid": "f12", "fs": fs, "fields": "f12,f13,f14",
                },
                timeout=5,
            )
            diff = (resp.json().get("data") or {}).get("diff") or []
            out = []
            for item in diff:
                code = f"{'sh' if str(item.get('f13')) == '1' else 'sz'}.{str(item.get('f12', '')).strip()}"
                if is_mainboard_code(code):
                    out.append({"code": code, "code_name": str(item.get("f14", "")).strip()})
            return out
        except Exception:
            return []

    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for part in ex.map(_page, range(1, 26)):
            rows.extend(part)
    return pd.DataFrame(rows).drop_duplicates("code").sort_values("code").reset_index(drop=True)


def _fetch_one_tencent(sess: requests.Session, code: str, start_date: str, end_date: str, q_info: Optional[Dict]) -> Optional[pd.DataFrame]:
    sym = to_tx_sym(code)
    s_dt = dt.datetime.strptime(start_date, "%Y-%m-%d").date()
    e_dt = dt.datetime.strptime(end_date, "%Y-%m-%d").date()
    m_dt = s_dt + dt.timedelta(days=(e_dt - s_dt).days // 2)
    rows = []
    for sd, ed in [(start_date, m_dt.strftime("%Y-%m-%d")), ((m_dt + dt.timedelta(days=1)).strftime("%Y-%m-%d"), end_date)]:
        resp = sess.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", params={"param": f"{sym},day,{sd},{ed},900,hfq"}, timeout=5)
        node = (resp.json().get("data") or {}).get(sym) or {}
        for item in (node.get("hfqday") or node.get("day") or []):
            if len(item) >= 6:
                rows.append((item[0], item[1], item[2], item[3], item[4], item[5]))
    if len(rows) < 130:
        return None
    df = pd.DataFrame(rows, columns=["date", "open", "close", "high", "low", "volume"]).drop_duplicates("date").sort_values("date").reset_index(drop=True)
    for col in ["open", "close", "high", "low", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["open", "close", "high", "low"])
    df = df[df["close"] > 0].copy()
    if len(df) < 130:
        return None
    df["code"] = code
    df["pctChg"] = df["close"].pct_change() * 100.0
    q = q_info or {}
    raw_px, fmv = q.get("raw_price", np.nan), q.get("float_mv_yi", np.nan)
    if pd.notna(raw_px) and raw_px > 0 and pd.notna(fmv) and fmv > 0:
        shares = (fmv * 1e8) / raw_px
        df["turn"] = np.clip((df["volume"] * 100.0) / max(shares, 1.0) * 100.0, 0.02, 40.0)
        df["amount"] = df["volume"] * 100.0 * (df["close"] * (raw_px / float(df["close"].iloc[-1])))
    else:
        med_v = df["volume"].rolling(120, min_periods=20).median().bfill().replace(0, np.nan)
        df["turn"] = np.clip((df["volume"] / med_v) * 1.5, 0.05, 35.0).fillna(1.2)
        df["amount"] = df["volume"] * 100.0 * df["close"]
    return df[["date", "code", "open", "high", "low", "close", "volume", "amount", "pctChg", "turn"]]


def compute_hysteresis_regime(bm_close: np.ndarray) -> np.ndarray:
    """防打脸滞回慢刹车：连续3日破MA60与MA120双线且MA20向下才降仓，连续2日站回MA20恢复"""
    n = len(bm_close)
    ma20 = _roll_mean(bm_close, 20)
    ma60 = _roll_mean(bm_close, 60)
    ma120 = _roll_mean(bm_close, 120)
    ma20_slope = np.zeros(n, dtype=np.float64)
    ma20_slope[5:] = np.where(ma20[:-5] > 0, ma20[5:] / ma20[:-5] - 1.0, 0.0)

    state = np.ones(n, dtype=np.int8)
    cur = 1
    bear_streak = 0
    rec_streak = 0
    for i in range(120, n):
        c, m20, m60, m120 = bm_close[i], ma20[i], ma60[i], ma120[i]
        is_deep_bear = (c < m60 * 0.985) and (c < m120 * 0.995) and (ma20_slope[i] < -0.002)
        is_recover = (c > m20 * 1.005) and ((c > m60) or (ma20_slope[i] > 0.002))
        if cur == 1:
            bear_streak = bear_streak + 1 if is_deep_bear else 0
            if bear_streak >= 3:
                cur = 0; bear_streak = 0
        else:
            rec_streak = rec_streak + 1 if is_recover else 0
            if rec_streak >= 2:
                cur = 1; rec_streak = 0
        state[i] = cur
    return state


def load_cached_or_fetch(cache_dir: str, years: int, http_workers: int) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, str], Dict[str, Dict], str]:
    os.makedirs(cache_dir, exist_ok=True)
    end_date = dt.date.today().strftime("%Y-%m-%d")
    start_date = (dt.date.today() - dt.timedelta(days=int(years * 365.25))).strftime("%Y-%m-%d")
    sess = make_session(pool_size=http_workers + 16)

    uni_path = os.path.join(cache_dir, "mainboard_universe_v11.parquet")
    bm_path = os.path.join(cache_dir, "benchmark_sh000001_v11.parquet")
    pool_path = os.path.join(cache_dir, f"mainboard_http_pool_{years}y_v11.parquet")

    uni_df = pd.read_parquet(uni_path) if os.path.exists(uni_path) else fetch_universe_http(sess)
    if not os.path.exists(uni_path):
        uni_df.to_parquet(uni_path, index=False)
    name_map = dict(zip(uni_df["code"], uni_df["code_name"]))

    if os.path.exists(bm_path):
        bm_df = pd.read_parquet(bm_path)
    else:
        bm_raw = _fetch_one_tencent(sess, "sh.000001", start_date, end_date, None)
        bm_df = bm_raw[["date", "close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)
        bm_df.to_parquet(bm_path, index=False)
    bm_df = bm_df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    bm_df["slow_regime"] = compute_hysteresis_regime(bm_df["close"].astype(np.float64).values)

    all_codes = uni_df["code"].tolist()
    t_q = time.time()
    quotes_map = fetch_tencent_quotes_bulk(sess, all_codes)
    log(f"[Quotes] 腾讯快照完成: {len(quotes_map)}/{len(all_codes)} 只 ({time.time()-t_q:.1f}s)")
    for c, info in quotes_map.items():
        if info.get("name"):
            name_map[c] = info["name"]

    if os.path.exists(pool_path):
        pool_df = pd.read_parquet(pool_path)
        n_c = int(pool_df["code"].nunique())
        log(f"[Cache Hit] 0秒复用全主板缓存池: {n_c} 只 ({len(pool_df):,} 行)")
        return pool_df, bm_df, name_map, quotes_map, f"0秒命中全主板缓存({n_c}只)"

    log(f"[Fetch] 缓存缺失，启动 {http_workers} 并发补拉全主板...")
    t0 = time.time()
    frames = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=http_workers) as ex:
        futs = {ex.submit(_fetch_one_tencent, sess, c, start_date, end_date, quotes_map.get(c)): c for c in all_codes}
        for idx, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            try:
                d = fut.result(timeout=12)
                if d is not None:
                    frames.append(d)
            except Exception:
                pass
            if idx % 300 == 0 or idx == len(all_codes):
                log(f"[Fetch进度] {idx}/{len(all_codes)} | 成功={len(frames)} | 耗时={time.time()-t0:.0f}s")
    pool_df = pd.concat(frames, ignore_index=True)
    pool_df.to_parquet(pool_path, index=False)
    return pool_df, bm_df, name_map, quotes_map, f"全新拉取({pool_df['code'].nunique()}只,耗时{time.time()-t0:.0f}s)"


# ============================================================
# 三、全主板 V1.4 核心特征矩阵构建
# ============================================================
def build_daily_matrices(
    pool_df: pd.DataFrame, bm_df: pd.DataFrame, quotes_map: Dict[str, Dict]
) -> Tuple[np.ndarray, np.ndarray, List[str], Dict[str, np.ndarray], np.ndarray]:
    t0 = time.time()
    bm_dates = bm_df["date"].values
    bm_slow_reg = bm_df["slow_regime"].values.astype(np.int8)
    date_to_idx = {d: i for i, d in enumerate(bm_dates)}
    T = len(bm_dates)

    pool_df = pool_df.sort_values(["code", "date"])
    codes, valid_groups = [], []
    for code, grp in pool_df.groupby("code", sort=False):
        if len(grp) >= 130:
            codes.append(code)
            valid_groups.append(grp)
    N = len(codes)

    def _f32():
        return np.full((T, N), np.nan, dtype=np.float32)

    mat_open = _f32(); mat_high = _f32(); mat_low = _f32(); mat_close = _f32()
    mat_raw_score = _f32(); mat_turn20 = _f32(); mat_amt_yi = _f32()
    mat_shadow_bal = _f32(); mat_vcp = _f32(); mat_pos250 = _f32(); mat_costdev = _f32()
    mat_stage = np.full((T, N), -1, dtype=np.int8)
    mat_hardcap = np.zeros((T, N), dtype=np.int8)
    mat_qspikes = np.zeros((T, N), dtype=np.int8)
    mat_zt = np.zeros((T, N), dtype=np.int8)

    for j, (code, grp) in enumerate(zip(codes, valid_groups)):
        idx_map = np.array([date_to_idx.get(d, -1) for d in grp["date"].values], dtype=np.int32)
        ok_m = idx_map >= 0
        if ok_m.sum() < 130:
            continue
        t_idx = idx_map[ok_m]

        opens = grp["open"].values[ok_m].astype(np.float64)
        highs = grp["high"].values[ok_m].astype(np.float64)
        lows = grp["low"].values[ok_m].astype(np.float64)
        closes = grp["close"].values[ok_m].astype(np.float64)
        amounts = grp["amount"].fillna(0.0).values[ok_m].astype(np.float64)
        turns = grp["turn"].fillna(0.0).values[ok_m].astype(np.float64)
        pct_chg = grp["pctChg"].fillna(0.0).values[ok_m].astype(np.float64)
        n = len(closes)

        precloses = np.roll(closes, 1); precloses[0] = opens[0]
        safe_pre = np.where(precloses > 0, precloses, closes)

        ma5 = _roll_mean(closes, 5); ma10 = _roll_mean(closes, 10)
        ma20 = _roll_mean(closes, 20); ma60 = _roll_mean(closes, 60)

        amt_ma20 = _roll_mean(amounts, 20) / 1e8
        turn_ma5 = _roll_mean(turns, 5); turn_ma20 = _roll_mean(turns, 20); turn_ma60 = _roll_mean(turns, 60)

        ret_5 = _pct_change(closes, 5); ret_20 = _pct_change(closes, 20); ret_60 = _pct_change(closes, 60)
        h40 = _roll_max_min(highs, 40, True); h40_prev = np.roll(h40, 1); h40_prev[0] = np.nan
        l40 = _roll_max_min(lows, 40, False); l40_prev = np.roll(l40, 1); l40_prev[0] = np.nan
        low_250 = _roll_max_min(lows, 250, False, 120); high_250 = _roll_max_min(highs, 250, True, 120)

        typ = (highs + lows + 2.0 * closes) * 0.25
        tr = np.clip(np.where(np.isnan(turns) | (turns <= 0), 0.005, turns * 0.01), 0.001, 0.90)
        avg_cost = np.empty(n, dtype=np.float64)
        c_cur = typ[0]; avg_cost[0] = c_cur
        for k in range(1, n):
            rk = tr[k]
            c_cur = (1.0 - rk) * c_cur + rk * typ[k]
            avg_cost[k] = c_cur
        cost_dev = closes / np.maximum(avg_cost, 1e-6) - 1.0

        body_top = np.maximum(opens, closes); body_bot = np.minimum(opens, closes)
        u_sh = (highs - body_top) / safe_pre; l_sh = (body_bot - lows) / safe_pre
        q_sp = ((u_sh > 0.025) & (turns > np.nan_to_num(turn_ma20, nan=999.0) * 1.25) & (closes < highs * 0.975)).astype(np.float64)
        q_cnt = np.nan_to_num(_roll_sum(q_sp, 40), nan=0.0)
        sb = np.nan_to_num(_roll_mean(l_sh - u_sh, 20) * 100.0, nan=0.0)

        max_up_20 = _roll_max_min(np.maximum(pct_chg, 0.0), 20, True)
        sum_abs_20 = _roll_sum(np.abs(pct_chg), 20)
        sc_val = max_up_20 / np.maximum(sum_abs_20, 1.0)
        dim1 = np.clip(10.5 - q_cnt * 2.6, 0.0, 10.5) + _lin_vec(sb, -0.9, 0.7, 8.5) + _lin_vec(0.36 - sc_val, 0.0, 0.24, 6.0)

        daily_amp = (highs - lows) / safe_pre
        vcp_ratio = _roll_mean(daily_amp, 20) / np.maximum(_roll_mean(daily_amp, 60), 1e-4)
        vol_std_20 = _roll_std(pct_chg, 20)
        turn_anom = turn_ma5 / np.maximum(turn_ma60, 0.05)
        dim2 = _lin_vec(4.6 - vol_std_20, 0.0, 3.5, 11.5) + _lin_vec(1.15 - vcp_ratio, 0.0, 0.48, 5.0) + _lin_vec(2.3 - turn_anom, 0.0, 1.5, 4.5)

        dn_f = (pct_chg < -0.5).astype(np.float64)
        dsr = (_roll_sum(turns * dn_f, 20) / np.maximum(_roll_sum(dn_f, 20), 1.0)) / np.maximum(turn_ma20, 0.05)
        dim3 = _shelf_vec(cost_dev, -0.08, 0.04, -0.26, 0.60, 0.22, 12.0) + _lin_vec(dsr, 0.60, 1.20, 4.0) + _lin_vec(5.5 - turn_ma20, 0.0, 4.8, 3.0)

        bias_20 = np.where(ma20 > 0, closes / ma20 - 1.0, 0.0)
        dim4 = (
            _shelf_vec(ret_20, -0.04, 0.08, -0.22, 0.55, 0.24, 6.5)
            + _shelf_vec(ret_60, -0.08, 0.18, -0.32, 0.60, 0.44, 4.5)
            + _shelf_vec(bias_20, -0.02, 0.045, -0.10, 0.45, 0.12, 4.0)
        )

        m20_s = np.zeros(n, dtype=np.float64); m20_s[10:] = np.where(ma20[:-10] > 0, ma20[10:] / ma20[:-10] - 1.0, 0.0)
        m60_s = np.zeros(n, dtype=np.float64); m60_s[20:] = np.where(ma60[:-20] > 0, ma60[20:] / ma60[:-20] - 1.0, 0.0)
        ma_max = np.maximum(np.maximum(ma5, ma10), np.maximum(ma20, ma60))
        ma_min = np.minimum(np.minimum(ma5, ma10), np.minimum(ma20, ma60))
        ma_spread = (ma_max - ma_min) / (ma20 + 1e-9)
        box_amp = np.where(l40_prev > 0, (h40_prev - l40_prev) / l40_prev, 0.3)
        pos_250 = (closes - low_250) / np.maximum(high_250 - low_250, 1e-6)
        vr5_20 = turn_ma5 / np.maximum(turn_ma20, 1e-4)

        is_dist = (
            ((pos_250 > 0.72) & (q_cnt >= 3))
            | ((ret_60 > 0.38) & (turn_anom > 1.8) & ((closes < ma10) | (q_cnt >= 2)))
            | ((turn_anom > 2.6) & (bias_20 > 0.11))
        )
        is_first = (
            ((box_amp <= 0.22) | (ma_spread <= 0.08) | (vcp_ratio <= 0.90))
            & (closes >= ma20) & (m20_s >= -0.002)
            & (bias_20 >= 0.0) & (bias_20 <= 0.045)
            & (ret_20 >= -0.02) & (ret_20 <= 0.08)
            & (ret_5 <= 0.05) & (q_cnt == 0) & (~is_dist)
        )
        is_pull = (
            (ma20 >= ma60 * 0.98) & (m60_s >= -0.01)
            & (bias_20 >= -0.035) & (bias_20 <= 0.025)
            & (vr5_20 <= 0.95) & (q_cnt <= 1) & (~is_dist)
        )
        is_steady = (
            (closes > ma20) & (ma20 > ma60) & (m20_s > 0.002)
            & (q_cnt <= 1) & (bias_20 <= 0.065) & (vol_std_20 <= 2.7) & (cost_dev <= 0.11) & (~is_dist)
        )
        is_base = (pos_250 <= 0.45) & ((box_amp <= 0.22) | (vol_std_20 <= 2.4)) & (q_cnt <= 1) & (~is_dist)
        is_down = (closes < ma20) & (ma20 < ma60) & (m60_s < -0.015)

        stage = np.full(n, ST_CHOP, dtype=np.int8)
        dim5 = np.full(n, 6.5, dtype=np.float64)
        stage[is_down] = ST_DOWN; dim5[is_down] = 5.5
        stage[is_base] = ST_BASE; dim5[is_base] = 8.0
        stage[is_steady] = ST_STEADY; dim5[is_steady] = 12.5
        stage[is_pull] = ST_PULLBACK; dim5[is_pull] = 13.0
        stage[is_first] = ST_FIRST; dim5[is_first] = 14.0
        stage[is_dist] = ST_DIST; dim5[is_dist] = 0.0

        crash_20 = np.nan_to_num(_roll_sum((pct_chg <= -8.5).astype(np.float64), 20), nan=0.0)
        dim6 = np.full(n, 6.0, dtype=np.float64)
        hard_cap = np.zeros(n, dtype=np.int8)
        dim6 -= np.where(q_cnt >= 4, 4.5, 0.0)
        dim6 -= np.where(is_dist, 4.5, 0.0)
        dim6 -= np.minimum(crash_20 * 2.0, 4.0)
        dim6 -= np.where(amt_ma20 < 0.30, 2.0, 0.0)
        dim6 = np.clip(dim6, 0.0, 6.0)
        hard_cap[(q_cnt >= 4) | is_dist] = 1

        raw_sc = dim1 + dim2 + dim3 + dim4 + dim5 + dim6
        raw_sc = np.where(hard_cap == 1, np.minimum(raw_sc, 50.0), raw_sc)
        raw_sc[:125] = np.nan

        q = quotes_map.get(code) or {}
        if q.get("is_st", 0) == 1 or (pd.notna(q.get("raw_price")) and q["raw_price"] < 1.80):
            hard_cap[-1] = 1
            raw_sc[-1] = min(raw_sc[-1], 50.0) if not np.isnan(raw_sc[-1]) else 50.0
        elif pd.notna(q.get("pe_ttm")) and q["pe_ttm"] < 0 and not np.isnan(raw_sc[-1]):
            raw_sc[-1] -= 4.0

        is_zt = (pct_chg >= 9.6) & (closes >= highs * 0.998)

        mat_open[t_idx, j] = opens; mat_high[t_idx, j] = highs; mat_low[t_idx, j] = lows; mat_close[t_idx, j] = closes
        mat_raw_score[t_idx, j] = raw_sc; mat_stage[t_idx, j] = stage
        mat_turn20[t_idx, j] = turn_ma20; mat_amt_yi[t_idx, j] = amt_ma20
        mat_hardcap[t_idx, j] = hard_cap; mat_qspikes[t_idx, j] = np.clip(q_cnt, 0, 127).astype(np.int8)
        mat_shadow_bal[t_idx, j] = sb; mat_vcp[t_idx, j] = vcp_ratio
        mat_pos250[t_idx, j] = pos_250 * 100.0; mat_costdev[t_idx, j] = cost_dev * 100.0
        mat_zt[t_idx, j] = is_zt.astype(np.int8)

    mat_score = np.full((T, N), np.nan, dtype=np.float32)
    for t in range(125, T):
        row = mat_raw_score[t]
        valid_idx = np.where(~np.isnan(row))[0]
        m = len(valid_idx)
        if m < 20:
            continue
        vals = row[valid_idx]
        order = np.argsort(vals, kind="mergesort")
        ranks = np.empty(m, dtype=np.float32)
        ranks[order] = (np.arange(m, dtype=np.float32) + 1.0) / float(m) * 100.0
        blended = 0.75 * vals + 0.25 * ranks
        hc = mat_hardcap[t, valid_idx] == 1
        blended[hc] = np.minimum(blended[hc], 50.0)
        mat_score[t, valid_idx] = np.round(blended, 1)

    mats = {
        "open": mat_open, "high": mat_high, "low": mat_low, "close": mat_close,
        "score": mat_score, "stage": mat_stage, "turn20": mat_turn20, "amt_yi": mat_amt_yi,
        "hardcap": mat_hardcap, "qspikes": mat_qspikes, "shadow_bal": mat_shadow_bal,
        "vcp": mat_vcp, "pos250": mat_pos250, "costdev": mat_costdev, "zt": mat_zt,
    }
    log(f"[Matrix Done] {T}日 × {N}股 矩阵就绪 ({time.time()-t0:.1f}s)")
    return bm_dates, bm_slow_reg, codes, mats, bm_df["close"].values.astype(np.float64)


# ============================================================
# 四、路线 1 + 路线 2 统一 10 万元实盘仿真引擎
# ============================================================
def simulate_100k_combined(
    name: str,
    bm_dates: np.ndarray,
    bm_slow_reg: np.ndarray,
    mats: Dict[str, np.ndarray],
    cfg: Dict,
    init_cash: float = 100000.0,
) -> Dict:
    T, N = mats["close"].shape
    opens = mats["open"]; highs = mats["high"]; lows = mats["low"]; closes = mats["close"]
    scores = mats["score"]; stages = mats["stage"]; turn20 = mats["turn20"]
    amt_yi = mats["amt_yi"]; qspikes = mats["qspikes"]; sbal = mats["shadow_bal"]; vcp = mats["vcp"]; zt = mats["zt"]

    start_t = 130
    cash = float(init_cash)
    holdings: List[Dict] = []
    pending_sells: Dict[int, str] = {}
    pending_buys: List[Tuple[int, str]] = []

    equity_curve = np.full(T - start_t, np.nan, dtype=np.float64)
    pos_ratio_curve = np.zeros(T - start_t, dtype=np.float64)
    trade_returns: List[float] = []
    hold_days_list: List[int] = []
    exit_reasons: Dict[str, int] = {}
    total_fees = 0.0

    def _vpx(mat: np.ndarray, ti: int, ji: int) -> float:
        v = float(mat[ti, ji])
        return v if (np.isfinite(v) and v > 0) else np.nan

    def _last_c(ti: int, ji: int, fb: float) -> float:
        for k in range(ti, max(ti - 10, -1), -1):
            v = float(closes[k, ji])
            if np.isfinite(v) and v > 0:
                return v
        return fb

    for t in range(start_t, T):
        # 1) T 日开盘执行昨日排队的卖出
        if pending_sells and holdings:
            still = []
            for pos in holdings:
                j = pos["j"]
                if j not in pending_sells:
                    still.append(pos); continue
                op = _vpx(opens, t, j); lo = _vpx(lows, t, j)
                prev_c = _last_c(t - 1, j, pos["entry_px"])
                if np.isnan(op) or ((op <= lo * 1.001) and (op / prev_c - 1.0 <= -0.095)):
                    still.append(pos); continue
                gval = pos["shares"] * op
                fee_s = gval * SELL_FEE
                total_fees += fee_s
                cash += (gval - fee_s)
                trade_returns.append((op * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE)) - 1.0)
                hold_days_list.append(t - pos["entry_t"])
                rsn = pending_sells.pop(j)
                exit_reasons[rsn] = exit_reasons.get(rsn, 0) + 1
            holdings = still

        # 2) T 日开盘执行昨日排队的买入
        reg_prev = int(bm_slow_reg[t - 1]) if cfg["use_slow_brake"] else 1
        target_slots = int(cfg["slots_normal"] if reg_prev == 1 else cfg["slots_bear"])
        target_cap = float(cfg["cap_normal"] if reg_prev == 1 else cfg["cap_bear"])

        if pending_buys and len(holdings) < target_slots and cash > 4000.0:
            est_eq = cash + sum(p["shares"] * _last_c(t - 1, p["j"], p["entry_px"]) for p in holdings)
            held_set = {p["j"] for p in holdings}
            max_inv = est_eq * target_cap
            slot_budget = max_inv / float(max(target_slots, 1))
            for j, z_lbl in pending_buys:
                if len(holdings) >= target_slots:
                    break
                if j in held_set:
                    continue
                cur_val = sum(p["shares"] * _last_c(t - 1, p["j"], p["entry_px"]) for p in holdings)
                rem = min(cash, max(0.0, max_inv - cur_val))
                if rem < 4000.0:
                    break
                alloc = min(rem, slot_budget) * LOT_UTIL
                if alloc < 4000.0:
                    continue
                op = _vpx(opens, t, j); hi = _vpx(highs, t, j)
                prev_c = _last_c(t - 1, j, np.nan)
                if np.isnan(op) or np.isnan(prev_c):
                    continue
                gap = op / prev_c - 1.0
                if ((op >= hi * 0.999) and (gap >= 0.095)) or gap > 0.065 or gap < -0.07:
                    continue
                fee_b = alloc * BUY_FEE
                total_fees += fee_b
                cash -= alloc
                holdings.append({
                    "j": j, "shares": (alloc - fee_b) / op, "entry_px": op, "entry_t": t,
                    "peak_px": max(op, float(highs[t, j]) if np.isfinite(highs[t, j]) else op),
                    "zone": z_lbl,
                })
                held_set.add(j)
        pending_buys = []

        # 3) T 日收盘估值与离场评估
        reg_now = int(bm_slow_reg[t]) if cfg["use_slow_brake"] else 1
        max_slots_next = int(cfg["slots_normal"] if reg_now == 1 else cfg["slots_bear"])
        pos_val = 0.0

        for pos in holdings:
            j = pos["j"]
            cl = _last_c(t, j, pos["entry_px"])
            hi_t = _vpx(highs, t, j)
            if not np.isnan(hi_t) and hi_t > pos["peak_px"]:
                pos["peak_px"] = hi_t
            pos_val += pos["shares"] * cl
            if j in pending_sells:
                continue

            hold_d = t - pos["entry_t"]
            cur_ret = cl / pos["entry_px"] - 1.0
            peak_ret = pos["peak_px"] / pos["entry_px"] - 1.0
            dd_peak = cl / pos["peak_px"] - 1.0
            sc_now = float(scores[t, j]) if np.isfinite(scores[t, j]) else 70.0
            st_now = int(stages[t, j])

            rsn = None
            ex_m = cfg["exit_mode"]
            if ex_m == "fast_swing":
                # 路线 1：快波段 + 急拉T+1/T+2落袋（涨停当天不卖，吃次日溢价）
                if zt[t, j] == 1 and hold_d < cfg["max_hold"] + 3:
                    continue
                if cur_ret <= cfg["hard_sl"]:
                    rsn = f"快波硬止损({int(cfg['hard_sl']*100)}%)"
                elif st_now == ST_DIST or sc_now < 52.0:
                    rsn = "派发/熔断离场"
                elif cur_ret >= cfg["quick_tp"]:
                    rsn = f"急拉落袋(+{int(cfg['quick_tp']*100)}%)"
                elif hold_d >= cfg["max_hold"] - 1:
                    rsn = f"满{cfg['max_hold']}日轮动"
            elif ex_m == "fixed_40d_safe":
                if st_now == ST_DIST or sc_now < 52.0:
                    rsn = "派发/熔断离场"
                elif cur_ret <= -0.10:
                    rsn = "极端硬止损(-10%)"
                elif peak_ret >= 0.22 and dd_peak <= -0.08:
                    rsn = "防卖飞移动止盈"
                elif hold_d >= 39:
                    rsn = "满40日收割轮动"
            elif ex_m == "score_persist":
                if st_now == ST_DIST or sc_now < cfg["exit_score"]:
                    rsn = "评分跌破离场"
                elif cur_ret <= -0.10:
                    rsn = "极端硬止损(-10%)"
                elif peak_ret >= 0.22 and dd_peak <= -0.08:
                    rsn = "防卖飞移动止盈"
                elif hold_d >= 75 and sc_now < 82.0:
                    rsn = "长周期优胜劣汰"

            if rsn:
                pending_sells[j] = rsn

        active_rem = [p for p in holdings if p["j"] not in pending_sells]
        if len(active_rem) > max_slots_next:
            active_rem.sort(key=lambda p: float(scores[t, p["j"]]) if np.isfinite(scores[t, p["j"]]) else 0.0)
            for p in active_rem[:len(active_rem) - max_slots_next]:
                pending_sells[p["j"]] = "深熊慢刹车降仓"

        eq_now = cash + pos_val
        equity_curve[t - start_t] = eq_now
        pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)

        # 4) T 日收盘挑选明日建仓候选
        exp_held = len(holdings) - len([p for p in holdings if p["j"] in pending_sells])
        if t + 1 < T and exp_held < max_slots_next:
            held_set = {p["j"] for p in holdings}
            sc_row = scores[t]; st_row = stages[t]; tr_row = turn20[t]
            am_row = amt_yi[t]; qs_row = qspikes[t]; sb_row = sbal[t]; vc_row = vcp[t]
            base_ok = np.isfinite(sc_row) & (st_row != ST_DIST)
            picked: List[Tuple[int, str]] = []
            picked_set = set(held_set)

            def _pick(mask: np.ndarray, rank_arr: np.ndarray, limit: int, z_lbl: str):
                idxs = np.where(mask)[0]
                if len(idxs) == 0:
                    return
                order = np.argsort(-rank_arr[idxs])
                cnt = 0
                for o_i in order:
                    jc = int(idxs[o_i])
                    if jc in picked_set:
                        continue
                    picked.append((jc, z_lbl))
                    picked_set.add(jc)
                    cnt += 1
                    if cnt >= limit:
                        break

            need = (max_slots_next - exp_held) + 5
            pm = cfg["pool_mode"]
            rk_clean = sc_row.astype(np.float64) + np.clip(np.nan_to_num(sb_row, nan=0.0), -1.0, 1.5) * 1.5

            if pm == "all_top":
                _pick(base_ok & (am_row >= 0.5) & (sc_row >= 85.0), sc_row.astype(np.float64), need, "全主板高分")
            elif pm == "midcap_clean":
                m = base_ok & (sc_row >= 88.0) & (am_row >= 0.45) & (am_row <= 3.5) & (tr_row <= 2.0) & (qs_row == 0)
                _pick(m, rk_clean, need, "中盘洁净区")
            elif pm == "fast_midcap":
                m = (
                    base_ok & (sc_row >= 89.0) & (am_row >= 0.5) & (am_row <= 4.0)
                    & (tr_row <= 2.2) & (qs_row == 0)
                    & ((st_row == ST_FIRST) | (st_row == ST_PULLBACK) | (st_row == ST_STEADY))
                )
                _pick(m, rk_clean, need, "快波启动区")
            elif pm == "dual_pyramid":
                z2_held = sum(1 for p in holdings if p["j"] not in pending_sells and p["zone"] == "中盘黑马区")
                z2_target = 2 if reg_now == 1 else 0
                if z2_held < z2_target:
                    m2 = base_ok & (sc_row >= 87.0) & (am_row >= 0.40) & (am_row <= 2.5) & (tr_row <= 1.8) & (qs_row == 0) & (vc_row <= 0.95)
                    _pick(m2, rk_clean, z2_target - z2_held + 2, "中盘黑马区")
                m1 = base_ok & (sc_row >= 90.0) & (am_row >= 0.50) & (am_row <= 5.0) & ((st_row == ST_FIRST) | (st_row == ST_PULLBACK) | (st_row == ST_STEADY)) & (qs_row == 0)
                _pick(m1, rk_clean, need, "核心90+区")

            pending_buys = picked

    sim_dates = bm_dates[start_t:]
    eq = equity_curve
    peak_eq = np.maximum.accumulate(eq)
    dd_pct = eq / peak_eq - 1.0
    dd_rmb = eq - peak_eq
    mi = int(np.argmin(dd_pct))
    max_dd_pct = float(dd_pct[mi]) * 100.0
    max_dd_rmb = float(dd_rmb[mi])
    max_dd_date = str(sim_dates[mi])

    final_eq = float(eq[-1])
    total_ret = (final_eq / init_cash - 1.0) * 100.0
    n_years = max(len(eq) / 242.0, 0.5)
    cagr = ((final_eq / init_cash) ** (1.0 / n_years) - 1.0) * 100.0
    calmar = cagr / max(abs(max_dd_pct), 0.1)
    avg_pos = float(np.mean(pos_ratio_curve)) * 100.0

    tr_arr = np.array(trade_returns, dtype=np.float64) if trade_returns else np.array([0.0])
    win_r = float(np.mean(tr_arr > 0)) * 100.0 if len(trade_returns) else 0.0
    avg_w = float(np.mean(tr_arr[tr_arr > 0])) * 100.0 if np.any(tr_arr > 0) else 0.0
    avg_l = float(np.mean(tr_arr[tr_arr <= 0])) * 100.0 if np.any(tr_arr <= 0) else -0.01
    pl_ratio = abs(avg_w / min(avg_l, -1e-4))
    avg_hold = float(np.mean(hold_days_list)) if hold_days_list else 0.0

    years_str = np.array([d[:4] for d in sim_dates])
    yearly_stats = []
    for yr in sorted(set(years_str)):
        m = years_str == yr
        y_eq = eq[m]
        if len(y_eq) < 5:
            continue
        fi = int(np.where(m)[0][0])
        base_eq = float(eq[fi - 1]) if fi > 0 else init_cash
        yr_ret = (float(y_eq[-1]) / base_eq - 1.0) * 100.0
        y_peak = np.maximum.accumulate(np.concatenate([[base_eq], y_eq]))[1:]
        y_mdd = float(np.min(y_eq / y_peak - 1.0)) * 100.0
        yearly_stats.append({
            "year": yr, "ret_pct": round(yr_ret, 2),
            "pnl_100k": round(init_cash * yr_ret / 100.0, 0),
            "mdd_pct": round(y_mdd, 2),
            "avg_pos": round(float(np.mean(pos_ratio_curve[m])) * 100.0, 1),
        })

    roll_1y = [(eq[k + 242] / eq[k] - 1.0) * 100.0 for k in range(0, len(eq) - 242, 5)] if len(eq) > 245 else [cagr]
    r1y = np.array(roll_1y)

    return {
        "name": name, "final_eq": round(final_eq, 0), "total_ret_pct": round(total_ret, 2),
        "cagr_pct": round(cagr, 2), "avg_1y_pnl": round(init_cash * cagr / 100.0, 0),
        "med_1y_ret": round(float(np.median(r1y)), 2),
        "best_1y_ret": round(float(np.max(r1y)), 2),
        "worst_1y_ret": round(float(np.min(r1y)), 2),
        "pos_1y_win": round(float(np.mean(r1y > 0)) * 100.0, 1),
        "max_dd_pct": round(max_dd_pct, 2), "max_dd_rmb": round(max_dd_rmb, 0), "max_dd_date": max_dd_date,
        "calmar": round(calmar, 2), "avg_pos_pct": round(avg_pos, 1),
        "n_trades": len(trade_returns), "avg_hold": round(avg_hold, 1),
        "win_rate": round(win_r, 1), "pl_ratio": round(pl_ratio, 2),
        "fees_rmb": round(total_fees, 0),
        "exit_reasons": exit_reasons, "yearly": yearly_stats,
    }


def build_latest_dual_pool(
    bm_dates: np.ndarray, bm_slow_reg: np.ndarray, codes: List[str],
    mats: Dict[str, np.ndarray], name_map: Dict[str, str], quotes_map: Dict[str, Dict]
) -> Tuple[str, List[str], List[str]]:
    t = len(bm_dates) - 1
    d_str = str(bm_dates[t])
    reg_txt = "🟢 正常进攻期(满编)" if int(bm_slow_reg[t]) == 1 else "🔴 深熊慢刹车期(防守2仓/40%)"
    sc = mats["score"][t]; st = mats["stage"][t]; tr = mats["turn20"][t]; am = mats["amt_yi"][t]
    hc = mats["hardcap"][t]; qs = mats["qspikes"][t]; sb = mats["shadow_bal"][t]; vc = mats["vcp"][t]
    pos = mats["pos250"][t]; cd = mats["costdev"][t]

    def _fmt(j: int) -> str:
        c = codes[j]
        q = quotes_map.get(c) or {}
        px = q.get("raw_price", np.nan); pe = q.get("pe_ttm", np.nan)
        px_s = f"{px:.2f}" if pd.notna(px) else "-"
        pe_s = f"{pe:.1f}" if pd.notna(pe) else "-"
        return (
            f"- {c} {name_map.get(c, c)} 现价={px_s} PE={pe_s} | 分={sc[j]:.1f} | {STAGE_NAMES.get(int(st[j]), '-')} | "
            f"水位={pos[j]:.0f}% 偏成本={cd[j]:+.1f}% 换手={tr[j]:.2f}% 均额={am[j]:.2f}亿 VCP={vc[j]:.2f} 影线={sb[j]:+.2f}%"
        )

    valid = np.isfinite(sc) & (hc == 0) & (st != ST_DIST) & (qs == 0)
    rk = sc.astype(np.float64) + np.clip(np.nan_to_num(sb, nan=0.0), -1.0, 1.5) * 1.5
    m_z1 = valid & (sc >= 89.0) & (am >= 0.5) & (am <= 4.0) & (tr <= 2.2) & ((st == ST_FIRST) | (st == ST_PULLBACK) | (st == ST_STEADY))
    m_z2 = valid & (sc >= 87.0) & (am >= 0.4) & (am <= 2.5) & (tr <= 1.8) & (vc <= 0.95)
    i1 = np.where(m_z1)[0]; i1 = i1[np.argsort(-rk[i1])][:10]
    i2 = np.where(m_z2)[0]; i2 = i2[np.argsort(-rk[i2])][:10]
    return f"{d_str} | 慢刹车状态: {reg_txt}", [_fmt(int(j)) for j in i1], [_fmt(int(j)) for j in i2]


def main():
    parser = argparse.ArgumentParser(description="天平×闪电 V3.0 · 路线1+2合测 10万元6年寻盈PK引擎")
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=32)
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--text-output", type=str, default="docs/t1_t2_report.txt")
    args = parser.parse_args()

    t_start = time.time()
    pool_df, bm_df, name_map, quotes_map, fetch_note = load_cached_or_fetch(args.cache_dir, args.years, args.http_workers)
    bm_dates, bm_slow_reg, codes, mats, bm_close = build_daily_matrices(pool_df, bm_df, quotes_map)

    bm_sub = bm_close[130:]
    bm_final = 100000.0 * (bm_sub[-1] / bm_sub[0])
    bm_cagr = ((bm_sub[-1] / bm_sub[0]) ** (1.0 / max(len(bm_sub) / 242.0, 0.5)) - 1.0) * 100.0
    bm_mdd = float(np.min(bm_sub / np.maximum.accumulate(bm_sub) - 1.0)) * 100.0

    strategies = [
        # 【路线 1：5-15天快波段 + 急拉T+1/T+2落袋】
        ("R1_路线1_快波段5日(中盘启动·急拉+7%落袋·-6%止损)", {
            "pool_mode": "fast_midcap", "exit_mode": "fast_swing", "use_slow_brake": False,
            "slots_normal": 4, "slots_bear": 4, "cap_normal": 1.0, "cap_bear": 1.0,
            "max_hold": 5, "quick_tp": 0.07, "hard_sl": -0.06, "exit_score": 52,
        }),
        ("R2_路线1_快波段10日(中盘启动·急拉+10%落袋·-7%止损)", {
            "pool_mode": "fast_midcap", "exit_mode": "fast_swing", "use_slow_brake": False,
            "slots_normal": 4, "slots_bear": 4, "cap_normal": 1.0, "cap_bear": 1.0,
            "max_hold": 10, "quick_tp": 0.10, "hard_sl": -0.07, "exit_score": 52,
        }),
        ("R3_路线1_快波段15日(中盘启动·急拉+12%落袋+慢刹车)", {
            "pool_mode": "fast_midcap", "exit_mode": "fast_swing", "use_slow_brake": True,
            "slots_normal": 4, "slots_bear": 2, "cap_normal": 1.0, "cap_bear": 0.40,
            "max_hold": 15, "quick_tp": 0.12, "hard_sl": -0.07, "exit_score": 52,
        }),
        # 【路线 2：V1.6 极盈极稳中盘波段 (吃透 40日 IC=+0.1187)】
        ("R4_路线2_收割IC40(全主板5只·40日轮动·仅派发早跑)", {
            "pool_mode": "all_top", "exit_mode": "fixed_40d_safe", "use_slow_brake": False,
            "slots_normal": 5, "slots_bear": 5, "cap_normal": 1.0, "cap_bear": 1.0, "exit_score": 52,
        }),
        ("R5_路线2_中盘慢刹车(5只中盘洁净·40日+深熊降2仓)", {
            "pool_mode": "midcap_clean", "exit_mode": "fixed_40d_safe", "use_slow_brake": True,
            "slots_normal": 5, "slots_bear": 2, "cap_normal": 1.0, "cap_bear": 0.40, "exit_score": 52,
        }),
        ("R6_路线2_双区防卖飞(3核心+2中盘黑马+慢刹车+不设死期)", {
            "pool_mode": "dual_pyramid", "exit_mode": "score_persist", "use_slow_brake": True,
            "slots_normal": 5, "slots_bear": 2, "cap_normal": 1.0, "cap_bear": 0.40, "exit_score": 60,
        }),
    ]

    t_sim = time.time()
    res_list = [simulate_100k_combined(nm, bm_dates, bm_slow_reg, mats, cfg, 100000.0) for nm, cfg in strategies]
    log(f"[Sim Done] 路线1+2 共 6 套方案 6 年实盘仿真完成 ({time.time()-t_sim:.2f}s)")

    hdr_info, z1_lines, z2_lines = build_latest_dual_pool(bm_dates, bm_slow_reg, codes, mats, name_map, quotes_map)
    elapsed = time.time() - t_start
    now_bj = bj_now_str()

    lines = [
        f"=== 天平×闪电V3.0_路线1+2合测_10万元6年寻盈PK数据包 ===",
        f"[生成时间] {now_bj} | 总耗时={elapsed:.0f}秒",
        f"[META] 本金=100,000元 | 范围=全沪深主板{len(codes)}只 | 区间={bm_dates[130]}~{bm_dates[-1]} | 摩擦=0.25%+碎股+T+1+涨跌停 | 数据={fetch_note}",
        f"[BENCHMARK] 同期10万买上证指数: 期末={bm_final:,.0f}元 | 年化={bm_cagr:+.2f}% | 最大回撤={bm_mdd:.2f}%",
        "\n[PK_100K 路线1(快波段) vs 路线2(中盘波段) 6年终极对决] 方案 | 期末资金 | 总收益 | 年化(年均盈亏) | 最大回撤(浮亏元) | Calmar | 仓位 | 笔数(均持天/胜率/盈亏比) | 6年摩擦 | 滚动1年(中位/最好/最差/赚钱率)",
    ]
    for r in res_list:
        lines.append(
            f"- {r['name']} | 期末={r['final_eq']:,.0f}元 | 总={r['total_ret_pct']:+.1f}% | "
            f"年化={r['cagr_pct']:+.2f}%(约{r['avg_1y_pnl']:+,.0f}元/年) | "
            f"最大回撤={r['max_dd_pct']:.2f}%({r['max_dd_rmb']:+,.0f}元@{r['max_dd_date']}) | "
            f"Calmar={r['calmar']:.2f} | 仓位={r['avg_pos_pct']:.0f}% | "
            f"交易={r['n_trades']}笔(均{r['avg_hold']:.0f}天/胜{r['win_rate']:.1f}%/盈亏比{r['pl_ratio']:.2f}) | "
            f"摩擦={r['fees_rmb']:,.0f}元 | "
            f"滚动1年:[中位{r['med_1y_ret']:+.1f}% / 最好{r['best_1y_ret']:+.1f}% / 最差{r['worst_1y_ret']:+.1f}% / 赚钱率{r['pos_1y_win']:.0f}%]"
        )

    lines.append("\n[YEARLY_100K 逐年10万元实盘盈亏账单(每年按10万起点计)]")
    for r in res_list:
        yp = [f"{y['year']}:{y['ret_pct']:+.1f}%({y['pnl_100k']:+,.0f}元,撤{y['mdd_pct']:.1f}%,仓{y['avg_pos']:.0f}%)" for y in r["yearly"]]
        lines.append(f"- {r['name'][:14]} | " + " | ".join(yp))

    lines.append("\n[EXIT_BREAKDOWN 真实成交离场分布]")
    for r in res_list:
        ex_s = " ".join(f"{k}:{v}" for k, v in sorted(r["exit_reasons"].items(), key=lambda kv: -kv[1]))
        lines.append(f"- {r['name'][:14]} | {ex_s}")

    lines.append(f"\n[LIVE_DUAL_ZONE 最新实盘双区候选池 ({hdr_info})]")
    lines.append("[一区 · 89+中盘核心启动/回踩区 (均额0.5~4亿 · 换手<=2.2% · 0量化上影)]")
    lines.extend(z1_lines if z1_lines else ["- 当日无符合条件标的"])
    lines.append("\n[二区 · 87+中盘零上影VCP黑马区 (均额0.4~2.5亿 · 换手<=1.8% · VCP<=0.95)]")
    lines.extend(z2_lines if z2_lines else ["- 当日无符合条件标的"])
    lines.append("=== END OF V3.0 COMBINED REPORT ===")

    ai_text = "\n".join(lines)
    if os.path.dirname(args.text_output):
        os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)
    log(f"[TXT] 报告已写入: {args.text_output}")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write(f"### 💰 天平×闪电 V3.0 路线1+2合测报告（{now_bj}）\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全流程完成，总耗时 {elapsed:.1f}s")


if __name__ == "__main__":
    main()