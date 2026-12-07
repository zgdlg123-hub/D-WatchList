"""
sys2_plugin.py — 「🔷 首板纯锁」V26.2 独立裁决与图表插件
================================================================================
100% 对接 sys2_core.py (V26.2-PURE-LOCK)，已彻底删除 F01 底部起爆与纯低位真空板废弃逻辑：
1) 首板纯锁 1~3 级直白优先级（轻仓 20% 增强 · 6/6 年全正）：
   - 🥇 首板1级·最强：85 ≤ score < 93 且 换手 3%~6%（胜48.1~51.8% · 回撤-4.2~-7.2% · 深亏4.1%）
   - 🥈 首板2级·次强：85 ≤ score < 93 且 换手 > 6%（胜45.7~46.5% · 回撤-8.9%）
   - ⚠️ 首板3级·避坑慎碰：score ≥ 93（过热）或 换手 < 3%（缩量板）
2) 最优买卖纪律：
   - 买点：次日 09:25 挂 -2.0% 低吸（高开 > +1.0% 或低开 < -3.5% 直接弃），严避周一买；
   - 卖点：4~5 日撑压闭环（硬止损收紧至 -3.5%，冲 +3.5% 抬保本 +0.3%，触压高抛，满 5 日清仓）。
3) 焊死两大实盘铁律：未刷明暗盘绝不定好坏（WAIT_LW） + 策略备选池保活（LW_STANDBY）。
4) 图表标注 100% 纯汉字（首），零英文缩写，全界面统一为明暗盘术语。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

try:
    import sys2_core as s2core
except ImportError:
    import v19_3_core_strategy as s2core


SYS2_UI_META: Dict[str, Any] = {
    "strategy_id": "sys2_v193",
    "room_name": "🔷 首板纯锁",
    "room_short": "首板纯锁",
    "room_desc": "V26.2 首板纯锁1~3级 · 轻仓20% · 挂-2.0%(禁>+1%) · 4~5日撑压闭环(硬损-3.5%) · 避周一",
    "quick_guide": [
        "【首板1~3级优先级】🥇1级(85~93分·换3~6%·胜48.1~51.8%·回撤-4.2~-7.2%) > 🥈2级(换>6%·胜45.7~46.5%)；⚠️3级(≥93分过热或<3%缩量)慎碰。",
        "【独立大盘与星期闸】上证站稳20日线与60日线 ＋ 全主板暖盘(涨超45%且3日均超45%) ＋ 严避周一买 ＋ 避1月下旬/4月下旬财报雷窗。",
        "【V26.2 最优低吸】次日 09:25 挂 -2.0% 低吸（轻仓 20%）；高开超 +1.0% 或低开破 -3.5% 一票作废严禁追高。",
        "【V26.2 4~5日撑压闭环】硬止损统一收紧至 -3.5%（深亏压至 4.1%）；冲 +3.5% 立即抬保本 +0.3%，触压高抛，满 5 日清仓（封涨停豁免）。",
    ],
}


def get_sys2_plugin_manifest() -> Dict[str, Any]:
    cfg5 = s2core.SYS2_CONFIG["COND_F05_LOCK"]
    return {
        "strategy_id": SYS2_UI_META["strategy_id"],
        "version": s2core.SYS2_CONFIG["version"],
        "room_name": SYS2_UI_META["room_name"],
        "room_short": SYS2_UI_META["room_short"],
        "room_desc": SYS2_UI_META["room_desc"],
        "quick_guide": list(SYS2_UI_META["quick_guide"]),
        "chart_kind": "sys2_5charts",
        "slots": {
            "COND_F05_LOCK": {"max_slots": cfg5["max_slots"], "slot_pct": int(round(cfg5["slot_weight"] * 100))},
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

        sub_c, sub_pc, sub_v = C[idx - 9:idx + 1], prev_C[idx - 9:idx + 1], V[idx - 9:idx + 1]
        up_m, dn_m = sub_c >= sub_pc, sub_c < sub_pc
        up_av = float(np.sum(sub_v[up_m])) / max(int(np.sum(up_m)), 1)
        dn_av = float(np.sum(sub_v[dn_m])) / max(int(np.sum(dn_m)), 1)
        udv_arr.append(round(min(up_av / max(dn_av, 1e-6), 5.0), 2))
        vol_bars.append({
            "value": round(float(V[idx]) / 10000.0, 2),
            "itemStyle": {"color": "#ef4444" if float(C[idx]) >= float(O[idx]) else "#22c55e"},
        })

    cfg5 = s2core.SYS2_CONFIG["COND_F05_LOCK"]
    rc = float(sig_close) if float(sig_close or 0.0) > 0 else float(C[-1])
    is_f05 = (cond_id == "COND_F05_LOCK")
    buy_line = round(rc * (1.0 + cfg5["dip_limit_pct"] / 100.0), 2)
    stop_line = round(buy_line * (1.0 + cfg5["hard_stop_pct"] / 100.0), 2)

    marks = []
    if is_f05:
        marks.append([n - 1 - start, _clean_f(L[-1] * 0.985), "首", "#facc15", "low"])

    return {
        "chart_kind": "sys2_5charts",
        "cond_id": cond_id or "DIAG",
        "cond_cn": "首板纯锁真龙" if is_f05 else "首板纯锁体检",
        "is_f05": is_f05,
        "is_f01": False,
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


def build_sys2_exit_profile(cond_id: str = "COND_F05_LOCK", f05_exit_mode: str = "S4_SUPRES") -> Dict[str, Any]:
    c5 = s2core.SYS2_CONFIG["COND_F05_LOCK"]
    return {
        "strategy_id": SYS2_UI_META["strategy_id"],
        "cond_id": "COND_F05_LOCK",
        "rule_id": "sys2_f05_s4_supres",
        "rule_cn": "首板纯锁·4~5日撑压闭环(硬损-3.5%/+3.5%抬保本/触压高抛/满5日清)",
        "soft_stop_pct": c5["soft_stop_pct"],
        "hard_stop_pct": c5["hard_stop_pct"],
        "be_arm_pct": c5["be_arm_pct"],
        "be_lock_pct": c5["be_lock_pct"],
        "trend_ma": 5,
        "max_hold_days": c5["max_hold_days"],
        "f05_exit_mode": "S4_SUPRES",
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
    c5 = s2core.SYS2_CONFIG["COND_F05_LOCK"]
    is_f05 = (cond_id == "COND_F05_LOCK")

    if is_holding and hold_cost > 0:
        hc = round(float(hold_cost), 3)
        hard_s = round(hc * (1.0 + c5["hard_stop_pct"] / 100.0), 2)
        be_lock = round(hc * (1.0 + c5["be_lock_pct"] / 100.0), 2)
        arm35 = round(hc * (1.0 + c5["be_arm_pct"] / 100.0), 2)
        ma5_v = round(float(last_ma5 or hc), 2)
        stage = (
            "🚨 破-3.5%硬止损·立刻清仓" if (px > 0 and px <= hard_s)
            else ("🔥 已冲+3.5%抬保本+0.3% · 触压高抛" if px >= arm35 else "🔷 首板4~5日撑压守护中（硬损-3.5%）")
        )
        return {
            "mode": "holding_f05",
            "title": f"🔷 首板纯锁防守尺（成本 {hc:.2f} · 现价 {px:.2f}）",
            "stage": stage, "cur_px": px,
            "stop_line": hard_s, "buy_lo": be_lock, "buy_hi": ma5_v, "sell_lo": arm35, "sell_hi": round(hc * 1.08, 2),
            "items": [
                {"key": "hard_stop", "label": "🔴 硬止损(-3.5%)", "price": hard_s, "copy": f"{hard_s:.2f}", "tone": "bad"},
                {"key": "be_lock", "label": "🛡️ 保本垫(+0.3%)", "price": be_lock, "copy": f"{be_lock:.2f}", "tone": "warn"},
                {"key": "ma5", "label": "📐 5日顺势线", "price": ma5_v, "copy": f"{ma5_v:.2f}", "tone": "hi"},
                {"key": "arm35", "label": "🎯 保本/高抛(+3.5%)", "price": arm35, "copy": f"{arm35:.2f}", "tone": "good"},
            ],
        }

    if is_f05:
        brk = round(rc * (1.0 + c5["hard_break_pct"] / 100.0), 2)
        dip_lim = round(rc * (1.0 + c5["dip_limit_pct"] / 100.0), 2)
        chase_ban = round(rc * (1.0 + c5["chase_ban_pct"] / 100.0), 2)
        hard_stop = round(dip_lim * (1.0 + c5["hard_stop_pct"] / 100.0), 2)
        tp35 = round(dip_lim * (1.0 + c5["be_arm_pct"] / 100.0), 2)
        stage = (
            "📅 今日首板纯锁·明早09:25挂-2.0%低吸(禁>+1%或<-3.5%)" if not is_t1_watch
            else ("🚨 砸穿-3.5%硬破位作废" if (px > 0 and px < brk)
                  else ("⛔ 高开超+1.0%禁追作废" if (px > 0 and px > chase_ban)
                        else ("🟢 已触及-2.0%挂单低吸位" if (px > 0 and brk <= px <= dip_lim * 1.003)
                              else "🎯 耐心等回踩-2.0%低吸位")))
        )
        return {
            "mode": "f05_t1" if is_t1_watch else "f05_t0",
            "title": f"🔷 首板纯锁低吸标尺（首板收 {rc:.2f} · 现价 {px:.2f}）",
            "stage": stage, "cur_px": px,
            "stop_line": hard_stop, "buy_lo": dip_lim, "buy_hi": chase_ban, "sell_lo": tp35, "sell_hi": round(dip_lim * 1.06, 2),
            "items": [
                {"key": "stop", "label": "🔴 硬止损(-3.5%)", "price": hard_stop, "copy": f"{hard_stop:.2f}", "tone": "bad"},
                {"key": "dip_lo", "label": "🟢 挂单低吸(-2.0%)", "price": dip_lim, "copy": f"{dip_lim:.2f}", "tone": "good"},
                {"key": "dip_hi", "label": "🚫 高开弃买(+1.0%)", "price": chase_ban, "copy": f"{chase_ban:.2f}", "tone": "warn"},
                {"key": "tp", "label": "🎯 保本/高抛(+3.5%)", "price": tp35, "copy": f"{tp35:.2f}", "tone": "hi"},
            ],
        }

    hard_s = round(rc * 0.965, 2)
    dip_ref = round(rc * 0.980, 2)
    tp_ref = round(rc * 1.035, 2)
    ma10_v = round(float(last_ma10 or rc), 2)
    return {
        "mode": "f05_diag",
        "title": f"🩺 首板纯锁参考尺（现价 {px:.2f}）",
        "stage": "⚪ 当前未命中首板纯锁(F05)选股条件",
        "cur_px": px,
        "stop_line": hard_s, "buy_lo": dip_ref, "buy_hi": round(rc * 1.01, 2), "sell_lo": tp_ref, "sell_hi": round(rc * 1.06, 2),
        "items": [
            {"key": "hard_stop", "label": "🔴 参考硬损(-3.5%)", "price": hard_s, "copy": f"{hard_s:.2f}", "tone": "bad"},
            {"key": "dip_lo", "label": "🟢 参考低吸(-2.0%)", "price": dip_ref, "copy": f"{dip_ref:.2f}", "tone": "good"},
            {"key": "ma10", "label": "📐 当前10日线", "price": ma10_v, "copy": f"{ma10_v:.2f}", "tone": "hi"},
            {"key": "tp", "label": "🎯 参考高抛(+3.5%)", "price": tp_ref, "copy": f"{tp_ref:.2f}", "tone": "good"},
        ],
    }


def _run_l2_wave_decision(
    cond_id: str, code: str, prev_close: float, open_px: float,
    intraday_pts: List[Dict[str, Any]], is_t1_watch: bool,
    is_holding: bool, hold_info: Optional[Dict[str, Any]],
    last_ma5: Optional[float], last_ma10: Optional[float],
    f05_exit_mode: str = "S4_SUPRES",
) -> Optional[Dict[str, Any]]:
    if not intraday_pts:
        return None
    dec = s2core.Sys2DecisionEngine()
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
                code=code, cond_id=cond_id or "COND_F05_LOCK",
                entry_px=float(hinfo["hold_cost"]),
                hold_days=int(hinfo.get("hold_trade_days") or 0),
                peak_px_since_entry=float(hinfo.get("hold_peak") or hinfo["hold_cost"]),
                snap=snap, ma5=last_ma5, ma10=last_ma10, f05_exit_mode=f05_exit_mode,
            )
        elif cond_id == "COND_F05_LOCK" and is_t1_watch and prev_close > 0 and open_px > 0:
            last_res = dec.evaluate_f05_dip_buy(code=code, prev_close=prev_close, open_px=open_px, snap=snap)
    return last_res


def _quadrant_cn(q_code: str) -> str:
    return {
        "BIG_RED_SMALL_RED": "🟢 15分大段与3分小段双红共振(主力持续强承接)",
        "BIG_RED_SMALL_GREEN": "🟡 大段偏红、近3分回吐(收紧防守防回撤)",
        "BIG_WEAK_SMALL_RED": "🟢 大段平稳、近3分转强吸筹",
        "BIG_GREEN_SMALL_GREEN": "🔴 15分大段与3分小段共振出逃",
        "BIG_GREEN_CAUTION": "🟠 大段偏绿流出(警惕承接不足)",
        "NEUTRAL_WAIT": "⚪ 大小段多空均衡(继续观察)",
        "OFFLINE": "⚪ 明暗盘实时资金暂未连续刷新(按纯价格纪律守护)",
    }.get(str(q_code or ""), "⚪ 待盘中连续快照刷新")


def _sanitize_cn_reason(raw_reason: str) -> str:
    s = str(raw_reason or "")
    for k, v in [
        ("BIG_RED_SMALL_RED", "大小段双红共振"),
        ("BIG_RED_SMALL_GREEN", "大红小绿回吐"),
        ("BIG_WEAK_SMALL_RED", "大稳小红转强"),
        ("BIG_GREEN_SMALL_GREEN", "大小段共振出逃"),
        ("BIG_GREEN_CAUTION", "大段偏绿流出"),
        ("NEUTRAL_WAIT", "多空均衡"),
        ("OFFLINE", "暂未连续刷新"),
        ("F05", "首板纯锁"),
        ("MA10", "10日均线"),
        ("MA5", "5日均线"),
        ("L2", "明暗盘实时资金"),
        ("老王", "明暗盘"),
    ]:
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
                "ready": True, "quadrant": q, "quadrant_cn": _quadrant_cn(q),
                "dr_big": l2.get("dr_big"), "dr_small": l2.get("dr_small"),
                "br_small": l2.get("br_small"), "div_small": l2.get("div_small"),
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
    f05_exit_mode: str = "S4_SUPRES",
    force_chart: bool = False,
    black_swan_info: Optional[Dict[str, Any]] = None,
    sys2_gate: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    q = q or {}
    code = str(q.get("code") or "").strip()
    name = str(q.get("name") or code).strip()
    float_mv = float(q.get("float_mv") or 0.0)
    capital = float(q.get("capital") or 0.0)
    free_turn = q.get("turnover") if (q.get("turnover") and float(q.get("turnover")) > 0) else None
    cur_px = float(q.get("close") or (float(df_ohlcv["close"].iloc[-1]) if (df_ohlcv is not None and len(df_ohlcv) > 0) else 0.0))
    open_px = float(q.get("open") or cur_px)

    live_hits = s2core.eval_sys2_pure_lock(
        df_ohlcv=df_ohlcv, code=code, name=name, float_mv=float_mv, capital=capital,
        free_turnover_pct=free_turn, sh_bull20=bool(sh_bull20), sh_ma60_safe=bool(sh_ma60_safe),
        mkt_up_ok=bool(mkt_up_ok), nuke_safe=bool(nuke_safe), f05_exit_mode=f05_exit_mode,
    )
    active_hits = live_hits if live_hits else (list(saved_hits) if (is_t1_watch and isinstance(saved_hits, list) and saved_hits) else [])
    if not is_holding:
        active_hits = [h for h in active_hits if isinstance(h, dict) and h.get("cond_id") == "COND_F05_LOCK"]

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
            cur_px, ref_c, "DIAG", last_ma10=last_ma10, last_ma5=last_ma5,
            is_holding=is_holding, hold_cost=float((hold_info or {}).get("hold_cost") or 0.0),
        )
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": False, "cond_id": "",
            "tier_icon": "🩺", "tier_cn": "未命中首板纯锁",
            "priority": 9, "priority_tier": 0, "score": 0.0,
            "status": "REJECT" if bs_hit else "NO_MATCH",
            "tone": "stop" if bs_hit else "wait",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"🦢 黑天鹅警报 · {black_swan_info.get('kw', '硬雷')}严禁介入" if bs_hit else "⚪ 当前未命中「🔷 首板纯锁」",
            "ruler": ruler,
            "exit_profile": build_sys2_exit_profile("COND_F05_LOCK", f05_exit_mode=f05_exit_mode),
            "plain_diag": {
                "status_line": f"现价 {cur_px:.2f}，近60日获利盘 {win_c if win_c is not None else '-'}%、上方2~12%套牢压顶 {ov_r if ov_r is not None else '-'}%、近10日吸筹量比 {udv_v if udv_v is not None else '-'}倍。",
                "money_line": _sanitize_cn_reason(str((lw_eval or {}).get("summary") or "尚未刷新明暗盘资金。")),
                "action_line": (f"🦢 {bs_reason}，严禁低吸或抄底！" if bs_hit else "当前不满足V26.2首板纯锁门槛（需≥30亿非一字自然首板、高获利锁筹、压顶<15%、换手健康），可切回四核波段或超短圣杯查看。"),
            },
            "black_swan": black_swan_info if bs_hit else None,
            "sys2_hits": [], "sys2_chart": s2_chart, "l2_wave": None,
            "l2_wave_ui": _extract_wave_ui(lw_eval, None),
        }

    score_val = float(best_h.get("final_score") or best_h.get("score") or 0.0)
    turn_val = float(best_h.get("turnover_pct") or 5.0)
    prio = s2core.classify_sys2_priority(score_val, turn_val)
    t_icon = "🥇" if prio["rank"] == 1 else ("🥈" if prio["rank"] == 2 else "⚠️")
    t_cn = prio["badge"].lstrip("🥇🥈⚠️")
    style_cn = f"轻仓20% · 胜{prio['win']} · {prio['dd']}"

    hist_audit = best_h.get("hist_dark_audit") or {"zone": "NA", "pass_audit": True, "score_bonus": 0.0, "reason": "待刷明暗盘"}
    slot_pct = round(float(best_h.get("slot_weight") or 0.20) * 100.0, 1)
    ruler = build_sys2_price_ruler(
        cur_px=cur_px, ref_close=ref_c, cond_id="COND_F05_LOCK", last_ma10=last_ma10, last_ma5=last_ma5,
        is_t1_watch=is_t1_watch, is_holding=is_holding,
        hold_cost=float((hold_info or {}).get("hold_cost") or 0.0),
    )
    chase_ban_px = float(best_h.get("chase_ban_px") or ruler.get("buy_hi") or round(ref_c * 1.01, 2))
    exit_profile = build_sys2_exit_profile("COND_F05_LOCK", f05_exit_mode=f05_exit_mode)
    l2_res = _run_l2_wave_decision(
        cond_id="COND_F05_LOCK", code=code, prev_close=ref_c, open_px=open_px,
        intraday_pts=intraday_pts or [], is_t1_watch=is_t1_watch,
        is_holding=is_holding, hold_info=hold_info, last_ma5=last_ma5, last_ma10=last_ma10,
        f05_exit_mode=f05_exit_mode,
    )
    wave_ui = _extract_wave_ui(lw_eval, l2_res)

    mv_cn = best_h.get("mv_tier") or f"流通{float_mv:.0f}亿"
    status_line = (
        f"命中「{prio['badge']}」（{style_cn} · {mv_cn}），现价 {cur_px:.2f}。"
        f"换手 {turn_val:.1f}%、近60日获利盘 {best_h['win_chip']:.1f}%、上方套牢压顶 {best_h['ov_ratio']:.1f}%、近10日吸筹量比 {best_h['udv10']:.2f}倍。"
    )

    has_lw = bool(isinstance(lw_eval, dict) and lw_eval.get("has_lw"))
    money_parts = []
    if hist_audit.get("zone") != "NA":
        z_ic = {"GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴"}.get(hist_audit["zone"], "⚪")
        money_parts.append(f"{z_ic} 近3日暗盘前验：{_sanitize_cn_reason(hist_audit['reason'])}（当日占比{hist_audit.get('dr_t0', 0):+.1f}% / 3日加权{hist_audit.get('dr_3d_w', 0):+.1f}%）")
    elif has_lw:
        money_parts.append(_sanitize_cn_reason(str(lw_eval.get("day_text") or lw_eval.get("summary") or "")))
    else:
        money_parts.append("尚未刷新明暗盘资金（未刷明暗盘绝不定好坏，请先点⚡一键刷新暗盘）")
    if wave_ui and wave_ui.get("badge"):
        money_parts.append(f"盘中15分×3分差分：{_sanitize_cn_reason(wave_ui['badge'])}")
    money_line = "；".join(p for p in money_parts if p)

    # 1) 持仓守护（黑天鹅 > -3.5%硬止损 > +3.5%抬保本+0.3% > 满5日清仓）
    if is_holding and float((hold_info or {}).get("hold_cost") or 0.0) > 0:
        hc = float(hold_info["hold_cost"])
        pnl = (cur_px - hc) / hc * 100.0 if (hc > 0 and cur_px > 0) else 0.0
        hd = int(hold_info.get("hold_trade_days") or 0)
        if bs_hit:
            return {
                "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
                "matched": True, "cond_id": "COND_F05_LOCK",
                "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
                "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
                "score": score_val, "chase_ban_px": chase_ban_px,
                "status": "HOLD_BLACK_SWAN", "tone": "stop",
                "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
                "headline": f"🦢 持仓黑天鹅警报({pnl:+.1f}%) · 优先反抽避险",
                "ruler": ruler, "exit_profile": exit_profile,
                "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": f"🦢 {bs_reason}！持仓立刻拉响一级风控，优先趁反抽清仓/破分时均价秒走！"},
                "black_swan": black_swan_info, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
            }
        hard_s = ruler["stop_line"]
        if cur_px > 0 and cur_px <= hard_s:
            tone, headline = "stop", f"🔴 触及-3.5%硬止损({pnl:+.1f}%) · 立刻秒砍"
            action_line = f"现价 {cur_px:.2f} 已砸穿 -3.5% 硬止损线 {hard_s:.2f}，无视一切资金数据强制清仓！"
        elif l2_res and str(l2_res.get("action") or "").startswith(("FORCE_SELL", "SELL_")):
            tone = "stop" if "STOP" in l2_res["action"] else "warn"
            headline = f"🔴 触发卖出信号（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"{_sanitize_cn_reason(l2_res['reason'])}。当前规则：{exit_profile['rule_cn']}。"
        else:
            tone = "warn" if pnl >= 3.5 else "hold"
            headline = f"🔥 冲+3.5%已抬保本+0.3%({pnl:+.1f}%)" if pnl >= 3.5 else f"💼 首板4~5日撑压守护（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"执行「{exit_profile['rule_cn']}」：硬止损 {hard_s:.2f}(-3.5%)，冲高+3.5%抬保本+0.3%，触压高抛，满5日尾盘清仓（封涨停豁免）。"
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": "COND_F05_LOCK",
            "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
            "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
            "score": score_val, "chase_ban_px": chase_ban_px,
            "status": "HOLD_ACTIVE", "tone": tone,
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": headline, "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": action_line},
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 2) 黑天鹅否决
    if bs_hit:
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": "COND_F05_LOCK",
            "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
            "priority": prio["rank"], "priority_tier": 0,
            "score": min(score_val, 35.0), "chase_ban_px": chase_ban_px,
            "status": "REJECT", "tone": "stop",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"🦢 黑天鹅硬否决({black_swan_info.get('kw', '硬雷')}) · 严禁低吸",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": f"直接放弃，绝不接飞刀！否决原因：{bs_reason}。"},
            "black_swan": black_swan_info, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 3) 未刷明暗盘绝不定好坏
    if (not has_lw) and hist_audit.get("zone") == "NA":
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": "COND_F05_LOCK",
            "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
            "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
            "score": score_val, "chase_ban_px": chase_ban_px,
            "status": "WAIT_LW", "tone": "warn",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"⏳ 尚未刷明暗盘 · 暂不定好坏（{prio['badge']} · 先点⚡一键刷新暗盘）",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line, "money_line": money_line,
                "action_line": "未刷明暗盘之前绝不下好坏结论！请先点顶部「⚡ 一键刷新暗盘」，刷完立刻解锁低吸价位与最终结论。",
            },
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 4) 策略备选池保活（明暗盘暂弱不删票，翻红自动复活）
    lw_red = bool(isinstance(lw_eval, dict) and lw_eval.get("tier") == "red")
    l2_killed = bool(l2_res and l2_res.get("action") == "KILL_TODAY")
    if (not hist_audit.get("pass_audit", True)) or lw_red or l2_killed:
        why = _sanitize_cn_reason(
            l2_res["reason"] if l2_killed
            else (hist_audit["reason"] if (not hist_audit.get("pass_audit", True)) else str((lw_eval or {}).get("veto_reason") or "暗盘资金明显出逃"))
        )
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": "COND_F05_LOCK",
            "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
            "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
            "score": score_val, "chase_ban_px": chase_ban_px,
            "status": "LW_STANDBY", "tone": "warn",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": "🧊 首板备选池（形态好·明暗盘暂弱·翻红自动复活）",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line, "money_line": money_line,
                "action_line": f"首板锁筹形态已过关，仅此刻明暗盘偏弱（{why}）；已暂存「🧊 策略备选池」严防误杀，复刷暗盘翻红自动复活！",
            },
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 5) V26.4 两档大盘与星期总闸（🔴红锁停手 / 🟡黄灯减半仓可做 / 🟢绿灯正常轻仓）
    sg = sys2_gate if isinstance(sys2_gate, dict) else {}
    hard_reasons = list(sg.get("f05_hard_reasons") or [])
    warn_reasons = list(sg.get("f05_warn_reasons") or [])
    if best_h.get("report_mine_blocked") and "财报暴雷回避窗" not in " ".join(hard_reasons):
        hard_reasons.append("处于1月下旬/4月下旬财报暴雷回避窗")
    if not sg:
        if not sh_bull20:
            hard_reasons.append("上证跌破20日线")
        if not nuke_safe:
            hard_reasons.append("跌停过多情绪崩盘")
        if sh_bull20 and (not sh_ma60_safe):
            warn_reasons.append("上证未站稳60日线")
        if not mkt_up_ok:
            warn_reasons.append("广度略低或周一首板偏弱(建议半仓)")

    s2_lvl = "RED" if hard_reasons else ("YELLOW" if warn_reasons else "GREEN")
    if s2_lvl == "RED":
        gate_cn = " ＋ ".join(hard_reasons)
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": "COND_F05_LOCK",
            "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
            "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
            "score": score_val, "chase_ban_px": chase_ban_px,
            "status": "MACRO_LOCK", "tone": "stop", "macro_level": "RED",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "headline": f"🔴 首板大盘红锁停手（{gate_cn}）",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line, "money_line": money_line,
                "action_line": f"个股与明暗盘双过关，但触发首板硬红锁（{gate_cn}），严格停手不开新仓。",
            },
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    # 6) 绿灯正常20%轻仓 / 黄灯自动减半至10%仓可做
    is_s2_yellow = (s2_lvl == "YELLOW")
    s2_warn_cn = " ＋ ".join(warn_reasons) if is_s2_yellow else ""
    eff_slot_pct = round(slot_pct * 0.5, 1) if is_s2_yellow else slot_pct
    yl2_prefix = "🟡黄灯半仓 · " if is_s2_yellow else ""
    yl2_note = f"（🟡黄灯提示：{s2_warn_cn}，已自动减半仓至 {eff_slot_pct:g}%）" if is_s2_yellow else ""

    dip_lim, hard_stop = ruler["buy_lo"], ruler["stop_line"]
    brk_px = round(ref_c * (1.0 + s2core.SYS2_CONFIG["COND_F05_LOCK"]["hard_break_pct"] / 100.0), 2)
    warn3_prefix = "⚠️3级过热/缩量慎碰 · " if prio["rank"] == 3 else ""

    if not is_t1_watch:
        return {
            "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
            "matched": True, "cond_id": "COND_F05_LOCK",
            "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
            "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
            "score": score_val, "chase_ban_px": chase_ban_px,
            "status": "T0_READY", "tone": "warn" if (prio["rank"] == 3 or is_s2_yellow) else "wait",
            "macro_level": s2_lvl, "macro_warn_cn": s2_warn_cn,
            "allow_buy": False, "show_position": prio["rank"] < 3, "suggested_pos_pct": (eff_slot_pct if prio["rank"] < 3 else 0),
            "headline": f"{warn3_prefix}{yl2_prefix}📋 今日首板过关 · 明09:25挂 {dip_lim:.2f}(-2.0%)低吸({eff_slot_pct:g}%仓)",
            "ruler": ruler, "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line, "money_line": money_line,
                "action_line": f"明日 09:25 挂 {dip_lim:.2f}(-2.0%) 低吸 {eff_slot_pct:g}% 仓{yl2_note}；高开超 {chase_ban_px:.2f}(+1.0%) 或低开破 {brk_px:.2f}(-3.5%) 直接作废。买后走 4~5 日撑压闭环（硬损 {hard_stop:.2f}/-3.5%，冲+3.5%抬保本+0.3%）。",
            },
            "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
        }

    is_confirm = bool(l2_res and l2_res.get("action") == "BUY_CONFIRM")
    in_zone = (cur_px > 0 and brk_px <= cur_px <= dip_lim * 1.003)
    if cur_px > chase_ban_px:
        st_c, tone = "T1_WAIT_DIP", "warn"
        hl = f"⛔ 高开超+1.0%禁追({cur_px:.2f}>{chase_ban_px:.2f}) · 直接放弃"
        act_l = f"严禁高开追击！只有回踩至 {dip_lim:.2f}(-2.0%) 附近且明暗盘健康才低吸，未触即弃。"
    elif is_confirm or in_zone:
        st_c, tone = "BUY_TRIGGER", ("warn" if (prio["rank"] == 3 or is_s2_yellow) else "buy")
        hl = f"{warn3_prefix}{yl2_prefix}🟢 已触-2.0%低吸位({dip_lim:.2f}) · 建议{eff_slot_pct:g}%仓"
        act_l = f"现价 {cur_px:.2f} 已触及 -2.0% 低吸位（{dip_lim:.2f}），复刷暗盘健康即可按 {eff_slot_pct:g}% 仓买入{yl2_note}；买后走 4~5 日撑压闭环，硬损 {hard_stop:.2f}(-3.5%)！"
    else:
        st_c, tone = "T1_WAIT_DIP", ("warn" if is_s2_yellow else "wait")
        hl = f"{warn3_prefix}{yl2_prefix}🎯 今日首板可买 · 挂 {dip_lim:.2f}(-2.0%)低吸({eff_slot_pct:g}%仓)"
        act_l = f"绝不追高！挂单 {dip_lim:.2f}(-2.0%) 低吸 {eff_slot_pct:g}% 仓{yl2_note}，高开超 {chase_ban_px:.2f}(+1.0%) 或砸穿 {brk_px:.2f}(-3.5%) 作废。"

    return {
        "strategy_id": SYS2_UI_META["strategy_id"], "room_name": SYS2_UI_META["room_name"],
        "matched": True, "cond_id": "COND_F05_LOCK",
        "tier_icon": t_icon, "tier_cn": t_cn, "style_cn": style_cn,
        "priority": prio["rank"], "priority_tier": 4 - prio["rank"],
        "score": score_val, "chase_ban_px": chase_ban_px,
        "status": st_c, "tone": tone, "macro_level": s2_lvl, "macro_warn_cn": s2_warn_cn,
        "allow_buy": prio["rank"] < 3, "show_position": prio["rank"] < 3, "suggested_pos_pct": (eff_slot_pct if prio["rank"] < 3 else 0),
        "headline": hl, "ruler": ruler, "exit_profile": exit_profile,
        "plain_diag": {"status_line": status_line, "money_line": money_line, "action_line": act_l},
        "black_swan": None, "sys2_hits": active_hits, "sys2_chart": s2_chart, "l2_wave": l2_res, "l2_wave_ui": wave_ui,
    }


analyze_stock_sys2 = analyze_stock_sys2_v193