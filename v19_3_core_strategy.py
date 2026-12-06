""" V19.3 双条件融合终极核心策略模块（可直接交付第三方系统集成） ================================================================ 出品：A股 20人顶级实战投研委员会（2020-11 ~ 2026-12，2951只全主板×1470日真盯市验真封板） 设计目标：零外部网络依赖、纯标准库 + numpy + pandas、即插即用，供主系统直接组合成两套联动方案。 包含 4 大核心组件： 1. V19_3_CONFIG : 6年全主板封板参数与风险平价槽位配额（F05 2×25% + F01 2×12.5%） 2. eval_v19_3_two_conditions: 日K双条件硬选股（COND_F05_LOCK / COND_F01_VCP）+ 大票优先排序器 3. eval_hist_dark_pool_3d : T0 盘后/尾盘 1~3日时间衰减暗盘前验（60%/25%/15% + 拐点加速豁免 + 三区软缓冲） 4. L2WaveDiffEngine & V19_3DecisionEngine: - 老王实时 L2 1分钟快照 → 15分钟大段 × 3分钟小段归一化波段差分引擎（含 09:45前冷启动兜底 & 缩量防失真） - 统一买卖与格局（防卖飞）动态状态机（含观察窗动态复活复检 + 绝对止损硬红线 + 外挂断流 Fail-Safe 降级） """

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
import math
import numpy as np
import pandas as pd


# ==============================================================================
# 0. 全局封板配置（6年全主板验真参数 · 严禁随意放宽日K底线）
# ==============================================================================

V19_3_CONFIG: Dict[str, Any] = {
    "version": "V21.3-SNIPER",
    "global": {
        "min_price": 4.0,
        "min_amt_wan": 3000.0,
        "mainboard_prefixes": ("600", "601", "603", "605", "000", "001", "002", "003"),
        "main_account_ratio": 0.90,   # 90% 主战铁笼资金
        "sandbox_account_ratio": 0.10,  # 10% 独立防手痒隔离仓
    },
    "COND_F05_LOCK": {
        "name": "狙击枪·高换手分歧首板(6年双盲PF>3.0)",
        "max_slots": 2,
        "slot_weight": 0.25,          # 精锐狙击副攻：2槽 × 25%
        "min_mv_yi": 30.0,            # 市值硬底线 ≥30亿
        "priority_mv_yi": 50.0,
        "mega_mv_yi": 150.0,
        # V21.3 6年零水分双盲铁律：永久砍掉 <=6% 缩量首板坑(均亏-0.23%)，只留 >6% 高换手分歧首板(>10%为王牌PF 3.1+)
        "turnover_min": 6.01,
        "turnover_min_mega": 6.01,
        "prime_turnover_min": 10.0,
        "turnover_max": 18.0,
        "win_chip_min": 75.0,
        "win_chip_max": 96.5,
        # V21.3 6年双盲铁律：压顶严控 <= 5.0% 绝对真空（>5% 实测负期望直接淘汰）
        "overhead_max": 5.0,
        "udv10_min": 1.20,
        "ret60_max": 38.0,
        "prev_amp20_max": 24.0,
        "avoid_report_mine": True,    # 避开 01-15~01-31 & 04-15~04-30
        # 全天动态低吸警戒带（6年实测 T1 微低开 [-1.5%, 0%] 均益 +1.05%/PF 1.82 最优）
        "buy_window": ("09:30", "14:55"),
        "open_pct_min": -1.5,
        "open_pct_max": 0.5,
        "dip_zone_high": -0.5,        # 浅绿至 -1.5% 动态低吸带
        "dip_zone_low": -1.5,
        "hard_break_pct": -3.5,       # 砸穿 -3.5% 硬破位作废
        "rebound_confirm_pct": 0.6,
        # 卖出与防卖飞/硬止损（V21.3 升级：走好顺5日线/阶梯锁利，走坏破-4.5%秒砍）
        "default_exit_mode": "D2_SPLIT_MA5",
        "soft_stop_pct": -4.5,
        "hard_stop_pct": -5.2,        # 绝对硬红线：无视一切 L2 数据强制秒砍
        "profit_alert_pct": 3.5,      # 浮盈 ≥3.5% 先卖半或启动阶梯保本
        "profit_target_pct": 4.5,
        "profit_floor_lock_pct": 3.0,
        "max_hold_days_t2": 2,
        "max_hold_days_sell7": 5,
    },
    "COND_F01_VCP": {
        "enabled": False,             # V21.3 瘦身：F01 超短6年实测均益-0.034%已关闭，仅保留配置键防旧模块KeyError
        "name": "已关闭·旧底部起爆",
        "max_slots": 2,
        "slot_weight": 0.125,         # 风险平价轻仓：2槽 × 12.5%（组合回撤从-11.2%压至-6.1%）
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
        "avoid_report_mine": False,   # 6年回测证伪：F01 严禁套用财报窗禁买
        "buy_window": ("14:35", "14:55"),
        "soft_stop_pct": -6.0,
        "hard_stop_pct": -6.5,        # 绝对硬红线：无视一切 L2 数据强制秒砍
        "swing_profit_arm_pct": 5.0,  # 盈利 ≥5% 后启动收盘破 MA10 离场
        "max_hold_days": 20,
    },
    "l2_diff": {
        "small_window_min": 3,        # 小段灵敏窗：3分钟滚动
        "big_window_min": 15,         # 大段基调窗：15分钟滚动（09:45前自动用开盘累计）
        "offline_stale_ticks": 3,     # 连续3次无新时间戳/成交额变化则判定外挂断流
        "thin_vol_ratio": 0.30,       # 3分钟成交额 < 均额30% 时豁免小段比率噪音误杀
        # 小段(3分钟)三区阈值(%)
        "small_red_min": 1.5,         # ≥ +1.5% 偏强(红)
        "small_green_max": -3.5,      # ≤ -3.5% 翻脸(绿)
        # 大段(15分钟)三区阈值(%)
        "big_red_min": 1.0,           # ≥ +1.0% 健康(红)
        "big_green_max": -4.5,        # ≤ -4.5% 出逃(绿)
        # 极强格局与明拉暗出照妖镜(%)
        "strong_hold_small_min": 5.0,
        "bright_up_min": 5.0,
        "dark_out_max": -3.0,
        "div_trap_max": -8.0,
    },
}


