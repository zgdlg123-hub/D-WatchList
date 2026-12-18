#!/usr/bin/env python3
"""
D-WatchList V48.0 交易日 15:20 自动盘后复盘结算引擎 (对齐纯09:25竞价主战 × M1+情绪总闸 × 双源容灾)
- 纯 Python 标准库，~2 秒完成
- 仅将「✅纯竞价命中」（09:25 一步到位落入买带）计入实盘纪律胜率；盘中回踩标为「⚪盘中回踩(不入场)」
- 腾讯行情升级 https 双节点自动重试 + 正则清洗日期（防指数时间戳格式差异误判非交易日）
- 生成 docs/daily_review_latest.json、docs/daily_review_latest.txt 与 docs/daily_review_history.json 并推送微信
"""

import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

TX_HOSTS = (
    "https://qt.gtimg.cn",
    "https://sqt.gtimg.cn",
    "http://qt.gtimg.cn",
)


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def code_to_tx(code: str) -> str:
    c = str(code).strip()
    if c.startswith(("sh", "sz", "bj")):
        return c
    if c.startswith(("6", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def _parse_tx_date(ts_raw: str) -> str:
    digits = re.sub(r"\D", "", str(ts_raw or ""))
    if len(digits) >= 8:
        return f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}"
    return ""


def fetch_tx_quotes(codes: list[str]) -> dict[str, dict]:
    if not codes:
        return {}
    tx_syms = list(dict.fromkeys(code_to_tx(c) for c in codes if str(c).strip()))
    out: dict[str, dict] = {}
    for i in range(0, len(tx_syms), 40):
        batch = tx_syms[i : i + 40]
        raw = ""
        for host in TX_HOSTS:
            url = f"{host}/q=" + ",".join(batch)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    raw = resp.read().decode("gbk", errors="replace")
                if raw and '="' in raw:
                    break
            except Exception as exc:
                print(f"[warn] 腾讯行情拉取异常({host}): {exc}", flush=True)
                time.sleep(0.4)
        for line in raw.splitlines():
            if '="' not in line:
                continue
            lhs, rhs = line.split('="', 1)
            parts = rhs.rstrip('"; \r\n').split("~")
            if len(parts) < 35:
                continue
            sym = lhs.replace("v_", "").strip()
            code6 = parts[2].strip() or sym[2:]
            try:
                price = float(parts[3] or 0)
                prev_close = float(parts[4] or 0)
                open_px = float(parts[5] or 0)
                pct = float(parts[32] or 0)
                high_px = float(parts[33] or 0)
                low_px = float(parts[34] or 0)
            except Exception:
                continue
            ts_raw = parts[30].strip()
            qdate = _parse_tx_date(ts_raw)
            rec = {
                "code": code6,
                "name": parts[1].strip(),
                "close": price,
                "prev_close": prev_close,
                "open": open_px if open_px > 0 else price,
                "high": high_px if high_px > 0 else price,
                "low": low_px if low_px > 0 else price,
                "pct": pct,
                "date": qdate,
            }
            out[code6] = rec
            out[sym] = rec
    return out


def send_pushplus(token: str, title: str, content: str, topic: str = "001") -> bool:
    url = "https://www.pushplus.plus/send"
    body_obj = {"token": token.strip(), "title": title[:95], "content": content, "template": "markdown"}
    if topic:
        body_obj["topic"] = str(topic).strip()
    payload = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json; charset=utf-8"}, method="POST"
    )
    for att in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                res = json.loads(resp.read().decode("utf-8", errors="replace"))
                code = res.get("code")
                print(f"[PushPlus] att={att + 1}/3 code={code} msg={res.get('msg', '')}", flush=True)
                if code == 200:
                    return True
                if att < 2:
                    time.sleep(38)
        except Exception as exc:
            print(f"[PushPlus] att={att + 1}/3 发送异常: {exc}", flush=True)
            if att < 2:
                time.sleep(20)
    return False


