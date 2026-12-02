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

# 拉取 620 根日K（前 120 根做均线/筹码预热，真实有效回测约 490+ 交易日 = 完整 2 年）
BT_DAYS = int(os.environ.get("BT_DAYS", "620") or 620)
BT_SAMPLE_SIZE = int(os.environ.get("BT_SAMPLE_SIZE", "1200") or 1200)
BT_BIGCAP_SIZE = int(os.environ.get("BT_BIGCAP_SIZE", "0") or 0)
BT_FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or 0.20)
BT_WORKERS = int(os.environ.get("BT_WORKERS", "12") or 12)
BT_SEED = int(os.environ.get("BT_SEED", "20261202") or 20261202)
BT_MIN_VALID_SAMPLES = 40


def sample_v13_universe(sample_size=320, bigcap_size=80, seed=20261202):
    """分层抽样沪深主板：15~500亿(小/中/大三层) + 500~1500亿(主线容量中军层)"""
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)

    buckets = {"small": [], "mid": [], "large": [], "bigcap": []}
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q.get("close", 0.0) < 2.5 or q.get("prev_close", 0.0) <= 0:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if mv < 15.0 or mv > 1500.0:
            continue
        if mv < 50.0:
            buckets["small"].append(q)
        elif mv < 150.0:
            buckets["mid"].append(q)
        elif mv <= 500.0:
            buckets["large"].append(q)
        else:
            buckets["bigcap"].append(q)

    rng = random.Random(seed)
    for k in buckets:
        buckets[k].sort(key=lambda x: x["code"])
        rng.shuffle(buckets[k])

    avail_15_500 = len(buckets["small"]) + len(buckets["mid"]) + len(buckets["large"])
    avail_bigcap = len(buckets["bigcap"])
    total_avail = avail_15_500 + avail_bigcap

    n_s = min(len(buckets["small"]), int(round(sample_size * 0.45)))
    n_m = min(len(buckets["mid"]), int(round(sample_size * 0.35)))
    n_l = min(len(buckets["large"]), sample_size - n_s - n_m)
    picked = buckets["small"][:n_s] + buckets["mid"][:n_m] + buckets["large"][:n_l]
    if len(picked) < sample_size:
        used = {x["code"] for x in picked}
        rest = [x for b in ("small", "mid", "large") for x in buckets[b] if x["code"] not in used]
        picked.extend(rest[:sample_size - len(picked)])

    picked.extend(buckets["bigcap"][:min(len(buckets["bigcap"]), bigcap_size)])
    return picked, total_avail, avail_bigcap


def simulate_stock_v13(q, df, idx_map, peer_name, peer_close_map, fee_pct=0.20, chip_lookback=620):
    """V13.0 严格因果逐日全形态 3 日确定性赛马（零未来函数、真实 T+1 交割）"""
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
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))

    trades = []
    last_bar_by_pat = {}
    start_i = 120
    end_i = n - 5

    for i in range(start_i, end_i):
        mkt_is_freeze = bool(s["mkt_freeze"][i])
        mkt_is_diverge = bool(s["mkt_diverge"][i])
        regime = "冰点" if mkt_is_freeze else ("分化" if mkt_is_diverge else "暖盘")
        mb_sim = {"is_freeze": mkt_is_freeze, "is_diverge": mkt_is_diverge}

        hits = v13.evaluate_all_v13_patterns(
            s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val, market_breadth=mb_sim
        )
        for res in hits:
            pool = res["pool"]
            if pool in last_bar_by_pat and (i - last_bar_by_pat[pool]) <= 3:
                continue

            if res.get("next_open_entry"):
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
                stop_eff = float(res["stop_line"])
                sell_eff = float(res["sell_lo"])

            if k3 >= n:
                continue

            bars_3d = [
                (float(O[k1]), float(H[k1]), float(L[k1]), float(C[k1])),
                (float(O[k2]), float(H[k2]), float(L[k2]), float(C[k2])),
                (float(O[k3]), float(H[k3]), float(L[k3]), float(C[k3])),
            ]
            sim = v13.simulate_3d_certainty(entry, stop_eff, sell_eff, bars_3d, fee_pct=fee_pct)
            if not sim:
                continue

            up_pct = (sell_eff - entry) / entry * 100.0
            dn_pct = (entry - stop_eff) / entry * 100.0
            rr_val = 0.0 if (dn_pct <= 0.1 or up_pct <= 0.0) else round(up_pct / max(dn_pct, 1.5), 2)

            last_bar_by_pat[pool] = i
            trades.append({
                "date": dates[i],
                "code": q["code"],
                "name": q["name"],
                "mv": round(mv, 0),
                "pool": pool,
                "hit_word": res.get("hit_word", ""),
                "score": int(res.get("score", 0)),
                "rr": rr_val,
                "regime": regime,
                "entry": round(entry, 2),
                "sell_target": round(sell_eff, 2),
                "stop_line": round(stop_eff, 2),
                "max_3d": sim["max_3d"],
                "min_3d": sim["min_3d"],
                "ret_t1": sim["ret_t1"],
                "ret_t2": sim["ret_t2"],
                "ret_t3": sim["ret_t3"],
                "ret_rule_3d": sim["ret_rule_3d"],
                "exit_tag": sim["exit_tag"],
                "hit_stop": sim["hit_stop"],
                "hit_tp": sim["hit_tp"],
            })
    return trades


