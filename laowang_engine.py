"""
laowang_engine.py — 老王明暗盘全周期统筹引擎（双策略共用独立服务 · V19.3）
================================================================================
20人顶级实战投研委员会工程定案：
1) 自动沉淀「当日盘中分钟轨迹」与「近7日历史日账本」到 laowang_history.json，零手动维护；
2) 为「🏆 四核波段系统」提供事件锚定三层无干扰透视：
   - 多日锚定层：超短买前仅看「启动日 + 今日」2天，持仓看「买入日至今」(最多2~3天)，仅长波段/长期自选看3~5天，只认资金拐点不做傻瓜累加；
   - 当日底线层(唯一一票否决权)：区分启动日(-1.8%红线)与低吸日(-1.5%~-3.0%黄灯缓冲带、≤-3.0%红线)；
   - 临盘扳机层(近5~15分钟动向)：强制防抖(间隔≥5分钟且新增成交≥200万)才亮承接方向灯；
   - 明确拆分为「①价格位置 / ②全天主力态度 / ③近10分钟动向」三行大白话，彻底根治临界点闪跳纠结。
3) 为「🔷 首板与起爆系统(V19.3)」原生对接：
   - T0 历史3日时间衰减暗盘前验：直接喂入 v19_3_core_strategy.eval_hist_dark_pool_3d；
   - 盘中 15分钟大段 × 3分钟小段波段差分：直接构建 L2Snapshot 喂入 L2WaveDiffEngine。
4) 所有参数集中放在 LAOWANG_CONFIG，日后微调只改这一处，全局自动生效。
"""

from __future__ import annotations

import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional

HISTORY_FILE = "laowang_history.json"

LAOWANG_CONFIG: Dict[str, Any] = {
    "ultrashort_prebuy_days": 2,    # 超短买前：仅看 启动日 + 今日 (2天)
    "ultrashort_hold_max_days": 3,  # 超短持仓：买入日至今，最多滚动 3天
    "swing_max_days": 5,            # 长波段/长期自选：最多 5天
    "keep_history_days": 7,         # 账本保留近7个交易日
    "max_intraday_points": 260,     # 单票单日最多保留260个分钟快照

    "t0_green_min_pct": 1.5,        # 启动日暗盘/合计 >= +1.5% 绿灯真流入
    "t0_red_veto_pct": -1.8,        # 启动日合计 <= -1.8% 红灯一票否决
    "t1_yellow_pct": -1.5,          # 低吸日 -1.5% ~ -3.0% 黄灯缓冲带
    "t1_red_veto_pct": -3.0,        # 低吸日 <= -3.0% 红灯一票否决
    "hold_red_veto_pct": -2.5,      # 持仓日破均价且 <= -2.5% 警示出逃
    "raw_outflow_veto_wan": -500.0, # 无成交额兜底时，流出 <= -500万 否决

    "min_interval_min": 5,          # 两次快照至少间隔 5 分钟
    "min_delta_amt_wan": 200.0,     # 期间新增成交额至少 200 万元
    "short_strong_ratio_pct": 8.0,  # 区间暗盘吸筹率 >= +8% 强承接
    "short_weak_ratio_pct": -5.0,   # 区间暗盘吸筹率 <= -5% 承接转弱
    "wash_offset_min_pct": 60.0,    # 明盘砸、暗盘接抵消率 >= 60% 良性洗盘
    "fresh_warn_min": 15,           # 距上次验老王超过 15 分钟提示复验
}


def parse_wan(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0))
    return round(num * 10000.0 if "亿" in s else num, 2)


def fmt_wan_cn(val: Optional[float]) -> str:
    if val is None:
        return "未查"
    f = float(val)
    sign = "+" if f > 0 else ("-" if f < 0 else "")
    af = abs(f)
    if af >= 10000.0:
        return f"{sign}{af / 10000.0:.2f}亿"
    return f"{sign}{af:.0f}万"


