#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V32.11 29人委员会 · 三剑合璧终极压力测试 × 魔鬼摩擦墙 × 月度胜率与连续亏损审计 × 2025~2026逐笔通达信验真引擎
（20路并发 · 全6年~342万根K线防截断+防拼接缝 · 0未来函数 · 无numpy纯净合并 · 严格无杠杆锁槽仿真）

专测 V32.10 总冠军「#1 三剑合璧联军」：
  • 剑1 [GAP_K3 · 跳空圣杯]    : 跳空>=1.0% + 严不补昨高 + C>=O*0.98 + 年线<=50% + 获利<=70% + 换2~8% + 近套<=12% + 避周一 + 次日绿开[-3.5%,0%] + 09:25共振K>=3
  • 剑2 [ZT_LOW · 首板低开四金] : 非一字首板 + 日均>=5000万 + 60日涨<=25% + 近套<=15% + 换手3~10% + 次日09:25低开[-4.5%,-1.0%]
  • 剑3 [GRAIL_D · 圣杯钻石核]  : 非涨停 + 年线<=60% + 60日涨<=25% + 1~4灯 + 当日-4~+4% + 近套<=10% + 弹性SCR>=14 + 5日企稳(-5~+5%) + 周四/周五买 + 钻石低开[-2.8%,-1.0%]

五大终极压力审计模块：
  1) 【模块一 · 7重魔鬼压力测试矩阵（3仓 & 2仓）】
     - S0 标准真实摩擦(0.26%/0.33%) · S1 1.5倍摩擦(0.39%/0.50%) · S2 双倍摩擦(0.50%/0.65%) · S3 三倍地狱摩擦(0.75%/1.00%)
     - S4 剔除924超级行情 · S5 稳健+4%快刀卖法(E4_30_40_2D) · S6 双倍摩擦+剔924双重极限压测
  2) 【模块二 · 4种同日冲突路由策略 PK（标准摩擦 vs 双倍摩擦同台对比）】
     - 三剑平等R0综合分 vs 跳空>首板>圣杯 vs 首板>跳空>圣杯 vs 双剑(跳空+首板, 剥离圣杯)
  3) 【模块三 · 联军内部三把剑真实成交归因（训练2020~2023 vs 盲测2024~2026）】
     - 精确看每把剑实盘贡献了多少笔、实盘胜率、实盘均盈、实盘PF与净收益占比
  4) 【模块四 · 实盘风控体检单（最长连亏、单笔最大亏、最惨单月、月度胜率、逐年完整曲线）】
  5) 【模块五 · 2025~2026 最新 30 笔真实 3 仓成交全明细（含精确买卖价与退出原因，直接在通达信肉眼验真！）】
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

SWORDS = ["GAP_K3", "ZT_LOW", "GRAIL_D"]
SWORD_CN = {
    "GAP_K3":  "🚀跳空圣杯",
    "ZT_LOW":  "🔷首板低开",
    "GRAIL_D": "🔥圣杯钻石",
}

# 退出原因短码
EXIT_REASONS = [
    "盘中-6.5%核砍",
    "竞价高开落袋",
    "盘中冲目标止盈",
    "收盘破-3%止损",
    "满2日收盘清",
    "涨停顺延收盘清",
]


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
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    df, src, has_real_amt = v98.fetch_daily_kline(sym, days=days, qfq=qfq)
    if df is None or df.empty:
        return pd.DataFrame(), src, False, set()
    if len(df) >= 950:
        return df, src, has_real_amt, set()

    first_d = str(df["date"].iloc[0])
    if first_d <= "2021-06-01":
        return df, src, has_real_amt, set()

    fq = "qfq" if qfq else ""
    seam_dates = {first_d}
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
                    seam_dates.add(str(data[0][0]))
                    seam_dates.add(str(data[-1][0]))
                    extra_chunks.append(pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]))
        if extra_chunks:
            full_df = pd.concat(extra_chunks + [df], ignore_index=True)
            full_df = full_df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
            return full_df, src + "+分段补齐", has_real_amt, seam_dates
    except Exception:
        pass
    return df, src, has_real_amt, set()


