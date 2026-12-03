import math
import numpy as np
import core_v98 as v98
# V15.6 封版主力形态配置（接入四大王牌：低灯启/底→启/突/吸 + 精修箱体倍阳/突破缺口/低位龙头 + 独立蓄势预备池）
V13_PATTERNS = [
    "LOW_QI",
    "DI_TO_QI",
    "KW_RES",
    "BOX_BREAK",
    "GAP_BREAK",
    "DRAGON",
]
V13_PATTERN_CN = {
    "LOW_QI": "👑 低灯启(0~4灯·2~3图)",
    "DI_TO_QI": "🔥 底→启接力(1~5日)",
    "KW_RES": "⚡ 提纯共振(突/吸/攻)",
    "BOX_BREAK": "📦 箱体压紧·倍量出坑",
    "GAP_BREAK": "⚡ 低位突破型跳空缺口",
    "DRAGON": "🚀 低位龙头(强板)",
    "COIL_PREP": "🔭 蓄势预备池(待点火)",
    "SECTOR_CATCHUP": "🔥 老王主线·低位补涨",
    "HIGH_SCORE": "🏆 看板高分留档",
}
V13_MIN_TECH_SCORE = {
    "LOW_QI": 50,
    "DI_TO_QI": 50,
    "KW_RES": 50,
    "BOX_BREAK": 54,
    "GAP_BREAK": 54,
    "DRAGON": 54,
    "COIL_PREP": 46,
    "SECTOR_CATCHUP": 42,
}
# 5大买点与8大卖点配置（供 backtest_v11.py 赛马复验使用）
ENTRY_MODES = [
    "E1_SIG_CLOSE",
    "E2_NEXT_OPEN",
    "E3_GOLD_OPEN",
    "E4_DIP_BUY",
    "E5_BREAK_CONFIRM",
]
ENTRY_MODE_CN = {
    "E1_SIG_CLOSE": "买法A·信号日尾盘买(14:55收稳)",
    "E2_NEXT_OPEN": "买法B·次日竞价开盘买(9:25直接上)",
    "E3_GOLD_OPEN": "买法C·次日黄金开盘买(-0.5%~+2.5%)",
    "E4_DIP_BUY": "买法D·次日绿盘低吸买(回踩-1.5%绿区)",
    "E5_BREAK_CONFIRM": "买法E·次日弱转强突破买(越昨日高点)",
}
EXIT_MODES = [
    "X1_T1_CLOSE",
    "X2_T1_QUICK25",
    "X3_T1_SYM35",
    "X4_T1_KEEP_T2",
    "X5_SPLIT_12D",
    "X6_T2_CLOSE",
    "X7_T2_WIDE_TP",
    "X8_T2_TRAIL",
]
EXIT_MODE_CN = {
    "X1_T1_CLOSE": "卖法1·[1日] T+1收盘全卖(基准)",
    "X2_T1_QUICK25": "卖法2·[1日] 急冲+2.5%快跑/-3.5%止损",
    "X3_T1_SYM35": "卖法3·[1日] 对称+3.5%止盈/-3.5%止损",
    "X4_T1_KEEP_T2": "卖法4·[1~2日] 强承接留T+2/弱承接T+1清",
    "X5_SPLIT_12D": "卖法5·[1~2日] 55分批(+3%卖半·余仓保本)",
    "X6_T2_CLOSE": "卖法6·[2日] T+2收盘全卖(基准)",
    "X7_T2_WIDE_TP": "卖法7·[2日] 宽止盈+6%/紧止损-3.5%",
    "X8_T2_TRAIL": "卖法8·[2日] 保本移动止盈(盈3.5%保本)",
}
# 前向追踪池永久留档门槛
FORWARD_MIN_TOTAL_SCORE = 70
FORWARD_MIN_TECH_SCORE = 54
SLIP_PCT = 0.25


