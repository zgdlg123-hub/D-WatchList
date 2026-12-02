import json
import math
import os
import re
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
ENABLE_BUY_ALERTS = v98.env_flag("ENABLE_BUY_ALERTS", True)
BUY_ALERT_TOP_N = int(os.environ.get("BUY_ALERT_TOP_N", "3") or "3")

V156_BUY_POOLS = ("LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK", "GAP_BREAK")
POOL_CN = {
    "LOW_QI": "👑低灯启",
    "DI_TO_QI": "🔥底→启",
    "KW_RES": "⚡提纯共振",
    "BOX_BREAK": "📦箱体倍阳",
    "GAP_BREAK": "⚡突破缺口",
}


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


def parse_lw_to_wan(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0))
    return num * 10000.0 if "亿" in s else num


def is_in_trade_session(now_bj):
    """覆盖 9:24-11:36 与 12:59-15:06（预留 GitHub Actions 定时排队缓冲）"""
    hm = now_bj.hour * 60 + now_bj.minute
    return (9 * 60 + 24 <= hm <= 11 * 60 + 36) or (12 * 60 + 59 <= hm <= 15 * 60 + 6)


def send_notifications(title: str, md_text: str) -> bool:
    """发送钉钉/PushPlus；负责 V15.6 全天持仓卖点守护 + T+1 黄金买点提醒"""
    if not DING_WEBHOOK and not PUSHPLUS_TOKEN:
        print("⚠️ 未配置 DING_WEBHOOK 或 PUSHPLUS_TOKEN，仅输出日志不推送。", flush=True)
        return False
    delivered = False
    if DING_WEBHOOK:
        try:
            body = md_text if "盯盘" in md_text else ("【盯盘买卖守护】\n\n" + md_text)
            t_safe = title if "盯盘" in title else f"盯盘买卖｜{title}"
            resp = requests.post(
                DING_WEBHOOK,
                json={"msgtype": "markdown", "markdown": {"title": t_safe, "text": body}},
                timeout=12,
            )
            j = resp.json() if resp.content else {}
            print("钉钉买卖推送返回：", resp.status_code, j, flush=True)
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
            print("PushPlus推送返回：", resp.status_code, j, flush=True)
            if resp.status_code == 200 and j.get("code") == 200:
                delivered = True
        except Exception as e:
            print("PushPlus推送异常：", e, flush=True)
    return delivered


def build_tech_ref_and_sh_ctx(sh_q):
    """读取 docs/data.json 结构位、广度总闸，并拉取上证近35日K线计算真实交易日与20日线状态"""
    data = load_json(DATA_FILE, {})
    ref_map = {}
    for r in (data.get("rows") or []):
        c = str(r.get("code", "")).strip()
        if c:
            ref_map[c] = r
    mb = data.get("market_breadth") if isinstance(data.get("market_breadth"), dict) else {}
    trade_dates = []
    sh_bull20 = bool(data.get("sh_bull20", True))
    sh_ma20 = v98.to_float(data.get("sh_ma20"), 0.0)
    try:
        sh_df = v98.fetch_qq_kline("sh000001", days=35, qfq=False)
        if not sh_df.empty:
            trade_dates = [str(d) for d in sh_df["date"].tolist()]
            closes = [float(x) for x in sh_df["close"].tolist()]
            if sh_q and sh_q.get("date") and float(sh_q.get("close") or 0) > 0:
                qd = str(sh_q["date"])
                qc = float(sh_q["close"])
                if trade_dates and trade_dates[-1] == qd:
                    closes[-1] = qc
                elif not trade_dates or qd > trade_dates[-1]:
                    trade_dates.append(qd)
                    closes.append(qc)
            if len(closes) >= 20:
                sh_ma20 = round(sum(closes[-20:]) / 20.0, 2)
                sh_bull20 = bool(closes[-1] >= sh_ma20)
    except Exception:
        pass
    return ref_map, trade_dates, sh_bull20, sh_ma20, mb


