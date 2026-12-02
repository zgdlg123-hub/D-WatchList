import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/backtest.html"
JSON_OUT = "docs/keyword_audit.json"
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
FEE_PCT = 0.20

KW_ORDER_BOTTOM = ["DI_ALL", "DI_RES23", "DI_DYN"]
KW_ORDER_LAUNCH = [
    "QI_ALL",
    "QI_RES23",
    "QI_DYN",
    "DI_TO_QI",
    "TU_RES",
    "GONG_RES",
    "TUI_RES",
    "XI_RES",
    "DRAGON_STATIC",
    "DRAGON_DYN",
    "BOX_STATIC",
    "BOX_DYN",
    "GAP_BREAK",
    "COMBO_KING",
]
KW_ORDER_RISK = ["LUO_TOP", "PO_BRK", "CHE_EXIT", "LEI_MINE"]

KW_CN = {
    "DI_ALL": "🟡 底（全量原版·含单图）",
    "DI_RES23": "🟡 底（2~3图共振）",
    "DI_DYN": "✨ 底（动态校准·止跌+地量）",
    "QI_ALL": "🟣 启/底启（全量原版）",
    "QI_RES23": "🟣 启/底启（2~3图共振）",
    "QI_DYN": "✨ 启（ATR动态+越昨高）",
    "DI_TO_QI": "🔥 底→启接力（1~5日利君式）",
    "TU_RES": "🔵 突（2~3图共振）",
    "GONG_RES": "🔴 攻（2~3图共振）",
    "TUI_RES": "🩵 推（2~3图共振）",
    "XI_RES": "🟡 吸（2~3图共振）",
    "DRAGON_STATIC": "🚀 低位强板（旧静态13.5%）",
    "DRAGON_DYN": "✨ 低位强板（动态换手/流动）",
    "BOX_STATIC": "📦 箱体倍阳（旧静态≤14.5%）",
    "BOX_DYN": "✨ 箱体倍阳（动态120日分位）",
    "GAP_BREAK": "⚡ 低位突破缺口",
    "COMBO_KING": "👑 王炸叠加（箱体/缺口×共振）",
    "LUO_TOP": "🟣 落（高位派发逃顶字）",
    "PO_BRK": "🟢 破（破生命线排雷字）",
    "CHE_EXIT": "🩵 撤（资金断流撤退字）",
    "LEI_MINE": "💣 雷（诱多/高开低走排雷）",
}


def _sf(v, d=0.0):
    try:
        f = float(v)
        return d if (np.isnan(f) or np.isinf(f)) else f
    except Exception:
        return d


def _mv_tier(mv):
    if mv < 50.0:
        return "15~50亿(小盘)"
    if mv < 150.0:
        return "50~150亿(中盘)"
    return "150~500亿(中大盘)"


def _light_bucket(ln):
    if ln <= 3:
        return "0~3灯"
    if ln == 4:
        return "4灯"
    if ln == 5:
        return "5灯"
    return "6灯"


def _sim_sell8_custom(entry, s, buy_bar, stop_pct=3.5, fee_pct=FEE_PCT):
    """买法D绿盘低吸后，对比固定-3.5%止损 vs 动态ATR止损的卖法8扣费收益"""
    n = s["n"]
    k1 = buy_bar + 1
    k2 = buy_bar + 2
    if k2 >= n or entry <= 0:
        return None
    o1, h1, l1, c1 = float(s["O"][k1]), float(s["H"][k1]), float(s["L"][k1]), float(s["C"][k1])
    o2, h2, l2, c2 = float(s["O"][k2]), float(s["H"][k2]), float(s["L"][k2]), float(s["C"][k2])

    def _ret(px):
        return round((px / entry - 1.0) * 100.0 - fee_pct, 2)

    stop_px = round(entry * (1.0 - stop_pct / 100.0), 2)
    tp35 = round(entry * 1.035, 2)
    tp50 = round(entry * 1.050, 2)
    tp60 = round(entry * 1.060, 2)
    be_px = round(entry * 1.002, 2)

    if l1 <= stop_px:
        return _ret(min(o1, stop_px))
    armed_be = (h1 >= tp35) and (c1 >= entry * 1.01)
    floor2 = be_px if armed_be else stop_px
    if l2 <= floor2:
        return _ret(min(o2, floor2))
    if h2 >= tp60:
        return _ret(max(o2, tp50 if c2 < tp50 else c2))
    return _ret(c2)


