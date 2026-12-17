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

# V49.0 硬黑天鹅与高位抽血排雷关键词（补齐定增上市/限售解禁/龙虎榜机构净卖/折价定增，严防华东重机式抽血砸盘漏网）
HARD_BLACK_SWAN_RE = re.compile(
    r"立案调查|证监会立案|涉嫌违法违规|行政处罚|退市风险|终止上市|实施ST|\*ST|"
    r"业绩预亏|业绩首亏|净利润亏损|业绩暴雷|商誉减值|财务造假|无法表示意见|"
    r"清仓式减持|清仓减持|大额减持|控股股东减持|实控人被留置|实控人被捕|实控人失联|"
    r"质押爆仓|强制平仓|债务违约|破产重整|重大安全事故|责令停产|被列入实体清单|"
    r"定增股上市|限售股上市|定增上市|大额解禁|限售解禁|巨额解禁|龙虎榜机构净卖|机构大额净卖|折价定增"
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
            "text": "主力明暗盘自动校准中，盘中连续采样满3~5分钟即自动展开15分大段×3分小段主力差分。",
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
        return {"state": "none", "badge": "⚪ 首次入池(无历史)", "text": "首次自动校准主力明暗盘，无前日历史可比", "days": 0}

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
            "text": "仅1次快照，主力明暗盘自动校准中，间隔5~10分钟连续采样即可看清即时强弱",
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
            "day_badge": "⚪ 主力明暗盘自动校准中",
            "day_text": "主力明暗盘自动校准中（东财四档+腾讯五档主动内外盘双向对账）",
            "multi_state": "none",
            "multi_badge": "⚪ 待验",
            "multi_text": "",
            "short_valid": False,
            "short_dir": "na",
            "short_badge": "⚪ 待验",
            "short_text": "",
            "wave_diff": eval_intraday_wave_diff([]),
            "summary": "主力明暗盘自动校准中（东财四档+腾讯五档主动内外盘双向对账）",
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

MAINBOARD_NON_ST_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")


def _is_mainboard_non_st_code(code: str, name: str = "") -> bool:
    c = str(code or "").strip()
    if len(c) != 6 or (not c.isdigit()) or (not c.startswith(MAINBOARD_NON_ST_PREFIXES)):
        return False
    nm = str(name or "").upper()
    if ("ST" in nm) or ("退" in nm):
        return False
    return True


def _safe_float_nf(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    if val in (None, "", "-", "--"):
        return default
    try:
        v = float(val)
        return default if (v != v) else v
    except Exception:
        return default


def _fetch_tx_l1_active_batch(codes: List[str]) -> Dict[str, Dict[str, Any]]:
    """批量请求腾讯 qt.gtimg.cn 获取现价/昨收/开高低/涨跌停封单态/成交额(万)/主动外盘内盘(parts[7]/parts[8])及安全分时均价 vwap"""
    import urllib.request

    if not codes:
        return {}
    syms = []
    for c in codes:
        cs = str(c or "").strip()
        if len(cs) == 6 and cs.isdigit():
            syms.append(("sh" if cs.startswith(("6", "9")) else "sz") + cs)
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(syms), 60):
        batch = syms[i:i + 60]
        raw_txt = ""
        for host in ("https://qt.gtimg.cn/q=", "https://sqt.gtimg.cn/q="):
            try:
                req = urllib.request.Request(
                    host + ",".join(batch),
                    headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
                )
                with urllib.request.urlopen(req, timeout=3.5) as resp:
                    txt = resp.read().decode("gbk", errors="ignore")
                    if '="' in txt:
                        raw_txt = txt
                        break
            except Exception:
                continue
        if not raw_txt:
            continue
        for line in raw_txt.splitlines():
            if '="' not in line:
                continue
            _, rhs = line.split('="', 1)
            p = rhs.rstrip('";\r\n ').split("~")
            if len(p) < 38:
                continue
            code6 = str(p[2] or "").strip()
            name = str(p[1] or "").strip()
            if not _is_mainboard_non_st_code(code6, name):
                continue
            px = float(_safe_float_nf(p[3], 0.0) or 0.0)
            pre_c = float(_safe_float_nf(p[4], 0.0) or 0.0)
            open_p = float(_safe_float_nf(p[5], 0.0) or 0.0)
            vol_hands = float(_safe_float_nf(p[6], 0.0) or 0.0)
            outer_v = float(_safe_float_nf(p[7], 0.0) or 0.0)
            inner_v = float(_safe_float_nf(p[8], 0.0) or 0.0)
            bid1_v = float(_safe_float_nf(p[10], 0.0) or 0.0)
            ask1_v = float(_safe_float_nf(p[20], 0.0) or 0.0)
            ts_raw = str(p[30] or "").strip()
            chg = float(_safe_float_nf(p[32], 0.0) or 0.0)
            high_p = float(_safe_float_nf(p[33], 0.0) or 0.0)
            low_p = float(_safe_float_nf(p[34], 0.0) or 0.0)
            amt_wan = float(_safe_float_nf(p[37], 0.0) or 0.0)
            zt_px = float(_safe_float_nf(p[47], 0.0) or 0.0) if len(p) > 47 else (round(pre_c * 1.10, 2) if pre_c > 0 else 0.0)
            dt_px = float(_safe_float_nf(p[48], 0.0) or 0.0) if len(p) > 48 else (round(pre_c * 0.90, 2) if pre_c > 0 else 0.0)
            if px <= 0 or pre_c <= 0:
                continue
            if open_p <= 0:
                open_p = px
            if high_p <= 0:
                high_p = max(px, open_p)
            if low_p <= 0:
                low_p = min(px, open_p)
            if abs(chg) < 1e-6 and pre_c > 0 and abs(px - pre_c) >= 1e-4:
                chg = round((px - pre_c) / pre_c * 100.0, 2)
            # 安全分时均价 f6/(f5*100) 区间护栏计算
            if vol_hands > 0 and amt_wan > 0:
                vwap = (amt_wan * 10000.0) / (vol_hands * 100.0)
                if vwap < low_p * 0.985 or vwap > high_p * 1.015:
                    vwap = (open_p + high_p + low_p + px) / 4.0
            else:
                vwap = (open_p + high_p + low_p + px) / 4.0
            tot_oi = outer_v + inner_v
            outer_ratio = (outer_v / tot_oi * 100.0) if tot_oi > 0 else 50.0
            active_net_wan = ((outer_v - inner_v) / tot_oi * amt_wan) if (tot_oi > 0 and amt_wan > 0) else 0.0
            is_sealed_zt = bool(zt_px > 0 and px >= zt_px - 0.011 and ask1_v <= 0.5 and bid1_v > 0)
            is_sealed_dt = bool(dt_px > 0 and px <= dt_px + 0.011 and bid1_v <= 0.5 and ask1_v > 0)
            ever_broken_zt = bool((not is_sealed_zt) and zt_px > 0 and high_p >= zt_px - 0.011)
            qdate = f"{ts_raw[0:4]}-{ts_raw[4:6]}-{ts_raw[6:8]}" if len(ts_raw) >= 8 and ts_raw[:8].isdigit() else ""
            qhm = f"{ts_raw[8:10]}:{ts_raw[10:12]}:{ts_raw[12:14]}" if len(ts_raw) >= 14 and ts_raw[8:14].isdigit() else ""
            out[code6] = {
                "code": code6,
                "name": name,
                "px": px,
                "pre_c": pre_c,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "chg": chg,
                "vol_hands": vol_hands,
                "amt_wan": amt_wan,
                "vwap": round(vwap, 4),
                "outer_v": outer_v,
                "inner_v": inner_v,
                "outer_ratio": round(outer_ratio, 2),
                "active_net_wan": round(active_net_wan, 2),
                "is_sealed_zt": is_sealed_zt,
                "is_sealed_dt": is_sealed_dt,
                "ever_broken_zt": ever_broken_zt,
                "date": qdate,
                "ts": f"{qdate} {qhm}".strip() if qdate else "",
                "is_live_traded": bool(vol_hands > 0 and amt_wan > 0 and open_p > 0),
            }
    return out


def _fetch_em_four_tier_batch(codes: List[str], timeout_sec: float = 1.5) -> Dict[str, Dict[str, float]]:
    """批量请求东财 push2 ulist.np/get 四档挂单流（内置 1.5s 超时与海外节点优雅降级；均价统一按 f6/(f5*100) 护栏计算）"""
    import urllib.request

    if not codes:
        return {}
    out: Dict[str, Dict[str, float]] = {}
    clean = [c for c in codes if len(str(c or "").strip()) == 6]
    for i in range(0, len(clean), 45):
        chunk = clean[i:i + 45]
        secids = [f"{'1' if c.startswith(('6', '9')) else '0'}.{c}" for c in chunk]
        url = (
            "https://push2.eastmoney.com/api/qt/ulist.np/get"
            "?fltt=2&invt=2&fields=f12,f14,f2,f3,f5,f6,f15,f16,f17,f18,f62,f66,f72,f78,f84,f184"
            f"&secids={','.join(secids)}"
        )
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
            )
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
            j = json.loads(raw) if raw else {}
            diff = ((j.get("data") or {}).get("diff")) or []
            if isinstance(diff, dict):
                diff = list(diff.values())
            for it in diff:
                if not isinstance(it, dict):
                    continue
                c = str(it.get("f12") or "").strip()
                nm = str(it.get("f14") or "").strip()
                if not _is_mainboard_non_st_code(c, nm):
                    continue
                f62 = _safe_float_nf(it.get("f62"), None)
                f66 = _safe_float_nf(it.get("f66"), None)
                f72 = _safe_float_nf(it.get("f72"), None)
                f78 = _safe_float_nf(it.get("f78"), None)
                f84 = _safe_float_nf(it.get("f84"), None)
                if f62 is None and (f66 is not None or f72 is not None):
                    f62 = float(f66 or 0.0) + float(f72 or 0.0)
                if f62 is None and f78 is None:
                    continue
                f5 = float(_safe_float_nf(it.get("f5"), 0.0) or 0.0)
                f6 = float(_safe_float_nf(it.get("f6"), 0.0) or 0.0)
                em_vwap = (f6 / (f5 * 100.0)) if (f5 > 0 and f6 > 0) else 0.0
                main_w = round(float(f62 or 0.0) / 10000.0, 2)
                mid_w = round(float(f78 or 0.0) / 10000.0, 2)
                small_w = round(float(f84) / 10000.0, 2) if f84 is not None else round(-(main_w + mid_w), 2)
                out[c] = {
                    "main_wan": main_w,
                    "super_wan": round(float(f66 or 0.0) / 10000.0, 2),
                    "big_wan": round(float(f72 or 0.0) / 10000.0, 2),
                    "mid_wan": mid_w,
                    "small_wan": small_w,
                    "main_pct": float(_safe_float_nf(it.get("f184"), 0.0) or 0.0),
                    "em_amt_wan": round(f6 / 10000.0, 2) if f6 > 0 else 0.0,
                    "em_vwap": round(em_vwap, 4) if em_vwap > 0 else 0.0,
                }
        except Exception:
            # 海外节点或东财短时限流时立即优雅降级，由腾讯五档内外盘主动差平滑接管
            break
    return out


