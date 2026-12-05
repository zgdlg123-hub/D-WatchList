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
import v19_3_core_strategy as s2_core

# ==============================================================================
# V19.3 插件驱动双通道盘中守护闹钟 (hold_monitor.py)
# 20人顶级实战投研委员会工程定案（纯中文大白话 · 规则随票走 · 零写死策略阈值）：
# 1) 🏆 四核波段持仓：-4.5%硬止损 + ⚡次日(T+1)14:40跌超-2%压均价下提前速砍 + +3%卖半 + +7%/5天闭环
# 2) 🐉 锁筹真龙首板持仓：-5.2%绝对硬红线(无视一切资金秒砍) + -4.5%软止损 + 达+4.5%锁死+3%利润垫 + 2天快周转
# 3) 🌋 底部蓄势起爆持仓：-6.5%绝对硬红线 + -6.0%软止损 + 盈超+5%后尾盘破10日均线离场 + 最长20天
# 4) 买点播报完全分轨：四核09:45后浅绿低吸 / 锁筹首板09:30~10:00水下企稳吸 / 底部起爆14:35~14:55尾盘稳均价买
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



# ==================== 规则随票走：自动识别持仓归属策略 ====================
def detect_holding_track(h_item, pool_item, row_meta):
    """返回 'SYS2_F05' / 'SYS2_F01' / 'SYS1_QUAD'，严格按买入时锁定的规则守护，绝不互相误杀"""
    ep = (h_item.get("exit_profile") or (pool_item or {}).get("exit_profile") or {})
    if isinstance(ep, dict):
        cid = str(ep.get("cond_id") or "").upper()
        rid = str(ep.get("rule_id") or "").lower()
        if cid == "COND_F01_VCP" or "f01" in rid or "vcp" in rid:
            return "SYS2_F01"
        if cid == "COND_F05_LOCK" or "f05" in rid or "board" in rid:
            return "SYS2_F05"
    sid = str(h_item.get("strategy_id") or (pool_item or {}).get("hold_strategy_id") or "").lower()
    if sid == "sys2_v193":
        s2_ids = list((pool_item or {}).get("sys2_cond_ids") or [])
        if "COND_F01_VCP" in s2_ids and "COND_F05_LOCK" not in s2_ids:
            return "SYS2_F01"
        return "SYS2_F05"
    explicit = str(h_item.get("exit_rule") or (pool_item or {}).get("exit_rule") or "").upper()
    if "F01" in explicit or "VCP" in explicit:
        return "SYS2_F01"
    if "F05" in explicit:
        return "SYS2_F05"
    if not (row_meta or {}).get("sys1_active"):
        s2_ids = list((pool_item or {}).get("sys2_cond_ids") or [])
        if "COND_F01_VCP" in s2_ids and "COND_F05_LOCK" not in s2_ids:
            return "SYS2_F01"
        if "COND_F05_LOCK" in s2_ids:
            return "SYS2_F05"
    return "SYS1_QUAD"


def _clean_cn_msg(txt):
    s = str(txt or "")
    for k, v in [
        ("BIG_RED_SMALL_RED", "大小段双红共振"),
        ("BIG_RED_SMALL_GREEN", "大红小绿回吐"),
        ("BIG_WEAK_SMALL_RED", "大稳小红转强"),
        ("BIG_GREEN_SMALL_GREEN", "大小段共振出逃"),
        ("BIG_GREEN_CAUTION", "大段偏绿流出"),
        ("NEUTRAL_WAIT", "多空均衡"),
        ("OFFLINE", "外挂暂未连续刷新"),
        ("COND_F05_LOCK", "锁筹真龙首板"),
        ("COND_F01_VCP", "底部蓄势起爆"),
        ("F05", "锁筹首板"),
        ("F01", "底部起爆"),
        ("MA10", "10日均线"),
        ("L2", "老王实时资金"),
    ]:
        s = s.replace(k, v)
    return s


