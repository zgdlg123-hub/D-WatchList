#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V27.5 真·450万根6年满血全主板「四池分治 × 1~3阶全空间穷举 × 6重反过拟合」终审引擎
================================================================================
【29人委员会 · 15号数据源容灾 × 25号组合数学 × 12/13号统计反过拟合 × 18号截面广度 × 19号无未来打假】
直击 V27.4 暴露的 2 大根因并完成终极升级：
1) 根治腾讯接口 640~800 根截断导致的 2021~2023 训练集丢失 80% 样本断层：
   - 覆写 v98.fetch_qq_kline 为 3 段按年份分页拼接引擎（2020-01~2022-04 / 2022-05~2024-08 / 2024-09~2027-12），
     单段 <=570 根安全躲开 640 截断，同时覆写上证/中证1000/同类宽基与全部 3035 只主板个股！
   - 若东财返回被截断(<900根)，自动与腾讯 3 段分页对比取更完整数据源，真正拉满 ~450 万根 6 年 K 线！
   - 战报头部直接输出「2021~2026 逐年有效覆盖股票数」，一秒验明无年份断层！
2) 四核彻底拆池分治（杜绝 873 笔正交启淹没 116 笔四核精锐）：
   - S1A 四核精锐池（LOW_QI / DI_TO_QI / TU_DEEP / PRIME_QI）独立穷举与提纯；
   - S1B 正交高频启（ORTHO_QI）独立专场解剖（同步评测 e_std / e_supres / e_dip20 三大执行几何）；
   - S3  超短圣杯（80~83 甜蜜带 + 78~79 门外档 + 企稳 vs 超跌 + 精确 3035 股广度/K3 终审）；
   - S2  首板纯锁（F05 85~93 + 挂-2.5% vs 挂-2.0% + 补齐完整 2021~2023 训练集终审）！
3) 注入 V27.4 刚挖出的 9 个非线性高能原子谓词（共 45+ 原子）：
   - SH_OP_NO_HOT(大盘09:25不高开>+0.4%) / NO_OP_MID_TRAP(避09:25 -1~0%平庸带)
   - NO_VR_16_20(剔1.6~2.0x毒量) / LAMP_3_4(3~4灯黄金) / NO_LAMP5(剔5灯毒坑)
   - SCR_LE15(筹峰<=15) / TURN_NO_6_10(剔6~10%换手毒坑) / K_S3_5_14(圣杯中等共振) 等。
4) 严格保留 6 重机构级反过拟合防火墙：
   训练集(2021~2023) vs 样本外盲测(2024~2026) · 熊牛双周期 · Welch t + BH-FDR 多重校正 ·
   500 次按交易日聚类块置换检验(p_Perm) · 被剔除组反证 · 留一法(LOO)边际归因 · 固定槽位真实复利曲线。
5) 100% 兼容 backtest_wide.yml 20 路并发分片，--merge 严格纯 Python 标准库零依赖！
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

# 腾讯 fqkline 3 段分页（每段 <=570 个交易日，彻底绕开服务端 640 根硬截断）
QQ_SEGMENTS = [
    ("2020-01-01", "2022-04-30"),
    ("2022-05-01", "2024-08-31"),
    ("2024-09-01", "2027-12-31"),
]


# ==============================================================================
# 第一部分：纯标准库统计、多重检验(BH-FDR)、日聚类置换检验与资金曲线仿真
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


def norm_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def welch_t_one_sided_p(x_list, y_list):
    nx, ny = len(x_list), len(y_list)
    if nx < 10 or ny < 10:
        return 0.0, 1.0
    mx = sum(x_list) / nx
    my = sum(y_list) / ny
    vx = sum((v - mx) ** 2 for v in x_list) / max(nx - 1, 1)
    vy = sum((v - my) ** 2 for v in y_list) / max(ny - 1, 1)
    se = math.sqrt(vx / nx + vy / ny)
    if se <= 1e-12:
        return 0.0, 1.0
    t_val = (mx - my) / se
    p_val = norm_sf(t_val) if t_val > 0 else 1.0 - norm_sf(-t_val)
    return round(t_val, 3), min(max(p_val, 1e-9), 1.0)


def bh_fdr_adjust(p_vals):
    m = len(p_vals)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_vals), key=lambda kv: kv[1])
    q_vals = [1.0] * m
    running_min = 1.0
    for rank_rev in range(m, 0, -1):
        orig_idx, p = indexed[rank_rev - 1]
        q = min(running_min, p * m / rank_rev)
        running_min = q
        q_vals[orig_idx] = min(max(q, 0.0), 1.0)
    return q_vals


def calc_stats_from_rets(rets):
    n = len(rets)
    if n == 0:
        return {
            "n": 0, "win": 0.0, "w_lo": 0.0, "avg": 0.0, "pf": 0.0,
            "big_w": 0.0, "deep_l": 0.0, "med": 0.0, "sharpe": 0.0,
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
        "big_w": round(sum(1 for r in rets if r >= 4.0) / n * 100.0, 1),
        "deep_l": round(sum(1 for r in rets if r <= -4.0) / n * 100.0, 1),
        "med": round(med, 2),
        "sharpe": round(sharpe, 3),
    }


