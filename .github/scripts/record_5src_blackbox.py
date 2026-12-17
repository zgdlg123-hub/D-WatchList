#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V49.5 · 5源资金黑匣子实盘录制器（独立工作流，零影响实盘）
采集 5 源（带独立超时与东财熔断降级）：
  1) 腾讯 qt.gtimg.cn (L1 + 五档 + 内外盘)
  2) 新浪 MoneyFlow (主力净流入/净比)
  3) 同花顺 10jqka (实时资金流探测)
  4) 东财 push2 (4档资金流，连续失败3次熔断跳过)
  5) 开盘啦 5b 板块异动 & 5a 原样存档
输出：docs/blackbox_5src_latest.json & docs/blackbox_5src_history.json（次日盘后自动回填 T+1 真实盈亏）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BJ_TZ = timezone(timedelta(hours=8))


def bj_now() -> datetime:
    return datetime.now(BJ_TZ)


def _sf(v, default: float = 0.0) -> float:
    try:
        if v is None or v == "" or v == "-":
            return default
        return float(v)
    except Exception:
        return default


def code_to_tx(code: str) -> str:
    c = str(code).strip().zfill(6)
    return ("sh" if c.startswith(("5", "6", "9")) else "sz") + c


def code_to_secid(code: str) -> str:
    c = str(code).strip().zfill(6)
    return ("1." if c.startswith(("5", "6", "9")) else "0.") + c


def http_get_text(url: str, headers: dict | None = None, timeout: float = 3.5, encoding: str = "utf-8") -> tuple[int, int, str]:
    t0 = time.perf_counter()
    hdr = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
    if headers:
        hdr.update(headers)
    try:
        req = urllib.request.Request(url, headers=hdr)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            ms = int((time.perf_counter() - t0) * 1000)
            return resp.status, ms, raw.decode(encoding, errors="ignore")
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return 0, ms, f"ERR:{exc}"


def fetch_tx_batch(codes: list[str]) -> tuple[dict[str, dict], dict]:
    out: dict[str, dict] = {}
    probe = {"source": "tencent_qt", "status": 0, "ms": 0, "count": 0}
    if not codes:
        return out, probe
    t0 = time.perf_counter()
    last_st = 0
    for i in range(0, len(codes), 50):
        chunk = codes[i : i + 50]
        url = "https://qt.gtimg.cn/q=" + ",".join(code_to_tx(c) for c in chunk)
        st, _, txt = http_get_text(url, timeout=4.0, encoding="gbk")
        if st == 200:
            last_st = 200
            for ln in txt.splitlines():
                if '="' not in ln:
                    continue
                body = ln.split('="', 1)[1].rsplit('"', 1)[0]
                p = body.split("~")
                if len(p) < 40:
                    continue
                c = str(p[2]).zfill(6)
                px = _sf(p[3])
                prev_c = _sf(p[4])
                op = _sf(p[5])
                outer = _sf(p[7])
                inner = _sf(p[8])
                tot_io = outer + inner
                bid_v = sum(_sf(p[k]) for k in (10, 12, 14, 16, 18))
                ask_v = sum(_sf(p[k]) for k in (20, 22, 24, 26, 28))
                wb = ((bid_v - ask_v) / (bid_v + ask_v) * 100.0) if (bid_v + ask_v) > 0 else 0.0
                out[c] = {
                    "code": c,
                    "name": p[1].strip(),
                    "px": round(px, 3),
                    "prev_c": round(prev_c, 3),
                    "open": round(op, 3),
                    "chg_pct": round(((px / prev_c - 1.0) * 100.0) if prev_c > 0 else 0.0, 2),
                    "open_pct": round(((op / prev_c - 1.0) * 100.0) if prev_c > 0 else 0.0, 2),
                    "outer_ratio": round((outer / tot_io * 100.0) if tot_io > 0 else 50.0, 1),
                    "weibi_pct": round(wb, 1),
                    "amt_wan": round(_sf(p[37]), 1),
                }
    probe["status"] = last_st
    probe["ms"] = int((time.perf_counter() - t0) * 1000)
    probe["count"] = len(out)
    return out, probe


def fetch_sina_moneyflow(top_n: int = 40) -> tuple[dict[str, dict], dict]:
    url = (
        "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        f"MoneyFlow.ssl_bkzj_ssggzj?page=1&num={top_n}&sort=r0_net&asc=0&bankuai=&shichang="
    )
    st, ms, txt = http_get_text(
        url, headers={"Referer": "https://finance.sina.com.cn/"}, timeout=4.0, encoding="utf-8"
    )
    out: dict[str, dict] = {}
    if st == 200 and txt.strip().startswith("["):
        try:
            arr = json.loads(txt)
            for d in arr:
                sym = str(d.get("symbol", ""))
                c = sym[-6:]
                if not c.startswith(("000", "001", "002", "003", "600", "601", "603", "605")):
                    continue
                nm = str(d.get("name", ""))
                if "ST" in nm.upper():
                    continue
                out[c] = {
                    "name": nm,
                    "sina_r0_net_wan": round(_sf(d.get("r0_net")) / 10000.0, 1),
                    "sina_netamount_wan": round(_sf(d.get("netamount")) / 10000.0, 1),
                    "sina_ratioamount": round(_sf(d.get("ratioamount")) * 100.0, 2),
                }
        except Exception:
            pass
    return out, {"source": "sina_moneyflow", "status": st, "ms": ms, "count": len(out)}


