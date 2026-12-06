#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
闪电 T+1/T+2 终极引擎 (覆盖原 evaluator_v15_sim.py)
专为 A 股沪深主板 T+1 / T+2 超短线实战打造：
  - 路线 A（当天尾盘买 -> 第二天卖）：T日 14:55 买 -> T+1 早盘开盘卖 或 T+1 收盘卖（扣 0.30% 重摩擦）
  - 路线 B（盘后选次日买 -> 第三天卖）：T日盘后选 -> T+1 早盘开盘买 -> T+2 收盘卖（扣 0.25% 摩擦）
核心硬核功能（0秒复用全主板 3,190 只 × 6 年缓存，总耗时约 20 秒）：
  1) 全主板 12 大超短因子「三口径」独立 Rank IC 体检：
       - 隔夜口径 (C0 -> O1, T尾盘买/T+1开盘卖)
       - 尾盘隔日 (C0 -> C1, T尾盘买/T+1收盘卖)
       - 次日T+2  (O1 -> C2, T+1开盘买/T+2收盘卖)
     一针见血看清：到底该在早盘9:30卖，还是尾盘14:55卖？到底该尾盘潜伏，还是次日早盘买？
  2) 10 万元 × 6 年「6大 T+1/T+2 超短流派」严格实盘资金曲线 PK（逐年盈亏精确到元）：
       - M1 [尾盘急跌金针 · T+1早盘开盘卖] (C0买 -> O1卖，1天1轮，极致防跳水)
       - M2 [尾盘急跌金针 · T+1收盘卖]     (C0买 -> C1卖，涨停顺延，对比M1看早盘卖还是尾盘卖更赚)
       - M3 [尾盘趋势首阴 · T+2两日快打]   (C0买 -> C2卖，趋势未坏首阴低吸拿2天)
       - M4 [尾盘强势抢筹 · T+1隔日溢价]   (C0买低位放量光头阳 -> C1卖，测动量抢筹 vs 反转低吸)
       - M5 [盘后选次日买 · T+2隔日反包]   (T晚选 -> T+1开盘买 -> T+2收盘卖，适合白天上班没空盯盘)
       - M6 [情绪冰点狙击 · 平时空仓躲刀]  (仅全主板情绪冰点日14:55出手 -> T+1/T+2兑现，冲击极致胜率与极低回撤)
  3) 最新交易日全主板情绪温度计 + 当日尾盘/明日早盘 T+1/T+2 实战观察池（自动发至 GitHub「发行版」直下 TXT）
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
BUY_FEE_TAIL = 0.0015    # 当日14:55尾盘买：加重滑点+佣金 0.15%（严控尾盘5分钟漂移）
SELL_FEE = 0.0015        # 卖出：印花税+佣金+滑点 0.15%
LOT_UTIL = 0.97          # 10万本金100股整手下单碎股资金留存损耗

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


