import datetime
import glob
import html
import json
import os
from collections import defaultdict

SHARD_DIR = "bt_wide_shards"
SUMMARY_JSON_OUT = "docs/backtest_wide_summary.json"
HTML_OUT = "docs/backtest_wide.html"

STRAT_META = [
    ("QUAD_G1_DUAL20", "⚪ [基准] 四核 + G1双20线上"),
    ("QUAD_G2_SLOPE", "🧭 [防死猫跳] 四核 + G2双20线向上"),
    ("QUAD_G3_ANY60", "🛡️ [季线体制] 四核 + G3双20线+任一站60线"),
    ("QUAD_G4_DUAL60", "👑 [强牛体制] 四核 + G4双20线+双站60线"),
    ("QUAD_G5_VOL", "📊 [量能体制] 四核 + G5双20线+大盘放量"),
    ("QUAD_G1_FLAT60", "🌙 [平底共振] 四核 + G1 + 个股60线走平向上"),
    ("QUAD_G3_FLAT60", "🏆 [双盾终极] 四核 + G3季线 + 个股60线走平向上"),
    ("LOWQI_G1_DUAL20", "👑 低灯启 + G1双20线上"),
    ("LOWQI_G2_SLOPE", "👑 低灯启 + G2双20线向上"),
    ("LOWQI_G3_ANY60", "👑 低灯启 + G3任一站60线"),
    ("LOWQI_G4_DUAL60", "👑 低灯启 + G4双站60线"),
    ("LOWQI_G1_FLAT60", "👑 低灯启 + G1 + 个股60线走平"),
    ("DIQI_G3_ANY60", "🔥 底→启 + G3季线"),
    ("XI4L_G3_ANY60", "💧 4灯2图吸 + G3季线"),
    ("TU6L_G3_ANY60", "🚀 6灯强突 + G3季线"),
    ("ARC_G1_DUAL20", "🌙 圆弧底启动 + G1双20线"),
    ("ARC_G3_ANY60", "🌙 圆弧底启动 + G3季线"),
]
STRAT_CN = dict(STRAT_META)
STRAT_ORDER = [k for k, _ in STRAT_META]

ENTRY_CN = {
    "M_DIP15": "T+1回踩-1.5% (现行基准)",
    "M_DIP05": "T+1浅绿-0.5% (防踏空)",
    "M_OPEN_GRN": "T+1绿开(-2.5~0%)即买",
    "M_TAIL_T0": "T0尾盘收盘买 (T+1起可卖)",
}


def make_empty():
    return {
        "signals": 0,
        "filled": 0,
        "s7_wins": 0,
        "s7_sum": 0.0,
        "s7_win_sum": 0.0,
        "s7_loss_sum": 0.0,
        "s10_wins": 0,
        "s10_sum": 0.0,
        "s10_win_sum": 0.0,
        "s10_loss_sum": 0.0,
    }


def merge_bucket(dst, src):
    for fld in ("signals", "filled", "s7_wins", "s10_wins"):
        dst[fld] += int(src.get(fld, 0))
    for fld in ("s7_sum", "s7_win_sum", "s7_loss_sum", "s10_sum", "s10_win_sum", "s10_loss_sum"):
        dst[fld] += float(src.get(fld, 0.0))


def calc_metrics(b, extra_risk=None):
    sig = int(b["signals"])
    fil = int(b["filled"])
    fill_rate = round(fil / sig * 100.0, 1) if sig > 0 else 0.0
    s7_wr = round(b["s7_wins"] / fil * 100.0, 1) if fil > 0 else 0.0
    s7_avg = round(b["s7_sum"] / fil, 2) if fil > 0 else 0.0
    s7_pf = round(b["s7_win_sum"] / max(b["s7_loss_sum"], 0.01), 2) if fil > 0 else 0.0
    s10_wr = round(b["s10_wins"] / fil * 100.0, 1) if fil > 0 else 0.0
    s10_avg = round(b["s10_sum"] / fil, 2) if fil > 0 else 0.0
    s10_pf = round(b["s10_win_sum"] / max(b["s10_loss_sum"], 0.01), 2) if fil > 0 else 0.0
    out = {
        "signals": sig,
        "filled": fil,
        "fill_rate": fill_rate,
        "s7_wr": s7_wr,
        "s7_avg": s7_avg,
        "s7_pf": s7_pf,
        "s7_sum": round(b["s7_sum"], 1),
        "s10_wr": s10_wr,
        "s10_avg": s10_avg,
        "s10_pf": s10_pf,
        "s10_sum": round(b["s10_sum"], 1),
    }
    if extra_risk:
        out.update(extra_risk)
    return out