def evaluate_holding_v193(h_item, pool_item, row_meta, qt, wash, news_swan, hold_days, now_hm, lw_hist, trade_date, sell_mode="sell7_t5", ma10_live=0.0):
    cost = v98.to_float(h_item.get("hold_cost"), 0.0)
    if cost <= 0 or not qt or qt.get("close", 0) <= 0:
        return None
    code = str(h_item.get("code") or qt.get("code") or "").strip()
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
            "headline": "🦢 持仓突发黑天鹅 · 立刻避险",
            "body": f"命中突发黑天鹅【{news_swan.get('kw', '利空')}】：{news_swan.get('title', '')}。现价 {price:.2f}（盈亏 {pnl:+.1f}%），优先反抽离场！",
        }

    track = detect_holding_track(h_item, pool_item, row_meta)
    intraday_pts = lw_eng.get_intraday_points(lw_hist, code, trade_date)

    # ==================== 轨道 B1/B2：🔷 首板与起爆 V19.3 持仓（直接调用 V19_3_CONFIG 与 V19_3DecisionEngine） ====================
    if track in ("SYS2_F05", "SYS2_F01"):
        cond_id = "COND_F05_LOCK" if track == "SYS2_F05" else "COND_F01_VCP"
        cfg = s2_core.V19_3_CONFIG[cond_id]
        track_cn = "游龙·锁筹首板" if track == "SYS2_F05" else "火山·底部起爆"
        hard_px = round(cost * (1.0 + cfg["hard_stop_pct"] / 100.0), 2)
        soft_px = round(cost * (1.0 + cfg["soft_stop_pct"] / 100.0), 2)

        if is_zt:
            return None

        # 1) 绝对硬止损红线（最高风控权：无视一切资金数据强制秒砍）
        if pnl <= cfg["hard_stop_pct"]:
            return {
                "code": f"{track}_HARD_STOP", "prio": 99,
                "headline": f"🔴 [{track_cn}] 砸穿绝对硬红线({cfg['hard_stop_pct']}%) · 强制秒砍",
                "body": f"现价 {price:.2f} 已砸穿绝对硬止损线 {hard_px:.2f}（当前 {pnl:+.1f}%），无视一切资金数据立刻市价清仓！",
            }

        # 2) 若有老王当日盘中分钟快照流，直接驱动原版 V19_3DecisionEngine
        if intraday_pts:
            dec = s2_core.V19_3DecisionEngine()
            last_res = None
            f05_m = str((h_item.get("exit_profile") or {}).get("f05_exit_mode") or cfg.get("default_exit_mode", "T2_FAST"))
            for pt in intraday_pts:
                snap = s2_core.L2Snapshot(
                    ts_str=str(pt.get("ts") or "09:35"),
                    price=float(pt.get("px") or price),
                    avg_price=float(pt.get("vwap") or price),
                    cum_amt=float(pt.get("amt") or 0.0),
                    cum_dark=float(pt.get("ap") or 0.0),
                    cum_bright=float(pt.get("mp") or 0.0),
                    high=float(pt.get("hi") or price),
                    low=float(pt.get("lo") or price),
                    is_limit_up=bool(pt.get("zt", False)),
                )
                last_res = dec.evaluate_position_exit(
                    code=code, cond_id=cond_id, entry_px=cost, hold_days=hold_days,
                    peak_px_since_entry=peak, snap=snap,
                    ma10=(ma10_live if ma10_live > 0 else None), f05_exit_mode=f05_m,
                )
            if last_res and str(last_res.get("action") or "").startswith(("FORCE_SELL", "SELL_")):
                return {
                    "code": f"{track}_{last_res['action']}", "prio": 94 if "STOP" in last_res["action"] else 88,
                    "headline": f"🟠 [{track_cn}] 触发动态离场信号（{pnl:+.1f}%）",
                    "body": f"现价 {price:.2f}（成本 {cost:.2f}）：{_clean_cn_msg(last_res['reason'])}。",
                }

        # 3) 纯价格 Fail-Safe 铁律兜底
        if pnl <= cfg["soft_stop_pct"]:
            return {
                "code": f"{track}_SOFT_STOP", "prio": 95,
                "headline": f"🔴 [{track_cn}] 跌破止损线({cfg['soft_stop_pct']}%) · 立刻止损",
                "body": f"现价 {price:.2f} 跌破止损线 {soft_px:.2f}（当前 {pnl:+.1f}%），按原版纪律立刻砍仓！",
            }
        if track == "SYS2_F05":
            lock_pct = float(cfg["profit_floor_lock_pct"])
            tp_pct = float(cfg["profit_target_pct"])
            lock_px = round(cost * (1.0 + lock_pct / 100.0), 2)
            max_d = int(cfg["max_hold_days_t2"])
            if peak_pnl >= tp_pct and pnl <= lock_pct:
                return {
                    "code": "SYS2_F05_FLOOR", "prio": 90,
                    "headline": f"🛡️ [{track_cn}] 触及+{lock_pct:g}%保底利润垫 · 锁利清仓",
                    "body": f"曾最高盈 +{peak_pnl:.1f}%，现回落至保底利润垫 {lock_px:.2f}（当前 {pnl:+.1f}%），锁住已到手利润！",
                }
            if hold_days >= max_d and now_hm >= 14 * 60 + 40:
                return {
                    "code": "SYS2_F05_EXPIRE", "prio": 86,
                    "headline": f"⏰ [{track_cn}] 持满第{hold_days}/{max_d}天 · 尾盘快周转清仓",
                    "body": f"已满 2 天快周转周期（现价 {price:.2f} / 盈亏 {pnl:+.1f}%），14:50 前换现金！",
                }
        else:
            arm_pct = float(cfg["swing_profit_arm_pct"])
            max_d = int(cfg["max_hold_days"])
            if peak_pnl >= arm_pct and ma10_live > 0 and price < ma10_live and now_hm >= 14 * 60 + 40:
                return {
                    "code": "SYS2_F01_MA10", "prio": 88,
                    "headline": f"🟠 [{track_cn}] 盈超+5%后尾盘破10日均线({ma10_live:.2f}) · 止盈离场",
                    "body": f"曾最高盈 +{peak_pnl:.1f}%，现价 {price:.2f}（{pnl:+.1f}%）尾盘跌破10日均线 {ma10_live:.2f}，波段止盈落袋！",
                }
            if hold_days >= max_d and now_hm >= 14 * 60 + 40:
                return {
                    "code": "SYS2_F01_T20", "prio": 85,
                    "headline": f"⏰ [{track_cn}] 持满最长{hold_days}/{max_d}天 · 尾盘清仓",
                    "body": f"已持满最长 {max_d} 个交易日（现价 {price:.2f} / 盈亏 {pnl:+.1f}%），14:50 前收官！",
                }
        return None

    # ==================== 轨道 A：🏆 四核波段持仓（直接读取 SYS1_PLUGIN_CONFIG，含 T+1 破位速砍） ====================
    ex = v98.SYS1_PLUGIN_CONFIG["exit"]
    half_px = v98.to_float(h_item.get("hold_half_sell_px"), 0.0)
    half_sold = half_px > 0
    eff_be = round(max(0.01, 2.0 * cost - half_px * 0.998 + cost * 0.002), 2) if half_sold else round(cost * (1.0 + ex["be_pct"] / 100.0), 2)
    stop45 = round(cost * ex["stop_ratio"], 2)
    t1_cut_px = round(cost * (1.0 + ex["t1_early_cut_pct"] / 100.0), 2)
    split30 = round(cost * (1.0 + ex["split_half_pct"] / 100.0), 2)
    tp70 = round(cost * (1.0 + ex["tp_full_pct"] / 100.0), 2)
    lock5 = round(cost * (1.0 + ex["sell10_lock_pct"] / 100.0), 2)
    dd_limit = max(v98.to_float(h_item.get("hold_dd_pct"), 3.5), 5.5 if (row_meta or {}).get("prev_is_zt") else 1.0)
    dd_from_peak = max(0.0, (peak - price) / peak * 100.0) if peak > 0 else 0.0

    pt_hold = str((row_meta or {}).get("pool_type") or "")
    eff_sell = sell_mode
    if sell_mode == "pair_t5":
        eff_sell = "sell10_t5" if pt_hold in ("TU_6L", "XI_4L") else "sell7_t5"
    use_s7 = (eff_sell != "sell10_t5")

    red_tags = list((row_meta or {}).get("bad_red_tags") or [])
    red_reasons = list((row_meta or {}).get("bad_red_reasons") or [])
    has_fatal = bool((row_meta or {}).get("has_fatal_risk", False)) or bool(red_tags)
    is_true_dump = bool(wash and wash.get("is_true_dump"))
    below_vwap = bool(wash and (not wash.get("above_vwap", True)))
    prev_zt = bool((row_meta or {}).get("prev_is_zt", False))

    if (not is_zt) and (((not half_sold) and pnl <= ex["stop_pct"]) or (half_sold and price <= max(stop45, eff_be) and pnl < 0)):
        return {
            "code": "HOLD_HARD_STOP", "prio": 99,
            "headline": f"🔴 [四核波段] 触发{ex['stop_pct']}%硬止损 · 立刻砍仓",
            "body": f"现价 {price:.2f} 跌破硬止损线 {stop45:.2f}（当前 {pnl:+.1f}%），严守保命铁律立刻市价砍仓！",
        }

    # 6年超短实验室唯一全指标胜出升级：买入第1天(T+1) 14:40 后未卖半且跌超-2%压在均价线下 -> 提前速砍！
    if (not is_zt) and (not half_sold) and hold_days == 1 and now_hm >= 14 * 60 + 40 and pnl <= ex["t1_early_cut_pct"] and below_vwap:
        return {
            "code": "HOLD_T1_EARLY_CUT", "prio": 96,
            "headline": f"⚡ [四核波段] 触发次日破位速砍({pnl:+.1f}%) · 尾盘换现金",
            "body": (
                f"买入次日临近尾盘跌超 {ex['t1_early_cut_pct']}%（破 {t1_cut_px:.2f}，现价 {price:.2f}）且压在分时均价下方，说明点火失败！\n"
                f"- 6年全主板实测提前速砍可将最大回撤压低至 -4.8%，14:50 前果断清仓换现金！"
            ),
        }

    if (not is_zt) and (half_sold or peak_pnl >= ex["sell10_arm_be_pct"]) and pnl <= ex["be_pct"]:
        return {
            "code": "HOLD_BE_STOP", "prio": 95,
            "headline": "🛡️ [四核波段] 触及保本底线 · 平盘清仓",
            "body": f"曾最高盈 +{peak_pnl:.1f}%，现价 {price:.2f} 回吐至保本线 {eff_be:.2f}（{pnl:+.1f}%），绝不让盈利变亏损！",
        }

    if (not is_zt) and (has_fatal or is_true_dump) and pnl > ex["be_pct"]:
        parts = list(red_reasons) if red_reasons else ([f"盘面亮红牌【{'/'.join(red_tags)}】"] if red_tags else [])
        if is_true_dump and wash and wash.get("dump_reason"):
            parts.append(f"分时{wash['dump_reason']}")
        why_txt = "；".join(parts) or "盘面出现放量滞涨/派发迹象"
        return {
            "code": "HOLD_PROFIT_WARN", "prio": 88,
            "headline": f"🟠 [四核波段] 浮盈遇派发预警(+{pnl:.1f}%) · 建议先卖半锁利",
            "body": f"现价 {price:.2f} 未破硬止损({stop45:.2f})，但触发：{why_txt}。建议趁高先卖一半锁定利润，余半守保本价 {eff_be:.2f}！",
        }

    if (not is_zt) and (has_fatal or is_true_dump) and pnl <= ex["be_pct"]:
        why_txt = "；".join(red_reasons) if red_reasons else (wash.get("dump_reason") if wash else "盘面派发红牌")
        return {
            "code": "HOLD_WEAK_WARN", "prio": 90,
            "headline": f"🔴 [四核波段] 水下亮红牌({pnl:+.1f}%) · 反抽优先撤",
            "body": f"现价 {price:.2f} 处于浮亏且触发【{why_txt}】，反抽分时均价无力优先离场！",
        }

    if is_zt:
        return None
    if prev_zt and chg >= 0:
        if now_hm >= 14 * 60 + 30 and chg < 4.0:
            return {
                "code": "HOLD_PREV_ZT_TAIL", "prio": 82,
                "headline": f"🟠 [四核波段] 昨涨停14:30未封板 · 兑现落袋({pnl:+.1f}%)",
                "body": f"昨涨停股尾盘未封板（现价 {price:.2f} / 当日 {chg:+.1f}%），按纪律兑现。",
            }
        return None
    if use_s7 and (not half_sold) and pnl >= ex["split_half_pct"]:
        return {
            "code": "HOLD_SELL7_HALF", "prio": 85,
            "headline": f"🎯 [四核波段] 触+{ex['split_half_pct']:g}%卖半线(+{pnl:.1f}%) · 先卖一半",
            "body": f"现价 {price:.2f} 冲破 {split30:.2f}！先卖一半落袋，余半保本线抬至 {eff_be:.2f} 冲 +{ex['tp_full_pct']:g}%({tp70:.2f}) 或第5天清！",
        }
    if use_s7 and half_sold and pnl >= ex["tp_full_pct"]:
        return {
            "code": "HOLD_SELL7_TP7", "prio": 86,
            "headline": f"🔥 [四核波段] 余半触+{ex['tp_full_pct']:g}%全清线(+{pnl:.1f}%) · 吃满收官",
            "body": f"余半底仓冲破 {tp70:.2f}，现价 {price:.2f} 全仓止盈收官！",
        }
    if (not use_s7) and peak_pnl >= ex["sell10_arm_lock_pct"] and pnl <= ex["sell10_lock_pct"]:
        return {
            "code": "HOLD_SELL10_LOCK5", "prio": 86,
            "headline": f"👑 [四核波段] 触+{ex['sell10_lock_pct']:g}%移动锁利(+{pnl:.1f}%) · 落袋清仓",
            "body": f"最高曾盈 +{peak_pnl:.1f}%，现回落至锁利线 {lock5:.2f}，全仓锁利！",
        }
    if peak_pnl >= 8.0 and dd_from_peak >= dd_limit:
        return {
            "code": "HOLD_TRAIL_STOP", "prio": 84,
            "headline": f"🟠 [四核波段] 高位回撤锁利(+{pnl:.1f}%)",
            "body": f"较最高价 {peak:.2f} 回撤 {dd_from_peak:.1f}%，现价 {price:.2f} 锁定利润落袋！",
        }
    if hold_days >= ex["max_hold_days"] and now_hm >= 14 * 60 + 35:
        return {
            "code": "HOLD_T5_CLOSE", "prio": 85,
            "headline": f"⏰ [四核波段] 持满第{hold_days}/{ex['max_hold_days']}天 · 14:50前清仓",
            "body": f"已持满第 {hold_days} 个交易日且未封涨停（现价 {price:.2f} / 盈亏 {pnl:+.1f}%），14:50 前清仓闭环！",
        }
    return None


