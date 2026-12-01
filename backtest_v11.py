import datetime
import json
import math
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import core_v98 as v98

HTML_OUT = "docs/backtest.html"
JSON_OUT = "docs/backtest.json"

BT_DAYS = int(os.environ.get("BT_DAYS", "520") or 520)
BT_SAMPLE_SIZE = int(os.environ.get("BT_SAMPLE_SIZE", "320") or 320)
BT_FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or 0.20)
BT_WORKERS = int(os.environ.get("BT_WORKERS", "8") or 8)
BT_SEED = int(os.environ.get("BT_SEED", "20261201") or 20261201)
BT_MV_MIN = float(os.environ.get("MV_MIN", "15.0") or 15.0)
BT_MV_MAX = float(os.environ.get("MV_MAX", "500.0") or 500.0)

ENGINE_ORDER = ["KW_RES", "DRAGON", "T_SWING", "KW_START", "SLOW_BULL", "KW_SEED"]
# V12.0 聚焦已验证正期望的双核主力（关键词共振 + 低位龙头），剔除拖后腿的 T_SWING
DUAL_CORE_ENGINES = {"KW_RES", "DRAGON"}


def sample_mainboard_universe(sample_size=320, mv_min=15.0, mv_max=500.0, seed=20261201):
    """分层抽样沪深主板 15~500 亿代表性股票池（覆盖小/中/大盘，剔除 ST/退/低价股）"""
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)

    buckets = {"small": [], "mid": [], "large": []}
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q.get("close", 0.0) < 2.5 or q.get("prev_close", 0.0) <= 0:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if mv < mv_min or mv > mv_max:
            continue
        if mv < 50.0:
            buckets["small"].append(q)
        elif mv < 150.0:
            buckets["mid"].append(q)
        else:
            buckets["large"].append(q)

    rng = random.Random(seed)
    for k in buckets:
        buckets[k].sort(key=lambda x: x["code"])
        rng.shuffle(buckets[k])

    total_avail = sum(len(v) for v in buckets.values())
    if total_avail <= sample_size:
        picked = buckets["small"] + buckets["mid"] + buckets["large"]
        return picked, total_avail

    n_s = min(len(buckets["small"]), int(round(sample_size * 0.45)))
    n_m = min(len(buckets["mid"]), int(round(sample_size * 0.35)))
    n_l = min(len(buckets["large"]), sample_size - n_s - n_m)
    picked = buckets["small"][:n_s] + buckets["mid"][:n_m] + buckets["large"][:n_l]

    if len(picked) < sample_size:
        used = {x["code"] for x in picked}
        rest = [x for b in ("small", "mid", "large") for x in buckets[b] if x["code"] not in used]
        picked.extend(rest[:sample_size - len(picked)])

    return picked, total_avail


