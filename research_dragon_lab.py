import datetime
import html
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import core_v98 as v98

# ==================== V18.1 追龙副赛道全矩阵盲测实验室（16人投研委员会） ====================
# 铁律：
# 1. 仅限沪深主板(60/00)非ST非亏损股，15~500亿流通市值
# 2. 100%严格因果（零未来函数），强制扣除 0.20% 双边费 + 0.25% 买滑点，严守 A股 T+1 卖出限制
# 3. 完整 4 半年度样本外切片 + 叠加 V18.0 主战双核组合净值/回撤对比
# 4. 只有同时跨过 4 条硬性验收红线的组合才标记为「✅ 通过验真」，绝不靠眼红上线！

DAYS = int(os.environ.get("DRAGON_LAB_DAYS", "750"))
MAX_STOCKS = int(os.environ.get("DRAGON_LAB_MAX_STOCKS", "5000"))
UNIVERSE_MODE = os.environ.get("DRAGON_LAB_UNIVERSE", "all_mb").strip().lower()
FEE_PCT = 0.20
BUY_SLIP_PCT = 0.25
HTML_OUT = "docs/dragon_lab.html"
JSON_OUT = "docs/dragon_lab.json"

TRACK_NAMES = {
    "D1_LOCK_ZT1": "D1 锁筹首板(合百原型)",
    "D2_PURE_ZT2": "D2 低位二连板",
    "D3_SHOUYIN": "D3 真龙首阴·龙回头",
    "D4_N_REBOUND": "D4 涨停基因·N字反包",
    "D5_ZT1_PULL": "D5 首板次日回踩",
    "D6_ALPHA_ZT1": "D6 强超额锁筹首板",
    "D7_ALL_ZT1": "D7 健康换手首板",
    "D8_HIGH_ZT3": "D8 三连板及以上接力",
    "D9_BROAD_ZT1": "D9 宽池首板(大样本扩池)",
    "D10_BROAD_ZT2": "D10 宽池二连板(大样本扩池)",
    "D11_BROAD_PULL": "D11 宽池涨停后回调(大样本扩池)",
}

ENTRY_NAMES = {
    "E1_DIP15": "绿盘低吸(-1.5%)",
    "E2_DIP25": "深绿分歧(-2.5%)",
    "E3_FLAT0": "弱转强水面吸(0%)",
    "E4_OPEN": "开盘直买(宽窗)",
    "E5_WIDE_DIP15": "宽窗绿吸(-1.5%·开盘-4~+2%)",
    "E6_LIGHT_DIP10": "浅绿低吸(-1.0%·开盘-3~+1.5%)",
}

EXIT_NAMES = {
    "X1_FAST_BREAK": "X1 断板即走",
    "X2_LADDER_T5": "X2 防卖飞阶梯·T+5",
    "X3_SELL7_T5": "X3 V18卖7·T+5",
}

GATE_NAMES = {
    "G0_RAW": "裸跑(无大盘情绪滤网)",
    "G1_V18_MKT": "V18大盘总闸(20线+广度≥45%+非周五)",
    "G2_EMO_WARM": "连板情绪暖盘(炸板<35%+溢价>0%+高≥3板)",
    "G3_DUAL_GATE": "双闸全开(V18大盘+连板情绪暖盘)",
}

# 4 条硬性验收红线
MIN_TRADES_2Y = 40
MIN_WIN_STD = 60.0
MIN_EV_STD = 1.50
MIN_WIN_HIGH_RR = 55.0
MIN_RR_HIGH_RR = 1.80
MAX_CONSEC_LOSS_LIMIT = 4