def _sf(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def check_scissor_guard(sh_pct, zz1000_pct):
    """16人委员会宏观择时总闸：权重护盘剪刀差识别（与 watch_dashboard.py 1:1 同步）"""
    if sh_pct is None or zz1000_pct is None:
        return False
    sh_p = _sf(sh_pct, 0.0)
    z_p = _sf(zz1000_pct, 0.0)
    return bool(((sh_p - z_p) >= 1.2 and z_p <= -0.8) or (sh_p >= 0.0 and z_p <= -1.2))


def calc_anomaly_risk_py(s, i):
    """A股主板异动监管红线距离检测（近3日/近10日涨幅，与看板与通达信V2 1:1同步）"""
    C = s["C"]
    c_i = _sf(C[i], 0.0)
    if c_i <= 0:
        return {"level": "none", "g3": 0.0, "g10": 0.0}
    c3 = _sf(C[i - 3], 0.0) if i >= 3 else 0.0
    c10 = _sf(C[i - 10], 0.0) if i >= 10 else 0.0
    g3 = round((c_i / c3 - 1.0) * 100.0, 1) if c3 > 0 else 0.0
    g10 = round((c_i / c10 - 1.0) * 100.0, 1) if c10 > 0 else 0.0
    if g3 >= 23.0 or g10 >= 85.0:
        return {"level": "high", "g3": g3, "g10": g10}
    if g3 >= 18.0 or g10 >= 65.0:
        return {"level": "warn", "g3": g3, "g10": g10}
    return {"level": "none", "g3": g3, "g10": g10}


def classify_dip_fill_quality(sig_close, entry, dip_px, l1, c1):
    """逆向选择质量判别（破解-1.5%排队假象：区分温和可吸 / 秒过难排队 / 逆向飞刀）"""
    if entry <= 0 or sig_close <= 0:
        return "✅温和可吸"
    if l1 <= entry * 0.965 and c1 <= entry * 0.975:
        return "⚠️逆向飞刀"
    if l1 > dip_px * 0.996 and c1 >= sig_close * 1.010:
        return "⚡秒过难排队"
    return "✅温和可吸"
# ==================== 一梯队冠军引擎 1：箱体压紧·倍量出坑（BOX_BREAK） ====================
def eval_box_break(s, i, mv=50.0, is_loss=False, is_low_val=False):
    if mv < 15.0 or mv > 500.0 or i < 25:
        return {"passed": False, "score": 0, "reason": "市值或K线不足"}
    if v98._has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    if c_i < 2.5 or _sf(s["est_amt"][i]) < 100000000.0:
        return {"passed": False, "score": 0, "reason": "成交额不足"}
    if _sf(s["gain60"][i], 99.0) >= 35.0 or _sf(s["pos_250"][i], 99.0) > 65.0 or c_i < _sf(s["ma60"][i], c_i):
        return {"passed": False, "score": 0, "reason": "位置偏高或未站60线"}
    prev_h20 = float(np.max(s["H"][i - 20:i]))
    prev_l20 = float(np.min(s["L"][i - 20:i]))
    if prev_l20 <= 0:
        return {"passed": False, "score": 0, "reason": "箱体异常"}
    box_amp = (prev_h20 - prev_l20) / prev_l20 * 100.0
    glue_prev = _sf(s["ma_glue"][i - 1], 20.0)
    if box_amp > 14.5 or glue_prev > 8.5:
        return {"passed": False, "score": 0, "reason": "箱体不够压紧"}
    pct_i = _sf(s["pct"][i])
    vr5_i = _sf(s["vr5"][i])
    turn_i = _sf(s["turn"][i])
    scr_chk = _sf(s["scr"][i], 30.0)
    # V15.6 显微镜堵漏：硬卡筹峰<=15.0（砍-1.63%分散坑）、换手<=8.5%、涨幅4.2~7.4%（砍>=7.5%暴亏）、避开刚出差词1~2日
    recent_bad2 = False
    if i >= 2:
        for bk in (i - 2, i - 1):
            if bool(s["brk"][bk]) or bool(s["mine_all"][bk]) or bool(s["m_luo"][bk]) or bool(s["r_luo"][bk]):
                recent_bad2 = True
                break
    if recent_bad2 or scr_chk > 15.0:
        return {"passed": False, "score": 0, "reason": "筹峰分散(>15)或刚出差词1~2日"}
    if not (
        c_i > prev_h20 * 1.002 and c_i > o_i and bool(s["vwap_hold"][i])
        and (4.2 <= pct_i <= 7.4) and (2.00 <= vr5_i <= 5.5)
        and (_sf(s["upper_shd"][i], 1.0) < 0.28) and (1.5 <= turn_i <= 8.5)
    ):
        return {"passed": False, "score": 0, "reason": "非V15.6锁筹倍量出坑阳"}
    sc = 0.0
    sc += 11.0 if box_amp <= 10.5 else 8.0
    sc += 7.5 if glue_prev <= 5.5 else 5.0
    sc += 8.0 if (1.8 <= vr5_i <= 3.2) else 5.5
    sc += 7.0 if _sf(s["upper_shd"][i], 0.5) < 0.14 else 4.5
    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 8.0 if scr_v <= 14.0 else (5.5 if scr_v <= 20.0 else 2.5)
    sc += 6.0 if bs_v >= 45.0 else (4.0 if bs_v >= 32.0 else 2.0)
    sc += min(max(_sf(s["alpha_id"][i], 0.0), 0.0), 5.0) * 1.4
    sc += 4.5 if _sf(s["zj_flow"][i]) >= 8.0 else 2.5
    sc += 5.5 if _sf(s["pos_250"][i], 65.0) <= 42.0 else 3.0
    if is_low_val:
        sc += 2.0
    if is_loss:
        sc -= 8.0
    score = int(min(max(round(sc), 0), 65))
    if score < V13_MIN_TECH_SCORE["BOX_BREAK"]:
        return {"passed": False, "score": score, "reason": "技术分不足"}
    stop_line = round(max(prev_h20 * 0.975, l_i * 0.992, c_i * 0.962), 2)
    buy_lo = round(max(stop_line * 1.008, prev_h20), 2)
    buy_hi = round(max(buy_lo * 1.005, c_i * 1.008), 2)
    sell_lo = round(max(buy_hi * 1.035, c_i * 1.038), 2)
    sell_hi = round(max(sell_lo * 1.015, c_i * 1.065), 2)
    return {
        "passed": True, "pool": "BOX_BREAK", "score": score, "hit_word": "箱体倍阳",
        "stop_line": stop_line, "buy_lo": buy_lo, "buy_hi": buy_hi, "sell_lo": sell_lo, "sell_hi": sell_hi,
        "reason": f"20日振幅压至{box_amp:.1f}%后{vr5_i:.1f}倍量破箱顶",
    }
# ==================== 一梯队王牌引擎 2：低位突破型跳空缺口（GAP_BREAK） ====================
def eval_gap_break(s, i, mv=50.0, is_loss=False, is_low_val=False):
    if mv < 15.0 or mv > 500.0 or i < 62:
        return {"passed": False, "score": 0, "reason": "市值或K线不足"}
    if v98._has_common_fatal_risk(s, i) or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    h_i = _sf(s["H"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    h_prev = _sf(s["H"][i - 1], c_i)
    if c_i < 2.5 or h_i <= l_i + 1e-4 or _sf(s["est_amt"][i]) < 120000000.0:
        return {"passed": False, "score": 0, "reason": "一字板或成交额不足"}
    if _sf(s["gain60"][i], 99.0) >= 35.0 or _sf(s["pos_250"][i], 99.0) > 65.0:
        return {"passed": False, "score": 0, "reason": "非低位首跳缺口"}
    if not (l_i > h_prev * 1.003 and _sf(s["open_pct"][i]) >= 2.0):
        return {"passed": False, "score": 0, "reason": "无有效未补跳空缺口"}
    prev_h60 = float(np.max(s["H"][i - 60:i]))
    vr5_i = _sf(s["vr5"][i])
    turn_i = _sf(s["turn"][i])
    if not (
        c_i >= prev_h60 * 0.995 and bool(s["vwap_hold"][i])
        and c_i >= o_i * 0.992 and (_sf(s["upper_shd"][i], 1.0) < 0.30)
        and (vr5_i >= 1.35) and (1.5 <= turn_i <= 18.0)
    ):
        return {"passed": False, "score": 0, "reason": "未突破60日平台或承接弱"}
    gap_pct = (l_i - h_prev) / max(h_prev, 0.01) * 100.0
    sc = 0.0
    sc += 11.0 if c_i > prev_h60 * 1.005 else 8.0
    sc += 7.0 if gap_pct >= 1.5 else 5.0
    sc += 8.0 if _sf(s["gain60"][i], 35.0) < 20.0 else 5.0
    sc += 6.0 if _sf(s["pos_250"][i], 65.0) <= 45.0 else 3.5
    sc += 7.5 if vr5_i >= 1.8 else 5.0
    sc += 5.5 if int(s["lights"][i]) >= 5 else 3.0
    scr_v = _sf(s["scr"][i], 30.0)
    sc += 6.5 if scr_v <= 18.0 else 3.5
    sc += min(max(_sf(s["alpha_id"][i], 0.0), 0.0), 6.0) * 1.5
    if is_low_val:
        sc += 2.0
    if is_loss:
        sc -= 8.0
    score = int(min(max(round(sc), 0), 65))
    if score < V13_MIN_TECH_SCORE["GAP_BREAK"]:
        return {"passed": False, "score": score, "reason": "技术分不足"}
    stop_line = round(max(h_prev * 0.995, c_i * 0.960), 2)
    buy_lo = round(max(stop_line * 1.008, l_i), 2)
    buy_hi = round(max(buy_lo * 1.005, c_i * 1.01), 2)
    sell_lo = round(max(buy_hi * 1.035, c_i * 1.04), 2)
    sell_hi = round(max(sell_lo * 1.015, c_i * 1.07), 2)
    return {
        "passed": True, "pool": "GAP_BREAK", "score": score, "hit_word": "突破缺口",
        "is_zt_gap": bool(s["zt"][i]), "stop_line": stop_line,
        "buy_lo": buy_lo, "buy_hi": buy_hi, "sell_lo": sell_lo, "sell_hi": sell_hi,
        "reason": f"跳空+{gap_pct:.1f}%越60日平台未回补",
    }
# ==================== 独立蓄势预备池（COIL_PREP · 单列观察，不进精选） ====================
def eval_coil_prep(s, i, mv=50.0, is_loss=False, is_low_val=False):
    if mv < 15.0 or mv > 500.0 or i < 25 or is_loss:
        return {"passed": False, "score": 0, "reason": "非15-500亿盈利主板"}
    if v98._has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    if c_i < 2.5 or _sf(s["est_amt"][i]) < 60000000.0:
        return {"passed": False, "score": 0, "reason": "低价或流动性不足6000万"}
    if _sf(s["gain60"][i], 99.0) >= 28.0 or _sf(s["pos_250"][i], 99.0) > 55.0:
        return {"passed": False, "score": 0, "reason": "非中低位蓄势区"}
    prev_h20 = float(np.max(s["H"][i - 20:i]))
    prev_l20 = float(np.min(s["L"][i - 20:i]))
    if prev_l20 <= 0 or prev_h20 <= prev_l20:
        return {"passed": False, "score": 0, "reason": "箱体异常"}
    box_amp = (prev_h20 - prev_l20) / prev_l20 * 100.0
    glue_i = _sf(s["ma_glue"][i], 20.0)
    if box_amp > 14.5 or glue_i > 8.5:
        return {"passed": False, "score": 0, "reason": "箱体不够压紧或均线发散"}
    pct_i = _sf(s["pct"][i])
    if c_i < prev_l20 * 1.003 or c_i > prev_h20 * 1.005 or not (-2.5 <= pct_i <= 3.5):
        return {"passed": False, "score": 0, "reason": "不在箱体内静默蓄势范围"}
    ln = int(s["lights"][i])
    vcp_ok = bool(s["vcp_coil"][i]) or (_sf(s["vcr"][i], 1.0) <= 0.78)
    zj_i = _sf(s["zj_flow"][i], -5.0)
    bs_i = _sf(s["bot_support"][i], 0.0)
    kw_hit = bool(
        s["m_tu"][i] or s["m_gong"][i] or s["m_tui"][i] or s["m_xi"][i]
        or s["zj_tu"][i] or s["zj_gong"][i] or s["zj_tui"][i] or s["zj_xi"][i]
    )
    if not ((ln >= 5) or vcp_ok or (zj_i > 0.0 and bs_i >= 40.0) or kw_hit):
        return {"passed": False, "score": 0, "reason": "缺乏多灯/VCP/资金承接苗头"}
    scr_v = _sf(s["scr"][i], 30.0)
    sc = 0.0
    sc += 12.0 if box_amp <= 10.5 else (9.0 if box_amp <= 12.5 else 6.0)
    sc += 9.0 if glue_i <= 5.0 else (6.5 if glue_i <= 6.8 else 4.0)
    sc += 9.0 if ln >= 6 else (6.5 if ln == 5 else (4.0 if ln == 4 else 2.0))
    sc += 9.0 if scr_v <= 14.0 else (6.5 if scr_v <= 20.0 else 3.0)
    sc += 8.0 if bs_i >= 48.0 else (5.5 if bs_i >= 36.0 else 2.5)
    sc += 7.0 if bool(s["vcp_coil"][i]) else (5.0 if vcp_ok else 2.0)
    sc += 6.0 if zj_i >= 5.0 else (3.5 if zj_i > 0.0 else 1.0)
    if _sf(s["down_res15"][i], 0.0) >= 0.3:
        sc += 3.0
    if is_low_val:
        sc += 2.0
    score = int(min(max(round(sc), 0), 65))
    if score < V13_MIN_TECH_SCORE["COIL_PREP"]:
        return {"passed": False, "score": score, "reason": "蓄势分不足46"}
    trigger_px = round(prev_h20 * 1.002, 2)
    box_floor = round(prev_l20 * 0.992, 2)
    return {
        "passed": True, "pool": "COIL_PREP", "score": score, "hit_word": "箱体蓄势",
        "trigger_price": trigger_px, "box_floor": box_floor, "box_amp": round(box_amp, 1),
        "stop_line": box_floor, "buy_lo": round(prev_h20, 2), "buy_hi": trigger_px,
        "sell_lo": round(trigger_px * 1.035, 2), "sell_hi": round(trigger_px * 1.060, 2),
        "reason": f"20日振幅压紧{box_amp:.1f}%·粘合{glue_i:.1f}%·{ln}灯蓄势｜站稳{trigger_px:.2f}点火/破{box_floor:.2f}淘汰",
    }
# ==================== V14.2 五阶段生命周期回溯标注引擎（筑底 → 箱启/缺启 → 突/攻 → 二波 → 高潮） ====================
def eval_second_wave(s, i, mv=50.0, is_loss=False):
    """
    阶段4·二次突击（二波）：
    1) 近 4~15 个交易日内出现过首波强点火（真涨停 或 放量中大阳>=5%+量比>=1.35）
    2) 首波之后至昨日经历至少 1 天缩量洗盘/调整，且全程守住 10 日线或首波启动阳低点
    3) 今日再放量>=1.35倍阳线（涨幅>=3.2%、非一字板、站分时均价、上影<30%、主力资金流>0）创近5日收盘新高
    """
    if i < 20 or mv < 15.0 or mv > 500.0 or is_loss:
        return False
    if v98._has_common_fatal_risk(s, i) or s["sys_crash"][i]:
        return False
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    h_i = _sf(s["H"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    if h_i <= l_i + 1e-4 or _sf(s["est_amt"][i]) < 100000000.0:
        return False
    # 查找 [i-15 .. i-3] 内的首波强启动日
    k_wave1 = -1
    for k in range(i - 3, max(0, i - 16) - 1, -1):
        if bool(s["zt"][k]) or (_sf(s["pct"][k]) >= 5.0 and _sf(s["vr5"][k]) >= 1.35 and bool(s["vwap_hold"][k])):
            k_wave1 = k
            break
    if k_wave1 < 0:
        return False
    # 洗盘段 [k_wave1+1 .. i-1]：必须有过回调且守住首波启动低点或10日线，且有缩量
    seg_l = float(np.min(s["L"][k_wave1 + 1:i]))
    wave1_low = _sf(s["L"][k_wave1], c_i)
    ma10_prev = _sf(s["ma10"][i - 1], wave1_low)
    has_pull = any((s["C"][k] < s["O"][k]) or (_sf(s["pct"][k]) <= 0.3) for k in range(k_wave1 + 1, i))
    v_w1 = max(_sf(s["V"][k_wave1], 1.0), 1.0)
    has_shrink = float(np.min(s["V"][k_wave1 + 1:i])) <= v_w1 * 0.80
    if not (has_pull and has_shrink and (seg_l >= wave1_low * 0.985 or seg_l >= ma10_prev * 0.985)):
        return False
    prev_c5 = float(np.max(s["C"][i - 5:i]))
    v_prev = max(_sf(s["V"][i - 1], 1.0), 1.0)
    vol_exp = _sf(s["est_vol"][i]) / v_prev
    return bool(
        c_i > o_i and c_i > prev_c5 * 1.002 and bool(s["vwap_hold"][i])
        and (_sf(s["pct"][i]) >= 3.2) and (vol_exp >= 1.35 or _sf(s["vr5"][i]) >= 1.35)
        and (_sf(s["upper_shd"][i], 1.0) < 0.30) and (_sf(s["zj_flow"][i], -1.0) > 0.0)
    )
def eval_climax_bar(s, i):
    """
    阶段5·情绪高潮（高潮 · K线上方橘红警示）：
    近10日已明显拉升(>=15%) 或 近3日连涨(>=12%)，且当日出现偏离5日线过热(>=7.5%或dev5>=2.2)
    叠加放巨量加速(vr5>=2.2 或 换手>=14% 或 连板加速)——提示空仓严禁追高、持仓按卖法8紧盯移动锁利
    """
    if i < 12:
        return False
    c_i = _sf(s["C"][i])
    c10 = _sf(s["C"][i - 10], c_i)
    c3 = _sf(s["C"][i - 3], c_i)
    ma5_i = _sf(s["ma5"][i], c_i)
    if c10 <= 0 or c3 <= 0 or ma5_i <= 0:
        return False
    gain10 = (c_i / c10 - 1.0) * 100.0
    gain3 = (c_i / c3 - 1.0) * 100.0
    bias5 = (c_i / ma5_i - 1.0) * 100.0
    dev5_i = _sf(s["dev5"][i], 0.0)
    vr5_i = _sf(s["vr5"][i], 0.0)
    turn_i = _sf(s["turn"][i], 0.0)
    is_hot_push = (bias5 >= 7.5 or dev5_i >= 2.2) and (_sf(s["pct"][i]) >= 4.5 or bool(s["zt"][i]))
    is_vol_climax = (vr5_i >= 2.2) or (turn_i >= 14.0) or (int(s["zt_cnt5"][i]) >= 2 and bool(s["zt"][i]))
    return bool((gain10 >= 15.0 or gain3 >= 12.0) and is_hot_push and is_vol_climax)
def compute_lifecycle_marks(s, mv=50.0, is_loss=False, is_low_val=False, window=75):
    """
    严格因果回溯最近 window(75) 根 K 线，输出 V14.2 五阶段精准图面节点（自带冷却去重防刷屏）：
    - 筑底（淡青 #38bdf8 · K线下方，冷却5日）
    - 箱启 / 缺启（亮金 #facc15 · K线下方，冷却3日）
    - 二波（洋红 #f472b6 · K线下方，冷却4日）
    - 高潮（橘红 #fb923c · K线上方，冷却3日）
    """
    n = s["n"]
    w = min(window, n)
    st = n - w
    L, H = s["L"], s["H"]
    c1_extra = []
    c4_extra = {}
    last_coil = -99
    last_box = -99
    last_gap = -99
    last_w2 = -99
    last_climax = -99
    latest_stage = ""
    for k in range(st, n):
        idx_k = k - st
        if k < 25:
            continue
        # 1) 优先判定二次突击（二波），避免与箱启在同一根K线重叠糊字
        hit_low_mark = False
        if (k - last_w2) >= 5 and eval_second_wave(s, k, mv=mv, is_loss=is_loss):
            last_w2 = k
            hit_low_mark = True
            c1_extra.append([idx_k, v98.clean_num(L[k] * 0.976), "二波", "#f472b6", "low"])
            c4_extra[idx_k] = {"value": 5.6, "lbl": "二波", "itemStyle": {"color": "#f472b6"}}
            if k == n - 1:
                latest_stage = "二波"
        # 2) 真启动：箱启 / 缺启
        if not hit_low_mark:
            r_box = eval_box_break(s, k, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
            r_gap = eval_gap_break(s, k, mv=mv, is_loss=is_loss, is_low_val=is_low_val) if k >= 62 else {"passed": False}
            if r_box.get("passed") and (k - last_box) >= 4:
                last_box = k
                hit_low_mark = True
                c1_extra.append([idx_k, v98.clean_num(L[k] * 0.978), "箱启", "#facc15", "low"])
                c4_extra[idx_k] = {"value": 5.8, "lbl": "箱启", "itemStyle": {"color": "#facc15"}}
                if k >= n - 2:
                    latest_stage = "箱启"
            elif r_gap.get("passed") and (k - last_gap) >= 4:
                last_gap = k
                hit_low_mark = True
                c1_extra.append([idx_k, v98.clean_num(L[k] * 0.978), "缺启", "#fbbf24", "low"])
                c4_extra[idx_k] = {"value": 5.8, "lbl": "缺启", "itemStyle": {"color": "#fbbf24"}}
                if k >= n - 2:
                    latest_stage = "缺启"
        # 3) 真筑底（严格绑定 eval_coil_prep，12日冷却且刚启动5日内不标，图面清爽）
        if (not hit_low_mark) and (k - last_coil) >= 12 and (k - last_box) >= 5 and (k - last_gap) >= 5:
            r_prep = eval_coil_prep(s, k, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
            if r_prep.get("passed"):
                last_coil = k
                c1_extra.append([idx_k, v98.clean_num(L[k] * 0.980), "筑底", "#38bdf8", "low"])
                if idx_k not in c4_extra:
                    c4_extra[idx_k] = {"value": 2.8, "lbl": "筑底", "itemStyle": {"color": "#38bdf8"}}
                if k == n - 1 and not latest_stage:
                    latest_stage = "筑底"
        # 4) 情绪高潮（高潮 · K线上方橘红警示）
        if (k - last_climax) >= 4 and eval_climax_bar(s, k):
            last_climax = k
            c1_extra.append([idx_k, v98.clean_num(H[k] * 1.022), "高潮", "#fb923c", "high"])
            if k == n - 1:
                latest_stage = "高潮"
    return {"c1_extra": c1_extra, "c4_extra": c4_extra, "latest_stage": latest_stage}
def attach_lifecycle_marks_to_chart(chart_data, s, mv=50.0, is_loss=False, is_low_val=False):
    """将 V14.2 五阶段生命周期标注无冲突注入四联图数据，并返回最新阶段名"""
    if not isinstance(chart_data, dict) or not s:
        return ""
    lc = compute_lifecycle_marks(s, mv=mv, is_loss=is_loss, is_low_val=is_low_val, window=len(chart_data.get("dates") or []) or 75)
    c1_marks = list(chart_data.get("c1_marks") or [])
    c1_marks.extend(lc["c1_extra"])
    chart_data["c1_marks"] = c1_marks
    c4_pos = list(chart_data.get("c4_pos") or [])
    for idx_k, bar_obj in lc["c4_extra"].items():
        if 0 <= idx_k < len(c4_pos):
            old_v = float((c4_pos[idx_k] or {}).get("value") or 0)
            if float(bar_obj["value"]) >= old_v:
                c4_pos[idx_k] = bar_obj
    chart_data["c4_pos"] = c4_pos
    return lc["latest_stage"]
def evaluate_all_v13_patterns(s, i, mv=50.0, is_loss=False, is_low_val=False, market_breadth=None):
    """并行评估 V14.2 全部 4 大精锐主战形态（互不吞票，供回测赛马与前向追踪池共用）"""
    hits = []
    if mv < 15.0 or mv > 500.0:
        return hits
    c_i = _sf(s["C"][i])
    # 1) 一梯队·箱体倍阳
    r_bb = eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
    if r_bb.get("passed"):
        r_bb["is_zt_sig"] = False
        r_bb["next_open_entry"] = False
        hits.append(r_bb)
    # 2) 一梯队·低位突破缺口
    r_gb = eval_gap_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
    if r_gb.get("passed"):
        r_gb["is_zt_sig"] = bool(r_gb.get("is_zt_gap", False))
        r_gb["next_open_entry"] = bool(r_gb.get("is_zt_gap", False))
        hits.append(r_gb)
    # 3) 二梯队·低位龙头
    r_d = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth)
    if r_d.get("passed"):
        z = v98.calc_four_color_zones(s, i, "DRAGON", "阻力", is_live_intraday=False, is_quasi_dragon=bool(r_d.get("is_quasi_dragon")))
        hits.append({
            "pool": "DRAGON", "score": int(r_d["score"]), "hit_word": r_d.get("hit_word", "强板"),
            "stop_line": float(z["stop_line"]), "buy_lo": float(z["buy_lo"]), "buy_hi": float(z["buy_hi"]),
            "sell_lo": float(z["sell_lo"]), "sell_hi": float(z["sell_hi"]),
            "is_zt_sig": bool(s["zt"][i]), "next_open_entry": True, "reason": "低位强板多图共振",
        })
    # 4) V15.6 核心四大王牌共振（👑LOW_QI / 🔥DI_TO_QI / 🔵突 / 🟡吸）
    r_k = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth, mv=mv)
    if r_k.get("passed"):
        seen_p = set()
        for sub_h in (r_k.get("all_hits") or [r_k]):
            p_k = sub_h["pool"]
            if p_k in seen_p:
                continue
            seen_p.add(p_k)
            z = v98.calc_four_color_zones(s, i, p_k, "阻力", is_live_intraday=False, hit_word=sub_h.get("hit_word", ""))
            hits.append({
                "pool": p_k, "score": int(sub_h["score"]), "v156_score": float(sub_h.get("v156_score", 0.0)),
                "hit_word": sub_h.get("hit_word", "共振"),
                "stop_line": float(z["stop_line"]), "buy_lo": float(z["buy_lo"]), "buy_hi": float(z["buy_hi"]),
                "sell_lo": float(z["sell_lo"]), "sell_hi": float(z["sell_hi"]),
                "is_zt_sig": bool(s["zt"][i]), "next_open_entry": False,
                "reason": f"{sub_h.get('hit_cnt', 2)}图共振[{sub_h.get('hit_word', '')}]·评{sub_h.get('v156_score', 0):.0f}",
            })
    return hits
def _unpack_bar_ohlc(bar):
    if len(bar) >= 5:
        return float(bar[1]), float(bar[2]), float(bar[3]), float(bar[4])
    return float(bar[0]), float(bar[1]), float(bar[2]), float(bar[3])


def _settle_sell8_from_bars(entry, o1, h1, l1, c1, b2, fee_pct=0.20):
    o2, h2, l2, c2 = _unpack_bar_ohlc(b2)
    sl35 = round(entry * 0.965, 2)
    be02 = round(entry * 1.002, 2)
    tp35 = round(entry * 1.035, 2)
    tp50 = round(entry * 1.050, 2)
    tp60 = round(entry * 1.060, 2)
    def _r(px):
        return round((px / entry - 1.0) * 100.0 - fee_pct, 2)
    if l1 <= sl35:
        return _r(min(o1, sl35)), "买后T1止损-3.5%"
    arm = (h1 >= tp35) and (c1 >= entry * 1.01)
    fl = be02 if arm else sl35
    if l2 <= fl:
        return _r(min(o2, fl)), ("买后T2保本走" if arm else "买后T2止损-3.5%")
    if h2 >= tp60:
        return _r(max(o2, tp50 if c2 < tp50 else c2)), "买后T2锁+5%大肉"
    return _r(c2), "买后T2尾盘闭环"


def simulate_v156_dip_trade(sig_close, bars_after, fee_pct=0.20, slip_pct=SLIP_PCT):
    """
    V15.7 实盘温和绿盘低吸(-1.5%, 开盘-3.0%~+1.0%) 全维度打假结算器（兼容4元组与5元组K线）：
    同步输出：理论卖6 / 理论卖8 / 实盘扣滑点卖8(ret_x8_real) / 防卖飞双仓(ret_anti_fly) / 成交质量(fill_quality)
    """
    if sig_close <= 0 or not bars_after:
        return None
    o1, h1, l1, c1 = _unpack_bar_ohlc(bars_after[0])
    if o1 <= 0:
        return None
    op1 = (o1 / sig_close - 1.0) * 100.0
    dip15 = round(sig_close * 0.985, 2)
    if op1 < -3.0 or op1 > 1.0 or l1 > dip15:
        return {
            "filled": False, "entry": None, "entry_real": None,
            "ret_x6": None, "ret_x8": None, "ret_x8_real": None, "ret_anti_fly": None,
            "fill_quality": "放弃" if (op1 < -3.0 or op1 > 1.0) else "踏空",
            "tag": f"未成交(开{op1:+.1f}%)",
        }
    entry = min(o1, dip15)
    entry_real = min(h1, round(entry * (1.0 + max(float(slip_pct), 0.0) / 100.0), 2))
    fill_quality = classify_dip_fill_quality(sig_close, entry, dip15, l1, c1)
    if len(bars_after) < 3:
        cur_r = round((c1 / entry - 1.0) * 100.0 - fee_pct, 2)
        cur_real = round((c1 / entry_real - 1.0) * 100.0 - fee_pct, 2)
        return {
            "filled": True, "entry": round(entry, 2), "entry_real": round(entry_real, 2),
            "ret_x6": cur_r, "ret_x8": cur_r, "ret_x8_real": cur_real, "ret_anti_fly": cur_real,
            "fill_quality": fill_quality, "tag": f"T+1低吸({entry:.2f})·{fill_quality}",
        }
    o2, h2, l2, c2 = _unpack_bar_ohlc(bars_after[1])
    o3, h3, l3, c3 = _unpack_bar_ohlc(bars_after[2])
    def _r(px, base=entry):
        return round((px / base - 1.0) * 100.0 - fee_pct, 2)
    sl35 = round(entry * 0.965, 2)
    be02 = round(entry * 1.002, 2)
    tp25 = round(entry * 1.025, 2)
    tp60 = round(entry * 1.060, 2)
    # 方案A：卖6（55分批：+2.5%卖半，余半次日保本，冲+6%或T+2清）
    if l2 <= sl35:
        rx6 = _r(min(o2, sl35))
    elif h2 >= tp25:
        ra = _r(max(o2, tp25))
        rb = _r(min(o3, be02)) if l3 <= be02 else (_r(max(o3, tp60)) if h3 >= tp60 else _r(c3))
        rx6 = round(0.5 * ra + 0.5 * rb, 2)
    else:
        if l3 <= sl35:
            rx6 = _r(min(o3, sl35))
        elif h3 >= tp25:
            ra = _r(max(o3, tp25))
            rb = _r(max(o3, tp60)) if h3 >= tp60 else _r(c3)
            rx6 = round(0.5 * ra + 0.5 * rb, 2)
        else:
            rx6 = _r(c3)
    # 方案B：卖8（理论 & 实盘扣滑点）
    rx8, tag8 = _settle_sell8_from_bars(entry, o2, h2, l2, c2, bars_after[2], fee_pct=fee_pct)
    rx8_real, _ = _settle_sell8_from_bars(entry_real, o2, h2, l2, c2, bars_after[2], fee_pct=fee_pct)
    # 方案F：昨涨停防卖飞双仓（基于实盘扣滑点入场价 entry_real）
    t1_is_zt = (c1 > 0 and (c2 / c1 - 1.0) >= 0.095 and abs(c2 - h2) <= max(0.015, c2 * 0.002))
    if t1_is_zt:
        t2_is_zt = (c2 > 0 and (c3 / c2 - 1.0) >= 0.095 and abs(c3 - h3) <= max(0.015, c3 * 0.002))
        if o3 < c2 * 0.995:
            r_af = _r(o3, entry_real)
        else:
            half1_px = max(o3, c2 * 1.030) if h3 >= c2 * 1.030 else c3
            if t2_is_zt and len(bars_after) >= 4:
                o4, h4, l4, c4 = _unpack_bar_ohlc(bars_after[3])
                half2_px = c4 if l4 >= c3 * 0.998 else min(o4, c3 * 0.998)
            elif t2_is_zt or l3 >= c2 * 0.998:
                half2_px = c3
            else:
                half2_px = min(o3, c2 * 0.998)
            r_af = round(0.5 * _r(half1_px, entry_real) + 0.5 * _r(half2_px, entry_real), 2)
    else:
        r_af = rx8_real
    return {
        "filled": True,
        "entry": round(entry, 2),
        "entry_real": round(entry_real, 2),
        "ret_x6": rx6,
        "ret_x8": rx8,
        "ret_x8_real": rx8_real,
        "ret_anti_fly": r_af,
        "fill_quality": fill_quality,
        "tag": f"{tag8}·{fill_quality}",
    }


# ==================== 1~2日买点/卖点矩阵模拟器 & 3日确定性尺子 ====================
def resolve_entry_price(entry_mode, s, i, is_zt_sig=False):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]
    if entry_mode == "E1_SIG_CLOSE":
        if is_zt_sig or bool(s["zt"][i]):
            return None, 0.0
        px = float(C[i])
        return (i, px) if px > 0 else (None, 0.0)
    if i + 1 >= n:
        return None, 0.0
    o1, h1, l1, c1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1]), float(C[i + 1])
    zt1 = float(zt_p[i + 1])
    opct1 = float(open_pct[i + 1])
    c0 = float(C[i])
    h0 = float(H[i])
    if o1 <= 0 or (zt1 > 0 and l1 >= zt1 - 1e-4):
        return None, 0.0
    if entry_mode == "E2_NEXT_OPEN":
        if (zt1 > 0 and o1 >= zt1 - 1e-4) or opct1 > 6.0 or opct1 < -4.0:
            return None, 0.0
        return i + 1, o1
    if entry_mode == "E3_GOLD_OPEN":
        return (i + 1, o1) if (-0.5 <= opct1 <= 2.5) else (None, 0.0)
    if entry_mode == "E4_DIP_BUY":
        target_dip = round(c0 * 0.985, 2)
        if opct1 < -3.0 or opct1 > 1.0:
            return None, 0.0
        return (i + 1, min(o1, target_dip)) if l1 <= target_dip else (None, 0.0)
    if entry_mode == "E5_BREAK_CONFIRM":
        trigger_px = round(h0 * 1.002, 2)
        if opct1 < -2.5 or opct1 > 3.5 or (zt1 > 0 and trigger_px >= zt1 - 1e-4):
            return None, 0.0
        return (i + 1, max(o1, trigger_px)) if h1 >= trigger_px else (None, 0.0)
    return None, 0.0
def check_t1_strong_support(entry, o1, h1, l1, c1, zt1, ma5_1):
    if (zt1 > 0) and (c1 >= zt1 - 1e-4) and (abs(c1 - h1) < 1e-4):
        return True
    pnl_pct = (c1 / entry - 1.0) * 100.0
    amp = max(h1 - l1, 0.001)
    close_pos = (c1 - l1) / amp
    upper_shd = (h1 - max(o1, c1)) / amp
    above_ma5 = (ma5_1 <= 0) or (c1 >= ma5_1)
    return bool(pnl_pct >= 1.5 and close_pos >= 0.60 and upper_shd < 0.30 and above_ma5)
def simulate_all_exits_12d(entry, s, buy_bar, fee_pct=0.20):
    n = s["n"]
    k1 = buy_bar + 1
    k2 = buy_bar + 2
    if k2 >= n or entry <= 0:
        return None
    o1, h1, l1, c1 = float(s["O"][k1]), float(s["H"][k1]), float(s["L"][k1]), float(s["C"][k1])
    o2, h2, l2, c2 = float(s["O"][k2]), float(s["H"][k2]), float(s["L"][k2]), float(s["C"][k2])
    zt1 = float(s["zt_price"][k1])
    ma5_1 = _sf(s["ma5"][k1], 0.0)
    def _ret(px):
        return round((px / entry - 1.0) * 100.0 - fee_pct, 2)
    stop35 = round(entry * 0.965, 2)
    tp25 = round(entry * 1.025, 2)
    tp30 = round(entry * 1.030, 2)
    tp35 = round(entry * 1.035, 2)
    tp50 = round(entry * 1.050, 2)
    tp60 = round(entry * 1.060, 2)
    tp70 = round(entry * 1.070, 2)
    be_px = round(entry * 1.002, 2)
    hit_stop1 = (l1 <= stop35)
    stop1_px = min(o1, stop35)
    strong_t1 = (not hit_stop1) and check_t1_strong_support(entry, o1, h1, l1, c1, zt1, ma5_1)
    x1 = _ret(c1)
    x2 = _ret(stop1_px) if hit_stop1 else (_ret(max(o1, tp25)) if h1 >= tp25 else _ret(c1))
    x3 = _ret(stop1_px) if hit_stop1 else (_ret(max(o1, tp35)) if h1 >= tp35 else _ret(c1))
    if hit_stop1:
        x4 = _ret(stop1_px)
    elif not strong_t1:
        x4 = _ret(c1)
    else:
        x4 = _ret(min(o2, be_px)) if l2 <= be_px else (_ret(max(o2, tp60)) if h2 >= tp60 else _ret(c2))
    if hit_stop1:
        x5 = _ret(stop1_px)
    elif h1 >= tp30:
        r_half1 = _ret(max(o1, tp30))
        r_half2 = _ret(min(o2, be_px)) if l2 <= be_px else (_ret(max(o2, tp70)) if h2 >= tp70 else _ret(c2))
        x5 = round(0.5 * r_half1 + 0.5 * r_half2, 2)
    elif strong_t1:
        x5 = _ret(min(o2, be_px)) if l2 <= be_px else (_ret(max(o2, tp60)) if h2 >= tp60 else _ret(c2))
    else:
        x5 = _ret(c1)
    x6 = _ret(c2)
    if hit_stop1:
        x7 = _ret(stop1_px)
    elif h1 >= tp60:
        x7 = _ret(max(o1, tp60))
    elif l2 <= stop35:
        x7 = _ret(min(o2, stop35))
    elif h2 >= tp60:
        x7 = _ret(max(o2, tp60))
    else:
        x7 = _ret(c2)
    if hit_stop1:
        x8 = _ret(stop1_px)
    else:
        armed_be = (h1 >= tp35) and (c1 >= entry * 1.01)
        floor2 = be_px if armed_be else stop35
        if l2 <= floor2:
            x8 = _ret(min(o2, floor2))
        elif h2 >= tp60:
            x8 = _ret(max(o2, tp50 if c2 < tp50 else c2))
        else:
            x8 = _ret(c2)
    return {
        "X1_T1_CLOSE": x1, "X2_T1_QUICK25": x2, "X3_T1_SYM35": x3, "X4_T1_KEEP_T2": x4,
        "X5_SPLIT_12D": x5, "X6_T2_CLOSE": x6, "X7_T2_WIDE_TP": x7, "X8_T2_TRAIL": x8,
        "max_1d": round((h1 / entry - 1.0) * 100.0 - fee_pct, 2),
        "max_2d": round((max(h1, h2) / entry - 1.0) * 100.0 - fee_pct, 2),
        "min_2d": round((min(l1, l2) / entry - 1.0) * 100.0, 2),
        "strong_t1": strong_t1,
    }
def calc_ret_metrics(rets, max_arr=None, min_arr=None):
    cnt = len(rets)
    if cnt == 0:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "pl": 0.0, "pop25": 0.0, "pit35": 0.0, "max_loss": 0.0}
    arr = np.array(rets, dtype=float)
    wins, losses = arr[arr > 0], arr[arr <= 0]
    aw = float(np.mean(wins)) if len(wins) else 0.0
    al = float(np.mean(np.abs(losses))) if len(losses) else 0.0
    pl = round(aw / al, 2) if al > 1e-6 else (9.99 if aw > 0 else 0.0)
    pop25 = round(float(np.mean(np.array(max_arr, dtype=float) >= 2.5)) * 100.0, 1) if max_arr is not None and len(max_arr) else 0.0
    pit35 = round(float(np.mean(np.array(min_arr, dtype=float) <= -3.5)) * 100.0, 1) if min_arr is not None and len(min_arr) else 0.0
    return {
        "cnt": cnt, "win": round(float(np.mean(arr > 0)) * 100.0, 1),
        "avg": round(float(np.mean(arr)), 2), "pl": pl,
        "pop25": pop25, "pit35": pit35, "max_loss": round(float(np.min(arr)), 2),
    }
def simulate_3d_certainty(entry, stop_eff, sell_eff, bars_3d, fee_pct=0.20):
    if entry <= 0 or len(bars_3d) < 3:
        return None
    o1, h1, l1, c1 = bars_3d[0]
    o2, h2, l2, c2 = bars_3d[1]
    o3, h3, l3, c3 = bars_3d[2]
    max_3d = (max(h1, h2, h3) / entry - 1.0) * 100.0 - fee_pct
    min_3d = (min(l1, l2, l3) / entry - 1.0) * 100.0
    ret_t1 = (c1 / entry - 1.0) * 100.0 - fee_pct
    ret_t2 = (c2 / entry - 1.0) * 100.0 - fee_pct
    ret_t3 = (c3 / entry - 1.0) * 100.0 - fee_pct
    exit_px, exit_tag, hit_stop, hit_tp = c3, "T+3尾盘清", False, False
    for day_idx, (od, hd, ld, cd) in enumerate(bars_3d, start=1):
        if stop_eff > 0 and ld <= stop_eff:
            exit_px, exit_tag, hit_stop = min(od, stop_eff), f"T+{day_idx}红止损", True
            break
        if sell_eff > 0 and hd >= sell_eff:
            exit_px, exit_tag, hit_tp = max(od, sell_eff), f"T+{day_idx}橙卖落袋", True
            break
    return {
        "max_3d": round(max_3d, 2), "min_3d": round(min_3d, 2),
        "ret_t1": round(ret_t1, 2), "ret_t2": round(ret_t2, 2), "ret_t3": round(ret_t3, 2),
        "ret_rule_3d": round((exit_px / entry - 1.0) * 100.0 - fee_pct, 2),
        "exit_tag": exit_tag, "hit_stop": hit_stop, "hit_tp": hit_tp,
    }
def calc_3d_metrics(trades):
    cnt = len(trades)
    if cnt == 0:
        return {
            "cnt": 0, "pop25": 0.0, "pop40": 0.0, "pit35": 0.0, "stop_rate": 0.0,
            "win_3d": 0.0, "avg_3d": 0.0, "pl_ratio": 0.0,
            "avg_t1": 0.0, "avg_t2": 0.0, "avg_t3": 0.0,
            "max_loss": 0.0, "max_consec_loss": 0, "best_day": "样本不足",
        }
    mx = np.array([t["max_3d"] for t in trades], dtype=float)
    mn = np.array([t["min_3d"] for t in trades], dtype=float)
    rl = np.array([t["ret_rule_3d"] for t in trades], dtype=float)
    r1 = np.array([t["ret_t1"] for t in trades], dtype=float)
    r2 = np.array([t["ret_t2"] for t in trades], dtype=float)
    r3 = np.array([t["ret_t3"] for t in trades], dtype=float)
    st_arr = np.array([1.0 if t.get("hit_stop") else 0.0 for t in trades], dtype=float)
    wins, losses = rl[rl > 0], rl[rl <= 0]
    avg_w = float(np.mean(wins)) if len(wins) else 0.0
    avg_l = float(np.mean(np.abs(losses))) if len(losses) else 0.0
    pl = round(avg_w / avg_l, 2) if avg_l > 1e-6 else (9.99 if avg_w > 0 else 0.0)
    ordered = sorted(trades, key=lambda x: (x["date"], x["code"]))
    max_cl = cur_cl = 0
    for t in ordered:
        if t["ret_rule_3d"] <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0
    avg1, avg2, avg3, avgrl = float(np.mean(r1)), float(np.mean(r2)), float(np.mean(r3)), float(np.mean(rl))
    best_day = max([("四色3日纪律", avgrl), ("T+1收盘", avg1), ("T+2收盘", avg2), ("T+3收盘", avg3)], key=lambda x: x[1])[0]
    return {
        "cnt": cnt, "pop25": round(float(np.mean(mx >= 2.5)) * 100.0, 1),
        "pop40": round(float(np.mean(mx >= 4.0)) * 100.0, 1),
        "pit35": round(float(np.mean(mn <= -3.5)) * 100.0, 1),
        "stop_rate": round(float(np.mean(st_arr)) * 100.0, 1),
        "win_3d": round(float(np.mean(rl > 0)) * 100.0, 1),
        "avg_3d": round(avgrl, 2), "pl_ratio": pl,
        "avg_t1": round(avg1, 2), "avg_t2": round(avg2, 2), "avg_t3": round(avg3, 2),
        "max_loss": round(float(np.min(rl)), 2), "max_consec_loss": int(max_cl), "best_day": best_day,
    }