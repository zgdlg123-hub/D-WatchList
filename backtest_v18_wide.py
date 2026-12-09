#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V27.7 真·485万根6年全主板「持仓守护 × 防假摔洗盘 × 防卖飞连板」专场回测实验室
================================================================================
【29人委员会 · 1/2/9号波段与游资博弈 × 12/13号反过拟合 × 17号资金曲线 × 19号无未来打假 × 25号组合数学】
直击实盘最大痛点——「选股已经很准，但盘中假摔把好票洗出去、固定+5%/+6%又把连板大牛卖飞」：
1) 统一锁定 V27.5 485万根实测最优买点，对四大池子（S1A精锐 / S1B正交启 / S3圣杯 / S2首板）
   同台真刀真枪 PK 16 套持仓守护与卖法：
   - 基准对照：x01_base_4d(旧4日+5%/-3.5%) · x02_supres_30(现行4日撑压) · x03_ovn_35(隔夜落袋)
   - 防假摔系列：x04_close_35_sr(尾盘确认止损-6.5%核/-3.5%收) · x05_t1buf_sr(首日防洗盘缓冲)
                x06_shrink_exempt(缩量假摔豁免) · x07_close_ma5_bbi(生命线尾盘守卫)
   - 防卖飞抓连板系列：x08_half5_ma5_c(👑+5%卖半顺5日线+尾盘防假摔) · x09_half5_ma5_i(卖半+盘中硬损对照)
                     x10_half4_trail(+4%卖半+余半高点回撤3.5%) · x11_full_trail35(全仓高点回撤3.5%骑连板)
                     x12_step_lock(全仓阶梯锁利+不封顶) · x13_ovn_ride(强留弱走·涨停/大阳自动骑龙)
                     x14_hybrid_king(🏆强留弱砍终极守护) · x15_hybrid_redcard(终极守护+四图红牌逃顶)
                     x16_ovn_close_only(防假摔隔夜·盘中仅-6.5%核按钮)
2) 专项模块二 · 【假摔洗盘尸体解剖】：
   精确统计买后 T+1~T+2 盘中触及 -3.0% / -3.5% 的票里，有多少是当日V反或5日内大涨>=+5%/涨停的「真假摔」，
   并横向对比「假摔大赚 vs 真崩续跌」在量能/下影/BBI/大盘共振/红牌/发生天数 6 维上的训/盲双段分界线！
3) 专项模块三 · 【连板大牛 / +12%大肉 防卖飞专项体检】：
   拎出所有买后 10 日内出现过 >=+12% 或涨停连板的超级牛股，统计每套卖法的真实平均吃肉率与连板捕捉率，
   并揭示「超级大牛启动前3天盘中最大假摔深度分布」！
4) 严格保留 6 重防过拟合防火墙：
   训练集(2021~2023) vs 样本外盲测(2024~2026) · 熊市压力段(2022~2024-09-23) · 500次日聚类配对置换(p_Perm) ·
   固定仓位槽真实6年复利与最大回撤/卡玛比 · 100% 兼容 backtest_wide.yml 20路并发分片，--merge 纯标准库零依赖！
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
ROUND_TRIP_COST_PCT = 0.25  # 双边滑点+印花税+佣金共 0.25%（零水分）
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

EXIT_SPECS = [
    ("x01_base_4d",        "旧基准 · 盘中-3.5%砍 / +5%全卖 / 4日强平(涨停延)"),
    ("x02_supres_30",      "现行V27.5 · 盘中-3.0%砍 / +3%保本 / 触压或+6%全卖(4日)"),
    ("x03_ovn_35",         "现行圣杯 · 盘中-3.5%砍 / T+1收盘隔夜落袋(涨停延)"),
    ("x04_close_35_sr",    "🛡️防假摔1 · 盘中仅-6.5%核 / 收盘破-3.5%砍 / +3%保本 / 触压+6%(4日)"),
    ("x05_t1buf_sr",       "🛡️防假摔2 · 首日盘中宽至-6.0%(收-3.5%砍) / 次日起-3.0% / 触压+6%(4日)"),
    ("x06_shrink_exempt",  "🛡️防假摔3 · 缩量(vr<1)触-3~-5.5%且尾盘站稳BBI豁免 / 放量立砍(4日)"),
    ("x07_close_ma5_bbi",  "🛡️防假摔4 · 生命线尾盘守卫(-7%核 / 收盘双破MA5与BBI或收-4.5%走·10日)"),
    ("x08_half5_ma5_c",    "👑防卖飞1 · 尾盘防假摔 + +5%卖半保本 + 余半顺5日线不封顶(最长15日)"),
    ("x09_half5_ma5_i",    "对照组 · 盘中-3.5%硬损 + +5%卖半保本 + 余半顺5日线不封顶(最长15日)"),
    ("x10_half4_trail",    "👑防卖飞2 · 尾盘防假摔 + +4%卖半保本 + 余半自高点回撤3.5%止盈(15日)"),
    ("x11_full_trail35",   "👑防卖飞3 · 全仓骑连板(尾盘防假摔 / +4%保本 / +7%起高点回撤3.5%·15日)"),
    ("x12_step_lock",      "👑防卖飞4 · 全仓阶梯锁利(+3.5保/+6锁3.5/+9锁6.5/+13锁10/+18锁14·15日)"),
    ("x13_ovn_ride",       "⚡强留弱走 · T+1涨停或收大阳>=+4%切顺5日线骑龙(10日) / 其余隔夜落袋"),
    ("x14_hybrid_king",    "🏆终极混合 · 尾盘防假摔 + T+1收<-2.5%弱退 + 3日死水清 + +5%卖半骑龙(15日)"),
    ("x15_hybrid_redcard", "🏆终极+红牌 · x14终极混合叠加四图负面红牌(破/落/雷/炸)收盘早逃"),
    ("x16_ovn_close_only", "⚡防假摔隔夜 · 盘中仅-6.5%核按钮(取消盘中-3.5%插针砍) / T+1收盘落袋"),
]


# ==============================================================================
# 第一部分：纯标准库统计、配对日聚类置换检验与资金曲线仿真（--merge 零三方依赖）
# ==============================================================================

def wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def calc_stats_from_rets(rets):
    n = len(rets)
    if n == 0:
        return {
            "n": 0, "win": 0.0, "w_lo": 0.0, "avg": 0.0, "pf": 0.0,
            "big_w": 0.0, "super_w": 0.0, "deep_l": 0.0, "med": 0.0, "sharpe": 0.0,
        }
    wins = sum(1 for r in rets if r > 0.0)
    gp = sum(r for r in rets if r > 0.0)
    gl = abs(sum(r for r in rets if r < 0.0))
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    avg = sum(rets) / n
    var = sum((r - avg) ** 2 for r in rets) / max(n - 1, 1)
    std = math.sqrt(var) if var > 0 else 0.0
    sharpe = (avg / std) if std > 1e-9 else 0.0
    s_rets = sorted(rets)
    med = s_rets[n // 2] if n % 2 == 1 else 0.5 * (s_rets[n // 2 - 1] + s_rets[n // 2])
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "w_lo": round(wilson_lower_95(wins, n), 1),
        "avg": round(avg, 2),
        "pf": round(min(pf, 99.0), 2),
        "big_w": round(sum(1 for r in rets if r >= 5.0) / n * 100.0, 1),
        "super_w": round(sum(1 for r in rets if r >= 10.0) / n * 100.0, 1),
        "deep_l": round(sum(1 for r in rets if r <= -4.5) / n * 100.0, 1),
        "med": round(med, 2),
        "sharpe": round(sharpe, 3),
    }


