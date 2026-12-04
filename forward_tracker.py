import datetime
import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98

# ==================== V18.0 唯一真源前向追踪系统（90+老王验资主池 + 暗盘复活对照池 + 实盘交割账本 · 对称T+5结算） ====================
DATA_FILE = "docs/data.json"
FORWARD_POOL_FILE = "forward_pool.json"
FORWARD_RECORDS_FILE = "forward_records.json"
LEDGER_FILE = "trade_ledger.json"
FORWARD_HTML_OUT = "docs/forward.html"

TOP90_MIN_SCORE = 90
FEE_PCT = 0.20  # 双边交易费率 0.20%
CORE_POOLS = ("LOW_QI", "DI_TO_QI")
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
    """永久铁律：必须经过老王验资通过（明暗双入 或 真明砸暗吸），未验老王绝不进最终追踪池！"""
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
    """从 docs/data.json 吸纳今日通过老王验资的股票，严格分池防污染"""
    if not isinstance(data_obj, dict):
        return pool_list, 0, 0
    rows = data_obj.get("rows") or []
    trade_date = str(data_obj.get("trade_date") or v98.get_bj_now().strftime("%Y-%m-%d")).strip()
    existing_keys = {
        (str(x.get("signal_date") or ""), str(x.get("code") or "").strip(), str(x.get("track_group") or "TOP90_LW"))
        for x in pool_list
        if isinstance(x, dict)
    }
    added_top90 = 0
    added_revival = 0

    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        # 严格过滤：亏损股 / 排雷红牌 / 涨停无法低吸 / T+1昨日老票重复入池
        if r.get("is_loss") or r.get("has_fatal_risk") or (r.get("bad_red_tags") or []):
            continue
        if r.get("is_t1_dip_watch"):
            continue  # 昨日已归档的 T+1 票不按今日日期重复入库
        lw_ok, m_w, a_w, lw_mode = is_laowang_verified_pass(r)
        if not lw_ok:
            continue  # 永久铁律：未通过老王验资绝不进追踪池！

        pt = str(r.get("pool_type") or "DIAG").strip()
        rk = int(v98.to_float(r.get("rank_score"), v98.to_float(r.get("focus_score"), 0)))
        sig_date = str(r.get("signal_date") or r.get("tech_date") or trade_date).strip()
        sig_close = round(v98.to_float(r.get("tech_close") or r.get("price"), 0.0), 2)
        if sig_close <= 0:
            continue
        lights = int(r.get("lights") or 0)
        vr5 = r.get("vol_ratio5")
        is_core_clean = (
            pt in CORE_POOLS
            and ((pt == "LOW_QI" and 3 <= lights <= 4) or (pt == "DI_TO_QI" and 3 <= lights <= 5))
            and (vr5 is None or v98.to_float(vr5, 0.0) <= 3.0)
        )

        # 1) 👑 90+ 老王终审主池（必须老王验资通过 + 综合分 >= 90）
        if rk >= TOP90_MIN_SCORE:
            k90 = (sig_date, code, "TOP90_LW")
            if k90 not in existing_keys:
                pool_list.insert(0, {
                    "id": f"TOP90_{sig_date}_{code}",
                    "track_group": "TOP90_LW",
                    "code": code,
                    "name": str(r.get("name") or code),
                    "signal_date": sig_date,
                    "signal_close": sig_close,
                    "dip_px": round(sig_close * 0.985, 2),
                    "pool_type": pt,
                    "hit_word": str(r.get("hit_word") or pt),
                    "lights": lights,
                    "vol_ratio5": vr5,
                    "is_v18_core": is_core_clean,
                    "rank_score": rk,
                    "lw_mp": fmt_wan(m_w),
                    "lw_ap": fmt_wan(a_w),
                    "lw_mode": lw_mode,
                    "real_industry": str(r.get("real_industry") or ""),
                    "status": "WAIT_T1",
                    "created_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
                })
                existing_keys.add(k90)
                added_top90 += 1

        # 2) 🧪 暗盘复活对照池（非核心形态但老王真金明暗双入/真暗吸，独立盲测统计）
        if pt in REVIVAL_POOLS and (not is_core_clean):
            k_rev = (sig_date, code, "DARK_REVIVAL")
            if k_rev not in existing_keys:
                pool_list.insert(0, {
                    "id": f"REV_{sig_date}_{code}",
                    "track_group": "DARK_REVIVAL",
                    "code": code,
                    "name": str(r.get("name") or code),
                    "signal_date": sig_date,
                    "signal_close": sig_close,
                    "dip_px": round(sig_close * 0.985, 2),
                    "pool_type": pt,
                    "hit_word": str(r.get("hit_word") or pt),
                    "lights": lights,
                    "vol_ratio5": vr5,
                    "is_v18_core": False,
                    "rank_score": rk,
                    "lw_mp": fmt_wan(m_w),
                    "lw_ap": fmt_wan(a_w),
                    "lw_mode": lw_mode,
                    "real_industry": str(r.get("real_industry") or ""),
                    "status": "WAIT_T1",
                    "created_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
                })
                existing_keys.add(k_rev)
                added_revival += 1

    return pool_list, added_top90, added_revival