def inspect_holding_bad_tags(item, q, idx_map, is_live, from_open):
    """
    V15.6 持仓专属提纯差词雷达（仅对已录入持仓的少数几只股票拉近 100 日 K 线实时核算）：
    - 红牌差词：💣雷(72.5%逃顶) / 🟣落(74.7%逃顶) / 🟢破(63.3%逃顶)
    - 黄牌差词：🩵撤（浮亏单发防守清仓、浮盈单发黄牌观察）
    """
    try:
        df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=100, qfq=True)
        if df.empty or len(df) < 62:
            return [], []
        qd = q.get("date")
        if qd:
            live_row = {
                "date": qd, "open": q["open"], "high": q["high"], "low": q["low"],
                "close": q["close"], "vol": q["vol"], "amount": q["amount"],
                "turn_hist": q["turnover"] if q["turnover"] > 0 else float("nan"),
            }
            if df["date"].iloc[-1] == qd:
                for k, v in live_row.items():
                    df.iloc[-1, df.columns.get_loc(k)] = v
            elif qd > df["date"].iloc[-1]:
                df = v98.pd.concat([df, v98.pd.DataFrame([live_row])], ignore_index=True)
        peer_name, peer_map = v98.get_peer_benchmark(float(q.get("float_mv") or 50.0), days=120)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=q["capital"], is_valid_mb=True, is_live_intraday=is_live,
            from_open=from_open, has_real_amount=has_real_amt, chip_lookback=100,
        )
        return v98.calc_bad_tags(s, s["n"] - 1)
    except Exception:
        return [], []


def calc_hold_trade_days(hold_date, trade_date, trade_dates):
    """精确计算从起始日到当前交易日经过的真实交易天数（0=当日，1=T+1，2=T+2）"""
    if not hold_date or not trade_date or hold_date >= trade_date:
        return 0
    if trade_dates:
        cnt = sum(1 for d in trade_dates if hold_date < d <= trade_date)
        if cnt > 0:
            return cnt
    try:
        d0 = v98.datetime.date.fromisoformat(hold_date[:10])
        d1 = v98.datetime.date.fromisoformat(trade_date[:10])
        gap = max(1, (d1 - d0).days)
        return min(gap, 2 if gap >= 2 else 1)
    except Exception:
        return 1


def _is_lw_trap(ref_row):
    if not isinstance(ref_row, dict):
        return False
    mp = parse_lw_to_wan(ref_row.get("lw_mingpan"))
    ap = parse_lw_to_wan(ref_row.get("lw_anpan"))
    return (mp is not None and ap is not None and mp > 0 and ap < 0)


def collect_t1_buy_candidates(pool, ref_map, trade_date, trade_dates, top_n=3):
    """
    筛选今日处于「T+1 温和低吸窗口」的 V15.6 王牌标的（绝不重复监控已持仓股，自动过滤亏损/排雷/老王诱多）
    """
    cands = []
    for item in pool:
        if v98.to_float(item.get("hold_cost"), 0.0) > 0:
            continue
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        sig_pool = str(item.get("signal_pool") or "").strip()
        sig_date = str(item.get("signal_date") or "").strip()
        if sig_pool not in V156_BUY_POOLS or not sig_date:
            continue
        if calc_hold_trade_days(sig_date, trade_date, trade_dates) != 1:
            continue
        ref_row = ref_map.get(code) or {}
        if bool(ref_row.get("is_loss")) or bool(ref_row.get("has_fatal_risk")):
            continue
        if _is_lw_trap(ref_row):
            continue
        buy_rk = int(ref_row.get("buy_rank") or 0)
        v156_sc = v98.to_float(ref_row.get("v156_score"), 0.0)
        rk_sc = v98.to_float(ref_row.get("rank_score"), v98.to_float(item.get("signal_score"), 50.0))
        cands.append((
            1 if (1 <= buy_rk <= 2) else 0,
            v156_sc,
            rk_sc,
            item,
        ))
    cands.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    return [x[3] for x in cands[:max(1, int(top_n))]]


