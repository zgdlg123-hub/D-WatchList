import glob
import html
import json
import os
from collections import defaultdict
import datetime

SHARD_DIR = "bt_wide_shards"
SUMMARY_JSON_OUT = "docs/backtest_wide_summary.json"
HTML_OUT = "docs/backtest_wide.html"

KW_CN = {
    "LOW_QI": "👑 低灯启 (3~4灯)",
    "DI_TO_QI": "🔥 底→启 (近5日底接力)",
    "QI_ALL": "🟣 全部[启] (含各灯数)",
    "KW_XI": "💧 提纯[吸] (缩量回踩)",
    "KW_TU": "🚀 提纯[突] (箱体突破)",
    "KW_GONG": "⚡ 提纯[攻] (右侧加速)",
}
KW_ORDER = ["LOW_QI", "DI_TO_QI", "QI_ALL", "KW_XI", "KW_TU", "KW_GONG"]


def make_empty():
    return {
        "signals": 0,
        "filled": 0,
        "skip_open": 0,
        "miss_dip": 0,
        "s7_wins": 0,
        "s7_sum": 0.0,
        "s10_wins": 0,
        "s10_sum": 0.0,
    }


def merge_bucket(dst, src):
    for fld in ("signals", "filled", "skip_open", "miss_dip", "s7_wins", "s10_wins"):
        dst[fld] += int(src.get(fld, 0))
    dst["s7_sum"] += float(src.get("s7_sum", 0.0))
    dst["s10_sum"] += float(src.get("s10_sum", 0.0))


def calc_metrics(b):
    sig = int(b["signals"])
    fil = int(b["filled"])
    fill_rate = round(fil / sig * 100.0, 1) if sig > 0 else 0.0
    s7_wr = round(b["s7_wins"] / fil * 100.0, 1) if fil > 0 else 0.0
    s7_avg = round(b["s7_sum"] / fil, 2) if fil > 0 else 0.0
    s10_wr = round(b["s10_wins"] / fil * 100.0, 1) if fil > 0 else 0.0
    s10_avg = round(b["s10_sum"] / fil, 2) if fil > 0 else 0.0
    return {
        "signals": sig,
        "filled": fil,
        "fill_rate": fill_rate,
        "skip_open": int(b["skip_open"]),
        "miss_dip": int(b["miss_dip"]),
        "s7_wr": s7_wr,
        "s7_avg": s7_avg,
        "s7_sum": round(b["s7_sum"], 1),
        "s10_wr": s10_wr,
        "s10_avg": s10_avg,
        "s10_sum": round(b["s10_sum"], 1),
    }


def fmt_pct(v):
    cls = "up" if v > 0 else ("dn" if v < 0 else "")
    return f'<span class="{cls}">{v:+.2f}%</span>'


def fmt_wr(v):
    cls = "wr-hi" if v >= 70.0 else ("wr-mid" if v >= 55.0 else "wr-lo")
    return f'<span class="{cls}">{v:.1f}%</span>'


def build_table_rows(items):
    if not items:
        return '<tr><td colspan="7" style="color:#64748b;padding:14px;">暂无样本数据</td></tr>'
    out = []
    for label, m in items:
        out.append(
            f"<tr>"
            f"<td style='text-align:left;font-weight:700;'>{html.escape(label)}</td>"
            f"<td>{m['signals']}</td>"
            f"<td>{m['filled']} <span class='sub'>({m['fill_rate']}%)</span></td>"
            f"<td>{fmt_wr(m['s7_wr'])}</td>"
            f"<td>{fmt_pct(m['s7_avg'])}</td>"
            f"<td>{fmt_wr(m['s10_wr'])}</td>"
            f"<td>{fmt_pct(m['s10_avg'])}</td>"
            f"</tr>"
        )
    return "\n".join(out)


