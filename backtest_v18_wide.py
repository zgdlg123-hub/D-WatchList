import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import core_v98 as v98

# ==================== V18.0 全主板 5 年关键词精准度审计引擎（零未来函数 · 支持 6 分片并行） ====================
FEE_PCT = 0.20  # 双边交易费率 0.20%
DAYS_5Y = 1300  # 约 5.2 年交易日，横跨多轮牛熊周期
OUT_DIR = "bt_wide_shards"


def _bucket_lights(ln: int) -> str:
    if ln <= 2:
        return "0~2灯"
    if ln <= 4:
        return "3~4灯"
    if ln == 5:
        return "5灯"
    return "6灯"


def _bucket_vr5(vr: float) -> str:
    if vr < 1.1:
        return "<1.1x"
    if vr <= 2.0:
        return "1.1~2.0x"
    if vr <= 3.0:
        return "2.0~3.0x"
    return ">3.0x"


def _simulate_trade_t5(O, H, L, C, i: int):
    """
    严格因果对称 T+5 交易模拟（与 V18.0 实盘规则 1:1 对齐）：
    - T+1 开盘窗：必须在 -3.0% ~ +1.0% 内
    - T+1 成交价：回踩昨收 -1.5%（dip_px）成交，若低开低于 dip_px 则按开盘价成交
    - 结算：同时产出 卖7·T+5 与 卖10·T+5 扣费净收益
    """
    n = len(C)
    if i + 1 >= n:
        return None
    sig_c = float(C[i])
    if sig_c <= 0:
        return None

    dip_px = round(sig_c * 0.985, 2)
    o1, l1 = float(O[i + 1]), float(L[i + 1])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    if open_pct < -3.0 or open_pct > 1.0:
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
                s7_net = (ok - entry) / entry * 100.0 - FEE_PCT
                break
            if lk <= stop45 and hk < split30:
                s7_net = -4.5 - FEE_PCT
                break
            if hk >= split30:
                s7_half = True
                s7_half_px = max(ok, split30)
                if hk >= tp70:
                    avg_ex = (s7_half_px + max(ok, tp70)) / 2.0
                    s7_net = (avg_ex - entry) / entry * 100.0 - FEE_PCT
                    break
        else:
            if ok <= be_px:
                s7_net = ((s7_half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_PCT
                break
            if hk >= tp70:
                s7_net = ((s7_half_px + tp70) / 2.0 - entry) / entry * 100.0 - FEE_PCT
                break
            if lk <= be_px:
                s7_net = ((s7_half_px + be_px) / 2.0 - entry) / entry * 100.0 - FEE_PCT
                break
        if k == end_idx and (not _is_zt(k)):
            avg_ex = ((s7_half_px + ck) / 2.0) if s7_half else ck
            s7_net = (avg_ex - entry) / entry * 100.0 - FEE_PCT
            break
    if s7_net is None:
        ck = float(C[end_idx])
        avg_ex = ((s7_half_px + ck) / 2.0) if s7_half else ck
        s7_net = (avg_ex - entry) / entry * 100.0 - FEE_PCT

    # --- 2) 卖10·T+5 ---
    s10_be = (float(H[i + 1]) >= arm25 and float(C[i + 1]) >= arm_c05)
    s10_lock5 = (float(H[i + 1]) >= arm60)
    s10_net = None
    for k in range(i + 2, end_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        floor_px = lock50 if s10_lock5 else (be_px if s10_be else stop45)
        if ok <= floor_px:
            s10_net = (ok - entry) / entry * 100.0 - FEE_PCT
            break
        if lk <= floor_px:
            s10_net = (floor_px - entry) / entry * 100.0 - FEE_PCT
            break
        if hk >= arm60:
            s10_lock5 = True
            if ck <= lock50:
                s10_net = (lock50 - entry) / entry * 100.0 - FEE_PCT
                break
        if hk >= arm25 and ck >= arm_c05:
            s10_be = True
        if k == end_idx and (not _is_zt(k)):
            s10_net = (ck - entry) / entry * 100.0 - FEE_PCT
            break
    if s10_net is None:
        s10_net = (float(C[end_idx]) - entry) / entry * 100.0 - FEE_PCT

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
        "s10_wins": 0,
        "s10_sum": 0.0,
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
    if sim["s7"] > 0:
        bucket["s7_wins"] += 1
    bucket["s7_sum"] += sim["s7"]
    if sim["s10"] > 0:
        bucket["s10_wins"] += 1
    bucket["s10_sum"] += sim["s10"]


def audit_single_stock(q, idx_map, sh_bull_map):
    """对单只主板股进行 5 年全量关键词命中审计（严格因果、无未来函数）"""
    sym = q["symbol"]
    df, _, has_real_amt = v98.fetch_daily_kline(sym, days=DAYS_5Y, qfq=True)
    if df.empty or len(df) < 120:
        return None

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
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    dyn_liq = v98.calc_dynamic_liq_floor(mv)

    local_stats = defaultdict(_make_empty_agg)
    # 从第 65 根 K 线开始审计，留出 T+5 结算窗口
    for i in range(65, n - 5):
        if bool(s["zt"][i]) or float(C[i]) < 2.2 or float(s["est_amt"][i]) < dyn_liq:
            continue
        if v98._has_common_fatal_risk(s, i):
            continue

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        yr = str(dates[i])[:4]
        mkt_env = "20线上" if sh_bull_map.get(dates[i], True) else "20线下"
        ln_b = _bucket_lights(ln)
        vr_b = _bucket_vr5(vr5)

        # 独立检测所有核心关键词（不提前截断，完整暴露真实命中率）
        hits = []
        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        if qi_cnt >= 2:
            hits.append(("QI_ALL", qi_cnt))
            if prev_di2:
                hits.append(("DI_TO_QI", qi_cnt))
            elif 3 <= ln <= 4:
                hits.append(("LOW_QI", qi_cnt))

        for kw_name, a1, a2, a4 in (
            ("KW_XI", s["m_xi"], s["zj_xi"], s["rs_xi"]),
            ("KW_TU", s["m_tu"], s["zj_tu"], s["rs_tu"]),
            ("KW_GONG", s["m_gong"], s["zj_gong"], s["rs_gong"]),
        ):
            hc = int(a1[i]) + int(a2[i]) + int(a4[i])
            if hc >= 2:
                hits.append((kw_name, hc))

        if not hits:
            continue

        sim = _simulate_trade_t5(O, H, L, C, i)
        if not sim:
            continue

        for kw_name, hc in hits:
            hc_lbl = "3图" if hc >= 3 else "2图"
            _record_agg(local_stats[f"KW|{kw_name}"], sim)
            _record_agg(local_stats[f"YEAR|{kw_name}|{yr}"], sim)
            _record_agg(local_stats[f"LIGHT|{kw_name}|{ln_b}"], sim)
            _record_agg(local_stats[f"VR5|{kw_name}|{vr_b}"], sim)
            _record_agg(local_stats[f"HCNT|{kw_name}|{hc_lbl}"], sim)
            _record_agg(local_stats[f"MKT|{kw_name}|{mkt_env}"], sim)

    return dict(local_stats)


def merge_agg_into(target: dict, src: dict):
    for k, v in src.items():
        if k not in target:
            target[k] = _make_empty_agg()
        t = target[k]
        for fld in ("signals", "filled", "skip_open", "miss_dip", "s7_wins", "s10_wins"):
            t[fld] += int(v[fld])
        t["s7_sum"] += float(v["s7_sum"])
        t["s10_sum"] += float(v["s10_sum"])


def main():
    parser = argparse.ArgumentParser(description="V18.0 全主板5年关键词精准度分片审计")
    parser.add_argument("--shard-idx", type=int, default=0, help="当前分片编号 (0-based)")
    parser.add_argument("--shard-total", type=int, default=1, help="总分片数")
    parser.add_argument("--workers", type=int, default=8, help="并发线程数")
    parser.add_argument("--max-stocks", type=int, default=0, help="调试用：限制最大股票数，0为全量")
    args = parser.parse_args()

    print(f"🚀 启动 V18.0 全主板 5 年关键词审计 | 分片 {args.shard_idx + 1}/{args.shard_total}", flush=True)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt, days=DAYS_5Y)
    v98.preload_peer_benchmarks(days=DAYS_5Y)

    # 预计算 5 年上证 20 日线多空总闸
    dates_sorted = sorted(idx_map.keys())
    sh_closes = [float(idx_map[d][4]) for d in dates_sorted]
    sh_bull_map = {}
    for idx_d, d in enumerate(dates_sorted):
        if idx_d < 19:
            sh_bull_map[d] = True
        else:
            ma20 = sum(sh_closes[idx_d - 19:idx_d + 1]) / 20.0
            sh_bull_map[d] = (sh_closes[idx_d] >= ma20)

    # 拉取全沪深主板在市非 ST / 非亏损股（60xxxx / 00xxxx）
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

    # 按分片切分
    shard_stocks = [q for idx_q, q in enumerate(valid_list) if idx_q % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_stocks = shard_stocks[:args.max_stocks]

    print(
        f"📊 全主板合规非亏股(15~500亿): {len(valid_list)} 只 | 本分片分配: {len(shard_stocks)} 只",
        flush=True,
    )

    total_stats = {}
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(audit_single_stock, q, idx_map, sh_bull_map) for q in shard_stocks]
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                res = fut.result()
                if res:
                    merge_agg_into(total_stats, res)
            except Exception:
                pass
            if done_cnt % 100 == 0 or done_cnt == len(shard_stocks):
                print(f"进度：{done_cnt}/{len(shard_stocks)}", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V18.0_WIDE_5Y",
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "trade_date": idx_info["date"] if idx_info else "",
        "stats": total_stats,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成，已写入 {out_path}", flush=True)


if __name__ == "__main__":
    main()
