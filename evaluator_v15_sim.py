#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
闪电 V4.0 · T+1/T+2「确定性狙击手」全主板6年提纯实验室 (直接覆盖 evaluator_v15_sim.py)
核心哲学（基于 V1.0/V2.0 血泪实证的彻底升维）：
  - 天天做 T+1/T+2 必死于 0.25%-0.30% 双边摩擦税！
  - T+1/T+2 唯一的活路与暴利密码 = 【平时空仓守株待兔 + 只在极少数高确定性错杀/共振点精准狙击】！
  - 只有单笔毛收益期望达到 +1.5%~+3.0%（摩擦的 5~10 倍），T+1/T+2 才能真正实现「收益高、风险小、回撤极低」！

两大核心模块（0秒复用全主板 3,190 只 × 6 年缓存，总耗时约 15 秒）：
  1) [EVENT_EDGE_SCAN] 8 大高确定性 T+1/T+2 狙击事件「全主板6年单笔期望体检表」：
     直接测出每类事件 6 年总共出现多少次、单笔毛收益、扣 0.25%/0.30% 后净收益、真实胜率与盈亏比！
     一眼锁定真正有正期望的“确定性金矿”，砍死所有伪规律！
  2) [SNIPER_100K_PK] 6 套「狙击手」10 万元 × 6 年实盘资金曲线对决（平时空仓，严格T+1/涨跌停/碎股/重摩擦）：
     - S1_极端冰点狙击(全主板暴跌恐慌日14:55出手 -> T+1/T+2卖，平时空仓)
     - S2_主升首阴错杀(MA20>MA60强趋势中突遭-5%~-8.5%洗盘首阴 -> T尾盘买/T+2卖)
     - S3_首板弱转强(昨日实体首板 -> 今日高开+1.5%~+4.5%强共识开盘买 -> T+2卖/涨停格局)
     - S4_极度超跌反抽(4日暴跌-14%+乖离MA5<=-7%+大成交液态股 -> T尾盘买/T+2卖)
     - S5_低波缩量拐点(极低换手+0量化上影+缩量回踩MA20企稳 -> T尾盘买/T+2卖)
     - S6_多信号共振狙击手(S1极端冰点 + S2主升首阴 + S3首板弱转强 联合狙击，无信号坚决空仓)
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
LOT_UTIL = 0.97          # 10万本金100股整手下单碎股资金留存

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
# 三、全主板狙击事件特征矩阵构建
# ============================================================
def build_sniper_matrices(
    pool_df: pd.DataFrame, bm_df: pd.DataFrame, quotes_map: Dict[str, Dict]
) -> Tuple[np.ndarray, List[str], Dict[str, np.ndarray], Dict[str, np.ndarray], np.ndarray]:
    t0 = time.time()
    bm_dates = bm_df["date"].values
    bm_close = bm_df["close"].astype(np.float64).values
    bm_pct = np.zeros(len(bm_close), dtype=np.float64)
    bm_pct[1:] = (bm_close[1:] / np.maximum(bm_close[:-1], 1e-6) - 1.0) * 100.0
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
    m_ret4 = _f32(); m_ret20 = _f32(); m_bias5 = _f32(); m_bias20 = _f32()
    m_vol_r = _f32(); m_amp1 = _f32(); m_pos250 = _f32()
    m_zt = np.zeros((T, N), dtype=np.int8)
    m_zt_real = np.zeros((T, N), dtype=np.int8)
    m_dt = np.zeros((T, N), dtype=np.int8)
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

        ret4 = _pct_change(cl, 4); ret20 = _pct_change(cl, 20)
        bias5 = np.where(ma5 > 0, cl / ma5 - 1.0, np.nan)
        bias20 = np.where(ma20 > 0, cl / ma20 - 1.0, np.nan)
        vol_r = tr / np.maximum(tr10, 0.05)
        amp1 = (hi - lo) / safe_pre

        lo250 = _roll_max_min(lo, 250, False, 120); hi250 = _roll_max_min(hi, 250, True, 120)
        pos250 = (cl - lo250) / np.maximum(hi250 - lo250, 1e-6)

        body_top = np.maximum(op, cl)
        ush = (hi - body_top) / safe_pre
        q_sp = ((ush > 0.025) & (tr > np.nan_to_num(tr20, nan=999.0) * 1.25) & (cl < hi * 0.975)).astype(np.float64)
        qsp15 = np.nan_to_num(_roll_sum(q_sp, 15), nan=0.0)

        is_zt = (pc >= 9.6) & (cl >= hi * 0.998)
        is_ow_zt = is_zt & (op >= hi * 0.998) & (lo >= hi * 0.998)
        is_zt_real = is_zt & (~is_ow_zt)
        is_dt = (pc <= -9.6) & (cl <= lo * 1.002)

        m_open[ti, j] = op; m_high[ti, j] = hi; m_low[ti, j] = lo; m_close[ti, j] = cl
        m_pct[ti, j] = pc; m_turn[ti, j] = tr; m_amt_yi[ti, j] = am20_yi
        m_ma5[ti, j] = ma5; m_ma20[ti, j] = ma20; m_ma60[ti, j] = ma60
        m_ret4[ti, j] = ret4; m_ret20[ti, j] = ret20; m_bias5[ti, j] = bias5; m_bias20[ti, j] = bias20
        m_vol_r[ti, j] = vol_r; m_amp1[ti, j] = amp1; m_pos250[ti, j] = pos250 * 100.0
        m_zt[ti, j] = is_zt.astype(np.int8); m_zt_real[ti, j] = is_zt_real.astype(np.int8)
        m_dt[ti, j] = is_dt.astype(np.int8); m_qsp15[ti, j] = np.clip(qsp15, 0, 15).astype(np.int8)

        q = quotes_map.get(code) or {}
        if q.get("is_st", 0) == 1 or (pd.notna(q.get("raw_price")) and q["raw_price"] < 1.80):
            m_live_bad[ti[-1], j] = 1

    # 全市场极端恐慌冰点日判定（零未来函数，T日14:55实时可见）
    valid_cnt = np.sum(np.isfinite(m_pct), axis=1).astype(np.float64)
    up_ratio = np.sum(m_pct > 0, axis=1) / np.maximum(valid_cnt, 1.0)
    dt_cnt = np.sum(m_dt == 1, axis=1).astype(np.float64)
    zt_cnt = np.sum(m_zt == 1, axis=1).astype(np.float64)
    # 极端恐慌冰点：全主板上涨家数 <= 14% 或 (跌停>=40家 且 上证跌<=-1.2%)
    extreme_panic = (up_ratio <= 0.14) | ((dt_cnt >= 40) & (bm_pct <= -1.2))

    mkt = {
        "up_ratio": up_ratio, "dt_cnt": dt_cnt, "zt_cnt": zt_cnt,
        "bm_pct": bm_pct, "extreme_panic": extreme_panic,
    }
    mats = {
        "open": m_open, "high": m_high, "low": m_low, "close": m_close,
        "pct": m_pct, "turn": m_turn, "amt_yi": m_amt_yi,
        "ma5": m_ma5, "ma20": m_ma20, "ma60": m_ma60,
        "ret4": m_ret4, "ret20": m_ret20, "bias5": m_bias5, "bias20": m_bias20,
        "vol_r": m_vol_r, "amp1": m_amp1, "pos250": m_pos250,
        "zt": m_zt, "zt_real": m_zt_real, "dt": m_dt, "qsp15": m_qsp15, "live_bad": m_live_bad,
    }
    log(f"[Matrix Done] 狙击矩阵构建完成 ({T}日×{N}股, 6年极端恐慌日={int(extreme_panic[130:].sum())}天, {time.time()-t0:.1f}s)")
    return bm_dates, codes, mats, mkt, bm_close


