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


def evaluate_holding_v262(h_item, pool_item, row_meta, qt, wash, news_swan, hold_days, now_hm, lw_hist, trade_date, em_map=None, native_flow=None):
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

    if news_swan and (not is_zt):
        return {
            "code": "HOLD_NEWS_SWAN", "prio": 100, "pnl": pnl,
            "headline": "🦢 持仓突发黑天鹅/抽血利空 · 立刻避险",
            "body": f"命中硬排雷预警【{news_swan.get('kw', '利空')}】：{news_swan.get('title', '')}。现价 {price:.2f}（盈亏 {pnl:+.1f}%）｜ {flow_line}，优先趁反抽离场避险！",
        }

    fl_meta = ((row_meta or {}).get("four_lines") or {}) if isinstance(row_meta, dict) else {}
    pri_line = str(fl_meta.get("primary") or "")
    ep_obj = h_item.get("exit_profile") if isinstance(h_item.get("exit_profile"), dict) else {}
    exit_code = str(ep_obj.get("exit_code") or h_item.get("exit_code") or fl_meta.get("exit_code") or "SW3_MA5_H35")
    if "SW2" not in exit_code:
        exit_code = "SW3_MA5_H35"
    sw_tag = "SW2两日替补" if exit_code == "SW2_MA5_H35" else "SW3三剑主仓"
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
            "body": f"现价 **{price:.2f}** 已跌破盘中极端防核线 {nuke_stop_px:.2f}（成本 {cost:.2f}）｜ {flow_line} ｜ 无条件立刻清仓避险！",
        }
    open_pnl = (open_p - cost) / cost * 100.0 if (cost > 0 and open_p > 0) else 0.0
    vs_open_pct = (price - open_p) / open_p * 100.0 if open_p > 0 else 0.0
    if (not half_sold) and open_p > 0 and open_pnl <= early_low_open_pct and vs_open_pct <= early_break_open_pct:
        return {
            "code": "SW3_EARLY_LOW_OPEN_BREAK", "prio": 98, "pnl": pnl,
            "headline": f"⚡ [{line_cn}] 低开破开盘价提前砍仓(开{open_pnl:+.1f}%/现{pnl:+.1f}%) · 控回撤止损",
            "body": f"今开 {open_p:.2f}({open_pnl:+.1f}%≤{early_low_open_pct:.1f}%) 且盘中跌破开盘价至 **{price:.2f}**({vs_open_pct:+.2f}%≤{early_break_open_pct:.1f}%) ｜ {flow_line} ｜ 触发弱反抽真走坏提前止损，绝不死扛等尾盘！",
        }
    if is_tail_confirm and (not half_sold) and pnl <= close_stop_pct:
        return {
            "code": "SW3_CLOSE_STOP_SSOT", "prio": 99, "pnl": pnl,
            "headline": f"🔴 [{line_cn}] 14:50尾盘确认破{close_stop_pct:.1f}%收盘止损({pnl:+.1f}%) · 果断清仓腾槽",
            "body": f"现价 **{price:.2f}** 尾盘仍收在纪律止损线 {hard_stop_px:.2f} 下方（成本 {cost:.2f}）｜ {flow_line} ｜ 收盘前果断砍仓腾槽！",
        }

    if (half_sold or peak_pnl >= split_half_pct) and pnl <= be_px_pct:
        return {
            "code": "SW3_BE_STOP_SSOT", "prio": 94, "pnl": pnl,
            "headline": f"🛡️ [{line_cn}] 冲+{split_half_pct:.1f}%后回踩保本线({be_px:.2f}) · 清仓锁利",
            "body": f"曾最高浮盈 +{peak_pnl:.1f}%，现回落触及 +{be_px_pct:.1f}% 保本垫 **{be_px:.2f}**（当前 {pnl:+.1f}%）｜ {flow_line} ｜ 绝不让盈利单变亏损！",
        }

    red_tags = list((row_meta or {}).get("bad_red_tags") or [])
    if red_tags:
        return {
            "code": "SW3_RED_TAG", "prio": 95, "pnl": pnl,
            "headline": f"⛔ [{line_cn}] 亮负面走坏红牌[{'/'.join(red_tags)}] · 逢高离场({pnl:+.1f}%)",
            "body": f"独立四图触发走坏红牌【{'/'.join(red_tags)}】（现价 **{price:.2f}**）｜ {flow_line} ｜ 走坏不恋战，逢反抽果断撤退！",
        }

    # 四源校准暗盘破均线出逃 / 明拉暗砸强警报
    tot_flow_pct = ((mp_w + ap_w) / amt_w * 100.0) if amt_w > 0 else 0.0
    is_dark_flight = (mp_w > 180.0 and ap_w <= -220.0) or (amt_w > 0 and tot_flow_pct <= -3.2) or (lw_tier == "red")
    if vwap_px > 0 and price < vwap_px * 0.997 and is_dark_flight and now_hm >= 9 * 60 + 40:
        dark_why = f"明拉暗砸(明{mp_w:+.0f}万/暗{ap_w:+.0f}万)" if (mp_w > 0 and ap_w < 0) else f"四源校准暗盘出逃(净比{tot_flow_pct:+.1f}%/暗{ap_w:+.0f}万)"
        return {
            "code": "HOLD_DARK_FLOW_VWAP_EXIT", "prio": 94, "pnl": pnl,
            "headline": f"🟠 [{line_cn}] 跌破分时均价且{dark_why}({pnl:+.1f}%) · 防跳水风控",
            "body": f"现价 **{price:.2f}** 跌破分时均价黄线 {vwap_px:.2f} 且触发【{dark_why}】｜ {flow_line} ｜ 主力暗盘派发压均线，请紧盯保本/止损线果断防守！",
        }

    da = ((row_meta or {}).get("deep_audit") or {}) if isinstance(row_meta, dict) else {}
    res_px = float(da.get("first_res_px") or 0.0)
    if pnl >= mech_full_tp_pct:
        return {
            "code": "SW3_MECH_FULL_TP_7", "prio": 93, "pnl": pnl,
            "headline": f"💰 [{line_cn}] 触及+{mech_full_tp_pct:.1f}%机械全清落袋线({pnl:+.1f}%) · 立即全仓落袋！",
            "body": f"现价 **{price:.2f}** 已触及机械全清线 {mech_tp_px:.2f}（浮盈 **{pnl:+.1f}%**，未封死涨停）｜ {flow_line} ｜ 按 {exit_code} 铁律立即全仓挂单落袋防坐电梯（封死涨停自动豁免锁仓）！",
        }
    if res_px > 0 and price >= res_px * 0.996 and pnl >= 4.2 and "新高" not in str(da.get("first_res_src") or ""):
        return {
            "code": "SW3_HIGH_TP_RES", "prio": 92, "pnl": pnl,
            "headline": f"🔥 [{line_cn}] 大肉冲至{pnl:+.1f}%/触强压 · 盯封板不板高抛锁利！",
            "body": f"现价 **{price:.2f}**（浮盈 **{pnl:+.1f}%**，已触第一筹码强压 {res_px:.2f}）｜ {flow_line} ｜ 不能迅速封涨停可分批高抛吃大肉！",
        }

    if (not half_sold) and pnl >= split_half_pct:
        return {
            "code": "SW3_SPLIT_HALF_SSOT", "prio": 91, "pnl": pnl,
            "headline": f"🎯 [{line_cn}] 触及+{split_half_pct:.1f}%卖半锁利线(+{pnl:.1f}%) · 卖半抬保本",
            "body": f"现价 **{price:.2f}** 已达卖半线 {split_px:.2f} ｜ {flow_line} ｜ 立刻卖出一半锁定利润，余半防守线上移至保本价 **{be_px:.2f}**(+{be_px_pct:.1f}%)顺5日线骑龙（冲 {mech_tp_px:.2f}/+{mech_full_tp_pct:.1f}% 机械全清落袋）！",
        }

    vg_cfg = v98.get_vwap_guard()
    if bool(vg_cfg.get("enabled", True)) and now_hm >= 10 * 60 + 30 and pnl < 0.0 and vwap_px > 0:
        vg_drop = float(vg_cfg.get("drop_pct", 0.8))
        if price < vwap_px * (1.0 - vg_drop / 100.0):
            return {
                "code": "SW3_VWAP_LOSS_GUARD", "prio": 93, "pnl": pnl,
                "headline": f"⚠️ [{line_cn}] 10:30后浮亏跌破分时均价({vwap_px:.2f}) · 防大面预警({pnl:+.1f}%)",
                "body": f"现价 **{price:.2f}** 处于浮亏且跌破分时均价黄线 {vwap_px:.2f} 超 {vg_drop:.1f}% ｜ {flow_line} ｜ 谨防午后阴跌扩大亏损！",
            }

    ma5_px = v98.to_float((row_meta or {}).get("ma5") or (pool_item or {}).get("ma5"), 0.0)
    if ma5_px > 0 and price < ma5_px * 0.998 and now_hm >= 14 * 60 + 40:
        return {
            "code": "SW3_BREAK_MA5_TAIL", "prio": 91, "pnl": pnl,
            "headline": f"📉 [{line_cn}] 尾盘跌破5日均线({ma5_px:.2f}) · 按{sw_tag}纪律离场({pnl:+.1f}%)",
            "body": f"现价 **{price:.2f}** 尾盘有效跌破5日均线 {ma5_px:.2f} ｜ {flow_line} ｜ 趋势支撑走弱，尾盘兑现离场腾槽！",
        }

    if (not is_tail_confirm) and pnl <= warn_loss_pct:
        return {
            "code": "SW3_WARN_NEAR_STOP", "prio": 89, "pnl": pnl,
            "headline": f"🟠 [{line_cn}] 浮亏达{pnl:+.1f}%逼近止损带 · 严密盯防反抽与14:50终审",
            "body": f"现价 **{price:.2f}**（成本 {cost:.2f}，收盘纪律线 {hard_stop_px:.2f}，盘中防核线 {nuke_stop_px:.2f}）｜ {flow_line} ｜ 若反抽无力且14:50仍破 {hard_stop_px:.2f} 果断离场！",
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


def scan_intraday_mainboard_hunters_v49(
    now_hm: int,
    trade_date: str,
    holdings: dict,
    raw_news: list,
    swan_by_code: dict,
    g3_gate: dict,
    hunter_pushed: dict,
) -> list:
    """
    V49.0 盘中职责②：全市场非 ST 主板盘中猎手新命中合规右侧好票兜底扫描
    - 严格执行 radar_rules_v1.json 单一真源中的【防飞刀 4 道硬闸】与【四源校准真资金】；
    - 14:35 后尾盘偷袭脉冲一票否决；M1+ 高潮第3天停手；命中扩充黑天鹅/定增解禁一票否决；
    - 每只合规右侧好票每日最多推送 1 次，单轮最多精选 Top 2，附带 6 年全主板实测基准胜率与盈亏比。
    """
    if not bool(g3_gate.get("allow_open", True)):
        return []
    # 仅在盘中合规右侧窗口运行（严格拦截 14:35 以后尾盘偷袭与午休）
    in_morning = (9 * 60 + 26 <= now_hm <= 11 * 60 + 30)
    in_afternoon = (13 * 60 <= now_hm <= 14 * 60 + 34)
    if not (in_morning or in_afternoon):
        return []
    if len(hunter_pushed) >= 6:
        return []

    radar_cfg = load_json(RADAR_RULES_FILE, {})
    gates_cfg = radar_cfg.get("anti_knife_4_hard_gates") or {}
    g1 = gates_cfg.get("gate_1_space_and_light_trapped") or {}
    g2 = gates_cfg.get("gate_2_anti_high_chase_and_upper_shadow") or {}
    g3 = gates_cfg.get("gate_3_four_source_flow_and_vwap_truth") or {}
    bench_map = ((radar_cfg.get("hunter_6y_benchmarks") or {}).get("patterns")) or {}

    anchor_obj = load_json(DAILY_ANCHOR_FILE, {})
    anchor_map = anchor_obj.get("map") if isinstance(anchor_obj, dict) else {}
    if not isinstance(anchor_map, dict) or not anchor_map:
        return []

    min_amt20 = float(g1.get("min_avg_amt20_wan", 6000.0))
    max_g60 = float(g2.get("max_gain60_pct", 52.0))
    max_ov05_brk = float(g1.get("max_ov05_breakout_above_res_pct", 20.0))
    max_ov05_sub = float(g1.get("max_ov05_below_res_pct", 18.0))
    min_space_res = float(g1.get("min_space_to_res_pct_below_res", 3.8))
    max_ma10_bias = float(g2.get("max_ma10_bias_pct", 11.5))
    max_pull_hi = float(g2.get("max_pullback_from_intraday_high_pct", 1.2))
    min_outer = float(g3.get("min_outer_ratio_pct", 53.0))
    min_act_wan = float(g3.get("min_active_net_wan", 150.0))

    em_seeds = _fetch_em_mainboard_hunter_seeds()
    cand_codes = [c for c in em_seeds.keys() if c in anchor_map and c not in holdings and c not in hunter_pushed]

    # 海外节点若东财 clist 超时不可达，自动使用 daily_anchor_lite 高流动轻套主板核心池兜底批量拉腾讯行情
    if len(cand_codes) < 20:
        prime_backup = []
        for ac, arr in anchor_map.items():
            if ac in holdings or ac in hunter_pushed or not _is_pure_mainboard_non_st(ac):
                continue
            if not isinstance(arr, list) or len(arr) < 9:
                continue
            ov_v = float(arr[5] or 99.0)
            amt20_v = float(arr[7] or 0.0)
            g60_v = float(arr[8] or 99.0)
            if ov_v <= max_ov05_brk and amt20_v >= max(min_amt20, 8000.0) and g60_v <= max_g60:
                prime_backup.append((amt20_v, ac))
        prime_backup.sort(reverse=True)
        for _, bc in prime_backup[:160]:
            if bc not in cand_codes:
                cand_codes.append(bc)

    if not cand_codes:
        return []

    cand_codes = cand_codes[:160]
    qt_batch = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in cand_codes])
    flow_batch = {}
    if hasattr(lw_eng, "fetch_native_calibrated_dark_flow_batch"):
        try:
            flow_batch = lw_eng.fetch_native_calibrated_dark_flow_batch(cand_codes[:60], qt_map=qt_batch)
        except Exception:
            flow_batch = {}

    news_blobs = "\n".join(str(x.get("text") or x.get("title") or "") for x in (raw_news or []))

    hits = []
    for c in cand_codes:
        arr = anchor_map.get(c)
        if not isinstance(arr, list) or len(arr) < 9:
            continue
        nf = flow_batch.get(c) or {}
        qt = qt_batch.get(v98.code_to_symbol(c)) or {}
        nm = str(nf.get("name") or qt.get("name") or (em_seeds.get(c) or {}).get("name") or c).strip()
        if not _is_pure_mainboard_non_st(c, nm):
            continue

        px = float(nf.get("px") or qt.get("close") or 0.0)
        prev_c = float(nf.get("prev_close") or qt.get("prev_close") or arr[0] or 0.0)
        open_p = float(nf.get("open") or qt.get("open") or px)
        high_p = float(nf.get("high") or qt.get("high") or px)
        low_p = float(nf.get("low") or qt.get("low") or px)
        amt_w = float(nf.get("amt_wan") or qt.get("amount_wan") or 0.0)
        vwap = float(nf.get("vwap") or 0.0)
        if vwap <= 0 and px > 0:
            vwap = (open_p + high_p + low_p + px) / 4.0
        if px <= 0 or prev_c <= 0 or amt_w < 800.0:
            continue

        chg = (px - prev_c) / prev_c * 100.0
        open_chg = (open_p - prev_c) / prev_c * 100.0
        low_chg = (low_p - prev_c) / prev_c * 100.0
        pull_hi = ((high_p - px) / high_p * 100.0) if high_p > 0 else 99.0
        is_zt = bool(nf.get("is_zt")) or chg >= 9.65
        if is_zt:
            continue  # 已封死涨停无右侧买点，不马后炮推送

        # [硬闸4] 扩充黑天鹅与定增/解禁/机构净卖一票否决
        if c in swan_by_code:
            continue
        clean_nm = re.sub(r"^(?:N|C)", "", nm).strip()
        if news_blobs and ((c in news_blobs) or (len(clean_nm) >= 2 and clean_nm in news_blobs)):
            for it_nw in (raw_news or []):
                tx_nw = str(it_nw.get("text") or "")
                if ((c in tx_nw) or (len(clean_nm) >= 2 and clean_nm in tx_nw)) and not NEWS_NEGATION_RE.search(tx_nw):
                    if NEWS_STK_SWAN_RE.search(tx_nw) or lw_eng.HARD_BLACK_SWAN_RE.search(tx_nw):
                        swan_by_code[c] = {"kw": "突发排雷", "title": tx_nw[:60]}
                        break
            if c in swan_by_code:
                continue

        ma5, ma10, ma20, res_px, ov05, scr, amt20, g60 = (
            float(arr[1] or 0.0), float(arr[2] or 0.0), float(arr[3] or 0.0),
            float(arr[4] or 0.0), float(arr[5] or 0.0), float(arr[6] or 20.0),
            float(arr[7] or 0.0), float(arr[8] or 0.0),
        )
        ind_str = str(arr[9] or "").strip() if len(arr) >= 10 else ""

        # [硬闸1] 3.8%因果压力空间与轻套硬闸 + 流动性底线
        if amt20 < min_amt20:
            continue
        crossed_res = (res_px > 0 and px >= res_px * 1.003)
        space_to_res = ((res_px - px) / px * 100.0) if (res_px > px and px > 0) else 12.0
        if crossed_res:
            if ov05 > max_ov05_brk:
                continue
        else:
            if space_to_res < min_space_res or ov05 > max_ov05_sub:
                continue

        # [硬闸2] 防高位妖股接盘与防冲高回落上影飞刀硬闸
        ma10_bias = ((px - ma10) / ma10 * 100.0) if ma10 > 0 else 0.0
        if g60 > max_g60 or ma10_bias > max_ma10_bias or pull_hi > max_pull_hi:
            continue

        # [硬闸3] 四源真资金与分时均价硬闸
        outer_r = float(nf.get("outer_ratio") or 50.0)
        act_net_w = float(nf.get("active_net_wan") or 0.0)
        mp_w = float(nf.get("mp_wan") or (em_seeds.get(c) or {}).get("main_wan") or 0.0)
        ap_w = float(nf.get("ap_wan") or 0.0)
        diag_tag = str(nf.get("diag_tag") or "")
        if vwap > 0 and px < vwap * float(g3.get("min_vwap_ratio", 1.001)):
            continue
        if outer_r < min_outer or act_net_w < min_act_wan:
            continue
        if ap_w < 0.0 or (mp_w + ap_w) <= 0.0 or ("诱多" in diag_tag) or ("假流入" in diag_tag):
            continue

        # 六大猎手形态精准判定
        pat_key = None
        pat_reason = ""
        if (9 * 60 + 26 <= now_hm <= 9 * 60 + 38) and (1.2 <= open_chg <= 6.8) and px >= open_p and amt_w >= max(800.0, amt20 * 0.032) and crossed_res:
            pat_key = "AUCTION_GAP_GRAB"
            pat_reason = f"早盘跳空 `{open_chg:+.1f}%` 爆量 `{amt_w:.0f}万` 越过因果压力位 `{res_px:.2f}`"
        elif (9 * 60 + 31 <= now_hm <= 10 * 60 + 5) and low_chg <= -1.5 and chg >= 1.2 and (px - low_p) / max(low_p, 0.01) * 100.0 >= 2.8:
            pat_key = "OPEN_DEEP_V_FLASH"
            pat_reason = f"早盘水下 `{low_chg:+.1f}%` 恐慌洗盘后深V秒拉翻红至 `{chg:+.1f}%` 夺回均价线"
        elif (9 * 60 + 35 <= now_hm <= 14 * 60 + 30) and (6.5 <= chg <= 8.8) and pull_hi <= 0.5 and outer_r >= 57.0 and amt_w >= amt20 * 0.55:
            pat_key = "NEAR_BOARD_IGNITE"
            pat_reason = f"倍量加速冲击 `{chg:+.1f}%` 临板点火区，主动外盘 `{outer_r:.0f}%` 扫单净额 `+{act_net_w:.0f}万`"
        elif (10 * 60 <= now_hm <= 14 * 60 + 34) and (2.5 <= chg <= 7.2) and scr <= 15.5 and crossed_res and pull_hi <= 0.55:
            pat_key = "COILED_BOX_BREAK"
            pat_reason = f"筹码集中度 `SCR {scr:.1f}%` 窄箱蓄势后放量破顶越压 `{res_px:.2f}`"
        elif (9 * 60 + 45 <= now_hm <= 14 * 60 + 34) and (2.2 <= chg <= 6.8) and low_chg >= -1.2 and pull_hi <= 0.7 and outer_r >= 55.0 and mp_w > 0 and ap_w > 0:
            pat_key = "BULLDOZER_W_BOTTOM"
            pat_reason = f"全天紧贴均价 `{vwap:.2f}` 上方推土机稳推 `{chg:+.1f}%`，明暗双红共振"
        elif (9 * 60 + 40 <= now_hm <= 14 * 60 + 25) and low_chg <= -6.0 and (px - low_p) / max(low_p, 0.01) * 100.0 >= 5.2 and chg >= -1.2 and amt_w >= max(3000.0, amt20 * 0.35):
            pat_key = "DEEP_WATER_PRY"
            pat_reason = f"深水 `{low_chg:+.1f}%` 巨量承接撬板反攻至 `{chg:+.1f}%` 站上均价线"

        if not pat_key:
            continue

        b_info = bench_map.get(pat_key) or {}
        if b_info.get("push_eligible") is False:
            continue

        score = (
            65.0
            + min(12.0, max(0.0, (outer_r - 52.0) * 1.1))
            + min(10.0, max(0.0, (mp_w + ap_w) / max(amt_w, 1.0) * 120.0))
            + min(8.0, max(0.0, (18.0 - ov05) * 0.5))
            + (4.0 if crossed_res else min(4.0, max(0.0, (space_to_res - 3.8) * 0.6)))
        )
        wr_v = b_info.get("win_rate_pct")
        pl_v = b_info.get("profit_loss_ratio")
        pf_v = b_info.get("profit_factor")
        pat_cn = str(b_info.get("name_cn") or pat_key)
        bench_str = (
            f"6年实测胜率 **`{wr_v:.1f}%`** · 盈亏比 **`{pl_v:.2f}`** (PF `{pf_v:.2f}`)"
            if isinstance(wr_v, (int, float)) and isinstance(pl_v, (int, float))
            else "6年基准已挂载 FlowRadar 真源"
        )
        sp_tag = f"已越因果压 `{res_px:.2f}`" if crossed_res else f"距压空间 `+{space_to_res:.1f}%`"
        ind_tag = f" · `{ind_str}`" if ind_str else ""
        body = (
            f"- **形态触发**：`{pat_cn}`{ind_tag} ｜ {pat_reason}\n"
            f"- **四道硬闸**：现价 **{px:.2f}**({chg:+.2f}%) ≥ 均价 `{vwap:.2f}` ｜ {sp_tag} · 近套 `{ov05:.1f}%` · 60日涨 `{g60:.1f}%`\n"
            f"- **四源资金**：明盘 **`{mp_w:+.0f}万`** / 校准暗盘 **`{ap_w:+.0f}万`** ｜ 主动外盘 **`{outer_r:.1f}%`**(`{act_net_w:+.0f}万`)\n"
            f"- **历史基准**：{bench_str} ｜ [点此直达 FlowRadar 盯盘](https://zgdlg123-hub.github.io/D-WatchList/radar.html?code={c})"
        )
        hits.append((score, c, nm, pat_key, pat_cn, px, chg, body))

    hits.sort(key=lambda x: x[0], reverse=True)
    out_msgs = []
    for sc, c, nm, pat_key, pat_cn, px, chg, body in hits[:2]:
        hunter_pushed[c] = {"pattern": pat_key, "px": round(px, 2), "hm": now_hm}
        out_msgs.append((
            91,
            f"📡 [主板猎手·{pat_cn}] {nm}({c}) {px:.2f}({chg:+.1f}%)",
            body,
        ))
    return out_msgs