def paired_day_perm_p(items, cand_key, base_key, n_perm=500, seed=42):
    """按买入交易日聚类做配对符号翻转置换检验（检验新卖法相对基准卖法是否显著增厚单笔收益）"""
    by_day = defaultdict(list)
    diffs = []
    for it in items:
        rc = it["ex"].get(cand_key)
        rb = it["ex"].get(base_key)
        if rc is None or rb is None:
            continue
        d = float(rc[0]) - float(rb[0])
        by_day[it["d1"]].append(d)
        diffs.append(d)
    if len(diffs) < 15:
        return 1.0
    obs = sum(diffs) / len(diffs)
    if obs <= 0.0:
        return 1.0
    day_sums = [sum(v) for v in by_day.values()]
    tot_n = len(diffs)
    rng = random.Random(seed)
    exceed = 0
    for _ in range(n_perm):
        s_val = 0.0
        for ds in day_sums:
            s_val += ds if rng.random() < 0.5 else -ds
        if (s_val / tot_n) >= obs:
            exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def simulate_portfolio(items, tactic_key, cal_dates, cal_pos, max_slots=3, slot_weight=1.0 / 3.0):
    by_buy = defaultdict(list)
    exit_set = set()
    n_cal = len(cal_dates)
    hold_days_list = []
    for it in items:
        res = it["ex"].get(tactic_key)
        if res is None:
            continue
        ret_v, h_days = float(res[0]), int(res[1])
        bd = it["d1"]
        bi = cal_pos.get(bd)
        if bi is None:
            continue
        ei = min(bi + max(h_days, 1), n_cal - 1)
        ex_d = cal_dates[ei]
        by_buy[bd].append((float(it["sc"]), -float(it["o5"]), ret_v, ex_d, h_days))
        exit_set.add(ex_d)

    active = []
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    yr_start = {}
    yr_end = {}
    trades_done = 0

    for d in cal_dates:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = eq
        if d in exit_set and active:
            still = []
            for ex_d, r_pct, hd in active:
                if ex_d <= d:
                    eq *= (1.0 + slot_weight * (r_pct / 100.0))
                    trades_done += 1
                    hold_days_list.append(hd)
                else:
                    still.append((ex_d, r_pct, hd))
            active = still
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

        cands = by_buy.get(d)
        if cands and len(active) < max_slots:
            cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
            free = max_slots - len(active)
            for _, _, rv, ex_d, hd in cands[:free]:
                active.append((ex_d, rv, hd))
        yr_end[yr] = eq

    for _, r_pct, hd in active:
        eq *= (1.0 + slot_weight * (r_pct / 100.0))
        trades_done += 1
        hold_days_list.append(hd)
    if cal_dates:
        yr_end[cal_dates[-1][:4]] = eq
    if eq > peak:
        peak = eq
    dd = (eq / peak - 1.0) * 100.0
    if dd < max_dd:
        max_dd = dd

    yr_rets = {}
    pos_yrs = 0
    for yr in sorted(yr_start.keys()):
        if "2021" <= yr <= "2026" and yr_start[yr] > 0:
            r_y = round((yr_end[yr] / yr_start[yr] - 1.0) * 100.0, 1)
            yr_rets[yr] = r_y
            if r_y > 0:
                pos_yrs += 1
    tot_ret = round((eq - 1.0) * 100.0, 1)
    n_yrs = max(len(yr_rets), 1)
    cagr = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = round(cagr / max(abs(max_dd), 1.0), 2)
    avg_hd = round(sum(hold_days_list) / len(hold_days_list), 2) if hold_days_list else 0.0
    return {
        "trades": trades_done,
        "tot": tot_ret,
        "cagr": round(cagr, 1),
        "dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "yr_rets": yr_rets,
        "avg_hd": avg_hd,
    }


