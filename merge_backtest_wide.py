import datetime
import glob
import html
import json
import os
from collections import defaultdict

SHARD_DIR = "bt_wide_shards"
SUMMARY_JSON_OUT = "docs/backtest_wide_summary.json"
HTML_OUT = "docs/backtest_wide.html"
SURVIVOR_HAIRCUT_PCT = 0.15

ENG_CN = {
    "LOW_QI": "👑 S级·低灯启 (3~4灯 · 1.1~2.0x)",
    "XI_4L": "💧 隐藏王牌·4灯2图吸",
    "DI_TO_QI": "🔥 A级·底→启 (3~4灯 · 1.1~2.0x)",
    "TU_6L": "🚀 6灯强突 (挖2~3x坑)",
}
ENG_ORDER = ["LOW_QI", "XI_4L", "DI_TO_QI", "TU_6L"]
DIP_CN = {
    "d00": "0.0% 平盘即买",
    "d05": "-0.5% 浅绿低吸 (V18.4冠军)",
    "d08": "-0.8% 温和绿吸",
    "d10": "-1.0% 中绿低吸",
}


def build_historical_breadth(breadth_sum: dict):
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
        daily[d] = {"tot": tot, "up_ratio": up_ratio, "ma3": ma3, "zt": zt, "dt": dt, "green_full": green_full}
    return daily


def _is_friday(d_str: str) -> bool:
    try:
        return datetime.date.fromisoformat(d_str[:10]).weekday() == 4
    except Exception:
        return False


def calc_stats_from_evs(evs: list, dip_k: str = "d05"):
    vals_s7, vals_s7b, vals_s10 = [], [], []
    for e in evs:
        rec = e["dips"].get(dip_k)
        if not rec:
            continue
        vals_s7.append(float(rec[1]))
        vals_s7b.append(float(rec[3]))
        vals_s10.append(float(rec[5]))

    def _agg(arr):
        n = len(arr)
        if n == 0:
            return {"n": 0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "sum": 0.0, "stress": 0.0}
        w = sum(1 for x in arr if x > 0)
        wp = sum(x for x in arr if x > 0)
        lp = sum(abs(x) for x in arr if x <= 0)
        avg = sum(arr) / n
        return {
            "n": n,
            "wr": round(w / n * 100.0, 1),
            "avg": round(avg, 2),
            "pf": round(wp / max(lp, 0.01), 2),
            "sum": round(sum(arr), 1),
            "stress": round(avg - SURVIVOR_HAIRCUT_PCT, 2),
        }

    return {"s7": _agg(vals_s7), "s7b": _agg(vals_s7b), "s10": _agg(vals_s10)}


