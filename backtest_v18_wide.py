#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V28.8 全主板「东财今日+5日主力资金流优劣实测 × 盘中4大时段(09:35/10:30/13:30/14:45)买卖对决」实验室
================================================================================
【29人委员会 · 3号微结构 × 12/13号反过拟合 × 15号多源容灾 × 17号资金曲线 × 19号无未来打假】
严格贯彻「先拿全主板真实数据跑透好处与坏处 → 再决定怎么写入实盘与 strategy_rules.json」铁律！

本实验一次性解决两大核心实战问题（仅沪深主板60/00 · 剔ST/亏损 · 双边实扣 0.25% 成本 · 严格因果）：
1) 【模块一 · 东财官方真实主力资金流（今日 + 5日 + 超大单/大单）全主板近120交易日实测】
   - 直接抓取东财 `fflow/daykline/get` 官方历史日级主力/超大单/大单/中单/小单净流入与净占比（零估算！）
   - 实测 A：5日主力 × 今日主力 四象限（连买潜伏“辉煌科技型” vs 高潮追涨 vs 首日点火 vs 借高派发 vs 持续出逃）
   - 实测 B：今日主力净比 6 档阶梯（<-5% ~ >=10%），抓出“主力净比越大越好”还是“过大反成对倒闷杀坑”
   - 实测 C：叠加咱们现有低位轻压底盘，对比「不用东财」vs「当选股硬门槛」vs「仅用来一票否决重度出逃」，量化真实好处与坏处！
2) 【模块二 · 盘中 4 大时段（09:35 / 10:30 / 13:30 / 14:45）实战买卖对决】
   - 直接抓取全主板免费 5日 1分钟真实分时数据（东财 trends2 + 腾讯 5日分时双源容灾）
   - 精确回放同一批主板股在 09:35 / 10:30 / 13:30 / 14:45 四个盘中时刻：
     * 买点对决：站稳分时均价+活跃换手 vs 没量死水 vs 追高透支，比较当日收盘与次日隔夜/次日冲高表现
     * 卖点对决：早盘冲高>=4.5%回落破均价提前吃肉跑 vs 午盘破均价止盈 vs 死拿到尾盘14:55结算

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
KLINE_DAYS = 260

EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]
EM_LIVE_HOSTS = [
    "https://push2.eastmoney.com",
    "https://82.push2.eastmoney.com",
]

# ---------- 模块一：东财今日+5日主力资金实验分组 ----------
QUAD_BUCKETS = [
    ("Q0_BASE_ALL",       "【基准】不加东财主力过滤(全主板可交易低位非涨停底盘)"),
    ("Q1_BOTH_STRONG",    "【双强共振】5日主力净买(>0) ＋ 今日主力净比>=+5%"),
    ("Q1B_STEALTH_ACCUM", "【辉煌科技型·压盘暗吸】5日净买 ＋ 今日净比>=+5% ＋ 今日涨幅-1%~+3.5%"),
    ("Q1C_CHASE_HIGH",    "【反面·高潮追涨】5日净买 ＋ 今日净比>=+5% ＋ 今日已大涨>=+5.5%"),
    ("Q2_FIRST_IGNITE",   "【首日点火】5日主力<=0 ＋ 今日首日主力净比>=+5%"),
    ("Q3_HIGH_DUMP",      "【反面·借高派发】5日主力>0 ＋ 今日主力翻绿流出(净比<=-3%)"),
    ("Q4_BOTH_OUT",       "【反面·持续出逃】5日主力<0 ＋ 今日主力净比<=-3%"),
]

PCT_BINS = [
    ("P1_LT_M5",    "今日主力净比 < -5%（重度流出）"),
    ("P2_M5_0",     "今日主力净比 -5% ~ 0%（轻度流出）"),
    ("P3_0_3",      "今日主力净比  0% ~ +3%（温和净买）"),
    ("P4_3_6",      "今日主力净比 +3% ~ +6%（中强净买）"),
    ("P5_6_10",     "今日主力净比 +6% ~ +10%（强势抢筹）"),
    ("P6_GE_10",    "今日主力净比 >= +10%（极强爆买/防对倒）"),
]

OVERLAY_TESTS = [
    ("OV0_RAW_SIGNAL",     "【原味底盘】低位轻压+温和启动(pos250<=60%, 涨0.5%~7%, 不看东财)"),
    ("OV1_VETO_DUMP",      "【仅作排雷】原味底盘 + 仅剔除今日主力净比<=-5%(防出逃)"),
    ("OV2_TODAY_POS3",     "【加今日门槛】原味底盘 + 要求今日主力净比>=+3%"),
    ("OV3_5D_AND_TODAY",   "【加5日+今日】原味底盘 + 5日主力>0 且 今日主力净比>=+3%"),
    ("OV4_STEALTH_SWEET",  "【压盘吸筹版】原味底盘 + 5日主力>0 且 今日净比>=+5% 且 涨幅<=+3.5%"),
    ("OV5_SUPER_LEAD",     "【超大单主导】原味底盘 + 超大单净比>大单净比 且 主力净比>=+5%"),
    ("OV6_OVERHEAT_TRAP",  "【反面·放巨量高换】原味底盘 + 主力净比>=+5% 但 换手>=12%"),
]

