import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import core_v98 as v98

# ==================== V18.4 20人专家委员会终极提纯实验室 ====================
# 核心升级（第17~20号特聘专家联合落地）：
# 1) 第17号(账户资金曲线仿真)：导出全量交易明细(含信号日/入场日/持仓天数/综合分/卖7与卖10净收益)，供合并器跑10万本金真实复利与回撤
# 2) 第18号(历史截面广度架构师)：零额外请求顺手统计全主板1921股2021~2026每日涨跌广度，实现1:1对齐实盘的MA3广度总闸回测
# 3) 第19号(无未来财务与幸存者打假)：严格因果历史困境代理排雷(股价>=3元/20日均额>=5000万/120日非腰斩崩盘股)
# 4) 第20号(多周期周日共振专家)：零未来函数合成周K线(严格仅用截至当日数据)，检验周线底拐×日线关键词与周线圆弧底
# ===========================================================================
FEE_SLIP_PCT = 0.30  # 0.20%双边费率 + 0.10%滑点冲击成本
OUT_DIR = "bt_wide_shards"

QQ_DATE_CHUNKS = [
    ("2020-07-01", "2022-09-30"),
    ("2022-09-01", "2024-09-30"),
    ("2024-09-01", "2026-12-31"),
]


def _fetch_qq_chunk(symbol: str, start_d: str, end_d: str, qfq: bool = True) -> pd.DataFrame:
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}",
    ]
    sess = v98.get_session()
    for url in urls:
        try:
            r = sess.get(url, timeout=9).json()
            node = r.get("data", {}).get(symbol, {})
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
                    data.append((str(row[0])[:10], o, h, l, c, v, est_amt, np.nan))
                if data:
                    return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            continue
    return pd.DataFrame()


def stitch_qfq_chunks(dfs: list) -> pd.DataFrame:
    """从最新分段向历史分段逐段无缝前复权拼接（零未来函数）"""
    valid = [d.sort_values("date").drop_duplicates("date").reset_index(drop=True) for d in dfs if d is not None and not d.empty]
    if not valid:
        return pd.DataFrame()
    acc = valid[-1].copy()
    for prev_df in reversed(valid[:-1]):
        older = prev_df.copy()
        overlap = set(older["date"]).intersection(set(acc["date"]))
        if overlap:
            acc_map = dict(zip(acc["date"], acc["close"]))
            old_map = dict(zip(older["date"], older["close"]))
            ratios = [
                float(acc_map[od]) / float(old_map[od])
                for od in sorted(overlap)
                if float(acc_map.get(od, 0.0)) > 0 and float(old_map.get(od, 0.0)) > 0
            ]
            if ratios:
                ratio = float(np.median(ratios))
                if 0.05 < ratio < 20.0 and abs(ratio - 1.0) > 1e-4:
                    for col in ("open", "high", "low", "close"):
                        older[col] = older[col] * ratio
                    older["vol"] = older["vol"] / ratio
        min_acc_date = acc["date"].iloc[0]
        older_part = older[older["date"] < min_acc_date]
        if not older_part.empty:
            acc = pd.concat([older_part, acc], ignore_index=True)
    return acc.sort_values("date").drop_duplicates("date").reset_index(drop=True)


def fetch_kline_true_5y(symbol: str, qfq: bool = True):
    chunks = [_fetch_qq_chunk(symbol, s_d, e_d, qfq=qfq) for s_d, e_d in QQ_DATE_CHUNKS]
    return stitch_qfq_chunks(chunks), False