def simulate_stock_bars(q, df, idx_map, peer_name, peer_close_map, fee_pct=0.20, chip_lookback=520):
    """
    V12.0 严格因果逐日回测（零未来函数、真实 T+1 交割）：
    1. 保留旧版 T+1 纪律收益 (ret_t1_rule) 做基准对照
    2. 新增 V12.0「55分批格局法」(ret_rule)：
       - 若首日触止损：双半全部认错止损（绝不扛单）
       - 否则前 50% 按 T+1 橙区止盈/收盘平仓落袋
       - 后 50% 移动防守（若前半已止盈则底线上移至保本价），守 5 日线最多拿 5 个交易日吃主升浪
    """
    if df is None or len(df) < 130:
        return []

    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_close_map,
        peer_name=peer_name,
        capital=q.get("capital", 1e6),
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=False,
        chip_lookback=chip_lookback,
    )

    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s["ma5"]
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]
    dates = s["dates"]

    trades = []
    last_bar_by_eng = {}
    start_i = max(120, n - 420)
    end_i = n - 7

    for i in range(start_i, end_i):
        mkt_is_freeze = bool(s["mkt_freeze"][i])
        mkt_is_diverge = bool(s["mkt_diverge"][i])
        regime = "冰点" if mkt_is_freeze else ("分化" if mkt_is_diverge else "暖盘")
        mb_sim = {"is_freeze": mkt_is_freeze, "is_diverge": mkt_is_diverge}

        r_d = v98.eval_engine_dragon(s, i, is_loss=False, is_low_val=False, market_breadth=mb_sim)
        r_k = v98.eval_engine_keyword(s, i, (True, True, True, True), is_loss=False, is_low_val=False, market_breadth=mb_sim)
        r_s = v98.eval_engine_slow_bull(s, i, is_loss=False, is_low_val=False, pe_ttm=20.0, pb=2.0)
        r_t = v98.eval_engine_tswing(s, i, is_loss=False, is_low_val=False, market_breadth=mb_sim)

        for res in (r_d, r_k, r_s, r_t):
            if not res.get("passed"):
                continue
            pool = res["pool"]
            if pool in last_bar_by_eng and (i - last_bar_by_eng[pool]) <= 3:
                continue

            zones = v98.calc_four_color_zones(s, i, pool, "阻力", is_live_intraday=False, is_quasi_dragon=False)
            sell_lo = float(zones["sell_lo"])
            stop_line = float(zones["stop_line"])

            if pool == "DRAGON":
                o_next = float(O[i + 1])
                zt_next = float(zt_p[i + 1])
                opct_next = float(open_pct[i + 1])
                if o_next <= 0 or (zt_next > 0 and o_next >= zt_next - 1e-4) or opct_next > 6.0 or opct_next < -5.0:
                    continue
                entry = o_next
                k1, k2, k3 = i + 2, i + 3, i + 4
                stop_eff = round(entry * 0.945, 2)
                sell_eff = round(entry * 1.035, 2)
            else:
                entry = float(C[i])
                if entry <= 0:
                    continue
                k1, k2, k3 = i + 1, i + 2, i + 3
                stop_eff = stop_line
                sell_eff = sell_lo

            if k1 + 4 >= n:
                continue

            ret_t1 = (float(C[k1]) / entry - 1.0) * 100.0 - fee_pct
            ret_t2 = (float(C[k2]) / entry - 1.0) * 100.0 - fee_pct
            ret_t3 = (float(C[k3]) / entry - 1.0) * 100.0 - fee_pct
            max_t1 = (float(H[k1]) / entry - 1.0) * 100.0 - fee_pct
            min_t1 = (float(L[k1]) / entry - 1.0) * 100.0 - fee_pct

            # 1) 旧版纯 T+1 纪律模拟（对照基准）
            o1, h1, l1, c1 = float(O[k1]), float(H[k1]), float(L[k1]), float(C[k1])
            hit_stop1 = l1 <= stop_eff
            hit_tp1 = h1 >= sell_eff
            if hit_stop1:
                p_old = min(o1, stop_eff)
            elif hit_tp1:
                p_old = max(o1, sell_eff)
            else:
                p_old = c1
            ret_t1_rule = (p_old / entry - 1.0) * 100.0 - fee_pct

            # 2) V12.0「55分批格局法」模拟（50%冲高锁利 + 50%守5日线/保本线拿3~5日）
            if hit_stop1:
                ret_split = ret_t1_rule
                exit_tag = "T+1止损"
                hold_days = 1
            else:
                p_half1 = max(o1, sell_eff) if hit_tp1 else c1
                r_half1 = (p_half1 / entry - 1.0) * 100.0 - fee_pct
                floor2 = max(stop_eff, entry) if hit_tp1 else stop_eff
                p_half2 = c1
                hold_days = 1
                m5_k1 = float(ma5[k1]) if not np.isnan(ma5[k1]) else 0.0
                if (not hit_tp1) and m5_k1 > 0 and c1 < m5_k1:
                    p_half2 = c1
                    exit_tag = "T+1破5线清"
                else:
                    exit_tag = "5日满期落袋"
                    for step in range(1, 5):
                        kd = k1 + step
                        od, ld, cd = float(O[kd]), float(L[kd]), float(C[kd])
                        m5_d = float(ma5[kd]) if not np.isnan(ma5[kd]) else 0.0
                        hold_days = step + 1
                        if ld <= floor2:
                            p_half2 = min(od, floor2)
                            exit_tag = f"T+{hold_days}{'保本' if hit_tp1 else '止损'}清"
                            break
                        if m5_d > 0 and cd < m5_d:
                            p_half2 = cd
                            exit_tag = f"T+{hold_days}破5线锁利"
                            break
                        p_half2 = cd
                r_half2 = (p_half2 / entry - 1.0) * 100.0 - fee_pct
                ret_split = 0.5 * r_half1 + 0.5 * r_half2

            up_pct = (sell_eff - entry) / entry * 100.0
            dn_pct = (entry - stop_eff) / entry * 100.0
            if dn_pct <= 0.1 or up_pct <= 0.0:
                rr_val = 0.0
            else:
                rr_val = round(up_pct / max(dn_pct, 1.5), 2)

            last_bar_by_eng[pool] = i
            trades.append({
                "date": dates[i],
                "code": q["code"],
                "name": q["name"],
                "pool": pool,
                "hit_word": res.get("hit_word", ""),
                "score": int(res.get("score", 0)),
                "rr": rr_val,
                "res_is_hard": bool(zones.get("res_is_hard", False)),
                "regime": regime,
                "entry": round(entry, 2),
                "sell_target": round(sell_eff, 2),
                "stop_line": round(stop_eff, 2),
                "ret_t1": round(ret_t1, 2),
                "ret_t2": round(ret_t2, 2),
                "ret_t3": round(ret_t3, 2),
                "max_t1": round(max_t1, 2),
                "min_t1": round(min_t1, 2),
                "ret_t1_rule": round(ret_t1_rule, 2),
                "ret_rule": round(ret_split, 2),
                "exit_tag": exit_tag,
                "hold_days": hold_days,
            })

    return trades


