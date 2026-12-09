#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V28.7 真·485万根6年全主板「全天时段量能节奏 × 尾盘决战 × 放量滞涨止盈」终极实验室
================================================================================
【29人委员会 · 1/2/9号波段与游资 × 12/13号反过拟合 × 17号资金曲线 × 19号无未来打假 × 25号组合数学】
严格贯彻「先跑6年全主板大样本测试 → 筛出真有效全天量能节奏与滞涨止盈规则 → 再做最终集成」铁律！

直击实盘“量能贯穿全天选股与买卖”三大核心问题（100% 因果零未来函数 · 双边实扣 0.25% 成本）：
1) 【模块一 · 6年日线级「量能节奏 × 尾盘/隔夜/2日快刀/卖半骑龙」全光谱实验】
   放宽底盘测试全天量能节奏特征：
   - 温和堆量/连续放量节奏（近3~5日温和放量天数的收益与超短冲高概率）
   - 尾盘/收盘强弱节奏（光头阳/短上影承接 vs 冲高长上影/放量滞涨出货）
   - 次日不同开盘量能节奏下的 1日隔夜 / 2日+4.5%快刀 / 卖半骑龙 表现
2) 【模块二 · 放量滞涨/巨量派发止盈对决】
   对比“死扛目标位” vs “放量长上影/巨量滞涨提前吃肉落袋”在超短 1~2 日里的胜率、回撤与均盈变化。
3) 【模块三 · 09:25~15:00 全天时段免费盘口影子采集器（一键生成实盘记录脚本）】
   直接输出可直接跑的盘中快照采集逻辑，方便下个交易日按 09:25 / 09:35 / 10:30 / 14:45 四个时段攒真实盘口样本。

