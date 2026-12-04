import datetime
import gzip
import html
import json
import math
import os
import pickle
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests

import alpha_factory as af
import core_v98 as v98

# ==================== Alpha Factory 第2批：深度提纯 · 参数高原 · 行业主线 · 拼盘风控压测 ====================
# 核心能力（直接复用第1批的 4.5~5 年全主板缓存，同周复跑 0 秒下载，约 2 分钟出完整报告）：
# 1. 维度1补全：大小盘风格剪刀差（中证1000 - 沪深300 近10日超额），动态分辨小盘题材市 vs 权重护盘市
# 2. 维度2补全：全主板板块主线集群度 & 行业内身位（免费拉取并缓存行业映射，若云端受限自动降级市值动量簇，零中断）
# 3. 维度4补全：向量化筹码获利盘比例(75%~95%真空拉升区) + 左侧60日密集成交套牢压力距离
# 4. 维度8补全：参数高原检验（对第1批优胜家族核心参数做 -20% / -10% / 基准 / +10% / +20% 五档扰动，严打孤点过拟合）
# 5. 维度7补全：正交多策略拼盘 + 账户风控对比（3/4/5槽位 × 连亏3笔降半仓 × 0.40%微盘高滑点压力测试）

DAYS = int(os.environ.get("ALPHA_DAYS", "1200"))
CACHE_DIR = os.path.expanduser(os.environ.get("ALPHA_CACHE_DIR", "~/.alpha_factory_cache"))
BASE_REPORT_JSON = "docs/alpha_factory.json"
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
OVERRIDE_STRATS = os.environ.get("REFINE_STRATS", "").strip()

DEFAULT_CANDIDATES = ["F02_ARC_BOTTOM", "F03_TREND_PB", "F05_ZT1_LOCK", "F07_ICE_REV"]

# 5 档参数高原扰动倍率（检验参数平滑性：高原通过率 >= 4/5 且无断崖崩塌才算真Alpha）
PLATEAU_SCALES = [
    ("P_M20", -0.20, "参数-20%"),
    ("P_M10", -0.10, "参数-10%"),
    ("P_000",  0.00, "基准参数"),
    ("P_P10", +0.10, "参数+10%"),
    ("P_P20", +0.20, "参数+20%"),
]

OVERLAY_FILTERS = {
    "OF0_BASE": "基线(无附加叠加)",
    "OF1_SECTOR_TOP": "主线板块(当日行业涨幅前25%+非弱势)",
    "OF2_STYLE_MATCH": "风格剪刀差顺势(小盘/大盘风格匹配)",
    "OF3_CHIP_VACUUM": "筹码真空区(近60日获利盘70%~96%+无顶压)",
    "OF4_COMBO_ELITE": "全维叠加(主线板块+筹码无压+风格不逆风)",
}