def analyze_single_stock_events(q, idx_map, sh_bull20_map, split_date):
    """对单只股票2年历史逐日扫描，提取全部关键词客观解剖样本（零未来函数）"""
    df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
    if df.empty or len(df) < 90:
        return []
    mv = float(q.get("float_mv") or 50.0)
    if mv < 15.0 or mv > 500.0:
        return []
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=BT_DAYS)
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=False,
        chip_lookback=240,
    )
    n = s["n"]
    if n < 85:
        return []

    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)
    dyn_turn_cap = v98.calc_dynamic_turn_cap(mv)
    mv_t = _mv_tier(mv)

    # 预计算 2~3 图右侧共振次数，避免重复计算
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    gong_cnt = s["m_gong"].astype(int) + s["zj_gong"].astype(int) + s["rs_gong"].astype(int)
    tui_cnt = s["m_tui"].astype(int) + s["zj_tui"].astype(int) + s["rs_tui"].astype(int)
    xi_cnt = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
    di_cnt = s["di_res_cnt"]
    qi_cnt = s["qi_res_cnt"]

    events = []
    for i in range(65, n - 11):
        c_i = float(C[i])
        if c_i < 2.2:
            continue
        d_str = dates[i]
        is_bull20 = bool(sh_bull20_map.get(d_str, True))
        if not is_bull20:
            regime = "破20线弱势"
        elif bool(s["mkt_diverge"][i]) or bool(s["mkt_freeze"][i]):
            regime = "20线上分化/冰点"
        else:
            regime = "20线上暖盘"
        half_p = "前半段(旧周期)" if d_str < split_date else "后半段(近周期)"

        # 未来 3 / 5 / 10 日客观走势（用于评判“标得准不准”）
        hi3 = float(np.max(H[i + 1:i + 4]))
        lo3 = float(np.min(L[i + 1:i + 4]))
        hi5 = float(np.max(H[i + 1:i + 6]))
        lo5 = float(np.min(L[i + 1:i + 6]))
        hi10 = float(np.max(H[i + 1:i + 11]))
        lo10 = float(np.min(L[i + 1:i + 11]))

        max_3d = round((hi3 / c_i - 1.0) * 100.0, 2)
        min_3d = round((lo3 / c_i - 1.0) * 100.0, 2)
        max_5d = round((hi5 / c_i - 1.0) * 100.0, 2)
        min_5d = round((lo5 / c_i - 1.0) * 100.0, 2)
        max_10d = round((hi10 / c_i - 1.0) * 100.0, 2)
        min_10d = round((lo10 / c_i - 1.0) * 100.0, 2)
        ret_3d = round((float(C[i + 3]) / c_i - 1.0) * 100.0, 2)
        ret_5d = round((float(C[i + 5]) / c_i - 1.0) * 100.0, 2)
        ret_10d = round((float(C[i + 10]) / c_i - 1.0) * 100.0, 2)

        # 关键驱动特征快照
        ln = int(s["lights"][i])
        vr5_v = round(_sf(s["vr5"][i], 1.0), 2)
        vr20_v = round(_sf(s["vr20"][i], 1.0), 2)
        turn_v = round(_sf(s["turn"][i], 0.0), 2)
        atr_p = round(_sf(s["atr_pct"][i], 3.0), 2)
        pct_v = round(_sf(s["pct"][i], 0.0), 2)
        lshd = round(_sf(s["lower_shd"][i], 0.0) * 100.0, 1)
        ushd = round(_sf(s["upper_shd"][i], 0.0) * 100.0, 1)
        x_prev_h = 1 if bool(s["cross_prev_h"][i]) else 0
        scr_v = round(_sf(s["scr"][i], 25.0), 1)
        bs_v = round(_sf(s["bot_support"][i], 30.0), 1)
        p250 = round(_sf(s["pos_250"][i], 50.0), 1)
        aid = round(_sf(s["alpha_id"][i], 0.0), 2)
        bamp = round(_sf(s["box_amp20"][i], 20.0), 1)
        est_amt = _sf(s["est_amt"][i], 0.0)
        prev_di_1to5 = 1 if int(np.max(di_cnt[max(0, i - 5):i])) >= 2 else 0
        prev_di_any = 1 if int(np.max(di_cnt[max(0, i - 5):i])) >= 1 else 0

        # 阶段二衔接：买法D绿盘低吸 + 卖法8（固定-3.5% vs 动态ATR止损）
        dip_bar, dip_px = v13.resolve_entry_price("E4_DIP_BUY", s, i, is_zt_sig=bool(s["zt"][i]))
        dyn_stop_pct = min(max(1.2 * atr_p, 2.8), 4.5)
        r_fix35 = _sim_sell8_custom(dip_px, s, dip_bar, stop_pct=3.5) if (dip_bar is not None) else None
        r_dyn_atr = _sim_sell8_custom(dip_px, s, dip_bar, stop_pct=dyn_stop_pct) if (dip_bar is not None) else None

        def _emit(kw_key, res_n):
            events.append({
                "kw": kw_key,
                "res": int(res_n),
                "ln": ln,
                "reg": regime,
                "half": half_p,
                "mv_t": mv_t,
                "max3": max_3d, "min3": min_3d, "ret3": ret_3d,
                "max5": max_5d, "min5": min_5d, "ret5": ret_5d,
                "max10": max_10d, "min10": min_10d, "ret10": ret_10d,
                "vr5": vr5_v, "vr20": vr20_v, "turn": turn_v, "atr": atr_p,
                "pct": pct_v, "lshd": lshd, "ushd": ushd, "xph": x_prev_h,
                "scr": scr_v, "bs": bs_v, "p250": p250, "aid": aid, "bamp": bamp,
                "pdi": prev_di_1to5,
                "r_fix": r_fix35, "r_dyn": r_dyn_atr,
            })

        # 1) 底类关键词（全量原版 / 2~3图共振 / 动态校准：止跌实体+地量）
        dc_i = int(di_cnt[i])
        if dc_i >= 1:
            _emit("DI_ALL", dc_i)
            if dc_i >= 2:
                _emit("DI_RES23", dc_i)
            # 动态校准底：2~3图共振 + 止跌实体(收阳或下影>=35%收在上半部) + 地量(vr20<=0.88) + 流动性过动态线
            stop_bar_ok = (c_i >= float(O[i])) or (lshd >= 35.0 and _sf(s["hold_rate"][i]) >= 0.50)
            if dc_i >= 2 and stop_bar_ok and vr20_v <= 0.88 and est_amt >= dyn_liq_floor * 0.7:
                _emit("DI_DYN", dc_i)

        # 2) 启/底启类关键词（全量原版 / 2~3图共振 / 动态ATR+越昨高 / 底→启接力）
        qc_i = int(qi_cnt[i])
        if qc_i >= 1:
            _emit("QI_ALL", qc_i)
            if qc_i >= 2:
                _emit("QI_RES23", qc_i)
            # 动态校准启：ATR自适应涨幅 + 越昨日高点 + 量比>=1.25 + 2~3图共振 + 动态流动性
            dyn_pct_gate = max(1.8, 0.75 * atr_p)
            if qc_i >= 2 and pct_v >= dyn_pct_gate and x_prev_h == 1 and vr5_v >= 1.25 and est_amt >= dyn_liq_floor:
                _emit("QI_DYN", qc_i)
            # 利君式「底→启接力」：前1~5日有2~3图底 + 今日2~3图启
            if qc_i >= 2 and prev_di_1to5 == 1 and est_amt >= dyn_liq_floor:
                _emit("DI_TO_QI", qc_i)

        # 3) 右侧四剑客共振（突 / 攻 / 推 / 吸）
        tc_i, gc_i, tuc_i, xc_i = int(tu_cnt[i]), int(gong_cnt[i]), int(tui_cnt[i]), int(xi_cnt[i])
        any_attack_res = False
        if tc_i >= 1:
            if tc_i >= 2:
                any_attack_res = True
            _emit("TU_RES", tc_i)
        if gc_i >= 1:
            if gc_i >= 2:
                any_attack_res = True
            _emit("GONG_RES", gc_i)
        if tuc_i >= 1:
            if tuc_i >= 2:
                any_attack_res = True
            _emit("TUI_RES", tuc_i)
        if xc_i >= 1:
            if xc_i >= 2:
                any_attack_res = True
            _emit("XI_RES", xc_i)

        # 4) 低位强板（静态旧门槛 1亿+13.5%换手 vs 动态门槛 5000w~1.5亿 + 市值分层换手20/17/14%）
        if bool(s["zt"][i]) and ln >= 5 and _sf(s["gain60"][i], 99.0) < 35.0 and int(s["zt_cnt5"][i]) <= 2:
            r_drg = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, mv=mv)
            if r_drg.get("passed"):
                hc_d = int(r_drg.get("hit_cnt") or 2)
                if est_amt >= dyn_liq_floor and _sf(s["real_turn"][i]) <= dyn_turn_cap:
                    _emit("DRAGON_DYN", hc_d)
                if est_amt >= 100000000.0 and 2.5 <= _sf(s["real_turn"][i]) <= 13.5 and (not is_loss):
                    _emit("DRAGON_STATIC", hc_d)

        # 5) 经典骨架：箱体倍阳（静态≤14.5% vs 动态120日箱幅35%分位）+ 突破缺口 + 王炸叠加
        r_box = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        box_static_hit = bool(r_box.get("passed"))
        if box_static_hit:
            _emit("BOX_STATIC", 2)

        # 动态箱体倍阳：用该股自身 120日箱幅35%分位上限(<=16.5%) + 动态流动性门槛
        q35_val = _sf(s["box_amp20_q35"][i], 14.5)
        dyn_amp_cap = min(max(q35_val, 11.0), 16.5)
        box_dyn_hit = False
        if (not v98._has_common_fatal_risk(s, i)) and (not s["zt"][i]) and (not s["big_press"][i]) and (not s["sys_crash"][i]):
            if est_amt >= dyn_liq_floor and _sf(s["gain60"][i], 99.0) < 35.0 and p250 <= 65.0 and c_i >= _sf(s["ma60"][i], c_i):
                prev_h20 = float(np.max(H[i - 20:i]))
                prev_l20 = float(np.min(L[i - 20:i]))
                if prev_l20 > 0:
                    ba20 = (prev_h20 - prev_l20) / prev_l20 * 100.0
                    if ba20 <= dyn_amp_cap and _sf(s["ma_glue"][i - 1], 20.0) <= 9.0:
                        if c_i > prev_h20 * 1.002 and c_i > float(O[i]) and bool(s["vwap_hold"][i]) and (3.2 <= pct_v <= 8.2) and (1.55 <= vr5_v <= 4.5) and ushd < 30.0:
                            box_dyn_hit = True
                            _emit("BOX_DYN", 2)

        r_gap = v13.eval_gap_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        gap_hit = bool(r_gap.get("passed"))
        if gap_hit:
            _emit("GAP_BREAK", 2)

        # 👑 优中取优王炸叠加：箱体倍阳/突破缺口 + (任一进攻词2~3图共振 或 5~6灯且老式启共振)
        if (box_static_hit or box_dyn_hit or gap_hit) and (any_attack_res or (qc_i >= 2 and ln >= 5)):
            _emit("COMBO_KING", 3)

        # 6) 逃顶 / 风控排雷关键词（反向验真：出了之后是不是真的跌了？）
        if bool(s["m_luo"][i]) or bool(s["zj_luo"][i]) or bool(s["r_luo"][i]):
            _emit("LUO_TOP", int(s["m_luo"][i]) + int(s["zj_luo"][i]) + int(s["r_luo"][i]))
        if bool(s["m_po"][i]) or bool(s["zj_po"][i]) or bool(s["r_po"][i]):
            _emit("PO_BRK", int(s["m_po"][i]) + int(s["zj_po"][i]) + int(s["r_po"][i]))
        if bool(s["zj_che"][i]) or bool(s["r_che"][i]):
            _emit("CHE_EXIT", int(s["zj_che"][i]) + int(s["r_che"][i]))
        if bool(s["r_lei"][i]):
            _emit("LEI_MINE", 1)

    return events


