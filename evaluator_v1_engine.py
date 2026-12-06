#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
天平 V1.1 (EquityEvaluator V1.1) · 极速HTTP多源 + 反量化收割/VCP/位置中立全景评价与6年盲测引擎
- 速度革命：Eastmoney/Tencent HTTP 20并发抓取 + 沪深均匀分层抽样，300只6年数据 ~30秒跑完
- 算法重构（基于 V1.0 6年实证）：
    1) 反量化收割与微结构洁净度 (24分)：量化上影指纹 + 多空影线净承接 + 碎阳防钓鱼 + 换手钟形分
    2) 筹码锁仓与成本贴合度 (20分)：剔除位置共线性，重权90%收敛 + 距主力成本贴合 + 缩量锁仓
    3) 波动率压缩(VCP)与底盘安全垫 (18分)：20/60日振幅收口 + 低波底盘 + 估值/水位安全垫
    4) 生命周期与“第一步启动”定性 (16分)：第一步启动最高甜点，高位派发清零熔断
    5) 反透支节奏与稳健韧性 (14分)：彻底砍掉追高RPS毒药，奖赏中期稳健+短期不透支
    6) 硬风控与一票熔断 (8分)：量化上影>=4次/ST/跌停冲击/高位派发直接封顶
- 多维度验真：五档单调性 + 6阶段 + 大盘牛熊体制拆解 + 高中低三水位独立验真 + 全子因子独立IC
"""

import argparse
import concurrent.futures
import datetime as dt
import html
import json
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

SOCKET_TIMEOUT_SEC = 8.0
socket.setdefaulttimeout(SOCKET_TIMEOUT_SEC)

MAINBOARD_SH_PREFIXES = ("sh.600", "sh.601", "sh.603", "sh.605")
MAINBOARD_SZ_PREFIXES = ("sz.000", "sz.001", "sz.002", "sz.003")
FRICTION_ROUNDTRIP = 0.0025  # 双边滑点 + 佣金 + 印花税 = 0.25%
EVAL_STEP_DAYS = 20          # 每 20 个交易日做一次跨截面盲测快照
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


def make_session(pool_size: int = 32) -> requests.Session:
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
# 一、极速 HTTP 多源数据层 (Eastmoney 主 / Tencent 极速备 / BaoStock 兜底)
# ============================================================
def fetch_universe_fast(sess: requests.Session) -> pd.DataFrame:
    """优先用 Eastmoney HTTP 2秒拉全主板名单；失败则降级 BaoStock"""
    try:
        rows = []
        # 沪深主板：m:1+t:2 (沪主板), m:0+t:6 (深主板)
        fs = "m:1+t:2,m:0+t:6"
        page = 1
        while page <= 40:
            url = "https://82.push2.eastmoney.com/api/qt/clist/get"
            params = {
                "pn": page, "pz": 200, "po": 1, "np": 1,
                "ut": "bd1d9ddb04089700cf9c27f6f7426281",
                "fltt": 2, "invt": 2, "fid": "f12", "fs": fs,
                "fields": "f12,f13,f14",
            }
            resp = sess.get(url, params=params, timeout=6)
            js = resp.json()
            diff = (js.get("data") or {}).get("diff") or []
            if not diff:
                break
            for item in diff:
                num = str(item.get("f12", "")).strip()
                mkt = "sh" if str(item.get("f13")) == "1" else "sz"
                name = str(item.get("f14", "")).strip()
                code = f"{mkt}.{num}"
                if is_mainboard_code(code):
                    rows.append({"code": code, "code_name": name})
            if len(diff) < 200:
                break
            page += 1
        if len(rows) >= 1500:
            df = pd.DataFrame(rows).drop_duplicates(subset=["code"]).sort_values("code").reset_index(drop=True)
            log(f"[Universe] Eastmoney HTTP 秒拉沪深主板名单成功: {len(df)} 只")
            return df
    except Exception as exc:
        log(f"[Universe Warn] Eastmoney 名单接口跳过({exc})，自动切换 BaoStock...")

    import baostock as bs
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"BaoStock 登录失败: {lg.error_msg}")
    try:
        today = dt.date.today()
        df = pd.DataFrame()
        for offset in range(12):
            d_str = (today - dt.timedelta(days=offset)).strftime("%Y-%m-%d")
            rs = bs.query_all_stock(day=d_str)
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            if rows:
                df = pd.DataFrame(rows, columns=rs.fields)
                break
        if df.empty:
            raise RuntimeError("无法获取沪深主板股票名单")
        df = df[df["code"].apply(is_mainboard_code)].drop_duplicates(subset=["code"]).sort_values("code").reset_index(drop=True)
        log(f"[Universe] BaoStock 获取沪深主板名单成功: {len(df)} 只")
        return df[["code", "code_name"]]
    finally:
        try:
            bs.logout()
        except Exception:
            pass


def fetch_tencent_quotes_bulk(sess: requests.Session, codes: List[str]) -> Dict[str, Dict]:
    """腾讯实时批量快照：每次 60 只，300 只不到 1 秒！精准获取现价/PE/PB/流通市值/是否ST"""
    out: Dict[str, Dict] = {}
    if not codes:
        return out
    batch_size = 60
    for i in range(0, len(codes), batch_size):
        batch = codes[i:i + batch_size]
        q_str = ",".join(to_tx_sym(c) for c in batch)
        try:
            resp = sess.get(f"https://qt.gtimg.cn/q={q_str}", timeout=6)
            resp.encoding = "gbk"
            text = resp.text
            for line in text.splitlines():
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
                price = _f(3)
                turn = _f(38)
                pe_ttm = _f(39)
                float_mv_yi = _f(44)
                total_mv_yi = _f(45)
                pb = _f(46)
                is_st = 1 if ("ST" in name.upper() or "退" in name) else 0
                out[code] = {
                    "name": name,
                    "raw_price": price,
                    "turn_now": turn,
                    "pe_ttm": pe_ttm,
                    "pb_mrq": pb,
                    "float_mv_yi": float_mv_yi,
                    "total_mv_yi": total_mv_yi,
                    "is_st": is_st,
                }
        except Exception:
            continue
    return out


def _fetch_one_eastmoney(sess: requests.Session, code: str, beg: str, end: str) -> Optional[pd.DataFrame]:
    """Eastmoney 后复权日线 (fqt=2)，自带精确成交额与换手率"""
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        "secid": to_em_secid(code),
        "klt": 101,
        "fqt": 2,  # 后复权，杜绝前复权负价和分红未来泄露
        "beg": beg.replace("-", ""),
        "end": end.replace("-", ""),
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    resp = sess.get(url, params=params, timeout=6)
    js = resp.json()
    klines = (js.get("data") or {}).get("klines") or []
    if len(klines) < 60:
        return None
    recs = []
    for line in klines:
        p = line.split(",")
        if len(p) < 11:
            continue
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
    """Tencent HTTP 后复权日线（GitHub 海外节点永不封禁），按两段拼齐 6 年"""
    sym = to_tx_sym(code)
    start_dt = dt.datetime.strptime(start_date, "%Y-%m-%d").date()
    end_dt = dt.datetime.strptime(end_date, "%Y-%m-%d").date()
    mid_dt = start_dt + dt.timedelta(days=(end_dt - start_dt).days // 2)
    segments = [
        (start_date, mid_dt.strftime("%Y-%m-%d")),
        ((mid_dt + dt.timedelta(days=1)).strftime("%Y-%m-%d"), end_date),
    ]
    rows = []
    for s_d, e_d in segments:
        url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
        params = {"param": f"{sym},day,{s_d},{e_d},900,hfq"}
        resp = sess.get(url, params=params, timeout=6)
        js = resp.json()
        node = (js.get("data") or {}).get(sym) or {}
        arr = node.get("hfqday") or node.get("day") or []
        for item in arr:
            if len(item) >= 6:
                rows.append((item[0], item[1], item[2], item[3], item[4], item[5]))
    if len(rows) < 60:
        return None

    df = pd.DataFrame(rows, columns=["date", "open", "close", "high", "low", "volume"])
    df = df.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    for col in ["open", "close", "high", "low", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["open", "close", "high", "low"])
    df = df[df["close"] > 0].copy()
    if len(df) < 60:
        return None

    df["code"] = code
    df["pctChg"] = df["close"].pct_change() * 100.0

    # 用最新快照标定真实换手率与成交额比例（仅用于 Tencent 备源兜底）
    q = quote_info or {}
    raw_px = q.get("raw_price", np.nan)
    float_mv_yi = q.get("float_mv_yi", np.nan)
    if pd.notna(raw_px) and raw_px > 0 and pd.notna(float_mv_yi) and float_mv_yi > 0:
        float_shares = (float_mv_yi * 1e8) / raw_px
        df["turn"] = np.clip((df["volume"] * 100.0) / max(float_shares, 1.0) * 100.0, 0.02, 40.0)
        # 按最新价/最新后复权价换算各日近似成交额（元）
        hfq_scale = raw_px / float(df["close"].iloc[-1])
        df["amount"] = df["volume"] * 100.0 * (df["close"] * hfq_scale)
    else:
        med_v = df["volume"].rolling(120, min_periods=20).median().bfill().replace(0, np.nan)
        df["turn"] = np.clip((df["volume"] / med_v) * 1.5, 0.05, 35.0).fillna(1.2)
        df["amount"] = df["volume"] * 100.0 * df["close"]
    return df


def fetch_benchmark_fast(sess: requests.Session, start_date: str, end_date: str) -> pd.DataFrame:
    """优先 HTTP 1秒拉上证指数 6 年日线，用于大盘多空体制与相对强弱基准"""
    df = None
    try:
        df = _fetch_one_eastmoney(sess, "sh.000001", start_date, end_date)
    except Exception:
        pass
    if df is None:
        try:
            df = _fetch_one_tencent(sess, "sh.000001", start_date, end_date, None)
        except Exception:
            pass
    if df is None or df.empty:
        import baostock as bs
        lg = bs.login()
        try:
            rs = bs.query_history_k_data_plus(
                "sh.000001", "date,close,pctChg", start_date=start_date, end_date=end_date,
                frequency="d", adjustflag="3"
            )
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            df = pd.DataFrame(rows, columns=rs.fields)
        finally:
            try:
                bs.logout()
            except Exception:
                pass

    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("date").drop_duplicates("date").reset_index(drop=True)
    df["bm_ma20"] = df["close"].rolling(20).mean()
    df["bm_ma60"] = df["close"].rolling(60).mean()
    df["bm_ret_20"] = df["close"].pct_change(20)
    df["bm_ret_60"] = df["close"].pct_change(60)
    df["bm_bull"] = ((df["close"] >= df["bm_ma60"]) & (df["bm_ma20"] >= df["bm_ma60"] * 0.985)).astype(int)
    return df[["date", "close", "bm_ret_20", "bm_ret_60", "bm_bull"]]


def clean_kline_df(df: pd.DataFrame) -> pd.DataFrame:
    num_cols = ["open", "high", "low", "close", "volume", "amount", "pctChg", "turn"]
    for col in num_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df["date"] = df["date"].astype(str)
    df["code"] = df["code"].astype(str)
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[df["close"] > 0].copy()
    return df[["date", "code", "open", "high", "low", "close", "volume", "amount", "pctChg", "turn"]]


def stratified_sample_codes(all_codes: List[str], sample_size: int) -> List[str]:
    """严格沪深主板 50/50 均匀分层抽样，彻底消灭 V1.0 全是沪市 600 的偏差"""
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
    # 交替穿插沪深，即使中途熔断也是 50/50 沪深均匀
    interleaved = []
    sh_p = [c for c in picked if c.startswith("sh.")]
    sz_p = [c for c in picked if c.startswith("sz.")]
    for i in range(max(len(sh_p), len(sz_p))):
        if i < len(sh_p):
            interleaved.append(sh_p[i])
        if i < len(sz_p):
            interleaved.append(sz_p[i])
    return interleaved


def probe_best_http_source(sess: requests.Session, start_date: str, end_date: str) -> str:
    """启动时花 2 秒自动探测海外节点最快 HTTP 主源"""
    try:
        t0 = time.time()
        df_em = _fetch_one_eastmoney(sess, "sh.600519", start_date, end_date)
        if df_em is not None and len(df_em) > 200:
            log(f"[Probe] Eastmoney HTTP 极速通道畅通 ({time.time()-t0:.2f}s)，设为首选主源")
            return "eastmoney"
    except Exception as exc:
        log(f"[Probe] Eastmoney 海外受限({exc})，自动切换 Tencent HTTP 极速主源")
    try:
        t0 = time.time()
        df_tx = _fetch_one_tencent(sess, "sh.600519", start_date, end_date, None)
        if df_tx is not None and len(df_tx) > 200:
            log(f"[Probe] Tencent HTTP 极速通道畅通 ({time.time()-t0:.2f}s)，设为首选主源")
            return "tencent"
    except Exception as exc:
        log(f"[Probe Warn] Tencent 探测异常({exc})，将双源混合重试")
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
    sess = make_session(pool_size=http_workers + 8)

    universe_path = os.path.join(cache_dir, "mainboard_universe_v11.parquet")
    bm_path = os.path.join(cache_dir, "benchmark_sh000001_v11.parquet")
    pool_path = os.path.join(cache_dir, f"mainboard_http_pool_{years}y_v11.parquet")

    if os.path.exists(universe_path):
        uni_df = pd.read_parquet(universe_path)
    else:
        uni_df = fetch_universe_fast(sess)
        uni_df.to_parquet(universe_path, index=False)
    name_map = dict(zip(uni_df["code"], uni_df["code_name"]))

    if os.path.exists(bm_path):
        bm_df = pd.read_parquet(bm_path)
    else:
        bm_df = fetch_benchmark_fast(sess, start_date, end_date)
        bm_df.to_parquet(bm_path, index=False)

    all_codes = uni_df["code"].tolist()
    if scan_mode == "single_stock" and single_code:
        target_codes = [normalize_stock_code(single_code)]
    elif scan_mode == "fast_sample":
        target_codes = stratified_sample_codes(all_codes, sample_size)
    else:
        # 全主板也按沪深交错打乱顺序，确保哪怕触发软熔断样本也是沪深 50/50 均匀
        target_codes = stratified_sample_codes(all_codes, len(all_codes))

    # 1 秒级拉取目标股票的腾讯实时快照（提供最新真实股价、PE/PB、流通市值、是否 ST）
    t_q = time.time()
    quotes_map = fetch_tencent_quotes_bulk(sess, target_codes)
    log(f"[Quotes] 腾讯批量实时快照完成: {len(quotes_map)}/{len(target_codes)} 只，耗时 {time.time()-t_q:.1f}s")
    for c, info in quotes_map.items():
        if info.get("name"):
            name_map[c] = info["name"]

    pool_df = pd.read_parquet(pool_path) if os.path.exists(pool_path) else pd.DataFrame()
    cached_codes = set(pool_df["code"].unique()) if not pool_df.empty else set()
    missing_codes = [c for c in target_codes if c not in cached_codes]

    fetch_note = f"100%命中缓存({len(cached_codes)}只)"
    if missing_codes:
        primary_src = probe_best_http_source(sess, start_date, end_date)
        t0 = time.time()
        deadline_ts = t0 + max_fetch_sec
        log(f"[Fetch] 主源={primary_src} | 待抓={len(missing_codes)} 只 | 并发={http_workers}线程 | 软熔断={max_fetch_sec}s")

        def _fetch_one(code: str) -> Optional[pd.DataFrame]:
            if time.time() >= deadline_ts:
                return None
            q_info = quotes_map.get(code)
            if primary_src == "eastmoney":
                try:
                    d1 = _fetch_one_eastmoney(sess, code, start_date, end_date)
                    if d1 is not None:
                        return d1
                except Exception:
                    pass
                try:
                    return _fetch_one_tencent(sess, code, start_date, end_date, q_info)
                except Exception:
                    return None
            else:
                try:
                    d1 = _fetch_one_tencent(sess, code, start_date, end_date, q_info)
                    if d1 is not None:
                        return d1
                except Exception:
                    pass
                try:
                    return _fetch_one_eastmoney(sess, code, start_date, end_date)
                except Exception:
                    return None

        new_frames: List[pd.DataFrame] = []
        done_cnt = 0
        ok_cnt = 0
        fail_cnt = 0
        hit_deadline = False

        with concurrent.futures.ThreadPoolExecutor(max_workers=http_workers) as ex:
            fut_map = {ex.submit(_fetch_one, c): c for c in missing_codes}
            for fut in concurrent.futures.as_completed(fut_map):
                done_cnt += 1
                try:
                    df_one = fut.result(timeout=15)
                    if df_one is not None and not df_one.empty:
                        new_frames.append(df_one)
                        ok_cnt += 1
                    else:
                        fail_cnt += 1
                except Exception:
                    fail_cnt += 1

                if done_cnt % 60 == 0 or done_cnt == len(missing_codes):
                    elapsed = time.time() - t0
                    speed = done_cnt / max(elapsed, 0.1)
                    eta = (len(missing_codes) - done_cnt) / max(speed, 0.1)
                    log(
                        f"[Fetch进度] {done_cnt}/{len(missing_codes)} ({done_cnt/len(missing_codes)*100:.0f}%) | "
                        f"成功={ok_cnt} 跳过={fail_cnt} | 速率={speed:.1f}只/s | 已耗={elapsed:.0f}s | 剩余≈{eta:.0f}s"
                    )
                if time.time() >= deadline_ts:
                    hit_deadline = True
                    log(f"[Fetch熔断] 触达 {max_fetch_sec}s 安全上限，保存已抓 {ok_cnt} 只并继续...")
                    for f_rem in fut_map:
                        f_rem.cancel()
                    break

        if new_frames:
            added_df = clean_kline_df(pd.concat(new_frames, ignore_index=True))
            if not pool_df.empty:
                pool_df = pd.concat([pool_df, added_df], ignore_index=True)
                pool_df = pool_df.drop_duplicates(subset=["code", "date"], keep="last")
            else:
                pool_df = added_df
            pool_df.to_parquet(pool_path, index=False)

        elapsed_all = time.time() - t0
        if hit_deadline:
            fetch_note = f"{primary_src}触达{max_fetch_sec}s熔断(缓存池{pool_df['code'].nunique()}只)"
        else:
            fetch_note = f"{primary_src}高速HTTP完成(新增{ok_cnt}只/跳过{fail_cnt}只,耗时{elapsed_all:.0f}s)"

    if pool_df.empty:
        raise RuntimeError("未能拉取到任何有效主板 K 线数据")

    if scan_mode == "single_stock" and single_code:
        return pool_df, bm_df, name_map, quotes_map, fetch_note

    target_set = set(target_codes)
    work_df = pool_df[pool_df["code"].isin(target_set)].copy()
    if work_df.empty:
        work_df = pool_df.copy()
    return work_df, bm_df, name_map, quotes_map, fetch_note


# ============================================================
# 二、天平 V1.1 重构核心评价引擎（反量化收割 + VCP + 成本贴合 + 反透支）
# ============================================================
def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _lin_score(val: float, low_v: float, high_v: float, max_pts: float) -> float:
    if np.isnan(val) or high_v == low_v:
        return max_pts * 0.5
    return _clamp((val - low_v) / (high_v - low_v), 0.0, 1.0) * max_pts


def _bell_score(val: float, sweet_lo: float, sweet_hi: float, bad_lo: float, bad_hi: float, max_pts: float) -> float:
    """钟形健康分：落在 [sweet_lo, sweet_hi] 得满分，过高或过低平滑衰减"""
    if np.isnan(val):
        return max_pts * 0.5
    if sweet_lo <= val <= sweet_hi:
        return max_pts
    if val < sweet_lo:
        return _lin_score(val, bad_lo, sweet_lo, max_pts)
    return _lin_score(bad_hi - val, 0.0, bad_hi - sweet_hi, max_pts)


def evaluate_single_stock_v11(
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

    ret_10 = s_close.pct_change(10).values
    ret_20 = s_close.pct_change(20).values
    ret_60 = s_close.pct_change(60).values
    ret_120 = s_close.pct_change(120).values

    high_40_prev = pd.Series(highs).shift(1).rolling(40).max().values
    low_40_prev = pd.Series(lows).shift(1).rolling(40).min().values
    high_120 = pd.Series(highs).rolling(120).max().values
    low_250 = pd.Series(lows).rolling(250, min_periods=120).min().values
    high_250 = pd.Series(highs).rolling(250, min_periods=120).max().values

    # ---- 新核武器 1：高频量化上影收割指纹 (V1.0 实证 IC40 = -0.1149) ----
    safe_pre = np.where(precloses > 0, precloses, closes)
    body_top = np.maximum(opens, closes)
    body_bot = np.minimum(opens, closes)
    upper_shadow = (highs - body_top) / safe_pre
    lower_shadow = (body_bot - lows) / safe_pre
    quant_spike = (
        (upper_shadow > 0.025)
        & (turns > np.nan_to_num(turn_ma20, nan=999.0) * 1.25)
        & (closes < highs * 0.975)
    ).astype(np.float64)
    quant_spike_40 = pd.Series(quant_spike).rolling(40).sum().values

    # ---- 新核武器 2：多空影线净承接比 (下影承接 - 上影抛压) ----
    shadow_bal_20 = pd.Series(lower_shadow - upper_shadow).rolling(20).mean().values * 100.0

    # ---- 新核武器 3：VCP 波动率收口 & 低波安全垫 ----
    daily_amp = (highs - lows) / safe_pre
    amp_ma20 = pd.Series(daily_amp).rolling(20).mean().values
    amp_ma60 = pd.Series(daily_amp).rolling(60).mean().values
    vcp_ratio = amp_ma20 / np.maximum(amp_ma60, 1e-4)  # < 0.80 表示明显波动收口
    vol_std_20 = pd.Series(pct_chg).rolling(20).std().values

    # ---- 新核武器 4：防孤立钓鱼大阳线（碎阳稳推度） ----
    max_up_20 = pd.Series(np.maximum(pct_chg, 0.0)).rolling(20).max().values
    sum_abs_20 = pd.Series(np.abs(pct_chg)).rolling(20).sum().values
    spike_concentration = max_up_20 / np.maximum(sum_abs_20, 1.0)  # 越低说明越稳健，过高=单日脉冲诱多

    # 近 60 日最大回撤 & 跌停暴跌冲击
    roll_max_60 = pd.Series(highs).rolling(60).max().values
    dd_from_60h = (closes / np.maximum(roll_max_60, 1e-6) - 1.0)
    crash_20 = pd.Series((pct_chg <= -8.5).astype(np.float64)).rolling(20).sum().values

    # 换手率异常放大倍数（防天量见顶）
    turn_anom = turn_ma5 / np.maximum(turn_ma60, 0.05)

    # 80 档对数网格换手衰减筹码模型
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

        # 筹码核心物理量
        overhead_ratio = float(c_dist[(bins > px * 1.03) & (bins <= px * 1.30)].sum())
        support_ratio = float(c_dist[(bins >= px * 0.85) & (bins <= px * 1.03)].sum())
        avg_cost = float(np.dot(bins, c_dist))
        cost_dev = (px / max(avg_cost, 1e-6) - 1.0)  # 现价相对市场平均成本的偏离度
        cdf = np.cumsum(c_dist)
        p10 = float(bins[min(int(np.searchsorted(cdf, 0.10)), n_bins - 1)])
        p90 = float(bins[min(int(np.searchsorted(cdf, 0.90)), n_bins - 1)])
        chip_conc = (p90 - p10) / (p90 + p10 + 1e-9)

        below_mask = bins <= px * 1.01
        if np.any(below_mask) and c_dist[below_mask].sum() > 0.05:
            support_peak_px = float(bins[below_mask][int(np.argmax(c_dist[below_mask]))])
            dist_to_support = (px - support_peak_px) / px
        else:
            dist_to_support = 0.15

        # ================================================================
        # 维度 1：反量化收割与微结构洁净度 (满分 24 — 实证头号 Alpha)
        # ================================================================
        q_cnt = float(quant_spike_40[i]) if not np.isnan(quant_spike_40[i]) else 0.0
        s_anti_quant = _clamp(9.0 - q_cnt * 2.25, 0.0, 9.0)  # 0次=9分, 4次以上=0分
        sb = float(shadow_bal_20[i]) if not np.isnan(shadow_bal_20[i]) else 0.0
        s_shadow_bal = _lin_score(sb, -1.2, 0.8, 6.0)        # 下影承接强于上影抛压得高分
        sc_val = float(spike_concentration[i]) if not np.isnan(spike_concentration[i]) else 0.25
        s_steady = _lin_score(0.38 - sc_val, 0.0, 0.26, 5.0) # 拒绝单日诱多脉冲
        t20 = float(turn_ma20[i]) if not np.isnan(turn_ma20[i]) else 1.5
        t_an = float(turn_anom[i]) if not np.isnan(turn_anom[i]) else 1.0
        s_turn_bell = _bell_score(t20, 0.5, 3.8, 0.1, 10.0, 2.5) + _bell_score(t_an, 0.65, 1.55, 0.2, 3.2, 1.5)
        dim1_clean = round(s_anti_quant + s_shadow_bal + s_steady + s_turn_bell, 2)

        # ================================================================
        # 维度 2：筹码锁仓与成本贴合度 (满分 20 — 位置中立，剔除共线性)
        # ================================================================
        s_conc = _lin_score(0.35 - chip_conc, 0.0, 0.26, 8.0)                   # 筹码高度单峰收敛
        s_cost_fit = _bell_score(cost_dev, -0.06, 0.08, -0.25, 0.30, 7.0)       # 紧贴主力成本区，拒绝悬空追高
        s_lock = _lin_score(1.8 - t_an, 0.0, 1.1, 2.5) + _lin_score(support_ratio, 0.15, 0.65, 2.5)
        dim2_chip = round(s_conc + s_cost_fit + s_lock, 2)

        # ================================================================
        # 维度 3：波动率压缩(VCP)与底盘安全垫 (满分 18)
        # ================================================================
        vr = float(vcp_ratio[i]) if not np.isnan(vcp_ratio[i]) else 1.0
        vstd = float(vol_std_20[i]) if not np.isnan(vol_std_20[i]) else 2.5
        s_vcp = _lin_score(1.15 - vr, 0.0, 0.45, 4.5) + _lin_score(4.2 - vstd, 0.0, 3.0, 3.5)
        pos_250 = (px - low_250[i]) / max(high_250[i] - low_250[i], 1e-6)
        # 位置中立安全垫：不过度惩罚中位/健康主升，仅防止 92%+ 极端透支且高波
        s_cushion = _lin_score(0.95 - pos_250, 0.0, 0.85, 5.5) + _lin_score(0.28 + dd_from_60h[i], 0.0, 0.26, 4.5)
        dim3_vcp = round(s_vcp + s_cushion, 2)

        # ================================================================
        # 维度 4：生命周期与“第一步启动”定性 (满分 16)
        # ================================================================
        m5, m10, m20, m60, m120 = ma5[i], ma10[i], ma20[i], ma60[i], ma120[i]
        m20_slope = (m20 / ma20[i - 10] - 1.0) if ma20[i - 10] > 0 else 0.0
        m60_slope = (m60 / ma60[i - 20] - 1.0) if ma60[i - 20] > 0 else 0.0
        ma_spread = (max(m5, m10, m20, m60) - min(m5, m10, m20, m60)) / (m20 + 1e-9)

        box_amp_40 = (
            (high_40_prev[i] - low_40_prev[i]) / max(low_40_prev[i], 1e-6)
            if not np.isnan(low_40_prev[i]) else 0.3
        )
        r10 = float(ret_10[i]) if not np.isnan(ret_10[i]) else 0.0
        r20 = float(ret_20[i]) if not np.isnan(ret_20[i]) else 0.0
        r60 = float(ret_60[i]) if not np.isnan(ret_60[i]) else 0.0
        bias_20 = (px / m20 - 1.0) if m20 > 0 else 0.0
        vol_ratio_5_20 = (turn_ma5[i] / max(turn_ma20[i], 1e-4)) if not np.isnan(turn_ma20[i]) else 1.0

        is_distributing = (
            (pos_250 > 0.75 and q_cnt >= 3)
            or (r60 > 0.40 and t_an > 1.8 and (px < m10 or q_cnt >= 2))
            or (t_an > 2.8 and bias_20 > 0.12)
        )
        is_first_step = (
            (box_amp_40 <= 0.22 or ma_spread <= 0.08 or vr <= 0.88)
            and (px >= m20 and m20_slope >= 0.0)
            and (0.01 <= r20 <= 0.14)
            and (0.95 <= vol_ratio_5_20 <= 2.0)
            and (q_cnt <= 1)
            and (not is_distributing)
        )
        is_bottom_base = (
            (pos_250 <= 0.42)
            and (box_amp_40 <= 0.20 or vstd <= 2.3)
            and (q_cnt <= 1)
            and (m20_slope >= -0.02)
            and (not is_distributing)
        )
        is_pullback = (
            (m20 >= m60 * 0.98 and m60_slope >= -0.01)
            and (-0.04 <= bias_20 <= 0.03)
            and (vol_ratio_5_20 <= 0.95)
            and (q_cnt <= 2)
            and (not is_distributing)
        )
        is_steady_uptrend = (
            (px > m20 and m20 > m60 and m20_slope > 0.005)
            and (q_cnt <= 1 and bias_20 <= 0.08 and vstd <= 3.0)
            and (not is_distributing)
        )
        is_downtrend = (px < m20 and m20 < m60 and m60_slope < -0.015)

        if is_distributing:
            stage, dim4_stage = "高位派发警示", 0.0
        elif is_first_step:
            stage, dim4_stage = "第一步启动", 16.0
        elif is_bottom_base:
            stage, dim4_stage = "低位缩量蓄势", 13.5
        elif is_pullback:
            stage, dim4_stage = "中继缩量回踩", 12.0
        elif is_steady_uptrend:
            stage, dim4_stage = "低波稳步主升", 11.5
        elif is_downtrend:
            stage, dim4_stage = "下降通道压制", 5.5
        else:
            stage, dim4_stage = "震荡整理", 8.5

        # ================================================================
        # 维度 5：短期反透支与稳健节奏分 (满分 14 — 彻底替换负IC的追涨RPS)
        # ================================================================
        # 不追高透支：20日涨幅落在 [-10%, +8%] 最佳，暴涨 >25% 透支得分归零
        s_anti_chase = _bell_score(r20, -0.10, 0.08, -0.28, 0.26, 7.0)
        # 60日中期稳健（不暴涨透支，不过度崩塌）
        s_mid_rhythm = _bell_score(r60, -0.12, 0.18, -0.38, 0.48, 4.0)
        # 乖离舒适度（紧贴 20 日均线）
        s_bias = _bell_score(bias_20, -0.05, 0.05, -0.16, 0.16, 3.0)
        dim5_rhythm = round(s_anti_chase + s_mid_rhythm + s_bias, 2)

        # ================================================================
        # 维度 6：硬风控与一票熔断 (满分 8)
        # ================================================================
        amt_yi = (amt_ma20[i] / 1e8) if not np.isnan(amt_ma20[i]) else 0.0
        dim6_risk = 8.0
        red_flags: List[str] = []
        hard_cap = 0
        if is_latest and is_st_latest == 1:
            dim6_risk -= 6.0
            hard_cap = 1
            red_flags.append("ST/退市风险股")
        if q_cnt >= 4:
            dim6_risk -= 4.5
            hard_cap = 1
            red_flags.append(f"高频量化重度控盘(40日{int(q_cnt)}次放量长上影)")
        if is_distributing:
            dim6_risk -= 4.0
            hard_cap = 1
            red_flags.append("高位派发/放量滞涨风险")
        if crash_20[i] >= 1:
            dim6_risk -= min(crash_20[i] * 2.0, 4.0)
            red_flags.append(f"近20日出现{int(crash_20[i])}次跌停/暴跌冲击")
        if amt_yi < 0.25:
            dim6_risk -= 2.5
            red_flags.append(f"流动性偏弱(20日均额{amt_yi:.2f}亿)")
        dim6_risk = round(_clamp(dim6_risk, 0.0, 8.0), 2)

        total_score = round(dim1_clean + dim2_chip + dim3_vcp + dim4_stage + dim5_rhythm + dim6_risk, 1)
        if hard_cap == 1:
            total_score = min(total_score, 58.0)

        # 独立风险体温计
        if is_distributing or bias_20 > 0.13 or r20 > 0.25 or q_cnt >= 4:
            temp_tag = "过热/高危"
        elif bias_20 > 0.07 or cost_dev > 0.14:
            temp_tag = "温热(偏离成本)"
        elif -0.04 <= bias_20 <= 0.06 and abs(cost_dev) <= 0.10:
            temp_tag = "舒适贴成本"
        elif vstd <= 1.8 and amt_yi < 0.5:
            temp_tag = "冰点低波"
        else:
            temp_tag = "温和震荡"

        # 大盘体制标签 & 未来实盘收益（T+1 开盘买，剔除一字涨停，扣 0.25% 双边摩擦）
        bm_r20, bm_r60, bm_bull = bm_map.get(d_str, (0.0, 0.0, 1))
        fwd_data: Dict[str, float] = {}
        tradable_next = 0
        if not is_latest and i + 1 < n:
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
            "is_st": is_st_latest if is_latest else 0,
            "bm_bull": int(bm_bull),
            "stage": stage,
            "temp_tag": temp_tag,
            "pos_250": round(float(pos_250) * 100.0, 1),
            "overhead_pct": round(overhead_ratio * 100.0, 1),
            "support_pct": round(support_ratio * 100.0, 1),
            "cost_dev_pct": round(cost_dev * 100.0, 1),
            "dist_support_pct": round(dist_to_support * 100.0, 1),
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
            "dim2_chip": dim2_chip,
            "dim3_vcp": dim3_vcp,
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
        | (panel["dim2_chip"] < 20 * 0.35)
        | (panel["dim3_vcp"] < 18 * 0.32)
        | (panel["hard_cap"] == 1)
    )
    panel["short_board"] = short_board.astype(int)

    def _g(row) -> str:
        sc = row["total_score"]
        if row["hard_cap"] == 1:
            return "D(熔断警示)"
        if sc >= 85:
            return "B(短板降档)" if row["short_board"] == 1 else "S级"
        if sc >= 75:
            return "B(短板降档)" if row["short_board"] == 1 else "A级"
        if sc >= 65:
            return "B级"
        if sc >= 50:
            return "C级"
        return "D级"

    panel["grade"] = panel.apply(_g, axis=1)
    return panel


def build_bull_devil_notes(row: pd.Series) -> Tuple[List[str], List[str]]:
    bulls, devils = [], []
    if row["quant_spikes"] == 0:
        bulls.append("盘面极其洁净：近40日 0 次放量长上影，无高频量化砸盘指纹。")
    if row["stage"] == "第一步启动":
        bulls.append("黄金启动甜点：判定为【第一步启动】，波动收口后温和放量起步。")
    elif row["stage"] == "低位缩量蓄势":
        bulls.append(f"低波安全底盘：判定为【低位缩量蓄势】，20日波动率仅{row['vol_std_20']:.2f}%。")
    if row["vcp_ratio"] <= 0.85:
        bulls.append(f"VCP波动收口：20/60日振幅比收缩至{row['vcp_ratio']:.2f}，筹码锁定良好。")
    if abs(row["cost_dev_pct"]) <= 6.0:
        bulls.append(f"紧贴主力成本：现价偏离筹码平均成本仅{row['cost_dev_pct']:+.1f}%，下方支撑{row['support_pct']:.1f}%。")
    if row["shadow_bal"] >= 0.15:
        bulls.append(f"盘中逢低有承接：20日多空影线净承接+{row['shadow_bal']:.2f}%。")
    if len(bulls) < 2:
        bulls.append(f"当前1年水位{row['pos_250']:.0f}%，20日均额{row['amt_yi']:.2f}亿，换手{row['turn_20']:.2f}%。")

    if row["red_flags"]:
        devils.append(f"红线熔断提示：{row['red_flags']}。")
    if row["quant_spikes"] >= 2:
        devils.append(f"量化上影警报：近40日出现{int(row['quant_spikes'])}次放量长上影冲高回落。")
    if row["overhead_pct"] >= 22.0:
        devils.append(f"上方筹码阻力：现价上方3%~30%存约{row['overhead_pct']:.1f}%套牢盘需消化。")
    if row["cost_dev_pct"] >= 12.0 or row["bias_20_pct"] >= 8.0:
        devils.append(f"短线偏离成本：距筹码均价{row['cost_dev_pct']:+.1f}%，偏离20日线{row['bias_20_pct']:+.1f}%。")
    if row["turn_anom"] >= 2.0:
        devils.append(f"换手放大偏快：近5日换手达60日均值的{row['turn_anom']:.2f}倍，谨防短线兑现。")
    if row["amt_yi"] < 0.6:
        devils.append(f"资金容量偏小：近20日均额仅{row['amt_yi']:.2f}亿元。")
    if len(devils) < 2:
        devils.append("人工终审必查：确认近期无大额解禁、股东减持或业绩预告暴雷。")
    return bulls[:3], devils[:3]


# ============================================================
# 三、全维度盲测审计（五档 + 6阶段 + 牛熊体制 + 高中低三水位 + 全子因子IC）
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


def run_backtest_audit_v11(panel: pd.DataFrame) -> Dict:
    hist = panel[(panel["is_latest"] == 0) & (panel["tradable_next"] == 1)].copy()
    if hist.empty or "fwd_20d" not in hist.columns:
        return {"has_backtest": False}

    ic20, ic20_w = _calc_ic(hist, "total_score", "fwd_20d")
    ic40, ic40_w = _calc_ic(hist, "total_score", "fwd_40d")

    # 1. 五档评分单调性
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
            v = sub[f"fwd_{h}d"].dropna() if f"fwd_{h}d" in sub.columns else pd.Series(dtype=float)
            mv = sub[f"mdd_{h}d"].dropna() if f"mdd_{h}d" in sub.columns else pd.Series(dtype=float)
            row[f"avg_{h}d"] = round(float(v.mean()) * 100.0, 2) if len(v) else np.nan
            row[f"med_{h}d"] = round(float(v.median()) * 100.0, 2) if len(v) else np.nan
            row[f"win_{h}d"] = round(float((v > 0).mean()) * 100.0, 1) if len(v) else np.nan
            row[f"mdd_{h}d"] = round(float(mv.mean()) * 100.0, 2) if len(mv) else np.nan
        tier_rows.append(row)

    # 2. 生命周期 6 阶段
    stage_order = ["第一步启动", "低位缩量蓄势", "中继缩量回踩", "低波稳步主升", "震荡整理", "下降通道压制", "高位派发警示"]
    stage_rows = []
    for st in stage_order:
        sub = hist[hist["stage"] == st]
        if sub.empty:
            continue
        v20, v40, m20 = sub["fwd_20d"].dropna(), sub["fwd_40d"].dropna(), sub["mdd_20d"].dropna()
        stage_rows.append({
            "stage": st, "count": int(len(sub)),
            "avg_score": round(float(sub["total_score"].mean()), 1),
            "avg_20d": round(float(v20.mean()) * 100.0, 2) if len(v20) else np.nan,
            "win_20d": round(float((v20 > 0).mean()) * 100.0, 1) if len(v20) else np.nan,
            "avg_40d": round(float(v40.mean()) * 100.0, 2) if len(v40) else np.nan,
            "mdd_20d": round(float(m20.mean()) * 100.0, 2) if len(m20) else np.nan,
        })

    # 3. 高中低三水位独立验真（证明“对所有位置一视同仁”都能挑出更好的票）
    pos_rows = []
    for p_lbl, cond in [
        ("低位区(<35%)", hist["pos_250"] < 35),
        ("中位区(35%-70%)", (hist["pos_250"] >= 35) & (hist["pos_250"] <= 70)),
        ("高位区(>70%)", hist["pos_250"] > 70),
    ]:
        sub = hist[cond]
        if len(sub) < 50:
            continue
        hi = sub[sub["total_score"] >= 75]["fwd_20d"].dropna()
        lo = sub[sub["total_score"] < 55]["fwd_20d"].dropna()
        p_ic20, p_w20 = _calc_ic(sub, "total_score", "fwd_20d")
        hi_m = round(float(hi.mean()) * 100.0, 2) if len(hi) else np.nan
        lo_m = round(float(lo.mean()) * 100.0, 2) if len(lo) else np.nan
        sp = round(hi_m - lo_m, 2) if (pd.notna(hi_m) and pd.notna(lo_m)) else np.nan
        pos_rows.append({
            "zone": p_lbl, "count": int(len(sub)), "ic20": p_ic20, "win20": p_w20,
            "hi_cnt": int(len(hi)), "hi_20d": hi_m, "lo_20d": lo_m, "spread_20d": sp,
        })

    # 4. 大盘多空体制拆解
    regime_rows = []
    for r_lbl, b_val in [("大盘多头期(上证>=MA60)", 1), ("大盘空头期(上证<MA60)", 0)]:
        sub = hist[hist["bm_bull"] == b_val]
        if len(sub) < 50:
            continue
        r_ic20, r_w20 = _calc_ic(sub, "total_score", "fwd_20d")
        hi = sub[sub["total_score"] >= 75]["fwd_20d"].dropna()
        lo = sub[sub["total_score"] < 50]["fwd_20d"].dropna()
        hi_m = round(float(hi.mean()) * 100.0, 2) if len(hi) else np.nan
        lo_m = round(float(lo.mean()) * 100.0, 2) if len(lo) else np.nan
        sp = round(hi_m - lo_m, 2) if (pd.notna(hi_m) and pd.notna(lo_m)) else np.nan
        regime_rows.append({
            "regime": r_lbl, "count": int(len(sub)), "ic20": r_ic20, "ic_win": r_w20,
            "hi_20d": hi_m, "lo_20d": lo_m, "spread_20d": sp,
        })

    # 5. 全维度 + 新增子因子独立 IC
    diag_factors = [
        ("total_score", "V1.1总分(100)"),
        ("dim1_clean", "维1-反量化洁净(24)"),
        ("dim2_chip", "维2-筹码锁仓贴合(20)"),
        ("dim3_vcp", "维3-VCP与安全垫(18)"),
        ("dim4_stage", "维4-生命周期阶段(16)"),
        ("dim5_rhythm", "维5-反透支节奏(14)"),
        ("dim6_risk", "维6-硬风控熔断(8)"),
        ("quant_spikes", "子项-量化上影次(负好)"),
        ("shadow_bal", "子项-多空影线净承接(正好)"),
        ("vcp_ratio", "子项-VCP振幅收口比(负好)"),
        ("vol_std_20", "子项-20日波动率(负好)"),
        ("turn_anom", "子项-换手放大倍数(负好)"),
        ("cost_dev_pct", "子项-偏离主力成本%(负好)"),
    ]
    factor_rows = []
    for col, lbl in diag_factors:
        if col in hist.columns:
            c20, w20 = _calc_ic(hist, col, "fwd_20d")
            c40, w40 = _calc_ic(hist, col, "fwd_40d")
            factor_rows.append({"label": lbl, "ic20": c20, "win20": w20, "ic40": c40, "win40": w40})

    # 6. 分年度牛熊检验
    hist["year"] = hist["date"].str.slice(0, 4)
    yearly_rows = []
    for yr, grp in hist.groupby("year"):
        y_ic, y_w = _calc_ic(grp, "total_score", "fwd_20d")
        hi = grp[grp["total_score"] >= 75]["fwd_20d"].dropna()
        lo = grp[grp["total_score"] < 50]["fwd_20d"].dropna()
        hi_m = round(float(hi.mean()) * 100.0, 2) if len(hi) else np.nan
        lo_m = round(float(lo.mean()) * 100.0, 2) if len(lo) else np.nan
        sp = round(hi_m - lo_m, 2) if (pd.notna(hi_m) and pd.notna(lo_m)) else np.nan
        yearly_rows.append({
            "year": yr, "samples": int(len(grp)), "ic20": y_ic, "ic20_win": y_w,
            "hi_20d": hi_m, "lo_20d": lo_m, "spread_20d": sp,
        })

    top_sub = hist[hist["total_score"] >= 75]["fwd_20d"].dropna()
    bot_sub = hist[hist["total_score"] < 50]["fwd_20d"].dropna()
    spread_20d = round((float(top_sub.mean()) - float(bot_sub.mean())) * 100.0, 2) if (len(top_sub) and len(bot_sub)) else 0.0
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
        "spread_20d": spread_20d,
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
        "=== 天平V1.1_AI直读复盘数据包 ===",
        f"[META] 模式={scan_mode} | 数据={fetch_note} | 总耗时={elapsed_sec:.0f}秒 | 最新日={latest_date} | 生成={now_str}",
    ]
    if audit.get("has_backtest"):
        lines.append(
            f"[CORE] 区间={audit['date_min']}~{audit['date_max']} | 截面={audit['n_dates']}期 | "
            f"主板={audit['n_stocks']}只(沪{audit['sh_stocks']}/深{audit['sz_stocks']}) | 样本={audit['n_samples']} | "
            f"20日IC={audit['ic_20d']:+.4f}(胜率{audit['ic20_pos_rate']}%) | "
            f"40日IC={audit['ic_40d']:+.4f}(胜率{audit['ic40_pos_rate']}%) | 高低档20日差={audit['spread_20d']:+.2f}%"
        )
        lines.append("\n[TIERS 五档单调性] 档位 | 样本 | 10日均 | 20日均(中位) | 20日胜率 | 40日均 | 60日均 | 20日回撤")
        for r in audit["tiers"]:
            lines.append(
                f"- {r['tier']} | n={r['count']} | 10d={r['avg_10d']:+.2f}% | "
                f"20d={r['avg_20d']:+.2f}%(med={r['med_20d']:+.2f}%) | win20={r['win_20d']:.1f}% | "
                f"40d={r['avg_40d']:+.2f}% | 60d={r['avg_60d']:+.2f}% | mdd20={r['mdd_20d']:.2f}%"
            )
        lines.append("\n[POS_ZONES 高中低三水位独立验真] 水位区 | 样本 | 20日IC | 高分(>=75)20日 | 低分(<55)20日 | 高低差")
        for r in audit["pos_zones"]:
            hi_s = f"{r['hi_20d']:+.2f}%(n={r['hi_cnt']})" if pd.notna(r["hi_20d"]) else "-"
            lo_s = f"{r['lo_20d']:+.2f}%" if pd.notna(r["lo_20d"]) else "-"
            sp_s = f"{r['spread_20d']:+.2f}%" if pd.notna(r["spread_20d"]) else "-"
            lines.append(f"- {r['zone']} | n={r['count']} | IC20={r['ic20']:+.4f}({r['win20']:.0f}%) | 高={hi_s} | 低={lo_s} | 差={sp_s}")

        lines.append("\n[REGIME 大盘牛熊体制拆解] 体制 | 样本 | 20日IC | 高分20日 | 低分20日 | 高低差")
        for r in audit["regimes"]:
            hi_s = f"{r['hi_20d']:+.2f}%" if pd.notna(r["hi_20d"]) else "-"
            lo_s = f"{r['lo_20d']:+.2f}%" if pd.notna(r["lo_20d"]) else "-"
            sp_s = f"{r['spread_20d']:+.2f}%" if pd.notna(r["spread_20d"]) else "-"
            lines.append(f"- {r['regime']} | n={r['count']} | IC20={r['ic20']:+.4f}({r['ic_win']:.0f}%) | 高={hi_s} | 低={lo_s} | 差={sp_s}")

        lines.append("\n[STAGES 生命周期6阶段] 阶段 | 样本 | 均分 | 20日均 | 20日胜率 | 40日均 | 20日回撤")
        for r in audit["stages"]:
            lines.append(
                f"- {r['stage']} | n={r['count']} | score={r['avg_score']:.1f} | "
                f"20d={r['avg_20d']:+.2f}% | win20={r['win_20d']:.1f}% | 40d={r['avg_40d']:+.2f}% | mdd20={r['mdd_20d']:.2f}%"
            )
        lines.append("\n[FACTORS 各维度与新因子独立IC] 因子 | 20日IC(正胜率) | 40日IC(正胜率)")
        for r in audit["factors"]:
            lines.append(f"- {r['label']} | IC20={r['ic20']:+.4f}({r['win20']:.0f}%) | IC40={r['ic40']:+.4f}({r['win40']:.0f}%)")

        lines.append("\n[YEARLY 分年度检验] 年份 | 样本 | 20日IC | 高分20日 | 低分20日 | 高低差")
        for r in audit["yearly"]:
            hi_s = f"{r['hi_20d']:+.2f}%" if pd.notna(r["hi_20d"]) else "-"
            lo_s = f"{r['lo_20d']:+.2f}%" if pd.notna(r["lo_20d"]) else "-"
            sp_s = f"{r['spread_20d']:+.2f}%" if pd.notna(r["spread_20d"]) else "-"
            lines.append(f"- {r['year']} | n={r['samples']} | IC20={r['ic20']:+.4f}({r['ic20_win']:.0f}%) | 高={hi_s} | 低={lo_s} | 差={sp_s}")

    def _fmt_stock(r: pd.Series) -> str:
        c = r["code"]
        nm = name_map.get(c, c)
        px = (quotes_map.get(c) or {}).get("raw_price", np.nan)
        px_s = f"{px:.2f}" if pd.notna(px) else "-"
        _, devils = build_bull_devil_notes(r)
        pe_s = f"{r['pe_now']:.1f}" if pd.notna(r["pe_now"]) else "-"
        pb_s = f"{r['pb_now']:.2f}" if pd.notna(r["pb_now"]) else "-"
        return (
            f"- {c} {nm} 现价={px_s} PE={pe_s} PB={pb_s} | 总分={r['total_score']:.1f}({r['grade']}) | "
            f"阶段={r['stage']} | 体温={r['temp_tag']} | 六维=[洁{r['dim1_clean']:.1f}/筹{r['dim2_chip']:.1f}/"
            f"收{r['dim3_vcp']:.1f}/阶{r['dim4_stage']:.1f}/节{r['dim5_rhythm']:.1f}/风{r['dim6_risk']:.1f}] | "
            f"水位={r['pos_250']:.0f}% 偏成本={r['cost_dev_pct']:+.1f}% VCP={r['vcp_ratio']:.2f} "
            f"上影={int(r['quant_spikes'])}次 换手={r['turn_20']:.2f}% 均额={r['amt_yi']:.2f}亿 | 挑刺:{devils[0]}"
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


def render_html_report(
    audit: Dict,
    latest_df: pd.DataFrame,
    name_map: Dict[str, str],
    quotes_map: Dict[str, Dict],
    ai_text: str,
    scan_mode: str,
    fetch_note: str,
    elapsed_sec: float,
    focus_code: Optional[str],
    output_path: str,
) -> None:
    if os.path.dirname(output_path):
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    latest_date = str(latest_df["date"].max()) if not latest_df.empty else "-"

    def fmt_pct(v) -> str:
        if pd.isna(v):
            return "-"
        return f'<span class="{"pos" if v > 0 else ("neg" if v < 0 else "")}">{v:+.2f}%</span>'

    def fmt_ic(v) -> str:
        return f'<span class="{"pos" if v >= 0.015 else ("neg" if v <= -0.015 else "")}">{v:+.4f}</span>'

    def badge(g: str) -> str:
        cls = "b-s" if g.startswith("S") else ("b-a" if g.startswith("A") else ("b-b" if g.startswith("B") else "b-d"))
        return f'<span class="badge {cls}">{html.escape(g)}</span>'

    def card_html(r: pd.Series) -> str:
        c = r["code"]
        nm = name_map.get(c, c)
        px = (quotes_map.get(c) or {}).get("raw_price", np.nan)
        px_s = f"¥{px:.2f}" if pd.notna(px) else "-"
        bulls, devils = build_bull_devil_notes(r)
        dims = [
            ("反量化洁净", r["dim1_clean"], 24),
            ("筹码贴合", r["dim2_chip"], 20),
            ("VCP安全垫", r["dim3_vcp"], 18),
            ("生命周期", r["dim4_stage"], 16),
            ("反透支节奏", r["dim5_rhythm"], 14),
            ("硬风控", r["dim6_risk"], 8),
        ]
        bars = "".join(
            f'<div class="dim-row"><span class="dim-lbl">{l}</span>'
            f'<div class="bar-bg"><div class="bar-fg {"bar-hi" if v/m>=0.75 else ("bar-mid" if v/m>=0.45 else "bar-lo")}" style="width:{min(max(v/m*100,0),100):.0f}%"></div></div>'
            f'<span class="dim-val">{v:.1f}/{m}</span></div>'
            for l, v, m in dims
        )
        return f"""
        <div class="card">
          <div class="sc-head">
            <div>
              <div class="sc-title">{html.escape(nm)} <span class="mono">{c}</span> <span class="px">{px_s}</span></div>
              <div class="sc-tags">
                <span class="tag">{html.escape(r['stage'])}</span>
                <span class="tag">{html.escape(r['temp_tag'])}</span>
                <span class="tag">1年水位 {r['pos_250']:.0f}%</span>
                <span class="tag">VCP {r['vcp_ratio']:.2f}</span>
              </div>
            </div>
            <div class="sc-score-box"><div class="sc-score">{r['total_score']:.1f}</div><div>{badge(r['grade'])}</div></div>
          </div>
          <div class="dim-grid">{bars}</div>
          <div class="metrics-strip">
            <span>偏成本 <b>{r['cost_dev_pct']:+.1f}%</b></span>
            <span>套牢 <b>{r['overhead_pct']:.1f}%</b></span>
            <span>量化上影 <b>{int(r['quant_spikes'])}次</b></span>
            <span>影线净承接 <b>{r['shadow_bal']:+.2f}%</b></span>
            <span>均额 <b>{r['amt_yi']:.2f}亿</b></span>
          </div>
          <div class="notes-grid">
            <div class="note-box bull-box"><div class="note-title">✅ 硬核亮点</div><ul>{"".join(f"<li>{html.escape(x)}</li>" for x in bulls)}</ul></div>
            <div class="note-box devil-box"><div class="note-title">⚠️ 魔鬼挑刺</div><ul>{"".join(f"<li>{html.escape(x)}</li>" for x in devils)}</ul></div>
          </div>
        </div>"""

    focus_html = ""
    if focus_code:
        norm = normalize_stock_code(focus_code)
        sub_f = latest_df[latest_df["code"] == norm]
        if not sub_f.empty:
            focus_html = f'<h2 class="sec-title">🎯 单票深度体检 ({norm})</h2>' + card_html(sub_f.iloc[0])

    audit_html = ""
    if audit.get("has_backtest"):
        tier_trs = "".join(
            f"<tr><td><b>{html.escape(r['tier'])}</b></td><td>{r['count']:,}</td><td>{fmt_pct(r['avg_10d'])}</td>"
            f"<td>{fmt_pct(r['avg_20d'])}</td><td>{r['win_20d']:.1f}%</td><td>{fmt_pct(r['avg_40d'])}</td>"
            f"<td>{fmt_pct(r['avg_60d'])}</td><td class='neg'>{r['mdd_20d']:.2f}%</td></tr>"
            for r in audit["tiers"]
        )
        pos_trs = "".join(
            f"<tr><td><b>{html.escape(r['zone'])}</b></td><td>{r['count']:,}</td><td>{fmt_ic(r['ic20'])}</td>"
            f"<td>{fmt_pct(r['hi_20d'])}</td><td>{fmt_pct(r['lo_20d'])}</td><td>{fmt_pct(r['spread_20d'])}</td></tr>"
            for r in audit["pos_zones"]
        )
        reg_trs = "".join(
            f"<tr><td><b>{html.escape(r['regime'])}</b></td><td>{r['count']:,}</td><td>{fmt_ic(r['ic20'])}</td>"
            f"<td>{fmt_pct(r['hi_20d'])}</td><td>{fmt_pct(r['lo_20d'])}</td><td>{fmt_pct(r['spread_20d'])}</td></tr>"
            for r in audit["regimes"]
        )
        stage_trs = "".join(
            f"<tr><td><b>{html.escape(r['stage'])}</b></td><td>{r['count']:,}</td><td>{r['avg_score']:.1f}</td>"
            f"<td>{fmt_pct(r['avg_20d'])}</td><td>{r['win_20d']:.1f}%</td><td>{fmt_pct(r['avg_40d'])}</td>"
            f"<td class='neg'>{r['mdd_20d']:.2f}%</td></tr>"
            for r in audit["stages"]
        )
        fac_trs = "".join(
            f"<tr><td><b>{html.escape(r['label'])}</b></td><td>{fmt_ic(r['ic20'])}</td><td>{r['win20']:.0f}%</td>"
            f"<td>{fmt_ic(r['ic40'])}</td><td>{r['win40']:.0f}%</td></tr>"
            for r in audit["factors"]
        )
        yr_trs = "".join(
            f"<tr><td><b>{html.escape(r['year'])}</b></td><td>{r['samples']:,}</td><td>{fmt_ic(r['ic20'])}</td>"
            f"<td>{fmt_pct(r['hi_20d'])}</td><td>{fmt_pct(r['lo_20d'])}</td><td>{fmt_pct(r['spread_20d'])}</td></tr>"
            for r in audit["yearly"]
        )
        audit_html = f"""
        <h2 class="sec-title">🔬 V1.1 6年全牛熊盲测验真 (沪{audit['sh_stocks']} / 深{audit['sz_stocks']} 均匀样本)</h2>
        <div class="kpi-grid">
          <div class="kpi"><div class="kpi-l">样本与总耗时</div><div class="kpi-v">{audit['n_stocks']} 只 · {elapsed_sec:.0f}秒</div><div class="kpi-s">{audit['date_min'][:7]}~{audit['date_max'][:7]} · {audit['n_samples']:,} 截面样本</div></div>
          <div class="kpi"><div class="kpi-l">20日 / 40日 Rank IC</div><div class="kpi-v {'pos' if audit['ic_20d']>0 else 'neg'}">{audit['ic_20d']:+.4f} / {audit['ic_40d']:+.4f}</div><div class="kpi-s">20日正IC胜率 {audit['ic20_pos_rate']:.1f}% · 40日胜率 {audit['ic40_pos_rate']:.1f}%</div></div>
          <div class="kpi"><div class="kpi-l">高分(≥75) vs 低分(&lt;50) 20日差</div><div class="kpi-v {'pos' if audit['spread_20d']>0 else 'neg'}">{audit['spread_20d']:+.2f}%</div><div class="kpi-s">已扣 0.25% 双边摩擦与一字涨停</div></div>
        </div>
        <div class="card"><div class="card-h">一、五档评分单调性验真表</div><div class="tbl-wrap"><table><thead><tr><th>档位</th><th>样本</th><th>10日均</th><th>20日均</th><th>20日胜率</th><th>40日均</th><th>60日均</th><th>20日回撤</th></tr></thead><tbody>{tier_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">二、高中低三水位独立验真（验证真正位置中立）</div><div class="tbl-wrap"><table><thead><tr><th>水位区</th><th>样本</th><th>20日IC</th><th>高分(≥75)20日</th><th>低分(&lt;55)20日</th><th>高低差</th></tr></thead><tbody>{pos_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">三、大盘多空体制拆解</div><div class="tbl-wrap"><table><thead><tr><th>大盘状态</th><th>样本</th><th>20日IC</th><th>高分20日</th><th>低分20日</th><th>高低差</th></tr></thead><tbody>{reg_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">四、生命周期 6 阶段客观对比</div><div class="tbl-wrap"><table><thead><tr><th>阶段</th><th>样本</th><th>均分</th><th>20日均</th><th>20日胜率</th><th>40日均</th><th>20日回撤</th></tr></thead><tbody>{stage_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">五、全维度与新子因子独立 IC</div><div class="tbl-wrap"><table><thead><tr><th>因子</th><th>20日IC</th><th>20日胜率</th><th>40日IC</th><th>40日胜率</th></tr></thead><tbody>{fac_trs}</tbody></table></div></div>
        <div class="card"><div class="card-h">六、分年度检验</div><div class="tbl-wrap"><table><thead><tr><th>年份</th><th>样本</th><th>20日IC</th><th>高分20日</th><th>低分20日</th><th>高低差</th></tr></thead><tbody>{yr_trs}</tbody></table></div></div>"""

    top_cards = ""
    if not latest_df.empty:
        for _, r in latest_df[latest_df["is_st"] == 0].sort_values("total_score", ascending=False).head(12).iterrows():
            top_cards += card_html(r)

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1.0" />
<title>天平 V1.1 · 极速全景股票评价与盲测报告</title>
<style>
  :root{{--bg:#0b0f17;--card:#131a26;--border:#232f45;--txt:#e6edf7;--mut:#8fa0bc;--pos:#ff5d6c;--neg:#26c281;--accent:#4ea1ff;}}
  *{{box-sizing:border-box;}}
  body{{margin:0;padding:14px;background:var(--bg);color:var(--txt);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.5;}}
  .wrap{{max-width:980px;margin:0 auto;}}
  .hero{{background:linear-gradient(135deg,#162238,#0f1624);border:1px solid var(--border);border-radius:14px;padding:16px;margin-bottom:14px;}}
  .hero h1{{margin:0 0 6px;font-size:20px;}} .hero p{{margin:0;font-size:13px;color:var(--mut);}}
  .copy-panel{{background:#111d30;border:1px solid #2d4d7a;border-radius:12px;padding:12px;margin-bottom:14px;}}
  .copy-bar{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;}}
  .copy-title{{font-size:14px;font-weight:700;color:#8cc5ff;}}
  .btn-copy{{background:linear-gradient(135deg,#2563eb,#3b82f6);color:#fff;border:none;border-radius:8px;padding:9px 16px;font-size:13px;font-weight:700;cursor:pointer;}}
  .btn-sec{{background:#1b263b;color:#cbd8ee;border:1px solid #334666;border-radius:8px;padding:9px 12px;font-size:12px;cursor:pointer;text-decoration:none;}}
  .copy-status{{font-size:12px;color:#26c281;font-weight:600;}}
  textarea.ai-box{{width:100%;height:170px;background:#090d14;color:#cfe1ff;border:1px solid #25344d;border-radius:8px;padding:10px;font-family:ui-monospace,monospace;font-size:11.5px;}}
  .sec-title{{font-size:16px;margin:20px 0 10px;padding-left:10px;border-left:4px solid var(--accent);}}
  .kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:14px;}}
  .kpi,.card{{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:13px;margin-bottom:12px;}}
  .kpi-l{{font-size:12px;color:var(--mut);}} .kpi-v{{font-size:20px;font-weight:700;margin:4px 0;}} .kpi-s{{font-size:11px;color:var(--mut);}}
  .card-h{{font-size:14px;font-weight:600;margin-bottom:10px;color:#cfe1ff;}}
  .tbl-wrap{{overflow-x:auto;}} table{{width:100%;border-collapse:collapse;font-size:12.5px;white-space:nowrap;}}
  th,td{{padding:8px;border-bottom:1px solid #1e283b;text-align:right;}} th:first-child,td:first-child{{text-align:left;}} th{{color:var(--mut);}}
  .pos{{color:var(--pos);font-weight:600;}} .neg{{color:var(--neg);font-weight:600;}}
  .sc-head{{display:flex;justify-content:space-between;gap:10px;margin-bottom:10px;}}
  .sc-title{{font-size:16px;font-weight:700;}} .mono{{font-family:ui-monospace,monospace;font-size:12px;color:var(--mut);}} .px{{color:#ffd166;font-size:14px;margin-left:6px;}}
  .sc-tags{{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;}} .tag{{font-size:11px;padding:2px 7px;border-radius:999px;background:#1b263b;color:#cbd8ee;border:1px solid #2b3a55;}}
  .sc-score-box{{text-align:right;min-width:74px;}} .sc-score{{font-size:26px;font-weight:800;line-height:1.1;}}
  .badge{{display:inline-block;font-size:11px;padding:2px 8px;border-radius:6px;font-weight:700;margin-top:4px;}}
  .b-s{{background:#4a1625;color:#ff7b89;border:1px solid #ff5d6c;}} .b-a{{background:#16354d;color:#69c0ff;border:1px solid #4ea1ff;}}
  .b-b{{background:#3d2f12;color:#ffd166;border:1px solid #f5a623;}} .b-d{{background:#262c38;color:#9aa7bd;border:1px solid #485469;}}
  .dim-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:6px 16px;margin-bottom:10px;}}
  .dim-row{{display:flex;align-items:center;gap:8px;font-size:12px;}} .dim-lbl{{width:70px;color:var(--mut);}}
  .bar-bg{{flex:1;height:8px;background:#1d2739;border-radius:999px;overflow:hidden;}} .bar-fg{{height:100%;border-radius:999px;}}
  .bar-hi{{background:linear-gradient(90deg,#3b82f6,#ff5d6c);}} .bar-mid{{background:linear-gradient(90deg,#3b82f6,#22c55e);}} .bar-lo{{background:#64748b;}}
  .dim-val{{width:48px;text-align:right;color:#cbd8ee;}}
  .metrics-strip{{display:flex;flex-wrap:wrap;gap:10px;padding:8px 10px;background:#0e141f;border-radius:8px;font-size:12px;color:var(--mut);margin-bottom:10px;}}
  .metrics-strip b{{color:var(--txt);}}
  .notes-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px;}}
  .note-box{{padding:10px;border-radius:8px;font-size:12px;}} .bull-box{{background:#10221d;border:1px solid #1d4d3e;}} .devil-box{{background:#26161b;border:1px solid #592532;}}
  .note-title{{font-weight:700;margin-bottom:5px;}} .note-box ul{{margin:0;padding-left:16px;}}
</style>
</head>
<body><div class="wrap">
  <div class="hero">
    <h1>⚖️ 天平 V1.1 · 极速位置中立全景评价与 6 年盲测报告</h1>
    <p>模式：<b>{html.escape(scan_mode)}</b> ｜ 数据：<b>{html.escape(fetch_note)}</b> ｜ 最新日：<b>{html.escape(latest_date)}</b> ｜ 耗时：{elapsed_sec:.0f}秒 ｜ 生成：{now_str}</p>
  </div>
  <div class="copy-panel">
    <div class="copy-bar">
      <div class="copy-title">🤖 AI 直读复盘数据包（离线打开也可一键复制）</div>
      <div>
        <button class="btn-copy" onclick="copyAi()">📋 一键复制发给 AI</button>
        <a class="btn-sec" href="evaluator_v1_ai_report.txt" download>下载纯文本TXT</a>
      </div>
    </div>
    <div id="st" class="copy-status"></div>
    <textarea id="box" class="ai-box" readonly>{html.escape(ai_text)}</textarea>
  </div>
  {focus_html}{audit_html}
  <h2 class="sec-title">🏆 最新交易日客观高分榜 Top 12（位置中立 · 含魔鬼挑刺）</h2>
  {top_cards}
</div>
<script>
function copyAi(){{
  const b=document.getElementById('box'), s=document.getElementById('st'), t=b.value;
  const ok=()=>s.textContent='✅ 已复制全部复盘文本（'+t.length+'字），直接粘贴发给 AI！';
  const fb=()=>{{b.focus();b.select();b.setSelectionRange(0,t.length);try{{document.execCommand('copy');ok();}}catch(e){{s.textContent='已全选，长按复制即可';}}}};
  if(navigator.clipboard && window.isSecureContext){{navigator.clipboard.writeText(t).then(ok).catch(fb);}}else{{fb();}}
}}
</script></body></html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(page)
    log(f"[Report] 离线可用的手机端 HTML 已生成: {output_path}")


def main():
    parser = argparse.ArgumentParser(description="天平 V1.1 极速HTTP多源评价与盲测引擎")
    parser.add_argument("--mode", choices=["fast_sample", "full_mainboard", "single_stock"], default="fast_sample")
    parser.add_argument("--sample-size", type=int, default=300)
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--http-workers", type=int, default=20)
    parser.add_argument("--max-fetch-sec", type=int, default=180, help="抓取软熔断秒数(默认180秒=3分钟)")
    parser.add_argument("--stock", type=str, default="")
    parser.add_argument("--cache-dir", type=str, default=".cache_evaluator_v11")
    parser.add_argument("--output", type=str, default="docs/evaluator_v1_test.html")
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
    log(f"[Eval] 开始计算 {len(grouped)} 只沪深主板股 (截面={len(eval_dates)}期)...")

    all_records: List[Dict] = []
    cpu_workers = max(1, min(os.cpu_count() or 2, 4, len(grouped)))
    if cpu_workers == 1 or len(grouped) < 30:
        for item in grouped:
            all_records.extend(evaluate_single_stock_v11(item))
    else:
        ctx = mp.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=cpu_workers, mp_context=ctx) as ex:
            for recs in ex.map(evaluate_single_stock_v11, grouped, chunksize=16):
                all_records.extend(recs)

    if not all_records:
        raise RuntimeError("未能产出有效评估记录，请检查数据源状态")
    log(f"[Eval Done] 评估计算完成: {len(all_records):,} 条截面记录，耗时 {time.time() - t_eval:.1f}s")

    panel = assign_grades(pd.DataFrame(all_records))
    audit = run_backtest_audit_v11(panel)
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

    render_html_report(
        audit=audit, latest_df=latest_df, name_map=name_map, quotes_map=quotes_map,
        ai_text=ai_text, scan_mode=args.mode, fetch_note=fetch_note, elapsed_sec=elapsed_sec,
        focus_code=single_code, output_path=args.output,
    )

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        try:
            repo = os.environ.get("GITHUB_REPOSITORY", "")
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write("### 📥 多途径下载与查看入口（无需翻墙）\n\n")
                sf.write("1. **直接复制下方代码块**：点右上角复制图标，直接粘贴发给 AI。\n")
                sf.write("2. **本页最底部 Artifacts 压缩包**：点 `天平V1.1完整报告包` 直接下载到手机离线打开。\n")
                if repo:
                    sf.write(f"3. **Release 单文件直下（免解压）**：[点此进入 latest-evaluator-v1 下载页](https://github.com/{repo}/releases/tag/latest-evaluator-v1)\n")
                    sf.write(f"4. **仓库纯文本直看**：[docs/evaluator_v1_ai_report.txt](https://github.com/{repo}/blob/main/docs/evaluator_v1_ai_report.txt)\n\n")
                sf.write("### 🤖 天平 V1.1 · AI 直读复盘数据包\n\n```text\n")
                sf.write(ai_text)
                sf.write("\n```\n")
        except Exception as exc:
            log(f"[Summary Warn] 写入摘要失败: {exc}")

    log(f"[Done] 全流程完成，总耗时 {elapsed_sec:.1f}s")


if __name__ == "__main__":
    main()