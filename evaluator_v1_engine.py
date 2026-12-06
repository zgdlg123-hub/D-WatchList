#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
天平 V1.5 · 10万元实盘资金曲线仿真与「极盈极稳」五方案PK引擎 (纯TXT极速版)
- 直接复用全主板 3,190 只 × 6 年缓存 (.cache_evaluator_v11)，0秒复用、约40-60秒出全主板6年逐年真账
- 严格模拟 A 股实盘约束（零未来函数）：
    * T 日收盘算分与触发离场信号 -> T+1 日开盘执行买卖
    * 强制 T+1 限制（当日买不可当日卖）
    * 强制拦截一字涨停买不进、开盘高开 > +7% 不追买、一字跌停卖不出（被迫续持至开板）、停牌锁定
    * 真实双边摩擦：买入扣 0.10%（佣金+滑点），卖出扣 0.15%（佣金+印花税+滑点），合计 0.25%
    * 10 万实盘碎股资金损耗：单笔建仓按目标槽位 97% 投入，模拟 100 股整手下单留存零钱
- 同台 PK 5 套 10 万元实盘方案：
    S1 [基准裸跑对照]：V1.4 Top3 满仓轮动，拿满 20 天，无择时、无止损
    S2 [极稳核心区]  ：牛熊三档仓位(多头3仓/震荡2仓/空头空仓) + 90分+核心启动/回踩 + 硬止损-7% + 移动防卖飞
    S3 [双区极盈主战]：核心区(90+稳健启动) + 活跃弹性区(84+且换手1.2%~4.5%) + 牛熊仓位 + 止损/防卖飞/15日换死鱼
    S4 [高弹性进取]  ：多头3仓专注活跃启动股(86+且换手1.2%~5.0%) + 空头空仓 + 放宽移动止盈吃大肉
    S5 [三区留底仓]  ：多头4仓双区 / 震荡2仓核心 / 空头留1仓25%(92+极品防守)，验证空头该不该留底仓
