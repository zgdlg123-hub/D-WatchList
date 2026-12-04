import datetime
import glob
import html
import json
import os
from collections import defaultdict

SHARD_DIR = "bt_wide_shards"
SUMMARY_JSON_OUT = "docs/backtest_wide_summary.json"
HTML_OUT = "docs/backtest_wide.html"
SURVIVOR_HAIRCUT_PCT = 0.15  # 第19号专家：幸存者偏差压力测试每笔额外扣除0.15%

STRAT_META = [
    ("BASE_V180_LOWQI_15", "⚪ [基准] V18.0原版低灯启 (-1.5%)"),
    ("QUAD_G3_DIP15", "⚪ [基准] 四核+G3季线 (-1.5%)"),
    ("QUAD_G3_DIP05", "⚡ [V18.4] 四核+G3季线 (-0.5%浅绿)"),
    ("QUAD_G3_WIN65_05", "🎯 [V18.4] 四核+G3+获利≤65%+排困境 (-0.5%)"),
    ("QUAD_G3_WIN65_BOX18_05", "🔥 [V18.4] 四核+G3+获利≤65%+振幅≥18% (-0.5%)"),
    ("QUAD_G3_WIN65_WEEK_05", "🗓️ [V18.4] 四核+G3+获利≤65%+周线共振 (-0.5%)"),
    ("QUAD_G3_ULTRA_05", "💎 [V18.4] 四核+G3+获利≤65%+振幅≥18%+20线向上 (-0.5%)"),
    ("QUAD_G3_MID_ALPHA_05", "🎯 [V18.4] 四核+G3+获利≤65%+中超额1.5~3.5% (-0.5%)"),
    ("LOWQI_G1_DIP05", "👑 [V18.4] S级低灯启+G1双20 (-0.5%浅绿)"),
    ("LOWQI_G3_DIP15", "👑 [V18.4] S级低灯启+G3季线 (-1.5%对照)"),
    ("LOWQI_G3_DIP05", "👑 [V18.4] S级低灯启+G3季线 (-0.5%浅绿)"),
    ("LOWQI_G3_WEEK_05", "👑 [V18.4] S级低灯启+G3+周线共振 (-0.5%)"),
    ("WARC_G1_DIP05", "🌙 [第20号] 周线圆弧底×日拐点+G1 (-0.5%)"),
    ("WARC_G3_DIP15", "🌙 [第20号] 周线圆弧底×日拐点+G3 (-1.5%对照)"),
    ("WARC_G3_DIP05", "🌙 [第20号] 周线圆弧底×日拐点+G3 (-0.5%浅绿)"),
    ("V184_MASTER_05", "🏆 [V18.4终极主池] 黄金双引擎+周线共振 (-0.5%)"),
]
STRAT_CN = dict(STRAT_META)
STRAT_ORDER = [k for k, _ in STRAT_META]


def build_historical_breadth(breadth_sum: dict):
    """第18号专家：合并6分片1921股每日涨跌，还原2021~2026完整真实每日主板广度与MA3广度"""
    dates = sorted(breadth_sum.keys())
    daily = {}
    up_hist = []
    for d in dates:
        tot, up, zt, dt = breadth_sum[d]
        up_ratio = round(up / tot * 100.0, 1) if tot > 0 else 50.0
        up_hist.append(up_ratio)
        ma3 = round(sum(up_hist[-3:]) / len(up_hist[-3:]), 1)
        is_freeze = (tot >= 300) and (up_ratio < 28.0 or (up_ratio < 45.0 and dt >= 15))
        is_diverge = (not is_freeze) and (tot >= 300) and (up_ratio < 45.0)
        green_full = (not is_freeze) and (not is_diverge) and (up_ratio >= 45.0) and (ma3 >= 45.0)
        green_today = (not is_freeze) and (not is_diverge) and (up_ratio >= 45.0)
        daily[d] = {
            "tot": tot,
            "up_ratio": up_ratio,
            "ma3": ma3,
            "zt": zt,
            "dt": dt,
            "green_full": green_full,
            "green_today": green_today,
        }
    return daily