def simulate_exit_raw(O, H, L, C, dates, buy_idx, buy_px, tp_r=1.050, auc_r=1.025, close_stop_r=0.970, hard_nuke_r=0.935, max_d=2):
    """
    严格因果撮合，返回毛收益率与是否止损标志，以便合并阶段零失真套用任意倍数摩擦(1x/1.5x/2x/3x)！
    返回: [gross_ret_pct, is_stop_int, sell_date, sell_px, reason_idx]
    """
    n = len(C)
    cur_max_d = max_d
    had_zt_ext = False

    for step in range(1, 13):
        j = buy_idx + step
        if j >= n:
            break
        oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
        if is_one_word_dt(oj, hj, lj, cj, prev_c):
            continue

        nuke_px = buy_px * hard_nuke_r
        if oj <= nuke_px:
            return [round((oj - buy_px) / buy_px * 100.0, 3), 1, dates[j], round(oj, 2), 0]

        if step == 1 and oj >= buy_px * auc_r:
            return [round((oj - buy_px) / buy_px * 100.0, 3), 0, dates[j], round(oj, 2), 1]

        if lj <= nuke_px:
            return [round((nuke_px - buy_px) / buy_px * 100.0, 3), 1, dates[j], round(nuke_px, 2), 0]

        tp_px = buy_px * tp_r
        if hj >= tp_px:
            return [round((tp_px - buy_px) / buy_px * 100.0, 3), 0, dates[j], round(tp_px, 2), 2]

        if is_zt_bar(hj, cj, prev_c):
            cur_max_d = max(cur_max_d, step + 1)
            had_zt_ext = True
            continue

        if cj <= buy_px * close_stop_r:
            return [round((cj - buy_px) / buy_px * 100.0, 3), 1, dates[j], round(cj, 2), 3]

        if step >= cur_max_d:
            return [round((cj - buy_px) / buy_px * 100.0, 3), 0, dates[j], round(cj, 2), 5 if had_zt_ext else 4]

    lj_idx = min(n - 1, buy_idx + 1)
    lc = float(C[lj_idx])
    return [round((lc - buy_px) / buy_px * 100.0, 3), 0, dates[lj_idx], round(lc, 2), 4]