def render_html(summary):
    esc = html.escape
    meta = summary["meta"]
    dims = summary["dimensions"]

    # 1) 总览表
    kw_rows = []
    for kw in KW_ORDER:
        if kw in dims["KW"]:
            kw_rows.append((KW_CN.get(kw, kw), dims["KW"][kw]))

    # 2) 分维度明细卡片（聚焦每个关键词的年份、灯数、量比、2/3图、大盘20日线）
    detail_sections = []
    dim_specs = [
        ("YEAR", "📅 按年份稳定性（检验牛熊穿越能力）", None),
        ("LIGHT", "🚦 按亮灯数分布（定位黄金灯数区）", ["0~2灯", "3~4灯", "5灯", "6灯"]),
        ("VR5", "📊 按 5 日量比分布（定位安全量能带）", ["<1.1x", "1.1~2.0x", "2.0~3.0x", ">3.0x"]),
        ("HCNT", "🎯 按共振图数（2图 vs 3图）", ["2图", "3图"]),
        ("MKT", "🧭 按大盘 20 日线多空环境", ["20线上", "20线下"]),
    ]

    for kw in KW_ORDER:
        if kw not in dims["KW"]:
            continue
        sub_cards = []
        for d_key, d_title, fixed_order in dim_specs:
            d_map = dims[d_key].get(kw, {})
            if not d_map:
                continue
            keys = [k for k in fixed_order if k in d_map] if fixed_order else sorted(d_map.keys())
            rows_data = [(k, d_map[k]) for k in keys]
            sub_cards.append(
                f"<div class='sub-sec'>"
                f"<h4>{esc(d_title)}</h4>"
                f"<div class='tbox'><table>"
                f"<thead><tr><th style='text-align:left;'>分组</th><th>信号数</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益</th><th>卖10胜率</th><th>卖10均益</th></tr></thead>"
                f"<tbody>{build_table_rows(rows_data)}</tbody>"
                f"</table></div></div>"
            )
        detail_sections.append(
            f"<details class='kw-fold' {'open' if kw in ('LOW_QI', 'DI_TO_QI') else ''}>"
            f"<summary>{esc(KW_CN.get(kw, kw))} ｜ 成交 {dims['KW'][kw]['filled']} 笔 · 卖7胜率 {dims['KW'][kw]['s7_wr']}% · 卖7均益 {dims['KW'][kw]['s7_avg']:+.2f}%</summary>"
            f"<div class='fold-body'>{''.join(sub_cards)}</div>"
            f"</details>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🔬 V18.0 全主板 5 年关键词精准度审计报告</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1080px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.8px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }}
    .sec {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 12px; }}
    .sec h2 {{ font-size: 14.5px; margin: 0 0 8px 0; color: #38bdf8; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 520px; font-size: 12px; }}
    th, td {{ padding: 7px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; }}
    .up {{ color: #f87171; font-weight: 800; }}
    .dn {{ color: #4ade80; font-weight: 800; }}
    .wr-hi {{ color: #4ade80; font-weight: 800; }}
    .wr-mid {{ color: #facc15; font-weight: 700; }}
    .wr-lo {{ color: #f87171; font-weight: 700; }}
    .kw-fold {{ background: #0f1624; border: 1px solid #26344d; border-radius: 12px; margin-bottom: 10px; overflow: hidden; }}
    .kw-fold summary {{ padding: 11px 13px; font-size: 13.5px; font-weight: 800; color: #f8fafc; cursor: pointer; background: #141d2e; }}
    .fold-body {{ padding: 10px 12px; }}
    .sub-sec {{ margin-bottom: 12px; }}
    .sub-sec:last-child {{ margin-bottom: 0; }}
    .sub-sec h4 {{ margin: 0 0 6px 0; font-size: 12.5px; color: #cbd5e1; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🔬 V18.0 全主板 5 年关键词精准度审计报告</h1>
        <div class="meta">
          样本池：全沪深主板非亏股(15~500亿) 共 <b>{meta['stocks_audited']}</b> 只 ｜ 周期：近 5 年(1300交易日) ｜ 扣双边费 0.20%<br>
          分片汇总：{meta['shards_loaded']}/{meta['shard_total']} ｜ 生成时间：{esc(meta['generated_at'])}（基准日 {esc(meta['trade_date'])}）
        </div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="sec">
      <h2>🏆 全量关键词 5 年总览（对称 T+5 · -1.5%低吸 · -4.5%防针损）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">关键词策略</th><th>总信号</th><th>成交(率)</th><th>卖7胜率</th><th>卖7均益</th><th>卖10胜率</th><th>卖10均益</th></tr></thead>
          <tbody>{build_table_rows(kw_rows)}</tbody>
        </table>
      </div>
    </div>

    {''.join(detail_sections)}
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
        raise SystemExit(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json")

    merged_raw = defaultdict(make_empty)
    stocks_audited = 0
    total_universe = 0
    shard_total = len(files)
    trade_date = ""

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        stocks_audited += int(d.get("shard_stocks", 0))
        total_universe = max(total_universe, int(d.get("total_universe", 0)))
        shard_total = max(shard_total, int(d.get("shard_total", 1)))
        if d.get("trade_date"):
            trade_date = max(trade_date, str(d["trade_date"]))
        for k, v in (d.get("stats") or {}).items():
            merge_bucket(merged_raw[k], v)

    dims = {
        "KW": {},
        "YEAR": defaultdict(dict),
        "LIGHT": defaultdict(dict),
        "VR5": defaultdict(dict),
        "HCNT": defaultdict(dict),
        "MKT": defaultdict(dict),
    }

    for k, b in merged_raw.items():
        parts = k.split("|")
        m = calc_metrics(b)
        if parts[0] == "KW" and len(parts) == 2:
            dims["KW"][parts[1]] = m
        elif parts[0] in ("YEAR", "LIGHT", "VR5", "HCNT", "MKT") and len(parts) == 3:
            dims[parts[0]][parts[1]][parts[2]] = m

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    summary = {
        "meta": {
            "version": "V18.0_WIDE_5Y",
            "shards_loaded": len(files),
            "shard_total": shard_total,
            "total_universe": total_universe,
            "stocks_audited": stocks_audited,
            "trade_date": trade_date,
            "generated_at": now_bj,
        },
        "dimensions": {
            "KW": dims["KW"],
            "YEAR": dict(dims["YEAR"]),
            "LIGHT": dict(dims["LIGHT"]),
            "VR5": dict(dims["VR5"]),
            "HCNT": dict(dims["HCNT"]),
            "MKT": dict(dims["MKT"]),
        },
    }

    os.makedirs(os.path.dirname(SUMMARY_JSON_OUT), exist_ok=True)
    with open(SUMMARY_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    render_html(summary)
    print(f"✅ 已合并 {len(files)} 个分片（共 {stocks_audited} 只主板股），生成 {HTML_OUT} 与 {SUMMARY_JSON_OUT}", flush=True)


if __name__ == "__main__":
    main()