def fetch_ths_probe() -> tuple[dict, dict]:
    url = "https://data.10jqka.com.cn/funds/ggzjl/field/zdf/order/desc/page/1/ajax/1/free/1/"
    st, ms, txt = http_get_text(
        url,
        headers={"Referer": "https://data.10jqka.com.cn/funds/ggzjl/"},
        timeout=4.0,
        encoding="gbk",
    )
    return {"snippet_len": len(txt), "ok": st == 200 and len(txt) > 200}, {
        "source": "ths_10jqka",
        "status": st,
        "ms": ms,
        "bytes": len(txt),
    }


def fetch_em_4tier_with_breaker(codes: list[str], max_fails: int = 3) -> tuple[dict[str, dict], dict]:
    out: dict[str, dict] = {}
    fails = 0
    breaker_tripped = False
    t0 = time.perf_counter()
    last_st = 0
    for c in codes[:25]:
        if fails >= max_fails:
            breaker_tripped = True
            break
        url = (
            "https://push2.eastmoney.com/api/qt/stock/get?"
            f"secid={code_to_secid(c)}&fields=f43,f57,f58,f62,f66,f72,f78,f84,f184"
        )
        st, _, txt = http_get_text(
            url, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=2.5
        )
        if st == 200 and '"data"' in txt:
            try:
                d = (json.loads(txt) or {}).get("data") or {}
                if d:
                    last_st = 200
                    fails = 0
                    out[c] = {
                        "em_main_wan": round(_sf(d.get("f62")) / 10000.0, 1),
                        "em_super_wan": round(_sf(d.get("f66")) / 10000.0, 1),
                        "em_big_wan": round(_sf(d.get("f72")) / 10000.0, 1),
                        "em_mid_wan": round(_sf(d.get("f78")) / 10000.0, 1),
                        "em_small_wan": round(_sf(d.get("f84")) / 10000.0, 1),
                        "em_net_ratio": round(_sf(d.get("f184")), 2),
                    }
                    continue
            except Exception:
                pass
        fails += 1
    return out, {
        "source": "eastmoney_push2",
        "status": last_st,
        "ms": int((time.perf_counter() - t0) * 1000),
        "count": len(out),
        "breaker_tripped": breaker_tripped,
    }


def fetch_kpl_5b_5a() -> tuple[dict, dict]:
    url_5b = "https://apphq.longhuvip.com/w1/api/index.php?a=RealRankingInfo&apiv=w31&c=ZhiShuRanking&Order=1&PhoneOSNew=1&Type=1&ZSType=7&st=15"
    url_5a = "https://apphq.longhuvip.com/w1/api/index.php?a=ZhangTingExpression&apiv=w31&c=HomeDingPan&PhoneOSNew=1"
    st_b, ms_b, txt_b = http_get_text(url_5b, timeout=4.0)
    st_a, ms_a, txt_a = http_get_text(url_5a, timeout=4.0)
    raw_5b = []
    raw_5a = {}
    if st_b == 200:
        try:
            js_b = json.loads(txt_b)
            raw_5b = (js_b.get("list") or [])[:12]
        except Exception:
            pass
    if st_a == 200:
        try:
            raw_5a = json.loads(txt_a)
            if isinstance(raw_5a, dict) and len(json.dumps(raw_5a)) > 8000:
                raw_5a = {"keys": list(raw_5a.keys()), "summary": str(raw_5a)[:1500]}
        except Exception:
            pass
    return {"kpl_5b_sectors": raw_5b, "kpl_5a_raw": raw_5a}, {
        "source": "kaipanla_5b_5a",
        "status_5b": st_b,
        "ms_5b": ms_b,
        "status_5a": st_a,
        "ms_5a": ms_a,
        "sector_cnt": len(raw_5b),
    }