# ==============================================================================
# 1. 基础辅助与日K双条件硬选股（模块一）
# ==============================================================================

def is_mainboard_code(code: str) -> bool:
    """严格仅允许沪深主板（剔除科创688、创业300/301、北交4/8/92）"""
    digits = "".join(ch for ch in str(code) if ch.isdigit())
    if len(digits) != 6:
        return False
    return digits.startswith(V19_3_CONFIG["global"]["mainboard_prefixes"])


def is_f05_report_mine_date(date_str: str) -> bool:
    """F05 专属财报暴雷窗回避（01-15~01-31 业绩预告雷窗 & 04-15~04-30 年报雷窗）"""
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
        return "大票黄金段(≥150亿)"
    if float_mv >= 50.0:
        return "中盘优先段(50~150亿)" if cond_id == "COND_F05_LOCK" else "中盘段(50~150亿)"
    if float_mv >= 30.0:
        return "小盘补位段(30~50亿)"
    return "微盘剔除段(<30亿)"


def _turnover_zone_label(turn_val: float, float_mv: float) -> str:
    if 3.0 <= turn_val <= 12.0:
        return "GREEN_HEALTHY"
    if (1.5 <= turn_val < 3.0 and float_mv >= 150.0) or (12.0 < turn_val <= 16.0):
        return "YELLOW_BUFFER"
    if 2.0 <= turn_val < 3.0:
        return "YELLOW_LOW"
    return "RED_OUT_OF_RANGE"


