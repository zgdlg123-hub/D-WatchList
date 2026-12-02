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

# 超短 1~5 日解剖核心关键词池
SHORT_KW_ORDER = [
    "QI_RES23",
    "DI_TO_QI",
    "TU_RES23",
    "GONG_RES23",
    "TUI_RES23",
    "XI_RES23",
    "LOW_LAMP_RES23",
    "HIGH_LAMP_RES23",
    "DRAGON_DYN",
    "BOX_DYN",
    "GAP_BREAK",
    "COMBO_KING",
]

SHORT_KW_CN = {
    "QI_RES23": "🟣 启/底启（2~3图共振）",
    "DI_TO_QI": "🔥 底→启接力（1~5日利君式）",
    "TU_RES23": "🔵 突（2~3图共振）",
    "GONG_RES23": "🔴 攻（2~3图共振）",
    "TUI_RES23": "🩵 推（2~3图共振）",
    "XI_RES23": "🟡 吸（2~3图共振）",
    "LOW_LAMP_RES23": "⚡ 低灯拐点（0~4灯+2~3图好字）",
    "HIGH_LAMP_RES23": "🔥 高灯加速（5~6灯+2~3图好字）",
    "DRAGON_DYN": "🚀 低位强板（动态换手/流动）",
    "BOX_DYN": "📦 箱体倍阳（动态120日分位）",
    "GAP_BREAK": "⚡ 低位突破缺口",
    "COMBO_KING": "👑 王炸叠加（箱体/缺口×共振）",
}

SM_STRATS = [
    ("SM_ALL_GOOD", "🌟 全好词共振(启/突/攻/推/吸·不限灯)"),
    ("SM_LOW_LAMP", "⚡ 低灯抢拐点(0~4灯+2~3图好字)"),
    ("SM_HIGH_LAMP", "🔥 高灯做加速(5~6灯+2~3图好字)"),
    ("SM_DI_TO_QI", "🟣 利君式底→启(2~3图底后1~5日出启)"),
    ("SM_DRAGON_DYN", "🚀 低位强板(动态换手/流动)"),
    ("SM_BOX_GAP", "📦 冠军骨架(动态箱体倍阳/突破缺口)"),
]

RISK_KW_ORDER = ["LEI_MINE", "LUO_TOP", "CHE_EXIT", "PO_BRK"]
RISK_KW_CN = {
    "LEI_MINE": "💣 雷（诱多/高开低走排雷）",
    "LUO_TOP": "🟣 落（高位派发逃顶字）",
    "CHE_EXIT": "🩵 撤（资金断流撤退字）",
    "PO_BRK": "🟢 破（破生命线排雷字）",
}


def _sf(v, d=0.0):
    try:
        f = float(v)
        return d if (np.isnan(f) or np.isinf(f)) else f
    except Exception:
        return d


def _light_band(ln):
    if ln <= 3:
        return "0~3灯(低灯拐点)"
    if ln == 4:
        return "4灯(半亮蓄势)"
    return "5~6灯(高灯多头)"


