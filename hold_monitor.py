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
import laowang_engine as lw_eng
# V41.0 全栈单一真源对齐：彻底移除僵尸模块 sys2_core 依赖，100% 读取 core_v98.STRATEGY_RULES

# ==============================================================================
# V26.2 三核实战盘中守护闹钟 (hold_monitor.py)
# 全线统一收紧止损至 -3.5% · 独立四图负面红牌秒警 · 7×24黑天鹅雷达 · 零杂音推送：
# 1) 🔥 超短圣杯持仓（隔夜/4日撑压）：硬止损 -3.5%（涨停豁免）；隔夜轨次日14:40提醒落袋；
#    4日撑压轨冲+3.0%抬保本+0.3%，满4~5日清仓。
# 2) 🏆 四核波段持仓（1~4级）：硬止损 -3.5%；冲+5.0%高抛锁利；满4天尾盘清仓；亮负面红牌/破5日线即警。
# 3) 🔷 首板纯锁持仓（1~2级）：硬止损 -3.5%；冲+3.5%抬保本+0.3%；满5天尾盘清仓。
# 4) 买点分轨播报：
#    - 🏆 四核1~4级（避周五买）：09:25后开-3.5%~-0.8%直买 / 挂-1.2%低吸（>+1.5%或<-3.5%弃）
#    - 🔷 首板1~2级（避周一买）：09:25后挂-2.0%低吸（>+1.0%或<-3.5%弃）
#    - 🔥 超短圣杯1~2级（周四五最赚）：09:25后开-3.5%~-0.5%直买 / 挂-1.5%低吸（>+0.5%或<-3.5%弃）
# ==============================================================================

HOLDINGS_FILE = "holdings.json"
POOL_FILE = "stock_pool.json"
DATA_FILE = "docs/data.json"
ALERT_STATE_FILE = "hold_alert_state.json"
NEWS_RADAR_OUT = "docs/news_radar.json"

DINGTALK_WEBHOOK = (
    os.environ.get("DINGTALK_WEBHOOK", "").strip()
    or os.environ.get("DING_WEBHOOK", "").strip()
)
DINGTALK_SECRET = (
    os.environ.get("DINGTALK_SECRET", "").strip()
    or os.environ.get("DING_SECRET", "").strip()
)
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
WECOM_WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()
TEST_PUSH = os.environ.get("TEST_PUSH", "false").strip().lower() in ("true", "1", "yes", "on")
RISK_MODE = os.environ.get("RISK_MODE", os.environ.get("V19_RISK_MODE", "conservative")).strip().lower()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()

RADAR_RULES_FILE = "radar_rules_v1.json"
DAILY_ANCHOR_FILE = "docs/daily_anchor_lite.json"
MAINBOARD_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")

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
    r"反倾销调查|出口管制|出口限制|芯片禁令|断供|集采大幅降价|产能过剩预警|监管问询函|下调评级|"
    r"定增股上市|限售股上市|定增上市|大额解禁|限售解禁|巨额解禁|龙虎榜机构净卖|机构大额净卖|折价定增"
)
NEWS_STK_GOOD_RE = re.compile(
    r"集体涨价|发布涨价函|产品提价|上调出厂价|现货大涨|价格创.*?新高|重大技术突破|全球首创|"
    r"打破国外垄断|中标.*?亿元|签署.*?重大合同|重大资产重组|重磅并购|资产注入|获批上市|"
    r"业绩大幅预增|净利润.*?(?:翻倍|预增[5-9]\d%|预增\d{3}%)|扭亏为盈|大额回购|实控人增持|"
    r"国家财政补贴|部委.*?(?:重磅支持|行动方案|补贴)|订单暴增|产能供不应求|满产满销"
)
NEWS_NEGATION_RE = re.compile(r"辟谣|传闻不实|消息不实|予以否认|否认.*?传闻|尚未签署|未涉及|无直接业务|不构成重大影响|纯属谣言|澄清公告")
NEWS_NOISE_RE = re.compile(r"^(?:【?(?:早盘|午间|收盘)播报|大宗交易|两市融资余额|沪深两市成交额突破|北向资金实时)")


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
    dates = sorted(idx_map.keys())
    closes = [float(idx_map[d][4]) for d in dates if float(idx_map[d][4] or 0) > 0]
    cur_c = float(sh_close or (closes[-1] if closes else 0.0))
    if len(closes) < 20:
        return {"sh_bull20": True, "sh_above60": True, "sh_ma60_safe": True, "sh_ma20": round(cur_c, 2), "sh_ma60": round(cur_c, 2)}
    ma20 = sum(closes[-20:]) / 20.0
    bull20 = bool(cur_c >= ma20)
    slope = ((ma20 - sum(closes[-25:-5]) / 20.0) / (sum(closes[-25:-5]) / 20.0) * 100.0) if len(closes) >= 25 else 0.0
    ma60 = sum(closes[-60:]) / 60.0 if len(closes) >= 60 else ma20
    above60 = bool(cur_c >= ma60)
    return {
        "sh_bull20": bull20,
        "sh_above60": above60,
        "sh_ma60_safe": bool(above60 and slope >= -0.40),
        "sh_ma20": round(ma20, 2),
        "sh_ma60": round(ma60, 2),
    }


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


def analyze_intraday_wash(bars, pre_c, stop_line=0.0, is_t1_dip=False, lw_trap=False, is_zt=False):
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

    ref_avg = bars[max(0, len(bars) - 16)]["a"] or last["a"]
    vwap_slope_pct = round((last["a"] - ref_avg) / max(ref_avg, 0.001) * 100.0, 2)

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

    chg_pct = (last["p"] - pre_c) / pre_c * 100.0
    above_vwap = last["p"] >= last["a"] * 0.999
    last4 = bars[-4:]
    min4 = min(x["p"] for x in last4)
    stopped_falling_3m = len(last4) >= 3 and (last["p"] > min4 * 1.001) and (last["p"] >= last4[-2]["p"])

    if is_t1_dip:
        is_dump = bool((not is_zt) and (lw_trap or (dump_spikes >= 2 and vol_ratio_dn_up >= 1.60) or (stop_line > 0 and last["p"] < stop_line)))
    else:
        is_dump = bool((not is_zt) and (lw_trap or (below_vwap_mins >= 12 and (dump_spikes >= 1 or net_flow_pct <= -14.0 or vol_ratio_dn_up >= 1.75))))

    reasons = []
    if lw_trap:
        reasons.append("明拉暗砸诱多")
    if below_vwap_mins >= 12 and vwap_slope_pct <= -0.18:
        reasons.append(f"均价下压({vwap_slope_pct:+.2f}%)破均价{below_vwap_mins}分")
    if dump_spikes >= 1:
        reasons.append(f"放量破均价(跌/涨量比{vol_ratio_dn_up:.2f}x)")

    return {
        "last_px": last["p"], "last_avg": last["a"], "above_vwap": above_vwap,
        "net_flow_pct": net_flow_pct, "vol_ratio_dn_up": vol_ratio_dn_up,
        "below_vwap_mins": below_vwap_mins, "stopped_falling_3m": stopped_falling_3m,
        "is_true_dump": is_dump, "dump_reason": " + ".join(reasons) or f"分时净流{net_flow_pct:+.0f}%",
        "chg_pct": round(chg_pct, 2),
    }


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
                    "id": f"em_{x.get('code') or title[:16]}", "source": "东财7×24",
                    "time_hm": st[5:16] if len(st) >= 16 else st, "time_full": st,
                    "title": title or text[:42], "text": text[:220],
                    "important": int(x.get("titleColor") or 0) >= 2, "codes": codes,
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
                    "id": f"sina_{x.get('id') or title[:16]}", "source": "新浪7×24",
                    "time_hm": st[5:16] if len(st) >= 16 else st, "time_full": st,
                    "title": title, "text": text[:220],
                    "important": ("焦点" in tags) or bool(x.get("top_value")), "codes": [],
                })
    except Exception:
        pass
    return items


def build_news_radar_alerts(raw_items, target_stocks):
    alerts = []
    seen = set()
    for it in raw_items:
        text = str(it.get("text") or "").strip()
        if not text or (NEWS_NOISE_RE.search(text) and not NEWS_STK_SWAN_RE.search(text)):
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


def push_dingtalk(title, md_text):
    if not DINGTALK_WEBHOOK:
        return False
    url = DINGTALK_WEBHOOK
    if DINGTALK_SECRET:
        ts = str(round(time.time() * 1000))
        sign_str = f"{ts}\n{DINGTALK_SECRET}".encode("utf-8")
        sign = urllib.parse.quote_plus(base64.b64encode(hmac.new(DINGTALK_SECRET.encode("utf-8"), sign_str, digestmod=hashlib.sha256).digest()))
        url = f"{url}{'&' if '?' in url else '?'}timestamp={ts}&sign={sign}"
    kw_tail = "\n\n---\n> 守护标识：驾驶舱 · 盯盘 · 监控 · 预警 · 策略 · 股票 · 提醒 · 通知"
    full_md = md_text if ("驾驶舱" in md_text and "盯盘" in md_text) else (md_text + kw_tail)
    safe_title = title if ("盯盘" in title or "驾驶舱" in title) else f"[驾驶舱盯盘] {title}"
    try:
        r = requests.post(url, json={"msgtype": "markdown", "markdown": {"title": safe_title, "text": full_md}}, timeout=8)
        j = r.json() if r.content else {}
        if r.ok and j.get("errcode", 0) == 0:
            return True
        print(f"⚠️ 钉钉推送返回非0状态: {j}", flush=True)
        return False
    except Exception as e:
        print(f"钉钉推送失败: {e}", flush=True)
        return False


PUSHPLUS_TOPIC = os.environ.get("PUSHPLUS_TOPIC", "001").strip()


def push_pushplus(title, md_text):
    if not PUSHPLUS_TOKEN:
        return False
    try:
        payload = {"token": PUSHPLUS_TOKEN, "title": str(title)[:90], "content": md_text, "template": "markdown"}
        if PUSHPLUS_TOPIC:
            payload["topic"] = PUSHPLUS_TOPIC
        r = requests.post(
            "https://www.pushplus.plus/send",
            json=payload,
            timeout=10,
        )
        j = r.json() if r.content else {}
        if r.ok and j.get("code") == 200:
            return True
        print(f"⚠️ 微信PushPlus返回异常: {j}", flush=True)
        return False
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


def detect_holding_track(h_item, pool_item, row_meta):
    """识别持仓归属：SYS3_OVERNIGHT / SYS3_ULTRA / SYS2_F05 / SYS1_QUAD"""
    sid = str(h_item.get("strategy_id") or (pool_item or {}).get("hold_strategy_id") or "").lower()
    if sid == "sys3_overnight":
        return "SYS3_OVERNIGHT"
    if sid == "sys3_ultra":
        return "SYS3_ULTRA"
    if sid == "sys2_v193":
        return "SYS2_F05"
    ep = h_item.get("exit_profile") or (pool_item or {}).get("exit_profile") or {}
    if isinstance(ep, dict):
        cid = str(ep.get("cond_id") or "").upper()
        if cid == "COND_F05_LOCK":
            return "SYS2_F05"
    if not (row_meta or {}).get("sys1_active"):
        if (row_meta or {}).get("sys2_active"):
            return "SYS2_F05"
        if (row_meta or {}).get("sys3_active"):
            return "SYS3_ULTRA"
    return "SYS1_QUAD"