# ==================== 买点播报轨道 A：🏆 四核波段浅绿低吸 ====================
def evaluate_sys1_t1_buy_v193(row_meta, qt, wash, news_swan, now_hm, g3_gate):
    en = v98.SYS1_PLUGIN_CONFIG["entry"]
    ex = v98.SYS1_PLUGIN_CONFIG["exit"]
    if not (g3_gate or {}).get("allow_open", False):
        return None
    if now_hm < 9 * 60 + 45:
        return None
    if not qt or qt.get("close", 0) <= 0:
        return None
    if news_swan or row_meta.get("is_loss") or row_meta.get("has_fatal_risk") or row_meta.get("bad_red_tags"):
        return None
    # 严守四级串行漏斗：卡片已被否决(REJECT/WAIT_LW)的绝不播报买点！
    s1_card = row_meta.get("sys1_card") or {}
    if s1_card.get("status") in ("REJECT", "WAIT_LW", "MACRO_LOCK"):
        return None
    pt = str(row_meta.get("pool_type") or "")
    if pt not in V19_CORE_POOLS:
        return None

    sig_close = v98.to_float(row_meta.get("signal_close") or qt.get("prev_close"), 0.0)
    if sig_close <= 0:
        return None
    open_p = float(qt.get("open") or qt["close"])
    price = float(qt["close"])
    open_pct = (open_p - sig_close) / sig_close * 100.0
    if open_pct < en["open_min_pct"] or open_pct > en["open_max_pct"]:
        return None

    dip_px = round(sig_close * en["dip_ratio"], 2)
    dip_deep = round(sig_close * en["dip_deep_ratio"], 2)
    stop_line = round(dip_px * ex["stop_ratio"], 2)
    if price < stop_line or (wash and wash.get("is_true_dump")):
        return None

    if price <= dip_px * 1.003:
        if wash and (not wash.get("stopped_falling_3m") or wash.get("vol_ratio_dn_up", 1.0) > 1.35):
            return None
        pos_c = v98.get_v19_position_pct(pt, mode="conservative")
        pos_a = v98.get_v19_position_pct(pt, mode="aggressive")
        tmeta = v98.SYS1_PLUGIN_CONFIG["tier_meta"].get(pt, {})
        eng_cn = f"{tmeta.get('icon', '')}{tmeta.get('cn_name', '四核波段')}"
        vr_txt = f"跌/涨量比 {wash['vol_ratio_dn_up']:.2f}倍" if wash else "盘口平稳"
        return {
            "code": f"SYS1_DIP_{pt}", "prio": 93,
            "headline": f"🟢 [四核波段·{eng_cn}] 浅绿低吸买点触发！",
            "body": (
                f"- 现价 **{price:.2f}** 踩入浅绿低吸区({dip_deep:.2f}~{dip_px:.2f})并缩量拐头（{vr_txt}）\n"
                f"- 建议仓位：稳健 **{pos_c}%** / 激进 **{pos_a}%** ｜ 开盘 {open_pct:+.1f}% 合格\n"
                f"- 买后挂单：硬止损 **{stop_line:.2f}**(-4.5%) ｜ 卖半 **{round(dip_px * 1.03, 2):.2f}**(+3%) ｜ 若次日尾盘跌超-2%压均价下提前速砍"
            ),
        }
    return None


