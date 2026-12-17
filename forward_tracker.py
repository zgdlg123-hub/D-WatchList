#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
三核实战驾驶舱 · 全新双账本前向分账系统 (forward_tracker.py · V31.6)
双核心功能（严格满足实盘复盘与策略验证）：
  1) 💼 我的实盘持仓永久收益台账 (holdings_journal.json)：
     - 只要加入持仓（来源：holdings.json / stock_pool.json / trade_ledger.json / 前端实时写入），永久保留永不删除！
     - 在持股票自动刷新实时价、当前浮盈%、最高浮盈%、持仓交易天数；
     - 已卖出平仓自动结算最终净收益%(扣0.20%双边费用)，并永久汇总胜率、累计净收益、单笔均盈与最大盈亏。
  2) 🎯 每日精选精品股 5 日滚动追踪池 (forward_5d_watch.json)：
     - 每日自动收录选出的精品策略股（四核 / 首板 / 超短圣杯），按真实交易日记录 D1~D5 每天涨跌幅与累计涨跌幅；
     - 严格记录满 5 个交易日，到达第 6 个交易日时自动从活跃追踪池移出（并把 5 日终审战绩写入顶部汇总统计）。
输出：docs/forward.html + holdings_journal.json + forward_5d_watch.json
"""
import datetime
import html as _html
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98

DATA_FILE = "docs/data.json"
HOLDINGS_FILE = "holdings.json"
POOL_FILE = "stock_pool.json"
TRADE_LEDGER_FILE = "trade_ledger.json"
HOLDINGS_JOURNAL_FILE = "holdings_journal.json"
WATCH_5D_FILE = "forward_5d_watch.json"
FORWARD_HTML_OUT = "docs/forward.html"


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _esc(s):
    return _html.escape(str(s if s is not None else ""))


def _sf(val, default=0.0):
    return v98.to_float(val, default)


def _normalize_sys_label(row: dict) -> str:
    if not isinstance(row, dict):
        return "精选策略"
    fl = row.get("four_lines") if isinstance(row.get("four_lines"), dict) else {}
    fl_p = str(fl.get("primary") or "").strip()
    if fl_p == "P2_GAP_K3": return "👑P2跳空圣杯"
    if fl_p == "P4_QUAD_K3": return ("💎P3轻套四核" if bool(fl.get("is_p4_elite_ov10") or row.get("is_p4_elite_ov10")) else "⚡P3三核起势")
    if fl_p == "P1_ZT_LOW": return "⚡P1首板低开"
    origin = str(row.get("pick_origin") or "").strip()
    if origin and ("诊股" not in origin):
        return origin
    if row.get("sys1_active"):
        pt = str(row.get("pool_type") or "")
        if pt in ("LOW_QI", "DI_TO_QI"):
            return "🥇四核1级·精锐"
        if pt == "ORTHO_QI":
            return "🥈四核2级·正交启"
        if pt in ("TU_DEEP", "TU_6L"):
            return "🥉四核3级·强突"
        return "🏆四核波段"
    if row.get("sys2_active"):
        return "🔷首板纯锁"
    if row.get("sys3_active"):
        return "🔥超短圣杯"
    return "⭐精选策略"


def _is_featured_pick(row: dict) -> bool:
    if not isinstance(row, dict):
        return False
    c = str(row.get("code") or "").strip()
    if len(c) != 6:
        return False
    fl = row.get("four_lines") if isinstance(row.get("four_lines"), dict) else {}
    if fl.get("primary") or row.get("sys1_active") or row.get("sys2_active") or row.get("sys3_active"):
        return True
    src = str(row.get("source") or "")
    return src in ("auto", "auto_sys2", "auto_sys3")


def _fetch_kline_close_map(code: str, days: int = 25):
    """拉取个股近25日真实收盘与日涨跌幅，确保即使跳过某天也能精确回填D1~D5！"""
    try:
        sym = v98.code_to_symbol(code)
        df, _, _ = v98.fetch_daily_kline(sym, days=days, qfq=True)
        if df is None or df.empty:
            return {}
        out = {}
        closes = df["close"].to_numpy(dtype=float)
        dates = df["date"].tolist()
        for i in range(len(dates)):
            ci = float(closes[i])
            if ci <= 0:
                continue
            prev_c = float(closes[i - 1]) if i > 0 and closes[i - 1] > 0 else ci
            chg = round((ci - prev_c) / prev_c * 100.0, 2) if prev_c > 0 else 0.0
            out[str(dates[i])[:10]] = {"close": round(ci, 2), "pct": chg}
        return out
    except Exception:
        return {}


def sync_permanent_holdings_journal(state_obj, qt_map, trade_date: str):
    """
    账本一：实盘持仓永久收益台账（只增不减，永久留存）
    整合来源：holdings_journal.json + holdings.json + stock_pool.json(hold_cost>0) + trade_ledger.json
    """
    journal = _load_json(HOLDINGS_JOURNAL_FILE, {"version": "V31.6", "records": []})
    if not isinstance(journal, dict) or not isinstance(journal.get("records"), list):
        journal = {"version": "V31.6", "records": []}
    records = journal["records"]

    holdings_vault = _load_json(HOLDINGS_FILE, {})
    if not isinstance(holdings_vault, dict):
        holdings_vault = {}
    pool_list = _load_json(POOL_FILE, [])
    if not isinstance(pool_list, list):
        pool_list = []
    trade_ledger = _load_json(TRADE_LEDGER_FILE, [])
    if not isinstance(trade_ledger, list):
        trade_ledger = []

    rows_by_code = {str(r.get("code") or "").strip(): r for r in ((state_obj or {}).get("rows") or []) if isinstance(r, dict) and r.get("code")}

    def _find_open_rec(code):
        for rec in records:
            if str(rec.get("code") or "").strip() == code and rec.get("status") == "OPEN":
                return rec
        return None

    def _has_closed_id(tid, code, sell_date, buy_price, sell_price):
        for rec in records:
            if tid and rec.get("id") == tid:
                return True
            if (
                rec.get("status") == "CLOSED"
                and str(rec.get("code") or "").strip() == code
                and str(rec.get("sell_date") or "") == str(sell_date or "")
                and abs(_sf(rec.get("buy_price"), 0) - _sf(buy_price, 0)) < 0.005
                and abs(_sf(rec.get("sell_price"), 0) - _sf(sell_price, 0)) < 0.005
            ):
                return True
        return False

    # 1) 先合入 trade_ledger.json 中的历史已平仓交割单（永久保留！）
    for tr in trade_ledger:
        if not isinstance(tr, dict):
            continue
        c = str(tr.get("code") or "").strip()
        bp = _sf(tr.get("buy_price"), 0.0)
        sp = _sf(tr.get("sell_price"), 0.0)
        if not c or bp <= 0 or sp <= 0:
            continue
        sd = str(tr.get("sell_date") or trade_date)
        tid = str(tr.get("id") or "")
        if _has_closed_id(tid, c, sd, bp, sp):
            continue
        # 若该股刚好有 OPEN 记录且买入价接近，则直接转为 CLOSED 结算
        open_r = _find_open_rec(c)
        gross = round((sp - bp) / bp * 100.0, 2)
        net = _sf(tr.get("net_pct"), round(gross - 0.20, 2))
        if open_r and abs(_sf(open_r.get("buy_price"), 0.0) - bp) <= max(0.05, bp * 0.02):
            open_r["status"] = "CLOSED"
            open_r["sell_date"] = sd
            open_r["sell_price"] = round(sp, 3)
            open_r["last_price"] = round(sp, 3)
            open_r["gross_pct"] = gross
            open_r["net_pct"] = round(net, 2)
            open_r["note"] = str(tr.get("note") or open_r.get("note") or "实盘平仓")
            open_r["closed_at"] = str(tr.get("closed_at") or v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"))
            if tid:
                open_r["id"] = tid
        else:
            records.append({
                "id": tid or f"TRD_{sd}_{c}_{len(records)}",
                "code": c,
                "name": str(tr.get("name") or c),
                "status": "CLOSED",
                "buy_date": str(tr.get("buy_date") or sd),
                "buy_price": round(bp, 3),
                "sell_date": sd,
                "sell_price": round(sp, 3),
                "last_price": round(sp, 3),
                "peak_price": round(max(bp, sp), 3),
                "max_pct": round(max(0.0, gross), 2),
                "gross_pct": gross,
                "net_pct": round(net, 2),
                "strategy": str(tr.get("strategy") or "实盘持仓"),
                "note": str(tr.get("note") or "历史已平仓交割"),
                "closed_at": str(tr.get("closed_at") or sd),
            })

    # 2) 收集当前所有在持股票（holdings.json + stock_pool.json + state_obj.rows）
    active_holds = {}
    for item in pool_list:
        if not isinstance(item, dict):
            continue
        c = str(item.get("code") or "").strip()
        hc = _sf(item.get("hold_cost"), 0.0)
        if c and hc > 0:
            active_holds[c] = {
                "code": c,
                "name": str(item.get("name") or c),
                "cost": hc,
                "peak": max(hc, _sf(item.get("hold_peak"), hc)),
                "date": str(item.get("hold_date") or trade_date),
                "strategy": str((item.get("exit_profile") or {}).get("rule_cn") or item.get("hold_strategy_id") or "实盘持仓"),
            }
    for c, hv in holdings_vault.items():
        if not isinstance(hv, dict):
            continue
        cc = str(hv.get("code") or c).strip()
        hc = _sf(hv.get("hold_cost"), 0.0)
        if cc and hc > 0:
            active_holds[cc] = {
                "code": cc,
                "name": str(hv.get("name") or active_holds.get(cc, {}).get("name") or cc),
                "cost": hc,
                "peak": max(hc, _sf(hv.get("hold_peak"), hc)),
                "date": str(hv.get("hold_date") or active_holds.get(cc, {}).get("date") or trade_date),
                "strategy": str((hv.get("exit_profile") or {}).get("rule_cn") or hv.get("strategy_id") or "实盘持仓"),
            }
    for c, r in rows_by_code.items():
        hc = _sf(r.get("hold_cost"), 0.0)
        if hc > 0:
            active_holds[c] = {
                "code": c,
                "name": str(r.get("name") or active_holds.get(c, {}).get("name") or c),
                "cost": hc,
                "peak": max(hc, _sf(r.get("hold_peak"), hc), _sf(r.get("price"), hc)),
                "date": str(r.get("hold_date") or active_holds.get(c, {}).get("date") or trade_date),
                "strategy": str((r.get("exit_profile") or {}).get("rule_cn") or r.get("hold_strategy_id") or "实盘持仓"),
            }

    # 拉取缺失实时行情
    need_qt_syms = []
    for c in active_holds:
        sym = v98.code_to_symbol(c)
        if sym not in qt_map:
            need_qt_syms.append(sym)
    for rec in records:
        if rec.get("status") == "OPEN":
            sym = v98.code_to_symbol(str(rec.get("code") or ""))
            if sym not in qt_map and sym not in need_qt_syms:
                need_qt_syms.append(sym)
    if need_qt_syms:
        try:
            qt_map.update(v98.fetch_qt_batch(need_qt_syms))
        except Exception:
            pass

    # 3) 将在持股票同步写入/更新到永久台账（永不删除！）
    for c, h in active_holds.items():
        sym = v98.code_to_symbol(c)
        q = qt_map.get(sym) or {}
        r = rows_by_code.get(c) or {}
        cur_px = _sf(q.get("close"), _sf(r.get("price"), h["cost"]))
        if cur_px <= 0:
            cur_px = h["cost"]
        hi_px = max(h["peak"], cur_px, _sf(q.get("high"), cur_px))
        bp = h["cost"]
        gross = round((cur_px - bp) / bp * 100.0, 2)
        net = round(gross - 0.20, 2)
        max_pct = round((hi_px - bp) / bp * 100.0, 2)
        open_r = _find_open_rec(c)
        if open_r:
            open_r["name"] = h["name"]
            open_r["buy_price"] = round(bp, 3)
            open_r["buy_date"] = open_r.get("buy_date") or h["date"]
            open_r["last_price"] = round(cur_px, 2)
            open_r["peak_price"] = round(max(_sf(open_r.get("peak_price"), bp), hi_px), 3)
            open_r["max_pct"] = round(max(_sf(open_r.get("max_pct"), 0.0), max_pct), 2)
            open_r["gross_pct"] = gross
            open_r["net_pct"] = net
            open_r["strategy"] = h["strategy"]
            open_r["updated_at"] = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
        else:
            records.insert(0, {
                "id": f"HOLD_{h['date']}_{c}",
                "code": c,
                "name": h["name"],
                "status": "OPEN",
                "buy_date": h["date"],
                "buy_price": round(bp, 3),
                "sell_date": "",
                "sell_price": None,
                "last_price": round(cur_px, 2),
                "peak_price": round(hi_px, 3),
                "max_pct": max_pct,
                "gross_pct": gross,
                "net_pct": net,
                "strategy": h["strategy"],
                "note": "在持实时追踪中",
                "updated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
            })

    # 对已在台账里标 OPEN 但依然保留的记录刷新最新现价（哪怕用户误删了 pool，永久台账绝不丢失！）
    for rec in records:
        if rec.get("status") != "OPEN":
            continue
        c = str(rec.get("code") or "").strip()
        bp = _sf(rec.get("buy_price"), 0.0)
        if bp <= 0:
            continue
        q = qt_map.get(v98.code_to_symbol(c)) or {}
        cur_px = _sf(q.get("close"), _sf(rec.get("last_price"), bp))
        if cur_px > 0:
            rec["last_price"] = round(cur_px, 2)
            hi_px = max(_sf(rec.get("peak_price"), bp), cur_px, _sf(q.get("high"), cur_px))
            rec["peak_price"] = round(hi_px, 3)
            rec["max_pct"] = round((hi_px - bp) / bp * 100.0, 2)
            rec["gross_pct"] = round((cur_px - bp) / bp * 100.0, 2)
            rec["net_pct"] = round(rec["gross_pct"] - 0.20, 2)

    # 排序：在持置顶，其次按买入/卖出日期降序
    records.sort(key=lambda x: (1 if x.get("status") == "OPEN" else 0, str(x.get("sell_date") or x.get("buy_date") or ""), str(x.get("id") or "")), reverse=True)
    journal["version"] = "V31.6"
    journal["updated_at"] = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    journal["records"] = records
    _save_json(HOLDINGS_JOURNAL_FILE, journal)
    return journal


def sync_5day_picks_watch(state_obj, qt_map, trade_date: str):
    """
    账本二：每日精选精品股 5 日滚动追踪池（D1 ~ D5 逐日记录涨跌，满 5 天第 6 个交易日自动移出！）
    """
    db = _load_json(WATCH_5D_FILE, {"version": "V31.6", "active": [], "archived_stats": {"total_done": 0, "win_5d": 0, "sum_5d_pct": 0.0}, "recent_archived": []})
    if not isinstance(db, dict):
        db = {"version": "V31.6", "active": [], "archived_stats": {"total_done": 0, "win_5d": 0, "sum_5d_pct": 0.0}, "recent_archived": []}
    active = db.get("active") if isinstance(db.get("active"), list) else []
    stats = db.get("archived_stats") if isinstance(db.get("archived_stats"), dict) else {"total_done": 0, "win_5d": 0, "sum_5d_pct": 0.0}
    recent_arch = db.get("recent_archived") if isinstance(db.get("recent_archived"), list) else []

    rows = (state_obj or {}).get("rows") or []
    active_by_code = {str(x.get("code") or "").strip(): x for x in active if isinstance(x, dict) and x.get("code")}

    # 1) 将今日新选出的精品股加入 5 日观察池（已在 5 日活跃池中的不重复新建）
    for r in rows:
        if not _is_featured_pick(r):
            continue
        c = str(r.get("code") or "").strip()
        if c in active_by_code:
            continue
        px = _sf(r.get("price"), _sf(r.get("tech_close"), 0.0))
        if px <= 0:
            continue
        entry_dt = str(r.get("signal_date") or r.get("sys2_signal_date") or r.get("added_date") or trade_date)[:10]
        if not entry_dt or entry_dt > trade_date:
            entry_dt = trade_date
        sc_val = int(_sf(r.get("rank_score"), _sf(r.get("focus_score"), _sf((r.get("sys2_card") or {}).get("score"), 0))))
        rec = {
            "code": c,
            "name": str(r.get("name") or c),
            "industry": str(r.get("real_industry") or ""),
            "system": _normalize_sys_label(r),
            "score": sc_val,
            "entry_date": entry_dt,
            "entry_price": round(px, 2),
            "days": {},  # { "YYYY-MM-DD": {"close": 10.5, "pct": 2.3} }
            "cum_pct": 0.0,
            "max_cum_pct": 0.0,
            "last_price": round(px, 2),
        }
        active.append(rec)
        active_by_code[c] = rec

    # 2) 并发拉取活跃池中所有股票的近 20 日真实日K线，精确回填从 entry_date 起的每个交易日涨跌！
    codes_all = sorted(active_by_code.keys())
    kline_maps = {}
    if codes_all:
        with ThreadPoolExecutor(max_workers=12) as ex:
            futs = {ex.submit(_fetch_kline_close_map, c, 25): c for c in codes_all}
            for fut in as_completed(futs):
                c = futs[fut]
                try:
                    kline_maps[c] = fut.result() or {}
                except Exception:
                    kline_maps[c] = {}

    still_active = []
    graduated_now = []

    for rec in active:
        c = str(rec.get("code") or "").strip()
        ed = str(rec.get("entry_date") or trade_date)[:10]
        days_map = dict(rec.get("days") or {})
        km = kline_maps.get(c) or {}
        for d_str, info in km.items():
            if d_str >= ed:
                days_map[d_str] = info

        # 叠加当日最新实时价（若当日尚未落入历史日K）
        q = qt_map.get(v98.code_to_symbol(c)) or {}
        q_px = _sf(q.get("close"), 0.0)
        q_pc = _sf(q.get("prev_close"), 0.0)
        q_dt = str(q.get("date") or trade_date)[:10]
        if q_px > 0 and q_dt >= ed:
            q_pct = round((q_px - q_pc) / q_pc * 100.0, 2) if q_pc > 0 else 0.0
            days_map[q_dt] = {"close": round(q_px, 2), "pct": q_pct}

        sorted_dates = sorted(d for d in days_map.keys() if d >= ed)
        if not sorted_dates and _sf(rec.get("entry_price"), 0.0) > 0:
            days_map[ed] = {"close": round(_sf(rec["entry_price"], 0.0), 2), "pct": 0.0}
            sorted_dates = [ed]

        # 入选基准价：以 entry_date 前一交易日收盘或当日入选价作为 D1 起点参考；累计涨跌相对 entry_price 计算
        base_px = _sf(rec.get("entry_price"), 0.0)
        if base_px <= 0 and sorted_dates:
            base_px = _sf(days_map[sorted_dates[0]].get("close"), 0.0)
            rec["entry_price"] = round(base_px, 2)

        # 构建前 5 天序列 D1~D5
        d_list = []
        max_cum = -999.0
        last_px = base_px
        for d_str in sorted_dates[:5]:
            info = days_map[d_str]
            cp = _sf(info.get("close"), base_px)
            dp = _sf(info.get("pct"), 0.0)
            cum_p = round((cp - base_px) / base_px * 100.0, 2) if base_px > 0 else 0.0
            if cum_p > max_cum:
                max_cum = cum_p
            last_px = cp
            d_list.append({"date": d_str, "close": round(cp, 2), "pct": round(dp, 2), "cum_pct": cum_p})

        rec["days"] = {x["date"]: {"close": x["close"], "pct": x["pct"], "cum_pct": x["cum_pct"]} for x in d_list}
        rec["d_list"] = d_list
        rec["day_count"] = len(sorted_dates)
        rec["last_price"] = round(last_px, 2)
        rec["cum_pct"] = d_list[-1]["cum_pct"] if d_list else 0.0
        rec["max_cum_pct"] = round(max_cum if max_cum > -900 else 0.0, 2)

        # 核心铁律：满 5 天后，到达第 6 个交易日自动移出活跃追踪池！
        if len(sorted_dates) >= 6:
            rec["graduated_date"] = trade_date
            graduated_now.append(rec)
            stats["total_done"] = int(stats.get("total_done", 0)) + 1
            if rec["cum_pct"] > 0:
                stats["win_5d"] = int(stats.get("win_5d", 0)) + 1
            stats["sum_5d_pct"] = round(_sf(stats.get("sum_5d_pct"), 0.0) + rec["cum_pct"], 2)
            recent_arch.insert(0, {
                "code": rec["code"], "name": rec["name"], "system": rec["system"],
                "entry_date": rec["entry_date"], "entry_price": rec["entry_price"],
                "cum_pct": rec["cum_pct"], "max_cum_pct": rec["max_cum_pct"],
                "graduated_date": trade_date,
            })
        else:
            still_active.append(rec)

    still_active.sort(key=lambda x: (str(x.get("entry_date") or ""), _sf(x.get("cum_pct"), 0.0)), reverse=True)
    db["version"] = "V31.6"
    db["updated_at"] = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    db["trade_date"] = trade_date
    db["active"] = still_active
    db["archived_stats"] = stats
    db["recent_archived"] = recent_arch[:60]
    _save_json(WATCH_5D_FILE, db)
    if graduated_now:
        print(f"📦 [5日观察池自动毕业] 已满5天第6日自动移出 {len(graduated_now)} 只：{[x['name'] for x in graduated_now]}", flush=True)
    return db



FORWARD_PAYLOAD_JSON_OUT = "docs/forward_payload.json"
FORWARD_HUB_HTML_TEMPLATE = '<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n  <meta charset="UTF-8">\n  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">\n  <meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">\n  <title>实盘账本与5日复盘中心 · 正在进入双核驾驶舱 V49.0</title>\n  <script>\n    window.runFlowRadarFullSelfCheckV2 = function () {\n      return { version: "V49.0_REDIRECT_SHELL", view: "ledger", allPassed: true };\n    };\n    (function redirectToUnifiedCockpitV49() {\n      try {\n        var sp = new URLSearchParams(window.location.search || "");\n        var hashStr = String(window.location.hash || "");\n        var hm = hashStr.match(/code=(\\d{6})/);\n        var code = sp.get("code") || (hm ? hm[1] : "");\n        var cost = sp.get("cost") || "";\n        var view = sp.get("view") || "ledger";\n        var out = new URLSearchParams();\n        if (code) out.set("code", code);\n        if (cost) out.set("cost", cost);\n        if (view) out.set("view", view);\n        sp.forEach(function (v, k) {\n          if (!out.has(k)) out.set(k, v);\n        });\n        var qs = out.toString();\n        var target = "./index.html" + (qs ? ("?" + qs) : "") + (code ? ("#code=" + code) : "");\n        window.location.replace(target);\n      } catch (_) {\n        window.location.replace("./index.html?view=ledger");\n      }\n    })();\n  </script>\n  <noscript><meta http-equiv="refresh" content="0;url=./index.html?view=ledger"></noscript>\n  <style>\n    body { margin:0; background:#05060a; color:#f8cf5c; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; display:flex; align-items:center; justify-content:center; min-height:100vh; font-size:14px; font-weight:800; }\n    a { color:#f8cf5c; }\n  </style>\n</head>\n<body>\n  <div>⚡ 已整合至 V49.0 四页合一超级主驾驶舱，<a href="./index.html?view=ledger">点此立即进入</a>…</div>\n</body>\n</html>\n'


def _build_lite_state_for_forward(state_obj: dict) -> dict:
    rows_in = (state_obj or {}).get("rows") or []
    lite_rows = [
        {
            "code": r.get("code"),
            "name": r.get("name"),
            "price": r.get("price"),
            "prev_close": r.get("prev_close"),
            "day_open": r.get("day_open"),
            "day_high": r.get("day_high"),
            "day_low": r.get("day_low"),
            "change_pct": r.get("change_pct"),
            "pool_cohort": r.get("pool_cohort"),
            "four_lines": r.get("four_lines"),
        }
        for r in rows_in
        if isinstance(r, dict) and r.get("code")
    ]
    return {"trade_date": str((state_obj or {}).get("trade_date") or ""), "rows": lite_rows}


def render_forward_html(journal: dict, watch_db: dict, trade_date: str, state_obj: dict = None):
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    trade_ledger = _load_json(TRADE_LEDGER_FILE, [])
    if not isinstance(trade_ledger, list):
        trade_ledger = []
    payload = {
        "version": "V48.0",
        "ui_shell": "V49.0_IN_PAGE_DRAWER",
        "trade_date": trade_date,
        "updated_at": now_str,
        "journal": journal if isinstance(journal, dict) else {"records": []},
        "trade_ledger": trade_ledger,
        "watch_db": watch_db if isinstance(watch_db, dict) else {"active": [], "archived_stats": {}, "recent_archived": []},
        "state_lite": _build_lite_state_for_forward(state_obj or {}),
    }
    os.makedirs(os.path.dirname(FORWARD_HTML_OUT), exist_ok=True)
    with open(FORWARD_PAYLOAD_JSON_OUT, "w", encoding="utf-8") as jf:
        json.dump(payload, jf, ensure_ascii=False, separators=(",", ":"))
    with open(FORWARD_HTML_OUT, "w", encoding="utf-8") as hf:
        hf.write(FORWARD_HUB_HTML_TEMPLATE)
    h_recs = (journal or {}).get("records") or []
    w_active = (watch_db or {}).get("active") or []
    print(f"✅ 已同步 V49.0 页内账本数据 {FORWARD_PAYLOAD_JSON_OUT} 与轻量跳转壳 {FORWARD_HTML_OUT}（实盘={len(h_recs)}笔 | 5日活跃={len(w_active)}只）", flush=True)


def run_forward_update(state_obj=None, qt_map=None):
    if state_obj is None:
        state_obj = _load_json(DATA_FILE, {"rows": []})
    if qt_map is None:
        qt_map = {}
    trade_date = str((state_obj or {}).get("trade_date") or v98.get_bj_now().strftime("%Y-%m-%d"))[:10]
    journal = sync_permanent_holdings_journal(state_obj, qt_map, trade_date)
    watch_db = sync_5day_picks_watch(state_obj, qt_map, trade_date)
    render_forward_html(journal, watch_db, trade_date, state_obj=state_obj)
    return journal, watch_db


if __name__ == "__main__":
    run_forward_update()
