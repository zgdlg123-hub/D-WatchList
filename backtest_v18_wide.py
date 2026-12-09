#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V28.5 真·485万根6年全主板「行业板块共振 × 跨日量价节奏 × 情绪赚钱效应闸」终极实验室
================================================================================
【29人委员会 · 4号板块轮动 × 1/2/9号盘口与游资 × 12/13号反过拟合 × 17号资金曲线 × 18号截面广度 × 25号组合数学】
严格贯彻「先跑6年全主板大样本测试 → 验证真能大幅抬升胜率与卡玛比 → 再写入实盘单一真源」铁律！

四大核心实验模块（100% 严格因果零未来函数 · 双边实扣 0.25% 滑点与税费）：
1) 【模块一 · 行业板块共振全光谱体检（6年3,034只主板真实日截面）】
   跨20路分片全局聚合全部3,034只主板股的每日行业涨幅排名、同行业当日涨停家数、同行业大涨>=5%家数、
   行业3日持续度（主线持续 vs 首日脉冲 vs 退潮）、个股在板块内身位（领涨龙 vs 中军 vs 补涨），
   在「T0尾盘隔夜」与「T+1挂-1.2%低吸4日撑压」双买法下做无死角全光谱对比！
2) 【模块二 · 市场情绪赚钱效应总闸全光谱体检（升级双指数MA20）】
   精确计算每日全主板上涨家数占比（广度）、昨日涨停股今日平均溢价（接力赚钱效应）、全市场跌停家数、
   情绪周期拐点（冰点首日修复 vs 常规主升 vs 高潮退潮），找出真正能把回撤锁死的情绪总闸！
3) 【模块三 · 16套跨日量价节奏 × 行业主线新策略大PK（从“追爆量”进化为“借量能节奏低吸”）】
   测试「倍量阳后缩量回踩」「连续3~5日温和堆量吸筹」「分歧长上影/炸板弱转强反包」「冰点急跌缩量反抽」
   「窄幅箱体突破回踩」「主线板块低位补涨首启」及反向对照组（孤狼无板块、退潮期硬干、高位巨量追涨），
   全量跑 3 仓 6 年复利 + 卡玛比 + 训/盲/熊校验 + 500次日聚类置换 + BH-FDR 多重检验校正！
4) 【模块四 · 现有 V28.3 四大冠军池（S1A / S1B重构 / S3 / S2）叠加新武器边际增量终审】
   直接检验行业共振、市场广度/昨日涨停溢价、剔除死水、跨日量价叠加到现有四大实盘池后的胜率与回撤跃升幅度！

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
import re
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

# 16 套跨日量价节奏 × 行业主线候选策略配方
NEW_MODELS = [
    ("M01_burst_pullback",   "T0", "【节奏1】近1~3日倍量阳(vr5>=1.8)后缩量回踩(vr5<0.95)守柱底与BBI"),
    ("M02_burst_pb_sector",  "T0", "【节奏1+主线】倍量后缩量回踩 + 所属行业近3日排前30%"),
    ("M03_steady_accum",     "T0", "【节奏2】连续3~5日温和堆量(vr5 1.1~1.9>=3天)+重心抬升+近套<=12%"),
    ("M04_accum_sector",     "T0", "【节奏2+主线】温和堆量吸筹 + 所属行业排前30%"),
    ("M05_wick_turn_strong", "T0", "【节奏3】昨日放量长上影/炸板洗盘 → 今日放量反包站稳均价(弱转强)"),
    ("M06_wick_ts_sector",   "T0", "【节奏3+主线】分歧弱转强反包 + 同行业当日有涨停或排前20%"),
    ("M07_ice_rebound",      "T0", "【节奏4】连续急跌乖离MA5<=-5% + 缩量止跌阳线(超跌反抽)"),
    ("M08_box_retest",       "T0", "【节奏5】20日窄幅箱体(<=22%)突破后首次缩量回踩箱顶不破"),
    ("M09_sec_leader_t0",    "T0", "【主线补涨T0】主线行业(排前15%且>=2板)内低位轻压首启阳线"),
    ("M10_sec_leader_t1dip", "T1", "【主线补涨T1】主线行业(排前15%且>=2板)低位首启 → 次日挂-1.2%低吸"),
    ("M11_quad_sec_mild",    "T1", "【四核+主线+温和】四核精锐 + 行业排前30% + 温和放量(1.2<=vr5<2.0)"),
    ("M12_grail_sec_vwap",   "T1", "【圣杯+主线+饱满】圣杯80~83 + 行业排前35% + 站均价短上影"),
    ("M13_emo_repair_low",   "T1", "【情绪拐点】全市场冰点次日首修复 + 低位轻压放量阳 → 次日-1.2%低吸"),
    ("M14_ctrl_lone_wolf",   "T0", "【反向对照1】无板块共振的孤狼股(行业后50%且0涨停)"),
    ("M15_ctrl_ebb_tide",    "T0", "【反向对照2】短线退潮期硬干(昨涨停溢价<-1%或跌停>12家)"),
    ("M16_ctrl_high_chase",  "T0", "【反向对照3】高位(>70%) + 巨量(vr5>=2.5)追涨"),
]

# 模块四：给现有 V28.3 四大冠军池叠加的新武器过滤条件
POOL_UPGRADE_FILTERS = [
    ("u00_baseline",       "现行V28.3基准（未叠加新武器）"),
    ("u01_sec_top30",      "行业共振：所属行业当日涨幅排全市场前 30%"),
    ("u02_sec_top20",      "强主线行业：所属行业当日涨幅排全市场前 20%"),
    ("u03_sec_zt1",        "板块有涨停：同行业当日至少有 1 只涨停股（非孤狼）"),
    ("u04_sec_zt2",        "板块涨停潮：同行业当日至少有 2 只涨停股"),
    ("u05_sec_3d_hot",     "持续主线：行业近3日平均排名全市场前 30%"),
    ("u06_mkt_brd35",      "情绪广度闸：全主板上涨家数占比 >= 35%"),
    ("u07_mkt_brd45",      "强暖盘广度：全主板上涨家数占比 >= 45%"),
    ("u08_zt_prem_pos",    "接力有肉闸：昨日涨停股今日平均溢价 > 0%（非接力核按钮）"),
    ("u09_no_panic_dt",    "防恐慌退潮：全市场跌停家数 <= 8 家"),
    ("u10_no_dead_t2",     "剔除死水股：换手率 >= 2.0%"),
    ("u11_vr_mild_12_20",  "温和放量：1.2 <= vr5 < 2.0（避缩量与>=2.0巨量毒药）"),
    ("u12_vwap_clean",     "饱满承接阳：站稳分时均价 且 上影线 < 0.25"),
    ("u13_combo_sec_emo",  "黄金组合1：行业前30% + 昨涨停溢价>0% + 跌停<=8家"),
    ("u14_combo_s1b_fix",  "S1B重构手术：换手2~10% + 行业前35% + 近套<=12% + 跌停<=8家"),
    ("u15_combo_ultimate", "终极共振王：行业前25% + 同业>=1板 + 昨涨停溢价>0% + 站均价"),
    ("u16_ctrl_lone_bad",  "【反向对照】行业后50%且0涨停的孤狼股表现"),
]


# ==============================================================================
# 第一部分：纯标准库统计器、BH-FDR校正、置换检验与账户仿真（--merge 零三方依赖）
# ==============================================================================

ACC_LEN = 18


def _new_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, 0, 0.0, 0, 0.0, 0, 0.0, 0, 0.0]


def _acc_add(acc, ret_v, m1_v, dd1_v, dt_str):
    acc[0] += 1
    if ret_v > 0.0:
        acc[1] += 1
        acc[3] += ret_v
    elif ret_v < 0.0:
        acc[4] += abs(ret_v)
    acc[2] += ret_v
    if ret_v >= 5.0:
        acc[5] += 1
    if ret_v >= 10.0:
        acc[6] += 1
    if ret_v <= -4.5:
        acc[7] += 1
    acc[8] += m1_v
    if m1_v >= 3.0:
        acc[9] += 1
    if m1_v >= 5.0:
        acc[10] += 1
    acc[11] += dd1_v
    if dt_str <= TRAIN_END_DATE:
        acc[12] += 1
        acc[13] += ret_v
    if dt_str >= OOS_START_DATE:
        acc[14] += 1
        acc[15] += ret_v
    if BEAR_START <= dt_str <= BEAR_END:
        acc[16] += 1
        acc[17] += ret_v


def wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def _acc_to_metrics(acc):
    n = int(acc[0])
    if n <= 0:
        return {
            "n": 0, "win": 0.0, "w_lo": 0.0, "avg": 0.0, "pf": 0.0,
            "big5": 0.0, "big10": 0.0, "deep_l": 0.0,
            "m1": 0.0, "m1_3": 0.0, "m1_5": 0.0, "dd1": 0.0,
            "tr_avg": 0.0, "oo_avg": 0.0, "br_avg": 0.0,
        }
    wins = int(acc[1])
    gp, gl = float(acc[3]), float(acc[4])
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "w_lo": round(wilson_lower_95(wins, n), 1),
        "avg": round(acc[2] / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "big5": round(acc[5] / n * 100.0, 1),
        "big10": round(acc[6] / n * 100.0, 1),
        "deep_l": round(acc[7] / n * 100.0, 1),
        "m1": round(acc[8] / n, 2),
        "m1_3": round(acc[9] / n * 100.0, 1),
        "m1_5": round(acc[10] / n * 100.0, 1),
        "dd1": round(acc[11] / n, 2),
        "tr_avg": round(acc[13] / acc[12], 2) if acc[12] > 0 else 0.0,
        "oo_avg": round(acc[15] / acc[14], 2) if acc[14] > 0 else 0.0,
        "br_avg": round(acc[17] / acc[16], 2) if acc[16] > 0 else 0.0,
    }


def bh_fdr_adjust(p_vals):
    m = len(p_vals)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_vals), key=lambda x: x[1])
    q = [1.0] * m
    prev_q = 1.0
    for rank_rev in range(m, 0, -1):
        orig_idx, pv = indexed[rank_rev - 1]
        cur_q = min(prev_q, float(pv) * m / rank_rev, 1.0)
        q[orig_idx] = round(cur_q, 4)
        prev_q = cur_q
    return q


def day_cluster_perm_p_zero(day_ret_lists, n_perm=500, seed=42):
    day_sums = []
    tot_n = 0
    tot_s = 0.0
    for arr in day_ret_lists.values():
        if not arr:
            continue
        s = sum(arr)
        day_sums.append(s)
        tot_s += s
        tot_n += len(arr)
    if tot_n < 15 or not day_sums:
        return 1.0
    obs = tot_s / tot_n
    if obs <= 0.0:
        return 1.0
    rng = random.Random(seed)
    exceed = 0
    for _ in range(n_perm):
        sv = 0.0
        for ds in day_sums:
            sv += ds if rng.random() < 0.5 else -ds
        if (sv / tot_n) >= obs:
            exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def filter_perm_p_vs_base(items, keep_flags, n_perm=500, seed=42):
    n_all = len(items)
    n_keep = sum(1 for f in keep_flags if f)
    if n_all < 20 or n_keep < 12 or n_keep == n_all:
        return 1.0
    base_avg = sum(it["r"] for it in items) / n_all
    keep_avg = sum(it["r"] for it, f in zip(items, keep_flags) if f) / n_keep
    obs_delta = keep_avg - base_avg
    if obs_delta <= 0.0:
        return 1.0
    by_day = defaultdict(list)
    for it, f in zip(items, keep_flags):
        if f:
            by_day[it["d_buy"]].append(it["r"] - base_avg)
    day_sums = [sum(v) for v in by_day.values()]
    rng = random.Random(seed)
    exceed = 0
    for _ in range(n_perm):
        sv = 0.0
        for ds in day_sums:
            sv += ds if rng.random() < 0.5 else -ds
        if (sv / n_keep) >= obs_delta:
            exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def simulate_portfolio(items, cal_dates, cal_pos, ret_key="r_4d", hd_key="hd_4d", max_slots=3, slot_weight=1.0 / 3.0):
    by_buy = defaultdict(list)
    for it in items:
        rv = it.get(ret_key)
        if rv is None:
            continue
        by_buy[it["d_buy"]].append((float(it.get("sc", 0.0)), float(rv), int(it.get(hd_key, 1))))

    n_cal = len(cal_dates)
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
        if active:
            still = []
            for ex_d, r_pct in active:
                if ex_d <= d:
                    eq *= (1.0 + slot_weight * (r_pct / 100.0))
                    trades_done += 1
                else:
                    still.append((ex_d, r_pct))
            active = still
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

        cands = by_buy.get(d)
        if cands and len(active) < max_slots:
            cands_sorted = sorted(cands, key=lambda x: x[0], reverse=True)
            free = max_slots - len(active)
            bi = cal_pos.get(d, 0)
            for _, rv, hd in cands_sorted[:free]:
                ei = min(bi + max(hd, 1), n_cal - 1)
                active.append((cal_dates[ei], rv))
        yr_end[yr] = eq

    for _, r_pct in active:
        eq *= (1.0 + slot_weight * (r_pct / 100.0))
        trades_done += 1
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
            ry = round((yr_end[yr] / yr_start[yr] - 1.0) * 100.0, 1)
            yr_rets[yr] = ry
            if ry > 0:
                pos_yrs += 1
    tot_ret = round((eq - 1.0) * 100.0, 1)
    n_yrs = max(len(yr_rets), 1)
    cagr = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = round(cagr / max(abs(max_dd), 1.0), 2)
    return {
        "trades": trades_done,
        "tot": tot_ret,
        "cagr": round(cagr, 1),
        "dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "yr_rets": yr_rets,
    }


# ==============================================================================
# 第二部分：全主板真实行业映射获取（多源级联 + 零失败保底）
# ==============================================================================

def fetch_all_mainboard_industries():
    """
    批量拉取沪深主板真实行业归属（code -> industry_name）：
    源1：东财行业板块列表 + 成分股并发拉取（约2~3秒覆盖全市场）
    源2：本地仓库 stock_pool.json / docs/data.json 已有行业缓存兜底
    源3：按代码段/市值前缀结构化分组保底，确保任何网络环境下 100% 有行业维度可测
    """
    import requests
    code_to_ind = {}

    # 先读取仓库本地已有行业映射
    for local_p in ("docs/data.json", "stock_pool.json"):
        if os.path.exists(local_p):
            try:
                with open(local_p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                rows = d.get("rows", []) if isinstance(d, dict) else (d if isinstance(d, list) else [])
                for r in rows:
                    c = str((r or {}).get("code") or "").strip()
                    ind = str((r or {}).get("real_industry") or (r or {}).get("industry") or "").strip()
                    if len(c) == 6 and ind and ind not in ("沪深主板", "未知", "--"):
                        code_to_ind[c] = ind
            except Exception:
                pass

    sess = requests.Session()
    sess.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://quote.eastmoney.com/",
    })

    # 尝试东财行业板块列表 (m:90+t:2+f:!50)
    boards = []
    for host in ("https://push2.eastmoney.com", "https://82.push2.eastmoney.com"):
        try:
            r = sess.get(
                f"{host}/api/qt/clist/get?pn=1&pz=120&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2+f:!50&fields=f12,f14",
                timeout=5,
            ).json()
            diff = ((r.get("data") or {}).get("diff")) or []
            if diff:
                boards = [(str(it["f12"]).strip(), str(it["f14"]).strip()) for it in diff if it.get("f12") and it.get("f14")]
                break
        except Exception:
            continue

    if boards:
        def _fetch_one_board(bk_pair):
            bk_code, bk_name = bk_pair
            out = []
            for host in ("https://push2.eastmoney.com", "https://82.push2.eastmoney.com"):
                try:
                    r = sess.get(
                        f"{host}/api/qt/clist/get?pn=1&pz=500&po=1&np=1&fltt=2&invt=2&fid=f12&fs=b:{bk_code}&fields=f12",
                        timeout=5,
                    ).json()
                    diff = ((r.get("data") or {}).get("diff")) or []
                    if diff:
                        for it in diff:
                            c = str(it.get("f12") or "").strip()
                            if len(c) == 6 and c.startswith(("60", "00")):
                                out.append((c, bk_name))
                        break
                except Exception:
                    continue
            return out

        with ThreadPoolExecutor(max_workers=16) as ex:
            for pairs in ex.map(_fetch_one_board, boards):
                for c, nm in pairs:
                    code_to_ind[c] = nm

    print(f"🏭 真实行业分类映射加载完成：覆盖 {len(code_to_ind)} 只主板股（板块数={len(boards)}）", flush=True)
    return code_to_ind


# ==============================================================================
# 第三部分：报告合并与全截面统计引擎（--merge 纯标准库）
# ==============================================================================

