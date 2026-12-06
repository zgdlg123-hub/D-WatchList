"""
sys2_plugin_v193.py — 「🔷 首板与起爆」V21.4 高换手分歧首板狙击枪 ＋ L2波段差分 ＋ 黑天鹅硬否决插件
================================================================================
24人顶级实战投研与终端工程委员会定案（100% 原生对接 v19_3_core_strategy.py V21.3）：
1) 全面对齐 6 年 2934 只主板零水分双盲结论：
   - 永久聚焦精锐副攻狙击枪：👑王牌高换手分歧首板(换手>10%·双盲PF 3.1+) ＋ 🎯真空高换手首板(换手>6%+压顶≤5%·双盲PF 2.1+)；
   - 已关闭亏钱的 <=6% 缩量首板与旧底部起爆选股，仅保留旧 F01 持仓退出兼容不误伤老单；
   - 买点升级为微低开(-1.5%~+0.5%)全天动态低吸带(-1.5%~-0.5%)，砸穿-3.5%作废；
   - 卖点默认升级为 D2 动态状态机(-5.2%绝对硬红线 / +3.5%先卖半或阶梯锁利 / 余半顺5日线一直拿 / 封涨停豁免)。
2) 深化老王盘中 15分钟大段 × 3分钟小段波段差分联动，直接透出 l2_wave_ui 供前端展示；
3) 接入黑天鹅硬预警一票否决（black_swan_info）：非持仓强制锁死 REJECT 严禁接飞刀，持仓立刻切顶格红警避险；
4) 图表标注 100% 纯汉字（红线一：首 / 起），零英文缩写泄漏。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

import v19_3_core_strategy as s2core

SYS2_UI_META: Dict[str, Any] = {
    "strategy_id": "sys2_v193",
    "room_name": "🔷 首板与起爆",
    "room_short": "首板与起爆",
    "room_desc": "V21.4 精锐狙击枪 · 👑高换手分歧首板(>10%换手·双盲PF>3.0) ＋ 🎯真空高换手首板(>6%换手/压顶≤5%) · D2走好顺5日线一直拿",
    "quick_guide": [
        "【精锐狙击枪定位】6年2934只主板零水分双盲定版：已砍掉亏钱的缩量(≤6%)首板与旧底部起爆，只留高换手分歧首板（👑换手>10%王牌 / 🎯换手>6%+压顶≤5%真空板，副攻2槽×25%仓）。",
        "【大盘与时间总闸】上证站稳20日线 ＋ 全主板暖盘(涨超45%且3日均超45%) ＋ 实际买入日≠周五(周五盘后选股周一买放行) ＋ 跌停<25家 ＋ 自动避开1月下旬/4月下旬财报雷窗。",
        "【动态低吸买法】次日开盘落在 -1.5% ~ +0.5% 微低开/平开带最优，全天回踩 -0.5% ~ -1.5% 企稳且老王大小段无出逃时低吸；砸穿 -3.5% 硬破位作废，高开过大绝不追。",
        "【D2动态卖法与黑天鹅防线】绝对硬红线 -5.2% 无视一切资金数据秒砍；命中黑天鹅警报一票否决；走好冲 +3.5% 先卖半或阶梯锁利，余半抬保本顺5日线一直拿（封涨停无条件豁免）。",
    ],
    "cond_cn": {
        "COND_F05_LOCK": {
            "priority": 1,
            "icon": "🎯",
            "cn_name": "狙击·高换手分歧首板",
            "style_cn": "精锐副攻(25%·走好顺5日线)",
            "buy_hint": "次日微低开(-1.5%~+0.5%)回踩-0.5%~-1.5%企稳低吸",
        },
        "COND_F01_VCP": {
            "priority": 2,
            "icon": "🌋",
            "cn_name": "旧持仓兼容·底部起爆",
            "style_cn": "旧持仓兼容(破10日线走)",
            "buy_hint": "已关闭新选，仅守护历史持仓",
        },
    },
}


def get_sys2_plugin_manifest() -> Dict[str, Any]:
    cfg5 = s2core.V19_3_CONFIG["COND_F05_LOCK"]
    cfg1 = s2core.V19_3_CONFIG["COND_F01_VCP"]
    return {
        "strategy_id": SYS2_UI_META["strategy_id"],
        "version": s2core.V19_3_CONFIG["version"],
        "room_name": SYS2_UI_META["room_name"],
        "room_short": SYS2_UI_META["room_short"],
        "room_desc": SYS2_UI_META["room_desc"],
        "quick_guide": list(SYS2_UI_META["quick_guide"]),
        "chart_kind": "sys2_5charts",
        "slots": {
            "COND_F05_LOCK": {"max_slots": cfg5["max_slots"], "slot_pct": int(round(cfg5["slot_weight"] * 100))},
            "COND_F01_VCP": {"max_slots": cfg1["max_slots"], "slot_pct": int(round(cfg1["slot_weight"] * 100))},
        },
    }


def _clean_f(v: Any, nd: int = 2) -> Optional[float]:
    try:
        f = float(v)
        if np.isnan(f) or np.isinf(f):
            return None
        return round(f, nd)
    except Exception:
        return None


def _rmean(arr: np.ndarray, win: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = (cs[win:] - cs[:-win]) / float(win)
    return out


def build_sys2_chart_series(df_ohlcv: pd.DataFrame, cond_id: str = "", sig_close: float = 0.0) -> Optional[Dict[str, Any]]:
    if df_ohlcv is None or len(df_ohlcv) < 65:
        return None
    col_map = {str(c).lower(): c for c in df_ohlcv.columns}
    c_date = col_map.get("date") or col_map.get("trade_date") or col_map.get("time")
    c_open = col_map.get("open") or col_map.get("o")
    c_high = col_map.get("high") or col_map.get("h")
    c_low = col_map.get("low") or col_map.get("l")
    c_close = col_map.get("close") or col_map.get("c")
    c_vol = col_map.get("volume") or col_map.get("vol") or col_map.get("v")
    if not all([c_open, c_high, c_low, c_close, c_vol]):
        return None

    dates_all = [str(x)[:10] for x in df_ohlcv[c_date]] if c_date else [""] * len(df_ohlcv)
    O = df_ohlcv[c_open].to_numpy(dtype=np.float64)
    H = df_ohlcv[c_high].to_numpy(dtype=np.float64)
    L = df_ohlcv[c_low].to_numpy(dtype=np.float64)
    C = df_ohlcv[c_close].to_numpy(dtype=np.float64)
    V = df_ohlcv[c_vol].to_numpy(dtype=np.float64)
    n = len(C)

    ma5, ma10, ma20, ma60 = _rmean(C, 5), _rmean(C, 10), _rmean(C, 20), _rmean(C, 60)
    mv5, mv20 = _rmean(V, 5), _rmean(V, 20)
    prev_C = np.roll(C, 1)
    prev_C[0] = np.nan

    start = max(60, n - 75)
    win_arr, ov_arr, udv_arr, vol_bars = [], [], [], []
    for idx in range(start, n):
        ci = float(C[idx])
        w_v = V[idx - 59:idx + 1]
        tot_v = float(np.sum(w_v))
        typ_p = (H[idx - 59:idx + 1] + L[idx - 59:idx + 1] + 2.0 * C[idx - 59:idx + 1]) / 4.0
        if tot_v > 0 and ci > 0:
            win_arr.append(round(float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0, 1))
            ov_arr.append(round(float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0, 1))
        else:
            win_arr.append(None)
            ov_arr.append(None)

        sub_c = C[idx - 9:idx + 1]
        sub_pc = prev_C[idx - 9:idx + 1]
        sub_v = V[idx - 9:idx + 1]
        up_m = sub_c >= sub_pc
        dn_m = sub_c < sub_pc
        up_av = float(np.sum(sub_v[up_m])) / max(int(np.sum(up_m)), 1)
        dn_av = float(np.sum(sub_v[dn_m])) / max(int(np.sum(dn_m)), 1)
        udv_arr.append(round(min(up_av / max(dn_av, 1e-6), 5.0), 2))
        vol_bars.append({
            "value": round(float(V[idx]) / 10000.0, 2),
            "itemStyle": {"color": "#ef4444" if float(C[idx]) >= float(O[idx]) else "#22c55e"},
        })

    cfg5 = s2core.V19_3_CONFIG["COND_F05_LOCK"]
    cfg1 = s2core.V19_3_CONFIG["COND_F01_VCP"]
    rc = float(sig_close) if float(sig_close or 0.0) > 0 else float(C[-1])
    is_f05 = (cond_id == "COND_F05_LOCK")
    is_f01 = (cond_id == "COND_F01_VCP")

    if is_f05:
        buy_line = round(rc * (1.0 + cfg5["dip_zone_high"] / 100.0), 2)
        stop_line = round(buy_line * (1.0 + cfg5["hard_stop_pct"] / 100.0), 2)
        cond_cn = "高换手分歧首板狙击"
    elif is_f01:
        buy_line = round(rc, 2)
        stop_line = round(rc * (1.0 + cfg1["hard_stop_pct"] / 100.0), 2)
        cond_cn = "底部蓄势起爆"
    else:
        buy_line = round(rc, 2)
        stop_line = round(rc * 0.948, 2)
        cond_cn = "首板狙击体检"

    # 红线一：图表内部 100% 纯汉字单字标注（首 / 起）
    marks = []
    if is_f05 or is_f01:
        marks.append([
            n - 1 - start,
            _clean_f(L[-1] * 0.985),
            "首" if is_f05 else "起",
            "#facc15" if is_f05 else "#38bdf8",
            "low",
        ])

    return {
        "chart_kind": "sys2_5charts",
        "cond_id": cond_id or "DIAG",
        "cond_cn": cond_cn,
        "is_f05": is_f05,
        "is_f01": is_f01,
        "buy_line": buy_line,
        "stop_line": stop_line,
        "dates": [d[5:] for d in dates_all[start:]],
        "ohlc": [[_clean_f(O[k]), _clean_f(C[k]), _clean_f(L[k]), _clean_f(H[k])] for k in range(start, n)],
        "ma5": [_clean_f(x) for x in ma5[start:]],
        "ma10": [_clean_f(x) for x in ma10[start:]],
        "ma20": [_clean_f(x) for x in ma20[start:]],
        "ma60": [_clean_f(x) for x in ma60[start:]],
        "marks": marks,
        "win_chip": win_arr,
        "ov_ratio": ov_arr,
        "udv10": udv_arr,
        "vol_bars": vol_bars,
        "mv5": [_clean_f(x / 10000.0, 2) for x in mv5[start:]],
        "mv20": [_clean_f(x / 10000.0, 2) for x in mv20[start:]],
        "last_ma5": _clean_f(ma5[-1]),
        "last_ma10": _clean_f(ma10[-1]),
        "last_win_chip": win_arr[-1] if win_arr else None,
        "last_ov_ratio": ov_arr[-1] if ov_arr else None,
        "last_udv10": udv_arr[-1] if udv_arr else None,
    }


def build_sys2_exit_profile(cond_id: str, f05_exit_mode: str = "D2_SPLIT_MA5") -> Dict[str, Any]:
    if cond_id == "COND_F05_LOCK":
        c5 = s2core.V19_3_CONFIG["COND_F05_LOCK"]
        mode_u = str(f05_exit_mode or c5.get("default_exit_mode") or "D2_SPLIT_MA5").upper()
        if mode_u == "D2_SPLIT_MA5":
            return {
                "strategy_id": SYS2_UI_META["strategy_id"],
                "cond_id": "COND_F05_LOCK",
                "rule_id": "sys2_f05_d2",
                "rule_cn": "分歧首板·D2动态(+3.5%卖半顺5日线/硬损-5.2%)",
                "soft_stop_pct": c5["soft_stop_pct"],
                "hard_stop_pct": c5["hard_stop_pct"],
                "profit_alert_pct": c5["profit_alert_pct"],
                "profit_target_pct": c5["profit_target_pct"],
                "profit_floor_lock_pct": c5["profit_floor_lock_pct"],
                "trend_ma": 5,
                "max_hold_days": 30,
                "f05_exit_mode": mode_u,
            }
        is_t2 = (mode_u == "T2_FAST")
        max_d = c5["max_hold_days_t2"] if is_t2 else c5["max_hold_days_sell7"]
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "cond_id": "COND_F05_LOCK",
            "rule_id": "sys2_f05_t2fast" if is_t2 else "sys2_f05_sell7",
            "rule_cn": "分歧首板·2天快周转(+4.5%锁+3%垫/硬损-5.2%)" if is_t2 else "分歧首板·卖7稳健(5天/硬损-5.2%)",
            "soft_stop_pct": c5["soft_stop_pct"],
            "hard_stop_pct": c5["hard_stop_pct"],
            "profit_alert_pct": c5["profit_alert_pct"],
            "profit_target_pct": c5["profit_target_pct"],
            "profit_floor_lock_pct": c5["profit_floor_lock_pct"],
            "max_hold_days": max_d,
            "f05_exit_mode": mode_u,
        }
    c1 = s2core.V19_3_CONFIG["COND_F01_VCP"]
    return {
        "strategy_id": SYS2_UI_META["strategy_id"],
        "cond_id": "COND_F01_VCP",
        "rule_id": "sys2_f01_ma10_t20",
        "rule_cn": "旧起爆兼容(硬损-6.5%/盈超+5%破10日线走)",
        "soft_stop_pct": c1["soft_stop_pct"],
        "hard_stop_pct": c1["hard_stop_pct"],
        "swing_profit_arm_pct": c1["swing_profit_arm_pct"],
        "trail_ma": 10,
        "max_hold_days": c1["max_hold_days"],
    }


def build_sys2_price_ruler(
    cur_px: float,
    ref_close: float,
    cond_id: str,
    last_ma10: Optional[float] = None,
    last_ma5: Optional[float] = None,
    is_t1_watch: bool = False,
    is_holding: bool = False,
    hold_cost: float = 0.0,
) -> Dict[str, Any]:
    px = round(float(cur_px or 0.0), 2)
    rc = round(float(ref_close or px or 0.0), 2)
    c5 = s2core.V19_3_CONFIG["COND_F05_LOCK"]
    c1 = s2core.V19_3_CONFIG["COND_F01_VCP"]
    is_f05 = (cond_id == "COND_F05_LOCK")

    if is_holding and hold_cost > 0:
        hc = round(float(hold_cost), 3)
        if is_f05:
            hard_s = round(hc * (1.0 + c5["hard_stop_pct"] / 100.0), 2)
            soft_s = round(hc * (1.0 + c5["soft_stop_pct"] / 100.0), 2)
            split35 = round(hc * (1.0 + c5["profit_alert_pct"] / 100.0), 2)
            ma5_v = round(float(last_ma5 or hc), 2)
            stage = "🚨 破-5.2%绝对硬红线" if (px > 0 and px <= hard_s) else ("🔥 达+3.5%先卖半·余半顺5日线拿" if px >= split35 else "🎯 D2动态趋势守护中")
            return {
                "mode": "holding_f05",
                "title": f"🎯 分歧首板防守尺（成本 {hc:.2f} · 现价 {px:.2f}）",
                "stage": stage, "cur_px": px,
                "stop_line": hard_s, "buy_lo": soft_s, "buy_hi": ma5_v, "sell_lo": split35, "sell_hi": round(hc * 1.08, 2),
                "items": [
                    {"key": "hard_stop", "label": "🔴 绝对硬线(-5.2%)", "price": hard_s, "copy": f"{hard_s:.2f}", "tone": "bad"},
                    {"key": "soft_stop", "label": "🟠 软止损(-4.5%)", "price": soft_s, "copy": f"{soft_s:.2f}", "tone": "warn"},
                    {"key": "ma5", "label": "📐 5日顺势线", "price": ma5_v, "copy": f"{ma5_v:.2f}", "tone": "hi"},
                    {"key": "split35", "label": "🎯 先卖半(+3.5%)", "price": split35, "copy": f"{split35:.2f}", "tone": "good"},
                ],
            }
        hard_s = round(hc * (1.0 + c1["hard_stop_pct"] / 100.0), 2)
        soft_s = round(hc * (1.0 + c1["soft_stop_pct"] / 100.0), 2)
        arm5 = round(hc * (1.0 + c1["swing_profit_arm_pct"] / 100.0), 2)
        ma10_v = round(float(last_ma10 or hc), 2)
        stage = "🚨 破-6.5%绝对硬红线" if (px > 0 and px <= hard_s) else ("🔥 盈超+5%·收盘守10日线" if px >= arm5 else "🌋 旧起爆持仓守护中")
        return {
            "mode": "holding_f01",
            "title": f"🌋 旧起爆波段尺（成本 {hc:.2f} · 现价 {px:.2f}）",
            "stage": stage, "cur_px": px,
            "stop_line": hard_s, "buy_lo": soft_s, "buy_hi": ma10_v, "sell_lo": arm5, "sell_hi": round(hc * 1.15, 2),
            "items": [
                {"key": "hard_stop", "label": "🔴 绝对硬线(-6.5%)", "price": hard_s, "copy": f"{hard_s:.2f}", "tone": "bad"},
                {"key": "soft_stop", "label": "🟠 软止损(-6.0%)", "price": soft_s, "copy": f"{soft_s:.2f}", "tone": "warn"},
                {"key": "ma10", "label": "📐 10日离场线", "price": ma10_v, "copy": f"{ma10_v:.2f}", "tone": "hi"},
                {"key": "arm5", "label": "🎯 激活线(+5%)", "price": arm5, "copy": f"{arm5:.2f}", "tone": "good"},
            ],
        }

    if is_f05:
        brk = round(rc * (1.0 + c5["hard_break_pct"] / 100.0), 2)
        dip_lo = round(rc * (1.0 + c5["dip_zone_low"] / 100.0), 2)
        dip_hi = round(rc * (1.0 + c5["dip_zone_high"] / 100.0), 2)
        split35 = round(dip_hi * (1.0 + c5["profit_alert_pct"] / 100.0), 2)
        stage = (
            "📅 今日高换手首板·明日全天盯绿低吸" if not is_t1_watch
            else ("🚨 砸穿-3.5%硬破位作废" if (px > 0 and px < brk)
                  else ("🟢 已入-0.5%~-1.5%黄金低吸带" if (px > 0 and dip_lo <= px <= dip_hi * 1.003)
                        else ("🔴 偏高不追·等回踩微绿" if px > dip_hi * 1.005 else "🎯 等待回踩企稳")))
        )
        return {
            "mode": "f05_t1" if is_t1_watch else "f05_t0",
            "title": f"🎯 分歧首板动态低吸尺（首板收 {rc:.2f} · 现价 {px:.2f}）",
            "stage": stage, "cur_px": px,
            "stop_line": brk, "buy_lo": dip_lo, "buy_hi": dip_hi, "sell_lo": split35, "sell_hi": round(dip_hi * 1.07, 2),
            "items": [
                {"key": "brk", "label": "🔴 破位作废(-3.5%)", "price": brk, "copy": f"{brk:.2f}", "tone": "bad"},
                {"key": "dip_lo", "label": "🟢 深吸下沿(-1.5%)", "price": dip_lo, "copy": f"{dip_lo:.2f}", "tone": "good"},
                {"key": "dip_hi", "label": "🟢 浅绿吸点(-0.5%)", "price": dip_hi, "copy": f"{dip_hi:.2f}", "tone": "good"},
                {"key": "split35", "label": "🎯 先卖半(+3.5%)", "price": split35, "copy": f"{split35:.2f}", "tone": "hi"},
            ],
        }

    hard_s = round(rc * (1.0 + c1["hard_stop_pct"] / 100.0), 2)
    soft_s = round(rc * (1.0 + c1["soft_stop_pct"] / 100.0), 2)
    arm5 = round(rc * (1.0 + c1["swing_profit_arm_pct"] / 100.0), 2)
    ma10_v = round(float(last_ma10 or rc), 2)
    return {
        "mode": "f01_diag",
        "title": f"🩺 首板狙击参考尺（现价 {px:.2f}）",
        "stage": "⚪ 当前未命中高换手分歧首板狙击枪",
        "cur_px": px,
        "stop_line": hard_s, "buy_lo": round(rc * 0.985, 2), "buy_hi": round(rc * 0.995, 2), "sell_lo": arm5, "sell_hi": round(rc * 1.12, 2),
        "items": [
            {"key": "hard_stop", "label": "🔴 绝对硬线(-5.2%)", "price": round(rc * 0.948, 2), "copy": f"{round(rc * 0.948, 2):.2f}", "tone": "bad"},
            {"key": "dip_lo", "label": "🟢 参考低吸(-1.5%)", "price": round(rc * 0.985, 2), "copy": f"{round(rc * 0.985, 2):.2f}", "tone": "good"},
            {"key": "ma10", "label": "📐 当前10日线", "price": ma10_v, "copy": f"{ma10_v:.2f}", "tone": "hi"},
            {"key": "arm5", "label": "🎯 参考目标(+5%)", "price": arm5, "copy": f"{arm5:.2f}", "tone": "good"},
        ],
    }


def _run_l2_wave_decision(
    cond_id: str,
    code: str,
    prev_close: float,
    open_px: float,
    intraday_pts: List[Dict[str, Any]],
    is_t1_watch: bool,
    is_holding: bool,
    hold_info: Optional[Dict[str, Any]],
    last_ma10: Optional[float],
    f05_exit_mode: str = "D2_SPLIT_MA5",
) -> Optional[Dict[str, Any]]:
    if not intraday_pts:
        return None
    dec = s2core.V19_3DecisionEngine()
    last_res = None
    hinfo = hold_info or {}
    for pt in intraday_pts:
        snap = s2core.L2Snapshot(
            ts_str=str(pt.get("ts") or "09:35"),
            price=float(pt.get("px") or 0.0),
            avg_price=float(pt.get("vwap") or pt.get("px") or 0.0),
            cum_amt=float(pt.get("amt") or 0.0),
            cum_dark=float(pt.get("ap") or 0.0),
            cum_bright=float(pt.get("mp") or 0.0),
            high=float(pt.get("hi") or pt.get("px") or 0.0),
            low=float(pt.get("lo") or pt.get("px") or 0.0),
            is_limit_up=bool(pt.get("zt", False)),
        )
        if is_holding and float(hinfo.get("hold_cost") or 0.0) > 0:
            last_res = dec.evaluate_position_exit(
                code=code,
                cond_id=cond_id or "COND_F05_LOCK",
                entry_px=float(hinfo["hold_cost"]),
                hold_days=int(hinfo.get("hold_trade_days") or 0),
                peak_px_since_entry=float(hinfo.get("hold_peak") or hinfo["hold_cost"]),
                snap=snap,
                ma10=last_ma10,
                f05_exit_mode=f05_exit_mode,
            )
        elif cond_id == "COND_F05_LOCK" and is_t1_watch and prev_close > 0 and open_px > 0:
            last_res = dec.evaluate_f05_dip_buy(code=code, prev_close=prev_close, open_px=open_px, snap=snap)
        elif cond_id == "COND_F01_VCP":
            last_res = dec.evaluate_f01_tail_buy(code=code, snap=snap)
    return last_res


def _quadrant_cn(q_code: str) -> str:
    return {
        "BIG_RED_SMALL_RED": "🟢 15分大段与3分小段双红共振(主力持续强承接)",
        "BIG_RED_SMALL_GREEN": "🟡 大段偏红、近3分回吐(收紧防守防回撤)",
        "BIG_WEAK_SMALL_RED": "🟢 大段平稳、近3分转强吸筹",
        "BIG_GREEN_SMALL_GREEN": "🔴 15分大段与3分小段共振出逃",
        "BIG_GREEN_CAUTION": "🟠 大段偏绿流出(警惕承接不足)",
        "NEUTRAL_WAIT": "⚪ 大小段多空均衡(继续观察)",
        "OFFLINE": "⚪ 实时外挂暂未连续刷新(按纯价格纪律守护)",
    }.get(str(q_code or ""), "⚪ 待盘中连续快照刷新")


def _sanitize_cn_reason(raw_reason: str) -> str:
    s = str(raw_reason or "")
    repl = [
        ("BIG_RED_SMALL_RED", "大小段双红共振"),
        ("BIG_RED_SMALL_GREEN", "大红小绿回吐"),
        ("BIG_WEAK_SMALL_RED", "大稳小红转强"),
        ("BIG_GREEN_SMALL_GREEN", "大小段共振出逃"),
        ("BIG_GREEN_CAUTION", "大段偏绿流出"),
        ("NEUTRAL_WAIT", "多空均衡"),
        ("OFFLINE", "外挂断流"),
        ("L2_HIST_NA", "暂无前日暗盘记录"),
        ("F05", "高换手分歧首板"),
        ("F01", "底部起爆"),
        ("MA10", "10日均线"),
        ("MA5", "5日均线"),
        ("L2", "老王实时资金"),
        ("T0", "当日"),
    ]
    for k, v in repl:
        s = s.replace(k, v)
    return s


def _extract_wave_ui(lw_eval: Optional[Dict[str, Any]], l2_res: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    wd = (lw_eval or {}).get("wave_diff") if isinstance(lw_eval, dict) else None
    if isinstance(wd, dict) and (wd.get("dr_big") is not None or wd.get("ready")):
        return wd
    if isinstance(l2_res, dict) and isinstance(l2_res.get("l2"), dict):
        l2 = l2_res["l2"]
        if l2.get("l2_status") == "ONLINE":
            q = str(l2.get("quadrant") or "")
            return {
                "ready": True,
                "quadrant": q,
                "quadrant_cn": _quadrant_cn(q),
                "dr_big": l2.get("dr_big"),
                "dr_small": l2.get("dr_small"),
                "br_small": l2.get("br_small"),
                "div_small": l2.get("div_small"),
                "bright_up_dark_out": bool(l2.get("bright_up_dark_out")),
                "thin_vol": bool(l2.get("small_vol_thin")),
                "badge": f"{_quadrant_cn(q)} · 大段{l2.get('dr_big', 0):+.1f}% / 小段{l2.get('dr_small', 0):+.1f}%",
                "text": _sanitize_cn_reason(l2_res.get("reason") or ""),
            }
    return None


def analyze_stock_sys2_v193(
    df_ohlcv: pd.DataFrame,
    q: Optional[Dict[str, Any]] = None,
    sh_bull20: bool = True,
    sh_ma60_safe: bool = True,
    mkt_up_ok: bool = True,
    nuke_safe: bool = True,
    recent_dark_3d: Optional[List[Dict[str, float]]] = None,
    intraday_pts: Optional[List[Dict[str, Any]]] = None,
    lw_eval: Optional[Dict[str, Any]] = None,
    is_t1_watch: bool = False,
    saved_hits: Optional[List[Dict[str, Any]]] = None,
    sig_close: float = 0.0,
    is_holding: bool = False,
    hold_info: Optional[Dict[str, Any]] = None,
    f05_exit_mode: str = "D2_SPLIT_MA5",
    force_chart: bool = False,
    black_swan_info: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    q = q or {}
    code = str(q.get("code") or "").strip()
    name = str(q.get("name") or code).strip()
    float_mv = float(q.get("float_mv") or 0.0)
    capital = float(q.get("capital") or 0.0)
    free_turn = q.get("turnover") if (q.get("turnover") and float(q.get("turnover")) > 0) else None
    cur_px = float(q.get("close") or (float(df_ohlcv["close"].iloc[-1]) if (df_ohlcv is not None and len(df_ohlcv) > 0) else 0.0))
    open_px = float(q.get("open") or cur_px)

    live_hits = s2core.eval_v19_3_two_conditions(
        df_ohlcv=df_ohlcv,
        code=code,
        name=name,
        float_mv=float_mv,
        capital=capital,
        free_turnover_pct=free_turn,
        sh_bull20=bool(sh_bull20),
        sh_ma60_safe=bool(sh_ma60_safe),
        mkt_up_ok=bool(mkt_up_ok),
        nuke_safe=bool(nuke_safe),
        f05_exit_mode=f05_exit_mode,
    )
    active_hits = live_hits if live_hits else (list(saved_hits) if (is_t1_watch and isinstance(saved_hits, list) and saved_hits) else [])

    if (not active_hits) and (not force_chart) and (not is_holding):
        return None

    for h in active_hits:
        h["hist_dark_audit"] = s2core.eval_hist_dark_pool_3d(h["cond_id"], recent_dark_3d)
    if active_hits:
        active_hits = s2core.rank_daily_candidates(active_hits)
        best_h = active_hits[0]
    else:
        best_h = None

    cond_id = best_h["cond_id"] if best_h else ""
    ref_c = float(sig_close) if (is_t1_watch and float(sig_close or 0.0) > 0) else (float(best_h["close"]) if best_h else cur_px)
    s2_chart = build_sys2_chart_series(df_ohlcv, cond_id=cond_id, sig_close=ref_c)
    last_ma10 = (s2_chart or {}).get("last_ma10")
    last_ma5 = (s2_chart or {}).get("last_ma5")
    bs_hit = bool(isinstance(black_swan_info, dict) and black_swan_info.get("hit"))
    bs_reason = str((black_swan_info or {}).get("reason") or "")

    if not best_h:
        win_c = (s2_chart or {}).get("last_win_chip")
        ov_r = (s2_chart or {}).get("last_ov_ratio")
        udv_v = (s2_chart or {}).get("last_udv10")
        ruler = build_sys2_price_ruler(
            cur_px, ref_c, "COND_F01_VCP", last_ma10=last_ma10, last_ma5=last_ma5,
            is_holding=is_holding, hold_cost=float((hold_info or {}).get("hold_cost") or 0.0),
        )
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "room_name": SYS2_UI_META["room_name"],
            "matched": False, "cond_id": "",
            "tier_icon": "🩺", "tier_cn": "未命中高换手分歧首板",
            "priority": 9, "priority_tier": 0, "score": 0.0,
            "status": "REJECT" if bs_hit else "NO_MATCH",
            "tone": "stop" if bs_hit else "wait",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"🦢 黑天鹅警报 · {black_swan_info.get('kw', '硬雷')}严禁介入" if bs_hit else "⚪ 当前未命中「高换手分歧首板狙击枪」",
            "ruler": ruler,
            "exit_profile": build_sys2_exit_profile("COND_F05_LOCK", f05_exit_mode=f05_exit_mode),
            "plain_diag": {
                "status_line": f"现价 {cur_px:.2f}，近60日获利盘 {win_c if win_c is not None else '-'}%、上方2~12%套牢压顶 {ov_r if ov_r is not None else '-'}%、近10日吸筹量比 {udv_v if udv_v is not None else '-'}倍。",
                "money_line": str((lw_eval or {}).get("summary") or "未查今日老王明暗盘。"),
                "action_line": (f"🦢 {bs_reason}，严禁低吸或抄底！" if bs_hit else "当前不满足V21.4高换手分歧首板狙击门槛（需≥30亿非一字首板、换手>10%王牌或换手>6%+压顶≤5%真空板），请切回三核波段查看。"),
            },
            "black_swan": black_swan_info if bs_hit else None,
            "sys2_hits": [], "sys2_chart": s2_chart, "l2_wave": None,
            "l2_wave_ui": _extract_wave_ui(lw_eval, None),
        }

    is_f05 = (cond_id == "COND_F05_LOCK")
    cmeta = dict(SYS2_UI_META["cond_cn"][cond_id])
    if is_f05 and float(best_h.get("turnover_pct") or 0.0) >= 10.0:
        cmeta["icon"] = "👑"
        cmeta["cn_name"] = "王牌·高换手分歧首板(>10%)"
    elif is_f05:
        cmeta["icon"] = "🎯"
        cmeta["cn_name"] = "狙击·真空高换手首板(>6%/压≤5%)"

    hist_audit = best_h.get("hist_dark_audit") or {"zone": "NA", "pass_audit": True, "score_bonus": 0.0, "reason": "待验老王暗盘"}
    slot_pct = round(float(best_h.get("slot_weight") or (0.25 if is_f05 else 0.125)) * 100.0, 1)
    ruler = build_sys2_price_ruler(
        cur_px=cur_px, ref_close=ref_c, cond_id=cond_id, last_ma10=last_ma10, last_ma5=last_ma5,
        is_t1_watch=is_t1_watch, is_holding=is_holding,
        hold_cost=float((hold_info or {}).get("hold_cost") or 0.0),
    )
    exit_profile = build_sys2_exit_profile(cond_id, f05_exit_mode=f05_exit_mode)
    l2_res = _run_l2_wave_decision(
        cond_id=cond_id, code=code, prev_close=ref_c, open_px=open_px,
        intraday_pts=intraday_pts or [], is_t1_watch=is_t1_watch,
        is_holding=is_holding, hold_info=hold_info, last_ma10=last_ma10,
        f05_exit_mode=f05_exit_mode,
    )
    wave_ui = _extract_wave_ui(lw_eval, l2_res)

    mv_cn = best_h.get("mv_tier") or f"流通{float_mv:.0f}亿"
    turn_str = f"换手 {best_h.get('turnover_pct', 0):.1f}%、" if best_h.get("turnover_pct") is not None else ""
    status_line = (
        f"命中「{cmeta['icon']} {cmeta['cn_name']}」（{cmeta['style_cn']} · {mv_cn}），现价 {cur_px:.2f}。"
        f"{turn_str}近60日获利盘 {best_h['win_chip']:.1f}%、上方套牢压顶 {best_h['ov_ratio']:.1f}%、近10日吸筹量比 {best_h['udv10']:.2f}倍。"
    )

    money_parts = []
    if hist_audit.get("zone") != "NA":
        z_ic = {"GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴"}.get(hist_audit["zone"], "⚪")
        money_parts.append(f"{z_ic} 近3日暗盘前验：{_sanitize_cn_reason(hist_audit['reason'])}（当日占比{hist_audit.get('dr_t0', 0):+.1f}% / 3日加权{hist_audit.get('dr_3d_w', 0):+.1f}%）")
    elif isinstance(lw_eval, dict) and lw_eval.get("has_lw"):
        money_parts.append(str(lw_eval.get("day_text") or lw_eval.get("summary") or ""))
    else:
        money_parts.append("尚未查老王明暗盘（未验老王绝不定好坏，请先点「验老王」确认主力真假）")

    if wave_ui and wave_ui.get("badge"):
        money_parts.append(f"盘中15分×3分差分：{wave_ui['badge']}")
    money_line = "；".join(p for p in money_parts if p)

    # 1) 持仓守护（最高优先级：黑天鹅警报 > 绝对硬止损 > 5日线/D2动态止盈）
    if is_holding and float((hold_info or {}).get("hold_cost") or 0.0) > 0:
        hc = float(hold_info["hold_cost"])
        pnl = (cur_px - hc) / hc * 100.0 if (hc > 0 and cur_px > 0) else 0.0
        hd = int(hold_info.get("hold_trade_days") or 0)
        if bs_hit:
            return {
                "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
                "matched": True, "cond_id": cond_id,
                "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
                "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
                "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
                "status": "HOLD_BLACK_SWAN", "tone": "stop",
                "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
                "headline": f"🦢 持仓黑天鹅警报({pnl:+.1f}%) · 优先反抽避险",
                "ruler": ruler, "exit_profile": exit_profile,
                "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": f"🦢 {bs_reason}！持仓立刻拉响一级风控，优先趁反抽清仓/破分时均价秒走！"},
                "black_swan": black_swan_info, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
            }
        hard_s = ruler["stop_line"]
        is_hard = (cur_px > 0 and cur_px <= hard_s)
        if is_hard:
            tone, headline = "stop", f"🔴 触及绝对硬红线({pnl:+.1f}%) · 立刻秒砍"
            action_line = f"现价 {cur_px:.2f} 已砸穿绝对硬红线 {hard_s:.2f}，无视一切资金数据强制清仓！"
        elif l2_res:
            act = l2_res["action"]
            is_sell = act.startswith(("FORCE_SELL", "SELL_"))
            tone = "stop" if "STOP" in act else ("warn" if is_sell else "hold")
            headline = f"{'🔴 触发卖出信号' if is_sell else '💼 持仓D2动态守护'}（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"{_sanitize_cn_reason(l2_res['reason'])}。当前规则：{exit_profile['rule_cn']}。"
        else:
            tone = "warn" if (pnl >= 3.5 and is_f05) else "hold"
            headline = f"🎯 达+3.5%卖半/锁利区({pnl:+.1f}%)" if (pnl >= 3.5 and is_f05) else f"💼 持仓D2守护中（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"执行「{exit_profile['rule_cn']}」：下守绝对硬线 {hard_s:.2f}；走好冲+3.5%先卖半落袋，余半抬保本顺5日线一直拿（封涨停豁免）。"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": "HOLD_ACTIVE", "tone": tone,
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": headline, "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": action_line},
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 2) 非持仓第一关：黑天鹅硬预警 / 老王暗盘出逃 / 盘中大小段共振出逃 -> 一票否决！
    lw_red = bool(isinstance(lw_eval, dict) and lw_eval.get("tier") == "red")
    l2_killed = bool(l2_res and l2_res.get("action") == "KILL_TODAY")
    if bs_hit or (not hist_audit.get("pass_audit", True)) or lw_red or l2_killed:
        if bs_hit:
            why = bs_reason
            hl_rej = f"🦢 黑天鹅硬否决({black_swan_info.get('kw', '硬雷')}) · 严禁低吸"
        else:
            why = _sanitize_cn_reason(
                l2_res["reason"] if l2_killed
                else (hist_audit["reason"] if (not hist_audit.get("pass_audit", True)) else str((lw_eval or {}).get("veto_reason") or "主力暗盘大额出逃"))
            )
            hl_rej = "❌ 暗盘/盘口否决 · 本次直接放弃"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": min(float(best_h.get("final_score") or best_h.get("score") or 0.0), 35.0) if bs_hit else float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": "REJECT", "tone": "stop",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": hl_rej, "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": money_line,
                "action_line": f"直接放弃，绝不接飞刀！否决原因：{why}。",
            },
            "black_swan": black_swan_info if bs_hit else None,
            "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 3) 大盘/财报雷窗/买入日≠周五总闸
    if not bool(best_h.get("gate_ok", True)):
        gate_reasons = []
        if best_h.get("report_mine_blocked"):
            gate_reasons.append("处于1月下旬/4月下旬财报暴雷回避窗")
        if not sh_bull20:
            gate_reasons.append("上证跌破20日线")
        if (not is_f05) and (not sh_ma60_safe):
            gate_reasons.append("上证未站稳60日季线安全区")
        if not mkt_up_ok:
            gate_reasons.append("全主板未达暖盘或实际买入日为周五禁买")
        if not nuke_safe:
            gate_reasons.append("市场跌停过多情绪安全带关闭")
        gate_cn = " ＋ ".join(gate_reasons) if gate_reasons else "本系统大盘开关关闭"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": "MACRO_LOCK", "tone": "warn",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"🚫 形态合格 · 本系统开关暂锁（{gate_cn}）",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line, "money_line": money_line,
                "action_line": f"个股形态合格，但触发本系统大盘/风控总闸（{gate_cn}），今日管住手不开新仓。",
            },
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 4) 高换手分歧首板狙击枪执行卡
    if is_f05:
        dip_lo, dip_hi, brk_px = ruler["buy_lo"], ruler["buy_hi"], ruler["stop_line"]
        if not is_t1_watch:
            return {
                "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
                "matched": True, "cond_id": cond_id,
                "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
                "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
                "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
                "status": "T0_READY", "tone": "wait",
                "allow_buy": False, "show_position": True, "suggested_pos_pct": slot_pct,
                "headline": f"📋 今日狙击首板 · 明日微低开盯 {dip_lo:.2f}~{dip_hi:.2f}",
                "ruler": ruler, "exit_profile": exit_profile,
                "plain_diag": {
                    "status_line": status_line, "money_line": money_line,
                    "action_line": f"明日开盘落在 -1.5%~+0.5% 最优，全天回踩 {dip_lo:.2f}~{dip_hi:.2f}（-0.5%~-1.5%）企稳且老王大小段不翻绿时低吸 {slot_pct:g}% 仓；砸穿 {brk_px:.2f}(-3.5%) 作废。买后走好+3.5%卖半顺5日线一直拿，破-5.2%秒砍。",
                },
                "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
            }

        is_confirm = bool(l2_res and l2_res.get("action") == "BUY_CONFIRM")
        in_zone = (cur_px > 0 and dip_lo <= cur_px <= dip_hi * 1.003)
        if is_confirm or in_zone:
            st_c, tone = "BUY_TRIGGER", "buy"
            hl = f"🟢 已入狙击低吸带({dip_lo:.2f}~{dip_hi:.2f}) · {slot_pct:g}%仓"
            act_l = f"现价 {cur_px:.2f} 已落入分歧首板黄金低吸带（{dip_lo:.2f}~{dip_hi:.2f}），老王15分×3分波段差分健康即可低吸 {slot_pct:g}% 仓；买后死守-5.2%硬线，走好冲+3.5%先卖半余半顺5日线一直拿！"
        else:
            st_c, tone = "T1_WAIT_DIP", "wait"
            hl = f"🎯 今日可狙击 · 等回踩 {dip_lo:.2f}~{dip_hi:.2f}({slot_pct:g}%仓)"
            act_l = f"绝不追高！全天耐心等回踩 {dip_lo:.2f}~{dip_hi:.2f}（-0.5%~-1.5%）企稳并复验老王后低吸 {slot_pct:g}% 仓，砸穿 {brk_px:.2f} 作废。"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": st_c, "tone": tone,
            "allow_buy": True, "show_position": True, "suggested_pos_pct": slot_pct,
            "headline": hl, "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": act_l},
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 旧 F01 兼容兜底
    return {
        "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
        "matched": False, "cond_id": cond_id,
        "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
        "priority": 8, "priority_tier": 0, "score": 0.0,
        "status": "NO_MATCH", "tone": "wait",
        "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
        "headline": "⚪ 旧底部起爆已关闭新选", "ruler": ruler, "exit_profile": exit_profile,
        "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": "旧底部起爆已按6年实测关闭新选，仅守护已有持仓。"},
        "black_swan": None, "sys2_hits": [], "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
    }