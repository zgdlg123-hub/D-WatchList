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

# ==============================================================================
# V19.0 双引擎并驾齐驱盘中双通道闹钟（微信 + 钉钉 + 7×24黑天鹅雷达）
# 物理隔离铁律（两套逻辑 100% 独立守护，绝不打架）：
# 1) SYS1 (V19.0四核)：G3季线总闸 + 满血绿灯广度 + 周一~周四 + 09:45后 -0.5%~-0.8%浅绿拐头吸；
#    持仓走对称 T+5（支持 sell7_t5 / sell10_t5 / pair_t5 分引擎配卖），-4.5% 防针硬止损
# 2) SYS2 (v19_two_cond_module原版逻辑零修改)：
#    - COND_F05_LOCK：大盘 sh_bull20；09:45后开盘-3.5%~+1.5%踩-1.5%绿吸；-4.5%损/+3%卖半/+7%或T+5清
#    - COND_F01_VCP ：大盘 sh_bull20 & sh_ma60_safe；09:35后开盘-1.5%~+3.5%突破+1.5%买；
#                     持仓走专属规则：-6.0%硬止损 + 浮盈曾超+5%后收盘破MA10止盈 + 最长T+20清
# ==============================================================================

HOLDINGS_FILE = "holdings.json"
POOL_FILE = "stock_pool.json"
DATA_FILE = "docs/data.json"
ALERT_STATE_FILE = "hold_alert_state.json"
NEWS_RADAR_OUT = "docs/news_radar.json"

DINGTALK_WEBHOOK = os.environ.get("DINGTALK_WEBHOOK", "").strip()
DINGTALK_SECRET = os.environ.get("DINGTALK_SECRET", "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
WECOM_WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()
RISK_MODE = os.environ.get("V19_RISK_MODE", "conservative").strip().lower()
SELL_MODE = os.environ.get("V19_SELL_MODE", os.environ.get("V17_SELL_MODE", "sell7_t5")).strip().lower()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()

V19_CORE_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L")
V19_T1_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L", "KW_RES", "BOX_BREAK")

# 7×24 突发新闻正则（与前端 1:1 对齐）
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


def calc_sh_macro_for_sys2(idx_map, sh_close):
    """独立计算 SYS2 所需的 sh_bull20 与 sh_ma60_safe（站稳MA60且MA20斜率>=-0.40%）"""
    dates = sorted(idx_map.keys())
    closes = [float(idx_map[d][4]) for d in dates if float(idx_map[d][4] or 0) > 0]
    cur_c = float(sh_close or (closes[-1] if closes else 0.0))
    if len(closes) < 20:
        return {"sh_bull20": True, "sh_ma60_safe": True, "sh_ma20": round(cur_c, 2), "sh_ma60": round(cur_c, 2)}
    ma20 = sum(closes[-20:]) / 20.0
    bull20 = bool(cur_c >= ma20)
    if len(closes) >= 25:
        ma20_p5 = sum(closes[-25:-5]) / 20.0
        slope = ((ma20 - ma20_p5) / ma20_p5 * 100.0) if ma20_p5 > 0 else 0.0
    else:
        slope = 0.0
    if len(closes) >= 60:
        ma60 = sum(closes[-60:]) / 60.0
        above60 = bool(cur_c >= ma60)
    else:
        ma60 = ma20
        above60 = bull20
    return {
        "sh_bull20": bull20,
        "sh_ma60_safe": bool(above60 and slope >= -0.40),
        "sh_ma20": round(ma20, 2),
        "sh_ma60": round(ma60, 2),
        "sh_ma20_slope_pct": round(slope, 2),
    }


def fetch_stock_ma10_live(code, live_close):
    """仅对 SYS2 F01_VCP 持仓按需计算实时 MA10，不拖慢整体巡检"""
    df, _, _ = v98.fetch_daily_kline(v98.code_to_symbol(code), days=25, qfq=True)
    if df.empty or len(df) < 10:
        return 0.0
    closes = df["close"].to_numpy(dtype=float).tolist()
    if live_close > 0:
        today_str = v98.get_bj_now().strftime("%Y-%m-%d")
        if str(df["date"].iloc[-1])[:10] == today_str:
            closes[-1] = float(live_close)
        else:
            closes.append(float(live_close))
    if len(closes) < 10:
        return 0.0
    return round(sum(closes[-10:]) / 10.0, 2)


# ==================== 免费实时分时拉取 + 六维洗盘/出货分析 ====================
def fetch_intraday_bars(code):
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
    above_vwap = last["p"] >= last["a"] * 0.999
    last4 = bars[-4:]
    min4 = min(x["p"] for x in last4)
    stopped_falling_3m = len(last4) >= 3 and (last["p"] > min4 * 1.001) and (last["p"] >= last4[-2]["p"])
    is_rebounding_shrink = bool(stopped_falling_3m and vol_ratio_dn_up <= 1.05 and net_flow_pct > -6.0 and dump_spikes == 0)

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
        "above_vwap": above_vwap,
        "net_flow_pct": net_flow_pct,
        "vol_ratio_dn_up": vol_ratio_dn_up,
        "below_vwap_mins": below_vwap_mins,
        "stopped_falling_3m": stopped_falling_3m,
        "is_true_dump": is_true_dump,
        "dump_reason": " + ".join(reasons),
    }