EXIT_MODES = [
    ("E1_OVN",      "1日隔夜(-3.5%损)"),
    ("E2_FAST45",   "2日+4.5%快刀(-3%损)"),
    ("E3_HALF5",    "+5%卖半余顺5日线"),
]

# ---------- 模块二：盘中 4 大时段（09:35 / 10:30 / 13:30 / 14:45）实测分组 ----------
SLOT_BUY_BUCKETS = [
    ("S0935_STRONG",  "09:35 早盘强承接（站稳均价 + 涨幅-1.5%~+3.5% + 前5分换手活跃>=0.35%）"),
    ("S0935_DEAD",    "09:35 【反面】早盘死水（前5分换手<0.15%，人气冷清）"),
    ("S0935_CHASE",   "09:35 【反面】早盘急拉追高（涨幅>=+4.5%）"),
    ("S1030_PULL_OK", "10:30 上午回踩稳均价（站稳均价 + 涨幅-1%~+4% + 未破开盘低点）"),
    ("S1030_BREAK",   "10:30 【反面】上午破均价走弱（跌破分时均价>0.8%）"),
    ("S1330_HOLD",    "13:30 午盘开盘稳盘承接（站稳均价 + 涨幅0%~+4.5%）"),
    ("S1330_WEAK",    "13:30 【反面】午盘弱势阴跌（在均价下方且转绿）"),
    ("S1445_TAIL_OK", "14:45 尾盘确认强势（站稳均价 + 收近高点 + 涨幅+0.5%~+5.5%）"),
    ("S1445_TAIL_UP", "14:45 【反面】尾盘冲高回落（距日内高点回撤>=2.5%）"),
]

SLOT_SELL_BUCKETS = [
    ("SELL_HOLD_CLOSE",    "【对照】早盘持仓拿到尾盘14:55收盘卖"),
    ("SELL_EARLY_TP45",    "【超短吃肉跑】盘中冲>=+4.5%且回落破均价/回撤1.2%立刻落袋，否则尾盘卖"),
    ("SELL_BREAK_VWAP_AM", "【上午破均价防守】10:30后有效跌破分时均价(>0.8%)提前离场，否则尾盘卖"),
]

# 累加器：[0:n, 1:wins, 2:sum_ret, 3:sum_gp, 4:sum_gl, 5:hit45, 6:deep_loss, 7:sum_t1_hi]
ACC_LEN = 8


def _new_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0, 0, 0.0]


def _acc_add(acc, ret_v, hi_v=0.0):
    acc[0] += 1
    if ret_v > 0.0:
        acc[1] += 1
        acc[3] += ret_v
    elif ret_v < 0.0:
        acc[4] += abs(ret_v)
    acc[2] += ret_v
    if hi_v >= 4.5 or ret_v >= 4.5:
        acc[5] += 1
    if ret_v <= -4.0:
        acc[6] += 1
    acc[7] += hi_v


def _acc_merge(dst, src):
    for k in range(ACC_LEN):
        dst[k] += src[k]