def simulate_tiered_portfolio(evs: list, dip_k: str = "d05", sell_mode: str = "s7", weight_map=None, max_pos: int = 3, init_cap: float = 100000.0):
    """第8号凯利风控 + 第17号资金曲线专家：10万本金分级仓位并发复利仿真"""
    if weight_map is None:
        weight_map = {"SS": 0.45, "S": 0.35, "A": 0.25}
    ret_idx = 1 if sell_mode == "s7" else (3 if sell_mode == "s7b" else 5)
    ex_idx = 2 if sell_mode == "s7" else (4 if sell_mode == "s7b" else 6)

    by_entry = defaultdict(list)
    all_dates = set()
    for e in evs:
        rec = e["dips"].get(dip_k)
        if not rec:
            continue
        ed = rec[0]
        xd = rec[ex_idx]
        ret = float(rec[ret_idx])
        by_entry[ed].append((float(e["sc"]), e["c"], xd, ret, e["tier"]))
        all_dates.add(ed)
        all_dates.add(xd)

    if not all_dates:
        return {
            "executed": 0, "final_equity": init_cap, "total_ret_pct": 0.0,
            "cagr_pct": 0.0, "max_dd_pct": 0.0, "calmar": 0.0,
            "win_rate": 0.0, "max_consec_loss": 0, "yearly_ret": {},
        }

    sorted_dates = sorted(all_dates)
    cash = init_cap
    open_pos = []
    peak_eq = init_cap
    max_dd = 0.0
    consec_loss = max_consec_loss = 0
    exec_cnt = exec_wins = 0
    yr_end_eq = {}

    for d in sorted_dates:
        yr = d[:4]
        still = []
        for pos in open_pos:
            if pos["exit_d"] <= d:
                cash += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
                exec_cnt += 1
                if pos["ret"] > 0:
                    exec_wins += 1
                    consec_loss = 0
                else:
                    consec_loss += 1
                    max_consec_loss = max(max_consec_loss, consec_loss)
            else:
                still.append(pos)
        open_pos = still

        cur_eq = cash + sum(p["alloc"] for p in open_pos)
        if cur_eq > peak_eq:
            peak_eq = cur_eq
        dd = (peak_eq - cur_eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0
        max_dd = max(max_dd, dd)

        cands = sorted(by_entry.get(d, []), key=lambda x: x[0], reverse=True)
        held = {p["code"] for p in open_pos}
        mult = 0.5 if consec_loss >= 3 else 1.0
        for sc, code, xd, ret, tier in cands:
            if len(open_pos) >= max_pos:
                break
            if code in held:
                continue
            w = float(weight_map.get(tier, 0.30)) * mult
            alloc = min(cash, cur_eq * w)
            if alloc < cur_eq * 0.08:
                continue
            cash -= alloc
            open_pos.append({"code": code, "exit_d": xd, "alloc": alloc, "ret": ret})
            held.add(code)

        yr_end_eq[yr] = cash + sum(p["alloc"] for p in open_pos)

    for pos in open_pos:
        cash += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
        exec_cnt += 1
        if pos["ret"] > 0:
            exec_wins += 1
    final_eq = cash
    yr_end_eq[sorted_dates[-1][:4]] = final_eq
    max_dd = max(max_dd, (peak_eq - final_eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0)

    total_ret = (final_eq / init_cap - 1.0) * 100.0
    cagr = ((final_eq / init_cap) ** (1.0 / 5.9) - 1.0) * 100.0 if final_eq > 0 else -100.0
    calmar = round(cagr / max(max_dd, 0.5), 2)
    yearly_ret = {}
    prev_e = init_cap
    for y in sorted(yr_end_eq.keys()):
        ey = yr_end_eq[y]
        yearly_ret[y] = round((ey / prev_e - 1.0) * 100.0, 1) if prev_e > 0 else 0.0
        prev_e = ey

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
    cls = "wr-hi" if v >= 72.0 else ("wr-mid" if v >= 62.0 else "wr-lo")
    return f'<span class="{cls}">{v:.1f}%</span>'


def render_html(summary):
    esc = html.escape
    meta = summary["meta"]

    # 1) 四核独立解剖表
    eng_rows = []
    for ek in ENG_ORDER:
        d = summary["engines"].get(ek)
        if not d:
            continue
        m = d["all"]["s7"]
        m10 = d["all"]["s10"]
        h1 = d["h1"]["s7"]
        h2 = d["h2"]["s7"]
        mw = d["win65"]["s7"]
        eng_rows.append(
            f"<tr class='{'row-pass' if (h1['avg'] > 0 and h2['avg'] > 0) else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(ENG_CN[ek])}</td>"
            f"<td>{m['n']}</td><td>{fmt_wr(m['wr'])}</td>"
            f"<td>{fmt_pct(m['avg'])} <span class='sub'>PF {m['pf']}</span></td>"
            f"<td>{fmt_pct(m10['avg'])} <span class='sub'>PF {m10['pf']}</span></td>"
            f"<td><span class='sub'>{h1['wr']:.0f}%/{h1['avg']:+.2f}%({h1['n']})</span></td>"
            f"<td><span class='sub'>{h2['wr']:.0f}%/{h2['avg']:+.2f}%({h2['n']})</span></td>"
            f"<td>{fmt_wr(mw['wr'])} / {fmt_pct(mw['avg'])} <span class='sub'>({mw['n']}笔)</span></td>"
            f"</tr>"
        )

    # 2) 参数高原表（4档买点 × 3档卖法）
    plat_rows = []
    for dk in ("d00", "d05", "d08", "d10"):
        d = summary["dip_plateau"].get(dk)
        if not d:
            continue
        s7, s7b, s10 = d["all"]["s7"], d["all"]["s7b"], d["all"]["s10"]
        h1, h2 = d["h1"]["s7"], d["h2"]["s7"]
        plat_rows.append(
            f"<tr class='{'row-pass' if dk == 'd05' else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(DIP_CN[dk])}</td>"
            f"<td>{s7['n']}</td>"
            f"<td>{fmt_wr(s7['wr'])} / {fmt_pct(s7['avg'])} <span class='sub'>PF {s7['pf']}</span></td>"
            f"<td>{fmt_wr(s7b['wr'])} / {fmt_pct(s7b['avg'])} <span class='sub'>PF {s7b['pf']}</span></td>"
            f"<td>{fmt_wr(s10['wr'])} / {fmt_pct(s10['avg'])} <span class='sub'>PF {s10['pf']}</span></td>"
            f"<td><span class='sub'>{h1['wr']:.0f}%/{h1['avg']:+.2f}%({h1['n']})</span></td>"
            f"<td><span class='sub'>{h2['wr']:.0f}%/{h2['avg']:+.2f}%({h2['n']})</span></td>"
            f"</tr>"
        )

    # 3) 星期效应表
    wk_rows = []
    for lbl, k in (("周一~周四入场 (现行允许)", "mon_thu"), ("周五入场 (现行禁买)", "fri")):
        m = summary["weekday_check"][k]["s7"]
        m10 = summary["weekday_check"][k]["s10"]
        wk_rows.append(
            f"<tr><td style='text-align:left;font-weight:700;'>{esc(lbl)}</td>"
            f"<td>{m['n']}</td><td>{fmt_wr(m['wr'])}</td><td>{fmt_pct(m['avg'])} (PF {m['pf']})</td>"
            f"<td>{fmt_wr(m10['wr'])} / {fmt_pct(m10['avg'])}</td></tr>"
        )

    # 4) 10万本金分级仓位 & 消融组合终极榜
    port_rows = []
    for item in summary["portfolios"]:
        p7, p7b, p10 = item["s7"], item["s7b"], item["s10"]
        yr_str = " ".join(f"{y[2:]}:{v:+.0f}%" for y, v in sorted(p7["yearly_ret"].items()))
        all_pos = all(v > 0 for v in p7["yearly_ret"].values()) and len(p7["yearly_ret"]) >= 6
        port_rows.append(
            f"<tr class='{'row-pass' if all_pos else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(item['label'])}</td>"
            f"<td>{p7['executed']}</td><td>{fmt_wr(p7['win_rate'])}</td>"
            f"<td><b>¥{int(p7['final_equity']):,}</b> <span class='sub'>(年化{p7['cagr_pct']:+.1f}%)</span></td>"
            f"<td><b class='dn'>-{p7['max_dd_pct']:.1f}%</b> <span class='sub'>卡玛{p7['calmar']}</span></td>"
            f"<td>¥{int(p7b['final_equity']):,} <span class='sub'>(-{p7b['max_dd_pct']:.1f}%)</span></td>"
            f"<td>¥{int(p10['final_equity']):,} <span class='sub'>(-{p10['max_dd_pct']:.1f}%)</span></td>"
            f"<td style='text-align:left;'><span class='sub'>{esc(yr_str)}</span></td>"
            f"</tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🏆 V18.5 终极定型消融报告（20人委员会 · 真6年满血绿灯）</title>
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
    table {{ width: 100%; border-collapse: collapse; min-width: 740px; font-size: 12px; }}
    th, td {{ padding: 7px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    tr.row-pass {{ background: rgba(22, 163, 74, 0.18); }}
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
        <h1>🏆 V18.5 终极定型消融报告（20人委员会 · 真6年 2021~2026）</h1>
        <div class="meta">全主板：<b>{meta['stocks_audited']}</b> 股 ｜ 均K线 <b>{meta['avg_bars']}</b> 根 ｜ 历史广度 <b>{meta['breadth_days']}</b> 日 ｜ 摩擦 <b>{meta['fee_slip_pct']}%</b> ｜ 生成：{esc(meta['generated_at'])}</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🔬 1. 四核各自独立成绩（G3季线 + 满血绿灯 + -0.5%浅绿）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">独立子引擎</th><th>成交</th><th>卖7胜率</th><th>卖7均益 / PF</th><th>卖10均益 / PF</th><th>前3年熊</th><th>后3年轮</th><th>叠加获利≤65%+排困境</th></tr></thead>
          <tbody>{''.join(eng_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>⛰️ 2. 参数高原验真（4档买点 × 3档卖法 · 严防单点过拟合）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">买点档位</th><th>成交</th><th>卖7(+3%/+7%)</th><th>卖7B(+3.5%/+8%)</th><th>卖10(+6%锁5%)</th><th>前3年熊(卖7)</th><th>后3年轮(卖7)</th></tr></thead>
          <tbody>{''.join(plat_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>📅 3. 星期效应实证（周一~周四 vs 周五入场）</h2>
      <div class="tbox">
        <table style="min-width:500px;">
          <thead><tr><th style="text-align:left;">入场日</th><th>成交</th><th>卖7胜率</th><th>卖7均益 / PF</th><th>卖10胜率 / 均益</th></tr></thead>
          <tbody>{''.join(wk_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>💰 4. 10万本金 6 年分级仓位 & 消融组合终极复利榜（绿底=6年全正）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">组合方案（满血绿灯日 · 最多3仓 · 3连亏半仓）</th><th>成交</th><th>胜率</th><th>卖7期末(年化)</th><th>回撤 / 卡玛</th><th>卖7B期末(回撤)</th><th>卖10期末(回撤)</th><th style="text-align:left;">6年逐年收益(21~26)</th></tr></thead>
          <tbody>{''.join(port_rows)}</tbody>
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

    all_events = []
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
        all_events.extend(d.get("events") or [])
        for k, v in (d.get("sig_counts") or {}).items():
            merged_sigs[k] += int(v)
        for dk, arr4 in (d.get("daily_breadth") or {}).items():
            b = breadth_sum[dk]
            for j in range(4):
                b[j] += int(arr4[j])

    daily_breadth = build_historical_breadth(breadth_sum)
    br_days = sum(1 for d in daily_breadth if d >= "2021-01-01")

    # 过滤至满血绿灯日（与实盘总闸 1:1 对齐）
    gf_events = [e for e in all_events if (daily_breadth.get(e["sd"]) or {}).get("green_full", False)]

    # 1) 四核各自独立表现
    engines_out = {}
    for ek in ENG_ORDER:
        sub = [e for e in gf_events if e["eng"] == ek]
        engines_out[ek] = {
            "all": calc_stats_from_evs(sub, "d05"),
            "h1": calc_stats_from_evs([e for e in sub if e["sd"][:4] <= "2023"], "d05"),
            "h2": calc_stats_from_evs([e for e in sub if e["sd"][:4] >= "2024"], "d05"),
            "win65": calc_stats_from_evs([e for e in sub if e["nd"] == 1 and e["w65"] == 1], "d05"),
        }

    # 2) 参数高原验真（4档买点 × 3档卖法）
    dip_plateau = {}
    for dk in ("d00", "d05", "d08", "d10"):
        dip_plateau[dk] = {
            "all": calc_stats_from_evs(gf_events, dk),
            "h1": calc_stats_from_evs([e for e in gf_events if e["sd"][:4] <= "2023"], dk),
            "h2": calc_stats_from_evs([e for e in gf_events if e["sd"][:4] >= "2024"], dk),
        }

    # 3) 星期效应实证（按真实入场日判断是否周五）
    mon_thu_evs = [e for e in gf_events if "d05" in e["dips"] and (not _is_friday(e["dips"]["d05"][0]))]
    fri_evs = [e for e in gf_events if "d05" in e["dips"] and _is_friday(e["dips"]["d05"][0])]
    weekday_check = {
        "mon_thu": calc_stats_from_evs(mon_thu_evs, "d05"),
        "fri": calc_stats_from_evs(fri_evs, "d05"),
    }

    # 4) 10万本金分级仓位 & 消融组合仿真
    w_std = {"SS": 0.45, "S": 0.35, "A": 0.25}
    w_aggr = {"SS": 0.50, "S": 0.35, "A": 0.20}
    port_specs = [
        ("QUAD_ALL_TIERED", "🏆 四核全量分级 (SS50%/S35%/A20%)", gf_events, "d05", w_aggr),
        ("QUAD_ALL_STD", "🛡️ 四核全量稳健 (SS45%/S35%/A25%)", gf_events, "d05", w_std),
        ("QUAD_NO_FRI", "📅 四核全量 + 周五禁买 (SS50%/S35%/A20%)", mon_thu_evs, "d05", w_aggr),
        ("QUAD_DIP08", "⛰️ 四核全量 · -0.8%买点对照", gf_events, "d08", w_aggr),
        ("QUAD_DIP00", "⛰️ 四核全量 · 0.0%平盘买点对照", gf_events, "d00", w_aggr),
        ("TRIO_NO_DIQI", "🔬 消融A：去掉[底→启] (低灯启+4灯吸+6灯突)", [e for e in gf_events if e["eng"] != "DI_TO_QI"], "d05", w_aggr),
        ("TRIO_NO_XI", "🔬 消融B：去掉[4灯吸] (低灯启+底→启+6灯突)", [e for e in gf_events if e["eng"] != "XI_4L"], "d05", w_aggr),
        ("TRIO_NO_TU", "🔬 消融C：去掉[6灯突] (低灯启+底→启+4灯吸)", [e for e in gf_events if e["eng"] != "TU_6L"], "d05", w_aggr),
        ("ELITE_WIN65_ND", "💎 精锐版：仅获利≤65%+排困境 (SS50%/S35%)", [e for e in gf_events if e["nd"] == 1 and e["w65"] == 1], "d05", w_aggr),
        ("ELITE_WIN65_PLUS_TU", "🚀 黄金混编：获利≤65%四核 + 全量6灯强突", [e for e in gf_events if (e["nd"] == 1 and e["w65"] == 1) or e["eng"] == "TU_6L"], "d05", w_aggr),
    ]

    portfolios = []
    for key, label, ev_sub, dk, wm in port_specs:
        portfolios.append({
            "key": key,
            "label": label,
            "s7": simulate_tiered_portfolio(ev_sub, dk, "s7", wm),
            "s7b": simulate_tiered_portfolio(ev_sub, dk, "s7b", wm),
            "s10": simulate_tiered_portfolio(ev_sub, dk, "s10", wm),
        })

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V18.5_FINAL_ABLATION_6Y",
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
        "engines": engines_out,
        "dip_plateau": dip_plateau,
        "weekday_check": weekday_check,
        "portfolios": portfolios,
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ V18.5 终极定型消融报告生成完毕（满血绿灯事件 {len(gf_events)} 条）", flush=True)


if __name__ == "__main__":
    main()