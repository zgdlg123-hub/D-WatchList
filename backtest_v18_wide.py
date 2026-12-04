import argparse
import datetime
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import core_v98 as v98

# ==================== V18.2 真5.5年全牛熊关键词定位实验室（腾讯3段无缝拼接 · 6分片并行 · 0.30%严苛摩擦） ====================
FEE_SLIP_PCT = 0.30  # 0.20%双边费率 + 0.10%滑点冲击成本
OUT_DIR = "bt_wide_shards"

# 腾讯单次接口硬上限约640根K线（~2.6年），拆3段带1个月重叠区拉取并用收盘价比率精准前复权无缝拼接 -> 100%稳定拿满 2020-07 ~ 2026-12（~1500根）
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
    """
    从最新分段向历史分段逐段无缝拼接（仅用重叠区间真实收盘价比值校准除权除息系数，零未来函数）：
    确保任何送转/分红都不产生跳空假缺口，且严格对齐最新一段现价坐标。
    """
    valid = [d.sort_values("date").drop_duplicates("date").reset_index(drop=True) for d in dfs if d is not None and not d.empty]
    if not valid:
        return pd.DataFrame()
    acc = valid[-1].copy()
    for prev_df in reversed(valid[:-1]):
        older = prev_df.copy()
        overlap = set(older["date"]).intersection(set(acc["date"]))
        if overlap:
            ov_dates = sorted(overlap)
            ratios = []
            acc_map = dict(zip(acc["date"], acc["close"]))
            old_map = dict(zip(older["date"], older["close"]))
            for od in ov_dates:
                c_new, c_old = float(acc_map.get(od, 0.0)), float(old_map.get(od, 0.0))
                if c_new > 0 and c_old > 0:
                    ratios.append(c_new / c_old)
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
    """优先走3段腾讯拼接（稳定100%拿满2021~2026完整5.5年），避免海外节点东财被封后回退到640根短K线"""
    chunks = [_fetch_qq_chunk(symbol, s_d, e_d, qfq=qfq) for s_d, e_d in QQ_DATE_CHUNKS]
    df = stitch_qfq_chunks(chunks)
    return df, False