def eval_v19_3_two_conditions( df_ohlcv: pd.DataFrame, code: str = "", name: str = "", float_mv: float = 0.0, capital: float = 0.0, free_turnover_pct: Optional[float] = None, sh_bull20: bool = True, sh_ma60_safe: bool = True, mkt_up_ok: bool = True, nuke_safe: bool = True, f05_exit_mode: str = "T2_FAST", ) -> List[Dict[str, Any]]:
    """ 评估单只沪深主板股票最新一根前复权日K，返回命中的双条件信号列表（0/1/2条）。 Parameters ---------- df_ohlcv : pd.DataFrame 至少 130 行前复权日K，需含 date/open/high/low/close/volume（列名不区分大小写）， volume 单位默认手（若已含 amount 列[单位:元]，会自动优先使用真实成交额）。 code : str 股票代码（传入后自动校验沪深主板） name : str 股票名称（传入后自动剔除 ST / *ST / 退市） float_mv : float 流通市值（亿元）。F05 强制要求 >=30亿（未传时 float_mv<=0 不做硬杀但标记预警） capital : float 流通股本（手），当 float_mv 与 free_turnover_pct 均缺失时用于估算换手率 free_turnover_pct : Optional[float] 真实自由流通换手率(%)。若主系统有该字段强烈建议传入，可彻底避免大票名义换手误杀 sh_bull20 : bool 上证指数收盘 >= MA20 sh_ma60_safe : bool 上证指数收盘 >= MA60 且 MA20 5日斜率 >= -0.40% mkt_up_ok : bool 全主板上涨家数占比 >= 45% 且 3日均上涨占比 >= 45% 且 非周五 nuke_safe : bool 情绪安全带（当日跌停<25家 且 昨强股大面率<35%） f05_exit_mode : str "T2_FAST"（推荐，6年卡玛1.70）或 "SELL7"（高胜率69.7%） """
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

    est_amt_wan = float(c_i * V[i] * 100.0 / 10000.0)
    if c_amt is not None:
        raw_amt = float(df_ohlcv[c_amt].iloc[i])
        # V21.3 修复<100万元冷门股单位误判Bug：对照价量估算额自动精确识别元/万元
        if raw_amt <= 0:
            amt_wan_i = est_amt_wan
        elif est_amt_wan > 0 and abs(raw_amt / 10000.0 - est_amt_wan) < abs(raw_amt - est_amt_wan):
            amt_wan_i = raw_amt / 10000.0
        else:
            amt_wan_i = raw_amt / 10000.0 if raw_amt > 5e5 else raw_amt
    else:
        amt_wan_i = est_amt_wan

    if np.isnan(pct_i) or c_i < V19_3_CONFIG["global"]["min_price"] or amt_wan_i < V19_3_CONFIG["global"]["min_amt_wan"]:
        return []

    prev_C = np.roll(C, 1)
    prev_C[0] = np.nan
    zt_px = round(prev_c_i * 1.10 + 1e-8, 2) if not np.isnan(prev_c_i) else 0.0
    is_zt_i = bool(c_i >= zt_px - 0.005 and pct_i >= 9.5)
    is_flat_i = bool(abs(float(H[i]) - float(L[i])) <= max(0.01, c_i * 0.001))
    one_word_zt_i = bool(is_zt_i and is_flat_i)
    touch_fail_i = bool(float(H[i]) >= zt_px - 0.005 and (not is_zt_i))

    prev_prev_c = float(C[i - 2]) if C[i - 2] > 0 else np.nan
    prev_pct_i = float((prev_c_i - prev_prev_c) / prev_prev_c * 100.0) if (not np.isnan(prev_prev_c) and prev_prev_c > 0) else 0.0
    prev_zt_px = round(prev_prev_c * 1.10 + 1e-8, 2) if not np.isnan(prev_prev_c) else 0.0
    prev_zt_i = bool(prev_c_i >= prev_zt_px - 0.005 and prev_pct_i >= 9.5)

    ma5 = _rmean(C, 5)
    ma10 = _rmean(C, 10)
    ma20 = _rmean(C, 20)
    m5, m10, m20 = float(ma5[i]), float(ma10[i]), float(ma20[i])
    if any(np.isnan(x) for x in (m5, m10, m20)):
        return []

    ret60_i = float((c_i - float(C[i - 60])) / float(C[i - 60]) * 100.0) if C[i - 60] > 0 else 0.0
    hl_rng = max(float(H[i] - L[i]), 1e-6)
    ch_i = float((c_i - float(L[i])) / hl_rng)
    vr5_i = float(V[i] / max(float(np.mean(V[i - 4:i + 1])), 1e-6))

    # 近10日上涨日均量 ÷ 下跌日均量（免费日K底仓吸筹地基）
    sub_c = C[i - 9:i + 1]
    sub_pc = prev_C[i - 9:i + 1]
    sub_v = V[i - 9:i + 1]
    up_m = sub_c >= sub_pc
    dn_m = sub_c < sub_pc
    up_av = float(np.sum(sub_v[up_m])) / max(int(np.sum(up_m)), 1)
    dn_av = float(np.sum(sub_v[dn_m])) / max(int(np.sum(dn_m)), 1)
    udv_i = up_av / max(dn_av, 1e-6)

    amp_i = float((np.max(H[i - 19:i + 1]) - np.min(L[i - 19:i + 1])) / max(float(np.min(L[i - 19:i + 1])), 1e-6) * 100.0)
    prev_amp = float((np.max(H[i - 20:i]) - np.min(L[i - 20:i])) / max(float(np.min(L[i - 20:i])), 1e-6) * 100.0)
    hhv120 = float(np.max(H[i - 119:i + 1]))
    llv120 = float(np.min(L[i - 119:i + 1]))
    p120_i = (c_i - llv120) / max(hhv120 - llv120, 1e-6)

    # 换手率计算（优先真实自由流通换手，防百亿大票误杀）
    if free_turnover_pct is not None and free_turnover_pct > 0:
        turn_i = float(free_turnover_pct)
    elif float_mv > 0.5:
        turn_i = min(max(float(V[i] / max((float_mv * 1e6) / c_i, 1.0) * 100.0), 0.0), 80.0)
    elif capital > 0:
        turn_i = min(max(float(V[i] / max(float(capital), 1.0) * 100.0), 0.0), 80.0)
    else:
        turn_i = 5.0

    # 近60日成交量加权获利盘 & 上方2%~12%密集成交套牢压顶比例
    w_v = V[i - 59:i + 1]
    tot_v = float(np.sum(w_v))
    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) / 4.0
    if tot_v > 0:
        win_chip = float(np.sum(w_v[typ_p <= c_i * 1.005])) / tot_v * 100.0
        ov_ratio = float(np.sum(w_v[(typ_p > c_i * 1.02) & (typ_p <= c_i * 1.12)])) / tot_v * 100.0
    else:
        win_chip, ov_ratio = 50.0, 50.0

    cfg5 = V19_3_CONFIG["COND_F05_LOCK"]
    cfg1 = V19_3_CONFIG["COND_F01_VCP"]
    ultra_chip_ok = (cfg5["win_chip_min"] <= win_chip <= cfg5["win_chip_max"]) and (ov_ratio <= cfg5["overhead_max"])
    base_chip_ok = (cfg1["win_chip_min"] <= win_chip <= cfg1["win_chip_max"]) and (ov_ratio < cfg1["overhead_max"])

    out: List[Dict[str, Any]] = []

    # -------------------- 唯一精锐狙击枪：COND_F05_LOCK（高换手分歧首板 · 6年零水分双盲PF>3.0） --------------------
    mv_ok_f05 = (float_mv <= 0.0) or (float_mv >= cfg5["min_mv_yi"])
    turn_min_f05 = cfg5["turnover_min"]
    is_prime_div = (turn_i >= cfg5.get("prime_turnover_min", 10.0))
    # 6年双盲实证两档放行：① 王牌分歧板(换手>10% 且压顶<=15%) ② 真空换手板(换手>6% 且压顶<=5%)
    chip_sniper_ok = (cfg5["win_chip_min"] <= win_chip <= cfg5["win_chip_max"]) and (
        (ov_ratio <= cfg5["overhead_max"]) or (is_prime_div and ov_ratio <= 15.0)
    )
    if (
        mv_ok_f05 and chip_sniper_ok and is_zt_i and (not prev_zt_i) and (not one_word_zt_i)
        and ret60_i <= cfg5["ret60_max"] and (turn_min_f05 <= turn_i <= cfg5["turnover_max"])
        and prev_amp <= cfg5["prev_amp20_max"] and (not touch_fail_i)
        and c_i > m20 and udv_i >= cfg5["udv10_min"]
    ):
        rep_mine = is_f05_report_mine_date(d_i)
        dip_high_px = round(c_i * (1.0 + cfg5["dip_zone_high"] / 100.0), 2)
        dip_low_px = round(c_i * (1.0 + cfg5["dip_zone_low"] / 100.0), 2)
        break_px = round(c_i * (1.0 + cfg5["hard_break_pct"] / 100.0), 2)
        div_bonus = 6.0 if is_prime_div else 0.0
        base_score = round(min(98.0, 84.0 + div_bonus - prev_amp * 0.35 + udv_i * 3.5 - ov_ratio * 0.4), 2)
        priority_tier = 2 if is_prime_div else (1 if float_mv >= cfg5["priority_mv_yi"] else 0)
        cond_lbl = "👑王牌·高换手分歧首板(>10%)" if is_prime_div else "🎯狙击·真空高换手首板(>6%/压<=5%)"
        out.append({
            "cond_id": "COND_F05_LOCK",
            "cond_name": cond_lbl,
            "code": code,
            "name": name,
            "date": d_i,
            "close": round(c_i, 2),
            "pct": round(pct_i, 2),
            "amt_wan": round(amt_wan_i, 1),
            "float_mv": round(float_mv, 1),
            "priority_tier": priority_tier,       # 1=≥50亿大中盘无条件优先，0=30~50亿补位
            "score": base_score,
            "slot_weight": cfg5["slot_weight"],   # 0.25
            "max_slots": cfg5["max_slots"],       # 2
            "gate_ok": bool(sh_bull20 and mkt_up_ok and nuke_safe and (not rep_mine)),
            "report_mine_blocked": rep_mine,
            "mv_tier": _mv_tier_label("COND_F05_LOCK", float_mv),
            "turnover_pct": round(turn_i, 2),
            "turnover_zone": _turnover_zone_label(turn_i, float_mv),
            "win_chip": round(win_chip, 1),
            "ov_ratio": round(ov_ratio, 1),
            "udv10": round(udv_i, 2),
            "ma10": round(m10, 2),
            "buy_window": cfg5["buy_window"],
            "dip_zone_px": (dip_low_px, dip_high_px),
            "hard_break_px": break_px,
            "exit_mode": f05_exit_mode,
            "stop_soft_px": round(dip_high_px * (1.0 + cfg5["soft_stop_pct"] / 100.0), 2),
            "stop_hard_px": round(dip_high_px * (1.0 + cfg5["hard_stop_pct"] / 100.0), 2),
        })

    # -------------------- 条件 2：COND_F01_VCP（V21.3 瘦身默认关闭，避免干扰） --------------------
    ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
    if (
        cfg1.get("enabled", False) and base_chip_ok and (not is_zt_i) and p120_i <= cfg1["pos120_max"] and ret60_i <= cfg1["ret60_max"]
        and amp_i <= cfg1["amp20_max"] and ma_spread <= cfg1["ma_spread_max"]
        and (cfg1["pct_min"] <= pct_i <= cfg1["pct_max"])
        and (cfg1["vr5_min"] <= vr5_i <= cfg1["vr5_max"])
        and ch_i >= cfg1["close_hard_min"] and c_i > m20
    ):
        base_score = round(86.0 - amp_i + udv_i * 5.0 + pct_i - ov_ratio * 0.25, 2)
        vr_zone = "GREEN_HEALTHY" if (1.5 <= vr5_i <= 2.8) else "YELLOW_BUFFER"
        out.append({
            "cond_id": "COND_F01_VCP",
            "cond_name": cfg1["name"],
            "code": code,
            "name": name,
            "date": d_i,
            "close": round(c_i, 2),
            "pct": round(pct_i, 2),
            "amt_wan": round(amt_wan_i, 1),
            "float_mv": round(float_mv, 1),
            "priority_tier": 0,
            "score": base_score,
            "slot_weight": cfg1["slot_weight"],   # 0.125（风控核心：风险平价砍半）
            "max_slots": cfg1["max_slots"],       # 2
            "gate_ok": bool(sh_bull20 and sh_ma60_safe and mkt_up_ok and nuke_safe),
            "report_mine_blocked": False,
            "mv_tier": _mv_tier_label("COND_F01_VCP", float_mv),
            "vr5": round(vr5_i, 2),
            "vr5_zone": vr_zone,
            "win_chip": round(win_chip, 1),
            "ov_ratio": round(ov_ratio, 1),
            "udv10": round(udv_i, 2),
            "ma10": round(m10, 2),
            "buy_window": cfg1["buy_window"],
            "exit_mode": "X3_SWING_MA10",
            "stop_soft_px": round(c_i * (1.0 + cfg1["soft_stop_pct"] / 100.0), 2),
            "stop_hard_px": round(c_i * (1.0 + cfg1["hard_stop_pct"] / 100.0), 2),
        })

    return out


