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
REPO_ANNUAL_PCT = 1.80  # 空仓闲置资金国债逆回购/货基现实年化利率 1.8%

ENG_CN = {
    "LOW_QI": "👑 S级·低灯启",
    "TU_6L": "🚀 A级·6灯强突",
    "DI_TO_QI": "🔥 A级·精修底→启",
    "XI_4L": "💧 B级·4灯2图吸",
}
ENG_ORDER = ["LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L"]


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


def _pick_exit(ev: dict, exit_mode: str):
    ex = ev["exits"]
    if exit_mode in ("s7", "s10", "s7_fly", "s10_fly"):
        return ex[exit_mode]
    if exit_mode == "pair_t5":
        return ex["s7"] if ev["eng"] in ("LOW_QI", "DI_TO_QI") else ex["s10"]
    if exit_mode == "pair_fly":
        return ex["s7_fly"] if ev["eng"] in ("LOW_QI", "DI_TO_QI") else ex["s10_fly"]
    return ex["s7"]


def calc_exit_stats(evs: list, exit_mode: str):
    arr = [float(_pick_exit(e, exit_mode)[0]) for e in evs]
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


def simulate_portfolio_v186(
    evs: list,
    trade_calendar: list,
    exit_mode: str = "s7",
    rank_field: str = "sc_base",
    weight_map=None,
    max_pos: int = 3,
    init_cap: float = 100000.0,
    with_repo: bool = False,
):
    """第8号(凯利风控) + 第17号(资金曲线仿真)联合引擎"""
    if weight_map is None:
        weight_map = {"SS": 0.50, "S": 0.35, "A": 0.20}

    by_entry = defaultdict(list)
    for e in evs:
        ret, xd = _pick_exit(e, exit_mode)
        by_entry[e["ed"]].append((float(e.get(rank_field, e["sc_base"])), e["c"], xd, float(ret), e["tier"]))

    cal = sorted(d for d in trade_calendar if d >= "2021-01-01")
    if not cal:
        return {
            "executed": 0, "final_equity": init_cap, "total_ret_pct": 0.0,
            "cagr_pct": 0.0, "max_dd_pct": 0.0, "calmar": 0.0,
            "win_rate": 0.0, "max_consec_loss": 0, "idle_pct": 100.0, "yearly_ret": {},
        }

    daily_repo_rate = (REPO_ANNUAL_PCT / 100.0) / 245.0 if with_repo else 0.0
    cash = init_cap
    open_pos = []
    peak_eq = init_cap
    max_dd = 0.0
    consec_loss = max_consec_loss = 0
    exec_cnt = exec_wins = 0
    yr_end_eq = {}
    cash_ratio_sum = 0.0

    for d in cal:
        yr = d[:4]
        if daily_repo_rate > 0 and cash > 0:
            cash += cash * daily_repo_rate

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

        cur_eq_after = cash + sum(p["alloc"] for p in open_pos)
        cash_ratio_sum += (cash / cur_eq_after) if cur_eq_after > 0 else 1.0
        yr_end_eq[yr] = cur_eq_after

    for pos in open_pos:
        cash += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
        exec_cnt += 1
        if pos["ret"] > 0:
            exec_wins += 1
    final_eq = cash
    yr_end_eq[cal[-1][:4]] = final_eq
    max_dd = max(max_dd, (peak_eq - final_eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0)

    total_ret = (final_eq / init_cap - 1.0) * 100.0
    cagr = ((final_eq / init_cap) ** (1.0 / 5.9) - 1.0) * 100.0 if final_eq > 0 else -100.0
    calmar = round(cagr / max(max_dd, 0.5), 2)
    idle_pct = round(cash_ratio_sum / len(cal) * 100.0, 1)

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
        "idle_pct": idle_pct,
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

    eng_rows = []
    for ek in ENG_ORDER + ["ALL_QUAD"]:
        d = summary["exit_by_engine"].get(ek)
        if not d:
            continue
        lbl = "🏆 四核全量合计 (周一~周四)" if ek == "ALL_QUAD" else ENG_CN[ek]
        s7, s10, s7f, s10f = d["s7"], d["s10"], d["s7_fly"], d["s10_fly"]
        eng_rows.append(
            f"<tr class='{'row-pass' if ek == 'ALL_QUAD' else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(lbl)}</td>"
            f"<td>{s7['n']}</td>"
            f"<td>{fmt_wr(s7['wr'])} / {fmt_pct(s7['avg'])} <span class='sub'>PF {s7['pf']}</span></td>"
            f"<td>{fmt_wr(s7f['wr'])} / {fmt_pct(s7f['avg'])} <span class='sub'>PF {s7f['pf']}</span></td>"
            f"<td>{fmt_wr(s10['wr'])} / {fmt_pct(s10['avg'])} <span class='sub'>PF {s10['pf']}</span></td>"
            f"<td>{fmt_wr(s10f['wr'])} / {fmt_pct(s10f['avg'])} <span class='sub'>PF {s10f['pf']}</span></td>"
            f"</tr>"
        )

    p_rows = []
    for item in summary["portfolios"]:
        p = item["pure"]
        pr = item["with_repo"]
        yr_str = " ".join(f"{y[2:]}:{v:+.0f}%" for y, v in sorted(p["yearly_ret"].items()))
        all_pos = all(v > 0 for v in p["yearly_ret"].values()) and len(p["yearly_ret"]) >= 6
        p_rows.append(
            f"<tr class='{'row-pass' if all_pos else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(item['label'])}</td>"
            f"<td>{p['executed']}</td>"
            f"<td>{fmt_wr(p['win_rate'])}</td>"
            f"<td><b>¥{int(p['final_equity']):,}</b> <span class='sub'>({p['cagr_pct']:+.1f}%/年)</span></td>"
            f"<td><b class='dn'>-{p['max_dd_pct']:.1f}%</b> <span class='sub'>卡玛{p['calmar']}</span></td>"
            f"<td><b>¥{int(pr['final_equity']):,}</b> <span class='sub'>({pr['cagr_pct']:+.1f}%/年)</span></td>"
            f"<td><span class='sub'>{p['idle_pct']}%空仓</span></td>"
            f"<td style='text-align:left;'><span class='sub'>{esc(yr_str)}</span></td>"
            f"</tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🚀 V18.6 收益放大器终极赛马报告（20人委员会 · 真6年）</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1260px; margin: 0 auto; }}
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
        <h1>🚀 V18.6 收益放大器终极赛马报告（20人委员会 · 真6年 2021~2026）</h1>
        <div class="meta">全主板：<b>{meta['stocks_audited']}</b> 股 ｜ 满血绿灯+周一~周四入场 ｜ 摩擦：<b>{meta['fee_slip_pct']}%</b> ｜ 空仓逆回购年化：{meta['repo_annual_pct']}% ｜ 生成：{esc(meta['generated_at'])}</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🔥 1. 防卖飞卖法正面 PK（原版 T+5 vs 站稳MA5延伸至T+12）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">子引擎</th><th>成交</th><th>原版卖7·T+5</th><th>卖7·余半追龙(T+12)</th><th>原版卖10·T+5</th><th>卖10·主升追龙(T+12)</th></tr></thead>
          <tbody>{''.join(eng_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>💰 2. 10万本金 6 年真实复利放大器排行榜（绿底=纯策略6年全正）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">组合方案（满血绿灯 · 周一~周四 · 3连亏半仓）</th><th>成交</th><th>胜率</th><th>纯策略期末(年化)</th><th>回撤 / 卡玛</th><th>含空仓逆回购(年化)</th><th>空仓占比</th><th style="text-align:left;">纯策略6年逐年收益(21~26)</th></tr></thead>
          <tbody>{''.join(p_rows)}</tbody>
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
        for dk, arr4 in (d.get("daily_breadth") or {}).items():
            b = breadth_sum[dk]
            for j in range(4):
                b[j] += int(arr4[j])

    daily_breadth = build_historical_breadth(breadth_sum)
    trade_cal = sorted(d for d in daily_breadth if d >= "2021-01-01")

    base_evs = [
        e for e in all_events
        if (daily_breadth.get(e["sd"]) or {}).get("green_full", False) and (not _is_friday(e["ed"]))
    ]
    trio_evs = [e for e in base_evs if e["eng"] != "XI_4L"]

    exit_by_engine = {}
    for ek in ENG_ORDER:
        sub = [e for e in base_evs if e["eng"] == ek]
        exit_by_engine[ek] = {m: calc_exit_stats(sub, m) for m in ("s7", "s10", "s7_fly", "s10_fly")}
    exit_by_engine["ALL_QUAD"] = {m: calc_exit_stats(base_evs, m) for m in ("s7", "s10", "s7_fly", "s10_fly")}

    w3_std = {"SS": 0.50, "S": 0.35, "A": 0.20}
    w2_mid = {"SS": 0.60, "S": 0.45, "A": 0.30}
    w2_hi = {"SS": 0.70, "S": 0.50, "A": 0.35}
    w2_max = {"SS": 0.80, "S": 0.55, "A": 0.35}

    specs = [
        ("BASE_V185_3POS", "⚪ [V18.5基准] 四核·卖7·3仓(50/35/20)", base_evs, "s7", "sc_base", w3_std, 3),
        ("EXIT_PAIR_T5_3POS", "🎯 [杠杆1] 分引擎配卖(启卖7+突吸卖10)·3仓", base_evs, "pair_t5", "sc_base", w3_std, 3),
        ("EXIT_S7_FLY_3POS", "🦅 [杠杆1] 四核·卖7余半追龙(T+12)·3仓", base_evs, "s7_fly", "sc_base", w3_std, 3),
        ("EXIT_S10_FLY_3POS", "🐉 [杠杆1] 四核·卖10主升追龙(T+12)·3仓", base_evs, "s10_fly", "sc_base", w3_std, 3),
        ("EXIT_PAIR_FLY_3POS", "👑 [杠杆1] 分引擎配卖+追龙(T+12)·3仓", base_evs, "pair_fly", "sc_base", w3_std, 3),
        ("RANK_RS_3POS", "🌊 [杠杆2] 卖7余半追龙 + 主线相对强度排序·3仓", base_evs, "s7_fly", "sc_rs", w3_std, 3),
        ("RANK_PRIO_3POS", "🌊 [杠杆2] 卖7余半追龙 + 严格引擎优先排序·3仓", base_evs, "s7_fly", "sc_prio", w3_std, 3),
        ("FOCUS_2POS_MID_S7", "💰 [杠杆3] 四核·原版卖7·2仓集中(60/45/30)", base_evs, "s7", "sc_rs", w2_mid, 2),
        ("FOCUS_2POS_MID_FLY", "🔥 [杠杆1+2+3] 卖7追龙+RS排序+2仓(60/45/30)", base_evs, "s7_fly", "sc_rs", w2_mid, 2),
        ("FOCUS_2POS_HI_FLY", "🚀 [全杠杆冲刺] 卖7追龙+RS排序+2仓(70/50/35)", base_evs, "s7_fly", "sc_rs", w2_hi, 2),
        ("FOCUS_2POS_HI_PFLY", "👑 [全杠杆配卖] 分引擎追龙+RS排序+2仓(70/50/35)", base_evs, "pair_fly", "sc_rs", w2_hi, 2),
        ("FOCUS_2POS_MAX_FLY", "⚡ [凯利极限压测] 卖7追龙+RS排序+2仓(80/55/35)", base_evs, "s7_fly", "sc_rs", w2_max, 2),
        ("TRIO_2POS_HI_FLY", "💎 [对照] 纯黄金三核·卖7追龙+2仓(70/50)", trio_evs, "s7_fly", "sc_rs", w2_hi, 2),
    ]

    portfolios = []
    for key, label, ev_sub, ex_m, rk_f, wm, mp in specs:
        pure = simulate_portfolio_v186(ev_sub, trade_cal, ex_m, rk_f, wm, mp, with_repo=False)
        w_repo = simulate_portfolio_v186(ev_sub, trade_cal, ex_m, rk_f, wm, mp, with_repo=True)
        portfolios.append({"key": key, "label": label, "pure": pure, "with_repo": w_repo})

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V18.6_PROFIT_AMPLIFIER_6Y",
            "fee_slip_pct": fee_slip_pct,
            "survivor_haircut_pct": SURVIVOR_HAIRCUT_PCT,
            "repo_annual_pct": REPO_ANNUAL_PCT,
            "shards_loaded": len(files),
            "shard_total": shard_total,
            "total_universe": total_universe,
            "stocks_audited": stocks_audited,
            "avg_bars": int(sum(bars_vals) / max(len(bars_vals), 1)) if bars_vals else 0,
            "breadth_days": len(trade_cal),
            "trade_date": trade_date,
            "generated_at": now_bj,
        },
        "exit_by_engine": exit_by_engine,
        "portfolios": portfolios,
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ V18.6 收益放大器报告生成完毕（底座事件 {len(base_evs)} 条）", flush=True)


if __name__ == "__main__":
    main()