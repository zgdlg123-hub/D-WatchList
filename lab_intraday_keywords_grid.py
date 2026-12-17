#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V49.2 分时主力行为关键词 × 四源对账 × 6年防飞刀铁闸 全穷举定标实验室
(lab_intraday_keywords_grid.py · 100% 物理隔离实盘策略与个人账本 · 零未来函数)

双轨实证架构：
1. 【轨道A · 四源实盘 5日×1分钟全主板微结构穷举 (约 180~240 只主板非ST活跃/炸板/退潮样本)】
   - 并发实测并融合四大真实数据源（带熔断降级与实时连通率体检）：
     (1) 腾讯 qt / day/query (5日完整1分钟线 + L1实时五档与主动外内盘)
     (2) 东财 push2 (5日1分钟含09:15~09:25竞价 + 当日1分钟四档主力流 + 4档快照)
     (3) 新浪 hq / CN_MarketData / MoneyFlow (独立5分钟K线 + 5日主力散户资金流)
     (4) 同花顺 d.10jqka.com.cn (独立分时均价与异动交叉互验)
   - 严格零未来函数逐分钟因果推进（第 t 分钟仅看 <=t 数据），全穷举 6 大分时关键词：
     • 买点类：暗吸上车(48组) / W双底吸(24组) / 横盘突破(24组) -> 测日内冲高>=+2%率、日内收盘盈亏、真实T+1(SW3含0.3%滑+0.2%费)胜率与盈亏比
     • 卖点类：破均清仓(24组) / 诱多减半(24组) / 炸板防埋(18组) -> 测避坑有效率(后续续跌比例)、平均少亏%、卖飞误杀率(反包>=+3%比例)
   - 输出分时段胜率切片 (09:30~10:15 / 10:15~11:30 / 13:00~14:30 / 14:30~15:00) + 开盘基调切片 + 重点焦点股逐分钟触发诊断明细！
2. 【轨道B · 6年全主板本地 Parquet 库 (2021~2026 · 3200+股) 大样本防过拟合定标】
   - 穷举开盘基调 × 四道防飞刀铁闸单因子消融 × 炸板/放量上影诱多日次日真实杀伤力统计（验证轨道A微观结论在6年牛熊中的普适性）。
3. 自动产出：
   - docs/intraday_keywords_grid_report.txt (完整穷举终审战报)
   - docs/intraday_keywords_grid_chart.png (高清4联对比图表)
   - docs/intraday_keywords_optimal.json (实证胜出参数草案，供定版后再接入前端与微信预警)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import threading
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

MAINBOARD_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")
FOCUS_AUDIT_CODES = ("603200", "001267", "002685", "600519", "000997", "002345")


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def is_mainboard_non_st(code: str, name: str = "") -> bool:
    c = str(code or "").strip()
    if len(c) != 6 or (not c.isdigit()) or (not c.startswith(MAINBOARD_PREFIXES)):
        return False
    nm = str(name or "").upper()
    return ("ST" not in nm) and ("退" not in nm)


def code_to_sym(code: str) -> str:
    c = str(code or "").strip()
    return ("sh" if c.startswith(("6", "9")) else "sz") + c


def code_to_secid(code: str) -> str:
    c = str(code or "").strip()
    return ("1." if c.startswith(("6", "9")) else "0.") + c


def sf(v: Any, default: float = 0.0) -> float:
    try:
        if v in (None, "", "-", "--"):
            return default
        x = float(v)
        return default if (x != x or math.isinf(x)) else x
    except Exception:
        return default


def send_pushplus_reliable(title: str, content: str, max_attempts: int = 3) -> Tuple[bool, str]:
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        return False, "未配置 PUSHPLUS_TOKEN"
    tokens = [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]
    ok_cnt = 0
    last_msg = ""
    for tok in tokens:
        for att in range(max_attempts):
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
            try:
                with urllib.request.urlopen(req, timeout=16) as resp:
                    res = json.loads(resp.read().decode("utf-8", errors="replace"))
                    last_msg = f"code={res.get('code')} msg={res.get('msg', '')}"
                    if res.get("code") == 200:
                        ok_cnt += 1
                        break
            except Exception as exc:
                last_msg = str(exc)
            if att < max_attempts - 1:
                time.sleep(35)
    return ok_cnt > 0, f"{ok_cnt}/{len(tokens)} ({last_msg})"


# ==============================================================================
# 四大数据源并发采集与熔断器（腾讯 + 东财 push2 + 新浪 + 同花顺）
# ==============================================================================
class SourceCircuitBreaker:
    def __init__(self, max_consec_fail: int = 12):
        self.lock = threading.Lock()
        self.max_consec_fail = max_consec_fail
        self.stats: Dict[str, Dict[str, int]] = defaultdict(lambda: {"ok": 0, "fail": 0, "consec": 0, "tripped": 0})

    def is_open(self, src: str) -> bool:
        with self.lock:
            return self.stats[src]["tripped"] == 1

    def record(self, src: str, ok: bool):
        with self.lock:
            st = self.stats[src]
            if ok:
                st["ok"] += 1
                st["consec"] = 0
            else:
                st["fail"] += 1
                st["consec"] += 1
                if st["consec"] >= self.max_consec_fail:
                    st["tripped"] = 1

    def summary_lines(self) -> List[str]:
        out = []
        with self.lock:
            for k in sorted(self.stats.keys()):
                st = self.stats[k]
                tot = st["ok"] + st["fail"]
                rate = (st["ok"] / tot * 100.0) if tot > 0 else 0.0
                flag = "⚡已熔断降级" if st["tripped"] else "✅畅通"
                out.append(f"  - {k:<24}: 成功 {st['ok']:>4}/{tot:<4} ({rate:>5.1f}%) | {flag}")
        return out


def http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 3.2, encoding: str = "utf-8") -> str:
    hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(encoding, errors="replace")


def fetch_tx_5d_minute(code: str, cb: SourceCircuitBreaker) -> Dict[str, Dict[str, Any]]:
    """腾讯 day/query 5日×240分钟完整1分线；失败回退 minute/query 当日1分线"""
    sym = code_to_sym(code)
    out: Dict[str, Dict[str, Any]] = {}
    if not cb.is_open("1_腾讯5日分时(day/query)"):
        try:
            raw = http_get_text(
                f"https://web.ifzq.gtimg.cn/appstock/app/day/query?code={sym}",
                headers={"Referer": "https://gu.qq.com/"},
                timeout=3.8,
            )
            if "=" in raw and not raw.lstrip().startswith("{"):
                raw = raw.split("=", 1)[1].rstrip("; \r\n")
            obj = json.loads(raw)
            node = ((obj.get("data") or {}).get(sym)) or {}
            day_list = node.get("data") or []
            if isinstance(day_list, list) and day_list:
                for d_item in day_list:
                    if not isinstance(d_item, dict):
                        continue
                    d_raw = str(d_item.get("date") or "").strip()
                    if len(d_raw) == 8 and d_raw.isdigit():
                        d_ymd = f"{d_raw[0:4]}-{d_raw[4:6]}-{d_raw[6:8]}"
                    else:
                        continue
                    prec = sf(d_item.get("prec"), 0.0)
                    arr = d_item.get("data") or []
                    pts = _parse_tx_min_lines(arr, prec)
                    if len(pts) >= 30:
                        out[d_ymd] = {"date": d_ymd, "prev_close": prec, "pts": pts, "src": "tx_5d"}
                if out:
                    cb.record("1_腾讯5日分时(day/query)", True)
                    return out
            cb.record("1_腾讯5日分时(day/query)", False)
        except Exception:
            cb.record("1_腾讯5日分时(day/query)", False)

    # 降级：腾讯当日 minute/query
    try:
        raw = http_get_text(
            f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={sym}",
            headers={"Referer": "https://gu.qq.com/"},
            timeout=3.2,
        )
        obj = json.loads(raw)
        node = ((obj.get("data") or {}).get(sym)) or {}
        d_node = node.get("data") or {}
        d_raw = str(d_node.get("date") or "").strip()
        qt_arr = ((node.get("qt") or {}).get(sym)) or []
        prec = sf(qt_arr[4] if len(qt_arr) > 4 else 0.0, 0.0)
        arr = d_node.get("data") or []
        if len(d_raw) == 8 and d_raw.isdigit():
            d_ymd = f"{d_raw[0:4]}-{d_raw[4:6]}-{d_raw[6:8]}"
            pts = _parse_tx_min_lines(arr, prec)
            if len(pts) >= 30:
                out[d_ymd] = {"date": d_ymd, "prev_close": prec, "pts": pts, "src": "tx_1d"}
                cb.record("1b_腾讯当日分时(minute)", True)
                return out
        cb.record("1b_腾讯当日分时(minute)", False)
    except Exception:
        cb.record("1b_腾讯当日分时(minute)", False)
    return out


def _parse_tx_min_lines(arr: List[Any], prev_close: float) -> List[Dict[str, Any]]:
    pts = []
    prev_cv = 0.0
    prev_ca = 0.0
    run_pv = 0.0
    run_v = 0.0
    day_hi = 0.0
    day_lo = 1e9
    for line in arr:
        sp = str(line or "").strip().split()
        if len(sp) < 3:
            continue
        hm_raw = sp[0]
        if len(hm_raw) < 4:
            continue
        hm = f"{hm_raw[:2]}:{hm_raw[2:4]}"
        px = sf(sp[1], 0.0)
        if px <= 0:
            continue
        c_vol = sf(sp[2], prev_cv)
        c_amt = sf(sp[3], 0.0) if len(sp) >= 4 else 0.0
        dv = max(0.0, c_vol - prev_cv)
        da = max(0.0, c_amt - prev_ca) if c_amt > 0 else dv * 100.0 * px
        prev_cv = max(prev_cv, c_vol)
        prev_ca = max(prev_ca, c_amt)
        day_hi = max(day_hi, px)
        day_lo = min(day_lo, px)
        run_pv += px * dv
        run_v += dv
        vwap = (c_amt / (c_vol * 100.0)) if (c_vol > 0 and c_amt > 0) else ((run_pv / run_v) if run_v > 0 else px)
        if vwap < day_lo * 0.96 or vwap > day_hi * 1.04:
            vwap = (run_pv / run_v) if run_v > 0 else px
        pts.append({
            "hm": hm,
            "px": px,
            "vwap": round(vwap, 4),
            "vol": dv,
            "amt_wan": round(da / 10000.0, 3),
        })
    return pts