def eval_stock_three_swords_df(
    df, code, name, capital, seam_dates, idx_map, peer_name, peer_map, has_real_amt=False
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

    bad_seam = np.zeros(n, dtype=bool)
    if seam_dates:
        for k, d in enumerate(dates):
            if d in seam_dates:
                for dk in range(max(0, k - 2), min(n, k + 3)):
                    bad_seam[dk] = True
    prev_c_arr = np.zeros(n, dtype=float); prev_c_arr[1:] = C[:-1]
    prev_h_arr = np.zeros(n, dtype=float); prev_h_arr[1:] = H[:-1]
    anom = (
        np.where(prev_c_arr > 0, np.abs(C / np.maximum(prev_c_arr, 0.001) - 1.0), 0.0) > 0.106
    ) | (
        np.where(prev_c_arr > 0, np.abs(O / np.maximum(prev_c_arr, 0.001) - 1.0), 0.0) > 0.106
    )
    for k in np.where(anom)[0]:
        for dk in range(max(0, int(k) - 2), min(n, int(k) + 3)):
            bad_seam[dk] = True

    pos250, gain60, winner, scr = s["pos_250"], s["gain60"], s["winner"], s["scr"]
    lights, pct, zt, turn = s["lights"], s["pct"], s["zt"], s["turn"]
    hard_dist, tom_res, est_amt = s["hard_dist_pct"], s["tom_res"], s["est_amt"]

    avg_amt20 = v98.ma(A, 20)
    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5) & (~bad_seam)
    fatal_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["bad_bomb"] | s["ho_brk"] | s["fake_bo"] | s["r_lei"] | s["r_zha"] | s["r_po"]

    ret5d = np.zeros(n, dtype=float)
    ret5d[5:] = (C[5:] / np.maximum(C[:-5], 0.001) - 1.0) * 100.0
    not_one_word = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    prev_zt = np.zeros(n, dtype=bool); prev_zt[1:] = zt[:-1]

    # 剑1：跳空圣杯（T0形态）
    s1_gap = (
        liq_ok & (~zt) & (~fatal_bar)
        & (prev_h_arr > 0) & (O >= prev_h_arr * 1.010) & (L >= prev_h_arr * 0.999)
        & (C >= O * 0.98) & (pos250 <= 50.0) & (winner <= 70.0) & (turn >= 2.0) & (turn <= 8.0)
    )
    # 剑2：首板低开四金（T0形态）
    s2_zt = (
        liq_ok & zt & not_one_word & (~prev_zt) & (~fatal_bar)
        & (gain60 <= 25.0) & (turn >= 3.0) & (turn <= 10.0)
    )
    # 剑3：超短圣杯钻石核（T0形态）
    s3_grail = (
        liq_ok & (~zt) & (~fatal_bar)
        & (pos250 <= 60.0) & (gain60 <= 25.0) & (lights <= 4)
        & (pct >= -4.0) & (pct <= 4.0) & (scr >= 14.0)
        & (ret5d >= -5.0) & (ret5d <= 5.0)
    )

    cand_idxs = np.where((s1_gap | s2_zt | s3_grail)[65:n - 3])[0] + 65
    if len(cand_idxs) == 0:
        return [], yr_cov

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))
    dow_arr = np.array([datetime.date.fromisoformat(d).weekday() for d in dates], dtype=int)

    last_hit = [-99, -99, -99]
    records = []

    for i in cand_idxs:
        i = int(i)
        if bool(bad_seam[i + 1]):
            continue
        t1 = i + 1
        d_sig = dates[i]
        d_buy = dates[t1]
        yr = d_buy[:4]
        if yr < "2020":
            continue

        ref_c = float(C[i])
        o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
        if ref_c <= 0 or o1 <= 0 or is_one_word_zt(o1, h1, l1, c1, ref_c):
            continue
        op_pct = (o1 - ref_c) / ref_c * 100.0

        o05, o12, sp10 = calc_ov_sup_at(H, L, C, V, i)
        rd = float(eff_res_dist[i])
        p250_i = float(pos250[i])
        scr_i = float(scr[i])
        tn_i = float(turn[i])
        gap_pct = (float(O[i]) / max(float(prev_h_arr[i]), 0.001) - 1.0) * 100.0 if float(prev_h_arr[i]) > 0 else 0.0
        dow_t1 = int(dow_arr[t1])

        sc_r0 = round(float(100.0 - o05 * 2.5 + min(rd, 12.0) * 1.8 - p250_i * 0.25 + min(scr_i, 24.0) * 0.40), 2)

        hits = []
        # 剑1 跳空圣杯（K>=3在合并期统一计算并筛，先保留避周一的合格绿开票）
        if bool(s1_gap[i]) and (o05 <= 12.0) and (-3.5 <= op_pct <= 0.0) and (i - last_hit[0] >= 5):
            hits.append(0)
        # 剑2 首板低开四金（次日低开 -4.5% ~ -1.0%）
        if bool(s2_zt[i]) and (o05 <= 15.0) and (-4.5 <= op_pct <= -1.0) and (i - last_hit[1] >= 5):
            hits.append(1)
        # 剑3 超短圣杯钻石核（周四/周五 + 钻石低开 -2.8% ~ -1.0%）
        if bool(s3_grail[i]) and (o05 <= 10.0) and (dow_t1 in (3, 4)) and (-2.8 <= op_pct <= -1.0) and (i - last_hit[2] >= 5):
            hits.append(2)

        if not hits:
            continue

        # 撮合 E4_30_50_2D (+5%冠军) 与 E4_30_40_2D (+4%稳健) 两套毛结果
        ex50 = simulate_exit_raw(O, H, L, C, dates, t1, o1, tp_r=1.050, auc_r=1.025, close_stop_r=0.970, hard_nuke_r=0.935, max_d=2)
        ex40 = simulate_exit_raw(O, H, L, C, dates, t1, o1, tp_r=1.040, auc_r=1.020, close_stop_r=0.970, hard_nuke_r=0.935, max_d=2)
        meta_info = [round(o1, 2), round(op_pct, 2), round(gap_pct, 2), round(tn_i, 1), round(o05, 1), dow_t1, name[:6]]
        for sw_id in hits:
            last_hit[sw_id] = i
            records.append([sw_id, d_sig, d_buy, yr, code, sc_r0, meta_info, ex50, ex40])

    return records, yr_cov