# ============================================================
# 四、8 大狙击事件「单笔毛/净期望」全主板6年体检
# ============================================================
def run_sniper_event_scan(mats: Dict[str, np.ndarray], mkt: Dict[str, np.ndarray]) -> List[Dict]:
    op = mats["open"]; hi = mats["high"]; cl = mats["close"]
    pct = mats["pct"]; tr = mats["turn"]; am = mats["amt_yi"]
    ma20 = mats["ma20"]; ma60 = mats["ma60"]
    ret4 = mats["ret4"]; ret20 = mats["ret20"]; bias5 = mats["bias5"]; bias20 = mats["bias20"]
    vol_r = mats["vol_r"]; amp1 = mats["amp1"]; pos250 = mats["pos250"]
    zt = mats["zt"]; zt_real = mats["zt_real"]; dt_m = mats["dt"]; qsp15 = mats["qsp15"]
    panic = mkt["extreme_panic"]

    T, N = cl.shape
    events = {
        "E1_极端恐慌日_尾盘抄蓝筹/低波(T+1收)": {"g": [], "n": [], "days": 0},
        "E2_极端恐慌日_尾盘抄蓝筹/低波(T+2收)": {"g": [], "n": [], "days": 0},
        "E3_主升多头_首阴急跌-5%~-8.5%(T+1收)": {"g": [], "n": [], "days": 0},
        "E4_主升多头_首阴急跌-5%~-8.5%(T+2收)": {"g": [], "n": [], "days": 0},
        "E5_首板弱转强_次日高开+1.5%~+4.5%(T+2收)": {"g": [], "n": [], "days": 0},
        "E6_4日暴跌-14%+乖离MA5<=-7%(T+1收)": {"g": [], "n": [], "days": 0},
        "E7_4日暴跌-14%+乖离MA5<=-7%(T+2收)": {"g": [], "n": [], "days": 0},
        "E8_极低换手缩量回踩MA20(T+2收)": {"g": [], "n": [], "days": 0},
    }

    for t in range(130, T - 3):
        c0 = cl[t]; c1 = cl[t + 1]; c2 = cl[t + 2]; op1 = op[t + 1]; hi1 = hi[t + 1]
        base_t = np.isfinite(c0) & (c0 > 0) & (am[t] >= 1.0) & (zt[t] == 0) & (dt_m[t] == 0)

        # E1 & E2: 极端恐慌日尾盘低吸（低换手<=1.8%, 0量化上影, 当日跌-2%~-7%）
        if panic[t]:
            m = base_t & (tr[t] <= 1.8) & (qsp15[t] == 0) & (pct[t] <= -2.0) & (pct[t] >= -7.5)
            idx = np.where(m & np.isfinite(c1) & np.isfinite(c2))[0]
            if len(idx) > 0:
                events["E1_极端恐慌日_尾盘抄蓝筹/低波(T+1收)"]["days"] += 1
                events["E2_极端恐慌日_尾盘抄蓝筹/低波(T+2收)"]["days"] += 1
                # 取当日最稳健前5只
                top = idx[np.argsort(tr[t, idx])[:5]]
                g1 = c1[top] / c0[top] - 1.0
                g2 = c2[top] / c0[top] - 1.0
                events["E1_极端恐慌日_尾盘抄蓝筹/低波(T+1收)"]["g"].extend(g1.tolist())
                events["E1_极端恐慌日_尾盘抄蓝筹/低波(T+1收)"]["n"].extend((g1 - 0.0030).tolist())
                events["E2_极端恐慌日_尾盘抄蓝筹/低波(T+2收)"]["g"].extend(g2.tolist())
                events["E2_极端恐慌日_尾盘抄蓝筹/低波(T+2收)"]["n"].extend((g2 - 0.0030).tolist())

        # E3 & E4: 主升多头首阴急跌
        m_dip = (
            base_t & (c0 >= ma60[t]) & (ma20[t] > ma60[t]) & (ret20[t] >= 0.08)
            & (pct[t] <= -5.0) & (pct[t] >= -8.5) & (qsp15[t] == 0) & (vol_r[t] <= 1.5)
        )
        idx = np.where(m_dip & np.isfinite(c1) & np.isfinite(c2))[0]
        if len(idx) > 0:
            events["E3_主升多头_首阴急跌-5%~-8.5%(T+1收)"]["days"] += 1
            events["E4_主升多头_首阴急跌-5%~-8.5%(T+2收)"]["days"] += 1
            top = idx[np.argsort(pct[t, idx])[:3]]
            g1 = c1[top] / c0[top] - 1.0; g2 = c2[top] / c0[top] - 1.0
            events["E3_主升多头_首阴急跌-5%~-8.5%(T+1收)"]["g"].extend(g1.tolist())
            events["E3_主升多头_首阴急跌-5%~-8.5%(T+1收)"]["n"].extend((g1 - 0.0030).tolist())
            events["E4_主升多头_首阴急跌-5%~-8.5%(T+2收)"]["g"].extend(g2.tolist())
            events["E4_主升多头_首阴急跌-5%~-8.5%(T+2收)"]["n"].extend((g2 - 0.0030).tolist())

        # E5: 首板弱转强（昨日实体首板 -> 今日开盘高开 +1.5%~+4.5% 买入 -> 次日收盘卖）
        gap1 = np.where(c0 > 0, op1 / c0 - 1.0, np.nan)
        ow_up = (op1 >= hi1 * 0.999) & (gap1 >= 0.095)
        m_zb = (
            (zt_real[t] == 1) & (zt[t - 1] == 0) & (am[t] >= 1.0) & (pos250[t] <= 70.0)
            & (gap1 >= 0.015) & (gap1 <= 0.045) & (~ow_up) & np.isfinite(c2)
        )
        idx = np.where(m_zb)[0]
        if len(idx) > 0:
            events["E5_首板弱转强_次日高开+1.5%~+4.5%(T+2收)"]["days"] += 1
            top = idx[np.argsort(-gap1[idx])[:3]]
            g = c2[top] / op1[top] - 1.0
            events["E5_首板弱转强_次日高开+1.5%~+4.5%(T+2收)"]["g"].extend(g.tolist())
            events["E5_首板弱转强_次日高开+1.5%~+4.5%(T+2收)"]["n"].extend((g - 0.0025).tolist())

        # E6 & E7: 4日暴跌-14%+乖离MA5<=-7%
        m_os = base_t & (am[t] >= 1.5) & (ret4[t] <= -0.14) & (bias5[t] <= -0.07) & (qsp15[t] <= 1)
        idx = np.where(m_os & np.isfinite(c1) & np.isfinite(c2))[0]
        if len(idx) > 0:
            events["E6_4日暴跌-14%+乖离MA5<=-7%(T+1收)"]["days"] += 1
            events["E7_4日暴跌-14%+乖离MA5<=-7%(T+2收)"]["days"] += 1
            top = idx[np.argsort(ret4[t, idx])[:3]]
            g1 = c1[top] / c0[top] - 1.0; g2 = c2[top] / c0[top] - 1.0
            events["E6_4日暴跌-14%+乖离MA5<=-7%(T+1收)"]["g"].extend(g1.tolist())
            events["E6_4日暴跌-14%+乖离MA5<=-7%(T+1收)"]["n"].extend((g1 - 0.0030).tolist())
            events["E7_4日暴跌-14%+乖离MA5<=-7%(T+2收)"]["g"].extend(g2.tolist())
            events["E7_4日暴跌-14%+乖离MA5<=-7%(T+2收)"]["n"].extend((g2 - 0.0030).tolist())

        # E8: 极低换手缩量回踩MA20
        m_ma20 = (
            base_t & (c0 >= ma60[t]) & (ma20[t] > ma60[t])
            & (bias20[t] >= -0.015) & (bias20[t] <= 0.015)
            & (tr[t] <= 1.2) & (vol_r[t] <= 0.75) & (amp1[t] <= 0.025) & (qsp15[t] == 0)
        )
        idx = np.where(m_ma20 & np.isfinite(c2))[0]
        if len(idx) > 0:
            events["E8_极低换手缩量回踩MA20(T+2收)"]["days"] += 1
            top = idx[np.argsort(tr[t, idx])[:3]]
            g2 = c2[top] / c0[top] - 1.0
            events["E8_极低换手缩量回踩MA20(T+2收)"]["g"].extend(g2.tolist())
            events["E8_极低换手缩量回踩MA20(T+2收)"]["n"].extend((g2 - 0.0030).tolist())

    rows = []
    for k, v in events.items():
        if not v["n"]:
            rows.append({"name": k, "days": 0, "cnt": 0, "gross": 0.0, "net": 0.0, "win": 0.0, "pl": 0.0})
            continue
        ga = np.array(v["g"]); na = np.array(v["n"])
        w = float((na > 0).mean()) * 100.0
        aw = float(na[na > 0].mean()) if np.any(na > 0) else 0.0
        al = float(na[na <= 0].mean()) if np.any(na <= 0) else -1e-4
        rows.append({
            "name": k, "days": v["days"], "cnt": len(na),
            "gross": round(float(ga.mean()) * 100.0, 2),
            "net": round(float(na.mean()) * 100.0, 2),
            "win": round(w, 1), "pl": round(abs(aw / min(al, -1e-5)), 2),
        })
    return rows


