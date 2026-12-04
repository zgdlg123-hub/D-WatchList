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
REPO_ANNUAL_PCT = 1.80

ENG_CN = {
    "LOW_QI": "👑 SS级·低位启动",
    "TU_6L": "🚀 S级·6灯强突",
    "DI_TO_QI": "🔥 S级·底部接力",
    "XI_4L": "💧 A级·4灯缩量吸",
}
ENG_ORDER = ["LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L"]


def build_historical_breadth(breadth_sum: dict):
    """严格因果重建每日全主板广度 + 冰点后首日暴力修复状态"""
    dates = sorted(breadth_sum.keys())
    daily = {}
    up_hist = []
    freeze_hist = []
    for idx, d in enumerate(dates):
        tot, up, zt, dt = breadth_sum[d]
        up_ratio = round(up / tot * 100.0, 1) if tot > 0 else 50.0
        up_hist.append(up_ratio)
        ma3 = round(sum(up_hist[-3:]) / len(up_hist[-3:]), 1)
        is_freeze = (tot >= 300) and (up_ratio < 28.0 or (up_ratio < 45.0 and dt >= 15))
        is_deep_freeze = (tot >= 300) and (up_ratio < 28.0 or (up_ratio < 40.0 and dt >= 15))
        is_diverge = (not is_freeze) and (tot >= 300) and (up_ratio < 45.0)
        green_full = (not is_freeze) and (not is_diverge) and (up_ratio >= 45.0) and (ma3 >= 45.0)

        prev1_up = up_hist[idx - 1] if idx >= 1 else 50.0
        prev2_df = any(freeze_hist[max(0, idx - 2):idx]) if idx >= 1 else False
        prev3_df = any(freeze_hist[max(0, idx - 3):idx]) if idx >= 1 else False

        ice_rebound_hard = (not green_full) and prev2_df and (prev1_up < 45.0) and (up_ratio >= 65.0) and (dt <= 10)
        ice_rebound_soft = (not green_full) and prev3_df and (prev1_up < 45.0) and (up_ratio >= 58.0) and (dt <= 12)

        freeze_hist.append(is_deep_freeze)
        daily[d] = {
            "tot": tot, "up_ratio": up_ratio, "ma3": ma3, "zt": zt, "dt": dt,
            "is_freeze": is_freeze, "green_full": green_full,
            "ice_rebound_hard": ice_rebound_hard,
            "ice_rebound_soft": ice_rebound_soft,
        }
    return daily


def _is_friday(d_str: str) -> bool:
    try:
        return datetime.date.fromisoformat(d_str[:10]).weekday() == 4
    except Exception:
        return False


def _pick_exit(ev: dict, exit_mode: str):
    ex = ev["exits"]
    if exit_mode in ex:
        return ex[exit_mode]
    if exit_mode == "pair_t5":
        return ex["s7_t5"] if ev["eng"] in ("LOW_QI", "DI_TO_QI") else ex["s10_t5"]
    return ex["s7_t5"]


