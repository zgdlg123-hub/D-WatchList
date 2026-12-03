import json
import math
import os
import re
import requests
import core_v98 as v98

POOL_FILE = "stock_pool.json"
HOLDINGS_FILE = "holdings.json"
DATA_FILE = "docs/data.json"
STATE_FILE = "hold_alert_state.json"
DING_WEBHOOK = (os.environ.get("DING_WEBHOOK") or os.environ.get("DINGTALK_WEBHOOK") or "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
SEND_HEARTBEAT = v98.env_flag("SEND_HEARTBEAT", False)
TEST_PUSH = v98.env_flag("TEST_PUSH", False)
TAIL_BUY_POOLS = ("LOW_QI", "DI_TO_QI")
ENABLE_BUY_ALERTS = v98.env_flag("ENABLE_BUY_ALERTS", True)
BUY_ALERT_TOP_N = int(os.environ.get("BUY_ALERT_TOP_N", "3") or "3")
# V15.7 终极主力池：四大王牌 + 箱体倍阳（已摘牌2年打假0组双正的 GAP_BREAK）
V157_BUY_POOLS = ("LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK")
POOL_CN = {
    "LOW_QI": "👑低灯启",
    "DI_TO_QI": "🔥底→启",
    "KW_RES": "⚡提纯共振",
    "BOX_BREAK": "📦箱体倍阳",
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


def check_scissor_guard(sh_q, z1000_q):
    """16人委员会宏观择时总闸：权重护盘剪刀差识别（上证托盘 vs 中证1000失血）"""
    if not sh_q or not z1000_q:
        return False, None, None
    sh_c, sh_pc = float(sh_q.get("close") or 0), float(sh_q.get("prev_close") or 0)
    z_c, z_pc = float(z1000_q.get("close") or 0), float(z1000_q.get("prev_close") or 0)
    if sh_pc <= 0 or z_pc <= 0:
        return False, None, None
    sh_p = round((sh_c - sh_pc) / sh_pc * 100.0, 2)
    z_p = round((z_c - z_pc) / z_pc * 100.0, 2)
    active = bool(((sh_p - z_p) >= 1.2 and z_p <= -0.8) or (sh_p >= 0.0 and z_p <= -1.2))
    return active, sh_p, z_p


def is_in_trade_session(now_bj):
    """覆盖 9:24-11:36 与 12:59-15:06（预留 GitHub Actions 定时排队缓冲）"""
    hm = now_bj.hour * 60 + now_bj.minute
    return (9 * 60 + 24 <= hm <= 11 * 60 + 36) or (12 * 60 + 59 <= hm <= 15 * 60 + 6)


def send_notifications(title: str, md_text: str) -> bool:
    """发送钉钉/PushPlus；负责 V15.7 全天持仓卖点守护 + T+1 右侧买点提醒"""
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
            elif j.get("errcode") == 310000:
                print("❌ 钉钉安全关键词校验失败(errcode=310000)：请在钉钉群机器人「安全设置 -> 自定义关键词」中添加关键词：盯盘", flush=True)
            else:
                print(f"❌ 钉钉返回错误：HTTP={resp.status_code} body={j}", flush=True)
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


def load_merged_holdings_and_pool():
    """双重保险箱合并：以独立 holdings.json 与 stock_pool.json 互为兜底，绝不漏监任何一只持仓"""
    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    vault = load_json(HOLDINGS_FILE, {})
    if not isinstance(vault, dict):
        vault = {}
    pool_by_code = {str(x.get("code") or "").strip(): x for x in pool if isinstance(x, dict) and x.get("code")}
    vault_dirty = False
    pool_dirty = False

    for hc_code, hv in vault.items():
        c = str(hc_code or "").strip()
        if not c or not isinstance(hv, dict):
            continue
        cost = v98.to_float(hv.get("hold_cost"), 0.0)
        if cost <= 0:
            continue
        if c not in pool_by_code:
            new_it = {
                "code": c,
                "name": str(hv.get("name") or c),
                "group": "手动自选",
                "source": "manual",
                "hold_cost": cost,
                "hold_peak": max(cost, v98.to_float(hv.get("hold_peak"), cost)),
                "hold_dd_pct": v98.to_float(hv.get("hold_dd_pct"), 3.5),
                "hold_half_sell_px": v98.to_float(hv.get("hold_half_sell_px"), 0.0) or None,
                "hold_date": str(hv.get("hold_date") or ""),
            }
            pool.insert(0, new_it)
            pool_by_code[c] = new_it
            pool_dirty = True
        else:
            it = pool_by_code[c]
            if v98.to_float(it.get("hold_cost"), 0.0) <= 0:
                it["hold_cost"] = cost
                pool_dirty = True
            it["hold_peak"] = max(v98.to_float(it.get("hold_peak"), cost), v98.to_float(hv.get("hold_peak"), cost), cost)
            if not it.get("hold_date") and hv.get("hold_date"):
                it["hold_date"] = str(hv.get("hold_date"))
            if hv.get("hold_half_sell_px") and not it.get("hold_half_sell_px"):
                it["hold_half_sell_px"] = v98.to_float(hv.get("hold_half_sell_px"), 0.0) or None
            if hv.get("hold_dd_pct") and not it.get("hold_dd_pct"):
                it["hold_dd_pct"] = v98.to_float(hv.get("hold_dd_pct"), 3.5)

    holdings = [x for x in pool if v98.to_float(x.get("hold_cost"), 0.0) > 0]
    for it in holdings:
        c = str(it.get("code") or "").strip()
        if c and c not in vault:
            vault[c] = {
                "code": c,
                "name": str(it.get("name") or c),
                "hold_cost": v98.to_float(it.get("hold_cost"), 0.0),
                "hold_peak": v98.to_float(it.get("hold_peak"), v98.to_float(it.get("hold_cost"), 0.0)),
                "hold_dd_pct": v98.to_float(it.get("hold_dd_pct"), 3.5),
                "hold_half_sell_px": v98.to_float(it.get("hold_half_sell_px"), 0.0) or None,
                "hold_date": str(it.get("hold_date") or ""),
            }
            vault_dirty = True
    return pool, vault, holdings, pool_dirty, vault_dirty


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
    V15.7 持仓专属日K与异动雷达（拉近100日K线实时核算）：
    返回：(bad_red, bad_yellow, prev_is_zt, g3, g10)
    - 红牌差词：💣雷 / 🟣落 / 🟢破
    - 黄牌差词：🩵撤
    - prev_is_zt：昨日是否封涨停（启动昨板防卖飞护盾）
    - g3 / g10：近3日 / 近10日累计涨幅（主板异动监管红线距离）
    """
    try:
        df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=100, qfq=True)
        if df.empty or len(df) < 62:
            return [], [], False, 0.0, 0.0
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
        n = s["n"]
        bad_red, bad_yellow = v98.calc_bad_tags(s, n - 1)
        prev_is_zt = bool(n >= 2 and s["zt"][n - 2])
        C = s["C"]
        c_now = float(C[n - 1])
        c3 = float(C[n - 4]) if n >= 4 else 0.0
        c10 = float(C[n - 11]) if n >= 11 else 0.0
        g3 = round((c_now / c3 - 1.0) * 100.0, 1) if c3 > 0 else 0.0
        g10 = round((c_now / c10 - 1.0) * 100.0, 1) if c10 > 0 else 0.0
        return bad_red, bad_yellow, prev_is_zt, g3, g10
    except Exception:
        return [], [], False, 0.0, 0.0


def calc_hold_trade_days(hold_date, trade_date, trade_dates):
    """精确计算从起始日到当前交易日经过的真实交易天数（0=当日，1=T+1，2=T+2，3=T+3）"""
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
        return min(gap, 3 if gap >= 3 else gap)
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
    筛选今日处于「T+1 温和低吸窗口」的 V15.7 Top 3 精选王牌标的
    （2年实盘打假结论：每日 Top 3 分仓显著优于单押 Top 1；已剔除 GAP_BREAK、亏损股、排雷股、老王诱多）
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
        if sig_pool not in V157_BUY_POOLS or not sig_date:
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
            1 if (1 <= buy_rk <= 3) else 0,
            v156_sc,
            rk_sc,
            item,
        ))
    cands.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    return [x[3] for x in cands[:max(1, int(top_n))]]


def evaluate_buy_point_events(item, q, ref_row, trade_date, time_phase, now_bj, sent_set, rank_idx=1, is_scissor=False, ma3_low=False):
    """
    V15.7 买法2「次日温和绿盘低吸(-1.5%) + 右侧拐头吃卖一 + 防逆向飞刀」自动买点监测引擎：
    - 严守黄金开盘窗：今日开盘必须在昨收 -3.0% ~ +1.0% 之间
    - 防逆向飞刀拦截（2年打假实锤飞刀胜率0%/均亏-4.83%）：放量深砸破-3.5%或远低于分时均价时发撤单警报，绝不推买！
    - 买后按 👑卖10(-4.5%防针/冲+2.5%早保本/T+3) & 🎯卖7(+3.0%卖半/T+3) 给出清晰作战价位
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
    dip15_real = round(dip15 * 1.0025, 2)
    dip20 = round(sig_close * 0.980, 2)
    stop45 = round(dip15 * 0.955, 2)
    be_arm25 = round(dip15 * 1.025, 2)
    split30 = round(dip15 * 1.030, 2)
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
    pos_txt = "半仓10%~15%（⚠️剪刀差/3日广度偏弱降半档）" if (is_scissor or ma3_low) else "分仓20%~25%（Top3分散）"

    # 硬过滤：低开<-3.0%核按 或 高开>+1.0%砸盘陷阱 -> 坚决不推买点！
    if open_pct < -3.0:
        return [], [], f"**{q['name']}({code})** [{pool_lbl}] 低开{open_pct:+.1f}%<-3%已过滤"
    if open_pct > 1.0:
        return [], [], f"**{q['name']}({code})** [{pool_lbl}] 高开{open_pct:+.1f}%>+1%已过滤(禁接砸)"

    # 1) 9:25 集合竞价黄金开盘窗预报
    if time_phase == "CALL_AUCTION":
        extra_d20 = f"（低灯启可同步盯深绿-2% `{dip20:.2f}`）" if sig_pool == "LOW_QI" else ""
        _add(
            "BUY_AUCTION_OK", 76, f"🔔 9:25竞价落入黄金窗(Top{rank_idx}{sc_txt})",
            f"形态 `{pool_lbl}`，竞价开盘 `{open_pct:+.2f}%`（现 `{open_p:.2f}`）落入 `-3.0%~+1.0%` 窗！"
            f"**严禁提前死挂限价单防接飞刀**，开盘后盯紧踩 `-1.5%` (`{dip15:.2f}`){extra_d20} 后右侧拐头按卖一（约 `{dip15_real:.2f}`）吃进，建议{pos_txt}，买后卖10防针止损 `{stop45:.2f}`。"
        )
    # 2) 盘中实时监测（先做防逆向飞刀校验！）
    elif time_phase in ("EARLY_BAN", "INTRADAY", "TAIL_CONFIRM"):
        is_knife = (cur_pct <= -3.8) or (price < stop45) or (cur_pct <= -2.4 and price < vwap * 0.986)
        if is_knife:
            _add(
                "BUY_KNIFE_ABORT", 86, f"🛑 疑似砸盘飞刀·严禁接刀(Top{rank_idx})",
                f"现价 **`{price:.2f}`(`{cur_pct:+.2f}%`)** 远压分时均价 `{vwap:.2f}` 下方或已逼近防针线 `{stop45:.2f}`！2年数据实锤飞刀胜率0%，立刻撤单放弃！"
            )
        elif price <= dip15 * 1.006:
            _add(
                "BUY_DIP15_HIT", 88, f"🟢 买点触发·已入-1.5%绿区(Top{rank_idx}{sc_txt})",
                f"形态 `{pool_lbl}`，开盘 `{open_pct:+.2f}%` 合格，现价 **`{price:.2f}`(`{cur_pct:+.2f}%`)** 已踩绿吸位 **`{dip15:.2f}`**（分时均 `{vwap:.2f}`）！"
                f"确认手机分时**3分钟不再创新低且缩量拐头**（无老王诱多）即按卖一（约 `{dip15_real:.2f}`）吃进，建议{pos_txt}；"
                f"买后👑**卖10**：守-4.5%防针 `{stop45:.2f}` / 冲+2.5%(`{be_arm25:.2f}`)收+0.5%次日保本(`{be_px:.2f}`) / 冲+6%锁+5%(`{lock5_px:.2f}`) / T+3清（🎯求高胜率卖7：冲+3% `{split30:.2f}` 先卖半）。"
            )
            if sig_pool == "LOW_QI" and price <= dip20 * 1.004:
                _add(
                    "BUY_DIP20_HIT", 89, f"💎 低灯启触发-2.0%深绿黄金坑(Top{rank_idx}{sc_txt})",
                    f"👑 头牌低灯启已回踩至深绿 `-2.0%`（现 **`{price:.2f}`** / 锚点 `{dip20:.2f}`，2年盲测卖10均益 `+1.92%`）！确认分时止跌拐头、非放量跳水即可分批吃进。"
                )

    summary = f"**{q['name']}({code})** [{pool_lbl}] 开`{open_pct:+.1f}%` 现`{price:.2f}`(`{cur_pct:+.1f}%`) · 绿吸`{dip15:.2f}`(实`{dip15_real:.2f}`) · 卖10损`{stop45:.2f}`"
    return new_events, mark_keys, summary


def evaluate_holding_events(
    item, q, ref_row, trade_date, time_phase, now_bj, hold_days, sent_set,
    bad_red=None, bad_yellow=None, prev_is_zt=False, g3=0.0, g10=0.0
):
    """
    V15.7 持仓守护终极状态机（2年1598股实盘扣滑点验证定版）：
    - 👑 主力卖10：-4.5%防针止损 · 冲+2.5%激活次日早保本(+0.2%) · 见雷/落/破提前撤 · 冲+6%锁+5% · T+3尾盘闭环
    - 🎯 备选卖7：冲+3.0%提示高胜率卖半（昨涨停股自动静默，不机械卖半！）
    - 🚀 昨涨停防卖飞护盾：水上换手自动放宽回撤至5.5%，14:30未封才落袋
    - 🛡️ 已卖半等效保本垫 + 主板异动监管红线距离预警
    """
    cost = v98.to_float(item.get("hold_cost"), 0.0)
    half_sell_px = v98.to_float(item.get("hold_half_sell_px"), 0.0)
    half_sold = half_sell_px > 0.0
    eff_breakeven = round(max(0.01, 2.0 * cost - half_sell_px * 0.998 + cost * 0.002), 2) if half_sold else None

    base_dd = round(min(max(v98.to_float(item.get("hold_dd_pct"), 3.5), 1.0), 15.0), 1)
    dd_limit = max(base_dd, 5.5) if prev_is_zt else base_dd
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
    total_net_pnl = round((((half_sell_px + price) / (2.0 * cost) - 1.0) * 100.0 - 0.20), 2) if half_sold else None

    raw_vwap = (amt / (vol * 100.0)) if (vol > 0 and amt > 0) else -1.0
    vwap = raw_vwap if (low_p * 0.99 <= raw_vwap <= high_p * 1.01) else (open_p + high_p + low_p + price) / 4.0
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

    stop45_px = round(cost * 0.955, 2)
    be_px = round(cost * 1.002, 2)
    split30_px = round(cost * 1.030, 2)
    lock5_px = round(cost * 1.050, 2)
    hard_floor_px = max(stop45_px, eff_breakeven) if half_sold else stop45_px

    new_events = []
    mark_keys = []

    def _add(key, prio, tag, msg, also_mark=()):
        if key in sent_set:
            return
        new_events.append((prio, tag, msg))
        mark_keys.append(key)
        for ak in also_mark:
            mark_keys.append(ak)

    half_desc = f"（已卖半@{half_sell_px:.2f} · 剩半等效保本`{eff_breakeven:.2f}` · 整笔`{total_net_pnl:+.2f}%`）" if half_sold else ""
    pa_tag = f"T+{hold_days}卖10守护" if hold_days > 0 else "T+0建仓日"
    red_list = list(bad_red or [])
    yel_list = list(bad_yellow or [])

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

    # 2) V15.7 卖10防针红止损区：-4.5% 防针硬止损 / -6.0% 极危红线（绝不在 -3.5% 被洗盘针吓跑！）
    if pnl <= -6.0 and (not is_zt):
        pa_tag = "触-6.0%极危红线"
        _add(
            "HARD_LOSS_60", 98, "🛑 触发-6.0%极危止损红线",
            f"总浮亏已达 `{pnl:+.2f}%`（成本 `{cost:.2f}` / 现 `{price:.2f}`）{half_desc}，绝不扛成深套立刻清仓！",
            also_mark=("V157_STOP_45",)
        )
    elif (not is_zt) and ((not half_sold and pnl <= -4.5) or (half_sold and price <= hard_floor_px and pnl < 0)):
        pa_tag = "触-4.5%防针止损"
        _add(
            "V157_STOP_45", 95, "🔴 触发V15.7卖10防针止损(-4.5%)",
            f"现价 `{price:.2f}`（盈亏 `{pnl:+.2f}%`）已破卖10防针红线 `{hard_floor_px:.2f}`{half_desc}，确认有效跌破截断亏损立刻认错！"
        )

    # 3) 主板异动监管红线距离提醒（3日>=23% 或 10日>=85%）
    if (g3 >= 23.0 or g10 >= 85.0) and (not is_zt):
        _add(
            "V157_ANOMALY_HIGH", 86, f"⚠️ 逼近主板异动监管红线(3日{g3:+.1f}%/10日{g10:+.1f}%)",
            f"连涨逼近主板异动监管线（现 `{price:.2f}` / 盈亏 `{pnl:+.2f}%`），严防监管函次日核按钮，建议收紧移动止盈线！"
        )

    # 4) V15.5 提纯差词实时红/黄牌报警（卖10核心提前撤退触发器！）
    if red_list and (not is_zt):
        r_str = "/".join(red_list)
        pa_tag = f"红牌差词[{r_str}]"
        _add(
            f"V156_BAD_RED_{'_'.join(red_list)}", 94, f"🚨 触发提纯红牌差词【{r_str}】·卖10提前撤",
            f"日线/盘口实时触发高准度逃顶字【{r_str}】（现 `{price:.2f}` / 盈亏 `{pnl:+.2f}%`）{half_desc}，按卖10纪律优先清仓避大坑！"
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
                f"当前已浮盈 `{pnl:+.2f}%` 出现【撤】，先不盲目卖飞，紧盯分时均价 `{vwap:.2f}` 与早保本线 `{be_px:.2f}`。"
            )

    # 5) 🚀 昨涨停防卖飞护盾（2年回测实锤：不机械+3%卖半！水上安心按卖10/卖8格局）
    hm = now_bj.hour * 60 + now_bj.minute
    if prev_is_zt and (not is_zt) and (not red_list):
        if pct >= 0.0:
            pa_tag = "🛡️昨板水上防卖飞"
            if (14 * 60 + 30 <= hm <= 15 * 60 + 6) and pct < 4.0:
                pa_tag = "昨板尾盘未封·落袋"
                _add(
                    "V157_PREVZT_TAIL", 89, "🟠 昨涨停尾盘14:30未封·按纪律落袋",
                    f"昨涨停股全天水上换手但14:30涨幅仅 `{pct:+.2f}%` 未能封二板（总盈 `{pnl:+.2f}%`）{half_desc}，尾盘果断兑现大肉！"
                )
            elif peak_pnl >= 8.0 and dd_from_peak >= dd_limit:
                pa_tag = "昨板高位回撤锁利"
                _add(
                    "TRAIL_DD", 89, f"🟠 昨板高位回撤锁利(-{dd_from_peak:.1f}%)",
                    f"昨涨停股最高 `{peak:.2f}` 现回落破宽回撤线 `{trail_px:.2f}`（容忍{dd_limit}%），锁定 `+{pnl:.2f}%` 大肉！"
                )
        elif pnl > 0.0 and (not vwap_hold) and pct <= -1.5:
            pa_tag = "昨板破水面转弱"
            _add(
                "V157_PREVZT_DIVE", 90, "🚨 昨涨停跌破0%水面且压均价下",
                f"昨涨停股跌破0%水面至 `{pct:+.2f}%`（现 `{price:.2f}` < 分时均 `{vwap:.2f}`，总盈 `{pnl:+.2f}%`），非良性水上换手，果断兑现保利润！"
            )
    else:
        # 6) 普通持仓：V15.7 👑 卖10（冲+2.5%激活早保本 · 冲+6%锁+5%）+ 🎯 卖7（+3.0%高胜率卖半提示）
        if peak_pnl >= 6.0 and (not is_zt):
            if pnl <= 5.0:
                pa_tag = "移动锁利+5%"
                _add(
                    "V14_TRAIL_LOCK5", 92, "🟠 触发卖10移动锁利(+5%)",
                    f"最高曾浮盈 `+{peak_pnl:.1f}%`（最高 `{peak:.2f}`），现回落至 `{price:.2f}`（总盈 `{pnl:+.2f}%`）{half_desc}，已触 `{lock5_px:.2f}` 移动锁利线，果断落袋吃大肉！",
                    also_mark=("V14_ARM_6",)
                )
            else:
                pa_tag = "主升移动锁利中"
                _add(
                    "V14_ARM_6", 82, "🔥 浮盈破+6%·卖10已挂+5%移动锁利",
                    f"现价 `{price:.2f}`（总盈 `+{pnl:.2f}%`），下方移动锁利线已抬至 `{lock5_px:.2f}`（+5%），不破继续拿满 T+3！"
                )
        elif peak_pnl >= 2.5 and (not is_zt):
            if pnl <= 0.2:
                pa_tag = "触早保本底线"
                _add(
                    "V157_BREAKEVEN", 91, "🛡️ 触发V15.7卖10早保本线(+0.2%)",
                    f"此前最高曾盈 `+{peak_pnl:.1f}%`（`{peak:.2f}`，已激活卖10早保本），现回吐至保本位 `{be_px:.2f}`（总盈 `{pnl:+.2f}%`），严禁盈利变亏损立刻清仓！"
                )
            else:
                pa_tag = "卖10早保本已激活"
                if peak_pnl >= 3.0 and (not half_sold):
                    _add(
                        "V157_SPLIT_30", 75, "🎯 浮盈触+3.0%（👑卖10格局拿T+3 / 🎯卖7可卖半）",
                        f"现价 `{price:.2f}`（总盈 `{pnl:+.2f}%`，已触 `{split30_px:.2f}`）：**👑主力卖10**（实盘收益总冠）早保本已激活至 `{be_px:.2f}` 继续拿满 T+3；若求高胜率走**🎯卖7**可先卖半锁赢、余半保本冲+7%！"
                    )
                else:
                    _add(
                        "V157_ARM_BE25", 73, "🛡️ 浮盈破+2.5%·卖10早保本防线已激活",
                        f"最高已达 `{peak:.2f}`（曾盈 `+{peak_pnl:.1f}%`），防守底线已抬至保本位 `{be_px:.2f}`（+0.2%），冲+6%启动+5%锁利，T+3闭环。"
                    )

        # 高水位移动回撤兜底
        if peak_pnl >= 8.0 and dd_from_peak >= dd_limit and (not is_zt):
            pa_tag = "高位回撤锁利"
            _add(
                "TRAIL_DD", 89, f"🟠 高位回撤锁利(-{dd_from_peak:.1f}%)",
                f"最高 `{peak:.2f}`（曾盈 `+{peak_pnl:.1f}%`）现回落破回撤线 `{trail_px:.2f}`，立刻锁定剩余 `+{pnl:.2f}%` 大肉！"
            )

    # 7) 涨停封板 / 炸板 / 炸板回封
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
                f"已封涨停 `{price:.2f}`（总盈 `{pnl:+.2f}%`）{half_desc}，封死继续格局，绝不提前卖飞！"
            )

    # 8) V15.7 卖10/卖7 智能 T+3 尾盘闭环（14:45~15:05，未封涨停）
    if (14 * 60 + 45 <= hm <= 15 * 60 + 5) and (not is_zt):
        if hold_days >= 3:
            pa_tag = f"T+{hold_days}尾盘闭环"
            _add(
                "V157_T3_TAIL_EXIT", 87, f"🟠 T+{hold_days}尾盘闭环·按卖10/卖7清仓",
                f"已持满 `T+{hold_days}` 个交易日且尾盘未封板（现 `{price:.2f}` / 总盈 `{pnl:+.2f}%`）{half_desc}，按V15.7卖10/卖7「3日超短闭环」尾盘果断清仓换强！"
            )
        elif hold_days == 2 and (not prev_is_zt):
            pa_tag = "T+2尾盘·明日满T+3"
            _add(
                "V157_T2_TAIL_CHECK", 70, "🔵 T+2尾盘体检（卖10/卖7可留至明日T+3）",
                f"当前已持满 `T+2`（现 `{price:.2f}` / 盈亏 `{pnl:+.2f}%`，无红牌差词）：按**👑卖10/卖7**可继续持有至明日 `T+3` 尾盘闭环（若想走原版卖8快周转且走势偏弱也可今日落袋）。"
            )

    eff_floor = lock5_px if peak_pnl >= 6.0 else (be_px if peak_pnl >= 2.5 else hard_floor_px)
    summary_line = (
        f"**{q['name']}({item['code']})** [{pa_tag}] 现 `{price:.2f}`(`{pct:+.2f}%`) | 成本 `{cost:.2f}` | 盈亏 **`{pnl:+.2f}%`**"
        f"{half_desc} | 最高 `{peak:.2f}` · 当前防守 `{eff_floor:.2f}` | 持仓 `T+{hold_days}`"
    )
    return new_events, mark_keys, peak, summary_line


def build_morning_brief_v160(holdings, buy_cands, qt_map, ref_map, trade_date, now_bj, sent_map, sh_bull20, sh_ma20, is_diverge, is_scissor=False):
    """
    V16.0 09:26~09:48 早盘开盘固定战报（每天开盘必推一次，彻底告别“不知道钉钉通没通”）：
    - 播报大盘 20 日线与剪刀差天气；
    - 播报全部持仓的实时成本盈亏与防守红线；
    - 播报今日【🎯 T+1 今日可买】开盘落窗情况（低开 -3%~0% 明牌标绿：黄金打折买点，不误杀！）。
    """
    hm = now_bj.hour * 60 + now_bj.minute
    if not (9 * 60 + 26 <= hm <= 9 * 60 + 48):
        return "", None
    if "SENT" in (sent_map.get("__MORNING_BRIEF__") or []):
        return "", None

    weather = (
        f"🔴 上证破20线({sh_ma20:.0f})·禁开新仓" if (not sh_bull20 and sh_ma20 > 0)
        else ("🔴 分化绞肉市·锁死买区" if is_diverge else ("🟡 权重剪刀差·半仓试水" if is_scissor else "🟢 20线上暖盘·正常开仓"))
    )
    lines = [f"#### 🌅 V16.0 早盘战报（{now_bj.strftime('%H:%M')} · {weather}）"]
    if holdings:
        lines.append("**💼 当前持仓开盘体检（纯成本防守）：**")
        for h_item in holdings:
            c = str(h_item.get("code") or "").strip()
            q = qt_map.get(v98.code_to_symbol(c))
            cost = v98.to_float(h_item.get("hold_cost"), 0.0)
            px = float(q["close"]) if (q and float(q.get("close") or 0) > 0) else cost
            pnl = ((px - cost) / cost * 100.0) if (cost > 0 and px > 0) else 0.0
            stop45 = round(cost * 0.955, 2)
            split30 = round(cost * 1.030, 2)
            st_ico = "🚨" if pnl <= -4.5 else ("🔥" if pnl >= 5.0 else "🛡️")
            lines.append(
                f"- {st_ico} **{h_item.get('name', c)}({c})** 现 `{px:.2f}`（本 `{cost:.2f}` · **`{pnl:+.1f}%`**）｜ 损 `{stop45:.2f}` / 卖半 `{split30:.2f}`"
            )
    else:
        lines.append("- 💼 当前无实盘持仓")

    if buy_cands and sh_bull20 and (not is_diverge):
        lines.append("\n**🎯 今日可买 T+1（锁定昨日战力分 · 低开不是走坏）：**")
        for item in buy_cands[:4]:
            c = str(item.get("code") or "").strip()
            q = qt_map.get(v98.code_to_symbol(c))
            ref = ref_map.get(c) or {}
            sig_c = v98.to_float(item.get("signal_close"), v98.to_float(ref.get("signal_close"), 0.0))
            frozen_sc = int(v98.to_float(item.get("signal_rank_score"), v98.to_float(ref.get("rank_score"), v98.to_float(item.get("signal_score"), 0))))
            dip15 = round(sig_c * 0.985, 2) if sig_c > 0 else 0.0
            px = float(q["close"]) if (q and float(q.get("close") or 0) > 0) else sig_c
            op = float(q["open"]) if (q and float(q.get("open") or 0) > 0) else px
            op_pct = ((op - sig_c) / sig_c * 100.0) if (sig_c > 0 and op > 0) else 0.0
            if op_pct < -3.0:
                tag = f"🛑 低开{op_pct:.1f}%超红线·放弃"
            elif op_pct > 1.0:
                tag = f"🛑 高开+{op_pct:.1f}%超窗·放弃"
            elif op_pct <= 0.0:
                tag = f"🟢 黄金低开窗({op_pct:.1f}%)·打折买点"
            else:
                tag = f"🔵 平微红(+{op_pct:.1f}%)·等回绿吸"
            lines.append(
                f"- **{item.get('name', c)}({c})** [昨{frozen_sc}分] {tag} ｜ 绿吸 **`{dip15:.2f}`**"
            )
    elif sh_bull20 and (not is_diverge):
        lines.append("- 🎯 今日暂无 T+1 待买标的（下午 14:25 自动扫新票）")
    return "\n".join(lines), "__MORNING_BRIEF__"


def build_tail_tomorrow_preview(ref_map, holding_codes, trade_date, now_bj, sent_map, sh_bull20, is_diverge, is_scissor=False):
    """
    V16.0 14:35~15:06 尾盘双通道固定战报（彻底区分“14:40可先买底仓” vs “明早T+1低吸”）：
    - 剔除预备池(COIL_PREP)、换手<1.2%死水股、亏损股、诱多股及验资后<75分杂票；
    - 👑低灯启 / 🔥底→启 / 🩵推（已验老王且≥75分）：14:40 可先买 10%~15% 底仓防明早踏空；
    - 🔵突 / 🟡吸 / 📦箱体倍阳：明牌提示今天不追，明早自动转入 T+1 绿区低吸。
    """
    hm = now_bj.hour * 60 + now_bj.minute
    if not (14 * 60 + 35 <= hm <= 15 * 60 + 6):
        return "", None
    if (not sh_bull20) or is_diverge:
        return "", None
    if "SENT" in (sent_map.get("__TAIL_PREVIEW__") or []):
        return "", None

    tail_starter_picks = []
    t1_plan_picks = []
    for code, r in ref_map.items():
        if code in holding_codes:
            continue
        if str(r.get("tech_date") or "") != trade_date:
            continue
        pt = str(r.get("pool_type") or "")
        if pt not in V157_BUY_POOLS:
            continue
        if bool(r.get("is_loss")) or bool(r.get("has_fatal_risk")) or _is_lw_trap(r):
            continue
        hsl = v98.to_float(r.get("hsl"), 0.0)
        if 0 < hsl < 1.2 and (not bool(r.get("is_zt"))):
            continue
        mp_w = parse_lw_to_wan(r.get("lw_mingpan"))
        ap_w = parse_lw_to_wan(r.get("lw_anpan"))
        has_lw = (mp_w is not None) or (ap_w is not None)
        lw_pass = bool(has_lw and (ap_w or 0.0) > 0 and (((mp_w or 0.0) > 0) or ((mp_w or 0.0) + (ap_w or 0.0) >= 0) or ((ap_w or 0.0) >= abs(mp_w or 0.0) * 0.55)))
        rk = v98.to_float(r.get("rank_score"), 0.0)
        if has_lw and rk < 75.0:
            continue
        vsc = v98.to_float(r.get("v156_score"), 0.0)
        hw = str(r.get("hit_word") or "").strip()
        is_tail_ok = (pt in TAIL_BUY_POOLS or hw in ("推", "低灯启", "底→启")) and lw_pass and rk >= 75.0
        entry_tuple = (1 if lw_pass else 0, rk, vsc, code, r)
        if is_tail_ok:
            tail_starter_picks.append(entry_tuple)
        elif rk >= 75.0 or vsc >= 72.0 or int(r.get("buy_rank") or 0) in (1, 2, 3):
            t1_plan_picks.append(entry_tuple)

    if (not tail_starter_picks) and (not t1_plan_picks):
        return "", None

    tail_starter_picks.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    t1_plan_picks.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    scis_note = " ｜ ⚠️今日存在权重剪刀差，仓位减半" if is_scissor else ""
    lines = [f"#### 🔔 V16.0 尾盘双通道战报（{now_bj.strftime('%H:%M')}{scis_note}）"]
    if tail_starter_picks:
        lines.append("**⚡ 通道1·14:40 尾盘可先买 10%~15% 底仓（2年回测尾盘双正 · 防明天拉飞踏空）：**")
        for _, rk, vsc, code, r in tail_starter_picks[:3]:
            px = v98.to_float(r.get("price"), 0.0)
            if px <= 0:
                continue
            dip15 = round(px * 0.985, 2)
            stop45 = round(px * 0.955, 2)
            pt = str(r.get("pool_type") or "")
            lines.append(
                f"- ⚡ **{r.get('name', code)}({code})** [{POOL_CN.get(pt, pt)} · `{rk:.0f}分`] 现 `{px:.2f}` ｜ 尾盘轻买底仓，明早踩 `{dip15:.2f}` 再补，防针损 `{stop45:.2f}`"
            )
    if t1_plan_picks:
        lines.append("\n**📋 通道2·明早 T+1 低吸预案（今日不追 · 明早开盘 -3%~+1% 内回绿再吸）：**")
        for _, rk, vsc, code, r in t1_plan_picks[:3]:
            px = v98.to_float(r.get("price"), 0.0)
            if px <= 0:
                continue
            dip15 = round(px * 0.985, 2)
            dip15_real = round(dip15 * 1.0025, 2)
            stop45 = round(dip15 * 0.955, 2)
            pt = str(r.get("pool_type") or "")
            lines.append(
                f"- 📋 **{r.get('name', code)}({code})** [{POOL_CN.get(pt, pt)} · `{rk:.0f}分`] 收 `{px:.2f}` ｜ 明早绿吸 **`{dip15:.2f}`**(实`{dip15_real:.2f}`) ｜ 防针损 `{stop45:.2f}`"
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

    pool, vault, holdings, pool_dirty, vault_dirty = load_merged_holdings_and_pool()
    holding_codes = {str(x["code"]).strip() for x in holdings}

    idx_qt = v98.fetch_qt_batch(["sh000001", "sh000852"])
    sh_q = idx_qt.get("sh000001")
    z1000_q = idx_qt.get("sh000852")
    if not sh_q or not sh_q.get("date"):
        print("获取上证实时行情失败，退出。", flush=True)
        return
    trade_date = sh_q["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})休市（最新行情日 {trade_date}），静默退出。", flush=True)
        return

    is_scissor, sh_pct_now, z1000_pct_now = check_scissor_guard(sh_q, z1000_q)
    is_live = (trade_date == today_str) and (0 <= from_open < 240)
    time_phase = v98.get_time_phase(is_live, from_open)
    ref_map, trade_dates, sh_bull20, sh_ma20, mb = build_tech_ref_and_sh_ctx(sh_q)
    is_diverge = bool(mb.get("is_diverge"))
    ma3_val = v98.to_float(mb.get("ma3_up_ratio"), v98.to_float(mb.get("up_ratio"), 50.0))
    ma3_low = bool(mb.get("total") and ma3_val < 45.0)
    buy_gate_open = bool(ENABLE_BUY_ALERTS and sh_bull20 and (not is_diverge))

    buy_cands = collect_t1_buy_candidates(pool, ref_map, trade_date, trade_dates, top_n=BUY_ALERT_TOP_N) if buy_gate_open else []
    force_test_push = bool(TEST_PUSH or SEND_HEARTBEAT or (EVENT_NAME == "workflow_dispatch"))
    if (not holdings) and (not buy_cands) and (not force_test_push):
        state = load_json(STATE_FILE, {})
        if state.get("date") != trade_date:
            state = {"date": trade_date, "sent": {}}
        sent_map = state.get("sent") or {}
        prev_blk, prev_key = build_tail_tomorrow_preview(ref_map, holding_codes, trade_date, now_bj, sent_map, sh_bull20, is_diverge, is_scissor=is_scissor)
        morn_blk, _ = build_morning_brief_v160(holdings, buy_cands, {}, ref_map, trade_date, now_bj, sent_map, sh_bull20, sh_ma20, is_diverge, is_scissor=is_scissor)
        if (not prev_blk) and (not morn_blk):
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
    max_prio = 0

    # A) 持仓全天自动守护（卖10防针/早保本/锁利 + 卖7提示 + 昨涨停防卖飞护盾 + 提纯差词 + 主板异动红线）
    for item in holdings:
        code = str(item["code"]).strip()
        q = qt_map.get(v98.code_to_symbol(code))
        if not q:
            continue
        hold_date = str(item.get("hold_date") or "").strip()
        hold_days = calc_hold_trade_days(hold_date, trade_date, trade_dates)
        sent_set = set(sent_map.get(code) or [])
        if time_phase != "CALL_AUCTION":
            bad_red, bad_yellow, prev_is_zt, g3, g10 = inspect_holding_bad_tags(item, q, idx_map, is_live, from_open)
        else:
            ref_r = ref_map.get(code) or {}
            bad_red, bad_yellow, prev_is_zt, g3, g10 = [], [], bool(ref_r.get("prev_is_zt")), 0.0, 0.0
        events, mark_keys, new_peak, sum_line = evaluate_holding_events(
            item, q, ref_map.get(code), trade_date, time_phase, now_bj, hold_days, sent_set,
            bad_red=bad_red, bad_yellow=bad_yellow, prev_is_zt=prev_is_zt, g3=g3, g10=g10,
        )
        all_summaries.append("💼 " + sum_line)
        old_peak = v98.to_float(item.get("hold_peak"), 0.0)
        if new_peak > old_peak + 1e-4 or item.get("hold_peak") is None:
            item["hold_peak"] = new_peak
            if not item.get("hold_date"):
                item["hold_date"] = trade_date
            pool_dirty = True
            if code in vault and isinstance(vault[code], dict):
                vault[code]["hold_peak"] = new_peak
                if not vault[code].get("hold_date"):
                    vault[code]["hold_date"] = trade_date
                vault_dirty = True
        if events:
            events.sort(key=lambda x: x[0], reverse=True)
            if events[0][0] > max_prio:
                max_prio = events[0][0]
            pending_marks[code] = sorted(sent_set.union(mark_keys))
            zt_badge = " · 🚀昨板护盾" if prev_is_zt else ""
            block = [f"#### 💼 持仓 {q['name']}({code}) · T+{hold_days}{zt_badge}"]
            for _, tag, msg in events:
                block.append(f"- **{tag}**：{msg}")
            sell_blocks.append("\n".join(block))

    # B) T+1 温和低吸买点全天自动监测（Top 3 分仓 + 右侧拐头 + 防逆向飞刀 + 剪刀差降仓）
    for rank_i, item in enumerate(buy_cands, start=1):
        code = str(item["code"]).strip()
        q = qt_map.get(v98.code_to_symbol(code))
        if not q:
            continue
        buy_state_key = f"BUY_{code}"
        sent_set = set(sent_map.get(buy_state_key) or [])
        events, mark_keys, sum_line = evaluate_buy_point_events(
            item, q, ref_map.get(code), trade_date, time_phase, now_bj, sent_set,
            rank_idx=rank_i, is_scissor=is_scissor, ma3_low=ma3_low,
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

    # C) 14:48~15:06 明日低吸预案（Top 1~3）
    morn_blk, morn_key = build_morning_brief_v160(holdings, buy_cands, qt_map, ref_map, trade_date, now_bj, sent_map, sh_bull20, sh_ma20, is_diverge, is_scissor=is_scissor)
    if morn_blk and morn_key:
        buy_blocks.insert(0, morn_blk)
        pending_marks[morn_key] = ["SENT"]
        if max_prio < 75:
            max_prio = 75
    prev_blk, prev_key = build_tail_tomorrow_preview(ref_map, holding_codes, trade_date, now_bj, sent_map, sh_bull20, is_diverge, is_scissor=is_scissor)
    if prev_blk and prev_key:
        buy_blocks.append(prev_blk)
        pending_marks[prev_key] = ["SENT"]
        if max_prio < 72:
            max_prio = 72

    if pool_dirty:
        save_json(POOL_FILE, pool)
        print("已将刷新后的持仓最高价(hold_peak)写回 stock_pool.json。", flush=True)
    if vault_dirty:
        save_json(HOLDINGS_FILE, vault)
        print("已同步更新独立持仓保险箱 holdings.json。", flush=True)

    pages_url = get_pages_url()
    link_line = ("\n\n🌐 **[点此打开 V15.7 王牌超短交易驾驶舱](" + pages_url + ")**") if pages_url else ""
    sh_warn = f" ｜ ⚠️ **上证已破20日线({sh_ma20:.1f})·禁开新仓**" if (not sh_bull20 and sh_ma20 > 0) else (
        " ｜ ⚠️ **分化市·已锁死买点推送**" if is_diverge else (
            f" ｜ ⚠️ **权重剪刀差(上证{sh_pct_now:+.1f}%/中证1000 {z1000_pct_now:+.1f}%)·降半仓**" if is_scissor else ""
        )
    )

    all_blocks = sell_blocks + buy_blocks
    if all_blocks:
        has_sell = bool(sell_blocks)
        has_buy = bool(buy_blocks)
        if has_sell and has_buy:
            urgent_icon = "🚨" if max_prio >= 90 else "⚡"
            title = f"{urgent_icon} V15.7买卖双警报(持{len(sell_blocks)}/买{len(buy_blocks)}) {now_str}"
        elif has_sell:
            urgent_icon = "🚨" if max_prio >= 90 else ("🟠" if max_prio >= 80 else "🛡️")
            title = f"{urgent_icon} V15.7持仓守护异动({len(sell_blocks)}只) {now_str}"
        else:
            urgent_icon = "🟢" if max_prio >= 85 else "🔔"
            title = f"{urgent_icon} V15.7买点触发提醒({len(buy_blocks)}条) {now_str}"
        md_lines = [
            f"### {urgent_icon} 盯盘买卖全天自动提醒·V15.7（{now_str}）",
            f"> 持仓监控 `{len(holdings)}` 只（👑卖10防针/早保本） ｜ T+1买点监控 `{len(buy_cands)}` 只{sh_warn}",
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
            print("✅ V15.7买卖提醒已确认送达并写入当日防刷屏状态锁。", flush=True)
        else:
            print("⚠️ 推送未确认送达，保留未锁定状态以便下次巡检补发。", flush=True)
    else:
        print(f"✅ V15.7全天巡检平稳（{now_str}，持仓 {len(holdings)} 只 / T+1买点 {len(buy_cands)} 只，无新报警）。", flush=True)
        if force_test_push:
            title = f"🔔 盯盘V16.0连通测试与实况战报 {now_str}"
            md_text = (
                f"### 🔔 V16.0 盯盘买卖守护·通道连通战报（{now_str}）\n\n"
                f"> 通道状态：✅ **钉钉/推送已正常联通** ｜ 持仓 `{len(holdings)}` 只 ｜ T+1买点守护 `{len(buy_cands)}` 只{sh_warn}\n\n"
                + ("\n".join(f"- {s}" for s in all_summaries) if all_summaries else "- 当前暂无持仓与T+1守护标的（盘中触线、09:27早盘与14:40尾盘将自动弹窗提醒）")
                + link_line
            )
            send_notifications(title, md_text)


if __name__ == "__main__":
    main()