def calc_bottom_stats(ev_list):
    cnt = len(ev_list)
    if cnt == 0:
        return {"cnt": 0, "true_bot": 0.0, "bounce5": 0.0, "crash6": 0.0, "avg_max10": 0.0, "avg_min10": 0.0, "avg_ret10": 0.0}
    max10 = np.array([e["max10"] for e in ev_list], dtype=float)
    min10 = np.array([e["min10"] for e in ev_list], dtype=float)
    ret10 = np.array([e["ret10"] for e in ev_list], dtype=float)
    return {
        "cnt": cnt,
        "true_bot": round(float(np.mean(min10 > -3.5)) * 100.0, 1),
        "bounce5": round(float(np.mean(max10 >= 5.0)) * 100.0, 1),
        "crash6": round(float(np.mean(min10 <= -6.0)) * 100.0, 1),
        "avg_max10": round(float(np.mean(max10)), 2),
        "avg_min10": round(float(np.mean(min10)), 2),
        "avg_ret10": round(float(np.mean(ret10)), 2),
    }


def calc_launch_stats(ev_list):
    cnt = len(ev_list)
    if cnt == 0:
        return {"cnt": 0, "launch5": 0.0, "wave10": 0.0, "trap4": 0.0, "avg_max5": 0.0, "avg_ret5": 0.0, "avg_ret10": 0.0}
    max5 = np.array([e["max5"] for e in ev_list], dtype=float)
    min5 = np.array([e["min5"] for e in ev_list], dtype=float)
    max10 = np.array([e["max10"] for e in ev_list], dtype=float)
    ret5 = np.array([e["ret5"] for e in ev_list], dtype=float)
    ret10 = np.array([e["ret10"] for e in ev_list], dtype=float)
    return {
        "cnt": cnt,
        "launch5": round(float(np.mean(max5 >= 5.0)) * 100.0, 1),
        "wave10": round(float(np.mean(max10 >= 10.0)) * 100.0, 1),
        "trap4": round(float(np.mean(min5 <= -4.0)) * 100.0, 1),
        "avg_max5": round(float(np.mean(max5)), 2),
        "avg_ret5": round(float(np.mean(ret5)), 2),
        "avg_ret10": round(float(np.mean(ret10)), 2),
    }


