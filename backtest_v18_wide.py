#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V28.9 全主板「09:35真换手全光谱 × 10:30破分时均价8套防卖飞精修」终极实测实验室
================================================================================
【29人委员会 · 1/3号微结构 × 12/13号反过拟合 × 15号双源容灾 × 19号无未来打假 × 25号全光谱扫描】
针对 V28.8 暴露的 09:35 换手单位 Bug（capital 单位为手，换手% = cvol/capital*100）完成 100% 精确校准，
并专门补测两大盘中实战金矿（仅沪深主板60/00 · 剔ST/亏损 · 双边实扣 0.25% 成本 · 严格因果）：

1) 【模块一 · 09:35 前5分钟真换手 6 档全光谱 + 分时均价承接】
   - 精确校准前5分钟换手率(%)，直接对比 <0.15% / 0.15~0.35% / 0.35~0.80% / 0.80~1.50% / 1.50~3.00% / >=3.00%
   - 交叉验证「站稳分时均价」vs「跌破分时均价」以及「温和涨跌幅(-1.5%~+3.5%)」vs「早盘追高(>=+4.5%)」
   - 同步输出前5分钟换手率分布分位数（P25 / P50 / P75 / P90）自证单位 100% 精准无误！
2) 【模块二 · 09:35 真活跃 × 叠加上一日东财主力排雷（严格因果：只用昨日收盘已知主力流）】
   - 实测 09:35 真活跃站均价，叠加「排除昨日借高派发 / 排除昨日净比>=10%爆买过热」有没有正向增厚
3) 【模块三 · 全天 4 时段（09:35 / 10:30 / 13:30 / 14:45）修正后正面大PK】
4) 【模块四 · 10:30 破分时均价防守 8 套防卖飞深度精修】
   - 正面对决 0.5% / 0.8% / 1.2% / 仅绿盘砍 / 先卖半锁险 / 组合冲+4.5%回落落袋
   - 专门统计「日内大阳(冲>=+6%)被洗飞比例」与「深亏<=-4%占比」，找出既防大面又不卖飞的最优阈值！

工程特性：100% 兼容 backtest_wide.yml 20路并发分片（--shard-idx / --shard-total / --merge），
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
KLINE_DAYS = 160

EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]
EM_LIVE_HOSTS = [
    "https://push2.eastmoney.com",
    "https://82.push2.eastmoney.com",
]

# ---------- 模块一：09:35 前5分钟真换手 6 档全光谱 ----------
T35_BINS = [
    ("T35_1_LT015",    "09:35 换手 < 0.15%（极冷死水）"),
    ("T35_2_015_035",  "09:35 换手 0.15% ~ 0.35%（偏冷慢热）"),
    ("T35_3_035_080",  "09:35 换手 0.35% ~ 0.80%（温和活跃）"),
    ("T35_4_080_150",  "09:35 换手 0.80% ~ 1.50%（强势活跃·东信和平带）"),
    ("T35_5_150_300",  "09:35 换手 1.50% ~ 3.00%（高换爆发）"),
    ("T35_6_GE300",    "09:35 换手 >= 3.00%（天量爆换/防派发）"),
]

# ---------- 模块二：09:35 盘口组合策略 × 昨日东财主力排雷 ----------
M0935_COMBOS = [
    ("C0_0935_ALL",       "【基准】09:35 全样本(-2%~+4.5%非涨停)"),
    ("C1_VWAP_MILD",      "09:35 站稳均价 + 涨-1.5%~+3.5% + 换手0.35~1.50%"),
    ("C2_VWAP_HOT",       "09:35 站稳均价 + 涨-1.5%~+3.5% + 换手0.80~2.50%"),
    ("C3_VWAP_VETO_EM",   "09:35 站稳均价 + 换0.35~2.0% + 排除昨日东财派发/过热(>=10%)"),
    ("C4_VWAP_EM_RED",    "09:35 站稳均价 + 换0.35~2.0% + 昨日5日&今日东财双红"),
    ("C5_VWAP_BREAK",     "【反面】09:35 跌破分时均价(>0.5%) + 换手>=0.35%"),
    ("C6_CHASE_45",       "【反面】09:35 急拉追高(涨幅>=+4.5%)"),
    ("C7_DEAD_LT015",     "【反面】09:35 极冷死水(换手<0.15%)"),
]