def load_json_safe(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def line_meta(line_key: str) -> tuple[str, float, float]:
    return {
        "P1_ZT_LOW": ("P1首板回踩", -2.5, -1.0),
        "P2_GAP_K3": ("P2跳空强势", -3.5, 0.0),
        "P4_QUAD_K3": ("P3起势", -3.5, -1.0),
    }.get(line_key, ("策略观察", -3.5, -1.0))


def run_daily_review() -> int:
    now_dt = bj_now()
    today_str = now_dt.strftime("%Y-%m-%d")
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S CST")
    event_name = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    is_schedule = event_name == "schedule"

    panel = load_json_safe(Path("user_control_panel.json"), {})
    if is_schedule and (panel.get("switches") or {}).get("daily_review_enabled", True) is False:
        print("[skip] Google 表格控盘台已关闭 15:20 自动复盘开关，静默退出。", flush=True)
        return 0

    data = load_json_safe(Path("docs/data.json"), {})
    rows = data.get("rows") or []
    if not rows:
        print("[warn] docs/data.json 为空，跳过今日复盘结算。", flush=True)
        return 0

    idx_q = fetch_tx_quotes(["sh000001"])
    sh_q = idx_q.get("sh000001") or {}
    data_td = str(data.get("trade_date") or "").strip()[:10]
    sh_date = str(sh_q.get("date") or "").strip()[:10]
    eff_mkt_date = sh_date or data_td or today_str
    if is_schedule and eff_mkt_date and eff_mkt_date != today_str:
        print(f"[skip] 今日 {today_str} 非交易日（上证最新行情日={eff_mkt_date}），静默跳过。", flush=True)
        return 0

    review_date = eff_mkt_date
    e3_gate = data.get("e3_emotion_gate") if isinstance(data.get("e3_emotion_gate"), dict) else {}
    e3_regime = str(e3_gate.get("regime") or "NORMAL")
    e3_allow = bool(e3_gate.get("allow_buy", True))

    t1_rows = []
    seen_codes = set()
    for r in rows:
        code = str(r.get("code") or "").strip()
        if not code or code in seen_codes:
            continue
        fl = r.get("four_lines") or {}
        primary = str(fl.get("primary") or "")
        if primary not in ("P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3"):
            continue
        cohort = str(r.get("pool_cohort") or "")
        sig_date = str(r.get("fl_signal_date") or r.get("added_date") or "").strip()[:10]
        exec_date = str(r.get("exec_date") or "").strip()[:10]
        if cohort == "YESTERDAY_T1" or exec_date == review_date or (sig_date and sig_date < review_date):
            t1_rows.append(r)
            seen_codes.add(code)

    # 兜底：若 docs/data.json 经盘后刷新已清理部分昨选，再从 stock_pool.json 补齐 exec_date==review_date 的标的
    pool_raw = load_json_safe(Path("stock_pool.json"), [])
    if isinstance(pool_raw, list):
        for p_item in pool_raw:
            if not isinstance(p_item, dict):
                continue
            code = str(p_item.get("code") or "").strip()
            if not code or code in seen_codes:
                continue
            fl_line = str(p_item.get("fl_line") or "").strip()
            if fl_line not in ("P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3"):
                continue
            sig_d = str(p_item.get("fl_signal_date") or p_item.get("added_date") or "").strip()[:10]
            ex_d = str(p_item.get("exec_date") or "").strip()[:10]
            if ex_d == review_date or str(p_item.get("pool_cohort") or "") == "YESTERDAY_T1" or (sig_d and sig_d < review_date):
                t1_rows.append({
                    "code": code,
                    "name": str(p_item.get("name") or code),
                    "fl_signal_date": sig_d,
                    "added_date": sig_d,
                    "prev_close": p_item.get("fl_signal_close") or 0,
                    "four_lines": {"primary": fl_line, "plan": {"ref_close": p_item.get("fl_signal_close") or 0}},
                })
                seen_codes.add(code)

    live_quotes = fetch_tx_quotes([str(r.get("code", "")) for r in t1_rows])

    sheet_rows = []
    hit_pnls = []
    hit_wins = 0
    for r in t1_rows:
        code = str(r.get("code", ""))
        name = str(r.get("name", ""))
        fl = r.get("four_lines") or {}
        primary = str(fl.get("primary") or "")
        badge, lo_pct, hi_pct = line_meta(primary)
        sig_date = str(r.get("fl_signal_date") or r.get("added_date") or "")

        q = live_quotes.get(code)
        use_live = bool(q and q.get("date") == review_date and q.get("prev_close", 0) > 0)
        if use_live:
            prev_c = float(q["prev_close"])
            open_px = float(q["open"])
            high_px = float(q["high"])
            low_px = float(q["low"])
            close_px = float(q["close"])
        else:
            prev_c = float(r.get("prev_close") or (fl.get("plan") or {}).get("ref_close") or 0)
            open_px = float(r.get("day_open") or prev_c)
            high_px = float(r.get("day_high") or prev_c)
            low_px = float(r.get("day_low") or prev_c)
            close_px = float(r.get("price") or prev_c)

        if prev_c <= 0:
            continue

        open_pct = round((open_px - prev_c) / prev_c * 100.0, 2)
        high_pct = round((high_px - prev_c) / prev_c * 100.0, 2)
        buy_lo = round(prev_c * (1.0 + lo_pct / 100.0), 2)
        buy_hi = round(prev_c * (1.0 + hi_pct / 100.0), 2)

        entry_px = None
        if not e3_allow:
            hit_label = f"🛑M1+停买({e3_regime})"
            note = "今日触发M1+情绪总闸，按纪律空仓观望"
        elif open_pct > 0.5:
            hit_label = "🚫高开弃买"
            note = f"开盘{open_pct:+.2f}%超红线，按纪律弃买"
        elif open_pct < lo_pct:
            hit_label = "⛔低开破带弃买"
            note = f"深水低开{open_pct:+.2f}%破下沿，按纪律避险"
        elif lo_pct <= open_pct <= hi_pct:
            hit_label = "✅纯竞价命中"
            entry_px = open_px
        elif low_px <= buy_hi and low_px >= buy_lo * 0.995:
            hit_label = "⚪盘中回踩(不入场)"
            note = f"开盘{open_pct:+.2f}%未进带，盘中回踩已降级不入场"
        else:
            hit_label = "⚪未触买带"
            note = f"开盘{open_pct:+.2f}%未落入{buy_lo:.2f}~{buy_hi:.2f}"

        est_pnl = 0.0
        if entry_px is not None and entry_px > 0:
            est_pnl = round((close_px - entry_px) / entry_px * 100.0, 2)
            max_from_entry = round((high_px - entry_px) / entry_px * 100.0, 2)
            hit_pnls.append(est_pnl)
            if est_pnl > 0:
                hit_wins += 1
            if max_from_entry >= 3.5:
                note = f"⚡纯竞价入场·盘中最高{max_from_entry:+.2f}%(次日盯+3.5%卖半)"
            elif est_pnl > 0:
                note = f"纯竞价低吸收阳({est_pnl:+.2f}%)"
            elif est_pnl <= -3.0:
                note = f"纯竞价水下偏弱({est_pnl:+.2f}%·次日盯-3%/-6.5%防线)"
            else:
                note = f"纯竞价震荡持有({est_pnl:+.2f}%)"

        sheet_rows.append(
            {
                "review_date": review_date,
                "signal_date": sig_date,
                "strategy_line": badge,
                "code": code,
                "name": name,
                "prev_close": round(prev_c, 2),
                "open_px": round(open_px, 2),
                "open_pct": open_pct,
                "low_px": round(low_px, 2),
                "hit_label": hit_label,
                "high_px": round(high_px, 2),
                "high_pct": high_pct,
                "close_px": round(close_px, 2),
                "est_pnl_pct": est_pnl if entry_px is not None else "",
                "review_note": note,
            }
        )

    hit_cnt = len(hit_pnls)
    win_rate = round(hit_wins / hit_cnt * 100.0, 1) if hit_cnt > 0 else 0.0
    avg_pnl = round(sum(hit_pnls) / hit_cnt, 2) if hit_cnt > 0 else 0.0
    sum_pnl = round(sum(hit_pnls), 2) if hit_cnt > 0 else 0.0

    payload = {
        "version": "V48.0_PURE_0925_M1_PLUS",
        "review_date": review_date,
        "generated_at": now_str,
        "e3_regime": e3_regime,
        "summary": {
            "total_tracked": len(sheet_rows),
            "hit_count": hit_cnt,
            "win_count": hit_wins,
            "win_rate_pct": win_rate,
            "avg_pnl_pct": avg_pnl,
            "sum_pnl_pct": sum_pnl,
        },
        "rows": sheet_rows,
    }

    latest_json = Path("docs/daily_review_latest.json")
    latest_json.parent.mkdir(parents=True, exist_ok=True)
    latest_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    hist_path = Path("docs/daily_review_history.json")
    hist = load_json_safe(hist_path, {"records": []})
    existing = [x for x in (hist.get("records") or []) if x.get("review_date") != review_date]
    existing = sheet_rows + existing
    hist["updated_at"] = now_str
    hist["records"] = existing[:400]
    hist_path.write_text(json.dumps(hist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        f"### 📊 15:20 纯竞价自动复盘结算 ({review_date} · M1+={e3_regime})",
        f"- **结算时间**：{now_str}",
        f"- **昨选纯竞价统计**：共追踪 **{len(sheet_rows)}** 只 ｜ 纯竞价命中 **{hit_cnt}** 只 ｜ 日内收红率 **{win_rate:.1f}%** ｜ 平均 **{avg_pnl:+.2f}%**",
        "",
        "#### 明细清单（已自动准备回写 Google 表格账本）",
    ]
    if sheet_rows:
        for sr in sheet_rows:
            pnl_s = f"{sr['est_pnl_pct']:+.2f}%" if sr["est_pnl_pct"] != "" else "未入场"
            lines.append(
                f"- **{sr['name']} (`{sr['code']}`)** [{sr['strategy_line']}]：{sr['hit_label']} ｜ 开{sr['open_pct']:+.2f}% / 高{sr['high_pct']:+.2f}% / 收{sr['close_px']:.2f} ｜ 当日浮盈 **{pnl_s}**（{sr['review_note']}）"
            )
    else:
        lines.append("- 今日无昨选纯三线标的待结算。")

    lines.append("\n> 👉 几分钟内中枢将自动把今日明细追加写入云盘《D-WatchList 控盘台与自动复盘账本》并刷新累计胜率曲线。")
    report_md = "\n".join(lines) + "\n"
    Path("docs/daily_review_latest.txt").write_text(report_md, encoding="utf-8")
    print(report_md, flush=True)

    raw_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if raw_token and event_name != "push":
        title = f"📊 15:20纯竞价复盘({review_date})：命中{hit_cnt}只 胜率{win_rate:.0f}% 均{avg_pnl:+.2f}%"
        for tok in [t.strip() for t in raw_token.replace(";", ",").split(",") if t.strip()]:
            send_pushplus(tok, title, report_md)
    else:
        print("[info] 静默写入本地复盘报告（或未配置 PUSHPLUS_TOKEN）。", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(run_daily_review())