# ==================== 7×24 突发新闻雷达 ====================
def fetch_7x24_news():
    items = []
    sess = v98.get_session()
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
                        "持仓突发黑天鹅！不等止损线，优先反抽离场避险！" if (is_bad and has_hold)
                        else ("备选股突发黑天鹅！立刻放弃开仓！" if is_bad else "持仓突发超级利好！开启防卖飞护盾格局！")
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


# ==================== 双通道推送：钉钉 + 微信 ====================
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


# ==================== 规则随票走：独立持仓守护评估（SYS1 T+5 与 SYS2 VCP_MA10_T20 严格分轨） ====================
def detect_holding_rule_kind(h_item, pool_item, row_meta):
    """识别该持仓是否属于 SYS2 F01_VCP 波段规则（-6%损 / 盈>5%破MA10 / 最长T+20）"""
    explicit = str(h_item.get("exit_rule") or (pool_item or {}).get("exit_rule") or "").upper()
    if "F01" in explicit or "VCP" in explicit:
        return "SYS2_F01_VCP"
    if not (row_meta or {}).get("sys1_active"):
        s2_ids = list((pool_item or {}).get("sys2_cond_ids") or [])
        s2_hits = list((row_meta or {}).get("sys2_hits") or (pool_item or {}).get("sys2_hits") or (pool_item or {}).get("sys2_last_hits") or [])
        if "COND_F01_VCP" in s2_ids or any(isinstance(x, dict) and x.get("cond_id") == "COND_F01_VCP" for x in s2_hits):
            if "COND_F05_LOCK" not in s2_ids:
                return "SYS2_F01_VCP"
    return "SYS1_T5"


