import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/backtest.html"
JSON_OUT = "docs/backtest.json"

# 拉取 620 根日K（前 120 根预热，真实覆盖完整 2 年约 495 交易日）
BT_DAYS = int(os.environ.get("BT_DAYS", "620") or 620)
BT_SAMPLE_SIZE = int(os.environ.get("BT_SAMPLE_SIZE", "1200") or 1200)
BT_FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or 0.20)
BT_WORKERS = int(os.environ.get("BT_WORKERS", "12") or 12)
BT_SEED = int(os.environ.get("BT_SEED", "20261202") or 20261202)
BT_MIN_COMBO_SAMPLES = 50


def build_sh_ma20_map(idx_map):
    """基于上证历史收盘价计算大盘20日均线多空总闸（零改动 core_v98）"""
    dates = sorted(idx_map.keys())
    closes = [float(idx_map[d][4]) for d in dates]
    bull_map = {}
    for idx_i, d in enumerate(dates):
        if idx_i < 19:
            bull_map[d] = True
        else:
            ma20 = float(np.mean(closes[idx_i - 19:idx_i + 1]))
            bull_map[d] = bool(closes[idx_i] >= ma20)
    return bull_map


def sample_mainboard_15_500(sample_size=1200, seed=20261202):
    """分层抽样沪深主板 15~500 亿代表性股票池（剔除 ST/退/微盘/低价）"""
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
        if mv < 15.0 or mv > 500.0:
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
        return buckets["small"] + buckets["mid"] + buckets["large"], total_avail

    n_s = min(len(buckets["small"]), int(round(sample_size * 0.45)))
    n_m = min(len(buckets["mid"]), int(round(sample_size * 0.35)))
    n_l = min(len(buckets["large"]), sample_size - n_s - n_m)
    picked = buckets["small"][:n_s] + buckets["mid"][:n_m] + buckets["large"][:n_l]
    if len(picked) < sample_size:
        used = {x["code"] for x in picked}
        rest = [x for b in ("small", "mid", "large") for x in buckets[b] if x["code"] not in used]
        picked.extend(rest[:sample_size - len(picked)])
    return picked, total_avail


def simulate_stock_matrix(q, df, idx_map, bull20_map, peer_name, peer_close_map, fee_pct=0.20, chip_lookback=620):
    """
    V14.0 全矩阵严格因果回测：
    每触发 1 个形态信号，同时测试 5 大买点 × 8 大卖点（1日/2日/承接留仓/55分批/移动止盈）
    """
    if df is None or len(df) < 135:
        return []
    mv = float(q.get("float_mv") or 50.0)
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
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))

    records = []
    last_bar_by_pat = {}
    start_i = 120
    end_i = n - 5

    for i in range(start_i, end_i):
        mkt_is_freeze = bool(s["mkt_freeze"][i])
        mkt_is_diverge = bool(s["mkt_diverge"][i])
        regime = "冰点" if mkt_is_freeze else ("分化" if mkt_is_diverge else "暖盘")
        mb_sim = {"is_freeze": mkt_is_freeze, "is_diverge": mkt_is_diverge}
        bull20 = bool(bull20_map.get(dates[i], True))

        hits = v13.evaluate_all_v13_patterns(
            s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val, market_breadth=mb_sim
        )
        for res in hits:
            pool = res["pool"]
            if pool in last_bar_by_pat and (i - last_bar_by_pat[pool]) <= 3:
                continue
            last_bar_by_pat[pool] = i
            is_zt_sig = bool(res.get("is_zt_sig", False))
            sc_val = int(res.get("score", 0))

            for em in v13.ENTRY_MODES:
                buy_bar, entry_px = v13.resolve_entry_price(em, s, i, is_zt_sig=is_zt_sig)
                if buy_bar is None or entry_px <= 0:
                    continue
                ex_map = v13.simulate_all_exits_12d(entry_px, s, buy_bar, fee_pct=fee_pct)
                if not ex_map:
                    continue
                k1, k2 = buy_bar + 1, buy_bar + 2
                c1, c2 = float(s["C"][k1]), float(s["C"][k2])
                t2_delta = round((c2 / max(c1, 0.01) - 1.0) * 100.0, 2)
                records.append({
                    "date": dates[i],
                    "code": q["code"],
                    "name": q["name"],
                    "pool": pool,
                    "score": sc_val,
                    "regime": regime,
                    "bull20": bull20,
                    "em": em,
                    "entry": round(entry_px, 2),
                    "max_1d": ex_map["max_1d"],
                    "max_2d": ex_map["max_2d"],
                    "min_2d": ex_map["min_2d"],
                    "strong_t1": bool(ex_map["strong_t1"]),
                    "t2_delta": t2_delta,
                    "X1_T1_CLOSE": ex_map["X1_T1_CLOSE"],
                    "X2_T1_QUICK25": ex_map["X2_T1_QUICK25"],
                    "X3_T1_SYM35": ex_map["X3_T1_SYM35"],
                    "X4_T1_KEEP_T2": ex_map["X4_T1_KEEP_T2"],
                    "X5_SPLIT_12D": ex_map["X5_SPLIT_12D"],
                    "X6_T2_CLOSE": ex_map["X6_T2_CLOSE"],
                    "X7_T2_WIDE_TP": ex_map["X7_T2_WIDE_TP"],
                    "X8_T2_TRAIL": ex_map["X8_T2_TRAIL"],
                })
    return records