def simulate_t5_symmetric(sig_close, future_bars):
    """
    V18.0 对称 T+5 双卖法前向结算引擎：
    - T+1 开盘窗过滤：必须在 -3.0% ~ +1.0% 内；否则 SKIP_OPEN
    - T+1 绿区低吸成交：必须触及 -1.5%（dip_px = sig_close * 0.985）；否则 MISS_DIP
    - 成交后同时结算：
      1) 🎯 卖7·T+5（默认）：-4.5%防针损 / 冲+3%卖半 / 余半抬保本(+0.2%)冲+7%或满T+5清
      2) 👑 卖10·T+5（冲刺）：-4.5%防针损 / 冲+2.5%且收+0.5%次日抬保本 / 冲+6%锁+5% / 满T+5清
    """
    if not future_bars:
        return {"status": "WAIT_T1", "note": "等待 T+1 次日开盘验真"}

    dip_px = round(sig_close * 0.985, 2)
    b1 = future_bars[0]
    o1, h1, l1, c1 = float(b1["open"]), float(b1["high"]), float(b1["low"]), float(b1["close"])
    open_pct = (o1 - sig_close) / sig_close * 100.0

    if open_pct > 1.0:
        return {
            "status": "SKIP_OPEN", "t1_open_pct": round(open_pct, 2),
            "note": f"T+1高开 +{open_pct:.1f}% > +1.0% 放弃不追",
        }
    if open_pct < -3.0:
        return {
            "status": "SKIP_OPEN", "t1_open_pct": round(open_pct, 2),
            "note": f"T+1低开 {open_pct:.1f}% < -3.0% 放弃防核按",
        }
    if l1 > dip_px + 1e-4:
        return {
            "status": "MISS_DIP", "t1_open_pct": round(open_pct, 2),
            "note": f"T+1最低 {l1:.2f} 未踩到 -1.5%({dip_px:.2f})，踏空未成交",
        }

    entry_px = min(o1, dip_px)
    stop45 = round(entry_px * 0.955, 2)
    be_px = round(entry_px * 1.002, 2)
    split30 = round(entry_px * 1.030, 2)
    tp70 = round(entry_px * 1.070, 2)
    arm25 = round(entry_px * 1.025, 2)
    arm_close05 = round(entry_px * 1.005, 2)
    arm60 = round(entry_px * 1.060, 2)
    lock50 = round(entry_px * 1.050, 2)

    def _is_zt(bar, prev_c):
        if prev_c <= 0:
            return False
        return ((bar["close"] - prev_c) / prev_c >= 0.095) and (abs(bar["close"] - bar["high"]) <= max(0.015, bar["close"] * 0.002))

    # --- 1) 🎯 卖7·T+5 模拟 ---
    s7_half = False
    s7_half_px = 0.0
    s7_done = False
    s7_net = 0.0
    s7_exit_reason = ""
    s7_exit_day = 0
    prev_c_sim = sig_close

    for d_idx, bar in enumerate(future_bars, 1):
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        is_zt = _is_zt(bar, prev_c_sim)
        if d_idx == 1:
            # T+1 当日买入后受 A股 T+1 限制不可当日卖出，仅记录盘后状态
            prev_c_sim = c
            continue
        # T+2 及以后可执行卖出
        if not s7_half:
            if o <= stop45:
                s7_net = (o - entry_px) / entry_px * 100.0 - FEE_PCT
                s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}低开破-4.5%止损", d_idx
                break
            if l <= stop45 and h < split30:
                s7_net = -4.5 - FEE_PCT
                s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}触-4.5%硬止损", d_idx
                break
            if h >= split30:
                s7_half = True
                s7_half_px = max(o, split30)
                if h >= tp70:
                    rem_px = max(o, tp70)
                    avg_ex = (s7_half_px + rem_px) / 2.0
                    s7_net = (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT
                    s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}冲+3%卖半+7%全清", d_idx
                    break
        else:
            # 已卖半：余半守保本 (+0.2%)，冲 +7% 全清
            if o <= be_px:
                avg_ex = (s7_half_px + o) / 2.0
                s7_net = (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT
                s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}余半保本清", d_idx
                break
            if h >= tp70:
                avg_ex = (s7_half_px + tp70) / 2.0
                s7_net = (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT
                s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}余半+7%全清", d_idx
                break
            if l <= be_px:
                avg_ex = (s7_half_px + be_px) / 2.0
                s7_net = (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT
                s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}余半触保本清", d_idx
                break

        if d_idx >= 5 and (not is_zt):
            avg_ex = ((s7_half_px + c) / 2.0) if s7_half else c
            s7_net = (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT
            s7_done, s7_exit_reason, s7_exit_day = True, f"T+{d_idx}满期收盘清", d_idx
            break
        prev_c_sim = c

    # --- 2) 👑 卖10·T+5 模拟 ---
    s10_be_armed = False
    s10_lock5_armed = False
    s10_done = False
    s10_net = 0.0
    s10_exit_reason = ""
    s10_exit_day = 0
    prev_c_sim = sig_close

    for d_idx, bar in enumerate(future_bars, 1):
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        is_zt = _is_zt(bar, prev_c_sim)
        if d_idx == 1:
            if h >= arm25 and c >= arm_close05:
                s10_be_armed = True
            if h >= arm60:
                s10_lock5_armed = True
            prev_c_sim = c
            continue

        floor_px = lock50 if s10_lock5_armed else (be_px if s10_be_armed else stop45)
        floor_lbl = "+5%移动锁利" if s10_lock5_armed else ("保本底线" if s10_be_armed else "-4.5%硬止损")
        if o <= floor_px:
            s10_net = (o - entry_px) / entry_px * 100.0 - FEE_PCT
            s10_done, s10_exit_reason, s10_exit_day = True, f"T+{d_idx}低开触{floor_lbl}", d_idx
            break
        if l <= floor_px:
            s10_net = (floor_px - entry_px) / entry_px * 100.0 - FEE_PCT
            s10_done, s10_exit_reason, s10_exit_day = True, f"T+{d_idx}触{floor_lbl}", d_idx
            break
        if h >= arm60:
            s10_lock5_armed = True
            if c <= lock50:
                s10_net = (lock50 - entry_px) / entry_px * 100.0 - FEE_PCT
                s10_done, s10_exit_reason, s10_exit_day = True, f"T+{d_idx}冲+6%回落锁+5%", d_idx
                break
        if h >= arm25 and c >= arm_close05:
            s10_be_armed = True
        if d_idx >= 5 and (not is_zt):
            s10_net = (c - entry_px) / entry_px * 100.0 - FEE_PCT
            s10_done, s10_exit_reason, s10_exit_day = True, f"T+{d_idx}满期收盘清", d_idx
            break
        prev_c_sim = c

    last_c = float(future_bars[-1]["close"])
    cur_days = len(future_bars)
    if not s7_done:
        avg_live = ((s7_half_px + last_c) / 2.0) if s7_half else last_c
        s7_net = (avg_live - entry_px) / entry_px * 100.0 - FEE_PCT
        s7_exit_reason = f"持仓中(T+{cur_days}{'·已卖半' if s7_half else ''})"
    if not s10_done:
        s10_net = (last_c - entry_px) / entry_px * 100.0 - FEE_PCT
        s10_exit_reason = f"持仓中(T+{cur_days})"

    status = "CLOSED" if (s7_done and s10_done) else "HOLDING"
    return {
        "status": status,
        "t1_open_pct": round(open_pct, 2),
        "entry_px": round(entry_px, 2),
        "last_close": round(last_c, 2),
        "days_held": cur_days,
        "s7_done": s7_done,
        "s7_net_pct": round(s7_net, 2),
        "s7_reason": s7_exit_reason,
        "s7_exit_day": s7_exit_day,
        "s10_done": s10_done,
        "s10_net_pct": round(s10_net, 2),
        "s10_reason": s10_exit_reason,
        "s10_exit_day": s10_exit_day,
        "note": f"卖7: {s7_net:+.2f}%({s7_exit_reason}) ｜ 卖10: {s10_net:+.2f}%({s10_exit_reason})",
    }


def settle_pool_entries(pool_list):
    """并发拉取未结案股票的日K，执行 V18.0 对称 T+5 结算"""
    need_codes = sorted({
        str(x.get("code") or "").strip()
        for x in pool_list
        if isinstance(x, dict) and str(x.get("status") or "") not in ("CLOSED", "SKIP_OPEN", "MISS_DIP")
    })
    kline_map = {}
    if need_codes:
        def _fetch_one(c):
            df, _, _ = v98.fetch_daily_kline(v98.code_to_symbol(c), days=45, qfq=True)
            if df.empty:
                return c, []
            bars = [
                {"date": str(r["date"]), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"])}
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

    for item in pool_list:
        if not isinstance(item, dict):
            continue
        if str(item.get("status") or "") in ("CLOSED", "SKIP_OPEN", "MISS_DIP"):
            continue
        c = str(item.get("code") or "").strip()
        sig_d = str(item.get("signal_date") or "").strip()
        sig_c = v98.to_float(item.get("signal_close"), 0.0)
        bars = kline_map.get(c) or []
        if not bars or not sig_d or sig_c <= 0:
            continue
        fut = [b for b in bars if b["date"] > sig_d]
        res = simulate_t5_symmetric(sig_c, fut)
        item.update(res)
        item["updated_at"] = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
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
    st_rev = records_obj.get("stats_revival") or {}
    st_real = records_obj.get("stats_real_ledger") or {}

    def _fmt_pct(v):
        if v is None:
            return "-"
        f = float(v)
        cls = "up" if f > 0 else ("dn" if f < 0 else "")
        return f'<span class="{cls}">{f:+.2f}%</span>'

    def _status_badge(st):
        mp = {
            "CLOSED": ('ok', "✅ 已结案"),
            "HOLDING": ('run', "🔵 持仓追踪"),
            "WAIT_T1": ('wait', "⏳ 待T+1开盘"),
            "SKIP_OPEN": ('skip', "🛑 开盘超窗跳过"),
            "MISS_DIP": ('skip', "💨 未踩-1.5%踏空"),
        }
        cls, txt = mp.get(str(st or ""), ('wait', str(st or "-")))
        return f'<span class="pill {cls}">{txt}</span>'

    def _rows_html(arr):
        if not arr:
            return '<tr><td colspan="7" style="color:#64748b;padding:18px;">暂无达标老王验资记录（未验老王股票绝不入池）</td></tr>'
        out = []
        for x in arr[:80]:
            out.append(
                f"<tr>"
                f"<td><b>{esc(str(x.get('name') or ''))}</b><div class='sub'>{esc(str(x.get('code') or ''))} · {esc(str(x.get('signal_date') or ''))}</div></td>"
                f"<td><b>{int(x.get('rank_score') or 0)}分</b><div class='sub'>{esc(str(x.get('hit_word') or x.get('pool_type') or ''))} · {int(x.get('lights') or 0)}灯</div></td>"
                f"<td>{esc(str(x.get('lw_mode') or '-'))}<div class='sub'>明{esc(str(x.get('lw_mp') or '-'))} / 暗{esc(str(x.get('lw_ap') or '-'))}</div></td>"
                f"<td>{_status_badge(x.get('status'))}<div class='sub'>吸{v98.to_float(x.get('dip_px'), 0):.2f}</div></td>"
                f"<td>{_fmt_pct(x.get('s7_net_pct'))}<div class='sub'>{esc(str(x.get('s7_reason') or x.get('note') or '-'))}</div></td>"
                f"<td>{_fmt_pct(x.get('s10_net_pct'))}<div class='sub'>{esc(str(x.get('s10_reason') or '-'))}</div></td>"
                f"</tr>"
            )
        return "\n".join(out)

    def _ledger_html(arr):
        if not arr:
            return '<tr><td colspan="5" style="color:#64748b;padding:16px;">暂无实盘平仓记录（在主驾驶舱持仓弹窗点「确认卖出并记入统计」自动同步）</td></tr>'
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
    rev_items = [x for x in pool_list if x.get("track_group") == "DARK_REVIVAL"]

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>📊 V18.0 前向追踪池 & 暗盘复活验真 & 实盘账本</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1120px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.5px; color: #94a3b8; margin-top: 3px; }}
    .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 12px; }}
    @media (max-width: 720px) {{ .grid {{ grid-template-columns: 1fr; }} }}
    .card {{ background: #0f1624; border: 1px solid #26344d; border-radius: 12px; padding: 11px 12px; }}
    .card h2 {{ font-size: 13.5px; margin: 0 0 6px 0; color: #38bdf8; }}
    .kpi {{ font-size: 12.2px; line-height: 1.65; color: #cbd5e1; }}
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
        <h1>📊 V18.0 前向追踪池 & 暗盘复活验真（对称 T+5 闭环）</h1>
        <div class="meta">最后结算：{esc(str(records_obj.get("updated_at") or "-"))} ｜ 铁律：未通过老王验资绝不入池 · 扣 0.20% 双边费</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回 V18.0 主驾驶舱</a>
    </div>

    <div class="grid">
      <div class="card">
        <h2>👑 90+ 老王终审主池（共 {st_top.get("total", 0)} 笔）</h2>
        <div class="kpi">
          成交 {st_top.get("filled", 0)}（结案 {st_top.get("closed", 0)} / 追踪 {st_top.get("holding", 0)}）｜ 跳过 {st_top.get("skipped", 0)} / 踏空 {st_top.get("missed", 0)}<br>
          🎯 <b>卖7·T+5</b>：胜率 <b>{st_top.get("s7", {}).get("win_rate", 0)}%</b> · 均益 {_fmt_pct(st_top.get("s7", {}).get("avg_pct", 0))} · 累益 {_fmt_pct(st_top.get("s7", {}).get("sum_pct", 0))}<br>
          👑 <b>卖10·T+5</b>：胜率 <b>{st_top.get("s10", {}).get("win_rate", 0)}%</b> · 均益 {_fmt_pct(st_top.get("s10", {}).get("avg_pct", 0))} · 累益 {_fmt_pct(st_top.get("s10", {}).get("sum_pct", 0))}
        </div>
      </div>
      <div class="card">
        <h2>🧪 暗盘复活对照池（共 {st_rev.get("total", 0)} 笔）</h2>
        <div class="kpi">
          成交 {st_rev.get("filled", 0)}（结案 {st_rev.get("closed", 0)} / 追踪 {st_rev.get("holding", 0)}）｜ 仅独立盲测不混主池<br>
          🎯 <b>卖7·T+5</b>：胜率 <b>{st_rev.get("s7", {}).get("win_rate", 0)}%</b> · 均益 {_fmt_pct(st_rev.get("s7", {}).get("avg_pct", 0))}<br>
          👑 <b>卖10·T+5</b>：胜率 <b>{st_rev.get("s10", {}).get("win_rate", 0)}%</b> · 均益 {_fmt_pct(st_rev.get("s10", {}).get("avg_pct", 0))}
        </div>
      </div>
      <div class="card">
        <h2>💼 我的实盘交割账本（共 {st_real.get("cnt", 0)} 笔）</h2>
        <div class="kpi">
          实盘胜率：<b>{st_real.get("win_rate", 0)}%</b> ｜ 单笔均益：{_fmt_pct(st_real.get("avg_pct", 0))}<br>
          累计净收益：{_fmt_pct(st_real.get("sum_pct", 0))}<br>
          当前连亏状态：<b>{st_real.get("consec_losses", 0)} 笔</b>（满 3 笔自动半仓熔断）
        </div>
      </div>
    </div>

    <div class="sec">
      <h3>👑 90+ 老王验资主池明细（仅老王验资通过 + ≥90分入库）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票 / 信号日</th><th>得分 / 形态</th><th>老王验资</th><th>状态 / 吸价</th><th>🎯 卖7·T+5</th><th>👑 卖10·T+5</th></tr></thead>
          <tbody>{_rows_html(top_items)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h3>🧪 暗盘复活对照池明细（非核心形态 + 老王真金盲测）</h3>
      <div class="tbox">
        <table>
          <thead><tr><th>股票 / 信号日</th><th>得分 / 形态</th><th>老王验资</th><th>状态 / 吸价</th><th>🎯 卖7·T+5</th><th>👑 卖10·T+5</th></tr></thead>
          <tbody>{_rows_html(rev_items)}</tbody>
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

    pool_list, add_90, add_rev = ingest_from_dashboard_data(pool_list, data_obj)
    pool_list = settle_pool_entries(pool_list)

    top_items = [x for x in pool_list if isinstance(x, dict) and x.get("track_group", "TOP90_LW") == "TOP90_LW"]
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
        "version": "V18.0",
        "updated_at": now_ts,
        "stats_top90": calc_group_stats(top_items),
        "stats_revival": calc_group_stats(rev_items),
        "stats_real_ledger": stats_real,
        "records": pool_list[:150],
    }

    save_json(FORWARD_POOL_FILE, pool_list)
    save_json(FORWARD_RECORDS_FILE, records_obj)
    render_forward_html(records_obj, pool_list, ledger_list)
    print(
        f"✅ V18.0 前向追踪结算完成：新入90+主池 {add_90} 只 / 暗盘对照 {add_rev} 只 ｜ 主池共 {len(top_items)} 只 / 实盘账本 {len(ledger_list)} 笔 -> 已生成 {FORWARD_HTML_OUT}",
        flush=True,
    )


if __name__ == "__main__":
    main()