"""

import argparse
import concurrent.futures
import datetime as dt
import os
import random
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
SELL_FEE = 0.0015    # 卖出佣金 + 印花税 + 滑点 0.15%
LOT_UTIL = 0.97      # 模拟 10 万资金按 100 股整手买入的零钱损耗

# 阶段编码常量（与 V1.4 严格 1:1 一致）
ST_DIST = 0       # 高位派发警示
ST_FIRST = 1      # 第一步启动
ST_PULLBACK = 2   # 中继缩量回踩
ST_STEADY = 3     # 低波稳步主升
ST_BASE = 4       # 低位缩量蓄势
ST_DOWN = 5       # 超跌/下降通道
ST_CHOP = 6       # 震荡整理

STAGE_NAMES = {
    ST_DIST: "高位派发警示",
    ST_FIRST: "第一步启动",
    ST_PULLBACK: "中继缩量回踩",
    ST_STEADY: "低波稳步主升",
    ST_BASE: "低位缩量蓄势",
    ST_DOWN: "超跌/下降通道",
    ST_CHOP: "震荡整理",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Connection": "keep-alive",
}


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


def to_em_secid(code: str) -> str:
    mkt, num = code.split(".")
    return f"{'1' if mkt == 'sh' else '0'}.{num}"


# ============================================================
# 一、纯 NumPy 向量化滚动算子（与 V1.4 100% 数值一致）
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
    val: np.ndarray,
    sweet_lo: float,
    sweet_hi: float,
    deep_lo: float,
    deep_floor_ratio: float,
    high_zero: float,
    max_pts: float,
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
# 二、缓存读取 + 实时快照补全（若无缓存自动拉取）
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
                    "name": name,
                    "raw_price": _f(3),
                    "pe_ttm": _f(39),
                    "float_mv_yi": _f(44),
                    "pb_mrq": _f(46),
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


def load_cached_or_fetch(cache_dir: str, years: int, http_workers: int) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, str], Dict[str, Dict], str]:
    os.makedirs(cache_dir, exist_ok=True)
    end_date = dt.date.today().strftime("%Y-%m-%d")
    start_date = (dt.date.today() - dt.timedelta(days=int(years * 365.25))).strftime("%Y-%m-%d")
    sess = make_session(pool_size=http_workers + 16)

    uni_path = os.path.join(cache_dir, "mainboard_universe_v11.parquet")
    bm_path = os.path.join(cache_dir, "benchmark_sh000001_v11.parquet")
    pool_path = os.path.join(cache_dir, f"mainboard_http_pool_{years}y_v11.parquet")

    if os.path.exists(uni_path):
        uni_df = pd.read_parquet(uni_path)
    else:
        uni_df = fetch_universe_http(sess)
        uni_df.to_parquet(uni_path, index=False)
    name_map = dict(zip(uni_df["code"], uni_df["code_name"]))

    if os.path.exists(bm_path):
        bm_df = pd.read_parquet(bm_path)
    else:
        bm_raw = _fetch_one_tencent(sess, "sh.000001", start_date, end_date, None)
        bm_raw = bm_raw.sort_values("date").drop_duplicates("date").reset_index(drop=True)
        bm_df = bm_raw[["date", "close"]].copy()
        bm_df.to_parquet(bm_path, index=False)

    # 统一补算上证指数多空体制三档 (2=多头进攻, 1=震荡防守, 0=空头冰点)
    bm_df = bm_df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    bm_c = bm_df["close"].astype(np.float64).values
    bm_ma20 = _roll_mean(bm_c, 20)
    bm_ma60 = _roll_mean(bm_c, 60)
    bm_ma20_slope = np.zeros_like(bm_ma20)
    bm_ma20_slope[5:] = np.where(bm_ma20[:-5] > 0, bm_ma20[5:] / bm_ma20[:-5] - 1.0, 0.0)
    bm_regime = np.ones(len(bm_df), dtype=np.int8)  # 默认 1=震荡
    bull_m = (bm_c >= bm_ma60) & (bm_ma20 >= bm_ma60 * 0.99)
    bear_m = (bm_c < bm_ma60) & ((bm_ma20 < bm_ma60) | (bm_ma20_slope < -0.005))
    bm_regime[bull_m] = 2
    bm_regime[bear_m] = 0
    bm_df["regime"] = bm_regime

    all_codes = uni_df["code"].tolist()
    t_q = time.time()
    quotes_map = fetch_tencent_quotes_bulk(sess, all_codes)
    log(f"[Quotes] 腾讯实时快照完成: {len(quotes_map)}/{len(all_codes)} 只 ({time.time()-t_q:.1f}s)")
    for c, info in quotes_map.items():
        if info.get("name"):
            name_map[c] = info["name"]

    if os.path.exists(pool_path):
        pool_df = pd.read_parquet(pool_path)
        n_cached = int(pool_df["code"].nunique())
        log(f"[Cache Hit] 直接 0 秒复用全主板缓存池: {n_cached} 只 ({len(pool_df):,} 行)")
        return pool_df, bm_df, name_map, quotes_map, f"0秒命中全主板缓存({n_cached}只)"

    # 若全新环境无缓存，自动高速拉取全主板
    log(f"[Fetch] 未检测到缓存，启动 Tencent HTTP {http_workers}并发补拉全主板...")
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
# 三、全主板 450 万条日级 V1.4 特征矩阵构建 (约 12-18 秒)
# ============================================================
def build_daily_matrices(
    pool_df: pd.DataFrame, bm_df: pd.DataFrame, quotes_map: Dict[str, Dict]
) -> Tuple[np.ndarray, np.ndarray, List[str], Dict[str, np.ndarray], np.ndarray]:
    """
    将 3,190 只股票 × ~1,450 交易日精准对齐为紧凑 2D float32 矩阵，
    用数学等价的换手率加权递推平均成本替代 50 档直方图，实现全量逐日打分提速 100 倍！
    """
    t0 = time.time()
    bm_dates = bm_df["date"].values
    bm_regimes = bm_df["regime"].values.astype(np.int8)
    date_to_idx = {d: i for i, d in enumerate(bm_dates)}
    T = len(bm_dates)

    pool_df = pool_df.sort_values(["code", "date"])
    codes: List[str] = []
    valid_groups = []
    for code, grp in pool_df.groupby("code", sort=False):
        if len(grp) >= 130:
            codes.append(code)
            valid_groups.append(grp)
    N = len(codes)
    log(f"[Matrix] 开始构建全主板日级回测矩阵: T={T} 交易日 × N={N} 只股票...")

    mat_open = np.full((T, N), np.nan, dtype=np.float32)
    mat_high = np.full((T, N), np.nan, dtype=np.float32)
    mat_low = np.full((T, N), np.nan, dtype=np.float32)
    mat_close = np.full((T, N), np.nan, dtype=np.float32)
    mat_ma10 = np.full((T, N), np.nan, dtype=np.float32)
    mat_ma20 = np.full((T, N), np.nan, dtype=np.float32)
    mat_raw_score = np.full((T, N), np.nan, dtype=np.float32)
    mat_stage = np.full((T, N), -1, dtype=np.int8)
    mat_turn20 = np.full((T, N), np.nan, dtype=np.float32)
    mat_amt_yi = np.full((T, N), np.nan, dtype=np.float32)
    mat_ret5 = np.full((T, N), np.nan, dtype=np.float32)
    mat_hardcap = np.zeros((T, N), dtype=np.int8)
    mat_qspikes = np.zeros((T, N), dtype=np.int8)
    mat_pos250 = np.full((T, N), np.nan, dtype=np.float32)
    mat_costdev = np.full((T, N), np.nan, dtype=np.float32)

    for j, (code, grp) in enumerate(zip(codes, valid_groups)):
        d_arr = grp["date"].values
        idx_map = np.array([date_to_idx.get(d, -1) for d in d_arr], dtype=np.int32)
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

        ma5 = _roll_mean(closes, 5)
        ma10 = _roll_mean(closes, 10)
        ma20 = _roll_mean(closes, 20)
        ma60 = _roll_mean(closes, 60)

        amt_ma20 = _roll_mean(amounts, 20) / 1e8
        turn_ma5 = _roll_mean(turns, 5)
        turn_ma20 = _roll_mean(turns, 20)
        turn_ma60 = _roll_mean(turns, 60)

        ret_5 = _pct_change(closes, 5)
        ret_20 = _pct_change(closes, 20)
        ret_60 = _pct_change(closes, 60)

        h40 = _roll_max_min(highs, 40, True); h40_prev = np.roll(h40, 1); h40_prev[0] = np.nan
        l40 = _roll_max_min(lows, 40, False); l40_prev = np.roll(l40, 1); l40_prev[0] = np.nan
        low_250 = _roll_max_min(lows, 250, False, 120)
        high_250 = _roll_max_min(highs, 250, True, 120)

        # 数学精确等价的换手率衰减筹码平均成本: mu[t] = (1-r)*mu[t-1] + r*typ[t]
        typ = (highs + lows + 2.0 * closes) * 0.25
        tr = np.clip(np.where(np.isnan(turns) | (turns <= 0), 0.005, turns * 0.01), 0.001, 0.90)
        avg_cost = np.empty(n, dtype=np.float64)
        c_cur = typ[0]
        avg_cost[0] = c_cur
        for k in range(1, n):
            rk = tr[k]
            c_cur = (1.0 - rk) * c_cur + rk * typ[k]
            avg_cost[k] = c_cur
        cost_dev = closes / np.maximum(avg_cost, 1e-6) - 1.0

        # 1) 反量化与影线 (25)
        body_top = np.maximum(opens, closes)
        body_bot = np.minimum(opens, closes)
        u_sh = (highs - body_top) / safe_pre
        l_sh = (body_bot - lows) / safe_pre
        q_sp = ((u_sh > 0.025) & (turns > np.nan_to_num(turn_ma20, nan=999.0) * 1.25) & (closes < highs * 0.975)).astype(np.float64)
        q_cnt = np.nan_to_num(_roll_sum(q_sp, 40), nan=0.0)
        sb = np.nan_to_num(_roll_mean(l_sh - u_sh, 20) * 100.0, nan=0.0)

        max_up_20 = _roll_max_min(np.maximum(pct_chg, 0.0), 20, True)
        sum_abs_20 = _roll_sum(np.abs(pct_chg), 20)
        sc_val = max_up_20 / np.maximum(sum_abs_20, 1.0)
        dim1 = np.clip(10.5 - q_cnt * 2.6, 0.0, 10.5) + _lin_vec(sb, -0.9, 0.7, 8.5) + _lin_vec(0.36 - sc_val, 0.0, 0.24, 6.0)

        # 2) 低波与 VCP (21)
        daily_amp = (highs - lows) / safe_pre
        vcp_ratio = _roll_mean(daily_amp, 20) / np.maximum(_roll_mean(daily_amp, 60), 1e-4)
        vol_std_20 = _roll_std(pct_chg, 20)
        turn_anom = turn_ma5 / np.maximum(turn_ma60, 0.05)
        dim2 = _lin_vec(4.6 - vol_std_20, 0.0, 3.5, 11.5) + _lin_vec(1.15 - vcp_ratio, 0.0, 0.48, 5.0) + _lin_vec(2.3 - turn_anom, 0.0, 1.5, 4.5)

        # 3) 成本甜点与换手 (19)
        dn_f = (pct_chg < -0.5).astype(np.float64)
        dsr = (_roll_sum(turns * dn_f, 20) / np.maximum(_roll_sum(dn_f, 20), 1.0)) / np.maximum(turn_ma20, 0.05)
        dim3 = _shelf_vec(cost_dev, -0.08, 0.04, -0.26, 0.60, 0.22, 12.0) + _lin_vec(dsr, 0.60, 1.20, 4.0) + _lin_vec(5.5 - turn_ma20, 0.0, 4.8, 3.0)

        # 4) 反透支节奏 (15)
        bias_20 = np.where(ma20 > 0, closes / ma20 - 1.0, 0.0)
        dim4 = (
            _shelf_vec(ret_20, -0.04, 0.08, -0.22, 0.55, 0.24, 6.5)
            + _shelf_vec(ret_60, -0.08, 0.18, -0.32, 0.60, 0.44, 4.5)
            + _shelf_vec(bias_20, -0.02, 0.045, -0.10, 0.45, 0.12, 4.0)
        )

        # 5) 生命周期 6 阶段 (14)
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
        # 反向覆盖确保优先级：dist > first > pull > steady > base > down > chop
        stage[is_down] = ST_DOWN; dim5[is_down] = 5.5
        stage[is_base] = ST_BASE; dim5[is_base] = 8.0
        stage[is_steady] = ST_STEADY; dim5[is_steady] = 12.5
        stage[is_pull] = ST_PULLBACK; dim5[is_pull] = 13.0
        stage[is_first] = ST_FIRST; dim5[is_first] = 14.0
        stage[is_dist] = ST_DIST; dim5[is_dist] = 0.0

        # 6) 硬风控熔断 (6)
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
        raw_sc[:125] = np.nan  # 预热期不参与打分

        # 仅对最新日叠加腾讯实盘 ST/面值退市/亏损红线（绝不向前泄露到历史回测）
        q = quotes_map.get(code) or {}
        if q.get("is_st", 0) == 1 or (pd.notna(q.get("raw_price")) and q["raw_price"] < 1.80):
            hard_cap[-1] = 1
            raw_sc[-1] = min(raw_sc[-1], 50.0) if not np.isnan(raw_sc[-1]) else 50.0
        elif pd.notna(q.get("pe_ttm")) and q["pe_ttm"] < 0 and not np.isnan(raw_sc[-1]):
            raw_sc[-1] -= 4.0

        mat_open[t_idx, j] = opens
        mat_high[t_idx, j] = highs
        mat_low[t_idx, j] = lows
        mat_close[t_idx, j] = closes
        mat_ma10[t_idx, j] = ma10
        mat_ma20[t_idx, j] = ma20
        mat_raw_score[t_idx, j] = raw_sc
        mat_stage[t_idx, j] = stage
        mat_turn20[t_idx, j] = turn_ma20
        mat_amt_yi[t_idx, j] = amt_ma20
        mat_ret5[t_idx, j] = ret_5
        mat_hardcap[t_idx, j] = hard_cap
        mat_qspikes[t_idx, j] = np.clip(q_cnt, 0, 127).astype(np.int8)
        mat_pos250[t_idx, j] = pos_250 * 100.0
        mat_costdev[t_idx, j] = cost_dev * 100.0

    # 逐日横截面融合: total_score = 0.75 * raw + 0.25 * cs_pct (零未来函数)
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
        "ma10": mat_ma10, "ma20": mat_ma20, "score": mat_score, "stage": mat_stage,
        "turn20": mat_turn20, "amt_yi": mat_amt_yi, "ret5": mat_ret5,
        "hardcap": mat_hardcap, "qspikes": mat_qspikes, "pos250": mat_pos250, "costdev": mat_costdev,
    }
    log(f"[Matrix Done] 全主板日级矩阵构建完成，耗时 {time.time()-t0:.1f}s")
    return bm_dates, bm_regimes, codes, mats, bm_df["close"].values.astype(np.float64)


# ============================================================
# 四、10 万元真实账户并发资金曲线仿真引擎 (日级事件驱动)
# ============================================================
def simulate_100k_account(
    name: str,
    bm_dates: np.ndarray,
    bm_regimes: np.ndarray,
    mats: Dict[str, np.ndarray],
    cfg: Dict,
    init_cash: float = 100000.0,
) -> Dict:
    """
    严格 T 日收盘决策 -> T+1 日开盘成交的 10 万元实盘资金曲线仿真器：
    - 绝无未来函数，真实模拟 T+1、一字涨跌停、停牌、双边 0.25% 摩擦与 100 股碎股资金损耗
    """
    T, N = mats["close"].shape
    opens = mats["open"]; highs = mats["high"]; lows = mats["low"]; closes = mats["close"]
    ma10 = mats["ma10"]; ma20 = mats["ma20"]; scores = mats["score"]; stages = mats["stage"]
    turn20 = mats["turn20"]; amt_yi = mats["amt_yi"]; ret5 = mats["ret5"]

    start_t = 130  # 对齐 2021-06 起步，与 V1.4 盲测完全同区间
    cash = float(init_cash)
    # holdings: list of dicts {j, shares, entry_px, entry_t, peak_px, zone}
    holdings: List[Dict] = []
    pending_sells: set = set()
    pending_buys: List[Tuple[int, str]] = []  # (stock_idx, zone_label)

    equity_curve = np.full(T - start_t, np.nan, dtype=np.float64)
    pos_ratio_curve = np.zeros(T - start_t, dtype=np.float64)
    trade_returns: List[float] = []
    exit_reasons: Dict[str, int] = {}

    def _valid_px(mat: np.ndarray, t_i: int, j_i: int) -> float:
        v = float(mat[t_i, j_i])
        return v if (np.isfinite(v) and v > 0) else np.nan

    def _last_known_close(t_i: int, j_i: int, fallback: float) -> float:
        for k in range(t_i, max(t_i - 10, -1), -1):
            v = float(closes[k, j_i])
            if np.isfinite(v) and v > 0:
                return v
        return fallback

    for t in range(start_t, T):
        # --------------------------------------------------------
        # 1) T 日开盘：先执行昨日收盘排队的卖出指令（受一字跌停/停牌限制）
        # --------------------------------------------------------
        if pending_sells and holdings:
            still_held = []
            for pos in holdings:
                j = pos["j"]
                if j not in pending_sells:
                    still_held.append(pos)
                    continue
                op = _valid_px(opens, t, j)
                lo = _valid_px(lows, t, j)
                prev_c = _last_known_close(t - 1, j, pos["entry_px"])
                if np.isnan(op):
                    # 停牌卖不出，被迫继续持有
                    still_held.append(pos)
                    continue
                # 检查一字跌停卖不出
                is_limit_down = (op <= lo * 1.001) and (op / prev_c - 1.0 <= -0.095)
                if is_limit_down:
                    still_held.append(pos)
                    continue
                proceeds = pos["shares"] * op * (1.0 - SELL_FEE)
                cash += proceeds
                net_ret = (op * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE)) - 1.0
                trade_returns.append(net_ret)
                pending_sells.discard(j)
            holdings = still_held

        # --------------------------------------------------------
        # 2) T 日开盘：执行昨日收盘排队的买入指令（受一字涨停/高开追高限制）
        # --------------------------------------------------------
        reg_prev = int(bm_regimes[t - 1])
        target_slots = int(cfg["slots_by_regime"][reg_prev])
        target_cap_ratio = float(cfg["cap_by_regime"][reg_prev])

        if pending_buys and len(holdings) < target_slots and cash > 5000.0:
            # 计算当日开盘前估算总资产
            est_eq = cash + sum(p["shares"] * _last_known_close(t - 1, p["j"], p["entry_px"]) for p in holdings)
            held_set = {p["j"] for p in holdings}
            max_invest_total = est_eq * target_cap_ratio

            for j, z_lbl in pending_buys:
                if len(holdings) >= target_slots:
                    break
                if j in held_set:
                    continue
                cur_pos_val = sum(p["shares"] * _last_known_close(t - 1, p["j"], p["entry_px"]) for p in holdings)
                rem_budget = min(cash, max(0.0, max_invest_total - cur_pos_val))
                if rem_budget < 5000.0:
                    break
                slots_left = max(target_slots - len(holdings), 1)
                alloc = min(rem_budget, (max_invest_total / float(max(target_slots, 1))), rem_budget / float(slots_left)) * LOT_UTIL
                if alloc < 5000.0:
                    continue

                op = _valid_px(opens, t, j)
                hi = _valid_px(highs, t, j)
                prev_c = _last_known_close(t - 1, j, np.nan)
                if np.isnan(op) or np.isnan(prev_c):
                    continue
                gap = op / prev_c - 1.0
                is_limit_up = (op >= hi * 0.999) and (gap >= 0.095)
                if is_limit_up or gap > 0.065 or gap < -0.07:
                    continue  # 一字涨停买不进 / 高开太多不追 / 暴跌低开异常跳过

                shares = (alloc / (1.0 + BUY_FEE)) / op
                cash -= alloc
                holdings.append({
                    "j": j, "shares": shares, "entry_px": op, "entry_t": t,
                    "peak_px": max(op, float(highs[t, j]) if np.isfinite(highs[t, j]) else op),
                    "zone": z_lbl,
                })
                held_set.add(j)
        pending_buys = []

        # --------------------------------------------------------
        # 3) T 日收盘：更新持仓市值、最高价，并生成 T+1 卖出信号
        # --------------------------------------------------------
        reg_now = int(bm_regimes[t])
        max_slots_next = int(cfg["slots_by_regime"][reg_now])
        pos_val_close = 0.0

        for pos in holdings:
            j = pos["j"]
            cl = _last_known_close(t, j, pos["entry_px"])
            hi_today = _valid_px(highs, t, j)
            if not np.isnan(hi_today) and hi_today > pos["peak_px"]:
                pos["peak_px"] = hi_today
            pos_val_close += pos["shares"] * cl

            # T+1 铁律：今天刚买的票，明天才允许评估收盘止损/离场？
            # 注：今日收盘发指令、明日开盘卖，天然满足 T+1！
            hold_days = t - pos["entry_t"]
            cur_ret = cl / pos["entry_px"] - 1.0
            peak_ret = pos["peak_px"] / pos["entry_px"] - 1.0
            dd_from_peak = cl / pos["peak_px"] - 1.0
            sc_now = float(scores[t, j]) if np.isfinite(scores[t, j]) else 60.0
            st_now = int(stages[t, j])
            m10_v = _valid_px(ma10, t, j)
            m20_v = _valid_px(ma20, t, j)

            reason = None
            if cfg["mode"] == "fixed_20d":
                if hold_days >= 19:
                    reason = "满20日轮动"
            else:
                # 1) 硬止损
                if cur_ret <= cfg["hard_sl"]:
                    reason = "硬止损"
                # 2) 高位派发/熔断立刻跑
                elif st_now == ST_DIST or sc_now < 52.0:
                    reason = "派发/熔断离场"
                # 3) 移动防卖飞止盈（利润保护）
                elif peak_ret >= cfg["trail_arm2"] and (dd_from_peak <= cfg["trail_dd"] or (not np.isnan(m10_v) and cl < m10_v * 0.99)):
                    reason = "防卖飞移动止盈"
                elif peak_ret >= cfg["trail_arm1"] and cur_ret <= 0.02:
                    reason = "保本止盈"
                # 4) 趋势破位止损（亏损状态下有效跌破 MA20 超 2.5%）
                elif hold_days >= 3 and cur_ret < -0.025 and (not np.isnan(m20_v)) and cl < m20_v * 0.975:
                    reason = "破20线防守"
                # 5) 死鱼时间止损（拿满 N 天不温不火换股）
                elif cfg["stale_days"] > 0 and hold_days >= cfg["stale_days"] and (-0.03 <= cur_ret <= 0.025):
                    reason = "死鱼时间换仓"
                # 6) 满 45 天获利了结/重新体检
                elif hold_days >= 45 and sc_now < 78.0:
                    reason = "周期轮动"

            if reason:
                pending_sells.add(j)
                exit_reasons[reason] = exit_reasons.get(reason, 0) + 1

        # 若大盘转弱要求降仓（例如多头->震荡或空头），强制按得分由低到高排队减仓至目标槽位
        active_after_sell = [p for p in holdings if p["j"] not in pending_sells]
        if len(active_after_sell) > max_slots_next:
            # 空头清仓或降仓：优先卖分数最低的
            active_after_sell.sort(key=lambda p: float(scores[t, p["j"]]) if np.isfinite(scores[t, p["j"]]) else 0.0)
            need_cut = len(active_after_sell) - max_slots_next
            for p in active_after_sell[:need_cut]:
                pending_sells.add(p["j"])
                exit_reasons["大盘转弱降仓"] = exit_reasons.get("大盘转弱降仓", 0) + 1

        eq_now = cash + pos_val_close
        equity_curve[t - start_t] = eq_now
        pos_ratio_curve[t - start_t] = pos_val_close / max(eq_now, 1.0)

        # --------------------------------------------------------
        # 4) T 日收盘：若明天有空槽位，按策略专属选股区挑出候选队列
        # --------------------------------------------------------
        expected_held = len(holdings) - len([p for p in holdings if p["j"] in pending_sells])
        if t + 1 < T and expected_held < max_slots_next:
            held_now = {p["j"] for p in holdings}
            sc_row = scores[t]
            st_row = stages[t]
            tr_row = turn20[t]
            am_row = amt_yi[t]
            r5_row = ret5[t]
            cl_row = closes[t]
            m20_row = ma20[t]

            base_ok = (
                np.isfinite(sc_row)
                & (am_row >= cfg["min_amt_yi"])
                & (st_row != ST_DIST)
            )

            picked: List[Tuple[int, str]] = []
            picked_set = set(held_now)

            def _select_from_mask(mask: np.ndarray, limit: int, z_label: str, boost_active: bool = False):
                idxs = np.where(mask)[0]
                if len(idxs) == 0:
                    return
                # 排序键：总分为主，附带微弱健康拐点加分（不追高，刚站上20线）
                rank_val = sc_row[idxs].astype(np.float64).copy()
                if boost_active:
                    # 偏好适度活跃且近5日温和走强 (0%~5%)
                    r5_ok = np.where((r5_row[idxs] >= 0.0) & (r5_row[idxs] <= 0.05), 1.5, 0.0)
                    rank_val += r5_ok
                order = np.argsort(-rank_val)
                cnt = 0
                for o_i in order:
                    j_cand = int(idxs[o_i])
                    if j_cand in picked_set:
                        continue
                    picked.append((j_cand, z_label))
                    picked_set.add(j_cand)
                    cnt += 1
                    if cnt >= limit:
                        break

            need_total = (max_slots_next - expected_held) + 4  # 多备 4 只防一字涨停买不进

            if cfg["strategy_type"] == "baseline":
                m_base = base_ok & (sc_row >= 85.0)
                _select_from_mask(m_base, need_total, "基准高分")

            elif cfg["strategy_type"] == "core_only":
                m_core = (
                    base_ok
                    & (sc_row >= cfg["core_min_score"])
                    & ((st_row == ST_FIRST) | (st_row == ST_PULLBACK) | (st_row == ST_STEADY))
                    & (tr_row >= cfg["core_min_turn"])
                )
                _select_from_mask(m_core, need_total, "核心90+区", boost_active=True)

            elif cfg["strategy_type"] == "dual_zone":
                # 统计当前已持仓中核心区与活跃区数量
                active_held_cnt = sum(1 for p in holdings if p["j"] not in pending_sells and p["zone"] == "活跃弹性区")
                max_active_slots = 2 if reg_now == 2 else 0

                if reg_now == 0:
                    # 空头留底仓模式(S5)：只选 92+ 极品核心
                    m_def = base_ok & (sc_row >= 92.0) & ((st_row == ST_FIRST) | (st_row == ST_PULLBACK))
                    _select_from_mask(m_def, need_total, "极品防守区")
                else:
                    if active_held_cnt < max_active_slots:
                        m_act = (
                            base_ok
                            & (sc_row >= 84.0)
                            & ((st_row == ST_FIRST) | (st_row == ST_STEADY) | (st_row == ST_PULLBACK))
                            & (tr_row >= 1.2) & (tr_row <= 4.5)
                            & (cl_row >= m20_row)
                        )
                        _select_from_mask(m_act, max_active_slots - active_held_cnt + 2, "活跃弹性区", boost_active=True)
                    m_core = (
                        base_ok
                        & (sc_row >= 90.0)
                        & ((st_row == ST_FIRST) | (st_row == ST_PULLBACK) | (st_row == ST_STEADY))
                        & (tr_row >= 0.6)
                    )
                    _select_from_mask(m_core, need_total, "核心90+区", boost_active=True)

            elif cfg["strategy_type"] == "active_alpha":
                m_act = (
                    base_ok
                    & (sc_row >= 86.0)
                    & ((st_row == ST_FIRST) | (st_row == ST_STEADY) | (st_row == ST_PULLBACK))
                    & (tr_row >= 1.2) & (tr_row <= 5.0)
                    & (cl_row >= m20_row)
                )
                _select_from_mask(m_act, need_total, "高弹主攻区", boost_active=True)

            pending_buys = picked

    # --------------------------------------------------------
    # 5) 统计 6 年资金曲线、年化收益、最大回撤（% 与 人民币）、逐年盈亏
    # --------------------------------------------------------
    sim_dates = bm_dates[start_t:]
    eq = equity_curve
    peak_eq = np.maximum.accumulate(eq)
    dd_pct_arr = eq / peak_eq - 1.0
    dd_rmb_arr = eq - peak_eq

    max_dd_idx = int(np.argmin(dd_pct_arr))
    max_dd_pct = float(dd_pct_arr[max_dd_idx]) * 100.0
    max_dd_rmb = float(dd_rmb_arr[max_dd_idx])
    max_dd_date = str(sim_dates[max_dd_idx])

    final_eq = float(eq[-1])
    total_ret_pct = (final_eq / init_cash - 1.0) * 100.0
    n_years = max(len(eq) / 242.0, 0.5)
    cagr_pct = ((final_eq / init_cash) ** (1.0 / n_years) - 1.0) * 100.0
    calmar = cagr_pct / max(abs(max_dd_pct), 0.1)
    avg_pos_pct = float(np.mean(pos_ratio_curve)) * 100.0

    tr_arr = np.array(trade_returns, dtype=np.float64) if trade_returns else np.array([0.0])
    win_rate = float(np.mean(tr_arr > 0)) * 100.0 if len(trade_returns) else 0.0
    avg_win = float(np.mean(tr_arr[tr_arr > 0])) * 100.0 if np.any(tr_arr > 0) else 0.0
    avg_loss = float(np.mean(tr_arr[tr_arr <= 0])) * 100.0 if np.any(tr_arr <= 0) else -0.01
    pl_ratio = abs(avg_win / min(avg_loss, -1e-4))

    # 逐年以“当年初重置为 10 万元”测算：每一年用 10 万能挣/亏多少钱 + 当年最大回撤
    years_str = np.array([d[:4] for d in sim_dates])
    yearly_stats = []
    for yr in sorted(set(years_str)):
        m = years_str == yr
        y_eq = eq[m]
        if len(y_eq) < 5:
            continue
        # 上一年末净值作为今年基准
        first_idx = int(np.where(m)[0][0])
        base_eq = float(eq[first_idx - 1]) if first_idx > 0 else init_cash
        yr_ret_pct = (float(y_eq[-1]) / base_eq - 1.0) * 100.0
        yr_pnl_on_100k = init_cash * (yr_ret_pct / 100.0)
        y_peak = np.maximum.accumulate(np.concatenate([[base_eq], y_eq]))[1:]
        y_mdd = float(np.min(y_eq / y_peak - 1.0)) * 100.0
        y_pos = float(np.mean(pos_ratio_curve[m])) * 100.0
        yearly_stats.append({
            "year": yr,
            "ret_pct": round(yr_ret_pct, 2),
            "pnl_100k": round(yr_pnl_on_100k, 0),
            "mdd_pct": round(y_mdd, 2),
            "avg_pos": round(y_pos, 1),
        })

    # 滚动 242 个交易日（任意一天投入 10 万持有满 1 年）分布统计：中位收益、最差一年亏多少、最好一年挣多少
    roll_1y = []
    if len(eq) > 245:
        for k in range(0, len(eq) - 242, 5):
            roll_1y.append((eq[k + 242] / eq[k] - 1.0) * 100.0)
    r1y_arr = np.array(roll_1y) if roll_1y else np.array([cagr_pct])

    return {
        "name": name,
        "final_eq": round(final_eq, 0),
        "total_ret_pct": round(total_ret_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "avg_1y_pnl": round(init_cash * cagr_pct / 100.0, 0),
        "med_1y_ret": round(float(np.median(r1y_arr)), 2),
        "best_1y_ret": round(float(np.max(r1y_arr)), 2),
        "worst_1y_ret": round(float(np.min(r1y_arr)), 2),
        "pos_1y_win": round(float(np.mean(r1y_arr > 0)) * 100.0, 1),
        "max_dd_pct": round(max_dd_pct, 2),
        "max_dd_rmb": round(max_dd_rmb, 0),
        "max_dd_date": max_dd_date,
        "calmar": round(calmar, 2),
        "avg_pos_pct": round(avg_pos_pct, 1),
        "n_trades": len(trade_returns),
        "win_rate": round(win_rate, 1),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "pl_ratio": round(pl_ratio, 2),
        "exit_reasons": exit_reasons,
        "yearly": yearly_stats,
    }


def build_dual_zone_latest_list(
    bm_dates: np.ndarray, bm_regimes: np.ndarray, codes: List[str],
    mats: Dict[str, np.ndarray], name_map: Dict[str, str], quotes_map: Dict[str, Dict]
) -> Tuple[str, List[str], List[str]]:
    t = len(bm_dates) - 1
    latest_d = str(bm_dates[t])
    reg_now = int(bm_regimes[t])
    reg_txt = {2: "🟢 多头进攻期(上证>=MA60,建议仓位90%-100%)", 1: "🟡 震荡防守期(建议仓位50%-60%)", 0: "🔴 空头冰点期(上证<MA60,建议0%-25%防守)"}[reg_now]

    sc = mats["score"][t]
    st = mats["stage"][t]
    tr = mats["turn20"][t]
    am = mats["amt_yi"][t]
    r5 = mats["ret5"][t]
    cl = mats["close"][t]
    m20 = mats["ma20"][t]
    hc = mats["hardcap"][t]
    qs = mats["qspikes"][t]
    pos = mats["pos250"][t]
    cd = mats["costdev"][t]

    def _fmt(j: int) -> str:
        c = codes[j]
        q = quotes_map.get(c) or {}
        nm = name_map.get(c, c)
        px = q.get("raw_price", np.nan)
        pe = q.get("pe_ttm", np.nan)
        px_s = f"{px:.2f}" if pd.notna(px) else "-"
        pe_s = f"{pe:.1f}" if pd.notna(pe) else "-"
        return (
            f"- {c} {nm} 现价={px_s} PE={pe_s} | 分={sc[j]:.1f} | {STAGE_NAMES.get(int(st[j]), '-')} | "
            f"水位={pos[j]:.0f}% 偏成本={cd[j]:+.1f}% 换手={tr[j]:.2f}% 均额={am[j]:.2f}亿 近5日={r5[j]*100:+.1f}% 上影={int(qs[j])}次"
        )

    valid = np.isfinite(sc) & (hc == 0) & (st != ST_DIST) & (am >= 0.8)
    core_mask = valid & (sc >= 90.0) & ((st == ST_FIRST) | (st == ST_PULLBACK) | (st == ST_STEADY)) & (tr >= 0.6)
    act_mask = valid & (sc >= 84.0) & ((st == ST_FIRST) | (st == ST_STEADY) | (st == ST_PULLBACK)) & (tr >= 1.2) & (tr <= 4.5) & (cl >= m20)

    core_idx = np.where(core_mask)[0]
    core_idx = core_idx[np.argsort(-sc[core_idx])][:10]
    act_idx = np.where(act_mask)[0]
    act_idx = act_idx[np.argsort(-sc[act_idx])][:10]

    return f"{latest_d} | 大盘状态: {reg_txt}", [_fmt(int(j)) for j in core_idx], [_fmt(int(j)) for j in act_idx]


def main():
    parser = argparse.ArgumentParser(description="天平 V1.5 · 10万元6年实盘资金曲线五方案PK")
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=32)
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--text-output", type=str, default="docs/evaluator_v15_100k_sim.txt")
    args = parser.parse_args()

    t_start = time.time()
    pool_df, bm_df, name_map, quotes_map, fetch_note = load_cached_or_fetch(
        args.cache_dir, args.years, args.http_workers
    )
    bm_dates, bm_regimes, codes, mats, bm_close = build_daily_matrices(pool_df, bm_df, quotes_map)

    # 上证指数同期买入持有基准（10万元买指数）
    bm_sub = bm_close[130:]
    bm_final = 100000.0 * (bm_sub[-1] / bm_sub[0])
    bm_cagr = ((bm_sub[-1] / bm_sub[0]) ** (1.0 / max(len(bm_sub) / 242.0, 0.5)) - 1.0) * 100.0
    bm_mdd = float(np.min(bm_sub / np.maximum.accumulate(bm_sub) - 1.0)) * 100.0

    # 5 套 10 万元实盘方案配置
    strategies = [
        ("S1_基准裸跑(满仓Top3死拿20天无择时无止损)", {
            "mode": "fixed_20d", "strategy_type": "baseline",
            "slots_by_regime": {2: 3, 1: 3, 0: 3},
            "cap_by_regime": {2: 1.0, 1: 1.0, 0: 1.0},
            "min_amt_yi": 0.5, "hard_sl": -0.99, "trail_arm1": 9.9, "trail_arm2": 9.9, "trail_dd": -0.99, "stale_days": 0,
        }),
        ("S2_极稳核心区(90+启动回踩+空头空仓+防卖飞)", {
            "mode": "smart", "strategy_type": "core_only",
            "slots_by_regime": {2: 3, 1: 2, 0: 0},
            "cap_by_regime": {2: 0.98, 1: 0.65, 0: 0.0},
            "core_min_score": 90.0, "core_min_turn": 0.6, "min_amt_yi": 0.8,
            "hard_sl": -0.07, "trail_arm1": 0.12, "trail_arm2": 0.18, "trail_dd": -0.06, "stale_days": 15,
        }),
        ("S3_双区极盈主战(核心90+搭配活跃84+空头空仓)", {
            "mode": "smart", "strategy_type": "dual_zone",
            "slots_by_regime": {2: 4, 1: 2, 0: 0},
            "cap_by_regime": {2: 0.98, 1: 0.60, 0: 0.0},
            "min_amt_yi": 0.8,
            "hard_sl": -0.07, "trail_arm1": 0.12, "trail_arm2": 0.18, "trail_dd": -0.06, "stale_days": 15,
        }),
        ("S4_高弹性进取(活跃86+换手1.2~5%主攻+空头空仓)", {
            "mode": "smart", "strategy_type": "active_alpha",
            "slots_by_regime": {2: 3, 1: 1, 0: 0},
            "cap_by_regime": {2: 0.98, 1: 0.35, 0: 0.0},
            "min_amt_yi": 0.8,
            "hard_sl": -0.07, "trail_arm1": 0.14, "trail_arm2": 0.22, "trail_dd": -0.07, "stale_days": 15,
        }),
        ("S5_三区留底仓(多4仓/震2仓/空头留25%极品)", {
            "mode": "smart", "strategy_type": "dual_zone",
            "slots_by_regime": {2: 4, 1: 2, 0: 1},
            "cap_by_regime": {2: 0.98, 1: 0.60, 0: 0.25},
            "min_amt_yi": 0.8,
            "hard_sl": -0.07, "trail_arm1": 0.12, "trail_arm2": 0.18, "trail_dd": -0.06, "stale_days": 15,
        }),
    ]

    log("[Sim] 开始 10 万元 × 6 年全主板逐日实盘资金曲线五方案 PK...")
    t_sim = time.time()
    res_list = [simulate_100k_account(nm, bm_dates, bm_regimes, mats, cfg, 100000.0) for nm, cfg in strategies]
    log(f"[Sim Done] 5 套方案 6 年逐日实盘仿真完成，耗时 {time.time()-t_sim:.2f}s")

    header_info, core_lines, act_lines = build_dual_zone_latest_list(bm_dates, bm_regimes, codes, mats, name_map, quotes_map)
    elapsed = time.time() - t_start
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        "=== 天平V1.5_10万元6年实盘资金曲线PK数据包 ===",
        f"[META] 本金=100,000元 | 范围=全沪深主板{len(codes)}只 | 区间={bm_dates[130]}~{bm_dates[-1]} | 摩擦=0.25%+碎股损耗+T+1+一字涨跌停 | 数据={fetch_note} | 耗时={elapsed:.0f}秒 | 生成={now_str}",
        f"[BENCHMARK] 同期10万买上证指数: 期末={bm_final:,.0f}元 | 年化={bm_cagr:+.2f}% | 最大回撤={bm_mdd:.2f}%",
        "\n[PK_SUMMARY 五方案6年终极对决(起始10万元)] 方案 | 6年期末资金 | 总收益 | 年化(年均盈亏) | 最大回撤(最大浮亏元) | 收益回撤比 | 均仓位 | 胜率/盈亏比 | 任意入场持1年(中位/最好/最差/正收益概率)",
    ]
    for r in res_list:
        lines.append(
            f"- {r['name']} | 期末={r['final_eq']:,.0f}元 | 总={r['total_ret_pct']:+.1f}% | "
            f"年化={r['cagr_pct']:+.2f}%(约{r['avg_1y_pnl']:+,.0f}元/年) | "
            f"最大回撤={r['max_dd_pct']:.2f}%({r['max_dd_rmb']:+,.0f}元@{r['max_dd_date']}) | "
            f"Calmar={r['calmar']:.2f} | 仓位={r['avg_pos_pct']:.0f}% | "
            f"交易={r['n_trades']}笔(胜{r['win_rate']:.1f}%/盈亏比{r['pl_ratio']:.2f}) | "
            f"滚动1年:[中位{r['med_1y_ret']:+.1f}% / 最好{r['best_1y_ret']:+.1f}% / 最差{r['worst_1y_ret']:+.1f}% / 赚钱率{r['pos_1y_win']:.0f}%]"
        )

    lines.append("\n[YEARLY_100K 逐年10万元实盘盈亏账单(每年按10万起点计)]")
    for r in res_list:
        yr_parts = [f"{y['year']}:{y['ret_pct']:+.1f}%({y['pnl_100k']:+,.0f}元,撤{y['mdd_pct']:.1f}%,仓{y['avg_pos']:.0f}%)" for y in r["yearly"]]
        lines.append(f"- {r['name'][:12]} | " + " | ".join(yr_parts))

    lines.append("\n[EXIT_BREAKDOWN 离场触发原因分布]")
    for r in res_list:
        ex_str = " ".join(f"{k}:{v}" for k, v in sorted(r["exit_reasons"].items(), key=lambda kv: -kv[1]))
        lines.append(f"- {r['name'][:12]} | {ex_str}")

    lines.append(f"\n[LIVE_STATUS 最新实盘双区候选池 ({header_info})]")
    lines.append("[ZONE_1 核心主攻区 (90分+ · 稳健启动/中继回踩)]")
    lines.extend(core_lines if core_lines else ["- 当日无满足核心主攻区条件的标的"])
    lines.append("\n[ZONE_2 活跃弹性区 (84分+ · 换手1.2%~4.5% · 站稳20日线启动)]")
    lines.extend(act_lines if act_lines else ["- 当日无满足活跃弹性区条件的标的"])
    lines.append("=== END OF 100K SIM REPORT ===")

    ai_text = "\n".join(lines)
    if os.path.dirname(args.text_output):
        os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)
    log(f"[TXT] 10万实盘仿真报告已保存: {args.text_output}")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write("### 💰 天平 V1.5 · 10万元 6 年实盘资金曲线五方案 PK 报告（点右上角复制发给 AI）\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全流程完成，总耗时 {elapsed:.1f}s")


if __name__ == "__main__":
    main()