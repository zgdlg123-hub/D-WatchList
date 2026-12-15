"""
laowang_engine.py — 老王明暗盘全周期统筹 ＋ 占比归一化定量定标 ＋ 15分×3分波段差分 ＋ 黑天鹅联防引擎（V25.3）
================================================================================
25人顶级实战投研、组合数学与终端工程委员会 V25.3 定案：
1) 100% 向下兼容原有全部函数签名与数据结构，绝不破坏极速流畅底盘；
2) 新增【15分钟大段 × 3分钟小段归一化波段差分引擎 (eval_intraday_wave_diff)】：
   - 适配实盘不规则 3~5 分钟采集间隔（按真实交易分钟回溯匹配最近 >=3分 / >=15分 快照）；
   - 09:45 前冷启动自动以开盘至今累计兜底大段；
   - 强制防抖（缩量/新增成交额<200万豁免比率噪音）＋「明拉暗出照妖镜」强告警；
   - 输出统一 wave_diff 对象供「🏆三核波段」「🔷首板狙击」「🩺一键诊股」三系统共用展示！
3) 新增【黑天鹅硬预警匹配服务 (load_black_swan_map / match_stock_black_swan)】：
   - 统一读取 news_radar.json（24小时自动过期），精准匹配立案/处罚/退市/暴雷/清仓减持/质押爆仓等硬黑天鹅，
     供云端调度器与两套插件卡片执行“黑天鹅一票否决”。
"""

from __future__ import annotations

import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional

HISTORY_FILE = "laowang_history.json"

# 硬黑天鹅关键词（仅触发不可逆基本面/监管/大额抛压硬雷，避免普通波动误杀）
HARD_BLACK_SWAN_RE = re.compile(
    r"立案调查|证监会立案|涉嫌违法违规|行政处罚|退市风险|终止上市|实施ST|\*ST|"
    r"业绩预亏|业绩首亏|净利润亏损|业绩暴雷|商誉减值|财务造假|无法表示意见|"
    r"清仓式减持|清仓减持|大额减持|控股股东减持|实控人被留置|实控人被捕|实控人失联|"
    r"质押爆仓|强制平仓|债务违约|破产重整|重大安全事故|责令停产|被列入实体清单"
)