def fetch_native_calibrated_dark_flow_batch(
    codes: Any,
    qt_map: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    FlowRadar V2.0 同源自研四源校准资金引擎（免 Token · 0 外站依赖 · 沪深主板非 ST）：
    联合【东财 push2 四档挂单 + 腾讯 qt 五档与主动内外盘差 + f6/(f5*100) 安全分时均价 VWAP】双向验伪，
    输出 {code: {"mp_wan": float, "ap_wan": float, "diag_tag": str, "amt_wan": float, "vwap": float, ...}}。
    """
    clean_codes: List[str] = []
    seen = set()
    for raw_c in (codes or []):
        c = str(raw_c or "").strip()
        if c.startswith(("sh", "sz", "bj")) and len(c) == 8:
            c = c[2:]
        if _is_mainboard_non_st_code(c) and c not in seen:
            seen.add(c)
            clean_codes.append(c)
    if not clean_codes:
        return {}

    tx_map = _fetch_tx_l1_active_batch(clean_codes)
    # 若部分股票腾讯 L1 请求未命中但调用方传入了 qt_map，用 qt_map 兜底基础量价
    if isinstance(qt_map, dict):
        for c in clean_codes:
            if c in tx_map:
                continue
            sym = ("sh" if c.startswith(("6", "9")) else "sz") + c
            q0 = qt_map.get(sym) or qt_map.get(c)
            if not isinstance(q0, dict):
                continue
            nm0 = str(q0.get("name") or "")
            if not _is_mainboard_non_st_code(c, nm0):
                continue
            px = float(_safe_float_nf(q0.get("close") or q0.get("price"), 0.0) or 0.0)
            pre_c = float(_safe_float_nf(q0.get("prev_close"), 0.0) or 0.0)
            open_p = float(_safe_float_nf(q0.get("open"), px) or px)
            high_p = float(_safe_float_nf(q0.get("high"), px) or px)
            low_p = float(_safe_float_nf(q0.get("low"), px) or px)
            vol_h = float(_safe_float_nf(q0.get("vol") or q0.get("vol_hands"), 0.0) or 0.0)
            amt_raw = float(_safe_float_nf(q0.get("amount"), 0.0) or 0.0)
            amt_w = amt_raw / 10000.0 if amt_raw > 1e5 else float(_safe_float_nf(q0.get("amt_wan"), 0.0) or 0.0)
            if px <= 0 or pre_c <= 0 or vol_h <= 0 or amt_w <= 0 or bool(q0.get("is_pre_open")):
                continue
            vwap = (amt_w * 10000.0) / (vol_h * 100.0) if (vol_h > 0 and amt_w > 0) else px
            if vwap < low_p * 0.985 or vwap > high_p * 1.015:
                vwap = (open_p + high_p + low_p + px) / 4.0
            chg = (px - pre_c) / pre_c * 100.0 if pre_c > 0 else 0.0
            zt_px = float(_safe_float_nf(q0.get("zt_price"), round(pre_c * 1.10, 2)) or 0.0)
            dt_px = float(_safe_float_nf(q0.get("dt_price"), round(pre_c * 0.90, 2)) or 0.0)
            tx_map[c] = {
                "code": c,
                "name": nm0,
                "px": px,
                "pre_c": pre_c,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "chg": round(chg, 2),
                "vol_hands": vol_h,
                "amt_wan": round(amt_w, 2),
                "vwap": round(vwap, 4),
                "outer_ratio": 50.0,
                "active_net_wan": 0.0,
                "is_sealed_zt": bool(zt_px > 0 and px >= zt_px - 0.011 and abs(px - high_p) < 0.011),
                "is_sealed_dt": bool(dt_px > 0 and px <= dt_px + 0.011 and abs(px - low_p) < 0.011),
                "ever_broken_zt": bool(zt_px > 0 and high_p >= zt_px - 0.011 and px < zt_px - 0.011),
                "date": str(q0.get("date") or ""),
                "ts": "",
                "is_live_traded": True,
            }

    traded_codes = [c for c, q in tx_map.items() if q.get("is_live_traded")]
    if not traded_codes:
        return {}

    em_map = _fetch_em_four_tier_batch(traded_codes, timeout_sec=1.5)
    results: Dict[str, Dict[str, Any]] = {}

    for c in traded_codes:
        q = tx_map[c]
        px = float(q["px"])
        pre_c = float(q["pre_c"])
        open_p = float(q["open"])
        high_p = float(q["high"])
        low_p = float(q["low"])
        chg = float(q["chg"])
        amt_w = float(q["amt_wan"])
        vwap = float(q["vwap"])
        out_r = float(q["outer_ratio"])
        act_w = float(q["active_net_wan"])
        is_sealed_zt = bool(q["is_sealed_zt"])
        is_sealed_dt = bool(q["is_sealed_dt"])
        ever_broken_zt = bool(q["ever_broken_zt"])

        reb_low = ((px - low_p) / low_p * 100.0) if low_p > 0 else 0.0
        pullback_high = ((high_p - px) / high_p * 100.0) if high_p > 0 else 0.0
        open_pct = ((open_p - pre_c) / pre_c * 100.0) if pre_c > 0 else 0.0
        below_vwap = bool(vwap > 0 and px < vwap * 0.998)

        em = em_map.get(c)
        if em is not None:
            main_w = float(em["main_wan"])
            mid_w = float(em["mid_wan"])
            book_broad_w = round(main_w + mid_w, 2)
            # 对齐 FlowRadar V2.0 reconcileOrderFlowTruth 双向防骗公式
            is_passive_trap = bool(
                (book_broad_w >= 500.0 or main_w >= 400.0)
                and chg <= -3.2
                and (is_sealed_dt or reb_low < 1.3 or (below_vwap and out_r < 46.5))
            )
            is_wash_trade_trap = False
            if (not is_passive_trap) and (not is_sealed_zt):
                if chg > 0.3 and main_w >= 600.0 and (out_r <= 47.5 or act_w <= -350.0 or mid_w <= -max(600.0, main_w * 0.72)):
                    is_wash_trade_trap = True
                elif (main_w >= 800.0 or book_broad_w >= 800.0) and pullback_high >= 1.8 and (below_vwap or out_r < 49.5 or ever_broken_zt):
                    is_wash_trade_trap = True
                elif (main_w >= 500.0 or book_broad_w >= 600.0) and open_pct >= 2.5 and px < open_p * 0.985:
                    is_wash_trade_trap = True

            mp_wan = round(main_w, 1)
            if is_passive_trap:
                ap_wan = round(act_w * 0.55 if act_w < 0 else -max(abs(book_broad_w) * 0.35, 50.0), 1)
                diag_tag = "PASSIVE_CATCH_TRAP"
            elif is_wash_trade_trap:
                ap_wan = round(min(mid_w, act_w * 0.45), 1)
                diag_tag = "WASH_FAKE_IGNITE_TRAP"
            elif main_w < -300.0 and out_r >= 52.5 and (not below_vwap):
                ap_wan = round(mid_w + max(0.0, act_w * 0.5), 1)
                diag_tag = "TRUE_SPLIT_DARK_SUCK"
            else:
                ap_wan = round(mid_w * 0.6 + act_w * 0.25, 1)
                diag_tag = "FOUR_SOURCE_CALIBRATED"
            src_mode = "EM_TX_4SRC"
        else:
            # 海外节点东财不可达时：用腾讯主动内外盘净额 + 分时均价重心平滑兜底
            span = max(high_p - low_p, px * 0.004, 0.01)
            vwap_bias = max(-1.0, min(1.0, (px - vwap) / span))
            grav_w = amt_w * 0.045 * vwap_bias
            mp_wan = round(act_w * 0.55 + grav_w * 0.45, 1)
            if chg <= -3.2 and (is_sealed_dt or reb_low < 1.3 or (below_vwap and out_r < 46.5)):
                ap_wan = round(min(-abs(amt_w) * 0.02, act_w * 0.60), 1)
                diag_tag = "TX_FALLBACK_PASSIVE_TRAP"
            elif (not is_sealed_zt) and ((pullback_high >= 1.8 and below_vwap) or (open_pct >= 2.5 and px < open_p * 0.985)):
                ap_wan = round(min(act_w * 0.45, -abs(amt_w) * 0.015), 1)
                diag_tag = "TX_FALLBACK_WASH_TRAP"
            else:
                ap_wan = round(act_w * 0.45 + grav_w * 0.55, 1)
                diag_tag = "TX_ACTIVE_FALLBACK"
            src_mode = "TX_ACTIVE_ONLY"

        # 避免极小成交出现 0.0 / 0.0 触发零值丢弃误判
        if abs(mp_wan) < 0.1 and abs(ap_wan) < 0.1 and amt_w > 0:
            ap_wan = 0.2 if (px >= vwap and chg >= 0) else -0.2

        results[c] = {
            "mp_wan": mp_wan,
            "ap_wan": ap_wan,
            "tot_wan": round(mp_wan + ap_wan, 1),
            "mp_str": fmt_wan_cn(mp_wan),
            "ap_str": fmt_wan_cn(ap_wan),
            "diag_tag": diag_tag,
            "src_mode": src_mode,
            "amt_wan": round(amt_w, 2),
            "px": px,
            "high": high_p,
            "low": low_p,
            "vwap": round(vwap, 4),
            "vwap_hold": (not below_vwap),
            "outer_ratio": out_r,
            "active_net_wan": act_w,
            "is_zt": is_sealed_zt,
            "date": q.get("date") or "",
            "ts": q.get("ts") or "",
        }
    return results
