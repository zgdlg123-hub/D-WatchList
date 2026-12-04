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
    ("BASE_LOW_QI", "⚪ [基准] V18.0 原版低灯启"),
    ("BASE_DI_TO_QI", "⚪ [基准] V18.0 原版底→启"),
    ("BASE_KW_TU", "⚪ [基准] V18.0 原版提纯突"),
    ("V181_LOW_QI_CORE", "👑 [V18.1] 精修低灯启 (双20线+1.1~2x+无压)"),
    ("V181_LOW_QI_3C", "👑 [V18.1] 3图满血低灯启 (狙击版)"),
    ("V181_LOW_QI_PAD", "🛡️ [V18.1] 厚安全垫低灯启 (低位+底峰+抗跌)"),
    ("V181_DI_TO_QI_CORE", "🔥 [V18.1] 精修底→启 (3~4灯+1.1~2x+双20线)"),
    ("V181_DI_TO_QI_2C", "🔥 [V18.1] 精修2图底→启 (低位验证)"),
    ("V181_LOW_XI_4L", "💧 [V18.1] 低灯吸·4灯2图 (双20线)"),
    ("V181_LOW_XI_34L", "💧 [V18.1] 扩展低灯吸·3~4灯 (新K线定义)"),
    ("V181_TU_STRONG", "🚀 [V18.1] 6灯强突 (挖2~3x坑+双20线)"),
    ("V181_TU_3C", "🚀 [V18.1] 3图6灯强突 (狙击版)"),
    ("V181_ARC_BOT", "🌙 [V18.1] 圆弧底/横盘低位启动 (新形态)"),
    ("ENV_CHECK_LOW_QI", "🧭 [对照] 精修低灯启·按大盘环境分拆"),
]
STRAT_CN = dict(STRAT_META)
STRAT_ORDER = [k for k, _ in STRAT_META]


def make_empty():
    return {
        "signals": 0,
        "filled": 0,
        "skip_open": 0,
        "miss_dip": 0,
        "s7_wins": 0,
        "s7_sum": 0.0,
        "s7_win_sum": 0.0,
        "s7_loss_sum": 0.0,
        "s10_wins": 0,
        "s10_sum": 0.0,
        "s10_win_sum": 0.0,
        "s10_loss_sum": 0.0,
        "deep_filled": 0,
        "deep_s7_wins": 0,
        "deep_s7_sum": 0.0,
    }


def merge_bucket(dst, src):
    for fld in ("signals", "filled", "skip_open", "miss_dip", "s7_wins", "s10_wins", "deep_filled", "deep_s7_wins"):
        dst[fld] += int(src.get(fld, 0))
    for fld in ("s7_sum", "s7_win_sum", "s7_loss_sum", "s10_sum", "s10_win_sum", "s10_loss_sum", "deep_s7_sum"):
        dst[fld] += float(src.get(fld, 0.0))


def calc_metrics(b, extra_risk=None):
    sig = int(b["signals"])
    fil = int(b["filled"])
    d_fil = int(b.get("deep_filled", 0))
    fill_rate = round(fil / sig * 100.0, 1) if sig > 0 else 0.0
    s7_wr = round(b["s7_wins"] / fil * 100.0, 1) if fil > 0 else 0.0
    s7_avg = round(b["s7_sum"] / fil, 2) if fil > 0 else 0.0
    s7_pf = round(b["s7_win_sum"] / max(b["s7_loss_sum"], 0.01), 2) if fil > 0 else 0.0
    s10_wr = round(b["s10_wins"] / fil * 100.0, 1) if fil > 0 else 0.0
    s10_avg = round(b["s10_sum"] / fil, 2) if fil > 0 else 0.0
    s10_pf = round(b["s10_win_sum"] / max(b["s10_loss_sum"], 0.01), 2) if fil > 0 else 0.0
    deep_wr = round(b.get("deep_s7_wins", 0) / d_fil * 100.0, 1) if d_fil > 0 else 0.0
    deep_avg = round(b.get("deep_s7_sum", 0.0) / d_fil, 2) if d_fil > 0 else 0.0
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
        "deep_filled": d_fil,
        "deep_s7_wr": deep_wr,
        "deep_s7_avg": deep_avg,
    }
    if extra_risk:
        out.update(extra_risk)
    return out