def _fmt_bucket_line(label, sub_list, total_ref):
    n = len(sub_list)
    if n == 0:
        return f"     {label:<24} | n=   0"
    fake_5 = sum(1 for x in sub_list if x["m5"] >= 5.0) / n * 100.0
    fake_zt = sum(1 for x in sub_list if x["zt5"] >= 1) / n * 100.0
    v_rec = sum(1 for x in sub_list if x["rec"] == 1) / n * 100.0
    real_bd = sum(1 for x in sub_list if x["c3"] <= -4.0) / n * 100.0
    avg_c3 = sum(x["c3"] for x in sub_list) / n
    avg_m5 = sum(x["m5"] for x in sub_list) / n
    tr_s = [x for x in sub_list if x["d1"] <= TRAIN_END_DATE]
    oo_s = [x for x in sub_list if x["d1"] >= OOS_START_DATE]
    tr_f = (sum(1 for x in tr_s if x["m5"] >= 5.0) / len(tr_s) * 100.0) if tr_s else 0.0
    oo_f = (sum(1 for x in oo_s if x["m5"] >= 5.0) / len(oo_s) * 100.0) if oo_s else 0.0
    ratio = n / max(total_ref, 1) * 100.0
    return (
        f"     {label:<24} | n={n:>4}({ratio:>4.1f}%) | 当日V反:{v_rec:>4.1f}% | 5日反涨>=5%:{fake_5:>4.1f}%(训{tr_f:>4.0f}/盲{oo_f:>4.0f}) "
        f"| 5日出板:{fake_zt:>4.1f}% | 3日真崩<=-4%:{real_bd:>4.1f}% | 3日均收:{avg_c3:>+5.2f}% / 5日均高:{avg_m5:>+5.2f}%"
    )


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    all_data = {"S1A": [], "S1B": [], "S3": [], "S2": []}
    daily_mkt = defaultdict(lambda: [0, 0, 0])
    cal_set = set()
    total_stocks = 0
    total_bars = 0
    year_cov = defaultdict(int)

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for d, vec in (obj.get("daily_mkt") or {}).items():
                cal_set.add(d)
                acc = daily_mkt[d]
                for k in range(3):
                    acc[k] += int(vec[k])
            for k in ("S1A", "S1B", "S3", "S2"):
                all_data[k].extend(obj.get(k) or [])
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    cal_dates = sorted(cal_set)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}

    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2026")
    now_str = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "==========================================================================================================",
        "V27.7 真·485万根6年全主板「持仓守护 × 防假摔洗盘 × 防卖飞连板」16套卖法终审实验室战报",
        f"生成时间：{now_str} (北京时间) | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根",
        f"逐年数据覆盖体检：{yr_cov_str}",
        f"训练集(样本内)：{START_DATE}~{TRAIN_END_DATE} | 盲测集(样本外)：{OOS_START_DATE}~最新 | 熊市压力段：{BEAR_START}~{BEAR_END}",
        f"严苛底线：双边扣 {ROUND_TRIP_COST_PCT:.2f}% 成本 · V27.5实测最优买点固定控制变量 · 盘中核按钮+收盘确认严格因果 · 零未来函数",
        "==========================================================================================================",
        "",
    ]
    sum_lines = list(lines[:7])

    pool_configs = [
        ("S1A", "🏆 一、四核精锐池（V27.5最优买法：09:25开-3.5~+1.0%直买 / +1.0~+1.5%挂-1.2%）", all_data["S1A"], "x02_supres_30", 3, 1.0 / 3.0),
        ("S1B", "🥈 二、正交高频【启】池（V27.5最优买法：挂-1.2%低吸 / 避相对沪<-2%孤狼）", all_data["S1B"], "x02_supres_30", 3, 1.0 / 3.0),
        ("S3",  "🔥 三、超短圣杯池（V27.5最优买法：80~83分 / 避大盘>+0.4%及红开 / 挂-1.5%）", all_data["S3"], "x03_ovn_35", 3, 1.0 / 3.0),
        ("S2",  "🔷 四、首板纯锁池（V27.5最优买法：85~93分 / 非周一 / 挂-2.5%深水禁>+0.5%）", all_data["S2"], "x02_supres_30", 2, 0.20),
    ]

    for pid, ptitle, items, base_key, mslots, sw in pool_configs:
        n_tot = len(items)
        lines.append("##########################################################################################################")
        lines.append(f"{ptitle}")
        lines.append(f"有效成交样本={n_tot} 笔 | 基准卖法={base_key} | 仿真槽位={mslots}仓(单仓{sw*100:.1f}%)")
        lines.append("##########################################################################################################")
        sum_lines.append(f"\n### {ptitle}（共 {n_tot} 笔）")

        if n_tot == 0:
            lines.append("  （暂无样本）\n")
            continue

        # === 模块一：16 套持仓守护与卖法全对决 ===
        lines.append("\n【模块一 · 16 套持仓守护与卖法全对决（含 21-23训 vs 24-26盲 · 熊市均盈 · 500次配对置换 p_Perm）】")
        lines.append(
            f"{'卖法代码':<18} | {'胜率':>5} | {'均盈':>6} | {'PF':>5} | {'大赚5+':>5} | {'暴赚10+':>6} | {'深亏':>5} | "
            f"{'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'均持':>4} | {'6年复利':>7} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | {'p_Perm':>6} | 规则说明"
        )
        lines.append("-" * 168)

        ranked_exits = []
        for ek, edesc in EXIT_SPECS:
            sub = [it for it in items if it["ex"].get(ek) is not None]
            if not sub:
                continue
            rets_all = [it["ex"][ek][0] for it in sub]
            rets_tr = [it["ex"][ek][0] for it in sub if it["d1"] <= TRAIN_END_DATE]
            rets_oo = [it["ex"][ek][0] for it in sub if it["d1"] >= OOS_START_DATE]
            rets_br = [it["ex"][ek][0] for it in sub if BEAR_START <= it["d1"] <= BEAR_END]
            sa = calc_stats_from_rets(rets_all)
            st = calc_stats_from_rets(rets_tr)
            so = calc_stats_from_rets(rets_oo)
            sb = calc_stats_from_rets(rets_br)
            pf_sim = simulate_portfolio(sub, ek, cal_dates, cal_pos, max_slots=mslots, slot_weight=sw)
            p_perm = 1.0 if ek == base_key else paired_day_perm_p(sub, ek, base_key, n_perm=500, seed=42)
            tag_b = " [基准]" if ek == base_key else ""
            lines.append(
                f"{ek:<18} | {sa['win']:>4.1f}% | {sa['avg']:>+5.2f}% | {sa['pf']:>5.2f} | {sa['big_w']:>4.1f}% | {sa['super_w']:>5.1f}% | {sa['deep_l']:>4.1f}% | "
                f"{st['avg']:>+5.2f}% | {so['avg']:>+5.2f}% | {sb['avg']:>+5.2f}% | {pf_sim['avg_hd']:>4.1f} | "
                f"{pf_sim['tot']:>+6.1f}% | {pf_sim['dd']:>5.1f}% | {pf_sim['calmar']:>5.2f} | {pf_sim['pos_yrs']:>4} | {p_perm:>6.4f} | {edesc}{tag_b}"
            )
            ranked_exits.append((ek, edesc, sa, st, so, sb, pf_sim, p_perm))

        ranked_by_calmar = sorted(ranked_exits, key=lambda x: (x[6]["calmar"], x[6]["tot"]), reverse=True)
        ranked_by_tot = sorted(ranked_exits, key=lambda x: (x[6]["tot"], x[6]["calmar"]), reverse=True)
        if ranked_by_calmar:
            c_ek, c_desc, c_sa, c_st, c_so, c_sb, c_pf, c_pp = ranked_by_calmar[0]
            lines.append(f"  🏆 卡玛比冠军：{c_ek} ({c_desc})")
            lines.append(f"     ↳ 6年={c_pf['tot']:+.1f}% | 回撤={c_pf['dd']:.1f}% | 卡玛={c_pf['calmar']:.2f} | 训{c_st['avg']:+.2f}%/盲{c_so['avg']:+.2f}% | p_Perm={c_pp:.4f} | 逐年={c_pf['yr_rets']}")
            sum_lines.append(f"- **卡玛冠军 `{c_ek}`**：6年 `{c_pf['tot']:+.1f}%` / 回撤 `{c_pf['dd']:.1f}%` / 卡玛 `{c_pf['calmar']:.2f}` / 均盈 `{c_sa['avg']:+.2f}%`(训`{c_st['avg']:+.2f}%`/盲`{c_so['avg']:+.2f}%`) / 正年 `{c_pf['pos_yrs']}`")
        if ranked_by_tot and ranked_by_tot[0][0] != ranked_by_calmar[0][0]:
            t_ek, t_desc, t_sa, t_st, t_so, t_sb, t_pf, t_pp = ranked_by_tot[0]
            lines.append(f"  🚀 复利总收益冠军：{t_ek} ({t_desc})")
            lines.append(f"     ↳ 6年={t_pf['tot']:+.1f}% | 回撤={t_pf['dd']:.1f}% | 卡玛={t_pf['calmar']:.2f} | 训{t_st['avg']:+.2f}%/盲{t_so['avg']:+.2f}% | p_Perm={t_pp:.4f} | 逐年={t_pf['yr_rets']}")
            sum_lines.append(f"- **复利冠军 `{t_ek}`**：6年 `{t_pf['tot']:+.1f}%` / 回撤 `{t_pf['dd']:.1f}%` / 卡玛 `{t_pf['calmar']:.2f}` / 均盈 `{t_sa['avg']:+.2f}%`(训`{t_st['avg']:+.2f}%`/盲`{t_so['avg']:+.2f}%`)")

        # === 模块二：假摔洗盘尸体解剖 ===
        lines.append("\n【模块二 · 「假摔洗盘」尸体解剖（买后 T+1~T+2 盘中触及 -3.0%/-3.5% 之后究竟发生了什么？）】")
        dips30 = [it["sk"] for it in items if it.get("sk") is not None]
        dips35 = [x for x in dips30 if x["dip35"] == 1]
        lines.append(
            f"  ▸ 触发盘中 <=-3.0% 砸盘：{len(dips30)}/{n_tot} 笔（占 {len(dips30)/n_tot*100:.1f}%）"
            f" ｜ 触发盘中 <=-3.5% 砸盘：{len(dips35)}/{n_tot} 笔（占 {len(dips35)/n_tot*100:.1f}%）"
        )
        if dips30:
            lines.append(_fmt_bucket_line("全部盘中触-3.0%样本", dips30, len(dips30)))
            if dips35:
                lines.append(_fmt_bucket_line("全部盘中触-3.5%样本", dips35, len(dips30)))
            lines.append("  ▸ 假摔 vs 真崩 6 维实时可观测分界线（全部零未来函数 · 训/盲双段校验）：")
            splits = [
                ("① 缩量砸盘(vr5<1.0)",      [x for x in dips30 if x["vr"] < 1.0]),
                ("① 温和放量(1.0<=vr<1.5)",  [x for x in dips30 if 1.0 <= x["vr"] < 1.5]),
                ("① 放量砸盘(vr5>=1.5)",     [x for x in dips30 if x["vr"] >= 1.5]),
                ("② 尾盘站稳BBI/收回-2%",    [x for x in dips30 if x["abv_bbi"] == 1 or x["rec"] == 1]),
                ("② 尾盘光脚破BBI未收回",    [x for x in dips30 if x["abv_bbi"] == 0 and x["rec"] == 0]),
                ("③ 随大盘跌(上证<=-0.5%)",  [x for x in dips30 if x["shp"] <= -0.5]),
                ("③ 逆势孤狼独跌(上证>=0%)", [x for x in dips30 if x["shp"] >= 0.0]),
                ("④ 浅洗针(-3.0%~-5.0%)",   [x for x in dips30 if -5.0 <= x["lowp"] <= -3.0]),
                ("④ 深砸核(<-5.0%)",         [x for x in dips30 if x["lowp"] < -5.0]),
                ("⑤ 无四图负面红牌",         [x for x in dips30 if x["red"] == 0]),
                ("⑤ 亮四图红牌(破/落/雷/炸)",[x for x in dips30 if x["red"] == 1]),
                ("⑥ 发生于买后第1天(T+1)",   [x for x in dips30 if x["day"] == 1]),
                ("⑥ 发生于买后第2天(T+2)",   [x for x in dips30 if x["day"] == 2]),
            ]
            for lbl, sub_sk in splits:
                lines.append(_fmt_bucket_line(lbl, sub_sk, len(dips30)))
            f5_all = sum(1 for x in dips30 if x["m5"] >= 5.0) / len(dips30) * 100.0
            sum_lines.append(f"- **假摔体检**：`{len(dips30)}/{n_tot}` ({len(dips30)/n_tot*100:.1f}%) 曾盘中触-3.0%，其中 **`{f5_all:.1f}%`** 5日内反涨>=+5%！")

        # === 模块三：连板大牛 / +12%大肉 防卖飞专项体检 ===
        monsters = [it for it in items if it["m10"] >= 12.0 or it["zt10"] >= 1]
        multi_b = [it for it in items if it["zt10"] >= 2]
        lines.append("\n【模块三 · 「连板大牛 / +12%大肉」防卖飞专项体检（10日内出涨停或最大涨幅>=+12%的超级标的）】")
        lines.append(
            f"  ▸ 10日内大牛/涨停标的总计：{len(monsters)}/{n_tot} 笔（占 {len(monsters)/n_tot*100:.1f}%）"
            f" ｜ 其中 2板及以上连板妖股：{len(multi_b)} 笔"
        )
        if monsters:
            nm = len(monsters)
            d_lt2 = sum(1 for it in monsters if it["min3"] <= -2.0) / nm * 100.0
            d_lt3 = sum(1 for it in monsters if it["min3"] <= -3.0) / nm * 100.0
            d_lt35 = sum(1 for it in monsters if it["min3"] <= -3.5) / nm * 100.0
            d_lt5 = sum(1 for it in monsters if it["min3"] <= -5.0) / nm * 100.0
            avg_max10 = sum(it["m10"] for it in monsters) / nm
            lines.append(
                f"  ▸ 大牛股理论10日均高：+{avg_max10:.1f}% ｜ 前3天盘中曾跌破 -2%:{d_lt2:.1f}% / -3%:{d_lt3:.1f}% / -3.5%:{d_lt35:.1f}% / -5%:{d_lt5:.1f}%"
            )
            lines.append(f"  {'卖法代码':<18} | {'大牛实得均盈':>10} | {'吃到>=10%占比':>12} | {'被洗亏出局占比':>12} | {'连板妖股均盈':>10} | 吃肉效率(实得/理论高)")
            lines.append("  " + "-" * 96)
            for ek, _ in EXIT_SPECS:
                m_rets = [it["ex"][ek][0] for it in monsters if it["ex"].get(ek) is not None]
                if not m_rets:
                    continue
                m_avg = sum(m_rets) / len(m_rets)
                m_10 = sum(1 for r in m_rets if r >= 10.0) / len(m_rets) * 100.0
                m_loss = sum(1 for r in m_rets if r < 0.0) / len(m_rets) * 100.0
                mb_rets = [it["ex"][ek][0] for it in multi_b if it["ex"].get(ek) is not None]
                mb_avg = (sum(mb_rets) / len(mb_rets)) if mb_rets else 0.0
                eff = (m_avg / max(avg_max10, 1.0)) * 100.0
                lines.append(
                    f"  {ek:<18} | {m_avg:>+9.2f}% | {m_10:>11.1f}% | {m_loss:>11.1f}% | {mb_avg:>+9.2f}% | {eff:>6.1f}%"
                )
        lines.append("")

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(sum_lines) + "\n")
    print(f"✅ V27.7 持仓守护专场终审战报已生成：{REPORT_OUT}（{len(lines)} 行）", flush=True)