def calc_trade_stats(trades: list, sig_total: int = 0):
    fil = len(trades)
    if fil == 0:
        return {
            "signals": sig_total, "filled": 0, "fill_rate": 0.0,
            "s7_wr": 0.0, "s7_avg": 0.0, "s7_pf": 0.0, "s7_sum": 0.0,
            "s7_stress_avg": 0.0,
            "s10_wr": 0.0, "s10_avg": 0.0, "s10_pf": 0.0, "s10_sum": 0.0,
        }
    s7s = [float(t[6]) for t in trades]
    s10s = [float(t[7]) for t in trades]
    s7_w = sum(1 for x in s7s if x > 0)
    s10_w = sum(1 for x in s10s if x > 0)
    s7_wp = sum(x for x in s7s if x > 0)
    s7_lp = sum(abs(x) for x in s7s if x <= 0)
    s10_wp = sum(x for x in s10s if x > 0)
    s10_lp = sum(abs(x) for x in s10s if x <= 0)
    s7_avg = sum(s7s) / fil
    s10_avg = sum(s10s) / fil
    return {
        "signals": sig_total if sig_total > 0 else fil,
        "filled": fil,
        "fill_rate": round(fil / sig_total * 100.0, 1) if sig_total > 0 else 100.0,
        "s7_wr": round(s7_w / fil * 100.0, 1),
        "s7_avg": round(s7_avg, 2),
        "s7_pf": round(s7_wp / max(s7_lp, 0.01), 2),
        "s7_sum": round(sum(s7s), 1),
        "s7_stress_avg": round(s7_avg - SURVIVOR_HAIRCUT_PCT, 2),
        "s10_wr": round(s10_w / fil * 100.0, 1),
        "s10_avg": round(s10_avg, 2),
        "s10_pf": round(s10_wp / max(s10_lp, 0.01), 2),
        "s10_sum": round(sum(s10s), 1),
    }