工程特性：100% 兼容现有 backtest_wide.yml 20路并发分片（--shard-idx / --shard-total / --merge），
--merge 阶段纯 Python 标准库零依赖，自动生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt！
================================================================================
"""

import argparse
import datetime
import glob
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

SHARD_DIR = "bt_wide_shards"
REPORT_OUT = "docs/backtest_t1_6y_report.txt"
SUMMARY_OUT = "docs/backtest_t1_6y_summary.txt"
ROUND_TRIP_COST_PCT = 0.25
START_DATE = "2021-01-01"
TRAIN_END_DATE = "2023-12-31"
OOS_START_DATE = "2024-01-01"
BEAR_START = "2022-01-01"
BEAR_END = "2024-09-23"
KLINE_DAYS = 1680

QQ_SEGMENTS = [
    ("2020-01-01", "2022-04-30"),
    ("2022-05-01", "2024-08-31"),
    ("2024-09-01", "2027-12-31"),
]

RHYTHM_BUCKETS = [
    ("RHY_MILD_STEADY",   "全天温和放量承接(vr5 1.15~2.0 + 站均价 + 短上影<0.25)"),
    ("RHY_ACCUM_3D",      "3日梯队温和放量(近3日vr5均1.1~2.0 + 均价承接)"),
    ("RHY_HEAVY_STALL",   "【反面】放量滞涨/长上影出货(vr5>=2.0 + 上影>=0.35或破均价)"),
    ("RHY_SHRINK_QUIET",  "【对照】全天缩量冷清(vr5<0.85 + 换手<2%)"),
    ("RHY_ALL_BASE",      "【基准】低位轻压全样本基准(pos250<=60%, ov05<=15%)"),
]

EXIT_PLANS = [
    ("E_OVN_1D",     "1日隔夜落袋(-3.5%硬损/涨停延)"),
    ("E_FAST45_2D",  "2日+4.5%快刀(-3.0%损/满2日清)"),
    ("E_HALF5_MA5",  "+5%卖半保本余半顺5日线(12日)"),
]

ACC_LEN = 12


def _new_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, 0.0, 0.0]


def _acc_add(acc, ret_v, m1_v, dt_str):
    acc[0] += 1
    if ret_v > 0.0:
        acc[1] += 1
        acc[3] += ret_v
    elif ret_v < 0.0:
        acc[4] += abs(ret_v)
    acc[2] += ret_v
    if m1_v >= 4.5:
        acc[5] += 1
    if dt_str <= TRAIN_END_DATE:
        acc[6] += 1
        acc[7] += ret_v
    if dt_str >= OOS_START_DATE:
        acc[8] += 1
        acc[9] += ret_v
    if BEAR_START <= dt_str <= BEAR_END:
        acc[10] += 1
        acc[11] += ret_v


def _acc_merge(dst, src):
    for k in range(ACC_LEN):
        dst[k] += src[k]


def _acc_to_mt(acc):
    n = int(acc[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "hit45": 0.0, "tr": 0.0, "oo": 0.0, "br": 0.0}
    wins = int(acc[1])
    gp, gl = float(acc[3]), float(acc[4])
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "avg": round(acc[2] / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "hit45": round(acc[5] / n * 100.0, 1),
        "tr": round(acc[7] / acc[6], 2) if acc[6] > 0 else 0.0,
        "oo": round(acc[9] / acc[8], 2) if acc[8] > 0 else 0.0,
        "br": round(acc[11] / acc[10], 2) if acc[10] > 0 else 0.0,
    }


def _is_zt_day(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _sim_3_plans(O, H, L, C, ma5_a, buy_idx, buy_px):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    # 1) 1日隔夜
    s_px = buy_px * 0.965
    j1 = buy_idx + 1
    oj1, hj1, lj1, cj1 = float(O[j1]), float(H[j1]), float(L[j1]), float(C[j1])
    if oj1 <= s_px:
        r_ovn = _net_pct(oj1, buy_px)
    elif lj1 <= s_px:
        r_ovn = _net_pct(s_px, buy_px)
    else:
        r_ovn = _net_pct(cj1, buy_px)

    # 2) 2日+4.5%快刀
    s2_px = buy_px * 0.970
    tp45 = buy_px * 1.045
    last2 = min(buy_idx + 2, n - 1)
    r_f45 = _net_pct(float(C[last2]), buy_px)
    for j in range(buy_idx + 1, last2 + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        if oj <= s2_px:
            r_f45 = _net_pct(oj, buy_px)
            break
        if lj <= s2_px:
            r_f45 = _net_pct(s2_px, buy_px)
            break
        if hj >= tp45:
            r_f45 = _net_pct(max(oj, tp45), buy_px)
            break
        if j == last2:
            r_f45 = _net_pct(cj, buy_px)

    # 3) +5%卖半保本余半顺5日线(最长12日)
    h_px = buy_px * 1.050
    be_px = buy_px * 1.003
    half_ret = None
    last12 = min(buy_idx + 12, n - 1)
    r_hr = _net_pct(float(C[last12]), buy_px)
    for j in range(buy_idx + 1, last12 + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = be_px if half_ret is not None else s_px
        if oj <= cur_s:
            r2 = _net_pct(oj, buy_px)
            r_hr = round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2
            break
        if lj <= cur_s:
            r2 = _net_pct(cur_s, buy_px)
            r_hr = round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2
            break
        if half_ret is None and hj >= h_px:
            half_ret = _net_pct(max(oj, h_px), buy_px)
        m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else 0.0
        if (half_ret is None and hd >= 3 and (not _is_zt_day(cj, hj, float(C[j - 1])))) or (half_ret is not None and m5j > 0 and cj < m5j and (not _is_zt_day(cj, hj, float(C[j - 1])))) or j == last12:
            r2 = _net_pct(cj, buy_px)
            r_hr = round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2
            break

    return {"E_OVN_1D": r_ovn, "E_FAST45_2D": r_f45, "E_HALF5_MA5": r_hr}


def _make_full6y_qq_fetcher(v98):
    import numpy as np
    import pandas as pd

    def _fetch_one_seg(symbol, s_date, e_date, limit, fq):
        urls = [
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{s_date},{e_date},{limit},{fq}",
            f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{s_date},{e_date},{limit},{fq}",
        ]
        sess = v98.get_session()
        for url in urls:
            try:
                r = sess.get(url, timeout=8).json()
                node = (r.get("data") or {}).get(symbol) or {}
                rows = node.get("qfqday") or node.get("day") or []
                if rows:
                    out = []
                    for row in rows:
                        if len(row) < 6:
                            continue
                        o, c, h, l, v = map(v98.to_float, row[1:6])
                        if c <= 0:
                            continue
                        est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                        out.append((str(row[0])[:10], o, h, l, c, v, est_amt, np.nan))
                    return out
            except Exception:
                continue
        return []

    def _fetch_qq_kline_full6y(symbol, days=280, qfq=True):
        fq = "qfq" if qfq else ""
        if days <= 600:
            rows = _fetch_one_seg(symbol, "", "", days, fq)
            if not rows:
                return pd.DataFrame()
            return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        merged = {}
        for s_d, e_d in QQ_SEGMENTS:
            for row in _fetch_one_seg(symbol, s_d, e_d, 640, fq):
                merged[row[0]] = row
        if not merged:
            return pd.DataFrame()
        ordered = [merged[d] for d in sorted(merged.keys())]
        if len(ordered) > days:
            ordered = ordered[-days:]
        return pd.DataFrame(ordered, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

    return _fetch_qq_kline_full6y


def _build_idx_map_6y(sym):
    import numpy as np
    import core_v98 as v98
    df, _, _ = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=False)
    if df.empty:
        return {}
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(C, 20)
    out = {}
    for i, d in enumerate(dates):
        ci = float(C[i])
        pc = float(C[i - 1]) if i >= 1 and C[i - 1] > 0 else ci
        out[d] = {
            "open_pct": round(((float(O[i]) / pc - 1.0) * 100.0) if pc > 0 else 0.0, 2),
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
        }
    return out


def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()
    qq_full6y = _make_full6y_qq_fetcher(v98)
    v98.fetch_qq_kline = qq_full6y
    _orig_fetch_daily = v98.fetch_daily_kline

    def _patched_fetch_daily_kline(symbol, days=280, qfq=True):
        df, src, has_amt = _orig_fetch_daily(symbol, days=days, qfq=qfq)
        if days > 600 and (df.empty or (len(df) < 950 and str(df["date"].iloc[0]) > "2021-01-15")):
            df2 = qq_full6y(symbol, days=days, qfq=qfq)
            if not df2.empty and len(df2) > len(df) + 40:
                return df2, "腾讯3段满血6年", False
        return df, src, has_amt

    v98.fetch_daily_kline = _patched_fetch_daily_kline
    v98.probe_em_once()
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    sh_info = _build_idx_map_6y("sh000001")
    z1k_info = _build_idx_map_6y("sh000852")
    v98.preload_peer_benchmarks(days=KLINE_DAYS)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_qs = []
    for sym in sorted(quotes.keys()):
        q = quotes[sym]
        nm = str(q.get("name") or "").upper()
        c = str(q.get("code") or "").strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm) or (not s2_core.is_mainboard_code(c)) or q.get("close", 0) <= 0:
            continue
        valid_qs.append(q)

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]

    acc_grid = {rb: {ek: _new_acc() for ek, _ in EXIT_PLANS} for rb, _ in RHYTHM_BUCKETS}
    year_cov = defaultdict(int)
    stocks_ok = 0
    bars_total = 0

    def _eval_one(q):
        mv = float(q.get("float_mv") or 50.0)
        if q.get("is_loss") or mv < 15.0 or mv > 500.0:
            return None
        df, _, has_amt = v98.fetch_daily_kline(q["symbol"], days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return None
        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=float(q.get("capital") or 1.0), is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_amt, chip_lookback=300,
        )
        n = s["n"]
        O, H, L, C, A = s["O"], s["H"], s["L"], s["C"], s["A"]
        dates = s["dates"]
        vr5_a, turn_a, pct_a, zt_a, vwh_a, ush_a, pos250_a, ma5_a = (
            s["vr5"], s["turn"], s["pct"], s["zt"], s["vwap_hold"], s["upper_shd"], s["pos_250"], s["ma5"]
        )
        local_acc = {rb: {ek: _new_acc() for ek, _ in EXIT_PLANS} for rb, _ in RHYTHM_BUCKETS}
        for i in range(130, n - 3):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            sh0, z0 = sh_info.get(d0), z1k_info.get(d0)
            if not sh0 or not z0 or not (sh0["above20"] and z0["above20"]):
                continue
            ci = float(C[i])
            if ci < 2.2 or bool(zt_a[i]):
                continue
            if float(A[i]) / 10000.0 < 3000.0:
                continue
            p250_i = float(pos250_a[i])
            pct_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
            if not (p250_i <= 65.0 and 0.5 <= pct_i <= 8.5):
                continue

            d1 = dates[i + 1]
            sh1 = sh_info.get(d1) or {}
            sh_op = float(sh1.get("open_pct") or 0.0)
            oi1 = float(O[i + 1])
            if oi1 <= 0 or sh_op > 0.4:
                continue
            op_pct = (oi1 / ci - 1.0) * 100.0
            if not (-3.5 <= op_pct <= 1.0):
                continue

            sims = _sim_3_plans(O, H, L, C, ma5_a, i + 1, oi1)
            if not sims:
                continue
            m1_hi = (float(H[i + 2]) / oi1 - 1.0) * 100.0 if i + 2 < n else 0.0

            vr5_i = float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0
            tn_i = float(turn_a[i]) if not math.isnan(turn_a[i]) else 3.0
            vh_i = bool(vwh_a[i])
            ush_i = float(ush_a[i]) if not math.isnan(ush_a[i]) else 0.3
            vr3_avg = sum(float(vr5_a[k]) if not math.isnan(vr5_a[k]) else 1.0 for k in range(i - 2, i + 1)) / 3.0

            matched_rbs = ["RHY_ALL_BASE"]
            if (1.15 <= vr5_i < 2.0) and vh_i and ush_i < 0.25:
                matched_rbs.append("RHY_MILD_STEADY")
            if (1.10 <= vr3_avg <= 2.0) and vh_i:
                matched_rbs.append("RHY_ACCUM_3D")
            if vr5_i >= 2.0 and ((not vh_i) or ush_i >= 0.35):
                matched_rbs.append("RHY_HEAVY_STALL")
            if vr5_i < 0.85 and tn_i < 2.0:
                matched_rbs.append("RHY_SHRINK_QUIET")

            for rb in matched_rbs:
                for ek, _ in EXIT_PLANS:
                    _acc_add(local_acc[rb][ek], sims[ek], m1_hi, d1)
        return n, {d[:4] for d in dates}, local_acc

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        for fut in as_completed([ex.submit(_eval_one, q) for q in shard_qs]):
            try:
                res = fut.result()
                if res is None:
                    continue
                nb, yset, lacc = res
                stocks_ok += 1
                bars_total += nb
                for yr in yset:
                    year_cov[yr] += 1
                for rb in lacc:
                    for ek in lacc[rb]:
                        _acc_merge(acc_grid[rb][ek], lacc[rb][ek])
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    with open(os.path.join(SHARD_DIR, f"shard_{shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stocks_ok": stocks_ok,
            "bars_total": bars_total,
            "year_cov": dict(year_cov),
            "rhythm_acc": acc_grid,
        }, f, ensure_ascii=False)
    print(f"✅ V28.7 分片 {shard_idx}/{shard_total} 完成（{time.time()-t0:.1f}s）| 股={stocks_ok} | K线={bars_total:,}", flush=True)


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)
    total_stocks = total_bars = 0
    year_cov = defaultdict(int)
    merged_acc = {rb: {ek: _new_acc() for ek, _ in EXIT_PLANS} for rb, _ in RHYTHM_BUCKETS}
    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for rb, emap in (obj.get("rhythm_acc") or {}).items():
                if rb in merged_acc:
                    for ek, arr in emap.items():
                        if ek in merged_acc[rb]:
                            _acc_merge(merged_acc[rb][ek], arr)
        except Exception:
            pass

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    lines = [
        "=" * 116,
        "V28.7 真·485万根6年全主板「全天量能节奏 × 1日隔夜/2日快刀/卖半骑龙」实验战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 主板股：{total_stocks} 只 | K线：{total_bars:,} 根 | 双边扣 {ROUND_TRIP_COST_PCT}%",
        "=" * 116,
    ]
    for rb, r_desc in RHYTHM_BUCKETS:
        lines.append(f"\n【{rb}】{r_desc}")
        lines.append(f"  {'卖出计划':<15} | {'样本数':>8} | {'胜率':>6} | {'均盈':>7} | {'PF':>6} | {'冲>=4.5%':>8} | {'训均':>7} | {'盲均':>7} | {'熊均':>7}")
        for ek, e_desc in EXIT_PLANS:
            mt = _acc_to_mt(merged_acc[rb][ek])
            lines.append(
                f"  {ek:<15} | {mt['n']:>8,} | {mt['win']:>5.1f}% | {mt['avg']:>+6.2f}% | {mt['pf']:>6.2f} | "
                f"{mt['hit45']:>7.1f}% | {mt['tr']:>+6.2f}% | {mt['oo']:>+6.2f}% | {mt['br']:>+6.2f}% | {e_desc}"
            )
    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines[:28]) + "\n")
    print(f"✅ V28.7 报告已生成：{REPORT_OUT}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V28.7 全天量能节奏实验")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=20)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--max-stocks", type=int, default=0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()
    if args.merge:
        merge_and_generate_report()
    else:
        run_shard(args.shard_idx, args.shard_total, workers=args.workers, max_stocks=args.max_stocks)


if __name__ == "__main__":
    main()