def _acc_mt(acc):
    n = int(acc[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "hit45": 0.0, "deep": 0.0, "hi": 0.0}
    gp, gl = float(acc[3]), float(acc[4])
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(acc[1] / n * 100.0, 1),
        "avg": round(acc[2] / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "hit45": round(acc[5] / n * 100.0, 1),
        "deep": round(acc[6] / n * 100.0, 1),
        "hi": round(acc[7] / n, 2),
    }


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _is_zt(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _sim_exits(O, H, L, C, ma5_a, buy_idx, buy_px):
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return None
    # 1) 1日隔夜(-3.5%硬损)
    s1 = buy_px * 0.965
    j1 = buy_idx + 1
    oj1, hj1, lj1, cj1 = float(O[j1]), float(H[j1]), float(L[j1]), float(C[j1])
    if oj1 <= s1:
        r1 = _net_pct(oj1, buy_px)
    elif lj1 <= s1:
        r1 = _net_pct(s1, buy_px)
    else:
        r1 = _net_pct(cj1, buy_px)

    # 2) 2日+4.5%快刀(-3.0%损)
    s2 = buy_px * 0.970
    tp45 = buy_px * 1.045
    last2 = min(buy_idx + 2, n - 1)
    r2 = _net_pct(float(C[last2]), buy_px)
    for j in range(buy_idx + 1, last2 + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        if oj <= s2:
            r2 = _net_pct(oj, buy_px)
            break
        if lj <= s2:
            r2 = _net_pct(s2, buy_px)
            break
        if hj >= tp45:
            r2 = _net_pct(max(oj, tp45), buy_px)
            break
        if j == last2:
            r2 = _net_pct(cj, buy_px)

    # 3) +5%卖半保本余半顺5日线(最长10日)
    h5 = buy_px * 1.050
    be = buy_px * 1.003
    half_r = None
    last10 = min(buy_idx + 10, n - 1)
    r3 = _net_pct(float(C[last10]), buy_px)
    for j in range(buy_idx + 1, last10 + 1):
        oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
        hd = j - buy_idx
        cur_s = be if half_r is not None else s1
        if oj <= cur_s:
            rem = _net_pct(oj, buy_px)
            r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
            break
        if lj <= cur_s:
            rem = _net_pct(cur_s, buy_px)
            r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
            break
        if half_r is None and hj >= h5:
            half_r = _net_pct(max(oj, h5), buy_px)
        m5 = float(ma5_a[j]) if (j < len(ma5_a) and not math.isnan(ma5_a[j])) else 0.0
        zt_now = _is_zt(cj, hj, float(C[j - 1]))
        if (half_r is None and hd >= 3 and not zt_now) or (half_r is not None and m5 > 0 and cj < m5 and not zt_now) or j == last10:
            rem = _net_pct(cj, buy_px)
            r3 = round(0.5 * half_r + 0.5 * rem, 2) if half_r is not None else rem
            break

    hi_t1 = round((hj1 / buy_px - 1.0) * 100.0, 2)
    return {"E1_OVN": r1, "E2_FAST45": r2, "E3_HALF5": r3, "hi_t1": hi_t1}


def _fetch_em_daily_fflow(sess, code, timeout=5):
    """抓取东财官方近~120交易日真实主力资金流（主力/小单/中单/大单/超大单 净流入元与净占比%）"""
    secid = f"{'1' if str(code).startswith(('6', '9')) else '0'}.{code}"
    params = {
        "lmt": 0, "klt": 101,
        "fields1": "f1,f2,f3,f7",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63",
        "secid": secid,
    }
    hosts = EM_HIS_HOSTS[:]
    random.shuffle(hosts)
    for host in hosts[:2]:
        try:
            r = sess.get(f"{host}/api/qt/stock/fflow/daykline/get", params=params, timeout=timeout)
            if r.status_code != 200:
                continue
            kl = ((r.json() or {}).get("data") or {}).get("klines") or []
            if not kl:
                continue
            out = {}
            for line in kl:
                ps = str(line).split(",")
                if len(ps) < 12:
                    continue
                d_str = ps[0][:10]
                try:
                    out[d_str] = {
                        "main_y": float(ps[1]),
                        "small_y": float(ps[2]),
                        "mid_y": float(ps[3]),
                        "large_y": float(ps[4]),
                        "super_y": float(ps[5]),
                        "main_pct": float(ps[6]),
                        "small_pct": float(ps[7]),
                        "mid_pct": float(ps[8]),
                        "large_pct": float(ps[9]),
                        "super_pct": float(ps[10]),
                    }
                except Exception:
                    continue
            if out:
                return out
        except Exception:
            continue
    return {}


def _fetch_5d_1min_bars(sess, sym, code, timeout=5):
    """
    双源抓取近5个交易日1分钟真实分时：
    优先腾讯 web.ifzq.gtimg.cn/appstock/app/day/query（海外GitHub节点极稳），备选东财 trends2。
    返回: { "YYYY-MM-DD": [ (hm_str, px, cum_vol_hand, vwap_px), ... ] }
    """
    days_map = {}
    # 1) 腾讯5日1分钟（单次返回5天完整240点分时：时间 价格 累计成交量(手) 累计成交额(元)）
    try:
        url = f"https://web.ifzq.gtimg.cn/appstock/app/day/query?code={sym}"
        r = sess.get(url, timeout=timeout)
        if r.status_code == 200:
            js = r.json() or {}
            node = ((js.get("data") or {}).get(sym) or {}).get("data") or []
            for day_obj in node:
                raw_d = str(day_obj.get("date") or "")
                if len(raw_d) != 8:
                    continue
                d_str = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}"
                pts = []
                prev_c = float(day_obj.get("prec") or 0.0)
                for row_s in (day_obj.get("data") or []):
                    sp = str(row_s).split()
                    if len(sp) < 3:
                        continue
                    hm = f"{sp[0][:2]}:{sp[0][2:4]}"
                    px = float(sp[1])
                    cvol = float(sp[2])
                    camt = float(sp[3]) if len(sp) >= 4 else 0.0
                    vwap = (camt / (cvol * 100.0)) if (camt > 0 and cvol > 0) else px
                    pts.append((hm, px, cvol, vwap, prev_c))
                if len(pts) >= 180:
                    days_map[d_str] = pts
    except Exception:
        pass

    if days_map:
        return days_map

    # 2) 东财 trends2 兜底
    secid = f"{'1' if str(code).startswith(('6', '9')) else '0'}.{code}"
    for host in EM_LIVE_HOSTS[:1]:
        try:
            r = sess.get(
                f"{host}/api/qt/stock/trends2/get",
                params={
                    "fields1": "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13",
                    "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
                    "secid": secid, "ndays": 5, "iscr": 0,
                },
                timeout=timeout,
            )
            if r.status_code != 200:
                continue
            data = (r.json() or {}).get("data") or {}
            trends = data.get("trends") or []
            by_d = defaultdict(list)
            for line in trends:
                sp = str(line).split(",")
                if len(sp) < 8:
                    continue
                dt_full = sp[0]
                d_str, hm = dt_full[:10], dt_full[11:16]
                px = float(sp[2])
                vol_bar = float(sp[5])
                vwap = float(sp[7])
                by_d[d_str].append((hm, px, vol_bar, vwap))
            for d_str, arr in by_d.items():
                if len(arr) < 180:
                    continue
                cvol = 0.0
                pts = []
                for hm, px, vb, vw in arr:
                    cvol += vb
                    pts.append((hm, px, cvol, vw if vw > 0 else px, 0.0))
                days_map[d_str] = pts
        except Exception:
            continue
    return days_map


def _probe_em_fflow(sess):
    for host in EM_HIS_HOSTS:
        try:
            r = sess.get(
                f"{host}/api/qt/stock/fflow/daykline/get",
                params={"lmt": 5, "klt": 101, "fields1": "f1,f2", "fields2": "f51,f52,f57", "secid": "0.002296"},
                timeout=4,
            )
            kl = ((r.json() or {}).get("data") or {}).get("klines") or []
            if kl:
                return True, host, len(kl)
        except Exception:
            continue
    return False, "", 0


def run_shard(shard_idx: int, shard_total: int, workers: int = 16, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()
    sess_probe = v98.get_session()
    em_ok, em_host, _ = _probe_em_fflow(sess_probe)
    print(f"V28.8 分片 {shard_idx}/{shard_total} 启动 | 东财主力流探活={'畅通(' + em_host + ')' if em_ok else '受限(仅跑腾讯分时)'}", flush=True)

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    v98.preload_peer_benchmarks(days=KLINE_DAYS)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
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
        if q.get("is_loss"):
            continue
        valid_qs.append(q)

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]

    quad_acc = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in QUAD_BUCKETS}
    pct_acc = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in PCT_BINS}
    ov_acc = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in OVERLAY_TESTS}
    slot_buy_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in SLOT_BUY_BUCKETS}
    slot_sell_acc = {k: _new_acc() for k, _ in SLOT_SELL_BUCKETS}

    stats = {"stocks_ok": 0, "em_flow_stocks": 0, "em_flow_days": 0, "min5_stocks": 0, "min5_days": 0}

    def _eval_one(q):
        c = str(q["code"]).strip()
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap_shares = float(q.get("capital") or 0.0)  # 流通股本(万股)
        if mv < 15.0 or mv > 800.0:
            return None
        sess = v98.get_session()
        df, _, has_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 80:
            return None
        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=float(q.get("capital") or 1.0), is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_amt, chip_lookback=240,
        )
        n = s["n"]
        O, H, L, C, A = s["O"], s["H"], s["L"], s["C"], s["A"]
        dates = s["dates"]
        pct_a, zt_a, turn_a, pos250_a, ma5_a = s["pct"], s["zt"], s["turn"], s["pos_250"], s["ma5"]
        date_to_idx = {d: idx for idx, d in enumerate(dates)}

        l_quad = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in QUAD_BUCKETS}
        l_pct = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in PCT_BINS}
        l_ov = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in OVERLAY_TESTS}
        l_sbuy = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in SLOT_BUY_BUCKETS}
        l_ssell = {k: _new_acc() for k, _ in SLOT_SELL_BUCKETS}
        em_days = 0
        min5_days = 0

        # -------- 模块一：东财官方今日+5日主力资金流实测 --------
        ff = _fetch_em_daily_fflow(sess, c) if em_ok else {}
        if len(ff) >= 15:
            em_days = len(ff)
            ff_dates = sorted(ff.keys())
            for k_idx in range(4, len(ff_dates)):
                d0 = ff_dates[k_idx]
                i = date_to_idx.get(d0)
                if i is None or i < 30 or i + 2 >= n:
                    continue
                ci = float(C[i])
                if ci < 2.2 or bool(zt_a[i]) or float(A[i]) / 10000.0 < 3000.0:
                    continue
                oi1 = float(O[i + 1])
                if oi1 <= 0:
                    continue
                op_pct = (oi1 / ci - 1.0) * 100.0
                if not (-3.5 <= op_pct <= 2.5):
                    continue
                sims = _sim_exits(O, H, L, C, ma5_a, i + 1, oi1)
                if not sims:
                    continue

                f0 = ff[d0]
                m_pct = f0["main_pct"]
                sup_pct = f0["super_pct"]
                lrg_pct = f0["large_pct"]
                m5_y = sum(ff[ff_dates[j]]["main_y"] for j in range(k_idx - 4, k_idx + 1))
                chg_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
                p250_i = float(pos250_a[i]) if not math.isnan(pos250_a[i]) else 50.0
                tn_i = float(turn_a[i]) if not math.isnan(turn_a[i]) else 3.0

                # 实验A：四象限
                q_hits = ["Q0_BASE_ALL"]
                if m5_y > 0 and m_pct >= 5.0:
                    q_hits.append("Q1_BOTH_STRONG")
                    if -1.0 <= chg_i <= 3.5:
                        q_hits.append("Q1B_STEALTH_ACCUM")
                    elif chg_i >= 5.5:
                        q_hits.append("Q1C_CHASE_HIGH")
                elif m5_y <= 0 and m_pct >= 5.0:
                    q_hits.append("Q2_FIRST_IGNITE")
                elif m5_y > 0 and m_pct <= -3.0:
                    q_hits.append("Q3_HIGH_DUMP")
                elif m5_y < 0 and m_pct <= -3.0:
                    q_hits.append("Q4_BOTH_OUT")

                for qk in q_hits:
                    for ek, _ in EXIT_MODES:
                        _acc_add(l_quad[qk][ek], sims[ek], sims["hi_t1"])

                # 实验B：净比6档
                if m_pct < -5.0:
                    pk = "P1_LT_M5"
                elif m_pct < 0.0:
                    pk = "P2_M5_0"
                elif m_pct < 3.0:
                    pk = "P3_0_3"
                elif m_pct < 6.0:
                    pk = "P4_3_6"
                elif m_pct < 10.0:
                    pk = "P5_6_10"
                else:
                    pk = "P6_GE_10"
                for ek, _ in EXIT_MODES:
                    _acc_add(l_pct[pk][ek], sims[ek], sims["hi_t1"])

                # 实验C：叠加咱们现有低位轻压底盘
                if p250_i <= 60.0 and 0.5 <= chg_i <= 7.0:
                    ov_hits = ["OV0_RAW_SIGNAL"]
                    if m_pct > -5.0:
                        ov_hits.append("OV1_VETO_DUMP")
                    if m_pct >= 3.0:
                        ov_hits.append("OV2_TODAY_POS3")
                    if m5_y > 0 and m_pct >= 3.0:
                        ov_hits.append("OV3_5D_AND_TODAY")
                    if m5_y > 0 and m_pct >= 5.0 and chg_i <= 3.5:
                        ov_hits.append("OV4_STEALTH_SWEET")
                    if m_pct >= 5.0 and sup_pct > lrg_pct:
                        ov_hits.append("OV5_SUPER_LEAD")
                    if m_pct >= 5.0 and tn_i >= 12.0:
                        ov_hits.append("OV6_OVERHEAT_TRAP")
                    for ok in ov_hits:
                        for ek, _ in EXIT_MODES:
                            _acc_add(l_ov[ok][ek], sims[ek], sims["hi_t1"])

        # -------- 模块二：5日1分钟真实盘中4大时段买卖回放 --------
        min_map = _fetch_5d_1min_bars(sess, sym, c)
        if min_map:
            min5_days = len(min_map)
            for d_str, pts in min_map.items():
                i = date_to_idx.get(d_str)
                if i is None or i < 2 or i + 1 >= n:
                    continue
                prev_c = float(C[i - 1])
                if prev_c <= 0:
                    continue
                day_c = float(C[i])
                next_c = float(C[i + 1])
                next_h = float(H[i + 1])
                next_l = float(L[i + 1])
                next_o = float(O[i + 1])

                pt_by_hm = {p[0]: p for p in pts}
                def _get_slot(target_hm):
                    if target_hm in pt_by_hm:
                        return pt_by_hm[target_hm]
                    # 找最接近的前一点
                    best = None
                    for p in pts:
                        if p[0] <= target_hm:
                            best = p
                    return best

                p0935 = _get_slot("09:35")
                p1030 = _get_slot("10:30")
                p1330 = _get_slot("13:30")
                p1445 = _get_slot("14:45")

                def _record_buy(bk, buy_px):
                    if buy_px <= 0:
                        return
                    # 当日浮盈(收盘) & 次日隔夜净盈(-3.5%硬损)
                    r_day = round((day_c / buy_px - 1.0) * 100.0, 2)
                    stp = buy_px * 0.965
                    if next_o <= stp:
                        r_ovn = _net_pct(next_o, buy_px)
                    elif next_l <= stp:
                        r_ovn = _net_pct(stp, buy_px)
                    else:
                        r_ovn = _net_pct(next_c, buy_px)
                    hi_n = round((next_h / buy_px - 1.0) * 100.0, 2)
                    _acc_add(l_sbuy[bk]["day"], r_day, r_day)
                    _acc_add(l_sbuy[bk]["ovn"], r_ovn, hi_n)

                # 1) 09:35 时段
                if p0935:
                    _, px35, cvol35, vw35, _ = p0935
                    chg35 = (px35 / prev_c - 1.0) * 100.0
                    # 前5分钟换手率(%) = 累计成交量(手)*100 / (流通股本万股*10000) * 100 = cvol35 / cap_shares
                    t35 = (cvol35 / cap_shares) if cap_shares > 0 else 0.0
                    if px35 >= vw35 * 0.998 and -1.5 <= chg35 <= 3.5 and t35 >= 0.35:
                        _record_buy("S0935_STRONG", px35)
                    elif 0 < t35 < 0.15 and -2.0 <= chg35 <= 3.5:
                        _record_buy("S0935_DEAD", px35)
                    elif chg35 >= 4.5 and chg35 < 9.6:
                        _record_buy("S0935_CHASE", px35)

                # 2) 10:30 时段
                if p1030:
                    _, px1030, _, vw1030, _ = p1030
                    chg1030 = (px1030 / prev_c - 1.0) * 100.0
                    op_day = float(O[i])
                    if px1030 >= vw1030 * 0.998 and -1.0 <= chg1030 <= 4.0 and px1030 >= op_day * 0.995:
                        _record_buy("S1030_PULL_OK", px1030)
                    elif px1030 < vw1030 * 0.992:
                        _record_buy("S1030_BREAK", px1030)

                # 3) 13:30 时段
                if p1330:
                    _, px1330, _, vw1330, _ = p1330
                    chg1330 = (px1330 / prev_c - 1.0) * 100.0
                    if px1330 >= vw1330 * 0.998 and 0.0 <= chg1330 <= 4.5:
                        _record_buy("S1330_HOLD", px1330)
                    elif px1330 < vw1330 * 0.995 and chg1330 < 0.0:
                        _record_buy("S1330_WEAK", px1330)

                # 4) 14:45 尾盘时段
                if p1445:
                    _, px1445, _, vw1445, _ = p1445
                    chg1445 = (px1445 / prev_c - 1.0) * 100.0
                    day_hi_until = max(p[1] for p in pts if p[0] <= "14:45")
                    dd_from_hi = ((day_hi_until - px1445) / day_hi_until * 100.0) if day_hi_until > 0 else 0.0
                    if px1445 >= vw1445 * 0.998 and 0.5 <= chg1445 <= 5.5 and dd_from_hi <= 1.2:
                        _record_buy("S1445_TAIL_OK", px1445)
                    elif dd_from_hi >= 2.5 and chg1445 > 0.0:
                        _record_buy("S1445_TAIL_UP", px1445)

                # 5) 盘中卖点对决（针对昨日收阳启动股，假设昨日收盘持有至今日，比三种盘中卖法）
                prev_chg = float(pct_a[i - 1]) if not math.isnan(pct_a[i - 1]) else 0.0
                if 1.0 <= prev_chg <= 6.5:
                    cost_px = prev_c
                    r_close = _net_pct(day_c, cost_px)
                    _acc_add(l_ssell["SELL_HOLD_CLOSE"], r_close, round((float(H[i]) / cost_px - 1.0) * 100.0, 2))

                    # 盘中冲>=+4.5%后回落破均价或自高点回撤1.2%立刻落袋
                    peak_px = cost_px
                    armed_tp = False
                    sell_tp_px = day_c
                    sell_vwap_px = day_c
                    vwap_sold = False
                    for hm, px_m, _, vw_m, _ in pts:
                        if px_m > peak_px:
                            peak_px = px_m
                        if (peak_px / cost_px - 1.0) * 100.0 >= 4.5:
                            armed_tp = True
                        if armed_tp and (px_m < vw_m * 0.998 or px_m <= peak_px * 0.988):
                            sell_tp_px = px_m
                            break
                    for hm, px_m, _, vw_m, _ in pts:
                        if hm >= "10:30" and (not vwap_sold) and px_m < vw_m * 0.992:
                            sell_vwap_px = px_m
                            vwap_sold = True
                            break
                    _acc_add(l_ssell["SELL_EARLY_TP45"], _net_pct(sell_tp_px, cost_px), round((peak_px / cost_px - 1.0) * 100.0, 2))
                    _acc_add(l_ssell["SELL_BREAK_VWAP_AM"], _net_pct(sell_vwap_px, cost_px), round((peak_px / cost_px - 1.0) * 100.0, 2))

        return em_days, min5_days, l_quad, l_pct, l_ov, l_sbuy, l_ssell

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        for fut in as_completed([ex.submit(_eval_one, q) for q in shard_qs]):
            try:
                res = fut.result()
                if res is None:
                    continue
                em_d, m5_d, lq, lp, lo, lsb, lss = res
                stats["stocks_ok"] += 1
                if em_d > 0:
                    stats["em_flow_stocks"] += 1
                    stats["em_flow_days"] += em_d
                if m5_d > 0:
                    stats["min5_stocks"] += 1
                    stats["min5_days"] += m5_d
                for k in lq:
                    for ek in lq[k]:
                        _acc_merge(quad_acc[k][ek], lq[k][ek])
                for k in lp:
                    for ek in lp[k]:
                        _acc_merge(pct_acc[k][ek], lp[k][ek])
                for k in lo:
                    for ek in lo[k]:
                        _acc_merge(ov_acc[k][ek], lo[k][ek])
                for k in lsb:
                    _acc_merge(slot_buy_acc[k]["day"], lsb[k]["day"])
                    _acc_merge(slot_buy_acc[k]["ovn"], lsb[k]["ovn"])
                for k in lss:
                    _acc_merge(slot_sell_acc[k], lss[k])
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    with open(os.path.join(SHARD_DIR, f"shard_{shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stats": stats,
            "quad_acc": quad_acc,
            "pct_acc": pct_acc,
            "ov_acc": ov_acc,
            "slot_buy_acc": slot_buy_acc,
            "slot_sell_acc": slot_sell_acc,
        }, f, ensure_ascii=False)
    print(
        f"✅ V28.8 分片 {shard_idx}/{shard_total} 完成({time.time()-t0:.1f}s) | 有效股={stats['stocks_ok']} | "
        f"东财主力流股={stats['em_flow_stocks']} | 5日分时股={stats['min5_stocks']}",
        flush=True,
    )


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    tot_stats = defaultdict(int)
    quad_acc = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in QUAD_BUCKETS}
    pct_acc = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in PCT_BINS}
    ov_acc = {k: {ek: _new_acc() for ek, _ in EXIT_MODES} for k, _ in OVERLAY_TESTS}
    slot_buy_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in SLOT_BUY_BUCKETS}
    slot_sell_acc = {k: _new_acc() for k, _ in SLOT_SELL_BUCKETS}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            for sk, sv in (obj.get("stats") or {}).items():
                tot_stats[sk] += int(sv or 0)
            for k, mp in (obj.get("quad_acc") or {}).items():
                if k in quad_acc:
                    for ek, arr in mp.items():
                        if ek in quad_acc[k]:
                            _acc_merge(quad_acc[k][ek], arr)
            for k, mp in (obj.get("pct_acc") or {}).items():
                if k in pct_acc:
                    for ek, arr in mp.items():
                        if ek in pct_acc[k]:
                            _acc_merge(pct_acc[k][ek], arr)
            for k, mp in (obj.get("ov_acc") or {}).items():
                if k in ov_acc:
                    for ek, arr in mp.items():
                        if ek in ov_acc[k]:
                            _acc_merge(ov_acc[k][ek], arr)
            for k, mp in (obj.get("slot_buy_acc") or {}).items():
                if k in slot_buy_acc:
                    _acc_merge(slot_buy_acc[k]["day"], mp.get("day") or _new_acc())
                    _acc_merge(slot_buy_acc[k]["ovn"], mp.get("ovn") or _new_acc())
            for k, arr in (obj.get("slot_sell_acc") or {}).items():
                if k in slot_sell_acc:
                    _acc_merge(slot_sell_acc[k], arr)
        except Exception:
            pass

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    lines = [
        "=" * 118,
        "V28.8 全主板「东财今日+5日主力资金流优劣实测 × 盘中4大时段(09:35/10:30/13:30/14:45)买卖对决」战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 有效主板股：{tot_stats['stocks_ok']} 只 | 双边实扣 {ROUND_TRIP_COST_PCT}%",
        f"东财官方日级主力流覆盖：{tot_stats['em_flow_stocks']} 股 / {tot_stats['em_flow_days']:,} 股·日 | 5日1分钟分时覆盖：{tot_stats['min5_stocks']} 股 / {tot_stats['min5_days']:,} 股·日",
        "=" * 118,
    ]

    if tot_stats["em_flow_stocks"] == 0:
        lines.append("⚠️ 注：本次 GitHub 海外节点直连东财历史资金流接口受限（0股），模块一为空，模块二已用腾讯5日1分钟真实分时完成全主板实测。")

    def _append_em_section(title, items, acc_dict, base_key=None):
        lines.append("\n" + "#" * 118)
        lines.append(title)
        lines.append("#" * 118)
        lines.append(f"{'分组代码':<18} | {'样本数':>7} | {'隔夜胜率':>7} | {'隔夜均盈':>7} | {'隔夜PF':>6} | {'2日快刀胜':>8} | {'2日快刀均':>8} | {'卖半骑龙均':>9} | {'次日冲>=4.5%':>10} | 说明")
        lines.append("-" * 118)
        base_m2 = _acc_mt(acc_dict[base_key]["E2_FAST45"]) if (base_key and base_key in acc_dict) else None
        for k, desc in items:
            m1 = _acc_mt(acc_dict[k]["E1_OVN"])
            m2 = _acc_mt(acc_dict[k]["E2_FAST45"])
            m3 = _acc_mt(acc_dict[k]["E3_HALF5"])
            delta_s = ""
            if base_m2 and base_m2["n"] > 0 and k != base_key and m2["n"] > 0:
                d_avg = m2["avg"] - base_m2["avg"]
                delta_s = f" [Δ快刀{d_avg:+.2f}%]"
            lines.append(
                f"{k:<18} | {m1['n']:>7,} | {m1['win']:>6.1f}% | {m1['avg']:>+6.2f}% | {m1['pf']:>6.2f} | "
                f"{m2['win']:>7.1f}% | {m2['avg']:>+7.2f}% | {m3['avg']:>+8.2f}% | {m1['hit45']:>9.1f}% | {desc}{delta_s}"
            )

    _append_em_section("【模块一 A · 5日主力 × 今日主力 四象限生死对决】（看持续吸筹 vs 追高派发）", QUAD_BUCKETS, quad_acc, "Q0_BASE_ALL")
    _append_em_section("【模块一 B · 今日主力净比 6 档全光谱】（验“净比越大越好”还是“过大反被对倒闷杀”）", PCT_BINS, pct_acc, None)
    _append_em_section("【模块一 C · 叠加现有低位轻压底盘：选股门槛 vs 仅做防雷排毒】", OVERLAY_TESTS, ov_acc, "OV0_RAW_SIGNAL")

    lines.append("\n" + "#" * 118)
    lines.append("【模块二 A · 盘中 4 大时段（09:35 / 10:30 / 13:30 / 14:45）实战买点对决（全主板5日1分钟真实分时）】")
    lines.append("#" * 118)
    lines.append(f"{'时段策略':<15} | {'样本数':>6} | {'当日收盘均':>9} | {'次日隔夜胜':>9} | {'次日隔夜均':>9} | {'隔夜PF':>6} | {'次日冲>=4.5%':>10} | {'深亏<=-4%':>8} | 规则")
    lines.append("-" * 118)
    for k, desc in SLOT_BUY_BUCKETS:
        md = _acc_mt(slot_buy_acc[k]["day"])
        mo = _acc_mt(slot_buy_acc[k]["ovn"])
        lines.append(
            f"{k:<15} | {mo['n']:>6,} | {md['avg']:>+8.2f}% | {mo['win']:>8.1f}% | {mo['avg']:>+8.2f}% | "
            f"{mo['pf']:>6.2f} | {mo['hit45']:>9.1f}% | {mo['deep']:>7.1f}% | {desc}"
        )

    lines.append("\n" + "#" * 118)
    lines.append("【模块二 B · 盘中卖点对决（早盘冲高回落提前吃肉 vs 上午破均价防守 vs 死拿到尾盘）】")
    lines.append("#" * 118)
    lines.append(f"{'卖出策略':<20} | {'样本数':>6} | {'胜率':>7} | {'实得均盈':>8} | {'PF':>6} | {'深亏<=-4%':>8} | {'日内均冲高':>9} | 说明")
    lines.append("-" * 118)
    for k, desc in SLOT_SELL_BUCKETS:
        ms = _acc_mt(slot_sell_acc[k])
        lines.append(
            f"{k:<20} | {ms['n']:>6,} | {ms['win']:>6.1f}% | {ms['avg']:>+7.2f}% | {ms['pf']:>6.2f} | "
            f"{ms['deep']:>7.1f}% | {ms['hi']:>+8.2f}% | {desc}"
        )

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines[:40]) + "\n")
    print(f"✅ V28.8 战报已生成：{REPORT_OUT}（{len(lines)} 行）", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V28.8 东财今日+5日主力流与盘中4时段实测实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=20)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--max-stocks", type=int, default=0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()
    if args.merge:
        merge_and_generate_report()
    else:
        run_shard(args.shard_idx, args.shard_total, workers=args.workers, max_stocks=args.max_stocks)


if __name__ == "__main__":
    main()