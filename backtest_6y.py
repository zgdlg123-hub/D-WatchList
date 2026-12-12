#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V42.3 36人委员会 · 独立新测试链第二轮黄金验证版 (backtest_6y.py)
- 零覆盖保护：仅独立运行 backtest_6y.py，100%不触碰 backtest_v18_wide.py / core_v98.py / strategy_rules.json / 持仓账本
- 修复海外节点 build_full_6y_peer_maps 宽基元组解析兼容问题 (精确对齐 core_v98.PEER_BENCHMARKS: sh000300/sh000905/sh000852)
- 根治腾讯 640 根 K 线截断：采用 3 段重叠窗口(每段~610交易日<640上限，重叠16~18日校准前复权比例)，打通 2019.07~2026.12 完整7年！
- 根治跨分片重票：CRC32(code)%20 确定性哈希分片 + 合并主键去重，彻底消除 603105/601238 重复展示
- 全主板 T0 异步情绪总闸：冰点期100%放行 P2 穿越龙与 P1A 纯封板，自动熔断 P3/P4/S1A 防退潮回撤
- 五大黄金定案升级：新增 P1B·Alpha静默首板(+344%金矿提纯) + 救活84.4%胜率 P2跳空 + 踢出 P3 低换手大象 + 拔除 P4 高位多头负优化
"""

import argparse
import datetime
import glob
import json
import math
import os
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

VERSION_TAG = "V42.3_FULL6Y_GOLD_FUSION"
DAYS_FETCH = int(os.environ.get("BT_DAYS", "1800"))
DEFAULT_WORKERS = int(os.environ.get("BT_WORKERS", "28"))
DEFAULT_SHARDS_DIR = "bt_wide_shards"
DEFAULT_REPORT_OUT = "backtest_t1_6y_report.txt"
DOCS_REPORT_OUT = "docs/backtest_t1_6y_report.txt"
NEWCHAIN_REPORT_OUT = "docs/backtest_v42_newchain_report.txt"

FEE_1X_NORM = 0.26
FEE_1X_STOP = 0.33
FEE_2X_NORM = 0.50
FEE_2X_STOP = 0.65

# 3段重叠窗口：每段约605~618个交易日(恒<腾讯640根上限)，相邻段重叠约16个交易日校准前复权比例，2020年前留足125根预热K线
QQ_6Y_WINDOWS_DESC = (
    ("2024-06-01", "2026-12-31"),
    ("2021-12-01", "2024-06-25"),
    ("2019-07-01", "2021-12-25"),
)

EXIT_PROFILES = [
    {"key": "E4_2D_TP5",   "grp": "快刀主战", "cn": "现行E4·2日(+5%盈/竞+2.5%/收-3%砍/-6.5%核)",    "max_d": 2, "auc_tp": 2.5,  "tp": 5.0,  "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": False, "split_half": None, "zt_ext": True},
    {"key": "SW5_MA5_H35", "grp": "卖半骑龙", "cn": "现行SW5·5日(+3.5%卖半保本·余半破MA5/-3%砍)",  "max_d": 5, "auc_tp": 7.0,  "tp": 12.0, "hard_stop": -6.5, "close_stop": -3.0, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "SW8_MA5_H35", "grp": "卖半骑龙", "cn": "波段SW8·8日(+3.5%卖半保本·余半破MA5/-3.5%砍)", "max_d": 8, "auc_tp": 8.0,  "tp": 16.0, "hard_stop": -6.5, "close_stop": -3.5, "trail_ma5": True,  "split_half": 3.5,  "zt_ext": True},
    {"key": "PLAIN_3D",    "grp": "外部原版", "cn": "外部朴素3日(+9%止盈/-7%硬损·满3日收盘平)",     "max_d": 3, "auc_tp": None, "tp": 9.0,  "hard_stop": -7.0, "close_stop": None, "trail_ma5": False, "split_half": None, "zt_ext": True},
]
EXIT_KEYS = [x["key"] for x in EXIT_PROFILES]

POOL_ENTRY_CFG = {
    "EXT1_STP":    {"cn": "外1·短线多头原版",  "lo": -4.5, "hi":  3.5, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "EXT2_ALPHA":  {"cn": "外2·Alpha静默原版", "lo": -4.5, "hi":  4.5, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "EXT3_GOSTK":  {"cn": "外3·GoStock原版",   "lo": -3.5, "hi":  1.5, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "P1_BASE":     {"cn": "现行P1·首板低开",   "lo": -4.5, "hi": -1.0, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "P1A_PURE":    {"cn": "V42.3·P1A纯封首板", "lo": -4.5, "hi": -1.0, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "P1B_QUIET":   {"cn": "V42.3·P1B静默首板", "lo": -4.5, "hi":  2.5, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NO_LOSS"},
    "P2_BASE":     {"cn": "现行P2·跳空圣杯",   "lo": -3.5, "hi":  0.0, "skip_band": None,        "wds": {2, 3, 4, 5},    "need_k": 3, "k_ref": "P2_BASE", "sent": "NONE"},
    "P2_GOLD":     {"cn": "V42.3·P2黄金跳空",  "lo": -3.8, "hi":  0.0, "skip_band": None,        "wds": {2, 3, 4, 5},    "need_k": 3, "k_ref": "P2_GOLD", "sent": "NO_LOSS"},
    "P3_BASE":     {"cn": "现行P3·圣杯钻石",   "lo": -2.8, "hi": -1.0, "skip_band": None,        "wds": {4, 5},          "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "P3_GOLD":     {"cn": "V42.3·P3弹性钻石",  "lo": -4.2, "hi": -1.2, "skip_band": None,        "wds": {4, 5},          "need_k": 0, "k_ref": None,      "sent": "WARM_ONLY"},
    "P4_BASE":     {"cn": "现行P4·四核起势",   "lo": -3.5, "hi":  0.5, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 3, "k_ref": "P4_BASE", "sent": "NONE"},
    "P4_GOLD":     {"cn": "V42.3·P4择时起势",  "lo": -4.0, "hi":  1.2, "skip_band": (-1.0, 0.0), "wds": {1, 2, 3, 4, 5}, "need_k": 3, "k_ref": "P4_BASE", "sent": "WARM_ONLY"},
    "S1A_BASE":    {"cn": "现行S1A·四核精锐",  "lo": -3.5, "hi":  1.0, "skip_band": None,        "wds": {1, 2, 3, 4},    "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "S1A_GOLD":    {"cn": "V42.3·S1A择时精锐", "lo": -3.5, "hi":  1.0, "skip_band": (-0.8, 0.0), "wds": {1, 2, 3, 4},    "need_k": 0, "k_ref": None,      "sent": "WARM_ONLY"},
    "VETO_PRESS":  {"cn": "拦截池·临压≤3%",    "lo": -4.5, "hi":  0.0, "skip_band": None,        "wds": {1, 2, 3, 4, 5}, "need_k": 0, "k_ref": None,      "sent": "NONE"},
    "VETO_ZOMBIE": {"cn": "拦截池·低换大象P3", "lo": -3.5, "hi": -1.0, "skip_band": None,        "wds": {4, 5},          "need_k": 0, "k_ref": None,      "sent": "NONE"},
}

MAIN_POOLS = [
    "EXT1_STP", "EXT2_ALPHA", "EXT3_GOSTK",
    "P1_BASE", "P1A_PURE", "P1B_QUIET",
    "P2_BASE", "P2_GOLD",
    "P3_BASE", "P3_GOLD",
    "P4_BASE", "P4_GOLD",
    "S1A_BASE", "S1A_GOLD",
]
ALL_POOLS = MAIN_POOLS + ["VETO_PRESS", "VETO_ZOMBIE"]


def bj_now_str():
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def wilson_lo(wins, n, z=1.96):
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def fetch_qq_window(symbol, start_d, end_d, qfq, v98, pd, np):
    fq = "qfq" if qfq else ""
    urls = (
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}",
    )
    sess = v98.get_session()
    for url in urls:
        try:
            resp = sess.get(url, timeout=3.8)
            if resp.status_code != 200:
                continue
            r = resp.json()
            if not isinstance(r, dict):
                continue
            data_obj = r.get("data")
            if isinstance(data_obj, list):
                # 腾讯接口在该历史窗口无数据(当时尚未上市)返回 []，直接返回空表无需重试备机
                return pd.DataFrame()
            if not isinstance(data_obj, dict):
                continue
            node = data_obj.get(symbol)
            if isinstance(node, list) or node is None:
                return pd.DataFrame()
            if not isinstance(node, dict):
                continue
            rows = (node.get("qfqday") or node.get("day") or []) if qfq else (node.get("day") or node.get("qfqday") or [])
            if not rows:
                return pd.DataFrame()
            data = []
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) < 6:
                    continue
                o, c, h, l, v = map(v98.to_float, row[1:6])
                if c <= 0:
                    continue
                est_amt = ((o + h + l + c) * 0.25) * v * 100.0
                data.append((str(row[0]), o, h, l, c, v, est_amt, np.nan))
            return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]) if data else pd.DataFrame()
        except Exception:
            continue
    return pd.DataFrame()


def stitch_kline_segments(segs_desc, qfq, np, pd):
    valid_segs = [df for df in segs_desc if df is not None and not df.empty]
    if not valid_segs:
        return pd.DataFrame()
    acc = valid_segs[0].copy()
    for older in valid_segs[1:]:
        old_df = older.copy()
        if qfq:
            acc_map = dict(zip(acc["date"], acc["close"]))
            ratios = []
            for r in old_df.itertuples(index=False):
                c_new = acc_map.get(r.date)
                if c_new is not None and c_new > 0 and r.close > 0:
                    ratios.append(float(c_new) / float(r.close))
            if ratios:
                scale = float(np.median(ratios))
                if abs(scale - 1.0) > 1e-4 and 0.05 < scale < 20.0:
                    for col in ("open", "high", "low", "close"):
                        old_df[col] = old_df[col] * scale
        acc = pd.concat([old_df, acc], ignore_index=True)
        acc = acc.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
    return acc


def fetch_full_6y_kline(symbol, days, qfq, v98, pd, np, min_date_hint=None):
    if not v98.is_em_disabled():
        df_em = v98.fetch_em_kline(v98.symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
        if df_em is not None and not df_em.empty and len(df_em) >= 700:
            return df_em
        if df_em is not None and not df_em.empty and str(df_em["date"].iloc[0]) > "2024-08-01":
            return df_em
    segs = []
    for w_idx, (st_d, ed_d) in enumerate(QQ_6Y_WINDOWS_DESC):
        if min_date_hint and ed_d < min_date_hint:
            break
        seg = fetch_qq_window(symbol, st_d, ed_d, qfq, v98, pd, np)
        if seg.empty:
            if w_idx == 0:
                return v98.fetch_qq_kline(symbol, days=days, qfq=qfq)
            break
        segs.append(seg)
        first_dt = str(seg["date"].iloc[0])
        # 若该段首根K线明显晚于窗口起点4个月以上，说明在此期间才IPO上市，无需再查更早年份窗口
        if w_idx == 0 and first_dt > "2024-10-01":
            break
        if w_idx == 1 and first_dt > "2022-04-01":
            break
    return stitch_kline_segments(segs, qfq=qfq, np=np, pd=pd)


def build_full_6y_peer_maps(v98, pd, np):
    """
    100% 对齐 core_v98.get_peer_benchmark 市值分档口径:
      float_mv >= 300亿 -> sh000300 (沪深300)
      float_mv >= 100亿 -> sh000905 (中证500)
      float_mv <  100亿 -> sh000852 (中证1000)
    不依赖 PEER_BENCHMARKS 元组第二项类型，彻底杜绝中文名称转 float 异常！
    """
    peer_syms = ("sh000300", "sh000905", "sh000852")
    peer_maps = {}
    live_qt = {}
    try:
        live_qt = v98.fetch_qt_batch(list(peer_syms)) or {}
    except Exception:
        live_qt = {}

    for sym in peer_syms:
        df_p = fetch_full_6y_kline(sym, DAYS_FETCH, qfq=False, v98=v98, pd=pd, np=np)
        mp = {}
        if df_p is not None and not df_p.empty:
            mp = {str(r.date): float(r.close) for r in df_p.itertuples(index=False) if float(r.close) > 0}
        q = live_qt.get(sym)
        if q and q.get("date") and float(q.get("close") or 0.0) > 0:
            mp[str(q["date"])] = float(q["close"])
        peer_maps[sym] = mp

    ok_cnt = sum(1 for s in peer_syms if len(peer_maps.get(s, {})) > 0)
    sample_len = max((len(v) for v in peer_maps.values()), default=0)
    print(f"📈 宽基对标指数7年全周期就绪：{ok_cnt}/3（单指数最长 {sample_len} 根日K）", flush=True)

    def _pick_peer(fmv):
        try:
            mv = float(fmv or 0.0)
        except Exception:
            mv = 50.0
        sym = "sh000300" if mv >= 300.0 else ("sh000905" if mv >= 100.0 else "sh000852")
        if peer_maps.get(sym):
            return peer_maps[sym]
        for fb in peer_syms:
            if peer_maps.get(fb):
                return peer_maps[fb]
        return {}

    return _pick_peer


def calc_stats_pure(items, key_ret="r1"):
    n = len(items)
    if n == 0:
        return {
            "n": 0, "win": 0.0, "wlo": 0.0, "avg": 0.0, "pf": 0.0,
            "deep8": 0.0, "worst": 0.0, "tr_n": 0, "tr_win": 0.0, "tr_avg": 0.0,
            "bl_n": 0, "bl_win": 0.0, "bl_avg": 0.0, "avg_d": 0.0,
        }
    wins = 0
    s_ret = 0.0
    s_pos = 0.0
    s_neg = 0.0
    deep8_n = 0
    worst = 999.0
    tr_n = 0
    tr_w = 0
    tr_sum = 0.0
    bl_n = 0
    bl_w = 0
    bl_sum = 0.0
    s_days = 0.0
    for it in items:
        r = float(it[key_ret])
        s_ret += r
        s_days += float(it["d"])
        if r > 0.0:
            wins += 1
            s_pos += r
        elif r < 0.0:
            s_neg += (-r)
        if r <= -8.0:
            deep8_n += 1
        if r < worst:
            worst = r
        yr = it["ed"][:4]
        if yr <= "2023":
            tr_n += 1
            tr_sum += r
            if r > 0.0:
                tr_w += 1
        else:
            bl_n += 1
            bl_sum += r
            if r > 0.0:
                bl_w += 1
    pf = (s_pos / s_neg) if s_neg > 1e-9 else (99.0 if s_pos > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "wlo": round(wilson_lo(wins, n), 1),
        "avg": round(s_ret / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "deep8": round(deep8_n / n * 100.0, 1),
        "worst": round(worst if worst < 900.0 else 0.0, 1),
        "tr_n": tr_n,
        "tr_win": round((tr_w / tr_n * 100.0) if tr_n > 0 else 0.0, 1),
        "tr_avg": round((tr_sum / tr_n) if tr_n > 0 else 0.0, 2),
        "bl_n": bl_n,
        "bl_win": round((bl_w / bl_n * 100.0) if bl_n > 0 else 0.0, 1),
        "bl_avg": round((bl_sum / bl_n) if bl_n > 0 else 0.0, 2),
        "avg_d": round(s_days / n, 1),
    }


def sim_portfolio_pure(items, slots=3, key_ret="r1", prio_fn=None):
    if not items:
        return {"tot": 0.0, "ann": 0.0, "dd": 0.0, "calmar": 0.0, "pos_y": "0/0", "yearly": {}, "exec_n": 0, "exec_win": 0.0, "max_ls": 0}
    by_ed = {}
    all_d = set()
    for it in items:
        by_ed.setdefault(it["ed"], []).append(it)
        all_d.add(it["ed"])
        all_d.add(it["xd"])
    s_dates = sorted(all_d)
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []
    yr_st = {}
    yr_en = {}
    exec_n = 0
    exec_w = 0
    cur_ls = 0
    max_ls = 0
    held_codes = set()
    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq
        still = []
        for xd, rp, w, cd in active:
            if xd <= d:
                eq *= (1.0 + w * (rp / 100.0))
                held_codes.discard(cd)
                if rp <= 0.0:
                    cur_ls += 1
                    if cur_ls > max_ls:
                        max_ls = cur_ls
                else:
                    cur_ls = 0
            else:
                still.append((xd, rp, w, cd))
        active = still
        free = slots - len(active)
        if free > 0 and d in by_ed:
            cands = by_ed[d]
            if prio_fn is not None:
                cands = sorted(cands, key=prio_fn, reverse=True)
            else:
                cands = sorted(cands, key=lambda x: x["r0"], reverse=True)
            for c in cands:
                if free <= 0:
                    break
                if c["c"] in held_codes:
                    continue
                rp_val = float(c[key_ret])
                active.append((c["xd"], rp_val, 1.0 / slots, c["c"]))
                held_codes.add(c["c"])
                exec_n += 1
                if rp_val > 0.0:
                    exec_w += 1
                free -= 1
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq
    for xd, rp, w, cd in active:
        eq *= (1.0 + w * (rp / 100.0))
    if s_dates:
        yr_en[s_dates[-1][:4]] = eq
    yearly = {}
    pos_cnt = 0
    for yr in sorted(yr_st.keys()):
        r_y = round((yr_en.get(yr, yr_st[yr]) / max(yr_st[yr], 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = r_y
        if r_y > 0.0:
            pos_cnt += 1
    n_yrs = max(len(yearly), 1)
    tot = round((eq - 1.0) * 100.0, 1)
    ann = round(((eq ** (1.0 / n_yrs)) - 1.0) * 100.0, 1) if eq > 0 else -100.0
    calmar = round(ann / max(abs(max_dd), 0.5), 2)
    ew = round(exec_w / exec_n * 100.0, 1) if exec_n > 0 else 0.0
    return {
        "tot": tot, "ann": ann, "dd": round(max_dd, 1), "calmar": calmar,
        "pos_y": f"{pos_cnt}/{len(yearly)}", "yearly": yearly, "exec_n": exec_n, "exec_win": ew, "max_ls": max_ls,
    }


def simulate_exit_one(O, H, L, C, ma5, zt, dt_ow, entry_idx, buy_px, ex_cfg):
    n = len(C)
    max_d = int(ex_cfg["max_d"])
    auc_tp = ex_cfg["auc_tp"]
    tp_pct = ex_cfg["tp"]
    hard_stop = ex_cfg["hard_stop"]
    close_stop = ex_cfg["close_stop"]
    trail_ma5 = bool(ex_cfg["trail_ma5"])
    split_half = ex_cfg["split_half"]
    zt_ext = bool(ex_cfg["zt_ext"])
    half_done = False
    half_ret = 0.0
    d = 1
    while True:
        idx = entry_idx + d
        if idx >= n:
            idx = n - 1
            rem_ret = (float(C[idx]) / buy_px - 1.0) * 100.0
            raw = (0.5 * half_ret + 0.5 * rem_ret) if half_done else rem_ret
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), max(1, idx - entry_idx), idx
        if idx < n - 1 and bool(dt_ow[idx]):
            d += 1
            continue
        o_r = (float(O[idx]) / buy_px - 1.0) * 100.0
        h_r = (float(H[idx]) / buy_px - 1.0) * 100.0
        l_r = (float(L[idx]) / buy_px - 1.0) * 100.0
        c_r = (float(C[idx]) / buy_px - 1.0) * 100.0
        eff_hard = 0.3 if half_done else hard_stop
        if eff_hard is not None and o_r <= eff_hard:
            raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
            return round(raw - FEE_1X_STOP, 3), round(raw - FEE_2X_STOP, 3), d, idx
        if (not half_done) and (auc_tp is not None) and (o_r >= auc_tp) and (not bool(zt[idx])):
            return round(o_r - FEE_1X_NORM, 3), round(o_r - FEE_2X_NORM, 3), d, idx
        if eff_hard is not None and l_r <= eff_hard:
            raw = (0.5 * half_ret + 0.5 * eff_hard) if half_done else eff_hard
            return round(raw - FEE_1X_STOP, 3), round(raw - FEE_2X_STOP, 3), d, idx
        if (not half_done) and (split_half is not None) and (h_r >= split_half):
            half_done = True
            half_ret = max(o_r, split_half)
        if (tp_pct is not None) and (h_r >= tp_pct) and (not bool(zt[idx])):
            px_r = max(o_r, tp_pct)
            raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, idx
        if (not half_done) and (close_stop is not None) and (c_r <= close_stop):
            return round(c_r - FEE_1X_STOP, 3), round(c_r - FEE_2X_STOP, 3), d, idx
        m5_v = float(ma5[idx])
        if half_done and trail_ma5 and (not math.isnan(m5_v)) and (float(C[idx]) < m5_v) and (not bool(zt[idx])):
            raw = (0.5 * half_ret + 0.5 * c_r)
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, idx
        if d >= max_d:
            if zt_ext and bool(zt[idx]) and d < max_d + 6:
                d += 1
                continue
            raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
            return round(raw - FEE_1X_NORM, 3), round(raw - FEE_2X_NORM, 3), d, idx
        d += 1


def causal_fixed_grid_chips(O, H, L, C, turn_pct, np, bins=200):
    n = len(C)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 20.0, dtype=np.float64)
    ov05 = np.full(n, 15.0, dtype=np.float64)
    ov212 = np.full(n, 18.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    if n < 60:
        return winners, scr, ov05, ov212, peak_up
    lo = 0.35
    hi = 2500.0
    grid = np.geomspace(lo, hi, bins)
    log_lo = math.log(lo)
    log_step = (math.log(hi) - log_lo) / (bins - 1)
    chips = np.zeros(bins, dtype=np.float64)
    t_arr = np.clip(np.nan_to_num(turn_pct, nan=2.5) / 100.0, 0.002, 0.90)
    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        ci = float(C[i])
        hi_i = float(H[i])
        li = float(L[i])
        if ci <= lo or li <= lo or hi_i <= lo:
            continue
        i_lo = int(max(0, min(bins - 1, math.floor((math.log(min(max(li, lo), hi)) - log_lo) / log_step))))
        i_hi = int(max(i_lo, min(bins - 1, math.ceil((math.log(min(max(hi_i, lo), hi)) - log_lo) / log_step))))
        if i_hi <= i_lo:
            chips[i_lo] += t
        else:
            mid = (float(O[i]) + hi_i + li + ci) * 0.25
            g_sl = grid[i_lo:i_hi + 1]
            w = np.where(
                g_sl <= mid,
                (g_sl - li) / max(mid - li, 1e-6),
                (hi_i - g_sl) / max(hi_i - mid, 1e-6),
            )
            w = np.maximum(w, 0.12)
            chips[i_lo:i_hi + 1] += t * (w / float(np.sum(w)))
        if i >= 60:
            tot = float(np.sum(chips))
            if tot <= 1e-9:
                continue
            inv_tot = 100.0 / tot
            idx_c = int(max(0, min(bins - 1, int((math.log(min(max(ci, lo), hi)) - log_lo) / log_step))))
            winners[i] = float(np.sum(chips[:idx_c + 1])) * inv_tot
            idx_05_lo = int(max(0, min(bins - 1, int((math.log(min(max(ci * 1.005, lo), hi)) - log_lo) / log_step))))
            idx_05_hi = int(max(idx_05_lo, min(bins - 1, int((math.log(min(max(ci * 1.05, lo), hi)) - log_lo) / log_step))))
            ov05[i] = float(np.sum(chips[idx_05_lo:idx_05_hi + 1])) * inv_tot
            idx_2_lo = int(max(0, min(bins - 1, int((math.log(min(max(ci * 1.02, lo), hi)) - log_lo) / log_step))))
            idx_12_hi = int(max(idx_2_lo, min(bins - 1, int((math.log(min(max(ci * 1.12, lo), hi)) - log_lo) / log_step))))
            ov212[i] = float(np.sum(chips[idx_2_lo:idx_12_hi + 1])) * inv_tot
            cdf = np.cumsum(chips) / tot
            c15 = grid[int(min(bins - 1, np.searchsorted(cdf, 0.15)))]
            c85 = grid[int(min(bins - 1, np.searchsorted(cdf, 0.85)))]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
            if idx_2_lo < bins - 1:
                up_sl = chips[idx_2_lo:]
                if float(np.sum(up_sl)) >= tot * 0.10:
                    peak_up[i] = grid[idx_2_lo + int(np.argmax(up_sl))]
    return winners, scr, ov05, ov212, peak_up


def causal_mass_smi(H, L, C, np, pd, v98):
    n = len(C)
    rng = np.maximum(H - L, 1e-4)
    e1 = v98.ema(rng, 9)
    e2 = v98.ema(np.nan_to_num(e1, nan=1e-4), 9)
    rat = np.nan_to_num(e1, nan=1.0) / np.maximum(np.nan_to_num(e2, nan=1.0), 1e-6)
    re = v98.ema(rat, 9)
    mi = v98.rsum(np.nan_to_num(re, nan=1.0), 25)
    mi_q90 = pd.Series(mi, dtype=float).rolling(300, min_periods=120).quantile(0.90).clip(24.0, 31.0).fillna(27.0).to_numpy()
    mass_rev = np.zeros(n, dtype=bool)
    armed = False
    for i in range(25, n):
        v = float(mi[i])
        if math.isnan(v):
            continue
        th = float(mi_q90[i])
        if v >= th:
            armed = True
        elif armed and v < (th - 0.5):
            mass_rev[i] = True
            armed = False
    hh14 = v98.hhv(H, 14)
    ll14 = v98.llv(L, 14)
    sp14 = np.nan_to_num(hh14 - ll14, nan=0.0)
    mid14 = 0.5 * np.nan_to_num(hh14 + ll14, nan=C)
    raw_smi = np.where(sp14 > 1e-5, 200.0 * (C - mid14) / np.maximum(sp14, 1e-5), 0.0)
    smi = v98.ema(raw_smi, 3)
    smi_sig = v98.ema(smi, 3)
    smi_p20 = pd.Series(smi, dtype=float).rolling(300, min_periods=120).quantile(0.20).fillna(-40.0).to_numpy()
    smi_turn = np.zeros(n, dtype=bool)
    arm_i = -999
    for i in range(16, n):
        sv = float(smi[i])
        sg = float(smi_sig[i])
        bt = float(smi_p20[i])
        if sv <= bt:
            arm_i = i
        elif arm_i >= 0:
            if (i - arm_i) <= 5 and (sv > bt) and (sv > sg):
                smi_turn[i] = True
                arm_i = -999
            elif (i - arm_i) > 5:
                arm_i = -999
    return mass_rev, smi_turn


def compute_stock_events(code, name, df, raw_map, peer_close_map, capital, float_mv, is_loss, np, pd, v98):
    n = len(df)
    if n < 120:
        return None
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=np.float64)
    H = df["high"].to_numpy(dtype=np.float64)
    L = df["low"].to_numpy(dtype=np.float64)
    C = df["close"].to_numpy(dtype=np.float64)
    V = df["vol"].to_numpy(dtype=np.float64)
    A = df["amount"].to_numpy(dtype=np.float64)
    T_hist = df["turn_hist"].to_numpy(dtype=np.float64) if "turn_hist" in df.columns else np.full(n, np.nan)

    O_raw = np.empty(n, dtype=np.float64)
    H_raw = np.empty(n, dtype=np.float64)
    L_raw = np.empty(n, dtype=np.float64)
    C_raw = np.empty(n, dtype=np.float64)
    for idx_d, d_key in enumerate(dates):
        tup = raw_map.get(str(d_key))
        if tup is not None and tup[3] > 0:
            O_raw[idx_d], H_raw[idx_d], L_raw[idx_d], C_raw[idx_d] = tup
        else:
            O_raw[idx_d], H_raw[idx_d], L_raw[idx_d], C_raw[idx_d] = O[idx_d], H[idx_d], L[idx_d], C[idx_d]

    ref_c1 = v98.ref(C, 1)
    ref_h1 = v98.ref(H, 1)
    ref_c1_raw = v98.ref(C_raw, 1)
    ref_h1_raw = v98.ref(H_raw, 1)
    safe_c1 = np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001)
    safe_c1_raw = np.maximum(np.nan_to_num(ref_c1_raw, nan=0.001), 0.001)

    ret_qfq_1d = C / safe_c1
    ret_raw_1d = C_raw / safe_c1_raw
    is_split_day = np.abs(ret_qfq_1d - ret_raw_1d) > 0.025

    pct = (C - ref_c1) / safe_c1 * 100.0
    prev_pct = v98.ref(pct, 1)
    open_pct = np.where(is_split_day, (O - ref_c1) / safe_c1 * 100.0, (O_raw - ref_c1_raw) / safe_c1_raw * 100.0)

    zt5_px = np.floor(np.nan_to_num(ref_c1_raw) * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
    dt5_px = np.floor(np.nan_to_num(ref_c1_raw) * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0
    st_hit_day = (
        (~is_split_day)
        & (np.nan_to_num(ref_c1_raw) > 0)
        & (
            ((np.abs(C_raw - zt5_px) < 1.5e-3) & (np.abs(H_raw - C_raw) < 1.5e-3))
            | ((np.abs(C_raw - dt5_px) < 1.5e-3) & (np.abs(L_raw - C_raw) < 1.5e-3))
        )
    )
    hist_st_mask = pd.Series(st_hit_day.astype(float)).rolling(25, min_periods=1).max().to_numpy() > 0.5

    zt_px_raw = np.floor(np.nan_to_num(ref_c1_raw) * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
    dt_px_raw = np.floor(np.nan_to_num(ref_c1_raw) * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
    zt_qfq_fallback = (pct >= 9.82) & (np.abs(C - H) <= np.maximum(0.01, C * 0.0015))
    dt_qfq_fallback = (pct <= -9.82) & (np.abs(C - L) <= np.maximum(0.01, C * 0.0015))
    zt = (~hist_st_mask) & np.where(
        is_split_day,
        zt_qfq_fallback,
        (C_raw >= zt_px_raw - 1e-4) & (np.abs(C_raw - H_raw) < 1.5e-3) & (zt_px_raw > 0),
    )
    dt_day = (~hist_st_mask) & np.where(
        is_split_day,
        dt_qfq_fallback,
        (C_raw <= dt_px_raw + 1e-4) & (np.abs(C_raw - L_raw) < 1.5e-3) & (dt_px_raw > 0),
    )
    prev_zt = v98.ref(zt, 1)
    one_word_up = zt & (np.abs(H_raw - L_raw) <= np.maximum(0.01, C_raw * 0.0012))
    not_one_word = ~one_word_up
    dt_ow = dt_day & (np.abs(H_raw - L_raw) <= np.maximum(0.01, C_raw * 0.0012))
    touch_fail = (~hist_st_mask) & (~is_split_day) & (H_raw >= zt_px_raw - 1e-4) & (C_raw < zt_px_raw - 1e-4) & (zt_px_raw > 0)

    last_c_qfq = float(C[-1]) if float(C[-1]) > 0 else 10.0
    cur_fmv = float(float_mv or 50.0)
    hist_fmv_yi = cur_fmv * (C / last_c_qfq)

    fallback_turn = V / max(float(capital or 1.0), 1.0) * 100.0
    turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, fallback_turn)
    ma_v5 = v98.ma(V, 5)
    ma_v20 = v98.ma(V, 20)
    vr5 = V / np.maximum(np.nan_to_num(v98.ref(ma_v5, 1), nan=1.0), 1.0)
    vr20 = V / np.maximum(np.nan_to_num(v98.ref(ma_v20, 1), nan=1.0), 1.0)
    vol_5_vs_prev5 = ma_v5 / np.maximum(np.nan_to_num(v98.ref(ma_v5, 5), nan=1.0), 1.0)
    avg_a20 = v98.ma(A, 20)

    ma5, ma10, ma20, ma60 = v98.ma(C, 5), v98.ma(C, 10), v98.ma(C, 20), v98.ma(C, 60)
    m120 = np.nan_to_num(v98.ma(C, 120), nan=0.0)
    m250 = np.nan_to_num(v98.ma(C, 250), nan=0.0)
    bbi = (v98.ma(C, 3) + v98.ma(C, 6) + v98.ma(C, 12) + v98.ma(C, 24)) / 4.0
    h20, h60, h120 = v98.hhv(H, 20), v98.hhv(H, 60), v98.hhv(H, 120)
    h250 = pd.Series(H, dtype=float).rolling(250, min_periods=60).max().to_numpy()
    l250 = pd.Series(L, dtype=float).rolling(250, min_periods=60).min().to_numpy()
    pos_250 = np.clip(np.nan_to_num((C - l250) / np.maximum(h250 - l250, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    llv60 = v98.llv(L, 60)
    gain60 = (C - llv60) / np.maximum(np.nan_to_num(llv60, nan=0.001), 0.001) * 100.0
    ret5d = (C / np.maximum(np.nan_to_num(v98.ref(C, 5), nan=0.001), 0.001) - 1.0) * 100.0

    mkt_daily = {}
    abv_m20_arr = (~np.isnan(ma20)) & (C >= ma20)
    for i_m in range(25, n):
        d_m = str(dates[i_m])
        if d_m < "2019-12-15" or bool(hist_st_mask[i_m]):
            continue
        p_zt = 1 if bool(prev_zt[i_m]) else 0
        p_ret = float(pct[i_m]) if (p_zt and not math.isnan(float(pct[i_m]))) else 0.0
        mkt_daily[d_m] = (
            1,
            1 if bool(abv_m20_arr[i_m]) else 0,
            1 if bool(zt[i_m]) else 0,
            1 if bool(dt_day[i_m]) else 0,
            1 if bool(touch_fail[i_m]) else 0,
            p_zt,
            round(p_ret, 3),
        )

    zt_f = zt.astype(float)
    zt_cnt20_inc = pd.Series(zt_f).rolling(20, min_periods=1).sum().to_numpy()
    zt_cnt90_prev = pd.Series(zt_f).shift(1).rolling(90, min_periods=1).sum().fillna(0.0).to_numpy()
    touch_fail_cnt15 = pd.Series(touch_fail.astype(float)).shift(1).rolling(15, min_periods=1).sum().fillna(0.0).to_numpy()

    pre25_hi = pd.Series(H, dtype=float).shift(1).rolling(25, min_periods=20).max().to_numpy()
    pre25_lo = pd.Series(L, dtype=float).shift(1).rolling(25, min_periods=20).min().to_numpy()
    pre25_mc = pd.Series(C, dtype=float).shift(1).rolling(25, min_periods=20).mean().to_numpy()
    pre25_amp_pct = (pre25_hi - pre25_lo) / np.maximum(np.nan_to_num(pre25_mc, nan=1.0), 0.01) * 100.0
    pre25_v_std = pd.Series(V, dtype=float).shift(1).rolling(25, min_periods=20).std().to_numpy()
    pre25_v_avg = pd.Series(V, dtype=float).shift(1).rolling(25, min_periods=20).mean().to_numpy()
    pre25_vol_cv = np.nan_to_num(pre25_v_std / np.maximum(np.nan_to_num(pre25_v_avg, nan=1.0), 1.0), nan=1.0)
    vol_spike_25 = V / np.maximum(np.nan_to_num(pre25_v_avg, nan=1.0), 1.0)

    mass_rev, smi_turn = causal_mass_smi(H, L, C, np, pd, v98)

    amp_diff = np.maximum(H - L, 0.001)
    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (O + H + L + C) * 0.25)
    vwap_hold = C >= vwap
    upper_shd = (H - np.maximum(O, C)) / amp_diff
    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr14 = v98.ma(tr1, 14)

    winner, scr, ov05, ov212, chip_up = causal_fixed_grid_chips(O, H, L, C, turn, np, bins=200)

    diff = v98.ema(C, 8) - v98.ema(C, 13)
    dea = v98.ema(diff, 5)
    rsv = (C - v98.llv(L, 8)) / np.maximum(np.nan_to_num(v98.hhv(H, 8) - v98.llv(L, 8), nan=0.001), 0.001) * 100.0
    k1 = v98.tdx_sma(rsv, 3, 1)
    d1 = v98.tdx_sma(k1, 3, 1)
    high_open_dump = (~zt) & (open_pct >= 3.5) & (C < vwap) & ((H - C) / np.maximum(H, 0.001) >= 0.025)
    l1 = C >= ma60
    l2 = C >= bbi
    good_vol = (C > O) & vwap_hold & (turn < 15.0) & (upper_shd < 0.35) & (vr5 < 6.0)
    vol_hot = (~zt) & ((turn >= 18.0) | ((vr5 >= 4.0) & (~good_vol)))
    vol_shrink = (A >= 1e8) & (~vol_hot) & (vr20 < 0.85)
    l3 = (zt | (A >= 1e8)) & (~vol_hot) & (~vol_shrink)
    l4 = zt | ((C >= vwap) & (upper_shd < 0.40) & (L >= ref_c1 * 0.96) & (~high_open_dump))
    l5 = diff >= dea
    l6 = k1 >= d1
    lights = l1.astype(int) + l2.astype(int) + l3.astype(int) + l4.astype(int) + l5.astype(int) + l6.astype(int)
    lights_up = lights > np.nan_to_num(v98.ref(lights.astype(float), 1), nan=0.0)

    pos_flow = np.where(H > L, ((C - L) - (H - C)) / amp_diff, np.where(C >= ref_c1, 1.0, -1.0))
    vwap_flow = np.where(H > L, np.clip((C - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(C >= ref_c1, 1.0, -1.0))
    net_flow = pos_flow * 0.6 + vwap_flow * 0.4
    zj_raw = v98.rsum(net_flow * V, 10) / np.maximum(np.nan_to_num(v98.rsum(V, 10), nan=1.0), 1.0) * 100.0
    zj_flow = v98.ema(np.nan_to_num(zj_raw, nan=0.0), 3)
    zj_ma = v98.ema(zj_flow, 8)

    if peer_close_map:
        peer_raw = np.array([peer_close_map.get(d, np.nan) for d in dates], dtype=np.float64)
        peer_c = pd.Series(peer_raw).ffill(limit=5).to_numpy(dtype=np.float64)
        peer_valid = (~np.isnan(peer_c)) & (peer_c > 0) & (np.nan_to_num(v98.ref(peer_c, 1)) > 0)
        peer_pct = np.where(peer_valid, (peer_c - v98.ref(peer_c, 1)) / np.maximum(np.nan_to_num(v98.ref(peer_c, 1), nan=0.001), 0.001) * 100.0, 0.0)
    else:
        peer_c = np.ones(n, dtype=np.float64)
        peer_valid = np.zeros(n, dtype=bool)
        peer_pct = np.zeros(n, dtype=np.float64)

    peer_ratio = np.where(peer_valid & (peer_c > 0), C / np.maximum(peer_c, 0.001) * 1000.0, 1.0)
    rs_peer = (peer_ratio / np.maximum(np.nan_to_num(v98.ma(peer_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    alpha_id = pct - peer_pct

    def _min_above(arrs, thresh):
        out = np.full(n, 999999.0, dtype=np.float64)
        for a in arrs:
            ac = np.nan_to_num(a, nan=-1.0)
            out = np.minimum(out, np.where(ac > thresh, ac, 999999.0))
        return out

    m_hard = _min_above([m120, m250, h60, h120, chip_up], C * 1.005)
    m_soft = _min_above([ma60, h20], C * 1.038)
    m_res = np.minimum(m_hard, m_soft)
    eff_res_dist = np.where(m_res < 900000.0, (m_res - C) / np.maximum(C, 0.001) * 100.0, 15.0)
    big_press = (
        ((m120 > C) & (m120 < v98.ref(m120, 5)) & ((m120 - C) < atr14 * 1.2))
        | ((m250 > C) & (m250 < v98.ref(m250, 5)) & ((m250 - C) < atr14 * 1.2))
    )
    eff_brk_bar = (C < O) & ((pct <= -2.0) | ((C < bbi * 0.982) & (vr5 >= 1.35)))
    brk = v98.cross(bbi, C) & eff_brk_bar
    nuke = (ref_c1 >= v98.ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)
    bad_risk = brk | nuke | touch_fail | high_open_dump

    bars_ok = (np.arange(n) >= 65) & (~hist_st_mask)
    liq_v34 = (np.nan_to_num(avg_a20, nan=0.0) >= 5e7) & (A >= 4e7) & (C_raw >= 2.5) & (~bad_risk)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))

    gap_pct = np.where(
        is_split_day,
        np.where(np.nan_to_num(ref_h1) > 0, (O / np.maximum(np.nan_to_num(ref_h1, nan=0.001), 0.001) - 1.0) * 100.0, 0.0),
        np.where(np.nan_to_num(ref_h1_raw) > 0, (O_raw / np.maximum(np.nan_to_num(ref_h1_raw, nan=0.001), 0.001) - 1.0) * 100.0, 0.0),
    )
    no_fill_gap = np.where(is_split_day, L >= np.nan_to_num(ref_h1, nan=0.0) * 0.9995, L_raw >= np.nan_to_num(ref_h1_raw, nan=0.0) * 0.9995)

    # A组: 三大外部选股模型原版
    ma_bull = (~np.isnan(ma20)) & (C >= ma5) & (ma5 > ma10) & (ma10 > ma20)
    sig_ext1_stp = bars_ok & (hist_fmv_yi <= 150.0) & (zt_cnt20_inc >= 1.0) & ma_bull & (turn >= 0.5) & (turn <= 10.0) & (vol_5_vs_prev5 >= 1.05)
    sig_ext2_alpha = bars_ok & zt & not_one_word & (pre25_amp_pct <= 22.0) & (pre25_vol_cv <= 0.45) & (vol_spike_25 >= 2.5)
    bias20 = (C - np.nan_to_num(ma20, nan=C)) / np.maximum(np.nan_to_num(ma20, nan=1.0), 0.01) * 100.0
    sig_ext3_gostk = bars_ok & (np.nan_to_num(avg_a20, nan=0.0) >= 4e7) & (mass_rev | smi_turn) & (winner <= 45.0) & (bias20 <= -2.0) & (turn >= 1.0) & (turn <= 10.0)

    # B组: 现行 V41.1 基线
    p1_core_no_press = bars_ok & liq_v34 & zt & not_one_word & (~prev_zt) & (gain60 <= 25.0) & (ov05 <= 15.0) & (turn >= 3.0) & (turn <= 10.0)
    p2_core_no_press = bars_ok & liq_v34 & (~zt) & (gap_pct >= 1.0) & no_fill_gap & (C >= O * 0.98) & (pos_250 <= 50.0) & (winner <= 70.0) & (ov05 <= 12.0) & (turn >= 2.0) & (turn <= 8.0)

    sig_p1_base = p1_core_no_press & (eff_res_dist > 3.0)
    sig_p2_base = p2_core_no_press & (eff_res_dist > 3.0)
    sig_p3_base = bars_ok & liq_v34 & (~zt) & (pos_250 <= 60.0) & (gain60 <= 25.0) & (lights <= 4) & (pct >= -4.0) & (pct <= 4.0) & (ov05 <= 10.0) & (scr >= 14.0) & (ret5d >= -5.0) & (ret5d <= 5.0) & (eff_res_dist > 3.0)
    sig_p4_base = bars_ok & liq_v34 & (~zt) & (~big_press) & (C > O) & vwap_hold & abv_short & (pos_250 <= 60.0) & (gain60 < 38.0) & (pct >= 3.0) & (pct <= 8.5) & (scr >= 14.0) & (lights >= 3) & (lights <= 4) & (vr5 >= 1.05) & (vr5 <= 2.00) & (turn >= 2.0) & (turn <= 6.0) & (eff_res_dist > 3.0)

    _qi_m = (pos_250 <= 55.0) & (gain60 < 35.0) & (winner <= 70.0) & (scr <= 15.0) & (lights >= 3) & (lights <= 4) & (C > O) & vwap_hold & (pct >= 3.6) & (pct <= 9.5) & (turn >= 2.0) & (vr5 >= 1.15) & (vr5 < 2.0) & (upper_shd < 0.20) & abv_short
    _qi_zj = (zj_flow > v98.ref(zj_flow, 1)) & ((zj_flow > zj_ma) | (zj_flow >= 0.0)) & (net_flow >= 0.18)
    _qi_rs = peer_valid & (alpha_id >= 1.0) & (rs_peer > v98.ref(rs_peer, 1))
    _qi_cnt = _qi_m.astype(int) + (_qi_m & _qi_zj).astype(int) + (_qi_m & _qi_rs).astype(int)
    sig_s1a_base = bars_ok & liq_v34 & (~zt) & (~big_press) & (_qi_cnt >= 2) & (eff_res_dist > 3.0)

    # C组: V42.3 数据驱动黄金定案版
    body_pct = (C - O) / np.maximum(O, 0.01) * 100.0
    not_zombie_burst = ~((zt_cnt90_prev < 1.0) & (vr5 > 3.0))
    seal_pure = (body_pct >= 4.0) & (net_flow >= 0.32) & (touch_fail_cnt15 <= 1.0) & (turn <= 9.0) & (alpha_id >= 1.8) & not_zombie_burst
    sig_p1a_pure = sig_p1_base & seal_pure

    liq_quiet = (np.nan_to_num(avg_a20, nan=0.0) >= 4e7) & (A >= 4e7) & (C_raw >= 2.5)
    sig_p1b_quiet = (
        bars_ok & liq_quiet & zt & not_one_word & (~prev_zt)
        & (pre25_amp_pct <= 22.5) & (pre25_vol_cv <= 0.46) & (vol_spike_25 >= 2.3)
        & (turn >= 2.0) & (turn <= 11.5) & (touch_fail_cnt15 <= 1.0) & (eff_res_dist > 3.0)
    )

    not_prev_overheat = np.nan_to_num(prev_pct, nan=0.0) < 5.5
    p2_res_ok = (eff_res_dist > 3.0) | ((eff_res_dist > 1.8) & (turn <= 6.5))
    sig_p2_gold = (
        bars_ok & liq_v34 & (~zt) & (gap_pct >= 0.85) & no_fill_gap & (C >= O * 0.982)
        & (pos_250 <= 52.0) & (winner <= 72.0) & (ov05 <= 12.5) & (turn >= 2.0) & (turn <= 8.0)
        & not_prev_overheat & p2_res_ok
    )

    sig_p3_gold = (
        sig_p3_base & (turn >= 2.2) & (turn <= 8.5) & (hist_fmv_yi <= 220.0)
        & (scr >= 15.0) & (zj_flow >= zj_ma * 0.95)
    )

    sig_p4_gold = sig_p4_base & not_prev_overheat & (lights_up | (zj_flow > v98.ref(zj_flow, 1)))
    sig_s1a_gold = sig_s1a_base & not_prev_overheat & (touch_fail_cnt15 <= 1.0)

    # D组: 反事实风控排雷验证池
    sig_veto_press = (p1_core_no_press | p2_core_no_press) & (eff_res_dist <= 3.0)
    sig_veto_zombie = sig_p3_base & ((turn < 1.6) | (hist_fmv_yi > 250.0))

    r0_v1 = 100.0 - ov05 * 2.5 + np.minimum(eff_res_dist, 12.0) * 1.8 - pos_250 * 0.25 + np.minimum(scr, 24.0) * 0.40
    r0_bonus = seal_pure.astype(float) * 4.0 + sig_p1b_quiet.astype(float) * 4.5 + (zt_cnt90_prev >= 1.0).astype(float) * 2.5
    r0_arr = np.round(r0_v1 + r0_bonus, 1)

    sig_map = {
        "EXT1_STP": sig_ext1_stp, "EXT2_ALPHA": sig_ext2_alpha, "EXT3_GOSTK": sig_ext3_gostk,
        "P1_BASE": sig_p1_base, "P1A_PURE": sig_p1a_pure, "P1B_QUIET": sig_p1b_quiet,
        "P2_BASE": sig_p2_base, "P2_GOLD": sig_p2_gold,
        "P3_BASE": sig_p3_base, "P3_GOLD": sig_p3_gold,
        "P4_BASE": sig_p4_base, "P4_GOLD": sig_p4_gold,
        "S1A_BASE": sig_s1a_base, "S1A_GOLD": sig_s1a_gold,
        "VETO_PRESS": sig_veto_press, "VETO_ZOMBIE": sig_veto_zombie,
    }

    last_i = n - 1
    latest_picks = []
    if last_i >= 65:
        c_last = float(C_raw[last_i])
        d_last = str(dates[last_i])
        for pk in MAIN_POOLS:
            if bool(sig_map[pk][last_i]):
                cfg_p = POOL_ENTRY_CFG[pk]
                lo_px = round(c_last * (1.0 + cfg_p["lo"] / 100.0), 2)
                hi_px = round(c_last * (1.0 + cfg_p["hi"] / 100.0), 2)
                latest_picks.append({
                    "p": pk, "c": code, "nm": name, "dt": d_last,
                    "cl": round(c_last, 2), "pct": round(float(pct[last_i]), 2),
                    "tn": round(float(turn[last_i]), 1), "fmv": round(float(hist_fmv_yi[last_i]), 0),
                    "r0": float(r0_arr[last_i]), "res": round(float(eff_res_dist[last_i]), 1),
                    "band": f"{lo_px:.2f}~{hi_px:.2f}",
                    "ls": 1 if is_loss else 0,
                })

    events = []
    k_counts = {"P2_BASE": {}, "P2_GOLD": {}, "P4_BASE": {}}
    yrs_seen = set(d[:4] for d in dates if len(d) >= 4)
    ls_flag = 1 if is_loss else 0

    for pk in ALL_POOLS:
        cfg = POOL_ENTRY_CFG[pk]
        sk_band = cfg.get("skip_band")
        idxs = np.where(sig_map[pk])[0]
        for i in idxs:
            t1 = int(i) + 1
            if t1 >= n - 1:
                continue
            d_t0 = str(dates[i])
            d_t1 = str(dates[t1])
            if d_t1 < "2020-01-01":
                continue
            if bool(one_word_up[t1]):
                continue
            try:
                dt_obj = datetime.date.fromisoformat(d_t1[:10])
                iso_dow = dt_obj.isoweekday()
            except Exception:
                continue
            if iso_dow not in cfg["wds"]:
                continue
            op_pct = float(open_pct[t1])
            if pk in k_counts and (cfg["lo"] <= op_pct <= cfg["hi"]):
                k_counts[pk][d_t1] = k_counts[pk].get(d_t1, 0) + 1
            if not (cfg["lo"] <= op_pct <= cfg["hi"]):
                continue
            if sk_band is not None and (sk_band[0] < op_pct < sk_band[1]):
                continue
            buy_px = float(O[t1])
            if buy_px <= 0:
                continue
            tm_flag = 1 if ((dt_obj.month == 1 and dt_obj.day >= 18) or (dt_obj.month == 4 and dt_obj.day >= 12)) else 0
            res_list = []
            for ex_cfg in EXIT_PROFILES:
                r1, r2, hd, ex_idx = simulate_exit_one(O, H, L, C, ma5, zt, dt_ow, t1, buy_px, ex_cfg)
                res_list.append([r1, r2, hd, str(dates[ex_idx])])
            events.append({
                "p": pk, "c": code, "td": d_t0, "ed": d_t1, "r0": float(r0_arr[i]),
                "wd": iso_dow, "ls": ls_flag, "tm": tm_flag, "ex": res_list,
            })

    return {
        "bars": n,
        "years": sorted(yrs_seen),
        "events": events,
        "k_counts": k_counts,
        "latest_picks": latest_picks,
        "mkt_daily": mkt_daily,
    }


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0, workers=28):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f"🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 腾讯3段重叠拼接真7年(2020-2026) + CRC32零重票...", flush=True)
    v98.probe_em_once()
    pick_peer_fn = build_full_6y_peer_maps(v98, pd, np)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    seen_codes = set()
    valid_q = []
    loss_cnt = 0
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        code = str(q.get("code", "")).strip()
        if not code or code in seen_codes:
            continue
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not (code.startswith("60") or code.startswith("00")):
            continue
        seen_codes.add(code)
        if bool(q.get("is_loss")):
            loss_cnt += 1
        valid_q.append(q)

    valid_q.sort(key=lambda x: str(x.get("code", "")))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    if shard_total <= 1:
        my_q = valid_q
    else:
        my_q = [q for q in valid_q if (zlib.crc32(str(q["code"]).encode("utf-8")) % shard_total) == shard_idx]
    print(f"📋 分片 {shard_idx}/{shard_total}: 全主板(含财报亏{loss_cnt}只)共 {len(valid_q)} 只 -> 本片确定性分配 {len(my_q)} 只", flush=True)

    all_events = []
    all_latest_picks = []
    k_counts = {"P2_BASE": {}, "P2_GOLD": {}, "P4_BASE": {}}
    mkt_agg = {}
    yr_stock_cnt = {}
    total_bars = 0
    ok_stocks = 0

    def _one(q):
        try:
            df_qfq = fetch_full_6y_kline(q["symbol"], DAYS_FETCH, qfq=True, v98=v98, pd=pd, np=np)
            if df_qfq is None or df_qfq.empty or len(df_qfq) < 120:
                return None
            min_dt_hint = str(df_qfq["date"].iloc[0])
            df_raw = fetch_full_6y_kline(q["symbol"], DAYS_FETCH, qfq=False, v98=v98, pd=pd, np=np, min_date_hint=min_dt_hint)
            raw_map = {}
            if df_raw is not None and (not df_raw.empty):
                for r_row in df_raw.itertuples(index=False):
                    raw_map[str(r_row.date)] = (float(r_row.open), float(r_row.high), float(r_row.low), float(r_row.close))
            peer_map = pick_peer_fn(q.get("float_mv", 50.0))
            return compute_stock_events(
                str(q["code"]).strip(), str(q.get("name", "")), df_qfq, raw_map, peer_map,
                q.get("capital", 1.0), q.get("float_mv", 50.0), bool(q.get("is_loss")), np, pd, v98,
            )
        except Exception:
            return None

    eff_w = max(4, min(int(workers or DEFAULT_WORKERS), 32))
    with ThreadPoolExecutor(max_workers=eff_w) as ex:
        futs = [ex.submit(_one, q) for q in my_q]
        for fut in as_completed(futs):
            out = fut.result()
            if not out:
                continue
            ok_stocks += 1
            total_bars += out["bars"]
            for y in out["years"]:
                if "2020" <= y <= "2026":
                    yr_stock_cnt[y] = yr_stock_cnt.get(y, 0) + 1
            all_events.extend(out["events"])
            all_latest_picks.extend(out.get("latest_picks") or [])
            for pk, dmap in out["k_counts"].items():
                tgt_k = k_counts.setdefault(pk, {})
                for dk, cnt in dmap.items():
                    tgt_k[dk] = tgt_k.get(dk, 0) + cnt
            for dm, tup7 in (out.get("mkt_daily") or {}).items():
                cur = mkt_agg.get(dm)
                if cur is None:
                    mkt_agg[dm] = list(tup7)
                else:
                    for j in range(6):
                        cur[j] += tup7[j]
                    cur[6] = round(cur[6] + tup7[6], 3)

    elapsed = round(time.time() - t0, 1)
    payload = {
        "version": VERSION_TAG,
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "ok_stocks": ok_stocks,
        "total_bars": total_bars,
        "yr_stock_cnt": yr_stock_cnt,
        "elapsed_s": elapsed,
        "k_counts": k_counts,
        "mkt_agg": mkt_agg,
        "latest_picks": all_latest_picks,
        "events": all_events,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条事件 / {elapsed}s", flush=True)
    return out_path


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, "**", "shard_*.json"), recursive=True))
    if not cand_files:
        cand_files = sorted(glob.glob(os.path.join(shards_dir, "shard_*.json")))
    if not cand_files:
        raise FileNotFoundError(f"未在 {shards_dir} 下找到任何 shard_*.json 分片文件！")

    with open(cand_files[0], "r", encoding="utf-8") as fp0:
        head_meta = json.load(fp0)
    shard_ver = str(head_meta.get("version") or "")
    if not shard_ver.startswith("V42"):
        import backtest_v18_wide as legacy_bt
        return legacy_bt.merge_shards_and_report(shards_dir, out_path)

    total_stocks = 0
    total_bars = 0
    max_elapsed = 0.0
    yr_cnt = {}
    k_total = {"P2_BASE": {}, "P2_GOLD": {}, "P4_BASE": {}}
    mkt_total = {}
    all_events = []
    all_latest_picks = []
    seen_ev_keys = set()
    seen_pick_keys = set()

    for fp_path in cand_files:
        with open(fp_path, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        total_stocks += int(d.get("ok_stocks") or 0)
        total_bars += int(d.get("total_bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed_s") or 0.0))
        for y, c in (d.get("yr_stock_cnt") or {}).items():
            yr_cnt[y] = yr_cnt.get(y, 0) + int(c)
        for pk, dmap in (d.get("k_counts") or {}).items():
            tgt = k_total.setdefault(pk, {})
            for dk, cnt in dmap.items():
                tgt[dk] = tgt.get(dk, 0) + int(cnt)
        for dm, arr7 in (d.get("mkt_agg") or {}).items():
            cur = mkt_total.get(dm)
            if cur is None:
                mkt_total[dm] = list(arr7)
            else:
                for j in range(6):
                    cur[j] += int(arr7[j])
                cur[6] = round(float(cur[6]) + float(arr7[6]), 3)
        for ev in (d.get("events") or []):
            ek = (ev["p"], ev["c"], ev["ed"])
            if ek not in seen_ev_keys:
                seen_ev_keys.add(ek)
                all_events.append(ev)
        for pk_item in (d.get("latest_picks") or []):
            pk_key = (pk_item["p"], pk_item["c"], pk_item["dt"])
            if pk_key not in seen_pick_keys:
                seen_pick_keys.add(pk_key)
                all_latest_picks.append(pk_item)

    sent_state = {}
    ice_days = 0
    loss_relay_days = 0
    for dm, a7 in mkt_total.items():
        act, abv20, ztc, dtc, tfc, pztc, pztsum = a7
        if act < 50:
            continue
        br_pct = abv20 / act * 100.0
        bl_pct = (tfc / (ztc + tfc) * 100.0) if (ztc + tfc) >= 8 else 0.0
        pzt_avg = (pztsum / pztc) if pztc >= 5 else 0.5
        is_ice = (dtc >= 15) or (br_pct < 25.0)
        is_lrel = (pzt_avg < -0.5) or (bl_pct >= 42.0)
        if dm >= "2020-01-01":
            if is_ice:
                ice_days += 1
            if is_lrel:
                loss_relay_days += 1
        sent_state[dm] = (is_ice, is_lrel, round(br_pct, 1), dtc, round(bl_pct, 1), round(pzt_avg, 2))

    def _sent_pass(td_str, sent_mode):
        if sent_mode == "NONE" or not td_str or td_str not in sent_state:
            return True
        is_ice, is_lrel = sent_state[td_str][0], sent_state[td_str][1]
        if sent_mode == "NO_LOSS":
            return not is_lrel
        if sent_mode == "WARM_ONLY":
            return (not is_ice) and (not is_lrel)
        return True

    def _extract_trades(pool_key, ex_idx, extra_filter=None):
        cfg = POOL_ENTRY_CFG[pool_key]
        need_k = int(cfg["need_k"])
        k_ref = cfg.get("k_ref")
        kmap = k_total.get(k_ref, {}) if k_ref else {}
        smode = cfg.get("sent", "NONE")
        out = []
        for ev in all_events:
            if ev["p"] != pool_key:
                continue
            if need_k > 0 and kmap.get(ev["ed"], 0) < need_k:
                continue
            if not _sent_pass(ev.get("td", ""), smode):
                continue
            if extra_filter is not None and not extra_filter(ev):
                continue
            ex_row = ev["ex"][ex_idx]
            out.append({
                "p": pool_key, "c": ev["c"], "td": ev.get("td", ""), "ed": ev["ed"], "xd": ex_row[3],
                "r0": ev["r0"], "r1": ex_row[0], "r2": ex_row[1],
                "d": ex_row[2], "wd": ev["wd"], "ls": ev.get("ls", 0), "tm": ev.get("tm", 0),
            })
        return out

    lines = []
    W = 152
    lines.append("=" * W)
    lines.append(f"📊 {VERSION_TAG} · 独立新测试链第二轮（真2020-2026完整7年 · 零重票 · 异步情绪总闸 · 五大黄金升级实证总战报）")
    yr_str = " | ".join(f"{y}:{yr_cnt[y]}股" for y in sorted(yr_cnt.keys()))
    lines.append(f"生成时间：{bj_now_str()} | 分片：{len(cand_files)}片 | 全主板(含财报亏warn_only)：{total_stocks}只 | 真7年日K总量：{total_bars:,}根 | 最慢分片：{max_elapsed:.1f}s")
    lines.append(f"年度覆盖：{yr_str}")
    lines.append(f"全主板T0情绪温度统计(2020-2026)：共识别 E1退潮冰点日 {ice_days} 天 · E2接力亏钱日 {loss_relay_days} 天（P2冰点照常亮剑，P3/P4/S1A自动熔断避险）")
    lines.append("=" * W)

    max_pick_dt = max((x["dt"] for x in all_latest_picks), default="无")
    latest_only = [x for x in all_latest_picks if x["dt"] == max_pick_dt]
    latest_sent = sent_state.get(max_pick_dt)
    sent_banner = ""
    if latest_sent:
        ice_tag = "❄️冰点" if latest_sent[0] else "☀️正常"
        rel_tag = "⚠️接力亏钱" if latest_sent[1] else "🔥接力良性"
        sent_banner = f" | T0情绪：MA20广度={latest_sent[2]}% 跌停={latest_sent[3]}家 炸板率={latest_sent[4]}% 昨板溢价={latest_sent[5]:+.2f}% [{ice_tag}/{rel_tag}]"
    lines.append("")
    lines.append(f"🎯 【模块零 · 最新收盘截面 ({max_pick_dt}{sent_banner}) 外部三模型 vs V42.3黄金融合真实选股清单（零重票 Top12）】")
    for show_pk in ["EXT1_STP", "EXT2_ALPHA", "EXT3_GOSTK", "P1A_PURE", "P1B_QUIET", "P2_GOLD", "P3_GOLD", "P4_GOLD", "S1A_GOLD"]:
        p_hits = sorted([x for x in latest_only if x["p"] == show_pk], key=lambda z: z["r0"], reverse=True)
        sm = POOL_ENTRY_CFG[show_pk]["sent"]
        gate_note = " [🛡️T0情绪总闸提示：次日控仓/观望]" if (not _sent_pass(max_pick_dt, sm)) else ""
        if not p_hits:
            lines.append(f"• {POOL_ENTRY_CFG[show_pk]['cn']:<17} (共  0只){gate_note}: 当日收盘无满足严苛门槛标的")
        else:
            top_s = " | ".join(
                f"{x['c']} {x['nm']}({'⚠️亏 ' if x['ls'] else ''}收{x['cl']} 涨{x['pct']:+.1f}% 换{x['tn']}% 市值{int(x['fmv'])}亿 距压{x['res']}% R0={x['r0']} 买带[{x['band']}])"
                for x in p_hits[:12]
            )
            lines.append(f"• {POOL_ENTRY_CFG[show_pk]['cn']:<17} (共{len(p_hits):>3}只){gate_note}: {top_s}")

    default_ex_map = {
        "EXT1_STP": "PLAIN_3D", "EXT2_ALPHA": "PLAIN_3D", "EXT3_GOSTK": "SW5_MA5_H35",
        "P1_BASE": "E4_2D_TP5", "P1A_PURE": "E4_2D_TP5", "P1B_QUIET": "E4_2D_TP5",
        "P2_BASE": "E4_2D_TP5", "P2_GOLD": "E4_2D_TP5",
        "P3_BASE": "SW5_MA5_H35", "P3_GOLD": "SW5_MA5_H35",
        "P4_BASE": "SW5_MA5_H35", "P4_GOLD": "SW5_MA5_H35",
        "S1A_BASE": "SW5_MA5_H35", "S1A_GOLD": "SW5_MA5_H35",
        "VETO_PRESS": "E4_2D_TP5", "VETO_ZOMBIE": "SW5_MA5_H35",
    }

    lines.append("")
    lines.append("🔥 【模块一 · 2020~2026 完整7年全矩阵对比：外部三模型 vs 现行V41基线 vs V42.3黄金定案（训练20-23 vs 盲测24-26）】")
    hdr1 = f"{'策略池':<18} | {'退出纪律':<12} | {'样本':>5} | {'1x胜(W下)':>11} | {'1x均盈':>6} | {'1xPF':>4} | {'训20-23胜/均':>13} | {'盲24-26胜/均':>13} | {'2x均盈':>6} | {'深套≥8%':>6} | {'3仓总盈':>8} | {'3仓回撤':>7} | {'卡玛':>5} | {'正年':>4}"
    lines.append(hdr1)
    lines.append("-" * len(hdr1))

    pool_grid = {}
    for pk in ALL_POOLS:
        pool_grid[pk] = {}
        for ei, ex_cfg in enumerate(EXIT_PROFILES):
            trs = _extract_trades(pk, ei)
            st1 = calc_stats_pure(trs, "r1")
            st2 = calc_stats_pure(trs, "r2")
            pf3 = sim_portfolio_pure(trs, slots=3, key_ret="r1")
            pf2 = sim_portfolio_pure(trs, slots=2, key_ret="r1")
            pf3_2x = sim_portfolio_pure(trs, slots=3, key_ret="r2")
            pool_grid[pk][ex_cfg["key"]] = {"ex": ex_cfg, "st1": st1, "st2": st2, "pf3": pf3, "pf2": pf2, "pf3_2x": pf3_2x, "trs": trs}

    for pk in MAIN_POOLS:
        cand_keys = [default_ex_map[pk]]
        for k_alt in ("E4_2D_TP5", "SW5_MA5_H35"):
            if k_alt not in cand_keys:
                cand_keys.append(k_alt)
        for ex_k in cand_keys:
            rec = pool_grid[pk][ex_k]
            st1, st2, pf3 = rec["st1"], rec["st2"], rec["pf3"]
            tr_str = f"{st1['tr_win']:>4.1f}%/{st1['tr_avg']:>+5.2f}"
            bl_str = f"{st1['bl_win']:>4.1f}%/{st1['bl_avg']:>+5.2f}"
            lines.append(
                f"{POOL_ENTRY_CFG[pk]['cn']:<17} | {ex_k:<12} | {st1['n']:>5} | "
                f"{st1['win']:>4.1f}%({st1['wlo']:>4.1f}) | {st1['avg']:>+6.2f} | {st1['pf']:>4.2f} | "
                f"{tr_str:>13} | {bl_str:>13} | {st2['avg']:>+6.2f} | {st1['deep8']:>5.1f}% | "
                f"{pf3['tot']:>+7.1f}% | {pf3['dd']:>+6.1f}% | {pf3['calmar']:>5.2f} | {pf3['pos_y']:>4}"
            )
        lines.append("-" * len(hdr1))

    lines.append("")
    lines.append("🔬 【模块二 · V42.3 五大外科手术前后逐线净增益 & 反事实被拒池吃面率验证】")
    for base_k, base_ex, gold_k, gold_ex in [
        ("P1_BASE",    "E4_2D_TP5",   "P1A_PURE",  "E4_2D_TP5"),
        ("EXT2_ALPHA", "PLAIN_3D",    "P1B_QUIET", "E4_2D_TP5"),
        ("P2_BASE",    "SW5_MA5_H35", "P2_GOLD",   "E4_2D_TP5"),
        ("P3_BASE",    "SW5_MA5_H35", "P3_GOLD",   "SW5_MA5_H35"),
        ("P4_BASE",    "SW5_MA5_H35", "P4_GOLD",   "SW5_MA5_H35"),
        ("S1A_BASE",   "SW5_MA5_H35", "S1A_GOLD",  "SW5_MA5_H35"),
    ]:
        rb = pool_grid[base_k][base_ex]
        rg = pool_grid[gold_k][gold_ex]
        d_win = round(rg["st1"]["win"] - rb["st1"]["win"], 1)
        d_avg = round(rg["st1"]["avg"] - rb["st1"]["avg"], 2)
        d_bl = round(rg["st1"]["bl_avg"] - rb["st1"]["bl_avg"], 2)
        lines.append(
            f"• {POOL_ENTRY_CFG[base_k]['cn']}[{base_ex}] -> {POOL_ENTRY_CFG[gold_k]['cn']}[{gold_ex}]: "
            f"N={rb['st1']['n']}->{rg['st1']['n']} | 胜率 {rb['st1']['win']}%->{rg['st1']['win']}% ({d_win:+.1f}pp) | "
            f"均盈 {rb['st1']['avg']:+.2f}%->{rg['st1']['avg']:+.2f}% ({d_avg:+.2f}%) | "
            f"24-26盲测 {rb['st1']['bl_avg']:+.2f}%->{rg['st1']['bl_avg']:+.2f}% ({d_bl:+.2f}%) | "
            f"3仓总盈 {rb['pf3']['tot']:+.1f}%->{rg['pf3']['tot']:+.1f}% (回撤 {rb['pf3']['dd']}%->{rg['pf3']['dd']}%)"
        )
    for vk, vex in [("VETO_PRESS", "E4_2D_TP5"), ("VETO_ZOMBIE", "SW5_MA5_H35")]:
        rv = pool_grid[vk][vex]["st1"]
        lines.append(
            f"• ⛔ 反事实被拒池 [{POOL_ENTRY_CFG[vk]['cn']}] 若不拦截({vex}): 样本N={rv['n']} | 胜率仅 {rv['win']}% | 均盈 {rv['avg']:+.2f}% (训:{rv['tr_avg']:+.2f}% / 盲:{rv['bl_avg']:+.2f}%) | 深套≥8%={rv['deep8']}%"
        )

    lines.append("")
    lines.append("⚔️ 【模块三 · 10大选股系统 2020~2026 完整7年 T+1 锁槽账户复利终极对决（3仓 & 2仓 · 1x真实摩擦 vs 2x魔鬼摩擦）】")
    weapons = [
        ("W1_外部模型1_短线多头原版",          [("EXT1_STP",   "PLAIN_3D",    1)], None),
        ("W2_外部模型2_Alpha静默原版(3日)",    [("EXT2_ALPHA", "PLAIN_3D",    1)], None),
        ("W3_外部模型3_GoStock原版",           [("EXT3_GOSTK", "SW5_MA5_H35", 1)], None),
        ("W4_现行V41四线基线全系(无情绪闸)",   [("P1_BASE",  "E4_2D_TP5", 5), ("P2_BASE",  "SW5_MA5_H35", 4), ("P3_BASE",  "SW5_MA5_H35", 2), ("P4_BASE",  "SW5_MA5_H35", 1)], None),
        ("W5_现行V41双剑+S1A基线(无情绪闸)",   [("P1_BASE",  "E4_2D_TP5", 5), ("P2_BASE",  "SW5_MA5_H35", 4), ("S1A_BASE", "SW5_MA5_H35", 3)], None),
        ("W6_V42.3黄金三剑(P1A+P1B+P2快刀)",   [("P1A_PURE", "E4_2D_TP5", 6), ("P1B_QUIET","E4_2D_TP5", 5), ("P2_GOLD",  "E4_2D_TP5", 4)], None),
        ("W7_V42.3黄金三剑(P1快刀+P2骑龙)",    [("P1A_PURE", "E4_2D_TP5", 6), ("P1B_QUIET","E4_2D_TP5", 5), ("P2_GOLD",  "SW5_MA5_H35", 4)], None),
        ("W8_V42.3黄金三剑+择时P4主战全系",    [("P1A_PURE", "E4_2D_TP5", 6), ("P1B_QUIET","E4_2D_TP5", 5), ("P2_GOLD",  "E4_2D_TP5", 4), ("P4_GOLD",  "SW5_MA5_H35", 2)], None),
        ("W9_V42.3全满贯(P1AB+P2+S1A+P4+P3)",  [("P1A_PURE", "E4_2D_TP5", 6), ("P1B_QUIET","E4_2D_TP5", 5), ("P2_GOLD",  "E4_2D_TP5", 4), ("S1A_GOLD", "SW5_MA5_H35", 3), ("P4_GOLD", "SW5_MA5_H35", 2), ("P3_GOLD", "SW5_MA5_H35", 1)], None),
        ("W10_V42.3黄金三剑(若剔除财报亏对照)",[("P1A_PURE", "E4_2D_TP5", 6), ("P1B_QUIET","E4_2D_TP5", 5), ("P2_GOLD",  "E4_2D_TP5", 4)], lambda x: x.get("ls", 0) == 0),
    ]

    w8_all_trs = []
    summary_weapon_lines = []
    for wname, specs, flt_fn in weapons:
        merged_trs = []
        prio_map = {}
        seen_c_ed = set()
        for pk, ex_k, pr in sorted(specs, key=lambda s: s[2], reverse=True):
            prio_map[pk] = pr
            src_trs = pool_grid[pk][ex_k]["trs"]
            if flt_fn is not None:
                src_trs = [x for x in src_trs if flt_fn(x)]
            for tr_item in src_trs:
                ced = (tr_item["c"], tr_item["ed"])
                if ced not in seen_c_ed:
                    seen_c_ed.add(ced)
                    merged_trs.append(tr_item)
        if wname == "W8_V42.3黄金三剑+择时P4主战全系":
            w8_all_trs = list(merged_trs)
        pfn = lambda x, pm=prio_map: (pm.get(x["p"], 0), x["r0"])
        pf3 = sim_portfolio_pure(merged_trs, slots=3, key_ret="r1", prio_fn=pfn)
        pf2 = sim_portfolio_pure(merged_trs, slots=2, key_ret="r1", prio_fn=pfn)
        pf3_2x = sim_portfolio_pure(merged_trs, slots=3, key_ret="r2", prio_fn=pfn)
        st1 = calc_stats_pure(merged_trs, "r1")
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in sorted(pf3["yearly"].items()))
        lines.append(
            f"• {wname:<33} | 成交{pf3['exec_n']:>4}笔(实胜{pf3['exec_win']:>4.1f}%/训胜{st1['tr_win']:>4.1f}%/盲胜{st1['bl_win']:>4.1f}%) | "
            f"3仓总盈{pf3['tot']:>+8.1f}% (年化{pf3['ann']:>+5.1f}% 回撤{pf3['dd']:>+6.1f}% 卡玛{pf3['calmar']:>4.2f} {pf3['pos_y']}正 连亏{pf3['max_ls']}) || "
            f"2仓{pf2['tot']:>+8.1f}%(回撤{pf2['dd']:>+6.1f}%) || 2x摩擦3仓{pf3_2x['tot']:>+7.1f}%"
        )
        lines.append(f"    └─ 3仓逐年(2020~2026)：{yr_s}")
        summary_weapon_lines.append(
            f"- **{wname}**：3仓总盈 `{pf3['tot']:+.1f}%`（年化 `{pf3['ann']:+.1f}%` · 回撤 `{pf3['dd']}%` · 卡玛 `{pf3['calmar']}` · `{pf3['pos_y']}`年正 · 24-26盲测胜率 `{st1['bl_win']}%`）"
        )

    lines.append("")
    lines.append("🛡️ 【模块四 · ⚠️财报亏 warn_only 7年全周期分层实证（正常盈利股 vs 常态月财报亏股 vs 1月下/4月中下雷窗）】")
    tr_norm = [x for x in w8_all_trs if x.get("ls", 0) == 0]
    tr_loss_ok = [x for x in w8_all_trs if x.get("ls", 0) == 1 and x.get("tm", 0) == 0]
    tr_loss_tm = [x for x in w8_all_trs if x.get("ls", 0) == 1 and x.get("tm", 0) == 1]
    for lbl, sub in [
        ("正常盈利主板股 (ls=0)", tr_norm),
        ("⚠️财报亏股·非财报雷月 (warn_only)", tr_loss_ok),
        ("⚠️财报亏股·1月下/4月中下雷窗", tr_loss_tm),
    ]:
        s_sub = calc_stats_pure(sub, "r1")
        lines.append(
            f"• {lbl:<32} | 样本N={s_sub['n']:>4} | 1x胜率 {s_sub['win']:>4.1f}% (W下界{s_sub['wlo']:>4.1f}%) | "
            f"均盈 {s_sub['avg']:>+6.2f}% (训20-23:{s_sub['tr_avg']:>+5.2f}% / 盲24-26:{s_sub['bl_avg']:>+5.2f}%) | 深套≥8%={s_sub['deep8']:>4.1f}%"
        )

    lines.append("")
    lines.append("=" * W)
    lines.append("✅ V42.3 完整7年(2020-2026)黄金定案验证战报生成完毕！请直接复制发回委员会，确认胜出冠军组合后一键写入正式选股驾驶舱！")
    report_txt = "\n".join(lines)

    seen_abs = set()
    for target_p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, NEWCHAIN_REPORT_OUT):
        ap = os.path.abspath(target_p)
        if ap in seen_abs:
            continue
        seen_abs.add(ap)
        t_dir = os.path.dirname(ap)
        if t_dir:
            os.makedirs(t_dir, exist_ok=True)
        with open(ap, "w", encoding="utf-8") as fp:
            fp.write(report_txt)

    summary_lines = [
        f"## 📊 {VERSION_TAG} 真7年(2020-2026)全周期 · 三模型选股 + 黄金融合总战报摘要",
        f"- 生成时间：{bj_now_str()} | 最新选股截面：`{max_pick_dt}` | 合并分片：{len(cand_files)}片 | 全主板：{total_stocks}只 | 真7年日K：`{total_bars:,}`根",
        "",
        "### ⚔️ 10大选股系统 2020~2026 3仓锁槽战绩速览",
    ] + summary_weapon_lines
    summary_txt = "\n".join(summary_lines) + "\n"
    for sum_p in ("docs/backtest_t1_6y_summary.txt", "backtest_t1_6y_summary.txt"):
        s_dir = os.path.dirname(os.path.abspath(sum_p))
        if s_dir:
            os.makedirs(s_dir, exist_ok=True)
        with open(sum_p, "w", encoding="utf-8") as fp:
            fp.write(summary_txt)

    print(report_txt, flush=True)
    return report_txt


def parse_args():
    p = argparse.ArgumentParser(description="V42.3 独立新测试链 20分片真7年(2020-2026)回测引擎")
    p.add_argument("--shard-idx", "--shard", dest="shard_idx", type=int, default=None)
    p.add_argument("--shard-total", "--shards", dest="shard_total", type=int, default=20)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--merge", action="store_true")
    p.add_argument("--shards-dir", "--out-dir", dest="shards_dir", type=str, default=DEFAULT_SHARDS_DIR)
    p.add_argument("--out", "--report", dest="out_path", type=str, default=DEFAULT_REPORT_OUT)
    p.add_argument("--max-stocks", type=int, default=int(os.environ.get("BT_MAX_STOCKS", "0")))
    args, _unknown = p.parse_known_args()
    if args.shard_idx is None and os.environ.get("SHARD_IDX", "").strip() != "":
        args.shard_idx = int(os.environ["SHARD_IDX"])
    if os.environ.get("SHARD_TOTAL", "").strip() != "":
        args.shard_total = int(os.environ["SHARD_TOTAL"])
    return args


def main():
    args = parse_args()
    if args.merge:
        merge_shards_and_report(args.shards_dir, args.out_path)
    elif args.shard_idx is not None:
        run_shard_worker(args.shard_idx, args.shard_total, args.shards_dir, max_stocks=args.max_stocks, workers=args.workers)
    else:
        run_shard_worker(0, 1, args.shards_dir, max_stocks=args.max_stocks, workers=args.workers)
        merge_shards_and_report(args.shards_dir, args.out_path)


if __name__ == "__main__":
    main()
