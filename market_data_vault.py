#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList 6年全主板全维度真实量化数据库引擎 (market_data_vault.py · V2.0)

全面本地化资产清单（ZSTD 高压缩 Parquet，6年全主板仅 ~110~150 MB）：
1. 【双轨合一 6年全主板 K 线主表】`kline_2019.parquet` ~ `kline_2026.parquet`
   - 精确分币不复权 OHLC(float64) + 前复权 OHLC(float32) + vol/amount/turn_hist/adj_factor + 严格因果 is_zt/is_dt/is_st_day。
2. 【个股企业档案、行业板块与核心财务基本面库】`stock_fundamentals.parquet`
   - 行业(industry)、地域(region)、概念标签(concepts)、上市日期(list_date)、总市值/流通市值/总股本/流通股本、
     PE_TTM / 动态PE / PB / PS、ROE(%)、毛利率(%)、净利率(%)、资产负债率(%)、营收同比(%)、净利同比(%)、营收/净利(亿)、
     财报亏损标记(is_loss)、低估值标记(is_low_val)、最新财报期(report_date)。
   - 双通道智能保鲜：每日用腾讯快照2秒更新估值/市值/亏损；每周(或全量建库)自动补刷行业/财务指标，且超时绝不覆盖清空已有行业与财务底稿。
3. 【6年预计算 35+ 项核心技术与筹码指标库】`indicators_2021.parquet` ~ `indicators_2026.parquet` + `latest_indicators_snapshot.parquet`
   - 均线与趋势：ma5/ma10/ma20/ma60/ma120/ma250/bbi/pos_250/gain60/amp20/atr14/atr_pct
   - 经典动能指标：macd_dif/macd_dea/macd_hist/kdj_k/kdj_d/kdj_j/rsi6/rsi14/boll_up/boll_mid/boll_dn
   - 量价与相对强弱：vr5/vr20/turn_pct/udv10/er10/rs_peer/alpha_id
   - V47.6 筹码与策略特征：winner/scr/ov05/ov60/sup60/lights/r0_score/eff_res_dist/sig_bits(纯三线历史信号位掩码)
4. 【7大基准指数 + 每日冰点情绪宽度表 + 完整交易日历】
   - `benchmarks_6y.parquet`（上证/深成/创业/沪深300/中证500/中证1000/上证50）
   - `market_breadth_6y.parquet`（每日涨跌家数、涨停/跌停/一字板数、全市场成交额、🔴大盘冰点红锁标记）
   - `trade_calendar_6y.parquet`（完整交易日历与星期几映射）
   - `stock_meta.parquet` & `manifest_meta.json`（全主板档案与四重真实性体检指纹）
5. 【“本地优先 + 当天补差”毫秒级直读器 `LocalMarketVault`】
   - 历史有的直接本地 Parquet 秒读，当天/近几日库里缺失的自动联网补齐短窗口并无缝拼接（含除权缩放），
     同时服务 `core_v98.py`（日常选股/盯盘）、`backtest_6y.py`（20路并发6年回测）与 `quick_lab_6y.py`（GitHub 全自动 6 年量化实验室）。