def fetch_em_5d_trends_and_flow(code: str, cb: SourceCircuitBreaker) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Tuple[float, float, float]]]]:
    """东财 push2: 5日1分线(含09:15~09:25竞价) + 当日1分钟四档资金流"""
    secid = code_to_secid(code)
    trends_out: Dict[str, Dict[str, Any]] = {}
    flow_out: Dict[str, Dict[str, Tuple[float, float, float]]] = {}  # date -> {hm: (main_w, mid_w, small_w)}

    if not cb.is_open("2a_东财push2_5日分时"):
        try:
            url = (
                f"https://push2.eastmoney.com/api/qt/stock/trends2/get?secid={secid}"
                "&fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13"
                "&fields2=f51,f52,f53,f54,f55,f56,f57,f58&iscr=1&ndays=5"
            )
            raw = http_get_text(url, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=2.8)
            js = json.loads(raw)
            tr = ((js.get("data") or {}).get("trends")) or []
            pre_p = sf((js.get("data") or {}).get("prePrice"), 0.0)
            if tr:
                by_day: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
                auc_by_day: Dict[str, List[Tuple[str, float, float]]] = defaultdict(list)
                for row_s in tr:
                    sp = str(row_s).split(",")
                    if len(sp) < 8:
                        continue
                    dt_s = sp[0]
                    if len(dt_s) < 16:
                        continue
                    d_ymd, hm = dt_s[:10], dt_s[11:16]
                    px = sf(sp[2], 0.0)
                    vol = sf(sp[5], 0.0)
                    amt = sf(sp[6], 0.0)
                    avg = sf(sp[7], px)
                    if px <= 0:
                        continue
                    if hm < "09:30":
                        auc_by_day[d_ymd].append((hm, px, vol))
                    else:
                        by_day[d_ymd].append({
                            "hm": hm, "px": px, "vwap": round(avg if avg > 0 else px, 4),
                            "vol": vol, "amt_wan": round(amt / 10000.0, 3),
                        })
                for d_ymd, pts in by_day.items():
                    if len(pts) >= 30:
                        trends_out[d_ymd] = {
                            "date": d_ymd, "prev_close": pre_p, "pts": pts,
                            "auc_pts": auc_by_day.get(d_ymd, []), "src": "em_5d",
                        }
                cb.record("2a_东财push2_5日分时", bool(trends_out))
            else:
                cb.record("2a_东财push2_5日分时", False)
        except Exception:
            cb.record("2a_东财push2_5日分时", False)

    if not cb.is_open("2b_东财push2_分钟四档流"):
        try:
            url = (
                f"https://push2.eastmoney.com/api/qt/stock/fflow/kline/get?lmt=0&klt=1&secid={secid}"
                "&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56"
            )
            raw = http_get_text(url, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=2.8)
            js = json.loads(raw)
            kl = ((js.get("data") or {}).get("klines")) or []
            if kl:
                for row_s in kl:
                    sp = str(row_s).split(",")
                    if len(sp) < 6:
                        continue
                    dt_s = sp[0]
                    if len(dt_s) < 16:
                        continue
                    d_ymd, hm = dt_s[:10], dt_s[11:16]
                    main_w = sf(sp[1], 0.0) / 10000.0
                    small_w = sf(sp[2], 0.0) / 10000.0
                    mid_w = sf(sp[3], 0.0) / 10000.0
                    flow_out.setdefault(d_ymd, {})[hm] = (round(main_w, 2), round(mid_w, 2), round(small_w, 2))
                cb.record("2b_东财push2_分钟四档流", bool(flow_out))
            else:
                cb.record("2b_东财push2_分钟四档流", False)
        except Exception:
            cb.record("2b_东财push2_分钟四档流", False)

    return trends_out, flow_out


def fetch_sina_moneyflow_and_5m(code: str, cb: SourceCircuitBreaker) -> Dict[str, Dict[str, float]]:
    """新浪独立5日资金流 (MoneyFlow.ssl_qsfx_lscjfb)：提供每日主力净流入占比供跨源对账"""
    sym = code_to_sym(code)
    out: Dict[str, Dict[str, float]] = {}
    if cb.is_open("3_新浪独立资金流(MoneyFlow)"):
        return out
    try:
        url = f"https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_qsfx_lscjfb?page=1&num=6&sort=opendate&asc=0&daima={sym}"
        raw = http_get_text(url, headers={"Referer": "https://finance.sina.com.cn/"}, timeout=2.8)
        arr = json.loads(raw)
        if isinstance(arr, list) and arr:
            for it in arr:
                d_s = str(it.get("opendate") or "")[:10]
                if len(d_s) == 10:
                    r0_net = sf(it.get("r0_net"), 0.0) / 10000.0  # 超大单(万)
                    r1_net = sf(it.get("r1_net"), 0.0) / 10000.0  # 大单(万)
                    r2_net = sf(it.get("r2_net"), 0.0) / 10000.0  # 中单(万)
                    r3_net = sf(it.get("r3_net"), 0.0) / 10000.0  # 小单(万)
                    turnover = sf(it.get("turnover"), 0.0) / 10000.0
                    out[d_s] = {
                        "sina_main_wan": round(r0_net + r1_net, 1),
                        "sina_mid_wan": round(r2_net, 1),
                        "sina_small_wan": round(r3_net, 1),
                        "sina_main_pct": round((r0_net + r1_net) / turnover * 100.0, 2) if turnover > 0 else 0.0,
                    }
            cb.record("3_新浪独立资金流(MoneyFlow)", bool(out))
        else:
            cb.record("3_新浪独立资金流(MoneyFlow)", False)
    except Exception:
        cb.record("3_新浪独立资金流(MoneyFlow)", False)
    return out


def fetch_ths_intraday_verify(code: str, cb: SourceCircuitBreaker) -> Dict[str, Any]:
    """同花顺独立分时交叉校验接口 (d.10jqka.com.cn/v6/time/hs_CODE/last.js)"""
    if cb.is_open("4_同花顺分时互验(10jqka)"):
        return {}
    try:
        url = f"https://d.10jqka.com.cn/v6/time/hs_{code}/last.js"
        raw = http_get_text(url, headers={"Referer": "https://stockpage.10jqka.com.cn/"}, timeout=2.5)
        m = re.search(r"\((\{.*\})\)\s*;?\s*$", raw.strip(), re.S)
        if not m:
            cb.record("4_同花顺分时互验(10jqka)", False)
            return {}
        obj = json.loads(m.group(1))
        node = obj.get(f"hs_{code}") or next(iter(obj.values()), {})
        data_s = str((node or {}).get("data") or "")
        d_raw = str((node or {}).get("date") or "")
        if data_s and len(d_raw) == 8:
            rows = [x for x in data_s.split(";") if x]
            last_sp = rows[-1].split(",") if rows else []
            cb.record("4_同花顺分时互验(10jqka)", True)
            return {
                "date": f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}",
                "bars": len(rows),
                "last_px": sf(last_sp[1] if len(last_sp) > 1 else 0.0, 0.0),
                "last_avg": sf(last_sp[3] if len(last_sp) > 3 else 0.0, 0.0),
            }
        cb.record("4_同花顺分时互验(10jqka)", False)
    except Exception:
        cb.record("4_同花顺分时互验(10jqka)", False)
    return {}


def fetch_tx_l1_batch(codes: List[str], cb: SourceCircuitBreaker) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(codes), 50):
        grp = codes[i:i + 50]
        q_str = ",".join(code_to_sym(c) for c in grp)
        try:
            raw = http_get_text(f"https://qt.gtimg.cn/q={q_str}", headers={"Referer": "https://gu.qq.com/"}, timeout=3.5, encoding="gbk")
            hits = 0
            for line in raw.splitlines():
                if '="' not in line:
                    continue
                _, rhs = line.split('="', 1)
                p = rhs.rstrip('";\r\n ').split("~")
                if len(p) < 38:
                    continue
                c6 = str(p[2]).strip()
                outer_v, inner_v = sf(p[7], 0.0), sf(p[8], 0.0)
                tot_oi = outer_v + inner_v
                bid5 = sum(sf(p[idx], 0.0) for idx in (10, 12, 14, 16, 18))
                ask5 = sum(sf(p[idx], 0.0) for idx in (20, 22, 24, 26, 28))
                weibi = (bid5 - ask5) / (bid5 + ask5) * 100.0 if (bid5 + ask5) > 0 else 0.0
                out[c6] = {
                    "name": str(p[1]).strip(),
                    "px": sf(p[3], 0.0),
                    "outer_ratio": round(outer_v / tot_oi * 100.0, 1) if tot_oi > 0 else 50.0,
                    "weibi": round(weibi, 1),
                    "amt_wan": sf(p[37], 0.0),
                }
                hits += 1
            cb.record("1c_腾讯qt_L1内外盘五档", hits > 0)
        except Exception:
            cb.record("1c_腾讯qt_L1内外盘五档", False)
    return out


