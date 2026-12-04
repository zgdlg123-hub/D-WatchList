import datetime
import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98

# ==============================================================================
# V19.0 双引擎独立分账前向追踪系统 (forward_tracker.py)
# 物理隔离分账（各自按原版规则结算，谁更赚钱一目了然）：
# 1) TOP90_LW    : SYS1 · V19.0四核 + 老王验资≥90分主池（-0.5%浅绿吸 · 卖7/卖10·T+5）
# 2) SYS2_F05    : SYS2 · COND_F05_LOCK 锁筹首板独立账本（-1.5%绿吸 · 卖7·T+5）
# 3) SYS2_F01    : SYS2 · COND_F01_VCP 底部VCP独立账本（+1.5%突破买 · -6%损 / 盈>5%破MA10 / T+20）
# 4) DARK_REVIVAL: 暗盘复活对照池（非核心形态 + 老王真金盲测）
# 5) REAL_LEDGER : trade_ledger.json 我的实盘交割明细
# ==============================================================================

DATA_FILE = "docs/data.json"
FORWARD_POOL_FILE = "forward_pool.json"
FORWARD_RECORDS_FILE = "forward_records.json"
LEDGER_FILE = "trade_ledger.json"
FORWARD_HTML_OUT = "docs/forward.html"

TOP90_MIN_SCORE = 90
FEE_PCT = 0.20  # 双边交易费率 0.20%
CORE_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L")
REVIVAL_POOLS = ("BOX_BREAK", "KW_RES", "DRAGON")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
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


def fmt_wan(val):
    if val is None:
        return "-"
    v = float(val)
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    av = abs(v)
    return f"{sign}{av / 10000.0:.2f}亿" if av >= 10000.0 else f"{sign}{av:.0f}万"


def is_laowang_verified_pass(row):
    mp = parse_lw_to_wan(row.get("lw_mingpan"))
    ap = parse_lw_to_wan(row.get("lw_anpan"))
    if mp is None and ap is None:
        return False, None, None, "未验老王"
    m = float(mp or 0.0)
    a = float(ap or 0.0)
    if m > 0 and a < 0:
        return False, m, a, "明拉暗砸诱多"
    ok = (a > 0) and ((m > 0) or ((m + a) >= 0) or (a >= abs(m) * 0.55))
    mode = "明暗双入" if (m > 0 and a > 0) else ("真明砸暗吸" if ok else "资金未达标")
    return ok, m, a, mode