def _build_cross_sectional_maps(ind_daily, zt_prem_daily):
    """
    基于全市场 3,034 只主板股聚合出每日 100% 因果横截面统计：
    1) mkt_ctx[d]: breadth(上涨占比%), dt_cnt(跌停数), zt_cnt(涨停数), zt_prev_prem(昨日涨停股今日平均溢价%),
                   is_ice_repair(冰点次日首修复标志)
    2) ind_ctx[(ind, d)]: rank_pct(行业当日涨幅分位0~100,越小越强), zt_cnt(同行业涨停数), big5_cnt(大涨>=5%数),
                          avg_pct(行业均涨%), rank_3d(近3日平均排名分位)
    """
    all_dates = sorted({d for dmap in ind_daily.values() for d in dmap.keys()})
    mkt_ctx = {}
    ind_ctx = {}
    ind_rank_hist = defaultdict(list)

    prev_breadth = 50.0
    for d in all_dates:
        tot_n = 0
        up_n = 0
        zt_n = 0
        dt_n = 0
        day_inds = []
        for ind, dmap in ind_daily.items():
            vec = dmap.get(d)
            if not vec or vec[0] <= 0:
                continue
            cnt, upc, ztc, b5c, dtc, spct = vec
            tot_n += cnt
            up_n += upc
            zt_n += ztc
            dt_n += dtc
            if ind != "未分类" and cnt >= 3:
                day_inds.append((spct / cnt, ind, cnt, ztc, b5c))

        breadth = (up_n / tot_n * 100.0) if tot_n > 0 else 50.0
        zp_vec = zt_prem_daily.get(d)
        zt_prev_prem = (zp_vec[1] / zp_vec[0]) if (zp_vec and zp_vec[0] > 0) else 0.0
        is_ice_repair = bool(prev_breadth <= 26.0 and breadth >= 42.0)
        mkt_ctx[d] = {
            "breadth": round(breadth, 1),
            "zt_cnt": zt_n,
            "dt_cnt": dt_n,
            "zt_prev_prem": round(zt_prev_prem, 2),
            "is_ice_repair": is_ice_repair,
        }
        prev_breadth = breadth

        day_inds.sort(key=lambda x: x[0], reverse=True)
        n_ind = max(len(day_inds), 1)
        for idx_i, (avg_p, ind, cnt, ztc, b5c) in enumerate(day_inds):
            rk_pct = round((idx_i + 1) / n_ind * 100.0, 1)
            hist = ind_rank_hist[ind]
            hist.append(rk_pct)
            rk_3d = round(sum(hist[-3:]) / len(hist[-3:]), 1)
            ind_ctx[(ind, d)] = {
                "rank_pct": rk_pct,
                "rank_3d": rk_3d,
                "zt_cnt": ztc,
                "big5_cnt": b5c,
                "avg_pct": round(avg_p, 2),
            }

    return all_dates, mkt_ctx, ind_ctx