# ============================================================
# 五、10 万元 × 6 年「6大狙击手方案」严格实盘仿真
# ============================================================
def simulate_sniper_100k(
    name: str,
    bm_dates: np.ndarray,
    mats: Dict[str, np.ndarray],
    mkt: Dict[str, np.ndarray],
    mode: str,
    init_cash: float = 100000.0,
) -> Dict:
    T, N = mats["close"].shape
    op = mats["open"]; hi = mats["high"]; cl = mats["close"]
    pct = mats["pct"]; tr = mats["turn"]; am = mats["amt_yi"]
    ma20 = mats["ma20"]; ma60 = mats["ma60"]
    ret4 = mats["ret4"]; ret20 = mats["ret20"]; bias5 = mats["bias5"]; bias20 = mats["bias20"]
    vol_r = mats["vol_r"]; amp1 = mats["amp1"]; pos250 = mats["pos250"]
    zt = mats["zt"]; zt_real = mats["zt_real"]; dt_m = mats["dt"]; qsp15 = mats["qsp15"]
    panic = mkt["extreme_panic"]

    start_t = 130
    cash = float(init_cash)
    holdings: List[Dict] = []
    pending_open_buys: List[int] = []  # 用于 S3 / S6 的次日早盘弱转强

    equity_curve = np.full(T - start_t, np.nan, dtype=np.float64)
    pos_ratio_curve = np.zeros(T - start_t, dtype=np.float64)
    trade_returns: List[float] = []
    hold_days_list: List[int] = []
    total_fees = 0.0
    max_slots = 3

    def _vpx(mat: np.ndarray, ti: int, ji: int) -> float:
        v = float(mat[ti, ji])
        return v if (np.isfinite(v) and v > 0) else np.nan

    def _last_c(ti: int, ji: int, fb: float) -> float:
        for k in range(ti, max(ti - 10, -1), -1):
            v = float(cl[k, ji])
            if np.isfinite(v) and v > 0:
                return v
        return fb

    for t in range(start_t, T):
        # 1) 早盘：仅 S3 / S6 执行首板次日弱转强(+1.5%~+4.5%高开)买入
        if mode in ("S3", "S6") and pending_open_buys and len(holdings) < max_slots and cash > 5000.0:
            est_eq = cash + sum(p["shares"] * _last_c(t - 1, p["j"], p["entry_px"]) for p in holdings)
            slot_b = (est_eq / float(max_slots)) * LOT_UTIL
            held_set = {p["j"] for p in holdings}
            for j in pending_open_buys:
                if len(holdings) >= max_slots or cash < 5000.0:
                    break
                if j in held_set:
                    continue
                op_t = _vpx(op, t, j); hi_t = _vpx(hi, t, j)
                prev_c = _last_c(t - 1, j, np.nan)
                if np.isnan(op_t) or np.isnan(prev_c):
                    continue
                gap = op_t / prev_c - 1.0
                if ((op_t >= hi_t * 0.999) and (gap >= 0.095)) or gap < 0.015 or gap > 0.045:
                    continue
                alloc = min(cash, slot_b)
                fee_b = alloc * BUY_FEE_OPEN
                total_fees += fee_b
                cash -= alloc
                holdings.append({"j": j, "shares": (alloc - fee_b) / op_t, "entry_px": op_t, "entry_t": t, "fee_in": BUY_FEE_OPEN, "target_h": 1})
                held_set.add(j)
        pending_open_buys = []

        # 2) 收盘：卖出到期 T+1/T+2 持仓（涨停顺延，跌停卖不出顺延）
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
                if hd >= pos["target_h"]:
                    gval = pos["shares"] * c_now
                    fee_s = gval * SELL_FEE
                    total_fees += fee_s
                    cash += (gval - fee_s)
                    trade_returns.append((c_now * (1.0 - SELL_FEE)) / (pos["entry_px"] * (1.0 + pos["fee_in"])) - 1.0)
                    hold_days_list.append(hd)
                else:
                    still.append(pos)
            holdings = still

        # 3) 尾盘 14:55 狙击买入（无信号坚决空仓！）
        c0 = cl[t]
        base_t = np.isfinite(c0) & (c0 > 0) & (am[t] >= 1.0) & (zt[t] == 0) & (dt_m[t] == 0)
        if len(holdings) < max_slots and cash > 5000.0:
            held_set = {p["j"] for p in holdings}
            cands: List[Tuple[int, int]] = []  # (j, target_h)

            if mode == "S1" and panic[t]:
                m = base_t & (tr[t] <= 1.8) & (qsp15[t] == 0) & (pct[t] <= -2.0) & (pct[t] >= -7.5)
                idx = np.where(m)[0]
                for j in idx[np.argsort(tr[t, idx])]:
                    if int(j) not in held_set:
                        cands.append((int(j), 2))
                        if len(cands) >= max_slots - len(holdings):
                            break

            elif mode == "S2":
                m = base_t & (c0 >= ma60[t]) & (ma20[t] > ma60[t]) & (ret20[t] >= 0.08) & (pct[t] <= -5.0) & (pct[t] >= -8.5) & (qsp15[t] == 0) & (vol_r[t] <= 1.5)
                idx = np.where(m)[0]
                for j in idx[np.argsort(pct[t, idx])]:
                    if int(j) not in held_set:
                        cands.append((int(j), 2))
                        if len(cands) >= max_slots - len(holdings):
                            break

            elif mode == "S4":
                m = base_t & (am[t] >= 1.5) & (ret4[t] <= -0.14) & (bias5[t] <= -0.07) & (qsp15[t] <= 1)
                idx = np.where(m)[0]
                for j in idx[np.argsort(ret4[t, idx])]:
                    if int(j) not in held_set:
                        cands.append((int(j), 2))
                        if len(cands) >= max_slots - len(holdings):
                            break

            elif mode == "S5":
                m = base_t & (c0 >= ma60[t]) & (ma20[t] > ma60[t]) & (bias20[t] >= -0.015) & (bias20[t] <= 0.015) & (tr[t] <= 1.2) & (vol_r[t] <= 0.75) & (amp1[t] <= 0.025) & (qsp15[t] == 0)
                idx = np.where(m)[0]
                for j in idx[np.argsort(tr[t, idx])]:
                    if int(j) not in held_set:
                        cands.append((int(j), 2))
                        if len(cands) >= max_slots - len(holdings):
                            break

            elif mode == "S6":
                if panic[t]:
                    m = base_t & (tr[t] <= 1.8) & (qsp15[t] == 0) & (pct[t] <= -2.0) & (pct[t] >= -7.5)
                    idx = np.where(m)[0]
                    for j in idx[np.argsort(tr[t, idx])]:
                        if int(j) not in held_set:
                            cands.append((int(j), 2))
                            held_set.add(int(j))
                            if len(cands) >= max_slots - len(holdings):
                                break
                if len(cands) < max_slots - len(holdings):
                    m = base_t & (c0 >= ma60[t]) & (ma20[t] > ma60[t]) & (ret20[t] >= 0.08) & (pct[t] <= -5.0) & (pct[t] >= -8.5) & (qsp15[t] == 0) & (vol_r[t] <= 1.5)
                    idx = np.where(m)[0]
                    for j in idx[np.argsort(pct[t, idx])]:
                        if int(j) not in held_set:
                            cands.append((int(j), 2))
                            held_set.add(int(j))
                            if len(cands) >= max_slots - len(holdings):
                                break

            if cands:
                est_eq = cash + sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
                slot_b = (est_eq / float(max_slots)) * LOT_UTIL
                for j, th in cands:
                    if cash < 5000.0:
                        break
                    c_b = _vpx(cl, t, j)
                    if np.isnan(c_b):
                        continue
                    alloc = min(cash, slot_b)
                    fee_b = alloc * BUY_FEE_TAIL
                    total_fees += fee_b
                    cash -= alloc
                    holdings.append({"j": j, "shares": (alloc - fee_b) / c_b, "entry_px": c_b, "entry_t": t, "fee_in": BUY_FEE_TAIL, "target_h": th})

        # 4) 为 S3 / S6 准备明日早盘首板弱转强观察名单
        if mode in ("S3", "S6") and t + 1 < T and len(holdings) < max_slots:
            m_zb = (zt_real[t] == 1) & (zt[t - 1] == 0) & (am[t] >= 1.0) & (pos250[t] <= 70.0) & (qsp15[t] <= 1)
            idx = np.where(m_zb)[0]
            if len(idx) > 0:
                pending_open_buys = [int(j) for j in idx[np.argsort(pos250[t, idx])[:8]]]

        pos_val = sum(p["shares"] * _last_c(t, p["j"], p["entry_px"]) for p in holdings)
        eq_now = cash + pos_val
        equity_curve[t - start_t] = eq_now
        pos_ratio_curve[t - start_t] = pos_val / max(eq_now, 1.0)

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
        "fees_rmb": round(total_fees, 0), "yearly": yearly_stats,
    }