def ingest_from_dashboard_data(pool_list, data_obj):
    """分轨吸纳今日新信号：SYS1 须过老王+≥90分；SYS2 按原版规则独立入账（同时记录老王供观察）"""
    if not isinstance(data_obj, dict):
        return pool_list, 0, 0, 0, 0
    rows = data_obj.get("rows") or []
    trade_date = str(data_obj.get("trade_date") or v98.get_bj_now().strftime("%Y-%m-%d")).strip()
    existing_keys = {
        (str(x.get("signal_date") or ""), str(x.get("code") or "").strip(), str(x.get("track_group") or "TOP90_LW"))
        for x in pool_list
        if isinstance(x, dict)
    }
    add_90 = add_rev = add_f05 = add_f01 = 0
    now_ts = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")

    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        lw_ok, m_w, a_w, lw_mode = is_laowang_verified_pass(r)

        # --- 轨道 B：SYS2 独立吸纳（原版 F05 / F01，不受 SYS1 90分与周五锁干扰）---
        s2_hits = r.get("sys2_hits") if isinstance(r.get("sys2_hits"), list) else []
        if s2_hits and (not r.get("sys2_t1_watch")):
            s2_sig_date = str(r.get("sys2_signal_date") or trade_date).strip()
            for h in s2_hits:
                if not isinstance(h, dict) or not h.get("gate_ok", True):
                    continue
                cid = str(h.get("cond_id") or "")
                sig_c2 = round(v98.to_float(h.get("close") or r.get("price"), 0.0), 2)
                if sig_c2 <= 0:
                    continue
                if cid == "COND_F05_LOCK":
                    k_f05 = (s2_sig_date, code, "SYS2_F05")
                    if k_f05 not in existing_keys:
                        pool_list.insert(0, {
                            "id": f"F05_{s2_sig_date}_{code}",
                            "track_group": "SYS2_F05",
                            "code": code,
                            "name": str(r.get("name") or code),
                            "signal_date": s2_sig_date,
                            "signal_close": sig_c2,
                            "dip_px": round(sig_c2 * 0.985, 2),
                            "dip_ratio": 0.985,
                            "pool_type": "COND_F05_LOCK",
                            "hit_word": "F05锁筹首板",
                            "lights": int(r.get("lights") or 0),
                            "rank_score": round(v98.to_float(h.get("score"), 0.0), 1),
                            "lw_mp": fmt_wan(m_w),
                            "lw_ap": fmt_wan(a_w),
                            "lw_mode": lw_mode,
                            "status": "WAIT_T1",
                            "created_at": now_ts,
                        })
                        existing_keys.add(k_f05)
                        add_f05 += 1
                elif cid == "COND_F01_VCP":
                    k_f01 = (s2_sig_date, code, "SYS2_F01")
                    if k_f01 not in existing_keys:
                        pool_list.insert(0, {
                            "id": f"F01_{s2_sig_date}_{code}",
                            "track_group": "SYS2_F01",
                            "code": code,
                            "name": str(r.get("name") or code),
                            "signal_date": s2_sig_date,
                            "signal_close": sig_c2,
                            "dip_px": round(sig_c2 * 1.015, 2),  # 向上突破起爆价
                            "dip_ratio": 1.015,
                            "pool_type": "COND_F01_VCP",
                            "hit_word": "F01底部VCP",
                            "lights": int(r.get("lights") or 0),
                            "rank_score": round(v98.to_float(h.get("score"), 0.0), 1),
                            "lw_mp": fmt_wan(m_w),
                            "lw_ap": fmt_wan(a_w),
                            "lw_mode": lw_mode,
                            "status": "WAIT_T1",
                            "created_at": now_ts,
                        })
                        existing_keys.add(k_f01)
                        add_f01 += 1

        # --- 轨道 A：SYS1 老王终审主池 & 暗盘复活池（永久铁律：未验老王绝不入池）---
        if r.get("is_loss") or r.get("has_fatal_risk") or (r.get("bad_red_tags") or []):
            continue
        if r.get("is_t1_dip_watch") or (not lw_ok):
            continue

        pt = str(r.get("pool_type") or "DIAG").strip()
        rk = int(v98.to_float(r.get("rank_score"), v98.to_float(r.get("focus_score"), 0)))
        sig_date = str(r.get("signal_date") or r.get("tech_date") or trade_date).strip()
        sig_close = round(v98.to_float(r.get("tech_close") or r.get("price"), 0.0), 2)
        if sig_close <= 0:
            continue
        lights = int(r.get("lights") or 0)
        is_v19_core = pt in CORE_POOLS

        if rk >= TOP90_MIN_SCORE and is_v19_core:
            k90 = (sig_date, code, "TOP90_LW")
            if k90 not in existing_keys:
                pool_list.insert(0, {
                    "id": f"TOP90_{sig_date}_{code}",
                    "track_group": "TOP90_LW",
                    "code": code,
                    "name": str(r.get("name") or code),
                    "signal_date": sig_date,
                    "signal_close": sig_close,
                    "dip_px": round(sig_close * 0.995, 2),  # V19.0 -0.5% 浅绿低吸
                    "dip_ratio": 0.995,
                    "pool_type": pt,
                    "hit_word": str(r.get("hit_word") or pt),
                    "lights": lights,
                    "rank_score": rk,
                    "lw_mp": fmt_wan(m_w),
                    "lw_ap": fmt_wan(a_w),
                    "lw_mode": lw_mode,
                    "status": "WAIT_T1",
                    "created_at": now_ts,
                })
                existing_keys.add(k90)
                add_90 += 1

        if pt in REVIVAL_POOLS and (not is_v19_core):
            k_rev = (sig_date, code, "DARK_REVIVAL")
            if k_rev not in existing_keys:
                pool_list.insert(0, {
                    "id": f"REV_{sig_date}_{code}",
                    "track_group": "DARK_REVIVAL",
                    "code": code,
                    "name": str(r.get("name") or code),
                    "signal_date": sig_date,
                    "signal_close": sig_close,
                    "dip_px": round(sig_close * 0.995, 2),
                    "dip_ratio": 0.995,
                    "pool_type": pt,
                    "hit_word": str(r.get("hit_word") or pt),
                    "lights": lights,
                    "rank_score": rk,
                    "lw_mp": fmt_wan(m_w),
                    "lw_ap": fmt_wan(a_w),
                    "lw_mode": lw_mode,
                    "status": "WAIT_T1",
                    "created_at": now_ts,
                })
                existing_keys.add(k_rev)
                add_rev += 1

    return pool_list, add_90, add_f05, add_f01, add_rev