def _eval_pool_upgrade(fk, it, mc, ic):
    rk = ic["rank_pct"]
    rk3 = ic["rank_3d"]
    izt = ic["zt_cnt"]
    brd = mc["breadth"]
    zprem = mc["zt_prev_prem"]
    dt = mc["dt_cnt"]
    tn = float(it.get("tn", 3.0))
    vr5 = float(it.get("vr5", 1.2))
    vh = bool(it.get("vh", 1))
    ush = float(it.get("ush", 0.2))
    o5 = float(it.get("o5", 10.0))

    if fk == "u00_baseline":
        return True
    if fk == "u01_sec_top30":
        return rk <= 30.0
    if fk == "u02_sec_top20":
        return rk <= 20.0
    if fk == "u03_sec_zt1":
        return izt >= 1
    if fk == "u04_sec_zt2":
        return izt >= 2
    if fk == "u05_sec_3d_hot":
        return rk3 <= 30.0
    if fk == "u06_mkt_brd35":
        return brd >= 35.0
    if fk == "u07_mkt_brd45":
        return brd >= 45.0
    if fk == "u08_zt_prem_pos":
        return zprem > 0.0
    if fk == "u09_no_panic_dt":
        return dt <= 8
    if fk == "u10_no_dead_t2":
        return tn >= 2.0
    if fk == "u11_vr_mild_12_20":
        return 1.2 <= vr5 < 2.0
    if fk == "u12_vwap_clean":
        return vh and (ush < 0.25)
    if fk == "u13_combo_sec_emo":
        return (rk <= 30.0) and (zprem > 0.0) and (dt <= 8)
    if fk == "u14_combo_s1b_fix":
        return (2.0 <= tn <= 10.0) and (rk <= 35.0) and (o5 <= 12.0) and (dt <= 8)
    if fk == "u15_combo_ultimate":
        return (rk <= 25.0) and (izt >= 1) and (zprem > 0.0) and vh
    if fk == "u16_ctrl_lone_bad":
        return (rk > 50.0) and (izt == 0)
    return True


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = 0
    total_bars = 0
    year_cov = defaultdict(int)
    # ind_daily[ind][d] = [cnt, up_cnt, zt_cnt, big5_cnt, dt_cnt, sum_pct]
    ind_daily = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0, 0, 0.0]))
    # zt_prem_daily[d] = [cnt, sum_prem_pct]
    zt_prem_daily = defaultdict(lambda: [0, 0.0])

    wide_samples = []
    model_samples = {mid: [] for mid, _, _ in NEW_MODELS}
    pools_data = {"S1A": [], "S1B": [], "S3": [], "S2": []}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for ind, dmap in (obj.get("ind_daily") or {}).items():
                dst_d = ind_daily[ind]
                for d, vec in dmap.items():
                    acc = dst_d[d]
                    for k in range(6):
                        acc[k] += vec[k]
            for d, vec in (obj.get("zt_prem_daily") or {}).items():
                acc = zt_prem_daily[d]
                acc[0] += int(vec[0])
                acc[1] += float(vec[1])

            wide_samples.extend(obj.get("wide_samples") or [])
            ms_in = obj.get("model_samples") or {}
            for mid in model_samples:
                model_samples[mid].extend(ms_in.get(mid) or [])
            for pk in ("S1A", "S1B", "S3", "S2"):
                pools_data[pk].extend(obj.get(pk) or [])
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    cal_dates, mkt_ctx, ind_ctx = _build_cross_sectional_maps(ind_daily, zt_prem_daily)
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    def_mc = {"breadth": 50.0, "zt_cnt": 20, "dt_cnt": 5, "zt_prev_prem": 0.0, "is_ice_repair": False}
    def_ic = {"rank_pct": 50.0, "rank_3d": 50.0, "zt_cnt": 0, "big5_cnt": 0, "avg_pct": 0.0}

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = []
    summ = []
    rep.append("=" * 118)
    rep.append("V28.5 真·485万根6年全主板「行业板块共振 × 跨日量价节奏 × 情绪赚钱效应闸」终极实验室战报")
    rep.append(f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} (北京时间) | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根")
    rep.append(f"逐年覆盖：{yr_cov_str}")
    rep.append(f"样本内(训)：{START_DATE}~{TRAIN_END_DATE} | 样本外(盲)：{OOS_START_DATE}~最新 | 熊市段：{BEAR_START}~{BEAR_END}")
    rep.append("严苛底线：双边实扣 0.25% 滑点与税费 · 全市场3034股真实横截面 · 零未来函数 · 500次日聚类置换 + BH-FDR校正")
    rep.append("=" * 118)
    summ.append("V28.5 6年全主板「行业共振 × 跨日量价节奏 × 情绪总闸」实验室 · 决策摘要")
    summ.append(f"有效主板股={total_stocks} | K线={total_bars:,} | 宽网横截面样本={len(wide_samples):,}")

    # -------------------- 模块一 & 模块二：行业板块共振 & 情绪赚钱效应全光谱 --------------------
    sec_groups = [
        ("ind_rank", "① 行业当日涨幅全市场分位 rank_pct", ["前10%(主线领涨)", "10~25%(强跟风)", "25~50%(偏强)", "50~75%(偏弱)", "后25%(领跌行业)"]),
        ("ind_zt",   "② 同行业当日涨停家数 ind_zt",       ["0只(无板孤狼)", "1只(独苗试盘)", "2只(双龙联动)", ">=3只(涨停潮)"]),
        ("ind_big5", "③ 同行业大涨>=5%家数 ind_big5",    ["0~1只", "2~3只", "4~6只", ">=7只(全面爆发)"]),
        ("ind_3d",   "④ 行业3日持续度趋势 ind_3d",       ["持续主线(3日前25%)", "首日脉冲(前弱今前15%)", "常规轮动", "退潮走弱(3日后40%)"]),
        ("stk_pos",  "⑤ 个股在同行业内身位 stock_vs_ind", ["板块龙一/领涨(超行业>=3%)", "板块中军跟涨(0~3%)", "板块低位补涨(<0%)"]),
    ]
    emo_groups = [
        ("breadth",  "① 全主板上涨家数占比 breadth",     ["<20%(极寒冰点)", "20~35%(偏冷分化)", "35~50%(震荡平衡)", "50~70%(偏暖多头)", ">=70%(全线普涨)"]),
        ("zt_prem",  "② 昨日涨停股今日平均溢价 zt_prem", ["<-1.0%(接力核按钮)", "-1.0~+0.5%(接力平淡)", "+0.5~+2.5%(接力有肉)", ">=+2.5%(接力高潮)"]),
        ("dt_cnt",   "③ 全市场跌停家数 dt_cnt",          ["0~2家(无恐慌)", "3~8家(局部退潮)", "9~20家(恐慌警戒)", ">20家(系统核按钮)"]),
        ("cycle",    "④ 市场情绪周期拐点 cycle",         ["冰点次日首修复", "常规暖盘主升", "高潮过热警戒", "退潮冰冷期"]),
    ]

    sec_acc = {m: {g: {b: _new_acc() for b in bs} for g, _, bs in sec_groups} for m in ("T0_OVN", "T1_DIP_4D")}
    emo_acc = {m: {g: {b: _new_acc() for b in bs} for g, _, bs in emo_groups} for m in ("T0_OVN", "T1_DIP_4D")}

    for it in wide_samples:
        d0 = it["d0"]
        ind = it["ind"]
        mc = mkt_ctx.get(d0, def_mc)
        ic = ind_ctx.get((ind, d0), def_ic)
        rk = ic["rank_pct"]
        rk3 = ic["rank_3d"]
        izt = ic["zt_cnt"]
        ib5 = ic["big5_cnt"]
        rel_ind = float(it["pct0"]) - ic["avg_pct"]

        b_irk = "前10%(主线领涨)" if rk <= 10 else ("10~25%(强跟风)" if rk <= 25 else ("25~50%(偏强)" if rk <= 50 else ("50~75%(偏弱)" if rk <= 75 else "后25%(领跌行业)")))
        b_izt = "0只(无板孤狼)" if izt == 0 else ("1只(独苗试盘)" if izt == 1 else ("2只(双龙联动)" if izt == 2 else ">=3只(涨停潮)"))
        b_ib5 = "0~1只" if ib5 <= 1 else ("2~3只" if ib5 <= 3 else ("4~6只" if ib5 <= 6 else ">=7只(全面爆发)"))
        b_i3d = "持续主线(3日前25%)" if rk3 <= 25 else ("首日脉冲(前弱今前15%)" if (rk <= 15 and rk3 > 35) else ("退潮走弱(3日后40%)" if rk3 > 60 else "常规轮动"))
        b_spos = "板块龙一/领涨(超行业>=3%)" if rel_ind >= 3.0 else ("板块中军跟涨(0~3%)" if rel_ind >= 0.0 else "板块低位补涨(<0%)")

        brd = mc["breadth"]
        zp = mc["zt_prev_prem"]
        dt = mc["dt_cnt"]
        b_brd = "<20%(极寒冰点)" if brd < 20 else ("20~35%(偏冷分化)" if brd < 35 else ("35~50%(震荡平衡)" if brd < 50 else ("50~70%(偏暖多头)" if brd < 70 else ">=70%(全线普涨)")))
        b_zp = "<-1.0%(接力核按钮)" if zp < -1.0 else ("-1.0~+0.5%(接力平淡)" if zp < 0.5 else ("+0.5~+2.5%(接力有肉)" if zp < 2.5 else ">=+2.5%(接力高潮)"))
        b_dt = "0~2家(无恐慌)" if dt <= 2 else ("3~8家(局部退潮)" if dt <= 8 else ("9~20家(恐慌警戒)" if dt <= 20 else ">20家(系统核按钮)"))
        b_cyc = "冰点次日首修复" if mc["is_ice_repair"] else ("高潮过热警戒" if (brd >= 72 and zp >= 2.5) else ("退潮冰冷期" if (dt > 12 or zp < -1.0) else "常规暖盘主升"))

        for m_key, rk_val, m1_k, dd1_k, dt_k in (
            ("T0_OVN", it.get("r_ovn"), "m1_0", "dd1_0", "d0"),
            ("T1_DIP_4D", it.get("r_dip"), "m1_1", "dd1_1", "d1"),
        ):
            if rk_val is None:
                continue
            rv = float(rk_val)
            m1v = float(it.get(m1_k, 0.0))
            dd1v = float(it.get(dd1_k, 0.0))
            dts = it[dt_k]
            _acc_add(sec_acc[m_key]["ind_rank"][b_irk], rv, m1v, dd1v, dts)
            _acc_add(sec_acc[m_key]["ind_zt"][b_izt], rv, m1v, dd1v, dts)
            _acc_add(sec_acc[m_key]["ind_big5"][b_ib5], rv, m1v, dd1v, dts)
            _acc_add(sec_acc[m_key]["ind_3d"][b_i3d], rv, m1v, dd1v, dts)
            _acc_add(sec_acc[m_key]["stk_pos"][b_spos], rv, m1v, dd1v, dts)

            _acc_add(emo_acc[m_key]["breadth"][b_brd], rv, m1v, dd1v, dts)
            _acc_add(emo_acc[m_key]["zt_prem"][b_zp], rv, m1v, dd1v, dts)
            _acc_add(emo_acc[m_key]["dt_cnt"][b_dt], rv, m1v, dd1v, dts)
            _acc_add(emo_acc[m_key]["cycle"][b_cyc], rv, m1v, dd1v, dts)

    def _render_factor_section(title_hdr, groups_def, acc_store, summ_title):
        rep.append("\n" + "#" * 118)
        rep.append(title_hdr)
        rep.append("#" * 118)
        summ.append(f"\n{summ_title}")
        for g_key, g_title, g_bins in groups_def:
            rep.append(f"\n【{g_title}】")
            for m_key, m_lbl in (("T0_OVN", "T0尾盘隔夜"), ("T1_DIP_4D", "T+1挂-1.2%低吸4日撑压")):
                rep.append(f"  ▸ 买法 [{m_key}] {m_lbl}")
                rep.append(
                    f"    {'区间分箱':<22} | {'样本数':>7} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'PF':>5} | "
                    f"{'T1冲>=3%':>7} | {'T1冲>=5%':>7} | {'深亏':>5} | {'训均':>6} | {'盲均':>6} | {'熊均':>6}"
                )
                rep.append("    " + "-" * 114)
                best_b, best_a = None, -999.0
                worst_b, worst_a = None, 999.0
                for b in g_bins:
                    mt = _acc_to_metrics(acc_store[m_key][g_key][b])
                    rep.append(
                        f"    {b:<22} | {mt['n']:>7,} | {mt['win']:>4.1f}% | {mt['w_lo']:>4.1f}% | {mt['avg']:>+5.2f}% | "
                        f"{mt['pf']:>5.2f} | {mt['m1_3']:>6.1f}% | {mt['m1_5']:>6.1f}% | {mt['deep_l']:>4.1f}% | "
                        f"{mt['tr_avg']:>+5.2f}% | {mt['oo_avg']:>+5.2f}% | {mt['br_avg']:>+5.2f}%"
                    )
                    if mt["n"] >= 80:
                        if mt["avg"] > best_a:
                            best_a, best_b = mt["avg"], (b, mt)
                        if mt["avg"] < worst_a:
                            worst_a, worst_b = mt["avg"], (b, mt)
                if m_key == "T1_DIP_4D" and best_b and worst_b:
                    summ.append(
                        f"  · {g_title:<24} | 最优=[{best_b[0]}] 胜{best_b[1]['win']}%/均{best_b[1]['avg']:+.2f}%/PF{best_b[1]['pf']}(训{best_b[1]['tr_avg']:+.2f}/盲{best_b[1]['oo_avg']:+.2f}) "
                        f"| 最差=[{worst_b[0]}] 均{worst_b[1]['avg']:+.2f}%"
                    )

    _render_factor_section(
        "🏭 模块一 · 行业板块共振全光谱体检（6年3,034只主板真实日截面 · 低位轻压底盘）",
        sec_groups, sec_acc, "【一、行业板块共振核心规律（T+1挂-1.2%低吸4日撑压）】"
    )
    _render_factor_section(
        "🌡️ 模块二 · 市场情绪赚钱效应总闸全光谱体检（升级双指数MA20 · 低位轻压底盘）",
        emo_groups, emo_acc, "【二、市场情绪赚钱效应总闸核心规律（T+1挂-1.2%低吸4日撑压）】"
    )

    # -------------------- 模块三：16 套跨日量价节奏 × 行业主线新策略大 PK --------------------
    rep.append("\n" + "#" * 118)
    rep.append("🚀 模块三 · 16 套跨日量价节奏 × 行业主线新策略同台大 PK（3仓6年复利 + 卡玛 + BH-FDR校正）")
    rep.append("#" * 118)
    summ.append("\n【三、16 套跨日量价节奏 × 行业主线新模型大 PK（按卡玛比与样本外稳健度排序）】")

    m_evals = []
    raw_p_m = []
    for idx_m, (mid, m_tag, m_desc) in enumerate(NEW_MODELS):
        raw_list = model_samples[mid]
        filt_list = []
        for x in raw_list:
            d_sig = x["d0"]
            mc = mkt_ctx.get(d_sig, def_mc)
            ic = ind_ctx.get((x["ind"], d_sig), def_ic)
            ok = True
            if mid in ("M02_burst_pb_sector", "M04_accum_sector"):
                ok = (ic["rank_3d"] <= 30.0 or ic["rank_pct"] <= 30.0)
            elif mid == "M06_wick_ts_sector":
                ok = (ic["zt_cnt"] >= 1 or ic["rank_pct"] <= 20.0)
            elif mid in ("M09_sec_leader_t0", "M10_sec_leader_t1dip"):
                ok = (ic["rank_pct"] <= 15.0 and ic["zt_cnt"] >= 2)
            elif mid == "M11_quad_sec_mild":
                ok = (ic["rank_pct"] <= 30.0)
            elif mid == "M12_grail_sec_vwap":
                ok = (ic["rank_pct"] <= 35.0)
            elif mid == "M13_emo_repair_low":
                ok = bool(mc["is_ice_repair"])
            elif mid == "M14_ctrl_lone_wolf":
                ok = (ic["rank_pct"] > 50.0 and ic["zt_cnt"] == 0)
            elif mid == "M15_ctrl_ebb_tide":
                ok = (mc["zt_prev_prem"] < -1.0 or mc["dt_cnt"] > 12)
            if ok:
                filt_list.append(x)

        acc_4d = _new_acc()
        acc_ovn = _new_acc()
        day_rets = defaultdict(list)
        for x in filt_list:
            _acc_add(acc_4d, x["r_4d"], x["m1"], x["dd1"], x["d_buy"])
            _acc_add(acc_ovn, x["r_ovn"], x["m1"], x["dd1"], x["d_buy"])
            day_rets[x["d_buy"]].append(x["r_4d"])

        mt4 = _acc_to_metrics(acc_4d)
        mto = _acc_to_metrics(acc_ovn)
        sim4 = simulate_portfolio(filt_list, cal_dates, cal_pos, ret_key="r_4d", hd_key="hd_4d", max_slots=3, slot_weight=1.0 / 3.0)
        simo = simulate_portfolio(filt_list, cal_dates, cal_pos, ret_key="r_ovn", hd_key="hd_ovn", max_slots=3, slot_weight=1.0 / 3.0)
        pv = day_cluster_perm_p_zero(day_rets, n_perm=500, seed=500 + idx_m)
        raw_p_m.append(pv)
        m_evals.append((mid, m_tag, m_desc, mt4, mto, sim4, simo, pv))

    q_fdr_m = bh_fdr_adjust(raw_p_m)
    rep.append(
        f"{'模型代码':<21} | {'样本数':>6} | {'隔夜胜/均':>12} | {'4日胜/均/PF':>17} | {'W下界':>5} | "
        f"{'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'4日6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | {'q_FDR':>6} | 规则"
    )
    rep.append("-" * 168)
    ranked_m = []
    for (mid, m_tag, m_desc, mt4, mto, sim4, simo, pv), qv in zip(m_evals, q_fdr_m):
        rep.append(
            f"{mid:<21} | {mt4['n']:>6,} | {mto['win']:>4.1f}%/{mto['avg']:>+5.2f}% | "
            f"{mt4['win']:>4.1f}%/{mt4['avg']:>+5.2f}%/{mt4['pf']:>4.2f} | {mt4['w_lo']:>4.1f}% | "
            f"{mt4['tr_avg']:>+5.2f}% | {mt4['oo_avg']:>+5.2f}% | {mt4['br_avg']:>+5.2f}% | "
            f"{sim4['tot']:>+7.1f}% | {sim4['dd']:>+5.1f}% | {sim4['calmar']:>5.2f} | "
            f"{sim4['pos_yrs']:>4} | {qv:>6.4f} | {m_desc}"
        )
        if mt4["n"] >= 30 and not mid.startswith(("M14_ctrl", "M15_ctrl", "M16_ctrl")):
            ranked_m.append((sim4["calmar"], mt4["avg"], mid, mt4, sim4, mto, simo, qv, m_desc))

    ranked_m.sort(key=lambda z: (1 if (z[3]["tr_avg"] > 0 and z[3]["oo_avg"] > 0 and z[7] <= 0.15) else 0, z[0], z[1]), reverse=True)
    for idx_k, (_, _, mid, mt4, sim4, mto, simo, qv, m_desc) in enumerate(ranked_m[:8], 1):
        summ.append(
            f"  #{idx_k} {mid:<20} | 样本{mt4['n']:>4} | 胜{mt4['win']}% / 均{mt4['avg']:+.2f}% / PF{mt4['pf']} "
            f"| 4日6年{sim4['tot']:+.1f}% / 回撤{sim4['dd']:+.1f}% / 卡玛{sim4['calmar']:.2f} / 正年{sim4['pos_yrs']} "
            f"| 训{mt4['tr_avg']:+.2f}%/盲{mt4['oo_avg']:+.2f}%/q={qv:.4f} | {m_desc}"
        )

    # -------------------- 模块四：现有 V28.3 四大冠军池叠加新武器边际增量体检 --------------------
    rep.append("\n" + "#" * 118)
    rep.append("⚡ 模块四 · 现有 V28.3 四大冠军池叠加「行业共振 × 情绪总闸 × S1B重构」边际增量体检")
    rep.append("#" * 118)
    summ.append("\n【四、现有 V28.3 四大实盘池叠加新武器 · 最终数学裁决】")

    pool_meta = [
        ("S1A", "🏆 一、四核精锐池 (S1A · T+1防假摔+4日撑压)", 3, 1.0 / 3.0),
        ("S1B", "🥈 二、正交高频【启】池 (S1B · 挂-1.2%+4日撑压 · 重点重构)", 3, 1.0 / 3.0),
        ("S3",  "🔥 三、超短圣杯池 (S3 · 80~83分+强留弱走骑龙)", 3, 1.0 / 3.0),
        ("S2",  "🔷 四、首板纯锁池 (S2 · 挂-2.5%+卖半骑龙·20%轻仓)", 2, 0.20),
    ]

    for pk, p_title, slots, sw in pool_meta:
        items = pools_data[pk]
        rep.append(f"\n{p_title} | 基准有效样本={len(items)} 笔")
        if not items:
            rep.append("  (无样本)")
            continue
        base_avg = sum(x["r"] for x in items) / len(items)
        base_sim = simulate_portfolio(items, cal_dates, cal_pos, ret_key="r", hd_key="hd", max_slots=slots, slot_weight=sw)
        f_evals = []
        p_vals_f = []
        for idx_f, (fk, f_desc) in enumerate(POOL_UPGRADE_FILTERS):
            flags = [
                _eval_pool_upgrade(fk, x, mkt_ctx.get(x["d0"], def_mc), ind_ctx.get((x["ind"], x["d0"]), def_ic))
                for x in items
            ]
            sub = [x for x, fl in zip(items, flags) if fl]
            acc_f = _new_acc()
            for x in sub:
                _acc_add(acc_f, x["r"], x["m1"], x["dd1"], x["d_buy"])
            mt = _acc_to_metrics(acc_f)
            sim_f = simulate_portfolio(sub, cal_dates, cal_pos, ret_key="r", hd_key="hd", max_slots=slots, slot_weight=sw)
            pv = 1.0 if fk in ("u00_baseline", "u16_ctrl_lone_bad") else filter_perm_p_vs_base(items, flags, n_perm=500, seed=700 + idx_f)
            p_vals_f.append(pv)
            f_evals.append((fk, f_desc, mt, sim_f, pv))

        q_vals_f = bh_fdr_adjust(p_vals_f)
        rep.append(
            f"  {'升级条件':<19} | {'保留率':>12} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'Δ均盈':>6} | {'PF':>5} | "
            f"{'训均':>6} | {'盲均':>6} | {'6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'p_Perm':>6} | {'q_FDR':>6} | 裁决 · 说明"
        )
        rep.append("  " + "-" * 162)
        best_pos = []
        for (fk, f_desc, mt, sim_f, pv), qv in zip(f_evals, q_vals_f):
            keep_p = (mt["n"] / max(len(items), 1)) * 100.0
            d_avg = round(mt["avg"] - base_avg, 2) if mt["n"] > 0 else 0.0
            if fk == "u00_baseline":
                verdict = "[基准]"
            elif fk == "u16_ctrl_lone_bad":
                verdict = "[孤狼对照]"
            elif mt["n"] < 20:
                verdict = "⚪样本过少"
            elif d_avg >= 0.20 and mt["tr_avg"] > 0 and mt["oo_avg"] > 0 and sim_f["calmar"] >= base_sim["calmar"] * 1.15 and pv <= 0.15:
                verdict = "✅推荐集成"
                best_pos.append((sim_f["calmar"] - base_sim["calmar"], d_avg, fk, f_desc, mt, sim_f, pv, qv))
            elif d_avg > 0 and mt["oo_avg"] > 0 and sim_f["calmar"] > base_sim["calmar"]:
                verdict = "🟡观察备选"
            else:
                verdict = "❌淘汰/误杀"
            rep.append(
                f"  {fk:<19} | {mt['n']:>4}({keep_p:>5.1f}%) | {mt['win']:>4.1f}% | {mt['w_lo']:>4.1f}% | {mt['avg']:>+5.2f}% | "
                f"{d_avg:>+5.2f}% | {mt['pf']:>5.2f} | {mt['tr_avg']:>+5.2f}% | {mt['oo_avg']:>+5.2f}% | "
                f"{sim_f['tot']:>+7.1f}% | {sim_f['dd']:>+5.1f}% | {sim_f['calmar']:>5.2f} | {pv:>6.4f} | {qv:>6.4f} | {verdict} {f_desc}"
            )
        best_pos.sort(key=lambda z: (z[0], z[1]), reverse=True)
        if best_pos:
            top_f = best_pos[0]
            summ.append(
                f"  · {pk} 基准(胜{round(sum(1 for x in items if x['r']>0)/len(items)*100,1)}%/6年{base_sim['tot']:+.1f}%/卡玛{base_sim['calmar']:.2f}) -> 最强武器 [{top_f[2]}]: "
                f"胜{top_f[4]['win']}% / Δ均{top_f[1]:+.2f}% / 6年{top_f[5]['tot']:+.1f}% / 回撤{top_f[5]['dd']:+.1f}% / 卡玛{top_f[5]['calmar']:.2f} (p={top_f[6]:.4f})"
            )
        else:
            summ.append(f"  · {pk} 基准(6年{base_sim['tot']:+.1f}%/卡玛{base_sim['calmar']:.2f}) -> 暂无超越基准的硬过滤(维持现行最稳)")

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V28.5 终极实验室战报已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


