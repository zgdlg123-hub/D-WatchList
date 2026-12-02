import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98
import v13_engines as v13

POOL_FILE = "stock_pool.json"
DATA_IN = "docs/data.json"
CHARTS_IN = "docs/charts.json"
FORWARD_POOL_FILE = "forward_pool.json"
FORWARD_CHARTS_OUT = "docs/forward_charts.json"
FORWARD_SUMMARY_OUT = "docs/forward_summary.json"
HTML_OUT = "docs/forward.html"
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or 0.20)
MIN_PICK_SCORE = 90


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj, compact=False):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=2)


def parse_lw_to_wan(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0))
    return num * 10000.0 if "亿" in s else num


def fmt_wan_str(w):
    if w is None:
        return "-"
    v = float(w)
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    av = abs(v)
    return f"{sign}{av / 10000.0:.2f}亿" if av >= 10000.0 else f"{sign}{av:.2f}万"


def classify_lw_tag(mp_val, ap_val):
    mp = parse_lw_to_wan(mp_val)
    ap = parse_lw_to_wan(ap_val)
    if mp is None and ap is None:
        return "待老王/纯技术"
    m = float(mp or 0.0)
    a = float(ap or 0.0)
    if m > 0 and a > 0:
        return "明暗双入"
    if a > 0 and m <= 0:
        return "明砸暗吸" if (m + a >= 0 or a >= abs(m) * 0.55) else "暗盘微承"
    if m > 0 and a < 0:
        return "明拉暗砸(诱多)"
    return "双线净流出"


def simulate_v156_dip_safe(sig_close, bars_after, fee_pct=0.20):
    """V15.6 实盘温和绿盘低吸(-1.5%, 开盘-3.0%~+1.0%) 方案A(卖6) & 方案B(卖8) 安全结算器"""
    if hasattr(v13, "simulate_v156_dip_trade"):
        try:
            res = v13.simulate_v156_dip_trade(sig_close, bars_after, fee_pct=fee_pct)
            if isinstance(res, dict):
                return res
        except Exception:
            pass
    if sig_close <= 0 or not bars_after:
        return None
    b1 = bars_after[0]
    o1, h1, l1, c1 = float(b1[1]), float(b1[2]), float(b1[3]), float(b1[4])
    open_pct = (o1 / sig_close - 1.0) * 100.0
    dip_px = round(sig_close * 0.985, 2)
    if open_pct > 1.0:
        return {"filled": False, "entry": None, "ret_x6": None, "ret_x8": None, "tag": f"高开+{open_pct:.1f}%放弃"}
    if open_pct < -3.0:
        return {"filled": False, "entry": None, "ret_x6": None, "ret_x8": None, "tag": f"低开{open_pct:.1f}%放弃"}
    if l1 > dip_px:
        return {"filled": False, "entry": None, "ret_x6": None, "ret_x8": None, "tag": "未踩-1.5%踏空"}
    entry = min(o1, dip_px)
    stop_px = entry * 0.965
    # 简化精确结算 T+1 ~ T+2（支持已走 1 日或 2 日）
    if len(bars_after) < 2:
        cur_ret = round((c1 / entry - 1.0) * 100.0 - fee_pct, 2)
        return {"filled": True, "entry": round(entry, 2), "ret_x6": cur_ret, "ret_x8": cur_ret, "tag": f"T+1低吸已成交({entry:.2f})"}
    b2 = bars_after[1]
    o2, h2, l2, c2 = float(b2[1]), float(b2[2]), float(b2[3]), float(b2[4])
    # 方案A(卖6): 冲+2.5%卖半，余半T+2保本/冲+6%/尾盘清
    half_sold = (h1 >= entry * 1.025)
    # 方案B(卖8): -3.5%止损 / T1冲+3.5%收+1%激活T2保本(+0.2%) / T2冲+6%锁+5% / T2尾盘清
    be_active = (h1 >= entry * 1.035 and c1 >= entry * 1.010)
    # T2 卖8结算
    if o2 <= stop_px:
        r8 = (o2 / entry - 1.0) * 100.0 - fee_pct
    elif be_active and o2 <= entry * 1.002:
        r8 = (o2 / entry - 1.0) * 100.0 - fee_pct
    elif l2 <= stop_px:
        r8 = -3.5 - fee_pct
    elif be_active and l2 <= entry * 1.002:
        r8 = 0.2 - fee_pct
    elif h2 >= entry * 1.060:
        r8 = max(5.0, (c2 / entry - 1.0) * 100.0) - fee_pct
    else:
        r8 = (c2 / entry - 1.0) * 100.0 - fee_pct
    # T2 卖6结算
    if half_sold:
        r_half1 = 2.5 - fee_pct
        if o2 <= entry * 1.002:
            r_half2 = (o2 / entry - 1.0) * 100.0 - fee_pct
        elif l2 <= entry * 1.002:
            r_half2 = 0.2 - fee_pct
        elif h2 >= entry * 1.060:
            r_half2 = 5.5 - fee_pct
        else:
            r_half2 = (c2 / entry - 1.0) * 100.0 - fee_pct
        r6 = 0.5 * (r_half1 + r_half2)
    else:
        if h2 >= entry * 1.025 and l2 > stop_px:
            r_tail = (c2 / entry - 1.0) * 100.0 - fee_pct
            r6 = 0.5 * (2.5 - fee_pct) + 0.5 * max(0.2 - fee_pct, r_tail)
        else:
            r6 = r8
    return {
        "filled": True,
        "entry": round(entry, 2),
        "ret_x6": round(r6, 2),
        "ret_x8": round(r8, 2),
        "tag": f"已成交({entry:.2f})",
    }


def simulate_3d_safe(entry, stop_px, sell_px, bars_3d, fee_pct=0.20):
    if hasattr(v13, "simulate_3d_certainty"):
        try:
            res = v13.simulate_3d_certainty(entry, stop_px, sell_px, bars_3d, fee_pct=fee_pct)
            if isinstance(res, dict):
                return res
        except Exception:
            pass
    if entry <= 0 or not bars_3d:
        return None
    hi_max = max(float(b[2]) for b in bars_3d)
    lo_min = min(float(b[3]) for b in bars_3d)
    max_up = round((hi_max / entry - 1.0) * 100.0, 2)
    max_dn = round((lo_min / entry - 1.0) * 100.0, 2)
    ret_rule = round((float(bars_3d[-1][4]) / entry - 1.0) * 100.0 - fee_pct, 2)
    for b in bars_3d:
        o, h, l, c = float(b[1]), float(b[2]), float(b[3]), float(b[4])
        if stop_px > 0 and o <= stop_px:
            ret_rule = round((o / entry - 1.0) * 100.0 - fee_pct, 2)
            break
        if stop_px > 0 and l <= stop_px:
            ret_rule = round((stop_px / entry - 1.0) * 100.0 - fee_pct, 2)
            break
        if sell_px > 0 and h >= sell_px:
            ret_rule = round((sell_px / entry - 1.0) * 100.0 - fee_pct, 2)
            break
    return {"max_up_3d": max_up, "max_dn_3d": max_dn, "ret_rule_3d": ret_rule}


def extract_detail_snapshot(dr, fallback_pool_item=None, rt=None):
    """提取与首页驾驶舱弹窗 1:1 兼容的完整详情快照"""
    item = fallback_pool_item or {}
    if isinstance(dr, dict) and dr.get("code"):
        d = {k: v for k, v in dr.items() if not str(k).startswith("_")}
        if item.get("hold_cost") and not d.get("hold_cost"):
            d["hold_cost"] = round(v98.to_float(item.get("hold_cost"), 0.0), 3)
            d["hold_peak"] = item.get("hold_peak") or d["hold_cost"]
            d["hold_dd_pct"] = item.get("hold_dd_pct") or 3.5
            d["hold_date"] = item.get("hold_date") or ""
        return d
    cp = round(float((rt or {}).get("close") or item.get("hold_cost") or 0.0), 2)
    prev_c = float((rt or {}).get("prev_close") or cp or 1.0)
    chg = round(((cp - prev_c) / prev_c * 100.0), 2) if prev_c > 0 else 0.0
    dip_px = round(cp * 0.985, 2) if cp > 0 else 0.0
    hc = v98.to_float(item.get("hold_cost"), 0.0)
    return {
        "code": str(item.get("code") or "").strip(),
        "name": (rt or {}).get("name") or item.get("name") or "",
        "real_industry": item.get("real_industry") or "",
        "pool_type": "DIAG",
        "v98_tag": item.get("v98_tag") or "追踪留档",
        "hit_summary": "待重算",
        "rank_score": 0,
        "focus_score": 0,
        "v156_score": 0,
        "price": cp,
        "change_pct": chg,
        "hsl": round(float((rt or {}).get("turnover") or 0.0), 1),
        "mv": round(float((rt or {}).get("float_mv") or 0.0), 0),
        "hold_cost": round(hc, 3) if hc > 0 else None,
        "hold_peak": item.get("hold_peak") or (round(hc, 3) if hc > 0 else None),
        "hold_dd_pct": item.get("hold_dd_pct") or 3.5,
        "hold_date": item.get("hold_date") or "",
        "zones": {
            "dip_px": dip_px,
            "stop_line": round(cp * 0.965, 2) if cp > 0 else 0.0,
            "buy_lo": round(cp * 0.978, 2) if cp > 0 else 0.0,
            "buy_hi": round(cp * 0.992, 2) if cp > 0 else 0.0,
            "sell_lo": round(cp * 1.035, 2) if cp > 0 else 0.0,
            "sell_hi": round(cp * 1.060, 2) if cp > 0 else 0.0,
        },
    }


def build_record_from_source(code, track_kind, trade_date, data_row, pool_item, rt, env_label):
    detail = extract_detail_snapshot(data_row, pool_item, rt)
    name = str(detail.get("name") or (pool_item or {}).get("name") or code)
    pt = str(detail.get("pool_type") or "DIAG")
    score = int(v98.to_float(detail.get("rank_score"), v98.to_float(detail.get("focus_score"), 0)))
    tech_sc = int(v98.to_float(detail.get("focus_score"), 0))
    hold_cost = v98.to_float(detail.get("hold_cost"), v98.to_float((pool_item or {}).get("hold_cost"), 0.0))
    is_hold = (track_kind == "HOLD") or (hold_cost > 0)
    cur_px = round(v98.to_float((rt or {}).get("close"), v98.to_float(detail.get("price"), hold_cost)), 2)
    entry_px = round(hold_cost, 3) if (is_hold and hold_cost > 0) else cur_px
    z = detail.get("zones") if isinstance(detail.get("zones"), dict) else {}
    mp_val = detail.get("lw_mingpan")
    ap_val = detail.get("lw_anpan")
    mp_w = parse_lw_to_wan(mp_val)
    ap_w = parse_lw_to_wan(ap_val)
    tot_w = round(float(mp_w or 0.0) + float(ap_w or 0.0), 2) if (mp_w is not None or ap_w is not None) else None
    rec_date = str((pool_item or {}).get("hold_date") or trade_date) if is_hold else trade_date
    if len(rec_date) < 10:
        rec_date = trade_date
    return {
        "id": f"{'HOLD' if is_hold else 'TOP90'}_{rec_date}_{code}",
        "code": code,
        "name": name,
        "date": rec_date,
        "track_kind": "HOLD" if is_hold else "TOP90",
        "is_hold": is_hold,
        "hold_cost": round(hold_cost, 3) if hold_cost > 0 else None,
        "pool_type": pt,
        "hit_summary": str(detail.get("hit_summary") or detail.get("v98_tag") or pt),
        "industry": str(detail.get("real_industry") or "主板"),
        "score": score,
        "tech_score": tech_sc,
        "v156_score": float(detail.get("v156_score") or 0.0),
        "lw_mingpan": mp_val,
        "lw_anpan": ap_val,
        "lw_total_wan": tot_w,
        "lw_tag": classify_lw_tag(mp_val, ap_val),
        "lw_ts": str(detail.get("lw_ts") or ""),
        "env": env_label,
        "sig_close": cur_px,
        "entry": entry_px,
        "stop_line": round(v98.to_float(z.get("stop_line"), entry_px * 0.965), 2) if entry_px > 0 else 0.0,
        "sell_lo": round(v98.to_float(z.get("sell_lo"), entry_px * 1.035), 2) if entry_px > 0 else 0.0,
        "sell_hi": round(v98.to_float(z.get("sell_hi"), entry_px * 1.060), 2) if entry_px > 0 else 0.0,
        "price_now": cur_px,
        "chg_now": round(v98.to_float(detail.get("change_pct"), 0.0), 2),
        "tracked_days": 0,
        "status": "today_new",
        "settled_date": "",
        "next_open_pct": None,
        "ret_t1": None,
        "ret_t2": None,
        "max_up_3d": None,
        "max_dn_3d": None,
        "ret_rule_3d": None,
        "v156_dip_filled": None,
        "v156_dip_entry": None,
        "v156_ret_x6": None,
        "v156_ret_x8": None,
        "v156_dip_tag": "待次日开盘",
        "cum_ret_now": round((cur_px / hold_cost - 1.0) * 100.0, 2) if (is_hold and hold_cost > 0 and cur_px > 0) else None,
        "detail": detail,
    }