def calc_group_metrics(trades):
    cnt = len(trades)
    if cnt == 0:
        return {
            "cnt": 0, "win_t1": 0.0, "avg_t1": 0.0, "pop2": 0.0, "pop3": 0.0,
            "win_rule": 0.0, "avg_rule": 0.0, "avg_t1_rule": 0.0, "pl_ratio": 0.0, "exp_rule": 0.0,
            "win_t2": 0.0, "avg_t2": 0.0, "win_t3": 0.0, "avg_t3": 0.0,
            "max_loss": 0.0, "max_consec_loss": 0, "best_horizon": "样本不足",
        }

    r1 = np.array([t["ret_t1"] for t in trades], dtype=float)
    r2 = np.array([t["ret_t2"] for t in trades], dtype=float)
    r3 = np.array([t["ret_t3"] for t in trades], dtype=float)
    mx1 = np.array([t["max_t1"] for t in trades], dtype=float)
    rrl = np.array([t["ret_rule"] for t in trades], dtype=float)
    r_old = np.array([t["ret_t1_rule"] for t in trades], dtype=float)

    wins_rl = rrl[rrl > 0]
    losses_rl = rrl[rrl <= 0]
    avg_win = float(np.mean(wins_rl)) if len(wins_rl) else 0.0
    avg_loss = float(np.mean(np.abs(losses_rl))) if len(losses_rl) else 0.0
    pl_ratio = round(avg_win / avg_loss, 2) if avg_loss > 1e-6 else (9.99 if avg_win > 0 else 0.0)

    ordered = sorted(trades, key=lambda x: (x["date"], x["code"]))
    max_cl = cur_cl = 0
    for t in ordered:
        if t["ret_rule"] <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0

    avg1, avg2, avg3 = float(np.mean(r1)), float(np.mean(r2)), float(np.mean(r3))
    avg_rl = float(np.mean(rrl))
    avg_old = float(np.mean(r_old))
    cand_h = [("V12分批格局", avg_rl), ("旧T+1纪律", avg_old), ("T+1收盘", avg1), ("T+3收盘", avg3)]
    best_h = max(cand_h, key=lambda x: x[1])[0]

    return {
        "cnt": cnt,
        "win_t1": round(float(np.mean(r1 > 0)) * 100.0, 1),
        "avg_t1": round(avg1, 2),
        "pop2": round(float(np.mean(mx1 >= 2.0)) * 100.0, 1),
        "pop3": round(float(np.mean(mx1 >= 3.0)) * 100.0, 1),
        "win_rule": round(float(np.mean(rrl > 0)) * 100.0, 1),
        "avg_rule": round(avg_rl, 2),
        "avg_t1_rule": round(avg_old, 2),
        "pl_ratio": pl_ratio,
        "exp_rule": round(avg_rl, 2),
        "win_t2": round(float(np.mean(r2 > 0)) * 100.0, 1),
        "avg_t2": round(avg2, 2),
        "win_t3": round(float(np.mean(r3 > 0)) * 100.0, 1),
        "avg_t3": round(avg3, 2),
        "max_loss": round(float(np.min(rrl)), 2),
        "max_consec_loss": int(max_cl),
        "best_horizon": best_h,
    }