# ---------- 模块三：全天 4 时段精修对比 ----------
ALLDAY_SLOTS = [
    ("AD1_0935_OK",  "09:35 早盘真活跃稳均价(换0.35~2.0% + 站均价 + 涨-1.5%~+3.5%)"),
    ("AD2_1030_OK",  "10:30 上午回踩稳均价(站均价 + 涨-1%~+4% + 未破开盘低)"),
    ("AD3_1030_BAD", "10:30 【反面】上午破均价>0.8%"),
    ("AD4_1330_OK",  "13:30 午盘稳均价红盘(站均价 + 涨0%~+4.5%)"),
    ("AD5_1330_DIP", "13:30 午盘绿盘低吸(均价下转绿)"),
    ("AD6_1445_OK",  "14:45 尾盘看着强去买(站均价 + 近高点)"),
]

# ---------- 模块四：10:30 破分时均价卖点 8 套深度对决（含防卖飞统计） ----------
SELL_STRATS = [
    ("S0_HOLD_CLOSE",       "【对照】早盘持有拿到14:55收盘卖"),
    ("S1_VWAP_05_1030",     "10:30后破分时均价>0.5%立刻清仓，否则收盘卖"),
    ("S2_VWAP_08_1030",     "10:30后破分时均价>0.8%立刻清仓，否则收盘卖（上轮冠军）"),
    ("S3_VWAP_12_1030",     "10:30后破分时均价>1.2%立刻清仓，否则收盘卖"),
    ("S4_VWAP_08_1000",     "10:00后破分时均价>0.8%立刻清仓（提前半小时）"),
    ("S5_VWAP_08_LOSSONLY", "10:30后破分时均价>0.8%【仅浮亏/绿盘才砍】，红盘盈利放过防卖飞"),
    ("S6_VWAP_08_HALF",     "10:30后破分时均价>0.8%【先卖半保命】，余半守-3.5%硬损或拿收盘"),
    ("S7_COMBO_TP45_VW08",  "【组合拳】冲>=+4.5%回撤1.2%落袋 ＋ 10:30后破均价>0.8%防守离场"),
]

# 累加器：[0:n, 1:wins, 2:sum_ret, 3:sum_gp, 4:sum_gl, 5:hit45, 6:deep_loss, 7:big_bull_n, 8:big_bull_sold_early]
ACC_LEN = 9


def _new_acc():
    return [0, 0, 0.0, 0.0, 0.0, 0, 0, 0, 0]


def _acc_add(acc, ret_v, hi_v=0.0, is_big_bull=False, sold_early_on_bull=False):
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
    if is_big_bull:
        acc[7] += 1
        if sold_early_on_bull:
            acc[8] += 1


def _acc_merge(dst, src):
    for k in range(ACC_LEN):
        dst[k] += src[k]