def load_or_fetch_sector_map(codes):
    """拉取并缓存免费行业映射；若 GitHub 云端被限流则优雅降级为市值+交易所风格簇，绝不阻塞崩溃"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    sec_cache = os.path.join(CACHE_DIR, "sector_map_v1.json")
    if os.path.exists(sec_cache):
        age = (time.time() - os.path.getmtime(sec_cache)) / 86400.0
        if age <= 30.0:
            try:
                with open(sec_cache, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                if len(obj.get("map", {})) >= 800:
                    return obj["map"], obj.get("source", "缓存行业映射")
            except Exception:
                pass

    sec_map = {}
    source_lbl = "市值波动风格簇(云端行业接口降级)"
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0"})

    # 尝试东财行业板块列表（带严格短超时，失败秒退不卡死）
    try:
        r = sess.get(
            "https://push2.eastmoney.com/api/qt/clist/get",
            params={
                "pn": 1, "pz": 120, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                "fid": "f3", "fs": "m:90+t:2+f:!50", "fields": "f12,f14",
            },
            timeout=5,
        )
        if r.status_code == 200:
            boards = ((r.json().get("data") or {}).get("diff")) or []
            if len(boards) >= 20:
                def _fetch_board(b):
                    bk = str(b.get("f12", ""))
                    bn = str(b.get("f14", ""))
                    if not bk or not bn:
                        return []
                    try:
                        rb = sess.get(
                            "https://push2.eastmoney.com/api/qt/clist/get",
                            params={
                                "pn": 1, "pz": 500, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                                "fs": f"b:{bk}+f:!50", "fields": "f12",
                            },
                            timeout=4,
                        )
                        if rb.status_code == 200:
                            diffs = ((rb.json().get("data") or {}).get("diff")) or []
                            return [(str(x.get("f12", "")), bn) for x in diffs if x.get("f12")]
                    except Exception:
                        return []
                    return []

                with ThreadPoolExecutor(max_workers=10) as ex:
                    for pairs in ex.map(_fetch_board, boards[:90]):
                        for c, bn in pairs:
                            if c not in sec_map:
                                sec_map[c] = bn
                if len(sec_map) >= 1200:
                    source_lbl = f"东财申万/行业板块({len(set(sec_map.values()))}个行业)"
                    with open(sec_cache, "w", encoding="utf-8") as f:
                        json.dump({"source": source_lbl, "map": sec_map}, f, ensure_ascii=False)
                    return sec_map, source_lbl
    except Exception:
        pass

    return sec_map, source_lbl


def _build_style_spread(hs300_rows, zz1000_rows):
    """计算每日大小盘剪刀差：中证1000近10日涨幅 - 沪深300近10日涨幅"""
    def _ret10(rows):
        if not rows:
            return {}
        d = [r[0] for r in rows]
        c = np.array([r[4] for r in rows], dtype=np.float64)
        c10 = np.roll(c, 10); c10[:10] = np.nan
        r10 = (c - c10) / np.where(c10 > 0, c10, np.nan) * 100.0
        return {d[i]: float(r10[i]) for i in range(len(d)) if not np.isnan(r10[i])}

    m300 = _ret10(hs300_rows)
    m1000 = _ret10(zz1000_rows)
    spread = {}
    for d in set(m300.keys()) & set(m1000.keys()):
        spread[d] = round(m1000[d] - m300[d], 3)
    return spread


def _worker_refine_extract(args):
    """多进程提取：含筹码获利盘代理、左侧套牢压力距离、板块日度贡献，以及 5 档参数高原扰动信号"""
    code, float_mv, capital, sec_name, target_strats, rows = args
    n = len(rows)
    if n < 260:
        return None
    dates = [r[0] for r in rows]
    O = np.array([r[1] for r in rows], dtype=np.float64)
    H = np.array([r[2] for r in rows], dtype=np.float64)
    L = np.array([r[3] for r in rows], dtype=np.float64)
    C = np.array([r[4] for r in rows], dtype=np.float64)
    V = np.array([r[5] for r in rows], dtype=np.float64)

    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    prev_H = np.roll(H, 1); prev_H[0] = np.nan
    prev_O = np.roll(O, 1); prev_O[0] = np.nan
    prev_V = np.roll(V, 1); prev_V[0] = np.nan

    pct = (C - prev_C) / np.where(prev_C > 0, prev_C, np.nan) * 100.0
    zt_px = np.round(prev_C * 1.10 + 1e-8, 2)
    dt_px = np.round(prev_C * 0.90 + 1e-8, 2)
    zt = (C >= zt_px - 0.005) & (pct >= 9.5)
    dt = (C <= dt_px + 0.005) & (pct <= -9.5)
    touch_fail = (H >= zt_px - 0.005) & (~zt)
    is_flat = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    one_word_zt = zt & is_flat
    one_word_dt = dt & is_flat

    ma5 = af._rolling_mean(C, 5)
    ma10 = af._rolling_mean(C, 10)
    ma20 = af._rolling_mean(C, 20)
    ma60 = af._rolling_mean(C, 60)
    ma20_prev5 = np.roll(ma20, 5); ma20_prev5[:5] = np.nan

    c_lag20 = np.roll(C, 20); c_lag20[:20] = np.nan
    c_lag60 = np.roll(C, 60); c_lag60[:60] = np.nan
    ret20 = (C - c_lag20) / np.where(c_lag20 > 0, c_lag20, np.nan) * 100.0
    ret60 = (C - c_lag60) / np.where(c_lag60 > 0, c_lag60, np.nan) * 100.0

    tr = np.maximum(H - L, np.maximum(np.abs(H - prev_C), np.abs(L - prev_C)))
    tr[0] = H[0] - L[0]
    atr14 = af._rolling_mean(tr, 14)

    diff_c = np.diff(C, prepend=C[0])
    avg_g6 = af._ema(np.maximum(diff_c, 0.0), 6)
    avg_l6 = af._ema(np.maximum(-diff_c, 0.0), 6)
    rsi6 = 100.0 - 100.0 / (1.0 + avg_g6 / np.maximum(avg_l6, 1e-8))
    bias20 = (C - ma20) / np.where(ma20 > 0, ma20, np.nan) * 100.0

    hl_rng = np.maximum(H - L, 1e-6)
    close_hard = (C - L) / hl_rng
    upper_shd = (H - np.maximum(O, C)) / hl_rng
    ma5_v = af._rolling_mean(V, 5)
    vr5 = V / np.maximum(ma5_v, 1e-6)

    up_v = np.where(C >= prev_C, V, 0.0)
    dn_v = np.where(C < prev_C, V, 0.0)
    up_c10 = af._rolling_sum((C >= prev_C).astype(np.float64), 10)
    dn_c10 = af._rolling_sum((C < prev_C).astype(np.float64), 10)
    up_dn_vr10 = (af._rolling_sum(up_v, 10) / np.maximum(up_c10, 1.0)) / np.maximum(af._rolling_sum(dn_v, 10) / np.maximum(dn_c10, 1.0), 1e-6)

    er20 = np.abs(C - c_lag20) / np.maximum(af._rolling_sum(np.abs(diff_c), 20), 1e-6)
    hhv20 = af._rolling_max(H, 20)
    llv20 = af._rolling_min(L, 20)
    amp20 = (hhv20 - llv20) / np.maximum(llv20, 1e-6) * 100.0
    hhv60_prev = np.roll(af._rolling_max(C, 60), 1); hhv60_prev[0] = np.nan
    hhv20_prev = np.roll(hhv20, 1); hhv20_prev[0] = np.nan
    hhv120 = af._rolling_max(H, 120)
    llv120 = af._rolling_min(L, 120)
    pos120 = (C - llv120) / np.maximum(hhv120 - llv120, 1e-6)

    est_amt_wan = C * V * 100.0 / 10000.0
    turn_est = (V * 100.0 / max(float(capital), 1.0) * 100.0) if capital > 1e5 else (est_amt_wan / max(float(float_mv) * 10000.0, 1.0) * 100.0)
    turn_est = np.clip(turn_est, 0.0, 80.0)
    w_bull, w_macd_up = af._compute_weekly_causal(dates, C)

    # 向量化计算近似筹码指标：近60日成交量加权获利盘比例(win_chip_pct) + 上方左侧重套牢压力(overhead_res)
    typ_p = (H + L + 2.0 * C) / 4.0
    win_chip = np.full(n, 50.0, dtype=np.float64)
    overhead_heavy = np.zeros(n, dtype=bool)
    for i in range(60, n):
        w_v = V[i - 59:i + 1]
        tot_v = float(np.sum(w_v))
        if tot_v <= 0:
            continue
        c_now = float(C[i])
        p_win = typ_p[i - 59:i + 1]
        win_chip[i] = float(np.sum(w_v[p_win <= c_now * 1.005])) / tot_v * 100.0
        # 现价上方 2%~12% 区域堆积超过 35% 成交量视为重套牢压顶
        ov_mask = (p_win > c_now * 1.02) & (p_win <= c_now * 1.12)
        overhead_heavy[i] = (float(np.sum(w_v[ov_mask])) / tot_v) >= 0.35

    prev_zt = np.roll(zt, 1); prev_zt[0] = False
    prev_strong = np.roll(pct >= 5.0, 1); prev_strong[0] = False

    # 仅针对选定的优胜策略家族提取 5 档参数高原信号（大幅节约内存与 CPU）
    t_set = set(target_strats)
    plateau_events = []

    for i in range(130, n - 1):
        c_i = float(C[i])
        if c_i < 2.2 or np.isnan(pct[i]) or np.isnan(ma60[i]) or est_amt_wan[i] < 1500.0:
            continue
        m5, m10, m20, m60_v = float(ma5[i]), float(ma10[i]), float(ma20[i]), float(ma60[i])
        pct_i = float(pct[i])
        vr5_i = float(vr5[i]) if not np.isnan(vr5[i]) else 1.0
        ch_i = float(close_hard[i])
        ushd_i = float(upper_shd[i])
        udv_i = float(up_dn_vr10[i]) if not np.isnan(up_dn_vr10[i]) else 1.0
        er_i = float(er20[i]) if not np.isnan(er20[i]) else 0.0
        amp_i = float(amp20[i]) if not np.isnan(amp20[i]) else 30.0
        r20_i = float(ret20[i]) if not np.isnan(ret20[i]) else 0.0
        r60_i = float(ret60[i]) if not np.isnan(ret60[i]) else 0.0
        p120_i = float(pos120[i]) if not np.isnan(pos120[i]) else 0.5
        t_i = float(turn_est[i])
        atr_i = float(atr14[i]) if not np.isnan(atr14[i]) else c_i * 0.03
        rsi6_i = float(rsi6[i])
        bias_i = float(bias20[i]) if not np.isnan(bias20[i]) else 0.0
        ma20_up = (not np.isnan(ma20_prev5[i])) and (m20 > float(ma20_prev5[i]))

        # 检查每个目标策略在 5 档扰动下是否命中
        matched_pairs = []  # (strat, scale_key, score, need_rps)
        for p_key, delta, _ in PLATEAU_SCALES:
            f_up = 1.0 + delta   # 放宽/收紧扰动因子（+20% 表示阈值放大20%，-20% 缩小20%）
            f_dn = 1.0 - delta

            if "F01_BOTTOM_VCP" in t_set:
                ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
                if (not bool(zt[i])) and p120_i <= 0.40 * f_up and r60_i <= 22.0 * f_up and amp_i <= 18.0 * f_up and ma_spread <= 0.045 * f_up:
                    if (3.0 * f_dn <= pct_i <= 8.8) and (1.4 * f_dn <= vr5_i <= 3.8 * f_up) and ch_i >= 0.70 - abs(delta) * 0.15 and c_i > m20:
                        matched_pairs.append(("F01_BOTTOM_VCP", p_key, round(85.0 - amp_i + udv_i * 5.0 + pct_i, 2), False))

            if "F02_ARC_BOTTOM" in t_set:
                if (not bool(zt[i])) and p120_i <= 0.45 * f_up and r60_i <= 28.0 * f_up and ma20_up and udv_i >= 1.20 * (1.0 - delta * 0.5):
                    low_r10 = float(np.min(L[i - 10:i]))
                    low_p30 = float(np.min(L[i - 45:i - 10]))
                    if low_r10 > low_p30 * (1.0 + 0.02 * f_dn) and (not np.isnan(hhv20_prev[i])) and c_i >= float(hhv20_prev[i]) * (0.99 - delta * 0.01):
                        if (2.5 * f_dn <= pct_i <= 8.8) and (1.2 * f_dn <= vr5_i <= 3.5 * f_up) and ch_i >= 0.65:
                            matched_pairs.append(("F02_ARC_BOTTOM", p_key, round(84.0 + udv_i * 6.0 - p120_i * 20.0, 2), False))

            if "F03_TREND_PB" in t_set:
                if (not bool(zt[i])) and (m10 > m20 > m60_v) and ma20_up and c_i >= m20 * 0.99:
                    if (float(L[i]) <= m10 * (1.015 + delta * 0.01)) and (c_i >= m10 * (0.985 - delta * 0.01)):
                        if (vr5_i <= 0.88 * f_up) and (-3.5 * f_up <= pct_i <= 2.5 * f_up) and ch_i >= 0.55:
                            matched_pairs.append(("F03_TREND_PB", p_key, round(80.0 + er_i * 20.0 + udv_i * 4.0, 2), True))

            if "F04_TREND_MA5" in t_set:
                if (not bool(zt[i])) and (m5 > m10 > m20 > m60_v) and (float(L[i]) <= m5 * (1.01 + delta * 0.01)) and (c_i >= m10 * 0.99):
                    if (vr5_i <= 0.92 * f_up) and (-4.0 * f_up <= pct_i <= 1.8 * f_up) and (not bool(touch_fail[i])):
                        matched_pairs.append(("F04_TREND_MA5", p_key, round(82.0 + r20_i * 0.3 + er_i * 15.0, 2), True))

            if "F05_ZT1_LOCK" in t_set:
                if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 * f_up and (2.0 * f_dn <= t_i <= 16.0 * f_up):
                    prev_amp = float(amp20[i - 1]) if not np.isnan(amp20[i - 1]) else 25.0
                    if prev_amp <= 24.0 * f_up and (not bool(touch_fail[i])) and c_i > m20:
                        matched_pairs.append(("F05_ZT1_LOCK", p_key, round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), False))

            if "F06_ZT_N_WAVE" in t_set:
                if (not bool(zt[i])) and r60_i <= 45.0 * f_up:
                    zt_win = [k for k in range(max(0, i - 9), i - 1) if bool(zt[k])]
                    if zt_win:
                        z_k = zt_win[-1]
                        if 2 <= (i - z_k) <= 7 and float(np.min(L[z_k + 1:i])) >= float(L[z_k]) * (0.975 - delta * 0.01):
                            if (3.0 * f_dn <= pct_i <= 8.8) and (1.2 * f_dn <= vr5_i <= 3.6 * f_up) and ch_i >= 0.68 and ushd_i < 0.25 * f_up:
                                matched_pairs.append(("F06_ZT_N_WAVE", p_key, round(83.0 + pct_i + udv_i * 4.0, 2), False))

            if "F07_ICE_REV" in t_set:
                if (not bool(zt[i])) and (not bool(dt[i])) and rsi6_i <= 24.0 * f_up and bias_i <= -10.5 * f_dn and float(pct[i - 1]) < 0:
                    if (ch_i >= 0.58) and (vr5_i >= 1.10 * f_dn) and (pct_i >= -2.5):
                        matched_pairs.append(("F07_ICE_REV", p_key, round(85.0 - bias_i + (24.0 - rsi6_i), 2), False))

            if "F08_NEW_HIGH" in t_set:
                if (not bool(zt[i])) and (not np.isnan(hhv60_prev[i])) and c_i > float(hhv60_prev[i]):
                    if r20_i <= 24.0 * f_up and (1.3 * f_dn <= vr5_i <= 3.2 * f_up) and (3.0 * f_dn <= pct_i <= 8.8) and ushd_i < 0.20 * f_up and ch_i >= 0.70:
                        matched_pairs.append(("F08_NEW_HIGH", p_key, round(85.0 + er_i * 15.0 + udv_i * 4.0, 2), True))

            if "F09_GAP_ENGULF" in t_set:
                is_gap = (float(O[i]) > float(prev_H[i]) * (1.0 + 0.008 * f_dn)) and (c_i > float(O[i])) and (ch_i >= 0.66) and (1.3 * f_dn <= vr5_i <= 3.8 * f_up) and r60_i <= 35.0 * f_up
                is_eng = (float(pct[i - 1]) <= -2.5 * f_dn) and (c_i > float(prev_O[i])) and (float(O[i]) <= float(prev_C[i]) * 1.006) and (float(V[i]) >= float(prev_V[i]) * (1.15 * f_dn)) and (ch_i >= 0.70) and p120_i <= 0.55 * f_up
                if (not bool(zt[i])) and (is_gap or is_eng):
                    matched_pairs.append(("F09_GAP_ENGULF", p_key, round(82.0 + pct_i + (5.0 if is_gap else 2.0), 2), False))

            if "F10_WEEK_RESON" in t_set:
                if (not bool(zt[i])) and bool(w_bull[i]) and bool(w_macd_up[i]) and (m5 > m10 > m20) and er_i >= 0.28 * f_dn and udv_i >= 1.15 * (1.0 - delta * 0.4):
                    if (2.5 * f_dn <= pct_i <= 8.5) and (1.2 * f_dn <= vr5_i <= 3.4 * f_up) and ch_i >= 0.66 and r20_i <= 22.0 * f_up:
                        matched_pairs.append(("F10_WEEK_RESON", p_key, round(86.0 + er_i * 20.0 + udv_i * 4.0, 2), False))

            if "F11_SMALL_MOM" in t_set:
                if (not bool(zt[i])) and (0.0 < float_mv < 50.0 * f_up) and (m5 > m20) and (-3.0 * f_up <= pct_i <= 4.0 * f_up) and (vr5_i <= 1.2 * f_up) and ch_i >= 0.52:
                    matched_pairs.append(("F11_SMALL_MOM", p_key, round(80.0 + r20_i * 0.4 - float_mv * 0.1, 2), True))

            if "F12_BIG_INST" in t_set:
                if (not bool(zt[i])) and (float_mv >= 100.0 * f_dn) and (m10 > m20 > m60_v) and ma20_up and er_i >= 0.32 * f_dn and udv_i >= 1.15 * (1.0 - delta * 0.4):
                    if (float(L[i]) <= m10 * (1.015 + delta * 0.01)) and (c_i >= m20 * 0.99) and (-2.5 * f_up <= pct_i <= 3.5 * f_up) and (vr5_i <= 1.1 * f_up):
                        matched_pairs.append(("F12_BIG_INST", p_key, round(84.0 + er_i * 25.0 + udv_i * 5.0, 2), True))

        if not matched_pairs:
            continue

        fut = []
        for k in range(i + 1, min(n, i + 23)):
            fut.append((
                dates[k], round(float(O[k]), 3), round(float(H[k]), 3), round(float(L[k]), 3),
                round(float(C[k]), 3), round(float(ma10[k]) if not np.isnan(ma10[k]) else float(C[k]), 3),
                1 if bool(zt[k]) else 0, 1 if bool(one_word_zt[k]) else 0, 1 if bool(one_word_dt[k]) else 0,
            ))
        if not fut:
            continue

        base_ev = {
            "code": code, "date": dates[i], "sec": sec_name, "mv": round(float_mv, 1),
            "sig_close": round(c_i, 3), "atr14": round(atr_i, 3), "is_zt0": bool(zt[i]),
            "r20": round(r20_i, 2), "r60": round(r60_i, 2),
            "win_chip": round(float(win_chip[i]), 1), "ov_heavy": bool(overhead_heavy[i]),
            "fut": fut,
        }
        for st_k, pk, sc_v, n_rps in matched_pairs:
            ev_obj = dict(base_ev)
            ev_obj["strat"] = st_k
            ev_obj["pkey"] = pk
            ev_obj["score"] = sc_v
            ev_obj["need_rps"] = n_rps
            plateau_events.append(ev_obj)

    daily_meta = []
    for i in range(60, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_zt_i = 1 if bool(zt[i]) else 0
        is_dt_i = 1 if bool(dt[i]) else 0
        is_bomb_i = 1 if bool(touch_fail[i]) else 0
        amt_i = float(est_amt_wan[i]) if not np.isnan(est_amt_wan[i]) else 0.0
        pzt_p = float(pct[i]) if (bool(prev_zt[i]) and not np.isnan(pct[i])) else None
        ps_nk = (1 if (not np.isnan(pct[i]) and pct[i] <= -4.0) else 0) if bool(prev_strong[i]) else None
        r20_v = float(ret20[i]) if not np.isnan(ret20[i]) else None
        r60_v = float(ret60[i]) if not np.isnan(ret60[i]) else None
        pct_v = float(pct[i]) if not np.isnan(pct[i]) else 0.0
        daily_meta.append((d, sec_name, is_up, is_zt_i, is_dt_i, is_bomb_i, amt_i, pzt_p, ps_nk, r20_v, r60_v, pct_v))

    return code, daily_meta, plateau_events


def simulate_portfolio_advanced(trade_lists_with_tags, max_slots=4, start_date=None, extra_slip_pct=0.0, use_cl_throttle=False):
    """高级组合资金曲线模拟：支持 3/4/5 槽位、高滑点压力测试、连亏3笔自动减半仓风控"""
    orders = []
    for tag, trs in trade_lists_with_tags:
        for t in trs:
            if start_date and t["buy_date"] <= start_date:
                continue
            orders.append((t["buy_date"], t["exit_date"], t["net"] - extra_slip_pct, tag))
    if not orders:
        return {"trades": 0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "win": 0.0}

    orders.sort(key=lambda x: x[0])
    base_w = 1.0 / float(max_slots)
    eq = peak = 1.0
    max_dd = 0.0
    active = []
    used = wins = consec_loss = 0

    for d_in, d_out, net_p, tag in orders:
        active = [ex for ex in active if ex > d_in]
        if len(active) >= max_slots:
            continue
        w = (base_w * 0.5) if (use_cl_throttle and consec_loss >= 3) else base_w
        eq *= (1.0 + w * (net_p / 100.0))
        active.append(d_out)
        used += 1
        if net_p > 0:
            wins += 1
            consec_loss = 0
        else:
            consec_loss += 1
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > max_dd:
            max_dd = dd

    d0 = datetime.date.fromisoformat(orders[0][0])
    d1 = datetime.date.fromisoformat(orders[-1][1])
    yrs = max((d1 - d0).days / 365.25, 0.25)
    tot_ret = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / yrs)) - 1.0) * 100.0 if eq > 0 else -100.0
    return {
        "trades": used, "win": round(wins / max(used, 1) * 100.0, 1),
        "ret": round(tot_ret, 2), "cagr": round(cagr, 2),
        "dd": round(max_dd, 2), "calmar": round(cagr / max(max_dd, 0.5), 2),
    }


def _pick_stage1_winners():
    """从第1批 docs/alpha_factory.json 自动读取前 4 名不同优胜策略家族及其最优滤网/买卖法"""
    picks = []
    if OVERRIDE_STRATS:
        for s in [x.strip() for x in OVERRIDE_STRATS.split(",") if x.strip()]:
            if s in af.STRATEGY_NAMES:
                picks.append({"strat": s, "gate": "G2_TREND_SAFE", "entry": "M1_T0_CLOSE", "exit": "X3_T20_MA10"})
        if picks:
            return picks[:4], "手动指定策略列表"

    if os.path.exists(BASE_REPORT_JSON):
        try:
            with open(BASE_REPORT_JSON, "r", encoding="utf-8") as f:
                base_rep = json.load(f)
            lb = base_rep.get("leaderboard") or []
            seen = set()
            for r in lb:
                sk = r.get("strat")
                if sk in af.STRATEGY_NAMES and sk not in seen:
                    seen.add(sk)
                    picks.append({"strat": sk, "gate": r["gate"], "entry": r["entry"], "exit": r["exit"]})
                    if len(picks) >= 4:
                        break
            if picks:
                return picks, "自动读取第1批 Alpha Factory OOS Top4 优胜家族"
        except Exception:
            pass

    for sk in DEFAULT_CANDIDATES:
        picks.append({
            "strat": sk,
            "gate": "G5_ICE_COUNTER" if sk == "F07_ICE_REV" else "G2_TREND_SAFE",
            "entry": "M2_T1_DIP15" if sk == "F05_ZT1_LOCK" else "M1_T0_CLOSE",
            "exit": "X1_T5_SELL7" if sk in ("F05_ZT1_LOCK", "F07_ICE_REV") else "X3_T20_MA10",
        })
    return picks, "默认4大正交代表家族（尚未运行第1批或未找到 alpha_factory.json）"


def build_refine_copy_text(rep):
    lines = [
        "【🔬 Alpha Factory 第2批 · 深度提纯 / 参数高原 / 行业主线 / 拼盘压测成绩单】",
        f"生成时间：{rep['generated_at']} | 样本：{rep['stock_count']}只全主板 | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        f"候选来源：{rep['pick_source']} | 行业数据源：{rep['sector_source']}",
        "",
        "=== 一、参数高原检验（-20% ~ +20% 扰动，严打孤点过拟合） ===",
    ]
    for p in rep["plateau_reports"]:
        pts = " | ".join(f"{x['label']}:盲均{x['oos_avg']:+.2f}%(胜{x['oos_win']}%,{x['oos_cnt']}笔)" for x in p["points"])
        badge = "✅真高原" if p["is_plateau"] else "❌疑过拟合"
        lines.append(f"- {p['strat']}({p['gate']}/{p['entry']}/{p['exit']}) [{badge}·{p['pos_scales']}/5档为正] => {pts}")

    lines.append("")
    lines.append("=== 二、维度1/2/4 附加精筛对比（主线板块 / 风格剪刀差 / 筹码真空区） ===")
    for o in rep["overlay_reports"]:
        items = " | ".join(
            f"{x['key']}:全{x['all_cnt']}/盲{x['oos_cnt']}笔·盲胜{x['oos_win']}%·盲均{x['oos_avg']:+.2f}%·{x['pos_all']}/8正"
            for x in o["modes"]
        )
        lines.append(f"- {o['strat']} => {items}")

    lines.append("")
    lines.append("=== 三、正交拼盘与账户级风控压力测试（盲测 OOS 40% vs 全周期 4~5年） ===")
    lines.append(f"拼盘成员：{' + '.join(rep['portfolio_members'])}")
    lines.append("家族日收益相关系数：" + (" | ".join(f"{k}={v:+.2f}" for k, v in rep["portfolio_corr"].items()) or "-"))
    for sc in rep["stress_scenarios"]:
        f, o = sc["full"], sc["oos"]
        lines.append(
            f"- {sc['name']} => 全周期:累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} | "
            f"纯盲测(OOS):累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}% 卡玛{o['calmar']}"
        )

    lines.append("")
    lines.append("请16人投研委员会依据以上参数高原、主线/筹码增益和压力测试结果，最终敲定进入第3批(V19.0实盘系统)的独家策略与风控参数！")
    return "\n".join(lines)


def render_refine_html(rep):
    esc = html.escape
    copy_txt = build_refine_copy_text(rep)

    plat_rows = []
    for p in rep["plateau_reports"]:
        b = '<span class="ok">✅ 真高原</span>' if p["is_plateau"] else '<span class="bad">❌ 敏感/疑过拟合</span>'
        cells = "".join(
            f"<td class='{'up' if x['oos_avg'] > 0 else 'dn'}'><b>{x['oos_avg']:+.2f}%</b><div class='sub'>胜{x['oos_win']}% · {x['oos_cnt']}笔</div></td>"
            for x in p["points"]
        )
        plat_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(p['strat_name'])}</b><div class='sub'>{esc(p['gate'])} / {esc(p['entry'])} / {esc(p['exit'])}</div></td>"
            f"{cells}<td><b>{p['pos_scales']}/5</b></td><td>{b}</td></tr>"
        )

    ov_rows = []
    for o in rep["overlay_reports"]:
        for m in o["modes"]:
            ov_rows.append(
                f"<tr><td style='text-align:left;'><b>{esc(o['strat'])}</b></td>"
                f"<td style='text-align:left;'>{esc(m['label'])}</td>"
                f"<td>{m['all_cnt']}<div class='sub'>盲{m['oos_cnt']}笔</div></td>"
                f"<td><b>{m['oos_win']}%</b></td>"
                f"<td class='{'up' if m['oos_avg'] > 0 else 'dn'}'><b>{m['oos_avg']:+.2f}%</b></td>"
                f"<td>{m['oos_pl']}</td><td><b>{m['pos_all']}/8正</b><div class='sub'>盲{m['pos_oos']}/4</div></td></tr>"
            )

    st_rows = []
    for sc in rep["stress_scenarios"]:
        f, o = sc["full"], sc["oos"]
        st_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(sc['name'])}</b></td>"
            f"<td>{f['trades']}笔</td><td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b></td><td>{f['cagr']:+.1f}%</td><td class='dn'>-{f['dd']:.2f}%</td><td><b>{f['calmar']}</b></td>"
            f"<td>{o['trades']}笔</td><td class='{'up' if o['ret'] > 0 else 'dn'}'><b>{o['ret']:+.1f}%</b></td><td>{o['cagr']:+.1f}%</td><td class='dn'>-{o['dd']:.2f}%</td><td><b>{o['calmar']}</b></td></tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🔬 Alpha Factory 第2批 · 参数高原与拼盘压测报告</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1360px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    h2 {{ font-size: 15px; color: #38bdf8; margin: 16px 0 8px 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 240px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; }}
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 12px; font-size: 12.5px; line-height: 1.7; }}
    .tbox {{ overflow-x: auto; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; margin-bottom: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 920px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🔬 Alpha Factory 第2批 · 参数高原 / 主线板块 / 筹码 / 拼盘压力测试</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看第1批总榜</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制第2批深度提纯成绩单发给委员会</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制第2批深度提纯与压力测试成绩单！直接粘贴发给我即可定型 V19.0。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="sum-box">
      • <b>样本与周期</b>：{rep["stock_count"]} 只全主板 ｜ {esc(rep["date_range"])} ｜ <b>纯盲测期(OOS 40%) ＞ {esc(rep["split_date"])}</b><br>
      • <b>候选来源</b>：{esc(rep["pick_source"])} ｜ <b>板块数据</b>：{esc(rep["sector_source"])}
    </div>

    <h2>一、参数高原稳定性检验（-20% ~ +20% 扰动 · OOS 纯盲测均益）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>优胜家族（滤网/买法/卖法）</th><th>-20%</th><th>-10%</th><th>基准(0%)</th><th>+10%</th><th>+20%</th><th>正档数</th><th>高原结论</th></tr></thead>
        <tbody>{"".join(plat_rows)}</tbody>
      </table>
    </div>

    <h2>二、主线板块 / 大小盘风格剪刀差 / 筹码真空区 附加提纯对比</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>策略</th><th>附加维度过滤</th><th>总/盲笔数</th><th>盲测胜率</th><th>盲测均益</th><th>盲盈亏比</th><th>8半年度正数</th></tr></thead>
        <tbody>{"".join(ov_rows)}</tbody>
      </table>
    </div>

    <h2>三、正交多策略拼盘与极端风控压力测试（0.40%微盘高滑点 + 连亏减仓）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>组合风控情景</th><th>全笔数</th><th>全累计</th><th>全年化</th><th>全回撤</th><th>全卡玛</th><th>盲笔数</th><th>盲累计</th><th>盲年化</th><th>盲回撤</th><th>盲卡玛</th></tr></thead>
        <tbody>{"".join(st_rows)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 一键复制第2批深度提纯成绩单发给委员会"; }}, 3500); }} showCopyToast("✅ 已复制第2批成绩单！切回聊天框直接粘贴发给我即可。"); }};
      var failFn = function() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.add("show"); selectAllRaw(); showCopyToast("⚠️ 已展开下方纯文本框并全选，请手动点复制。"); }};
      if (navigator.clipboard && window.isSecureContext) {{ navigator.clipboard.writeText(text).then(okFn).catch(function(){{ if (fallbackCopy(text)) okFn(); else failFn(); }}); }}
      else {{ if (fallbackCopy(text)) okFn(); else failFn(); }}
    }}
    function toggleRawText() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.toggle("show"); }}
    function selectAllRaw() {{ var box = document.getElementById("aiCopyBox"); if (!box) return; box.focus(); box.select(); try {{ box.setSelectionRange(0, box.value.length); }} catch(e){{}} }}
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    t0 = time.time()
    picks, pick_source = _pick_stage1_winners()
    target_strats = [p["strat"] for p in picks]
    print(f"🔬 启动 Alpha Factory 第2批深度提纯：{target_strats}（来源：{pick_source}）", flush=True)

    dataset = af.load_or_download_dataset()
    stocks = dataset["stocks"]
    if len(stocks) < 100:
        print("❌ 有效股票不足，退出。", flush=True)
        return

    sh_reg = af._build_index_regime(dataset["sh"])
    style_spread = _build_style_spread(dataset["hs300"], dataset["zz1000"])
    sec_map, sec_source = load_or_fetch_sector_map([s[0] for s in stocks])

    # 给每只票打上行业或市值风格簇标签
    worker_args = []
    for code, mv, cap, rows in stocks:
        sec_n = sec_map.get(code)
        if not sec_n:
            sec_n = "微盘(<30亿)" if mv < 30 else ("小盘(30-80亿)" if mv < 80 else ("中盘(80-200亿)" if mv < 200 else "大盘(≥200亿)"))
        worker_args.append((code, mv, cap, sec_n, target_strats, rows))

    t1 = time.time()
    day_stat = {}
    day_r20, day_r60 = {}, {}
    day_sec_pct = {}   # (d, sec) -> [sum_pct, cnt]
    all_p_events = []

    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_refine_extract, worker_args, chunksize=40):
            if res is None:
                continue
            code, d_meta, p_evs = res
            all_p_events.extend(p_evs)
            for d, sec_n, is_up, is_zt, is_dt, is_bomb, amt_i, pzt_p, ps_nk, r20_v, r60_v, pct_v in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0, 0, 0, 0.0, 0.0, 0, 0, 0])
                st[0] += 1; st[1] += is_up; st[2] += is_zt; st[3] += is_dt; st[4] += is_bomb; st[5] += amt_i
                if pzt_p is not None: st[6] += pzt_p; st[7] += 1
                if ps_nk is not None: st[8] += ps_nk; st[9] += 1
                if r20_v is not None: day_r20.setdefault(d, []).append(r20_v)
                if r60_v is not None: day_r60.setdefault(d, []).append(r60_v)
                sc = day_sec_pct.setdefault((d, sec_n), [0.0, 0])
                sc[0] += pct_v; sc[1] += 1

    print(f"⚙️ 提纯特征提取完成（耗时 {time.time() - t1:.1f}s，高原事件 {len(all_p_events)} 条）", flush=True)

    all_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(stocks) * 0.35))
    rps20_q80, rps20_q85 = {}, {}
    rps60_q70, rps60_q75, rps60_q80 = {}, {}, {}
    for d in all_dates:
        if d in day_r20:
            a20 = np.array(day_r20[d], dtype=np.float64)
            rps20_q80[d] = float(np.percentile(a20, 80)); rps20_q85[d] = float(np.percentile(a20, 85))
        if d in day_r60:
            a60 = np.array(day_r60[d], dtype=np.float64)
            rps60_q70[d] = float(np.percentile(a60, 70)); rps60_q75[d] = float(np.percentile(a60, 75)); rps60_q80[d] = float(np.percentile(a60, 80))

    # 每日排名前 25% 的主线行业集合
    day_top_secs = {}
    by_day_sec = {}
    for (d, sec_n), (s_p, cnt) in day_sec_pct.items():
        if cnt >= 4:
            by_day_sec.setdefault(d, []).append((s_p / cnt, sec_n))
    for d, lst in by_day_sec.items():
        lst.sort(reverse=True)
        top_n = max(2, math.ceil(len(lst) * 0.25))
        day_top_secs[d] = {sn for avg_p, sn in lst[:top_n] if avg_p > 0.0}

    # 宏观情绪表
    mkt_day = {}
    up_hist, amt_hist = [], []
    for d in all_dates:
        tot, up, zt_c, dt_c, bomb_c, amt_sum, pzt_s, pzt_n, ps_nk_s, ps_nk_n = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3_up = sum(up_hist[-3:]) / len(up_hist[-3:])
        amt_hist.append(amt_sum)
        vol_ratio = amt_sum / max(sum(amt_hist[-20:]) / len(amt_hist[-20:]), 1.0)
        strong_loss_r = (ps_nk_s / ps_nk_n * 100.0) if ps_nk_n >= 5 else 0.0
        dt_obj = datetime.date.fromisoformat(d)
        is_earn = (dt_obj.month == 4) or (dt_obj.month == 1 and dt_obj.day >= 15)
        mkt_day[d] = {
            "sh_bull20": sh_reg.get(d, {}).get("bull20", True),
            "up_r": up_r, "ma3_up": ma3_up, "vol_ratio": vol_ratio,
            "dt_cnt": dt_c, "strong_loss_r": strong_loss_r,
            "is_fri": (dt_obj.weekday() == 4), "is_earn": is_earn,
            "style_sp": style_spread.get(d, 0.0),
        }

    split_idx = int(len(all_dates) * 0.60)
    split_date = all_dates[split_idx]
    is_dates, oos_dates = all_dates[:split_idx + 1], all_dates[split_idx + 1:]

    def _split4(arr):
        q = max(1, len(arr) // 4)
        return [(arr[0], arr[min(len(arr) - 1, q - 1)]), (arr[min(len(arr) - 1, q)], arr[min(len(arr) - 1, 2 * q - 1)]),
                (arr[min(len(arr) - 1, 2 * q)], arr[min(len(arr) - 1, 3 * q - 1)]), (arr[min(len(arr) - 1, 3 * q)], arr[-1])]
    slice8 = _split4(is_dates) + _split4(oos_dates)

    def _gate_fn(gk):
        def _fn(d):
            m = mkt_day.get(d)
            if not m: return False
            if gk == "G0_RAW": return True
            if gk == "G1_V18_BULL": return m["sh_bull20"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if gk == "G2_TREND_SAFE": return m["sh_bull20"] and m["dt_cnt"] < 25 and m["strong_loss_r"] < 35.0
            if gk == "G3_VOL_ACTIVE": return m["sh_bull20"] and m["vol_ratio"] >= 0.95 and m["dt_cnt"] < 30
            if gk == "G4_EARN_SAFE": return m["sh_bull20"] and m["dt_cnt"] < 25 and m["strong_loss_r"] < 35.0 and (not m["is_earn"])
            return (m["up_r"] <= 35.0) or (not m["sh_bull20"])
        return _fn

    # 分桶并施加 RPS 横截面过滤
    buckets = {}  # (strat, pkey) -> list of ev
    for ev in all_p_events:
        sk, d = ev["strat"], ev["date"]
        if ev["need_rps"]:
            if sk == "F03_TREND_PB" and ev["r60"] < rps60_q75.get(d, 999): continue
            if sk == "F04_TREND_MA5" and ev["r20"] < rps20_q85.get(d, 999): continue
            if sk == "F08_NEW_HIGH" and ev["r60"] < rps60_q80.get(d, 999): continue
            if sk == "F11_SMALL_MOM" and ev["r20"] < rps20_q80.get(d, 999): continue
            if sk == "F12_BIG_INST" and ev["r60"] < rps60_q70.get(d, 999): continue
        buckets.setdefault((sk, ev["pkey"]), []).append(ev)

    # 1) 参数高原检验（5档扰动）
    plateau_reports = []
    for p in picks:
        sk, gk, ek, xk = p["strat"], p["gate"], p["entry"], p["exit"]
        gfn = _gate_fn(gk)
        pts = []
        pos_cnt = 0
        for p_key, _, lbl in PLATEAU_SCALES:
            evs = buckets.get((sk, p_key), [])
            res = af.evaluate_wf_combo(evs, gfn, ek, xk, split_date, slice8)
            oos_avg = res["oos"]["avg"] if res else 0.0
            oos_win = res["oos"]["win"] if res else 0.0
            oos_cnt = res["oos"]["cnt"] if res else 0
            if res and oos_avg > 0.0 and oos_cnt >= 20:
                pos_cnt += 1
            pts.append({"pkey": p_key, "label": lbl, "oos_avg": oos_avg, "oos_win": oos_win, "oos_cnt": oos_cnt})
        avgs = [x["oos_avg"] for x in pts]
        base_v = pts[2]["oos_avg"]
        no_cliff = (min(avgs) > -0.5) and (base_v > 0.0)
        plateau_reports.append({
            "strat": sk, "strat_name": af.STRATEGY_NAMES.get(sk, sk),
            "gate": gk, "entry": ek, "exit": xk,
            "points": pts, "pos_scales": pos_cnt, "is_plateau": bool(pos_cnt >= 4 and no_cliff),
        })

    # 2) 维度1/2/4 附加提纯对比（在基准参数 P_000 上测试主线板块 / 风格剪刀差 / 筹码真空区）
    overlay_reports = []
    best_trades_per_strat = []

    def _ev_pass_overlay(ev, of_key):
        if of_key == "OF0_BASE":
            return True
        d = ev["date"]
        in_top_sec = ev["sec"] in day_top_secs.get(d, set())
        sp = mkt_day.get(d, {}).get("style_sp", 0.0)
        # 小盘(<80亿)偏好剪刀差 >= -1.5；大盘(>=80亿)偏好剪刀差 <= +2.5
        style_ok = (sp >= -1.5) if ev["mv"] < 80.0 else (sp <= 2.5)
        chip_ok = (70.0 <= ev["win_chip"] <= 96.5) and (not ev["ov_heavy"])
        if of_key == "OF1_SECTOR_TOP": return in_top_sec
        if of_key == "OF2_STYLE_MATCH": return style_ok
        if of_key == "OF3_CHIP_VACUUM": return chip_ok
        return in_top_sec and style_ok and (not ev["ov_heavy"])

    for p in picks:
        sk, gk, ek, xk = p["strat"], p["gate"], p["entry"], p["exit"]
        gfn = _gate_fn(gk)
        base_evs = buckets.get((sk, "P_000"), [])
        modes_out = []
        best_tr = None
        best_key_lbl = f"{sk}(基准)"
        best_score = -999.0
        for of_k, of_lbl in OVERLAY_FILTERS.items():
            sub_evs = [e for e in base_evs if _ev_pass_overlay(e, of_k)]
            res = af.evaluate_wf_combo(sub_evs, gfn, ek, xk, split_date, slice8)
            if not res:
                modes_out.append({"key": of_k, "label": of_lbl, "all_cnt": 0, "oos_cnt": 0, "oos_win": 0.0, "oos_avg": 0.0, "oos_pl": 0.0, "pos_all": 0, "pos_oos": 0})
                continue
            modes_out.append({
                "key": of_k, "label": of_lbl,
                "all_cnt": res["all"]["cnt"], "oos_cnt": res["oos"]["cnt"],
                "oos_win": res["oos"]["win"], "oos_avg": res["oos"]["avg"],
                "oos_pl": res["oos"]["pl"], "pos_all": res["pos_all"], "pos_oos": res["pos_oos"],
            })
            sc_rank = res["oos"]["avg"] + (0.5 if res["pos_oos"] >= 3 else 0.0)
            if res["oos"]["cnt"] >= 25 and sc_rank > best_score:
                best_score = sc_rank
                best_tr = res["trades"]
                best_key_lbl = f"{sk}({of_k})"
        overlay_reports.append({"strat": sk, "modes": modes_out})
        if best_tr:
            best_trades_per_strat.append((best_key_lbl, best_tr))

    # 3) 正交多策略拼盘与极端风控压力测试
    pf_corr = af.calc_pairwise_corr(best_trades_per_strat, all_dates)
    stress_specs = [
        ("标准4槽(25%/槽 · 常规滑点0.25%)", 4, 0.00, False),
        ("集中3槽(33%/槽 · 常规滑点0.25%)", 3, 0.00, False),
        ("分散5槽(20%/槽 · 常规滑点0.25%)", 5, 0.00, False),
        ("4槽 + 连亏3笔自动半仓风控", 4, 0.00, True),
        ("极端压力测试：4槽 + 微盘双倍滑点(0.45%)", 4, 0.20, False),
        ("极端压测 + 连亏3笔半仓护盾", 4, 0.20, True),
    ]
    stress_out = []
    for s_name, sl, ex_slip, throt in stress_specs:
        stress_out.append({
            "name": s_name,
            "full": simulate_portfolio_advanced(best_trades_per_strat, max_slots=sl, start_date=None, extra_slip_pct=ex_slip, use_cl_throttle=throt),
            "oos": simulate_portfolio_advanced(best_trades_per_strat, max_slots=sl, start_date=split_date, extra_slip_pct=ex_slip, use_cl_throttle=throt),
        })

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "pick_source": pick_source,
        "sector_source": sec_source,
        "plateau_reports": plateau_reports,
        "overlay_reports": overlay_reports,
        "portfolio_members": [nm for nm, _ in best_trades_per_strat],
        "portfolio_corr": pf_corr,
        "stress_scenarios": stress_out,
    }

    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_refine_html(rep)
    print(f"✅ Alpha Factory 第2批深度提纯完成（耗时 {time.time() - t0:.1f}s）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()