#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.6 全市场 6 大正交 Alpha 家族 × 5 套超短卖法（140组）大样本炼金引擎
（20路并发 · 自动补齐6年318万根K线 · 0未来函数 · 无numpy纯净合并 · 严格无杠杆锁槽仿真）

彻底跳出老版本单策略思维，以 29 人委员会联合视角同台盲测 6 大完全不同机制的 A 股超短 Alpha 家族：
  家族1 (F1A~F1E)：黄金真空起势纯血系（V32.4 实证正向核心去毒进化）
  家族2 (F2A~F2D)：超短圣杯 / 极度轻压低位高弹性反追高系（独立大样本重构 S3）
  家族3 (F3A~F3E)：强股急跌错杀 / 连阴恐慌 / 极度超卖冰点反抽系（专攻熊市/震荡市暴利）
  家族4 (F4A~F4D)：大盘分歧/冰点日逆势抗跌真主力 Alpha 系（买在分歧、卖在一致）
  家族5 (F5A~F5D)：地量阳包阴 / 低位跳空不补 / 20日生命线企稳结构系
  家族6 (F6A~F6D)：大阳次日深水错杀 / 首板深低开 / 极致缩量破箱反人性套利系
  + R0/R1 现行原版锚点对照

并同步打破「-2.8% 盘中硬止损」单卖法枷锁，同台盲测 5 套超短卖法（全部贴合 <10% 吃肉就跑）：
  E1_X2_FAST      : 竞价>=+2%跑 / +4.5%快刀 / -2.8%盘中硬损 / 2日清
  E2_OVN_1D       : 极致隔夜 T+1 落袋（高开>=+1.5%跑 / +4.0%跑 / -3.5%损 / T+1收盘全清）
  E3_WIDE_STOP_2D : 防假摔宽损快刀（竞价>=+2%跑 / +4.5%快刀 / -4.5%宽损防洗盘 / 2日清）
  E4_CLOSE_STOP2D : 盘中不乱砍·收盘止损快刀（盘中只防-6.5%核按钮 / 收盘破-3.0%才砍 / +4.0%落袋 / 2日清）
  E5_BITE55_3D    : 3日保本吃中肉（-3.5%损 / +3.0%抬保本 / +5.5%落袋 / 3日清）

自动输出：
  1) 6 大家族最优卖法全景对比表（全 6 年样本 + 训/盲/熊分拆 + 严格锁槽实盘 3 仓复利）
  2) 【铁血三重门禁圣杯榜】（强制 6 年>=300笔 + 训/盲/熊三段全正！）
  3) 【跨家族正交联军 6 年实盘账户仿真】（从不同家族各取最强正交王牌拼成 3 仓 & 2 仓全天候印钞机！）