def _parse_hm_minutes(ts_str: str) -> Optional[int]:
    s = str(ts_str or "").strip()
    m = re.search(r"(\d{1,2}):(\d{2})", s)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _trade_min_gap(ts_old: str, ts_new: str) -> int:
    m1 = _parse_hm_minutes(ts_old)
    m2 = _parse_hm_minutes(ts_new)
    if m1 is None or m2 is None or m2 < m1:
        return 0
    t1 = 11 * 60 + 30
    t2 = 13 * 60
    raw = m2 - m1
    if m1 <= t1 and m2 >= t2:
        raw -= 90
    elif m1 <= t1 < m2 < t2:
        raw = t1 - m1
    elif t1 < m1 < t2 <= m2:
        raw = m2 - t2
    return max(0, raw)


def load_lw_history(path: str = HISTORY_FILE) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {"version": "V19.3", "stocks": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if isinstance(obj, dict) and isinstance(obj.get("stocks"), dict):
            return obj
    except Exception:
        pass
    return {"version": "V19.3", "stocks": {}}


def save_lw_history(hist_obj: Dict[str, Any], path: str = HISTORY_FILE) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(hist_obj, f, ensure_ascii=False, indent=2)


def record_lw_snapshot(
    hist_obj: Dict[str, Any],
    code: str,
    trade_date: str,
    ts_str: str,
    price: float,
    avg_price: float,
    amt_wan: float,
    mp_wan: Optional[float],
    ap_wan: Optional[float],
    high: Optional[float] = None,
    low: Optional[float] = None,
    is_limit_up: bool = False,
) -> Dict[str, Any]:
    """追加单次老王实时快照并同步更新当日日账本（保留历史轨迹点，绝不覆盖旧点）"""
    c = str(code or "").strip()
    if not c or (mp_wan is None and ap_wan is None):
        return hist_obj
    stocks = hist_obj.setdefault("stocks", {})
    node = stocks.setdefault(c, {"daily": {}, "intraday_date": "", "intraday": []})
    mp_v = round(float(mp_wan or 0.0), 2)
    ap_v = round(float(ap_wan or 0.0), 2)
    amt_v = round(max(float(amt_wan or 0.0), 0.0), 2)
    px_v = round(float(price or 0.0), 3)
    vw_v = round(float(avg_price or px_v or 0.0), 3)

    daily = node.setdefault("daily", {})
    daily[trade_date] = {
        "date": trade_date,
        "dark_net": ap_v,
        "bright_net": mp_v,
        "amt": amt_v,
        "price": px_v,
        "ts": ts_str,
    }
    keep_n = int(LAOWANG_CONFIG["keep_history_days"])
    if len(daily) > keep_n:
        for old_d in sorted(daily.keys())[:-keep_n]:
            daily.pop(old_d, None)

    if node.get("intraday_date") != trade_date:
        node["intraday_date"] = trade_date
        node["intraday"] = []

    pts: List[Dict[str, Any]] = node["intraday"]
    new_pt = {
        "ts": ts_str,
        "px": px_v,
        "vwap": vw_v,
        "amt": amt_v,
        "mp": mp_v,
        "ap": ap_v,
        "hi": round(float(high or px_v), 3),
        "lo": round(float(low or px_v), 3),
        "zt": bool(is_limit_up),
    }
    if pts and pts[-1].get("ts") == ts_str:
        pts[-1] = new_pt
    else:
        pts.append(new_pt)
        max_pts = int(LAOWANG_CONFIG["max_intraday_points"])
        if len(pts) > max_pts:
            node["intraday"] = pts[-max_pts:]

    return hist_obj


def get_recent_daily_for_sys2(hist_obj: Dict[str, Any], code: str, max_days: int = 3) -> List[Dict[str, float]]:
    """导出标准 1~3 日正序历史暗盘列表，直接喂给 v19_3_core_strategy.eval_hist_dark_pool_3d"""
    node = (hist_obj.get("stocks") or {}).get(str(code or "").strip())
    if not isinstance(node, dict):
        return []
    daily = node.get("daily") or {}
    if not isinstance(daily, dict) or not daily:
        return []
    out = []
    for d in sorted(daily.keys())[-max_days:]:
        row = daily[d]
        if not isinstance(row, dict):
            continue
        out.append({
            "date": d,
            "dark_net": float(row.get("dark_net") or 0.0),
            "bright_net": float(row.get("bright_net") or 0.0),
            "amt": float(row.get("amt") or 0.0),
        })
    return out


def get_intraday_points(hist_obj: Dict[str, Any], code: str, trade_date: str) -> List[Dict[str, Any]]:
    node = (hist_obj.get("stocks") or {}).get(str(code or "").strip())
    if not isinstance(node, dict) or node.get("intraday_date") != trade_date:
        return []
    pts = node.get("intraday")
    return pts if isinstance(pts, list) else []


def _eval_anchored_multiday(
    daily_map: Dict[str, Dict[str, Any]],
    trade_date: str,
    stage: str,
    anchor_date: str = "",
    is_swing: bool = False,
) -> Dict[str, Any]:
    """事件锚定多日趋势层（只认资金拐点，绝不做长周期旧账傻瓜累加）"""
    if not daily_map:
        return {"state": "none", "badge": "⚪ 首次入池(无历史)", "text": "首次查老王，无前日历史可比", "days": 0}

    cfg = LAOWANG_CONFIG
    max_d = cfg["swing_max_days"] if is_swing else (cfg["ultrashort_hold_max_days"] if stage == "holding" else cfg["ultrashort_prebuy_days"])
    dates = sorted(d for d in daily_map.keys() if d <= trade_date)
    if anchor_date:
        anchored = [d for d in dates if d >= anchor_date]
        if anchored:
            dates = anchored
    dates = dates[-max_d:]

    if len(dates) <= 1:
        return {"state": "single", "badge": "⚪ 当日首验", "text": "仅当日记录，重点看全天占比与临盘动向", "days": len(dates)}

    aps = [float(daily_map[d].get("dark_net") or 0.0) for d in dates]
    mps = [float(daily_map[d].get("bright_net") or 0.0) for d in dates]
    today_ap, prev_ap = aps[-1], aps[-2]
    today_mp = mps[-1]
    pos_days = sum(1 for x in aps if x > 0)
    d_cnt = len(dates)

    if (today_mp > 0 and today_ap < 0) or (prev_ap > 0 and today_ap <= -300.0):
        return {
            "state": "turn_bad",
            "badge": f"🔴 近{d_cnt}日翻脸拐点",
            "text": f"前日暗盘{fmt_wan_cn(prev_ap)}，今日翻脸流出{fmt_wan_cn(today_ap)}，主力出现兑现拐点",
            "days": d_cnt,
        }
    if prev_ap <= 0 and today_ap > 100.0:
        return {
            "state": "turn_good",
            "badge": f"🟢 近{d_cnt}日转强拐点",
            "text": f"暗盘由{fmt_wan_cn(prev_ap)}转为净流入{fmt_wan_cn(today_ap)}，新主力接管转强",
            "days": d_cnt,
        }
    if pos_days == d_cnt:
        return {
            "state": "keep_good",
            "badge": f"🟢 近{d_cnt}日持续暗吸",
            "text": f"连续{d_cnt}天暗盘保持净流入（今日{fmt_wan_cn(today_ap)}），主力底仓稳定",
            "days": d_cnt,
        }
    if prev_ap > 0 and today_ap <= 0:
        return {
            "state": "wash_watch",
            "badge": f"🟡 前入今洗({d_cnt}日)",
            "text": f"前日暗盘流入{fmt_wan_cn(prev_ap)}，今日微幅回吐{fmt_wan_cn(today_ap)}，须盯紧今日红线是否守住",
            "days": d_cnt,
        }
    return {
        "state": "weak_drift",
        "badge": f"🟠 近{d_cnt}日偏弱({pos_days}/{d_cnt}红)",
        "text": f"近{d_cnt}日暗盘以流出为主（今日{fmt_wan_cn(today_ap)}），主力做多意愿偏弱",
        "days": d_cnt,
    }


def _eval_intraday_momentum(pts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """小周期临盘扳机层（近5~15分钟动向，强制防抖：间隔>=5分钟且期间新增成交>=200万）"""
    if not pts or len(pts) < 2:
        return {
            "valid": False,
            "direction": "na",
            "badge": "⚪ 待间隔5分钟复验",
            "text": "仅1次快照，准备买进或卖出前隔5~10分钟再点一次「验老王」即可看清即时强弱",
            "mins": 0,
            "delta_ap_wan": None,
            "absorb_ratio_pct": None,
        }

    cfg = LAOWANG_CONFIG
    cur = pts[-1]
    base = None
    gap_m = 0
    for cand in reversed(pts[:-1]):
        gm = _trade_min_gap(cand.get("ts", ""), cur.get("ts", ""))
        if gm >= cfg["min_interval_min"]:
            base = cand
            gap_m = gm
            break

    if base is None:
        gm_last = _trade_min_gap(pts[-2].get("ts", ""), cur.get("ts", ""))
        return {
            "valid": False,
            "direction": "debounce",
            "badge": f"⚪ 间隔仅{gm_last}分(防抖保护)",
            "text": f"距上次仅隔{gm_last}分钟（不足5分钟防抖门槛），暂不判短线动向，防噪音误导",
            "mins": gm_last,
            "delta_ap_wan": None,
            "absorb_ratio_pct": None,
        }

    d_amt = float(cur.get("amt") or 0.0) - float(base.get("amt") or 0.0)
    d_ap = float(cur.get("ap") or 0.0) - float(base.get("ap") or 0.0)
    d_mp = float(cur.get("mp") or 0.0) - float(base.get("mp") or 0.0)
    px0 = float(base.get("px") or 0.0)
    px1 = float(cur.get("px") or 0.0)
    d_px_pct = ((px1 - px0) / px0 * 100.0) if px0 > 0 else 0.0

    if d_amt < cfg["min_delta_amt_wan"]:
        return {
            "valid": False,
            "direction": "thin",
            "badge": f"⚪ 近{gap_m}分成交偏小({d_amt:.0f}万)",
            "text": f"近{gap_m}分钟新增成交仅{d_amt:.0f}万（低于200万防抖线），盘口清淡不判比率",
            "mins": gap_m,
            "delta_ap_wan": round(d_ap, 1),
            "absorb_ratio_pct": None,
        }

    absorb_pct = round(d_ap / d_amt * 100.0, 1)
    net_pct = round((d_ap + d_mp) / d_amt * 100.0, 1)
    wash_offset = round(d_ap / abs(d_mp) * 100.0, 0) if (d_mp < -10.0 and d_ap > 0) else None

    if d_mp > 0 and absorb_pct <= cfg["short_weak_ratio_pct"] and d_px_pct >= 0.2:
        return {
            "valid": True, "direction": "trap_down", "mins": gap_m,
            "delta_ap_wan": round(d_ap, 1), "absorb_ratio_pct": absorb_pct,
            "badge": f"↘ 近{gap_m}分拉高暗出({absorb_pct:+.1f}%)",
            "text": f"近{gap_m}分钟价涨{d_px_pct:+.2f}%但暗盘反砸{fmt_wan_cn(d_ap)}（占比{absorb_pct:+.1f}%），主力借拉高偷偷兑现",
        }
    if absorb_pct <= cfg["short_weak_ratio_pct"]:
        return {
            "valid": True, "direction": "down", "mins": gap_m,
            "delta_ap_wan": round(d_ap, 1), "absorb_ratio_pct": absorb_pct,
            "badge": f"↘ 近{gap_m}分承接转弱({absorb_pct:+.1f}%)",
            "text": f"近{gap_m}分钟暗盘净流出{fmt_wan_cn(d_ap)}（占区间成交{absorb_pct:+.1f}%），承接正在变弱",
        }
    if absorb_pct >= cfg["short_strong_ratio_pct"]:
        return {
            "valid": True, "direction": "up_strong", "mins": gap_m,
            "delta_ap_wan": round(d_ap, 1), "absorb_ratio_pct": absorb_pct,
            "badge": f"↗ 近{gap_m}分强承接({absorb_pct:+.1f}%)",
            "text": f"近{gap_m}分钟暗盘净增{fmt_wan_cn(d_ap)}（每成交100元主力吃进{absorb_pct:.1f}元 · 合计占比{net_pct:+.1f}%），承接明显变强",
        }
    if wash_offset is not None and wash_offset >= cfg["wash_offset_min_pct"] and absorb_pct >= 4.0:
        return {
            "valid": True, "direction": "wash_ok", "mins": gap_m,
            "delta_ap_wan": round(d_ap, 1), "absorb_ratio_pct": absorb_pct,
            "badge": f"↗ 近{gap_m}分明砸暗接(抵消{wash_offset:.0f}%)",
            "text": f"近{gap_m}分钟明盘虽砸但暗盘接走{wash_offset:.0f}%（净增{fmt_wan_cn(d_ap)}），属于良性洗盘承接",
        }
    return {
        "valid": True, "direction": "flat", "mins": gap_m,
        "delta_ap_wan": round(d_ap, 1), "absorb_ratio_pct": absorb_pct,
        "badge": f"→ 近{gap_m}分盘口平稳({absorb_pct:+.1f}%)",
        "text": f"近{gap_m}分钟暗盘微变{fmt_wan_cn(d_ap)}（占区间成交{absorb_pct:+.1f}%），多空暂时均衡",
    }


def evaluate_laowang_three_layers(
    hist_obj: Dict[str, Any],
    code: str,
    trade_date: str,
    mp_wan: Optional[float],
    ap_wan: Optional[float],
    amt_wan: Optional[float],
    stage: str = "t0_new",
    anchor_date: str = "",
    is_swing: bool = False,
    vwap_hold: bool = True,
) -> Dict[str, Any]:
    """全自动输出「老王三层无干扰透视」统一裁决对象（纯中文大白话）"""
    has_lw = (mp_wan is not None) or (ap_wan is not None)
    if not has_lw:
        return {
            "has_lw": False,
            "tier": "none",
            "veto_reason": "",
            "day_badge": "⚪ 尚未验老王",
            "day_text": "尚未查今日老王明暗盘（准备动手前先点「验老王」确认主力真假）",
            "multi_state": "none",
            "multi_badge": "⚪ 待验",
            "multi_text": "",
            "short_valid": False,
            "short_dir": "na",
            "short_badge": "⚪ 待验",
            "short_text": "",
            "summary": "尚未查老王明暗盘（准备动手前先点「验老王」确认主力真假）",
        }

    cfg = LAOWANG_CONFIG
    mp = float(mp_wan or 0.0)
    ap = float(ap_wan or 0.0)
    tot = mp + ap
    amt = float(amt_wan or 0.0)
    has_amt = amt > 0.0
    tot_pct = round(tot / amt * 100.0, 2) if has_amt else None
    ap_pct = round(ap / amt * 100.0, 2) if has_amt else None

    tier = "green"
    veto_reason = ""
    if mp > 0 and ap < 0:
        tier = "red"
        veto_reason = f"老王明盘拉升{fmt_wan_cn(mp)}、暗盘偷跑{fmt_wan_cn(ap)}，典型明拉暗砸诱多出货"
    elif stage == "t1_buy":
        if (tot_pct is not None and tot_pct <= cfg["t1_red_veto_pct"]) or (tot_pct is None and tot <= cfg["raw_outflow_veto_wan"]):
            tier = "red"
            veto_reason = f"低吸日老王全天净流出{fmt_wan_cn(tot)}" + (f"（占成交{tot_pct:.1f}%，已超-3%撤退红线）" if tot_pct is not None else "（主力大额撤退）")
        elif tot_pct is not None and tot_pct <= cfg["t1_yellow_pct"]:
            tier = "yellow"
    elif stage == "holding":
        if (not vwap_hold) and ((tot_pct is not None and tot_pct <= cfg["hold_red_veto_pct"]) or (tot_pct is None and tot <= cfg["raw_outflow_veto_wan"])):
            tier = "red"
            veto_reason = f"跌破均价且主力全天净流出{fmt_wan_cn(tot)}" + (f"（占成交{tot_pct:.1f}%）" if tot_pct is not None else "")
        elif tot < 0 and (tot_pct is not None and tot_pct <= cfg["t1_yellow_pct"]):
            tier = "yellow"
    else:
        if (tot_pct is not None and tot_pct <= cfg["t0_red_veto_pct"]) or (tot_pct is None and tot <= cfg["raw_outflow_veto_wan"]):
            tier = "red"
            veto_reason = f"启动日老王净流出{fmt_wan_cn(tot)}" + (f"（占成交{tot_pct:.1f}%）" if tot_pct is not None else "") + "，主力并未真金进场"
        elif not (ap > 0 and (mp > 0 or tot >= 0 or ap >= abs(mp) * 0.55)):
            tier = "red"
            veto_reason = f"启动日暗盘{fmt_wan_cn(ap)}、明盘{fmt_wan_cn(mp)}，未达主力真流入标准"
        elif ap_pct is not None and ap_pct < cfg["t0_green_min_pct"] and mp <= 0:
            tier = "yellow"

    pct_str = f"（占全天成交{tot_pct:+.1f}%）" if tot_pct is not None else ""
    if tier == "red":
        day_badge = f"🔴 全天主力出逃{pct_str}"
        day_text = f"🔴 {veto_reason}"
    elif tier == "yellow":
        day_badge = f"🟡 全天分歧警戒{pct_str}"
        day_text = f"🟡 明盘{fmt_wan_cn(mp)} / 暗盘{fmt_wan_cn(ap)}，合计{fmt_wan_cn(tot)}{pct_str}（处缓冲警戒带，未触红线，宜轻仓或等拐头）"
    else:
        day_badge = f"🟢 全天主力承接{pct_str}"
        day_text = f"🟢 明盘{fmt_wan_cn(mp)} / 暗盘{fmt_wan_cn(ap)}，合计{fmt_wan_cn(tot)}{pct_str}，资金健康"

    node = (hist_obj.get("stocks") or {}).get(str(code or "").strip()) or {}
    multi = _eval_anchored_multiday(node.get("daily") or {}, trade_date, stage=stage, anchor_date=anchor_date, is_swing=is_swing)
    pts = get_intraday_points(hist_obj, code, trade_date)
    short = _eval_intraday_momentum(pts)

    summary = f"{day_text}。多日：{multi['badge']}；临盘：{short['badge']}。"
    return {
        "has_lw": True,
        "tier": tier,
        "veto_reason": veto_reason,
        "mp_wan": round(mp, 2),
        "ap_wan": round(ap, 2),
        "tot_wan": round(tot, 2),
        "tot_pct": tot_pct,
        "day_badge": day_badge,
        "day_text": day_text,
        "multi_state": multi["state"],
        "multi_badge": multi["badge"],
        "multi_text": multi["text"],
        "short_valid": short["valid"],
        "short_dir": short["direction"],
        "short_badge": short["badge"],
        "short_text": short["text"],
        "summary": summary,
    }