LAOWANG_CONFIG: Dict[str, Any] = {
    "ultrashort_prebuy_days": 2,    # 超短买前：仅看 启动日 + 今日 (2天)
    "ultrashort_hold_max_days": 3,  # 超短持仓：买入日至今，最多滚动 3天
    "swing_max_days": 5,            # 长波段/长期自选：最多 5天
    "keep_history_days": 7,         # 账本保留近7个交易日
    "max_intraday_points": 260,     # 单票单日最多保留260个分钟快照

    # V25.3 老王占实时成交额百分比定量标准（1:1 对齐 core_v98.py 与前端驾驶舱，彻底告别绝对金额一刀切误杀）
    "trap_mp_min_pct": 3.5,         # 异常明拉暗砸：明盘 >= +3.5%
    "trap_ap_max_pct": -3.0,        # 异常明拉暗砸：暗盘 <= -3.0%
    "trap_div_max_pct": -6.5,       # 异常明拉暗砸：暗-明背离 <= -6.5%
    "right_red_tot_pct": -3.0,      # 右侧(四核/首板)重度出逃红线：净合计 <= -3.0%
    "right_red_ap_pct": -3.5,       # 右侧(四核/首板)暗盘重度出逃红线：暗盘 <= -3.5%
    "left_red_tot_pct": -4.5,       # 左侧(超短圣杯/诊股)重度出逃红线：净合计 <= -4.5%
    "left_red_ap_pct": -4.0,        # 左侧(超短圣杯/诊股)暗盘重度出逃红线：暗盘 <= -4.0%
    "t0_green_min_pct": 0.5,        # 右侧健康承接净流入 >= +0.5%
    "t0_red_veto_pct": -3.0,        # 向下兼容旧键：同步升级为 -3.0%
    "t1_yellow_pct": -1.5,          # 低吸日缓冲带参考
    "t1_red_veto_pct": -3.0,        # 低吸日 <= -3.0% 红灯一票否决
    "hold_red_veto_pct": -3.0,      # 持仓日破均价且 <= -3.0% 警示出逃
    "raw_outflow_veto_wan": -1200.0,# 无成交额兜底时，流出 <= -1200万 否决

    # 临盘防抖 & 15分大段 × 3分小段波段差分参数（与 V41.0 波段差分规范 1:1 对齐）
    "min_interval_min": 5,          # 传统短线动向至少间隔 5 分钟
    "small_wave_min": 3,            # 小段灵敏窗：>= 3 分钟
    "big_wave_min": 15,             # 大段基调窗：>= 15 分钟（不足则冷启动用开盘累计）
    "min_delta_amt_wan": 200.0,     # 期间新增成交额至少 200 万元（防缩量失真）
    "thin_vol_ratio": 0.30,         # 小段成交速率低于均速30%时标记缩量防误杀
    "small_red_min": 1.5,           # 小段 >= +1.5% 偏强(红)
    "small_green_max": -3.5,        # 小段 <= -3.5% 翻脸(绿)
    "big_red_min": 1.0,             # 大段 >= +1.0% 健康(红)
    "big_green_max": -4.5,          # 大段 <= -4.5% 出逃(绿)
    "bright_up_min": 5.0,           # 明拉暗出照妖镜：明盘占比 >= +5%
    "dark_out_max": -3.0,           # 明拉暗出照妖镜：暗盘占比 <= -3%
    "div_trap_max": -8.0,           # 明拉暗出照妖镜：暗-明差值 <= -8%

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
        return {"version": "V25.3", "stocks": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if isinstance(obj, dict) and isinstance(obj.get("stocks"), dict):
            return obj
    except Exception:
        pass
    return {"version": "V25.3", "stocks": {}}


def save_lw_history(hist_obj: Dict[str, Any], path: str = HISTORY_FILE) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(hist_obj, f, ensure_ascii=False, separators=(",", ":"))


def prune_stale_lw_stocks(hist_obj: Dict[str, Any], active_codes: Any, trade_date: str = "", max_idle_stocks: int = 80) -> int:
    """V41.0 明暗盘账本防膨胀滑窗：100%保留在池/持仓股，仅清理长期脱离池子的超期冷票与非当日分时点"""
    if not isinstance(hist_obj, dict):
        return 0
    stocks = hist_obj.get("stocks")
    if not isinstance(stocks, dict):
        return 0
    keep_set = {str(c or "").strip() for c in (active_codes or []) if str(c or "").strip()}
    idle_list = []
    for c, node in list(stocks.items()):
        if not isinstance(node, dict):
            stocks.pop(c, None)
            continue
        if trade_date and node.get("intraday_date") and node.get("intraday_date") != trade_date:
            node["intraday"] = []
        if c in keep_set:
            continue
        daily = node.get("daily") if isinstance(node.get("daily"), dict) else {}
        last_d = max(daily.keys()) if daily else ""
        idle_list.append((last_d, c))
    if len(idle_list) <= max_idle_stocks:
        return 0
    idle_list.sort(key=lambda x: x[0], reverse=True)
    removed = 0
    for _, old_c in idle_list[max_idle_stocks:]:
        stocks.pop(old_c, None)
        removed += 1
    return removed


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
    """导出标准 1~3 日正序历史暗盘列表，供3日历史暗盘评估直接读取"""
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


def eval_intraday_wave_diff(pts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    V25.3 统一「15分钟大段 × 3分钟小段」老王盘中波段差分引擎（三系统共用）：
    - 自动兼容不规则 3~15 分钟抓取间隔；09:45前或大段不足15分钟自动用当日开盘至今累计兜底；
    - 内置缩量失真保护 + 「明拉暗出照妖镜」实时拦截。
    """
    if not pts:
        return {
            "ready": False,
            "quadrant": "WAIT",
            "quadrant_cn": "⚪ 待盘中采样",
            "dr_big": None,
            "dr_small": None,
            "br_small": None,
            "div_small": None,
            "big_mins": 0,
            "small_mins": 0,
            "bright_up_dark_out": False,
            "thin_vol": False,
            "badge": "⚪ 待隔3~5分复验出波段差分",
            "text": "暂无盘中连续快照，隔3~5分钟再点一次「验老王」即可展开15分大段×3分小段主力差分。",
        }

    cfg = LAOWANG_CONFIG
    cur = pts[-1]
    cur_amt = float(cur.get("amt") or 0.0)
    cur_ap = float(cur.get("ap") or 0.0)
    cur_mp = float(cur.get("mp") or 0.0)
    cur_ts = str(cur.get("ts") or "")

    # 仅 1 条快照时：用当日开盘至今累计做大段基调预览，小段待第二次快照
    if len(pts) < 2:
        dr_b = round(cur_ap / cur_amt * 100.0, 2) if cur_amt > 0 else 0.0
        br_b = round(cur_mp / cur_amt * 100.0, 2) if cur_amt > 0 else 0.0
        trap0 = (br_b >= cfg["bright_up_min"] and dr_b <= cfg["dark_out_max"] and (dr_b - br_b) <= cfg["div_trap_max"])
        b_zone = "RED" if dr_b >= cfg["big_red_min"] else ("GREEN" if dr_b <= cfg["big_green_max"] else "YELLOW")
        return {
            "ready": False,
            "quadrant": "TRAP_SINGLE" if trap0 else ("BIG_RED_WAIT" if b_zone == "RED" else ("BIG_GREEN_CAUTION" if b_zone == "GREEN" else "NEUTRAL_WAIT")),
            "quadrant_cn": "🚨 明拉暗出预警(单次快照)" if trap0 else ("🟢 累计暗盘偏强·待小段复验" if b_zone == "RED" else ("🔴 累计暗盘出逃" if b_zone == "GREEN" else "⚪ 累计平稳·待复验")),
            "dr_big": dr_b,
            "dr_small": None,
            "br_small": br_b,
            "div_small": round(dr_b - br_b, 2),
            "big_mins": 0,
            "small_mins": 0,
            "bright_up_dark_out": trap0,
            "thin_vol": False,
            "badge": f"累计暗盘{dr_b:+.1f}% · 待3分钟后复验出小段",
            "text": f"当前仅1次快照（累计暗盘占比{dr_b:+.1f}% / 明盘{br_b:+.1f}%）；隔3~5分钟再验一次即可激活15分大段×3分小段双窗差分。",
        }

    # 查找小段基准点（最近一条间隔 >= small_wave_min 的点，若都不足3分钟则取上一条）
    s_base = None
    s_gap = 0
    for cand in reversed(pts[:-1]):
        gm = _trade_min_gap(cand.get("ts", ""), cur_ts)
        if gm >= cfg["small_wave_min"]:
            s_base = cand
            s_gap = gm
            break
    if s_base is None:
        s_base = pts[-2]
        s_gap = max(1, _trade_min_gap(s_base.get("ts", ""), cur_ts))

    # 查找大段基准点（最近一条间隔 >= big_wave_min 的点；09:45前或跨度不足15分则冷启动用当日累计）
    b_base = None
    b_gap = 0
    for cand in reversed(pts[:-1]):
        gm = _trade_min_gap(cand.get("ts", ""), cur_ts)
        if gm >= cfg["big_wave_min"]:
            b_base = cand
            b_gap = gm
            break

    d_amt_s = cur_amt - float(s_base.get("amt") or 0.0)
    d_ap_s = cur_ap - float(s_base.get("ap") or 0.0)
    d_mp_s = cur_mp - float(s_base.get("mp") or 0.0)

    if b_base is not None:
        d_amt_b = cur_amt - float(b_base.get("amt") or 0.0)
        d_ap_b = cur_ap - float(b_base.get("ap") or 0.0)
        big_lbl = f"近{b_gap}分大段"
    else:
        d_amt_b = cur_amt
        d_ap_b = cur_ap
        big_lbl = "开盘至今大段"

    # 缩量失真保护：小段成交额 < 200万 或低于当日均速30%时豁免比率噪音误杀
    m_cur = _parse_hm_minutes(cur_ts) or (9 * 60 + 45)
    elapsed_trade_m = max(1, _trade_min_gap("09:30", cur_ts) or 15)
    avg_per_min_amt = cur_amt / float(elapsed_trade_m) if cur_amt > 0 else 0.0
    thin_vol = (d_amt_s < cfg["min_delta_amt_wan"]) or (avg_per_min_amt > 0 and d_amt_s < avg_per_min_amt * max(1, s_gap) * cfg["thin_vol_ratio"])

    dr_small = round((d_ap_s / d_amt_s * 100.0), 2) if d_amt_s > 0 else 0.0
    br_small = round((d_mp_s / d_amt_s * 100.0), 2) if d_amt_s > 0 else 0.0
    div_small = round(dr_small - br_small, 2)
    dr_big = round((d_ap_b / d_amt_b * 100.0), 2) if d_amt_b > 0 else 0.0

    s_state = "YELLOW" if thin_vol else ("RED" if dr_small >= cfg["small_red_min"] else ("GREEN" if dr_small <= cfg["small_green_max"] else "YELLOW"))
    b_state = "RED" if dr_big >= cfg["big_red_min"] else ("GREEN" if dr_big <= cfg["big_green_max"] else "YELLOW")

    if b_state == "RED" and s_state == "RED":
        quad, quad_cn = "BIG_RED_SMALL_RED", "🟢 双红共振(主力持续强吸)"
    elif b_state == "RED" and s_state == "GREEN":
        quad, quad_cn = "BIG_RED_SMALL_GREEN", "🟡 大红小绿(短线回吐·收紧防守)"
    elif b_state == "YELLOW" and s_state == "RED":
        quad, quad_cn = "BIG_WEAK_SMALL_RED", "🟢 大稳小红(短线转强吸筹)"
    elif b_state == "GREEN" and s_state == "GREEN":
        quad, quad_cn = "BIG_GREEN_SMALL_GREEN", "🔴 双绿出逃(主力共振派发)"
    elif b_state == "GREEN":
        quad, quad_cn = "BIG_GREEN_CAUTION", "🟠 大段流出(承接不足警惕)"
    else:
        quad, quad_cn = "NEUTRAL_WAIT", "⚪ 大小段多空均衡"

    bright_up_dark_out = (
        (not thin_vol)
        and (br_small >= cfg["bright_up_min"])
        and (dr_small <= cfg["dark_out_max"])
        and (div_small <= cfg["div_trap_max"])
    )
    if bright_up_dark_out:
        quad_cn = "🚨 明拉暗出照妖镜(诱多出货)"

    thin_note = "（小段缩量豁免噪音）" if thin_vol else ""
    badge = f"{quad_cn} · 大段{dr_big:+.1f}% / 小段{dr_small:+.1f}%"
    text = (
        f"{big_lbl}暗盘占比 {dr_big:+.1f}%，近{s_gap}分小段暗盘占比 {dr_small:+.1f}%（明盘 {br_small:+.1f}%）{thin_note}；"
        f"判定：{quad_cn}。"
    )
    return {
        "ready": True,
        "quadrant": quad,
        "quadrant_cn": quad_cn,
        "dr_big": dr_big,
        "dr_small": dr_small,
        "br_small": br_small,
        "div_small": div_small,
        "big_mins": b_gap,
        "small_mins": s_gap,
        "bright_up_dark_out": bright_up_dark_out,
        "thin_vol": thin_vol,
        "badge": badge,
        "text": text,
    }


def load_black_swan_map(
    pool_rows: List[Dict[str, Any]],
    news_paths: Optional[List[str]] = None,
    max_age_hours: float = 24.0,
) -> Dict[str, Dict[str, Any]]:
    """
    V25.3 黑天鹅硬预警匹配器（零外部网络开销，毫秒级读取本地 news_radar.json）：
    仅匹配近 24 小时内命中 HARD_BLACK_SWAN_RE 且明确提及池内个股代码或名称的硬黑天鹅快讯。
    返回 { "600519": {"hit": True, "level": "hard", "title": ..., "time_hm": ..., "source": ..., "kw": ...} }
    """
    paths = news_paths or ["docs/news_radar.json", "news_radar.json"]
    items: List[Dict[str, Any]] = []
    for p in paths:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                arr = d.get("items") if isinstance(d, dict) else (d if isinstance(d, list) else [])
                if isinstance(arr, list) and arr:
                    items = arr
                    break
            except Exception:
                continue
    if not items or not pool_rows:
        return {}

    now_ms = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
    max_age_ms = int(max_age_hours * 3600 * 1000)

    stock_idx = []
    for r in pool_rows:
        if not isinstance(r, dict):
            continue
        c = str(r.get("code") or "").strip()
        nm = str(r.get("name") or "").strip()
        if c:
            stock_idx.append((c, nm))

    out: Dict[str, Dict[str, Any]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        ts_ms = int(it.get("ts_ms") or 0)
        if ts_ms > 0 and (now_ms - ts_ms) > max_age_ms:
            continue
        raw_title = str(it.get("title") or it.get("text") or it.get("content") or "")
        title = re.sub(r"<[^>]+>", "", raw_title).strip()
        if len(title) < 6:
            continue
        m_kw = HARD_BLACK_SWAN_RE.search(title)
        is_explicit_bs = (str(it.get("kind") or "") == "black_swan") and bool(m_kw or it.get("code"))
        if not (m_kw or is_explicit_bs):
            continue
        hit_kw = m_kw.group(0) if m_kw else "黑天鹅警报"
        it_code = str(it.get("code") or "").strip()
        time_hm = str(it.get("time_hm") or it.get("time") or "")[-8:]
        src = str(it.get("source") or "实时电报")

        for c, nm in stock_idx:
            if c in out:
                continue
            if (it_code == c) or (c in title) or (len(nm) >= 2 and nm in title):
                out[c] = {
                    "hit": True,
                    "level": "hard",
                    "code": c,
                    "kw": hit_kw,
                    "title": title[:140],
                    "time_hm": time_hm,
                    "source": src,
                    "reason": f"触发黑天鹅硬预警【{hit_kw}】：{title[:70]}",
                }
    return out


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
        return {"state": "single", "badge": "⚪ 当日首验", "text": "仅当日记录，重点看全天占比与临盘差分", "days": len(dates)}

    aps = [float(daily_map[d].get("dark_net") or 0.0) for d in dates]
    mps = [float(daily_map[d].get("bright_net") or 0.0) for d in dates]
    today_ap, prev_ap = aps[-1], aps[-2]
    today_mp = mps[-1]
    pos_days = sum(1 for x in aps if x > 0)
    d_cnt = len(dates)

    today_amt = float(daily_map[dates[-1]].get("amt") or 0.0)
    today_mp_p = (today_mp / today_amt * 100.0) if today_amt > 0 else 0.0
    today_ap_p = (today_ap / today_amt * 100.0) if today_amt > 0 else 0.0
    is_md_trap = (today_amt > 0 and today_mp_p >= 3.5 and today_ap_p <= -3.0 and (today_ap_p - today_mp_p) <= -6.5)
    is_md_flip = (prev_ap > 0 and ((today_amt > 0 and today_ap_p <= -3.0) or (today_amt <= 0 and today_ap <= -1000.0)))
    if is_md_trap or is_md_flip:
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
    is_right_side: Optional[bool] = None,
) -> Dict[str, Any]:
    """全自动输出「老王三层无干扰透视 ＋ 15分×3分波段差分」统一裁决对象（纯中文大白话）"""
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
            "wave_diff": eval_intraday_wave_diff([]),
            "summary": "尚未查老王明暗盘（准备动手前先点「验老王」确认主力真假）",
        }

    cfg = LAOWANG_CONFIG
    mp = float(mp_wan or 0.0)
    ap = float(ap_wan or 0.0)
    tot = mp + ap
    amt = float(amt_wan or 0.0)
    has_amt = amt > 0.0
    tot_pct = round(tot / amt * 100.0, 2) if has_amt else None
    mp_pct = round(mp / amt * 100.0, 2) if has_amt else None
    ap_pct = round(ap / amt * 100.0, 2) if has_amt else None
    div_pct = round(ap_pct - mp_pct, 2) if (mp_pct is not None and ap_pct is not None) else None

    node = (hist_obj.get("stocks") or {}).get(str(code or "").strip()) or {}
    pts = get_intraday_points(hist_obj, code, trade_date)
    wave_diff = eval_intraday_wave_diff(pts)

    # V25.3 老王占实时成交额百分比科学定标（彻底告别旧版 mp>0&ap<0 或 55% 绝对金额一刀切误杀！）
    is_dip_buy_stage = (stage in ("t1_buy", "t2_buy"))
    eff_right = (stage not in ("diag", "watchlist", "left_side")) if is_right_side is None else bool(is_right_side)
    trap_mp_th = 4.0 if is_dip_buy_stage else cfg["trap_mp_min_pct"]
    trap_ap_th = -3.5 if is_dip_buy_stage else cfg["trap_ap_max_pct"]
    trap_div_th = -7.5 if is_dip_buy_stage else cfg["trap_div_max_pct"]
    is_trap_sci = bool(
        has_amt
        and mp_pct is not None and ap_pct is not None and div_pct is not None
        and mp_pct >= trap_mp_th
        and ap_pct <= trap_ap_th
        and div_pct <= trap_div_th
    )

    tier = "green"
    veto_reason = ""
    is_dip_wash_ok = False
    if is_trap_sci:
        tier = "red"
        veto_reason = f"异常明拉暗砸（明盘{mp_pct:+.1f}% / 暗盘{ap_pct:+.1f}%，背离{div_pct:+.1f}%），触及防崩红线"
    elif wave_diff.get("ready") and (wave_diff.get("bright_up_dark_out") or wave_diff.get("quadrant") == "BIG_GREEN_SMALL_GREEN"):
        tier = "red"
        veto_reason = f"盘中15分×3分波段差分触发【{wave_diff['quadrant_cn']}】（大段{wave_diff['dr_big']:+.1f}%/小段{wave_diff['dr_small']:+.1f}%）"
    elif stage == "holding":
        if (not vwap_hold) and (
            (tot_pct is not None and tot_pct <= cfg["hold_red_veto_pct"])
            or (ap_pct is not None and ap_pct <= cfg["right_red_ap_pct"])
            or (tot_pct is None and tot <= cfg["raw_outflow_veto_wan"])
        ):
            tier = "red"
            veto_reason = f"跌破均价且主力重度出逃{fmt_wan_cn(tot)}" + (f"（暗{ap_pct:+.1f}% / 净{tot_pct:+.1f}%）" if tot_pct is not None else "")
        elif (tot_pct is not None and tot_pct <= cfg["t1_yellow_pct"]) or (ap < 0 and tot < 0):
            tier = "yellow"
    elif is_dip_buy_stage:
        # V47.1 水下低吸双轨豁免：T+1/T+2在-3.5%~-1.0%水下分歧回踩时浅绿暗盘属正常洗盘，仅重度出逃(暗<=-4.5%/净<=-5.5%/<=-1800万)才亮红灯否决
        if (
            (tot_pct is not None and tot_pct <= -5.5)
            or (ap_pct is not None and ap_pct <= -4.5)
            or (tot_pct is None and tot <= -1800.0)
        ):
            tier = "red"
            veto_reason = (
                f"水下低吸重度出逃（暗盘{ap_pct:+.1f}% / 净合计{tot_pct:+.1f}%，破-4.5%/-5.5%红线）"
                if tot_pct is not None else f"水下主力大额净流出{fmt_wan_cn(tot)}"
            )
        elif ap < 0 or (tot_pct is not None and tot_pct < 0.0):
            tier = "yellow"
            is_dip_wash_ok = True
    elif eff_right:
        # T0 选股拉升日保持暗盘负值零容忍，严防拉高出货
        if (
            (tot_pct is not None and tot_pct <= cfg["right_red_tot_pct"])
            or (ap_pct is not None and ap_pct <= cfg["right_red_ap_pct"])
            or (tot_pct is None and tot <= cfg["raw_outflow_veto_wan"])
        ):
            tier = "red"
            veto_reason = (
                f"右侧异常重度出逃（暗盘{ap_pct:+.1f}% / 净合计{tot_pct:+.1f}%，破-3%红线）"
                if tot_pct is not None else f"主力大额净流出{fmt_wan_cn(tot)}"
            )
        elif ap < 0:
            tier = "red"
            veto_reason = f"T0拉升日暗盘净流出{fmt_wan_cn(ap)}" + (f"（占成交{ap_pct:+.1f}%）" if ap_pct is not None else "") + "，移入拦截观察区"
        elif tot_pct is not None and tot_pct < cfg["t0_green_min_pct"]:
            tier = "yellow"
    else:
        if (
            (tot_pct is not None and tot_pct <= cfg["left_red_tot_pct"])
            or (ap_pct is not None and ap_pct <= cfg["left_red_ap_pct"])
            or (tot_pct is None and tot <= -1500.0)
        ):
            tier = "red"
            veto_reason = (
                f"左侧异常重度出逃（暗盘{ap_pct:+.1f}% / 净合计{tot_pct:+.1f}%，破-4%红线）"
                if tot_pct is not None else f"主力重度净流出{fmt_wan_cn(tot)}"
            )
        elif ap < 0:
            tier = "red"
            veto_reason = f"暗盘净流出{fmt_wan_cn(ap)}" + (f"（占成交{ap_pct:+.1f}%）" if ap_pct is not None else "") + "，移入拦截观察区"
        elif (ap_pct is not None and ap_pct < 0.3) and (tot_pct is not None and tot_pct < 0.0):
            tier = "yellow"

    pct_str = f"（明{mp_pct:+.1f}% / 暗{ap_pct:+.1f}% / 净{tot_pct:+.1f}%）" if tot_pct is not None else ""
    if tier == "red":
        day_badge = f"🔴 异常主力出逃{pct_str}"
        day_text = f"🔴 {veto_reason}"
    elif tier == "yellow" and is_dip_wash_ok:
        day_badge = f"🌊 水下洗盘承接{pct_str}"
        day_text = f"🌊 明盘{fmt_wan_cn(mp)} / 暗盘{fmt_wan_cn(ap)}，合计{fmt_wan_cn(tot)}{pct_str}（水下低吸浅绿洗盘豁免，未破-4.5%出逃线，放行低吸）"
    elif tier == "yellow":
        day_badge = f"🟡 正常洗盘分歧{pct_str}"
        day_text = f"🟡 明盘{fmt_wan_cn(mp)} / 暗盘{fmt_wan_cn(ap)}，合计{fmt_wan_cn(tot)}{pct_str}（正常洗盘缓冲带，未破异常红线，不误杀好形态）"
    else:
        day_badge = f"🟢 主力健康承接{pct_str}"
        day_text = f"🟢 明盘{fmt_wan_cn(mp)} / 暗盘{fmt_wan_cn(ap)}，合计{fmt_wan_cn(tot)}{pct_str}，资金健康"

    multi = _eval_anchored_multiday(node.get("daily") or {}, trade_date, stage=stage, anchor_date=anchor_date, is_swing=is_swing)
    short = _eval_intraday_momentum(pts)

    short_badge_show = wave_diff["badge"] if wave_diff.get("ready") else short["badge"]
    short_text_show = wave_diff["text"] if wave_diff.get("ready") else short["text"]
    summary = f"{day_text}。多日：{multi['badge']}；波段差分：{short_badge_show}。"
    return {
        "has_lw": True,
        "tier": tier,
        "veto_reason": veto_reason,
        "mp_wan": round(mp, 2),
        "ap_wan": round(ap, 2),
        "tot_wan": round(tot, 2),
        "tot_pct": tot_pct,
        "mp_pct": mp_pct,
        "ap_pct": ap_pct,
        "div_pct": div_pct,
        "day_badge": day_badge,
        "day_text": day_text,
        "multi_state": multi["state"],
        "multi_badge": multi["badge"],
        "multi_text": multi["text"],
        "short_valid": bool(wave_diff.get("ready") or short["valid"]),
        "short_dir": short["direction"],
        "short_badge": short_badge_show,
        "short_text": short_text_show,
        "wave_diff": wave_diff,
        "summary": summary,
    }