def _acc_mt(acc):
    n = int(acc[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "hit45": 0.0, "deep": 0.0, "bull_fly": 0.0}
    gp, gl = float(acc[3]), float(acc[4])
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    bn = int(acc[7])
    return {
        "n": n,
        "win": round(acc[1] / n * 100.0, 1),
        "avg": round(acc[2] / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "hit45": round(acc[5] / n * 100.0, 1),
        "deep": round(acc[6] / n * 100.0, 1),
        "bull_fly": round(acc[8] / bn * 100.0, 1) if bn > 0 else 0.0,
    }


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _fetch_em_daily_fflow_short(sess, code, timeout=4):
    """抓近20交易日东财官方主力流（供09:35做昨日因果排雷对照）"""
    secid = f"{'1' if str(code).startswith(('6', '9')) else '0'}.{code}"
    params = {
        "lmt": 20, "klt": 101,
        "fields1": "f1,f2",
        "fields2": "f51,f52,f57",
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
                if len(ps) < 3:
                    continue
                out[ps[0][:10]] = (float(ps[1]), float(ps[2]))  # (main_yuan, main_pct)
            if out:
                return out
        except Exception:
            continue
    return {}


def _fetch_5d_1min_bars(sess, sym, code, timeout=5):
    """优先腾讯5日1分钟真实分时（极稳），备选东财 trends2"""
    days_map = {}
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
                for row_s in (day_obj.get("data") or []):
                    sp = str(row_s).split()
                    if len(sp) < 3:
                        continue
                    hm = f"{sp[0][:2]}:{sp[0][2:4]}"
                    px = float(sp[1])
                    cvol = float(sp[2])  # 累计成交量(手)
                    camt = float(sp[3]) if len(sp) >= 4 else 0.0
                    vwap = (camt / (cvol * 100.0)) if (camt > 0 and cvol > 0) else px
                    pts.append((hm, px, cvol, vwap))
                if len(pts) >= 180:
                    days_map[d_str] = pts
    except Exception:
        pass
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
                return True, host
        except Exception:
            continue
    return False, ""


def run_shard(shard_idx: int, shard_total: int, workers: int = 16, max_stocks: int = 0):
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()
    em_ok, em_host = _probe_em_fflow(v98.get_session())
    print(f"V28.9 分片 {shard_idx}/{shard_total} 启动 | 东财探活={'畅通(' + em_host + ')' if em_ok else '受限'}", flush=True)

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

    t35_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in T35_BINS}
    combo_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in M0935_COMBOS}
    allday_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in ALLDAY_SLOTS}
    sell_acc = {k: _new_acc() for k, _ in SELL_STRATS}
    t35_samples = []
    stats = {"stocks_ok": 0, "days_ok": 0, "em_ok_stocks": 0}

    def _eval_one(q):
        c = str(q["code"]).strip()
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap_hands = float(q.get("capital") or 0.0)  # 单位：手！
        if mv < 15.0 or mv > 800.0 or cap_hands <= 10.0:
            return None
        sess = v98.get_session()
        df, _, _ = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 30:
            return None
        dates = df["date"].tolist()
        O = df["open"].to_numpy(dtype=float)
        H = df["high"].to_numpy(dtype=float)
        L = df["low"].to_numpy(dtype=float)
        C = df["close"].to_numpy(dtype=float)
        V = df["vol"].to_numpy(dtype=float)
        date_to_idx = {d: idx for idx, d in enumerate(dates)}
        n = len(C)

        min_map = _fetch_5d_1min_bars(sess, sym, c)
        if not min_map:
            return None
        ff = _fetch_em_daily_fflow_short(sess, c) if em_ok else {}
        ff_dates = sorted(ff.keys())
        ff_idx = {d: k for k, d in enumerate(ff_dates)}

        lt35 = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in T35_BINS}
        lcb = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in M0935_COMBOS}
        lad = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in ALLDAY_SLOTS}
        lsell = {k: _new_acc() for k, _ in SELL_STRATS}
        loc_t35_vals = []
        d_cnt = 0

        for d_str, pts in sorted(min_map.items()):
            i = date_to_idx.get(d_str)
            if i is None or i < 2 or i + 1 >= n:
                continue
            prev_c = float(C[i - 1])
            if prev_c <= 0:
                continue
            d_cnt += 1
            day_c = float(C[i])
            day_o = float(O[i])
            day_h = float(H[i])
            next_o, next_h, next_l, next_c = float(O[i + 1]), float(H[i + 1]), float(L[i + 1]), float(C[i + 1])

            pt_by_hm = {p[0]: p for p in pts}
            def _slot(target_hm):
                if target_hm in pt_by_hm:
                    return pt_by_hm[target_hm]
                best = None
                for p in pts:
                    if p[0] <= target_hm:
                        best = p
                return best

            def _rec_buy(bucket_dict, bk, buy_px):
                if buy_px <= 0:
                    return
                r_day = round((day_c / buy_px - 1.0) * 100.0, 2)
                stp = buy_px * 0.965
                if next_o <= stp:
                    r_ovn = _net_pct(next_o, buy_px)
                elif next_l <= stp:
                    r_ovn = _net_pct(stp, buy_px)
                else:
                    r_ovn = _net_pct(next_c, buy_px)
                hi_n = round((next_h / buy_px - 1.0) * 100.0, 2)
                _acc_add(bucket_dict[bk]["day"], r_day, r_day)
                _acc_add(bucket_dict[bk]["ovn"], r_ovn, hi_n)

            # 昨日收盘已知的东财主力状态（100% 因果无未来函数）
            prev_d = dates[i - 1]
            em_has_prev = False
            em_prev_bad = False
            em_prev_both_red = False
            if prev_d in ff_idx and ff_idx[prev_d] >= 4:
                em_has_prev = True
                fk = ff_idx[prev_d]
                prev_m_y, prev_m_pct = ff[prev_d]
                prev_5d_y = sum(ff[ff_dates[j]][0] for j in range(fk - 4, fk + 1))
                # 借高派发(5日红昨日绿<=-3%) 或 昨日净比>=+10%爆买过热
                if (prev_5d_y > 0 and prev_m_pct <= -3.0) or (prev_m_pct >= 10.0):
                    em_prev_bad = True
                if prev_5d_y > 0 and prev_m_pct >= 3.0:
                    em_prev_both_red = True

            # ========== 1) 09:35 真换手率（修正单位：手 / 流通股本手 * 100%） ==========
            p0935 = _slot("09:35")
            if p0935:
                _, px35, cvol35, vw35 = p0935
                chg35 = (px35 / prev_c - 1.0) * 100.0
                # 精确前5分钟换手率(%)；若与日线总换手交叉校验更稳
                t35 = (cvol35 / cap_hands) * 100.0
                if 0.0 < t35 < 30.0:
                    if len(loc_t35_vals) < 4:
                        loc_t35_vals.append(round(t35, 3))
                    if -2.0 <= chg35 <= 4.5:
                        # 6档全光谱
                        if t35 < 0.15:
                            tbk = "T35_1_LT015"
                        elif t35 < 0.35:
                            tbk = "T35_2_015_035"
                        elif t35 < 0.80:
                            tbk = "T35_3_035_080"
                        elif t35 < 1.50:
                            tbk = "T35_4_080_150"
                        elif t35 < 3.00:
                            tbk = "T35_5_150_300"
                        else:
                            tbk = "T35_6_GE300"
                        _rec_buy(lt35, tbk, px35)
                        _rec_buy(lcb, "C0_0935_ALL", px35)

                    # 组合策略
                    above_vw35 = (px35 >= vw35 * 0.998)
                    if above_vw35 and -1.5 <= chg35 <= 3.5 and 0.35 <= t35 <= 1.50:
                        _rec_buy(lcb, "C1_VWAP_MILD", px35)
                    if above_vw35 and -1.5 <= chg35 <= 3.5 and 0.80 <= t35 <= 2.50:
                        _rec_buy(lcb, "C2_VWAP_HOT", px35)
                    if above_vw35 and -1.5 <= chg35 <= 3.5 and 0.35 <= t35 <= 2.00:
                        _rec_buy(lad, "AD1_0935_OK", px35)
                        if em_has_prev and (not em_prev_bad):
                            _rec_buy(lcb, "C3_VWAP_VETO_EM", px35)
                        if em_has_prev and em_prev_both_red:
                            _rec_buy(lcb, "C4_VWAP_EM_RED", px35)
                    if px35 < vw35 * 0.995 and t35 >= 0.35:
                        _rec_buy(lcb, "C5_VWAP_BREAK", px35)
                    if 4.5 <= chg35 < 9.6:
                        _rec_buy(lcb, "C6_CHASE_45", px35)
                    if t35 < 0.15 and -2.0 <= chg35 <= 3.5:
                        _rec_buy(lcb, "C7_DEAD_LT015", px35)

            # ========== 2) 10:30 / 13:30 / 14:45 对比 ==========
            p1030 = _slot("10:30")
            if p1030:
                _, px1030, _, vw1030 = p1030
                chg1030 = (px1030 / prev_c - 1.0) * 100.0
                if px1030 >= vw1030 * 0.998 and -1.0 <= chg1030 <= 4.0 and px1030 >= day_o * 0.995:
                    _rec_buy(lad, "AD2_1030_OK", px1030)
                elif px1030 < vw1030 * 0.992:
                    _rec_buy(lad, "AD3_1030_BAD", px1030)

            p1330 = _slot("13:30")
            if p1330:
                _, px1330, _, vw1330 = p1330
                chg1330 = (px1330 / prev_c - 1.0) * 100.0
                if px1330 >= vw1330 * 0.998 and 0.0 <= chg1330 <= 4.5:
                    _rec_buy(lad, "AD4_1330_OK", px1330)
                elif px1330 < vw1330 * 0.995 and chg1330 < 0.0:
                    _rec_buy(lad, "AD5_1330_DIP", px1330)

            p1445 = _slot("14:45")
            if p1445:
                _, px1445, _, vw1445 = p1445
                chg1445 = (px1445 / prev_c - 1.0) * 100.0
                hi_until = max(p[1] for p in pts if p[0] <= "14:45")
                dd_hi = ((hi_until - px1445) / hi_until * 100.0) if hi_until > 0 else 0.0
                if px1445 >= vw1445 * 0.998 and 0.5 <= chg1445 <= 5.5 and dd_hi <= 1.2:
                    _rec_buy(lad, "AD6_1445_OK", px1445)

            # ========== 3) 模块四：10:30 破分时均价防守 8 套防卖飞对决 ==========
            # 模拟昨日收盘持有（昨日收阳 1%~6.5% 的启动票，今天全天盘中盯卖点）
            prev2_c = float(C[i - 2]) if i >= 2 else 0.0
            prev_chg = ((prev_c / prev2_c - 1.0) * 100.0) if prev2_c > 0 else 0.0
            if 1.0 <= prev_chg <= 6.5:
                cost = prev_c
                day_max_pct = round((day_h / cost - 1.0) * 100.0, 2)
                is_bull = (day_max_pct >= 6.0)
                r_close = _net_pct(day_c, cost)
                _acc_add(lsell["S0_HOLD_CLOSE"], r_close, day_max_pct, is_bull, False)

                def _sim_vwap_exit(start_hm, drop_pct, loss_only=False, half_mode=False, with_tp45=False):
                    peak_p = cost
                    armed_tp = False
                    sold_half_r = None
                    sold_early = False
                    for hm, px_m, _, vw_m in pts:
                        if px_m > peak_p:
                            peak_p = px_m
                        if with_tp45 and (peak_p / cost - 1.0) * 100.0 >= 4.5:
                            armed_tp = True
                        if with_tp45 and armed_tp and (px_m <= peak_p * 0.988 or px_m < vw_m * 0.998):
                            r_out = _net_pct(px_m, cost)
                            return r_out, (is_bull and r_out < r_close - 2.0)
                        if hm >= start_hm and vw_m > 0 and px_m < vw_m * (1.0 - drop_pct / 100.0):
                            if loss_only and px_m >= cost:
                                continue
                            if half_mode:
                                if sold_half_r is None:
                                    sold_half_r = _net_pct(px_m, cost)
                                    sold_early = True
                                elif px_m <= cost * 0.965:
                                    r2 = _net_pct(px_m, cost)
                                    tot = round(0.5 * sold_half_r + 0.5 * r2, 2)
                                    return tot, (is_bull and tot < r_close - 2.0)
                            else:
                                r_out = _net_pct(px_m, cost)
                                return r_out, (is_bull and r_out < r_close - 2.0)
                    if half_mode and sold_half_r is not None:
                        tot = round(0.5 * sold_half_r + 0.5 * r_close, 2)
                        return tot, (is_bull and tot < r_close - 2.0)
                    return r_close, False

                for sk, args_s in [
                    ("S1_VWAP_05_1030", ("10:30", 0.5, False, False, False)),
                    ("S2_VWAP_08_1030", ("10:30", 0.8, False, False, False)),
                    ("S3_VWAP_12_1030", ("10:30", 1.2, False, False, False)),
                    ("S4_VWAP_08_1000", ("10:00", 0.8, False, False, False)),
                    ("S5_VWAP_08_LOSSONLY", ("10:30", 0.8, True, False, False)),
                    ("S6_VWAP_08_HALF", ("10:30", 0.8, False, True, False)),
                    ("S7_COMBO_TP45_VW08", ("10:30", 0.8, False, False, True)),
                ]:
                    rv, flown = _sim_vwap_exit(*args_s)
                    _acc_add(lsell[sk], rv, day_max_pct, is_bull, flown)

        return d_cnt, (1 if len(ff) >= 5 else 0), loc_t35_vals, lt35, lcb, lad, lsell

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        for fut in as_completed([ex.submit(_eval_one, q) for q in shard_qs]):
            try:
                res = fut.result()
                if res is None:
                    continue
                dc, em_f, tv, lt35, lcb, lad, lsell = res
                stats["stocks_ok"] += 1
                stats["days_ok"] += dc
                stats["em_ok_stocks"] += em_f
                if len(t35_samples) < 400:
                    t35_samples.extend(tv)
                for k in lt35:
                    _acc_merge(t35_acc[k]["day"], lt35[k]["day"])
                    _acc_merge(t35_acc[k]["ovn"], lt35[k]["ovn"])
                for k in lcb:
                    _acc_merge(combo_acc[k]["day"], lcb[k]["day"])
                    _acc_merge(combo_acc[k]["ovn"], lcb[k]["ovn"])
                for k in lad:
                    _acc_merge(allday_acc[k]["day"], lad[k]["day"])
                    _acc_merge(allday_acc[k]["ovn"], lad[k]["ovn"])
                for k in lsell:
                    _acc_merge(sell_acc[k], lsell[k])
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    with open(os.path.join(SHARD_DIR, f"shard_{shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stats": stats,
            "t35_samples": t35_samples[:400],
            "t35_acc": t35_acc,
            "combo_acc": combo_acc,
            "allday_acc": allday_acc,
            "sell_acc": sell_acc,
        }, f, ensure_ascii=False)
    print(f"✅ V28.9 分片 {shard_idx}/{shard_total} 完成({time.time()-t0:.1f}s) | 股={stats['stocks_ok']} | 分时股·日={stats['days_ok']}", flush=True)


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到分片：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    tot_stats = defaultdict(int)
    t35_all = []
    t35_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in T35_BINS}
    combo_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in M0935_COMBOS}
    allday_acc = {k: {"day": _new_acc(), "ovn": _new_acc()} for k, _ in ALLDAY_SLOTS}
    sell_acc = {k: _new_acc() for k, _ in SELL_STRATS}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            for sk, sv in (obj.get("stats") or {}).items():
                tot_stats[sk] += int(sv or 0)
            t35_all.extend(obj.get("t35_samples") or [])
            for k, mp in (obj.get("t35_acc") or {}).items():
                if k in t35_acc:
                    _acc_merge(t35_acc[k]["day"], mp.get("day") or _new_acc())
                    _acc_merge(t35_acc[k]["ovn"], mp.get("ovn") or _new_acc())
            for k, mp in (obj.get("combo_acc") or {}).items():
                if k in combo_acc:
                    _acc_merge(combo_acc[k]["day"], mp.get("day") or _new_acc())
                    _acc_merge(combo_acc[k]["ovn"], mp.get("ovn") or _new_acc())
            for k, mp in (obj.get("allday_acc") or {}).items():
                if k in allday_acc:
                    _acc_merge(allday_acc[k]["day"], mp.get("day") or _new_acc())
                    _acc_merge(allday_acc[k]["ovn"], mp.get("ovn") or _new_acc())
            for k, arr in (obj.get("sell_acc") or {}).items():
                if k in sell_acc:
                    _acc_merge(sell_acc[k], arr)
        except Exception:
            pass

    t35_all.sort()
    def _pctile(arr, q):
        if not arr:
            return 0.0
        idx = min(len(arr) - 1, max(0, int(len(arr) * q)))
        return arr[idx]

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    lines = [
        "=" * 118,
        "V28.9 全主板「09:35真换手全光谱 × 10:30破分时均价8套防卖飞精修」终极实测战报",
        f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 有效主板股：{tot_stats['stocks_ok']} 只 | 5日1分钟分时：{tot_stats['days_ok']:,} 股·日 | 东财因果匹配：{tot_stats['em_ok_stocks']} 股",
        f"09:35 前5分钟换手率校准自检（%）：P25={_pctile(t35_all,0.25):.2f}% | 中位数P50={_pctile(t35_all,0.50):.2f}% | P75={_pctile(t35_all,0.75):.2f}% | P90={_pctile(t35_all,0.90):.2f}%",
        "=" * 118,
    ]

    def _add_buy_tbl(title, items, acc_map):
        lines.append("\n" + "#" * 118)
        lines.append(title)
        lines.append("#" * 118)
        lines.append(f"{'分组代码':<17} | {'样本数':>6} | {'当日收盘均':>9} | {'次日隔夜胜':>9} | {'次日隔夜均':>9} | {'隔夜PF':>6} | {'次日冲>=4.5%':>10} | {'深亏<=-4%':>8} | 规则")
        lines.append("-" * 118)
        for k, desc in items:
            md = _acc_mt(acc_map[k]["day"])
            mo = _acc_mt(acc_map[k]["ovn"])
            lines.append(
                f"{k:<17} | {mo['n']:>6,} | {md['avg']:>+8.2f}% | {mo['win']:>8.1f}% | {mo['avg']:>+8.2f}% | "
                f"{mo['pf']:>6.2f} | {mo['hit45']:>9.1f}% | {mo['deep']:>7.1f}% | {desc}"
            )

    _add_buy_tbl("【模块一 · 09:35 前5分钟真换手 6 档全光谱】（验多少算死水、多少最活跃、多少算爆换派发）", T35_BINS, t35_acc)
    _add_buy_tbl("【模块二 · 09:35 盘口组合 × 昨日东财主力排雷对决】", M0935_COMBOS, combo_acc)
    _add_buy_tbl("【模块三 · 全天 4 大时段（09:35 / 10:30 / 13:30 / 14:45）修正后正面大PK】", ALLDAY_SLOTS, allday_acc)

    lines.append("\n" + "#" * 118)
    lines.append("【模块四 · 10:30 破分时均价防守 8 套深度对决（实得均盈 × 降深亏 × 防卖飞大阳率）】")
    lines.append("#" * 118)
    lines.append(f"{'卖出策略':<20} | {'样本数':>6} | {'胜率':>7} | {'实得均盈':>8} | {'PF':>6} | {'深亏<=-4%':>8} | {'大阳洗飞率':>9} | 说明")
    lines.append("-" * 118)
    for k, desc in SELL_STRATS:
        ms = _acc_mt(sell_acc[k])
        lines.append(
            f"{k:<20} | {ms['n']:>6,} | {ms['win']:>6.1f}% | {ms['avg']:>+7.2f}% | {ms['pf']:>6.2f} | "
            f"{ms['deep']:>7.1f}% | {ms['bull_fly']:>8.1f}% | {desc}"
        )

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines[:38]) + "\n")
    print(f"✅ V28.9 战报已生成：{REPORT_OUT}（{len(lines)} 行）", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V28.9 09:35真换手与10:30破均价防卖飞实验室")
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