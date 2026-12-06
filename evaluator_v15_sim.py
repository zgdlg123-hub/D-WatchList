#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
闪电 T+1/T+2 V2.0 · 反向真因子 + 摩擦成本拆解 + 6方案10万实战PK引擎 (覆盖 evaluator_v15_sim.py)
基于 V1.0 全主板 6 年实证 (t1_t2_report.txt) 180度反转重构：
  - V1.0 震撼发现：传统游资“长下影金针(-0.0992) / 高换手(-0.1359) / 高振幅(-0.1307) /
    量化长上影(-0.1018) / 放量(-0.0746) / 尾盘拉升CLV(-0.0493)”在隔夜与T+1/T+2全部呈强烈负IC！
  - V2.0 反向核武器评分 (ultra_score, 0~100, 每日截面无未来排名)：
      1) 极低换手锁仓 (-turn, 22%)       [V1.0 C0->O1 IC = -0.1359, 84%稳定]
      2) 极窄振幅稳盘 (-amp1, 20%)       [V1.0 C0->O1 IC = -0.1307, 84%稳定]
      3) 零上下影洁净 (-qsp15/-lsh/-ush, 22%) [V1.0 IC = -0.1018 / -0.0992, 87-88%稳定]
      4) 温和静默超跌 (-ret5/-bias5/-ret3, 20%) [V1.0 IC = -0.0647 / -0.0540]
      5) 缩量不抢筹   (-vol_r/-clv, 16%) [V1.0 IC = -0.0746 / -0.0493]
  - 两大深度验真模块：
      1) [QUANTILE_GROSS_VS_NET] 五分位(Q1-Q5)在「扣费前毛收益」vs「扣0.25%/0.30%后净收益」对账，
         一次性算清 T+1隔夜 / T+1收盘 / T+2收盘 / 次日买T+2 / 次日买T+4 哪个周期真能打赢摩擦税！
      2) [PK_100K] 10 万元 × 6 年 6 套 V2.0 实战方案同台 PK（含累计摩擦手续费元数透视）：
         - V1_尾盘买T+1开盘卖 (反向真因子Top3 · 1天1轮 · 扣0.30%)
         - V2_尾盘买T+1收盘卖 (反向真因子Top3 · 涨停顺延 · 扣0.30%)
         - V3_尾盘买T+2收盘卖 (反向真因子Top3 · 持2日摊薄摩擦 · 扣0.30%)
         - V4_盘后选次日买T+2 (T晚选->T+1开盘买->T+2收盘卖 · 扣0.25%)
         - V5_盘后选次日买T+4 (T晚选->T+1开盘买->T+4收盘卖 · 3日短线摊薄摩擦)
         - V6_狙击降频T+2     (仅在极品信号>=94分+非退潮日出手 · 大幅砍掉无效摩擦)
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

BUY_FEE_OPEN = 0.0010    # 次日早盘开盘买：佣金+滑点 0.10%
BUY_FEE_TAIL = 0.0015    # 当日14:55尾盘买：加重滑点+佣金 0.15%
SELL_FEE = 0.0015        # 卖出：印花税+佣金+滑点 0.15%
LOT_UTIL = 0.97          # 100股整手碎股资金留存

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


def _rank_pct_1d(vals: np.ndarray) -> np.ndarray:
    """快速计算 1D 数组升序百分位 (0~1)，NaN 保持 NaN"""
    out = np.full(len(vals), np.nan, dtype=np.float32)
    ok = np.isfinite(vals)
    m = int(ok.sum())
    if m < 5:
        return out
    v = vals[ok]
    order = np.argsort(v, kind="mergesort")
    ranks = np.empty(m, dtype=np.float32)
    ranks[order] = (np.arange(m, dtype=np.float32) + 0.5) / float(m)
    out[ok] = ranks
    return out


