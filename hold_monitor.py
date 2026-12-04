import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse
import requests

import core_v98 as v98

# ==================== V18.0 唯一真源盘中双通道闹钟（微信 + 钉钉 + 7×24黑天鹅雷达） ====================
HOLDINGS_FILE = "holdings.json"
POOL_FILE = "stock_pool.json"
DATA_FILE = "docs/data.json"
ALERT_STATE_FILE = "hold_alert_state.json"
NEWS_RADAR_OUT = "docs/news_radar.json"

DINGTALK_WEBHOOK = os.environ.get("DINGTALK_WEBHOOK", "").strip()
DINGTALK_SECRET = os.environ.get("DINGTALK_SECRET", "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
WECOM_WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()
BUY_MODE = os.environ.get("V17_BUY_MODE", "m7").strip().lower()
SELL_MODE = os.environ.get("V17_SELL_MODE", "sell7_t5").strip().lower()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()

V18_CORE_POOLS = ("LOW_QI", "DI_TO_QI")
V18_T1_POOLS = ("LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK")

# 7×24 突发新闻正则（与前端 dashboard_template.html 1:1 对齐）
NEWS_MACRO_SWAN_RE = re.compile(
    r"加征关税|关税大幅上调|贸易战升级|全面制裁|列入实体清单|突发战争|导弹袭击|军事冲突升级|"
    r"股市熔断|突发停摆|超预期加息|证监会重拳|严查违规配资|IPO大幅提速|流动性骤紧|系统性金融风险"
)
NEWS_MACRO_GOOD_RE = re.compile(
    r"央行降准|央行降息|下调存款准备金|下调LPR|下调印花税|平准基金|"
    r"政治局会议.*?(?:资本市场|股市|经济)|国常会.*?(?:重磅|刺激|消费|科技)|超长期特别国债|大基金.*?成立|重磅政策利好"
)
NEWS_STK_SWAN_RE = re.compile(
    r"立案调查|证监会立案|被留置|采取强制措施|实控人被查|涉嫌违法违规|突发停产|全线停产|"
    r"安全事故|发生爆炸|发生火灾|产品大规模召回|业绩暴雷|大幅预亏|首亏|商誉大幅减值|"
    r"清仓式减持|大额减持|股东拟减持|债务违约|银行账户被冻结|退市风险|实施ST|警示函|"
    r"反倾销调查|出口管制|出口限制|芯片禁令|断供|集采大幅降价|产能过剩预警|监管问询函|下调评级"
)
NEWS_STK_GOOD_RE = re.compile(
    r"集体涨价|发布涨价函|产品提价|上调出厂价|现货大涨|价格创.*?新高|重大技术突破|全球首创|"
    r"打破国外垄断|中标.*?亿元|签署.*?重大合同|重大资产重组|重磅并购|资产注入|获批上市|"
    r"业绩大幅预增|净利润.*?(?:翻倍|预增[5-9]\d%|预增\d{3}%)|扭亏为盈|大额回购|实控人增持|"
    r"国家财政补贴|部委.*?(?:重磅支持|行动方案|补贴)|订单暴增|产能供不应求|满产满销"
)
NEWS_NEGATION_RE = re.compile(r"辟谣|传闻不实|消息不实|予以否认|否认.*?传闻|尚未签署|未涉及|无直接业务|不构成重大影响|纯属谣言|澄清公告")
NEWS_NOISE_RE = re.compile(r"^(?:【?(?:早盘|午间|收盘)播报|龙虎榜|大宗交易|两市融资余额|沪深两市成交额突破|北向资金实时)")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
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


def fmt_wan(val):
    if val is None:
        return "-"
    v = float(val)
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    av = abs(v)
    return f"{sign}{av / 10000.0:.2f}亿" if av >= 10000.0 else f"{sign}{av:.0f}万"


def count_trade_days_between(d_old, d_new, idx_map):
    if not d_old or not d_new or d_old >= d_new:
        return 0
    if isinstance(idx_map, dict) and idx_map:
        cnt = sum(1 for d in idx_map.keys() if d_old < d <= d_new)
        if cnt > 0:
            return cnt
    try:
        d0 = datetime.date.fromisoformat(str(d_old)[:10])
        d1 = datetime.date.fromisoformat(str(d_new)[:10])
        wk = 0
        cur = d0 + datetime.timedelta(days=1)
        while cur <= d1:
            if cur.weekday() < 5:
                wk += 1
            cur += datetime.timedelta(days=1)
        return wk
    except Exception:
        return 0


def calc_sh_ma20(idx_map, sh_close):
    dates = sorted(idx_map.keys())
    closes = [float(idx_map[d][4]) for d in dates if float(idx_map[d][4] or 0) > 0]
    if len(closes) < 20:
        return round(float(sh_close or 0.0), 2), True
    ma20 = round(sum(closes[-20:]) / 20.0, 2)
    return ma20, bool(float(sh_close or closes[-1]) >= ma20)


# ==================== 免费实时分时拉取 + V18.0 分场景六维洗盘/出货分析 ====================
def fetch_intraday_bars(code):
    """零成本腾讯分时接口，返回 [{'t': '09:35', 'p': 6.61, 'a': 6.68, 'v': 1200}, ...], pre_close"""
    sym = v98.code_to_symbol(code)
    url = f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={sym}"
    try:
        r = v98.get_session().get(url, timeout=6)
        txt = r.text.strip()
        if "=" in txt and not txt.startswith("{"):
            txt = txt.split("=", 1)[1].rstrip(";")
        obj = json.loads(txt)
        node = (obj.get("data") or {}).get(sym) or {}
        arr = (node.get("data") or {}).get("data") or []
        qt_arr = (node.get("qt") or {}).get(sym) or []
        pre_c = v98.to_float(qt_arr[4] if len(qt_arr) > 4 else 0.0, 0.0)
        if not arr or pre_c <= 0:
            return [], pre_c
        bars = []
        prev_cum_v = 0.0
        for line in arr:
            parts = str(line or "").strip().split()
            if len(parts) < 4:
                continue
            hm = f"{parts[0][:2]}:{parts[0][2:4]}"
            px = v98.to_float(parts[1], 0.0)
            c_vol = v98.to_float(parts[2], 0.0)
            c_amt = v98.to_float(parts[3], 0.0)
            if px <= 0:
                continue
            avg = (c_amt / (c_vol * 100.0)) if (c_vol > 0 and c_amt > 0) else px
            if not (pre_c * 0.8 <= avg <= pre_c * 1.2):
                avg = px
            mv = max(0.0, c_vol - prev_cum_v)
            prev_cum_v = c_vol
            bars.append({"t": hm, "p": px, "a": round(avg, 3), "v": mv})
        return bars, pre_c
    except Exception:
        return [], 0.0


def analyze_intraday_v18(bars, pre_c, dip_px=0.0, stop_line=0.0, is_t1_dip=False, lw_trap=False, is_zt=False):
    """与 dashboard_template.html V18.0 完全 1:1 对齐的分场景分时分析器"""
    if len(bars) < 3 or pre_c <= 0:
        return None
    last = bars[-1]
    bv = sv = 0.0
    for idx, b in enumerate(bars):
        prev_p = bars[idx - 1]["p"] if idx > 0 else pre_c
        wv = max(b["v"], 1.0)
        if b["p"] > prev_p or (b["p"] == prev_p and b["p"] >= b["a"]):
            bv += wv
        else:
            sv += wv
    net_flow_pct = round((bv - sv) / max(bv + sv, 1.0) * 100.0, 1)

    ref_avg_idx = max(0, len(bars) - 16)
    ref_avg = bars[ref_avg_idx]["a"] or last["a"]
    vwap_slope_pct = round((last["a"] - ref_avg) / max(ref_avg, 0.001) * 100.0, 2)

    step_tag = "震荡整理"
    if len(bars) >= 16:
        seg = bars[-30:]
        mid = len(seg) // 2
        s1, s2 = seg[:mid], seg[mid:]
        lo1, lo2 = min(x["p"] for x in s1), min(x["p"] for x in s2)
        hi1, hi2 = max(x["p"] for x in s1), max(x["p"] for x in s2)
        if lo2 > lo1 * 1.001 and hi2 >= hi1 * 0.997:
            step_tag = "底抬高"
        elif hi2 < hi1 * 0.9985 and lo2 < lo1 * 0.9985:
            step_tag = "顶底压低"

    recent15 = bars[-15:]
    avg_vol15 = sum(x["v"] for x in recent15) / max(len(recent15), 1)
    recent20 = bars[-20:]
    dump_spikes = 0
    rec_up_v = rec_dn_v = 0.0
    for idx in range(1, len(recent20)):
        cur, prv = recent20[idx], recent20[idx - 1]
        if cur["p"] < prv["p"]:
            rec_dn_v += cur["v"]
            bar_drop = (cur["p"] - prv["p"]) / max(prv["p"], 0.01)
            if bar_drop <= -0.005 and avg_vol15 > 0 and cur["v"] >= avg_vol15 * 1.85 and cur["p"] < cur["a"]:
                dump_spikes += 1
        elif cur["p"] > prv["p"]:
            rec_up_v += cur["v"]
    vol_ratio_dn_up = round(rec_dn_v / rec_up_v, 2) if rec_up_v > 0 else (2.0 if rec_dn_v > 0 else 1.0)

    below_vwap_mins = 0
    for b in reversed(bars):
        if b["p"] < b["a"] * 0.999:
            below_vwap_mins += 1
        else:
            break
    below_water_mins = 0
    for b in reversed(bars):
        if b["p"] < pre_c * 0.9995:
            below_water_mins += 1
        else:
            break

    chg_pct = (last["p"] - pre_c) / pre_c * 100.0
    above_water = last["p"] >= pre_c * 0.9995
    last4 = bars[-4:]
    min4 = min(x["p"] for x in last4)
    stopped_falling_3m = len(last4) >= 3 and (last["p"] > min4 * 1.001) and (last["p"] >= last4[-2]["p"])
    is_rebounding_shrink = bool(stopped_falling_3m and vol_ratio_dn_up <= 1.05 and net_flow_pct > -6.0 and dump_spikes == 0)

    touched_dip = any(b["p"] <= dip_px * 1.006 and b["p"] >= stop_line for b in bars[-12:]) if dip_px > 0 else False

    true_dump_stair = (not is_t1_dip) and (not is_rebounding_shrink) and (below_vwap_mins >= 8) and (vwap_slope_pct <= -0.18) and (step_tag == "顶底压低")
    if is_t1_dip:
        true_dump_vwap = (dump_spikes >= 2 and vol_ratio_dn_up >= 1.60) or (net_flow_pct <= -20.0 and vol_ratio_dn_up >= 1.60 and (not stopped_falling_3m))
        true_dump_water = (stop_line > 0 and last["p"] < stop_line) or ((not above_water) and chg_pct <= -3.2 and vol_ratio_dn_up >= 1.60 and (not stopped_falling_3m))
    else:
        true_dump_vwap = (not is_rebounding_shrink) and (below_vwap_mins >= 12) and (dump_spikes >= 1 or net_flow_pct <= -14.0 or vol_ratio_dn_up >= 1.75)
        true_dump_water = (not is_rebounding_shrink) and (not above_water) and chg_pct <= -1.8 and below_water_mins >= 10 and (dump_spikes >= 1 or net_flow_pct <= -12.0)

    is_true_dump = bool((not is_zt) and (lw_trap or true_dump_stair or true_dump_vwap or true_dump_water))
    reasons = []
    if lw_trap:
        reasons.append("老王明拉暗砸诱多")
    if true_dump_stair:
        reasons.append(f"均价下压({vwap_slope_pct:+.2f}%)+顶底压低破均价{below_vwap_mins}分")
    if true_dump_vwap and not true_dump_stair:
        reasons.append(f"放量破均价({below_vwap_mins}分·跌/涨量比{vol_ratio_dn_up:.2f}x)")
    if true_dump_water:
        reasons.append(f"水下放量砸盘({chg_pct:.1f}%·净流{net_flow_pct:+.0f}%)")

    return {
        "last_px": last["p"],
        "last_avg": last["a"],
        "net_flow_pct": net_flow_pct,
        "vwap_slope_pct": vwap_slope_pct,
        "step_tag": step_tag,
        "vol_ratio_dn_up": vol_ratio_dn_up,
        "dump_spikes": dump_spikes,
        "below_vwap_mins": below_vwap_mins,
        "below_water_mins": below_water_mins,
        "above_water": above_water,
        "stopped_falling_3m": stopped_falling_3m,
        "is_rebounding_shrink": is_rebounding_shrink,
        "touched_dip": touched_dip,
        "is_true_dump": is_true_dump,
        "dump_reason": " + ".join(reasons),
    }


# ==================== 7×24 突发新闻雷达（免费新浪 + 东财通道） ====================
def fetch_7x24_news():
    items = []
    sess = v98.get_session()
    # 1) 东财 7x24
    try:
        r = sess.get(
            "https://np-listapi.eastmoney.com/comm/web/getFastNewsList",
            params={"client": "web", "biz": "web_724", "fastColumn": 102, "pageSize": 30},
            timeout=5,
        ).json()
        for x in ((r.get("data") or {}).get("fastNewsList") or []):
            title = str(x.get("title") or "").strip()
            digest = re.sub(r"<[^>]+>", "", str(x.get("digest") or x.get("summary") or "")).strip()
            text = f"【{title}】{digest}" if (title and title not in digest) else (digest or title)
            st = str(x.get("showTime") or "").strip()
            codes = [re.sub(r"\D", "", str(s))[-6:] for s in (x.get("stockList") or [])]
            codes = [c for c in codes if len(c) == 6]
            if text:
                items.append({
                    "id": f"em_{x.get('code') or title[:16]}",
                    "source": "东财7×24",
                    "time_hm": st[5:16] if len(st) >= 16 else st,
                    "time_full": st,
                    "title": title or text[:42],
                    "text": text[:220],
                    "important": int(x.get("titleColor") or 0) >= 2,
                    "codes": codes,
                })
    except Exception:
        pass
    # 2) 新浪 7x24
    try:
        r2 = sess.get(
            "https://zhibo.sina.com.cn/api/zhibo/feed",
            params={"page": 1, "page_size": 30, "zhibo_id": 152, "tag_id": 0, "dire": "f", "dpc": 1},
            timeout=5,
        ).json()
        flist = ((((r2.get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or [])
        for x in flist:
            text = re.sub(r"<[^>]+>", "", str(x.get("rich_text") or "")).strip()
            st = str(x.get("create_time") or "").strip()
            m_t = re.match(r"^【([^】]{2,50})】", text)
            title = m_t.group(1) if m_t else text[:42]
            tags = [str(t.get("name") or "") for t in (x.get("tag") or []) if isinstance(t, dict)]
            if text:
                items.append({
                    "id": f"sina_{x.get('id') or title[:16]}",
                    "source": "新浪7×24",
                    "time_hm": st[5:16] if len(st) >= 16 else st,
                    "time_full": st,
                    "title": title,
                    "text": text[:220],
                    "important": ("焦点" in tags) or bool(x.get("top_value")),
                    "codes": [],
                })
    except Exception:
        pass
    return items


def build_news_radar_alerts(raw_items, target_stocks):
    """碰撞持仓 / T+1 备选股与宏观突发黑天鹅，返回高价值告警列表并写入 docs/news_radar.json"""
    alerts = []
    seen = set()
    for it in raw_items:
        text = str(it.get("text") or "").strip()
        if not text or NEWS_NOISE_RE.search(text):
            continue
        is_neg = bool(NEWS_NEGATION_RE.search(text))
        m_mac_b = NEWS_MACRO_SWAN_RE.search(text)
        m_mac_g = None if is_neg else NEWS_MACRO_GOOD_RE.search(text)
        m_stk_b = NEWS_STK_SWAN_RE.search(text)
        m_stk_g = None if is_neg else NEWS_STK_GOOD_RE.search(text)

        direct = []
        c_set = set(it.get("codes") or [])
        for t in target_stocks:
            if (t["code"] in c_set) or (len(t["clean_name"]) >= 2 and t["clean_name"] in text) or (t["code"] in text):
                direct.append(t)

        def _add(a):
            fp = re.sub(r"[\s【】\[\]（）()，。！？：:,.!?]+", "", a.get("title") or a.get("text") or "")[:24]
            if fp and fp not in seen:
                seen.add(fp)
                alerts.append(a)

        if direct and (m_stk_b or m_stk_g):
            is_bad = bool(m_stk_b)
            kw = (m_stk_b or m_stk_g).group(0)
            has_hold = any(x["role"] == "HOLD" for x in direct)
            if is_bad or has_hold:
                _add({
                    "id": it["id"], "kind": "black_swan" if is_bad else "catalyst", "scope": "stock",
                    "prio": (99 if has_hold else 94) if is_bad else 84,
                    "badge": f"🦢 个股黑天鹅[{kw}]" if is_bad else f"🔥 个股超级利好[{kw}]",
                    "kw": kw, "source": it["source"], "time_hm": it["time_hm"], "time_full": it["time_full"],
                    "title": it["title"], "text": text[:160],
                    "affected": [{"code": x["code"], "name": x["name"], "role": x["role"]} for x in direct],
                    "action": (
                        "持仓突发黑天鹅！不等-4.5%止损，优先反抽离场避险！" if (is_bad and has_hold)
                        else ("备选股突发黑天鹅！立刻放弃低吸！" if is_bad else "持仓突发超级利好！开启防卖飞护盾格局！")
                    ),
                })
        elif m_mac_b or (m_mac_g and it.get("important")):
            is_bad = bool(m_mac_b)
            kw = (m_mac_b or m_mac_g).group(0)
            _add({
                "id": it["id"], "kind": "black_swan" if is_bad else "catalyst", "scope": "macro",
                "prio": 95 if is_bad else 82,
                "badge": f"⛈️ 宏观黑天鹅[{kw}]" if is_bad else f"☀️ 宏观重磅利好[{kw}]",
                "kw": kw, "source": it["source"], "time_hm": it["time_hm"], "time_full": it["time_full"],
                "title": it["title"], "text": text[:160], "affected": [],
                "action": "系统性突发利空！管住手降仓避险，持仓严守均价与止损！" if is_bad else "宏观重磅催化！持仓格局防卖飞，空仓勿盲追脉冲！",
            })
    alerts.sort(key=lambda x: (int(x.get("prio", 0)), str(x.get("time_full", ""))), reverse=True)
    return alerts[:12]


# ==================== 双通道推送：钉钉 + 微信(PushPlus / 企业微信) ====================
def push_dingtalk(title, md_text):
    if not DINGTALK_WEBHOOK:
        return False
    url = DINGTALK_WEBHOOK
    if DINGTALK_SECRET:
        ts = str(round(time.time() * 1000))
        sign_str = f"{ts}\n{DINGTALK_SECRET}".encode("utf-8")
        sign = urllib.parse.quote_plus(base64.b64encode(hmac.new(DINGTALK_SECRET.encode("utf-8"), sign_str, digestmod=hashlib.sha256).digest()))
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}timestamp={ts}&sign={sign}"
    try:
        r = requests.post(url, json={"msgtype": "markdown", "markdown": {"title": title, "text": md_text}}, timeout=8)
        return r.ok and (r.json().get("errcode", 0) == 0)
    except Exception as e:
        print(f"钉钉推送失败: {e}", flush=True)
        return False


def push_pushplus(title, md_text):
    if not PUSHPLUS_TOKEN:
        return False
    try:
        r = requests.post(
            "https://www.pushplus.plus/send",
            json={"token": PUSHPLUS_TOKEN, "title": title, "content": md_text, "template": "markdown"},
            timeout=8,
        )
        return r.ok and (r.json().get("code") == 200)
    except Exception as e:
        print(f"微信PushPlus推送失败: {e}", flush=True)
        return False


def push_wecom(title, md_text):
    if not WECOM_WEBHOOK:
        return False
    try:
        r = requests.post(WECOM_WEBHOOK, json={"msgtype": "markdown", "markdown": {"content": f"### {title}\n{md_text}"}}, timeout=8)
        return r.ok and (r.json().get("errcode", 0) == 0)
    except Exception as e:
        print(f"企业微信推送失败: {e}", flush=True)
        return False


def broadcast_alert(title, md_text):
    sent = []
    if push_dingtalk(title, md_text):
        sent.append("钉钉")
    if push_pushplus(title, md_text):
        sent.append("微信PushPlus")
    if push_wecom(title, md_text):
        sent.append("企业微信")
    if sent:
        print(f"🔔 已推送至 [{' + '.join(sent)}]：{title}", flush=True)
    else:
        print(f"📢 [未配置推送通道/本地日志] {title}\n{md_text}", flush=True)
    return bool(sent)


# ==================== V18.0 唯一真源持仓评估（与前端 100% 同步分级） ====================
def evaluate_holding_v18(h_item, row_meta, qt, wash, news_swan, hold_days, now_hm, sell_mode="sell7_t5"):
    cost = v98.to_float(h_item.get("hold_cost"), 0.0)
    if cost <= 0 or not qt or qt.get("close", 0) <= 0:
        return None
    price = float(qt["close"])
    high_p = float(qt.get("high") or price)
    prev_c = float(qt.get("prev_close") or price)
    chg = (price - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0
    zt_p = float(qt.get("zt_price") or 0.0)
    is_zt = (zt_p > 0 and price >= zt_p - 1e-4 and abs(price - high_p) < 1e-4) or chg >= 9.75

    half_px = v98.to_float(h_item.get("hold_half_sell_px"), 0.0)
    half_sold = half_px > 0
    eff_be = round(max(0.01, 2.0 * cost - half_px * 0.998 + cost * 0.002), 2) if half_sold else round(cost * 1.002, 2)
    peak = max(v98.to_float(h_item.get("hold_peak"), cost), cost, price, high_p if hold_days >= 1 else price)
    h_item["hold_peak"] = round(peak, 3)

    pnl = (price - cost) / cost * 100.0
    peak_pnl = (peak - cost) / cost * 100.0
    stop45 = round(cost * 0.955, 2)
    split30 = round(cost * 1.030, 2)
    tp70 = round(cost * 1.070, 2)
    lock5 = round(cost * 1.050, 2)
    dd_limit = max(v98.to_float(h_item.get("hold_dd_pct"), 3.5), 5.5 if row_meta.get("prev_is_zt") else 1.0)
    dd_from_peak = max(0.0, (peak - price) / peak * 100.0) if peak > 0 else 0.0

    red_tags = list(row_meta.get("bad_red_tags") or [])
    red_reasons = list(row_meta.get("bad_red_reasons") or [])
    has_fatal = bool(row_meta.get("has_fatal_risk", False)) or bool(red_tags)
    is_true_dump = bool(wash and wash.get("is_true_dump"))
    prev_zt = bool(row_meta.get("prev_is_zt", False))
    use_s7 = (sell_mode != "sell10_t5")

    # 1) P0 最高危：突发黑天鹅 或 跌破 -4.5% 防针硬止损
    if news_swan and (not is_zt):
        return {
            "code": "HOLD_NEWS_SWAN", "prio": 100,
            "headline": f"🦢 持仓黑天鹅警报 · 立刻避险",
            "body": f"命中突发黑天鹅【{news_swan.get('kw', '利空')}】：{news_swan.get('title', '')}。现价 {price:.2f}（盈亏 {pnl:+.1f}%），不等-4.5%硬止损，优先反抽离场！",
        }
    is_hard_stop = (not is_zt) and (((not half_sold) and pnl <= -4.5) or (half_sold and price <= max(stop45, eff_be) and pnl < 0))
    if is_hard_stop:
        return {
            "code": "HOLD_HARD_STOP", "prio": 99,
            "headline": f"🔴 触发 -4.5% 硬止损 · 立刻市价砍仓",
            "body": f"现价 {price:.2f} 已跌破防针止损线 {stop45:.2f}（当前盈亏 {pnl:+.1f}%），严守 V18.0 保命铁律立刻砍仓认错！",
        }

    # 2) P0 保本底线全清（曾冲+2.5%或已卖半，回吐到保本线 <= +0.2%）
    if (not is_zt) and (half_sold or peak_pnl >= 2.5) and pnl <= 0.2:
        return {
            "code": "HOLD_BE_STOP", "prio": 95,
            "headline": f"🛡️ 触保本底线 · 立刻平盘清仓",
            "body": f"最高曾盈 +{peak_pnl:.1f}%，现价 {price:.2f} 已回吐至保本线 {eff_be:.2f}（盈亏 {pnl:+.1f}%），绝不让盈利变亏损，果断清仓！",
        }

    # 3) P1 浮盈遇盘面派发（V18.0核心纠偏：绝不误报破止损，明确写清雷点并建议卖半守保本防卖飞！）
    if (not is_zt) and (has_fatal or is_true_dump) and pnl > 0.2:
        parts = []
        if red_reasons:
            parts.extend(red_reasons)
        elif red_tags:
            parts.append(f"盘面亮红牌【{'/'.join(red_tags)}】")
        if is_true_dump and wash and wash.get("dump_reason"):
            parts.append(f"分时{wash['dump_reason']}")
        why_txt = "；".join(parts) or "盘面出现放量滞涨/派发迹象"
        return {
            "code": "HOLD_PROFIT_WARN", "prio": 88,
            "headline": f"🟠 浮盈遇派发预警（+{pnl:.1f}%）· 建议先卖半锁利",
            "body": (
                f"现价 {price:.2f} 远高于 -4.5% 硬止损({stop45:.2f})，未破止损！\n"
                f"- **雷点明细**：{why_txt}\n"
                f"- **防卖飞最优解**：趁高**先卖一半锁定 +{pnl:.1f}% 利润**，余半把防守线抬到保本价 **{eff_be:.2f}**（或+5%锁利线 {lock5:.2f}），下午站回均价拉飞还有底仓吃肉，破线再全清！"
            ),
        }

    # 4) P1 水下亮红牌（未破-4.5%但已浮亏+派发，反抽优先撤）
    if (not is_zt) and (has_fatal or is_true_dump) and pnl <= 0.2:
        why_txt = "；".join(red_reasons) if red_reasons else (wash.get("dump_reason") if wash else "盘面派发红牌")
        return {
            "code": "HOLD_WEAK_WARN", "prio": 90,
            "headline": f"🔴 水下亮红牌预警（{pnl:+.1f}%）· 反抽优先撤",
            "body": f"现价 {price:.2f} 处于浮亏且触发【{why_txt}】，反抽分时均价无力优先离场，不等跌穿 -4.5%({stop45:.2f})！",
        }

    if is_zt:
        return None  # 涨停封板静默格局不打扰

    # 5) 昨涨停防卖飞护盾：水上缩量换手不急着 +3% 机械卖半；14:30 后未封板才提醒落袋
    if prev_zt and chg >= 0:
        if now_hm >= 14 * 60 + 30 and chg < 4.0:
            return {
                "code": "HOLD_PREV_ZT_TAIL", "prio": 82,
                "headline": f"🟠 昨涨停 14:30 未封板 · 兑现落袋（{pnl:+.1f}%）",
                "body": f"昨涨停股全天水上换手但尾盘 14:30 仍未封板（现价 {price:.2f} / 当日 {chg:+.1f}%），按纪律兑现落袋。",
            }
        return None

    # 6) V18.0 对称 T+5 止盈与满期清仓
    if use_s7 and (not half_sold) and pnl >= 3.0:
        return {
            "code": "HOLD_SELL7_HALF", "prio": 85,
            "headline": f"🎯 卖7 触 +3% 卖半线（+{pnl:.1f}%）· 立刻先卖一半",
            "body": f"现价 {price:.2f} 已冲破 +3.0%({split30:.2f})！果断**先卖一半落袋**，余半把保本线抬至 {eff_be:.2f} 冲 +7%({tp70:.2f}) 或拿满 T+5！",
        }
    if use_s7 and half_sold and pnl >= 7.0:
        return {
            "code": "HOLD_SELL7_TP7", "prio": 86,
            "headline": f"🔥 卖7 余半触 +7% 全清线（+{pnl:.1f}%）· 吃满收官",
            "body": f"余半底仓已冲破 +7.0%({tp70:.2f})，现价 {price:.2f} 果断全仓止盈收官！",
        }
    if (not use_s7) and peak_pnl >= 6.0 and pnl <= 5.0:
        return {
            "code": "HOLD_SELL10_LOCK5", "prio": 86,
            "headline": f"👑 卖10 触 +5% 移动锁利（+{pnl:.1f}%）· 落袋清仓",
            "body": f"最高曾盈 +{peak_pnl:.1f}%，现回落至 +5% 锁利线 {lock5:.2f}，按卖10纪律果断全仓锁利！",
        }
    if peak_pnl >= 8.0 and dd_from_peak >= dd_limit:
        return {
            "code": "HOLD_TRAIL_STOP", "prio": 84,
            "headline": f"🟠 高位回撤锁利（+{pnl:.1f}%）",
            "body": f"较最高价 {peak:.2f} 已回撤 {dd_from_peak:.1f}%（≥{dd_limit:.1f}%），现价 {price:.2f} 锁定利润落袋！",
        }
    if hold_days >= 5 and now_hm >= 14 * 60 + 35:
        return {
            "code": "HOLD_T5_CLOSE", "prio": 85,
            "headline": f"⏰ 持满 T+{hold_days}/5 闭环 · 14:50 前清仓",
            "body": f"已持满第 {hold_days} 个交易日且未封涨停（现价 {price:.2f} / 盈亏 {pnl:+.1f}%），14:50 前按对称 T+5 纪律清仓释放本金！",
        }
    return None


# ==================== V18.0 唯一真源 T+1 低吸买点评估 ====================
def evaluate_t1_buy_v18(row_meta, qt, wash, news_swan, now_hm, buy_mode="m7"):
    """仅当：大盘满血绿灯+非周五+09:45后+V18双核+老王通过(且今日无诱多/大额>=3%出逃)+开盘窗合格+缩量拐头 时推送"""
    if now_hm < 9 * 60 + 45:
        return None  # 09:30~09:45 假摔保护窗严禁发买点闹钟！
    if not qt or qt.get("close", 0) <= 0:
        return None
    if news_swan or row_meta.get("is_loss") or row_meta.get("has_fatal_risk") or row_meta.get("bad_red_tags"):
        return None

    pt = str(row_meta.get("pool_type") or "")
    ln = int(row_meta.get("lights") or 0)
    vr5 = row_meta.get("vol_ratio5")
    if vr5 is not None and v98.to_float(vr5, 0.0) > 3.0:
        return None
    if pt == "LOW_QI" and not (3 <= ln <= 4):
        return None
    if pt == "DI_TO_QI" and not (3 <= ln <= 5):
        return None
    if pt not in V18_CORE_POOLS:
        return None

    # V18.0 T+1 老王硬闸：允许正常小幅回踩流出，仅拦「未验老王」「明拉暗砸」「大额>=3%出逃」
    sig_mp = parse_lw_to_wan(row_meta.get("signal_lw_mp"))
    sig_ap = parse_lw_to_wan(row_meta.get("signal_lw_ap"))
    cur_mp = parse_lw_to_wan(row_meta.get("lw_mingpan"))
    cur_ap = parse_lw_to_wan(row_meta.get("lw_anpan"))
    has_sig_lw = (sig_mp is not None) or (sig_ap is not None)
    has_cur_lw = (cur_mp is not None) or (cur_ap is not None)
    if not (has_sig_lw or has_cur_lw):
        return None

    def _lw_pass(m, a):
        mv, av = float(m or 0.0), float(a or 0.0)
        return av > 0 and (mv > 0 or (mv + av >= 0) or (av >= abs(mv) * 0.55))

    if has_sig_lw and (not _lw_pass(sig_mp, sig_ap)) and (not (has_cur_lw and _lw_pass(cur_mp, cur_ap))):
        return None
    if (not has_sig_lw) and has_cur_lw:
        # 今日仅有实时老王（未保存昨日快照）：允许普通回踩微出但不能明拉暗砸或大额出逃
        pass
    if has_cur_lw:
        cm, ca = float(cur_mp or 0.0), float(cur_ap or 0.0)
        ctot = cm + ca
        amt_w = float(qt.get("amount") or 0.0) / 10000.0
        if cm > 0 and ca < 0:
            return None  # 今日明拉暗砸诱多
        if ctot < 0 and ((amt_w > 0 and abs(ctot) / amt_w * 100.0 >= 3.0) or (amt_w <= 0 and abs(ctot) >= 1500.0)):
            return None  # 今日大额放量出逃

    sig_close = v98.to_float(row_meta.get("signal_close") or qt.get("prev_close"), 0.0)
    if sig_close <= 0:
        return None
    open_p = float(qt.get("open") or qt["close"])
    price = float(qt["close"])
    open_pct = (open_p - sig_close) / sig_close * 100.0
    if open_pct < -3.0 or open_pct > 1.0:
        return None  # 超出 -3.0%~+1.0% 黄金开盘窗

    dip_px = round(sig_close * 0.985, 2)
    stop_line = round(dip_px * 0.955, 2)
    if price < stop_line:
        return None
    if wash and wash.get("is_true_dump"):
        return None

    tier_lbl = "👑S级·3~4灯启(建议45%仓)" if pt == "LOW_QI" else "🔥A级·3~5灯底→启(建议25%仓)"
    vr_txt = f"跌/涨量比 {wash['vol_ratio_dn_up']:.2f}x" if wash else "盘口平稳"

    # 触发条件1：已踩入 -1.5% 绿买区且缩量止跌拐头
    if price <= dip_px * 1.006:
        if wash and (not wash.get("stopped_falling_3m") or wash.get("vol_ratio_dn_up", 1.0) > 1.35):
            return None  # 还在砸盘没止跌，绝不叫人接飞刀
        return {
            "code": "T1_DIP_BUY", "prio": 92,
            "headline": f"🟢 T+1 黄金绿区拐头买点触发！",
            "body": (
                f"**{tier_lbl}**\n"
                f"- 现价 **{price:.2f}** 已回踩 -1.5% 绿买区({dip_px:.2f})并出现连续3分钟缩量拐头（{vr_txt}）\n"
                f"- 开盘 {open_pct:+.1f}% 合格 ｜ 买后死守 -4.5% 防针损 **{stop_line:.2f}**"
            ),
        }

    # 触发条件2：M8 模式下 S 级 09:45 站稳先买半防踏空
    if buy_mode == "m8" and pt == "LOW_QI" and now_hm <= 10 * 60 + 15 and price >= open_p * 0.995:
        return {
            "code": "T1_M8_HALF", "prio": 87,
            "headline": f"🏆 M8 S级防踏空首枪（09:45 站稳先买半）",
            "body": (
                f"**{tier_lbl}**\n"
                f"- 开盘 {open_pct:+.1f}% 合格，09:45 后站稳现价 **{price:.2f}**（{vr_txt}），可按 M8 模式先买半防直拉，回踩 {dip_px:.2f} 再补另半\n"
                f"- 防针止损红线 **{stop_line:.2f}**"
            ),
        }
    return None


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_hm = now_bj.hour * 60 + now_bj.minute
    now_ts = now_bj.strftime("%Y-%m-%d %H:%M:%S")

    # 1) 检查是否交易日
    sh_qt = v98.fetch_qt_batch(["sh000001", "sh000852"])
    sh_q = sh_qt.get("sh000001")
    z1000_q = sh_qt.get("sh000852")
    idx_map, idx_info = v98.build_index_map(sh_q)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return
    trade_date = idx_info["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过闹钟巡检。", flush=True)
        return

    sh_ma20, sh_bull20 = calc_sh_ma20(idx_map, idx_info["close"])
    sh_pct = float(idx_info.get("pct") or 0.0)
    z1000_pct = ((z1000_q["close"] - z1000_q["prev_close"]) / z1000_q["prev_close"] * 100.0) if (z1000_q and z1000_q.get("prev_close", 0) > 0) else sh_pct
    scissor_active = ((sh_pct - z1000_pct) >= 1.2 and z1000_pct <= -0.8) or (sh_pct >= 0.0 and z1000_pct <= -1.2)

    # 2) 加载持仓保险箱、股票池与看板状态
    holdings = load_json(HOLDINGS_FILE, {})
    if not isinstance(holdings, dict):
        holdings = {}
    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    data_obj = load_json(DATA_FILE, {})
    rows_by_code = {str(r.get("code") or "").strip(): r for r in (data_obj.get("rows") or []) if isinstance(r, dict) and r.get("code")}

    # 补齐 stock_pool.json 中记录但 holdings.json 尚未同步的持仓
    holdings_dirty = False
    for it in pool:
        c = str(it.get("code") or "").strip()
        hc = v98.to_float(it.get("hold_cost"), 0.0)
        if c and hc > 0 and c not in holdings:
            holdings[c] = {
                "code": c, "name": str(it.get("name") or c), "hold_cost": round(hc, 3),
                "hold_peak": round(v98.to_float(it.get("hold_peak"), hc), 3),
                "hold_dd_pct": round(v98.to_float(it.get("hold_dd_pct"), 3.5), 1),
                "hold_half_sell_px": (round(v98.to_float(it.get("hold_half_sell_px"), 0.0), 3) or None),
                "hold_date": str(it.get("hold_date") or trade_date),
            }
            holdings_dirty = True

    # 找出今日 T+1 候选股（精确交易日历 == 1）
    t1_codes = []
    for it in pool:
        c = str(it.get("code") or "").strip()
        if not c or c in holdings:
            continue
        sig_pool = str(it.get("signal_pool") or "")
        sig_date = str(it.get("signal_date") or "")
        if sig_pool in V18_T1_POOLS and count_trade_days_between(sig_date, trade_date, idx_map) == 1:
            t1_codes.append(c)

    watch_codes = sorted(set(list(holdings.keys()) + t1_codes))

    # 3) 2 秒极速同步实时全主板广度（仅在存在 T+1 候选股时才扫，省时省流）
    mb = data_obj.get("market_breadth") if isinstance(data_obj.get("market_breadth"), dict) else {}
    if t1_codes:
        try:
            live_mb = v98.fetch_fast_market_breadth()
            if isinstance(live_mb, dict) and live_mb.get("total", 0) >= 300:
                mb = live_mb
        except Exception:
            pass
    up_ratio = v98.to_float(mb.get("up_ratio"), 50.0)
    ma3_up = v98.to_float(mb.get("ma3_up_ratio"), up_ratio)
    is_friday = (now_bj.weekday() == 4)
    market_green_ok = bool(
        sh_bull20
        and (not mb.get("is_diverge"))
        and (not mb.get("is_freeze"))
        and (up_ratio >= 45.0)
        and (ma3_up >= 45.0)
        and (not scissor_active)
        and (not is_friday)
    )

    # 4) 抓取 7×24 突发新闻雷达并落盘 docs/news_radar.json
    target_stocks = []
    for c in watch_codes:
        nm = str((holdings.get(c) or {}).get("name") or (rows_by_code.get(c) or {}).get("name") or c)
        clean_nm = re.sub(r"^(?:\*?ST|S\*ST|SST|N|C)", "", nm).strip()
        target_stocks.append({"code": c, "name": nm, "clean_name": clean_nm, "role": "HOLD" if c in holdings else "T1_BUY"})
    raw_news = fetch_7x24_news()
    news_alerts = build_news_radar_alerts(raw_news, target_stocks)
    save_json(NEWS_RADAR_OUT, {"updated_at": now_ts, "trade_date": trade_date, "items": news_alerts})

    swan_by_code = {}
    for na in news_alerts:
        if na.get("kind") == "black_swan":
            for af in (na.get("affected") or []):
                ac = str(af.get("code") or "").strip()
                if ac and ac not in swan_by_code:
                    swan_by_code[ac] = na

    if not watch_codes and not any(a.get("scope") == "macro" and a.get("kind") == "black_swan" for a in news_alerts):
        print(f"[{now_ts}] 当前无持仓/T+1待买股且无宏观黑天鹅，巡检静默完成。", flush=True)
        return

    # 5) 批量拉取实时行情 + 分时微结构
    qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in watch_codes]) if watch_codes else {}
    alert_state = load_json(ALERT_STATE_FILE, {})
    if not isinstance(alert_state, dict) or alert_state.get("date") != trade_date:
        alert_state = {"date": trade_date, "sent": {}}
    sent_map = alert_state.setdefault("sent", {})

    pending_msgs = []
    # 5a) 宏观黑天鹅推送
    for na in news_alerts:
        if na.get("scope") == "macro" and na.get("kind") == "black_swan":
            dedup_k = f"MACRO_{na.get('id', '')[:24]}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                pending_msgs.append((98, f"⛈️ 宏观突发黑天鹅：{na['title']}", f"- **来源**：{na['source']} {na['time_hm']}\n- **内容**：{na['text']}\n- **应对**：{na['action']}"))

    # 5b) 持仓守护巡检
    for c, h_item in holdings.items():
        qt = qt_map.get(v98.code_to_symbol(c))
        if not qt:
            continue
        rm = rows_by_code.get(c) or {}
        old_peak = v98.to_float(h_item.get("hold_peak"), 0.0)
        h_days = count_trade_days_between(str(h_item.get("hold_date") or ""), trade_date, idx_map)
        mp_w = parse_lw_to_wan(rm.get("lw_mingpan"))
        ap_w = parse_lw_to_wan(rm.get("lw_anpan"))
        lw_trap = (mp_w is not None and ap_w is not None and mp_w > 0 and ap_w < 0)
        bars, pre_c = fetch_intraday_bars(c)
        wash = analyze_intraday_v18(
            bars, pre_c or float(qt.get("prev_close") or 0.0),
            stop_line=round(v98.to_float(h_item.get("hold_cost"), 0.0) * 0.955, 2),
            is_t1_dip=False, lw_trap=lw_trap,
        )
        res = evaluate_holding_v18(h_item, rm, qt, wash, swan_by_code.get(c), h_days, now_hm, sell_mode=SELL_MODE)
        if v98.to_float(h_item.get("hold_peak"), 0.0) > old_peak + 1e-4:
            holdings_dirty = True
        if res:
            dedup_k = f"H_{c}_{res['code']}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                nm = str(h_item.get("name") or qt.get("name") or c)
                pending_msgs.append((res["prio"], f"💼 {nm}({c}) {res['headline']}", res["body"]))

    # 5c) T+1 低吸买点巡检（严格受大盘绿灯 + 非周五 + 09:45 保护窗控制）
    if market_green_ok and t1_codes and now_hm >= 9 * 60 + 45:
        for c in t1_codes:
            qt = qt_map.get(v98.code_to_symbol(c))
            rm = rows_by_code.get(c) or {}
            if not qt or not rm:
                continue
            sig_c = v98.to_float(rm.get("signal_close") or qt.get("prev_close"), 0.0)
            dip_px = round(sig_c * 0.985, 2) if sig_c > 0 else 0.0
            stop_l = round(dip_px * 0.955, 2) if dip_px > 0 else 0.0
            mp_w = parse_lw_to_wan(rm.get("lw_mingpan"))
            ap_w = parse_lw_to_wan(rm.get("lw_anpan"))
            lw_trap = (mp_w is not None and ap_w is not None and mp_w > 0 and ap_w < 0)
            bars, pre_c = fetch_intraday_bars(c)
            wash = analyze_intraday_v18(
                bars, pre_c or float(qt.get("prev_close") or 0.0),
                dip_px=dip_px, stop_line=stop_l, is_t1_dip=True, lw_trap=lw_trap,
            )
            res = evaluate_t1_buy_v18(rm, qt, wash, swan_by_code.get(c), now_hm, buy_mode=BUY_MODE)
            if res:
                dedup_k = f"B_{c}_{res['code']}"
                if dedup_k not in sent_map:
                    sent_map[dedup_k] = now_ts
                    nm = str(rm.get("name") or qt.get("name") or c)
                    pending_msgs.append((res["prio"], f"🎯 {nm}({c}) {res['headline']}", res["body"]))

    # 6) 合并推送 & 持久化去重状态/最高价
    if pending_msgs:
        pending_msgs.sort(key=lambda x: x[0], reverse=True)
        top_title = pending_msgs[0][1] if len(pending_msgs) == 1 else f"🔔 V18.0 盘中买卖提醒（{len(pending_msgs)}条）"
        md_lines = [f"### {top_title}", f"> 时间：{now_ts} ｜ 卖法：`{SELL_MODE}` ｜ 买法：`{BUY_MODE}`", ""]
        for _, hd, bd in pending_msgs:
            md_lines.append(f"#### {hd}\n{bd}\n")
        broadcast_alert(top_title, "\n".join(md_lines))
    else:
        lock_note = "（今日大盘/周五锁开仓）" if not market_green_ok else "（大盘绿灯）"
        print(f"[{now_ts}] V18.0 巡检完成：持仓 {len(holdings)} 只 / T+1候选 {len(t1_codes)} 只 {lock_note}，暂无新触发报警。", flush=True)

    if holdings_dirty:
        save_json(HOLDINGS_FILE, holdings)
    save_json(ALERT_STATE_FILE, alert_state)


if __name__ == "__main__":
    main()