def update_records_performance(records, quotes, trade_date):
    need_codes = sorted({
        str(r.get("code") or "").strip()
        for r in records
        if str(r.get("code") or "").strip() and str(r.get("date") or "") < trade_date and r.get("status") != "settled_3d"
    })
    kline_map = {}
    if need_codes:
        def _fk(c):
            df, _, _ = v98.fetch_daily_kline(v98.code_to_symbol(c), days=30, qfq=True)
            if df is None or df.empty:
                return c, []
            bars = [
                (str(row["date"]), float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"]))
                for _, row in df.iterrows()
            ]
            return c, bars

        with ThreadPoolExecutor(max_workers=8) as ex:
            for c, bars in ex.map(_fk, need_codes):
                kline_map[c] = bars

    for rec in records:
        code = str(rec.get("code") or "").strip()
        q = quotes.get(v98.code_to_symbol(code))
        if q and float(q.get("close") or 0) > 0:
            cur_px = round(float(q["close"]), 2)
            prev_c = float(q.get("prev_close") or cur_px or 1.0)
            chg_now = round((cur_px - prev_c) / prev_c * 100.0, 2) if prev_c > 0 else 0.0
            rec["price_now"] = cur_px
            rec["chg_now"] = chg_now
            if isinstance(rec.get("detail"), dict):
                rec["detail"]["price"] = cur_px
                rec["detail"]["change_pct"] = chg_now
                if q.get("open"):
                    rec["detail"]["day_open"] = round(float(q["open"]), 2)
                if q.get("high"):
                    rec["detail"]["day_high"] = round(float(q["high"]), 2)
                if q.get("low"):
                    rec["detail"]["day_low"] = round(float(q["low"]), 2)
                if q.get("turnover") is not None:
                    rec["detail"]["hsl"] = round(float(q["turnover"]), 1)

        rec_date = str(rec.get("date") or "")
        is_hold = bool(rec.get("is_hold") or rec.get("track_kind") == "HOLD" or v98.to_float(rec.get("hold_cost"), 0.0) > 0)
        hold_cost = v98.to_float(rec.get("hold_cost"), 0.0)

        # 实时至今盈亏：今日新入池且非持仓时不强行扣 0.20% 假亏！
        cur_px = v98.to_float(rec.get("price_now"), 0.0)
        if is_hold and hold_cost > 0 and cur_px > 0:
            rec["cum_ret_now"] = round((cur_px / hold_cost - 1.0) * 100.0, 2)
        elif rec_date < trade_date and cur_px > 0:
            base_px = v98.to_float(rec.get("v156_dip_entry") if rec.get("v156_dip_filled") else rec.get("entry"), 0.0)
            if base_px > 0:
                rec["cum_ret_now"] = round((cur_px / base_px - 1.0) * 100.0 - FEE_PCT, 2)
        else:
            rec["cum_ret_now"] = None

        if rec_date >= trade_date:
            rec["status"] = "holding" if is_hold else "today_new"
            rec["tracked_days"] = 0
            if not is_hold:
                rec["v156_dip_tag"] = "待次日开盘"
            continue

        if rec.get("status") != "settled_3d":
            bars = kline_map.get(code) or []
            after_bars = [b for b in bars if b[0] > rec_date]
            rec["tracked_days"] = min(len(after_bars), 3)
            sig_c = v98.to_float(rec.get("sig_close"), v98.to_float(rec.get("entry"), 0.0))
            if after_bars and sig_c > 0:
                rec["next_open_pct"] = round((after_bars[0][1] / sig_c - 1.0) * 100.0, 2)
                rec["ret_t1"] = round((after_bars[0][4] / sig_c - 1.0) * 100.0 - FEE_PCT, 2)
                hi_so_far = max(b[2] for b in after_bars[:3])
                lo_so_far = min(b[3] for b in after_bars[:3])
                rec["max_up_3d"] = round((hi_so_far / sig_c - 1.0) * 100.0, 2)
                rec["max_dn_3d"] = round((lo_so_far / sig_c - 1.0) * 100.0, 2)
                dip_sim = simulate_v156_dip_safe(sig_c, after_bars[:3], fee_pct=FEE_PCT)
                if dip_sim:
                    rec["v156_dip_filled"] = bool(dip_sim["filled"])
                    rec["v156_dip_entry"] = dip_sim["entry"]
                    rec["v156_ret_x6"] = dip_sim["ret_x6"]
                    rec["v156_ret_x8"] = dip_sim["ret_x8"]
                    rec["v156_dip_tag"] = dip_sim["tag"]
            if len(after_bars) >= 2 and sig_c > 0:
                rec["ret_t2"] = round((after_bars[1][4] / sig_c - 1.0) * 100.0 - FEE_PCT, 2)
            if len(after_bars) >= 3 and sig_c > 0:
                stop_eff = v98.to_float(rec.get("stop_line"), sig_c * 0.965)
                sell_eff = v98.to_float(rec.get("sell_lo"), sig_c * 1.035)
                sim3 = simulate_3d_safe(sig_c, stop_eff, sell_eff, after_bars[:3], fee_pct=FEE_PCT)
                if sim3:
                    rec["max_up_3d"] = sim3["max_up_3d"]
                    rec["max_dn_3d"] = sim3["max_dn_3d"]
                    rec["ret_rule_3d"] = sim3["ret_rule_3d"]
                rec["status"] = "settled_3d"
                rec["settled_date"] = after_bars[2][0]
            else:
                rec["status"] = "holding" if is_hold else "tracking"


def calc_stats_summary(records, trade_date):
    holds = [r for r in records if r.get("is_hold") or r.get("track_kind") == "HOLD"]
    top90 = [r for r in records if not (r.get("is_hold") or r.get("track_kind") == "HOLD")]
    settled = [r for r in top90 if r.get("status") == "settled_3d"]
    dip_checked = [r for r in top90 if r.get("v156_dip_filled") in (True, False)]
    dip_filled = [r for r in dip_checked if r.get("v156_dip_filled") is True]

    def _agg(arr, key):
        vals = [float(x[key]) for x in arr if x.get(key) is not None]
        if not vals:
            return {"cnt": 0, "win": 0.0, "avg": 0.0}
        return {
            "cnt": len(vals),
            "win": round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1),
            "avg": round(sum(vals) / len(vals), 2),
        }

    # 滚动近 20 笔温度计
    recent20 = sorted(dip_filled, key=lambda x: str(x.get("date") or ""), reverse=True)[:20]
    x8_all = _agg(dip_filled, "v156_ret_x8")
    x6_all = _agg(dip_filled, "v156_ret_x6")
    x8_r20 = _agg(recent20, "v156_ret_x8")
    x6_r20 = _agg(recent20, "v156_ret_x6")
    fill_rate = round(len(dip_filled) / len(dip_checked) * 100.0, 1) if dip_checked else 0.0

    # 持仓平均盈亏
    hold_pnls = [float(r["cum_ret_now"]) for r in holds if r.get("cum_ret_now") is not None]
    hold_avg_pnl = round(sum(hold_pnls) / len(hold_pnls), 2) if hold_pnls else None

    # 昨日/最近前一日入池 -> 今日实况复盘
    prev_dates = sorted({str(r.get("date") or "") for r in records if str(r.get("date") or "") < trade_date}, reverse=True)
    last_prev_date = prev_dates[0] if prev_dates else ""
    yest_recs = [r for r in records if str(r.get("date") or "") == last_prev_date] if last_prev_date else []

    # 按老王资金分类对比
    lw_groups = []
    for lbl in ("明暗双入", "明砸暗吸", "待老王/纯技术", "明拉暗砸(诱多)", "双线净流出"):
        sub = [r for r in top90 if r.get("lw_tag") == lbl]
        if not sub:
            continue
        sub_f = [r for r in sub if r.get("v156_dip_filled") is True]
        lw_groups.append({
            "label": lbl,
            "total": len(sub),
            "filled": len(sub_f),
            "x6": _agg(sub_f, "v156_ret_x6"),
            "x8": _agg(sub_f, "v156_ret_x8"),
        })

    # 按形态分类对比
    pt_cn = {
        "LOW_QI": "👑低灯启",
        "DI_TO_QI": "🔥底→启",
        "KW_RES": "⚡提纯共振",
        "BOX_BREAK": "📦箱体倍阳",
        "GAP_BREAK": "⚡突破缺口",
        "DRAGON": "🚀低位龙头",
        "DIAG": "📌自选/其他",
    }
    pt_groups = []
    for pt_k, pt_name in pt_cn.items():
        sub = [r for r in top90 if r.get("pool_type") == pt_k]
        if not sub:
            continue
        sub_f = [r for r in sub if r.get("v156_dip_filled") is True]
        pt_groups.append({
            "label": pt_name,
            "total": len(sub),
            "filled": len(sub_f),
            "x6": _agg(sub_f, "v156_ret_x6"),
            "x8": _agg(sub_f, "v156_ret_x8"),
        })

    return {
        "hold_cnt": len(holds),
        "hold_avg_pnl": hold_avg_pnl,
        "top90_cnt": len(top90),
        "settled_cnt": len(settled),
        "fill_rate": fill_rate,
        "x8_all": x8_all,
        "x6_all": x6_all,
        "x8_r20": x8_r20,
        "x6_r20": x6_r20,
        "last_prev_date": last_prev_date,
        "yest_cnt": len(yest_recs),
        "lw_groups": lw_groups,
        "pt_groups": pt_groups,
    }