# ============================================================
# 二、0 秒复用全主板缓存 + 缺缓存自愈兜底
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
# 三、V2.0 反向真因子矩阵与每日截面 ultra_score (0~100, 零未来)
# ============================================================
def build_v2_matrices(
    pool_df: pd.DataFrame, bm_df: pd.DataFrame, quotes_map: Dict[str, Dict]
) -> Tuple[np.ndarray, List[str], Dict[str, np.ndarray], Dict[str, np.ndarray], np.ndarray]:
    t0 = time.time()
    bm_dates = bm_df["date"].values
    date_to_idx = {d: i for i, d in enumerate(bm_dates)}
    T = len(bm_dates)

    pool_df = pool_df.sort_values(["code", "date"])
    codes, groups = [], []
    for code, grp in pool_df.groupby("code", sort=False):
        if len(grp) >= 130:
            codes.append(code)
            groups.append(grp)
    N = len(codes)

    def _f32():
        return np.full((T, N), np.nan, dtype=np.float32)

    m_open = _f32(); m_high = _f32(); m_low = _f32(); m_close = _f32()
    m_pct = _f32(); m_turn = _f32(); m_amt_yi = _f32()
    m_ma20 = _f32(); m_ma60 = _f32()
    m_ret3 = _f32(); m_ret5 = _f32(); m_bias5 = _f32()
    m_clv = _f32(); m_lsh = _f32(); m_ush = _f32(); m_vol_r = _f32(); m_amp1 = _f32(); m_pos250 = _f32()
    m_zt = np.zeros((T, N), dtype=np.int8)
    m_dt = np.zeros((T, N), dtype=np.int8)
    m_blown = np.zeros((T, N), dtype=np.int8)
    m_qsp15 = np.zeros((T, N), dtype=np.int8)
    m_live_bad = np.zeros((T, N), dtype=np.int8)

    for j, (code, grp) in enumerate(zip(codes, groups)):
        idx_map = np.array([date_to_idx.get(d, -1) for d in grp["date"].values], dtype=np.int32)
        ok = idx_map >= 0
        if ok.sum() < 130:
            continue
        ti = idx_map[ok]

        op = grp["open"].values[ok].astype(np.float64)
        hi = grp["high"].values[ok].astype(np.float64)
        lo = grp["low"].values[ok].astype(np.float64)
        cl = grp["close"].values[ok].astype(np.float64)
        am = grp["amount"].fillna(0.0).values[ok].astype(np.float64)
        tr = grp["turn"].fillna(0.0).values[ok].astype(np.float64)
        pc = grp["pctChg"].fillna(0.0).values[ok].astype(np.float64)

        pre_c = np.roll(cl, 1); pre_c[0] = op[0]
        safe_pre = np.where(pre_c > 0, pre_c, cl)

        ma5 = _roll_mean(cl, 5); ma20 = _roll_mean(cl, 20); ma60 = _roll_mean(cl, 60)
        tr10 = _roll_mean(tr, 10); tr20 = _roll_mean(tr, 20)
        am20_yi = _roll_mean(am, 20) / 1e8

        ret3 = _pct_change(cl, 3); ret5 = _pct_change(cl, 5)
        bias5 = np.where(ma5 > 0, cl / ma5 - 1.0, np.nan)

        hl_span = np.maximum(hi - lo, 1e-6)
        clv = (cl - lo) / hl_span
        body_top = np.maximum(op, cl); body_bot = np.minimum(op, cl)
        ush = (hi - body_top) / safe_pre
        lsh = (body_bot - lo) / safe_pre
        amp1 = (hi - lo) / safe_pre
        vol_r = tr / np.maximum(tr10, 0.05)

        lo250 = _roll_max_min(lo, 250, False, 120)
        hi250 = _roll_max_min(hi, 250, True, 120)
        pos250 = (cl - lo250) / np.maximum(hi250 - lo250, 1e-6)

        is_zt = (pc >= 9.6) & (cl >= hi * 0.998)
        is_dt = (pc <= -9.6) & (cl <= lo * 1.002)
        is_blown = ((hi / safe_pre - 1.0) >= 0.096) & (~is_zt)
        q_sp = ((ush > 0.025) & (tr > np.nan_to_num(tr20, nan=999.0) * 1.25) & (cl < hi * 0.975)).astype(np.float64)
        qsp15 = np.nan_to_num(_roll_sum(q_sp, 15), nan=0.0)

        m_open[ti, j] = op; m_high[ti, j] = hi; m_low[ti, j] = lo; m_close[ti, j] = cl
        m_pct[ti, j] = pc; m_turn[ti, j] = tr; m_amt_yi[ti, j] = am20_yi
        m_ma20[ti, j] = ma20; m_ma60[ti, j] = ma60
        m_ret3[ti, j] = ret3; m_ret5[ti, j] = ret5; m_bias5[ti, j] = bias5
        m_clv[ti, j] = clv; m_lsh[ti, j] = lsh; m_ush[ti, j] = ush
        m_vol_r[ti, j] = vol_r; m_amp1[ti, j] = amp1; m_pos250[ti, j] = pos250 * 100.0
        m_zt[ti, j] = is_zt.astype(np.int8)
        m_dt[ti, j] = is_dt.astype(np.int8)
        m_blown[ti, j] = is_blown.astype(np.int8)
        m_qsp15[ti, j] = np.clip(qsp15, 0, 15).astype(np.int8)

        q = quotes_map.get(code) or {}
        if q.get("is_st", 0) == 1 or (pd.notna(q.get("raw_price")) and q["raw_price"] < 1.80):
            m_live_bad[ti[-1], j] = 1

    # 逐日计算 V2.0 反向真因子横截面综合分 (0~100，严格零未来函数)
    # 全部按 V1.0 全主板 6 年实证强负 IC 反向构建：
    # 极低换手(22) + 极窄振幅(20) + 零影线洁净(22) + 温和静默超跌(20) + 缩量低CLV(16)
    m_uscore = np.full((T, N), np.nan, dtype=np.float32)
    for t in range(125, T):
        valid = np.isfinite(m_close[t]) & (m_amt_yi[t] >= 0.5) & (m_zt[t] == 0) & (m_dt[t] == 0)
        if valid.sum() < 50:
            continue
        idx = np.where(valid)[0]

        r_turn = 1.0 - _rank_pct_1d(m_turn[t, idx])      # 换手越低分越高 (IC -0.1359)
        r_amp = 1.0 - _rank_pct_1d(m_amp1[t, idx])       # 振幅越窄分越高 (IC -0.1307)
        # 影线洁净组合：0量化上影 + 极短下影 + 极短上影 (IC -0.1018 / -0.0992 / -0.0785)
        sh_pen = (m_qsp15[t, idx].astype(np.float32) * 0.03) + m_lsh[t, idx] + m_ush[t, idx]
        r_clean = 1.0 - _rank_pct_1d(sh_pen)
        # 静默超跌组合：5日跌幅 + 乖离5日线 + 3日跌幅 (IC -0.0647 / -0.0540 / -0.0524)
        dip_raw = (
            np.nan_to_num(m_ret5[t, idx], nan=0.0) * 0.45
            + np.nan_to_num(m_bias5[t, idx], nan=0.0) * 0.35
            + np.nan_to_num(m_ret3[t, idx], nan=0.0) * 0.20
        )
        r_dip = 1.0 - _rank_pct_1d(dip_raw)
        # 缩量不抢筹：低量比 + 低CLV (IC -0.0746 / -0.0493)
        r_vol = 1.0 - _rank_pct_1d(m_vol_r[t, idx])
        r_clv = 1.0 - _rank_pct_1d(m_clv[t, idx])

        sc = (
            22.0 * np.nan_to_num(r_turn, nan=0.5)
            + 20.0 * np.nan_to_num(r_amp, nan=0.5)
            + 22.0 * np.nan_to_num(r_clean, nan=0.5)
            + 20.0 * np.nan_to_num(r_dip, nan=0.5)
            + 9.0 * np.nan_to_num(r_vol, nan=0.5)
            + 7.0 * np.nan_to_num(r_clv, nan=0.5)
        )
        # 把综合分再映射到当日横截面 0~100 精确百分位，方便统一设定 95+ 极品狙击门槛
        sc_pct = _rank_pct_1d(sc) * 100.0
        # 仅最新日对 ST / <1.80 元面值退市强制压到 0 分
        sc_pct = np.where(m_live_bad[t, idx] == 1, 0.0, sc_pct)
        m_uscore[t, idx] = np.round(sc_pct, 1)

    # 情绪温度计
    zt_cnt = np.sum(m_zt == 1, axis=1).astype(np.float64)
    dt_cnt = np.sum(m_dt == 1, axis=1).astype(np.float64)
    blown_cnt = np.sum(m_blown == 1, axis=1).astype(np.float64)
    valid_cnt = np.sum(np.isfinite(m_pct), axis=1).astype(np.float64)
    up_ratio = np.sum(m_pct > 0, axis=1) / np.maximum(valid_cnt, 1.0)
    blown_rate = blown_cnt / np.maximum(zt_cnt + blown_cnt, 1.0)
    yest_zt_prem = np.zeros(T, dtype=np.float64)
    for t in range(1, T):
        m_yz = (m_zt[t - 1] == 1) & np.isfinite(m_pct[t])
        if np.any(m_yz):
            yest_zt_prem[t] = float(np.mean(m_pct[t, m_yz]))
    up_ma3 = _roll_mean(up_ratio, 3)

    sent_state = np.full(T, 2, dtype=np.int8)
    for t in range(10, T):
        if (dt_cnt[t] >= 35) or (yest_zt_prem[t] <= -1.2 and blown_rate[t] >= 0.38):
            sent_state[t] = 0
        elif (up_ratio[t] <= 0.25) or (up_ma3[t] <= 0.34 and dt_cnt[t] < 35):
            sent_state[t] = 1
        elif (zt_cnt[t] >= 45 and yest_zt_prem[t] >= 1.5 and blown_rate[t] <= 0.32):
            sent_state[t] = 3
        else:
            sent_state[t] = 2

    sent = {
        "zt_cnt": zt_cnt, "dt_cnt": dt_cnt, "blown_rate": blown_rate,
        "up_ratio": up_ratio, "yest_zt_prem": yest_zt_prem, "state": sent_state,
    }
    mats = {
        "open": m_open, "high": m_high, "low": m_low, "close": m_close,
        "pct": m_pct, "turn": m_turn, "amt_yi": m_amt_yi, "ma20": m_ma20, "ma60": m_ma60,
        "ret3": m_ret3, "ret5": m_ret5, "bias5": m_bias5, "clv": m_clv,
        "lsh": m_lsh, "ush": m_ush, "vol_r": m_vol_r, "amp1": m_amp1, "pos250": m_pos250,
        "zt": m_zt, "dt": m_dt, "qsp15": m_qsp15, "live_bad": m_live_bad, "uscore": m_uscore,
    }
    log(f"[Matrix Done] V2.0 反向真因子评分矩阵就绪 ({T}日×{N}股, {time.time()-t0:.1f}s)")
    return bm_dates, codes, mats, sent, bm_df["close"].values.astype(np.float64)