def fetch_em_flow_fast_map(codes):
    """V45.4 极速拉取东财官方实时今日主力净额(f62/f184)与5日主力(f164/f165)，1.5s超时自动降级防卡顿"""
    clean = sorted({str(c or "").strip() for c in (codes or []) if len(str(c or "").strip()) == 6})
    if not clean:
        return {}
    out = {}
    sess = v98.get_session()
    for i in range(0, len(clean), 35):
        chunk = clean[i:i + 35]
        secids = [f"{'1' if c.startswith(('6', '9')) else '0'}.{c}" for c in chunk]
        url = (
            "https://push2.eastmoney.com/api/qt/ulist.np/get"
            "?fltt=2&invt=2&fields=f12,f14,f2,f3,f5,f6,f8,f10,f18,f62,f184,f164,f165"
            f"&secids={','.join(secids)}"
        )
        try:
            r = sess.get(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}, timeout=1.5)
            if not r.ok:
                continue
            diff = ((r.json() or {}).get("data") or {}).get("diff") or []
            for it in diff:
                c = str(it.get("f12") or "").strip()
                if not c:
                    continue
                def _num(v):
                    try:
                        return None if v in (None, "-", "") else float(v)
                    except Exception:
                        return None
                f62 = _num(it.get("f62"))
                f164 = _num(it.get("f164"))
                out[c] = {
                    "flow_wan": round(f62 / 10000.0, 1) if f62 is not None else None,
                    "flow_pct": _num(it.get("f184")),
                    "flow5d_wan": round(f164 / 10000.0, 1) if f164 is not None else None,
                    "flow5d_pct": _num(it.get("f165")),
                    "turn": _num(it.get("f8")),
                    "vr": _num(it.get("f10")),
                }
        except Exception:
            break
    return out


def format_em_flow_inline(code, em_map=None, row_meta=None, wash=None):
    """V45.4 格式化单票东财主力净流 + 明暗盘/分时量价净流同屏摘要"""
    parts = []
    em = (em_map or {}).get(str(code or "").strip())
    if isinstance(em, dict) and em.get("flow_wan") is not None:
        fw = float(em["flow_wan"])
        fp = em.get("flow_pct")
        f5 = em.get("flow5d_wan")
        fw_s = f"{fw / 10000.0:+.2f}亿" if abs(fw) >= 10000.0 else f"{fw:+.0f}万"
        fp_s = f"({fp:+.1f}%)" if fp is not None else ""
        tag = "🔴主力派发" if (fp is not None and fp <= -5.0 and fw <= -800) else ("🔥主力强吸" if fw >= 500 else ("🟢主力流入" if fw > 0 else "🟡小幅分歧"))
        s = f"东财主力 **{fw_s}**{fp_s}[{tag}]"
        if f5 is not None:
            f5_s = f"{f5 / 10000.0:+.2f}亿" if abs(f5) >= 10000.0 else f"{f5:+.0f}万"
            s += f"(5日 `{f5_s}`)"
        parts.append(s)
    elif wash and wash.get("net_flow_pct") is not None:
        parts.append(f"分时量价净流 `{wash['net_flow_pct']:+.0f}%`")
    lw3 = ((row_meta or {}).get("lw_3layer") or {}) if isinstance(row_meta, dict) else {}
    if lw3.get("has_lw") and lw3.get("ap_wan") is not None:
        ap_w = float(lw3.get("ap_wan") or 0.0)
        mp_w = float(lw3.get("mp_wan") or 0.0)
        parts.append(f"暗盘 `{ap_w:+.0f}万` / 明盘 `{mp_w:+.0f}万`")
    return " ｜ ".join(parts) if parts else "盘口量价实时监控中"



_V497_IND_HARD_NEG_RE = re.compile(
    r"集采大幅降价|出口管制|加征关税|全面整顿|监管叫停|限产停工|反倾销裁定|行业严监管|暂停审批"
)


def fetch_tx_ob5_map_v497(codes):
    """V49.7: 批量拉取腾讯实时五档买卖价与挂单手数"""
    out = {}
    uniq = list(dict.fromkeys(str(c).strip()[:6] for c in (codes or []) if str(c).strip()))
    for i in range(0, len(uniq), 40):
        batch = uniq[i:i + 40]
        syms = [v98.code_to_symbol(c) for c in batch]
        url = "http://qt.gtimg.cn/q=" + ",".join(syms)
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=6)
            r.encoding = "gbk"
            for ln in r.text.splitlines():
                if '="' not in ln:
                    continue
                lhs, rhs = ln.split('="', 1)
                parts = rhs.rstrip('"; \r\n').split("~")
                if len(parts) < 38:
                    continue
                c6 = str(parts[2] or "").strip() or lhs.replace("v_", "").strip()[2:]
                bid_pxs = [v98.to_float(parts[idx], 0.0) for idx in (9, 11, 13, 15, 17)]
                bid_vols = [v98.to_float(parts[idx], 0.0) for idx in (10, 12, 14, 16, 18)]
                ask_pxs = [v98.to_float(parts[idx], 0.0) for idx in (19, 21, 23, 25, 27)]
                ask_vols = [v98.to_float(parts[idx], 0.0) for idx in (20, 22, 24, 26, 28)]
                out[c6] = {
                    "price": v98.to_float(parts[3], 0.0),
                    "prev_close": v98.to_float(parts[4], 0.0),
                    "open": v98.to_float(parts[5], 0.0),
                    "high": v98.to_float(parts[33], 0.0),
                    "low": v98.to_float(parts[34], 0.0),
                    "amt_wan": v98.to_float(parts[37], 0.0),
                    "hsl": v98.to_float(parts[38], 0.0) if len(parts) > 38 else 0.0,
                    "bid1_px": bid_pxs[0], "bid2_px": bid_pxs[1], "bid3_px": bid_pxs[2],
                    "ask1_px": ask_pxs[0], "ask2_px": ask_pxs[1],
                    "bid1_vol": bid_vols[0], "bid2_vol": bid_vols[1], "bid3_vol": bid_vols[2],
                    "ask1_vol": ask_vols[0], "ask2_vol": ask_vols[1],
                }
        except Exception:
            pass
    return out


def format_ob5_ladder_v497(ob, side="buy", target_px=0.0):
    """V49.7: 五档买卖阶梯价与防误成交护栏"""
    if not isinstance(ob, dict) or not ob:
        return "五档读取中"
    b1, b2, b3 = float(ob.get("bid1_px") or 0), float(ob.get("bid2_px") or 0), float(ob.get("bid3_px") or 0)
    a1, a2 = float(ob.get("ask1_px") or 0), float(ob.get("ask2_px") or 0)
    b123 = int(float(ob.get("bid1_vol") or 0) + float(ob.get("bid2_vol") or 0) + float(ob.get("bid3_vol") or 0))
    a12 = int(float(ob.get("ask1_vol") or 0) + float(ob.get("ask2_vol") or 0))
    px = float(ob.get("price") or 0)
    if side == "sell":
        norm_px = b1 if b1 > 0 else px
        fast_px = b3 if b3 > 0 else (b2 if b2 > 0 else norm_px)
        return f"买一止盈 **{norm_px:.2f}** ｜ 买二/三防核秒出 **{fast_px:.2f}** (买1~3厚{b123}手)"
    q_px = b1 if b1 > 0 else px
    fast_px = a2 if (a1 > 0 and a2 > 0 and (a2 - a1) / a1 * 100.0 <= 0.30) else (a1 if a1 > 0 else px)
    txt = f"买一排队(零滑) **{q_px:.2f}** ｜ 卖一/二极速 **{fast_px:.2f}** (卖1~2共{a12}手·滑≤0.3%)"
    if target_px > 0 and a1 > 0 and target_px > a1 + 0.005:
        txt += f" ｜ ⚠️高于现卖一{a1:.2f}勿挂普通限价单，请用条件单或等触价"
    return txt


def fetch_lhb_mines_v497():
    """V49.7: 拉取最近1日东财龙虎榜主榜净卖<0 / 机构净卖<-2000万排雷表"""
    mines = {}
    hdrs = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
    try:
        r = requests.get(
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?sortColumns=TRADE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=120&pageNumber=1"
            "&reportName=RPT_DAILYBILLBOARD_DETAILSNEW"
            "&columns=SECURITY_CODE,TRADE_DATE,BILLBOARD_NET_AMT",
            headers=hdrs, timeout=4,
        )
        if r.status_code == 200:
            rows = (((r.json() or {}).get("result") or {}).get("data") or [])
            ldt = str(rows[0].get("TRADE_DATE", ""))[:10] if rows else ""
            for x in rows:
                if ldt and str(x.get("TRADE_DATE", ""))[:10] != ldt:
                    continue
                c = str(x.get("SECURITY_CODE") or "").strip()[:6]
                nw = v98.to_float(x.get("BILLBOARD_NET_AMT"), 0.0) / 10000.0
                if c and nw < 0:
                    mines[c] = f"⚠️龙虎榜净卖({nw:+.0f}万)"
    except Exception:
        pass
    try:
        r2 = requests.get(
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?sortColumns=TRADE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=120&pageNumber=1"
            "&reportName=RPT_ORGANIZATION_TRADE_DETAILS"
            "&columns=SECURITY_CODE,TRADE_DATE,NET_BUY_AMT",
            headers=hdrs, timeout=4,
        )
        if r2.status_code == 200:
            rows2 = (((r2.json() or {}).get("result") or {}).get("data") or [])
            ldt2 = str(rows2[0].get("TRADE_DATE", ""))[:10] if rows2 else ""
            osum = {}
            for x in rows2:
                if ldt2 and str(x.get("TRADE_DATE", ""))[:10] != ldt2:
                    continue
                c = str(x.get("SECURITY_CODE") or "").strip()[:6]
                if c:
                    osum[c] = osum.get(c, 0.0) + v98.to_float(x.get("NET_BUY_AMT"), 0.0) / 10000.0
            for c, onet in osum.items():
                if onet < -2000.0:
                    mines[c] = f"⚠️龙虎榜机构净卖({onet:+.0f}万)"
    except Exception:
        pass
    return mines


def check_ind_tier1_neg_v497(ind_str, raw_news):
    """V49.7: 检查7x24电报是否命中所属行业一级重磅利空"""
    ind_c = re.sub(r"\(.*?\)|（.*?）", "", str(ind_str or "")).strip()
    if len(ind_c) < 2 or not raw_news:
        return None
    for it in raw_news:
        txt = f"{it.get('title', '')} {it.get('text', '')}"
        if ind_c in txt and _V497_IND_HARD_NEG_RE.search(txt):
            return {"ind": ind_c, "title": str(it.get("title") or txt)[:48]}
    return None


