import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98

# ==================== V18.1 关键词精准定位赛马实验室（全主板5年 · 6分片并行 · 零未来函数 · 0.30%严苛摩擦） ====================
FEE_SLIP_PCT = 0.30  # 0.20%双边费率 + 0.10%实盘滑点冲击成本（严苛压力测试）
DAYS_5Y = 1300       # 约 5.2 年交易日，横跨 2021~2026 完整牛熊周期
OUT_DIR = "bt_wide_shards"


def _simulate_t5(O, H, L, C, i: int, dip_ratio: float = 0.985, open_hi_pct: float = 1.0):
    """
    严格因果对称 T+5 交易模拟（零偷价、遵守A股T+1制度、含0.30%费+滑点）：
    - T+1 开盘窗：必须在 -3.0% ~ +open_hi_pct% 内
    - T+1 低吸成交：最低价触及 sig_c * dip_ratio（-1.5% 或 -2.0%）成交，低开更低则按开盘价成交
    - T+2~T+5 结算：同时产出 卖7·T+5 与 卖10·T+5 扣费净收益
    """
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
                    avg_ex = (s7_half_px + max(ok, tp70)) / 2.0
                    s7_net = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT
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
        avg_ex = ((s7_half_px + ck) / 2.0) if s7_half else ck
        s7_net = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT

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
        "deep_filled": 0,
        "deep_s7_wins": 0,
        "deep_s7_sum": 0.0,
    }


def _record_agg(bucket: dict, sim: dict, sim_deep: dict = None):
    bucket["signals"] += 1
    if not sim["filled"]:
        if sim.get("skip") == "OPEN_OUT":
            bucket["skip_open"] += 1
        else:
            bucket["miss_dip"] += 1
    else:
        bucket["filled"] += 1
        s7 = float(sim["s7"])
        s10 = float(sim["s10"])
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

    if sim_deep and sim_deep.get("filled"):
        bucket["deep_filled"] += 1
        ds7 = float(sim_deep["s7"])
        if ds7 > 0:
            bucket["deep_s7_wins"] += 1
        bucket["deep_s7_sum"] += ds7


def _build_ma20_bull_map(date_close_pairs):
    pairs = sorted((d, float(c)) for d, c in date_close_pairs if c and float(c) > 0)
    closes = [c for _, c in pairs]
    out = {}
    for idx, (d, c) in enumerate(pairs):
        if idx < 19:
            out[d] = True
        else:
            ma20 = sum(closes[idx - 19:idx + 1]) / 20.0
            out[d] = (c >= ma20)
    return out