def build_post_close_tomorrow_brief_v454(rows_by_code, holdings, qt_map, trade_date, em_map=None):
    """每日 15:00+ 收盘定稿明日 09:26 备战精选单（三线选股每日固定 2 次推送节点之一）"""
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
        lines.append(f"**【🎯 下一交易日 09:26 三剑备战精选（前{min(len(cands), top_n)}只 · 明早09:26竞价入带秒报定调）】**\n" + "\n".join([x[2] for x in cands[:top_n]]))
    else:
        lines.append("**【🎯 下一交易日备战】** 今日收盘暂无满足水下真实空间≥6%的纯净三剑新股，明日专注守护在持仓位与盘中主板右侧猎手信号。")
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
            em_map=em_map, native_flow=native_hm_map.get(c),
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
            if hold_states.get(c) in ("SW3_WARN_NEAR_STOP", "SW3_VWAP_LOSS_GUARD", "HOLD_DARK_FLOW_VWAP_EXIT", "HOLD_T0_DARK_FLOW_WARN"):
                hold_states[c] = "SAFE_HOLD"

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
        )
        pending_msgs.extend(hunter_msgs)

    # =========================================================================
    # 固定盘后节点（15:00+）：收盘定稿明日 09:26 三线备战清单（与 09:26 竞价秒报构成每日仅 2 次三线推送）
    # =========================================================================
    if is_trading_today and (15 * 60 <= now_hm <= 16 * 60 + 30):
        post_k = f"POST_CLOSE_TOMORROW_V454_{trade_date}"
        if post_k not in sent_map:
            brief = build_post_close_tomorrow_brief_v454(rows_by_code, holdings, qt_map, trade_date, em_map=em_map)
            if brief:
                sent_map[post_k] = now_ts
                pending_msgs.append(brief)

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