def run_shard(shard_idx: int, shard_total: int, shards_dir: str):
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 启动 V32.11 三剑合璧终极压测分片 [{shard_idx}/{shard_total}] (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    z1k_df, _, _, _ = fetch_full_6y_kline("sh000852", days=DAYS, qfq=False)
    z1k_map = {}
    if z1k_df is not None and not z1k_df.empty:
        for d, c_v in zip(z1k_df["date"].astype(str).tolist(), z1k_df["close"].astype(float).tolist()):
            z1k_map[d] = c_v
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
                nm = str(q.get("name", "")).strip()
                nm_u = nm.upper()
                if "ST" in nm_u or nm_u.startswith("S") or "退" in nm_u or q.get("is_loss"):
                    continue
                if float(q.get("close") or 0) >= 2.5:
                    valid_meta[sym] = (nm, float(q.get("capital") or 1e7))
    valid_syms = sorted(valid_meta.keys())
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:max(1, MAX_STOCKS // max(shard_total, 1))]

    print(f"✅ 分片[{shard_idx}/{shard_total}] 有效非亏损主板：{len(valid_syms)} 只，开始三剑终极压测...", flush=True)

    def _one(sym):
        df, _, has_real_amt, seam_d = fetch_full_6y_kline(sym, days=DAYS, qfq=True)
        if df is None or df.empty or len(df) < 120:
            return [], 0, {}
        nm, cap = valid_meta[sym]
        recs, yc = eval_stock_three_swords_df(df, sym[2:], nm, cap, seam_d, idx_map, peer_name, z1k_map, has_real_amt)
        return recs, len(df), yc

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
                print(f"  分片[{shard_idx}] 进度 {done_cnt}/{len(valid_syms)} | 三剑信号 {len(all_recs)} | {time.time() - t0:.1f}s", flush=True)

    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    payload = {
        "version": "V32.11_THREE_SWORDS_STRESS",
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
    print(f"🎯 分片[{shard_idx}/{shard_total}] 完成 -> {out_path} ({len(all_recs)}条, 耗时 {time.time()-t0:.1f}s)", flush=True)
    return payload


def run_portfolio_sim(raw_recs, max_slots=3, fric_n=0.26, fric_s=0.33, use_ex40=False, skip_924=False, route_mode="R0_FAIR", allow_swords=(0, 1, 2)):
    """
    严格无杠杆真实锁槽日历账户仿真 + 全维风控指标 + 逐剑归因 + 逐笔成交日志
    """
    by_buy_day = {}
    all_dates = set()
    for r in raw_recs:
        sw_id = int(r[0])
        if sw_id not in allow_swords:
            continue
        d_buy = str(r[2])
        if skip_924 and ("2024-09-24" <= d_buy <= "2024-10-15"):
            continue
        ex = r[8] if use_ex40 else r[7]
        gross_p = float(ex[0])
        is_stop = int(ex[1])
        d_sell = str(ex[2])
        sell_px = float(ex[3])
        rsn_idx = int(ex[4])
        net_p = round(gross_p - (fric_s if is_stop else fric_n), 2)

        base_sc = float(r[5])
        if route_mode == "PRIO_GAP_ZT_GR":
            prio_b = 2000.0 if sw_id == 0 else (1000.0 if sw_id == 1 else 0.0)
            sc = prio_b + base_sc
        elif route_mode == "PRIO_ZT_GAP_GR":
            prio_b = 2000.0 if sw_id == 1 else (1000.0 if sw_id == 0 else 0.0)
            sc = prio_b + base_sc
        else:
            sc = base_sc

        item = (sw_id, str(r[1]), d_buy, str(r[3]), str(r[4]), sc, net_p, d_sell, sell_px, rsn_idx, r[6])
        by_buy_day.setdefault(d_buy, []).append(item)
        all_dates.add(d_buy)
        all_dates.add(d_sell)

    if not by_buy_day:
        return None

    cash = 1.0
    active_pos = []  # (d_sell, code, alloc, net_p, sw_id)
    peak = 1.0
    max_dd = 0.0
    max_dd_date = ""
    exec_log = []
    yr_end_eq = {}
    mo_end_eq = {}

    for d in sorted(all_dates):
        yr = d[:4]
        mo = d[:7]
        held_codes = {p[1] for p in active_pos}
        free_slots = max_slots - len(active_pos)
        if free_slots > 0 and d in by_buy_day:
            cands = sorted(by_buy_day[d], key=lambda t: t[5], reverse=True)
            picked = []
            for x in cands:
                if x[4] in held_codes:
                    continue
                held_codes.add(x[4])
                picked.append(x)
                if len(picked) >= free_slots:
                    break
            if picked and cash > 0:
                per_slot = cash / free_slots
                for x in picked:
                    alloc = min(cash, per_slot)
                    cash -= alloc
                    active_pos.append((x[7], x[4], alloc, x[6], x[0]))
                    exec_log.append(x)

        still = []
        for ds, c_code, alloc, rp, sw_id in active_pos:
            if ds <= d:
                cash += alloc * (1.0 + rp / 100.0)
            else:
                still.append((ds, c_code, alloc, rp, sw_id))
        active_pos = still

        nav = cash + sum(p[2] for p in active_pos)
        if nav > peak:
            peak = nav
        dd = (nav - peak) / peak * 100.0
        if dd < max_dd:
            max_dd = dd
            max_dd_date = d
        yr_end_eq[yr] = nav
        mo_end_eq[mo] = nav

    for _, _, alloc, rp, _ in active_pos:
        cash += alloc * (1.0 + rp / 100.0)
    final_nav = cash
    if yr_end_eq:
        yr_end_eq[sorted(yr_end_eq.keys())[-1]] = final_nav
    if mo_end_eq:
        mo_end_eq[sorted(mo_end_eq.keys())[-1]] = final_nav

    # 年度收益
    yr_ret = {}
    pos_yrs = 0
    prev_nav = 1.0
    for yr in sorted(yr_end_eq.keys()):
        end_v = yr_end_eq[yr]
        yr_ret[yr] = round(((end_v / prev_nav) - 1.0) * 100.0, 1) if prev_nav > 0 else 0.0
        if yr_ret[yr] > 0:
            pos_yrs += 1
        prev_nav = end_v

    # 月度胜率与最惨单月
    mo_rets = []
    prev_m = 1.0
    worst_mo = ("", 0.0)
    best_mo = ("", 0.0)
    for mo in sorted(mo_end_eq.keys()):
        ev = mo_end_eq[mo]
        rm = round(((ev / prev_m) - 1.0) * 100.0, 2) if prev_m > 0 else 0.0
        mo_rets.append((mo, rm))
        if rm < worst_mo[1]:
            worst_mo = (mo, rm)
        if rm > best_mo[1]:
            best_mo = (mo, rm)
        prev_m = ev
    pos_mos = sum(1 for _, v in mo_rets if v > 0.0)
    mo_win_r = pos_mos / max(len(mo_rets), 1) * 100.0

    # 连亏统计 & 单笔极值 & 训/盲实盘执行分拆
    exec_rets = [x[6] for x in exec_log]
    exec_n = len(exec_rets)
    exec_wins = sum(1 for v in exec_rets if v > 0.0)
    exec_win = exec_wins / max(exec_n, 1) * 100.0
    exec_wlo = wilson_lower(exec_wins, exec_n)
    exec_avg = sum(exec_rets) / max(exec_n, 1)
    eg = sum(v for v in exec_rets if v > 0.0)
    el = abs(sum(v for v in exec_rets if v <= 0.0))
    exec_pf = eg / max(el, 1e-6)

    max_l_streak = cur_l = 0
    for v in exec_rets:
        if v <= 0.0:
            cur_l += 1
            if cur_l > max_l_streak:
                max_l_streak = cur_l
        else:
            cur_l = 0
    worst_trade = min(exec_rets) if exec_rets else 0.0
    best_trade = max(exec_rets) if exec_rets else 0.0

    # 逐剑执行归因
    by_sw = {}
    for sid in (0, 1, 2):
        sub = [x for x in exec_log if x[0] == sid]
        if not sub:
            continue
        sr = [x[6] for x in sub]
        tr_r = [x[6] for x in sub if x[3] <= "2023"]
        bl_r = [x[6] for x in sub if x[3] >= "2024"]
        sg = sum(v for v in sr if v > 0.0)
        sl = abs(sum(v for v in sr if v <= 0.0))
        by_sw[sid] = {
            "n": len(sr), "win": sum(1 for v in sr if v > 0) / len(sr) * 100.0,
            "avg": sum(sr) / len(sr), "pf": sg / max(sl, 1e-6),
            "tr_n": len(tr_r), "tr_avg": (sum(tr_r) / len(tr_r)) if tr_r else 0.0,
            "bl_n": len(bl_r), "bl_avg": (sum(bl_r) / len(bl_r)) if bl_r else 0.0,
        }

    tot_ret = (final_nav - 1.0) * 100.0
    yrs_cnt = max(len(yr_ret), 1)
    cagr = ((final_nav ** (1.0 / yrs_cnt)) - 1.0) * 100.0 if final_nav > 0 else -100.0
    calmar = cagr / max(abs(max_dd), 1.0)
    return {
        "exec_n": exec_n, "exec_win": exec_win, "exec_wlo": exec_wlo, "exec_avg": exec_avg, "exec_pf": exec_pf,
        "tot_ret": tot_ret, "cagr": cagr, "max_dd": max_dd, "max_dd_date": max_dd_date, "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "pos_yrs_n": pos_yrs, "yr_ret": yr_ret,
        "mo_cnt": len(mo_rets), "pos_mos": pos_mos, "mo_win": mo_win_r, "worst_mo": worst_mo, "best_mo": best_mo,
        "max_l_streak": max_l_streak, "worst_trade": worst_trade, "best_trade": best_trade,
        "by_sw": by_sw, "exec_log": exec_log,
    }


def merge_and_write_report(shards_dir: str, report_out: str, inline_payloads=None):
    t_m0 = time.time()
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
    raw_all = []
    for idx in sorted(loaded_by_idx.keys()):
        p = loaded_by_idx[idx]
        for yk, cnt in (p.get("yr_stock_cnt") or {}).items():
            if "2020" <= str(yk) <= "2026":
                yr_cov_tot[str(yk)] = yr_cov_tot.get(str(yk), 0) + int(cnt)
        raw_all.extend(p.get("records") or [])

    # 精确计算剑1(跳空圣杯)的 09:25 截面共振家数 K，并严格应用「避周一 + K>=3」铁律！
    gap_day_k = {}
    for r in raw_all:
        if int(r[0]) == 0:
            db = str(r[2])
            gap_day_k[db] = gap_day_k.get(db, 0) + 1

    clean_recs = []
    sw_raw_cnt = {0: 0, 1: 0, 2: 0}
    for r in raw_all:
        sw_id = int(r[0])
        if sw_id == 0:
            dow_t1 = int(r[6][5])
            if dow_t1 == 0 or gap_day_k.get(str(r[2]), 0) < 3:
                continue
        clean_recs.append(r)
        sw_raw_cnt[sw_id] += 1

    cov_str = " | ".join(f"{yr}:{yr_cov_tot[yr]}股" for yr in sorted(yr_cov_tot.keys()))
    lines = []
    lines.append("=" * 156)
    lines.append("V32.11 29人委员会 · 三剑合璧终极压力测试 × 魔鬼摩擦墙 × 逐剑归因 × 2025~2026 逐笔通达信验真战报")
    lines.append(f"生成时间：{get_bj_now_str()} | 合并分片：{len(loaded_by_idx)} 片 | 有效非亏损主板：{total_stocks} 只 | 日K总量：{total_bars:,} 根 | 分片耗时：{max_sec:.1f}s")
    lines.append(f"逐年覆盖：{cov_str} | 三剑原始信号：跳空圣杯(K>=3) {sw_raw_cnt[0]}笔 · 首板低开 {sw_raw_cnt[1]}笔 · 圣杯钻石 {sw_raw_cnt[2]}笔")
    lines.append("=" * 156)

    # ================= 模块一：7 重魔鬼压力测试矩阵（3 仓 & 2 仓严格无杠杆锁槽） =================
    stress_specs = [
        ("S0_REAL_1X",     0.26, 0.33, False, False, "【基准·1倍真实摩擦】正常0.26%/止损0.33% · E4(+5%高抛/收盘破-3%损)"),
        ("S1_STRESS_15X",  0.39, 0.50, False, False, "【1.5倍严苛摩擦】正常0.39%/止损0.50% · 模拟中小盘高滑点"),
        ("S2_STRESS_2X",   0.50, 0.65, False, False, "【双倍极端摩擦】正常0.50%/止损0.65% · 职业机构极限压测红线"),
        ("S3_STRESS_3X",   0.75, 1.00, False, False, "【三倍地狱摩擦】正常0.75%/止损1.00% · 寻找策略盈亏平衡极限墙"),
        ("S4_NO_924",      0.26, 0.33, False, True,  "【剔除924暴涨段】彻底挖掉 2024-09-24 ~ 10-15 史诗行情"),
        ("S5_CONSERV_E40", 0.26, 0.33, True,  False, "【稳健+4%快刀版】竞价>=+2.0%跑 / 盘中+4.0%快刀 / 收盘破-3%损"),
        ("S6_2X_AND_NO924",0.50, 0.65, False, True,  "【双重极限压测】双倍摩擦(0.50%/0.65%) + 剔除924超级行情"),
    ]
    lines.append("\n🔥 【模块一 · 三剑合璧 7 重魔鬼压力测试矩阵（严格无杠杆真实锁槽 · 3仓 vs 2仓）】")
    lines.append(f"  {'压测档位':<16} | {'3仓笔':>5} | {'实盘胜率(W下)':>13} | {'实盘均盈':>7} | {'实PF':>5} | {'3仓复利':>8} | {'年化':>6} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4} || {'2仓复利':>8} | {'2仓回撤':>7} | {'2仓卡玛':>5} | 说明")
    lines.append("  " + "-" * 150)

    st_base_3 = st_base_2 = st_2x_3 = st_s6_3 = None
    stress_md = []
    for scode, fn, fs, u40, no924, sdesc in stress_specs:
        r3 = run_portfolio_sim(clean_recs, max_slots=3, fric_n=fn, fric_s=fs, use_ex40=u40, skip_924=no924, route_mode="R0_FAIR")
        r2 = run_portfolio_sim(clean_recs, max_slots=2, fric_n=fn, fric_s=fs, use_ex40=u40, skip_924=no924, route_mode="R0_FAIR")
        if not r3:
            continue
        if scode == "S0_REAL_1X":
            st_base_3, st_base_2 = r3, r2
        elif scode == "S2_STRESS_2X":
            st_2x_3 = r3
        elif scode == "S6_2X_AND_NO924":
            st_s6_3 = r3
        w_s = f"{r3['exec_win']:.1f}%({r3['exec_wlo']:.1f}%)"
        r2_ret = f"{r2['tot_ret']:>+7.1f}%" if r2 else "    --"
        r2_dd = f"{r2['max_dd']:>6.1f}%" if r2 else "    --"
        r2_cal = f"{r2['calmar']:>5.2f}" if r2 else "   --"
        lines.append(
            f"  {scode:<16} | {r3['exec_n']:>5} | {w_s:>13} | {r3['exec_avg']:>+6.2f}% | {r3['exec_pf']:>5.2f} | "
            f"{r3['tot_ret']:>+7.1f}% | {r3['cagr']:>+5.1f}% | {r3['max_dd']:>6.1f}% | {r3['calmar']:>5.2f} | {r3['pos_yrs']:>4} || "
            f"{r2_ret} | {r2_dd} | {r2_cal} | {sdesc}"
        )
        stress_md.append(f"- **{scode}**（{sdesc}）：3仓 **{r3['tot_ret']:+.1f}%** (年化 {r3['cagr']:+.1f}% / 回撤 {r3['max_dd']:.1f}% / 卡玛 {r3['calmar']:.2f} / 正年 {r3['pos_yrs']})｜2仓 **{r2['tot_ret']:+.1f}%** (回撤 {r2['max_dd']:.1f}%)")

    # ================= 模块二：4 种同日冲突路由策略 PK（1倍 vs 2倍摩擦同台对比） =================
    lines.append("\n" + "=" * 156)
    lines.append("⚔️ 【模块二 · 4 种同日冲突路由 & 双剑 vs 三剑对比（检验是否需要优先权重、圣杯在双倍摩擦下是否仍拖后腿还是增效！）】")
    route_specs = [
        ("R0_FAIR_3SW",      "R0_FAIR",        (0, 1, 2), "三剑平等按 R0 安全分排队（跳空 + 首板 + 圣杯）"),
        ("PRIO_GAP_ZT_GR",   "PRIO_GAP_ZT_GR", (0, 1, 2), "三剑分级优先：跳空圣杯 > 首板低开 > 圣杯钻石"),
        ("PRIO_ZT_GAP_GR",   "PRIO_ZT_GAP_GR", (0, 1, 2), "三剑分级优先：首板低开 > 跳空圣杯 > 圣杯钻石"),
        ("TWO_SW_NO_GRAIL",  "R0_FAIR",        (0, 1),    "双剑纯主力（仅跳空圣杯 + 首板低开，剥离圣杯）"),
    ]
    lines.append(f"  {'组合与路由':<18} | {'1x3仓笔':>6} | {'1x实胜':>6} | {'1x3仓复利':>8} | {'1x回撤':>7} | {'1x卡玛':>5} | {'1x正年':>4} || {'2x双倍摩擦3仓':>10} | {'2x回撤':>7} | {'2x卡玛':>5} | {'2x正年':>4} | 说明")
    lines.append("  " + "-" * 144)
    for rcode, rmode, asw, rdesc in route_specs:
        a1 = run_portfolio_sim(clean_recs, 3, 0.26, 0.33, False, False, rmode, asw)
        a2 = run_portfolio_sim(clean_recs, 3, 0.50, 0.65, False, False, rmode, asw)
        if not a1 or not a2:
            continue
        lines.append(
            f"  {rcode:<18} | {a1['exec_n']:>6} | {a1['exec_win']:>5.1f}% | {a1['tot_ret']:>+7.1f}% | {a1['max_dd']:>6.1f}% | {a1['calmar']:>5.2f} | {a1['pos_yrs']:>4} || "
            f"{a2['tot_ret']:>+9.1f}% | {a2['max_dd']:>6.1f}% | {a2['calmar']:>5.2f} | {a2['pos_yrs']:>4} | {rdesc}"
        )

    # ================= 模块三：联军内部三把剑真实成交归因 =================
    lines.append("\n" + "=" * 156)
    lines.append("🔬 【模块三 · 三剑合璧内部逐剑真实成交归因（3仓标准摩擦 vs 双倍摩擦，拆解 2020~2023 训练 vs 2024~2026 盲测）】")
    lines.append(f"  {'武器剑号':<16} | {'实盘成交':>6} | {'实盘胜率':>7} | {'1x实盘均盈':>9} | {'1x实PF':>6} | {'训(<=23)笔/均盈':>16} | {'盲(24~26)笔/均盈':>16} || {'2x双倍摩擦均盈':>12} | {'2x实PF':>6}")
    lines.append("  " + "-" * 126)
    if st_base_3 and st_2x_3:
        for sid in (0, 1, 2):
            b1 = st_base_3["by_sw"].get(sid)
            b2 = st_2x_3["by_sw"].get(sid)
            if not b1:
                continue
            tr_s = f"{b1['tr_n']:>3}笔/{b1['tr_avg']:>+6.2f}%"
            bl_s = f"{b1['bl_n']:>3}笔/{b1['bl_avg']:>+6.2f}%"
            lines.append(
                f"  {SWORD_CN[SWORDS[sid]]:<14} | {b1['n']:>6} | {b1['win']:>6.1f}% | {b1['avg']:>+8.2f}% | {b1['pf']:>6.2f} | "
                f"{tr_s:>16} | {bl_s:>16} || {b2['avg']:>+11.2f}% | {b2['pf']:>6.2f}"
            )

    # ================= 模块四：实盘心理与风控体检单 =================
    lines.append("\n" + "=" * 156)
    lines.append("🛡️ 【模块四 · 实盘心理与极端风控体检单（告诉你实盘最难熬时会亏多少、连亏几笔、每月胜率多高）】")
    for tag_r, obj_r in (("3仓·标准1x摩擦", st_base_3), ("2仓·标准1x摩擦", st_base_2), ("3仓·双倍2x极端摩擦", st_2x_3)):
        if not obj_r:
            continue
        lines.append(
            f"  • {tag_r:<16} | 月度胜率 {obj_r['pos_mos']}/{obj_r['mo_cnt']}月 ({obj_r['mo_win']:.1f}%) | "
            f"最长连亏 {obj_r['max_l_streak']} 笔 | 单笔最惨 {obj_r['worst_trade']:+.2f}% / 单笔最肥 {obj_r['best_trade']:+.2f}% | "
            f"最惨单月 {obj_r['worst_mo'][0]}({obj_r['worst_mo'][1]:+.1f}%) / 最肥单月 {obj_r['best_mo'][0]}({obj_r['best_mo'][1]:+.1f}%) | "
            f"最大回撤日 {obj_r['max_dd_date']}({obj_r['max_dd']:.1f}%)"
        )
        lines.append(f"    └─ 逐年收益：{obj_r['yr_ret']}")

    # ================= 模块五：2025~2026 最新 30 笔真实 3 仓成交全明细（通达信肉眼验真！） =================
    lines.append("\n" + "=" * 156)
    lines.append("🧾 【模块五 · 2025~2026 最新 30 笔真实 3 仓成交明细（标注剑号、精确买价/卖价与退出原因，直接打开通达信逐根核对！）】")
    if st_base_3:
        log_30 = [x for x in st_base_3["exec_log"] if x[3] >= "2025"][-30:]
        if not log_30:
            log_30 = st_base_3["exec_log"][-30:]
        lines.append(f"  {'剑号':<10} | {'代码':<6} | {'名称':<8} | {'T0信号日':<10} | {'T1买入日':<10} | {'买价':>6} | {'T1开盘':>7} | {'卖出日':<10} | {'卖价':>6} | {'净盈亏':>7} | 退出原因")
        lines.append("  " + "-" * 124)
        w30 = 0
        for x in log_30:
            sw_id, d_sig, d_buy, yr, code, sc, net_p, d_sell, sell_px, rsn_i, meta = x
            buy_px, op_p, gap_p, tn_v, o05_v, _, nm = meta
            if net_p > 0:
                w30 += 1
            lines.append(
                f"  {SWORDS[sw_id]:<10} | {code:<6} | {nm:<8} | {d_sig:<10} | {d_buy:<10} | {buy_px:>6.2f} | {op_p:>+6.2f}% | "
                f"{d_sell:<10} | {sell_px:>6.2f} | {net_p:>+6.2f}% | {EXIT_REASONS[rsn_i]}"
            )
        lines.append(f"  ▶ 以上最近 {len(log_30)} 笔实盘成交：{w30} 胜 {len(log_30)-w30} 负（近期胜率 {w30/max(len(log_30),1)*100:.1f}%），均盈 {sum(x[6] for x in log_30)/max(len(log_30),1):+.2f}%")
    lines.append("=" * 156)

    report = "\n".join(lines)
    summary_lines = [
        f"## V32.11 三剑合璧终极压力测试摘要 ({get_bj_now_str()})",
        f"- 有效主板：{total_stocks} 只 ｜ 日K总量：{total_bars:,} 根 ｜ 三剑信号：跳空{sw_raw_cnt[0]} / 首板{sw_raw_cnt[1]} / 圣杯{sw_raw_cnt[2]}",
        "",
        "### 🔥 7重魔鬼压力测试结果（3仓 & 2仓）",
    ] + stress_md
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
    print(f"\n✅ V32.11 三剑合璧终极压测战报已落盘（合并耗时 {time.time()-t_m0:.1f}s）！", flush=True)


def main():
    ap = argparse.ArgumentParser(description="V32.11 三剑合璧终极压测与2025~2026逐笔验真引擎")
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
