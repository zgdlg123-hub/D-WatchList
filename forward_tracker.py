import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98
import v13_engines as v13

POOL_FILE = "stock_pool.json"
HOLDINGS_FILE = "holdings.json"
LEDGER_FILE = "trade_ledger.json"
DATA_IN = "docs/data.json"
CHARTS_IN = "docs/charts.json"
FORWARD_POOL_FILE = "forward_pool.json"
FORWARD_CHARTS_OUT = "docs/forward_charts.json"
FORWARD_SUMMARY_OUT = "docs/forward_summary.json"
HTML_OUT = "docs/forward.html"
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or 0.20)
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or 0.25)
MIN_PICK_SCORE = 90
ALLOWED_TOP90_POOLS = {"LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK", "DRAGON"}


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


def is_lw_verified_for_top90(mp_val, ap_val):
    """硬性准入门槛：必须经过老王明暗盘验资且资金非诱多、非净流出（明暗双入或明砸暗吸）！未验资一律禁入最终90分池！"""
    mp = parse_lw_to_wan(mp_val)
    ap = parse_lw_to_wan(ap_val)
    if mp is None and ap is None:
        return False
    return classify_lw_tag(mp_val, ap_val) in ("明暗双入", "明砸暗吸")


def _settle_sell8_t2(entry, o1, h1, l1, c1, b2, fee_pct=0.20):
    """严格因果卖法8结算（修复补齐买后T+1首日-3.5%止损检测，同K线先判止损）"""
    o2, h2, l2, c2 = float(b2[1]), float(b2[2]), float(b2[3]), float(b2[4])
    stop_px = round(entry * 0.965, 2)
    be_px = round(entry * 1.002, 2)
    # 买后T+1先判硬止损（绝不遗漏首日插针止损）
    if l1 <= stop_px:
        return (min(o1, stop_px) / entry - 1.0) * 100.0 - fee_pct
    be_active = (h1 >= entry * 1.035 and c1 >= entry * 1.010)
    fl2 = be_px if be_active else stop_px
    if l2 <= fl2:
        return (min(o2, fl2) / entry - 1.0) * 100.0 - fee_pct
    if h2 >= entry * 1.060:
        tp50 = round(entry * 1.050, 2)
        return (max(o2, tp50 if c2 < tp50 else c2) / entry - 1.0) * 100.0 - fee_pct
    return (c2 / entry - 1.0) * 100.0 - fee_pct


def _settle_sell10_3d(entry, bars_after_buy, fee_pct=0.20):
    """V15.7 全场收益总冠军·卖10（-4.5%防针止损 · 冲+2.5%收+0.5%激活次日保本 · 冲+6%锁+5% · T+3尾盘清）"""
    if not bars_after_buy or entry <= 0:
        return None
    def _r(px):
        return (px / entry - 1.0) * 100.0 - fee_pct
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp25 = round(entry * 1.025, 2)
    tp50 = round(entry * 1.050, 2)
    tp60 = round(entry * 1.060, 2)
    b1 = bars_after_buy[0]
    o1, h1, l1, c1 = float(b1[1]), float(b1[2]), float(b1[3]), float(b1[4])
    if l1 <= sl45:
        return _r(min(o1, sl45))
    if len(bars_after_buy) < 2:
        return _r(c1)
    arm1 = (h1 >= tp25) and (c1 >= entry * 1.005)
    b2 = bars_after_buy[1]
    o2, h2, l2, c2 = float(b2[1]), float(b2[2]), float(b2[3]), float(b2[4])
    fl2 = be02 if arm1 else sl45
    if l2 <= fl2:
        return _r(min(o2, fl2))
    if h2 >= tp60:
        return _r(max(o2, tp50 if c2 < tp50 else c2))
    if len(bars_after_buy) < 3:
        return _r(c2)
    arm2 = arm1 or ((h2 >= tp25) and (c2 >= entry * 1.005))
    b3 = bars_after_buy[2]
    o3, h3, l3, c3 = float(b3[1]), float(b3[2]), float(b3[3]), float(b3[4])
    fl3 = be02 if arm2 else sl45
    if l3 <= fl3:
        return _r(min(o3, fl3))
    if h3 >= tp60:
        return _r(max(o3, tp50 if c3 < tp50 else c3))
    return _r(c3)


def _settle_sell7_3d(entry, bars_after_buy, fee_pct=0.20):
    """V15.7 高胜率总冠军·卖7（-3.5%止损 · 冲+3.0%先卖半 · 余半次日保本 · 冲+7%或T+3尾盘清）"""
    if not bars_after_buy or entry <= 0:
        return None
    def _r(px):
        return (px / entry - 1.0) * 100.0 - fee_pct
    sl35 = round(entry * 0.965, 2)
    be02 = round(entry * 1.002, 2)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    b1 = bars_after_buy[0]
    o1, h1, l1, c1 = float(b1[1]), float(b1[2]), float(b1[3]), float(b1[4])
    if l1 <= sl35:
        return _r(min(o1, sl35))
    sold_half = (h1 >= tp30)
    r_a = _r(max(o1, tp30)) if sold_half else 0.0
    if len(bars_after_buy) < 2:
        return (0.5 * r_a + 0.5 * _r(c1)) if sold_half else _r(c1)
    b2 = bars_after_buy[1]
    o2, h2, l2, c2 = float(b2[1]), float(b2[2]), float(b2[3]), float(b2[4])
    fl2 = be02 if sold_half else sl35
    if l2 <= fl2:
        r_b = _r(min(o2, fl2))
        return (0.5 * r_a + 0.5 * r_b) if sold_half else r_b
    if (not sold_half) and h2 >= tp30:
        sold_half = True
        r_a = _r(max(o2, tp30))
    if sold_half and h2 >= tp70:
        return 0.5 * r_a + 0.5 * _r(max(o2, tp70))
    if len(bars_after_buy) < 3:
        return (0.5 * r_a + 0.5 * _r(c2)) if sold_half else _r(c2)
    b3 = bars_after_buy[2]
    o3, h3, l3, c3 = float(b3[1]), float(b3[2]), float(b3[3]), float(b3[4])
    fl3 = be02 if sold_half else sl35
    if l3 <= fl3:
        r_b = _r(min(o3, fl3))
    elif h3 >= tp70:
        r_b = _r(max(o3, tp70))
    else:
        r_b = _r(c3)
    return (0.5 * r_a + 0.5 * r_b) if sold_half else r_b