# ============================================================
# 二、0 秒复用全主板缓存 + 实时快照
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
# 三、全主板 T+1/T+2 微结构矩阵 + 情绪周期引擎
# ============================================================
def build_t1t2_matrices(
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
    m_ma5 = _f32(); m_ma20 = _f32(); m_ma60 = _f32()
    m_ret3 = _f32(); m_ret5 = _f32(); m_bias5 = _f32()
    m_clv = _f32(); m_lsh = _f32(); m_ush = _f32(); m_vol_r = _f32(); m_amp1 = _f32(); m_pos250 = _f32()
    m_zt = np.zeros((T, N), dtype=np.int8)
    m_dt = np.zeros((T, N), dtype=np.int8)
    m_blown = np.zeros((T, N), dtype=np.int8)
    m_zt15 = np.zeros((T, N), dtype=np.int8)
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

        ma5 = _roll_mean(cl, 5)
        ma20 = _roll_mean(cl, 20)
        ma60 = _roll_mean(cl, 60)
        tr10 = _roll_mean(tr, 10)
        tr20 = _roll_mean(tr, 20)
        am20_yi = _roll_mean(am, 20) / 1e8

        ret3 = _pct_change(cl, 3)
        ret5 = _pct_change(cl, 5)
        bias5 = np.where(ma5 > 0, cl / ma5 - 1.0, np.nan)

        hl_span = np.maximum(hi - lo, 1e-6)
        clv = (cl - lo) / hl_span
        body_top = np.maximum(op, cl)
        body_bot = np.minimum(op, cl)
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
        zt15 = np.nan_to_num(_roll_sum(is_zt.astype(np.float64), 15), nan=0.0)
        q_sp = ((ush > 0.025) & (tr > np.nan_to_num(tr20, nan=999.0) * 1.25) & (cl < hi * 0.975)).astype(np.float64)
        qsp15 = np.nan_to_num(_roll_sum(q_sp, 15), nan=0.0)

        m_open[ti, j] = op; m_high[ti, j] = hi; m_low[ti, j] = lo; m_close[ti, j] = cl
        m_pct[ti, j] = pc; m_turn[ti, j] = tr; m_amt_yi[ti, j] = am20_yi
        m_ma5[ti, j] = ma5; m_ma20[ti, j] = ma20; m_ma60[ti, j] = ma60
        m_ret3[ti, j] = ret3; m_ret5[ti, j] = ret5; m_bias5[ti, j] = bias5
        m_clv[ti, j] = clv; m_lsh[ti, j] = lsh; m_ush[ti, j] = ush
        m_vol_r[ti, j] = vol_r; m_amp1[ti, j] = amp1; m_pos250[ti, j] = pos250 * 100.0
        m_zt[ti, j] = is_zt.astype(np.int8)
        m_dt[ti, j] = is_dt.astype(np.int8)
        m_blown[ti, j] = is_blown.astype(np.int8)
        m_zt15[ti, j] = np.clip(zt15, 0, 15).astype(np.int8)
        m_qsp15[ti, j] = np.clip(qsp15, 0, 15).astype(np.int8)

        q = quotes_map.get(code) or {}
        if q.get("is_st", 0) == 1 or (pd.notna(q.get("raw_price")) and q["raw_price"] < 1.80):
            m_live_bad[ti[-1], j] = 1

    zt_cnt = np.sum(m_zt == 1, axis=1).astype(np.float64)
    dt_cnt = np.sum(m_dt == 1, axis=1).astype(np.float64)
    blown_cnt = np.sum(m_blown == 1, axis=1).astype(np.float64)
    valid_cnt = np.sum(np.isfinite(m_pct), axis=1).astype(np.float64)
    up_ratio = np.sum(m_pct > 0, axis=1) / np.maximum(valid_cnt, 1.0)
    blown_rate = blown_cnt / np.maximum(zt_cnt + blown_cnt, 1.0)

    yest_zt_prem = np.zeros(T, dtype=np.float64)
    for t in range(1, T):
        mask_yz = (m_zt[t - 1] == 1) & np.isfinite(m_pct[t])
        if np.any(mask_yz):
            yest_zt_prem[t] = float(np.mean(m_pct[t, mask_yz]))

    up_ma3 = _roll_mean(up_ratio, 3)
    sent_state = np.full(T, 2, dtype=np.int8)
    for t in range(10, T):
        if (dt_cnt[t] >= 35) or (yest_zt_prem[t] <= -1.2 and blown_rate[t] >= 0.38):
            sent_state[t] = 0  # 退潮核按钮期
        elif (up_ratio[t] <= 0.25) or (up_ma3[t] <= 0.34 and dt_cnt[t] < 35):
            sent_state[t] = 1  # 情绪冰点期
        elif (zt_cnt[t] >= 45 and yest_zt_prem[t] >= 1.5 and blown_rate[t] <= 0.32):
            sent_state[t] = 3  # 情绪主升期
        else:
            sent_state[t] = 2  # 正常轮动期

    sent = {
        "zt_cnt": zt_cnt, "dt_cnt": dt_cnt, "blown_rate": blown_rate,
        "up_ratio": up_ratio, "yest_zt_prem": yest_zt_prem, "state": sent_state,
    }
    mats = {
        "open": m_open, "high": m_high, "low": m_low, "close": m_close,
        "pct": m_pct, "turn": m_turn, "amt_yi": m_amt_yi,
        "ma5": m_ma5, "ma20": m_ma20, "ma60": m_ma60,
        "ret3": m_ret3, "ret5": m_ret5, "bias5": m_bias5,
        "clv": m_clv, "lsh": m_lsh, "ush": m_ush, "vol_r": m_vol_r, "amp1": m_amp1, "pos250": m_pos250,
        "zt": m_zt, "dt": m_dt, "blown": m_blown, "zt15": m_zt15, "qsp15": m_qsp15, "live_bad": m_live_bad,
    }
    log(f"[Matrix Done] 全主板 T+1/T+2 微结构矩阵就绪 ({T}日×{N}股, {time.time()-t0:.1f}s)")
    return bm_dates, codes, mats, sent, bm_df["close"].values.astype(np.float64)


# ============================================================
# 四、12 大超短因子「三口径」独立 IC 体检
#    1) 隔夜 (C0 -> O1): 当天14:55买 -> 第二天9:30开盘卖
#    2) 尾盘隔日 (C0 -> C1): 当天14:55买 -> 第二天收盘卖
#    3) 次日T+2 (O1 -> C2): 第二天开盘买 -> 第三天收盘卖
# ============================================================
def run_t1t2_factor_audit(mats: Dict[str, np.ndarray]) -> List[Dict]:
    t0 = time.time()
    op = mats["open"]; hi = mats["high"]; cl = mats["close"]; am = mats["amt_yi"]
    zt = mats["zt"]; dt_m = mats["dt"]
    T, N = cl.shape
    sample_ts = list(range(130, T - 5, 5))

    factor_defs = [
        ("pct", "当日涨跌幅(负=反转/正=动量)"),
        ("ret3", "3日涨跌幅(负=急跌反抽)"),
        ("ret5", "5日涨跌幅(负=短期错杀)"),
        ("bias5", "乖离5日线(负=远离MA5超跌)"),
        ("clv", "收盘位置CLV(0低~1高,看尾盘抢筹)"),
        ("lsh", "当日长下影(金针探底承接)"),
        ("ush", "当日长上影(抛压/量化砸盘)"),
        ("qsp15", "近15日量化长上影次(负=避收割)"),
        ("vol_r", "当日量比(换手/10日均)"),
        ("turn", "当日换手率%"),
        ("amp1", "当日振幅%"),
        ("zt15", "近15日涨停次数(游资股性)"),
    ]

    ic_store = {k: {"c0_o1": [], "c0_c1": [], "o1_c2": []} for k, _ in factor_defs}

    for t in sample_ts:
        c0 = cl[t]; op1 = op[t + 1]; hi1 = hi[t + 1]; c1 = cl[t + 1]; c2 = cl[t + 2]
        # 口径1&2(尾盘可买): T日非涨跌停 + 流动性>=0.8亿
        tail_ok = np.isfinite(c0) & (c0 > 0) & (am[t] >= 0.8) & (zt[t] == 0) & (dt_m[t] == 0)
        # 口径3(次日开盘可买): T+1非一字涨停
        gap1 = np.where(c0 > 0, op1 / c0 - 1.0, np.nan)
        ow_up = (op1 >= hi1 * 0.999) & (gap1 >= 0.095)
        open_ok = np.isfinite(op1) & (op1 > 0) & (am[t] >= 0.8) & (~ow_up)

        r_c0_o1 = np.where(tail_ok & np.isfinite(op1), (op1 / c0 - 1.0) - 0.0030, np.nan)
        r_c0_c1 = np.where(tail_ok & np.isfinite(c1), (c1 / c0 - 1.0) - 0.0030, np.nan)
        r_o1_c2 = np.where(open_ok & np.isfinite(c2), (c2 / op1 - 1.0) - 0.0025, np.nan)

        targets = {"c0_o1": r_c0_o1, "c0_c1": r_c0_c1, "o1_c2": r_o1_c2}
        for fk, _ in factor_defs:
            fv = mats[fk][t].astype(np.float64)
            for tk, y_arr in targets.items():
                m = np.isfinite(fv) & np.isfinite(y_arr)
                if m.sum() >= 100:
                    rx = pd.Series(fv[m]).rank().values
                    ry = pd.Series(y_arr[m]).rank().values
                    sx = rx - rx.mean(); sy = ry - ry.mean()
                    den = np.sqrt(np.dot(sx, sx) * np.dot(sy, sy))
                    if den > 1e-12:
                        ic_store[fk][tk].append(float(np.dot(sx, sy) / den))

    rows = []
    for fk, lbl in factor_defs:
        def _st(lst):
            if not lst:
                return 0.0, 0.0
            a = np.array(lst)
            return round(float(a.mean()), 4), round(float((a > 0).mean()) * 100.0, 1)

        c_o1, w_o1 = _st(ic_store[fk]["c0_o1"])
        c_c1, w_c1 = _st(ic_store[fk]["c0_c1"])
        c_o2, w_o2 = _st(ic_store[fk]["o1_c2"])
        rows.append({
            "label": lbl,
            "ic_o1": c_o1, "w_o1": w_o1,
            "ic_c1": c_c1, "w_c1": w_c1,
            "ic_o2": c_o2, "w_o2": w_o2,
        })
    log(f"[Factor Audit] 12大因子三口径(隔夜/尾盘T+1/次日T+2)IC验真完成 ({len(sample_ts)}期, {time.time()-t0:.1f}s)")
    return rows


# ============================================================
# 五、10 万元 × 6 年「6大 T+1/T+2 实战流派」严格仿真器
# ============================================================
def simulate_t1t2_100k(
    name: str,
    bm_dates: np.ndarray,
    mats: Dict[str, np.ndarray],
    sent: Dict[str, np.ndarray],
    mode: str,
    init_cash: float = 100000.0,
) -> Dict:
    T, N = mats["close"].shape
    op = mats["open"]; hi = mats["high"]; lo = mats["low"]; cl = mats["close"]
    pct = mats["pct"]; tr = mats["turn"]; am = mats["amt_yi"]
    ma20 = mats["ma20"]; ma60 = mats["ma60"]
    ret3 = mats["ret3"]; ret5 = mats["ret5"]; bias5 = mats["bias5"]
    clv = mats["clv"]; lsh = mats["lsh"]; ush = mats["ush"]; vol_r = mats["vol_r"]
    pos250 = mats["pos250"]; zt = mats["zt"]; dt_m = mats["dt"]; zt15 = mats["zt15"]; qsp15 = mats["qsp15"]
    s_state = sent["state"]

    start_t = 130
    cash = float(init_cash)
    holdings: List[Dict] = []
    pending_sells: Dict[int, str] = {}
    pending_buys: List[Tuple[int, float, float]] = []

    equity_curve = np.full(T - start_t, np.nan, dtype=np.float64)
    pos_ratio_curve = np.zeros(T - start_t, dtype=np.float64)
    trade_returns: List[float] = []
    hold_days_list: List[int] = []
    exit_reasons: Dict[str, int] = {}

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
        # ============================================================
        # 类型 1：M1 (T日14:55尾盘买 -> T+1日早盘9:30开盘卖，同日下午可用回笼资金再买！)
        # ============================================================
        if mode == "M1":
            # 1) 早盘 9:30 开盘卖出昨日尾盘持仓（遇停牌/一字跌停卖不出顺延）
            if holdings:
                still = []
                for pos in holdings:
                    j = pos["j"]
                    op_t = _vpx(op, t, j); lo_t = _vpx(lo, t, j)
                    prev_c = _last_c(t - 1, j, pos["entry_px"])
                    if np.isnan(op_t):
                        still.append(pos); continue
                    if (op_t <= lo_t * 1.001) and (op_t / prev_c - 1.0 <= -0.095):
                        still.append(pos); continue
                    cash += pos["shares"] * op_t * (1.0 - SELL_FEE)
                    trade_returns.append((op_t * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE_TAIL)) - 1.0)
                    hold_days_list.append(t - pos["entry_t"])
                    exit_reasons["T+1早盘开盘兑现"] = exit_reasons.get("T+1早盘开盘兑现", 0) + 1
                holdings = still

            # 2) 当日 14:55 尾盘买入（退潮期空仓避险）
            if s_state[t] != 0 and len(holdings) < max_slots and cash > 5000.0:
                held_set = {p["j"] for p in holdings}
                m1 = (
                    np.isfinite(cl[t]) & (am[t] >= 0.8) & (zt[t] == 0) & (dt_m[t] == 0)
                    & (pct[t] >= -6.5) & (pct[t] <= 2.5)
                    & (ret3[t] <= -0.045) & (ret3[t] >= -0.16)
                    & (cl[t] >= ma60[t] * 0.94)
                    & (lsh[t] >= 0.015) & (clv[t] >= 0.50)
                    & (qsp15[t] == 0) & (ush[t] <= 0.02)
                )
                rk = (-np.nan_to_num(ret3[t], nan=0.0) * 100.0) + (np.nan_to_num(lsh[t], nan=0.0) * 150.0) + (np.nan_to_num(clv[t], nan=0.0) * 5.0)
                cands = _pick_top(m1, rk, max_slots - len(holdings), held_set)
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
                        cash -= alloc
                        holdings.append({"j": j, "shares": (alloc / (1.0 + BUY_FEE_TAIL)) / c_b, "entry_px": c_b, "entry_t": t})

            pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
            eq_now = cash + pos_val
            equity_curve[t - start_t] = eq_now
            pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)
            continue

        # ============================================================
        # 类型 2：M2 / M3 / M4 / M6 (T日14:55尾盘买 -> T+1或T+2收盘卖，涨停延续)
        # ============================================================
        if mode in ("M2", "M3", "M4", "M6"):
            target_hold = 2 if mode == "M3" else 1
            # 1) T 日收盘卖出到期持仓（遵守 A 股 T+1：必须 t > entry_t；跌停卖不出顺延；涨停格局顺延）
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
                    cur_r = c_now / pos["entry_px"] - 1.0
                    # 今日涨停不卖（次日继续享溢价，最多顺延至3天）
                    if zt[t, j] == 1 and hd < 3:
                        still.append(pos); continue
                    # M3(拿2天): 第1天若大跌<=-5%提前止损或大涨>=+7%提前止盈
                    should_sell = (hd >= target_hold)
                    rsn = f"满T+{target_hold}收盘兑现"
                    if hd < target_hold:
                        if cur_r <= -0.05:
                            should_sell = True; rsn = "T+1硬止损(-5%)"
                        elif cur_r >= 0.07:
                            should_sell = True; rsn = "T+1冲高止盈(+7%)"
                    elif hd > target_hold:
                        rsn = "涨停/顺延止盈"
                    if should_sell:
                        cash += pos["shares"] * c_now * (1.0 - SELL_FEE)
                        trade_returns.append((c_now * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE_TAIL)) - 1.0)
                        hold_days_list.append(hd)
                        exit_reasons[rsn] = exit_reasons.get(rsn, 0) + 1
                    else:
                        still.append(pos)
                holdings = still

            # 2) T 日 14:55 尾盘买入（严格防涨跌停不可买）
            allow_buy = (s_state[t] == 1) if mode == "M6" else (s_state[t] != 0)
            if allow_buy and len(holdings) < max_slots and cash > 5000.0:
                held_set = {p["j"] for p in holdings}
                base_t = np.isfinite(cl[t]) & (am[t] >= 0.8) & (zt[t] == 0) & (dt_m[t] == 0)
                cands: List[int] = []

                if mode == "M2":
                    m = (
                        base_t & (pct[t] >= -6.5) & (pct[t] <= 2.5)
                        & (ret3[t] <= -0.045) & (ret3[t] >= -0.16)
                        & (cl[t] >= ma60[t] * 0.94)
                        & (lsh[t] >= 0.015) & (clv[t] >= 0.50)
                        & (qsp15[t] == 0) & (ush[t] <= 0.02)
                    )
                    rk = (-np.nan_to_num(ret3[t], nan=0.0) * 100.0) + (np.nan_to_num(lsh[t], nan=0.0) * 150.0) + (np.nan_to_num(clv[t], nan=0.0) * 5.0)
                    cands = _pick_top(m, rk, max_slots - len(holdings), held_set)

                elif mode == "M3":
                    # 尾盘趋势首阴低吸拿 2 天：站稳 MA20/MA60 多头 + 当日缩量回踩首阴 + 0量化上影
                    m = (
                        base_t & (cl[t] >= ma60[t]) & (ma20[t] >= ma60[t] * 0.98)
                        & (pct[t] <= -1.8) & (pct[t] >= -6.5)
                        & (ret3[t] <= -0.03) & (ret3[t] >= -0.12)
                        & (vol_r[t] <= 1.05) & (qsp15[t] == 0) & (ush[t] <= 0.02)
                    )
                    rk = (-np.nan_to_num(ret3[t], nan=0.0) * 80.0) + (np.nan_to_num(lsh[t], nan=0.0) * 120.0) - np.nan_to_num(vol_r[t], nan=1.0) * 3.0
                    cands = _pick_top(m, rk, max_slots - len(holdings), held_set)

                elif mode == "M4":
                    # 尾盘强势抢筹（动量对照）：低中水位(<65%) + 温和放量 + 涨幅+3%~+7.5% + 光头实体阳(CLV>=0.85) + 0量化上影
                    m = (
                        base_t & (pos250[t] <= 65.0)
                        & (pct[t] >= 3.0) & (pct[t] <= 7.5)
                        & (clv[t] >= 0.85) & (ush[t] <= 0.01)
                        & (vol_r[t] >= 1.3) & (vol_r[t] <= 3.5)
                        & (tr[t] <= 7.0) & (qsp15[t] == 0)
                    )
                    rk = (np.nan_to_num(clv[t], nan=0.5) * 20.0) + (100.0 - np.nan_to_num(pos250[t], nan=50.0)) * 0.3 + np.nan_to_num(pct[t], nan=0.0)
                    cands = _pick_top(m, rk, max_slots - len(holdings), held_set)

                elif mode == "M6":
                    # 情绪冰点狙击（平时空仓，仅冰点日 14:55 抄错杀金针 -> T+1 收盘走）
                    m = (
                        base_t & (pct[t] >= -7.0) & (pct[t] <= 1.5)
                        & (ret5[t] <= -0.08) & (ret5[t] >= -0.22)
                        & (bias5[t] <= -0.03)
                        & (lsh[t] >= 0.015) & (ush[t] <= 0.02) & (qsp15[t] == 0)
                    )
                    rk = (-np.nan_to_num(ret5[t], nan=0.0) * 100.0) + (np.nan_to_num(lsh[t], nan=0.0) * 160.0)
                    cands = _pick_top(m, rk, max_slots - len(holdings), held_set)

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
                        cash -= alloc
                        holdings.append({"j": j, "shares": (alloc / (1.0 + BUY_FEE_TAIL)) / c_b, "entry_px": c_b, "entry_t": t})

            pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
            eq_now = cash + pos_val
            equity_curve[t - start_t] = eq_now
            pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)
            continue

        # ============================================================
        # 类型 3：M5 (T日盘后推荐 -> T+1早盘开盘买 -> T+2收盘卖，上班族专用)
        # ============================================================
        if mode == "M5":
            # 1) 早盘执行昨日盘后推荐的买入（T+1 开盘买，严禁追高开或一字涨停）
            if pending_buys and len(holdings) < max_slots and cash > 5000.0:
                est_eq = cash + sum(p["shares"] * _last_c(t - 1, p["j"], p["entry_px"]) for p in holdings)
                slot_b = (est_eq / float(max_slots)) * LOT_UTIL
                held_set = {p["j"] for p in holdings}
                for j, g_lo, g_hi in pending_buys:
                    if len(holdings) >= max_slots or cash < 5000.0:
                        break
                    if j in held_set:
                        continue
                    op_t = _vpx(op, t, j); hi_t = _vpx(hi, t, j)
                    prev_c = _last_c(t - 1, j, np.nan)
                    if np.isnan(op_t) or np.isnan(prev_c):
                        continue
                    gap = op_t / prev_c - 1.0
                    if ((op_t >= hi_t * 0.999) and (gap >= 0.095)) or gap < g_lo or gap > g_hi:
                        continue
                    alloc = min(cash, slot_b)
                    cash -= alloc
                    holdings.append({"j": j, "shares": (alloc / (1.0 + BUY_FEE_OPEN)) / op_t, "entry_px": op_t, "entry_t": t})
                    held_set.add(j)
            pending_buys = []

            # 2) 收盘卖出 T+2 到期持仓（昨日早盘买的今日收盘正好隔日 T+1，即从推荐日算 T+2 收盘兑现！）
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
                    if zt[t, j] == 1 and hd < 3:
                        still.append(pos); continue
                    cash += pos["shares"] * c_now * (1.0 - SELL_FEE)
                    trade_returns.append((c_now * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + BUY_FEE_OPEN)) - 1.0)
                    hold_days_list.append(hd)
                    rsn = "涨停延续兑现" if hd > 1 else "次日买->第三日收盘卖"
                    exit_reasons[rsn] = exit_reasons.get(rsn, 0) + 1
                holdings = still

            pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
            eq_now = cash + pos_val
            equity_curve[t - start_t] = eq_now
            pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)

            # 3) T 日盘后生成明日早盘买入推荐池
            if t + 1 < T and s_state[t] != 0 and len(holdings) < max_slots:
                held_set = {p["j"] for p in holdings}
                m5 = (
                    np.isfinite(cl[t]) & (am[t] >= 0.8) & (zt[t] == 0) & (dt_m[t] == 0)
                    & ((cl[t] >= ma60[t] * 0.95) | (zt15[t] >= 1))
                    & (ret3[t] <= -0.05) & (ret3[t] >= -0.16)
                    & (bias5[t] <= -0.025)
                    & ((lsh[t] >= 0.015) | (vol_r[t] <= 0.85))
                    & (qsp15[t] == 0) & (ush[t] <= 0.02)
                )
                rk = (-np.nan_to_num(ret3[t], nan=0.0) * 100.0) + (zt15[t] * 3.0) + (np.nan_to_num(lsh[t], nan=0.0) * 130.0)
                top_j = _pick_top(m5, rk, (max_slots - len(holdings)) + 5, held_set)
                pending_buys = [(j, -0.045, 0.015) for j in top_j]

    # 汇总 6 年实盘账单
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
        "exit_reasons": exit_reasons, "yearly": yearly_stats,
    }


