import datetime
import html
import json
import os
import time
import akshare as ak
import numpy as np
import pandas as pd
import requests

POOL_FILE = "stock_pool.json"
HTML_OUT = "docs/index.html"
DING_WEBHOOK = os.environ.get("DING_WEBHOOK", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual")
BJ_TZ = datetime.timezone(datetime.timedelta(hours=8))

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0"})

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>D-WatchList 盯盘看板</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #f2f5f9; color: #1f2937; padding: 10px; }
    .wrap { max-width: 1320px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
    .header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 6px; margin-bottom: 10px; }
    h1 { font-size: 18px; margin: 0; }
    .meta { font-size: 12px; color: #6b7280; }
    .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }
    .card { background: #f8fafc; border-radius: 10px; padding: 8px 6px; text-align: center; border: 1px solid #e5e7eb; }
    .card .num { font-size: 18px; font-weight: 700; margin-top: 2px; }
    .card .lbl { font-size: 11px; color: #6b7280; }
    .c-green { color: #15803d; } .c-amber { color: #b45309; } .c-red { color: #b91c1c; }
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #e5e7eb; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 860px; font-size: 13px; }
    th, td { padding: 9px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; position: sticky; top: 0; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; }
    th:first-child { background: #f1f5f9; z-index: 2; }
    tr.row-green td { background: #e8f8ec; }
    tr.row-yellow td { background: #fef9db; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 600; color: #111827; }
    .code { font-size: 11px; color: #6b7280; display: block; }
    .tag { font-size: 11px; color: #1d4ed8; font-weight: 600; display: block; }
    .sub { font-size: 11px; color: #6b7280; display: block; }
    .up { color: #dc2626; font-weight: 600; }
    .down { color: #16a34a; font-weight: 600; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; background: rgba(255,255,255,0.8); }
    .foot { margin-top: 10px; font-size: 11px; color: #9ca3af; text-align: right; line-height: 1.5; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <h1>📋 V9.8 + D-WatchList 盯盘看板</h1>
      <div class="meta">更新：__UPDATE_TIME__（数据日 __TRADE_DATE__）</div>
    </div>
    <div class="cards">
      <div class="card"><div class="lbl">监控池</div><div class="num">__TOTAL_COUNT__</div></div>
      <div class="card"><div class="lbl">明暗共振</div><div class="num c-green">__RESONANCE_COUNT__</div></div>
      <div class="card"><div class="lbl">暗流蓄能</div><div class="num c-amber">__HIDDEN_COUNT__</div></div>
      <div class="card"><div class="lbl">诱多/溃散</div><div class="num c-red">__WARN_COUNT__</div></div>
    </div>
    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>股票</th>
            <th>V9.8形态 / 分组</th>
            <th>现价</th>
            <th>涨跌幅</th>
            <th>换手</th>
            <th>明盘(万)</th>
            <th>暗盘(万)</th>
            <th>总资金(万)</th>
            <th>D活跃度</th>
            <th>资金信号</th>
            <th>防守 / 压力位</th>
          </tr>
        </thead>
        <tbody>
          __TABLE_ROWS__
        </tbody>
      </table>
    </div>
    <div class="foot">
      明盘=超大单+大单净额；暗盘=2万~20万等额机器拆单集群净额（辅以均价承接校验），非原生L2数据。自动入选标的保留约5个交易日后自动移出。
    </div>
  </div>
</body>
</html>
"""


def get_pages_url():
    if "/" not in GITHUB_REPO:
        return ""
    owner, repo = GITHUB_REPO.split("/", 1)
    return f"https://{owner.lower()}.github.io/{repo}/"


def safe_float(val, default=0.0):
    try:
        if val is None or val == "" or val == "-":
            return default
        f = float(val)
        return default if np.isnan(f) else f
    except Exception:
        return default


def get_market_prefix(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh"
    if code.startswith(("0", "3")):
        return "sz"
    return "bj"


def load_pool():
    try:
        with open(POOL_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def fetch_qt_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    out = {}
    try:
        resp = SESSION.get(url, timeout=10)
        text = resp.content.decode("gbk", errors="ignore")
    except Exception as e:
        print("[腾讯行情失败]", e)
        return out
    for line in text.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.replace("v_", "").strip()
        parts = right.rstrip('";').split("~")
        if len(parts) < 48:
            continue
        price = safe_float(parts[3])
        prev_c = safe_float(parts[4])
        vol = safe_float(parts[6])
        amt = safe_float(parts[37]) * 10000.0
        hsl = safe_float(parts[38])
        float_mv = safe_float(parts[44])
        ts = parts[30] if len(parts) > 30 else ""
        date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 and ts[:8].isdigit() else ""
        chg = ((price - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
        vwap = amt / (vol * 100.0) if vol > 0 and amt > 0 else price
        if hsl > 0:
            capital = vol / (hsl / 100.0)
        elif float_mv > 0 and price > 0:
            capital = (float_mv * 1e8 / price) / 100.0
        else:
            capital = 1.0
        out[sym] = {
            "code": parts[2],
            "name": parts[1],
            "date": date_str,
            "open": safe_float(parts[5]),
            "high": safe_float(parts[33]),
            "low": safe_float(parts[34]),
            "price": round(price, 2),
            "change_pct": round(chg, 2),
            "hsl": round(hsl, 2),
            "vol": vol,
            "vwap": round(vwap, 3),
            "capital": max(capital, 1.0),
        }
    return out


def fetch_kline_qq(symbol, days=30):
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},qfq",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},qfq",
    ]
    for url in urls:
        try:
            r = SESSION.get(url, timeout=10).json()
            rows = r.get("data", {}).get(symbol, {}).get("qfqday") or r.get("data", {}).get(symbol, {}).get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(safe_float, row[1:6])
                    if c > 0:
                        data.append((row[0], o, h, l, c, v))
                return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol"])
        except Exception:
            continue
    return pd.DataFrame()


def calc_d_active(kline_df, rt, n=13):
    if kline_df is None or kline_df.empty:
        return None
    df = kline_df.copy()
    if rt["date"]:
        live = {
            "date": rt["date"], "open": rt["open"], "high": rt["high"],
            "low": rt["low"], "close": rt["price"], "vol": rt["vol"],
        }
        if df["date"].iloc[-1] == rt["date"]:
            for k, v in live.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif rt["date"] > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([live])], ignore_index=True)

    if len(df) < n:
        return None
    df = df.tail(n)
    close = df["close"].astype(float).values
    high = df["high"].astype(float).values
    low = df["low"].astype(float).values
    vol = df["vol"].astype(float).values

    ref_c = np.roll(close, 1)
    ref_c[0] = close[0]
    amp = ((high - low) / (ref_c + 1e-6)) * 100.0
    hsl_arr = (vol / max(rt["capital"], 1.0)) * 100.0
    d_val = np.std(amp) * 2.8 + np.mean(hsl_arr) * 1.2 + (vol[-1] / (np.mean(vol) + 1e-6)) * 0.5
    return round(float(d_val), 2)


def get_capital_flow(code: str):
    flow_fn = getattr(ak, "stock_fund_flow_individual_hist_em", None) or getattr(ak, "stock_individual_fund_flow", None)
    if flow_fn is None:
        return None
    market = get_market_prefix(code)
    for attempt in range(2):
        try:
            df = flow_fn(stock=code, market=market)
            if df is not None and not df.empty:
                d = df.iloc[-1]
                return {
                    "super_big": round(safe_float(d.get("超大单净流入-净额")) / 10000.0, 2),
                    "big": round(safe_float(d.get("大单净流入-净额")) / 10000.0, 2),
                    "mid": round(safe_float(d.get("中单净流入-净额")) / 10000.0, 2),
                    "small": round(safe_float(d.get("小单净流入-净额")) / 10000.0, 2),
                }
        except Exception as e:
            print(f"[东财资金流 {code} 第{attempt+1}次跳过] {e}")
            time.sleep(0.6)
    return None


def get_intraday_ticks(symbol: str) -> pd.DataFrame:
    tick_fn = getattr(ak, "stock_zh_a_tick_tx", None) or getattr(ak, "stock_zh_a_tick_tx_js", None)
    if tick_fn is None:
        return pd.DataFrame()
    try:
        df = tick_fn(symbol=symbol)
        return df if df is not None else pd.DataFrame()
    except Exception as e:
        print(f"[分笔异常 {symbol}] {e}")
        return pd.DataFrame()


def analyze_ticks(ticks_df: pd.DataFrame):
    if ticks_df is None or ticks_df.empty:
        return None, 0.0
    required = {"成交时间", "成交量", "成交金额", "性质"}
    if not required.issubset(ticks_df.columns):
        return None, 0.0

    df = ticks_df.copy()
    df["金额"] = pd.to_numeric(df["成交金额"], errors="coerce").fillna(0.0)
    df["手数"] = pd.to_numeric(df["成交量"], errors="coerce").fillna(0.0)
    valid_df = df[df["性质"].isin(["买盘", "卖盘"])]
    if valid_df.empty:
        return None, 0.0

    big_df = valid_df[valid_df["金额"] >= 200000.0]
    big_buy = big_df[big_df["性质"] == "买盘"]["金额"].sum()
    big_sell = big_df[big_df["性质"] == "卖盘"]["金额"].sum()
    big_net = round((big_buy - big_sell) / 10000.0, 2)

    mid_df = valid_df[(valid_df["金额"] >= 20000.0) & (valid_df["金额"] < 200000.0)].copy()
    hidden_yuan = 0.0
    if not mid_df.empty:
        mid_df["分钟"] = mid_df["成交时间"].astype(str).str.slice(0, 5)
        for (_, direction), grp in mid_df.groupby(["分钟", "性质"]):
            if len(grp) < 3:
                continue
            vols = grp["手数"].values
            mean_v = np.mean(vols)
            if mean_v > 0 and (np.std(vols) / mean_v) < 0.35:
                amt = grp["金额"].sum()
                hidden_yuan += amt if direction == "买盘" else -amt

    return big_net, round(hidden_yuan / 10000.0, 2)


def calc_fund(cap_flow, ticks_df, price: float, vwap: float):
    big_tick_net, tick_anpan = analyze_ticks(ticks_df)

    if cap_flow:
        mingpan = cap_flow["super_big"] + cap_flow["big"]
    elif big_tick_net is not None:
        mingpan = big_tick_net
    else:
        return None

    vwap_bias = 1.15 if (vwap > 0 and price >= vwap) else 0.85
    if tick_anpan != 0.0:
        anpan = tick_anpan * (vwap_bias if tick_anpan > 0 else (2.0 - vwap_bias))
    elif cap_flow:
        anpan = cap_flow["mid"] * (0.6 if price >= vwap else 0.4)
    else:
        anpan = 0.0

    return {
        "mingpan": round(mingpan, 1),
        "anpan": round(anpan, 1),
        "total": round(mingpan + anpan, 1),
    }


def detect_signal(fund_info, d_active):
    if not fund_info:
        return "⚪数据缺失"
    mp = fund_info["mingpan"]
    ap = fund_info["anpan"]
    total = fund_info["total"]
    d = d_active if d_active is not None else 0.0

    if d > 9.5 and mp > 0 and ap > 0:
        return "✅明暗共振"
    if d > 9.5 and mp <= 0 and ap > 0:
        return "🟡暗流蓄能"
    if d > 9.5 and mp > 0 and ap < 0:
        return "⚠️明拉暗抛"
    if total < 0 and d < 7.0:
        return "❌资金溃散"
    return "🔍观察中"


def signal_rank(sig: str) -> int:
    if "共振" in sig:
        return 5
    if "暗流" in sig:
        return 4
    if "观察" in sig:
        return 3
    if "明拉" in sig:
        return 2
    if "溃散" in sig:
        return 1
    return 0


def fmt_num(val):
    if val is None:
        return "-"
    cls = "up" if val > 0 else ("down" if val < 0 else "")
    return f'<span class="{cls}">{val:+.1f}</span>'


def render_html(rows, update_time: str, trade_date: str):
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    tr_list = []
    res_cnt = hid_cnt = warn_cnt = 0

    for r in rows:
        sig = r["signal"]
        if "共振" in sig:
            row_cls = "row-green"
            res_cnt += 1
        elif "暗流" in sig:
            row_cls = "row-yellow"
            hid_cnt += 1
        elif "明拉" in sig or "溃散" in sig:
            row_cls = "row-red"
            warn_cnt += 1
        else:
            row_cls = "row-normal"

        chg = r["change_pct"]
        chg_cls = "up" if chg > 0 else ("down" if chg < 0 else "")

        src_tag = "📌手动" if r["source"] == "manual" else f"🤖{r['added_date'][5:]}"
        if r["hit_times"] >= 2:
            src_tag += f" 🔥{r['hit_times']}选"

        v98_cell = (
            f'<span class="tag">{html.escape(r["v98_tag"])}</span>'
            f'<span class="sub">{html.escape(r["group"])} · {html.escape(src_tag)}</span>'
        ) if r["v98_tag"] else f'<span>{html.escape(r["group"])}</span><span class="sub">{html.escape(src_tag)}</span>'

        def_res_cell = (
            f'防 {r["def_price"]:.2f}<span class="sub">压 {r["res_price"]:.2f}</span>'
            if r["def_price"] and r["res_price"] else "-"
        )

        tr = (
            f'<tr class="{row_cls}">'
            f'<td><span class="name">{html.escape(r["name"])}</span><span class="code">{html.escape(r["code"])}</span></td>'
            f'<td>{v98_cell}</td>'
            f'<td>{r["price"]:.2f}</td>'
            f'<td class="{chg_cls}">{chg:+.2f}%</td>'
            f'<td>{r["hsl"]:.1f}%</td>'
            f'<td>{fmt_num(r["mingpan"])}</td>'
            f'<td>{fmt_num(r["anpan"])}</td>'
            f'<td>{fmt_num(r["total"])}</td>'
            f'<td>{"-" if r["d_active"] is None else r["d_active"]}</td>'
            f'<td><span class="badge">{html.escape(sig)}</span></td>'
            f'<td>{def_res_cell}</td>'
            f'</tr>'
        )
        tr_list.append(tr)

    page = (
        HTML_TEMPLATE
        .replace("__UPDATE_TIME__", html.escape(update_time))
        .replace("__TRADE_DATE__", html.escape(trade_date))
        .replace("__TOTAL_COUNT__", str(len(rows)))
        .replace("__RESONANCE_COUNT__", str(res_cnt))
        .replace("__HIDDEN_COUNT__", str(hid_cnt))
        .replace("__WARN_COUNT__", str(warn_cnt))
        .replace("__TABLE_ROWS__", "\n".join(tr_list) or '<tr><td colspan="11">当前股票池为空</td></tr>')
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已生成网页看板：{HTML_OUT}（共 {len(rows)} 只标的）")


def send_dingtalk(title: str, md_text: str):
    if not DING_WEBHOOK:
        print("ℹ️ 未配置 DING_WEBHOOK，跳过钉钉推送。")
        return
    payload = {"msgtype": "markdown", "markdown": {"title": title, "text": md_text}}
    resp = requests.post(DING_WEBHOOK, json=payload, timeout=10)
    print("钉钉看板推送返回：", resp.status_code, resp.text)


def main():
    now_bj = datetime.datetime.now(BJ_TZ)
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%Y-%m-%d %H:%M")

    idx_qt = fetch_qt_batch(["sh000001"]).get("sh000001")
    trade_date = idx_qt["date"] if idx_qt and idx_qt.get("date") else today_str
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过定时盯盘。")
        return

    pool = load_pool()
    if not pool:
        render_html([], now_str, trade_date)
        print("股票池为空，已更新空看板。")
        return

    symbols = [f"{get_market_prefix(item['code'])}{item['code']}" for item in pool]
    qt_map = fetch_qt_batch(symbols)

    rows = []
    for item in pool:
        code = item["code"]
        sym = f"{get_market_prefix(code)}{code}"
        rt = qt_map.get(sym)
        if not rt or rt["price"] <= 0:
            continue

        kline_df = fetch_kline_qq(sym, days=30)
        d_val = calc_d_active(kline_df, rt)
        cap_flow = get_capital_flow(code)
        ticks_df = get_intraday_ticks(sym)
        fund = calc_fund(cap_flow, ticks_df, rt["price"], rt["vwap"])
        sig = detect_signal(fund, d_val)

        rows.append({
            "code": code,
            "name": rt["name"] or item.get("name", code),
            "group": item.get("group", "观察"),
            "source": item.get("source", "manual"),
            "added_date": item.get("added_date", trade_date),
            "hit_times": int(item.get("hit_times", 1)),
            "v98_tag": item.get("v98_tag", ""),
            "def_price": item.get("def_price"),
            "res_price": item.get("res_price"),
            "price": rt["price"],
            "change_pct": rt["change_pct"],
            "hsl": rt["hsl"],
            "mingpan": fund["mingpan"] if fund else None,
            "anpan": fund["anpan"] if fund else None,
            "total": fund["total"] if fund else None,
            "d_active": d_val,
            "signal": sig,
        })
        time.sleep(0.4)

    rows.sort(
        key=lambda r: (signal_rank(r["signal"]), r["hit_times"], r["total"] if r["total"] is not None else -99999),
        reverse=True,
    )
    render_html(rows, now_str, trade_date)

    alerts = [r for r in rows if any(k in r["signal"] for k in ["✅", "🟡", "⚠️"])]
    lines = [
        f"### 📋 D-WatchList 资金盯盘看板",
        f"> 时间：{now_str} | 监控 {len(rows)} 只 | 异动 **{len(alerts)}** 只",
    ]

    show_list = alerts[:10] if alerts else rows[:8]
    if alerts:
        lines.append("#### 🔔 重点资金异动")
    else:
        lines.append("#### 🔍 监控池最新状态（前 8 只）")

    for r in show_list:
        mp = f"{r['mingpan']:+.1f}万" if r["mingpan"] is not None else "-"
        ap = f"{r['anpan']:+.1f}万" if r["anpan"] is not None else "-"
        tag_s = f" [{r['v98_tag']}]" if r["v98_tag"] else ""
        lines.append(
            f"- **{r['name']}({r['code']})**{tag_s} **{r['signal']}**  \n"
            f"  现价 `{r['price']}`({r['change_pct']:+.2f}%) | 明盘 `{mp}` | 暗盘 `{ap}` | D值 `{r['d_active']}`"
        )

    pages_url = get_pages_url()
    if pages_url:
        lines.append(f"🌐 **[点此打开手机彩色表格看板（含全部 {len(rows)} 只与防守/压力位）]({pages_url})**")

    send_dingtalk("D-WatchList 资金盯盘看板", "\n\n".join(lines))


if __name__ == "__main__":
    main()