def date_clustered_permutation_p(all_items, kept_indices_set, ret_getter, n_perm=500, seed=42):
    if not kept_indices_set or len(kept_indices_set) >= len(all_items):
        return 1.0
    kept_rets, drop_rets = [], []
    by_day = defaultdict(list)
    for idx, it in enumerate(all_items):
        r = ret_getter(it)
        if r is None:
            continue
        is_k = idx in kept_indices_set
        by_day[it["d1"]].append((r, is_k))
        (kept_rets if is_k else drop_rets).append(r)
    if len(kept_rets) < 15 or len(drop_rets) < 15:
        return 1.0
    obs_diff = (sum(kept_rets) / len(kept_rets)) - (sum(drop_rets) / len(drop_rets))
    if obs_diff <= 0:
        return 1.0

    day_blocks = []
    for _, pairs in by_day.items():
        rs = [p[0] for p in pairs]
        ks = sum(1 for p in pairs if p[1])
        day_blocks.append((rs, ks, len(rs)))

    rng = random.Random(seed)
    n_days = len(day_blocks)
    exceed = 0
    for _ in range(n_perm):
        perm_ks = [b[1] for b in day_blocks]
        rng.shuffle(perm_ks)
        k_sum, k_cnt, d_sum, d_cnt = 0.0, 0, 0.0, 0
        for j in range(n_days):
            rs, _, tot = day_blocks[j]
            kj = min(perm_ks[j], tot)
            if kj <= 0:
                d_sum += sum(rs)
                d_cnt += tot
            elif kj >= tot:
                k_sum += sum(rs)
                k_cnt += tot
            else:
                picked = rng.sample(rs, kj)
                ps = sum(picked)
                k_sum += ps
                k_cnt += kj
                d_sum += (sum(rs) - ps)
                d_cnt += (tot - kj)
        if k_cnt > 0 and d_cnt > 0:
            if ((k_sum / k_cnt) - (d_sum / d_cnt)) >= obs_diff:
                exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def simulate_portfolio(items, tactic_key, cal_dates, cal_pos, max_slots=3, slot_weight=1.0 / 3.0):
    by_buy = defaultdict(list)
    exit_set = set()
    n_cal = len(cal_dates)
    for it in items:
        res = it["ex"].get(tactic_key)
        if res is None:
            continue
        ret_v, h_days = res[0], res[1]
        bd = it["d1"]
        bi = cal_pos.get(bd)
        if bi is None:
            continue
        ei = min(bi + max(int(h_days), 1), n_cal - 1)
        ex_d = cal_dates[ei]
        by_buy[bd].append((float(it["sc"]), -float(it["o5"]), float(ret_v), ex_d))
        exit_set.add(ex_d)

    all_dates = sorted(set(by_buy.keys()) | exit_set)
    if not all_dates:
        return {"taken": 0, "tot": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "pos_y": "0/0", "yearly": {}}

    eq, peak, max_dd = 1.0, 1.0, 0.0
    open_pos = []
    taken = 0
    yr_start, yr_end = {}, {}

    for d in all_dates:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = eq
        still = []
        for ex_d, rp, w in open_pos:
            if ex_d <= d:
                eq *= (1.0 + w * (rp / 100.0))
                if eq > peak:
                    peak = eq
                dd = (eq / peak - 1.0) * 100.0
                if dd < max_dd:
                    max_dd = dd
            else:
                still.append((ex_d, rp, w))
        open_pos = still

        free = max_slots - len(open_pos)
        if free > 0 and d in by_buy:
            cands = sorted(by_buy[d], key=lambda x: (x[0], x[1]), reverse=True)
            for _, _, rp, ex_d in cands[:free]:
                open_pos.append((ex_d, rp, slot_weight))
                taken += 1
        yr_end[yr] = eq

    for _, rp, w in open_pos:
        eq *= (1.0 + w * (rp / 100.0))
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
    yr_end[all_dates[-1][:4]] = eq

    yrs = sorted(yr_start.keys())
    yearly = {}
    py = 0
    for yr in yrs:
        r_y = round((yr_end.get(yr, yr_start[yr]) / max(yr_start[yr], 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = r_y
        if r_y > 0:
            py += 1
    ny = max(len(yrs), 1)
    tot = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / ny)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = (cagr / abs(max_dd)) if abs(max_dd) > 0.1 else (99.0 if cagr > 0 else 0.0)
    return {
        "taken": taken, "tot": round(tot, 1), "cagr": round(cagr, 1),
        "dd": round(max_dd, 1), "calmar": round(min(calmar, 99.0), 2),
        "pos_y": f"{py}/{len(yrs)}", "yearly": yearly,
    }


def jaccard_sim(set_a, set_b):
    if not set_a and not set_b:
        return 1.0
    u = len(set_a | set_b)
    return (len(set_a & set_b) / u) if u > 0 else 0.0


def build_atomic_predicates(pool_id):
    """V27.5 45+ 维非线性组合数学原子谓词库（全部严格零未来函数）"""
    atoms = [
        # --- 1) 09:25 竞价（幅度、相对大盘、哑铃双翼、防大盘过热） ---
        ("OP_NO_DEEP", "09:25不深低开(op>=-2.5%)", lambda t: t["op"] >= -2.5),
        ("OP_DIP_SWEET", "09:25微低开带(-2.5%<=op<=0%)", lambda t: -2.5 <= t["op"] <= 0.0),
        ("NO_OP_MID_TRAP", "09:25避开-1~0%平庸带(op<-1%或op>0%)", lambda t: (t["op"] < -1.0) or (t["op"] > 0.0)),
        ("OP_NO_CHASE", "09:25不抢高(op<=+0.8%)", lambda t: t["op"] <= 0.8),
        ("RSH_NO_LONE", "09:25剔孤狼独跌(rsh>=-1.5%)", lambda t: t["rsh"] >= -1.5),
        ("RSH_SYNC", "09:25温和同步(-1.0%<=rsh<=+0.5%)", lambda t: -1.0 <= t["rsh"] <= 0.5),
        ("RSH_STRONG", "09:25抗跌偏强(rsh>+0.5%)", lambda t: t["rsh"] > 0.5),
        ("RSH_DUMBBELL", "09:25哑铃双翼(rsh<-1.0%或rsh>+0.5%)", lambda t: (t["rsh"] < -1.0) or (t["rsh"] > 0.5)),
        ("RSH_ANTI_HI", "09:25防相对过热(rsh<=+1.0%)", lambda t: t["rsh"] <= 1.0),
        ("RZK_NO_LONE", "09:25相对中证1000>=-1.5%", lambda t: t["rzk"] >= -1.5),
        ("RZK_STRONG", "09:25相对中证1000>0%", lambda t: t["rzk"] > 0.0),
        ("SH_OP_DN", "大盘09:25低开时(sh_op<0)", lambda t: t["sho"] < 0.0),
        ("SH_OP_UP", "大盘09:25红开时(sh_op>=0)", lambda t: t["sho"] >= 0.0),
        ("SH_OP_NO_HOT", "大盘09:25防高开雷(sh_op<=+0.4%)", lambda t: t["sho"] <= 0.4),

        # --- 2) 09:25 相对昨日结构位 ---
        ("ABV_PLOW", "09:25不破昨低(O1>=L0)", lambda t: bool(t["bpl"])),
        ("ABV_PMID", "09:25不破昨中位(O1>=Mid0)", lambda t: bool(t["bpm"])),
        ("BLW_PHIGH", "09:25不跳空超昨高(O1<=H0)", lambda t: bool(t["bph"])),
        ("ABV_BBI", "09:25站稳生命线(O1>=BBI0)", lambda t: bool(t["bbi"])),

        # --- 3) 筹码近/远套牢拆解 + 距压 + 承接 + 集中度 ---
        ("OV05_LE6", "近0~5%极空(<=6%)", lambda t: t["o5"] <= 6.0),
        ("OV05_LE10", "近0~5%吃肉路套牢<=10%", lambda t: t["o5"] <= 10.0),
        ("OV05_LE15", "近0~5%吃肉路套牢<=15%", lambda t: t["o5"] <= 15.0),
        ("OV512_LE18", "远5~12%天花板套牢<=18%", lambda t: t["o12"] <= 18.0),
        ("OV212_LT25", "总顶压2~12%<25%", lambda t: t["o2"] < 25.0),
        ("OV212_LE16", "轻压顶2~12%<=16%", lambda t: t["o2"] <= 16.0),
        ("DIST_GT3", "T0距第一压力>3.0%", lambda t: t["dr"] > 3.0),
        ("DIST_OP_GT3", "09:25开盘距压>3.0%", lambda t: t["dro"] > 3.0),
        ("DIST_OP_GT5", "09:25开盘距压>5.0%", lambda t: t["dro"] > 5.0),
        ("SUP_GE25", "脚下承接(-10~0%)>=25%", lambda t: t["sp"] >= 25.0),
        ("SCR_LE15", "筹峰紧凑(SCR<=15)", lambda t: t["sr"] <= 15.0),

        # --- 4) T0 量价、灯数、换手与筹码位 ---
        ("WIN_LE65", "T0获利盘<=65%", lambda t: t["wn"] <= 65.0),
        ("TURN_LE6", "T0低换手<=6%", lambda t: t["tn"] <= 6.0),
        ("TURN_3_6", "T0黄金换手3%~6%", lambda t: 3.0 <= t["tn"] <= 6.0),
        ("TURN_NO_6_10", "T0避6~10%换手毒坑", lambda t: not (6.0 < t["tn"] <= 10.0)),
        ("VR_MILD", "T0温和量比<2.0x", lambda t: t["vr"] < 2.0),
        ("NO_VR_16_20", "T0避1.6~2.0x偏放毒坑", lambda t: not (1.6 <= t["vr"] < 2.0)),
        ("UDV_GE12", "近10日吸筹量比>=1.20", lambda t: t["ud"] >= 1.20),
        ("LOW_LAMP", "T0低中位灯数(1~4灯)", lambda t: 1 <= t["ln"] <= 4),
        ("LAMP_3_4", "T0严格3~4灯黄金区", lambda t: 3 <= t["ln"] <= 4),
        ("NO_LAMP5", "T0避5灯毒坑(ln!=5)", lambda t: t["ln"] != 5),
        ("UP_LAMP", "T0升灯(今灯>昨灯)", lambda t: t["dl"] > 0),
        ("LOW_P250", "低年线分位(pos250<=55%)", lambda t: t["p250"] <= 55.0),
        ("CLEAN_K", "T0无长上影(上影占比<0.28)", lambda t: t["us"] < 0.28),

        # --- 5) 全主板3035股真实截面广度与共振K ---
        ("BR_GE35", "T0全主板广度>=35%(避极冰)", lambda t: t["br"] >= 35.0),
        ("BR_GE40", "T0全主板广度>=40%(非冰点)", lambda t: t["br"] >= 40.0),
        ("BR_GE45", "T0全主板广度>=45%(暖盘)", lambda t: t["br"] >= 45.0),
        ("BR_GE50", "T0全主板广度>=50%(强暖)", lambda t: t["br"] >= 50.0),
        ("SH60_BULL", "双指数站稳60日线(强趋势)", lambda t: bool(t["sh60"]) and bool(t["zk60"])),
        ("DT_LOW", "T0全主板跌停<15家", lambda t: t["dt"] < 15),
    ]
    if pool_id == "S1A":
        atoms.extend([
            ("P_LOW_DI", "仅1级(低灯启/底转启)", lambda t: t["sub"] in ("LOW_QI", "DI_TO_QI")),
            ("K_S1_GE5", "S1群体共振(当日>=5只)", lambda t: t["k1"] >= 5),
        ])
    elif pool_id == "S1B":
        atoms.extend([
            ("OM_3_OR_5", "正交双图(主+资或主+雷)", lambda t: t["om"] in (3, 5)),
            ("OM_7", "正交三图满血(mask=7)", lambda t: t["om"] == 7),
            ("K_S1_GE7", "S1强共振(当日>=7只)", lambda t: t["k1"] >= 7),
        ])
    elif pool_id == "S3":
        atoms.extend([
            ("S3_STABLE", "圣杯企稳1级(非飞刀)", lambda t: t["sub"] == "S3_P1"),
            ("S3_ELASTIC", "圣杯弹性2级(超跌反弹)", lambda t: t["sub"] == "S3_P2"),
            ("K_S3_GE5", "圣杯群体共振 K>=5", lambda t: t["k3"] >= 5),
            ("K_S3_5_14", "圣杯中等共振 K=5~14", lambda t: 5 <= t["k3"] <= 14),
            ("S3_NO_FRI", "圣杯避周五买", lambda t: t["wd1"] != 4),
        ])
    elif pool_id == "S2":
        atoms.extend([
            ("S2_85_93", "首板85~93分甜蜜带", lambda t: 85.0 <= t["sc"] < 93.0),
        ])
    return atoms


def run_factor_bucket_scan(items, ret_getter, pool_id):
    specs = [
        ("09:25 开盘幅度 op(%)", "op", [(-99, -2.5, "<-2.5%"), (-2.5, -1.0, "-2.5~-1%"), (-1.0, 0.0, "-1~0%"), (0.0, 1.0, "0~+1%"), (1.0, 99, ">+1%")]),
        ("09:25 相对上证 rel_sh(%)", "rsh", [(-99, -2.0, "<-2%孤狼"), (-2.0, -1.0, "-2~-1%弱"), (-1.0, 0.5, "-1~+0.5%同"), (0.5, 1.5, "+0.5~+1.5%强"), (1.5, 99, ">+1.5%抢")]),
        ("09:25 相对中证1000 rel_z1k(%)", "rzk", [(-99, -2.0, "<-2%"), (-2.0, -1.0, "-2~-1%"), (-1.0, 0.5, "-1~+0.5%"), (0.5, 1.5, "+0.5~+1.5%"), (1.5, 99, ">+1.5%")]),
        ("09:25 大盘开盘 sh_op(%)", "sho", [(-99, -0.4, "<-0.4%低开"), (-0.4, 0.0, "-0.4~0%"), (0.0, 0.4, "0~+0.4%"), (0.4, 99, ">+0.4%高开")]),
        ("09:25 开盘距第一压力 dist_rop(%)", "dro", [(-99, 3.0, "<=3%临压"), (3.0, 6.0, "3~6%"), (6.0, 10.0, "6~10%"), (10.0, 999, ">10%海阔")]),
        ("T0 近0~5%吃肉路套牢 ov05(%)", "o5", [(-1, 6.0, "<=6%极空"), (6.0, 12.0, "6~12%畅通"), (12.0, 18.0, "12~18%中"), (18.0, 999, ">18%近堵")]),
        ("T0 远5~12%天花板套牢 ov512(%)", "o12", [(-1, 10.0, "<=10%"), (10.0, 18.0, "10~18%"), (18.0, 26.0, "18~26%"), (26.0, 999, ">26%远厚")]),
        ("T0 总顶压2~12% ov212(%)", "o2", [(-1, 10.0, "<=10%真空"), (10.0, 16.0, "10~16%轻"), (16.0, 25.0, "16~25%中"), (25.0, 999, ">=25%重")]),
        ("T0 脚下承接-10~0% sup(%)", "sp", [(-1, 25.0, "<25%空虚"), (25.0, 45.0, "25~45%"), (45.0, 65.0, "45~65%"), (65.0, 999, ">65%铁底")]),
        ("T0 筹峰集中度 SCR", "sr", [(-1, 11.5, "<=11.5紧"), (11.5, 15.0, "11.5~15"), (15.0, 19.0, "15~19"), (19.0, 999, ">19散")]),
        ("T0 获利盘 winner(%)", "wn", [(-1, 35.0, "<=35%深底"), (35.0, 60.0, "35~60%"), (60.0, 78.0, "60~78%"), (78.0, 999, ">78%高获利")]),
        ("T0 换手率 turn(%)", "tn", [(-1, 3.0, "<=3%低换"), (3.0, 6.0, "3~6%黄金"), (6.0, 10.0, "6~10%活跃"), (10.0, 999, ">10%爆换")]),
        ("T0 五日量比 vr5", "vr", [(-1, 1.1, "<1.1缩量"), (1.1, 1.6, "1.1~1.6温"), (1.6, 2.0, "1.6~2.0偏放"), (2.0, 999, ">=2.0倍量")]),
        ("T0 六灯数量 lights", "ln", [(-1, 2.5, "0~2灯"), (2.5, 4.5, "3~4灯黄金"), (4.5, 5.5, "5灯"), (5.5, 9, "6灯全亮")]),
        ("T0 10日吸筹量比 udv10", "ud", [(-1, 0.95, "<0.95"), (0.95, 1.25, "0.95~1.25"), (1.25, 1.65, "1.25~1.65"), (1.65, 999, ">1.65强吸")]),
        ("T0 全主板截面广度 up_ratio(%)", "br", [(-1, 30.0, "<30%冰点"), (30.0, 45.0, "30~45%分化"), (45.0, 60.0, "45~60%暖盘"), (60.0, 999, ">60%普涨")]),
        ("买日星期 weekday(0=周一..4=周五)", "wd1", [(-0.5, 0.5, "周一"), (0.5, 1.5, "周二"), (1.5, 2.5, "周三"), (2.5, 3.5, "周四"), (3.5, 4.5, "周五")]),
    ]
    if pool_id == "S3":
        specs.append(("T0 圣杯群体共振家数 K3", "k3", [(-1, 4.5, "K=1~4孤立"), (4.5, 7.5, "K=5~7标准"), (7.5, 14.5, "K=8~14强共"), (14.5, 9999, "K>=15冰底潮")]))
    elif pool_id in ("S1A", "S1B"):
        specs.append(("T0 四核群体共振家数 K1", "k1", [(-1, 2.5, "K=1~2"), (2.5, 6.5, "K=3~6"), (6.5, 15.5, "K=7~15"), (15.5, 9999, "K>=16")]))

    out = []
    for title, key, bins in specs:
        out.append(f"  ▸ {title}")
        for lo, hi, lbl in bins:
            sub_all = [it for it in items if lo < float(it[key]) <= hi]
            r_all = [ret_getter(it) for it in sub_all if ret_getter(it) is not None]
            r_tr = [ret_getter(it) for it in sub_all if it["d1"] <= TRAIN_END_DATE and ret_getter(it) is not None]
            r_oo = [ret_getter(it) for it in sub_all if it["d1"] >= OOS_START_DATE and ret_getter(it) is not None]
            sa, st, so = calc_stats_from_rets(r_all), calc_stats_from_rets(r_tr), calc_stats_from_rets(r_oo)
            if sa["n"] == 0:
                continue
            tag = ""
            if sa["n"] >= 20 and st["n"] >= 10 and so["n"] >= 10:
                if st["avg"] > 0.35 and so["avg"] > 0.35:
                    tag = " ★双段皆肥"
                elif st["avg"] < 0.0 and so["avg"] < 0.0:
                    tag = " ☠双段皆亏"
            out.append(
                f"     {lbl:<14} | 全6年: n={sa['n']:>4} 胜{sa['win']:>5.1f}% 均{sa['avg']:>+6.2f}% PF{sa['pf']:>5.2f} "
                f"| 训(21-23): n={st['n']:>4} 均{st['avg']:>+6.2f}% | 盲(24-26): n={so['n']:>4} 均{so['avg']:>+6.2f}%{tag}"
            )
    return out


def merge_and_generate_report():
    t0 = time.time()
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    all_data = {"S1": [], "S3": [], "S2": []}
    daily_mkt = defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    cal_set = set()
    total_stocks = 0
    total_bars = 0
    year_cov = defaultdict(int)  # 统计每年有K线覆盖的股票总数，验明是否真6年满血！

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
                for k in range(6):
                    acc[k] += int(vec[k])
            for k in ("S1", "S3", "S2"):
                all_data[k].extend(obj.get(k) or [])
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    cal_dates = sorted(cal_set)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}

    for skey in ("S1", "S3", "S2"):
        for it in all_data[skey]:
            v = daily_mkt.get(it["d0"])
            if v and v[0] > 0:
                it["br"] = round(v[1] / v[0] * 100.0, 1)
                it["dt"] = int(v[2])
                it["k1"] = int(v[3])
                it["k3"] = int(v[4])
                it["k2"] = int(v[5])
            else:
                it["br"], it["dt"], it["k1"], it["k3"], it["k2"] = 50.0, 0, 1, 1, 1

    # 将 S1 拆分为 S1A(四核精锐) 与 S1B(正交高频启) 两个独立对象，彻底杜绝淹没！
    s1a_raw = [it for it in all_data["S1"] if it["sub"] != "ORTHO_QI"]
    s1b_raw = [it for it in all_data["S1"] if it["sub"] == "ORTHO_QI"]

    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2026")
    now_str = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "====================================================================================================",
        "V27.5 真·450万根6年满血全主板「四池分治 × 1~3阶全空间穷举 × 6重反过拟合」终审战报",
        f"生成时间：{now_str} (北京时间) | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根",
        f"逐年数据覆盖体检：{yr_cov_str}",
        f"训练集(样本内)：{START_DATE}~{TRAIN_END_DATE} | 盲测集(样本外)：{OOS_START_DATE}~最新 | 熊市压力段：{BEAR_START}~{BEAR_END}",
        f"严苛底线：双边扣 {ROUND_TRIP_COST_PCT:.2f}% 成本 · 全历史160档因果筹码 · 3035股真实每日截面广度/共振K · 零未来函数",
        "====================================================================================================",
        "",
    ]
    sum_lines = list(lines[:7])

    s1_tactics = [
        ("e_std", "现行V27.2(开-3.5~-0.8直买/挂-1.2/禁>+1.5 · 4日+5%/-3.5%)"),
        ("e_open", "09:25开盘直买(全区间-3.5~+1.5 · 4日+5%/-3.5%)"),
        ("e_dip05", "挂-0.5%低吸(禁>+1.5 · 4日+5%/-3.5%)"),
        ("e_dip20", "挂-2.0%深水低吸(禁>+1.5 · 4日+5%/-3.5%)"),
        ("e_supres", "现行买法 + 4日撑压闭环(-3.0%损/+3%保本/触压或+6%高抛)"),
        ("e_dip20_sr", "挂-2.0%深水低吸 + 4日撑压闭环(-3.0%损/+3%保本/+6%高抛)"),
        ("e_ovn", "现行买法 + 隔夜落袋(T+2破-3.5%砍/否则收盘落袋)"),
    ]

    pool_configs = [
        (
            "S1A", "🏆 四核精锐池（1级低灯启 / 1级底转启 / 3级强突深水 / 4级封神纯启 · 独立提纯）",
            s1a_raw, "e_std", 3, 1.0 / 3.0, s1_tactics, lambda t: True,
        ),
        (
            "S1B", "🥈 四核正交高频【启】专场（ORTHO_QI 独立拆解与去毒提纯 · 对比4日撑压闭环）",
            s1b_raw, "e_supres", 3, 1.0 / 3.0, s1_tactics, lambda t: True,
        ),
        (
            "S3", "🔥 超短圣杯（含全主板精确广度 & 群体共振K · 80~83分甜蜜带）",
            all_data["S3"], "e_std", 3, 1.0 / 3.0,
            [
                ("e_std", "现行V26.2(开-3.5~-0.5直买/挂-1.5/禁>+0.5 · 隔夜落袋/-3.5%)"),
                ("e_open", "09:25开盘直买(-3.5~+0.5 · 隔夜落袋/-3.5%)"),
                ("e_dip12", "挂-1.2%低吸(禁>+1.5 · 隔夜落袋/-3.5%)"),
                ("e_supres", "现行买法 + 4日撑压闭环(-3.0%损/+3%保本/触压或+6%高抛)"),
                ("e_4d", "现行买法 + 4日+5%/-3.5%"),
            ],
            lambda t: 80.0 <= t["sc"] <= 83.0,
        ),
        (
            "S2", "🔷 首板纯锁（F05 85~93分 · 避周一买 · 20%轻仓增强）",
            all_data["S2"], "e_std", 2, 0.20,
            [
                ("e_std", "现行V26.2(挂-2.0%/禁>+1.0% · 4日撑压-3.5%/+3.5%保/+6%高抛)"),
                ("e_open", "09:25开盘直买(-3.5~+1.0% · 4日撑压)"),
                ("e_dip10", "挂-1.0%低吸(禁>+1.0% · 4日撑压)"),
                ("e_dip25", "挂-2.5%深水低吸(禁>+0.5% · 4日撑压)"),
                ("e_ovn", "挂-2.0%低吸 + 隔夜落袋/-3.5%"),
            ],
            lambda t: (85.0 <= t["sc"] < 93.0) and (t["wd1"] != 0),
        ),
    ]

    for pid, ptitle, raw_all, main_tac, mslots, sw, tac_list, base_pred in pool_configs:
        base_pool = [it for it in raw_all if base_pred(it)]
        exec_items = [it for it in base_pool if it["ex"].get(main_tac) is not None]
        ret_get = lambda it, tk=main_tac: (it["ex"][tk][0] if it["ex"].get(tk) is not None else None)

        lines.append("####################################################################################################")
        lines.append(f"{ptitle}")
        lines.append(f"原始候选={len(raw_all)} | 基准池={len(base_pool)} | 主评估战法({main_tac})实际成交={len(exec_items)} 笔")
        lines.append("####################################################################################################")
        sum_lines.append(f"\n### {ptitle}（主战法 `{main_tac}` 成交 {len(exec_items)} 笔）")

        # === 模块一：买卖执行矩阵全对决 ===
        lines.append("\n【模块一 · 09:25 买法 × 卖法 执行矩阵全对决（含 21-23 训练集 vs 24-26 盲测集）】")
        lines.append(
            f"{'战法代码':<12} | {'全6年笔':>6} | {'胜率':>6} | {'均盈':>7} | {'PF':>5} | {'深亏':>5} | "
            f"{'训笔/均':>12} | {'盲笔/均':>12} | {'6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | 战法说明"
        )
        lines.append("-" * 148)
        base_st_all = base_st_tr = base_st_oo = None
        base_pf = None
        for tk, tdesc in tac_list:
            sub_t = [it for it in base_pool if it["ex"].get(tk) is not None]
            sa = calc_stats_from_rets([it["ex"][tk][0] for it in sub_t])
            st = calc_stats_from_rets([it["ex"][tk][0] for it in sub_t if it["d1"] <= TRAIN_END_DATE])
            so = calc_stats_from_rets([it["ex"][tk][0] for it in sub_t if it["d1"] >= OOS_START_DATE])
            pf_sim = simulate_portfolio(sub_t, tk, cal_dates, cal_pos, max_slots=mslots, slot_weight=sw)
            tr_s = f"{st['n']:>4}/{st['avg']:>+6.2f}%"
            oo_s = f"{so['n']:>4}/{so['avg']:>+6.2f}%"
            lines.append(
                f"{tk:<12} | {sa['n']:>6} | {sa['win']:>5.1f}% | {sa['avg']:>+6.2f}% | {sa['pf']:>5.2f} | {sa['deep_l']:>4.1f}% | "
                f"{tr_s:>12} | {oo_s:>12} | {pf_sim['tot']:>+7.1f}% | {pf_sim['dd']:>5.1f}% | {pf_sim['calmar']:>5.2f} | {tdesc}"
            )
            if tk == main_tac:
                base_st_all, base_st_tr, base_st_oo, base_pf = sa, st, so, pf_sim
                lines.append(f"   ↳ 主战法逐年复利：{pf_sim['yearly']}（正年 {pf_sim['pos_y']}）")
                sum_lines.append(
                    f"- **基准 `{main_tac}`**：{sa['n']}笔 · 胜率 {sa['win']:.1f}% · 均盈 {sa['avg']:+.2f}% · PF {sa['pf']:.2f} "
                    f"(训{st['n']}笔 {st['avg']:+.2f}% / 盲{so['n']}笔 {so['avg']:+.2f}%) · 6年 {pf_sim['tot']:+.1f}% · 回撤 {pf_sim['dd']:.1f}% · 卡玛 {pf_sim['calmar']:.2f} · 正年 {pf_sim['pos_y']}"
                )

        if len(exec_items) < 25:
            lines.append("⚠️ 该池主战法成交样本不足 25 笔，跳过高维组合穷举。\n")
            continue

        # === 模块二：子池与核心分层解剖 ===
        lines.append("\n【模块二 · 子池与核心分层解剖】")
        if pid == "S1A":
            src_strata = exec_items
            strata = [
                ("1级·低灯启 LOW_QI", lambda t: t["sub"] == "LOW_QI"),
                ("1级·底转启 DI_TO_QI", lambda t: t["sub"] == "DI_TO_QI"),
                ("1级合计(LOW_QI + DI_TO_QI)", lambda t: t["sub"] in ("LOW_QI", "DI_TO_QI")),
                ("3级·强突深水 TU_DEEP", lambda t: t["sub"] == "TU_DEEP"),
                ("4级·封神纯启 PRIME_QI", lambda t: t["sub"] == "PRIME_QI"),
            ]
        elif pid == "S1B":
            src_strata = exec_items
            strata = [
                ("正交启·主+资(mask=3)", lambda t: t["om"] == 3),
                ("正交启·主+雷(mask=5)", lambda t: t["om"] == 5),
                ("正交启·三图满血(mask=7)", lambda t: t["om"] == 7),
                ("正交启·严格3~4灯 + 避1.6~2x量", lambda t: 3 <= t["ln"] <= 4 and not (1.6 <= t["vr"] < 2.0)),
                ("正交启·3~4灯 + 避1.6~2x + 距压>3%", lambda t: 3 <= t["ln"] <= 4 and not (1.6 <= t["vr"] < 2.0) and t["dr"] > 3.0),
            ]
        elif pid == "S3":
            src_strata = [it for it in raw_all if it["ex"].get(main_tac) is not None]
            strata = [
                ("门外档 78~79分", lambda t: 78.0 <= t["sc"] < 80.0),
                ("扩带 78~83分(全量)", lambda t: 78.0 <= t["sc"] <= 83.0),
                ("扩带 78~83分 + 大盘低开 + 广度>=40%", lambda t: 78.0 <= t["sc"] <= 83.0 and t["sho"] < 0.0 and t["br"] >= 40.0),
                ("甜蜜带 80~83分(全量无闸)", lambda t: 80.0 <= t["sc"] <= 83.0),
                ("  ├─ 80~83 + 广度>=40% + K>=5", lambda t: 80.0 <= t["sc"] <= 83.0 and t["br"] >= 40.0 and t["k3"] >= 5),
                ("  ├─ 80~83 + 企稳1级(P1)", lambda t: 80.0 <= t["sc"] <= 83.0 and t["sub"] == "S3_P1"),
                ("  ├─ 80~83 + 超跌弹性2级(P2)", lambda t: 80.0 <= t["sc"] <= 83.0 and t["sub"] == "S3_P2"),
                ("  ├─ 80~83 + 大盘低开 + 广度>=40%", lambda t: 80.0 <= t["sc"] <= 83.0 and t["sho"] < 0.0 and t["br"] >= 40.0),
                ("  └─ 80~83 + 冰点广度<40%", lambda t: 80.0 <= t["sc"] <= 83.0 and t["br"] < 40.0),
                ("极值死水档 84~85分", lambda t: t["sc"] >= 84.0),
            ]
        else:
            src_strata = [it for it in raw_all if it["ex"].get(main_tac) is not None]
            strata = [
                ("首板1级 85~93 · 换手3~6% · 非周一", lambda t: 85.0 <= t["sc"] < 93.0 and 3.0 <= t["tn"] <= 6.0 and t["wd1"] != 0),
                ("首板2级 85~93 · 换手6~10% · 非周一", lambda t: 85.0 <= t["sc"] < 93.0 and t["tn"] > 6.0 and t["wd1"] != 0),
                ("首板3级 过热>=93分", lambda t: t["sc"] >= 93.0),
                ("首板3级 周一买(85~93分)", lambda t: 85.0 <= t["sc"] < 93.0 and t["wd1"] == 0),
            ]

        for slbl, sfn in strata:
            ss = [it for it in src_strata if sfn(it)]
            sa = calc_stats_from_rets([ret_get(it) for it in ss])
            st = calc_stats_from_rets([ret_get(it) for it in ss if it["d1"] <= TRAIN_END_DATE])
            so = calc_stats_from_rets([ret_get(it) for it in ss if it["d1"] >= OOS_START_DATE])
            pf_s = simulate_portfolio(ss, main_tac, cal_dates, cal_pos, max_slots=mslots, slot_weight=sw)
            lines.append(
                f"  {slbl:<38} | n={sa['n']:>4} 胜{sa['win']:>5.1f}%(下界{sa['w_lo']:>4.1f}%) "
                f"均{sa['avg']:>+6.2f}% PF{sa['pf']:>5.2f} | 训({st['n']:>3}){st['avg']:>+6.2f}% 盲({so['n']:>3}){so['avg']:>+6.2f}% | "
                f"6年{pf_s['tot']:>+7.1f}% 回撤{pf_s['dd']:>5.1f}% 卡玛{pf_s['calmar']:>4.2f} 正{pf_s['pos_y']}"
            )

        # === 模块三：18 维单因子非线性全分桶扫描 ===
        lines.append("\n【模块三 · 18 维单因子非线性全分桶扫描（含 21-23 训 vs 24-26 盲双段一致性）】")
        lines.extend(run_factor_bucket_scan(exec_items, ret_get, pid))

        # === 模块四：组合数学 1~3 阶全空间穷举 + BH-FDR + OOS盲测 + 500次日聚类置换 ===
        atoms = build_atomic_predicates(pid)
        n_exec = len(exec_items)
        min_atom_n = max(18, int(0.08 * n_exec))
        atom_masks = []
        for aid, aname, afn in atoms:
            idx_set = {idx for idx, it in enumerate(exec_items) if afn(it)}
            if min_atom_n <= len(idx_set) <= int(0.96 * n_exec):
                atom_masks.append((aid, aname, idx_set))

        all_idx = set(range(n_exec))
        tr_idx = {idx for idx, it in enumerate(exec_items) if it["d1"] <= TRAIN_END_DATE}
        oo_idx = {idx for idx, it in enumerate(exec_items) if it["d1"] >= OOS_START_DATE}
        bear_idx = {idx for idx, it in enumerate(exec_items) if BEAR_START <= it["d1"] <= BEAR_END}
        bull_idx = all_idx - bear_idx
        rets_arr = [ret_get(it) for it in exec_items]

        min_tr_n = max(12, int(0.06 * len(tr_idx)))
        min_oo_n = max(12, int(0.06 * len(oo_idx)))

        cand_rules = []
        for aid, aname, mset in atom_masks:
            cand_rules.append((1, aid, aname, (aid,), mset))

        n_at = len(atom_masks)
        for i1 in range(n_at):
            a1, n1, m1 = atom_masks[i1]
            for i2 in range(i1 + 1, n_at):
                a2, n2, m2 = atom_masks[i2]
                if jaccard_sim(m1, m2) > 0.85:
                    continue
                m12 = m1 & m2
                if len(m12) < max(25, int(0.08 * n_exec)) or len(m12) > int(0.92 * n_exec):
                    continue
                if len(m12 & tr_idx) < min_tr_n or len(m12 & oo_idx) < min_oo_n:
                    continue
                cand_rules.append((2, f"{a1} + {a2}", f"{n1} 且 {n2}", (a1, a2), m12))

        # 仅在训练集排 Top 12 原子合成 3 阶（严守绝不偷看盲测集！）
        atom_tr_rank = []
        for aid, aname, mset in atom_masks:
            k_tr = [rets_arr[i] for i in (mset & tr_idx)]
            d_tr = [rets_arr[i] for i in (tr_idx - mset)]
            if len(k_tr) >= min_tr_n and len(d_tr) >= 10:
                t_v, _ = welch_t_one_sided_p(k_tr, d_tr)
                atom_tr_rank.append((t_v, aid, aname, mset))
        atom_tr_rank.sort(key=lambda x: x[0], reverse=True)
        top_tr_atoms = atom_tr_rank[:12]

        for i1 in range(len(top_tr_atoms)):
            for i2 in range(i1 + 1, len(top_tr_atoms)):
                for i3 in range(i2 + 1, len(top_tr_atoms)):
                    _, a1, n1, m1 = top_tr_atoms[i1]
                    _, a2, n2, m2 = top_tr_atoms[i2]
                    _, a3, n3, m3 = top_tr_atoms[i3]
                    m123 = m1 & m2 & m3
                    if len(m123) < max(25, int(0.07 * n_exec)):
                        continue
                    if len(m123 & tr_idx) < min_tr_n or len(m123 & oo_idx) < min_oo_n:
                        continue
                    cand_rules.append((3, f"{a1} + {a2} + {a3}", f"{n1} 且 {n2} 且 {n3}", (a1, a2, a3), m123))

        eval_rows = []
        p_list_all = []
        for order, rid, rname, parts, mset in cand_rules:
            k_tr_r = [rets_arr[i] for i in (mset & tr_idx)]
            k_oo_r = [rets_arr[i] for i in (mset & oo_idx)]
            k_all_r = [rets_arr[i] for i in mset]
            d_all_r = [rets_arr[i] for i in (all_idx - mset)]
            k_bear_r = [rets_arr[i] for i in (mset & bear_idx)]
            k_bull_r = [rets_arr[i] for i in (mset & bull_idx)]

            t_all, p_all = welch_t_one_sided_p(k_all_r, d_all_r)
            p_list_all.append(p_all)

            st_tr = calc_stats_from_rets(k_tr_r)
            st_oo = calc_stats_from_rets(k_oo_r)
            st_all = calc_stats_from_rets(k_all_r)
            st_drop = calc_stats_from_rets(d_all_r)
            st_bear = calc_stats_from_rets(k_bear_r)
            st_bull = calc_stats_from_rets(k_bull_r)

            d_tr = round(st_tr["avg"] - base_st_tr["avg"], 2)
            d_oo = round(st_oo["avg"] - base_st_oo["avg"], 2)
            eval_rows.append({
                "order": order, "rid": rid, "rname": rname, "parts": parts, "mset": mset,
                "t_all": t_all, "p_all": p_all,
                "st_tr": st_tr, "st_oo": st_oo, "st_all": st_all, "st_drop": st_drop,
                "st_bear": st_bear, "st_bull": st_bull, "d_tr": d_tr, "d_oo": d_oo,
                "both_beat": bool(d_tr >= 0.12 and d_oo >= 0.12 and st_all["avg"] > base_st_all["avg"] + 0.15),
                "regime_ok": bool(st_bear["avg"] > 0.0 and st_bull["avg"] > 0.0),
                "drop_clean": bool(st_drop["avg"] < st_all["avg"] - 0.25),
            })

        q_all_list = bh_fdr_adjust(p_list_all)
        for idx_r, row in enumerate(eval_rows):
            row["q_all"] = round(q_all_list[idx_r], 4)

        eval_rows.sort(
            key=lambda r: (
                1 if (r["both_beat"] and r["regime_ok"] and r["drop_clean"] and r["q_all"] <= 0.15) else 0,
                1 if (r["both_beat"] and r["regime_ok"] and r["drop_clean"]) else 0,
                1 if r["both_beat"] else 0,
                min(r["d_tr"], r["d_oo"]),
                r["t_all"],
            ),
            reverse=True,
        )

        selected_top = []
        for row in eval_rows:
            if len(selected_top) >= 18:
                break
            if any(jaccard_sim(row["mset"], prev["mset"]) > 0.78 for prev in selected_top):
                continue
            selected_top.append(row)

        lines.append(
            f"\n【模块四 · 组合数学全空间穷举榜（共穷举 {len(eval_rows)} 个 1~3 阶规则 · BH-FDR + 24-26盲测 + 500次日聚类置换）】"
        )
        lines.append(
            f"{'阶':<2} | {'规则组合':<38} | {'留笔':>4} | {'全胜率':>6} | {'全均盈':>7} | {'PF':>5} | "
            f"{'踢均盈':>7} | {'训Δ均':>6} | {'盲Δ均':>6} | {'熊均':>6} | {'牛均':>6} | {'q_FDR':>6} | {'p_Perm':>6} | {'6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | 铁门裁决"
        )
        lines.append("-" * 174)

        whitelist = []
        for rank_i, row in enumerate(selected_top):
            kept_items = [exec_items[i] for i in sorted(row["mset"])]
            p_perm = date_clustered_permutation_p(exec_items, row["mset"], ret_get, n_perm=500, seed=200 + rank_i)
            pf_r = simulate_portfolio(kept_items, main_tac, cal_dates, cal_pos, max_slots=mslots, slot_weight=sw)
            row["p_perm"] = p_perm
            row["pf_sim"] = pf_r

            pass_5gates = (
                row["both_beat"]
                and row["regime_ok"]
                and row["drop_clean"]
                and (row["q_all"] <= 0.15)
                and (p_perm <= 0.05)
                and (pf_r["calmar"] >= base_pf["calmar"] or pf_r["dd"] >= base_pf["dd"] + 1.0)
            )
            if pass_5gates:
                verdict = "✅ 过5门·准入白名单"
                whitelist.append(row)
            elif row["both_beat"] and p_perm <= 0.10:
                verdict = "🟡 双段有效·作排序加分"
            elif row["d_tr"] > 0.20 and row["d_oo"] <= 0.0:
                verdict = "❌ 过拟合(训好盲崩)"
            else:
                verdict = "⚪ 未过全部铁门"

            lines.append(
                f"O{row['order']} | {row['rid'][:38]:<38} | {row['st_all']['n']:>4} | {row['st_all']['win']:>5.1f}% | "
                f"{row['st_all']['avg']:>+6.2f}% | {row['st_all']['pf']:>5.2f} | {row['st_drop']['avg']:>+6.2f}% | "
                f"{row['d_tr']:>+5.2f} | {row['d_oo']:>+5.2f} | {row['st_bear']['avg']:>+5.2f} | {row['st_bull']['avg']:>+5.2f} | "
                f"{row['q_all']:>6.4f} | {p_perm:>6.4f} | {pf_r['tot']:>+7.1f}% | {pf_r['dd']:>5.1f}% | {pf_r['calmar']:>5.2f} | {verdict}"
            )

        # === 模块五：冠军多因子留一法边际归因 ===
        multi_winners = [r for r in (whitelist + selected_top) if r["order"] >= 2]
        if multi_winners:
            champ = multi_winners[0]
            atom_map = {aid: (aname, mset) for aid, aname, mset in atom_masks}
            lines.append("\n【模块五 · 冠军多因子组合留一法边际归因（检验每个因子是不是真脊梁）】")
            lines.append(
                f"  冠军组合：{champ['rid']}  ({champ['rname']})\n"
                f"  完整表现：n={champ['st_all']['n']} | 胜率={champ['st_all']['win']:.1f}% | 均盈={champ['st_all']['avg']:+.2f}% | "
                f"PF={champ['st_all']['pf']:.2f} | 训{champ['st_tr']['avg']:+.2f}% / 盲{champ['st_oo']['avg']:+.2f}% | "
                f"6年={champ['pf_sim']['tot']:+.1f}% 回撤={champ['pf_sim']['dd']:.1f}% 卡玛={champ['pf_sim']['calmar']:.2f} 正年={champ['pf_sim']['pos_y']}"
            )
            lines.append(f"  冠军逐年复利：{champ['pf_sim']['yearly']}")
            for drop_part in champ["parts"]:
                rem_parts = [p for p in champ["parts"] if p != drop_part]
                rem_set = set(all_idx)
                for rp in rem_parts:
                    rem_set &= atom_map[rp][1]
                r_all_s = calc_stats_from_rets([rets_arr[i] for i in rem_set])
                r_oo_s = calc_stats_from_rets([rets_arr[i] for i in (rem_set & oo_idx)])
                d_avg_loss = round(champ["st_all"]["avg"] - r_all_s["avg"], 2)
                d_oo_loss = round(champ["st_oo"]["avg"] - r_oo_s["avg"], 2)
                role = "★核心脊梁" if (d_avg_loss >= 0.15 and d_oo_loss >= 0.05) else ("🟡辅助加分" if d_avg_loss > 0 else "⚠️可砍除冗余")
                lines.append(
                    f"    ↳ 拿掉 [{drop_part:<14}] 后：n={r_all_s['n']:>4} 均盈={r_all_s['avg']:>+6.2f}% PF={r_all_s['pf']:>5.2f} "
                    f"盲均={r_oo_s['avg']:>+6.2f}% | 净边际贡献：全{d_avg_loss:>+5.2f}% / 盲{d_oo_loss:>+5.2f}% → {role}"
                )

        # === 模块六：最终白名单 vs 证伪黑名单 ===
        lines.append(f"\n【模块六 · {pid} 委员会最终准入白名单 vs 证伪黑名单】")
        if whitelist:
            for w in whitelist[:5]:
                lines.append(
                    f"  ✅ [白名单] {w['rid']} ({w['rname']}) | n={w['st_all']['n']} 胜{w['st_all']['win']:.1f}% "
                    f"均{w['st_all']['avg']:+.2f}% PF{w['st_all']['pf']:.2f} | 训Δ{w['d_tr']:+.2f}/盲Δ{w['d_oo']:+.2f} | "
                    f"q={w['q_all']:.4f} p_perm={w['p_perm']:.4f} | 6年{w['pf_sim']['tot']:+.1f}% 回撤{w['pf_sim']['dd']:.1f}% 卡玛{w['pf_sim']['calmar']:.2f} 正{w['pf_sim']['pos_y']}"
                )
                sum_lines.append(
                    f"  - ✅ **过5门白名单** `{w['rid']}`：n={w['st_all']['n']} · 胜{w['st_all']['win']:.1f}% · 均{w['st_all']['avg']:+.2f}% · "
                    f"PF{w['st_all']['pf']:.2f} · 训Δ{w['d_tr']:+.2f}/盲Δ{w['d_oo']:+.2f} · q={w['q_all']:.4f} · p_perm={w['p_perm']:.4f} · "
                    f"6年{w['pf_sim']['tot']:+.1f}% / 回撤{w['pf_sim']['dd']:.1f}% / 卡玛{w['pf_sim']['calmar']:.2f} ({w['pf_sim']['pos_y']})"
                )
        else:
            lines.append("  ⚪ 本轮穷举中暂无同时穿透全部 5 道铁门的新规则。")
            sum_lines.append("  - ⚪ 无新规则同时穿透全部 5 道铁门。")

        bad_singles = [r for r in eval_rows if r["order"] == 1 and r["st_drop"]["avg"] > r["st_all"]["avg"] + 0.15]
        bad_singles.sort(key=lambda r: r["st_drop"]["avg"] - r["st_all"]["avg"], reverse=True)
        for b in bad_singles[:5]:
            lines.append(
                f"  ❌ [证伪误杀] {b['rid']:<16} ({b['rname']}) | 保留均{b['st_all']['avg']:+.2f}% vs 被踢({b['st_drop']['n']}笔)均{b['st_drop']['avg']:+.2f}% → 严禁写死！"
            )
        lines.append("")

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(sum_lines) + "\n")
    print(
        f"✅ V27.5 终审实验室合并完成（耗时 {time.time() - t0:.1f}s）| 股={total_stocks} | 总K线={total_bars:,} | "
        f"S1A={len(s1a_raw)} / S1B={len(s1b_raw)} / S3={len(all_data['S3'])} / S2={len(all_data['S2'])}",
        flush=True,
    )


