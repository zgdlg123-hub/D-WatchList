#!/usr/bin/env python3
"""
D-WatchList V4 交易日 09:26 竞价微信秒报 (Module 3A)
- 纯 Python 标准库，0 外部依赖，~2 秒完成
- 读取 docs/data.json + user_control_panel.json（黑名单/自选/参数覆盖/总开关）
- 通过腾讯行情 qt.gtimg.cn 实时拉取 09:26 集合竞价价，严格按 V47.6 规则输出今日唯一合规低吸价带
- 节假日/休市日定时触发自动静默跳过；手动触发(workflow_dispatch)始终生成预览报告
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path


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


def fetch_tx_quotes(codes: list[str]) -> dict[str, dict]:
    """批量拉取腾讯实时行情，返回 {6位代码或指数代码: {...}}"""
    if not codes:
        return {}
    tx_syms = []
    seen = set()
    for c in codes:
        sym = code_to_tx(c)
        if sym not in seen:
            seen.add(sym)
            tx_syms.append(sym)

    out: dict[str, dict] = {}
    for i in range(0, len(tx_syms), 40):
        batch = tx_syms[i : i + 40]
        url = "http://qt.gtimg.cn/q=" + ",".join(batch)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("gbk", errors="replace")
            for line in raw.splitlines():
                if '="' not in line:
                    continue
                lhs, rhs = line.split('="', 1)
                rhs = rhs.rstrip('"; \r\n')
                parts = rhs.split("~")
                if len(parts) < 35:
                    continue
                sym = lhs.replace("v_", "").strip()
                code6 = parts[2].strip() or sym[2:]
                name = parts[1].strip()
                price = float(parts[3] or 0)
                prev_close = float(parts[4] or 0)
                open_px = float(parts[5] or 0)
                ts_raw = parts[30].strip()  # YYYYMMDDHHMMSS
                pct = float(parts[32] or 0)
                high_px = float(parts[33] or 0)
                low_px = float(parts[34] or 0)
                qdate = f"{ts_raw[0:4]}-{ts_raw[4:6]}-{ts_raw[6:8]}" if len(ts_raw) >= 8 else ""
                rec = {
                    "sym": sym,
                    "code": code6,
                    "name": name,
                    "price": price,
                    "prev_close": prev_close,
                    "open": open_px if open_px > 0 else price,
                    "high": high_px if high_px > 0 else price,
                    "low": low_px if low_px > 0 else price,
                    "pct": pct,
                    "date": qdate,
                    "ts": ts_raw,
                }
                out[code6] = rec
                out[sym] = rec
        except Exception as exc:
            print(f"[warn] 腾讯行情拉取异常: {exc}")
    return out


def send_pushplus(token: str, title: str, content: str) -> bool:
    url = "https://www.pushplus.plus/send"
    payload = json.dumps(
        {"token": token.strip(), "title": title[:95], "content": content, "template": "markdown"},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json; charset=utf-8"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            res = json.loads(resp.read().decode("utf-8", errors="replace"))
            print(f"[PushPlus] code={res.get('code')} msg={res.get('msg', '')}")
            return res.get("code") == 200
    except Exception as exc:
        print(f"[PushPlus] 发送异常: {exc}")
        return False


def load_json_safe(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def get_line_band_pct(line_key: str, overrides: dict) -> tuple[float, float, str]:
    """返回 (buy_lo_pct, buy_hi_pct, clock_lock_hm)"""
    if line_key == "P1_ZT_LOW":
        lo = float(overrides.get("p1_buy_low_pct", -2.5))
        hi = float(overrides.get("p1_buy_high_pct", -1.0))
        lock_hm = str(overrides.get("p1_clock_lock_time", "10:15"))
        return lo, hi, lock_hm
    if line_key == "P2_GAP_K3":
        lock_hm = str(overrides.get("p2_p4_clock_lock_time", "10:30"))
        return -3.5, 0.0, lock_hm
    lock_hm = str(overrides.get("p2_p4_clock_lock_time", "10:30"))
    return -3.5, -1.0, lock_hm


def line_display_name(line_key: str) -> str:
    return {
        "P1_ZT_LOW": "P1首板回踩",
        "P2_GAP_K3": "P2跳空强势",
        "P4_QUAD_K3": "P3起势",
    }.get(line_key, "自选观察")


def run_auction_brief() -> int:
    now_dt = bj_now()
    today_str = now_dt.strftime("%Y-%m-%d")
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S CST")
    event_name = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    is_schedule = event_name == "schedule"

    panel = load_json_safe(Path("user_control_panel.json"), {})
    switches = panel.get("switches", {})
    if is_schedule and switches.get("auction_brief_enabled", True) is False:
        print("[skip] Google 表格控盘台已关闭 09:26 竞价秒报开关，静默退出。")
        return 0

    data = load_json_safe(Path("docs/data.json"), {})
    rows = data.get("rows") or []
    if not rows:
        print("[warn] docs/data.json 无股票数据，跳过 09:26 竞价播报。")
        return 0

    blacklist = {str(x.get("code", "")).strip() for x in (panel.get("blacklist") or []) if x.get("code")}
    custom_watch = {str(x.get("code", "")).strip() for x in (panel.get("custom_watch") or []) if x.get("code")}
    overrides = panel.get("param_overrides") or {}
    max_open_gap = float(overrides.get("max_open_gap_pct", 0.5))

    idx_quotes = fetch_tx_quotes(["sh000001", "sh000852"])
    sh_q = idx_quotes.get("sh000001") or {}
    if is_schedule and sh_q.get("date") and sh_q.get("date") != today_str:
        print(f"[skip] 今日 {today_str} 非A股交易日（上证最新行情日={sh_q.get('date')}），静默跳过。")
        return 0

    data_date = str(data.get("trade_date") or (data.get("market_clock") or {}).get("data_date") or "")
    time_phase = str(data.get("time_phase") or "").upper()
    if data_date == today_str and time_phase != "AFTER_HOURS" and (now_dt.hour, now_dt.minute) < (15, 0):
        target_cohort = "YESTERDAY_T1"
    else:
        target_cohort = "TODAY_T0"

    candidates = []
    for r in rows:
        code = str(r.get("code", "")).strip()
        if not code or code in blacklist:
            continue
        fl = r.get("four_lines") or {}
        primary = str(fl.get("primary") or "")
        if primary not in ("P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3") and code not in custom_watch:
            continue
        if fl.get("promoted_2b") or (primary == "P1_ZT_LOW" and int(fl.get("board_cnt") or r.get("board_cnt") or 0) >= 2):
            continue
        cohort = str(r.get("pool_cohort") or "")
        if cohort not in (target_cohort, "T2_WASH_BACKUP") and code not in custom_watch:
            continue
        uv = r.get("unified_verdict") or {}
        if uv.get("is_blocked") and code not in custom_watch:
            continue
        lw_tier = str((r.get("lw_3layer") or {}).get("tier") or "")
        if lw_tier == "red":
            continue
        candidates.append(r)

    candidates.sort(key=lambda x: float((x.get("four_lines") or {}).get("r0_score") or 0), reverse=True)
    candidates = candidates[:10]

    live_quotes = fetch_tx_quotes([str(r.get("code", "")) for r in candidates])

    g3 = data.get("g3_gate") or {}
    gate_level = str(g3.get("gate_level") or "GREEN").upper()
    dt_cnt = g3.get("dt_cnt", (data.get("market_breadth") or {}).get("dt_cnt", 0))
    up_ratio = g3.get("up_ratio", (data.get("market_breadth") or {}).get("up_ratio", 0))

    sh_open_pct = 0.0
    if sh_q.get("prev_close", 0) > 0:
        sh_open_pct = (sh_q["open"] - sh_q["prev_close"]) / sh_q["prev_close"] * 100.0

    green_hits = []
    yellow_waits = []
    banned_list = []

    for r in candidates:
        code = str(r.get("code", ""))
        name = str(r.get("name", ""))
        fl = r.get("four_lines") or {}
        primary = str(fl.get("primary") or "")
        plan = fl.get("plan") or {}
        lo_pct, hi_pct, lock_hm = get_line_band_pct(primary, overrides)
        badge = line_display_name(primary)

        q = live_quotes.get(code)
        prev_c = float((q or {}).get("prev_close") or plan.get("ref_close") or r.get("price") or 0)
        if prev_c <= 0:
            continue
        open_px = float((q or {}).get("open") or prev_c)
        open_pct = (open_px - prev_c) / prev_c * 100.0
        buy_lo = round(prev_c * (1.0 + lo_pct / 100.0), 2)
        buy_hi = round(prev_c * (1.0 + hi_pct / 100.0), 2)
        stop_px = round(buy_hi * 0.97, 2)
        split_px = round(buy_hi * 1.035, 2)
        score = int(round(float((r.get("unified_verdict") or {}).get("score_100") or fl.get("r0_score") or 0)))
        loss_flag = " ⚠️财报亏" if r.get("is_loss") else ""

        item_line = (
            f"**{name} (`{code}`)** [{badge} · {score}分]{loss_flag}\n"
            f"  - 竞价开盘：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ 昨收 {prev_c:.2f}\n"
            f"  - 合规低吸带：**{buy_lo:.2f} ~ {buy_hi:.2f}** ({lo_pct:+.1f}%~{hi_pct:+.1f}%)\n"
            f"  - 纪律尺：卖半保本 {split_px:.2f}(+3.5%) ｜ 尾盘止损 {stop_px:.2f}(-3.0%) ｜ 断电锁 **{lock_hm}**"
        )

        if open_pct > max_open_gap:
            banned_list.append(f"- 🚫 **{name} (`{code}`)** [{badge}]：开盘 **{open_pct:+.2f}%** > +{max_open_gap:.1f}% 红线，**高开弃买不追**")
        elif open_pct < -3.5:
            banned_list.append(f"- ⛔ **{name} (`{code}`)** [{badge}]：开盘 **{open_pct:+.2f}%** < -3.5%，**核按钮弃买**")
        elif lo_pct <= open_pct <= hi_pct:
            green_hits.append("- 🟢 " + item_line)
        else:
            yellow_waits.append("- 🟡 " + item_line + f"（仅在 **{lock_hm}前** 回踩 {buy_lo:.2f}~{buy_hi:.2f} 可选低吸）")

    mode_tag = "" if is_schedule else " [手动预览]"
    gate_banner = (
        f"🔴 **昨日大盘亮冰点红锁**（涨{up_ratio}% / 跌停{dt_cnt}家）：今日严控仓位、宁缺毋滥，P3起势休战！"
        if gate_level == "RED"
        else f"🟢 **大盘环境正常**（昨涨{up_ratio}% / 跌停{dt_cnt}家）"
    )
    sh_line = f"上证开盘 {sh_q.get('open', 0):.2f} ({sh_open_pct:+.2f}%)" if sh_q else "上证竞价读取中"

    title = f"⏰ 09:26 竞价秒报：直入带{len(green_hits)}只 / 待回踩{len(yellow_waits)}只{mode_tag}"
    md_parts = [
        f"### {title}",
        f"- **时间**：{now_str} ｜ {sh_line}",
        f"- **总闸**：{gate_banner}",
        "",
    ]

    if green_hits:
        md_parts.append("#### 🟢 一、竞价直入低吸带（合规主战）")
        md_parts.extend(green_hits)
        md_parts.append("")
    if yellow_waits:
        md_parts.append("#### 🟡 二、平开/微绿待早盘浅回踩（过点断电）")
        md_parts.extend(yellow_waits)
        md_parts.append("")
    if banned_list:
        md_parts.append("#### 🚫 三、超红线/核按钮按纪律弃买")
        md_parts.extend(banned_list)
        md_parts.append("")
    if not (green_hits or yellow_waits or banned_list):
        md_parts.append("今日无通过防雷与2板隔离后的合规作战标的，**空仓管住手即赚钱**。\n")

    md_parts.append("> 纪律口诀：高开 >+0.5% 绝不追，过 10:15(P1)/10:30(P2&P3) 死水断电；冲 +3.5% 卖半抬保本。")
    report_md = "\n".join(md_parts) + "\n"

    out_path = Path("docs/auction_brief_0926_latest.txt")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report_md, encoding="utf-8")
    print(report_md)

    raw_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if raw_token:
        for tok in [t.strip() for t in raw_token.replace(";", ",").split(",") if t.strip()]:
            send_pushplus(tok, title, report_md)
    else:
        print("[warn] 未配置 PUSHPLUS_TOKEN，仅写入本地报告。")
    return 0


if __name__ == "__main__":
    sys.exit(run_auction_brief())
