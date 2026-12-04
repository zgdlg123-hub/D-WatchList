import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import core_v98 as v98

# ==================== V18.3 熊市防雷与胜率跃迁实验室（真6年2021~2026 · 宏观体制×个股单因子×4买法 · 0.30%严苛摩擦） ====================
FEE_SLIP_PCT = 0.30  # 0.20%双边费率 + 0.10%实盘滑点冲击成本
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
    """从最新分段向历史分段逐段无缝拼接（重叠区收盘价中位比值校准除权，零未来函数）"""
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


def _calc_index_regime_map(df: pd.DataFrame):
    """计算严格因果的指数多空体制特征：20日线、20日线5日斜率、60日季线、60日线10日斜率、量能"""
    if df.empty:
        return {}
    c = df["close"].to_numpy(dtype=float)
    a = df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = df["vol"].to_numpy(dtype=float)
    ma20 = v98.ma(c, 20)
    ma60 = v98.ma(c, 60)
    ma20_ref5 = v98.ref(ma20, 5)
    ma60_ref10 = v98.ref(ma60, 10)
    ma_a20 = v98.ma(a, 20)
    out = {}
    for i, d in enumerate(df["date"]):
        c_i = float(c[i])
        m20 = float(ma20[i]) if not np.isnan(ma20[i]) else c_i
        m60 = float(ma60[i]) if not np.isnan(ma60[i]) else c_i
        m20_p = float(ma20_ref5[i]) if not np.isnan(ma20_ref5[i]) else m20
        m60_p = float(ma60_ref10[i]) if not np.isnan(ma60_ref10[i]) else m60
        ma_ai = float(ma_a20[i]) if not np.isnan(ma_a20[i]) else float(a[i])
        out[d] = {
            "above20": bool(c_i >= m20),
            "ma20_up": bool(m20 >= m20_p * 0.999),
            "above60": bool(c_i >= m60),
            "ma60_up": bool(m60 >= m60_p * 0.998),
            "vol_ok": bool(float(a[i]) >= ma_ai * 0.92),
        }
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
    """严格因果 T+1 合规卖出结算（从 buy_idx + 1 起才允许卖出，至 end_idx）"""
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
    for k in range(buy_idx + 1, end_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if not s7_half:
            if ok <= stop45:
                s7_net = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT
                break
            if lk <= stop45 and hk < split30:
                s7_net = -4.5 - FEE_SLIP_PCT
                break
            if hk >= split30:
                s7_half = True
                s7_half_px = max(ok, split30)
                if hk >= tp70:
                    s7_net = ((s7_half_px + max(ok, tp70)) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT
                    break
        else:
            if ok <= be_px:
                s7_net = ((s7_half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT
                break
            if hk >= tp70:
                s7_net = ((s7_half_px + tp70) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT
                break
            if lk <= be_px:
                s7_net = ((s7_half_px + be_px) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT
                break
        if k == end_idx and (not _is_zt(k)):
            avg_ex = ((s7_half_px + ck) / 2.0) if s7_half else ck
            s7_net = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT
            break
    if s7_net is None:
        ck = float(C[end_idx])
        s7_net = (((s7_half_px + ck) / 2.0 if s7_half else ck) - entry) / entry * 100.0 - FEE_SLIP_PCT

    # 2) 卖10·T+5
    s10_be = (float(H[buy_idx]) >= arm25 and float(C[buy_idx]) >= arm_c05)
    s10_lock5 = (float(H[buy_idx]) >= arm60)
    s10_net = None
    for k in range(buy_idx + 1, end_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        floor_px = lock50 if s10_lock5 else (be_px if s10_be else stop45)
        if ok <= floor_px:
            s10_net = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT
            break
        if lk <= floor_px:
            s10_net = (floor_px - entry) / entry * 100.0 - FEE_SLIP_PCT
            break
        if hk >= arm60:
            s10_lock5 = True
            if ck <= lock50:
                s10_net = (lock50 - entry) / entry * 100.0 - FEE_SLIP_PCT
                break
        if hk >= arm25 and ck >= arm_c05:
            s10_be = True
        if k == end_idx and (not _is_zt(k)):
            s10_net = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT
            break
    if s10_net is None:
        s10_net = (float(C[end_idx]) - entry) / entry * 100.0 - FEE_SLIP_PCT

    return round(s7_net, 3), round(s10_net, 3)


def simulate_entries(O, H, L, C, i: int):
    """
    同根信号同步模拟 4 种严格因果、A股 T+1 合规买法（0.30%严苛摩擦）：
    1) M_DIP15   : T+1开盘[-3%,+1%]，踩昨收-1.5%买（当前标准）
    2) M_DIP05   : T+1开盘[-3%,+1%]，踩昨收-0.5%浅绿即买（降踏空与逆向选择）
    3) M_OPEN_GRN: T+1开盘[-2.5%,0%]，开盘价直接买（0踏空）
    4) M_TAIL_T0 : T0尾盘收盘价直接买，T+1起可卖（测试尾盘抢先手 vs 次日低吸）
    """
    n = len(C)
    if i + 2 >= n:
        return None
    sig_c = float(C[i])
    if sig_c <= 0:
        return None
    o1, l1 = float(O[i + 1]), float(L[i + 1])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    end_t1 = min(n - 1, i + 5)
    end_t0 = min(n - 1, i + 5)

    res = {"open_pct": open_pct}

    # 1) M_DIP15
    dip15 = round(sig_c * 0.985, 2)
    if -3.0 <= open_pct <= 1.0 and l1 <= dip15 + 1e-4:
        s7, s10 = _run_exit_t5(O, H, L, C, min(o1, dip15), i + 1, end_t1)
        res["M_DIP15"] = {"filled": True, "s7": s7, "s10": s10}
    else:
        res["M_DIP15"] = {"filled": False}

    # 2) M_DIP05
    dip05 = round(sig_c * 0.995, 2)
    if -3.0 <= open_pct <= 1.0 and l1 <= dip05 + 1e-4:
        s7, s10 = _run_exit_t5(O, H, L, C, min(o1, dip05), i + 1, end_t1)
        res["M_DIP05"] = {"filled": True, "s7": s7, "s10": s10}
    else:
        res["M_DIP05"] = {"filled": False}

    # 3) M_OPEN_GRN
    if -2.5 <= open_pct <= 0.0:
        s7, s10 = _run_exit_t5(O, H, L, C, o1, i + 1, end_t1)
        res["M_OPEN_GRN"] = {"filled": True, "s7": s7, "s10": s10}
    else:
        res["M_OPEN_GRN"] = {"filled": False}

    # 4) M_TAIL_T0
    s7_t0, s10_t0 = _run_exit_t5(O, H, L, C, sig_c, i, end_t0)
    res["M_TAIL_T0"] = {"filled": True, "s7": s7_t0, "s10": s10_t0}
    return res


def _make_empty_agg():
    return {
        "signals": 0,
        "filled": 0,
        "s7_wins": 0,
        "s7_sum": 0.0,
        "s7_win_sum": 0.0,
        "s7_loss_sum": 0.0,
        "s10_wins": 0,
        "s10_sum": 0.0,
        "s10_win_sum": 0.0,
        "s10_loss_sum": 0.0,
    }


def _record_agg(bucket: dict, sim: dict):
    bucket["signals"] += 1
    if not sim or not sim.get("filled"):
        return
    bucket["filled"] += 1
    s7, s10 = float(sim["s7"]), float(sim["s10"])
    if s7 > 0:
        bucket["s7_wins"] += 1
        bucket["s7_win_sum"] += s7
    else:
        bucket["s7_loss_sum"] += abs(s7)
    bucket["s7_sum"] += s7
    if s10 > 0:
        bucket["s10_wins"] += 1
        bucket["s10_win_sum"] += s10
    else:
        bucket["s10_loss_sum"] += abs(s10)
    bucket["s10_sum"] += s10


def audit_single_stock(q, idx_map, peer_maps, sh_reg, z1000_reg):
    sym = q["symbol"]
    df, has_real_amt = fetch_kline_true_5y(sym, qfq=True)
    if df.empty or len(df) < 120:
        return None, {}, 0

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
    dyn_liq = v98.calc_dynamic_liq_floor(mv)

    ma60_ref10 = v98.ref(s["ma60"], 10)
    ma20_ref5 = v98.ref(s["ma20"], 5)
    ref_zj1 = v98.ref(s["zj_flow"], 1)

    # 放宽后的「圆弧底 / 底部横盘低位启动」（V18.3 标准版，目标样本 100+ 笔）
    arc_raw = (
        s["normal_mb"] & (~s["zt"]) & (~s["big_press"]) & (~s["vol_hot"])
        & (s["lights"] >= 3) & (s["lights"] <= 4)
        & (s["pos_250"] <= 50.0) & (s["gain60"] <= 32.0)
        & (s["box_amp20"] <= 24.0)
        & (s["ma60"] >= np.nan_to_num(ma60_ref10, nan=0.0) * 0.990)
        & (s["scr"] <= 15.0) & (s["bot_support"] >= 26.0)
        & (C > O) & s["vwap_hold"]
        & (s["pct"] >= 2.8) & (s["pct"] <= 7.5)
        & (s["upper_shd"] < 0.22)
        & (s["vr5"] >= 1.15) & (s["vr5"] <= 2.30)
        & (s["turn"] >= 1.8) & (s["turn"] <= 7.5)
        & (C >= np.nan_to_num(s["ref_h10"], nan=0.0) * 0.990)
        & (s["zj_flow"] > np.nan_to_num(ref_zj1, nan=-999.0))
    )
    arc_sig = v98.tdx_filter(arc_raw, 5)

    local_stats = defaultdict(_make_empty_agg)
    local_trades = defaultdict(list)

    for i in range(65, n - 5):
        d_str = dates[i]
        yr = str(d_str)[:4]
        if yr < "2021":
            continue
        if bool(s["zt"][i]) or float(C[i]) < 2.2 or float(s["est_amt"][i]) < dyn_liq:
            continue
        if v98._has_common_fatal_risk(s, i):
            continue

        half_lbl = "前3年(21-23熊震)" if yr <= "2023" else "后3年(24-26轮动)"
        sr = sh_reg.get(d_str) or {"above20": True, "ma20_up": True, "above60": True, "ma60_up": True, "vol_ok": True}
        zr = z1000_reg.get(d_str) or sr

        # === 5大严格因果宏观体制闸门（专攻切净 2022~2023 熊市死猫跳！）===
        g1_dual20 = sr["above20"] and zr["above20"]
        g2_dual20_slope = g1_dual20 and sr["ma20_up"] and zr["ma20_up"]
        g3_dual20_any60 = g1_dual20 and (sr["above60"] or zr["above60"])
        g4_dual60 = g1_dual20 and sr["above60"] and zr["above60"]
        g5_dual20_vol = g1_dual20 and sr["vol_ok"] and zr["ma20_up"]

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        pct_v = float(s["pct"][i]) if not np.isnan(s["pct"][i]) else 0.0
        win_v = float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0
        box_v = float(s["box_amp20"][i]) if not np.isnan(s["box_amp20"][i]) else 25.0
        aid_v = float(s["alpha_id"][i]) if not np.isnan(s["alpha_id"][i]) else 0.0
        ma60_i = float(s["ma60"][i]) if not np.isnan(s["ma60"][i]) else 0.0
        ma60_p = float(ma60_ref10[i]) if not np.isnan(ma60_ref10[i]) else ma60_i
        ma20_i = float(s["ma20"][i]) if not np.isnan(s["ma20"][i]) else 0.0
        ma20_p = float(ma20_ref5[i]) if not np.isnan(ma20_ref5[i]) else ma20_i

        stk_flat60 = (ma60_i > 0) and (ma60_i >= ma60_p * 0.992)
        stk_ma20_up = (ma20_i > 0) and (ma20_i >= ma20_p * 0.998)
        no_press = (not bool(s["big_press"][i]))
        vr_11_20 = (1.1 <= vr5 <= 2.0)

        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        tu_cnt = int(s["m_tu"][i]) + int(s["zj_tu"][i]) + int(s["rs_tu"][i])
        xi_cnt = int(s["m_xi"][i]) + int(s["zj_xi"][i]) + int(s["rs_xi"][i])

        # 基础四大形态（未加宏观闸门，用于统一加闸门对照）
        is_low_qi = no_press and (qi_cnt >= 2) and (3 <= ln <= 4) and vr_11_20 and (not prev_di2)
        is_di_qi = no_press and (qi_cnt >= 2) and prev_di2 and (3 <= ln <= 4) and vr_11_20
        is_xi_4l = no_press and (xi_cnt == 2) and (ln == 4)
        is_tu_str = no_press and (tu_cnt >= 2) and (ln == 6) and (vr_11_20 or vr5 >= 3.0)
        is_quad = is_low_qi or is_di_qi or is_xi_4l or is_tu_str
        is_arc = bool(arc_sig[i])

        if not (is_quad or is_arc):
            continue

        sims = simulate_entries(O, H, L, C, i)
        if not sims:
            continue
        sim15 = sims["M_DIP15"]

        def _log_strat(sk, sim_obj):
            _record_agg(local_stats[f"STRAT|{sk}"], sim_obj)
            _record_agg(local_stats[f"HALF|{sk}|{half_lbl}"], sim_obj)
            _record_agg(local_stats[f"YEAR|{sk}|{yr}"], sim_obj)
            if sim_obj.get("filled"):
                local_trades[sk].append([d_str, sim_obj["s7"], sim_obj["s10"]])

        # === 模块 1：5 大宏观体制闸门对「四核总组合」与「低灯启」的熊市排雷效果 ===
        if is_quad:
            if g1_dual20:
                _log_strat("QUAD_G1_DUAL20", sim15)
            if g2_dual20_slope:
                _log_strat("QUAD_G2_SLOPE", sim15)
            if g3_dual20_any60:
                _log_strat("QUAD_G3_ANY60", sim15)
            if g4_dual60:
                _log_strat("QUAD_G4_DUAL60", sim15)
            if g5_dual20_vol:
                _log_strat("QUAD_G5_VOL", sim15)
            if g1_dual20 and stk_flat60:
                _log_strat("QUAD_G1_FLAT60", sim15)
            if g3_dual20_any60 and stk_flat60:
                _log_strat("QUAD_G3_FLAT60", sim15)

        if is_low_qi:
            if g1_dual20:
                _log_strat("LOWQI_G1_DUAL20", sim15)
            if g2_dual20_slope:
                _log_strat("LOWQI_G2_SLOPE", sim15)
            if g3_dual20_any60:
                _log_strat("LOWQI_G3_ANY60", sim15)
            if g4_dual60:
                _log_strat("LOWQI_G4_DUAL60", sim15)
            if g1_dual20 and stk_flat60:
                _log_strat("LOWQI_G1_FLAT60", sim15)

        if is_di_qi and g3_dual20_any60:
            _log_strat("DIQI_G3_ANY60", sim15)
        if is_xi_4l and g3_dual20_any60:
            _log_strat("XI4L_G3_ANY60", sim15)
        if is_tu_str and g3_dual20_any60:
            _log_strat("TU6L_G3_ANY60", sim15)
        if is_arc and g1_dual20:
            _log_strat("ARC_G1_DUAL20", sim15)
        if is_arc and g3_dual20_any60:
            _log_strat("ARC_G3_ANY60", sim15)

        # === 模块 2：4 种买法正面 PK（在 QUAD_G3_ANY60 和 LOWQI_G1_DUAL20 上验证是否存在逆向选择）===
        if is_quad and g3_dual20_any60:
            for mk in ("M_DIP15", "M_DIP05", "M_OPEN_GRN", "M_TAIL_T0"):
                _record_agg(local_stats[f"ENTRY|QUAD_G3|{mk}"], sims[mk])
                _record_agg(local_stats[f"ENTRY_H|QUAD_G3|{mk}|{half_lbl}"], sims[mk])
        if is_low_qi and g1_dual20:
            for mk in ("M_DIP15", "M_DIP05", "M_OPEN_GRN", "M_TAIL_T0"):
                _record_agg(local_stats[f"ENTRY|LOWQI_G1|{mk}"], sims[mk])
                _record_agg(local_stats[f"ENTRY_H|LOWQI_G1|{mk}|{half_lbl}"], sims[mk])

        # === 模块 3：个股 K 线单因子归因切片（在 QUAD_G1_DUAL20 220+ 笔大样本上，绝不盲猜）===
        if is_quad and g1_dual20:
            f_ma60 = "60线走平向上" if stk_flat60 else "60线向下反抽"
            f_ma20 = "20线走平向上" if stk_ma20_up else "20线向下"
            f_box = "窄幅<=18%" if box_v <= 18.0 else ("中幅18~28%" if box_v <= 28.0 else "宽幅>28%")
            f_pct = "温和<5.5%" if pct_v < 5.5 else ("强阳5.5~7.5%" if pct_v <= 7.5 else "大阳>7.5%")
            f_win = "低获利<35%" if win_v < 35.0 else ("中锁筹35~65%" if win_v <= 65.0 else "高获利>65%")
            f_aid = "低超额<1.5%" if aid_v < 1.5 else ("中超额1.5~3.5%" if aid_v <= 3.5 else "强超额>3.5%")
            op = sims["open_pct"]
            f_op = "低开(-3~-1%)" if (-3.0 <= op < -1.0) else ("微绿(-1~0%)" if (-1.0 <= op <= 0.0) else ("微红(0~+1%)" if (0.0 < op <= 1.0) else "超窗"))

            for f_name, f_val in (
                ("MA60斜率", f_ma60),
                ("MA20斜率", f_ma20),
                ("20日振幅", f_box),
                ("当日涨幅", f_pct),
                ("筹码获利盘", f_win),
                ("独立超额", f_aid),
                ("次日开盘", f_op),
            ):
                if f_val == "超窗":
                    continue
                _record_agg(local_stats[f"FAC|{f_name}|{f_val}"], sim15)
                _record_agg(local_stats[f"FAC_H|{f_name}|{f_val}|{half_lbl}"], sim15)

    return dict(local_stats), dict(local_trades), n


def merge_agg_into(target: dict, src: dict):
    for k, v in src.items():
        if k not in target:
            target[k] = _make_empty_agg()
        t = target[k]
        for fld in ("signals", "filled", "s7_wins", "s10_wins"):
            t[fld] += int(v[fld])
        for fld in ("s7_sum", "s7_win_sum", "s7_loss_sum", "s10_sum", "s10_win_sum", "s10_loss_sum"):
            t[fld] += float(v[fld])


def main():
    parser = argparse.ArgumentParser(description="V18.3 熊市防雷与胜率跃迁实验室（真6年）")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    print(f"🚀 启动 V18.3 熊市防雷与胜率跃迁实验室 | 分片 {args.shard_idx + 1}/{args.shard_total} | 摩擦={FEE_SLIP_PCT}%", flush=True)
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

    print(f"📊 合规非亏主板股: {len(valid_list)} 只 | 本分片: {len(shard_stocks)} 只", flush=True)

    total_stats = {}
    total_trades = defaultdict(list)
    done_cnt = bars_total = bars_ok = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(audit_single_stock, q, idx_map, peer_maps, sh_reg, z1000_reg) for q in shard_stocks]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                st_res, tr_res, n_bars = fut.result()
                if n_bars > 0:
                    bars_total += n_bars
                    bars_ok += 1
                if st_res:
                    merge_agg_into(total_stats, st_res)
                if tr_res:
                    for sk, arr in tr_res.items():
                        total_trades[sk].extend(arr)
            except Exception:
                pass
            if done_cnt % 80 == 0 or done_cnt == len(shard_stocks):
                print(f"进度：{done_cnt}/{len(shard_stocks)} | 均K线：{int(bars_total / max(bars_ok, 1))} 根", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V18.3_REGIME_FACTOR_6Y",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "avg_bars": int(bars_total / max(bars_ok, 1)),
        "trade_date": idx_info["date"] if idx_info else "",
        "stats": total_stats,
        "trades": dict(total_trades),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成 -> {out_path}", flush=True)


if __name__ == "__main__":
    main()