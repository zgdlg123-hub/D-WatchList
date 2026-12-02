import math
import numpy as np
import core_v98 as v98

# V14.0 全形态赛马统一配置（沪深主板 15~500亿 10%涨跌幅；保留 BIG_CAP_START 兼容历史账本）
V13_PATTERNS = [
    "DRAGON",
    "KW_RES",
    "BOX_BREAK",
    "GAP_BREAK",
    "STRONG_DIP",
    "ZT_REBOUND",
]

V13_PATTERN_CN = {
    "DRAGON": "🚀 低位龙头(强板)",
    "KW_RES": "⚡ 关键词共振(右侧)",
    "BOX_BREAK": "📦 箱体压紧·倍量出坑",
    "GAP_BREAK": "⚡ 低位突破型跳空缺口",
    "STRONG_DIP": "🧲 强趋势·5日线缩量承接",
    "ZT_REBOUND": "🔄 涨停基因·右侧反包",
    "BIG_CAP_START": "🏛️ 主线容量中军(已证伪)",
    "SECTOR_CATCHUP": "🔥 老王主线·低位补涨",
    "HIGH_SCORE": "🏆 看板高分留档",
}

V13_MIN_TECH_SCORE = {
    "DRAGON": 46,
    "KW_RES": 38,
    "ZT_REBOUND": 46,
    "BOX_BREAK": 46,
    "GAP_BREAK": 46,
    "STRONG_DIP": 46,
    "BIG_CAP_START": 46,
    "SECTOR_CATCHUP": 42,
}

# 5大买点全枚举（严格遵循A股 T+1 交割规则）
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

# 8大卖点与1日/2日持仓周期全枚举（含核心「T+1承接留与不留」战法）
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

# 专家定稿统一入池与分层标准（前向追踪池永不删除，按此分档归因）
FORWARD_MIN_TOTAL_SCORE = 70
FORWARD_MIN_TECH_SCORE = 54