def _sim_state_machine_on_stock(s, good_mask, bad_mask, sh_bull20_arr, split_idx, max_hold_days=5, stop_pct=None, bull20_only=False):
    """
    严格因果「好词进 → 没出差词一直吃 → 见差词立刻清仓空仓 → 等下次好词再进」状态机模拟：
    - 入场：信号日非涨停则按当日收盘 C[i] 买（尾盘确认）；若信号日涨停买不到，按次日开盘 O[i+1] 买（非一字板且开盘在-4%~+6%）。
    - 出场（严格遵循 A 股 T+1）：买入后从次日 k = buy_bar + 1 开始逐日监控：
        1) 若设 stop_pct（如 3.5%）：盘中最低 L[k] <= entry*(1-stop_pct/100) 立刻止损离场；
        2) 若当日出现差词 bad_mask[k]：按当日收盘 C[k] 确认清仓（或 T+1 防守退出），立刻进入空仓态；
        3) 若 max_hold_days > 0 且持仓达到 max_hold_days 天未出差词：当日收盘落袋离场。
    - 空仓期记录：若在空仓期间出现过差词，标记 after_bad=True 并记录沉淀天数，验证「差词空仓后再启」是否更准！
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    zt = s["zt"]
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]

    trades = []
    pos = False
    entry = 0.0
    buy_bar = -1
    entry_sig_bar = -1
    entry_after_bad = False
    entry_cool_days = 0
    entry_bull20 = True
    entry_half = 0

    last_bad_bar = -999
    had_bad_since_flat = False

    i = 65
    while i < n - 2:
        if not pos:
            if bad_mask[i]:
                last_bad_bar = i
                had_bad_since_flat = True
            if good_mask[i] and (not bad_mask[i]):
                if bull20_only and (not sh_bull20_arr[i]):
                    i += 1
                    continue
                # 确定真实可成交买入日与价格
                if bool(zt[i]):
                    # 涨停日尾盘买不到，看次日开盘
                    nb = i + 1
                    if nb >= n - 1:
                        break
                    o1, l1, zt1, op1 = float(O[nb]), float(L[nb]), float(zt_p[nb]), float(open_pct[nb])
                    if o1 <= 0 or (zt1 > 0 and l1 >= zt1 - 1e-4) or op1 > 6.0 or op1 < -4.0:
                        i += 1
                        continue
                    buy_bar = nb
                    entry = o1
                else:
                    c0 = float(C[i])
                    if c0 <= 0:
                        i += 1
                        continue
                    buy_bar = i
                    entry = c0

                pos = True
                entry_sig_bar = i
                entry_after_bad = bool(had_bad_since_flat and (i - last_bad_bar) >= 2)
                entry_cool_days = (i - last_bad_bar) if had_bad_since_flat else 0
                entry_bull20 = bool(sh_bull20_arr[i])
                entry_half = 0 if i < split_idx else 1
                i = buy_bar + 1
                continue
            i += 1
        else:
            # 持仓态：i >= buy_bar + 1（严格满足 A 股 T+1）
            hold_days = i - buy_bar
            o_i, h_i, l_i, c_i = float(O[i]), float(H[i]), float(L[i]), float(C[i])
            exit_px = None
            exit_reason = ""

            if stop_pct is not None:
                stop_px = round(entry * (1.0 - stop_pct / 100.0), 2)
                if l_i <= stop_px:
                    exit_px = min(o_i, stop_px)
                    exit_reason = "止损"

            if exit_px is None and bad_mask[i]:
                exit_px = c_i
                exit_reason = "差词清仓"

            if exit_px is None and max_hold_days > 0 and hold_days >= max_hold_days:
                exit_px = c_i
                exit_reason = f"满{max_hold_days}日清"

            if exit_px is None and i >= n - 2:
                exit_px = c_i
                exit_reason = "期末平仓"

            if exit_px is not None:
                ret = round((exit_px / entry - 1.0) * 100.0 - FEE_PCT, 2)
                peak_hi = float(np.max(H[buy_bar + 1:i + 1]))
                max_up = round((peak_hi / entry - 1.0) * 100.0 - FEE_PCT, 2)
                trades.append({
                    "ret": ret,
                    "hold": hold_days,
                    "max_up": max_up,
                    "reason": exit_reason,
                    "after_bad": entry_after_bad,
                    "cool": entry_cool_days,
                    "bull20": entry_bull20,
                    "half": entry_half,
                })
                pos = False
                if bad_mask[i]:
                    last_bad_bar = i
                    had_bad_since_flat = True
                else:
                    had_bad_since_flat = False
                i += 1
                continue
            i += 1

    return trades


def analyze_stock_v151(q, idx_map, sh_bull20_map, split_date):
    """单只股票全量 2 年超短 1~5 日剖析 + 四指标解耦矩阵 + 状态机模拟（修复 chip_lookback=BT_DAYS）"""
    df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
    if df.empty or len(df) < 95:
        return None
    mv = float(q.get("float_mv") or 50.0)
    if mv < 15.0 or mv > 500.0:
        return None
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=BT_DAYS)
    # 关键修复：chip_lookback=BT_DAYS，彻底解决前半段(旧周期)获利盘默认50导致底信号为0的Bug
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
        chip_lookback=BT_DAYS,
    )
    n = s["n"]
    if n < 90:
        return None

    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)
    dyn_turn_cap = v98.calc_dynamic_turn_cap(mv)

    sh_bull20_arr = np.array([bool(sh_bull20_map.get(d, True)) for d in dates], dtype=bool)
    split_idx = 0
    for idx_d, d in enumerate(dates):
        if d >= split_date:
            split_idx = idx_d
            break

    # 三图字共振序列
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    gong_cnt = s["m_gong"].astype(int) + s["zj_gong"].astype(int) + s["rs_gong"].astype(int)
    tui_cnt = s["m_tui"].astype(int) + s["zj_tui"].astype(int) + s["rs_tui"].astype(int)
    xi_cnt = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
    di_cnt = s["di_res_cnt"]
    qi_cnt = s["qi_res_cnt"]

    # 差词掩码（用于状态机逃顶与空仓过滤）
    bad_lei = s["r_lei"].astype(bool)
    bad_luo = (s["m_luo"] | s["zj_luo"] | s["r_luo"]).astype(bool)
    bad_che = (s["zj_che"] | s["r_che"]).astype(bool)
    bad_po = (s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)
    bad_all = bad_lei | bad_luo | bad_che | bad_po
    bad_core = bad_lei | bad_luo | bad_po  # 对比：去掉偏敏感的「撤」是否减少卖飞

    # 好词掩码（用于状态机入场）
    sm_all_good = np.zeros(n, dtype=bool)
    sm_low_lamp = np.zeros(n, dtype=bool)
    sm_high_lamp = np.zeros(n, dtype=bool)
    sm_di_to_qi = np.zeros(n, dtype=bool)
    sm_dragon_dyn = np.zeros(n, dtype=bool)
    sm_box_gap = np.zeros(n, dtype=bool)

    short_events = []
    matrix_events = []
    risk_events = []

    for i in range(65, n - 6):
        c_i = float(C[i])
        if c_i < 2.2:
            continue
        is_zt_i = bool(s["zt"][i])
        ln = int(s["lights"][i])
        lband = _light_band(ln)
        bull20_i = bool(sh_bull20_arr[i])
        half_i = 0 if i < split_idx else 1
        est_amt = _sf(s["est_amt"][i], 0.0)
        pct_v = _sf(s["pct"][i], 0.0)
        vr5_v = _sf(s["vr5"][i], 1.0)
        ushd = _sf(s["upper_shd"][i], 0.0) * 100.0
        p250 = _sf(s["pos_250"][i], 50.0)

        # 真实可成交基准（非涨停按尾盘 C[i] 买，次日起为 T+1..T+5；涨停按次日非一字开盘 O[i+1] 买，次日起为 T+1..T+5）
        if is_zt_i:
            b_bar = i + 1
            if b_bar + 5 >= n:
                continue
            o1, l1, zt1, op1 = float(O[b_bar]), float(L[b_bar]), float(s["zt_price"][b_bar]), float(s["open_pct"][b_bar])
            can_buy = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4)) and (-4.0 <= op1 <= 6.0)
            entry_px = o1 if can_buy else 0.0
        else:
            b_bar = i
            can_buy = True
            entry_px = c_i

        # 计算 T+1 / T+2 / T+3 / T+4 / T+5 逐日扣费收益与摸高/深坑
        if can_buy and entry_px > 0 and (b_bar + 5 < n):
            d_rets = [round((float(C[b_bar + d]) / entry_px - 1.0) * 100.0 - FEE_PCT, 2) for d in range(1, 6)]
            hi3 = float(np.max(H[b_bar + 1:b_bar + 4]))
            hi5 = float(np.max(H[b_bar + 1:b_bar + 6]))
            lo3 = float(np.min(L[b_bar + 1:b_bar + 4]))
            lo5 = float(np.min(L[b_bar + 1:b_bar + 6]))
            max3 = round((hi3 / entry_px - 1.0) * 100.0 - FEE_PCT, 2)
            max5 = round((hi5 / entry_px - 1.0) * 100.0 - FEE_PCT, 2)
            min3 = round((lo3 / entry_px - 1.0) * 100.0, 2)
            min5 = round((lo5 / entry_px - 1.0) * 100.0, 2)
        else:
            d_rets = None

        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        go_i = int(gong_cnt[i])
        tu2_i = int(tui_cnt[i])
        xi_i = int(xi_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2

        max_good_res = max(qi_i, tu_i, go_i, tu2_i, xi_i)

        # 构建状态机好词掩码（仅需动态流动性过线）
        if max_good_res >= 2 and est_amt >= dyn_liq_floor:
            sm_all_good[i] = True
            if ln <= 4:
                sm_low_lamp[i] = True
            else:
                sm_high_lamp[i] = True
        if qi_i >= 2 and prev_di2 and est_amt >= dyn_liq_floor:
            sm_di_to_qi[i] = True

        # 动态低位强板
        dragon_hit = False
        if is_zt_i and ln >= 5 and _sf(s["gain60"][i], 99.0) < 35.0 and int(s["zt_cnt5"][i]) <= 2:
            r_drg = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, mv=mv)
            if r_drg.get("passed") and est_amt >= dyn_liq_floor and _sf(s["real_turn"][i]) <= dyn_turn_cap:
                dragon_hit = True
                sm_dragon_dyn[i] = True

        # 动态箱体倍阳 & 突破缺口
        box_dyn_hit = False
        q35_val = _sf(s["box_amp20_q35"][i], 14.5)
        dyn_amp_cap = min(max(q35_val, 11.0), 16.5)
        if (not v98._has_common_fatal_risk(s, i)) and (not is_zt_i) and (not s["big_press"][i]) and (not s["sys_crash"][i]):
            if est_amt >= dyn_liq_floor and _sf(s["gain60"][i], 99.0) < 35.0 and p250 <= 65.0 and c_i >= _sf(s["ma60"][i], c_i):
                prev_h20 = float(np.max(H[i - 20:i]))
                prev_l20 = float(np.min(L[i - 20:i]))
                if prev_l20 > 0:
                    ba20 = (prev_h20 - prev_l20) / prev_l20 * 100.0
                    if ba20 <= dyn_amp_cap and _sf(s["ma_glue"][i - 1], 20.0) <= 9.0:
                        if c_i > prev_h20 * 1.002 and c_i > float(O[i]) and bool(s["vwap_hold"][i]) and (3.2 <= pct_v <= 8.2) and (1.55 <= vr5_v <= 4.5) and ushd < 30.0:
                            box_dyn_hit = True

        r_gap = v13.eval_gap_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        gap_hit = bool(r_gap.get("passed"))
        if box_dyn_hit or gap_hit:
            sm_box_gap[i] = True

        # 记录超短 1~5 日解剖样本
        if d_rets is not None:
            def _add_short(k_name):
                short_events.append((k_name, bull20_i, half_i, d_rets[0], d_rets[1], d_rets[2], d_rets[3], d_rets[4], max3, max5, min3, min5))

            if qi_i >= 2 and est_amt >= dyn_liq_floor:
                _add_short("QI_RES23")
            if qi_i >= 2 and prev_di2 and est_amt >= dyn_liq_floor:
                _add_short("DI_TO_QI")
            if tu_i >= 2:
                _add_short("TU_RES23")
            if go_i >= 2:
                _add_short("GONG_RES23")
            if tu2_i >= 2:
                _add_short("TUI_RES23")
            if xi_i >= 2:
                _add_short("XI_RES23")
            if max_good_res >= 2 and est_amt >= dyn_liq_floor:
                _add_short("LOW_LAMP_RES23" if ln <= 4 else "HIGH_LAMP_RES23")
            if dragon_hit:
                _add_short("DRAGON_DYN")
            if box_dyn_hit:
                _add_short("BOX_DYN")
            if gap_hit:
                _add_short("GAP_BREAK")
            if (box_dyn_hit or gap_hit) and max_good_res >= 2:
                _add_short("COMBO_KING")

            # 四指标解耦矩阵样本（1/2/3图字共振 × 0~3/4/5~6灯）
            for m_kw, m_cnt in [("启", qi_i), ("突", tu_i), ("攻", go_i), ("推", tu2_i), ("吸", xi_i)]:
                if m_cnt >= 1:
                    matrix_events.append((m_kw, m_cnt, lband, bull20_i, d_rets[0], d_rets[1], d_rets[2], d_rets[4], max3, max5, min3))

        # 差词 1~3 日超短逃顶精准度检验
        if i + 3 < n:
            hi3_r = float(np.max(H[i + 1:i + 4]))
            lo3_r = float(np.min(L[i + 1:i + 4]))
            c1_r = round((float(C[i + 1]) / c_i - 1.0) * 100.0, 2)
            c3_r = round((float(C[i + 3]) / c_i - 1.0) * 100.0, 2)
            mx3_r = round((hi3_r / c_i - 1.0) * 100.0, 2)
            mn3_r = round((lo3_r / c_i - 1.0) * 100.0, 2)
            for rk, rflag in [("LEI_MINE", bad_lei[i]), ("LUO_TOP", bad_luo[i]), ("CHE_EXIT", bad_che[i]), ("PO_BRK", bad_po[i])]:
                if bool(rflag):
                    risk_events.append((rk, c1_r, c3_r, mx3_r, mn3_r))

    # 运行 6 套入场 × 4 套出场状态机模拟（全量 + 仅20线上暖盘）
    sm_masks = {
        "SM_ALL_GOOD": sm_all_good,
        "SM_LOW_LAMP": sm_low_lamp,
        "SM_HIGH_LAMP": sm_high_lamp,
        "SM_DI_TO_QI": sm_di_to_qi,
        "SM_DRAGON_DYN": sm_dragon_dyn,
        "SM_BOX_GAP": sm_box_gap,
    }
    sm_results = {}
    for sk, mask in sm_masks.items():
        # A: 纯状态机(见差词才走, 不设天数上限)
        t_pure = _sim_state_machine_on_stock(s, mask, bad_all, sh_bull20_arr, split_idx, max_hold_days=0, stop_pct=None)
        # B: 超短状态机(见差词走, 最多5天封顶)
        t_5d = _sim_state_machine_on_stock(s, mask, bad_all, sh_bull20_arr, split_idx, max_hold_days=5, stop_pct=None)
        # C: 超短状态机 + -3.5%紧止损双保险
        t_5d_stop = _sim_state_machine_on_stock(s, mask, bad_all, sh_bull20_arr, split_idx, max_hold_days=5, stop_pct=3.5)
        # D: 核心差词(仅雷/落/破，去掉偏敏感的撤) + 5天封顶
        t_5d_core = _sim_state_machine_on_stock(s, mask, bad_core, sh_bull20_arr, split_idx, max_hold_days=5, stop_pct=None)
        sm_results[sk] = {"pure": t_pure, "d5": t_5d, "d5_stop": t_5d_stop, "d5_core": t_5d_core}

    return {"short": short_events, "matrix": matrix_events, "risk": risk_events, "sm": sm_results}


def _calc_daily_15(rows):
    """统计 T+1 ~ T+5 逐日扣费均益、胜率、3日/5日摸高与最佳落袋天"""
    cnt = len(rows)
    if cnt == 0:
        return {
            "cnt": 0, "d1": 0.0, "w1": 0.0, "d2": 0.0, "w2": 0.0,
            "d3": 0.0, "w3": 0.0, "d4": 0.0, "w4": 0.0, "d5": 0.0, "w5": 0.0,
            "pop3": 0.0, "pop5": 0.0, "pit3": 0.0, "avg_max5": 0.0, "best_day": "-",
        }
    arr = np.array([[r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10]] for r in rows], dtype=float)
    avgs = [round(float(np.mean(arr[:, k])), 2) for k in range(5)]
    wins = [round(float(np.mean(arr[:, k] > 0.0)) * 100.0, 1) for k in range(5)]
    best_idx = int(np.argmax(avgs))
    return {
        "cnt": cnt,
        "d1": avgs[0], "w1": wins[0],
        "d2": avgs[1], "w2": wins[1],
        "d3": avgs[2], "w3": wins[2],
        "d4": avgs[3], "w4": wins[3],
        "d5": avgs[4], "w5": wins[4],
        "pop3": round(float(np.mean(arr[:, 5] >= 3.0)) * 100.0, 1),
        "pop5": round(float(np.mean(arr[:, 6] >= 5.0)) * 100.0, 1),
        "pit3": round(float(np.mean(arr[:, 7] <= -3.5)) * 100.0, 1),
        "avg_max5": round(float(np.mean(arr[:, 6])), 2),
        "best_day": f"T+{best_idx + 1} ({avgs[best_idx]:+.2f}%)",
    }


def _calc_sm_stats(trades):
    cnt = len(trades)
    if cnt == 0:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "pl": 0.0, "avg_hold": 0.0, "pop5": 0.0, "bad_exit_pct": 0.0}
    rets = np.array([t["ret"] for t in trades], dtype=float)
    holds = np.array([t["hold"] for t in trades], dtype=float)
    maxups = np.array([t["max_up"] for t in trades], dtype=float)
    wins = rets[rets > 0]
    losses = rets[rets <= 0]
    aw = float(np.mean(wins)) if len(wins) else 0.0
    al = float(np.mean(np.abs(losses))) if len(losses) else 0.0
    pl = round(aw / al, 2) if al > 1e-6 else (9.99 if aw > 0 else 0.0)
    bad_ex = sum(1 for t in trades if t["reason"] == "差词清仓")
    return {
        "cnt": cnt,
        "win": round(float(np.mean(rets > 0)) * 100.0, 1),
        "avg": round(float(np.mean(rets)), 2),
        "pl": pl,
        "avg_hold": round(float(np.mean(holds)), 1),
        "pop5": round(float(np.mean(maxups >= 5.0)) * 100.0, 1),
        "bad_exit_pct": round(bad_ex / cnt * 100.0, 1),
    }


def build_report_v151(all_short, all_matrix, all_risk, sm_agg, stock_cnt, date_min, date_max, split_date, elapsed_s):
    # 维度一：1~5 日逐日盈利曲线（全天候 vs 仅20线上暖盘）
    by_s = {}
    for r in all_short:
        by_s.setdefault(r[0], []).append(r)

    daily_all = [{"kw": k, "name": SHORT_KW_CN[k], **_calc_daily_15(by_s.get(k, []))} for k in SHORT_KW_ORDER]
    daily_bull = [{"kw": k, "name": SHORT_KW_CN[k], **_calc_daily_15([r for r in by_s.get(k, []) if r[1]])} for k in SHORT_KW_ORDER]
    daily_half = [
        {
            "kw": k, "name": SHORT_KW_CN[k],
            "h1": _calc_daily_15([r for r in by_s.get(k, []) if r[2] == 0 and r[1]]),
            "h2": _calc_daily_15([r for r in by_s.get(k, []) if r[2] == 1 and r[1]]),
        }
        for k in SHORT_KW_ORDER
    ]

    # 维度二：状态机实战对照（纯差词走 vs 5天封顶 vs 5天+紧止损 vs 去撤核词；全天候 vs 20线上）
    sm_rows_all = []
    sm_rows_bull = []
    reentry_ab = []
    for sk, sname in SM_STRATS:
        d = sm_agg[sk]
        sm_rows_all.append({
            "key": sk, "name": sname,
            "pure": _calc_sm_stats(d["pure"]),
            "d5": _calc_sm_stats(d["d5"]),
            "d5_stop": _calc_sm_stats(d["d5_stop"]),
            "d5_core": _calc_sm_stats(d["d5_core"]),
        })
        sm_rows_bull.append({
            "key": sk, "name": sname,
            "pure": _calc_sm_stats([t for t in d["pure"] if t["bull20"]]),
            "d5": _calc_sm_stats([t for t in d["d5"] if t["bull20"]]),
            "d5_stop": _calc_sm_stats([t for t in d["d5_stop"] if t["bull20"]]),
            "d5_core": _calc_sm_stats([t for t in d["d5_core"] if t["bull20"]]),
            "h1": _calc_sm_stats([t for t in d["d5_stop"] if t["bull20"] and t["half"] == 0]),
            "h2": _calc_sm_stats([t for t in d["d5_stop"] if t["bull20"] and t["half"] == 1]),
        })
        # 专门验证：经历「差词空仓冷却≥2天后再出好词」vs「未经过差词空仓直接买」
        b_trades = [t for t in d["d5_stop"] if t["bull20"]]
        reentry_ab.append({
            "key": sk, "name": sname,
            "after_bad": _calc_sm_stats([t for t in b_trades if t["after_bad"]]),
            "normal": _calc_sm_stats([t for t in b_trades if not t["after_bad"]]),
        })

    # 维度三：四指标解耦共振矩阵（图1/2/4字共振数 × 图3六灯分层，仅20线上暖盘）
    matrix_rows = []
    for kw_cn in ("启", "突", "攻", "推", "吸"):
        sub_kw = [m for m in all_matrix if m[0] == kw_cn and m[3]]
        cells = {}
        for r_lbl, r_cond in [("单图(1图)", lambda c: c == 1), ("2~3图共振", lambda c: c >= 2)]:
            for l_lbl in ("0~3灯(低灯拐点)", "4灯(半亮蓄势)", "5~6灯(高灯多头)"):
                grp = [m for m in sub_kw if r_cond(m[1]) and m[2] == l_lbl]
                ckey = f"{r_lbl}|{l_lbl}"
                if grp:
                    arr = np.array([[x[4], x[5], x[6], x[7], x[8], x[9], x[10]] for x in grp], dtype=float)
                    cells[ckey] = {
                        "cnt": len(grp),
                        "d1": round(float(np.mean(arr[:, 0])), 2),
                        "d2": round(float(np.mean(arr[:, 1])), 2),
                        "d3": round(float(np.mean(arr[:, 2])), 2),
                        "d5": round(float(np.mean(arr[:, 3])), 2),
                        "pop3": round(float(np.mean(arr[:, 4] >= 3.0)) * 100.0, 1),
                        "pit3": round(float(np.mean(arr[:, 6] <= -3.5)) * 100.0, 1),
                    }
                else:
                    cells[ckey] = {"cnt": 0, "d1": 0.0, "d2": 0.0, "d3": 0.0, "d5": 0.0, "pop3": 0.0, "pit3": 0.0}
        matrix_rows.append({"kw": kw_cn, "cells": cells})

    # 维度四：差词 1~3 日超短逃顶精准度
    by_r = {}
    for x in all_risk:
        by_r.setdefault(x[0], []).append(x)
    risk_rows = []
    for rk in RISK_KW_ORDER:
        grp = by_r.get(rk, [])
        if grp:
            arr = np.array([[x[1], x[2], x[3], x[4]] for x in grp], dtype=float)
            risk_rows.append({
                "kw": rk, "name": RISK_KW_CN[rk], "cnt": len(grp),
                "dn1_rate": round(float(np.mean(arr[:, 0] < 0.0)) * 100.0, 1),
                "esc3_rate": round(float(np.mean((arr[:, 3] <= -2.5) | (arr[:, 1] < 0.0))) * 100.0, 1),
                "save4_rate": round(float(np.mean(arr[:, 3] <= -4.0)) * 100.0, 1),
                "fly3_rate": round(float(np.mean((arr[:, 2] >= 4.0) & (arr[:, 1] >= 2.0))) * 100.0, 1),
                "avg_c1": round(float(np.mean(arr[:, 0])), 2),
                "avg_c3": round(float(np.mean(arr[:, 1])), 2),
            })
        else:
            risk_rows.append({"kw": rk, "name": RISK_KW_CN[rk], "cnt": 0, "dn1_rate": 0.0, "esc3_rate": 0.0, "save4_rate": 0.0, "fly3_rate": 0.0, "avg_c1": 0.0, "avg_c3": 0.0})

    return {
        "meta": {
            "update_time": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
            "stock_cnt": stock_cnt,
            "short_events": len(all_short),
            "risk_events": len(all_risk),
            "date_range": f"{date_min} ~ {date_max}",
            "split_date": split_date,
            "elapsed_s": round(elapsed_s, 1),
        },
        "daily_all": daily_all,
        "daily_bull": daily_bull,
        "daily_half": daily_half,
        "sm_rows_all": sm_rows_all,
        "sm_rows_bull": sm_rows_bull,
        "reentry_ab": reentry_ab,
        "matrix_rows": matrix_rows,
        "risk_rows": risk_rows,
    }



def build_ai_static_digest_html(report):
    """生成纯静态HTML数据总表（不依赖JS渲染），供网页抓取与AI直接100%读取全部精确数据"""
    m = report["meta"]
    lines = []
    lines.append(f"<h3>[V15.1 完整静态数据总表] 更新:{m['update_time']} | 股票:{m['stock_cnt']}只 | 区间:{m['date_range']} | 切分:{m['split_date']} | 超短样本:{m['short_events']} | 差词样本:{m['risk_events']}</h3>")

    def _fmt(v):
        return f"{float(v or 0.0):+.2f}%"

    # 维度一：1~5日逐日盈利曲线
    lines.append("<h4>[维度1A: 20线上暖盘·T+1至T+5逐日扣费均益与胜率]</h4><ul>")
    for x in report["daily_bull"]:
        lines.append(
            f"<li>{x['name']} | 样本{x['cnt']} | T1:{_fmt(x['d1'])}(胜{x['w1']}%) | T2:{_fmt(x['d2'])}(胜{x['w2']}%) | "
            f"T3:{_fmt(x['d3'])}(胜{x['w3']}%) | T4:{_fmt(x['d4'])}(胜{x['w4']}%) | T5:{_fmt(x['d5'])}(胜{x['w5']}%) | "
            f"3日摸3%:{x['pop3']}% | 3日坑-3.5%:{x['pit3']}% | 最佳:{x['best_day']}</li>"
        )
    lines.append("</ul><h4>[维度1B: 全天候·T+1至T+5逐日扣费均益]</h4><ul>")
    for x in report["daily_all"]:
        lines.append(
            f"<li>{x['name']} | 样本{x['cnt']} | T1:{_fmt(x['d1'])} | T2:{_fmt(x['d2'])} | T3:{_fmt(x['d3'])} | "
            f"T4:{_fmt(x['d4'])} | T5:{_fmt(x['d5'])} | 最佳:{x['best_day']}</li>"
        )
    lines.append("</ul><h4>[维度1C: 20线上·前半段vs后半段稳定性]</h4><ul>")
    for r in report["daily_half"]:
        h1, h2 = r["h1"], r["h2"]
        lines.append(
            f"<li>{r['name']} | 前半({h1['cnt']}笔):T1 {_fmt(h1['d1'])}/T2 {_fmt(h1['d2'])}/T5 {_fmt(h1['d5'])} | "
            f"后半({h2['cnt']}笔):T1 {_fmt(h2['d1'])}/T2 {_fmt(h2['d2'])}/T5 {_fmt(h2['d5'])}</li>"
        )
    lines.append("</ul>")

    # 维度二：状态机实战对照
    def _sm_str(o):
        return f"{_fmt(o['avg'])}(胜{o['win']}%/比{o['pl']}/{o['avg_hold']}天/{o['cnt']}笔)"

    lines.append("<h4>[维度2A: 20线上·好词进差词出状态机PK]</h4><ul>")
    for r in report["sm_rows_bull"]:
        lines.append(
            f"<li>{r['name']} | A纯差词:{_sm_str(r['pure'])} | B5天:{_sm_str(r['d5'])} | "
            f"C5天+止损:{_sm_str(r['d5_stop'])} | D去撤5天:{_sm_str(r['d5_core'])} | "
            f"双半场(C):前{_sm_str(r['h1'])} / 后{_sm_str(r['h2'])}</li>"
        )
    lines.append("</ul><h4>[维度2B: 全天候·状态机PK]</h4><ul>")
    for r in report["sm_rows_all"]:
        lines.append(
            f"<li>{r['name']} | A纯差词:{_sm_str(r['pure'])} | B5天:{_sm_str(r['d5'])} | "
            f"C5天+止损:{_sm_str(r['d5_stop'])} | D去撤5天:{_sm_str(r['d5_core'])}</li>"
        )
    lines.append("</ul><h4>[维度2C: 差词空仓冷却>=2天后再启 vs 直接买(20线上·5天+止损)]</h4><ul>")
    for r in report["reentry_ab"]:
        ab, nm = r["after_bad"], r["normal"]
        diff = round(ab["avg"] - nm["avg"], 2) if (ab["cnt"] and nm["cnt"]) else 0.0
        lines.append(f"<li>{r['name']} | 空仓再启:{_sm_str(ab)} | 直接买:{_sm_str(nm)} | 增益:{_fmt(diff)}</li>")
    lines.append("</ul>")

    # 维度三：四指标解耦共振矩阵
    lines.append("<h4>[维度3: 四指标解耦共振矩阵(20线上·1图vs2~3图 × 0~3灯/4灯/5~6灯)]</h4><ul>")
    col_keys = [
        ("1图×0~3灯", "单图(1图)|0~3灯(低灯拐点)"),
        ("1图×4灯", "单图(1图)|4灯(半亮蓄势)"),
        ("1图×5~6灯", "单图(1图)|5~6灯(高灯多头)"),
        ("2~3图×0~3灯", "2~3图共振|0~3灯(低灯拐点)"),
        ("2~3图×4灯", "2~3图共振|4灯(半亮蓄势)"),
        ("2~3图×5~6灯", "2~3图共振|5~6灯(高灯多头)"),
    ]
    for r in report["matrix_rows"]:
        parts = []
        for lbl, ck in col_keys:
            c = r["cells"].get(ck) or {}
            if c.get("cnt"):
                parts.append(f"{lbl}:T1 {_fmt(c['d1'])}/T2 {_fmt(c['d2'])}/T3 {_fmt(c['d3'])}(摸3%:{c['pop3']}%/{c['cnt']}笔)")
            else:
                parts.append(f"{lbl}:0笔")
        lines.append(f"<li>好词[{r['kw']}] | " + " | ".join(parts) + "</li>")
    lines.append("</ul>")

    # 维度四：差词1~3日超短逃顶精准度
    lines.append("<h4>[维度4: 差词1~3日超短逃顶精准度]</h4><ul>")
    for r in report["risk_rows"]:
        lines.append(
            f"<li>{r['name']} | 样本{r['cnt']} | 次日跌:{r['dn1_rate']}% | 3日逃顶:{r['esc3_rate']}% | "
            f"3日避大跌:{r['save4_rate']}% | 3日卖飞:{r['fly3_rate']}% | 次日均:{_fmt(r['avg_c1'])} | 3日均:{_fmt(r['avg_c3'])}</li>"
        )
    lines.append("</ul>")
    return "\n".join(lines)


HTML_TEMPLATE_V151 = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>V15.1 超短1~5日逐日解剖 · 好词进差词出状态机 · 四指标解耦共振报告</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #090d16; color: #e2e8f0; padding: 10px; line-height: 1.5; }
    .wrap { max-width: 1560px; margin: 0 auto; }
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
    .kpi .v { font-size: 17px; font-weight: 800; color: #38bdf8; margin-top: 2px; }
    .sec { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 14px; margin-bottom: 12px; }
    .sec h2 { margin: 0 0 6px 0; font-size: 15px; color: #facc15; }
    .sec .tip { font-size: 11.8px; color: #94a3b8; margin-bottom: 9px; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 9px; }
    table { width: 100%; border-collapse: collapse; min-width: 820px; font-size: 12px; }
    th, td { padding: 7px 7px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #162033; color: #cbd5e1; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; position: sticky; left: 0; background: #131c2e; z-index: 1; font-weight: 700; }
    th:first-child { background: #162033; z-index: 2; }
    .good { color: #4ade80; font-weight: 800; }
    .bad { color: #f87171; font-weight: 800; }
    .warn { color: #fbbf24; font-weight: 800; }
    .hi { color: #38bdf8; font-weight: 800; }
    .dim { font-size: 10.5px; color: #94a3b8; display: block; }
    .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 9px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
  </style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div class="hero-top">
      <div>
        <h1>⚡ V15.1 超短 1~5 日逐日解剖 · 好词进差词出状态机 · 四指标解耦共振</h1>
        <div class="sub" id="metaSub">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="btn btn-gold" href="./index.html">← 返回实盘看板</a>
        <a class="btn btn-blue" href="./forward.html">📊 永久前向追踪池</a>
        <button class="btn" style="background:#059669;color:#fff;border:none;cursor:pointer;" onclick="copyAiDigest(this)">📋 一键复制全表给AI</button>
      </div>
    </div>
    <div class="kpi-grid" id="kpiGrid"></div>
  </div>

  <div class="sec">
    <h2>一、超短 T+1 / T+2 / T+3 / T+4 / T+5 逐日扣费盈利曲线（精准锁定最佳卖点天数）</h2>
    <div class="tip">砍掉无意义的 10 日长周期！严格按可成交价（非涨停尾盘买、涨停次日非一字开盘买）扣除双边 0.20% 费用，逐日展示 T+1 到 T+5 每一天收盘的真实均益与胜率，一眼看清每个词是“1日肉”“2日肉”还是“5日波段肉”。</div>
    <div class="tabs">
      <button class="tab active" onclick="showDaily('bull', this)">☀️ 仅20线上暖盘（推荐）</button>
      <button class="tab" onclick="showDaily('all', this)">🌐 全天候不择时</button>
      <button class="tab" onclick="showDaily('half', this)">🗓️ 前后半段稳定性(已修满2年筹码)</button>
    </div>
    <div class="tbl-box" id="dim1Box"></div>
  </div>

  <div class="sec">
    <h2>二、「好词持仓 · 见差词清仓 · 空仓等再启」全状态机实战验真（核心升级）</h2>
    <div class="tip">完全按你的实盘闭环模拟：出好词买入 → 没出差词（落/破/撤/雷）一直拿着吃 → 一旦出差词立刻清仓空仓，直到空仓冷却后再次出好词才买回！并排 PK 4 种出场规则（纯信号不限天 / 5天封顶 / 5天+紧止损-3.5% / 去撤仅用雷落破）。</div>
    <div class="tabs">
      <button class="tab active" onclick="showSm('bull', this)">☀️ 20线上状态机 PK</button>
      <button class="tab" onclick="showSm('all', this)">🌐 全天候状态机 PK</button>
      <button class="tab" onclick="showSm('reentry', this)">🔄 专门验证：「差词空仓后再启」vs「直接买」</button>
      <button class="tab" onclick="showSm('half', this)">🗓️ 状态机前后半段双赢检验</button>
    </div>
    <div class="tbl-box" id="dim2Box"></div>
  </div>

  <div class="sec">
    <h2>三、四指标解耦共振矩阵：三图字共振（1图 vs 2~3图）× 六灯状态（0~3灯低灯拐点 / 4灯 / 5~6灯）</h2>
    <div class="tip">验证「灯没全亮但多图好字齐亮，能不能抢到更早、更赚的拐点？」——仅统计 20 线上暖盘，每个格子展示 T+1/T+2/T+3 扣费均益与 3 日摸高 ≥3% 概率。</div>
    <div class="tbl-box" id="dim3Box"></div>
  </div>

  <div class="sec">
    <h2>四、差词（雷 / 落 / 撤 / 破）超短 1~3 日逃顶精准度检验</h2>
    <div class="tip">检验作为状态机“一键清仓指令”的 4 个差词在未来 1~3 天内到底有多准：次日收跌率、3日避坑率、以及误报卖飞率（3日大涨≥4%且收≥2%）。</div>
    <div class="tbl-box" id="dim4Box"></div>
  </div>

  <details class="sec" id="aiStaticDigest">
    <summary style="cursor:pointer;font-size:13px;font-weight:800;color:#38bdf8;">🤖 AI直读静态完整数据总表（直接发本网页链接给AI即可自动读取全部精确数字 · 点击可展开）</summary>
    <div style="margin-top:8px;font-size:11.5px;color:#cbd5e1;line-height:1.6;">
__AI_STATIC_DIGEST__
    </div>
  </details>
</div>

<script>
const R = __REPORT_JSON__;

function clsS(v) { return v > 0 ? "good" : (v < 0 ? "bad" : ""); }
function fmtS(v) { return (v > 0 ? "+" : "") + Number(v || 0).toFixed(2) + "%"; }

(function renderHeader() {
  const m = R.meta;
  document.getElementById("metaSub").textContent =
    `更新 ${m.update_time} ｜ 沪深主板(15~500亿) ${m.stock_cnt} 只 ｜ 完整2年 ${m.date_range}（切分 ${m.split_date} · 全程真实筹码） ｜ 耗时 ${m.elapsed_s} 秒`;
  const bestDaily = [...R.daily_bull].sort((a, b) => Math.max(b.d1, b.d2, b.d3, b.d4, b.d5) - Math.max(a.d1, a.d2, a.d3, a.d4, a.d5))[0] || {};
  const bestSm = [...R.sm_rows_bull].sort((a, b) => (b.d5_stop.avg || -99) - (a.d5_stop.avg || -99))[0] || { name: "-", d5_stop: {} };
  const lei = (R.risk_rows || []).find(x => x.kw === "LEI_MINE") || {};
  document.getElementById("kpiGrid").innerHTML = `
    <div class="kpi"><div class="k">超短1~5日解剖样本</div><div class="v">${m.short_events.toLocaleString()} 笔</div></div>
    <div class="kpi"><div class="k">20线上最猛超短好词</div><div class="v good">${(bestDaily.name || "-").slice(0, 9)} · ${bestDaily.best_day || "-"}</div></div>
    <div class="kpi"><div class="k">20线上冠军状态机(5日+止损)</div><div class="v good">${(bestSm.name || "-").slice(0, 9)} · ${fmtS(bestSm.d5_stop.avg)}</div></div>
    <div class="kpi"><div class="k">「雷」3日超短逃顶率</div><div class="v warn">${lei.esc3_rate ?? "-"}% (${lei.cnt ?? 0}笔)</div></div>
  `;
})();

function showDaily(mode, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const box = document.getElementById("dim1Box");
  if (mode === "half") {
    box.innerHTML = `<table><thead><tr>
      <th>关键词（20线上暖盘）</th><th>前半段样本</th><th>前半T+1</th><th>前半T+2</th><th>前半T+5</th><th>后半段样本</th><th>后半T+1</th><th>后半T+2</th><th>后半T+5</th>
    </tr></thead><tbody>${R.daily_half.map(r => `<tr>
      <td>${r.name}</td>
      <td>${r.h1.cnt}</td><td class="${clsS(r.h1.d1)}">${fmtS(r.h1.d1)}</td><td class="${clsS(r.h1.d2)}">${fmtS(r.h1.d2)}</td><td class="${clsS(r.h1.d5)}">${fmtS(r.h1.d5)}</td>
      <td>${r.h2.cnt}</td><td class="${clsS(r.h2.d1)}">${fmtS(r.h2.d1)}</td><td class="${clsS(r.h2.d2)}">${fmtS(r.h2.d2)}</td><td class="${clsS(r.h2.d5)}">${fmtS(r.h2.d5)}</td>
    </tr>`).join("")}</tbody></table>`;
    return;
  }
  const rows = mode === "bull" ? R.daily_bull : R.daily_all;
  box.innerHTML = `<table><thead><tr>
    <th>好词 / 形态</th><th>样本</th>
    <th>T+1 均益(胜率)</th><th>T+2 均益(胜率)</th><th>T+3 均益(胜率)</th><th>T+4 均益(胜率)</th><th>T+5 均益(胜率)</th>
    <th>3日摸高≥3%</th><th>3日深坑≤-3.5%</th><th>最佳落袋天</th>
  </tr></thead><tbody>${rows.map(x => `<tr>
    <td>${x.name}</td><td>${x.cnt}</td>
    <td class="${clsS(x.d1)}">${fmtS(x.d1)}<span class="dim">胜${x.w1}%</span></td>
    <td class="${clsS(x.d2)}">${fmtS(x.d2)}<span class="dim">胜${x.w2}%</span></td>
    <td class="${clsS(x.d3)}">${fmtS(x.d3)}<span class="dim">胜${x.w3}%</span></td>
    <td class="${clsS(x.d4)}">${fmtS(x.d4)}<span class="dim">胜${x.w4}%</span></td>
    <td class="${clsS(x.d5)}">${fmtS(x.d5)}<span class="dim">胜${x.w5}%</span></td>
    <td class="hi">${x.pop3}%</td><td class="warn">${x.pit3}%</td><td class="good">${x.best_day}</td>
  </tr>`).join("")}</tbody></table>`;
}

function showSm(mode, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const box = document.getElementById("dim2Box");
  const cell = (o) => !o || !o.cnt ? `<span class="dim">-</span>` :
    `<span class="${clsS(o.avg)}">${fmtS(o.avg)}</span><span class="dim">胜${o.win}% · 比${o.pl} · ${o.avg_hold}天 · ${o.cnt}笔</span>`;

  if (mode === "reentry") {
    box.innerHTML = `<table><thead><tr>
      <th>入场引擎（20线上 · 5日+止损状态机）</th>
      <th>🔄 差词空仓冷却≥2天后再启</th><th>普通直接买（无前置差词空仓）</th><th>差词空仓过滤增益</th>
    </tr></thead><tbody>${R.reentry_ab.map(r => {
      const diff = (r.after_bad.cnt && r.normal.cnt) ? round2(r.after_bad.avg - r.normal.avg) : 0;
      return `<tr><td>${r.name}</td><td>${cell(r.after_bad)}</td><td>${cell(r.normal)}</td><td class="${clsS(diff)}">${fmtS(diff)}</td></tr>`;
    }).join("")}</tbody></table>`;
    return;
  }
  if (mode === "half") {
    box.innerHTML = `<table><thead><tr>
      <th>入场引擎（20线上 · 5日+止损状态机）</th><th>前半段(旧周期)</th><th>后半段(近周期)</th><th>双半场定性</th>
    </tr></thead><tbody>${R.sm_rows_bull.map(r => {
      const ok2 = r.h1.avg > 0 && r.h2.avg > 0;
      return `<tr><td>${r.name}</td><td>${cell(r.h1)}</td><td>${cell(r.h2)}</td><td class="${ok2 ? 'good' : 'warn'}">${ok2 ? '🏆 双半场稳赢' : '分周期分化'}</td></tr>`;
    }).join("")}</tbody></table>`;
    return;
  }
  const rows = mode === "bull" ? R.sm_rows_bull : R.sm_rows_all;
  box.innerHTML = `<table><thead><tr>
    <th>入场好词引擎</th>
    <th>方案A·纯信号(见差词才走)</th>
    <th>方案B·见差词走(最多5天)</th>
    <th>方案C·差词走+5天+-3.5%止损</th>
    <th>方案D·仅用雷/落/破(去掉撤·5天)</th>
  </tr></thead><tbody>${rows.map(r => `<tr>
    <td>${r.name}</td>
    <td>${cell(r.pure)}</td><td>${cell(r.d5)}</td><td>${cell(r.d5_stop)}</td><td>${cell(r.d5_core)}</td>
  </tr>`).join("")}</tbody></table>`;
}
function round2(v) { return Math.round(v * 100) / 100; }

(function renderMatrix() {
  const cols = [
    ["单图(1图)|0~3灯(低灯拐点)", "1图 × 0~3灯"],
    ["单图(1图)|4灯(半亮蓄势)", "1图 × 4灯"],
    ["单图(1图)|5~6灯(高灯多头)", "1图 × 5~6灯"],
    ["2~3图共振|0~3灯(低灯拐点)", "✨2~3图 × 0~3灯"],
    ["2~3图共振|4灯(半亮蓄势)", "✨2~3图 × 4灯"],
    ["2~3图共振|5~6灯(高灯多头)", "🔥2~3图 × 5~6灯"],
  ];
  const cell = (o) => !o || !o.cnt ? `<span class="dim">-</span>` :
    `<span class="${clsS(o.d2)}">T2 ${fmtS(o.d2)}</span> / <span class="${clsS(o.d3)}">T3 ${fmtS(o.d3)}</span><span class="dim">T1 ${fmtS(o.d1)} · 摸3%:${o.pop3}% · ${o.cnt}笔</span>`;
  document.getElementById("dim3Box").innerHTML = `<table><thead><tr>
    <th>好词</th>${cols.map(c => `<th>${c[1]}</th>`).join("")}
  </tr></thead><tbody>${R.matrix_rows.map(r => `<tr>
    <td>${r.kw}</td>${cols.map(c => `<td>${cell(r.cells[c[0]])}</td>`).join("")}
  </tr>`).join("")}</tbody></table>`;
})();

(function renderRisk() {
  document.getElementById("dim4Box").innerHTML = `<table><thead><tr>
    <th>差词（状态机清仓指令）</th><th>样本数</th>
    <th>次日收跌率</th><th>3日真逃顶率(跌≥2.5%或收跌)</th><th>3日避开大跌率(≤-4%)</th>
    <th>3日误报卖飞率(涨≥4%且收≥2%)</th><th>次日均变动</th><th>3日收盘均变动</th>
  </tr></thead><tbody>${R.risk_rows.map(r => `<tr>
    <td>${r.name}</td><td>${r.cnt}</td>
    <td class="warn">${r.dn1_rate}%</td><td class="good">${r.esc3_rate}%</td><td class="hi">${r.save4_rate}%</td>
    <td class="bad">${r.fly3_rate}%</td>
    <td class="${r.avg_c1 < 0 ? 'good' : 'bad'}">${fmtS(r.avg_c1)}</td>
    <td class="${r.avg_c3 < 0 ? 'good' : 'bad'}">${fmtS(r.avg_c3)}</td>
  </tr>`).join("")}</tbody></table>`;
})();

function copyAiDigest(btn) {
  const el = document.getElementById("aiStaticDigest");
  const txt = el ? el.innerText.trim() : "";
  if (!txt) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => {
      btn.textContent = "✅ 已复制！直接粘贴给AI";
      setTimeout(() => { btn.textContent = "📋 一键复制全表给AI"; }, 2500);
    }).catch(() => fallbackCopy(txt, btn));
  } else {
    fallbackCopy(txt, btn);
  }
}
function fallbackCopy(txt, btn) {
  const ta = document.createElement("textarea");
  ta.value = txt; document.body.appendChild(ta); ta.select();
  try { document.execCommand("copy"); btn.textContent = "✅ 已复制！直接粘贴给AI"; } catch (_) {}
  ta.remove();
  setTimeout(() => { btn.textContent = "📋 一键复制全表给AI"; }, 2500);
}

showDaily("bull");
showSm("bull");
</script>
</body>
</html>
"""