"""
import argparse
import datetime
import glob
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

DAYS = int(os.environ.get("BT_DAYS", "1500"))
MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "0"))
WORKERS = int(os.environ.get("BT_WORKERS", "10"))
SHARDS_DIR_DEFAULT = os.environ.get("BT_SHARDS_DIR", "bt_wide_shards")
REPORT_OUT_DEFAULT = os.environ.get("BT_REPORT_OUT", "backtest_t1_6y_report.txt")

FRIC_NORMAL = 0.0026   # 正常双边真实摩擦（佣金+印花+正常滑点）
FRIC_STOP = 0.0033     # 止损盘口冲击摩擦
DIP_PIERCE = 0.0010    # 低吸挂单必须击穿0.10%才算真实成交

EXITS_META = [
    ("E1_X2_FAST",      "竞价>=+2%跑 / +4.5%快刀 / -2.8%盘中损 / 2日清"),
    ("E2_OVN_1D",       "极致隔夜T+1（高开>=+1.5%跑 / +4.0%跑 / -3.5%损 / T+1收盘全清）"),
    ("E3_WIDE_STOP_2D", "防假摔宽损快刀（竞价>=+2%跑 / +4.5%快刀 / -4.5%宽损 / 2日清）"),
    ("E4_CLOSE_STOP2D", "盘中不乱砍·收盘止损（盘中只防-6.5%核 / 收盘破-3.0%砍 / +4.0%跑 / 2日清）"),
    ("E5_BITE55_3D",    "3日保本吃中肉（-3.5%损 / +3.0%抬保本 / +5.5%落袋 / 3日清）"),
]
EXITS_ORDER = [x[0] for x in EXITS_META]
EXITS_DESC = {x[0]: x[1] for x in EXITS_META}

MODELS_META = [
    # ---- 家族 1：黄金真空起势纯血系 ----
    ("F1A_GOLD4_AUC",     "F1", "【家族1·真空起势】纯血4金(真空ov05<=12%+距压>=4%+3~4灯+pct>=3.5%+win<=70%)→竞价"),
    ("F1B_GOLD4_GREEN",   "F1", "【家族1·真空起势】同F1A纯血4金 → 次日只买绿开(-3.5%~0.0%)不追红"),
    ("F1C_GOLD4_DIP12",   "F1", "【家族1·真空起势】同F1A纯血4金 → 次日盘中击穿 -1.2% 低吸"),
    ("F1D_GOLD4_TURN",    "F1", "【家族1·真空起势】F1A + 温和换手2~6% + 量比1.1~1.95x → 开-3.5%~+0.5%"),
    ("F1E_GOLD4_ELAST",   "F1", "【家族1·真空起势】F1A + 反死水scr>=14 + 换手<=8% → 开-3.5%~+0.5%"),
    # ---- 家族 2：超短圣杯 / 极度轻压低位反追高系 ----
    ("F2A_GRAIL_GREEN",   "F2", "【家族2·轻压圣杯】pos<=45%+g60<=15%+ov05<=10%+ov12<=15%+scr>=14+企稳→绿开(大盘<=+0.5%)"),
    ("F2B_GRAIL_DIP15",   "F2", "【家族2·轻压圣杯】同F2A极度轻压低位圣杯 → 次日盘中击穿 -1.5% 低吸"),
    ("F2C_GRAIL_REDK",    "F2", "【家族2·轻压圣杯】F2A + 当日缩量小阴/十字星(-3%~+0.5%,V<=0.95*maV5)→绿开"),
    ("F2D_GRAIL_WIDE",    "F2", "【家族2·轻压圣杯】宽圣杯(pos<=55%+g60<=20%+ov05<=12%+scr>=14+企稳)→绿开-2.8~-0.5%"),
    # ---- 家族 3：强股急跌错杀 / 连阴恐慌 / 超卖冰点反抽系 ----
    ("F3A_PANIC_3DN_OP",  "F3", "【家族3·错杀反抽】近15日有大阳/涨停+连阴3日累跌-5.5~-15%+承接>=35%→绿开反抽"),
    ("F3B_PANIC_3DN_DIP", "F3", "【家族3·错杀反抽】同F3A强基因3连阴错杀 → 次日盘中击穿 -1.5% 恐慌低吸"),
    ("F3C_WASH_DROP_OP",  "F3", "【家族3·错杀反抽】中低位趋势未坏+单日急杀-4~-7.5%(缩量或长下影)→次日绿开反包"),
    ("F3D_WASH_DROP_DIP", "F3", "【家族3·错杀反抽】同F3C单日急杀洗盘针 → 次日盘中击穿 -1.5% 低吸"),
    ("F3E_EXTREME_RSI",   "F3", "【家族3·错杀反抽】极度超卖(RSI6<=20+5日跌<=-8%+pos<=65%+缩量止跌)→次日绿开弹射"),
    # ---- 家族 4：大盘分歧/冰点日逆势抗跌真主力 Alpha 系 ----
    ("F4A_MKT_DIP_YANG",  "F4", "【家族4·分歧Alpha】大盘跌<=-0.6%分歧日+个股逆势中阳(2.5~7.5%,跑赢>=2.5%)+防撞墙→竞价"),
    ("F4B_MKT_DIP_GRN",   "F4", "【家族4·分歧Alpha】同F4A大盘分歧日逆势强阳 → 次日只买绿开(-3.0%~0.0%)"),
    ("F4C_MKT_DIP_LOW",   "F4", "【家族4·分歧Alpha】中证1000跌<=-1.5%冰点日+低位真空股逆势收红(0~4.5%)→竞价"),
    ("F4D_DIV_REBOUND",   "F4", "【家族4·分歧Alpha】上证连跌2日(<=-1.2%)+低位轻压抗跌股(-2~+3%,win<=65%)→竞价修复"),
    # ---- 家族 5：地量反包 / 缺口突破 / 20日生命线企稳结构系 ----
    ("F5A_DRY_ENGULF",    "F5", "【家族5·形态结构】前日地量阴(<=0.85*maV20)+今日放量阳包阴(2.5~7.5%)+轻压→竞价"),
    ("F5B_DRY_ENG_DIP",   "F5", "【家族5·形态结构】同F5A地量阳包阴 → 次日盘中击穿 -1.2% 低吸"),
    ("F5C_GAP_HOLD_OP",   "F5", "【家族5·形态结构】低位跳空>=1.2%不补昨高+轻压(ov05<=15%)非涨停→次日绿开-3~+0.5%"),
    ("F5D_MA20_KISS",     "F5", "【家族5·形态结构】向上20日线精准回踩企稳阳(低点触MA20±1.5%收阳)+轻压→绿开"),
    # ---- 家族 6：A股微结构反人性套利系 ----
    ("F6A_BIGYANG_DIVE",  "F6", "【家族6·微结构套利】昨日中大阳(5~9.5%非涨停)+低位轻压→次日深水击穿 -2.5% 接血筹"),
    ("F6B_ZT_LOW_OPEN",   "F6", "【家族6·微结构套利】低位首板(pos<=55%+换4~12%)→次日竞价恐慌深低开-4.5~-1.5%直买"),
    ("F6C_COIL_BO_AUC",   "F6", "【家族6·微结构套利】5日极致缩量窄箱(<=8%,均量<=0.75*maV20)+今日温和破箱+真空→竞价"),
    ("F6D_COIL_BO_DIP",   "F6", "【家族6·微结构套利】同F6C极致缩量破箱 → 次日盘中击穿 -1.2% 低吸"),
    # ---- 现行原版锚点 ----
    ("R0_M01_REF_AUC",    "REF", "【现行锚点A1】原版真三图2+启 + 防撞墙 + 双指数 + 避周五 → 竞价"),
    ("R1_M01_REF_DIP",    "REF", "【现行锚点A7】原版真三图2+启 + 防撞墙 + 上证MA20 → 盘中 -1.2% 低吸"),
]
MODEL_CODES = [m[0] for m in MODELS_META]
MODEL_FAM = {m[0]: m[1] for m in MODELS_META}
MODEL_DESC = {m[0]: m[2] for m in MODELS_META}
MODEL_IDX = {m[0]: idx for idx, m in enumerate(MODELS_META)}


def get_bj_now_str() -> str:
    dt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def wilson_lower(wins: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        return 0.0
    p = wins / total
    denom = 1.0 + z * z / total
    center = p + z * z / (2.0 * total)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - rad) / denom) * 100.0


def is_one_word_zt(o, h, l, c, prev_c):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c >= zt_p - 1e-4) and (abs(h - l) <= max(0.01, c * 0.001))


def is_one_word_dt(o, h, l, c, prev_c):
    if prev_c <= 0:
        return False
    dt_p = math.floor(prev_c * 0.9 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c <= dt_p + 1e-4) and (abs(h - l) <= max(0.01, c * 0.001))


def is_zt_bar(h, c, prev_c):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c >= zt_p - 1e-4) and (abs(c - h) <= 1e-4)


def calc_ov_sup_at(H, L, C, V, k: int):
    """严格因果计算单日近0~5%套牢、+2~12%套牢与脚下-10%~0%筹码承接"""
    ci = float(C[k])
    if ci <= 0:
        return 20.0, 20.0, 30.0
    s0 = max(0, k - 59)
    lo05, hi05 = ci * 1.005, ci * 1.05
    lo12, hi12 = ci * 1.02, ci * 1.12
    losp, hisp = ci * 0.90, ci * 1.01
    tot_v = v05 = v12 = vsp = 0.0
    span = max(k - s0 + 1, 1)
    for j in range(s0, k + 1):
        vj = float(V[j])
        if vj <= 0:
            continue
        wv = vj * (0.5 + 0.5 * ((j - s0 + 1) / span))
        tot_v += wv
        hj, lj = float(H[j]), float(L[j])
        if hj <= lj + 1e-6:
            if lo05 <= hj <= hi05:
                v05 += wv
            if lo12 <= hj <= hi12:
                v12 += wv
            if losp <= hj <= hisp:
                vsp += wv
        else:
            rng = hj - lj
            if not (hj < lo05 or lj > hi05):
                v05 += wv * (max(0.0, min(hj, hi05) - max(lj, lo05)) / rng)
            if not (hj < lo12 or lj > hi12):
                v12 += wv * (max(0.0, min(hj, hi12) - max(lj, lo12)) / rng)
            if not (hj < losp or lj > hisp):
                vsp += wv * (max(0.0, min(hj, hisp) - max(lj, losp)) / rng)
    if tot_v <= 0:
        return 20.0, 20.0, 30.0
    return (v05 / tot_v * 100.0), (v12 / tot_v * 100.0), (vsp / tot_v * 100.0)


def fetch_full_6y_kline(sym: str, days: int = 1500, qfq: bool = True):
    """防腾讯 640 根截断补齐器：确保个股与指数 2020~2026 全 6 年无缝覆盖"""
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    df, src, has_real_amt = v98.fetch_daily_kline(sym, days=days, qfq=qfq)
    if df is None or df.empty:
        return pd.DataFrame(), src, False
    if len(df) >= 950:
        return df, src, has_real_amt

    first_d = str(df["date"].iloc[0])
    if first_d <= "2021-06-01":
        return df, src, has_real_amt

    fq = "qfq" if qfq else ""
    try:
        end_dt = (datetime.date.fromisoformat(first_d) - datetime.timedelta(days=1)).isoformat()
        sess = v98.get_session()
        extra_chunks = []
        for s_dt, e_dt in (("2020-01-01", min("2022-06-30", end_dt)), ("2022-07-01", end_dt)):
            if s_dt > e_dt:
                continue
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,{s_dt},{e_dt},640,{fq}"
            r = sess.get(url, timeout=6).json()
            node = r.get("data", {}).get(sym, {})
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(v98.to_float, row[1:6])
                    if c <= 0:
                        continue
                    est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                    data.append((row[0], o, h, l, c, v, est_amt, np.nan))
                if data:
                    extra_chunks.append(pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]))
        if extra_chunks:
            full_df = pd.concat(extra_chunks + [df], ignore_index=True)
            full_df = full_df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
            return full_df, src + "+分段补齐", has_real_amt
    except Exception:
        pass
    return df, src, has_real_amt


def simulate_5_exits(O, H, L, C, dates, buy_idx, buy_px):
    """一次撮合 5 套截然不同的超短卖法（严格因果、先损后盈、一字跌停锁死），返回紧凑数组 [r0, ds0, r1, ds1, ...]"""
    n = len(C)
    out = []
    for xm in EXITS_ORDER:
        be_armed = False
        be_px = buy_px * 1.003
        if xm == "E1_X2_FAST":
            stop_r, tp_r, auc_r, max_d, close_stop = 0.972, 1.045, 1.020, 2, None
        elif xm == "E2_OVN_1D":
            stop_r, tp_r, auc_r, max_d, close_stop = 0.965, 1.040, 1.015, 1, None
        elif xm == "E3_WIDE_STOP_2D":
            stop_r, tp_r, auc_r, max_d, close_stop = 0.955, 1.045, 1.020, 2, None
        elif xm == "E4_CLOSE_STOP2D":
            stop_r, tp_r, auc_r, max_d, close_stop = 0.935, 1.040, 1.020, 2, 0.970
        else:  # E5_BITE55_3D
            stop_r, tp_r, auc_r, max_d, close_stop = 0.965, 1.055, 1.025, 3, None

        res_ret, res_ds = None, None
        cur_max_d = max_d
        for step in range(1, 13):
            j = buy_idx + step
            if j >= n:
                break
            oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            if is_one_word_dt(oj, hj, lj, cj, prev_c):
                continue

            cur_stop = be_px if (xm == "E5_BITE55_3D" and be_armed) else (buy_px * stop_r)

            if oj <= cur_stop:
                res_ret = round(((oj - buy_px) / buy_px - FRIC_STOP) * 100.0, 2)
                res_ds = dates[j]
                break

            if step == 1 and oj >= buy_px * auc_r:
                res_ret = round(((oj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
                res_ds = dates[j]
                break

            if lj <= cur_stop:
                res_ret = round(((cur_stop - buy_px) / buy_px - FRIC_STOP) * 100.0, 2)
                res_ds = dates[j]
                break

            tp_px = buy_px * tp_r
            if hj >= tp_px:
                res_ret = round(((tp_px - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
                res_ds = dates[j]
                break

            if xm == "E5_BITE55_3D" and hj >= buy_px * 1.030:
                be_armed = True

            if is_zt_bar(hj, cj, prev_c):
                cur_max_d = max(cur_max_d, step + 1)
                continue

            if close_stop is not None and cj <= buy_px * close_stop:
                res_ret = round(((cj - buy_px) / buy_px - FRIC_STOP) * 100.0, 2)
                res_ds = dates[j]
                break

            if step >= cur_max_d:
                res_ret = round(((cj - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
                res_ds = dates[j]
                break

        if res_ret is None:
            lj_idx = min(n - 1, buy_idx + 1)
            res_ret = round(((float(C[lj_idx]) - buy_px) / buy_px - FRIC_NORMAL) * 100.0, 2)
            res_ds = dates[lj_idx]
        out.append(res_ret)
        out.append(res_ds)
    return out


def eval_stock_6families_df(
    df, code, capital, float_mv, idx_map, sh_bull_map, z1k_bull_map,
    sh_info_map, z1k_ret_map, peer_name, peer_map, has_real_amt=False
):
    import numpy as np
    import core_v98 as v98

    if df is None or df.empty or len(df) < 120:
        return [], {}
    cap_use = float(capital) if (capital and float(capital) > 1e5) else 1e7
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap_use, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=DAYS,
    )
    n = s["n"]
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    yr_cov = {d[:4]: 1 for d in dates}

    pos250, gain60, winner, scr = s["pos_250"], s["gain60"], s["winner"], s["scr"]
    lights, pct, vr5, zt, turn = s["lights"], s["pct"], s["vr5"], s["zt"], s["turn"]
    vwap_hold, alpha_id = s["vwap_hold"], s["alpha_id"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]
    big_press = s["big_press"]
    ma5, ma10, ma20, ma60 = s["ma5"], s["ma10"], s["ma20"], s["ma60"]

    avg_amt20 = v98.ma(A, 20)
    ma_v5 = v98.ma(V, 5)
    ma_v20 = v98.ma(V, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5)

    # 向量化衍生指标
    ret3d = np.zeros(n, dtype=float)
    ret5d = np.zeros(n, dtype=float)
    ret3d[3:] = (C[3:] / np.maximum(C[:-3], 0.001) - 1.0) * 100.0
    ret5d[5:] = (C[5:] / np.maximum(C[:-5], 0.001) - 1.0) * 100.0

    # Wilder RSI6
    diff_c = np.zeros(n, dtype=float)
    diff_c[1:] = C[1:] - C[:-1]
    up_m = v98.tdx_sma(np.maximum(diff_c, 0.0), 6, 1)
    dn_m = v98.tdx_sma(np.maximum(-diff_c, 0.0), 6, 1)
    rsi6 = np.where((up_m + dn_m) > 1e-8, up_m / np.maximum(up_m + dn_m, 1e-8) * 100.0, 50.0)

    # 连续下跌/收阴天数 & 近15日强阳基因
    dn_bar = (C < O) | (pct < -0.3)
    dn_cnt3 = v98.count_cond(dn_bar, 3)
    big_yang_any = zt | ((pct >= 5.0) & (C > O) & (vr5 >= 1.25))
    big_yang_cnt15 = v98.count_cond(big_yang_any, 15)

    # 下影线与实体
    body = np.abs(C - O)
    low_shd = np.minimum(O, C) - L

    # 5日极致窄箱缩量（前5日）
    h5_prev = v98.ref(v98.hhv(H, 5), 1)
    l5_prev = v98.ref(v98.llv(L, 5), 1)
    amp5_prev = (h5_prev - l5_prev) / np.maximum(np.nan_to_num(l5_prev, nan=1.0), 0.001) * 100.0
    v5_prev_ratio = v98.ref(ma_v5, 1) / np.maximum(np.nan_to_num(v98.ref(ma_v20, 1), nan=1.0), 1.0)

    # 20日线向上
    ma20_up = (~np.isnan(ma20)) & (~np.isnan(v98.ref(ma20, 5))) & (ma20 >= v98.ref(ma20, 5))

    # 原版排雷与三图参考
    qi_cnt_ref = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
    tu_cnt_ref = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    clash_ref = (qi_cnt_ref > 0) & (tu_cnt_ref > 0)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]
    above_short_ma = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    # 大盘序列数组
    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    z1k_ok = np.array([bool(z1k_bull_map.get(d, True)) for d in dates], dtype=bool)
    dual_bull = sh_ok & z1k_ok
    sh_ret1 = np.array([float(sh_info_map.get(d, (0.0, 0.0, 0.0))[0]) for d in dates], dtype=float)
    sh_op1 = np.array([float(sh_info_map.get(d, (0.0, 0.0, 0.0))[1]) for d in dates], dtype=float)
    sh_ret2 = np.array([float(sh_info_map.get(d, (0.0, 0.0, 0.0))[2]) for d in dates], dtype=float)
    z1k_ret1 = np.array([float(z1k_ret_map.get(d, 0.0)) for d in dates], dtype=float)
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)

    # 真实非一字首板
    not_one_word = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    prev_zt = np.zeros(n, dtype=bool)
    prev_zt[1:] = zt[:-1]
    first_zt = liq_ok & zt & not_one_word & (~prev_zt) & (~fatal_bar)

    # ================= 6 大家族向量化粗筛并集（仅对命中柱计算 ov05，极致加速！） =================
    # F1: 纯血真空起势
    m_f1 = liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref) & (C > O) & vwap_hold & above_short_ma & (pos250 <= 60.0) & (gain60 < 38.0) & (winner <= 70.0) & (pct >= 3.5) & (pct <= 8.5) & (vr5 >= 1.0) & (vr5 <= 2.2) & (turn >= 2.0) & (lights >= 3) & (lights <= 4)
    # F2: 轻压低位圣杯
    m_f2 = liq_ok & (~zt) & (~fatal_bar) & (pos250 <= 55.0) & (gain60 <= 20.0) & (scr >= 14.0) & (ret5d >= -5.0) & (ret5d <= 5.0) & (lights <= 4) & (pct >= -4.0) & (pct <= 4.0)
    # F3: 急跌错杀 / 连阴冰点 / 超卖
    m_f3a = liq_ok & (~zt) & (pct > -9.2) & (big_yang_cnt15 >= 1) & (dn_cnt3 == 3) & (ret3d <= -5.5) & (ret3d >= -15.0) & (pos250 <= 70.0)
    m_f3c = liq_ok & (~zt) & (pct <= -4.0) & (pct >= -7.5) & (pos250 <= 65.0) & ((~np.isnan(ma60)) & (C >= ma60 * 0.97)) & ((vr5 <= 1.35) | (low_shd >= body * 0.6))
    m_f3e = liq_ok & (~zt) & (pct > -9.2) & (rsi6 <= 20.0) & (ret5d <= -8.0) & (pos250 <= 65.0) & (vr5 <= 1.25)
    # F4: 大盘分歧/冰点逆势 Alpha
    m_f4a = liq_ok & (~zt) & (~fatal_bar) & ((sh_ret1 <= -0.6) | (z1k_ret1 <= -0.8)) & (C > O) & vwap_hold & (pct >= 2.5) & (pct <= 7.5) & (alpha_id >= 2.5) & (pos250 <= 65.0)
    m_f4c = liq_ok & (~zt) & (~fatal_bar) & (z1k_ret1 <= -1.5) & (pct >= 0.0) & (pct <= 4.5) & (pos250 <= 55.0)
    m_f4d = liq_ok & (~zt) & (~fatal_bar) & (sh_ret2 <= -1.2) & (pct >= -2.0) & (pct <= 3.0) & (winner <= 65.0) & (pos250 <= 55.0)
    # F5: 地量阳包阴 / 跳空不补 / 回踩20日线
    prev_c_lt_o = np.zeros(n, dtype=bool); prev_c_lt_o[1:] = C[:-1] < O[:-1]
    prev_o_arr = np.zeros(n, dtype=float); prev_o_arr[1:] = O[:-1]
    prev_h_arr = np.zeros(n, dtype=float); prev_h_arr[1:] = H[:-1]
    prev_dry = np.zeros(n, dtype=bool); prev_dry[1:] = V[:-1] <= np.nan_to_num(ma_v20[:-1], nan=1e18) * 0.85
    m_f5a = liq_ok & (~zt) & (~fatal_bar) & prev_c_lt_o & prev_dry & (C > prev_o_arr) & (pct >= 2.5) & (pct <= 7.5) & (vr5 >= 1.15) & (pos250 <= 60.0)
    m_f5c = liq_ok & (~zt) & (~fatal_bar) & (O > prev_h_arr * 1.012) & (L >= prev_h_arr * 0.998) & (pos250 <= 55.0) & (C >= O * 0.99)
    m_f5d = liq_ok & (~zt) & (~fatal_bar) & ma20_up & (L <= ma20 * 1.015) & (L >= ma20 * 0.985) & (C >= ma20) & (C > O) & (pct >= 0.5) & (pct <= 5.0) & (pos250 <= 60.0)
    # F6: 反人性微结构套利
    m_f6a = liq_ok & (~zt) & (~fatal_bar) & (pct >= 5.0) & (pct <= 9.5) & (C > O) & (vr5 >= 1.2) & (pos250 <= 60.0)
    m_f6b = first_zt & (pos250 <= 55.0) & (turn >= 4.0) & (turn <= 12.0)
    m_f6c = liq_ok & (~zt) & (~fatal_bar) & (amp5_prev <= 8.0) & (v5_prev_ratio <= 0.75) & (pct >= 3.0) & (pct <= 7.0) & (vr5 >= 1.3) & (vr5 <= 2.5) & (pos250 <= 60.0)
    # REF: 原版锚点
    m_ref = liq_ok & (~zt) & (~fatal_bar) & (~big_press) & (~clash_ref) & (winner <= 85.0) & vwap_hold & (qi_cnt_ref >= 2) & (lights >= 3) & (lights <= 4) & (vr5 >= 1.0) & (vr5 < 2.0)

    any_m = m_f1 | m_f2 | m_f3a | m_f3c | m_f3e | m_f4a | m_f4c | m_f4d | m_f5a | m_f5c | m_f5d | m_f6a | m_f6b | m_f6c | m_ref
    cand_idxs = np.where(any_m[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))

    last_hit = {m: -99 for m in MODEL_CODES}
    records = []

    def add_trade(mcode, buy_idx, buy_px, score_rank):
        if buy_idx < 0 or buy_idx >= n - 2 or buy_px is None or buy_px <= 0:
            return
        d_buy = dates[buy_idx]
        yr = d_buy[:4]
        if yr < "2020":
            return
        if buy_idx - last_hit[mcode] < 5:
            return
        last_hit[mcode] = buy_idx
        ex5 = simulate_5_exits(O, H, L, C, dates, buy_idx, buy_px)
        records.append([MODEL_IDX[mcode], d_buy, yr, code, score_rank, ex5])

    def try_t1_auc(t0_idx, lo_pct=-3.5, hi_pct=1.0):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        return o1 if (lo_pct <= op_pct <= hi_pct) else None

    def try_t1_dip(t0_idx, dip_pct=-1.2, max_open_pct=1.5):
        t1 = t0_idx + 1
        ref_c = float(C[t0_idx])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            return None
        op_pct = (o1 - ref_c) / ref_c * 100.0
        lim_px = ref_c * (1.0 + dip_pct / 100.0)
        pierce_px = lim_px - ref_c * DIP_PIERCE
        if -3.5 <= op_pct <= max_open_pct and l1 <= pierce_px:
            return min(o1, lim_px)
        return None

    for i in cand_idxs:
        i = int(i)
        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        no_wall = (rd > 3.0) and (o05 < 20.0)
        vacuum = (rd >= 4.0) and (o05 <= 12.0)

        p250_i = float(pos250[i])
        g60_i = float(gain60[i])
        scr_i = float(scr[i])
        vr_i = float(vr5[i])
        tn_i = float(turn[i])
        pct_i = float(pct[i])
        sh_i = bool(sh_ok[i])
        db_i = bool(dual_bull[i])
        dow_t1 = int(dow_arr[i + 1])
        sh_op_t1 = float(sh_op1[i + 1])

        sc_i = round(float(100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250_i * 0.25 + min(scr_i, 24.0) * 0.35), 2)

        # ---- 家族 1：黄金真空起势纯血系 ----
        if bool(m_f1[i]) and vacuum:
            b_a = try_t1_auc(i, -3.5, 1.0)
            b_g = try_t1_auc(i, -3.5, 0.0)
            b_d = try_t1_dip(i, -1.2, 1.5)
            b_h = try_t1_auc(i, -3.5, 0.5)
            if b_a:
                add_trade("F1A_GOLD4_AUC", i + 1, b_a, sc_i)
            if b_g:
                add_trade("F1B_GOLD4_GREEN", i + 1, b_g, sc_i)
            if b_d:
                add_trade("F1C_GOLD4_DIP12", i + 1, b_d, sc_i)
            if (2.0 <= tn_i <= 6.0) and (1.1 <= vr_i <= 1.95) and b_h:
                add_trade("F1D_GOLD4_TURN", i + 1, b_h, sc_i)
            if (scr_i >= 14.0) and (tn_i <= 8.0) and b_h:
                add_trade("F1E_GOLD4_ELAST", i + 1, b_h, sc_i)

        # ---- 家族 2：超短圣杯 / 极度轻压低位反追高系 ----
        if bool(m_f2[i]):
            if p250_i <= 45.0 and g60_i <= 15.0 and o05 <= 10.0 and o12 <= 15.0:
                if sh_op_t1 <= 0.5:
                    b_gr = try_t1_auc(i, -3.0, -0.3)
                    if b_gr:
                        add_trade("F2A_GRAIL_GREEN", i + 1, b_gr, sc_i + 5.0)
                        mv5_i = float(ma_v5[i]) if not math.isnan(float(ma_v5[i])) else 1e18
                        if (-3.0 <= pct_i <= 0.5) and (float(V[i]) <= mv5_i * 0.95):
                            add_trade("F2C_GRAIL_REDK", i + 1, b_gr, sc_i + 7.0)
                b_gd = try_t1_dip(i, -1.5, 0.5)
                if b_gd:
                    add_trade("F2B_GRAIL_DIP15", i + 1, b_gd, sc_i + 5.0)
            if o05 <= 12.0 and sh_op_t1 <= 0.5:
                b_gw = try_t1_auc(i, -2.8, -0.5)
                if b_gw:
                    add_trade("F2D_GRAIL_WIDE", i + 1, b_gw, sc_i + 3.0)

        # ---- 家族 3：强股急跌错杀 / 连阴冰点反抽系 ----
        if bool(m_f3a[i]) and sp10 >= 35.0:
            b_p1 = try_t1_auc(i, -3.5, 0.0)
            if b_p1:
                add_trade("F3A_PANIC_3DN_OP", i + 1, b_p1, sc_i + sp10 * 0.2)
            b_p2 = try_t1_dip(i, -1.5, 1.0)
            if b_p2:
                add_trade("F3B_PANIC_3DN_DIP", i + 1, b_p2, sc_i + sp10 * 0.2)

        if bool(m_f3c[i]) and o05 <= 22.0:
            b_w1 = try_t1_auc(i, -3.0, 0.3)
            if b_w1:
                add_trade("F3C_WASH_DROP_OP", i + 1, b_w1, sc_i)
            b_w2 = try_t1_dip(i, -1.5, 1.0)
            if b_w2:
                add_trade("F3D_WASH_DROP_DIP", i + 1, b_w2, sc_i)

        if bool(m_f3e[i]):
            b_r1 = try_t1_auc(i, -3.5, 0.5)
            if b_r1:
                add_trade("F3E_EXTREME_RSI", i + 1, b_r1, round(100.0 - float(rsi6[i]) * 2.0, 2))

        # ---- 家族 4：大盘分歧/冰点日逆势抗跌真主力 Alpha 系 ----
        if bool(m_f4a[i]) and rd > 3.0 and o05 < 18.0:
            b_4a = try_t1_auc(i, -3.0, 1.0)
            if b_4a:
                add_trade("F4A_MKT_DIP_YANG", i + 1, b_4a, sc_i + float(alpha_id[i]) * 2.0)
            b_4b = try_t1_auc(i, -3.0, 0.0)
            if b_4b:
                add_trade("F4B_MKT_DIP_GRN", i + 1, b_4b, sc_i + float(alpha_id[i]) * 2.0)

        if bool(m_f4c[i]) and o05 <= 12.0:
            b_4c = try_t1_auc(i, -2.5, 1.0)
            if b_4c:
                add_trade("F4C_MKT_DIP_LOW", i + 1, b_4c, sc_i + 5.0)

        if bool(m_f4d[i]) and o05 <= 12.0:
            b_4d = try_t1_auc(i, -2.5, 0.8)
            if b_4d:
                add_trade("F4D_DIV_REBOUND", i + 1, b_4d, sc_i + 3.0)

        # ---- 家族 5：地量反包 / 缺口不补 / 20日生命线企稳 ----
        if bool(m_f5a[i]) and o05 <= 14.0 and rd >= 3.5:
            b_5a = try_t1_auc(i, -3.0, 0.5)
            if b_5a:
                add_trade("F5A_DRY_ENGULF", i + 1, b_5a, sc_i)
            b_5b = try_t1_dip(i, -1.2, 1.5)
            if b_5b:
                add_trade("F5B_DRY_ENG_DIP", i + 1, b_5b, sc_i)

        if bool(m_f5c[i]) and o05 <= 15.0:
            b_5c = try_t1_auc(i, -3.0, 0.5)
            if b_5c:
                add_trade("F5C_GAP_HOLD_OP", i + 1, b_5c, sc_i)

        if bool(m_f5d[i]) and o05 <= 14.0 and rd >= 3.5:
            b_5d = try_t1_auc(i, -2.5, 0.5)
            if b_5d:
                add_trade("F5D_MA20_KISS", i + 1, b_5d, sc_i)

        # ---- 家族 6：反人性微结构套利 ----
        if bool(m_f6a[i]) and o05 <= 15.0:
            b_6a = try_t1_dip(i, -2.5, 1.0)
            if b_6a:
                add_trade("F6A_BIGYANG_DIVE", i + 1, b_6a, sc_i)

        if bool(m_f6b[i]) and no_wall:
            b_6b = try_t1_auc(i, -4.5, -1.5)
            if b_6b:
                add_trade("F6B_ZT_LOW_OPEN", i + 1, b_6b, sc_i)

        if bool(m_f6c[i]) and vacuum:
            b_6c = try_t1_auc(i, -3.0, 0.8)
            if b_6c:
                add_trade("F6C_COIL_BO_AUC", i + 1, b_6c, sc_i)
            b_6d = try_t1_dip(i, -1.2, 1.5)
            if b_6d:
                add_trade("F6D_COIL_BO_DIP", i + 1, b_6d, sc_i)

        # ---- 现行原版锚点对照 ----
        if bool(m_ref[i]) and no_wall:
            if (vr_i >= 1.1) and db_i and (dow_t1 != 4):
                b_r0 = try_t1_auc(i, -3.5, 1.0)
                if b_r0:
                    add_trade("R0_M01_REF_AUC", i + 1, b_r0, sc_i)
            if sh_i:
                b_r1 = try_t1_dip(i, -1.2, 1.5)
                if b_r1:
                    add_trade("R1_M01_REF_DIP", i + 1, b_r1, sc_i)

    return records, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.6 六大正交家族分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    # 全 6 年无截断拉取上证 & 中证1000 日线，构建精确每日涨跌幅、开盘涨跌幅与2日累跌
    sh_df, _, _ = fetch_full_6y_kline("sh000001", days=DAYS, qfq=False)
    sh_info_map = {}
    sh_bull = {}
    if sh_df is not None and not sh_df.empty:
        ds = sh_df["date"].astype(str).tolist()
        os_ = sh_df["open"].astype(float).tolist()
        cs = sh_df["close"].astype(float).tolist()
        for k in range(len(ds)):
            sh_bull[ds[k]] = True if k < 19 else (cs[k] >= sum(cs[k - 19:k + 1]) / 20.0)
            r1 = ((cs[k] - cs[k - 1]) / cs[k - 1] * 100.0) if (k >= 1 and cs[k - 1] > 0) else 0.0
            op1 = ((os_[k] - cs[k - 1]) / cs[k - 1] * 100.0) if (k >= 1 and cs[k - 1] > 0) else 0.0
            r2 = ((cs[k] - cs[k - 2]) / cs[k - 2] * 100.0) if (k >= 2 and cs[k - 2] > 0) else 0.0
            sh_info_map[ds[k]] = (r1, op1, r2)

    z1k_df, _, _ = fetch_full_6y_kline("sh000852", days=DAYS, qfq=False)
    z1k_ret_map = {}
    z1k_bull = {}
    z1k_map = {}
    if z1k_df is not None and not z1k_df.empty:
        zd = z1k_df["date"].astype(str).tolist()
        zc = z1k_df["close"].astype(float).tolist()
        for k in range(len(zd)):
            z1k_map[zd[k]] = zc[k]
            z1k_bull[zd[k]] = True if k < 19 else (zc[k] >= sum(zc[k - 19:k + 1]) / 20.0)
            z1k_ret_map[zd[k]] = ((zc[k] - zc[k - 1]) / zc[k - 1] * 100.0) if (k >= 1 and zc[k - 1] > 0) else 0.0
    peer_name = "中证1000"
    if not z1k_map:
        peer_name, z1k_map = v98.get_peer_benchmark(50.0, days=DAYS)

    all_syms = v98.gen_mainboard_symbols()
    my_raw_syms = [s for idx, s in enumerate(all_syms) if idx % shard_total == shard_idx] if shard_total > 1 else all_syms

    batches = [my_raw_syms[i:i + 100] for i in range(0, len(my_raw_syms), 100)]
    valid_meta = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            for sym, q in (res or {}).items():
                nm = str(q.get("name", "")).upper()
                if "ST" in nm or nm.startswith("S") or "退" in nm or q.get("is_loss"):
                    continue
                if float(q.get("close") or 0) >= 2.5:
                    valid_meta[sym] = (float(q.get("capital") or 1e7), float(q.get("float_mv") or 60.0))
    valid_syms = sorted(valid_meta.keys())
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:max(1, MAX_STOCKS // max(shard_total, 1))]

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，并发盲测 6 大家族 × 5 套卖法...", flush=True)

    def _one(sym):
        df, _, has_real_amt = fetch_full_6y_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], 0, {}
        cap, mv = valid_meta[sym]
        recs, yr_cov = eval_stock_6families_df(
            df, sym[2:], cap, mv, idx_map, sh_bull, z1k_bull,
            sh_info_map, z1k_ret_map, peer_name, z1k_map, has_real_amt
        )
        return recs, len(df), yr_cov

    all_recs = []
    bars_cnt = 0
    yr_stock_cnt = {}
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(_one, sym): sym for sym in valid_syms}
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                recs, bc, yc = fut.result()
                bars_cnt += bc
                for yk in yc.keys():
                    yr_stock_cnt[yk] = yr_stock_cnt.get(yk, 0) + 1
                if recs:
                    all_recs.extend(recs)
            except Exception:
                pass
            if done_cnt % 40 == 0 or done_cnt == len(valid_syms):
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 信号 {len(all_recs)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.6_SIX_FAMILIES",
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "stocks_cnt": len(valid_syms),
        "bars_cnt": bars_cnt,
        "yr_stock_cnt": yr_stock_cnt,
        "elapsed_sec": round(time.time() - t0, 1),
        "records": all_recs,
    }
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False)
    print(f"🎯 分片[{shard_idx}/{shard_total}] 完成 -> {out_path} ({len(all_recs)}信号, 耗时 {time.time()-t0:.1f}s)", flush=True)
    return payload


def summarize_real_slots(items, exit_idx: int, max_slots: int = 3):
    """
    纯 Python 标准库 · 严格无杠杆真实锁槽账户仿真（0 第三方依赖，确保 --merge 永不缺包）
    items 元素格式: (d_buy, yr, code, score, ret_pct, d_sell)
    """
    if not items:
        return None
    n = len(items)
    rets = [x[4] for x in items]
    wins = sum(1 for v in rets if v > 0.0)
    win_r = wins / n * 100.0
    w_lo = wilson_lower(wins, n)
    avg_r = sum(rets) / n
    g_sum = sum(v for v in rets if v > 0.0)
    l_sum = abs(sum(v for v in rets if v <= 0.0))
    pf = g_sum / max(l_sum, 1e-6)

    tr_r = [x[4] for x in items if x[1] <= "2023"]
    bl_r = [x[4] for x in items if x[1] >= "2024"]
    br_r = [x[4] for x in items if x[1] in ("2022", "2023")]
    tr_n, bl_n = len(tr_r), len(bl_r)
    tr_avg = (sum(tr_r) / tr_n) if tr_n else 0.0
    bl_avg = (sum(bl_r) / bl_n) if bl_n else 0.0
    br_avg = (sum(br_r) / len(br_r)) if br_r else 0.0

    by_buy_day = {}
    all_dates = set()
    for x in items:
        by_buy_day.setdefault(x[0], []).append(x)
        all_dates.add(x[0])
        all_dates.add(x[5])

    cash = 1.0
    active_pos = []  # (d_sell, code, alloc, ret_pct)
    peak = 1.0
    max_dd = 0.0
    exec_cnt = 0
    yr_end_eq = {}

    for d in sorted(all_dates):
        yr = d[:4]
        held_codes = {p[1] for p in active_pos}
        free_slots = max_slots - len(active_pos)
        if free_slots > 0 and d in by_buy_day:
            cands = sorted(by_buy_day[d], key=lambda t: t[3], reverse=True)
            picked = []
            for x in cands:
                if x[2] in held_codes:
                    continue
                held_codes.add(x[2])
                picked.append(x)
                if len(picked) >= free_slots:
                    break
            if picked and cash > 0:
                per_slot = cash / free_slots
                for x in picked:
                    alloc = min(cash, per_slot)
                    cash -= alloc
                    active_pos.append((x[5], x[2], alloc, x[4]))
                    exec_cnt += 1

        still = []
        for ds, c_code, alloc, rp in active_pos:
            if ds <= d:
                cash += alloc * (1.0 + rp / 100.0)
            else:
                still.append((ds, c_code, alloc, rp))
        active_pos = still

        nav = cash + sum(p[2] for p in active_pos)
        if nav > peak:
            peak = nav
        dd = (nav - peak) / peak * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_end_eq[yr] = nav

    for _, _, alloc, rp in active_pos:
        cash += alloc * (1.0 + rp / 100.0)
    final_nav = cash
    if yr_end_eq:
        yr_end_eq[sorted(yr_end_eq.keys())[-1]] = final_nav

    yr_ret = {}
    pos_yrs = 0
    prev_nav = 1.0
    for yr in sorted(yr_end_eq.keys()):
        end_v = yr_end_eq[yr]
        r_y = ((end_v / prev_nav) - 1.0) * 100.0 if prev_nav > 0 else 0.0
        yr_ret[yr] = round(r_y, 1)
        if yr_ret[yr] > 0:
            pos_yrs += 1
        prev_nav = end_v

    tot_ret = (final_nav - 1.0) * 100.0
    yrs_cnt = max(len(yr_ret), 1)
    cagr = ((final_nav ** (1.0 / yrs_cnt)) - 1.0) * 100.0 if final_nav > 0 else -100.0
    calmar = cagr / max(abs(max_dd), 1.0)
    return {
        "n": n, "exec_n": exec_cnt, "tr_n": tr_n, "bl_n": bl_n,
        "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
        "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        "tot_ret": tot_ret, "max_dd": max_dd, "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }


def merge_and_write_report(shards_dir: str, report_out: str, inline_payloads=None):
    loaded_by_idx = {}
    if inline_payloads:
        for p in inline_payloads:
            loaded_by_idx[int(p.get("shard_idx", 0))] = p
    else:
        cand_paths = []
        for pat in (
            os.path.join(shards_dir, "shard_*.json"),
            os.path.join(shards_dir, "**", "shard_*.json"),
            "shard_*.json",
            os.path.join("**", "shard_*.json"),
        ):
            for fp in glob.glob(pat, recursive=True):
                if fp not in cand_paths:
                    cand_paths.append(fp)
        for fp in sorted(cand_paths):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                if isinstance(obj, dict) and "records" in obj:
                    idx = int(obj.get("shard_idx", len(loaded_by_idx)))
                    loaded_by_idx[idx] = obj
            except Exception as e:
                print(f"⚠️ 跳过异常分片 {fp}: {e}", flush=True)

    total_stocks = sum(int(p.get("stocks_cnt", 0)) for p in loaded_by_idx.values())
    total_bars = sum(int(p.get("bars_cnt", 0)) for p in loaded_by_idx.values())
    max_sec = max((float(p.get("elapsed_sec", 0.0)) for p in loaded_by_idx.values()), default=0.0)
    yr_cov_tot = {}
    by_model = {mc: [] for mc in MODEL_CODES}

    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        for r in (p.get("records") or []):
            mc = MODEL_CODES[int(r[0])]
            by_model[mc].append(r)

    # 预计算全部 28 × 5 = 140 组实盘锁槽统计
    stats_grid = {}
    items_grid = {}
    for mc in MODEL_CODES:
        raw_list = by_model[mc]
        for ex_i, xm in enumerate(EXITS_ORDER):
            if not raw_list:
                stats_grid[(mc, xm)] = None
                items_grid[(mc, xm)] = []
                continue
            arr = [(str(r[1]), str(r[2]), str(r[3]), float(r[4]), float(r[5][ex_i * 2]), str(r[5][ex_i * 2 + 1])) for r in raw_list]
            items_grid[(mc, xm)] = arr
            stats_grid[(mc, xm)] = summarize_real_slots(arr, ex_i, max_slots=3)

    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 154)
    lines.append("V32.6 全市场 6 大正交 Alpha 家族 × 5 套超短卖法（140组）大样本全景炼金战报")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 最慢分片：{max_sec:.1f}s")
    lines.append(f"逐年覆盖：{cov_str} | 真实摩擦(0.26%/止损0.33%/低吸穿价0.10%) | 严格无杠杆锁槽3仓/2仓仿真")
    lines.append("=" * 154)
    lines.append("卖法字典：" + " | ".join(f"{k}={v}" for k, v in EXITS_META))

    # 表一：28 套模型各自最强卖法全景总表（一眼看完 6 大家族真实成色！）
    lines.append("\n📊 【表一 · 6 大正交 Alpha 家族 28 套模型全景 PK（每行自动展示该模型在 5 套卖法中的最优卖法）】")
    lines.append(f"{'模型代码':<17} | {'最优卖法':<15} | {'6年笔':>5} | {'训/盲笔':>9} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'实盘3仓':>8} | {'回撤':>7} | {'正年':>4} | 说明")
    lines.append("-" * 154)
    prev_fam = ""
    for mc in MODEL_CODES:
        fam = MODEL_FAM[mc]
        if prev_fam and fam != prev_fam:
            lines.append("-" * 154)
        prev_fam = fam
        best_xm, best_st = None, None
        for xm in EXITS_ORDER:
            st = stats_grid.get((mc, xm))
            if not st:
                continue
            score_sel = (1 if (st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0) else 0, 1 if (st["tr"] > 0 and st["bl"] > 0) else 0, st["pf"], st["calmar"])
            if best_st is None or score_sel > best_st[0]:
                best_xm, best_st = xm, (score_sel, st)
        if not best_st:
            lines.append(f"{mc:<17} | {'--':<15} |     0 |       0/0 |   0.0% |   0.0% |  +0.00% |  0.00 |  +0.00% |  +0.00% |  +0.00% |    +0.0% |   +0.0% |  0/0 | {MODEL_DESC[mc]}")
            continue
        st = best_st[1]
        tb_s = f"{st['tr_n']}/{st['bl_n']}"
        lines.append(
            f"{mc:<17} | {best_xm:<15} | {st['n']:>5} | {tb_s:>9} | {st['win']:>5.1f}% | {st['w_lo']:>5.1f}% | "
            f"{st['avg']:>+6.2f}% | {st['pf']:>5.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}% | "
            f"{st['tot_ret']:>+7.1f}% | {st['max_dd']:>6.1f}% | {st['pos_yrs']:>4} | {MODEL_DESC[mc]}"
        )

    # 表二：5 套超短卖法横向胜出率对比（看哪种止损/持仓天数最适合 A 股超短）
    lines.append("\n⚔️ 【表二 · 5 套超短卖法在全部 28 套模型上的横向均值 PK（破除 -2.8% 单一止损迷信）】")
    lines.append(f"{'卖法代码':<17} | {'正PF模型数':>9} | {'均胜率':>7} | {'中位均盈':>8} | {'平均PF':>6} | {'最优模型与PF':<38} | 卖法规则")
    lines.append("-" * 154)
    for xm in EXITS_ORDER:
        sts = [(mc, stats_grid[(mc, xm)]) for mc in MODEL_CODES if stats_grid[(mc, xm)] and stats_grid[(mc, xm)]["n"] >= 200]
        if not sts:
            continue
        pos_cnt = sum(1 for _, s in sts if s["pf"] > 1.0)
        avg_w = sum(s["win"] for _, s in sts) / len(sts)
        avgs = sorted(s["avg"] for _, s in sts)
        med_avg = avgs[len(avgs) // 2]
        avg_pf = sum(s["pf"] for _, s in sts) / len(sts)
        top_mc, top_s = max(sts, key=lambda t: t[1]["pf"])
        lines.append(
            f"{xm:<17} | {pos_cnt:>4}/{len(sts):<4} | {avg_w:>6.1f}% | {med_avg:>+7.2f}% | {avg_pf:>6.2f} | "
            f"{top_mc}({top_s['n']}笔/PF={top_s['pf']:.2f}/3仓{top_s['tot_ret']:+.0f}%)".ljust(38) + f" | {EXITS_DESC[xm]}"
        )

    # 表三：铁血三重门禁圣杯榜（6年>=300笔 + 训/盲/熊全正！）
    triple_pos = []
    big_all = []
    for (mc, xm), st in stats_grid.items():
        if (not st) or mc.startswith("R"):
            continue
        if st["n"] >= 300:
            big_all.append(((mc, xm), st))
            if st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0 and st["tr_n"] >= 80 and st["bl_n"] >= 80:
                triple_pos.append(((mc, xm), st))

    def _rk(item):
        st = item[1]
        return (1 if (st["tr"] > 0 and st["bl"] > 0 and st["br"] > 0) else 0, 1 if (st["tr"] > 0 and st["bl"] > 0) else 0, st["pf"], st["calmar"])

    triple_pos.sort(key=lambda x: (x[1]["pf"], x[1]["calmar"]), reverse=True)
    big_all.sort(key=_rk, reverse=True)

    lines.append("\n" + "=" * 154)
    lines.append("👑 【铁血三重门禁圣杯榜（强制 6年>=300笔 + 训均>0 + 盲均>0 + 熊均>0，绝无小样本与牛市幻觉）】Top 10：")
    for idx, ((mc, xm), st) in enumerate(triple_pos[:10], 1):
        st2 = summarize_real_slots(items_grid[(mc, xm)], EXITS_ORDER.index(xm), max_slots=2)
        lines.append(
            f"  #{idx:>2} [{MODEL_FAM[mc]}] {mc} × {xm} | {st['n']}笔(训{st['tr_n']}/盲{st['bl_n']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}%"
        )
        lines.append(
            f"       └─ 3仓实盘(成交{st['exec_n']}笔): {st['tot_ret']:+.1f}% / 回撤{st['max_dd']:.1f}% / 卡玛{st['calmar']:.2f} / 正年{st['pos_yrs']} | 逐年={st['yr_ret']}"
        )
        if st2:
            lines.append(
                f"       └─ 2仓实盘(成交{st2['exec_n']}笔): {st2['tot_ret']:+.1f}% / 回撤{st2['max_dd']:.1f}% / 卡玛{st2['calmar']:.2f} / 正年{st2['pos_yrs']}"
            )
    if not triple_pos:
        lines.append("  （本轮 140 组中暂无同时满足 300+笔 且 训/盲/熊全正的组合，请看下方大样本综合前 10 榜）")

    lines.append("\n🏆 【全大样本综合 Top 8（>=300笔 · 按三重正→双正→PF排序）】")
    for idx, ((mc, xm), st) in enumerate(big_all[:8], 1):
        lines.append(
            f"  #{idx} [{MODEL_FAM[mc]}] {mc} × {xm} | {st['n']}笔(训{st['tr_n']}/盲{st['bl_n']}) | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 训{st['tr']:+.2f}% / 盲{st['bl']:+.2f}% / 熊{st['br']:+.2f}% | "
            f"3仓{st['tot_ret']:+.1f}% / 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )

    # 表四：跨家族正交联军 6 年实盘账户仿真（每家族最多取 1 个最强正期望大样本代表，最多拼 3 个独立家族）
    lines.append("\n💰 【表四 · 跨家族正交联军实盘账户 6 年复利仿真（不同机制互补，平滑熊牛回撤）】")
    fam_best = {}
    pool_src = triple_pos if len(triple_pos) >= 2 else [x for x in big_all if x[1]["pf"] >= 1.05]
    for (mc, xm), st in pool_src:
        fam = MODEL_FAM[mc]
        if fam not in fam_best:
            fam_best[fam] = ((mc, xm), st)
    alliance_picks = list(fam_best.values())[:3]
    alliance_md = []
    if len(alliance_picks) >= 1:
        union_items = []
        lbl_parts = []
        for (mc, xm), _ in alliance_picks:
            union_items.extend(items_grid[(mc, xm)])
            lbl_parts.append(f"{mc}×{xm}")
        lbl = " + ".join(lbl_parts)
        for slots in (3, 2):
            ust = summarize_real_slots(union_items, 0, max_slots=slots)
            if ust:
                ln = (
                    f"  🚀 {slots}仓跨家族联军 [{lbl}] | 成交{ust['exec_n']}笔(年均{round(ust['exec_n']/6.0)}) | "
                    f"胜率{ust['win']:.1f}%(W下{ust['w_lo']:.1f}%) | 均盈{ust['avg']:+.2f}% | PF={ust['pf']:.2f} | "
                    f"6年实盘{ust['tot_ret']:+.1f}% | 回撤{ust['max_dd']:.1f}% | 卡玛{ust['calmar']:.2f} | 正年{ust['pos_yrs']} | 逐年={ust['yr_ret']}"
                )
                lines.append(ln)
                alliance_md.append(ln.strip())
    else:
        lines.append("  （本轮暂无 >=300 笔且 PF>=1.05 的大样本候选）")
    lines.append("=" * 154)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.6 全市场 6 大正交 Alpha 家族 × 5 套卖法（140组）大样本炼金摘要 ({get_bj_now_str()})",
        f"- 合并分片：{len(loaded_by_idx)} 片 ｜ 有效非亏损主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 最慢分片：{max_sec:.1f}s",
        f"- 逐年覆盖：{cov_str}",
        "",
        "### 👑 铁血三重门禁圣杯榜（>=300笔 + 训/盲/熊全正）Top 6",
    ]
    show_list = triple_pos[:6] if triple_pos else big_all[:6]
    for idx, ((mc, xm), st) in enumerate(show_list, 1):
        summary_lines.append(
            f"{idx}. **[{MODEL_FAM[mc]}] {mc} × {xm}**｜{st['n']}笔(训{st['tr_n']}/盲{st['bl_n']})｜胜率 {st['win']:.1f}% (W下 {st['w_lo']:.1f}%)｜"
            f"均盈 {st['avg']:+.2f}%｜PF {st['pf']:.2f}｜训 {st['tr']:+.2f}% / 盲 {st['bl']:+.2f}% / 熊 {st['br']:+.2f}%｜3仓 {st['tot_ret']:+.1f}%｜回撤 {st['max_dd']:.1f}%"
        )
    if alliance_md:
        summary_lines.append("")
        summary_lines.append("### 💰 跨家族正交联军 6 年实盘仿真")
        for cl in alliance_md:
            summary_lines.append(f"- {cl}")
    summary_txt = "\n".join(summary_lines) + "\n"

    for tp in list(dict.fromkeys([report_out, os.path.join("docs", "backtest_t1_6y_report.txt")])):
        d_dir = os.path.dirname(tp)
        if d_dir:
            os.makedirs(d_dir, exist_ok=True)
        with open(tp, "w", encoding="utf-8") as fp:
            fp.write(report)
    for stp in [os.path.join("docs", "backtest_t1_6y_summary.txt"), "backtest_t1_6y_summary.txt"]:
        d_dir = os.path.dirname(stp)
        if d_dir:
            os.makedirs(d_dir, exist_ok=True)
        with open(stp, "w", encoding="utf-8") as fp:
            fp.write(summary_txt)

    print(report, flush=True)
    print("\n✅ V32.6 六大家族×五套卖法炼金战报与摘要已全部落盘！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.6 全市场 6 大正交 Alpha 家族 × 5 套卖法 20 路并发炼金引擎")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--shard-idx", "--shard-id", "--shard", dest="shard_idx", type=int, default=None)
    ap.add_argument("--shard-total", "--shards", "--total", dest="shard_total", type=int, default=None)
    ap.add_argument("--shards-dir", dest="shards_dir", type=str, default=SHARDS_DIR_DEFAULT)
    ap.add_argument("--out", dest="report_out", type=str, default=REPORT_OUT_DEFAULT)
    args, _ = ap.parse_known_args()

    if args.merge:
        merge_and_write_report(args.shards_dir, args.report_out)
        return

    s_idx = args.shard_idx if args.shard_idx is not None else int(os.environ.get("SHARD_IDX", os.environ.get("SHARD_ID", "0")))
    s_tot = args.shard_total if args.shard_total is not None else int(os.environ.get("SHARD_TOTAL", "1"))
    if s_tot > 1:
        run_shard(s_idx, s_tot, args.shards_dir)
    else:
        payload = run_shard(0, 1, args.shards_dir)
        merge_and_write_report(args.shards_dir, args.report_out, inline_payloads=[payload])


if __name__ == "__main__":
    main()