def _sf(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def eval_zt_rebound(s, i, mv=50.0, is_loss=False, is_low_val=False):
    """形态：涨停基因·右侧确认反包"""
    if mv < 15.0 or mv > 500.0 or i < 12:
        return {"passed": False, "score": 0, "reason": "市值或K线不足"}
    if v98._has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    if c_i < 2.5 or _sf(s["est_amt"][i]) < 100000000.0 or _sf(s["gain60"][i], 99.0) >= 45.0:
        return {"passed": False, "score": 0, "reason": "流动性或位置不符"}
    if c_i < _sf(s["ma20"][i], c_i):
        return {"passed": False, "score": 0, "reason": "未站稳20日线"}

    k_zt = -1
    for k in range(i - 2, max(0, i - 6) - 1, -1):
        if bool(s["zt"][k]):
            k_zt = k
            break
    if k_zt < 0:
        return {"passed": False, "score": 0, "reason": "近2-5日无真涨停基因"}

    pull_l = float(np.min(s["L"][k_zt + 1:i]))
    pull_has_dip = any((s["C"][k] < s["O"][k]) or (_sf(s["pct"][k]) <= 0.5) for k in range(k_zt + 1, i))
    zt_mid = (_sf(s["O"][k_zt]) + _sf(s["C"][k_zt])) * 0.5
    ma5_prev = _sf(s["ma5"][i - 1], zt_mid)
    hold_support = (pull_l >= zt_mid * 0.99) or (pull_l >= ma5_prev * 0.985)
    v_zt = max(_sf(s["V"][k_zt], 1.0), 1.0)
    v_prev = max(_sf(s["V"][i - 1], 1.0), 1.0)
    shrink_pull = (v_prev <= v_zt * 0.88) or (float(np.min(s["V"][k_zt + 1:i])) <= v_zt * 0.78)
    if not (pull_has_dip and hold_support and shrink_pull):
        return {"passed": False, "score": 0, "reason": "洗盘未缩量或跌破涨停中位"}

    h_prev = _sf(s["H"][i - 1], c_i)
    pct_i = _sf(s["pct"][i])
    vol_exp = _sf(s["est_vol"][i]) / v_prev
    if not (
        c_i > o_i and c_i > h_prev and bool(s["vwap_hold"][i])
        and (2.2 <= pct_i <= 8.5) and (vol_exp >= 1.15)
        and (_sf(s["upper_shd"][i], 1.0) < 0.30) and (_sf(s["zj_flow"][i], -1.0) > 0.0)
        and (1.5 <= _sf(s["turn"][i], 0.0) <= 18.0)
    ):
        return {"passed": False, "score": 0, "reason": "今日未完成放量反包右侧确认"}

    days_gap = i - k_zt
    sc = 0.0
    sc += 11.0 if days_gap <= 3 else 8.5
    sc += 7.0 if pull_l >= zt_mid else 4.5
    sc += 8.0 if vol_exp >= 1.45 else 5.5
    sc += 7.0 if _sf(s["upper_shd"][i], 0.5) < 0.15 else 4.5
    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 7.5 if scr_v <= 16.0 else (5.0 if scr_v <= 22.0 else 2.5)
    sc += 5.5 if bs_v >= 42.0 else (3.5 if bs_v >= 30.0 else 1.5)
    sc += min(max(_sf(s["alpha_id"][i], 0.0), 0.0), 5.0) * 1.4
    sc += 5.0 if _sf(s["zj_flow"][i]) >= 10.0 else 3.0
    sc += 6.0 if _sf(s["gain60"][i], 45.0) < 25.0 else 3.5
    if is_low_val:
        sc += 2.0
    if is_loss:
        sc -= 8.0
    score = int(min(max(round(sc), 0), 65))
    if score < V13_MIN_TECH_SCORE["ZT_REBOUND"]:
        return {"passed": False, "score": score, "reason": "技术分不足"}

    stop_line = round(max(min(pull_l, l_i) * 0.992, c_i * 0.962), 2)
    buy_lo = round(max(stop_line * 1.008, min(h_prev, c_i * 0.99)), 2)
    buy_hi = round(max(buy_lo * 1.005, c_i * 1.008), 2)
    sell_lo = round(max(buy_hi * 1.035, c_i * 1.04), 2)
    sell_hi = round(max(sell_lo * 1.015, c_i * 1.065), 2)
    return {
        "passed": True,
        "pool": "ZT_REBOUND",
        "score": score,
        "hit_word": "右反包",
        "stop_line": stop_line,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": sell_lo,
        "sell_hi": sell_hi,
        "reason": f"涨停后第{days_gap}日放量反包越前高",
    }


def eval_box_break(s, i, mv=50.0, is_loss=False, is_low_val=False):
    """形态：箱体极度压缩·倍量出坑阳"""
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
    if not (
        c_i > prev_h20 * 1.002 and c_i > o_i and bool(s["vwap_hold"][i])
        and (3.8 <= pct_i <= 7.8) and (1.65 <= vr5_i <= 4.2)
        and (_sf(s["upper_shd"][i], 1.0) < 0.28) and (1.5 <= turn_i <= 16.0)
    ):
        return {"passed": False, "score": 0, "reason": "非首根倍量出坑阳"}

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
        "passed": True,
        "pool": "BOX_BREAK",
        "score": score,
        "hit_word": "箱体倍阳",
        "stop_line": stop_line,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": sell_lo,
        "sell_hi": sell_hi,
        "reason": f"20日振幅压至{box_amp:.1f}%后{vr5_i:.1f}倍量破箱顶",
    }


def eval_gap_break(s, i, mv=50.0, is_loss=False, is_low_val=False):
    """形态：低位突破型跳空缺口"""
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
        "passed": True,
        "pool": "GAP_BREAK",
        "score": score,
        "hit_word": "突破缺口",
        "is_zt_gap": bool(s["zt"][i]),
        "stop_line": stop_line,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": sell_lo,
        "sell_hi": sell_hi,
        "reason": f"跳空+{gap_pct:.1f}%越60日平台未回补",
    }