def calc_risk_stats(ev_list):
    cnt = len(ev_list)
    if cnt == 0:
        return {"cnt": 0, "esc_acc": 0.0, "save6": 0.0, "sell_fly": 0.0, "avg_min5": 0.0, "avg_ret5": 0.0}
    max5 = np.array([e["max5"] for e in ev_list], dtype=float)
    min5 = np.array([e["min5"] for e in ev_list], dtype=float)
    ret5 = np.array([e["ret5"] for e in ev_list], dtype=float)
    return {
        "cnt": cnt,
        "esc_acc": round(float(np.mean((min5 <= -3.0) | (ret5 < 0.0))) * 100.0, 1),
        "save6": round(float(np.mean(min5 <= -6.0)) * 100.0, 1),
        "sell_fly": round(float(np.mean((max5 >= 5.0) & (ret5 >= 3.0))) * 100.0, 1),
        "avg_min5": round(float(np.mean(min5)), 2),
        "avg_ret5": round(float(np.mean(ret5)), 2),
    }


def calc_driver_anatomy(ev_list, is_true_fn):
    """解剖真信号 vs 假信号在全部核心驱动因子上的均值差异"""
    t_grp = [e for e in ev_list if is_true_fn(e)]
    f_grp = [e for e in ev_list if not is_true_fn(e)]
    fields = [
        ("res", "共振图数(1~3)"),
        ("ln", "六灯亮灯数"),
        ("vr5", "5日量比(vr5)"),
        ("vr20", "20日量比(vr20)"),
        ("turn", "换手率(%)"),
        ("atr", "14日波动ATR(%)"),
        ("pct", "当日涨幅(%)"),
        ("lshd", "下影线占比(%)"),
        ("ushd", "上影线占比(%)"),
        ("xph", "越过昨日高点率(%)"),
        ("scr", "筹峰集中度(越小越锁)"),
        ("bs", "脚下底峰承接(%)"),
        ("p250", "250日年内分位(%)"),
        ("aid", "独立超额alpha(%)"),
        ("bamp", "20日箱体振幅(%)"),
        ("pdi", "前1~5日有2+图底(%)"),
    ]
    rows = []
    for k, cname in fields:
        scale = 100.0 if k in ("xph", "pdi") else 1.0
        tv = round(float(np.mean([e[k] for e in t_grp])) * scale, 2) if t_grp else 0.0
        fv = round(float(np.mean([e[k] for e in f_grp])) * scale, 2) if f_grp else 0.0
        diff = round(tv - fv, 2)
        rows.append({"key": k, "name": cname, "true_avg": tv, "false_avg": fv, "diff": diff})
    return {"true_cnt": len(t_grp), "false_cnt": len(f_grp), "rows": rows}


def calc_stop_ab(ev_list):
    """对比买法D绿盘低吸后：固定-3.5%止损 vs 动态ATR止损的扣费实战收益"""
    fix_rets = [e["r_fix"] for e in ev_list if e.get("r_fix") is not None]
    dyn_rets = [e["r_dyn"] for e in ev_list if e.get("r_dyn") is not None]
    return v13.calc_ret_metrics(fix_rets), v13.calc_ret_metrics(dyn_rets)