def summarize_subset(recs, exit_key, mid_date):
    rets = [r[exit_key] for r in recs]
    mxs = [r["max_2d"] for r in recs]
    mns = [r["min_2d"] for r in recs]
    base = v13.calc_ret_metrics(rets, mxs, mns)
    h1_rets = [r[exit_key] for r in recs if mid_date and r["date"] < mid_date]
    h2_rets = [r[exit_key] for r in recs if mid_date and r["date"] >= mid_date]
    h1_avg = round(float(np.mean(h1_rets)), 2) if h1_rets else 0.0
    h2_avg = round(float(np.mean(h2_rets)), 2) if h2_rets else 0.0
    base["h1_avg"] = h1_avg
    base["h2_avg"] = h2_avg
    base["h1_cnt"] = len(h1_rets)
    base["h2_cnt"] = len(h2_rets)
    base["both_pos"] = bool(base["cnt"] >= BT_MIN_COMBO_SAMPLES and h1_avg > 0 and h2_avg > 0 and base["avg"] > 0)
    return base


def build_curve_from_recs(recs, exit_key, all_dates):
    by_d = {}
    for r in recs:
        by_d.setdefault(r["date"], []).append(r[exit_key])
    nav = 1.0
    out = []
    for d in all_dates:
        vals = by_d.get(d)
        if vals:
            nav *= max(0.5, 1.0 + float(np.mean(vals)) / 100.0)
        out.append(round((nav - 1.0) * 100.0, 2))
    return out


def build_v14_diagnosis(top_combos, entry_summary, exit_summary, support_audit, regime_audit):
    notes = []
    double_win = [c for c in top_combos if c["both_pos"]]
    if double_win:
        best = double_win[0]
        notes.append(
            f"🏆 <b>全矩阵验真第一黄金组合（样本≥50且前后双半场均盈利）</b>："
            f"<b>【{best['scope_cn']} + {best['pat_cn']} + {best['em_cn']} + {best['xm_cn']}】</b> → "
            f"样本 {best['cnt']} 笔，扣费均益 <b>{best['avg']:+.2f}%</b>，胜率 <b>{best['win']}%</b>，盈亏比 <b>{best['pl']}</b>"
            f"（前半场 {best['h1_avg']:+.2f}% / 后半场 {best['h2_avg']:+.2f}%）。"
        )
        notes.append(f"✅ 共有 <b>{len(double_win)}</b> 组策略通过了「完整2年前后双半场双正 + 样本≥50」的防过拟合铁律，可直接作为做减法后的实盘定型方案。")
    elif top_combos:
        best = top_combos[0]
        notes.append(
            f"⚠️ <b>打假员直白预警</b>：在完整2年牛熊周期纯日线裸跑（未加老王明暗盘）下，暂无大样本组合实现前后半场双正；"
            f"表现最优的是 <b>【{best['scope_cn']} + {best['pat_cn']} + {best['em_cn']} + {best['xm_cn']}】</b>"
            f"（{best['cnt']}笔，均益 <b>{best['avg']:+.2f}%</b>，胜率 {best['win']}%），说明必须叠加老王真金资金做最后过滤。"
        )

    # 承接标准真伪验真
    st_s = support_audit.get("strong") or {}
    st_w = support_audit.get("weak") or {}
    if st_s.get("cnt", 0) >= 20 and st_w.get("cnt", 0) >= 20:
        diff_t2 = round(st_s["t2_delta_avg"] - st_w["t2_delta_avg"], 2)
        verdict = "有效！强承接股在T+2明显跑赢弱承接，值得留仓" if diff_t2 > 0.15 else "分化不明显，T+1尾盘直接落袋更稳"
        notes.append(
            f"🧲 <b>「留还是不留」T+1承接标准实测</b>：符合强承接标准({st_s['cnt']}笔)在T+2次日续涨均值为 "
            f"<b>{st_s['t2_delta_avg']:+.2f}%</b>（续涨胜率 {st_s['t2_win']}%），弱承接({st_w['cnt']}笔)为 "
            f"<b>{st_w['t2_delta_avg']:+.2f}%</b>（差值 {diff_t2:+.2f}%）→ <b>{verdict}</b>。"
        )

    # 最优买点 & 最优卖点
    best_em = max(entry_summary.items(), key=lambda x: x[1]["avg"]) if entry_summary else None
    best_xm = max(exit_summary.items(), key=lambda x: x[1]["avg"]) if exit_summary else None
    if best_em:
        notes.append(
            f"🎯 <b>5大买点横向第一</b>：<b>{v13.ENTRY_MODE_CN.get(best_em[0], best_em[0])}</b>"
            f"（{best_em[1]['cnt']}笔，均益 <b>{best_em[1]['avg']:+.2f}%</b>，胜率 {best_em[1]['win']}%，深坑率 {best_em[1]['pit35']}%）。"
        )
    if best_xm:
        notes.append(
            f"💰 <b>8大卖点(1日/2日)横向第一</b>：<b>{v13.EXIT_MODE_CN.get(best_xm[0], best_xm[0])}</b>"
            f"（{best_xm[1]['cnt']}笔，均益 <b>{best_xm[1]['avg']:+.2f}%</b>，胜率 {best_xm[1]['win']}%，盈亏比 {best_xm[1]['pl']}）。"
        )

    b20_on = regime_audit.get("大盘站上20日线") or {}
    b20_off = regime_audit.get("大盘跌破20日线") or {}
    if b20_on.get("cnt", 0) > 0 and b20_off.get("cnt", 0) > 0:
        notes.append(
            f"🌡️ <b>大盘20日线多空总闸实锤</b>：大盘站上20日线({b20_on['cnt']}笔)均益 <b>{b20_on['avg']:+.2f}%</b> "
            f"vs 跌破20日线({b20_off['cnt']}笔)均益 <b>{b20_off['avg']:+.2f}%</b>。"
        )
    return notes


