import datetime
import json
import math
import os
import random
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import requests

import core_v98 as v98

HTML_OUT = "docs/backtest.html"
MD_OUT = "docs/backtest_report.md"
JSON_OUT = "docs/backtest_summary.json"

DING_WEBHOOK = (os.environ.get("DING_WEBHOOK") or os.environ.get("DINGTALK_WEBHOOK") or "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()

BT_DAYS = int(v98.to_float(os.environ.get("BT_DAYS"), 220))
BT_SAMPLE_SIZE = int(v98.to_float(os.environ.get("BT_SAMPLE_SIZE"), 360))
MV_MIN = v98.to_float(os.environ.get("MV_MIN"), 15.0)
MV_MAX = v98.to_float(os.environ.get("MV_MAX"), 800.0)
COST_RT = v98.to_float(os.environ.get("COST_RT"), 0.0025)          # 双向总交易摩擦（佣金+印花税+常规滑点=0.25%）
INTRA_STOP_SLIP = 0.0030                                           # 盘中破位瞬间额外滑点 0.30%
MAX_HOLD_DAYS = 5
MAX_SLOTS = 5                                                      # 5槽位等权纪律组合（单票20%）

TRACK_NAMES = {
    "BOTTOM_START": "底部启动(底启)",
    "MID_START": "中部启动(中启)",
    "RIGHT": "右侧共振(突/攻/推/吸)",
    "DRAGON_BOARD": "龙头强板(次日开盘接)",
    "BOTTOM_SEED": "抗跌大底(潜伏苗头)",
}

BT_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V10.2 机构级逐日盯市历史回测报告</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <script>
    (function fallbackEcharts(urls, idx) {
      if (window.echarts || idx >= urls.length) return;
      var s = document.createElement("script");
      s.src = urls[idx];
      s.onerror = function() { fallbackEcharts(urls, idx + 1); };
      document.head.appendChild(s);
    })([
      "https://cdn.staticfile.net/echarts/5.5.0/echarts.min.js",
      "https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"
    ], 0);
  </script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #0b0e14; color: #e2e8f0; padding: 12px; }
    .wrap { max-width: 1220px; margin: 0 auto; }
    .card { background: #111827; border: 1px solid #243047; border-radius: 12px; padding: 14px; margin-bottom: 12px; }
    h1 { font-size: 18px; margin: 0 0 6px 0; color: #ffd60a; }
    h2 { font-size: 15px; margin: 0 0 10px 0; color: #38bdf8; }
    .meta { font-size: 12px; color: #94a3b8; line-height: 1.6; }
    .warn-box { background: #2c1c0f; border: 1px solid #b45309; color: #fde68a; border-radius: 9px; padding: 9px 11px; font-size: 12px; line-height: 1.6; margin-top: 8px; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 10px; }
    .kpi { background: #162033; border: 1px solid #26354d; border-radius: 9px; padding: 10px 8px; text-align: center; }
    .kpi .k { font-size: 11px; color: #94a3b8; }
    .kpi .v { font-size: 17px; font-weight: 800; margin-top: 3px; }
    .kpi .s { font-size: 11px; color: #cbd5e1; margin-top: 2px; }
    .up { color: #f87171; }
    .dn { color: #4ade80; }
    .hi { color: #ffd60a; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; }
    table { width: 100%; border-collapse: collapse; min-width: 840px; font-size: 12.5px; }
    th, td { padding: 8px 6px; text-align: center; border-bottom: 1px solid #1f2937; white-space: nowrap; }
    th { background: #162033; color: #cbd5e1; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; padding-left: 10px; }
    #eqChart { width: 100%; height: 295px; }
    .back-link { display: inline-block; margin-bottom: 10px; color: #38bdf8; font-size: 13px; text-decoration: none; font-weight: 700; }
    .verdict { font-size: 13px; line-height: 1.75; color: #e2e8f0; }
    .verdict li { margin-bottom: 5px; }
    @media (max-width: 640px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
  </style>
</head>
<body>
  <div class="wrap">
    <a class="back-link" href="./index.html">← 返回 V10.2 全天候实战终端</a>
    <div class="card">
      <h1>📊 V10.2 机构级历史回测体检报告（逐日盯市 · 零水分）</h1>
      <div class="meta" id="metaInfo"></div>
      <div class="warn-box">
        <b>⚠️ 量化审计口径：</b>① 本回测测的是<b>未叠加老王 L2 暗盘</b>的纯 V10.2 技术底座；② 组合采用<b>逐日盯市（MTM）净值</b>计算真实最大回撤，且严格隔离 09:30 开盘与 15:00 收盘资金流（杜绝同日资金穿越）；③ 已扣双向 <b>0.25%</b> 摩擦，盘中止损额外扣 <b>0.30%</b> 破位滑点，一字涨停不追、一字跌停顺延卖出；④ 免费源仅含当前在市主板股，存在约 2%~4% 幸存者偏差，建议重点看<b>超额收益与盈亏比</b>。
      </div>
      <div class="kpi-grid" id="kpiGrid"></div>
    </div>

    <div class="card">
      <h2>📈 5槽位逐日盯市组合资金曲线：收盘止损 vs 盘中破位止损 vs 上证指数</h2>
      <div id="eqChart"></div>
    </div>

    <div class="card">
      <h2>🎯 分赛道信号真实统计（尾盘买 · 对比「收盘止损」与「盘中最低价止损」）</h2>
      <div class="tbl-box"><table id="trackTbl"></table></div>
    </div>

    <div class="card">
      <h2>⚖️ 执行时点对比：T+1 次日开盘买（检验隔夜跳空后的真实期望）</h2>
      <div class="tbl-box"><table id="openTbl"></table></div>
    </div>

    <div class="card">
      <h2>🧠 量化诊断结论（哪些赛道真赚钱、盘中止损会不会被洗出去）</h2>
      <ul class="verdict" id="diagList"></ul>
    </div>
  </div>

<script>
const R = __REPORT_JSON__;

function fmtP(v) {
  if (v == null || isNaN(v)) return "-";
  const cls = v > 0 ? "up" : (v < 0 ? "dn" : "");
  return `<span class="${cls}">${v >= 0 ? "+" : ""}${Number(v).toFixed(2)}%</span>`;
}

document.getElementById("metaInfo").innerHTML =
  `生成时间：${R.generated_at} ｜ 完整回测区间：<b>${R.start_date} ~ ${R.end_date}</b>（${R.bt_days} 交易日） ｜ 样本：<b>${R.tested_stocks}</b> 只主板股（市值 ${R.mv_min}~${R.mv_max}亿） ｜ 有效信号：<b>${R.total_signals}</b> 次`;

const pc = R.portfolio_close;
const pi = R.portfolio_intra;
document.getElementById("kpiGrid").innerHTML = `
  <div class="kpi">
    <div class="k">组合收益（收盘止损）</div>
    <div class="v ${pc.total_ret >= 0 ? 'up' : 'dn'}">${pc.total_ret >= 0 ? '+' : ''}${pc.total_ret.toFixed(2)}%</div>
    <div class="s">MTM最大回撤 -${pc.max_dd.toFixed(2)}%</div>
  </div>
  <div class="kpi">
    <div class="k">组合收益（盘中L破即止损）</div>
    <div class="v ${pi.total_ret >= 0 ? 'up' : 'dn'}">${pi.total_ret >= 0 ? '+' : ''}${pi.total_ret.toFixed(2)}%</div>
    <div class="s">MTM最大回撤 -${pi.max_dd.toFixed(2)}%</div>
  </div>
  <div class="kpi">
    <div class="k">同期上证指数</div>
    <div class="v ${pc.sh_ret >= 0 ? 'up' : 'dn'}">${pc.sh_ret >= 0 ? '+' : ''}${pc.sh_ret.toFixed(2)}%</div>
    <div class="s">收盘超额 ${(pc.total_ret - pc.sh_ret) >= 0 ? '+' : ''}${(pc.total_ret - pc.sh_ret).toFixed(2)}%</div>
  </div>
  <div class="kpi">
    <div class="k">组合胜率 / 盈亏比</div>
    <div class="v hi">${pc.win_rate.toFixed(1)}% / ${pc.pl_ratio.toFixed(2)}</div>
    <div class="s">盘中止损 ${pi.win_rate.toFixed(1)}% / ${pi.pl_ratio.toFixed(2)}</div>
  </div>
`;

function renderTrackTable(elId, rows, isNextOpen) {
  const hdr = isNextOpen
    ? "<tr><th>赛道</th><th>可成交样本</th><th>开→T+2均益</th><th>开→T+5均益</th><th>收盘止损胜率/盈亏比</th><th>收盘止损期望</th><th>盘中止损期望</th><th>最大连亏</th></tr>"
    : "<tr><th>赛道</th><th>信号数</th><th>T+1均益</th><th>T+3均益</th><th>T+5均益</th><th>收盘止损胜率/盈亏比</th><th>收盘止损期望</th><th>盘中L止损期望</th><th>盘中止损率</th></tr>";
  const body = rows.map(x => {
    if (isNextOpen) {
      return `<tr>
        <td><b>${x.label}</b></td><td>${x.count}</td>
        <td>${fmtP(x.avg_d1)}</td><td>${fmtP(x.avg_d5)}</td>
        <td><b>${x.disc_win_rate.toFixed(1)}%</b> / ${x.pl_ratio.toFixed(2)}</td>
        <td><b>${fmtP(x.disc_exp)}</b></td>
        <td><b>${fmtP(x.intra_exp)}</b></td>
        <td>${x.max_consec_loss} 次</td>
      </tr>`;
    }
    return `<tr>
      <td><b>${x.label}</b></td><td>${x.count}</td>
      <td>${fmtP(x.avg_d1)}</td><td>${fmtP(x.avg_d3)}</td><td>${fmtP(x.avg_d5)}</td>
      <td><b>${x.disc_win_rate.toFixed(1)}%</b> / ${x.pl_ratio.toFixed(2)}</td>
      <td><b>${fmtP(x.disc_exp)}</b></td>
      <td><b>${fmtP(x.intra_exp)}</b></td>
      <td>${x.intra_stop_rate.toFixed(1)}%</td>
    </tr>`;
  }).join("");
  document.getElementById(elId).innerHTML = `<thead>${hdr}</thead><tbody>${body || '<tr><td colspan="9">暂无样本</td></tr>'}</tbody>`;
}

renderTrackTable("trackTbl", R.tracks_close, false);
renderTrackTable("openTbl", R.tracks_next_open, true);
document.getElementById("diagList").innerHTML = (R.diagnostics || []).map(x => `<li>${x}</li>`).join("");

setTimeout(() => {
  if (typeof echarts === "undefined" || !pc.dates || !pc.dates.length) return;
  const ch = echarts.init(document.getElementById("eqChart"));
  ch.setOption({
    backgroundColor: "#111827",
    tooltip: { trigger: "axis" },
    legend: { data: ["收盘止损组合(%)", "盘中L止损组合(%)", "上证指数(%)"], textStyle: { color: "#cbd5e1" }, top: 4 },
    grid: { left: 48, right: 16, top: 36, bottom: 26 },
    xAxis: { type: "category", data: pc.dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { color: "#94a3b8", formatter: "{value}%" }, splitLine: { lineStyle: { color: "#1f2937" } } },
    series: [
      { name: "收盘止损组合(%)", type: "line", data: pc.eq_pct, showSymbol: false, lineStyle: { width: 2.2, color: "#ffd60a" }, areaStyle: { color: "rgba(255,214,10,0.07)" } },
      { name: "盘中L止损组合(%)", type: "line", data: pi.eq_pct, showSymbol: false, lineStyle: { width: 1.9, color: "#f97316" } },
      { name: "上证指数(%)", type: "line", data: pc.sh_pct, showSymbol: false, lineStyle: { width: 1.5, color: "#38bdf8", type: "dashed" } }
    ]
  });
  window.addEventListener("resize", () => ch.resize());
}, 80);
</script>
</body>
</html>
"""


def get_pages_url():
    if "/" not in GITHUB_REPO:
        return ""
    owner, repo = GITHUB_REPO.split("/", 1)
    return f"https://{owner.lower()}.github.io/{repo}/"


def is_locked_limit_down(H, L, C, prev_c, idx):
    if prev_c <= 0:
        return False
    dt_p = math.floor(prev_c * 0.9 * 100.0 + 0.5 + 1e-8) / 100.0
    return (C[idx] <= dt_p + 1e-4) and (abs(H[idx] - L[idx]) < 1e-4)


def is_locked_limit_up_open(O, L, prev_c, idx):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (O[idx] >= zt_p - 1e-4) and (abs(O[idx] - L[idx]) < 1e-4)


def resolve_exit_close(H, L, C, start_idx, max_idx):
    """若目标卖出日一字跌停锁死，顺延至首个打开跌停日收盘卖出"""
    idx = min(start_idx, max_idx)
    while idx < max_idx and idx > 0 and is_locked_limit_down(H, L, C, C[idx - 1], idx):
        idx += 1
    return idx, float(C[idx])


def run_exit_path(O, H, L, C, dates, entry_idx, entry_price, stop_price, use_intraday_low):
    """
    计算单套止损路径（收盘确认止损 vs 盘中L[d]触及即止损），并返回供逐日盯市使用的切片价格表
    """
    n = len(C)
    first_sell_idx = entry_idx + 1
    max_exit_idx = min(entry_idx + MAX_HOLD_DAYS, n - 1)
    exit_idx = max_exit_idx
    exit_price = float(C[max_exit_idx])
    exit_phase = "close"
    stopped = False

    hard_stop_px = entry_price * 0.94
    eff_stop = max(stop_price, hard_stop_px)

    for d in range(first_sell_idx, max_exit_idx + 1):
        prev_c = float(C[d - 1])
        if is_locked_limit_down(H, L, C, prev_c, d):
            continue
        # 开盘直接跌破止损位或触及-6%硬止损：按开盘价认赔离场
        if O[d] < stop_price * 0.995 or O[d] <= hard_stop_px:
            exit_idx = d
            exit_price = float(O[d])
            exit_phase = "open"
            stopped = True
            break
        if use_intraday_low:
            # 盘中最低价 L[d] 击穿有效止损位：按止损位扣除破位滑点成交（不低于当日真实最低价）
            if L[d] < eff_stop:
                exit_idx = d
                fill_px = max(float(L[d]), min(float(O[d]), eff_stop * (1.0 - INTRA_STOP_SLIP)))
                exit_price = fill_px
                exit_phase = "intraday"
                stopped = True
                break
        else:
            if C[d] < stop_price or C[d] <= hard_stop_px:
                exit_idx = d
                exit_price = float(C[d])
                exit_phase = "close"
                stopped = True
                break

    if (not stopped) and exit_idx == max_exit_idx:
        exit_idx, exit_price = resolve_exit_close(H, L, C, max_exit_idx, n - 1)
        exit_phase = "close"

    disc_ret = (exit_price / entry_price - 1.0 - COST_RT) * 100.0
    mtm_prices = {dates[k]: float(C[k]) for k in range(entry_idx, exit_idx + 1)}
    return {
        "exit_date": dates[exit_idx],
        "exit_phase": exit_phase,
        "exit_price": round(exit_price, 3),
        "disc_ret": disc_ret,
        "stopped": stopped,
        "mtm_prices": mtm_prices,
    }


def simulate_trade(s, i, pool, entry_mode):
    """
    同时输出「收盘止损」与「盘中L[d]触及止损」两套零水分成交路径
    """
    n = s["n"]
    O, H, L, C, dates = s["O"], s["H"], s["L"], s["C"], s["dates"]
    if i + MAX_HOLD_DAYS + 1 >= n:
        return None

    actual_mode = "next_open" if (pool == "DRAGON_BOARD" or entry_mode == "next_open") else "close"
    if actual_mode == "close":
        entry_idx = i
        entry_phase = "close"
        entry_price = float(C[i])
    else:
        entry_idx = i + 1
        entry_phase = "open"
        prev_c = float(C[i])
        if prev_c <= 0 or O[entry_idx] <= 0:
            return None
        if is_locked_limit_up_open(O, L, prev_c, entry_idx):
            return None
        open_gap = (O[entry_idx] - prev_c) / prev_c * 100.0
        max_gap = 6.0 if pool == "DRAGON_BOARD" else 4.0
        if open_gap > max_gap:
            return None
        entry_price = float(O[entry_idx])

    if entry_price <= 0 or entry_idx + 1 >= n:
        return None

    is_bottom_track = pool in ("BOTTOM_START", "BOTTOM_SEED") or bool(s["rs_di_qi"][i])
    stop_price = float(L[i]) if is_bottom_track else float(s["tom_def"][i])
    if math.isnan(stop_price) or stop_price <= 0:
        stop_price = entry_price * 0.95

    def _ret_at_offset(off):
        tgt = entry_idx + off
        if tgt >= n:
            return None
        _, px = resolve_exit_close(H, L, C, tgt, n - 1)
        return (px / entry_price - 1.0 - COST_RT) * 100.0

    path_close = run_exit_path(O, H, L, C, dates, entry_idx, entry_price, stop_price, use_intraday_low=False)
    path_intra = run_exit_path(O, H, L, C, dates, entry_idx, entry_price, stop_price, use_intraday_low=True)

    return {
        "pool": pool,
        "entry_mode": actual_mode,
        "entry_phase": entry_phase,
        "signal_date": dates[i],
        "entry_date": dates[entry_idx],
        "entry_price": round(entry_price, 3),
        "r1": _ret_at_offset(1),
        "r3": _ret_at_offset(3),
        "r5": _ret_at_offset(5),
        "close_path": path_close,
        "intra_path": path_intra,
    }


def backtest_one_stock(q, idx_map, fetch_days, bt_days):
    """对单只主板股执行严格因果历史回测（消除尾部截断偏差）"""
    df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=fetch_days, qfq=True)
    if df.empty or len(df) < 190:
        return [], None

    nm = q["name"].upper()
    is_valid_mb = (
        (q["code"].startswith("60") or q["code"].startswith("00"))
        and ("ST" not in nm)
        and (not nm.startswith("S"))
        and ("退" not in nm)
    )
    if not is_valid_mb:
        return [], None

    peer_name, peer_close_map = v98.get_peer_benchmark(q.get("float_mv", 50.0), days=fetch_days)
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_close_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=has_real_amt,
        chip_lookback=fetch_days,
    )

    n = s["n"]
    # 尾部严格预留 MAX_HOLD_DAYS + 2 根K线，彻底消除期末强平截断偏差
    end_i = n - MAX_HOLD_DAYS - 2
    start_i = max(140, end_i - bt_days)
    if start_i >= end_i:
        return [], None

    records = []
    for i in range(start_i, end_i):
        cls = v98.classify_bar_signal(s, i, pick_flags=(True, True, True, True))
        pool = cls["pool"]
        if not pool:
            continue
        t_close = simulate_trade(s, i, pool, "close")
        t_open = simulate_trade(s, i, pool, "next_open")
        records.append({
            "code": q["code"],
            "name": q["name"],
            "pool": pool,
            "hit_cnt": cls["hit_cnt"],
            "hit_word": cls["hit_word"],
            "focus_score": cls["focus_score"],
            "signal_date": s["dates"][i],
            "close_trade": t_close,
            "open_trade": t_open,
        })
    return records, (s["dates"][start_i], s["dates"][end_i - 1])


def summarize_track(trades, label):
    if not trades:
        return {
            "label": label, "count": 0, "avg_d1": 0.0, "avg_d3": 0.0, "avg_d5": 0.0,
            "disc_win_rate": 0.0, "pl_ratio": 0.0, "disc_exp": 0.0, "stop_rate": 0.0,
            "intra_win_rate": 0.0, "intra_exp": 0.0, "intra_stop_rate": 0.0, "max_consec_loss": 0,
        }
    ts = sorted(trades, key=lambda x: x["signal_date"])
    r1s = [t["r1"] for t in ts if t["r1"] is not None]
    r3s = [t["r3"] for t in ts if t["r3"] is not None]
    r5s = [t["r5"] for t in ts if t["r5"] is not None]

    c_rets = [t["close_path"]["disc_ret"] for t in ts]
    i_rets = [t["intra_path"]["disc_ret"] for t in ts]

    c_wins = [x for x in c_rets if x > 0]
    c_losses = [x for x in c_rets if x <= 0]
    c_wr = len(c_wins) / len(c_rets) * 100.0
    c_aw = float(np.mean(c_wins)) if c_wins else 0.0
    c_al = abs(float(np.mean(c_losses))) if c_losses else 0.0
    c_plr = (c_aw / c_al) if c_al > 1e-6 else (9.99 if c_aw > 0 else 0.0)
    c_sr = sum(1 for t in ts if t["close_path"]["stopped"]) / len(ts) * 100.0

    i_wins = [x for x in i_rets if x > 0]
    i_wr = len(i_wins) / len(i_rets) * 100.0
    i_sr = sum(1 for t in ts if t["intra_path"]["stopped"]) / len(ts) * 100.0

    max_cl, cur_cl = 0, 0
    for x in c_rets:
        if x <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0

    return {
        "label": label,
        "count": len(ts),
        "avg_d1": round(float(np.mean(r1s)), 2) if r1s else 0.0,
        "avg_d3": round(float(np.mean(r3s)), 2) if r3s else 0.0,
        "avg_d5": round(float(np.mean(r5s)), 2) if r5s else 0.0,
        "disc_win_rate": round(c_wr, 1),
        "pl_ratio": round(c_plr, 2),
        "disc_exp": round(float(np.mean(c_rets)), 2),
        "stop_rate": round(c_sr, 1),
        "intra_win_rate": round(i_wr, 1),
        "intra_exp": round(float(np.mean(i_rets)), 2),
        "intra_stop_rate": round(i_sr, 1),
        "max_consec_loss": max_cl,
    }


def simulate_portfolio_mtm(all_records, idx_map, start_date, end_date, path_key="close_path"):
    """
    严格逐日盯市(MTM) + 分时段无资金穿越 5 槽位实盘组合模拟：
    每日严格按以下物理顺序执行：
      1) 09:30 开盘止损卖出 (exit_phase == 'open') -> 资金回笼现金
      2) 09:30 开盘买入 (DRAGON_BOARD等 entry_phase == 'open') -> 仅用当前可用现金
      3) 盘中/15:00 卖出 (exit_phase in ('intraday','close')) -> 资金回笼现金
      4) 15:00 尾盘买入 (底启/中启/右侧 entry_phase == 'close') -> 仅用当前可用现金
      5) 15:00 按持仓股当日真实收盘价逐日盯市估值，计算真实最大回撤
    """
    # 将行情日历延伸至最晚卖出日，确保期末在途仓位自然完成退出
    last_exit = end_date
    open_entries = {}
    close_entries = {}
    for rec in all_records:
        if rec["pool"] == "BOTTOM_SEED":
            continue
        tr = rec["close_trade"]
        if not tr:
            continue
        p = tr[path_key]
        if p["exit_date"] > last_exit:
            last_exit = p["exit_date"]
        item = (rec["focus_score"], rec["hit_cnt"], rec["code"], tr, p)
        if tr["entry_phase"] == "open":
            open_entries.setdefault(tr["entry_date"], []).append(item)
        else:
            close_entries.setdefault(tr["entry_date"], []).append(item)

    for d_map in (open_entries, close_entries):
        for k in d_map:
            d_map[k].sort(key=lambda x: (x[0], x[1]), reverse=True)

    all_dates = sorted(d for d in idx_map.keys() if start_date <= d <= last_exit)
    if not all_dates:
        return {"dates": [], "eq_pct": [], "sh_pct": [], "total_ret": 0.0, "sh_ret": 0.0, "max_dd": 0.0, "win_rate": 0.0, "pl_ratio": 0.0, "trades": 0}

    buy_fee_rate = COST_RT * 0.35
    sell_fee_rate = COST_RT * 0.65

    cash = 1.0
    peak = 1.0
    max_dd = 0.0
    active_pos = []   # dict: code, shares, entry_price, exit_date, exit_phase, exit_price, mtm_prices, last_px, alloc
    closed_rets = []
    eq_series = []
    sh_series = []
    sh_base = idx_map[all_dates[0]][4]

    def _est_equity(cur_d):
        pv = 0.0
        for pos in active_pos:
            px = pos["mtm_prices"].get(cur_d, pos["last_px"])
            pv += pos["shares"] * px
        return cash + pv

    def _do_buys(cands, cur_d):
        nonlocal cash
        if not cands:
            return
        held_codes = {p["code"] for p in active_pos}
        free_slots = MAX_SLOTS - len(active_pos)
        if free_slots <= 0 or cash <= 1e-4:
            return
        base_eq = _est_equity(cur_d)
        slot_target = base_eq / MAX_SLOTS
        for sc, hc, code, tr, p in cands:
            if free_slots <= 0 or cash <= slot_target * 0.25:
                break
            if code in held_codes:
                continue
            alloc = min(cash, slot_target)
            ep = tr["entry_price"]
            if ep <= 0:
                continue
            shares = (alloc * (1.0 - buy_fee_rate)) / ep
            cash -= alloc
            active_pos.append({
                "code": code,
                "shares": shares,
                "entry_price": ep,
                "exit_date": p["exit_date"],
                "exit_phase": p["exit_phase"],
                "exit_price": p["exit_price"],
                "mtm_prices": p["mtm_prices"],
                "last_px": ep,
                "alloc": alloc,
            })
            held_codes.add(code)
            free_slots -= 1

    for d in all_dates:
        # 1) 09:30 开盘卖出
        still = []
        for pos in active_pos:
            if pos["exit_date"] <= d and pos["exit_phase"] == "open":
                net_in = pos["shares"] * pos["exit_price"] * (1.0 - sell_fee_rate)
                cash += net_in
                closed_rets.append((net_in / pos["alloc"] - 1.0) * 100.0)
            else:
                still.append(pos)
        active_pos = still

        # 2) 09:30 开盘买入（龙头强板）
        _do_buys(open_entries.get(d), d)

        # 3) 盘中/15:00 卖出
        still = []
        for pos in active_pos:
            if pos["exit_date"] <= d and pos["exit_phase"] != "open":
                net_in = pos["shares"] * pos["exit_price"] * (1.0 - sell_fee_rate)
                cash += net_in
                closed_rets.append((net_in / pos["alloc"] - 1.0) * 100.0)
            else:
                still.append(pos)
        active_pos = still

        # 4) 15:00 尾盘买入（底启/中启/右侧）
        _do_buys(close_entries.get(d), d)

        # 5) 15:00 逐日盯市估值（真实记录持仓期间每日浮盈亏与最大回撤）
        pos_val = 0.0
        for pos in active_pos:
            if d in pos["mtm_prices"]:
                pos["last_px"] = pos["mtm_prices"][d]
            pos_val += pos["shares"] * pos["last_px"]
        eod_eq = cash + pos_val

        if eod_eq > peak:
            peak = eod_eq
        dd = (peak - eod_eq) / peak * 100.0
        if dd > max_dd:
            max_dd = dd

        eq_series.append(round((eod_eq - 1.0) * 100.0, 2))
        sh_c = idx_map[d][4]
        sh_series.append(round((sh_c / sh_base - 1.0) * 100.0, 2) if sh_base > 0 else 0.0)

    final_eq = cash + sum(p["shares"] * p["last_px"] for p in active_pos)
    wins = [x for x in closed_rets if x > 0]
    losses = [x for x in closed_rets if x <= 0]
    wr = (len(wins) / len(closed_rets) * 100.0) if closed_rets else 0.0
    aw = float(np.mean(wins)) if wins else 0.0
    al = abs(float(np.mean(losses))) if losses else 0.0
    plr = (aw / al) if al > 1e-6 else (9.99 if aw > 0 else 0.0)

    return {
        "dates": [d[2:] for d in all_dates],
        "eq_pct": eq_series,
        "sh_pct": sh_series,
        "total_ret": round((final_eq - 1.0) * 100.0, 2),
        "sh_ret": sh_series[-1] if sh_series else 0.0,
        "max_dd": round(max_dd, 2),
        "win_rate": round(wr, 1),
        "pl_ratio": round(plr, 2),
        "trades": len(closed_rets),
    }


def build_diagnostics(tracks_close, tracks_open, port_c, port_i):
    notes = []
    if port_c["trades"] > 0:
        alpha_c = port_c["total_ret"] - port_c["sh_ret"]
        verdict = "明显跑赢大盘，技术底座具备实战正期望" if (port_c["total_ret"] > 0 and alpha_c > 5.0) else (
            "小幅正收益/贴近基准，实盘必须严格依赖老王 L2 暗盘做二次提纯" if port_c["total_ret"] > 0 else
            "裸技术底座当前为负收益，切勿脱离老王暗盘直接闭眼按技术信号下单！"
        )
        notes.append(
            f"<b>逐日盯市总评：</b>收盘止损组合执行 {port_c['trades']} 笔，累计 <b>{port_c['total_ret']:+.2f}%</b>（同期上证 {port_c['sh_ret']:+.2f}%，超额 {alpha_c:+.2f}%，真实MTM最大回撤 <b>-{port_c['max_dd']:.2f}%</b>）——{verdict}。"
        )
        stop_gap = port_i["total_ret"] - port_c["total_ret"]
        if stop_gap < -3.0:
            notes.append(
                f"<b>止损方式警示：</b>盘中L[d]触及即止损累计 <b>{port_i['total_ret']:+.2f}%</b>（比收盘止损低 {abs(stop_gap):.2f}%），说明 A 股盘中向下插针洗盘频发，<b>非核按钮极端暴跌，建议优先在 14:45 尾盘确认破位再砍</b>，减少盘中被下影线洗飞。"
            )
        else:
            notes.append(
                f"<b>止损方式对照：</b>盘中L[d]破位即止损累计 <b>{port_i['total_ret']:+.2f}%</b>（最大回撤 -{port_i['max_dd']:.2f}%），与收盘止损差距不大，严守盘中止损纪律可有效防大幅跳水。"
            )

    valid_t = [t for t in tracks_close if t["count"] >= 15]
    if valid_t:
        best = max(valid_t, key=lambda x: x["disc_exp"])
        worst = min(valid_t, key=lambda x: x["disc_exp"])
        notes.append(
            f"<b>最强赛道：</b>【{best['label']}】共 {best['count']} 次信号，收盘止损胜率 {best['disc_win_rate']}% / 盈亏比 {best['pl_ratio']}，单笔净期望 <b>{best['disc_exp']:+.2f}%</b>（盘中止损期望 {best['intra_exp']:+.2f}%）。"
        )
        if worst["disc_exp"] < 0:
            notes.append(
                f"<b>拖后腿警报：</b>【{worst['label']}】共 {worst['count']} 次信号，单笔净期望仅 <b>{worst['disc_exp']:+.2f}%</b>（盘中止损率 {worst['intra_stop_rate']}%），实盘应大幅缩仓或仅在老王强明暗共振时才做。"
            )

    close_map = {t["label"]: t for t in tracks_close}
    open_map = {t["label"]: t for t in tracks_open}
    diffs = []
    for k in ("底部启动(底启)", "中部启动(中启)", "右侧共振(突/攻/推/吸)"):
        if k in close_map and k in open_map and close_map[k]["count"] >= 10 and open_map[k]["count"] >= 10:
            gap_cost = open_map[k]["disc_exp"] - close_map[k]["disc_exp"]
            diffs.append(f"{k}({gap_cost:+.2f}%)")
    if diffs:
        notes.append(f"<b>尾盘买 vs 次日开盘买差值（负值说明隔夜高开吃掉利润）：</b>{' ｜ '.join(diffs)}。")

    notes.append("<b>样本提示：</b>如需测试 5 槽位优中选优排座的真实满载效力，建议在 GitHub Actions 中把 <code>bt_sample_size</code> 设为 <b>0</b> 跑一次全主板全量回测（约 6 分钟）。")
    return notes


def push_notifications(title: str, md_text: str):
    if DING_WEBHOOK:
        try:
            body = md_text if "盯盘" in md_text else f"【盯盘提醒】\n\n{md_text}"
            requests.post(DING_WEBHOOK, json={"msgtype": "markdown", "markdown": {"title": title, "text": body}}, timeout=12)
        except Exception as e:
            print("钉钉推送失败：", e, flush=True)
    if PUSHPLUS_TOKEN:
        try:
            requests.post("https://www.pushplus.plus/send", json={"token": PUSHPLUS_TOKEN, "title": title, "content": md_text, "template": "markdown"}, timeout=12)
        except Exception as e:
            print("PushPlus推送失败：", e, flush=True)


def main():
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M")
    fetch_days = max(BT_DAYS + 190, 430)
    print(f"启动 V10.2 机构级逐日盯市回测 | 窗口:{BT_DAYS}交易日 | 拉取:{fetch_days}日 | 抽样:{BT_SAMPLE_SIZE or '全主板'}", flush=True)

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=fetch_days)
    if not idx_info:
        print("获取上证历史数据失败，退出。", flush=True)
        return
    v98.preload_peer_benchmarks(days=fetch_days)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)

    valid_qs = []
    for q in quotes.values():
        nm = q["name"].upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q["close"] < 2.2:
            continue
        mv = q["float_mv"]
        if mv > 0 and (mv < MV_MIN or mv > MV_MAX):
            continue
        valid_qs.append(q)

    valid_qs.sort(key=lambda x: x["code"])
    if BT_SAMPLE_SIZE > 0 and len(valid_qs) > BT_SAMPLE_SIZE:
        rng = random.Random(42)
        b_large = [q for q in valid_qs if q["float_mv"] >= 300.0]
        b_mid = [q for q in valid_qs if 100.0 <= q["float_mv"] < 300.0]
        b_small = [q for q in valid_qs if q["float_mv"] < 100.0]
        tot_n = len(valid_qs)
        n_l = min(len(b_large), max(15, round(BT_SAMPLE_SIZE * len(b_large) / tot_n)))
        n_m = min(len(b_mid), max(30, round(BT_SAMPLE_SIZE * len(b_mid) / tot_n)))
        n_s = min(len(b_small), max(1, BT_SAMPLE_SIZE - n_l - n_m))
        sample_qs = rng.sample(b_large, n_l) + rng.sample(b_mid, n_m) + rng.sample(b_small, n_s)
    else:
        sample_qs = valid_qs

    print(f"主板合规母池:{len(valid_qs)} 只 -> 进入回测:{len(sample_qs)} 只", flush=True)

    all_records = []
    min_d, max_d = "9999-99-99", "0000-00-00"
    tested_ok = 0

    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(backtest_one_stock, q, idx_map, fetch_days, BT_DAYS) for q in sample_qs]
        for fut in as_completed(futs):
            recs, span = fut.result()
            if span:
                tested_ok += 1
                if span[0] < min_d:
                    min_d = span[0]
                if span[1] > max_d:
                    max_d = span[1]
            if recs:
                all_records.extend(recs)

    if min_d == "9999-99-99":
        print("回测未产出有效区间，退出。", flush=True)
        return

    tracks_close, tracks_open = [], []
    order = ["BOTTOM_START", "MID_START", "RIGHT", "DRAGON_BOARD", "BOTTOM_SEED"]
    for pk in order:
        c_list = [r["close_trade"] for r in all_records if r["pool"] == pk and r["close_trade"]]
        o_list = [r["open_trade"] for r in all_records if r["pool"] == pk and r["open_trade"]]
        tracks_close.append(summarize_track(c_list, TRACK_NAMES[pk]))
        tracks_open.append(summarize_track(o_list, TRACK_NAMES[pk]))

    all_buy_close = [r["close_trade"] for r in all_records if r["pool"] != "BOTTOM_SEED" and r["close_trade"]]
    all_buy_open = [r["open_trade"] for r in all_records if r["pool"] != "BOTTOM_SEED" and r["open_trade"]]
    tracks_close.append(summarize_track(all_buy_close, "合计·全部可买启动(不含底苗)"))
    tracks_open.append(summarize_track(all_buy_open, "合计·全部可买启动(不含底苗)"))

    port_close = simulate_portfolio_mtm(all_records, idx_map, min_d, max_d, path_key="close_path")
    port_intra = simulate_portfolio_mtm(all_records, idx_map, min_d, max_d, path_key="intra_path")
    diags = build_diagnostics(tracks_close, tracks_open, port_close, port_intra)

    report = {
        "generated_at": now_str,
        "start_date": min_d,
        "end_date": max_d,
        "bt_days": BT_DAYS,
        "tested_stocks": tested_ok,
        "mv_min": MV_MIN,
        "mv_max": MV_MAX,
        "cost_rt_pct": round(COST_RT * 100.0, 2),
        "total_signals": len(all_records),
        "portfolio_close": port_close,
        "portfolio_intra": port_intra,
        "diagnostics": diags,
        "tracks_close": tracks_close,
        "tracks_next_open": tracks_open,
    }

    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    html = BT_HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    md_lines = [
        f"### 📊 V10.2 逐日盯市历史回测报告（{min_d} ~ {max_d}）",
        f"> 样本 `{tested_ok}` 只主板股 | 信号 `{len(all_records)}` 次 | 收盘止损组合 **`{port_close['total_ret']:+.2f}%`**（MTM最大回撤 `-{port_close['max_dd']:.2f}%`） | 盘中L止损 **`{port_intra['total_ret']:+.2f}%`**（回撤 `-{port_intra['max_dd']:.2f}%`） | 同期上证 `{port_close['sh_ret']:+.2f}%`",
        "",
        "| 赛道 | 信号数 | T+1均益 | T+3均益 | T+5均益 | 收盘止损胜率/盈亏比 | 收盘止损期望 | 盘中L止损期望 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for t in tracks_close:
        md_lines.append(
            f"| {t['label']} | {t['count']} | {t['avg_d1']:+.2f}% | {t['avg_d3']:+.2f}% | {t['avg_d5']:+.2f}% | {t['disc_win_rate']:.1f}% / {t['pl_ratio']:.2f} | **{t['disc_exp']:+.2f}%** | {t['intra_exp']:+.2f}% |"
        )
    md_lines.append("")
    for d in diags:
        clean_d = d.replace("<b>", "**").replace("</b>", "**").replace("<code>", "`").replace("</code>", "`").replace("&lt;", "<")
        md_lines.append(f"- {clean_d}")

    pages_url = get_pages_url()
    if pages_url:
        md_lines.append(f"\n🌐 **[点此查看 V10.2 逐日盯市可视化回测报告]({pages_url}backtest.html)**")

    md_text = "\n".join(md_lines)
    with open(MD_OUT, "w", encoding="utf-8") as f:
        f.write(md_text)

    print("\n" + md_text + "\n", flush=True)
    push_notifications(f"V10.2逐日盯市回测({min_d}~{max_d}) 组合{port_close['total_ret']:+.1f}%", md_text)


if __name__ == "__main__":
    main()