def build_equity_curves(trades):
    """按交易日等权聚合 V12狙击手(双核+55分批+剔除分化) vs 双核全天候 vs 各引擎累计收益曲线"""
    all_dates = sorted({t["date"] for t in trades})
    if not all_dates:
        return {"dates": [], "series": {}}

    by_pool_date = {p: {} for p in ENGINE_ORDER}
    by_pool_date["V12_SNIPER"] = {}
    by_pool_date["DUAL_CORE"] = {}
    by_pool_date["OLD_T1_DUAL"] = {}
    for t in trades:
        d = t["date"]
        p = t["pool"]
        by_pool_date[p].setdefault(d, []).append(t["ret_rule"])
        if p in DUAL_CORE_ENGINES:
            by_pool_date["DUAL_CORE"].setdefault(d, []).append(t["ret_rule"])
            by_pool_date["OLD_T1_DUAL"].setdefault(d, []).append(t["ret_t1_rule"])
            if t["regime"] != "分化":
                # 冰点重拳(1.3x) / 暖盘正常(1.0x) / 分化空仓
                w_ret = t["ret_rule"] * (1.3 if t["regime"] == "冰点" else 1.0)
                by_pool_date["V12_SNIPER"].setdefault(d, []).append(w_ret)

    series = {}
    for key in ["V12_SNIPER", "DUAL_CORE", "OLD_T1_DUAL"] + ENGINE_ORDER:
        nav = 1.0
        curve = []
        dmap = by_pool_date[key]
        for d in all_dates:
            rets = dmap.get(d)
            if rets:
                day_ret = float(np.mean(rets)) / 100.0
                nav *= max(0.5, 1.0 + day_ret)
            curve.append(round((nav - 1.0) * 100.0, 2))
        series[key] = curve
    return {"dates": all_dates, "series": series}


def build_auto_diagnosis(sniper_stats, dual_stats, eng_stats, regime_stats):
    notes = []
    if sniper_stats["cnt"] > 0:
        notes.append(
            f"🎯 <b>V12.0 狙击手模式（双核共振+龙头 · 55分批格局 · 分化空仓）</b>：共 {sniper_stats['cnt']} 笔，"
            f"扣费净均益 <b>{sniper_stats['avg_rule']:+.2f}%</b>（旧版纯T+1为 {sniper_stats['avg_t1_rule']:+.2f}%），"
            f"胜率 <b>{sniper_stats['win_rule']}%</b> / 盈亏比 <b>{sniper_stats['pl_ratio']}</b>。"
        )
    if dual_stats["cnt"] > 0:
        notes.append(
            f"⚡ <b>双核全天候（含分化市 · 55分批格局）</b>：共 {dual_stats['cnt']} 笔，"
            f"分批格局均益 <b>{dual_stats['avg_rule']:+.2f}%</b> vs 旧版纯T+1纪律 <b>{dual_stats['avg_t1_rule']:+.2f}%</b>。"
        )

    for p in ("KW_RES", "DRAGON"):
        st = eng_stats.get(p)
        if st and st["cnt"] >= 10:
            notes.append(
                f"🏆 <b>{v98.ENGINE_CN.get(p, p)}</b>：样本 {st['cnt']} 笔，55分批格局均益 <b>{st['avg_rule']:+.2f}%</b>"
                f"（旧T+1 {st['avg_t1_rule']:+.2f}%），盈亏比 <b>{st['pl_ratio']}</b>，最优周期：<b>{st['best_horizon']}</b>。"
            )

    div_st = regime_stats.get("分化")
    ice_st = regime_stats.get("冰点")
    warm_st = regime_stats.get("暖盘")
    if div_st and ice_st and warm_st:
        notes.append(
            f"🌡️ <b>V12 择时对比（55分批均益）</b>：暖盘 {warm_st['avg_rule']:+.2f}% / 分化 {div_st['avg_rule']:+.2f}% / 冰点 <b>{ice_st['avg_rule']:+.2f}%</b>。"
        )
    return notes