"""

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

VAULT_SCHEMA_VERSION = "DWL_MARKET_VAULT_V2.2"
START_WARMUP_DATE = "2019-06-01"
INDICATOR_START_DATE = "2021-01-01"

QQ_CHUNKS_6Y = [
    ("2025-01-01", "2026-12-31"),
    ("2023-01-01", "2025-01-25"),
    ("2021-01-01", "2023-01-25"),
    ("2019-06-01", "2021-01-25"),
]

QQ_ENDPOINTS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
)

BENCHMARK_SYMBOLS = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
    ("sh000905", "中证500"),
    ("sh000852", "中证1000"),
    ("sh000016", "上证50"),
]

KLINE_COLUMNS = [
    "code",
    "date",
    "open_raw",
    "high_raw",
    "low_raw",
    "close_raw",
    "open_qfq",
    "high_qfq",
    "low_qfq",
    "close_qfq",
    "vol",
    "amount",
    "turn_hist",
    "adj_factor",
    "is_zt",
    "is_dt",
    "is_st_day",
]

FUNDAMENTAL_COLUMNS = [
    "code",
    "symbol",
    "name",
    "exchange",
    "industry",
    "region",
    "concepts",
    "list_date",
    "total_mv",
    "float_mv",
    "total_shares",
    "float_shares",
    "capital",
    "pe_ttm",
    "pe_dyn",
    "pb",
    "ps_ttm",
    "roe",
    "gross_margin",
    "net_margin",
    "debt_ratio",
    "rev_yoy",
    "profit_yoy",
    "revenue_yi",
    "net_profit_yi",
    "is_loss",
    "is_low_val",
    "is_curr_st",
    "report_date",
    "updated_at",
]

INDICATOR_COLUMNS = [
    "code",
    "date",
    "ma5",
    "ma10",
    "ma20",
    "ma60",
    "ma120",
    "ma250",
    "bbi",
    "pos_250",
    "gain60",
    "amp20",
    "atr14",
    "atr_pct",
    "macd_dif",
    "macd_dea",
    "macd_hist",
    "kdj_k",
    "kdj_d",
    "kdj_j",
    "rsi6",
    "rsi14",
    "boll_up",
    "boll_mid",
    "boll_dn",
    "vr5",
    "vr20",
    "turn_pct",
    "udv10",
    "er10",
    "rs_peer",
    "alpha_id",
    "winner",
    "scr",
    "ov05",
    "ov60",
    "sup60",
    "lights",
    "r0_score",
    "eff_res_dist",
    "sig_bits",
]


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def bj_now_str() -> str:
    return bj_now().strftime("%Y-%m-%d %H:%M:%S CST")


def has_pyarrow() -> bool:
    try:
        import pyarrow  # noqa: F401
        return True
    except ImportError:
        return False


def ensure_parquet_engine():
    if has_pyarrow():
        return
    print("📦 正在补齐 Parquet 引擎 (pyarrow)...", flush=True)
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--prefer-binary", "-q", "pyarrow"]
    )


def code_to_symbol(code: str) -> str:
    c = str(code or "").strip()
    if c.startswith(("sh", "sz", "bj")):
        return c
    if c.startswith(("6", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def is_mainboard_code(code: str) -> bool:
    c = str(code or "").strip()
    return len(c) == 6 and c.startswith(("600", "601", "603", "605", "000", "001", "002", "003"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_float(val, default=np.nan) -> float:
    try:
        if val in (None, "", "-", "--"):
            return float(default)
        f = float(val)
        return float(default) if (np.isnan(f) or np.isinf(f)) else f
    except Exception:
        return float(default)


def atomic_write_parquet(df: pd.DataFrame, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    if has_pyarrow():
        try:
            df.to_parquet(tmp, index=False, engine="pyarrow", compression="zstd", compression_level=9)
        except TypeError:
            df.to_parquet(tmp, index=False, engine="pyarrow", compression="zstd")
    else:
        df.to_pickle(tmp, compression="gzip")
    os.replace(tmp, target)


def read_table_safe(path: Path, columns=None, filters=None) -> pd.DataFrame:
    if has_pyarrow():
        try:
            return pd.read_parquet(path, columns=columns, filters=filters)
        except Exception:
            pass
    df = pd.read_pickle(path, compression="gzip")
    if filters:
        for col, op, val in filters:
            if op == "in" and col in df.columns:
                df = df[df[col].isin(val)]
    if columns is not None:
        df = df[[c for c in columns if c in df.columns]]
    return df.reset_index(drop=True)


def atomic_write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def send_pushplus_alert(title: str, content: str):
    raw_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw_token:
        return
    for tok in [t.strip() for t in raw_token.replace(";", ",").split(",") if t.strip()]:
        try:
            payload = json.dumps(
                {"token": tok, "title": title[:95], "content": content, "template": "markdown"},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://www.pushplus.plus/send",
                data=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                print("[PushPlus]", resp.read().decode("utf-8", errors="replace")[:120], flush=True)
        except Exception as exc:
            print(f"[warn] 微信通知跳过: {exc}", flush=True)


# ==============================================================================
# 网络抓取层（腾讯4段零截断K线 + 东财/腾讯双通道企业行业与基本面档案）
# ==============================================================================
_TLS = threading.local()


def _get_session():
    import requests
    from requests.adapters import HTTPAdapter

    sess = getattr(_TLS, "sess", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=48, pool_maxsize=48, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        sess.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
                "Accept": "*/*",
                "Connection": "keep-alive",
            }
        )
        _TLS.sess = sess
    return sess


def fetch_qq_chunk_raw(symbol: str, start_d: str, end_d: str, qfq: bool, max_attempts: int = 5):
    fq_str = "qfq" if qfq else ""
    param = f"{symbol},day,{start_d},{end_d},640,{fq_str}"
    sess = _get_session()
    for attempt in range(max_attempts):
        url = QQ_ENDPOINTS[attempt % len(QQ_ENDPOINTS)]
        try:
            resp = sess.get(url, params={"param": param, "_r": str(random.randint(100000, 999999))}, timeout=(3.5, 7.5))
            if resp.status_code != 200:
                time.sleep(0.12 * (attempt + 1) + random.uniform(0.01, 0.08))
                continue
            js = resp.json()
            if not isinstance(js, dict) or js.get("code", 0) not in (0, "0", None):
                time.sleep(0.12 * (attempt + 1))
                continue
            d_wrap = js.get("data")
            if not isinstance(d_wrap, dict):
                time.sleep(0.12 * (attempt + 1))
                continue
            d_obj = d_wrap.get(symbol)
            if not isinstance(d_obj, dict):
                return [], True
            rows = d_obj.get("qfqday") if qfq else None
            if not rows:
                rows = d_obj.get("day") or []
            return (rows if isinstance(rows, list) else []), True
        except Exception:
            if attempt < max_attempts - 1:
                time.sleep(0.14 * (2 ** min(attempt, 3)) + random.uniform(0.01, 0.1))
                continue
    return [], False


def merge_qq_chunks_rows(chunks_newest_first, is_qfq: bool):
    merged = {}
    for raw_rows in chunks_newest_first:
        if not raw_rows:
            continue
        parsed = []
        for row in raw_rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            dt = str(row[0]).strip()[:10]
            if len(dt) != 10 or dt[4] != "-":
                continue
            try:
                o = float(row[1])
                c = float(row[2])
                h = float(row[3])
                l = float(row[4])
                v = float(row[5])
            except Exception:
                continue
            if o <= 0 or c <= 0 or h <= 0 or l <= 0:
                continue
            parsed.append([dt, o, c, h, l, max(0.0, v)])
        if not parsed:
            continue

        scale = 1.0
        if is_qfq and merged:
            ov_dates = [r[0] for r in parsed if r[0] in merged]
            if ov_dates:
                anchor = max(ov_dates)
                c_new = merged[anchor][2]
                c_old = next((r[2] for r in parsed if r[0] == anchor), 0.0)
                if c_old > 1e-6 and c_new > 1e-6:
                    ratio = c_new / c_old
                    if 0.05 < ratio < 20.0 and abs(ratio - 1.0) > 1e-4:
                        scale = ratio

        for dt, o, c, h, l, v in parsed:
            if dt in merged:
                continue
            if scale != 1.0:
                merged[dt] = [dt, o * scale, c * scale, h * scale, l * scale, v]
            else:
                merged[dt] = [dt, o, c, h, l, v]

    return [merged[k] for k in sorted(merged.keys())] if merged else []


def fetch_qq_series(symbol: str, chunks: list, qfq: bool, max_attempts: int = 5):
    chunks_rows = []
    any_net_fail = False
    probe_ipo_confirm = False
    for s_dt, e_dt in chunks:
        rows, net_ok = fetch_qq_chunk_raw(symbol, s_dt, e_dt, qfq=qfq, max_attempts=max_attempts)
        if not net_ok:
            any_net_fail = True
        if not rows:
            if probe_ipo_confirm and net_ok:
                break
            if chunks_rows and net_ok:
                probe_ipo_confirm = True
            continue
        probe_ipo_confirm = False
        chunks_rows.append(rows)
        if len(chunks) > 1:
            try:
                first_d = str(rows[0][0])[:10]
                if len(first_d) == 10:
                    if (datetime.strptime(first_d, "%Y-%m-%d") - datetime.strptime(s_dt, "%Y-%m-%d")).days > 60:
                        probe_ipo_confirm = True
            except Exception:
                pass

    if any_net_fail and not chunks_rows:
        return pd.DataFrame(), False
    merged_rows = merge_qq_chunks_rows(chunks_rows, is_qfq=qfq)
    if not merged_rows:
        return pd.DataFrame(), (not any_net_fail)
    data = [
        (r[0], r[1], r[3], r[4], r[2], r[5], ((r[1] + r[3] + r[4] + r[2]) * 0.25) * r[5] * 100.0, np.nan)
        for r in merged_rows
    ]
    df = pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    return df, (not any_net_fail)


def fetch_eastmoney_fundamentals_bulk(timeout_sec: float = 5.0) -> dict[str, dict]:
    """
    批量分页拉取全A股企业行业、地域、上市日、总/流通市值、股本、PE/PB/PS、ROE、毛利率、净利率、负债率、营收/净利增速！
    - 仅需 ~18~35 次分页请求（几秒完成），而非逐股爬3200次！
    - 若海外节点被限流，优雅返回空字典并保留历史已保存的行业与财务底稿，绝不报错阻断主流程。
    """
    sess = _get_session()
    hosts = [
        "https://push2.eastmoney.com",
        "https://82.push2.eastmoney.com",
        "https://48.push2.eastmoney.com",
        "https://29.push2.eastmoney.com",
        "https://64.push2.eastmoney.com",
        "https://18.push2.eastmoney.com",
    ]
    # f12代码 f14名称 f20总市值 f21流通市值 f23PB f9动态PE f115PETTM f100行业 f102地域 f103概念 f26上市日
    # f37ROE f38总股本 f39流通股本 f40营收 f41营收同比 f45净利润 f46净利同比 f49毛利率 f129净利率 f57资产负债率 f130PS
    fields = "f12,f14,f20,f21,f23,f9,f115,f100,f102,f103,f26,f37,f38,f39,f40,f41,f45,f46,f49,f129,f57,f130"
    base_params = {
        "pn": 1,
        "pz": 100,
        "po": 1,
        "np": 1,
        "fltt": 2,
        "invt": 2,
        "fid": "f12",
        "fs": "m:0+t:6,m:0+t:13,m:1+t:2",  # 精准只拉沪深主板(60xxxx/00xxxx)
        "fields": fields,
    }

    active_host = None
    first_data = None
    for h in hosts:
        try:
            r = sess.get(f"{h}/api/qt/clist/get", params=base_params, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=timeout_sec)
            if r.status_code == 200:
                js = r.json()
                diff = ((js.get("data") or {}).get("diff")) or []
                if diff:
                    active_host = h
                    first_data = js.get("data") or {}
                    break
        except Exception:
            continue

    if not active_host or not first_data:
        print("ℹ️ 东财全量分页首跳不可达，直接切换新浪全行业兜底通道...", flush=True)
        return fetch_sina_industry_fallback(timeout_sec=timeout_sec)
        return {}

    out: dict[str, dict] = {}

    def _parse_rows(diff_rows):
        for row in diff_rows or []:
            code = str(row.get("f12") or "").strip()
            if not is_mainboard_code(code):
                continue
            ld_raw = str(row.get("f26") or "").strip()
            list_date = f"{ld_raw[0:4]}-{ld_raw[4:6]}-{ld_raw[6:8]}" if (len(ld_raw) == 8 and ld_raw.isdigit()) else ""
            tot_mv = _safe_float(row.get("f20"), 0.0)
            flt_mv = _safe_float(row.get("f21"), 0.0)
            rev_raw = _safe_float(row.get("f40"), np.nan)
            np_raw = _safe_float(row.get("f45"), np.nan)
            out[code] = {
                "industry": "" if str(row.get("f100") or "") in ("-", "None") else str(row.get("f100") or "").strip(),
                "region": "" if str(row.get("f102") or "") in ("-", "None") else str(row.get("f102") or "").strip(),
                "concepts": "" if str(row.get("f103") or "") in ("-", "None") else str(row.get("f103") or "").strip(),
                "list_date": list_date,
                "total_mv": round(tot_mv / 1e8, 2) if tot_mv > 1e5 else round(tot_mv, 2),
                "float_mv": round(flt_mv / 1e8, 2) if flt_mv > 1e5 else round(flt_mv, 2),
                "total_shares": _safe_float(row.get("f38"), 0.0),
                "float_shares": _safe_float(row.get("f39"), 0.0),
                "pe_ttm": round(_safe_float(row.get("f115"), np.nan), 2) if not np.isnan(_safe_float(row.get("f115"))) else np.nan,
                "pe_dyn": round(_safe_float(row.get("f9"), np.nan), 2) if not np.isnan(_safe_float(row.get("f9"))) else np.nan,
                "pb": round(_safe_float(row.get("f23"), np.nan), 2) if not np.isnan(_safe_float(row.get("f23"))) else np.nan,
                "ps_ttm": round(_safe_float(row.get("f130"), np.nan), 2) if not np.isnan(_safe_float(row.get("f130"))) else np.nan,
                "roe": round(_safe_float(row.get("f37"), np.nan), 2) if not np.isnan(_safe_float(row.get("f37"))) else np.nan,
                "gross_margin": round(_safe_float(row.get("f49"), np.nan), 2) if not np.isnan(_safe_float(row.get("f49"))) else np.nan,
                "net_margin": round(_safe_float(row.get("f129"), np.nan), 2) if not np.isnan(_safe_float(row.get("f129"))) else np.nan,
                "debt_ratio": round(_safe_float(row.get("f57"), np.nan), 2) if not np.isnan(_safe_float(row.get("f57"))) else np.nan,
                "rev_yoy": round(_safe_float(row.get("f41"), np.nan), 2) if not np.isnan(_safe_float(row.get("f41"))) else np.nan,
                "profit_yoy": round(_safe_float(row.get("f46"), np.nan), 2) if not np.isnan(_safe_float(row.get("f46"))) else np.nan,
                "revenue_yi": round(rev_raw / 1e8, 2) if not np.isnan(rev_raw) else np.nan,
                "net_profit_yi": round(np_raw / 1e8, 2) if not np.isnan(np_raw) else np.nan,
            }

    _parse_rows(first_data.get("diff"))
    total_cnt = int(first_data.get("total") or len(out))
    actual_pz = max(1, min(100, len(first_data.get("diff") or []) or 100))
    total_pages = min(80, (total_cnt + actual_pz - 1) // actual_pz + 2)
    print(f"🏢 东财主页返回 total={total_cnt}，每页={actual_pz}，共需拉取 {total_pages} 页...", flush=True)
    def _fetch_em_page(params_dict):
        for _att in range(3):
            _h_use = active_host if _att == 0 else hosts[(hosts.index(active_host) + _att) % len(hosts)]
            try:
                _r = sess.get(f"{_h_use}/api/qt/clist/get", params=params_dict, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=timeout_sec)
                if _r.status_code == 200:
                    _d = ((_r.json().get("data") or {}).get("diff")) or []
                    if _d:
                        return _r
            except Exception:
                pass
            time.sleep(0.08 * (_att + 1))
        return type("_DummyResp", (), {"status_code": 0})()
    for pn in range(2, total_pages + 1):
        try:
            p = dict(base_params)
            p["pn"] = pn
            r = _fetch_em_page(p)
            if r.status_code == 200:
                _parse_rows(((r.json().get("data") or {}).get("diff")) or [])
        except Exception:
            continue
    print(f"🏢 [通道1A] 东财主页分页拉取完成: {len(out)} 只", flush=True)
    # 通道1B：按沪主板/深主板分市场补扫，绕开单池深分页限流
    for market_fs in ("m:1+t:2", "m:0+t:6,m:0+t:13"):
        p1 = dict(base_params)
        p1["fs"] = market_fs
        p1["pn"] = 1
        r1 = _fetch_em_page(p1)
        if r1.status_code != 200:
            continue
        d1 = r1.json().get("data") or {}
        rows1 = d1.get("diff") or []
        _parse_rows(rows1)
        m_tot = int(d1.get("total") or len(rows1))
        m_pz = max(1, min(100, len(rows1) or 100))
        m_pages = min(45, (m_tot + m_pz - 1) // m_pz + 1)
        for _mpn in range(2, m_pages + 1):
            try:
                mp = dict(p1)
                mp["pn"] = _mpn
                mr = _fetch_em_page(mp)
                if mr.status_code == 200:
                    _parse_rows(((mr.json().get("data") or {}).get("diff")) or [])
            except Exception:
                continue
    ind_cnt_1 = sum(1 for v in out.values() if str(v.get("industry") or "").strip())
    print(f"🏢 [通道1] 东财分市场合并完成: {len(out)} 只（含行业 {ind_cnt_1} 只）", flush=True)

    # 通道2：若行业覆盖 < 2900 只，走东财行业板块反查（每板块仅1~2页，彻底绕开深分页风控）
    if ind_cnt_1 < 2900:
        try:
            bk_p = {
                "pn": 1, "pz": 120, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                "fid": "f12", "fs": "m:90+t:2+f:!50", "fields": "f12,f14",
            }
            r_bk = _fetch_em_page(bk_p)
            bk_list = ((r_bk.json().get("data") or {}).get("diff") or []) if r_bk.status_code == 200 else []
            if bk_list:
                print(f"🧩 [通道2] 启动东财 {len(bk_list)} 个行业板块反查补全...", flush=True)
                def _fetch_one_bk(bk_item):
                    bk_code = str(bk_item.get("f12") or "").strip()
                    bk_name = str(bk_item.get("f14") or "").strip()
                    if not bk_code or not bk_name:
                        return []
                    got = []
                    for _bpn in (1, 2, 3):
                        bp = {
                            "pn": _bpn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                            "fid": "f12", "fs": f"b:{bk_code}+f:!50", "fields": fields,
                        }
                        rb = _fetch_em_page(bp)
                        if rb.status_code != 200:
                            break
                        brows = ((rb.json().get("data") or {}).get("diff")) or []
                        if not brows:
                            break
                        for br in brows:
                            if not str(br.get("f100") or "").strip() or str(br.get("f100")) == "-":
                                br["f100"] = bk_name
                            got.append(br)
                        if len(brows) < 95:
                            break
                    return got

                with ThreadPoolExecutor(max_workers=6) as _ex_bk:
                    for _res_rows in _ex_bk.map(_fetch_one_bk, bk_list):
                        _parse_rows(_res_rows)
                ind_cnt_2 = sum(1 for v in out.values() if str(v.get("industry") or "").strip())
                print(f"🧩 [通道2] 东财板块反查完成: 总档案 {len(out)} 只（含行业 {ind_cnt_2} 只）", flush=True)
        except Exception as _bk_err:
            print(f"ℹ️ [通道2] 板块反查跳过: {_bk_err}", flush=True)

    # 通道3：新浪财经全行业分类兜底（海外节点0限流，彻底补齐 3250+ 全主板行业）
    ind_cnt_now = sum(1 for v in out.values() if str(v.get("industry") or "").strip())
    if ind_cnt_now < 3100:
        sina_map = fetch_sina_industry_fallback(timeout_sec=timeout_sec)
        merged_sina = 0
        for scode, srec in sina_map.items():
            sind = str(srec.get("industry") or "").strip()
            if not sind:
                continue
            if scode not in out:
                out[scode] = {"industry": sind}
                merged_sina += 1
            elif not str(out[scode].get("industry") or "").strip():
                out[scode]["industry"] = sind
                merged_sina += 1
        ind_cnt_final = sum(1 for v in out.values() if str(v.get("industry") or "").strip())
        print(f"🌐 [通道3] 新浪行业兜底补齐 +{merged_sina} 只 -> 最终含行业 {ind_cnt_final} 只", flush=True)
    return out


def fetch_sina_industry_fallback(timeout_sec: float = 6.0) -> dict[str, dict]:
    """新浪财经行业分类全量兜底通道（海外 GitHub Actions IP 常年直连无深分页限流）"""
    import re as _re
    sess = _get_session()
    sina_headers = {
        "Referer": "https://finance.sina.com.cn/",
        "Accept": "*/*",
    }
    nodes: list[tuple[str, str]] = []
    try:
        r_idx = sess.get(
            "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php",
            headers=sina_headers,
            timeout=timeout_sec,
        )
        if r_idx.status_code == 200:
            raw_txt = r_idx.content.decode("gbk", errors="replace")
            for m in _re.finditer(r'"(new_[a-zA-Z0-9_]+)"\s*:\s*"([^"]+)"', raw_txt):
                node_key = m.group(1).strip()
                parts = m.group(2).split(",")
                ind_name = parts[1].strip() if len(parts) >= 2 else node_key
                if node_key and ind_name:
                    nodes.append((node_key, ind_name))
    except Exception as exc:
        print(f"ℹ️ [新浪行业] 行业目录获取异常: {exc}", flush=True)
        return {}

    if not nodes:
        return {}

    out: dict[str, dict] = {}
    def _fetch_node(pair):
        node_key, ind_name = pair
        found = []
        for page in range(1, 15):
            url = (
                "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                f"Market_Center.getHQNodeData?page={page}&num=100&sort=symbol&asc=1&node={node_key}"
            )
            arr = None
            for _att in range(2):
                try:
                    rr = sess.get(url, headers=sina_headers, timeout=timeout_sec)
                    if rr.status_code == 200:
                        txt = rr.text.strip()
                        if not txt or txt == "null":
                            arr = []
                            break
                        arr = rr.json()
                        break
                except Exception:
                    time.sleep(0.15)
            if not arr or not isinstance(arr, list):
                break
            for item in arr:
                raw_code = str(item.get("code") or "").strip()
                if not raw_code:
                    sym = str(item.get("symbol") or "").strip()
                    raw_code = sym[2:] if len(sym) == 8 else sym
                if is_mainboard_code(raw_code):
                    found.append((raw_code, ind_name))
            if len(arr) < 95:
                break
        return found

    with ThreadPoolExecutor(max_workers=8) as ex:
        for res_list in ex.map(_fetch_node, nodes):
            for code, ind_name in res_list:
                if code not in out:
                    out[code] = {"industry": ind_name}

    print(f"🌐 [新浪行业兜底] 成功扫描 {len(nodes)} 个行业板块，命中沪深主板 {len(out)} 只", flush=True)
    return out


def build_or_update_fundamentals(
    vault_dir: Path,
    universe: list[dict],
    force_deep_refresh: bool = False,
) -> pd.DataFrame:
    """合并更新全主板企业档案、行业板块与财务基本面（绝不清空已保存的行业/概念/ROE底稿）"""
    fp = vault_dir / "stock_fundamentals.parquet"
    old_map: dict[str, dict] = {}
    if fp.exists():
        try:
            for r in read_table_safe(fp).to_dict(orient="records"):
                old_map[str(r.get("code") or "").strip()] = r
        except Exception:
            old_map = {}

    # 仅在首次建库、强制刷新、已有行业覆盖率<50% 或每周一自动深度补刷一次东财行业+财务
    has_ind_cnt = sum(1 for v in old_map.values() if str(v.get("industry") or "").strip())
    need_deep = force_deep_refresh or (has_ind_cnt < max(100, int(len(universe) * 0.90))) or (bj_now().weekday() == 0)
    em_map = fetch_eastmoney_fundamentals_bulk() if need_deep else {}

    now_s = bj_now_str()
    rows = []
    for q in universe:
        code = str(q["code"]).strip()
        prev = old_map.get(code) or {}
        em = em_map.get(code) or {}

        def _pick_str(k, fallback=""):
            v = str(em.get(k) or "").strip()
            if v and v not in ("-", "None", "nan"):
                return v
            pv = str(prev.get(k) or "").strip()
            if pv and pv not in ("-", "None", "nan"):
                return pv
            return fallback

        def _pick_num(k, qt_val=np.nan):
            ev = _safe_float(em.get(k), np.nan)
            if not np.isnan(ev) and ev != 0.0:
                return ev
            qv = _safe_float(qt_val, np.nan)
            if not np.isnan(qv) and qv != 0.0:
                return qv
            pv = _safe_float(prev.get(k), np.nan)
            return pv

        pe_ttm = _pick_num("pe_ttm", q.get("pe_ttm"))
        pb = _pick_num("pb", q.get("pb"))
        flt_mv = _pick_num("float_mv", q.get("float_mv"))
        tot_mv = _pick_num("total_mv", flt_mv)
        np_yi = _pick_num("net_profit_yi", np.nan)
        is_loss = bool(q.get("is_loss", False)) or (not np.isnan(pe_ttm) and pe_ttm < 0) or (not np.isnan(np_yi) and np_yi < 0)
        is_low_val = bool((not np.isnan(pe_ttm) and 0 < pe_ttm <= 35.0) and (not np.isnan(pb) and 0 < pb <= 3.5))

        rows.append(
            {
                "code": code,
                "symbol": q["symbol"],
                "name": str(q.get("name") or prev.get("name") or code).strip(),
                "exchange": "沪主板" if code.startswith("6") else "深主板",
                "industry": _pick_str("industry", ""),
                "region": _pick_str("region", ""),
                "concepts": _pick_str("concepts", ""),
                "list_date": _pick_str("list_date", ""),
                "total_mv": round(tot_mv, 2) if not np.isnan(tot_mv) else 0.0,
                "float_mv": round(flt_mv, 2) if not np.isnan(flt_mv) else 0.0,
                "total_shares": _pick_num("total_shares", 0.0) if not np.isnan(_pick_num("total_shares", 0.0)) else 0.0,
                "float_shares": _pick_num("float_shares", 0.0) if not np.isnan(_pick_num("float_shares", 0.0)) else 0.0,
                "capital": float(q.get("capital") or prev.get("capital") or 1.0),
                "pe_ttm": round(pe_ttm, 2) if not np.isnan(pe_ttm) else np.nan,
                "pe_dyn": round(_pick_num("pe_dyn", np.nan), 2) if not np.isnan(_pick_num("pe_dyn", np.nan)) else np.nan,
                "pb": round(pb, 2) if not np.isnan(pb) else np.nan,
                "ps_ttm": round(_pick_num("ps_ttm", np.nan), 2) if not np.isnan(_pick_num("ps_ttm", np.nan)) else np.nan,
                "roe": round(_pick_num("roe", np.nan), 2) if not np.isnan(_pick_num("roe", np.nan)) else np.nan,
                "gross_margin": round(_pick_num("gross_margin", np.nan), 2) if not np.isnan(_pick_num("gross_margin", np.nan)) else np.nan,
                "net_margin": round(_pick_num("net_margin", np.nan), 2) if not np.isnan(_pick_num("net_margin", np.nan)) else np.nan,
                "debt_ratio": round(_pick_num("debt_ratio", np.nan), 2) if not np.isnan(_pick_num("debt_ratio", np.nan)) else np.nan,
                "rev_yoy": round(_pick_num("rev_yoy", np.nan), 2) if not np.isnan(_pick_num("rev_yoy", np.nan)) else np.nan,
                "profit_yoy": round(_pick_num("profit_yoy", np.nan), 2) if not np.isnan(_pick_num("profit_yoy", np.nan)) else np.nan,
                "revenue_yi": round(_pick_num("revenue_yi", np.nan), 2) if not np.isnan(_pick_num("revenue_yi", np.nan)) else np.nan,
                "net_profit_yi": round(np_yi, 2) if not np.isnan(np_yi) else np.nan,
                "is_loss": is_loss,
                "is_low_val": is_low_val,
                "is_curr_st": bool(q.get("_is_curr_st", False)),
                "report_date": _pick_str("report_date", ""),
                "updated_at": now_s,
            }
        )

    df_f = pd.DataFrame(rows, columns=FUNDAMENTAL_COLUMNS).sort_values("code").reset_index(drop=True)
    atomic_write_parquet(df_f, fp)
    ind_ok = int((df_f["industry"].astype(str).str.len() > 0).sum())
    print(f"💾 已落盘 stock_fundamentals.parquet: {len(df_f)} 只（含行业档案 {ind_ok} 只）", flush=True)
    return df_f


# ==============================================================================
# 预计算 35+ 项技术、动能与筹码指标引擎（100% 复用 core_v98 唯一真源）
# ==============================================================================
def _calc_rsi_series(close_arr: np.ndarray, period: int) -> np.ndarray:
    s = pd.Series(close_arr, dtype=float)
    delta = s.diff()
    up = delta.clip(lower=0.0)
    dn = (-delta).clip(lower=0.0)
    ma_u = up.ewm(alpha=1.0 / period, adjust=False).mean()
    ma_d = dn.ewm(alpha=1.0 / period, adjust=False).mean()
    rs = ma_u / np.maximum(ma_d, 1e-9)
    return (100.0 - 100.0 / (1.0 + rs)).to_numpy(dtype=np.float32)


def compute_indicators_for_stock(
    v98,
    code: str,
    df_k: pd.DataFrame,
    idx_map: dict,
    peer_maps: dict,
    meta_info: dict,
    start_date: str = INDICATOR_START_DATE,
) -> pd.DataFrame:
    """单只股票全历史(含2019-06预热)计算 35+ 项经典指标 + V47.6 筹码/战力/信号位掩码，返回 start_date 起的紧凑表"""
    if df_k is None or len(df_k) < 30:
        return pd.DataFrame(columns=INDICATOR_COLUMNS)
    df_k = df_k.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    n = len(df_k)
    df_qfq = pd.DataFrame(
        {
            "date": df_k["date"].astype(str),
            "open": df_k["open_qfq"].astype(np.float64),
            "high": df_k["high_qfq"].astype(np.float64),
            "low": df_k["low_qfq"].astype(np.float64),
            "close": df_k["close_qfq"].astype(np.float64),
            "vol": df_k["vol"].astype(np.float64),
            "amount": df_k["amount"].astype(np.float64),
            "turn_hist": df_k["turn_hist"].astype(np.float64),
        }
    )

    mv = float((meta_info or {}).get("float_mv") or 50.0)
    cap = float((meta_info or {}).get("capital") or 1.0)
    has_amt = bool((meta_info or {}).get("has_real_amt", False))
    peer_sym = "sh000300" if mv >= 300.0 else ("sh000905" if mv >= 100.0 else "sh000852")
    peer_map = peer_maps.get(peer_sym) or peer_maps.get("sh000852") or {}

    s = v98.compute_v10_series(
        df=df_qfq,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_sym,
        capital=cap,
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=has_amt,
        chip_lookback=2000,
    )

    C = s["C"]
    H = s["H"]
    L = s["L"]
    # 经典 MACD(12,26,9), KDJ(9,3,3), RSI(6,14), BOLL(20,2)
    e12 = pd.Series(C).ewm(span=12, adjust=False).mean().to_numpy()
    e26 = pd.Series(C).ewm(span=26, adjust=False).mean().to_numpy()
    dif = e12 - e26
    dea = pd.Series(dif).ewm(span=9, adjust=False).mean().to_numpy()
    macd_hist = (dif - dea) * 2.0

    low9 = pd.Series(L).rolling(9, min_periods=1).min().to_numpy()
    high9 = pd.Series(H).rolling(9, min_periods=1).max().to_numpy()
    rsv9 = np.where(high9 > low9 + 1e-6, (C - low9) / np.maximum(high9 - low9, 1e-6) * 100.0, 50.0)
    kdj_k = v98.tdx_sma(rsv9, 3, 1)
    kdj_d = v98.tdx_sma(kdj_k, 3, 1)
    kdj_j = 3.0 * kdj_k - 2.0 * kdj_d

    rsi6 = _calc_rsi_series(C, 6)
    rsi14 = _calc_rsi_series(C, 14)

    boll_mid = s["ma20"]
    std20 = pd.Series(C).rolling(20, min_periods=20).std(ddof=0).to_numpy()
    boll_up = boll_mid + 2.0 * std20
    boll_dn = boll_mid - 2.0 * std20

    # 信号位掩码: 1=P1, 2=P2, 4=P3起势(P4), 8=P1+P2双剑, 16=P2+P4双共振, 32=大盘冰点
    sig_bits = (
        (s["line_p1_zt_mask"].astype(np.int16) * 1)
        + (s["line_p2_gap_mask"].astype(np.int16) * 2)
        + (s["line_p4_quad_mask"].astype(np.int16) * 4)
        + (s["p1p2_dual_mask"].astype(np.int16) * 8)
        + (s["p2p4_dual_mask"].astype(np.int16) * 16)
        + (s["mkt_freeze"].astype(np.int16) * 32)
    )

    out = pd.DataFrame(
        {
            "code": str(code),
            "date": df_k["date"].astype(str),
            "ma5": np.asarray(s["ma5"], dtype=np.float32),
            "ma10": np.asarray(s["ma10"], dtype=np.float32),
            "ma20": np.asarray(s["ma20"], dtype=np.float32),
            "ma60": np.asarray(s["ma60"], dtype=np.float32),
            "ma120": np.asarray(s["m120"], dtype=np.float32),
            "ma250": np.asarray(s["m250"], dtype=np.float32),
            "bbi": np.asarray(s["bbi"], dtype=np.float32),
            "pos_250": np.asarray(s["pos_250"], dtype=np.float32),
            "gain60": np.asarray(s["gain60"], dtype=np.float32),
            "amp20": np.asarray(s["amp20"], dtype=np.float32),
            "atr14": np.asarray(s["atr14"], dtype=np.float32),
            "atr_pct": np.asarray(s["atr_pct"], dtype=np.float32),
            "macd_dif": dif.astype(np.float32),
            "macd_dea": dea.astype(np.float32),
            "macd_hist": macd_hist.astype(np.float32),
            "kdj_k": np.asarray(kdj_k, dtype=np.float32),
            "kdj_d": np.asarray(kdj_d, dtype=np.float32),
            "kdj_j": np.asarray(kdj_j, dtype=np.float32),
            "rsi6": rsi6,
            "rsi14": rsi14,
            "boll_up": np.asarray(boll_up, dtype=np.float32),
            "boll_mid": np.asarray(boll_mid, dtype=np.float32),
            "boll_dn": np.asarray(boll_dn, dtype=np.float32),
            "vr5": np.asarray(s["vr5"], dtype=np.float32),
            "vr20": np.asarray(s["vr20"], dtype=np.float32),
            "turn_pct": np.asarray(s["turn"], dtype=np.float32),
            "udv10": np.asarray(s["udv10_fast"], dtype=np.float32),
            "er10": np.asarray(s["er10"], dtype=np.float32),
            "rs_peer": np.asarray(s["rs_peer"], dtype=np.float32),
            "alpha_id": np.asarray(s["alpha_id"], dtype=np.float32),
            "winner": np.asarray(s["winner"], dtype=np.float32),
            "scr": np.asarray(s["scr"], dtype=np.float32),
            "ov05": np.asarray(s["ov05_fast"], dtype=np.float32),
            "ov60": np.asarray(s["ov60_fast"], dtype=np.float32),
            "sup60": np.asarray(s["sup60_fast"], dtype=np.float32),
            "lights": np.asarray(s["lights"], dtype=np.int8),
            "r0_score": np.asarray(s["r0_score_arr"], dtype=np.float32),
            "eff_res_dist": np.asarray(s["eff_res_dist_arr"], dtype=np.float32),
            "sig_bits": sig_bits,
        }
    )
    if start_date:
        out = out[out["date"] >= start_date].reset_index(drop=True)
    _round3 = ("ma5", "ma10", "ma20", "ma60", "ma120", "ma250", "bbi", "atr14", "macd_dif", "macd_dea", "macd_hist", "boll_up", "boll_mid", "boll_dn")
    _round2 = ("pos_250", "gain60", "amp20", "atr_pct", "kdj_k", "kdj_d", "kdj_j", "rsi6", "rsi14", "vr5", "vr20", "turn_pct", "udv10", "er10", "rs_peer", "alpha_id", "winner", "scr", "ov05", "ov60", "sup60", "r0_score", "eff_res_dist")
    for _c in _round3:
        out[_c] = np.round(out[_c].to_numpy(dtype=np.float32), 3).astype(np.float32)
    for _c in _round2:
        out[_c] = np.round(out[_c].to_numpy(dtype=np.float32), 2).astype(np.float32)
    return out[INDICATOR_COLUMNS]


def _build_idx_map_from_bench(bench_df: pd.DataFrame) -> tuple[dict, dict]:
    """纯本地从 benchmarks_6y.parquet 构造 core_v98 所需 idx_map 与 peer_maps（零网络！）"""
    peer_maps = {}
    if bench_df is None or bench_df.empty:
        return {}, {}
    for sym, g in bench_df.groupby("symbol"):
        gs = g.sort_values("date")
        peer_maps[str(sym)] = dict(zip(gs["date"].astype(str), gs["close"].astype(float)))

    sh = bench_df[bench_df["symbol"] == "sh000001"].sort_values("date").reset_index(drop=True)
    if sh.empty:
        return {}, peer_maps
    c = sh["close"].to_numpy(dtype=float)
    a = sh["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = sh["vol"].to_numpy(dtype=float)
    ma_c20 = pd.Series(c).rolling(20, min_periods=20).mean().to_numpy()
    ma_a20 = pd.Series(a).rolling(20, min_periods=20).mean().to_numpy()
    ma_a5 = pd.Series(a).rolling(5, min_periods=5).mean().to_numpy()
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    diverge = valid & ((bull & (~has_vol)) | ((~bull) & has_vol))
    prev_c = np.empty_like(c)
    prev_c[0] = c[0]
    prev_c[1:] = c[:-1]
    pct = np.where(valid & (prev_c > 0), (c - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
    idx_map = {}
    for i, d in enumerate(sh["date"].astype(str)):
        idx_map[d] = (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
    return idx_map, peer_maps


def rebuild_indicators_vault(
    vault_dir: Path,
    bench_df: pd.DataFrame,
    meta_by_code: dict,
    only_recent_year: str | None = None,
) -> int:
    """全量或增量预计算 35+ 项核心指标与筹码特征库并按年落盘"""
    import core_v98 as v98

    t0 = time.time()
    idx_map, peer_maps = _build_idx_map_from_bench(bench_df)
    year_files = sorted(vault_dir.glob("kline_*.parquet"))
    if not year_files:
        return 0

    # 增量模式仅加载近2年K线计算当年最新指标；全量模式加载全部年份算2021~最新全指标
    if only_recent_year:
        use_files = year_files[-2:] if len(year_files) >= 2 else year_files
        start_cut = f"{only_recent_year}-01-01"
    else:
        use_files = year_files
        start_cut = INDICATOR_START_DATE

    all_k = pd.concat([read_table_safe(fp) for fp in use_files], ignore_index=True)
    if all_k.empty:
        return 0
    all_k = all_k.sort_values(["code", "date"]).reset_index(drop=True)

    ind_buckets: dict[str, list[pd.DataFrame]] = {}
    latest_rows: list[pd.DataFrame] = []
    tot_codes = int(all_k["code"].nunique())
    done = 0

    for code, g in all_k.groupby("code", sort=False):
        done += 1
        try:
            idf = compute_indicators_for_stock(
                v98=v98,
                code=str(code),
                df_k=g,
                idx_map=idx_map,
                peer_maps=peer_maps,
                meta_info=meta_by_code.get(str(code)) or {},
                start_date=start_cut,
            )
            if idf.empty:
                continue
            latest_rows.append(idf.iloc[[-1]])
            _hy_key = idf["date"].str.slice(0, 4) + np.where(idf["date"].str.slice(5, 7) <= "06", "_H1", "_H2")
            for yr, yg in idf.groupby(_hy_key):
                ind_buckets.setdefault(str(yr), []).append(yg.copy())
        except Exception:
            continue
        if done % 600 == 0 or done == tot_codes:
            print(f"  🧮 指标预计算进度: {done}/{tot_codes} 只 ({time.time()-t0:.1f}s)", flush=True)

    for _old_ind in sorted(vault_dir.glob("indicators_*.parquet")):
        _stem_tag = _old_ind.stem.replace("indicators_", "")
        if len(_stem_tag) == 4 and _stem_tag.isdigit():
            try:
                _old_ind.unlink()
                print(f"🧹 已清理旧版整年大指标分片: {_old_ind.name}", flush=True)
            except Exception:
                pass
    total_ind_rows = 0
    for yr in sorted(ind_buckets.keys()):
        df_y = pd.concat(ind_buckets[yr], ignore_index=True)
        df_y = df_y.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)
        atomic_write_parquet(df_y, vault_dir / f"indicators_{yr}.parquet")
        total_ind_rows += len(df_y)
        print(f"💾 已落盘 indicators_{yr}.parquet: {df_y['code'].nunique()} 只 / {len(df_y):,} 行", flush=True)

    if latest_rows:
        snap = pd.concat(latest_rows, ignore_index=True).sort_values("code").reset_index(drop=True)
        atomic_write_parquet(snap, vault_dir / "latest_indicators_snapshot.parquet")
        print(f"⚡ 已落盘 latest_indicators_snapshot.parquet: {len(snap)} 只最新全指标快照", flush=True)
    return total_ind_rows


def compute_stock_flags(df: pd.DataFrame, is_curr_st: bool = False) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    h = df["high_raw"].to_numpy(dtype=np.float64)
    l = df["low_raw"].to_numpy(dtype=np.float64)
    c = df["close_raw"].to_numpy(dtype=np.float64)
    n = len(c)
    prev_c = np.zeros(n, dtype=np.float64)
    if n > 1:
        prev_c[1:] = c[:-1]

    zt_px = np.floor(prev_c * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
    dt_px = np.floor(prev_c * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
    zt5_px = np.floor(prev_c * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
    dt5_px = np.floor(prev_c * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0

    is_zt = (prev_c > 0) & (c >= zt_px - 1e-4) & (np.abs(c - h) < 1e-4)
    is_dt = (prev_c > 0) & (c <= dt_px + 1e-4) & (np.abs(c - l) < 1e-4)

    high_pct = np.where(prev_c > 0, (h - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
    low_pct = np.where(prev_c > 0, (l - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
    max_abs = np.maximum(np.abs(high_pct), np.abs(low_pct))

    hit_5lim = (
        (prev_c >= 1.2)
        & (~is_zt)
        & (~is_dt)
        & (
            ((np.abs(c - zt5_px) < 1e-4) & (np.abs(c - h) < 1e-4))
            | ((np.abs(c - dt5_px) < 1e-4) & (np.abs(c - l) < 1e-4))
        )
    )
    is_st_day = np.zeros(n, dtype=bool)
    for k in range(n):
        w0 = max(0, k - 24)
        if np.max(max_abs[w0 : k + 1]) <= 5.55 and int(np.sum(hit_5lim[w0 : k + 1])) >= 2:
            is_st_day[k] = True
        elif k > 0 and is_st_day[k - 1] and max_abs[k] <= 5.55:
            is_st_day[k] = True

    if is_curr_st and n > 0:
        last_10_k = -1
        for k in range(n - 1, -1, -1):
            if max_abs[k] > 5.55:
                last_10_k = k
                break
        is_st_day[last_10_k + 1 :] = True

    df["is_zt"] = is_zt
    df["is_dt"] = is_dt
    df["is_st_day"] = is_st_day
    return df


def merge_dual_to_vault_df(code: str, df_qfq: pd.DataFrame, df_raw: pd.DataFrame, is_curr_st: bool = False) -> pd.DataFrame:
    if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
        return pd.DataFrame(columns=KLINE_COLUMNS)
    q_sub = df_qfq.drop_duplicates(subset=["date"], keep="last").set_index("date")
    r_sub = df_raw.drop_duplicates(subset=["date"], keep="last").set_index("date")
    common_dates = sorted(q_sub.index.intersection(r_sub.index))
    if not common_dates:
        return pd.DataFrame(columns=KLINE_COLUMNS)

    q_al = q_sub.loc[common_dates]
    r_al = r_sub.loc[common_dates]
    c_raw = r_al["close"].to_numpy(dtype=np.float64)
    c_qfq = q_al["close"].to_numpy(dtype=np.float64)
    adj_f = np.where(c_raw > 1e-6, c_qfq / np.maximum(c_raw, 1e-6), 1.0)

    out = pd.DataFrame(
        {
            "code": str(code),
            "date": common_dates,
            "open_raw": r_al["open"].to_numpy(dtype=np.float64),
            "high_raw": r_al["high"].to_numpy(dtype=np.float64),
            "low_raw": r_al["low"].to_numpy(dtype=np.float64),
            "close_raw": c_raw,
            "open_qfq": q_al["open"].to_numpy(dtype=np.float64),
            "high_qfq": q_al["high"].to_numpy(dtype=np.float64),
            "low_qfq": q_al["low"].to_numpy(dtype=np.float64),
            "close_qfq": c_qfq.astype(np.float64),
            "vol": r_al["vol"].to_numpy(dtype=np.float64),
            "amount": r_al["amount"].to_numpy(dtype=np.float64),
            "turn_hist": r_al["turn_hist"].to_numpy(dtype=np.float32) if "turn_hist" in r_al.columns else np.full(len(common_dates), np.nan, dtype=np.float32),
            "adj_factor": adj_f.astype(np.float64),
        }
    )
    out = compute_stock_flags(out, is_curr_st=is_curr_st)
    return out[KLINE_COLUMNS]


def fetch_stock_dual_from_net(v98, symbol: str, chunks: list, max_attempts: int = 5, prefer_em: bool = True):
    df_qfq, df_raw = pd.DataFrame(), pd.DataFrame()
    has_real_amt = False
    ok_q, ok_r = True, True
    days_limit = 1950 if len(chunks) > 1 else 25

    if prefer_em and (v98 is not None) and (not v98.is_em_disabled()):
        secid = v98.symbol_to_secid(symbol)
        df_qfq = v98.fetch_em_kline(secid, limit=days_limit, fqt=1)
        if df_qfq is not None and not df_qfq.empty:
            df_raw = v98.fetch_em_kline(secid, limit=days_limit, fqt=0)
            has_real_amt = df_raw is not None and not df_raw.empty

    if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
        df_qfq, ok_q = fetch_qq_series(symbol, chunks=chunks, qfq=True, max_attempts=max_attempts)
        df_raw, ok_r = fetch_qq_series(symbol, chunks=chunks, qfq=False, max_attempts=max_attempts)
        has_real_amt = False

    if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
        return None, None, False, ("EMPTY_OK" if (ok_q and ok_r) else "NET_ERR")
    return df_qfq, df_raw, has_real_amt, "OK"


def build_benchmarks_df(max_attempts: int = 5) -> pd.DataFrame:
    frames = []
    for sym, name in BENCHMARK_SYMBOLS:
        df_idx, _ = fetch_qq_series(sym, chunks=QQ_CHUNKS_6Y, qfq=False, max_attempts=max_attempts)
        if df_idx is None or df_idx.empty:
            continue
        df_idx = df_idx.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
        c = df_idx["close"].to_numpy(dtype=np.float64)
        prev_c = np.empty_like(c)
        prev_c[0] = c[0]
        prev_c[1:] = c[:-1]
        pct = np.where(prev_c > 1e-6, (c / prev_c - 1.0) * 100.0, 0.0)
        frames.append(
            pd.DataFrame(
                {
                    "symbol": sym,
                    "name": name,
                    "date": df_idx["date"].astype(str),
                    "open": df_idx["open"].astype(np.float64),
                    "high": df_idx["high"].astype(np.float64),
                    "low": df_idx["low"].astype(np.float64),
                    "close": df_idx["close"].astype(np.float64),
                    "vol": df_idx["vol"].astype(np.float64),
                    "amount": df_idx["amount"].astype(np.float64),
                    "pct": np.round(pct, 3),
                }
            )
        )
    if not frames:
        return pd.DataFrame(columns=["symbol", "name", "date", "open", "high", "low", "close", "vol", "amount", "pct"])
    return pd.concat(frames, ignore_index=True)


def save_trade_calendar(vault_dir: Path, bench_df: pd.DataFrame):
    if bench_df is None or bench_df.empty:
        return
    sh = bench_df[bench_df["symbol"] == "sh000001"].sort_values("date").reset_index(drop=True)
    if sh.empty:
        return
    cal_rows = []
    dates = sh["date"].astype(str).tolist()
    for idx, d in enumerate(dates):
        try:
            wd = datetime.strptime(d[:10], "%Y-%m-%d").isoweekday()
        except Exception:
            wd = 1
        cal_rows.append(
            {
                "date": d,
                "year": d[:4],
                "month": d[:7],
                "weekday": wd,
                "prev_trade_date": dates[idx - 1] if idx > 0 else "",
                "next_trade_date": dates[idx + 1] if idx + 1 < len(dates) else "",
                "trade_idx": idx,
            }
        )
    atomic_write_parquet(pd.DataFrame(cal_rows), vault_dir / "trade_calendar_6y.parquet")


def compute_market_breadth_from_vault(vault_dir: Path, bench_df: pd.DataFrame) -> pd.DataFrame:
    year_files = sorted(vault_dir.glob("kline_*.parquet"))
    if not year_files:
        return pd.DataFrame()

    cols = ["code", "date", "close_raw", "open_raw", "high_raw", "low_raw", "amount", "is_zt", "is_dt", "is_st_day"]
    all_df = pd.concat([read_table_safe(fp, columns=cols) for fp in year_files], ignore_index=True)
    if all_df.empty:
        return pd.DataFrame()

    all_df = all_df.sort_values(["code", "date"]).reset_index(drop=True)
    all_df["prev_close"] = all_df.groupby("code")["close_raw"].shift(1)
    valid = all_df[all_df["prev_close"].notna() & (all_df["prev_close"] > 0)].copy()
    valid["pct"] = (valid["close_raw"] - valid["prev_close"]) / valid["prev_close"] * 100.0
    valid["is_up"] = valid["pct"] > 0.0
    valid["is_down"] = valid["pct"] < 0.0
    valid["is_flat"] = valid["pct"] == 0.0
    valid["is_oneword"] = (valid["high_raw"] - valid["low_raw"]).abs() <= np.maximum(0.01, valid["close_raw"] * 0.001)
    valid["zt_non_st"] = valid["is_zt"] & (~valid["is_st_day"])
    valid["dt_non_st"] = valid["is_dt"] & (~valid["is_st_day"])
    valid["zt_ow"] = valid["zt_non_st"] & valid["is_oneword"]
    valid["dt_ow"] = valid["dt_non_st"] & valid["is_oneword"]

    grp = valid.groupby("date", as_index=False).agg(
        total_cnt=("code", "count"),
        up_cnt=("is_up", "sum"),
        down_cnt=("is_down", "sum"),
        flat_cnt=("is_flat", "sum"),
        zt_cnt=("zt_non_st", "sum"),
        dt_cnt=("dt_non_st", "sum"),
        zt_oneword_cnt=("zt_ow", "sum"),
        dt_oneword_cnt=("dt_ow", "sum"),
        total_amount_yi=("amount", lambda s: float(np.nansum(s)) / 1e8),
    )
    grp["up_ratio"] = np.round(grp["up_cnt"] / np.maximum(grp["total_cnt"], 1) * 100.0, 2)
    grp["total_amount_yi"] = np.round(grp["total_amount_yi"], 2)
    grp["is_ice_point"] = (grp["dt_cnt"] >= 25) | (grp["up_ratio"] <= 30.0)

    if bench_df is not None and not bench_df.empty:
        sh = bench_df[bench_df["symbol"] == "sh000001"][["date", "close", "pct"]].rename(
            columns={"close": "sh_close", "pct": "sh_pct"}
        )
        zz = bench_df[bench_df["symbol"] == "sh000852"][["date", "close", "pct"]].rename(
            columns={"close": "zz1000_close", "pct": "zz1000_pct"}
        )
        grp = grp.merge(sh, on="date", how="left").merge(zz, on="date", how="left")

    return grp.sort_values("date").reset_index(drop=True)


def apply_ex_dividend_scales_to_history(vault_dir: Path, scale_map: dict, exclude_year: str) -> list:
    if not scale_map:
        return []
    touched_files = []
    for fp in sorted(vault_dir.glob("kline_*.parquet")):
        yr = fp.stem.replace("kline_", "")
        if yr == exclude_year:
            continue
        df_y = read_table_safe(fp)
        mask = df_y["code"].isin(scale_map.keys())
        if not mask.any():
            continue
        factors = df_y.loc[mask, "code"].map(scale_map).to_numpy(dtype=np.float64)
        for col in ("open_qfq", "high_qfq", "low_qfq", "close_qfq", "adj_factor"):
            _v = df_y[col].to_numpy(dtype=np.float64, copy=True); _v[mask.to_numpy(dtype=bool)] *= factors; df_y[col] = _v
        atomic_write_parquet(df_y, fp)
        touched_files.append(fp.name)
    return touched_files


def verify_vault_integrity(vault_dir: Path, write_report: bool = True) -> tuple[bool, dict, str]:
    now_str = bj_now_str()
    errors = []
    warnings = []
    year_files = sorted(vault_dir.glob("kline_*.parquet"))
    if not year_files:
        errors.append("缺少按年行情分片 kline_*.parquet")

    bench_path = vault_dir / "benchmarks_6y.parquet"
    meta_path = vault_dir / "stock_meta.parquet"
    breadth_path = vault_dir / "market_breadth_6y.parquet"
    fund_path = vault_dir / "stock_fundamentals.parquet"
    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))

    if not bench_path.exists():
        errors.append("缺少大盘指数基准表 benchmarks_6y.parquet")
    if not meta_path.exists():
        errors.append("缺少股票基础档案表 stock_meta.parquet")

    total_rows = 0
    all_codes = set()
    all_dates = set()
    file_stats = []
    bad_ohlc_rows = 0
    nan_price_rows = 0
    extreme_jump_cnt = 0
    year_tail_qfq = {}

    for fp in year_files:
        df = read_table_safe(fp)
        rows_n = len(df)
        total_rows += rows_n
        codes_n = int(df["code"].nunique()) if rows_n else 0
        d_min = str(df["date"].min()) if rows_n else ""
        d_max = str(df["date"].max()) if rows_n else ""
        all_codes.update(df["code"].unique().tolist())
        all_dates.update(df["date"].unique().tolist())

        p_cols = ["open_raw", "high_raw", "low_raw", "close_raw", "open_qfq", "high_qfq", "low_qfq", "close_qfq"]
        nan_mask = df[p_cols].isna().any(axis=1) | (df["close_raw"] <= 0) | (df["close_qfq"] <= 0)
        nan_price_rows += int(nan_mask.sum())
        bad_hl = (df["high_raw"] < df["low_raw"] - 1e-4) | (df["high_raw"] < df["close_raw"] - 1e-4) | (df["low_raw"] > df["close_raw"] + 1e-4)
        bad_ohlc_rows += int(bad_hl.sum())

        if rows_n > 0:
            df_s = df.sort_values(["code", "date"])
            firsts = df_s.groupby("code", as_index=False).first()
            lasts = df_s.groupby("code", as_index=False).last()
            if year_tail_qfq:
                for row in firsts.itertuples(index=False):
                    prev_info = year_tail_qfq.get(row.code)
                    if prev_info is not None:
                        _, prev_q, _ = prev_info
                        if prev_q > 0 and row.close_qfq > 0:
                            ratio = float(row.close_qfq) / float(prev_q)
                            if ratio > 1.45 or ratio < 0.55:
                                extreme_jump_cnt += 1
            for row in lasts.itertuples(index=False):
                year_tail_qfq[row.code] = (row.date, float(row.close_qfq), float(row.close_raw))

        sz_mb = round(fp.stat().st_size / (1024 * 1024), 2)
        file_stats.append(
            {
                "file": fp.name,
                "rows": rows_n,
                "stocks": codes_n,
                "date_min": d_min,
                "date_max": d_max,
                "size_mb": sz_mb,
                "sha256": sha256_file(fp)[:16],
            }
        )

    if nan_price_rows > 0:
        errors.append(f"检测到 {nan_price_rows} 行空值或 <=0 异常价格记录")
    if bad_ohlc_rows > 0:
        errors.append(f"检测到 {bad_ohlc_rows} 行高低价倒挂脏数据")
    if extreme_jump_cnt > max(15, int(len(all_codes) * 0.02)):
        warnings.append(f"跨年衔接存在 {extreme_jump_cnt} 处超 45% 跳变（含长停牌复牌或疑似未校准除权）")

    bench_days = 0
    bench_min, bench_max = "", ""
    missing_cal_days = []
    if bench_path.exists():
        bdf = read_table_safe(bench_path)
        sh = bdf[bdf["symbol"] == "sh000001"].sort_values("date")
        bench_days = len(sh)
        if bench_days > 0:
            bench_min = str(sh["date"].iloc[0])
            bench_max = str(sh["date"].iloc[-1])
            sh_dates_21 = [d for d in sh["date"].tolist() if d >= "2021-01-01"]
            missing_cal_days = [d for d in sh_dates_21 if d not in all_dates]
            if len(missing_cal_days) > 3:
                errors.append(f"2021年以来相对上证交易日历缺失 {len(missing_cal_days)} 个交易日: {missing_cal_days[:5]}")

    breadth_days = len(read_table_safe(breadth_path)) if breadth_path.exists() else 0
    fund_cnt, ind_covered = 0, 0
    if fund_path.exists():
        fdf = read_table_safe(fund_path)
        fund_cnt = len(fdf)
        if "industry" in fdf.columns:
            ind_covered = int((fdf["industry"].astype(str).str.len() > 0).sum())

    ind_rows_total = sum(len(read_table_safe(fp, columns=["code"])) for fp in ind_files)
    _all_pq = list(vault_dir.glob("*.parquet"))
    total_size_mb = round(sum(f.stat().st_size for f in _all_pq) / (1024 * 1024), 2)
    max_file_mb = round(max((f.stat().st_size for f in _all_pq), default=0) / (1024 * 1024), 2)
    max_file_name = max(_all_pq, key=lambda f: f.stat().st_size).name if _all_pq else ""
    _drive_fit_tag = "全量兼容网盘直传" if max_file_mb <= 48.0 else "超48MB需拆分"
    if max_file_mb > 48.0:
        warnings.append(f"最大单分片 {max_file_name} ({max_file_mb:.2f} MB) 超过网盘中枢 48 MB 限制")
    passed = len(errors) == 0

    summary = {
        "schema_version": VAULT_SCHEMA_VERSION,
        "updated_at": now_str,
        "passed": passed,
        "stock_count": len(all_codes),
        "total_rows": total_rows,
        "trade_date_min": min(all_dates) if all_dates else "",
        "trade_date_max": max(all_dates) if all_dates else "",
        "trade_days_count": len(all_dates),
        "benchmark_days": bench_days,
        "benchmark_range": f"{bench_min}~{bench_max}",
        "breadth_days": breadth_days,
        "fundamentals_count": fund_cnt,
        "industry_covered_count": ind_covered,
        "indicator_shards": len(ind_files),
        "indicator_rows": ind_rows_total,
        "total_size_mb": total_size_mb,
        "max_file_mb": max_file_mb,
        "max_file_name": max_file_name,
        "nan_price_rows": nan_price_rows,
        "bad_ohlc_rows": bad_ohlc_rows,
        "extreme_jump_cnt": extreme_jump_cnt,
        "missing_calendar_days": len(missing_cal_days),
        "files": file_stats,
        "warnings": warnings,
        "errors": errors,
    }

    lines = [
        "# D-WatchList V2.0 全维度6年真实量化数据库（四重真实性体检报告）",
        f"- 体检时间：{now_str}",
        f"- 最终判定：{'✅ PASS（100%真实健康，K线/基本面/指标全库可秒读）' if passed else '❌ FAIL（已熔断拦截，原库受保护）'}",
        f"- 行情覆盖：{summary['trade_date_min']} ~ {summary['trade_date_max']}（共 {summary['trade_days_count']} 个交易日）",
        f"- 全主板K线：{summary['stock_count']} 只股票 ｜ {summary['total_rows']:,} 行双轨K线 ｜ 总库压缩体积 **{total_size_mb:.2f} MB**",
        f"- 企业基本面与行业：共 {fund_cnt} 只（含行业分类 {ind_covered} 只 + 市值/PE/PB/ROE/营收净利增速/亏损标记）",
        f"- 预计算技术与筹码指标：{len(ind_files)} 个半年精简分片 ｜ {ind_rows_total:,} 行（最大单文件 `{max_file_name}` {max_file_mb:.2f} MB · {_drive_fit_tag}）",
        f"- 大盘基准与宽度：7大指数 {bench_days} 日（{summary['benchmark_range']}）｜ 每日冰点宽度表 {breadth_days} 日",
        f"- 四重门禁明细：缺日历={len(missing_cal_days)} ｜ 空/负价={nan_price_rows} ｜ 高低倒挂={bad_ohlc_rows} ｜ 跨年大跳变={extreme_jump_cnt}",
        "",
        "## 按年行情分片清单（ZSTD 压缩 Parquet）",
    ]
    for fs in file_stats:
        lines.append(
            f"- `{fs['file']}`：{fs['stocks']} 只 ｜ {fs['rows']:,} 行 ｜ {fs['date_min']}~{fs['date_max']} ｜ {fs['size_mb']:.2f} MB ｜ sha256:{fs['sha256']}"
        )
    # V3.0 全维度扩展资产表体检清单
    v30_globs = [
        "lhb_daily.parquet", "lhb_org.parquet",
        "events_unlock_reduce.parquet", "news_telegraph_daily.parquet",
        "fund_flow_daily.parquet", "auction_0925_daily.parquet",
        "kline_5m_*.parquet", "sector_daily_6y.parquet", "zt_ladder_6y.parquet",
    ]
    v30_stats = []
    for pat in v30_globs:
        for p in sorted(vault_dir.glob(pat)):
            if not p.is_file():
                continue
            sz = p.stat().st_size / (1024.0 * 1024.0)
            rcnt = 0
            dmin, dmax = "", ""
            try:
                _dfv = read_table_safe(p)
                rcnt = len(_dfv)
                if "trade_date" in _dfv.columns and rcnt > 0:
                    _ds = _dfv["trade_date"].astype(str).dropna()
                    if len(_ds) > 0:
                        dmin, dmax = str(_ds.min())[:10], str(_ds.max())[:10]
            except Exception:
                pass
            v30_stats.append({"file": p.name, "rows": rcnt, "date_min": dmin, "date_max": dmax, "size_mb": round(sz, 2)})
            if sz > 50.0:
                warnings.append(f"V3.0 分片 {p.name} 体积 {sz:.2f} MB 超过 50MB 建议拆分")
    summary["v30_tables"] = v30_stats
    if v30_stats:
        lines.append("")
        lines.append("## V3.0 全维度扩展资产表（ZSTD 压缩 Parquet · 单文件<50MB）")
        for vs in v30_stats:
            lines.append(f"- `{vs['file']}`：{vs['rows']:,} 行 ｜ {vs['date_min']}~{vs['date_max']} ｜ {vs['size_mb']:.2f} MB")

    if warnings:
        lines.append("\n## 提示项")
        lines.extend(f"- [WARN] {w}" for w in warnings)
    if errors:
        lines.append("\n## 致命异常（已拦截）")
        lines.extend(f"- [FATAL] {e}" for e in errors)

    report_text = "\n".join(lines) + "\n"
    if write_report:
        atomic_write_text(vault_dir / "manifest_meta.json", json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
        atomic_write_text(Path("docs/vault_health_report.txt"), report_text)
    return passed, summary, report_text


# ==============================================================================
# 毫秒级“本地优先 + 当天补差”全维度加载器（LocalMarketVault V2.0）
# ==============================================================================
class LocalMarketVault:
    def __init__(self, vault_dir: str | Path):
        self.vault_dir = Path(vault_dir)
        self.manifest = {}
        self.meta_by_code: dict[str, dict] = {}
        self.fundamentals_by_code: dict[str, dict] = {}
        self.bench_by_sym: dict[str, pd.DataFrame] = {}
        self.breadth_df: pd.DataFrame = pd.DataFrame()
        self.calendar_df: pd.DataFrame = pd.DataFrame()
        self.latest_indicators_by_code: dict[str, dict] = {}
        self._kline_by_code: dict[str, pd.DataFrame] = {}
        self._recent_loaded = False
        self._recent_lock = threading.Lock()
        self._gap_checked = False
        self._gap_days_needed = 0

    @classmethod
    def auto_discover(cls, explicit_dir: str | None = None):
        candidates = []
        if explicit_dir:
            candidates.append(Path(explicit_dir))
        env_dir = os.environ.get("DWL_VAULT_DIR", "").strip()
        if env_dir:
            candidates.append(Path(env_dir))
        candidates.extend(
            [
                Path("market_data_vault"),
                
            ]
        )
        for p in candidates:
            if p.is_dir() and (p / "manifest_meta.json").exists() and list(p.glob("kline_*.parquet")):
                return cls(p)
        return None

    def load_metadata_and_benchmarks(self):
        m_path = self.vault_dir / "manifest_meta.json"
        if m_path.exists():
            self.manifest = json.loads(m_path.read_text(encoding="utf-8"))
        meta_path = self.vault_dir / "stock_meta.parquet"
        if meta_path.exists():
            for row in read_table_safe(meta_path).to_dict(orient="records"):
                self.meta_by_code[str(row["code"]).strip()] = row
        fund_path = self.vault_dir / "stock_fundamentals.parquet"
        if fund_path.exists():
            for row in read_table_safe(fund_path).to_dict(orient="records"):
                self.fundamentals_by_code[str(row["code"]).strip()] = row
        bench_path = self.vault_dir / "benchmarks_6y.parquet"
        if bench_path.exists():
            bdf = read_table_safe(bench_path)
            for sym, g in bdf.groupby("symbol"):
                self.bench_by_sym[str(sym)] = g.sort_values("date").reset_index(drop=True)
        breadth_path = self.vault_dir / "market_breadth_6y.parquet"
        if breadth_path.exists():
            self.breadth_df = read_table_safe(breadth_path)
        cal_path = self.vault_dir / "trade_calendar_6y.parquet"
        if cal_path.exists():
            self.calendar_df = read_table_safe(cal_path)
        snap_path = self.vault_dir / "latest_indicators_snapshot.parquet"
        if snap_path.exists():
            for row in read_table_safe(snap_path).to_dict(orient="records"):
                self.latest_indicators_by_code[str(row["code"]).strip()] = row
        return self

    def get_stock_fundamental(self, code: str) -> dict:
        c = str(code or "").strip()
        if c.startswith(("sh", "sz", "bj")):
            c = c[2:]
        return dict(self.fundamentals_by_code.get(c) or self.meta_by_code.get(c) or {})

    def get_fundamentals_df(self) -> pd.DataFrame:
        fp = self.vault_dir / "stock_fundamentals.parquet"
        return read_table_safe(fp) if fp.exists() else pd.DataFrame(columns=FUNDAMENTAL_COLUMNS)

    def get_stock_latest_indicators(self, code: str) -> dict:
        c = str(code or "").strip()
        if c.startswith(("sh", "sz", "bj")):
            c = c[2:]
        return dict(self.latest_indicators_by_code.get(c) or {})

    def load_indicators_years(self, years=None, codes=None) -> pd.DataFrame:
        files = sorted(self.vault_dir.glob("indicators_*.parquet"))
        if years:
            yr_set = {str(y) for y in years}
            files = [fp for fp in files if fp.stem.replace("indicators_", "").split("_")[0] in yr_set]
        if not files:
            return pd.DataFrame(columns=INDICATOR_COLUMNS)
        flt = [("code", "in", [str(c).strip() for c in codes])] if codes else None
        dfs = [read_table_safe(fp, filters=flt) for fp in files]
        dfs = [d for d in dfs if not d.empty]
        return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame(columns=INDICATOR_COLUMNS)

    def preload_codes(self, codes: list[str] | set[str] | None = None, recent_years_only: int = 0):
        year_files = sorted(self.vault_dir.glob("kline_*.parquet"))
        if not year_files:
            return self
        if recent_years_only > 0 and len(year_files) > recent_years_only:
            year_files = year_files[-recent_years_only:]
        code_filter = set(str(c).strip() for c in codes) if codes else None
        frames = []
        for fp in year_files:
            flt = [("code", "in", list(code_filter))] if code_filter is not None else None
            df_y = read_table_safe(fp, filters=flt)
            if not df_y.empty:
                frames.append(df_y)
        if not frames:
            return self
        full = pd.concat(frames, ignore_index=True)
        full = full.sort_values(["code", "date"]).reset_index(drop=True)
        self._kline_by_code = {str(c): g.reset_index(drop=True) for c, g in full.groupby("code", sort=False)}
        return self

    def _ensure_recent_loaded(self, days: int):
        if self._recent_loaded:
            return
        with self._recent_lock:
            if self._recent_loaded:
                return
            recent_yrs = 2 if days <= 360 else 0
            self.preload_codes(codes=None, recent_years_only=recent_yrs)
            self._recent_loaded = True

    def _check_gap_once(self, qq_fetcher=None):
        """只花 0.2 秒查一次上证近 15 日日线，精确算出本地库距最新交易日还缺几天（0天=完全最新直接本地秒读！）"""
        if self._gap_checked:
            return self._gap_days_needed
        with self._recent_lock:
            if self._gap_checked:
                return self._gap_days_needed
            vault_max = str(self.manifest.get("trade_date_max") or "")
            gap_n = 0
            if vault_max and qq_fetcher is not None:
                try:
                    sh_tail = qq_fetcher("sh000001", days=20, qfq=False)
                    if sh_tail is not None and not sh_tail.empty:
                        tail_dates = sorted(str(d)[:10] for d in sh_tail["date"].tolist())
                        today_s = bj_now().strftime("%Y-%m-%d")
                        # 排除今天盘中未收盘日（今天由 live quote 实时拼接），只数“昨天及之前”漏掉的交易日
                        hist_newer = [d for d in tail_dates if vault_max < d < today_s]
                        gap_n = len(hist_newer)
                except Exception:
                    gap_n = 0
            self._gap_days_needed = gap_n
            self._gap_checked = True
            return gap_n

    def get_fresh_daily_kline(self, symbol: str, days: int = 280, qfq: bool = True, qq_fetcher=None):
        """
        核心方法（前面有的直接在数据库里拿，当天/近几日没有的去网上补短尾）：
        - 支持指数 (sh000001 等) 与全部主板个股；
        - 若本地库已是最新历史(gap=0)：0 网络请求，直接返回本地历史 DataFrame；
        - 若本地库落后 1~12 个交易日：仅向腾讯拉取最近 25 天短窗口并无缝拼接（含除权缩放），绝不重拉整年！
        """
        sym = code_to_symbol(symbol)
        # 1. 指数通道
        if sym in self.bench_by_sym:
            bdf = self.bench_by_sym[sym]
            if not bdf.empty:
                df_b = bdf[["date", "open", "high", "low", "close", "vol", "amount"]].copy()
                df_b["turn_hist"] = np.nan
                gap_n = self._check_gap_once(qq_fetcher=qq_fetcher)
                if gap_n > 0 and qq_fetcher is not None:
                    tail = qq_fetcher(sym, days=min(40, gap_n + 12), qfq=False)
                    if tail is not None and not tail.empty:
                        df_b = pd.concat([df_b, tail], ignore_index=True).drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
                if days > 0 and len(df_b) > days:
                    df_b = df_b.iloc[-days:].reset_index(drop=True)
                return df_b, True, "本地6年库(指数直读)"

        # 2. 个股通道
        self._ensure_recent_loaded(days=days)
        df_q, df_r, has_amt = self.get_stock_dual_track(sym, days=days)
        df_base = df_q if qfq else df_r
        if df_base is None or df_base.empty:
            return None, False, ""

        gap_n = self._check_gap_once(qq_fetcher=qq_fetcher)
        if gap_n > 0 and gap_n <= 15 and qq_fetcher is not None:
            tail = qq_fetcher(sym, days=min(35, gap_n + 12), qfq=qfq)
            if tail is not None and not tail.empty:
                # 若 qfq 模式下重叠锚点发生除权，原地缩放历史副本无缝衔接
                if qfq:
                    ov = sorted(set(df_base["date"]).intersection(set(tail["date"])))
                    if ov:
                        anc = ov[-1]
                        c_old = float(df_base.loc[df_base["date"] == anc, "close"].iloc[0])
                        c_new = float(tail.loc[tail["date"] == anc, "close"].iloc[0])
                        if c_old > 1e-6 and c_new > 1e-6:
                            ratio = c_new / c_old
                            if 0.05 < ratio < 20.0 and abs(ratio - 1.0) > 1e-4:
                                for col in ("open", "high", "low", "close"):
                                    df_base[col] = df_base[col] * ratio
                df_base = pd.concat([df_base, tail], ignore_index=True).drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
                if days > 0 and len(df_base) > days:
                    df_base = df_base.iloc[-days:].reset_index(drop=True)
                return df_base, has_amt, "本地6年库+近尾补鲜"
        elif gap_n > 15:
            return None, False, ""

        return df_base, has_amt, "本地6年库直读"

    def get_benchmark_close_map(self, symbol: str) -> dict:
        bdf = self.bench_by_sym.get(symbol)
        if bdf is None or bdf.empty:
            return {}
        return dict(zip(bdf["date"].astype(str), bdf["close"].astype(float)))

    def get_stock_dual_track(self, code: str, days: int = 1950):
        c = str(code).strip()
        if c.startswith(("sh", "sz", "bj")):
            c = c[2:]
        g = self._kline_by_code.get(c)
        if g is None or g.empty:
            return None, None, False
        if days > 0 and len(g) > days:
            g = g.iloc[-days:].reset_index(drop=True)
        df_qfq = pd.DataFrame(
            {
                "date": g["date"].astype(str),
                "open": np.round(g["open_qfq"].to_numpy(dtype=np.float64), 4),
                "high": np.round(g["high_qfq"].to_numpy(dtype=np.float64), 4),
                "low": np.round(g["low_qfq"].to_numpy(dtype=np.float64), 4),
                "close": np.round(g["close_qfq"].to_numpy(dtype=np.float64), 4),
                "vol": g["vol"].astype(np.float64),
                "amount": g["amount"].astype(np.float64),
                "turn_hist": g["turn_hist"].astype(np.float64),
            }
        )
        df_raw = pd.DataFrame(
            {
                "date": g["date"].astype(str),
                "open": g["open_raw"].astype(np.float64),
                "high": g["high_raw"].astype(np.float64),
                "low": g["low_raw"].astype(np.float64),
                "close": g["close_raw"].astype(np.float64),
                "vol": g["vol"].astype(np.float64),
                "amount": g["amount"].astype(np.float64),
                "turn_hist": g["turn_hist"].astype(np.float64),
            }
        )
        meta = self.meta_by_code.get(c) or {}
        has_real_amt = bool(meta.get("has_real_amt", False))
        return df_qfq, df_raw, has_real_amt


# ==============================================================================
# 主流程：全量建库 (--build) / 每日盘后增量保鲜 (--update) / 仅刷基本面 (--fundamentals-only)
# ==============================================================================
def _fetch_universe_quotes(v98):
    all_syms = v98.gen_mainboard_symbols()
    quotes = v98.fetch_qt_batch(all_syms, allow_pre_open=True)
    missing = [s for s in all_syms if s not in quotes]
    if len(quotes) < 2500 and missing:
        quotes.update(v98.fetch_qt_batch(missing, allow_pre_open=True))

    valid = []
    for _sym, q in quotes.items():
        nm = str(q.get("name") or "").upper().strip()
        code = str(q.get("code") or "").strip()
        if not is_mainboard_code(code):
            continue
        if not nm or "退" in nm or (nm.startswith("S") and not nm.startswith(("ST", "*ST"))):
            continue
        if float(q.get("close") or 0) <= 0 and float(q.get("prev_close") or 0) <= 0:
            continue
        qc = dict(q)
        qc["code"] = code
        qc["symbol"] = code_to_symbol(code)
        qc["_is_curr_st"] = "ST" in nm
        valid.append(qc)
    valid.sort(key=lambda x: x["code"])
    return valid


def run_full_build(vault_dir: Path, workers: int = 28, max_stocks: int = 0, build_indicators: bool = True) -> int:
    ensure_parquet_engine()
    import core_v98 as v98

    t0 = time.time()
    vault_dir.mkdir(parents=True, exist_ok=True)
    v98.probe_em_once()

    print(f"🚀 [VAULT V2 FULL BUILD] 开始构建全维度6年真实量化数据库 -> {vault_dir}", flush=True)
    bench_df = build_benchmarks_df(max_attempts=5)
    atomic_write_parquet(bench_df, vault_dir / "benchmarks_6y.parquet")
    save_trade_calendar(vault_dir, bench_df)
    print(f"✅ 7大基准指数与完整交易日历已落盘: {len(bench_df)} 行", flush=True)

    universe = _fetch_universe_quotes(v98)
    if max_stocks > 0:
        universe = universe[:max_stocks]
    print(f"📋 扫描目标全主板股票池: {len(universe)} 只 (workers={workers})", flush=True)

    # 同步采集全主板企业档案、行业板块与核心财务基本面
    build_or_update_fundamentals(vault_dir, universe, force_deep_refresh=True)

    year_buckets: dict[str, list[pd.DataFrame]] = {}
    meta_rows = []
    retry_list = []

    def _worker(q, attempts=5):
        code = q["code"]
        df_qfq, df_raw, has_amt, st = fetch_stock_dual_from_net(v98, q["symbol"], QQ_CHUNKS_6Y, max_attempts=attempts)
        if st != "OK":
            return (st, q, None, False)
        vdf = merge_dual_to_vault_df(code, df_qfq, df_raw, is_curr_st=q["_is_curr_st"])
        if vdf.empty:
            return ("EMPTY_OK", q, None, False)
        return ("OK", q, vdf, has_amt)

    def _consume(q, vdf, has_amt):
        vdf = vdf[vdf["date"] >= START_WARMUP_DATE].reset_index(drop=True)
        if vdf.empty:
            return
        for yr, g in vdf.groupby(vdf["date"].str.slice(0, 4)):
            year_buckets.setdefault(str(yr), []).append(g.copy())
        meta_rows.append(
            {
                "code": q["code"],
                "symbol": q["symbol"],
                "name": str(q.get("name") or q["code"]),
                "float_mv": float(q.get("float_mv") or 0.0),
                "capital": float(q.get("capital") or 1.0),
                "close": float(q.get("close") or 0.0),
                "prev_close": float(q.get("prev_close") or 0.0),
                "is_curr_st": bool(q["_is_curr_st"]),
                "has_real_amt": bool(has_amt),
                "first_date": str(vdf["date"].iloc[0]),
                "last_date": str(vdf["date"].iloc[-1]),
                "total_bars": int(len(vdf)),
            }
        )

    done_cnt = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_worker, q, 5) for q in universe]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                st, q, vdf, has_amt = fut.result()
            except Exception:
                continue
            if st == "OK" and vdf is not None:
                _consume(q, vdf, has_amt)
            elif st == "NET_ERR":
                retry_list.append(q)
            if done_cnt % 400 == 0 or done_cnt == len(universe):
                print(f"  ⏳ 建库进度: {done_cnt}/{len(universe)} (成功 {len(meta_rows)} / 待补拉 {len(retry_list)}) | {time.time()-t0:.1f}s", flush=True)

    if retry_list:
        print(f"🛟 启动第二轮冷静补拉: {len(retry_list)} 只 (workers=4)...", flush=True)
        time.sleep(0.6)
        with ThreadPoolExecutor(max_workers=4) as ex2:
            for fut in as_completed([ex2.submit(_worker, q, 6) for q in retry_list]):
                try:
                    st, q, vdf, has_amt = fut.result()
                    if st == "OK" and vdf is not None:
                        _consume(q, vdf, has_amt)
                except Exception:
                    continue

    for yr in sorted(year_buckets.keys()):
        df_yr = pd.concat(year_buckets[yr], ignore_index=True)
        df_yr = df_yr.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)
        atomic_write_parquet(df_yr, vault_dir / f"kline_{yr}.parquet")
        print(f"💾 已落盘 kline_{yr}.parquet: {df_yr['code'].nunique()} 只 / {len(df_yr):,} 行", flush=True)

    meta_df = pd.DataFrame(meta_rows).sort_values("code").reset_index(drop=True)
    atomic_write_parquet(meta_df, vault_dir / "stock_meta.parquet")
    meta_by_code = {str(r["code"]): r for r in meta_rows}

    breadth_df = compute_market_breadth_from_vault(vault_dir, bench_df)
    atomic_write_parquet(breadth_df, vault_dir / "market_breadth_6y.parquet")
    print(f"📊 每日冰点情绪宽度表已生成: {len(breadth_df)} 个交易日", flush=True)

    if build_indicators:
        print("🧮 开始全量预计算 6 年 35+ 项核心技术与筹码指标库...", flush=True)
        rebuild_indicators_vault(vault_dir, bench_df, meta_by_code, only_recent_year=None)

    passed, summary, report_text = verify_vault_integrity(vault_dir, write_report=True)
    print(report_text, flush=True)
    (vault_dir / ".changed").write_text("1", encoding="utf-8")
    elapsed = round(time.time() - t0, 1)

    send_pushplus_alert(
        f"{'✅' if passed else '❌'} 全维度6年量化数据库建成 ({summary['total_size_mb']:.1f}MB)",
        f"### {'✅ V2.0 全维度6年本地量化数据库建成' if passed else '❌ 行情库体检未通过'}\n\n"
        f"- **覆盖区间**：{summary['trade_date_min']} ~ {summary['trade_date_max']}（{summary['trade_days_count']} 交易日）\n"
        f"- **全主板K线**：{summary['stock_count']} 只 ｜ {summary['total_rows']:,} 行双轨K线\n"
        f"- **企业档案/财务**：{summary['fundamentals_count']} 只（含行业分类 {summary['industry_covered_count']} 只）\n"
        f"- **预计算技术/筹码指标**：{summary['indicator_shards']} 个年片 ｜ {summary['indicator_rows']:,} 行\n"
        f"- **总压缩体积**：**{summary['total_size_mb']:.2f} MB** ｜ **总耗时**：{elapsed} 秒\n\n"
        f"> 👉 从今天起，日常选股、诊股、6年回测与 GitHub 量化实验室全部直接本地秒读历史库，每天15:35自动增量保鲜！",
    )
    return 0 if passed else 1


def run_incremental_update(vault_dir: Path, workers: int = 28, lookback_days: int = 18, build_indicators: bool = True) -> int:
    ensure_parquet_engine()
    import core_v98 as v98

    t0 = time.time()
    changed_flag = vault_dir / ".changed"
    if changed_flag.exists():
        changed_flag.unlink()

    if not (vault_dir / "manifest_meta.json").exists() or not list(vault_dir.glob("kline_*.parquet")):
        print("⚠️ 未发现现有行情库，自动转为首次全量 V2 建库...", flush=True)
        return run_full_build(vault_dir, workers=workers, build_indicators=build_indicators)

    prev_manifest = json.loads((vault_dir / "manifest_meta.json").read_text(encoding="utf-8"))
    prev_max_date = str(prev_manifest.get("trade_date_max") or "")
    v98.probe_em_once()

    bench_df = build_benchmarks_df(max_attempts=5)
    # 盘后防日线归档延迟补齐：若已过15:05且实时收盘快照已有今日数据，自动补齐指数与基准交易日
    _now_inc = bj_now()
    _after_close_inc = (_now_inc.weekday() < 5 and (_now_inc.hour * 60 + _now_inc.minute) >= (15 * 60 + 5)) or (_now_inc.weekday() >= 5)
    if _after_close_inc:
        try:
            _b_qts = v98.fetch_qt_batch([sym for sym, _ in BENCHMARK_SYMBOLS], allow_pre_open=False)
            _extra_b = []
            for _sym, _nm in BENCHMARK_SYMBOLS:
                _bq = _b_qts.get(_sym)
                if not _bq:
                    continue
                _bqd = str(_bq.get("date") or "").strip()[:10]
                _bqc = float(_bq.get("close") or 0.0)
                if len(_bqd) == 10 and _bqc > 0.0 and float(_bq.get("vol") or 0.0) > 0.0:
                    _sub_b = bench_df[bench_df["symbol"] == _sym] if not bench_df.empty else pd.DataFrame()
                    _sub_max = str(_sub_b["date"].max()) if not _sub_b.empty else ""
                    if _bqd > _sub_max:
                        _bpc = float(_bq.get("prev_close") or _bqc)
                        _bpct = round(((_bqc / _bpc - 1.0) * 100.0), 3) if _bpc > 1e-6 else 0.0
                        _extra_b.append({
                            "symbol": _sym, "name": _nm, "date": _bqd,
                            "open": float(_bq.get("open") or _bqc), "high": float(_bq.get("high") or _bqc),
                            "low": float(_bq.get("low") or _bqc), "close": _bqc,
                            "vol": float(_bq.get("vol") or 0.0), "amount": float(_bq.get("amount") or 0.0),
                            "pct": _bpct,
                        })
            if _extra_b:
                bench_df = pd.concat([bench_df, pd.DataFrame(_extra_b)], ignore_index=True)
                bench_df = bench_df.sort_values(["symbol", "date"]).drop_duplicates(subset=["symbol", "date"], keep="last").reset_index(drop=True)
                print(f"⚡ [盘后快照自愈] 已从腾讯实时收盘快照补齐 {len(_extra_b)} 条最新指数收盘日线 ({_extra_b[0]['date']})", flush=True)
        except Exception as _bq_err:
            print(f"ℹ️ 指数收盘快照补齐跳过: {_bq_err}", flush=True)
    sh_dates = sorted(bench_df[bench_df["symbol"] == "sh000001"]["date"].tolist()) if not bench_df.empty else []
    latest_mkt_date = sh_dates[-1] if sh_dates else ""
    if not latest_mkt_date:
        print("❌ 无法获取上证最新交易日，中止本次增量更新以保护原库。", flush=True)
        return 1

    # 检查是否缺少基本面表或指标表（兼容从 V1 平滑无缝升级到 V2）
    _has_hy_ind = bool(list(vault_dir.glob("indicators_*_H*.parquet")))
    _ind_cov_now = int(prev_manifest.get("industry_covered_count") or 0)
    _stk_cnt_now = int(prev_manifest.get("stock_count") or 3000)
    _low_ind_cov = _ind_cov_now < max(100, int(_stk_cnt_now * 0.90))
    missing_v2_tables = (not (vault_dir / "stock_fundamentals.parquet").exists()) or _low_ind_cov or (build_indicators and not _has_hy_ind)
    if prev_max_date and latest_mkt_date <= prev_max_date and (not missing_v2_tables):
        print(f"⏭️ 全维度量化库已是最新交易日 ({prev_max_date})，无需重复更新。", flush=True)
        verify_vault_integrity(vault_dir, write_report=True)
        return 0

    print(f"🔄 [VAULT V2 INCREMENTAL] 同步更新 {prev_max_date} -> {latest_mkt_date}（仅补最新短窗口 + 自动校准除权）...", flush=True)
    atomic_write_parquet(bench_df, vault_dir / "benchmarks_6y.parquet")
    save_trade_calendar(vault_dir, bench_df)

    universe = _fetch_universe_quotes(v98)
    build_or_update_fundamentals(vault_dir, universe, force_deep_refresh=missing_v2_tables)

    cur_year = latest_mkt_date[:4]
    if prev_max_date and latest_mkt_date > prev_max_date:
        anchor_dt = datetime.strptime(prev_max_date, "%Y-%m-%d") - timedelta(days=lookback_days)
        start_inc = anchor_dt.strftime("%Y-%m-%d")
        inc_chunks = [(start_inc, latest_mkt_date)]

        cur_yr_path = vault_dir / f"kline_{cur_year}.parquet"
        df_cur_yr = read_table_safe(cur_yr_path) if cur_yr_path.exists() else pd.DataFrame(columns=KLINE_COLUMNS)

        old_anchor_map = {}
        for fp in sorted(vault_dir.glob("kline_*.parquet"))[-2:]:
            d_tmp = read_table_safe(fp, columns=["code", "date", "close_qfq", "close_raw"])
            if not d_tmp.empty:
                for row in d_tmp.sort_values("date").groupby("code", as_index=False).last().itertuples(index=False):
                    old_anchor_map[str(row.code)] = (str(row.date), float(row.close_qfq), float(row.close_raw))

        known_codes = set(old_anchor_map.keys())
        new_frames = []
        ex_div_scales: dict[str, float] = {}
        meta_updates = []
        retry_list = []

        def _inc_worker(q, attempts=4):
            code = q["code"]
            use_chunks = inc_chunks if (code in known_codes) else QQ_CHUNKS_6Y
            df_qfq, df_raw, has_amt, st = fetch_stock_dual_from_net(v98, q["symbol"], use_chunks, max_attempts=attempts)
            if st != "OK":
                return (st, q, None, has_amt)
            # 若盘后 fqkline 归档延迟尚未含 latest_mkt_date，而腾讯收盘快照已有今日真实成交，自动补齐今日行
            _qd_s = str(q.get("date") or "").strip()[:10]
            _qc_s = float(q.get("close") or 0.0)
            _qv_s = float(q.get("vol") or 0.0)
            if _qd_s == latest_mkt_date and _qc_s > 0.0 and _qv_s > 0.0 and (not q.get("is_pre_open")):
                _q_row = {
                    "date": _qd_s,
                    "open": float(q.get("open") or _qc_s),
                    "high": float(q.get("high") or _qc_s),
                    "low": float(q.get("low") or _qc_s),
                    "close": _qc_s,
                    "vol": _qv_s,
                    "amount": float(q.get("amount") or (_qc_s * _qv_s * 100.0)),
                    "turn_hist": float(q.get("turnover") or 0.0) if float(q.get("turnover") or 0.0) > 0 else np.nan,
                }
                if (df_raw is not None) and (not df_raw.empty) and str(df_raw["date"].max()) < _qd_s:
                    df_raw = pd.concat([df_raw, pd.DataFrame([_q_row])], ignore_index=True)
                if (df_qfq is not None) and (not df_qfq.empty) and str(df_qfq["date"].max()) < _qd_s:
                    df_qfq = pd.concat([df_qfq, pd.DataFrame([_q_row])], ignore_index=True)
            vdf = merge_dual_to_vault_df(code, df_qfq, df_raw, is_curr_st=q["_is_curr_st"])
            return ("OK", q, vdf, has_amt)

        def _consume_inc(q, vdf, has_amt):
            if vdf is None or vdf.empty:
                return
            code = q["code"]
            old_info = old_anchor_map.get(code)
            if old_info is not None:
                anc_date, old_qfq, _ = old_info
                hit_anc = vdf[vdf["date"] == anc_date]
                if not hit_anc.empty and old_qfq > 1e-6:
                    new_qfq = float(hit_anc["close_qfq"].iloc[0])
                    ratio = new_qfq / old_qfq
                    if 0.05 < ratio < 20.0 and abs(ratio - 1.0) > 5e-4:
                        ex_div_scales[code] = ratio
            new_frames.append(vdf)
            meta_updates.append((q, has_amt))

        with ThreadPoolExecutor(max_workers=workers) as ex:
            for fut in as_completed([ex.submit(_inc_worker, q, 4) for q in universe]):
                try:
                    st, q, vdf, has_amt = fut.result()
                except Exception:
                    continue
                if st == "OK" and vdf is not None and not vdf.empty:
                    _consume_inc(q, vdf, has_amt)
                elif st == "NET_ERR":
                    retry_list.append(q)

        if retry_list:
            with ThreadPoolExecutor(max_workers=4) as ex2:
                for fut in as_completed([ex2.submit(_inc_worker, q, 5) for q in retry_list]):
                    try:
                        st, q, vdf, has_amt = fut.result()
                        if st == "OK" and vdf is not None and not vdf.empty:
                            _consume_inc(q, vdf, has_amt)
                    except Exception:
                        continue

        if not new_frames:
            print("❌ 增量拉取结果为空，保留原库不做覆盖。", flush=True)
            return 1

        if ex_div_scales:
            print(f"✂️ 检测到 {len(ex_div_scales)} 只股票发生分红/除权，本地无损缩放历史前复权因子...", flush=True)
            if not df_cur_yr.empty:
                m_cur = df_cur_yr["code"].isin(ex_div_scales.keys())
                if m_cur.any():
                    facs = df_cur_yr.loc[m_cur, "code"].map(ex_div_scales).to_numpy(dtype=np.float64)
                    for col in ("open_qfq", "high_qfq", "low_qfq", "close_qfq", "adj_factor"):
                        _v = df_cur_yr[col].to_numpy(dtype=np.float64, copy=True); _v[m_cur.to_numpy(dtype=bool)] *= facs; df_cur_yr[col] = _v
            apply_ex_dividend_scales_to_history(vault_dir, ex_div_scales, exclude_year=cur_year)

        inc_all = pd.concat(new_frames, ignore_index=True)
        inc_all = inc_all[inc_all["date"] >= START_WARMUP_DATE]
        st_lookup = {q["code"]: bool(q["_is_curr_st"]) for q in universe}
        for yr, g_new in inc_all.groupby(inc_all["date"].str.slice(0, 4)):
            yr_s = str(yr)
            yr_fp = vault_dir / f"kline_{yr_s}.parquet"
            old_df = df_cur_yr if yr_s == cur_year else (read_table_safe(yr_fp) if yr_fp.exists() else pd.DataFrame(columns=KLINE_COLUMNS))
            merged = pd.concat([old_df, g_new], ignore_index=True)
            merged = merged.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)
            rebuilt = [compute_stock_flags(cg.copy(), is_curr_st=st_lookup.get(str(cd), False)) for cd, cg in merged.groupby("code", sort=False)]
            merged_clean = pd.concat(rebuilt, ignore_index=True)[KLINE_COLUMNS]
            atomic_write_parquet(merged_clean, yr_fp)
            print(f"💾 已更新 kline_{yr_s}.parquet: {merged_clean['code'].nunique()} 只 / {len(merged_clean):,} 行", flush=True)

        meta_path = vault_dir / "stock_meta.parquet"
        old_meta = {str(r["code"]): r for r in read_table_safe(meta_path).to_dict(orient="records")} if meta_path.exists() else {}
        for q, has_amt in meta_updates:
            cd = q["code"]
            rec = old_meta.get(cd, {})
            rec.update(
                {
                    "code": cd,
                    "symbol": q["symbol"],
                    "name": str(q.get("name") or cd),
                    "float_mv": float(q.get("float_mv") or rec.get("float_mv") or 0.0),
                    "capital": float(q.get("capital") or rec.get("capital") or 1.0),
                    "close": float(q.get("close") or rec.get("close") or 0.0),
                    "prev_close": float(q.get("prev_close") or rec.get("prev_close") or 0.0),
                    "is_curr_st": bool(q["_is_curr_st"]),
                    "has_real_amt": bool(has_amt or rec.get("has_real_amt", False)),
                    "last_date": latest_mkt_date,
                }
            )
            rec.setdefault("first_date", start_inc)
            rec.setdefault("total_bars", 0)
            old_meta[cd] = rec
        atomic_write_parquet(pd.DataFrame(list(old_meta.values())).sort_values("code").reset_index(drop=True), meta_path)

        breadth_df = compute_market_breadth_from_vault(vault_dir, bench_df)
        atomic_write_parquet(breadth_df, vault_dir / "market_breadth_6y.parquet")

    meta_by_code = {str(r["code"]): r for r in read_table_safe(vault_dir / "stock_meta.parquet").to_dict(orient="records")} if (vault_dir / "stock_meta.parquet").exists() else {}
    if build_indicators:
        # 首次补全指标库时全量算 2021~最新；日常增量仅重算当年分片（耗时约 20 秒！）
        only_yr = None if not list(vault_dir.glob("indicators_*_H*.parquet")) else cur_year
        rebuild_indicators_vault(vault_dir, bench_df, meta_by_code, only_recent_year=only_yr)

    passed, summary, report_text = verify_vault_integrity(vault_dir, write_report=True)
    print(report_text, flush=True)
    if not passed:
        send_pushplus_alert(
            f"❌ 行情库增量体检未通过 ({latest_mkt_date})",
            f"### ❌ 6年行情库增量保鲜触发熔断\n\n- **日期**：{latest_mkt_date}\n- **异常**：{'; '.join(summary['errors'])}\n\n> 👉 已拦截上传保护云端旧库，回 Gemini 发 **「查报错」** 即可自动处理。",
        )
        return 1
    changed_flag.write_text("1", encoding="utf-8")
    print(f"✅ V2.1 增量保鲜/升级完成 ({prev_max_date} -> {latest_mkt_date} | 耗时 {time.time()-t0:.1f}s)", flush=True)
    if missing_v2_tables:
        _m_mb = summary.get("max_file_mb", 0)
        _m_nm = summary.get("max_file_name", "")
        send_pushplus_alert(
            f"✅ 6年库 V2.1 瘦身与全行业补齐完成 ({summary['total_size_mb']:.1f}MB)",
            f"### ✅ V2.1 升级圆满完成（100% 兼容网盘自动同步）\n\n"
            f"- **企业行业覆盖**：**{summary['industry_covered_count']} / {summary['fundamentals_count']}** 只（全主板分页已补齐）\n"
            f"- **指标分片瘦身**：{summary['indicator_shards']} 个半年精简分片 ｜ 最大单文件 **{_m_mb:.2f} MB** (`{_m_nm}`)\n"
            f"- **全库压缩体积**：**{summary['total_size_mb']:.2f} MB** ｜ 体检结果：**PASS**\n\n"
            f"> 👉 激活 V4.1 中枢脚本后，全部 K 线、基本面与 35+ 项历史指标将 100% 无损自动镜像进你的 Google 网盘！",
        )
    return 0


def run_fundamentals_only(vault_dir: Path) -> int:
    ensure_parquet_engine()
    import core_v98 as v98

    vault_dir.mkdir(parents=True, exist_ok=True)
    universe = _fetch_universe_quotes(v98)
    build_or_update_fundamentals(vault_dir, universe, force_deep_refresh=True)
    (vault_dir / ".changed").write_text("1", encoding="utf-8")
    if (vault_dir / "manifest_meta.json").exists():
        _p_ok, _p_sum, _ = verify_vault_integrity(vault_dir, write_report=True)
        _ic = int(_p_sum.get("industry_covered_count") or 0)
        _fc = int(_p_sum.get("fundamentals_count") or 0)
        _cp = round(_ic / max(_fc, 1) * 100.0, 1)
        send_pushplus_alert(
            f"✅ V2.2 全主板行业覆盖补齐完成 ({_ic}/{_fc} · {_cp}%)",
            f"### ✅ 6年量化库 V2.2 全行业三通道补齐完成\n\n"
            f"- **行业覆盖**：**{_ic} / {_fc}** 只（覆盖率 **{_cp}%**）\n"
            f"- **拉取通道**：东财分市场 + 行业板块反查 + 新浪行业兜底（0重复重算K线）\n\n"
            f"> 👉 新版 `stock_fundamentals.parquet` 与 `manifest_meta.json` 已更新，5 分钟内自动增量同步至网盘。",
        )
    if False:
        verify_vault_integrity(vault_dir, write_report=True)
    return 0



# ==============================================================================
# V3.0 全维度 5 大扩展资产表引擎（零破坏现有 kline/indicators 表结构，单文件 <50MB）
# ==============================================================================
def _v30_mark_changed(vault_dir: Path):
    try:
        (vault_dir / ".changed").write_text(bj_now_str() + "\n", encoding="utf-8")
    except Exception:
        pass


def _v30_merge_dedup_parquet(path: Path, new_df: pd.DataFrame, subset_cols: list[str], sort_cols: list[str] | None = None) -> int:
    if new_df is None or new_df.empty:
        return 0
    old_df = read_table_safe(path) if path.is_file() else pd.DataFrame()
    merged = pd.concat([old_df, new_df], ignore_index=True) if (old_df is not None and not old_df.empty) else new_df.copy()
    valid_sub = [c for c in subset_cols if c in merged.columns]
    if valid_sub:
        merged = merged.drop_duplicates(subset=valid_sub, keep="last")
    if sort_cols:
        valid_sort = [c for c in sort_cols if c in merged.columns]
        if valid_sort:
            merged = merged.sort_values(valid_sort).reset_index(drop=True)
    atomic_write_parquet(merged, path)
    return len(merged)


def sync_v30_lhb_tables(vault_dir: Path, backfill_6y: bool = False) -> tuple[int, int]:
    """V3.0 表1: lhb_daily.parquet & lhb_org.parquet（支持6年全历史回补 + 17:45 每日增量）"""
    ensure_parquet_engine()
    sess = _get_session()
    hdr = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
    lhb_path = vault_dir / "lhb_daily.parquet"
    org_path = vault_dir / "lhb_org.parquet"
    need_backfill_lhb = backfill_6y or (not lhb_path.is_file())
    need_backfill_org = backfill_6y or (not org_path.is_file())

    # 1) 龙虎榜主榜
    max_pages_lhb = 95 if need_backfill_lhb else 3
    lhb_rows = []
    for pg in range(1, max_pages_lhb + 1):
        try:
            url = (
                "https://datacenter-web.eastmoney.com/api/data/v1/get"
                f"?sortColumns=TRADE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=500&pageNumber={pg}"
                "&reportName=RPT_DAILYBILLBOARD_DETAILSNEW"
                "&columns=SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,CLOSE_PRICE,CHANGE_RATE,"
                "BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT,BILLBOARD_NET_AMT,TURNOVERRATE,EXPLANATION"
            )
            r = sess.get(url, headers=hdr, timeout=8.0)
            if r.status_code != 200:
                break
            data = (((r.json() or {}).get("result") or {}).get("data")) or []
            if not data:
                break
            stop_early = False
            for x in data:
                dt = str(x.get("TRADE_DATE") or "")[:10]
                if dt < "2021-01-01":
                    stop_early = True
                    continue
                code = str(x.get("SECURITY_CODE") or "").strip()[:6]
                if not is_mainboard_code(code):
                    continue
                lhb_rows.append({
                    "trade_date": dt,
                    "code": code,
                    "name": str(x.get("SECURITY_NAME_ABBR") or "").strip(),
                    "close": _safe_float(x.get("CLOSE_PRICE"), np.nan),
                    "change_pct": _safe_float(x.get("CHANGE_RATE"), np.nan),
                    "buy_amt_wan": round(_safe_float(x.get("BILLBOARD_BUY_AMT"), 0.0) / 10000.0, 2),
                    "sell_amt_wan": round(_safe_float(x.get("BILLBOARD_SELL_AMT"), 0.0) / 10000.0, 2),
                    "net_amt_wan": round(_safe_float(x.get("BILLBOARD_NET_AMT"), 0.0) / 10000.0, 2),
                    "turn_pct": _safe_float(x.get("TURNOVERRATE"), np.nan),
                    "reason": str(x.get("EXPLANATION") or "")[:64],
                })
            if stop_early:
                break
        except Exception:
            break

    n_lhb = _v30_merge_dedup_parquet(lhb_path, pd.DataFrame(lhb_rows), ["trade_date", "code"], ["trade_date", "code"]) if lhb_rows else 0

    # 2) 龙虎榜机构席位明细
    max_pages_org = 75 if need_backfill_org else 3
    org_rows = []
    for pg in range(1, max_pages_org + 1):
        try:
            url = (
                "https://datacenter-web.eastmoney.com/api/data/v1/get"
                f"?sortColumns=TRADE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=500&pageNumber={pg}"
                "&reportName=RPT_ORGANIZATION_TRADE_DETAILS"
                "&columns=SECURITY_CODE,TRADE_DATE,BUY_AMT,SELL_AMT,NET_BUY_AMT"
            )
            r = sess.get(url, headers=hdr, timeout=8.0)
            if r.status_code != 200:
                break
            data = (((r.json() or {}).get("result") or {}).get("data")) or []
            if not data:
                break
            stop_early = False
            for x in data:
                dt = str(x.get("TRADE_DATE") or "")[:10]
                if dt < "2021-01-01":
                    stop_early = True
                    continue
                code = str(x.get("SECURITY_CODE") or "").strip()[:6]
                if not is_mainboard_code(code):
                    continue
                org_rows.append({
                    "trade_date": dt,
                    "code": code,
                    "name": str(x.get("SECURITY_NAME_ABBR") or "").strip(),
                    "org_buy_wan": round(_safe_float(x.get("BUY_AMT"), 0.0) / 10000.0, 2),
                    "org_sell_wan": round(_safe_float(x.get("SELL_AMT"), 0.0) / 10000.0, 2),
                    "org_net_wan": round(_safe_float(x.get("NET_BUY_AMT"), 0.0) / 10000.0, 2),
                    "org_buy_cnt": int(_safe_float(x.get("ORG_BUY_TIMES"), 0)),
                    "org_sell_cnt": int(_safe_float(x.get("ORG_SELL_TIMES"), 0)),
                })
            if stop_early:
                break
        except Exception:
            break

    n_org = _v30_merge_dedup_parquet(org_path, pd.DataFrame(org_rows), ["trade_date", "code"], ["trade_date", "code"]) if org_rows else 0
    if n_lhb > 0 or n_org > 0:
        _v30_mark_changed(vault_dir)
    print(f"🐉 [V3.0 龙虎榜] lhb_daily={n_lhb}行 | lhb_org={n_org}行", flush=True)
    return n_lhb, n_org


def sync_v30_events_and_news(vault_dir: Path, backfill_6y: bool = False, include_events: bool = True) -> tuple[int, int]:
    """V3.0 表2: events_unlock_reduce.parquet (6年解禁/减持/业绩预告) & news_telegraph_daily.parquet (财联社+东财7x24电报)"""
    ensure_parquet_engine()
    sess = _get_session()
    hdr = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
    ev_path = vault_dir / "events_unlock_reduce.parquet"
    nw_path = vault_dir / "news_telegraph_daily.parquet"
    n_ev, n_nw = 0, 0

    if include_events:
        need_bf = backfill_6y or (not ev_path.is_file())
        ev_rows = []
        # A) 限售股解禁
        for pg in range(1, (25 if need_bf else 2) + 1):
            try:
                u = (
                    "https://datacenter-web.eastmoney.com/api/data/v1/get"
                    f"?sortColumns=FREE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=500&pageNumber={pg}"
                    "&reportName=RPT_LIFT_STAGE&columns=SECURITY_CODE,SECURITY_NAME_ABBR,FREE_DATE,FREE_RATIO,LIFT_MARKET_CAP"
                )
                r = sess.get(u, headers=hdr, timeout=8.0)
                arr = (((r.json() or {}).get("result") or {}).get("data")) or []
                if not arr:
                    break
                for x in arr:
                    dt = str(x.get("FREE_DATE") or "")[:10]
                    c = str(x.get("SECURITY_CODE") or "").strip()[:6]
                    if dt < "2021-01-01" or not is_mainboard_code(c):
                        continue
                    ev_rows.append({
                        "trade_date": dt, "code": c, "name": str(x.get("SECURITY_NAME_ABBR") or "").strip(),
                        "event_type": "UNLOCK", "ratio_pct": round(_safe_float(x.get("FREE_RATIO"), 0.0) * 100.0, 2),
                        "amount_wan": round(_safe_float(x.get("LIFT_MARKET_CAP"), 0.0) / 10000.0, 1),
                        "summary": "限售股解禁",
                    })
            except Exception:
                break
        # B) 业绩预告
        for pg in range(1, (25 if need_bf else 2) + 1):
            try:
                u = (
                    "https://datacenter-web.eastmoney.com/api/data/v1/get"
                    f"?sortColumns=NOTICE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=500&pageNumber={pg}"
                    "&reportName=RPT_PUBLIC_OP_NEWPREDICT&columns=SECURITY_CODE,SECURITY_NAME_ABBR,NOTICE_DATE,PREDICT_TYPE,ADD_AMP_LOWER"
                )
                r = sess.get(u, headers=hdr, timeout=8.0)
                arr = (((r.json() or {}).get("result") or {}).get("data")) or []
                if not arr:
                    break
                for x in arr:
                    dt = str(x.get("NOTICE_DATE") or "")[:10]
                    c = str(x.get("SECURITY_CODE") or "").strip()[:6]
                    if dt < "2021-01-01" or not is_mainboard_code(c):
                        continue
                    ev_rows.append({
                        "trade_date": dt, "code": c, "name": str(x.get("SECURITY_NAME_ABBR") or "").strip(),
                        "event_type": "EARNINGS", "ratio_pct": round(_safe_float(x.get("ADD_AMP_LOWER"), 0.0), 2),
                        "amount_wan": 0.0, "summary": str(x.get("PREDICT_TYPE") or "")[:36],
                    })
            except Exception:
                break
        if ev_rows:
            n_ev = _v30_merge_dedup_parquet(ev_path, pd.DataFrame(ev_rows), ["trade_date", "code", "event_type"], ["trade_date", "code"])

    # C) 每日归档财联社 + 东财 7x24 电报
    import re as _re_mod
    today_ymd = bj_now().strftime("%Y-%m-%d")
    nw_rows = []
    _neg_re = _re_mod.compile(r"立案|调查|退市|减持|暴雷|巨亏|预亏|监管函|违约|关税|出口管制|整顿")
    _pos_re = _re_mod.compile(r"预增|回购|增持|中标|重大合同|政策利好|涨价|提价|获批|订单饱满")
    try:
        r = sess.get("https://www.cls.cn/nodeapi/updateTelegraphList?app=CailianpressWeb&os=web&rn=100", headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.cls.cn/"}, timeout=5.0)
        for x in ((((r.json() or {}).get("data") or {}).get("roll_data")) or []):
            title = str(x.get("title") or "").strip()[:80]
            content = str(x.get("content") or x.get("brief") or "").strip()[:280]
            if not (title or content):
                continue
            txt = title + " " + content
            stag = "NEG" if _neg_re.search(txt) else ("POS" if _pos_re.search(txt) else "NEU")
            nw_rows.append({"trade_date": today_ymd, "pub_time": str(x.get("ctime") or ""), "src": "财联社", "title": title or content[:42], "content": content, "sentiment": stag})
    except Exception:
        pass
    try:
        r2 = sess.get("https://np-listapi.eastmoney.com/comm/web/getNewsByColumns?client=web&biz=web_news_col&column=350&order=1&needInteractData=0&page_index=1&page_size=100", headers={"User-Agent": "Mozilla/5.0", "Referer": "https://kuaixun.eastmoney.com/"}, timeout=5.0)
        for x in ((((r2.json() or {}).get("data") or {}).get("list")) or []):
            title = str(x.get("title") or "").strip()[:80]
            content = str(x.get("summary") or "").strip()[:280]
            if not (title or content):
                continue
            txt = title + " " + content
            stag = "NEG" if _neg_re.search(txt) else ("POS" if _pos_re.search(txt) else "NEU")
            nw_rows.append({"trade_date": today_ymd, "pub_time": str(x.get("showTime") or ""), "src": "东财7x24", "title": title or content[:42], "content": content, "sentiment": stag})
    except Exception:
        pass
    if nw_rows:
        n_nw = _v30_merge_dedup_parquet(nw_path, pd.DataFrame(nw_rows), ["trade_date", "src", "title"], ["trade_date", "pub_time"])
    if n_ev > 0 or n_nw > 0:
        _v30_mark_changed(vault_dir)
    print(f"📰 [V3.0 事件与电报] events_unlock_reduce={n_ev}行 | news_telegraph_daily={n_nw}行", flush=True)
    return n_ev, n_nw


def sync_v30_fund_flow_daily(vault_dir: Path, backfill_120d: bool = False, workers: int = 20) -> int:
    """V3.0 表3: fund_flow_daily.parquet（支持近120日回补 + 15:35 每日全主板四档主力资金流永久累积）"""
    ensure_parquet_engine()
    sess = _get_session()
    ff_path = vault_dir / "fund_flow_daily.parquet"
    today_ymd = bj_now().strftime("%Y-%m-%d")
    rows = []

    if backfill_120d or (not ff_path.is_file()):
        meta_df = read_table_safe(vault_dir / "stock_meta.parquet")
        codes = [str(c).strip()[:6] for c in (meta_df["code"].tolist() if (meta_df is not None and not meta_df.empty and "code" in meta_df.columns) else []) if is_mainboard_code(str(c))]
        def _fetch_120d(c: str):
            secid = ("1." if c.startswith("6") else "0.") + c
            out = []
            try:
                u = f"https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=120&klt=101&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57&secid={secid}"
                r = _get_session().get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=5.0)
                kl = (((r.json() or {}).get("data") or {}).get("klines")) or []
                for line in kl:
                    ps = str(line).split(",")
                    if len(ps) >= 7:
                        out.append({
                            "trade_date": ps[0][:10], "code": c,
                            "main_net_wan": np.float32(_safe_float(ps[1], 0.0) / 10000.0),
                            "small_net_wan": np.float32(_safe_float(ps[2], 0.0) / 10000.0),
                            "mid_net_wan": np.float32(_safe_float(ps[3], 0.0) / 10000.0),
                            "big_net_wan": np.float32(_safe_float(ps[4], 0.0) / 10000.0),
                            "super_net_wan": np.float32(_safe_float(ps[5], 0.0) / 10000.0),
                            "main_net_pct": np.float32(_safe_float(ps[6], 0.0)),
                        })
            except Exception:
                pass
            return out
        with ThreadPoolExecutor(max_workers=max(8, min(workers, 24))) as ex:
            for chunk in ex.map(_fetch_120d, codes):
                if chunk:
                    rows.extend(chunk)
    else:
        # 15:35 每日极速批量拉取全主板当日四档资金流
        for pg in range(1, 12):
            try:
                u = (
                    "https://push2.eastmoney.com/api/qt/clist/get"
                    f"?pn={pg}&pz=400&po=1&np=1&fltt=2&invt=2&fid=f62"
                    "&fs=m:0+t:6,m:0+t:13,m:1+t:2&fields=f12,f62,f66,f72,f78,f84,f184"
                )
                r = sess.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=6.0)
                diff = (((r.json() or {}).get("data") or {}).get("diff")) or []
                if not diff:
                    break
                for d in diff:
                    c = str(d.get("f12") or "").strip()[:6]
                    if not is_mainboard_code(c):
                        continue
                    rows.append({
                        "trade_date": today_ymd, "code": c,
                        "main_net_wan": np.float32(_safe_float(d.get("f62"), 0.0) / 10000.0),
                        "super_net_wan": np.float32(_safe_float(d.get("f66"), 0.0) / 10000.0),
                        "big_net_wan": np.float32(_safe_float(d.get("f72"), 0.0) / 10000.0),
                        "mid_net_wan": np.float32(_safe_float(d.get("f78"), 0.0) / 10000.0),
                        "small_net_wan": np.float32(_safe_float(d.get("f84"), 0.0) / 10000.0),
                        "main_net_pct": np.float32(_safe_float(d.get("f184"), 0.0)),
                    })
                if len(diff) < 400:
                    break
            except Exception:
                break

    n_ff = _v30_merge_dedup_parquet(ff_path, pd.DataFrame(rows), ["trade_date", "code"], ["trade_date", "code"]) if rows else 0
    if n_ff > 0:
        _v30_mark_changed(vault_dir)
    print(f"💰 [V3.0 主力资金流] fund_flow_daily={n_ff}行", flush=True)
    return n_ff


def record_v30_auction_0925(vault_dir: Path) -> int:
    """V3.0 表4A: auction_0925_daily.parquet（09:25:20 录制全主板竞价额与五档委比/压单墙）"""
    ensure_parquet_engine()
    sess = _get_session()
    today_ymd = bj_now().strftime("%Y-%m-%d")
    rec_ts = bj_now().strftime("%H:%M:%S")
    # 先拉全主板竞价活跃标的列表
    cands = []
    for pg in range(1, 10):
        try:
            u = (
                "https://push2.eastmoney.com/api/qt/clist/get"
                f"?pn={pg}&pz=400&po=1&np=1&fltt=2&invt=2&fid=f6"
                "&fs=m:0+t:6,m:0+t:13,m:1+t:2&fields=f12,f14,f2,f3,f6,f17,f18"
            )
            r = sess.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=6.0)
            diff = (((r.json() or {}).get("data") or {}).get("diff")) or []
            if not diff:
                break
            for d in diff:
                c = str(d.get("f12") or "").strip()[:6]
                if not is_mainboard_code(c):
                    continue
                cands.append({
                    "code": c, "name": str(d.get("f14") or "").strip(),
                    "open_px": _safe_float(d.get("f17"), _safe_float(d.get("f2"), 0.0)),
                    "prev_close": _safe_float(d.get("f18"), 0.0),
                    "open_pct": _safe_float(d.get("f3"), 0.0),
                    "auction_amt_wan": round(_safe_float(d.get("f6"), 0.0) / 10000.0, 2),
                })
            if len(diff) < 400:
                break
        except Exception:
            break

    # 批量补齐腾讯五档盘口（买1~3 / 卖1~3 / 委比 / 压单墙比）
    tx_ob = {}
    all_codes = [x["code"] for x in cands]
    for i in range(0, len(all_codes), 80):
        grp = all_codes[i:i + 80]
        q_str = ",".join(("sh" if c.startswith("6") else "sz") + c for c in grp)
        try:
            r = sess.get(f"https://qt.gtimg.cn/q={q_str}", timeout=5.0)
            r.encoding = "gbk"
            for line in r.text.splitlines():
                if "~" not in line or '="' not in line:
                    continue
                body = line.split('="', 1)[1].rsplit('"', 1)[0]
                p = body.split("~")
                if len(p) >= 29:
                    c = str(p[2] or "").strip()[:6]
                    b1v, b2v, b3v = _safe_float(p[10], 0), _safe_float(p[12], 0), _safe_float(p[14], 0)
                    a1v, a2v, a3v = _safe_float(p[20], 0), _safe_float(p[22], 0), _safe_float(p[24], 0)
                    bsum = b1v + b2v + b3v
                    asum = a1v + a2v + a3v
                    wb = ((bsum - asum) / (bsum + asum) * 100.0) if (bsum + asum) > 0 else 0.0
                    tx_ob[c] = (
                        _safe_float(p[9], 0), int(b1v), int(b2v), int(b3v),
                        _safe_float(p[19], 0), int(a1v), int(a2v), int(a3v),
                        round(wb, 2), round(asum / max(bsum, 1.0), 2),
                    )
        except Exception:
            pass

    out_rows = []
    for x in cands:
        ob = tx_ob.get(x["code"], (0.0, 0, 0, 0, 0.0, 0, 0, 0, 0.0, 0.0))
        out_rows.append({
            "trade_date": today_ymd, "rec_ts": rec_ts, "code": x["code"], "name": x["name"],
            "prev_close": np.float32(x["prev_close"]), "open_px": np.float32(x["open_px"]),
            "open_pct": np.float32(x["open_pct"]), "auction_amt_wan": np.float32(x["auction_amt_wan"]),
            "bid1_px": np.float32(ob[0]), "bid1_vol": np.int32(ob[1]), "bid2_vol": np.int32(ob[2]), "bid3_vol": np.int32(ob[3]),
            "ask1_px": np.float32(ob[4]), "ask1_vol": np.int32(ob[5]), "ask2_vol": np.int32(ob[6]), "ask3_vol": np.int32(ob[7]),
            "weibi_pct": np.float32(ob[8]), "sell_wall_ratio": np.float32(ob[9]),
        })
    n_auc = _v30_merge_dedup_parquet(vault_dir / "auction_0925_daily.parquet", pd.DataFrame(out_rows), ["trade_date", "code"], ["trade_date", "code"]) if out_rows else 0
    if n_auc > 0:
        _v30_mark_changed(vault_dir)
    print(f"⏰ [V3.0 09:25竞价五档] auction_0925_daily={n_auc}行", flush=True)
    return n_auc


def sync_v30_kline_5m_daily(vault_dir: Path, workers: int = 24) -> int:
    """V3.0 表4B: kline_5m_YYYY.parquet（每日 15:35 追加全主板当日 48 根 5 分钟 K 线，自动控制单文件 <50MB）"""
    ensure_parquet_engine()
    today_ymd = bj_now().strftime("%Y-%m-%d")
    yr = today_ymd[:4]
    meta_df = read_table_safe(vault_dir / "stock_meta.parquet")
    codes = [str(c).strip()[:6] for c in (meta_df["code"].tolist() if (meta_df is not None and not meta_df.empty and "code" in meta_df.columns) else []) if is_mainboard_code(str(c))]
    if not codes:
        return 0

    def _fetch_5m(c: str):
        secid = ("1." if c.startswith("6") else "0.") + c
        out = []
        try:
            u = f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}&klt=5&fqt=1&lmt=48&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57"
            r = _get_session().get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=4.5)
            kl = (((r.json() or {}).get("data") or {}).get("klines")) or []
            for line in kl:
                ps = str(line).split(",")
                if len(ps) >= 7 and ps[0][:10] == today_ymd:
                    out.append({
                        "trade_date": today_ymd, "time_hm": ps[0][11:16], "code": c,
                        "open": np.float32(_safe_float(ps[1], 0.0)), "close": np.float32(_safe_float(ps[2], 0.0)),
                        "high": np.float32(_safe_float(ps[3], 0.0)), "low": np.float32(_safe_float(ps[4], 0.0)),
                        "volume": np.int32(_safe_float(ps[5], 0.0)), "amount": np.float32(_safe_float(ps[6], 0.0) / 10000.0),
                    })
        except Exception:
            pass
        return out

    rows = []
    with ThreadPoolExecutor(max_workers=max(8, min(workers, 24))) as ex:
        for chunk in ex.map(_fetch_5m, codes):
            if chunk:
                rows.extend(chunk)
    if not rows:
        return 0
    # 按半年分片确保单文件 <50MB
    half_tag = "H1" if int(today_ymd[5:7]) <= 6 else "H2"
    target = vault_dir / f"kline_5m_{yr}_{half_tag}.parquet"
    n_5m = _v30_merge_dedup_parquet(target, pd.DataFrame(rows), ["trade_date", "time_hm", "code"], ["trade_date", "code", "time_hm"])
    if n_5m > 0:
        _v30_mark_changed(vault_dir)
    print(f"⏱️ [V3.0 5分钟K线] {target.name}={n_5m}行", flush=True)
    return n_5m


def rebuild_v30_sector_and_zt_ladder(vault_dir: Path) -> tuple[int, int]:
    """V3.0 表5: 补齐缺失主板行业映射 + 生成 6 年每日行业指数 (sector_daily_6y.parquet) 与连板梯队 (zt_ladder_6y.parquet)"""
    ensure_parquet_engine()
    fund_path = vault_dir / "stock_fundamentals.parquet"
    fund_df = read_table_safe(fund_path) if fund_path.is_file() else pd.DataFrame()
    ind_map = {}
    if fund_df is not None and not fund_df.empty and "code" in fund_df.columns:
        ind_col = "industry" if "industry" in fund_df.columns else ("hy_name" if "hy_name" in fund_df.columns else "")
        if ind_col:
            for c, ind in zip(fund_df["code"].astype(str), fund_df[ind_col].fillna("").astype(str)):
                c6 = c.strip()[:6]
                if c6 and ind.strip() and ind.strip() not in ("--", "-", "nan", "None"):
                    ind_map[c6] = ind.strip()

    # 补齐缺失的 ~370 只主板行业映射（东财全主板 f100 一次补全）
    try:
        sess = _get_session()
        filled = 0
        for pg in range(1, 12):
            u = f"https://push2.eastmoney.com/api/qt/clist/get?pn={pg}&pz=400&po=1&np=1&fltt=2&invt=2&fid=f12&fs=m:0+t:6,m:0+t:13,m:1+t:2&fields=f12,f100"
            r = sess.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=6.0)
            diff = (((r.json() or {}).get("data") or {}).get("diff")) or []
            if not diff:
                break
            for d in diff:
                c = str(d.get("f12") or "").strip()[:6]
                ind = str(d.get("f100") or "").strip()
                if is_mainboard_code(c) and ind and ind not in ("--", "-") and (c not in ind_map):
                    ind_map[c] = ind
                    filled += 1
            if len(diff) < 400:
                break
        if filled > 0 and fund_df is not None and not fund_df.empty and "industry" in fund_df.columns:
            fund_df["industry"] = fund_df.apply(lambda row: ind_map.get(str(row["code"]).strip()[:6], row["industry"]) if (not str(row["industry"] or "").strip() or str(row["industry"]) in ("--", "-", "nan")) else row["industry"], axis=1)
            atomic_write_parquet(fund_df, fund_path)
            print(f"🏷️ [V3.0 行业补齐] 新增补全 {filled} 只主板行业映射，总覆盖 {len(ind_map)} 只", flush=True)
    except Exception:
        pass

    # 基于现有 6 年 kline_*.parquet 零网络高速生成 sector_daily_6y 与 zt_ladder_6y
    kl_files = sorted(vault_dir.glob("kline_*.parquet"))
    kl_files = [p for p in kl_files if not p.name.startswith("kline_5m_")]
    if not kl_files:
        return 0, 0

    dfs = []
    for p in kl_files:
        d = read_table_safe(p, columns=["date", "code", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "amount", "is_st_day"])
        if d is not None and not d.empty:
            if "is_st_day" in d.columns:
                d = d[~d["is_st_day"].fillna(False)].copy()
            d = d.rename(columns={"date": "trade_date", "open_qfq": "open", "high_qfq": "high", "low_qfq": "low", "close_qfq": "close"})
        if d is not None and not d.empty:
            dfs.append(d)
    if not dfs:
        return 0, 0
    full = pd.concat(dfs, ignore_index=True)
    full["trade_date"] = full["trade_date"].astype(str).str.slice(0, 10)
    full["code"] = full["code"].astype(str).str.slice(0, 6)
    full = full.sort_values(["code", "trade_date"]).reset_index(drop=True)
    full["prev_close"] = full.groupby("code")["close"].shift(1)
    full["pct"] = (full["close"] / full["prev_close"] - 1.0) * 100.0
    full["high_pct"] = (full["high"] / full["prev_close"] - 1.0) * 100.0
    full = full[full["prev_close"].notna() & (full["prev_close"] > 0)].copy()

    # 涨停 / 炸板 / 跌停 / 连板高度计算
    full["is_zt"] = full["pct"] >= 9.75
    full["is_bomb"] = (full["high_pct"] >= 9.75) & (~full["is_zt"])
    full["is_dt"] = full["pct"] <= -9.75
    full["is_up"] = full["pct"] > 0.0
    full["is_dn"] = full["pct"] < 0.0

    # 连板天数向量化计算
    zt_int = full["is_zt"].astype(int)
    grp_break = (zt_int == 0) | (full["code"] != full["code"].shift(1))
    streak_grp = grp_break.cumsum()
    full["lb_days"] = zt_int.groupby(streak_grp).cumsum()
    full["prev_lb"] = full.groupby("code")["lb_days"].shift(1).fillna(0).astype(int)

    # 1) zt_ladder_6y.parquet
    zt_g = full.groupby("trade_date", sort=True)
    lad_df = pd.DataFrame({
        "trade_date": zt_g.size().index,
        "total_stocks": zt_g.size().values.astype(np.int32),
        "zt_cnt": zt_g["is_zt"].sum().values.astype(np.int32),
        "first_zt_cnt": zt_g["lb_days"].apply(lambda s: int((s == 1).sum())).values.astype(np.int32),
        "lianban_2_cnt": zt_g["lb_days"].apply(lambda s: int((s == 2).sum())).values.astype(np.int32),
        "lianban_3p_cnt": zt_g["lb_days"].apply(lambda s: int((s >= 3).sum())).values.astype(np.int32),
        "max_board": zt_g["lb_days"].max().values.astype(np.int32),
        "bomb_cnt": zt_g["is_bomb"].sum().values.astype(np.int32),
        "dt_cnt": zt_g["is_dt"].sum().values.astype(np.int32),
        "up_cnt": zt_g["is_up"].sum().values.astype(np.int32),
        "down_cnt": zt_g["is_dn"].sum().values.astype(np.int32),
    })
    denom_bomb = (lad_df["zt_cnt"] + lad_df["bomb_cnt"]).replace(0, np.nan)
    lad_df["bomb_rate_pct"] = (lad_df["bomb_cnt"] / denom_bomb * 100.0).fillna(0.0).round(2).astype(np.float32)
    lad_df["up_ratio_pct"] = (lad_df["up_cnt"] / lad_df["total_stocks"].replace(0, np.nan) * 100.0).fillna(0.0).round(2).astype(np.float32)
    prev_first = lad_df["first_zt_cnt"].shift(1).replace(0, np.nan)
    lad_df["promote_1to2_pct"] = (lad_df["lianban_2_cnt"] / prev_first * 100.0).fillna(0.0).clip(0, 100).round(2).astype(np.float32)
    atomic_write_parquet(lad_df, vault_dir / "zt_ladder_6y.parquet")

    # 2) sector_daily_6y.parquet
    full["industry"] = full["code"].map(ind_map).fillna("")
    sec_sub = full[full["industry"] != ""].copy()
    sec_df = pd.DataFrame()
    if not sec_sub.empty:
        sg = sec_sub.groupby(["trade_date", "industry"], sort=True)
        sec_df = sg.agg(
            stock_cnt=("code", "count"),
            avg_pct=("pct", "mean"),
            med_pct=("pct", "median"),
            up_ratio=("is_up", "mean"),
            zt_cnt=("is_zt", "sum"),
            total_amt_yi=("amount", lambda s: float(s.sum()) / 1e8),
        ).reset_index()
        sec_df["avg_pct"] = sec_df["avg_pct"].round(3).astype(np.float32)
        sec_df["med_pct"] = sec_df["med_pct"].round(3).astype(np.float32)
        sec_df["up_ratio"] = (sec_df["up_ratio"] * 100.0).round(2).astype(np.float32)
        sec_df["zt_cnt"] = sec_df["zt_cnt"].astype(np.int32)
        sec_df["total_amt_yi"] = sec_df["total_amt_yi"].round(2).astype(np.float32)
        sec_df["rank_pct"] = (sec_df.groupby("trade_date")["avg_pct"].rank(ascending=False, pct=True) * 100.0).round(2).astype(np.float32)
        atomic_write_parquet(sec_df, vault_dir / "sector_daily_6y.parquet")

    _v30_mark_changed(vault_dir)
    print(f"📊 [V3.0 行业与梯队] sector_daily_6y={len(sec_df)}行 | zt_ladder_6y={len(lad_df)}行", flush=True)
    return len(sec_df), len(lad_df)


def run_v30_auction_0925(vault_dir: Path) -> int:
    record_v30_auction_0925(vault_dir)
    verify_vault_integrity(vault_dir, write_report=True)
    return 0


def run_v30_daily_1535(vault_dir: Path, workers: int = 28) -> int:
    rc = run_incremental_update(vault_dir, workers=workers, build_indicators=True)
    sync_v30_fund_flow_daily(vault_dir, backfill_120d=False, workers=workers)
    sync_v30_kline_5m_daily(vault_dir, workers=workers)
    sync_v30_events_and_news(vault_dir, backfill_6y=False, include_events=False)
    rebuild_v30_sector_and_zt_ladder(vault_dir)
    verify_vault_integrity(vault_dir, write_report=True)
    return rc


def run_v30_lhb_events_1745(vault_dir: Path) -> int:
    sync_v30_lhb_tables(vault_dir, backfill_6y=False)
    sync_v30_events_and_news(vault_dir, backfill_6y=False, include_events=True)
    verify_vault_integrity(vault_dir, write_report=True)
    return 0


def run_v30_backfill_all(vault_dir: Path, workers: int = 24) -> int:
    """一次性回补 V3.0 全部 5 张扩展表（6年龙虎榜/机构 + 6年解禁预告 + 120日资金流 + 6年行业与连板梯队 + 当日电报）"""
    sync_v30_lhb_tables(vault_dir, backfill_6y=True)
    sync_v30_events_and_news(vault_dir, backfill_6y=True, include_events=True)
    sync_v30_fund_flow_daily(vault_dir, backfill_120d=True, workers=workers)
    rebuild_v30_sector_and_zt_ladder(vault_dir)
    passed, _, report = verify_vault_integrity(vault_dir, write_report=True)
    print(report, flush=True)
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V3.0 全维度6年真实量化数据库引擎")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--build", action="store_true", help="全量冷启动建库 (2019-06 ~ 最新，含K线/基本面/35+项指标)")
    parser.add_argument("--update", action="store_true", help="盘后增量保鲜更新 + 自动除权校准 + 当年指标增量")
    parser.add_argument("--fundamentals-only", action="store_true", help="仅刷新企业行业/概念/财务基本面库")
    parser.add_argument("--verify", action="store_true", help="仅执行四重真实性体检")
    parser.add_argument("--auction-0925", action="store_true", help="V3.0 09:25:20 录制全主板竞价与五档委比/压单墙")
    parser.add_argument("--daily-1535", action="store_true", help="V3.0 15:35 日线+指标+资金流+5m线+电报+行业梯队")
    parser.add_argument("--lhb-events-1745", action="store_true", help="V3.0 17:45 龙虎榜+机构+解禁减持+电报")
    parser.add_argument("--backfill-v30", action="store_true", help="V3.0 一次性回补6年龙虎榜/解禁/120日资金流/6年行业与梯队")
    parser.add_argument("--skip-indicators", action="store_true", help="跳过预计算指标分片")
    parser.add_argument("--workers", type=int, default=28)
    parser.add_argument("--max-stocks", type=int, default=0, help="调试用股票数上限，0=全主板")
    args = parser.parse_args()

    vdir = Path(args.vault_dir)
    if args.verify:
        ensure_parquet_engine()
        passed, _, report = verify_vault_integrity(vdir, write_report=True)
        print(report, flush=True)
        return 0 if passed else 1
    if args.auction_0925:
        return run_v30_auction_0925(vdir)
    if args.daily_1535:
        return run_v30_daily_1535(vdir, workers=args.workers)
    if args.lhb_events_1745:
        return run_v30_lhb_events_1745(vdir)
    if args.backfill_v30:
        return run_v30_backfill_all(vdir, workers=args.workers)
    if args.fundamentals_only:
        return run_fundamentals_only(vdir)
    if args.build:
        return run_full_build(vdir, workers=args.workers, max_stocks=args.max_stocks, build_indicators=(not args.skip_indicators))
    if args.update:
        return run_incremental_update(vdir, workers=args.workers, build_indicators=(not args.skip_indicators))

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