def evaluate_buy_point_events(item, q, ref_row, trade_date, time_phase, now_bj, sent_set, rank_idx=1):
    """
    V15.6 买法2「次日温和绿盘低吸(-1.5%)」全天自动买点监测引擎：
    - 严守黄金开盘窗：今日开盘必须在昨收 -3.0% ~ +1.0% 之间（低开<-3%核按放弃，高开>+1%砸回盲测大亏坚决放弃！）
    - 9:25 竞价期：若开盘合格，推 1 条「竞价合格·可挂-1.5%买单」
    - 9:30~14:55 盘中：现价温和回踩至昨收 -1.5% 绿买区且未破 -3.5% 红线、未急跌崩盘，推 1 条「🟢 买点触发」
    - 低灯启专属彩蛋：若进一步回踩至 -2.0% 深绿区且未破红线，补推 1 条深绿黄金坑提示
    """
    code = str(item.get("code") or "").strip()
    sig_pool = str(item.get("signal_pool") or "").strip()
    sig_word = str(item.get("signal_word") or POOL_CN.get(sig_pool, sig_pool))
    sig_close = v98.to_float(item.get("signal_close"), 0.0)
    if sig_close <= 0:
        sig_close = v98.to_float((ref_row or {}).get("signal_close"), 0.0)
    if sig_close <= 0:
        sig_close = float(q.get("prev_close") or 0.0)
    if sig_close <= 0:
        return [], [], ""

    price = float(q["close"])
    open_p = float(q["open"])
    high_p = float(q["high"])
    low_p = float(q["low"])
    vol = float(q["vol"])
    amt = float(q["amount"])

    open_pct = (open_p - sig_close) / sig_close * 100.0
    cur_pct = (price - sig_close) / sig_close * 100.0
    dip15 = round(sig_close * 0.985, 2)
    dip20 = round(sig_close * 0.980, 2)
    sig_stop = v98.to_float(item.get("signal_stop"), 0.0)
    stop_line = round(max(sig_stop if sig_stop < dip15 * 0.99 else 0.0, dip15 * 0.965), 2)
    split25 = round(dip15 * 1.025, 2)
    be_px = round(dip15 * 1.002, 2)
    lock5_px = round(dip15 * 1.050, 2)

    raw_vwap = (amt / (vol * 100.0)) if (vol > 0 and amt > 0) else -1.0
    vwap = raw_vwap if (low_p * 0.99 <= raw_vwap <= high_p * 1.01) else (open_p + high_p + low_p + price) / 4.0

    new_events = []
    mark_keys = []

    def _add(key, prio, tag, msg):
        if key in sent_set:
            return
        new_events.append((prio, tag, msg))
        mark_keys.append(key)

    v156_sc = v98.to_float((ref_row or {}).get("v156_score"), 0.0)
    sc_txt = f" · V15评{v156_sc:.0f}{'★' if v156_sc >= 72 else ''}" if v156_sc > 0 else ""
    pool_lbl = f"{POOL_CN.get(sig_pool, sig_pool)}[{sig_word}]"

    # 硬过滤：低开<-3.0%核按 或 高开>+1.0%砸盘陷阱 -> 坚决不推买点！
    if open_pct < -3.0:
        status_txt = f"低开{open_pct:+.1f}%<-3%已过滤"
        return [], [], f"**{q['name']}({code})** [{pool_lbl}] {status_txt}"
    if open_pct > 1.0:
        status_txt = f"高开{open_pct:+.1f}%>+1%已过滤(禁接砸)"
        return [], [], f"**{q['name']}({code})** [{pool_lbl}] {status_txt}"

    # 1) 9:25 集合竞价黄金开盘窗预报
    if time_phase == "CALL_AUCTION":
        extra_d20 = f"（低灯启可分批挂深绿-2% `{dip20:.2f}`）" if sig_pool == "LOW_QI" else ""
        _add(
            "BUY_AUCTION_OK", 76, f"🔔 9:25竞价落入黄金窗(Top{rank_idx}{sc_txt})",
            f"形态 `{pool_lbl}`，竞价开盘 `{open_pct:+.2f}%`（现 `{open_p:.2f}`）完美落入 `-3.0%~+1.0%` 窗！可在券商挂 **-1.5% 绿吸单 `{dip15:.2f}`**{extra_d20}，同步设止损 `{stop_line:.2f}`。"
        )
    # 2) 盘中实时回踩 -1.5% 温和绿买区触发
    elif time_phase in ("EARLY_BAN", "INTRADAY", "TAIL_CONFIRM"):
        safe_drop = (price >= stop_line) and (cur_pct > -4.8)
        if safe_drop and (price <= dip15 * 1.006):
            _add(
                "BUY_DIP15_HIT", 88, f"🟢 买点触发·已入-1.5%绿买区(Top{rank_idx}{sc_txt})",
                f"形态 `{pool_lbl}`，开盘 `{open_pct:+.2f}%` 合格，现价 **`{price:.2f}`(`{cur_pct:+.2f}%`)** 已精准回踩绿吸位 **`{dip15:.2f}`**（分时均 `{vwap:.2f}`）！"
                f"确认分时缩量企稳、非放巨量跳水且老王无出货即可分仓低吸(25%)；买后死守红线 `{stop_line:.2f}`，方案A冲 `{split25:.2f}`(+2.5%)卖半 / 方案B冲+3.5%保本(`{be_px:.2f}`)·冲+6%锁+5%(`{lock5_px:.2f}`)。"
            )
        if sig_pool == "LOW_QI" and safe_drop and (price <= dip20 * 1.004):
            _add(
                "BUY_DIP20_HIT", 89, f"💎 低灯启触发-2.0%深绿黄金坑(Top{rank_idx}{sc_txt})",
                f"👑 头牌低灯启已回踩至深绿 `-2.0%`（现 **`{price:.2f}`** / 锚点 `{dip20:.2f}`，2年盲测卖法8均益 `+2.64%`）！未放巨量砸穿 `{stop_line:.2f}` 可分批低吸。"
            )

    summary = f"**{q['name']}({code})** [{pool_lbl}] 开`{open_pct:+.1f}%` 现`{price:.2f}`(`{cur_pct:+.1f}%`) · 绿吸`{dip15:.2f}` · 止损`{stop_line:.2f}`"
    return new_events, mark_keys, summary