def build_curves_v13(trades):
    all_dates = sorted({t["date"] for t in trades})
    if not all_dates:
        return {"dates": [], "series": {}}
    keys = ["V13_NO_DIV", "V13_ALL"] + v13.V13_PATTERNS
    by_key_date = {k: {} for k in keys}

    for t in trades:
        d = t["date"]
        p = t["pool"]
        r = t["ret_rule_3d"]
        by_key_date[p].setdefault(d, []).append(r)
        by_key_date["V13_ALL"].setdefault(d, []).append(r)
        if t["regime"] != "分化" and t["score"] >= 54:
            w_r = r * (1.3 if t["regime"] == "冰点" else 1.0)
            by_key_date["V13_NO_DIV"].setdefault(d, []).append(w_r)

    series = {}
    for k in keys:
        nav = 1.0
        curve = []
        dmap = by_key_date[k]
        for d in all_dates:
            rets = dmap.get(d)
            if rets:
                nav *= max(0.5, 1.0 + float(np.mean(rets)) / 100.0)
            curve.append(round((nav - 1.0) * 100.0, 2))
        series[k] = curve
    return {"dates": all_dates, "series": series}


def build_diagnosis_v13(by_pattern, half_split, by_regime, by_score, no_div_high):
    notes = []
    if no_div_high["cnt"] > 0:
        notes.append(
            f"🎯 <b>V13.0 全形态过滤版（技分≥54 + 剔除分化市 · 3日四色纪律）</b>：共 {no_div_high['cnt']} 笔，"
            f"3日给肉≥2.5%概率 <b>{no_div_high['pop25']}%</b>，3日扣费均益 <b>{no_div_high['avg_3d']:+.2f}%</b>，"
            f"胜率 <b>{no_div_high['win_3d']}%</b> / 盈亏比 <b>{no_div_high['pl_ratio']}</b>。"
        )
    winners, losers, low_samp = [], [], []
    for p in v13.V13_PATTERNS:
        st = by_pattern.get(p) or {}
        hs = half_split.get(p) or {}
        cn = v13.V13_PATTERN_CN.get(p, p)
        if st.get("cnt", 0) < BT_MIN_VALID_SAMPLES:
            low_samp.append(f"{cn}({st.get('cnt', 0)}笔)")
            continue
        h1_avg = hs.get("h1", {}).get("avg_3d", 0.0)
        h2_avg = hs.get("h2", {}).get("avg_3d", 0.0)
        if st["avg_3d"] > 0 and h1_avg > -0.35 and h2_avg > -0.35:
            winners.append(f"{cn}({st['avg_3d']:+.2f}%·给肉{st['pop25']}%)")
        elif st["avg_3d"] <= 0:
            losers.append(f"{cn}({st['avg_3d']:+.2f}%)")
    if winners:
        notes.append("✅ <b>建议保留做加权的真赢家形态（样本≥40且前后半场稳健）</b>：" + " ｜ ".join(winners) + "。")
    if losers:
        notes.append("✂️ <b>建议直接做减法砍掉的负期望形态</b>：" + " ｜ ".join(losers) + "。")
    if low_samp:
        notes.append("⚠️ <b>样本量不足40笔（防碰运气，暂不直接下结论，交由前向追踪池观察）</b>：" + "、".join(low_samp) + "。")

    ice = by_regime.get("冰点", {})
    warm = by_regime.get("暖盘", {})
    div = by_regime.get("分化", {})
    notes.append(
        f"🌡️ <b>择时铁律复核（3日扣费均益）</b>：冰点 <b>{ice.get('avg_3d', 0):+.2f}%</b>({ice.get('cnt', 0)}笔) / "
        f"暖盘 <b>{warm.get('avg_3d', 0):+.2f}%</b>({warm.get('cnt', 0)}笔) / "
        f"分化 <b>{div.get('avg_3d', 0):+.2f}%</b>({div.get('cnt', 0)}笔)。"
    )
    sc_hi = by_score.get("54~65分", {})
    sc_lo = by_score.get("<46分", {})
    notes.append(
        f"📐 <b>打分精准度核验</b>：54~65分高分档均益 <b>{sc_hi.get('avg_3d', 0):+.2f}%</b>（给肉{sc_hi.get('pop25', 0)}%）"
        f" vs <46分低分档 <b>{sc_lo.get('avg_3d', 0):+.2f}%</b>。"
    )
    return notes


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V13.0 全形态 3日确定性 · 2年赛马验真报告</title>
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
    .wrap { max-width: 1320px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; background: #0f1624; border: 1px solid #1e293b; border-radius: 14px; padding: 13px 15px; margin-bottom: 10px; }
    h1 { margin: 0; font-size: 18px; color: #facc15; }
    .meta { font-size: 12px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }
    .nav-btns { display: flex; gap: 7px; flex-wrap: wrap; }
    .nav-btn { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 9px; padding: 7px 11px; font-size: 12.2px; font-weight: 700; text-decoration: none; }
    .nav-btn.gold { background: #854d0e; border-color: #eab308; color: #fef08a; }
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
    table { width: 100%; border-collapse: collapse; min-width: 860px; font-size: 12.3px; }
    th, td { padding: 8px 6px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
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
    .pill.ok { background: rgba(22,163,74,0.25); color: #86efac; }
    .pill.cut { background: rgba(220,38,38,0.25); color: #fca5a5; }
    .pill.wait { background: rgba(217,119,6,0.25); color: #fde68a; }
    #navChart { width: 100%; height: 320px; }
    .grid2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
    @media (max-width: 820px) { .grid2 { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V13.0 六大形态 3日确定性 · 2年全主板赛马报告</h1>
        <div class="meta" id="metaTxt">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="nav-btn gold" href="./forward.html">📊 轨道二·前向追踪池</a>
        <a class="nav-btn" href="./index.html">← 返回盯盘看板</a>
      </div>
    </div>
    <div class="disclaimer">
      📌 <b>V13.0 赛马铁律</b>：把现役 2 大主力 + 查缺补漏 4 大新形态放进同一把<b>「3日内确定性」</b>尺子下公平赛马（全样本扣双边费 <b><span id="feeDisp">0.20</span>%</b>）。只有<b>样本≥40笔 + 前后半场双验真稳健</b>的形态才留，其余直接做减法砍掉！老王明暗盘/主线补涨/公告催化同步在「📊 轨道二·前向追踪池」实盘验真。
    </div>
    <div class="kpis" id="kpiRow"></div>
    <div class="card">
      <h2>🧠 打假员自动赛马结论（留谁 vs 砍谁） <span>防过拟合 · 前后半场交叉验证</span></h2>
      <ul class="diag-list" id="diagList"></ul>
    </div>
    <div class="card">
      <h2>🏆 维度一：6大形态 3日内确定性赛马总表 <span>统一考核3日给肉 / 防坑 / 四色3日净收益 / 逐日衰减</span></h2>
      <div class="tbl-box">
        <table>
          <thead>
            <tr>
              <th>形态 / 模式</th>
              <th>样本数</th>
              <th>3日给肉≥2.5%</th>
              <th>3日给肉≥4%</th>
              <th>3日深坑≤-3.5%</th>
              <th>红线触发率</th>
              <th>四色3日胜率</th>
              <th>四色3日均益</th>
              <th>盈亏比</th>
              <th>T+1 / T+2 / T+3</th>
              <th>前半场 / 后半场</th>
              <th>建议</th>
            </tr>
          </thead>
          <tbody id="engTbody"></tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <h2>📈 6大形态累计收益曲线对比（金线 = 技分≥54无分化过滤版） <span>点击图例可单独开关</span></h2>
      <div id="navChart"></div>
    </div>
    <div class="grid2">
      <div class="card">
        <h2>🌡️ 维度二：大盘择时 &amp; 技术分档位验真 <span>全形态样本（3日四色纪律）</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>切片维度</th><th>样本</th><th>给肉≥2.5%</th><th>深坑≤-3.5%</th><th>3日胜率</th><th>3日均益</th></tr></thead><tbody id="sliceTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>📏 维度三：动量赔率分段验真 <span>核验强动量(&lt;1.20) vs 弱动量(≥1.20)</span></h2>
        <div class="tbl-box"><table style="min-width:460px;"><thead><tr><th>赔率档位</th><th>样本</th><th>给肉≥2.5%</th><th>深坑≤-3.5%</th><th>3日胜率</th><th>3日均益</th></tr></thead><tbody id="rrTbody"></tbody></table></div>
      </div>
    </div>
    <div class="card">
      <h2>🧾 最近 50 笔历史赛马触发明细 <span>透明核查每笔买卖与3日结局</span></h2>
      <div class="tbl-box">
        <table>
          <thead>
            <tr><th>信号日</th><th>股票(市值)</th><th>形态</th><th>技分</th><th>大盘</th><th>买入价</th><th>3日最高</th><th>3日最大坑</th><th>四色3日收益</th><th>退出方式</th><th>T+1/T+2/T+3</th></tr>
          </thead>
          <tbody id="recentTbody"></tbody>
        </table>
      </div>
    </div>
  </div>
<script>
const REPORT = __REPORT_JSON__;
const PAT_CN = Object.assign({
  V13_NO_DIV: "🏆 V13精选(技分≥54·无分化)",
  V13_ALL: "📋 全形态全天候汇总",
}, REPORT.pattern_cn || {});

function clsVal(v){ return v > 0 ? "up" : (v < 0 ? "dn" : ""); }
function fmtPct(v){ const n = Number(v || 0); return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`; }

document.getElementById("feeDisp").textContent = Number(REPORT.meta.fee_pct || 0.2).toFixed(2);
document.getElementById("metaTxt").textContent =
  `生成：${REPORT.meta.run_ts} ｜ 真实回测区间：${REPORT.meta.date_from} ~ ${REPORT.meta.date_to}（有效 ${REPORT.meta.actual_trade_days} 交易日 / 拉取 ${REPORT.meta.fetch_days} 根K线）｜ 抽样：${REPORT.meta.sample_ok}/${REPORT.meta.sample_target}只（含500-1500亿中军）｜ 耗时：${REPORT.meta.elapsed_sec}秒`;

const hi = REPORT.v13_no_div || REPORT.overall;
const al = REPORT.overall;
document.getElementById("kpiRow").innerHTML = `
  <div class="kpi core"><div class="k">🏆 V13精选(≥54无分化) 3日均益</div><div class="v ${clsVal(hi.avg_3d)}">${fmtPct(hi.avg_3d)}</div><div class="s">样本 ${hi.cnt} 笔 · 胜率 ${hi.win_3d}% / 盈亏比 ${hi.pl_ratio}</div></div>
  <div class="kpi core"><div class="k">🎯 3日给肉确定性(≥2.5% / ≥4%)</div><div class="v" style="color:#38bdf8;">${hi.pop25}% / ${hi.pop40}%</div><div class="s">3日内盘中深坑≤-3.5%占比 ${hi.pit35}%</div></div>
  <div class="kpi"><div class="k">📋 6大形态全天候 3日均益</div><div class="v ${clsVal(al.avg_3d)}">${fmtPct(al.avg_3d)}</div><div class="s">总样本 ${al.cnt} 笔 · 给肉≥2.5%达 ${al.pop25}%</div></div>
  <div class="kpi"><div class="k">⚖️ 前后半场分割点</div><div class="v" style="color:#facc15;font-size:16px;">${REPORT.meta.mid_date || "-"}</div><div class="s">验证牛熊/退潮切换是否过拟合</div></div>
`;

document.getElementById("diagList").innerHTML = (REPORT.diagnosis || []).map(x => `<li>${x}</li>`).join("");

const rowEntries = [["V13_NO_DIV", hi], ["V13_ALL", al]].concat(Object.entries(REPORT.by_pattern || {}));
document.getElementById("engTbody").innerHTML = rowEntries.map(([k, st]) => {
  const hs = (REPORT.half_split || {})[k];
  const hsTxt = hs ? `<span class="${clsVal(hs.h1.avg_3d)}">${fmtPct(hs.h1.avg_3d)}</span> / <span class="${clsVal(hs.h2.avg_3d)}">${fmtPct(hs.h2.avg_3d)}</span>` : "-";
  let verdict = `<span class="pill">基准</span>`;
  if (k !== "V13_NO_DIV" && k !== "V13_ALL") {
    if (st.cnt < 40) verdict = `<span class="pill wait">样本&lt;40待前向</span>`;
    else if (st.avg_3d > 0 && (!hs || (hs.h1.avg_3d > -0.35 && hs.h2.avg_3d > -0.35))) verdict = `<span class="pill ok">✅ 留用</span>`;
    else if (st.avg_3d > 0) verdict = `<span class="pill wait">⚠️ 半场波动</span>`;
    else verdict = `<span class="pill cut">✂️ 建议砍掉</span>`;
  }
  return `
    <tr class="${k === 'V13_NO_DIV' ? 'row-core' : ''}">
      <td><b>${PAT_CN[k] || k}</b></td>
      <td>${st.cnt}</td>
      <td class="${st.pop25 >= 50 ? 'good' : ''}">${st.pop25}%</td>
      <td>${st.pop40}%</td>
      <td class="${st.pit35 >= 45 ? 'bad' : ''}">${st.pit35}%</td>
      <td>${st.stop_rate}%</td>
      <td class="${st.win_3d >= 50 ? 'good' : (st.win_3d < 44 ? 'bad' : 'warn')}">${st.win_3d}%</td>
      <td class="${clsVal(st.avg_3d)}">${fmtPct(st.avg_3d)}</td>
      <td><b>${st.pl_ratio}</b></td>
      <td><span class="${clsVal(st.avg_t1)}">${fmtPct(st.avg_t1)}</span> / <span class="${clsVal(st.avg_t2)}">${fmtPct(st.avg_t2)}</span> / <span class="${clsVal(st.avg_t3)}">${fmtPct(st.avg_t3)}</span></td>
      <td>${hsTxt}</td>
      <td>${verdict}</td>
    </tr>
  `;
}).join("");

const sliceList = [];
Object.entries(REPORT.by_regime || {}).forEach(([k, st]) => sliceList.push([`大盘·${k}`, st]));
Object.entries(REPORT.by_score || {}).forEach(([k, st]) => sliceList.push([`技术分·${k}`, st]));
document.getElementById("sliceTbody").innerHTML = sliceList.map(([lbl, st]) => `
  <tr><td><b>${lbl}</b></td><td>${st.cnt}</td><td>${st.pop25}%</td><td>${st.pit35}%</td><td>${st.win_3d}%</td><td class="${clsVal(st.avg_3d)}">${fmtPct(st.avg_3d)}</td></tr>
`).join("");

document.getElementById("rrTbody").innerHTML = Object.entries(REPORT.by_rr || {}).map(([k, st]) => `
  <tr><td><b>${k}</b></td><td>${st.cnt}</td><td>${st.pop25}%</td><td>${st.pit35}%</td><td>${st.win_3d}%</td><td class="${clsVal(st.avg_3d)}">${fmtPct(st.avg_3d)}</td></tr>
`).join("");

document.getElementById("recentTbody").innerHTML = (REPORT.recent_trades || []).map(t => `
  <tr>
    <td>${t.date}</td>
    <td><b>${t.name}</b> <span style="color:#64748b;">${t.code}·${t.mv}亿</span></td>
    <td>${PAT_CN[t.pool] || t.pool}</td>
    <td>${t.score}</td>
    <td>${t.regime}</td>
    <td>${t.entry}</td>
    <td class="${clsVal(t.max_3d)}">${fmtPct(t.max_3d)}</td>
    <td class="dn">${fmtPct(t.min_3d)}</td>
    <td class="${clsVal(t.ret_rule_3d)}">${fmtPct(t.ret_rule_3d)}</td>
    <td><span class="pill">${t.exit_tag}</span></td>
    <td>${fmtPct(t.ret_t1)} / ${fmtPct(t.ret_t2)} / ${fmtPct(t.ret_t3)}</td>
  </tr>
`).join("");

setTimeout(() => {
  if (typeof echarts === "undefined" || !REPORT.curves || !REPORT.curves.dates.length) return;
  const ch = echarts.init(document.getElementById("navChart"));
  const colors = {
    V13_NO_DIV: "#facc15", V13_ALL: "#94a3b8", DRAGON: "#f43f5e", KW_RES: "#a855f7",
    ZT_REBOUND: "#38bdf8", BOX_BREAK: "#22c55e", GAP_BREAK: "#fb923c", BIG_CAP_START: "#e879f9"
  };
  const series = Object.entries(REPORT.curves.series).map(([k, arr]) => ({
    name: PAT_CN[k] || k,
    type: "line",
    data: arr,
    showSymbol: false,
    lineStyle: { width: k === "V13_NO_DIV" ? 3.2 : (k === "V13_ALL" ? 1.5 : 1.9), type: k === "V13_ALL" ? "dashed" : "solid", color: colors[k] || "#94a3b8" },
  }));
  ch.setOption({
    backgroundColor: "#0b0e14",
    tooltip: { trigger: "axis", valueFormatter: v => (v > 0 ? "+" : "") + v + "%" },
    legend: { top: 4, textStyle: { color: "#cbd5e1", fontSize: 11 } },
    grid: { left: 48, right: 16, top: 64, bottom: 26 },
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
    html = HTML_TEMPLATE.replace("__REPORT_JSON__", rep_str)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V13.0 全形态3日确定性赛马报告已生成：{HTML_OUT} 与 {JSON_OUT}", flush=True)


def run_backtest():
    t0 = time.time()
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    print(
        f"🚀 启动 V13.0 六大形态2年3日确定性赛马（抽样={BT_SAMPLE_SIZE}+{BT_BIGCAP_SIZE}中军 · K线={BT_DAYS}根 · 扣费={BT_FEE_PCT}%）",
        flush=True,
    )
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("❌ 获取上证历史指数失败，退出。", flush=True)
        return
    v98.preload_peer_benchmarks(days=BT_DAYS)
    picked, universe_total, avail_bigcap = sample_v13_universe(
        sample_size=BT_SAMPLE_SIZE, bigcap_size=BT_BIGCAP_SIZE, seed=BT_SEED
    )
    print(
        f"分层抽样完成：{len(picked)} 只（含 500-1500亿中军 {min(avail_bigcap, BT_BIGCAP_SIZE)} 只 / 主板总池 {universe_total} 只），开始并发回测...",
        flush=True,
    )

    all_trades = []
    ok_stocks = 0

    def _worker(q):
        df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
        if df.empty or len(df) < 135:
            return None
        peer_name, peer_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=BT_DAYS)
        return simulate_stock_v13(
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
            if done_cnt % 60 == 0 or done_cnt == len(picked):
                print(f"  进度：{done_cnt}/{len(picked)} | 有效股：{ok_stocks} | 累计信号：{len(all_trades)} 笔", flush=True)

    all_trades.sort(key=lambda x: (x["date"], x["code"]))
    all_dates = sorted({t["date"] for t in all_trades})
    mid_date = all_dates[len(all_dates) // 2] if all_dates else ""

    overall = v13.calc_3d_metrics(all_trades)
    no_div_trades = [t for t in all_trades if t["regime"] != "分化" and t["score"] >= 54]
    v13_no_div = v13.calc_3d_metrics(no_div_trades)

    by_pattern = {}
    half_split = {}
    for p in v13.V13_PATTERNS:
        pts = [t for t in all_trades if t["pool"] == p]
        by_pattern[p] = v13.calc_3d_metrics(pts)
        half_split[p] = {
            "h1": v13.calc_3d_metrics([t for t in pts if mid_date and t["date"] < mid_date]),
            "h2": v13.calc_3d_metrics([t for t in pts if mid_date and t["date"] >= mid_date]),
        }
    half_split["V13_NO_DIV"] = {
        "h1": v13.calc_3d_metrics([t for t in no_div_trades if mid_date and t["date"] < mid_date]),
        "h2": v13.calc_3d_metrics([t for t in no_div_trades if mid_date and t["date"] >= mid_date]),
    }
    half_split["V13_ALL"] = {
        "h1": v13.calc_3d_metrics([t for t in all_trades if mid_date and t["date"] < mid_date]),
        "h2": v13.calc_3d_metrics([t for t in all_trades if mid_date and t["date"] >= mid_date]),
    }

    by_regime = {
        "冰点": v13.calc_3d_metrics([t for t in all_trades if t["regime"] == "冰点"]),
        "暖盘": v13.calc_3d_metrics([t for t in all_trades if t["regime"] == "暖盘"]),
        "分化": v13.calc_3d_metrics([t for t in all_trades if t["regime"] == "分化"]),
    }
    by_score = {
        "<46分": v13.calc_3d_metrics([t for t in all_trades if t["score"] < 46]),
        "46~53分": v13.calc_3d_metrics([t for t in all_trades if 46 <= t["score"] < 54]),
        "54~65分": v13.calc_3d_metrics([t for t in all_trades if t["score"] >= 54]),
    }
    by_rr = {
        "<0.75 (强动量)": v13.calc_3d_metrics([t for t in all_trades if t["rr"] < 0.75]),
        "0.75~1.20 (正常)": v13.calc_3d_metrics([t for t in all_trades if 0.75 <= t["rr"] < 1.20]),
        ">=1.20 (弱动量)": v13.calc_3d_metrics([t for t in all_trades if t["rr"] >= 1.20]),
    }

    curves = build_curves_v13(all_trades)
    diagnosis = build_diagnosis_v13(by_pattern, half_split, by_regime, by_score, v13_no_div)
    elapsed = round(time.time() - t0, 1)

    report = {
        "meta": {
            "run_ts": now_str,
            "fetch_days": BT_DAYS,
            "actual_trade_days": len([d for d in idx_map if all_dates and all_dates[0] <= d <= all_dates[-1]]) if all_dates else 0,

            "sample_target": len(picked),
            "sample_ok": ok_stocks,
            "universe_total": universe_total,
            "fee_pct": BT_FEE_PCT,
            "date_from": all_dates[0] if all_dates else "-",
            "date_to": all_dates[-1] if all_dates else "-",
            "mid_date": mid_date,
            "elapsed_sec": elapsed,
        },
        "pattern_cn": v13.V13_PATTERN_CN,
        "v13_no_div": v13_no_div,
        "overall": overall,
        "by_pattern": by_pattern,
        "half_split": half_split,
        "by_regime": by_regime,
        "by_score": by_score,
        "by_rr": by_rr,
        "curves": curves,
        "diagnosis": diagnosis,
        "recent_trades": list(reversed(all_trades[-50:])),
    }
    render_report(report)
    print(
        f"🏁 V13.0赛马完成！耗时 {elapsed}s | 有效交易日 {len(all_dates)} 天 | V13精选 {v13_no_div['cnt']} 笔(给肉≥2.5%: {v13_no_div['pop25']}%, 3日均益: {v13_no_div['avg_3d']:+.2f}%)",
        flush=True,
    )


if __name__ == "__main__":
    run_backtest()