def build_live_t1t2_lists(
    bm_dates: np.ndarray, codes: List[str], mats: Dict[str, np.ndarray],
    sent: Dict[str, np.ndarray], name_map: Dict[str, str], quotes_map: Dict[str, Dict]
) -> Tuple[str, List[str], List[str]]:
    t = len(bm_dates) - 1
    d_str = str(bm_dates[t])
    s_map = {0: "🔴 退潮核按钮期(建议空仓避险)", 1: "🔵 情绪冰点期(M6冰点金针最佳狙击窗)", 2: "🟡 正常轮动期(可打T+1/T+2)", 3: "🟢 情绪主升期(积极快打)"}
    hdr = (
        f"{d_str} | 情绪={s_map[int(sent['state'][t])]} | 涨停={int(sent['zt_cnt'][t])}家 | "
        f"跌停={int(sent['dt_cnt'][t])}家 | 炸板率={sent['blown_rate'][t]*100:.1f}% | "
        f"全主板上涨占比={sent['up_ratio'][t]*100:.1f}% | 昨涨停今溢价={sent['yest_zt_prem'][t]:+.2f}%"
    )

    cl = mats["close"][t]; pct = mats["pct"][t]; am = mats["amt_yi"][t]; tr = mats["turn"][t]
    ret3 = mats["ret3"][t]; ret5 = mats["ret5"][t]; bias5 = mats["bias5"][t]
    lsh = mats["lsh"][t]; ush = mats["ush"][t]; clv = mats["clv"][t]; vol_r = mats["vol_r"][t]
    ma60 = mats["ma60"][t]; zt = mats["zt"][t]; dt_m = mats["dt"][t]
    zt15 = mats["zt15"][t]; qsp15 = mats["qsp15"][t]; pos250 = mats["pos250"][t]; bad = mats["live_bad"][t]
    base = np.isfinite(cl) & (am >= 0.8) & (zt == 0) & (dt_m == 0) & (bad == 0)

    def _fmt(j: int) -> str:
        c = codes[j]
        q = quotes_map.get(c) or {}
        px = q.get("raw_price", np.nan)
        px_s = f"{px:.2f}" if pd.notna(px) else "-"
        return (
            f"- {c} {name_map.get(c, c)} 现价={px_s} | 当日={pct[j]:+.2f}% 3日={ret3[j]*100:+.1f}% 5日={ret5[j]*100:+.1f}% | "
            f"下影={lsh[j]*100:.1f}% CLV={clv[j]:.2f} 量比={vol_r[j]:.2f} 换手={tr[j]:.2f}% 均额={am[j]:.2f}亿 水位={pos250[j]:.0f}%"
        )

    # 池 1：尾盘急跌金针 (M1/M2)
    m_tail = (
        base & (pct >= -6.5) & (pct <= 2.5)
        & (ret3 <= -0.045) & (ret3 >= -0.16) & (cl >= ma60 * 0.94)
        & (lsh >= 0.015) & (clv >= 0.50) & (qsp15 == 0) & (ush <= 0.02)
    )
    rk1 = (-np.nan_to_num(ret3, nan=0.0) * 100.0) + (np.nan_to_num(lsh, nan=0.0) * 150.0) + (np.nan_to_num(clv, nan=0.0) * 5.0)
    i1 = np.where(m_tail)[0]; i1 = i1[np.argsort(-rk1[i1])][:8]

    # 池 2：明日早盘平/低开接力 (M5)
    m_open = (
        base & ((cl >= ma60 * 0.95) | (zt15 >= 1))
        & (ret3 <= -0.05) & (ret3 >= -0.16) & (bias5 <= -0.025)
        & ((lsh >= 0.015) | (vol_r <= 0.85)) & (qsp15 == 0) & (ush <= 0.02)
    )
    rk2 = (-np.nan_to_num(ret3, nan=0.0) * 100.0) + (zt15 * 3.0) + (np.nan_to_num(lsh, nan=0.0) * 130.0)
    i2 = np.where(m_open)[0]; i2 = i2[np.argsort(-rk2[i2])][:8]

    return hdr, [_fmt(int(j)) for j in i1], [_fmt(int(j)) for j in i2]


