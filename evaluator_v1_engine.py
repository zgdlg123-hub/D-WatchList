#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
天平 V1.2 (EquityEvaluator V1.2) · 极速纯TXT版 (目标35-50秒跑完300只 / 2分钟跑全主板)
基于 V1.1 (18,145样本) 6年实证深度迭代：
1. 保留并强化全部强正IC核武器：
   - 量化上影指纹 (IC40=-0.0999) + 多空影线净承接 (IC40=+0.0690, 80%胜率)
   - 20日低波底盘 (IC40=-0.1292) + VCP振幅收口 (IC20=-0.0422) + 换手异常防见顶 (IC40=-0.0621)
   - 偏离主力成本% (IC40=-0.1010) + 反透支节奏 (IC40=+0.0800)
2. 根治 V1.1 两大病根：
   - 修复唯一负IC维度「维2」：剔除拖后腿因子，围绕主力成本贴合度与套牢消化重构
   - 根治「S级全是未点火低波乌龟股」：把「第一步启动」与「低波稳步主升」拉上最高甜点，
     未站上MA20且未点火的纯蓄势票封顶82.5分（仅入观察档，不霸占S级榜首）
3. 盲测审计升级：新增 1%-99%去极值均值、中位数超额、收益回撤比(Ret/|MDD|)，戳破D档极端右尾假象
4. 工程极简提速：去HTML/去Release/去Artifact/去BaoStock重依赖，纯HTTP 28并发 + 50档极速筹码
"""

import argparse
import concurrent.futures
import datetime as dt
import multiprocessing as mp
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
FRICTION_ROUNDTRIP = 0.0025  # 双边滑点 + 佣金 + 印花税 = 0.25%
EVAL_STEP_DAYS = 20
HORIZONS = (10, 20, 40, 60)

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


def make_session(pool_size: int = 40) -> requests.Session:
    sess = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=1)
    sess.mount("http://", adapter)
    sess.mount("https://", adapter)
    sess.headers.update(HEADERS)
    return sess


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


def to_tx_sym(code: str) -> str:
    return code.replace(".", "")


def to_em_secid(code: str) -> str:
    mkt, num = code.split(".")
    return f"{'1' if mkt == 'sh' else '0'}.{num}"


# ============================================================
# 一、纯 HTTP 极速多源数据层 (Eastmoney 主 / Tencent 极速备)
# ============================================================
def fetch_universe_http(sess: requests.Session) -> pd.DataFrame:
    """并发分页 1-2 秒拉全沪深主板名单"""
    fs = "m:1+t:2,m:0+t:6"

    def _fetch_page(pn: int) -> List[Dict]:
        url = "https://82.push2.eastmoney.com/api/qt/clist/get"
        params = {
            "pn": pn, "pz": 200, "po": 1, "np": 1,
            "ut": "bd1d9ddb04089700cf9c27f6f7426281",
            "fltt": 2, "invt": 2, "fid": "f12", "fs": fs,
            "fields": "f12,f13,f14",
        }
        try:
            resp = sess.get(url, params=params, timeout=5)
            diff = (resp.json().get("data") or {}).get("diff") or []
            out = []
            for item in diff:
                num = str(item.get("f12", "")).strip()
                mkt = "sh" if str(item.get("f13")) == "1" else "sz"
                code = f"{mkt}.{num}"
                if is_mainboard_code(code):
                    out.append({"code": code, "code_name": str(item.get("f14", "")).strip()})
            return out
        except Exception:
            return []

    rows: List[Dict] = []
    # 沪深主板约 3100~3300 只，200只/页只需 18~20 页并发拉取
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for part in ex.map(_fetch_page, range(1, 23)):
            rows.extend(part)

    if len(rows) < 1000:
        raise RuntimeError(f"Eastmoney 沪深主板名单异常（仅获取 {len(rows)} 只），请稍后重试")
    df = pd.DataFrame(rows).drop_duplicates(subset=["code"]).sort_values("code").reset_index(drop=True)
    log(f"[Universe] 并发HTTP秒拉沪深主板名单完成: {len(df)} 只")
    return df


def fetch_tencent_quotes_bulk(sess: requests.Session, codes: List[str]) -> Dict[str, Dict]:
    """腾讯批量实时快照（每批 80 只，并发抓取，300 只 <0.5 秒）"""
    if not codes:
        return {}
    batches = [codes[i:i + 80] for i in range(0, len(codes), 80)]

    def _one_batch(batch: List[str]) -> Dict[str, Dict]:
        res: Dict[str, Dict] = {}
        q_str = ",".join(to_tx_sym(c) for c in batch)
        try:
            resp = sess.get(f"https://qt.gtimg.cn/q={q_str}", timeout=5)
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
                    "turn_now": _f(38),
                    "pe_ttm": _f(39),
                    "float_mv_yi": _f(44),
                    "total_mv_yi": _f(45),
                    "pb_mrq": _f(46),
                    "is_st": 1 if ("ST" in name.upper() or "退" in name) else 0,
                }
        except Exception:
            pass
        return res

    out: Dict[str, Dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(batches))) as ex:
        for part in ex.map(_one_batch, batches):
            out.update(part)
    return out


def _fetch_one_eastmoney(sess: requests.Session, code: str, beg: str, end: str) -> Optional[pd.DataFrame]:
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        "secid": to_em_secid(code),
        "klt": 101,
        "fqt": 2,  # 后复权（杜绝前复权负价和分红未来泄露）
        "beg": beg.replace("-", ""),
        "end": end.replace("-", ""),
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    resp = sess.get(url, params=params, timeout=5)
    klines = (resp.json().get("data") or {}).get("klines") or []
    if len(klines) < 60:
        return None
    recs = []
    for line in klines:
        p = line.split(",")
        if len(p) >= 11:
            recs.append((p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[8], p[10]))
    if not recs:
        return None
    df = pd.DataFrame(recs, columns=["date", "open", "close", "high", "low", "volume", "amount", "pctChg", "turn"])
    df["code"] = code
    return df


def _fetch_one_tencent(
    sess: requests.Session,
    code: str,
    start_date: str,
    end_date: str,
    quote_info: Optional[Dict] = None,
) -> Optional[pd.DataFrame]:
    sym = to_tx_sym(code)
    start_dt = dt.datetime.strptime(start_date, "%Y-%m-%d").date()
    end_dt = dt.datetime.strptime(end_date, "%Y-%m-%d").date()
    mid_dt = start_dt + dt.timedelta(days=(end_dt - start_dt).days // 2)
    rows = []
    for s_d, e_d in [
        (start_date, mid_dt.strftime("%Y-%m-%d")),
        ((mid_dt + dt.timedelta(days=1)).strftime("%Y-%m-%d"), end_date),
    ]:
        resp = sess.get(
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
            params={"param": f"{sym},day,{s_d},{e_d},900,hfq"},
            timeout=5,
        )
        node = (resp.json().get("data") or {}).get(sym) or {}
        for item in (node.get("hfqday") or node.get("day") or []):
            if len(item) >= 6:
                rows.append((item[0], item[1], item[2], item[3], item[4], item[5]))
    if len(rows) < 60:
        return None

    df = pd.DataFrame(rows, columns=["date", "open", "close", "high", "low", "volume"])
    df = df.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    for col in ["open", "close", "high", "low", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["open", "close", "high", "low"])
    df = df[df["close"] > 0].copy()
    if len(df) < 60:
        return None
    df["code"] = code
    df["pctChg"] = df["close"].pct_change() * 100.0

    q = quote_info or {}
    raw_px, float_mv = q.get("raw_price", np.nan), q.get("float_mv_yi", np.nan)
    if pd.notna(raw_px) and raw_px > 0 and pd.notna(float_mv) and float_mv > 0:
        shares = (float_mv * 1e8) / raw_px
        df["turn"] = np.clip((df["volume"] * 100.0) / max(shares, 1.0) * 100.0, 0.02, 40.0)
        df["amount"] = df["volume"] * 100.0 * (df["close"] * (raw_px / float(df["close"].iloc[-1])))
    else:
        med_v = df["volume"].rolling(120, min_periods=20).median().bfill().replace(0, np.nan)
        df["turn"] = np.clip((df["volume"] / med_v) * 1.5, 0.05, 35.0).fillna(1.2)
        df["amount"] = df["volume"] * 100.0 * df["close"]
    return df


def fetch_benchmark_http(sess: requests.Session, start_date: str, end_date: str) -> pd.DataFrame:
    df = None
    try:
        df = _fetch_one_eastmoney(sess, "sh.000001", start_date, end_date)
    except Exception:
        pass
    if df is None:
        df = _fetch_one_tencent(sess, "sh.000001", start_date, end_date, None)
    if df is None or df.empty:
        raise RuntimeError("未能获取上证指数基准日线")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("date").drop_duplicates("date").reset_index(drop=True)
    df["bm_ma20"] = df["close"].rolling(20).mean()
    df["bm_ma60"] = df["close"].rolling(60).mean()
    df["bm_ret_20"] = df["close"].pct_change(20)
    df["bm_ret_60"] = df["close"].pct_change(60)
    df["bm_bull"] = ((df["close"] >= df["bm_ma60"]) & (df["bm_ma20"] >= df["bm_ma60"] * 0.985)).astype(int)
    return df[["date", "close", "bm_ret_20", "bm_ret_60", "bm_bull"]]


def clean_kline_df(df: pd.DataFrame) -> pd.DataFrame:
    for col in ["open", "high", "low", "close", "volume", "amount", "pctChg", "turn"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["date"] = df["date"].astype(str)
    df["code"] = df["code"].astype(str)
    df = df.dropna(subset=["open", "high", "low", "close"])
    return df[df["close"] > 0][["date", "code", "open", "high", "low", "close", "volume", "amount", "pctChg", "turn"]].copy()


def stratified_sample_codes(all_codes: List[str], sample_size: int) -> List[str]:
    sh_codes = [c for c in all_codes if c.startswith("sh.")]
    sz_codes = [c for c in all_codes if c.startswith("sz.")]
    rng = random.Random(202612)
    rng.shuffle(sh_codes)
    rng.shuffle(sz_codes)
    half = sample_size // 2
    picked = sh_codes[:half] + sz_codes[:(sample_size - half)]
    if len(picked) < sample_size:
        rest = [c for c in all_codes if c not in set(picked)]
        rng.shuffle(rest)
        picked.extend(rest[:sample_size - len(picked)])
    sh_p = [c for c in picked if c.startswith("sh.")]
    sz_p = [c for c in picked if c.startswith("sz.")]
    out = []
    for i in range(max(len(sh_p), len(sz_p))):
        if i < len(sh_p):
            out.append(sh_p[i])
        if i < len(sz_p):
            out.append(sz_p[i])
    return out


def probe_best_source(sess: requests.Session, start_date: str, end_date: str) -> str:
    try:
        t0 = time.time()
        d = _fetch_one_eastmoney(sess, "sh.600519", start_date, end_date)
        if d is not None and len(d) > 200:
            log(f"[Probe] Eastmoney HTTP 畅通 ({time.time()-t0:.2f}s)")
            return "eastmoney"
    except Exception:
        pass
    log("[Probe] 切换 Tencent HTTP 通道")
    return "tencent"


def load_or_fetch_market_data(
    cache_dir: str,
    scan_mode: str,
    sample_size: int,
    years: int,
    http_workers: int,
    max_fetch_sec: int,
    single_code: Optional[str] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, str], Dict[str, Dict], str]:
    os.makedirs(cache_dir, exist_ok=True)
    end_date = dt.date.today().strftime("%Y-%m-%d")
    start_date = (dt.date.today() - dt.timedelta(days=int(years * 365.25))).strftime("%Y-%m-%d")
    sess = make_session(pool_size=http_workers + 12)

    universe_path = os.path.join(cache_dir, "mainboard_universe_v11.parquet")
    bm_path = os.path.join(cache_dir, "benchmark_sh000001_v11.parquet")
    pool_path = os.path.join(cache_dir, f"mainboard_http_pool_{years}y_v11.parquet")

    if os.path.exists(universe_path):
        uni_df = pd.read_parquet(universe_path)
    else:
        uni_df = fetch_universe_http(sess)
        uni_df.to_parquet(universe_path, index=False)
    name_map = dict(zip(uni_df["code"], uni_df["code_name"]))

    if os.path.exists(bm_path):
        bm_df = pd.read_parquet(bm_path)
    else:
        bm_df = fetch_benchmark_http(sess, start_date, end_date)
        bm_df.to_parquet(bm_path, index=False)

    all_codes = uni_df["code"].tolist()
    if scan_mode == "single_stock" and single_code:
        target_codes = [normalize_stock_code(single_code)]
    elif scan_mode == "fast_sample":
        target_codes = stratified_sample_codes(all_codes, sample_size)
    else:
        target_codes = stratified_sample_codes(all_codes, len(all_codes))

    t_q = time.time()
    quotes_map = fetch_tencent_quotes_bulk(sess, target_codes)
    log(f"[Quotes] 腾讯快照完成: {len(quotes_map)}/{len(target_codes)} 只 ({time.time()-t_q:.1f}s)")
    for c, info in quotes_map.items():
        if info.get("name"):
            name_map[c] = info["name"]

    pool_df = pd.read_parquet(pool_path) if os.path.exists(pool_path) else pd.DataFrame()
    cached_codes = set(pool_df["code"].unique()) if not pool_df.empty else set()
    missing_codes = [c for c in target_codes if c not in cached_codes]

    fetch_note = f"100%命中缓存({len(cached_codes)}只)"
    if missing_codes:
        primary_src = probe_best_source(sess, start_date, end_date)
        t0 = time.time()
        deadline_ts = t0 + max_fetch_sec
        log(f"[Fetch] 主源={primary_src} | 待抓={len(missing_codes)}只 | 并发={http_workers}线程 | 熔断={max_fetch_sec}s")

        def _fetch_one(code: str) -> Optional[pd.DataFrame]:
            if time.time() >= deadline_ts:
                return None
            q_info = quotes_map.get(code)
            order = ("em", "tx") if primary_src == "eastmoney" else ("tx", "em")
            for src in order:
                try:
                    d = _fetch_one_eastmoney(sess, code, start_date, end_date) if src == "em" else _fetch_one_tencent(sess, code, start_date, end_date, q_info)
                    if d is not None:
                        return d
                except Exception:
                    continue
            return None

        new_frames: List[pd.DataFrame] = []
        done_cnt = ok_cnt = fail_cnt = 0
        hit_deadline = False

        with concurrent.futures.ThreadPoolExecutor(max_workers=http_workers) as ex:
            fut_map = {ex.submit(_fetch_one, c): c for c in missing_codes}
            for fut in concurrent.futures.as_completed(fut_map):
                done_cnt += 1
                try:
                    df_one = fut.result(timeout=12)
                    if df_one is not None and not df_one.empty:
                        new_frames.append(df_one)
                        ok_cnt += 1
                    else:
                        fail_cnt += 1
                except Exception:
                    fail_cnt += 1
                if done_cnt % 100 == 0 or done_cnt == len(missing_codes):
                    el = time.time() - t0
                    sp = done_cnt / max(el, 0.1)
                    log(f"[Fetch进度] {done_cnt}/{len(missing_codes)} ({done_cnt/len(missing_codes)*100:.0f}%) | 速率={sp:.1f}只/s | 耗时={el:.0f}s")
                if time.time() >= deadline_ts:
                    hit_deadline = True
                    for f_rem in fut_map:
                        f_rem.cancel()
                    break

        if new_frames:
            added_df = clean_kline_df(pd.concat(new_frames, ignore_index=True))
            if not pool_df.empty:
                pool_df = pd.concat([pool_df, added_df], ignore_index=True).drop_duplicates(["code", "date"], keep="last")
            else:
                pool_df = added_df
            pool_df.to_parquet(pool_path, index=False)

        el_all = time.time() - t0
        fetch_note = (
            f"{primary_src}触达{max_fetch_sec}s熔断(缓存池{pool_df['code'].nunique()}只)"
            if hit_deadline
            else f"{primary_src}极速HTTP(新增{ok_cnt}只/跳过{fail_cnt}只,耗时{el_all:.0f}s)"
        )

    if pool_df.empty:
        raise RuntimeError("未能获取到有效主板行情数据")
    if scan_mode == "single_stock" and single_code:
        return pool_df, bm_df, name_map, quotes_map, fetch_note
    target_set = set(target_codes)
    work_df = pool_df[pool_df["code"].isin(target_set)].copy()
    return (work_df if not work_df.empty else pool_df.copy()), bm_df, name_map, quotes_map, fetch_note


# ============================================================
# 二、天平 V1.2 核心评价引擎（反量化 + 低波VCP + 成本贴合 + 点火活性门控）
# ============================================================
def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _lin_score(val: float, low_v: float, high_v: float, max_pts: float) -> float:
    if np.isnan(val) or high_v == low_v:
        return max_pts * 0.5
    return _clamp((val - low_v) / (high_v - low_v), 0.0, 1.0) * max_pts


def _bell_score(val: float, sweet_lo: float, sweet_hi: float, bad_lo: float, bad_hi: float, max_pts: float) -> float:
    if np.isnan(val):
        return max_pts * 0.5
    if sweet_lo <= val <= sweet_hi:
        return max_pts
    if val < sweet_lo:
        return _lin_score(val, bad_lo, sweet_lo, max_pts)
    return _lin_score(bad_hi - val, 0.0, bad_hi - sweet_hi, max_pts)


def evaluate_single_stock_v12(
    args: Tuple[str, pd.DataFrame, Dict[str, Tuple[float, float, int]], List[str], Dict]
) -> List[Dict]:
    code, df, bm_map, eval_dates_list, q_info = args
    eval_dates_set = set(eval_dates_list)

    df = df.sort_values("date").reset_index(drop=True)
    n = len(df)
    if n < 130:
        return []

    dates = df["date"].values
    opens = df["open"].values.astype(np.float64)
    highs = df["high"].values.astype(np.float64)
    lows = df["low"].values.astype(np.float64)
    closes = df["close"].values.astype(np.float64)
    amounts = df["amount"].fillna(0.0).values.astype(np.float64)
    turns = df["turn"].fillna(0.0).values.astype(np.float64)
    pct_chg = df["pctChg"].fillna(0.0).values.astype(np.float64)
    precloses = np.roll(closes, 1)
    precloses[0] = opens[0]

    s_close = pd.Series(closes)
    ma5 = s_close.rolling(5).mean().values
    ma10 = s_close.rolling(10).mean().values
    ma20 = s_close.rolling(20).mean().values
    ma60 = s_close.rolling(60).mean().values
    ma120 = s_close.rolling(120).mean().values

    amt_ma20 = pd.Series(amounts).rolling(20).mean().values
    turn_ma5 = pd.Series(turns).rolling(5).mean().values
    turn_ma20 = pd.Series(turns).rolling(20).mean().values
    turn_ma60 = pd.Series(turns).rolling(60).mean().values

    ret_5 = s_close.pct_change(5).values
    ret_20 = s_close.pct_change(20).values
    ret_60 = s_close.pct_change(60).values

    high_40_prev = pd.Series(highs).shift(1).rolling(40).max().values
    low_40_prev = pd.Series(lows).shift(1).rolling(40).min().values
    low_250 = pd.Series(lows).rolling(250, min_periods=120).min().values
    high_250 = pd.Series(highs).rolling(250, min_periods=120).max().values

    safe_pre = np.where(precloses > 0, precloses, closes)
    body_top = np.maximum(opens, closes)
    body_bot = np.minimum(opens, closes)
    upper_shadow = (highs - body_top) / safe_pre
    lower_shadow = (body_bot - lows) / safe_pre

    # 1) 量化上影收割指纹
    quant_spike = (
        (upper_shadow > 0.025)
        & (turns > np.nan_to_num(turn_ma20, nan=999.0) * 1.25)
        & (closes < highs * 0.975)
    ).astype(np.float64)
    quant_spike_40 = pd.Series(quant_spike).rolling(40).sum().values

    # 2) 多空影线净承接 (V1.1 实证 80% 正胜率神级因子)
    shadow_bal_20 = pd.Series(lower_shadow - upper_shadow).rolling(20).mean().values * 100.0

    # 3) VCP 波动率收口 & 20日波动率 (V1.1 实证 IC40=-0.1292)
    daily_amp = (highs - lows) / safe_pre
    amp_ma20 = pd.Series(daily_amp).rolling(20).mean().values
    amp_ma60 = pd.Series(daily_amp).rolling(60).mean().values
    vcp_ratio = amp_ma20 / np.maximum(amp_ma60, 1e-4)
    vol_std_20 = pd.Series(pct_chg).rolling(20).std().values

    # 4) 防钓鱼单日脉冲度 & 跌停暴跌冲击 & 换手异常度
    max_up_20 = pd.Series(np.maximum(pct_chg, 0.0)).rolling(20).max().values
    sum_abs_20 = pd.Series(np.abs(pct_chg)).rolling(20).sum().values
    spike_conc = max_up_20 / np.maximum(sum_abs_20, 1.0)
    crash_20 = pd.Series((pct_chg <= -8.5).astype(np.float64)).rolling(20).sum().values
    turn_anom = turn_ma5 / np.maximum(turn_ma60, 0.05)

    # 5) 50 档对数网格换手衰减筹码模型（比 80 档快 ~40%，精度一致）
    n_bins = 50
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

    is_st_latest = int((q_info or {}).get("is_st", 0))
    pe_now = (q_info or {}).get("pe_ttm", np.nan)
    pb_now = (q_info or {}).get("pb_mrq", np.nan)

    for i in range(n):
        t_rate = turns[i] * 0.01
        if np.isnan(t_rate) or t_rate <= 0.0:
            t_rate = 0.005
        elif t_rate > 0.90:
            t_rate = 0.90
        chips *= (1.0 - t_rate)
        lo_b, hi_b = idx_l[i], idx_h[i]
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

        c_sum = chips.sum()
        if c_sum <= 1e-12:
            continue
        c_dist = chips / c_sum
        px = closes[i]

        overhead_ratio = float(c_dist[(bins > px * 1.03) & (bins <= px * 1.30)].sum())
        support_ratio = float(c_dist[(bins >= px * 0.85) & (bins <= px * 1.03)].sum())
        avg_cost = float(np.dot(bins, c_dist))
        cost_dev = px / max(avg_cost, 1e-6) - 1.0

        m5, m10, m20, m60, m120 = ma5[i], ma10[i], ma20[i], ma60[i], ma120[i]
        m20_slope = (m20 / ma20[i - 10] - 1.0) if ma20[i - 10] > 0 else 0.0
        m60_slope = (m60 / ma60[i - 20] - 1.0) if ma60[i - 20] > 0 else 0.0
        ma_spread = (max(m5, m10, m20, m60) - min(m5, m10, m20, m60)) / (m20 + 1e-9)

        pos_250 = (px - low_250[i]) / max(high_250[i] - low_250[i], 1e-6)
        box_amp_40 = (high_40_prev[i] - low_40_prev[i]) / max(low_40_prev[i], 1e-6) if not np.isnan(low_40_prev[i]) else 0.3
        r5 = float(ret_5[i]) if not np.isnan(ret_5[i]) else 0.0
        r20 = float(ret_20[i]) if not np.isnan(ret_20[i]) else 0.0
        r60 = float(ret_60[i]) if not np.isnan(ret_60[i]) else 0.0
        bias_20 = (px / m20 - 1.0) if m20 > 0 else 0.0
        vol_ratio_5_20 = (turn_ma5[i] / max(turn_ma20[i], 1e-4)) if not np.isnan(turn_ma20[i]) else 1.0

        q_cnt = float(quant_spike_40[i]) if not np.isnan(quant_spike_40[i]) else 0.0
        sb = float(shadow_bal_20[i]) if not np.isnan(shadow_bal_20[i]) else 0.0
        vr = float(vcp_ratio[i]) if not np.isnan(vcp_ratio[i]) else 1.0
        vstd = float(vol_std_20[i]) if not np.isnan(vol_std_20[i]) else 2.5
        sc_val = float(spike_conc[i]) if not np.isnan(spike_conc[i]) else 0.25
        t20 = float(turn_ma20[i]) if not np.isnan(turn_ma20[i]) else 1.5
        t_an = float(turn_anom[i]) if not np.isnan(turn_anom[i]) else 1.0
        amt_yi = (amt_ma20[i] / 1e8) if not np.isnan(amt_ma20[i]) else 0.0

        # ================================================================
        # 维度 1：反量化洁净与盘口承接 (满分 24 — 实证双神级因子)
        # ================================================================
        s_anti_quant = _clamp(10.0 - q_cnt * 2.5, 0.0, 10.0)
        s_shadow_bal = _lin_score(sb, -0.9, 0.7, 8.0)          # 80% 胜率因子加权
        s_steady = _lin_score(0.36 - sc_val, 0.0, 0.24, 6.0)
        dim1_clean = round(s_anti_quant + s_shadow_bal + s_steady, 2)

        # ================================================================
        # 维度 2：低波收口与筹码活性 (满分 22 — 融合低波IC40=-0.1292，拒绝极死水乌龟)
        # ================================================================
        # 20日波动率：1.1%~2.6% 为黄金低波弹性区间（极低波<0.7%死水扣分，高波>4.5%暴扣）
        s_vol_sweet = _bell_score(vstd, 1.1, 2.5, 0.4, 5.2, 9.0)
        s_vcp = _lin_score(1.12 - vr, 0.0, 0.42, 6.0)
        # 换手健康（剔除 <0.7% 死水大盘乌龟与 >8% 过热对倒） + 防换手暴增见顶
        s_turn_health = _bell_score(t20, 0.9, 4.0, 0.2, 10.5, 3.5) + _lin_score(2.2 - t_an, 0.0, 1.4, 3.5)
        dim2_vcp = round(s_vol_sweet + s_vcp + s_turn_health, 2)

        # ================================================================
        # 维度 3：主力成本贴合与阻力消化 (满分 18 — 彻底修复 V1.1 负IC维度)
        # ================================================================
        # V1.1 实证 cost_dev_pct IC40=-0.1010：贴近或略低于主力成本区最高分，悬空 >+15% 归零
        s_cost = _bell_score(cost_dev, -0.10, 0.04, -0.32, 0.20, 11.0)
        # 阻力消化：既不过度崇拜高位0%套牢，也惩罚“趴在均线下+套牢>50%的深套死鱼”
        if px >= m20 and m20_slope >= 0:
            s_resist = _lin_score(0.65 - overhead_ratio, 0.0, 0.55, 7.0)
        else:
            s_resist = _lin_score(0.50 - overhead_ratio, 0.0, 0.45, 5.0)
        dim3_cost = round(s_cost + s_resist, 2)

        # ================================================================
        # 维度 4：生命周期与“向上点火/趋势活性” (满分 20 — 根治乌龟霸榜)
        # ================================================================
        is_distributing = (
            (pos_250 > 0.72 and q_cnt >= 3)
            or (r60 > 0.38 and t_an > 1.8 and (px < m10 or q_cnt >= 2))
            or (t_an > 2.6 and bias_20 > 0.11)
        )
        # 向上点火活性判定：站上20日线且均线未向下，或近5日温和转强站上5/10日线
        is_ignited = (px >= m20 and m20_slope >= -0.002 and px >= m5 * 0.985)

        is_first_step = (
            (box_amp_40 <= 0.24 or ma_spread <= 0.09 or vr <= 0.90)
            and (px >= m20 and m20_slope >= 0.0 and px >= m10)
            and (0.01 <= r20 <= 0.15)
            and (0.95 <= vol_ratio_5_20 <= 2.1)
            and (q_cnt <= 1)
            and (t20 >= 0.8)
            and (not is_distributing)
        )
        # V1.1 实证大赢家：低波稳步主升（20日+1.58%, 胜率51.9%, 回撤仅-6.49%）
        is_steady_uptrend = (
            (px > m20 and m20 > m60 and m20_slope > 0.003)
            and (q_cnt <= 1 and bias_20 <= 0.075 and vstd <= 2.9 and cost_dev <= 0.12)
            and (not is_distributing)
        )
        is_pullback = (
            (m20 >= m60 * 0.985 and m60_slope >= -0.008)
            and (-0.035 <= bias_20 <= 0.035)
            and (vol_ratio_5_20 <= 0.95)
            and (q_cnt <= 1)
            and (sb >= -0.2)
            and (not is_distributing)
        )
        is_bottom_base = (
            (pos_250 <= 0.45)
            and (box_amp_40 <= 0.22 or vstd <= 2.4)
            and (q_cnt <= 1)
            and (m20_slope >= -0.02)
            and (not is_distributing)
        )
        is_downtrend = (px < m20 and m20 < m60 and m60_slope < -0.015)

        if is_distributing:
            stage, dim4_stage = "高位派发警示", 0.0
        elif is_first_step:
            stage, dim4_stage = "第一步启动", 20.0
        elif is_steady_uptrend:
            stage, dim4_stage = "低波稳步主升", 18.5
        elif is_pullback:
            stage, dim4_stage = "中继缩量回踩", 15.0
        elif is_bottom_base:
            stage, dim4_stage = "低位缩量蓄势", 10.5  # 未点火仅给观察分，不再霸占S级
        elif is_downtrend:
            stage, dim4_stage = "下降通道压制", 4.5
        else:
            stage, dim4_stage = "震荡整理", 8.0

        # ================================================================
        # 维度 5：反透支节奏与均线贴合 (满分 10 — V1.1 实证 IC40=+0.0800)
        # ================================================================
        s_anti_chase = _bell_score(r20, -0.06, 0.09, -0.25, 0.24, 5.0)
        s_mid = _bell_score(r60, -0.10, 0.20, -0.35, 0.45, 3.0)
        s_bias = _bell_score(bias_20, -0.03, 0.05, -0.14, 0.14, 2.0)
        dim5_rhythm = round(s_anti_chase + s_mid + s_bias, 2)

        # ================================================================
        # 维度 6：硬风控与一票熔断 (满分 6)
        # ================================================================
        dim6_risk = 6.0
        red_flags: List[str] = []
        hard_cap = 0
        if is_latest and is_st_latest == 1:
            dim6_risk -= 6.0
            hard_cap = 1
            red_flags.append("ST/退市风险股")
        if q_cnt >= 4:
            dim6_risk -= 4.0
            hard_cap = 1
            red_flags.append(f"高频量化重度控盘(40日{int(q_cnt)}次放量长上影)")
        if is_distributing:
            dim6_risk -= 4.0
            hard_cap = 1
            red_flags.append("高位派发/放量滞涨风险")
        if crash_20[i] >= 1:
            dim6_risk -= min(crash_20[i] * 2.0, 4.0)
            red_flags.append(f"近20日出现{int(crash_20[i])}次跌停/暴跌")
        if amt_yi < 0.35:
            dim6_risk -= 2.0
            red_flags.append(f"流动性偏弱(20日均额{amt_yi:.2f}亿)")
        dim6_risk = round(_clamp(dim6_risk, 0.0, 6.0), 2)

        total_score = round(dim1_clean + dim2_vcp + dim3_cost + dim4_stage + dim5_rhythm + dim6_risk, 1)

        # 核心防线：
        # 1) 触发硬熔断 -> 封顶 55 分
        # 2) 未点火 / 深套死水乌龟（不在第一步启动/低波主升/中继回踩，或未站上MA20且上方套牢>50%）-> 封顶 81.5 分（最高A-观察，绝不给S级）
        if hard_cap == 1:
            total_score = min(total_score, 55.0)
        elif (not is_ignited) or (stage == "低位缩量蓄势") or (overhead_ratio > 0.50 and px < m20):
            total_score = min(total_score, 81.5)

        if is_distributing or bias_20 > 0.12 or r20 > 0.24 or q_cnt >= 4:
            temp_tag = "过热/高危"
        elif bias_20 > 0.065 or cost_dev > 0.12:
            temp_tag = "温热(偏离成本)"
        elif -0.03 <= bias_20 <= 0.06 and abs(cost_dev) <= 0.09:
            temp_tag = "舒适贴成本"
        elif vstd < 1.1 or t20 < 0.7:
            temp_tag = "冰点低活"
        else:
            temp_tag = "温和震荡"

        _, _, bm_bull = bm_map.get(d_str, (0.0, 0.0, 1))
        fwd_data: Dict[str, float] = {}
        tradable_next = 0
        if not is_latest and i + 1 < n:
            next_open = opens[i + 1]
            next_high = highs[i + 1]
            open_gap = (next_open / px - 1.0) if px > 0 else 0.0
            if not ((next_open >= next_high * 0.999) and (open_gap >= 0.095)) and next_open > 0:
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
            "is_st": is_st_latest if is_latest else 0,
            "bm_bull": int(bm_bull),
            "stage": stage,
            "ignited": int(is_ignited),
            "temp_tag": temp_tag,
            "pos_250": round(float(pos_250) * 100.0, 1),
            "overhead_pct": round(overhead_ratio * 100.0, 1),
            "cost_dev_pct": round(cost_dev * 100.0, 1),
            "bias_20_pct": round(bias_20 * 100.0, 1),
            "amt_yi": round(amt_yi, 2),
            "turn_20": round(t20, 2),
            "turn_anom": round(t_an, 2),
            "quant_spikes": int(q_cnt),
            "shadow_bal": round(sb, 2),
            "vcp_ratio": round(vr, 2),
            "vol_std_20": round(vstd, 2),
            "pe_now": round(float(pe_now), 1) if (is_latest and pd.notna(pe_now)) else np.nan,
            "pb_now": round(float(pb_now), 2) if (is_latest and pd.notna(pb_now)) else np.nan,
            "dim1_clean": dim1_clean,
            "dim2_vcp": dim2_vcp,
            "dim3_cost": dim3_cost,
            "dim4_stage": dim4_stage,
            "dim5_rhythm": dim5_rhythm,
            "dim6_risk": dim6_risk,
            "total_score": total_score,
            "hard_cap": hard_cap,
            "red_flags": "；".join(red_flags),
            "tradable_next": tradable_next,
        }
        rec.update(fwd_data)
        results.append(rec)

    return results


def assign_grades(panel: pd.DataFrame) -> pd.DataFrame:
    short_board = (
        (panel["dim1_clean"] < 24 * 0.35)
        | (panel["dim2_vcp"] < 22 * 0.35)
        | (panel["dim3_cost"] < 18 * 0.32)
        | (panel["hard_cap"] == 1)
    )
    panel["short_board"] = short_board.astype(int)

    def _g(row) -> str:
        sc = row["total_score"]
        if row["hard_cap"] == 1:
            return "D(熔断)"
        if sc >= 85:
            return "B(短板)" if row["short_board"] == 1 else "S级"
        if sc >= 75:
            return "B(短板)" if row["short_board"] == 1 else "A级"
        if sc >= 65:
            return "B级"
        if sc >= 50:
            return "C级"
        return "D级"

    panel["grade"] = panel.apply(_g, axis=1)
    return panel


def pick_top_devil(row: pd.Series) -> str:
    if row["red_flags"]:
        return f"硬风控:{row['red_flags']}"
    if row["quant_spikes"] >= 2:
        return f"量化上影{int(row['quant_spikes'])}次"
    if row["overhead_pct"] >= 35.0:
        return f"上方套牢{row['overhead_pct']:.0f}%"
    if row["cost_dev_pct"] >= 10.0 or row["bias_20_pct"] >= 7.0:
        return f"偏离成本{row['cost_dev_pct']:+.1f}%/偏20线{row['bias_20_pct']:+.1f}%"
    if row["turn_anom"] >= 1.9:
        return f"换手放大{row['turn_anom']:.1f}倍防兑现"
    if row["amt_yi"] < 0.7:
        return f"均额偏小({row['amt_yi']:.2f}亿)"
    return "人工终审核查解禁/减持/业绩公告"


# ============================================================
# 三、机构级去极值审计（防妖股右尾扭曲均值）
# ============================================================
def _calc_ic(hist: pd.DataFrame, col: str, target: str) -> Tuple[float, float]:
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


def _winsor_mean(s: pd.Series) -> float:
    """1%~99% 缩尾均值，剔除极端妖股/黑天鹅对算术平均的扭曲"""
    v = s.dropna()
    if len(v) < 5:
        return float(v.mean()) if len(v) else np.nan
    lo, hi = np.quantile(v, [0.01, 0.99])
    return float(np.clip(v, lo, hi).mean())


def run_backtest_audit_v12(panel: pd.DataFrame) -> Dict:
    hist = panel[(panel["is_latest"] == 0) & (panel["tradable_next"] == 1)].copy()
    if hist.empty or "fwd_20d" not in hist.columns:
        return {"has_backtest": False}

    ic20, ic20_w = _calc_ic(hist, "total_score", "fwd_20d")
    ic40, ic40_w = _calc_ic(hist, "total_score", "fwd_40d")

    bins_edges = [-1, 50, 65, 75, 85, 101]
    labels = ["D档(<50)", "C档(50-65)", "B档(65-75)", "A档(75-85)", "S档(85-100)"]
    hist["score_bucket"] = pd.cut(hist["total_score"], bins=bins_edges, labels=labels, right=False)

    tier_rows = []
    total_n = max(len(hist), 1)
    for lbl in reversed(labels):
        sub = hist[hist["score_bucket"] == lbl]
        if sub.empty:
            continue
        v20 = sub["fwd_20d"].dropna()
        v40 = sub["fwd_40d"].dropna()
        v60 = sub["fwd_60d"].dropna()
        m20 = sub["mdd_20d"].dropna()
        w20 = _winsor_mean(v20) * 100.0
        m20_val = float(m20.mean()) * 100.0 if len(m20) else -1.0
        calmar = round(w20 / max(abs(m20_val), 0.1), 3) if pd.notna(w20) else np.nan
        tier_rows.append({
            "tier": lbl,
            "count": int(len(sub)),
            "pct_share": round(len(sub) / total_n * 100.0, 1),
            "raw_20d": round(float(v20.mean()) * 100.0, 2),
            "winz_20d": round(w20, 2),
            "med_20d": round(float(v20.median()) * 100.0, 2),
            "win_20d": round(float((v20 > 0).mean()) * 100.0, 1),
            "winz_40d": round(_winsor_mean(v40) * 100.0, 2) if len(v40) else np.nan,
            "winz_60d": round(_winsor_mean(v60) * 100.0, 2) if len(v60) else np.nan,
            "mdd_20d": round(m20_val, 2),
            "calmar_20": calmar,
        })

    stage_order = ["第一步启动", "低波稳步主升", "中继缩量回踩", "低位缩量蓄势", "震荡整理", "下降通道压制", "高位派发警示"]
    stage_rows = []
    for st in stage_order:
        sub = hist[hist["stage"] == st]
        if sub.empty:
            continue
        v20, v40, m20 = sub["fwd_20d"].dropna(), sub["fwd_40d"].dropna(), sub["mdd_20d"].dropna()
        w20 = _winsor_mean(v20) * 100.0
        m20_v = float(m20.mean()) * 100.0 if len(m20) else -1.0
        stage_rows.append({
            "stage": st, "count": int(len(sub)),
            "avg_score": round(float(sub["total_score"].mean()), 1),
            "winz_20d": round(w20, 2),
            "med_20d": round(float(v20.median()) * 100.0, 2),
            "win_20d": round(float((v20 > 0).mean()) * 100.0, 1),
            "winz_40d": round(_winsor_mean(v40) * 100.0, 2) if len(v40) else np.nan,
            "mdd_20d": round(m20_v, 2),
            "calmar_20": round(w20 / max(abs(m20_v), 0.1), 3),
        })

    pos_rows = []
    for p_lbl, cond in [
        ("低位区(<35%)", hist["pos_250"] < 35),
        ("中位区(35%-70%)", (hist["pos_250"] >= 35) & (hist["pos_250"] <= 70)),
        ("高位区(>70%)", hist["pos_250"] > 70),
    ]:
        sub = hist[cond]
        if len(sub) < 50:
            continue
        p_ic, p_w = _calc_ic(sub, "total_score", "fwd_20d")
        hi = sub[sub["total_score"] >= 75]["fwd_20d"].dropna()
        lo = sub[sub["total_score"] < 55]["fwd_20d"].dropna()
        hi_med = round(float(hi.median()) * 100.0, 2) if len(hi) else np.nan
        lo_med = round(float(lo.median()) * 100.0, 2) if len(lo) else np.nan
        pos_rows.append({
            "zone": p_lbl, "count": int(len(sub)), "ic20": p_ic, "win20": p_w,
            "hi_cnt": int(len(hi)), "hi_med": hi_med, "lo_med": lo_med,
            "med_spread": round(hi_med - lo_med, 2) if (pd.notna(hi_med) and pd.notna(lo_med)) else np.nan,
        })

    regime_rows = []
    for r_lbl, b_val in [("大盘多头期(上证>=MA60)", 1), ("大盘空头期(上证<MA60)", 0)]:
        sub = hist[hist["bm_bull"] == b_val]
        if len(sub) < 50:
            continue
        r_ic, r_w = _calc_ic(sub, "total_score", "fwd_20d")
        hi = sub[sub["total_score"] >= 80]["fwd_20d"].dropna()
        lo = sub[sub["total_score"] < 50]["fwd_20d"].dropna()
        hi_med = round(float(hi.median()) * 100.0, 2) if len(hi) else np.nan
        lo_med = round(float(lo.median()) * 100.0, 2) if len(lo) else np.nan
        regime_rows.append({
            "regime": r_lbl, "count": int(len(sub)), "ic20": r_ic, "ic_win": r_w,
            "hi_med": hi_med, "lo_med": lo_med,
            "med_spread": round(hi_med - lo_med, 2) if (pd.notna(hi_med) and pd.notna(lo_med)) else np.nan,
        })

    diag_factors = [
        ("total_score", "V1.2总分(100)"),
        ("dim1_clean", "维1-反量化与影线(24)"),
        ("dim2_vcp", "维2-低波收口活性(22)"),
        ("dim3_cost", "维3-成本贴合阻力(18)"),
        ("dim4_stage", "维4-点火阶段活性(20)"),
        ("dim5_rhythm", "维5-反透支节奏(10)"),
        ("dim6_risk", "维6-硬风控熔断(6)"),
    ]
    factor_rows = []
    for col, lbl in diag_factors:
        c20, w20 = _calc_ic(hist, col, "fwd_20d")
        c40, w40 = _calc_ic(hist, col, "fwd_40d")
        factor_rows.append({"label": lbl, "ic20": c20, "win20": w20, "ic40": c40, "win40": w40})

    hist["year"] = hist["date"].str.slice(0, 4)
    yearly_rows = []
    for yr, grp in hist.groupby("year"):
        y_ic, y_w = _calc_ic(grp, "total_score", "fwd_20d")
        hi = grp[grp["total_score"] >= 80]["fwd_20d"].dropna()
        lo = grp[grp["total_score"] < 50]["fwd_20d"].dropna()
        hi_m = round(float(hi.median()) * 100.0, 2) if len(hi) else np.nan
        lo_m = round(float(lo.median()) * 100.0, 2) if len(lo) else np.nan
        sp = round(hi_m - lo_m, 2) if (pd.notna(hi_m) and pd.notna(lo_m)) else np.nan
        yearly_rows.append({
            "year": yr, "samples": int(len(grp)), "ic20": y_ic, "ic20_win": y_w,
            "hi_med": hi_m, "lo_med": lo_m, "med_spread": sp,
        })

    s_med = float(hist[hist["total_score"] >= 85]["fwd_20d"].median()) * 100.0 if (hist["total_score"] >= 85).any() else np.nan
    d_med = float(hist[hist["total_score"] < 50]["fwd_20d"].median()) * 100.0 if (hist["total_score"] < 50).any() else np.nan
    med_spread = round(s_med - d_med, 2) if (pd.notna(s_med) and pd.notna(d_med)) else 0.0
    sh_cnt = int(hist["code"].str.startswith("sh.").groupby(hist["code"]).first().sum())
    sz_cnt = int(hist["code"].nunique()) - sh_cnt

    return {
        "has_backtest": True,
        "date_min": str(hist["date"].min()),
        "date_max": str(hist["date"].max()),
        "n_dates": int(hist["date"].nunique()),
        "n_samples": int(len(hist)),
        "n_stocks": int(hist["code"].nunique()),
        "sh_stocks": sh_cnt,
        "sz_stocks": sz_cnt,
        "ic_20d": ic20, "ic20_pos_rate": ic20_w,
        "ic_40d": ic40, "ic40_pos_rate": ic40_w,
        "med_spread_20d": med_spread,
        "tiers": tier_rows,
        "stages": stage_rows,
        "pos_zones": pos_rows,
        "regimes": regime_rows,
        "factors": factor_rows,
        "yearly": yearly_rows,
    }


def build_ai_readable_text(
    audit: Dict,
    latest_df: pd.DataFrame,
    name_map: Dict[str, str],
    quotes_map: Dict[str, Dict],
    scan_mode: str,
    fetch_note: str,
    elapsed_sec: float,
    focus_code: Optional[str],
) -> str:
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    latest_date = str(latest_df["date"].max()) if not latest_df.empty else "-"
    lines = [
        "=== 天平V1.2_AI直读复盘数据包 ===",
        f"[META] 模式={scan_mode} | 数据={fetch_note} | 总耗时={elapsed_sec:.0f}秒 | 最新日={latest_date} | 生成={now_str}",
    ]
    if audit.get("has_backtest"):
        lines.append(
            f"[CORE] 区间={audit['date_min']}~{audit['date_max']} | 截面={audit['n_dates']}期 | "
            f"主板={audit['n_stocks']}只(沪{audit['sh_stocks']}/深{audit['sz_stocks']}) | 样本={audit['n_samples']} | "
            f"20日IC={audit['ic_20d']:+.4f}(胜率{audit['ic20_pos_rate']}%) | "
            f"40日IC={audit['ic_40d']:+.4f}(胜率{audit['ic40_pos_rate']}%) | S减D中位20日差={audit['med_spread_20d']:+.2f}%"
        )
        lines.append("\n[TIERS 五档单调性(含去极值均值与收益回撤比)] 档位 | 样本(占比) | 20日去极值均(原均) | 20日中位 | 胜率 | 40日去极值 | 60日去极值 | 20日回撤 | 收益回撤比")
        for r in audit["tiers"]:
            lines.append(
                f"- {r['tier']} | n={r['count']}({r['pct_share']:.1f}%) | "
                f"w20={r['winz_20d']:+.2f}%(raw={r['raw_20d']:+.2f}%) | med20={r['med_20d']:+.2f}% | "
                f"win={r['win_20d']:.1f}% | w40={r['winz_40d']:+.2f}% | w60={r['winz_60d']:+.2f}% | "
                f"mdd20={r['mdd_20d']:.2f}% | calmar={r['calmar_20']:+.3f}"
            )

        lines.append("\n[POS_ZONES 高中低三水位独立验真(中位数对比)] 水位区 | 样本 | 20日IC | 高分(>=75)中位 | 低分(<55)中位 | 中位差")
        for r in audit["pos_zones"]:
            hi_s = f"{r['hi_med']:+.2f}%(n={r['hi_cnt']})" if pd.notna(r["hi_med"]) else "-"
            lo_s = f"{r['lo_med']:+.2f}%" if pd.notna(r["lo_med"]) else "-"
            sp_s = f"{r['med_spread']:+.2f}%" if pd.notna(r["med_spread"]) else "-"
            lines.append(f"- {r['zone']} | n={r['count']} | IC20={r['ic20']:+.4f}({r['win20']:.0f}%) | 高={hi_s} | 低={lo_s} | 差={sp_s}")

        lines.append("\n[REGIME 大盘牛熊体制拆解(中位数对比)] 体制 | 样本 | 20日IC | 高分(>=80)中位 | 低分(<50)中位 | 中位差")
        for r in audit["regimes"]:
            hi_s = f"{r['hi_med']:+.2f}%" if pd.notna(r["hi_med"]) else "-"
            lo_s = f"{r['lo_med']:+.2f}%" if pd.notna(r["lo_med"]) else "-"
            sp_s = f"{r['med_spread']:+.2f}%" if pd.notna(r["med_spread"]) else "-"
            lines.append(f"- {r['regime']} | n={r['count']} | IC20={r['ic20']:+.4f}({r['ic_win']:.0f}%) | 高={hi_s} | 低={lo_s} | 差={sp_s}")

        lines.append("\n[STAGES 生命周期6阶段(去极值)] 阶段 | 样本 | 均分 | 20日去极值 | 20日中位 | 胜率 | 40日去极值 | 回撤 | 收益回撤比")
        for r in audit["stages"]:
            lines.append(
                f"- {r['stage']} | n={r['count']} | score={r['avg_score']:.1f} | "
                f"w20={r['winz_20d']:+.2f}% | med20={r['med_20d']:+.2f}% | win={r['win_20d']:.1f}% | "
                f"w40={r['winz_40d']:+.2f}% | mdd20={r['mdd_20d']:.2f}% | calmar={r['calmar_20']:+.3f}"
            )

        lines.append("\n[FACTORS 六大维度独立IC] 维度 | 20日IC(正胜率) | 40日IC(正胜率)")
        for r in audit["factors"]:
            lines.append(f"- {r['label']} | IC20={r['ic20']:+.4f}({r['win20']:.0f}%) | IC40={r['ic40']:+.4f}({r['win40']:.0f}%)")

        lines.append("\n[YEARLY 分年度检验(中位数对比)] 年份 | 样本 | 20日IC | 高分(>=80)中位 | 低分(<50)中位 | 中位差")
        for r in audit["yearly"]:
            hi_s = f"{r['hi_med']:+.2f}%" if pd.notna(r["hi_med"]) else "-"
            lo_s = f"{r['lo_med']:+.2f}%" if pd.notna(r["lo_med"]) else "-"
            sp_s = f"{r['med_spread']:+.2f}%" if pd.notna(r["med_spread"]) else "-"
            lines.append(f"- {r['year']} | n={r['samples']} | IC20={r['ic20']:+.4f}({r['ic20_win']:.0f}%) | 高={hi_s} | 低={lo_s} | 差={sp_s}")

    def _fmt_stock(r: pd.Series) -> str:
        c = r["code"]
        nm = name_map.get(c, c)
        px = (quotes_map.get(c) or {}).get("raw_price", np.nan)
        px_s = f"{px:.2f}" if pd.notna(px) else "-"
        pe_s = f"{r['pe_now']:.1f}" if pd.notna(r["pe_now"]) else "-"
        pb_s = f"{r['pb_now']:.2f}" if pd.notna(r["pb_now"]) else "-"
        return (
            f"- {c} {nm} 现价={px_s} PE={pe_s} PB={pb_s} | 总分={r['total_score']:.1f}({r['grade']}) | "
            f"阶段={r['stage']} | 体温={r['temp_tag']} | 六维=[洁{r['dim1_clean']:.1f}/波{r['dim2_vcp']:.1f}/"
            f"本{r['dim3_cost']:.1f}/阶{r['dim4_stage']:.1f}/节{r['dim5_rhythm']:.1f}/风{r['dim6_risk']:.1f}] | "
            f"水位={r['pos_250']:.0f}% 偏成本={r['cost_dev_pct']:+.1f}% 套牢={r['overhead_pct']:.0f}% "
            f"上影={int(r['quant_spikes'])}次 换手={r['turn_20']:.2f}% 均额={r['amt_yi']:.2f}亿 | 挑刺:{pick_top_devil(r)}"
        )

    if focus_code:
        norm = normalize_stock_code(focus_code)
        sub_f = latest_df[latest_df["code"] == norm]
        if not sub_f.empty:
            lines.append(f"\n[FOCUS 单票深度体检 {norm}]")
            lines.append(_fmt_stock(sub_f.iloc[0]))

    if not latest_df.empty:
        top12 = latest_df[latest_df["is_st"] == 0].sort_values("total_score", ascending=False).head(12)
        lines.append(f"\n[LATEST 最新日客观高分榜 Top12 ({latest_date})]")
        for _, r in top12.iterrows():
            lines.append(_fmt_stock(r))

    lines.append("=== END OF REPORT ===")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="天平 V1.2 极速纯TXT评价与盲测引擎")
    parser.add_argument("--mode", choices=["fast_sample", "full_mainboard", "single_stock"], default="fast_sample")
    parser.add_argument("--sample-size", type=int, default=300)
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=28)
    parser.add_argument("--max-fetch-sec", type=int, default=150)
    parser.add_argument("--stock", type=str, default="")
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--text-output", type=str, default="docs/evaluator_v1_ai_report.txt")
    args = parser.parse_args()

    t_start = time.time()
    single_code = args.stock.strip() if args.stock else None
    if args.mode == "single_stock" and not single_code:
        raise ValueError("single_stock 模式下必须传入 --stock 股票代码（如 600519）")

    data_df, bm_df, name_map, quotes_map, fetch_note = load_or_fetch_market_data(
        cache_dir=args.cache_dir,
        scan_mode=args.mode,
        sample_size=args.sample_size,
        years=args.years,
        http_workers=args.http_workers,
        max_fetch_sec=args.max_fetch_sec,
        single_code=single_code,
    )

    bm_map = {
        r["date"]: (
            0.0 if pd.isna(r["bm_ret_20"]) else float(r["bm_ret_20"]),
            0.0 if pd.isna(r["bm_ret_60"]) else float(r["bm_ret_60"]),
            int(r["bm_bull"]),
        )
        for _, r in bm_df.iterrows()
    }
    all_bm_dates = bm_df["date"].tolist()
    eval_dates = all_bm_dates[130:-15:EVAL_STEP_DAYS] if len(all_bm_dates) > 160 else []

    t_eval = time.time()
    grouped = [
        (code, grp.copy(), bm_map, eval_dates, quotes_map.get(code, {}))
        for code, grp in data_df.groupby("code")
    ]
    log(f"[Eval] 开始极速计算 {len(grouped)} 只沪深主板股 (截面={len(eval_dates)}期)...")

    all_records: List[Dict] = []
    cpu_workers = max(1, min(os.cpu_count() or 2, 4, len(grouped)))
    if cpu_workers == 1 or len(grouped) < 30:
        for item in grouped:
            all_records.extend(evaluate_single_stock_v12(item))
    else:
        ctx = mp.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=cpu_workers, mp_context=ctx) as ex:
            for recs in ex.map(evaluate_single_stock_v12, grouped, chunksize=20):
                all_records.extend(recs)

    if not all_records:
        raise RuntimeError("未能产出有效评估记录，请检查数据源状态")
    log(f"[Eval Done] 计算完成: {len(all_records):,} 条记录，耗时 {time.time() - t_eval:.1f}s")

    panel = assign_grades(pd.DataFrame(all_records))
    audit = run_backtest_audit_v12(panel)
    latest_df = panel[panel["is_latest"] == 1].copy()
    elapsed_sec = time.time() - t_start

    ai_text = build_ai_readable_text(
        audit=audit, latest_df=latest_df, name_map=name_map, quotes_map=quotes_map,
        scan_mode=args.mode, fetch_note=fetch_note, elapsed_sec=elapsed_sec, focus_code=single_code,
    )

    if os.path.dirname(args.text_output):
        os.makedirs(os.path.dirname(args.text_output), exist_ok=True)
    with open(args.text_output, "w", encoding="utf-8") as f:
        f.write(ai_text)
    log(f"[TXT] 复盘纯文本已写入: {args.text_output}")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write("### 🤖 天平 V1.2 · AI 直读复盘纯文本（点右上角复制直接发给 AI）\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全部完成，总耗时 {elapsed_sec:.1f}s")


if __name__ == "__main__":
    main()