FORWARD_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V15.6 实战前向追踪池（已持仓 + 每日≥90分精选）</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <script>
    (function fallbackEcharts(urls, idx) {
      if (window.echarts || idx >= urls.length) return;
      var s = document.createElement("script");
      s.src = urls[idx];
      s.onerror = function() { fallbackEcharts(urls, idx + 1); };
      document.head.appendChild(s);
    })([
      "https://cdn.staticfile.net/echarts/5.5.0/echarts.min.js",
      "https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"
    ], 0);
  </script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #070b14; color: #e2e8f0; padding: 10px; }
    .wrap { max-width: 1460px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; padding: 12px 14px; background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; }
    h1 { font-size: 17px; margin: 0; color: #facc15; letter-spacing: -0.2px; }
    .meta { font-size: 11.8px; color: #94a3b8; margin-top: 3px; line-height: 1.5; }
    .top-btns { display: flex; gap: 7px; flex-wrap: wrap; }
    .btn { border: none; border-radius: 8px; padding: 7px 11px; font-size: 12.2px; font-weight: 700; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 4px; }
    .btn-home { background: #2563eb; color: #fff; }
    .btn-refresh { background: #059669; color: #fff; }
    .rule-note { background: linear-gradient(135deg, rgba(30,58,138,0.28), #0f1624); border: 1px solid #263859; border-radius: 11px; padding: 9px 12px; font-size: 12px; color: #cbd5e1; line-height: 1.6; margin-bottom: 10px; }
    .rule-note b { color: #facc15; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    @media (max-width: 760px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f1624; border: 1px solid #1e293b; border-radius: 11px; padding: 10px 11px; }
    .kpi .k { font-size: 11.2px; color: #94a3b8; font-weight: 700; }
    .kpi .v { font-size: 20px; font-weight: 900; margin: 4px 0 2px 0; color: #f8fafc; }
    .kpi .s { font-size: 10.8px; color: #94a3b8; line-height: 1.4; }
    .sec-card { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 11px 12px; margin-bottom: 10px; }
    .sec-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
    .sec-hd h2 { margin: 0; font-size: 14px; color: #f8fafc; }
    .sec-hd span { font-size: 11px; color: #94a3b8; }
    .yest-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 7px; }
    .yest-item { background: #141d2e; border: 1px solid #26344d; border-radius: 9px; padding: 8px 10px; cursor: pointer; transition: border-color .15s; }
    .yest-item:hover { border-color: #facc15; }
    .yi-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 4px; }
    .yi-name { font-size: 13px; font-weight: 800; color: #f8fafc; }
    .yi-sub { font-size: 11.2px; color: #cbd5e1; line-height: 1.5; }
    .grid2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 10px; }
    @media (max-width: 820px) { .grid2 { grid-template-columns: 1fr; } }
    .tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 9px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 680px; font-size: 12px; }
    th, td { padding: 8px 7px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; vertical-align: middle; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; font-size: 11.5px; }
    td.left, th.left { text-align: left; }
    tr.hold-row td { background: rgba(30,58,138,0.14); }
    .stk-btn { cursor: pointer; text-align: left; display: inline-block; }
    .stk-btn:hover .stk-nm { color: #facc15; text-decoration: underline; }
    .stk-r1 { display: flex; align-items: center; gap: 5px; }
    .sc-pill { display: inline-flex; align-items: center; justify-content: center; min-width: 24px; padding: 1px 5px; border-radius: 5px; font-size: 11px; font-weight: 900; background: #1e293b; color: #facc15; }
    .sc-pill.s90 { background: linear-gradient(135deg, #b45309, #dc2626); color: #fef08a; }
    .stk-nm { font-size: 13px; font-weight: 800; color: #f8fafc; }
    .stk-cd { font-size: 10.8px; color: #94a3b8; margin-top: 2px; }
    .stk-tap { font-size: 9.8px; color: #38bdf8; margin-left: 4px; font-weight: 700; }
    .pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }
    .pill.hold { background: rgba(2,132,199,0.28); color: #7dd3fc; border: 1px solid #38bdf8; }
    .pill.top90 { background: rgba(234,179,8,0.22); color: #fef08a; border: 1px solid #eab308; }
    .pill.done { background: rgba(22,163,74,0.22); color: #86efac; border: 1px solid #22c55e; }
    .pill.run { background: rgba(59,130,246,0.2); color: #93c5fd; border: 1px solid #60a5fa; }
    .pill.new { background: rgba(148,163,184,0.18); color: #cbd5e1; border: 1px solid #475569; }
    .up { color: #f87171; font-weight: 700; }
    .down { color: #4ade80; font-weight: 700; }
    .muted { color: #94a3b8; }
    .lw-col { font-size: 11px; line-height: 1.42; text-align: left; display: inline-block; }
    .lw-sum { border-top: 1px dashed #334155; margin-top: 2px; padding-top: 2px; font-weight: 800; }

    /* ===== 同首页 1:1 黑曜石详情弹窗 + 左右悬浮居中关闭按钮 + 点击四图放大 ===== */
    .chart-modal-bg { display: none; position: fixed; inset: 0; background: rgba(3,7,14,0.92); backdrop-filter: blur(4px); z-index: 120; overflow-y: auto; padding: 8px; }
    .chart-modal-bg.show { display: block; }
    .chart-sheet { max-width: 960px; margin: 0 auto; background: #090d16; color: #e2e8f0; border: 1px solid #1e293b; border-radius: 16px; padding: 14px; box-shadow: 0 20px 50px rgba(0,0,0,0.65); }
    .cs-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; padding-bottom: 10px; margin-bottom: 10px; border-bottom: 1px solid rgba(148,163,184,0.14); }
    .cs-title { font-size: 17px; font-weight: 800; color: #f8fafc; }
    .cs-sub { font-size: 11.5px; color: #94a3b8; margin-top: 3px; }
    .cs-close { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 9px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; cursor: pointer; flex-shrink: 0; }
    .cs-fresh-row { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .cs-fr-btn { background: #141d2e; color: #cbd5e1; border: 1px solid #2b3b55; border-radius: 7px; padding: 5px 9px; font-size: 11.5px; font-weight: 700; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; }
    .cs-float-close { display: none; position: fixed; top: 50%; transform: translateY(-50%); z-index: 155; width: 30px; padding: 11px 4px; background: rgba(15,23,42,0.84); color: #f8fafc; border: 1px solid rgba(148,163,184,0.5); backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); font-size: 13px; font-weight: 900; line-height: 1.1; cursor: pointer; flex-direction: column; align-items: center; justify-content: center; gap: 3px; box-shadow: 0 4px 16px rgba(0,0,0,0.55); user-select: none; -webkit-tap-highlight-color: transparent; }
    .cs-float-close span { font-size: 10px; font-weight: 700; writing-mode: vertical-rl; letter-spacing: 1px; color: #e2e8f0; }
    .cs-float-close.left { left: 0; border-left: none; border-radius: 0 11px 11px 0; }
    .cs-float-close.right { right: 0; border-right: none; border-radius: 11px 0 0 11px; }
    .cs-float-close:active { background: rgba(220,38,38,0.92); color: #fff; }
    .chart-modal-bg.show .cs-float-close { display: flex; }
    .plain-diag { background: linear-gradient(145deg, #10192b, #0b111e); border: 2px solid #38bdf8; border-radius: 14px; padding: 12px 13px; margin-bottom: 10px; }
    .plain-diag.buy { border-color: #22c55e; background: linear-gradient(145deg, rgba(20,83,45,0.34), #0b111e); }
    .plain-diag.warn { border-color: #f59e0b; background: linear-gradient(145deg, rgba(120,53,15,0.34), #0b111e); }
    .plain-diag.stop { border-color: #ef4444; background: linear-gradient(145deg, rgba(127,29,29,0.38), #0b111e); }
    .pd-head-row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; flex-wrap: wrap; }
    .pd-score-box { display: flex; flex-direction: column; align-items: center; justify-content: center; min-width: 60px; padding: 5px 9px; border-radius: 11px; background: linear-gradient(145deg, #1e293b, #0f172a); border: 2px solid #facc15; flex-shrink: 0; }
    .pd-score-box.hi { border-color: #22c55e; background: linear-gradient(145deg, rgba(22,163,74,0.28), #0f172a); }
    .pd-score-box.mid { border-color: #f59e0b; }
    .pd-score-box.low { border-color: #ef4444; }
    .pd-score-num { font-size: 21px; font-weight: 900; line-height: 1.05; color: #facc15; }
    .pd-score-box.hi .pd-score-num { color: #4ade80; }
    .pd-score-box.low .pd-score-num { color: #f87171; }
    .pd-score-lbl { font-size: 9.8px; font-weight: 700; color: #cbd5e1; margin-top: 2px; }
    .pd-head-right { flex: 1; min-width: 180px; }
    .pd-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
    .pd-title { font-size: 15px; font-weight: 900; color: #fff; }
    .pd-prob { font-size: 11.5px; font-weight: 800; padding: 2.5px 9px; border-radius: 999px; background: rgba(15,23,42,0.85); border: 1px solid rgba(255,255,255,0.2); color: #facc15; }
    .pd-prob.up { color: #4ade80; border-color: rgba(74,222,128,0.5); }
    .pd-prob.dn { color: #f87171; border-color: rgba(248,113,113,0.5); }
    .pd-lw-strip { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 8px; padding: 7px 10px; border-radius: 9px; background: rgba(15,23,42,0.88); border: 1px solid #334155; font-size: 12px; color: #e2e8f0; }
    .pd-lw-strip.good { border-color: rgba(74,222,128,0.45); background: rgba(20,83,45,0.22); }
    .pd-lw-strip.bad { border-color: rgba(248,113,113,0.55); background: rgba(127,29,29,0.28); }
    .pd-lw-strip.miss { border-color: rgba(251,191,36,0.45); background: rgba(120,53,15,0.2); }
    .pd-lw-badge { font-size: 11px; font-weight: 800; padding: 1.5px 7px; border-radius: 999px; background: rgba(30,41,59,0.9); border: 1px solid #475569; color: #facc15; }
    .pd-lw-badge.good { color: #4ade80; border-color: #22c55e; }
    .pd-lw-badge.bad { color: #fca5a5; border-color: #ef4444; }
    .pd-talk { font-size: 12.8px; line-height: 1.62; color: #f1f5f9; background: rgba(15,23,42,0.72); border-radius: 10px; padding: 9px 11px; margin-bottom: 8px; border: 1px solid rgba(148,163,184,0.16); }
    .pd-hm-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-bottom: 8px; }
    @media (max-width: 600px) { .pd-hm-grid { grid-template-columns: 1fr; } }
    .pd-hm-box { border-radius: 9px; padding: 8px 10px; font-size: 12px; line-height: 1.55; }
    .pd-hm-box.ok { background: rgba(22,163,74,0.14); border: 1px solid rgba(74,222,128,0.4); color: #dcfce7; }
    .pd-hm-box.miss { background: rgba(239,68,68,0.13); border: 1px solid rgba(248,113,113,0.4); color: #fee2e2; }
    .pd-hm-box .hm-hd { font-size: 11.5px; font-weight: 800; margin-bottom: 4px; }
    .sev-tag { display: inline-block; font-size: 10px; font-weight: 800; padding: 0.5px 5px; border-radius: 4px; margin-right: 4px; }
    .sev-tag.crit { background: #991b1b; color: #fef08a; border: 1px solid #ef4444; }
    .sev-tag.high { background: rgba(239,68,68,0.25); color: #fca5a5; border: 1px solid #f87171; }
    .sev-tag.med { background: rgba(245,158,11,0.24); color: #fde68a; border: 1px solid #f59e0b; }
    .sev-tag.low { background: rgba(56,189,248,0.2); color: #bae6fd; border: 1px solid #38bdf8; }
    .pd-item { background: rgba(15,23,42,0.92); border: 1px solid #334155; border-radius: 8px; padding: 7px 9px; font-size: 12px; line-height: 1.55; color: #e2e8f0; }
    .pd-item b.k { color: #94a3b8; display: block; font-size: 11px; margin-bottom: 2px; }
    .ruler-card { background: #0f1624; border: 1px solid #26344d; border-radius: 12px; padding: 9px 11px; margin-bottom: 10px; }
    .ruler-hd { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; font-weight: 800; color: #f8fafc; gap: 6px; flex-wrap: wrap; }
    .ruler-stage { font-size: 10.8px; font-weight: 700; padding: 2px 7px; border-radius: 999px; background: #1e293b; color: #38bdf8; }
    .ruler-wrap { position: relative; padding: 21px 4px 6px 4px; }
    .ruler-track { position: relative; height: 10px; border-radius: 999px; background: #1e293b; overflow: visible; }
    .ruler-seg { position: absolute; top: 0; height: 10px; }
    .ruler-tick { position: absolute; top: -4px; width: 2px; height: 18px; background: rgba(226,232,240,0.5); transform: translateX(-50%); }
    .ruler-dot { position: absolute; top: 50%; width: 15px; height: 15px; border-radius: 50%; background: #fff; border: 3px solid #facc15; box-shadow: 0 0 10px rgba(250,204,21,0.9); transform: translate(-50%, -50%); z-index: 4; }
    .ruler-dot-lbl { position: absolute; top: -22px; transform: translateX(-50%); font-size: 10.5px; font-weight: 800; color: #0f172a; background: #facc15; padding: 1px 6px; border-radius: 5px; white-space: nowrap; z-index: 5; }
    .ruler-labels { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }
    @media (max-width: 560px) { .ruler-labels { grid-template-columns: repeat(2, 1fr); } }
    .rl-item { background: #141d2e; border: 1px solid #1f2b42; border-radius: 8px; padding: 5px 6px; text-align: center; }
    .rl-item.active-zone { border-color: #facc15; box-shadow: 0 0 0 1px rgba(250,204,21,0.5); background: #192438; }
    .rl-item .k { font-size: 10.2px; color: #94a3b8; font-weight: 700; }
    .rl-item .v { font-size: 12.2px; font-weight: 800; margin-top: 2px; }
    .rl-item .d { font-size: 10px; margin-top: 1px; font-weight: 600; color: #cbd5e1; }
    .chart-sec-hd { display: flex; justify-content: space-between; align-items: center; margin: 2px 0 6px 0; font-size: 12px; font-weight: 800; color: #94a3b8; }
    .charts-grid-2x2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
    .pane-box { background: #0e131d; border: 1px solid #1f2937; border-radius: 10px; padding: 6px 8px; min-width: 0; display: flex; flex-direction: column; cursor: pointer; }
    .pane-box:hover { border-color: #38bdf8; }
    .pane-hd-row { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 3px; }
    .pane-txt { font-size: 11px; line-height: 1.38; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; min-width: 0; }
    .pane-zoom-tag { font-size: 9.8px; font-weight: 700; color: #93c5fd; background: rgba(30,58,138,0.45); border: 1px solid rgba(56,189,248,0.35); border-radius: 4px; padding: 1px 5px; white-space: nowrap; flex-shrink: 0; }
    .pane-bot { font-size: 10.5px; line-height: 1.35; margin-top: 3px; padding-top: 3px; border-top: 1px dashed #253046; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .c-main { height: 185px; width: 100%; }
    .c-rad { height: 185px; width: 100%; }
    .c-sub { height: 135px; width: 100%; }
    .c-lights { height: 135px; width: 100%; }
    @media (max-width: 659px) {
      .charts-grid-2x2 { grid-template-columns: 1fr; gap: 7px; }
      .c-main { height: 185px; } .c-rad { height: 130px; } .c-sub { height: 120px; } .c-lights { height: 100px; }
    }
    .chart-zoom-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.95); backdrop-filter: blur(6px); z-index: 185; align-items: center; justify-content: center; padding: 10px; }
    .chart-zoom-bg.show { display: flex; }
    .chart-zoom-sheet { width: 100%; max-width: 1060px; background: #0b101b; border: 1.5px solid #38bdf8; border-radius: 14px; padding: 10px 12px; box-shadow: 0 24px 60px rgba(0,0,0,0.75); }
    .cz-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding-bottom: 7px; margin-bottom: 6px; border-bottom: 1px solid #1e293b; cursor: pointer; }
    .cz-title { font-size: 14px; font-weight: 800; color: #facc15; }
    .cz-tip { font-size: 11.5px; font-weight: 700; color: #e2e8f0; background: #1e293b; border: 1px solid #475569; padding: 4px 10px; border-radius: 999px; white-space: nowrap; }
    .cz-sub { font-size: 11.5px; color: #cbd5e1; margin-bottom: 6px; line-height: 1.45; }
    .cz-canvas-wrap { width: 100%; cursor: pointer; }
    .c-zoom { width: 100%; height: min(64vh, 480px); min-height: 280px; }
    .cz-bot { font-size: 11.5px; color: #64d2ff; margin-top: 6px; padding-top: 6px; border-top: 1px dashed #253046; line-height: 1.45; cursor: pointer; }
    .fold-box { background: #0f1624; border: 1px solid #1e293b; border-radius: 11px; margin-bottom: 6px; overflow: hidden; }
    .fold-box summary { list-style: none; padding: 9px 12px; font-size: 12.5px; font-weight: 800; color: #cbd5e1; cursor: pointer; display: flex; justify-content: space-between; align-items: center; }
    .fold-box summary::-webkit-details-marker { display: none; }
    .fold-body { padding: 10px 12px; font-size: 12px; color: #e2e8f0; }
    .intel-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 8px; }
    @media (max-width: 560px) { .intel-grid { grid-template-columns: 1fr; } }
    .ig-card { background: #141d2e; border: 1px solid #1e293b; border-radius: 9px; padding: 9px 10px; }
    .ig-t { font-size: 11px; font-weight: 800; color: #94a3b8; margin-bottom: 4px; display: flex; justify-content: space-between; }
    .ig-main { font-size: 12.4px; font-weight: 700; color: #f8fafc; }
    .ig-sub { font-size: 11.4px; color: #cbd5e1; margin-top: 2px; }
    .intel-bar { display: flex; flex-wrap: wrap; gap: 7px; }
    .intel-btn { background: #162033; color: #e2e8f0; border: 1px solid #2b3b55; border-radius: 8px; padding: 6px 10px; font-size: 11.8px; font-weight: 700; text-decoration: none; }
    .b-good { color: #4ade80; font-weight: 700; }
    .b-warn { color: #fbbf24; font-weight: 700; }
    .b-bad { color: #f87171; font-weight: 700; }
    .b-hi { color: #38bdf8; font-weight: 700; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📊 V15.6 实战前向追踪池（已持仓 + 每日 ≥90分精选）</h1>
        <div class="meta" id="metaLine">更新：--</div>
      </div>
      <div class="top-btns">
        <button class="btn btn-refresh" onclick="refreshAllQuotes()">🟢 秒刷现价</button>
        <a class="btn btn-home" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>

    <div class="rule-note">
      <b>纯净收录纪律</b>：本池只永久记录两类高价值标的——<b>① 你的已持仓股</b>（按真实成本追踪盈亏）与 <b>② 每日选出综合评分 ≥90 分的尖子股</b>（彻底剔除低分杂票与当日假亏 `-0.20%`）。<b>直接点击任意股票的名称或代码，即可弹出与首页同款的综合点评、买卖区间地图与四联图（支持点图放大）</b>。
    </div>

    <div class="kpis" id="kpiBar"></div>

    <div class="sec-card" id="yestCard" style="display:none;">
      <div class="sec-hd">
        <h2 id="yestTitle">🔥 昨日入池 · 今日实况复盘墙</h2>
        <span>点击卡片直接看四联图与评价</span>
      </div>
      <div class="yest-grid" id="yestGrid"></div>
    </div>

    <div class="grid2">
      <div class="sec-card" style="margin-bottom:0;">
        <div class="sec-hd"><h2>💰 老王明暗盘真金归因（≥90分池）</h2><span>实盘温和低吸-1.5% 卖6 / 卖8 对比</span></div>
        <div class="tbl-box"><table style="min-width:420px;"><thead><tr><th class="left">资金类别</th><th>收录/成交</th><th>方案A卖6</th><th>方案B卖8</th></tr></thead><tbody id="lwTbody"></tbody></table></div>
      </div>
      <div class="sec-card" style="margin-bottom:0;">
        <div class="sec-hd"><h2>🏆 王牌形态实盘赛马（≥90分池）</h2><span>验证哪套形态最近最能打</span></div>
        <div class="tbl-box"><table style="min-width:420px;"><thead><tr><th class="left">形态类别</th><th>收录/成交</th><th>方案A卖6</th><th>方案B卖8</th></tr></thead><tbody id="ptTbody"></tbody></table></div>
      </div>
    </div>

    <div class="sec-card" style="margin-top:10px;">
      <div class="sec-hd">
        <h2>📒 追踪池总账本（点击股票名称/代码查看完整详情与四联图）</h2>
        <span id="tblCntHint">--</span>
      </div>
      <div class="tabs" id="filterTabs"></div>
      <div class="tbl-box">
        <table>
          <thead>
            <tr>
              <th>入池日 / 来源</th>
              <th class="left">分数 · 股票（点看详情）</th>
              <th>形态 / 命中信号</th>
              <th>老王明暗盘 / 总和</th>
              <th>入池价 / 现价</th>
              <th>3日最高 / 最大坑</th>
              <th>低吸(-1.5%) 卖6 / 卖8</th>
              <th>至今盈亏 / 状态</th>
            </tr>
          </thead>
          <tbody id="mainTbody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- 同首页 1:1 详情弹窗（左右两个跟随屏幕滑动的居中关闭按钮） -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <button class="cs-float-close left" onclick="event.stopPropagation();closeChartModal()" aria-label="关闭">✕<span>关闭</span></button>
    <button class="cs-float-close right" onclick="event.stopPropagation();closeChartModal()" aria-label="关闭">✕<span>关闭</span></button>
    <div class="chart-sheet" id="chartSheet"></div>
  </div>

  <!-- 单图全屏放大层（再轻点一下关闭） -->
  <div class="chart-zoom-bg" id="chartZoomModal" onclick="if(event.target===this) closeChartZoom()">
    <div class="chart-zoom-sheet">
      <div class="cz-head" onclick="closeChartZoom()">
        <div class="cz-title" id="czTitle">📊 图表放大视图</div>
        <div class="cz-tip">轻点图表或点此退出放大 ✕</div>
      </div>
      <div class="cz-sub" id="czSub"></div>
      <div class="cz-canvas-wrap" id="czCanvasWrap">
        <div id="chZoom" class="c-zoom"></div>
      </div>
      <div class="cz-bot" id="czBot" onclick="closeChartZoom()"></div>
    </div>
  </div>

<script>
const FWD = __INITIAL_FWD_JSON__;
let CUR_FILTER = "ALL";
let CHARTS_CACHE = {};
let CHARTS_READY = false;
let ACTIVE_CHARTS = [];
let ZOOM_CHART_INST = null;
let ZOOM_OPEN_KEY = "";
let ZOOM_TOGGLE_TS = 0;
let OPEN_REC_ID = null;

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function getPrefix(code) {
  const c = String(code || "").trim();
  return (c.startsWith("6") || c.startsWith("9")) ? "sh" : ((c.startsWith("0") || c.startsWith("3")) ? "sz" : "bj");
}
function parseToWan(str) {
  if (str === null || str === undefined) return NaN;
  const s = String(str).trim().replace(/,/g, "");
  if (!s) return NaN;
  const n = parseFloat(s.replace(/[万亿元]/g, ""));
  return isNaN(n) ? NaN : (s.includes("亿") ? n * 10000 : n);
}
function fmtWanOrYi(valOrStr) {
  if (valOrStr === null || valOrStr === undefined || String(valOrStr).trim() === "") return `<span class="muted">-</span>`;
  const n = parseToWan(valOrStr);
  if (isNaN(n)) return `<span>${esc(valOrStr)}</span>`;
  const cls = n > 0 ? "up" : (n < 0 ? "down" : "");
  const sign = n > 0 ? "+" : (n < 0 ? "-" : "");
  const av = Math.abs(n);
  return `<span class="${cls}">${av >= 10000 ? `${sign}${(av / 10000).toFixed(2)}亿` : `${sign}${av.toFixed(2)}万`}</span>`;
}
function fmtWanPlain(n) {
  if (n === null || n === undefined || isNaN(Number(n))) return "-";
  const v = Number(n), sign = v > 0 ? "+" : (v < 0 ? "-" : ""), av = Math.abs(v);
  return av >= 10000 ? `${sign}${(av / 10000).toFixed(2)}亿` : `${sign}${av.toFixed(0)}万`;
}
function fmtPct(v, nullTxt="-") {
  if (v === null || v === undefined || isNaN(Number(v))) return `<span class="muted">${nullTxt}</span>`;
  const n = Number(v), cls = n > 0 ? "up" : (n < 0 ? "down" : "");
  return `<span class="${cls}">${n >= 0 ? "+" : ""}${n.toFixed(2)}%</span>`;
}

function getRecById(id) {
  return (FWD.records || []).find(r => r.id === id) || null;
}

function renderHeaderAndKpis() {
  const m = FWD.meta || {};
  const st = FWD.summary || {};
  document.getElementById("metaLine").textContent =
    `最后更新：${m.updated_at || "--"} ｜ 最新交易日：${m.trade_date || "--"} ｜ 追踪总数：${m.total_records || 0} 只（持仓 ${st.hold_cnt || 0} / ≥90分 ${st.top90_cnt || 0}）`;

  const x8 = st.x8_all || { cnt: 0, win: 0, avg: 0 };
  const x6 = st.x6_all || { cnt: 0, win: 0, avg: 0 };
  const x8r = st.x8_r20 || { cnt: 0, win: 0, avg: 0 };
  const holdPnlTxt = st.hold_avg_pnl != null ? `${st.hold_avg_pnl >= 0 ? "+" : ""}${st.hold_avg_pnl.toFixed(2)}%` : "--";
  const holdCls = st.hold_avg_pnl > 0 ? "up" : (st.hold_avg_pnl < 0 ? "down" : "");
  document.getElementById("kpiBar").innerHTML = `
    <div class="kpi">
      <div class="k">💼 已持仓追踪 / 均盈亏</div>
      <div class="v">${st.hold_cnt || 0} 只 <span class="${holdCls}" style="font-size:15px;">${holdPnlTxt}</span></div>
      <div class="s">按真实买入成本实时跟踪</div>
    </div>
    <div class="kpi">
      <div class="k">🏆 ≥90分精选收录 / 成交率</div>
      <div class="v">${st.top90_cnt || 0} 笔 <span style="font-size:14px;color:#38bdf8;">吸成${st.fill_rate || 0}%</span></div>
      <div class="s">已满3日结案 ${st.settled_cnt || 0} 笔（其余追踪中）</div>
    </div>
    <div class="kpi">
      <div class="k">🟠 方案B(卖法8) 实盘战绩</div>
      <div class="v">${x8.cnt ? fmtPct(x8.avg) : '<span class="muted">待成交</span>'}</div>
      <div class="s">总胜率 ${x8.cnt ? x8.win + "%" : "-"} ｜ 近20笔 ${x8r.cnt ? (x8r.avg >= 0 ? "+" : "") + x8r.avg + "%" : "积累中"}</div>
    </div>
    <div class="kpi">
      <div class="k">🟡 方案A(卖6·+2.5%卖半)</div>
      <div class="v">${x6.cnt ? fmtPct(x6.avg) : '<span class="muted">待成交</span>'}</div>
      <div class="s">总胜率 ${x6.cnt ? x6.win + "%" : "-"}（对比卖法8优劣）</div>
    </div>
  `;

  // 昨日入池今日实况墙
  const lastD = st.last_prev_date || "";
  const yList = lastD ? (FWD.records || []).filter(r => r.date === lastD) : [];
  const yCard = document.getElementById("yestCard");
  if (yList.length) {
    yCard.style.display = "block";
    document.getElementById("yestTitle").textContent = `🔥 前一交易日(${lastD})入池 · 今日实况复盘（共${yList.length}只）`;
    document.getElementById("yestGrid").innerHTML = yList.map(r => {
      const tag = r.is_hold ? '<span class="pill hold">持仓</span>' : '<span class="pill top90">≥90分</span>';
      const dipTxt = r.v156_dip_filled === true
        ? `🟢 踩进低吸(${r.v156_dip_entry}) · 卖8 ${fmtPct(r.v156_ret_x8)}`
        : `⏳ ${esc(r.v156_dip_tag || "跟踪中")}`;
      return `<div class="yest-item" onclick="openRecDetail('${esc(r.id)}')">
        <div class="yi-top">
          <span class="yi-name"><span class="sc-pill ${r.score >= 90 ? 's90' : ''}">${r.score}</span> ${esc(r.name)}(${esc(r.code)})</span>
          ${tag}
        </div>
        <div class="yi-sub">
          今现 <b>${Number(r.price_now || 0).toFixed(2)}</b> (${fmtPct(r.chg_now)}) ｜ 至今 ${fmtPct(r.cum_ret_now, "待次日")}<br>
          ${dipTxt}
        </div>
      </div>`;
    }).join("");
  } else {
    yCard.style.display = "none";
  }

  // 老王资金 & 形态对照表
  const renderStatRows = (arr, emptyTxt) => {
    if (!arr || !arr.length) return `<tr><td colspan="4" class="muted" style="padding:14px;">${emptyTxt}</td></tr>`;
    return arr.map(g => `<tr>
      <td class="left"><b>${esc(g.label)}</b></td>
      <td>${g.total} / ${g.filled}</td>
      <td>${g.x6.cnt ? `${fmtPct(g.x6.avg)} (${g.x6.win}%)` : '<span class="muted">待成交</span>'}</td>
      <td>${g.x8.cnt ? `${fmtPct(g.x8.avg)} (${g.x8.win}%)` : '<span class="muted">待成交</span>'}</td>
    </tr>`).join("");
  };
  document.getElementById("lwTbody").innerHTML = renderStatRows(st.lw_groups, "暂无≥90分老王归因样本");
  document.getElementById("ptTbody").innerHTML = renderStatRows(st.pt_groups, "暂无≥90分形态样本");
}

function renderFilterTabs() {
  const recs = FWD.records || [];
  const holdN = recs.filter(r => r.is_hold || r.track_kind === "HOLD").length;
  const top90N = recs.filter(r => !(r.is_hold || r.track_kind === "HOLD")).length;
  const trkN = recs.filter(r => r.status !== "settled_3d").length;
  const setN = recs.filter(r => r.status === "settled_3d").length;
  const defs = [
    ["ALL", `📋 全部 (${recs.length})`],
    ["HOLD", `💼 已持仓 (${holdN})`],
    ["TOP90", `🏆 ≥90分精选 (${top90N})`],
    ["TRACKING", `⏳ 追踪中 (${trkN})`],
    ["SETTLED", `🏁 已满3日 (${setN})`],
  ];
  document.getElementById("filterTabs").innerHTML = defs.map(([k, lbl]) =>
    `<button class="tab ${CUR_FILTER === k ? 'active' : ''}" onclick="CUR_FILTER='${k}';renderFilterTabs();renderMainTable()">${lbl}</button>`
  ).join("");
}

function renderMainTable() {
  const recs = (FWD.records || []).filter(r => {
    if (CUR_FILTER === "HOLD") return Boolean(r.is_hold || r.track_kind === "HOLD");
    if (CUR_FILTER === "TOP90") return !Boolean(r.is_hold || r.track_kind === "HOLD");
    if (CUR_FILTER === "TRACKING") return r.status !== "settled_3d";
    if (CUR_FILTER === "SETTLED") return r.status === "settled_3d";
    return true;
  });
  document.getElementById("tblCntHint").textContent = `当前显示 ${recs.length} / ${(FWD.records || []).length} 笔`;
  if (!recs.length) {
    document.getElementById("mainTbody").innerHTML = `<tr><td colspan="8" class="muted" style="padding:26px;">当前筛选下暂无记录（本池仅收录「已持仓」与「每日总分≥90分」股票）</td></tr>`;
    return;
  }
  document.getElementById("mainTbody").innerHTML = recs.map(r => {
    const isH = Boolean(r.is_hold || r.track_kind === "HOLD");
    const kindPill = isH ? `<span class="pill hold">💼持仓</span>` : `<span class="pill top90">🏆≥90分</span>`;
    const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
    const hasLw = !isNaN(mpW) || !isNaN(apW);
    const totW = hasLw ? ((isNaN(mpW) ? 0 : mpW) + (isNaN(apW) ? 0 : apW)) : r.lw_total_wan;
    const lwHtml = `<div class="lw-col">明 ${fmtWanOrYi(r.lw_mingpan)}<br>暗 ${fmtWanOrYi(r.lw_anpan)}<div class="lw-sum">合 ${totW != null ? fmtWanOrYi(totW) : '<span class="muted">-</span>'}</div></div>`;
    const entryLbl = isH && r.hold_cost ? `成本 ${Number(r.hold_cost).toFixed(2)}` : `入 ${Number(r.entry || 0).toFixed(2)}`;
    const maxMinHtml = (r.max_up_3d != null || r.max_dn_3d != null)
      ? `${fmtPct(r.max_up_3d)} / ${fmtPct(r.max_dn_3d)}`
      : `<span class="muted">待次日</span>`;
    const dipHtml = r.v156_dip_filled === true
      ? `<div>卖6 ${fmtPct(r.v156_ret_x6)}</div><div>卖8 ${fmtPct(r.v156_ret_x8)}</div>`
      : `<span class="muted">${esc(r.v156_dip_tag || "待次日开盘")}</span>`;
    let stBadge = `<span class="pill new">今日入池·待次日</span>`;
    if (isH) stBadge = `<span class="pill hold">持仓追踪中</span>`;
    else if (r.status === "settled_3d") stBadge = `<span class="pill done">已满3日结案</span>`;
    else if (r.tracked_days > 0) stBadge = `<span class="pill run">追踪第${r.tracked_days}/3日</span>`;

    return `<tr class="${isH ? 'hold-row' : ''}">
      <td><div>${esc(r.date)}</div><div style="margin-top:3px;">${kindPill}</div></td>
      <td class="left">
        <div class="stk-btn" onclick="openRecDetail('${esc(r.id)}')">
          <div class="stk-r1">
            <span class="sc-pill ${r.score >= 90 ? 's90' : ''}">${r.score}</span>
            <span class="stk-nm">${esc(r.name)}</span>
            <span class="stk-tap">详情▸</span>
          </div>
          <div class="stk-cd">${esc(r.code)} · ${esc(r.industry || "主板")}</div>
        </div>
      </td>
      <td><div style="font-weight:700;color:#e2e8f0;">${esc(r.hit_summary || r.pool_type)}</div><div style="font-size:10.5px;color:#94a3b8;">技分 ${r.tech_score || 0} · ${esc(r.env || "-")}</div></td>
      <td>${lwHtml}</td>
      <td><div>${entryLbl}</div><div>现 <b>${Number(r.price_now || 0).toFixed(2)}</b> (${fmtPct(r.chg_now)})</div></td>
      <td>${maxMinHtml}</td>
      <td>${dipHtml}</td>
      <td><div>${fmtPct(r.cum_ret_now, "待次日")}</div><div style="margin-top:3px;">${stBadge}</div></td>
    </tr>`;
  }).join("");
}

// ==================== 同步拉取四联图数据包 ====================
async function ensureForwardChartsLoaded(force=false) {
  if (CHARTS_READY && !force) return CHARTS_CACHE;
  const loadOne = async (url) => {
    try {
      const resp = await fetch(url + "?_=" + Date.now(), { cache: "no-store" });
      if (resp.ok) return await resp.json();
    } catch (_) {}
    return {};
  };
  const [fc, mc] = await Promise.all([loadOne("./forward_charts.json"), loadOne("./charts.json")]);
  CHARTS_CACHE = Object.assign({}, fc || {}, mc || {});
  CHARTS_READY = true;
  return CHARTS_CACHE;
}

// ==================== 实时刷新腾讯现价 ====================
function refreshAllQuotes(singleCode="") {
  const recs = FWD.records || [];
  const codes = singleCode ? [singleCode] : Array.from(new Set(recs.map(r => String(r.code).trim()).filter(Boolean)));
  if (!codes.length) return;
  const syms = codes.map(c => getPrefix(c) + c);
  const old = document.getElementById("fwdQtScript");
  if (old) old.remove();
  const sc = document.createElement("script");
  sc.id = "fwdQtScript"; sc.charset = "gbk";
  sc.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
  sc.onload = () => {
    recs.forEach(r => {
      const c = String(r.code).trim();
      const raw = window["v_" + getPrefix(c) + c];
      if (!raw) return;
      const p = raw.split("~");
      if (p.length < 40) return;
      const px = parseFloat(p[3]), prev = parseFloat(p[4]), hsl = parseFloat(p[38]);
      if (px > 0) {
        r.price_now = px;
        if (prev > 0) r.chg_now = Math.round((px - prev) / prev * 10000) / 100;
        if (r.detail) {
          r.detail.price = px;
          if (prev > 0) r.detail.change_pct = r.chg_now;
          if (!isNaN(hsl)) r.detail.hsl = hsl;
        }
        const isH = Boolean(r.is_hold || r.track_kind === "HOLD");
        if (isH && Number(r.hold_cost || 0) > 0) {
          r.cum_ret_now = Math.round((px / Number(r.hold_cost) - 1.0) * 10000) / 100;
        } else if (r.date && FWD.meta && r.date < FWD.meta.trade_date) {
          const base = Number((r.v156_dip_filled && r.v156_dip_entry) ? r.v156_dip_entry : r.entry);
          if (base > 0) r.cum_ret_now = Math.round(((px / base - 1.0) * 100.0 - 0.20) * 100) / 100;
        }
      }
    });
    renderHeaderAndKpis();
    renderMainTable();
    if (OPEN_REC_ID) openRecDetail(OPEN_REC_ID, true);
  };
  document.body.appendChild(sc);
}

// ==================== 详情弹窗：综合点评 + 买卖区间地图 + 2×2四联图 + 点击放大 ====================
function buildModalZones(s) {
  const px = Number(s.price || 0);
  const z0 = (s.zones && typeof s.zones === "object") ? s.zones : {};
  const sigC = Number(s.tech_close || s.signal_close || px || 0);
  const dipPx = Number(z0.dip_px || (sigC > 0 ? Math.round(sigC * 0.985 * 100) / 100 : 0));
  const stopLine = Number(z0.stop_line || (dipPx > 0 ? Math.round(dipPx * 0.965 * 100) / 100 : 0));
  const buyLo = Number(z0.buy_lo || Math.round(Math.max(stopLine * 1.008, dipPx * 0.992) * 100) / 100);
  const buyHi = Number(z0.buy_hi || Math.round(Math.max(buyLo * 1.006, dipPx * 1.006) * 100) / 100);
  const sellLo = Number(z0.sell_lo || Math.round(dipPx * 1.035 * 100) / 100);
  const sellHi = Number(z0.sell_hi || Math.round(dipPx * 1.060 * 100) / 100);
  const split25 = Math.round(dipPx * 1.025 * 100) / 100;
  let zoneLoc = "in-hold", zoneLocTxt = "📍蓝区持股/等绿盘";
  if (px > 0) {
    if (px < stopLine) { zoneLoc = "in-stop"; zoneLocTxt = "📍已破红线止损"; }
    else if (px <= buyHi) { zoneLoc = "in-buy"; zoneLocTxt = "📍已入-1.5%绿买区"; }
    else if (px >= sellLo) { zoneLoc = "in-sell"; zoneLocTxt = "📍入橙区移动锁利"; }
  }
  return { dip_px: dipPx, stop_line: stopLine, buy_lo: buyLo, buy_hi: buyHi, sell_lo: sellLo, sell_hi: sellHi, split25_px: split25, zoneLoc, zoneLocTxt };
}

function buildModalRulerHtml(s, z) {
  const price = Number(s.price || 0);
  if (!(price > 0) || !(z.stop_line > 0) || !(z.sell_hi > 0)) return "";
  const vals = [price, z.stop_line, z.buy_lo, z.buy_hi, z.sell_lo, z.sell_hi];
  const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
  const span = Math.max(rawMax - rawMin, price * 0.05);
  const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
  const toPct = (v) => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));
  const xStop = toPct(z.stop_line), xBuyLo = toPct(z.buy_lo), xBuyHi = toPct(z.buy_hi), xSellLo = toPct(z.sell_lo), xSellHi = toPct(z.sell_hi), xCur = toPct(price);
  return `
    <div class="ruler-card">
      <div class="ruler-hd">
        <span>📏 V15.6 四色买卖区间地图（黄点=现价 · 亮框=当前落点）</span>
        <span class="ruler-stage">${esc(z.zoneLocTxt)}</span>
      </div>
      <div class="ruler-wrap">
        <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
        <div class="ruler-track">
          <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.65);border-radius:999px 0 0 999px;"></div>
          <div class="ruler-seg" style="left:${xBuyLo}%;width:${Math.max(2, xBuyHi - xBuyLo)}%;background:rgba(34,197,94,0.78);"></div>
          <div class="ruler-seg" style="left:${xBuyHi}%;width:${Math.max(0, xSellLo - xBuyHi)}%;background:rgba(59,130,246,0.45);"></div>
          <div class="ruler-seg" style="left:${xSellLo}%;width:${Math.max(2, xSellHi - xSellLo)}%;background:rgba(249,115,22,0.78);"></div>
          <div class="ruler-seg" style="left:${xSellHi}%;width:${Math.max(0, 100 - xSellHi)}%;background:rgba(56,189,248,0.45);border-radius:0 999px 999px 0;"></div>
          <div class="ruler-tick" style="left:${xStop}%;background:#f87171;"></div>
          <div class="ruler-tick" style="left:${xBuyHi}%;background:#4ade80;"></div>
          <div class="ruler-tick" style="left:${xSellLo}%;background:#fb923c;"></div>
          <div class="ruler-dot" style="left:${xCur}%;"></div>
        </div>
      </div>
      <div class="ruler-labels">
        <div class="rl-item ${z.zoneLoc === 'in-stop' ? 'active-zone' : ''}">
          <div class="k">🔴 紧止损(-3.5%)</div><div class="v b-bad">&lt; ${z.stop_line.toFixed(2)}</div><div class="d">破线无条件认错</div>
        </div>
        <div class="rl-item ${z.zoneLoc === 'in-buy' ? 'active-zone' : ''}">
          <div class="k">🟢 绿盘低吸(-1.5%)</div><div class="v b-good">${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}</div><div class="d">锚点 ${z.dip_px.toFixed(2)}</div>
        </div>
        <div class="rl-item ${z.zoneLoc === 'in-hold' ? 'active-zone' : ''}">
          <div class="k">🔵 蓝区持股 / 卖半</div><div class="v b-hi">${z.buy_hi.toFixed(2)}~${z.sell_lo.toFixed(2)}</div><div class="d">卖半(+2.5%) ${z.split25_px.toFixed(2)}</div>
        </div>
        <div class="rl-item ${z.zoneLoc === 'in-sell' ? 'active-zone' : ''}">
          <div class="k">🟠 橙区锁利(卖法8)</div><div class="v b-warn">${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}</div><div class="d">冲+6%守+5%/T+2清</div>
        </div>
      </div>
    </div>
  `;
}

function buildModalDiagCardHtml(rec, s, z) {
  const rankSc = Number(rec.score || s.rank_score || 0);
  const scoreCls = rankSc >= 80 ? "hi" : (rankSc >= 62 ? "mid" : "low");
  const scoreGrade = rankSc >= 90 ? "≥90尖子" : (rankSc >= 75 ? "中上偏强" : "持仓追踪");
  const mpW = parseToWan(rec.lw_mingpan ?? s.lw_mingpan), apW = parseToWan(rec.lw_anpan ?? s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0, ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0, tot = mp + ap;
  const lwTrap = hasLw && mp > 0 && ap < 0;
  const lwBothIn = hasLw && mp > 0 && ap > 0;
  const lwHiddenIn = hasLw && ap > 0 && mp <= 0 && (tot >= 0 || ap >= Math.abs(mp) * 0.55);
  let lwStripCls = "miss", lwBadgeCls = "", lwStat = "未验资", lwLine = `<span>💰 <b>老王明暗盘：</b>尚未抓取</span>`;
  if (hasLw) {
    lwLine = `<span>💰 <b>明盘</b> ${fmtWanOrYi(rec.lw_mingpan ?? s.lw_mingpan)} ｜ <b>暗盘</b> ${fmtWanOrYi(rec.lw_anpan ?? s.lw_anpan)} ｜ <b>合计</b> ${fmtWanOrYi(tot)}</span>`;
    if (lwBothIn) { lwStripCls = "good"; lwBadgeCls = "good"; lwStat = "明暗双流入"; }
    else if (lwHiddenIn) { lwStripCls = "good"; lwBadgeCls = "good"; lwStat = "明砸暗吸"; }
    else if (lwTrap) { lwStripCls = "bad"; lwBadgeCls = "bad"; lwStat = "明拉暗砸诱多"; }
    else { lwStripCls = "bad"; lwBadgeCls = "bad"; lwStat = "资金偏弱/流出"; }
  }
  const goodItems = [], badItems = [];
  if (rec.is_hold && Number(rec.hold_cost || 0) > 0) {
    goodItems.push(`当前持仓成本 <b>${Number(rec.hold_cost).toFixed(2)}</b>，现价 <b>${Number(rec.price_now || 0).toFixed(2)}</b>（实时盈亏 ${fmtPct(rec.cum_ret_now)}）`);
  }
  if (rankSc >= 90) goodItems.push(`综合评分高达 <b>${rankSc} 分</b>，命中 <b>${esc(rec.hit_summary || s.hit_summary || "-")}</b>`);
  if (lwBothIn) goodItems.push(`主力真金进场：明盘 ${fmtWanPlain(mp)}、暗盘 ${fmtWanPlain(ap)}，合计 ${fmtWanPlain(tot)}`);
  else if (lwHiddenIn) goodItems.push(`主力暗盘承接：明盘 ${fmtWanPlain(mp)} 洗盘、暗盘 ${fmtWanPlain(ap)} 吸筹`);
  if (s.scr != null && Number(s.scr) <= 15) goodItems.push(`筹码锁仓集中（筹峰 ${s.scr}），下方底峰 ${s.bot_support ?? "-"}%`);
  if (rec.max_up_3d != null) goodItems.push(`入池后 3 日最高涨幅 ${fmtPct(rec.max_up_3d)}，最大回撤 ${fmtPct(rec.max_dn_3d)}`);

  if (lwTrap) badItems.push(`<span class="sev-tag crit">严重</span>老王明盘 ${fmtWanPlain(mp)} 拉升、暗盘 ${fmtWanPlain(ap)} 偷偷出货`);
  else if (!hasLw) badItems.push(`<span class="sev-tag low">待核实</span>尚未抓取老王明暗盘`);
  else if (!lwBothIn && !lwHiddenIn && tot < 0) badItems.push(`<span class="sev-tag high">偏严重</span>老王明暗合计净流出 ${fmtWanPlain(tot)}`);
  if (s.has_fatal_risk || (Array.isArray(s.bad_red_tags) && s.bad_red_tags.length)) {
    badItems.push(`<span class="sev-tag crit">严重</span>触发盘面逃顶/排雷红线${s.bad_red_tags && s.bad_red_tags.length ? "【" + esc(s.bad_red_tags.join("/")) + "】" : ""}`);
  }
  if (s.is_loss) badItems.push(`<span class="sev-tag med">中等减分</span>业绩亏损(PE=${s.pe_ttm})，短线需防突发利空`);
  if (Number(s.price || 0) < z.stop_line) badItems.push(`<span class="sev-tag crit">严重</span>现价已跌破紧止损线 ${z.stop_line.toFixed(2)}`);

  let cardCls = "warn", title = "", prob = "", probCls = "", talk = "", act = "";
  const isHold = Boolean(rec.is_hold || rec.track_kind === "HOLD");
  if (isHold) {
    const pnl = Number(rec.cum_ret_now || 0);
    if (pnl <= -3.5 || s.has_fatal_risk) {
      cardCls = "stop"; title = "💼 持仓诊断：已触止损/排雷红线，优先离场"; prob = "📉 防守止损"; probCls = "dn";
      talk = `持仓成本 <b>${Number(rec.hold_cost || 0).toFixed(2)}</b>，现价 <b>${Number(rec.price_now || 0).toFixed(2)}</b>（盈亏 ${fmtPct(rec.cum_ret_now)}）。已触防守红线，严禁扛单。`;
      act = `反抽无力立刻止损离场；下方红线 ${(Number(rec.hold_cost || 0) * 0.965).toFixed(2)}。`;
    } else if (pnl >= 6.0) {
      cardCls = "buy"; title = "💼 持仓诊断：浮盈丰厚，进入卖法8移动锁利期"; prob = "📈 格局锁利"; probCls = "up";
      talk = `当前浮盈 ${fmtPct(rec.cum_ret_now)}，已激活 +5% 移动锁利线（${(Number(rec.hold_cost || 0) * 1.05).toFixed(2)}），不破继续拿、回落触线果断落袋。`;
      act = `移动锁利线 ${(Number(rec.hold_cost || 0) * 1.05).toFixed(2)}，未破继续持有，T+2尾盘闭环。`;
    } else {
      cardCls = "buy"; title = "💼 持仓诊断：结构可控，按卖法8纪律持有"; prob = "🔵 持仓观察";
      talk = `当前盈亏 ${fmtPct(rec.cum_ret_now)}，紧盯 -3.5% 止损线（${(Number(rec.hold_cost || 0) * 0.965).toFixed(2)}）与 +2.5% 方案A卖半线（${(Number(rec.hold_cost || 0) * 1.025).toFixed(2)}）。`;
      act = `守止损 ${(Number(rec.hold_cost || 0) * 0.965).toFixed(2)} ｜ 冲 ${(Number(rec.hold_cost || 0) * 1.025).toFixed(2)} 可先卖半 ｜ 冲+3.5%抬保本。`;
    }
  } else {
    const isGood = !lwTrap && !s.has_fatal_risk && Number(s.price || 0) >= z.stop_line;
    cardCls = isGood ? "buy" : "stop";
    title = isGood ? `🏆 ≥90分追踪（${rankSc}分）：形态与资金过硬，盯紧绿盘买点` : `🔴 追踪预警（${rankSc}分）：走势转弱或触发风控`;
    prob = isGood ? "📈 追踪观察·高分尖子" : "📉 警惕走坏";
    probCls = isGood ? "up" : "dn";
    talk = `入池日 <b>${esc(rec.date)}</b>，综合 <b>${rankSc} 分</b>（${esc(rec.hit_summary || "-")}），当前 ${esc(z.zoneLocTxt)}。${rec.v156_dip_filled === true ? `次日已触发 -1.5% 低吸(${rec.v156_dip_entry})，方案A卖6 ${fmtPct(rec.v156_ret_x6)} / 方案B卖8 ${fmtPct(rec.v156_ret_x8)}。` : `追踪状态：${esc(rec.v156_dip_tag || "待次日开盘")}。`}`;
    act = `绿盘低吸锚点 <b class="b-good">${z.dip_px.toFixed(2)}</b> ｜ 紧止损 <b class="b-bad">${z.stop_line.toFixed(2)}</b> ｜ 方案A卖半 <b>${z.split25_px.toFixed(2)}</b> ｜ 方案B锁利 <b class="b-warn">${z.sell_hi.toFixed(2)}</b>。`;
  }

  return `
    <div class="plain-diag ${cardCls}">
      <div class="pd-head-row">
        <div class="pd-score-box ${scoreCls}">
          <span class="pd-score-num">${rankSc}<span style="font-size:11px;">分</span></span>
          <span class="pd-score-lbl">${scoreGrade}</span>
        </div>
        <div class="pd-head-right">
          <div class="pd-top">
            <div class="pd-title">${title}</div>
            <div class="pd-prob ${probCls}">${prob}</div>
          </div>
          <div style="font-size:11.2px;color:#94a3b8;">${esc(rec.hit_summary || s.hit_summary || "-")} ｜ 技分 ${rec.tech_score || s.focus_score || 0} ｜ 行业 ${esc(rec.industry || s.real_industry || "主板")}</div>
        </div>
      </div>
      <div class="pd-lw-strip ${lwStripCls}">
        <div>${lwLine}</div>
        <span class="pd-lw-badge ${lwBadgeCls}">${lwStat}</span>
      </div>
      <div class="pd-talk">${talk}</div>
      <div class="pd-hm-grid">
        <div class="pd-hm-box ok"><div class="hm-hd">✅ 好的地方 / 追踪亮点</div>${goodItems.length ? goodItems.map(x => `• ${x}`).join("<br>") : "• 常规追踪记录"}</div>
        <div class="pd-hm-box miss"><div class="hm-hd">⚠️ 减分项 / 风险提示</div>${badItems.length ? badItems.map(x => `• ${x}`).join("<br>") : "• 暂无明显短板"}</div>
      </div>
      <div class="pd-item"><b class="k">👉 操作建议</b>${act}</div>
    </div>
  `;
}

function bindSmartTap(el, onTap) {
  if (!el) return;
  let sx = 0, sy = 0, st = 0, active = false;
  el.addEventListener("pointerdown", (e) => {
    if (e.isPrimary === false) return;
    sx = e.clientX; sy = e.clientY; st = Date.now(); active = true;
  }, { passive: true });
  el.addEventListener("pointerup", (e) => {
    if (!active || e.isPrimary === false) return;
    active = false;
    if (Math.hypot(e.clientX - sx, e.clientY - sy) < 10 && (Date.now() - st) < 480) onTap(e);
  });
  el.addEventListener("pointercancel", () => { active = false; });
}

function buildSingleChartOption(chartKey, s, d, isZoomed) {
  const fs = isZoomed ? 11 : 9.5, mfs = isZoomed ? 12 : 10;
  const grid = isZoomed ? { left: 48, right: 14, top: 18, bottom: 26 } : { left: 38, right: 8, top: 12, bottom: 18 };
  const fmtPx = (v) => (v === null || v === undefined || v === "-" || isNaN(Number(v))) ? "-" : Number(v).toFixed(2);
  if (chartKey === "c1") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: {
        trigger: "axis", confine: true, axisPointer: { type: "cross" },
        formatter: (params) => {
          if (!Array.isArray(params) || !params.length) return "";
          const rows = [`<div style="font-weight:700;margin-bottom:4px;">日期：${esc(params[0].axisValue || "")}</div>`];
          params.forEach(p => {
            if (p.seriesType === "candlestick") {
              const raw = Array.isArray(p.data) ? p.data : (Array.isArray(p.value) ? p.value : null);
              if (raw && raw.length >= 4) {
                const ohlc = raw.length >= 5 ? raw.slice(1, 5) : raw;
                rows.push(`<div>${p.marker}<b>当日行情</b></div><div style="padding-left:10px;">开：<b>${fmtPx(ohlc[0])}</b> ｜ 收：<b>${fmtPx(ohlc[1])}</b><br>低：<b>${fmtPx(ohlc[2])}</b> ｜ 高：<b>${fmtPx(ohlc[3])}</b></div>`);
              }
            } else {
              const val = Array.isArray(p.value) ? p.value[1] : p.value;
              rows.push(`<div>${p.marker}${esc(p.seriesName)}：<b>${fmtPx(val)}</b></div>`);
            }
          });
          return rows.join("");
        }
      },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: [
        { name: "当日行情", type: "candlestick", data: d.ohlc, itemStyle: { color: "#ff3b30", color0: "#00c853", borderColor: "#ff3b30", borderColor0: "#00c853" },
          markPoint: { symbol: "circle", symbolSize: 1, data: (d.c1_marks || []).map(m => ({ coord: [m[0], m[1]], value: m[2], label: { show: true, formatter: m[2], color: m[3], fontSize: mfs, fontWeight: "bold", position: m[4] === "low" ? "bottom" : "top" } })) } },
        { name: "5日线", type: "line", data: d.ma5, showSymbol: false, lineStyle: { width: 1.2, color: "#ffffff" } },
        { name: "生命线", type: "line", data: d.life, showSymbol: false, lineStyle: { width: 2.2, color: "#ffd60a" } },
        { name: "破防线", type: "line", data: d.brk_line, showSymbol: false, lineStyle: { width: 1.2, type: "dashed", color: "#00d966" } },
        { name: "60日线", type: "line", data: d.ma60, showSymbol: false, lineStyle: { width: 1.2, type: "dotted", color: "#94a3b8" } },
        { name: "上轨", type: "line", data: d.up_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#ff9933" } },
        { name: "下轨", type: "line", data: d.dn_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#0077aa" } },
      ]
    };
  }
  if (chartKey === "c4") {
    const c4Series = [
      { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => p.data.lbl || "", color: "#ffd60a", fontSize: mfs, fontWeight: "bold" } },
      { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => p.data.lbl || "", color: "#00d966", fontSize: mfs, fontWeight: "bold" } },
      { name: "缩量压紧", type: "scatter", symbolSize: isZoomed ? 6 : 4.5, data: (d.squeeze || []).map((v, idx) => v ? [idx, 0] : null).filter(Boolean), itemStyle: { color: "#ffd60a" } }
    ];
    if (Array.isArray(d.c4_er) && d.c4_er.length) c4Series.push({ name: "趋势效率", type: "line", data: d.c4_er, showSymbol: false, smooth: true, lineStyle: { width: 1.8, color: "#a855f7" }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#334155", type: "dashed" }, data: [{ yAxis: 0 }] } });
    return { backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis", confine: true }, xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } }, yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } }, series: c4Series };
  }
  if (chartKey === "c2") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis", confine: true },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: [
        { name: "资金流", type: "bar", data: d.c2_bars, markPoint: { symbol: "circle", symbolSize: 1, data: (d.c2_marks || []).map(m => ({ coord: [m[0], m[1]], label: { show: true, formatter: m[2], color: m[3], fontSize: mfs, fontWeight: "bold" } })) } },
        { name: "资金均", type: "line", data: d.c2_ma, showSymbol: false, lineStyle: { width: 1.2, type: "dashed", color: "#9ca3af" } }
      ]
    };
  }
  const lNames = ["6拐点","5动能","4承接","3量能","2多空","1大势"], lCells = [];
  for (let r = 0; r < 6; r++) for (let x = 0; x < d.dates.length; x++) lCells.push({ value: [x, r, 1], itemStyle: { color: d.l_rows[5 - r][x], borderColor: "#0b0e14", borderWidth: 1 } });
  return { backgroundColor: "#0b0e14", animation: false, grid: isZoomed ? { left: 54, right: 14, top: 10, bottom: 26 } : { left: 42, right: 8, top: 4, bottom: 18 }, xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } }, yAxis: { type: "category", data: lNames, axisLabel: { color: "#cbd5e1", fontSize: fs } }, series: [{ type: "heatmap", data: lCells }] };
}

function disposeCharts() { ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch (_) {} }); ACTIVE_CHARTS = []; }
function disposeZoomChart() { if (ZOOM_CHART_INST) { try { ZOOM_CHART_INST.dispose(); } catch (_) {} ZOOM_CHART_INST = null; } }
function closeChartModal() {
  disposeZoomChart();
  const zm = document.getElementById("chartZoomModal"); if (zm) zm.classList.remove("show");
  OPEN_REC_ID = null; ZOOM_OPEN_KEY = ""; disposeCharts();
  document.getElementById("chartModal").classList.remove("show");
}
function closeChartZoom() {
  if (Date.now() - ZOOM_TOGGLE_TS < 260) return;
  ZOOM_TOGGLE_TS = Date.now(); ZOOM_OPEN_KEY = ""; disposeZoomChart();
  document.getElementById("chartZoomModal").classList.remove("show");
}
function openChartZoom(chartKey) {
  if (Date.now() - ZOOM_TOGGLE_TS < 260 || !OPEN_REC_ID) return;
  const rec = getRecById(OPEN_REC_ID);
  if (!rec) return;
  const s = rec.detail || rec, d = CHARTS_CACHE[String(rec.code).trim()];
  if (!d || typeof echarts === "undefined") return;
  ZOOM_TOGGLE_TS = Date.now(); ZOOM_OPEN_KEY = chartKey;
  const titles = { c1: `图1·主图 — ${rec.name}(${rec.code})`, c4: `图2·结构雷达 — ${rec.name}(${rec.code})`, c2: `图3·估算资金 — ${rec.name}(${rec.code})`, c3: `图4·六灯体检 — ${rec.name}(${rec.code})` };
  const subs = { c1: s.c1_cmd || "-", c4: s.c4_top || "-", c2: s.c2_top || "-", c3: s.c3_top || "-" };
  const bots = { c1: "左右拖动查看每日开/收/高/低，轻点退出放大", c4: s.c4_bot || "轻点退出放大", c2: s.c2_bot || "轻点退出放大", c3: s.c3_bot || "轻点退出放大" };
  document.getElementById("czTitle").textContent = titles[chartKey] || "放大图";
  document.getElementById("czSub").textContent = subs[chartKey] || "";
  document.getElementById("czBot").textContent = bots[chartKey] || "";
  document.getElementById("chartZoomModal").classList.add("show");
  setTimeout(() => {
    disposeZoomChart();
    const dom = document.getElementById("chZoom");
    if (!dom) return;
    ZOOM_CHART_INST = echarts.init(dom);
    ZOOM_CHART_INST.setOption(buildSingleChartOption(chartKey, s, d, true));
  }, 40);
}

function renderModalFourCharts(rec, s, chartData) {
  disposeCharts();
  const box = document.getElementById("csChartsWrap");
  if (!box) return;
  if (!chartData) {
    box.innerHTML = `<div class="pane-box" style="padding:20px;text-align:center;color:#94a3b8;">暂未拉到该股历史四联图快照（下次收盘追踪会自动补齐）。</div>`;
    return;
  }
  if (typeof echarts === "undefined") {
    box.innerHTML = `<div class="pane-box" style="padding:20px;text-align:center;color:#f87171;">图表库加载中，请稍后重试</div>`;
    return;
  }
  box.innerHTML = `
    <div class="charts-grid-2x2">
      <div class="pane-box" id="paneBoxC1"><div class="pane-hd-row"><div class="pane-txt" style="color:#ffd60a"><b>图1·主图：</b>${esc(s.c1_cmd || "-")}</div><span class="pane-zoom-tag">🔍放大</span></div><div id="ch1" class="c-main"></div></div>
      <div class="pane-box" id="paneBoxC4"><div class="pane-hd-row"><div class="pane-txt" style="color:#ffd60a"><b>图2·结构雷达：</b>${esc(s.c4_top || "-")}</div><span class="pane-zoom-tag">🔍放大</span></div><div id="ch4" class="c-rad"></div><div class="pane-bot" style="color:#64d2ff">${esc(s.c4_bot || "-")}</div></div>
      <div class="pane-box" id="paneBoxC2"><div class="pane-hd-row"><div class="pane-txt" style="color:#ff8a80"><b>图3·估算资金：</b>${esc(s.c2_top || "-")}</div><span class="pane-zoom-tag">🔍放大</span></div><div id="ch2" class="c-sub"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c2_bot || "-")}</div></div>
      <div class="pane-box" id="paneBoxC3"><div class="pane-hd-row"><div class="pane-txt" style="color:#ff8a80"><b>图4·六灯体检：</b>${esc(s.c3_top || "-")}</div><span class="pane-zoom-tag">🔍放大</span></div><div id="ch3" class="c-lights"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c3_bot || "-")}</div></div>
    </div>
  `;
  const c1 = echarts.init(document.getElementById("ch1")); c1.setOption(buildSingleChartOption("c1", s, chartData, false));
  const c4 = echarts.init(document.getElementById("ch4")); c4.setOption(buildSingleChartOption("c4", s, chartData, false));
  const c2 = echarts.init(document.getElementById("ch2")); c2.setOption(buildSingleChartOption("c2", s, chartData, false));
  const c3 = echarts.init(document.getElementById("ch3")); c3.setOption(buildSingleChartOption("c3", s, chartData, false));
  ACTIVE_CHARTS = [c1, c4, c2, c3];
  echarts.connect(ACTIVE_CHARTS);
  bindSmartTap(document.getElementById("paneBoxC1"), () => openChartZoom("c1"));
  bindSmartTap(document.getElementById("paneBoxC4"), () => openChartZoom("c4"));
  bindSmartTap(document.getElementById("paneBoxC2"), () => openChartZoom("c2"));
  bindSmartTap(document.getElementById("paneBoxC3"), () => openChartZoom("c3"));
}

async function openRecDetail(recId, isLiveUpdate=false) {
  const rec = getRecById(recId);
  if (!rec) return;
  OPEN_REC_ID = recId;
  const s = Object.assign({}, rec.detail || {}, {
    code: rec.code, name: rec.name, price: rec.price_now, change_pct: rec.chg_now,
    lw_mingpan: rec.lw_mingpan, lw_anpan: rec.lw_anpan, real_industry: rec.industry || (rec.detail && rec.detail.real_industry)
  });
  const z = buildModalZones(s);
  const cStr = String(rec.code).trim();
  const pct = Number(rec.chg_now || 0), pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const kindBadge = rec.is_hold ? " 💼已持仓" : " 🏆≥90分精选";
  const emNoticeUrl = `https://data.eastmoney.com/notices/stock/${cStr}.html`;
  const cninfoUrl = `https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord=${cStr}`;
  const gubaUrl = `https://guba.eastmoney.com/list,${cStr}.html`;
  const modalEl = document.getElementById("chartModal");
  const prevScroll = isLiveUpdate && modalEl ? modalEl.scrollTop : 0;

  document.getElementById("chartSheet").innerHTML = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(cStr)} ${esc(rec.name)}${kindBadge} <span style="color:${pctColor};margin-left:6px;">${Number(rec.price_now || 0).toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">入池日 ${esc(rec.date)} ｜ ${esc(rec.industry || "主板")} ｜ ${s.mv || "-"}亿 ｜ 图日 ${esc(s.tech_date || rec.date)}</div>
      </div>
      <button class="cs-close" onclick="closeChartModal()">关闭 ✕</button>
    </div>
    <div class="cs-fresh-row">
      <button class="cs-fr-btn" onclick="refreshAllQuotes('${esc(cStr)}')">🟢 秒刷此股现价</button>
      <a class="cs-fr-btn" href="./index.html">🏠 返回盯盘首页</a>
    </div>
    ${buildModalDiagCardHtml(rec, s, z)}
    ${buildModalRulerHtml(s, z)}
    <div class="chart-sec-hd"><span>📊 一主三副四联图（点任意小图放大 · 再点一下关闭）</span><span style="font-size:10.5px;color:#64748b;">大屏2×2 · 小屏竖排</span></div>
    <div id="csChartsWrap"><div class="pane-box" style="padding:22px;text-align:center;color:#94a3b8;">⏳ 正在加载四联图数据包...</div></div>
    <details class="fold-box">
      <summary><span>📂 展开详细筹码资金 / 官方公告直达</span><span style="font-size:11px;color:#64748b;">点击展开/收起 ▾</span></summary>
      <div class="fold-body">
        <div class="intel-grid">
          <div class="ig-card"><div class="ig-t"><span>🛡️ 筹码与基本面</span><span>${esc(s.safety_grade || "-")}</span></div><div class="ig-main">PE ${s.pe_ttm ?? "-"} / PB ${s.pb ?? "-"} ｜ 筹峰 ${s.scr ?? "-"}</div><div class="ig-sub">底峰 ${s.bot_support ?? "-"}% · 20日箱幅 ${s.box_amp20 ?? "-"}% · 60日涨 ${s.gain60 ?? "-"}%</div></div>
          <div class="ig-card"><div class="ig-t"><span>⚡ 追踪成绩</span><span>${esc(rec.status)}</span></div><div class="ig-main">3日最高 ${fmtPct(rec.max_up_3d)} / 最大坑 ${fmtPct(rec.max_dn_3d)}</div><div class="ig-sub">卖6 ${fmtPct(rec.v156_ret_x6)} ｜ 卖8 ${fmtPct(rec.v156_ret_x8)} ｜ 至今 ${fmtPct(rec.cum_ret_now, "待次日")}</div></div>
        </div>
        <div class="intel-bar">
          <a class="intel-btn" href="${emNoticeUrl}" target="_blank" rel="noopener">📄 东财最新公告</a>
          <a class="intel-btn" href="${cninfoUrl}" target="_blank" rel="noopener">🏛️ 巨潮官方公告</a>
          <a class="intel-btn" href="${gubaUrl}" target="_blank" rel="noopener">💬 股吧/F10排雷</a>
        </div>
      </div>
    </details>
  `;
  modalEl.classList.add("show");
  if (isLiveUpdate) modalEl.scrollTop = prevScroll;

  if (!CHARTS_READY) await ensureForwardChartsLoaded(false);
  if (OPEN_REC_ID !== recId) return;
  setTimeout(() => {
    if (OPEN_REC_ID !== recId) return;
    renderModalFourCharts(rec, s, CHARTS_CACHE[cStr]);
  }, 45);
}

window.addEventListener("resize", () => {
  ACTIVE_CHARTS.forEach(c => { try { c.resize(); } catch (_) {} });
  if (ZOOM_CHART_INST) { try { ZOOM_CHART_INST.resize(); } catch (_) {} }
});

(() => {
  bindSmartTap(document.getElementById("czCanvasWrap"), () => closeChartZoom());
  renderHeaderAndKpis();
  renderFilterTabs();
  renderMainTable();
  setTimeout(() => { ensureForwardChartsLoaded(false); refreshAllQuotes(); }, 260);
})();
</script>
</body>
</html>
"""


def render_forward_html(records, trade_date, updated_at):
    summary = calc_stats_summary(records, trade_date)
    payload = {
        "meta": {
            "updated_at": updated_at,
            "trade_date": trade_date,
            "total_records": len(records),
            "min_pick_score": MIN_PICK_SCORE,
        },
        "summary": summary,
        "records": records,
    }
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    save_json(FORWARD_SUMMARY_OUT, {
        "updated_at": updated_at,
        "trade_date": trade_date,
        "min_pick_score": MIN_PICK_SCORE,
        **summary,
    })
    data_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = FORWARD_HTML_TEMPLATE.replace("__INITIAL_FWD_JSON__", data_str)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(
        f"✅ V15.6 实战前向追踪池已生成：{HTML_OUT}（共 {len(records)} 笔：持仓 {summary['hold_cnt']} / ≥90分 {summary['top90_cnt']}）",
        flush=True,
    )


def run_forward_tracker():
    now_bj = v98.get_bj_now()
    now_str = now_bj.strftime("%Y-%m-%d %H:%M")
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote)
    if not idx_info:
        print("获取上证指数失败，退出追踪。", flush=True)
        return
    trade_date = idx_info["date"]
    env_label = "冰点" if idx_info.get("freeze") else ("分化" if idx_info.get("diverge") else "暖盘")

    pool_list = load_json(POOL_FILE, [])
    pool_by_code = {str(x.get("code") or "").strip(): x for x in pool_list if isinstance(x, dict) and x.get("code")}

    dash_data = load_json(DATA_IN, {})
    dash_rows = dash_data.get("rows") if isinstance(dash_data, dict) else []
    data_by_code = {str(r.get("code") or "").strip(): r for r in (dash_rows or []) if isinstance(r, dict) and r.get("code")}
    if isinstance(dash_data, dict) and dash_data.get("env"):
        env_label = str(dash_data.get("env"))

    # 读取已有前向追踪池并净化：仅保留「已持仓」或「总分 >= 90」的记录
    raw_prev = load_json(FORWARD_POOL_FILE, [])
    records = []
    seen_ids = set()
    active_hold_codes = {
        c for c, p in pool_by_code.items() if v98.to_float(p.get("hold_cost"), 0.0) > 0
    } | {
        c for c, d in data_by_code.items() if v98.to_float(d.get("hold_cost"), 0.0) > 0
    }

    for r in (raw_prev if isinstance(raw_prev, list) else []):
        if not isinstance(r, dict) or not r.get("code"):
            continue
        c = str(r.get("code")).strip()
        sc = int(v98.to_float(r.get("score"), 0))
        is_h = bool(r.get("is_hold") or r.get("track_kind") == "HOLD" or v98.to_float(r.get("hold_cost"), 0.0) > 0)
        # 如果已清仓且当年入池分 < 90，不再保留杂票；如果 >= 90 则继续留作历史90分验真！
        if is_h and (c not in active_hold_codes):
            if sc >= MIN_PICK_SCORE:
                r["is_hold"] = False
                r["track_kind"] = "TOP90"
            else:
                continue
        if (not is_h) and sc < MIN_PICK_SCORE:
            continue
        rid = str(r.get("id") or f"{'HOLD' if is_h else 'TOP90'}_{r.get('date', trade_date)}_{c}")
        r["id"] = rid
        if rid not in seen_ids:
            seen_ids.add(rid)
            records.append(r)

    # 收集今日应入池目标：1) 全部已持仓股；2) docs/data.json 中总分 >= 90 的股票
    target_codes = set(active_hold_codes)
    top90_today = set()
    for c, dr in data_by_code.items():
        rk = int(v98.to_float(dr.get("rank_score"), v98.to_float(dr.get("focus_score"), 0)))
        if rk >= MIN_PICK_SCORE:
            top90_today.add(c)
            target_codes.add(c)

    all_quote_codes = sorted(target_codes | {str(r.get("code")).strip() for r in records if r.get("code")})
    quotes = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in all_quote_codes]) if all_quote_codes else {}

    # 更新/新增今日已持仓记录（同只持仓保持 1 条最新跟踪，不重复刷屏）
    for c in sorted(active_hold_codes):
        dr = data_by_code.get(c)
        pi = pool_by_code.get(c)
        rt = quotes.get(v98.code_to_symbol(c))
        new_rec = build_record_from_source(c, "HOLD", trade_date, dr, pi, rt, env_label)
        existing = next((r for r in records if str(r.get("code")).strip() == c and (r.get("is_hold") or r.get("track_kind") == "HOLD")), None)
        if existing:
            existing.update({
                "hold_cost": new_rec["hold_cost"],
                "entry": new_rec["entry"],
                "score": new_rec["score"] or existing.get("score", 0),
                "tech_score": new_rec["tech_score"] or existing.get("tech_score", 0),
                "hit_summary": new_rec["hit_summary"],
                "lw_mingpan": new_rec["lw_mingpan"] if new_rec["lw_mingpan"] is not None else existing.get("lw_mingpan"),
                "lw_anpan": new_rec["lw_anpan"] if new_rec["lw_anpan"] is not None else existing.get("lw_anpan"),
                "lw_total_wan": new_rec["lw_total_wan"] if new_rec["lw_total_wan"] is not None else existing.get("lw_total_wan"),
                "lw_tag": new_rec["lw_tag"] if new_rec["lw_mingpan"] is not None or new_rec["lw_anpan"] is not None else existing.get("lw_tag"),
                "price_now": new_rec["price_now"],
                "chg_now": new_rec["chg_now"],
                "detail": new_rec["detail"],
            })
        else:
            records.insert(0, new_rec)
            seen_ids.add(new_rec["id"])

    # 更新/新增今日 ≥90 分精选记录（按 交易日+代码 去重）
    for c in sorted(top90_today):
        dr = data_by_code.get(c)
        pi = pool_by_code.get(c)
        rt = quotes.get(v98.code_to_symbol(c))
        new_rec = build_record_from_source(c, "TOP90", trade_date, dr, pi, rt, env_label)
        existing_same_day = next((r for r in records if str(r.get("code")).strip() == c and str(r.get("date") or "") == trade_date and not (r.get("is_hold") or r.get("track_kind") == "HOLD")), None)
        if existing_same_day:
            existing_same_day.update({
                "score": max(int(existing_same_day.get("score") or 0), new_rec["score"]),
                "tech_score": new_rec["tech_score"],
                "hit_summary": new_rec["hit_summary"],
                "lw_mingpan": new_rec["lw_mingpan"],
                "lw_anpan": new_rec["lw_anpan"],
                "lw_total_wan": new_rec["lw_total_wan"],
                "lw_tag": new_rec["lw_tag"],
                "detail": new_rec["detail"],
            })
        else:
            records.insert(0, new_rec)
            seen_ids.add(new_rec["id"])

    # 同步刷新历史记录里的 detail（若今日 data.json 里正好有它，用最新数据补齐）
    for r in records:
        c = str(r.get("code") or "").strip()
        if not isinstance(r.get("detail"), dict) or not r["detail"].get("c1_cmd"):
            if c in data_by_code:
                r["detail"] = extract_detail_snapshot(data_by_code[c], pool_by_code.get(c), quotes.get(v98.code_to_symbol(c)))
            elif not isinstance(r.get("detail"), dict):
                r["detail"] = extract_detail_snapshot(None, pool_by_code.get(c), quotes.get(v98.code_to_symbol(c)))

    # 结算 3 日追踪 & 温和低吸战绩（不产生今日假亏 -0.20%）
    update_records_performance(records, quotes, trade_date)

    # 排序：持仓最前，其余按入池日倒序 + 总分倒序
    records.sort(key=lambda x: (1 if (x.get("is_hold") or x.get("track_kind") == "HOLD") else 0, str(x.get("date") or ""), int(x.get("score") or 0)), reverse=True)

    # 维护追踪池永久四联图快照 docs/forward_charts.json（保证点开任意历史追踪票都能看完整四联图！）
    fwd_charts = load_json(FORWARD_CHARTS_OUT, {})
    if not isinstance(fwd_charts, dict):
        fwd_charts = {}
    main_charts = load_json(CHARTS_IN, {})
    if isinstance(main_charts, dict):
        for r in records:
            c = str(r.get("code") or "").strip()
            if c in main_charts:
                fwd_charts[c] = main_charts[c]

    missing_chart_codes = sorted({
        str(r.get("code") or "").strip()
        for r in records
        if str(r.get("code") or "").strip() and str(r.get("code") or "").strip() not in fwd_charts
    })[:12]
    if missing_chart_codes:
        print(f"正在为 {len(missing_chart_codes)} 只历史追踪票补算四联图快照...", flush=True)
        from_open = v98.calc_from_open(now_bj)
        is_live = (trade_date == now_bj.strftime("%Y-%m-%d")) and (0 <= from_open < 240)
        def _build_miss_chart(c):
            q = quotes.get(v98.code_to_symbol(c))
            if not q:
                return c, None
            res = v98.analyze_stock_v98(q, idx_map, {}, is_live, from_open, True, (True, True, False, False), None, (True, True, False, False))
            return c, res
        with ThreadPoolExecutor(max_workers=6) as ex:
            for c, res in ex.map(_build_miss_chart, missing_chart_codes):
                if isinstance(res, dict) and isinstance(res.get("chart"), dict):
                    fwd_charts[c] = res["chart"]
                    for r in records:
                        if str(r.get("code") or "").strip() == c and isinstance(r.get("detail"), dict) and not r["detail"].get("c1_cmd"):
                            for fld in ("c1_cmd", "c2_top", "c2_bot", "c3_top", "c3_bot", "c4_top", "c4_bot", "scr", "bot_support", "lights", "zones"):
                                if fld in res:
                                    r["detail"][fld] = res[fld]

    # 只保留当前追踪池涉及的四图，避免文件无限膨胀
    active_chart_codes = {str(r.get("code") or "").strip() for r in records if r.get("code")}
    fwd_charts = {k: v for k, v in fwd_charts.items() if k in active_chart_codes}

    save_json(FORWARD_POOL_FILE, records)
    save_json(FORWARD_CHARTS_OUT, fwd_charts, compact=True)
    render_forward_html(records, trade_date, now_str)


if __name__ == "__main__":
    run_forward_tracker()