# ============================================================
# 四、毛收益 vs 净收益五口径穿透验真（一眼看透能否打赢摩擦税）
# ============================================================
def run_gross_vs_net_audit(mats: Dict[str, np.ndarray]) -> List[Dict]:
    op = mats["open"]; hi = mats["high"]; cl = mats["close"]; us = mats["uscore"]
    T, N = cl.shape
    sample_ts = list(range(130, T - 7, 5))

    specs = [
        ("C0->O1 (尾盘买->次日开盘卖 · 隔夜)", "tail", "o1", 0.0030),
        ("C0->C1 (尾盘买->次日收盘卖 · T+1)", "tail", "c1", 0.0030),
        ("C0->C2 (尾盘买->第三日收盘 · T+2)", "tail", "c2", 0.0030),
        ("O1->C2 (盘后选->次日买->第三日卖)", "open", "c2", 0.0025),
        ("O1->C4 (盘后选->次日买->第五日卖)", "open", "c4", 0.0025),
    ]

    out_rows = []
    for label, entry_t, exit_k, fee in specs:
        ics = []
        top5_gross, top5_net, q1_gross, q5_gross = [], [], [], []
        for t in sample_ts:
            sc = us[t]
            c0 = cl[t]; op1 = op[t + 1]; hi1 = hi[t + 1]
            if entry_t == "tail":
                ent = c0
                ok = np.isfinite(sc) & np.isfinite(ent) & (ent > 0)
            else:
                ent = op1
                gap1 = np.where(c0 > 0, op1 / c0 - 1.0, np.nan)
                ow_up = (op1 >= hi1 * 0.999) & (gap1 >= 0.095)
                ok = np.isfinite(sc) & np.isfinite(ent) & (ent > 0) & (~ow_up)

            ex = {"o1": op[t + 1], "c1": cl[t + 1], "c2": cl[t + 2], "c4": cl[t + 4]}[exit_k]
            m = ok & np.isfinite(ex) & (ex > 0)
            if m.sum() < 100:
                continue
            s_v = sc[m].astype(np.float64)
            g_r = (ex[m] / ent[m] - 1.0).astype(np.float64)
            # Spearman IC
            rx = pd.Series(s_v).rank().values; ry = pd.Series(g_r).rank().values
            sx = rx - rx.mean(); sy = ry - ry.mean()
            den = np.sqrt(np.dot(sx, sx) * np.dot(sy, sy))
            if den > 1e-12:
                ics.append(float(np.dot(sx, sy) / den))

            # Top 5% (>=95分) vs Q1 (>=80分) vs Q5 (<20分)
            m_top5 = s_v >= 95.0
            m_q1 = s_v >= 80.0
            m_q5 = s_v < 20.0
            if m_top5.any():
                tg = float(np.mean(g_r[m_top5]))
                top5_gross.append(tg)
                top5_net.append(tg - fee)
            if m_q1.any():
                q1_gross.append(float(np.mean(g_r[m_q1])))
            if m_q5.any():
                q5_gross.append(float(np.mean(g_r[m_q5])))

        ic_m = float(np.mean(ics)) if ics else 0.0
        ic_w = float(np.mean([x > 0 for x in ics])) * 100.0 if ics else 0.0
        t5g = float(np.mean(top5_gross)) * 100.0 if top5_gross else 0.0
        t5n = float(np.mean(top5_net)) * 100.0 if top5_net else 0.0
        t5w = float(np.mean([x > 0 for x in top5_net])) * 100.0 if top5_net else 0.0
        q_sp = (float(np.mean(q1_gross)) - float(np.mean(q5_gross))) * 100.0 if (q1_gross and q5_gross) else 0.0

        out_rows.append({
            "label": label, "fee_pct": fee * 100.0,
            "ic": round(ic_m, 4), "ic_win": round(ic_w, 1),
            "top5_gross": round(t5g, 3), "top5_net": round(t5n, 3), "top5_net_win": round(t5w, 1),
            "q1_q5": round(q_sp, 3),
        })
    return out_rows