def _is_zt_bar(bar, prev_c):
    if prev_c <= 0:
        return False
    return ((bar["close"] - prev_c) / prev_c >= 0.095) and (abs(bar["close"] - bar["high"]) <= max(0.015, bar["close"] * 0.002))


def simulate_dip_t5(sig_close, future_bars, dip_ratio=0.995, open_lo=-3.0, open_hi=1.0):
    """通用低吸对称 T+5 结算器（SYS1 用 -0.5% / [-3%,+1%]；SYS2_F05 用 -1.5% / [-3.5%,+1.5%]）"""
    if not future_bars:
        return {"status": "WAIT_T1", "note": "等待 T+1 次日开盘验真"}

    dip_px = round(sig_close * dip_ratio, 2)
    b1 = future_bars[0]
    o1, l1 = float(b1["open"]), float(b1["low"])
    open_pct = (o1 - sig_close) / sig_close * 100.0
    if open_pct > open_hi:
        return {"status": "SKIP_OPEN", "t1_open_pct": round(open_pct, 2), "note": f"T+1高开 +{open_pct:.1f}% 超窗跳过"}
    if open_pct < open_lo:
        return {"status": "SKIP_OPEN", "t1_open_pct": round(open_pct, 2), "note": f"T+1低开 {open_pct:.1f}% 超窗跳过"}
    if l1 > dip_px + 1e-4:
        return {"status": "MISS_DIP", "t1_open_pct": round(open_pct, 2), "note": f"T+1最低 {l1:.2f} 未踩到 {dip_px:.2f} 踏空"}

    entry_px = min(o1, dip_px)
    stop45 = round(entry_px * 0.955, 2)
    be_px = round(entry_px * 1.002, 2)
    split30 = round(entry_px * 1.030, 2)
    tp70 = round(entry_px * 1.070, 2)
    arm25 = round(entry_px * 1.025, 2)
    arm_c05 = round(entry_px * 1.005, 2)
    arm60 = round(entry_px * 1.060, 2)
    lock50 = round(entry_px * 1.050, 2)

    # 卖7·T+5
    s7_half = False
    s7_half_px = 0.0
    s7_done = False
    s7_net = 0.0
    s7_reason = ""
    prev_c = sig_close
    for d_idx, bar in enumerate(future_bars, 1):
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        is_zt = _is_zt_bar(bar, prev_c)
        if d_idx == 1:
            prev_c = c
            continue
        if not s7_half:
            if o <= stop45:
                s7_net, s7_done, s7_reason = (o - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}低开破损"
                break
            if l <= stop45 and h < split30:
                s7_net, s7_done, s7_reason = -4.5 - FEE_PCT, True, f"T+{d_idx}触-4.5%损"
                break
            if h >= split30:
                s7_half = True
                s7_half_px = max(o, split30)
                if h >= tp70:
                    s7_net = ((s7_half_px + max(o, tp70)) / 2.0 - entry_px) / entry_px * 100.0 - FEE_PCT
                    s7_done, s7_reason = True, f"T+{d_idx}+3%半/+7%清"
                    break
        else:
            if o <= be_px:
                s7_net, s7_done, s7_reason = ((s7_half_px + o) / 2.0 - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}余半保本清"
                break
            if h >= tp70:
                s7_net, s7_done, s7_reason = ((s7_half_px + tp70) / 2.0 - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}余半+7%清"
                break
            if l <= be_px:
                s7_net, s7_done, s7_reason = ((s7_half_px + be_px) / 2.0 - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}余半触保本"
                break
        if d_idx >= 5 and (not is_zt):
            avg_ex = ((s7_half_px + c) / 2.0) if s7_half else c
            s7_net, s7_done, s7_reason = (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}满期清"
            break
        prev_c = c

    # 卖10·T+5
    s10_be = s10_lock5 = s10_done = False
    s10_net = 0.0
    s10_reason = ""
    prev_c = sig_close
    for d_idx, bar in enumerate(future_bars, 1):
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        is_zt = _is_zt_bar(bar, prev_c)
        if d_idx == 1:
            if h >= arm25 and c >= arm_c05:
                s10_be = True
            if h >= arm60:
                s10_lock5 = True
            prev_c = c
            continue
        fl = lock50 if s10_lock5 else (be_px if s10_be else stop45)
        lbl = "+5%锁利" if s10_lock5 else ("保本线" if s10_be else "-4.5%损")
        if o <= fl:
            s10_net, s10_done, s10_reason = (o - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}低开触{lbl}"
            break
        if l <= fl:
            s10_net, s10_done, s10_reason = (fl - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}触{lbl}"
            break
        if h >= arm60:
            s10_lock5 = True
            if c <= lock50:
                s10_net, s10_done, s10_reason = (lock50 - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}冲+6%回落锁+5%"
                break
        if h >= arm25 and c >= arm_c05:
            s10_be = True
        if d_idx >= 5 and (not is_zt):
            s10_net, s10_done, s10_reason = (c - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}满期清"
            break
        prev_c = c

    last_c = float(future_bars[-1]["close"])
    cur_d = len(future_bars)
    if not s7_done:
        avg_l = ((s7_half_px + last_c) / 2.0) if s7_half else last_c
        s7_net = (avg_l - entry_px) / entry_px * 100.0 - FEE_PCT
        s7_reason = f"持仓中(T+{cur_d}{'·已卖半' if s7_half else ''})"
    if not s10_done:
        s10_net = (last_c - entry_px) / entry_px * 100.0 - FEE_PCT
        s10_reason = f"持仓中(T+{cur_d})"

    return {
        "status": "CLOSED" if (s7_done and s10_done) else "HOLDING",
        "t1_open_pct": round(open_pct, 2),
        "entry_px": round(entry_px, 2),
        "last_close": round(last_c, 2),
        "days_held": cur_d,
        "s7_done": s7_done,
        "s7_net_pct": round(s7_net, 2),
        "s7_reason": s7_reason,
        "s10_done": s10_done,
        "s10_net_pct": round(s10_net, 2),
        "s10_reason": s10_reason,
        "note": f"卖7:{s7_net:+.2f}% ｜ 卖10:{s10_net:+.2f}%",
    }


