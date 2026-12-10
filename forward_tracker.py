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
    if row.get("sys1_active") or row.get("sys2_active") or row.get("sys3_active"):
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


def render_forward_html(journal: dict, watch_db: dict, trade_date: str):
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    h_recs = journal.get("records") or []
    open_recs = [x for x in h_recs if x.get("status") == "OPEN"]
    closed_recs = [x for x in h_recs if x.get("status") == "CLOSED"]
    win_closed = sum(1 for x in closed_recs if _sf(x.get("net_pct"), 0.0) > 0)
    win_rate = (win_closed / len(closed_recs) * 100.0) if closed_recs else 0.0
    closed_sum = sum(_sf(x.get("net_pct"), 0.0) for x in closed_recs)
    open_sum = sum(_sf(x.get("net_pct"), 0.0) for x in open_recs)
    all_sum = closed_sum + open_sum
    all_avg = (all_sum / len(h_recs)) if h_recs else 0.0
    max_win = max((_sf(x.get("net_pct"), 0.0) for x in h_recs), default=0.0)
    max_loss = min((_sf(x.get("net_pct"), 0.0) for x in h_recs), default=0.0)

    def _pct_cls(v):
        return "up" if v > 0 else ("dn" if v < 0 else "flat")

    def _fmt_pct(v):
        return f"{v:+.2f}%"

    # 1) 实盘持仓永久台账行
    h_rows_html = []
    for x in h_recs:
        is_open = (x.get("status") == "OPEN")
        npct = _sf(x.get("net_pct"), 0.0)
        mpct = _sf(x.get("max_pct"), 0.0)
        st_badge = '<span class="badge open">在持中</span>' if is_open else '<span class="badge closed">已平仓</span>'
        sell_txt = f"{_sf(x.get('sell_price'), 0):.2f}<div class='sub'>{_esc(x.get('sell_date', ''))}</div>" if (not is_open and x.get("sell_price")) else f"{_sf(x.get('last_price'), 0):.2f}<div class='sub'>实时现价</div>"
        h_rows_html.append(f"""
          <tr class="{'row-open' if is_open else ''}">
            <td><b>{_esc(x.get('name'))}</b><div class="sub">{_esc(x.get('code'))} · {_esc(x.get('strategy', '实盘'))}</div></td>
            <td>{st_badge}</td>
            <td>{_sf(x.get('buy_price'), 0):.2f}<div class="sub">{_esc(x.get('buy_date', ''))}</div></td>
            <td>{sell_txt}</td>
            <td class="{_pct_cls(npct)}"><b>{_fmt_pct(npct)}</b><div class="sub">最高 {_fmt_pct(mpct)}</div></td>
            <td class="note-td">{_esc(x.get('note', ''))}</td>
          </tr>
        """)
    if not h_rows_html:
        h_rows_html.append('<tr><td colspan="6" class="empty">暂无持仓记录：在主驾驶舱把任意股票点「买入/持仓」后，这里将永久自动记录与统计！</td></tr>')

    # 2) 每日精选精品股 5 日追踪池行
    w_active = watch_db.get("active") or []
    w_stats = watch_db.get("archived_stats") or {}
    w_arch = watch_db.get("recent_archived") or []
    done_n = int(w_stats.get("total_done", 0))
    done_wr = (int(w_stats.get("win_5d", 0)) / done_n * 100.0) if done_n > 0 else 0.0
    done_avg = (_sf(w_stats.get("sum_5d_pct"), 0.0) / done_n) if done_n > 0 else 0.0
    act_win = sum(1 for x in w_active if _sf(x.get("cum_pct"), 0.0) > 0)
    act_avg = (sum(_sf(x.get("cum_pct"), 0.0) for x in w_active) / len(w_active)) if w_active else 0.0

    w_rows_html = []
    for x in w_active:
        d_list = x.get("d_list") or []
        d_cells = []
        for idx_d in range(5):
            if idx_d < len(d_list):
                di = d_list[idx_d]
                dp = _sf(di.get("pct"), 0.0)
                d_cells.append(f'<td class="{_pct_cls(dp)}"><b>{_fmt_pct(dp)}</b><div class="sub">{_sf(di.get("close"), 0):.2f} ({str(di.get("date", ""))[5:]})</div></td>')
            else:
                d_cells.append('<td class="flat">--</td>')
        cp = _sf(x.get("cum_pct"), 0.0)
        mc = _sf(x.get("max_cum_pct"), 0.0)
        dcnt = min(5, max(1, int(x.get("day_count") or len(d_list) or 1)))
        w_rows_html.append(f"""
          <tr>
            <td><b>{_esc(x.get('name'))}</b><div class="sub">{_esc(x.get('code'))} · {_esc(x.get('industry', ''))}</div></td>
            <td><span class="sys-tag">{_esc(x.get('system', '精选'))}</span><div class="sub">入 {_esc(x.get('entry_date', ''))[5:]} · 基{_sf(x.get('entry_price'), 0):.2f}</div></td>
            <td><span class="day-pill">第 {dcnt}/5 天</span></td>
            {''.join(d_cells)}
            <td class="{_pct_cls(cp)}"><b>{_fmt_pct(cp)}</b><div class="sub">最高 {_fmt_pct(mc)}</div></td>
          </tr>
        """)
    if not w_rows_html:
        w_rows_html.append('<tr><td colspan="9" class="empty">当前暂无进行中的 5 日追踪精品股，选股运行后自动入池追踪 D1~D5！</td></tr>')

    arch_rows_html = ""
    if w_arch:
        arch_trs = "".join(
            f'<tr><td><b>{_esc(a.get("name"))}</b> ({_esc(a.get("code"))})</td><td>{_esc(a.get("system"))}</td><td>{_esc(a.get("entry_date"))}</td><td>{_sf(a.get("entry_price"), 0):.2f}</td><td class="{_pct_cls(_sf(a.get("cum_pct"), 0))}"><b>{_fmt_pct(_sf(a.get("cum_pct"), 0))}</b></td><td class="up">{_fmt_pct(_sf(a.get("max_cum_pct"), 0))}</td><td>{_esc(a.get("graduated_date"))}</td></tr>'
            for a in w_arch[:30]
        )
        arch_rows_html = f"""
        <details class="arch-fold">
          <summary>📦 查看已满 5 天自动移出的历史毕业记录（累计 {done_n} 只 · 5日正收益胜率 {done_wr:.1f}% · 5日均盈 {done_avg:+.2f}%）▾</summary>
          <div class="tbl-wrap" style="margin-top:8px;">
            <table>
              <thead><tr><th>股票</th><th>体系</th><th>入选日</th><th>入选价</th><th>5日终盈</th><th>5日最高</th><th>第6日移出</th></tr></thead>
              <tbody>{arch_trs}</tbody>
            </table>
          </div>
        </details>
        """

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>向前分账系统 V31.6 · 实盘永久收益 × 精品股5日追踪</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #07080c; color: #f1f5f9; padding: 12px 10px 36px 10px; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    .top-bar {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: #10131c; border: 1px solid rgba(229,193,108,0.28); border-radius: 14px; padding: 12px 15px; margin-bottom: 12px; }}
    .title {{ font-size: 17px; font-weight: 900; color: #f8e5b0; }}
    .meta {{ font-size: 11.5px; color: #94a3b8; margin-top: 3px; }}
    .back-btn {{ text-decoration: none; background: linear-gradient(135deg, #f8e5b0, #dfaf4c); color: #161004; font-weight: 900; font-size: 12.5px; padding: 7px 14px; border-radius: 9px; white-space: nowrap; }}
    .sec {{ background: #10131c; border: 1px solid rgba(229,193,108,0.22); border-radius: 14px; padding: 13px; margin-bottom: 14px; }}
    .sec-hd {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }}
    .sec-t {{ font-size: 15px; font-weight: 900; color: #ffe082; }}
    .sec-sub {{ font-size: 11.4px; color: #94a3b8; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-bottom: 11px; }}
    @media (max-width: 640px) {{ .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
    .kpi {{ background: #161b27; border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; padding: 9px 11px; }}
    .kpi-k {{ font-size: 10.8px; color: #94a3b8; font-weight: 700; }}
    .kpi-v {{ font-size: 19px; font-weight: 900; margin-top: 3px; font-variant-numeric: tabular-nums; }}
    .tbl-wrap {{ overflow-x: auto; border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; background: #0c0f17; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 640px; font-size: 12px; font-variant-numeric: tabular-nums; }}
    th, td {{ padding: 9px 7px; border-bottom: 1px solid rgba(255,255,255,0.06); text-align: center; vertical-align: middle; }}
    th {{ background: #131826; color: #94a3b8; font-size: 11px; font-weight: 800; white-space: nowrap; }}
    th:first-child, td:first-child {{ text-align: left; padding-left: 10px; }}
    tr.row-open td {{ background: rgba(37, 99, 235, 0.08); }}
    .sub {{ font-size: 10px; color: #8392a7; margin-top: 2px; }}
    .up {{ color: #ff5263; }}
    .dn {{ color: #2dd48f; }}
    .flat {{ color: #94a3b8; }}
    .badge {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .badge.open {{ background: rgba(56,189,248,0.18); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.45); }}
    .badge.closed {{ background: rgba(148,163,184,0.16); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.35); }}
    .sys-tag {{ display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 10.4px; font-weight: 800; background: rgba(232,195,108,0.15); color: #f6d38b; border: 1px solid rgba(232,195,108,0.35); white-space: nowrap; }}
    .day-pill {{ display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 10.8px; font-weight: 900; background: rgba(16,185,129,0.16); color: #6ee7b7; border: 1px solid rgba(52,211,153,0.40); white-space: nowrap; }}
    .note-td {{ text-align: left; max-width: 190px; font-size: 11px; color: #cbd5e1; }}
    .empty {{ padding: 20px; color: #94a3b8; text-align: center !important; }}
    .arch-fold {{ margin-top: 10px; background: #161b27; border: 1px dashed rgba(229,193,108,0.30); border-radius: 10px; padding: 8px 11px; }}
    .arch-fold summary {{ cursor: pointer; font-size: 11.8px; font-weight: 800; color: #e8c36c; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-bar">
      <div>
        <div class="title">📊 向前分账系统 V31.6 · 实盘永久收益 × 精品股 5 日追踪</div>
        <div class="meta">最近交易日：{_esc(trade_date)} ｜ 更新时间：{_esc(now_str)} ｜ 持仓数据永久留存 · 精选股满 5 天第 6 日自动移出</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回三核驾驶舱</a>
    </div>

    <div class="sec">
      <div class="sec-hd">
        <div class="sec-t">💼 一、我的实盘持仓永久收益账本（永久保存 · 永不删除）</div>
        <div class="sec-sub">在持 {len(open_recs)} 只 ｜ 已平仓 {len(closed_recs)} 笔 ｜ 合计 {len(h_recs)} 笔记录</div>
      </div>
      <div class="kpi-grid">
        <div class="kpi"><div class="kpi-k">总计持仓/交割笔数</div><div class="kpi-v">{len(h_recs)} 笔</div></div>
        <div class="kpi"><div class="kpi-k">已平仓胜率</div><div class="kpi-v {'up' if win_rate >= 50 else 'dn'}">{win_rate:.1f}% <span style="font-size:11px;color:#94a3b8;">({win_closed}/{len(closed_recs)})</span></div></div>
        <div class="kpi"><div class="kpi-k">累计总净收益(含在持)</div><div class="kpi-v {_pct_cls(all_sum)}">{_fmt_pct(all_sum)}</div></div>
        <div class="kpi"><div class="kpi-k">单笔均盈 / 极值</div><div class="kpi-v {_pct_cls(all_avg)}">{_fmt_pct(all_avg)} <span style="font-size:10.5px;color:#94a3b8;">({max_win:+.1f}%/{max_loss:+.1f}%)</span></div></div>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr><th>股票 / 轨道</th><th>状态</th><th>买入价 / 日期</th><th>现价 / 卖出价</th><th>净收益率 / 最高</th><th>备注</th></tr>
          </thead>
          <tbody>{''.join(h_rows_html)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <div class="sec-hd">
        <div class="sec-t">🎯 二、每日精选精品股 · 5 日追踪观察池（第1~5天逐日记录 · 第6天自动移出）</div>
        <div class="sec-sub">当前在池 {len(w_active)} 只 ｜ 池内正收益 {act_win}/{len(w_active)} ｜ 当前平均累计 {act_avg:+.2f}%</div>
      </div>
      <div class="kpi-grid">
        <div class="kpi"><div class="kpi-k">5日追踪在池数</div><div class="kpi-v">{len(w_active)} 只</div></div>
        <div class="kpi"><div class="kpi-k">在池正收益占比</div><div class="kpi-v {'up' if (w_active and act_win * 2 >= len(w_active)) else 'flat'}">{(act_win / len(w_active) * 100.0 if w_active else 0.0):.1f}%</div></div>
        <div class="kpi"><div class="kpi-k">在池平均累计涨跌</div><div class="kpi-v {_pct_cls(act_avg)}">{_fmt_pct(act_avg)}</div></div>
        <div class="kpi"><div class="kpi-k">历史满5日毕业均盈</div><div class="kpi-v {_pct_cls(done_avg)}">{_fmt_pct(done_avg)} <span style="font-size:10.5px;color:#94a3b8;">(胜{done_wr:.0f}%·{done_n}只)</span></div></div>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr><th>股票 / 行业</th><th>入选体系 / 基准价</th><th>追踪进度</th><th>第1天(D1)</th><th>第2天(D2)</th><th>第3天(D3)</th><th>第4天(D4)</th><th>第5天(D5)</th><th>5日累计 / 最高</th></tr>
          </thead>
          <tbody>{''.join(w_rows_html)}</tbody>
        </table>
      </div>
      {arch_rows_html}
    </div>
  </div>
</body>
</html>
"""
    os.makedirs(os.path.dirname(FORWARD_HTML_OUT), exist_ok=True)
    with open(FORWARD_HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已生成新版双账本向前分账页 {FORWARD_HTML_OUT}（永久持仓={len(h_recs)}笔 | 5日观察活跃={len(w_active)}只）", flush=True)


def run_forward_update(state_obj=None, qt_map=None):
    if state_obj is None:
        state_obj = _load_json(DATA_FILE, {"rows": []})
    if qt_map is None:
        qt_map = {}
    trade_date = str((state_obj or {}).get("trade_date") or v98.get_bj_now().strftime("%Y-%m-%d"))[:10]
    journal = sync_permanent_holdings_journal(state_obj, qt_map, trade_date)
    watch_db = sync_5day_picks_watch(state_obj, qt_map, trade_date)
    render_forward_html(journal, watch_db, trade_date)
    return journal, watch_db


if __name__ == "__main__":
    run_forward_update()