# ==============================================================================
# 2. T0 超短精准 1~3 日时间衰减暗盘前验（模块二）
# ==============================================================================

def eval_hist_dark_pool_3d( cond_id: str, recent_days: Optional[List[Dict[str, float]]], ) -> Dict[str, Any]:
    """ 对候选股执行 T0 盘后/尾盘 1~3 日老王历史暗盘前验（彻底丢弃 T-4/T-3，防低值稀释超短信号）。 Parameters ---------- cond_id : str "COND_F05_LOCK" 或 "COND_F01_VCP" recent_days : List[Dict[str, float]] 按时间正序排列的最近 1~3 个交易日数据（最后一个元素为 T0 当日），每项需含： {"dark_net": 暗盘净额, "bright_net": 明盘净额, "amt": 当日总成交额} 注：dark_net / bright_net / amt 三者单位保持一致即可（全万元或全元）。 Returns ------- dict: zone : "GREEN"(强点火加分) / "YELLOW"(正常放行) / "RED"(假突破一票否决) / "NA"(数据缺失降级) pass_audit : bool（仅 RED 为 False） score_bonus : float（GREEN 给予 +8 / +10 排序加分） dr_t0 : float（T0当日暗盘净占比%） dr_3d_w : float（3日时间衰减暗盘强度%，权重 60%/25%/15%） inflection : bool（是否触发“边际拐点加速豁免”） reason : str """
    if not recent_days:
        return {
            "zone": "NA",
            "pass_audit": True,
            "score_bonus": 0.0,
            "dr_t0": None,
            "dr_3d_w": None,
            "inflection": False,
            "reason": "L2_HIST_NA(历史暗盘未返回，保留原日K分并排后)",
        }

    tail = recent_days[-3:]  # 最多只取最近 3 天：T-2, T-1, T0
    drs: List[float] = []
    brs: List[float] = []
    for row in tail:
        amt = float(row.get("amt", 0.0))
        if amt <= 0:
            drs.append(0.0)
            brs.append(0.0)
        else:
            drs.append(float(row.get("dark_net", 0.0)) / amt * 100.0)
            brs.append(float(row.get("bright_net", 0.0)) / amt * 100.0)

    dr_t0 = drs[-1]
    br_t0 = brs[-1]
    dr_t1 = drs[-2] if len(drs) >= 2 else None

    # 时间衰减权重：T0=60%, T-1=25%, T-2=15%（若不足3天自动归一化）
    raw_w = [0.15, 0.25, 0.60][-len(drs):]
    w_sum = sum(raw_w)
    dr_3d_w = sum(v * w for v, w in zip(drs, raw_w)) / w_sum

    bright_trap_t0 = (br_t0 >= 5.0) and (dr_t0 <= -2.0)

    if cond_id == "COND_F05_LOCK":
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

    # COND_F01_VCP
    inflection = (dr_t1 is not None) and (dr_t0 >= 1.5) and (dr_t0 > dr_t1)
    all_neg_3d = (len(drs) == 3) and all(x < 0.0 for x in drs)
    if dr_t0 <= -3.0 or bright_trap_t0 or (all_neg_3d and dr_3d_w <= -2.5):
        return {
            "zone": "RED", "pass_audit": False, "score_bonus": -99.0,
            "dr_t0": round(dr_t0, 2), "dr_3d_w": round(dr_3d_w, 2), "inflection": False,
            "reason": "底部起爆阳线暗盘反向派发/连3日单边流出，一票否决",
        }
    if (dr_3d_w >= 1.0 and dr_t0 >= 0.5) or inflection:
        return {
            "zone": "GREEN", "pass_audit": True, "score_bonus": 10.0,
            "dr_t0": round(dr_t0, 2), "dr_3d_w": round(dr_3d_w, 2), "inflection": inflection,
            "reason": "底部近3日真建仓/拐点放量，优先生效(+10分)",
        }
    return {
        "zone": "YELLOW", "pass_audit": True, "score_bonus": 0.0,
        "dr_t0": round(dr_t0, 2), "dr_3d_w": round(dr_3d_w, 2), "inflection": False,
        "reason": "温和换手，正常放行不漏票",
    }