def simulate_sys2_f01_vcp(sig_close, all_bars, sig_date):
    """
    SYS2 COND_F01_VCP 原版专属前向结算器（严格零改动其逻辑）：
    - 买法：T+1 开盘在 -1.5% ~ +3.5% 内，向上突破昨收 +1.5% (trig) 买入（高开更高则按开盘价成交）
    - 卖法：-6.0% 硬止损；盈利曾超 +5% 后，收盘跌破 10 日均线 (MA10) 止盈；最长持有 T+20 收盘清
    """
    # 预先在全量 K 线上计算严格因果 MA10
    closes_all = [float(b["close"]) for b in all_bars]
    ma10_by_date = {}
    for idx, b in enumerate(all_bars):
        if idx >= 9:
            ma10_by_date[b["date"]] = sum(closes_all[idx - 9:idx + 1]) / 10.0
        else:
            ma10_by_date[b["date"]] = float(b["close"])

    future_bars = [b for b in all_bars if b["date"] > sig_date]
    if not future_bars:
        return {"status": "WAIT_T1", "note": "等待 T+1 次日开盘验真"}

    trig_px = round(sig_close * 1.015, 2)
    b1 = future_bars[0]
    o1, h1 = float(b1["open"]), float(b1["high"])
    open_pct = (o1 - sig_close) / sig_close * 100.0
    if open_pct > 3.5 or open_pct < -1.5:
        return {"status": "SKIP_OPEN", "t1_open_pct": round(open_pct, 2), "note": f"T+1开盘 {open_pct:+.1f}% 超出F01[-1.5%,+3.5%]窗"}
    if h1 < trig_px - 1e-4:
        return {"status": "MISS_DIP", "t1_open_pct": round(open_pct, 2), "note": f"T+1最高 {h1:.2f} 未突破起爆价 {trig_px:.2f}"}

    entry_px = max(o1, trig_px)
    stop60 = round(entry_px * 0.940, 2)
    arm50 = round(entry_px * 1.050, 2)
    armed = (h1 >= arm50)
    done = False
    net_pct = 0.0
    reason = ""
    prev_c = sig_close

    for d_idx, bar in enumerate(future_bars, 1):
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        is_zt = _is_zt_bar(bar, prev_c)
        if d_idx == 1:
            prev_c = c
            continue
        if o <= stop60:
            net_pct, done, reason = (o - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}低开破-6%损"
            break
        if l <= stop60:
            net_pct, done, reason = -6.0 - FEE_PCT, True, f"T+{d_idx}触-6.0%硬止损"
            break
        if h >= arm50:
            armed = True
        ma10_d = float(ma10_by_date.get(bar["date"], c))
        if armed and (not is_zt) and c < ma10_d:
            net_pct, done, reason = (c - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}盈超5%破MA10止盈"
            break
        if d_idx >= 20 and (not is_zt):
            net_pct, done, reason = (c - entry_px) / entry_px * 100.0 - FEE_PCT, True, f"T+{d_idx}满T+20收盘清"
            break
        prev_c = c

    last_c = float(future_bars[-1]["close"])
    cur_d = len(future_bars)
    if not done:
        net_pct = (last_c - entry_px) / entry_px * 100.0 - FEE_PCT
        reason = f"波段持仓中(T+{cur_d}/20{'·已盈>5%守MA10' if armed else ''})"

    return {
        "status": "CLOSED" if done else "HOLDING",
        "t1_open_pct": round(open_pct, 2),
        "entry_px": round(entry_px, 2),
        "last_close": round(last_c, 2),
        "days_held": cur_d,
        "s7_done": done,
        "s7_net_pct": round(net_pct, 2),
        "s7_reason": reason,
        "s10_done": done,
        "s10_net_pct": round(net_pct, 2),
        "s10_reason": reason,
        "note": f"F01_VCP: {net_pct:+.2f}% ({reason})",
    }