HTML_V14_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V14.0 超短1~2日全矩阵赛马（买点 × 卖点 × 承接留仓 × 6形态）</title>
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
    .wrap { max-width: 1380px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; background: #0f1624; border: 1px solid #1e293b; border-radius: 14px; padding: 13px 15px; margin-bottom: 10px; }
    h1 { margin: 0; font-size: 18px; color: #facc15; }
    .meta { font-size: 12px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }
    .nav-btns { display: flex; gap: 7px; flex-wrap: wrap; }
    .nav-btn { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 9px; padding: 7px 11px; font-size: 12.2px; font-weight: 700; text-decoration: none; }
    .nav-btn.gold { background: #854d0e; border-color: #eab308; color: #fef08a; }
    .disclaimer { background: rgba(30,58,138,0.22); border: 1px dashed #3b82f6; color: #bfdbfe; border-radius: 10px; padding: 9px 12px; font-size: 12px; line-height: 1.6; margin-bottom: 10px; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    @media (max-width: 680px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 11px 10px; text-align: center; }
    .kpi.core { border-color: #eab308; background: linear-gradient(135deg, rgba(234,179,8,0.14), #0f1624); }
    .kpi .k { font-size: 11.5px; color: #94a3b8; }
    .kpi .v { font-size: 19px; font-weight: 900; margin-top: 4px; }
    .kpi .s { font-size: 11px; color: #94a3b8; margin-top: 2px; }
    .card { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 13px 14px; margin-bottom: 10px; }
    .card h2 { margin: 0 0 9px 0; font-size: 14.5px; color: #f8fafc; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; }
    .card h2 span { font-size: 11px; color: #94a3b8; font-weight: 500; }
    .diag-list { margin: 0; padding-left: 18px; font-size: 12.6px; line-height: 1.75; color: #e2e8f0; }
    .diag-list li { margin-bottom: 5px; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; }
    table { width: 100%; border-collapse: collapse; min-width: 720px; font-size: 12px; }
    th, td { padding: 7px 6px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; padding-left: 10px; position: sticky; left: 0; background: #0f1624; z-index: 1; }
    th:first-child { background: #141d2e; z-index: 2; }
    .up { color: #f87171; font-weight: 700; }
    .dn { color: #4ade80; font-weight: 700; }
    .pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.8px; font-weight: 700; background: #1e293b; color: #38bdf8; }
    .pill.win { background: rgba(22,163,74,0.28); color: #86efac; }
    .pill.warn { background: rgba(217,119,6,0.26); color: #fde68a; }
    .pill.cut { background: rgba(220,38,38,0.26); color: #fca5a5; }
    .grid2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
    @media (max-width: 860px) { .grid2 { grid-template-columns: 1fr; } }
    .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 9px; }
    .tab-btn { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 11.8px; font-weight: 700; cursor: pointer; }
    .tab-btn.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .cell-pos { background: rgba(220,38,38,0.16); }
    .cell-strong { background: rgba(220,38,38,0.32); border: 1px solid rgba(248,113,113,0.45); }
    .cell-neg { background: rgba(22,163,74,0.10); }
    #navChart { width: 100%; height: 320px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V14.0 超短1~2日全矩阵赛马（6形态 × 5买点 × 8卖点 × 承接留仓）</h1>
        <div class="meta" id="metaTxt">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="nav-btn gold" href="./forward.html">📊 轨道二·前向追踪池</a>
        <a class="nav-btn" href="./index.html">← 返回盯盘看板</a>
      </div>
    </div>

    <div class="disclaimer">
      📌 <b>V14.0 防过拟合铁律</b>：全部模拟严格遵循 A 股 T+1（次日买入最早后天卖）、同日触红止损与橙止盈一律先判止损、全样本扣双边费 <b><span id="feeDisp">0.20</span>%</b>。只有同时满足<b>「样本≥50笔 + 前半场盈利 + 后半场盈利」</b>的组合才给绿标 <b>✅ 双半场稳赢</b>，其余一律暴露给打假员做减法！
    </div>

    <div class="kpis" id="kpiRow"></div>

    <div class="card">
      <h2>🧠 17位专家联合打假结论（直接告诉你留谁、砍谁） <span>完整2年双半场交叉验真</span></h2>
      <ul class="diag-list" id="diagList"></ul>
    </div>

    <div class="card">
      <h2>🏆 维度一：全矩阵 Top 20 黄金组合排行（形态 × 买点 × 卖点 × 择时） <span>按「双半场双正 → 扣费均益」自动排序</span></h2>
      <div class="tbl-box">
        <table style="min-width:960px;">
          <thead>
            <tr>
              <th>排名 · 组合（择时 + 形态 + 买点 + 卖点）</th>
              <th>样本数</th>
              <th>胜率</th>
              <th>扣费均益</th>
              <th>盈亏比</th>
              <th>2日给肉≥2.5%</th>
              <th>2日深坑≤-3.5%</th>
              <th>前半场 / 后半场</th>
              <th>打假定性</th>
            </tr>
          </thead>
          <tbody id="topTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>🔥 维度二：5大买点 × 8大卖点(1日/2日) 全枚举二维战绩表 <span>点击下方按钮切换不同行情/形态切片</span></h2>
      <div class="tabs" id="matTabs"></div>
      <div class="tbl-box">
        <table style="min-width:1050px;">
          <thead id="matThead"></thead>
          <tbody id="matTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>📈 冠军组合 vs 基准 累计收益曲线 <span>点击图例可单独开关</span></h2>
      <div id="navChart"></div>
    </div>

    <div class="grid2">
      <div class="card">
        <h2>🎯 维度三：5大买点横向赛马 <span>统一按「卖法4·强承接留T+2」对比</span></h2>
        <div class="tbl-box"><table style="min-width:480px;"><thead><tr><th>买点方式</th><th>样本</th><th>胜率</th><th>扣费均益</th><th>盈亏比</th><th>深坑≤-3.5%</th><th>前/后半场</th></tr></thead><tbody id="emTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>💰 维度四：8大卖点(1日/2日)横向赛马 <span>统一按「大盘站20线·全买点汇总」对比</span></h2>
        <div class="tbl-box"><table style="min-width:480px;"><thead><tr><th>卖点 / 周期</th><th>样本</th><th>胜率</th><th>扣费均益</th><th>盈亏比</th><th>最大单笔亏</th><th>前/后半场</th></tr></thead><tbody id="xmTbody"></tbody></table></div>
      </div>
    </div>

    <div class="grid2">
      <div class="card">
        <h2>🧲 维度五：「留还是不留」T+1承接标准真伪验真 <span>对比 T+1强承接 vs 弱承接 在T+2的续涨表现</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>T+1尾盘承接分类</th><th>样本</th><th>T+2续涨胜率</th><th>T+2次日均涨</th><th>T+2给肉≥2%</th></tr></thead><tbody id="supTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>🌡️ 维度六：大盘20日线总闸 &amp; 6大形态对比 <span>检验牛熊过滤与形态基础实力</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>维度切片</th><th>样本</th><th>胜率</th><th>扣费均益</th><th>2日给肉≥2.5%</th><th>前/后半场</th></tr></thead><tbody id="regTbody"></tbody></table></div>
      </div>
    </div>
  </div>

<script>
const REP = __REPORT_JSON__;
function clsVal(v){ return v > 0 ? "up" : (v < 0 ? "dn" : ""); }
function fmtPct(v){ const n = Number(v || 0); return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`; }

document.getElementById("feeDisp").textContent = Number(REP.meta.fee_pct || 0.2).toFixed(2);
document.getElementById("metaTxt").textContent =
  `生成：${REP.meta.run_ts} ｜ 完整周期：${REP.meta.date_from} ~ ${REP.meta.date_to}（${REP.meta.actual_trade_days}交易日 · 中分点 ${REP.meta.mid_date}）｜ 抽样：${REP.meta.sample_ok}/${REP.meta.sample_target}只主板(15-500亿) ｜ 总测算组合样本：${REP.meta.raw_entry_rows} 笔 ｜ 耗时：${REP.meta.elapsed_sec}秒`;

const top1 = (REP.top_combos || [])[0] || { avg: 0, win: 0, pl: 0, cnt: 0, scope_cn: "-", pat_cn: "-", em_cn: "-", xm_cn: "-" };
const supS = (REP.support_audit || {}).strong || { t2_delta_avg: 0, t2_win: 0, cnt: 0 };
const supW = (REP.support_audit || {}).weak || { t2_delta_avg: 0, t2_win: 0, cnt: 0 };
const doubleCnt = (REP.top_combos || []).filter(x => x.both_pos).length;

document.getElementById("kpiRow").innerHTML = `
  <div class="kpi core"><div class="k">🏆 全矩阵第一组合 扣费均益</div><div class="v ${clsVal(top1.avg)}">${fmtPct(top1.avg)}</div><div class="s">样本 ${top1.cnt} 笔 · 胜率 ${top1.win}% / 盈亏比 ${top1.pl}</div></div>
  <div class="kpi core"><div class="k">✅ 双半场稳赢组合数(≥50笔)</div><div class="v" style="color:#facc15;">${doubleCnt} 组</div><div class="s">前半场 &gt; 0 且 后半场 &gt; 0 才算真规律</div></div>
  <div class="kpi"><div class="k">🧲 T+1强承接股 T+2续涨均益</div><div class="v ${clsVal(supS.t2_delta_avg)}">${fmtPct(supS.t2_delta_avg)}</div><div class="s">强承接 ${supS.cnt} 笔 vs 弱承接 ${fmtPct(supW.t2_delta_avg)}</div></div>
  <div class="kpi"><div class="k">📊 基准(尾盘买·T+1收盘卖)</div><div class="v ${clsVal(REP.baseline.avg)}">${fmtPct(REP.baseline.avg)}</div><div class="s">${REP.baseline.cnt} 笔 · 胜率 ${REP.baseline.win}% / 盈亏比 ${REP.baseline.pl}</div></div>
`;

document.getElementById("diagList").innerHTML = (REP.diagnosis || []).map(x => `<li>${x}</li>`).join("");

document.getElementById("topTbody").innerHTML = (REP.top_combos || []).map((c, idx) => {
  const tag = c.both_pos
    ? `<span class="pill win">✅ 双半场稳赢</span>`
    : (c.avg > 0 ? `<span class="pill warn">⚠️ 单半场偏倚</span>` : `<span class="pill cut">✂️ 负期望淘汰</span>`);
  return `<tr>
    <td><b>#${idx + 1}</b> [${c.scope_cn}] ${c.pat_cn} · ${c.em_cn} · ${c.xm_cn}</td>
    <td>${c.cnt}</td>
    <td>${c.win}%</td>
    <td class="${clsVal(c.avg)}">${fmtPct(c.avg)}</td>
    <td><b>${c.pl}</b></td>
    <td>${c.pop25}%</td>
    <td>${c.pit35}%</td>
    <td><span class="${clsVal(c.h1_avg)}">${fmtPct(c.h1_avg)}</span> / <span class="${clsVal(c.h2_avg)}">${fmtPct(c.h2_avg)}</span></td>
    <td>${tag}</td>
  </tr>`;
}).join("");

// 交互式 5x8 二维矩阵表
const MAT_SCOPES = Object.keys(REP.matrices || {});
let CUR_SCOPE = MAT_SCOPES[0] || "ALL";
function renderMatrix(){
  document.getElementById("matTabs").innerHTML = MAT_SCOPES.map(k =>
    `<button class="tab-btn ${CUR_SCOPE === k ? 'active' : ''}" onclick="CUR_SCOPE='${k}';renderMatrix()">${(REP.scope_labels || {})[k] || k}</button>`
  ).join("");
  const mat = (REP.matrices || {})[CUR_SCOPE] || {};
  const xKeys = REP.exit_modes || [];
  const eKeys = REP.entry_modes || [];
  document.getElementById("matThead").innerHTML = `<tr><th>买点 \\ 卖点(1日/2日)</th>${xKeys.map(xk => `<th>${(REP.exit_cn || {})[xk] || xk}</th>`).join("")}</tr>`;
  document.getElementById("matTbody").innerHTML = eKeys.map(ek => {
    const row = mat[ek] || {};
    const tds = xKeys.map(xk => {
      const cell = row[xk];
      if (!cell || !cell.cnt) return `<td style="color:#475569;">-</td>`;
      const bg = cell.both_pos ? "cell-strong" : (cell.avg > 0 ? "cell-pos" : "cell-neg");
      const star = cell.both_pos ? "★" : "";
      return `<td class="${bg}"><div class="${clsVal(cell.avg)}">${star}${fmtPct(cell.avg)}</div><div style="font-size:10.5px;color:#94a3b8;">胜${cell.win}% · 笔${cell.cnt}</div></td>`;
    }).join("");
    return `<tr><td><b>${(REP.entry_cn || {})[ek] || ek}</b></td>${tds}</tr>`;
  }).join("");
}
renderMatrix();

document.getElementById("emTbody").innerHTML = Object.entries(REP.entry_summary || {}).map(([k, st]) => `
  <tr>
    <td><b>${(REP.entry_cn || {})[k] || k}</b></td><td>${st.cnt}</td><td>${st.win}%</td>
    <td class="${clsVal(st.avg)}">${fmtPct(st.avg)}</td><td>${st.pl}</td><td>${st.pit35}%</td>
    <td><span class="${clsVal(st.h1_avg)}">${fmtPct(st.h1_avg)}</span> / <span class="${clsVal(st.h2_avg)}">${fmtPct(st.h2_avg)}</span></td>
  </tr>
`).join("");

document.getElementById("xmTbody").innerHTML = Object.entries(REP.exit_summary || {}).map(([k, st]) => `
  <tr>
    <td><b>${(REP.exit_cn || {})[k] || k}</b></td><td>${st.cnt}</td><td>${st.win}%</td>
    <td class="${clsVal(st.avg)}">${fmtPct(st.avg)}</td><td>${st.pl}</td><td class="dn">${fmtPct(st.max_loss)}</td>
    <td><span class="${clsVal(st.h1_avg)}">${fmtPct(st.h1_avg)}</span> / <span class="${clsVal(st.h2_avg)}">${fmtPct(st.h2_avg)}</span></td>
  </tr>
`).join("");

document.getElementById("supTbody").innerHTML = [
  ["🔥 T+1强承接(封板或浮盈≥1.5%+上60%+守5线)", supS],
  ["❄️ T+1弱承接(其余全部，按纪律T+1清仓)", supW],
].map(([lbl, st]) => `
  <tr>
    <td><b>${lbl}</b></td><td>${st.cnt || 0}</td><td>${st.t2_win || 0}%</td>
    <td class="${clsVal(st.t2_delta_avg || 0)}">${fmtPct(st.t2_delta_avg || 0)}</td><td>${st.t2_pop2 || 0}%</td>
  </tr>
`).join("");

const regRows = [];
Object.entries(REP.regime_audit || {}).forEach(([k, st]) => regRows.push([k, st]));
Object.entries(REP.pattern_audit || {}).forEach(([k, st]) => regRows.push([(REP.pat_cn || {})[k] || k, st]));
document.getElementById("regTbody").innerHTML = regRows.map(([lbl, st]) => `
  <tr>
    <td><b>${lbl}</b></td><td>${st.cnt}</td><td>${st.win}%</td>
    <td class="${clsVal(st.avg)}">${fmtPct(st.avg)}</td><td>${st.pop25}%</td>
    <td><span class="${clsVal(st.h1_avg)}">${fmtPct(st.h1_avg)}</span> / <span class="${clsVal(st.h2_avg)}">${fmtPct(st.h2_avg)}</span></td>
  </tr>
`).join("");

setTimeout(() => {
  if (typeof echarts === "undefined" || !REP.curves || !REP.curves.dates.length) return;
  const ch = echarts.init(document.getElementById("navChart"));
  const palette = ["#facc15", "#38bdf8", "#f43f5e", "#4ade80", "#94a3b8"];
  const series = (REP.curves.items || []).map((it, idx) => ({
    name: it.name,
    type: "line",
    data: it.data,
    showSymbol: false,
    lineStyle: { width: idx === 0 ? 3.0 : (it.dashed ? 1.5 : 2.0), type: it.dashed ? "dashed" : "solid", color: palette[idx % palette.length] },
  }));
  ch.setOption({
    backgroundColor: "#0b0e14",
    tooltip: { trigger: "axis", valueFormatter: v => (v > 0 ? "+" : "") + v + "%" },
    legend: { top: 4, textStyle: { color: "#cbd5e1", fontSize: 11 } },
    grid: { left: 48, right: 16, top: 56, bottom: 26 },
    xAxis: { type: "category", data: REP.curves.dates, axisLabel: { color: "#64748b", fontSize: 10 } },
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
    html = HTML_V14_TEMPLATE.replace("__REPORT_JSON__", rep_str)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V14.0 全矩阵赛马报告已生成：{HTML_OUT} 与 {JSON_OUT}", flush=True)


def run_backtest():
    t0 = time.time()
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    print(
        f"🚀 启动 V14.0 超短1~2日全矩阵赛马（抽样={BT_SAMPLE_SIZE}只 · 6形态×5买点×8卖点 · K线={BT_DAYS}根 · 扣费={BT_FEE_PCT}%）",
        flush=True,
    )
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("❌ 获取上证历史指数失败，退出。", flush=True)
        return
    bull20_map = build_sh_ma20_map(idx_map)
    v98.preload_peer_benchmarks(days=BT_DAYS)
    picked, universe_total = sample_mainboard_15_500(sample_size=BT_SAMPLE_SIZE, seed=BT_SEED)
    print(f"分层抽样完成：{len(picked)} 只（主板15-500亿总池 {universe_total} 只），开始并发回测...", flush=True)

    all_rows = []
    ok_stocks = 0

    def _worker(q):
        df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
        if df.empty or len(df) < 135:
            return None
        peer_name, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=BT_DAYS)
        return simulate_stock_matrix(
            q, df, idx_map, bull20_map, peer_name, peer_map, fee_pct=BT_FEE_PCT, chip_lookback=BT_DAYS
        )

    with ThreadPoolExecutor(max_workers=BT_WORKERS) as ex:
        futs = [ex.submit(_worker, q) for q in picked]
        done_cnt = 0
        for fut in as_completed(futs):
            done_cnt += 1
            res = fut.result()
            if res is not None:
                ok_stocks += 1
                all_rows.extend(res)
            if done_cnt % 100 == 0 or done_cnt == len(picked):
                print(f"  进度：{done_cnt}/{len(picked)} | 有效股：{ok_stocks} | 累计入场样本：{len(all_rows)} 笔", flush=True)

    all_rows.sort(key=lambda x: (x["date"], x["code"]))
    all_dates = sorted({r["date"] for r in all_rows})
    mid_date = all_dates[len(all_dates) // 2] if all_dates else ""
    actual_tdays = len([d for d in idx_map if all_dates and all_dates[0] <= d <= all_dates[-1]]) if all_dates else 0

    # 定义切片范围（全部 / 大盘站上20日线 / 暖盘 / 高分≥54+站20线 / 各单形态）
    scope_defs = [
        ("BULL20_HI54", "🔥 大盘站20线+技分≥54", lambda r: r["bull20"] and r["score"] >= 54),
        ("BULL20", "📈 大盘站上20日线", lambda r: r["bull20"]),
        ("WARM", "☀️ 仅暖盘(去分化/冰点)", lambda r: r["regime"] == "暖盘"),
        ("ALL", "📋 全天候(不择时)", lambda r: True),
    ]
    for p in v13.V13_PATTERNS:
        scope_defs.append((f"PAT_{p}", v13.V13_PATTERN_CN.get(p, p), lambda r, _p=p: r["pool"] == _p))

    scope_labels = {k: lbl for k, lbl, _ in scope_defs}
    matrices = {}
    for sk, _, fn in scope_defs:
        sub = [r for r in all_rows if fn(r)]
        mat = {}
        for em in v13.ENTRY_MODES:
            sub_em = [r for r in sub if r["em"] == em]
            mat[em] = {xm: summarize_subset(sub_em, xm, mid_date) for xm in v13.EXIT_MODES}
        matrices[sk] = mat

    # 全矩阵 Top 20 组合搜索：(3种择时 × (全形态 + 6单形态) × 5买点 × 8卖点)
    env_filters = [
        ("ALL", "全天候", lambda r: True),
        ("BULL20", "大盘站20线", lambda r: r["bull20"]),
        ("WARM_HI", "暖盘·技分≥54", lambda r: r["regime"] == "暖盘" and r["score"] >= 54),
    ]
    pat_filters = [("ALL_PAT", "全形态汇总", lambda r: True)] + [
        (p, v13.V13_PATTERN_CN.get(p, p), lambda r, _p=p: r["pool"] == _p) for p in v13.V13_PATTERNS
    ]

    all_combos = []
    for ek_s, ek_cn, e_fn in env_filters:
        env_sub = [r for r in all_rows if e_fn(r)]
        for pk_s, pk_cn, p_fn in pat_filters:
            pat_sub = [r for r in env_sub if p_fn(r)]
            for em in v13.ENTRY_MODES:
                em_sub = [r for r in pat_sub if r["em"] == em]
                if len(em_sub) < BT_MIN_COMBO_SAMPLES:
                    continue
                for xm in v13.EXIT_MODES:
                    st = summarize_subset(em_sub, xm, mid_date)
                    all_combos.append({
                        "scope_key": ek_s, "scope_cn": ek_cn,
                        "pat_key": pk_s, "pat_cn": pk_cn,
                        "em": em, "em_cn": v13.ENTRY_MODE_CN.get(em, em),
                        "xm": xm, "xm_cn": v13.EXIT_MODE_CN.get(xm, xm),
                        **st,
                    })

    all_combos.sort(key=lambda x: (1 if x["both_pos"] else 0, x["avg"], x["pl"], x["win"]), reverse=True)
    top_combos = all_combos[:20]

    # 基准：全天候 + 尾盘买 + T+1收盘卖
    base_recs = [r for r in all_rows if r["em"] == "E1_SIG_CLOSE"]
    baseline = summarize_subset(base_recs, "X1_T1_CLOSE", mid_date)

    # 维度三：5大买点横向（按卖法4强承接留T+2）
    entry_summary = {
        em: summarize_subset([r for r in all_rows if r["em"] == em], "X4_T1_KEEP_T2", mid_date)
        for em in v13.ENTRY_MODES
    }
    # 维度四：8大卖点横向（大盘站20线全买点）
    bull_rows = [r for r in all_rows if r["bull20"]]
    exit_summary = {
        xm: summarize_subset(bull_rows, xm, mid_date)
        for xm in v13.EXIT_MODES
    }

    # 维度五：T+1承接标准真伪验真（强承接 vs 弱承接 在T+2的次日续涨差）
    def _sup_stat(sub):
        if not sub:
            return {"cnt": 0, "t2_delta_avg": 0.0, "t2_win": 0.0, "t2_pop2": 0.0}
        arr = np.array([r["t2_delta"] for r in sub], dtype=float)
        return {
            "cnt": len(sub),
            "t2_delta_avg": round(float(np.mean(arr)), 2),
            "t2_win": round(float(np.mean(arr > 0)) * 100.0, 1),
            "t2_pop2": round(float(np.mean(arr >= 2.0)) * 100.0, 1),
        }

    # 去重：只取 E1 与 E2 做承接基准，防止重复计数
    sup_src = [r for r in all_rows if r["em"] in ("E1_SIG_CLOSE", "E2_NEXT_OPEN")]
    support_audit = {
        "strong": _sup_stat([r for r in sup_src if r["strong_t1"]]),
        "weak": _sup_stat([r for r in sup_src if not r["strong_t1"]]),
    }

    # 维度六：大盘20日线多空总闸 & 6大形态对比（以 X4 强承接留仓对比）
    regime_audit = {
        "大盘站上20日线": summarize_subset([r for r in all_rows if r["bull20"]], "X4_T1_KEEP_T2", mid_date),
        "大盘跌破20日线": summarize_subset([r for r in all_rows if not r["bull20"]], "X4_T1_KEEP_T2", mid_date),
        "情绪·暖盘": summarize_subset([r for r in all_rows if r["regime"] == "暖盘"], "X4_T1_KEEP_T2", mid_date),
        "情绪·分化": summarize_subset([r for r in all_rows if r["regime"] == "分化"], "X4_T1_KEEP_T2", mid_date),
        "情绪·冰点": summarize_subset([r for r in all_rows if r["regime"] == "冰点"], "X4_T1_KEEP_T2", mid_date),
    }
    pattern_audit = {
        p: summarize_subset([r for r in bull_rows if r["pool"] == p], "X4_T1_KEEP_T2", mid_date)
        for p in v13.V13_PATTERNS
    }

    # 累计曲线：取 Top 3 黄金组合 + 基准
    curve_items = []
    for idx_c, c in enumerate(top_combos[:3]):
        e_fn = dict((k, f) for k, _, f in env_filters)[c["scope_key"]]
        p_fn = dict((k, f) for k, _, f in pat_filters)[c["pat_key"]]
        c_recs = [r for r in all_rows if e_fn(r) and p_fn(r) and r["em"] == c["em"]]
        curve_items.append({
            "name": f"#{idx_c + 1} {c['pat_cn'][:6]}·{c['em'][:2]}·{c['xm'][:2]}({c['avg']:+.2f}%)",
            "data": build_curve_from_recs(c_recs, c["xm"], all_dates),
            "dashed": False,
        })
    curve_items.append({
        "name": f"基准·尾盘买T+1收盘卖({baseline['avg']:+.2f}%)",
        "data": build_curve_from_recs(base_recs, "X1_T1_CLOSE", all_dates),
        "dashed": True,
    })

    diagnosis = build_v14_diagnosis(top_combos, entry_summary, exit_summary, support_audit, regime_audit)
    elapsed = round(time.time() - t0, 1)

    report = {
        "meta": {
            "run_ts": now_str,
            "fetch_days": BT_DAYS,
            "actual_trade_days": actual_tdays,
            "sample_target": len(picked),
            "sample_ok": ok_stocks,
            "universe_total": universe_total,
            "raw_entry_rows": len(all_rows),
            "fee_pct": BT_FEE_PCT,
            "date_from": all_dates[0] if all_dates else "-",
            "date_to": all_dates[-1] if all_dates else "-",
            "mid_date": mid_date,
            "elapsed_sec": elapsed,
        },
        "entry_modes": v13.ENTRY_MODES,
        "entry_cn": v13.ENTRY_MODE_CN,
        "exit_modes": v13.EXIT_MODES,
        "exit_cn": v13.EXIT_MODE_CN,
        "pat_cn": v13.V13_PATTERN_CN,
        "scope_labels": scope_labels,
        "baseline": baseline,
        "top_combos": top_combos,
        "matrices": matrices,
        "entry_summary": entry_summary,
        "exit_summary": exit_summary,
        "support_audit": support_audit,
        "regime_audit": regime_audit,
        "pattern_audit": pattern_audit,
        "curves": {"dates": all_dates, "items": curve_items},
        "diagnosis": diagnosis,
    }
    render_report(report)
    print(
        f"🏁 V14.0全矩阵赛马完成！耗时 {elapsed}s | 有效交易日 {actual_tdays} 天 | 入场总样本 {len(all_rows)} 笔 | 双半场稳赢 {sum(1 for c in top_combos if c['both_pos'])} 组",
        flush=True,
    )


if __name__ == "__main__":
    run_backtest()