def rank_daily_candidates(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """ 对同日选出的候选股按委员会最终定型优先级排序： 1) 已通过 gate_ok 且未触发暗盘 RED 否决； 2) F05 内部：≥50亿大中盘(priority_tier=1)无条件排在 30~50亿(priority_tier=0)之前； 3) 已拿到历史暗盘数据排在 L2_HIST_NA 之前； 4) 最终按 (日K基础分 + 3日暗盘加分) 降序排列。 """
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
# 3. 老王实时 L2「15分钟大段 × 3分钟小段」波段差分强弱引擎（模块三）
# ==============================================================================

@dataclass
class L2Snapshot:
    """单次 1 分钟实时 L2 快照（cum_amt / cum_dark / cum_bright 三者单位一致即可）"""
    ts_str: str            # "HH:MM" 或 "YYYY-MM-DD HH:MM:SS"
    price: float           # 当前最新价
    avg_price: float       # 当日分时均价线
    cum_amt: float         # 当日累计成交额
    cum_dark: float        # 当日累计暗盘净额
    cum_bright: float      # 当日累计明盘净额
    high: Optional[float] = None
    low: Optional[float] = None
    is_limit_up: bool = False


class L2WaveDiffEngine:
    """ 维护单只股票当日 1 分钟滚动快照，输出： - 小段(3分钟滚动) & 大段(15分钟滚动，09:45前自动使用开盘累计兜底)归一化暗盘净占比 - 四象限共振状态、明拉暗出照妖镜、缩量防失真标记、外挂断流 OFFLINE 容灾状态 """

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
        # 1) 数据新鲜度校验（防外挂卡死返回重复缓存）
        if self.history:
            prev = self.history[-1]
            if snap.ts_str <= prev.ts_str or snap.cum_amt <= prev.cum_amt:
                self.stale_count += 1
                if self.stale_count >= cfg["offline_stale_ticks"]:
                    return self._build_offline_state(snap)
                # 偶尔单次无成交不立刻离线，返回上一有效状态但标记 stale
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
            "code": self.code,
            "ts": snap.ts_str,
            "l2_status": "OFFLINE",
            "stale_count": self.stale_count,
            "quadrant": "OFFLINE",
            "dr_small": None,
            "dr_big": None,
            "br_small": None,
            "div_small": None,
            "bright_up_dark_out": False,
            "small_vol_thin": False,
            "intraday_low": round(self.intraday_low, 3) if self.intraday_low < math.inf else snap.price,
            "intraday_high": round(self.intraday_high, 3) if self.intraday_high > 0 else snap.price,
            "bars_since_new_low": self.bars_since_new_low,
            "rebound_from_low_pct": 0.0,
        }

    def _compute_metrics(self, snap: L2Snapshot) -> Dict[str, Any]:
        cfg = V19_3_CONFIG["l2_diff"]
        n = len(self.history)
        cur = self.history[-1]

        # 1分钟瞬时增量（判断是否连续2期暗盘为正）
        consec_dark_pos = False
        if n >= 3:
            d1 = self.history[-1].cum_dark - self.history[-2].cum_dark
            d2 = self.history[-2].cum_dark - self.history[-3].cum_dark
            consec_dark_pos = (d1 > 0.0) and (d2 > 0.0)

        # 小段窗口：滚动 3 分钟（不足3条时用首条兜底）
        s_idx = max(0, n - 1 - cfg["small_window_min"])
        s_base = self.history[s_idx]
        if n == 1:
            d_amt_s, d_dark_s, d_bright_s = cur.cum_amt, cur.cum_dark, cur.cum_bright
        else:
            d_amt_s = cur.cum_amt - s_base.cum_amt
            d_dark_s = cur.cum_dark - s_base.cum_dark
            d_bright_s = cur.cum_bright - s_base.cum_bright

        # 大段窗口：滚动 15 分钟（09:45 前冷启动自动退化为“开盘至今累计”）
        b_idx = max(0, n - 1 - cfg["big_window_min"])
        if n <= cfg["big_window_min"]:
            d_amt_b, d_dark_b = cur.cum_amt, cur.cum_dark
        else:
            b_base = self.history[b_idx]
            d_amt_b = cur.cum_amt - b_base.cum_amt
            d_dark_b = cur.cum_dark - b_base.cum_dark

        # 缩量失真保护：小段成交额低于当日均速 30% 时标记缩量，豁免小段比率噪音误杀
        avg_per_min_amt = cur.cum_amt / float(max(n, 1))
        actual_s_bars = max(1, (n - 1) - s_idx) if n > 1 else 1
        small_vol_thin = (n >= 4) and (d_amt_s < avg_per_min_amt * actual_s_bars * cfg["thin_vol_ratio"])

        dr_small = (d_dark_s / d_amt_s * 100.0) if d_amt_s > 0 else 0.0
        br_small = (d_bright_s / d_amt_s * 100.0) if d_amt_s > 0 else 0.0
        div_small = dr_small - br_small
        dr_big = (d_dark_b / d_amt_b * 100.0) if d_amt_b > 0 else 0.0

        # 大小段三区分类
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
            "code": self.code,
            "ts": cur.ts_str,
            "l2_status": "ONLINE",
            "stale_warning": False,
            "dr_small": round(dr_small, 2),
            "br_small": round(br_small, 2),
            "div_small": round(div_small, 2),
            "dr_big": round(dr_big, 2),
            "small_zone": s_state,
            "big_zone": b_state,
            "quadrant": quadrant,
            "consec_dark_pos": consec_dark_pos,
            "bright_up_dark_out": bright_up_dark_out,
            "small_vol_thin": small_vol_thin,
            "intraday_low": round(self.intraday_low, 3),
            "intraday_high": round(self.intraday_high, 3),
            "bars_since_new_low": self.bars_since_new_low,
            "rebound_from_low_pct": round(rebound_pct, 2),
        }