def evaluate_holding_events(item, q, ref_row, trade_date, time_phase, now_bj, hold_days, sent_set, bad_red=None, bad_yellow=None):
    """
    V15.6 冠军「卖法8·2日保本移动止盈 + 方案A分批提示 + 提纯差词雷达」持仓守护状态机
    """
    cost = v98.to_float(item.get("hold_cost"), 0.0)
    dd_limit = round(min(max(v98.to_float(item.get("hold_dd_pct"), 3.5), 1.0), 15.0), 1)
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
    pnl = (price - cost) / max(cost, 1e-6) * 100.0
    raw_vwap = (amt / (vol * 100.0)) if (vol > 0 and amt > 0) else -1.0
    if low_p * 0.99 <= raw_vwap <= high_p * 1.01:
        vwap = raw_vwap
    else:
        vwap = (open_p + high_p + low_p + price) / 4.0
    vwap_hold = (price >= vwap)
    zt_p = float(q.get("zt_price") or 0.0)
    if zt_p <= 0 and prev_c > 0:
        zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    is_zt = (zt_p > 0) and (price >= zt_p - 1e-4) and (abs(price - high_p) < 1e-4)
    is_bomb = (zt_p > 0) and (high_p >= zt_p - 1e-4) and (price < zt_p - 1e-4)
    bought_earlier = hold_days >= 1
    cand_peak = max(cost, prev_peak, price, high_p if bought_earlier else price)
    peak = round(cand_peak, 3)
    peak_pnl = (peak - cost) / max(cost, 1e-6) * 100.0
    dd_from_peak = max(0.0, (peak - price) / peak * 100.0) if peak > 0 else 0.0
    trail_px = round(peak * (1.0 - dd_limit / 100.0), 2)
    stop35_px = round(cost * 0.965, 2)
    be_px = round(cost * 1.002, 2)
    lock5_px = round(cost * 1.050, 2)
    p_stop = v98.to_float((ref_row or {}).get("price_stop"), 0.0)
    if p_stop <= 0:
        p_stop = v98.to_float(item.get("def_price"), 0.0)
    new_events = []
    mark_keys = []

    def _add(key, prio, tag, msg, also_mark=()):
        if key in sent_set:
            return
        new_events.append((prio, tag, msg))
        mark_keys.append(key)
        for ak in also_mark:
            mark_keys.append(ak)

    pa_tag = f"T+{hold_days}蓝区持有" if hold_days > 0 else "T+0建仓日"
    # 1) 9:25 竞价核按 / 盘中急跌破均
    if time_phase == "CALL_AUCTION" and open_pct <= -3.5:
        pa_tag = "竞价核按"
        _add(
            "AUCTION_NUKE", 100, "🚨 9:25竞价核按",
            f"集合竞价低开 `{open_pct:+.2f}%`（现 `{price:.2f}`），开盘反抽不过均价立刻止损/锁利！"
        )
    elif time_phase != "CALL_AUCTION" and pct <= -5.5 and (not vwap_hold):
        pa_tag = "急跌破均"
        _add(
            "INTRADAY_CRASH", 96, "🚨 盘中急跌破均",
            f"今日大跌 `{pct:+.2f}%` 且压在分时均价 `{vwap:.2f}` 下方，防范踩踏立刻处置！"
        )
    # 2) 红止损区：-3.5% / 深亏 -5.5% / 结构止损位
    if pnl <= -5.5:
        pa_tag = "触-5.5%红线"
        _add(
            "HARD_LOSS_55", 98, "🛑 触发-5.5%深亏红线",
            f"总浮亏已达 `{pnl:+.2f}%`（成本 `{cost:.2f}` / 现 `{price:.2f}`），绝不扛成深套立刻清仓！",
            also_mark=("V14_STOP_35",)
        )
    elif pnl <= -3.5 and (not is_zt):
        pa_tag = "触-3.5%紧止损"
        _add(
            "V14_STOP_35", 95, "🔴 触发V15.6紧止损(-3.5%)",
            f"总浮亏 `{pnl:+.2f}%` 已破V15.6红线 `{stop35_px:.2f}`（成本 `{cost:.2f}` / 现 `{price:.2f}`），按卖法8纪律截断亏损立刻认错！"
        )
    if p_stop > 0 and price < p_stop and (not is_zt):
        pa_tag = "破结构止损"
        _add(
            "STOP_LOSS", 93, f"🔴 跌破结构止损({p_stop:.2f})",
            f"现价 `{price:.2f}` 已破结构红线 `{p_stop:.2f}`（总盈亏 `{pnl:+.2f}%`），按纪律离场不死扛！"
        )
    # 3) 橙卖区核心：卖法8保本移动止盈 + 方案A +2.5% 分批提示
    if peak_pnl >= 6.0 and (not is_zt):
        if pnl <= 5.0:
            pa_tag = "移动锁利+5%"
            _add(
                "V14_TRAIL_LOCK5", 92, "🟠 触发V15.6移动锁利(+5%)",
                f"最高曾浮盈 `+{peak_pnl:.1f}%`（最高 `{peak:.2f}`），现回落至 `{price:.2f}`（总盈 `{pnl:+.2f}%`），已触 `{lock5_px:.2f}` 移动锁利线，果断落袋吃大肉！",
                also_mark=("V14_ARM_6",)
            )
        else:
            pa_tag = "主升移动锁利中"
            _add(
                "V14_ARM_6", 82, "🔥 浮盈破+6%·已挂+5%移动锁利",
                f"现价 `{price:.2f}`（总盈 `+{pnl:.2f}%`），卖法8不设天花板让利润奔跑！下方移动锁利线已抬至 `{lock5_px:.2f}`（+5%），不破继续拿！"
            )
    elif peak_pnl >= 3.5 and (not is_zt):
        if pnl <= 0.2:
            pa_tag = "触保本底线"
            _add(
                "V14_BREAKEVEN", 91, "🛡️ 触发V15.6保本线(+0.2%)",
                f"此前最高曾盈 `+{peak_pnl:.1f}%`（`{peak:.2f}`），现回吐至保本线 `{be_px:.2f}` 附近（总盈 `{pnl:+.2f}%`），严禁盈利变亏损立刻保本清仓！"
            )
        else:
            pa_tag = "已激活保本防线"
            _add(
                "V14_ARM_BE", 74, "🛡️ 浮盈曾超+3.5%·方案B保本线已激活",
                f"最高已达 `{peak:.2f}`（曾盈 `+{peak_pnl:.1f}%`），方案B(卖法8)不急着小赚卖飞！防守底线已抬至保本位 `{be_px:.2f}`（+0.2%），冲+6%启动+5%移动锁利。"
            )
    elif peak_pnl >= 2.5 and (not is_zt):
        pa_tag = "触+2.5%分批位"
        split25_px = round(cost * 1.025, 2)
        _add(
            "V156_SPLIT_25", 72, "🟡 浮盈触+2.5%（方案A卖半 / 方案B继续格局）",
            f"现价 `{price:.2f}`（总盈 `{pnl:+.2f}%`，已触 `{split25_px:.2f}`）：**方案A(高胜率67%·卖6)**可先卖半落袋、余半次日保本；**方案B(默认卖法8)**继续格局等+3.5%保本/冲+6%！"
        )
    # 3.5) V15.5 提纯差词实时红/黄牌报警
    red_list = list(bad_red or [])
    yel_list = list(bad_yellow or [])
    if red_list and (not is_zt):
        r_str = "/".join(red_list)
        pa_tag = f"红牌差词[{r_str}]"
        _add(
            f"V156_BAD_RED_{'_'.join(red_list)}", 94, f"🚨 触发V15.5提纯红牌差词【{r_str}】",
            f"日线/盘口实时触发高准度逃顶字【{r_str}】（现 `{price:.2f}` / 盈亏 `{pnl:+.2f}%`），按V15.6风控纪律优先清仓避大坑！"
        )
    elif yel_list and (not is_zt):
        if pnl < 0.0:
            pa_tag = "浮亏见撤·防守"
            _add(
                "V156_BAD_CHE_LOSS", 85, "🟠 浮亏触发【撤】·资金断流防守",
                f"当前处于浮亏状态（`{pnl:+.2f}%`）且触发资金断流【撤】，未脱离成本区极易转弱，建议优先减仓/防守退出！"
            )
        else:
            _add(
                "V156_BAD_CHE_WIN", 68, "🟡 浮盈见【撤】·黄牌观察(勿盲卖飞)",
                f"当前已浮盈 `{pnl:+.2f}%` 出现【撤】，按V15.6分层纪律先不盲目卖飞，紧盯分时均价 `{vwap:.2f}` 与保本线即可。"
            )
    # 4) 常规高水位移动回撤兜底
    if peak_pnl >= 8.0 and dd_from_peak >= dd_limit and (not is_zt):
        pa_tag = "高位回撤锁利"
        _add(
            "TRAIL_DD", 89, f"🟠 高位回撤锁利(-{dd_from_peak:.1f}%)",
            f"最高 `{peak:.2f}`（曾盈 `+{peak_pnl:.1f}%`）现回落破回撤线 `{trail_px:.2f}`，立刻锁定剩余 `+{pnl:.2f}%` 大肉！"
        )
    # 5) 涨停封板 / 炸板 / 炸板回封
    if is_bomb:
        pa_tag = "涨停炸板"
        _add(
            "ZT_BOMB", 88, "💥 涨停炸板预警",
            f"触及涨停 `{zt_p:.2f}` 后炸板回落至 `{price:.2f}`（总盈 `{pnl:+.2f}%`），跌破分时均价 `{vwap:.2f}` 优先兑现！"
        )
    elif is_zt:
        pa_tag = "涨停封板·格局"
        if "ZT_BOMB" in sent_set:
            _add(
                "ZT_RESEAL", 80, "🔥 炸板回封涨停",
                f"分歧换手后重新封死涨停 `{price:.2f}`（总盈 `{pnl:+.2f}%`），承接极强继续格局！"
            )
        else:
            _add(
                "ZT_LOCKED", 78, "🚀 涨停封板",
                f"已封涨停 `{price:.2f}`（总盈 `{pnl:+.2f}%`），封死继续格局，不提前卖飞！"
            )
    # 6) V15.6 智能 T+2 尾盘闭环提醒（14:45，未封涨停）
    hm = now_bj.hour * 60 + now_bj.minute
    pt_ref = str((ref_row or {}).get("pool_type") or item.get("signal_pool") or "")
    is_wave_pool = pt_ref in ("LOW_QI", "DI_TO_QI")
    if hold_days >= 2 and (14 * 60 + 45 <= hm <= 15 * 60 + 5) and (not is_zt):
        if is_wave_pool and hold_days == 2 and pnl >= 2.0 and (not red_list):
            pa_tag = "T+2浮盈·可保本留T+3"
            _add(
                "V14_T2_TAIL_EXIT", 84, "🟢 T+2尾盘(底启/低灯启浮盈无差词)",
                f"当前已浮盈 `+{pnl:.2f}%` 且无雷/落/破差词：按**方案B**可尾盘落袋，也可挂保本位 `{be_px:.2f}` 多留1天到 T+3 博最后一口主升！"
            )
        else:
            pa_tag = f"T+{hold_days}尾盘闭环"
            _add(
                "V14_T2_TAIL_EXIT", 87, f"🟠 T+{hold_days}尾盘闭环·按纪律清仓",
                f"已持满 `T+{hold_days}` 个交易日且尾盘未封板（现 `{price:.2f}` / 总盈 `{pnl:+.2f}%`），按V15.6卖法8「2日超短闭环」尾盘果断清仓换强！"
            )
    eff_floor = lock5_px if peak_pnl >= 6.0 else (be_px if peak_pnl >= 3.5 else max(stop35_px, p_stop if p_stop > 0 else 0.0))
    summary_line = (
        f"**{q['name']}({item['code']})** [{pa_tag}] 现 `{price:.2f}`(`{pct:+.2f}%`) | 成本 `{cost:.2f}` | 盈亏 **`{pnl:+.2f}%`** | "
        f"最高 `{peak:.2f}` · 当前防守 `{eff_floor:.2f}` | 持仓 `T+{hold_days}`"
    )
    return new_events, mark_keys, peak, summary_line