# ==================== 买点播报轨道 B：🔷 首板与起爆 V19.3（锁筹首板早盘吸 / 底部起爆尾盘买） ====================
def evaluate_sys2_buy_v193(pool_item, row_meta, qt, wash, news_swan, now_hm, sh_macro, is_t1_day=True):
    if news_swan or (not qt) or qt.get("close", 0) <= 0:
        return None
    s2_card = (row_meta or {}).get("sys2_card") or {}
    if s2_card.get("status") == "REJECT":
        return None
    hits = pool_item.get("sys2_hits") if isinstance(pool_item.get("sys2_hits"), list) else []
    if not hits:
        return None
    price = float(qt["close"])
    open_p = float(qt.get("open") or price)
    sig_close = v98.to_float(pool_item.get("sys2_signal_close") or hits[0].get("close") or qt.get("prev_close"), 0.0)
    if sig_close <= 0:
        return None
    open_pct = (open_p - sig_close) / sig_close * 100.0

    for h in hits:
        cid = str(h.get("cond_id") or "")
        # 1) 🐉 游龙·锁筹真龙首板：次日 09:30~10:00 开盘-3.5%~+1.5%内，水下-1.5%~-3.2%企稳低吸（25%主仓）
        if cid == "COND_F05_LOCK" and is_t1_day:
            c5 = s2_core.V19_3_CONFIG["COND_F05_LOCK"]
            if not sh_macro.get("f05_gate_ok", False):
                continue
            if not (9 * 60 + 30 <= now_hm <= 10 * 60):
                continue
            if not (c5["open_pct_min"] <= open_pct <= c5["open_pct_max"]):
                continue
            dip_hi = round(sig_close * (1.0 + c5["dip_zone_high"] / 100.0), 2)
            dip_lo = round(sig_close * (1.0 + c5["dip_zone_low"] / 100.0), 2)
            brk_px = round(sig_close * (1.0 + c5["hard_break_pct"] / 100.0), 2)
            hard_stop = round(dip_hi * (1.0 + c5["hard_stop_pct"] / 100.0), 2)
            if price < brk_px or (wash and wash.get("is_true_dump")):
                continue
            if dip_lo <= price <= dip_hi * 1.003:
                if wash and (not wash.get("stopped_falling_3m") or wash.get("vol_ratio_dn_up", 1.0) > 1.35):
                    continue
                slot_p = int(round(c5["slot_weight"] * 100))
                return {
                    "code": "SYS2_F05_DIP_BUY", "prio": 92,
                    "headline": f"🐉 [首板与起爆·锁筹首板] 水下企稳低吸触发({slot_p}%主仓)！",
                    "body": (
                        f"- 现价 **{price:.2f}** 探入水下警戒带({dip_lo:.2f}~{dip_hi:.2f})并缩量止跌拐头（开盘 {open_pct:+.1f}%）\n"
                        f"- 规则：主仓 **{slot_p}%** ｜ 砸穿 **{brk_px:.2f}**(-3.5%) 放弃 ｜ 买后绝对硬红线 **{hard_stop:.2f}**(-5.2%)，涨超+4.5%锁+3%利润垫，2天快周转！"
                    ),
                }

        # 2) 🌋 火山·底部蓄势起爆：当日尾盘 14:35~14:55 站稳分时均价线且主力不派发，轻仓 12.5% 买
        elif cid == "COND_F01_VCP" and (not is_t1_day):
            c1 = s2_core.V19_3_CONFIG["COND_F01_VCP"]
            if not sh_macro.get("f01_gate_ok", False):
                continue
            if not (14 * 60 + 35 <= now_hm <= 14 * 60 + 55):
                continue
            if wash and (wash.get("is_true_dump") or (not wash.get("above_vwap", True))):
                continue
            hard_stop = round(price * (1.0 + c1["hard_stop_pct"] / 100.0), 2)
            slot_p = round(c1["slot_weight"] * 100.0, 1)
            return {
                "code": "SYS2_F01_TAIL_BUY", "prio": 90,
                "headline": f"🌋 [首板与起爆·底部蓄势起爆] 尾盘稳于均价触发({slot_p:g}%轻仓)！",
                "body": (
                    f"- 现价 **{price:.2f}** 尾盘稳于分时均价线上方，满足底部蓄势起爆确认窗\n"
                    f"- 风险平价轻仓 **{slot_p:g}%** ｜ 绝对硬止损 **{hard_stop:.2f}**(-6.5%) ｜ 盈利超+5%后收盘破10日均线离场（最长20天）"
                ),
            }
    return None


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

    sys1_t1_codes, sys2_t1_codes, sys2_t0_f01_codes = [], [], []
    for c, it in pool_by_code.items():
        if c in holdings:
            continue
        if str(it.get("signal_pool") or "") in V19_T1_POOLS and count_trade_days_between(str(it.get("signal_date") or ""), trade_date, idx_map) == 1:
            sys1_t1_codes.append(c)
        if isinstance(it.get("sys2_hits"), list) and it.get("sys2_hits"):
            s2_d = str(it.get("sys2_signal_date") or "")
            gap_s2 = count_trade_days_between(s2_d, trade_date, idx_map)
            if gap_s2 == 1:
                sys2_t1_codes.append(c)
            elif s2_d == trade_date and any(isinstance(h, dict) and h.get("cond_id") == "COND_F01_VCP" for h in it["sys2_hits"]):
                sys2_t0_f01_codes.append(c)

    watch_codes = sorted(set(list(holdings.keys()) + sys1_t1_codes + sys2_t1_codes + sys2_t0_f01_codes))

    mb = data_obj.get("market_breadth") if isinstance(data_obj.get("market_breadth"), dict) else {}
    if sys1_t1_codes or sys2_t1_codes or sys2_t0_f01_codes:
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
    mkt_up_ok = bool((up_r >= 45.0) and (ma3_r >= 45.0) and (now_bj.weekday() != 4))
    nuke_safe = bool(dt_cnt < 25)
    sh_macro["mkt_up_ok"] = mkt_up_ok
    sh_macro["nuke_safe"] = nuke_safe
    sh_macro["f05_gate_ok"] = bool(sh_macro["sh_bull20"] and mkt_up_ok and nuke_safe)
    sh_macro["f01_gate_ok"] = bool(sh_macro["sh_bull20"] and sh_macro["sh_ma60_safe"] and mkt_up_ok and nuke_safe)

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
        print(f"[{now_ts}] 当前无持仓或待买候选且无宏观黑天鹅，巡检静默完成。", flush=True)
        return

    qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in watch_codes]) if watch_codes else {}
    alert_state = load_json(ALERT_STATE_FILE, {})
    if not isinstance(alert_state, dict) or alert_state.get("date") != trade_date:
        alert_state = {"date": trade_date, "sent": {}}
    sent_map = alert_state.setdefault("sent", {})

    pending_msgs = []
    for na in news_alerts:
        if na.get("scope") == "macro" and na.get("kind") == "black_swan":
            dedup_k = f"MACRO_{na.get('id', '')[:24]}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                pending_msgs.append((98, f"⛈️ 宏观突发黑天鹅：{na['title']}", f"- **来源**：{na['source']} {na['time_hm']}\n- **内容**：{na['text']}\n- **应对**：{na['action']}"))

    # 持仓独立分轨巡检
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
        track = detect_holding_track(h_item, pi, rm)
        ma10_live = fetch_stock_ma10_live(c, float(qt["close"])) if track == "SYS2_F01" else 0.0
        res = evaluate_holding_v193(
            h_item, pi, rm, qt, wash, swan_by_code.get(c), h_days, now_hm,
            lw_hist=lw_hist, trade_date=trade_date, sell_mode=SELL_MODE, ma10_live=ma10_live,
        )
        if v98.to_float(h_item.get("hold_peak"), 0.0) > old_peak + 1e-4:
            holdings_dirty = True
        if res:
            dedup_k = f"H_{c}_{res['code']}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                nm = str(h_item.get("name") or qt.get("name") or c)
                pending_msgs.append((res["prio"], f"💼 {nm}({c}) {res['headline']}", res["body"]))

    # 四核波段买点巡检
    if g3_gate.get("allow_open") and sys1_t1_codes and now_hm >= 9 * 60 + 45:
        for c in sys1_t1_codes:
            qt = qt_map.get(v98.code_to_symbol(c))
            rm = rows_by_code.get(c) or {}
            if not qt or not rm:
                continue
            sig_c = v98.to_float(rm.get("signal_close") or qt.get("prev_close"), 0.0)
            dip_px = round(sig_c * v98.SYS1_PLUGIN_CONFIG["entry"]["dip_ratio"], 2) if sig_c > 0 else 0.0
            stop_l = round(dip_px * v98.SYS1_PLUGIN_CONFIG["exit"]["stop_ratio"], 2) if dip_px > 0 else 0.0
            mp_w, ap_w = parse_lw_to_wan(rm.get("lw_mingpan")), parse_lw_to_wan(rm.get("lw_anpan"))
            lw_trap = (mp_w is not None and ap_w is not None and mp_w > 0 and ap_w < 0)
            bars, pre_c = fetch_intraday_bars(c)
            wash = analyze_intraday_v18(
                bars, pre_c or float(qt.get("prev_close") or 0.0),
                dip_px=dip_px, stop_line=stop_l, is_t1_dip=True, lw_trap=lw_trap,
            )
            res = evaluate_sys1_t1_buy_v193(rm, qt, wash, swan_by_code.get(c), now_hm, g3_gate)
            if res:
                dedup_k = f"B1_{c}_{res['code']}"
                if dedup_k not in sent_map:
                    sent_map[dedup_k] = now_ts
                    nm = str(rm.get("name") or qt.get("name") or c)
                    pending_msgs.append((res["prio"], f"🎯 {nm}({c}) {res['headline']}", res["body"]))

    # 首板与起爆买点巡检（早盘锁筹首板 + 尾盘底部起爆）
    for c, is_t1_d in [(x, True) for x in sys2_t1_codes] + [(x, False) for x in sys2_t0_f01_codes]:
        qt = qt_map.get(v98.code_to_symbol(c))
        pi = pool_by_code.get(c) or {}
        rm = rows_by_code.get(c) or {}
        if not qt or not pi:
            continue
        bars, pre_c = fetch_intraday_bars(c)
        wash = analyze_intraday_v18(bars, pre_c or float(qt.get("prev_close") or 0.0), is_t1_dip=is_t1_d)
        res = evaluate_sys2_buy_v193(pi, rm, qt, wash, swan_by_code.get(c), now_hm, sh_macro, is_t1_day=is_t1_d)
        if res:
            dedup_k = f"B2_{c}_{res['code']}"
            if dedup_k not in sent_map:
                sent_map[dedup_k] = now_ts
                nm = str(pi.get("name") or qt.get("name") or c)
                pending_msgs.append((res["prio"], f"🔷 {nm}({c}) {res['headline']}", res["body"]))

    if pending_msgs:
        pending_msgs.sort(key=lambda x: x[0], reverse=True)
        top_title = pending_msgs[0][1] if len(pending_msgs) == 1 else f"🔔 盘中双系统守护提醒（{len(pending_msgs)}条）"
        s1_st = "绿灯可开仓" if g3_gate.get("allow_open") else "红锁管住手"
        s2_st = f"首板{'开' if sh_macro['f05_gate_ok'] else '关'}/起爆{'开' if sh_macro['f01_gate_ok'] else '关'}"
        md_lines = [f"### {top_title}", f"> 时间：{now_ts} ｜ 四核波段开关：{s1_st} ｜ 首板与起爆开关：{s2_st}", ""]
        for _, hd, bd in pending_msgs:
            md_lines.append(f"#### {hd}\n{bd}\n")
        broadcast_alert(top_title, "\n".join(md_lines))
    else:
        print(
            f"[{now_ts}] 双系统巡检完成：持仓 {len(holdings)} 只 / 四核待买 {len(sys1_t1_codes)} 只 / 首板起爆待买 {len(sys2_t1_codes) + len(sys2_t0_f01_codes)} 只，暂无新报警。",
            flush=True,
        )

    if holdings_dirty:
        save_json(HOLDINGS_FILE, holdings)
    save_json(ALERT_STATE_FILE, alert_state)


if __name__ == "__main__":
    main()