def evaluate_holding_v19(h_item, pool_item, row_meta, qt, wash, news_swan, hold_days, now_hm, sell_mode="sell7_t5", ma10_live=0.0):
    cost = v98.to_float(h_item.get("hold_cost"), 0.0)
    if cost <= 0 or not qt or qt.get("close", 0) <= 0:
        return None
    price = float(qt["close"])
    high_p = float(qt.get("high") or price)
    prev_c = float(qt.get("prev_close") or price)
    chg = (price - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0
    zt_p = float(qt.get("zt_price") or 0.0)
    is_zt = (zt_p > 0 and price >= zt_p - 1e-4 and abs(price - high_p) < 1e-4) or chg >= 9.75

    peak = max(v98.to_float(h_item.get("hold_peak"), cost), cost, price, high_p if hold_days >= 1 else price)
    h_item["hold_peak"] = round(peak, 3)
    pnl = (price - cost) / cost * 100.0
    peak_pnl = (peak - cost) / cost * 100.0

    # P0 通用最高危：突发黑天鹅
    if news_swan and (not is_zt):
        return {
            "code": "HOLD_NEWS_SWAN", "prio": 100,
            "headline": "🦢 持仓黑天鹅警报 · 立刻避险",
            "body": f"命中突发黑天鹅【{news_swan.get('kw', '利空')}】：{news_swan.get('title', '')}。现价 {price:.2f}（盈亏 {pnl:+.1f}%），优先反抽离场！",
        }

    rule_kind = detect_holding_rule_kind(h_item, pool_item, row_meta)

    # ==================== 轨道 B：SYS2 · COND_F01_VCP 专属波段守护（绝不拿 -4.5% / T+5 误杀它！） ====================
    if rule_kind == "SYS2_F01_VCP":
        stop60 = round(cost * 0.940, 2)
        if (not is_zt) and pnl <= -6.0:
            return {
                "code": "HOLD_VCP_STOP6", "prio": 99,
                "headline": f"🔴 [SYS2·VCP] 触 -6.0% 止损线 · 立刻砍仓",
                "body": f"现价 {price:.2f} 跌破 F01_VCP 止损线 {stop60:.2f}（当前 {pnl:+.1f}%），严格执行 -6% 硬止损离场！",
            }
        if is_zt:
            return None
        if peak_pnl >= 5.0 and ma10_live > 0 and price < ma10_live and now_hm >= 14 * 60 + 30:
            return {
                "code": "HOLD_VCP_BRK_MA10", "prio": 88,
                "headline": f"🟠 [SYS2·VCP] 盈超+5%后尾盘破 MA10({ma10_live:.2f}) · 止盈落袋",
                "body": f"曾最高盈利 +{peak_pnl:.1f}%，现价 {price:.2f}（盈亏 {pnl:+.1f}%）尾盘有效跌破 10 日线 {ma10_live:.2f}，按 F01_VCP 原版规则止盈清仓！",
            }
        if hold_days >= 20 and now_hm >= 14 * 60 + 35:
            return {
                "code": "HOLD_VCP_T20", "prio": 85,
                "headline": f"⏰ [SYS2·VCP] 持满最长 T+{hold_days}/20 · 尾盘清仓",
                "body": f"已持满 F01_VCP 最长 20 个交易日（现价 {price:.2f} / 盈亏 {pnl:+.1f}%），14:50 前按纪律收官！",
            }
        return None

    # ==================== 轨道 A：SYS1 (V19.0四核) & SYS2 (F05首板) 对称 T+5 守护 ====================
    half_px = v98.to_float(h_item.get("hold_half_sell_px"), 0.0)
    half_sold = half_px > 0
    eff_be = round(max(0.01, 2.0 * cost - half_px * 0.998 + cost * 0.002), 2) if half_sold else round(cost * 1.002, 2)
    stop45 = round(cost * 0.955, 2)
    split30 = round(cost * 1.030, 2)
    tp70 = round(cost * 1.070, 2)
    lock5 = round(cost * 1.050, 2)
    dd_limit = max(v98.to_float(h_item.get("hold_dd_pct"), 3.5), 5.5 if row_meta.get("prev_is_zt") else 1.0)
    dd_from_peak = max(0.0, (peak - price) / peak * 100.0) if peak > 0 else 0.0

    # 分引擎配卖自动适配：若设置为 pair_t5，LOW_QI/DI_TO_QI/F05走卖7，TU_6L/XI_4L走卖10
    pt_hold = str((row_meta or {}).get("pool_type") or "")
    eff_sell = sell_mode
    if sell_mode == "pair_t5":
        eff_sell = "sell10_t5" if pt_hold in ("TU_6L", "XI_4L") else "sell7_t5"
    use_s7 = (eff_sell != "sell10_t5")

    red_tags = list((row_meta or {}).get("bad_red_tags") or [])
    red_reasons = list((row_meta or {}).get("bad_red_reasons") or [])
    has_fatal = bool((row_meta or {}).get("has_fatal_risk", False)) or bool(red_tags)
    is_true_dump = bool(wash and wash.get("is_true_dump"))
    prev_zt = bool((row_meta or {}).get("prev_is_zt", False))

    is_hard_stop = (not is_zt) and (((not half_sold) and pnl <= -4.5) or (half_sold and price <= max(stop45, eff_be) and pnl < 0))
    if is_hard_stop:
        return {
            "code": "HOLD_HARD_STOP", "prio": 99,
            "headline": "🔴 触发 -4.5% 硬止损 · 立刻市价砍仓",
            "body": f"现价 {price:.2f} 已跌破防针止损线 {stop45:.2f}（当前盈亏 {pnl:+.1f}%），严守保命铁律立刻砍仓！",
        }
    if (not is_zt) and (half_sold or peak_pnl >= 2.5) and pnl <= 0.2:
        return {
            "code": "HOLD_BE_STOP", "prio": 95,
            "headline": "🛡️ 触保本底线 · 立刻平盘清仓",
            "body": f"最高曾盈 +{peak_pnl:.1f}%，现价 {price:.2f} 回吐至保本线 {eff_be:.2f}（盈亏 {pnl:+.1f}%），绝不让盈利变亏损！",
        }
    if (not is_zt) and (has_fatal or is_true_dump) and pnl > 0.2:
        parts = list(red_reasons) if red_reasons else ([f"盘面亮红牌【{'/'.join(red_tags)}】"] if red_tags else [])
        if is_true_dump and wash and wash.get("dump_reason"):
            parts.append(f"分时{wash['dump_reason']}")
        why_txt = "；".join(parts) or "盘面出现放量滞涨/派发迹象"
        return {
            "code": "HOLD_PROFIT_WARN", "prio": 88,
            "headline": f"🟠 浮盈遇派发预警（+{pnl:.1f}%）· 建议先卖半锁利",
            "body": (
                f"现价 {price:.2f} 远高于 -4.5% 硬止损({stop45:.2f})，未破止损！\n"
                f"- **雷点明细**：{why_txt}\n"
                f"- **防卖飞最优解**：趁高**先卖一半锁定 +{pnl:.1f}% 利润**，余半守保本价 **{eff_be:.2f}**（或+5%锁利线 {lock5:.2f}）！"
            ),
        }
    if (not is_zt) and (has_fatal or is_true_dump) and pnl <= 0.2:
        why_txt = "；".join(red_reasons) if red_reasons else (wash.get("dump_reason") if wash else "盘面派发红牌")
        return {
            "code": "HOLD_WEAK_WARN", "prio": 90,
            "headline": f"🔴 水下亮红牌预警（{pnl:+.1f}%）· 反抽优先撤",
            "body": f"现价 {price:.2f} 处于浮亏且触发【{why_txt}】，反抽分时均价无力优先离场，不等跌穿 -4.5%({stop45:.2f})！",
        }
    if is_zt:
        return None
    if prev_zt and chg >= 0:
        if now_hm >= 14 * 60 + 30 and chg < 4.0:
            return {
                "code": "HOLD_PREV_ZT_TAIL", "prio": 82,
                "headline": f"🟠 昨涨停 14:30 未封板 · 兑现落袋（{pnl:+.1f}%）",
                "body": f"昨涨停股尾盘 14:30 未封板（现价 {price:.2f} / 当日 {chg:+.1f}%），按纪律兑现。",
            }
        return None
    if use_s7 and (not half_sold) and pnl >= 3.0:
        return {
            "code": "HOLD_SELL7_HALF", "prio": 85,
            "headline": f"🎯 卖7 触 +3% 卖半线（+{pnl:.1f}%）· 立刻先卖一半",
            "body": f"现价 {price:.2f} 冲破 +3.0%({split30:.2f})！果断**先卖一半落袋**，余半保本线抬至 {eff_be:.2f} 冲 +7%({tp70:.2f}) 或拿满 T+5！",
        }
    if use_s7 and half_sold and pnl >= 7.0:
        return {
            "code": "HOLD_SELL7_TP7", "prio": 86,
            "headline": f"🔥 卖7 余半触 +7% 全清线（+{pnl:.1f}%）· 吃满收官",
            "body": f"余半底仓冲破 +7.0%({tp70:.2f})，现价 {price:.2f} 全仓止盈收官！",
        }
    if (not use_s7) and peak_pnl >= 6.0 and pnl <= 5.0:
        return {
            "code": "HOLD_SELL10_LOCK5", "prio": 86,
            "headline": f"👑 卖10 触 +5% 移动锁利（+{pnl:.1f}%）· 落袋清仓",
            "body": f"最高曾盈 +{peak_pnl:.1f}%，现回落至 +5% 锁利线 {lock5:.2f}，按卖10纪律全仓锁利！",
        }
    if peak_pnl >= 8.0 and dd_from_peak >= dd_limit:
        return {
            "code": "HOLD_TRAIL_STOP", "prio": 84,
            "headline": f"🟠 高位回撤锁利（+{pnl:.1f}%）",
            "body": f"较最高价 {peak:.2f} 回撤 {dd_from_peak:.1f}%（≥{dd_limit:.1f}%），现价 {price:.2f} 锁定利润落袋！",
        }
    if hold_days >= 5 and now_hm >= 14 * 60 + 35:
        return {
            "code": "HOLD_T5_CLOSE", "prio": 85,
            "headline": f"⏰ 持满 T+{hold_days}/5 闭环 · 14:50 前清仓",
            "body": f"已持满第 {hold_days} 个交易日且未封涨停（现价 {price:.2f} / 盈亏 {pnl:+.1f}%），14:50 前按对称 T+5 纪律清仓！",
        }
    return None


# ==================== 轨道 A：SYS1 (V19.0四核) T+1 浅绿低吸买点闹钟 ====================
def evaluate_sys1_t1_buy_v19(row_meta, qt, wash, news_swan, now_hm, g3_gate):
    if not (g3_gate or {}).get("allow_open", False):
        return None  # G3季线 / 满血绿灯广度 / 周五红锁 任一不满足直接静默
    if now_hm < 9 * 60 + 45:
        return None  # 09:30~09:45 假摔保护窗严禁开仓
    if not qt or qt.get("close", 0) <= 0:
        return None
    if news_swan or row_meta.get("is_loss") or row_meta.get("has_fatal_risk") or row_meta.get("bad_red_tags"):
        return None

    pt = str(row_meta.get("pool_type") or "")
    if pt not in V19_CORE_POOLS:
        return None

    # 老王验资硬闸（T+1 允许正常回踩小幅流出，严拦未验老王/明拉暗砸/大额>=3%出逃）
    sig_mp, sig_ap = parse_lw_to_wan(row_meta.get("signal_lw_mp")), parse_lw_to_wan(row_meta.get("signal_lw_ap"))
    cur_mp, cur_ap = parse_lw_to_wan(row_meta.get("lw_mingpan")), parse_lw_to_wan(row_meta.get("lw_anpan"))
    has_sig_lw = (sig_mp is not None) or (sig_ap is not None)
    has_cur_lw = (cur_mp is not None) or (cur_ap is not None)
    if not (has_sig_lw or has_cur_lw):
        return None

    def _lw_ok(m, a):
        mv, av = float(m or 0.0), float(a or 0.0)
        return av > 0 and (mv > 0 or (mv + av >= 0) or (av >= abs(mv) * 0.55))

    if has_sig_lw and (not _lw_ok(sig_mp, sig_ap)) and (not (has_cur_lw and _lw_ok(cur_mp, cur_ap))):
        return None
    if has_cur_lw:
        cm, ca = float(cur_mp or 0.0), float(cur_ap or 0.0)
        ctot = cm + ca
        amt_w = float(qt.get("amount") or 0.0) / 10000.0
        if cm > 0 and ca < 0:
            return None
        if ctot < 0 and ((amt_w > 0 and abs(ctot) / amt_w * 100.0 >= 3.0) or (amt_w <= 0 and abs(ctot) >= 1500.0)):
            return None

    sig_close = v98.to_float(row_meta.get("signal_close") or qt.get("prev_close"), 0.0)
    if sig_close <= 0:
        return None
    open_p = float(qt.get("open") or qt["close"])
    price = float(qt["close"])
    open_pct = (open_p - sig_close) / sig_close * 100.0
    if open_pct < -3.0 or open_pct > 1.0:
        return None

    # V19.0 黄金高原买区：-0.5% ~ -0.8% 浅绿低吸
    dip_px = round(sig_close * 0.995, 2)
    dip_deep = round(sig_close * 0.992, 2)
    stop_line = round(dip_px * 0.955, 2)
    if price < stop_line or (wash and wash.get("is_true_dump")):
        return None

    if price <= dip_px * 1.003:
        if wash and (not wash.get("stopped_falling_3m") or wash.get("vol_ratio_dn_up", 1.0) > 1.35):
            return None
        pos_c = v98.get_v19_position_pct(pt, mode="conservative")
        pos_a = v98.get_v19_position_pct(pt, mode="aggressive")
        eng_lbl = v98.ENGINE_CN.get(pt, pt)
        vr_txt = f"跌/涨量比 {wash['vol_ratio_dn_up']:.2f}x" if wash else "盘口平稳"
        return {
            "code": f"SYS1_DIP05_{pt}", "prio": 93,
            "headline": f"🟢 [SYS1·{eng_lbl}] 浅绿拐头买点触发！",
            "body": (
                f"- 现价 **{price:.2f}** 踩入 V19.0 浅绿买区({dip_deep:.2f}~{dip_px:.2f})并缩量止跌拐头（{vr_txt}）\n"
                f"- 建议仓位：稳健 **{pos_c}%** / 激进 **{pos_a}%** ｜ 开盘 {open_pct:+.1f}% 合格\n"
                f"- 买后立刻挂条件单：-4.5% 止损 **{stop_line:.2f}** ｜ +3% 卖半 **{round(dip_px * 1.03, 2):.2f}**"
            ),
        }
    return None


# ==================== 轨道 B：SYS2 (F05锁筹首板 + F01底部VCP) 独立 T+1 买点闹钟 ====================
def evaluate_sys2_t1_buy(pool_item, qt, wash, news_swan, now_hm, sh_macro):
    """完全遵循 v19_two_cond_module.py 原版参数与买卖条件，不与 SYS1 互相干涉"""
    if news_swan or (not qt) or qt.get("close", 0) <= 0:
        return None
    hits = pool_item.get("sys2_hits") if isinstance(pool_item.get("sys2_hits"), list) else []
    if not hits:
        return None
    sig_close = v98.to_float(pool_item.get("sys2_signal_close") or hits[0].get("close") or qt.get("prev_close"), 0.0)
    if sig_close <= 0:
        return None
    open_p = float(qt.get("open") or qt["close"])
    price = float(qt["close"])
    open_pct = (open_p - sig_close) / sig_close * 100.0

    for h in hits:
        cid = str(h.get("cond_id") or "")
        # 条件1：COND_F05_LOCK（开盘 -3.5%~+1.5% 内，09:45后回踩 -1.5% 绿吸）
        if cid == "COND_F05_LOCK":
            if not sh_macro.get("sh_bull20", False):
                continue
            if now_hm < 9 * 60 + 45 or not (-3.5 <= open_pct <= 1.5):
                continue
            dip15 = round(sig_close * 0.985, 2)
            stop45 = round(dip15 * 0.955, 2)
            if price < stop45 or (wash and wash.get("is_true_dump")):
                continue
            if price <= dip15 * 1.005:
                if wash and (not wash.get("stopped_falling_3m") or wash.get("vol_ratio_dn_up", 1.0) > 1.35):
                    continue
                return {
                    "code": "SYS2_F05_BUY", "prio": 91,
                    "headline": "🔷 [SYS2·F05锁筹首板] -1.5% 绿吸买点触发！",
                    "body": (
                        f"- 现价 **{price:.2f}** 回踩 F05 绿吸位 **{dip15:.2f}**(-1.5%)且缩量企稳（开盘 {open_pct:+.1f}%）\n"
                        f"- 原版规则：-4.5% 止损 **{stop45:.2f}** ｜ +3% 卖半 **{round(dip15 * 1.03, 2):.2f}** ｜ 保本冲 +7% 或 T+5 清"
                    ),
                }

        # 条件2：COND_F01_VCP（开盘 -1.5%~+3.5% 内，09:35后向上突破 +1.5% 且站稳均价买）
        elif cid == "COND_F01_VCP":
            if not (sh_macro.get("sh_bull20", False) and sh_macro.get("sh_ma60_safe", False)):
                continue
            if now_hm < 9 * 60 + 35 or not (-1.5 <= open_pct <= 3.5):
                continue
            trig_px = round(sig_close * 1.015, 2)
            stop60 = round(trig_px * 0.940, 2)
            if wash and (wash.get("is_true_dump") or (not wash.get("above_vwap", True))):
                continue
            if trig_px <= price <= round(sig_close * 1.055, 2):
                return {
                    "code": "SYS2_F01_BUY", "prio": 90,
                    "headline": "🔷 [SYS2·F01底部VCP] +1.5% 突破起爆买点触发！",
                    "body": (
                        f"- 现价 **{price:.2f}** 放量站上 VCP 起爆位 **{trig_px:.2f}**(+1.5%)且在分时均价上方（开盘 {open_pct:+.1f}%）\n"
                        f"- 原版波段规则：-6.0% 止损 **{stop60:.2f}** ｜ 盈超 +5% 后收盘破 MA10 走（最长 T+20）"
                    ),
                }
    return None


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_hm = now_bj.hour * 60 + now_bj.minute
    now_ts = now_bj.strftime("%Y-%m-%d %H:%M:%S")

    # 1) 交易日检查 & 两套宏观大盘总闸独立计算
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return
    trade_date = idx_info["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过闹钟巡检。", flush=True)
        return

    sh_macro = calc_sh_macro_for_sys2(idx_map, idx_info["close"])

    # 2) 加载持仓保险箱、股票池与看板状态
    holdings = load_json(HOLDINGS_FILE, {})
    if not isinstance(holdings, dict):
        holdings = {}
    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    pool_by_code = {str(x.get("code") or "").strip(): x for x in pool if isinstance(x, dict) and x.get("code")}
    data_obj = load_json(DATA_FILE, {})
    rows_by_code = {str(r.get("code") or "").strip(): r for r in (data_obj.get("rows") or []) if isinstance(r, dict) and r.get("code")}

    holdings_dirty = False
    for c, it in pool_by_code.items():
        hc = v98.to_float(it.get("hold_cost"), 0.0)
        if hc > 0 and c not in holdings:
            holdings[c] = {
                "code": c, "name": str(it.get("name") or c), "hold_cost": round(hc, 3),
                "hold_peak": round(v98.to_float(it.get("hold_peak"), hc), 3),
                "hold_dd_pct": round(v98.to_float(it.get("hold_dd_pct"), 3.5), 1),
                "hold_half_sell_px": (round(v98.to_float(it.get("hold_half_sell_px"), 0.0), 3) or None),
                "hold_date": str(it.get("hold_date") or trade_date),
            }
            holdings_dirty = True

    # 分别找出今日 SYS1 T+1 候选 与 SYS2 T+1 候选（互不干扰）
    sys1_t1_codes = []
    sys2_t1_codes = []
    for c, it in pool_by_code.items():
        if c in holdings:
            continue
        if str(it.get("signal_pool") or "") in V19_T1_POOLS and count_trade_days_between(str(it.get("signal_date") or ""), trade_date, idx_map) == 1:
            sys1_t1_codes.append(c)
        if isinstance(it.get("sys2_hits"), list) and it.get("sys2_hits") and count_trade_days_between(str(it.get("sys2_signal_date") or ""), trade_date, idx_map) == 1:
            sys2_t1_codes.append(c)

    watch_codes = sorted(set(list(holdings.keys()) + sys1_t1_codes + sys2_t1_codes))

    # 3) 若有 SYS1 T+1 候选，2 秒极速同步实时全主板广度并校验 SYS1 G3 季线总闸
    mb = data_obj.get("market_breadth") if isinstance(data_obj.get("market_breadth"), dict) else {}
    if sys1_t1_codes:
        try:
            live_mb = v98.fetch_fast_market_breadth()
            if isinstance(live_mb, dict) and live_mb.get("total", 0) >= 300:
                if mb.get("ma3_up_ratio") is not None:
                    live_mb["ma3_up_ratio"] = mb["ma3_up_ratio"]
                mb = live_mb
        except Exception:
            pass
    g3_gate = v98.check_g3_macro_gate(idx_info=idx_info, market_breadth=mb, now_bj=now_bj)

    # 4) 7×24 突发新闻雷达
    target_stocks = []
    for c in watch_codes:
        nm = str((holdings.get(c) or {}).get("name") or (rows_by_code.get(c) or {}).get("name") or (pool_by_code.get(c) or {}).get("name") or c)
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
        print(f"[{now_ts}] 当前无持仓/双引擎T+1候选且无宏观黑天鹅，巡检静默完成。", flush=True)
        return

    # 5) 批量行情 + 分时微结构分析
    qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in watch_codes]) if watch_codes else {}
    alert_state = load_json(ALERT_STATE_FILE, {})
    if not isinstance(alert_state, dict) or alert_state.get("date") != trade_date:
        alert_state = {"date": trade_date, "sent": {}}
    sent_map = alert_state.setdefault("sent", {})

    pending_msgs = []
    # 5a) 宏观黑天鹅
    for na in news_alerts:
        if na.get("scope") == "macro" and na.get("kind") == "black_swan":
            dedup_k = f"MACRO_{na.get('id', '')[:24]}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                pending_msgs.append((98, f"⛈️ 宏观突发黑天鹅：{na['title']}", f"- **来源**：{na['source']} {na['time_hm']}\n- **内容**：{na['text']}\n- **应对**：{na['action']}"))

    # 5b) 持仓守护巡检（自动识别 SYS1 T+5 与 SYS2 F01_VCP MA10/T+20）
    for c, h_item in holdings.items():
        qt = qt_map.get(v98.code_to_symbol(c))
        if not qt:
            continue
        rm = rows_by_code.get(c) or {}
        pi = pool_by_code.get(c) or {}
        old_peak = v98.to_float(h_item.get("hold_peak"), 0.0)
        h_days = count_trade_days_between(str(h_item.get("hold_date") or ""), trade_date, idx_map)
        mp_w, ap_w = parse_lw_to_wan(rm.get("lw_mingpan")), parse_lw_to_wan(rm.get("lw_anpan"))
        lw_trap = (mp_w is not None and ap_w is not None and mp_w > 0 and ap_w < 0)
        bars, pre_c = fetch_intraday_bars(c)
        wash = analyze_intraday_v18(
            bars, pre_c or float(qt.get("prev_close") or 0.0),
            stop_line=round(v98.to_float(h_item.get("hold_cost"), 0.0) * 0.955, 2),
            is_t1_dip=False, lw_trap=lw_trap,
        )
        ma10_live = fetch_stock_ma10_live(c, float(qt["close"])) if detect_holding_rule_kind(h_item, pi, rm) == "SYS2_F01_VCP" else 0.0
        res = evaluate_holding_v19(h_item, pi, rm, qt, wash, swan_by_code.get(c), h_days, now_hm, sell_mode=SELL_MODE, ma10_live=ma10_live)
        if v98.to_float(h_item.get("hold_peak"), 0.0) > old_peak + 1e-4:
            holdings_dirty = True
        if res:
            dedup_k = f"H_{c}_{res['code']}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                nm = str(h_item.get("name") or qt.get("name") or c)
                pending_msgs.append((res["prio"], f"💼 {nm}({c}) {res['headline']}", res["body"]))

    # 5c) SYS1 T+1 浅绿低吸巡检
    if g3_gate.get("allow_open") and sys1_t1_codes and now_hm >= 9 * 60 + 45:
        for c in sys1_t1_codes:
            qt = qt_map.get(v98.code_to_symbol(c))
            rm = rows_by_code.get(c) or {}
            if not qt or not rm:
                continue
            sig_c = v98.to_float(rm.get("signal_close") or qt.get("prev_close"), 0.0)
            dip_px = round(sig_c * 0.995, 2) if sig_c > 0 else 0.0
            stop_l = round(dip_px * 0.955, 2) if dip_px > 0 else 0.0
            mp_w, ap_w = parse_lw_to_wan(rm.get("lw_mingpan")), parse_lw_to_wan(rm.get("lw_anpan"))
            lw_trap = (mp_w is not None and ap_w is not None and mp_w > 0 and ap_w < 0)
            bars, pre_c = fetch_intraday_bars(c)
            wash = analyze_intraday_v18(
                bars, pre_c or float(qt.get("prev_close") or 0.0),
                dip_px=dip_px, stop_line=stop_l, is_t1_dip=True, lw_trap=lw_trap,
            )
            res = evaluate_sys1_t1_buy_v19(rm, qt, wash, swan_by_code.get(c), now_hm, g3_gate)
            if res:
                dedup_k = f"B1_{c}_{res['code']}"
                if dedup_k not in sent_map:
                    sent_map[dedup_k] = now_ts
                    nm = str(rm.get("name") or qt.get("name") or c)
                    pending_msgs.append((res["prio"], f"🎯 {nm}({c}) {res['headline']}", res["body"]))

    # 5d) SYS2 T+1 买点巡检（完全独立于 SYS1 总闸，严格遵守 F05 / F01 原版条件）
    if sys2_t1_codes and now_hm >= 9 * 60 + 35:
        for c in sys2_t1_codes:
            qt = qt_map.get(v98.code_to_symbol(c))
            pi = pool_by_code.get(c) or {}
            if not qt or not pi:
                continue
            bars, pre_c = fetch_intraday_bars(c)
            wash = analyze_intraday_v18(bars, pre_c or float(qt.get("prev_close") or 0.0), is_t1_dip=True)
            res = evaluate_sys2_t1_buy(pi, qt, wash, swan_by_code.get(c), now_hm, sh_macro)
            if res:
                dedup_k = f"B2_{c}_{res['code']}"
                if dedup_k not in sent_map:
                    sent_map[dedup_k] = now_ts
                    nm = str(pi.get("name") or qt.get("name") or c)
                    pending_msgs.append((res["prio"], f"🔷 {nm}({c}) {res['headline']}", res["body"]))

    # 6) 合并播报 & 持久化状态
    if pending_msgs:
        pending_msgs.sort(key=lambda x: x[0], reverse=True)
        top_title = pending_msgs[0][1] if len(pending_msgs) == 1 else f"🔔 V19.0 双引擎盘中提醒（{len(pending_msgs)}条）"
        md_lines = [f"### {top_title}", f"> 时间：{now_ts} ｜ 卖法：`{SELL_MODE}` ｜ SYS1闸：{'绿灯' if g3_gate.get('allow_open') else '锁买'} ｜ SYS2闸：SH20={'开' if sh_macro['sh_bull20'] else '关'}/MA60={'开' if sh_macro['sh_ma60_safe'] else '关'}", ""]
        for _, hd, bd in pending_msgs:
            md_lines.append(f"#### {hd}\n{bd}\n")
        broadcast_alert(top_title, "\n".join(md_lines))
    else:
        print(
            f"[{now_ts}] V19.0 双引擎巡检完成：持仓 {len(holdings)} 只 / SYS1_T1 {len(sys1_t1_codes)} 只 / SYS2_T1 {len(sys2_t1_codes)} 只，暂无新报警。",
            flush=True,
        )

    if holdings_dirty:
        save_json(HOLDINGS_FILE, holdings)
    save_json(ALERT_STATE_FILE, alert_state)


if __name__ == "__main__":
    main()