def settle_pool_entries(pool_list):
    need_codes = sorted({
        str(x.get("code") or "").strip()
        for x in pool_list
        if isinstance(x, dict) and str(x.get("status") or "") not in ("CLOSED", "SKIP_OPEN", "MISS_DIP")
    })
    kline_map = {}
    if need_codes:
        def _fetch_one(c):
            df, _, _ = v98.fetch_daily_kline(v98.code_to_symbol(c), days=65, qfq=True)
            if df.empty:
                return c, []
            bars = [
                {"date": str(r["date"])[:10], "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"])}
                for _, r in df.iterrows()
            ]
            return c, bars

        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(_fetch_one, c) for c in need_codes]
            for fut in as_completed(futs):
                try:
                    c, bars = fut.result()
                    if bars:
                        kline_map[c] = bars
                except Exception:
                    pass

    now_ts = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    for item in pool_list:
        if not isinstance(item, dict) or str(item.get("status") or "") in ("CLOSED", "SKIP_OPEN", "MISS_DIP"):
            continue
        c = str(item.get("code") or "").strip()
        sig_d = str(item.get("signal_date") or "").strip()
        sig_c = v98.to_float(item.get("signal_close"), 0.0)
        bars = kline_map.get(c) or []
        if not bars or not sig_d or sig_c <= 0:
            continue
        grp = str(item.get("track_group") or "TOP90_LW")
        if grp == "SYS2_F01":
            res = simulate_sys2_f01_vcp(sig_c, bars, sig_d)
        elif grp == "SYS2_F05":
            fut = [b for b in bars if b["date"] > sig_d]
            res = simulate_dip_t5(sig_c, fut, dip_ratio=0.985, open_lo=-3.5, open_hi=1.5)
        else:
            fut = [b for b in bars if b["date"] > sig_d]
            dip_r = v98.to_float(item.get("dip_ratio"), 0.995)
            res = simulate_dip_t5(sig_c, fut, dip_ratio=dip_r, open_lo=-3.0, open_hi=1.0)
        item.update(res)
        item["updated_at"] = now_ts
    return pool_list


def calc_group_stats(items):
    filled = [x for x in items if x.get("status") in ("CLOSED", "HOLDING")]
    closed = [x for x in items if x.get("status") == "CLOSED"]
    skipped = [x for x in items if x.get("status") == "SKIP_OPEN"]
    missed = [x for x in items if x.get("status") == "MISS_DIP"]

    def _agg(arr, key):
        vals = [v98.to_float(x.get(key), 0.0) for x in arr if x.get(key) is not None]
        if not vals:
            return {"cnt": 0, "win_rate": 0.0, "avg_pct": 0.0, "sum_pct": 0.0}
        wins = sum(1 for v in vals if v > 0)
        return {
            "cnt": len(vals),
            "win_rate": round(wins / len(vals) * 100.0, 1),
            "avg_pct": round(sum(vals) / len(vals), 2),
            "sum_pct": round(sum(vals), 2),
        }

    return {
        "total": len(items),
        "filled": len(filled),
        "closed": len(closed),
        "holding": len(filled) - len(closed),
        "skipped": len(skipped),
        "missed": len(missed),
        "s7": _agg(closed if closed else filled, "s7_net_pct"),
        "s10": _agg(closed if closed else filled, "s10_net_pct"),
    }


