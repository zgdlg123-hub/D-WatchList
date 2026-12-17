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



FORWARD_HUB_HTML_TEMPLATE = '<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n  <meta charset="UTF-8">\n  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">\n  <title>向前分账中心 V45.2 · 实盘可改账本 × 战绩时段结算 × 精品股5日追踪</title>\n  <script src="https://cdn.staticfile.net/html2canvas/1.4.1/html2canvas.min.js"></script>\n  <script>\n    if (!window.html2canvas) {\n      var s = document.createElement("script");\n      s.src = "https://cdn.jsdelivr.net/npm/html2canvas@1.4.1/dist/html2canvas.min.js";\n      document.head.appendChild(s);\n    }\n  </script>\n  <script>\n    (function(){\n      try {\n        var sk = localStorage.getItem("DWL_V197_SKIN") || "obsidian_gold";\n        var mig = { ivory_gold: "apple_ios", sapphire_plat: "windows_fluent", emerald_jade: "android_m3" };\n        if (mig[sk]) sk = mig[sk];\n        document.documentElement.setAttribute("data-theme", sk);\n      } catch (_) {}\n    })();\n  </script>\n  <style>\n    :root {\n      --bg: #05060a;\n      --card: #0e111a;\n      --card-2: #151a28;\n      --elev: #1d2437;\n      --gold: #f8cf5c;\n      --gold-2: #ffe8a3;\n      --gold-grad: linear-gradient(135deg, #fff3c4 0%, #f6c445 50%, #c98a14 100%);\n      --border: rgba(248, 207, 92, 0.30);\n      --border-sub: rgba(255, 255, 255, 0.08);\n      --txt-1: #f8fafc;\n      --txt-2: #cbd5e1;\n      --txt-3: #8b9bb4;\n      --up: #ff4d5e;\n      --dn: #22e58b;\n    }\n    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; -webkit-tap-highlight-color: transparent; }\n    body { margin: 0; background: var(--bg); color: var(--txt-1); padding: 10px 10px calc(36px + env(safe-area-inset-bottom, 0px)) 10px; }\n    .wrap { max-width: 1200px; margin: 0 auto; }\n    .num { font-variant-numeric: tabular-nums; }\n    .up { color: var(--up) !important; }\n    .dn { color: var(--dn) !important; }\n    .flat { color: var(--txt-3) !important; }\n\n    /* Top Header */\n    .top-bar {\n      display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;\n      background: linear-gradient(155deg, rgba(248,207,92,0.12) 0%, rgba(14,17,26,0.96) 45%);\n      border: 1px solid var(--border); border-radius: 14px; padding: 12px 14px; margin-bottom: 10px;\n      box-shadow: 0 8px 24px rgba(0,0,0,0.45);\n    }\n    .title { font-size: 16.5px; font-weight: 900; color: var(--gold-2); letter-spacing: 0.2px; }\n    .meta { font-size: 11.2px; color: var(--txt-3); margin-top: 3px; line-height: 1.45; }\n    .top-acts { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }\n    .back-btn {\n      text-decoration: none; background: var(--gold-grad); color: #161003; font-weight: 900;\n      font-size: 12.2px; padding: 7px 13px; border-radius: 9px; white-space: nowrap; border: none; cursor: pointer;\n    }\n    .act-pill {\n      background: var(--card-2); color: var(--gold-2); border: 1px solid var(--border);\n      font-size: 11.5px; font-weight: 800; padding: 6px 11px; border-radius: 8px; cursor: pointer; white-space: nowrap;\n    }\n    .act-pill:hover { background: var(--elev); }\n    .act-pill.green { color: #6ee7b7; border-color: rgba(52,211,153,0.45); background: rgba(16,185,129,0.12); }\n    .act-pill.red { color: #fda4af; border-color: rgba(244,63,94,0.42); background: rgba(244,63,94,0.12); }\n    .act-pill.radar-hi {\n      color: #6ee7b7; border-color: rgba(52, 211, 153, 0.58);\n      background: linear-gradient(135deg, rgba(16, 185, 129, 0.20), rgba(56, 189, 248, 0.14));\n    }\n    .row-btn.radar {\n      color: #6ee7b7; border-color: rgba(52, 211, 153, 0.48); background: rgba(16, 185, 129, 0.13);\n    }\n    html[data-theme="capybara_lulu"] .act-pill.radar-hi,\n    html[data-theme="smartisan_os"] .act-pill.radar-hi,\n    html[data-theme="apple_ios"] .act-pill.radar-hi,\n    html[data-theme="capybara_lulu"] .row-btn.radar,\n    html[data-theme="smartisan_os"] .row-btn.radar,\n    html[data-theme="apple_ios"] .row-btn.radar {\n      color: #065f46 !important; background: #dcfce7 !important; border-color: #34d399 !important;\n    }\n    tr.row-focus td {\n      background: rgba(248, 207, 92, 0.16) !important;\n      border-top: 1px solid rgba(248, 207, 92, 0.55);\n      border-bottom: 1px solid rgba(248, 207, 92, 0.55);\n    }\n    .m-card.is-focus, .stl-card.is-focus {\n      border: 1.5px solid var(--gold) !important;\n      box-shadow: 0 0 0 2px rgba(248, 207, 92, 0.22);\n    }\n    .fwd-focus-bar {\n      display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;\n      background: linear-gradient(90deg, rgba(16, 185, 129, 0.14), rgba(248, 207, 92, 0.10));\n      border: 1px solid rgba(52, 211, 153, 0.52); border-radius: 11px;\n      padding: 8px 12px; margin-bottom: 10px; font-size: 11.8px;\n    }\n\n    /* 3-Tab Switcher */\n    .hub-tabs {\n      display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px;\n      background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 5px; margin-bottom: 12px;\n    }\n    .hub-tab {\n      border: 1px solid transparent; background: transparent; color: var(--txt-2);\n      padding: 9px 6px; border-radius: 9px; font-size: 12.6px; font-weight: 900; cursor: pointer;\n      display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; text-align: center;\n    }\n    .hub-tab .t-sub { font-size: 10px; font-weight: 700; color: var(--txt-3); }\n    .hub-tab.active {\n      background: var(--gold-grad); color: #171003; border-color: #fff3c4;\n      box-shadow: 0 3px 12px rgba(246,196,69,0.28);\n    }\n    .hub-tab.active .t-sub { color: #3b2805; font-weight: 800; }\n\n    /* Section Card */\n    .sec {\n      background: var(--card); border: 1px solid var(--border); border-radius: 14px;\n      padding: 13px; margin-bottom: 14px; position: relative;\n    }\n    .sec-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }\n    .sec-t { font-size: 14.8px; font-weight: 900; color: var(--gold); }\n    .sec-tools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }\n\n    /* KPI Grid */\n    .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-bottom: 11px; }\n    .kpi { background: var(--card-2); border: 1px solid var(--border-sub); border-radius: 10px; padding: 9px 11px; }\n    .kpi-k { font-size: 10.6px; color: var(--txt-3); font-weight: 700; }\n    .kpi-v { font-size: 18.5px; font-weight: 900; margin-top: 3px; }\n\n    /* Desktop Wide Table */\n    .tbl-wrap { overflow-x: auto; border: 1px solid var(--border-sub); border-radius: 10px; background: #090c13; }\n    table { width: 100%; border-collapse: collapse; min-width: 660px; font-size: 12px; }\n    th, td { padding: 9px 7px; border-bottom: 1px solid rgba(255,255,255,0.06); text-align: center; vertical-align: middle; }\n    th { background: #121726; color: var(--txt-3); font-size: 11px; font-weight: 800; white-space: nowrap; }\n    th:first-child, td:first-child { text-align: left; padding-left: 10px; }\n    tr.row-open td { background: rgba(56, 189, 248, 0.08); }\n    tr.row-test td { opacity: 0.66; }\n    .sub { font-size: 10px; color: var(--txt-3); margin-top: 2px; }\n    .badge { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.2px; font-weight: 800; white-space: nowrap; }\n    .badge.open { background: rgba(56,189,248,0.18); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.45); }\n    .badge.closed { background: rgba(148,163,184,0.15); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.35); }\n    .badge.test { background: rgba(245,158,11,0.18); color: #fcd34d; border: 1px solid rgba(245,158,11,0.45); }\n    .sys-tag { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 10.2px; font-weight: 800; background: rgba(248,207,92,0.14); color: var(--gold-2); border: 1px solid rgba(248,207,92,0.35); white-space: nowrap; }\n    .day-pill { display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 10.5px; font-weight: 900; background: rgba(16,185,129,0.16); color: #6ee7b7; border: 1px solid rgba(52,211,153,0.40); white-space: nowrap; }\n    .row-btn {\n      background: var(--card-2); color: var(--txt-2); border: 1px solid rgba(255,255,255,0.15);\n      border-radius: 6px; padding: 3px 7px; font-size: 10.8px; font-weight: 800; cursor: pointer; margin: 1px;\n    }\n    .row-btn.edit { color: var(--gold-2); border-color: rgba(248,207,92,0.4); }\n    .row-btn.del { color: #fda4af; border-color: rgba(244,63,94,0.4); }\n    .empty { padding: 22px; color: var(--txt-3); text-align: center !important; font-size: 12.5px; }\n\n    /* Settlement Progress Bars */\n    .stl-modes { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin-bottom: 10px; }\n    .stl-m-btn {\n      background: var(--card-2); border: 1px solid var(--border-sub); color: var(--txt-2);\n      border-radius: 9px; padding: 7px 6px; font-size: 11.4px; font-weight: 800; cursor: pointer; text-align: center;\n    }\n    .stl-m-btn.active { border-color: var(--gold); background: rgba(248,207,92,0.16); color: var(--gold-2); }\n    .stl-card {\n      background: var(--card-2); border: 1px solid var(--border-sub); border-radius: 10px;\n      padding: 9px 11px; margin-bottom: 7px;\n    }\n    .stl-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }\n    .stl-bar-bg { height: 7px; border-radius: 99px; background: rgba(255,255,255,0.07); overflow: hidden; margin-top: 6px; }\n    .stl-bar-fill { height: 100%; border-radius: 99px; }\n\n    /* Mobile / Fold8 Ultra Outer Narrow Screen Cards */\n    .mob-cards { display: none; }\n    .m-card {\n      background: var(--card-2); border: 1px solid rgba(248,207,92,0.22); border-radius: 11px;\n      padding: 10px 11px; margin-bottom: 8px;\n    }\n    .m-card.is-open { border-color: rgba(56,189,248,0.5); background: linear-gradient(160deg, rgba(56,189,248,0.10), var(--card-2)); }\n    .mc-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 6px; }\n    .mc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; font-size: 11.4px; color: var(--txt-2); }\n    .mc-acts { display: flex; justify-content: flex-end; gap: 6px; margin-top: 8px; padding-top: 7px; border-top: 1px dashed rgba(255,255,255,0.08); flex-wrap: wrap; }\n\n    /* Modals */\n    .modal-bg {\n      display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.78); z-index: 999;\n      align-items: center; justify-content: center; padding: 12px;\n    }\n    .modal-bg.show { display: flex; }\n    .modal {\n      background: #111522; border: 1px solid var(--border); border-radius: 14px;\n      width: 100%; max-width: 520px; max-height: 90vh; overflow-y: auto; padding: 14px;\n      box-shadow: 0 18px 50px rgba(0,0,0,0.75);\n    }\n    .modal h3 { margin: 0 0 10px 0; font-size: 15px; color: var(--gold-2); display: flex; justify-content: space-between; align-items: center; }\n    .f-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }\n    .f-item label { display: block; font-size: 11px; color: var(--txt-3); margin-bottom: 3px; font-weight: 700; }\n    .f-item input, .f-item select, textarea {\n      width: 100%; background: #090c14; color: var(--txt-1); border: 1px solid rgba(255,255,255,0.16);\n      border-radius: 8px; padding: 7px 9px; font-size: 12.5px;\n    }\n    .toast {\n      position: fixed; bottom: 24px; left: 50%; transform: translateX(-50%);\n      background: rgba(17,21,34,0.96); border: 1px solid var(--gold); color: var(--gold-2);\n      padding: 8px 15px; border-radius: 99px; font-size: 12px; font-weight: 800; z-index: 2000; display: none;\n      box-shadow: 0 8px 24px rgba(0,0,0,0.6); white-space: nowrap; max-width: 94vw; overflow: hidden; text-overflow: ellipsis;\n    }\n    .arch-fold { margin-top: 10px; background: var(--card-2); border: 1px dashed var(--border); border-radius: 10px; padding: 8px 11px; }\n    .arch-fold summary { cursor: pointer; font-size: 11.8px; font-weight: 800; color: var(--gold); }\n    .risk-foot { font-size: 10.5px; color: var(--txt-3); text-align: center; margin-top: 10px; line-height: 1.5; }\n\n    /* Samsung Galaxy Z Fold8 Ultra Folded Narrow Outer Screen (<= 540px) */\n    @media screen and (max-width: 540px) {\n      body { padding: 7px 7px calc(32px + env(safe-area-inset-bottom, 0px)) 7px; }\n      .top-bar { padding: 10px 11px; }\n      .title { font-size: 14.6px; }\n      .top-acts { width: 100%; justify-content: space-between; }\n      .hub-tabs { gap: 4px; padding: 4px; }\n      .hub-tab { font-size: 11.4px; padding: 8px 3px; }\n      .hub-tab .t-sub { font-size: 9.2px; }\n      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }\n      .kpi-v { font-size: 16.5px; }\n      .stl-modes { grid-template-columns: repeat(2, minmax(0, 1fr)); }\n      .desk-tbl { display: none !important; }\n      .mob-cards { display: block !important; }\n      .f-grid { grid-template-columns: 1fr; }\n    }\n\n    /* V46.2 向前分账中心 7 大主题与主站 100% 实时同步 */\n    html[data-theme="capybara_lulu"] {\n      --bg: #fff8ec; --card: #ffffff; --card-2: #fff3dc; --elev: #ffe7bf;\n      --gold: #e86f16; --gold-2: #c9580a; --gold-grad: linear-gradient(135deg, #ffb649 0%, #ff8524 54%, #e26412 100%);\n      --border: rgba(206, 123, 75, 0.28); --border-sub: rgba(206, 123, 75, 0.15);\n      --txt-1: #2a1d15; --txt-2: #5c4231; --txt-3: #96735a; --up: #df3442; --dn: #1b9a54;\n    }\n    html[data-theme="smartisan_os"] {\n      --bg: #e8e2d5; --card: #fcf9f2; --card-2: #f4efe4; --elev: #eae2d3;\n      --gold: #c83229; --gold-2: #a3221a; --gold-grad: linear-gradient(180deg, #df4940 0%, #c12e25 100%);\n      --border: #cfc4b0; --border-sub: #e3dacb;\n      --txt-1: #2b241e; --txt-2: #574c41; --txt-3: #8a7d70; --up: #c92a2a; --dn: #1d7c46;\n    }\n    html[data-theme="apple_ios"] {\n      --bg: #f2f2f7; --card: #ffffff; --card-2: #f7f7fa; --elev: #ececf1;\n      --gold: #007aff; --gold-2: #005ecb; --gold-grad: linear-gradient(180deg, #1a88ff 0%, #007aff 100%);\n      --border: rgba(60, 60, 67, 0.15); --border-sub: rgba(60, 60, 67, 0.08);\n      --txt-1: #1c1c1e; --txt-2: #3c3c43; --txt-3: #8e8e93; --up: #ff3b30; --dn: #1d9e4b;\n    }\n    html[data-theme="android_m3"] {\n      --bg: #111318; --card: #1d2026; --card-2: #262931; --elev: #30343e;\n      --gold: #a8c7fa; --gold-2: #c2e7ff; --gold-grad: linear-gradient(135deg, #b8d3ff 0%, #8ab4f8 100%);\n      --border: rgba(196, 198, 208, 0.16); --border-sub: rgba(196, 198, 208, 0.08);\n      --txt-1: #e3e5ec; --txt-2: #c4c7d0; --txt-3: #8e929e; --up: #ff6b78; --dn: #4ce098;\n    }\n    html[data-theme="windows_fluent"] {\n      --bg: #202020; --card: #2b2b2b; --card-2: #323232; --elev: #3b3b3b;\n      --gold: #60cdff; --gold-2: #99e0ff; --gold-grad: linear-gradient(180deg, #6bd2ff 0%, #0078d4 100%);\n      --border: rgba(255, 255, 255, 0.10); --border-sub: rgba(255, 255, 255, 0.06);\n      --txt-1: #ffffff; --txt-2: #d6d6d6; --txt-3: #9e9e9e; --up: #ff5c6c; --dn: #3dd68c;\n    }\n    html[data-theme="crimson_black"] {\n      --bg: #070607; --card: #110d10; --card-2: #191216; --elev: #23181e;\n      --gold: #ff4769; --gold-2: #fda4af; --gold-grad: linear-gradient(135deg, #ff5474 0%, #e11d48 56%, #9f1239 100%);\n      --border: rgba(225, 29, 72, 0.30); --border-sub: rgba(255, 255, 255, 0.07);\n      --txt-1: #fafafa; --txt-2: #dcd4d7; --txt-3: #96898e; --up: #ff4769; --dn: #2cd488;\n    }\n    html:not([data-theme="obsidian_gold"]) .top-bar {\n      background: var(--card) !important;\n      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.08) !important;\n    }\n    html[data-theme="smartisan_os"] .top-bar {\n      background: linear-gradient(180deg, #3b3531 0%, #2a2522 100%) !important;\n      border-color: #1c1816 !important;\n    }\n    html[data-theme="smartisan_os"] .top-bar .title { color: #f7f3eb !important; }\n    html[data-theme="smartisan_os"] .top-bar .meta { color: #b5aaa0 !important; }\n    html[data-theme="capybara_lulu"] .back-btn,\n    html[data-theme="smartisan_os"] .back-btn,\n    html[data-theme="apple_ios"] .back-btn,\n    html[data-theme="crimson_black"] .back-btn { color: #ffffff !important; }\n    html[data-theme="capybara_lulu"] .act-pill.green,\n    html[data-theme="smartisan_os"] .act-pill.green,\n    html[data-theme="apple_ios"] .act-pill.green { color: #166534 !important; background: #dcfce7 !important; border-color: #86efac !important; }\n    html[data-theme="capybara_lulu"] .act-pill.red,\n    html[data-theme="smartisan_os"] .act-pill.red,\n    html[data-theme="apple_ios"] .act-pill.red { color: #be123c !important; background: #ffe4e6 !important; border-color: #fda4af !important; }\n\n  </style>\n</head>\n<body>\n  <div class="wrap" id="forwardCaptureRoot">\n    <div class="top-bar">\n      <div>\n        <div class="title">📊 向前分账中心 V45.2 · 实盘实时账本 × 战绩时段结算 × 精品5日追踪</div>\n        <div class="meta" id="topMetaLine">基准日：__TRADE_DATE__ ｜ 更新：__NOW_STR__ ｜ 持仓交割永久留存 · 支持逐笔改价删测试单 · Fold8双屏自适应</div>\n      </div>\n      <div class="top-acts" data-html2canvas-ignore="true">\n        <button type="button" class="act-pill radar-hi" id="btnFwdTopRadar" onclick="openRadarFromForward()" title="携带在持成本或焦点股直达 FlowRadar V2.0 主力意图实时雷达">📡 主力雷达 ↗</button><button type="button" class="act-pill" onclick="openDoctorFromForward()" title="直达 300 日筹码深诊终端">🩺 筹码深诊 ↗</button><button type="button" class="act-pill" onclick="refreshAllLiveQuotes(true)">⚡ 刷实时价</button>\n        <button type="button" class="act-pill" onclick="openCopyShareModal(ACTIVE_TAB)">📋 4模式复制</button>\n        <button type="button" class="act-pill" onclick="captureTabScreenshot(ACTIVE_TAB)">📸 高清截图</button>\n        <a class="back-btn" href="./index.html">← 返回驾驶舱</a>\n      </div>\n    </div>\n\n    <div id="fwdFocusBar" class="fwd-focus-bar num" data-html2canvas-ignore="true" style="display:none;"></div>\n    <div class="hub-tabs" data-html2canvas-ignore="true">\n      <button type="button" class="hub-tab active" id="tabBtn_ledger" onclick="switchHubTab(\'ledger\')">\n        <span>📒 实盘实时账本</span>\n        <span class="t-sub" id="tabSub_ledger">可改价·可删测试单</span>\n      </button>\n      <button type="button" class="hub-tab" id="tabBtn_settlement" onclick="switchHubTab(\'settlement\')">\n        <span>📊 战绩与时段结算</span>\n        <span class="t-sub" id="tabSub_settlement">昨选4时段+分轨胜率</span>\n      </button>\n      <button type="button" class="hub-tab" id="tabBtn_watch5d" onclick="switchHubTab(\'watch5d\')">\n        <span>🔭 精品股5日追踪</span>\n        <span class="t-sub" id="tabSub_watch5d">D1~D5满5天毕业</span>\n      </button>\n    </div>\n\n    <!-- TAB 1: 实盘实时账本（彻底替换旧 V31.6 静态账本，100%继承历史持仓与交割单） -->\n    <div class="sec" id="sec_ledger">\n      <div class="sec-hd">\n        <div>\n          <div class="sec-t">💼 一、我的实盘持仓与交割实时账本（永久保存 · 支持逐笔改价与删测试单）</div>\n          <div class="sub" id="ledgerSubStat">正在同步实盘记录…</div>\n        </div>\n        <div class="sec-tools" data-html2canvas-ignore="true">\n          <button type="button" class="act-pill green" onclick="openEditRecordModal(\'\')">➕ 补录实盘单</button>\n          <button type="button" class="act-pill red" onclick="purgeAllTestRecords()">🧹 清测试单</button>\n          <button type="button" class="act-pill" onclick="openCopyShareModal(\'ledger\')">📋 复制账本</button>\n          <button type="button" class="act-pill" onclick="captureTabScreenshot(\'ledger\')">📸 截图账本</button>\n        </div>\n      </div>\n      <div class="kpi-grid" id="ledgerKpiGrid"></div>\n      <div class="tbl-wrap desk-tbl">\n        <table>\n          <thead>\n            <tr><th>股票 / 策略轨道</th><th>状态</th><th>买入价 / 日期</th><th>现价 / 卖出价</th><th>净收益率(扣费) / 最高</th><th>备注</th><th data-html2canvas-ignore="true">管理 / 分享</th></tr>\n          </thead>\n          <tbody id="ledgerTbody"></tbody>\n        </table>\n      </div>\n      <div class="mob-cards" id="ledgerMobCards"></div>\n      <div class="risk-foot">注：净收益率已统一扣除 0.20% 双边佣金印花税摩擦；修改或删除后自动双向同步 GitHub 云端三账本。个人复盘记录，不构成投资建议。</div>\n    </div>\n\n    <!-- TAB 2: 战绩统计与昨选今日 4 时段动态结算 -->\n    <div class="sec" id="sec_settlement" style="display:none;">\n      <div class="sec-hd">\n        <div>\n          <div class="sec-t">📊 二、昨选今日 4 时段动态战绩结算 × 实盘分策略复利统计</div>\n          <div class="sub" id="stlSubStat">零水分实盘口径：严格区分 09:25~10:30 黄金买窗与 10:30 后死水禁买区</div>\n        </div>\n        <div class="sec-tools" data-html2canvas-ignore="true">\n          <button type="button" class="act-pill" onclick="openCopyShareModal(\'settlement\')">📋 复制战绩</button>\n          <button type="button" class="act-pill" onclick="captureTabScreenshot(\'settlement\')">📸 截图战绩</button>\n        </div>\n      </div>\n      <div class="stl-modes" data-html2canvas-ignore="true" id="stlModeBar">\n        <button type="button" class="stl-m-btn active" data-m="GOLD_0925" onclick="setStlMode(\'GOLD_0925\')">🥇 09:25~09:35 黄金直买</button>\n        <button type="button" class="stl-m-btn" data-m="PB_1030" onclick="setStlMode(\'PB_1030\')">🥈 09:30~10:30 分歧接回</button>\n        <button type="button" class="stl-m-btn" data-m="DEAD_AFTER" onclick="setStlMode(\'DEAD_AFTER\')">🚫 10:30后 死水反面教材</button>\n        <button type="button" class="stl-m-btn" data-m="LOW_THEORY" onclick="setStlMode(\'LOW_THEORY\')">📐 全天最低~现价 振幅包络</button>\n      </div>\n      <div class="kpi-grid" id="stlKpiGrid"></div>\n      <div id="stlListStage"></div>\n\n      <div style="margin-top:16px;padding-top:12px;border-top:1px solid rgba(248,207,92,0.22);">\n        <div class="sec-t" style="margin-bottom:8px;font-size:13.8px;">🏆 实盘账本 · 分策略轨道胜率与净收益统计</div>\n        <div class="tbl-wrap desk-tbl">\n          <table>\n            <thead><tr><th>策略轨道</th><th>总笔数(含在持)</th><th>已平仓胜率</th><th>累计净收益</th><th>单笔平均净盈</th><th>最优单笔</th></tr></thead>\n            <tbody id="stratStatTbody"></tbody>\n          </table>\n        </div>\n        <div class="mob-cards" id="stratStatMob"></div>\n      </div>\n      <div class="risk-foot">个人量化策略时段跟踪与实盘统计，历史战绩不代表未来收益，不构成任何投资建议。</div>\n    </div>\n\n    <!-- TAB 3: 精品股 5 日滚动追踪池 -->\n    <div class="sec" id="sec_watch5d" style="display:none;">\n      <div class="sec-hd">\n        <div>\n          <div class="sec-t">🔭 三、每日精选精品股 · 5 日滚动追踪池（D1~D5 逐日记录 · 第 6 日自动毕业归档）</div>\n          <div class="sub" id="w5dSubStat">自动收录四线与三核精选标的，跟踪满 5 个交易日验证持续爆发力</div>\n        </div>\n        <div class="sec-tools" data-html2canvas-ignore="true">\n          <button type="button" class="act-pill" onclick="openCopyShareModal(\'watch5d\')">📋 复制5日池</button>\n          <button type="button" class="act-pill" onclick="captureTabScreenshot(\'watch5d\')">📸 截图5日池</button>\n        </div>\n      </div>\n      <div class="kpi-grid" id="w5dKpiGrid"></div>\n      <div class="tbl-wrap desk-tbl">\n        <table>\n          <thead>\n            <tr><th>股票 / 行业</th><th>入选体系 / 基准价</th><th>进度</th><th>D1</th><th>D2</th><th>D3</th><th>D4</th><th>D5</th><th>5日累计 / 最高</th><th data-html2canvas-ignore="true">雷达 / 复制</th></tr>\n          </thead>\n          <tbody id="w5dTbody"></tbody>\n        </table>\n      </div>\n      <div class="mob-cards" id="w5dMobCards"></div>\n      <div id="w5dArchiveBox"></div>\n      <div class="risk-foot">满 5 个交易日后于第 6 个交易日自动移入历史毕业统计档案。仅作量化复盘参考，不构成投资建议。</div>\n    </div>\n  </div>\n\n  <!-- 逐笔修改 / 补录实盘单弹窗 -->\n  <div class="modal-bg" id="editRecModal" onclick="if(event.target===this)closeModal(\'editRecModal\')">\n    <div class="modal" onclick="event.stopPropagation()">\n      <h3><span id="editRecTitle">✏️ 修改实盘账本记录</span><button class="row-btn" onclick="closeModal(\'editRecModal\')">✕</button></h3>\n      <input type="hidden" id="er_id">\n      <div class="f-grid">\n        <div class="f-item"><label>股票代码 (6位)</label><input type="text" id="er_code" maxlength="6" placeholder="如 603662"></div>\n        <div class="f-item"><label>股票名称</label><input type="text" id="er_name" placeholder="如 柯力传感"></div>\n        <div class="f-item"><label>状态</label>\n          <select id="er_status" onchange="toggleSellInputs()">\n            <option value="OPEN">在持中 (实时刷浮盈)</option>\n            <option value="CLOSED">已平仓 (结算净收益)</option>\n          </select>\n        </div>\n        <div class="f-item"><label>所属策略轨道</label><input type="text" id="er_strategy" placeholder="如 P4四核起势 / P1首板 / 实盘持仓"></div>\n        <div class="f-item"><label>买入均价 (元)</label><input type="number" step="0.001" id="er_buy_px"></div>\n        <div class="f-item"><label>买入日期</label><input type="date" id="er_buy_dt"></div>\n        <div class="f-item" id="er_sell_px_wrap"><label>卖出均价 (元)</label><input type="number" step="0.001" id="er_sell_px"></div>\n        <div class="f-item" id="er_sell_dt_wrap"><label>卖出日期</label><input type="date" id="er_sell_dt"></div>\n      </div>\n      <div class="f-item" style="margin-bottom:8px;"><label>备注说明</label><input type="text" id="er_note" placeholder="如 +3.5%卖半锁利 / 实盘交割"></div>\n      <label style="display:inline-flex;align-items:center;gap:6px;font-size:11.8px;color:#fcd34d;margin-bottom:12px;cursor:pointer;">\n        <input type="checkbox" id="er_is_test"> 标记为「测试单」（不计入正式胜率与累计净收益，可一键清理）\n      </label>\n      <div style="display:flex;justify-content:flex-end;gap:8px;">\n        <button type="button" class="act-pill" onclick="closeModal(\'editRecModal\')">取消</button>\n        <button type="button" class="back-btn" id="btnSaveRec" onclick="saveRecordChanges()">💾 保存并同步云端</button>\n      </div>\n    </div>\n  </div>\n\n  <!-- 4模式复制与下载 TXT 弹窗 -->\n  <div class="modal-bg" id="copyModal" onclick="if(event.target===this)closeModal(\'copyModal\')">\n    <div class="modal" onclick="event.stopPropagation()">\n      <h3><span id="copyModalTitle">📋 4模式复制与导出中心</span><button class="row-btn" onclick="closeModal(\'copyModal\')">✕</button></h3>\n      <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin-bottom:9px;">\n        <button type="button" class="act-pill" id="cm_full" onclick="setCopyMode(\'full\')">① 详细复盘文本</button>\n        <button type="button" class="act-pill" id="cm_min" onclick="setCopyMode(\'min\')">② 精简名+代码</button>\n        <button type="button" class="act-pill" id="cm_codes" onclick="setCopyMode(\'codes\')">③ 纯6位代码(导看盘)</button>\n        <button type="button" class="act-pill" onclick="closeModal(\'copyModal\');captureTabScreenshot(COPY_SCOPE)">④ 生成高清合规长图</button>\n      </div>\n      <textarea id="copyTextarea" rows="10" readonly style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:11.5px;line-height:1.48;margin-bottom:10px;"></textarea>\n      <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">\n        <button type="button" class="act-pill green" onclick="downloadCopyTxt()">📥 下载 .TXT 文件</button>\n        <div style="display:flex;gap:7px;">\n          <button type="button" class="act-pill" onclick="closeModal(\'copyModal\')">关闭</button>\n          <button type="button" class="back-btn" onclick="doCopyTextarea()">📋 一键复制文本</button>\n        </div>\n      </div>\n    </div>\n  </div>\n\n  <!-- 高清截图预览弹窗 -->\n  <div class="modal-bg" id="shotPreviewModal" onclick="if(event.target===this)closeModal(\'shotPreviewModal\')">\n    <div class="modal" style="max-width:680px;" onclick="event.stopPropagation()">\n      <h3><span>📸 高清合规长图已生成（长按图片或点下载保存相册）</span><button class="row-btn" onclick="closeModal(\'shotPreviewModal\')">✕</button></h3>\n      <div style="text-align:center;max-height:66vh;overflow-y:auto;background:#05060a;padding:6px;border-radius:9px;border:1px solid rgba(255,255,255,0.08);">\n        <img id="shotPreviewImg" src="" alt="screenshot" style="max-width:100%;border-radius:8px;">\n      </div>\n      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:10px;">\n        <button type="button" class="act-pill" onclick="closeModal(\'shotPreviewModal\')">关闭</button>\n        <a id="shotDownloadLink" class="back-btn" download="向前分账战绩图.png" href="#">💾 保存高清图片</a>\n      </div>\n    </div>\n  </div>\n\n  <div class="toast" id="toastBox"></div>\n\n  <script>\n    const INITIAL_PAYLOAD = __INITIAL_FORWARD_PAYLOAD__;\n    let JOURNAL_RECS = Array.isArray((INITIAL_PAYLOAD.journal || {}).records) ? INITIAL_PAYLOAD.journal.records : [];\n    let WATCH_DB = INITIAL_PAYLOAD.watch_db || { active: [], archived_stats: {}, recent_archived: [] };\n    let DASH_STATE = INITIAL_PAYLOAD.state_lite || { rows: [], trade_date: INITIAL_PAYLOAD.trade_date || "" };\n    let LIVE_QT = {};\n    let ACTIVE_TAB = "ledger";\n    let STL_MODE = "GOLD_0925";\n    let COPY_SCOPE = "ledger";\n    let COPY_MODE = "full";\n    let FOCUS_CODE = "";\n    let FOCUS_SCROLLED = false;\n    const FWD_MAINBOARD_RE = /^(600|601|603|605|000|001|002|003)\\d{3}$/;\n    const STORAGE_RADAR_HOLD_COST_KEY = "DWL_FLOW_RADAR_HOLD_COST_V1";\n    const STORAGE_RADAR_LAST_CODE_KEY = "DWL_RADAR_LAST_FOCUS_CODE";\n    const STORAGE_RADAR_LAST_TS_KEY = "DWL_RADAR_LAST_FOCUS_TS";\n\n    function isRadarMainboardFwd(code, name) {\n      const c = String(code || "").trim();\n      if (!FWD_MAINBOARD_RE.test(c)) return false;\n      const nm = String(name || "").toUpperCase().replace(/\\s+/g, "");\n      if (nm && (nm.includes("ST") || nm.includes("退"))) return false;\n      return true;\n    }\n\n    function findOpenBuyPriceInLedger(code) {\n      const c = String(code || "").trim();\n      if (!c) return 0;\n      const hit = (JOURNAL_RECS || []).find(x => x && x.status === "OPEN" && !x.is_test && String(x.code || "").trim() === c && sf(x.buy_price, 0) > 0);\n      if (hit) return sf(hit.buy_price, 0);\n      const rowHit = ((DASH_STATE && DASH_STATE.rows) || []).find(r => r && String(r.code || "").trim() === c && sf(r.hold_cost, 0) > 0);\n      if (rowHit) return sf(rowHit.hold_cost, 0);\n      return 0;\n    }\n\n    function resolveStockNameFwd(code) {\n      const c = String(code || "").trim();\n      if (!c) return "";\n      const jHit = (JOURNAL_RECS || []).find(x => x && String(x.code || "").trim() === c && x.name && x.name !== c);\n      if (jHit) return String(jHit.name).trim();\n      const wHit = ((WATCH_DB && WATCH_DB.active) || []).find(x => x && String(x.code || "").trim() === c && x.name && x.name !== c);\n      if (wHit) return String(wHit.name).trim();\n      const dHit = ((DASH_STATE && DASH_STATE.rows) || []).find(x => x && String(x.code || "").trim() === c && x.name && x.name !== c);\n      if (dHit) return String(dHit.name).trim();\n      return "";\n    }\n\n    function recordFwdCrossHandoff(code, name) {\n      const c = String(code || "").trim();\n      if (!/^\\d{6}$/.test(c)) return;\n      try {\n        if (isRadarMainboardFwd(c, name || resolveStockNameFwd(c))) {\n          localStorage.setItem(STORAGE_RADAR_LAST_CODE_KEY, c);\n          localStorage.setItem(STORAGE_RADAR_LAST_TS_KEY, String(Date.now()));\n        }\n      } catch (_) {}\n    }\n\n    function syncLedgerHoldingsToRadarCache(deletedOpenCode = "", updatedOpenRec = null) {\n      try { localStorage.setItem("dwl_forward_journal_cache_v45", JSON.stringify(JOURNAL_RECS || [])); } catch (_) {}\n      try {\n        const mp = JSON.parse(localStorage.getItem(STORAGE_RADAR_HOLD_COST_KEY) || "{}") || {};\n        let dirty = false;\n        if (deletedOpenCode && FWD_MAINBOARD_RE.test(deletedOpenCode)) {\n          mp[deletedOpenCode] = 0;\n          dirty = true;\n        }\n        if (updatedOpenRec && updatedOpenRec.code && FWD_MAINBOARD_RE.test(updatedOpenRec.code)) {\n          if (updatedOpenRec.status === "OPEN" && !updatedOpenRec.is_test && sf(updatedOpenRec.buy_price, 0) > 0) {\n            mp[updatedOpenRec.code] = Number(sf(updatedOpenRec.buy_price).toFixed(3));\n            dirty = true;\n          } else if (updatedOpenRec.status === "CLOSED" && findOpenBuyPriceInLedger(updatedOpenRec.code) <= 0) {\n            mp[updatedOpenRec.code] = 0;\n            dirty = true;\n          }\n        }\n        if (dirty) localStorage.setItem(STORAGE_RADAR_HOLD_COST_KEY, JSON.stringify(mp));\n      } catch (_) {}\n    }\n\n    function getRecentRadarMainboardFwd() {\n      try {\n        const rc = String(localStorage.getItem(STORAGE_RADAR_LAST_CODE_KEY) || "").trim();\n        const ts = Number(localStorage.getItem(STORAGE_RADAR_LAST_TS_KEY) || "0");\n        if (FWD_MAINBOARD_RE.test(rc) && (!ts || (Date.now() - ts) < 36 * 3600 * 1000)) return rc;\n      } catch (_) {}\n      const openMain = (JOURNAL_RECS || []).find(x => x && x.status === "OPEN" && !x.is_test && isRadarMainboardFwd(x.code, x.name));\n      return openMain ? String(openMain.code).trim() : "";\n    }\n\n    function openRadarFromForward(optCode, optCost, optName) {\n      const c = String(optCode || FOCUS_CODE || getRecentRadarMainboardFwd() || "").trim();\n      const nm = String(optName || resolveStockNameFwd(c) || "");\n      if (c && isRadarMainboardFwd(c, nm)) {\n        recordFwdCrossHandoff(c, nm);\n        const cost = (optCost != null && !isNaN(Number(optCost))) ? Number(optCost) : findOpenBuyPriceInLedger(c);\n        let url = "./radar.html?code=" + encodeURIComponent(c);\n        if (cost > 0) url += "&cost=" + encodeURIComponent(cost);\n        location.href = url;\n        return;\n      }\n      const fb = getRecentRadarMainboardFwd();\n      const fallbackUrl = fb ? ("./radar.html?code=" + encodeURIComponent(fb)) : "./radar.html";\n      if (c) {\n        showToast("ℹ️ 主力雷达 V2.0 专攻沪深主板非ST，正在打开主板雷达监控池…", 1600);\n        setTimeout(() => { location.href = fallbackUrl; }, 450);\n      } else {\n        location.href = fallbackUrl;\n      }\n    }\n\n    function openDoctorFromForward(optCode, optCost) {\n      const openAny = (JOURNAL_RECS || []).find(x => x && x.status === "OPEN" && !x.is_test);\n      const c = String(optCode || FOCUS_CODE || getRecentRadarMainboardFwd() || (openAny && openAny.code) || "").trim();\n      if (!c) { location.href = "./doctor.html"; return; }\n      recordFwdCrossHandoff(c, resolveStockNameFwd(c));\n      const cost = (optCost != null && !isNaN(Number(optCost))) ? Number(optCost) : findOpenBuyPriceInLedger(c);\n      let url = "./doctor.html?code=" + encodeURIComponent(c) + "&mode=" + (cost > 0 ? "hold" : "general");\n      if (cost > 0) url += "&cost=" + encodeURIComponent(cost);\n      location.href = url;\n    }\n\n    function openPrefilledRecordModal(code) {\n      openEditRecordModal("");\n      const c = String(code || FOCUS_CODE || "").trim();\n      if (!c) return;\n      const nm = resolveStockNameFwd(c);\n      const cInp = document.getElementById("er_code");\n      const nInp = document.getElementById("er_name");\n      const stSel = document.getElementById("er_status");\n      if (cInp && !cInp.value) cInp.value = c;\n      if (nInp && !nInp.value && nm) nInp.value = nm;\n      if (stSel) { stSel.value = "OPEN"; toggleSellInputs(); }\n      const q = LIVE_QT[c];\n      const bpInp = document.getElementById("er_buy_px");\n      if (bpInp && !bpInp.value && q && q.px > 0) bpInp.value = q.px.toFixed(2);\n    }\n\n    function clearFwdFocusCode() {\n      FOCUS_CODE = "";\n      try { history.replaceState(null, "", "?tab=" + ACTIVE_TAB); } catch (_) {}\n      renderAllTabs();\n    }\n\n    function applyFwdFocusHighlights() {\n      document.querySelectorAll("tr.row-focus").forEach(el => el.classList.remove("row-focus"));\n      document.querySelectorAll(".is-focus").forEach(el => el.classList.remove("is-focus"));\n      if (!FOCUS_CODE) return;\n      document.querySelectorAll(\'[data-fcode="\' + FOCUS_CODE + \'"]\').forEach(el => {\n        const tr = el.closest("tr");\n        if (tr) tr.classList.add("row-focus");\n        const card = el.closest(".m-card, .stl-card");\n        if (card) card.classList.add("is-focus");\n      });\n    }\n\n    function scrollToFocusedCardOnce() {\n      if (!FOCUS_CODE || FOCUS_SCROLLED) return;\n      const targets = Array.from(document.querySelectorAll(\'[data-fcode="\' + FOCUS_CODE + \'"]\'));\n      const vis = targets.find(el => el.offsetParent !== null);\n      if (vis) {\n        FOCUS_SCROLLED = true;\n        setTimeout(() => {\n          try { vis.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (_) {}\n        }, 120);\n      }\n    }\n\n    function renderFwdFocusBar() {\n      applyFwdFocusHighlights();\n      const topBtn = document.getElementById("btnFwdTopRadar");\n      const tgt = FOCUS_CODE || getRecentRadarMainboardFwd();\n      if (topBtn) {\n        const tNm = resolveStockNameFwd(tgt);\n        const tCost = findOpenBuyPriceInLedger(tgt);\n        topBtn.textContent = tgt ? ("📡 主力雷达(" + (tNm || tgt) + (tCost > 0 ? "·在持" : "") + ") ↗") : "📡 主力雷达 ↗";\n      }\n      const bar = document.getElementById("fwdFocusBar");\n      if (!bar) return;\n      if (!FOCUS_CODE) { bar.style.display = "none"; bar.innerHTML = ""; return; }\n      const nm = resolveStockNameFwd(FOCUS_CODE) || FOCUS_CODE;\n      const cost = findOpenBuyPriceInLedger(FOCUS_CODE);\n      const inLedger = (JOURNAL_RECS || []).some(x => x && String(x.code || "").trim() === FOCUS_CODE);\n      const in5d = ((WATCH_DB && WATCH_DB.active) || []).some(x => x && String(x.code || "").trim() === FOCUS_CODE);\n      const statusTags = [];\n      if (cost > 0) statusTags.push("实盘在持(成本 " + cost.toFixed(2) + ")");\n      else if (inLedger) statusTags.push("已有历史交割");\n      if (in5d) statusTags.push("5日追踪在池");\n      if (!statusTags.length) statusTags.push("当前未录入账本");\n\n      bar.style.display = "flex";\n      bar.innerHTML = \'<div><b style="color:var(--gold-2);">🎯 跨舱联动定位：\' + esc(nm) + \' (\' + esc(FOCUS_CODE) + \')</b> · <span style="color:var(--txt-2);">\' + esc(statusTags.join(" · ")) + \'</span></div>\' +\n        \'<div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">\' +\n          \'<button type="button" class="row-btn radar" data-c="\' + esc(FOCUS_CODE) + \'" data-n="\' + esc(nm) + \'" onclick="openRadarFromForward(this.dataset.c, null, this.dataset.n)">📡 回主力雷达盯盘 ↗</button>\' +\n          \'<button type="button" class="row-btn" data-c="\' + esc(FOCUS_CODE) + \'" onclick="openDoctorFromForward(this.dataset.c)">🩺 300日筹码深诊 ↗</button>\' +\n          (!cost ? \'<button type="button" class="row-btn edit" data-c="\' + esc(FOCUS_CODE) + \'" onclick="openPrefilledRecordModal(this.dataset.c)">➕ 记入实盘单</button>\' : \'\') +\n          \'<button type="button" class="row-btn" onclick="clearFwdFocusCode()">✕ 取消高亮</button>\' +\n        \'</div>\';\n    }\n\n    function esc(s) {\n      return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");\n    }\n    function sf(v, d = 0) { const n = Number(v); return isNaN(n) ? d : n; }\n    function fmtPct(v) { const n = sf(v, 0); return (n > 0 ? "+" : "") + n.toFixed(2) + "%"; }\n    function pctCls(v) { const n = sf(v, 0); return n > 0 ? "up" : (n < 0 ? "dn" : "flat"); }\n    function showToast(msg, ms = 2600) {\n      const el = document.getElementById("toastBox");\n      if (!el) return;\n      el.textContent = msg;\n      el.style.display = "block";\n      clearTimeout(window.__toastT);\n      window.__toastT = setTimeout(() => { el.style.display = "none"; }, ms);\n    }\n    function openModal(id) { const el = document.getElementById(id); if (el) el.classList.add("show"); }\n    function closeModal(id) { const el = document.getElementById(id); if (el) el.classList.remove("show"); }\n\n    function getGhPat() {\n      for (const k of ["dwl_gh_pat", "DWL_GH_PAT", "gh_pat"]) {\n        try { const v = (localStorage.getItem(k) || "").trim(); if (v) return v; } catch (_) {}\n      }\n      return "";\n    }\n    function getGhRepo() {\n      for (const k of ["dwl_gh_repo", "DWL_GH_REPO"]) {\n        try { const v = (localStorage.getItem(k) || "").trim(); if (v && v.includes("/")) return v; } catch (_) {}\n      }\n      if (INITIAL_PAYLOAD.repo && INITIAL_PAYLOAD.repo.includes("/")) return INITIAL_PAYLOAD.repo;\n      const m = location.hostname.match(/^([^.]+)\\.github\\.io$/i);\n      const p = location.pathname.split("/").filter(Boolean)[0] || "D-WatchList";\n      return m ? `${m[1]}/${p}` : "zgdlg123-hub/D-WatchList";\n    }\n\n    function utf8ToB64(str) { return btoa(unescape(encodeURIComponent(str))); }\n    function b64ToUtf8(b64) { return decodeURIComponent(escape(atob(String(b64 || "").replace(/\\s+/g, "")))); }\n\n    async function ghGetJson(path, fallback) {\n      const pat = getGhPat(), repo = getGhRepo();\n      if (!pat || !repo) return fallback;\n      const r = await fetch(`https://api.github.com/repos/${repo}/contents/${path}?ref=main&_=${Date.now()}`, {\n        headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json" }, cache: "no-store"\n      });\n      if (r.status === 404) return fallback;\n      if (!r.ok) throw new Error(`读取 ${path} 失败(${r.status})`);\n      const j = await r.json();\n      return { data: JSON.parse(b64ToUtf8(j.content || "")), sha: j.sha };\n    }\n\n    async function ghUpdateJson(path, mutatorFn, msg, defaultVal) {\n      const pat = getGhPat(), repo = getGhRepo();\n      if (!pat || !repo) throw new Error("请先在主驾驶舱右上角绑定 GitHub 遥控钥匙(PAT)");\n      for (let att = 0; att < 3; att++) {\n        let cur = defaultVal, sha = undefined;\n        const got = await ghGetJson(path, null);\n        if (got && got.data !== undefined) { cur = got.data; sha = got.sha; }\n        const nextData = mutatorFn(JSON.parse(JSON.stringify(cur)));\n        const body = { message: msg, content: utf8ToB64(JSON.stringify(nextData, null, 2)), branch: "main" };\n        if (sha) body.sha = sha;\n        const putR = await fetch(`https://api.github.com/repos/${repo}/contents/${path}`, {\n          method: "PUT",\n          headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json", "Content-Type": "application/json" },\n          body: JSON.stringify(body)\n        });\n        if (putR.ok) return nextData;\n        if (putR.status === 409 || putR.status === 422) { await new Promise(r => setTimeout(r, 400)); continue; }\n        throw new Error(`写入 ${path} 失败(${putR.status})`);\n      }\n    }\n\n    function normalizeAndMergeRecords(journalList, ledgerList, dashRows) {\n      const byId = new Map();\n      const openByCode = new Map();\n      const pushRec = (raw) => {\n        if (!raw || !raw.code) return;\n        const c = String(raw.code).trim();\n        if (c.length !== 6) return;\n        const st = String(raw.status || (raw.sell_price ? "CLOSED" : "OPEN")).toUpperCase();\n        const bp = sf(raw.buy_price, sf(raw.hold_cost, 0));\n        if (bp <= 0) return;\n        const sp = st === "CLOSED" ? sf(raw.sell_price, sf(raw.last_price, bp)) : null;\n        const lp = sf(raw.last_price, sp || bp);\n        const pxNow = st === "OPEN" ? (LIVE_QT[c] ? LIVE_QT[c].px : lp) : sp;\n        const gross = ((pxNow - bp) / bp) * 100.0;\n        const net = (st === "CLOSED" && raw.net_pct != null && !raw._recalc) ? sf(raw.net_pct, gross - 0.20) : (gross - 0.20);\n        const pk = Math.max(bp, sf(raw.peak_price, pxNow), pxNow, LIVE_QT[c] ? LIVE_QT[c].high : 0);\n        const maxPct = Math.max(sf(raw.max_pct, 0), ((pk - bp) / bp) * 100.0);\n        const id = String(raw.id || (st === "OPEN" ? `HOLD_${raw.buy_date || ""}_${c}` : `TRD_${raw.sell_date || ""}_${c}_${Math.round(bp*100)}`));\n        const item = {\n          id, code: c, name: String(raw.name || c), status: st,\n          buy_date: String(raw.buy_date || raw.hold_date || INITIAL_PAYLOAD.trade_date || "").slice(0, 10),\n          buy_price: Number(bp.toFixed(3)),\n          sell_date: st === "CLOSED" ? String(raw.sell_date || INITIAL_PAYLOAD.trade_date || "").slice(0, 10) : "",\n          sell_price: st === "CLOSED" ? Number((sp || bp).toFixed(3)) : null,\n          last_price: Number((pxNow || bp).toFixed(2)),\n          peak_price: Number(pk.toFixed(3)),\n          max_pct: Number(maxPct.toFixed(2)),\n          gross_pct: Number(gross.toFixed(2)),\n          net_pct: Number(net.toFixed(2)),\n          strategy: String(raw.strategy || "实盘持仓"),\n          note: String(raw.note || (st === "OPEN" ? "在持实时追踪" : "实盘平仓")),\n          is_test: Boolean(raw.is_test || /测试|演练|模拟/.test(String(raw.note || ""))),\n        };\n        if (st === "OPEN") {\n          openByCode.set(c, item);\n          byId.set("OPEN_" + c, item);\n        } else {\n          const dedupeKey = `${c}_${item.sell_date}_${item.buy_price.toFixed(2)}_${(item.sell_price || 0).toFixed(2)}`;\n          if (!byId.has(dedupeKey) && !byId.has(id)) byId.set(id, item);\n        }\n      };\n\n      (journalList || []).forEach(pushRec);\n      (ledgerList || []).forEach(tr => pushRec(Object.assign({ status: "CLOSED" }, tr)));\n      (dashRows || []).forEach(r => {\n        if (r && sf(r.hold_cost, 0) > 0 && !openByCode.has(String(r.code).trim())) {\n          pushRec({\n            id: `HOLD_${r.hold_date || ""}_${r.code}`, code: r.code, name: r.name, status: "OPEN",\n            buy_date: r.hold_date || INITIAL_PAYLOAD.trade_date, buy_price: r.hold_cost,\n            last_price: r.price || r.hold_cost, peak_price: r.hold_peak || r.price || r.hold_cost,\n            strategy: (r.four_lines && r.four_lines.primary) || r.pick_origin || "实盘持仓", note: "在持实时追踪"\n          });\n        }\n      });\n\n      const arr = Array.from(byId.values());\n      arr.sort((a, b) => {\n        if (a.status !== b.status) return a.status === "OPEN" ? -1 : 1;\n        const da = String(a.sell_date || a.buy_date || "");\n        const db = String(b.sell_date || b.buy_date || "");\n        return db.localeCompare(da);\n      });\n      return arr;\n    }\n\n    function switchHubTab(tab) {\n      if (!["ledger", "settlement", "watch5d"].includes(tab)) tab = "ledger";\n      ACTIVE_TAB = tab;\n      ["ledger", "settlement", "watch5d"].forEach(k => {\n        const b = document.getElementById("tabBtn_" + k);\n        const s = document.getElementById("sec_" + k);\n        if (b) b.classList.toggle("active", k === tab);\n        if (s) s.style.display = (k === tab) ? "block" : "none";\n      });\n      try { history.replaceState(null, "", `?tab=${tab}${FOCUS_CODE ? "&code=" + encodeURIComponent(FOCUS_CODE) : ""}`); } catch (_) {}\n      renderAllTabs();\n    }\n\n    // ==================== TAB 1: 实盘实时账本渲染与改删同步 ====================\n    function renderLedgerTab() {\n      const formal = JOURNAL_RECS.filter(x => !x.is_test);\n      const openRecs = formal.filter(x => x.status === "OPEN");\n      const closedRecs = formal.filter(x => x.status === "CLOSED");\n      const testCnt = JOURNAL_RECS.length - formal.length;\n      const winClosed = closedRecs.filter(x => sf(x.net_pct) > 0).length;\n      const winRate = closedRecs.length ? (winClosed / closedRecs.length * 100.0) : 0;\n      const allSum = formal.reduce((s, x) => s + sf(x.net_pct), 0);\n      const allAvg = formal.length ? (allSum / formal.length) : 0;\n      const maxWin = formal.length ? Math.max(...formal.map(x => sf(x.net_pct))) : 0;\n      const maxLoss = formal.length ? Math.min(...formal.map(x => sf(x.net_pct))) : 0;\n\n      document.getElementById("tabSub_ledger").textContent = `在持${openRecs.length} · 平仓${closedRecs.length}`;\n      document.getElementById("ledgerSubStat").textContent =\n        `正式记录 ${formal.length} 笔（在持 ${openRecs.length} 只 ｜ 已平仓 ${closedRecs.length} 笔）${testCnt > 0 ? ` ｜ 另有测试单 ${testCnt} 笔已剔除统计` : ""} · 现价每15秒自动刷新`;\n\n      document.getElementById("ledgerKpiGrid").innerHTML = `\n        <div class="kpi num"><div class="kpi-k">正式持仓/交割笔数</div><div class="kpi-v">${formal.length} 笔</div></div>\n        <div class="kpi num"><div class="kpi-k">已平仓实盘胜率</div><div class="kpi-v ${winRate >= 50 ? \'up\' : \'dn\'}">${winRate.toFixed(1)}% <span style="font-size:11px;color:var(--txt-3);">(${winClosed}/${closedRecs.length})</span></div></div>\n        <div class="kpi num"><div class="kpi-k">累计总净收益(含在持)</div><div class="kpi-v ${pctCls(allSum)}">${fmtPct(allSum)}</div></div>\n        <div class="kpi num"><div class="kpi-k">单笔均盈 / 极值</div><div class="kpi-v ${pctCls(allAvg)}">${fmtPct(allAvg)} <span style="font-size:10.2px;color:var(--txt-3);">(${maxWin>=0?\'+\':\'\'}${maxWin.toFixed(1)}%/${maxLoss.toFixed(1)}%)</span></div></div>\n      `;\n\n      const tb = document.getElementById("ledgerTbody");\n      const mob = document.getElementById("ledgerMobCards");\n      if (!JOURNAL_RECS.length) {\n        tb.innerHTML = `<tr><td colspan="7" class="empty">暂无持仓记录：在主驾驶舱点「买入」或点右上角「➕ 补录实盘单」后永久记录！</td></tr>`;\n        mob.innerHTML = `<div class="empty">暂无持仓记录</div>`;\n        return;\n      }\n\n      tb.innerHTML = JOURNAL_RECS.map((x, idx) => {\n        const isOpen = x.status === "OPEN";\n        const badge = x.is_test\n          ? `<span class="badge test">测试单(不计)</span>`\n          : (isOpen ? `<span class="badge open">在持中</span>` : `<span class="badge closed">已平仓</span>`);\n        const pxCol = isOpen\n          ? `<b>${sf(x.last_price).toFixed(2)}</b><div class="sub">实时现价</div>`\n          : `<b>${sf(x.sell_price).toFixed(2)}</b><div class="sub">${esc(x.sell_date)}</div>`;\n        return `<tr class="num ${isOpen ? \'row-open\' : \'\'} ${x.is_test ? \'row-test\' : \'\'} ${FOCUS_CODE === x.code ? \'row-focus\' : \'\'}" data-fcode="${esc(x.code)}">\n          <td><b>${esc(x.name)}</b><div class="sub">${esc(x.code)} · ${esc(x.strategy)}</div></td>\n          <td>${badge}</td>\n          <td>${sf(x.buy_price).toFixed(2)}<div class="sub">${esc(x.buy_date)}</div></td>\n          <td>${pxCol}</td>\n          <td class="${pctCls(x.net_pct)}"><b>${fmtPct(x.net_pct)}</b><div class="sub">最高 ${fmtPct(x.max_pct)}</div></td>\n          <td style="text-align:left;max-width:190px;font-size:11.2px;">${esc(x.note)}</td>\n          <td data-html2canvas-ignore="true">\n            <button class="row-btn radar" data-c="${esc(x.code)}" data-n="${esc(x.name)}" data-bp="${isOpen ? sf(x.buy_price) : 0}" onclick="openRadarFromForward(this.dataset.c, Number(this.dataset.bp), this.dataset.n)" title="带实盘买入成本直跳主力雷达盯分时">📡 盯盘</button><button class="row-btn" data-c="${esc(x.code)}" data-bp="${isOpen ? sf(x.buy_price) : 0}" onclick="openDoctorFromForward(this.dataset.c, Number(this.dataset.bp))" title="300日筹码深诊">🩺</button><button class="row-btn edit" onclick="openEditRecordModal(\'${esc(x.id)}\')">✏️ 改价</button>\n            <button class="row-btn del" onclick="deleteSingleRecord(\'${esc(x.id)}\')">🗑️ 删除</button>\n            <button class="row-btn" onclick="copySingleRecordText(\'${esc(x.id)}\')">📋</button>\n          </td>\n        </tr>`;\n      }).join("");\n\n      mob.innerHTML = JOURNAL_RECS.map(x => {\n        const isOpen = x.status === "OPEN";\n        const badge = x.is_test ? `<span class="badge test">测试单</span>` : (isOpen ? `<span class="badge open">在持中</span>` : `<span class="badge closed">已平仓</span>`);\n        return `<div class="m-card num ${isOpen ? \'is-open\' : \'\'} ${FOCUS_CODE === x.code ? \'is-focus\' : \'\'}" data-fcode="${esc(x.code)}">\n          <div class="mc-hd">\n            <div><b style="font-size:14px;color:var(--txt-1);">${esc(x.name)}</b> <span style="font-size:11px;color:var(--txt-3);">${esc(x.code)} · ${esc(x.strategy)}</span></div>\n            <div style="display:flex;align-items:center;gap:5px;">${badge}<b class="${pctCls(x.net_pct)}" style="font-size:14.5px;">${fmtPct(x.net_pct)}</b></div>\n          </div>\n          <div class="mc-grid">\n            <div>买入：<b>${sf(x.buy_price).toFixed(2)}</b> (${esc(x.buy_date)})</div>\n            <div>${isOpen ? \'现价\' : \'卖出\'}：<b>${sf(isOpen ? x.last_price : x.sell_price).toFixed(2)}</b> ${isOpen ? \'\' : \'(\' + esc(x.sell_date) + \')\'}</div>\n            <div>最高浮盈：<span class="up">${fmtPct(x.max_pct)}</span></div>\n            <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">备注：${esc(x.note || \'-\')}</div>\n          </div>\n          <div class="mc-acts" data-html2canvas-ignore="true">\n            <button class="row-btn radar" data-c="${esc(x.code)}" data-n="${esc(x.name)}" data-bp="${isOpen ? sf(x.buy_price) : 0}" onclick="openRadarFromForward(this.dataset.c, Number(this.dataset.bp), this.dataset.n)">📡 盯主力</button><button class="row-btn" data-c="${esc(x.code)}" data-bp="${isOpen ? sf(x.buy_price) : 0}" onclick="openDoctorFromForward(this.dataset.c, Number(this.dataset.bp))">🩺 深诊</button><button class="row-btn edit" onclick="openEditRecordModal(\'${esc(x.id)}\')">✏️ 改买卖价/备注</button>\n            <button class="row-btn del" onclick="deleteSingleRecord(\'${esc(x.id)}\')">🗑️ 删除</button>\n            <button class="row-btn" onclick="copySingleRecordText(\'${esc(x.id)}\')">📋 复制</button>\n          </div>\n        </div>`;\n      }).join("");\n    }\n\n    function toggleSellInputs() {\n      const isClosed = document.getElementById("er_status").value === "CLOSED";\n      document.getElementById("er_sell_px_wrap").style.opacity = isClosed ? "1" : "0.4";\n      document.getElementById("er_sell_dt_wrap").style.opacity = isClosed ? "1" : "0.4";\n    }\n\n    function openEditRecordModal(recId) {\n      const today = (INITIAL_PAYLOAD.trade_date || new Date().toISOString().slice(0, 10)).slice(0, 10);\n      const rec = JOURNAL_RECS.find(x => x.id === recId);\n      document.getElementById("editRecTitle").textContent = rec ? `✏️ 修改记录 · ${rec.name}(${rec.code})` : "➕ 手动补录实盘持仓 / 交割单";\n      document.getElementById("er_id").value = rec ? rec.id : "";\n      document.getElementById("er_code").value = rec ? rec.code : "";\n      document.getElementById("er_name").value = rec ? rec.name : "";\n      document.getElementById("er_status").value = rec ? rec.status : "CLOSED";\n      document.getElementById("er_strategy").value = rec ? rec.strategy : "实盘持仓";\n      document.getElementById("er_buy_px").value = rec ? rec.buy_price : "";\n      document.getElementById("er_buy_dt").value = rec ? (rec.buy_date || today) : today;\n      document.getElementById("er_sell_px").value = rec && rec.sell_price ? rec.sell_price : (rec ? rec.last_price : "");\n      document.getElementById("er_sell_dt").value = rec && rec.sell_date ? rec.sell_date : today;\n      document.getElementById("er_note").value = rec ? rec.note : "";\n      document.getElementById("er_is_test").checked = Boolean(rec && rec.is_test);\n      toggleSellInputs();\n      openModal("editRecModal");\n    }\n\n    async function syncAllLedgersToGitHub(commitMsg, deletedOpenCode = "", updatedOpenRec = null) {\n      syncLedgerHoldingsToRadarCache(deletedOpenCode, updatedOpenRec);\n      if (!getGhPat()) {\n        showToast("💡 本机已生效！绑定主站遥控钥匙(PAT)后可同步GitHub云端", 3500);\n        return;\n      }\n      const btn = document.getElementById("btnSaveRec");\n      if (btn) { btn.disabled = true; btn.textContent = "⏳ 正在同步云端…"; }\n      try {\n        await ghUpdateJson("holdings_journal.json", () => ({\n          version: "V45.0",\n          updated_at: new Date().toISOString().replace("T", " ").slice(0, 19),\n          records: JOURNAL_RECS\n        }), commitMsg, { version: "V45.0", records: [] });\n\n        const closedList = JOURNAL_RECS.filter(x => x.status === "CLOSED").map(x => ({\n          id: x.id, code: x.code, name: x.name, buy_date: x.buy_date, buy_price: x.buy_price,\n          sell_date: x.sell_date, sell_price: x.sell_price, gross_pct: x.gross_pct, net_pct: x.net_pct,\n          strategy: x.strategy, note: x.note, is_test: Boolean(x.is_test)\n        }));\n        await ghUpdateJson("trade_ledger.json", () => closedList, commitMsg + " (trade_ledger)", []);\n\n        if (deletedOpenCode) {\n          try {\n            const tombs = JSON.parse(localStorage.getItem("DWL_V314_SOLD_TOMB") || "{}");\n            tombs[deletedOpenCode] = Date.now();\n            localStorage.setItem("DWL_V314_SOLD_TOMB", JSON.stringify(tombs));\n          } catch (_) {}\n          await ghUpdateJson("holdings.json", (hObj) => {\n            const o = (hObj && typeof hObj === "object") ? hObj : {};\n            delete o[deletedOpenCode];\n            return o;\n          }, `移除在持测试单 ${deletedOpenCode}`, {});\n        } else if (updatedOpenRec && updatedOpenRec.status === "OPEN") {\n          await ghUpdateJson("holdings.json", (hObj) => {\n            const o = (hObj && typeof hObj === "object") ? hObj : {};\n            o[updatedOpenRec.code] = Object.assign({}, o[updatedOpenRec.code] || {}, {\n              code: updatedOpenRec.code, name: updatedOpenRec.name,\n              hold_cost: updatedOpenRec.buy_price, hold_date: updatedOpenRec.buy_date,\n              hold_peak: Math.max(updatedOpenRec.buy_price, updatedOpenRec.peak_price || updatedOpenRec.buy_price)\n            });\n            return o;\n          }, `同步在持成本 ${updatedOpenRec.name}`, {});\n        }\n        showToast("✅ 已保存并同步至 GitHub 云端三账本！");\n      } catch (e) {\n        showToast("⚠️ 本机已保存，云端同步提示：" + e.message, 4000);\n      } finally {\n        if (btn) { btn.disabled = false; btn.textContent = "💾 保存并同步云端"; }\n      }\n    }\n\n    async function saveRecordChanges() {\n      const id = document.getElementById("er_id").value.trim();\n      const code = document.getElementById("er_code").value.trim();\n      const name = document.getElementById("er_name").value.trim() || code;\n      const status = document.getElementById("er_status").value;\n      const strategy = document.getElementById("er_strategy").value.trim() || "实盘持仓";\n      const bp = sf(document.getElementById("er_buy_px").value, 0);\n      const bd = document.getElementById("er_buy_dt").value.trim();\n      const sp = sf(document.getElementById("er_sell_px").value, 0);\n      const sd = document.getElementById("er_sell_dt").value.trim();\n      const note = document.getElementById("er_note").value.trim();\n      const isTest = document.getElementById("er_is_test").checked;\n\n      if (!/^\\d{6}$/.test(code)) return showToast("⚠️ 请输入正确的 6 位股票代码");\n      if (bp <= 0) return showToast("⚠️ 买入均价必须大于 0");\n      if (status === "CLOSED" && sp <= 0) return showToast("⚠️ 已平仓记录请填写卖出均价");\n\n      const livePx = LIVE_QT[code] ? LIVE_QT[code].px : (sp > 0 ? sp : bp);\n      const endPx = status === "CLOSED" ? sp : livePx;\n      const gross = Number((((endPx - bp) / bp) * 100.0).toFixed(2));\n      const net = Number((gross - 0.20).toFixed(2));\n      const newObj = {\n        id: id || (status === "OPEN" ? `HOLD_${bd}_${code}` : `TRD_${sd}_${code}_${Date.now().toString().slice(-4)}`),\n        code, name, status, buy_date: bd, buy_price: Number(bp.toFixed(3)),\n        sell_date: status === "CLOSED" ? sd : "",\n        sell_price: status === "CLOSED" ? Number(sp.toFixed(3)) : null,\n        last_price: Number(endPx.toFixed(2)),\n        peak_price: Number(Math.max(bp, endPx).toFixed(3)),\n        max_pct: Number(Math.max(0, gross).toFixed(2)),\n        gross_pct: gross, net_pct: net, strategy, note, is_test: isTest\n      };\n\n      const idx = JOURNAL_RECS.findIndex(x => x.id === id);\n      if (idx >= 0) JOURNAL_RECS[idx] = newObj;\n      else JOURNAL_RECS.unshift(newObj);\n\n      closeModal("editRecModal");\n      renderAllTabs();\n      await syncAllLedgersToGitHub(`账本更新 ${name}(${code})`, "", status === "OPEN" ? newObj : null);\n    }\n\n    async function deleteSingleRecord(recId) {\n      const rec = JOURNAL_RECS.find(x => x.id === recId);\n      if (!rec) return;\n      if (!confirm(`确定从账本彻底删除【${rec.name} (${rec.code}) · ${rec.status === "OPEN" ? "在持单" : "平仓单"}】吗？`)) return;\n      JOURNAL_RECS = JOURNAL_RECS.filter(x => x.id !== recId);\n      renderAllTabs();\n      await syncAllLedgersToGitHub(`删除账本记录 ${rec.name}(${rec.code})`, rec.status === "OPEN" ? rec.code : "");\n    }\n\n    async function purgeAllTestRecords() {\n      const tests = JOURNAL_RECS.filter(x => x.is_test);\n      if (!tests.length) return showToast("💡 当前没有标记为「测试单」的记录（可在✏️改价里勾选测试单或直接点🗑️删除单笔）", 3200);\n      if (!confirm(`确定一键清理全部 ${tests.length} 笔测试单吗？正式实盘记录 100% 保留。`)) return;\n      JOURNAL_RECS = JOURNAL_RECS.filter(x => !x.is_test);\n      renderAllTabs();\n      await syncAllLedgersToGitHub(`一键清理 ${tests.length} 笔测试单`);\n    }\n\n    // ==================== TAB 2: 战绩统计与昨选今日 4 时段动态结算 ====================\n    function setStlMode(m) {\n      STL_MODE = m;\n      document.querySelectorAll("#stlModeBar .stl-m-btn").forEach(b => b.classList.toggle("active", b.dataset.m === m));\n      renderSettlementTab();\n    }\n\n    function getYesterdayT1Rows() {\n      const rows = Array.isArray(DASH_STATE.rows) ? DASH_STATE.rows : [];\n      const td = String(DASH_STATE.trade_date || INITIAL_PAYLOAD.trade_date || "").slice(0, 10);\n      let cands = rows.filter(r => {\n        if (!r || !r.code) return false;\n        if (r.pool_cohort === "YESTERDAY_T1" || (r.four_lines && r.four_lines.is_t1) || r.is_t1_dip_watch || r.sys2_t1_watch) return true;\n        const sd = String(r.fl_signal_date || r.signal_date || r.sys2_signal_date || r.added_date || "").slice(0, 10);\n        return Boolean(sd && td && sd < td && String(r.source || "").startsWith("auto"));\n      });\n      if (!cands.length) {\n        cands = rows.filter(r => r && r.code && ((r.four_lines && r.four_lines.primary) || r.sys1_active || r.sys2_active));\n      }\n      return cands;\n    }\n\n    function evalRowSettlementForMode(r, mode) {\n      const c = String(r.code || "").trim();\n      const q = LIVE_QT[c] || {};\n      const fl = r.four_lines || {};\n      const plan = fl.plan || {};\n      const refC = sf(plan.ref_close, sf(r.signal_close, sf(r.prev_close, sf(q.prevClose, sf(r.price, 0)))));\n      const curPx = sf(q.px, sf(r.price, refC));\n      const openPx = sf(q.open, sf(r.day_open, curPx));\n      const highPx = Math.max(curPx, sf(q.high, sf(r.day_high, curPx)));\n      const lowPx = sf(q.low, sf(r.day_low, curPx)) || curPx;\n      const bLo = sf(plan.buy_lo, refC * 0.965);\n      const bHi = sf(plan.buy_hi, refC * 0.990);\n      const lineBadge = plan.badge || (r.unified_badge && r.unified_badge.line_badge) || r.pick_origin || "策略池";\n\n      let hit = false, entryPx = 0, tag = "";\n      if (mode === "GOLD_0925") {\n        hit = (openPx >= bLo * 0.998 && openPx <= bHi * 1.003);\n        entryPx = openPx;\n        tag = hit ? `09:25精准开入带(${openPx.toFixed(2)})` : (openPx > bHi ? `高开超买带未追(${openPx.toFixed(2)})` : `深低开破下沿弃买(${openPx.toFixed(2)})`);\n      } else if (mode === "PB_1030") {\n        hit = (openPx >= bLo * 0.995 && lowPx <= bHi * 1.002 && highPx >= bLo);\n        entryPx = Math.min(openPx, bHi);\n        if (entryPx < bLo) entryPx = bLo;\n        tag = hit ? `早盘回踩买带成交(${entryPx.toFixed(2)})` : `未给买带机会`;\n      } else if (mode === "DEAD_AFTER") {\n        hit = (openPx < bLo * 0.996 || (openPx > bHi && curPx < bLo));\n        entryPx = openPx < bLo ? openPx : bLo;\n        tag = hit ? `🚫 破位/午后阴跌死水(系统已拦截禁买)` : `正常结构`;\n      } else {\n        hit = lowPx > 0;\n        entryPx = lowPx;\n        tag = `全天最低 ${lowPx.toFixed(2)} → 现/收 ${curPx.toFixed(2)}`;\n      }\n      const pnl = (hit && entryPx > 0) ? (((curPx - entryPx) / entryPx) * 100.0) : 0;\n      const dayChg = refC > 0 ? (((curPx - refC) / refC) * 100.0) : sf(r.change_pct, 0);\n      return { code: c, name: r.name || c, lineBadge, hit, entryPx, curPx, pnl, dayChg, bLo, bHi, tag };\n    }\n\n    function renderSettlementTab() {\n      const cands = getYesterdayT1Rows();\n      const evals = cands.map(r => evalRowSettlementForMode(r, STL_MODE));\n      const hits = evals.filter(x => x.hit);\n      const wins = hits.filter(x => x.pnl > 0).length;\n      const wr = hits.length ? (wins / hits.length * 100.0) : 0;\n      const avgPnl = hits.length ? (hits.reduce((s, x) => s + x.pnl, 0) / hits.length) : 0;\n      const bestPnl = hits.length ? Math.max(...hits.map(x => x.pnl)) : 0;\n\n      document.getElementById("tabSub_settlement").textContent = `触发${hits.length}只 · 胜${wr.toFixed(0)}%`;\n      document.getElementById("stlKpiGrid").innerHTML = `\n        <div class="kpi num"><div class="kpi-k">候选池 / 命中窗口</div><div class="kpi-v">${hits.length} <span style="font-size:12px;color:var(--txt-3);">/ ${evals.length}只</span></div></div>\n        <div class="kpi num"><div class="kpi-k">当前时段正收益胜率</div><div class="kpi-v ${wr >= 50 ? \'up\' : \'dn\'}">${wr.toFixed(1)}% <span style="font-size:11px;color:var(--txt-3);">(${wins}/${hits.length})</span></div></div>\n        <div class="kpi num"><div class="kpi-k">触发标的当日均盈</div><div class="kpi-v ${pctCls(avgPnl)}">${fmtPct(avgPnl)}</div></div>\n        <div class="kpi num"><div class="kpi-k">时段头号领涨极值</div><div class="kpi-v ${pctCls(bestPnl)}">${fmtPct(bestPnl)}</div></div>\n      `;\n\n      const sorted = hits.concat(evals.filter(x => !x.hit));\n      document.getElementById("stlListStage").innerHTML = sorted.length ? sorted.map(x => {\n        const w = Math.min(100, Math.max(8, Math.abs(x.hit ? x.pnl : x.dayChg) * 10));\n        const col = (x.hit ? x.pnl : x.dayChg) >= 0 ? "linear-gradient(90deg,#f43f5e,#fb7185)" : "linear-gradient(90deg,#10b981,#34d399)";\n        return `<div class="stl-card num ${FOCUS_CODE === x.code ? \'is-focus\' : \'\'}" data-fcode="${esc(x.code)}" style="opacity:${x.hit ? \'1\' : \'0.58\'};">\n          <div class="stl-top">\n            <div>\n              <b style="font-size:13.6px;">${esc(x.name)}</b>\n              <span style="font-size:11px;color:var(--txt-3);margin-left:4px;">${esc(x.code)}</span>\n              <span class="sys-tag" style="margin-left:5px;">${esc(x.lineBadge)}</span>\n            </div>\n            <div style="text-align:right;">\n              ${x.hit\n                ? `<b class="${pctCls(x.pnl)}" style="font-size:14.2px;">${fmtPct(x.pnl)}</b> <span style="font-size:10.8px;color:var(--txt-3);">(入${x.entryPx.toFixed(2)}→现${x.curPx.toFixed(2)})</span>`\n                : `<span style="font-size:11.2px;color:var(--txt-3);">未触发买点 (现${ fmtPct(x.dayChg) })</span>`}\n            </div>\n          </div>\n          <div style="font-size:10.8px;color:var(--txt-3);margin-top:4px;display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;"><span>买带 ${x.bLo.toFixed(2)}~${x.bHi.toFixed(2)} ｜ ${esc(x.tag)}</span><span data-html2canvas-ignore="true"><button type="button" class="row-btn radar" data-c="${esc(x.code)}" data-n="${esc(x.name)}" onclick="openRadarFromForward(this.dataset.c, null, this.dataset.n)">📡 盯主力</button><button type="button" class="row-btn" data-c="${esc(x.code)}" onclick="openDoctorFromForward(this.dataset.c)">🩺 深诊</button></span></div>\n          <div class="stl-bar-bg"><div class="stl-bar-fill" style="width:${w}%;background:${col};"></div></div>\n        </div>`;\n      }).join("") : `<div class="empty">当前暂无策略池候选数据</div>`;\n\n      // 分策略统计表\n      const formal = JOURNAL_RECS.filter(x => !x.is_test);\n      const buckets = {};\n      formal.forEach(x => {\n        const k = String(x.strategy || "实盘持仓").trim();\n        if (!buckets[k]) buckets[k] = [];\n        buckets[k].push(x);\n      });\n      const bKeys = Object.keys(buckets).sort((a, b) => buckets[b].length - buckets[a].length);\n      document.getElementById("stratStatTbody").innerHTML = bKeys.length ? bKeys.map(k => {\n        const arr = buckets[k];\n        const cls = arr.filter(x => x.status === "CLOSED");\n        const wCnt = cls.filter(x => sf(x.net_pct) > 0).length;\n        const wrS = cls.length ? (wCnt / cls.length * 100.0).toFixed(1) + "%" : "在持中";\n        const sumS = arr.reduce((s, x) => s + sf(x.net_pct), 0);\n        const avgS = sumS / arr.length;\n        const maxS = Math.max(...arr.map(x => sf(x.net_pct)));\n        return `<tr class="num">\n          <td><b>${esc(k)}</b></td><td>${arr.length} 笔</td>\n          <td class="${cls.length && wCnt*2 >= cls.length ? \'up\' : \'flat\'}"><b>${wrS}</b></td>\n          <td class="${pctCls(sumS)}"><b>${fmtPct(sumS)}</b></td>\n          <td class="${pctCls(avgS)}">${fmtPct(avgS)}</td>\n          <td class="${pctCls(maxS)}">${fmtPct(maxS)}</td>\n        </tr>`;\n      }).join("") : `<tr><td colspan="6" class="empty">暂无正式实盘记录</td></tr>`;\n\n      document.getElementById("stratStatMob").innerHTML = bKeys.map(k => {\n        const arr = buckets[k];\n        const sumS = arr.reduce((s, x) => s + sf(x.net_pct), 0);\n        return `<div class="m-card num">\n          <div class="mc-hd"><b>${esc(k)} (${arr.length}笔)</b><b class="${pctCls(sumS)}">累计 ${fmtPct(sumS)}</b></div>\n          <div style="font-size:11.2px;color:var(--txt-3);">单笔均盈 ${fmtPct(sumS / arr.length)} ｜ 最优 ${fmtPct(Math.max(...arr.map(x => sf(x.net_pct))))}</div>\n        </div>`;\n      }).join("");\n    }\n\n    // ==================== TAB 3: 精品股 5 日滚动追踪池 ====================\n    function renderWatch5dTab() {\n      const active = Array.isArray(WATCH_DB.active) ? WATCH_DB.active : [];\n      const stats = WATCH_DB.archived_stats || {};\n      const arch = Array.isArray(WATCH_DB.recent_archived) ? WATCH_DB.recent_archived : [];\n\n      active.forEach(x => {\n        const q = LIVE_QT[x.code];\n        if (q && q.px > 0 && sf(x.entry_price) > 0) {\n          x.last_price = q.px;\n          x.cum_pct = Number((((q.px - x.entry_price) / x.entry_price) * 100.0).toFixed(2));\n          x.max_cum_pct = Number(Math.max(sf(x.max_cum_pct), x.cum_pct).toFixed(2));\n        }\n      });\n\n      const doneN = sf(stats.total_done, 0);\n      const doneWr = doneN > 0 ? (sf(stats.win_5d, 0) / doneN * 100.0) : 0;\n      const doneAvg = doneN > 0 ? (sf(stats.sum_5d_pct, 0) / doneN) : 0;\n      const actWin = active.filter(x => sf(x.cum_pct) > 0).length;\n      const actAvg = active.length ? (active.reduce((s, x) => s + sf(x.cum_pct), 0) / active.length) : 0;\n\n      document.getElementById("tabSub_watch5d").textContent = `在池${active.length}只 · 毕业${doneN}只`;\n      document.getElementById("w5dKpiGrid").innerHTML = `\n        <div class="kpi num"><div class="kpi-k">5日追踪在池数</div><div class="kpi-v">${active.length} 只</div></div>\n        <div class="kpi num"><div class="kpi-k">在池正收益占比</div><div class="kpi-v ${active.length && actWin*2>=active.length ? \'up\' : \'flat\'}">${(active.length ? actWin/active.length*100 : 0).toFixed(1)}%</div></div>\n        <div class="kpi num"><div class="kpi-k">在池平均累计涨跌</div><div class="kpi-v ${pctCls(actAvg)}">${fmtPct(actAvg)}</div></div>\n        <div class="kpi num"><div class="kpi-k">历史满5日毕业均盈</div><div class="kpi-v ${pctCls(doneAvg)}">${fmtPct(doneAvg)} <span style="font-size:10.2px;color:var(--txt-3);">(胜${doneWr.toFixed(0)}%·${doneN}只)</span></div></div>\n      `;\n\n      document.getElementById("w5dTbody").innerHTML = active.length ? active.map(x => {\n        const dList = Array.isArray(x.d_list) ? x.d_list : [];\n        const dCells = [0,1,2,3,4].map(i => {\n          if (i < dList.length) {\n            const di = dList[i];\n            return `<td class="${pctCls(di.pct)}"><b>${fmtPct(di.pct)}</b><div class="sub">${sf(di.close).toFixed(2)} (${esc(String(di.date||"").slice(5))})</div></td>`;\n          }\n          return `<td class="flat">--</td>`;\n        }).join("");\n        const dcnt = Math.min(5, Math.max(1, sf(x.day_count, dList.length || 1)));\n        return `<tr class="num">\n          <td><b>${esc(x.name)}</b><div class="sub">${esc(x.code)} · ${esc(x.industry || "")}</div></td>\n          <td><span class="sys-tag">${esc(x.system || "精选")}</span><div class="sub">入 ${esc(String(x.entry_date||"").slice(5))} · 基${sf(x.entry_price).toFixed(2)}</div></td>\n          <td><span class="day-pill">第 ${dcnt}/5 天</span></td>\n          ${dCells}\n          <td class="${pctCls(x.cum_pct)}"><b>${fmtPct(x.cum_pct)}</b><div class="sub">最高 ${fmtPct(x.max_cum_pct)}</div></td>\n          <td data-fcode="${esc(x.code)}" data-html2canvas-ignore="true"><button class="row-btn radar" data-c="${esc(x.code)}" data-n="${esc(x.name)}" onclick="openRadarFromForward(this.dataset.c, null, this.dataset.n)" title="直跳主力雷达盯分时">📡 盯盘</button><button class="row-btn" data-c="${esc(x.code)}" onclick="openDoctorFromForward(this.dataset.c)" title="300日筹码深诊">🩺</button><button class="row-btn" data-txt="${esc(x.name)} ${esc(x.code)}" onclick="copyTextRaw(this.dataset.txt)">📋</button></td>\n        </tr>`;\n      }).join("") : `<tr><td colspan="10" class="empty">当前暂无进行中的 5 日追踪精品股，选股运行后自动入池追踪 D1~D5！</td></tr>`;\n\n      document.getElementById("w5dMobCards").innerHTML = active.length ? active.map(x => {\n        const dList = Array.isArray(x.d_list) ? x.d_list : [];\n        const dcnt = Math.min(5, Math.max(1, sf(x.day_count, dList.length || 1)));\n        const dBadges = dList.map((di, idx) => `<span>D${idx+1}: <b class="${pctCls(di.pct)}">${fmtPct(di.pct)}</b></span>`).join(" · ");\n        return `<div class="m-card num">\n          <div class="mc-hd">\n            <div><b>${esc(x.name)}</b> <span style="font-size:11px;color:var(--txt-3);">${esc(x.code)}</span> <span class="sys-tag">${esc(x.system)}</span></div>\n            <div><span class="day-pill">D${dcnt}/5</span> <b class="${pctCls(x.cum_pct)}">${fmtPct(x.cum_pct)}</b></div>\n          </div>\n          <div style="font-size:11px;color:var(--txt-3);margin-bottom:4px;">入选 ${esc(x.entry_date)} · 基准 ${sf(x.entry_price).toFixed(2)} · 最高 ${fmtPct(x.max_cum_pct)}</div>\n          <div style="font-size:11.2px;line-height:1.5;">${dBadges || "今日刚入池"}</div><div class="mc-acts" data-fcode="${esc(x.code)}" data-html2canvas-ignore="true"><button class="row-btn radar" data-c="${esc(x.code)}" data-n="${esc(x.name)}" onclick="openRadarFromForward(this.dataset.c, null, this.dataset.n)">📡 盯主力</button><button class="row-btn" data-c="${esc(x.code)}" onclick="openDoctorFromForward(this.dataset.c)">🩺 筹码深诊</button><button class="row-btn" data-txt="${esc(x.name)} ${esc(x.code)}" onclick="copyTextRaw(this.dataset.txt)">📋 复制</button></div>\n        </div>`;\n      }).join("") : `<div class="empty">当前暂无 5 日追踪精品股</div>`;\n\n      document.getElementById("w5dArchiveBox").innerHTML = arch.length ? `\n        <details class="arch-fold">\n          <summary>📦 查看已满 5 天自动毕业的历史档案（累计 ${doneN} 只 · 5日正收益胜率 ${doneWr.toFixed(1)}% · 5日均盈 ${fmtPct(doneAvg)}）▾</summary>\n          <div style="margin-top:8px;font-size:11.5px;line-height:1.7;">\n            ${arch.slice(0, 30).map(a => `<div style="display:flex;justify-content:space-between;border-bottom:1px solid rgba(255,255,255,0.05);padding:4px 0;">\n              <span><b>${esc(a.name)}</b>(${esc(a.code)}) · ${esc(a.system)}</span>\n              <span class="num">5日终盈 <b class="${pctCls(a.cum_pct)}">${fmtPct(a.cum_pct)}</b> (最高 ${fmtPct(a.max_cum_pct)})</span>\n            </div>`).join("")}\n          </div>\n        </details>` : "";\n    }\n\n    function renderAllTabs() {\n      renderLedgerTab();\n      renderSettlementTab();\n      renderWatch5dTab(); try { localStorage.setItem("dwl_forward_journal_cache_v45", JSON.stringify(JOURNAL_RECS || [])); } catch (_) {} renderFwdFocusBar(); scrollToFocusedCardOnce();\n    }\n\n    // ==================== 4模式复制、TXT导出与高清合规截图 ====================\n    function buildCopyContent(scope, mode) {\n      const td = INITIAL_PAYLOAD.trade_date || new Date().toISOString().slice(0, 10);\n      let items = [];\n      if (scope === "ledger") {\n        items = JOURNAL_RECS.filter(x => !x.is_test);\n        if (mode === "codes") return items.map(x => x.code).join("\\n");\n        if (mode === "min") return items.map(x => `${x.name} ${x.code}`).join("\\n");\n        const lines = [`📒 向前分账·实盘持仓与交割账本 (${td} · 共${items.length}笔)`];\n        items.forEach((x, i) => {\n          lines.push(`${i+1}. ${x.name}(${x.code}) [${x.status === "OPEN" ? "在持" : "已平仓"}·${x.strategy}] 买:${x.buy_price.toFixed(2)}(${x.buy_date}) → ${x.status==="OPEN"?"现":"卖"}:${sf(x.status==="OPEN"?x.last_price:x.sell_price).toFixed(2)} ｜ 净盈:${fmtPct(x.net_pct)} (最高:${fmtPct(x.max_pct)})`);\n        });\n        return lines.join("\\n");\n      }\n      if (scope === "settlement") {\n        const evals = getYesterdayT1Rows().map(r => evalRowSettlementForMode(r, STL_MODE));\n        const hits = evals.filter(x => x.hit);\n        const src = hits.length ? hits : evals;\n        if (mode === "codes") return src.map(x => x.code).join("\\n");\n        if (mode === "min") return src.map(x => `${x.name} ${x.code}`).join("\\n");\n        const lines = [`📊 向前分账·昨选今日时段战绩结算 (${td} · 模式:${STL_MODE} · 命中${hits.length}只)`];\n        src.forEach((x, i) => {\n          lines.push(`${i+1}. ${x.name}(${x.code}) [${x.lineBadge}] ${x.hit ? `入:${x.entryPx.toFixed(2)}→现:${x.curPx.toFixed(2)} (${fmtPct(x.pnl)})` : `未触发 (${x.tag})`}`);\n        });\n        return lines.join("\\n");\n      }\n      const act = Array.isArray(WATCH_DB.active) ? WATCH_DB.active : [];\n      if (mode === "codes") return act.map(x => x.code).join("\\n");\n      if (mode === "min") return act.map(x => `${x.name} ${x.code}`).join("\\n");\n      const lines = [`🔭 向前分账·精品股5日追踪池 (${td} · 在池${act.length}只)`];\n      act.forEach((x, i) => {\n        lines.push(`${i+1}. ${x.name}(${x.code}) [${x.system}] 入选:${x.entry_date} 基:${sf(x.entry_price).toFixed(2)} → 累计:${fmtPct(x.cum_pct)} (最高:${fmtPct(x.max_cum_pct)})`);\n      });\n      return lines.join("\\n");\n    }\n\n    function openCopyShareModal(scope) {\n      COPY_SCOPE = scope || ACTIVE_TAB;\n      const titles = { ledger: "📒 实盘账本 · 4模式复制导出", settlement: "📊 时段战绩 · 4模式复制导出", watch5d: "🔭 5日追踪池 · 4模式复制导出" };\n      document.getElementById("copyModalTitle").textContent = titles[COPY_SCOPE] || "📋 4模式复制导出";\n      setCopyMode("full");\n      openModal("copyModal");\n    }\n\n    function setCopyMode(m) {\n      COPY_MODE = m;\n      ["full", "min", "codes"].forEach(k => {\n        const b = document.getElementById("cm_" + k);\n        if (b) b.classList.toggle("green", k === m);\n      });\n      document.getElementById("copyTextarea").value = buildCopyContent(COPY_SCOPE, m);\n    }\n\n    function copyTextRaw(txt) {\n      if (!txt) return showToast("⚠️ 当前无内容可复制");\n      if (navigator.clipboard && navigator.clipboard.writeText) {\n        navigator.clipboard.writeText(txt).then(() => showToast("✅ 已复制到剪贴板！")).catch(() => fallbackCopy(txt));\n      } else fallbackCopy(txt);\n    }\n    function fallbackCopy(txt) {\n      const ta = document.createElement("textarea");\n      ta.value = txt; document.body.appendChild(ta); ta.select();\n      try { document.execCommand("copy"); showToast("✅ 已复制到剪贴板！"); } catch (_) { showToast("⚠️ 请手动长按复制"); }\n      document.body.removeChild(ta);\n    }\n    function doCopyTextarea() { copyTextRaw(document.getElementById("copyTextarea").value.trim()); }\n    function copySingleRecordText(recId) {\n      const x = JOURNAL_RECS.find(r => r.id === recId);\n      if (!x) return;\n      copyTextRaw(`${x.name}(${x.code}) [${x.status==="OPEN"?"在持":"已平仓"}·${x.strategy}] 买:${x.buy_price.toFixed(2)}(${x.buy_date}) → ${x.status==="OPEN"?"现":"卖"}:${sf(x.status==="OPEN"?x.last_price:x.sell_price).toFixed(2)} ｜ 净收益:${fmtPct(x.net_pct)}`);\n    }\n    function downloadCopyTxt() {\n      const txt = document.getElementById("copyTextarea").value || "";\n      if (!txt.trim()) return showToast("⚠️ 内容为空");\n      const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });\n      const a = document.createElement("a");\n      a.href = URL.createObjectURL(blob);\n      a.download = `向前分账_${COPY_SCOPE}_${new Date().toISOString().slice(0,10)}.txt`;\n      a.click();\n      showToast("📥 已导出 TXT 文件！");\n    }\n\n    async function captureTabScreenshot(scope) {\n      const targetId = scope === "settlement" ? "sec_settlement" : (scope === "watch5d" ? "sec_watch5d" : "sec_ledger");\n      const el = document.getElementById(targetId) || document.getElementById("forwardCaptureRoot");\n      if (!window.html2canvas) return showToast("⚠️ 截图引擎加载中，请稍候再试");\n      showToast("📸 正在渲染 2x 高清长图…", 2000);\n      try {\n        const canvas = await window.html2canvas(el, {\n          backgroundColor: "#05060a", scale: 2, useCORS: true, logging: false\n        });\n        const dataUrl = canvas.toDataURL("image/png");\n        if (window.AndroidBridge && typeof window.AndroidBridge.saveBase64Image === "function") {\n          window.AndroidBridge.saveBase64Image(dataUrl, `向前分账_${scope}_${Date.now()}.png`);\n          return;\n        }\n        document.getElementById("shotPreviewImg").src = dataUrl;\n        const dl = document.getElementById("shotDownloadLink");\n        dl.href = dataUrl;\n        dl.download = `向前分账_${scope}_${new Date().toISOString().slice(0,10)}.png`;\n        openModal("shotPreviewModal");\n      } catch (e) {\n        showToast("⚠️ 截图生成失败：" + e.message);\n      }\n    }\n\n    // ==================== 15秒实时行情与云端最新账本水合 ====================\n    async function refreshAllLiveQuotes(manual = false) {\n      const codes = new Set();\n      if (FOCUS_CODE && /^\\d{6}$/.test(FOCUS_CODE)) codes.add(FOCUS_CODE); JOURNAL_RECS.forEach(x => { if (x.status === "OPEN" && x.code) codes.add(x.code); });\n      (WATCH_DB.active || []).forEach(x => { if (x.code) codes.add(x.code); });\n      getYesterdayT1Rows().forEach(r => { if (r.code) codes.add(r.code); });\n      const list = Array.from(codes).filter(c => /^\\d{6}$/.test(c));\n      if (!list.length) return;\n      try {\n        const syms = list.map(c => ((c.startsWith("6") || c.startsWith("9")) ? "sh" : "sz") + c).join(",");\n        await new Promise((resolve) => {\n          const sc = document.createElement("script");\n          sc.src = `https://qt.gtimg.cn/q=${syms}&_=${Date.now()}`;\n          sc.charset = "gbk";\n          sc.onload = () => {\n            list.forEach(c => {\n              const sym = ((c.startsWith("6") || c.startsWith("9")) ? "sh" : "sz") + c;\n              const raw = window["v_" + sym];\n              if (typeof raw === "string") {\n                const p = raw.split("~");\n                const px = sf(p[3], 0), pc = sf(p[4], 0), op = sf(p[5], px), hi = sf(p[33], px), lo = sf(p[34], px);\n                if (px > 0) LIVE_QT[c] = { px, prevClose: pc, open: op, high: hi, low: lo };\n              }\n            });\n            sc.remove();\n            resolve();\n          };\n          sc.onerror = () => { sc.remove(); resolve(); };\n          document.body.appendChild(sc);\n        });\n        JOURNAL_RECS.forEach(x => {\n          if (x.status === "OPEN" && LIVE_QT[x.code] && x.buy_price > 0) {\n            const q = LIVE_QT[x.code];\n            x.last_price = Number(q.px.toFixed(2));\n            x.peak_price = Number(Math.max(sf(x.peak_price, x.buy_price), q.px, q.high).toFixed(3));\n            x.gross_pct = Number((((q.px - x.buy_price) / x.buy_price) * 100.0).toFixed(2));\n            x.net_pct = Number((x.gross_pct - 0.20).toFixed(2));\n            x.max_pct = Number((((x.peak_price - x.buy_price) / x.buy_price) * 100.0).toFixed(2));\n          }\n        });\n        renderAllTabs();\n        if (manual) showToast("⚡ 已刷新全部在持与追踪股实时最新价！");\n      } catch (_) {}\n    }\n\n    async function hydrateLatestFromCloudAndDataJson() {\n      try {\n        const dr = await fetch(`./data.json?_=${Date.now()}`, { cache: "no-store" });\n        if (dr.ok) {\n          const dj = await dr.json();\n          if (dj && Array.isArray(dj.rows)) {\n            DASH_STATE = dj;\n            if (Array.isArray(dj.holdings_journal) || Array.isArray(dj.trade_ledger)) {\n              JOURNAL_RECS = normalizeAndMergeRecords(\n                (dj.holdings_journal && dj.holdings_journal.length) ? dj.holdings_journal : JOURNAL_RECS,\n                dj.trade_ledger || [],\n                dj.rows\n              );\n            }\n          }\n        }\n      } catch (_) {}\n\n      if (getGhPat()) {\n        try {\n          const [jRes, lRes, wRes] = await Promise.all([\n            ghGetJson("holdings_journal.json", null),\n            ghGetJson("trade_ledger.json", null),\n            ghGetJson("forward_5d_watch.json", null),\n          ]);\n          const jList = (jRes && jRes.data && Array.isArray(jRes.data.records)) ? jRes.data.records : JOURNAL_RECS;\n          const lList = (lRes && Array.isArray(lRes.data)) ? lRes.data : [];\n          if (wRes && wRes.data && Array.isArray(wRes.data.active)) WATCH_DB = wRes.data;\n          JOURNAL_RECS = normalizeAndMergeRecords(jList, lList, DASH_STATE.rows || []);\n        } catch (_) {}\n      } else {\n        try {\n          const cached = JSON.parse(localStorage.getItem("dwl_forward_journal_cache_v45") || "null");\n          if (Array.isArray(cached) && cached.length) JOURNAL_RECS = cached;\n        } catch (_) {}\n      }\n      renderAllTabs();\n      refreshAllLiveQuotes(false);\n    }\n\n    (function initForwardHub() {\n      JOURNAL_RECS = normalizeAndMergeRecords(JOURNAL_RECS, INITIAL_PAYLOAD.trade_ledger || [], DASH_STATE.rows || []);\n      const params = new URLSearchParams(location.search);\n      const hashTab = (location.hash || "").replace(/^#tab=/, "").replace(/^#/, "");\n      const qCode = (params.get("code") || "").trim(); if (/^\\d{6}$/.test(qCode)) FOCUS_CODE = qCode; const initTab = params.get("tab") || hashTab || "ledger";\n      switchHubTab(initTab);\n      hydrateLatestFromCloudAndDataJson();\n      setInterval(() => refreshAllLiveQuotes(false), 15000);\n    })();\n  </script>\n</body>\n</html>\n'


