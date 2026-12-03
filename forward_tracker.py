import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98

DATA_FILE = "docs/data.json"
RECORDS_FILE = "forward_records.json"
LEDGER_FILE = "trade_ledger.json"
HTML_OUT = "docs/forward.html"
JSON_OUT = "docs/forward_summary.json"

FEE_PCT = 0.20
SLIP_PCT = 0.25
TOP90_MIN_SCORE = 90

REVIVAL_SUB_CN = {
    "REV_XI": "🟡 提纯[吸]+老王暗盘",
    "REV_TU": "🔵 提纯[突]+老王暗盘",
    "REV_BOX": "📦 箱体倍阳+老王暗盘",
    "REV_6L_DIQI": "🔥 6灯过热底→启+老王暗盘",
    "REV_DRAGON_ZT": "🐉 低位首板/龙头+老王暗盘",
    "REV_OTHER_KW": "⚡ 其他共振+老王暗盘",
}


def _sf(v, d=0.0):
    try:
        if v is None or v == "":
            return d
        x = float(v)
        return d if (x != x) else x
    except Exception:
        return d


def _parse_wan(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    n = float(m.group(0))
    return n * 10000.0 if "亿" in s else n


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def is_lw_verified_pass(r: dict) -> tuple:
    """
    严格老王真金验资判别（1:1 对齐前端）：
    必须有真实老王明/暗盘数据，且满足「明暗双入」或「真明砸暗吸」；
    返回 (passed: bool, label: str, mp_wan: float, ap_wan: float)
    """
    mp_raw = r.get("lw_mingpan") if r.get("lw_mingpan") not in (None, "") else r.get("signal_lw_mp")
    ap_raw = r.get("lw_anpan") if r.get("lw_anpan") not in (None, "") else r.get("signal_lw_ap")
    mp_w, ap_w = _parse_wan(mp_raw), _parse_wan(ap_raw)
    if mp_w is None and ap_w is None:
        return False, "未验老王", 0.0, 0.0
    m = mp_w or 0.0
    a = ap_w or 0.0
    if m > 0 and a < 0:
        return False, "明拉暗砸诱多", m, a
    if m > 0 and a > 0:
        return True, "明暗双入", m, a
    if a > 0 and ((m + a >= 0) or (a >= abs(m) * 0.55)):
        return True, "真明砸暗吸", m, a
    return False, "资金未达标", m, a


def classify_forward_track(r: dict) -> tuple:
    """
    严格分流到两大前向追踪轨道（严禁未过老王验资的股票混入任何最终池！）：
    返回 (track, sub_type, tier_label) 或 (None, None, reason)
    - track='V17_CORE': 👑 V17.0 主战双核 90+ 老王终审池（3~4灯启 / 3~5灯底→启 + 90分+ + 老王通过 + 非亏 + 非爆天量）
    - track='DARKPOOL_REVIVAL': 🧪 暗盘复活对照池（被 V17.0 踢掉的 吸/突/箱体/6灯底启/首板龙头，且通过老王真金验资）
    """
    if not isinstance(r, dict):
        return None, None, "无效记录"
    pt = str(r.get("pool_type") or "DIAG").strip()
    if pt in ("COIL_PREP", "DIAG"):
        return None, None, "预备或普通体检不入池"
    if r.get("is_loss") or r.get("has_fatal_risk"):
        return None, None, "亏损或排雷拦截"

    lw_ok, lw_lbl, _, _ = is_lw_verified_pass(r)
    if not lw_ok:
        return None, None, f"未过老王验资({lw_lbl})"

    ln = int(_sf(r.get("lights"), 0))
    rk = int(_sf(r.get("rank_score"), _sf(r.get("focus_score"), 0)))
    vr5 = r.get("vol_ratio5")
    is_over_vol = (vr5 is not None and _sf(vr5, 1.5) > 3.0)
    hw = str(r.get("hit_word") or "").strip()

    # 轨道1：V17.0 主战双核（严格 90 分+ 且 老王验资通过！）
    if pt == "LOW_QI" and (3 <= ln <= 4) and (not is_over_vol):
        if rk >= TOP90_MIN_SCORE:
            return "V17_CORE", "S_LOW_QI", "👑 S级·3~4灯启(90+)"
        return None, None, f"S级分数{rk}<90未入终池"
    if pt == "DI_TO_QI" and (3 <= ln <= 5) and (not is_over_vol):
        if rk >= TOP90_MIN_SCORE:
            return "V17_CORE", "A_DI_TO_QI", "🔥 A级·3~5灯底→启(90+)"
        return None, None, f"A级分数{rk}<90未入终池"

    # 轨道2：🧪 暗盘复活对照池（被 V17.0 踢掉的弱势/过热形态，但已过老王真金验资，零成本A/B盲测）
    if rk < 75:
        return None, None, f"综合分{rk}<75不进复活观察"
    if pt == "DI_TO_QI" and ln >= 6:
        return "DARKPOOL_REVIVAL", "REV_6L_DIQI", REVIVAL_SUB_CN["REV_6L_DIQI"]
    if pt == "BOX_BREAK":
        return "DARKPOOL_REVIVAL", "REV_BOX", REVIVAL_SUB_CN["REV_BOX"]
    if pt == "DRAGON":
        return "DARKPOOL_REVIVAL", "REV_DRAGON_ZT", REVIVAL_SUB_CN["REV_DRAGON_ZT"]
    if pt == "KW_RES":
        if hw == "吸":
            return "DARKPOOL_REVIVAL", "REV_XI", REVIVAL_SUB_CN["REV_XI"]
        if hw == "突":
            return "DARKPOOL_REVIVAL", "REV_TU", REVIVAL_SUB_CN["REV_TU"]
        return "DARKPOOL_REVIVAL", "REV_OTHER_KW", REVIVAL_SUB_CN["REV_OTHER_KW"]
    return None, None, "不在追踪形态范围内"


def ingest_from_dashboard_state(records: list, state_data: dict, today_str: str) -> int:
    """将 docs/data.json 中新验资通过的股票静默归档到 forward_records.json（按 signal_date+code+track 去重）"""
    if not isinstance(state_data, dict):
        return 0
    rows = state_data.get("rows") if isinstance(state_data.get("rows"), list) else []
    trade_date = str(state_data.get("trade_date") or state_data.get("tech_date") or today_str)[:10]
    existing_keys = {
        f"{x.get('signal_date')}|{x.get('code')}|{x.get('track', 'V17_CORE')}"
        for x in records if isinstance(x, dict)
    }
    added = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        track, sub_type, tier_label = classify_forward_track(r)
        if not track:
            continue
        sig_date = str(r.get("signal_date") or r.get("tech_date") or trade_date).strip()[:10]
        if not sig_date:
            sig_date = trade_date
        sig_close = round(_sf(r.get("signal_close"), _sf(r.get("tech_close"), _sf(r.get("price"), 0.0))), 2)
        if sig_close <= 0:
            continue
        key = f"{sig_date}|{code}|{track}"
        if key in existing_keys:
            continue
        _, lw_lbl, mp_w, ap_w = is_lw_verified_pass(r)
        records.append({
            "id": f"FWD_{sig_date.replace('-', '')}_{code}_{'C' if track == 'V17_CORE' else 'R'}",
            "track": track,
            "sub_type": sub_type,
            "tier_label": tier_label,
            "signal_date": sig_date,
            "code": code,
            "name": str(r.get("name") or code),
            "industry": str(r.get("real_industry") or "主板"),
            "pool_type": str(r.get("pool_type") or ""),
            "hit_word": str(r.get("hit_word") or ""),
            "lights": int(_sf(r.get("lights"), 0)),
            "rank_score": int(_sf(r.get("rank_score"), _sf(r.get("focus_score"), 0))),
            "signal_close": sig_close,
            "lw_label": lw_lbl,
            "lw_mp_wan": round(mp_w, 1),
            "lw_ap_wan": round(ap_w, 1),
            "status": "PENDING",
            "days_tracked": 0,
            "t1_open_pct": None,
            "fill_status": "PENDING",
            "entry_m7": None,
            "ret_s7_t5": None,
            "ret_s10_t5": None,
            "ret_m8_s7": None,
            "raw_t5_ret": None,
            "max_up_5d": None,
            "max_dn_5d": None,
            "exit_reason_s7": "",
            "daily_closes": [],
            "updated_at": "",
        })
        existing_keys.add(key)
        added += 1
    return added


def _ret(px: float, entry: float) -> float:
    return (px / max(entry, 1e-6) - 1.0) * 100.0 - FEE_PCT


def _sim_sell7_t5_bars(entry: float, post_bars: list) -> tuple:
    """在买入日之后的交易日列表 post_bars=[{o,h,l,c,prev_c}, ...] 上模拟对称 卖7·T+5"""
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    sold_half, r_a = False, 0.0
    for d, b in enumerate(post_bars[:5], start=1):
        o, h, l, c, pc = b["o"], b["h"], b["l"], b["c"], b["prev_c"]
        is_zt = (pc > 0 and ((c - pc) / pc) >= 0.095 and abs(c - h) <= max(0.015, c * 0.002))
        fl = be02 if sold_half else sl45
        if l <= fl and (not is_zt):
            rb = _ret(min(o, fl), entry)
            return round((0.5 * r_a + 0.5 * rb) if sold_half else rb, 2), ("余半保本" if sold_half else "触-4.5%损"), True
        if (not sold_half) and h >= tp30:
            sold_half = True
            r_a = _ret(max(o, tp30), entry)
        if is_zt:
            if d == 5:
                rb = _ret(c, entry)
                return round((0.5 * r_a + 0.5 * rb) if sold_half else rb, 2), "涨停满T+5", True
            continue
        if sold_half and h >= tp70 and d >= 2:
            return round(0.5 * r_a + 0.5 * _ret(max(o, tp70), entry), 2), "触+7%全清", True
        if d == 5:
            rb = _ret(c, entry)
            return round((0.5 * r_a + 0.5 * rb) if sold_half else rb, 2), "满T+5清仓", True
    if not post_bars:
        return None, "待次日", False
    last_c = post_bars[-1]["c"]
    rb = _ret(last_c, entry)
    return round((0.5 * r_a + 0.5 * rb) if sold_half else rb, 2), f"持仓中(T+{len(post_bars)}/5)", False


def _sim_sell10_t5_bars(entry: float, post_bars: list) -> tuple:
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp25, tp50, tp60 = round(entry * 1.025, 2), round(entry * 1.050, 2), round(entry * 1.060, 2)
    arm_be = False
    for d, b in enumerate(post_bars[:5], start=1):
        o, h, l, c, pc = b["o"], b["h"], b["l"], b["c"], b["prev_c"]
        is_zt = (pc > 0 and ((c - pc) / pc) >= 0.095 and abs(c - h) <= max(0.015, c * 0.002))
        fl = be02 if arm_be else sl45
        if l <= fl and (not is_zt):
            return round(_ret(min(o, fl), entry), 2), True
        if d >= 2 and h >= tp60 and (not is_zt):
            return round(_ret(max(o, tp50 if c < tp50 else c), entry), 2), True
        if h >= tp25 and c >= entry * 1.005:
            arm_be = True
        if d == 5:
            return round(_ret(c, entry), 2), True
    if not post_bars:
        return None, False
    return round(_ret(post_bars[-1]["c"], entry), 2), False


def evaluate_record_with_kline(rec: dict, bars: list, now_str: str) -> dict:
    """
    bars: list of dict(date, o, h, l, c) sorted ascending.
    严格按 signal_date 之后的真实日K计算 T+1 撮合与 T+1..T+5 卖7/卖10实盘战绩。
    """
    sig_d = str(rec.get("signal_date") or "")[:10]
    sig_c = _sf(rec.get("signal_close"))
    if not sig_d or sig_c <= 0 or not bars:
        return rec

    after = [b for b in bars if str(b.get("date") or "")[:10] > sig_d]
    if not after:
        rec["status"] = "PENDING"
        rec["days_tracked"] = 0
        rec["updated_at"] = now_str
        return rec

    # T+1 买入日（after[0]）
    b1 = after[0]
    o1, h1, l1, c1 = float(b1["o"]), float(b1["h"]), float(b1["l"]), float(b1["c"])
    op_pct = round((o1 - sig_c) / sig_c * 100.0, 2)
    rec["t1_open_pct"] = op_pct
    is_one_word_zt = (op_pct >= 9.5 and abs(h1 - l1) <= max(0.01, c1 * 0.001))
    open_ok = (not is_one_word_zt) and (-3.0 <= op_pct <= 1.0)
    dip15 = round(sig_c * 0.985, 2)

    # 买后 T+1..T+5 交易日列表（以 T+1 买日后的次日 after[1:] 起算）
    post_bars = []
    for k in range(1, min(len(after), 6)):
        prev_c = float(after[k - 1]["c"])
        post_bars.append({
            "date": after[k]["date"],
            "o": float(after[k]["o"]),
            "h": float(after[k]["h"]),
            "l": float(after[k]["l"]),
            "c": float(after[k]["c"]),
            "prev_c": prev_c,
        })

    # 记录原始收盘涨幅轨迹（相对 sig_c）方便直观复盘
    rec["days_tracked"] = len(post_bars)
    rec["daily_closes"] = [round((float(x["c"]) / sig_c - 1.0) * 100.0, 2) for x in after[:6]]
    if after:
        rec["raw_t5_ret"] = round((float(after[min(len(after) - 1, 5)]["c"]) / sig_c - 1.0) * 100.0, 2)
        rec["max_up_5d"] = round((max(float(x["h"]) for x in after[:6]) / sig_c - 1.0) * 100.0, 2)
        rec["max_dn_5d"] = round((min(float(x["l"]) for x in after[:6]) / sig_c - 1.0) * 100.0, 2)

    if not open_ok:
        rec["fill_status"] = "SKIP_HIGH_OPEN" if op_pct > 1.0 else "SKIP_NUKE_OPEN"
        rec["exit_reason_s7"] = f"开盘{op_pct:+.1f}%超窗放弃"
        rec["status"] = "CLOSED"
        rec["updated_at"] = now_str
        return rec

    filled_dip = (l1 <= dip15)
    # 计算 M8 双枪（开盘买半 + 回踩补半）
    if filled_dip:
        entry_m7 = min(h1, round(min(o1, dip15) * (1.0 + SLIP_PCT / 100.0), 2))
        rec["fill_status"] = "FILLED_DIP15"
        rec["entry_m7"] = entry_m7
        r7, why7, done7 = _sim_sell7_t5_bars(entry_m7, post_bars)
        r10, done10 = _sim_sell10_t5_bars(entry_m7, post_bars)
        rec["ret_s7_t5"] = r7
        rec["ret_s10_t5"] = r10
        rec["exit_reason_s7"] = why7
        avg_m8 = round(0.5 * o1 + 0.5 * entry_m7, 2)
        rm8, _, _ = _sim_sell7_t5_bars(avg_m8, post_bars)
        rec["ret_m8_s7"] = rm8
        rec["status"] = "CLOSED" if (done7 and done10) or len(post_bars) >= 5 else "OPEN"
    else:
        # 次日开盘合格但直接向上未踩 -1.5%（M7 踏空，M8 吃到首半底仓！）
        rec["fill_status"] = "MISSED_STRAIGHT_UP"
        rec["entry_m7"] = None
        rm8, why_m8, done_m8 = _sim_sell7_t5_bars(o1, post_bars)
        rec["ret_m8_s7"] = rm8
        rec["exit_reason_s7"] = f"直拉未踩-1.5%(M8首半:{rm8:+.1f}%)" if rm8 is not None else "直拉未踩-1.5%(M7踏空)"
        rec["status"] = "CLOSED" if done_m8 or len(post_bars) >= 5 else "OPEN"

    rec["updated_at"] = now_str
    return rec


def _calc_pool_stats(recs: list, ret_key: str = "ret_s7_t5") -> dict:
    vals = [float(r[ret_key]) for r in recs if r.get("status") == "CLOSED" and r.get(ret_key) is not None]
    if not vals:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "worst": 0.0, "best": 0.0, "max_cl": 0}
    wins = [v for v in vals if v > 0]
    losses = [v for v in vals if v <= 0]
    pf = round(sum(wins) / max(abs(sum(losses)), 1e-6), 2) if losses else 9.99
    max_cl, cur = 0, 0
    for v in vals:
        if v <= 0:
            cur += 1
            max_cl = max(max_cl, cur)
        else:
            cur = 0
    return {
        "cnt": len(vals),
        "win": round(len(wins) / len(vals) * 100.0, 1),
        "avg": round(sum(vals) / len(vals), 2),
        "pf": min(pf, 9.99),
        "worst": round(min(vals), 2),
        "best": round(max(vals), 2),
        "max_cl": max_cl,
    }


