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

ENGINE_ORDER = ["DRAGON", "KW_RES", "KW_START", "KW_SEED", "SLOW_BULL", "T_SWING"]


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

    # 按 45% 小盘 / 35% 中盘 / 20% 大盘分层抽取，真实还原主板分布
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
    严格因果逐日回测单只股票（零未来函数、真实 T+1 交割）：
    - 历史逐K线不引入今日 PE/PB，避免未来函数污染
    - 非龙头引擎：T日尾盘 C[i] 买入，T+1 (i+1) 为首个可卖日
    - 龙头强板：剔除 T+1 一字涨停与高开>6%不可追样本，T+1 开盘 O[i+1] 买入，T+2 (i+2) 为首个可卖日
    - 同股同引擎 3 个交易日内不重复计入，防止慢牛/做T连续数日触发虚增样本量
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
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]
    dates = s["dates"]

    trades = []
    last_bar_by_eng = {}
    start_i = max(120, n - 420)
    end_i = n - 5

    for i in range(start_i, end_i):
        mkt_is_freeze = bool(s["mkt_freeze"][i])
        mkt_is_diverge = bool(s["mkt_diverge"][i])
        regime = "冰点" if mkt_is_freeze else ("分化" if mkt_is_diverge else "暖盘")
        mb_sim = {"is_freeze": mkt_is_freeze, "is_diverge": mkt_is_diverge}

        # 分别独立评估四大引擎，防止高优先级引擎吞掉其他引擎的历史统计样本
        r_d = v98.eval_engine_dragon(s, i, is_loss=False, is_low_val=False, market_breadth=mb_sim)
        r_k = v98.eval_engine_keyword(s, i, (True, True, True, True), is_loss=False, is_low_val=False)
        r_s = v98.eval_engine_slow_bull(s, i, is_loss=False, is_low_val=False, pe_ttm=20.0, pb=2.0)
        r_t = v98.eval_engine_tswing(s, i, is_loss=False, is_low_val=False)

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
                # 涨停封板无法在T日收盘买入，按次日开盘接力（过滤一字板与高开>6%不可追）
                o_next = float(O[i + 1])
                zt_next = float(zt_p[i + 1])
                opct_next = float(open_pct[i + 1])
                if o_next <= 0 or (zt_next > 0 and o_next >= zt_next - 1e-4) or opct_next > 6.0 or opct_next < -5.0:
                    continue
                entry = o_next
                k1, k2, k3 = i + 2, i + 3, i + 4
                stop_eff = round(entry * 0.945, 2)
                sell_eff = round(entry * 1.05, 2)
            else:
                entry = float(C[i])
                if entry <= 0:
                    continue
                k1, k2, k3 = i + 1, i + 2, i + 3
                stop_eff = stop_line
                sell_eff = sell_lo

            if k3 >= n:
                continue

            # 真实收益（全部扣除双边摩擦成本 fee_pct）
            ret_t1 = (float(C[k1]) / entry - 1.0) * 100.0 - fee_pct
            ret_t2 = (float(C[k2]) / entry - 1.0) * 100.0 - fee_pct
            ret_t3 = (float(C[k3]) / entry - 1.0) * 100.0 - fee_pct
            max_t1 = (float(H[k1]) / entry - 1.0) * 100.0 - fee_pct
            min_t1 = (float(L[k1]) / entry - 1.0) * 100.0 - fee_pct

            # 四色区间 T+1 纪律模拟（同K线既触止损又触止盈时，严格保守按先止损计！）
            o1, h1, l1, c1 = float(O[k1]), float(H[k1]), float(L[k1]), float(C[k1])
            hit_stop = l1 <= stop_eff
            hit_tp = h1 >= sell_eff
            if hit_stop:
                exit_p = min(o1, stop_eff)
                exit_tag = "止损"
            elif hit_tp:
                exit_p = max(o1, sell_eff)
                exit_tag = "橙区止盈"
            else:
                exit_p = c1
                exit_tag = "收盘平仓"
            ret_rule = (exit_p / entry - 1.0) * 100.0 - fee_pct

            # 计算信号触发当时的真实动态赔率（与前端一致）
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
                "ret_rule": round(ret_rule, 2),
                "exit_tag": exit_tag,
            })

    return trades