def _build_lite_state_for_forward(state_obj: dict) -> dict:
    rows_in = (state_obj or {}).get("rows") or []
    lite_rows = []
    for r in rows_in:
        if not isinstance(r, dict) or not r.get("code"):
            continue
        lite_rows.append({
            "code": r.get("code"),
            "name": r.get("name"),
            "price": r.get("price"),
            "prev_close": r.get("prev_close"),
            "day_open": r.get("day_open"),
            "day_high": r.get("day_high"),
            "day_low": r.get("day_low"),
            "change_pct": r.get("change_pct"),
            "hold_cost": r.get("hold_cost"),
            "hold_peak": r.get("hold_peak"),
            "hold_date": r.get("hold_date"),
            "source": r.get("source"),
            "pool_cohort": r.get("pool_cohort"),
            "pick_origin": r.get("pick_origin"),
            "sys1_active": r.get("sys1_active"),
            "sys2_active": r.get("sys2_active"),
            "is_t1_dip_watch": r.get("is_t1_dip_watch"),
            "sys2_t1_watch": r.get("sys2_t1_watch"),
            "signal_date": r.get("signal_date"),
            "signal_close": r.get("signal_close"),
            "fl_signal_date": r.get("fl_signal_date"),
            "sys2_signal_date": r.get("sys2_signal_date"),
            "added_date": r.get("added_date"),
            "four_lines": r.get("four_lines"),
            "unified_badge": r.get("unified_badge"),
        })
    return {
        "trade_date": str((state_obj or {}).get("trade_date") or ""),
        "rows": lite_rows,
    }