def main():
    parser = argparse.ArgumentParser(description="闪电 T+1/T+2 全主板6年盲测与10万实盘六流派PK引擎")
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=32)
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--text-output", type=str, default="docs/t1_t2_report.txt")
    args = parser.parse_args()

    t_start = time.time()
    pool_df, bm_df, name_map, quotes_map, fetch_note = load_cached_or_fetch(args.cache_dir, args.years, args.http_workers)
    bm_dates, codes, mats, sent, bm_close = build_t1t2_matrices(pool_df, bm_df, quotes_map)

    factor_rows = run_t1t2_factor_audit(mats)

    bm_sub = bm_close[130:]
    bm_final = 100000.0 * (bm_sub[-1] / bm_sub[0])
    bm_cagr = ((bm_sub[-1] / bm_sub[0]) ** (1.0 / max(len(bm_sub) / 242.0, 0.5)) - 1.0) * 100.0
    bm_mdd = float(np.min(bm_sub / np.maximum.accumulate(bm_sub) - 1.0)) * 100.0

    strategies = [
        ("M1_尾盘金针隔夜(T尾盘买->T+1开盘卖·扣0.30%)", "M1"),
        ("M2_尾盘金针隔日(T尾盘买->T+1收盘卖·涨停顺延)", "M2"),
        ("M3_尾盘趋势首阴(T尾盘买->T+2收盘卖·拿2天)", "M3"),
        ("M4_尾盘强势抢筹(T尾盘买光头阳->T+1收盘卖)", "M4"),
        ("M5_盘后选次日买(T晚选->T+1开盘买->T+2收盘卖)", "M5"),
        ("M6_情绪冰点狙击(仅冰点日T尾盘买->T+1卖·平时空仓)", "M6"),
    ]

    t_sim = time.time()
    res_list = [simulate_t1t2_100k(nm, bm_dates, mats, sent, m_id, 100000.0) for nm, m_id in strategies]
    log(f"[Sim Done] 6套 T+1/T+2 10万元实盘仿真完成 ({time.time()-t_sim:.2f}s)")

    st_sub = sent["state"][130:]
    s_dist = (
        f"退潮空仓={np.mean(st_sub==0)*100:.1f}% | 冰点抄底={np.mean(st_sub==1)*100:.1f}% | "
        f"正常轮动={np.mean(st_sub==2)*100:.1f}% | 情绪主升={np.mean(st_sub==3)*100:.1f}%"
    )
    sent_hdr, l_tail, l_open = build_live_t1t2_lists(bm_dates, codes, mats, sent, name_map, quotes_map)

    elapsed = time.time() - t_start
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        "=== 闪电T+1_T+2_全主板6年盲测与10万实盘PK数据包 ===",
        f"[META] 本金=100,000元 | 范围=全沪深主板{len(codes)}只 | 区间={bm_dates[130]}~{bm_dates[-1]} | T+1铁律+涨跌停+碎股+0.25%/0.30%摩擦 | 数据={fetch_note} | 耗时={elapsed:.0f}秒 | 生成={now_str}",
        f"[BENCHMARK] 同期10万买上证指数: 期末={bm_final:,.0f}元 | 年化={bm_cagr:+.2f}% | 最大回撤={bm_mdd:.2f}%",
        f"[SENTIMENT_6Y] 全主板6年短线情绪分布: {s_dist}",
        "\n[FACTORS_3HORIZON 12大超短因子三口径独立IC(看清早盘卖还是尾盘卖、当天买还是次日买)] 因子 | 隔夜(C0->O1) | 尾盘T+1(C0->C1) | 次日T+2(O1->C2)",
    ]
    for r in factor_rows:
        lines.append(
            f"- {r['label']} | C0->O1={r['ic_o1']:+.4f}({r['w_o1']:.0f}%) | "
            f"C0->C1={r['ic_c1']:+.4f}({r['w_c1']:.0f}%) | O1->C2={r['ic_o2']:+.4f}({r['w_o2']:.0f}%)"
        )

    lines.append("\n[PK_100K 六大T+1/T+2流派10万元6年实盘对决] 流派 | 期末资金 | 总收益 | 年化(年均盈亏) | 最大回撤(浮亏元) | Calmar | 均仓位 | 笔数(均持天/胜率/盈亏比) | 滚动1年(中位/最好/最差/赚钱率)")
    for r in res_list:
        lines.append(
            f"- {r['name']} | 期末={r['final_eq']:,.0f}元 | 总={r['total_ret_pct']:+.1f}% | "
            f"年化={r['cagr_pct']:+.2f}%(约{r['avg_1y_pnl']:+,.0f}元/年) | "
            f"最大回撤={r['max_dd_pct']:.2f}%({r['max_dd_rmb']:+,.0f}元@{r['max_dd_date']}) | "
            f"Calmar={r['calmar']:.2f} | 仓位={r['avg_pos_pct']:.0f}% | "
            f"交易={r['n_trades']}笔(均{r['avg_hold']:.1f}天/胜{r['win_rate']:.1f}%/盈亏比{r['pl_ratio']:.2f}) | "
            f"滚动1年:[中位{r['med_1y_ret']:+.1f}% / 最好{r['best_1y_ret']:+.1f}% / 最差{r['worst_1y_ret']:+.1f}% / 赚钱率{r['pos_1y_win']:.0f}%]"
        )

    lines.append("\n[YEARLY_100K 逐年10万元实盘盈亏账单(每年按10万起点计)]")
    for r in res_list:
        yp = [f"{y['year']}:{y['ret_pct']:+.1f}%({y['pnl_100k']:+,.0f}元,撤{y['mdd_pct']:.1f}%,仓{y['avg_pos']:.0f}%)" for y in r["yearly"]]
        lines.append(f"- {r['name'][:12]} | " + " | ".join(yp))

    lines.append("\n[EXIT_BREAKDOWN 真实成交离场分布]")
    for r in res_list:
        ex_s = " ".join(f"{k}:{v}" for k, v in sorted(r["exit_reasons"].items(), key=lambda kv: -kv[1]))
        lines.append(f"- {r['name'][:12]} | {ex_s}")

    lines.append(f"\n[LIVE_SENTIMENT 最新交易日情绪温度计] {sent_hdr}")
    lines.append("[LIVE_TAIL 当日尾盘14:55低吸参考池 (M1/M2: 急跌金针+0量化上影)]")
    lines.extend(l_tail if l_tail else ["- 当日无符合严苛条件的尾盘金针标的"])
    lines.append("\n[LIVE_NEXT_OPEN 明日早盘平/低开买入参考池 (M5: 盘后选->次日买->第三日卖)]")
    lines.extend(l_open if l_open else ["- 当日无符合严苛条件的次日早盘低吸标的"])
    lines.append("=== END OF T+1 T+2 REPORT ===")

    ai_text = "\n".join(lines)
    if os.path.dirname(args.text_output):
        os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)
    log(f"[TXT] 报告已保存: {args.text_output}")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write("### ⚡ 闪电 T+1/T+2 · 全主板 6 年盲测与 10 万 PK 报告（已发布至「发行版」可直下 TXT）\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全流程完成，总耗时 {elapsed:.1f}s")


if __name__ == "__main__":
    main()