def audit_single_stock(q, idx_map, sh_bull_map, z1000_bull_map):
    """
    在单次 5 年全量扫描中，同步 A/B 对比：
    - A组：V18.0 原版基准（BASE_*）
    - B组：V18.1 精修定位候选（低灯启/底→启/低灯吸/6灯强突/圆弧底横盘启动）
    """
    sym = q["symbol"]
    df, _, has_real_amt = v98.fetch_daily_kline(sym, days=DAYS_5Y, qfq=True)
    if df.empty or len(df) < 120:
        return None, {}

    mv = float(q.get("float_mv") or 50.0)
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=DAYS_5Y)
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
    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
    dates = s["dates"]
    dyn_liq = v98.calc_dynamic_liq_floor(mv)

    # === 预计算 2 组实验性严格因果 K 线信号（不修改线上 core_v98.py，先在实验室跑穿 5 年）===
    ref_v1 = v98.ref(V, 1)
    ref_zj1 = v98.ref(s["zj_flow"], 1)
    # 1) 扩展低灯吸（3~4灯健康回踩吸筹）
    xi34_raw = (
        s["normal_mb"] & (~s["zt"]) & (~s["big_press"]) & (~s["vol_hot"])
        & (s["lights"] >= 3) & (s["lights"] <= 4)
        & (s["pos_250"] >= 20.0) & (s["pos_250"] <= 60.0)
        & (s["zj_flow"] > 0.0) & (s["net_flow"] >= -0.10)
        & (s["est_vol"] < np.nan_to_num(ref_v1, nan=1e18) * 0.88)
        & (s["vr5"] <= 1.60) & (s["turn"] >= 1.8) & (s["turn"] <= 7.5)
        & (s["scr"] <= 15.0) & (s["winner"] >= 50.0) & (s["winner"] <= 88.0)
        & (s["gain60"] < 55.0)
        & ((L <= s["ma5"] * 1.02) | (L <= s["ma10"] * 1.015) | (L <= s["dn_rail"] * 1.01))
        & ((C >= O) | (s["hold_rate"] >= 0.50))
        & (s["pct"] >= -3.2) & (s["pct"] <= 1.8)
    )
    xi34_sig = v98.tdx_filter(xi34_raw, 4)

    # 2) 圆弧底 / 底部横盘拐点启动（贴合高安全垫、厌恶追高风格）
    arc_raw = (
        s["normal_mb"] & (~s["zt"]) & (~s["big_press"]) & (~s["vol_hot"])
        & (s["lights"] >= 3) & (s["lights"] <= 4)
        & (s["pos_250"] <= 42.0) & (s["gain60"] <= 26.0)
        & (s["box_amp20"] <= 18.0) & (s["ma_glue"] <= 8.5)
        & (s["scr"] <= 13.5) & (s["bot_support"] >= 36.0)
        & (C > O) & s["vwap_hold"]
        & (s["pct"] >= 2.8) & (s["pct"] <= 7.2)
        & (s["upper_shd"] < 0.22)
        & (s["vr5"] >= 1.15) & (s["vr5"] <= 2.20)
        & (s["turn"] >= 1.8) & (s["turn"] <= 7.5)
        & (C >= np.nan_to_num(s["ref_h10"], nan=0.0) * 0.992)
        & (s["zj_flow"] > np.nan_to_num(ref_zj1, nan=-999.0))
    )
    arc_sig = v98.tdx_filter(arc_raw, 5)

    local_stats = defaultdict(_make_empty_agg)
    local_trades = defaultdict(list)

    for i in range(65, n - 5):
        if bool(s["zt"][i]) or float(C[i]) < 2.2 or float(s["est_amt"][i]) < dyn_liq:
            continue
        if v98._has_common_fatal_risk(s, i):
            continue

        d_str = dates[i]
        yr = str(d_str)[:4]
        half_lbl = "前3年(21-23)" if yr <= "2023" else "后3年(24-26)"
        sh_ok = bool(sh_bull_map.get(d_str, True))
        z1000_ok = bool(z1000_bull_map.get(d_str, sh_ok))
        dual_ok = sh_ok and z1000_ok
        mkt_lbl = "双20线上" if dual_ok else ("仅上证20线上" if sh_ok else "20线下")

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        p250 = float(s["pos_250"][i]) if not np.isnan(s["pos_250"][i]) else 50.0
        scr_v = float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 20.0
        bs_v = float(s["bot_support"][i]) if not np.isnan(s["bot_support"][i]) else 30.0
        db_v = float(s["down_beta20"][i]) if not np.isnan(s["down_beta20"][i]) else 1.0
        g60_v = float(s["gain60"][i]) if not np.isnan(s["gain60"][i]) else 30.0
        no_press = (not bool(s["big_press"][i]))
        vr_11_20 = (1.1 <= vr5 <= 2.0)
        vr_11_30 = (1.1 <= vr5 <= 3.0)

        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        tu_cnt = int(s["m_tu"][i]) + int(s["zj_tu"][i]) + int(s["rs_tu"][i])
        xi_cnt = int(s["m_xi"][i]) + int(s["zj_xi"][i]) + int(s["rs_xi"][i])

        matched = []

        # --- A组：V18.0 原版基准 ---
        if qi_cnt >= 2 and (3 <= ln <= 4) and vr_11_30 and (not prev_di2):
            matched.append("BASE_LOW_QI")
        if qi_cnt >= 2 and prev_di2 and (3 <= ln <= 5) and vr_11_30:
            matched.append("BASE_DI_TO_QI")
        if tu_cnt >= 2:
            matched.append("BASE_KW_TU")

        # --- B组：V18.1 精修定位候选（严格因果 + 双指数多空闸门）---
        if dual_ok and no_press:
            # 1) 精修低灯启（砍2.0~3.0x + 避半年年线压制 + 双20线上）
            if qi_cnt >= 2 and (3 <= ln <= 4) and vr_11_20 and (not prev_di2):
                matched.append("V181_LOW_QI_CORE")
                if qi_cnt >= 3:
                    matched.append("V181_LOW_QI_3C")
                if p250 <= 42.0 and g60_v <= 28.0 and scr_v <= 12.5 and bs_v >= 35.0 and db_v <= 0.95:
                    matched.append("V181_LOW_QI_PAD")

            # 2) 精修底→启（砍5/6灯 + 砍2.0~3.0x + 避压制 + 双20线上）
            if qi_cnt >= 2 and prev_di2 and (3 <= ln <= 4) and vr_11_20:
                matched.append("V181_DI_TO_QI_CORE")
                if qi_cnt == 2 and p250 <= 45.0:
                    matched.append("V181_DI_TO_QI_2C")

            # 3) 精修低灯吸（仅留4灯2图老规则 vs 扩展3~4灯新K线定义）
            if xi_cnt == 2 and ln == 4:
                matched.append("V181_LOW_XI_4L")
            if bool(xi34_sig[i]):
                matched.append("V181_LOW_XI_34L")

            # 4) 精修6灯强突（6灯全亮 + 挖掉2.0~3.0x假突破坑）
            if tu_cnt >= 2 and ln == 6 and (vr_11_20 or vr5 >= 3.0):
                matched.append("V181_TU_STRONG")
                if tu_cnt >= 3:
                    matched.append("V181_TU_3C")

            # 5) 新增：圆弧底 / 底部横盘低位启动
            if bool(arc_sig[i]):
                matched.append("V181_ARC_BOT")

        # 额外做一份「无双20线限制」的 V181_LOW_QI_PAD / ARC_BOT 市场环境对照，检验大盘闸门真伪
        if no_press and qi_cnt >= 2 and (3 <= ln <= 4) and vr_11_20 and (not prev_di2):
            matched.append("ENV_CHECK_LOW_QI")

        if not matched:
            continue

        sim = _simulate_t5(O, H, L, C, i, dip_ratio=0.985, open_hi_pct=1.0)
        sim_deep = _simulate_t5(O, H, L, C, i, dip_ratio=0.980, open_hi_pct=0.5)
        if not sim:
            continue

        for sk in matched:
            _record_agg(local_stats[f"STRAT|{sk}"], sim, sim_deep)
            _record_agg(local_stats[f"HALF|{sk}|{half_lbl}"], sim, sim_deep)
            _record_agg(local_stats[f"YEAR|{sk}|{yr}"], sim, sim_deep)
            _record_agg(local_stats[f"MKT|{sk}|{mkt_lbl}"], sim, sim_deep)
            if sim["filled"] and sk != "ENV_CHECK_LOW_QI":
                local_trades[sk].append([d_str, sim["s7"], sim["s10"]])

    return dict(local_stats), dict(local_trades)