def eval_strong_dip(s, i, mv=50.0, is_loss=False, is_low_val=False):
    """
    形态：强趋势·5日线缩量承接低吸（专测超短回踩强承接）
    条件：
    1) 15~500亿主板，无硬排雷，成交额>=1亿，60日涨幅<45%，严格多头排列(MA5>MA10>MA20>MA60)
    2) 近8日内有过强势放量拉升（涨停或涨幅>=5%且量比>=1.3）
    3) 今日缩量回踩贴5日线（L <= MA5*1.012，C >= MA10*0.995），较昨日缩量<=0.85，收盘显承接（站均价或收在上半部）
    """
    if mv < 15.0 or mv > 500.0 or i < 20:
        return {"passed": False, "score": 0, "reason": "市值或K线不足"}
    if v98._has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    h_i = _sf(s["H"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    if c_i < 2.5 or _sf(s["est_amt"][i]) < 100000000.0 or _sf(s["gain60"][i], 99.0) >= 45.0:
        return {"passed": False, "score": 0, "reason": "成交额或涨幅不符"}

    ma5_i = _sf(s["ma5"][i])
    ma10_i = _sf(s["ma10"][i])
    ma20_i = _sf(s["ma20"][i])
    ma60_i = _sf(s["ma60"][i])
    if not (ma5_i > ma10_i > ma20_i > ma60_i and c_i >= ma10_i * 0.995):
        return {"passed": False, "score": 0, "reason": "非严格多头排列"}

    has_surge = False
    for k in range(max(0, i - 8), i):
        if bool(s["zt"][k]) or (_sf(s["pct"][k]) >= 5.0 and _sf(s["vr5"][k]) >= 1.3):
            has_surge = True
            break
    if not has_surge:
        return {"passed": False, "score": 0, "reason": "近8日无强攻基因"}

    v_prev = max(_sf(s["V"][i - 1], 1.0), 1.0)
    vol_ratio_prev = _sf(s["est_vol"][i]) / v_prev
    pct_i = _sf(s["pct"][i])
    hr_i = _sf(s["hold_rate"][i], 0.0)
    amp_d = max(h_i - l_i, 0.001)
    lower_shd = (min(o_i, c_i) - l_i) / amp_d
    if not (
        l_i <= ma5_i * 1.012 and vol_ratio_prev <= 0.85
        and (-2.5 <= pct_i <= 2.2) and (1.5 <= _sf(s["turn"][i], 0.0) <= 14.0)
        and (bool(s["vwap_hold"][i]) or hr_i >= 0.55 or lower_shd >= 0.35)
        and (_sf(s["upper_shd"][i], 1.0) < 0.32) and (_sf(s["zj_flow"][i], -1.0) > 2.0)
    ):
        return {"passed": False, "score": 0, "reason": "非缩量回踩强承接形态"}

    sc = 0.0
    sc += 11.0 if vol_ratio_prev <= 0.68 else 8.0
    sc += 9.0 if (bool(s["vwap_hold"][i]) and hr_i >= 0.60) else 6.0
    sc += 7.5 if c_i >= ma5_i * 0.995 else 4.5
    sc += 7.0 if lower_shd >= 0.32 else 4.0
    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 7.5 if scr_v <= 16.0 else (5.0 if scr_v <= 22.0 else 2.0)
    sc += 6.0 if bs_v >= 42.0 else (3.5 if bs_v >= 30.0 else 1.5)
    sc += 6.0 if _sf(s["zj_flow"][i]) >= 10.0 else 3.5
    sc += 5.5 if _sf(s["gain60"][i], 45.0) < 28.0 else 3.0
    sc += min(max(_sf(s["down_res15"][i], 0.0), 0.0), 2.0) * 1.8
    if is_low_val:
        sc += 2.0
    if is_loss:
        sc -= 8.0
    score = int(min(max(round(sc), 0), 65))
    if score < V13_MIN_TECH_SCORE["STRONG_DIP"]:
        return {"passed": False, "score": score, "reason": "技术分不足"}

    stop_line = round(max(min(l_i * 0.992, ma10_i * 0.99), c_i * 0.962), 2)
    buy_lo = round(max(stop_line * 1.008, l_i), 2)
    buy_hi = round(max(buy_lo * 1.005, c_i * 1.008), 2)
    sell_lo = round(max(buy_hi * 1.032, c_i * 1.038), 2)
    sell_hi = round(max(sell_lo * 1.015, c_i * 1.065), 2)
    return {
        "passed": True,
        "pool": "STRONG_DIP",
        "score": score,
        "hit_word": "5线承接",
        "stop_line": stop_line,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": sell_lo,
        "sell_hi": sell_hi,
        "reason": f"多头缩量({vol_ratio_prev:.2f})贴5线强承接",
    }


def eval_big_cap_start(s, i, mv=50.0, is_loss=False, is_low_val=False):
    """保留兼容函数（已证伪，默认不启用）"""
    return {"passed": False, "score": 0, "reason": "大盘中军已证伪停用"}


def evaluate_all_v13_patterns(s, i, mv=50.0, is_loss=False, is_low_val=False, market_breadth=None):
    """并行评估全部 6 大 15~500亿 主板超短形态（互不吞票，公平赛马）"""
    hits = []
    if mv < 15.0 or mv > 500.0:
        return hits
    c_i = _sf(s["C"][i])

    # 1) 低位龙头
    r_d = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth)
    if r_d.get("passed"):
        z = v98.calc_four_color_zones(s, i, "DRAGON", "阻力", is_live_intraday=False, is_quasi_dragon=bool(r_d.get("is_quasi_dragon")))
        hits.append({
            "pool": "DRAGON",
            "score": int(r_d["score"]),
            "hit_word": r_d.get("hit_word", "强板"),
            "stop_line": float(z["stop_line"]),
            "buy_lo": float(z["buy_lo"]),
            "buy_hi": float(z["buy_hi"]),
            "sell_lo": float(z["sell_lo"]),
            "sell_hi": float(z["sell_hi"]),
            "is_zt_sig": bool(s["zt"][i]),
            "next_open_entry": True,
            "reason": "低位强板多图共振",
        })

    # 2) 关键词共振 KW_RES
    r_k = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth)
    if r_k.get("passed") and r_k.get("pool") == "KW_RES":
        z = v98.calc_four_color_zones(s, i, "KW_RES", "阻力", is_live_intraday=False)
        hits.append({
            "pool": "KW_RES",
            "score": int(r_k["score"]),
            "hit_word": r_k.get("hit_word", "共振"),
            "stop_line": float(z["stop_line"]),
            "buy_lo": float(z["buy_lo"]),
            "buy_hi": float(z["buy_hi"]),
            "sell_lo": max(float(z["sell_lo"]), round(c_i * 1.03, 2)),
            "sell_hi": float(z["sell_hi"]),
            "is_zt_sig": bool(s["zt"][i]),
            "next_open_entry": False,
            "reason": f"{r_k.get('hit_cnt', 2)}图同字[{r_k.get('hit_word', '')}]",
        })

    # 3) 箱体倍阳
    r_bb = eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
    if r_bb.get("passed"):
        r_bb["is_zt_sig"] = False
        r_bb["next_open_entry"] = False
        hits.append(r_bb)

    # 4) 低位突破缺口
    r_gb = eval_gap_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
    if r_gb.get("passed"):
        r_gb["is_zt_sig"] = bool(r_gb.get("is_zt_gap", False))
        r_gb["next_open_entry"] = bool(r_gb.get("is_zt_gap", False))
        hits.append(r_gb)

    # 5) 强趋势5日线缩量承接
    r_sd = eval_strong_dip(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
    if r_sd.get("passed"):
        r_sd["is_zt_sig"] = False
        r_sd["next_open_entry"] = False
        hits.append(r_sd)

    # 6) 涨停基因右侧反包
    r_zr = eval_zt_rebound(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
    if r_zr.get("passed"):
        r_zr["is_zt_sig"] = False
        r_zr["next_open_entry"] = False
        hits.append(r_zr)

    return hits


def resolve_entry_price(entry_mode, s, i, is_zt_sig=False):
    """
    严格模拟 5 种实盘买点（返回 (buy_bar_idx, entry_price) 或 (None, 0.0) 表示买不到/不满足挂单条件）
    严格遵循 A 股真实成交：一字涨停板买不到，信号日已涨停则 E1 尾盘买不到。
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]

    if entry_mode == "E1_SIG_CLOSE":
        if is_zt_sig or bool(s["zt"][i]):
            return None, 0.0
        px = float(C[i])
        return (i, px) if px > 0 else (None, 0.0)

    # 以下买法均在次日 i+1 成交，买入后最早卖出日为 i+2（严格 T+1）
    if i + 1 >= n:
        return None, 0.0
    o1, h1, l1, c1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1]), float(C[i + 1])
    zt1 = float(zt_p[i + 1])
    opct1 = float(open_pct[i + 1])
    c0 = float(C[i])
    h0 = float(H[i])

    # 一字板封死买不到
    if o1 <= 0 or (zt1 > 0 and l1 >= zt1 - 1e-4):
        return None, 0.0

    if entry_mode == "E2_NEXT_OPEN":
        if (zt1 > 0 and o1 >= zt1 - 1e-4) or opct1 > 6.0 or opct1 < -4.0:
            return None, 0.0
        return i + 1, o1

    if entry_mode == "E3_GOLD_OPEN":
        if -0.5 <= opct1 <= 2.5:
            return i + 1, o1
        return None, 0.0

    if entry_mode == "E4_DIP_BUY":
        # 次日开盘不能核按（>=-3.5%），盘中回踩至昨收 -1.5% 绿买区挂单成交
        target_dip = round(c0 * 0.985, 2)
        if opct1 < -3.5 or opct1 > 3.5:
            return None, 0.0
        if l1 <= target_dip:
            return i + 1, min(o1, target_dip)
        return None, 0.0

    if entry_mode == "E5_BREAK_CONFIRM":
        # 次日开盘在 -2.5% ~ +3.5%，盘中放量突破信号日最高价 H[i] 确认承接再买
        trigger_px = round(h0 * 1.002, 2)
        if opct1 < -2.5 or opct1 > 3.5:
            return None, 0.0
        if zt1 > 0 and trigger_px >= zt1 - 1e-4:
            return None, 0.0
        if h1 >= trigger_px:
            return i + 1, max(o1, trigger_px)
        return None, 0.0

    return None, 0.0


def check_t1_strong_support(entry, o1, h1, l1, c1, zt1, ma5_1):
    """
    核心「留还是不留」T+1 尾盘强承接客观量化标准：
    1) 封死涨停板 -> 必留
    2) 否则必须同时满足：T+1 收盘浮盈 >= +1.5% + 收盘站稳当日振幅上 60%（等效站稳分时均价）
       + 上影线 < 30%（无长上影抛压）+ 站稳 5 日均线
    """
    is_zt = (zt1 > 0) and (c1 >= zt1 - 1e-4) and (abs(c1 - h1) < 1e-4)
    if is_zt:
        return True
    pnl_pct = (c1 / entry - 1.0) * 100.0
    amp = max(h1 - l1, 0.001)
    close_pos = (c1 - l1) / amp
    upper_shd = (h1 - max(o1, c1)) / amp
    above_ma5 = (ma5_1 <= 0) or (c1 >= ma5_1)
    return bool(pnl_pct >= 1.5 and close_pos >= 0.60 and upper_shd < 0.30 and above_ma5)


def simulate_all_exits_12d(entry, s, buy_bar, fee_pct=0.20):
    """
    针对单笔真实入场 (buy_bar, entry)，一次并行算出全部 8 种卖法（1日/2日/留强去弱/55分批/移动止盈）
    的精确扣费收益。保守原则：同日同时触红线与橙区一律先算止损，绝不美化。
    """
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

    # X1: 1日·T+1收盘全卖
    x1 = _ret(c1)

    # X2: 1日·急冲+2.5%快跑 / -3.5%止损 / T+1尾盘清
    if hit_stop1:
        x2 = _ret(stop1_px)
    elif h1 >= tp25:
        x2 = _ret(max(o1, tp25))
    else:
        x2 = _ret(c1)

    # X3: 1日·对称±3.5%短跑 / T+1尾盘清
    if hit_stop1:
        x3 = _ret(stop1_px)
    elif h1 >= tp35:
        x3 = _ret(max(o1, tp35))
    else:
        x3 = _ret(c1)

    # X4: 1~2日·核心「强承接留T+2 / 弱承接T+1清」
    if hit_stop1:
        x4 = _ret(stop1_px)
    elif not strong_t1:
        x4 = _ret(c1)
    else:
        # 留到 T+2：底线抬至保本位，冲+6%落袋，否则T+2收盘清
        if l2 <= be_px:
            x4 = _ret(min(o2, be_px))
        elif h2 >= tp60:
            x4 = _ret(max(o2, tp60))
        else:
            x4 = _ret(c2)

    # X5: 1~2日·55分批（T+1冲+3%卖半·余仓保本留T+2）
    if hit_stop1:
        x5 = _ret(stop1_px)
    elif h1 >= tp30:
        r_half1 = _ret(max(o1, tp30))
        if l2 <= be_px:
            r_half2 = _ret(min(o2, be_px))
        elif h2 >= tp70:
            r_half2 = _ret(max(o2, tp70))
        else:
            r_half2 = _ret(c2)
        x5 = round(0.5 * r_half1 + 0.5 * r_half2, 2)
    elif strong_t1:
        if l2 <= be_px:
            x5 = _ret(min(o2, be_px))
        elif h2 >= tp60:
            x5 = _ret(max(o2, tp60))
        else:
            x5 = _ret(c2)
    else:
        x5 = _ret(c1)

    # X6: 2日·T+2收盘全卖
    x6 = _ret(c2)

    # X7: 2日·宽止盈+6% / 紧止损-3.5% / T+2尾盘清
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

    # X8: 2日·保本移动止盈（盈3.5%且收>1%锁保本；冲+6%锁+5%移动保护）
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
        "X1_T1_CLOSE": x1,
        "X2_T1_QUICK25": x2,
        "X3_T1_SYM35": x3,
        "X4_T1_KEEP_T2": x4,
        "X5_SPLIT_12D": x5,
        "X6_T2_CLOSE": x6,
        "X7_T2_WIDE_TP": x7,
        "X8_T2_TRAIL": x8,
        "max_1d": round((h1 / entry - 1.0) * 100.0 - fee_pct, 2),
        "max_2d": round((max(h1, h2) / entry - 1.0) * 100.0 - fee_pct, 2),
        "min_2d": round((min(l1, l2) / entry - 1.0) * 100.0, 2),
        "strong_t1": strong_t1,
    }


def calc_ret_metrics(rets, max_arr=None, min_arr=None):
    """通用扣费收益统计（样本数、胜率、均益、盈亏比、给肉率、深坑率）"""
    cnt = len(rets)
    if cnt == 0:
        return {
            "cnt": 0, "win": 0.0, "avg": 0.0, "pl": 0.0,
            "pop25": 0.0, "pit35": 0.0, "max_loss": 0.0,
        }
    arr = np.array(rets, dtype=float)
    wins = arr[arr > 0]
    losses = arr[arr <= 0]
    aw = float(np.mean(wins)) if len(wins) else 0.0
    al = float(np.mean(np.abs(losses))) if len(losses) else 0.0
    pl = round(aw / al, 2) if al > 1e-6 else (9.99 if aw > 0 else 0.0)
    pop25 = round(float(np.mean(np.array(max_arr, dtype=float) >= 2.5)) * 100.0, 1) if max_arr is not None and len(max_arr) else 0.0
    pit35 = round(float(np.mean(np.array(min_arr, dtype=float) <= -3.5)) * 100.0, 1) if min_arr is not None and len(min_arr) else 0.0
    return {
        "cnt": cnt,
        "win": round(float(np.mean(arr > 0)) * 100.0, 1),
        "avg": round(float(np.mean(arr)), 2),
        "pl": pl,
        "pop25": pop25,
        "pit35": pit35,
        "max_loss": round(float(np.min(arr)), 2),
    }


# ==================== 保留 V13.0 兼容函数（供 forward_tracker.py 直接调用） ====================
def simulate_3d_certainty(entry, stop_eff, sell_eff, bars_3d, fee_pct=0.20):
    if entry <= 0 or len(bars_3d) < 3:
        return None
    o1, h1, l1, c1 = bars_3d[0]
    o2, h2, l2, c2 = bars_3d[1]
    o3, h3, l3, c3 = bars_3d[2]

    max_hi = max(h1, h2, h3)
    min_lo = min(l1, l2, l3)
    max_3d = (max_hi / entry - 1.0) * 100.0 - fee_pct
    min_3d = (min_lo / entry - 1.0) * 100.0
    ret_t1 = (c1 / entry - 1.0) * 100.0 - fee_pct
    ret_t2 = (c2 / entry - 1.0) * 100.0 - fee_pct
    ret_t3 = (c3 / entry - 1.0) * 100.0 - fee_pct

    exit_px = c3
    exit_tag = "T+3尾盘清"
    hit_stop = False
    hit_tp = False
    for day_idx, (od, hd, ld, cd) in enumerate(bars_3d, start=1):
        if stop_eff > 0 and ld <= stop_eff:
            exit_px = min(od, stop_eff)
            exit_tag = f"T+{day_idx}红止损"
            hit_stop = True
            break
        if sell_eff > 0 and hd >= sell_eff:
            exit_px = max(od, sell_eff)
            exit_tag = f"T+{day_idx}橙卖落袋"
            hit_tp = True
            break

    ret_rule_3d = (exit_px / entry - 1.0) * 100.0 - fee_pct
    return {
        "max_3d": round(max_3d, 2),
        "min_3d": round(min_3d, 2),
        "ret_t1": round(ret_t1, 2),
        "ret_t2": round(ret_t2, 2),
        "ret_t3": round(ret_t3, 2),
        "ret_rule_3d": round(ret_rule_3d, 2),
        "exit_tag": exit_tag,
        "hit_stop": hit_stop,
        "hit_tp": hit_tp,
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

    wins = rl[rl > 0]
    losses = rl[rl <= 0]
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
        "cnt": cnt,
        "pop25": round(float(np.mean(mx >= 2.5)) * 100.0, 1),
        "pop40": round(float(np.mean(mx >= 4.0)) * 100.0, 1),
        "pit35": round(float(np.mean(mn <= -3.5)) * 100.0, 1),
        "stop_rate": round(float(np.mean(st_arr)) * 100.0, 1),
        "win_3d": round(float(np.mean(rl > 0)) * 100.0, 1),
        "avg_3d": round(avgrl, 2),
        "pl_ratio": pl,
        "avg_t1": round(avg1, 2),
        "avg_t2": round(avg2, 2),
        "avg_t3": round(avg3, 2),
        "max_loss": round(float(np.min(rl)), 2),
        "max_consec_loss": int(max_cl),
        "best_day": best_day,
    }