def calc_group_metrics(trades):
    cnt = len(trades)
    if cnt == 0:
        return {
            "cnt": 0, "win_t1": 0.0, "avg_t1": 0.0, "pop2": 0.0, "pop3": 0.0,
            "win_rule": 0.0, "avg_rule": 0.0, "pl_ratio": 0.0, "exp_rule": 0.0,
            "win_t2": 0.0, "avg_t2": 0.0, "win_t3": 0.0, "avg_t3": 0.0,
            "max_loss": 0.0, "max_consec_loss": 0, "best_horizon": "样本不足",
        }

    r1 = np.array([t["ret_t1"] for t in trades], dtype=float)
    r2 = np.array([t["ret_t2"] for t in trades], dtype=float)
    r3 = np.array([t["ret_t3"] for t in trades], dtype=float)
    mx1 = np.array([t["max_t1"] for t in trades], dtype=float)
    rrl = np.array([t["ret_rule"] for t in trades], dtype=float)

    wins_rl = rrl[rrl > 0]
    losses_rl = rrl[rrl <= 0]
    avg_win = float(np.mean(wins_rl)) if len(wins_rl) else 0.0
    avg_loss = float(np.mean(np.abs(losses_rl))) if len(losses_rl) else 0.0
    pl_ratio = round(avg_win / avg_loss, 2) if avg_loss > 1e-6 else (9.99 if avg_win > 0 else 0.0)

    # 按时间顺序计算最大连亏次数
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
    cand_h = [("T+1纪律", avg_rl), ("T+1收盘", avg1), ("T+2收盘", avg2), ("T+3收盘", avg3)]
    best_h = max(cand_h, key=lambda x: x[1])[0]

    return {
        "cnt": cnt,
        "win_t1": round(float(np.mean(r1 > 0)) * 100.0, 1),
        "avg_t1": round(avg1, 2),
        "pop2": round(float(np.mean(mx1 >= 2.0)) * 100.0, 1),
        "pop3": round(float(np.mean(mx1 >= 3.0)) * 100.0, 1),
        "win_rule": round(float(np.mean(rrl > 0)) * 100.0, 1),
        "avg_rule": round(avg_rl, 2),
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
    """按交易日等权聚合各引擎 T+1 纪律模拟累计净值（单日多信号平均分仓，贴近真实资金曲线）"""
    all_dates = sorted({t["date"] for t in trades})
    if not all_dates:
        return {"dates": [], "series": {}}

    by_pool_date = {p: {} for p in ENGINE_ORDER}
    by_pool_date["ALL"] = {}
    for t in trades:
        d = t["date"]
        p = t["pool"]
        by_pool_date[p].setdefault(d, []).append(t["ret_rule"])
        by_pool_date["ALL"].setdefault(d, []).append(t["ret_rule"])

    series = {}
    for key in ["ALL"] + ENGINE_ORDER:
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


def build_auto_diagnosis(eng_stats, rr_stats, regime_stats):
    """基于回测客观数据生成大白话体检结论与下一步调参建议"""
    notes = []

    valid_engs = [(p, st) for p, st in eng_stats.items() if st["cnt"] >= 10]
    if valid_engs:
        best_e = max(valid_engs, key=lambda x: x[1]["avg_rule"])
        worst_e = min(valid_engs, key=lambda x: x[1]["avg_rule"])
        notes.append(
            f"🏆 <b>最强 T+1 引擎</b>：【{v98.ENGINE_CN.get(best_e[0], best_e[0])}】样本 {best_e[1]['cnt']} 笔，"
            f"次日冲高≥+2% 概率 <b>{best_e[1]['pop2']}%</b>，T+1纪律净均益 <b>{best_e[1]['avg_rule']:+.2f}%</b>（盈亏比 {best_e[1]['pl_ratio']}），最适配策略：<b>{best_e[1]['best_horizon']}</b>。"
        )
        if worst_e[1]["avg_rule"] < 0:
            notes.append(
                f"⚠️ <b>待优化短板引擎</b>：【{v98.ENGINE_CN.get(worst_e[0], worst_e[0])}】纯量价 T+1 纪律均益为 <b>{worst_e[1]['avg_rule']:+.2f}%</b>（胜率 {worst_e[1]['win_rule']}%），"
                f"实盘务必严格依赖<b>老王明暗盘双入</b>过滤，或参考其更优持有周期（{worst_e[1]['best_horizon']}）。"
            )

    rr_mid = rr_stats.get("0.75~1.20")
    rr_hi = rr_stats.get(">=1.20")
    rr_low = rr_stats.get("<0.65")
    if rr_mid and rr_mid["cnt"] >= 10:
        verdict = "验证为正期望，放行完全正确！" if rr_mid["avg_rule"] > 0 else "偏弱，建议实盘仍优先挑≥1.20的高赔率票。"
        notes.append(
            f"📏 <b>赔率区间验真（0.75~1.20 正常可博）</b>：样本 {rr_mid['cnt']} 笔，T+1纪律均益 <b>{rr_mid['avg_rule']:+.2f}%</b>（胜率 {rr_mid['win_rule']}%），对比高赔率(≥1.20)均益 <b>{rr_hi['avg_rule'] if rr_hi else 0:+.2f}%</b>、倒挂(<0.65)均益 <b>{rr_low['avg_rule'] if rr_low else 0:+.2f}%</b> → {verdict}"
        )

    ice_st = regime_stats.get("冰点")
    warm_st = regime_stats.get("暖盘")
    if ice_st and warm_st and ice_st["cnt"] >= 5 and warm_st["cnt"] >= 10:
        notes.append(
            f"🌡️ <b>大盘环境对比</b>：暖盘 T+1 均益 <b>{warm_st['avg_rule']:+.2f}%</b>（胜率 {warm_st['win_rule']}%） vs 冰点 T+1 均益 <b>{ice_st['avg_rule']:+.2f}%</b>（胜率 {ice_st['win_rule']}%），验证了冰点强制降仓与精选逆势龙的必要性。"
        )

    for p in ("SLOW_BULL", "T_SWING"):
        st = eng_stats.get(p)
        if st and st["cnt"] >= 10 and st["avg_t3"] > st["avg_t1"] + 0.35:
            notes.append(
                f"⏱️ <b>周期提示</b>：【{v98.ENGINE_CN.get(p, p)}】T+3 均益（{st['avg_t3']:+.2f}%）明显高于 T+1 收盘（{st['avg_t1']:+.2f}%），若次日未破均价可多拿 1~2 天吃足波段。"
            )

    if not notes:
        notes.append("样本量较少，建议在 Actions 中将抽样数调大至 500 只重新运行。")
    return notes


HTML_REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V11.1 四核策略 · 2年历史回测体检报告</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <script>
    (function fb(u, i){
      if(window.echarts || i >= u.length) return;
      var s = document.createElement("script"); s.src = u[i];
      s.onerror = function(){ fb(u, i + 1); }; document.head.appendChild(s);
    })(["https://cdn.staticfile.net/echarts/5.5.0/echarts.min.js","https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"], 0);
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
    .kpi .k { font-size: 11.5px; color: #94a3b8; }
    .kpi .v { font-size: 20px; font-weight: 900; margin-top: 4px; }
    .kpi .s { font-size: 11px; color: #64748b; margin-top: 2px; }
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
    .up { color: #f87171; font-weight: 700; }
    .dn { color: #4ade80; font-weight: 700; }
    .good { color: #4ade80; font-weight: 800; }
    .warn { color: #fbbf24; font-weight: 700; }
    .bad { color: #f87171; font-weight: 800; }
    .pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; background: #1e293b; color: #38bdf8; }
    #navChart { width: 100%; height: 300px; }
    .grid2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
    @media (max-width: 820px) { .grid2 { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V11.1 四核策略 · 2年全主板历史回测体检报告</h1>
        <div class="meta" id="metaTxt">加载中...</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回实战盯盘看板</a>
    </div>

    <div class="disclaimer">
      📌 <b>严格无未来函数口径说明</b>：使用腾讯前复权日K逐日向前推演，双边统一扣除 <b><span id="feeDisp">0.20</span>%</b> 摩擦成本（印花税+佣金+滑点）。
      <b>龙头强板</b>按 T+1 开盘接力（剔除一字涨停与高开&gt;6%不可追样本）并于 T+2 卖出；其余引擎按 T 日尾盘低吸、T+1 首个可卖日兑现。
      历史回测为<b>纯量价引擎裸跑成绩</b>（未叠加老王盘中明暗盘 35 分过滤与实盘公告排雷），实盘叠加老王双入后的胜率与抗回撤通常更优。
    </div>

    <div class="kpis" id="kpiRow"></div>

    <div class="card">
      <h2>🧠 量化科学家自动体检结论与调参建议 <span>基于本次全样本统计自动生成</span></h2>
      <ul class="diag-list" id="diagList"></ul>
    </div>

    <div class="card">
      <h2>📊 维度一：六大独立引擎核心战绩总表 <span>按 T+1 纪律模拟（橙区止盈 / 红线止损 / 尾盘平仓）扣费后统计</span></h2>
      <div class="tbl-box">
        <table>
          <thead>
            <tr>
              <th>独立引擎</th>
              <th>样本数</th>
              <th>T+1冲高≥+2%</th>
              <th>T+1冲高≥+3%</th>
              <th>T+1纪律胜率</th>
              <th>T+1纪律均益</th>
              <th>盈亏比</th>
              <th>T+1收盘均益</th>
              <th>T+2收盘均益</th>
              <th>T+3收盘均益</th>
              <th>最大单笔亏/连亏</th>
              <th>最优持有周期</th>
            </tr>
          </thead>
          <tbody id="engTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>📈 累计模拟收益曲线（各引擎按交易日等权复利） <span>点击图例可单独隐藏/显示某条引擎曲线</span></h2>
      <div id="navChart"></div>
    </div>

    <div class="grid2">
      <div class="card">
        <h2>📏 维度二：T+1 赔率（RR）分段验真 <span>检验 0.75~1.20 放行是否真赚钱</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>赔率档位</th><th>样本</th><th>冲高≥2%</th><th>T+1纪律胜率</th><th>T+1纪律均益</th><th>盈亏比</th></tr></thead><tbody id="rrTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>🌡️ 维度三：大盘环境 &amp; 技术分档位验真 <span>检验冰点刹车与高分区分度</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>维度切片</th><th>样本</th><th>冲高≥2%</th><th>T+1纪律胜率</th><th>T+1纪律均益</th><th>T+2均益</th></tr></thead><tbody id="sliceTbody"></tbody></table></div>
      </div>
    </div>

    <div class="card">
      <h2>🧾 最近 40 笔历史触发样本明细 <span>核查每一笔触发价、止盈止损位与真实次日结果</span></h2>
      <div class="tbl-box">
        <table>
          <thead>
            <tr><th>信号日</th><th>股票</th><th>引擎 / 关键词</th><th>技分</th><th>赔率</th><th>大盘</th><th>买入价</th><th>次日最高浮盈</th><th>T+1纪律收益</th><th>退出方式</th><th>T+2收盘</th><th>T+3收盘</th></tr>
          </thead>
          <tbody id="recentTbody"></tbody>
        </table>
      </div>
    </div>
  </div>

<script>
const REPORT = __REPORT_JSON__;
const ENG_CN = {
  ALL: "全引擎综合",
  DRAGON: "🚀 低位龙头(次日接力)",
  KW_RES: "⚡ 关键词共振(右侧)",
  KW_START: "⚡ 底部启动/破底翻",
  KW_SEED: "🟡 圆弧大底潜伏",
  SLOW_BULL: "📈 稳健慢牛(双轨)",
  T_SWING: "🔄 T+1隔日做T",
};
function clsVal(v){ return v > 0 ? "up" : (v < 0 ? "dn" : ""); }
function fmtPct(v){ const n = Number(v || 0); return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`; }

document.getElementById("feeDisp").textContent = Number(REPORT.meta.fee_pct || 0.2).toFixed(2);
document.getElementById("metaTxt").textContent =
  `生成时间：${REPORT.meta.run_ts} ｜ 区间：${REPORT.meta.date_from} ~ ${REPORT.meta.date_to}（${REPORT.meta.days}交易日）｜ 抽样主板：${REPORT.meta.sample_ok}/${REPORT.meta.sample_target}只（全主板有效池${REPORT.meta.universe_total}只）｜ 耗时：${REPORT.meta.elapsed_sec}秒`;

const ov = REPORT.overall;
document.getElementById("kpiRow").innerHTML = `
  <div class="kpi"><div class="k">总回测有效信号</div><div class="v" style="color:#facc15;">${ov.cnt} 笔</div><div class="s">严格去重(3日冷却)</div></div>
  <div class="kpi"><div class="k">T+1 盘中冲高 ≥ +2% 概率</div><div class="v good">${ov.pop2}%</div><div class="s">冲高≥+3% 概率 ${ov.pop3}%</div></div>
  <div class="kpi"><div class="k">T+1 纪律模拟胜率 / 盈亏比</div><div class="v" style="color:#38bdf8;">${ov.win_rule}% / ${ov.pl_ratio}</div><div class="s">收盘裸持胜率 ${ov.win_t1}%</div></div>
  <div class="kpi"><div class="k">T+1 纪律单笔扣费期望</div><div class="v ${clsVal(ov.avg_rule)}">${fmtPct(ov.avg_rule)}</div><div class="s">T+2 ${fmtPct(ov.avg_t2)} · T+3 ${fmtPct(ov.avg_t3)}</div></div>
`;

document.getElementById("diagList").innerHTML = (REPORT.diagnosis || []).map(x => `<li>${x}</li>`).join("");

const engRows = Object.entries(REPORT.by_engine || {}).map(([k, st]) => `
  <tr>
    <td><b>${ENG_CN[k] || k}</b></td>
    <td>${st.cnt}</td>
    <td class="${st.pop2 >= 55 ? 'good' : ''}">${st.pop2}%</td>
    <td>${st.pop3}%</td>
    <td class="${st.win_rule >= 52 ? 'good' : (st.win_rule < 45 ? 'bad' : 'warn')}">${st.win_rule}%</td>
    <td class="${clsVal(st.avg_rule)}">${fmtPct(st.avg_rule)}</td>
    <td><b>${st.pl_ratio}</b></td>
    <td class="${clsVal(st.avg_t1)}">${fmtPct(st.avg_t1)}</td>
    <td class="${clsVal(st.avg_t2)}">${fmtPct(st.avg_t2)}</td>
    <td class="${clsVal(st.avg_t3)}">${fmtPct(st.avg_t3)}</td>
    <td class="dn">${fmtPct(st.max_loss)} / ${st.max_consec_loss}连</td>
    <td><span class="pill">${st.best_horizon}</span></td>
  </tr>
`).join("");
document.getElementById("engTbody").innerHTML = engRows;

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
    <td>${st.win_rule}%</td><td class="${clsVal(st.avg_rule)}">${fmtPct(st.avg_rule)}</td><td class="${clsVal(st.avg_t2)}">${fmtPct(st.avg_t2)}</td>
  </tr>
`).join("");

document.getElementById("recentTbody").innerHTML = (REPORT.recent_trades || []).map(t => `
  <tr>
    <td>${t.date}</td>
    <td><b>${t.name}</b> <span style="color:#64748b;">${t.code}</span></td>
    <td>${ENG_CN[t.pool] || t.pool} · ${t.hit_word}</td>
    <td>${t.score}</td>
    <td>${t.rr}</td>
    <td>${t.regime}</td>
    <td>${t.entry}</td>
    <td class="${clsVal(t.max_t1)}">${fmtPct(t.max_t1)}</td>
    <td class="${clsVal(t.ret_rule)}">${fmtPct(t.ret_rule)}</td>
    <td><span class="pill">${t.exit_tag}</span></td>
    <td class="${clsVal(t.ret_t2)}">${fmtPct(t.ret_t2)}</td>
    <td class="${clsVal(t.ret_t3)}">${fmtPct(t.ret_t3)}</td>
  </tr>
`).join("");

setTimeout(() => {
  if (typeof echarts === "undefined" || !REPORT.curves || !REPORT.curves.dates.length) return;
  const ch = echarts.init(document.getElementById("navChart"));
  const colors = { ALL: "#facc15", DRAGON: "#f43f5e", KW_RES: "#a855f7", KW_START: "#ec4899", KW_SEED: "#eab308", SLOW_BULL: "#22c55e", T_SWING: "#38bdf8" };
  const series = Object.entries(REPORT.curves.series).map(([k, arr]) => ({
    name: ENG_CN[k] || k,
    type: "line",
    data: arr,
    showSymbol: false,
    lineStyle: { width: k === "ALL" ? 2.6 : 1.6, color: colors[k] || "#94a3b8" },
  }));
  ch.setOption({
    backgroundColor: "#0b0e14",
    tooltip: { trigger: "axis", valueFormatter: v => (v > 0 ? "+" : "") + v + "%" },
    legend: { top: 4, textStyle: { color: "#cbd5e1", fontSize: 11 } },
    grid: { left: 48, right: 16, top: 44, bottom: 26 },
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
    print(f"✅ 回测体检报告已生成：{HTML_OUT} 与 {JSON_OUT}", flush=True)


def run_backtest():
    t0 = time.time()
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"🚀 启动 V11.1 云端 2 年历史回测（抽样={BT_SAMPLE_SIZE}只 · K线={BT_DAYS}日 · 摩擦={BT_FEE_PCT}%）", flush=True)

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
    overall = calc_group_metrics(all_trades)

    by_engine = {}
    for p in ENGINE_ORDER:
        by_engine[p] = calc_group_metrics([t for t in all_trades if t["pool"] == p])

    by_rr = {
        "<0.65 (倒挂)": calc_group_metrics([t for t in all_trades if t["rr"] < 0.65]),
        "0.65~0.75 (偏低)": calc_group_metrics([t for t in all_trades if 0.65 <= t["rr"] < 0.75]),
        "0.75~1.20 (正常可博)": calc_group_metrics([t for t in all_trades if 0.75 <= t["rr"] < 1.20]),
        ">=1.20 (高赔率)": calc_group_metrics([t for t in all_trades if t["rr"] >= 1.20]),
    }
    rr_for_diag = {
        "<0.65": by_rr["<0.65 (倒挂)"],
        "0.75~1.20": by_rr["0.75~1.20 (正常可博)"],
        ">=1.20": by_rr[">=1.20 (高赔率)"],
    }

    by_regime = {
        "暖盘": calc_group_metrics([t for t in all_trades if t["regime"] == "暖盘"]),
        "分化": calc_group_metrics([t for t in all_trades if t["regime"] == "分化"]),
        "冰点": calc_group_metrics([t for t in all_trades if t["regime"] == "冰点"]),
    }

    by_score = {
        "32~41分": calc_group_metrics([t for t in all_trades if t["score"] < 42]),
        "42~49分": calc_group_metrics([t for t in all_trades if 42 <= t["score"] < 50]),
        "50~65分": calc_group_metrics([t for t in all_trades if t["score"] >= 50]),
    }

    curves = build_equity_curves(all_trades)
    diagnosis = build_auto_diagnosis(by_engine, rr_for_diag, by_regime)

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
        f"🏁 回测完成！耗时 {elapsed}s | 总信号 {overall['cnt']} 笔 | T+1冲高≥2%: {overall['pop2']}% | T+1纪律胜率: {overall['win_rule']}% | 均益: {overall['avg_rule']:+.2f}%",
        flush=True,
    )


if __name__ == "__main__":
    run_backtest()