# ==============================================================================
# 第二部分：全历史160档因果筹码 + 3段满血6年腾讯分页拉取 + 16套持仓守护引擎
# ==============================================================================

def _make_full6y_qq_fetcher(v98):
    """构建 3 段按年份分页拼接的腾讯日K抓取器，彻底绕开服务端 640 根硬截断！"""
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

        # 超过 600 根自动启动 3 段按年分页拼接（每段 <=570 交易日）
        merged = {}
        for s_d, e_d in QQ_SEGMENTS:
            seg_rows = _fetch_one_seg(symbol, s_d, e_d, 640, fq)
            for row in seg_rows:
                merged[row[0]] = row
        if not merged:
            return pd.DataFrame()
        ordered = [merged[d] for d in sorted(merged.keys())]
        if len(ordered) > days:
            ordered = ordered[-days:]
        return pd.DataFrame(ordered, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

    return _fetch_qq_kline_full6y


def _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=None, bins=160):
    import numpy as np
    n = len(C)
    lo = float(np.min(L)) - 0.01
    hi = float(np.max(H)) + 0.01
    if hi <= lo + 1e-6:
        z50 = np.full(n, 50.0, dtype=float)
        z15 = np.full(n, 15.0, dtype=float)
        return z50, np.full(n, 25.0), np.full(n, np.nan), z50, z15, z15, z15, z50, C.copy()

    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=np.float64)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 25.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    bot_sup = np.full(n, 30.0, dtype=np.float64)
    ov05 = np.full(n, 10.0, dtype=np.float64)
    ov512 = np.full(n, 12.0, dtype=np.float64)
    ov212 = np.full(n, 15.0, dtype=np.float64)
    sup010 = np.full(n, 35.0, dtype=np.float64)
    main_pk = C.copy()

    fallback_t = V / max(float(cap), 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)
    step = (hi - lo) / (bins - 1)
    inv_step = 1.0 / max(step, 1e-9)

    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        li, hii, ci, oi = float(L[i]), float(H[i]), float(C[i]), float(O[i])
        if hii <= li + 1e-6:
            idx = int(min(max(round((ci - lo) * inv_step), 0), bins - 1))
            chips[idx] += t
        else:
            mid = (oi + hii + li + ci) * 0.25
            b0 = int(min(max(math.floor((li - lo) * inv_step), 0), bins - 1))
            b1 = int(min(max(math.ceil((hii - lo) * inv_step), 0), bins - 1))
            if b1 <= b0:
                chips[b0] += t
            else:
                g = grid[b0:b1 + 1]
                w = np.where(
                    g <= mid,
                    (g - li) / max(mid - li, 1e-6),
                    (hii - g) / max(hii - mid, 1e-6),
                )
                w = np.maximum(w, 0.1)
                chips[b0:b1 + 1] += t * (w / float(np.sum(w)))

        if i < 55:
            continue
        tot = float(np.sum(chips))
        if tot <= 0:
            continue
        inv_tot = 100.0 / tot

        i_c = int(min(max(math.floor((ci - lo) * inv_step), 0), bins - 1))
        i_005 = int(min(max(math.ceil((ci * 1.005 - lo) * inv_step), 0), bins))
        i_015 = int(min(max(math.ceil((ci * 1.015 - lo) * inv_step), 0), bins))
        i_02 = int(min(max(math.ceil((ci * 1.02 - lo) * inv_step), 0), bins))
        i_05 = int(min(max(math.floor((ci * 1.05 - lo) * inv_step), -1), bins - 1))
        i_12 = int(min(max(math.floor((ci * 1.12 - lo) * inv_step), -1), bins - 1))
        i_85 = int(min(max(math.ceil((ci * 0.85 - lo) * inv_step), 0), bins))
        i_90 = int(min(max(math.ceil((ci * 0.90 - lo) * inv_step), 0), bins))
        i_101 = int(min(max(math.floor((ci * 1.01 - lo) * inv_step), -1), bins - 1))
        i_1015 = int(min(max(math.floor((ci * 1.015 - lo) * inv_step), -1), bins - 1))

        winners[i] = float(np.sum(chips[:i_c + 1])) * inv_tot
        ov05[i] = float(np.sum(chips[i_005:i_05 + 1])) * inv_tot if i_05 >= i_005 else 0.0
        ov512[i] = float(np.sum(chips[max(i_05 + 1, 0):i_12 + 1])) * inv_tot if i_12 > i_05 else 0.0
        ov212[i] = float(np.sum(chips[i_02:i_12 + 1])) * inv_tot if i_12 >= i_02 else 0.0
        sup010[i] = float(np.sum(chips[i_90:i_101 + 1])) * inv_tot if i_101 >= i_90 else 0.0
        bot_sup[i] = float(np.sum(chips[i_85:i_1015 + 1])) * inv_tot if i_1015 >= i_85 else 0.0

        cdf = np.cumsum(chips) / tot
        c15 = float(grid[int(min(np.searchsorted(cdf, 0.15), bins - 1))])
        c85 = float(grid[int(min(np.searchsorted(cdf, 0.85), bins - 1))])
        scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
        main_pk[i] = float(grid[int(np.argmax(chips))])
        if i_015 < bins and float(np.sum(chips[i_015:])) / tot >= 0.10:
            peak_up[i] = float(grid[i_015 + int(np.argmax(chips[i_015:]))])

    return winners, scr, peak_up, bot_sup, ov05, ov512, ov212, sup010, main_pk


