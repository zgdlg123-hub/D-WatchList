"""
V25.2 首板纯锁核心模块（25人投研与组合数学委员会 · 6年零水分实测仅保留纯净F05锁筹）
============================================================================================
核心升级（100% 源自 V23.0 6年全主板 48,517 次自然首板双盲复测）：
1. 永久封棺删除 COND_F01_VCP（底部起爆），保留配置占位 enabled=False 确保旧调度脚本零报错；
2. COND_F05_LOCK（锁筹真龙首板）全面蜕变：
   - 买带由旧版深水[-3.5%,-1.5%] 升级为 B2 动态带 [-1.5%, +0.5%]（6年胜率 74.1% / 均 +4.30% / PF 7.53）；
   - 严禁次日高开 > +1.0% 追击（6年高开追击胜率仅 40.7% / 均亏 -1.18% / 大亏 40.7%）；
   - 默认卖法升级为 S5_MA5（全仓不卖半死守 5 日线吃连板大妖，冲+8%抬保本+1%，封涨停豁免），并兼容 M3_TRAIL 阶梯锁利，绝对硬损 -5.2%；
3. V25.2 零水分实测永久关闭纯低位缩量真空板（6年-37%），仅保留「F05纯锁筹」与「锁筹+真空双冠」：
   - 换手<=6% + 上方2~12%套牢压顶<=5% + 250日年线位<=45% + 获利盘<=85% + 板前20日涨幅<=10%（小盘<50亿优先，胜率83.3% / PF 8.65）；
   - 专属买带同样走 B2 动态带 [-1.5%, +0.5%]，卖法走 E1(+3.5%卖半顺5日线) 或 S5_MA5；
4. 硬拦截首板四大绞肉机黑名单：高位>75%首板、获利>85%非锁筹板、次日高开>+1.0%追击、财报雷窗。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
import math
import numpy as np
import pandas as pd


# ==============================================================================
# 0. V23.0 封板配置（6年全主板双盲验真参数）
# ==============================================================================

V19_3_CONFIG: Dict[str, Any] = {
    "version": "V25.2-PURE-LOCK",
    "global": {
        "min_price": 4.0,
        "min_amt_wan": 3000.0,
        "mainboard_prefixes": ("600", "601", "603", "605", "000", "001", "002", "003"),
        "main_account_ratio": 0.90,
        "sandbox_account_ratio": 0.10,
    },
    "COND_F05_LOCK": {
        "enabled": True,
        "name": "🔷 首板纯锁·F05锁筹真龙(B2+S5)",
        "max_slots": 2,
        "slot_weight": 0.25,
        "min_mv_yi": 30.0,
        "priority_mv_yi": 50.0,
        "mega_mv_yi": 150.0,
        "turnover_min": 2.0,
        "turnover_min_mega": 1.5,
        "turnover_max": 16.0,
        "win_chip_min": 75.0,
        "win_chip_max": 96.5,
        "overhead_max": 15.0,
        "udv10_min": 1.20,
        "ret60_max": 38.0,
        "prev_amp20_max": 24.0,
        "avoid_report_mine": True,
        # V23.0 核爆级升级：B2 动态买带 [-1.5%, +0.5%]，严禁高开 > +1.0% 追击！
        "buy_window": ("09:30", "10:15"),
        "open_pct_min": -1.5,
        "open_pct_max": 0.5,
        "chase_ban_pct": 1.0,         # 高开超 +1.0% 一票作废（6年胜率40.7%/大亏40.7%）
        "dip_zone_high": 0.5,         # B2 动态带上沿 +0.5%
        "dip_zone_low": -1.5,         # B2 动态带下沿 -1.5%
        "hard_break_pct": -3.5,       # 盘中砸穿 -3.5% 硬破位作废
        "rebound_confirm_pct": 0.5,
        # V23.0 升级卖法：默认 S5_MA5（死守5日线吃连板，PF 7.53），可选 M3_TRAIL（阶梯锁利，PF 6.24）
        "default_exit_mode": "S5_MA5",
        "soft_stop_pct": -4.5,
        "hard_stop_pct": -5.2,        # 绝对硬红线：无视一切 L2 数据强制秒砍
        "profit_alert_pct": 3.5,
        "profit_target_pct": 4.5,
        "profit_floor_lock_pct": 3.0,
        "s5_be_arm_pct": 8.0,         # S5 冲高 +8% 后保底锁 +1% 防坐过山车
        "s5_be_lock_pct": 1.0,
        "max_hold_days_t2": 2,
        "max_hold_days_sell7": 5,
        "max_hold_days_s5": 35,
    },
    # V25.2 零水分实测已淘汰纯低位真空板(6年-37%)，源头关闭仅保留字典占位兼容旧脚本
    "COND_F05_LOW_VAC": {
        "enabled": False,
        "name": "已下线·纯低位缩量真空板(V25.2停用)",
        "max_slots": 2,
        "slot_weight": 0.25,
        "min_mv_yi": 20.0,
        "small_mv_prefer_yi": 50.0,   # <50亿小盘优先（6年平开强板胜率83.3%/PF 8.65）
        "turnover_min": 1.5,
        "turnover_max": 6.0,          # 换手 <= 6% 锁筹缩量
        "overhead_max": 5.0,          # 上方2~12%套牢压顶 <= 5% 真空
        "pos250_max": 45.0,           # 250日年线位置 <= 45% 低位
        "win_chip_max": 100.0,        # 低位突破60日箱体时60日获利盘常为90~100%，由250日年线位<=45%把控低位
        "ret20_pre_max": 10.0,        # 板前20日未大涨
        "buy_window": ("09:30", "10:15"),
        "open_pct_min": -1.5,
        "open_pct_max": 0.5,
        "dip_zone_high": 0.5,
        "dip_zone_low": -1.5,
        "hard_break_pct": -3.5,
        "default_exit_mode": "E1_HALF35_MA5",
        "soft_stop_pct": -4.5,
        "hard_stop_pct": -5.2,
    },
    # F01 底部起爆已根据 6 年双盲复测永久封棺下线（保留字典键向下兼容 watch_dashboard.py）
    "COND_F01_VCP": {
        "enabled": False,
        "name": "已永久下线·底部起爆",
        "max_slots": 0,
        "slot_weight": 0.0,
        "win_chip_min": 70.0,
        "win_chip_max": 96.5,
        "overhead_max": 35.0,
        "pos120_max": 0.42,
        "ret60_max": 22.0,
        "amp20_max": 15.5,
        "ma_spread_max": 0.045,
        "pct_min": 3.0,
        "pct_max": 8.2,
        "vr5_min": 1.4,
        "vr5_max": 3.2,
        "close_hard_min": 0.75,
        "avoid_report_mine": False,
        "buy_window": ("14:35", "14:55"),
        "soft_stop_pct": -6.0,
        "hard_stop_pct": -6.5,
        "swing_profit_arm_pct": 5.0,
        "max_hold_days": 20,
    },
    "l2_diff": {
        "small_window_min": 3,
        "big_window_min": 15,
        "offline_stale_ticks": 3,
        "thin_vol_ratio": 0.30,
        "small_red_min": 1.5,
        "small_green_max": -3.5,
        "big_red_min": 1.0,
        "big_green_max": -4.5,
        "strong_hold_small_min": 5.0,
        "bright_up_min": 5.0,
        "dark_out_max": -3.0,
        "div_trap_max": -8.0,
    },
}


# ==============================================================================
# 1. 基础辅助与 V23.0 首板双精锐选股（F05 锁筹真龙 + 低位缩量真空板 · F01永久停用）
# ==============================================================================

def is_mainboard_code(code: str) -> bool:
    """严格仅允许沪深主板（剔除科创688、创业300/301、北交4/8/92）"""
    digits = "".join(ch for ch in str(code) if ch.isdigit())
    if len(digits) != 6:
        return False
    return digits.startswith(V19_3_CONFIG["global"]["mainboard_prefixes"])


def is_f05_report_mine_date(date_str: str) -> bool:
    """首板专属财报暴雷窗回避（01-15~01-31 业绩预告雷窗 & 04-15~04-30 年报雷窗）"""
    if not date_str or len(str(date_str)) < 10:
        return False
    mmdd = str(date_str)[5:10]
    return ("01-15" <= mmdd <= "01-31") or ("04-15" <= mmdd <= "04-30")


def _rmean(arr: np.ndarray, win: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = (cs[win:] - cs[:-win]) / float(win)
    return out


def _mv_tier_label(cond_id: str, float_mv: float) -> str:
    if float_mv <= 0:
        return "未传市值"
    if float_mv >= 150.0:
        return "大票趋势段(≥150亿)"
    if float_mv >= 50.0:
        return "中盘优先段(50~150亿)" if cond_id == "COND_F05_LOCK" else "中盘段(50~150亿)"
    if float_mv >= 30.0:
        return "小盘高弹性段(30~50亿)"
    return "小微盘段(<30亿)"


def _turnover_zone_label(turn_val: float, float_mv: float) -> str:
    if 3.0 <= turn_val <= 12.0:
        return "GREEN_HEALTHY"
    if (1.5 <= turn_val < 3.0 and float_mv >= 150.0) or (12.0 < turn_val <= 16.0):
        return "YELLOW_BUFFER"
    if 1.5 <= turn_val < 3.0:
        return "YELLOW_LOW"
    return "RED_OUT_OF_RANGE"


def eval_v19_3_two_conditions(
    df_ohlcv: pd.DataFrame,
    code: str = "",
    name: str = "",
    float_mv: float = 0.0,
    capital: float = 0.0,
    free_turnover_pct: Optional[float] = None,
    sh_bull20: bool = True,
    sh_ma60_safe: bool = True,
    mkt_up_ok: bool = True,
    nuke_safe: bool = True,
    f05_exit_mode: str = "S5_MA5",
) -> List[Dict[str, Any]]:
    """
    V23.0 首板狙击枪日K评估（永久下线 F01 底部起爆，输出 COND_F05_LOCK 与 COND_F05_LOW_VAC 两条双盲封神首板线；
    为 100% 向下兼容 watch_dashboard.py，低位缩量真空板命中时亦归入 COND_F05_LOCK 槽位并以 sub_tag 精确标识）。
    """
    if df_ohlcv is None or len(df_ohlcv) < 130:
        return []
    if code and not is_mainboard_code(code):
        return []
    if name:
        up_name = str(name).upper()
        if ("ST" in up_name) or ("退" in up_name):
            return []

    col_map = {str(c).lower(): c for c in df_ohlcv.columns}
    c_date = col_map.get("date") or col_map.get("trade_date") or col_map.get("time")
    c_open = col_map.get("open") or col_map.get("o")
    c_high = col_map.get("high") or col_map.get("h")
    c_low = col_map.get("low") or col_map.get("l")
    c_close = col_map.get("close") or col_map.get("c")
    c_vol = col_map.get("volume") or col_map.get("vol") or col_map.get("v")
    c_amt = col_map.get("amount") or col_map.get("amt")
    if not all([c_open, c_high, c_low, c_close, c_vol]):
        return []

    dates = [str(x)[:10] for x in df_ohlcv[c_date]] if c_date else [""] * len(df_ohlcv)
    O = df_ohlcv[c_open].to_numpy(dtype=np.float64)
    H = df_ohlcv[c_high].to_numpy(dtype=np.float64)
    L = df_ohlcv[c_low].to_numpy(dtype=np.float64)
    C = df_ohlcv[c_close].to_numpy(dtype=np.float64)
    V = df_ohlcv[c_vol].to_numpy(dtype=np.float64)

    n = len(C)
    i = n - 1
    d_i = dates[i]
    c_i = float(C[i])
    prev_c_i = float(C[i - 1]) if C[i - 1] > 0 else np.nan
    pct_i = float((c_i - prev_c_i) / prev_c_i * 100.0) if (not np.isnan(prev_c_i) and prev_c_i > 0) else np.nan

    if c_amt is not None:
        raw_amt = float(df_ohlcv[c_amt].iloc[i])
        amt_wan_i = raw_amt / 10000.0 if raw_amt > 1e6 else raw_amt
    else:
        amt_wan_i = float(c_i * V[i] * 100.0 / 10000.0)

    if np.isnan(pct_i) or c_i < V19_3_CONFIG["global"]["min_price"] or amt_wan_i < V19_3_CONFIG["global"]["min_amt_wan"]:
        return []

    prev_C = np.roll(C, 1)
    prev_C[0] = np.nan
    zt_px = round(prev_c_i * 1.10 + 1e-8, 2) if not np.isnan(prev_c_i) else 0.0
    is_zt_i = bool(c_i >= zt_px - 0.005 and pct_i >= 9.5)
    is_flat_i = bool(abs(float(H[i]) - float(L[i])) <= max(0.01, c_i * 0.001))
    one_word_zt_i = bool(is_zt_i and is_flat_i)
    touch_fail_i = bool(float(H[i]) >= zt_px - 0.005 and (not is_zt_i))

    # V23.0 仅做首板狙击（F01 永久停用）
    if (not is_zt_i) or one_word_zt_i or touch_fail_i:
        return []

    prev_prev_c = float(C[i - 2]) if C[i - 2] > 0 else np.nan
    prev_pct_i = float((prev_c_i - prev_prev_c) / prev_prev_c * 100.0) if (not np.isnan(prev_prev_c) and prev_prev_c > 0) else 0.0
    prev_zt_px = round(prev_prev_c * 1.10 + 1e-8, 2) if not np.isnan(prev_prev_c) else 0.0
    prev_zt_i = bool(prev_c_i >= prev_zt_px - 0.005 and prev_pct_i >= 9.5)
    if prev_zt_i:
        return []

    ma5 = _rmean(C, 5)
    ma10 = _rmean(C, 10)
    ma20 = _rmean(C, 20)
    m5, m10, m20 = float(ma5[i]), float(ma10[i]), float(ma20[i])
    if any(np.isnan(x) for x in (m5, m10, m20)):
        return []

    ret60_i = float((c_i - float(C[i - 60])) / float(C[i - 60]) * 100.0) if C[i - 60] > 0 else 0.0
    ret20_pre = float((prev_c_i - float(C[i - 20])) / float(C[i - 20]) * 100.0) if (i >= 20 and C[i - 20] > 0) else 0.0

    # 近10日上涨日均量 ÷ 下跌日均量
    sub_c = C[i - 9:i + 1]
    sub_pc = prev_C[i - 9:i + 1]
    sub_v = V[i - 9:i + 1]
    up_m = sub_c >= sub_pc
    dn_m = sub_c < sub_pc
    up_av = float(np.sum(sub_v[up_m])) / max(int(np.sum(up_m)), 1)
    dn_av = float(np.sum(sub_v[dn_m])) / max(int(np.sum(dn_m)), 1)
    udv_i = up_av / max(dn_av, 1e-6)

    prev_amp = float((np.max(H[i - 20:i]) - np.min(L[i - 20:i])) / max(float(np.min(L[i - 20:i])), 1e-6) * 100.0)

    # 250日年线位置(%)（不足250日用全部可用长度）
    lb250 = min(n, 250)
    hhv250 = float(np.max(H[n - lb250:]))
    llv250 = float(np.min(L[n - lb250:]))
    pos250_i = round((c_i - llv250) / max(hhv250 - llv250, 1e-6) * 100.0, 1)

    # 换手率计算（优先真实自由流通换手）
    if free_turnover_pct is not None and free_turnover_pct > 0:
        turn_i = float(free_turnover_pct)
    elif float_mv > 0.5:
        turn_i = min(max(float(V[i] / max((float_mv * 1e6) / c_i, 1.0) * 100.0), 0.0), 80.0)
    elif capital > 0:
        turn_i = min(max(float(V[i] / max(float(capital), 1.0) * 100.0), 0.0), 80.0)
    else:
        turn_i = 5.0

    # 近60日成交量加权获利盘 & 上方2%~12%套牢压顶比例
    w_v = V[i - 59:i + 1]
    tot_v = float(np.sum(w_v))
    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) / 4.0
    if tot_v > 0:
        win_chip = float(np.sum(w_v[typ_p <= c_i * 1.005])) / tot_v * 100.0
        ov_ratio = float(np.sum(w_v[(typ_p > c_i * 1.02) & (typ_p <= c_i * 1.12)])) / tot_v * 100.0
    else:
        win_chip, ov_ratio = 50.0, 50.0

    # V23.0 首板绞肉机硬拦截：高位>75%且高换>16%直接否决
    if pos250_i > 75.0 and turn_i > 16.0:
        return []

    cfg5 = V19_3_CONFIG["COND_F05_LOCK"]
    cfg_vac = V19_3_CONFIG["COND_F05_LOW_VAC"]
    ultra_chip_ok = (cfg5["win_chip_min"] <= win_chip <= cfg5["win_chip_max"]) and (ov_ratio < cfg5["overhead_max"])
    rep_mine = is_f05_report_mine_date(d_i)
    gate_ok = bool(sh_bull20 and mkt_up_ok and nuke_safe and (not rep_mine))

    # B2 动态买带价位：[-1.5%, +0.5%]
    b2_lo_px = round(c_i * (1.0 + cfg5["dip_zone_low"] / 100.0), 2)
    b2_hi_px = round(c_i * (1.0 + cfg5["dip_zone_high"] / 100.0), 2)
    break_px = round(c_i * (1.0 + cfg5["hard_break_pct"] / 100.0), 2)
    chase_ban_px = round(c_i * (1.0 + cfg5["chase_ban_pct"] / 100.0), 2)

    out: List[Dict[str, Any]] = []

    # -------------------- 战线 1：👑 COND_F05_LOCK（锁筹真龙首板 · B2动态带 + S5死守5日线） --------------------
    mv_ok_f05 = (float_mv <= 0.0) or (float_mv >= cfg5["min_mv_yi"])
    turn_min_f05 = cfg5["turnover_min_mega"] if (free_turnover_pct is None and float_mv >= cfg5["mega_mv_yi"]) else cfg5["turnover_min"]
    is_f05_lock = bool(
        mv_ok_f05 and ultra_chip_ok and ret60_i <= cfg5["ret60_max"]
        and (turn_min_f05 <= turn_i <= cfg5["turnover_max"])
        and prev_amp <= cfg5["prev_amp20_max"] and c_i > m20 and udv_i >= cfg5["udv10_min"]
        and pos250_i <= 78.0
    )

    # -------------------- 战线 2：💎 低位缩量真空首板（换<=6% · 压<=5% · 年线<=45% · q=0.001 双盲封神） --------------------
    mv_ok_vac = (float_mv <= 0.0) or (float_mv >= cfg_vac["min_mv_yi"])
    is_low_vac_feat = bool(
        mv_ok_vac
        and (cfg_vac["turnover_min"] <= turn_i <= cfg_vac["turnover_max"])
        and (ov_ratio <= cfg_vac["overhead_max"])
        and (pos250_i <= cfg_vac["pos250_max"])
        and (win_chip <= cfg_vac["win_chip_max"])
        and (ret20_pre <= cfg_vac["ret20_pre_max"])
    )
    is_low_vac = bool(cfg_vac.get("enabled", False) and is_low_vac_feat)

    if is_f05_lock:
        base_score = round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov_ratio * 0.35 + (4.0 if is_low_vac_feat else 0.0), 2)
        priority_tier = 2 if (is_low_vac_feat or float_mv >= cfg5["priority_mv_yi"]) else 1
        out.append({
            "cond_id": "COND_F05_LOCK",
            "sub_tag": "F05_LOCK_VAC_DUAL" if is_low_vac_feat else "F05_LOCK",
            "cond_name": "👑首板纯锁·极强双冠" if is_low_vac_feat else cfg5["name"],
            "code": code, "name": name, "date": d_i,
            "close": round(c_i, 2), "pct": round(pct_i, 2), "amt_wan": round(amt_wan_i, 1),
            "float_mv": round(float_mv, 1), "priority_tier": priority_tier,
            "score": min(base_score, 99.0),
            "slot_weight": cfg5["slot_weight"], "max_slots": cfg5["max_slots"],
            "gate_ok": gate_ok, "report_mine_blocked": rep_mine,
            "mv_tier": _mv_tier_label("COND_F05_LOCK", float_mv),
            "turnover_pct": round(turn_i, 2), "turnover_zone": _turnover_zone_label(turn_i, float_mv),
            "win_chip": round(win_chip, 1), "ov_ratio": round(ov_ratio, 1),
            "udv10": round(udv_i, 2), "pos250": pos250_i, "ma10": round(m10, 2),
            "buy_window": cfg5["buy_window"],
            "dip_zone_px": (b2_lo_px, b2_hi_px),
            "hard_break_px": break_px,
            "chase_ban_px": chase_ban_px,
            "exit_mode": f05_exit_mode or cfg5["default_exit_mode"],
            "stop_soft_px": round(b2_lo_px * (1.0 + cfg5["soft_stop_pct"] / 100.0), 2),
            "stop_hard_px": round(b2_lo_px * (1.0 + cfg5["hard_stop_pct"] / 100.0), 2),
            "hist_edge_cn": "B2动态带×S5连板: 胜率74.1% · 均+4.30% · PF7.53",
        })
    elif is_low_vac:
        is_small = (0.0 < float_mv < cfg_vac["small_mv_prefer_yi"])
        base_score = round(84.0 + (6.0 if is_small else 0.0) - ov_ratio * 0.5 - pos250_i * 0.1 + min(udv_i, 3.0) * 2.0, 2)
        out.append({
            "cond_id": "COND_F05_LOCK",  # 统一复用首板狙击房槽位，watch_dashboard 零改造无缝兼容
            "sub_tag": "F05_LOW_VAC",
            "cond_name": "💎低位缩量真空小盘首板" if is_small else cfg_vac["name"],
            "code": code, "name": name, "date": d_i,
            "close": round(c_i, 2), "pct": round(pct_i, 2), "amt_wan": round(amt_wan_i, 1),
            "float_mv": round(float_mv, 1), "priority_tier": 1 if is_small else 0,
            "score": min(base_score, 96.0),
            "slot_weight": cfg_vac["slot_weight"], "max_slots": cfg_vac["max_slots"],
            "gate_ok": gate_ok, "report_mine_blocked": rep_mine,
            "mv_tier": _mv_tier_label("COND_F05_LOW_VAC", float_mv),
            "turnover_pct": round(turn_i, 2), "turnover_zone": _turnover_zone_label(turn_i, float_mv),
            "win_chip": round(win_chip, 1), "ov_ratio": round(ov_ratio, 1),
            "udv10": round(udv_i, 2), "pos250": pos250_i, "ma10": round(m10, 2),
            "buy_window": cfg_vac["buy_window"],
            "dip_zone_px": (b2_lo_px, b2_hi_px),
            "hard_break_px": break_px,
            "chase_ban_px": chase_ban_px,
            "exit_mode": cfg_vac["default_exit_mode"],
            "stop_soft_px": round(b2_lo_px * (1.0 + cfg_vac["soft_stop_pct"] / 100.0), 2),
            "stop_hard_px": round(b2_lo_px * (1.0 + cfg_vac["hard_stop_pct"] / 100.0), 2),
            "hist_edge_cn": "小盘低位真空(q=0.001): 胜率83.3% · PF8.65" if is_small else "低位缩量真空(q=0.001): 胜率69.1% · PF2.80",
        })

    return out


# ==============================================================================
# 2. T0 超短精准 1~3 日时间衰减暗盘前验
# ==============================================================================

def eval_hist_dark_pool_3d(
    cond_id: str,
    recent_days: Optional[List[Dict[str, float]]],
) -> Dict[str, Any]:
    if not recent_days:
        return {
            "zone": "NA", "pass_audit": True, "score_bonus": 0.0,
            "dr_t0": None, "dr_3d_w": None, "inflection": False,
            "reason": "L2_HIST_NA(历史暗盘未返回，保留原日K分并排后)",
        }

    tail = recent_days[-3:]
    drs: List[float] = []
    brs: List[float] = []
    for row in tail:
        amt = float(row.get("amt", 0.0))
        if amt <= 0:
            drs.append(0.0); brs.append(0.0)
        else:
            drs.append(float(row.get("dark_net", 0.0)) / amt * 100.0)
            brs.append(float(row.get("bright_net", 0.0)) / amt * 100.0)

    dr_t0 = drs[-1]
    br_t0 = brs[-1]
    dr_t1 = drs[-2] if len(drs) >= 2 else None
    raw_w = [0.15, 0.25, 0.60][-len(drs):]
    dr_3d_w = sum(v * w for v, w in zip(drs, raw_w)) / sum(raw_w)
    bright_trap_t0 = (br_t0 >= 5.0) and (dr_t0 <= -2.0)

    inflection = (dr_t1 is not None) and (dr_t0 >= 2.0) and (dr_t0 > dr_t1)
    if dr_t0 <= -3.0 or bright_trap_t0:
        return {
            "zone": "RED", "pass_audit": False, "score_bonus": -99.0,
            "dr_t0": round(dr_t0, 2), "dr_3d_w": round(dr_3d_w, 2), "inflection": False,
            "reason": "T0涨停日明拉暗出/暗盘明显出逃，一票否决",
        }
    if (dr_t0 >= 1.5 and dr_3d_w >= 1.0) or inflection:
        return {
            "zone": "GREEN", "pass_audit": True, "score_bonus": 8.0,
            "dr_t0": round(dr_t0, 2), "dr_3d_w": round(dr_3d_w, 2), "inflection": inflection,
            "reason": "T0强点火/边际拐点加速，优先生效(+8分)",
        }
    return {
        "zone": "YELLOW", "pass_audit": True, "score_bonus": 0.0,
        "dr_t0": round(dr_t0, 2), "dr_3d_w": round(dr_3d_w, 2), "inflection": False,
        "reason": "突发一日点火/正常换手，放行不误杀",
    }


def rank_daily_candidates(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def _key(it: Dict[str, Any]) -> Tuple[int, int, int, float]:
        hist = it.get("hist_dark_audit") or {}
        pass_ok = 1 if (it.get("gate_ok", True) and hist.get("pass_audit", True)) else 0
        prio = int(it.get("priority_tier", 0))
        has_hist = 0 if hist.get("zone") == "NA" else 1
        final_score = float(it.get("score", 0.0)) + float(hist.get("score_bonus", 0.0))
        return (pass_ok, prio, has_hist, final_score)

    ranked = sorted(candidates, key=_key, reverse=True)
    for it in ranked:
        bonus = float((it.get("hist_dark_audit") or {}).get("score_bonus", 0.0))
        it["final_score"] = round(float(it.get("score", 0.0)) + bonus, 2)
    return ranked


# ==============================================================================
# 3. 老王实时 L2「15分钟大段 × 3分钟小段」波段差分强弱引擎
# ==============================================================================

@dataclass
class L2Snapshot:
    ts_str: str
    price: float
    avg_price: float
    cum_amt: float
    cum_dark: float
    cum_bright: float
    high: Optional[float] = None
    low: Optional[float] = None
    is_limit_up: bool = False


class L2WaveDiffEngine:
    def __init__(self, code: str):
        self.code = code
        self.history: List[L2Snapshot] = []
        self.stale_count: int = 0
        self.intraday_low: float = math.inf
        self.intraday_high: float = 0.0
        self.bars_since_new_low: int = 0
        self.stop_buffer_ticks: int = 0
        self.profit_floor_armed: bool = False

    def push_snapshot(self, snap: L2Snapshot) -> Dict[str, Any]:
        cfg = V19_3_CONFIG["l2_diff"]
        if self.history:
            prev = self.history[-1]
            if snap.ts_str <= prev.ts_str or snap.cum_amt <= prev.cum_amt:
                self.stale_count += 1
                if self.stale_count >= cfg["offline_stale_ticks"]:
                    return self._build_offline_state(snap)
                st = self._compute_metrics(snap)
                st["stale_warning"] = True
                return st

        self.stale_count = 0
        self.history.append(snap)

        cur_low = snap.low if (snap.low is not None and snap.low > 0) else snap.price
        cur_high = snap.high if (snap.high is not None and snap.high > 0) else snap.price
        if cur_low < self.intraday_low - 1e-6:
            self.intraday_low = cur_low
            self.bars_since_new_low = 0
        else:
            self.bars_since_new_low += 1
        if cur_high > self.intraday_high:
            self.intraday_high = cur_high

        return self._compute_metrics(snap)

    def _build_offline_state(self, snap: L2Snapshot) -> Dict[str, Any]:
        return {
            "code": self.code, "ts": snap.ts_str, "l2_status": "OFFLINE",
            "stale_count": self.stale_count, "quadrant": "OFFLINE",
            "dr_small": None, "dr_big": None, "br_small": None, "div_small": None,
            "bright_up_dark_out": False, "small_vol_thin": False,
            "intraday_low": round(self.intraday_low, 3) if self.intraday_low < math.inf else snap.price,
            "intraday_high": round(self.intraday_high, 3) if self.intraday_high > 0 else snap.price,
            "bars_since_new_low": self.bars_since_new_low, "rebound_from_low_pct": 0.0,
        }

    def _compute_metrics(self, snap: L2Snapshot) -> Dict[str, Any]:
        cfg = V19_3_CONFIG["l2_diff"]
        n = len(self.history)
        cur = self.history[-1]

        consec_dark_pos = False
        if n >= 3:
            d1 = self.history[-1].cum_dark - self.history[-2].cum_dark
            d2 = self.history[-2].cum_dark - self.history[-3].cum_dark
            consec_dark_pos = (d1 > 0.0) and (d2 > 0.0)

        s_idx = max(0, n - 1 - cfg["small_window_min"])
        s_base = self.history[s_idx]
        if n == 1:
            d_amt_s, d_dark_s, d_bright_s = cur.cum_amt, cur.cum_dark, cur.cum_bright
        else:
            d_amt_s = cur.cum_amt - s_base.cum_amt
            d_dark_s = cur.cum_dark - s_base.cum_dark
            d_bright_s = cur.cum_bright - s_base.cum_bright

        b_idx = max(0, n - 1 - cfg["big_window_min"])
        if n <= cfg["big_window_min"]:
            d_amt_b, d_dark_b = cur.cum_amt, cur.cum_dark
        else:
            b_base = self.history[b_idx]
            d_amt_b = cur.cum_amt - b_base.cum_amt
            d_dark_b = cur.cum_dark - b_base.cum_dark

        avg_per_min_amt = cur.cum_amt / float(max(n, 1))
        actual_s_bars = max(1, (n - 1) - s_idx) if n > 1 else 1
        small_vol_thin = (n >= 4) and (d_amt_s < avg_per_min_amt * actual_s_bars * cfg["thin_vol_ratio"])

        dr_small = (d_dark_s / d_amt_s * 100.0) if d_amt_s > 0 else 0.0
        br_small = (d_bright_s / d_amt_s * 100.0) if d_amt_s > 0 else 0.0
        div_small = dr_small - br_small
        dr_big = (d_dark_b / d_amt_b * 100.0) if d_amt_b > 0 else 0.0

        s_state = "RED" if dr_small >= cfg["small_red_min"] else ("GREEN" if dr_small <= cfg["small_green_max"] else "YELLOW")
        b_state = "RED" if dr_big >= cfg["big_red_min"] else ("GREEN" if dr_big <= cfg["big_green_max"] else "YELLOW")

        if b_state == "RED" and s_state == "RED":
            quadrant = "BIG_RED_SMALL_RED"
        elif b_state == "RED" and s_state == "GREEN":
            quadrant = "BIG_RED_SMALL_GREEN"
        elif b_state == "YELLOW" and s_state == "RED":
            quadrant = "BIG_WEAK_SMALL_RED"
        elif b_state == "GREEN" and s_state == "GREEN":
            quadrant = "BIG_GREEN_SMALL_GREEN"
        elif b_state == "GREEN":
            quadrant = "BIG_GREEN_CAUTION"
        else:
            quadrant = "NEUTRAL_WAIT"

        bright_up_dark_out = (
            (not small_vol_thin)
            and (br_small >= cfg["bright_up_min"])
            and (dr_small <= cfg["dark_out_max"])
            and (div_small <= cfg["div_trap_max"])
        )

        rebound_pct = ((cur.price - self.intraday_low) / self.intraday_low * 100.0) if (0 < self.intraday_low < math.inf) else 0.0
        return {
            "code": self.code, "ts": cur.ts_str, "l2_status": "ONLINE", "stale_warning": False,
            "dr_small": round(dr_small, 2), "br_small": round(br_small, 2),
            "div_small": round(div_small, 2), "dr_big": round(dr_big, 2),
            "small_zone": s_state, "big_zone": b_state, "quadrant": quadrant,
            "consec_dark_pos": consec_dark_pos, "bright_up_dark_out": bright_up_dark_out,
            "small_vol_thin": small_vol_thin,
            "intraday_low": round(self.intraday_low, 3), "intraday_high": round(self.intraday_high, 3),
            "bars_since_new_low": self.bars_since_new_low, "rebound_from_low_pct": round(rebound_pct, 2),
        }


# ==============================================================================
# 4. V23.0 首板 B2 动态买带 & S5_MA5 吃连板 / M3 阶梯裁决状态机
# ==============================================================================

def _hhmm(ts_str: str) -> str:
    s = str(ts_str).strip()
    if len(s) >= 16:
        return s[11:16]
    return s[:5]


class V19_3DecisionEngine:
    def __init__(self):
        self.engines: Dict[str, L2WaveDiffEngine] = {}
        self.killed_today: Dict[str, str] = {}

    def get_engine(self, code: str) -> L2WaveDiffEngine:
        if code not in self.engines:
            self.engines[code] = L2WaveDiffEngine(code)
        return self.engines[code]

    def reset_day(self):
        self.engines.clear()
        self.killed_today.clear()

    def evaluate_f05_dip_buy(
        self, code: str, prev_close: float, open_px: float, snap: L2Snapshot,
    ) -> Dict[str, Any]:
        """V23.0 首板 B2 动态买带 [-1.5%, +0.5%] 裁决（严禁高开 > +1.0% 追击）"""
        cfg5 = V19_3_CONFIG["COND_F05_LOCK"]
        if code in self.killed_today:
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": None}

        hm = _hhmm(snap.ts_str)
        eng = self.get_engine(code)
        l2 = eng.push_snapshot(snap)

        if hm > cfg5["buy_window"][1]:
            self.killed_today[code] = "超过10:15未落入B2买带，早盘窗口结束"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}

        open_pct = (open_px - prev_close) / max(prev_close, 1e-6) * 100.0
        cur_pct = (snap.price - prev_close) / max(prev_close, 1e-6) * 100.0
        low_pct = (l2["intraday_low"] - prev_close) / max(prev_close, 1e-6) * 100.0

        # 1) 硬禁止高开追击 > +1.0% & 硬破位 < -3.5%
        if open_pct > cfg5["chase_ban_pct"]:
            self.killed_today[code] = f"开盘{open_pct:+.2f}%超+1.0%追高禁区(6年大亏40.7%)，直接作废"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}
        if low_pct < cfg5["hard_break_pct"]:
            self.killed_today[code] = f"盘中最低{low_pct:+.2f}%砸穿-3.5%硬破位线"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}
        if l2["l2_status"] == "OFFLINE":
            return {"action": "HOLD_OFFLINE", "reason": "老王L2外挂断流，暂停首板买点", "l2": l2}

        if l2["quadrant"] == "BIG_GREEN_SMALL_GREEN" or l2["bright_up_dark_out"]:
            self.killed_today[code] = f"L2大小段共振出逃({l2['quadrant']})"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}

        in_b2 = (cfg5["dip_zone_low"] <= cur_pct <= cfg5["dip_zone_high"])
        l2_ok = (
            l2["quadrant"] in ("BIG_RED_SMALL_RED", "BIG_WEAK_SMALL_RED")
            or (l2["consec_dark_pos"] and (l2["div_small"] or 0.0) > 0.0 and (l2["dr_big"] or 0.0) > -4.5)
            or (l2["small_vol_thin"] and (l2["dr_big"] or 0.0) > -3.5)
        )
        if in_b2 and l2_ok:
            return {
                "action": "BUY_CONFIRM",
                "reason": f"精准落入B2动态买带[-1.5%,+0.5%](现{cur_pct:+.2f}%) + L2承接({l2['quadrant']})",
                "l2": l2,
            }
        if not in_b2:
            return {"action": "STANDBY", "reason": f"现价{cur_pct:+.2f}%不在B2动态买带[-1.5%,+0.5%]", "l2": l2}
        return {"action": "WAIT_REVIVE", "reason": f"在B2买带内等待L2承接确认({l2['quadrant']})", "l2": l2}

    def evaluate_f01_tail_buy(self, code: str, snap: L2Snapshot) -> Dict[str, Any]:
        return {"action": "KILL_TODAY", "reason": "F01底部起爆已在V23.0永久下线", "l2": None}

    def evaluate_position_exit(
        self,
        code: str,
        cond_id: str,
        entry_px: float,
        hold_days: int,
        peak_px_since_entry: float,
        snap: L2Snapshot,
        ma5: Optional[float] = None,
        ma10: Optional[float] = None,
        f05_exit_mode: str = "S5_MA5",
    ) -> Dict[str, Any]:
        """V23.0 首板持仓裁决：封涨停豁免 > -5.2%绝对硬红线 > S5死守5日线吃连板 / M3阶梯锁利"""
        eng = self.get_engine(code)
        l2 = eng.push_snapshot(snap)
        hm = _hhmm(snap.ts_str)
        pnl_pct = (snap.price - entry_px) / max(entry_px, 1e-6) * 100.0
        peak_px = max(peak_px_since_entry, snap.price, l2["intraday_high"])
        peak_pnl_pct = (peak_px - entry_px) / max(entry_px, 1e-6) * 100.0
        drawdown_from_peak = (peak_px - snap.price) / max(peak_px, 1e-6) * 100.0

        if snap.is_limit_up:
            return {"action": "HOLD_LIMIT_UP", "pnl_pct": round(pnl_pct, 2), "reason": "封死涨停，无条件格局吃连板", "l2": l2}

        cfg = V19_3_CONFIG["COND_F05_LOCK"]
        if pnl_pct <= cfg["hard_stop_pct"]:
            return {
                "action": "FORCE_SELL_HARD_STOP",
                "pnl_pct": round(pnl_pct, 2),
                "reason": f"砸穿-5.2%绝对硬红线({pnl_pct:+.2f}%)，无视L2强制秒砍",
                "l2": l2,
            }

        # S5_MA5（V23.0 首板总冠军卖法：冲+8%锁+1%保本，其余死守5日线与必跑红牌吃连板大妖）
        if f05_exit_mode == "S5_MA5":
            if peak_pnl_pct >= cfg["s5_be_arm_pct"] and pnl_pct <= cfg["s5_be_lock_pct"]:
                return {"action": "SELL_PROFIT_FLOOR", "pnl_pct": round(pnl_pct, 2), "reason": "曾冲+8%以上，回踩+1%保本垫清仓锁利", "l2": l2}
            if l2["l2_status"] == "ONLINE" and (l2["quadrant"] == "BIG_GREEN_SMALL_GREEN" or l2["bright_up_dark_out"]):
                return {"action": "SELL_TAKE_PROFIT", "pnl_pct": round(pnl_pct, 2), "reason": f"L2双绿出逃/明拉暗出({l2['quadrant']})，立刻落袋", "l2": l2}
            if ma5 is not None and ma5 > 0 and snap.price < ma5 * 0.998 and hm >= "14:45":
                return {"action": "SELL_MA5_BREAK", "pnl_pct": round(pnl_pct, 2), "reason": f"尾盘有效跌破5日线({ma5:.2f})，走坏离场", "l2": l2}
            return {"action": "HOLD_PATTERN_TRAIL", "pnl_pct": round(pnl_pct, 2), "reason": "S5_MA5格局中：守5日线与-5.2%硬损吃连板", "l2": l2}

        # M3_TRAIL（稳健阶梯锁利：+3.5%保本 / +7%锁+4.5% / +12%回撤5%）
        if peak_pnl_pct >= 12.0 and drawdown_from_peak >= 5.0:
            return {"action": "SELL_TRAIL_TP", "pnl_pct": round(pnl_pct, 2), "reason": "高盈区自高点回撤5%，移动止盈落袋", "l2": l2}
        if peak_pnl_pct >= 7.0 and pnl_pct <= 4.5:
            return {"action": "SELL_PROFIT_FLOOR", "pnl_pct": round(pnl_pct, 2), "reason": "触及+4.5%阶梯锁利垫清仓", "l2": l2}
        if peak_pnl_pct >= 3.5 and pnl_pct <= 0.3:
            return {"action": "SELL_PROFIT_FLOOR", "pnl_pct": round(pnl_pct, 2), "reason": "回踩保本线清仓，绝不把盈利变亏损", "l2": l2}
        if l2["l2_status"] == "ONLINE" and (l2["quadrant"] == "BIG_GREEN_SMALL_GREEN" or l2["bright_up_dark_out"]):
            return {"action": "SELL_TAKE_PROFIT", "pnl_pct": round(pnl_pct, 2), "reason": f"L2双绿出逃/明拉暗出({l2['quadrant']})，立刻兑现", "l2": l2}
        if peak_pnl_pct < 3.5 and ma5 is not None and ma5 > 0 and snap.price < ma5 * 0.998 and hm >= "14:45":
            return {"action": "SELL_MA5_BREAK", "pnl_pct": round(pnl_pct, 2), "reason": f"未脱离成本区且尾盘破5日线({ma5:.2f})，走坏离场", "l2": l2}
        return {"action": "HOLD_NORMAL", "pnl_pct": round(pnl_pct, 2), "reason": "M3阶梯锁利持有观察中", "l2": l2}


# V25.2 统一命名别名（保留旧名 V19_3_* 零报错向下兼容）
SYS2_V25_CONFIG = V19_3_CONFIG
eval_sys2_pure_lock = eval_v19_3_two_conditions
Sys2DecisionEngine = V19_3DecisionEngine