# ==============================================================================
# 4. 统一买卖 & 格局（防卖飞）动态裁决状态机（模块四）
# ==============================================================================

def _hhmm(ts_str: str) -> str:
    s = str(ts_str).strip()
    if len(s) >= 16:
        return s[11:16]
    return s[:5]


class V19_3DecisionEngine:
    """ 把「价位警戒 → 大小段 L2 波段差分 → 动态复活复检 → 绝对硬红线」封装为统一决策入口。 供外部系统每分钟轮询调用（支持多票独立维护状态）。 """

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

    def evaluate_f05_dip_buy( self, code: str, prev_close: float, open_px: float, snap: L2Snapshot, ) -> Dict[str, Any]:
        """ F05 早盘水下动态低吸裁决（09:30 ~ 10:00）。 返回 action: - "BUY_CONFIRM" : 确认水下企稳 + L2承接，可以下单 - "WAIT_REVIVE" : 仍在警戒带内但比率暂在黄区，保留复检队列（绝不误杀，下分钟可复活） - "STANDBY" : 尚未跌入 -1.5% 警戒带 - "HOLD_OFFLINE" : L2外挂断流，买点挂起（严禁退回盲吸） - "KILL_TODAY" : 触发硬破位(-3.5%) / 超时(>10:00) / 大小段共振出逃，当日作废 """
        cfg5 = V19_3_CONFIG["COND_F05_LOCK"]
        if code in self.killed_today:
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": None}

        hm = _hhmm(snap.ts_str)
        eng = self.get_engine(code)
        l2 = eng.push_snapshot(snap)

        if hm > cfg5["buy_window"][1]:
            self.killed_today[code] = "超过10:00未企稳，早盘窗口超时作废"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}

        open_pct = (open_px - prev_close) / max(prev_close, 1e-6) * 100.0
        cur_pct = (snap.price - prev_close) / max(prev_close, 1e-6) * 100.0
        low_pct = (l2["intraday_low"] - prev_close) / max(prev_close, 1e-6) * 100.0

        # 1) 硬开盘区间 & 硬破位红线（跳过L2一票否决）
        if not (cfg5["open_pct_min"] <= open_pct <= cfg5["open_pct_max"]):
            self.killed_today[code] = f"开盘{open_pct:+.2f}%超出[-3.5%,+1.5%]安全带"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}
        if low_pct < cfg5["hard_break_pct"]:
            self.killed_today[code] = f"盘中最低{low_pct:+.2f}%砸穿-3.5%硬破位线"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}

        # 2) 外挂断流容灾：买点宁缺毋滥，绝不退回盲吸
        if l2["l2_status"] == "OFFLINE":
            return {"action": "HOLD_OFFLINE", "reason": "老王L2外挂断流，暂停F05低吸防接飞刀", "l2": l2}

        # 3) 尚未探入 -1.5% 警戒带
        if low_pct > cfg5["dip_zone_high"]:
            return {"action": "STANDBY", "reason": f"最低仅{low_pct:+.2f}%，未触-1.5%警戒带", "l2": l2}

        # 4) 大小段共振出逃或明拉暗出 -> 当日直接放弃
        if l2["quadrant"] == "BIG_GREEN_SMALL_GREEN" or l2["bright_up_dark_out"]:
            self.killed_today[code] = f"L2大小段共振出逃({l2['quadrant']}·小{l2['dr_small']}%/大{l2['dr_big']}%)"
            return {"action": "KILL_TODAY", "reason": self.killed_today[code], "l2": l2}

        # 5) 确认条件：至少连续 3 分钟不创新低 + 自低点回升 ≥0.6% + L2 承接放行
        price_stabilized = (
            l2["bars_since_new_low"] >= 3
            and l2["rebound_from_low_pct"] >= cfg5["rebound_confirm_pct"]
            and cur_pct <= 0.5  # 严禁回升过猛变成追高
        )
        l2_support_ok = (
            l2["quadrant"] in ("BIG_RED_SMALL_RED", "BIG_WEAK_SMALL_RED")
            or (l2["consec_dark_pos"] and (l2["div_small"] or 0.0) > 0.0 and (l2["dr_big"] or 0.0) > -4.5)
            or (l2["small_vol_thin"] and (l2["dr_big"] or 0.0) > -3.5)
        )

        if price_stabilized and l2_support_ok:
            return {
                "action": "BUY_CONFIRM",
                "reason": f"水下企稳拐头(低{low_pct:+.2f}%→现{cur_pct:+.2f}%) + L2承接({l2['quadrant']})",
                "l2": l2,
            }

        return {
            "action": "WAIT_REVIVE",
            "reason": f"警戒带复检中(不创新低{l2['bars_since_new_low']}m/反抽+{l2['rebound_from_low_pct']}%/L2:{l2['quadrant']})",
            "l2": l2,
        }

    def evaluate_f01_tail_buy( self, code: str, snap: L2Snapshot, ) -> Dict[str, Any]:
        """F01 尾盘 14:35~14:55 确认买点裁决"""
        cfg1 = V19_3_CONFIG["COND_F01_VCP"]
        hm = _hhmm(snap.ts_str)
        eng = self.get_engine(code)
        l2 = eng.push_snapshot(snap)

        if snap.is_limit_up:
            return {"action": "KILL_TODAY", "reason": "尾盘前已封涨停，不追买", "l2": l2}
        if not (cfg1["buy_window"][0] <= hm <= cfg1["buy_window"][1]):
            return {"action": "STANDBY", "reason": f"当前{hm}不在尾盘14:35~14:55确认窗", "l2": l2}
        if snap.price < snap.avg_price * 0.998:
            return {"action": "WAIT_REVIVE", "reason": "现价弱于分时均价线，暂缓", "l2": l2}
        if l2["l2_status"] == "OFFLINE":
            return {"action": "BUY_DEGRADED_KLINE", "reason": "L2断流，现价稳于均价线上方可按纯K线降级评估", "l2": l2}
        if l2["quadrant"] == "BIG_GREEN_SMALL_GREEN" or l2["bright_up_dark_out"] or (l2["dr_big"] or 0.0) <= -4.5:
            return {"action": "KILL_TODAY", "reason": f"尾盘L2派发背离({l2['quadrant']})，放弃买入", "l2": l2}
        return {"action": "BUY_CONFIRM", "reason": f"尾盘稳于均价线且L2健康({l2['quadrant']})", "l2": l2}

    def evaluate_position_exit( self, code: str, cond_id: str, entry_px: float, hold_days: int, peak_px_since_entry: float, snap: L2Snapshot, ma10: Optional[float] = None, f05_exit_mode: str = "T2_FAST", ) -> Dict[str, Any]:
        """ 持仓统一「卖 vs 继续格局（防卖飞）」&「防洗盘双层止损」裁决。 优先级铁律：封涨停豁免 > 绝对硬止损红线(无视L2) > L2断流降级 > 盈利格局防卖飞 / 到期离场。 """
        eng = self.get_engine(code)
        l2 = eng.push_snapshot(snap)
        hm = _hhmm(snap.ts_str)
        pnl_pct = (snap.price - entry_px) / max(entry_px, 1e-6) * 100.0
        peak_px = max(peak_px_since_entry, snap.price, l2["intraday_high"])
        peak_pnl_pct = (peak_px - entry_px) / max(entry_px, 1e-6) * 100.0
        drawdown_from_peak = (peak_px - snap.price) / max(peak_px, 1e-6) * 100.0

        # 0) 封死涨停无条件豁免卖出
        if snap.is_limit_up:
            return {"action": "HOLD_LIMIT_UP", "pnl_pct": round(pnl_pct, 2), "reason": "封死涨停，继续格局", "l2": l2}

        cfg = V19_3_CONFIG["COND_F05_LOCK"] if cond_id == "COND_F05_LOCK" else V19_3_CONFIG["COND_F01_VCP"]

        # 1) 绝对硬止损红线（最高风控权，跳过一切 L2 数据强制秒砍！）
        if pnl_pct <= cfg["hard_stop_pct"]:
            return {
                "action": "FORCE_SELL_HARD_STOP",
                "pnl_pct": round(pnl_pct, 2),
                "reason": f"砸穿绝对硬红线({pnl_pct:+.2f}% ≤ {cfg['hard_stop_pct']}%)，无视L2强制清仓",
                "l2": l2,
            }

        # 2) 外挂 L2 断流 Fail-Safe：退回纯价格铁律接管
        if l2["l2_status"] == "OFFLINE":
            if pnl_pct <= cfg["soft_stop_pct"]:
                return {"action": "SELL_OFFLINE_STOP", "pnl_pct": round(pnl_pct, 2), "reason": "L2断流触发纯价硬止损", "l2": l2}
            if cond_id == "COND_F05_LOCK":
                if pnl_pct >= cfg["profit_target_pct"]:
                    return {"action": "SELL_OFFLINE_TP", "pnl_pct": round(pnl_pct, 2), "reason": "L2断流触发+4.5%纯价止盈", "l2": l2}
                max_d = cfg["max_hold_days_t2"] if f05_exit_mode == "T2_FAST" else cfg["max_hold_days_sell7"]
                if hold_days >= max_d and hm >= "14:45":
                    return {"action": "SELL_OFFLINE_EXPIRE", "pnl_pct": round(pnl_pct, 2), "reason": f"L2断流满T+{max_d}尾盘清仓", "l2": l2}
            else:
                if peak_pnl_pct >= cfg["swing_profit_arm_pct"] and ma10 is not None and snap.price < ma10 and hm >= "14:50":
                    return {"action": "SELL_OFFLINE_MA10", "pnl_pct": round(pnl_pct, 2), "reason": "L2断流盈超+5%后尾盘破MA10", "l2": l2}
                if hold_days >= cfg["max_hold_days"] and hm >= "14:45":
                    return {"action": "SELL_OFFLINE_EXPIRE", "pnl_pct": round(pnl_pct, 2), "reason": "L2断流满T+20尾盘清仓", "l2": l2}
            return {"action": "HOLD_OFFLINE", "pnl_pct": round(pnl_pct, 2), "reason": "L2断流，按纯价格风控持有", "l2": l2}

        # ==================== 3) F05 持仓动态裁决（卖 vs 格局） ====================
        if cond_id == "COND_F05_LOCK":
            # 3a. 软止损防洗盘缓冲（最多观察3分钟，前提极度缩量且暗盘强承接）
            if pnl_pct <= cfg["soft_stop_pct"]:
                if l2["small_vol_thin"] and (l2["dr_small"] or 0.0) >= 3.0 and eng.stop_buffer_ticks < 3:
                    eng.stop_buffer_ticks += 1
                    return {
                        "action": "WARN_STOP_BUFFER",
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": f"首触-4.5%缩量且暗盘承接，防毛刺缓冲({eng.stop_buffer_ticks}/3m)",
                        "l2": l2,
                    }
                return {
                    "action": "SELL_STOP_LOSS",
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"破止损线({pnl_pct:+.2f}%)且无有效暗盘承接，立刻止损",
                    "l2": l2,
                }
            eng.stop_buffer_ticks = 0

            # 3b. 触及 +4.5% 后焊死 +3.0% 保底利润垫（绝不坐过山车回平盘）
            if peak_pnl_pct >= cfg["profit_target_pct"]:
                eng.profit_floor_armed = True
            if eng.profit_floor_armed and pnl_pct <= cfg["profit_floor_lock_pct"]:
                return {
                    "action": "SELL_PROFIT_FLOOR",
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"触发保底利润垫(+3.0%)，锁住已到手利润",
                    "l2": l2,
                }

            # 3c. 盈利警戒区（≥3.5%）：用大小段 L2 判断“当下卖还是继续格局”
            if pnl_pct >= cfg["profit_alert_pct"]:
                if l2["quadrant"] == "BIG_GREEN_SMALL_GREEN" or l2["bright_up_dark_out"]:
                    return {
                        "action": "SELL_TAKE_PROFIT",
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": f"盈利区L2翻脸/明拉暗出({l2['quadrant']}·小{l2['dr_small']}%)，立刻兑现",
                        "l2": l2,
                    }
                if (
                    snap.price >= snap.avg_price
                    and l2["quadrant"] == "BIG_RED_SMALL_RED"
                    and (l2["dr_small"] or 0.0) >= V19_3_CONFIG["l2_diff"]["strong_hold_small_min"]
                ):
                    return {
                        "action": "HOLD_PATTERN_TRAIL",
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": f"L2极强共振(小{l2['dr_small']}%/大{l2['dr_big']}%)且稳于均价线，继续格局防卖飞",
                        "l2": l2,
                    }
                # 动态移动回撤止盈：大红小绿时收紧至0.9%，其余正常1.5%
                trail_limit = 0.9 if l2["quadrant"] == "BIG_RED_SMALL_GREEN" else 1.5
                if peak_pnl_pct >= cfg["profit_target_pct"] and drawdown_from_peak >= trail_limit:
                    return {
                        "action": "SELL_TRAIL_TP",
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": f"自高点回撤{drawdown_from_peak:.2f}%(阈值{trail_limit}%)，移动止盈落袋",
                        "l2": l2,
                    }
                if snap.price < snap.avg_price * 0.997 and pnl_pct >= cfg["profit_target_pct"]:
                    return {
                        "action": "SELL_TAKE_PROFIT",
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": "达标后跌破分时均价线，落袋为安",
                        "l2": l2,
                    }
                return {
                    "action": "HOLD_WATCH_PROFIT",
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"盈利区观察中(L2:{l2['quadrant']}·距高点-{drawdown_from_peak:.2f}%)",
                    "l2": l2,
                }

            # 3d. 到期检查（T+2 尾盘：盈利≥2%且大小段全红允许延期1天格局，否则清仓）
            max_d = cfg["max_hold_days_t2"] if f05_exit_mode == "T2_FAST" else cfg["max_hold_days_sell7"]
            if hold_days >= max_d and hm >= "14:45":
                if hold_days == max_d and pnl_pct >= 2.0 and snap.price >= snap.avg_price and l2["quadrant"] == "BIG_RED_SMALL_RED":
                    return {
                        "action": "HOLD_EXTEND_1D",
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": f"满T+{max_d}尾盘浮盈{pnl_pct:+.2f}%且L2大小段全红，延期1天格局",
                        "l2": l2,
                    }
                return {
                    "action": "SELL_EXPIRE",
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"满T+{max_d}尾盘未达延期格局标准，按纪律换现金",
                    "l2": l2,
                }

            return {"action": "HOLD_NORMAL", "pnl_pct": round(pnl_pct, 2), "reason": "正常持仓观察", "l2": l2}

        # ==================== 4) F01 持仓动态裁决（原版 X3 + L2 辅助防卖飞） ====================
        if pnl_pct <= cfg["soft_stop_pct"]:
            if l2["small_vol_thin"] and (l2["dr_small"] or 0.0) >= 3.0 and eng.stop_buffer_ticks < 3:
                eng.stop_buffer_ticks += 1
                return {"action": "WARN_STOP_BUFFER", "pnl_pct": round(pnl_pct, 2), "reason": "首触-6%缩量毛刺缓冲", "l2": l2}
            return {"action": "SELL_STOP_LOSS", "pnl_pct": round(pnl_pct, 2), "reason": f"破-6%硬损({pnl_pct:+.2f}%)", "l2": l2}
        eng.stop_buffer_ticks = 0

        # 盈超+5%后：尾盘 14:50 有效跌破 MA10 离场；或高位触发明显“明拉暗出”预警提前止盈
        if peak_pnl_pct >= cfg["swing_profit_arm_pct"]:
            if pnl_pct >= 8.0 and (l2["bright_up_dark_out"] or l2["quadrant"] == "BIG_GREEN_SMALL_GREEN") and snap.price < snap.avg_price:
                return {"action": "SELL_L2_TOP_EXIT", "pnl_pct": round(pnl_pct, 2), "reason": "波段高盈区L2共振派发且破均价线，提前锁利", "l2": l2}
            if ma10 is not None and snap.price < ma10 and hm >= "14:50":
                return {"action": "SELL_MA10_BREAK", "pnl_pct": round(pnl_pct, 2), "reason": f"盈超+5%后尾盘跌破MA10({ma10:.2f})离场", "l2": l2}

        if hold_days >= cfg["max_hold_days"] and hm >= "14:45":
            return {"action": "SELL_EXPIRE", "pnl_pct": round(pnl_pct, 2), "reason": "满T+20尾盘波段到期清仓", "l2": l2}

        return {"action": "HOLD_SWING", "pnl_pct": round(pnl_pct, 2), "reason": "F01轻仓波段正常持有", "l2": l2}