def _calc_first_res_px(i, ci, H, ma60_v, up_pk_v):
    cands = []
    if not math.isnan(up_pk_v) and up_pk_v > ci * 1.015:
        cands.append(up_pk_v)
    if ma60_v > ci * 1.015:
        cands.append(ma60_v)
    if i >= 21:
        h20 = float(H[i - 20:i].max())
        if h20 > ci * 1.02:
            cands.append(h20)
    if i >= 61:
        h60 = float(H[i - 60:i].max())
        if h60 > ci * 1.025:
            cands.append(h60)
    return min(cands) if cands else ci * 1.12




def _is_zt_day(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _sim_all_16_exits(O, H, L, C, ma5_a, bbi_a, vr5_a, red_a, buy_idx, buy_px, res_px):
    """
    严格因果零未来函数 · 一次遍历为单笔交易精确计算全部 16 套持仓守护与卖出规则！
    每套返回 [净收益率%, 实际持股天数]（均双边实扣 ROUND_TRIP_COST_PCT = 0.25%）。
    """
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return {}
    out = {}

    def _safe(arr, idx, fallback):
        v = float(arr[idx])
        return fallback if (math.isnan(v) or v <= 0) else v

    # 1) x01_base_4d: 盘中-3.5%砍 / +5%全卖 / 4日(涨停延3天)
    def run_4d(stop_pct, tp_pct, max_d):
        s_px = buy_px * (1.0 + stop_pct / 100.0)
        t_px = buy_px * (1.0 + tp_pct / 100.0)
        last_j = min(buy_idx + max_d, n - 1)
        j = buy_idx + 1
        while j <= last_j and j < n:
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt = _is_zt_day(cj, hj, pc)
            if oj <= s_px:
                return [_net_pct(oj, buy_px), j - buy_idx]
            if lj <= s_px:
                return [_net_pct(s_px, buy_px), j - buy_idx]
            if hj >= t_px and (not zt):
                return [_net_pct(max(oj, t_px), buy_px), j - buy_idx]
            if j == last_j:
                if zt and j + 1 < n and (j - buy_idx) < max_d + 3:
                    last_j += 1
                else:
                    return [_net_pct(cj, buy_px), j - buy_idx]
            j += 1
        je = min(last_j, n - 1)
        return [_net_pct(float(C[je]), buy_px), max(1, je - buy_idx)]

    # 2) 撑压闭环家族：支持盘中硬损 / 尾盘确认防假摔 / 首日缓冲 / 缩量假摔豁免
    def run_supres(mode="intraday", stop_pct=-3.0, nuke_pct=-6.5, be_arm=3.0, tp_cap=6.0, max_d=4):
        s_px = buy_px * (1.0 + stop_pct / 100.0)
        nuke_px = buy_px * (1.0 + nuke_pct / 100.0)
        arm_px = buy_px * (1.0 + be_arm / 100.0)
        be_px = buy_px * 1.003
        tp_px = min(max(res_px * 0.995, buy_px * 1.035), buy_px * (1.0 + tp_cap / 100.0))
        armed = False
        last_j = min(buy_idx + max_d, n - 1)
        j = buy_idx + 1
        while j <= last_j and j < n:
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt = _is_zt_day(cj, hj, pc)
            hd = j - buy_idx
            cur_s = max(s_px, be_px) if armed else s_px

            if mode == "intraday" or (mode == "t1buf" and hd >= 2):
                if oj <= cur_s:
                    return [_net_pct(oj, buy_px), hd]
                if lj <= cur_s:
                    return [_net_pct(cur_s, buy_px), hd]
            elif mode in ("close", "t1buf"):
                intra_s = be_px if armed else nuke_px
                if oj <= intra_s:
                    return [_net_pct(oj, buy_px), hd]
                if lj <= intra_s:
                    return [_net_pct(intra_s, buy_px), hd]
            elif mode == "shrink_exempt":
                intra_s = be_px if armed else nuke_px
                if oj <= intra_s:
                    return [_net_pct(oj, buy_px), hd]
                if lj <= intra_s:
                    return [_net_pct(intra_s, buy_px), hd]
                if (not armed) and lj <= s_px:
                    vr_j = _safe(vr5_a, j, 1.2)
                    bbi_j = _safe(bbi_a, j, buy_px)
                    if not (vr_j < 1.0 and (cj >= bbi_j or cj >= buy_px * 0.975)):
                        return [_net_pct(min(cj, s_px), buy_px), hd]

            if hj >= tp_px and (not zt):
                return [_net_pct(max(oj, tp_px), buy_px), hd]
            if hj >= arm_px:
                armed = True

            if mode in ("close", "t1buf") and (not armed) and cj <= s_px:
                return [_net_pct(cj, buy_px), hd]

            if j == last_j:
                if zt and j + 1 < n and hd < max_d + 3:
                    last_j += 1
                else:
                    return [_net_pct(cj, buy_px), hd]
            j += 1
        je = min(last_j, n - 1)
        return [_net_pct(float(C[je]), buy_px), max(1, je - buy_idx)]

    # 3) 隔夜落袋家族（盘中硬损 vs 防假摔隔夜 vs 强留弱走骑龙）
    def run_ovn(mode="strict", stop_pct=-3.5, nuke_pct=-6.5):
        j = buy_idx + 1
        s_px = buy_px * (1.0 + stop_pct / 100.0)
        nuke_px = buy_px * (1.0 + nuke_pct / 100.0)
        if mode == "ride_strong":
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt1 = _is_zt_day(cj, hj, pc)
            if oj <= nuke_px:
                return [_net_pct(oj, buy_px), 1]
            if lj <= nuke_px:
                return [_net_pct(nuke_px, buy_px), 1]
            m5_1 = _safe(ma5_a, j, buy_px)
            is_strong = zt1 or ((cj / buy_px - 1.0) * 100.0 >= 4.0 and cj >= m5_1)
            if not is_strong:
                return [_net_pct(cj, buy_px), 1]
            peak_p = max(hj, cj)
            be_px = buy_px * 1.003
            end_j = min(buy_idx + 10, n - 1)
            k = j + 1
            while k <= end_j:
                ok, hk, lk, ck, pck = float(O[k]), float(H[k]), float(L[k]), float(C[k]), float(C[k - 1])
                ztk = _is_zt_day(ck, hk, pck)
                tr_s = max(be_px, peak_p * 0.965)
                if ok <= tr_s:
                    return [_net_pct(ok, buy_px), k - buy_idx]
                if lk <= tr_s and (not ztk):
                    return [_net_pct(tr_s, buy_px), k - buy_idx]
                if hk > peak_p:
                    peak_p = hk
                m5_k = _safe(ma5_a, k, buy_px)
                if (not ztk) and (ck < m5_k or k == end_j):
                    return [_net_pct(ck, buy_px), k - buy_idx]
                k += 1
            return [_net_pct(float(C[end_j]), buy_px), end_j - buy_idx]

        limit_j = min(j + 4, n - 1)
        while j <= limit_j:
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt = _is_zt_day(cj, hj, pc)
            intra_s = s_px if mode == "strict" else nuke_px
            if oj <= intra_s:
                return [_net_pct(oj, buy_px), j - buy_idx]
            if lj <= intra_s:
                return [_net_pct(intra_s, buy_px), j - buy_idx]
            if zt and j < limit_j:
                j += 1
                continue
            return [_net_pct(cj, buy_px), j - buy_idx]
        return [_net_pct(float(C[limit_j]), buy_px), max(1, limit_j - buy_idx)]

    # 4) 生命线尾盘守卫（x07_close_ma5_bbi）
    def run_ma5_bbi_close(nuke_pct=-7.0, close_stop=-4.5, max_d=10):
        nuke_px = buy_px * (1.0 + nuke_pct / 100.0)
        cs_px = buy_px * (1.0 + close_stop / 100.0)
        end_j = min(buy_idx + max_d, n - 1)
        j = buy_idx + 1
        while j <= end_j:
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt = _is_zt_day(cj, hj, pc)
            if oj <= nuke_px:
                return [_net_pct(oj, buy_px), j - buy_idx]
            if lj <= nuke_px:
                return [_net_pct(nuke_px, buy_px), j - buy_idx]
            m5_j = _safe(ma5_a, j, buy_px)
            bbi_j = _safe(bbi_a, j, buy_px)
            if (not zt) and (cj <= cs_px or (cj < m5_j and cj < bbi_j)):
                return [_net_pct(cj, buy_px), j - buy_idx]
            if j == end_j:
                if zt and j + 1 < n and (j - buy_idx) < max_d + 3:
                    end_j += 1
                else:
                    return [_net_pct(cj, buy_px), j - buy_idx]
            j += 1
        return [_net_pct(float(C[end_j]), buy_px), max(1, end_j - buy_idx)]

    # 5) 卖半顺5日线 / 卖半高点回撤 / 终极混合守护
    def run_half_rider(
        half_tp_pct=5.0,
        close_stop_only=True,
        stop_pct=-3.5,
        nuke_pct=-6.5,
        trail_pct=0.0,
        use_ma5_exit=True,
        t1_weak_cut=False,
        stale_days=0,
        use_redcard=False,
        max_d=15,
    ):
        s_px = buy_px * (1.0 + stop_pct / 100.0)
        nuke_px = buy_px * (1.0 + nuke_pct / 100.0)
        htp_px = buy_px * (1.0 + half_tp_pct / 100.0)
        be_px = buy_px * 1.003
        half_sold = False
        half_ret = 0.0
        peak_p = buy_px
        end_j = min(buy_idx + max_d, n - 1)
        j = buy_idx + 1
        while j <= end_j:
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt = _is_zt_day(cj, hj, pc)
            hd = j - buy_idx

            if not half_sold:
                intra_s = nuke_px if close_stop_only else s_px
                if oj <= intra_s:
                    return [_net_pct(oj, buy_px), hd]
                if lj <= intra_s:
                    return [_net_pct(intra_s, buy_px), hd]
            else:
                dyn_s = be_px
                if trail_pct > 0 and peak_p > buy_px * 1.04:
                    dyn_s = max(dyn_s, peak_p * (1.0 - trail_pct / 100.0))
                if oj <= dyn_s:
                    r2 = _net_pct(oj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2), hd]
                if lj <= dyn_s and (not zt):
                    r2 = _net_pct(dyn_s, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2), hd]

            if (not half_sold) and (not zt) and hj >= htp_px:
                fill_h = max(oj, htp_px)
                half_ret = _net_pct(fill_h, buy_px)
                half_sold = True

            if hj > peak_p:
                peak_p = hj

            m5_j = _safe(ma5_a, j, buy_px)
            if not half_sold:
                if close_stop_only and cj <= s_px:
                    return [_net_pct(cj, buy_px), hd]
                if t1_weak_cut and hd == 1 and (not zt):
                    mid_j = (oj + hj + lj + cj) * 0.25
                    if cj <= buy_px * 0.975 and cj < mid_j:
                        return [_net_pct(cj, buy_px), hd]
                if stale_days > 0 and hd >= stale_days and (not zt) and cj < buy_px * 1.015:
                    return [_net_pct(cj, buy_px), hd]
                if use_redcard and (not zt) and bool(red_a[j]):
                    return [_net_pct(cj, buy_px), hd]
            else:
                if use_redcard and (not zt) and bool(red_a[j]):
                    r2 = _net_pct(cj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2), hd]
                if use_ma5_exit and (not zt) and cj < m5_j:
                    r2 = _net_pct(cj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2), hd]

            if j == end_j:
                if zt and j + 1 < n and hd < max_d + 3:
                    end_j += 1
                else:
                    r_end = _net_pct(cj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r_end, 2) if half_sold else r_end, hd]
            j += 1
        r_end = _net_pct(float(C[end_j]), buy_px)
        return [round(0.5 * half_ret + 0.5 * r_end, 2) if half_sold else r_end, max(1, end_j - buy_idx)]

    # 6) 全仓动态回撤追踪 / 全仓阶梯锁利
    def run_full_dragon(mode="trail35", max_d=15):
        s_px = buy_px * 0.965
        nuke_px = buy_px * 0.935
        be_px = buy_px * 1.003
        peak_p = buy_px
        lock_px = 0.0
        end_j = min(buy_idx + max_d, n - 1)
        j = buy_idx + 1
        while j <= end_j:
            oj, hj, lj, cj, pc = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
            zt = _is_zt_day(cj, hj, pc)
            hd = j - buy_idx
            intra_s = max(nuke_px, lock_px) if lock_px > 0 else nuke_px
            if oj <= intra_s:
                return [_net_pct(oj, buy_px), hd]
            if lj <= intra_s and (not zt):
                return [_net_pct(intra_s, buy_px), hd]

            if hj > peak_p:
                peak_p = hj
            peak_pct = (peak_p / buy_px - 1.0) * 100.0

            if mode == "trail35":
                if peak_pct >= 7.0:
                    lock_px = max(lock_px, be_px, peak_p * 0.965)
                elif peak_pct >= 4.0:
                    lock_px = max(lock_px, be_px)
            else:
                for arm_g, lk_g in ((18.0, 14.0), (13.0, 10.0), (9.0, 6.5), (6.0, 3.5), (3.5, 0.3)):
                    if peak_pct >= arm_g:
                        lock_px = max(lock_px, buy_px * (1.0 + lk_g / 100.0))
                        break

            m5_j = _safe(ma5_a, j, buy_px)
            if lock_px <= 0 and cj <= s_px:
                return [_net_pct(cj, buy_px), hd]
            if mode == "step" and lock_px > 0 and (not zt) and cj < m5_j:
                return [_net_pct(cj, buy_px), hd]

            if j == end_j:
                if zt and j + 1 < n and hd < max_d + 3:
                    end_j += 1
                else:
                    return [_net_pct(cj, buy_px), hd]
            j += 1
        return [_net_pct(float(C[end_j]), buy_px), max(1, end_j - buy_idx)]

    out["x01_base_4d"]        = run_4d(-3.5, 5.0, 4)
    out["x02_supres_30"]      = run_supres("intraday", -3.0, -6.5, 3.0, 6.0, 4)
    out["x03_ovn_35"]         = run_ovn("strict", -3.5, -6.5)
    out["x04_close_35_sr"]    = run_supres("close", -3.5, -6.5, 3.0, 6.0, 4)
    out["x05_t1buf_sr"]       = run_supres("t1buf", -3.5, -6.0, 3.0, 6.0, 4)
    out["x06_shrink_exempt"]  = run_supres("shrink_exempt", -3.0, -6.5, 3.0, 6.0, 4)
    out["x07_close_ma5_bbi"]  = run_ma5_bbi_close(-7.0, -4.5, 10)
    out["x08_half5_ma5_c"]    = run_half_rider(5.0, True,  -3.5, -6.5, 0.0, True,  False, 0, False, 15)
    out["x09_half5_ma5_i"]    = run_half_rider(5.0, False, -3.5, -6.5, 0.0, True,  False, 0, False, 15)
    out["x10_half4_trail"]    = run_half_rider(4.0, True,  -3.5, -6.5, 3.5, False, False, 0, False, 15)
    out["x11_full_trail35"]   = run_full_dragon("trail35", 15)
    out["x12_step_lock"]      = run_full_dragon("step", 15)
    out["x13_ovn_ride"]       = run_ovn("ride_strong", -3.5, -6.5)
    out["x14_hybrid_king"]    = run_half_rider(5.0, True,  -3.5, -6.5, 3.5, True,  True,  3, False, 15)
    out["x15_hybrid_redcard"] = run_half_rider(5.0, True,  -3.5, -6.5, 3.5, True,  True,  3, True,  15)
    out["x16_ovn_close_only"] = run_ovn("close_only", -3.5, -6.5)
    return out