def merge_agg_into(target: dict, src: dict):
    for k, v in src.items():
        if k not in target:
            target[k] = _make_empty_agg()
        t = target[k]
        for fld in ("signals", "filled", "skip_open", "miss_dip", "s7_wins", "s10_wins", "deep_filled", "deep_s7_wins"):
            t[fld] += int(v[fld])
        for fld in ("s7_sum", "s7_win_sum", "s7_loss_sum", "s10_sum", "s10_win_sum", "s10_loss_sum", "deep_s7_sum"):
            t[fld] += float(v[fld])


def main():
    parser = argparse.ArgumentParser(description="V18.1 关键词精准定位 5年全主板 A/B 实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    print(f"🚀 启动 V18.1 关键词定位赛马实验室 | 分片 {args.shard_idx + 1}/{args.shard_total} | 摩擦={FEE_SLIP_PCT}%", flush=True)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt, days=DAYS_5Y)
    v98.preload_peer_benchmarks(days=DAYS_5Y)

    # 构建双指数 20 日线多空总闸（上证 + 中证1000）
    sh_bull_map = _build_ma20_bull_map((d, vals[4]) for d, vals in idx_map.items())
    _, z1000_close_map = v98.get_peer_benchmark(50.0, days=DAYS_5Y)
    z1000_bull_map = _build_ma20_bull_map(z1000_close_map.items()) if z1000_close_map else sh_bull_map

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
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(audit_single_stock, q, idx_map, sh_bull_map, z1000_bull_map) for q in shard_stocks]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                st_res, tr_res = fut.result()
                if st_res:
                    merge_agg_into(total_stats, st_res)
                if tr_res:
                    for sk, arr in tr_res.items():
                        total_trades[sk].extend(arr)
            except Exception:
                pass
            if done_cnt % 100 == 0 or done_cnt == len(shard_stocks):
                print(f"进度：{done_cnt}/{len(shard_stocks)}", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V18.1_LAB_5Y",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "trade_date": idx_info["date"] if idx_info else "",
        "stats": total_stats,
        "trades": dict(total_trades),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成 -> {out_path}", flush=True)


if __name__ == "__main__":
    main()