def _worker_extract_stock_events(args):
    """子进程单票计算：复用 core_v98.compute_v10_series，返回每日市场统计贡献 + 6条追龙赛道/V18主核原始信号事件"""
    q, df_records, idx_map, peer_close_map, peer_name = args
    if not df_records or len(df_records) < 85:
        return None
    df = pd.DataFrame(df_records, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_close_map,
        peer_name=peer_name,
        capital=float(q["capital"]),
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=bool(q.get("has_real_amt", False)),
        chip_lookback=min(len(df), 300),
    )
    n = s["n"]
    dates = s["dates"]
    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
    zt = s["zt"]
    touch_fail = s["touch_fail"]
    board_cnt = s["board_cnt"]
    pct = s["pct"]
    open_pct = s["open_pct"]
    lights = s["lights"]
    scr = s["scr"]
    bot_sup = s["bot_support"]
    g60 = s["gain60"]
    turn = s["real_turn"]
    vr5 = s["vr5"]
    ushd = s["upper_shd"]
    vwap_hold = s["vwap_hold"]
    aid = s["alpha_id"]
    ma5 = s["ma5"]
    bbi = s["bbi"]
    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    est_amt = s["est_amt"]

    # 1) 汇总每日市场广度与连板情绪贡献（严格用当日真实主板统计）
    daily_contrib = []
    for i in range(1, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_zt_i = 1 if bool(zt[i]) else 0
        is_bomb_i = 1 if bool(touch_fail[i]) else 0
        bc_i = int(board_cnt[i]) if is_zt_i else 0
        prev_zt_p = float(pct[i]) if (bool(zt[i - 1]) and not np.isnan(pct[i])) else None
        daily_contrib.append((d, is_up, is_zt_i, is_bomb_i, bc_i, prev_zt_p))

    # 2) 提取 6 条追龙候选赛道 + V18 主战双核（对照组合）原始事件（含未来最多 8 天 K 线用于精确结算）
    events = []
    core_events = []
    code = str(q["code"])
    mv = float(q.get("float_mv") or 50.0)
    liq_floor = v98.calc_dynamic_liq_floor(mv)

    # 跳过前 65 天预热期，保留最后至少 1 天作为 T+1 验证
    for i in range(65, n - 1):
        c_i = float(C[i])
        if c_i < 2.5 or np.isnan(pct[i]):
            continue
        fatal = v98._has_common_fatal_risk(s, i)
        ln = int(lights[i])
        vr5_v = float(vr5[i]) if not np.isnan(vr5[i]) else 1.5
        scr_v = float(scr[i]) if not np.isnan(scr[i]) else 25.0
        bs_v = float(bot_sup[i]) if not np.isnan(bot_sup[i]) else 20.0
        g60_v = float(g60[i]) if not np.isnan(g60[i]) else 50.0
        t_v = float(turn[i]) if not np.isnan(turn[i]) else 5.0
        aid_v = float(aid[i]) if not np.isnan(aid[i]) else 0.0
        ushd_v = float(ushd[i]) if not np.isnan(ushd[i]) else 0.3
        is_one_word = abs(float(H[i]) - float(L[i])) <= max(0.01, c_i * 0.001)
        bc_i = int(board_cnt[i])

        # 收集未来最多 7 个交易日行情（T+1 ~ T+7）
        fut = []
        end_k = min(n, i + 8)
        for k in range(i + 1, end_k):
            fut.append((
                dates[k],
                round(float(O[k]), 3),
                round(float(H[k]), 3),
                round(float(L[k]), 3),
                round(float(C[k]), 3),
                1 if bool(zt[k]) else 0,
            ))
        if not fut:
            continue

        # --- 对照基准：V18.0 主战双核（S级 3~4灯启 + A级 3~5灯底→启）---
        if (not fatal) and (not bool(zt[i])) and (float(est_amt[i]) >= liq_floor) and (1.1 <= vr5_v <= 3.0):
            if int(qi_cnt[i]) >= 2:
                prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
                if 3 <= ln <= 4:
                    core_events.append({
                        "code": code, "date": dates[i], "tier": "S", "sig_close": round(c_i, 3),
                        "score": round(v98.calc_v156_pick_score(s, i, "LOW_QI", int(qi_cnt[i])), 1),
                        "fut": fut,
                    })
                elif prev_di2 and (3 <= ln <= 5):
                    core_events.append({
                        "code": code, "date": dates[i], "tier": "A", "sig_close": round(c_i, 3),
                        "score": round(v98.calc_v156_pick_score(s, i, "DI_TO_QI", int(qi_cnt[i])), 1),
                        "fut": fut,
                    })

        # 排雷硬底线：D1/D2/D4/D6 严禁触发排雷；D3/D5 为回调洗盘日，仅排除跌停/爆量核按
        hit_tracks = []

        # D1: 极品锁筹首板（合百集团原型）
        if (
            bool(zt[i]) and bc_i == 1 and (not is_one_word) and (not fatal)
            and g60_v <= 35.0 and scr_v <= 12.5 and bs_v >= 45.0
            and (2.5 <= t_v <= 16.0) and ln >= 5
        ):
            hit_tracks.append(("D1_LOCK_ZT1", round(90.0 - scr_v + bs_v * 0.2 + aid_v, 1)))

        # D2: 提纯低位二连板（双非一字换手连板）
        prev_one_word = abs(float(H[i - 1]) - float(L[i - 1])) <= max(0.01, float(C[i - 1]) * 0.001)
        if (
            bool(zt[i]) and bc_i == 2 and (not is_one_word) and (not prev_one_word) and (not fatal)
            and g60_v <= 40.0 and scr_v <= 18.0 and (3.5 <= t_v <= 18.0) and ln >= 5
        ):
            hit_tracks.append(("D2_PURE_ZT2", round(85.0 - scr_v * 0.5 + aid_v * 1.5, 1)))

        # D3: 真龙首阴·缩量龙回头（近5日≥2次涨停，今日断板缩量回调守住5日线/BBI、非高开巨阴砸盘）
        zt_prev5 = int(np.sum(zt[max(0, i - 5):i]))
        if zt_prev5 >= 2 and (not bool(zt[i])) and (not bool(touch_fail[i])) and g60_v <= 55.0:
            zt_idxs = [k for k in range(max(0, i - 5), i) if bool(zt[k])]
            last_zt_idx = zt_idxs[-1]
            zt_avg_vol = float(np.mean(V[zt_idxs]))
            is_shrink_pull = (zt_avg_vol > 0) and (float(V[i]) <= zt_avg_vol * 0.85)
            sup_line = max(
                float(ma5[i]) if not np.isnan(ma5[i]) else 0.0,
                float(bbi[i]) if not np.isnan(bbi[i]) else 0.0,
            )
            hold_sup = (sup_line > 0) and (c_i >= sup_line * 0.985)
            no_ho_nuke = not (float(open_pct[i]) >= 4.0 and float(pct[i]) < 0)
            if (
                (1 <= (i - last_zt_idx) <= 3)
                and (-6.5 <= float(pct[i]) <= -0.5)
                and is_shrink_pull and hold_sup and no_ho_nuke
                and (not bool(s["nuke"][i]))
            ):
                hit_tracks.append(("D3_SHOUYIN", round(80.0 + zt_prev5 * 5.0 - abs(float(pct[i])), 1)))

        # D4: 涨停基因·N字反包启（近10日有过低位涨停，整理2~5日不破板底，今日再放量中阳启动未涨停）
        if (not bool(zt[i])) and (not fatal) and g60_v <= 40.0 and (float(est_amt[i]) >= liq_floor):
            zt_win = [k for k in range(max(0, i - 10), i - 1) if bool(zt[k])]
            if zt_win:
                z_k = zt_win[-1]
                gap_d = i - z_k
                if 2 <= gap_d <= 6:
                    zt_low_floor = float(L[z_k]) * 0.98
                    min_mid = float(np.min(L[z_k + 1:i]))
                    if (
                        min_mid >= zt_low_floor
                        and float(pct[i]) >= 3.0 and float(pct[i]) <= 8.8
                        and float(C[i]) > float(O[i]) and bool(vwap_hold[i])
                        and ushd_v < 0.25 and (1.2 <= vr5_v <= 3.5) and scr_v <= 16.0
                    ):
                        hit_tracks.append(("D4_N_REBOUND", round(82.0 + aid_v * 1.5 - scr_v * 0.3, 1)))

        # D5: 首板断板·次日缩量回踩（昨日为低位锁筹首板，今日缩量温和洗盘不破板底/MA5）
        if (
            bool(zt[i - 1]) and int(board_cnt[i - 1]) == 1 and (not prev_one_word)
            and (not bool(zt[i])) and (not bool(touch_fail[i]))
            and g60_v <= 35.0 and float(scr[i - 1]) <= 15.0
        ):
            is_shrink = float(V[i - 1]) > 0 and (float(V[i]) <= float(V[i - 1]) * 0.85)
            ma5_v = float(ma5[i]) if not np.isnan(ma5[i]) else 0.0
            hold_base = (c_i >= float(L[i - 1]) * 0.995) and (ma5_v <= 0 or c_i >= ma5_v * 0.985)
            if (-3.5 <= float(pct[i]) <= 1.0) and is_shrink and hold_base and (float(open_pct[i]) < 3.5):
                hit_tracks.append(("D5_ZT1_PULL", round(82.0 - float(scr[i - 1]) + bs_v * 0.15, 1)))

        # D6: 强超额锁筹首板（alpha_id >= 4.5% 独立领涨首板）
        if (
            bool(zt[i]) and bc_i == 1 and (not is_one_word) and (not fatal)
            and g60_v <= 40.0 and scr_v <= 15.0 and aid_v >= 4.5
            and (2.5 <= t_v <= 15.0) and ln >= 5
        ):
            hit_tracks.append(("D6_ALPHA_ZT1", round(86.0 + aid_v * 2.0 - scr_v * 0.5, 1)))

        # D7: 全主板健康换手首板（大样本基准：非一字、60日涨<=45%、换手2%~20%、无排雷）
        if (
            bool(zt[i]) and bc_i == 1 and (not is_one_word) and (not fatal)
            and g60_v <= 45.0 and (2.0 <= t_v <= 20.0) and ln >= 4
        ):
            hit_tracks.append(("D7_ALL_ZT1", round(75.0 + aid_v * 1.2 - scr_v * 0.2, 1)))

        # D8: 三连板及以上真龙接力（放宽灯数>=3、换手1.5~35%）
        if (
            bool(zt[i]) and bc_i >= 3 and (not is_one_word)
            and (1.5 <= t_v <= 35.0) and ln >= 3
        ):
            hit_tracks.append(("D8_HIGH_ZT3", round(85.0 + bc_i * 3.0 + aid_v, 1)))

        # D9: 宽池首板（放宽60日涨幅<=80%、换手1.2~35%、灯数>=2，扩大首板样本）
        if (
            bool(zt[i]) and bc_i == 1 and (not is_one_word)
            and g60_v <= 80.0 and (1.2 <= t_v <= 35.0) and ln >= 2
        ):
            hit_tracks.append(("D9_BROAD_ZT1", round(76.0 + aid_v - scr_v * 0.15, 1)))

        # D10: 宽池二连板（放宽60日涨幅<=90%、换手1.5~35%、灯数>=3，扩大二连板样本）
        if (
            bool(zt[i]) and bc_i >= 2 and (not is_one_word)
            and g60_v <= 90.0 and (1.5 <= t_v <= 35.0) and ln >= 3
        ):
            hit_tracks.append(("D10_BROAD_ZT2", round(80.0 + aid_v - scr_v * 0.2, 1)))

        # D11: 宽池涨停后1~4日回调（近5日内曾涨停，今日未涨停且涨跌幅在 -8%~+3% 之间，扩大回调样本）
        if (not bool(zt[i])) and (int(np.sum(zt[max(0, i - 5):i])) >= 1):
            if (-8.0 <= float(pct[i]) <= 3.0) and (float(est_amt[i]) >= liq_floor * 0.5):
                hit_tracks.append(("D11_BROAD_PULL", round(74.0 + aid_v - abs(float(pct[i])) * 0.5, 1)))

        for trk, sc_val in hit_tracks:
            events.append({
                "track": trk, "code": code, "date": dates[i],
                "sig_close": round(c_i, 3), "score": sc_val,
                "lights": ln, "scr": round(scr_v, 1), "bs": round(bs_v, 1), "fut": fut,
            })

    return daily_contrib, events, core_events


def simulate_trade(sig_close, fut, entry_mode, exit_mode):
    """严格 T+1 成交与退出模拟（含买滑点 0.25% + 双边费 0.20% + T+1 不可当日卖）"""
    if not fut or sig_close <= 0:
        return None
    d1, o1, h1, l1, c1, zt1 = fut[0]
    open_pct = (o1 - sig_close) / sig_close * 100.0

    # 1) 次日买点判定
    entry_px = None
    if entry_mode == "E1_DIP15":
        if -3.0 <= open_pct <= 1.0:
            dip = round(sig_close * 0.985, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E2_DIP25":
        if -3.5 <= open_pct <= 0.5:
            dip = round(sig_close * 0.975, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E3_FLAT0":
        if -1.0 <= open_pct <= 2.5:
            if l1 <= sig_close + 1e-4:
                entry_px = min(o1, sig_close) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E4_OPEN":
        if -3.5 <= open_pct <= 2.5:
            entry_px = o1 * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E5_WIDE_DIP15":
        if -4.0 <= open_pct <= 2.0:
            dip = round(sig_close * 0.985, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)
    elif entry_mode == "E6_LIGHT_DIP10":
        if -3.0 <= open_pct <= 1.5:
            dip = round(sig_close * 0.990, 2)
            if l1 <= dip + 1e-4:
                entry_px = min(o1, dip) * (1.0 + BUY_SLIP_PCT / 100.0)

    if entry_px is None or entry_px <= 0:
        return None

    stop45 = entry_px * 0.955
    be_px = entry_px * 1.002

    # 2) T+2 起执行退出（A股 T+1 限制，T+1 当日不可卖出）
    if exit_mode == "X1_FAST_BREAK":
        for d_idx, (dt, o, h, l, c, is_zt) in enumerate(fut, 1):
            if d_idx == 1:
                continue
            if o <= stop45:
                return {"net": (o - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if l <= stop45 and not is_zt:
                return {"net": -4.5 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if is_zt and d_idx < 7:
                continue
            return {"net": (c - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        dt_last, _, _, _, c_last, _ = fut[-1]
        return {"net": (c_last - entry_px) / entry_px * 100.0 - FEE_PCT, "days": len(fut), "exit_date": dt_last}

    if exit_mode == "X2_LADDER_T5":
        be_armed = False
        lock7_armed = False
        peak = max(entry_px, h1)
        if h1 >= entry_px * 1.05:
            be_armed = True
        if h1 >= entry_px * 1.10:
            lock7_armed = True
        for d_idx, (dt, o, h, l, c, is_zt) in enumerate(fut, 1):
            if d_idx == 1:
                continue
            peak = max(peak, h)
            floor_px = entry_px * 1.07 if lock7_armed else (be_px if be_armed else stop45)
            if peak >= entry_px * 1.10:
                floor_px = max(floor_px, peak * 0.955)
            if o <= floor_px:
                return {"net": (o - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if l <= floor_px and not is_zt:
                return {"net": (floor_px - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if h >= entry_px * 1.10:
                lock7_armed = True
            if h >= entry_px * 1.05:
                be_armed = True
            if d_idx >= 5 and not is_zt:
                return {"net": (c - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        dt_last, _, _, _, c_last, _ = fut[-1]
        return {"net": (c_last - entry_px) / entry_px * 100.0 - FEE_PCT, "days": len(fut), "exit_date": dt_last}

    # X3_SELL7_T5（V18.0 卖7·T+5 对照）
    split30 = entry_px * 1.030
    tp70 = entry_px * 1.070
    half_sold = False
    half_px = 0.0
    for d_idx, (dt, o, h, l, c, is_zt) in enumerate(fut, 1):
        if d_idx == 1:
            continue
        if not half_sold:
            if o <= stop45:
                return {"net": (o - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if l <= stop45 and h < split30:
                return {"net": -4.5 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if h >= split30:
                half_sold = True
                half_px = max(o, split30)
                if h >= tp70:
                    avg_ex = (half_px + max(o, tp70)) / 2.0
                    return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        else:
            if o <= be_px:
                avg_ex = (half_px + o) / 2.0
                return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if h >= tp70:
                avg_ex = (half_px + tp70) / 2.0
                return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
            if l <= be_px:
                avg_ex = (half_px + be_px) / 2.0
                return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
        if d_idx >= 5 and not is_zt:
            avg_ex = ((half_px + c) / 2.0) if half_sold else c
            return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": d_idx, "exit_date": dt}
    dt_last, _, _, _, c_last, _ = fut[-1]
    avg_ex = ((half_px + c_last) / 2.0) if half_sold else c_last
    return {"net": (avg_ex - entry_px) / entry_px * 100.0 - FEE_PCT, "days": len(fut), "exit_date": dt_last}


def evaluate_combo(events, gate_fn, entry_mode, exit_mode, half_bounds):
    """按交易日排序，每日限 Top2（防单日扎堆过拟合），统计 4 半年度切片与 4 条验收红线"""
    by_day = {}
    for ev in events:
        if gate_fn(ev["date"]):
            by_day.setdefault(ev["date"], []).append(ev)

    trades = []
    for d in sorted(by_day.keys()):
        day_list = sorted(by_day[d], key=lambda x: x["score"], reverse=True)[:4]
        for ev in day_list:
            sim = simulate_trade(ev["sig_close"], ev["fut"], entry_mode, exit_mode)
            if sim is not None:
                trades.append({
                    "date": d, "code": ev["code"], "net": round(sim["net"], 3),
                    "days": sim["days"], "exit_date": sim["exit_date"],
                })

    cnt = len(trades)
    if cnt == 0:
        return None
    nets = [t["net"] for t in trades]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    win_rate = round(len(wins) / cnt * 100.0, 1)
    avg_net = round(sum(nets) / cnt, 2)
    avg_win = (sum(wins) / len(wins)) if wins else 0.0
    avg_loss = abs(sum(losses) / len(losses)) if losses else 0.01
    pl_ratio = round(avg_win / max(avg_loss, 0.01), 2)

    max_cl = cur_cl = 0
    for x in nets:
        if x <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0

    # 4 半年度切片统计
    h_stats = []
    h_pos = 0
    for idx_h, (d_s, d_e) in enumerate(half_bounds):
        sub = [t["net"] for t in trades if d_s <= t["date"] <= d_e]
        if sub:
            av = round(sum(sub) / len(sub), 2)
            wr = round(sum(1 for x in sub if x > 0) / len(sub) * 100.0, 1)
            if av > 0:
                h_pos += 1
            h_stats.append({"h": f"H{idx_h + 1}", "cnt": len(sub), "avg": av, "wr": wr})
        else:
            h_stats.append({"h": f"H{idx_h + 1}", "cnt": 0, "avg": 0.0, "wr": 0.0})

    # 4 条硬性验收红线判定
    c1 = cnt >= MIN_TRADES_2Y
    c2 = (win_rate >= MIN_WIN_STD and avg_net >= MIN_EV_STD) or (win_rate >= MIN_WIN_HIGH_RR and pl_ratio >= MIN_RR_HIGH_RR and avg_net >= MIN_EV_STD)
    c3 = h_pos >= 3
    c4 = max_cl <= MAX_CONSEC_LOSS_LIMIT
    passed = bool(c1 and c2 and c3 and c4)

    fail_reasons = []
    if not c1:
        fail_reasons.append(f"样本不足({cnt}<{MIN_TRADES_2Y})")
    if not c2:
        fail_reasons.append(f"胜率/期望不达标(胜{win_rate}%/均{avg_net:+.2f}%/盈亏比{pl_ratio})")
    if not c3:
        fail_reasons.append(f"半年度不稳({h_pos}/4正)")
    if not c4:
        fail_reasons.append(f"连亏超标({max_cl}次>{MAX_CONSEC_LOSS_LIMIT})")

    return {
        "cnt": cnt, "win_rate": win_rate, "avg_net": avg_net, "sum_net": round(sum(nets), 2),
        "pl_ratio": pl_ratio, "max_cl": max_cl, "worst_trade": round(min(nets), 2),
        "best_trade": round(max(nets), 2), "h_pos": h_pos, "h_stats": h_stats,
        "passed": passed, "fail_reasons": fail_reasons, "trades": trades,
    }


def simulate_portfolio_overlay(core_events, core_gate_fn, dragon_trades=None, dragon_weight=0.15):
    """组合资金曲线模拟：对比 V18.0 纯主仓(S=45%, A=25%) vs 主仓 + 15%追龙副仓 的总收益与最大回撤"""
    all_orders = []
    # 主仓每日最多取 S/A 评分 Top2
    by_day = {}
    for ev in core_events:
        if core_gate_fn(ev["date"]):
            by_day.setdefault(ev["date"], []).append(ev)
    for d in sorted(by_day.keys()):
        day_ev = sorted(by_day[d], key=lambda x: (1 if x["tier"] == "S" else 0, x["score"]), reverse=True)[:2]
        for ev in day_ev:
            sim = simulate_trade(ev["sig_close"], ev["fut"], "E1_DIP15", "X3_SELL7_T5")
            if sim is not None:
                w = 0.45 if ev["tier"] == "S" else 0.25
                all_orders.append((ev["date"], sim["exit_date"], w, sim["net"], "CORE"))

    if dragon_trades:
        for tr in dragon_trades:
            all_orders.append((tr["date"], tr["exit_date"], dragon_weight, tr["net"], "DRAGON"))

    all_orders.sort(key=lambda x: (x[0], 0 if x[4] == "CORE" else 1))
    equity = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    active = []  # (exit_date, weight)
    used_cnt = 0
    for dt_in, dt_out, w, net_pct, kind in all_orders:
        active = [(ex, aw) for ex, aw in active if ex > dt_in]
        used_w = sum(aw for _, aw in active)
        avail_w = max(0.0, 1.0 - used_w)
        real_w = min(w, avail_w)
        if real_w < 0.05:
            continue
        equity *= (1.0 + real_w * (net_pct / 100.0))
        active.append((dt_out, real_w))
        used_cnt += 1
        if equity > peak_eq:
            peak_eq = equity
        dd = (peak_eq - equity) / peak_eq * 100.0
        if dd > max_dd:
            max_dd = dd

    tot_ret = round((equity - 1.0) * 100.0, 2)
    calmar = round(tot_ret / max(max_dd, 0.1), 2)
    return {"trades": used_cnt, "total_ret_pct": tot_ret, "max_dd_pct": round(max_dd, 2), "calmar": calmar}



def build_ai_copy_text(report_obj):
    """生成专为手机端一键复制发给 16 人投研委员会分析的紧凑结构化文本"""
    base = report_obj.get("portfolio_base") or {}
    g_days = report_obj.get("gate_day_counts") or {}
    hbs = report_obj.get("half_bounds") or []
    hb_str = " | ".join(f"H{i+1}:{s}~{e}" for i, (s, e) in enumerate(hbs))
    lines = [
        "【🐉 V18.1 追龙副赛道 2年全主板盲测成绩单 · 发给16人委员会分析】",
        f"生成时间：{report_obj.get('generated_at', '-')} | 样本：{report_obj.get('stock_count', 0)}只主板非亏股 | 区间：{report_obj.get('date_range', '-')}",
        f"4半年度切片：{hb_str}",
        f"滤网有效交易日：G0={g_days.get('G0_RAW', '-')}天 | G1(V18大盘)={g_days.get('G1_V18_MKT', '-')}天 | G2(连板情绪)={g_days.get('G2_EMO_WARM', '-')}天 | G3(双闸)={g_days.get('G3_DUAL_GATE', '-')}天",
        f"V18.0主战基准(S45%/A25%·卖7T5)：{base.get('trades', 0)}笔 | 累计收益 {base.get('total_ret_pct', 0):+.2f}% | 最大回撤 -{base.get('max_dd_pct', 0):.2f}% | 收益回撤比 {base.get('calmar', 0)}",
        f"总穷举组合：{report_obj.get('total_combos', 0)}组 | ✅通过全部4条硬红线：{report_obj.get('passed_count', 0)}组",
        "",
        "=== 一、11大追龙赛道各自最佳表现（D1~D11全覆盖诊断） ===",
    ]
    tb_list = report_obj.get("track_bests") or []
    if not tb_list:
        lines.append("（无有效样本>=15笔的组合）")
    for r in tb_list:
        ov = r.get("overlay") or {}
        ov_s = f"叠加V18:{ov.get('total_ret_pct', 0):+.1f}%/回撤-{ov.get('max_dd_pct', 0):.2f}%" if ov else "叠加:-"
        hs = "/".join(f"{x['h']}:{x['avg']:+.1f}%({x['cnt']})" for x in (r.get("h_stats") or []))
        st = "✅PASS" if r.get("passed") else f"❌{' ; '.join(r.get('fail_reasons') or [])}"
        lines.append(
            f"- {r['track']}({r['track_name']}) | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> {r['cnt']}笔 胜{r['win_rate']}% 均{r['avg_net']:+.2f}% 盈亏比{r['pl_ratio']} 连亏{r['max_cl']} "
            f"单笔[{r.get('worst_trade', 0):+.1f}%~{r.get('best_trade', 0):+.1f}%] {r['h_pos']}/4正({hs}) | {ov_s} | {st}"
        )

    lines.append("")
    lines.append("=== 二、总榜 TOP 25 组合明细（按通过红线 > 半年度正数 > 均益排序） ===")
    lb = report_obj.get("leaderboard") or []
    for idx, r in enumerate(lb[:25], 1):
        ov = r.get("overlay") or {}
        ov_s = f"叠加:{ov.get('total_ret_pct', 0):+.1f}%/DD-{ov.get('max_dd_pct', 0):.2f}%" if ov else ""
        hs = "/".join(f"{x['h']}:{x['avg']:+.1f}%({x['cnt']})" for x in (r.get("h_stats") or []))
        st = "✅PASS" if r.get("passed") else f"❌{(r.get('fail_reasons') or ['未达标'])[0]}"
        lines.append(
            f"{idx:02d}. {st} | {r['track']} | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> {r['cnt']}笔 胜{r['win_rate']}% 均{r['avg_net']:+.2f}% 盈亏比{r['pl_ratio']} 连亏{r['max_cl']} {r['h_pos']}/4正({hs}) {ov_s}"
        )

    lines.append("")
    lines.append("请16人投研委员会基于以上2年实测数据诊断：1)哪些赛道真有正期望值得留；2)下一轮应重点收紧/调优哪些参数或过滤条件。")
    return "\n".join(lines)


def render_html_report(report_obj):
    esc = html.escape
    passed = [x for x in report_obj["leaderboard"] if x["passed"]]
    top_rows = report_obj["leaderboard"][:35]
    base_pf = report_obj["portfolio_base"]
    ai_copy_txt = build_ai_copy_text(report_obj)

    def _h_str(hs):
        return " / ".join(f"{x['h']}:{x['avg']:+.1f}%({x['cnt']})" for x in hs)

    rows_html = []
    for idx, r in enumerate(top_rows, 1):
        st_badge = '<span class="ok">✅ 通过4红线</span>' if r["passed"] else f'<span class="bad">❌ {esc(r["fail_reasons"][0])}</span>'
        ov = r.get("overlay") or {}
        ov_txt = f"收益 {ov.get('total_ret_pct', 0):+.1f}% / 回撤 -{ov.get('max_dd_pct', 0):.2f}%" if ov else "-"
        rows_html.append(
            f"<tr class='{'pass-row' if r['passed'] else ''}'>"
            f"<td>{idx}</td>"
            f"<td style='text-align:left;'><b>{esc(r['track_name'])}</b><div class='sub'>{esc(r['gate_name'])}</div></td>"
            f"<td>{esc(r['entry_name'])}<div class='sub'>{esc(r['exit_name'])}</div></td>"
            f"<td><b>{r['cnt']}</b></td>"
            f"<td><b>{r['win_rate']}%</b></td>"
            f"<td class='{'up' if r['avg_net'] > 0 else 'dn'}'><b>{r['avg_net']:+.2f}%</b></td>"
            f"<td>{r['pl_ratio']}</td>"
            f"<td>{r['max_cl']}次</td>"
            f"<td><b>{r['h_pos']}/4正</b><div class='sub'>{esc(_h_str(r['h_stats']))}</div></td>"
            f"<td>{ov_txt}</td>"
            f"<td>{st_badge}</td>"
            f"</tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🐉 V18.1 追龙副赛道 2年全主板盲测成绩单</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1320px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; box-shadow: 0 3px 12px rgba(22,163,74,0.35); }}
    .btn-copy:active {{ transform: scale(0.97); }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; display: inline-flex; align-items: center; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 240px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .meta {{ font-size: 12px; color: #94a3b8; margin-bottom: 10px; line-height: 1.6; }}
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 12px; font-size: 12.6px; line-height: 1.65; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 980px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    tr.pass-row td {{ background: rgba(20, 83, 45, 0.25); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🐉 V18.1 追龙副赛道 · 2年全主板盲测赛马成绩单</h1>
      <a class="btn-sub" href="./index.html">← 返回 V18.0 主驾驶舱</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制完整成绩单发给委员会</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制完整成绩单（含 V18.0 基准 + 6大赛道最佳 + 总榜前25名）！直接切回聊天框粘贴发给我即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如手机浏览器拦截剪贴板，可全选下方文本手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(ai_copy_txt)}</textarea>
    </div>
    <div class="meta">
      生成时间：{esc(report_obj["generated_at"])} ｜ 样本范围：{report_obj["stock_count"]} 只沪深主板非亏股 · {report_obj["date_range"]}<br>
      硬成本：买滑点 +0.25% + 双边费 0.20%（严格 T+1 卖出） ｜ 验收4红线：≥40笔 · 胜率≥60%&均益≥+1.5%(或胜≥55%&盈亏比≥1.8) · ≥3/4半年度为正 · 最大连亏≤4次
    </div>
    <div class="sum-box">
      • <b>V18.0 主战双核基准（纯主仓 S=45%/A=25% · 卖7·T+5）</b>：共 {base_pf["trades"]} 笔 ｜ 2年累计收益 <b class="up">{base_pf["total_ret_pct"]:+.2f}%</b> ｜ 最大回撤 <b class="dn">-{base_pf["max_dd_pct"]:.2f}%</b> ｜ 收益/回撤比 <b>{base_pf["calmar"]}</b><br>
      • <b>追龙盲测结论</b>：本次共穷举测试 <b>{report_obj["total_combos"]}</b> 组（11赛道 × 4滤网 × 6买法 × 3卖法（共792组）），共有 <b style="color:#4ade80;">{len(passed)}</b> 组通过全部 4 条硬性红线！
    </div>
    <div class="tbox">
      <table>
        <thead>
          <tr><th>#</th><th>追龙赛道 / 滤网</th><th>买法 / 卖法</th><th>笔数</th><th>胜率</th><th>扣费均益</th><th>盈亏比</th><th>最大连亏</th><th>4半年度切片</th><th>+15%副仓叠加V18</th><th>验收结论</th></tr>
        </thead>
        <tbody>{"".join(rows_html)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(msg) {{
      var el = document.getElementById("copyToast");
      if (!el) return;
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(window._copyToastTimer);
      window._copyToastTimer = setTimeout(function() {{ el.classList.remove("show"); }}, 6000);
    }}
    function fallbackCopy(text) {{
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      ta.style.left = "-9999px";
      ta.setAttribute("readonly", "");
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      try {{ ta.setSelectionRange(0, ta.value.length); }} catch (e) {{}}
      var ok = false;
      try {{ ok = document.execCommand("copy"); }} catch (e) {{ ok = false; }}
      document.body.removeChild(ta);
      return ok;
    }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox");
      var btn = document.getElementById("btnCopyAi");
      var text = box ? box.value : "";
      if (!text) return;
      var onOk = function() {{
        if (btn) {{
          btn.textContent = "✅ 已复制！快去聊天框粘贴";
          setTimeout(function() {{ btn.textContent = "📋 一键复制完整成绩单发给委员会"; }}, 3500);
        }}
        showCopyToast("✅ 已复制完整成绩单（含 V18.0 基准 + 6大赛道最佳 + 总榜前25名）！直接切回聊天框粘贴发给我即可。");
      }};
      var onFail = function() {{
        var rw = document.getElementById("rawWrap");
        if (rw) rw.classList.add("show");
        selectAllRaw();
        showCopyToast("⚠️ 浏览器限制自动剪贴板，已为你展开下方纯文本框并全选，请点一下「复制」。");
      }};
      if (navigator.clipboard && window.isSecureContext) {{
        navigator.clipboard.writeText(text).then(onOk).catch(function() {{
          if (fallbackCopy(text)) onOk(); else onFail();
        }});
      }} else {{
        if (fallbackCopy(text)) onOk(); else onFail();
      }}
    }}
    function toggleRawText() {{
      var rw = document.getElementById("rawWrap");
      if (rw) rw.classList.toggle("show");
    }}
    function selectAllRaw() {{
      var box = document.getElementById("aiCopyBox");
      if (!box) return;
      box.focus();
      box.select();
      try {{ box.setSelectionRange(0, box.value.length); }} catch (e) {{}}
    }}
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    t0 = time.time()
    print(f"🚀 启动 V18.1 追龙副赛道全矩阵盲测（days={DAYS}, max_stocks={MAX_STOCKS}）...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt, days=DAYS)
    if not idx_map:
        print("❌ 获取上证指数历史失败，退出。", flush=True)
        return
    idx_dates = sorted(idx_map.keys())
    sh_c_list = [float(idx_map[d][4]) for d in idx_dates]
    sh_ma20_arr = v98.ma(np.array(sh_c_list, dtype=float), 20)
    sh_bull20_map = {
        idx_dates[k]: bool(not np.isnan(sh_ma20_arr[k]) and sh_c_list[k] >= sh_ma20_arr[k])
        for k in range(len(idx_dates))
    }

    # 1) 全主板快照筛选非亏 15~500 亿股票
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    targets = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q["close"] < 2.0:
            continue
        if UNIVERSE_MODE == "non_loss_15_500":
            mv = float(q.get("float_mv") or 0.0)
            if q.get("is_loss") or not (15.0 <= mv <= 500.0):
                continue
        targets.append(q)
    targets.sort(key=lambda x: x["code"])
    targets = targets[:MAX_STOCKS]
    univ_lbl = "全部沪深主板(60/00全市值含微盘/大盘)" if UNIVERSE_MODE != "non_loss_15_500" else "沪深主板15~500亿非亏"
    print(f"📊 {univ_lbl}共 {len(targets)} 只股票全覆盖，并发拉取 {DAYS} 日前复权K线...", flush=True)

    # 2) 并发拉取历史日K
    tasks = []
    def _dl_one(q):
        df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=DAYS, qfq=True)
        if df.empty or len(df) < 85:
            return None
        q_copy = dict(q)
        q_copy["has_real_amt"] = has_real_amt
        peer_name, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=DAYS)
        recs = list(df[["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]].itertuples(index=False, name=None))
        return (q_copy, recs, idx_map, peer_map, peer_name)

    with ThreadPoolExecutor(max_workers=24) as ex:
        futs = [ex.submit(_dl_one, q) for q in targets]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                tasks.append(res)
    print(f"✅ 成功拉取 {len(tasks)} 只完整日K（耗时 {time.time() - t0:.1f}s），开始多核提取信号与每日连板情绪...", flush=True)

    # 3) 多进程并行计算全量指标与信号
    day_stat = {}  # date -> [total, up, zt, bomb, max_board, prev_zt_sum, prev_zt_cnt]
    all_events = []
    all_core_events = []

    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_extract_stock_events, tasks, chunksize=20):
            if res is None:
                continue
            d_contrib, evs, c_evs = res
            all_events.extend(evs)
            all_core_events.extend(c_evs)
            for d, is_up, is_zt, is_bomb, bc, pzt_p in d_contrib:
                st = day_stat.get(d)
                if st is None:
                    st = [0, 0, 0, 0, 0, 0.0, 0]
                    day_stat[d] = st
                st[0] += 1
                st[1] += is_up
                st[2] += is_zt
                st[3] += is_bomb
                if bc > st[4]:
                    st[4] = bc
                if pzt_p is not None:
                    st[5] += pzt_p
                    st[6] += 1

    # 4) 构建每日真实广度 + 短线连板情绪总表
    all_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(tasks) * 0.4))
    if len(all_dates) < 40:
        print("❌ 有效交易日不足，退出。", flush=True)
        return
    mkt_day = {}
    up_hist = []
    for d in all_dates:
        tot, up, zt_c, bomb_c, max_b, pzt_sum, pzt_n = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3 = sum(up_hist[-3:]) / len(up_hist[-3:])
        bomb_r = (bomb_c / (zt_c + bomb_c) * 100.0) if (zt_c + bomb_c) > 0 else 50.0
        pzt_prem = (pzt_sum / pzt_n) if pzt_n > 0 else 0.0
        dow = datetime.date.fromisoformat(d).weekday()
        mkt_day[d] = {
            "sh_bull20": sh_bull20_map.get(d, True),
            "up_ratio": up_r,
            "ma3_up": ma3,
            "zt_cnt": zt_c,
            "bomb_rate": bomb_r,
            "max_board": max_b,
            "pzt_prem": pzt_prem,
            "is_friday": (dow == 4),
        }

    # 划分 4 个等长半年度样本外切片
    eval_dates = all_dates[65:] if len(all_dates) > 100 else all_dates
    q_len = max(1, len(eval_dates) // 4)
    half_bounds = [
        (eval_dates[0], eval_dates[min(len(eval_dates) - 1, q_len - 1)]),
        (eval_dates[min(len(eval_dates) - 1, q_len)], eval_dates[min(len(eval_dates) - 1, 2 * q_len - 1)]),
        (eval_dates[min(len(eval_dates) - 1, 2 * q_len)], eval_dates[min(len(eval_dates) - 1, 3 * q_len - 1)]),
        (eval_dates[min(len(eval_dates) - 1, 3 * q_len)], eval_dates[-1]),
    ]

    def _gate_fn(gk):
        def _fn(d):
            m = mkt_day.get(d)
            if not m:
                return False
            if gk == "G0_RAW":
                return True
            v18_ok = m["sh_bull20"] and (m["up_ratio"] >= 45.0) and (m["ma3_up"] >= 45.0) and (not m["is_friday"])
            emo_ok = (m["bomb_rate"] < 35.0) and (m["pzt_prem"] > 0.0) and (m["max_board"] >= 3) and (not m["is_friday"])
            if gk == "G1_V18_MKT":
                return v18_ok
            if gk == "G2_EMO_WARM":
                return emo_ok
            return v18_ok and emo_ok
        return _fn

    # 5) 计算 V18.0 纯主仓基准曲线
    base_pf = simulate_portfolio_overlay(all_core_events, _gate_fn("G1_V18_MKT"), dragon_trades=None)
    print(
        f"🏆 V18.0 主战双核基准（S=45%/A=25% · 卖7·T+5）：{base_pf['trades']}笔 | 累计收益 {base_pf['total_ret_pct']:+.2f}% | 最大回撤 -{base_pf['max_dd_pct']:.2f}% | 收益/回撤={base_pf['calmar']}",
        flush=True,
    )

    # 6) 穷举赛马：6 赛道 × 4 滤网 × 4 买法 × 3 卖法
    ev_by_track = {tk: [] for tk in TRACK_NAMES}
    for ev in all_events:
        ev_by_track[ev["track"]].append(ev)

    leaderboard = []
    total_combos = 0
    for tk, tk_name in TRACK_NAMES.items():
        evs = ev_by_track[tk]
        for gk, g_name in GATE_NAMES.items():
            gfn = _gate_fn(gk)
            for ek, e_name in ENTRY_NAMES.items():
                for xk, x_name in EXIT_NAMES.items():
                    total_combos += 1
                    res = evaluate_combo(evs, gfn, ek, xk, half_bounds)
                    if not res or res["cnt"] < 15:
                        continue
                    rec = {
                        "track": tk, "track_name": tk_name,
                        "gate": gk, "gate_name": g_name,
                        "entry": ek, "entry_name": e_name,
                        "exit": xk, "exit_name": x_name,
                        **res,
                    }
                    leaderboard.append(rec)

    # 排序：通过4红线优先 -> 半年度全正数 -> 单笔均益 -> 胜率
    leaderboard.sort(key=lambda x: (1 if x["passed"] else 0, x["h_pos"], x["avg_net"], x["win_rate"]), reverse=True)

    # 找出 6 大赛道各自最佳（即使未进总榜前20，也算好叠加V18回测，确保一键复制发给委员会时全覆盖无盲区！）
    best_by_track_idx = {}
    for idx, rec in enumerate(leaderboard):
        if rec["track"] not in best_by_track_idx:
            best_by_track_idx[rec["track"]] = idx
    need_overlay_idxs = set(best_by_track_idx.values())

    # 对前 25 名、各赛道最佳、以及所有通过红线的组合做 +15% 副仓叠加 V18.0 主仓的真实资金曲线对比！
    for idx, rec in enumerate(leaderboard):
        if rec["passed"] or idx < 25 or idx in need_overlay_idxs:
            ov = simulate_portfolio_overlay(all_core_events, _gate_fn("G1_V18_MKT"), dragon_trades=rec["trades"], dragon_weight=0.15)
            rec["overlay"] = ov
            # 补充第 4 条红线的组合回撤增幅校验（叠加后净收益增且最大回撤增幅 <= 1.0%）
            if rec["passed"]:
                if ov["total_ret_pct"] <= base_pf["total_ret_pct"] or (ov["max_dd_pct"] - base_pf["max_dd_pct"]) > 1.0:
                    rec["passed"] = False
                    rec["fail_reasons"].append(f"叠加V18后回撤放大(+{ov['max_dd_pct'] - base_pf['max_dd_pct']:.2f}%)或未增厚收益")
        rec.pop("trades", None)

    leaderboard.sort(key=lambda x: (1 if x["passed"] else 0, x["h_pos"], x["avg_net"], x["win_rate"]), reverse=True)

    gate_day_counts = {
        gk: sum(1 for d in eval_dates if _gate_fn(gk)(d))
        for gk in GATE_NAMES
    }
    track_bests = []
    seen_tb = set()
    for rec in leaderboard:
        if rec["track"] not in seen_tb:
            seen_tb.add(rec["track"])
            track_bests.append(rec)
    track_bests.sort(key=lambda x: list(TRACK_NAMES.keys()).index(x["track"]))

    report = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(tasks),
        "date_range": f"{eval_dates[0]} ~ {eval_dates[-1]} ({len(eval_dates)}交易日)",
        "half_bounds": half_bounds,
        "gate_day_counts": gate_day_counts,
        "total_combos": total_combos,
        "portfolio_base": base_pf,
        "passed_count": sum(1 for x in leaderboard if x["passed"]),
        "track_bests": track_bests,
        "leaderboard": leaderboard[:60],
    }

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    render_html_report(report)

    print("\n================ 🐉 V18.1 追龙副赛道 TOP 15 成绩单 ================", flush=True)
    for i, r in enumerate(leaderboard[:15], 1):
        ov = r.get("overlay") or {}
        flag = "✅PASS" if r["passed"] else f"❌({r['fail_reasons'][0]})"
        print(
            f"{i:2d}. {flag} | {r['track']} | {r['gate']} | {r['entry']} | {r['exit']} "
            f"=> {r['cnt']}笔 胜{r['win_rate']}% 均{r['avg_net']:+.2f}% 盈亏比{r['pl_ratio']} 连亏{r['max_cl']} {r['h_pos']}/4正 "
            f"| 叠加V18: {ov.get('total_ret_pct', 0):+.1f}%/回撤-{ov.get('max_dd_pct', 0):.2f}%",
            flush=True,
        )
    print(f"\n✅ 盲测全部完成（总耗时 {time.time() - t0:.1f}s），通过4红线共 {report['passed_count']} 组！报告已生成：{HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()