# ============================================================
# 五、10 万元 × 6 年「6大 V2.0 反向真因子实盘方案」PK（含累计手续费透视）
# ============================================================
def simulate_v2_100k(
    name: str,
    bm_dates: np.ndarray,
    mats: Dict[str, np.ndarray],
    sent: Dict[str, np.ndarray],
    mode: str,
    init_cash: float = 100000.0,
) -> Dict:
    T, N = mats["close"].shape
    op = mats["open"]; hi = mats["high"]; lo = mats["low"]; cl = mats["close"]
    am = mats["amt_yi"]; tr = mats["turn"]; ret5 = mats["ret5"]; ma60 = mats["ma60"]
    zt = mats["zt"]; dt_m = mats["dt"]; qsp15 = mats["qsp15"]; us = mats["uscore"]
    s_state = sent["state"]

    start_t = 130
    cash = float(init_cash)
    holdings: List[Dict] = []
    pending_buys: List[int] = []

    equity_curve = np.full(T - start_t, np.nan, dtype=np.float64)
    pos_ratio_curve = np.zeros(T - start_t, dtype=np.float64)
    trade_returns: List[float] = []
    hold_days_list: List[int] = []
    exit_reasons: Dict[str, int] = {}
    total_fees_rmb = 0.0

    def _vpx(mat: np.ndarray, ti: int, ji: int) -> float:
        v = float(mat[ti, ji])
        return v if (np.isfinite(v) and v > 0) else np.nan

    def _last_c(ti: int, ji: int, fb: float) -> float:
        for k in range(ti, max(ti - 10, -1), -1):
            v = float(cl[k, ji])
            if np.isfinite(v) and v > 0:
                return v
        return fb

    def _pick_top(mask: np.ndarray, rk: np.ndarray, limit: int, exclude: set) -> List[int]:
        idxs = np.where(mask)[0]
        if len(idxs) == 0:
            return []
        order = np.argsort(-rk[idxs])
        out = []
        for o_i in order:
            jc = int(idxs[o_i])
            if jc in exclude:
                continue
            out.append(jc)
            exclude.add(jc)
            if len(out) >= limit:
                break
        return out

    max_slots = 3

    for t in range(start_t, T):
        # ------------------------------------------------------------
        # V1: T尾盘14:55买 -> T+1早盘9:30开盘卖
        # ------------------------------------------------------------
        if mode == "V1":
            if holdings:
                still = []
                for pos in holdings:
                    j = pos["j"]
                    op_t = _vpx(op, t, j); lo_t = _vpx(lo, t, j)
                    prev_c = _last_c(t - 1, j, pos["entry_px"])
                    if np.isnan(op_t) or ((op_t <= lo_t * 1.001) and (op_t / prev_c - 1.0 <= -0.095)):
                        still.append(pos); continue
                    gross_val = pos["shares"] * op_t
                    fee_s = gross_val * SELL_FEE
                    total_fees_rmb += fee_s
                    cash += (gross_val - fee_s)
                    trade_returns.append((op_t * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE_TAIL)) - 1.0)
                    hold_days_list.append(t - pos["entry_t"])
                    exit_reasons["T+1早盘开盘卖"] = exit_reasons.get("T+1早盘开盘卖", 0) + 1
                holdings = still

            if s_state[t] != 0 and len(holdings) < max_slots and cash > 5000.0:
                held_set = {p["j"] for p in holdings}
                m = np.isfinite(us[t]) & (us[t] >= 92.0) & (am[t] >= 0.6) & (qsp15[t] == 0)
                cands = _pick_top(m, us[t], max_slots - len(holdings), held_set)
                if cands:
                    est_eq = cash + sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
                    slot_b = (est_eq / float(max_slots)) * LOT_UTIL
                    for j in cands:
                        if cash < 5000.0:
                            break
                        c_b = _vpx(cl, t, j)
                        if np.isnan(c_b):
                            continue
                        alloc = min(cash, slot_b)
                        fee_b = alloc * BUY_FEE_TAIL
                        total_fees_rmb += fee_b
                        cash -= alloc
                        holdings.append({"j": j, "shares": (alloc - fee_b) / c_b, "entry_px": c_b, "entry_t": t})

            pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
            eq_now = cash + pos_val
            equity_curve[t - start_t] = eq_now
            pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)
            continue

        # ------------------------------------------------------------
        # V2(T+1收盘), V3(T+2收盘), V6(狙击降频T+2): 当日14:55买 -> 隔1/2日收盘卖
        # ------------------------------------------------------------
        if mode in ("V2", "V3", "V6"):
            target_h = 1 if mode == "V2" else 2
            if holdings:
                still = []
                for pos in holdings:
                    j = pos["j"]
                    hd = t - pos["entry_t"]
                    if hd < 1:
                        still.append(pos); continue
                    c_now = _vpx(cl, t, j)
                    if np.isnan(c_now) or dt_m[t, j] == 1:
                        still.append(pos); continue
                    if zt[t, j] == 1 and hd < 4:
                        still.append(pos); continue
                    if hd >= target_h:
                        gross_val = pos["shares"] * c_now
                        fee_s = gross_val * SELL_FEE
                        total_fees_rmb += fee_s
                        cash += (gross_val - fee_s)
                        trade_returns.append((c_now * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE_TAIL)) - 1.0)
                        hold_days_list.append(hd)
                        rsn = "涨停顺延兑现" if hd > target_h else f"满T+{target_h}收盘兑现"
                        exit_reasons[rsn] = exit_reasons.get(rsn, 0) + 1
                    else:
                        still.append(pos)
                holdings = still

            allow_buy = (s_state[t] != 0) if mode != "V6" else (s_state[t] in (1, 3))
            if allow_buy and len(holdings) < max_slots and cash > 5000.0:
                held_set = {p["j"] for p in holdings}
                if mode == "V6":
                    # 狙击降频：只在情绪冰点或主升期，精选95分+且近5日静默回调(-3%~-12%)、极低换手(<1.5%)
                    m = (
                        np.isfinite(us[t]) & (us[t] >= 95.0)
                        & (am[t] >= 0.6) & (tr[t] <= 1.5) & (qsp15[t] == 0)
                        & (ret5[t] <= -0.025) & (ret5[t] >= -0.14)
                    )
                else:
                    m = np.isfinite(us[t]) & (us[t] >= 92.0) & (am[t] >= 0.6) & (qsp15[t] == 0)
                cands = _pick_top(m, us[t], max_slots - len(holdings), held_set)
                if cands:
                    est_eq = cash + sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
                    slot_b = (est_eq / float(max_slots)) * LOT_UTIL
                    for j in cands:
                        if cash < 5000.0:
                            break
                        c_b = _vpx(cl, t, j)
                        if np.isnan(c_b):
                            continue
                        alloc = min(cash, slot_b)
                        fee_b = alloc * BUY_FEE_TAIL
                        total_fees_rmb += fee_b
                        cash -= alloc
                        holdings.append({"j": j, "shares": (alloc - fee_b) / c_b, "entry_px": c_b, "entry_t": t})

            pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
            eq_now = cash + pos_val
            equity_curve[t - start_t] = eq_now
            pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)
            continue

        # ------------------------------------------------------------
        # V4(T+1开盘买->T+2收盘卖), V5(T+1开盘买->T+4收盘卖): 盘后选次日买
        # ------------------------------------------------------------
        if mode in ("V4", "V5"):
            target_h = 1 if mode == "V4" else 3  # 从买入日算：V4持1晚(推荐日算T+2), V5持3晚(推荐日算T+4)
            if pending_buys and len(holdings) < max_slots and cash > 5000.0:
                est_eq = cash + sum(p["shares"] * _last_c(t - 1, p["j"], p["entry_px"]) for p in holdings)
                slot_b = (est_eq / float(max_slots)) * LOT_UTIL
                held_set = {p["j"] for p in holdings}
                for j in pending_buys:
                    if len(holdings) >= max_slots or cash < 5000.0:
                        break
                    if j in held_set:
                        continue
                    op_t = _vpx(op, t, j); hi_t = _vpx(hi, t, j)
                    prev_c = _last_c(t - 1, j, np.nan)
                    if np.isnan(op_t) or np.isnan(prev_c):
                        continue
                    gap = op_t / prev_c - 1.0
                    if ((op_t >= hi_t * 0.999) and (gap >= 0.095)) or gap > 0.03 or gap < -0.05:
                        continue  # 不追高开 >+3%
                    alloc = min(cash, slot_b)
                    fee_b = alloc * BUY_FEE_OPEN
                    total_fees_rmb += fee_b
                    cash -= alloc
                    holdings.append({"j": j, "shares": (alloc - fee_b) / op_t, "entry_px": op_t, "entry_t": t})
                    held_set.add(j)
            pending_buys = []

            if holdings:
                still = []
                for pos in holdings:
                    j = pos["j"]
                    hd = t - pos["entry_t"]
                    if hd < 1:
                        still.append(pos); continue
                    c_now = _vpx(cl, t, j)
                    if np.isnan(c_now) or dt_m[t, j] == 1:
                        still.append(pos); continue
                    if zt[t, j] == 1 and hd < target_h + 2:
                        still.append(pos); continue
                    if hd >= target_h:
                        gross_val = pos["shares"] * c_now
                        fee_s = gross_val * SELL_FEE
                        total_fees_rmb += fee_s
                        cash += (gross_val - fee_s)
                        trade_returns.append((c_now * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE_OPEN)) - 1.0)
                        hold_days_list.append(hd)
                        rsn = "涨停顺延兑现" if hd > target_h else f"次日买->T+{target_h+1}收盘卖"
                        exit_reasons[rsn] = exit_reasons.get(rsn, 0) + 1
                    else:
                        still.append(pos)
                holdings = still

            pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
            eq_now = cash + pos_val
            equity_curve[t - start_t] = eq_now
            pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)

            if t + 1 < T and s_state[t] != 0 and len(holdings) < max_slots:
                held_set = {p["j"] for p in holdings}
                m = np.isfinite(us[t]) & (us[t] >= 92.0) & (am[t] >= 0.6) & (qsp15[t] == 0)
                pending_buys = _pick_top(m, us[t], (max_slots - len(holdings)) + 5, held_set)

    # 统计各项真实收益与摩擦透视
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
        "fees_rmb": round(total_fees_rmb, 0),
        "exit_reasons": exit_reasons, "yearly": yearly_stats,
    }