def calc_trade_risk(trades_list):
    if not trades_list:
        return {"trade_days": 0, "max_loss_streak_s7": 0, "worst_day_s7": 0.0}
    by_day = defaultdict(list)
    for d_str, s7, _ in trades_list:
        by_day[d_str].append(float(s7))
    days_sorted = sorted(by_day.keys())
    cur = mx = 0
    worst = 0.0
    for d in days_sorted:
        avg_d = sum(by_day[d]) / len(by_day[d])
        worst = min(worst, avg_d)
        if avg_d <= 0:
            cur += 1
            mx = max(mx, cur)
        else:
            cur = 0
    return {"trade_days": len(days_sorted), "max_loss_streak_s7": mx, "worst_day_s7": round(worst, 2)}


def fmt_pct(v):
    cls = "up" if v > 0 else ("dn" if v < 0 else "")
    return f'<span class="{cls}">{v:+.2f}%</span>'


def fmt_wr(v):
    cls = "wr-hi" if v >= 68.0 else ("wr-mid" if v >= 58.0 else "wr-lo")
    return f'<span class="{cls}">{v:.1f}%</span>'


def render_html(summary):
    esc = html.escape
    meta = summary["meta"]
    dims = summary["dimensions"]

    # 1) 宏观体制与策略总榜
    board_rows = []
    for sk in STRAT_ORDER:
        if sk not in dims["STRAT"]:
            continue
        m = dims["STRAT"][sk]
        hm = dims["HALF"].get(sk, {})
        h1 = hm.get("前3年(21-23熊震)")
        h2 = hm.get("后3年(24-26轮动)")
        h1_txt = f"{h1['s7_wr']:.0f}%/{h1['s7_avg']:+.2f}%({h1['filled']})" if (h1 and h1["filled"] > 0) else "-"
        h2_txt = f"{h2['s7_wr']:.0f}%/{h2['s7_avg']:+.2f}%({h2['filled']})" if (h2 and h2["filled"] > 0) else "-"
        dual_pass = bool(h1 and h2 and h1["filled"] >= 8 and h2["filled"] >= 8 and h1["s7_avg"] > 0 and h2["s7_avg"] > 0)
        row_cls = "row-pass" if dual_pass else ""
        board_rows.append(
            f"<tr class='{row_cls}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(STRAT_CN.get(sk, sk))}</td>"
            f"<td>{m['filled']} <span class='sub'>({m['fill_rate']}%)</span></td>"
            f"<td>{fmt_wr(m['s7_wr'])}</td>"
            f"<td>{fmt_pct(m['s7_avg'])} <span class='sub'>PF {m['s7_pf']}</span></td>"
            f"<td>{fmt_wr(m['s10_wr'])} / {fmt_pct(m['s10_avg'])}</td>"
            f"<td><span class='sub'>{h1_txt}</span></td>"
            f"<td><span class='sub'>{h2_txt}</span></td>"
            f"<td>{m.get('max_loss_streak_s7', '-')}连亏</td>"
            f"</tr>"
        )

    # 2) 4种买法正面PK表
    entry_rows = []
    for grp_key, grp_lbl in (("QUAD_G3", "四核+G3季线"), ("LOWQI_G1", "低灯启+G1双20线")):
        emap = dims["ENTRY"].get(grp_key, {})
        ehmap = dims["ENTRY_H"].get(grp_key, {})
        for mk in ("M_DIP15", "M_DIP05", "M_OPEN_GRN", "M_TAIL_T0"):
            if mk not in emap:
                continue
            m = emap[mk]
            h1 = (ehmap.get(mk) or {}).get("前3年(21-23熊震)")
            h2 = (ehmap.get(mk) or {}).get("后3年(24-26轮动)")
            h1_t = f"{h1['s7_wr']:.0f}%/{h1['s7_avg']:+.2f}%({h1['filled']})" if (h1 and h1["filled"] > 0) else "-"
            h2_t = f"{h2['s7_wr']:.0f}%/{h2['s7_avg']:+.2f}%({h2['filled']})" if (h2 and h2["filled"] > 0) else "-"
            entry_rows.append(
                f"<tr><td style='text-align:left;'><b>{esc(grp_lbl)}</b> · {esc(ENTRY_CN.get(mk, mk))}</td>"
                f"<td>{m['filled']} ({m['fill_rate']}%)</td>"
                f"<td>{fmt_wr(m['s7_wr'])}</td><td>{fmt_pct(m['s7_avg'])} (PF {m['s7_pf']})</td>"
                f"<td>{fmt_wr(m['s10_wr'])} / {fmt_pct(m['s10_avg'])}</td>"
                f"<td><span class='sub'>{h1_t}</span></td><td><span class='sub'>{h2_t}</span></td></tr>"
            )

    # 3) 个股K线单因子归因切片表
    fac_sections = []
    for f_name, vmap in dims["FAC"].items():
        fhmap = dims["FAC_H"].get(f_name, {})
        frows = []
        for f_val, m in vmap.items():
            h1 = (fhmap.get(f_val) or {}).get("前3年(21-23熊震)")
            h2 = (fhmap.get(f_val) or {}).get("后3年(24-26轮动)")
            h1_t = f"{h1['s7_wr']:.0f}%/{h1['s7_avg']:+.2f}%({h1['filled']})" if (h1 and h1["filled"] > 0) else "-"
            h2_t = f"{h2['s7_wr']:.0f}%/{h2['s7_avg']:+.2f}%({h2['filled']})" if (h2 and h2["filled"] > 0) else "-"
            frows.append(
                f"<tr><td style='text-align:left;font-weight:700;'>{esc(f_val)}</td>"
                f"<td>{m['filled']} ({m['fill_rate']}%)</td>"
                f"<td>{fmt_wr(m['s7_wr'])}</td><td>{fmt_pct(m['s7_avg'])} (PF {m['s7_pf']})</td>"
                f"<td>{fmt_pct(m['s10_avg'])}</td>"
                f"<td><span class='sub'>{h1_t}</span></td><td><span class='sub'>{h2_t}</span></td></tr>"
            )
        fac_sections.append(
            f"<div class='sub-sec'><h4>🔎 因子：{esc(f_name)}</h4><div class='tbox'><table>"
            f"<thead><tr><th style='text-align:left;'>分组</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益</th><th>卖10均益</th><th>前3年(熊)</th><th>后3年(轮)</th></tr></thead>"
            f"<tbody>{''.join(frows)}</tbody></table></div></div>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🔬 V18.3 熊市防雷与胜率跃迁报告 (真6年 2021~2026)</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.8px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }}
    .sec {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 12px; }}
    .sec h2 {{ font-size: 14.5px; margin: 0 0 8px 0; color: #38bdf8; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 680px; font-size: 12px; }}
    th, td {{ padding: 7px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    tr.row-pass {{ background: rgba(22, 163, 74, 0.18); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; }}
    .up {{ color: #f87171; font-weight: 800; }}
    .dn {{ color: #4ade80; font-weight: 800; }}
    .wr-hi {{ color: #4ade80; font-weight: 900; }}
    .wr-mid {{ color: #facc15; font-weight: 700; }}
    .wr-lo {{ color: #f87171; font-weight: 700; }}
    .sub-sec {{ margin-bottom: 12px; }}
    .sub-sec h4 {{ margin: 0 0 6px 0; font-size: 12.8px; color: #facc15; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V18.3 熊市防雷与胜率跃迁报告 (真 6 年 2021~2026)</h1>
        <div class="meta">
          全主板非亏股：<b>{meta['stocks_audited']}</b> 只 ｜ 均K线 <b>{meta['avg_bars']}</b> 根 ｜ 摩擦：<b>{meta['fee_slip_pct']}%</b><br>
          绿底行 = 前3年(21-23熊震)与后3年(24-26轮动)<b>双半场全正且各≥8笔</b> ｜ 生成：{esc(meta['generated_at'])}
        </div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🏆 1. 宏观体制闸门 × 个股平底共振（破解 2022~2023 熊市死猫跳）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">体制 / 策略</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益 / PF</th><th>卖10胜率 / 均益</th><th>前3年(21-23熊)</th><th>后3年(24-26轮)</th><th>最大连亏</th></tr></thead>
          <tbody>{''.join(board_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>⚡ 2. 四种买法正面 PK（破解 -1.5% 逆向选择陷阱）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">策略 · 买法</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益 / PF</th><th>卖10胜率 / 均益</th><th>前3年(熊)</th><th>后3年(轮)</th></tr></thead>
          <tbody>{''.join(entry_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>🔬 3. 个股 K 线单因子归因切片（基于四核 + G1双20线 全样本）</h2>
      {''.join(fac_sections)}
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

    merged_raw = defaultdict(make_empty)
    merged_trades = defaultdict(list)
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
        for k, v in (d.get("stats") or {}).items():
            merge_bucket(merged_raw[k], v)
        for sk, arr in (d.get("trades") or {}).items():
            merged_trades[sk].extend(arr)

    dims = {
        "STRAT": {},
        "HALF": defaultdict(dict),
        "YEAR": defaultdict(dict),
        "ENTRY": defaultdict(dict),
        "ENTRY_H": defaultdict(lambda: defaultdict(dict)),
        "FAC": defaultdict(dict),
        "FAC_H": defaultdict(lambda: defaultdict(dict)),
    }

    for k, b in merged_raw.items():
        parts = k.split("|")
        tag = parts[0]
        if tag == "STRAT" and len(parts) == 2:
            sk = parts[1]
            dims["STRAT"][sk] = calc_metrics(b, extra_risk=calc_trade_risk(merged_trades.get(sk, [])))
        elif tag in ("HALF", "YEAR") and len(parts) == 3:
            dims[tag][parts[1]][parts[2]] = calc_metrics(b)
        elif tag == "ENTRY" and len(parts) == 3:
            dims["ENTRY"][parts[1]][parts[2]] = calc_metrics(b)
        elif tag == "ENTRY_H" and len(parts) == 4:
            dims["ENTRY_H"][parts[1]][parts[2]][parts[3]] = calc_metrics(b)
        elif tag == "FAC" and len(parts) == 3:
            dims["FAC"][parts[1]][parts[2]] = calc_metrics(b)
        elif tag == "FAC_H" and len(parts) == 4:
            dims["FAC_H"][parts[1]][parts[2]][parts[3]] = calc_metrics(b)

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V18.3_REGIME_FACTOR_6Y",
            "fee_slip_pct": fee_slip_pct,
            "shards_loaded": len(files),
            "shard_total": shard_total,
            "total_universe": total_universe,
            "stocks_audited": stocks_audited,
            "avg_bars": int(sum(bars_vals) / max(len(bars_vals), 1)) if bars_vals else 0,
            "trade_date": trade_date,
            "generated_at": now_bj,
        },
        "dimensions": {
            "STRAT": dims["STRAT"],
            "HALF": dict(dims["HALF"]),
            "YEAR": dict(dims["YEAR"]),
            "ENTRY": dict(dims["ENTRY"]),
            "ENTRY_H": {k: dict(v) for k, v in dims["ENTRY_H"].items()},
            "FAC": dict(dims["FAC"]),
            "FAC_H": {k: dict(v) for k, v in dims["FAC_H"].items()},
        },
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ V18.3 熊市防雷与单因子报告生成完毕（{stocks_audited} 股 / 均{summary['meta']['avg_bars']}根）", flush=True)


if __name__ == "__main__":
    main()