def render_forward_html(journal: dict, watch_db: dict, trade_date: str, state_obj: dict = None):
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    trade_ledger = _load_json(TRADE_LEDGER_FILE, [])
    if not isinstance(trade_ledger, list):
        trade_ledger = []
    payload = {
        "version": "V48.0",
        "trade_date": trade_date,
        "updated_at": now_str,
        "repo": os.environ.get("GITHUB_REPOSITORY", "").strip(),
        "journal": journal if isinstance(journal, dict) else {"records": []},
        "trade_ledger": trade_ledger,
        "watch_db": watch_db if isinstance(watch_db, dict) else {"active": [], "archived_stats": {}, "recent_archived": []},
        "state_lite": _build_lite_state_for_forward(state_obj or {}),
    }
    safe_json = (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    page = (
        FORWARD_HUB_HTML_TEMPLATE
        .replace("__TRADE_DATE__", _esc(trade_date))
        .replace("__NOW_STR__", _esc(now_str))
        .replace("__INITIAL_FORWARD_PAYLOAD__", safe_json, 1)
    )
    os.makedirs(os.path.dirname(FORWARD_HTML_OUT), exist_ok=True)
    with open(FORWARD_HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    h_recs = (journal or {}).get("records") or []
    w_active = (watch_db or {}).get("active") or []
    print(f"✅ 已生成 V48.0 三合一向前分账中心 {FORWARD_HTML_OUT}（实盘记录={len(h_recs)}笔 | 5日追踪活跃={len(w_active)}只）", flush=True)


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
