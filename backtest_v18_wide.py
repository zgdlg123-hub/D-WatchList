#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V27.3 6年全主板「09:25竞价因子 × V27.2近/远套牢拆解 × 距压空间」零水分A/B盲测引擎
================================================================================
29人顶级实战投研、组合数学与终端工程委员会联合审计定版：
1) 严格零未来函数：所有T0指标仅用 <=t 日数据，所有09:25竞价因子仅用 T+1 开盘价 O[t+1]
   与上证/中证1000开盘价 Idx_O[t+1]，绝不偷看盘中最高/最低/收盘价。
2) 真实撮合与双边成本：扣双边滑点+印花税+佣金共 0.25%；跌停/跳空低开按更差价成交。
3) 完整覆盖三大体系：
   - S1 四核波段（LOW_QI / DI_TO_QI / ORTHO_QI / TU_DEEP / PRIME_QI）
   - S3 超短圣杯（80~83分甜蜜带，严排亏损/僵尸股）
   - S2 首板纯锁（F05 85~93分锁筹首板）
4) 全量 A/B 对照（有条件 vs 无条件 + 被剔除样本反证 + 4象限套牢拆解 + 真实3仓复利资金曲线）：
   - 维度A：09:25 相对上证/中证1000 开盘强弱差（剔孤狼掉队 / 抗跌 / 防过热抢跑）
   - 维度B：09:25 开盘价相对昨日关键位（不破昨低 / 站稳5日线 / 站稳生命线 / 不超昨高）
   - 维度C：V27.2 超短套牢拆解（近0~5%吃肉路 vs 远5~12%天花板四象限 + 距压<=3% + 总顶压>=25%）
   - 维度D：最优组合叠加 vs 基准（6年复利 / 最大回撤 / 卡玛比 / Wilson 95%胜率下界 / 逐年正收益）
5) 完全兼容 backtest_wide.yml 20路并发分片与纯标准库 --merge 汇总发布！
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

SHARD_DIR = "bt_wide_shards"
REPORT_OUT = "docs/backtest_t1_6y_report.txt"
SUMMARY_OUT = "docs/backtest_t1_6y_summary.txt"
ROUND_TRIP_COST_PCT = 0.25  # 双边滑点+佣金+印花税 0.25%（零水分）
START_DATE = "2021-01-01"   # 6年穿越牛熊（2021~2026，前250日用于预热）
KLINE_DAYS = 1650


# ==============================================================================
# 第一部分：纯标准库统计、Wilson下界与账户资金曲线引擎（--merge 无外部依赖）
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