def render_forward_html(records_obj, pool_list, ledger_list):
    esc = html.escape
    st_top = records_obj.get("stats_top90") or {}
    st_f05 = records_obj.get("stats_sys2_f05") or {}
    st_f01 = records_obj.get("stats_sys2_f01") or {}
    st_real = records_obj.get("stats_real_ledger") or {}

    def _fmt_pct(v):
        if v is None:
            return "-"
        f = float(v)
        cls = "up" if f > 0 else ("dn" if f < 0 else "")
        return f'<span class="{cls}">{f:+.2f}%</span>'

    def _status_badge(st):
        mp = {
            "CLOSED": ("ok", "✅ 已结案"),
            "HOLDING": ("run", "🔵 持仓追踪"),
            "WAIT_T1": ("wait", "⏳ 待T+1开盘"),
            "SKIP_OPEN": ("skip", "🛑 开盘超窗跳过"),
            "MISS_DIP": ("skip", "💨 未触触发价"),
        }
        cls, txt = mp.get(str(st or ""), ("wait", str(st or "-")))
        return f'<span class="pill {cls}">{txt}</span>'

    def _rows_html(arr, single_rule=False):
        if not arr:
            return '<tr><td colspan="6" style="color:#64748b;padding:16px;">暂无追踪记录</td></tr>'
        out = []
        for x in arr[:80]:
            px_lbl = "破" if x.get("track_group") == "SYS2_F01" else "吸"
            col6 = f"<td>{_fmt_pct(x.get('s10_net_pct'))}<div class='sub'>{esc(str(x.get('s10_reason') or '-'))}</div></td>" if not single_rule else f"<td>{esc(str(x.get('s7_reason') or '-'))}</td>"
            out.append(
                f"<tr>"
                f"<td><b>{esc(str(x.get('name') or ''))}</b><div class='sub'>{esc(str(x.get('code') or ''))} · {esc(str(x.get('signal_date') or ''))}</div></td>"
                f"<td><b>{x.get('rank_score', 0)}分</b><div class='sub'>{esc(str(x.get('hit_word') or x.get('pool_type') or ''))}</div></td>"
                f"<td>{esc(str(x.get('lw_mode') or '-'))}<div class='sub'>明{esc(str(x.get('lw_mp') or '-'))}/暗{esc(str(x.get('lw_ap') or '-'))}</div></td>"
                f"<td>{_status_badge(x.get('status'))}<div class='sub'>{px_lbl}{v98.to_float(x.get('dip_px'), 0):.2f}</div></td>"
                f"<td>{_fmt_pct(x.get('s7_net_pct'))}<div class='sub'>{esc(str(x.get('s7_reason') or x.get('note') or '-'))}</div></td>"
                f"{col6}"
                f"</tr>"
            )
        return "\n".join(out)

    def _ledger_html(arr):
        if not arr:
            return '<tr><td colspan="5" style="color:#64748b;padding:16px;">暂无实盘平仓记录</td></tr>'
        out = []
        for x in arr[:60]:
            out.append(
                f"<tr>"
                f"<td><b>{esc(str(x.get('name') or ''))}</b><div class='sub'>{esc(str(x.get('code') or ''))}</div></td>"
                f"<td>{esc(str(x.get('buy_date') or ''))} → {esc(str(x.get('sell_date') or ''))}<div class='sub'>持 {int(x.get('hold_days') or 0)} 天</div></td>"
                f"<td>{v98.to_float(x.get('buy_price'), 0):.2f} → {v98.to_float(x.get('sell_price'), 0):.2f}</td>"
                f"<td>{_fmt_pct(x.get('net_pct'))}</td>"
                f"<td style='text-align:left;white-space:normal;'>{esc(str(x.get('note') or '-'))}</td>"
                f"</tr>"
            )
        return "\n".join(out)

    top_items = [x for x in pool_list if x.get("track_group", "TOP90_LW") == "TOP90_LW"]
    f05_items = [x for x in pool_list if x.get("track_group") == "SYS2_F05"]
    f01_items = [x for x in pool_list if x.get("track_group") == "SYS2_F01"]
    rev_items = [x for x in pool_list if x.get("track_group") == "DARK_REVIVAL"]

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>📊 V19.0 双引擎独立分账前向追踪池</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1140px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.5px; color: #94a3b8; margin-top: 3px; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }}
    @media (max-width: 820px) {{ .grid {{ grid-template-columns: repeat(2, 1fr); }} }}
    @media (max-width: 520px) {{ .grid {{ grid-template-columns: 1fr; }} }}
    .card {{ background: #0f1624; border: 1px solid #26344d; border-radius: 12px; padding: 11px 12px; }}
    .card h2 {{ font-size: 13px; margin: 0 0 6px 0; color: #38bdf8; }}
    .kpi {{ font-size: 12px; line-height: 1.65; color: #cbd5e1; }}
    .sec {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 11px; margin-bottom: 12px; }}
    .sec h3 {{ font-size: 14px; margin: 0 0 8px 0; color: #f8fafc; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 580px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; font-weight: 800; }}
    .dn {{ color: #4ade80; font-weight: 800; }}
    .pill {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .pill.ok {{ background: rgba(22,163,74,0.25); color: #86efac; border: 1px solid #22c55e; }}
    .pill.run {{ background: rgba(37,99,235,0.28); color: #93c5fd; border: 1px solid #3b82f6; }}
    .pill.wait {{ background: rgba(217,119,6,0.24); color: #fde68a; border: 1px solid #f59e0b; }}
    .pill.skip {{ background: rgba(100,116,139,0.25); color: #cbd5e1; border: 1px solid #64748b; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📊 V19.0 双引擎独立分账前向追踪池（SYS1 与 SYS2 各自独立结算）</h1>
        <div class="meta">最后结算：{esc(str(records_obj.get("updated_at") or "-"))} ｜ 扣 0.20% 双边费 ｜ 严禁两套互相干扰</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回双引擎主驾驶舱</a>
    </div>

    <div class="grid">
      <div class="card">
        <h2>👑 SYS1·V19四核老王主池 ({st_top.get("total", 0)}笔)</h2>
        <div class="kpi">
          成交 {st_top.get("filled", 0)} (结案{st_top.get("closed", 0)}/持{st_top.get("holding", 0)})<br>
          🎯卖7: <b>{st_top.get("s7", {}).get("win_rate", 0)}%</b> · {_fmt_pct(st_top.get("s7", {}).get("avg_pct", 0))}<br>
          👑卖10: <b>{st_top.get("s10", {}).get("win_rate", 0)}%</b> · {_fmt_pct(st_top.get("s10", {}).get("avg_pct", 0))}
        </div>
      </div>
      <div class="card">
        <h2>🔷 SYS2·F05锁筹首板 ({st_f05.get("total", 0)}笔)</h2>
        <div class="kpi">
          成交 {st_f05.get("filled", 0)} (结案{st_f05.get("closed", 0)}/持{st_f05.get("holding", 0)})<br>
          原版卖7·T+5: <b>{st_f05.get("s7", {}).get("win_rate", 0)}%</b> · {_fmt_pct(st_f05.get("s7", {}).get("avg_pct", 0))}<br>
          累计收益: {_fmt_pct(st_f05.get("s7", {}).get("sum_pct", 0))}
        </div>
      </div>
      <div class="card">
        <h2>🔷 SYS2·F01底部VCP ({st_f01.get("total", 0)}笔)</h2>
        <div class="kpi">
          成交 {st_f01.get("filled", 0)} (结案{st_f01.get("closed", 0)}/持{st_f01.get("holding", 0)})<br>
          原版MA10·T+20: <b>{st_f01.get("s7", {}).get("win_rate", 0)}%</b> · {_fmt_pct(st_f01.get("s7", {}).get("avg_pct", 0))}<br>
          累计收益: {_fmt_pct(st_f01.get("s7", {}).get("sum_pct", 0))}
        </div>
      </div>
      <div class="card">
        <h2>💼 我的实盘交割账本 ({st_real.get("cnt", 0)}笔)</h2>
        <div class="kpi">
          实盘胜率: <b>{st_real.get("win_rate", 0)}%</b> · 均益 {_fmt_pct(st_real.get("avg_pct", 0))}<br>
          累计净盈亏: {_fmt_pct(st_real.get("sum_pct", 0))}<br>
          当前连亏: <b>{st_real.get("consec_losses", 0)} 笔</b> (满3笔半仓)
        </div>
      </div>
    </div>

    <div class="sec">
      <h3>👑 SYS1 · V19.0 四核老王终审主池（-0.5%浅绿吸 · 对称T+5）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票 / 信号日</th><th>得分 / 形态</th><th>老王验资</th><th>状态 / 吸价</th><th>🎯 卖7·T+5</th><th>👑 卖10·T+5</th></tr></thead>
          <tbody>{_rows_html(top_items)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h3>🔷 SYS2 · 条件1 F05 锁筹真龙首板独立账本（-1.5%绿吸 · 卖7·T+5）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票 / 信号日</th><th>得分 / 条件</th><th>老王参考</th><th>状态 / 吸价</th><th>🎯 原版卖7·T+5</th><th>👑 卖10对照</th></tr></thead>
          <tbody>{_rows_html(f05_items)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h3>🔷 SYS2 · 条件2 F01 底部蓄势 VCP 独立账本（+1.5%突破买 · -6%损 / 破MA10 / T+20）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票 / 信号日</th><th>得分 / 条件</th><th>老王参考</th><th>状态 / 起爆价</th><th>📈 原版波段收益</th><th>出场原因</th></tr></thead>
          <tbody>{_rows_html(f01_items, single_rule=True)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h3>💼 我的实盘平仓交割明细（trade_ledger.json）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票</th><th>买卖日期</th><th>成交价</th><th>扣费净盈亏</th><th>备注</th></tr></thead>
          <tbody>{_ledger_html(ledger_list)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h3>🧪 暗盘复活对照池（非核心形态 + 老王真金盲测）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票 / 信号日</th><th>得分 / 形态</th><th>老王验资</th><th>状态 / 吸价</th><th>🎯 卖7·T+5</th><th>👑 卖10·T+5</th></tr></thead>
          <tbody>{_rows_html(rev_items)}</tbody>
        </table>
      </div>
    </div>
  </div>
</body>
</html>
"""
    os.makedirs(os.path.dirname(FORWARD_HTML_OUT), exist_ok=True)
    with open(FORWARD_HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    now_ts = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    data_obj = load_json(DATA_FILE, {})
    pool_list = load_json(FORWARD_POOL_FILE, [])
    if not isinstance(pool_list, list):
        pool_list = []
    ledger_list = load_json(LEDGER_FILE, [])
    if not isinstance(ledger_list, list):
        ledger_list = []

    pool_list, add_90, add_f05, add_f01, add_rev = ingest_from_dashboard_data(pool_list, data_obj)
    pool_list = settle_pool_entries(pool_list)

    top_items = [x for x in pool_list if isinstance(x, dict) and x.get("track_group", "TOP90_LW") == "TOP90_LW"]
    f05_items = [x for x in pool_list if isinstance(x, dict) and x.get("track_group") == "SYS2_F05"]
    f01_items = [x for x in pool_list if isinstance(x, dict) and x.get("track_group") == "SYS2_F01"]
    rev_items = [x for x in pool_list if isinstance(x, dict) and x.get("track_group") == "DARK_REVIVAL"]

    real_vals = [v98.to_float(x.get("net_pct"), 0.0) for x in ledger_list if isinstance(x, dict)]
    consec_losses = 0
    for v in real_vals:
        if v <= 0:
            consec_losses += 1
        else:
            break
    stats_real = {
        "cnt": len(real_vals),
        "win_rate": round(sum(1 for v in real_vals if v > 0) / len(real_vals) * 100.0, 1) if real_vals else 0.0,
        "avg_pct": round(sum(real_vals) / len(real_vals), 2) if real_vals else 0.0,
        "sum_pct": round(sum(real_vals), 2) if real_vals else 0.0,
        "consec_losses": consec_losses,
    }

    records_obj = {
        "version": "V19.0_DUAL_TRACK",
        "updated_at": now_ts,
        "stats_top90": calc_group_stats(top_items),
        "stats_sys2_f05": calc_group_stats(f05_items),
        "stats_sys2_f01": calc_group_stats(f01_items),
        "stats_revival": calc_group_stats(rev_items),
        "stats_real_ledger": stats_real,
        "records": pool_list[:200],
    }

    save_json(FORWARD_POOL_FILE, pool_list)
    save_json(FORWARD_RECORDS_FILE, records_obj)
    render_forward_html(records_obj, pool_list, ledger_list)
    print(
        f"✅ V19.0 双引擎前向分账完成：新入 SYS1({add_90}) / SYS2_F05({add_f05}) / SYS2_F01({add_f01}) / 暗盘({add_rev}) -> 已生成 {FORWARD_HTML_OUT}",
        flush=True,
    )


if __name__ == "__main__":
    main()