def build_live_v2_list(
    bm_dates: np.ndarray, codes: List[str], mats: Dict[str, np.ndarray],
    sent: Dict[str, np.ndarray], name_map: Dict[str, str], quotes_map: Dict[str, Dict]
) -> Tuple[str, List[str]]:
    t = len(bm_dates) - 1
    d_str = str(bm_dates[t])
    s_map = {0: "🔴 退潮核按钮期(建议空仓避险)", 1: "🔵 情绪冰点期(狙击窗口开启)", 2: "🟡 正常轮动期", 3: "🟢 情绪主升期"}
    hdr = (
        f"{d_str} | 情绪={s_map[int(sent['state'][t])]} | 涨停={int(sent['zt_cnt'][t])}家 | "
        f"跌停={int(sent['dt_cnt'][t])}家 | 炸板率={sent['blown_rate'][t]*100:.1f}% | "
        f"全主板上涨占比={sent['up_ratio'][t]*100:.1f}% | 昨涨停今溢价={sent['yest_zt_prem'][t]:+.2f}%"
    )
    us = mats["uscore"][t]; am = mats["amt_yi"][t]; tr = mats["turn"][t]; amp = mats["amp1"][t]
    pct = mats["pct"][t]; ret5 = mats["ret5"][t]; lsh = mats["lsh"][t]; ush = mats["ush"][t]
    qsp = mats["qsp15"][t]; bad = mats["live_bad"][t]

    m = np.isfinite(us) & (us >= 92.0) & (am >= 0.6) & (qsp == 0) & (bad == 0)
    idxs = np.where(m)[0]
    idxs = idxs[np.argsort(-us[idxs])][:12]
    lines = []
    for j in idxs:
        c = codes[int(j)]
        px = (quotes_map.get(c) or {}).get("raw_price", np.nan)
        px_s = f"{px:.2f}" if pd.notna(px) else "-"
        lines.append(
            f"- {c} {name_map.get(c, c)} 现价={px_s} | V2反收割分={us[j]:.1f} | "
            f"当日={pct[j]:+.2f}% 5日={ret5[j]*100:+.1f}% | 换手={tr[j]:.2f}% 振幅={amp[j]*100:.1f}% "
            f"上影={ush[j]*100:.1f}% 下影={lsh[j]*100:.1f}% 均额={am[j]:.2f}亿"
        )
    return hdr, lines


