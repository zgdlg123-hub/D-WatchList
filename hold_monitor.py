import json
import math
import os

import requests

import core_v98 as v98

POOL_FILE = "stock_pool.json"
DATA_FILE = "docs/data.json"
STATE_FILE = "hold_alert_state.json"

DING_WEBHOOK = (os.environ.get("DING_WEBHOOK") or os.environ.get("DINGTALK_WEBHOOK") or "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
SEND_HEARTBEAT = v98.env_flag("SEND_HEARTBEAT", False)


def get_pages_url():
    if "/" not in GITHUB_REPO:
        return ""
    owner, repo = GITHUB_REPO.split("/", 1)
    return f"https://{owner.lower()}.github.io/{repo}/"


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def is_in_trade_session(now_bj):
    """覆盖 9:24-11:36 与 12:59-15:06（预留 GitHub Actions 定时排队缓冲）"""
    hm = now_bj.hour * 60 + now_bj.minute
    return (9 * 60 + 24 <= hm <= 11 * 60 + 36) or (12 * 60 + 59 <= hm <= 15 * 60 + 6)


def send_notifications(title: str, md_text: str) -> bool:
    """发送钉钉/PushPlus；至少有一个通道真实送达成功才返回 True"""
    if not DING_WEBHOOK and not PUSHPLUS_TOKEN:
        print("⚠️ 未配置 DING_WEBHOOK 或 PUSHPLUS_TOKEN，仅输出日志不推送。", flush=True)
        return False

    delivered = False
    if DING_WEBHOOK:
        try:
            body = md_text if "盯盘" in md_text else f"【盯盘持仓守护】\n\n{md_text}"
            t_safe = title if "盯盘" in title else f"盯盘持仓｜{title}"
            resp = requests.post(
                DING_WEBHOOK,
                json={"msgtype": "markdown", "markdown": {"title": t_safe, "text": body}},
                timeout=12,
            )
            j = resp.json() if resp.content else {}
            print("钉钉持仓推送返回：", resp.status_code, j, flush=True)
            if resp.status_code == 200 and j.get("errcode") == 0:
                delivered = True
        except Exception as e:
            print("钉钉推送异常：", e, flush=True)

    if PUSHPLUS_TOKEN:
        try:
            resp = requests.post(
                "https://www.pushplus.plus/send",
                json={"token": PUSHPLUS_TOKEN, "title": title, "content": md_text, "template": "markdown"},
                timeout=12,
            )
            j = resp.json() if resp.content else {}
            print("PushPlus持仓推送返回：", resp.status_code, j, flush=True)
            if resp.status_code == 200 and j.get("code") == 200:
                delivered = True
        except Exception as e:
            print("PushPlus推送异常：", e, flush=True)

    return delivered


def build_tech_ref_map():
    """读取 docs/data.json 中已算好的结构止损位与高抛位，避免重复拉 280 天 K 线"""
    data = load_json(DATA_FILE, {})
    ref_map = {}
    for r in (data.get("rows") or []):
        c = str(r.get("code", "")).strip()
        if c:
            ref_map[c] = r
    return ref_map


def evaluate_holding_events(item, q, ref_row, trade_date, time_phase, sent_set):
    """
    评估单只持仓股当前触发的所有新报警事件，并返回 (new_events, mark_keys, updated_peak, summary_line)
    - new_events: list of (priority_int, tag, detail_str)
    - mark_keys: 本次推送成功后写入去重锁的 key 列表
    """
    cost = v98.to_float(item.get("hold_cost"), 0.0)
    dd_limit = round(min(max(v98.to_float(item.get("hold_dd_pct"), 3.5), 1.0), 15.0), 1)
    hold_date = str(item.get("hold_date") or "").strip()
    prev_peak = v98.to_float(item.get("hold_peak"), cost)

    price = float(q["close"])
    prev_c = float(q["prev_close"])
    high_p = float(q["high"])
    low_p = float(q["low"])
    open_p = float(q["open"])
    vol = float(q["vol"])
    amt = float(q["amount"])

    pct = ((price - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
    open_pct = ((open_p - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
    pnl = (price - cost) / cost * 100.0

    # 分时均价校验
    raw_vwap = (amt / (vol * 100.0)) if (vol > 0 and amt > 0) else -1.0
    if low_p * 0.99 <= raw_vwap <= high_p * 1.01:
        vwap = raw_vwap
    else:
        vwap = (open_p + high_p + low_p + price) / 4.0
    vwap_hold = (price >= vwap)

    # 涨停/炸板精确判定
    zt_p = float(q.get("zt_price") or 0.0)
    if zt_p <= 0 and prev_c > 0:
        zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    is_zt = (zt_p > 0) and (price >= zt_p - 1e-4) and (abs(price - high_p) < 1e-4)
    is_bomb = (zt_p > 0) and (high_p >= zt_p - 1e-4) and (price < zt_p - 1e-4)

    # 最高价更新：建仓次日及之后允许使用当日最高价，建仓当日仅用当前现价防误计买入前冲高
    bought_earlier = bool(hold_date and trade_date and hold_date < trade_date)
    cand_peak = max(cost, prev_peak, price, high_p if bought_earlier else price)
    peak = round(cand_peak, 3)

    peak_pnl = (peak - cost) / cost * 100.0
    dd_from_peak = max(0.0, (peak - price) / peak * 100.0) if peak > 0 else 0.0
    trail_px = round(peak * (1.0 - dd_limit / 100.0), 2)

    # 提取结构止损位与高抛位（优先 docs/data.json，次选 stock_pool.json）
    p_stop = v98.to_float((ref_row or {}).get("price_stop"), 0.0)
    if p_stop <= 0:
        p_stop = v98.to_float(item.get("def_price"), 0.0)
    p_sell = v98.to_float((ref_row or {}).get("price_sell"), 0.0)
    if p_sell <= 0:
        p_sell = v98.to_float(item.get("res_price"), 0.0)

    new_events = []
    mark_keys = []

    def _add(key, prio, tag, msg, also_mark=()):
        if key in sent_set:
            return
        new_events.append((prio, tag, msg))
        mark_keys.append(key)
        for ak in also_mark:
            mark_keys.append(ak)

    # 1) 集合竞价低开核按钮 / 盘中急跌预警
    if time_phase == "CALL_AUCTION" and open_pct <= -3.5:
        _add(
            "AUCTION_NUKE", 100, "🚨 9:25竞价核按",
            f"集合竞价低开 `{open_pct:+.2f}%`（现 `{price:.2f}`），开盘反抽不过均价立刻止损/锁利！"
        )
    elif time_phase != "CALL_AUCTION" and pct <= -5.5 and (not vwap_hold):
        _add(
            "INTRADAY_CRASH", 95, "🚨 盘中急跌破均",
            f"今日大跌 `{pct:+.2f}%` 且压在分时均价 `{vwap:.2f}` 下方，注意防范踩踏！"
        )

    # 2) 跌破结构止损位 / -5%与-8%硬止损
    if p_stop > 0 and price < p_stop and (not is_zt):
        _add(
            "STOP_LOSS", 92, f"🚨 跌破止损位({p_stop:.2f})",
            f"现价 `{price:.2f}` 已破结构止损 `{p_stop:.2f}`（总盈亏 `{pnl:+.2f}%`），按纪律离场不死扛！"
        )

    if pnl <= -8.0:
        _add(
            "HARD_LOSS_8", 98, "🛑 触发-8%深亏红线",
            f"总浮亏已达 `{pnl:+.2f}%`（成本 `{cost:.2f}` / 现 `{price:.2f}`），严防深套立刻处置！",
            also_mark=("HARD_LOSS_5",)
        )
    elif pnl <= -5.0:
        _add(
            "HARD_LOSS_5", 90, "🛑 触及-5%硬止损",
            f"总浮亏 `{pnl:+.2f}%`（成本 `{cost:.2f}` / 现 `{price:.2f}`），严控单笔最大亏损！"
        )

    # 3) 高水位移动回撤线（浮盈曾 >= 4% 激活；深化 +2% 触发二次升级提醒）
    if peak_pnl >= 4.0 and (not is_zt):
        if dd_from_peak >= dd_limit + 2.0:
            _add(
                "TRAIL_DD_2", 88, f"⚠️ 回撤扩大(-{dd_from_peak:.1f}%)",
                f"较最高点 `{peak:.2f}` 已深撤 `-{dd_from_peak:.1f}%`（早破回撤线 `{trail_px:.2f}`），剩余浮盈 `{pnl:+.2f}%`，果断落袋！",
                also_mark=("TRAIL_DD",)
            )
        elif dd_from_peak >= dd_limit:
            _add(
                "TRAIL_DD", 85, f"⚠️ 触及回撤线(-{dd_from_peak:.1f}%)",
                f"最高 `{peak:.2f}`(曾盈`+{peak_pnl:.1f}%`) 现回落至 `{price:.2f}`（破 `{trail_px:.2f}`），锁定剩余 `{pnl:+.2f}%` 利润！"
            )

    # 4) 保本底线（曾浮盈 >= 5% 后绝不允许盈利变亏损）
    if peak_pnl >= 5.0 and pnl <= 0.5 and (not is_zt):
        _add(
            "BREAKEVEN", 86, "🛡️ 触及保本底线",
            f"最高曾浮盈 `+{peak_pnl:.1f}%`，现已回吐至成本 `{cost:.2f}` 附近（`{pnl:+.2f}%`），严禁盈利变亏损！"
        )

    # 5) 涨停封板 / 涨停炸板
    if is_bomb:
        _add(
            "ZT_BOMB", 84, "💥 涨停炸板预警",
            f"触及涨停 `{zt_p:.2f}` 后炸板回落至 `{price:.2f}`（`{pct:+.2f}%`），破分时均价 `{vwap:.2f}` 优先兑现！"
        )
    elif is_zt:
        _add(
            "ZT_LOCKED", 75, "🚀 涨停封板",
            f"已封涨停 `{price:.2f}`（总浮盈 `{pnl:+.2f}%`），封死继续格局，盯紧炸板破均价撤！"
        )

    # 6) 冲高触及结构高抛压力位 / 高浮盈破均价
    if p_sell > 0 and price >= p_sell * 0.992 and (not is_zt):
        _add(
            "HIT_SELL", 78, f"💰 触及高抛位({p_sell:.2f})",
            f"现价 `{price:.2f}`（总浮盈 `{pnl:+.2f}%`）已抵结构强压 `{p_sell:.2f}`，可先分批止盈一半，剩仓守回撤线 `{trail_px:.2f}`！"
        )

    if pnl >= 8.0 and (not vwap_hold) and (not is_zt) and time_phase != "CALL_AUCTION":
        _add(
            "HIGH_PNL_BREAK_VWAP", 80, "💰 高浮盈破分时均价",
            f"总浮盈 `+{pnl:.2f}%` 但现价 `{price:.2f}` 已破分时均价 `{vwap:.2f}`，防冲高回落先锁利！"
        )

    # 7) 上涨里程碑阶梯提醒（只报当前最高未报档，避免跳空大涨连发两条）
    milestones = [
        (20.0, "MS_20", "🎉 浮盈突破+20%", "大幅盈利！建议逢高分批落袋，并将移动回撤线收紧保利"),
        (15.0, "MS_15", "🎉 浮盈突破+15%", "利润丰厚！可先兑现部分仓位，余仓紧盯移动回撤线"),
        (10.0, "MS_10", "📈 浮盈突破+10%", "主升兑现区！建议冲高分批减半，余仓守回撤线格局"),
        (5.0, "MS_5", "📈 浮盈突破+5%", f"已脱离成本区！建议立刻将止损底线上移至成本 `{cost:.2f}` 保本"),
    ]
    for idx_m, (th, m_key, m_tag, m_tip) in enumerate(milestones):
        if pnl >= th:
            if m_key not in sent_set:
                lower_keys = [x[1] for x in milestones[idx_m + 1:]]
                _add(
                    m_key, 70, m_tag,
                    f"现价 `{price:.2f}`（今日 `{pct:+.2f}%` / 总盈 `+{pnl:.2f}%`），{m_tip}（当前回撤线 `{trail_px:.2f}`）。",
                    also_mark=lower_keys
                )
            break

    summary_line = (
        f"**{q['name']}({item['code']})** 现 `{price:.2f}`(`{pct:+.2f}%`) | 成本 `{cost:.2f}` | 盈亏 **`{pnl:+.2f}%`** | "
        f"最高 `{peak:.2f}` · 回撤线 `{trail_px:.2f}`(-{dd_limit}%) | 止损 `{p_stop:.2f if p_stop > 0 else 0:.2f}`"
    )
    return new_events, mark_keys, peak, summary_line


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")
    from_open = v98.calc_from_open(now_bj)

    # 定时任务仅在交易时段窗口运行（手动触发可随时测连通）
    if EVENT_NAME == "schedule" and (not is_in_trade_session(now_bj)):
        print(f"当前北京时间 {now_str} 不在 A 股交易巡检窗口，静默退出。", flush=True)
        return

    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []

    holdings = [x for x in pool if v98.to_float(x.get("hold_cost"), 0.0) > 0]
    if not holdings:
        print("当前 stock_pool.json 中暂无已录入成本的持仓股，静默退出。", flush=True)
        return

    # 1 次极速批量请求拿到上证指数（校验是否交易日）+ 全部持仓股实时行情
    syms = ["sh000001"] + [v98.code_to_symbol(x["code"]) for x in holdings]
    qt_map = v98.fetch_qt_batch(syms)
    sh_q = qt_map.get("sh000001")
    if not sh_q or not sh_q.get("date"):
        print("获取实时行情失败，退出。", flush=True)
        return

    trade_date = sh_q["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})休市（最新行情日 {trade_date}），静默退出。", flush=True)
        return

    is_live = (trade_date == today_str) and (0 <= from_open < 240)
    time_phase = v98.get_time_phase(is_live, from_open)
    ref_map = build_tech_ref_map()

    # 读取当日防刷屏去重状态（跨日自动清空）
    state = load_json(STATE_FILE, {})
    if state.get("date") != trade_date:
        state = {"date": trade_date, "sent": {}}
    sent_map = state.get("sent") or {}

    all_alert_blocks = []
    pending_marks = {}
    all_summaries = []
    pool_dirty = False
    max_prio = 0

    for item in holdings:
        code = str(item["code"]).strip()
        q = qt_map.get(v98.code_to_symbol(code))
        if not q:
            continue

        sent_set = set(sent_map.get(code) or [])
        events, mark_keys, new_peak, sum_line = evaluate_holding_events(
            item, q, ref_map.get(code), trade_date, time_phase, sent_set
        )
        all_summaries.append(sum_line)

        old_peak = v98.to_float(item.get("hold_peak"), 0.0)
        if new_peak > old_peak + 1e-4 or item.get("hold_peak") is None:
            item["hold_peak"] = new_peak
            if not item.get("hold_date"):
                item["hold_date"] = trade_date
            pool_dirty = True

        if events:
            events.sort(key=lambda x: x[0], reverse=True)
            if events[0][0] > max_prio:
                max_prio = events[0][0]
            pending_marks[code] = sorted(sent_set.union(mark_keys))
            block = [f"#### {q['name']}({code})"]
            for _, tag, msg in events:
                block.append(f"- **{tag}**：{msg}")
            all_alert_blocks.append("\n".join(block))

    # 最高价推高后立刻回写 stock_pool.json，确保持续记住历史高水位
    if pool_dirty:
        save_json(POOL_FILE, pool)
        print("已将刷新后的持仓最高价(hold_peak)写回 stock_pool.json。", flush=True)

    pages_url = get_pages_url()
    link_line = f"\n\n🌐 **[点此打开 V10.3 持仓终端查看详情]({pages_url})**" if pages_url else ""

    if all_alert_blocks:
        urgent_icon = "🚨" if max_prio >= 85 else ("💰" if max_prio >= 75 else "📈")
        title = f"{urgent_icon} 盯盘持仓异动({len(all_alert_blocks)}只) {now_str}"
        md_lines = [
            f"### {urgent_icon} 盯盘持仓守护警报（{now_str}）",
            f"> 仅监控已录入持仓（共 `{len(holdings)}` 只）｜本次触发 `{len(all_alert_blocks)}` 只新提醒",
            "",
            "\n\n".join(all_alert_blocks),
            link_line,
        ]
        md_text = "\n".join(md_lines)
        print("\n" + md_text + "\n", flush=True)
        if send_notifications(title, md_text):
            for c, keys in pending_marks.items():
                sent_map[c] = keys
            state["sent"] = sent_map
            save_json(STATE_FILE, state)
            print("✅ 持仓警报已确认送达并写入当日防刷屏状态锁。", flush=True)
        else:
            print("⚠️ 推送未确认送达，保留未锁定状态以便下次巡检补发。", flush=True)
    else:
        print(f"✅ 持仓巡检平稳（{now_str}，监控 {len(holdings)} 只持仓，无新报警触发）。", flush=True)
        if SEND_HEARTBEAT:
            title = f"🛡️ 盯盘持仓测试巡检({len(holdings)}只) {now_str}"
            md_text = (
                f"### 🛡️ 盯盘持仓守护测试巡检（{now_str}）\n\n"
                f"> 当前共守护 `{len(holdings)}` 只持仓股，暂无触发止损/回撤/里程碑警报：\n\n"
                + "\n".join(f"- {s}" for s in all_summaries)
                + link_line
            )
            send_notifications(title, md_text)


if __name__ == "__main__":
    main()