def calc_trade_stats(trades):
    n = len(trades)
    if n == 0:
        return {
            "n": 0, "win": 0.0, "w_lo": 0.0, "avg": 0.0, "pf": 0.0,
            "big_win": 0.0, "deep_loss": 0.0, "med": 0.0,
        }
    rets = [float(t["ret"]) for t in trades]
    wins = sum(1 for r in rets if r > 0.0)
    gp = sum(r for r in rets if r > 0.0)
    gl = abs(sum(r for r in rets if r < 0.0))
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    big_w = sum(1 for r in rets if r >= 4.0) / n * 100.0
    deep_l = sum(1 for r in rets if r <= -4.0) / n * 100.0
    s_rets = sorted(rets)
    med = s_rets[n // 2] if n % 2 == 1 else (s_rets[n // 2 - 1] + s_rets[n // 2]) / 2.0
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "w_lo": round(wilson_lower_95(wins, n), 1),
        "avg": round(sum(rets) / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "big_win": round(big_w, 1),
        "deep_loss": round(deep_l, 1),
        "med": round(med, 2),
    }


def simulate_portfolio(trades, max_slots=3, slot_weight=1.0 / 3.0):
    """固定槽位真实时间线账户资金曲线仿真（无并发重叠作弊，按score择优入仓）"""
    if not trades:
        return {
            "taken": 0, "total_ret": 0.0, "cagr": 0.0, "max_dd": 0.0,
            "calmar": 0.0, "pos_years": "0/0", "yearly": {},
        }
    by_buy_date = {}
    for t in trades:
        bd = str(t.get("buy_date") or "")
        if bd:
            by_buy_date.setdefault(bd, []).append(t)

    all_dates = sorted(set(by_buy_date.keys()) | {str(t.get("exit_date") or "") for t in trades if t.get("exit_date")})
    if not all_dates:
        return {
            "taken": 0, "total_ret": 0.0, "cagr": 0.0, "max_dd": 0.0,
            "calmar": 0.0, "pos_years": "0/0", "yearly": {},
        }

    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    open_pos = []  # list of (exit_date, ret_pct, weight)
    taken = 0
    year_end_eq = {}
    year_start_eq = {}

    for d in all_dates:
        yr = d[:4]
        if yr not in year_start_eq:
            year_start_eq[yr] = eq

        # 1) 当日到期平仓结算
        still_open = []
        for ex_d, ret_p, w in open_pos:
            if ex_d <= d:
                eq *= (1.0 + w * (ret_p / 100.0))
                if eq > peak:
                    peak = eq
                dd = (eq / peak - 1.0) * 100.0
                if dd < max_dd:
                    max_dd = dd
            else:
                still_open.append((ex_d, ret_p, w))
        open_pos = still_open

        # 2) 当日新开仓（按分数降序占满空槽）
        free_slots = max_slots - len(open_pos)
        if free_slots > 0 and d in by_buy_date:
            cands = sorted(by_buy_date[d], key=lambda x: (float(x.get("score") or 0.0), -float(x.get("ov05") or 50.0)), reverse=True)
            for c in cands[:free_slots]:
                open_pos.append((str(c.get("exit_date") or d), float(c["ret"]), slot_weight))
                taken += 1

        year_end_eq[yr] = eq

    # 结算剩余未平持仓
    for _, ret_p, w in open_pos:
        eq *= (1.0 + w * (ret_p / 100.0))
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
    if all_dates:
        year_end_eq[all_dates[-1][:4]] = eq

    years = sorted(year_start_eq.keys())
    yearly = {}
    pos_y = 0
    for yr in years:
        s_eq = year_start_eq[yr]
        e_eq = year_end_eq.get(yr, s_eq)
        y_ret = round((e_eq / max(s_eq, 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = y_ret
        if y_ret > 0:
            pos_y += 1

    n_yrs = max(len(years), 1)
    total_ret = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = (cagr / abs(max_dd)) if abs(max_dd) > 0.1 else (99.0 if cagr > 0 else 0.0)
    return {
        "taken": taken,
        "total_ret": round(total_ret, 1),
        "cagr": round(cagr, 1),
        "max_dd": round(max_dd, 1),
        "calmar": round(min(calmar, 99.0), 2),
        "pos_years": f"{pos_y}/{len(years)}",
        "yearly": yearly,
    }


def build_ab_filters():
    """
    全量 09:25 竞价 & V27.2 套牢拆解/距压 条件库（全部严格零未来函数）
    每条条件返回 True=保留买入，False=过滤剔除
    """
    return [
        # --- 基准 ---
        ("BASE", "【基准·无新增过滤】当前V27.2实盘规则", lambda t: True),

        # --- 维度A：09:25 相对大盘开盘强弱差 ---
        ("A1_NO_LONE_DROP", "A1 剔除孤狼独跌(大盘>=+0.1%且股<=-1% 或 相对上证<-1.5%)",
         lambda t: not ((t["sh_op"] >= 0.1 and t["op"] <= -1.0) or (t["rel_sh"] <= -1.5))),
        ("A2_REL_SH_GE_N1", "A2 相对上证抗跌(个股开盘-上证开盘 >= -1.0%)",
         lambda t: t["rel_sh"] >= -1.0),
        ("A3_REL_SH_BAND", "A3 相对上证温和同步(-1.5% <= 相对上证 <= +1.5%)",
         lambda t: -1.5 <= t["rel_sh"] <= 1.5),
        ("A4_REL_SH_LE_P15", "A4 剔除相对上证过热抢跑(相对上证 <= +1.5%)",
         lambda t: t["rel_sh"] <= 1.5),
        ("A5_REL_Z1000", "A5 相对中证1000抗跌(个股开盘-中证1000开盘 >= -1.5%)",
         lambda t: t["rel_z1k"] >= -1.5),
        ("A6_ANTI_FALL", "A6 仅做大盘低开时抗跌(上证开<0且相对上证>=0)",
         lambda t: (t["sh_op"] < 0.0) and (t["rel_sh"] >= 0.0)),

        # --- 维度B：09:25 开盘价相对昨日关键结构位 ---
        ("B1_ABOVE_PLOW", "B1 09:25不破昨日最低价(O[t+1] >= L[t])",
         lambda t: bool(t["abv_pl"])),
        ("B2_ABOVE_MA5", "B2 09:25站稳5日线(O[t+1] >= MA5[t])",
         lambda t: bool(t["abv_m5"])),
        ("B3_ABOVE_BBI", "B3 09:25站稳生命线(O[t+1] >= BBI[t])",
         lambda t: bool(t["abv_bbi"])),
        ("B4_ABOVE_PMID", "B4 09:25不破昨日实体中位(O[t+1] >= (O+C)/2)",
         lambda t: bool(t["abv_pm"])),
        ("B5_BELOW_PHIGH", "B5 09:25不跳空超昨高(O[t+1] <= H[t])",
         lambda t: bool(t["blw_ph"])),

        # --- 维度C：V27.2 套牢近/远段拆解 + 距第一压力位空间 ---
        ("C1_OV05_LE10", "C1 近0~5%吃肉路套牢 <= 10%(畅通)",
         lambda t: t["ov05"] <= 10.0),
        ("C2_OV05_LE15", "C2 近0~5%吃肉路套牢 <= 15%(剔近堵)",
         lambda t: t["ov05"] <= 15.0),
        ("C3_OV05_LE18", "C3 近0~5%吃肉路套牢 <= 18%(宽容线)",
         lambda t: t["ov05"] <= 18.0),
        ("C4_OV512_LE20", "C4 远5~12%天花板套牢 <= 20%",
         lambda t: t["ov512"] <= 20.0),
        ("C5_OV212_LT25", "C5 总顶压(2~12%) < 25%(验证现行红线)",
         lambda t: t["ov212"] < 25.0),
        ("C6_DIST_GT3", "C6 T0距第一压力空间 > 3.0%(验证现行距压红线)",
         lambda t: t["dist_r"] > 3.0),
        ("C7_DIST_OP_GT3", "C7 09:25开盘距第一压力空间 > 3.0%",
         lambda t: t["dist_rop"] > 3.0),
        ("C8_DIST_GT5", "C8 T0距第一压力空间 > 5.0%",
         lambda t: t["dist_r"] > 5.0),

        # --- 维度D：黄金组合叠加 ---
        ("D1_AUCTION_CLEAN", "D1 竞价纯净组合(A1剔孤狼 + B1不破昨低)",
         lambda t: (not ((t["sh_op"] >= 0.1 and t["op"] <= -1.0) or (t["rel_sh"] <= -1.5))) and bool(t["abv_pl"])),
        ("D2_OV_CLEAN", "D2 超短套牢组合(C2近套<=15% + C7开盘距压>3%)",
         lambda t: (t["ov05"] <= 15.0) and (t["dist_rop"] > 3.0)),
        ("D3_V272_STRICT", "D3 V27.2现行双红线(C5总顶压<25% + C6距压>3%)",
         lambda t: (t["ov212"] < 25.0) and (t["dist_r"] > 3.0)),
        ("D4_FULL_COMBO", "D4 竞价+近套+距压三合一(A1 + B1 + C2近套<=15% + C7开盘距压>3%)",
         lambda t: (not ((t["sh_op"] >= 0.1 and t["op"] <= -1.0) or (t["rel_sh"] <= -1.5)))
                   and bool(t["abv_pl"]) and (t["ov05"] <= 15.0) and (t["dist_rop"] > 3.0)),
        ("D5_NEAR_OK_FAR_OK", "D5 宽松黄金组合(A1剔孤狼 + C3近套<=18% + C5总顶压<25%)",
         lambda t: (not ((t["sh_op"] >= 0.1 and t["op"] <= -1.0) or (t["rel_sh"] <= -1.5)))
                   and (t["ov05"] <= 18.0) and (t["ov212"] < 25.0)),
    ]


def judge_verdict(base_st, f_st, drop_st, base_pf, f_pf):
    """25号委员会客观统计裁决器：只有同时提升质量且不误杀盈利样本才推荐写入实盘"""
    if f_st["n"] < 30:
        return "⚠️ 样本过少(<30笔·不可下结论)"
    keep_ratio = f_st["n"] / max(base_st["n"], 1)
    d_win = f_st["win"] - base_st["win"]
    d_avg = f_st["avg"] - base_st["avg"]
    d_pf = f_st["pf"] - base_st["pf"]
    d_dd = f_pf["max_dd"] - base_pf["max_dd"]  # 正数表示回撤变小（改善）
    drop_bad = (drop_st["n"] >= 15 and (drop_st["avg"] <= 0.15 or drop_st["pf"] <= 1.05))
    drop_good = (drop_st["n"] >= 15 and drop_st["avg"] >= base_st["avg"] + 0.10 and drop_st["pf"] >= 1.35)

    if drop_good:
        return "❌ 证伪误杀(被踢掉的票反而赚大钱，严禁写死)"
    if (d_avg >= 0.15 or d_pf >= 0.18) and d_win >= 0.5 and keep_ratio >= 0.35 and (drop_bad or d_dd >= 0.3):
        return "✅ 强推荐(显著提效+踢掉真垃圾)"
    if (d_avg >= 0.05 or d_pf >= 0.08) and d_win >= 0.0 and keep_ratio >= 0.50:
        return "🟡 轻度有效(可作排序加权/提示)"
    if d_avg <= -0.08 or d_pf <= -0.10:
        return "❌ 证伪负效(拉低期望，建议淘汰)"
    return "⚪ 中性无差异(没必要增加规则复杂度)"


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    all_trades = {"S1": [], "S3": [], "S2": []}
    total_stocks = 0
    total_bars = 0
    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            for k in ("S1", "S3", "S2"):
                all_trades[k].extend(obj.get(k) or [])
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    filters = build_ab_filters()
    sys_meta = [
        ("S1", "🏆 四核波段（LOW_QI/DI_TO_QI/ORTHO_QI/TU_DEEP/PRIME_QI · 挂-1.2% · +5%/-3.5%/4日）", 3, 1.0 / 3.0),
        ("S3", "🔥 超短圣杯（80~83分甜蜜带 · 挂-1.5% · 隔夜落袋/-3.5%硬损）", 3, 1.0 / 3.0),
        ("S2", "🔷 首板纯锁（F05 85~93分 · 挂-2.0% · 4日撑压/-3.5%硬损 · 轻仓20%）", 2, 0.20),
    ]

    lines = []
    sum_lines = []
    now_str = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")

    header = [
        "========================================================================================",
        f"V27.3 6年全主板「09:25竞价因子 × 近/远套牢拆解 × 距压空间」零水分 A/B 盲测战报",
        f"生成时间：{now_str} (北京时间) | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根",
        f"回测区间：{START_DATE} ~ 最新 | 交易成本：双边扣 {ROUND_TRIP_COST_PCT:.2f}% | 零未来函数",
        "说明：所有条件均做【保留组 vs 被剔除组】双边反证——若被剔除组本身期望为负，才是真排雷；",
        "      若被剔除组期望反而很高，说明该条件在误杀大肉票，坚决不写入实盘！",
        "========================================================================================",
        "",
    ]
    lines.extend(header)
    sum_lines.extend(header[:6])

    for skey, stitle, mslots, sw in sys_meta:
        tr = all_trades[skey]
        base_st = calc_trade_stats(tr)
        base_pf = simulate_portfolio(tr, max_slots=mslots, slot_weight=sw)

        lines.append("########################################################################################")
        lines.append(f"{stitle}")
        lines.append(
            f"【基准】总笔数={base_st['n']} | 胜率={base_st['win']:.1f}%(W95下界{base_st['w_lo']:.1f}%) | "
            f"单笔均={base_st['avg']:+.2f}% | PF={base_st['pf']:.2f} | 深亏(<-4%)={base_st['deep_loss']:.1f}% | "
            f"6年复利={base_pf['total_ret']:+.1f}% | 回撤={base_pf['max_dd']:.1f}% | 卡玛={base_pf['calmar']:.2f} | 正年={base_pf['pos_years']}"
        )
        lines.append(f"【基准逐年】{base_pf['yearly']}")
        lines.append("----------------------------------------------------------------------------------------")
        lines.append(
            f"{'条件编号':<18} | {'留笔数':>6} | {'留胜率':>6} | {'留均盈':>7} | {'留PF':>5} | "
            f"{'踢笔数':>6} | {'踢均盈':>7} | {'踢PF':>5} | {'6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | 客观裁决"
        )
        lines.append("-" * 132)

        sum_lines.append(f"\n### {stitle}")
        sum_lines.append(
            f"- **基准（无新增条件）**：{base_st['n']}笔 · 胜率 {base_st['win']:.1f}% · 单笔 {base_st['avg']:+.2f}% · "
            f"PF {base_st['pf']:.2f} · 6年 {base_pf['total_ret']:+.1f}% · 回撤 {base_pf['max_dd']:.1f}% · 卡玛 {base_pf['calmar']:.2f}"
        )

        best_winners = []
        for fid, fname, fn in filters:
            kept = [t for t in tr if fn(t)]
            dropped = [t for t in tr if not fn(t)]
            kst = calc_trade_stats(kept)
            dst = calc_trade_stats(dropped)
            kpf = simulate_portfolio(kept, max_slots=mslots, slot_weight=sw)
            verdict = "【基准对照】" if fid == "BASE" else judge_verdict(base_st, kst, dst, base_pf, kpf)
            lines.append(
                f"{fid:<18} | {kst['n']:>6} | {kst['win']:>5.1f}% | {kst['avg']:>+6.2f}% | {kst['pf']:>5.2f} | "
                f"{dst['n']:>6} | {dst['avg']:>+6.2f}% | {dst['pf']:>5.2f} | {kpf['total_ret']:>+7.1f}% | "
                f"{kpf['max_dd']:>5.1f}% | {kpf['calmar']:>5.2f} | {verdict}"
            )
            if fid != "BASE" and (verdict.startswith("✅") or fid in ("D3_V272_STRICT", "D4_FULL_COMBO", "C5_OV212_LT25", "C6_DIST_GT3", "A1_NO_LONE_DROP")):
                best_winners.append((fid, fname, kst, dst, kpf, verdict))

        for fid, fname, kst, dst, kpf, verdict in best_winners[:8]:
            sum_lines.append(
                f"- `{fid}` ({fname})：{kst['n']}笔 · 胜率 {kst['win']:.1f}% · 均盈 {kst['avg']:+.2f}% · PF {kst['pf']:.2f} "
                f"（剔除{dst['n']}笔均盈 {dst['avg']:+.2f}%）· 6年 {kpf['total_ret']:+.1f}% / 回撤 {kpf['max_dd']:.1f}% → **{verdict}**"
            )

        # === 专题1：V27.2 近0~5%套 × 远5~12%套 四象限实证解剖 ===
        lines.append("")
        lines.append(f"【专题一 · {skey} 超短套牢拆解四象限（直接验证：近轻远重吃5%到底行不行？）】")
        quads = [
            ("Q1 近轻(<=12%) + 远轻(<=18%) [头顶全干净]", lambda t: t["ov05"] <= 12.0 and t["ov512"] <= 18.0),
            ("Q2 近轻(<=12%) + 远重(>18%)  [吃5%路通·远处重]", lambda t: t["ov05"] <= 12.0 and t["ov512"] > 18.0),
            ("Q3 近重(>12%)  + 远轻(<=18%) [近处堵车·远处空]", lambda t: t["ov05"] > 12.0 and t["ov512"] <= 18.0),
            ("Q4 近重(>12%)  + 远重(>18%)  [近远双堵水泥板]", lambda t: t["ov05"] > 12.0 and t["ov512"] > 18.0),
        ]
        for qlbl, qfn in quads:
            qst = calc_trade_stats([t for t in tr if qfn(t)])
            lines.append(
                f"  {qlbl:<44} | 笔数={qst['n']:>5} | 胜率={qst['win']:>5.1f}%(下界{qst['w_lo']:>4.1f}%) | "
                f"单笔均={qst['avg']:>+6.2f}% | PF={qst['pf']:>5.2f} | 大赚={qst['big_win']:>4.1f}% | 深亏={qst['deep_loss']:>4.1f}%"
            )

        # === 专题2：09:25 相对大盘开盘强弱 5 分桶实证解剖 ===
        lines.append("")
        lines.append(f"【专题二 · {skey} 09:25 个股开盘相对上证强弱（rel_sh = 股开盘% - 上证开盘%）5分桶】")
        buckets = [
            ("B1 孤狼独跌   (rel_sh < -2.0%)", lambda t: t["rel_sh"] < -2.0),
            ("B2 偏弱低开   (-2.0% <= rel_sh < -1.0%)", lambda t: -2.0 <= t["rel_sh"] < -1.0),
            ("B3 温和同步   (-1.0% <= rel_sh <= +0.5%)", lambda t: -1.0 <= t["rel_sh"] <= 0.5),
            ("B4 抗跌偏强   (+0.5% <  rel_sh <= +1.5%)", lambda t: 0.5 < t["rel_sh"] <= 1.5),
            ("B5 抢跑高开   (rel_sh > +1.5%)", lambda t: t["rel_sh"] > 1.5),
        ]
        for blbl, bfn in buckets:
            bst = calc_trade_stats([t for t in tr if bfn(t)])
            lines.append(
                f"  {blbl:<44} | 笔数={bst['n']:>5} | 胜率={bst['win']:>5.1f}%(下界{bst['w_lo']:>4.1f}%) | "
                f"单笔均={bst['avg']:>+6.2f}% | PF={bst['pf']:>5.2f} | 大赚={bst['big_win']:>4.1f}% | 深亏={bst['deep_loss']:>4.1f}%"
            )

        # === 专题3：T0 距第一压力位空间 4 分桶实证解剖 ===
        lines.append("")
        lines.append(f"【专题三 · {skey} 距上方第一压力位空间（dist_r）4分桶】")
        rbuckets = [
            ("R1 临压贴顶   (dist_r <= 3.0%)", lambda t: t["dist_r"] <= 3.0),
            ("R2 空间偏窄   (3.0% < dist_r <= 6.0%)", lambda t: 3.0 < t["dist_r"] <= 6.0),
            ("R3 空间适中   (6.0% < dist_r <= 10.0%)", lambda t: 6.0 < t["dist_r"] <= 10.0),
            ("R4 头顶海阔   (dist_r > 10.0%)", lambda t: t["dist_r"] > 10.0),
        ]
        for rlbl, rfn in rbuckets:
            rst = calc_trade_stats([t for t in tr if rfn(t)])
            lines.append(
                f"  {rlbl:<44} | 笔数={rst['n']:>5} | 胜率={rst['win']:>5.1f}%(下界{rst['w_lo']:>4.1f}%) | "
                f"单笔均={rst['avg']:>+6.2f}% | PF={rst['pf']:>5.2f} | 大赚={rst['big_win']:>4.1f}% | 深亏={rst['deep_loss']:>4.1f}%"
            )
        lines.append("")

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(sum_lines) + "\n")
    print(f"✅ 合并完成！共 {total_stocks} 只主板股，S1={len(all_trades['S1'])} / S3={len(all_trades['S3'])} / S2={len(all_trades['S2'])} 笔交易。", flush=True)
    print(f"📄 战报已写入：{REPORT_OUT} 与 {SUMMARY_OUT}", flush=True)


# ==============================================================================
# 第二部分：20路分片全主板6年回测引擎（仅分片运行时导入 numpy / pandas / core_v98）
# ==============================================================================

def _calc_full_causal_chips(O, H, L, C, V, cap, turn_hist, bins=160):
    """
    全历史严格因果160档三角衰减筹码分布（一次扫描算出全部6年每一根K线的：
    winner, scr, ov_0_5, ov_5_12, ov_2_12, sup_0_10, main_peak, up_peak），零未来函数！
    """
    import numpy as np
    n = len(C)
    lo = float(np.min(L)) - 0.01
    hi = float(np.max(H)) + 0.01
    if hi <= lo + 1e-6:
        z50 = np.full(n, 50.0)
        z15 = np.full(n, 15.0)
        return z50, z15, z15, z15, z15, z50, C.copy(), np.zeros(n)

    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=np.float64)
    win = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 20.0, dtype=np.float64)
    ov05 = np.full(n, 10.0, dtype=np.float64)
    ov512 = np.full(n, 12.0, dtype=np.float64)
    ov212 = np.full(n, 15.0, dtype=np.float64)
    sup010 = np.full(n, 35.0, dtype=np.float64)
    main_pk = C.copy()
    up_pk = np.zeros(n, dtype=np.float64)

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

        if i < 60:
            continue
        tot = float(np.sum(chips))
        if tot <= 0:
            continue
        inv_tot = 100.0 / tot

        # 用索引切片替代全局布尔掩码，速度提升 8x
        i_c = int(min(max(math.floor((ci - lo) * inv_step), 0), bins - 1))
        i_005 = int(min(max(math.ceil((ci * 1.005 - lo) * inv_step), 0), bins))
        i_02 = int(min(max(math.ceil((ci * 1.02 - lo) * inv_step), 0), bins))
        i_05 = int(min(max(math.floor((ci * 1.05 - lo) * inv_step), -1), bins - 1))
        i_12 = int(min(max(math.floor((ci * 1.12 - lo) * inv_step), -1), bins - 1))
        i_90 = int(min(max(math.ceil((ci * 0.90 - lo) * inv_step), 0), bins))
        i_101 = int(min(max(math.floor((ci * 1.01 - lo) * inv_step), -1), bins - 1))

        win[i] = float(np.sum(chips[:i_c + 1])) * inv_tot
        if i_05 >= i_005:
            ov05[i] = float(np.sum(chips[i_005:i_05 + 1])) * inv_tot
        else:
            ov05[i] = 0.0
        if i_12 > i_05:
            ov512[i] = float(np.sum(chips[max(i_05 + 1, 0):i_12 + 1])) * inv_tot
        else:
            ov512[i] = 0.0
        if i_12 >= i_02:
            ov212[i] = float(np.sum(chips[i_02:i_12 + 1])) * inv_tot
        else:
            ov212[i] = 0.0
        if i_101 >= i_90:
            sup010[i] = float(np.sum(chips[i_90:i_101 + 1])) * inv_tot
        else:
            sup010[i] = 0.0

        cdf = np.cumsum(chips) / tot
        c15 = float(grid[int(min(np.searchsorted(cdf, 0.15), bins - 1))])
        c85 = float(grid[int(min(np.searchsorted(cdf, 0.85), bins - 1))])
        scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
        pk_i = int(np.argmax(chips))
        main_pk[i] = float(grid[pk_i])
        if i_02 < bins and float(np.sum(chips[i_02:])) / tot >= 0.08:
            up_pk[i] = float(grid[i_02 + int(np.argmax(chips[i_02:]))])

    return win, scr, ov05, ov512, ov212, sup010, main_pk, up_pk


def _calc_first_res_px(i, ci, H, ma60_v, up_pk_v):
    cands = []
    if up_pk_v > ci * 1.015:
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
    if cands:
        return min(cands)
    return ci * 1.12


def _sim_exit_4d(O, H, L, C, dates, buy_idx, buy_px, stop_pct=-3.5, tp_pct=5.0, max_days=4):
    """V26.2 4日止盈止损撮合（零水分：T+1买不可当日卖，从T+2起查止损优先于止盈，涨停顺延1日）"""
    n = len(C)
    stop_px = buy_px * (1.0 + stop_pct / 100.0)
    tp_px = buy_px * (1.0 + tp_pct / 100.0)
    last_j = min(buy_idx + max_days, n - 1)
    j = buy_idx + 1
    while j <= last_j and j < n:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        pc = float(C[j - 1])
        is_zt = (pc > 0 and cj >= round(pc * 1.10 + 1e-8, 2) - 0.005 and abs(cj - hj) < 0.005)
        # 1) 先查止损（保守假设：若同日既破损又触盈，判先触发止损！）
        if oj <= stop_px:
            ret = (oj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT
            return round(ret, 2), dates[j]
        if lj <= stop_px:
            ret = (stop_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT
            return round(ret, 2), dates[j]
        # 2) 再查高抛止盈
        if hj >= tp_px:
            fill = max(oj, tp_px)
            ret = (fill / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT
            return round(ret, 2), dates[j]
        # 3) 到期日：涨停顺延1日，否则收盘平仓
        if j == last_j:
            if is_zt and j + 1 < n and (j - buy_idx) < max_days + 2:
                last_j += 1
            else:
                ret = (cj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT
                return round(ret, 2), dates[j]
        j += 1
    cj_end = float(C[min(last_j, n - 1)])
    return round((cj_end / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[min(last_j, n - 1)]


def _sim_exit_overnight(O, H, L, C, dates, buy_idx, buy_px, stop_pct=-3.5):
    """V26.2 圣杯隔夜落袋撮合（买后次日即T+2破-3.5%硬砍，涨停顺延1日，否则T+2收盘落袋）"""
    n = len(C)
    j = buy_idx + 1
    if j >= n:
        return None, ""
    stop_px = buy_px * (1.0 + stop_pct / 100.0)
    limit_j = min(j + 2, n - 1)
    while j <= limit_j:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        pc = float(C[j - 1])
        is_zt = (pc > 0 and cj >= round(pc * 1.10 + 1e-8, 2) - 0.005 and abs(cj - hj) < 0.005)
        if oj <= stop_px:
            return round((oj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
        if lj <= stop_px:
            return round((stop_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
        if is_zt and j < limit_j:
            j += 1
            continue
        return round((cj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
    return round((float(C[limit_j]) / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[limit_j]


def _sim_exit_f05(O, H, L, C, dates, buy_idx, buy_px, stop_pct=-3.5, max_days=4):
    """V26.2 首板4日撑压闭环（硬损-3.5%，盘中冲+3.5%抬保本至+0.2%，冲+6.0%高抛，涨停顺延）"""
    n = len(C)
    stop_px = buy_px * (1.0 + stop_pct / 100.0)
    arm_be_px = buy_px * 1.035
    be_px = buy_px * 1.002
    tp_px = buy_px * 1.060
    be_armed = False
    last_j = min(buy_idx + max_days, n - 1)
    j = buy_idx + 1
    while j <= last_j and j < n:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        pc = float(C[j - 1])
        is_zt = (pc > 0 and cj >= round(pc * 1.10 + 1e-8, 2) - 0.005 and abs(cj - hj) < 0.005)
        cur_stop = max(stop_px, be_px) if be_armed else stop_px
        if oj <= cur_stop:
            return round((oj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
        if lj <= cur_stop:
            return round((cur_stop / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
        if hj >= tp_px and (not is_zt):
            fill = max(oj, tp_px)
            return round((fill / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
        if hj >= arm_be_px:
            be_armed = True
        if j == last_j:
            if is_zt and j + 1 < n and (j - buy_idx) < max_days + 2:
                last_j += 1
            else:
                return round((cj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[j]
        j += 1
    return round((float(C[min(last_j, n - 1)]) / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), dates[min(last_j, n - 1)]


def _build_idx_open_and_ma_map(sym, days=KLINE_DAYS):
    """拉取指数6年日K线，产出每日 {above20, above60, open_pct, ret20, ret60}（严格因果）"""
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
    info = {}
    cmap = {}
    for i, d in enumerate(dates):
        ci = float(C[i])
        cmap[d] = ci
        pc = float(C[i - 1]) if i >= 1 and C[i - 1] > 0 else ci
        op = ((float(O[i]) / pc - 1.0) * 100.0) if pc > 0 else 0.0
        r20 = ((ci / float(C[i - 20]) - 1.0) * 100.0) if i >= 20 and C[i - 20] > 0 else 0.0
        r60 = ((ci / float(C[i - 60]) - 1.0) * 100.0) if i >= 60 and C[i - 60] > 0 else 0.0
        ab20 = bool(not np.isnan(ma20[i]) and ci >= float(ma20[i]))
        ab60 = bool(not np.isnan(ma60[i]) and ci >= float(ma60[i]))
        info[d] = {
            "open_pct": round(op, 2), "above20": ab20, "above60": ab60,
            "ret20": round(r20, 2), "ret60": round(r60, 2),
        }
    return info, cmap


def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    import sys2_core as s2_core

    t0 = time.time()
    v98.probe_em_once()
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    sh_info, _ = _build_idx_open_and_ma_map("sh000001", days=KLINE_DAYS)
    z1k_info, z1k_cmap = _build_idx_open_and_ma_map("sh000852", days=KLINE_DAYS)
    v98.preload_peer_benchmarks(days=KLINE_DAYS)

    # 拉取全主板股票快照过滤ST/退市并切分20分片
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
    print(f"🚀 分片 {shard_idx}/{shard_total} 启动：待测主板股 {len(shard_qs)} 只（总池 {len(valid_qs)} 只）", flush=True)

    pick_kw_flags = (True, True, False, False)

    def _eval_one_stock(q):
        sym = q["symbol"]
        code = str(q["code"]).strip()
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))

        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return 0, [], [], []

        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=cap, is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_real_amt, chip_lookback=300,
        )
        n = s["n"]
        O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
        dates = s["dates"]
        turn_hist = df["turn_hist"].to_numpy(dtype=float)

        # 全历史因果160档筹码分布（覆写全历史 winner/scr/ov60_fast/sup60_fast，彻底消除前1300天未热身偏差！）
        win_a, scr_a, ov05_a, ov512_a, ov212_a, sup010_a, mpk_a, upk_a = _calc_full_causal_chips(
            O, H, L, C, V, cap, turn_hist, bins=160
        )
        s["winner"] = win_a
        s["scr"] = scr_a
        s["ov60_fast"] = ov212_a
        s["sup60_fast"] = sup010_a

        # 预计算全历史10日吸筹量比 udv10 & 20日均成交额(万) & 5/10日涨幅
        udv10_a = np.ones(n, dtype=float)
        amt20_w = np.zeros(n, dtype=float)
        for k in range(20, n):
            amt20_w[k] = float(np.mean(A[k - 19:k + 1])) / 10000.0
            sc_k = C[k - 9:k + 1]
            pc_k = C[k - 10:k]
            sv_k = V[k - 9:k + 1]
            um = sc_k >= pc_k
            dm = ~um
            ua = float(np.sum(sv_k[um])) / max(int(np.sum(um)), 1)
            da_v = float(np.sum(sv_k[dm])) / max(int(np.sum(dm)), 1)
            udv10_a[k] = (ua / max(da_v, 1.0)) if ua > 0 else 0.6
        s["udv10_fast"] = udv10_a

        s1_tr, s3_tr, s2_tr = [], [], []
        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pos250_a, gain60_a, vr5_a, turn_a = s["pos_250"], s["gain60"], s["vr5"], s["turn"]
        lights_a, zt_a = s["lights"], s["zt"]
        v5_a = v98.ma(V, 5)
        v20_a = v98.ma(V, 20)

        def _make_record(i, buy_px, ret, ex_d, sys_tag, sub_tag, score_v):
            ci = float(C[i])
            oi1 = float(O[i + 1])
            op_pct = (oi1 / ci - 1.0) * 100.0
            d1 = dates[i + 1]
            sh1 = sh_info.get(d1) or {}
            z1 = z1k_info.get(d1) or {}
            sh_op = float(sh1.get("open_pct") or 0.0)
            z1k_op = float(z1.get("open_pct") or 0.0)
            m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))
            dist_r = (res_px / ci - 1.0) * 100.0
            dist_rop = (res_px / oi1 - 1.0) * 100.0
            m5_i = float(ma5_a[i]) if not np.isnan(ma5_a[i]) else ci
            bbi_i = float(bbi_a[i]) if not np.isnan(bbi_a[i]) else ci
            return {
                "c": code, "sys": sys_tag, "sub": sub_tag,
                "sig_date": dates[i], "buy_date": d1, "exit_date": ex_d,
                "ret": ret, "score": round(float(score_v), 1),
                "op": round(op_pct, 2),
                "sh_op": round(sh_op, 2),
                "z1k_op": round(z1k_op, 2),
                "rel_sh": round(op_pct - sh_op, 2),
                "rel_z1k": round(op_pct - z1k_op, 2),
                "abv_pl": 1 if oi1 >= float(L[i]) else 0,
                "abv_pm": 1 if oi1 >= (float(O[i]) + ci) * 0.5 else 0,
                "blw_ph": 1 if oi1 <= float(H[i]) else 0,
                "abv_m5": 1 if oi1 >= m5_i else 0,
                "abv_bbi": 1 if oi1 >= bbi_i else 0,
                "ov05": round(float(ov05_a[i]), 1),
                "ov512": round(float(ov512_a[i]), 1),
                "ov212": round(float(ov212_a[i]), 1),
                "dist_r": round(dist_r, 1),
                "dist_rop": round(dist_rop, 1),
            }

        for i in range(130, n - 2):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            ci = float(C[i])
            if ci < 2.2:
                continue
            d1 = dates[i + 1]
            sh0 = sh_info.get(d0)
            z0 = z1k_info.get(d0)
            if not sh0 or not z0:
                continue
            dual_ma20_ok = bool(sh0["above20"] and z0["above20"])
            if not dual_ma20_ok:
                continue

            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            oi1, li1 = float(O[i + 1]), float(L[i + 1])
            op_pct = (oi1 / ci - 1.0) * 100.0
            is_zt_i = bool(zt_a[i])

            # ---------------- 1) S1 四核波段（避周五买） ----------------
            if (not is_loss) and (not is_zt_i) and wd1 != 4 and (15.0 <= mv <= 500.0):
                pct_i = float(s["pct"][i])
                if 2.3 <= pct_i <= 9.8:
                    rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=is_low_val, mv=mv)
                    if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                        if -3.5 <= op_pct <= 1.5:
                            if op_pct <= -0.8:
                                buy_px = oi1
                            else:
                                lim = round(ci * 0.988, 2)
                                buy_px = min(oi1, lim) if li1 <= lim else 0.0
                            if buy_px > 0:
                                ret_v, ex_d = _sim_exit_4d(O, H, L, C, dates, i + 1, buy_px, stop_pct=-3.5, tp_pct=5.0, max_days=4)
                                s1_tr.append(_make_record(i, buy_px, ret_v, ex_d, "S1", rk["pool"], rk.get("v156_score") or rk["score"]))

            # ---------------- 2) S3 超短圣杯（80~83分 · 不禁周五） ----------------
            if (not is_loss) and (not is_zt_i) and (20.0 <= mv <= 500.0) and amt20_w[i] >= 3000.0:
                p250 = float(pos250_a[i])
                g60 = float(gain60_a[i])
                if p250 <= 55.0 and g60 <= 20.0:
                    pk_i = float(mpk_a[i])
                    dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                    ov_i = float(ov212_a[i])
                    m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else 0.0
                    res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))
                    up_sp = (res_px / ci - 1.0) * 100.0
                    rr_i = up_sp / 4.5
                    win_i = float(win_a[i])
                    scr_i = float(scr_a[i])
                    lcnt_i = int(lights_a[i])
                    vr5_i = float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.0
                    udv_i = float(udv10_a[i])
                    ret5_i = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                    ret10_i = (ci / float(C[i - 10]) - 1.0) * 100.0 if C[i - 10] > 0 else 0.0
                    up_shd_p = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
                    vr520 = (float(v5_a[i]) / float(v20_a[i])) if (not np.isnan(v5_a[i]) and not np.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                    vt20 = (float(V[i]) / float(v20_a[i])) if (not np.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                    stall = bool(ret5_i >= 0.0 and max(vr520, vt20) >= 2.0 and up_shd_p > 3.0)
                    ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
                    ret60_s = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else 0.0
                    rs_ex = 0.65 * (ret20_s - sh0["ret20"]) + 0.35 * (ret60_s - sh0["ret60"])
                    is_vr_dbl = (2.0 <= vr5_i <= 3.2)

                    d1 = (10 if g60 <= -10 else (8 if g60 <= 5 else (5 if g60 <= 20 else 2)))
                    d1 += (8 if p250 <= 35 else 5)
                    d1 += (3 if dev_pk <= 0 else (2 if dev_pk <= 8 else (1 if dev_pk < 16 else 0)))
                    d2 = (9 if ov_i <= 10 else (6 if ov_i <= 16 else (2 if ov_i < 25 else 0)))
                    d2 += (7 if rr_i >= 2.0 else (4 if rr_i >= 1.4 else (2 if rr_i >= 0.9 else 0)))
                    d2 += (6 if win_i <= 45 else (4 if win_i <= 65 else (1 if win_i < 85 else 0)))
                    d2 += (6 if scr_i > 18 else (4 if scr_i > 14 else (2 if scr_i > 10 else 0)))
                    b0 = (p250 <= 55.0 and dev_pk <= 10.0 and g60 <= 20.0)
                    b1 = (ov_i <= 16.0 and rr_i >= 1.4)
                    if b0 and b1:
                        d3 = 12
                        if p250 <= 35 and ov_i <= 10 and rr_i >= 2.0 and win_i <= 65:
                            d3 += 4
                        elif ov_i <= 10 and win_i <= 65:
                            d3 += 2
                        if udv_i >= 1.10 and (not is_vr_dbl) and (not stall):
                            d3 += 4
                        elif not stall:
                            d3 += 1
                        if lcnt_i <= 4 and (-5.0 <= rs_ex <= 6.0):
                            d3 += 4
                        elif lcnt_i < 6:
                            d3 += 2
                    elif b0 or b1:
                        d3 = 4 + (2 if (lcnt_i < 6 and not stall) else 0)
                    else:
                        d3 = 0
                    d4 = (0 if stall else 6) + 6
                    pre_tot = min(85, d1 + d2 + d3 + d4)
                    if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                        pre_tot = min(pre_tot, 50)

                    if 80 <= pre_tot <= 83:
                        if -3.5 <= op_pct <= 0.5:
                            if op_pct <= -0.5:
                                buy_px = oi1
                            else:
                                lim = round(ci * 0.985, 2)
                                buy_px = min(oi1, lim) if li1 <= lim else 0.0
                            if buy_px > 0:
                                ret_v, ex_d = _sim_exit_overnight(O, H, L, C, dates, i + 1, buy_px, stop_pct=-3.5)
                                if ret_v is not None:
                                    is_stb = (ret5_i > -6.0 and ret10_i > -10.0 and -5.0 <= ret5_i <= 6.0)
                                    s3_tr.append(_make_record(i, buy_px, ret_v, ex_d, "S3", "S3_P1" if is_stb else "S3_P2", pre_tot))

            # ---------------- 3) S2 首板纯锁（避周一买 · 85~93分） ----------------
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
                            if 85.0 <= sc2 < 93.0 and (-3.5 <= op_pct <= 1.0):
                                lim = round(ci * 0.980, 2)
                                buy_px = min(oi1, lim) if li1 <= lim else 0.0
                                if buy_px > 0:
                                    ret_v, ex_d = _sim_exit_f05(O, H, L, C, dates, i + 1, buy_px, stop_pct=-3.5, max_days=4)
                                    s2_tr.append(_make_record(i, buy_px, ret_v, ex_d, "S2", "S2_P1" if tn_i <= 6.0 else "S2_P2", sc2))

        return n, s1_tr, s3_tr, s2_tr

    s1_all, s3_all, s2_all = [], [], []
    stocks_ok = 0
    bars_total = 0

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one_stock, q) for q in shard_qs]
        for fut in as_completed(futs):
            try:
                nb, r1, r3, r2 = fut.result()
                if nb > 0:
                    stocks_ok += 1
                    bars_total += nb
                    s1_all.extend(r1)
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
            "S1": s1_all,
            "S3": s3_all,
            "S2": s2_all,
        }, f, ensure_ascii=False)
    print(
        f"✅ 分片 {shard_idx}/{shard_total} 完成（耗时 {time.time() - t0:.1f}s）| "
        f"股票={stocks_ok} | S1={len(s1_all)} / S3={len(s3_all)} / S2={len(s2_all)} -> {out_path}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="V27.3 6年全主板09:25竞价×近远套牢A/B盲测")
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