def calc_trade_risk(trades_list):
    """按交易日合并同日多股均值后计算真实连亏与日均收益风险"""
    if not trades_list:
        return {"trade_days": 0, "max_loss_streak_s7": 0, "worst_day_s7": 0.0}
    by_day = defaultdict(list)
    for d_str, s7, _ in trades_list:
        by_day[d_str].append(float(s7))
    days_sorted = sorted(by_day.keys())
    cur_streak = max_streak = 0
    worst = 0.0
    for d in days_sorted:
        avg_d = sum(by_day[d]) / len(by_day[d])
        if avg_d < worst:
            worst = avg_d
        if avg_d <= 0:
            cur_streak += 1
            if cur_streak > max_streak:
                max_streak = cur_streak
        else:
            cur_streak = 0
    return {
        "trade_days": len(days_sorted),
        "max_loss_streak_s7": max_streak,
        "worst_day_s7": round(worst, 2),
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
    dims = summary["dimensions"]

    # 1) 总赛马排行榜（不含 ENV_CHECK）
    board_rows = []
    for sk in STRAT_ORDER:
        if sk == "ENV_CHECK_LOW_QI" or sk not in dims["STRAT"]:
            continue
        m = dims["STRAT"][sk]
        h_map = dims["HALF"].get(sk, {})
        h1 = h_map.get("前3年(21-23)")
        h2 = h_map.get("后3年(24-26)")
        h1_txt = f"{h1['s7_wr']:.0f}% / {h1['s7_avg']:+.2f}%" if (h1 and h1["filled"] > 0) else "-"
        h2_txt = f"{h2['s7_wr']:.0f}% / {h2['s7_avg']:+.2f}%" if (h2 and h2["filled"] > 0) else "-"
        dual_pass = bool(h1 and h2 and h1["s7_avg"] > 0 and h2["s7_avg"] > 0 and m["filled"] >= 30)
        row_cls = "row-pass" if dual_pass else ("row-base" if sk.startswith("BASE_") else "")
        board_rows.append(
            f"<tr class='{row_cls}'>"
            f"<td style='text-align:left;font-weight:700;'>{esc(STRAT_CN.get(sk, sk))}</td>"
            f"<td>{m['filled']} <span class='sub'>({m['fill_rate']}%)</span></td>"
            f"<td>{fmt_wr(m['s7_wr'])}</td>"
            f"<td>{fmt_pct(m['s7_avg'])} <span class='sub'>PF {m['s7_pf']}</span></td>"
            f"<td>{fmt_wr(m['s10_wr'])} / {fmt_pct(m['s10_avg'])}</td>"
            f"<td>{fmt_wr(m['deep_s7_wr'])} / {fmt_pct(m['deep_s7_avg'])} <span class='sub'>({m['deep_filled']}笔)</span></td>"
            f"<td><span class='sub'>{h1_txt}</span></td>"
            f"<td><span class='sub'>{h2_txt}</span></td>"
            f"<td>{m.get('max_loss_streak_s7', '-')}连亏</td>"
            f"</tr>"
        )

    # 2) 大盘环境对照表（验证双20线 vs 单上证20线 vs 20线下）
    env_rows = []
    env_map = dims["MKT"].get("ENV_CHECK_LOW_QI", {})
    for lbl in ("双20线上", "仅上证20线上", "20线下"):
        if lbl in env_map:
            m = env_map[lbl]
            env_rows.append(
                f"<tr><td style='text-align:left;font-weight:700;'>{esc(lbl)}</td>"
                f"<td>{m['signals']}</td><td>{m['filled']} ({m['fill_rate']}%)</td>"
                f"<td>{fmt_wr(m['s7_wr'])}</td><td>{fmt_pct(m['s7_avg'])}</td>"
                f"<td>{fmt_wr(m['s10_wr'])}</td><td>{fmt_pct(m['s10_avg'])}</td></tr>"
            )

    # 3) 各候选策略分年明细折叠卡
    detail_cards = []
    for sk in STRAT_ORDER:
        if sk == "ENV_CHECK_LOW_QI" or sk not in dims["STRAT"]:
            continue
        m = dims["STRAT"][sk]
        ymap = dims["YEAR"].get(sk, {})
        y_rows = []
        for yr in sorted(ymap.keys()):
            ym = ymap[yr]
            y_rows.append(
                f"<tr><td><b>{esc(yr)}</b></td><td>{ym['signals']}</td><td>{ym['filled']}</td>"
                f"<td>{fmt_wr(ym['s7_wr'])}</td><td>{fmt_pct(ym['s7_avg'])}</td>"
                f"<td>{fmt_wr(ym['s10_wr'])}</td><td>{fmt_pct(ym['s10_avg'])}</td></tr>"
            )
        detail_cards.append(
            f"<details class='kw-fold' {'open' if sk in ('V181_LOW_QI_CORE', 'V181_LOW_QI_PAD', 'V181_ARC_BOT') else ''}>"
            f"<summary>{esc(STRAT_CN.get(sk, sk))} ｜ 成交 {m['filled']} 笔 · 卖7胜率 {m['s7_wr']}% · 均益 {m['s7_avg']:+.2f}% · 盈亏比 {m['s7_pf']}</summary>"
            f"<div class='fold-body'><div class='tbox'><table>"
            f"<thead><tr><th>年份</th><th>信号</th><th>成交</th><th>卖7胜率</th><th>卖7均益</th><th>卖10胜率</th><th>卖10均益</th></tr></thead>"
            f"<tbody>{''.join(y_rows)}</tbody></table></div></div></details>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🔬 V18.1 关键词定位赛马报告（5年全主板 · 双半场防过拟合）</title>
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
    table {{ width: 100%; border-collapse: collapse; min-width: 720px; font-size: 12px; }}
    th, td {{ padding: 7px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    tr.row-pass {{ background: rgba(22, 163, 74, 0.14); }}
    tr.row-base {{ background: rgba(148, 163, 184, 0.08); }}
    .sub {{ font-size: 10.5px; color: #94a3b8; }}
    .up {{ color: #f87171; font-weight: 800; }}
    .dn {{ color: #4ade80; font-weight: 800; }}
    .wr-hi {{ color: #4ade80; font-weight: 900; }}
    .wr-mid {{ color: #facc15; font-weight: 700; }}
    .wr-lo {{ color: #f87171; font-weight: 700; }}
    .kw-fold {{ background: #0f1624; border: 1px solid #26344d; border-radius: 12px; margin-bottom: 10px; overflow: hidden; }}
    .kw-fold summary {{ padding: 11px 13px; font-size: 13px; font-weight: 800; color: #f8fafc; cursor: pointer; background: #141d2e; }}
    .fold-body {{ padding: 10px 12px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V18.1 关键词定位赛马报告（5年全主板 · 双半场防过拟合）</h1>
        <div class="meta">
          样本池：全沪深主板非亏股(15~500亿) 共 <b>{meta['stocks_audited']}</b> 只 ｜ 周期：5年(1300交易日) ｜ 严苛摩擦：<b>{meta['fee_slip_pct']}%</b>（含滑点）<br>
          绿底行 = 前3年(21-23)与后3年(24-26)<b>双半场全正且成交≥30笔</b> ｜ 生成时间：{esc(meta['generated_at'])}
        </div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🏆 A/B 定位精修总榜（V18.0 原版基准 vs V18.1 候选 · 含 -2% 深绿对比）</h2>
      <div class="tbox">
        <table>
          <thead>
            <tr>
              <th style="text-align:left;">策略 / 定位版本</th>
              <th>成交(率)</th>
              <th>卖7胜率</th>
              <th>卖7均益 / PF</th>
              <th>卖10胜率 / 均益</th>
              <th>-2%深绿卖7</th>
              <th>前3年(21-23)</th>
              <th>后3年(24-26)</th>
              <th>日均最大连亏</th>
            </tr>
          </thead>
          <tbody>{''.join(board_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>🧭 大盘双 20 日线总闸验真（精修低灯启按大盘状态分拆）</h2>
      <div class="tbox">
        <table style="min-width:520px;">
          <thead><tr><th style="text-align:left;">大盘环境</th><th>信号</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益</th><th>卖10胜率</th><th>卖10均益</th></tr></thead>
          <tbody>{''.join(env_rows)}</tbody>
        </table>
      </div>
    </div>

    {''.join(detail_cards)}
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
    stocks_audited = 0
    total_universe = 0
    shard_total = len(files)
    trade_date = ""
    fee_slip_pct = 0.30

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        stocks_audited += int(d.get("shard_stocks", 0))
        total_universe = max(total_universe, int(d.get("total_universe", 0)))
        shard_total = max(shard_total, int(d.get("shard_total", 1)))
        fee_slip_pct = float(d.get("fee_slip_pct", fee_slip_pct))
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
        "MKT": defaultdict(dict),
    }

    for k, b in merged_raw.items():
        parts = k.split("|")
        if parts[0] == "STRAT" and len(parts) == 2:
            sk = parts[1]
            risk = calc_trade_risk(merged_trades.get(sk, []))
            dims["STRAT"][sk] = calc_metrics(b, extra_risk=risk)
        elif parts[0] in ("HALF", "YEAR", "MKT") and len(parts) == 3:
            dims[parts[0]][parts[1]][parts[2]] = calc_metrics(b)

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V18.1_LAB_5Y",
            "fee_slip_pct": fee_slip_pct,
            "shards_loaded": len(files),
            "shard_total": shard_total,
            "total_universe": total_universe,
            "stocks_audited": stocks_audited,
            "trade_date": trade_date,
            "generated_at": now_bj,
        },
        "dimensions": {
            "STRAT": dims["STRAT"],
            "HALF": dict(dims["HALF"]),
            "YEAR": dict(dims["YEAR"]),
            "MKT": dict(dims["MKT"]),
        },
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ V18.1 实验室汇总完成（{len(files)} 分片 / {stocks_audited} 只股）-> {HTML_OUT} & {SUMMARY_JSON_OUT}", flush=True)


if __name__ == "__main__":
    main()