def _analyze_shakeout_and_monster(O, H, L, C, bbi_a, vr5_a, red_a, dates, sh_info, buy_idx, buy_px):
    n = len(C)
    j10_end = min(buy_idx + 10, n - 1)
    j3_end = min(buy_idx + 3, n - 1)
    max10_p = max(float(H[k]) for k in range(buy_idx + 1, j10_end + 1)) if j10_end > buy_idx else buy_px
    min3_p = min(float(L[k]) for k in range(buy_idx + 1, j3_end + 1)) if j3_end > buy_idx else buy_px
    zt10 = 0
    for k in range(buy_idx + 1, j10_end + 1):
        if _is_zt_day(float(C[k]), float(H[k]), float(C[k - 1])):
            zt10 += 1
    m10 = round((max10_p / buy_px - 1.0) * 100.0, 2)
    min3 = round((min3_p / buy_px - 1.0) * 100.0, 2)

    sk_rec = None
    for off in (1, 2):
        j = buy_idx + off
        if j >= n:
            break
        lj, cj, hj = float(L[j]), float(C[j]), float(H[j])
        low_pct = (lj / buy_px - 1.0) * 100.0
        if low_pct <= -3.0:
            close_pct = (cj / buy_px - 1.0) * 100.0
            bbi_j = float(bbi_a[j]) if (not math.isnan(float(bbi_a[j]))) else buy_px
            vr_j = float(vr5_a[j]) if (not math.isnan(float(vr5_a[j]))) else 1.0
            sh_j = sh_info.get(dates[j]) or {}
            sh_pct_j = float(sh_j.get("pct") or 0.0)
            j_c3 = min(j + 3, n - 1)
            j_m5 = min(j + 5, n - 1)
            c3_ret = round((float(C[j_c3]) / buy_px - 1.0) * 100.0, 2)
            m5_p = max(float(H[k]) for k in range(j, j_m5 + 1))
            m5_ret = round((m5_p / buy_px - 1.0) * 100.0, 2)
            zt5 = sum(1 for k in range(j, j_m5 + 1) if _is_zt_day(float(C[k]), float(H[k]), float(C[k - 1])))
            sk_rec = {
                "d1": dates[buy_idx],
                "day": off,
                "dip35": 1 if low_pct <= -3.5 else 0,
                "lowp": round(low_pct, 2),
                "rec": 1 if close_pct >= -2.0 else 0,
                "abv_bbi": 1 if cj >= bbi_j else 0,
                "vr": round(vr_j, 2),
                "shp": round(sh_pct_j, 2),
                "red": 1 if bool(red_a[j]) else 0,
                "c3": c3_ret,
                "m5": m5_ret,
                "zt5": zt5,
            }
            break
    return m10, zt10, min3, sk_rec