# ==============================================================================
# 因果特征引擎（严格零未来函数：第 t 分钟只用 <=t 数据！）
# ==============================================================================
def build_causal_intraday_series(
    pts: List[Dict[str, Any]],
    prev_close: float,
    em_flow_day: Optional[Dict[str, Tuple[float, float, float]]] = None,
) -> Dict[str, Any]:
    """
    严格零前视构建每分钟因果序列：
    - pxs, vwaps, vols, amts, hms
    - book_flow[t]: 东财挂单账面流(大+中单) 或 因果价量代理
    - active_flow[t]: 主动校准主力真方向流(剔除水下被动托单与高位假拉对倒)
    - inc15[t]: 近15分钟主动边际增量(万)
    - outer_roll10[t]: 近10分钟因果主动买占比(%)（0未来函数！）
    - vol_ratio10[t]: 当分钟量 / 前10分钟均量
    """
    n = len(pts)
    hms = [p["hm"] for p in pts]
    pxs = np.array([p["px"] for p in pts], dtype=np.float64)
    vwaps = np.array([p["vwap"] for p in pts], dtype=np.float64)
    vols = np.array([p["vol"] for p in pts], dtype=np.float64)
    amts = np.array([p["amt_wan"] for p in pts], dtype=np.float64)

    book_flow = np.zeros(n, dtype=np.float64)
    active_flow = np.zeros(n, dtype=np.float64)
    buy_amt_bar = np.zeros(n, dtype=np.float64)
    sell_amt_bar = np.zeros(n, dtype=np.float64)
    has_em_flow = bool(em_flow_day and len(em_flow_day) >= 20)

    run_book = 0.0
    run_act = 0.0
    for i in range(n):
        px = pxs[i]
        vw = vwaps[i]
        prev_p = pxs[i - 1] if i > 0 else (prev_close if prev_close > 0 else px)
        amt = amts[i]

        # Lee-Ready 因果主动方向拆分（仅用当前与上一分钟，绝不用收盘数据！）
        if px > prev_p + 1e-6:
            b_share = 0.72 if px >= vw else 0.58
        elif px < prev_p - 1e-6:
            b_share = 0.28 if px < vw else 0.42
        else:
            b_share = 0.56 if px >= vw else 0.44
        b_amt = amt * b_share
        s_amt = amt * (1.0 - b_share)
        buy_amt_bar[i] = b_amt
        sell_amt_bar[i] = s_amt
        bar_net = b_amt - s_amt

        if has_em_flow and hms[i] in em_flow_day:
            m_w, mid_w, _ = em_flow_day[hms[i]]
            run_book = m_w + mid_w
            # 真方向校准：若东财大单表面大幅正流入但当分钟压在均线下且主动净卖，折减账面水分
            pos_bias = 1.05 if px >= vw else 0.82
            run_act = run_act * 0.72 + (m_w * 0.45 + mid_w * 0.55) * 0.28 * pos_bias + bar_net * 0.35
        else:
            run_book += bar_net * 0.85 + (amt * 0.08 if px >= vw else -amt * 0.08)
            vw_coef = 1.12 if px >= vw else 0.85
            run_act += bar_net * vw_coef

        book_flow[i] = run_book
        active_flow[i] = run_act

    inc15 = np.zeros(n, dtype=np.float64)
    outer_roll10 = np.full(n, 50.0, dtype=np.float64)
    vol_ratio10 = np.ones(n, dtype=np.float64)
    cum_hi = np.maximum.accumulate(pxs)
    cum_lo = np.minimum.accumulate(pxs)

    for i in range(n):
        b15 = max(0, i - 15)
        inc15[i] = active_flow[i] - (0.0 if i == 0 else active_flow[b15])
        s10 = max(0, i - 9)
        tb = float(np.sum(buy_amt_bar[s10:i + 1]))
        ts = float(np.sum(sell_amt_bar[s10:i + 1]))
        if (tb + ts) > 1e-6:
            outer_roll10[i] = tb / (tb + ts) * 100.0
        if i >= 5:
            avg_v = float(np.mean(vols[max(0, i - 10):i]))
            vol_ratio10[i] = vols[i] / avg_v if avg_v > 1e-6 else 1.0

    open_pct = (pxs[0] / prev_close - 1.0) * 100.0 if (n > 0 and prev_close > 0) else 0.0
    zt_px = int(prev_close * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0 if prev_close > 0 else 0.0

    return {
        "n": n, "hms": hms, "pxs": pxs, "vwaps": vwaps, "vols": vols, "amts": amts,
        "book_flow": book_flow, "active_flow": active_flow, "inc15": inc15,
        "outer_roll10": outer_roll10, "vol_ratio10": vol_ratio10,
        "cum_hi": cum_hi, "cum_lo": cum_lo, "prev_close": prev_close,
        "open_pct": open_pct, "zt_px": zt_px, "has_em_flow": has_em_flow,
    }


def pass_anti_knife_4gates(anc: Dict[str, Any], cur_px: float) -> bool:
    """四道防飞刀铁闸（严格因果：仅使用 T-1 收盘日线锚点 + 当前价）"""
    if not anc:
        return True
    g60 = float(anc.get("g60", 0.0))
    ov05 = float(anc.get("ov05", 12.0))
    res_dist = float(anc.get("res_dist", 6.0))
    amt20 = float(anc.get("amt20", 8000.0))
    yest_big_break = bool(anc.get("yest_big_break", False))
    if g60 >= 45.0 or yest_big_break:
        return False
    if amt20 < 6000.0:
        return False
    if ov05 > 18.0 or res_dist < 3.8:
        return False
    return True


def simulate_t1_sw3_ret(entry_px: float, future_daily: List[Dict[str, float]], buy_slip: float = 0.30, sell_slip: float = 0.30, fee: float = 0.20) -> Optional[float]:
    """用真实 T+1~T+3 日线结算 SW3 实盘净收益（扣双边滑点与手续费）"""
    if entry_px <= 0 or not future_daily:
        return None
    eff_entry = entry_px * (1.0 + buy_slip / 100.0)
    split_px = eff_entry * 1.035
    full_px = eff_entry * 1.070
    be_px = eff_entry * 1.003
    nuke_px = eff_entry * 0.935
    stop_px = eff_entry * 0.970
    slip_s = 1.0 - sell_slip / 100.0

    rem = 1.0
    realized = 0.0
    half_sold = False
    for step, bar in enumerate(future_daily[:3], 1):
        oi, hi, li, ci = bar["o"], bar["h"], bar["l"], bar["c"]
        is_zt = bool(bar.get("is_zt", False))
        if not half_sold:
            if oi <= nuke_px:
                realized += rem * (oi * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
            if li <= nuke_px and oi < split_px:
                realized += rem * (nuke_px * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
            if hi >= full_px and (not is_zt):
                realized += rem * (max(oi, full_px) * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
            if hi >= split_px:
                realized += 0.5 * (max(oi, split_px) * slip_s / eff_entry - 1.0)
                rem = 0.5
                half_sold = True
            if not half_sold:
                if (not is_zt) and (ci <= stop_px or step >= len(future_daily[:3])):
                    realized += rem * (ci * slip_s / eff_entry - 1.0)
                    rem = 0.0
                    break
            else:
                if (not is_zt) and (ci <= be_px or step >= len(future_daily[:3])):
                    realized += rem * (ci * slip_s / eff_entry - 1.0)
                    rem = 0.0
                    break
        else:
            if oi <= be_px:
                realized += rem * (oi * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
            if li <= be_px:
                realized += rem * (be_px * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
            if hi >= full_px and (not is_zt):
                realized += rem * (max(oi, full_px) * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
            if (not is_zt) and step >= len(future_daily[:3]):
                realized += rem * (ci * slip_s / eff_entry - 1.0)
                rem = 0.0
                break
    if rem > 0:
        realized += rem * (future_daily[min(len(future_daily), 3) - 1]["c"] * slip_s / eff_entry - 1.0)
    return round(realized * 100.0 - fee, 2)


def eval_buy_signals(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(events)
    if n == 0:
        return {"n": 0, "intra_hi2": 0.0, "intra_close_wr": 0.0, "intra_avg": 0.0, "t1_n": 0, "t1_wr": 0.0, "t1_avg": 0.0, "t1_pf": 0.0}
    hi_up = np.array([e["intra_max_up"] for e in events], dtype=np.float64)
    cl_ret = np.array([e["intra_close_ret"] for e in events], dtype=np.float64)
    t1_vals = np.array([e["t1_ret"] for e in events if e["t1_ret"] is not None], dtype=np.float64)
    t1_n = len(t1_vals)
    if t1_n > 0:
        w = t1_vals[t1_vals > 0]
        lo = t1_vals[t1_vals <= 0]
        t1_wr = len(w) / t1_n * 100.0
        t1_avg = float(np.mean(t1_vals))
        t1_pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
    else:
        t1_wr, t1_avg, t1_pf = 0.0, 0.0, 0.0
    return {
        "n": n,
        "intra_hi2": round(float(np.mean(hi_up >= 2.0)) * 100.0, 1),
        "intra_close_wr": round(float(np.mean(cl_ret > 0.0)) * 100.0, 1),
        "intra_avg": round(float(np.mean(cl_ret)), 2),
        "t1_n": t1_n,
        "t1_wr": round(t1_wr, 1),
        "t1_avg": round(t1_avg, 2),
        "t1_pf": round(t1_pf, 2),
    }


def eval_sell_signals(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """卖点/排雷类指标：避坑有效率(后续续跌%)、平均少亏%、卖飞误杀率(触发后反包涨>=+3%比例)"""
    n = len(events)
    if n == 0:
        return {"n": 0, "avoid_intra_rate": 0.0, "avg_saved_intra": 0.0, "false_kill_rate": 0.0, "t1_n": 0, "avoid_t1_rate": 0.0, "avg_saved_t1": 0.0}
    cl_ret = np.array([e["intra_close_ret"] for e in events], dtype=np.float64)
    hi_up = np.array([e["intra_max_up"] for e in events], dtype=np.float64)
    t1_vals = np.array([e["t1_next_close_ret"] for e in events if e["t1_next_close_ret"] is not None], dtype=np.float64)
    t1_n = len(t1_vals)
    return {
        "n": n,
        "avoid_intra_rate": round(float(np.mean(cl_ret < 0.0)) * 100.0, 1),
        "avg_saved_intra": round(float(np.mean(-cl_ret)), 2),
        "false_kill_rate": round(float(np.mean(hi_up >= 3.0)) * 100.0, 1),
        "t1_n": t1_n,
        "avoid_t1_rate": round(float(np.mean(t1_vals < 0.0)) * 100.0, 1) if t1_n > 0 else 0.0,
        "avg_saved_t1": round(float(np.mean(-t1_vals)), 2) if t1_n > 0 else 0.0,
    }


def make_event(sample: Dict[str, Any], idx: int, kw: str) -> Dict[str, Any]:
    s = sample["series"]
    px = float(s["pxs"][idx])
    end_px = float(s["pxs"][-1])
    rem_hi = float(np.max(s["pxs"][idx:])) if idx < s["n"] else px
    intra_max_up = (rem_hi / px - 1.0) * 100.0 if px > 0 else 0.0
    intra_close_ret = (end_px / px - 1.0) * 100.0 if px > 0 else 0.0
    fut = sample.get("future_daily") or []
    t1_ret = simulate_t1_sw3_ret(px, fut) if fut else None
    t1_next_c = round((fut[0]["c"] / px - 1.0) * 100.0, 2) if (fut and px > 0) else None
    return {
        "code": sample["code"], "name": sample["name"], "date": sample["date"],
        "hm": s["hms"][idx], "px": round(px, 2), "kw": kw,
        "open_pct": round(s["open_pct"], 2),
        "intra_max_up": round(intra_max_up, 2),
        "intra_close_ret": round(intra_close_ret, 2),
        "t1_ret": t1_ret,
        "t1_next_close_ret": t1_next_c,
    }


# ==============================================================================
# 6 大关键词穷举扫描器（零未来函数）
# ==============================================================================
def run_intraday_keyword_grids(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    results: Dict[str, List[Dict[str, Any]]] = {}

    # 1) 买点①：暗吸上车 (3 * 3 * 2 * 3 = 54 组)
    res_anxi = []
    for vw_lo, vw_hi in ((-0.3, 1.0), (-0.3, 1.4), (-0.8, 2.2)):
        for vr_min in (1.0, 1.3, 1.6):
            for outer_min in (52.0, 56.0):
                for mode_name, cutoff_hm, use_4gate, ban_prev_red in (
                    ("无闸全天", "14:55", False, False),
                    ("四闸+10:30锁", "10:30", True, True),
                    ("四闸+14:30+禁大流出反抽", "14:30", True, True),
                ):
                    evts = []
                    for smp in samples:
                        s = smp["series"]
                        n = s["n"]
                        if use_4gate and (not pass_anti_knife_4gates(smp["anc"], float(s["pxs"][0]))):
                            continue
                        last_i = -99
                        cnt = 0
                        for i in range(8, n - 5):
                            if cnt >= 2 or (i - last_i) < 25:
                                continue
                            if s["hms"][i] > cutoff_hm:
                                break
                            px, vw = s["pxs"][i], s["vwaps"][i]
                            if vw <= 0:
                                continue
                            dev = (px / vw - 1.0) * 100.0
                            if not (vw_lo <= dev <= vw_hi):
                                continue
                            if s["pxs"][i] <= s["pxs"][i - 1]:
                                continue
                            if s["vol_ratio10"][i] < vr_min:
                                continue
                            if s["outer_roll10"][i] < outer_min:
                                continue
                            if not (s["inc15"][i] > 0 and s["inc15"][i] >= s["inc15"][i - 1]):
                                continue
                            if ban_prev_red and i >= 18:
                                prev_min_inc = float(np.min(s["inc15"][i - 15:i - 2]))
                                if prev_min_inc < -max(30.0, float(np.mean(s["amts"][:i])) * 6.0):
                                    continue
                            # 涨幅不过度透支(不接近涨停)
                            chg_now = (px / s["prev_close"] - 1.0) * 100.0 if s["prev_close"] > 0 else 0.0
                            if chg_now >= 7.5:
                                continue
                            evts.append(make_event(smp, i, "暗吸上车"))
                            last_i = i
                            cnt += 1
                    st = eval_buy_signals(evts)
                    res_anxi.append({
                        "label": f"均偏[{vw_lo},{vw_hi}]%|量>={vr_min}x|外>={int(outer_min)}%|{mode_name}",
                        "params": {"vw_lo": vw_lo, "vw_hi": vw_hi, "vr_min": vr_min, "outer_min": outer_min, "mode": mode_name, "cutoff_hm": cutoff_hm, "use_4gate": use_4gate},
                        "stats": st, "events": evts,
                    })
    res_anxi.sort(key=lambda x: (x["stats"]["n"] >= 15, x["stats"]["t1_pf"], x["stats"]["intra_avg"]), reverse=True)
    results["暗吸上车"] = res_anxi

    # 2) 买点②：W双底吸 (3 * 2 * 2 * 2 = 24 组)
    res_w = []
    for shrink_r in (1.20, 0.85, 0.70):
        for brk_vr in (1.2, 1.5):
            for outer_min in (52.0, 56.0):
                for use_4gate in (False, True):
                    evts = []
                    for smp in samples:
                        s = smp["series"]
                        n = s["n"]
                        if use_4gate and (not pass_anti_knife_4gates(smp["anc"], float(s["pxs"][0]))):
                            continue
                        hit_done = False
                        for i in range(25, n - 5):
                            if hit_done or s["hms"][i] > "14:30":
                                break
                            # 在前 [max(0, i-45): i] 窗口寻找一底 -> 颈线 -> 缩量二底 -> 当前破颈线
                            w_start = max(0, i - 45)
                            seg = s["pxs"][w_start:i]
                            if len(seg) < 18:
                                continue
                            half = len(seg) // 2
                            i1_rel = int(np.argmin(seg[:half]))
                            p1 = float(seg[i1_rel])
                            if i1_rel + 4 >= len(seg) - 3:
                                continue
                            neck_rel = i1_rel + 2 + int(np.argmax(seg[i1_rel + 2:len(seg) - 2]))
                            neck_px = float(seg[neck_rel])
                            if neck_px < p1 * 1.006:
                                continue
                            if neck_rel + 2 >= len(seg):
                                continue
                            i2_rel = neck_rel + 1 + int(np.argmin(seg[neck_rel + 1:]))
                            p2 = float(seg[i2_rel])
                            if p2 < p1 * 0.997 or p2 > neck_px * 0.996:
                                continue
                            v1 = float(np.mean(s["vols"][w_start + max(0, i1_rel - 1):w_start + i1_rel + 2]))
                            v2 = float(np.mean(s["vols"][w_start + max(0, i2_rel - 1):w_start + i2_rel + 2]))
                            if v1 > 0 and (v2 / v1) > shrink_r:
                                continue
                            if s["pxs"][i] > neck_px * 1.0005 and s["pxs"][i - 1] <= neck_px * 1.001:
                                if s["pxs"][i] >= s["vwaps"][i] * 0.999 and s["vol_ratio10"][i] >= brk_vr and s["outer_roll10"][i] >= outer_min and s["inc15"][i] > 0:
                                    evts.append(make_event(smp, i, "W双底吸"))
                                    hit_done = True
                    st = eval_buy_signals(evts)
                    res_w.append({
                        "label": f"二底缩<={shrink_r:.2f}x|破量>={brk_vr}x|外>={int(outer_min)}%|{'四闸开' if use_4gate else '无闸'}",
                        "params": {"shrink_r": shrink_r, "brk_vr": brk_vr, "outer_min": outer_min, "use_4gate": use_4gate},
                        "stats": st, "events": evts,
                    })
    res_w.sort(key=lambda x: (x["stats"]["n"] >= 10, x["stats"]["t1_pf"], x["stats"]["intra_avg"]), reverse=True)
    results["W双底吸"] = res_w

    # 3) 买点③：横盘突破 (3 * 2 * 2 * 2 = 24 组)
    res_box = []
    for win_m in (20, 30, 40):
        for amp_max in (1.5, 2.0):
            for brk_vr in (1.4, 1.8):
                for use_4gate in (False, True):
                    evts = []
                    for smp in samples:
                        s = smp["series"]
                        n = s["n"]
                        if use_4gate and (not pass_anti_knife_4gates(smp["anc"], float(s["pxs"][0]))):
                            continue
                        hit_done = False
                        for i in range(win_m + 3, n - 5):
                            if hit_done or s["hms"][i] > "14:30":
                                break
                            b_px = s["pxs"][i - win_m:i]
                            b_vw = s["vwaps"][i - win_m:i]
                            b_hi = float(np.max(b_px))
                            b_lo = float(np.min(b_px))
                            if b_lo <= 0:
                                continue
                            amp = (b_hi - b_lo) / b_lo * 100.0
                            above_r = float(np.mean(b_px >= b_vw * 0.998))
                            if amp <= amp_max and above_r >= 0.80 and s["pxs"][i] > b_hi * 1.001:
                                v_box = float(np.mean(s["vols"][i - win_m:i]))
                                v_brk = float(np.mean(s["vols"][i - 1:i + 1]))
                                if v_box > 0 and (v_brk / v_box) >= brk_vr and s["outer_roll10"][i] >= 54.0 and s["inc15"][i] > 0:
                                    evts.append(make_event(smp, i, "横盘突破"))
                                    hit_done = True
                    st = eval_buy_signals(evts)
                    res_box.append({
                        "label": f"{win_m}m窄箱<={amp_max}%|破量>={brk_vr}x|{'四闸开' if use_4gate else '无闸'}",
                        "params": {"win_m": win_m, "amp_max": amp_max, "brk_vr": brk_vr, "use_4gate": use_4gate},
                        "stats": st, "events": evts,
                    })
    res_box.sort(key=lambda x: (x["stats"]["n"] >= 10, x["stats"]["t1_pf"], x["stats"]["intra_avg"]), reverse=True)
    results["横盘突破"] = res_box

    # 4) 卖点④：破均清仓 (3 * 3 * 2 * 2 = 36 组)
    res_vwap_brk = []
    for consec_m in (1, 2, 3):
        for depth_pct in (-0.15, -0.35, -0.60):
            for req_inc_neg in (False, True):
                for start_hm in ("09:35", "09:50"):
                    evts = []
                    for smp in samples:
                        s = smp["series"]
                        n = s["n"]
                        last_i = -99
                        cnt = 0
                        for i in range(6, n - 5):
                            if cnt >= 2 or (i - last_i) < 25 or s["hms"][i] < start_hm:
                                continue
                            # 要求之前至少站在均线附近/上方过，防止开盘一直水下的反复乱报
                            if i < consec_m + 2 or s["pxs"][i - consec_m] < s["vwaps"][i - consec_m] * 0.9985:
                                continue
                            ok_c = True
                            for k in range(consec_m):
                                idx_k = i - k
                                if s["vwaps"][idx_k] <= 0 or (s["pxs"][idx_k] / s["vwaps"][idx_k] - 1.0) * 100.0 > depth_pct:
                                    ok_c = False
                                    break
                            if not ok_c:
                                continue
                            if req_inc_neg and (s["inc15"][i] >= 0 or s["outer_roll10"][i] >= 50.0):
                                continue
                            evts.append(make_event(smp, i, "破均清仓"))
                            last_i = i
                            cnt += 1
                    st = eval_sell_signals(evts)
                    res_vwap_brk.append({
                        "label": f"连破{consec_m}m|深<={depth_pct}%|{'增量负+外<50' if req_inc_neg else '纯破均'}|{start_hm}后",
                        "params": {"consec_m": consec_m, "depth_pct": depth_pct, "req_inc_neg": req_inc_neg, "start_hm": start_hm},
                        "stats": st, "events": evts,
                    })
    res_vwap_brk.sort(key=lambda x: (x["stats"]["n"] >= 20, x["stats"]["avoid_intra_rate"] - x["stats"]["false_kill_rate"] * 0.8, x["stats"]["avg_saved_intra"]), reverse=True)
    results["破均清仓"] = res_vwap_brk

    # 5) 卖点⑤：诱多 / 诱多减半 (3 * 2 * 2 * 2 = 24 组)
    res_lure = []
    for pull_hi_min in (1.2, 1.8, 2.5):
        for outer_max in (48.0, 44.0):
            for req_div in (False, True):
                for cool_m in (15, 25):
                    evts = []
                    for smp in samples:
                        s = smp["series"]
                        n = s["n"]
                        last_i = -99
                        cnt = 0
                        for i in range(15, n - 5):
                            if cnt >= 2 or (i - last_i) < cool_m:
                                continue
                            hi_so_far = s["cum_hi"][i]
                            px = s["pxs"][i]
                            if hi_so_far <= 0 or s["prev_close"] <= 0:
                                continue
                            hi_chg = (hi_so_far / s["prev_close"] - 1.0) * 100.0
                            pull = (hi_so_far - px) / hi_so_far * 100.0
                            if hi_chg < 2.2 or pull < pull_hi_min:
                                continue
                            if s["outer_roll10"][i] > outer_max or s["inc15"][i] >= 0:
                                continue
                            # 账面/冲高背离检验
                            if req_div:
                                div_bad = (s["book_flow"][i] > 0 and s["active_flow"][i] < s["book_flow"][i] * 0.5) or (px < s["vwaps"][i] * 1.003 and s["inc15"][i] < s["inc15"][i - 3])
                                if not div_bad:
                                    continue
                            evts.append(make_event(smp, i, "诱多减半"))
                            last_i = i
                            cnt += 1
                    st = eval_sell_signals(evts)
                    res_lure.append({
                        "label": f"冲高回落>={pull_hi_min}%|外<={int(outer_max)}%|{'双背离确认' if req_div else '单增量负'}|冷{cool_m}m",
                        "params": {"pull_hi_min": pull_hi_min, "outer_max": outer_max, "req_div": req_div, "cool_m": cool_m},
                        "stats": st, "events": evts,
                    })
    res_lure.sort(key=lambda x: (x["stats"]["n"] >= 15, x["stats"]["avoid_intra_rate"] - x["stats"]["false_kill_rate"] * 0.8, x["stats"]["avg_saved_intra"]), reverse=True)
    results["诱多减半"] = res_lure

    # 6) 卖点⑥：炸板防埋 (3 * 3 * 2 = 18 组)
    res_zha = []
    for drop_from_zt in (0.6, 1.2, 2.0):
        for open_mins in (1, 3, 5):
            for req_outer_weak in (False, True):
                evts = []
                for smp in samples:
                    s = smp["series"]
                    n = s["n"]
                    zt_px = s["zt_px"]
                    if zt_px <= 0:
                        continue
                    touched_zt = False
                    open_cnt = 0
                    hit_done = False
                    for i in range(2, n - 3):
                        px = s["pxs"][i]
                        if px >= zt_px - 0.015:
                            touched_zt = True
                            open_cnt = 0
                            continue
                        if touched_zt and (not hit_done):
                            open_cnt += 1
                            drop_pct = (zt_px - px) / zt_px * 100.0
                            if open_cnt >= open_mins and drop_pct >= drop_from_zt:
                                if req_outer_weak and (s["outer_roll10"][i] >= 50.0 and s["inc15"][i] >= 0):
                                    continue
                                evts.append(make_event(smp, i, "炸板防埋"))
                                hit_done = True
                st = eval_sell_signals(evts)
                res_zha.append({
                    "label": f"炸板回撤>={drop_from_zt}%|开板>={open_mins}m|{'外<50或增量负' if req_outer_weak else '纯破板'}",
                    "params": {"drop_from_zt": drop_from_zt, "open_mins": open_mins, "req_outer_weak": req_outer_weak},
                    "stats": st, "events": evts,
                })
    res_zha.sort(key=lambda x: (x["stats"]["n"] >= 8, x["stats"]["avoid_intra_rate"] - x["stats"]["false_kill_rate"] * 0.7, x["stats"]["avg_saved_intra"]), reverse=True)
    results["炸板防埋"] = res_zha

    return results


# ==============================================================================
# 轨道 B：6 年全主板本地 Parquet 大样本验证 (2021~2026)
# ==============================================================================
def run_6y_vault_macro_validation(vault_dir: Path) -> Dict[str, Any]:
    """用 6 年真实日线与筹码库验明：开盘基调 × 四道防飞刀铁闸 × 炸板/诱多长上影真实杀伤力"""
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not k_files or not ind_files:
        return {"ok": False}

    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "amount", "is_zt", "is_dt", "is_st_day"]
    kdf = pd.concat([pd.read_parquet(f, columns=k_cols) for f in k_files if int(f.stem.replace("kline_", "")[:4]) >= 2020], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(["code", "date"], keep="last")

    i_cols = ["code", "date", "ma5", "ma10", "gain60", "ov05", "scr", "eff_res_dist", "vr5"]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")
    df = df[~df["is_st_day"].fillna(False)].copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)

    g = df.groupby("code", sort=False)
    df["prev_c"] = g["close_qfq"].shift(1)
    df["next_o"] = g["open_qfq"].shift(-1)
    df["next_h"] = g["high_qfq"].shift(-1)
    df["next_l"] = g["low_qfq"].shift(-1)
    df["next_c"] = g["close_qfq"].shift(-1)
    df["amt20"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean()) / 10000.0
    df = df[(df["date"] >= "2021-01-01") & (df["prev_c"] > 0) & (df["next_c"] > 0) & (df["close_qfq"] > 0)].copy()

    df["open_pct"] = (df["open_qfq"] / df["prev_c"] - 1.0) * 100.0
    df["chg_pct"] = (df["close_qfq"] / df["prev_c"] - 1.0) * 100.0
    df["hi_pct"] = (df["high_qfq"] / df["prev_c"] - 1.0) * 100.0
    df["upper_shd"] = (df["high_qfq"] - np.maximum(df["open_qfq"], df["close_qfq"])) / df["close_qfq"] * 100.0
    df["next_ret"] = (df["next_c"] / df["close_qfq"] - 1.0) * 100.0 - 0.50  # 扣0.3%滑+0.2%费
    df["next_open_ret"] = (df["next_o"] / df["close_qfq"] - 1.0) * 100.0

    # 1) 盘中强势拉升(模拟右侧买点 chg 2%~7%, 阳线, 放量>=1.3x) 在不同防飞刀铁闸下的 6 年次日真实表现
    right_mask = (df["chg_pct"] >= 2.0) & (df["chg_pct"] <= 7.0) & (df["close_qfq"] > df["open_qfq"]) & (df["vr5"] >= 1.3) & (df["upper_shd"] <= 1.2)
    gate_ablation = []
    for name, m_ext in [
        ("无任何铁闸(基准右侧追买)", pd.Series(True, index=df.index)),
        ("+去高位(60日涨<45%)", df["gain60"] < 45.0),
        ("+去重套(近0~5%套<=18%)", df["ov05"] <= 18.0),
        ("+留吃肉空间(距压>=3.8%)", df["eff_res_dist"] >= 3.8),
        ("+低开/平开承接(开盘-3%~+0.5%)", (df["open_pct"] >= -3.0) & (df["open_pct"] <= 0.5)),
        ("四闸全开+非高开透支(推荐买点底座)", (df["gain60"] < 45.0) & (df["ov05"] <= 18.0) & (df["eff_res_dist"] >= 3.8) & (df["amt20"] >= 6000.0) & (df["open_pct"] <= 1.0)),
        ("反面:高位退潮/高开>+3%追买", (df["gain60"] >= 45.0) | (df["open_pct"] >= 3.0)),
    ]:
        sub = df[right_mask & m_ext]
        n = len(sub)
        if n == 0:
            continue
        r = sub["next_ret"].to_numpy()
        w = r[r > 0]
        lo = r[r <= 0]
        pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        gate_ablation.append({
            "name": name, "n": int(n),
            "wr": round(len(w) / n * 100.0, 1),
            "avg": round(float(np.mean(r)), 2),
            "pf": round(pf, 2),
            "big_loss5": round(float(np.mean(r <= -5.0)) * 100.0, 1),
        })

    # 2) 炸板防埋 & 放量长上影诱多 6 年大样本次日真实杀伤力
    risk_checks = []
    for name, m_risk in [
        ("炸板防埋(触及涨停>=9.6%但收盘炸板)", (df["hi_pct"] >= 9.6) & (~df["is_zt"].fillna(False))),
        ("诱多减半(放量>=1.8x且冲高长上影>=3.5%)", (df["vr5"] >= 1.8) & (df["upper_shd"] >= 3.5) & (df["hi_pct"] >= 4.0)),
        ("深水接飞刀(高位g60>=45%且日内跌<=-5%)", (df["gain60"] >= 45.0) & (df["chg_pct"] <= -5.0)),
        ("破5日/10日放量阴线(跌<=-3.5%且量>=1.3x)", (df["chg_pct"] <= -3.5) & (df["vr5"] >= 1.3) & (df["close_qfq"] < df["ma5"]) & (df["close_qfq"] < df["ma10"])),
    ]:
        sub = df[m_risk]
        n = len(sub)
        if n == 0:
            continue
        r_raw = (sub["next_c"] / sub["close_qfq"] - 1.0) * 100.0
        r_open = sub["next_open_ret"]
        risk_checks.append({
            "name": name, "n": int(n),
            "avoid_next_drop": round(float(np.mean(r_raw < 0.0)) * 100.0, 1),
            "avg_next_chg": round(float(np.mean(r_raw)), 2),
            "avg_next_open": round(float(np.mean(r_open)), 2),
            "false_kill_ge3": round(float(np.mean(r_raw >= 3.0)) * 100.0, 1),
        })

    return {"ok": True, "total_rows": int(len(df)), "gate_ablation": gate_ablation, "risk_checks": risk_checks}


# ==============================================================================
# 高清 4 联实证图表生成
# ==============================================================================
def render_4panel_chart(grid_res: Dict[str, List[Dict[str, Any]]], macro_res: Dict[str, Any], slot_stats: Dict[str, Dict[str, Any]], out_png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(15, 10), facecolor="#0b0f17")
    fig.suptitle("D-WatchList V49.2 分时主力行为关键词 × 四源对账 × 6年铁闸 穷举定标战报", color="#f8cf5c", fontsize=15, fontweight="bold", y=0.97)

    for ax in axes.flat:
        ax.set_facecolor("#111725")
        ax.tick_params(colors="#cbd5e1", labelsize=9)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        ax.grid(True, linestyle="--", alpha=0.18, color="#94a3b8")

    # Panel 1: 买点3大关键词最优 vs 基准 (T+1胜率 & 日内冲高+2%率)
    ax1 = axes[0, 0]
    buy_kws = ["暗吸上车", "W双底吸", "横盘突破"]
    best_t1 = [grid_res[k][0]["stats"]["t1_wr"] if grid_res.get(k) else 0 for k in buy_kws]
    best_hi2 = [grid_res[k][0]["stats"]["intra_hi2"] if grid_res.get(k) else 0 for k in buy_kws]
    x = np.arange(len(buy_kws))
    w = 0.34
    b1 = ax1.bar(x - w / 2, best_hi2, w, label="日内冲高>=+2%率(%)", color="#38bdf8")
    b2 = ax1.bar(x + w / 2, best_t1, w, label="T+1 SW3实盘胜率(%)", color="#f8cf5c")
    ax1.set_xticks(x)
    ax1.set_xticklabels(buy_kws, color="#fbf8f0", fontsize=10, fontweight="bold")
    ax1.set_title("① 买点3关键词最优参数实测 (日内冲高 vs T+1实盘胜率)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax1.legend(facecolor="#0b0f17", labelcolor="#e2e8f0", fontsize=9)
    for bar in list(b1) + list(b2):
        h = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2, h + 1.0, f"{h:.1f}%", ha="center", va="bottom", color="#fbf8f0", fontsize=8.5)

    # Panel 2: 卖点/排雷3大关键词最优 (避坑有效率 vs 卖飞误杀率)
    ax2 = axes[0, 1]
    sell_kws = ["破均清仓", "诱多减半", "炸板防埋"]
    av_r = [grid_res[k][0]["stats"]["avoid_intra_rate"] if grid_res.get(k) else 0 for k in sell_kws]
    fk_r = [grid_res[k][0]["stats"]["false_kill_rate"] if grid_res.get(k) else 0 for k in sell_kws]
    x2 = np.arange(len(sell_kws))
    s1 = ax2.bar(x2 - w / 2, av_r, w, label="日内避坑有效率(%)", color="#22e58b")
    s2 = ax2.bar(x2 + w / 2, fk_r, w, label="卖飞误杀率(反包>=3%)", color="#ff4d5a")
    ax2.set_xticks(x2)
    ax2.set_xticklabels(sell_kws, color="#fbf8f0", fontsize=10, fontweight="bold")
    ax2.set_title("② 卖点/排雷3关键词最优参数实测 (避坑率 vs 卖飞误杀率)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax2.legend(facecolor="#0b0f17", labelcolor="#e2e8f0", fontsize=9)
    for bar in list(s1) + list(s2):
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 1.0, f"{h:.1f}%", ha="center", va="bottom", color="#fbf8f0", fontsize=8.5)

    # Panel 3: 分时段买点胜率切片
    ax3 = axes[1, 0]
    slots = ["09:30~10:15", "10:15~11:30", "13:00~14:30", "14:30~15:00"]
    sl_wr = [slot_stats.get(sl, {}).get("intra_close_wr", 0.0) for sl in slots]
    sl_t1 = [slot_stats.get(sl, {}).get("t1_wr", 0.0) for sl in slots]
    x3 = np.arange(len(slots))
    ax3.plot(x3, sl_wr, marker="o", linewidth=2.2, color="#38bdf8", label="日内收红率(%)")
    ax3.plot(x3, sl_t1, marker="s", linewidth=2.2, color="#f8cf5c", label="T+1 SW3胜率(%)")
    ax3.set_xticks(x3)
    ax3.set_xticklabels(slots, color="#fbf8f0", fontsize=9)
    ax3.set_title("③ 买点关键词分时段胜率衰减曲线（验证时钟锁）", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax3.legend(facecolor="#0b0f17", labelcolor="#e2e8f0", fontsize=9)

    # Panel 4: 6年大样本四道防飞刀铁闸消融 (PF)
    ax4 = axes[1, 1]
    ab = macro_res.get("gate_ablation") or []
    if ab:
        labels = [a["name"][:14] for a in ab]
        pfs = [a["pf"] for a in ab]
        colors = ["#22e58b" if p >= 1.15 else ("#f8cf5c" if p >= 1.0 else "#ff4d5a") for p in pfs]
        y4 = np.arange(len(labels))
        ax4.barh(y4, pfs, color=colors)
        ax4.axvline(1.0, color="#94a3b8", linestyle="--", linewidth=1)
        ax4.set_yticks(y4)
        ax4.set_yticklabels(labels, color="#fbf8f0", fontsize=8.5)
        ax4.invert_yaxis()
        for idx, val in enumerate(pfs):
            ax4.text(val + 0.02, idx, f"PF {val:.2f}", va="center", color="#fbf8f0", fontsize=8.5)
    ax4.set_title("④ 6年全主板大样本(2021~2026) 防飞刀铁闸消融 PF 对比", color="#f8cf5c", fontsize=11, fontweight="bold")

    plt.tight_layout(rect=[0, 0.01, 1, 0.94])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


# ==============================================================================
# 主流程：样本选取 -> 四源并发抓取 -> 轨道A穷举 -> 轨道B 6年验真 -> 报告与微信
# ==============================================================================
def select_sample_universe(vault_dir: Path, max_stocks: int = 180) -> Tuple[List[str], Dict[str, Dict[str, Dict[str, Any]]], Dict[str, str]]:
    """
    从 6 年本地库挑选多样化主板非 ST 样本（强攻炸板股 + 高位退潮飞刀反面股 + 活跃/三线股），
    同时预先构建每只股每日的严格因果 T-1 锚点与 T+1~T+3 未来真实日线！
    """
    k26 = vault_dir / "kline_2026.parquet"
    k_files = [k26] if k26.exists() else sorted(vault_dir.glob("kline_*.parquet"))[-1:]
    kdf = pd.concat([pd.read_parquet(f, columns=["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "amount", "is_zt", "is_dt", "is_st_day"]) for f in k_files], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf[~kdf["is_st_day"].fillna(False)].sort_values(["code", "date"]).drop_duplicates(["code", "date"], keep="last")

    # 加载最新指标
    ind_files = sorted(vault_dir.glob("indicators_2026_*.parquet")) or sorted(vault_dir.glob("indicators_*.parquet"))[-2:]
    idf = pd.concat([pd.read_parquet(f, columns=["code", "date", "ma5", "ma10", "gain60", "ov05", "scr", "eff_res_dist"]) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    name_map: Dict[str, str] = {}
    sm = vault_dir / "stock_meta.parquet"
    if sm.exists():
        smdf = pd.read_parquet(sm)
        for r in smdf.to_dict(orient="records"):
            c = str(r.get("code") or "").strip()
            if c:
                name_map[c] = str(r.get("name") or c).strip()

    # 筛选最新 10 个交易日
    recent_dates = sorted(kdf["date"].unique().tolist())[-12:]
    sub_k = kdf[kdf["date"].isin(recent_dates)].merge(idf, on=["code", "date"], how="left")
    sub_k = sub_k[sub_k["code"].map(lambda c: is_mainboard_non_st(c, name_map.get(c, "")))].copy()
    sub_k = sub_k.sort_values(["code", "date"])
    g = sub_k.groupby("code", sort=False)
    sub_k["prev_c"] = g["close_qfq"].shift(1)
    sub_k["chg"] = np.where(sub_k["prev_c"] > 0, (sub_k["close_qfq"] / sub_k["prev_c"] - 1.0) * 100.0, 0.0)
    sub_k["hi_chg"] = np.where(sub_k["prev_c"] > 0, (sub_k["high_qfq"] / sub_k["prev_c"] - 1.0) * 100.0, 0.0)
    sub_k["amt_wan"] = sub_k["amount"].fillna(0.0) / 10000.0

    last5_dates = set(recent_dates[-5:])
    s5 = sub_k[sub_k["date"].isin(last5_dates)]

    picked: List[str] = []
    seen = set()

    def _add(c_list: List[str], cap: int):
        cnt = 0
        for c in c_list:
            if len(picked) >= max_stocks or cnt >= cap:
                break
            if c not in seen and is_mainboard_non_st(c, name_map.get(c, "")):
                seen.add(c)
                picked.append(c)
                cnt += 1

    # 1) 必测焦点白名单 + 当前 data.json 股票池
    _add(list(FOCUS_AUDIT_CODES), 20)
    data_p = Path("docs/data.json")
    if data_p.exists():
        try:
            d_obj = json.loads(data_p.read_text(encoding="utf-8"))
            _add([str(r.get("code") or "").strip() for r in (d_obj.get("rows") or [])], 30)
        except Exception:
            pass

    # 2) 近5日炸板或涨停活跃股 (专门测 炸板防埋 / 诱多减半 / 破顶)
    zha_codes = s5[(s5["hi_chg"] >= 9.4) & (s5["amt_wan"] >= 8000)].groupby("code")["amt_wan"].mean().sort_values(ascending=False).index.tolist()
    _add(zha_codes, max_stocks // 3)

    # 3) 近5日高位退潮/大跌飞刀反面股 (专门测 暗吸上车 防飞刀拦杀率)
    knife_codes = s5[((s5["gain60"].fillna(0) >= 40.0) | (s5["chg"] <= -5.5)) & (s5["amt_wan"] >= 6000)].groupby("code")["amt_wan"].mean().sort_values(ascending=False).index.tolist()
    _add(knife_codes, max_stocks // 3)

    # 4) 补齐其余高流动主板活跃股
    hot_codes = s5.groupby("code")["amt_wan"].mean().sort_values(ascending=False).index.tolist()
    _add(hot_codes, max_stocks)

    # 为选中股票构建每日因果锚点 + 未来日线查表
    meta_by_code_date: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    sub_pick = sub_k[sub_k["code"].isin(seen)].sort_values(["code", "date"])
    for code, grp in sub_pick.groupby("code", sort=False):
        recs = grp.to_dict(orient="records")
        for idx, r in enumerate(recs):
            d = r["date"]
            prev_r = recs[idx - 1] if idx > 0 else r
            y_chg = sf(prev_r.get("chg"), 0.0)
            y_close = sf(prev_r.get("close_qfq"), 0.0)
            y_ma5 = sf(prev_r.get("ma5"), 0.0)
            y_ma10 = sf(prev_r.get("ma10"), 0.0)
            yest_big_break = bool(y_chg <= -9.3 or (y_chg <= -4.5 and y_ma5 > 0 and y_ma10 > 0 and y_close < y_ma5 and y_close < y_ma10))
            fut = []
            for fj in range(idx + 1, min(len(recs), idx + 4)):
                fr = recs[fj]
                fut.append({
                    "date": fr["date"], "o": sf(fr["open_qfq"]), "h": sf(fr["high_qfq"]),
                    "l": sf(fr["low_qfq"]), "c": sf(fr["close_qfq"]), "is_zt": bool(fr.get("is_zt", False)),
                })
            meta_by_code_date[code][d] = {
                "anc": {
                    "g60": sf(prev_r.get("gain60"), 0.0),
                    "ov05": sf(prev_r.get("ov05"), 12.0),
                    "scr": sf(prev_r.get("scr"), 16.0),
                    "res_dist": sf(prev_r.get("eff_res_dist"), 6.0),
                    "amt20": max(sf(prev_r.get("amt_wan"), 8000.0), 6000.0),
                    "yest_big_break": yest_big_break,
                },
                "future_daily": fut,
            }
    return picked, meta_by_code_date, name_map


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V49.2 分时关键词四源全穷举定标实验室")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--max-stocks", type=int, default=160)
    parser.add_argument("--out-report", default="docs/intraday_keywords_grid_report.txt")
    parser.add_argument("--out-chart", default="docs/intraday_keywords_grid_chart.png")
    parser.add_argument("--out-json", default="docs/intraday_keywords_optimal.json")
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    vdir = Path(args.vault_dir)
    picked_codes, meta_map, name_map = select_sample_universe(vdir, max_stocks=args.max_stocks)
    print(f"📦 已选定主板非ST多形态验准池: {len(picked_codes)} 只 (耗时 {time.time() - t0:.1f}s)", flush=True)

    cb = SourceCircuitBreaker(max_consec_fail=15)
    tx_l1_map = fetch_tx_l1_batch(picked_codes, cb)

    # 并发抓取四大数据源 (腾讯5日1m + 东财push2 + 新浪MoneyFlow + 同花顺互验)
    samples: List[Dict[str, Any]] = []
    em_flow_days_cnt = 0
    sina_days_cnt = 0
    ths_ok_cnt = 0

    def _worker(c: str) -> Tuple[List[Dict[str, Any]], int, int, int]:
        tx_days = fetch_tx_5d_minute(c, cb)
        em_days, em_flows = fetch_em_5d_trends_and_flow(c, cb)
        sina_flows = fetch_sina_moneyflow_and_5m(c, cb)
        ths_info = fetch_ths_intraday_verify(c, cb) if (c in FOCUS_AUDIT_CODES or hash(c) % 4 == 0) else {}

        merged_days: Dict[str, Dict[str, Any]] = {}
        for d, v in tx_days.items():
            merged_days[d] = v
        for d, v in em_days.items():
            if d not in merged_days or len(v["pts"]) > len(merged_days[d]["pts"]):
                merged_days[d] = v

        loc_samples = []
        loc_em_f = 0
        loc_sina = 0
        for d_ymd in sorted(merged_days.keys()):
            d_obj = merged_days[d_ymd]
            em_f = em_flows.get(d_ymd)
            if em_f:
                loc_em_f += 1
            if d_ymd in sina_flows:
                loc_sina += 1
            series = build_causal_intraday_series(d_obj["pts"], d_obj["prev_close"], em_flow_day=em_f)
            if series["n"] < 30:
                continue
            m_info = (meta_map.get(c) or {}).get(d_ymd) or {"anc": {}, "future_daily": []}
            loc_samples.append({
                "code": c,
                "name": (tx_l1_map.get(c) or {}).get("name") or name_map.get(c, c),
                "date": d_ymd,
                "series": series,
                "anc": m_info["anc"],
                "future_daily": m_info["future_daily"],
                "sina_flow": sina_flows.get(d_ymd),
                "ths_ok": bool(ths_info and ths_info.get("date") == d_ymd),
            })
        return loc_samples, loc_em_f, loc_sina, (1 if ths_info else 0)

    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(_worker, c) for c in picked_codes]
        for fut in as_completed(futs):
            try:
                ls, ef, sf_n, to_n = fut.result()
                samples.extend(ls)
                em_flow_days_cnt += ef
                sina_days_cnt += sf_n
                ths_ok_cnt += to_n
            except Exception:
                continue

    samples.sort(key=lambda x: (x["date"], x["code"]))
    uniq_dates = sorted({x["date"] for x in samples})
    t1_ready_cnt = sum(1 for x in samples if x["future_daily"])
    print(
        f"✅ 轨道A样本落库: {len(samples)} 个股日 ({len({x['code'] for x in samples})}只 × {len(uniq_dates)}天 {uniq_dates}) | "
        f"含真实T+1未来日线={t1_ready_cnt}个股日 | 东财分钟流={em_flow_days_cnt} | 新浪资金={sina_days_cnt} | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )

    # 运行轨道A 6大关键词 180 组参数穷举
    grid_res = run_intraday_keyword_grids(samples)

    # 分时段切片 & 开盘基调切片（基于买点3关键词最优组）
    all_best_buy_evts: List[Dict[str, Any]] = []
    for k in ("暗吸上车", "W双底吸", "横盘突破"):
        if grid_res.get(k):
            all_best_buy_evts.extend(grid_res[k][0]["events"])

    slot_buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    open_buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in all_best_buy_evts:
        hm = e["hm"]
        sl = "09:30~10:15" if hm <= "10:15" else ("10:15~11:30" if hm <= "11:30" else ("13:00~14:30" if hm <= "14:30" else "14:30~15:00"))
        slot_buckets[sl].append(e)
        op = e["open_pct"]
        ob = "低开<-1.0%" if op < -1.0 else ("平浅[-1.0%,+0.5%]" if op <= 0.5 else ("温和+0.5%~+2.5%" if op <= 2.5 else "高开>+2.5%"))
        open_buckets[ob].append(e)
    slot_stats = {sl: eval_buy_signals(ev) for sl, ev in slot_buckets.items()}
    open_stats = {ob: eval_buy_signals(ev) for ob, ev in open_buckets.items()}

    # 轨道 B：6 年全主板大样本验证
    macro_res = run_6y_vault_macro_validation(vdir)

    # 生成高清 4 联图表
    out_chart = Path(args.out_chart)
    try:
        render_4panel_chart(grid_res, macro_res, slot_stats, out_chart)
    except Exception as exc:
        print(f"[warn] 出图异常: {exc}", flush=True)

    # 汇总最优参数 JSON 草案（供定版参考，不直接改线上）
    optimal_payload = {
        "generated_at": bj_now_str(),
        "sample_stock_days": len(samples),
        "sample_dates": uniq_dates,
        "t1_verifiable_stock_days": t1_ready_cnt,
        "best_keywords": {
            kw: {"label": lst[0]["label"], "params": lst[0]["params"], "stats": lst[0]["stats"]}
            for kw, lst in grid_res.items() if lst
        },
        "slot_stats": slot_stats,
        "open_stats": open_stats,
        "macro_6y": macro_res,
    }
    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(optimal_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 组装精炼且信息完备的终审战报
    elapsed = round(time.time() - t0, 1)
    lines = [
        "==============================================================================",
        "🔬 D-WatchList V49.2 分时主力行为关键词 × 四源对账 × 6年防飞刀铁闸 穷举定标战报",
        "==============================================================================",
        f"生成时间(北京) : {bj_now_str()} (总耗时 {elapsed}s)",
        f"轨道A样本规模  : {len(samples)} 个股日 ({len({x['code'] for x in samples})}只主板非ST × {len(uniq_dates)}交易日: {', '.join(uniq_dates)})",
        f"T+1实盘可验样本: {t1_ready_cnt} 个股日 (真实T+1~T+3 SW3退出 · 扣双边±0.30%滑点+0.20%费用)",
        f"多源交叉覆盖   : 东财分钟四档流={em_flow_days_cnt}股日 | 新浪独立资金流={sina_days_cnt}股日 | 同花顺分时互验={ths_ok_cnt}只",
        "",
        "【零、四大数据源实测连通率体检】",
        *cb.summary_lines(),
        "",
        "【一、买点类 3 大关键词参数穷举 Top 5（严格零未来函数 · 日内冲高 vs T+1真实SW3）】",
    ]
    for kw in ("暗吸上车", "W双底吸", "横盘突破"):
        lines.append(f"\n▶ 关键词【{kw}】(共穷举 {len(grid_res.get(kw, []))} 组)")
        lines.append(f"{'参数组合':<44} | {'触发数':>5} | {'日冲>=2%':>7} | {'日收红%':>6} | {'日均盈%':>7} | {'T+1笔':>5} | {'T+1胜%':>6} | {'T+1均%':>6} | {'T+1_PF':>6}")
        lines.append("-" * 116)
        for item in (grid_res.get(kw) or [])[:5]:
            st = item["stats"]
            lines.append(
                f"{item['label']:<44} | {st['n']:>5} | {st['intra_hi2']:>6.1f}% | {st['intra_close_wr']:>5.1f}% | "
                f"{st['intra_avg']:>+6.2f}% | {st['t1_n']:>5} | {st['t1_wr']:>5.1f}% | {st['t1_avg']:>+5.2f}% | {st['t1_pf']:>6.2f}"
            )
        # 附加最差对照组（通常为无闸宽松组）做打假对照
        worst = [x for x in (grid_res.get(kw) or []) if x["stats"]["n"] >= 10][-1:]
        if worst and worst[0] != (grid_res.get(kw) or [None])[0]:
            st = worst[0]["stats"]
            lines.append(
                f"[对照垫底] {worst[0]['label']:<33} | {st['n']:>5} | {st['intra_hi2']:>6.1f}% | {st['intra_close_wr']:>5.1f}% | "
                f"{st['intra_avg']:>+6.2f}% | {st['t1_n']:>5} | {st['t1_wr']:>5.1f}% | {st['t1_avg']:>+5.2f}% | {st['t1_pf']:>6.2f}"
            )

    lines.extend(["", "【二、卖点/排雷类 3 大关键词参数穷举 Top 5（避坑有效率 vs 平均少亏% vs 卖飞误杀率）】"])
    for kw in ("破均清仓", "诱多减半", "炸板防埋"):
        lines.append(f"\n▶ 关键词【{kw}】(共穷举 {len(grid_res.get(kw, []))} 组)")
        lines.append(f"{'参数组合':<44} | {'触发数':>5} | {'日避坑%':>7} | {'日均少亏':>8} | {'卖飞>=3%':>7} | {'次日笔':>5} | {'次日续跌%':>8} | {'次日少亏':>8}")
        lines.append("-" * 116)
        for item in (grid_res.get(kw) or [])[:5]:
            st = item["stats"]
            lines.append(
                f"{item['label']:<44} | {st['n']:>5} | {st['avoid_intra_rate']:>6.1f}% | {st['avg_saved_intra']:>+7.2f}% | "
                f"{st['false_kill_rate']:>6.1f}% | {st['t1_n']:>5} | {st['avoid_t1_rate']:>7.1f}% | {st['avg_saved_t1']:>+7.2f}%"
            )

    lines.extend(["", "【三、买点关键词「分时段」与「开盘基调」实测切片（定版时钟锁与开盘禁区）】"])
    lines.append(f"{'切片维度':<24} | {'触发数':>5} | {'日冲>=2%':>7} | {'日收红%':>6} | {'日均盈%':>7} | {'T+1笔':>5} | {'T+1胜%':>6} | {'T+1_PF':>6}")
    lines.append("-" * 92)
    for sl in ("09:30~10:15", "10:15~11:30", "13:00~14:30", "14:30~15:00"):
        st = slot_stats.get(sl, eval_buy_signals([]))
        lines.append(f"时段 {sl:<19} | {st['n']:>5} | {st['intra_hi2']:>6.1f}% | {st['intra_close_wr']:>5.1f}% | {st['intra_avg']:>+6.2f}% | {st['t1_n']:>5} | {st['t1_wr']:>5.1f}% | {st['t1_pf']:>6.2f}")
    lines.append("-" * 92)
    for ob in ("低开<-1.0%", "平浅[-1.0%,+0.5%]", "温和+0.5%~+2.5%", "高开>+2.5%"):
        st = open_stats.get(ob, eval_buy_signals([]))
        lines.append(f"开盘 {ob:<19} | {st['n']:>5} | {st['intra_hi2']:>6.1f}% | {st['intra_close_wr']:>5.1f}% | {st['intra_avg']:>+6.2f}% | {st['t1_n']:>5} | {st['t1_wr']:>5.1f}% | {st['t1_pf']:>6.2f}")

    if macro_res.get("ok"):
        lines.extend(["", f"【四、轨道B · 6年全主板大样本(2021~2026 · {macro_res['total_rows']:,} 股日) 防飞刀铁闸消融与排雷验真】"])
        lines.append(f"{'防飞刀铁闸消融档位(右侧买点代理)':<38} | {'样本数':>7} | {'T+1净胜%':>7} | {'均盈%':>6} | {'PF':>5} | {'大面<=-5%':>8}")
        lines.append("-" * 88)
        for a in macro_res["gate_ablation"]:
            lines.append(f"{a['name']:<38} | {a['n']:>7} | {a['wr']:>6.1f}% | {a['avg']:>+5.2f}% | {a['pf']:>5.2f} | {a['big_loss5']:>7.1f}%")
        lines.append("")
        lines.append(f"{'排雷/逃顶形态(6年全主板大样本)':<38} | {'样本数':>7} | {'次日续跌%':>8} | {'次日均涨%':>8} | {'次日均开%':>8} | {'卖飞>=3%':>7}")
        lines.append("-" * 92)
        for rk in macro_res["risk_checks"]:
            lines.append(f"{rk['name']:<38} | {rk['n']:>7} | {rk['avoid_next_drop']:>7.1f}% | {rk['avg_next_chg']:>+7.2f}% | {rk['avg_next_open']:>+7.2f}% | {rk['false_kill_ge3']:>6.1f}%")

    # 重点焦点白名单逐分钟实盘触发抽检
    lines.extend(["", "【五、重点焦点股最优参数触发明细抽检（含在持/三线/反面高位退潮样本）】"])
    focus_hits = []
    for kw in ("暗吸上车", "W双底吸", "横盘突破", "破均清仓", "诱多减半", "炸板防埋"):
        if grid_res.get(kw):
            for e in grid_res[kw][0]["events"]:
                if e["code"] in FOCUS_AUDIT_CODES:
                    focus_hits.append(e)
    focus_hits.sort(key=lambda x: (x["date"], x["code"], x["hm"]))
    if focus_hits:
        for e in focus_hits[:30]:
            t1_s = f" | T+1={e['t1_ret']:+.2f}%" if e["t1_ret"] is not None else ""
            lines.append(f"  - {e['date']} {e['hm']} | {e['name']}({e['code']}) | 【{e['kw']}】@{e['px']:.2f} | 日冲{e['intra_max_up']:+.1f}% / 收{e['intra_close_ret']:+.1f}%{t1_s}")
    else:
        lines.append("  - 焦点白名单近5日未触发最优严格买/卖点（符合防飞刀高门槛过滤预期）。")

    report_text = "\n".join(lines) + "\n"
    out_rep = Path(args.out_report)
    out_rep.parent.mkdir(parents=True, exist_ok=True)
    out_rep.write_text(report_text, encoding="utf-8")
    print(report_text, flush=True)

    if not args.skip_push:
        b_ax = grid_res["暗吸上车"][0]["stats"] if grid_res.get("暗吸上车") else {}
        b_wb = grid_res["W双底吸"][0]["stats"] if grid_res.get("W双底吸") else {}
        b_bx = grid_res["横盘突破"][0]["stats"] if grid_res.get("横盘突破") else {}
        s_pj = grid_res["破均清仓"][0]["stats"] if grid_res.get("破均清仓") else {}
        s_yd = grid_res["诱多减半"][0]["stats"] if grid_res.get("诱多减半") else {}
        s_zb = grid_res["炸板防埋"][0]["stats"] if grid_res.get("炸板防埋") else {}
        wx_md = (
            f"### 🔬 分时关键词四源全穷举定标战报出炉 ({elapsed}s)\n"
            f"- **样本规模**：`{len(samples)}` 个股日 × 6年全主板大样本铁闸消融\n"
            f"- **买点最优**：\n"
            f"  - 暗吸上车：n={b_ax.get('n',0)} | 日冲>=2% **{b_ax.get('intra_hi2',0)}%** | T+1胜 **{b_ax.get('t1_wr',0)}%** (PF {b_ax.get('t1_pf',0)})\n"
            f"  - W双底吸：n={b_wb.get('n',0)} | 日冲>=2% **{b_wb.get('intra_hi2',0)}%** | T+1胜 **{b_wb.get('t1_wr',0)}%** (PF {b_wb.get('t1_pf',0)})\n"
            f"  - 横盘突破：n={b_bx.get('n',0)} | 日冲>=2% **{b_bx.get('intra_hi2',0)}%** | T+1胜 **{b_bx.get('t1_wr',0)}%** (PF {b_bx.get('t1_pf',0)})\n"
            f"- **卖点/排雷最优**：\n"
            f"  - 破均清仓：避坑 **{s_pj.get('avoid_intra_rate',0)}%** | 误杀 {s_pj.get('false_kill_rate',0)}%\n"
            f"  - 诱多减半：避坑 **{s_yd.get('avoid_intra_rate',0)}%** | 误杀 {s_yd.get('false_kill_rate',0)}%\n"
            f"  - 炸板防埋：避坑 **{s_zb.get('avoid_intra_rate',0)}%** | 误杀 {s_zb.get('false_kill_rate',0)}%\n\n"
            f"> 👉 完整战报与4联图表已同步云盘，回 Gemini 发 **「看战报并定位关键词」** 即可定版上线！"
        )
        send_pushplus_reliable("🔬 分时关键词四源穷举定标战报出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