def calc_signal_metrics(evs: list, exit_mode: str = "s7_t5"):
    n = len(evs)
    if n == 0:
        return {
            "n": 0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "avg_hd": 0.0, "eff_day": 0.0,
            "t1_hi": 0.0, "t1_hit3": 0.0, "h1_wr": 0.0, "h1_avg": 0.0, "h2_wr": 0.0, "h2_avg": 0.0,
            "stress": 0.0,
        }
    rets, hds, t1_his = [], [], []
    h1_rets, h2_rets = [], []
    for e in evs:
        ret, _, hd = _pick_exit(e, exit_mode)
        rf = float(ret)
        rets.append(rf)
        hds.append(int(hd))
        t1_his.append(float(e.get("t1_hi") or 0.0))
        if str(e.get("sd") or "") <= "2023-12-31":
            h1_rets.append(rf)
        else:
            h2_rets.append(rf)

    w = sum(1 for x in rets if x > 0)
    wp = sum(x for x in rets if x > 0)
    lp = sum(abs(x) for x in rets if x <= 0)
    avg = sum(rets) / n
    avg_hd = sum(hds) / n
    t1_hit3 = sum(1 for x in t1_his if x >= 3.0) / n * 100.0

    def _sub(arr):
        if not arr:
            return 0.0, 0.0
        return round(sum(1 for x in arr if x > 0) / len(arr) * 100.0, 1), round(sum(arr) / len(arr), 2)

    h1_wr, h1_avg = _sub(h1_rets)
    h2_wr, h2_avg = _sub(h2_rets)

    return {
        "n": n,
        "wr": round(w / n * 100.0, 1),
        "avg": round(avg, 2),
        "pf": round(wp / max(lp, 0.01), 2),
        "avg_hd": round(avg_hd, 2),
        "eff_day": round(avg / max(avg_hd, 0.5), 2),
        "t1_hi": round(sum(t1_his) / n, 2),
        "t1_hit3": round(t1_hit3, 1),
        "h1_wr": h1_wr, "h1_avg": h1_avg,
        "h2_wr": h2_wr, "h2_avg": h2_avg,
        "stress": round(avg - SURVIVOR_HAIRCUT_PCT, 2),
    }


def simulate_portfolio_v191(
    evs: list,
    trade_calendar: list,
    exit_mode: str = "s7_t5",
    rank_field: str = "sc_base",
    weight_map=None,
    max_pos: int = 3,
    init_cap: float = 100000.0,
    with_repo: bool = False,
    ice_weight: float = 0.20,
):
    if weight_map is None:
        weight_map = {"SS": 0.50, "S": 0.35, "A": 0.20}

    by_entry = defaultdict(list)
    for e in evs:
        ret, xd, hd = _pick_exit(e, exit_mode)
        by_entry[e["ed"]].append((
            float(e.get(rank_field, e["sc_base"])),
            e["c"], xd, float(ret), e["tier"], int(hd), bool(e.get("_is_ice", False))
        ))

    cal = sorted(d for d in trade_calendar if d >= "2021-01-01")
    if not cal:
        return {
            "executed": 0, "final_equity": init_cap, "total_ret_pct": 0.0,
            "cagr_pct": 0.0, "max_dd_pct": 0.0, "calmar": 0.0,
            "win_rate": 0.0, "avg_hd": 0.0, "max_consec_loss": 0, "idle_pct": 100.0, "yearly_ret": {},
        }

    daily_repo_rate = (REPO_ANNUAL_PCT / 100.0) / 245.0 if with_repo else 0.0
    cash = init_cap
    open_pos = []
    peak_eq = init_cap
    max_dd = 0.0
    consec_loss = max_consec_loss = 0
    exec_cnt = exec_wins = hd_sum = 0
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
                hd_sum += pos["hd"]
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
        for sc, code, xd, ret, tier, hd, is_ice in cands:
            if len(open_pos) >= max_pos:
                break
            if code in held:
                continue
            base_w = ice_weight if is_ice else float(weight_map.get(tier, 0.30))
            w = base_w * mult
            alloc = min(cash, cur_eq * w)
            if alloc < cur_eq * 0.08:
                continue
            cash -= alloc
            open_pos.append({"code": code, "exit_d": xd, "alloc": alloc, "ret": ret, "hd": hd})
            held.add(code)

        cur_eq_after = cash + sum(p["alloc"] for p in open_pos)
        cash_ratio_sum += (cash / cur_eq_after) if cur_eq_after > 0 else 1.0
        yr_end_eq[yr] = cur_eq_after

    for pos in open_pos:
        cash += pos["alloc"] * (1.0 + pos["ret"] / 100.0)
        exec_cnt += 1
        hd_sum += pos["hd"]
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
        "avg_hd": round(hd_sum / exec_cnt, 2) if exec_cnt > 0 else 0.0,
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