def simulate_real_portfolio(trades: list, sell_mode: str = "s7", init_cap: float = 100000.0, max_pos: int = 3, streak_cut: bool = True):
    """第17号专家：10万本金真实账户并发与复利资金曲线仿真器"""
    if not trades:
        return {
            "executed": 0, "final_equity": init_cap, "total_ret_pct": 0.0,
            "cagr_pct": 0.0, "max_dd_pct": 0.0, "calmar": 0.0,
            "win_rate": 0.0, "max_consec_loss": 0, "yearly_ret": {},
        }

    by_entry = defaultdict(list)
    all_dates = set()
    for t in trades:
        entry_d = t[1]
        exit_d = t[2] if sell_mode == "s7" else t[3]
        ret_pct = float(t[6] if sell_mode == "s7" else t[7])
        by_entry[entry_d].append((float(t[5]), t[4], exit_d, ret_pct, t[8]))
        all_dates.add(entry_d)
        all_dates.add(exit_d)

    sorted_dates = sorted(all_dates)
    cash = init_cap
    open_pos = []
    peak_eq = init_cap
    max_dd = 0.0
    consec_loss = 0
    max_consec_loss = 0
    exec_cnt = exec_wins = 0
    yr_start_eq = {}
    yr_end_eq = {}

    for d in sorted_dates:
        yr = d[:4]
        still_open = []
        for pos in open_pos:
            if pos["exit_d"] <= d:
                pnl = pos["alloc"] * (pos["ret_pct"] / 100.0)
                cash += pos["alloc"] + pnl
                exec_cnt += 1
                if pos["ret_pct"] > 0:
                    exec_wins += 1
                    consec_loss = 0
                else:
                    consec_loss += 1
                    if consec_loss > max_consec_loss:
                        max_consec_loss = consec_loss
            else:
                still_open.append(pos)
        open_pos = still_open

        cur_eq = cash + sum(p["alloc"] for p in open_pos)
        if yr not in yr_start_eq:
            yr_start_eq[yr] = cur_eq
        if cur_eq > peak_eq:
            peak_eq = cur_eq
        dd = (peak_eq - cur_eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

        cands = sorted(by_entry.get(d, []), key=lambda x: x[0], reverse=True)
        held_codes = {p["code"] for p in open_pos}
        mult = 0.5 if (streak_cut and consec_loss >= 3) else 1.0
        for score, code, exit_d, ret_pct, tier in cands:
            if len(open_pos) >= max_pos:
                break
            if code in held_codes:
                continue
            target_w = (0.45 if tier == "S" else 0.30) * mult
            alloc = min(cash, cur_eq * target_w)
            if alloc < cur_eq * 0.08:
                continue
            cash -= alloc
            open_pos.append({"code": code, "exit_d": exit_d, "alloc": alloc, "ret_pct": ret_pct})
            held_codes.add(code)

        yr_end_eq[yr] = cash + sum(p["alloc"] for p in open_pos)

    for pos in open_pos:
        pnl = pos["alloc"] * (pos["ret_pct"] / 100.0)
        cash += pos["alloc"] + pnl
        exec_cnt += 1
        if pos["ret_pct"] > 0:
            exec_wins += 1
    final_eq = cash
    if sorted_dates:
        yr_end_eq[sorted_dates[-1][:4]] = final_eq
    if final_eq > peak_eq:
        peak_eq = final_eq
    dd_end = (peak_eq - final_eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0
    max_dd = max(max_dd, dd_end)

    total_ret = (final_eq / init_cap - 1.0) * 100.0
    years_span = 5.9
    cagr = ((final_eq / init_cap) ** (1.0 / years_span) - 1.0) * 100.0 if final_eq > 0 else -100.0
    calmar = round(cagr / max(max_dd, 0.5), 2)

    yearly_ret = {}
    prev_e = init_cap
    for y in sorted(yr_end_eq.keys()):
        e_y = yr_end_eq[y]
        yearly_ret[y] = round((e_y / prev_e - 1.0) * 100.0, 1) if prev_e > 0 else 0.0
        prev_e = e_y

    return {
        "executed": exec_cnt,
        "final_equity": round(final_eq, 0),
        "total_ret_pct": round(total_ret, 1),
        "cagr_pct": round(cagr, 1),
        "max_dd_pct": round(max_dd, 1),
        "calmar": calmar,
        "win_rate": round(exec_wins / exec_cnt * 100.0, 1) if exec_cnt > 0 else 0.0,
        "max_consec_loss": max_consec_loss,
        "yearly_ret": yearly_ret,
    }


def fmt_pct(v):
    cls = "up" if v > 0 else ("dn" if v < 0 else "")
    return f'<span class="{cls}">{v:+.2f}%</span>'


def fmt_wr(v):
    cls = "wr-hi" if v >= 70.0 else ("wr-mid" if v >= 60.0 else "wr-lo")
    return f'<span class="{cls}">{v:.1f}%</span>'


def render_html(summary):
    esc = html.escape
    meta = summary["meta"]
    strats = summary["strategies"]
    br_cmp = summary["breadth_compare"]
    port_s7 = summary["portfolio_s7"]
    port_s10 = summary["portfolio_s10"]

    rows1 = []
    for sk in STRAT_ORDER:
        if sk not in strats:
            continue
        m = strats[sk]["all"]
        h1 = strats[sk]["h1"]
        h2 = strats[sk]["h2"]
        h1_t = f"{h1['s7_wr']:.0f}%/{h1['s7_avg']:+.2f}%({h1['filled']})" if h1["filled"] > 0 else "-"
        h2_t = f"{h2['s7_wr']:.0f}%/{h2['s7_avg']:+.2f}%({h2['filled']})" if h2["filled"] > 0 else "-"
        dual_ok = (h1["filled"] >= 8 and h2["filled"] >= 8 and h1["s7_avg"] > 0 and h2["s7_avg"] > 0)
        cls = "row-pass" if dual_ok else ("row-base" if sk.startswith("BASE_") else "")
        rows1.append(
            f"<tr class='{cls}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(STRAT_CN.get(sk, sk))}</td>"
            f"<td>{m['filled']} <span class='sub'>({m['fill_rate']}%)</span></td>"
            f"<td>{fmt_wr(m['s7_wr'])}</td>"
            f"<td>{fmt_pct(m['s7_avg'])} <span class='sub'>PF {m['s7_pf']}</span></td>"
            f"<td>{fmt_pct(m['s7_stress_avg'])}</td>"
            f"<td>{fmt_wr(m['s10_wr'])} / {fmt_pct(m['s10_avg'])}</td>"
            f"<td><span class='sub'>{h1_t}</span></td>"
            f"<td><span class='sub'>{h2_t}</span></td>"
            f"</tr>"
        )

    rows2 = []
    for sk in STRAT_ORDER:
        if sk not in br_cmp:
            continue
        c = br_cmp[sk]
        m_full = c["green_full"]
        m_h1 = c["green_full_h1"]
        m_h2 = c["green_full_h2"]
        m_bad = c["non_green"]
        h1_t = f"{m_h1['s7_wr']:.0f}%/{m_h1['s7_avg']:+.2f}%({m_h1['filled']})" if m_h1["filled"] > 0 else "-"
        h2_t = f"{m_h2['s7_wr']:.0f}%/{m_h2['s7_avg']:+.2f}%({m_h2['filled']})" if m_h2["filled"] > 0 else "-"
        dual_ok = (m_h1["filled"] >= 5 and m_h2["filled"] >= 8 and m_h1["s7_avg"] > 0 and m_h2["s7_avg"] > 0)
        rows2.append(
            f"<tr class='{'row-pass' if dual_ok else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(STRAT_CN.get(sk, sk))}</td>"
            f"<td>{m_full['filled']}</td><td>{fmt_wr(m_full['s7_wr'])}</td>"
            f"<td>{fmt_pct(m_full['s7_avg'])} <span class='sub'>PF {m_full['s7_pf']}</span></td>"
            f"<td><span class='sub'>{h1_t}</span></td><td><span class='sub'>{h2_t}</span></td>"
            f"<td><span class='sub'>{m_bad['filled']}笔 · {m_bad['s7_wr']:.0f}% / {m_bad['s7_avg']:+.2f}%</span></td>"
            f"</tr>"
        )

    rows3 = []
    for sk in STRAT_ORDER:
        if sk not in port_s7:
            continue
        p7 = port_s7[sk]
        p10 = port_s10[sk]
        yr_str = " ".join(f"{y[2:]}:{v:+.0f}%" for y, v in sorted(p7["yearly_ret"].items()))
        rows3.append(
            f"<tr>"
            f"<td style='text-align:left;font-weight:700;'>{esc(STRAT_CN.get(sk, sk))}</td>"
            f"<td>{p7['executed']}</td>"
            f"<td><b>¥{int(p7['final_equity']):,}</b> <span class='sub'>({p7['total_ret_pct']:+.1f}%)</span></td>"
            f"<td><b class='up'>{p7['cagr_pct']:+.1f}%</b></td>"
            f"<td><b class='dn'>-{p7['max_dd_pct']:.1f}%</b></td>"
            f"<td><b>{p7['calmar']}</b></td>"
            f"<td>¥{int(p10['final_equity']):,} <span class='sub'>(-{p10['max_dd_pct']:.1f}%)</span></td>"
            f"<td style='text-align:left;'><span class='sub'>{esc(yr_str)}</span></td>"
            f"</tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🏆 V18.4 20人专家委员会终极提纯报告 (真6年 · 历史广度 · 10万实盘资金曲线)</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1240px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.8px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }}
    .sec {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 12px; }}
    .sec h2 {{ font-size: 14.5px; margin: 0 0 8px 0; color: #38bdf8; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 760px; font-size: 12px; }}
    th, td {{ padding: 7px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    tr.row-pass {{ background: rgba(22, 163, 74, 0.18); }}
    tr.row-base {{ background: rgba(148, 163, 184, 0.08); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; }}
    .up {{ color: #f87171; font-weight: 800; }}
    .dn {{ color: #4ade80; font-weight: 800; }}
    .wr-hi {{ color: #4ade80; font-weight: 900; }}
    .wr-mid {{ color: #facc15; font-weight: 700; }}
    .wr-lo {{ color: #f87171; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🏆 V18.4 20人专家委员会终极提纯报告 (真6年 2021~2026)</h1>
        <div class="meta">
          全主板：<b>{meta['stocks_audited']}</b> 股 ｜ 均K线 <b>{meta['avg_bars']}</b> 根 ｜ 真实历史广度覆盖 <b>{meta['breadth_days']}</b> 交易日 ｜ 摩擦 <b>{meta['fee_slip_pct']}%</b> (+幸存者压测0.15%)<br>
          绿底行 = 前3年(21-23熊震)与后3年(24-26轮动)双半场全正 ｜ 生成：{esc(meta['generated_at'])}
        </div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🔬 1. 信号级精准度总榜（-0.5%浅绿 + 周线共振 + 单因子提纯 + 幸存者压测）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">策略版本</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益 / PF</th><th>幸存者压测均益</th><th>卖10胜率 / 均益</th><th>前3年(21-23熊)</th><th>后3年(24-26轮)</th></tr></thead>
          <tbody>{''.join(rows1)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>🌡️ 2. 第18号专家：叠加 6 年真实主板广度总闸（当日涨≥45% 且 MA3广度≥45%）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">策略版本（仅在满血绿灯日开仓）</th><th>绿灯成交</th><th>卖7胜率</th><th>卖7均益 / PF</th><th>绿灯·前3年熊</th><th>绿灯·后3年轮</th><th>被拦截的非绿灯日(对比)</th></tr></thead>
          <tbody>{''.join(rows2)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>💰 3. 第17号专家：10万本金 6 年真实并发复利资金曲线（最多3仓 · 3连亏半仓熔断）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">策略版本（10万起步 · 仅满血绿灯日）</th><th>成交笔</th><th>卖7期末资产</th><th>卖7年化</th><th>卖7最大回撤</th><th>卡玛比</th><th>卖10期末(回撤)</th><th style="text-align:left;">逐年实盘收益(21~26)</th></tr></thead>
          <tbody>{''.join(rows3)}</tbody>
        </table>
      </div>
    </div>
  </div>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not files:
        raise SystemExit(f"❌ 未找到分片文件：{SHARD_DIR}/shard_*.json")

    merged_trades = defaultdict(list)
    merged_sigs = defaultdict(int)
    breadth_sum = defaultdict(lambda: [0, 0, 0, 0])
    stocks_audited = total_universe = 0
    shard_total = len(files)
    trade_date = ""
    fee_slip_pct = 0.30
    bars_vals = []

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        stocks_audited += int(d.get("shard_stocks", 0))
        total_universe = max(total_universe, int(d.get("total_universe", 0)))
        shard_total = max(shard_total, int(d.get("shard_total", 1)))
        fee_slip_pct = float(d.get("fee_slip_pct", fee_slip_pct))
        if d.get("avg_bars"):
            bars_vals.append(int(d["avg_bars"]))
        if d.get("trade_date"):
            trade_date = max(trade_date, str(d["trade_date"]))
        for sk, arr in (d.get("trades") or {}).items():
            merged_trades[sk].extend(arr)
        for sk, cnt in (d.get("sig_counts") or {}).items():
            merged_sigs[sk] += int(cnt)
        for dk, arr4 in (d.get("daily_breadth") or {}).items():
            b = breadth_sum[dk]
            for j in range(4):
                b[j] += int(arr4[j])

    daily_breadth = build_historical_breadth(breadth_sum)
    br_days = sum(1 for d in daily_breadth if d >= "2021-01-01")

    strategies_out = {}
    breadth_compare = {}
    portfolio_s7 = {}
    portfolio_s10 = {}
    portfolio_s7_nobrd = {}

    for sk in STRAT_ORDER:
        t_all = merged_trades.get(sk, [])
        s_cnt = merged_sigs.get(sk, 0)
        if not t_all and s_cnt == 0:
            continue
        t_h1 = [t for t in t_all if t[0][:4] <= "2023"]
        t_h2 = [t for t in t_all if t[0][:4] >= "2024"]
        strategies_out[sk] = {
            "all": calc_trade_stats(t_all, s_cnt),
            "h1": calc_trade_stats(t_h1),
            "h2": calc_trade_stats(t_h2),
        }

        t_gf = [t for t in t_all if (daily_breadth.get(t[0]) or {}).get("green_full", False)]
        t_ng = [t for t in t_all if not (daily_breadth.get(t[0]) or {}).get("green_full", False)]
        breadth_compare[sk] = {
            "green_full": calc_trade_stats(t_gf),
            "green_full_h1": calc_trade_stats([t for t in t_gf if t[0][:4] <= "2023"]),
            "green_full_h2": calc_trade_stats([t for t in t_gf if t[0][:4] >= "2024"]),
            "non_green": calc_trade_stats(t_ng),
        }

        portfolio_s7[sk] = simulate_real_portfolio(t_gf, sell_mode="s7", init_cap=100000.0, max_pos=3, streak_cut=True)
        portfolio_s10[sk] = simulate_real_portfolio(t_gf, sell_mode="s10", init_cap=100000.0, max_pos=3, streak_cut=True)
        portfolio_s7_nobrd[sk] = simulate_real_portfolio(t_all, sell_mode="s7", init_cap=100000.0, max_pos=3, streak_cut=True)

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V18.4_20EXPERTS_6Y",
            "fee_slip_pct": fee_slip_pct,
            "survivor_haircut_pct": SURVIVOR_HAIRCUT_PCT,
            "shards_loaded": len(files),
            "shard_total": shard_total,
            "total_universe": total_universe,
            "stocks_audited": stocks_audited,
            "avg_bars": int(sum(bars_vals) / max(len(bars_vals), 1)) if bars_vals else 0,
            "breadth_days": br_days,
            "trade_date": trade_date,
            "generated_at": now_bj,
        },
        "strategies": strategies_out,
        "breadth_compare": breadth_compare,
        "portfolio_s7": portfolio_s7,
        "portfolio_s10": portfolio_s10,
        "portfolio_s7_nobrd": portfolio_s7_nobrd,
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ V18.4 20人委员会终极报告生成完毕（{stocks_audited} 股 / 广度 {br_days} 日）", flush=True)


if __name__ == "__main__":
    main()