def build_report_data(all_events, stock_cnt, date_min, date_max, split_date, elapsed_s):
    by_kw = {}
    for e in all_events:
        by_kw.setdefault(e["kw"], []).append(e)

    # 维度一：三类总检表
    bot_table = [{"kw": k, "name": KW_CN[k], **calc_bottom_stats(by_kw.get(k, []))} for k in KW_ORDER_BOTTOM]
    launch_table = [{"kw": k, "name": KW_CN[k], **calc_launch_stats(by_kw.get(k, []))} for k in KW_ORDER_LAUNCH]
    risk_table = [{"kw": k, "name": KW_CN[k], **calc_risk_stats(by_kw.get(k, []))} for k in KW_ORDER_RISK]

    # 维度二：共振图数(1/2/3图) × 亮灯数(0-3/4/5/6灯) 交叉拆解
    res_light_rows = []
    for k, mode in [("DI_ALL", "bot"), ("QI_ALL", "launch"), ("TU_RES", "launch"), ("GONG_RES", "launch"), ("TUI_RES", "launch"), ("XI_RES", "launch")]:
        evs = by_kw.get(k, [])
        res_slices = {}
        for r_n in (1, 2, 3):
            sub = [e for e in evs if e["res"] == r_n]
            res_slices[f"{r_n}图"] = calc_bottom_stats(sub) if mode == "bot" else calc_launch_stats(sub)
        light_slices = {}
        for lb in ("0~3灯", "4灯", "5灯", "6灯"):
            sub = [e for e in evs if _light_bucket(e["ln"]) == lb]
            light_slices[lb] = calc_bottom_stats(sub) if mode == "bot" else calc_launch_stats(sub)
        res_light_rows.append({"kw": k, "name": KW_CN[k], "mode": mode, "res_slices": res_slices, "light_slices": light_slices})

    # 维度三：真底 vs 假底 & 真启 vs 假启 & 真突攻 vs 假突攻 驱动因子解剖
    anatomy_di = calc_driver_anatomy(by_kw.get("DI_ALL", []), lambda e: (e["min10"] > -3.5) and (e["max10"] >= 5.0))
    anatomy_qi = calc_driver_anatomy(by_kw.get("QI_ALL", []), lambda e: (e["max5"] >= 5.0) and (e["min5"] > -4.0))
    attack_all = by_kw.get("TU_RES", []) + by_kw.get("GONG_RES", []) + by_kw.get("TUI_RES", []) + by_kw.get("XI_RES", [])
    anatomy_atk = calc_driver_anatomy([e for e in attack_all if e["res"] >= 2], lambda e: (e["max5"] >= 5.0) and (e["min5"] > -4.0))

    # 维度四：静态门槛 vs 动态门槛 A/B 对照
    ab_pairs = [
        ("🟡 底：全量原版 vs 动态止跌+地量校准", "bot", calc_bottom_stats(by_kw.get("DI_ALL", [])), calc_bottom_stats(by_kw.get("DI_DYN", []))),
        ("🟣 启：全量原版 vs ATR动态涨幅+越昨高", "launch", calc_launch_stats(by_kw.get("QI_ALL", [])), calc_launch_stats(by_kw.get("QI_DYN", []))),
        ("🔥 启：单发原版 vs 利君式「底→启接力」", "launch", calc_launch_stats(by_kw.get("QI_ALL", [])), calc_launch_stats(by_kw.get("DI_TO_QI", []))),
        ("🚀 低位强板：静态13.5%换手 vs 动态市值换手/流动", "launch", calc_launch_stats(by_kw.get("DRAGON_STATIC", [])), calc_launch_stats(by_kw.get("DRAGON_DYN", []))),
        ("📦 箱体倍阳：静态≤14.5% vs 动态120日35%分位", "launch", calc_launch_stats(by_kw.get("BOX_STATIC", [])), calc_launch_stats(by_kw.get("BOX_DYN", []))),
        ("👑 纯箱体倍阳 vs 优中取优「骨架×共振王炸」", "launch", calc_launch_stats(by_kw.get("BOX_STATIC", [])), calc_launch_stats(by_kw.get("COMBO_KING", []))),
    ]

    # 维度五：时间段（前后半段）× 大盘环境（20线上暖盘/分化/破20线）× 市值段切片
    env_rows = []
    for k, mode in [("DI_RES23", "bot"), ("DI_TO_QI", "launch"), ("QI_DYN", "launch"), ("TU_RES", "launch"), ("GONG_RES", "launch"), ("DRAGON_DYN", "launch"), ("BOX_DYN", "launch"), ("GAP_BREAK", "launch"), ("COMBO_KING", "launch")]:
        evs = by_kw.get(k, [])
        if k in ("TU_RES", "GONG_RES"):
            evs = [e for e in evs if e["res"] >= 2]
        fn = calc_bottom_stats if mode == "bot" else calc_launch_stats
        reg_map = {r: fn([e for e in evs if e["reg"] == r]) for r in ("20线上暖盘", "20线上分化/冰点", "破20线弱势")}
        half_map = {h: fn([e for e in evs if e["half"] == h]) for h in ("前半段(旧周期)", "后半段(近周期)")}
        mv_map = {m: fn([e for e in evs if e["mv_t"] == m]) for m in ("15~50亿(小盘)", "50~150亿(中盘)", "150~500亿(中大盘)")}
        env_rows.append({"kw": k, "name": KW_CN[k], "mode": mode, "reg": reg_map, "half": half_map, "mv": mv_map})

    # 维度六：阶段二交易衔接 — 固定-3.5%止损 vs 动态ATR止损（仅统计20线上暖盘 + 买法D绿盘低吸）
    stop_ab_rows = []
    for k in ("DI_TO_QI", "QI_DYN", "TU_RES", "GONG_RES", "DRAGON_DYN", "BOX_STATIC", "BOX_DYN", "GAP_BREAK", "COMBO_KING"):
        evs = [e for e in by_kw.get(k, []) if e["reg"] == "20线上暖盘"]
        if k in ("TU_RES", "GONG_RES"):
            evs = [e for e in evs if e["res"] >= 2]
        m_fix, m_dyn = calc_stop_ab(evs)
        stop_ab_rows.append({"kw": k, "name": KW_CN[k], "fix": m_fix, "dyn": m_dyn})

    return {
        "meta": {
            "update_time": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
            "stock_cnt": stock_cnt,
            "total_events": len(all_events),
            "date_range": f"{date_min} ~ {date_max}",
            "split_date": split_date,
            "elapsed_s": round(elapsed_s, 1),
        },
        "bot_table": bot_table,
        "launch_table": launch_table,
        "risk_table": risk_table,
        "res_light_rows": res_light_rows,
        "anatomy": {"di": anatomy_di, "qi": anatomy_qi, "atk": anatomy_atk},
        "ab_pairs": [{"title": t, "mode": m, "a": a, "b": b} for t, m, a, b in ab_pairs],
        "env_rows": env_rows,
        "stop_ab_rows": stop_ab_rows,
    }