def _build_idx_open_and_ma_map(sym, days=KLINE_DAYS):
    import numpy as np
    import core_v98 as v98
    df, _, _ = v98.fetch_daily_kline(sym, days=days, qfq=False)
    if df.empty:
        return {}, {}
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(C, 20)
    ma60 = v98.ma(C, 60)
    info, cmap = {}, {}
    for i, d in enumerate(dates):
        ci = float(C[i])
        cmap[d] = ci
        pc = float(C[i - 1]) if i >= 1 and C[i - 1] > 0 else ci
        op = ((float(O[i]) / pc - 1.0) * 100.0) if pc > 0 else 0.0
        dpct = ((ci / pc - 1.0) * 100.0) if pc > 0 else 0.0
        r20 = ((ci / float(C[i - 20]) - 1.0) * 100.0) if i >= 20 and C[i - 20] > 0 else 0.0
        r60 = ((ci / float(C[i - 60]) - 1.0) * 100.0) if i >= 60 and C[i - 60] > 0 else 0.0
        info[d] = {
            "open_pct": round(op, 2),
            "pct": round(dpct, 2),
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
            "above60": bool(not np.isnan(ma60[i]) and ci >= float(ma60[i])),
            "ret20": round(r20, 2),
            "ret60": round(r60, 2),
        }
    return info, cmap


