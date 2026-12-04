import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import core_v98 as v98

# ==================== V18.6 20人专家委员会收益放大器实验室（真6年2021~2026） ====================
# 在 V18.5 四核（75.6%胜率 / 10万→24.38万 / -4.9%回撤）底座上，零过拟合主攻 4 大收益放大杠杆：
# 1) 第9号(波段防卖飞) + 第10号(滑点摩擦)：同根信号实测 4 组卖法
#    - s7     : 原版卖7·T+5（+3%卖半 / 余半保本+7%清 / T+5清）
#    - s10    : 原版卖10·T+5（+2.5%抬保本 / +6%锁+5% / T+5清）
#    - s7_fly : 卖7·余半不封顶追龙（+3%先卖半锁利润，余半取消+7%封顶，涨破+6%抬+4%/破+10%抬+7.5%/破+15%抬+12%，T+5后站稳MA5沿5日线滚到T+12！）
#    - s10_fly: 卖10·主升防卖飞（全仓沿阶梯移动锁利+5%/+8%/+12%，T+5若盈>=+5%且站稳MA5沿5日线滚到T+12！）
# 2) 第4号(板块轮动) + 第18号(截面广度)：记录个股横截面相对强度(rs_peer / rs_peer5)，在同日多票抢仓时优先打主线领涨龙头
# 3) 第8号(凯利风控) + 第17号(资金曲线)：在合并器直接压测 3仓稳健 vs 2仓集中火力(SS60%/SS70%/SS80%) + 空仓期逆回购无风险底息
# =============================================================================================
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