def backfill_t1_returns(hist_path: Path, tx_quotes: dict[str, dict], today_ymd: str) -> int:
    if not hist_path.exists():
        return 0
    try:
        hist = json.loads(hist_path.read_text(encoding="utf-8"))
        if not isinstance(hist, list):
            return 0
    except Exception:
        return 0

    updated = 0
    need_codes = set()
    for snap in hist:
        if snap.get("trade_date") and snap.get("trade_date") < today_ymd and not snap.get("t1_backfilled"):
            for it in snap.get("items", []):
                if it.get("code") and it.get("t1_ret_pct") is None:
                    need_codes.add(it["code"])
    extra_tx, _ = fetch_tx_batch(list(need_codes)[:120]) if need_codes else ({}, {})
    merged_tx = {**extra_tx, **tx_quotes}

    for snap in hist:
        if snap.get("trade_date") and snap.get("trade_date") < today_ymd and not snap.get("t1_backfilled"):
            all_done = True
            for it in snap.get("items", []):
                c = it.get("code")
                q = merged_tx.get(c)
                entry_px = _sf(it.get("px"), 0.0)
                if q and entry_px > 0 and _sf(q.get("px"), 0.0) > 0:
                    it["t1_close_px"] = q["px"]
                    it["t1_ret_pct"] = round((q["px"] / entry_px - 1.0) * 100.0, 2)
                    updated += 1
                else:
                    all_done = False
            if all_done and snap.get("items"):
                snap["t1_backfilled"] = True
                snap["t1_backfill_date"] = today_ymd

    hist_path.write_text(json.dumps(hist[-60:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", default="auto", help="auction_0925 | intraday | postclose_backfill | auto")
    args = parser.parse_args()

    now = bj_now()
    # 若为 09:25 竞价槽且早于 09:25:15，精准等待至 09:25:15 竞价定格
    if args.slot == "auction_0925" and now.hour == 9 and now.minute == 25 and now.second < 15:
        wait_s = 15 - now.second
        print(f"[BlackBox] 等待竞价定格 {wait_s}s 至 09:25:15 ...")
        time.sleep(wait_s)
        now = bj_now()

    today_ymd = now.strftime("%Y-%m-%d")
    sina_map, probe_sina = fetch_sina_moneyflow(top_n=40)
    ths_data, probe_ths = fetch_ths_probe()
    kpl_data, probe_kpl = fetch_kpl_5b_5a()

    # 汇总种子代码：新浪主力前排 + data.json 三线股
    seeds = list(sina_map.keys())
    data_p = Path("docs/data.json")
    if data_p.exists():
        try:
            dj = json.loads(data_p.read_text(encoding="utf-8"))
            for r in (dj.get("rows") or [])[:20]:
                c = str(r.get("code", "")).zfill(6)
                if c not in seeds:
                    seeds.append(c)
        except Exception:
            pass

    tx_map, probe_tx = fetch_tx_batch(seeds[:50])
    em_map, probe_em = fetch_em_4tier_with_breaker(seeds[:25], max_fails=3)

    items = []
    for c in seeds[:30]:
        tx = tx_map.get(c, {})
        sn = sina_map.get(c, {})
        em = em_map.get(c, {})
        if not tx and not sn:
            continue
        items.append({
            "code": c,
            "name": tx.get("name") or sn.get("name") or c,
            "px": tx.get("px", 0.0),
            "chg_pct": tx.get("chg_pct", 0.0),
            "open_pct": tx.get("open_pct", 0.0),
            "outer_ratio": tx.get("outer_ratio", 50.0),
            "weibi_pct": tx.get("weibi_pct", 0.0),
            "amt_wan": tx.get("amt_wan", 0.0),
            **sn,
            **em,
            "t1_ret_pct": None,
        })

    snapshot = {
        "schema": "DWL_5SRC_BLACKBOX_V495",
        "trade_date": today_ymd,
        "recorded_at": now.strftime("%Y-%m-%d %H:%M:%S CST"),
        "slot": args.slot,
        "probes": [probe_tx, probe_sina, probe_ths, probe_em, probe_kpl],
        "ths_probe": ths_data,
        "kpl": kpl_data,
        "item_count": len(items),
        "items": items,
        "t1_backfilled": False,
    }

    latest_p = Path("docs/blackbox_5src_latest.json")
    hist_p = Path("docs/blackbox_5src_history.json")
    latest_p.parent.mkdir(parents=True, exist_ok=True)
    latest_p.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 追加历史库并尝试回填昨日 T+1 真实盈亏
    hist = []
    if hist_p.exists():
        try:
            hist = json.loads(hist_p.read_text(encoding="utf-8"))
            if not isinstance(hist, list):
                hist = []
        except Exception:
            hist = []
    hist.append({
        "trade_date": today_ymd,
        "recorded_at": snapshot["recorded_at"],
        "slot": args.slot,
        "t1_backfilled": False,
        "items": items[:15],
    })
    hist_p.write_text(json.dumps(hist[-60:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bf_cnt = backfill_t1_returns(hist_p, tx_map, today_ymd)

    print(
        f"[BlackBox V49.5] {snapshot['recorded_at']} slot={args.slot} | "
        f"items={len(items)} | backfill_t1={bf_cnt} | "
        f"tx={probe_tx['status']}({probe_tx['ms']}ms) sina={probe_sina['status']}({probe_sina['ms']}ms) "
        f"ths={probe_ths['status']}({probe_ths['ms']}ms) em={probe_em['status']}(brk={probe_em['breaker_tripped']}) "
        f"kpl5b={probe_kpl['status_5b']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