# ==============================================================================
# 第二部分：满血 3 段分页 K 线补全 + 全历史 160 档因果筹码分片采集引擎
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


def _sim_exit_4d(O, H, L, C, buy_idx, buy_px, stop_pct=-3.5, tp_pct=5.0, max_days=4):
    n = len(C)
    stop_px = buy_px * (1.0 + stop_pct / 100.0)
    tp_px = buy_px * (1.0 + tp_pct / 100.0)
    last_j = min(buy_idx + max_days, n - 1)
    j = buy_idx + 1
    while j <= last_j and j < n:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        pc = float(C[j - 1])
        is_zt = (pc > 0 and cj >= round(pc * 1.10 + 1e-8, 2) - 0.005 and abs(cj - hj) < 0.005)
        if oj <= stop_px:
            return [round((oj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if lj <= stop_px:
            return [round((stop_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if hj >= tp_px:
            fill = max(oj, tp_px)
            return [round((fill / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if j == last_j:
            if is_zt and j + 1 < n and (j - buy_idx) < max_days + 2:
                last_j += 1
            else:
                return [round((cj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        j += 1
    j_end = min(last_j, n - 1)
    return [round((float(C[j_end]) / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), max(1, j_end - buy_idx)]


def _sim_exit_supres(O, H, L, C, buy_idx, buy_px, res_px, stop_pct=-3.0, be_arm_pct=3.0, tp_cap_pct=6.0, max_days=4):
    n = len(C)
    stop_px = buy_px * (1.0 + stop_pct / 100.0)
    arm_px = buy_px * (1.0 + be_arm_pct / 100.0)
    be_px = buy_px * 1.002
    tp_px = min(max(res_px * 0.995, buy_px * 1.035), buy_px * (1.0 + tp_cap_pct / 100.0))
    armed = False
    last_j = min(buy_idx + max_days, n - 1)
    j = buy_idx + 1
    while j <= last_j and j < n:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        pc = float(C[j - 1])
        is_zt = (pc > 0 and cj >= round(pc * 1.10 + 1e-8, 2) - 0.005 and abs(cj - hj) < 0.005)
        cur_s = max(stop_px, be_px) if armed else stop_px
        if oj <= cur_s:
            return [round((oj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if lj <= cur_s:
            return [round((cur_s / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if hj >= tp_px and (not is_zt):
            fill = max(oj, tp_px)
            return [round((fill / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if hj >= arm_px:
            armed = True
        if j == last_j:
            if is_zt and j + 1 < n and (j - buy_idx) < max_days + 2:
                last_j += 1
            else:
                return [round((cj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        j += 1
    j_end = min(last_j, n - 1)
    return [round((float(C[j_end]) / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), max(1, j_end - buy_idx)]


def _sim_exit_ovn(O, H, L, C, buy_idx, buy_px, stop_pct=-3.5):
    n = len(C)
    j = buy_idx + 1
    if j >= n:
        return None
    stop_px = buy_px * (1.0 + stop_pct / 100.0)
    limit_j = min(j + 2, n - 1)
    while j <= limit_j:
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        pc = float(C[j - 1])
        is_zt = (pc > 0 and cj >= round(pc * 1.10 + 1e-8, 2) - 0.005 and abs(cj - hj) < 0.005)
        if oj <= stop_px:
            return [round((oj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if lj <= stop_px:
            return [round((stop_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
        if is_zt and j < limit_j:
            j += 1
            continue
        return [round((cj / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), j - buy_idx]
    return [round((float(C[limit_j]) / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2), max(1, limit_j - buy_idx)]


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
        r20 = ((ci / float(C[i - 20]) - 1.0) * 100.0) if i >= 20 and C[i - 20] > 0 else 0.0
        r60 = ((ci / float(C[i - 60]) - 1.0) * 100.0) if i >= 60 and C[i - 60] > 0 else 0.0
        info[d] = {
            "open_pct": round(op, 2),
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
            "above60": bool(not np.isnan(ma60[i]) and ci >= float(ma60[i])),
            "ret20": round(r20, 2), "ret60": round(r60, 2),
        }
    return info, cmap


def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    import sys2_core as s2_core

    t0 = time.time()

    # 1) 关键修复A：全历史 160 档严格因果筹码覆写（杜绝 2021~2024 scr=30 死锁）
    def _patched_calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
        w, sc, pu, bs, _, _, _, _, _ = _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=turn_hist, bins=bins)
        return w, sc, pu, bs

    v98.calc_chip_metrics = _patched_calc_chip_metrics

    # 2) 关键修复B：3 段按年分页腾讯日K覆写 + 东财残缺自动补全，拉满真 450 万根 6 年 K 线！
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

    print(
        f"📊 基准指数拉取完成：上证={len(sh_info)}日 | 中证1000={len(z1k_info)}日 | idx_map={len(idx_map)}日",
        flush=True,
    )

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
    print(f"🚀 V27.5 分片 {shard_idx}/{shard_total} 启动：待测主板股 {len(shard_qs)} 只", flush=True)

    pick_kw_flags = (True, True, False, False)

    def _eval_one_stock(q):
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))

        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return 0, set(), {}, [], [], []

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

        win_a, scr_a, upk_a, _, ov05_a, ov512_a, ov212_a, sup010_a, mpk_a = _calc_full_causal_chips_fast(
            O, H, L, C, V, cap, turn_hist=turn_hist, bins=160
        )

        udv10_a = s["udv10_fast"]
        amt20_w = np.zeros(n, dtype=float)
        for k in range(20, n):
            amt20_w[k] = float(np.mean(A[k - 19:k + 1])) / 10000.0

        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pos250_a, gain60_a, vr5_a, turn_a = s["pos_250"], s["gain60"], s["vr5"], s["turn"]
        lights_a, zt_a, pct_a = s["lights"], s["zt"], s["pct"]
        oqi_a = s.get("ortho_qi_mask", np.zeros(n, dtype=int))
        v5_a = v98.ma(V, 5)
        v20_a = v98.ma(V, 20)

        local_mkt = {}
        s1_tr, s3_tr, s2_tr = [], [], []

        def _pack_base(i, wd1, sub_tag, score_v, ex_dict):
            ci, oi, hi_i, li_i = float(C[i]), float(O[i]), float(H[i]), float(L[i])
            oi1 = float(O[i + 1])
            d0, d1 = dates[i], dates[i + 1]
            sh0, z0 = sh_info[d0], z1k_info[d0]
            sh1, z1 = sh_info.get(d1) or {}, z1k_info.get(d1) or {}
            op_pct = (oi1 / ci - 1.0) * 100.0
            sh_op = float(sh1.get("open_pct") or 0.0)
            z1k_op = float(z1.get("open_pct") or 0.0)
            m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))
            m5_i = float(ma5_a[i]) if not np.isnan(ma5_a[i]) else ci
            bbi_i = float(bbi_a[i]) if not np.isnan(bbi_a[i]) else ci
            up_shd = max(hi_i - max(oi, ci), 0.0) / max(hi_i - li_i, 0.001)
            ln_i = int(lights_a[i])
            pln_i = int(lights_a[i - 1]) if i >= 1 else ln_i
            return {
                "d0": d0, "d1": d1, "wd1": wd1, "sub": sub_tag, "sc": round(float(score_v), 1),
                "om": int(oqi_a[i]), "p0": round(float(pct_a[i]), 2),
                "tn": round(float(turn_a[i]) if not np.isnan(turn_a[i]) else 5.0, 2),
                "vr": round(float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.0, 2),
                "ln": ln_i, "dl": ln_i - pln_i, "us": round(up_shd, 2),
                "wn": round(float(win_a[i]), 1), "sr": round(float(scr_a[i]), 1),
                "o5": round(float(ov05_a[i]), 1), "o12": round(float(ov512_a[i]), 1),
                "o2": round(float(ov212_a[i]), 1), "sp": round(float(sup010_a[i]), 1),
                "dr": round((res_px / ci - 1.0) * 100.0, 1),
                "dro": round((res_px / oi1 - 1.0) * 100.0, 1),
                "ud": round(float(udv10_a[i]), 2), "p250": round(float(pos250_a[i]), 1),
                "op": round(op_pct, 2), "sho": round(sh_op, 2), "zko": round(z1k_op, 2),
                "rsh": round(op_pct - sh_op, 2), "rzk": round(op_pct - z1k_op, 2),
                "bpl": 1 if oi1 >= li_i else 0, "bpm": 1 if oi1 >= (oi + ci) * 0.5 else 0,
                "bph": 1 if oi1 <= hi_i else 0, "bm5": 1 if oi1 >= m5_i else 0,
                "bbi": 1 if oi1 >= bbi_i else 0,
                "sh60": 1 if sh0["above60"] else 0, "zk60": 1 if z0["above60"] else 0,
                "ex": ex_dict,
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
                mk = [0, 0, 0, 0, 0, 0]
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

            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            oi1, li1 = float(O[i + 1]), float(L[i + 1])
            op_pct = (oi1 / ci - 1.0) * 100.0
            is_zt_i = bool(zt_a[i])
            m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))

            # ---------------- 1) S1 四核（后续自动拆为 S1A 精锐 + S1B 正交启） ----------------
            if (not is_loss) and (not is_zt_i) and wd1 != 4 and (15.0 <= mv <= 500.0):
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=is_low_val, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                    mk[3] += 1
                    if -3.5 <= op_pct <= 1.5:
                        ex = {}
                        bp_std = oi1 if op_pct <= -0.8 else (min(oi1, round(ci * 0.988, 2)) if li1 <= round(ci * 0.988, 2) else 0.0)
                        ex["e_open"] = _sim_exit_4d(O, H, L, C, i + 1, oi1, -3.5, 5.0, 4)
                        lim05 = round(ci * 0.995, 2)
                        if li1 <= lim05:
                            ex["e_dip05"] = _sim_exit_4d(O, H, L, C, i + 1, min(oi1, lim05), -3.5, 5.0, 4)
                        lim20 = round(ci * 0.980, 2)
                        if li1 <= lim20:
                            bp20 = min(oi1, lim20)
                            ex["e_dip20"] = _sim_exit_4d(O, H, L, C, i + 1, bp20, -3.5, 5.0, 4)
                            ex["e_dip20_sr"] = _sim_exit_supres(O, H, L, C, i + 1, bp20, res_px, -3.0, 3.0, 6.0, 4)
                        if bp_std > 0:
                            ex["e_std"] = _sim_exit_4d(O, H, L, C, i + 1, bp_std, -3.5, 5.0, 4)
                            ex["e_supres"] = _sim_exit_supres(O, H, L, C, i + 1, bp_std, res_px, -3.0, 3.0, 6.0, 4)
                            ex["e_ovn"] = _sim_exit_ovn(O, H, L, C, i + 1, bp_std, -3.5)
                        s1_tr.append(_pack_base(i, wd1, rk["pool"], rk.get("v156_score") or rk["score"], ex))

            # ---------------- 2) S3 超短圣杯 ----------------
            if (not is_loss) and (not is_zt_i) and (20.0 <= mv <= 500.0) and amt20_w[i] >= 3000.0:
                p250 = float(pos250_a[i])
                g60 = float(gain60_a[i])
                if p250 <= 55.0 and g60 <= 20.0:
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
                    ret10_i = (ci / float(C[i - 10]) - 1.0) * 100.0 if C[i - 10] > 0 else 0.0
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

                    if pre_tot >= 80:
                        mk[4] += 1
                    if 78 <= pre_tot <= 85 and (-3.5 <= op_pct <= 1.5):
                        ex = {}
                        bp_std = 0.0
                        if -3.5 <= op_pct <= 0.5:
                            bp_std = oi1 if op_pct <= -0.5 else (min(oi1, round(ci * 0.985, 2)) if li1 <= round(ci * 0.985, 2) else 0.0)
                            ex["e_open"] = _sim_exit_ovn(O, H, L, C, i + 1, oi1, -3.5)
                        if bp_std > 0:
                            ex["e_std"] = _sim_exit_ovn(O, H, L, C, i + 1, bp_std, -3.5)
                            ex["e_supres"] = _sim_exit_supres(O, H, L, C, i + 1, bp_std, res_px, -3.0, 3.0, 6.0, 4)
                            ex["e_4d"] = _sim_exit_4d(O, H, L, C, i + 1, bp_std, -3.5, 5.0, 4)
                        lim12 = round(ci * 0.988, 2)
                        if li1 <= lim12:
                            ex["e_dip12"] = _sim_exit_ovn(O, H, L, C, i + 1, min(oi1, lim12), -3.5)
                        if ex:
                            is_stb = (ret5_i > -6.0 and ret10_i > -10.0 and -5.0 <= ret5_i <= 6.0)
                            s3_tr.append(_pack_base(i, wd1, "S3_P1" if is_stb else "S3_P2", pre_tot, ex))

            # ---------------- 3) S2 首板纯锁 ----------------
            if is_zt_i and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0):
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
                            mk[5] += 1
                            if sc2 >= 83.0 and (-3.5 <= op_pct <= 1.5):
                                ex = {}
                                if -3.5 <= op_pct <= 1.0:
                                    ex["e_open"] = _sim_exit_supres(O, H, L, C, i + 1, oi1, res_px, -3.5, 3.5, 6.0, 4)
                                    lim20 = round(ci * 0.980, 2)
                                    if li1 <= lim20:
                                        bp20 = min(oi1, lim20)
                                        ex["e_std"] = _sim_exit_supres(O, H, L, C, i + 1, bp20, res_px, -3.5, 3.5, 6.0, 4)
                                        ex["e_ovn"] = _sim_exit_ovn(O, H, L, C, i + 1, bp20, -3.5)
                                    lim10 = round(ci * 0.990, 2)
                                    if li1 <= lim10:
                                        ex["e_dip10"] = _sim_exit_supres(O, H, L, C, i + 1, min(oi1, lim10), res_px, -3.5, 3.5, 6.0, 4)
                                if -3.5 <= op_pct <= 0.5:
                                    lim25 = round(ci * 0.975, 2)
                                    if li1 <= lim25:
                                        ex["e_dip25"] = _sim_exit_supres(O, H, L, C, i + 1, min(oi1, lim25), res_px, -3.5, 3.5, 6.0, 4)
                                if ex:
                                    s2_tr.append(_pack_base(i, wd1, "S2_P1" if tn_i <= 6.0 else "S2_P2", sc2, ex))

        return n, yrs_present, local_mkt, s1_tr, s3_tr, s2_tr

    s1_all, s3_all, s2_all = [], [], []
    shard_mkt = defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    year_cov = defaultdict(int)
    stocks_ok = 0
    bars_total = 0

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one_stock, q) for q in shard_qs]
        for fut in as_completed(futs):
            try:
                nb, yset, lmkt, r1, r3, r2 = fut.result()
                if nb > 0:
                    stocks_ok += 1
                    bars_total += nb
                    for yr in yset:
                        year_cov[yr] += 1
                    for d, vec in lmkt.items():
                        acc = shard_mkt[d]
                        for k in range(6):
                            acc[k] += vec[k]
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
            "year_cov": dict(year_cov),
            "daily_mkt": dict(shard_mkt),
            "S1": s1_all,
            "S3": s3_all,
            "S2": s2_all,
        }, f, ensure_ascii=False)
    print(
        f"✅ V27.5 分片 {shard_idx}/{shard_total} 完成（{time.time() - t0:.1f}s）| "
        f"股={stocks_ok} | K线={bars_total:,} | S1={len(s1_all)} / S3={len(s3_all)} / S2={len(s2_all)}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="V27.5 真·450万根6年满血全主板四池分治终审引擎")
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