def main():
    parser = argparse.ArgumentParser(description="闪电 V4.0 · T+1/T+2 确定性狙击手6年提纯实验室")
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=32)
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--text-output", type=str, default="docs/t1_t2_report.txt")
    args = parser.parse_args()

    t_start = time.time()
    pool_df, bm_df, name_map, quotes_map, fetch_note = load_cached_or_fetch(args.cache_dir, args.years, args.http_workers)
    bm_dates, codes, mats, mkt, bm_close = build_sniper_matrices(pool_df, bm_df, quotes_map)

    ev_rows = run_sniper_event_scan(mats, mkt)

    bm_sub = bm_close[130:]
    bm_final = 100000.0 * (bm_sub[-1] / bm_sub[0])
    bm_cagr = ((bm_sub[-1] / bm_sub[0]) ** (1.0 / max(len(bm_sub) / 242.0, 0.5)) - 1.0) * 100.0
    bm_mdd = float(np.min(bm_sub / np.maximum.accumulate(bm_sub) - 1.0)) * 100.0

    strategies = [
        ("S1_极端冰点狙击(仅全主板极端恐慌日14:55出手->T+2卖)", "S1"),
        ("S2_主升首阴错杀(多头趋势突遭-5%~-8.5%洗盘->T+2卖)", "S2"),
        ("S3_首板弱转强(昨日实体首板->今日高开+1.5~4.5%买->T+2卖)", "S3"),
        ("S4_极度超跌反抽(4日暴跌-14%+乖离MA5<=-7%->T+2卖)", "S4"),
        ("S5_低波缩量回踩MA20(极低换手+0上影回踩->T+2卖)", "S5"),
        ("S6_多信号共振狙击手(S1冰点+S2首阴+S3弱转强·无信号空仓)", "S6"),
    ]

    t_sim = time.time()
    res_list = [simulate_sniper_100k(nm, bm_dates, mats, mkt, m_id, 100000.0) for nm, m_id in strategies]
    log(f"[Sim Done] 6套确定性狙击手 10 万元仿真完成 ({time.time()-t_sim:.2f}s)")

    elapsed = time.time() - t_start
    now_bj = bj_now_str()

    lines = [
        "=== 闪电V4.0_T+1_T+2确定性狙击手_全主板6年提纯数据包 ===",
        f"[生成时间] {now_bj} | 总耗时={elapsed:.0f}秒",
        f"[META] 本金=100,000元 | 范围=全沪深主板{len(codes)}只 | 区间={bm_dates[130]}~{bm_dates[-1]} | 严苛T+1+涨跌停+0.25%/0.30%摩擦 | 数据={fetch_note}",
        f"[BENCHMARK] 同期10万买上证指数: 期末={bm_final:,.0f}元 | 年化={bm_cagr:+.2f}% | 最大回撤={bm_mdd:.2f}%",
        "\n[EVENT_EDGE_SCAN 8大高确定性T+1/T+2狙击事件单笔期望体检(找出真正能打赢0.30%摩擦的金矿)] 事件 | 触发天数 | 样本数 | 单笔毛收益 | 扣费净收益 | 净胜率 | 盈亏比",
    ]
    for r in ev_rows:
        lines.append(
            f"- {r['name']} | 天数={r['days']} | n={r['cnt']} | 毛={r['gross']:+.2f}% | "
            f"净={r['net']:+.2f}% | 胜率={r['win']:.1f}% | 盈亏比={r['pl']:.2f}"
        )

    lines.append("\n[SNIPER_100K_PK 6套T+1/T+2确定性狙击手10万元6年实盘对决(平时空仓守株待兔)] 方案 | 期末资金 | 总收益 | 年化(年均盈亏) | 最大回撤(浮亏元) | Calmar | 均仓位 | 笔数(均持天/胜率/盈亏比) | 摩擦 | 滚动1年(中位/最好/最差/赚钱率)")
    for r in res_list:
        lines.append(
            f"- {r['name']} | 期末={r['final_eq']:,.0f}元 | 总={r['total_ret_pct']:+.1f}% | "
            f"年化={r['cagr_pct']:+.2f}%(约{r['avg_1y_pnl']:+,.0f}元/年) | "
            f"最大回撤={r['max_dd_pct']:.2f}%({r['max_dd_rmb']:+,.0f}元@{r['max_dd_date']}) | "
            f"Calmar={r['calmar']:.2f} | 仓位={r['avg_pos_pct']:.0f}% | "
            f"交易={r['n_trades']}笔(均{r['avg_hold']:.1f}天/胜{r['win_rate']:.1f}%/盈亏比{r['pl_ratio']:.2f}) | "
            f"摩擦={r['fees_rmb']:,.0f}元 | "
            f"滚动1年:[中位{r['med_1y_ret']:+.1f}% / 最好{r['best_1y_ret']:+.1f}% / 最差{r['worst_1y_ret']:+.1f}% / 赚钱率{r['pos_1y_win']:.0f}%]"
        )

    lines.append("\n[YEARLY_100K 逐年10万元狙击实盘账单]")
    for r in res_list:
        yp = [f"{y['year']}:{y['ret_pct']:+.1f}%({y['pnl_100k']:+,.0f}元,撤{y['mdd_pct']:.1f}%,仓{y['avg_pos']:.0f}%)" for y in r["yearly"]]
        lines.append(f"- {r['name'][:14]} | " + " | ".join(yp))

    lines.append("=== END OF V4.0 SNIPER REPORT ===")

    ai_text = "\n".join(lines)
    if os.path.dirname(args.text_output):
        os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)
    log(f"[TXT] V4.0 狙击报告已写入: {args.text_output}")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write(f"### 🎯 闪电 V4.0 · T+1/T+2 确定性狙击手报告（{now_bj}）\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全流程完成，总耗时 {elapsed:.1f}s")


if __name__ == "__main__":
    main()