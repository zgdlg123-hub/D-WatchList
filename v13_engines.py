import math
import numpy as np
import core_v98 as v98

# V13.0 全形态赛马统一配置（沪深主板 60xxxx/00xxxx 10%涨跌幅）
V13_PATTERNS = [
    "DRAGON",
    "KW_RES",
    "ZT_REBOUND",
    "BOX_BREAK",
    "GAP_BREAK",
    "BIG_CAP_START",
]

V13_PATTERN_CN = {
    "DRAGON": "🚀 低位龙头(现役主力)",
    "KW_RES": "⚡ 关键词共振(现役主力)",
    "ZT_REBOUND": "🔄 涨停基因·右侧反包",
    "BOX_BREAK": "📦 箱体压紧·倍量出坑",
    "GAP_BREAK": "⚡ 低位突破型跳空缺口",
    "BIG_CAP_START": "🏛️ 主线容量中军(500-1500亿)",
    "SECTOR_CATCHUP": "🔥 老王主线·低位补涨",
    "HIGH_SCORE": "🏆 看板高分留档",
}

V13_MIN_TECH_SCORE = {
    "DRAGON": 46,
    "KW_RES": 38,
    "ZT_REBOUND": 46,
    "BOX_BREAK": 46,
    "GAP_BREAK": 46,
    "BIG_CAP_START": 46,
    "SECTOR_CATCHUP": 42,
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
    """
    形态3：涨停基因·右侧确认反包（彻底修正旧版左侧接刀的 -0.72% 暗坑）
    条件：
    1) 15~500亿主板，无七大硬排雷，成交额>=1亿，60日涨幅<45%，站稳20线
    2) 近2~5日内存在真涨停板；涨停次日至昨日出现缩量洗盘回踩且守住涨停实体中位或5日线
    3) 今日放量阳线站上昨日最高价（右侧确认），站稳分时均价、上影<30%、主力资金为正
    """
    if mv < 15.0 or mv > 500.0 or i < 12:
        return {"passed": False, "score": 0, "reason": "市值或K线不足"}
    if v98._has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    h_i = _sf(s["H"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    if c_i < 2.5 or _sf(s["est_amt"][i]) < 100000000.0 or _sf(s["gain60"][i], 99.0) >= 45.0:
        return {"passed": False, "score": 0, "reason": "流动性或位置不符"}
    if c_i < _sf(s["ma20"][i], c_i):
        return {"passed": False, "score": 0, "reason": "未站稳20日线"}

    # 寻找 [i-5 .. i-2] 内最近一次真涨停
    k_zt = -1
    for k in range(i - 2, max(0, i - 6) - 1, -1):
        if bool(s["zt"][k]):
            k_zt = k
            break
    if k_zt < 0:
        return {"passed": False, "score": 0, "reason": "近2-5日无真涨停基因"}

    # 洗盘段 [k_zt+1 .. i-1]：至少有一根调整/回踩，缩量且守住涨停实体一半或5日线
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

    # 今日右侧放量确认：越过昨日最高价 + 站稳分时均价 + 实体扎实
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

    # 65分统一技术打分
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

    stop_line = round(max(min(pull_l, l_i) * 0.992, c_i * 0.955), 2)
    buy_lo = round(max(stop_line * 1.008, min(h_prev, c_i * 0.99)), 2)
    buy_hi = round(max(buy_lo * 1.005, c_i * 1.008), 2)
    sell_lo = round(max(buy_hi * 1.032, min(_sf(s["tom_res"][i], c_i * 1.04), c_i * 1.045)), 2)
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
    """
    形态4：箱体极度压缩·倍量出坑阳（高性价比中军/小波段启动）
    条件：
    1) 15~500亿主板，无硬排雷，未涨停，成交额>=1亿，60日涨幅<35%，年内分位<=65%
    2) 前20日振幅压紧 <=14.5% 且 均线粘合 <=8.5%
    3) 今日首根1.65~4.2倍量阳线干净站上20日箱顶（涨幅3.8%~7.8%），站稳分时均价与60线
    """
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

    stop_line = round(max(prev_h20 * 0.975, l_i * 0.992, c_i * 0.955), 2)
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
    """
    形态5：低位突破型跳空缺口（主升浪强催化启动器）
    条件：
    1) 15~500亿主板，无硬排雷，成交额>=1.2亿，60日涨幅<35%，年内分位<=65%
    2) 今日物理向上跳空未回补（L[i] > H[i-1]*1.003）且开盘跳空>=2%，非一字板（H>L可成交）
    3) 越过前60日平台高点（C[i] >= prev_h60 * 0.995），放量>=1.35倍且守分时均价
    """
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

    stop_line = round(max(h_prev * 0.995, c_i * 0.945), 2)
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


def eval_big_cap_start(s, i, mv=50.0, is_loss=False, is_low_val=False):
    """
    形态6：主线容量中军首启（放宽市值至 500~1500 亿主板大票，专测机构容量核心3日爆发力）
    条件：
    1) 500~1500亿主板，无硬排雷，成交额>=8亿，60日涨幅<35%，非亏损股
    2) 站稳20线与60线且20线向上，放量突破20日高点（或1.45倍量破10日高点）
    3) 涨幅2.0%~7.5%，独立超额>=1.5%，资金流>0，走势效率ER>=0.20
    """
    if mv < 500.0 or mv > 1500.0 or i < 25 or is_loss:
        return {"passed": False, "score": 0, "reason": "非500-1500亿盈利中军"}
    if v98._has_common_fatal_risk(s, i) or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发硬排雷"}
    c_i = _sf(s["C"][i])
    o_i = _sf(s["O"][i], c_i)
    l_i = _sf(s["L"][i], c_i)
    if _sf(s["est_amt"][i]) < 800000000.0 or _sf(s["gain60"][i], 99.0) >= 35.0:
        return {"passed": False, "score": 0, "reason": "成交额不足8亿或偏高"}

    ma20_i = _sf(s["ma20"][i], c_i)
    ma60_i = _sf(s["ma60"][i], c_i)
    ma20_prev = _sf(s["ma20"][max(0, i - 5)], ma20_i)
    if not (c_i >= ma20_i and c_i >= ma60_i and ma20_i >= ma20_prev * 0.995):
        return {"passed": False, "score": 0, "reason": "中期通道未走强"}

    prev_h20 = float(np.max(s["H"][i - 20:i]))
    prev_h10 = float(np.max(s["H"][i - 10:i]))
    vr5_i = _sf(s["vr5"][i])
    pct_i = _sf(s["pct"][i])
    aid_i = _sf(s["alpha_id"][i])
    bo_ok = (c_i > prev_h20 and vr5_i >= 1.25) or (c_i > prev_h10 and vr5_i >= 1.45)
    if not (
        bo_ok and c_i > o_i and bool(s["vwap_hold"][i])
        and (2.0 <= pct_i <= 7.5) and (_sf(s["upper_shd"][i], 1.0) < 0.30)
        and (aid_i >= 1.5) and (_sf(s["zj_flow"][i], -1.0) > 0.0)
        and (_sf(s["er10"][i], -1.0) >= 0.20)
    ):
        return {"passed": False, "score": 0, "reason": "未触发容量中军放量首启"}

    sc = 0.0
    sc += min(max(aid_i, 0.0), 5.0) * 2.4
    sc += 8.0 if c_i > prev_h20 else 5.5
    sc += 7.5 if vr5_i >= 1.5 else 5.0
    sc += 7.5 if _sf(s["r2_20"][i]) >= 0.65 else 4.5
    sc += 6.5 if _sf(s["down_beta20"][i], 1.0) <= 0.85 else 3.5
    sc += 6.5 if _sf(s["scr"][i], 30.0) <= 18.0 else 3.5
    sc += 6.0 if _sf(s["bot_support"][i], 30.0) >= 40.0 else 3.0
    sc += 6.0 if _sf(s["gain60"][i], 35.0) < 20.0 else 3.5
    if is_low_val:
        sc += 3.5
    score = int(min(max(round(sc), 0), 65))
    if score < V13_MIN_TECH_SCORE["BIG_CAP_START"]:
        return {"passed": False, "score": score, "reason": "技术分不足"}

    stop_line = round(max(l_i * 0.99, _sf(s["ma10"][i], c_i * 0.96) * 0.985, c_i * 0.955), 2)
    buy_lo = round(max(stop_line * 1.008, min(_sf(s["ma5"][i], c_i * 0.99), c_i * 0.99)), 2)
    buy_hi = round(max(buy_lo * 1.005, c_i * 1.008), 2)
    sell_lo = round(max(buy_hi * 1.028, c_i * 1.032), 2)
    sell_hi = round(max(sell_lo * 1.015, c_i * 1.058), 2)
    return {
        "passed": True,
        "pool": "BIG_CAP_START",
        "score": score,
        "hit_word": "容量中军",
        "stop_line": stop_line,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": sell_lo,
        "sell_hi": sell_hi,
        "reason": f"{mv:.0f}亿中军{vr5_i:.1f}倍量破高·独超{aid_i:+.1f}%",
    }


def evaluate_all_v13_patterns(s, i, mv=50.0, is_loss=False, is_low_val=False, market_breadth=None):
    """
    一次性并行评估 V13.0 全部 6 大形态，返回所有命中的形态列表（互不吞票，独立赛马）。
    """
    hits = []
    c_i = _sf(s["C"][i])

    # 1) 现役主力1：低位龙头（15~500亿）
    if 15.0 <= mv <= 500.0:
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
                "next_open_entry": True,
                "reason": "低位强板多图共振",
            })

        # 2) 现役主力2：关键词共振 KW_RES（15~500亿）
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
                "next_open_entry": False,
                "reason": f"{r_k.get('hit_cnt', 2)}图同字[{r_k.get('hit_word', '')}]",
            })

        # 3) 涨停基因·右侧确认反包
        r_zr = eval_zt_rebound(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_zr.get("passed"):
            r_zr["next_open_entry"] = False
            hits.append(r_zr)

        # 4) 箱体极度压缩·倍量出坑阳
        r_bb = eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_bb.get("passed"):
            r_bb["next_open_entry"] = False
            hits.append(r_bb)

        # 5) 低位突破型跳空缺口
        r_gb = eval_gap_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_gb.get("passed"):
            r_gb["next_open_entry"] = bool(r_gb.get("is_zt_gap", False))
            hits.append(r_gb)

    # 6) 主线容量中军首启（500~1500亿）
    if 500.0 <= mv <= 1500.0:
        r_bc = eval_big_cap_start(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_bc.get("passed"):
            r_bc["next_open_entry"] = False
            hits.append(r_bc)

    return hits


def simulate_3d_certainty(entry, stop_eff, sell_eff, bars_3d, fee_pct=0.20):
    """
    全系统唯一「3日内确定性」考核尺子：
    bars_3d: 长度为 3 的列表，每项为 (open, high, low, close) 对应 T+1, T+2, T+3
    返回 dict：3日最高给肉、3日最大坑、四色纪律3日净收益、退出标签、T+1/T+2/T+3收盘收益
    """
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

    # 四色纪律逐日模拟（保守优先：同日同时触红线和橙区，按先止损算，绝不美化）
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
    """汇总一组交易的 5 项 3 日确定性硬指标"""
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