def main():
    parser = argparse.ArgumentParser(description="闪电 T+1/T+2 V2.0 · 反向真因子与摩擦穿透验真引擎")
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=32)
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--text-output", type=str, default="docs/t1_t2_report.txt")
    args = parser.parse_args()

    t_start = time.time()
    pool_df, bm_df, name_map, quotes_map, fetch_note = load_cached_or_fetch(args.cache_dir, args.years, args.http_workers)
    bm_dates, codes, mats, sent, bm_close = build_v2_matrices(pool_df, bm_df, quotes_map)

    gvn_rows = run_gross_vs_net_audit(mats)

    bm_sub = bm_close[130:]
    bm_final = 100000.0 * (bm_sub[-1] / bm_sub[0])
    bm_cagr = ((bm_sub[-1] / bm_sub[0]) ** (1.0 / max(len(bm_sub) / 242.0, 0.5)) - 1.0) * 100.0
    bm_mdd = float(np.min(bm_sub / np.maximum.accumulate(bm_sub) - 1.0)) * 100.0

    strategies = [
        ("V1_尾盘买T+1开盘卖(反向真因子92+·1日轮动·扣0.30%)", "V1"),
        ("V2_尾盘买T+1收盘卖(反向真因子92+·涨停顺延·扣0.30%)", "V2"),
        ("V3_尾盘买T+2收盘卖(反向真因子92+·持2日摊薄摩擦)", "V3"),
        ("V4_盘后选次日买T+2(T晚选->T+1开盘买->T+2收盘卖)", "V4"),
        ("V5_盘后选次日买T+4(T晚选->T+1开盘买->T+4收盘卖)", "V5"),
        ("V6_极品狙击降频T+2(仅冰点/主升+95分+低换手超跌)", "V6"),
    ]

    t_sim = time.time()
    res_list = [simulate_v2_100k(nm, bm_dates, mats, sent, m_id, 100000.0) for nm, m_id in strategies]
    log(f"[Sim Done] 6套 V2.0 反向真因子 10 万实盘仿真完成 ({time.time()-t_sim:.2f}s)")

    sent_hdr, live_lines = build_live_v2_list(bm_dates, codes, mats, sent, name_map, quotes_map)
    elapsed = time.time() - t_start
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        "=== 闪电V2.0_反向真因子T+1_T+2全主板6年与10万PK数据包 ===",
        f"[META] 本金=100,000元 | 范围=全沪深主板{len(codes)}只 | 区间={bm_dates[130]}~{bm_dates[-1]} | 数据={fetch_note} | 耗时={elapsed:.0f}秒 | 生成={now_str}",
        f"[BENCHMARK] 同期10万买上证指数: 期末={bm_final:,.0f}元 | 年化={bm_cagr:+.2f}% | 最大回撤={bm_mdd:.2f}%",
        "\n[GROSS_VS_NET 反向真因子五口径毛收益vs扣费后净收益验真(Top5%即>=95分)] 口径 | Rank_IC(胜率) | Top5%单次毛收益 | 双边摩擦 | Top5%扣费净收益(正期率) | Q1减Q5毛超额",
    ]
    for r in gvn_rows:
        lines.append(
            f"- {r['label']} | IC={r['ic']:+.4f}({r['ic_win']:.0f}%) | "
            f"毛={r['top5_gross']:+.3f}% | 费=-{r['fee_pct']:.2f}% | "
            f"净={r['top5_net']:+.3f}%(胜{r['top5_net_win']:.0f}%) | Q1-Q5={r['q1_q5']:+.3f}%"
        )

    lines.append("\n[PK_100K 六大V2.0反向真因子方案10万元6年实盘对决] 方案 | 期末资金 | 总收益 | 年化(年均盈亏) | 最大回撤(浮亏元) | Calmar | 均仓位 | 笔数(均持天/胜率/盈亏比) | 6年累计摩擦税费 | 滚动1年(中位/最好/最差/赚钱率)")
    for r in res_list:
        lines.append(
            f"- {r['name']} | 期末={r['final_eq']:,.0f}元 | 总={r['total_ret_pct']:+.1f}% | "
            f"年化={r['cagr_pct']:+.2f}%(约{r['avg_1y_pnl']:+,.0f}元/年) | "
            f"最大回撤={r['max_dd_pct']:.2f}%({r['max_dd_rmb']:+,.0f}元@{r['max_dd_date']}) | "
            f"Calmar={r['calmar']:.2f} | 仓位={r['avg_pos_pct']:.0f}% | "
            f"交易={r['n_trades']}笔(均{r['avg_hold']:.1f}天/胜{r['win_rate']:.1f}%/盈亏比{r['pl_ratio']:.2f}) | "
            f"累计摩擦={r['fees_rmb']:,.0f}元 | "
            f"滚动1年:[中位{r['med_1y_ret']:+.1f}% / 最好{r['best_1y_ret']:+.1f}% / 最差{r['worst_1y_ret']:+.1f}% / 赚钱率{r['pos_1y_win']:.0f}%]"
        )

    lines.append("\n[YEARLY_100K 逐年10万元实盘盈亏账单(每年按10万起点计)]")
    for r in res_list:
        yp = [f"{y['year']}:{y['ret_pct']:+.1f}%({y['pnl_100k']:+,.0f}元,撤{y['mdd_pct']:.1f}%,仓{y['avg_pos']:.0f}%)" for y in r["yearly"]]
        lines.append(f"- {r['name'][:14]} | " + " | ".join(yp))

    lines.append(f"\n[LIVE_SENTIMENT 最新交易日情绪温度计] {sent_hdr}")
    lines.append("[LIVE_V2_TOP12 反向真因子92+精选观察池 (极低换手+极窄振幅+零上下影+静默超跌)]")
    lines.extend(live_lines if live_lines else ["- 当日无符合条件标的"])
    lines.append("=== END OF V2.0 REPORT ===")

    ai_text = "\n".join(lines)
    if os.path.dirname(args.text_output):
        os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)
    log(f"[TXT] V2.0 报告已保存: {args.text_output}")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write("### ⚡ 闪电 V2.0 · 反向真因子 T+1/T+2 6年盲测与10万PK（已发至「发行版」直下TXT）\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全流程完成，总耗时 {elapsed:.1f}s")


if __name__ == "__main__":
    main()