def _run_exits_v186(O, H, L, C, MA5, entry: float, buy_idx: int, t5_idx: int, max_idx: int):
    """严格因果、遵守A股T+1、无偷价、含0.30%严苛摩擦的 4 组卖法模拟器"""
    stop45 = round(entry * 0.955, 2)
    be_px = round(entry * 1.002, 2)
    split30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    arm25 = round(entry * 1.025, 2)
    arm_c05 = round(entry * 1.005, 2)
    arm60 = round(entry * 1.060, 2)
    lock50 = round(entry * 1.050, 2)
    lock40 = round(entry * 1.040, 2)
    arm100 = round(entry * 1.100, 2)
    lock75 = round(entry * 1.075, 2)
    lock80 = round(entry * 1.080, 2)
    arm150 = round(entry * 1.150, 2)
    lock120 = round(entry * 1.120, 2)

    def _is_zt(k):
        pc = float(C[k - 1])
        if pc <= 0:
            return False
        ck, hk = float(C[k]), float(H[k])
        return ((ck - pc) / pc >= 0.095) and (abs(ck - hk) <= max(0.015, ck * 0.002))

    # --- 1) s7 (原版卖7·T+5) ---
    half = False
    half_px = 0.0
    s7_net, s7_ex = None, t5_idx
    for k in range(buy_idx + 1, t5_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if not half:
            if ok <= stop45:
                s7_net, s7_ex = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= stop45 and hk < split30:
                s7_net, s7_ex = -4.5 - FEE_SLIP_PCT, k
                break
            if hk >= split30:
                half = True
                half_px = max(ok, split30)
                if hk >= tp70:
                    s7_net, s7_ex = ((half_px + max(ok, tp70)) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                    break
        else:
            if ok <= be_px:
                s7_net, s7_ex = ((half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if hk >= tp70:
                s7_net, s7_ex = ((half_px + tp70) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= be_px:
                s7_net, s7_ex = ((half_px + be_px) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        if k == t5_idx and (not _is_zt(k)):
            avg_ex = ((half_px + ck) / 2.0) if half else ck
            s7_net, s7_ex = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
    if s7_net is None:
        ck = float(C[t5_idx])
        s7_net = (((half_px + ck) / 2.0 if half else ck) - entry) / entry * 100.0 - FEE_SLIP_PCT

    # --- 2) s10 (原版卖10·T+5) ---
    s10_be = (float(H[buy_idx]) >= arm25 and float(C[buy_idx]) >= arm_c05)
    s10_lock5 = (float(H[buy_idx]) >= arm60)
    s10_net, s10_ex = None, t5_idx
    for k in range(buy_idx + 1, t5_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        fl = lock50 if s10_lock5 else (be_px if s10_be else stop45)
        if ok <= fl:
            s10_net, s10_ex = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if lk <= fl:
            s10_net, s10_ex = (fl - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if hk >= arm60:
            s10_lock5 = True
            if ck <= lock50:
                s10_net, s10_ex = (lock50 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        if hk >= arm25 and ck >= arm_c05:
            s10_be = True
        if k == t5_idx and (not _is_zt(k)):
            s10_net, s10_ex = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
    if s10_net is None:
        s10_net = (float(C[t5_idx]) - entry) / entry * 100.0 - FEE_SLIP_PCT

    # --- 3) s7_fly (卖7·余半不封顶 + T+5站稳MA5追龙至T+12) ---
    f_half = False
    f_half_px = 0.0
    rem_floor = stop45
    s7f_net, s7f_ex = None, max_idx
    for k in range(buy_idx + 1, max_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        ma5_k = float(MA5[k]) if not np.isnan(MA5[k]) else ck
        is_zt = _is_zt(k)

        if not f_half:
            if ok <= stop45:
                s7f_net, s7f_ex = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= stop45 and hk < split30:
                s7f_net, s7f_ex = -4.5 - FEE_SLIP_PCT, k
                break
            if hk >= split30:
                f_half = True
                f_half_px = max(ok, split30)
                rem_floor = be_px
                if hk >= arm150:
                    rem_floor = max(rem_floor, lock120)
                elif hk >= arm100:
                    rem_floor = max(rem_floor, lock75)
                elif hk >= arm60:
                    rem_floor = max(rem_floor, lock40)
        else:
            if ok <= rem_floor:
                s7f_net, s7f_ex = ((f_half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= rem_floor:
                s7f_net, s7f_ex = ((f_half_px + rem_floor) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
            if hk >= arm150:
                rem_floor = max(rem_floor, lock120)
            elif hk >= arm100:
                rem_floor = max(rem_floor, lock75)
            elif hk >= arm60:
                rem_floor = max(rem_floor, lock40)

        if k == t5_idx and (not is_zt):
            if (not f_half) or (ck < entry * 1.040) or (ck < ma5_k):
                avg_ex = ((f_half_px + ck) / 2.0) if f_half else ck
                s7f_net, s7f_ex = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        elif k > t5_idx:
            if (not is_zt) and ((ck < ma5_k) or (k == max_idx)):
                avg_ex = ((f_half_px + ck) / 2.0) if f_half else ck
                s7f_net, s7f_ex = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break

    if s7f_net is None:
        ck = float(C[max_idx])
        s7f_net = (((f_half_px + ck) / 2.0 if f_half else ck) - entry) / entry * 100.0 - FEE_SLIP_PCT

    # --- 4) s10_fly (卖10·全仓阶梯防卖飞 + T+5站稳MA5追龙至T+12) ---
    fl10 = stop45
    if float(H[buy_idx]) >= arm60:
        fl10 = lock50
    elif float(H[buy_idx]) >= arm25 and float(C[buy_idx]) >= arm_c05:
        fl10 = be_px
    s10f_net, s10f_ex = None, max_idx
    for k in range(buy_idx + 1, max_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        ma5_k = float(MA5[k]) if not np.isnan(MA5[k]) else ck
        is_zt = _is_zt(k)

        if ok <= fl10:
            s10f_net, s10f_ex = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if lk <= fl10:
            s10f_net, s10f_ex = (fl10 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break

        if hk >= arm150:
            fl10 = max(fl10, lock120)
        elif hk >= arm100:
            fl10 = max(fl10, lock80)
        elif hk >= arm60:
            fl10 = max(fl10, lock50)
        elif hk >= arm25 and ck >= arm_c05:
            fl10 = max(fl10, be_px)

        if k == t5_idx and (not is_zt):
            if (ck < entry * 1.050) or (ck < ma5_k):
                s10f_net, s10f_ex = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        elif k > t5_idx:
            if (not is_zt) and ((ck < ma5_k) or (k == max_idx)):
                s10f_net, s10f_ex = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break

    if s10f_net is None:
        s10f_net = (float(C[max_idx]) - entry) / entry * 100.0 - FEE_SLIP_PCT

    return (
        round(s7_net, 3), int(s7_ex),
        round(s10_net, 3), int(s10_ex),
        round(s7f_net, 3), int(s7f_ex),
        round(s10f_net, 3), int(s10f_ex),
    )


def simulate_entry_v186(O, H, L, C, MA5, dates, i: int, dip_ratio: float = 0.995):
    n = len(C)
    if i + 12 >= n:
        return None
    sig_c = float(C[i])
    if sig_c <= 0:
        return None
    o1, l1 = float(O[i + 1]), float(L[i + 1])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    dip_px = round(sig_c * dip_ratio, 2)
    if not (-3.0 <= open_pct <= 1.0) or l1 > dip_px + 1e-4:
        return None
    entry = min(o1, dip_px)
    s7, s7e, s10, s10e, s7f, s7fe, s10f, s10fe = _run_exits_v186(
        O, H, L, C, MA5, entry, buy_idx=i + 1, t5_idx=i + 5, max_idx=i + 12
    )
    return {
        "ed": dates[i + 1],
        "s7": [s7, dates[s7e]],
        "s10": [s10, dates[s10e]],
        "s7_fly": [s7f, dates[s7fe]],
        "s10_fly": [s10f, dates[s10fe]],
    }


def audit_single_stock(q, idx_map, peer_maps, sh_reg, z1000_reg):
    sym = q["symbol"]
    code = str(q["code"]).strip()
    df, has_real_amt = fetch_kline_true_5y(sym, qfq=True)
    if df.empty or len(df) < 120:
        return [], {}, 0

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
    O, H, L, C, MA5 = s["O"], s["H"], s["L"], s["C"], s["ma5"]
    dates = s["dates"]
    pct_arr = s["pct"]
    dyn_liq = v98.calc_dynamic_liq_floor(mv)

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

    ma_amt20 = v98.ma(s["est_amt"], 20)
    h120 = s["h120"]
    events = []

    for i in range(65, n - 12):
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
        if not (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])):
            continue
        if bool(s["big_press"][i]):
            continue

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        vr_11_20 = (1.1 <= vr5 <= 2.0)

        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        tu_cnt = int(s["m_tu"][i]) + int(s["zj_tu"][i]) + int(s["rs_tu"][i])
        xi_cnt = int(s["m_xi"][i]) + int(s["zj_xi"][i]) + int(s["rs_xi"][i])

        is_low_qi = (qi_cnt >= 2) and (3 <= ln <= 4) and vr_11_20 and (not prev_di2)
        is_di_qi = (qi_cnt >= 2) and prev_di2 and (3 <= ln <= 4) and vr_11_20
        is_xi_4l = (xi_cnt == 2) and (ln == 4)
        is_tu_6l = (tu_cnt >= 2) and (ln == 6) and (vr_11_20 or vr5 >= 3.0)

        if not (is_low_qi or is_di_qi or is_xi_4l or is_tu_6l):
            continue

        sim = simulate_entry_v186(O, H, L, C, MA5, dates, i, dip_ratio=0.995)
        if not sim:
            continue

        eng = "LOW_QI" if is_low_qi else ("TU_6L" if is_tu_6l else ("DI_TO_QI" if is_di_qi else "XI_4L"))
        amt20_i = float(ma_amt20[i]) if not np.isnan(ma_amt20[i]) else float(s["est_amt"][i])
        h120_i = float(h120[i]) if not np.isnan(h120[i]) else ci
        no_distress = (ci >= 3.0) and (amt20_i >= 50000000.0) and (ci >= h120_i * 0.55)

        win_v = float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0
        box_v = float(s["box_amp20"][i]) if not np.isnan(s["box_amp20"][i]) else 22.0
        aid_v = float(s["alpha_id"][i]) if not np.isnan(s["alpha_id"][i]) else 0.0
        scr_v = float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 15.0
        rs_peer = float(s["rs_peer"][i]) if not np.isnan(s["rs_peer"][i]) else 0.0
        rs_peer5 = float(s["rs_peer5"][i]) if not np.isnan(s["rs_peer5"][i]) else 0.0

        win65 = (win_v <= 65.0)
        box18 = (box_v >= 18.0)
        mid_aid = (1.5 <= aid_v <= 3.5)

        sc_base = 60.0 + (18.0 if eng == "LOW_QI" else (14.0 if eng == "TU_6L" else (12.0 if eng == "DI_TO_QI" else 8.0)))
        if win65:
            sc_base += 8.0
        if box18:
            sc_base += 5.0
        if mid_aid:
            sc_base += 5.0
        sc_base += max(0.0, 15.0 - scr_v) * 0.4

        sc_rs = sc_base + float(np.clip(rs_peer, -5.0, 15.0)) * 0.6 + float(np.clip(rs_peer5, -3.0, 10.0)) * 0.5
        eng_base_prio = {"LOW_QI": 300.0, "TU_6L": 200.0, "DI_TO_QI": 150.0, "XI_4L": 50.0}[eng]
        sc_prio = eng_base_prio + float(np.clip(rs_peer, -5.0, 15.0))

        if eng == "LOW_QI":
            tier = "SS"
        elif eng in ("TU_6L", "DI_TO_QI"):
            tier = "S"
        else:
            tier = "A"

        events.append({
            "sd": d_str,
            "ed": sim["ed"],
            "c": code,
            "eng": eng,
            "tier": tier,
            "sc_base": round(sc_base, 1),
            "sc_rs": round(sc_rs, 1),
            "sc_prio": round(sc_prio, 1),
            "nd": 1 if no_distress else 0,
            "w65": 1 if win65 else 0,
            "exits": {
                "s7": sim["s7"],
                "s10": sim["s10"],
                "s7_fly": sim["s7_fly"],
                "s10_fly": sim["s10_fly"],
            },
        })

    return events, daily_br, n


def main():
    parser = argparse.ArgumentParser(description="V18.6 20人专家委员会收益放大器实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    print(f"🚀 启动 V18.6 收益放大器实验室 | 分片 {args.shard_idx + 1}/{args.shard_total} | 摩擦={FEE_SLIP_PCT}%", flush=True)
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

    all_events = []
    breadth_acc = defaultdict(lambda: [0, 0, 0, 0])
    done_cnt = bars_total = bars_ok = 0

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(audit_single_stock, q, idx_map, peer_maps, sh_reg, z1000_reg) for q in shard_stocks]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                evs, br_map, n_bars = fut.result()
                if n_bars > 0:
                    bars_total += n_bars
                    bars_ok += 1
                if evs:
                    all_events.extend(evs)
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
        "version": "V18.6_PROFIT_AMPLIFIER_6Y",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "avg_bars": int(bars_total / max(bars_ok, 1)),
        "trade_date": idx_info["date"] if idx_info else "",
        "events": all_events,
        "daily_breadth": dict(breadth_acc),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成（事件 {len(all_events)} 条）-> {out_path}", flush=True)


if __name__ == "__main__":
    main()