def main():
    t0 = time.time()
    print(f"🚀 启动 V15.1 超短1~5日逐日解剖 + 状态机 + 四指标解耦共振验真（{BT_MAX_STOCKS}只 × {BT_DAYS}日）...", flush=True)

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return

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
    print(f"主板 15~500亿 有效标的 {len(pool_q)} 只，抽取 {len(target_q)} 只并行回测（全周期真实筹码，切分 {split_date}）...", flush=True)

    all_short, all_matrix, all_risk = [], [], []
    sm_agg = {sk: {"pure": [], "d5": [], "d5_stop": [], "d5_core": []} for sk, _ in SM_STRATS}

    done_cnt = 0
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [ex.submit(analyze_stock_v151, q, idx_map, sh_bull20_map, split_date) for q in target_q]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res:
                    all_short.extend(res["short"])
                    all_matrix.extend(res["matrix"])
                    all_risk.extend(res["risk"])
                    for sk in sm_agg:
                        for mode_k in ("pure", "d5", "d5_stop", "d5_core"):
                            sm_agg[sk][mode_k].extend(res["sm"][sk][mode_k])
            except Exception:
                pass
            done_cnt += 1
            if done_cnt % 250 == 0 or done_cnt == len(target_q):
                print(f"  进度：{done_cnt}/{len(target_q)} 只 ｜ 超短样本 {len(all_short)} 笔（耗时 {time.time() - t0:.1f}s）", flush=True)

    report = build_report_v151(all_short, all_matrix, all_risk, sm_agg, len(target_q), date_min, date_max, split_date, time.time() - t0)
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    static_digest = build_ai_static_digest_html(report)
    html = (
        HTML_TEMPLATE_V151
        .replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
        .replace("__AI_STATIC_DIGEST__", static_digest)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V15.1 超短1~5日+状态机+四指标解耦报告已生成：{HTML_OUT}（耗时 {time.time() - t0:.1f} 秒）", flush=True)


if __name__ == "__main__":
    main()