"""
sys2_plugin_v193.py — 「🔷 首板与起爆」V19.3 自描述插件适配器
================================================================================
20人顶级实战投研委员会插件式零冲突架构：
1) 100% 原生调用 v19_3_core_strategy.py（一字不篡改原版核心参数、选股条件、3日暗盘前验与大小段波段差分状态机）；
   日后只需直接替换仓库里的 v19_3_core_strategy.py，本插件、手机网页与盘中闹钟全部自动同步生效！
2) 物理隔离输出本系统专属的：
   - 独立 5 图数据（顶部实时分时图 + K线警戒/止损/10日线图 + 60日获利盘vs套牢压顶图 + 10日吸筹量比图 + 成交量均量图）
   - 独立横向可视化价格标尺（纯中文，每个关键价位自带一键复制）
   - 独立四级串行一票否决大白话诊断（先查个股与暗盘出逃 -> 再查大盘/财报窗 -> 再出买点与风险平价仓位）
   - 独立持仓退出规则（首板: 25%仓 · 2天快周转+3%利润垫/-5.2%绝对硬红线；底部起爆: 12.5%轻仓 · 尾盘买/-6.5%绝对硬红线/破10日线走）
   - 全界面零英文缩写泄漏！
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
    "room_desc": "双条件独立封板 · 🐉锁筹真龙首板(主仓25%×2槽·2天快周转) ＋ 🌋底部蓄势起爆(轻仓12.5%×2槽·尾盘确认买)",
    "quick_guide": [
        "【优先级与仓位】🐉游龙·锁筹真龙首板为主战超短（2槽×25%仓，市值≥50亿优先于30~50亿，自动避开1月下旬/4月下旬财报雷窗）；🌋火山·底部蓄势起爆为风险平价轻仓波段（2槽×12.5%仓）。",
        "【独立大盘开关】🐉锁筹首板要求：上证站稳20日线 ＋ 全主板暖盘非周五 ＋ 跌停<25家情绪安全；🌋底部起爆额外要求：上证60日季线安全（不套用财报窗禁买）。",
        "【怎么买进】🐉锁筹首板在次日09:30~10:00开盘-3.5%~+1.5%内，回踩-1.5%~-3.2%水下企稳（3分钟不创新低+拐头回升≥0.6%）且老王大小段承接时低吸，砸穿-3.5%当日作废；🌋底部起爆在当日尾盘14:35~14:55稳于分时均价线且老王不派发时轻仓买。",
        "【怎么卖出与防卖飞】🐉锁筹首板硬止损-5.2%（软损-4.5%缩量可缓冲3分钟），涨超+4.5%立刻锁死+3.0%保底利润垫，最晚第2天尾盘清（浮盈≥2%且大小段全红可延1天格局）；🌋底部起爆硬止损-6.5%，盈超+5%后收盘跌破10日线离场（最长20天）。",
    ],
    "cond_cn": {
        "COND_F05_LOCK": {
            "priority": 1,
            "icon": "🐉",
            "cn_name": "游龙·锁筹真龙首板",
            "style_cn": "超短主仓(25%·2天快周转)",
            "buy_hint": "次日09:30~10:00水下-1.5%~-3.2%企稳低吸",
        },
        "COND_F01_VCP": {
            "priority": 2,
            "icon": "🌋",
            "cn_name": "火山·底部蓄势起爆",
            "style_cn": "轻仓波段(12.5%·破10日线走)",
            "buy_hint": "当日尾盘14:35~14:55站稳分时均价线轻仓买",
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
        cond_cn = "游龙·锁筹真龙首板"
    elif is_f01:
        buy_line = round(rc, 2)
        stop_line = round(rc * (1.0 + cfg1["hard_stop_pct"] / 100.0), 2)
        cond_cn = "火山·底部蓄势起爆"
    else:
        buy_line = round(rc, 2)
        stop_line = round(rc * 0.94, 2)
        cond_cn = "首板与起爆体检"

    marks = []
    if is_f05 or is_f01:
        marks.append([
            n - 1 - start,
            _clean_f(L[-1] * 0.985),
            "首板" if is_f05 else "起爆",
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
        "last_ma10": _clean_f(ma10[-1]),
        "last_win_chip": win_arr[-1] if win_arr else None,
        "last_ov_ratio": ov_arr[-1] if ov_arr else None,
        "last_udv10": udv_arr[-1] if udv_arr else None,
    }


def build_sys2_exit_profile(cond_id: str, f05_exit_mode: str = "T2_FAST") -> Dict[str, Any]:
    if cond_id == "COND_F05_LOCK":
        c5 = s2core.V19_3_CONFIG["COND_F05_LOCK"]
        is_t2 = (f05_exit_mode == "T2_FAST")
        max_d = c5["max_hold_days_t2"] if is_t2 else c5["max_hold_days_sell7"]
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "cond_id": "COND_F05_LOCK",
            "rule_id": "sys2_f05_t2fast" if is_t2 else "sys2_f05_sell7",
            "rule_cn": "锁筹首板·2天快周转(+4.5%锁+3%垫/硬损-5.2%)" if is_t2 else "锁筹首板·卖7稳健(5天/硬损-5.2%)",
            "soft_stop_pct": c5["soft_stop_pct"],
            "hard_stop_pct": c5["hard_stop_pct"],
            "profit_alert_pct": c5["profit_alert_pct"],
            "profit_target_pct": c5["profit_target_pct"],
            "profit_floor_lock_pct": c5["profit_floor_lock_pct"],
            "max_hold_days": max_d,
            "f05_exit_mode": f05_exit_mode,
        }
    c1 = s2core.V19_3_CONFIG["COND_F01_VCP"]
    return {
        "strategy_id": SYS2_UI_META["strategy_id"],
        "cond_id": "COND_F01_VCP",
        "rule_id": "sys2_f01_ma10_t20",
        "rule_cn": "底部起爆·轻仓波段(硬损-6.5%/盈超+5%破10日线走/20天)",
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
            lock3 = round(hc * (1.0 + c5["profit_floor_lock_pct"] / 100.0), 2)
            tp45 = round(hc * (1.0 + c5["profit_target_pct"] / 100.0), 2)
            stage = "🚨 破-5.2%绝对硬红线" if (px > 0 and px <= hard_s) else ("🔥 达+4.5%目标·锁+3%垫" if px >= tp45 else ("🎯 利润垫保护区" if px >= lock3 else "🔵 2天快周转守护中"))
            return {
                "mode": "holding_f05",
                "title": f"🐉 锁筹首板防守尺（成本 {hc:.2f} · 现价 {px:.2f}）",
                "stage": stage, "cur_px": px,
                "stop_line": hard_s, "buy_lo": soft_s, "buy_hi": lock3, "sell_lo": lock3, "sell_hi": tp45,
                "items": [
                    {"key": "hard_stop", "label": "🔴 绝对硬线(-5.2%)", "price": hard_s, "copy": f"{hard_s:.2f}", "tone": "bad"},
                    {"key": "soft_stop", "label": "🟠 软止损(-4.5%)", "price": soft_s, "copy": f"{soft_s:.2f}", "tone": "warn"},
                    {"key": "lock3", "label": "🛡️ 保底利润垫(+3%)", "price": lock3, "copy": f"{lock3:.2f}", "tone": "hi"},
                    {"key": "tp45", "label": "🎯 目标警戒(+4.5%)", "price": tp45, "copy": f"{tp45:.2f}", "tone": "good"},
                ],
            }
        hard_s = round(hc * (1.0 + c1["hard_stop_pct"] / 100.0), 2)
        soft_s = round(hc * (1.0 + c1["soft_stop_pct"] / 100.0), 2)
        arm5 = round(hc * (1.0 + c1["swing_profit_arm_pct"] / 100.0), 2)
        ma10_v = round(float(last_ma10 or hc), 2)
        stage = "🚨 破-6.5%绝对硬红线" if (px > 0 and px <= hard_s) else ("🔥 盈超+5%·收盘守10日线" if px >= arm5 else "🌋 轻仓波段持有中")
        return {
            "mode": "holding_f01",
            "title": f"🌋 底部起爆波段尺（成本 {hc:.2f} · 现价 {px:.2f}）",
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
        tp45 = round(dip_hi * (1.0 + c5["profit_target_pct"] / 100.0), 2)
        stage = (
            "📅 今日首板·明早09:30~10:00盯绿吸" if not is_t1_watch
            else ("🚨 砸穿-3.5%硬破位作废" if (px > 0 and px < brk)
                  else ("🟢 处于-1.5%~-3.2%水下复检带" if (px > 0 and dip_lo <= px <= dip_hi)
                        else "🎯 等待探入-1.5%水下警戒带"))
        )
        return {
            "mode": "f05_t1" if is_t1_watch else "f05_t0",
            "title": f"🐉 锁筹首板水下低吸尺（首板收 {rc:.2f} · 现价 {px:.2f}）",
            "stage": stage, "cur_px": px,
            "stop_line": brk, "buy_lo": dip_lo, "buy_hi": dip_hi, "sell_lo": tp45, "sell_hi": round(dip_hi * 1.07, 2),
            "items": [
                {"key": "brk", "label": "🔴 破位作废(-3.5%)", "price": brk, "copy": f"{brk:.2f}", "tone": "bad"},
                {"key": "dip_lo", "label": "🟢 深吸下沿(-3.2%)", "price": dip_lo, "copy": f"{dip_lo:.2f}", "tone": "good"},
                {"key": "dip_hi", "label": "🟢 警戒上沿(-1.5%)", "price": dip_hi, "copy": f"{dip_hi:.2f}", "tone": "good"},
                {"key": "tp45", "label": "🎯 次日目标(+4.5%)", "price": tp45, "copy": f"{tp45:.2f}", "tone": "hi"},
            ],
        }

    hard_s = round(rc * (1.0 + c1["hard_stop_pct"] / 100.0), 2)
    soft_s = round(rc * (1.0 + c1["soft_stop_pct"] / 100.0), 2)
    arm5 = round(rc * (1.0 + c1["swing_profit_arm_pct"] / 100.0), 2)
    ma10_v = round(float(last_ma10 or rc), 2)
    return {
        "mode": "f01_tail",
        "title": f"🌋 底部起爆尾盘确认尺（现价 {px:.2f} · 14:35~14:55买）",
        "stage": "🎯 尾盘14:35~14:55稳于均价线轻仓买",
        "cur_px": px,
        "stop_line": hard_s, "buy_lo": round(rc * 0.995, 2), "buy_hi": round(rc * 1.005, 2), "sell_lo": arm5, "sell_hi": round(rc * 1.15, 2),
        "items": [
            {"key": "hard_stop", "label": "🔴 绝对硬线(-6.5%)", "price": hard_s, "copy": f"{hard_s:.2f}", "tone": "bad"},
            {"key": "soft_stop", "label": "🟠 软止损(-6.0%)", "price": soft_s, "copy": f"{soft_s:.2f}", "tone": "warn"},
            {"key": "ma10", "label": "📐 当前10日线", "price": ma10_v, "copy": f"{ma10_v:.2f}", "tone": "hi"},
            {"key": "arm5", "label": "🎯 盈利+5%守10日线", "price": arm5, "copy": f"{arm5:.2f}", "tone": "good"},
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
    f05_exit_mode: str = "T2_FAST",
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
        ("F05", "锁筹首板"),
        ("F01", "底部起爆"),
        ("MA10", "10日均线"),
        ("L2", "老王实时资金"),
        ("T0", "当日"),
    ]
    for k, v in repl:
        s = s.replace(k, v)
    return s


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
    f05_exit_mode: str = "T2_FAST",
    force_chart: bool = False,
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

    if not best_h:
        win_c = (s2_chart or {}).get("last_win_chip")
        ov_r = (s2_chart or {}).get("last_ov_ratio")
        udv_v = (s2_chart or {}).get("last_udv10")
        ruler = build_sys2_price_ruler(cur_px, ref_c, "COND_F01_VCP", last_ma10=last_ma10, is_holding=is_holding, hold_cost=float((hold_info or {}).get("hold_cost") or 0.0))
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "room_name": SYS2_UI_META["room_name"],
            "matched": False, "cond_id": "",
            "tier_icon": "🩺", "tier_cn": "未命中首板或底部起爆",
            "priority": 9, "priority_tier": 0, "score": 0.0,
            "status": "NO_MATCH", "tone": "wait",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": "⚪ 当前未命中「锁筹真龙首板」或「底部蓄势起爆」",
            "ruler": ruler,
            "exit_profile": build_sys2_exit_profile("COND_F01_VCP", f05_exit_mode=f05_exit_mode),
            "plain_diag": {
                "status_line": f"现价 {cur_px:.2f}，近60日获利盘 {win_c if win_c is not None else '-'}%、上方2~12%套牢压顶 {ov_r if ov_r is not None else '-'}%、近10日吸筹量比 {udv_v if udv_v is not None else '-'}倍。",
                "money_line": str((lw_eval or {}).get("summary") or "未查今日老王明暗盘。"),
                "action_line": "当前不满足本系统的锁筹首板（需≥30亿、获利75~96.5%、压顶<15%、非一字首板）或底部极窄缩量起爆门槛，继续观察或切回四核波段查看。",
            },
            "sys2_hits": [], "sys2_chart": s2_chart, "l2_wave": None,
        }

    is_f05 = (cond_id == "COND_F05_LOCK")
    cmeta = SYS2_UI_META["cond_cn"][cond_id]
    hist_audit = best_h.get("hist_dark_audit") or {"zone": "NA", "pass_audit": True, "score_bonus": 0.0, "reason": "待验老王暗盘"}
    slot_pct = round(float(best_h.get("slot_weight") or (0.25 if is_f05 else 0.125)) * 100.0, 1)
    ruler = build_sys2_price_ruler(
        cur_px=cur_px, ref_close=ref_c, cond_id=cond_id, last_ma10=last_ma10,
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

    mv_cn = best_h.get("mv_tier") or f"流通{float_mv:.0f}亿"
    status_line = (
        f"命中「{cmeta['icon']} {cmeta['cn_name']}」（{cmeta['style_cn']} · {mv_cn}），现价 {cur_px:.2f}。"
        f"近60日获利盘 {best_h['win_chip']:.1f}%、上方套牢压顶 {best_h['ov_ratio']:.1f}%、近10日吸筹量比 {best_h['udv10']:.2f}倍。"
    )

    money_parts = []
    if hist_audit.get("zone") != "NA":
        z_ic = {"GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴"}.get(hist_audit["zone"], "⚪")
        money_parts.append(f"{z_ic} 近3日暗盘前验：{_sanitize_cn_reason(hist_audit['reason'])}（当日占比{hist_audit.get('dr_t0', 0):+.1f}% / 3日加权{hist_audit.get('dr_3d_w', 0):+.1f}%）")
    elif isinstance(lw_eval, dict) and lw_eval.get("has_lw"):
        money_parts.append(str(lw_eval.get("day_text") or lw_eval.get("summary") or ""))
    else:
        money_parts.append("尚未查老王明暗盘（建议在动手前点「验老王」，自动完成近3日暗盘排雷与盘中承接复核）")

    if l2_res and isinstance(l2_res.get("l2"), dict):
        money_parts.append(f"盘中大小段差分：{_quadrant_cn(l2_res['l2'].get('quadrant', ''))}")
    money_line = "；".join(p for p in money_parts if p)

    if is_holding and float((hold_info or {}).get("hold_cost") or 0.0) > 0:
        hc = float(hold_info["hold_cost"])
        pnl = (cur_px - hc) / hc * 100.0 if (hc > 0 and cur_px > 0) else 0.0
        hd = int(hold_info.get("hold_trade_days") or 0)
        if l2_res:
            act = l2_res["action"]
            is_sell = act.startswith(("FORCE_SELL", "SELL_"))
            tone = "stop" if "STOP" in act else ("warn" if is_sell else "hold")
            headline = f"{'🔴 触发卖出信号' if is_sell else '💼 持仓动态守护'}（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"{_sanitize_cn_reason(l2_res['reason'])}。当前执行规则：{exit_profile['rule_cn']}。"
        else:
            hard_s = ruler["stop_line"]
            is_hard = (cur_px > 0 and cur_px <= hard_s)
            tone = "stop" if is_hard else "hold"
            headline = f"🔴 触及绝对硬红线({pnl:+.1f}%) · 立刻清仓" if is_hard else f"💼 持仓守护中（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"严格执行「{exit_profile['rule_cn']}」，绝对硬止损线 {hard_s:.2f}（砸穿无视一切资金数据强制砍仓）。"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": "HOLD_ACTIVE", "tone": tone,
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": headline, "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": action_line},
            "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res,
        }

    lw_red = bool(isinstance(lw_eval, dict) and lw_eval.get("tier") == "red")
    l2_killed = bool(l2_res and l2_res.get("action") == "KILL_TODAY")
    if (not hist_audit.get("pass_audit", True)) or lw_red or l2_killed:
        why = _sanitize_cn_reason(
            l2_res["reason"] if l2_killed
            else (hist_audit["reason"] if (not hist_audit.get("pass_audit", True)) else str((lw_eval or {}).get("veto_reason") or "主力暗盘大额出逃"))
        )
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": "REJECT", "tone": "stop",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": "❌ 暗盘/盘口否决 · 本次直接放弃",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": money_line,
                "action_line": f"直接放弃，绝不接飞刀！否决原因：{why}。",
            },
            "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res,
        }

    if not bool(best_h.get("gate_ok", True)):
        gate_reasons = []
        if best_h.get("report_mine_blocked"):
            gate_reasons.append("处于1月下旬/4月下旬财报暴雷回避窗")
        if not sh_bull20:
            gate_reasons.append("上证跌破20日线")
        if (not is_f05) and (not sh_ma60_safe):
            gate_reasons.append("上证未站稳60日季线安全区")
        if not mkt_up_ok:
            gate_reasons.append("全主板未达暖盘或今日周五禁买")
        if not nuke_safe:
            gate_reasons.append("市场跌停过多情绪安全带关闭")
        gate_cn = " ＋ ".join(gate_reasons) if gate_reasons else "本系统大盘开关关闭"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": "MACRO_LOCK", "tone": "warn",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"🚫 形态合格 · 本系统开关暂锁（{gate_cn}）",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": money_line,
                "action_line": f"个股形态合格，但触发本系统大盘/风控总闸（{gate_cn}），今日管住手不开新仓。",
            },
            "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res,
        }

    if is_f05:
        dip_lo, dip_hi, brk_px = ruler["buy_lo"], ruler["buy_hi"], ruler["stop_line"]
        if not is_t1_watch:
            return {
                "strategy_id": SYS2_UI_META["strategy_id"],
                "room_name": SYS2_UI_META["room_name"],
                "matched": True, "cond_id": cond_id,
                "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
                "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
                "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
                "status": "T0_READY", "tone": "wait",
                "allow_buy": False, "show_position": True, "suggested_pos_pct": slot_pct,
                "headline": f"📋 今日锁筹首板 · 明早09:30~10:00盯水下 {dip_lo:.2f}~{dip_hi:.2f}",
                "ruler": ruler, "exit_profile": exit_profile,
                "plain_diag": {
                    "status_line": status_line,
                    "money_line": money_line,
                    "action_line": f"明早开盘在 -3.5%~+1.5% 内，回踩 {dip_lo:.2f}~{dip_hi:.2f}（-1.5%~-3.2%）且3分钟不创新低+拐头回升≥0.6%、老王大小段承接时低吸 {slot_pct:g}% 仓；砸穿 {brk_px:.2f}(-3.5%) 当日永久作废。",
                },
                "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res,
            }

        is_confirm = bool(l2_res and l2_res.get("action") == "BUY_CONFIRM")
        in_zone = (cur_px > 0 and dip_lo <= cur_px <= dip_hi)
        if is_confirm:
            st_c, tone, hl = "BUY_TRIGGER", "buy", f"🟢 水下企稳+主力承接确认 · 可低吸 {slot_pct:g}% 仓"
            act_l = f"{_sanitize_cn_reason(l2_res['reason'])}！按主仓 {slot_pct:g}% 执行低吸，买后死守-5.2%绝对硬红线，涨超+4.5%锁死+3.0%保底利润垫，最晚2天闭环。"
        elif in_zone:
            st_c, tone, hl = "T1_WAIT_DIP", "wait", f"🎯 已入水下复检带({dip_lo:.2f}~{dip_hi:.2f}) · 等3分钟企稳拐头"
            act_l = f"现价 {cur_px:.2f} 已探入警戒带，等3分钟不创新低、自低点拐头回升≥0.6%并复验老王确认承接后低吸 {slot_pct:g}% 仓；若砸穿 {brk_px:.2f} 立刻放弃。"
        else:
            st_c, tone, hl = "T1_WAIT_DIP", "wait", f"🎯 今日可买 · 09:30~10:00等回踩 {dip_lo:.2f}~{dip_hi:.2f}({slot_pct:g}%仓)"
            act_l = f"严禁红盘追高！仅在10:00前等回踩 {dip_lo:.2f}~{dip_hi:.2f} 水下企稳低吸 {slot_pct:g}% 仓，过10:00未踩直接作废。"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"],
            "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": cond_id,
            "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
            "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
            "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
            "status": st_c, "tone": tone,
            "allow_buy": True, "show_position": True, "suggested_pos_pct": slot_pct,
            "headline": hl, "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": act_l},
            "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res,
        }

    is_f01_confirm = bool(l2_res and l2_res.get("action") in ("BUY_CONFIRM", "BUY_DEGRADED_KLINE"))
    hard_s = ruler["stop_line"]
    ma10_v = last_ma10 or ref_c
    return {
        "strategy_id": SYS2_UI_META["strategy_id"],
        "room_name": SYS2_UI_META["room_name"],
        "matched": True, "cond_id": cond_id,
        "tier_icon": cmeta["icon"], "tier_cn": cmeta["cn_name"], "style_cn": cmeta["style_cn"],
        "priority": cmeta["priority"], "priority_tier": int(best_h.get("priority_tier") or 0),
        "score": float(best_h.get("final_score") or best_h.get("score") or 0.0),
        "status": "BUY_TRIGGER" if is_f01_confirm else "T0_TAIL_WATCH",
        "tone": "buy" if is_f01_confirm else "wait",
        "allow_buy": True, "show_position": True, "suggested_pos_pct": slot_pct,
        "headline": f"🟢 尾盘稳于均价+主力健康 · 轻仓买 {slot_pct:g}%" if is_f01_confirm else f"🎯 底部蓄势起爆 · 尾盘14:35~14:55稳于均价买 {slot_pct:g}%",
        "ruler": ruler, "exit_profile": exit_profile,
        "plain_diag": {
            "status_line": status_line,
            "money_line": money_line,
            "action_line": f"风险平价轻仓 {slot_pct:g}%（最多2槽），严禁盘中追高！仅在今日尾盘 14:35~14:55 站稳分时均价线且老王不派发时买入；设 {hard_s:.2f}(-6.5%) 绝对硬止损，盈利超+5%后收盘跌破10日线({ma10_v:.2f})离场，最长拿20天。",
        },
        "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res,
    }