def simulate_v156_dip_safe(sig_close, bars_after, fee_pct=0.20, slip_pct=SLIP_PCT):
    """
    V15.7 实盘温和绿盘低吸(-1.5%, 开盘-3.0%~+1.0%) 全维度双王打假结算器：
    - ret_x10_real / ret_x10: 👑 主力卖10（-4.5%防针/冲+2.5%早保本/T+3清 · 实盘含+0.25%滑点）
    - ret_x7_real / ret_x7:   🎯 高胜率卖7（+3.0%卖半/余半保本/+7%/T+3清 · 实盘含+0.25%滑点）
    - ret_x8_real / ret_x8 / ret_x6: 兼容保留老卖法8与卖6对照
    - fill_quality: 逆向选择质量（✅温和可吸 / ⚡秒过难排队 / ⚠️逆向飞刀）
    """
    if sig_close <= 0 or not bars_after:
        return None
    b1 = bars_after[0]
    o1, h1, l1, c1 = float(b1[1]), float(b1[2]), float(b1[3]), float(b1[4])
    open_pct = (o1 / sig_close - 1.0) * 100.0
    dip_px = round(sig_close * 0.985, 2)
    empty_res = {
        "filled": False, "entry": None, "entry_real": None,
        "ret_x6": None, "ret_x8": None, "ret_x8_real": None,
        "ret_x10": None, "ret_x10_real": None, "ret_x7": None, "ret_x7_real": None,
        "ret_anti_fly": None,
    }
    if open_pct > 1.0:
        return dict(empty_res, fill_quality="放弃", tag=f"高开+{open_pct:.1f}%放弃")
    if open_pct < -3.0:
        return dict(empty_res, fill_quality="放弃", tag=f"低开{open_pct:.1f}%放弃")
    if l1 > dip_px:
        return dict(empty_res, fill_quality="踏空", tag="未踩-1.5%踏空")

    entry = min(o1, dip_px)
    entry_real = min(h1, round(entry * (1.0 + max(float(slip_pct), 0.0) / 100.0), 2))
    stop_px = entry * 0.965

    if l1 <= entry * 0.965 and c1 <= entry * 0.975:
        fill_quality = "⚠️逆向飞刀"
    elif l1 > dip_px * 0.996 and c1 >= sig_close * 1.010:
        fill_quality = "⚡秒过难排队"
    else:
        fill_quality = "✅温和可吸"

    # 若仅走完买入当日（A股 T+1 买入当日不可卖出，仅展示收盘浮盈）
    if len(bars_after) < 2:
        cur_ret = round((c1 / entry - 1.0) * 100.0 - fee_pct, 2)
        cur_real = round((c1 / entry_real - 1.0) * 100.0 - fee_pct, 2)
        return {
            "filled": True, "entry": round(entry, 2), "entry_real": round(entry_real, 2),
            "ret_x6": cur_ret, "ret_x8": cur_ret, "ret_x8_real": cur_real,
            "ret_x10": cur_ret, "ret_x10_real": cur_real,
            "ret_x7": cur_ret, "ret_x7_real": cur_real,
            "ret_anti_fly": cur_real,
            "fill_quality": fill_quality,
            "tag": f"买日成交({entry:.2f})·{fill_quality}",
        }

    # 严格遵守 A 股 T+1：买入在 bars_after[0]，卖出窗口为 bars_after[1:4]（买后 T+1 / T+2 / T+3）
    sell_bars = bars_after[1:4]
    r10 = _settle_sell10_3d(entry, sell_bars, fee_pct=fee_pct)
    r10_real = _settle_sell10_3d(entry_real, sell_bars, fee_pct=fee_pct)
    r7 = _settle_sell7_3d(entry, sell_bars, fee_pct=fee_pct)
    r7_real = _settle_sell7_3d(entry_real, sell_bars, fee_pct=fee_pct)

    # 兼容保留卖法8 & 卖法6（按买后 T+1 / T+2）
    if len(sell_bars) >= 2:
        sb1, sb2 = sell_bars[0], sell_bars[1]
        so1, sh1, sl1, sc1 = float(sb1[1]), float(sb1[2]), float(sb1[3]), float(sb1[4])
        r8 = _settle_sell8_t2(entry, so1, sh1, sl1, sc1, sb2, fee_pct=fee_pct)
        r8_real = _settle_sell8_t2(entry_real, so1, sh1, sl1, sc1, sb2, fee_pct=fee_pct)
        so2, sh2, sl2, sc2 = float(sb2[1]), float(sb2[2]), float(sb2[3]), float(sb2[4])
        if sl1 <= stop_px:
            r6 = (min(so1, stop_px) / entry - 1.0) * 100.0 - fee_pct
        elif sh1 >= entry * 1.025:
            ra = (max(so1, entry * 1.025) / entry - 1.0) * 100.0 - fee_pct
            rb = ((min(so2, entry * 1.002) / entry - 1.0) * 100.0 - fee_pct) if sl2 <= entry * 1.002 else (((max(so2, entry * 1.060) / entry - 1.0) * 100.0 - fee_pct) if sh2 >= entry * 1.060 else ((sc2 / entry - 1.0) * 100.0 - fee_pct))
            r6 = 0.5 * (ra + rb)
        else:
            r6 = r8
    else:
        sc1 = float(sell_bars[0][4])
        r8 = (sc1 / entry - 1.0) * 100.0 - fee_pct
        r8_real = (sc1 / entry_real - 1.0) * 100.0 - fee_pct
        r6 = r8

    return {
        "filled": True,
        "entry": round(entry, 2),
        "entry_real": round(entry_real, 2),
        "ret_x6": round(r6, 2),
        "ret_x8": round(r8, 2),
        "ret_x8_real": round(r8_real, 2),
        "ret_x10": round(r10, 2),
        "ret_x10_real": round(r10_real, 2),
        "ret_x7": round(r7, 2),
        "ret_x7_real": round(r7_real, 2),
        "ret_anti_fly": round(r10_real, 2),
        "fill_quality": fill_quality,
        "tag": f"已成交({entry:.2f}·实{entry_real:.2f})·{fill_quality}",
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
            d["hold_time"] = item.get("hold_time") or ""
        if item.get("hold_half_sell_px") and not d.get("hold_half_sell_px"):
            d["hold_half_sell_px"] = round(v98.to_float(item.get("hold_half_sell_px"), 0.0), 3) or None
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
        "hold_time": item.get("hold_time") or "",
        "zones": {
            "dip_px": dip_px,
            "stop_line": round(cp * 0.955, 2) if cp > 0 else 0.0,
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
    hold_half_px = v98.to_float(detail.get("hold_half_sell_px"), v98.to_float((pool_item or {}).get("hold_half_sell_px"), 0.0))
    eff_be = round(max(0.01, 2.0 * hold_cost - hold_half_px * 0.998 + hold_cost * 0.002), 2) if (hold_cost > 0 and hold_half_px > 0) else None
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
        "hold_date": str((pool_item or {}).get("hold_date") or detail.get("hold_date") or ""),
        "hold_time": str((pool_item or {}).get("hold_time") or detail.get("hold_time") or ""),
        "hold_half_sell_px": round(hold_half_px, 3) if hold_half_px > 0 else None,
        "eff_breakeven": eff_be,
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
        "stop_line": round(v98.to_float(z.get("stop_line"), entry_px * 0.955), 2) if entry_px > 0 else 0.0,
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
        "v156_dip_entry_real": None,
        "v156_ret_x6": None,
        "v156_ret_x8": None,
        "v156_ret_x8_real": None,
        "v157_ret_x10": None,
        "v157_ret_x10_real": None,
        "v157_ret_x7": None,
        "v157_ret_x7_real": None,
        "v156_ret_anti_fly": None,
        "v156_fill_quality": "",
        "v156_dip_tag": "待次日开盘",
        "cum_ret_now": (
            round((((hold_half_px + cur_px) / (2.0 * hold_cost) - 1.0) * 100.0 - FEE_PCT), 2)
            if (is_hold and hold_cost > 0 and hold_half_px > 0 and cur_px > 0)
            else (round((cur_px / hold_cost - 1.0) * 100.0, 2) if (is_hold and hold_cost > 0 and cur_px > 0) else None)
        ),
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
        hold_half_px = v98.to_float(rec.get("hold_half_sell_px"), 0.0)
        if is_hold and hold_cost > 0 and hold_half_px > 0:
            rec["eff_breakeven"] = round(max(0.01, 2.0 * hold_cost - hold_half_px * 0.998 + hold_cost * 0.002), 2)
        else:
            rec["eff_breakeven"] = None
        if is_hold and hold_cost > 0 and cur_px > 0:
            if hold_half_px > 0:
                rec["cum_ret_now"] = round((((hold_half_px + cur_px) / (2.0 * hold_cost) - 1.0) * 100.0 - FEE_PCT), 2)
            else:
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
            rec["tracked_days"] = min(len(after_bars), 4)
            sig_c = v98.to_float(rec.get("sig_close"), v98.to_float(rec.get("entry"), 0.0))
            if after_bars and sig_c > 0:
                rec["next_open_pct"] = round((after_bars[0][1] / sig_c - 1.0) * 100.0, 2)
                rec["ret_t1"] = round((after_bars[0][4] / sig_c - 1.0) * 100.0 - FEE_PCT, 2)
                hi_so_far = max(b[2] for b in after_bars[:3])
                lo_so_far = min(b[3] for b in after_bars[:3])
                rec["max_up_3d"] = round((hi_so_far / sig_c - 1.0) * 100.0, 2)
                rec["max_dn_3d"] = round((lo_so_far / sig_c - 1.0) * 100.0, 2)
                dip_sim = simulate_v156_dip_safe(sig_c, after_bars[:4], fee_pct=FEE_PCT, slip_pct=SLIP_PCT)
                if dip_sim:
                    rec["v156_dip_filled"] = bool(dip_sim["filled"])
                    rec["v156_dip_entry"] = dip_sim["entry"]
                    rec["v156_dip_entry_real"] = dip_sim.get("entry_real")
                    rec["v156_ret_x6"] = dip_sim["ret_x6"]
                    rec["v156_ret_x8"] = dip_sim["ret_x8"]
                    rec["v156_ret_x8_real"] = dip_sim.get("ret_x8_real")
                    rec["v157_ret_x10"] = dip_sim.get("ret_x10")
                    rec["v157_ret_x10_real"] = dip_sim.get("ret_x10_real")
                    rec["v157_ret_x7"] = dip_sim.get("ret_x7")
                    rec["v157_ret_x7_real"] = dip_sim.get("ret_x7_real")
                    rec["v156_ret_anti_fly"] = dip_sim.get("ret_anti_fly")
                    rec["v156_fill_quality"] = dip_sim.get("fill_quality") or ""
                    rec["v156_dip_tag"] = dip_sim["tag"]
            if len(after_bars) >= 2 and sig_c > 0:
                rec["ret_t2"] = round((after_bars[1][4] / sig_c - 1.0) * 100.0 - FEE_PCT, 2)
            if len(after_bars) >= 3 and sig_c > 0:
                stop_eff = v98.to_float(rec.get("stop_line"), sig_c * 0.955)
                sell_eff = v98.to_float(rec.get("sell_lo"), sig_c * 1.030)
                sim3 = simulate_3d_safe(sig_c, stop_eff, sell_eff, after_bars[:3], fee_pct=FEE_PCT)
                if sim3:
                    rec["max_up_3d"] = sim3["max_up_3d"]
                    rec["max_dn_3d"] = sim3["max_dn_3d"]
                    rec["ret_rule_3d"] = sim3["ret_rule_3d"]
                if len(after_bars) >= 4 or rec.get("v156_dip_filled") is False:
                    rec["status"] = "settled_3d"
                    rec["settled_date"] = after_bars[min(len(after_bars) - 1, 3)][0]
                else:
                    rec["status"] = "holding" if is_hold else "tracking"
            else:
                rec["status"] = "holding" if is_hold else "tracking"


def calc_stats_summary(records, trade_date, ledger=None):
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

    # 滚动近 20 笔温度计 + 实盘扣滑点打假 + 防卖飞双仓对比
    recent20 = sorted(dip_filled, key=lambda x: str(x.get("date") or ""), reverse=True)[:20]
    x8_all = _agg(dip_filled, "v156_ret_x8")
    x8_real_all = _agg(dip_filled, "v156_ret_x8_real")
    x10_real_all = _agg(dip_filled, "v157_ret_x10_real")
    x7_real_all = _agg(dip_filled, "v157_ret_x7_real")
    af_all = _agg(dip_filled, "v156_ret_anti_fly")
    x6_all = _agg(dip_filled, "v156_ret_x6")
    x8_r20 = _agg(recent20, "v156_ret_x8")
    x8_real_r20 = _agg(recent20, "v156_ret_x8_real")
    x10_real_r20 = _agg(recent20, "v157_ret_x10_real")
    x6_r20 = _agg(recent20, "v156_ret_x6")
    fill_rate = round(len(dip_filled) / len(dip_checked) * 100.0, 1) if dip_checked else 0.0
    knife_cnt = sum(1 for x in dip_filled if "飞刀" in str(x.get("v156_fill_quality") or ""))
    flash_cnt = sum(1 for x in dip_filled if "秒过" in str(x.get("v156_fill_quality") or ""))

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
            "x10r": _agg(sub_f, "v157_ret_x10_real"),
            "x7r": _agg(sub_f, "v157_ret_x7_real"),
        })

    # 按形态分类对比
    pt_cn = {
        "LOW_QI": "👑低灯启",
        "DI_TO_QI": "🔥底→启",
        "KW_RES": "⚡提纯共振",
        "BOX_BREAK": "📦箱体倍阳",
        "GAP_BREAK": "⚡突破缺口(旧)",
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
            "x10r": _agg(sub_f, "v157_ret_x10_real"),
            "x7r": _agg(sub_f, "v157_ret_x7_real"),
        })

    ledger_list = [x for x in (ledger or []) if isinstance(x, dict) and x.get("net_pct") is not None]
    l_nets = [float(x["net_pct"]) for x in ledger_list]
    ledger_stat = {
        "cnt": len(l_nets),
        "win_cnt": sum(1 for v in l_nets if v > 0),
        "win_rate": round(sum(1 for v in l_nets if v > 0) / len(l_nets) * 100.0, 1) if l_nets else 0.0,
        "avg_net": round(sum(l_nets) / len(l_nets), 2) if l_nets else 0.0,
        "sum_net": round(sum(l_nets), 2) if l_nets else 0.0,
    }
    return {
        "ledger_stat": ledger_stat,
        "hold_cnt": len(holds),
        "hold_avg_pnl": hold_avg_pnl,
        "top90_cnt": len(top90),
        "settled_cnt": len(settled),
        "fill_rate": fill_rate,
        "slip_pct": SLIP_PCT,
        "knife_cnt": knife_cnt,
        "flash_cnt": flash_cnt,
        "x8_all": x8_all,
        "x8_real_all": x8_real_all,
        "x10_real_all": x10_real_all,
        "x7_real_all": x7_real_all,
        "af_all": af_all,
        "x6_all": x6_all,
        "x8_r20": x8_r20,
        "x8_real_r20": x8_real_r20,
        "x10_real_r20": x10_real_r20,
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
  <title>V16.0 实战前向追踪池（纯成本防守 · 零预备杂票 · 已持仓 + ≥90分王牌）</title>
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
    .pane-box .c-main, .pane-box .c-rad, .pane-box .c-sub, .pane-box .c-lights { pointer-events: none; }
    .intraday-box { background: #0e131d; border: 1px solid #26344d; border-radius: 11px; padding: 7px 9px; margin-bottom: 10px; cursor: pointer; transition: border-color .15s; }
    .intraday-box:hover { border-color: #38bdf8; }
    .intraday-box .c-intraday { height: 158px; width: 100%; pointer-events: none; }
    .fs-status-pills { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin-top: 3px; font-size: 10.8px; color: #94a3b8; }
    .fs-tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 10.2px; font-weight: 800; }
    .fs-tag.up { background: rgba(239,68,68,0.2); color: #fca5a5; border: 1px solid rgba(248,113,113,0.45); }
    .fs-tag.dn { background: rgba(34,197,94,0.2); color: #86efac; border: 1px solid rgba(74,222,128,0.45); }
    .fs-tag.hit { background: rgba(250,204,21,0.22); color: #fef08a; border: 1px solid rgba(250,204,21,0.5); }
    .pd-prof-box { margin-bottom: 8px; padding: 8px 10px; border-radius: 10px; background: rgba(15,23,42,0.82); border: 1px solid #27344d; font-size: 11.6px; line-height: 1.5; color: #cbd5e1; }
    .pd-prof-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; }
    .pd-prof-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; flex: 1; min-width: 0; }
    .prof-ind-chip { display: inline-block; padding: 1.5px 7px; border-radius: 5px; font-size: 10.8px; font-weight: 800; background: rgba(37,99,235,0.26); color: #93c5fd; border: 1px solid rgba(59,130,246,0.5); white-space: nowrap; }
    .prof-con-chip { display: inline-block; padding: 1px 6px; border-radius: 5px; font-size: 10.4px; font-weight: 700; background: rgba(180,83,9,0.22); color: #fde68a; border: 1px solid rgba(245,158,11,0.4); white-space: nowrap; }
    .prof-more-btn { border: 1px solid #38bdf8; background: rgba(14,165,233,0.18); color: #bae6fd; border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 800; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
    .pd-prof-brief { font-size: 11.4px; color: #94a3b8; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; line-height: 1.48; }
    .prof-modal-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.88); backdrop-filter: blur(5px); z-index: 200; align-items: center; justify-content: center; padding: 12px; }
    .prof-modal-bg.show { display: flex; }
    .prof-sheet { width: 100%; max-width: 620px; max-height: 86vh; overflow-y: auto; background: #0d1424; color: #e2e8f0; border: 1.5px solid #38bdf8; border-radius: 14px; padding: 14px 15px; box-shadow: 0 22px 54px rgba(0,0,0,0.72); }
    .prof-sh-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding-bottom: 9px; margin-bottom: 10px; border-bottom: 1px solid #1e293b; }
    .prof-sh-title { font-size: 15.5px; font-weight: 900; color: #facc15; }
    .prof-sh-close { background: #1e293b; color: #f8fafc; border: 1px solid #475569; border-radius: 8px; padding: 5px 11px; font-size: 12px; font-weight: 800; cursor: pointer; }
    .prof-sec { margin-bottom: 11px; }
    .prof-sec-t { font-size: 12px; font-weight: 800; color: #38bdf8; margin-bottom: 5px; }
    .prof-sec-body { font-size: 12.6px; line-height: 1.7; color: #e2e8f0; background: #131c31; border: 1px solid #1f2d47; border-radius: 9px; padding: 9px 11px; }
    .prof-hl-item { padding: 6px 0; border-bottom: 1px dashed #24334f; font-size: 12.2px; line-height: 1.6; }
    .prof-hl-item:last-child { border-bottom: none; padding-bottom: 0; }
    .chart-zoom-bg.show .cs-float-close { display: flex; z-index: 195; }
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
    .cs-act-bar { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; margin-bottom: 10px; }
    .cs-act-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; background: #141d2e; color: #e2e8f0; border: 1px solid #2b3b55; border-radius: 9px; padding: 7px 8px; font-size: 12px; font-weight: 800; cursor: pointer; text-decoration: none; white-space: nowrap; }
    .cs-act-btn.primary { background: linear-gradient(135deg, #2563eb, #4f46e5); color: #fff; border-color: #60a5fa; }
    .cs-act-btn.shot { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; border-color: #34d399; }
    .ht-card { background: linear-gradient(145deg, #10192b, #0b111e); border: 1.8px solid #38bdf8; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .ht-card.buy { border-color: #22c55e; background: linear-gradient(145deg, rgba(20,83,45,0.32), #0b111e); }
    .ht-card.warn { border-color: #f59e0b; background: linear-gradient(145deg, rgba(120,53,15,0.30), #0b111e); }
    .ht-card.stop { border-color: #ef4444; background: linear-gradient(145deg, rgba(127,29,29,0.36), #0b111e); }
    .ht-top { display: flex; align-items: center; gap: 10px; margin-bottom: 9px; }
    .ht-score { min-width: 54px; padding: 5px 8px; border-radius: 10px; text-align: center; background: #0f172a; border: 2px solid #facc15; flex-shrink: 0; }
    .ht-score.hi { border-color: #22c55e; }
    .ht-score.low { border-color: #ef4444; }
    .ht-score .n { font-size: 20px; font-weight: 900; line-height: 1.05; color: #facc15; }
    .ht-score.hi .n { color: #4ade80; }
    .ht-score.low .n { color: #f87171; }
    .ht-score.pnl-up { border-color: #ef4444; background: rgba(127,29,29,0.35); }
    .ht-score.pnl-up .n { color: #fca5a5; font-size: 16.5px; }
    .ht-score.pnl-dn { border-color: #22c55e; background: rgba(20,83,45,0.35); }
    .ht-score.pnl-dn .n { color: #86efac; font-size: 16.5px; }
    .ht-score .l { font-size: 9.8px; color: #94a3b8; font-weight: 700; margin-top: 2px; }
    .ht-head-main { flex: 1; min-width: 0; }
    .ht-verdict { font-size: 15.5px; font-weight: 900; color: #fff; line-height: 1.3; }
    .ht-meta-row { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-top: 4px; font-size: 11px; color: #94a3b8; }
    .ht-lines { display: flex; flex-direction: column; gap: 6px; }
    .ht-line { background: rgba(15,23,42,0.78); border: 1px solid rgba(148,163,184,0.16); border-radius: 9px; padding: 7px 10px; font-size: 12.6px; line-height: 1.58; color: #f1f5f9; }
    .ht-line.act { background: rgba(15,23,42,0.95); border-color: #334155; }
    .ht-line.act.buy { border-color: rgba(74,222,128,0.5); }
    .ht-line.act.stop { border-color: rgba(248,113,113,0.5); }
    .ht-lbl { display: inline-block; font-size: 11px; font-weight: 900; padding: 1px 6px; border-radius: 5px; margin-right: 6px; vertical-align: 1px; background: #1e293b; color: #38bdf8; }
    .ht-lbl.money { color: #facc15; }
    .ht-lbl.todo { color: #fb923c; }
    .ht-price-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 7px; }
    .ht-px-chip { flex: 1; min-width: 110px; background: #111827; border: 1px solid #26344d; border-radius: 8px; padding: 5px 8px; text-align: center; }
    .ht-px-chip .k { font-size: 10.2px; color: #94a3b8; font-weight: 700; }
    .ht-px-chip .v { font-size: 13px; font-weight: 900; margin-top: 1px; }
    .ht-tags-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; }
    .ht-tag { font-size: 10.6px; font-weight: 700; padding: 2px 7px; border-radius: 5px; }
    .ht-tag.good { background: rgba(22,163,74,0.2); color: #86efac; border: 1px solid rgba(74,222,128,0.38); }
    .ht-tag.bad { background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid rgba(248,113,113,0.42); }
    .ht-tag.warn { background: rgba(217,119,6,0.22); color: #fde68a; border: 1px solid rgba(251,191,36,0.42); }
    .shot-wm { display: none; text-align: center; font-size: 10.5px; color: #64748b; padding-top: 8px; margin-top: 6px; border-top: 1px dashed #1e293b; }
    .capturing-shot .shot-wm { display: block; }
    .shot-modal-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.94); backdrop-filter: blur(6px); z-index: 240; align-items: center; justify-content: center; padding: 12px; }
    .shot-modal-bg.show { display: flex; }
    .shot-sheet { width: 100%; max-width: 540px; max-height: 90vh; display: flex; flex-direction: column; background: #0d1424; border: 1.5px solid #34d399; border-radius: 14px; padding: 12px; box-shadow: 0 24px 60px rgba(0,0,0,0.8); }
    .shot-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
    .shot-tip { font-size: 12px; color: #86efac; font-weight: 800; line-height: 1.45; }
    .shot-img-wrap { flex: 1; overflow-y: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 10px; background: #090d16; padding: 4px; text-align: center; }
    .shot-img-wrap img { width: 100%; height: auto; border-radius: 8px; display: block; -webkit-touch-callout: default; user-select: auto; }
    .shot-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
    .btn-shot { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; }
    .cz-hd-right { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
    .cz-shot-btn { border: 1px solid #34d399; background: linear-gradient(135deg, #059669, #0d9488); color: #fff; border-radius: 999px; padding: 4px 10px; font-size: 11.5px; font-weight: 800; cursor: pointer; white-space: nowrap; }
    .prof-hd-btns { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
    .prof-shot-btn { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; border: 1px solid #34d399; border-radius: 8px; padding: 5px 10px; font-size: 12px; font-weight: 800; cursor: pointer; white-space: nowrap; }
  </style>
</head>
<body>
  <div class="wrap" id="fwdHomeWrap">
    <div class="top">
      <div>
        <h1>📊 V16.0 实战前向追踪池（已持仓 + 每日 ≥90分王牌 · 已隔离预备池）</h1>
        <div class="meta" id="metaLine">更新：--</div>
      </div>
      <div class="top-btns" data-html2canvas-ignore="true">
        <button class="btn btn-refresh" onclick="refreshAllQuotes()">🟢 秒刷现价</button>
        <button class="btn btn-shot" id="btnFwdHomeShot" onclick="captureForwardHomeScreenshot()">📸 整页截图</button>
        <a class="btn btn-home" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>

    <div class="rule-note">
      <b>铁律准入纪律</b>：本池只永久收录两类高纯度标的——<b>① 你的实盘已持仓/已平仓交割单</b> 与 <b>② 必须经「老王明暗盘」验资通过（明暗双入/明砸暗吸）且综合分 ≥90 分的尖子股</b>（未经老王验资的股票无论技术分多高，一律不进本池！）。<b>点击任意股票名称/代码可直接弹出详情与四联图</b>。
    </div>

    <div class="kpis" id="kpiBar"></div>

    <div class="sec-card" id="ledgerCard">
      <div class="sec-hd">
        <h2>💰 实盘已平仓交割单（填买入价 + 卖出价自动归档统计）</h2>
        <span id="ledgerHint">暂无实盘平仓记录</span>
      </div>
      <div class="tbl-box">
        <table style="min-width:600px;">
          <thead>
            <tr>
              <th>卖出日 / 买入日</th>
              <th class="left">股票代码 / 名称</th>
              <th>买入价 → 卖出价</th>
              <th>持有天数</th>
              <th>扣费实盘净盈亏</th>
              <th class="left">卖出备注</th>
            </tr>
          </thead>
          <tbody id="ledgerTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="sec-card" id="yestCard" style="display:none;">
      <div class="sec-hd">
        <h2 id="yestTitle">🔥 昨日入池 · 今日实况复盘墙</h2>
        <span>点击卡片直接看四联图与评价</span>
      </div>
      <div class="yest-grid" id="yestGrid"></div>
    </div>

    <div class="grid2">
      <div class="sec-card" style="margin-bottom:0;">
        <div class="sec-hd"><h2>💰 老王明暗盘真金归因（≥90分池）</h2><span>实盘扣0.25%滑点 👑卖10 vs 🎯卖7 对比</span></div>
        <div class="tbl-box"><table style="min-width:420px;"><thead><tr><th class="left">资金类别</th><th>收录/成交</th><th>👑卖10实盘</th><th>🎯卖7实盘</th></tr></thead><tbody id="lwTbody"></tbody></table></div>
      </div>
      <div class="sec-card" style="margin-bottom:0;">
        <div class="sec-hd"><h2>🏆 王牌形态实盘赛马（≥90分池）</h2><span>验证哪套形态最近最能打</span></div>
        <div class="tbl-box"><table style="min-width:420px;"><thead><tr><th class="left">形态类别</th><th>收录/成交</th><th>👑卖10实盘</th><th>🎯卖7实盘</th></tr></thead><tbody id="ptTbody"></tbody></table></div>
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
              <th>低吸实盘 卖10 / 卖7 / 卖8</th>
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

  <!-- 单图全屏放大层（放大后点/滑K线看详情，点左右关闭条或顶部退出） -->
  <div class="chart-zoom-bg" id="chartZoomModal" onclick="if(event.target===this) closeChartZoom()">
    <button class="cs-float-close left" onclick="event.stopPropagation();closeChartZoom()" aria-label="退出放大">✕<span>退出</span></button>
    <button class="cs-float-close right" onclick="event.stopPropagation();closeChartZoom()" aria-label="退出放大">✕<span>退出</span></button>
    <div class="chart-zoom-sheet" id="chartZoomSheet" onclick="event.stopPropagation()">
      <div class="cz-head" onclick="closeChartZoom()">
        <div class="cz-title" id="czTitle">📊 图表放大视图</div>
        <div class="cz-hd-right">
          <button type="button" class="cz-shot-btn" id="btnZoomShot" data-html2canvas-ignore="true" onclick="event.stopPropagation();captureZoomScreenshot()">📸 截图</button>
          <div class="cz-tip" data-html2canvas-ignore="true">点此退出 ✕</div>
        </div>
      </div>
      <div class="cz-sub" id="czSub"></div>
      <div class="cz-canvas-wrap" id="czCanvasWrap">
        <div id="chZoom" class="c-zoom"></div>
      </div>
      <div class="cz-bot" id="czBot" onclick="closeChartZoom()"></div>
    </div>
  </div>
  <!-- 所属板块 / 所属概念 / 公司简介完整弹窗 -->
  <div class="prof-modal-bg" id="profileModal" onclick="if(event.target===this) closeProfileModal()">
    <div class="prof-sheet" id="profileSheet" onclick="event.stopPropagation()"></div>
  </div>
  <!-- 一键长图截图预览与相册保存层 -->
  <div class="shot-modal-bg" id="shotModal" onclick="if(event.target===this) closeShotModal()">
    <div class="shot-sheet" onclick="event.stopPropagation()">
      <div class="shot-hd">
        <div class="shot-tip">✅ 高清长图已生成！已尝试自动下载，也可<b>长按下方图片 → 保存到相册 / 转发好友</b></div>
      </div>
      <div class="shot-img-wrap"><img id="shotPreviewImg" src="" alt="个股追踪高清长图"></div>
      <div class="shot-actions">
        <a class="btn btn-refresh" id="shotDownloadLink" href="#" download="stock_track.png">💾 再次保存PNG</a>
        <button class="btn" style="background:#334155;color:#f8fafc;" onclick="closeShotModal()">关闭 ✕</button>
      </div>
    </div>
  </div>

<script>
const FWD = __INITIAL_FWD_JSON__;
let CUR_FILTER = "ALL";
let CHARTS_CACHE = {};
let CHARTS_READY = false;
const PROF_CACHE_KEY = "DWL_PROFILE_CACHE_V1";
const PROF_TTL_MS = 14 * 86400 * 1000;
let ACTIVE_CHARTS = [];
let INTRADAY_CHART_INST = null;
let INTRADAY_DATA_CACHE = {};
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


function getProfCache() {
  try { const obj = JSON.parse(localStorage.getItem(PROF_CACHE_KEY) || "{}"); return (obj && typeof obj === "object") ? obj : {}; } catch (_) { return {}; }
}
function saveProfCache(mp) { try { localStorage.setItem(PROF_CACHE_KEY, JSON.stringify(mp || {})); } catch (_) {} }
function jsonpRequest(url, cbParamName="callback", timeoutMs=4500) {
  return new Promise(resolve => {
    const cb = `_fwdJp_${Date.now()}_${Math.floor(Math.random() * 1000000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return; done = true; clearTimeout(timer);
      try { delete window[cb]; } catch (_) { window[cb] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val);
    };
    const timer = setTimeout(() => finish(null), timeoutMs);
    window[cb] = (res) => finish(res);
    sc.onerror = () => finish(null);
    const sep = url.includes("?") ? "&" : "?";
    sc.src = `${url}${sep}${cbParamName}=${cb}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}
function getEmSecuCode(code) {
  const c = String(code || "").trim();
  return `${c}.${(c.startsWith("6") || c.startsWith("9")) ? "SH" : "SZ"}`;
}
async function fetchStockProfileLive(code, recDetail) {
  const cStr = String(code || "").trim();
  if (!cStr) return null;
  if (recDetail && recDetail.profile && (recDetail.profile.brief || (Array.isArray(recDetail.profile.concepts) && recDetail.profile.concepts.length))) {
    return recDetail.profile;
  }
  const cache = getProfCache();
  const hit = cache[cStr];
  if (hit && hit.val && (Date.now() - Number(hit.ts || 0)) < PROF_TTL_MS && (hit.val.brief || (hit.val.concepts && hit.val.concepts.length))) {
    if (recDetail) recDetail.profile = hit.val;
    return hit.val;
  }
  const secu = getEmSecuCode(cStr);
  const fEnc = encodeURIComponent(`(SECUCODE="${secu}")`);
  const [resBoard, resBasic, resCore] = await Promise.all([
    jsonpRequest(`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_F10_CORETHEME_BOARDTYPE&columns=BOARD_NAME,IS_PRECISE,BOARD_RANK&filter=${fEnc}&pageSize=30&sortColumns=BOARD_RANK&sortTypes=1`),
    jsonpRequest(`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_F10_ORG_BASICINFO&columns=ORG_NAME,EM2016,PROVINCE,MAIN_BUSINESS,ORG_PROFILE&filter=${fEnc}&pageSize=1`),
    jsonpRequest(`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_F10_CORETHEME_CONTENT&columns=KEY_CLASSIF,KEYWORD,MAINPOINT_CONTENT,MAINPOINT_NUM&filter=${fEnc}&pageSize=8&sortColumns=MAINPOINT_NUM&sortTypes=1`),
  ]);
  const concepts = [];
  ((resBoard && resBoard.result && resBoard.result.data) || []).forEach(x => {
    const bn = String((x && x.BOARD_NAME) || "").trim();
    if (bn && !concepts.includes(bn) && !/板块$|昨日|融资融券|深股通|沪股通|标准普尔|富时罗素|MSCI|转融券|机构重仓|百元股|中证500|沪深300/.test(bn)) concepts.push(bn);
  });
  const basic = (resBasic && resBasic.result && resBasic.result.data && resBasic.result.data[0]) || {};
  const indStr = String((recDetail && recDetail.real_industry) || basic.EM2016 || "").split("-").pop().trim();
  const highlights = ((resCore && resCore.result && resCore.result.data) || []).map(x => ({
    t: String((x && (x.KEYWORD || x.KEY_CLASSIF)) || "核心题材").trim(),
    c: String((x && x.MAINPOINT_CONTENT) || "").trim()
  })).filter(x => x.c).slice(0, 6);
  const prof = { ind: indStr || "主板", org_name: String(basic.ORG_NAME || "").trim(), province: String(basic.PROVINCE || "").trim(), concepts: concepts.slice(0, 18), main_biz: String(basic.MAIN_BUSINESS || "").trim(), brief: String(basic.ORG_PROFILE || "").trim(), highlights };
  if (prof.brief || prof.main_biz || prof.concepts.length || prof.highlights.length) {
    cache[cStr] = { val: prof, ts: Date.now() };
    saveProfCache(cache);
    if (recDetail) recDetail.profile = prof;
  }
  return prof;
}
function buildProfilePreviewHtml(code, s) {
  const cStr = String(code || "").trim();
  const p = (s && s.profile) || (getProfCache()[cStr] && getProfCache()[cStr].val) || null;
  const ind = (p && p.ind) || (s && s.real_industry) || "主板";
  const concepts = (p && Array.isArray(p.concepts)) ? p.concepts : [];
  const briefRaw = (p && (p.main_biz || p.brief)) ? String(p.main_biz || p.brief).replace(/\s+/g, " ").trim() : "";
  const conHtml = concepts.length
    ? concepts.slice(0, 4).map(c => `<span class="prof-con-chip">${esc(c)}</span>`).join("") + (concepts.length > 4 ? `<span style="font-size:10.5px;color:#94a3b8;">+${concepts.length - 4}</span>` : "")
    : `<span style="font-size:10.8px;color:#64748b;">${p ? "暂无细分概念标签" : "概念与公司简介加载中..."}</span>`;
  return `
    <div class="pd-prof-box">
      <div class="pd-prof-top">
        <div class="pd-prof-tags"><span class="prof-ind-chip">板块：${esc(ind)}</span>${conHtml}</div>
        <button type="button" class="prof-more-btn" onclick="openProfileModal('${esc(cStr)}')">📖 板块/概念/简介 ▸</button>
      </div>
      <div class="pd-prof-brief">${esc(briefRaw || (p ? "点击右侧查看完整板块与企业资料" : "正在实时拉取所属概念与公司简述..."))}</div>
    </div>
  `;
}
function closeProfileModal() { const el = document.getElementById("profileModal"); if (el) el.classList.remove("show"); }
async function openProfileModal(code) {
  const cStr = String(code || "").trim();
  const rec = (FWD.records || []).find(r => String(r.code).trim() === cStr);
  const name = rec ? rec.name : cStr;
  const sheet = document.getElementById("profileSheet"), modal = document.getElementById("profileModal");
  if (!sheet || !modal) return;
  sheet.innerHTML = `<div class="prof-sh-hd"><div class="prof-sh-title">📖 ${esc(name)}(${esc(cStr)}) · 板块 / 概念 / 公司简介</div><button class="prof-sh-close" onclick="closeProfileModal()">关闭 ✕</button></div><div style="padding:24px;text-align:center;color:#94a3b8;">⏳ 正在拉取完整资料...</div>`;
  modal.classList.add("show");
  const p = await fetchStockProfileLive(cStr, rec && rec.detail);
  const ind = (p && p.ind) || (rec && rec.industry) || "主板";
  const concepts = (p && Array.isArray(p.concepts)) ? p.concepts : [];
  const conHtml = concepts.length ? concepts.map(c => `<span class="prof-con-chip" style="font-size:11.5px;padding:3px 8px;">${esc(c)}</span>`).join("") : `<span style="color:#94a3b8;">暂无概念标签数据</span>`;
  const hlHtml = (p && Array.isArray(p.highlights) && p.highlights.length) ? `<div class="prof-sec"><div class="prof-sec-t">🔥 核心题材要点</div><div class="prof-sec-body">${p.highlights.map(h => `<div class="prof-hl-item"><b style="color:#facc15;">【${esc(h.t)}】</b>${esc(h.c)}</div>`).join("")}</div></div>` : "";
  sheet.innerHTML = `
    <div class="prof-sh-hd"><div><div class="prof-sh-title">📖 ${esc(name)}(${esc(cStr)}) · 企业与概念全览</div>${p && p.org_name ? `<div style="font-size:11px;color:#94a3b8;margin-top:2px;">${esc(p.org_name)}${p.province ? " ｜ " + esc(p.province) : ""}</div>` : ""}</div><div class="prof-hd-btns" data-html2canvas-ignore="true"><button type="button" class="prof-shot-btn" id="btnProfShot" onclick="captureProfileScreenshot('${esc(cStr)}')">📸 截图</button><button class="prof-sh-close" onclick="closeProfileModal()">关闭 ✕</button></div></div>
    <div class="prof-sec"><div class="prof-sec-t">🏛️ 所属板块</div><div class="prof-sec-body"><span class="prof-ind-chip" style="font-size:12px;padding:3px 10px;">${esc(ind)}</span></div></div>
    <div class="prof-sec"><div class="prof-sec-t">🏷️ 所属概念（共 ${concepts.length} 项）</div><div class="prof-sec-body" style="display:flex;flex-wrap:wrap;gap:6px;">${conHtml}</div></div>
    ${p && p.main_biz ? `<div class="prof-sec"><div class="prof-sec-t">⚙️ 主营业务</div><div class="prof-sec-body">${esc(p.main_biz)}</div></div>` : ""}
    <div class="prof-sec"><div class="prof-sec-t">📝 公司简介</div><div class="prof-sec-body">${esc((p && p.brief) ? p.brief : "暂未拉到完整公司简介，可点击下方链接直达查看。")}</div></div>
    ${hlHtml}
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:10px;">
      <div class="intel-bar"><a class="intel-btn" href="https://stock.ossec.cn/stock/${esc(cStr)}" target="_blank" rel="noopener">🔍 老王个股页</a><a class="intel-btn" href="https://emweb.securities.eastmoney.com/pc_hsf10/pages/index.html?type=web&code=${esc(getEmSecuCode(cStr).split('.').reverse().join(''))}" target="_blank" rel="noopener">🏛️ 东财F10资料</a></div>
      <button class="prof-sh-close" onclick="closeProfileModal()">关闭 ✕</button>
    </div>
  `;
}

const INTRADAY_SLOTS = (() => {
  const slots = [], pad = n => String(n).padStart(2, "0");
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m++) slots.push(`${pad(Math.floor(m / 60))}:${pad(m % 60)}`);
  for (let m = 13 * 60 + 1; m <= 15 * 60; m++) slots.push(`${pad(Math.floor(m / 60))}:${pad(m % 60)}`);
  return slots;
})();

async function fetchIntradayMinuteData(code, force=false) {
  const cStr = String(code || "").trim();
  if (!cStr) return null;
  const cached = INTRADAY_DATA_CACHE[cStr];
  if (!force && cached && (Date.now() - cached.ts) < 12000) return cached.data;
  const secid = `${(cStr.startsWith("6") || cStr.startsWith("9")) ? "1" : "0"}.${cStr}`;
  const emRes = await jsonpRequest(`https://push2.eastmoney.com/api/qt/stock/trends2/get?fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13&fields2=f51,f52,f53,f54,f55,f56,f57,f58&secid=${secid}&ndays=1&iscr=0`, "cb", 4200);
  if (emRes && emRes.data && Array.isArray(emRes.data.trends) && emRes.data.trends.length) {
    const preClose = Number(emRes.data.preClose || 0);
    const byTime = {}; let dateStr = "";
    emRes.data.trends.forEach(line => {
      const parts = String(line || "").split(",");
      if (parts.length >= 8) {
        const dt = parts[0].trim(); dateStr = dt.slice(0, 10);
        const px = parseFloat(parts[2]), avg = parseFloat(parts[7]);
        if (!isNaN(px) && px > 0) byTime[dt.slice(11, 16)] = { px, avg: (!isNaN(avg) && avg > 0) ? avg : px };
      }
    });
    const prices = [], avgs = []; let lastPx = null, lastAvg = null, lastTime = "";
    INTRADAY_SLOTS.forEach(hm => {
      if (byTime[hm]) { prices.push(byTime[hm].px); avgs.push(byTime[hm].avg); lastPx = byTime[hm].px; lastAvg = byTime[hm].avg; lastTime = hm; }
      else { prices.push(null); avgs.push(null); }
    });
    if (preClose > 0 && lastPx !== null) {
      const out = { code: cStr, date: dateStr, preClose, times: INTRADAY_SLOTS, prices, avgs, lastPx, lastAvg, lastTime };
      INTRADAY_DATA_CACHE[cStr] = { ts: Date.now(), data: out };
      return out;
    }
  }
  const sym = getPrefix(cStr) + cStr;
  const qqData = await new Promise(resolve => {
    const vName = `_fwdMin_${sym}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => { if (done) return; done = true; clearTimeout(timer); try { delete window[vName]; } catch (_) { window[vName] = undefined; } try { sc.remove(); } catch (_) {} resolve(val); };
    const timer = setTimeout(() => finish(null), 4200);
    sc.onload = () => {
      try {
        const node = window[vName] && window[vName].data && window[vName].data[sym];
        const arr = node && node.data && Array.isArray(node.data.data) ? node.data.data : [];
        const preClose = parseFloat((node && node.qt && node.qt[sym] && node.qt[sym][4]) || 0);
        if (arr.length && preClose > 0) {
          const byTime = {};
          arr.forEach(line => {
            const p = String(line || "").trim().split(/\s+/);
            if (p.length >= 4) {
              const hm = `${p[0].slice(0, 2)}:${p[0].slice(2, 4)}`, px = parseFloat(p[1]), cVol = parseFloat(p[2]), cAmt = parseFloat(p[3]);
              const avg = (cVol > 0 && cAmt > 0) ? (cAmt / (cVol * 100.0)) : px;
              if (!isNaN(px) && px > 0) byTime[hm] = { px, avg: (avg > preClose * 0.8 && avg < preClose * 1.2) ? Math.round(avg * 100) / 100 : px };
            }
          });
          const prices = [], avgs = []; let lastPx = null, lastAvg = null, lastTime = "";
          INTRADAY_SLOTS.forEach(hm => {
            if (byTime[hm]) { prices.push(byTime[hm].px); avgs.push(byTime[hm].avg); lastPx = byTime[hm].px; lastAvg = byTime[hm].avg; lastTime = hm; }
            else { prices.push(null); avgs.push(null); }
          });
          const rawD = String((node.data && node.data.date) || "");
          const dateStr = rawD.length === 8 ? `${rawD.slice(0, 4)}-${rawD.slice(4, 6)}-${rawD.slice(6, 8)}` : "";
          if (lastPx !== null) return finish({ code: cStr, date: dateStr, preClose, times: INTRADAY_SLOTS, prices, avgs, lastPx, lastAvg, lastTime });
        }
      } catch (_) {}
      finish(null);
    };
    sc.onerror = () => finish(null);
    sc.src = `https://web.ifzq.gtimg.cn/appstock/app/minute/query?_var=${vName}&code=${sym}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
  if (qqData) INTRADAY_DATA_CACHE[cStr] = { ts: Date.now(), data: qqData };
  return qqData;
}

// 单一总司令开关：严格判定前向追踪池标的「今天此时」是否允许触发绿买区低吸（杜绝分时绿标/标尺与顶部结论打架）
function isAllowedToBuyTodayFwd(rec, z) {
  if (!rec) return false;
  const isHold = Boolean(rec.is_hold || rec.track_kind === "HOLD");
  if (isHold) return false;
  if (rec.status === "today_new" || rec.status === "settled_3d") return false;
  const s = rec.detail || {};
  const mpW = parseToWan(rec.lw_mingpan ?? s.lw_mingpan), apW = parseToWan(rec.lw_anpan ?? s.lw_anpan);
  const lwTrap = (!isNaN(mpW) && !isNaN(apW) && mpW > 0 && apW < 0);
  const redTags = Array.isArray(s.bad_red_tags) ? s.bad_red_tags : [];
  if (lwTrap || s.has_fatal_risk || redTags.length > 0) return false;
  const px = Number(rec.price_now || s.price || 0);
  if (z && z.stop_line > 0 && px > 0 && px < z.stop_line) return false;
  return true;
}

function buildIntradayChartOption(rec, fsData, z, isZoomed) {
  const preC = Number(fsData.preClose || 0);
  const isHold = Boolean(rec.is_hold || rec.track_kind === "HOLD");
  const holdCost = Number(rec.hold_cost || 0);
  const stopPx = isHold && holdCost > 0 ? (holdCost * 0.955) : z.stop_line;
  const dipPx = z.dip_px;
  const split25Px = isHold && holdCost > 0 ? (holdCost * 1.030) : z.split25_px;
  const sellHiPx = isHold && holdCost > 0 ? (holdCost * 1.060) : z.sell_hi;
  const validPriceOnly = [];
  const validPxs = [];
  fsData.prices.forEach((p, idx) => {
    if (p != null && !isNaN(Number(p)) && Number(p) > 0) {
      validPriceOnly.push(Number(p));
      validPxs.push(Number(p));
    }
    const av = fsData.avgs[idx];
    if (av != null && !isNaN(Number(av)) && Number(av) > 0) validPxs.push(Number(av));
  });
  const maxP = validPxs.length ? Math.max(...validPxs) : preC * 1.02, minP = validPxs.length ? Math.min(...validPxs) : preC * 0.98;
  const maxDiff = Math.max(Math.abs(maxP - preC), Math.abs(minP - preC), preC * 0.012);
  const yMin = Math.round((preC - maxDiff * 1.15) * 100) / 100, yMax = Math.round((preC + maxDiff * 1.15) * 100) / 100;

  // 彻底剔除手机端易导致分时白屏的 piecewise visualMap + areaStyle.origin，改用垂直渐变稳定画水上红/水下绿
  const pMax = validPriceOnly.length ? Math.max(...validPriceOnly) : preC;
  const pMin = validPriceOnly.length ? Math.min(...validPriceOnly) : preC;
  let lineCol = "#ff453a";
  if (pMax <= preC) {
    lineCol = "#00e676";
  } else if (pMin >= preC) {
    lineCol = "#ff453a";
  } else if (typeof echarts !== "undefined" && echarts.graphic && echarts.graphic.LinearGradient) {
    const cut = Math.max(0.01, Math.min(0.99, (pMax - preC) / Math.max(pMax - pMin, 0.0001)));
    lineCol = new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: "#ff453a" },
      { offset: Math.max(0, cut - 0.002), color: "#ff453a" },
      { offset: Math.min(1, cut + 0.002), color: "#00e676" },
      { offset: 1, color: "#00e676" }
    ]);
  }

  const hitMarks = [], hitSummaries = [];
  const hitLines = [{ yAxis: preC, lineStyle: { color: "#64748b", type: "dashed", width: 1.2 }, label: { show: isZoomed, formatter: `昨收 ${preC.toFixed(2)}`, color: "#94a3b8", fontSize: 10, position: "insideEndTop" } }];
  let hitStop = false, hitDip = false, hitSellHalf = false, hitSellHi = false;
  const hDate = String(rec.hold_date || (rec.detail && rec.detail.hold_date) || rec.date || "");
  const hTime = String(rec.hold_time || (rec.detail && rec.detail.hold_time) || "15:01");
  const isBoughtTodayHold = Boolean(isHold && hDate && fsData.date && hDate >= String(fsData.date));
  const allowDipToday = isAllowedToBuyTodayFwd(rec, z);
  for (let i = 0; i < fsData.prices.length; i++) {
    const p = fsData.prices[i]; if (p == null || !(p > 0)) continue;
    const tm = fsData.times[i];
    const holdActiveAtTm = isHold && (!isBoughtTodayHold || tm >= hTime);
    if ((holdActiveAtTm || allowDipToday) && !hitStop && stopPx > 0 && p <= stopPx) {
      hitStop = true;
      hitMarks.push({ coord: [tm, p], value: "止损", itemStyle: { color: "#ef4444" }, label: { show: true, formatter: "止损", color: "#fff", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#dc2626", padding: [2, 4], borderRadius: 4, position: "bottom" } });
      hitLines.push({ yAxis: stopPx, lineStyle: { color: "rgba(239,68,68,0.65)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `止损 ${stopPx.toFixed(2)}`, color: "#f87171", fontSize: 10, position: "insideStartBottom" } });
      hitSummaries.push(`🔴${tm}触止损`);
    }
    if (allowDipToday && !hitDip && dipPx > 0 && p <= dipPx * 1.004 && p > stopPx) {
      hitDip = true;
      hitMarks.push({ coord: [tm, p], value: "低吸", itemStyle: { color: "#22c55e" }, label: { show: true, formatter: "低吸", color: "#052e16", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#4ade80", padding: [2, 4], borderRadius: 4, position: "bottom" } });
      hitLines.push({ yAxis: dipPx, lineStyle: { color: "rgba(74,222,128,0.65)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `绿吸 ${dipPx.toFixed(2)}`, color: "#4ade80", fontSize: 10, position: "insideStartTop" } });
      hitSummaries.push(`🟢${tm}入绿吸区`);
    }
    if (holdActiveAtTm && !hitSellHalf && split25Px > 0 && p >= split25Px) {
      hitSellHalf = true;
      hitMarks.push({ coord: [tm, p], value: "卖半", itemStyle: { color: "#f59e0b" }, label: { show: true, formatter: "卖半", color: "#0f172a", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#facc15", padding: [2, 4], borderRadius: 4, position: "top" } });
      hitLines.push({ yAxis: split25Px, lineStyle: { color: "rgba(250,204,21,0.55)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `卖半 ${split25Px.toFixed(2)}`, color: "#facc15", fontSize: 10, position: "insideStartTop" } });
      hitSummaries.push(`🟡${tm}达卖半`);
    }
    if (holdActiveAtTm && !hitSellHi && sellHiPx > 0 && p >= sellHiPx) {
      hitSellHi = true;
      hitMarks.push({ coord: [tm, p], value: "锁利", itemStyle: { color: "#f97316" }, label: { show: true, formatter: "锁利", color: "#fff", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#ea580c", padding: [2, 4], borderRadius: 4, position: "top" } });
      hitLines.push({ yAxis: sellHiPx, lineStyle: { color: "rgba(249,115,22,0.65)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `锁利 ${sellHiPx.toFixed(2)}`, color: "#fb923c", fontSize: 10, position: "insideStartTop" } });
      hitSummaries.push(`🟠${tm}达锁利`);
    }
  }
  const fs = isZoomed ? 11 : 9.5;
  const grid = isZoomed ? { left: 50, right: 48, top: 20, bottom: 26 } : { left: 42, right: 40, top: 12, bottom: 18 };
  const option = {
    backgroundColor: "#0b0e14", animation: false, grid,
    tooltip: isZoomed ? {
      trigger: "axis", confine: true, axisPointer: { type: "cross" },
      formatter: (params) => {
        if (!Array.isArray(params) || !params.length) return "";
        const tm = params[0].axisValue || "";
        const pObj = params.find(x => x.seriesName === "分时价"), aObj = params.find(x => x.seriesName === "均价");
        const px = pObj && pObj.value != null ? Number(pObj.value) : null, av = aObj && aObj.value != null ? Number(aObj.value) : null;
        if (px == null) return `时间：${esc(tm)}（无成交）`;
        const pct = preC > 0 ? ((px - preC) / preC * 100.0) : 0;
        return `<div style="font-weight:700;margin-bottom:3px;">分时：${esc(tm)}</div><div>现价：<b style="color:${pct >= 0 ? '#f87171' : '#4ade80'};">${px.toFixed(2)} (${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%)</b></div>` + (av != null ? `<div>均价：<b>${av.toFixed(2)}</b></div>` : "") + `<div>昨收基准：<b>${preC.toFixed(2)}</b></div>`;
      }
    } : { show: false },
    xAxis: { type: "category", data: fsData.times, boundaryGap: false, axisLabel: { color: "#94a3b8", fontSize: fs, interval: (idx, val) => (val === "09:30" || val === "10:30" || val === "11:30" || val === "14:00" || val === "15:00") } },
    yAxis: [
      { type: "value", min: yMin, max: yMax, splitNumber: 4, splitLine: { lineStyle: { color: "#161e2e" } }, axisLabel: { color: (v) => (Number(v) > preC + 0.001 ? "#f87171" : (Number(v) < preC - 0.001 ? "#4ade80" : "#cbd5e1")), fontSize: fs, formatter: (v) => Number(v).toFixed(2) } },
      { type: "value", min: yMin, max: yMax, splitNumber: 4, splitLine: { show: false }, axisLabel: { color: (v) => (Number(v) > preC + 0.001 ? "#f87171" : (Number(v) < preC - 0.001 ? "#4ade80" : "#cbd5e1")), fontSize: fs, formatter: (v) => preC > 0 ? `${((Number(v) - preC) / preC * 100).toFixed(1)}%` : "" } }
    ],
    series: [
      { name: "分时价", type: "line", z: 5, data: fsData.prices, showSymbol: false, connectNulls: false, lineStyle: { width: isZoomed ? 2.2 : 1.9, color: lineCol }, markLine: { silent: true, symbol: "none", data: hitLines }, markPoint: hitMarks.length ? { symbol: "circle", symbolSize: isZoomed ? 7 : 5, data: hitMarks } : undefined },
      { name: "均价", type: "line", z: 4, data: fsData.avgs, showSymbol: false, connectNulls: false, lineStyle: { width: isZoomed ? 1.5 : 1.3, color: "#facc15" } }
    ]
  };
  return { option, hitSummaries };
}

function renderModalIntraday(rec, z, fsData) {
  if (INTRADAY_CHART_INST) { try { INTRADAY_CHART_INST.dispose(); } catch (_) {} INTRADAY_CHART_INST = null; }
  const wrap = document.getElementById("csIntradayWrap");
  if (!wrap) return;
  if (!fsData) { wrap.innerHTML = `<div class="intraday-box" style="padding:14px;text-align:center;color:#94a3b8;font-size:12px;">暂无当日分时数据（点上方「🔄 刷新」重试）</div>`; return; }
  const built = buildIntradayChartOption(rec, fsData, z, false);
  const lastPct = fsData.preClose > 0 ? ((fsData.lastPx - fsData.preClose) / fsData.preClose * 100.0) : 0;
  const above = fsData.lastPx >= fsData.preClose;
  const pills = [
    `<span class="fs-tag ${above ? 'up' : 'dn'}">${above ? "水上红" : "水下绿"} ${lastPct >= 0 ? "+" : ""}${lastPct.toFixed(2)}%</span>`,
    `<span>昨收 ${fsData.preClose.toFixed(2)} ｜ 均价 ${fsData.lastAvg ? fsData.lastAvg.toFixed(2) : "-"}</span>`,
    ...(built.hitSummaries.length ? built.hitSummaries.map(x => `<span class="fs-tag hit">${esc(x)}</span>`) : [])
  ];
  wrap.innerHTML = `<div class="intraday-box" id="paneBoxFS"><div class="pane-hd-row"><div class="pane-txt" style="color:#f8fafc;"><b>📈 当日实时分时</b>（${esc(fsData.date || "")} ${esc(fsData.lastTime || "")} · 水上红 / 水下绿 / 黄线均价）</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="chIntraday" class="c-intraday"></div><div class="fs-status-pills">${pills.join("")}</div></div>`;
  if (typeof echarts !== "undefined") { INTRADAY_CHART_INST = echarts.init(document.getElementById("chIntraday")); INTRADAY_CHART_INST.setOption(built.option); }
  bindSmartTap(document.getElementById("paneBoxFS"), () => openChartZoom("fs"));
}

function getRecById(id) {
  return (FWD.records || []).find(r => r.id === id) || null;
}

function renderHeaderAndKpis() {
  const m = FWD.meta || {};
  const st = FWD.summary || {};
  document.getElementById("metaLine").textContent =
    `最后更新：${m.updated_at || "--"} ｜ 最新交易日：${m.trade_date || "--"} ｜ 追踪总数：${m.total_records || 0} 只（持仓 ${st.hold_cnt || 0} / ≥90分 ${st.top90_cnt || 0}）`;

  const x8Real = st.x8_real_all || { cnt: 0, win: 0, avg: 0 };
  const x10Real = st.x10_real_all || { cnt: 0, win: 0, avg: 0 };
  const x7Real = st.x7_real_all || { cnt: 0, win: 0, avg: 0 };
  const x10r = st.x10_real_r20 || st.x8_real_r20 || { cnt: 0, win: 0, avg: 0 };
  const holdPnlTxt = st.hold_avg_pnl != null ? `${st.hold_avg_pnl >= 0 ? "+" : ""}${st.hold_avg_pnl.toFixed(2)}%` : "--";
  const holdCls = st.hold_avg_pnl > 0 ? "up" : (st.hold_avg_pnl < 0 ? "down" : "");
  document.getElementById("kpiBar").innerHTML = `
    <div class="kpi">
      <div class="k">💼 实盘持仓 / 已平仓交割</div>
      <div class="v">${st.hold_cnt || 0} 持 <span class="${holdCls}" style="font-size:14px;">${holdPnlTxt}</span></div>
      <div class="s">已平 ${(st.ledger_stat && st.ledger_stat.cnt) || 0} 笔 · 胜率 ${(st.ledger_stat && st.ledger_stat.cnt) ? st.ledger_stat.win_rate + "%" : "-"} · 均 ${(st.ledger_stat && st.ledger_stat.cnt) ? ((st.ledger_stat.avg_net >= 0 ? "+" : "") + st.ledger_stat.avg_net + "%") : "-"}</div>
    </div>
    <div class="kpi">
      <div class="k">🏆 老王验资≥90分 / 成交质量</div>
      <div class="v">${st.top90_cnt || 0} 笔 <span style="font-size:14px;color:#38bdf8;">吸成${st.fill_rate || 0}%</span></div>
      <div class="s">已结案 ${st.settled_cnt || 0} 笔 ｜ ⚠️飞刀 ${st.knife_cnt || 0} · ⚡秒过 ${st.flash_cnt || 0}</div>
    </div>
    <div class="kpi">
      <div class="k">👑 主力卖10(-4.5%防针·含${st.slip_pct || 0.25}%滑点)</div>
      <div class="v">${x10Real.cnt ? fmtPct(x10Real.avg) : '<span class="muted">待成交</span>'}</div>
      <div class="s">实盘胜率 ${x10Real.cnt ? x10Real.win + "%" : "-"} ｜ 近20笔 ${x10r.cnt ? (x10r.avg >= 0 ? "+" : "") + x10r.avg + "%" : "积累中"}</div>
    </div>
    <div class="kpi">
      <div class="k">🎯 高胜率卖7(+3%卖半) vs 卖8</div>
      <div class="v">${x7Real.cnt ? fmtPct(x7Real.avg) : '<span class="muted">待成交</span>'}</div>
      <div class="s">卖7胜率 ${x7Real.cnt ? x7Real.win + "%" : "-"} ｜ 卖8实盘均 ${x8Real.cnt ? (x8Real.avg >= 0 ? "+" : "") + x8Real.avg + "%" : "-"} (${x8Real.cnt ? x8Real.win + "%" : "-"})</div>
    </div>
  `;

  // 实盘已平仓交割单渲染
  const ldg = Array.isArray(FWD.ledger) ? FWD.ledger : [];
  const ls = st.ledger_stat || { cnt: 0, win_cnt: 0, win_rate: 0, avg_net: 0, sum_net: 0 };
  const lHint = document.getElementById("ledgerHint");
  const lBody = document.getElementById("ledgerTbody");
  if (lHint && lBody) {
    if (ldg.length) {
      lHint.innerHTML = `共 <b>${ls.cnt}</b> 笔 ｜ 胜率 <b>${ls.win_rate}%</b> (${ls.win_cnt}/${ls.cnt}) ｜ 实盘均益 ${fmtPct(ls.avg_net)} ｜ 累计 ${fmtPct(ls.sum_net)}`;
      lBody.innerHTML = ldg.map(t => `<tr>
        <td><div>${esc(t.sell_date || "-")}</div><div style="font-size:10.5px;color:#94a3b8;">买 ${esc(t.buy_date || "-")}</div></td>
        <td class="left"><b>${esc(t.name || t.code)}</b> <span class="muted">${esc(t.code)}</span></td>
        <td>${Number(t.buy_price || 0).toFixed(2)} → <b>${Number(t.sell_price || 0).toFixed(2)}</b></td>
        <td>${t.hold_days != null ? t.hold_days + "天" : "-"}</td>
        <td><b>${fmtPct(t.net_pct)}</b></td>
        <td class="left" style="white-space:normal;max-width:240px;">${esc(t.note || "-")}</td>
      </tr>`).join("");
    } else {
      lHint.textContent = "在首页点「持仓」填写卖出价平仓后，会自动归档到这里统计真实胜率与盈亏";
      lBody.innerHTML = `<tr><td colspan="6" class="muted" style="padding:16px;">暂无实盘平仓交割记录（卖出股票时在首页「💼持仓」弹窗里填卖出价并点「确认卖出并记入统计」即可记录）</td></tr>`;
    }
  }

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
      <td>${(g.x10r && g.x10r.cnt) ? `${fmtPct(g.x10r.avg)} (${g.x10r.win}%)` : (g.x8.cnt ? `${fmtPct(g.x8.avg)} (${g.x8.win}%)` : '<span class="muted">待成交</span>')}</td>
      <td>${(g.x7r && g.x7r.cnt) ? `${fmtPct(g.x7r.avg)} (${g.x7r.win}%)` : (g.x6.cnt ? `${fmtPct(g.x6.avg)} (${g.x6.win}%)` : '<span class="muted">待成交</span>')}</td>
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
    const halfTag = (isH && Number(r.hold_half_sell_px || 0) > 0 && Number(r.eff_breakeven || 0) > 0)
      ? `<div style="font-size:10.2px;color:#4ade80;font-weight:700;">🛡️已卖半·保本${Number(r.eff_breakeven).toFixed(2)}</div>`
      : "";
    const entryLbl = (isH && r.hold_cost ? `成本 ${Number(r.hold_cost).toFixed(2)}` : `入 ${Number(r.entry || 0).toFixed(2)}`) + halfTag;
    const maxMinHtml = (r.max_up_3d != null || r.max_dn_3d != null)
      ? `${fmtPct(r.max_up_3d)} / ${fmtPct(r.max_dn_3d)}`
      : `<span class="muted">待次日</span>`;
    const qTag = r.v156_fill_quality ? `<div style="font-size:10px;color:#94a3b8;">${esc(r.v156_fill_quality)}</div>` : "";
    const dipHtml = r.v156_dip_filled === true
      ? `<div>👑卖10 ${fmtPct(r.v157_ret_x10_real != null ? r.v157_ret_x10_real : r.v156_ret_x8_real)} · 🎯卖7 ${fmtPct(r.v157_ret_x7_real != null ? r.v157_ret_x7_real : r.v156_ret_x6)}</div><div style="font-size:10.5px;color:#94a3b8;">卖8实 ${fmtPct(r.v156_ret_x8_real != null ? r.v156_ret_x8_real : r.v156_ret_x8)} / 理论8 ${fmtPct(r.v156_ret_x8)}</div>${qTag}`
      : `<span class="muted">${esc(r.v156_dip_tag || "待次日开盘")}</span>`;
    let stBadge = `<span class="pill new">今日入池·待次日</span>`;
    if (isH) stBadge = `<span class="pill hold">持仓追踪中</span>`;
    else if (r.status === "settled_3d") stBadge = `<span class="pill done">已满T+3结案</span>`;
    else if (r.tracked_days > 0) stBadge = `<span class="pill run">追踪第${r.tracked_days}/4日</span>`;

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
  const stopLine = Number(dipPx > 0 ? Math.round(dipPx * 0.955 * 100) / 100 : (z0.stop_line || 0));
  const buyLo = Number(z0.buy_lo || Math.round(Math.max(stopLine * 1.008, dipPx * 0.992) * 100) / 100);
  const buyHi = Number(z0.buy_hi || Math.round(Math.max(buyLo * 1.006, dipPx * 1.006) * 100) / 100);
  const sellLo = Number(z0.sell_lo || Math.round(dipPx * 1.035 * 100) / 100);
  const sellHi = Number(z0.sell_hi || Math.round(dipPx * 1.060 * 100) / 100);
  const split25 = Math.round(dipPx * 1.030 * 100) / 100;
  let zoneLoc = "in-hold", zoneLocTxt = "📍蓝区持股/等绿盘";
  if (px > 0) {
    if (px < stopLine) { zoneLoc = "in-stop"; zoneLocTxt = "📍已破红线止损"; }
    else if (px <= buyHi) { zoneLoc = "in-buy"; zoneLocTxt = "📍已入-1.5%绿买区"; }
    else if (px >= sellLo) { zoneLoc = "in-sell"; zoneLocTxt = "📍入橙区移动锁利"; }
  }
  return { dip_px: dipPx, stop_line: stopLine, buy_lo: buyLo, buy_hi: buyHi, sell_lo: sellLo, sell_hi: sellHi, split25_px: split25, zoneLoc, zoneLocTxt };
}

function getLatestLineVal(arr) {
  if (!Array.isArray(arr) || !arr.length) return null;
  for (let i = arr.length - 1; i >= 0; i--) {
    const v = arr[i];
    if (v !== null && v !== undefined && !isNaN(Number(v)) && Number(v) > 0) return Number(v);
  }
  return null;
}

function getStockMaContext(code) {
  const ch = CHARTS_CACHE && CHARTS_CACHE[String(code || "").trim()];
  if (!ch) return { life: null, brk: null, bbi: null, ma5: null, ma60: null, aboveBbi: null };
  const n = Array.isArray(ch.dates) ? ch.dates.length : 0;
  const lastLife = (n > 0 && ch.life && ch.life[n - 1] != null) ? Number(ch.life[n - 1]) : null;
  const lastBrk = (n > 0 && ch.brk_line && ch.brk_line[n - 1] != null) ? Number(ch.brk_line[n - 1]) : null;
  const bbi = lastLife || lastBrk || getLatestLineVal(ch.life) || getLatestLineVal(ch.brk_line);
  const ma5 = getLatestLineVal(ch.ma5);
  const ma60 = getLatestLineVal(ch.ma60);
  const aboveBbi = lastLife != null ? true : (lastBrk != null ? false : null);
  return { life: lastLife, brk: lastBrk, bbi, ma5, ma60, aboveBbi };
}

function buildModalRulerHtml(s, z, rec) {
  const price = Number(s.price || 0);
  const isHold = Boolean(rec && (rec.is_hold || rec.track_kind === "HOLD"));
  const holdCost = Number((rec && rec.hold_cost) || s.hold_cost || 0);
  if (isHold && holdCost > 0 && price > 0) {
    const stop45 = Math.round(holdCost * 0.955 * 100) / 100;
    const bePx = Math.round(Number((rec && rec.eff_breakeven) || (holdCost * 1.002)) * 100) / 100;
    const split30 = Math.round(holdCost * 1.030 * 100) / 100;
    const lock5 = Math.round(holdCost * 1.050 * 100) / 100;
    const sellHi = Math.round(holdCost * 1.060 * 100) / 100;
    const vals = [price, stop45, bePx, split30, sellHi];
    const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
    const span = Math.max(rawMax - rawMin, price * 0.05);
    const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
    const toPct = (v) => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));
    const xStop = toPct(stop45), xBe = toPct(bePx), xSp = toPct(split30), xHi = toPct(sellHi), xCur = toPct(price);
    const curStage = price < stop45 ? "🚨已破-4.5%止损" : (price >= sellHi ? "🔥已达+6%移动锁利" : (price >= split30 ? "🎯已达+3%卖半区" : (price >= bePx ? "🛡️保本线之上" : "🔵成本区守防针损")));
    return `
      <div class="ruler-card" style="padding:8px 10px;margin-bottom:9px;">
        <div class="ruler-hd" style="margin-bottom:4px;">
          <span>💼 持仓成本防守尺（成本 ${holdCost.toFixed(2)} · 现价 ${price.toFixed(2)}）</span>
          <span class="ruler-stage">${esc(curStage)}</span>
        </div>
        <div class="ruler-wrap" style="padding:18px 4px 4px 4px;">
          <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
          <div class="ruler-track">
            <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.72);border-radius:999px 0 0 999px;"></div>
            <div class="ruler-seg" style="left:${xStop}%;width:${Math.max(2, xBe - xStop)}%;background:rgba(59,130,246,0.5);"></div>
            <div class="ruler-seg" style="left:${xBe}%;width:${Math.max(2, xSp - xBe)}%;background:rgba(34,197,94,0.65);"></div>
            <div class="ruler-seg" style="left:${xSp}%;width:${Math.max(2, xHi - xSp)}%;background:rgba(249,115,22,0.82);"></div>
            <div class="ruler-seg" style="left:${xHi}%;width:${Math.max(0, 100 - xHi)}%;background:rgba(56,189,248,0.55);border-radius:0 999px 999px 0;"></div>
            <div class="ruler-dot" style="left:${xCur}%;"></div>
          </div>
        </div>
        <div class="ruler-labels" style="margin-top:6px;">
          <div class="rl-item ${price < stop45 ? 'active-zone' : ''}"><div class="k">🔴 防针止损(-4.5%)</div><div class="v b-bad">&lt; ${stop45.toFixed(2)}</div></div>
          <div class="rl-item ${(price >= stop45 && price < split30) ? 'active-zone' : ''}"><div class="k">${rec && rec.eff_breakeven ? "🛡️ 剩半保本" : "🛡️ 卖10保本"}</div><div class="v b-hi">${bePx.toFixed(2)}</div></div>
          <div class="rl-item ${(price >= split30 && price < sellHi) ? 'active-zone' : ''}"><div class="k">🎯 卖7半(+3%)</div><div class="v b-good">${split30.toFixed(2)}</div></div>
          <div class="rl-item ${price >= sellHi ? 'active-zone' : ''}"><div class="k">👑 卖10锁(+5%)</div><div class="v b-warn">${lock5.toFixed(2)}</div></div>
        </div>
      </div>
    `;
  }
  if (!(price > 0) || !(z.stop_line > 0) || !(z.sell_hi > 0)) return "";
  const isTomPlan = (!isHold && rec && rec.status === "today_new");
  const canBuyNow = isAllowedToBuyTodayFwd(rec, z);
  const vals = [price, z.stop_line, z.buy_lo, z.buy_hi, z.sell_lo, z.sell_hi];
  const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
  const span = Math.max(rawMax - rawMin, price * 0.05);
  const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
  const toPct = (v) => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));
  const xStop = toPct(z.stop_line), xBuyLo = toPct(z.buy_lo), xBuyHi = toPct(z.buy_hi), xSellLo = toPct(z.sell_lo), xSellHi = toPct(z.sell_hi), xCur = toPct(price);
  const hdTitle = isTomPlan
    ? `📋 明日低吸预案参考（今日不买 · 明早开盘生效）`
    : `📏 V15.8 买卖区间位置（黄点=现价 ${price.toFixed(2)}）`;
  const stageTxt = isTomPlan ? "📅 今日仅预览·明早生效" : z.zoneLocTxt;
  const buyActiveCls = (!isTomPlan && canBuyNow && z.zoneLoc === "in-buy") ? "active-zone" : "";
  const stopActiveCls = (!isTomPlan && z.zoneLoc === "in-stop") ? "active-zone" : "";
  const holdActiveCls = (!isTomPlan && z.zoneLoc === "in-hold") ? "active-zone" : "";
  const sellActiveCls = (!isTomPlan && z.zoneLoc === "in-sell") ? "active-zone" : "";
  return `
    <div class="ruler-card" style="padding:8px 10px;margin-bottom:9px;">
      <div class="ruler-hd" style="margin-bottom:4px;">
        <span>${hdTitle}</span>
        <span class="ruler-stage">${esc(stageTxt)}</span>
      </div>
      <div class="ruler-wrap" style="padding:18px 4px 4px 4px;">
        <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
        <div class="ruler-track">
          <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.68);border-radius:999px 0 0 999px;"></div>
          <div class="ruler-seg" style="left:${xBuyLo}%;width:${Math.max(2, xBuyHi - xBuyLo)}%;background:${isTomPlan ? 'rgba(34,197,94,0.35)' : 'rgba(34,197,94,0.82)'};"></div>
          <div class="ruler-seg" style="left:${xBuyHi}%;width:${Math.max(0, xSellLo - xBuyHi)}%;background:rgba(59,130,246,0.45);"></div>
          <div class="ruler-seg" style="left:${xSellLo}%;width:${Math.max(2, xSellHi - xSellLo)}%;background:rgba(249,115,22,0.82);"></div>
          <div class="ruler-seg" style="left:${xSellHi}%;width:${Math.max(0, 100 - xSellHi)}%;background:rgba(56,189,248,0.45);border-radius:0 999px 999px 0;"></div>
          <div class="ruler-dot" style="left:${xCur}%;"></div>
        </div>
      </div>
      <div class="ruler-labels" style="margin-top:6px;">
        <div class="rl-item ${stopActiveCls}">
          <div class="k">${isTomPlan ? "🔴 明日防针损" : "🔴 防针损(-4.5%)"}</div><div class="v b-bad">&lt; ${z.stop_line.toFixed(2)}</div>
        </div>
        <div class="rl-item ${buyActiveCls}">
          <div class="k">${isTomPlan ? "📋 明日绿吸参考" : "🟢 今日低吸(-1.5%)"}</div><div class="v b-good">${z.dip_px.toFixed(2)}</div>
        </div>
        <div class="rl-item ${holdActiveCls}">
          <div class="k">🎯 卖7半(+3%)</div><div class="v b-hi">${z.split25_px.toFixed(2)}</div>
        </div>
        <div class="rl-item ${sellActiveCls}">
          <div class="k">👑 卖10锁(+6%)</div><div class="v b-warn">${z.sell_hi.toFixed(2)}</div>
        </div>
      </div>
    </div>
  `;
}

function buildModalDiagCardHtml(rec, s, z) {
  const code = String(rec.code || "").trim();
  const rankSc = Number(rec.score || s.rank_score || 0);
  const scoreCls = rankSc >= 78 ? "hi" : (rankSc >= 58 ? "mid" : "low");
  const isHold = Boolean(rec.is_hold || rec.track_kind === "HOLD");
  const price = Number(rec.price_now || s.price || 0);
  const chg = Number(rec.chg_now || s.change_pct || 0);
  const ma = getStockMaContext(code);
  const winner = s.winner != null ? Number(s.winner) : null;
  const scr = s.scr != null ? Number(s.scr) : null;
  const bs = s.bot_support != null ? Number(s.bot_support) : null;
  const lights = s.lights != null ? Number(s.lights) : null;
  const redTags = Array.isArray(s.bad_red_tags) ? s.bad_red_tags : [];

  const mpW = parseToWan(rec.lw_mingpan ?? s.lw_mingpan), apW = parseToWan(rec.lw_anpan ?? s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0, ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0, tot = mp + ap;
  const lwTrap = hasLw && mp > 0 && ap < 0;
  const lwBothIn = hasLw && mp > 0 && ap > 0;
  const lwHiddenIn = hasLw && ap > 0 && mp <= 0 && (tot >= 0 || ap >= Math.abs(mp) * 0.55);
  const lwBadOut = hasLw && !lwTrap && !lwBothIn && !lwHiddenIn && tot < 0;

  // 1) 现状大白话
  const tParts = [];
  if (ma.bbi != null && price > 0) {
    if (price < ma.bbi * 0.998) {
      const gap = ((ma.bbi - price) / price * 100).toFixed(1);
      tParts.push(`现价 <b>${price.toFixed(2)}</b> 压在生命线(<b>${ma.bbi.toFixed(2)}</b>，高出+${gap}%)下方${ma.ma60 && price < ma.ma60 ? `，上方60日线(${ma.ma60.toFixed(2)})也有压制` : ""}`);
    } else {
      tParts.push(`现价 <b>${price.toFixed(2)}</b> 站稳生命线(<b>${ma.bbi.toFixed(2)}</b>)上方${ma.ma60 ? (price >= ma.ma60 ? `，60日线(${ma.ma60.toFixed(2)})在脚下托着` : `，上方60日线(${ma.ma60.toFixed(2)})是压力`) : ""}`);
    }
  } else {
    tParts.push(`入池日 <b>${esc(rec.date)}</b>（${esc(rec.hit_summary || rec.pool_type)}），现价 <b>${price.toFixed(2)}</b> (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)`);
  }
  if (rec.max_up_3d != null) {
    tParts.push(`入池后 3 日最高冲到 ${fmtPct(rec.max_up_3d)}、最大回撤 ${fmtPct(rec.max_dn_3d)}`);
  }
  if (winner != null && winner <= 25) tParts.push(`套牢盘偏重（仅 <b>${Math.round(winner)}%</b> 人赚钱）`);
  else if (scr != null && scr <= 15) tParts.push(`筹码集中锁仓（筹峰 ${scr}${bs != null ? `，底峰 ${Math.round(bs)}%` : ""}）`);
  if (lights != null && lights <= 3) tParts.push(`6灯仅亮 <b>${lights}</b> 盏`);
  const lineTrend = tParts.join("；") + "。";

  // 2) 资金与追踪实绩大白话
  const mParts = [];
  if (lwBothIn) mParts.push(`老王明盘 <b>${fmtWanPlain(mp)}</b>、暗盘 <b>${fmtWanPlain(ap)}</b>，主力明暗双流入`);
  else if (lwHiddenIn) mParts.push(`老王明盘 ${fmtWanPlain(mp)} 洗盘、暗盘 <b>${fmtWanPlain(ap)}</b> 承接吸筹`);
  else if (lwTrap) mParts.push(`<b class="b-bad">⚠️ 老王明拉暗砸！明盘 ${fmtWanPlain(mp)} 诱多、暗盘 ${fmtWanPlain(ap)} 出货</b>`);
  else if (lwBadOut) mParts.push(`老王资金净流出 <b>${fmtWanPlain(tot)}</b>（明 ${fmtWanPlain(mp)} / 暗 ${fmtWanPlain(ap)}）`);
  else mParts.push(`老王明暗盘尚未更新（买前先回首页补验一眼）`);
  if (rec.v156_dip_filled === true) {
    mParts.push(`次日已触发 -1.5% 低吸（实吸 ${rec.v156_dip_entry_real || rec.v156_dip_entry}）：👑卖10 ${fmtPct(rec.v157_ret_x10_real ?? rec.v156_ret_x8_real)} / 🎯卖7 ${fmtPct(rec.v157_ret_x7_real ?? rec.v156_ret_x6)}`);
  } else if (!isHold && rec.v156_dip_tag) {
    mParts.push(`低吸追踪：${esc(rec.v156_dip_tag)}`);
  }
  if (redTags.length) mParts.push(`<b class="b-bad">盘面已亮逃顶红牌【${esc(redTags.join("/"))}】</b>`);
  const lineMoney = mParts.join("；") + "。";

  // 3) 裁决与怎么办
  let cardCls = "warn", verdictTitle = "", actionText = "", showRuler = false, priceChipsHtml = "";
  if (isHold) {
    showRuler = true;
    const hc = Number(rec.hold_cost || 0);
    const pnl = Number(rec.cum_ret_now || 0);
    const stop45 = hc * 0.955, bePx = Number(rec.eff_breakeven || (hc * 1.002)), split30 = hc * 1.030, lock5 = hc * 1.050;
    priceChipsHtml = hc > 0 ? `
      <div class="ht-price-row">
        <div class="ht-px-chip"><div class="k">🔴 防针止损(-4.5%)</div><div class="v b-bad">${stop45.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">${rec.eff_breakeven ? "🛡️ 剩半保本" : "🛡️ 卖10保本"}</div><div class="v b-hi">${bePx.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">🎯 卖7半(+3%)</div><div class="v b-good">${split30.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">👑 卖10锁(+5%)</div><div class="v b-warn">${lock5.toFixed(2)}</div></div>
      </div>` : "";
    if (pnl <= -4.5 || s.has_fatal_risk || redTags.length > 0) {
      cardCls = "stop";
      verdictTitle = `🚨 持仓亮红灯 · 别扛了，优先撤（${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%）`;
      actionText = `持仓成本 ${hc.toFixed(2)}，已破 -4.5% 防针红线(${stop45.toFixed(2)})或亮出逃顶红牌，反抽无力直接清仓保本金。`;
    } else if (pnl >= 6.0) {
      cardCls = "buy";
      verdictTitle = `🔥 持仓吃大肉 · 卖10移动锁利（+${pnl.toFixed(1)}%）`;
      actionText = `下方移动锁利线已抬到 <b class="b-warn">${lock5.toFixed(2)}</b>(+5%)，不破继续拿到 T+3，跌破果断落袋别吐回去。`;
    } else {
      cardCls = "buy";
      verdictTitle = `💼 持仓正常 · 守好止损拿着（${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%）`;
      actionText = `死守 -4.5% 防针线 <b class="b-bad">${stop45.toFixed(2)}</b>；冲过 +2.5% 抬保本到 ${bePx.toFixed(2)} 拿到 T+3；想求稳冲到 <b class="b-good">${split30.toFixed(2)}</b>(+3%) 可先卖一半(卖7)。`;
    }
  } else {
    const isGood = !lwTrap && !s.has_fatal_risk && redTags.length === 0 && price >= z.stop_line;
    cardCls = isGood ? "buy" : "stop";
    showRuler = isGood;
    if (isGood) {
      const isTodayNew = (rec.status === "today_new");
      verdictTitle = isTodayNew
        ? `📋 今日新入池≥90分（${rankSc}分）· 今天不买，明早等低吸`
        : (z.zoneLoc === "in-buy"
          ? `🟢 今日可买（${rankSc}分）· 已踩进 -1.5% 绿买区！`
          : `🎯 今日可盯低吸（${rankSc}分）· 等回踩 ${z.dip_px.toFixed(2)} 再吸`);
      actionText = isTodayNew
        ? `今天刚入池严禁尾盘追高！明早开盘在 <b>-3%~+1%</b> 内回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b> 后缩量拐头再吃卖一；买后守 -4.5% 防针损 <b class="b-bad">${z.stop_line.toFixed(2)}</b>。`
        : `严禁红盘追高！回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b>(-1.5%) 后看分时3分钟止跌缩量再吃卖一；买后守 -4.5% 防针损 <b class="b-bad">${z.stop_line.toFixed(2)}</b>，卖10拿到 T+3 / 卖7冲 ${z.split25_px.toFixed(2)} 卖半。`;
      priceChipsHtml = `
        <div class="ht-price-row">
          <div class="ht-px-chip"><div class="k">${isTodayNew ? "📋 明日绿吸参考" : "🟢 今日绿吸(-1.5%)"}</div><div class="v b-good">${z.dip_px.toFixed(2)}</div></div>
          <div class="ht-px-chip"><div class="k">🔴 防针止损(-4.5%)</div><div class="v b-bad">${z.stop_line.toFixed(2)}</div></div>
          <div class="ht-px-chip"><div class="k">🎯 卖7半(+3%)</div><div class="v b-hi">${z.split25_px.toFixed(2)}</div></div>
          <div class="ht-px-chip"><div class="k">👑 卖10锁(+6%)</div><div class="v b-warn">${z.sell_hi.toFixed(2)}</div></div>
        </div>`;
    } else {
      verdictTitle = `🔴 追踪预警 · 走势走弱或触发风控`;
      actionText = `已经破位、出现逃顶红牌或老王诱多，空仓直接放弃别接飞刀；若已有持仓破 <b class="b-bad">${z.stop_line.toFixed(2)}</b> 立刻离场。`;
    }
  }

  const pills = [];
  if (lwBothIn) pills.push(`<span class="ht-tag good">💰 老王双入</span>`);
  else if (lwHiddenIn) pills.push(`<span class="ht-tag good">💰 暗盘吸筹</span>`);
  else if (lwTrap) pills.push(`<span class="ht-tag bad">⚠️ 诱多出货</span>`);
  if (redTags.length) pills.push(`<span class="ht-tag bad">🚨 红牌[${esc(redTags.join("/"))}]</span>`);
  if (s.is_loss) pills.push(`<span class="ht-tag warn">⚠️ 业绩亏损</span>`);

  const p = (s && s.profile) || (getProfCache()[code] && getProfCache()[code].val) || null;
  const indStr = (p && p.ind) || rec.industry || s.real_industry || "主板";
  const topCon = (p && Array.isArray(p.concepts)) ? p.concepts.slice(0, 3).join(" · ") : "";

  return `
    <div class="ht-card ${cardCls}">
      <div class="ht-top">
        <div class="ht-score ${isHold ? ((Number(rec.cum_ret_now || 0) >= 0) ? 'pnl-up' : 'pnl-dn') : scoreCls}"><div class="n">${isHold ? ((Number(rec.cum_ret_now || 0) >= 0 ? "+" : "") + Number(rec.cum_ret_now || 0).toFixed(1) + "%") : rankSc}</div><div class="l">${isHold ? "持仓盈亏" : "入池分"}</div></div>
        <div class="ht-head-main">
          <div class="ht-verdict">${verdictTitle}</div>
          <div class="ht-meta-row" id="csProfileBar_${esc(code)}">
            <span class="prof-ind-chip">${esc(indStr)}</span>
            ${topCon ? `<span>${esc(topCon)}</span>` : ""}
            <button type="button" class="prof-more-btn" data-html2canvas-ignore="true" onclick="openProfileModal('${esc(code)}')">📖 概念/简介 ▸</button>
          </div>
        </div>
      </div>
      <div class="ht-lines">
        <div class="ht-line"><span class="ht-lbl">现状</span>${lineTrend}</div>
        <div class="ht-line"><span class="ht-lbl money">资金</span>${lineMoney}</div>
        <div class="ht-line act ${cardCls}"><span class="ht-lbl todo">怎么办</span>${actionText}</div>
      </div>
      ${priceChipsHtml}
      ${pills.length ? `<div class="ht-tags-row">${pills.join("")}</div>` : ""}
    </div>
    ${showRuler ? buildModalRulerHtml(s, z, rec) : ""}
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

function sliceChartData(d, keepN) {
  if (!d || !Array.isArray(d.dates) || d.dates.length <= keepN) return d;
  const off = d.dates.length - keepN;
  const sl = (arr) => Array.isArray(arr) ? arr.slice(off) : arr;
  const shiftMarks = (marks) => Array.isArray(marks)
    ? marks.filter(m => Array.isArray(m) && Number(m[0]) >= off).map(m => [Number(m[0]) - off, m[1], m[2], m[3], m[4]])
    : [];
  return {
    dates: sl(d.dates), ohlc: sl(d.ohlc), ma5: sl(d.ma5), life: sl(d.life), brk_line: sl(d.brk_line),
    ma60: sl(d.ma60), up_rail: sl(d.up_rail), dn_rail: sl(d.dn_rail), c1_marks: shiftMarks(d.c1_marks),
    c2_bars: sl(d.c2_bars), c2_ma: sl(d.c2_ma), c2_marks: shiftMarks(d.c2_marks),
    l_rows: Array.isArray(d.l_rows) ? d.l_rows.map(row => sl(row)) : d.l_rows,
    c4_pos: sl(d.c4_pos), c4_neg: sl(d.c4_neg), c4_er: sl(d.c4_er), squeeze: sl(d.squeeze),
  };
}

function buildSingleChartOption(chartKey, s, dRaw, isZoomed) {
  const d = isZoomed ? dRaw : sliceChartData(dRaw, 42);
  const fs = isZoomed ? 11 : 9.5, mfs = isZoomed ? 12 : 10;
  const grid = isZoomed ? { left: 48, right: 14, top: 18, bottom: 26 } : { left: 38, right: 8, top: 12, bottom: 18 };
  const fmtPx = (v) => (v === null || v === undefined || v === "-" || isNaN(Number(v))) ? "-" : Number(v).toFixed(2);
  if (chartKey === "c1") {
    const c1Series = [
      {
        name: "当日行情", type: "candlestick", z: 6, data: d.ohlc,
        barWidth: isZoomed ? "62%" : "68%", barMinWidth: isZoomed ? 4 : 3.5, barMaxWidth: isZoomed ? 14 : 9,
        itemStyle: { color: "#ff3b30", color0: "#00e676", borderColor: "#ff3b30", borderColor0: "#00e676", borderWidth: 1.1 },
        markPoint: { symbol: "circle", symbolSize: 1, z: 8, data: (d.c1_marks || []).map(m => ({ coord: [m[0], m[1]], value: m[2], label: { show: true, formatter: m[2], color: m[3], fontSize: mfs, fontWeight: "bold", position: m[4] === "low" ? "bottom" : "top" } })) }
      },
      { name: "5日线", type: "line", z: 2, data: d.ma5, showSymbol: false, lineStyle: { width: isZoomed ? 1.2 : 0.9, color: "rgba(255,255,255,0.72)" } },
      { name: "生命线", type: "line", z: 3, data: d.life, showSymbol: false, lineStyle: { width: isZoomed ? 2.0 : 1.5, color: "#ffd60a" } },
      { name: "破防线", type: "line", z: 3, data: d.brk_line, showSymbol: false, lineStyle: { width: 1.2, type: "dashed", color: "#00d966" } },
      { name: "60日线", type: "line", z: 2, data: d.ma60, showSymbol: false, lineStyle: { width: 1.1, type: "dotted", color: "#94a3b8" } },
    ];
    if (isZoomed) {
      c1Series.push(
        { name: "上轨", type: "line", z: 1, data: d.up_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "rgba(255,153,51,0.75)" } },
        { name: "下轨", type: "line", z: 1, data: d.dn_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "rgba(0,119,170,0.75)" } }
      );
    }
    return {
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: isZoomed ? {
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
      } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: c1Series
    };
  }
  if (chartKey === "c4") {
    const c4Series = [
      { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => p.data.lbl || "", color: "#ffd60a", fontSize: mfs, fontWeight: "bold" } },
      { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => p.data.lbl || "", color: "#00d966", fontSize: mfs, fontWeight: "bold" } },
      { name: "缩量压紧", type: "scatter", symbolSize: isZoomed ? 6 : 4.5, data: (d.squeeze || []).map((v, idx) => v ? [idx, 0] : null).filter(Boolean), itemStyle: { color: "#ffd60a" } }
    ];
    if (Array.isArray(d.c4_er) && d.c4_er.length) c4Series.push({ name: "趋势效率", type: "line", data: d.c4_er, showSymbol: false, smooth: true, lineStyle: { width: 1.8, color: "#a855f7" }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#334155", type: "dashed" }, data: [{ yAxis: 0 }] } });
    return { backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false }, xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } }, yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } }, series: c4Series };
  }
  if (chartKey === "c2") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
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

let H2C_PROMISE = null;
function loadHtml2Canvas() {
  if (window.html2canvas) return Promise.resolve(window.html2canvas);
  if (H2C_PROMISE) return H2C_PROMISE;
  const urls = [
    "https://registry.npmmirror.com/html2canvas/1.4.1/files/dist/html2canvas.min.js",
    "https://cdn.staticfile.net/html2canvas/1.4.1/html2canvas.min.js",
    "https://cdn.jsdelivr.net/npm/html2canvas@1.4.1/dist/html2canvas.min.js",
  ];
  H2C_PROMISE = new Promise((resolve, reject) => {
    let idx = 0;
    const tryNext = () => {
      if (window.html2canvas) return resolve(window.html2canvas);
      if (idx >= urls.length) { H2C_PROMISE = null; return reject(new Error("截图组件加载失败，请检查网络")); }
      const sc = document.createElement("script");
      sc.src = urls[idx++];
      sc.onload = () => window.html2canvas ? resolve(window.html2canvas) : tryNext();
      sc.onerror = tryNext;
      document.head.appendChild(sc);
    };
    tryNext();
  });
  return H2C_PROMISE;
}
function closeShotModal() { const el = document.getElementById("shotModal"); if (el) el.classList.remove("show"); }
async function captureDomScreenshot(targetEl, opts={}) {
  if (!targetEl) return;
  const btn = opts.btnId ? document.getElementById(opts.btnId) : null;
  const origTxt = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 生成中..."; }
  const scrollEl = opts.scrollEl || null;
  const prevScroll = scrollEl ? scrollEl.scrollTop : window.scrollY;
  try {
    const h2c = await loadHtml2Canvas();
    if (scrollEl) scrollEl.scrollTop = 0;
    else if (opts.resetWindowScroll) window.scrollTo(0, 0);
    targetEl.classList.add("capturing-shot");
    await new Promise(r => setTimeout(r, 90));
    const expandTbl = Boolean(opts.expandTable);
    let capW = targetEl.scrollWidth;
    if (expandTbl) {
      targetEl.querySelectorAll("table").forEach(tb => {
        if (tb.scrollWidth + 28 > capW) capW = tb.scrollWidth + 28;
      });
    }
    const canvas = await h2c(targetEl, {
      backgroundColor: opts.bgColor || "#090d16",
      scale: Math.min(window.devicePixelRatio || 2, 2),
      useCORS: true, allowTaint: true, logging: false,
      scrollX: 0, scrollY: 0,
      width: capW,
      height: opts.expandHeight ? Math.max(targetEl.scrollHeight, targetEl.offsetHeight) : targetEl.scrollHeight,
      windowWidth: Math.max(document.documentElement.clientWidth, capW + 24),
      windowHeight: Math.max(document.documentElement.clientHeight, targetEl.scrollHeight + 80),
      onclone: (clonedDoc) => {
        const cEl = targetEl.id ? clonedDoc.getElementById(targetEl.id) : null;
        if (cEl) {
          cEl.style.maxHeight = "none";
          cEl.style.overflow = "visible";
          if (expandTbl) {
            cEl.style.width = capW + "px";
            cEl.style.maxWidth = "none";
            cEl.querySelectorAll(".tbl-box").forEach(tb => { tb.style.overflow = "visible"; tb.style.width = "auto"; });
          }
        }
      }
    });
    const dataUrl = canvas.toDataURL("image/png");
    const fname = opts.fname || `V15.8追踪截图.png`;
    try { const a = document.createElement("a"); a.href = dataUrl; a.download = fname; document.body.appendChild(a); a.click(); a.remove(); } catch (_) {}
    const imgEl = document.getElementById("shotPreviewImg");
    const dlEl = document.getElementById("shotDownloadLink");
    if (imgEl) imgEl.src = dataUrl;
    if (dlEl) { dlEl.href = dataUrl; dlEl.download = fname; }
    document.getElementById("shotModal").classList.add("show");
  } catch (e) {
    alert("截图失败：" + ((e && e.message) || e));
  } finally {
    targetEl.classList.remove("capturing-shot");
    if (scrollEl) scrollEl.scrollTop = prevScroll;
    else if (opts.resetWindowScroll) window.scrollTo(0, prevScroll);
    if (btn) { btn.disabled = false; btn.textContent = origTxt; }
  }
}

async function captureForwardHomeScreenshot() {
  const dt = (FWD.meta && FWD.meta.trade_date) || "today";
  return captureDomScreenshot(document.getElementById("fwdHomeWrap"), {
    btnId: "btnFwdHomeShot",
    bgColor: "#070b14",
    expandTable: true,
    resetWindowScroll: true,
    fname: `V15.8前向追踪池_${CUR_FILTER}_${dt}.png`,
  });
}

async function captureRecScreenshot(recId) {
  const rec = getRecById(recId || OPEN_REC_ID);
  if (!rec) return;
  const safeNm = String(rec.name || rec.code).replace(/[\\/:*?"<>|\s]+/g, "");
  return captureDomScreenshot(document.getElementById("chartSheet"), {
    btnId: "btnModalShot",
    scrollEl: document.getElementById("chartModal"),
    bgColor: "#090d16",
    fname: `${safeNm}_${rec.code}_V15.8追踪_${rec.date || "today"}.png`,
  });
}

async function captureZoomScreenshot() {
  const rec = getRecById(OPEN_REC_ID);
  const safeNm = String((rec && rec.name) || "单图").replace(/[\\/:*?"<>|\s]+/g, "");
  return captureDomScreenshot(document.getElementById("chartZoomSheet"), {
    btnId: "btnZoomShot",
    bgColor: "#0b101b",
    fname: `${safeNm}_${ZOOM_OPEN_KEY || "chart"}_V15.8高清图.png`,
  });
}

async function captureProfileScreenshot(code) {
  const cStr = String(code || "").trim();
  const rec = (FWD.records || []).find(r => String(r.code).trim() === cStr);
  const safeNm = String((rec && rec.name) || cStr).replace(/[\\/:*?"<>|\s]+/g, "");
  return captureDomScreenshot(document.getElementById("profileSheet"), {
    btnId: "btnProfShot",
    scrollEl: document.getElementById("profileSheet"),
    bgColor: "#0d1424",
    expandHeight: true,
    fname: `${safeNm}_${cStr}_板块概念简介.png`,
  });
}

function disposeCharts() { ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch (_) {} }); ACTIVE_CHARTS = []; if (INTRADAY_CHART_INST) { try { INTRADAY_CHART_INST.dispose(); } catch (_) {} INTRADAY_CHART_INST = null; } }
function disposeZoomChart() { if (ZOOM_CHART_INST) { try { ZOOM_CHART_INST.dispose(); } catch (_) {} ZOOM_CHART_INST = null; } }
function closeChartModal() {
  disposeZoomChart(); closeShotModal();
  const zm = document.getElementById("chartZoomModal"); if (zm) zm.classList.remove("show");
  closeProfileModal(); OPEN_REC_ID = null; ZOOM_OPEN_KEY = ""; disposeCharts();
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
  if (!rec || typeof echarts === "undefined") return;
  const cStr = String(rec.code).trim();
  const s = Object.assign({}, rec.detail || {}, { code: rec.code, name: rec.name, price: rec.price_now });
  let opt = null;
  if (chartKey === "fs") {
    const cachedFs = INTRADAY_DATA_CACHE[cStr];
    if (!cachedFs || !cachedFs.data) return;
    opt = buildIntradayChartOption(rec, cachedFs.data, buildModalZones(s), true).option;
  } else {
    const d = CHARTS_CACHE[cStr];
    if (!d) return;
    opt = buildSingleChartOption(chartKey, s, d, true);
  }
  ZOOM_TOGGLE_TS = Date.now(); ZOOM_OPEN_KEY = chartKey;
  const titles = { fs: `📈 当日实时分时 — ${rec.name}(${rec.code})`, c1: `图1·日K主图 — ${rec.name}(${rec.code})`, c4: `图2·结构雷达 — ${rec.name}(${rec.code})`, c2: `图3·估算资金 — ${rec.name}(${rec.code})`, c3: `图4·六灯体检 — ${rec.name}(${rec.code})` };
  const subs = { fs: "水上红色 · 水下绿色 · 虚线昨收基准 · 黄线分时均价", c1: s.c1_cmd || "-", c4: s.c4_top || "-", c2: s.c2_top || "-", c3: s.c3_top || "-" };
  const bots = { fs: "点/滑任意分钟看分时详情；点顶部、底部或左右浮标退出", c1: "点/滑任意K线看开/收/高/低；点顶部、底部或左右浮标退出", c4: s.c4_bot || "点此退出放大", c2: s.c2_bot || "点此退出放大", c3: s.c3_bot || "点此退出放大" };
  document.getElementById("czTitle").textContent = titles[chartKey] || "放大图";
  document.getElementById("czSub").textContent = subs[chartKey] || "";
  document.getElementById("czBot").textContent = bots[chartKey] || "";
  document.getElementById("chartZoomModal").classList.add("show");
  setTimeout(() => {
    disposeZoomChart();
    const dom = document.getElementById("chZoom");
    if (!dom) return;
    ZOOM_CHART_INST = echarts.init(dom);
    ZOOM_CHART_INST.setOption(opt);
  }, 40);
}

function renderModalFourCharts(rec, s, chartData, z) {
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
  const c4TopLive = z ? `绿吸 ${z.dip_px.toFixed(2)} ｜ 防针损(-4.5%) ${z.stop_line.toFixed(2)} ｜ 卖10锁 ${z.sell_hi.toFixed(2)}` : (s.c4_top || "-");
  box.innerHTML = `
    <div class="charts-grid-2x2">
      <div class="pane-box" id="paneBoxC1"><div class="pane-hd-row"><div class="pane-txt" style="color:#ffd60a"><b>图1·日K主图：</b>${esc(s.c1_cmd || "-")}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch1" class="c-main"></div></div>
      <div class="pane-box" id="paneBoxC4"><div class="pane-hd-row"><div class="pane-txt" style="color:#ffd60a"><b>图2·结构雷达：</b>${esc(c4TopLive)}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch4" class="c-rad"></div><div class="pane-bot" style="color:#64d2ff">${esc(s.c4_bot || "-")}</div></div>
      <div class="pane-box" id="paneBoxC2"><div class="pane-hd-row"><div class="pane-txt" style="color:#ff8a80"><b>图3·估算资金：</b>${esc(s.c2_top || "-")}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch2" class="c-sub"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c2_bot || "-")}</div></div>
      <div class="pane-box" id="paneBoxC3"><div class="pane-hd-row"><div class="pane-txt" style="color:#ff8a80"><b>图4·六灯体检：</b>${esc(s.c3_top || "-")}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch3" class="c-lights"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c3_bot || "-")}</div></div>
    </div>
  `;
  const c1 = echarts.init(document.getElementById("ch1")); c1.setOption(buildSingleChartOption("c1", s, chartData, false));
  const c4 = echarts.init(document.getElementById("ch4")); c4.setOption(buildSingleChartOption("c4", s, chartData, false));
  const c2 = echarts.init(document.getElementById("ch2")); c2.setOption(buildSingleChartOption("c2", s, chartData, false));
  const c3 = echarts.init(document.getElementById("ch3")); c3.setOption(buildSingleChartOption("c3", s, chartData, false));
  ACTIVE_CHARTS = [c1, c4, c2, c3];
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
    </div>
    <div class="cs-act-bar" data-html2canvas-ignore="true">
      <button class="cs-act-btn primary" onclick="refreshAllQuotes('${esc(cStr)}')">🔄 刷现价分时</button>
      <a class="cs-act-btn" href="./index.html">🏠 回盯盘首页</a>
      <button class="cs-act-btn shot" id="btnModalShot" onclick="captureRecScreenshot('${esc(rec.id)}')">📸 截图保存</button>
    </div>
    <div id="csDiagWrap">${buildModalDiagCardHtml(rec, s, z)}</div>
    <div id="csIntradayWrap"><div class="intraday-box" style="padding:16px;text-align:center;color:#94a3b8;font-size:12px;">⏳ 正在拉取当日实时分时走势（水上红 / 水下绿）...</div></div>
    <div class="chart-sec-hd"><span>📊 一主三副四联图（小图看近42日清晰K线 · 点图放大看75日全貌）</span><span style="font-size:10.5px;color:#64748b;">大屏2×2 · 小屏竖排</span></div>
    <div id="csChartsWrap"><div class="pane-box" style="padding:22px;text-align:center;color:#94a3b8;">⏳ 正在加载四联图数据包...</div></div>
    <details class="fold-box" data-html2canvas-ignore="true">
      <summary><span>📂 展开详细筹码资金 / 官方公告直达</span><span style="font-size:11px;color:#64748b;">点击展开/收起 ▾</span></summary>
      <div class="fold-body">
        <div class="intel-grid">
          <div class="ig-card"><div class="ig-t"><span>🛡️ 筹码与基本面</span><span>${esc(s.safety_grade || "-")}</span></div><div class="ig-main">PE ${s.pe_ttm ?? "-"} / PB ${s.pb ?? "-"} ｜ 筹峰 ${s.scr ?? "-"}</div><div class="ig-sub">底峰 ${s.bot_support ?? "-"}% · 20日箱幅 ${s.box_amp20 ?? "-"}% · 60日涨 ${s.gain60 ?? "-"}%</div></div>
          <div class="ig-card"><div class="ig-t"><span>⚡ 追踪成绩</span><span>${esc(rec.status)}</span></div><div class="ig-main">3日最高 ${fmtPct(rec.max_up_3d)} / 最大坑 ${fmtPct(rec.max_dn_3d)}</div><div class="ig-sub">👑卖10实 ${fmtPct(rec.v157_ret_x10_real ?? rec.v156_ret_x8_real)} ｜ 🎯卖7实 ${fmtPct(rec.v157_ret_x7_real ?? rec.v156_ret_x6)} ｜ 卖8实 ${fmtPct(rec.v156_ret_x8_real ?? rec.v156_ret_x8)} ｜ 至今 ${fmtPct(rec.cum_ret_now, "待次日")}</div></div>
        </div>
        <div class="intel-bar">
          <a class="intel-btn" href="${emNoticeUrl}" target="_blank" rel="noopener">📄 东财最新公告</a>
          <a class="intel-btn" href="${cninfoUrl}" target="_blank" rel="noopener">🏛️ 巨潮官方公告</a>
          <a class="intel-btn" href="${gubaUrl}" target="_blank" rel="noopener">💬 股吧/F10排雷</a>
        </div>
      </div>
    </details>
    <div class="shot-wm">V15.8 前向追踪实盘诊断 · ${esc(rec.name)}(${esc(cStr)}) · 入池 ${esc(rec.date)}</div>
  `;
  modalEl.classList.add("show");
  if (isLiveUpdate) modalEl.scrollTop = prevScroll;

  fetchStockProfileLive(cStr, rec.detail).then(prof => {
    if (OPEN_REC_ID === recId && prof) {
      const pb = document.getElementById(`csProfileBar_${cStr}`);
      if (pb) {
        const indS = (prof && prof.ind) || rec.industry || s.real_industry || "主板";
        const conS = (prof && Array.isArray(prof.concepts)) ? prof.concepts.slice(0, 3).join(" · ") : "";
        pb.innerHTML = `<span class="prof-ind-chip">${esc(indS)}</span>${conS ? `<span>${esc(conS)}</span>` : ""}<button type="button" class="prof-more-btn" data-html2canvas-ignore="true" onclick="openProfileModal('${esc(cStr)}')">📖 概念/简介 ▸</button>`;
      }
    }
  });
  fetchIntradayMinuteData(cStr, isLiveUpdate).then(fsData => {
    if (OPEN_REC_ID === recId) renderModalIntraday(rec, z, fsData);
  });

  if (!CHARTS_READY) await ensureForwardChartsLoaded(false);
  if (OPEN_REC_ID !== recId) return;
  setTimeout(() => {
    if (OPEN_REC_ID !== recId) return;
    renderModalFourCharts(rec, s, CHARTS_CACHE[cStr], z);
    const dw = document.getElementById("csDiagWrap");
    if (dw && OPEN_REC_ID === recId) dw.innerHTML = buildModalDiagCardHtml(rec, s, z);
  }, 45);
}

window.addEventListener("resize", () => {
  ACTIVE_CHARTS.forEach(c => { try { c.resize(); } catch (_) {} });
  if (INTRADAY_CHART_INST) { try { INTRADAY_CHART_INST.resize(); } catch (_) {} }
  if (ZOOM_CHART_INST) { try { ZOOM_CHART_INST.resize(); } catch (_) {} }
});

(() => {
  renderHeaderAndKpis();
  renderFilterTabs();
  renderMainTable();
  setTimeout(() => { ensureForwardChartsLoaded(false); refreshAllQuotes(); }, 260);
})();
</script>
</body>
</html>
"""


def render_forward_html(records, trade_date, updated_at, ledger=None):
    ledger_list = ledger if isinstance(ledger, list) else []
    summary = calc_stats_summary(records, trade_date, ledger=ledger_list)
    payload = {
        "meta": {
            "updated_at": updated_at,
            "trade_date": trade_date,
            "total_records": len(records),
            "min_pick_score": MIN_PICK_SCORE,
        },
        "summary": summary,
        "ledger": ledger_list,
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
        f"✅ V15.8 实战前向追踪池已生成：{HTML_OUT}（共 {len(records)} 笔：持仓 {summary['hold_cnt']} / ≥90分 {summary['top90_cnt']}）",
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
    holdings_vault = load_json(HOLDINGS_FILE, {})
    if isinstance(holdings_vault, dict):
        for hc_code, hv in holdings_vault.items():
            c_clean = str(hc_code or "").strip()
            if c_clean and isinstance(hv, dict) and v98.to_float(hv.get("hold_cost"), 0.0) > 0:
                if c_clean not in pool_by_code:
                    pool_by_code[c_clean] = dict(hv)
                elif v98.to_float(pool_by_code[c_clean].get("hold_cost"), 0.0) <= 0:
                    pool_by_code[c_clean].update({
                        "hold_cost": hv.get("hold_cost"),
                        "hold_peak": hv.get("hold_peak"),
                        "hold_dd_pct": hv.get("hold_dd_pct"),
                        "hold_half_sell_px": hv.get("hold_half_sell_px"),
                        "hold_date": hv.get("hold_date"),
                        "hold_time": hv.get("hold_time"),
                    })
    trade_ledger = load_json(LEDGER_FILE, [])
    if not isinstance(trade_ledger, list):
        trade_ledger = []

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
        lw_ok = is_lw_verified_for_top90(r.get("lw_mingpan"), r.get("lw_anpan"))
        # 如果已清仓：仅当当年已通过老王验资且分 >= 90 才转作历史90分验真；否则移出持仓追踪（已平仓战绩在交割单里永久保留）
        r_pt = str(r.get("pool_type") or (r.get("detail") or {}).get("pool_type") or "").strip()
        pt_ok = r_pt in ALLOWED_TOP90_POOLS
        if is_h and (c not in active_hold_codes):
            if sc >= MIN_PICK_SCORE and lw_ok and pt_ok:
                r["is_hold"] = False
                r["track_kind"] = "TOP90"
            else:
                continue
        if (not is_h) and (sc < MIN_PICK_SCORE or not lw_ok or not pt_ok):
            continue
        rid = str(r.get("id") or f"{'HOLD' if is_h else 'TOP90'}_{r.get('date', trade_date)}_{c}")
        r["id"] = rid
        if rid not in seen_ids:
            seen_ids.add(rid)
            records.append(r)

    # 收集今日应入池目标：1) 全部已持仓股；2) 必须经老王验资通过（明暗双入/明砸暗吸）且总分 >= 90 的尖子股！
    target_codes = set(active_hold_codes)
    top90_today = set()
    for c, dr in data_by_code.items():
        dr_pt = str(dr.get("pool_type") or "").strip()
        if dr_pt not in ALLOWED_TOP90_POOLS:
            continue  # V16.0硬闸：预备池(COIL_PREP)与普通体检股绝不允许混入≥90分尖子追踪池！
        rk = int(v98.to_float(dr.get("rank_score"), v98.to_float(dr.get("focus_score"), 0)))
        if rk >= MIN_PICK_SCORE and is_lw_verified_for_top90(dr.get("lw_mingpan"), dr.get("lw_anpan")):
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
                "hold_date": new_rec.get("hold_date") or existing.get("hold_date") or "",
                "hold_time": new_rec.get("hold_time") or existing.get("hold_time") or "",
                "hold_half_sell_px": new_rec.get("hold_half_sell_px"),
                "eff_breakeven": new_rec.get("eff_breakeven"),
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
    render_forward_html(records, trade_date, now_str, ledger=trade_ledger)


if __name__ == "__main__":
    run_forward_tracker()