def _revival_verdict(st: dict) -> tuple:
    cnt, win, avg = st["cnt"], st["win"], st["avg"]
    if cnt < 20:
        return f"⏳ 样本积累中 ({cnt}/30笔)", "wait"
    if win >= 70.0 and avg >= 1.20:
        return "✅ 暗盘平反成功！建议回归主战", "good"
    if win >= 58.0 and avg >= 0.50:
        return "🟡 暗盘有效·可作轻仓副攻", "warn"
    return "❌ 暗盘也救不了·彻底死心", "bad"


def build_summary_and_html(records: list, ledger: list, now_bj: datetime.datetime) -> dict:
    # 兼容老记录补齐 track 字段
    for r in records:
        if "track" not in r:
            r["track"] = "V17_CORE"

    core_recs = sorted([r for r in records if r.get("track") == "V17_CORE"], key=lambda x: str(x.get("signal_date") or ""), reverse=True)
    rev_recs = sorted([r for r in records if r.get("track") == "DARKPOOL_REVIVAL"], key=lambda x: str(x.get("signal_date") or ""), reverse=True)

    # 1) 主战双核统计
    core_summary = {
        "total": len(core_recs),
        "open_cnt": sum(1 for r in core_recs if r.get("status") in ("PENDING", "OPEN")),
        "m7_s7": _calc_pool_stats(core_recs, "ret_s7_t5"),
        "m7_s10": _calc_pool_stats(core_recs, "ret_s10_t5"),
        "m8_s7": _calc_pool_stats(core_recs, "ret_m8_s7"),
        "s_tier": _calc_pool_stats([r for r in core_recs if r.get("sub_type") == "S_LOW_QI"], "ret_s7_t5"),
        "a_tier": _calc_pool_stats([r for r in core_recs if r.get("sub_type") == "A_DI_TO_QI"], "ret_s7_t5"),
    }

    # 2) 🧪 暗盘复活对照池分形态判决表
    rev_groups = []
    for sk, cn in REVIVAL_SUB_CN.items():
        sub = [r for r in rev_recs if r.get("sub_type") == sk]
        st7 = _calc_pool_stats(sub, "ret_s7_t5")
        st10 = _calc_pool_stats(sub, "ret_s10_t5")
        v_txt, v_cls = _revival_verdict(st7)
        rev_groups.append({
            "key": sk, "name": cn, "total": len(sub),
            "s7": st7, "s10": st10, "verdict": v_txt, "verdict_cls": v_cls,
        })
    rev_all_s7 = _calc_pool_stats(rev_recs, "ret_s7_t5")

    # 3) 💼 个人实盘交割单统计
    clean_ledger = [x for x in (ledger or []) if isinstance(x, dict) and x.get("net_pct") is not None]
    l_vals = [float(x["net_pct"]) for x in clean_ledger]
    l_wins = [v for v in l_vals if v > 0]
    l_losses = [v for v in l_vals if v <= 0]
    consec_losses = 0
    for v in l_vals:
        if v <= 0:
            consec_losses += 1
        else:
            break
    # 按时间正序画实盘净值曲线（10万起步，单笔默认35%模拟映射）
    eq = 100000.0
    eq_curve = []
    for tr in reversed(clean_ledger):
        eq = round(eq * (1.0 + float(tr["net_pct"]) * 0.35 / 100.0), 1)
        eq_curve.append([str(tr.get("sell_date") or tr.get("closed_at") or "")[:10], eq])

    ledger_summary = {
        "cnt": len(l_vals),
        "win": round(len(l_wins) / len(l_vals) * 100.0, 1) if l_vals else 0.0,
        "avg": round(sum(l_vals) / len(l_vals), 2) if l_vals else 0.0,
        "sum_pct": round(sum(l_vals), 2) if l_vals else 0.0,
        "pf": round(sum(l_wins) / max(abs(sum(l_losses)), 1e-6), 2) if l_losses else (9.99 if l_wins else 0.0),
        "consec_losses": consec_losses,
        "streak_alert": consec_losses >= 3,
        "curve": eq_curve,
    }

    summary = {
        "generated_at": now_bj.strftime("%Y-%m-%d %H:%M"),
        "core_summary": core_summary,
        "revival_summary": {"total": len(rev_recs), "all_s7": rev_all_s7, "groups": rev_groups},
        "ledger_summary": ledger_summary,
        "core_rows": core_recs[:120],
        "revival_rows": rev_recs[:120],
        "ledger_rows": clean_ledger[:120],
    }
    return summary


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V17.1 前向追踪 &amp; 暗盘复活对照池 &amp; 实盘交割单</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #070b14; color: #e2e8f0; padding: 10px; }
    .wrap { max-width: 1320px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 12px 14px; background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; margin-bottom: 10px; }
    h1 { font-size: 16.5px; margin: 0; color: #facc15; }
    .meta { font-size: 11.6px; color: #94a3b8; margin-top: 3px; }
    .btn { border: none; border-radius: 8px; padding: 7px 11px; font-size: 12px; font-weight: 700; cursor: pointer; text-decoration: none; background: #2563eb; color: #fff; display: inline-flex; align-items: center; gap: 4px; }
    .btn-ai { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; }
    .top-acts { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .copy-toast { display: none; padding: 8px 11px; margin-bottom: 10px; border-radius: 9px; background: rgba(22,163,74,0.2); border: 1px solid #4ade80; color: #bbf7d0; font-size: 12px; font-weight: 700; }
    .copy-toast.show { display: block; }
    .tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 7px 13px; font-size: 12.2px; font-weight: 800; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .card { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 10px; }
    .card h2 { margin: 0 0 8px 0; font-size: 14.5px; color: #f8fafc; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    @media (max-width: 720px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #141d2e; border: 1px solid #26344d; border-radius: 10px; padding: 9px 10px; }
    .kpi .k { font-size: 11px; color: #94a3b8; font-weight: 700; }
    .kpi .v { font-size: 18px; font-weight: 900; margin: 3px 0; color: #facc15; }
    .kpi .s { font-size: 10.6px; color: #cbd5e1; line-height: 1.4; }
    .tbl-box { overflow-x: auto; border: 1px solid #1e293b; border-radius: 9px; margin-bottom: 8px; }
    table { width: 100%; border-collapse: collapse; min-width: 600px; font-size: 11.8px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1b2538; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td.left, th.left { text-align: left; }
    .up { color: #f87171; font-weight: 800; }
    .down { color: #4ade80; font-weight: 800; }
    .gold { color: #facc15; font-weight: 800; }
    .pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.6px; font-weight: 800; }
    .pill.good { background: rgba(22,163,74,0.22); color: #86efac; border: 1px solid #4ade80; }
    .pill.warn { background: rgba(217,119,6,0.22); color: #fde68a; border: 1px solid #f59e0b; }
    .pill.bad { background: rgba(220,38,38,0.24); color: #fca5a5; border: 1px solid #ef4444; }
    .pill.wait { background: rgba(37,99,235,0.2); color: #93c5fd; border: 1px solid #60a5fa; }
    .note { background: rgba(30,58,138,0.22); border: 1px solid #263859; border-radius: 9px; padding: 8px 11px; font-size: 12px; color: #cbd5e1; line-height: 1.6; margin-bottom: 10px; }
    .chart-box { width: 100%; height: 240px; margin-bottom: 10px; }
    .ai-box-hd { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .ai-textarea { width: 100%; height: 210px; background: #070b14; color: #cbd5e1; border: 1px solid #334155; border-radius: 9px; padding: 10px; font-size: 11.2px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; -webkit-user-select: text; user-select: text; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📊 V17.1 前向实盘追踪 · 🧪 暗盘复活对照池 · 💼 实盘交割单</h1>
        <div class="meta" id="metaLine">--</div>
      </div>
      <div class="top-acts">
        <button class="btn btn-ai" id="btnCopyAi" onclick="copyAiDigest()">📋 一键复制给AI分析</button>
        <a class="btn" href="./index.html">← 返回盯盘首页</a>
      </div>
    </div>
    <div id="copyToast" class="copy-toast"></div>

    <div class="tabs">
      <button class="tab active" id="tabCore" onclick="setTab('core')">🏆 V17.0 主战前向池 (<span id="cntCore">0</span>)</button>
      <button class="tab" id="tabRev" onclick="setTab('revival')">🧪 暗盘复活对照池 (<span id="cntRev">0</span>)</button>
      <button class="tab" id="tabLed" onclick="setTab('ledger')">💼 我的实盘交割单 (<span id="cntLed">0</span>)</button>
    </div>

    <div id="paneCore">
      <div class="card">
        <h2>🏆 V17.0 主战双核（90分+ &amp; 老王验资通过）真实前向战绩</h2>
        <div class="note">严格规则：仅收录通过 <b>老王明暗双入 / 真明砸暗吸</b> 且综合分 <b>≥ 90 分</b> 的 V17.0 终极双核（👑3~4灯启 / 🔥3~5灯底→启），收盘自动按 T+1~T+5 实盘扣滑点规则记账，彻底杜绝任何事后诸葛亮！</div>
        <div class="kpis" id="coreKpis"></div>
        <div class="tbl-box"><table>
          <thead><tr><th>信号日</th><th class="left">股票 / 梯队</th><th>评分 / 老王</th><th>T+1开盘</th><th>撮合状态</th><th>卖7·T+5</th><th>卖10·T+5</th><th>M8双枪</th><th>5日最高/最深</th><th>退出说明</th></tr></thead>
          <tbody id="coreTbody"></tbody>
        </table></div>
      </div>
    </div>

    <div id="paneRev" style="display:none;">
      <div class="card">
        <h2>🧪 暗盘复活对照池（零成本 A/B 盲测：被 V17 踢掉的票 + 老王真金暗盘到底准不准？）</h2>
        <div class="note">这里静默收录被 V17.0 剔除的 <b>提纯[吸] / 提纯[突] / 箱体倍阳 / 6灯底→启 / 低位首板龙头</b> 中<b>通过老王验资</b>的样本（不发买入提示、不花一分钱真钱）。满 20~30 笔完结样本后自动给出「平反回归」或「彻底死心」判决！</div>
        <div class="tbl-box"><table>
          <thead><tr><th class="left">被踢形态 + 老王暗盘</th><th>收录(完结)</th><th>卖7·T+5 胜率</th><th>卖7·T+5 均益</th><th>卖7 盈亏比</th><th>卖10·T+5 胜/均</th><th>自动判决</th></tr></thead>
          <tbody id="revGroupTbody"></tbody>
        </table></div>
        <div class="tbl-box"><table>
          <thead><tr><th>信号日</th><th class="left">股票 / 原形态</th><th>评分 / 老王</th><th>T+1开盘</th><th>撮合状态</th><th>卖7·T+5</th><th>卖10·T+5</th><th>5日最高/最深</th><th>结果说明</th></tr></thead>
          <tbody id="revRowTbody"></tbody>
        </table></div>
      </div>
    </div>

    <div id="paneLed" style="display:none;">
      <div class="card">
        <h2>💼 我的实盘交割单（读取 trade_ledger.json · 连亏 3 笔自动联动半仓熔断）</h2>
        <div class="kpis" id="ledKpis"></div>
        <div id="ledChart" class="chart-box" style="display:none;"></div>
        <div class="tbl-box"><table>
          <thead><tr><th>买入日</th><th>卖出日</th><th class="left">股票 / 形态</th><th>买入价 → 卖出价</th><th>持有</th><th>扣费实盘净盈亏</th><th class="left">平仓备注</th></tr></thead>
          <tbody id="ledTbody"></tbody>
        </table></div>
      </div>
    </div>

    <div class="card">
      <div class="ai-box-hd">
        <h2 style="margin:0;">🤖 AI 专用前向追踪与暗盘复活摘要（底部双保险）</h2>
        <div class="top-acts">
          <button class="btn btn-ai" id="btnCopyAiBot" onclick="copyAiDigest()">📋 一键复制全部</button>
          <button class="btn" style="background:#334155;" onclick="selectAiBox()">✅ 全选文本框</button>
        </div>
      </div>
      <textarea id="aiDigestBox" class="ai-textarea" readonly onclick="this.select()"></textarea>
    </div>
  </div>
<script>
const RPT = __REPORT_JSON__;
let CUR_TAB = "core";
let LED_CHART = null;

function fp(v) {
  if (v === null || v === undefined) return "-";
  const n = Number(v);
  return `<span class="${n > 0 ? 'up' : (n < 0 ? 'down' : '')}">${n >= 0 ? '+' : ''}${n.toFixed(2)}%</span>`;
}
function fillCn(s) {
  const mp = { FILLED_DIP15: "🟢踩-1.5%成交", MISSED_STRAIGHT_UP: "🚀直拉踏空(M8首半)", SKIP_HIGH_OPEN: "🛑高开>+1%放弃", SKIP_NUKE_OPEN: "💣低开<-3%躲雷", PENDING: "⏳待T+1开盘" };
  return mp[s] || s || "-";
}

function setTab(t) {
  CUR_TAB = t;
  [["core", "tabCore", "paneCore"], ["revival", "tabRev", "paneRev"], ["ledger", "tabLed", "paneLed"]].forEach(([k, tid, pid]) => {
    document.getElementById(tid).classList.toggle("active", k === t);
    document.getElementById(pid).style.display = (k === t) ? "block" : "none";
  });
  if (t === "ledger" && LED_CHART) setTimeout(() => LED_CHART.resize(), 40);
}

function renderAll() {
  document.getElementById("metaLine").textContent = `更新时间：${RPT.generated_at} ｜ 严格扣 0.20% 双边费 + 0.25% 低吸滑点 ｜ 仅老王验资通过才入池`;
  const cs = RPT.core_summary || {}, rs = RPT.revival_summary || {}, ls = RPT.ledger_summary || {};
  document.getElementById("cntCore").textContent = cs.total || 0;
  document.getElementById("cntRev").textContent = rs.total || 0;
  document.getElementById("cntLed").textContent = ls.cnt || 0;

  document.getElementById("coreKpis").innerHTML = `
    <div class="kpi"><div class="k">V17主战归档(完结)</div><div class="v">${cs.total || 0} (${(cs.m7_s7||{}).cnt || 0})</div><div class="s">追踪中 ${cs.open_cnt || 0} 只 · 90+老王终审</div></div>
    <div class="kpi"><div class="k">M7纯低吸 · 卖7T+5</div><div class="v">${(cs.m7_s7||{}).win || 0}%</div><div class="s">均益 ${fp((cs.m7_s7||{}).avg)} · PF ${(cs.m7_s7||{}).pf || 0}</div></div>
    <div class="kpi"><div class="k">M7纯低吸 · 卖10T+5</div><div class="v">${(cs.m7_s10||{}).win || 0}%</div><div class="s">均益 ${fp((cs.m7_s10||{}).avg)} · PF ${(cs.m7_s10||{}).pf || 0}</div></div>
    <div class="kpi"><div class="k">M8防踏空双枪 · 卖7T+5</div><div class="v">${(cs.m8_s7||{}).win || 0}%</div><div class="s">均益 ${fp((cs.m8_s7||{}).avg)} · 完结 ${(cs.m8_s7||{}).cnt || 0} 笔</div></div>
  `;

  const cRows = RPT.core_rows || [];
  document.getElementById("coreTbody").innerHTML = cRows.length ? cRows.map(r => `<tr>
    <td>${r.signal_date}</td>
    <td class="left"><b>${r.name}(${r.code})</b><br><span style="font-size:10.5px;color:#94a3b8;">${r.tier_label} · ${r.lights}灯</span></td>
    <td><b class="gold">${r.rank_score}分</b><br><span style="font-size:10.5px;color:#86efac;">${r.lw_label}</span></td>
    <td>${fp(r.t1_open_pct)}</td><td>${fillCn(r.fill_status)}</td>
    <td>${fp(r.ret_s7_t5)}</td><td>${fp(r.ret_s10_t5)}</td><td>${fp(r.ret_m8_s7)}</td>
    <td>${fp(r.max_up_5d)} / ${fp(r.max_dn_5d)}</td><td>${r.exit_reason_s7 || r.status}</td>
  </tr>`).join("") : `<tr><td colspan="10" style="padding:20px;color:#94a3b8;">暂无 V17.0 主战 90+ 老王验资归档记录（验完老王且 ≥90 分的 3~4灯启 / 3~5灯底→启 会自动入池）</td></tr>`;

  document.getElementById("revGroupTbody").innerHTML = (rs.groups || []).map(g => `<tr>
    <td class="left"><b>${g.name}</b></td><td>${g.total} (${g.s7.cnt})</td>
    <td><b class="gold">${g.s7.win}%</b></td><td>${fp(g.s7.avg)}</td><td>${g.s7.pf}</td>
    <td>${g.s10.win}% / ${fp(g.s10.avg)}</td><td><span class="pill ${g.verdict_cls}">${g.verdict}</span></td>
  </tr>`).join("");

  const rRows = RPT.revival_rows || [];
  document.getElementById("revRowTbody").innerHTML = rRows.length ? rRows.map(r => `<tr>
    <td>${r.signal_date}</td>
    <td class="left"><b>${r.name}(${r.code})</b><br><span style="font-size:10.5px;color:#94a3b8;">${r.tier_label} · ${r.lights}灯</span></td>
    <td><b>${r.rank_score}分</b><br><span style="font-size:10.5px;color:#86efac;">${r.lw_label}</span></td>
    <td>${fp(r.t1_open_pct)}</td><td>${fillCn(r.fill_status)}</td>
    <td>${fp(r.ret_s7_t5)}</td><td>${fp(r.ret_s10_t5)}</td>
    <td>${fp(r.max_up_5d)} / ${fp(r.max_dn_5d)}</td><td>${r.exit_reason_s7 || r.status}</td>
  </tr>`).join("") : `<tr><td colspan="9" style="padding:20px;color:#94a3b8;">暂无暗盘复活对照样本（当你验老王时，通过老王验资的 吸/突/箱体/6灯/首板 会自动静默记账）</td></tr>`;

  document.getElementById("ledKpis").innerHTML = `
    <div class="kpi"><div class="k">实盘完结交割单</div><div class="v">${ls.cnt || 0} 笔</div><div class="s">连续止损：<b>${ls.consec_losses || 0}</b> 笔${ls.streak_alert ? ' (⚠️触发半仓熔断)' : ' (正常)'}</div></div>
    <div class="kpi"><div class="k">实盘真实胜率</div><div class="v" style="color:#4ade80;">${ls.win || 0}%</div><div class="s">盈亏比 PF ${ls.pf || 0}</div></div>
    <div class="kpi"><div class="k">单笔平均净盈亏</div><div class="v">${fp(ls.avg)}</div><div class="s">已扣 0.20% 双边交易费</div></div>
    <div class="kpi"><div class="k">累计单笔净收益和</div><div class="v">${fp(ls.sum_pct)}</div><div class="s">来源：trade_ledger.json</div></div>
  `;

  const lRows = RPT.ledger_rows || [];
  document.getElementById("ledTbody").innerHTML = lRows.length ? lRows.map(x => `<tr>
    <td>${x.buy_date || "-"}</td><td>${x.sell_date || "-"}</td>
    <td class="left"><b>${x.name}(${x.code})</b> <span style="font-size:10.5px;color:#94a3b8;">${x.pool_type || ""}</span></td>
    <td>${Number(x.buy_price || 0).toFixed(2)} → ${Number(x.sell_price || 0).toFixed(2)}</td>
    <td>${x.hold_days ?? "-"}天</td><td>${fp(x.net_pct)}</td><td class="left">${x.note || ""}</td>
  </tr>`).join("") : `<tr><td colspan="7" style="padding:20px;color:#94a3b8;">暂无实盘平仓交割单（在首页「持仓」弹窗点「确认卖出并记入统计」后自动记录在此）</td></tr>`;

  if (typeof echarts !== "undefined" && Array.isArray(ls.curve) && ls.curve.length >= 2) {
    const chEl = document.getElementById("ledChart");
    chEl.style.display = "block";
    if (LED_CHART) LED_CHART.dispose();
    LED_CHART = echarts.init(chEl);
    LED_CHART.setOption({
      backgroundColor: "#0b0e14", tooltip: { trigger: "axis" },
      grid: { left: 54, right: 16, top: 18, bottom: 24 },
      xAxis: { type: "category", data: ls.curve.map(x => x[0]), axisLabel: { color: "#94a3b8", fontSize: 10 } },
      yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8", formatter: v => (v/10000).toFixed(2)+"万" }, splitLine: { lineStyle: { color: "#1b2230" } } },
      series: [{ name: "实盘净值推演", type: "line", smooth: true, data: ls.curve.map(x => x[1]), lineStyle: { width: 2.2, color: "#facc15" }, itemStyle: { color: "#facc15" } }]
    });
  }
  document.getElementById("aiDigestBox").value = buildAiDigestText();
}

function buildAiDigestText() {
  const cs = RPT.core_summary || {}, rs = RPT.revival_summary || {}, ls = RPT.ledger_summary || {};
  const L = [];
  L.push(`# V17.1 前向追踪 + 暗盘复活对照 + 实盘交割单摘要 (${RPT.generated_at})`);
  L.push(`\n## 1. V17.0 主战双核(90+老王终审) 前向战绩`);
  L.push(`- 归档:${cs.total}只(追踪中${cs.open_cnt}) | M7卖7T5(${cs.m7_s7.cnt}笔/${cs.m7_s7.win}%/${cs.m7_s7.avg}%/PF${cs.m7_s7.pf}) | M7卖10T5(${cs.m7_s10.cnt}笔/${cs.m7_s10.win}%/${cs.m7_s10.avg}%) | M8双枪(${cs.m8_s7.cnt}笔/${cs.m8_s7.win}%/${cs.m8_s7.avg}%)`);
  L.push(`\n## 2. 暗盘复活对照池（被V17踢掉形态 + 老王暗盘验证）`);
  (rs.groups || []).forEach(g => {
    L.push(`- ${g.name}: 收录${g.total}/完结${g.s7.cnt} | 卖7T5=${g.s7.win}%/${g.s7.avg}%(PF${g.s7.pf}) | 卖10T5=${g.s10.win}%/${g.s10.avg}% | 判决:${g.verdict}`);
  });
  L.push(`\n## 3. 个人实盘交割单`);
  L.push(`- 实盘${ls.cnt}笔 | 胜率${ls.win}% | 均益${ls.avg}% | 累计${ls.sum_pct}% | PF${ls.pf} | 当前连亏${ls.consec_losses}笔`);
  return L.join("\n");
}

function selectAiBox() {
  const box = document.getElementById("aiDigestBox");
  if (!box) return;
  box.scrollIntoView({ behavior: "smooth", block: "center" });
  box.focus(); box.select();
  try { box.setSelectionRange(0, box.value.length); } catch (_) {}
}

async function copyAiDigest() {
  const txt = buildAiDigestText();
  let ok = false;
  try { if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(txt); ok = true; } } catch (_) {}
  if (!ok) {
    try { const ta = document.createElement("textarea"); ta.value = txt; ta.style.position = "fixed"; ta.style.opacity = "0"; document.body.appendChild(ta); ta.focus(); ta.select(); ok = document.execCommand("copy"); ta.remove(); } catch (_) {}
  }
  const toast = document.getElementById("copyToast");
  if (toast) {
    toast.className = "copy-toast show";
    toast.textContent = ok ? `✅ 已复制前向追踪与暗盘复活摘要（${txt.length}字），直接粘贴发给 AI 即可！` : "⚠️ 已全选底部文本框，长按复制即可。";
  }
  if (!ok) selectAiBox();
  else ["btnCopyAi", "btnCopyAiBot"].forEach(id => { const b = document.getElementById(id); if (b) { const old = b.textContent; b.textContent = "✅ 已复制"; setTimeout(() => { b.textContent = old; }, 2200); } });
}

renderAll();
</script>
</body>
</html>
"""


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%Y-%m-%d %H:%M")
    print(f"📊 启动 V17.1 前向追踪 + 暗盘复活对照池引擎 ({now_str})...", flush=True)

    state_data = _load_json(DATA_FILE, {})
    records = _load_json(RECORDS_FILE, [])
    if not isinstance(records, list):
        records = []
    ledger = _load_json(LEDGER_FILE, [])
    if not isinstance(ledger, list):
        ledger = []

    added = ingest_from_dashboard_state(records, state_data, today_str)
    print(f"  本次新归档：{added} 条（总历史归档 {len(records)} 条）", flush=True)

    need_update = [r for r in records if r.get("status") != "CLOSED" and r.get("code")]
    codes_to_fetch = sorted({str(r["code"]).strip() for r in need_update})
    kline_cache = {}
    if codes_to_fetch:
        def _fetch_bars(code):
            df = v98.fetch_qq_kline(v98.code_to_symbol(code), days=35, qfq=True)
            if df is None or df.empty:
                return code, []
            bars = []
            for _, row in df.iterrows():
                bars.append({
                    "date": str(row["date"])[:10],
                    "o": float(row["open"]),
                    "h": float(row["high"]),
                    "l": float(row["low"]),
                    "c": float(row["close"]),
                })
            return code, bars

        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = [ex.submit(_fetch_bars, c) for c in codes_to_fetch]
            for fut in as_completed(futs):
                try:
                    c, bars = fut.result()
                    kline_cache[c] = bars
                except Exception:
                    pass

        for r in need_update:
            bars = kline_cache.get(str(r["code"]).strip()) or []
            if bars:
                evaluate_record_with_kline(r, bars, now_str)

    _save_json(RECORDS_FILE, records)
    summary = build_summary_and_html(records, ledger, now_bj)
    _save_json(JSON_OUT, summary)
    os.makedirs("docs", exist_ok=True)
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(summary, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(
        f"✅ V17.1 前向网页已生成：{HTML_OUT} | 主战 {summary['core_summary']['total']} 条 | 暗盘复活 {summary['revival_summary']['total']} 条 | 实盘交割 {summary['ledger_summary']['cnt']} 笔",
        flush=True,
    )


if __name__ == "__main__":
    main()