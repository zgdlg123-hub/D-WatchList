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

# 回测参数（可通过 GitHub Actions 环境变量灵活调整）
BT_DAYS = int(v98.to_float(os.environ.get("BT_DAYS"), 220))           # 回测窗口（交易日，220≈近1年）
BT_SAMPLE_SIZE = int(v98.to_float(os.environ.get("BT_SAMPLE_SIZE"), 360))  # 抽样股票数（0=全主板全量，360约耗时60秒）
MV_MIN = v98.to_float(os.environ.get("MV_MIN"), 15.0)
MV_MAX = v98.to_float(os.environ.get("MV_MAX"), 800.0)
COST_RT = v98.to_float(os.environ.get("COST_RT"), 0.0025)             # 双向总交易摩擦（佣金+印花税+滑点=0.25%）
MAX_HOLD_DAYS = 5
MAX_SLOTS = 5                                                         # 组合模拟：最多同时持仓5只（每只20%）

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
  <title>V10.1 历史回测体检报告</title>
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
    .wrap { max-width: 1180px; margin: 0 auto; }
    .card { background: #111827; border: 1px solid #243047; border-radius: 12px; padding: 14px; margin-bottom: 12px; }
    h1 { font-size: 18px; margin: 0 0 6px 0; color: #ffd60a; }
    h2 { font-size: 15px; margin: 0 0 10px 0; color: #38bdf8; }
    .meta { font-size: 12px; color: #94a3b8; line-height: 1.6; }
    .warn-box { background: #2c1c0f; border: 1px solid #b45309; color: #fde68a; border-radius: 9px; padding: 9px 11px; font-size: 12px; line-height: 1.6; margin-top: 8px; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 10px; }
    .kpi { background: #162033; border: 1px solid #26354d; border-radius: 9px; padding: 10px 8px; text-align: center; }
    .kpi .k { font-size: 11px; color: #94a3b8; }
    .kpi .v { font-size: 18px; font-weight: 800; margin-top: 3px; }
    .up { color: #f87171; }
    .dn { color: #4ade80; }
    .hi { color: #ffd60a; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; }
    table { width: 100%; border-collapse: collapse; min-width: 780px; font-size: 12.5px; }
    th, td { padding: 8px 6px; text-align: center; border-bottom: 1px solid #1f2937; white-space: nowrap; }
    th { background: #162033; color: #cbd5e1; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; padding-left: 10px; }
    #eqChart { width: 100%; height: 280px; }
    .back-link { display: inline-block; margin-bottom: 10px; color: #38bdf8; font-size: 13px; text-decoration: none; font-weight: 700; }
    .verdict { font-size: 13px; line-height: 1.7; color: #e2e8f0; }
    .verdict li { margin-bottom: 5px; }
    @media (max-width: 640px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
  </style>
</head>
<body>
  <div class="wrap">
    <a class="back-link" href="./index.html">← 返回 V10.1 实战看盘终端</a>
    <div class="card">
      <h1>📊 V10.1 历史回测客观体检报告（零估算底座）</h1>
      <div class="meta" id="metaInfo"></div>
      <div class="warn-box">
        <b>⚠️ 量化审计声明：</b>① 本回测测的是<b>未叠加老王 L2 暗盘过滤</b>的纯 V10.1 技术底座表现（无历史 L2 数据接口）；② 已扣减双向 <b>0.25%</b> 交易摩擦与滑点，涨停板强制次日开盘成交并剔除一字板/高开&gt;6%，一字跌停顺延卖出；③ 样本基于当前在市主板股，存在轻微幸存者偏差，建议重点关注<b>分赛道盈亏比与相对上证超额</b>。
      </div>
      <div class="kpi-grid" id="kpiGrid"></div>
    </div>

    <div class="card">
      <h2>📈 5槽位纪律组合资金曲线 vs 上证指数（每票20%仓位 · 破止损位离场 · 最长5日）</h2>
      <div id="eqChart"></div>
    </div>

    <div class="card">
      <h2>🎯 分赛道信号真实统计（尾盘确认买 · 含严格纪律止损）</h2>
      <div class="tbl-box"><table id="trackTbl"></table></div>
    </div>

    <div class="card">
      <h2>⚖️ 执行时点对比：T日尾盘买 vs T+1次日开盘买（看清隔夜跳空滑点）</h2>
      <div class="tbl-box"><table id="openTbl"></table></div>
    </div>

    <div class="card">
      <h2>🧠 量化诊断结论（哪些赛道真赚钱、哪些在拖后腿）</h2>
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
  `生成时间：${R.generated_at} ｜ 回测区间：<b>${R.start_date} ~ ${R.end_date}</b>（${R.bt_days} 交易日） ｜ 扫描样本：<b>${R.tested_stocks}</b> 只主板股（市值 ${R.mv_min}~${R.mv_max}亿） ｜ 累计捕获有效信号：<b>${R.total_signals}</b> 次`;

const p = R.portfolio;
document.getElementById("kpiGrid").innerHTML = `
  <div class="kpi"><div class="k">纪律组合累计收益</div><div class="v ${p.total_ret >= 0 ? 'up' : 'dn'}">${p.total_ret >= 0 ? '+' : ''}${p.total_ret.toFixed(2)}%</div></div>
  <div class="kpi"><div class="k">同期上证指数</div><div class="v ${p.sh_ret >= 0 ? 'up' : 'dn'}">${p.sh_ret >= 0 ? '+' : ''}${p.sh_ret.toFixed(2)}%</div></div>
  <div class="kpi"><div class="k">组合最大回撤</div><div class="v dn">-${p.max_dd.toFixed(2)}%</div></div>
  <div class="kpi"><div class="k">组合胜率 / 盈亏比</div><div class="v hi">${p.win_rate.toFixed(1)}% / ${p.pl_ratio.toFixed(2)}</div></div>
`;

function renderTrackTable(elId, rows, isNextOpen) {
  const hdr = isNextOpen
    ? "<tr><th>赛道</th><th>可成交样本</th><th>次日开→T+2均益</th><th>次日开→T+5均益</th><th>纪律胜率</th><th>盈亏比</th><th>单笔期望</th><th>最大连亏</th></tr>"
    : "<tr><th>赛道</th><th>信号数</th><th>T+1均益</th><th>T+3均益</th><th>T+5均益</th><th>纪律胜率</th><th>盈亏比</th><th>纪律期望</th><th>止损触发率</th></tr>";
  const body = rows.map(x => {
    if (isNextOpen) {
      return `<tr>
        <td><b>${x.label}</b></td><td>${x.count}</td>
        <td>${fmtP(x.avg_d1)}</td><td>${fmtP(x.avg_d5)}</td>
        <td><b>${x.disc_win_rate.toFixed(1)}%</b></td><td>${x.pl_ratio.toFixed(2)}</td>
        <td><b>${fmtP(x.disc_exp)}</b></td><td>${x.max_consec_loss} 次</td>
      </tr>`;
    }
    return `<tr>
      <td><b>${x.label}</b></td><td>${x.count}</td>
      <td>${fmtP(x.avg_d1)}</td><td>${fmtP(x.avg_d3)}</td><td>${fmtP(x.avg_d5)}</td>
      <td><b>${x.disc_win_rate.toFixed(1)}%</b></td><td>${x.pl_ratio.toFixed(2)}</td>
      <td><b>${fmtP(x.disc_exp)}</b></td><td>${x.stop_rate.toFixed(1)}%</td>
    </tr>`;
  }).join("");
  document.getElementById(elId).innerHTML = `<thead>${hdr}</thead><tbody>${body || '<tr><td colspan="9">暂无样本</td></tr>'}</tbody>`;
}

renderTrackTable("trackTbl", R.tracks_close, false);
renderTrackTable("openTbl", R.tracks_next_open, true);

document.getElementById("diagList").innerHTML = (R.diagnostics || []).map(x => `<li>${x}</li>`).join("");

setTimeout(() => {
  if (typeof echarts === "undefined" || !p.dates || !p.dates.length) return;
  const ch = echarts.init(document.getElementById("eqChart"));
  ch.setOption({
    backgroundColor: "#111827",
    tooltip: { trigger: "axis" },
    legend: { data: ["V10.1纪律组合(%)", "上证指数(%)"], textStyle: { color: "#cbd5e1" }, top: 4 },
    grid: { left: 48, right: 16, top: 34, bottom: 26 },
    xAxis: { type: "category", data: p.dates, axisLabel: { color: "#94a3b8", fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { color: "#94a3b8", formatter: "{value}%" }, splitLine: { lineStyle: { color: "#1f2937" } } },
    series: [
      { name: "V10.1纪律组合(%)", type: "line", data: p.eq_pct, showSymbol: false, lineStyle: { width: 2.2, color: "#ffd60a" }, areaStyle: { color: "rgba(255,214,10,0.08)" } },
      { name: "上证指数(%)", type: "line", data: p.sh_pct, showSymbol: false, lineStyle: { width: 1.6, color: "#38bdf8", type: "dashed" } }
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


def simulate_trade(s, i, pool, entry_mode):
    """
    模拟单笔交易：
    - entry_mode='close': T日尾盘收盘价买入（DRAGON_BOARD涨停封死强制走next_open）
    - entry_mode='next_open': T+1日开盘价买入（自动剔除一字板；普通票高开>4%弃追，强板高开>6%弃追）
    返回：含原始 T+1/T+3/T+5 收益与严格纪律止损收益的字典；不可成交返回 None
    """
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    if i + 2 >= n:
        return None

    actual_mode = "next_open" if (pool == "DRAGON_BOARD" or entry_mode == "next_open") else "close"
    if actual_mode == "close":
        entry_idx = i
        entry_price = float(C[i])
        first_sell_idx = i + 1
    else:
        entry_idx = i + 1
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
        first_sell_idx = entry_idx + 1  # A股T+1：次日开盘买入最早 T+2 才能卖

    if entry_price <= 0 or first_sell_idx >= n:
        return None

    # 严格止损线：底启/潜伏底守信号日最低价 L[i]，其余守明日防守位 tom_def[i]
    is_bottom_track = pool in ("BOTTOM_START", "BOTTOM_SEED") or bool(s["rs_di_qi"][i])
    stop_price = float(L[i]) if is_bottom_track else float(s["tom_def"][i])
    if math.isnan(stop_price) or stop_price <= 0:
        stop_price = entry_price * 0.95

    # 原始持有收益（扣除双向摩擦 COST_RT）
    def _ret_at_offset(off):
        tgt = entry_idx + off
        if tgt >= n:
            return None
        _, px = resolve_exit_close(H, L, C, tgt, n - 1)
        return (px / entry_price - 1.0 - COST_RT) * 100.0

    r1 = _ret_at_offset(1)
    r3 = _ret_at_offset(3)
    r5 = _ret_at_offset(5)

    # 严格纪律持有模拟（最长 MAX_HOLD_DAYS 天：开盘破止损按开盘跑，收盘破止损或触-6%按收盘跑，跌停顺延）
    max_exit_idx = min(entry_idx + MAX_HOLD_DAYS, n - 1)
    exit_idx = max_exit_idx
    exit_price = float(C[max_exit_idx])
    stopped = False

    for d in range(first_sell_idx, max_exit_idx + 1):
        prev_c = float(C[d - 1])
        locked_dn = is_locked_limit_down(H, L, C, prev_c, d)
        if locked_dn:
            continue
        if O[d] < stop_price * 0.995:
            exit_idx = d
            exit_price = float(O[d])
            stopped = True
            break
        if C[d] < stop_price or (C[d] / entry_price - 1.0) <= -0.06:
            exit_idx = d
            exit_price = float(C[d])
            stopped = True
            break

    if exit_idx == max_exit_idx and (not stopped):
        exit_idx, exit_price = resolve_exit_close(H, L, C, max_exit_idx, n - 1)

    disc_ret = (exit_price / entry_price - 1.0 - COST_RT) * 100.0
    return {
        "pool": pool,
        "entry_mode": actual_mode,
        "signal_date": s["dates"][i],
        "entry_date": s["dates"][entry_idx],
        "exit_date": s["dates"][exit_idx],
        "entry_price": round(entry_price, 3),
        "exit_price": round(exit_price, 3),
        "r1": r1,
        "r3": r3,
        "r5": r5,
        "disc_ret": disc_ret,
        "stopped": stopped,
    }


def backtest_one_stock(q, idx_map, fetch_days, bt_days):
    """对单只主板股执行严格因果历史回测"""
    df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=fetch_days, qfq=True)
    if df.empty or len(df) < 180:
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
    # 至少保留前 140 根 K 线充分预热 MA60/M120/筹码分布/120日低波分位，且尾部留出 2 日验证退出
    start_i = max(140, n - bt_days)
    end_i = n - 2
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
            "disc_win_rate": 0.0, "pl_ratio": 0.0, "disc_exp": 0.0,
            "stop_rate": 0.0, "max_consec_loss": 0,
        }
    trades_sorted = sorted(trades, key=lambda x: x["signal_date"])
    r1s = [t["r1"] for t in trades_sorted if t["r1"] is not None]
    r3s = [t["r3"] for t in trades_sorted if t["r3"] is not None]
    r5s = [t["r5"] for t in trades_sorted if t["r5"] is not None]
    drets = [t["disc_ret"] for t in trades_sorted]
    wins = [x for x in drets if x > 0]
    losses = [x for x in drets if x <= 0]
    win_rate = len(wins) / len(drets) * 100.0
    avg_win = float(np.mean(wins)) if wins else 0.0
    avg_loss = abs(float(np.mean(losses))) if losses else 0.0
    pl_ratio = (avg_win / avg_loss) if avg_loss > 1e-6 else (9.99 if avg_win > 0 else 0.0)
    stop_rate = sum(1 for t in trades_sorted if t["stopped"]) / len(trades_sorted) * 100.0

    max_cl, cur_cl = 0, 0
    for x in drets:
        if x <= 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0

    return {
        "label": label,
        "count": len(trades_sorted),
        "avg_d1": round(float(np.mean(r1s)), 2) if r1s else 0.0,
        "avg_d3": round(float(np.mean(r3s)), 2) if r3s else 0.0,
        "avg_d5": round(float(np.mean(r5s)), 2) if r5s else 0.0,
        "disc_win_rate": round(win_rate, 1),
        "pl_ratio": round(pl_ratio, 2),
        "disc_exp": round(float(np.mean(drets)), 2),
        "stop_rate": round(stop_rate, 1),
        "max_consec_loss": max_cl,
    }


def simulate_portfolio(all_records, idx_map, start_date, end_date):
    """
    真实 5 槽位实盘组合模拟（仅做可买启动/强板，不含潜伏底）：
    - 每日按 focus_score 从高到低挑选未满槽位的最硬信号（每只占用 20% 资金）
    - 资金曲线按真实卖出日期结算，并与同期上证指数对比最大回撤与超额收益
    """
    all_dates = sorted(d for d in idx_map.keys() if start_date <= d <= end_date)
    if not all_dates:
        return {"dates": [], "eq_pct": [], "sh_pct": [], "total_ret": 0.0, "sh_ret": 0.0, "max_dd": 0.0, "win_rate": 0.0, "pl_ratio": 0.0, "trades": 0}

    by_entry = {}
    for rec in all_records:
        if rec["pool"] == "BOTTOM_SEED":
            continue
        tr = rec["close_trade"]
        if not tr:
            continue
        ed = tr["entry_date"]
        by_entry.setdefault(ed, []).append((rec["focus_score"], rec["hit_cnt"], rec["code"], tr))

    for ed in by_entry:
        by_entry[ed].sort(key=lambda x: (x[0], x[1]), reverse=True)

    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    active_pos = []  # list of (exit_date, code, ret_frac, weight)
    closed_rets = []
    eq_series = []
    sh_series = []
    sh_base = idx_map[all_dates[0]][4]

    for d in all_dates:
        # 1) 先结算今日到期的持仓
        still_open = []
        for ex_d, code, r_pct, wt in active_pos:
            if ex_d <= d:
                equity *= (1.0 + wt * (r_pct / 100.0))
                closed_rets.append(r_pct)
            else:
                still_open.append((ex_d, code, r_pct, wt))
        active_pos = still_open

        # 2) 按剩余空槽位买入今日最高分信号（不重复买同只持仓股）
        held_codes = {x[1] for x in active_pos}
        free_slots = MAX_SLOTS - len(active_pos)
        if free_slots > 0 and d in by_entry:
            for sc, hc, code, tr in by_entry[d]:
                if free_slots <= 0:
                    break
                if code in held_codes:
                    continue
                active_pos.append((tr["exit_date"], code, tr["disc_ret"], 1.0 / MAX_SLOTS))
                held_codes.add(code)
                free_slots -= 1

        if equity > peak:
            peak = equity
        dd = (peak - equity) / peak * 100.0
        if dd > max_dd:
            max_dd = dd
        eq_series.append(round((equity - 1.0) * 100.0, 2))
        sh_c = idx_map[d][4]
        sh_series.append(round((sh_c / sh_base - 1.0) * 100.0, 2) if sh_base > 0 else 0.0)

    # 结算回测期末仍持有的头寸
    for ex_d, code, r_pct, wt in active_pos:
        equity *= (1.0 + wt * (r_pct / 100.0))
        closed_rets.append(r_pct)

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
        "total_ret": round((equity - 1.0) * 100.0, 2),
        "sh_ret": sh_series[-1] if sh_series else 0.0,
        "max_dd": round(max_dd, 2),
        "win_rate": round(wr, 1),
        "pl_ratio": round(plr, 2),
        "trades": len(closed_rets),
    }


def build_diagnostics(tracks_close, tracks_open, port):
    notes = []
    if port["trades"] > 0:
        alpha_p = port["total_ret"] - port["sh_ret"]
        verdict = "明显跑赢大盘，技术底座具备实战正期望" if (port["total_ret"] > 0 and alpha_p > 5.0) else (
            "小幅正收益/贴近基准，实盘必须严格依赖老王 L2 暗盘做二次提纯" if port["total_ret"] > 0 else
            "裸技术底座当前为负收益，切勿脱离老王暗盘直接闭眼按技术信号下单！"
        )
        notes.append(f"<b>组合总评：</b>模拟执行 {port['trades']} 笔纪律交易，累计 <b>{port['total_ret']:+.2f}%</b>（同期上证 {port['sh_ret']:+.2f}%，超额 {alpha_p:+.2f}%），最大回撤 <b>-{port['max_dd']:.2f}%</b>——{verdict}。")

    valid_t = [t for t in tracks_close if t["count"] >= 15]
    if valid_t:
        best = max(valid_t, key=lambda x: x["disc_exp"])
        worst = min(valid_t, key=lambda x: x["disc_exp"])
        notes.append(f"<b>最强赛道：</b>【{best['label']}】共 {best['count']} 次信号，纪律胜率 {best['disc_win_rate']}%，盈亏比 {best['pl_ratio']}，单笔净期望 <b>{best['disc_exp']:+.2f}%</b>。")
        if worst["disc_exp"] < 0:
            notes.append(f"<b>拖后腿警报：</b>【{worst['label']}】共 {worst['count']} 次信号，单笔净期望仅 <b>{worst['disc_exp']:+.2f}%</b>（止损率 {worst['stop_rate']}%），实盘应大幅收紧该赛道仓位或仅在老王强明暗共振时才做。")

    # 对比尾盘买 vs 次日开盘买的隔夜滑点
    close_map = {t["label"]: t for t in tracks_close}
    open_map = {t["label"]: t for t in tracks_open}
    diffs = []
    for k in ("底部启动(底启)", "中部启动(中启)", "右侧共振(突/攻/推/吸)"):
        if k in close_map and k in open_map and close_map[k]["count"] >= 10 and open_map[k]["count"] >= 10:
            gap_cost = open_map[k]["disc_exp"] - close_map[k]["disc_exp"]
            diffs.append(f"{k}({gap_cost:+.2f}%)")
    if diffs:
        notes.append(f"<b>尾盘 vs 次日开盘差值（正值说明次日买更稳，负值说明隔夜跳空吃掉利润）：</b>{' ｜ '.join(diffs)}。")

    notes.append("<b>使用铁律：</b>凡单笔纪律期望为负、或盈亏比 &lt; 1.15 的赛道，说明纯技术胜率不足以覆盖震荡损耗，实盘务必坚持老王 AND 双卡验资 + Top3 精选聚焦。")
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
    fetch_days = max(BT_DAYS + 180, 420)
    print(f"启动 V10.1 独立历史回测 | 回测窗口:{BT_DAYS}交易日 | 拉取K线:{fetch_days}日 | 抽样:{BT_SAMPLE_SIZE or '全主板'}", flush=True)

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=fetch_days)
    if not idx_info:
        print("获取上证历史数据失败，退出。", flush=True)
        return
    v98.preload_peer_benchmarks(days=fetch_days)

    # 构建符合市值与非ST口径的沪深主板股票池（使用固定种子分层抽样，保证不同版本横向可比）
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
        # 按流通市值分三层等比例抽样（大盘/中盘/中小盘均衡覆盖），固定随机种子 42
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

    print(f"主板合规模板池:{len(valid_qs)} 只 -> 本次进入回测:{len(sample_qs)} 只", flush=True)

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

    # 汇总分赛道表现
    tracks_close, tracks_open = [], []
    order = ["BOTTOM_START", "MID_START", "RIGHT", "DRAGON_BOARD", "BOTTOM_SEED"]
    for pk in order:
        c_list = [r["close_trade"] for r in all_records if r["pool"] == pk and r["close_trade"]]
        o_list = [r["open_trade"] for r in all_records if r["pool"] == pk and r["open_trade"]]
        tracks_close.append(summarize_track(c_list, TRACK_NAMES[pk]))
        tracks_open.append(summarize_track(o_list, TRACK_NAMES[pk]))

    # 全部可买启动汇总（不含潜伏底）
    all_buy_close = [r["close_trade"] for r in all_records if r["pool"] != "BOTTOM_SEED" and r["close_trade"]]
    all_buy_open = [r["open_trade"] for r in all_records if r["pool"] != "BOTTOM_SEED" and r["open_trade"]]
    tracks_close.append(summarize_track(all_buy_close, "合计·全部可买启动(不含底苗)"))
    tracks_open.append(summarize_track(all_buy_open, "合计·全部可买启动(不含底苗)"))

    port = simulate_portfolio(all_records, idx_map, min_d, max_d)
    diags = build_diagnostics(tracks_close, tracks_open, port)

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
        "portfolio": port,
        "tracks_close": tracks_close,
        "tracks_next_open": tracks_open,
        "diagnostics": diags,
    }

    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    html = BT_HTML_TEMPLATE.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)

    # 输出 Markdown 报告并打印到 Actions 日志
    md_lines = [
        f"### 📊 V10.1 纯技术底座历史回测报告（{min_d} ~ {max_d}）",
        f"> 样本 `{tested_ok}` 只主板股 | 捕获信号 `{len(all_records)}` 次 | 摩擦扣减 `{COST_RT*100:.2f}%` | 5槽位纪律组合 **`{port['total_ret']:+.2f}%`**（同期上证 `{port['sh_ret']:+.2f}%` · 最大回撤 `-{port['max_dd']:.2f}%`）",
        "",
        "| 赛道 | 信号数 | T+1均益 | T+3均益 | T+5均益 | 纪律胜率 | 盈亏比 | 单笔期望 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for t in tracks_close:
        md_lines.append(
            f"| {t['label']} | {t['count']} | {t['avg_d1']:+.2f}% | {t['avg_d3']:+.2f}% | {t['avg_d5']:+.2f}% | {t['disc_win_rate']:.1f}% | {t['pl_ratio']:.2f} | **{t['disc_exp']:+.2f}%** |"
        )
    md_lines.append("")
    for d in diags:
        clean_d = d.replace("<b>", "**").replace("</b>", "**").replace("&lt;", "<")
        md_lines.append(f"- {clean_d}")

    pages_url = get_pages_url()
    if pages_url:
        md_lines.append(f"\n🌐 **[点此查看可视化回测资金曲线报告]({pages_url}backtest.html)**")

    md_text = "\n".join(md_lines)
    with open(MD_OUT, "w", encoding="utf-8") as f:
        f.write(md_text)

    print("\n" + md_text + "\n", flush=True)
    push_notifications(f"V10.1历史回测({min_d}~{max_d}) 组合{port['total_ret']:+.1f}%", md_text)


if __name__ == "__main__":
    main()