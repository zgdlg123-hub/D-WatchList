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

V26_SYS1_POOLS = ("LOW_QI", "DI_TO_QI", "ORTHO_QI", "TU_DEEP", "TU_6L", "PRIME_QI")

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


def push_pushplus(title, md_text):
    if not PUSHPLUS_TOKEN:
        return False
    try:
        r = requests.post(
            "https://www.pushplus.plus/send",
            json={"token": PUSHPLUS_TOKEN, "title": str(title)[:90], "content": md_text, "template": "markdown"},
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


def evaluate_holding_v262(h_item, pool_item, row_meta, qt, wash, news_swan, hold_days, now_hm, lw_hist, trade_date, em_map=None):
    """V45.4 全栈唯一真源持仓 5 级水位阶梯守护：100% 对齐 strategy_rules.json -> four_lines.exits.SW3_MA5_H35！"""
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

    if news_swan and (not is_zt):
        return {
            "code": "HOLD_NEWS_SWAN", "prio": 100,
            "headline": "🦢 持仓突发黑天鹅 · 立刻避险",
            "body": f"命中突发黑天鹅【{news_swan.get('kw', '利空')}】：{news_swan.get('title', '')}。现价 {price:.2f}（盈亏 {pnl:+.1f}%）｜ {flow_line}，优先反抽离场！",
        }

    fl_meta = ((row_meta or {}).get("four_lines") or {}) if isinstance(row_meta, dict) else {}
    pri_line = str(fl_meta.get("primary") or "")
    _p3_tag_hm = "💎P3轻套四核" if bool(fl_meta.get("is_p4_elite_ov10")) else "⚡P3三核起势"
    line_cn = {"P2_GAP_K3": "👑P2跳空", "P4_QUAD_K3": _p3_tag_hm, "P1_ZT_LOW": "🥈P1首板"}.get(pri_line, "🛡️三剑SW3持仓")

    if is_zt:
        return {
            "code": "SW3_ZT_DRAGON_LOCK", "prio": 92,
            "headline": f"🐉 [{line_cn}] 封死涨停({pnl:+.1f}%) · 锁仓骑龙豁免止盈！",
            "body": f"现价 **{price:.2f}**({chg:+.2f}%) 已封死涨停（成本 {cost:.2f}，浮盈 **{pnl:+.1f}%**）｜ {flow_line} ｜ 安心锁仓骑龙，断板放量再走！",
        }

    if int(hold_days or 0) <= 0:
        return None

    fl_cfg = v98.STRATEGY_RULES.get("four_lines") or {}
    ex_sw3 = ((fl_cfg.get("exits") or {}).get("SW3_MA5_H35")) or {}
    ht_cfg = ((v98.STRATEGY_RULES.get("v454_dynamic_push_engine") or {}).get("hold_tiered_push")) or {}
    split_half_pct = float(ex_sw3.get("split_half_pct", 3.5))
    tp_full_pct = float(ex_sw3.get("tp_pct", 10.0))
    high_tp_pct = float(ht_cfg.get("high_tp_pct", 7.0))
    mech_full_tp_pct = float(ex_sw3.get("mech_full_tp_pct", ht_cfg.get("mech_full_tp_pct", 7.0)))
    early_low_open_pct = float(ex_sw3.get("early_low_open_pct", ht_cfg.get("early_low_open_pct", -3.0)))
    early_break_open_pct = float(ex_sw3.get("early_break_open_pct", ht_cfg.get("early_break_open_pct", -0.5)))
    warn_loss_pct = float(ht_cfg.get("warn_loss_pct", -2.3))
    close_stop_pct = float(ex_sw3.get("close_stop_pct", -3.0))
    hard_nuke_pct = float(ex_sw3.get("hard_nuke_pct", -6.5))
    max_hold_days = int(ex_sw3.get("max_hold_days", 3))
    be_px_pct = float((v98.get_pool_rule("S1A") or {}).get("be_px_pct", 0.3))

    hard_stop_px = round(cost * v98._pct_to_ratio(close_stop_pct), 2)
    nuke_stop_px = round(cost * v98._pct_to_ratio(hard_nuke_pct), 2)
    split_px = round(cost * v98._pct_to_ratio(split_half_pct), 2)
    be_px = round(cost * v98._pct_to_ratio(be_px_pct), 2)
    tp_full_px = round(cost * v98._pct_to_ratio(tp_full_pct), 2)

    is_tail_confirm = bool(now_hm >= 14 * 60 + 48)
    if pnl <= hard_nuke_pct:
        return {
            "code": "SW3_NUKE_STOP_SSOT", "prio": 99,
            "headline": f"🚨 [{line_cn}] 触及{hard_nuke_pct:.1f}%盘中防核线({pnl:+.1f}%) · 立刻止损",
            "body": f"现价 **{price:.2f}** 已跌破盘中极端防核线 {nuke_stop_px:.2f}（成本 {cost:.2f}）｜ {flow_line} ｜ 无条件立刻清仓避险！",
        }
    open_pnl = (open_p - cost) / cost * 100.0 if (cost > 0 and open_p > 0) else 0.0
    vs_open_pct = (price - open_p) / open_p * 100.0 if open_p > 0 else 0.0
    if (not half_sold) and open_p > 0 and open_pnl <= early_low_open_pct and vs_open_pct <= early_break_open_pct:
        return {
            "code": "SW3_EARLY_LOW_OPEN_BREAK", "prio": 98,
            "headline": f"⚡ [{line_cn}] 低开破开盘价提前砍仓(开{open_pnl:+.1f}%/现{pnl:+.1f}%) · 控回撤止损",
            "body": f"今开 {open_p:.2f}({open_pnl:+.1f}%≤{early_low_open_pct:.1f}%) 且盘中跌破开盘价至 **{price:.2f}**({vs_open_pct:+.2f}%≤{early_break_open_pct:.1f}%) ｜ {flow_line} ｜ 触发K11弱反抽真走坏提前止损，绝不死扛等尾盘！",
        }
    if is_tail_confirm and (not half_sold) and pnl <= close_stop_pct:
        return {
            "code": "SW3_CLOSE_STOP_SSOT", "prio": 99,
            "headline": f"🔴 [{line_cn}] 14:50尾盘确认破{close_stop_pct:.1f}%收盘止损({pnl:+.1f}%) · 果断清仓腾槽",
            "body": f"现价 **{price:.2f}** 尾盘仍收在纪律止损线 {hard_stop_px:.2f} 下方（成本 {cost:.2f}）｜ {flow_line} ｜ 收盘前果断砍仓腾槽！",
        }

    if (half_sold or peak_pnl >= split_half_pct) and pnl <= be_px_pct:
        return {
            "code": "SW3_BE_STOP_SSOT", "prio": 94,
            "headline": f"🛡️ [{line_cn}] 冲+{split_half_pct:.1f}%后回踩保本线({be_px:.2f}) · 清仓锁利",
            "body": f"曾最高浮盈 +{peak_pnl:.1f}%，现回落触及 +{be_px_pct:.1f}% 保本垫 **{be_px:.2f}**（当前 {pnl:+.1f}%）｜ {flow_line} ｜ 绝不让盈利单变亏损！",
        }

    red_tags = list((row_meta or {}).get("bad_red_tags") or [])
    if red_tags:
        return {
            "code": "SW3_RED_TAG", "prio": 95,
            "headline": f"⛔ [{line_cn}] 亮负面走坏红牌[{'/'.join(red_tags)}] · 逢高离场({pnl:+.1f}%)",
            "body": f"独立四图触发走坏红牌【{'/'.join(red_tags)}】（现价 **{price:.2f}**）｜ {flow_line} ｜ 走坏不恋战，逢反抽果断撤退！",
        }

    da = ((row_meta or {}).get("deep_audit") or {}) if isinstance(row_meta, dict) else {}
    res_px = float(da.get("first_res_px") or 0.0)
    mech_tp_px = round(cost * v98._pct_to_ratio(mech_full_tp_pct), 2)
    if pnl >= mech_full_tp_pct:
        return {
            "code": "SW3_MECH_FULL_TP_7", "prio": 93,
            "headline": f"💰 [{line_cn}] 触及+{mech_full_tp_pct:.1f}%机械全清落袋线({pnl:+.1f}%) · 立即全仓落袋！",
            "body": f"现价 **{price:.2f}** 已触及机械全清线 {mech_tp_px:.2f}（浮盈 **{pnl:+.1f}%**，未封死涨停）｜ {flow_line} ｜ 按方案B·K11铁律立即全仓挂单落袋防坐电梯（封死涨停自动豁免锁仓）！",
        }
    if res_px > 0 and price >= res_px * 0.996 and pnl >= 4.2 and "新高" not in str(da.get("first_res_src") or ""):
        return {
            "code": "SW3_HIGH_TP_RES", "prio": 92,
            "headline": f"🔥 [{line_cn}] 大肉冲至{pnl:+.1f}%/触强压 · 盯封板不板高抛锁利！",
            "body": f"现价 **{price:.2f}**（浮盈 **{pnl:+.1f}%**{f'，已触第一筹码强压 {res_px:.2f}' if res_px > 0 else ''}）｜ {flow_line} ｜ 不能迅速封涨停可分批高抛吃大肉！",
        }

    if (not half_sold) and pnl >= split_half_pct:
        return {
            "code": "SW3_SPLIT_HALF_SSOT", "prio": 91,
            "headline": f"🎯 [{line_cn}] 触及+{split_half_pct:.1f}%卖半锁利线(+{pnl:.1f}%) · 卖半抬保本",
            "body": f"现价 **{price:.2f}** 已达 SW3 卖半线 {split_px:.2f} ｜ {flow_line} ｜ 立刻卖出一半锁定利润，余半防守线上移至保本价 **{be_px:.2f}**(+{be_px_pct:.1f}%)顺5日线骑龙（冲 {round(cost * v98._pct_to_ratio(mech_full_tp_pct), 2):.2f}/+{mech_full_tp_pct:.1f}% 机械全清落袋）！",
        }

    vg_cfg = v98.get_vwap_guard()
    if bool(vg_cfg.get("enabled", True)) and now_hm >= 10 * 60 + 30 and pnl < 0.0 and wash:
        vwap_px = float(wash.get("last_avg") or 0.0)
        vg_drop = float(vg_cfg.get("drop_pct", 0.8))
        if vwap_px > 0 and price < vwap_px * (1.0 - vg_drop / 100.0):
            return {
                "code": "SW3_VWAP_LOSS_GUARD", "prio": 93,
                "headline": f"⚠️ [{line_cn}] 10:30后浮亏跌破分时均价({vwap_px:.2f}) · 防大面预警({pnl:+.1f}%)",
                "body": f"现价 **{price:.2f}** 处于浮亏且跌破分时均价黄线 {vwap_px:.2f} 超 {vg_drop:.1f}% ｜ {flow_line} ｜ 谨防午后阴跌扩大亏损！",
            }

    day_open_pct = (open_p - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0
    low_p = float(qt.get("low") or price)
    em_one_h = (em_map or {}).get(code) or {}
    # 【个人交易宪法·纯盘中辅助提醒】不改动方案B任何买卖底盘，仅在关键盘口节点推送预警
    if (9 * 60 + 55 <= now_hm <= 10 * 60 + 25) and day_open_pct <= -3.0 and price < prev_c and (not wash or not wash.get("above_vwap")):
        return {
            "code": "HOLD_STD_LOW_OPEN_NO_RED", "prio": 90,
            "headline": f"⚠️ [{line_cn}·早盘口诀1] 低开{day_open_pct:.1f}%近半小时未翻红 · 防抛压扩大({pnl:+.1f}%)",
            "body": f"今开 {open_p:.2f}({day_open_pct:+.1f}%)，截至当前仍压在昨收 {prev_c:.2f} 及分时均价下方（现价 **{price:.2f}**）｜ {flow_line} ｜ 结合K11纪律，若反抽无力或破开盘价果断先减防深跌！",
        }
    if (not half_sold) and (
        (day_open_pct >= 5.0 and (10 * 60 + 25 <= now_hm <= 10 * 60 + 45) and price < high_p * 0.985)
        or (2.0 <= day_open_pct < 5.0 and (9 * 60 + 55 <= now_hm <= 10 * 60 + 15) and price < high_p * 0.985)
    ):
        trap_lbl = "高开超5%一小时未封板" if day_open_pct >= 5.0 else "高开2~5%半小时未封板回落"
        trap_act = "谨防诱多出货，优先锁定利润" if day_open_pct >= 5.0 else "谨防诱多冲高回落，可参考先减半锁利"
        return {
            "code": "HOLD_STD_HIGH_OPEN_NO_ZT", "prio": 90,
            "headline": f"⚠️ [{line_cn}·早盘口诀] {trap_lbl}({pnl:+.1f}%) · 防诱多回吐",
            "body": f"今开 {open_p:.2f}({day_open_pct:+.1f}%)，盘中冲高至 {high_p:.2f} 后回落至 **{price:.2f}** ｜ {flow_line} ｜ {trap_act}（封涨停则继续锁仓）。",
        }
    if now_hm >= 10 * 60 and pnl >= 1.5:
        rng_h = max(high_p - low_p, 0.01)
        ushd_h = (high_p - max(open_p, price)) / rng_h
        hi_chg_h = (high_p - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0
        vr_h = v98.to_float(em_one_h.get("vr"), v98.to_float((row_meta or {}).get("vol_ratio5"), 0.0))
        fp_h = em_one_h.get("flow_pct")
        g60_h = v98.to_float((row_meta or {}).get("gain60"), 0.0)
        top_hits = []
        if ushd_h >= 0.45 and hi_chg_h >= 5.0:
            top_hits.append(f"长上影避雷针(冲+{hi_chg_h:.1f}%回落)")
        if vr_h >= 2.0 and chg <= 2.5:
            top_hits.append(f"高位放量滞涨(量比{vr_h:.1f}x/涨{chg:+.1f}%)")
        if (fp_h is not None and float(fp_h) <= -3.0) or (g60_h >= 45.0 and price < high_p * 0.97):
            top_hits.append("主力净流出/高位筹码松动")
        if len(top_hits) >= 2:
            return {
                "code": "HOLD_STD_TOP3_RESONANCE", "prio": 90,
                "headline": f"⚠️ [{line_cn}·顶部三指标共振({len(top_hits)}/3)] 谨防主力边拉边出({pnl:+.1f}%)",
                "body": f"现价 **{price:.2f}** 同时触发【{' + '.join(top_hits)}】｜ {flow_line} ｜ 命中{len(top_hits)}项顶部派发预警，建议分批减仓落袋保利润！",
            }

    if (not is_tail_confirm) and pnl <= warn_loss_pct:
        return {
            "code": "SW3_WARN_NEAR_STOP", "prio": 89,
            "headline": f"🟠 [{line_cn}] 浮亏达{pnl:+.1f}%逼近止损带 · 严密盯防反抽与14:50终审",
            "body": f"现价 **{price:.2f}**（成本 {cost:.2f}，收盘纪律线 {hard_stop_px:.2f}，盘中防核线 {nuke_stop_px:.2f}）｜ {flow_line} ｜ 若反抽无力且14:50仍破 {hard_stop_px:.2f} 果断离场！",
        }

    if hold_days >= max_hold_days and now_hm >= 14 * 60 + 40:
        return {
            "code": "SW3_MAX_DAYS_CLOSE", "prio": 88,
            "headline": f"⏰ [{line_cn}] 满第{hold_days}/{max_hold_days}日快周转期 · 尾盘清仓腾槽({pnl:+.1f}%)",
            "body": f"已满 SW3 {max_hold_days} 日快周转周期且未封涨停（现价 **{price:.2f}**）｜ {flow_line} ｜ 14:55 前清仓腾出黄金三仓槽位迎接新首选股！",
        }
    return None


def evaluate_true_bull_anytime_v431(row_meta, qt, wash, news_swan, now_hm, g3_gate, em_map=None, bull_round_state=None):
    """
    V43.1/V45.4 全站唯一允许 09:30~14:30 盘中右侧随时介入的「🐂真牛随时买·爆量破压」6重共振硬核引擎：
    - V45.4 多轮持续强提醒升级：只要持续站稳分时均价黄线且在安全追价带内，每天每只真牛最多连续推送 4 轮（间隔>=8分钟或再推高+0.8%），绝不漏看大牛！
    """
    bcfg = ((v98.STRATEGY_RULES.get("buy_clock_lock_v431") or {}).get("true_bull_anytime")) or {}
    if not bool(bcfg.get("enabled", True)):
        return None
    mcfg = ((v98.STRATEGY_RULES.get("v454_dynamic_push_engine") or {}).get("true_bull_multi_push")) or {}
    if not bool(bcfg.get("enabled", True)):
        return None
    if not (g3_gate or {}).get("allow_open", False):
        return None
    if not (9 * 60 + 30 <= now_hm <= 14 * 60 + 30):
        return None
    if news_swan or not qt or qt.get("close", 0) <= 0:
        return None
    if row_meta.get("has_fatal_risk") or row_meta.get("bad_red_tags") or row_meta.get("has_gong_today"):
        return None
    code = str(row_meta.get("code") or qt.get("code") or "").strip()
    em_one = (em_map or {}).get(code) or {}
    if em_one.get("flow_pct") is not None and float(em_one["flow_pct"]) <= -5.0 and float(em_one.get("flow_wan") or 0.0) <= -800.0:
        return None
    price = float(qt["close"])
    prev_c = float(qt.get("prev_close") or 0.0)
    if prev_c <= 0:
        return None
    chg = (price - prev_c) / prev_c * 100.0
    if not (float(bcfg.get("min_chg_pct", 2.0)) <= chg <= float(bcfg.get("max_chg_pct", 6.8))):
        return None
    da = (row_meta.get("deep_audit") or {}) if isinstance(row_meta.get("deep_audit"), dict) else {}
    d6 = (row_meta.get("diag_6d") or {}) if isinstance(row_meta.get("diag_6d"), dict) else {}
    uv = (row_meta.get("unified_verdict") or {}) if isinstance(row_meta.get("unified_verdict"), dict) else {}
    sc100 = float(uv.get("score_100") or row_meta.get("r0_score") or d6.get("total") or 0.0)
    scr_v = float(da.get("scr") or row_meta.get("scr") or 99.0)
    ov05_v = float(da.get("ov_0_5_pct") if da.get("ov_0_5_pct") is not None else 99.0)
    up_sp = float(da.get("up_space_pct") if da.get("up_space_pct") is not None else (row_meta.get("eff_res_dist") or 0.0))
    vr5_v = float(em_one.get("vr") or row_meta.get("vol_ratio5") or row_meta.get("vr5") or 1.0)
    if sc100 < float(bcfg.get("min_score_100", 84)) or scr_v > float(bcfg.get("max_scr", 12.5)):
        return None
    if ov05_v > float(bcfg.get("max_ov05_pct", 10.0)) or up_sp < float(bcfg.get("min_up_space_pct", 8.0)) or vr5_v < float(bcfg.get("min_vr5", 1.8)):
        return None
    vwap_px = price
    if wash:
        if (not wash.get("above_vwap")) or wash.get("is_true_dump"):
            return None
        vwap_px = float(wash.get("last_avg") or price)
        if vwap_px > 0 and ((price - vwap_px) / vwap_px * 100.0) > float(bcfg.get("max_vwap_chase_pct", 1.2)):
            return None
    lw3 = (row_meta.get("lw_3layer") or {}) if isinstance(row_meta.get("lw_3layer"), dict) else {}
    if lw3.get("has_lw") and (lw3.get("tier") == "red" or float(lw3.get("ap_wan") or 0.0) < 0.0):
        return None
    has_em_pos = bool(em_one.get("flow_wan") is not None and float(em_one["flow_wan"]) > 0)
    if (not lw3.get("has_lw")) and (not has_em_pos) and float(row_meta.get("net_flow_t0") or 0.0) <= 0.0:
        return None

    max_rounds = int(mcfg.get("max_rounds_per_day", 4)) if bool(mcfg.get("enabled", True)) else 1
    rep_mins = int(mcfg.get("repeat_interval_mins", 8))
    step_chg = float(mcfg.get("step_up_chg_pct", 0.8))

    round_no = 1
    if isinstance(bull_round_state, dict) and code:
        rec = bull_round_state.get(code) or {"count": 0, "last_hm": -999, "last_chg": -99.0}
        cnt = int(rec.get("count") or 0)
        if cnt >= max_rounds:
            return None
        if cnt >= 1:
            if (now_hm - int(rec.get("last_hm") or -999) < rep_mins) and ((chg - float(rec.get("last_chg") or 0.0)) < step_chg):
                return None
        round_no = cnt + 1
        bull_round_state[code] = {"count": round_no, "last_hm": now_hm, "last_chg": round(chg, 2)}

    stop_px = round(price * 0.970, 2)
    safe_buy_hi = round(vwap_px * 1.010, 2)
    flow_line = format_em_flow_inline(code, em_map, row_meta=row_meta, wash=wash)
    round_lbl = "首爆触发" if round_no == 1 else f"第{round_no}/{max_rounds}轮持续强提醒"
    return {
        "code": f"TRUE_BULL_ANYTIME_V431_R{round_no}", "prio": 98 if round_no == 1 else 97,
        "round_no": round_no,
        "headline": f"🐂 [真牛随时买·{round_lbl}] 6重共振爆量主升（{sc100:.0f}分·现{chg:+.2f}%）！",
        "body": (
            f"- **盘口强度**：现价 **{price:.2f}**({chg:+.2f}%) 稳站分时黄线 **{vwap_px:.2f}** 之上 ｜ 量比 **{vr5_v:.1f}x** ｜ 单峰SCR **{scr_v:.1f}** ｜ 头顶净空 **+{up_sp:.1f}%**\n"
            f"- **主力资金**：{flow_line}\n"
            f"- **唯一买法**：贴分时黄线 **≤{safe_buy_hi:.2f}**(+1.0%内) 右侧介入（破黄线或超+6.8%不追） ｜ 买后SW3止损 **{stop_px:.2f}**(-3.0%)"
        ),
    }


def eval_v454_dynamic_t1_zone_transition(code, nm, line_key, row_meta, pool_item, qt, wash, news_swan, now_hm, allow_open, gate_yellow, stock_state_map, em_map=None):
    if (not allow_open) or news_swan or (not qt) or float(qt.get("close") or 0.0) <= 0:
        return None
    cutoff_hm = (10 * 60 + 15) if line_key == "P1_ZT_LOW" else (10 * 60 + 30)
    cutoff_str = "10:15" if line_key == "P1_ZT_LOW" else "10:30"
    if now_hm < 9 * 60 + 25 or now_hm > cutoff_hm:
        return None
    if (row_meta or {}).get("has_fatal_risk") or (row_meta or {}).get("bad_red_tags"):
        return None

    fl_lines = ((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {})
    lc = fl_lines.get(line_key) or {}
    if bool(lc.get("observe_only")) or str(lc.get("role") or "") == "observe":
        return None
    wds_ok = lc.get("weekdays") if isinstance(lc.get("weekdays"), list) else [1, 2, 3, 4, 5]
    if v98.get_bj_now().isoweekday() not in wds_ok:
        return None

    em_one = (em_map or {}).get(code) or {}
    em_hard_dump = bool(em_one.get("flow_pct") is not None and float(em_one["flow_pct"]) <= -5.0 and float(em_one.get("flow_wan") or 0.0) <= -800.0)

    nr_min = float(lc.get("near_res_veto_pct", 4.0))
    dip_min = float(lc.get("dip_real_space_min_pct", 6.0))
    rd_now = (row_meta or {}).get("eff_res_dist")
    if rd_now is not None:
        b_mid_r = max(0.85, 1.0 + (float(lc.get("buy_lo_pct", -3.0)) + float(lc.get("buy_hi_pct", -1.0))) / 200.0)
        dip_now = round((100.0 + float(rd_now)) / b_mid_r - 100.0, 1)
        if float(rd_now) < nr_min or dip_now < dip_min:
            return None

    lw3 = ((row_meta or {}).get("lw_3layer") or {}) if isinstance(row_meta, dict) else {}
    _lw_nf_hm = v98.get_lw_noise_filter()
    if lw3.get("has_lw"):
        _ap_hm = float(lw3.get("ap_wan") or 0.0)
        _mp_hm = float(lw3.get("mp_wan") or 0.0)
        _tot_hm = _mp_hm + _ap_hm
        _amt_hm = float((qt.get("amount") or 0.0) / 10000.0) or float((row_meta or {}).get("raw_amt_wan") or (row_meta or {}).get("amt_wan") or 0.0)
        if bool(_lw_nf_hm.get("dip_wash_exempt_enabled", True)):
            _ap_p = (_ap_hm / _amt_hm * 100.0) if _amt_hm > 0 else 0.0
            _mp_p = (_mp_hm / _amt_hm * 100.0) if _amt_hm > 0 else 0.0
            _tot_p = (_tot_hm / _amt_hm * 100.0) if _amt_hm > 0 else 0.0
            _is_dip_trap = bool(
                _amt_hm > 0
                and _mp_p >= float(_lw_nf_hm.get("dip_wash_trap_mp_pct", 4.0))
                and _ap_p <= float(_lw_nf_hm.get("dip_wash_trap_ap_pct", -3.5))
                and (_ap_p - _mp_p) <= float(_lw_nf_hm.get("dip_wash_trap_div_pct", -7.5))
            )
            _is_dip_heavy = bool(
                (_amt_hm > 0 and (_ap_p <= float(_lw_nf_hm.get("dip_wash_max_ap_outflow_pct", -4.5)) or _tot_p <= float(_lw_nf_hm.get("dip_wash_max_tot_outflow_pct", -5.5))))
                or (_amt_hm <= 0 and _tot_hm <= float(_lw_nf_hm.get("dip_wash_max_tot_outflow_wan", -1800.0)))
            )
            if _is_dip_trap or _is_dip_heavy:
                return None
        elif bool(_lw_nf_hm.get("strict_ap_negative_veto", True)) and _ap_hm < 0.0:
            return None

    fl_obj = ((row_meta or {}).get("four_lines") or {}) if isinstance(row_meta, dict) else {}
    pl_obj = (fl_obj.get("plan") or {}) if isinstance(fl_obj.get("plan"), dict) else {}
    sig_close = v98.to_float(
        pl_obj.get("ref_close") or (row_meta or {}).get("signal_close")
        or (pool_item or {}).get("fl_signal_close") or (pool_item or {}).get("sys2_signal_close")
        or (pool_item or {}).get("signal_close") or qt.get("prev_close"),
        0.0,
    )
    if sig_close <= 0:
        return None

    buy_lo_pct = float(lc.get("buy_lo_pct", -2.5 if line_key == "P1_ZT_LOW" else -3.5))
    buy_hi_pct = float(lc.get("buy_hi_pct", -1.0 if line_key != "P2_GAP_K3" else 0.0))
    mid_pct = round((buy_lo_pct + buy_hi_pct) / 2.0, 2)

    b_lo_px = round(sig_close * v98._pct_to_ratio(buy_lo_pct), 2)
    b_mid_px = round(sig_close * v98._pct_to_ratio(mid_pct), 2)
    b_hi_px = round(sig_close * v98._pct_to_ratio(buy_hi_pct), 2)
    anc_px = round((b_lo_px + b_hi_px) / 2.0, 2)
    stop_px = round(anc_px * 0.970, 2)
    split_px = round(anc_px * 1.035, 2)

    open_p = float(qt.get("open") or qt["close"])
    price = float(qt["close"])
    low_p = float(qt.get("low") or price)
    open_pct = (open_p - sig_close) / sig_close * 100.0
    cur_pct = (price - sig_close) / sig_close * 100.0

    v469_cfg = v98.STRATEGY_RULES.get("v469_compromise_2slot_engine") or {}
    red_ban_pct = float(v469_cfg.get("red_open_jump_hard_ban_pct", 0.5))
    is_t2_bk = bool(fl_obj.get("is_t2_wash") or str((pool_item or {}).get("pool_cohort") or "") == "T2_WASH_BACKUP")
    if is_t2_bk:
        t2_c = v469_cfg.get("t2_wash_backup") or {}
        buy_lo_pct = float(t2_c.get("t2_buy_lo_pct", -3.5))
        buy_hi_pct = float(t2_c.get("t2_buy_hi_pct", -1.0))
        b_lo_px = round(sig_close * v98._pct_to_ratio(buy_lo_pct), 2)
        b_hi_px = round(sig_close * v98._pct_to_ratio(buy_hi_pct), 2)
        b_mid_px = round((b_lo_px + b_hi_px) / 2.0, 2)
        anc_px = b_mid_px
        stop_px = round(anc_px * 0.970, 2)
        split_px = round(anc_px * 1.035, 2)
    # V47.0 红开跳水硬封堵：09:25高开 > +0.5% 的票盘中翻绿砸入买带一律禁推回踩单，严防诱多单边出货锁槽！
    if open_pct > max(buy_hi_pct, red_ban_pct):
        return None
    is_mild_pb_opt = bool(open_pct > buy_hi_pct)

    st = stock_state_map.setdefault(code, {"zone": "INIT", "ever_in_band": False, "ever_broken": False})
    prev_zone = str(st.get("zone") or "INIT")
    vwap_px = float((wash or {}).get("last_avg") or price)
    above_vwap = bool(price >= vwap_px * 0.999)
    is_dump = bool((wash or {}).get("is_true_dump")) or em_hard_dump
    left_m = max(0, cutoff_hm - now_hm)
    badge = str(lc.get("badge") or line_key)
    loss_tag = " ⚠️财报亏" if (row_meta or {}).get("is_loss") else ""
    half_pre = "🟡[黄灯半仓] " if gate_yellow else ""
    flow_line = format_em_flow_inline(code, em_map, row_meta=row_meta, wash=wash)

    da = ((row_meta or {}).get("deep_audit") or {}) if isinstance(row_meta, dict) else {}
    res_px = float(da.get("first_res_px") or 0.0)
    real_sp_str = f" ｜ 现价距压 **+{(res_px - price) / price * 100.0:.1f}%**({res_px:.2f})" if (res_px > price > 0) else ""

    if cur_pct < buy_lo_pct - 0.15 or price < b_lo_px * 0.9985:
        new_zone = "BROKEN_FLOOR"
    elif b_lo_px * 0.9985 <= price <= b_hi_px * 1.002:
        if st.get("ever_broken") and above_vwap and (not is_dump):
            new_zone = "V_RECOVER_VWAP"
        elif price <= b_mid_px:
            new_zone = "ZONE_SWEET_DEEP"
        else:
            new_zone = "ZONE_UPPER"
    elif price > b_hi_px * 1.012:
        new_zone = "SURGED_AWAY" if st.get("ever_in_band") else "ABOVE_WAIT"
    else:
        new_zone = "ABOVE_WAIT"

    if new_zone in ("ZONE_UPPER", "ZONE_SWEET_DEEP", "V_RECOVER_VWAP"):
        st["ever_in_band"] = True
    if new_zone == "BROKEN_FLOOR":
        st["ever_broken"] = True

    if new_zone == prev_zone:
        return None
    st["zone"] = new_zone

    if new_zone == "ABOVE_WAIT":
        return None

    if new_zone == "BROKEN_FLOOR":
        return {
            "code": f"DYN_BROKEN_{prev_zone}_TO_{new_zone}", "prio": 97, "zone": new_zone,
            "headline": f"🚨 [{badge}{loss_tag}] 跌破低吸下沿({cur_pct:+.2f}%) · 立即撤单勿接刀！",
            "body": (
                f"- **水位变化**：现价 **{price:.2f}**({cur_pct:+.2f}%) 已跌穿买带底线 **{b_lo_px:.2f}**({buy_lo_pct:+.1f}%)\n"
                f"- **主力资金**：{flow_line} ｜ 分时均价 `{vwap_px:.2f}`\n"
                f"- **操作铁律**：跌穿下沿代表抛压超预期，**未成交挂单请立即撤单，严禁抄底接飞刀**（若后续洗盘V反重夺均线系统会自动再通知）！"
            ),
        }

    if is_dump:
        return {
            "code": f"DYN_DUMP_{prev_zone}_TO_{new_zone}", "prio": 95, "zone": new_zone,
            "headline": f"⛔ [{badge}{loss_tag}] 虽入买带但主力放量派发 · 暂缓接盘！",
            "body": (
                f"- **水位变化**：现价 **{price:.2f}**({cur_pct:+.2f}%) 进入 `{b_lo_px:.2f}~{b_hi_px:.2f}`，但触发放量出逃/主力派发拦截\n"
                f"- **主力资金**：{flow_line}\n"
                f"- **操作铁律**：主力净流出超阈值，本轮放弃低吸保本金安全！"
            ),
        }

    if new_zone == "V_RECOVER_VWAP":
        return {
            "code": f"DYN_VREC_{prev_zone}_TO_{new_zone}", "prio": 96, "zone": new_zone,
            "headline": f"⚡ {half_pre}[{badge}{loss_tag} · {cutoff_str}关] 深水洗盘V反·重夺均线可接！",
            "body": (
                f"- **水位变化**：早盘探底 `{low_p:.2f}` 后强力V反拉回买带，现价 **{price:.2f}**({cur_pct:+.2f}%) 已站稳分时黄线 **{vwap_px:.2f}**{real_sp_str}\n"
                f"- **主力资金**：{flow_line}\n"
                f"- **操作铁律**：洗盘确认转强（剩 **{left_m}分钟**关窗），可限价 `≤{b_hi_px:.2f}` 介入 ｜ 买后SW3：冲 **{split_px:.2f}** 卖半，14:55破 **{stop_px:.2f}** 砍"
            ),
        }

    if new_zone == "ZONE_SWEET_DEEP":
        from_up = "（由浅吸上沿继续下探至更低肥肉区）" if prev_zone == "ZONE_UPPER" else ""
        return {
            "code": f"DYN_SWEET_{prev_zone}_TO_{new_zone}", "prio": 96, "zone": new_zone,
            "headline": f"🔥 {half_pre}[{badge}{loss_tag} · {cutoff_str}关] 探至深水黄金甜区({cur_pct:+.2f}%)！",
            "body": (
                f"- **水位变化**：现价 **{price:.2f}**({cur_pct:+.2f}%) 探入买带下半区肥肉带 **{b_lo_px:.2f}~{b_mid_px:.2f}**{from_up}{real_sp_str}\n"
                f"- **主力资金**：{flow_line} ｜ 分时均价 `{vwap_px:.2f}`\n"
                f"- **操作铁律**：盈亏比极佳低吸区（剩 **{left_m}分钟**关窗，破 `{b_lo_px:.2f}` 撤单） ｜ 买后SW3：冲 **{split_px:.2f}**(+3.5%)卖半，14:55破 **{stop_px:.2f}** 砍"
            ),
        }

    if new_zone == "ZONE_UPPER":
        tier_ico = "🔵 [T+2空槽替补]" if is_t2_bk else ("🟡 [平开浅回踩可选]" if is_mild_pb_opt else "🟢 [09:25竞价主战]")
        sw_tag = "SW2两日快周转" if is_t2_bk else "SW3三日卖半"
        slot_tip = "仅当今日T+1主战未满2仓时补空槽(1/2仓)" if (is_t2_bk or is_mild_pb_opt) else "第1优先主战直买(1/2仓=50%)"
        re_note = "（由深水甜区回升重返上沿）" if prev_zone == "ZONE_SWEET_DEEP" else ("（平开≤+0.5%缩量浅回踩进带）" if is_mild_pb_opt else "（09:25竞价直入浅水主战区）")
        return {
            "code": f"DYN_UPPER_{prev_zone}_TO_{new_zone}", "prio": (91 if is_t2_bk else (92 if is_mild_pb_opt else 95)), "zone": new_zone,
            "headline": f"{tier_ico} {half_pre}[{badge}{loss_tag} · {cutoff_str}关] 踏入低吸买带({cur_pct:+.2f}%)！",
            "body": (
                f"- **买点等级**：**{slot_tip}** ｜ 现价 **{price:.2f}**({cur_pct:+.2f}%) 进入 **{b_mid_px:.2f}~{b_hi_px:.2f}**{re_note}{real_sp_str}\n"
                f"- **主力资金**：{flow_line} ｜ 更深黄金甜区 `{b_lo_px:.2f}~{b_mid_px:.2f}`\n"
                f"- **操作铁律**：剩 **{left_m}分钟**关窗（过 {cutoff_str} 撤单） ｜ 买后{sw_tag}：冲 **{split_px:.2f}**(+3.5%)卖半保本，14:55破 **{stop_px:.2f}** 砍"
            ),
        }

    if new_zone == "SURGED_AWAY":
        return {
            "code": f"DYN_SURGE_{prev_zone}_TO_{new_zone}", "prio": 89, "zone": new_zone,
            "headline": f"🚀 [{badge}{loss_tag}] 已从买带拉起脱离({cur_pct:+.2f}%) · 未买勿追高！",
            "body": (
                f"- **水位变化**：曾踏入低吸带，现已拉升至 **{price:.2f}**({cur_pct:+.2f}%)，高于买带上沿 `{b_hi_px:.2f}`\n"
                f"- **主力资金**：{flow_line}\n"
                f"- **操作铁律**：已上车安心拿；**未上车严禁追高**，若 `{cutoff_str}` 前再度缩量回踩进带系统会自动再通知！"
            ),
        }
    return None


def evaluate_sys1_t1_buy_v262(row_meta, qt, wash, news_swan, now_hm, g3_gate, stock_state_map=None, em_map=None, bull_round_state=None):
    if not (g3_gate or {}).get("allow_open", False):
        return None
    if now_hm < 9 * 60 + 25 or not qt or qt.get("close", 0) <= 0:
        return None
    if now_hm > 10 * 60 + 30:
        return evaluate_true_bull_anytime_v431(row_meta, qt, wash, news_swan, now_hm, g3_gate, em_map=em_map, bull_round_state=bull_round_state)
    if news_swan or row_meta.get("has_fatal_risk") or row_meta.get("bad_red_tags"):
        return None
    s1_card = row_meta.get("sys1_card") or {}
    if s1_card.get("status") in ("REJECT", "WAIT_LW", "LW_STANDBY", "MACRO_LOCK"):
        return None
    pt = str(row_meta.get("pool_type") or "")
    fl_obj = row_meta.get("four_lines") if isinstance(row_meta.get("four_lines"), dict) else {}
    fl_pri = str(fl_obj.get("primary") or "")
    if (pt not in V26_SYS1_POOLS) and (fl_pri not in ("P2_GAP_K3", "P4_QUAD_K3")):
        return None
    line_k = fl_pri if fl_pri in ("P2_GAP_K3", "P4_QUAD_K3") else "P4_QUAD_K3"
    c_code = str(row_meta.get("code") or qt.get("code") or "").strip()
    nm = str(row_meta.get("name") or qt.get("name") or c_code)
    st_map = stock_state_map if isinstance(stock_state_map, dict) else {}
    gate_yellow = (str((g3_gate or {}).get("s1_gate_level") or "") == "YELLOW")
    return eval_v454_dynamic_t1_zone_transition(
        c_code, nm, line_k, row_meta, row_meta, qt, wash, news_swan, now_hm,
        allow_open=True, gate_yellow=gate_yellow, stock_state_map=st_map, em_map=em_map,
    )


def evaluate_sys2_t1_buy_v262(pool_item, row_meta, qt, wash, news_swan, now_hm, sh_macro, stock_state_map=None, em_map=None, bull_round_state=None):
    if news_swan or (not qt) or qt.get("close", 0) <= 0 or (not sh_macro.get("f05_gate_ok", False)):
        return None
    if now_hm < 9 * 60 + 25:
        return None
    if now_hm > 10 * 60 + 15:
        return evaluate_true_bull_anytime_v431(
            row_meta or {}, qt, wash, news_swan, now_hm,
            {"allow_open": bool(sh_macro.get("f05_gate_ok", False))},
            em_map=em_map, bull_round_state=bull_round_state,
        )
    s2_card = (row_meta or {}).get("sys2_card") or {}
    if s2_card.get("status") in ("REJECT", "WAIT_LW", "LW_STANDBY", "MACRO_LOCK"):
        return None
    if int(s2_card.get("priority") or 2) >= 3:
        return None
    c_code = str((pool_item or {}).get("code") or (row_meta or {}).get("code") or qt.get("code") or "").strip()
    nm = str((pool_item or {}).get("name") or (row_meta or {}).get("name") or qt.get("name") or c_code)
    st_map = stock_state_map if isinstance(stock_state_map, dict) else {}
    gate_yellow = (str(sh_macro.get("f05_gate_level") or "") == "YELLOW")
    return eval_v454_dynamic_t1_zone_transition(
        c_code, nm, "P1_ZT_LOW", row_meta or {}, pool_item or {}, qt, wash, news_swan, now_hm,
        allow_open=True, gate_yellow=gate_yellow, stock_state_map=st_map, em_map=em_map,
    )


def build_post_close_tomorrow_brief_v454(rows_by_code, holdings, qt_map, trade_date, em_map=None):
    """V45.4 每日 15:00+ 收盘定稿明日 09:25 备战精选单（不开网页躺平也能在微信收到明天盯哪几只票）"""
    cands = []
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
        dip_sp = uv.get("dip_real_space_pct")
        sp_s = f" · 距压空间 `+{dip_sp:.1f}%`" if dip_sp is not None and float(dip_sp) < 90 else ""
        cut_s = "10:15关窗" if pri == "P1_ZT_LOW" else "10:30关窗"
        flow_s = format_em_flow_inline(c, em_map, row_meta=r)
        prio_ord = {"P2_GAP_K3": 1, "P4_QUAD_K3": 2, "P1_ZT_LOW": 3}.get(pri, 9)
        cands.append((
            -sc, prio_ord,
            f"  - **{r.get('name', c)}({c})** `{pl.get('badge', pri)}` **`{sc:.0f}分`** ｜ 明早买带 **`{b_lo}~{b_hi}`**（{cut_s}{sp_s}）｜ {flow_s}"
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
        lines.append(f"**【🎯 下一交易日 09:25 三剑备战精选（前{min(len(cands), top_n)}只 · 按黄金三仓掐尖挂单(前3主仓+2替补)）】**\n" + "\n".join([x[2] for x in cands[:top_n]]))
    else:
        lines.append("**【🎯 下一交易日备战】** 今日收盘暂无满足水下真实空间≥6%的纯净三剑新股，明日专注守护现有持仓或盘中真牛信号。")
    return (
        90,
        f"🌙 [{trade_date[5:]}收盘定稿] 下日备战{len(cands)}只 / 在持{len(hold_lines)}只",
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
    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    pool_by_code = {str(x.get("code") or "").strip(): x for x in pool if isinstance(x, dict) and x.get("code")}
    data_obj = load_json(DATA_FILE, {})
    rows_by_code = {str(r.get("code") or "").strip(): r for r in (data_obj.get("rows") or []) if isinstance(r, dict) and r.get("code")}
    lw_hist = lw_eng.load_lw_history(lw_eng.HISTORY_FILE)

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
                "strategy_id": str(it.get("hold_strategy_id") or "sys1_quad"),
                "exit_profile": it.get("exit_profile"),
            }
            holdings_dirty = True

    sys1_t1_codes, sys2_t1_codes, bull_extra_codes = [], [], []
    for c, it in pool_by_code.items():
        if c in holdings:
            continue
        rm_it = rows_by_code.get(c) or {}
        fl_it = (rm_it.get("four_lines") if isinstance(rm_it.get("four_lines"), dict) else None) or (it.get("four_lines") if isinstance(it.get("four_lines"), dict) else {})
        fl_p = str(fl_it.get("primary") or "")
        fl_sd = str(it.get("fl_signal_date") or it.get("signal_date") or it.get("sys2_signal_date") or "")
        is_t1_d = (count_trade_days_between(fl_sd, trade_date, idx_map) == 1)
        if (fl_p == "P1_ZT_LOW" and is_t1_d) or (isinstance(it.get("sys2_hits"), list) and it.get("sys2_hits") and count_trade_days_between(str(it.get("sys2_signal_date") or ""), trade_date, idx_map) == 1):
            sys2_t1_codes.append(c)
        elif (fl_p in ("P2_GAP_K3", "P4_QUAD_K3") and is_t1_d) or (str(it.get("signal_pool") or "") in V26_SYS1_POOLS and count_trade_days_between(str(it.get("signal_date") or ""), trade_date, idx_map) == 1):
            sys1_t1_codes.append(c)
        elif isinstance(rm_it, dict) and str(rm_it.get("intraday_status") or "").upper() != "OLD":
            uv_it = rm_it.get("unified_verdict") if isinstance(rm_it.get("unified_verdict"), dict) else {}
            sc_it = float(uv_it.get("score_100") or rm_it.get("r0_score") or 0.0)
            if sc_it >= 82.0 and (not rm_it.get("has_fatal_risk")):
                bull_extra_codes.append(c)

    watch_codes = sorted(set(list(holdings.keys()) + sys1_t1_codes + sys2_t1_codes + bull_extra_codes))

    mb = data_obj.get("market_breadth") if isinstance(data_obj.get("market_breadth"), dict) else {}
    if sys1_t1_codes or sys2_t1_codes or bull_extra_codes:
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
    up_r = v98.to_float(mb.get("up_ratio"), 50.0)
    ma3_r = v98.to_float(mb.get("ma3_up_ratio"), up_r)
    dt_cnt = int(mb.get("dt_cnt") or 0)
    is_hard_freeze = bool((bool(mb.get("is_freeze", False)) and up_r < 35.0) or (up_r < 30.0))
    is_mon_block = (now_bj.weekday() == 0)
    nuke_safe = bool(dt_cnt < int((v98.STRATEGY_RULES.get("macro_gate_v48") or {}).get("crash_dt_red_min", (v98.STRATEGY_RULES.get("sentiment_gate") or {}).get("dt_cnt_red_min", 30))))
    f05_hard = (bool((v98.STRATEGY_RULES.get("macro_gate_v48") or {}).get("require_index_ma20", False)) and (not sh_macro["sh_bull20"])) or (bool((v98.STRATEGY_RULES.get("macro_gate_v48") or {}).get("freeze_hard_stop", False)) and is_hard_freeze) or (not nuke_safe)
    f05_warn = (not sh_macro["sh_above60"]) or (up_r < 45.0) or (ma3_r < 45.0) or is_mon_block
    sh_macro["mkt_up_ok"] = bool((not is_hard_freeze) and (up_r >= 45.0) and (ma3_r >= 45.0) and (not is_mon_block))
    sh_macro["nuke_safe"] = nuke_safe
    sh_macro["f05_gate_level"] = "RED" if f05_hard else ("YELLOW" if f05_warn else "GREEN")
    sh_macro["f05_gate_ok"] = (sh_macro["f05_gate_level"] != "RED")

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

    is_manual_test = bool(TEST_PUSH or EVENT_NAME == "workflow_dispatch")
    is_trading_today = (trade_date == today_str)
    if (not is_manual_test) and (not watch_codes) and not (is_trading_today and now_hm >= 15 * 60) and not any(a.get("scope") == "macro" and a.get("kind") == "black_swan" for a in news_alerts):
        print(f"[{now_ts}] V48.0巡检静默完成：无持仓/待买候选且无宏观黑天鹅。", flush=True)
        return

    all_quote_codes = sorted(set(watch_codes + list(rows_by_code.keys())[:24]))
    qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in all_quote_codes]) if all_quote_codes else {}
    em_map = fetch_em_flow_fast_map(all_quote_codes) if all_quote_codes else {}
    lw_hist_dirty_hm = False
    if watch_codes and hasattr(lw_eng, "fetch_native_calibrated_dark_flow_batch"):
        try:
            _native_hm_map = lw_eng.fetch_native_calibrated_dark_flow_batch(watch_codes, qt_map=qt_map)
        except Exception as _nf_hm_err:
            print(f"[warn] 原生四源暗盘巡检降级: {_nf_hm_err}", flush=True)
            _native_hm_map = {}
        for _wc, _nf in (_native_hm_map or {}).items():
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
            _stg_hm = "holding" if (_wc in holdings) else "t1_buy"
            _anc_hm = str((holdings.get(_wc) or {}).get("hold_date") or _rm_obj.get("signal_date") or trade_date)
            _lw3_hm = lw_eng.evaluate_laowang_three_layers(
                lw_hist, code=_wc, trade_date=trade_date,
                mp_wan=float(_nf["mp_wan"]), ap_wan=float(_nf["ap_wan"]), amt_wan=float(_nf["amt_wan"]),
                stage=_stg_hm, anchor_date=_anc_hm, is_swing=False, vwap_hold=bool(_nf.get("vwap_hold", True)),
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
        alert_state = {"date": trade_date, "sent": {}, "stock_states": {}, "bull_rounds": {}, "hold_states": {}}
    sent_map = alert_state.setdefault("sent", {})
    stock_states = alert_state.setdefault("stock_states", {})
    bull_rounds = alert_state.setdefault("bull_rounds", {})
    hold_states = alert_state.setdefault("hold_states", {})

    pending_msgs = []
    for na in news_alerts:
        if na.get("scope") == "macro" and na.get("kind") == "black_swan":
            dedup_k = f"MACRO_{na.get('id', '')[:24]}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                pending_msgs.append((98, f"⛈️ 宏观突发黑天鹅：{na['title']}", f"- **来源**：{na['source']} {na['time_hm']}\n- **内容**：{na['text']}\n- **应对**：{na['action']}"))

    # 1) 持仓 5 级水位阶梯变化巡检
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
            stop_line=round(v98.to_float(h_item.get("hold_cost"), 0.0) * v98._pct_to_ratio(v98.get_pool_rule("S2" if detect_holding_track(h_item, pi, rm) == "SYS2_F05" else ("S3" if "SYS3" in detect_holding_track(h_item, pi, rm) else "S1A"))["stop_pct"]), 2),
            is_t1_dip=False, lw_trap=lw_trap,
        )
        res = evaluate_holding_v262(h_item, pi, rm, qt, wash, swan_by_code.get(c), h_days, now_hm, lw_hist, trade_date, em_map=em_map)
        if v98.to_float(h_item.get("hold_peak"), 0.0) > old_peak + 1e-4:
            holdings_dirty = True
        if res:
            prev_h_code = str(hold_states.get(c) or "")
            if res["code"] != prev_h_code:
                hold_states[c] = res["code"]
                sent_map[f"H_{c}_{res['code']}_{now_hm}"] = now_ts
                nm = str(h_item.get("name") or qt.get("name") or c)
                pending_msgs.append((res["prio"], f"💼 {nm}({c}) {res['headline']}", res["body"]))
        else:
            if hold_states.get(c) in ("SW3_WARN_NEAR_STOP", "SW3_VWAP_LOSS_GUARD", "HOLD_STD_LOW_OPEN_NO_RED", "HOLD_STD_HIGH_OPEN_NO_ZT", "HOLD_STD_TOP3_RESONANCE"):
                hold_states[c] = "SAFE_HOLD"

    # 2) P4/P2 四核与跳空买点 6 档水位跃迁 + 10:30后多轮真牛巡检
    if g3_gate.get("allow_open") and sys1_t1_codes and now_hm >= 9 * 60 + 25:
        for c in sys1_t1_codes:
            qt = qt_map.get(v98.code_to_symbol(c))
            rm = rows_by_code.get(c) or {}
            if not qt or not rm:
                continue
            mp_w, ap_w = parse_lw_to_wan(rm.get("lw_mingpan")), parse_lw_to_wan(rm.get("lw_anpan"))
            lw_trap = (mp_w is not None and ap_w is not None and mp_w > 0 and ap_w < 0)
            bars, pre_c = fetch_intraday_bars(c)
            wash = analyze_intraday_wash(bars, pre_c or float(qt.get("prev_close") or 0.0), is_t1_dip=True, lw_trap=lw_trap)
            res = evaluate_sys1_t1_buy_v262(rm, qt, wash, swan_by_code.get(c), now_hm, g3_gate, stock_state_map=stock_states, em_map=em_map, bull_round_state=bull_rounds)
            if res:
                nm = str(rm.get("name") or qt.get("name") or c)
                sent_map[f"B1_{c}_{res['code']}_{now_hm}"] = now_ts
                pending_msgs.append((res["prio"], f"🎯 {nm}({c}) {res['headline']}", res["body"]))

    # 3) P1 首板低开 6 档水位跃迁 + 10:15后多轮真牛巡检
    for c in sys2_t1_codes:
        qt = qt_map.get(v98.code_to_symbol(c))
        pi = pool_by_code.get(c) or {}
        rm = rows_by_code.get(c) or {}
        if not qt or not pi:
            continue
        bars, pre_c = fetch_intraday_bars(c)
        wash = analyze_intraday_wash(bars, pre_c or float(qt.get("prev_close") or 0.0), is_t1_dip=True)
        res = evaluate_sys2_t1_buy_v262(pi, rm, qt, wash, swan_by_code.get(c), now_hm, sh_macro, stock_state_map=stock_states, em_map=em_map, bull_round_state=bull_rounds)
        if res:
            nm = str(pi.get("name") or qt.get("name") or c)
            sent_map[f"B2_{c}_{res['code']}_{now_hm}"] = now_ts
            pending_msgs.append((res["prio"], f"🔷 {nm}({c}) {res['headline']}", res["body"]))

    # 3.5) 全池高分活跃标 09:30~14:30「🐂真牛随时买」最多 4 轮持续强推巡检
    if g3_gate.get("allow_open") and (9 * 60 + 30 <= now_hm <= 14 * 60 + 30):
        bull_scan_list = list(bull_extra_codes)
        for _tc in (sys1_t1_codes + sys2_t1_codes):
            if _tc not in bull_scan_list and (stock_states.get(_tc) or {}).get("zone") in (None, "INIT", "ABOVE_WAIT", "SURGED_AWAY"):
                bull_scan_list.append(_tc)
        for c in bull_scan_list:
            qt = qt_map.get(v98.code_to_symbol(c))
            rm = rows_by_code.get(c) or {}
            if not qt or not rm:
                continue
            bars, pre_c = fetch_intraday_bars(c)
            wash = analyze_intraday_wash(bars, pre_c or float(qt.get("prev_close") or 0.0), is_t1_dip=False)
            res_b = evaluate_true_bull_anytime_v431(rm, qt, wash, swan_by_code.get(c), now_hm, g3_gate, em_map=em_map, bull_round_state=bull_rounds)
            if res_b:
                nm = str(rm.get("name") or qt.get("name") or c)
                sent_map[f"BULL_{c}_{res_b['code']}"] = now_ts
                pending_msgs.append((res_b["prio"], f"🐂 {nm}({c}) {res_b['headline']}", res_b["body"]))

    # 4) 09:25~09:35 早盘竞价定调作战单
    if is_trading_today and (sys1_t1_codes or sys2_t1_codes) and (9 * 60 + 25 <= now_hm <= 9 * 60 + 35):
        auc_k = f"AUC_BRIEF_{trade_date}"
        if auc_k not in sent_map:
            in_b, wait_pb, drop_b = [], [], []
            for _c in (sys1_t1_codes + sys2_t1_codes):
                _q = qt_map.get(v98.code_to_symbol(_c)) or {}
                _rm = rows_by_code.get(_c) or {}
                _pi = pool_by_code.get(_c) or {}
                _fl = (_rm.get("four_lines") if isinstance(_rm.get("four_lines"), dict) else {}) or {}
                _pl = (_fl.get("plan") if isinstance(_fl.get("plan"), dict) else {}) or {}
                _pri = str(_fl.get("primary") or ("P1_ZT_LOW" if _c in sys2_t1_codes else "P4_QUAD_K3"))
                _lc = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get(_pri) or {})
                _ref = v98.to_float(_pl.get("ref_close") or _rm.get("signal_close") or _pi.get("sys2_signal_close") or _q.get("prev_close"), 0.0)
                _op = v98.to_float(_q.get("open") or _q.get("close"), 0.0)
                if _ref <= 0 or _op <= 0:
                    continue
                _lo_p = float(_lc.get("buy_lo_pct", -3.5))
                _hi_p = float(_lc.get("buy_hi_pct", -1.0))
                _mid_p = round((_lo_p + _hi_p) / 2.0, 2)
                _blo = round(_ref * v98._pct_to_ratio(_lo_p), 2)
                _bmid = round(_ref * v98._pct_to_ratio(_mid_p), 2)
                _bhi = round(_ref * v98._pct_to_ratio(_hi_p), 2)
                _opp = (_op - _ref) / _ref * 100.0
                _cut = "10:15关" if _pri == "P1_ZT_LOW" else "10:30关"
                _nm = str(_rm.get("name") or _pi.get("name") or _q.get("name") or _c)
                _bdg = str(_lc.get("badge") or _pri)
                _flw = format_em_flow_inline(_c, em_map, row_meta=_rm)
                if _lo_p <= _opp <= _hi_p:
                    _z_tag = "🔥正中深水甜区" if _op <= _bmid else "🟢踏入买带上沿"
                    in_b.append(f"  - {_z_tag} **{_nm}({_c})** `{_bdg}` 开 **{_op:.2f}**({_opp:+.1f}%) ｜ 买带 `{_blo:.2f}~{_bhi:.2f}`(甜区`≤{_bmid:.2f}` · **{_cut}**) ｜ {_flw}")
                elif _hi_p < _opp <= _hi_p + 3.8:
                    wait_pb.append(f"  - 🟡 **{_nm}({_c})** `{_bdg}` 开 **{_op:.2f}**({_opp:+.1f}%) 略高勿追，**{_cut}前**回踩 `{_blo:.2f}~{_bhi:.2f}` 自动分档提醒 ｜ {_flw}")
                else:
                    drop_b.append(f"  - ⚫ {_nm}({_c}) 开 {_opp:+.1f}% 超出纪律带(`{_blo:.2f}~{_bhi:.2f}`)·放弃")
            if in_b or wait_pb:
                sent_map[auc_k] = now_ts
                sec_lines = []
                if in_b:
                    sec_lines.append("**【🟢 竞价已入低吸买带 · 可按黄金三仓掐尖限价挂单】**\n" + "\n".join(in_b))
                if wait_pb:
                    sec_lines.append("**【🟡 略高开勿追 · 已开启浅吸/深水甜区/破线V反实时追踪】**\n" + "\n".join(wait_pb))
                if drop_b:
                    sec_lines.append("**【⚫ 破下沿/高开过多 · 直接放弃】**\n" + "\n".join(drop_b[:5]))
                pending_msgs.append((95, f"🌅 [09:25竞价定调] 入带{len(in_b)}只 / 追踪回踩{len(wait_pb)}只", "\n\n".join(sec_lines)))

    # 5) 10:15(P1首板) & 10:30(P4/P2) 准点关窗撤单令
    if is_trading_today and sys2_t1_codes and (10 * 60 + 15 <= now_hm <= 10 * 60 + 25):
        cut_p1_k = f"CUTOFF_P1_1015_{trade_date}"
        if cut_p1_k not in sent_map:
            sent_map[cut_p1_k] = now_ts
            nms_p1 = [f"{(rows_by_code.get(c) or pool_by_code.get(c) or {}).get('name', c)}({c})" for c in sys2_t1_codes[:6]]
            pending_msgs.append((
                92,
                "⏰ [10:15 P1首板关窗令] 未成交低吸单请立即撤单！",
                f"- **涉及P1候选**：{'、'.join(nms_p1)}\n- **纪律铁律**：P1首板低吸窗口已在 **10:15 硬切断**！过点仍水下徘徊属游资弃庄死水，未成交挂单请立即撤单，严防午后阴跌接刀。"
            ))

    if is_trading_today and sys1_t1_codes and (10 * 60 + 30 <= now_hm <= 10 * 60 + 42):
        cut_p4_k = f"CUTOFF_P4P2_1030_{trade_date}"
        if cut_p4_k not in sent_map:
            sent_map[cut_p4_k] = now_ts
            nms_p4 = [f"{(rows_by_code.get(c) or pool_by_code.get(c) or {}).get('name', c)}({c})" for c in sys1_t1_codes[:8]]
            pending_msgs.append((
                92,
                "⏰ [10:30 P4/P2全线关窗令] 低吸窗口已封死·请全部撤单！",
                f"- **涉及P4/P2候选**：{'、'.join(nms_p4)}\n- **纪律铁律**：早盘黄金低吸窗口已在 **10:30 硬切断**！未成交挂单请全部撤单；10:30~14:30 仅开放 6 重共振「🐂真牛随时买·最多4轮强提醒」右侧信号。"
            ))

    # 6) 15:00+ 收盘定稿明日备战自动推送
    if is_trading_today and (15 * 60 <= now_hm <= 16 * 60 + 30):
        post_k = f"POST_CLOSE_TOMORROW_V454_{trade_date}"
        if post_k not in sent_map:
            brief = build_post_close_tomorrow_brief_v454(rows_by_code, holdings, qt_map, trade_date, em_map=em_map)
            if brief:
                sent_map[post_k] = now_ts
                pending_msgs.append(brief)

    # 7) 手动测试推送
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
            f"- **V45.4全自动躺平守护已激活**：早盘 **6档水位变化持续推**(浅吸上沿/深水甜区/破线撤单/V反夺均线/拉离勿追/准点关窗) ＋ **🐂真牛最多4轮持续强推** ＋ **东财实时主力同屏** ＋ **15:02收盘明日备战清单**！",
            f"- **当前在持仓位**：**{len(holdings)}** 只（5级阶梯盯防：`-2.3%`吹哨 / `10:30`破均价 / `+3.5%`卖半抬保本 / `+7%`触压高抛或涨停锁仓 / `14:50`收破`-3%`砍仓）",
        ]
        cands_preview = []
        for _r in (rows_by_code or {}).values():
            if not isinstance(_r, dict) or v98.to_float(_r.get("hold_cost"), 0.0) > 0:
                continue
            if str(_r.get("intraday_status") or "").upper() == "OLD":
                continue
            _fl = _r.get("four_lines") if isinstance(_r.get("four_lines"), dict) else {}
            _pri = str(_fl.get("primary") or "")
            _uv = _r.get("unified_verdict") if isinstance(_r.get("unified_verdict"), dict) else {}
            if _pri in ("P2_GAP_K3", "P4_QUAD_K3", "P1_ZT_LOW") and not _uv.get("is_blocked"):
                _pl = _fl.get("plan") if isinstance(_fl.get("plan"), dict) else {}
                _sc = float(_uv.get("score_100") or _fl.get("r0_score") or 0.0)
                _blo = v98.to_float(_pl.get("buy_lo"), 0.0)
                _bhi = v98.to_float(_pl.get("buy_hi"), 0.0)
                _bmid = round((_blo + _bhi) / 2.0, 2) if (_blo > 0 and _bhi > 0) else 0.0
                _cut_s = "10:15关" if _pri == "P1_ZT_LOW" else "10:30关"
                _flw = format_em_flow_inline(_r.get("code"), em_map, row_meta=_r)
                cands_preview.append((
                    _sc,
                    f"  - **{_r.get('name')}({_r.get('code')})** `{_pl.get('badge', _pri)}` `{_sc:.0f}分` ｜ 浅吸 `{_bmid:.2f}~{_bhi:.2f}` / 深水甜区 `{_blo:.2f}~{_bmid:.2f}`（**{_cut_s}**）｜ {_flw}"
                ))
        cands_preview.sort(key=lambda x: x[0], reverse=True)
        if cands_preview:
            t_lines.append(f"- **主战可用候选池（共 {len(cands_preview)} 只 · 开盘跨档即推）**：")
            t_lines.extend([x[1] for x in cands_preview[:8]])
        pending_msgs.append((100, "✅ 四线驾驶舱 V45.4 · 动态6档水位+真牛4轮强推+东财主力连通测试", "\n".join(t_lines)))

    if pending_msgs:
        pending_msgs.sort(key=lambda x: x[0], reverse=True)
        top_title = pending_msgs[0][1] if len(pending_msgs) == 1 else f"🔔 V48.0 驾驶舱实时水位变化提醒（{len(pending_msgs)}条）"
        _g1_lvl = str(g3_gate.get("s1_gate_level") or ("GREEN" if g3_gate.get("allow_open") else "RED"))
        _g2_lvl = str(sh_macro.get("f05_gate_level") or ("GREEN" if sh_macro.get("f05_gate_ok") else "RED"))
        s1_st = "🟢绿灯全仓" if _g1_lvl == "GREEN" else ("🟡黄灯减半仓" if _g1_lvl == "YELLOW" else "🔴红锁停手")
        s2_st = "🟢绿灯20%" if _g2_lvl == "GREEN" else ("🟡黄灯10%" if _g2_lvl == "YELLOW" else "🔴红锁停手")
        md_lines = [f"### {top_title}", f"> 时间：{now_ts} ｜ 主战环境：{s1_st} ｜ 首板开关：{s2_st}", ""]
        for _, hd, bd in pending_msgs:
            md_lines.append(f"#### {hd}\n{bd}\n")
        broadcast_alert(top_title, "\n".join(md_lines))
    else:
        print(f"[{now_ts}] V48.0巡检完成：持仓 {len(holdings)} 只 / P3P2待买 {len(sys1_t1_codes)} 只 / P1待买 {len(sys2_t1_codes)} 只 / 真牛观察 {len(bull_extra_codes)} 只，水位未跨档静默。", flush=True)

    if holdings_dirty:
        save_json(HOLDINGS_FILE, holdings)
    save_json(ALERT_STATE_FILE, alert_state)


if __name__ == "__main__":
    main()