HTML_REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V12.0 狙击手波段 · 2年历史回测验真报告</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <script>
    (function fb(u, i){
      if(window.echarts || i >= u.length) return;
      var s = document.createElement("script"); s.src = u[i];
      s.onerror = function(){ fb(u, i + 1); }; document.head.appendChild(s);
    })(["https://cdn.staticfile.net/echarts/5.5.0/echarts.min.js","https://cdn.jsdelivr.net/npm/echarts@5.5.0/echarts.min.js"], 0);
  </script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #090d16; color: #e2e8f0; padding: 10px; }
    .wrap { max-width: 1280px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; background: #0f1624; border: 1px solid #1e293b; border-radius: 14px; padding: 13px 15px; margin-bottom: 10px; }
    h1 { margin: 0; font-size: 18px; color: #facc15; }
    .meta { font-size: 12px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }
    .back-btn { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 9px; padding: 7px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    @media (max-width: 680px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 11px 10px; text-align: center; }
    .kpi.core { border-color: #eab308; background: linear-gradient(135deg, rgba(234,179,8,0.14), #0f1624); }
    .kpi .k { font-size: 11.5px; color: #94a3b8; }
    .kpi .v { font-size: 20px; font-weight: 900; margin-top: 4px; }
    .kpi .s { font-size: 11px; color: #94a3b8; margin-top: 2px; }
    .card { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 13px 14px; margin-bottom: 10px; }
    .card h2 { margin: 0 0 9px 0; font-size: 14.5px; color: #f8fafc; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; }
    .card h2 span { font-size: 11px; color: #94a3b8; font-weight: 500; }
    .diag-list { margin: 0; padding-left: 18px; font-size: 12.8px; line-height: 1.75; color: #e2e8f0; }
    .diag-list li { margin-bottom: 5px; }
    .disclaimer { background: rgba(30,58,138,0.22); border: 1px dashed #3b82f6; color: #bfdbfe; border-radius: 10px; padding: 9px 12px; font-size: 12px; line-height: 1.6; margin-bottom: 10px; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; }
    table { width: 100%; border-collapse: collapse; min-width: 780px; font-size: 12.5px; }
    th, td { padding: 8px 7px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; padding-left: 10px; position: sticky; left: 0; background: #0f1624; }
    th:first-child { background: #141d2e; }
    tr.row-core td { background: rgba(234,179,8,0.10); }
    tr.row-core td:first-child { background: #1a1b16; }
    .up { color: #f87171; font-weight: 700; }
    .dn { color: #4ade80; font-weight: 700; }
    .good { color: #4ade80; font-weight: 800; }
    .warn { color: #fbbf24; font-weight: 700; }
    .bad { color: #f87171; font-weight: 800; }
    .pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; background: #1e293b; color: #38bdf8; }
    #navChart { width: 100%; height: 310px; }
    .grid2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
    @media (max-width: 820px) { .grid2 { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V12.0 狙击手波段 · 2年全主板历史回测验真报告</h1>
        <div class="meta" id="metaTxt">加载中...</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回实战盯盘看板</a>
    </div>

    <div class="disclaimer">
      📌 <b>V12.0 核心升级验真</b>：① 砍掉亏钱的 T_SWING，聚焦双核正期望主力（<b>关键词共振 + 低位龙头</b>）；② 卖出端升级为<b>「55分批格局法」</b>（50%冲高锁利 + 50%守5日线/保本线拿3~5日吃主升浪）；③ 择时端<b>剔除分化电风扇市、冰点1.3x重拳出击</b>（全样本双边扣费 <b><span id="feeDisp">0.20</span>%</b>）。
    </div>

    <div class="kpis" id="kpiRow"></div>

    <div class="card">
      <h2>🧠 V12.0 验真结论（55分批格局 vs 旧版纯T+1） <span>基于本次全样本自动统计</span></h2>
      <ul class="diag-list" id="diagList"></ul>
    </div>

    <div class="card">
      <h2>📊 维度一：V12狙击手 &amp; 六大引擎战绩总表 <span>扣费 0.20% 后真实统计（首行为 V12 狙击手汇总）</span></h2>
      <div class="tbl-box">
        <table>
          <thead>
            <tr>
              <th>引擎 / 模式</th>
              <th>样本数</th>
              <th>T+1冲高≥+2%</th>
              <th>55分批胜率</th>
              <th>V12分批均益</th>
              <th>旧T+1纪律均益</th>
              <th>盈亏比</th>
              <th>T+1收盘均益</th>
              <th>T+3收盘均益</th>
              <th>最大单笔亏/连亏</th>
              <th>最优策略</th>
            </tr>
          </thead>
          <tbody id="engTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>📈 累计模拟收益曲线（金线 = V12狙击手 · 紫虚线 = 旧版纯T+1双核） <span>点击图例可单独开关曲线</span></h2>
      <div id="navChart"></div>
    </div>

    <div class="grid2">
      <div class="card">
        <h2>📏 维度二：赔率（RR）分段验真 <span>双核主力样本（55分批均益）</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>赔率档位</th><th>样本</th><th>冲高≥2%</th><th>分批胜率</th><th>分批均益</th><th>盈亏比</th></tr></thead><tbody id="rrTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>🌡️ 维度三：大盘环境 &amp; 技术分档位验真 <span>双核主力样本（55分批均益）</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>维度切片</th><th>样本</th><th>冲高≥2%</th><th>分批胜率</th><th>分批均益</th><th>旧T+1均益</th></tr></thead><tbody id="sliceTbody"></tbody></table></div>
      </div>
    </div>

    <div class="card">
      <h2>🧾 最近 40 笔历史触发样本明细 <span>对比旧版 T+1 与 V12 分批格局退出结果</span></h2>
      <div class="tbl-box">
        <table>
          <thead>
            <tr><th>信号日</th><th>股票</th><th>引擎 / 关键词</th><th>技分</th><th>大盘</th><th>买入价</th><th>次日最高</th><th>旧T+1收益</th><th>V12分批收益</th><th>分批退出方式</th><th>T+3收盘</th></tr>
          </thead>
          <tbody id="recentTbody"></tbody>
        </table>
      </div>
    </div>
  </div>

<script>
const REPORT = __REPORT_JSON__;
const ENG_CN = {
  V12_SNIPER: "🏆 V12狙击手(双核+55分批+无分化)",
  DUAL_CORE: "⚡ 双核全天候(含分化·55分批)",
  OLD_T1_DUAL: "📉 旧版纯T+1双核(对照基准)",
  KW_RES: "⚡ 关键词共振(右侧·主力)",
  DRAGON: "🚀 低位龙头(主力)",
  T_SWING: "🔄 强势反包(已弃用对照)",
  KW_START: "⚡ 底部启动/破底翻",
  SLOW_BULL: "📈 稳健慢牛(3-5日波段)",
  KW_SEED: "🟡 圆弧大底(3-5日潜伏)",
};
function clsVal(v){ return v > 0 ? "up" : (v < 0 ? "dn" : ""); }
function fmtPct(v){ const n = Number(v || 0); return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`; }

document.getElementById("feeDisp").textContent = Number(REPORT.meta.fee_pct || 0.2).toFixed(2);
document.getElementById("metaTxt").textContent =
  `生成时间：${REPORT.meta.run_ts} ｜ 区间：${REPORT.meta.date_from} ~ ${REPORT.meta.date_to}（${REPORT.meta.days}交易日）｜ 抽样主板：${REPORT.meta.sample_ok}/${REPORT.meta.sample_target}只（全主板有效池${REPORT.meta.universe_total}只）｜ 耗时：${REPORT.meta.elapsed_sec}秒`;

const sn = REPORT.v12_sniper || REPORT.dual_core;
const dc = REPORT.dual_core || REPORT.overall;
document.getElementById("kpiRow").innerHTML = `
  <div class="kpi core"><div class="k">🏆 V12狙击手 55分批扣费均益</div><div class="v ${clsVal(sn.avg_rule)}">${fmtPct(sn.avg_rule)}</div><div class="s">样本 ${sn.cnt} 笔 · 旧T+1 ${fmtPct(sn.avg_t1_rule)}</div></div>
  <div class="kpi core"><div class="k">🏆 V12狙击手 胜率 / 盈亏比</div><div class="v" style="color:#38bdf8;">${sn.win_rule}% / ${sn.pl_ratio}</div><div class="s">次日冲高≥+2% 达 ${sn.pop2}%</div></div>
  <div class="kpi"><div class="k">⚡ 双核全天候(含分化) 均益</div><div class="v ${clsVal(dc.avg_rule)}">${fmtPct(dc.avg_rule)}</div><div class="s">样本 ${dc.cnt} 笔 · 盈亏比 ${dc.pl_ratio}</div></div>
  <div class="kpi"><div class="k">📉 旧版纯T+1双核(对照)</div><div class="v ${clsVal(dc.avg_t1_rule)}">${fmtPct(dc.avg_t1_rule)}</div><div class="s">对比看55分批格局提升幅度</div></div>
`;

document.getElementById("diagList").innerHTML = (REPORT.diagnosis || []).map(x => `<li>${x}</li>`).join("");

const rowEntries = [["V12_SNIPER", sn], ["DUAL_CORE", dc]].concat(Object.entries(REPORT.by_engine || {}));
document.getElementById("engTbody").innerHTML = rowEntries.map(([k, st]) => `
  <tr class="${k === 'V12_SNIPER' ? 'row-core' : ''}">
    <td><b>${ENG_CN[k] || k}</b></td>
    <td>${st.cnt}</td>
    <td class="${st.pop2 >= 45 ? 'good' : ''}">${st.pop2}%</td>
    <td class="${st.win_rule >= 50 ? 'good' : (st.win_rule < 44 ? 'bad' : 'warn')}">${st.win_rule}%</td>
    <td class="${clsVal(st.avg_rule)}">${fmtPct(st.avg_rule)}</td>
    <td class="${clsVal(st.avg_t1_rule)}">${fmtPct(st.avg_t1_rule)}</td>
    <td><b>${st.pl_ratio}</b></td>
    <td class="${clsVal(st.avg_t1)}">${fmtPct(st.avg_t1)}</td>
    <td class="${clsVal(st.avg_t3)}">${fmtPct(st.avg_t3)}</td>
    <td class="dn">${fmtPct(st.max_loss)} / ${st.max_consec_loss}连</td>
    <td><span class="pill">${st.best_horizon}</span></td>
  </tr>
`).join("");

document.getElementById("rrTbody").innerHTML = Object.entries(REPORT.by_rr || {}).map(([k, st]) => `
  <tr>
    <td><b>${k}</b></td><td>${st.cnt}</td><td>${st.pop2}%</td>
    <td>${st.win_rule}%</td><td class="${clsVal(st.avg_rule)}">${fmtPct(st.avg_rule)}</td><td>${st.pl_ratio}</td>
  </tr>
`).join("");

const sliceList = [];
Object.entries(REPORT.by_regime || {}).forEach(([k, st]) => sliceList.push([`大盘·${k}`, st]));
Object.entries(REPORT.by_score || {}).forEach(([k, st]) => sliceList.push([`技术分·${k}`, st]));
document.getElementById("sliceTbody").innerHTML = sliceList.map(([lbl, st]) => `
  <tr>
    <td><b>${lbl}</b></td><td>${st.cnt}</td><td>${st.pop2}%</td>
    <td>${st.win_rule}%</td><td class="${clsVal(st.avg_rule)}">${fmtPct(st.avg_rule)}</td><td class="${clsVal(st.avg_t1_rule)}">${fmtPct(st.avg_t1_rule)}</td>
  </tr>
`).join("");

document.getElementById("recentTbody").innerHTML = (REPORT.recent_trades || []).map(t => `
  <tr>
    <td>${t.date}</td>
    <td><b>${t.name}</b> <span style="color:#64748b;">${t.code}</span></td>
    <td>${ENG_CN[t.pool] || t.pool} · ${t.hit_word}</td>
    <td>${t.score}</td>
    <td>${t.regime}</td>
    <td>${t.entry}</td>
    <td class="${clsVal(t.max_t1)}">${fmtPct(t.max_t1)}</td>
    <td class="${clsVal(t.ret_t1_rule)}">${fmtPct(t.ret_t1_rule)}</td>
    <td class="${clsVal(t.ret_rule)}">${fmtPct(t.ret_rule)}</td>
    <td><span class="pill">${t.exit_tag}</span></td>
    <td class="${clsVal(t.ret_t3)}">${fmtPct(t.ret_t3)}</td>
  </tr>
`).join("");

setTimeout(() => {
  if (typeof echarts === "undefined" || !REPORT.curves || !REPORT.curves.dates.length) return;
  const ch = echarts.init(document.getElementById("navChart"));
  const colors = { V12_SNIPER: "#facc15", DUAL_CORE: "#38bdf8", OLD_T1_DUAL: "#94a3b8", DRAGON: "#f43f5e", KW_RES: "#a855f7", T_SWING: "#64748b", KW_START: "#ec4899", SLOW_BULL: "#22c55e", KW_SEED: "#eab308" };
  const series = Object.entries(REPORT.curves.series).map(([k, arr]) => ({
    name: ENG_CN[k] || k,
    type: "line",
    data: arr,
    showSymbol: false,
    lineStyle: { width: k === "V12_SNIPER" ? 3.2 : (k === "OLD_T1_DUAL" ? 1.6 : 1.8), type: k === "OLD_T1_DUAL" ? "dashed" : "solid", color: colors[k] || "#94a3b8" },
  }));
  ch.setOption({
    backgroundColor: "#0b0e14",
    tooltip: { trigger: "axis", valueFormatter: v => (v > 0 ? "+" : "") + v + "%" },
    legend: { top: 4, textStyle: { color: "#cbd5e1", fontSize: 11 } },
    grid: { left: 48, right: 16, top: 52, bottom: 26 },
    xAxis: { type: "category", data: REPORT.curves.dates, axisLabel: { color: "#64748b", fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { color: "#64748b", fontSize: 10, formatter: "{value}%" }, splitLine: { lineStyle: { color: "#1e293b" } } },
    series,
  });
  window.addEventListener("resize", () => ch.resize());
}, 80);
</script>
</body>
</html>
"""


def render_report(report_obj):
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report_obj, f, ensure_ascii=False, indent=2)
    rep_str = json.dumps(report_obj, ensure_ascii=False).replace("</", "<\\/")
    html = HTML_REPORT_TEMPLATE.replace("__REPORT_JSON__", rep_str)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V12.0 狙击手波段回测报告已生成：{HTML_OUT} 与 {JSON_OUT}", flush=True)


def run_backtest():
    t0 = time.time()
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"🚀 启动 V12.0 狙击手波段2年回测（抽样={BT_SAMPLE_SIZE}只 · K线={BT_DAYS}日 · 摩擦={BT_FEE_PCT}%）", flush=True)

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("❌ 获取上证历史指数失败，退出。", flush=True)
        return
    v98.preload_peer_benchmarks(days=BT_DAYS)

    picked, universe_total = sample_mainboard_universe(
        sample_size=BT_SAMPLE_SIZE, mv_min=BT_MV_MIN, mv_max=BT_MV_MAX, seed=BT_SEED
    )
    print(f"分层抽样完成：{len(picked)} 只（全主板有效池 {universe_total} 只），开始并发拉取腾讯前复权日K并逐日回测...", flush=True)

    all_trades = []
    ok_stocks = 0

    def _worker(q):
        df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
        if df.empty or len(df) < 130:
            return None
        peer_name, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=BT_DAYS)
        return simulate_stock_bars(
            q, df, idx_map, peer_name, peer_map, fee_pct=BT_FEE_PCT, chip_lookback=BT_DAYS
        )

    with ThreadPoolExecutor(max_workers=BT_WORKERS) as ex:
        futs = [ex.submit(_worker, q) for q in picked]
        done_cnt = 0
        for fut in as_completed(futs):
            done_cnt += 1
            res = fut.result()
            if res is not None:
                ok_stocks += 1
                all_trades.extend(res)
            if done_cnt % 50 == 0 or done_cnt == len(picked):
                print(f"  进度：{done_cnt}/{len(picked)} | 有效样本股：{ok_stocks} | 累计信号：{len(all_trades)} 笔", flush=True)

    all_trades.sort(key=lambda x: (x["date"], x["code"]))
    dual_trades = [t for t in all_trades if t["pool"] in DUAL_CORE_ENGINES]
    sniper_trades = [t for t in dual_trades if t["regime"] != "分化"]

    overall = calc_group_metrics(all_trades)
    dual_core = calc_group_metrics(dual_trades)
    v12_sniper = calc_group_metrics(sniper_trades)

    by_engine = {}
    for p in ENGINE_ORDER:
        by_engine[p] = calc_group_metrics([t for t in all_trades if t["pool"] == p])

    slice_src = dual_trades if len(dual_trades) >= 20 else all_trades
    by_rr = {
        "<0.65 (倒挂)": calc_group_metrics([t for t in slice_src if t["rr"] < 0.65]),
        "0.65~0.75 (偏低)": calc_group_metrics([t for t in slice_src if 0.65 <= t["rr"] < 0.75]),
        "0.75~1.20 (正常可博)": calc_group_metrics([t for t in slice_src if 0.75 <= t["rr"] < 1.20]),
        ">=1.20 (高赔率)": calc_group_metrics([t for t in slice_src if t["rr"] >= 1.20]),
    }

    by_regime = {
        "暖盘": calc_group_metrics([t for t in slice_src if t["regime"] == "暖盘"]),
        "分化": calc_group_metrics([t for t in slice_src if t["regime"] == "分化"]),
        "冰点": calc_group_metrics([t for t in slice_src if t["regime"] == "冰点"]),
    }

    by_score = {
        "38~45分": calc_group_metrics([t for t in slice_src if t["score"] < 46]),
        "46~53分": calc_group_metrics([t for t in slice_src if 46 <= t["score"] < 54]),
        "54~65分": calc_group_metrics([t for t in slice_src if t["score"] >= 54]),
    }

    curves = build_equity_curves(all_trades)
    diagnosis = build_auto_diagnosis(v12_sniper, dual_core, by_engine, by_regime)

    date_from = all_trades[0]["date"] if all_trades else "-"
    date_to = all_trades[-1]["date"] if all_trades else "-"
    elapsed = round(time.time() - t0, 1)

    report = {
        "meta": {
            "run_ts": now_str,
            "days": BT_DAYS,
            "sample_target": BT_SAMPLE_SIZE,
            "sample_ok": ok_stocks,
            "universe_total": universe_total,
            "fee_pct": BT_FEE_PCT,
            "date_from": date_from,
            "date_to": date_to,
            "elapsed_sec": elapsed,
        },
        "v12_sniper": v12_sniper,
        "dual_core": dual_core,
        "overall": overall,
        "by_engine": by_engine,
        "by_rr": by_rr,
        "by_regime": by_regime,
        "by_score": by_score,
        "curves": curves,
        "diagnosis": diagnosis,
        "recent_trades": list(reversed(all_trades[-40:])),
    }
    render_report(report)
    print(
        f"🏁 V12.0回测完成！耗时 {elapsed}s | V12狙击手 {v12_sniper['cnt']} 笔(55分批均益: {v12_sniper['avg_rule']:+.2f}%, 旧T+1: {v12_sniper['avg_t1_rule']:+.2f}%, 盈亏比: {v12_sniper['pl_ratio']})",
        flush=True,
    )


if __name__ == "__main__":
    run_backtest()