def build_index_map_5y():
    df, _ = fetch_kline_true_5y("sh000001", qfq=False)
    if df.empty:
        return {}, None, {}
    c = df["close"].to_numpy(dtype=float)
    a = df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = df["vol"].to_numpy(dtype=float)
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
    idx_map = {}
    sh_bull_map = {}
    for i, d in enumerate(df["date"]):
        idx_map[d] = (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
        sh_bull_map[d] = bool(bull[i])
    info = {"date": df["date"].iloc[-1], "bars": len(df), "start": df["date"].iloc[0]}
    return idx_map, info, sh_bull_map


def preload_peers_5y():
    peer_maps = {}
    for sym, nm in v98.PEER_BENCHMARKS:
        df, _ = fetch_kline_true_5y(sym, qfq=False)
        if not df.empty:
            peer_maps[sym] = (nm, {d: float(c) for d, c in zip(df["date"], df["close"]) if c > 0})
    return peer_maps


def _build_ma20_bull_map(date_close_pairs):
    pairs = sorted((d, float(c)) for d, c in date_close_pairs if c and float(c) > 0)
    closes = [c for _, c in pairs]
    out = {}
    for idx, (d, c) in enumerate(pairs):
        out[d] = True if idx < 19 else (c >= sum(closes[idx - 19:idx + 1]) / 20.0)
    return out


def _simulate_t5(O, H, L, C, i: int, dip_ratio: float = 0.985, open_hi_pct: float = 1.0):
    """严格因果对称 T+5 交易模拟（零偷价、遵守T+1、含0.30%严苛摩擦）"""
    n = len(C)
    if i + 1 >= n:
        return None
    sig_c = float(C[i])
    if sig_c <= 0:
        return None

    dip_px = round(sig_c * dip_ratio, 2)
    o1, l1 = float(O[i + 1]), float(L[i + 1])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    if open_pct < -3.0 or open_pct > open_hi_pct:
        return {"filled": False, "skip": "OPEN_OUT"}
    if l1 > dip_px + 1e-4:
        return {"filled": False, "skip": "MISS_DIP"}

    entry = min(o1, dip_px)
    stop45 = round(entry * 0.955, 2)
    be_px = round(entry * 1.002, 2)
    split30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    arm25 = round(entry * 1.025, 2)
    arm_c05 = round(entry * 1.005, 2)
    arm60 = round(entry * 1.060, 2)
    lock50 = round(entry * 1.050, 2)
    end_idx = min(n - 1, i + 5)

    def _is_zt(k):
        pc = float(C[k - 1])
        if pc <= 0:
            return False
        ck, hk = float(C[k]), float(H[k])
        return ((ck - pc) / pc >= 0.095) and (abs(ck - hk) <= max(0.015, ck * 0.002))

    # --- 1) 卖7·T+5 ---
    s7_half = False
    s7_half_px = 0.0
    s7_net = None
    for k in range(i + 2, end_idx + 1):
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

    # --- 2) 卖10·T+5 ---
    s10_be = (float(H[i + 1]) >= arm25 and float(C[i + 1]) >= arm_c05)
    s10_lock5 = (float(H[i + 1]) >= arm60)
    s10_net = None
    for k in range(i + 2, end_idx + 1):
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

    return {
        "filled": True,
        "s7": round(s7_net, 3),
        "s10": round(s10_net, 3),
        "is_green_open": bool(open_pct <= 0.0),
    }


def _make_empty_agg():
    return {
        "signals": 0,
        "filled": 0,
        "skip_open": 0,
        "miss_dip": 0,
        "s7_wins": 0,
        "s7_sum": 0.0,
        "s7_win_sum": 0.0,
        "s7_loss_sum": 0.0,
        "s10_wins": 0,
        "s10_sum": 0.0,
        "s10_win_sum": 0.0,
        "s10_loss_sum": 0.0,
        "grn_filled": 0,
        "grn_s7_wins": 0,
        "grn_s7_sum": 0.0,
    }


def _record_agg(bucket: dict, sim: dict):
    bucket["signals"] += 1
    if not sim["filled"]:
        if sim.get("skip") == "OPEN_OUT":
            bucket["skip_open"] += 1
        else:
            bucket["miss_dip"] += 1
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
    if sim.get("is_green_open"):
        bucket["grn_filled"] += 1
        if s7 > 0:
            bucket["grn_s7_wins"] += 1
        bucket["grn_s7_sum"] += s7


def audit_single_stock(q, idx_map, peer_maps, sh_bull_map, z1000_bull_map):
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

    # 新增：合理放宽后的「圆弧底/底部横盘低位启动」（目标：有统计意义的样本量 + 高安全垫）
    ref_zj1 = v98.ref(s["zj_flow"], 1)
    arc_raw = (
        s["normal_mb"] & (~s["zt"]) & (~s["big_press"]) & (~s["vol_hot"])
        & (s["lights"] >= 3) & (s["lights"] <= 4)
        & (s["pos_250"] <= 48.0) & (s["gain60"] <= 30.0)
        & (s["box_amp20"] <= 22.0) & (s["ma_glue"] <= 12.0)
        & (s["scr"] <= 14.5) & (s["bot_support"] >= 30.0)
        & (C > O) & s["vwap_hold"]
        & (s["pct"] >= 3.0) & (s["pct"] <= 7.5)
        & (s["upper_shd"] < 0.22)
        & (s["vr5"] >= 1.15) & (s["vr5"] <= 2.20)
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
            continue  # 2020下半年仅用于均线与筹码预热，2021-01-01 起正式计入真6年牛熊审计
        if bool(s["zt"][i]) or float(C[i]) < 2.2 or float(s["est_amt"][i]) < dyn_liq:
            continue
        if v98._has_common_fatal_risk(s, i):
            continue

        half_lbl = "前3年(21-23熊震)" if yr <= "2023" else "后3年(24-26轮动)"
        sh_ok = bool(sh_bull_map.get(d_str, True))
        z1000_ok = bool(z1000_bull_map.get(d_str, sh_ok))
        dual_ok = sh_ok and z1000_ok
        mkt_lbl = "双20线上" if dual_ok else ("仅上证20线上" if sh_ok else "20线下")

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        p250 = float(s["pos_250"][i]) if not np.isnan(s["pos_250"][i]) else 50.0
        scr_v = float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 20.0
        bs_v = float(s["bot_support"][i]) if not np.isnan(s["bot_support"][i]) else 30.0
        ushd = float(s["upper_shd"][i]) if not np.isnan(s["upper_shd"][i]) else 0.3
        pct_v = float(s["pct"][i]) if not np.isnan(s["pct"][i]) else 0.0
        no_press = (not bool(s["big_press"][i]))
        vr_11_20 = (1.1 <= vr5 <= 2.0)
        vr_11_30 = (1.1 <= vr5 <= 3.0)

        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        tu_cnt = int(s["m_tu"][i]) + int(s["zj_tu"][i]) + int(s["rs_tu"][i])
        xi_cnt = int(s["m_xi"][i]) + int(s["zj_xi"][i]) + int(s["rs_xi"][i])

        matched = []

        # --- A组：V18.0 原版基准（全天候，用于标尺）---
        if qi_cnt >= 2 and (3 <= ln <= 4) and vr_11_30 and (not prev_di2):
            matched.append("BASE_LOW_QI")
        if qi_cnt >= 2 and prev_di2 and (3 <= ln <= 5) and vr_11_30:
            matched.append("BASE_DI_TO_QI")
        if tu_cnt >= 2:
            matched.append("BASE_KW_TU")

        # --- B组：V18.2 四核精准定位矩阵（核心升级：上证20日线总闸 + 避半年年线压制）---
        hit_quad = False
        if sh_ok and no_press:
            # 1) 👑 低灯启家族
            if qi_cnt >= 2 and (3 <= ln <= 4) and vr_11_20 and (not prev_di2):
                matched.append("V182_LOW_QI_SH20")
                hit_quad = True
                if dual_ok:
                    matched.append("V182_LOW_QI_DUAL20")
                if qi_cnt >= 3:
                    matched.append("V182_LOW_QI_3C")
                if p250 <= 50.0 and scr_v <= 13.5 and bs_v >= 30.0 and ushd < 0.15:
                    matched.append("V182_LOW_QI_CLEAN")

            # 2) 🔥 底→启家族
            if qi_cnt >= 2 and prev_di2 and (3 <= ln <= 4) and vr_11_20:
                matched.append("V182_DI_TO_QI_SH20")
                hit_quad = True
                if scr_v <= 13.5 and ushd < 0.15 and pct_v >= 4.2:
                    matched.append("V182_DI_TO_QI_CLEAN")

            # 3) 💧 低灯吸家族（验证4灯2图 vs 4灯全量）
            if xi_cnt >= 2 and ln == 4:
                matched.append("V182_LOW_XI_4L_ALL")
                if xi_cnt == 2:
                    matched.append("V182_LOW_XI_4L_2C")
                    hit_quad = True

            # 4) 🚀 6灯强突家族（挖掉2~3x假突破坑）
            if tu_cnt >= 2 and ln == 6 and (vr_11_20 or vr5 >= 3.0):
                matched.append("V182_TU_STRONG_SH20")
                hit_quad = True

            # 5) 🌙 圆弧底 / 底部横盘启动（放宽后验证样本与胜率）
            if bool(arc_sig[i]):
                matched.append("V182_ARC_BOT")

        if hit_quad:
            matched.append("V182_PORTFOLIO_QUAD")

        # 市场环境对照（无大盘闸门，用于验证 2021~2026 真5.5年下 双20线 vs 仅上证20线 vs 20线下）
        if no_press and qi_cnt >= 2 and (3 <= ln <= 4) and vr_11_20 and (not prev_di2):
            matched.append("ENV_CHECK_LOW_QI")

        if not matched:
            continue

        sim = _simulate_t5(O, H, L, C, i, dip_ratio=0.985, open_hi_pct=1.0)
        if not sim:
            continue

        for sk in matched:
            _record_agg(local_stats[f"STRAT|{sk}"], sim)
            _record_agg(local_stats[f"HALF|{sk}|{half_lbl}"], sim)
            _record_agg(local_stats[f"YEAR|{sk}|{yr}"], sim)
            _record_agg(local_stats[f"MKT|{sk}|{mkt_lbl}"], sim)
            if sim["filled"] and sk != "ENV_CHECK_LOW_QI":
                local_trades[sk].append([d_str, sim["s7"], sim["s10"]])

    return dict(local_stats), dict(local_trades), n


def merge_agg_into(target: dict, src: dict):
    for k, v in src.items():
        if k not in target:
            target[k] = _make_empty_agg()
        t = target[k]
        for fld in ("signals", "filled", "skip_open", "miss_dip", "s7_wins", "s10_wins", "grn_filled", "grn_s7_wins"):
            t[fld] += int(v[fld])
        for fld in ("s7_sum", "s7_win_sum", "s7_loss_sum", "s10_sum", "s10_win_sum", "s10_loss_sum", "grn_s7_sum"):
            t[fld] += float(v[fld])


def main():
    parser = argparse.ArgumentParser(description="V18.2 真5.5年全牛熊关键词精准定位实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    print(f"🚀 启动 V18.2 真5.5年全牛熊实验室 | 分片 {args.shard_idx + 1}/{args.shard_total} | 摩擦={FEE_SLIP_PCT}%", flush=True)
    idx_map, idx_info, sh_bull_map = build_index_map_5y()
    peer_maps = preload_peers_5y()
    _, z1000_map = peer_maps.get("sh000852") or ("", {})
    z1000_bull_map = _build_ma20_bull_map(z1000_map.items()) if z1000_map else sh_bull_map
    print(f"📅 基准指数区间: {idx_info['start']} ~ {idx_info['date']} (共 {idx_info['bars']} 根日K)", flush=True)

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
    done_cnt = 0
    bars_total = 0
    bars_ok_cnt = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(audit_single_stock, q, idx_map, peer_maps, sh_bull_map, z1000_bull_map) for q in shard_stocks]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                st_res, tr_res, n_bars = fut.result()
                if n_bars > 0:
                    bars_total += n_bars
                    bars_ok_cnt += 1
                if st_res:
                    merge_agg_into(total_stats, st_res)
                if tr_res:
                    for sk, arr in tr_res.items():
                        total_trades[sk].extend(arr)
            except Exception:
                pass
            if done_cnt % 80 == 0 or done_cnt == len(shard_stocks):
                avg_b = int(bars_total / max(bars_ok_cnt, 1))
                print(f"进度：{done_cnt}/{len(shard_stocks)} | 均K线长度：{avg_b} 根", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V18.2_LAB_TRUE5Y",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "avg_bars": int(bars_total / max(bars_ok_cnt, 1)),
        "trade_date": idx_info["date"] if idx_info else "",
        "stats": total_stats,
        "trades": dict(total_trades),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成 (均{payload['avg_bars']}根K线) -> {out_path}", flush=True)


if __name__ == "__main__":
    main()