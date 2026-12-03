import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse
import urllib.request

import core_v98 as v98

HOLDINGS_FILE = "holdings.json"
POOL_FILE = "stock_pool.json"
DATA_FILE = "docs/data.json"
NEWS_OUT = "docs/news_radar.json"
ALERT_STATE_FILE = "hold_alert_state.json"

# 双通道（钉钉 + 微信 PushPlus / 企业微信）配置：配了哪个自动发哪个，同时配置即双通道同步推送！
DINGTALK_WEBHOOK = os.environ.get("DINGTALK_WEBHOOK", "").strip()
DINGTALK_SECRET = os.environ.get("DINGTALK_SECRET", "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
WECOM_WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()

V17_SELL_MODE = os.environ.get("V17_SELL_MODE", "sell7_t5").strip().lower()  # sell7_t5 | sell10_t5
V17_BUY_MODE = os.environ.get("V17_BUY_MODE", "m7").strip().lower()          # m7 | m8
DRY_RUN = str(os.environ.get("DRY_RUN", "")).strip().lower() in ("1", "true", "yes")

NEWS_MACRO_SWAN_RE = re.compile(
    r"加征关税|关税大幅上调|贸易战升级|全面制裁|列入实体清单|突发战争|导弹袭击|军事冲突升级|"
    r"股市熔断|突发停摆|超预期加息|证监会重拳|严查违规配资|IPO大幅提速|流动性骤紧|系统性金融风险"
)
NEWS_STK_SWAN_RE = re.compile(
    r"立案调查|证监会立案|被留置|采取强制措施|实控人被查|涉嫌违法违规|突发停产|全线停产|安全事故|"
    r"发生爆炸|发生火灾|产品大规模召回|业绩暴雷|大幅预亏|首亏|商誉大幅减值|清仓式减持|大额减持|"
    r"股东拟减持|债务违约|银行账户被冻结|退市风险|实施ST|警示函|反倾销调查|出口管制|断供|监管问询函"
)
NEWS_STK_GOOD_RE = re.compile(
    r"集体涨价|发布涨价函|产品提价|上调出厂价|重大技术突破|全球首创|打破国外垄断|中标.*?亿元|"
    r"签署.*?重大合同|重大资产重组|重磅并购|资产注入|获批上市|业绩大幅预增|净利润.*?(?:翻倍|预增[5-9]\d%|预增\d{3}%)|"
    r"扭亏为盈|大额回购|实控人增持|订单暴增|满产满销"
)
NEWS_NEGATION_RE = re.compile(r"辟谣|传闻不实|消息不实|予以否认|否认.*?传闻|尚未签署|未涉及|纯属谣言|澄清公告")


def _sf(v, default=0.0):
    try:
        if v is None or v == "":
            return default
        x = float(v)
        return default if (x != x) else x
    except Exception:
        return default


def _parse_wan(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    n = float(m.group(0))
    return n * 10000.0 if "亿" in s else n


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def load_merged_holdings_and_state():
    """三源合并加载持仓，同时返回 docs/data.json 完整看板状态（用于提取 T+1 可买标的与大盘天气）"""
    merged = {}
    vault = _load_json(HOLDINGS_FILE, {})
    if isinstance(vault, dict):
        for c, info in vault.items():
            if isinstance(info, dict) and _sf(info.get("hold_cost")) > 0:
                code = str(info.get("code") or c).strip()
                merged[code] = dict(info, code=code)

    pool = _load_json(POOL_FILE, [])
    if isinstance(pool, list):
        for it in pool:
            if isinstance(it, dict) and _sf(it.get("hold_cost")) > 0:
                code = str(it.get("code") or "").strip()
                if code and code not in merged:
                    merged[code] = {
                        "code": code,
                        "name": str(it.get("name") or code),
                        "hold_cost": _sf(it.get("hold_cost")),
                        "hold_peak": _sf(it.get("hold_peak"), _sf(it.get("hold_cost"))),
                        "hold_dd_pct": _sf(it.get("hold_dd_pct"), 3.5),
                        "hold_half_sell_px": _sf(it.get("hold_half_sell_px")) or None,
                        "hold_date": str(it.get("hold_date") or ""),
                    }

    data = _load_json(DATA_FILE, {})
    if not isinstance(data, dict):
        data = {}
    rows = data.get("rows") if isinstance(data.get("rows"), list) else []
    row_meta = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        row_meta[code] = r
        if _sf(r.get("hold_cost")) > 0 and code not in merged:
            merged[code] = {
                "code": code,
                "name": str(r.get("name") or code),
                "hold_cost": _sf(r.get("hold_cost")),
                "hold_peak": _sf(r.get("hold_peak"), _sf(r.get("hold_cost"))),
                "hold_dd_pct": _sf(r.get("hold_dd_pct"), 3.5),
                "hold_half_sell_px": _sf(r.get("hold_half_sell_px")) or None,
                "hold_date": str(r.get("hold_date") or ""),
            }
    return merged, row_meta, data


def calc_trade_days_held(hold_date: str, today_str: str, idx_map=None) -> int:
    hd = str(hold_date or "").strip()[:10]
    td = str(today_str or "").strip()[:10]
    if not hd or not td or hd >= td:
        return 0
    if isinstance(idx_map, dict) and idx_map:
        return sum(1 for d in idx_map.keys() if hd < d <= td)
    try:
        d0 = datetime.date.fromisoformat(hd)
        d1 = datetime.date.fromisoformat(td)
        cnt = 0
        cur = d0 + datetime.timedelta(days=1)
        while cur <= d1:
            if cur.weekday() < 5:
                cnt += 1
            cur += datetime.timedelta(days=1)
        return cnt
    except Exception:
        return 0


def _http_get_text(url: str, timeout: int = 6) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def fetch_fast_news_7x24() -> list:
    items = []
    try:
        url = f"https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=35&req_trace={int(time.time()*1000)}"
        obj = json.loads(_http_get_text(url, timeout=6))
        for x in (obj.get("data") or {}).get("fastNewsList") or []:
            title = str(x.get("title") or "").strip()
            digest = re.sub(r"<[^>]+>", "", str(x.get("summary") or x.get("digest") or "")).strip()
            text = f"【{title}】{digest}" if (title and title not in digest) else (digest or title)
            st = str(x.get("showTime") or "").strip()
            codes = [re.sub(r"\D", "", str(s))[-6:] for s in (x.get("stockList") or []) if len(re.sub(r"\D", "", str(s))) >= 6]
            if text:
                items.append({
                    "id": f"em_{x.get('code') or title[:18]}",
                    "source": "东财7×24",
                    "time_hm": st[5:16] if len(st) >= 16 else st,
                    "time_full": st,
                    "title": title or text[:42],
                    "text": text[:200],
                    "codes": codes,
                })
    except Exception:
        pass
    try:
        url = "https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=35&zhibo_id=152&tag_id=0&dire=f&dpc=1"
        obj = json.loads(_http_get_text(url, timeout=6))
        for x in (((obj.get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or []:
            text = re.sub(r"<[^>]+>", "", str(x.get("rich_text") or "")).strip()
            st = str(x.get("create_time") or "").strip()
            m_t = re.match(r"^【([^】]{2,50})】", text)
            if text:
                items.append({
                    "id": f"sina_{x.get('id') or text[:18]}",
                    "source": "新浪7×24",
                    "time_hm": st[5:16] if len(st) >= 16 else st,
                    "time_full": st,
                    "title": m_t.group(1) if m_t else text[:42],
                    "text": text[:200],
                    "codes": [],
                })
    except Exception:
        pass
    return items


def match_news_alerts(news_items: list, holdings: dict, row_meta: dict) -> tuple:
    """将 7×24 快讯同时与持仓股、T+1 待买股及宏观黑天鹅碰撞"""
    stock_news = {}
    radar_alerts = []
    seen_fp = set()
    targets = []
    seen_codes = set()

    for code, h in holdings.items():
        nm = str(h.get("name") or (row_meta.get(code) or {}).get("name") or code).strip()
        clean_nm = re.sub(r"^(?:\*?ST|S\*ST|SST|N|C)", "", nm).strip()
        targets.append((code, nm, clean_nm, "HOLD"))
        seen_codes.add(code)

    for code, r in (row_meta or {}).items():
        if code in seen_codes:
            continue
        if r.get("pool_type") in ("LOW_QI", "DI_TO_QI") or r.get("is_t1_dip_watch"):
            nm = str(r.get("name") or code).strip()
            clean_nm = re.sub(r"^(?:\*?ST|S\*ST|SST|N|C)", "", nm).strip()
            targets.append((code, nm, clean_nm, "T1_BUY"))
            seen_codes.add(code)

    for it in news_items or []:
        text = str(it.get("text") or "").strip()
        if not text:
            continue
        is_neg = bool(NEWS_NEGATION_RE.search(text))
        m_stk_bad = NEWS_STK_SWAN_RE.search(text)
        m_stk_good = None if is_neg else NEWS_STK_GOOD_RE.search(text)
        m_mac_bad = NEWS_MACRO_SWAN_RE.search(text)

        c_set = set(it.get("codes") or [])
        hits = []
        for code, nm, clean_nm, role in targets:
            if code in c_set or (len(clean_nm) >= 2 and clean_nm in text) or code in text:
                hits.append({"code": code, "name": nm, "role": role})

        if hits and (m_stk_bad or m_stk_good):
            is_bad = bool(m_stk_bad)
            kw = m_stk_bad.group(0) if is_bad else m_stk_good.group(0)
            has_hold = any(x["role"] == "HOLD" for x in hits)
            fp = re.sub(r"\W+", "", str(it.get("title") or text))[:22]
            if fp not in seen_fp:
                seen_fp.add(fp)
                alert_obj = {
                    "id": it.get("id"),
                    "kind": "black_swan" if is_bad else "catalyst",
                    "scope": "stock",
                    "prio": (99 if has_hold else 94) if is_bad else (84 if has_hold else 76),
                    "badge": f"🦢 个股黑天鹅[{kw}]" if is_bad else f"🔥 个股超级利好[{kw}]",
                    "kw": kw,
                    "source": it.get("source"),
                    "time_hm": it.get("time_hm"),
                    "time_full": it.get("time_full"),
                    "title": it.get("title"),
                    "text": text[:150],
                    "affected": hits,
                    "action": (
                        "持仓突发黑天鹅！不等-4.5%止损，优先反抽离场避险！"
                        if (is_bad and has_hold)
                        else ("备选股突发黑天鹅！立刻放弃低吸！" if is_bad else "持仓/备选突发催化，留意盘口承接！")
                    ),
                }
                radar_alerts.append(alert_obj)
                for hf in hits:
                    cur_a = stock_news.get(hf["code"])
                    if (cur_a is None) or (alert_obj["kind"] == "black_swan" and cur_a["kind"] != "black_swan"):
                        stock_news[hf["code"]] = alert_obj
        elif m_mac_bad:
            kw = m_mac_bad.group(0)
            fp = re.sub(r"\W+", "", str(it.get("title") or text))[:22]
            if fp not in seen_fp:
                seen_fp.add(fp)
                radar_alerts.append({
                    "id": it.get("id"),
                    "kind": "black_swan",
                    "scope": "macro",
                    "prio": 95,
                    "badge": f"⛈️ 宏观黑天鹅[{kw}]",
                    "kw": kw,
                    "source": it.get("source"),
                    "time_hm": it.get("time_hm"),
                    "time_full": it.get("time_full"),
                    "title": it.get("title"),
                    "text": text[:150],
                    "affected": [],
                    "action": "系统性突发利空！管住手禁开新仓，持仓严守均价与-4.5%止损！",
                })
    radar_alerts.sort(key=lambda x: (-int(x.get("prio") or 0), str(x.get("time_full") or "")))
    return stock_news, radar_alerts[:12]


# ==================== 模块一：V17.0 持仓 5 级卖出强闹钟 ====================
def evaluate_v17_holding_alarm(h: dict, price: float, chg_pct: float, hold_days: int, now_hm: int, meta: dict = None, news_alert: dict = None, sell_mode: str = "sell7_t5"):
    cost = _sf(h.get("hold_cost"))
    if cost <= 0 or price <= 0:
        return None
    half_px = _sf(h.get("hold_half_sell_px"))
    half_sold = half_px > 0
    peak = max(_sf(h.get("hold_peak"), cost), cost, price)
    dd_limit = min(max(_sf(h.get("hold_dd_pct"), 3.5), 1.0), 15.0)
    pnl = (price - cost) / cost * 100.0
    peak_pnl = (peak - cost) / cost * 100.0
    dd_from_peak = max(0.0, (peak - price) / peak * 100.0) if peak > 0 else 0.0

    meta = meta or {}
    is_zt = bool(meta.get("is_zt")) or chg_pct >= 9.75
    prev_zt = bool(meta.get("prev_is_zt"))
    has_red_tag = bool(meta.get("has_fatal_risk")) or bool(meta.get("bad_red_tags"))
    red_tags = "/".join(meta.get("bad_red_tags") or []) or "雷/落/破"

    stop45 = round(cost * 0.955, 2)
    eff_be = round(max(0.01, 2.0 * cost - half_px * 0.998 + cost * 0.002), 2) if half_sold else round(cost * 1.002, 2)
    split30 = round(cost * 1.030, 2)
    tp70 = round(cost * 1.070, 2)
    lock5 = round(cost * 1.050, 2)
    use_s7 = (sell_mode != "sell10_t5")

    cond_lines = [
        f"• 成本 `{cost:.2f}` ｜ 现价 `{price:.2f}` (`{pnl:+.2f}%`) ｜ 持仓第 `{hold_days}/5` 交易日",
        f"• 防针损(-4.5%) `{stop45:.2f}` ｜ 保本 `{eff_be:.2f}` ｜ 卖半(+3%) `{split30:.2f}` ｜ 止盈(+7%/锁+5%) `{tp70:.2f}` / `{lock5:.2f}`",
    ]

    if news_alert and news_alert.get("kind") == "black_swan":
        return {
            "level_code": f"L1_SWAN_{news_alert.get('kw', '')}", "priority": 100,
            "title": f"🦢 【L1 持仓黑天鹅逃生】{h.get('name')}({h.get('code')})",
            "action": f"命中黑天鹅【{news_alert.get('kw')}】：{news_alert.get('title')} → **不等 -4.5% 止损，优先反抽离场避险！**",
            "cond_lines": cond_lines,
        }
    if (not is_zt) and ((not half_sold and pnl <= -4.5) or (half_sold and price <= max(stop45, eff_be) and pnl < 0)):
        return {
            "level_code": "L1_SL45", "priority": 98,
            "title": f"🚨 【L1 触-4.5%硬止损·立刻卖】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"已跌破 -4.5% 防针硬止损 `{stop45:.2f}`（V17铁律：破线后T+2/T+3变红率0%），**立刻市价砍仓认错！**",
            "cond_lines": cond_lines,
        }
    if (not is_zt) and has_red_tag:
        return {
            "level_code": "L1_RED_TAG", "priority": 95,
            "title": f"🚨 【L1 逃顶红牌·优先撤】{h.get('name')}({h.get('code')}) [{red_tags}]",
            "action": f"盘面亮出逃顶红牌【{red_tags}】，**反抽无力立刻清仓保本金！**",
            "cond_lines": cond_lines,
        }
    if (not is_zt) and (half_sold or peak_pnl >= 2.5) and pnl <= 0.2:
        return {
            "level_code": "L1_BREAKEVEN", "priority": 92,
            "title": f"🛡️ 【L1 触保本底线·平盘走】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"曾最高盈利 `+{peak_pnl:.1f}%`，现已回吐至保本底线 `{eff_be:.2f}`，**严禁盈利变亏损，立刻清仓！**",
            "cond_lines": cond_lines,
        }
    if is_zt:
        return None
    if prev_zt and chg_pct >= 0:
        if now_hm >= (14 * 60 + 25) and chg_pct < 4.5:
            return {
                "level_code": "L3_PREV_ZT_TAIL", "priority": 88,
                "title": f"🟠 【昨涨停尾盘未封·落袋】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
                "action": "昨涨停股 14:30 尾盘未能封二板，**按纪律兑现落袋！**",
                "cond_lines": cond_lines,
            }
        return None
    if use_s7 and (not half_sold) and pnl >= 3.0:
        return {
            "level_code": "L2_SELL7_HALF", "priority": 86,
            "title": f"🎯 【L2 触+3%卖半落袋】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"已冲破 `+3.0%` 卖半线 `{split30:.2f}`！**立刻卖出 1/2 仓位落袋**，余半止损单改挂保本价 `{eff_be:.2f}` 拿满 T+5！",
            "cond_lines": cond_lines,
        }
    if use_s7 and half_sold and pnl >= 7.0:
        return {
            "level_code": "L3_SELL7_TP7", "priority": 85,
            "title": f"🔥 【L3 触+7%全清止盈】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"余半底仓已冲破 `+7.0%` 止盈线 `{tp70:.2f}`，**果断全仓落袋收官！**",
            "cond_lines": cond_lines,
        }
    if (not use_s7) and peak_pnl >= 6.0 and pnl <= 5.0:
        return {
            "level_code": "L3_SELL10_LOCK5", "priority": 85,
            "title": f"🟠 【L3 卖10触+5%锁利】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"最高曾盈 `+{peak_pnl:.1f}%` 现回落至 `+5%` 移动线 `{lock5:.2f}`，**果断全仓落袋！**",
            "cond_lines": cond_lines,
        }
    if peak_pnl >= 8.0 and dd_from_peak >= dd_limit:
        return {
            "level_code": "L3_TRAIL_DD", "priority": 84,
            "title": f"🟠 【L3 高位回撤锁利】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"较最高 `{peak:.2f}` 已回撤 `{dd_from_peak:.1f}%`（超 `{dd_limit}%`），**立刻锁定利润！**",
            "cond_lines": cond_lines,
        }
    if hold_days >= 5 and now_hm >= (14 * 60 + 35):
        return {
            "level_code": "L4_T5_CLOSE", "priority": 82,
            "title": f"⏰ 【L4 满T+5到期清仓】{h.get('name')}({h.get('code')}) {pnl:+.2f}%",
            "action": f"已持满第 `{hold_days}/5` 交易日且未封涨停（V17.0 对称T+5铁律），**请于 14:50 前清仓闭环、释放现金！**",
            "cond_lines": cond_lines,
        }
    if news_alert and news_alert.get("kind") == "catalyst":
        return {
            "level_code": f"L5_CAT_{news_alert.get('kw', '')}", "priority": 70,
            "title": f"🔥 【L5 持仓突发利好】{h.get('name')}({h.get('code')})",
            "action": f"命中催化【{news_alert.get('kw')}】：{news_alert.get('title')} → **启动防卖飞护盾，水上换手别被震洗出局！**",
            "cond_lines": cond_lines,
        }
    return None


# ==================== 模块二：V17.0 T+1 买点 3 级强闹钟（严格执行5毒瘤红锁） ====================
def check_v17_market_buy_gate(state_data: dict, now_bj: datetime.datetime) -> tuple:
    """校验宏观天气与星期总闸：返回 (allowed: bool, reason: str)"""
    if now_bj.weekday() == 4:
        return False, "周五禁开新仓(防周末黑天鹅)"
    if now_bj.weekday() >= 5:
        return False, "周末休市"
    if state_data.get("sh_bull20") is False:
        return False, f"上证破20日线({state_data.get('sh_ma20')})"
    mb = state_data.get("market_breadth") or {}
    if mb.get("is_diverge"):
        return False, f"分化绞肉市(涨{mb.get('up_ratio')}%)"
    if mb.get("is_freeze"):
        return False, f"多头冰点(涨{mb.get('up_ratio')}%)"
    ma3 = mb.get("ma3_up_ratio")
    if ma3 is not None and _sf(ma3, 50.0) < 45.0:
        return False, f"3日广度均{ma3}%<45%"
    return True, "满血绿灯"


def is_v17_t1_buy_candidate(r: dict, today_str: str, holdings: dict, news_alert: dict = None) -> tuple:
    """
    严格按 V17.0 5毒瘤铁律判定是否为今日 T+1 可买双核候选：
    返回 (ok: bool, tier: 'S'|'A'|'', reason: str)
    """
    code = str(r.get("code") or "").strip()
    if not code or code in holdings or _sf(r.get("hold_cost")) > 0:
        return False, "", "已持仓"
    pt = str(r.get("pool_type") or "")
    if pt not in ("LOW_QI", "DI_TO_QI"):
        return False, "", "非V17双核"
    # 必须是昨日信号转入今日 T+1（严禁 T0 当日新选触发买点）
    sig_d = str(r.get("signal_date") or r.get("tech_date") or "").strip()[:10]
    is_t1 = bool(r.get("is_t1_dip_watch")) or (bool(sig_d) and sig_d < today_str)
    if not is_t1:
        return False, "", "T0新选今日不买"
    if r.get("is_loss") or r.get("has_fatal_risk") or (news_alert and news_alert.get("kind") == "black_swan"):
        return False, "", "亏损/排雷/黑天鹅"
    ln = int(_sf(r.get("lights"), 0))
    if ln <= 2:
        return False, "", f"{ln}灯极弱毒瘤"
    if pt == "DI_TO_QI" and ln >= 6:
        return False, "", "6灯过热底→启毒瘤"
    if pt == "LOW_QI" and ln > 4:
        return False, "", f"{ln}灯非低灯"
    vr5 = r.get("vol_ratio5")
    if vr5 is not None and _sf(vr5, 1.5) > 3.0:
        return False, "", f"爆天量({vr5}x>3x)"

    # 必须通过老王明暗盘真金验资（使用今日或昨日锁定的老王数据）
    mp_raw = r.get("lw_mingpan") if r.get("lw_mingpan") not in (None, "") else r.get("signal_lw_mp")
    ap_raw = r.get("lw_anpan") if r.get("lw_anpan") not in (None, "") else r.get("signal_lw_ap")
    mp_w, ap_w = _parse_wan(mp_raw), _parse_wan(ap_raw)
    if mp_w is None and ap_w is None:
        return False, "", "未过老王验资"
    m_v = mp_w or 0.0
    a_v = ap_w or 0.0
    if m_v > 0 and a_v < 0:
        return False, "", "老王明拉暗砸诱多"
    lw_pass = a_v > 0 and ((m_v > 0) or (m_v + a_v >= 0) or (a_v >= abs(m_v) * 0.55))
    if not lw_pass:
        return False, "", "老王资金未达标"

    tier = "S" if (pt == "LOW_QI" and 3 <= ln <= 4) else "A"
    return True, tier, "达标"


def evaluate_v17_buy_alarm(r: dict, tier: str, open_px: float, price: float, prev_close: float, now_hm: int, buy_mode: str = "m7"):
    """
    V17.0 买点 3 级闹钟：
    - B1 (09:26~09:35): 竞价开盘窗验收（确认是否落入 -3.0%~+1.0%，并提醒 09:45 前管住手）
    - B2 (09:45~10:15): 仅 M8 模式 + S级 3~4灯启 → 第一枪先买半仓防直拉提醒
    - B3 (09:45~14:50): 回踩 -1.5% 绿买区实盘低吸触发提醒（开盘合格 + 未破 -4.5% 止损）
    """
    sig_c = _sf(r.get("signal_close")) or prev_close or _sf(r.get("tech_close"))
    if sig_c <= 0 or open_px <= 0 or price <= 0:
        return None
    op_pct = (open_px - sig_c) / sig_c * 100.0
    dip_px = round(sig_c * 0.985, 2)
    stop_px = round(dip_px * 0.955, 2)
    open_ok = (-3.0 <= op_pct <= 1.0)
    pos_txt = "45%仓" if tier == "S" else "25%仓"
    tier_cn = "👑S级·3~4灯启" if tier == "S" else "🔥A级·3~5灯底→启"
    name, code = str(r.get("name") or r.get("code")), str(r.get("code") or "")

    # 1) B1 集合竞价开盘窗验收 (09:26 ~ 09:35)
    if (9 * 60 + 26) <= now_hm <= (9 * 60 + 35):
        if open_ok:
            return {
                "level_code": "B1_AUCTION_OK", "priority": 80,
                "title": f"🔔 【B1 竞价合格·盯紧买点】{name}({code}) {tier_cn}",
                "action": (
                    f"今日开盘 `{open_px:.2f}` (`{op_pct:+.2f}%`) **落入 -3%~+1% 黄金窗！**\n"
                    f"• **09:30~09:45 严禁下单**（躲假摔飞刀）\n"
                    f"• **09:45 后**：{'S级M8先买半防直拉 + 踩' + f'`{dip_px:.2f}`补半' if (buy_mode == 'm8' and tier == 'S') else f'等回踩 `{dip_px:.2f}`(-1.5%)缩量拐头买（建议 {pos_txt}）'}"
                ),
                "cond_lines": [f"• 昨收 `{sig_c:.2f}` ｜ 绿吸位(-1.5%) `{dip_px:.2f}` ｜ 买后防针损(-4.5%) `{stop_px:.2f}`"],
            }
        return {
            "level_code": "B1_AUCTION_SKIP", "priority": 65,
            "title": f"🛑 【B1 竞价超窗·今日放弃】{name}({code}) 开{op_pct:+.2f}%",
            "action": f"今日开盘 `{op_pct:+.2f}%` 超出 `-3.0%~+1.0%` 黄金窗（{'高开砸回盲测大亏' if op_pct > 1.0 else '低开核按防接飞刀'}），**今日直接放弃不接！**",
            "cond_lines": [f"• 昨收 `{sig_c:.2f}` ｜ 今日开盘 `{open_px:.2f}` (`{op_pct:+.2f}%`)"],
        }

    # 09:30 ~ 09:44 绝对禁买静默窗口
    if now_hm < (9 * 60 + 45) or (not open_ok):
        return None
    if price <= stop_px:
        return None  # 已破止损红线，严禁推买点接飞刀

    # 2) B3 盘中回踩 -1.5% 绿买区触发（最高优先级买点）
    if (9 * 60 + 45) <= now_hm <= (14 * 60 + 50) and price <= dip_px * 1.006:
        return {
            "level_code": "B3_DIP15_HIT", "priority": 90,
            "title": f"🟢 【B3 绿买区触发·看拐头吸】{name}({code}) {tier_cn}",
            "action": (
                f"现价 `{price:.2f}` 已踩入 **`-1.5%` 绿买区 (`{dip_px:.2f}`)**！\n"
                f"👉 立刻看分时：只要**连续 3 分钟不再创新低 + 回调缩量 + 均价不下压**，按卖一价买进（建议 **{pos_txt}**）；买后立刻记持仓并挂 `-4.5%` 止损单 `{stop_px:.2f}`！"
            ),
            "cond_lines": [
                f"• 开盘 `{open_px:.2f}` (`{op_pct:+.2f}%`) ｜ 现价 `{price:.2f}` ｜ 绿吸参考 `{dip_px:.2f}`",
                f"• 买后防守：止损 `{stop_px:.2f}` ｜ 卖7卖半 `{round(dip_px*1.03,2):.2f}` ｜ 满 T+5 闭环",
            ],
        }

    # 3) B2 M8 防踏空第一枪提醒（仅 M8 模式 + S级 3~4灯启，09:45~10:15 站稳未跳水）
    if buy_mode == "m8" and tier == "S" and (9 * 60 + 45) <= now_hm <= (10 * 60 + 15):
        if price >= sig_c * 0.985 and price <= sig_c * 1.035:
            return {
                "level_code": "B2_M8_FIRST_HALF", "priority": 84,
                "title": f"🏆 【B2 M8双枪首枪·S级防踏空】{name}({code})",
                "action": (
                    f"已过 09:45 假摔窗且现价 `{price:.2f}` 稳步承接！按 **M8 防踏空双枪**：\n"
                    f"👉 **现在可先买一半底仓（总本金 22.5%）防直接拉飞**；若盘中回踩 `{dip_px:.2f}`(-1.5%) 再补齐另一半！"
                ),
                "cond_lines": [f"• 开盘 `{open_px:.2f}` (`{op_pct:+.2f}%`) ｜ 现价 `{price:.2f}` ｜ 补仓绿吸位 `{dip_px:.2f}`"],
            }
    return None


# ==================== 模块三：微信 + 钉钉 双通道并行推送引擎 ====================
def send_dingtalk_markdown(title: str, text_md: str) -> bool:
    if not DINGTALK_WEBHOOK:
        return False
    if DRY_RUN:
        print(f"[DRY_RUN][DingTalk] {title}", flush=True)
        return True
    url = DINGTALK_WEBHOOK
    if DINGTALK_SECRET:
        ts = str(round(time.time() * 1000))
        sign_str = f"{ts}\n{DINGTALK_SECRET}".encode("utf-8")
        hmac_code = hmac.new(DINGTALK_SECRET.encode("utf-8"), sign_str, digestmod=hashlib.sha256).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}timestamp={ts}&sign={sign}"
    payload = json.dumps({"msgtype": "markdown", "markdown": {"title": title, "text": text_md}}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            print(f"[DingTalk OK] {title} -> {body[:100]}", flush=True)
            return True
    except Exception as e:
        print(f"[DingTalk FAIL] {e}", flush=True)
        return False


def send_wechat_pushplus(title: str, text_md: str) -> bool:
    """微信通道 1：PushPlus（免费微信服务号直达，支持 Markdown）"""
    if not PUSHPLUS_TOKEN:
        return False
    if DRY_RUN:
        print(f"[DRY_RUN][WeChat-PushPlus] {title}", flush=True)
        return True
    payload = json.dumps({
        "token": PUSHPLUS_TOKEN,
        "title": title[:96],
        "content": text_md,
        "template": "markdown",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://www.pushplus.plus/send",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            print(f"[WeChat-PushPlus OK] {title} -> {body[:100]}", flush=True)
            return True
    except Exception as e:
        print(f"[WeChat-PushPlus FAIL] {e}", flush=True)
        return False


def send_wecom_markdown(title: str, text_md: str) -> bool:
    """微信通道 2（可选）：企业微信群机器人 Webhook（直接在个人微信收消息）"""
    if not WECOM_WEBHOOK:
        return False
    if DRY_RUN:
        print(f"[DRY_RUN][WeCom] {title}", flush=True)
        return True
    payload = json.dumps({"msgtype": "markdown", "markdown": {"content": text_md}}).encode("utf-8")
    req = urllib.request.Request(WECOM_WEBHOOK, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            print(f"[WeCom OK] {title} -> {body[:100]}", flush=True)
            return True
    except Exception as e:
        print(f"[WeCom FAIL] {e}", flush=True)
        return False


def dispatch_dual_channel(title: str, text_md: str) -> dict:
    """微信 + 钉钉 双通道并行分发：任一通道异常绝不阻塞另一通道！"""
    res = {
        "dingtalk": send_dingtalk_markdown(title, text_md),
        "wechat_pushplus": send_wechat_pushplus(title, text_md),
        "wecom": send_wecom_markdown(title, text_md),
    }
    res["any_ok"] = any(res.values())
    if not any([DINGTALK_WEBHOOK, PUSHPLUS_TOKEN, WECOM_WEBHOOK]):
        print(f"[未配置钉钉或微信Secret，控制台打印提醒]\n{title}\n{text_md}\n", flush=True)
    return res


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_hm = now_bj.hour * 60 + now_bj.minute
    print(
        f"🔔 V17.1 买卖全链路双通道闹钟(微信+钉钉)启动 "
        f"({now_bj.strftime('%Y-%m-%d %H:%M:%S')} | 买={V17_BUY_MODE} 卖={V17_SELL_MODE})",
        flush=True,
    )

    holdings, row_meta, state_data = load_merged_holdings_and_state()
    news_items = fetch_fast_news_7x24()
    stock_news, radar_alerts = match_news_alerts(news_items, holdings, row_meta)
    _save_json(NEWS_OUT, {
        "updated_at": now_bj.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(radar_alerts),
        "items": radar_alerts,
    })
    print(f"  7×24 快讯扫描完毕：拉取 {len(news_items)} 条，命中高危/催化 {len(radar_alerts)} 条", flush=True)

    # 筛选今日 V17.0 T+1 买点候选股
    mkt_buy_ok, mkt_reason = check_v17_market_buy_gate(state_data, now_bj)
    buy_candidates = []
    if mkt_buy_ok:
        for code, r in row_meta.items():
            ok_c, tier, _ = is_v17_t1_buy_candidate(r, today_str, holdings, stock_news.get(code))
            if ok_c:
                buy_candidates.append((code, tier, r))

    all_watch_codes = sorted(set(list(holdings.keys()) + [x[0] for x in buy_candidates]))
    if not all_watch_codes:
        print(f"  无持仓且无今日达标 T+1 买点候选（天气门禁：{mkt_reason}），静默退出。", flush=True)
        return

    syms = [v98.code_to_symbol(c) for c in all_watch_codes]
    qt_map = v98.fetch_qt_batch(syms + ["sh000001"])
    sh_q = qt_map.get("sh000001")
    idx_map = {}
    try:
        idx_map, _ = v98.build_index_map(sh_q, days=30)
    except Exception:
        idx_map = {}

    alert_state = _load_json(ALERT_STATE_FILE, {})
    if alert_state.get("date") != today_str:
        alert_state = {"date": today_str, "sent": {}}
    sent_map = alert_state.setdefault("sent", {})

    vault = _load_json(HOLDINGS_FILE, {})
    vault_dirty = False
    alerts_to_send = []

    # 1) 巡检持仓股卖出闹钟
    for code, h in holdings.items():
        q = qt_map.get(v98.code_to_symbol(code)) or {}
        price = _sf(q.get("close")) or _sf((row_meta.get(code) or {}).get("price"))
        prev_c = _sf(q.get("prev_close")) or _sf((row_meta.get(code) or {}).get("prev_close"))
        chg_pct = ((price - prev_c) / prev_c * 100.0) if (price > 0 and prev_c > 0) else _sf((row_meta.get(code) or {}).get("change_pct"))
        if price > _sf(h.get("hold_peak")):
            h["hold_peak"] = round(price, 3)
            if isinstance(vault, dict) and code in vault:
                vault[code]["hold_peak"] = round(price, 3)
                vault_dirty = True
        hold_days = calc_trade_days_held(h.get("hold_date"), today_str, idx_map)
        alarm = evaluate_v17_holding_alarm(
            h=h, price=price, chg_pct=chg_pct, hold_days=hold_days,
            now_hm=now_hm, meta=row_meta.get(code), news_alert=stock_news.get(code),
            sell_mode=V17_SELL_MODE,
        )
        if alarm:
            dk = f"SELL:{code}:{alarm['level_code']}"
            if not sent_map.get(dk):
                alerts_to_send.append((dk, alarm))

    # 2) 巡检 T+1 达标股买点闹钟
    for code, tier, r in buy_candidates:
        q = qt_map.get(v98.code_to_symbol(code)) or {}
        price = _sf(q.get("close")) or _sf(r.get("price"))
        open_px = _sf(q.get("open")) or _sf(r.get("day_open")) or price
        prev_c = _sf(q.get("prev_close")) or _sf(r.get("prev_close"))
        alarm = evaluate_v17_buy_alarm(
            r=r, tier=tier, open_px=open_px, price=price, prev_close=prev_c,
            now_hm=now_hm, buy_mode=V17_BUY_MODE,
        )
        if alarm:
            dk = f"BUY:{code}:{alarm['level_code']}"
            if not sent_map.get(dk):
                alerts_to_send.append((dk, alarm))

    if vault_dirty:
        _save_json(HOLDINGS_FILE, vault)

    alerts_to_send.sort(key=lambda x: -int(x[1]["priority"]))
    for dk, al in alerts_to_send:
        md = (
            f"### {al['title']}\n\n"
            f"{al['action']}\n\n"
            + "\n".join(al["cond_lines"])
            + f"\n\n> 时间：{now_bj.strftime('%H:%M:%S')} ｜ V17.1 双通道(微信+钉钉) ｜ 买:`{V17_BUY_MODE}` 卖:`{V17_SELL_MODE}`"
        )
        res = dispatch_dual_channel(al["title"], md)
        if res["any_ok"]:
            sent_map[dk] = now_bj.strftime("%H:%M:%S")

    _save_json(ALERT_STATE_FILE, alert_state)
    print(
        f"✅ V17.1 巡检完成：持仓 {len(holdings)} 只 / T+1候选 {len(buy_candidates)} 只 / 新推送 {len(alerts_to_send)} 条",
        flush=True,
    )


if __name__ == "__main__":
    main()