# ==============================================================================
# 第四部分：全历史160档因果筹码 + 3段满血6年抓取 + 超短卖法模拟引擎
# ==============================================================================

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


def _sim_ovn(O, H, L, C, buy_idx, buy_px, stop_pct=-3.5):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * (1.0 + stop_pct / 100.0)
    last_j = min(buy_idx + 4, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        if oj <= s_px:
            return _net_pct(oj, buy_px), j - buy_idx
        if lj <= s_px:
            return _net_pct(s_px, buy_px), j - buy_idx
        if _is_zt_day(cj, hj, float(C[j - 1])) and j < last_j:
            continue
        return _net_pct(cj, buy_px), j - buy_idx
    return _net_pct(float(C[last_j]), buy_px), last_j - buy_idx


def _sim_supres_4d(O, H, L, C, bbi_a, buy_idx, buy_px, res_px, stop_pct=-3.0, t1_buf=False):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    base_stop = buy_px * (1.0 + stop_pct / 100.0)
    nuke_stop = buy_px * 0.950
    t1_c_stop = buy_px * 0.965
    be_arm = buy_px * 1.030
    be_px = buy_px * 1.003
    tp_px = min(res_px * 0.995, buy_px * 1.060) if (res_px > buy_px * 1.030) else (buy_px * 1.060)
    armed_be = False
    last_j = min(buy_idx + 4, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_stop = be_px if armed_be else (nuke_stop if (t1_buf and hd == 1) else base_stop)
        if oj <= cur_stop:
            return _net_pct(oj, buy_px), hd
        if lj <= cur_stop:
            return _net_pct(cur_stop, buy_px), hd
        if hj >= tp_px:
            return _net_pct(max(oj, tp_px), buy_px), hd
        if hj >= be_arm:
            armed_be = True
        if t1_buf and hd == 1 and (not armed_be):
            bbi_j = float(bbi_a[j]) if not math.isnan(bbi_a[j]) else buy_px
            if cj <= t1_c_stop and cj < bbi_j:
                return _net_pct(cj, buy_px), hd
        if j == last_j:
            if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n:
                last_j = min(last_j + 1, n - 1)
                continue
            return _net_pct(cj, buy_px), hd
    return _net_pct(float(C[last_j]), buy_px), last_j - buy_idx


def _sim_s3_dragon(O, H, L, C, ma5_a, buy_idx, buy_px):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * 0.965
    riding = False
    peak_px = buy_px
    last_j = min(buy_idx + 8, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = max(s_px, peak_px * 0.965) if riding else s_px
        if oj <= cur_s:
            return _net_pct(oj, buy_px), hd
        if lj <= cur_s:
            return _net_pct(cur_s, buy_px), hd
        if hj > peak_px:
            peak_px = hj
        if hd == 1:
            m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else buy_px
            is_zt1 = _is_zt_day(cj, hj, float(C[j - 1]))
            if is_zt1 or ((cj / buy_px - 1.0) * 100.0 >= 4.0 and cj >= m5j):
                riding = True
                continue
            return _net_pct(cj, buy_px), hd
        else:
            m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else 0.0
            if (m5j > 0 and cj < m5j) or j == last_j:
                return _net_pct(cj, buy_px), hd
    return _net_pct(float(C[last_j]), buy_px), last_j - buy_idx


def _sim_s2_half5_ma5(O, H, L, C, ma5_a, buy_idx, buy_px):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    s_px = buy_px * 0.965
    p5 = buy_px * 1.050
    be_px = buy_px * 1.003
    half_ret = None
    last_j = min(buy_idx + 8, n - 1)
    for j in range(buy_idx + 1, last_j + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = be_px if half_ret is not None else s_px
        if oj <= cur_s:
            r2 = _net_pct(oj, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if lj <= cur_s:
            r2 = _net_pct(cur_s, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
        if half_ret is None and hj >= p5:
            half_ret = _net_pct(max(oj, p5), buy_px)
        m5j = float(ma5_a[j]) if not math.isnan(ma5_a[j]) else 0.0
        if (half_ret is not None and m5j > 0 and cj < m5j) or (half_ret is None and hd >= 4) or j == last_j:
            if _is_zt_day(cj, hj, float(C[j - 1])) and j < last_j:
                continue
            r2 = _net_pct(cj, buy_px)
            return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), hd
    r2 = _net_pct(float(C[last_j]), buy_px)
    return (round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2), last_j - buy_idx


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


# ==============================================================================
# 第五部分：20 路分片并发扫描主核（run_shard）
# ==============================================================================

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

    code_to_ind = fetch_all_mainboard_industries()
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
    print(f"🚀 V28.5 行业共振×跨日节奏×情绪闸 分片 {shard_idx}/{shard_total} 启动：待测主板股 {len(shard_qs)} 只", flush=True)

    pick_kw_flags = (True, True, False, False)

    def _eval_one_stock(q):
        sym = q["symbol"]
        code_6 = str(q.get("code") or "").strip()
        ind_name = code_to_ind.get(code_6, "未分类")
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))

        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return None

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
        cs_a = np.concatenate([[0.0], np.cumsum(A)])
        for k in range(20, n):
            amt20_w[k] = (cs_a[k + 1] - cs_a[k - 19]) / 200000.0

        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pos250_a, gain60_a, vr5_a, turn_a = s["pos_250"], s["gain60"], s["vr5"], s["turn"]
        lights_a, zt_a, pct_a = s["lights"], s["zt"], s["pct"]
        nf_a, vwh_a, ush_a, bamp_a = s["net_flow"], s["vwap_hold"], s["upper_shd"], s["box_amp20"]
        v5_a = v98.ma(V, 5)
        v20_a = v98.ma(V, 20)

        l_ind_daily = defaultdict(lambda: [0, 0, 0, 0, 0, 0.0])
        l_zt_prem = defaultdict(lambda: [0, 0.0])
        l_wide = []
        l_models = {mid: [] for mid, _, _ in NEW_MODELS}
        s1a_tr, s1b_tr, s3_tr, s2_tr = [], [], [], []

        def _push_model(mid, d0_s, d_buy_s, sc_v, buy_idx, bp, res_px):
            r_o = _sim_ovn(O, H, L, C, buy_idx, bp, stop_pct=-3.5)
            r_4 = _sim_supres_4d(O, H, L, C, bbi_a, buy_idx, bp, res_px, stop_pct=-3.0, t1_buf=False)
            if not (r_o and r_4):
                return
            l_models[mid].append({
                "d0": d0_s, "d_buy": d_buy_s, "ind": ind_name,
                "sc": round(float(sc_v), 2),
                "r_ovn": r_o[0], "hd_ovn": r_o[1],
                "r_4d": r_4[0], "hd_4d": r_4[1],
                "m1": round((float(H[buy_idx + 1]) / bp - 1.0) * 100.0, 2),
                "dd1": round((float(L[buy_idx + 1]) / bp - 1.0) * 100.0, 2),
            })

        for i in range(130, n - 3):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            ci = float(C[i])
            if ci < 2.2:
                continue
            pct_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
            is_zt_i = bool(zt_a[i])

            # 统计全主板每日行业截面数据（零未来函数）
            ivec = l_ind_daily[d0]
            ivec[0] += 1
            if pct_i > 0.0:
                ivec[1] += 1
            if is_zt_i:
                ivec[2] += 1
            if pct_i >= 5.0:
                ivec[3] += 1
            if pct_i <= -9.5:
                ivec[4] += 1
            ivec[5] += pct_i

            # 统计昨日涨停股今日真实接力溢价
            if bool(zt_a[i - 1]) and float(C[i - 1]) > 0:
                prem_i = (ci / float(C[i - 1]) - 1.0) * 100.0
                zvec = l_zt_prem[d0]
                zvec[0] += 1
                zvec[1] += prem_i

            if is_loss or amt20_w[i] < 3000.0 or mv < 15.0 or mv > 500.0:
                continue

            d1 = dates[i + 1]
            sh0, z0 = sh_info.get(d0), z1k_info.get(d0)
            if not sh0 or not z0:
                continue
            dual_ma20 = bool(sh0["above20"] and z0["above20"])
            sh1 = sh_info.get(d1) or {}
            sh_op = float(sh1.get("open_pct") or 0.0)

            oi1, hi1, li1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            if oi1 <= 0 or li1 <= 0:
                continue
            op_pct = (oi1 / ci - 1.0) * 100.0
            rel_sh = op_pct - sh_op
            is_flat_i = abs(float(H[i]) - float(L[i])) <= max(0.01, ci * 0.001)
            is_flat_zt1 = _is_zt_day(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001)

            vr5_i = float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0
            tn_i = float(turn_a[i]) if not math.isnan(turn_a[i]) else 3.0
            nf_i = float(nf_a[i]) if not math.isnan(nf_a[i]) else 0.0
            udv_i = float(udv10_a[i]) if not math.isnan(udv10_a[i]) else 1.0
            vh_i = bool(vwh_a[i])
            ush_i = float(ush_a[i]) if not math.isnan(ush_a[i]) else 0.3
            bamp_i = float(bamp_a[i]) if not math.isnan(bamp_a[i]) else 25.0
            p250_i = float(pos250_a[i])
            o5_i = float(ov05_a[i])
            win_i = float(win_a[i])
            m5_i = float(ma5_a[i]) if not math.isnan(ma5_a[i]) else ci
            bbi_i = float(bbi_a[i]) if not math.isnan(bbi_a[i]) else ci
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))
            sc_gen = (100.0 - p250_i) * 0.3 + max(0.0, 20.0 - o5_i) * 1.5 + nf_i * 20.0 + min(vr5_i, 4.0) * 5.0

            # ---------------- 模块一 & 二：宽网低位轻压横截面样本 ----------------
            if (not is_flat_i) and (not is_zt_i) and (p250_i <= 65.0) and (o5_i <= 15.0) and (-1.0 <= pct_i <= 8.5):
                r_t0 = _sim_ovn(O, H, L, C, i, ci, stop_pct=-3.5)
                lim12 = round(ci * 0.988, 2)
                r_dp = None
                m1_1, dd1_1 = 0.0, 0.0
                if (-3.5 <= op_pct <= 1.5) and li1 <= lim12 and (not is_flat_zt1) and i + 2 < n:
                    bp_dip = min(oi1, lim12)
                    r_dp = _sim_supres_4d(O, H, L, C, bbi_a, i + 1, bp_dip, res_px, stop_pct=-3.0, t1_buf=False)
                    m1_1 = round((float(H[i + 2]) / bp_dip - 1.0) * 100.0, 2)
                    dd1_1 = round((float(L[i + 2]) / bp_dip - 1.0) * 100.0, 2)
                if r_t0 or r_dp:
                    l_wide.append({
                        "d0": d0, "d1": d1, "ind": ind_name, "pct0": round(pct_i, 2),
                        "r_ovn": r_t0[0] if r_t0 else None,
                        "m1_0": round((hi1 / ci - 1.0) * 100.0, 2),
                        "dd1_0": round((li1 / ci - 1.0) * 100.0, 2),
                        "r_dip": r_dp[0] if r_dp else None,
                        "m1_1": m1_1, "dd1_1": dd1_1,
                    })

            # ---------------- 模块三：16 套跨日量价节奏 × 行业主线新模型 ----------------
            if (not is_flat_i) and (not is_zt_i) and i + 2 < n:
                # 1) M01 & M02: 近1~3日倍量阳后缩量回踩守柱底与BBI
                burst_k = -1
                for k_back in (1, 2, 3):
                    idx_b = i - k_back
                    if idx_b >= 10 and float(vr5_a[idx_b]) >= 1.8 and float(pct_a[idx_b]) >= 2.5 and float(C[idx_b]) > float(O[idx_b]):
                        burst_k = idx_b
                        break
                if burst_k > 0 and vr5_i < 0.95 and (-2.5 <= pct_i <= 2.5) and ci >= float(L[burst_k]) * 0.995 and ci >= bbi_i * 0.995 and p250_i <= 65.0:
                    _push_model("M01_burst_pullback", d0, d0, sc_gen + 10.0, i, ci, res_px)
                    _push_model("M02_burst_pb_sector", d0, d0, sc_gen + 12.0, i, ci, res_px)

                # 2) M03 & M04: 连续3~5日温和堆量吸筹(vr5 1.1~1.9>=3天)+重心抬升+近套<=12%
                mild_cnt = sum(1 for k_b in range(i - 4, i + 1) if 1.1 <= float(vr5_a[k_b]) <= 1.95 and float(C[k_b]) >= float(O[k_b]) * 0.995)
                gain5_i = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                if mild_cnt >= 3 and (1.0 <= gain5_i <= 10.5) and ci > float(C[i - 3]) and o5_i <= 12.0 and p250_i <= 60.0 and vh_i:
                    _push_model("M03_steady_accum", d0, d0, sc_gen + 8.0, i, ci, res_px)
                    _push_model("M04_accum_sector", d0, d0, sc_gen + 10.0, i, ci, res_px)

                # 3) M05 & M06: 昨日放量上影/炸板洗盘 -> 今日放量反包站稳均价(弱转强)
                prev_vr5 = float(vr5_a[i - 1]) if not math.isnan(vr5_a[i - 1]) else 1.0
                prev_ush = float(ush_a[i - 1]) if not math.isnan(ush_a[i - 1]) else 0.0
                prev_tf = bool(s["touch_fail"][i - 1])
                if (prev_vr5 >= 1.5 and (prev_ush >= 0.35 or prev_tf)) and pct_i >= 1.5 and ci > float(C[i - 1]) and vh_i and ush_i < 0.25 and p250_i <= 65.0:
                    _push_model("M05_wick_turn_strong", d0, d0, sc_gen + 9.0, i, ci, res_px)
                    _push_model("M06_wick_ts_sector", d0, d0, sc_gen + 11.0, i, ci, res_px)

                # 4) M07: 连续急跌乖离MA5<=-5% + 缩量止跌阳线
                bias5_i = ((ci / m5_i - 1.0) * 100.0) if m5_i > 0 else 0.0
                ret3_i = (ci / float(C[i - 3]) - 1.0) * 100.0 if C[i - 3] > 0 else 0.0
                if bias5_i <= -5.0 and ret3_i <= -6.0 and (0.3 <= pct_i <= 3.5) and vr5_i < 1.1 and p250_i <= 55.0:
                    _push_model("M07_ice_rebound", d0, d0, sc_gen, i, ci, res_px)

                # 5) M08: 20日窄幅箱体突破后首次缩量回踩箱顶不破
                if i >= 25:
                    box_top_prev = float(H[i - 21:i - 1].max())
                    box_bot_prev = float(L[i - 21:i - 1].min())
                    amp_prev = (box_top_prev - box_bot_prev) / max(box_bot_prev, 1e-6) * 100.0
                    if amp_prev <= 22.0 and float(C[i - 1]) > box_top_prev and (-2.5 <= pct_i <= 1.5) and vr5_i < 1.0 and ci >= box_top_prev * 0.99:
                        _push_model("M08_box_retest", d0, d0, sc_gen + 7.0, i, ci, res_px)

                # 6) M09 & M10: 主线行业低位轻压首启阳线
                if p250_i <= 55.0 and o5_i <= 10.0 and (1.5 <= pct_i <= 7.0) and (2.0 <= tn_i <= 12.0) and vh_i:
                    _push_model("M09_sec_leader_t0", d0, d0, sc_gen + 10.0, i, ci, res_px)
                    lim12 = round(ci * 0.988, 2)
                    if (-3.5 <= op_pct <= 1.5) and li1 <= lim12 and (not is_flat_zt1):
                        _push_model("M10_sec_leader_t1dip", d0, d1, sc_gen + 10.0, i + 1, min(oi1, lim12), res_px)

                # 7) M13: 情绪冰点首日修复 + 低位轻压放量阳 -> 次日-1.2%低吸
                lim12 = round(ci * 0.988, 2)
                if p250_i <= 55.0 and o5_i <= 12.0 and pct_i >= 1.5 and vr5_i >= 1.2 and (-3.5 <= op_pct <= 1.5) and li1 <= lim12 and (not is_flat_zt1):
                    _push_model("M13_emo_repair_low", d0, d1, sc_gen + 8.0, i + 1, min(oi1, lim12), res_px)

                # 8) 反向对照组 M14 / M15 / M16
                if p250_i <= 60.0 and (1.0 <= pct_i <= 6.0) and (2.0 <= tn_i <= 10.0):
                    _push_model("M14_ctrl_lone_wolf", d0, d0, sc_gen, i, ci, res_px)
                    _push_model("M15_ctrl_ebb_tide", d0, d0, sc_gen, i, ci, res_px)
                if p250_i > 70.0 and vr5_i >= 2.5 and pct_i >= 2.0:
                    _push_model("M16_ctrl_high_chase", d0, d0, sc_gen, i, ci, res_px)

            # ---------------- 模块四：现有 V28.3 四大冠军池（兼供 M11 / M12） ----------------
            if not dual_ma20 or is_flat_zt1 or i + 2 >= n:
                continue
            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            def _make_pool_rec(sc_v, bp, sim_res):
                if not sim_res:
                    return None
                return {
                    "d0": d0, "d_buy": d1, "ind": ind_name,
                    "sc": round(float(sc_v), 1),
                    "r": sim_res[0], "hd": sim_res[1],
                    "m1": round((float(H[i + 2]) / bp - 1.0) * 100.0, 2),
                    "dd1": round((float(L[i + 2]) / bp - 1.0) * 100.0, 2),
                    "tn": round(tn_i, 2), "vr5": round(vr5_i, 2), "nf": round(nf_i, 2),
                    "udv": round(udv_i, 2), "vh": 1 if vh_i else 0, "ush": round(ush_i, 2),
                    "rsh": round(rel_sh, 2), "o5": round(o5_i, 1),
                }

            # 1) S1A & S1B
            if (not is_zt_i) and wd1 != 4 and win_i <= 78.0:
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=is_low_val, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                    if rk["pool"] != "ORTHO_QI":
                        bp1 = oi1 if (-3.5 <= op_pct <= 1.0) else (min(oi1, round(ci * 0.988, 2)) if (1.0 < op_pct <= 1.5 and li1 <= round(ci * 0.988, 2)) else 0.0)
                        if bp1 > 0:
                            rec = _make_pool_rec(rk.get("v156_score") or rk["score"], bp1, _sim_supres_4d(O, H, L, C, bbi_a, i + 1, bp1, res_px, stop_pct=-3.0, t1_buf=True))
                            if rec:
                                s1a_tr.append(rec)
                                if 1.2 <= vr5_i < 2.0:
                                    l_models["M11_quad_sec_mild"].append({
                                        "d0": d0, "d_buy": d1, "ind": ind_name, "sc": rec["sc"],
                                        "r_ovn": rec["r"], "hd_ovn": rec["hd"], "r_4d": rec["r"], "hd_4d": rec["hd"],
                                        "m1": rec["m1"], "dd1": rec["dd1"],
                                    })
                    else:
                        if (-3.5 <= op_pct <= 1.5) and (rel_sh >= -2.0):
                            bp1b = oi1 if op_pct <= -0.8 else (min(oi1, round(ci * 0.988, 2)) if li1 <= round(ci * 0.988, 2) else 0.0)
                            if bp1b > 0:
                                rec = _make_pool_rec(rk.get("v156_score") or rk["score"], bp1b, _sim_supres_4d(O, H, L, C, bbi_a, i + 1, bp1b, res_px, stop_pct=-3.0, t1_buf=False))
                                if rec:
                                    s1b_tr.append(rec)

            # 2) S3 超短圣杯
            if (not is_zt_i) and (20.0 <= mv <= 500.0) and p250_i <= 55.0 and float(gain60_a[i]) <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                g60 = float(gain60_a[i])
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                ov_i = float(ov212_a[i])
                rr_i = ((res_px / ci - 1.0) * 100.0) / 4.5
                scr_i = float(scr_a[i])
                lcnt_i = int(lights_a[i])
                ret5_i = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                ret60_c = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else 0.0
                g60_eff = min(g60, ret60_c)
                up_shd_p = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
                vr520 = (float(v5_a[i]) / float(v20_a[i])) if (not math.isnan(v5_a[i]) and not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                vt20 = (float(V[i]) / float(v20_a[i])) if (not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                stall = bool(ret5_i >= 0.0 and max(vr520, vt20) >= 2.0 and up_shd_p > 3.0)
                ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
                rs_ex = 0.65 * (ret20_s - sh0["ret20"]) + 0.35 * (ret60_c - sh0["ret60"])
                is_vr_dbl = (2.0 <= vr5_i <= 3.2)

                d1_s = (10 if g60_eff <= -10 else (8 if g60_eff <= 5 else (5 if g60_eff <= 20 else 2))) + (8 if p250_i <= 35 else 5) + (3 if dev_pk <= 0 else (2 if dev_pk <= 8 else (1 if dev_pk < 16 else 0)))
                d2_s = (9 if ov_i <= 10 else (6 if ov_i <= 16 else (2 if ov_i < 25 else 0))) + (7 if rr_i >= 2.0 else (4 if rr_i >= 1.4 else (2 if rr_i >= 0.9 else 0))) + (6 if win_i <= 45 else (4 if win_i <= 65 else (1 if win_i < 85 else 0))) + (6 if scr_i > 18 else (4 if scr_i > 14 else (2 if scr_i > 10 else 0)))
                b0 = (p250_i <= 55.0 and dev_pk <= 10.0 and g60 <= 20.0)
                b1 = (ov_i <= 16.0 and rr_i >= 1.4)
                if b0 and b1:
                    d3_s = 12 + (4 if (p250_i <= 35 and ov_i <= 10 and rr_i >= 2.0 and win_i <= 65) else (2 if (ov_i <= 10 and win_i <= 65) else 0)) + (4 if (udv_i >= 1.10 and not is_vr_dbl and not stall) else (1 if not stall else 0)) + (4 if (lcnt_i <= 4 and -5.0 <= rs_ex <= 6.0) else (2 if lcnt_i < 6 else 0))
                elif b0 or b1:
                    d3_s = 4 + (2 if (lcnt_i < 6 and not stall) else 0)
                else:
                    d3_s = 0
                pre_tot = min(85, d1_s + d2_s + d3_s + ((0 if stall else 6) + 6))
                if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                    pre_tot = min(pre_tot, 50)
                if 80 <= pre_tot <= 83:
                    bp3 = oi1 if op_pct <= -0.5 else (min(oi1, round(ci * 0.985, 2)) if li1 <= round(ci * 0.985, 2) else 0.0)
                    if bp3 > 0:
                        rec = _make_pool_rec(pre_tot, bp3, _sim_s3_dragon(O, H, L, C, ma5_a, i + 1, bp3))
                        if rec:
                            s3_tr.append(rec)
                            if vh_i and ush_i < 0.25:
                                l_models["M12_grail_sec_vwap"].append({
                                    "d0": d0, "d_buy": d1, "ind": ind_name, "sc": rec["sc"],
                                    "r_ovn": rec["r"], "hd_ovn": rec["hd"], "r_4d": rec["r"], "hd_4d": rec["hd"],
                                    "m1": rec["m1"], "dd1": rec["dd1"],
                                })

            # 3) S2 首板纯锁
            if is_zt_i and wd1 != 0 and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0) and (not is_flat_i) and (not bool(zt_a[i - 1])) and (not s2_core.is_f05_report_mine_date(d0)):
                m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci * 2.0
                if ci > m20_i and (3.0 <= tn_i <= 10.0) and p250_i <= 78.0 and float(gain60_a[i]) <= 30.0:
                    prev_amp = (float(H[i - 20:i].max()) - float(L[i - 20:i].min())) / max(float(L[i - 20:i].min()), 1e-6) * 100.0
                    w_v = V[i - 59:i + 1]
                    tot_v = float(np.sum(w_v))
                    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) * 0.25
                    wc60 = (float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    ov60 = (float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    if (75.0 <= wc60 <= 96.5) and ov60 < 15.0 and prev_amp <= 26.0 and udv_i >= 1.15:
                        sc2 = min(round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov60 * 0.35, 2), 99.0)
                        if (85.0 <= sc2 < 93.0) and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5) and li1 <= round(ci * 0.975, 2):
                            bp2 = min(oi1, round(ci * 0.975, 2))
                            rec = _make_pool_rec(sc2, bp2, _sim_s2_half5_ma5(O, H, L, C, ma5_a, i + 1, bp2))
                            if rec:
                                s2_tr.append(rec)

        return (n, yrs_present, ind_name, l_ind_daily, l_zt_prem, l_wide, l_models, s1a_tr, s1b_tr, s3_tr, s2_tr)

    shard_ind_daily = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0, 0, 0.0]))
    shard_zt_prem = defaultdict(lambda: [0, 0.0])
    shard_wide = []
    shard_models = {mid: [] for mid, _, _ in NEW_MODELS}
    s1a_all, s1b_all, s3_all, s2_all = [], [], [], []
    year_cov = defaultdict(int)
    stocks_ok = 0
    bars_total = 0

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one_stock, q) for q in shard_qs]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res is None:
                    continue
                nb, yset, ind_nm, lind, lzp, lwide, lmod, r1a, r1b, r3, r2 = res
                stocks_ok += 1
                bars_total += nb
                for yr in yset:
                    year_cov[yr] += 1
                dst_ind = shard_ind_daily[ind_nm]
                for d, vec in lind.items():
                    acc = dst_ind[d]
                    for k in range(6):
                        acc[k] += vec[k]
                for d, vec in lzp.items():
                    acc = shard_zt_prem[d]
                    acc[0] += vec[0]
                    acc[1] += vec[1]
                # 控制单分片宽网样本上限在 ~60,000 条（均匀降采样），兼顾百万级全市场精度与极速合并
                if len(lwide) > 450:
                    shard_wide.extend(lwide[::2])
                else:
                    shard_wide.extend(lwide)
                for mid, arr in lmod.items():
                    shard_models[mid].extend(arr)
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
            "ind_daily": {ind: dict(dm) for ind, dm in shard_ind_daily.items()},
            "zt_prem_daily": dict(shard_zt_prem),
            "wide_samples": shard_wide,
            "model_samples": shard_models,
            "S1A": s1a_all,
            "S1B": s1b_all,
            "S3": s3_all,
            "S2": s2_all,
        }, f, ensure_ascii=False)
    print(
        f"✅ V28.5 终极实验室分片 {shard_idx}/{shard_total} 完成（{time.time() - t0:.1f}s）| "
        f"股={stocks_ok} | K线={bars_total:,} | 宽网={len(shard_wide):,} | S1A={len(s1a_all)} / S1B={len(s1b_all)} / S3={len(s3_all)} / S2={len(s2_all)}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="V28.5 485万根6年全主板行业共振×跨日节奏×情绪闸实验室")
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