def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()

    def _patched_calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
        w, sc, pu, bs, _, _, _, _, _ = _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=turn_hist, bins=bins)
        return w, sc, pu, bs

    v98.calc_chip_metrics = _patched_calc_chip_metrics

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
    sh_info, _ = _build_idx_open_and_ma_map("sh000001", days=KLINE_DAYS)
    z1k_info, _ = _build_idx_open_and_ma_map("sh000852", days=KLINE_DAYS)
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
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not s2_core.is_mainboard_code(c):
            continue
        if q.get("close", 0) <= 0:
            continue
        valid_qs.append(q)

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]
    print(f"🚀 V27.7 持仓守护实验室 分片 {shard_idx}/{shard_total} 启动：待测主板股 {len(shard_qs)} 只", flush=True)

    pick_kw_flags = (True, True, False, False)

    def _eval_one_stock(q):
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))

        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return 0, set(), {}, [], [], [], []

        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=cap, is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
        )
        n = s["n"]
        O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
        dates = s["dates"]
        yrs_present = {d[:4] for d in dates}
        turn_hist = df["turn_hist"].to_numpy(dtype=float)

        win_a, scr_a, upk_a, _, ov05_a, ov512_a, ov212_a, _, mpk_a = _calc_full_causal_chips_fast(
            O, H, L, C, V, cap, turn_hist=turn_hist, bins=160
        )

        udv10_a = s["udv10_fast"]
        amt20_w = np.zeros(n, dtype=float)
        for k in range(20, n):
            amt20_w[k] = float(np.mean(A[k - 19:k + 1])) / 10000.0

        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pos250_a, gain60_a, vr5_a, turn_a = s["pos_250"], s["gain60"], s["vr5"], s["turn"]
        lights_a, zt_a, pct_a = s["lights"], s["zt"], s["pct"]
        v5_a = v98.ma(V, 5)
        v20_a = v98.ma(V, 20)

        red_a = np.zeros(n, dtype=bool)
        for rk_k in ("brk", "nuke", "bad_bomb", "mine_all", "r_po", "r_zha", "r_lei", "r_luo", "ortho_neg_hard_any"):
            if rk_k in s:
                red_a |= np.asarray(s[rk_k], dtype=bool)

        local_mkt = {}
        s1a_tr, s1b_tr, s3_tr, s2_tr = [], [], [], []

        def _pack_trade(i, score_v, bp, res_px):
            ex_d = _sim_all_16_exits(O, H, L, C, ma5_a, bbi_a, vr5_a, red_a, i + 1, bp, res_px)
            if not ex_d:
                return None
            m10, zt10, min3, sk_rec = _analyze_shakeout_and_monster(
                O, H, L, C, bbi_a, vr5_a, red_a, dates, sh_info, i + 1, bp
            )
            return {
                "d1": dates[i + 1],
                "sc": round(float(score_v), 1),
                "o5": round(float(ov05_a[i]), 1),
                "m10": m10,
                "zt10": zt10,
                "min3": min3,
                "sk": sk_rec,
                "ex": ex_d,
            }

        for i in range(130, n - 2):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            ci = float(C[i])
            if ci < 2.2:
                continue
            pct_i = float(pct_a[i])
            mk = local_mkt.get(d0)
            if mk is None:
                mk = [0, 0, 0]
                local_mkt[d0] = mk
            mk[0] += 1
            if pct_i > 0.0:
                mk[1] += 1
            if pct_i <= -9.5:
                mk[2] += 1

            d1 = dates[i + 1]
            sh0, z0 = sh_info.get(d0), z1k_info.get(d0)
            if not sh0 or not z0 or not (sh0["above20"] and z0["above20"]):
                continue
            sh1 = sh_info.get(d1) or {}
            sh_op = float(sh1.get("open_pct") or 0.0)

            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            oi1, li1 = float(O[i + 1]), float(L[i + 1])
            op_pct = (oi1 / ci - 1.0) * 100.0
            rel_sh = op_pct - sh_op
            is_zt_i = bool(zt_a[i])
            m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))

            # 1) S1A 四核精锐 + S1B 正交启（锁定 V27.5 最优买法）
            if (not is_loss) and (not is_zt_i) and wd1 != 4 and (15.0 <= mv <= 500.0) and float(win_a[i]) <= 78.0:
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=is_low_val, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                    if rk["pool"] != "ORTHO_QI":
                        bp1 = 0.0
                        if -3.5 <= op_pct <= 1.0:
                            bp1 = oi1
                        elif 1.0 < op_pct <= 1.5 and li1 <= round(ci * 0.988, 2):
                            bp1 = min(oi1, round(ci * 0.988, 2))
                        if bp1 > 0:
                            rec = _pack_trade(i, rk.get("v156_score") or rk["score"], bp1, res_px)
                            if rec:
                                s1a_tr.append(rec)
                    else:
                        if (-3.5 <= op_pct <= 1.5) and (rel_sh >= -2.0):
                            bp1b = oi1 if op_pct <= -0.8 else (min(oi1, round(ci * 0.988, 2)) if li1 <= round(ci * 0.988, 2) else 0.0)
                            if bp1b > 0:
                                rec = _pack_trade(i, rk.get("v156_score") or rk["score"], bp1b, res_px)
                                if rec:
                                    s1b_tr.append(rec)

            # 2) S3 超短圣杯（锁定 V27.5 最优买法：80~83分 + 避大盘>+0.4% + 避红开>0% + 挂-1.5%）
            if (not is_loss) and (not is_zt_i) and (20.0 <= mv <= 500.0) and amt20_w[i] >= 3000.0:
                p250 = float(pos250_a[i])
                g60 = float(gain60_a[i])
                if p250 <= 55.0 and g60 <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                    pk_i = float(mpk_a[i])
                    dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                    ov_i = float(ov212_a[i])
                    up_sp = (res_px / ci - 1.0) * 100.0
                    rr_i = up_sp / 4.5
                    win_i, scr_i = float(win_a[i]), float(scr_a[i])
                    lcnt_i = int(lights_a[i])
                    vr5_i = float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.0
                    udv_i = float(udv10_a[i])
                    ret5_i = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                    ret60_c = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else 0.0
                    g60_eff = min(g60, ret60_c)
                    up_shd_p = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
                    vr520 = (float(v5_a[i]) / float(v20_a[i])) if (not np.isnan(v5_a[i]) and not np.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                    vt20 = (float(V[i]) / float(v20_a[i])) if (not np.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                    stall = bool(ret5_i >= 0.0 and max(vr520, vt20) >= 2.0 and up_shd_p > 3.0)
                    ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
                    rs_ex = 0.65 * (ret20_s - sh0["ret20"]) + 0.35 * (ret60_c - sh0["ret60"])
                    is_vr_dbl = (2.0 <= vr5_i <= 3.2)

                    d1_s = (10 if g60_eff <= -10 else (8 if g60_eff <= 5 else (5 if g60_eff <= 20 else 2)))
                    d1_s += (8 if p250 <= 35 else 5)
                    d1_s += (3 if dev_pk <= 0 else (2 if dev_pk <= 8 else (1 if dev_pk < 16 else 0)))
                    d2_s = (9 if ov_i <= 10 else (6 if ov_i <= 16 else (2 if ov_i < 25 else 0)))
                    d2_s += (7 if rr_i >= 2.0 else (4 if rr_i >= 1.4 else (2 if rr_i >= 0.9 else 0)))
                    d2_s += (6 if win_i <= 45 else (4 if win_i <= 65 else (1 if win_i < 85 else 0)))
                    d2_s += (6 if scr_i > 18 else (4 if scr_i > 14 else (2 if scr_i > 10 else 0)))
                    b0 = (p250 <= 55.0 and dev_pk <= 10.0 and g60 <= 20.0)
                    b1 = (ov_i <= 16.0 and rr_i >= 1.4)
                    if b0 and b1:
                        d3_s = 12
                        if p250 <= 35 and ov_i <= 10 and rr_i >= 2.0 and win_i <= 65:
                            d3_s += 4
                        elif ov_i <= 10 and win_i <= 65:
                            d3_s += 2
                        if udv_i >= 1.10 and (not is_vr_dbl) and (not stall):
                            d3_s += 4
                        elif not stall:
                            d3_s += 1
                        if lcnt_i <= 4 and (-5.0 <= rs_ex <= 6.0):
                            d3_s += 4
                        elif lcnt_i < 6:
                            d3_s += 2
                    elif b0 or b1:
                        d3_s = 4 + (2 if (lcnt_i < 6 and not stall) else 0)
                    else:
                        d3_s = 0
                    d4_s = (0 if stall else 6) + 6
                    pre_tot = min(85, d1_s + d2_s + d3_s + d4_s)
                    if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                        pre_tot = min(pre_tot, 50)

                    if 80 <= pre_tot <= 83:
                        bp3 = oi1 if op_pct <= -0.5 else (min(oi1, round(ci * 0.985, 2)) if li1 <= round(ci * 0.985, 2) else 0.0)
                        if bp3 > 0:
                            rec = _pack_trade(i, pre_tot, bp3, res_px)
                            if rec:
                                s3_tr.append(rec)

            # 3) S2 首板纯锁（锁定 V27.5 最优买法：85~93分 + 非周一 + 挂-2.5%深水禁>+0.5%且避抢跑>+0.5%）
            if is_zt_i and wd1 != 0 and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0):
                is_flat = abs(float(H[i]) - float(L[i])) <= max(0.01, ci * 0.001)
                if (not is_flat) and (not bool(zt_a[i - 1])) and (not s2_core.is_f05_report_mine_date(d0)):
                    m20_i = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else ci * 2.0
                    tn_i = float(turn_a[i]) if not np.isnan(turn_a[i]) else 5.0
                    if ci > m20_i and (3.0 <= tn_i <= 10.0) and float(pos250_a[i]) <= 78.0 and float(gain60_a[i]) <= 30.0:
                        prev_amp = (float(H[i - 20:i].max()) - float(L[i - 20:i].min())) / max(float(L[i - 20:i].min()), 1e-6) * 100.0
                        w_v = V[i - 59:i + 1]
                        tot_v = float(np.sum(w_v))
                        typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) * 0.25
                        if tot_v > 0:
                            wc60 = float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0
                            ov60 = float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0
                        else:
                            wc60, ov60 = 50.0, 50.0
                        if (75.0 <= wc60 <= 96.5) and ov60 < 15.0 and prev_amp <= 26.0 and udv10_a[i] >= 1.15:
                            sc2 = min(round(90.0 - prev_amp * 0.35 + udv10_a[i] * 4.0 - ov60 * 0.35, 2), 99.0)
                            if (85.0 <= sc2 < 93.0) and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5):
                                lim25 = round(ci * 0.975, 2)
                                if li1 <= lim25:
                                    bp2 = min(oi1, lim25)
                                    rec = _pack_trade(i, sc2, bp2, res_px)
                                    if rec:
                                        s2_tr.append(rec)

        return n, yrs_present, local_mkt, s1a_tr, s1b_tr, s3_tr, s2_tr

    s1a_all, s1b_all, s3_all, s2_all = [], [], [], []
    shard_mkt = defaultdict(lambda: [0, 0, 0])
    year_cov = defaultdict(int)
    stocks_ok = 0
    bars_total = 0

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one_stock, q) for q in shard_qs]
        for fut in as_completed(futs):
            try:
                nb, yset, lmkt, r1a, r1b, r3, r2 = fut.result()
                if nb > 0:
                    stocks_ok += 1
                    bars_total += nb
                    for yr in yset:
                        year_cov[yr] += 1
                    for d, vec in lmkt.items():
                        acc = shard_mkt[d]
                        for k in range(3):
                            acc[k] += vec[k]
                    s1a_all.extend(r1a)
                    s1b_all.extend(r1b)
                    s3_all.extend(r3)
                    s2_all.extend(r2)
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    out_path = os.path.join(SHARD_DIR, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stocks_ok": stocks_ok,
            "bars_total": bars_total,
            "year_cov": dict(year_cov),
            "daily_mkt": dict(shard_mkt),
            "S1A": s1a_all,
            "S1B": s1b_all,
            "S3": s3_all,
            "S2": s2_all,
        }, f, ensure_ascii=False)
    print(
        f"✅ V27.7 分片 {shard_idx}/{shard_total} 完成（{time.time() - t0:.1f}s）| "
        f"股={stocks_ok} | K线={bars_total:,} | S1A={len(s1a_all)} / S1B={len(s1b_all)} / S3={len(s3_all)} / S2={len(s2_all)}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="V27.7 485万根6年持仓守护×防假摔×防卖飞连板实验室")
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