HTML_REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>V15.0 全主板数千股 · 关键词精准度解剖与动态校准大验真报告</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #090d16; color: #e2e8f0; padding: 10px; line-height: 1.5; }
    .wrap { max-width: 1520px; margin: 0 auto; }
    .hero { background: linear-gradient(135deg, #131c31, #0b111e); border: 1px solid #26344d; border-radius: 14px; padding: 14px 16px; margin-bottom: 12px; }
    .hero-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }
    h1 { margin: 0; font-size: 18px; color: #facc15; }
    .sub { font-size: 12px; color: #94a3b8; margin-top: 4px; }
    .nav-btns { display: flex; gap: 8px; flex-wrap: wrap; }
    .btn { text-decoration: none; padding: 7px 12px; border-radius: 8px; font-size: 12px; font-weight: 700; display: inline-block; }
    .btn-gold { background: #eab308; color: #0f172a; }
    .btn-blue { background: #1d4ed8; color: #fff; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 10px; }
    @media (max-width: 680px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 9px 10px; text-align: center; }
    .kpi .k { font-size: 11px; color: #94a3b8; }
    .kpi .v { font-size: 18px; font-weight: 800; color: #38bdf8; margin-top: 2px; }
    .sec { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 14px; margin-bottom: 12px; }
    .sec h2 { margin: 0 0 6px 0; font-size: 15px; color: #facc15; }
    .sec .tip { font-size: 11.8px; color: #94a3b8; margin-bottom: 9px; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 9px; }
    table { width: 100%; border-collapse: collapse; min-width: 760px; font-size: 12px; }
    th, td { padding: 7px 8px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #162033; color: #cbd5e1; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; position: sticky; left: 0; background: #131c2e; z-index: 1; font-weight: 700; }
    th:first-child { background: #162033; z-index: 2; }
    .good { color: #4ade80; font-weight: 800; }
    .bad { color: #f87171; font-weight: 800; }
    .warn { color: #fbbf24; font-weight: 800; }
    .hi { color: #38bdf8; font-weight: 800; }
    .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 9px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .ab-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 9px; }
    @media (max-width: 780px) { .ab-grid { grid-template-columns: 1fr; } }
    .ab-card { background: #141d2e; border: 1px solid #26344d; border-radius: 10px; padding: 10px 12px; }
    .ab-t { font-size: 12.8px; font-weight: 800; color: #f8fafc; margin-bottom: 6px; }
    .ab-row { display: flex; justify-content: space-between; font-size: 12px; padding: 4px 0; border-top: 1px dashed #24324a; gap: 8px; flex-wrap: wrap; }
  </style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div class="hero-top">
      <div>
        <h1>🔬 V15.0 全主板数千股 · 关键词精准度解剖与动态校准大验真</h1>
        <div class="sub" id="metaSub">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="btn btn-gold" href="./index.html">← 返回实盘看板</a>
        <a class="btn btn-blue" href="./forward.html">📊 永久前向追踪池</a>
      </div>
    </div>
    <div class="kpi-grid" id="kpiGrid"></div>
  </div>

  <div class="sec">
    <h2>一、全关键词「标得准不准」大样本总检表（先校准准确度，再谈胜率）</h2>
    <div class="tip">不带任何花哨交易假设，直接拿每只股票信号出现后的未来 5日/10日 真实最高价与最低价验真：底看「真止跌率/反弹率」，启与攻看「5日真启动率/10日大肉率/假启深坑率」，落与破看「真逃顶率/误报卖飞率」。</div>
    <div class="tabs">
      <button class="tab active" onclick="showDim1('launch', this)">🚀 启动与进攻关键词（启/突/攻/推/吸/骨架）</button>
      <button class="tab" onclick="showDim1('bot', this)">🟡 底部关键词（底·原版/共振/动态）</button>
      <button class="tab" onclick="showDim1('risk', this)">🛡️ 逃顶与排雷关键词（落/破/撤/雷）</button>
    </div>
    <div class="tbl-box" id="dim1Box"></div>
  </div>

  <div class="sec">
    <h2>二、单图 vs 2图共振 vs 3图共振，以及「不同亮灯数 (0~3 / 4 / 5 / 6灯)」精准度矩阵</h2>
    <div class="tip">一眼验证：哪些关键词必须靠 2~3 图共振？哪些关键词在 5~6 灯最准，哪些（如底/启）在低灯数反而标得更早更准？</div>
    <div class="tbl-box" id="dim2Box"></div>
  </div>

  <div class="sec">
    <h2>三、「真底 vs 假底」「真启 vs 假启」「真突攻 vs 假突攻」驱动因子大解剖</h2>
    <div class="tip">直接拆出到底是什么因子在驱动真信号与假信号的分水岭！差异列（真组 − 假组）越显著，说明该因子是最核心的动态校准抓手。</div>
    <div class="tabs">
      <button class="tab active" onclick="showAnatomy('di', this)">🟡 真底 vs 假底解剖</button>
      <button class="tab" onclick="showAnatomy('qi', this)">🟣 真启 vs 假启解剖</button>
      <button class="tab" onclick="showAnatomy('atk', this)">⚡ 真突攻 vs 假突攻解剖</button>
    </div>
    <div class="tbl-box" id="dim3Box"></div>
  </div>

  <div class="sec">
    <h2>四、静态死门槛 vs 动态自适应门槛 A/B 对照验真</h2>
    <div class="tip">同一批 2 年全主板数据真刀真枪 PK：验证动态流动性、市值分层换手、ATR 动态涨幅、120日箱幅分位、利君式「底→启接力」以及「骨架×共振王炸」到底提升多少。</div>
    <div class="ab-grid" id="dim4Box"></div>
  </div>

  <div class="sec">
    <h2>五、时间段、大盘环境与市值段雷达（哪个时间段/市况最准？）</h2>
    <div class="tip">明确每个关键词在「20线上暖盘 / 分化 / 破20线弱势」、「前半段 vs 后半段」及「小盘 / 中盘 / 中大盘」的真实表现，彻底杜绝跨周期失效。</div>
    <div class="tabs">
      <button class="tab active" onclick="showDim5('reg', this)">🌡️ 按大盘20日线环境</button>
      <button class="tab" onclick="showDim5('half', this)">🗓️ 按时间前后半段</button>
      <button class="tab" onclick="showDim5('mv', this)">🏛️ 按流通市值分层</button>
    </div>
    <div class="tbl-box" id="dim5Box"></div>
  </div>

  <div class="sec">
    <h2>六、阶段二衔接验真：买法D绿盘低吸 + 固定-3.5%止损 vs 动态ATR止损（扣0.20%费用）</h2>
    <div class="tip">仅在大盘站稳 20 日线暖盘环境，按买法 D 次日回踩 -1.5% 绿盘低吸成交，对比卖法 8 固定 -3.5% 止损与动态 clamp(1.2×ATR%, 2.8%, 4.5%) 止损的真实扣费收益。</div>
    <div class="tbl-box" id="dim6Box"></div>
  </div>
</div>

<script>
const R = __REPORT_JSON__;

function clsPct(v, goodHi=true, mid=50) {
  if (v == null) return "";
  if (goodHi) return v >= mid ? "good" : (v < mid - 12 ? "bad" : "warn");
  return v <= mid ? "good" : (v > mid + 12 ? "bad" : "warn");
}
function clsSigned(v) { return v > 0 ? "good" : (v < 0 ? "bad" : ""); }
function fmtS(v) { return (v > 0 ? "+" : "") + Number(v || 0).toFixed(2) + "%"; }

(function renderMeta() {
  const m = R.meta;
  document.getElementById("metaSub").textContent =
    `更新 ${m.update_time} ｜ 覆盖沪深主板(15~500亿) ${m.stock_cnt} 只 ｜ 回测区间 ${m.date_range}（前后切分点 ${m.split_date}） ｜ 耗时 ${m.elapsed_s} 秒`;
  const diToQi = (R.launch_table || []).find(x => x.kw === "DI_TO_QI") || {};
  const combo = (R.launch_table || []).find(x => x.kw === "COMBO_KING") || {};
  const luo = (R.risk_table || []).find(x => x.kw === "LUO_TOP") || {};
  document.getElementById("kpiGrid").innerHTML = `
    <div class="kpi"><div class="k">全主板解剖样本总数</div><div class="v">${m.total_events.toLocaleString()} 笔</div></div>
    <div class="kpi"><div class="k">利君式「底→启接力」5日真启动率</div><div class="v good">${diToQi.launch5 ?? "-"}% (${diToQi.cnt ?? 0}笔)</div></div>
    <div class="kpi"><div class="k">王炸「骨架×共振」5日真启动率</div><div class="v good">${combo.launch5 ?? "-"}% (${combo.cnt ?? 0}笔)</div></div>
    <div class="kpi"><div class="k">「落」字真逃顶准确率</div><div class="v warn">${luo.esc_acc ?? "-"}% (${luo.cnt ?? 0}笔)</div></div>
  `;
})();

function showDim1(kind, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const box = document.getElementById("dim1Box");
  if (kind === "bot") {
    box.innerHTML = `<table><thead><tr>
      <th>底部关键词</th><th>样本数</th><th>真止跌率(10日未破-3.5%)</th><th>10日反弹≥5%概率</th><th>假底深套率(10日≤-6%)</th><th>10日均最高</th><th>10日均最低</th><th>10日收盘均益</th>
    </tr></thead><tbody>${R.bot_table.map(x => `<tr>
      <td>${x.name}</td><td>${x.cnt}</td>
      <td class="${clsPct(x.true_bot, true, 50)}">${x.true_bot}%</td>
      <td class="${clsPct(x.bounce5, true, 48)}">${x.bounce5}%</td>
      <td class="${clsPct(x.crash6, false, 25)}">${x.crash6}%</td>
      <td class="good">+${x.avg_max10}%</td><td class="bad">${x.avg_min10}%</td><td class="${clsSigned(x.avg_ret10)}">${fmtS(x.avg_ret10)}</td>
    </tr>`).join("")}</tbody></table>`;
  } else if (kind === "risk") {
    box.innerHTML = `<table><thead><tr>
      <th>逃顶/排雷关键词</th><th>样本数</th><th>真逃顶率(5日跌≥3%或收跌)</th><th>避开大跌率(5日≤-6%)</th><th>误报卖飞率(5日涨≥5%且收≥3%)</th><th>5日均最低</th><th>5日收盘均变动</th>
    </tr></thead><tbody>${R.risk_table.map(x => `<tr>
      <td>${x.name}</td><td>${x.cnt}</td>
      <td class="${clsPct(x.esc_acc, true, 65)}">${x.esc_acc}%</td>
      <td class="${clsPct(x.save6, true, 30)}">${x.save6}%</td>
      <td class="${clsPct(x.sell_fly, false, 15)}">${x.sell_fly}%</td>
      <td class="warn">${x.avg_min5}%</td><td class="${x.avg_ret5 < 0 ? 'good' : 'bad'}">${fmtS(x.avg_ret5)}</td>
    </tr>`).join("")}</tbody></table>`;
  } else {
    box.innerHTML = `<table><thead><tr>
      <th>启动/进攻关键词</th><th>样本数</th><th>5日真启动率(最高≥5%)</th><th>10日大肉率(最高≥10%)</th><th>假启深坑率(5日最低≤-4%)</th><th>5日均最高</th><th>5日收盘均益</th><th>10日收盘均益</th>
    </tr></thead><tbody>${R.launch_table.map(x => `<tr>
      <td>${x.name}</td><td>${x.cnt}</td>
      <td class="${clsPct(x.launch5, true, 45)}">${x.launch5}%</td>
      <td class="${clsPct(x.wave10, true, 30)}">${x.wave10}%</td>
      <td class="${clsPct(x.trap4, false, 38)}">${x.trap4}%</td>
      <td class="hi">+${x.avg_max5}%</td>
      <td class="${clsSigned(x.avg_ret5)}">${fmtS(x.avg_ret5)}</td>
      <td class="${clsSigned(x.avg_ret10)}">${fmtS(x.avg_ret10)}</td>
    </tr>`).join("")}</tbody></table>`;
  }
}

(function renderDim2() {
  const fmtCell = (obj, mode) => {
    if (!obj || !obj.cnt) return `<span style="color:#64748b">-</span>`;
    if (mode === "bot") return `<span class="${clsPct(obj.true_bot, true, 50)}">止跌${obj.true_bot}%</span><br><span style="font-size:10.5px;color:#94a3b8;">弹${obj.bounce5}% · ${obj.cnt}笔</span>`;
    return `<span class="${clsPct(obj.launch5, true, 45)}">启${obj.launch5}%</span><br><span style="font-size:10.5px;color:#94a3b8;">坑${obj.trap4}% · ${obj.cnt}笔</span>`;
  };
  document.getElementById("dim2Box").innerHTML = `<table><thead><tr>
    <th>关键词</th><th>单图(1图)</th><th>2图共振</th><th>3图满血共振</th><th>0~3灯</th><th>4灯</th><th>5灯</th><th>6灯全亮</th>
  </tr></thead><tbody>${R.res_light_rows.map(r => `<tr>
    <td>${r.name}</td>
    <td>${fmtCell(r.res_slices["1图"], r.mode)}</td>
    <td>${fmtCell(r.res_slices["2图"], r.mode)}</td>
    <td>${fmtCell(r.res_slices["3图"], r.mode)}</td>
    <td>${fmtCell(r.light_slices["0~3灯"], r.mode)}</td>
    <td>${fmtCell(r.light_slices["4灯"], r.mode)}</td>
    <td>${fmtCell(r.light_slices["5灯"], r.mode)}</td>
    <td>${fmtCell(r.light_slices["6灯"], r.mode)}</td>
  </tr>`).join("")}</tbody></table>`;
})();

function showAnatomy(key, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const a = R.anatomy[key];
  const lblMap = { di: ["真底组(未破-3.5%且反弹≥5%)", "假底组(跌破或无反弹)"], qi: ["真启动组(5日涨≥5%且无深坑)", "假启动组(乏力或深坑)"], atk: ["真突攻组(5日涨≥5%且无深坑)", "假突攻组(乏力或深坑)"] };
  const [tl, fl] = lblMap[key];
  document.getElementById("dim3Box").innerHTML = `<table><thead><tr>
    <th>驱动因子名称</th><th>${tl} (${a.true_cnt}笔)</th><th>${fl} (${a.false_cnt}笔)</th><th>真组 − 假组 差值</th>
  </tr></thead><tbody>${a.rows.map(r => `<tr>
    <td>${r.name}</td><td class="hi">${r.true_avg}</td><td style="color:#94a3b8;">${r.false_avg}</td>
    <td class="${r.diff > 0 ? 'good' : (r.diff < 0 ? 'warn' : '')}">${r.diff > 0 ? '+' : ''}${r.diff}</td>
  </tr>`).join("")}</tbody></table>`;
}

(function renderDim4() {
  document.getElementById("dim4Box").innerHTML = R.ab_pairs.map(p => {
    const isBot = p.mode === "bot";
    const lineA = isBot
      ? `样本 ${p.a.cnt} ｜ 止跌 <b>${p.a.true_bot}%</b> ｜ 反弹≥5% <b>${p.a.bounce5}%</b> ｜ 深套 <b>${p.a.crash6}%</b>`
      : `样本 ${p.a.cnt} ｜ 5日真启 <b>${p.a.launch5}%</b> ｜ 10日大肉 <b>${p.a.wave10}%</b> ｜ 深坑 <b>${p.a.trap4}%</b> ｜ 5日均益 <b>${fmtS(p.a.avg_ret5)}</b>`;
    const lineB = isBot
      ? `样本 ${p.b.cnt} ｜ 止跌 <b class="good">${p.b.true_bot}%</b> ｜ 反弹≥5% <b class="good">${p.b.bounce5}%</b> ｜ 深套 <b class="warn">${p.b.crash6}%</b>`
      : `样本 ${p.b.cnt} ｜ 5日真启 <b class="good">${p.b.launch5}%</b> ｜ 10日大肉 <b class="good">${p.b.wave10}%</b> ｜ 深坑 <b class="warn">${p.b.trap4}%</b> ｜ 5日均益 <b class="${clsSigned(p.b.avg_ret5)}">${fmtS(p.b.avg_ret5)}</b>`;
    return `<div class="ab-card"><div class="ab-t">${p.title}</div>
      <div class="ab-row"><span style="color:#94a3b8;">A·基准/静态：</span><span>${lineA}</span></div>
      <div class="ab-row"><span class="hi">B·动态/进阶：</span><span>${lineB}</span></div>
    </div>`;
  }).join("");
})();

function showDim5(sliceType, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const cols = sliceType === "reg" ? ["20线上暖盘", "20线上分化/冰点", "破20线弱势"]
    : (sliceType === "half" ? ["前半段(旧周期)", "后半段(近周期)"] : ["15~50亿(小盘)", "50~150亿(中盘)", "150~500亿(中大盘)"]);
  const fmt = (o, mode) => {
    if (!o || !o.cnt) return `<span style="color:#64748b">-</span>`;
    if (mode === "bot") return `<span class="${clsPct(o.true_bot, true, 50)}">止跌${o.true_bot}%</span> / 弹${o.bounce5}%<br><span style="font-size:10.5px;color:#94a3b8;">10日${fmtS(o.avg_ret10)} · ${o.cnt}笔</span>`;
    return `<span class="${clsPct(o.launch5, true, 45)}">真启${o.launch5}%</span> / 坑${o.trap4}%<br><span style="font-size:10.5px;color:#94a3b8;">5日${fmtS(o.avg_ret5)} · ${o.cnt}笔</span>`;
  };
  document.getElementById("dim5Box").innerHTML = `<table><thead><tr>
    <th>关键词</th>${cols.map(c => `<th>${c}</th>`).join("")}
  </tr></thead><tbody>${R.env_rows.map(r => `<tr>
    <td>${r.name}</td>${cols.map(c => `<td>${fmt(r[sliceType][c], r.mode)}</td>`).join("")}
  </tr>`).join("")}</tbody></table>`;
}

(function renderDim6() {
  document.getElementById("dim6Box").innerHTML = `<table><thead><tr>
    <th>关键词（20线上暖盘·买法D绿盘低吸）</th><th>成交笔数</th>
    <th>固定-3.5%胜率</th><th>固定-3.5%扣费均益</th><th>固定盈亏比</th>
    <th>动态ATR胜率</th><th>动态ATR扣费均益</th><th>动态盈亏比</th>
  </tr></thead><tbody>${R.stop_ab_rows.map(r => `<tr>
    <td>${r.name}</td><td>${r.fix.cnt}</td>
    <td>${r.fix.win}%</td><td class="${clsSigned(r.fix.avg)}">${fmtS(r.fix.avg)}</td><td>${r.fix.pl}</td>
    <td>${r.dyn.win}%</td><td class="${clsSigned(r.dyn.avg)}">${fmtS(r.dyn.avg)}</td><td class="hi">${r.dyn.pl}</td>
  </tr>`).join("")}</tbody></table>`;
})();

showDim1("launch");
showAnatomy("di");
showDim5("reg");
</script>
</body>
</html>
"""


def main():
    t0 = time.time()
    print(f"🚀 启动 V15.0 全主板关键词精准度解剖与动态校准大验真（上限 {BT_MAX_STOCKS} 只 · {BT_DAYS} 日）...", flush=True)

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return

    # 严格因果计算每日上证 20 日均线多空状态
    idx_dates = sorted(idx_map.keys())
    idx_closes = [float(idx_map[d][4]) for d in idx_dates]
    sh_bull20_map = {}
    for idx_i, d in enumerate(idx_dates):
        if idx_i < 19:
            sh_bull20_map[d] = True
        else:
            ma20 = sum(idx_closes[idx_i - 19:idx_i + 1]) / 20.0
            sh_bull20_map[d] = bool(idx_closes[idx_i] >= ma20)

    v98.preload_peer_benchmarks(days=BT_DAYS)
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)

    pool_q = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if 15.0 <= mv <= 500.0 and q.get("close", 0.0) >= 2.2:
            pool_q.append(q)

    random.Random(42).shuffle(pool_q)
    target_q = pool_q[:BT_MAX_STOCKS]
    split_date = idx_dates[len(idx_dates) // 2] if len(idx_dates) >= 20 else idx_info["date"]
    date_min = idx_dates[min(65, len(idx_dates) - 1)] if idx_dates else ""
    date_max = idx_dates[-1] if idx_dates else ""
    print(f"沪深主板 15~500亿 有效标的 {len(pool_q)} 只，本次抽取 {len(target_q)} 只并行回溯（切分点 {split_date}）...", flush=True)

    all_events = []
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_single_stock_events, q, idx_map, sh_bull20_map, split_date) for q in target_q]
        for fut in as_completed(futs):
            try:
                evs = fut.result()
                if evs:
                    all_events.extend(evs)
            except Exception:
                pass
            done_cnt += 1
            if done_cnt % 250 == 0 or done_cnt == len(target_q):
                print(f"  进度：{done_cnt}/{len(target_q)} 只 ｜ 累计解剖关键词事件 {len(all_events)} 笔（耗时 {time.time() - t0:.1f}s）", flush=True)

    report = build_report_data(all_events, len(target_q), date_min, date_max, split_date, time.time() - t0)
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    html = HTML_REPORT_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V15.0 关键词精准度解剖大报告已生成：{HTML_OUT}（共 {len(all_events)} 笔样本，耗时 {time.time() - t0:.1f} 秒）", flush=True)


if __name__ == "__main__":
    main()