def build_tail_tomorrow_preview(ref_map, holding_codes, trade_date, now_bj, sent_map, sh_bull20, is_diverge):
    """
    14:48~15:06 推送一次「明日低吸挂单预案」（当日新出炉的 Top 1~2 王牌，明牌提示：今天尾盘不追，明早按价低吸）
    """
    hm = now_bj.hour * 60 + now_bj.minute
    if not (14 * 60 + 48 <= hm <= 15 * 60 + 6):
        return "", None
    if (not sh_bull20) or is_diverge:
        return "", None
    if "SENT" in (sent_map.get("__TAIL_PREVIEW__") or []):
        return "", None
    picks = []
    for code, r in ref_map.items():
        if code in holding_codes:
            continue
        if str(r.get("tech_date") or "") != trade_date:
            continue
        pt = str(r.get("pool_type") or "")
        if pt not in V156_BUY_POOLS:
            continue
        if bool(r.get("is_loss")) or bool(r.get("has_fatal_risk")) or _is_lw_trap(r):
            continue
        brk = int(r.get("buy_rank") or 0)
        vsc = v98.to_float(r.get("v156_score"), 0.0)
        rk = v98.to_float(r.get("rank_score"), 0.0)
        if brk in (1, 2) or vsc >= 72.0:
            picks.append((1 if brk in (1, 2) else 0, vsc, rk, code, r))
    if not picks:
        return "", None
    picks.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    lines = ["#### 📋 明日低吸挂单预案（今日尾盘绝不追 · 明早开盘-3%~+1%内挂单）"]
    for idx_p, (_, vsc, rk, code, r) in enumerate(picks[:2], start=1):
        px = v98.to_float(r.get("price"), 0.0)
        if px <= 0:
            continue
        dip15 = round(px * 0.985, 2)
        stop35 = round(dip15 * 0.965, 2)
        pt = str(r.get("pool_type") or "")
        hw = str(r.get("hit_word") or POOL_CN.get(pt, pt))
        lines.append(
            f"- **Top{idx_p} {r.get('name', code)}({code})** [{POOL_CN.get(pt, pt)}·{hw}] 收 `{px:.2f}` ｜ "
            f"明早绿吸 **`{dip15:.2f}`** ｜ 止损 `{stop35:.2f}`（V15评{vsc:.0f} / 总分{rk:.0f}）"
        )
    if len(lines) <= 1:
        return "", None
    return "\n".join(lines), "__TAIL_PREVIEW__"


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")
    from_open = v98.calc_from_open(now_bj)
    if EVENT_NAME == "schedule" and (not is_in_trade_session(now_bj)):
        print(f"当前北京时间 {now_str} 不在 A 股交易巡检窗口，静默退出。", flush=True)
        return

    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    holdings = [x for x in pool if v98.to_float(x.get("hold_cost"), 0.0) > 0]
    holding_codes = {str(x["code"]).strip() for x in holdings}

    sh_q = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    if not sh_q or not sh_q.get("date"):
        print("获取上证实时行情失败，退出。", flush=True)
        return
    trade_date = sh_q["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})休市（最新行情日 {trade_date}），静默退出。", flush=True)
        return

    is_live = (trade_date == today_str) and (0 <= from_open < 240)
    time_phase = v98.get_time_phase(is_live, from_open)
    ref_map, trade_dates, sh_bull20, sh_ma20, mb = build_tech_ref_and_sh_ctx(sh_q)
    is_diverge = bool(mb.get("is_diverge"))
    buy_gate_open = bool(ENABLE_BUY_ALERTS and sh_bull20 and (not is_diverge))

    buy_cands = collect_t1_buy_candidates(pool, ref_map, trade_date, trade_dates, top_n=BUY_ALERT_TOP_N) if buy_gate_open else []
    if (not holdings) and (not buy_cands):
        state = load_json(STATE_FILE, {})
        if state.get("date") != trade_date:
            state = {"date": trade_date, "sent": {}}
        sent_map = state.get("sent") or {}
        prev_blk, prev_key = build_tail_tomorrow_preview(ref_map, holding_codes, trade_date, now_bj, sent_map, sh_bull20, is_diverge)
        if (not prev_blk) and (not SEND_HEARTBEAT):
            print("当前无持仓且无T+1买点守护标的，静默退出。", flush=True)
            return

    watch_codes = sorted(holding_codes.union({str(x["code"]).strip() for x in buy_cands}))
    syms = ["sh000001"] + [v98.code_to_symbol(c) for c in watch_codes]
    qt_map = v98.fetch_qt_batch(syms)

    idx_map = {}
    if holdings and time_phase != "CALL_AUCTION":
        idx_map, _ = v98.build_index_map(sh_q, days=120)
        v98.preload_peer_benchmarks(days=120)

    state = load_json(STATE_FILE, {})
    if state.get("date") != trade_date:
        state = {"date": trade_date, "sent": {}}
    sent_map = state.get("sent") or {}

    sell_blocks = []
    buy_blocks = []
    pending_marks = {}
    all_summaries = []
    pool_dirty = False
    max_prio = 0

    # A) 持仓全天自动守护（卖点 / 止损 / 保本 / 锁利 / 提纯差词红黄牌）
    for item in holdings:
        code = str(item["code"]).strip()
        q = qt_map.get(v98.code_to_symbol(code))
        if not q:
            continue
        hold_date = str(item.get("hold_date") or "").strip()
        hold_days = calc_hold_trade_days(hold_date, trade_date, trade_dates)
        sent_set = set(sent_map.get(code) or [])
        bad_red, bad_yellow = inspect_holding_bad_tags(item, q, idx_map, is_live, from_open) if (time_phase != "CALL_AUCTION") else ([], [])
        events, mark_keys, new_peak, sum_line = evaluate_holding_events(
            item, q, ref_map.get(code), trade_date, time_phase, now_bj, hold_days, sent_set,
            bad_red=bad_red, bad_yellow=bad_yellow
        )
        all_summaries.append("💼 " + sum_line)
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
            block = [f"#### 💼 持仓 {q['name']}({code}) · T+{hold_days}"]
            for _, tag, msg in events:
                block.append(f"- **{tag}**：{msg}")
            sell_blocks.append("\n".join(block))

    # B) T+1 温和低吸买点全天自动监测（20日线上 + 非分化市才开启）
    for rank_i, item in enumerate(buy_cands, start=1):
        code = str(item["code"]).strip()
        q = qt_map.get(v98.code_to_symbol(code))
        if not q:
            continue
        buy_state_key = f"BUY_{code}"
        sent_set = set(sent_map.get(buy_state_key) or [])
        events, mark_keys, sum_line = evaluate_buy_point_events(
            item, q, ref_map.get(code), trade_date, time_phase, now_bj, sent_set, rank_idx=rank_i
        )
        if sum_line:
            all_summaries.append("🎯 " + sum_line)
        if events:
            events.sort(key=lambda x: x[0], reverse=True)
            if events[0][0] > max_prio:
                max_prio = events[0][0]
            pending_marks[buy_state_key] = sorted(sent_set.union(mark_keys))
            block = [f"#### 🟢 买点 {q['name']}({code}) · T+1守护 Top{rank_i}"]
            for _, tag, msg in events:
                block.append(f"- **{tag}**：{msg}")
            buy_blocks.append("\n".join(block))

    # C) 14:48~15:06 明日低吸预案（当日新出炉 Top 1~2，提醒明天按价低吸）
    prev_blk, prev_key = build_tail_tomorrow_preview(ref_map, holding_codes, trade_date, now_bj, sent_map, sh_bull20, is_diverge)
    if prev_blk and prev_key:
        buy_blocks.append(prev_blk)
        pending_marks[prev_key] = ["SENT"]
        if max_prio < 70:
            max_prio = 70

    if pool_dirty:
        save_json(POOL_FILE, pool)
        print("已将刷新后的持仓最高价(hold_peak)写回 stock_pool.json。", flush=True)

    pages_url = get_pages_url()
    link_line = ("\n\n🌐 **[点此打开 V15.6 王牌超短交易驾驶舱](" + pages_url + ")**") if pages_url else ""
    sh_warn = f" ｜ ⚠️ **上证已破20日线({sh_ma20:.1f})·禁开新仓**" if (not sh_bull20 and sh_ma20 > 0) else (
        " ｜ ⚠️ **分化市·已锁死买点推送**" if is_diverge else ""
    )

    all_blocks = sell_blocks + buy_blocks
    if all_blocks:
        has_sell = bool(sell_blocks)
        has_buy = bool(buy_blocks)
        if has_sell and has_buy:
            urgent_icon = "🚨" if max_prio >= 90 else "⚡"
            title = f"{urgent_icon} V15.6买卖双警报(持{len(sell_blocks)}/买{len(buy_blocks)}) {now_str}"
        elif has_sell:
            urgent_icon = "🚨" if max_prio >= 90 else ("🟠" if max_prio >= 80 else "🛡️")
            title = f"{urgent_icon} V15.6持仓守护异动({len(sell_blocks)}只) {now_str}"
        else:
            urgent_icon = "🟢" if max_prio >= 85 else "🔔"
            title = f"{urgent_icon} V15.6买点触发提醒({len(buy_blocks)}条) {now_str}"
        md_lines = [
            f"### {urgent_icon} 盯盘买卖全天自动提醒·V15.6（{now_str}）",
            f"> 持仓监控 `{len(holdings)}` 只 ｜ T+1买点监控 `{len(buy_cands)}` 只{sh_warn}",
            "",
            "\n\n".join(all_blocks),
            link_line,
        ]
        md_text = "\n".join(md_lines)
        print("\n" + md_text + "\n", flush=True)
        if send_notifications(title, md_text):
            for c, keys in pending_marks.items():
                sent_map[c] = keys
            state["sent"] = sent_map
            save_json(STATE_FILE, state)
            print("✅ V15.6买卖提醒已确认送达并写入当日防刷屏状态锁。", flush=True)
        else:
            print("⚠️ 推送未确认送达，保留未锁定状态以便下次巡检补发。", flush=True)
    else:
        print(f"✅ V15.6全天巡检平稳（{now_str}，持仓 {len(holdings)} 只 / T+1买点 {len(buy_cands)} 只，无新报警）。", flush=True)
        if SEND_HEARTBEAT:
            title = f"🛡️ V15.6全天盯盘测试巡检 {now_str}"
            md_text = (
                f"### 🛡️ V15.6 盯盘全天买卖守护测试巡检（{now_str}）\n\n"
                f"> 持仓 `{len(holdings)}` 只 ｜ T+1买点守护 `{len(buy_cands)}` 只{sh_warn}：\n\n"
                + ("\n".join(f"- {s}" for s in all_summaries) if all_summaries else "- 当前暂无持仓与T+1守护标的")
                + link_line
            )
            send_notifications(title, md_text)


if __name__ == "__main__":
    main()