def _render_metric_rows(items):
    esc = html.escape
    out = []
    for lbl, m, hl in items:
        out.append(
            f"<tr class='{'row-pass' if hl else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(lbl)}</td>"
            f"<td>{m['n']}</td>"
            f"<td>{fmt_wr(m['wr'])}</td>"
            f"<td>{fmt_pct(m['avg'])} <span class='sub'>PF {m['pf']}</span></td>"
            f"<td>{m['avg_hd']:.2f}天 <span class='sub'>日效{m['eff_day']:+.2f}%</span></td>"
            f"<td>+{m['t1_hi']:.2f}% <span class='sub'>冲3%率{m['t1_hit3']:.0f}%</span></td>"
            f"<td>{fmt_wr(m['h1_wr'])} / {fmt_pct(m['h1_avg'])}</td>"
            f"<td>{fmt_wr(m['h2_wr'])} / {fmt_pct(m['h2_avg'])}</td>"
            f"</tr>"
        )
    return "".join(out)


def render_html(summary):
    esc = html.escape
    meta = summary["meta"]

    p_rows = []
    for item in summary["portfolios"]:
        p = item["pure"]
        pr = item["with_repo"]
        yr_str = " ".join(f"{y[2:]}:{v:+.0f}%" for y, v in sorted(p["yearly_ret"].items()))
        all_pos = all(v > 0 for v in p["yearly_ret"].values()) and len(p["yearly_ret"]) >= 6
        p_rows.append(
            f"<tr class='{'row-pass' if all_pos else ''}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(item['label'])}</td>"
            f"<td>{p['executed']} <span class='sub'>均{p['avg_hd']:.1f}天</span></td>"
            f"<td>{fmt_wr(p['win_rate'])}</td>"
            f"<td><b>¥{int(p['final_equity']):,}</b> <span class='sub'>({p['cagr_pct']:+.1f}%/年)</span></td>"
            f"<td><b class='dn'>-{p['max_dd_pct']:.1f}%</b> <span class='sub'>卡玛{p['calmar']}</span></td>"
            f"<td><b>¥{int(pr['final_equity']):,}</b> <span class='sub'>({pr['cagr_pct']:+.1f}%/年)</span></td>"
            f"<td style='text-align:left;'><span class='sub'>{esc(yr_str)}</span></td>"
            f"</tr>"
        )

    dim1_html = _render_metric_rows([(x["label"], x["m"], x.get("hl", False)) for x in summary["dim1_gene"]])
    dim2_html = _render_metric_rows([(x["label"], x["m"], x.get("hl", False)) for x in summary["dim2_sector"]])
    dim3_html = _render_metric_rows([(x["label"], x["m"], x.get("hl", False)) for x in summary["dim3_exits"]])
    dim4_html = _render_metric_rows([(x["label"], x["m"], x.get("hl", False)) for x in summary["dim4_ice"]])

    th_std = (
        "<thead><tr><th style='text-align:left;'>测试组别</th><th>样本</th><th>胜率</th>"
        "<th>单笔均盈 / 盈亏比</th><th>均持天 / 日效率</th><th>次日最高冲高 / 冲3%率</th>"
        "<th>前半场(21~23)</th><th>后半场(24~26)</th></tr></thead>"
    )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>⚡ V19.1 超短四维优化实验室报告（20人委员会 · 真6年）</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1280px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.8px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }}
    .sec {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 12px; }}
    .sec h2 {{ font-size: 14.5px; margin: 0 0 8px 0; color: #38bdf8; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 780px; font-size: 12px; }}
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
        <h1>⚡ V19.1 超短四维优化专项实验室（真6年 2021~2026）</h1>
        <div class="meta">全主板：<b>{meta['stocks_audited']}</b> 股 ｜ 行业覆盖：<b>{meta['ind_cover_pct']}%</b> ｜ 摩擦：<b>{meta['fee_slip_pct']}%</b> ｜ 含双半场样本外验证 ｜ 生成：{esc(meta['generated_at'])}</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🧬 维度一：股性弹性基因过滤（有活跃基因 vs 呆滞织布机对照 · 卖7T+5）</h2>
      <div class="tbox"><table>{th_std}<tbody>{dim1_html}</tbody></table></div>
    </div>

    <div class="sec">
      <h2>🔥 维度二：板块梯队抱团助攻（有板块涨停/同业共振 vs 孤狼股 · 卖7T+5）</h2>
      <div class="tbox"><table>{th_std}<tbody>{dim2_html}</tbody></table></div>
    </div>

    <div class="sec">
      <h2>⏱️ 维度三：超短时间止损正面 PK（T+1速砍 / T+2浮亏换仓 / T+3快周转 vs 原版T+5）</h2>
      <div class="tbox"><table>{th_std}<tbody>{dim3_html}</tbody></table></div>
    </div>

    <div class="sec">
      <h2>❄️ 维度四：冰点后首日暴力修复独立验真（黄金先手大肉 vs 熊市诱多陷阱）</h2>
      <div class="tbox"><table>{th_std}<tbody>{dim4_html}</tbody></table></div>
    </div>

    <div class="sec">
      <h2>💰 10万本金 6 年真实账户并发复利赛马榜（绿底=纯策略6年全正）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">组合方案（3连亏自动半仓 · 0.30%严苛摩擦）</th><th>成交 / 均持天</th><th>胜率</th><th>纯策略期末(年化)</th><th>回撤 / 卡玛</th><th>含逆回购(年化)</th><th style="text-align:left;">纯策略6年逐年收益(21~26)</th></tr></thead>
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
    ind_br_sum = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    stocks_audited = total_universe = ind_mapped_total = 0
    shard_total = len(files)
    trade_date = ""
    fee_slip_pct = 0.30
    bars_vals = []

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        stocks_audited += int(d.get("shard_stocks", 0))
        ind_mapped_total += int(d.get("ind_mapped_stocks", 0))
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
        for dk, ind_dict in (d.get("daily_ind_breadth") or {}).items():
            for ind_nm, arr3 in ind_dict.items():
                ib = ind_br_sum[dk][ind_nm]
                for j in range(3):
                    ib[j] += int(arr3[j])

    daily_breadth = build_historical_breadth(breadth_sum)
    trade_cal = sorted(d for d in daily_breadth if d >= "2021-01-01")
    ind_cover_pct = round(ind_mapped_total / max(stocks_audited, 1) * 100.0, 1)

    day_ind_sig_cnt = defaultdict(int)
    for e in all_events:
        if e.get("ind"):
            day_ind_sig_cnt[(e["sd"], e["ind"])] += 1

    for e in all_events:
        ind_nm = e.get("ind") or ""
        sd = e["sd"]
        if ind_nm and sd in ind_br_sum and ind_nm in ind_br_sum[sd]:
            itot, iup, izt = ind_br_sum[sd][ind_nm]
            iup_r = round(iup / itot * 100.0, 1) if itot > 0 else 50.0
            isig = day_ind_sig_cnt.get((sd, ind_nm), 1)
        else:
            itot, iup_r, izt, isig = 0, 50.0, 0, 1
        e["ind_tot"] = itot
        e["ind_up_r"] = iup_r
        e["ind_zt"] = izt
        e["ind_sig"] = isig
        e["sec_hot"] = 1 if (izt >= 2 or (iup_r >= 60.0 and izt >= 1) or isig >= 2) else 0
        e["sec_lone"] = 1 if (itot >= 5 and izt == 0 and iup_r < 45.0 and isig == 1) else 0
        sec_bonus = (12.0 if izt >= 2 else (6.0 if izt == 1 else 0.0)) + (8.0 if isig >= 2 else 0.0) + ((iup_r - 50.0) * 0.15)
        e["sc_sector"] = round(float(e.get("sc_rs", e["sc_base"])) + sec_bonus, 1)
        e["sc_ultra"] = round(e["sc_sector"] + (10.0 if e.get("ag") else -8.0), 1)

    base_evs = [
        e for e in all_events
        if int(e.get("g3", 0)) == 1
        and (daily_breadth.get(e["sd"]) or {}).get("green_full", False)
        and (not _is_friday(e["ed"]))
    ]

    gene_on = [e for e in base_evs if int(e.get("ag", 0)) == 1]
    gene_soft = [e for e in base_evs if int(e.get("ags", 0)) == 1]
    gene_zt20 = [e for e in base_evs if int(e.get("zt20", 0)) == 1]
    gene_dull = [e for e in base_evs if int(e.get("ag", 0)) == 0]
    dim1_gene = [
        {"key": "base", "label": "⚪ [原版基准] V19.0四核全量（不限股性）", "m": calc_signal_metrics(base_evs, "s7_t5"), "hl": False},
        {"key": "ag", "label": "🧬 [核心基因] 近60日有涨停或≥7%大阳", "m": calc_signal_metrics(gene_on, "s7_t5"), "hl": True},
        {"key": "ags", "label": "🧬 [温和基因] 近60日有涨停或≥2次5%阳", "m": calc_signal_metrics(gene_soft, "s7_t5"), "hl": False},
        {"key": "zt20", "label": "⚡ [极强股性] 近20日内刚出过涨停", "m": calc_signal_metrics(gene_zt20, "s7_t5"), "hl": False},
        {"key": "dull", "label": "🐢 [反向对照] 呆滞织布机（近60日无大阳/涨停）", "m": calc_signal_metrics(gene_dull, "s7_t5"), "hl": False},
    ]

    sec_hot_evs = [e for e in base_evs if int(e.get("sec_hot", 0)) == 1]
    sec_zt2_evs = [e for e in base_evs if int(e.get("ind_zt", 0)) >= 2]
    sec_res_evs = [e for e in base_evs if int(e.get("ind_sig", 1)) >= 2]
    sec_no_lone = [e for e in base_evs if int(e.get("sec_lone", 0)) == 0]
    sec_lone_evs = [e for e in base_evs if int(e.get("sec_lone", 0)) == 1]
    dim2_sector = [
        {"key": "base", "label": "⚪ [原版基准] V19.0四核全量（不限板块）", "m": calc_signal_metrics(base_evs, "s7_t5"), "hl": False},
        {"key": "hot", "label": "🔥 [板块助攻] 行业涨停≥2 或 涨率≥60%+涨停 或 同业共振", "m": calc_signal_metrics(sec_hot_evs, "s7_t5"), "hl": True},
        {"key": "zt2", "label": "👑 [强梯队] 所在行业当日≥2家涨停", "m": calc_signal_metrics(sec_zt2_evs, "s7_t5"), "hl": False},
        {"key": "res", "label": "🤝 [同业共振] 同日同行业≥2只同出四核信号", "m": calc_signal_metrics(sec_res_evs, "s7_t5"), "hl": False},
        {"key": "nolone", "label": "🛡️ [仅踢孤狼] 剔除行业0涨停且上涨率<45%的孤狼", "m": calc_signal_metrics(sec_no_lone, "s7_t5"), "hl": True},
        {"key": "lone", "label": "🐺 [反向对照] 纯孤狼股（行业0涨停且弱势）", "m": calc_signal_metrics(sec_lone_evs, "s7_t5"), "hl": False},
    ]

    dim3_exits = [
        {"key": "s7_t5", "label": "⚪ [原版基准] 卖7·对称T+5（-4.5%损/+3%卖半/T+5清）", "m": calc_signal_metrics(base_evs, "s7_t5"), "hl": True},
        {"key": "s10_t5", "label": "🎯 [原版对照] 卖10·对称T+5（+2.5%保本/+6%锁+5%）", "m": calc_signal_metrics(base_evs, "s10_t5"), "hl": False},
        {"key": "u_t1_cut", "label": "⚡ [超短A] T+1破位速砍（跌超-2%且在均价下尾盘砍）", "m": calc_signal_metrics(base_evs, "u_t1_cut"), "hl": False},
        {"key": "u_t2_loss", "label": "⏱️ [超短B] T+2浮亏换仓（T+2未卖半且浮亏直接清）", "m": calc_signal_metrics(base_evs, "u_t2_loss"), "hl": True},
        {"key": "u_t2_flat", "label": "🏃 [超短C] T+2不及+1%换仓（T+2未卖半且<+1%直接清）", "m": calc_signal_metrics(base_evs, "u_t2_flat"), "hl": False},
        {"key": "u_t3_cap", "label": "🚀 [超短D] T+3强制快周转（最晚第3天尾盘强清）", "m": calc_signal_metrics(base_evs, "u_t3_cap"), "hl": False},
    ]

    ice_hard_g3 = [
        dict(e, _is_ice=True) for e in all_events
        if int(e.get("g3", 0)) == 1
        and (daily_breadth.get(e["sd"]) or {}).get("ice_rebound_hard", False)
        and (not _is_friday(e["ed"]))
    ]
    ice_hard_all = [
        dict(e, _is_ice=True) for e in all_events
        if (daily_breadth.get(e["sd"]) or {}).get("ice_rebound_hard", False)
        and (not _is_friday(e["ed"]))
    ]
    ice_soft_all = [
        dict(e, _is_ice=True) for e in all_events
        if (daily_breadth.get(e["sd"]) or {}).get("ice_rebound_soft", False)
        and (not _is_friday(e["ed"]))
    ]
    ice_hard_bear = [
        dict(e, _is_ice=True) for e in all_events
        if int(e.get("g3", 0)) == 0
        and (daily_breadth.get(e["sd"]) or {}).get("ice_rebound_hard", False)
        and (not _is_friday(e["ed"]))
    ]
    dim4_ice = [
        {"key": "base", "label": "⚪ [原版基准] 现行满血绿灯+G3季线", "m": calc_signal_metrics(base_evs, "s7_t5"), "hl": False},
        {"key": "ice_hard_g3", "label": "❄️ [冰点修复·严] 站稳G3 + 冰点后首日涨比≥65%", "m": calc_signal_metrics(ice_hard_g3, "s7_t5"), "hl": True},
        {"key": "ice_hard_all", "label": "🧊 [冰点修复·全] 不限G3 · 冰点后首日涨比≥65%", "m": calc_signal_metrics(ice_hard_all, "s7_t5"), "hl": False},
        {"key": "ice_soft_all", "label": "🌡️ [冰点修复·宽] 不限G3 · 冰点后首日涨比≥58%", "m": calc_signal_metrics(ice_soft_all, "s7_t5"), "hl": False},
        {"key": "ice_bear", "label": "🐻 [纯熊市抄底] 破G3均线时的冰点首日反抽", "m": calc_signal_metrics(ice_hard_bear, "s7_t5"), "hl": False},
    ]

    w3_std = {"SS": 0.50, "S": 0.35, "A": 0.20}
    w2_agg = {"SS": 0.60, "S": 0.45, "A": 0.30}

    combo_gene_nolone = [e for e in base_evs if int(e.get("ag", 0)) == 1 and int(e.get("sec_lone", 0)) == 0]
    combo_plus_ice_g3 = base_evs + ice_hard_g3
    combo_plus_ice_all = base_evs + ice_hard_all
    combo_ultra_full = combo_gene_nolone + [e for e in ice_hard_g3 if int(e.get("ag", 0)) == 1]

    specs = [
        ("BASE_V19_3POS", "⚪ [原版稳健基准] V19.0四核·卖7T5·3仓(50/35/20)", base_evs, "s7_t5", "sc_base", w3_std, 3),
        ("BASE_V19_2POS", "⚪ [原版激进基准] V19.0四核·卖7T5·2仓(60/45/30)", base_evs, "s7_t5", "sc_rs", w2_agg, 2),
        ("D1_GENE_3POS", "🧬 [维度1] 仅做活跃股性基因·卖7T5·3仓", gene_on, "s7_t5", "sc_base", w3_std, 3),
        ("D1_GENE_2POS", "🧬 [维度1] 仅做活跃股性基因·卖7T5·2仓", gene_on, "s7_t5", "sc_rs", w2_agg, 2),
        ("D2_SEC_RANK_3POS", "🔥 [维度2] 全量 + 板块梯队优先排仓·卖7T5·3仓", base_evs, "s7_t5", "sc_sector", w3_std, 3),
        ("D2_SEC_NOLONE_3POS", "🛡️ [维度2] 踢孤狼 + 板块梯队排仓·卖7T5·3仓", sec_no_lone, "s7_t5", "sc_sector", w3_std, 3),
        ("D2_SEC_HOT_3POS", "👑 [维度2] 仅做板块强助攻票·卖7T5·3仓", sec_hot_evs, "s7_t5", "sc_sector", w3_std, 3),
        ("D3_T1_CUT_3POS", "⚡ [维度3] 超短T+1破位速砍·3仓", base_evs, "u_t1_cut", "sc_base", w3_std, 3),
        ("D3_T2_LOSS_3POS", "⏱️ [维度3] 超短T+2浮亏换仓·3仓", base_evs, "u_t2_loss", "sc_base", w3_std, 3),
        ("D3_T2_FLAT_3POS", "🏃 [维度3] 超短T+2不及+1%换仓·3仓", base_evs, "u_t2_flat", "sc_base", w3_std, 3),
        ("D3_T3_CAP_3POS", "🚀 [维度3] 超短T+3强制快周转·3仓", base_evs, "u_t3_cap", "sc_base", w3_std, 3),
        ("D4_ICE_G3_3POS", "❄️ [维度4] 基准 + 冰点首日修复(站G3·轻仓20%)·3仓", combo_plus_ice_g3, "s7_t5", "sc_base", w3_std, 3),
        ("D4_ICE_ALL_3POS", "🧊 [维度4] 基准 + 冰点首日修复(不限G3·轻仓20%)·3仓", combo_plus_ice_all, "s7_t5", "sc_base", w3_std, 3),
        ("COMBO_ULTRA_3POS", "🏆 [超短组合拳A] 股性+踢孤狼+板块排仓+T+2浮亏换·3仓", combo_gene_nolone, "u_t2_loss", "sc_ultra", w3_std, 3),
        ("COMBO_ULTRA_2POS", "🔥 [超短组合拳B] 股性+踢孤狼+板块排仓+卖7T5·2仓", combo_gene_nolone, "s7_t5", "sc_ultra", w2_agg, 2),
        ("COMBO_ULTRA_ICE_3POS", "💎 [全维超短版] 股性+踢孤狼+冰点试错+T+2换仓·3仓", combo_ultra_full, "u_t2_loss", "sc_ultra", w3_std, 3),
    ]

    portfolios = []
    for key, label, ev_sub, ex_m, rk_f, wm, mp in specs:
        pure = simulate_portfolio_v191(ev_sub, trade_cal, ex_m, rk_f, wm, mp, with_repo=False)
        w_repo = simulate_portfolio_v191(ev_sub, trade_cal, ex_m, rk_f, wm, mp, with_repo=True)
        portfolios.append({"key": key, "label": label, "pure": pure, "with_repo": w_repo})

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V19.1_ULTRASHORT_LAB_6Y",
            "fee_slip_pct": fee_slip_pct,
            "survivor_haircut_pct": SURVIVOR_HAIRCUT_PCT,
            "repo_annual_pct": REPO_ANNUAL_PCT,
            "shards_loaded": len(files),
            "shard_total": shard_total,
            "total_universe": total_universe,
            "stocks_audited": stocks_audited,
            "ind_mapped_total": ind_mapped_total,
            "ind_cover_pct": ind_cover_pct,
            "avg_bars": int(sum(bars_vals) / max(len(bars_vals), 1)) if bars_vals else 0,
            "breadth_days": len(trade_cal),
            "trade_date": trade_date,
            "generated_at": now_bj,
        },
        "dim1_gene": dim1_gene,
        "dim2_sector": dim2_sector,
        "dim3_exits": dim3_exits,
        "dim4_ice": dim4_ice,
        "portfolios": portfolios,
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ V19.1 超短四维实验室报告生成完毕（底座事件 {len(base_evs)} 条 | 冰点修复事件 {len(ice_hard_all)} 条）", flush=True)


if __name__ == "__main__":
    main()