def evaluate_holding_v262(h_item, pool_item, row_meta, qt, wash, news_swan, hold_days, now_hm, lw_hist, trade_date, em_map=None, native_flow=None, ob5=None, raw_news=None):
    """V48.0 × V49.0 全栈唯一真源持仓机械风控：对齐 strategy_rules.json -> SW3_MA5_H35 / SW2_MA5_H35 + 四源暗盘破均线出逃 + 硬黑天鹅避险！"""
    cost = v98.to_float(h_item.get("hold_cost"), 0.0)
    if cost <= 0 or not qt or qt.get("close", 0) <= 0:
        return None
    code = str(h_item.get("code") or (pool_item or {}).get("code") or (row_meta or {}).get("code") or "").strip()
    price = float(qt["close"])
    high_p = float(qt.get("high") or price)
    open_p = float(qt.get("open") or price)
    prev_c = float(qt.get("prev_close") or price)
    chg = (price - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0
    zt_p = float(qt.get("zt_price") or 0.0)
    is_zt = (zt_p > 0 and price >= zt_p - 1e-4 and abs(price - high_p) < 1e-4) or chg >= 9.75

    peak = max(v98.to_float(h_item.get("hold_peak"), cost), cost, price, high_p if hold_days >= 1 else price)
    h_item["hold_peak"] = round(peak, 3)
    pnl = (price - cost) / cost * 100.0
    peak_pnl = (peak - cost) / cost * 100.0
    half_sold = v98.to_float(h_item.get("hold_half_sell_px"), 0.0) > 0
    flow_line = format_em_flow_inline(code, em_map, row_meta=row_meta, wash=wash)

    sell_ladder_str = format_ob5_ladder_v497(ob5, side="sell") if ob5 else ""
    sell_tail = f"\n- **卖单阶梯**：{sell_ladder_str}" if sell_ladder_str else ""

    if news_swan and (not is_zt):
        return {
            "code": "HOLD_NEWS_SWAN", "prio": 100, "pnl": pnl,
            "headline": "🦢 持仓突发黑天鹅/抽血利空 · 立刻避险",
            "body": f"命中硬排雷预警【{news_swan.get('kw', '利空')}】：{news_swan.get('title', '')}。现价 {price:.2f}（盈亏 {pnl:+.1f}%）｜ {flow_line}，优先趁反抽离场避险！{sell_tail}",
        }
    ind_str_h = str((row_meta or {}).get("real_industry") or (row_meta or {}).get("hy_name") or (pool_item or {}).get("ind") or "")
    ind_neg_hit = check_ind_tier1_neg_v497(ind_str_h, raw_news)
    if ind_neg_hit and (not is_zt):
        return {
            "code": "HOLD_IND_TIER1_NEG", "prio": 99, "pnl": pnl,
            "headline": f"🚨 持仓所属行业【{ind_neg_hit['ind']}】突发一级利空 · 立即防核",
            "body": f"7×24电报突发行业重磅利空：{ind_neg_hit['title']}。现价 **{price:.2f}**（盈亏 {pnl:+.1f}%）｜ {flow_line}{sell_tail}",
        }

    fl_meta = ((row_meta or {}).get("four_lines") or {}) if isinstance(row_meta, dict) else {}
    pri_line = str(fl_meta.get("primary") or "")
    ep_obj = h_item.get("exit_profile") if isinstance(h_item.get("exit_profile"), dict) else {}
    _rule_id = str(ep_obj.get("rule_id") or ep_obj.get("exit_code") or h_item.get("exit_code") or fl_meta.get("exit_code") or "SW3_MA5_H35")
    if "FAST_T1" in _rule_id:
        exit_code = "FAST_T1"
    elif "SW2" in _rule_id:
        exit_code = "SW2_MA5_H35"
    else:
        exit_code = "SW3_MA5_H35"
    sw_tag = "FAST_T1次日快刀" if exit_code == "FAST_T1" else ("SW2两日替补" if exit_code == "SW2_MA5_H35" else "SW3三剑主仓")
    _p3_tag_hm = "💎P3轻套四核" if bool(fl_meta.get("is_p4_elite_ov10")) else "⚡P3三核起势"
    line_cn = {"P2_GAP_K3": "👑P2跳空", "P4_QUAD_K3": _p3_tag_hm, "P1_ZT_LOW": "🥈P1首板"}.get(pri_line, f"🛡️{sw_tag}")

    if is_zt:
        return {
            "code": "SW3_ZT_DRAGON_LOCK", "prio": 92, "pnl": pnl,
            "headline": f"🐉 [{line_cn}] 封死涨停({pnl:+.1f}%) · 锁仓骑龙豁免止盈！",
            "body": f"现价 **{price:.2f}**({chg:+.2f}%) 已封死涨停（成本 {cost:.2f}，浮盈 **{pnl:+.1f}%**）｜ {flow_line} ｜ 安心锁仓骑龙，断板放量再走！",
        }

    # T+0 当日买入仓位虽不可卖出，但若遭遇破均线暗盘重度出逃或重大走坏仍提供风险预警；机械砍仓仅在 T>=1 可卖仓位触发
    vwap_px = float((wash or {}).get("last_avg") or (native_flow or {}).get("vwap") or 0.0)
    mp_w = float((native_flow or {}).get("mp_wan") if isinstance(native_flow, dict) and native_flow.get("mp_wan") is not None else (parse_lw_to_wan((row_meta or {}).get("lw_mingpan")) or 0.0))
    ap_w = float((native_flow or {}).get("ap_wan") if isinstance(native_flow, dict) and native_flow.get("ap_wan") is not None else (parse_lw_to_wan((row_meta or {}).get("lw_anpan")) or 0.0))
    amt_w = float((native_flow or {}).get("amt_wan") or qt.get("amount_wan") or 0.0)
    lw3_obj = ((row_meta or {}).get("lw_3layer") or {}) if isinstance(row_meta, dict) else {}
    lw_tier = str(lw3_obj.get("tier") or "")

    if int(hold_days or 0) <= 0:
        if vwap_px > 0 and price < vwap_px * 0.996 and ((mp_w > 150.0 and ap_w <= -200.0) or lw_tier == "red"):
            return {
                "code": "HOLD_T0_DARK_FLOW_WARN", "prio": 91, "pnl": pnl,
                "headline": f"🟠 [{line_cn}·T0观察] 跌破均价且暗盘流出({pnl:+.1f}%) · 明日早盘严盯风控",
                "body": f"当日新仓现价 **{price:.2f}** 压在均价 {vwap_px:.2f} 下方（明盘 {mp_w:+.0f}万 / 暗盘 {ap_w:+.0f}万）｜ {flow_line} ｜ 今日严禁补仓摊平，明早严守低开破位纪律！",
            }
        return None

    fl_cfg = v98.STRATEGY_RULES.get("four_lines") or {}
    exits_map = fl_cfg.get("exits") or {}
    ex_cfg = exits_map.get(exit_code) or exits_map.get("SW3_MA5_H35") or {}
    ht_cfg = ((v98.STRATEGY_RULES.get("v454_dynamic_push_engine") or {}).get("hold_tiered_push")) or {}
    split_half_pct = float(ex_cfg.get("split_half_pct", 3.5))
    mech_full_tp_pct = float(ex_cfg.get("mech_full_tp_pct", ht_cfg.get("mech_full_tp_pct", 7.0)))
    early_low_open_pct = float(ex_cfg.get("early_low_open_pct", ht_cfg.get("early_low_open_pct", -3.0)))
    early_break_open_pct = float(ex_cfg.get("early_break_open_pct", ht_cfg.get("early_break_open_pct", -0.5)))
    warn_loss_pct = float(ht_cfg.get("warn_loss_pct", -2.3))
    close_stop_pct = float(ex_cfg.get("close_stop_pct", -3.0))
    hard_nuke_pct = float(ex_cfg.get("hard_nuke_pct", -6.5))
    max_hold_days = int(ex_cfg.get("max_hold_days", 2 if exit_code == "SW2_MA5_H35" else 3))
    be_px_pct = float((v98.get_pool_rule("S1A") or {}).get("be_px_pct", 0.3))

    hard_stop_px = round(cost * v98._pct_to_ratio(close_stop_pct), 2)
    nuke_stop_px = round(cost * v98._pct_to_ratio(hard_nuke_pct), 2)
    split_px = round(cost * v98._pct_to_ratio(split_half_pct), 2)
    be_px = round(cost * v98._pct_to_ratio(be_px_pct), 2)
    mech_tp_px = round(cost * v98._pct_to_ratio(mech_full_tp_pct), 2)

    is_tail_confirm = bool(now_hm >= 14 * 60 + 48)
    if pnl <= hard_nuke_pct:
        return {
            "code": "SW3_NUKE_STOP_SSOT", "prio": 99, "pnl": pnl,
            "headline": f"🚨 [{line_cn}] 触及{hard_nuke_pct:.1f}%盘中防核线({pnl:+.1f}%) · 立刻止损",
            "body": f"现价 **{price:.2f}** 已跌破盘中极端防核线 {nuke_stop_px:.2f}（成本 {cost:.2f}）｜ {flow_line} ｜ 无条件立刻清仓避险！{sell_tail}",
        }
    open_pnl = (open_p - cost) / cost * 100.0 if (cost > 0 and open_p > 0) else 0.0
    vs_open_pct = (price - open_p) / open_p * 100.0 if open_p > 0 else 0.0
    if (not half_sold) and open_p > 0 and open_pnl <= early_low_open_pct and vs_open_pct <= early_break_open_pct:
        return {
            "code": "SW3_EARLY_LOW_OPEN_BREAK", "prio": 98, "pnl": pnl,
            "headline": f"⚡ [{line_cn}] 低开破开盘价提前砍仓(开{open_pnl:+.1f}%/现{pnl:+.1f}%) · 控回撤止损",
            "body": f"今开 {open_p:.2f}({open_pnl:+.1f}%≤{early_low_open_pct:.1f}%) 且盘中跌破开盘价至 **{price:.2f}**({vs_open_pct:+.2f}%≤{early_break_open_pct:.1f}%) ｜ {flow_line} ｜ 触发弱反抽真走坏提前止损，绝不死扛等尾盘！{sell_tail}",
        }
    if is_tail_confirm and (not half_sold) and pnl <= close_stop_pct:
        return {
            "code": "SW3_CLOSE_STOP_SSOT", "prio": 99, "pnl": pnl,
            "headline": f"🔴 [{line_cn}] 14:50尾盘确认破{close_stop_pct:.1f}%收盘止损({pnl:+.1f}%) · 果断清仓腾槽",
            "body": f"现价 **{price:.2f}** 尾盘仍收在纪律止损线 {hard_stop_px:.2f} 下方（成本 {cost:.2f}）｜ {flow_line} ｜ 收盘前果断砍仓腾槽！{sell_tail}",
        }

    if (half_sold or peak_pnl >= split_half_pct) and pnl <= be_px_pct:
        return {
            "code": "SW3_BE_STOP_SSOT", "prio": 94, "pnl": pnl,
            "headline": f"🛡️ [{line_cn}] 冲+{split_half_pct:.1f}%后回踩保本线({be_px:.2f}) · 清仓锁利",
            "body": f"曾最高浮盈 +{peak_pnl:.1f}%，现回落触及 +{be_px_pct:.1f}% 保本垫 **{be_px:.2f}**（当前 {pnl:+.1f}%）｜ {flow_line} ｜ 绝不让盈利单变亏损！{sell_tail}",
        }

    # V49.7: 4大6年实证S/A逃顶红标（竞价诱多74.5% / 炸板防埋67.2% / 高位砸盘62.3% / 冲高>=3%放量破均）
    open_vs_prev = ((open_p - prev_c) / prev_c * 100.0) if prev_c > 0 and open_p > 0 else 0.0
    high_vs_prev = ((high_p - prev_c) / prev_c * 100.0) if prev_c > 0 and high_p > 0 else 0.0
    g60_h = v98.to_float((row_meta or {}).get("gain60") or ((row_meta or {}).get("deep_audit") or {}).get("gain60"), 0.0)
    if (9 * 60 + 30 <= now_hm <= 9 * 60 + 45) and open_vs_prev >= 2.5 and vwap_px > 0 and price < vwap_px * 0.996 and price < open_p * 0.988:
        return {
            "code": "ESCAPE_AUCTION_TRAP", "prio": 97, "pnl": pnl,
            "headline": f"🚨 [{line_cn}] 竞价诱多逃顶红标(避坑74.5% · {pnl:+.1f}%) · 反抽速撤",
            "body": f"高开 +{open_vs_prev:.1f}% 后迅速砸破开盘价与分时均价({vwap_px:.2f})，现价 **{price:.2f}** ｜ {flow_line}{sell_tail}",
        }
    if zt_p > 0 and high_p >= zt_p - 0.015 and ((high_p - price) / high_p * 100.0) >= 2.0 and (vwap_px <= 0 or price < vwap_px * 0.998 or ap_w < -50.0):
        return {
            "code": "ESCAPE_ZHA_BAN", "prio": 97, "pnl": pnl,
            "headline": f"🚨 [{line_cn}] 炸板防埋逃顶红标(避坑67.2% · {pnl:+.1f}%) · 立即撤离",
            "body": f"触及涨停 {zt_p:.2f} 后炸板回落至 **{price:.2f}**（回撤 {(high_p - price)/high_p*100:.1f}%）｜ {flow_line}{sell_tail}",
        }
    if g60_h >= 35.0 and vwap_px > 0 and price < vwap_px * 0.992 and ap_w <= -120.0:
        return {
            "code": "ESCAPE_HIGH_DUMP", "prio": 96, "pnl": pnl,
            "headline": f"🚨 [{line_cn}] 高位砸盘逃顶红标(避坑62.3% · {pnl:+.1f}%) · 严防大面",
            "body": f"60日高涨幅({g60_h:.0f}%)下破分时均价({vwap_px:.2f})且暗盘派发({ap_w:+.0f}万)，现价 **{price:.2f}** ｜ {flow_line}{sell_tail}",
        }

    if exit_code == "FAST_T1":
        if pnl >= 4.0:
            return {
                "code": "FAST_T1_FULL_TP_4", "prio": 94, "pnl": pnl,
                "headline": f"💰 [{line_cn}] FAST_T1达+4%机械全清({pnl:+.1f}%) · 立即落袋！",
                "body": f"现价 **{price:.2f}** 已达 FAST_T1 次日快刀 +4% 目标（成本 {cost:.2f}）｜ {flow_line} ｜ 立刻全清落袋腾槽！{sell_tail}",
            }
        if (9 * 60 + 25 <= now_hm <= 9 * 60 + 35) and pnl >= 2.0:
            return {
                "code": "FAST_T1_AUC_TP_2", "prio": 93, "pnl": pnl,
                "headline": f"⚡ [{line_cn}] FAST_T1竞价达+2%快跑({pnl:+.1f}%) · 立即止盈！",
                "body": f"竞价/早盘窗口现价 **{price:.2f}** 已达 FAST_T1 +2% 快跑目标（成本 {cost:.2f}）｜ {flow_line} ｜ 直接落袋不拖泥带水！{sell_tail}",
            }
        if now_hm >= 14 * 60 + 45:
            return {
                "code": "FAST_T1_TAIL_CLOSE", "prio": 90, "pnl": pnl,
                "headline": f"⏰ [{line_cn}] FAST_T1次日尾盘清仓腾槽({pnl:+.1f}%)",
                "body": f"FAST_T1 持仓已到次日尾盘且未封涨停（现价 **{price:.2f}**）｜ {flow_line} ｜ 14:55 前清仓腾槽！{sell_tail}",
            }
        return None

    if pnl >= mech_full_tp_pct:
        return {
            "code": "SW3_MECH_FULL_TP_7", "prio": 93, "pnl": pnl,
            "headline": f"💰 [{line_cn}] 触及+{mech_full_tp_pct:.1f}%机械全清落袋线({pnl:+.1f}%) · 立即全仓落袋！",
            "body": f"现价 **{price:.2f}** 已触及机械全清线 {mech_tp_px:.2f}（浮盈 **{pnl:+.1f}%**，未封死涨停）｜ {flow_line} ｜ 按 {exit_code} 铁律立即全仓挂单落袋防坐电梯（封死涨停自动豁免锁仓）！{sell_tail}",
        }

    if (not half_sold) and pnl >= split_half_pct:
        return {
            "code": "SW3_SPLIT_HALF_SSOT", "prio": 91, "pnl": pnl,
            "headline": f"🎯 [{line_cn}] 触及+{split_half_pct:.1f}%卖半锁利线(+{pnl:.1f}%) · 卖半抬保本",
            "body": f"现价 **{price:.2f}** 已达卖半线 {split_px:.2f} ｜ {flow_line} ｜ 立刻卖出一半锁定利润，余半防守线上移至保本价 **{be_px:.2f}**(+{be_px_pct:.1f}%)顺5日线骑龙（冲 {mech_tp_px:.2f}/+{mech_full_tp_pct:.1f}% 机械全清落袋）！{sell_tail}",
        }

    ma5_px = v98.to_float((row_meta or {}).get("ma5") or (pool_item or {}).get("ma5"), 0.0)
    if ma5_px > 0 and price < ma5_px * 0.998 and now_hm >= 14 * 60 + 48:
        return {
            "code": "SW3_BREAK_MA5_TAIL", "prio": 91, "pnl": pnl,
            "headline": f"📉 [{line_cn}] 尾盘跌破5日均线({ma5_px:.2f}) · 按{sw_tag}纪律离场({pnl:+.1f}%)",
            "body": f"现价 **{price:.2f}** 尾盘有效跌破5日均线 {ma5_px:.2f} ｜ {flow_line} ｜ 趋势支撑走弱，尾盘兑现离场腾槽！{sell_tail}",
        }

    if hold_days >= max_hold_days and now_hm >= 14 * 60 + 40:
        return {
            "code": "SW3_MAX_DAYS_CLOSE", "prio": 88, "pnl": pnl,
            "headline": f"⏰ [{line_cn}] 满第{hold_days}/{max_hold_days}日快周转期 · 尾盘清仓腾槽({pnl:+.1f}%)",
            "body": f"已满 {exit_code} {max_hold_days} 日快周转周期且未封涨停（现价 **{price:.2f}**）｜ {flow_line} ｜ 14:55 前清仓腾出黄金槽位迎接新首选股！",
        }
    return None


def _is_pure_mainboard_non_st(code: str, name: str = "") -> bool:
    c = str(code or "").strip()
    if len(c) != 6 or not c.startswith(MAINBOARD_PREFIXES):
        return False
    nm = str(name or "").upper()
    if "ST" in nm or "退" in nm:
        return False
    return True


def _fetch_em_mainboard_hunter_seeds() -> dict:
    """拉取全市场沪深主板非ST盘中异动种子（5分钟涨速榜 + 主力净流入榜 + 活跃涨幅榜），超时优雅降级"""
    seeds = {}
    sess = v98.get_session()
    hdrs = {"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"}
    queries = [
        ("f22", 40),  # 5分钟涨速 Top40
        ("f62", 40),  # 今日主力净额 Top40
        ("f3", 40),   # 今日涨幅活跃 Top40
    ]
    for fid, pz in queries:
        try:
            resp = sess.get(
                "https://push2.eastmoney.com/api/qt/clist/get",
                params={
                    "pn": 1, "pz": pz, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                    "fid": fid, "fs": "m:0+t:6,m:0+t:13,m:1+t:2",
                    "fields": "f12,f14,f2,f3,f5,f6,f8,f10,f15,f16,f17,f18,f22,f62,f78,f184",
                },
                headers=hdrs,
                timeout=1.8,
            ).json()
            for it in (((resp.get("data") or {}).get("diff")) or []):
                if not isinstance(it, dict):
                    continue
                c = str(it.get("f12") or "").strip()
                nm = str(it.get("f14") or "").strip()
                if not _is_pure_mainboard_non_st(c, nm):
                    continue
                seeds[c] = {
                    "code": c,
                    "name": nm,
                    "speed5": v98.to_float(it.get("f22"), 0.0),
                    "vr": v98.to_float(it.get("f10"), 1.0),
                    "turn": v98.to_float(it.get("f8"), 0.0),
                    "main_wan": v98.to_float(it.get("f62"), 0.0) / 10000.0,
                    "mid_wan": v98.to_float(it.get("f78"), 0.0) / 10000.0,
                    "flow_pct": v98.to_float(it.get("f184"), 0.0),
                }
        except Exception:
            continue
    return seeds


def _eval_intraday_multi_resonance_v498(code: str, ob: dict, arr: list, nf: dict):
    """
    V49.8 全天「🔥多词共振起爆」云端分时验真（09:35~14:45，直读腾讯1m分时 + 新浪/原生资金，零东财依赖）：
      - 异类关键词共振 >= 2 类（结构类 / 均线类 / 资金类），3类标 👑强共振
      - 红蓝双线齐升：主动校准流 > +300万 & 账面/新浪 >= 0 & 15m增量 > 0 & 外盘 >= 52%
      - 均价与空间状态闸：现价 >= VWAP & -1.5% <= chg <= +5.0% & 距3.8%首压 >= 3.8% & g60 < 45%
    """
    px = float(ob.get("price") or 0.0)
    prev_c = float(arr[0] or ob.get("prev_close") or 0.0)
    ma5 = float(arr[1] or 0.0)
    res_px = float(arr[4] or 0.0)
    ov05 = float(arr[5] or 99.0)
    g60 = float(arr[8] or 99.0)
    if px <= 0 or prev_c <= 0 or g60 >= 45.0:
        return None
    chg = (px - prev_c) / prev_c * 100.0
    if not (-1.5 <= chg <= 5.0):
        return None
    if res_px > 0 and ((res_px - px) / px * 100.0) < 3.8:
        return None
    ap_w = float((nf or {}).get("ap_wan") or 0.0)
    mp_w = float((nf or {}).get("mp_wan") or 0.0)
    outer_r = float((nf or {}).get("outer_ratio") or 0.0)
    vwap = float((nf or {}).get("vwap") or 0.0)
    if ap_w <= 300.0 or mp_w < 0.0 or outer_r < 52.0 or vwap <= 0 or px < vwap * 0.999:
        return None

    bars = fetch_intraday_bars(code)
    if not bars or len(bars) < 20:
        return None
    pxs = [float(b.get("p") or 0.0) for b in bars]
    vws = [float(b.get("v") or b.get("p") or 0.0) for b in bars]
    vols = [float(b.get("vol") or 0.0) for b in bars]
    n = len(pxs)
    # 15m 动量验真（近15分钟价涨量稳）
    p15 = pxs[max(0, n - 16)]
    if p15 <= 0 or pxs[-1] < p15 * 0.998:
        return None

    cats = {}
    # 1) 结构类：窄箱蓄势/横盘突破(振<=2.0%) 或 W双底结构
    if n >= 26:
        b_hi = max(pxs[n - 24 : n - 1])
        b_lo = min(pxs[n - 24 : n - 1])
        amp = ((b_hi - b_lo) / b_lo * 100.0) if b_lo > 0 else 99.0
        above_vw = sum(1 for k in range(n - 24, n - 1) if pxs[k] >= vws[k] * 0.998)
        if amp <= 2.0 and above_vw >= 17:
            cats["结构"] = "横盘突破" if pxs[-1] > b_hi * 1.001 else f"窄箱蓄势(振{amp:.1f}%)"
    if "结构" not in cats and n >= 35:
        mid = n // 2
        i1 = min(range(4, mid), key=lambda k: pxs[k])
        i_nk = max(range(i1 + 2, min(n - 5, i1 + 30)), key=lambda k: pxs[k])
        i2 = min(range(i_nk + 2, n - 1), key=lambda k: pxs[k])
        l1, h_nk, l2 = pxs[i1], pxs[i_nk], pxs[i2]
        if l1 > 0 and l1 * 0.992 <= l2 <= l1 * 1.012 and ((h_nk - l1) / l1 * 100.0) >= 1.1:
            cats["结构"] = "W双底缩量吸" if vols[i2] <= vols[i1] * 1.05 else "W双底吸"

    # 2) 均线类：回踩5日线（从上方回踩企稳）或 突破5日线（从下方放量上穿）
    if ma5 > 0 and abs(px - ma5) / ma5 <= 0.012 and px >= ma5 * 0.996:
        prev_seg = pxs[max(0, n - 20) : max(1, n - 3)]
        if prev_seg:
            if max(prev_seg) > ma5 * 1.008 and min(pxs[max(0, n - 10) :]) <= ma5 * 1.006:
                cats["均线"] = "回踩5日线"
            elif min(prev_seg) < ma5 * 0.994 and px >= ma5 * 1.001:
                cats["均线"] = "突破5日线"

    # 3) 资金类：暗吸上车（站稳均价 + 红蓝双线齐升）或 轻套急拉
    if ap_w > 300.0 and mp_w >= 0.0 and px >= vwap:
        cats["资金"] = "轻套急拉" if (ov05 <= 12.0 and chg >= 3.5) else "暗吸上车"

    if len(cats) < 2:
        return None
    dist_res = ((res_px - px) / px * 100.0) if res_px > 0 else 9.9
    return {
        "cat_cnt": len(cats),
        "tags": list(cats.values()),
        "ap_w": ap_w,
        "mp_w": mp_w,
        "outer_r": outer_r,
        "vwap": vwap,
        "dist_res": dist_res,
        "g60": g60,
    }


def scan_intraday_mainboard_hunters_v49(
    now_hm: int,
    trade_date: str,
    holdings: dict,
    raw_news: list,
    swan_by_code: dict,
    g3_gate: dict,
    hunter_pushed: dict,
    rows_by_code: dict = None,
    qt_map: dict = None,
    lhb_mines: dict = None,
    market_breadth: dict = None,
) -> list:
    """
    V49.9 云端锁屏全天候微信买点守护（彻底脱离东财push2熔断，精简高确定性通道）：
      ⓪ [09:31~10:30] 🔥P1纯首板高开上攻+1.5%确认买（温热/强市+周一~四+低位g60<15%+近套<=15%+稳站均价，砸回0%永久拉黑）
      ① [09:35~14:45] 👑独立猎手·低位纯首板强回封（6年OOS胜71.8%/PF2.79 · SW3）
      ② [09:35~14:45] ✅独立猎手·首板回踩5日线（低位昨纯首板+SCR>=14+近套<=15% 踩MA5企稳 · SW3）
      ③ [09:35~14:45] 🔥全天多词共振起爆（异类关键词>=2类 + 红蓝双线齐升 + 空间>=3.8% · 单日上限3只）
      ④ [14:45~14:56] 🟢P2跳空强势·尾盘缩量(<=0.95x昨额)走低(-4%~0%)稳守MA10黄金窗（6年大面仅3.0%）
    """
    if not bool(g3_gate.get("allow_open", True)):
        return []
    v51 = v98.get_v51_combat_ssot() if hasattr(v98, "get_v51_combat_ssot") else {}
    def _hm_to_m(hm_s, fallback_m):
        try:
            hh, mm = str(hm_s).split(":")
            return int(hh) * 60 + int(mm)
        except Exception:
            return fallback_m
    in_p1_relay_win = (_hm_to_m(v51.get("p1_relay_start_hm", "09:35"), 9 * 60 + 35) <= now_hm <= _hm_to_m(v51.get("p1_relay_end_hm", "10:15"), 10 * 60 + 15))
    in_allday_combat = (9 * 60 + 35 <= now_hm <= 11 * 60 + 30) or (13 * 60 <= now_hm <= 14 * 60 + 45)
    in_p2_tail = (_hm_to_m(v51.get("p2_tail_start_hm", "14:45"), 14 * 60 + 45) <= now_hm <= _hm_to_m(v51.get("p2_tail_end_hm", "14:56"), 14 * 60 + 56))
    if not (in_p1_relay_win or in_allday_combat or in_p2_tail):
        return []
    if len(hunter_pushed) >= 6:
        return []

    rows_by_code = rows_by_code or {}
    qt_map = qt_map or {}
    lhb_mines = lhb_mines if isinstance(lhb_mines, dict) else fetch_lhb_mines_v497()
    anchor_obj = load_json(DAILY_ANCHOR_FILE, {})
    anchor_map = anchor_obj.get("map") if isinstance(anchor_obj, dict) else {}
    out_msgs = []

    def _is_blocked(c, nm, ind_s):
        if c in holdings or c in hunter_pushed:
            return True
        if c in swan_by_code or c in lhb_mines:
            return True
        if check_ind_tier1_neg_v497(ind_s, raw_news):
            return True
        return False

    # 1) 零东财push2依赖：直读 docs/daily_anchor_lite.json 0ms 筛低位轻套活跃主板种子，走100%畅通腾讯qt并发批量拉五档！
    pool_codes = [c for c in rows_by_code.keys() if _is_pure_mainboard_non_st(c)]
    hunter_cands = []
    if in_allday_combat and isinstance(anchor_map, dict):
        bk = []
        for ac, arr in anchor_map.items():
            if ac in holdings or ac in hunter_pushed or not _is_pure_mainboard_non_st(ac):
                continue
            if isinstance(arr, list) and len(arr) >= 9:
                g60_a = float(arr[8] or 99.0)
                ov05_a = float(arr[5] or 99.0)
                amt20_a = float(arr[7] or 0.0)
                if g60_a < 45.0 and ov05_a <= 20.0 and amt20_a >= 6000.0:
                    bk.append((amt20_a, ac))
        bk.sort(reverse=True)
        hunter_cands = [bc for _, bc in bk[:240]]

    all_ob_codes = list(dict.fromkeys(pool_codes + hunter_cands))
    ob5_map = fetch_tx_ob5_map_v497(all_ob_codes)

    # -------------------------------------------------------------------------
    # 通道 ⓪：[09:35~10:15] 🔥P1纯首板高开上攻+1.5%确认买（V51.2 参数直读 v51_unified_combat_ssot）
    # -------------------------------------------------------------------------
    if in_p1_relay_win:
        _relay_wds = set(int(w) for w in (v51.get("p1_relay_weekdays") or [1, 2, 3, 4]))
        try:
            _td_dt = datetime.datetime.strptime(trade_date[:10], "%Y-%m-%d")
            _is_mon_thu = ((_td_dt.weekday() + 1) in _relay_wds)
        except Exception:
            _is_mon_thu = (((now_bj_dt().weekday() + 1) in _relay_wds) if "now_bj_dt" in globals() else True)
        mb_d = market_breadth if isinstance(market_breadth, dict) else {}
        _zt_c = int(mb_d.get("zt_cnt") or mb_d.get("limit_up_cnt") or 0)
        _dt_c = int(mb_d.get("dt_cnt") or mb_d.get("limit_down_cnt") or 0)
        _warm_zt_min = int(v51.get("p1_warm_zt_min", 45))
        _warm_dt_max = int(v51.get("p1_warm_dt_max", 15))
        _low_g60_max = float(v51.get("pos_tier_low_max_g60", 15.0))
        _ov_light_max = float(v51.get("ov05_light_max", 15.0))
        _ho_min = float(v51.get("p1_high_open_min_pct", 1.0))
        _ho_max = float(v51.get("p1_high_open_max_pct", 5.5))
        _cf_mult = float(v51.get("p1_confirm_mult", 1.015))
        _cf_max_chg = float(v51.get("p1_confirm_max_chg_pct", 6.2))
        _ho_outer_min = float(v51.get("high_open_outer_min", 52.0))
        _ho_hsl_max = float(v51.get("high_open_hsl_max", 10.0))
        if _is_mon_thu and _zt_c >= _warm_zt_min and _dt_c < _warm_dt_max:
            for c in pool_codes:
                rm = rows_by_code.get(c) or {}
                fl = rm.get("four_lines") or {}
                if str(fl.get("primary") or "") != "P1_ZT_LOW":
                    continue
                if fl.get("promoted_2b") or int(fl.get("board_cnt") or rm.get("board_cnt") or 0) >= 2:
                    continue
                ex_d = str(rm.get("exec_date") or "")[:10]
                if ex_d and ex_d > trade_date:
                    continue
                nm = str(rm.get("name") or c)
                ind_s = str(rm.get("real_industry") or rm.get("hy_name") or "")
                if _is_blocked(c, nm, ind_s):
                    continue
                anc = anchor_map.get(c)
                g60_p1 = v98.to_float(rm.get("gain60"), float(anc[8]) if isinstance(anc, list) and len(anc) > 8 else 99.0)
                ov05_p1 = v98.to_float((rm.get("deep_audit") or {}).get("ov_0_5_pct"), float(anc[5]) if isinstance(anc, list) and len(anc) > 5 else 99.0)
                if g60_p1 >= _low_g60_max or ov05_p1 > _ov_light_max:
                    continue
                ob = ob5_map.get(c)
                if not ob or ob["price"] <= 0 or ob["prev_close"] <= 0 or ob["open"] <= 0:
                    continue
                hsl_p1 = float(ob.get("hsl") or 0.0)
                if hsl_p1 > 0 and hsl_p1 >= _ho_hsl_max:
                    continue
                px, prev_c, op_p, low_p = ob["price"], ob["prev_close"], ob["open"], ob["low"]
                op_pct = (op_p - prev_c) / prev_c * 100.0
                if not (_ho_min <= op_pct <= _ho_max):
                    continue
                # 若高开后砸回 <= 0% 昨收，当日永久拉黑不推（6年 OOS PF 仅 0.56）
                if low_p <= prev_c * 1.0005 or px <= prev_c:
                    hunter_pushed[c] = {"pattern": "P1_HIGH_OPEN_BLACKLIST", "px": round(px, 2), "hm": now_hm}
                    continue
                confirm_px = round(op_p * _cf_mult, 2)
                max_chase_px = round(prev_c * (1.0 + _cf_max_chg / 100.0), 2)
                if px >= confirm_px and px <= max_chase_px:
                    nf = v98.fetch_native_intraday_flow_fast(c, prev_c) if hasattr(v98, "fetch_native_intraday_flow_fast") else {}
                    vwap = float((nf or {}).get("vwap") or 0.0)
                    outer_r = float((nf or {}).get("outer_ratio") or 0.0)
                    if (vwap <= 0 or px >= vwap) and outer_r >= _ho_outer_min:
                        chg = (px - prev_c) / prev_c * 100.0
                        ladder = format_ob5_ladder_v497(ob, side="buy", target_px=px)
                        hunter_pushed[c] = {"pattern": "P1_HIGH_OPEN_CONFIRM_15", "px": round(px, 2), "hm": now_hm}
                        pt_b = v98.classify_pos_tier_v51(g60_p1)["badge"] if hasattr(v98, "classify_pos_tier_v51") else "🟢低位"
                        out_msgs.append((
                            97,
                            f"🔥 [P1高开+{(_cf_mult-1)*100:.1f}%确认买·{pt_b}] {nm}({c}) {px:.2f}({chg:+.1f}%)",
                            f"- **V51.2 6年实证**：温热/强市(昨涨停`{_zt_c}`/跌停`{_dt_c}`)周一~四 · {pt_b}(g60 `{g60_p1:+.1f}%`/近套 `{ov05_p1:.1f}%`/换手 `{hsl_p1:.1f}%`) · 今开 `{op_p:.2f}`(`{op_pct:+.2f}%`) 稳站均价(`{vwap:.2f}`)并突破确认价 **`{confirm_px:.2f}`**（外盘 `{outer_r:.0f}%` · 6年OOS胜 **74.6%/PF3.65/大面仅13.6%**）\n"
                            f"- **五档买单阶梯**：{ladder}\n"
                            f"- **退出纪律**：SW3 或 WIDE_DRAGON（封涨停锁仓格局，不封次日 +3.5% 卖半 / +7% 全清，尾盘 -3% 砍）",
                        ))

    # -------------------------------------------------------------------------
    # 通道 ④：[14:45~14:56] 🟢P2跳空强势·尾盘缩量(<=0.95x昨额)走低(-4%~0%)稳守MA10黄金窗（严禁P1/P3）
    # -------------------------------------------------------------------------
    if in_p2_tail:
        for c in pool_codes:
            rm = rows_by_code.get(c) or {}
            nm = str(rm.get("name") or c)
            ind_s = str(rm.get("real_industry") or rm.get("hy_name") or "")
            if _is_blocked(c, nm, ind_s):
                continue
            ob = ob5_map.get(c)
            if not ob or ob["price"] <= 0 or ob["prev_close"] <= 0:
                continue
            px, prev_c = ob["price"], ob["prev_close"]
            chg = (px - prev_c) / prev_c * 100.0
            fl = rm.get("four_lines") or {}
            pri = str(fl.get("primary") or "")
            ex_d = str(rm.get("exec_date") or "")[:10]
            is_t0_new = bool(ex_d and ex_d > trade_date)
            if pri == "P2_GAP_K3" and (not is_t0_new):
                anc = anchor_map.get(c)
                ma10 = float(anc[2]) if isinstance(anc, list) and len(anc) > 2 else v98.to_float(rm.get("ma10"), 0.0)
                ov05_p2 = v98.to_float((rm.get("deep_audit") or {}).get("ov_0_5_pct"), float(anc[5]) if isinstance(anc, list) and len(anc) > 5 else 99.0)
                _ov_lim_p2 = float(v51.get("ov05_light_max", 15.0))
                if ov05_p2 > _ov_lim_p2:
                    continue
                prev_amt_w = v98.to_float(rm.get("amt_wan") or rm.get("amount_wan"), 0.0)
                if prev_amt_w <= 0 and isinstance(anc, list) and len(anc) > 7:
                    prev_amt_w = float(anc[7] or 0.0)
                _shrink_r = float(v51.get("p2_tail_shrink_max_ratio", 0.95))
                _chg_lo = float(v51.get("p2_tail_chg_min_pct", -4.0))
                _chg_hi = float(v51.get("p2_tail_chg_max_pct", 0.0))
                shrink_ok = (prev_amt_w <= 0) or (ob["amt_wan"] <= prev_amt_w * _shrink_r)
                if (_chg_lo <= chg <= _chg_hi) and ma10 > 0 and px >= ma10 * 0.995 and shrink_ok:
                    ladder = format_ob5_ladder_v497(ob, side="buy", target_px=px)
                    hunter_pushed[c] = {"pattern": "P2_TAIL_1445_SHRINK_MA10", "px": round(px, 2), "hm": now_hm}
                    out_msgs.append((
                        95,
                        f"🟢 [P2尾盘缩量黄金窗] {nm}({c}) {px:.2f}({chg:+.1f}%)",
                        f"- **6年实证**：P2跳空轻套(`{ov05_p2:.1f}%`≤`{_ov_lim_p2:.0f}%`)尾盘缩量走低稳守MA10(`{ma10:.2f}`) · SW3 OOS胜 **69.6%/PF 2.88/大面仅3.4%**（严禁P1/P3尾盘）\n"
                        f"- **五档买单阶梯**：{ladder}\n"
                        f"- **退出纪律**：SW3/SW5（+3.5%卖半抬+0.3%保本 / 破MA5或满期清）",
                    ))

    # -------------------------------------------------------------------------
    # 通道 ① / ② / ③：[09:35~14:45] 低位纯首板强回封 / 首板回踩5日线 / 🔥全天多词共振起爆
    # -------------------------------------------------------------------------
    if in_allday_combat:
        hits = []
        res_pushed_cnt = sum(1 for v in hunter_pushed.values() if isinstance(v, dict) and str(v.get("pattern") or "") == "MULTI_RESONANCE")
        res_checked = 0
        for c in all_ob_codes:
            arr = anchor_map.get(c)
            if not isinstance(arr, list) or len(arr) < 10:
                continue
            ob = ob5_map.get(c)
            if not ob or ob["price"] <= 0 or ob["prev_close"] <= 0:
                continue
            nm = str((rows_by_code.get(c) or {}).get("name") or ob.get("name") or c)
            if not _is_pure_mainboard_non_st(c, nm):
                continue
            ind_s = str(arr[9] or "")
            if _is_blocked(c, nm, ind_s):
                continue
            prev_c, ma5, ma10, res_px, ov05, scr, amt20, g60 = (
                float(arr[0] or ob["prev_close"]), float(arr[1] or 0), float(arr[2] or 0),
                float(arr[4] or 0), float(arr[5] or 99), float(arr[6] or 0),
                float(arr[7] or 0), float(arr[8] or 99),
            )
            if amt20 < 6000.0 or prev_c <= 0:
                continue
            px, high_p, low_p = ob["price"], ob["high"], ob["low"]
            chg = (px - prev_c) / prev_c * 100.0
            b5 = ((prev_c / ma5 - 1.0) * 100.0) if ma5 > 0 else 0.0
            hsl = float(ob.get("hsl") or 0.0)
            zt_px = round(prev_c * 1.10, 2)

            # 通道 ①：👑独立猎手·低位纯首板强回封（09:35~14:45 低位非连板炸板后守均价强回封 · 6年OOS胜71.8%/PF2.79）
            if g60 < 15.0 and b5 < 9.0 and ov05 <= 18.0 and high_p >= zt_px - 0.02 and chg >= 8.2:
                nf = v98.fetch_native_intraday_flow_fast(c, prev_c) if hasattr(v98, "fetch_native_intraday_flow_fast") else {}
                vwap = float((nf or {}).get("vwap") or 0.0)
                outer_r = float((nf or {}).get("outer_ratio") or 0.0)
                if vwap > 0 and px >= vwap * 1.005 and outer_r >= 53.0:
                    ladder = format_ob5_ladder_v497(ob, side="buy", target_px=px)
                    hits.append((
                        96, c, nm, "H_STRONG_RESEAL",
                        f"👑 [独立猎手·低位纯首板强回封] {nm}({c}) {px:.2f}({chg:+.1f}%)",
                        f"- **6年S级配方**：低位(60日{g60:+.1f}%)非连板炸板后守住均价(`{vwap:.2f}`)强回封（外盘`{outer_r:.0f}%` · 6年OOS胜 **71.8%/PF 2.79**）\n"
                        f"- **五档买单阶梯**：{ladder}\n"
                        f"- **退出纪律**：SW3（封死锁仓，次日+3.5%卖半/+7%全清）",
                    ))
                    continue

            # 通道 ②：✅独立猎手·首板回踩5日线（09:35~14:45 低位昨纯首板 + SCR>=14 + 近套<=15% 盘中踩MA5企稳 · SW3）
            if g60 < 15.0 and b5 >= 4.5 and scr >= 14.0 and ov05 <= 15.0 and (hsl == 0.0 or 2.0 <= hsl <= 10.5) and ma5 > 0 and low_p <= ma5 * 1.012 and px >= ma5 * 0.995:
                nf = v98.fetch_native_intraday_flow_fast(c, prev_c) if hasattr(v98, "fetch_native_intraday_flow_fast") else {}
                outer_r = float((nf or {}).get("outer_ratio") or 52.0)
                if outer_r >= 51.0:
                    ladder = format_ob5_ladder_v497(ob, side="buy", target_px=px)
                    hits.append((
                        93, c, nm, "H_FIRST_ZT_MA5_DIP",
                        f"✅ [独立猎手·首板回踩5日线] {nm}({c}) {px:.2f}({chg:+.1f}%)",
                        f"- **6年A级配方**：低位(60日{g60:+.1f}%)昨纯首板 + SCR `{scr:.1f}` + 近套 `{ov05:.1f}%` + 盘中回踩MA5(`{ma5:.2f}`)承接企稳（外盘`{outer_r:.0f}%`）\n"
                        f"- **五档买单阶梯**：{ladder}\n"
                        f"- **退出纪律**：SW3（+3.5%卖半抬+0.3%保本 / +7%全清 / 尾盘-3%砍）",
                    ))
                    continue

            # 通道 ③：🔥全天多词共振起爆（09:35~14:45 · 异类>=2类 + 红蓝双线齐升 + 空间>=3.8% · 全市场单日上限3只）
            if res_pushed_cnt < 3 and res_checked < 28 and (-1.5 <= chg <= 5.0) and g60 < 45.0 and (res_px <= 0 or ((res_px - px) / px * 100.0) >= 3.8):
                res_checked += 1
                nf = v98.fetch_native_intraday_flow_fast(c, prev_c) if hasattr(v98, "fetch_native_intraday_flow_fast") else {}
                rm_res = _eval_intraday_multi_resonance_v498(c, ob, arr, nf)
                if rm_res:
                    ladder = format_ob5_ladder_v497(ob, side="buy", target_px=px)
                    crown = "👑强共振" if rm_res["cat_cnt"] >= 3 else "🔥多词共振"
                    tags_s = " ＋ ".join(rm_res["tags"])
                    hits.append((
                        95 if rm_res["cat_cnt"] >= 3 else 94, c, nm, "MULTI_RESONANCE",
                        f"{crown} [全天多词共振起爆] {nm}({c}) {px:.2f}({chg:+.1f}%)",
                        f"- **共振组合({rm_res['cat_cnt']}类)**：`{tags_s}`（09:35~14:45状态开放，不限10:30）\n"
                        f"- **红蓝双线验真**：主动流 `{rm_res['ap_w']:+.0f}万` ｜ 账面/大单 `{rm_res['mp_w']:+.0f}万` ｜ 外盘 `{rm_res['outer_r']:.0f}%` ｜ 稳站均价 `{rm_res['vwap']:.2f}` ｜ 距3.8%首压 `+{rm_res['dist_res']:.1f}%`\n"
                        f"- **五档买单阶梯**：{ladder}\n"
                        f"- **退出纪律**：SW3（+3.5%卖半抬+0.3%保本 / +7%全清 / 尾盘-3%砍）",
                    ))

        hits.sort(key=lambda x: x[0], reverse=True)
        for prio, c, nm, pkey, hd, bd in hits[:3]:
            if pkey == "MULTI_RESONANCE":
                if res_pushed_cnt >= 3:
                    continue
                res_pushed_cnt += 1
            hunter_pushed[c] = {"pattern": pkey, "px": round(ob5_map[c]["price"], 2), "hm": now_hm}
            out_msgs.append((prio, hd, bd))

    return out_msgs


def build_post_close_tomorrow_brief_v454(rows_by_code, holdings, qt_map, trade_date, em_map=None):
    """每日 15:00+ 收盘定稿明日 09:26 备战精选单（三线选股每日固定 2 次推送节点之一）"""
    cands = []
    _wd_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    try:
        _td_dt = datetime.datetime.strptime(trade_date[:10], "%Y-%m-%d").date()
        _pick_lbl = f"{_wd_names[_td_dt.weekday()]}({trade_date[5:10]})"
        _next_d = _td_dt + datetime.timedelta(days=1)
        while _next_d.weekday() >= 5:
            _next_d += datetime.timedelta(days=1)
        _prep_prefix = "下" if (_next_d - _td_dt).days >= 3 else "明日"
        _prep_short = _wd_names[_next_d.weekday()]
        _prep_lbl = f"{_prep_prefix}{_prep_short}({_next_d.strftime('%m-%d')})"
    except Exception:
        _pick_lbl, _prep_lbl, _prep_short = f"{trade_date[5:]}", "下一交易日", "次日"
    _v51_b = v98.get_v51_combat_ssot() if hasattr(v98, "get_v51_combat_ssot") else {}
    _low_g60_b = float(_v51_b.get("pos_tier_low_max_g60", 15.0))
    for c, r in (rows_by_code or {}).items():
        if not isinstance(r, dict) or c in (holdings or {}) or v98.to_float(r.get("hold_cost"), 0.0) > 0:
            continue
        if str(r.get("intraday_status") or "").upper() == "OLD":
            continue
        fl = r.get("four_lines") if isinstance(r.get("four_lines"), dict) else {}
        pri = str(fl.get("primary") or "")
        uv = r.get("unified_verdict") if isinstance(r.get("unified_verdict"), dict) else {}
        if pri not in ("P2_GAP_K3", "P4_QUAD_K3", "P1_ZT_LOW") or uv.get("is_blocked") or r.get("has_fatal_risk"):
            continue
        pl = fl.get("plan") if isinstance(fl.get("plan"), dict) else {}
        sc = float(uv.get("score_100") or fl.get("r0_score") or 0.0)
        q = (qt_map or {}).get(v98.code_to_symbol(c)) or {}
        ref_c = float(q.get("close") or r.get("price") or pl.get("ref_close") or 0.0)
        lc = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get(pri) or {})
        b_lo = round(ref_c * v98._pct_to_ratio(float(lc.get("buy_lo_pct", -3.5))), 2) if ref_c > 0 else pl.get("buy_lo", "--")
        b_hi = round(ref_c * v98._pct_to_ratio(float(lc.get("buy_hi_pct", -1.0))), 2) if ref_c > 0 else pl.get("buy_hi", "--")
        g60_b = v98.to_float(r.get("gain60"), v98.to_float((r.get("deep_audit") or {}).get("gain60"), 0.0))
        pt_obj = v98.classify_pos_tier_v51(g60_b) if hasattr(v98, "classify_pos_tier_v51") else {"badge": "🟢低位" if g60_b < _low_g60_b else ("🟡中位" if g60_b < 35 else "🔴高位")}
        dip_sp = uv.get("dip_real_space_pct")
        sp_s = f" · 距压`+{dip_sp:.1f}%`" if dip_sp is not None and float(dip_sp) < 90 else ""
        cut_s = "10:15关窗" if pri == "P1_ZT_LOW" else "10:30关窗"
        if pri == "P1_ZT_LOW" and g60_b < _low_g60_b:
            how_s = f"买法：温热高开+1%~+5.5%上攻+1.5%确认或水下{b_lo}~{b_hi}({cut_s})"
        elif pri == "P1_ZT_LOW":
            how_s = f"买法：禁追高开！仅水下{b_lo}~{b_hi}极轻仓试错({cut_s})"
        elif pri == "P2_GAP_K3":
            how_s = f"买法：{b_lo}~{b_hi}低吸({cut_s})，错过等14:45缩量守MA10"
        else:
            how_s = f"买法：{b_lo}~{b_hi}轻套低吸({cut_s})，高开>+0.5%砸绿禁接"
        flow_s = format_em_flow_inline(c, em_map, row_meta=r)
        prio_ord = {"P2_GAP_K3": 1, "P4_QUAD_K3": 2, "P1_ZT_LOW": 3}.get(pri, 9)
        cands.append((
            -sc, prio_ord,
            f"  - **{r.get('name', c)}({c})** `{pl.get('badge', pri)}` {pt_obj['badge']}(`g60={g60_b:.1f}%`) **`{sc:.0f}分`** ｜ {how_s}{sp_s} ｜ {flow_s}"
        ))
    cands.sort(key=lambda x: (x[0], x[1]))

    hold_lines = []
    for c, h in (holdings or {}).items():
        cost = v98.to_float(h.get("hold_cost"), 0.0)
        q = (qt_map or {}).get(v98.code_to_symbol(c)) or {}
        px = float(q.get("close") or (rows_by_code.get(c) or {}).get("price") or cost)
        pnl = ((px - cost) / cost * 100.0) if cost > 0 and px > 0 else 0.0
        nm = str(h.get("name") or q.get("name") or c)
        hold_lines.append(f"  - **{nm}({c})** 收盘 **{px:.2f}**（成本 {cost:.2f} · 浮盈 **{pnl:+.2f}%**）｜ {format_em_flow_inline(c, em_map, row_meta=rows_by_code.get(c))}")

    if not cands and not hold_lines:
        return None
    lines = []
    if hold_lines:
        lines.append(f"**【💼 在持仓位收盘小结（{len(hold_lines)}只）】**\n" + "\n".join(hold_lines))
    if cands:
        top_n = int((((v98.STRATEGY_RULES.get("v454_dynamic_push_engine") or {}).get("post_close_tomorrow_brief") or {}).get("top_n", 6)))
        lines.append(f"**【📋 {_pick_lbl}严选 · {_prep_lbl}备战（前{min(len(cands), top_n)}只 · {_prep_short}09:25核验入带）】**\n" + "\n".join([x[2] for x in cands[:top_n]]))
    else:
        lines.append(f"**【📋 {_prep_lbl}备战】** 今日收盘暂无满足水下真实空间≥6%的纯净三剑新股，{_prep_short}专注守护在持仓位与盘中主板右侧猎手信号。")
    return (
        90,
        f"📋 {_pick_lbl}严选 · {_prep_lbl}备战{len(cands)}只 / 在持{len(hold_lines)}只",
        "\n\n".join(lines),
    )


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_hm = now_bj.hour * 60 + now_bj.minute
    now_ts = now_bj.strftime("%Y-%m-%d %H:%M:%S")

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_qt)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return
    trade_date = idx_info["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过闹钟巡检。", flush=True)
        return

    holdings = load_json(HOLDINGS_FILE, {})
    if not isinstance(holdings, dict):
        holdings = {}
    # V50.0 根治已卖出持仓仍提示 Bug：启动强制交叉核对 holdings_journal.json 与 trade_ledger.json
    _journal_obj = load_json("holdings_journal.json", {})
    _journal_recs = _journal_obj.get("records") if isinstance(_journal_obj, dict) else (_journal_obj if isinstance(_journal_obj, list) else [])
    _ledger_obj = load_json("trade_ledger.json", {})
    _ledger_recs = _ledger_obj.get("trades") if isinstance(_ledger_obj, dict) else (_ledger_obj if isinstance(_ledger_obj, list) else [])
    _closed_latest = {}
    for _jr in (_journal_recs or []):
        if not isinstance(_jr, dict):
            continue
        _jc = str(_jr.get("code") or "").strip()
        if not _jc:
            continue
        _jst = str(_jr.get("status") or "").upper()
        _jsd = str(_jr.get("sell_date") or _jr.get("closed_date") or _jr.get("updated_at") or "")[:10]
        if _jst == "CLOSED" and _jsd:
            if _jsd >= _closed_latest.get(_jc, ""):
                _closed_latest[_jc] = _jsd
    for _tr in (_ledger_recs or []):
        if not isinstance(_tr, dict):
            continue
        _tc = str(_tr.get("code") or "").strip()
        _tsd = str(_tr.get("sell_date") or _tr.get("closed_at") or "")[:10]
        if _tc and _tsd:
            if _tsd >= _closed_latest.get(_tc, ""):
                _closed_latest[_tc] = _tsd
    _holdings_purged = []
    holdings_dirty_pre = False
    for _hc in list(holdings.keys()):
        _hv = holdings.get(_hc) or {}
        if not isinstance(_hv, dict) or _hv.get("sold") or v98.to_float(_hv.get("hold_cost"), 0.0) <= 0:
            holdings.pop(_hc, None)
            holdings_dirty_pre = True
            _holdings_purged.append(_hc)
            continue
        _hdate = str(_hv.get("hold_date") or "")[:10]
        _csd = _closed_latest.get(_hc, "")
        if _csd and (not _hdate or _csd >= _hdate):
            holdings.pop(_hc, None)
            holdings_dirty_pre = True
            _holdings_purged.append(_hc)
    if _holdings_purged:
        print(f"[V50.0] 自动清理已平仓残留持仓防误报: {_holdings_purged}", flush=True)
    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    pool_by_code = {str(x.get("code") or "").strip(): x for x in pool if isinstance(x, dict) and x.get("code")}
    data_obj = load_json(DATA_FILE, {})
    rows_by_code = {str(r.get("code") or "").strip(): r for r in (data_obj.get("rows") or []) if isinstance(r, dict) and r.get("code")}
    lw_hist = lw_eng.load_lw_history(lw_eng.HISTORY_FILE)

    holdings_dirty = bool(holdings_dirty_pre)
    for c, it in pool_by_code.items():
        hc = v98.to_float(it.get("hold_cost"), 0.0)
        if hc > 0 and c not in holdings:
            _it_hd = str(it.get("hold_date") or "")[:10]
            _it_csd = _closed_latest.get(c, "")
            if _it_csd and (not _it_hd or _it_csd >= _it_hd):
                continue
            holdings[c] = {
                "code": c, "name": str(it.get("name") or c), "hold_cost": round(hc, 3),
                "hold_peak": round(v98.to_float(it.get("hold_peak"), hc), 3),
                "hold_dd_pct": round(v98.to_float(it.get("hold_dd_pct"), 3.5), 1),
                "hold_half_sell_px": (round(v98.to_float(it.get("hold_half_sell_px"), 0.0), 3) or None),
                "hold_date": str(it.get("hold_date") or trade_date),
                "strategy_id": str(it.get("hold_strategy_id") or "sys1_quad"),
                "exit_profile": it.get("exit_profile"),
            }
            holdings_dirty = True

    hold_codes = sorted(holdings.keys())

    mb = data_obj.get("market_breadth") if isinstance(data_obj.get("market_breadth"), dict) else {}
    try:
        live_mb = v98.fetch_fast_market_breadth()
        if isinstance(live_mb, dict) and live_mb.get("total", 0) >= 300:
            if mb.get("ma3_up_ratio") is not None:
                live_mb["ma3_up_ratio"] = mb["ma3_up_ratio"]
            mb = live_mb
    except Exception:
        pass

    g3_gate = v98.check_g3_macro_gate(idx_info=idx_info, market_breadth=mb, now_bj=now_bj)
    sh_macro = calc_sh_macro_for_sys2(idx_map, idx_info["close"])
    dt_cnt = int(mb.get("dt_cnt") or 0)
    nuke_safe = bool(dt_cnt < int((v98.STRATEGY_RULES.get("macro_gate_v48") or {}).get("crash_dt_red_min", 999)))
    sh_macro["nuke_safe"] = nuke_safe
    sh_macro["f05_gate_level"] = "GREEN" if nuke_safe else "RED"
    sh_macro["f05_gate_ok"] = nuke_safe

    target_stocks = []
    for c in sorted(set(hold_codes + list(rows_by_code.keys())[:30])):
        nm = str((holdings.get(c) or {}).get("name") or (rows_by_code.get(c) or {}).get("name") or (pool_by_code.get(c) or {}).get("name") or c)
        clean_nm = re.sub(r"^(?:\*?ST|S\*?ST|SST|N|C)", "", nm).strip()
        target_stocks.append({"code": c, "name": nm, "clean_name": clean_nm, "role": "HOLD" if c in holdings else "POOL"})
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

    is_manual_test = bool(TEST_PUSH or EVENT_NAME == "workflow_dispatch")
    is_trading_today = (trade_date == today_str)

    all_quote_codes = sorted(set(hold_codes + (list(rows_by_code.keys())[:24] if (now_hm >= 15 * 60 or is_manual_test) else [])))
    qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in all_quote_codes]) if all_quote_codes else {}
    em_map = fetch_em_flow_fast_map(all_quote_codes) if all_quote_codes else {}
    native_hm_map = {}
    lw_hist_dirty_hm = False
    if hold_codes and hasattr(lw_eng, "fetch_native_calibrated_dark_flow_batch"):
        try:
            native_hm_map = lw_eng.fetch_native_calibrated_dark_flow_batch(hold_codes, qt_map=qt_map)
        except Exception as _nf_hm_err:
            print(f"[warn] 原生四源暗盘巡检降级: {_nf_hm_err}", flush=True)
            native_hm_map = {}
        for _wc, _nf in (native_hm_map or {}).items():
            if is_trading_today and str(_nf.get("date") or trade_date)[:10] == str(trade_date)[:10]:
                lw_eng.record_lw_snapshot(
                    lw_hist, code=_wc, trade_date=trade_date, ts_str=now_ts,
                    price=float(_nf.get("px") or 0.0), avg_price=float(_nf.get("vwap") or 0.0),
                    amt_wan=float(_nf.get("amt_wan") or 0.0),
                    mp_wan=float(_nf.get("mp_wan") or 0.0), ap_wan=float(_nf.get("ap_wan") or 0.0),
                    high=float(_nf.get("high") or 0.0), low=float(_nf.get("low") or 0.0),
                    is_limit_up=bool(_nf.get("is_zt", False)),
                )
                lw_hist_dirty_hm = True
            _rm_obj = rows_by_code.get(_wc)
            if not isinstance(_rm_obj, dict):
                _rm_obj = {"code": _wc, "name": str((holdings.get(_wc) or pool_by_code.get(_wc) or {}).get("name") or _wc)}
                rows_by_code[_wc] = _rm_obj
            _anc_hm = str((holdings.get(_wc) or {}).get("hold_date") or _rm_obj.get("signal_date") or trade_date)
            _lw3_hm = lw_eng.evaluate_laowang_three_layers(
                lw_hist, code=_wc, trade_date=trade_date,
                mp_wan=float(_nf["mp_wan"]), ap_wan=float(_nf["ap_wan"]), amt_wan=float(_nf["amt_wan"]),
                stage="holding", anchor_date=_anc_hm, is_swing=False, vwap_hold=bool(_nf.get("vwap_hold", True)),
            )
            _rm_obj["lw_mingpan"] = _nf["mp_str"]
            _rm_obj["lw_anpan"] = _nf["ap_str"]
            _rm_obj["lw_ts"] = now_ts
            _rm_obj["lw_3layer"] = _lw3_hm
    if lw_hist_dirty_hm:
        try:
            lw_eng.save_lw_history(lw_hist, lw_eng.HISTORY_FILE)
        except Exception:
            pass

    alert_state = load_json(ALERT_STATE_FILE, {})
    if not isinstance(alert_state, dict) or alert_state.get("date") != trade_date:
        alert_state = {"date": trade_date, "sent": {}, "hold_states": {}, "hold_last_pnl": {}, "hunter_pushed": {}}
    sent_map = alert_state.setdefault("sent", {})
    hold_states = alert_state.setdefault("hold_states", {})
    hold_last_pnl = alert_state.setdefault("hold_last_pnl", {})
    hunter_pushed = alert_state.setdefault("hunter_pushed", {})

    ht_cfg_main = ((v98.STRATEGY_RULES.get("v454_dynamic_push_engine") or {}).get("hold_tiered_push")) or {}
    pierce_step = float(ht_cfg_main.get("deepen_loss_pierce_step_pct", 0.8))
    pierce_floor = float(ht_cfg_main.get("deepen_loss_pierce_floor_pct", -1.5))

    pending_msgs = []
    for na in news_alerts:
        if na.get("scope") == "macro" and na.get("kind") == "black_swan":
            dedup_k = f"MACRO_{na.get('id', '')[:24]}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                pending_msgs.append((98, f"⛈️ 宏观突发黑天鹅：{na['title']}", f"- **来源**：{na['source']} {na['time_hm']}\n- **内容**：{na['text']}\n- **应对**：{na['action']}"))

    # =========================================================================
    # 盘中核心职责 ①：实盘持仓 SW3/SW2 机械风控 + 破均线暗盘出逃 + 突发利空（亏损加深自动穿透冷却追报）
    # =========================================================================
    hold_ob5_map = fetch_tx_ob5_map_v497(list(holdings.keys())) if holdings else {}
    lhb_mines_v497 = fetch_lhb_mines_v497()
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
        wash = analyze_intraday_wash(
            bars, pre_c or float(qt.get("prev_close") or 0.0),
            stop_line=round(v98.to_float(h_item.get("hold_cost"), 0.0) * 0.970, 2),
            is_t1_dip=False, lw_trap=lw_trap,
        )
        res = evaluate_holding_v262(
            h_item, pi, rm, qt, wash, swan_by_code.get(c), h_days, now_hm, lw_hist, trade_date,
            em_map=em_map, native_flow=native_hm_map.get(c), ob5=hold_ob5_map.get(c), raw_news=raw_news,
        )
        if v98.to_float(h_item.get("hold_peak"), 0.0) > old_peak + 1e-4:
            holdings_dirty = True
        if res:
            cur_pnl = float(res.get("pnl") or 0.0)
            prev_h_code = str(hold_states.get(c) or "")
            prev_pnl_raw = hold_last_pnl.get(c)
            prev_pnl = float(prev_pnl_raw) if prev_pnl_raw is not None else None
            is_loss_pierce = (
                res["code"] == prev_h_code
                and cur_pnl <= pierce_floor
                and prev_pnl is not None
                and (cur_pnl - prev_pnl) <= -abs(pierce_step)
            )
            if res["code"] != prev_h_code or is_loss_pierce:
                hold_states[c] = res["code"]
                hold_last_pnl[c] = round(cur_pnl, 2)
                sent_map[f"H_{c}_{res['code']}_{now_hm}"] = now_ts
                nm = str(h_item.get("name") or qt.get("name") or c)
                pierce_tag = f"🚨[亏损加深{cur_pnl - prev_pnl:.1f}%穿透追报] " if is_loss_pierce else ""
                pending_msgs.append((max(res["prio"], 97 if is_loss_pierce else res["prio"]), f"💼 {pierce_tag}{nm}({c}) {res['headline']}", res["body"]))
        else:
            pass  # V49.8: 取消 SAFE_HOLD 反复重置，彻底防在持弱波动反复刷屏

    # =========================================================================
    # 盘中核心职责 ②：全市场非 ST 主板盘中猎手新命中的合规右侧好票兜底推送
    # =========================================================================
    if is_trading_today:
        hunter_msgs = scan_intraday_mainboard_hunters_v49(
            now_hm=now_hm,
            trade_date=trade_date,
            holdings=holdings,
            raw_news=raw_news,
            swan_by_code=swan_by_code,
            g3_gate=g3_gate,
            hunter_pushed=hunter_pushed,
            rows_by_code=rows_by_code,
            qt_map=qt_map,
            lhb_mines=lhb_mines_v497,
            market_breadth=mb,
        )
        pending_msgs.extend(hunter_msgs)

    # V49.8 推送瘦身：取消 15:05 重复明日备战条，盘后统一由 15:20 daily_review_1520.py 合一推送

    # 手动连通测试
    if is_manual_test:
        ch_tags = []
        if PUSHPLUS_TOKEN:
            ch_tags.append("微信PushPlus(已配)")
        if DINGTALK_WEBHOOK:
            ch_tags.append("钉钉机器人(已配)")
        if WECOM_WEBHOOK:
            ch_tags.append("企业微信(已配)")
        t_lines = [
            f"- **通道自检**：{' ＋ '.join(ch_tags) if ch_tags else '⚠️未检测到Token密钥'} ｜ 最近交易日 `{trade_date}`（上证 `{idx_info['close']:.2f}`）",
            "- **V49.0 三端推送收口已激活**：三线选股严格只推 **09:26竞价秒报** 与 **15:05收盘明日备战** 每日 2 次固定节点；盘中彻底清零三线6档水位与多轮真牛刷屏！",
            f"- **盘中双责守护**：① 在持 **{len(holdings)}** 只（SW3/SW2机械风控 + 破均线四源暗盘出逃 + 定增解禁黑天鹅 + 亏损加深≥0.8%穿透冷却追报）；② 全市场非ST主板右侧猎手4道硬闸新命中兜底推送（今日已推 `{len(hunter_pushed)}` 只）。",
        ]
        pending_msgs.append((100, "✅ V48.0×V49.0 驾驶舱推送收口与主板猎手四道硬闸连通自检", "\n".join(t_lines)))

    if pending_msgs:
        pending_msgs.sort(key=lambda x: x[0], reverse=True)
        top_title = pending_msgs[0][1] if len(pending_msgs) == 1 else f"🔔 V48.0 实盘风控与主板猎手提醒（{len(pending_msgs)}条）"
        _g1_lvl = str(g3_gate.get("s1_gate_level") or ("GREEN" if g3_gate.get("allow_open") else "RED"))
        s1_st = "🟢M1+绿灯正常" if _g1_lvl == "GREEN" else ("🟡M1+股灾预警" if _g1_lvl == "YELLOW" else "🔴M1+高潮3日停手")
        md_lines = [f"### {top_title}", f"> 时间：{now_ts} ｜ 情绪总闸：{s1_st} ｜ 在持：{len(holdings)}只", ""]
        for _, hd, bd in pending_msgs:
            md_lines.append(f"#### {hd}\n{bd}\n")
        broadcast_alert(top_title, "\n".join(md_lines))
    else:
        print(f"[{now_ts}] V48.0×V49.0巡检静默完成：持仓 {len(holdings)} 只 / 今日猎手已推 {len(hunter_pushed)} 只，无新触发。", flush=True)

    if holdings_dirty:
        save_json(HOLDINGS_FILE, holdings)
    save_json(ALERT_STATE_FILE, alert_state)


if __name__ == "__main__":
    main()