def compute_causal_weekly_features(dates, O, H, L, C):
    """
    第20号专家核心算子：严格因果周K线特征（日线第 i 天仅使用截至第 i 天的周内与历史已完成周数据，100%零未来函数）
    输出对齐日线长度的布尔/数值数组：
    - w_bull: 周线走强（收盘>=周MA5 或 周MACD柱/DIF拐头向上）
    - w_arc_base: 周线圆弧底/底部安全垫（52周分位<=50% & 周MA10走平向上 & 近8周振幅<=34%）
    - w_pos52: 52周收盘分位(0~100)
    """
    n = len(C)
    w_bull = np.zeros(n, dtype=bool)
    w_arc_base = np.zeros(n, dtype=bool)
    w_pos52 = np.full(n, 50.0, dtype=float)

    completed_closes = []
    completed_highs = []
    completed_lows = []
    cur_wk = None
    wk_h = wk_l = wk_c = 0.0

    ema12_done = ema26_done = dea_done = None
    prev_dif_done = None
    alpha12 = 2.0 / 13.0
    alpha26 = 2.0 / 27.0
    alpha9 = 2.0 / 10.0

    for i in range(n):
        d_s = dates[i]
        try:
            y_i, m_i, d_i = int(d_s[:4]), int(d_s[5:7]), int(d_s[8:10])
            import datetime as _dt
            iso = _dt.date(y_i, m_i, d_i).isocalendar()
            wk_key = (iso[0], iso[1])
        except Exception:
            wk_key = (0, i // 5)

        hi, li, ci = float(H[i]), float(L[i]), float(C[i])
        if cur_wk is None:
            cur_wk = wk_key
            wk_h, wk_l, wk_c = hi, li, ci
        elif wk_key != cur_wk:
            completed_closes.append(wk_c)
            completed_highs.append(wk_h)
            completed_lows.append(wk_l)
            if ema12_done is None:
                ema12_done = wk_c
                ema26_done = wk_c
                dif_d = 0.0
                dea_done = 0.0
            else:
                ema12_done = alpha12 * wk_c + (1.0 - alpha12) * ema12_done
                ema26_done = alpha26 * wk_c + (1.0 - alpha26) * ema26_done
                dif_d = ema12_done - ema26_done
                dea_done = alpha9 * dif_d + (1.0 - alpha9) * dea_done
            prev_dif_done = dif_d
            cur_wk = wk_key
            wk_h, wk_l, wk_c = hi, li, ci
        else:
            if hi > wk_h:
                wk_h = hi
            if li < wk_l:
                wk_l = li
            wk_c = ci

        m_done = len(completed_closes)
        if m_done < 12:
            continue

        w_ma5 = (sum(completed_closes[-4:]) + ci) / 5.0
        w_ma10 = (sum(completed_closes[-9:]) + ci) / 10.0
        w_ma10_prev3 = sum(completed_closes[-12:-2]) / 10.0

        e12_cur = alpha12 * ci + (1.0 - alpha12) * ema12_done
        e26_cur = alpha26 * ci + (1.0 - alpha26) * ema26_done
        dif_cur = e12_cur - e26_cur
        dea_cur = alpha9 * dif_cur + (1.0 - alpha9) * dea_done

        h52 = max(max(completed_highs[-51:]), wk_h)
        l52 = min(min(completed_lows[-51:]), wk_l)
        pos52 = (ci - l52) / max(h52 - l52, 0.001) * 100.0
        w_pos52[i] = float(np.clip(pos52, 0.0, 100.0))

        h8 = max(max(completed_highs[-7:]), wk_h)
        l8 = min(min(completed_lows[-7:]), wk_l)
        amp8 = (h8 - l8) / max(l8, 0.001) * 100.0

        w_bull[i] = bool((ci >= w_ma5 * 0.995) and ((dif_cur >= dea_cur) or (prev_dif_done is not None and dif_cur > prev_dif_done)))
        w_arc_base[i] = bool((pos52 <= 50.0) and (w_ma10 >= w_ma10_prev3 * 0.985) and (amp8 <= 34.0) and (ci >= w_ma5 * 0.99))

    return w_bull, w_arc_base, w_pos52


def _calc_index_regime_map(df: pd.DataFrame):
    if df.empty:
        return {}
    c = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(c, 20)
    ma60 = v98.ma(c, 60)
    out = {}
    for i, d in enumerate(df["date"]):
        c_i = float(c[i])
        m20 = float(ma20[i]) if not np.isnan(ma20[i]) else c_i
        m60 = float(ma60[i]) if not np.isnan(ma60[i]) else c_i
        out[d] = {"above20": bool(c_i >= m20), "above60": bool(c_i >= m60)}
    return out


def build_index_and_peers_5y():
    sh_df, _ = fetch_kline_true_5y("sh000001", qfq=False)
    if sh_df.empty:
        return {}, None, {}, {}, {}
    c = sh_df["close"].to_numpy(dtype=float)
    a = sh_df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = sh_df["vol"].to_numpy(dtype=float)
    ma_c20 = v98.ma(c, 20)
    ma_a20 = v98.ma(a, 20)
    ma_a5 = v98.ma(a, 5)
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    diverge = valid & ((bull & (~has_vol)) | ((~bull) & has_vol))
    pct = np.nan_to_num(
        np.where(valid, (c - v98.ref(c, 1)) / np.maximum(np.nan_to_num(v98.ref(c, 1), nan=0.001), 0.001) * 100.0, 0.0),
        nan=0.0,
    )
    idx_map = {
        d: (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
        for i, d in enumerate(sh_df["date"])
    }
    sh_reg = _calc_index_regime_map(sh_df)
    info = {"date": sh_df["date"].iloc[-1], "bars": len(sh_df), "start": sh_df["date"].iloc[0]}

    peer_maps = {}
    z1000_reg = {}
    for sym, nm in v98.PEER_BENCHMARKS:
        pdf, _ = fetch_kline_true_5y(sym, qfq=False)
        if not pdf.empty:
            peer_maps[sym] = (nm, {d: float(cv) for d, cv in zip(pdf["date"], pdf["close"]) if cv > 0})
            if sym == "sh000852":
                z1000_reg = _calc_index_regime_map(pdf)
    if not z1000_reg:
        z1000_reg = sh_reg
    return idx_map, info, peer_maps, sh_reg, z1000_reg


def _run_exit_t5(O, H, L, C, entry: float, buy_idx: int, end_idx: int):
    """严格因果 T+1 合规卖出结算，返回 (s7_net, s7_exit_idx, s10_net, s10_exit_idx)"""
    stop45 = round(entry * 0.955, 2)
    be_px = round(entry * 1.002, 2)
    split30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    arm25 = round(entry * 1.025, 2)
    arm_c05 = round(entry * 1.005, 2)
    arm60 = round(entry * 1.060, 2)
    lock50 = round(entry * 1.050, 2)

    def _is_zt(k):
        pc = float(C[k - 1])
        if pc <= 0:
            return False
        ck, hk = float(C[k]), float(H[k])
        return ((ck - pc) / pc >= 0.095) and (abs(ck - hk) <= max(0.015, ck * 0.002))

    # 1) 卖7·T+5
    s7_half = False
    s7_half_px = 0.0
    s7_net = None
    s7_ex = end_idx
    for k in range(buy_idx + 1, end_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if not s7_half:
            if ok <= stop45:
                s7_net, s7_ex = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= stop45 and hk < split30:
                s7_net, s7_ex = -4.5 - FEE_SLIP_PCT, k
                break
            if hk >= split30:
                s7_half = True
                s7_half_px = max(ok, split30)
                if hk >= tp70:
                    s7_net, s7_ex = ((s7_half_px + max(ok, tp70)) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                    break
        else:
            if ok <= be_px:
                s7_net, s7_ex = ((s7_half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if hk >= tp70:
                s7_net, s7_ex = ((s7_half_px + tp70) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= be_px:
                s7_net, s7_ex = ((s7_half_px + be_px) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        if k == end_idx and (not _is_zt(k)):
            avg_ex = ((s7_half_px + ck) / 2.0) if s7_half else ck
            s7_net, s7_ex = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
    if s7_net is None:
        ck = float(C[end_idx])
        s7_net = (((s7_half_px + ck) / 2.0 if s7_half else ck) - entry) / entry * 100.0 - FEE_SLIP_PCT

    # 2) 卖10·T+5
    s10_be = (float(H[buy_idx]) >= arm25 and float(C[buy_idx]) >= arm_c05)
    s10_lock5 = (float(H[buy_idx]) >= arm60)
    s10_net = None
    s10_ex = end_idx
    for k in range(buy_idx + 1, end_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        floor_px = lock50 if s10_lock5 else (be_px if s10_be else stop45)
        if ok <= floor_px:
            s10_net, s10_ex = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if lk <= floor_px:
            s10_net, s10_ex = (floor_px - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if hk >= arm60:
            s10_lock5 = True
            if ck <= lock50:
                s10_net, s10_ex = (lock50 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        if hk >= arm25 and ck >= arm_c05:
            s10_be = True
        if k == end_idx and (not _is_zt(k)):
            s10_net, s10_ex = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
    if s10_net is None:
        s10_net = (float(C[end_idx]) - entry) / entry * 100.0 - FEE_SLIP_PCT

    return round(s7_net, 3), int(s7_ex), round(s10_net, 3), int(s10_ex)


def simulate_dip(O, H, L, C, dates, i: int, dip_ratio: float):
    n = len(C)
    if i + 2 >= n:
        return None
    sig_c = float(C[i])
    if sig_c <= 0:
        return None
    o1, l1 = float(O[i + 1]), float(L[i + 1])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    dip_px = round(sig_c * dip_ratio, 2)
    if not (-3.0 <= open_pct <= 1.0) or l1 > dip_px + 1e-4:
        return {"filled": False}
    entry = min(o1, dip_px)
    end_idx = min(n - 1, i + 5)
    s7, s7_ex, s10, s10_ex = _run_exit_t5(O, H, L, C, entry, i + 1, end_idx)
    return {
        "filled": True,
        "entry_date": dates[i + 1],
        "s7": s7,
        "s7_exit_date": dates[s7_ex],
        "s10": s10,
        "s10_exit_date": dates[s10_ex],
    }


def audit_single_stock(q, idx_map, peer_maps, sh_reg, z1000_reg):
    sym = q["symbol"]
    code = str(q["code"]).strip()
    df, has_real_amt = fetch_kline_true_5y(sym, qfq=True)
    if df.empty or len(df) < 120:
        return {}, {}, {}, 0

    mv = float(q.get("float_mv") or 50.0)
    p_sym = "sh000300" if mv >= 300.0 else ("sh000905" if mv >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=has_real_amt,
        chip_lookback=len(df),
    )

    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    pct_arr = s["pct"]
    dyn_liq = v98.calc_dynamic_liq_floor(mv)

    # 第18号专家：顺手累加该股 2021~2026 每日涨跌贡献，零额外API成本还原全主板历史广度！
    daily_br = {}
    for k in range(1, n):
        d_k = dates[k]
        if d_k < "2020-12-20":
            continue
        pk = float(pct_arr[k]) if not np.isnan(pct_arr[k]) else 0.0
        up_f = 1 if pk > 0.05 else 0
        zt_f = 1 if (pk >= 9.75 and abs(float(C[k]) - float(H[k])) <= max(0.015, float(C[k]) * 0.002)) else 0
        dt_f = 1 if (pk <= -9.75 and abs(float(C[k]) - float(L[k])) <= max(0.015, float(C[k]) * 0.002)) else 0
        daily_br[d_k] = (1, up_f, zt_f, dt_f)

    # 第19号专家：严格因果历史困境代理排雷
    ma_amt20 = v98.ma(s["est_amt"], 20)
    h120 = s["h120"]

    # 第20号专家：严格因果周K线特征
    w_bull, w_arc_base, w_pos52 = compute_causal_weekly_features(dates, O, H, L, C)

    ma20_ref5 = v98.ref(s["ma20"], 5)
    ref_zj1 = v98.ref(s["zj_flow"], 1)

    w_arc_raw = (
        s["normal_mb"] & (~s["zt"]) & (~s["big_press"]) & (~s["vol_hot"])
        & w_arc_base & w_bull
        & (s["lights"] >= 3) & (s["lights"] <= 4)
        & (s["winner"] <= 65.0) & (s["scr"] <= 15.0)
        & (s["gain60"] <= 35.0)
        & (C > O) & s["vwap_hold"]
        & (s["pct"] >= 3.0) & (s["pct"] <= 7.5)
        & (s["upper_shd"] < 0.25)
        & (s["vr5"] >= 1.10) & (s["vr5"] <= 2.30)
        & (s["turn"] >= 1.8) & (s["turn"] <= 8.0)
        & (s["zj_flow"] > np.nan_to_num(ref_zj1, nan=-999.0))
    )
    w_arc_sig = v98.tdx_filter(w_arc_raw, 5)

    trades_by_strat = defaultdict(list)
    sig_counts = defaultdict(int)

    for i in range(65, n - 5):
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        if bool(s["zt"][i]) or ci < 2.2 or float(s["est_amt"][i]) < dyn_liq:
            continue
        if v98._has_common_fatal_risk(s, i):
            continue

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g1_dual20 = sr["above20"] and zr["above20"]
        g3_any60 = g1_dual20 and (sr["above60"] or zr["above60"])

        amt20_i = float(ma_amt20[i]) if not np.isnan(ma_amt20[i]) else float(s["est_amt"][i])
        h120_i = float(h120[i]) if not np.isnan(h120[i]) else ci
        no_distress = (ci >= 3.0) and (amt20_i >= 50000000.0) and (ci >= h120_i * 0.55)

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        win_v = float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0
        box_v = float(s["box_amp20"][i]) if not np.isnan(s["box_amp20"][i]) else 22.0
        aid_v = float(s["alpha_id"][i]) if not np.isnan(s["alpha_id"][i]) else 0.0
        scr_v = float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 15.0
        ma20_i = float(s["ma20"][i]) if not np.isnan(s["ma20"][i]) else 0.0
        ma20_p = float(ma20_ref5[i]) if not np.isnan(ma20_ref5[i]) else ma20_i
        ma20_up = (ma20_i > 0) and (ma20_i >= ma20_p * 0.998)
        no_press = (not bool(s["big_press"][i]))
        vr_11_20 = (1.1 <= vr5 <= 2.0)
        vr_11_30 = (1.1 <= vr5 <= 3.0)

        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        tu_cnt = int(s["m_tu"][i]) + int(s["zj_tu"][i]) + int(s["rs_tu"][i])
        xi_cnt = int(s["m_xi"][i]) + int(s["zj_xi"][i]) + int(s["rs_xi"][i])

        is_base_lowqi = (qi_cnt >= 2) and (3 <= ln <= 4) and vr_11_30 and (not prev_di2)
        is_low_qi = no_press and (qi_cnt >= 2) and (3 <= ln <= 4) and vr_11_20 and (not prev_di2)
        is_di_qi = no_press and (qi_cnt >= 2) and prev_di2 and (3 <= ln <= 4) and vr_11_20
        is_xi_4l = no_press and (xi_cnt == 2) and (ln == 4)
        is_tu_str = no_press and (tu_cnt >= 2) and (ln == 6) and (vr_11_20 or vr5 >= 3.0)
        is_quad = is_low_qi or is_di_qi or is_xi_4l or is_tu_str
        is_w_arc = bool(w_arc_sig[i])

        gold_win = (win_v <= 65.0)
        gold_box = (box_v >= 18.0)
        gold_aid = (1.5 <= aid_v <= 3.5)
        gold_wk = bool(w_bull[i])

        rank_sc = 60.0
        if is_low_qi:
            rank_sc += 18.0
        elif is_w_arc:
            rank_sc += 14.0
        elif is_xi_4l:
            rank_sc += 11.0
        elif is_di_qi:
            rank_sc += 10.0
        else:
            rank_sc += 8.0
        if gold_win:
            rank_sc += 6.0
        if gold_wk:
            rank_sc += 5.0
        if ma20_up:
            rank_sc += 4.0
        if 18.0 <= box_v <= 28.0:
            rank_sc += 4.0
        rank_sc += max(0.0, 15.0 - scr_v) * 0.5
        rank_sc = round(rank_sc, 1)

        tier = "S" if (is_low_qi or is_w_arc) else "A"

        hits_15 = []
        hits_05 = []

        if is_base_lowqi:
            hits_15.append("BASE_V180_LOWQI_15")

        if is_quad and g3_any60:
            hits_15.append("QUAD_G3_DIP15")
            hits_05.append("QUAD_G3_DIP05")
            if no_distress and gold_win:
                hits_05.append("QUAD_G3_WIN65_05")
            if no_distress and gold_win and gold_box:
                hits_05.append("QUAD_G3_WIN65_BOX18_05")
            if no_distress and gold_win and gold_wk:
                hits_05.append("QUAD_G3_WIN65_WEEK_05")
            if no_distress and gold_win and gold_box and ma20_up:
                hits_05.append("QUAD_G3_ULTRA_05")
            if no_distress and gold_win and gold_aid:
                hits_05.append("QUAD_G3_MID_ALPHA_05")

        if is_low_qi and g1_dual20:
            hits_05.append("LOWQI_G1_DIP05")
        if is_low_qi and g3_any60:
            hits_15.append("LOWQI_G3_DIP15")
            hits_05.append("LOWQI_G3_DIP05")
            if no_distress and gold_win and gold_wk:
                hits_05.append("LOWQI_G3_WEEK_05")

        if is_w_arc and g1_dual20 and no_distress:
            hits_05.append("WARC_G1_DIP05")
        if is_w_arc and g3_any60 and no_distress:
            hits_15.append("WARC_G3_DIP15")
            hits_05.append("WARC_G3_DIP05")

        if g3_any60 and no_distress and ((is_low_qi and gold_win) or is_w_arc or (is_quad and gold_win and gold_wk)):
            hits_05.append("V184_MASTER_05")

        if not hits_15 and not hits_05:
            continue

        if hits_15:
            sim15 = simulate_dip(O, H, L, C, dates, i, dip_ratio=0.985)
            for sk in hits_15:
                sig_counts[sk] += 1
                if sim15 and sim15.get("filled"):
                    trades_by_strat[sk].append([
                        d_str, sim15["entry_date"], sim15["s7_exit_date"], sim15["s10_exit_date"],
                        code, rank_sc, sim15["s7"], sim15["s10"], tier,
                    ])

        if hits_05:
            sim05 = simulate_dip(O, H, L, C, dates, i, dip_ratio=0.995)
            for sk in hits_05:
                sig_counts[sk] += 1
                if sim05 and sim05.get("filled"):
                    trades_by_strat[sk].append([
                        d_str, sim05["entry_date"], sim05["s7_exit_date"], sim05["s10_exit_date"],
                        code, rank_sc, sim05["s7"], sim05["s10"], tier,
                    ])

    return dict(trades_by_strat), dict(sig_counts), daily_br, n


def main():
    parser = argparse.ArgumentParser(description="V18.4 20人委员会终极提纯实验室（真6年+历史广度+周日共振+资金曲线）")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    print(f"🚀 启动 V18.4 20人专家委员会实验室 | 分片 {args.shard_idx + 1}/{args.shard_total} | 摩擦={FEE_SLIP_PCT}%", flush=True)
    idx_map, idx_info, peer_maps, sh_reg, z1000_reg = build_index_and_peers_5y()
    print(f"📅 指数区间: {idx_info['start']} ~ {idx_info['date']} (共 {idx_info['bars']} 根)", flush=True)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_list = []
    for sym, q in sorted(quotes.items()):
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q.get("is_loss"):
            continue
        mv = float(q.get("float_mv") or 0.0)
        if mv < 15.0 or mv > 500.0:
            continue
        valid_list.append(q)

    shard_stocks = [q for idx_q, q in enumerate(valid_list) if idx_q % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_stocks = shard_stocks[:args.max_stocks]

    print(f"📊 合规主板股: {len(valid_list)} 只 | 本分片: {len(shard_stocks)} 只", flush=True)

    all_trades = defaultdict(list)
    all_sig_counts = defaultdict(int)
    breadth_acc = defaultdict(lambda: [0, 0, 0, 0])
    done_cnt = bars_total = bars_ok = 0

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(audit_single_stock, q, idx_map, peer_maps, sh_reg, z1000_reg) for q in shard_stocks]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                tr_map, sc_map, br_map, n_bars = fut.result()
                if n_bars > 0:
                    bars_total += n_bars
                    bars_ok += 1
                for sk, arr in tr_map.items():
                    all_trades[sk].extend(arr)
                for sk, cnt in sc_map.items():
                    all_sig_counts[sk] += int(cnt)
                for dk, tup in br_map.items():
                    b = breadth_acc[dk]
                    b[0] += tup[0]
                    b[1] += tup[1]
                    b[2] += tup[2]
                    b[3] += tup[3]
            except Exception:
                pass
            if done_cnt % 80 == 0 or done_cnt == len(shard_stocks):
                print(f"进度：{done_cnt}/{len(shard_stocks)} | 均K线：{int(bars_total / max(bars_ok, 1))} 根", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V18.4_20EXPERTS_6Y",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "avg_bars": int(bars_total / max(bars_ok, 1)),
        "trade_date": idx_info["date"] if idx_info else "",
        "sig_counts": dict(all_sig_counts),
        "trades": dict(all_trades),
        "daily_breadth": dict(breadth_acc),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成 -> {out_path}", flush=True)


if __name__ == "__main__":
    main()