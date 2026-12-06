import datetime
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

# ==============================================================================
# V19.0 唯一真源核心底座（20人顶级实战投研委员会 · 真6年1921主板股实测定型）
# 核心升级：
# 1) 四核精准定位（均剔除亏损股/排雷红牌/半年年线压制 ~big_press）：
#    - 👑 SS级 LOW_QI  : 3~4灯 + 2~3图[启] + 量比1.1~2.0x (6年裸K胜率86.5% / PF 6.47)
#    - 🚀 S级  TU_6L   : 6灯全亮 + 2~3图[突] + 量比1.1~2.0x或>=3.0x (胜率76.6% / 卖10 PF 3.53)
#    - 🔥 S级  DI_TO_QI: 3~4灯 + 近5日底接力[启] + 量比1.1~2.0x (胜率77.3% / PF 4.19)
#    - 💧 A级  XI_4L   : 4灯 + 2图[吸] (轻仓补充，胜率64.3% / 卖10 PF 2.15)
# 2) G3 季线宏观总闸 + 满血绿灯广度总闸 + 周一~周四时间红锁（周五禁买）
# 3) 黄金买点高原：-0.5% ~ -0.8% 浅绿低吸（开盘窗 -3.0%~+1.0% · 09:45后拐头）
# 4) 双版本一键切换（稳健3仓 50/35/20 vs 激进2仓 60/45/30），对称卖7/卖10·T+5
# ==============================================================================

SYSTEM_VERSION = "V21.3"
ACTIVE_KEYS = ("突", "吸", "攻")
# V21.3 6年双盲瘦身定版：砍掉拖后腿的 XI_4L / BOX_BREAK / KW_RES，主战聚焦 3 大真王牌
V19_CORE_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI")
V17_CORE_POOLS = V19_CORE_POOLS  # 向下兼容旧版调用
V156_ELITE_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI")
_v17_pure_raw = os.environ.get("V17_PURE_SCAN", "true").strip().lower()
V17_PURE_SCAN = _v17_pure_raw in ("true", "1", "yes", "on", "")
V19_RISK_MODE = os.environ.get("V19_RISK_MODE", "conservative").strip().lower()

# 稳健 / 激进 双版本配置（供前后端及双系统融合层一键切换）
V19_MODE_PROFILES = {
    "conservative": {
        "key": "conservative",
        "name": "🛡️ V21.3 稳健3仓·D2动态顺5日线",
        "max_pos": 3,
        "weights": {"SS": 45, "S": 35, "A": 20},
        "sell_mode": "D2_SPLIT_MA5",
        "dip_ratio": 0.995,       # -0.5% 浅绿最香位
        "dip_deep_ratio": 0.990,  # -1.0% 动态买带下沿
        "chase_max_ratio": 1.010, # +1.0% 温和微红防踏空上限(>1%禁碰)
        "stop_ratio": 0.955,      # -4.5% 走坏秒砍硬损
        "streak_cut_n": 3,
        "desc": "最多3仓·动态买带(-1%~+1%)·走好+3.5%卖半余半保本顺5日线一直拿，走坏破-4.5%/次日-2%压均价/破5日线/红牌秒砍(6年3槽回撤仅-3.2%~-3.5%)",
    },
    "balanced_pair": {
        "key": "balanced_pair",
        "name": "🎯 V21.3 稳健3仓·卖7速砍T5",
        "max_pos": 3,
        "weights": {"SS": 50, "S": 35, "A": 20},
        "sell_mode": "SELL7_T1CUT_T5",
        "dip_ratio": 0.995,
        "dip_deep_ratio": 0.990,
        "chase_max_ratio": 1.010,
        "stop_ratio": 0.955,
        "streak_cut_n": 3,
        "desc": "最多3仓·+3.5%卖半余半保本冲+7%或5天闭环，6年连续全正收益、回撤仅-4.7%",
    },
    "aggressive": {
        "key": "aggressive",
        "name": "🚀 V21.3 激进2仓·D2动态顺5日线",
        "max_pos": 2,
        "weights": {"SS": 50, "S": 50, "A": 25},
        "sell_mode": "D2_SPLIT_MA5",
        "dip_ratio": 0.995,
        "dip_deep_ratio": 0.990,
        "chase_max_ratio": 1.010,
        "stop_ratio": 0.955,
        "streak_cut_n": 3,
        "desc": "最多2仓集中火力(极品重仓50%)·动态买带(-1%~+1%)·D2走好一直拿走坏秒砍，6年零水分+106.1%、胜率72.9%、PF 4.02",
    },
}

POOL_TO_TIER = {
    "LOW_QI": "SS",
    "TU_6L": "S",
    "DI_TO_QI": "S",
    "XI_4L": "WEAK",
    "DRAGON": "SUB_ZT2",
    "KW_RES": "WEAK",
    "BOX_BREAK": "WEAK",
    "GAP_BREAK": "WEAK",
    "COIL_PREP": "PREP",
    "DIAG": "NONE",
}

POOL_MIN_TECH_SCORE = {
    "LOW_QI": 50,
    "TU_6L": 50,
    "DI_TO_QI": 50,
    "XI_4L": 50,
    "KW_RES": 52,
    "BOX_BREAK": 54,
    "GAP_BREAK": 54,
    "DRAGON": 54,
    "COIL_PREP": 46,
}
POOL_MIN_TOTAL_SCORE = {
    "LOW_QI": 56,
    "TU_6L": 56,
    "DI_TO_QI": 56,
    "XI_4L": 56,
    "KW_RES": 60,
    "BOX_BREAK": 60,
    "GAP_BREAK": 60,
    "DRAGON": 65,
    "COIL_PREP": 46,
}
ENGINE_CN = {
    "LOW_QI": "👑SS级·3~4灯启",
    "TU_6L": "🚀S级·6灯强突",
    "DI_TO_QI": "🔥S级·3~4灯底→启",
    "XI_4L": "💧A级·4灯2图吸",
    "KW_RES": "⚡提纯共振(暗盘观察)",
    "BOX_BREAK": "📦箱体倍阳(观察)",
    "GAP_BREAK": "突破缺口",
    "DRAGON": "🐉低位龙头(轻仓观察)",
    "COIL_PREP": "🔭蓄势预备",
    "DIAG": "自选体检",
}

FEATURED_MIN_SCORE = 66
LW_WARN_TRADE_MINS = 60
LW_EXPIRE_TRADE_MINS = 90
TECH_WARN_TRADE_MINS = 45
SCAN_WARN_TRADE_MINS = 60
BREADTH_FREEZE_UP_RATIO = 28.0
BREADTH_FREEZE_DT_CNT = 15
BREADTH_DIVERGE_UP_RATIO = 45.0
RR_WEAK_MOM = 1.20
RR_NORMAL_OK = 0.75
HARD_RES_WARN_PCT = 2.0
EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]
QQ_KLINE_HOSTS = [
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
]
QT_BATCH_HOSTS = [
    "https://qt.gtimg.cn",
    "https://sqt.gtimg.cn",
]
PEER_BENCHMARKS = [
    ("sh000300", "沪深300(精准)"),
    ("sh000905", "中证500(精准)"),
    ("sh000852", "中证1000(精准)"),
]
_TLS = threading.local()
_EM_LOCK = threading.Lock()
_EM_FAILS = 0
_EM_DISABLED = False
_EM_PROBED = False
_ACTIVE_HIS_IDX = 0
_LIVE_EM_HOSTS = []
_LIVE_QQ_HOSTS = list(QQ_KLINE_HOSTS)
_LINK_RR_LOCK = threading.Lock()
_EM_RR_IDX = 0
_QQ_RR_IDX = 0
_QT_RR_IDX = 0
_EM_HOST_ERRS = {}
_QQ_HOST_ERRS = {}
_PEER_LOCK = threading.Lock()
_PEER_LOADED = False
_PEER_CLOSE_MAP = {}
_PEER_NAME_MAP = {sym: nm for sym, nm in PEER_BENCHMARKS}


def get_mode_profile(mode=None):
    k = str(mode or V19_RISK_MODE or "conservative").strip().lower()
    return V19_MODE_PROFILES.get(k, V19_MODE_PROFILES["conservative"])


def get_v19_position_pct(pool, mode="conservative", hit_word=""):
    prof = get_mode_profile(mode)
    tier = POOL_TO_TIER.get(pool, "NONE")
    if tier in prof["weights"]:
        return int(prof["weights"][tier])
    if pool == "DRAGON" and hit_word == "二板副攻":
        return 15
    return 0


def get_recommended_sell_mode(pool, mode="conservative"):
    prof = get_mode_profile(mode)
    sm = prof["sell_mode"]
    if sm == "PAIR_T5":
        return "SELL7_T5" if pool in ("LOW_QI", "DI_TO_QI") else "SELL10_T5"
    return sm


def get_session():
    sess = getattr(_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=64, pool_maxsize=64)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        sess.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Referer": "https://quote.eastmoney.com/",
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        _TLS.session = sess
    return sess


def env_flag(name, default=True):
    val = os.environ.get(name, "").strip().lower()
    if val == "":
        return default
    return val in ("true", "1", "yes", "on")


def to_float(val, default=0.0):
    try:
        if val in ("", None, "-"):
            return default
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def clean_num(v, ndigits=2):
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, ndigits)
    except Exception:
        return None


def _sf(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def get_bj_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def _dt_to_trade_min(dt_bj):
    hm = dt_bj.hour * 60 + dt_bj.minute
    if hm <= 9 * 60 + 30:
        return 0
    if hm <= 11 * 60 + 30:
        return hm - (9 * 60 + 30)
    if hm < 13 * 60:
        return 120
    if hm < 15 * 60:
        return 120 + (hm - 13 * 60)
    return 240


def parse_bj_datetime(ts_val):
    tz_bj = datetime.timezone(datetime.timedelta(hours=8))
    if ts_val is None or ts_val == "":
        return None
    try:
        if isinstance(ts_val, datetime.datetime):
            return ts_val.astimezone(tz_bj) if ts_val.tzinfo else ts_val.replace(tzinfo=tz_bj)
        if isinstance(ts_val, (int, float)):
            sec = float(ts_val) / 1000.0 if float(ts_val) > 1e11 else float(ts_val)
            return datetime.datetime.fromtimestamp(sec, tz=tz_bj)
        s = str(ts_val).strip()
        if s.isdigit():
            sec = float(s) / 1000.0 if len(s) >= 12 else float(s)
            return datetime.datetime.fromtimestamp(sec, tz=tz_bj)
        s = s.replace("Z", "+00:00").replace("/", "-")
        dt = datetime.datetime.fromisoformat(s)
        return dt.astimezone(tz_bj) if dt.tzinfo else dt.replace(tzinfo=tz_bj)
    except Exception:
        return None


def calc_trading_minutes_between(past_ts, now_bj=None):
    if now_bj is None:
        now_bj = get_bj_now()
    dt = parse_bj_datetime(past_ts)
    if dt is None:
        return None
    if dt.date() != now_bj.date():
        return 9999
    return max(0, _dt_to_trade_min(now_bj) - _dt_to_trade_min(dt))


def calc_from_open(now_bj):
    hm = now_bj.hour * 60 + now_bj.minute
    if hm < 9 * 60 + 25 or hm >= 15 * 60:
        return 240
    if hm < 9 * 60 + 30:
        return 0
    if hm <= 11 * 60 + 30:
        return max(1, hm - (9 * 60 + 30))
    if hm < 13 * 60:
        return 120
    return min(240, 120 + (hm - 13 * 60))


def get_time_phase(is_live_intraday, from_open):
    if not is_live_intraday:
        return "AFTER_HOURS"
    if from_open <= 0:
        return "CALL_AUCTION"
    if from_open < 30:
        return "EARLY_BAN"
    if from_open < 210:
        return "INTRADAY"
    return "TAIL_CONFIRM"


def expected_vol_ratio(m):
    if m <= 5:
        r = 0.0325 + 0.0125 * m
    elif m <= 15:
        r = 0.095 + (m - 5) * 0.01
    elif m <= 30:
        r = 0.195 + (m - 15) * 0.007
    elif m <= 60:
        r = 0.30 + (m - 30) * 0.005
    elif m <= 120:
        r = 0.45 + (m - 60) * 0.002833
    elif m <= 180:
        r = 0.62 + (m - 120) * 0.0025
    else:
        r = 0.77 + (m - 180) * 0.003833
    return max(r, 0.045)


def code_to_symbol(code):
    c = str(code).strip()
    if c.startswith(("sh", "sz")):
        return c.lower()
    return f"sh{c}" if c.startswith(("6", "9")) else f"sz{c}"


def symbol_to_secid(symbol):
    code = symbol[2:]
    return f"1.{code}" if symbol.startswith("sh") else f"0.{code}"


def gen_mainboard_symbols():
    """仅生成沪深主板 60xxxx / 00xxxx 股票代码（严格剔除创业板/科创板/北交所）"""
    syms = []
    for r in [(600000, 602000), (603000, 604000), (605000, 606000)]:
        syms.extend(f"sh{i:06d}" for i in range(r[0], r[1]))
    for r in [(1, 1000), (1200, 2000), (2001, 3000), (3000, 4000)]:
        syms.extend(f"sz{i:06d}" for i in range(r[0], r[1]))
    return syms


# ==================== 数据源层（腾讯高可用 + 东财历史探活） ====================
def fetch_qt_batch(symbols):
    global _QT_RR_IDX
    if not symbols:
        return {}
    q_str = ",".join(symbols)
    with _LINK_RR_LOCK:
        st = _QT_RR_IDX % len(QT_BATCH_HOSTS)
        _QT_RR_IDX += 1
    hosts = QT_BATCH_HOSTS[st:] + QT_BATCH_HOSTS[:st]
    text = ""
    sess = get_session()
    for host in hosts:
        try:
            resp = sess.get(f"{host}/q={q_str}", timeout=5.0)
            if resp.status_code == 200 and resp.content:
                text = resp.content.decode("gbk", errors="ignore")
                if text:
                    break
        except Exception:
            continue
    out = {}
    if not text:
        return out
    for line in text.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.replace("v_", "").strip()
        body = right.rstrip('";')
        parts = body.split("~")
        if len(parts) < 48:
            continue
        price = to_float(parts[3])
        prev_c = to_float(parts[4])
        open_p = to_float(parts[5])
        vol = to_float(parts[6])
        high = to_float(parts[33])
        low = to_float(parts[34])
        amt = to_float(parts[37]) * 10000.0
        turnover = to_float(parts[38])
        pe_ttm = to_float(parts[39], default=0.0)
        float_mv = to_float(parts[44])
        pb = to_float(parts[46], default=0.0)
        zt_p = to_float(parts[47])
        dt_p = to_float(parts[48]) if len(parts) > 48 else 0.0
        ts = parts[30] if len(parts) > 30 else ""
        date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 and ts[:8].isdigit() else ""
        if price <= 0 or open_p <= 0 or vol <= 0:
            continue
        if turnover > 0:
            capital = vol / (turnover / 100.0)
        elif float_mv > 0:
            capital = (float_mv * 1e8 / price) / 100.0
        else:
            capital = 1.0
        if float_mv <= 0 and capital > 1.0:
            float_mv = capital * price / 1e6
        out[sym] = {
            "symbol": sym,
            "code": parts[2],
            "name": parts[1],
            "date": date_str,
            "open": open_p,
            "high": high,
            "low": low,
            "close": price,
            "prev_close": prev_c,
            "vol": vol,
            "amount": amt,
            "turnover": turnover,
            "float_mv": float_mv,
            "capital": max(capital, 1.0),
            "zt_price": zt_p,
            "dt_price": dt_p,
            "pe_ttm": round(pe_ttm, 1),
            "pb": round(pb, 2),
            "is_loss": pe_ttm < 0,
            "is_low_val": (0.0 < pe_ttm <= 35.0) and (0.0 < pb <= 3.5),
        }
    return out


def fetch_qq_kline(symbol, days=280, qfq=True):
    global _QQ_RR_IDX
    fq = "qfq" if qfq else ""
    with _LINK_RR_LOCK:
        pool = [h for h in _LIVE_QQ_HOSTS if _QQ_HOST_ERRS.get(h, 0) < 12] or list(QQ_KLINE_HOSTS)
        st = _QQ_RR_IDX % len(pool)
        _QQ_RR_IDX += 1
    ordered = pool[st:] + pool[:st]
    sess = get_session()
    for base in ordered:
        try:
            r = sess.get(f"{base}?param={symbol},day,,,{days},{fq}", timeout=4.5).json()
            node = (r.get("data") or {}).get(symbol) or {}
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
                with _LINK_RR_LOCK:
                    _QQ_HOST_ERRS[base] = 0
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(to_float, row[1:6])
                    if c <= 0:
                        continue
                    est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                    data.append((row[0], o, h, l, c, v, est_amt, np.nan))
                return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            with _LINK_RR_LOCK:
                _QQ_HOST_ERRS[base] = _QQ_HOST_ERRS.get(base, 0) + 1
            continue
    return pd.DataFrame()


def probe_em_once():
    """V21.3 6链路2秒并发探活：东财3路 + 腾讯3路同步测速，死链立刻熔断摘除，活链轮询均摊"""
    global _EM_PROBED, _EM_DISABLED, _LIVE_EM_HOSTS, _LIVE_QQ_HOSTS
    with _EM_LOCK:
        if _EM_PROBED:
            return
        _EM_PROBED = True

    def _p_em(host):
        try:
            r = get_session().get(
                f"{host}/api/qt/stock/kline/get",
                params={"secid": "1.000001", "klt": 101, "fqt": 0, "lmt": 5, "end": "20500101", "fields1": "f1,f2", "fields2": "f51,f53"},
                timeout=2.0,
            ).json()
            return host, bool((r.get("data") or {}).get("klines"))
        except Exception:
            return host, False

    def _p_qq(base):
        try:
            r = get_session().get(f"{base}?param=sh000001,day,,,5,", timeout=2.5).json()
            node = (r.get("data") or {}).get("sh000001") or {}
            return base, bool(node.get("day") or node.get("qfqday"))
        except Exception:
            return base, False

    em_ok, qq_ok = [], []
    with ThreadPoolExecutor(max_workers=6) as ex:
        f_em = [ex.submit(_p_em, h) for h in EM_HIS_HOSTS]
        f_qq = [ex.submit(_p_qq, b) for b in QQ_KLINE_HOSTS]
        for f in f_em:
            h, ok = f.result()
            if ok:
                em_ok.append(h)
        for f in f_qq:
            b, ok = f.result()
            if ok:
                qq_ok.append(b)

    with _LINK_RR_LOCK:
        _LIVE_EM_HOSTS = em_ok
        _LIVE_QQ_HOSTS = qq_ok if qq_ok else list(QQ_KLINE_HOSTS)
    with _EM_LOCK:
        _EM_DISABLED = (len(em_ok) == 0)

    if em_ok:
        print(f"⚡ 6链路并发探活完成：东财活链 {len(em_ok)}/3 + 腾讯活链 {len(_LIVE_QQ_HOSTS)}/3（双源高速轮询）", flush=True)
    else:
        print(f"⚡ 6链路并发探活完成：海外节点东财自动熔断，已开启腾讯 {len(_LIVE_QQ_HOSTS)} 路边缘CDN并发轮询！", flush=True)


def is_em_disabled():
    with _EM_LOCK:
        return bool(_EM_DISABLED)


def fetch_fast_market_breadth():
    """~1秒20线程双域名并发拉取全沪深主板腾讯快照，计算实时真实涨跌广度"""
    all_syms = gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(fetch_qt_batch, batches):
            if res:
                quotes.update(res)
    return calc_market_breadth(quotes)


def preload_peer_benchmarks(days=280):
    global _PEER_LOADED
    with _PEER_LOCK:
        if _PEER_LOADED and days <= 280:
            return
    syms = [s for s, _ in PEER_BENCHMARKS]
    live_qt = fetch_qt_batch(syms)

    def _load_one(sym):
        df = fetch_qq_kline(sym, days=days, qfq=False)
        if df.empty:
            return sym, {}
        q = live_qt.get(sym)
        if q and q.get("date") and q.get("close", 0) > 0:
            qd = q["date"]
            if df["date"].iloc[-1] == qd:
                df.iloc[-1, df.columns.get_loc("close")] = q["close"]
            elif qd > df["date"].iloc[-1]:
                df = pd.concat([df, pd.DataFrame([{
                    "date": qd, "open": q["open"], "high": q["high"],
                    "low": q["low"], "close": q["close"], "vol": q["vol"],
                    "amount": q["amount"], "turn_hist": np.nan,
                }])], ignore_index=True)
        cmap = {d: float(c) for d, c in zip(df["date"], df["close"]) if c > 0}
        return sym, cmap

    ok_cnt = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        for sym, cmap in ex.map(_load_one, syms):
            if cmap:
                _PEER_CLOSE_MAP[sym] = cmap
                ok_cnt += 1
    with _PEER_LOCK:
        _PEER_LOADED = True
    print(f"V19.0 精准市值对标指数就绪：{ok_cnt}/3（days={days}）", flush=True)


def get_peer_benchmark(float_mv, days=280):
    if not _PEER_LOADED:
        preload_peer_benchmarks(days=days)
    mv = float(float_mv or 0.0)
    sym = "sh000300" if mv >= 300.0 else ("sh000905" if mv >= 100.0 else "sh000852")
    if sym in _PEER_CLOSE_MAP:
        return _PEER_NAME_MAP[sym], _PEER_CLOSE_MAP[sym]
    for fallback_sym, nm in PEER_BENCHMARKS:
        if fallback_sym in _PEER_CLOSE_MAP:
            return nm, _PEER_CLOSE_MAP[fallback_sym]
    return "", {}


def fetch_em_industry_maps(days=280):
    probe_em_once()
    preload_peer_benchmarks(days=days)
    return {}


def fetch_em_kline(secid, limit=280, fqt=1):
    global _EM_FAILS, _EM_DISABLED, _EM_RR_IDX
    if _EM_DISABLED:
        return pd.DataFrame()
    with _LINK_RR_LOCK:
        pool = [h for h in (_LIVE_EM_HOSTS or EM_HIS_HOSTS) if _EM_HOST_ERRS.get(h, 0) < 6]
        if not pool:
            with _EM_LOCK:
                _EM_DISABLED = True
            return pd.DataFrame()
        st = _EM_RR_IDX % len(pool)
        _EM_RR_IDX += 1
    ordered = pool[st:] + pool[:st]
    params = {
        "secid": secid, "klt": 101, "fqt": fqt, "lmt": limit, "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    sess = get_session()
    for host in ordered:
        try:
            r = sess.get(f"{host}/api/qt/stock/kline/get", params=params, timeout=3.5).json()
            klines = (r.get("data") or {}).get("klines") or []
            if not klines:
                continue
            rows = []
            for line in klines:
                p = line.split(",")
                if len(p) < 11:
                    continue
                d = p[0]
                o, c, h, l = to_float(p[1]), to_float(p[2]), to_float(p[3]), to_float(p[4])
                v, amt, turn = to_float(p[5]), to_float(p[6]), to_float(p[10])
                if c <= 0:
                    continue
                rows.append((d, o, h, l, c, v, amt, turn))
            if rows:
                with _LINK_RR_LOCK:
                    _EM_HOST_ERRS[host] = 0
                return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            with _LINK_RR_LOCK:
                _EM_HOST_ERRS[host] = _EM_HOST_ERRS.get(host, 0) + 1
            continue
    with _EM_LOCK:
        _EM_FAILS += 1
        if _EM_FAILS >= 6:
            _EM_DISABLED = True
    return pd.DataFrame()


def fetch_daily_kline(symbol, days=280, qfq=True):
    df = fetch_em_kline(symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
    if not df.empty:
        return df, "东财全真+精准宽基", True
    df2 = fetch_qq_kline(symbol, days=days, qfq=qfq)
    return df2, "腾讯全真+精准宽基", False


# ==================== 严格因果数学算子（零未来函数） ====================
def ref(arr, n=1):
    out = np.zeros(len(arr), dtype=bool) if arr.dtype == bool else np.full(len(arr), np.nan, dtype=float)
    if n < len(arr):
        out[n:] = arr[:-n]
    return out


def ma(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).mean().to_numpy()


def rstd(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).std(ddof=1).to_numpy()


def rsum(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).sum().to_numpy()


def hhv(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).max().to_numpy()


def llv(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).min().to_numpy()


def ema(arr, n):
    return pd.Series(arr, dtype=float).ewm(span=n, adjust=False).mean().to_numpy()


def tdx_sma(arr, n, m=1):
    out = np.full(len(arr), np.nan, dtype=float)
    val = np.nan
    for i, x in enumerate(arr):
        if np.isnan(x):
            continue
        val = x if np.isnan(val) else (m * x + (n - m) * val) / n
        out[i] = val
    return out


def cross(a, b):
    return (a > b) & (ref(a, 1) <= ref(b, 1))


def count_cond(cond, n):
    return pd.Series(cond.astype(int)).rolling(n, min_periods=1).sum().to_numpy()


def barslast(cond):
    out = np.full(len(cond), 9999, dtype=int)
    last = -1
    for i, f in enumerate(cond):
        if f:
            last = i
        if last != -1:
            out[i] = i - last
    return out


def valuewhen(cond, arr):
    out = np.full(len(arr), np.nan, dtype=float)
    last = np.nan
    for i in range(len(arr)):
        if cond[i]:
            last = arr[i]
        out[i] = last
    return out


def tdx_filter(cond, n):
    out = np.zeros(len(cond), dtype=bool)
    skip = -1
    for i, f in enumerate(cond):
        if i <= skip:
            continue
        if bool(f):
            out[i] = True
            skip = i + n
    return out


def calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
    """严格因果三角衰减筹码分布：获利比、筹峰集中度(scr)、头顶主峰(peak_up)、脚下底峰承接率(bot_support)"""
    n = len(C)
    start = max(0, n - max(lookback, 220))
    lo = float(np.min(L[start:])) - 0.01
    hi = float(np.max(H[start:])) + 0.01
    if hi <= lo + 1e-6:
        return (
            np.full(n, 50.0, dtype=float),
            np.full(n, 30.0, dtype=float),
            np.full(n, np.nan, dtype=float),
            np.full(n, 30.0, dtype=float),
        )
    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=float)
    winners = np.full(n, 50.0, dtype=float)
    scr = np.full(n, 30.0, dtype=float)
    peak_up = np.full(n, np.nan, dtype=float)
    bot_support = np.full(n, 30.0, dtype=float)
    fallback_t = V / max(cap, 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)
    for i in range(start, n):
        t = t_arr[i]
        chips *= (1.0 - t)
        li, hi_i, ci = L[i], H[i], C[i]
        if hi_i <= li + 1e-6:
            idx = int(np.clip(np.searchsorted(grid, ci), 0, bins - 1))
            chips[idx] += t
        else:
            mid = (O[i] + hi_i + li + ci) / 4.0
            mask = (grid >= li) & (grid <= hi_i)
            if np.any(mask):
                g = grid[mask]
                w = np.where(
                    g <= mid,
                    (g - li) / max(mid - li, 1e-6),
                    (hi_i - g) / max(hi_i - mid, 1e-6),
                )
                w = np.maximum(w, 0.1)
                chips[mask] += t * (w / np.sum(w))
            else:
                idx = int(np.clip(np.searchsorted(grid, mid), 0, bins - 1))
                chips[idx] += t
        tot = np.sum(chips)
        if tot > 0:
            winners[i] = np.sum(chips[grid <= ci]) / tot * 100.0
            cdf = np.cumsum(chips) / tot
            c15 = grid[int(np.clip(np.searchsorted(cdf, 0.15), 0, bins - 1))]
            c85 = grid[int(np.clip(np.searchsorted(cdf, 0.85), 0, bins - 1))]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
            up_m = grid > ci * 1.015
            if np.any(up_m) and (np.sum(chips[up_m]) / tot >= 0.10):
                peak_up[i] = grid[up_m][int(np.argmax(chips[up_m]))]
            bot_m = (grid >= ci * 0.85) & (grid <= ci * 1.015)
            bot_support[i] = np.sum(chips[bot_m]) / tot * 100.0
    return winners, scr, peak_up, bot_support


def build_index_map(sh_quote, days=280):
    probe_em_once()
    df, src, _ = fetch_daily_kline("sh000001", days=days, qfq=False)
    if df.empty:
        return {}, None
    if sh_quote and sh_quote["date"]:
        qd = sh_quote["date"]
        row = {
            "date": qd,
            "open": sh_quote["open"],
            "high": sh_quote["high"],
            "low": sh_quote["low"],
            "close": sh_quote["close"],
            "vol": sh_quote["vol"],
            "amount": sh_quote["amount"] if sh_quote["amount"] > 0 else sh_quote["vol"],
            "turn_hist": np.nan,
        }
        if df["date"].iloc[-1] == qd:
            for k, v in row.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif qd > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    c = df["close"].to_numpy(dtype=float)
    a = df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = df["vol"].to_numpy(dtype=float)
    ma_c20 = ma(c, 20)
    ma_c60 = ma(c, 60)
    ma_a20 = ma(a, 20)
    ma_a5 = ma(a, 5)
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    diverge = valid & ((bull & (~has_vol)) | ((~bull) & has_vol))
    pct = np.where(
        valid,
        (c - ref(c, 1)) / np.maximum(np.nan_to_num(ref(c, 1), nan=0.001), 0.001) * 100.0,
        0.0,
    )
    pct = np.nan_to_num(pct, nan=0.0)
    idx_map = {}
    for i, d in enumerate(df["date"]):
        idx_map[d] = (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
    last_ma20 = round(float(ma_c20[-1]), 2) if not np.isnan(ma_c20[-1]) else round(float(c[-1]), 2)
    last_ma60 = round(float(ma_c60[-1]), 2) if not np.isnan(ma_c60[-1]) else round(float(c[-1]), 2)
    last_info = {
        "date": df["date"].iloc[-1],
        "close": float(c[-1]),
        "ma20": last_ma20,
        "ma60": last_ma60,
        "above20": bool(float(c[-1]) >= last_ma20),
        "above60": bool(float(c[-1]) >= last_ma60),
        "pct": float(pct[-1]),
        "freeze": bool(freeze[-1]),
        "diverge": bool(diverge[-1]),
        "crash": bool(valid[-1] and pct[-1] <= -1.5),
        "src": src,
    }
    return idx_map, last_info


def check_g3_macro_gate(idx_info=None, z1000_close_map=None, market_breadth=None, now_bj=None):
    """
    V19.0 核心宏观总闸（6年牛熊实证通过）：
    1) G3 季线总闸：上证 >= MA20 且 中证1000 >= MA20，且至少其一 >= MA60
    2) 满血绿灯广度：当日主板上涨比例 >= 45% 且 3日均广度 >= 45% 且非分化/非冰点
    3) 时间红锁：周一~周四允许开新仓，周五严禁新开仓
    """
    if now_bj is None:
        now_bj = get_bj_now()
    sh_above20 = bool((idx_info or {}).get("above20", True))
    sh_above60 = bool((idx_info or {}).get("above60", True))

    z_map = z1000_close_map
    if z_map is None:
        if not _PEER_LOADED:
            preload_peer_benchmarks(days=120)
        z_map = _PEER_CLOSE_MAP.get("sh000852") or {}

    z_above20 = sh_above20
    z_above60 = sh_above60
    z_close = z_ma20 = z_ma60 = None
    if isinstance(z_map, dict) and len(z_map) >= 20:
        z_closes = [float(z_map[d]) for d in sorted(z_map.keys()) if float(z_map[d] or 0) > 0]
        if len(z_closes) >= 20:
            z_close = round(z_closes[-1], 2)
            z_ma20 = round(sum(z_closes[-20:]) / 20.0, 2)
            z_above20 = bool(z_close >= z_ma20)
        if len(z_closes) >= 60:
            z_ma60 = round(sum(z_closes[-60:]) / 60.0, 2)
            z_above60 = bool(z_close >= z_ma60)

    g3_ok = bool(sh_above20 and z_above20 and (sh_above60 or z_above60))

    mb = market_breadth or {}
    up_ratio = to_float(mb.get("up_ratio"), 50.0)
    ma3_up = to_float(mb.get("ma3_up_ratio"), up_ratio)
    is_freeze = bool(mb.get("is_freeze", False)) and (up_ratio < 45.0)
    is_diverge = bool(mb.get("is_diverge", False))
    breadth_ok = bool((not is_freeze) and (not is_diverge) and (up_ratio >= 45.0) and (ma3_up >= 45.0))

    # V21.3 6年实证纠偏：锁死“实际买入日=周五”（周四盘后选股+周五盘中买入大亏率高达20%）；
    # 放行“周五盘后/周末选股→下周一买”（6年周一买均益+1.81%、PF 3.67，绝不误杀！）
    hm_now = now_bj.hour * 60 + now_bj.minute
    wd_now = now_bj.weekday()
    is_fri_buy_intraday = (wd_now == 4 and hm_now < 15 * 60)
    is_thu_after_close = (wd_now == 3 and hm_now >= 15 * 60)
    weekday_ok = not (is_fri_buy_intraday or is_thu_after_close)

    reasons = []
    if not sh_above20:
        reasons.append("上证跌破20日线")
    if not z_above20:
        reasons.append("中证1000跌破20日线")
    if sh_above20 and z_above20 and not (sh_above60 or z_above60):
        reasons.append("双指数均在60日季线下方(防熊市死猫跳)")
    if not breadth_ok:
        reasons.append(f"广度未达满血绿灯(涨{up_ratio:.1f}%/3日均{ma3_up:.1f}%)")
    if is_fri_buy_intraday:
        reasons.append("周五盘中禁开新仓(6年实测周五买大亏率20%)")
    elif is_thu_after_close:
        reasons.append("周四盘后对应周五买入(6年实测周五买大亏率20%，暂锁)")

    return {
        "allow_open": bool(g3_ok and breadth_ok and weekday_ok),
        "g3_ok": g3_ok,
        "breadth_ok": breadth_ok,
        "weekday_ok": weekday_ok,
        "sh_above20": sh_above20,
        "sh_above60": sh_above60,
        "z1000_close": z_close,
        "z1000_ma20": z_ma20,
        "z1000_ma60": z_ma60,
        "z1000_above20": z_above20,
        "z1000_above60": z_above60,
        "lock_reasons": reasons,
    }


def calc_dynamic_liq_floor(float_mv):
    """动态流动性门槛：按流通市值缩放，释放20~50亿小盘真龙，严控中盘僵尸股"""
    mv = float(float_mv or 50.0)
    return max(50000000.0, min(150000000.0, mv * 1e8 * 0.015))


def calc_dynamic_turn_cap(float_mv):
    """动态首板/进攻换手上限"""
    mv = float(float_mv or 50.0)
    if mv <= 80.0:
        return 20.0
    if mv <= 200.0:
        return 17.0
    return 14.0


# ==================== V19.0 终极核心算子（零未来函数 · 100%可译通达信） ====================
def compute_v10_series(
    df,
    idx_map,
    peer_close_map,
    peer_name,
    capital,
    is_valid_mb=True,
    is_live_intraday=False,
    from_open=240,
    has_real_amount=False,
    chip_lookback=300,
):
    n = len(df)
    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    V = df["vol"].to_numpy(dtype=float)
    A = df["amount"].to_numpy(dtype=float)
    T_hist = df["turn_hist"].to_numpy(dtype=float)
    dates = df["date"].tolist()
    bars_cnt = np.arange(1, n + 1)
    normal_mb = (bars_cnt >= 60) & bool(is_valid_mb)
    ref_c1 = ref(C, 1)
    zt_price = np.floor(np.nan_to_num(ref_c1) * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    zt = normal_mb & (C >= zt_price - 1e-4) & (np.abs(C - H) < 1e-4) & (zt_price > 0)
    zt_cnt5 = count_cond(zt, 5)
    board_cnt = np.zeros(n, dtype=int)
    for k in range(n):
        if bool(zt[k]):
            board_cnt[k] = (board_cnt[k - 1] + 1) if k > 0 else 1
    touch_fail = normal_mb & (H >= zt_price - 1e-4) & (C < zt_price - 1e-4) & (zt_price > 0)
    amp_diff = np.maximum(H - L, 0.001)
    pct = (C - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    open_pct = (O - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    intraday_arr = np.zeros(n, dtype=bool)
    intraday_arr[-1] = bool(is_live_intraday)
    auction_arr = intraday_arr & (from_open <= 0)
    early_arr = intraday_arr & (from_open > 0) & (from_open < 30)
    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    ratio_turn = max(ratio, 0.22) if (is_live_intraday and from_open < 30) else ratio
    est_vol = np.where(intraday_arr, V / ratio, V)
    est_amt = np.where(intraday_arr, A / ratio, A)
    mine_vol_stable = (~intraday_arr) | (from_open >= 30)
    xi_vol_ready = (~intraday_arr) | (from_open >= 10)
    ma_v5 = ma(V, 5)
    ma_v20 = ma(V, 20)
    ref_mav5 = ref(ma_v5, 1)
    steady_vol = np.where(early_arr | auction_arr, np.where(np.isnan(ref_mav5), V, ref_mav5), est_vol)
    liq15 = zt | (est_amt >= 150000000.0)
    liq10 = zt | (est_amt >= 100000000.0)
    liq08 = zt | (est_amt >= 80000000.0)
    low_price_mine = C < 2.2

    idx_valid = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[0] for d in dates], dtype=bool)
    mkt_freeze = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[1] for d in dates], dtype=bool)
    mkt_diverge = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[2] for d in dates], dtype=bool)
    idx_pct = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[3] for d in dates], dtype=float)
    idx_c_raw = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[4] for d in dates], dtype=float)
    idx_c = pd.Series(idx_c_raw).ffill().bfill().to_numpy(dtype=float)
    if peer_close_map:
        peer_raw = np.array([peer_close_map.get(d, np.nan) for d in dates], dtype=float)
        peer_c = pd.Series(peer_raw).ffill(limit=3).to_numpy(dtype=float)
        peer_valid = (
            (~np.isnan(peer_c)) & (peer_c > 0)
            & (~np.isnan(ref(peer_c, 1))) & (np.nan_to_num(ref(peer_c, 1)) > 0)
            & (~np.isnan(ref(peer_c, 5))) & (np.nan_to_num(ref(peer_c, 5)) > 0)
            & (~np.isnan(ref(peer_c, 20))) & (np.nan_to_num(ref(peer_c, 20)) > 0)
        )
        peer_pct = np.where(
            peer_valid,
            (peer_c - ref(peer_c, 1)) / np.maximum(np.nan_to_num(ref(peer_c, 1), nan=0.001), 0.001) * 100.0,
            idx_pct,
        )
    else:
        peer_c = idx_c.copy()
        peer_valid = idx_valid.copy()
        peer_pct = idx_pct.copy()
        peer_name = "上证基准"

    r_i = np.nan_to_num(pct / 100.0, nan=0.0)
    r_m = np.nan_to_num(peer_pct / 100.0, nan=0.0)
    s_ri = pd.Series(r_i, dtype=float)
    s_rm = pd.Series(r_m, dtype=float)
    cov20 = s_ri.rolling(20, min_periods=10).cov(s_rm).to_numpy()
    var20 = s_rm.rolling(20, min_periods=10).var().to_numpy()
    raw_beta = np.where((~np.isnan(var20)) & (var20 > 1e-7), cov20 / np.maximum(var20, 1e-7), 1.0)
    beta20_raw = np.clip(np.nan_to_num(raw_beta, nan=1.0), 0.35, 2.20)
    beta20 = np.nan_to_num(ref(beta20_raw, 1), nan=1.0)
    alpha_id = (r_i - beta20 * r_m) * 100.0
    alpha_day = pct - idx_pct
    is_peer_dn_b = peer_valid & (peer_pct <= -0.15)
    dn_cnt25 = pd.Series(is_peer_dn_b.astype(float)).rolling(25, min_periods=1).sum().to_numpy()
    dn_ri25 = pd.Series(np.where(is_peer_dn_b, np.nan_to_num(pct, nan=0.0), 0.0), dtype=float).rolling(25, min_periods=1).sum().to_numpy()
    dn_rm25 = pd.Series(np.where(is_peer_dn_b, np.nan_to_num(peer_pct, nan=0.0), 0.0), dtype=float).rolling(25, min_periods=1).sum().to_numpy()
    raw_db = np.where((dn_cnt25 >= 3.0) & (dn_rm25 < -0.5), dn_ri25 / np.minimum(dn_rm25, -0.5), beta20_raw)
    down_beta20 = np.clip(np.nan_to_num(ref(raw_db, 1), nan=1.0), -0.5, 2.2)
    pan_ratio = np.where(idx_valid & (idx_c > 0), C / np.maximum(idx_c, 0.001) * 1000.0, 1.0)
    peer_ratio = np.where(peer_valid & (peer_c > 0), C / np.maximum(peer_c, 0.001) * 1000.0, pan_ratio)
    rs_pan = (pan_ratio / np.maximum(np.nan_to_num(ma(pan_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    rs_peer = (peer_ratio / np.maximum(np.nan_to_num(ma(peer_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    ref_pc5 = ref(peer_c, 5)
    rs_peer5 = np.where(
        peer_valid & (np.nan_to_num(ref_pc5, nan=0.0) > 0),
        (C / np.maximum(np.nan_to_num(ref(C, 5), nan=1.0), 0.001) - peer_c / np.maximum(np.nan_to_num(ref_pc5, nan=1.0), 0.001)) * 100.0,
        0.0,
    )
    is_peer_dn = peer_valid & (peer_pct <= -0.20)
    dn_excess = np.where(is_peer_dn, pct - peer_pct, 0.0)
    dn_cnt15 = pd.Series(is_peer_dn.astype(float)).rolling(15, min_periods=1).sum().to_numpy()
    dn_sum15 = pd.Series(dn_excess, dtype=float).rolling(15, min_periods=1).sum().to_numpy()
    down_res15 = np.nan_to_num(np.where(dn_cnt15 >= 2.0, dn_sum15 / np.maximum(dn_cnt15, 1.0), rs_peer5 / 3.0), nan=0.0)
    not_lag = (pct >= np.minimum(idx_pct, 2.5) - 0.6) & (
        (peer_pct <= 2.0) | (pct >= np.minimum(peer_pct, 5.0) * 0.45)
    )
    sys_crash = (idx_valid & (idx_pct <= -1.5)) | (peer_valid & (peer_pct <= -2.0))
    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (H + L + O + C) / 4.0)
    hold_rate = (C - L) / amp_diff
    vwap_hold = np.where(has_real_amount, C >= vwap, (C >= vwap) & (hold_rate >= 0.60))
    tp = (H + L + C * 2.0) / 4.0
    rel_vol = np.minimum(steady_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001), 4.0)
    c20_raw = rsum(tp * rel_vol, 20) / np.maximum(np.nan_to_num(rsum(rel_vol, 20), nan=0.001), 0.001)
    cost20 = np.where((bars_cnt >= 20) & (~np.isnan(c20_raw)), c20_raw, C)
    c60_raw = rsum(tp * rel_vol, 60) / np.maximum(np.nan_to_num(rsum(rel_vol, 60), nan=0.001), 0.001)
    cost60 = np.where((bars_cnt >= 60) & (~np.isnan(c60_raw)), c60_raw, cost20)
    cost_ratio = C / np.maximum(np.nan_to_num(cost60, nan=0.001), 0.001)
    bbi = (ma(C, 3) + ma(C, 6) + ma(C, 12) + ma(C, 24)) / 4.0
    ma5, ma10, ma20, ma60 = ma(C, 5), ma(C, 10), ma(C, 20), ma(C, 60)
    m120 = np.where(bars_cnt >= 120, np.nan_to_num(ma(C, 120), nan=0.0), 0.0)
    m250 = np.where(bars_cnt >= 250, np.nan_to_num(ma(C, 250), nan=0.0), 0.0)
    eh25 = ema(ema(H, 25), 25)
    el25 = ema(ema(L, 25), 25)
    up_rail = eh25 + (eh25 - el25)
    dn_rail = el25 - (eh25 - el25)
    h250 = pd.Series(H, dtype=float).rolling(250, min_periods=60).max().to_numpy()
    l250 = pd.Series(L, dtype=float).rolling(250, min_periods=60).min().to_numpy()
    pos_250 = np.clip(np.nan_to_num((C - l250) / np.maximum(h250 - l250, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    ma_hi4 = np.maximum(np.maximum(ma5, ma10), np.maximum(ma20, ma60))
    ma_lo4 = np.minimum(np.minimum(ma5, ma10), np.minimum(ma20, ma60))
    ma_glue = np.nan_to_num((ma_hi4 - ma_lo4) / np.maximum(np.nan_to_num(ma60, nan=0.001), 0.001) * 100.0, nan=20.0)
    t_hist_est = T_hist.copy()
    if is_live_intraday and (not np.isnan(t_hist_est[-1])) and (not zt[-1]):
        t_hist_est[-1] = t_hist_est[-1] / ratio_turn
    winner, scr, chip_up, bot_support = calc_chip_metrics(
        O, H, L, C, est_vol, capital, turn_hist=t_hist_est, lookback=chip_lookback, bins=160
    )
    win_chg = winner - ref(winner, 1)
    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr5 = ma(tr1, 5)
    atr14 = ma(tr1, 14)
    atr20 = ma(tr1, 20)
    atr_y = np.where(bars_cnt >= 15, ref(atr14, 1), ref(H - L, 1))
    vol_rate = atr14 / np.maximum(C, 0.01) * 100.0
    dev5 = (C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01)
    upper_shd = (H - np.maximum(O, C)) / amp_diff
    lower_shd = (np.minimum(O, C) - L) / amp_diff
    atr_pct = np.nan_to_num(vol_rate, nan=3.0)
    cross_prev_h = C > np.nan_to_num(ref(H, 1), nan=999999.0)
    weak_bar = (C < O) | (upper_shd >= 0.35) | (~vwap_hold) | (pct < 3.0)
    llv60 = llv(L, 60)
    gain60 = (C - llv60) / np.maximum(np.nan_to_num(llv60, nan=0.001), 0.001) * 100.0
    vr5 = est_vol / np.maximum(np.nan_to_num(ref_mav5, nan=0.001), 0.001)
    vr20 = est_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001)
    real_turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, V / max(capital, 1.0) * 100.0)
    turn = np.where(intraday_arr, real_turn / ratio_turn, real_turn)
    avg_t20 = np.nan_to_num(ref(ma(real_turn, 20), 1), nan=3.0)
    rel_t_boom = mine_vol_stable & (avg_t20 < 3.5) & (turn >= np.maximum(avg_t20 * 3.2, 5.5))
    h10 = hhv(H, 10)
    h20, h60, h120 = hhv(H, 20), hhv(H, 60), hhv(H, 120)
    l20 = llv(L, 20)
    ref_h10 = ref(h10, 1)
    ref_h20 = ref(h20, 1)
    llv10_safe = np.maximum(np.nan_to_num(llv(L, 10), nan=0.001), 0.001)
    box_amp10 = (h10 - llv(L, 10)) / llv10_safe * 100.0
    box_amp20 = (h20 - l20) / np.maximum(np.nan_to_num(l20, nan=0.001), 0.001) * 100.0
    box_pos20 = np.clip(np.nan_to_num((C - l20) / np.maximum(h20 - l20, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    box_amp20_q35 = pd.Series(box_amp20, dtype=float).rolling(120, min_periods=30).quantile(0.35).to_numpy()
    vcr = np.nan_to_num(atr5 / np.maximum(np.nan_to_num(atr20, nan=0.01), 0.01), nan=1.0)
    bb_w = 2.0 * rstd(C, 20)
    squeeze = bb_w <= 1.65 * atr20
    amp_q35 = pd.Series(box_amp10, dtype=float).rolling(120, min_periods=30).quantile(0.35).to_numpy()
    vol_dry = ma_v5 <= np.maximum(np.nan_to_num(ma_v20, nan=1.0), 1.0) * 0.82
    vcp_tight = (vcr <= 0.78) & ((box_amp10 <= np.maximum(np.nan_to_num(amp_q35, nan=16.0), 10.0)) | (box_amp10 <= 16.0))
    vcp_dot = vcp_tight | (squeeze & vol_dry)
    vcp_coil = ref(count_cond(vcp_tight | squeeze, 10) >= 4, 1) & (ref(count_cond(vol_dry, 10), 1) >= 2)
    vcp_bo = vcp_coil & (C > ref_h10) & (bb_w >= ref(bb_w, 1) * 0.98)
    dc = np.nan_to_num(C - ref_c1, nan=0.0)
    path10 = rsum(np.abs(dc), 10)
    er10 = np.clip(
        np.nan_to_num(np.where(path10 > 1e-6, (C - ref(C, 10)) / np.maximum(path10, 1e-6), 0.0), nan=0.0),
        -1.0,
        1.0,
    )
    base_def = np.where(C > bbi + 1.8 * atr14, np.maximum(bbi, hhv(C, 5) - 1.8 * atr14), bbi)
    today_def = np.where(ref_c1 >= ref(bbi, 1), ref(base_def, 1), ref(L, 1))
    tom_def = np.where(C >= bbi, base_def, L)
    today_def_final = np.where((open_pct >= 4.0) & vwap_hold, np.maximum(today_def, np.minimum(O, vwap)), today_def)
    big_press = (
        ((m120 > C) & (m120 < ref(m120, 5)) & ((m120 - C) < atr14 * 1.2))
        | ((m250 > C) & (m250 < ref(m250, 5)) & ((m250 - C) < atr14 * 1.2))
    )

    def min_above(arrays, thresh):
        res = np.full(n, 999999.0, dtype=float)
        for arr in arrays:
            a_clean = np.nan_to_num(arr, nan=-1.0)
            cand = np.where(a_clean > thresh, a_clean, 999999.0)
            res = np.minimum(res, cand)
        return res

    gap_res = np.full(n, np.nan, dtype=float)
    active_gaps = []
    for k in range(1, n):
        if H[k] < L[k - 1] * 0.997:
            active_gaps.append((L[k - 1], k))
        if active_gaps:
            active_gaps = [(gp, idx) for gp, idx in active_gaps if H[k] < gp and (k - idx) <= 60]
            if active_gaps:
                gap_res[k] = min(gp for gp, _ in active_gaps)
    t_hard = min_above(
        [ref(m120, 1), ref(m250, 1), ref(h60, 1), ref(h120, 1), ref(chip_up, 1), ref(gap_res, 1)],
        ref_c1 * 1.018,
    )
    t_soft = min_above(
        [ref(ma60, 1), ref_h20, ref(cost60, 1)],
        ref_c1 + np.maximum(np.nan_to_num(atr_y, nan=0.0) * 0.85, ref_c1 * 0.038),
    )
    t_real_res = np.minimum(t_hard, t_soft)
    today_res = np.where(
        t_real_res < 900000.0,
        t_real_res,
        np.maximum(2.0 * ref((H + L + C) / 3.0, 1) - ref(L, 1), ref_c1 + np.maximum(np.nan_to_num(atr_y, nan=0.0) * 1.25, ref_c1 * 0.045)),
    )
    m_hard_tight = min_above([m120, m250, h60, h120, chip_up, gap_res], C * 1.005)
    m_hard = min_above([m120, m250, h60, h120, chip_up, gap_res], C * 1.018)
    m_soft = min_above([ma60, h20, cost60], C + np.maximum(np.nan_to_num(atr14, nan=0.0) * 0.85, C * 0.038))
    m_real_res = np.minimum(m_hard, m_soft)
    res_is_hard = (m_hard < 900000.0) & (m_hard <= m_soft + 1e-4)
    hard_res = np.where(m_hard_tight < 900000.0, m_hard_tight, np.nan)
    hard_dist_pct = np.where(~np.isnan(hard_res), (hard_res - C) / np.maximum(C, 0.001) * 100.0, 99.0)
    tom_res = np.where(
        m_real_res < 900000.0,
        m_real_res,
        np.maximum(2.0 * (H + L + C) / 3.0 - L, C + np.maximum(np.nan_to_num(atr14, nan=0.0) * 1.25, C * 0.045)),
    )

    # ================= 六灯排座体检仪 =================
    diff = ema(C, 8) - ema(C, 13)
    dea = ema(diff, 5)
    rsv = (C - llv(L, 8)) / np.maximum(np.nan_to_num(hhv(H, 8) - llv(L, 8), nan=0.001), 0.001) * 100.0
    k1 = tdx_sma(rsv, 3, 1)
    d1 = tdx_sma(k1, 3, 1)
    high_open_dump = normal_mb & (~zt) & (open_pct >= 3.5) & (C < vwap) & ((H - C) / np.maximum(H, 0.001) >= 0.025)
    l1 = C >= ma60
    l2 = C >= bbi
    good_vol = (C > O) & vwap_hold & (real_turn < 15.0) & (turn < 15.0) & (upper_shd < 0.35) & (early_arr | (vr5 < 6.0))
    vol_hot = (~zt) & (
        (real_turn >= 18.0)
        | (early_arr & (real_turn >= 10.0))
        | (mine_vol_stable & ((turn >= 20.0) | ((vr5 >= 4.0) & (~good_vol))))
    )
    vol_shrink = xi_vol_ready & liq10 & (~vol_hot) & (vr20 < 0.85)
    l3 = liq10 & (~vol_hot) & (~vol_shrink)
    l4 = zt | ((C >= vwap) & (upper_shd < 0.40) & (L >= ref_c1 * 0.96) & (~high_open_dump))
    l5 = diff >= dea
    l6 = k1 >= d1
    lights = l1.astype(int) + l2.astype(int) + l3.astype(int) + l4.astype(int) + l5.astype(int) + l6.astype(int)

    # ================= 日线估算资金流 =================
    pos_flow = np.where(H > L, ((C - L) - (H - C)) / amp_diff, np.where(C >= ref_c1, 1.0, -1.0))
    vwap_flow = np.where(H > L, np.clip((C - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(C >= ref_c1, 1.0, -1.0))
    net_flow = pos_flow * 0.6 + vwap_flow * 0.4
    zj_raw = rsum(net_flow * est_vol, 10) / np.maximum(np.nan_to_num(rsum(est_vol, 10), nan=1.0), 1.0) * 100.0
    zj_flow = ema(np.nan_to_num(zj_raw, nan=0.0), 3)
    zj_ma = ema(zj_flow, 8)

    # ================= 提纯排雷底座 =================
    eff_brk_bar = (C < O) & ((pct <= -2.0) | ((C < bbi * 0.982) & (vr5 >= 1.35)))
    brk = normal_mb & (
        (cross(bbi, C) & eff_brk_bar)
        | ((ref_c1 >= ref(bbi, 1)) & (ref_c1 >= today_def) & (C < today_def) & eff_brk_bar)
    )
    auction_nuke = auction_arr & (ref_c1 >= ref(bbi, 1)) & (open_pct <= -3.5)
    nuke = normal_mb & (((ref_c1 >= ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)) | auction_nuke)
    good_bomb = touch_fail & vwap_hold & ((H - C) / np.maximum(H, 0.001) < 0.035) & (turn < 22.0) & (gain60 < 50.0)
    bad_bomb = touch_fail & (~good_bomb)
    ho_brk = normal_mb & (~zt) & (~touch_fail) & (open_pct >= 4.0) & (C < O) & (C < vwap)
    fake_bo = normal_mb & (~zt) & (~touch_fail) & (H > today_res * 1.005) & (C < today_res) & (C < vwap)
    gain3 = (C - ref(C, 3)) / np.maximum(np.nan_to_num(ref(C, 3), nan=0.001), 0.001) * 100.0
    turn3 = rsum(turn, 3)
    rel_stag3 = (
        (avg_t20 < 4.5) & ((winner >= 70.0) | (gain60 >= 30.0))
        & (turn3 >= np.maximum(avg_t20 * 7.5, 18.0)) & (gain3 < 3.5)
    )
    stag3 = normal_mb & (~zt) & mine_vol_stable & (((turn3 >= 40.0) & (gain3 < 5.0)) | rel_stag3)
    div1 = mine_vol_stable & ((turn >= 20.0) | rel_t_boom) & ((C < O) | (upper_shd >= 0.38) | (pct < 3.0))
    div2 = mine_vol_stable & (
        (((H - L) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0 >= 4.5)
         & (upper_shd >= 0.48) & (C < vwap) & (vr5 >= 1.5))
        | ((C < O) & (pct <= -2.5) & (est_vol >= ref(V, 1) * 1.4) & (C < vwap))
    )
    mine_pos_ok = (winner >= 35.0) | (pos_250 >= 35.0)
    mine_core = normal_mb & (~zt) & (~touch_fail) & mine_pos_ok & (
        high_open_dump | ((L <= ref_c1 * 0.955) & (turn >= 15.0)) | div1 | div2
    )
    mine_all = stag3 | mine_core | ((ho_brk | fake_bo) & (winner >= 60.0) & (vr5 >= 1.25))
    bleed = (
        normal_mb & (~zt)
        & (count_cond((C < vwap) & ((C < ref_c1) | (C < O)), 3) == 3)
        & (C < ma5) & (ma5 < ref(ma5, 1)) & (C < ref(C, 3) * 0.985) & (~brk)
    )
    high_win_dump = normal_mb & (~zt) & (~touch_fail) & (winner >= 90.0) & weak_bar & (
        (real_turn >= 15.0)
        | (mine_vol_stable & ((turn >= 16.0) | ((turn >= 12.0) & (upper_shd >= 0.38)) | rel_t_boom))
    )
    p_rush = (
        (H >= today_res * 0.992) & ((H - C) / np.maximum(H, 0.001) >= 0.020)
        & ((upper_shd >= 0.40) | (C < vwap)) & ((~intraday_arr) | (from_open < 30) | (est_vol >= ref_mav5 * 1.15))
    )
    p_vol = mine_vol_stable & (H / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) >= 1.045) & (C < vwap) & (est_vol >= ref_mav5 * 1.4)
    touch_sell = normal_mb & (~zt) & (~touch_fail) & (p_rush | p_vol)
    reduce = normal_mb & (
        (cross(ma5, C) & (lights <= 3))
        | ((ref(lights.astype(float), 1) >= 5) & (lights <= 3) & (C < ref_c1))
    )
    stop_dist = np.maximum(
        (C - tom_def) / np.maximum(C, 0.001) * 100.0,
        np.minimum(np.maximum(np.nan_to_num(vol_rate, nan=2.5) * 1.10, 2.5), 4.5),
    )
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)
    pre_bad_core = brk | mine_all | high_win_dump | nuke | bad_bomb
    bars_since_bad = barslast(pre_bad_core)

    # ================= 图 1：主图关键词 =================
    strong_gene = count_cond(zt | ((pct >= 4.0) & (vr5 >= 1.25) & vwap_hold), 8) >= 1
    yang_days = barslast(~((C >= O) & (C > ref_c1)))
    ma5_safe = np.maximum(np.nan_to_num(ma5, nan=0.001), 0.001)
    tie60 = (C >= ma60 * 0.92) & (C <= ma60 * 1.10) & (np.abs(C - ma5) / ma5_safe <= 0.06)
    box_coil = ref(count_cond(tie60, 10) >= 7, 1) & (ref(box_amp10, 1) <= 22.0) & (ma60 >= ref(ma60, 10) * 0.985)
    xi_clean = (
        normal_mb & (H > L) & (C >= 2.2) & (~mkt_freeze) & (~sys_crash)
        & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~touch_sell) & (~high_win_dump)
    )
    base_clean = xi_clean & (~reduce)
    di_raw = (
        normal_mb & (C >= 2.2) & (~zt) & (winner <= 25.0) & (pos_250 <= 45.0)
        & (C <= ma60 * 0.99) & ((C <= dn_rail * 1.03) | (dev5 <= -1.1) | (box_pos20 <= 22.0))
        & (pct >= -4.8) & ((C >= O) | (lower_shd >= 0.28) | (vr5 <= 0.95))
    )
    m_di = tdx_filter(di_raw, 5)
    m_prev_di5 = ref(count_cond(m_di, 5) >= 1, 1)
    tu_raw = (
        base_clean & liq10 & l2 & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 3) & (real_turn < 8.0) & (turn < 8.0) & (~big_press)
        & box_coil & (C > ref_h10) & (C >= ma60) & (C > O) & vwap_hold
        & (pct >= 3.8) & (pct <= 7.5) & (upper_shd < 0.30) & (dev5 >= 1.15)
        & (vr5 >= 1.65) & (early_arr | (vr5 <= 6.0))
        & (winner >= 45.0) & (winner <= 94.0) & (gain60 < 45.0) & (H < up_rail * 1.02)
    )
    gong_raw = (
        base_clean & liq15 & l1 & l2 & l4 & (l5 | l6) & (lights >= 5) & (~vol_hot)
        & (scr <= 15.0) & (pos_250 >= 45.0) & (bars_since_bad >= 10) & (C >= cost20) & (~big_press)
        & (C > ref_c1) & (C > O) & (upper_shd < 0.30)
        & (pct >= 4.5) & (pct <= 7.5) & not_lag & (vr5 >= 2.25) & (early_arr | (vr5 <= 5.8))
        & (turn < 7.8) & (winner >= 50.0) & (winner <= 88.0) & (H < up_rail * 1.02)
        & (gain60 < 60.0) & (dev5 >= 1.35) & (dev5 <= 2.35) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & l1 & l2 & l4 & (lights >= 4) & (~vol_hot) & (bars_since_bad >= 5)
        & (ma10 >= ma20) & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4)
        & (pct >= 0.6) & (pct <= 3.8) & (upper_shd < 0.28) & (L >= ref_c1 * 0.985)
        & (vr5 >= 1.12) & (early_arr | (vr5 <= 3.2)) & (turn < 7.0)
        & (winner >= 62.0) & (winner <= 90.0) & (scr <= 15.5)
        & (H < up_rail * 1.01) & (dev5 >= 0.65) & (dev5 <= 2.20) & (gain60 < 55.0) & (~tu_raw) & (~gong_raw)
    )
    xi_raw = (
        xi_clean & xi_vol_ready & liq08 & l1 & l2 & (lights >= 4) & (~vol_hot) & (~big_press) & strong_gene
        & (bars_since_bad >= 3) & (pos_250 >= 32.0) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 8.0)
        & (net_flow >= -0.10) & (est_vol < ref(V, 1) * 0.88) & (vr5 <= 1.85)
        & (turn >= 2.5) & (turn <= 8.0) & (scr <= 15.0) & (winner >= 70.0) & (winner <= 90.0) & (gain60 < 65.0)
        & (dev5 >= 0.25) & ((L <= ma5 * 1.02) | (L <= dn_rail * 1.01)) & ((C >= O) | (hold_rate >= 0.48))
        & (pct >= -3.2) & (pct <= 1.8) & (~tu_raw) & (~gong_raw) & (~tui_raw)
    )
    m_tu = tdx_filter(tu_raw, 5)
    m_gong = tdx_filter(gong_raw, 3) & (~m_tu)
    m_tui = tdx_filter(tui_raw, 4) & (~(m_tu | m_gong))
    m_xi = tdx_filter(xi_raw, 3) & (~(m_tu | m_gong | m_tui))
    m_right = m_tu | m_gong | m_tui | m_xi

    has_bot_env = (pos_250 <= 55.0) & (gain60 < 35.0) & (winner <= 70.0) & (scr <= 15.0) & (
        ((lights >= 3) & (lights <= 4)) | (m_prev_di5 & (lights >= 3))
    )
    qi_pct_ok = np.where(m_prev_di5, pct >= 3.6, pct >= 4.0) & (pct <= 9.5)
    qi_raw = (
        normal_mb & (~brk) & (~nuke) & (~mine_all) & (~bleed) & has_bot_env
        & (C > O) & (C > ref_c1) & vwap_hold & qi_pct_ok & (turn >= 2.0)
        & (vr5 >= 1.15) & (upper_shd < 0.20) & ((C >= ma5) | (C >= ma10) | cross_prev_h)
    )
    m_qi = tdx_filter(qi_raw, 4) & (~m_tu) & (~m_gong)
    m_luo = tdx_filter(
        normal_mb & (~zt) & (~m_right) & (
            ((winner >= 90.0) & (touch_fail | (weak_bar & ((turn >= 18.0) | ((turn >= 12.0) & ((upper_shd >= 0.38) | (C < vwap))) | rel_t_boom))))
            | ((winner >= 70.0) & (C < O) & (C < vwap) & (vr5 >= 1.5) & (pct <= -2.0))
        ),
        4,
    )
    m_po = tdx_filter(brk, 3) & (~m_luo)

    # ================= 图 2：日线估算资金流 =================
    zj_di_raw = (
        normal_mb & (~auction_arr) & (winner <= 28.0) & (pos_250 <= 48.0)
        & (zj_flow < 0.0) & ((zj_flow > ref(zj_flow, 1)) | (net_flow >= -0.05) | (vr20 <= 0.85))
        & (pct >= -4.8)
    )
    zj_di = tdx_filter(zj_di_raw, 5)
    zj_prev_di5 = ref(count_cond(zj_di, 5) >= 1, 1)
    zj_tu_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 3) & (C > ref_h10) & (dev5 >= 1.15) & (zj_flow > 0.0) & (zj_flow > ref(zj_flow, 1))
        & (net_flow >= 0.25) & (ref(winner, 1) >= 30.0) & (winner >= 48.0) & (winner <= 94.0) & (win_chg >= 8.0)
        & ((C > O) | zt) & vwap_hold & (pct >= 3.8) & (pct <= 7.5) & (upper_shd < 0.30)
        & (vr5 >= 1.85) & (turn < 8.0) & (zt | (est_amt >= 100000000.0))
    )
    zj_gong_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 10) & (zj_flow >= 5.0) & (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (net_flow >= 0.30) & (vr5 >= 2.25) & (pct >= 4.5) & (pct <= 7.5) & (C > O) & vwap_hold
        & (upper_shd < 0.30) & (dev5 >= 1.35) & (turn < 7.8) & (winner >= 50.0) & (winner <= 88.0)
        & (zt | (est_amt >= 120000000.0)) & (~zj_tu_raw)
    )
    zj_tui_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (lights >= 4) & (bars_since_bad >= 5)
        & (count_cond((zj_flow > 0.0) & (zj_flow >= ref(zj_flow, 1)), 3) == 3)
        & (net_flow >= 0.15) & (scr <= 15.5) & (pct >= 0.6) & (pct <= 3.8) & (C >= O) & vwap_hold
        & (upper_shd < 0.28) & (vr5 >= 1.12) & (dev5 >= 0.65) & (dev5 <= 2.20)
        & (turn < 7.0) & (winner >= 62.0) & (winner <= 90.0)
        & (zt | (est_amt >= 80000000.0)) & (~zj_tu_raw) & (~zj_gong_raw)
    )
    zj_xi_raw = (
        normal_mb & (~auction_arr) & xi_vol_ready & (~touch_fail) & (lights >= 4) & (bars_since_bad >= 3)
        & (pos_250 >= 32.0) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 10.0)
        & (est_vol < ref(V, 1) * 0.88) & (vr5 <= 1.85)
        & (net_flow >= -0.10) & (pct >= -3.2) & (pct <= 1.8) & (dev5 >= 0.25)
        & ((C >= O) | (hold_rate >= 0.48)) & (turn >= 2.5) & (turn <= 8.0)
        & (scr <= 15.0) & (winner >= 70.0) & (winner <= 90.0) & (est_amt >= 70000000.0)
        & (~zj_tu_raw) & (~zj_gong_raw) & (~zj_tui_raw)
    )
    zj_tu = tdx_filter(zj_tu_raw, 5)
    zj_gong = tdx_filter(zj_gong_raw, 3) & (~zj_tu)
    zj_tui = tdx_filter(zj_tui_raw, 4) & (~(zj_tu | zj_gong))
    zj_xi = tdx_filter(zj_xi_raw, 3) & (~(zj_tu | zj_gong | zj_tui))
    zj_right = zj_tu | zj_gong | zj_tui | zj_xi
    zj_qi_pct = np.where(zj_prev_di5, pct >= 3.6, pct >= 4.0) & (pct <= 9.5)
    zj_qi_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (gain60 < 38.0) & (pos_250 <= 55.0)
        & (winner <= 70.0) & (scr <= 15.0) & (((lights >= 3) & (lights <= 4)) | (zj_prev_di5 & (lights >= 3)))
        & ((C >= ma5) | (C >= ma10)) & (zj_flow > ref(zj_flow, 1))
        & ((zj_flow > zj_ma) | cross(zj_flow, zj_ma) | (zj_flow >= 0.0))
        & (net_flow >= 0.18) & ((C > O) | zt) & vwap_hold & zj_qi_pct & (upper_shd < 0.20)
        & (turn >= 2.0) & (vr5 >= 1.15) & (~zj_tu) & (~zj_gong)
    )
    zj_qi = tdx_filter(zj_qi_raw, 4)
    zj_buyju = barslast(zj_tu | zj_gong)
    zj_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(zj_flow, 15) >= 18.0) & (zj_flow < hhv(zj_flow, 15) * 0.65)
    zj_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(zj_flow, 40) >= 22.0) & (zj_flow < hhv(zj_flow, 40) * 0.55) & (zj_flow < ref(zj_flow, 1))
    zj_top_div = (zj_top_div15 | zj_top_div40) & (net_flow < 0.0) & ((C < vwap) | (C < O))
    zj_high_dump = (winner >= 90.0) & (touch_fail | (weak_bar & (((turn >= 15.0) | rel_t_boom) & (net_flow < 0.15))) | ((turn >= 12.0) & (net_flow < -0.20)))
    zj_escape = (hhv(zj_flow, 10) >= 12.0) & (cross(np.zeros(n), zj_flow) | (cross(zj_ma, zj_flow) & (net_flow < -0.25) & (C < vwap)))
    zj_luo_vol_ok = (winner >= 70.0) & (vr5 >= 1.00) & ((vr5 >= 1.40) | (pct <= -2.0) | touch_fail | (turn >= 12.0))
    zj_luo = tdx_filter(
        normal_mb & (~zt) & (~zj_right) & zj_luo_vol_ok & ((zj_flow > 0.0) | ((zj_buyju >= 1) & (zj_buyju <= 25)))
        & (zj_top_div | zj_high_dump | zj_escape),
        4,
    )
    zj_po = tdx_filter(
        normal_mb & (~zt) & (~zj_right) & (~zj_luo) & cross(np.zeros(n), zj_flow)
        & (net_flow <= -0.25) & (zj_flow < zj_ma) & (C < O) & (pct <= -2.0) & (vr5 >= 1.05),
        4,
    )
    zj_buylow = valuewhen(zj_tu | zj_gong, L)
    zj_luoju = barslast(zj_luo)
    zj_unluo = (count_cond(zj_luo, 6) == 0) | (zj_luoju > zj_buyju)
    zj_che = tdx_filter(
        normal_mb & (~zt) & (~zj_right) & (~zj_luo) & (~zj_po) & (zj_buyju >= 1) & (zj_buyju <= 6) & zj_unluo
        & (C < O) & (pct <= -2.0) & (pos_250 >= 35.0) & (winner >= 40.0)
        & (((zj_flow < ref(zj_flow, 1)) & (net_flow <= -0.25) & (C < vwap)) | (C < np.nan_to_num(zj_buylow, nan=0.0) * 0.995)),
        6,
    )
    zj_blue = (zj_flow < 0.0) & (zj_flow <= ref(zj_flow, 1))
    zj_good_zt = zt & (gain60 < 45.0) & (zt_cnt5 <= 2) & (real_turn >= 2.0) & (real_turn <= 16.0) & (zj_flow > 0.0) & (scr <= 26.0)

    # ================= 图 4：右侧共振与风控雷达 =================
    rs_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(rs_peer, 15) >= 5.0) & (rs_peer < hhv(rs_peer, 15) * 0.65)
    rs_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(rs_peer, 40) >= 8.0) & (rs_peer < hhv(rs_peer, 40) * 0.55) & (rs_peer < ref(rs_peer, 1))
    rs_top_div = normal_mb & (~zt) & (~touch_fail) & (rs_top_div15 | rs_top_div40) & (alpha_id <= -1.2) & ((C < vwap) | (C < O))
    rs_luo_raw = high_win_dump | (rs_top_div & (winner >= 70.0) & (vr5 >= 1.00) & ((vr5 >= 1.40) | (pct <= -2.0) | (turn >= 12.0)))
    rs_weak = normal_mb & (~zt) & (ref(rs_peer, 1) > 0.0) & cross(np.zeros(n), rs_peer) & (alpha_id <= -1.5)
    good_zt = (
        zt & peer_valid & (gain60 < 45.0) & (zt_cnt5 <= 2) & (real_turn >= 2.0) & (real_turn <= 16.0)
        & (lights >= 5) & (alpha_id >= 3.5) & (alpha_day >= 3.0) & (~big_press) & (~sys_crash) & (~stag3)
    )
    momentum_over = (
        (dev5 > 1.85)
        | ((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) > 3.0)
        | (H >= up_rail * 1.01)
        | (((C - ref_c1) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 2.2) & (~zt))
    )
    alert_raw = rs_luo_raw | (
        normal_mb & (~zt) & (~touch_fail) & (
            (mine_vol_stable & (lights >= 4) & (
                (((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 3.5) & (vr5 >= 2.0) & ((C < O) | (upper_shd >= 0.40)))
                | ((gain60 >= 75.0) & (C < O))
            ))
            | ((C >= bbi) & (H >= hhv(H, 15)) & (diff > 0.0) & (diff < hhv(diff, 15) * 0.90))
            | ((C >= bbi) & (H >= hhv(H, 40) * 0.995) & (diff > 0.0) & (diff < hhv(diff, 40) * 0.78) & (diff < ref(diff, 1)))
        )
    )
    radar_clean = normal_mb & (~auction_arr) & peer_valid & (H > L) & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~rs_luo_raw)
    rs_di_raw = (
        normal_mb & peer_valid & (winner <= 28.0) & (pos_250 <= 48.0)
        & (rs_peer < 0.0) & ((rs_peer > ref(rs_peer, 1)) | (alpha_id >= 0.3)) & (pct >= -4.5)
    )
    rs_di = tdx_filter(rs_di_raw, 5)
    rs_prev_di5 = ref(count_cond(rs_di, 5) >= 1, 1)
    tu_draft = (
        radar_clean & (~touch_sell) & (~reduce) & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 3) & (real_turn < 8.0) & (turn < 8.0) & (~big_press) & (dev5 >= 1.15)
        & vcp_bo & (alpha_id >= 1.2) & (C > O) & vwap_hold
        & (pct >= 3.8) & (pct <= 7.5) & (upper_shd < 0.30) & (vr5 >= 1.65) & (gain60 < 50.0) & (H < up_rail * 1.02)
    )
    tu_pass = tu_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    gong_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l2 & (lights >= 5) & (~vol_hot) & (~big_press)
        & (scr <= 15.0) & (pos_250 >= 45.0) & (bars_since_bad >= 10)
        & (peer_ratio >= hhv(peer_ratio, 20) * 0.995)
        & (alpha_id >= 1.8) & (rs_peer5 >= 2.5) & (er10 >= 0.35)
        & (C > O) & vwap_hold & (pct >= 4.5) & (pct <= 7.5) & (upper_shd < 0.30)
        & (vr5 >= 2.25) & (dev5 >= 1.35) & (turn < 7.8) & (winner >= 50.0) & (winner <= 88.0) & (H < up_rail * 1.02) & (~tu_pass)
    )
    gong_pass = gong_draft & liq15 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    tui_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l1 & l2 & (lights >= 4) & (~vol_hot) & (bars_since_bad >= 5)
        & (rs_peer > 0.0) & (count_cond(rs_peer > ref(rs_peer, 1), 3) == 3)
        & (rs_peer5 >= 2.0) & (er10 >= 0.45) & (alpha_id >= 0.3) & (zj_flow > 0.0)
        & (C >= O) & vwap_hold & (pct >= 0.6) & (pct <= 3.8) & (upper_shd < 0.28)
        & (vr5 >= 1.12) & (dev5 >= 0.65) & (dev5 <= 2.20) & (turn < 7.0)
        & (winner >= 62.0) & (winner <= 90.0) & (scr <= 15.5) & (H < up_rail * 1.01) & (~tu_pass) & (~gong_pass)
    )
    tui_pass = tui_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    anti_fall = (
        ((peer_pct <= 0.2) & (alpha_id >= 0.8))
        | ((down_res15 >= 0.4) & (rs_peer > 0.0) & (est_vol < ref(V, 1) * 0.88))
    )
    xi_draft = (
        radar_clean & xi_vol_ready & (~touch_sell) & l2 & (lights >= 4) & (~vol_hot) & (~big_press)
        & (bars_since_bad >= 3) & (pos_250 >= 32.0) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 8.0)
        & (net_flow >= -0.10) & (rs_peer5 >= 1.5) & anti_fall & (vr5 <= 1.85)
        & (er10 >= 0.20) & (turn >= 2.5) & (turn <= 8.0) & (scr <= 15.0)
        & (winner >= 70.0) & (winner <= 90.0) & (dev5 >= 0.25) & ((C >= O) | (hold_rate >= 0.52))
        & (pct >= -3.0) & (pct <= 1.8) & (~tu_pass) & (~gong_pass) & (~tui_pass)
    )
    xi_pass = xi_draft & liq08 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    rs_tu = tdx_filter(tu_pass, 5)
    rs_gong = tdx_filter(gong_pass, 3) & (~rs_tu)
    rs_tui = tdx_filter(tui_pass, 4) & (~(rs_tu | rs_gong))
    rs_xi = tdx_filter(xi_pass, 3) & (~(rs_tu | rs_gong | rs_tui))
    rs_right = rs_tu | rs_gong | rs_tui | rs_xi
    rs_qi_pct = np.where(rs_prev_di5, pct >= 3.6, pct >= 4.0) & (pct <= 9.5)
    rs_di_qi_raw = (
        radar_clean & (gain60 < 38.0) & (pos_250 <= 55.0) & (winner <= 70.0) & (scr <= 15.0)
        & (((lights >= 3) & (lights <= 4)) | (rs_prev_di5 & (lights >= 3)))
        & ((C >= ma5) | (C >= ma10)) & (zj_flow > ref(zj_flow, 1))
        & (alpha_id >= 1.0) & (rs_peer > ref(rs_peer, 1)) & (C > O) & vwap_hold
        & rs_qi_pct & (upper_shd < 0.20) & (turn >= 2.0) & (vr5 >= 1.15) & (~rs_tu) & (~rs_gong)
    )
    rs_di_qi = tdx_filter(rs_di_qi_raw, 4)
    di_res_cnt = m_di.astype(int) + zj_di.astype(int) + rs_di.astype(int)
    qi_res_cnt = m_qi.astype(int) + zj_qi.astype(int) + rs_di_qi.astype(int)
    rs_che_raw = (reduce | rs_weak) & (C < O) & (C < vwap) & (pct <= -2.0) & (pos_250 >= 35.0) & (winner >= 40.0)
    r_po = tdx_filter(brk, 2)
    r_zha = tdx_filter((nuke | bad_bomb) & (~r_po), 2)
    r_lei = tdx_filter(mine_all & (~r_po) & (~r_zha), 2)
    r_luo = tdx_filter(rs_luo_raw & (~r_po) & (~r_zha) & (~r_lei), 3)
    r_yin = tdx_filter(bleed & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo), 5)
    r_ya = tdx_filter((touch_sell | good_bomb) & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo) & (~r_yin), 2)
    r_che = tdx_filter(rs_che_raw & (~rs_xi) & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo) & (~r_yin) & (~r_ya), 3)

    return {
        "n": n, "dates": dates, "peer_name": peer_name,
        "is_live_intraday": bool(is_live_intraday), "from_open": int(from_open),
        "O": O, "H": H, "L": L, "C": C, "V": V, "A": A,
        "normal_mb": normal_mb, "zt": zt, "zt_price": zt_price, "zt_cnt5": zt_cnt5, "board_cnt": board_cnt,
        "touch_fail": touch_fail, "pct": pct, "open_pct": open_pct,
        "ratio": ratio, "est_vol": est_vol, "est_amt": est_amt,
        "liq15": liq15, "liq10": liq10, "liq08": liq08,
        "low_price_mine": low_price_mine, "mkt_freeze": mkt_freeze, "mkt_diverge": mkt_diverge,
        "peer_valid": peer_valid, "peer_pct": peer_pct, "alpha_id": alpha_id, "alpha_day": alpha_day,
        "rs_pan": rs_pan, "rs_peer": rs_peer, "rs_peer5": rs_peer5, "down_res15": down_res15,
        "beta20": beta20, "down_beta20": down_beta20,
        "pos_250": pos_250, "ma_glue": ma_glue, "cost_ratio": cost_ratio,
        "box_amp20": box_amp20, "box_pos20": box_pos20,
        "sys_crash": sys_crash, "vwap": vwap, "vwap_hold": vwap_hold, "hold_rate": hold_rate,
        "bbi": bbi, "ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": ma60, "m120": m120, "m250": m250,
        "cost20": cost20, "cost60": cost60, "h20": h20, "h60": h60, "h120": h120, "l20": l20,
        "ref_h10": ref_h10, "ref_h20": ref_h20, "up_rail": up_rail, "dn_rail": dn_rail,
        "winner": winner, "scr": scr, "chip_up": chip_up, "bot_support": bot_support, "gap_res": gap_res,
        "atr14": atr14, "dev5": dev5, "upper_shd": upper_shd, "weak_bar": weak_bar,
        "gain60": gain60, "vr5": vr5, "real_turn": real_turn, "turn": turn,
        "vcr": vcr, "vcp_tight": vcp_tight, "vcp_dot": vcp_dot, "vcp_coil": vcp_coil,
        "vol_dry": vol_dry, "er10": er10, "box_coil": box_coil,
        "base_def": base_def, "today_def": today_def, "tom_def": tom_def, "today_def_final": today_def_final,
        "big_press": big_press, "today_res": today_res, "tom_res": tom_res, "m_real_res": m_real_res,
        "hard_res": hard_res, "res_is_hard": res_is_hard, "hard_dist_pct": hard_dist_pct,
        "l1": l1, "l2": l2, "l3": l3, "l4": l4, "l5": l5, "l6": l6, "lights": lights,
        "vol_hot": vol_hot, "vol_shrink": vol_shrink,
        "brk": brk, "nuke": nuke, "good_bomb": good_bomb, "bad_bomb": bad_bomb,
        "ho_brk": ho_brk, "fake_bo": fake_bo, "stag3": stag3, "mine_core": mine_core,
        "mine_all": mine_all, "bleed": bleed, "high_win_dump": high_win_dump,
        "touch_sell": touch_sell, "reduce": reduce, "stop_dist": stop_dist, "rr": rr,
        "m_luo": m_luo, "m_po": m_po, "m_tu": m_tu, "m_gong": m_gong, "m_tui": m_tui, "m_xi": m_xi, "m_right": m_right,
        "net_flow": net_flow, "zj_flow": zj_flow, "zj_ma": zj_ma,
        "zj_luo": zj_luo, "zj_po": zj_po, "zj_che": zj_che,
        "zj_tu": zj_tu, "zj_gong": zj_gong, "zj_tui": zj_tui, "zj_xi": zj_xi, "zj_right": zj_right,
        "zj_blue": zj_blue, "zj_good_zt": zj_good_zt,
        "rs_luo_raw": rs_luo_raw, "good_zt": good_zt, "momentum_over": momentum_over, "alert_raw": alert_raw,
        "tu_draft": tu_draft, "gong_draft": gong_draft, "tui_draft": tui_draft, "xi_draft": xi_draft,
        "rs_tu": rs_tu, "rs_gong": rs_gong, "rs_tui": rs_tui, "rs_xi": rs_xi, "rs_right": rs_right,
        "rs_che_raw": rs_che_raw,
        "r_po": r_po, "r_zha": r_zha, "r_lei": r_lei, "r_luo": r_luo, "r_yin": r_yin, "r_ya": r_ya, "r_che": r_che,
        "lower_shd": lower_shd, "atr_pct": atr_pct, "cross_prev_h": cross_prev_h, "vr20": vr20, "box_amp20_q35": box_amp20_q35,
        "m_di": m_di, "m_qi": m_qi, "zj_di": zj_di, "zj_qi": zj_qi, "rs_di": rs_di, "rs_di_qi": rs_di_qi,
        "di_res_cnt": di_res_cnt, "qi_res_cnt": qi_res_cnt,
    }


def calc_market_breadth(quotes):
    """零成本计算全主板真实涨跌广度"""
    total = up_cnt = dn_cnt = flat_cnt = zt_cnt = dt_cnt = 0
    for q in (quotes or {}).values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        pc = float(q.get("prev_close") or 0.0)
        cl = float(q.get("close") or 0.0)
        if pc <= 0 or cl <= 0:
            continue
        total += 1
        pct_v = (cl - pc) / pc * 100.0
        if pct_v > 0.05:
            up_cnt += 1
        elif pct_v < -0.05:
            dn_cnt += 1
        else:
            flat_cnt += 1
        zt_p = float(q.get("zt_price") or 0.0)
        dt_p = float(q.get("dt_price") or 0.0)
        if zt_p > 0 and cl >= zt_p - 1e-4:
            zt_cnt += 1
        elif dt_p > 0 and cl <= dt_p + 1e-4:
            dt_cnt += 1
        elif pct_v >= 9.85:
            zt_cnt += 1
        elif pct_v <= -9.85:
            dt_cnt += 1
    up_ratio = round(up_cnt / total * 100.0, 1) if total > 0 else 50.0
    is_freeze = bool(total >= 300 and (up_ratio < BREADTH_FREEZE_UP_RATIO or (up_ratio < BREADTH_DIVERGE_UP_RATIO and dt_cnt >= BREADTH_FREEZE_DT_CNT)))
    is_diverge = bool((not is_freeze) and total >= 300 and up_ratio < BREADTH_DIVERGE_UP_RATIO)
    label = "冰点" if is_freeze else ("分化" if is_diverge else "暖盘")
    return {
        "total": total, "up_cnt": up_cnt, "down_cnt": dn_cnt, "flat_cnt": flat_cnt,
        "up_ratio": up_ratio, "zt_cnt": zt_cnt, "dt_cnt": dt_cnt,
        "is_freeze": is_freeze, "is_diverge": is_diverge, "label": label,
        "ts": get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def calc_safety_grade(s, i, is_loss=False, is_low_val=False):
    if is_loss:
        return "亏损慎碰"
    pts = 0
    if _sf(s["pos_250"][i], 50.0) <= 38.0:
        pts += 2
    elif _sf(s["pos_250"][i], 50.0) <= 55.0:
        pts += 1
    if _sf(s["down_beta20"][i], 1.0) <= 0.78:
        pts += 2
    elif _sf(s["down_beta20"][i], 1.0) <= 0.95:
        pts += 1
    cr = _sf(s["cost_ratio"][i], 1.05)
    if 0.95 <= cr <= 1.07:
        pts += 2
    elif cr <= 1.13:
        pts += 1
    if _sf(s["bot_support"][i], 30.0) >= 42.0:
        pts += 2
    elif _sf(s["bot_support"][i], 30.0) >= 30.0:
        pts += 1
    if is_low_val:
        pts += 1
    return "厚安全垫" if pts >= 7 else ("中安全垫" if pts >= 4 else "偏薄防回撤")


def _has_common_fatal_risk(s, i):
    """共用排雷底座：七大硬风控一票否决"""
    return bool(
        s["brk"][i] or s["nuke"][i] or s["touch_fail"][i] or s["mine_all"][i] or s["bleed"][i] or s["touch_sell"][i]
        or s["m_luo"][i] or s["zj_luo"][i] or s["zj_po"][i] or s["zj_che"][i] or s["zj_blue"][i]
        or s["rs_luo_raw"][i] or s["r_po"][i] or s["r_zha"][i] or s["r_lei"][i] or s["r_luo"][i] or s["r_yin"][i]
        or (s["rs_che_raw"][i] and not (s["m_xi"][i] or s["zj_xi"][i] or s["rs_xi"][i]))
    )


def calc_bad_tags(s, i):
    red_tags = []
    if bool(s["r_lei"][i]) or bool(s["mine_all"][i]):
        red_tags.append("雷")
    if bool(s["m_luo"][i]) or bool(s["zj_luo"][i]) or bool(s["r_luo"][i]):
        red_tags.append("落")
    if bool(s["m_po"][i]) or bool(s["zj_po"][i]) or bool(s["r_po"][i]):
        red_tags.append("破")
    yellow_tags = []
    if bool(s["zj_che"][i]) or bool(s["r_che"][i]):
        yellow_tags.append("撤")
    return red_tags, yellow_tags


def calc_bad_reasons(s, i):
    reasons = []
    if bool(s["r_lei"][i]) or bool(s["mine_all"][i]):
        lei_parts = []
        if bool(s["stag3"][i]):
            lei_parts.append("3日爆量换手滞涨")
        if bool(s["ho_brk"][i]):
            lei_parts.append("高开冲高砸阴破分时均价")
        if bool(s["fake_bo"][i]):
            lei_parts.append("冲高假突破压力后回落破均价")
        if bool(s["mine_core"][i]):
            op_p = _sf(s["open_pct"][i], 0.0)
            ushd = _sf(s["upper_shd"][i], 0.0)
            vr5_v = _sf(s["vr5"][i], 1.0)
            if op_p >= 3.5 and (not bool(s["vwap_hold"][i])):
                lei_parts.append(f"高开+{op_p:.1f}%冲高回落压均价下")
            elif ushd >= 0.42 and (not bool(s["vwap_hold"][i])):
                lei_parts.append(f"放量({vr5_v:.1f}x)长上影回落压均价下")
            else:
                lei_parts.append(f"盘中放巨量({vr5_v:.1f}x)滞涨或跳水派发")
        if not lei_parts:
            lei_parts.append("盘面放量滞涨/高位派发预警")
        reasons.append(f"【雷】{' + '.join(lei_parts)}")
    if bool(s["m_luo"][i]) or bool(s["zj_luo"][i]) or bool(s["r_luo"][i]):
        win_v = _sf(s["winner"][i], 0.0)
        reasons.append(f"【落】高位获利盘({win_v:.0f}%)放量派发/顶背离")
    if bool(s["m_po"][i]) or bool(s["zj_po"][i]) or bool(s["r_po"][i]):
        reasons.append("【破】放量收阴有效跌破生命线/资金破零轴")
    return reasons


def calc_v156_pick_score(s, i, pool_key, hit_cnt=2, is_loss=False, is_low_val=False):
    """
    V19.0 每日最高分排序器（0~100分，按真6年1921主板股实测胜率与PF重排权重）：
    - 👑 LOW_QI (SS级·3~4灯启，6年胜率86.5%/PF 6.47) 绝对居首
    - 🚀 TU_6L  (S级·6灯强突，6年胜率76.6%/卖10 PF 3.53) 并列主力
    - 🔥 DI_TO_QI (S级·3~4灯底→启，6年胜率77.3%/PF 4.19) 并列主力
    - 💧 XI_4L  (A级·4灯2图吸，6年胜率64.3%/卖10 PF 2.15) 轻仓补充
    """
    base_map = {
        "LOW_QI": 35.0,
        "TU_6L": 30.0,
        "DI_TO_QI": 30.0,
        "XI_4L": 25.0,
        "XI_RES": 19.0,
        "TU_RES": 19.0,
        "KW_RES": 18.0,
        "BOX_BREAK": 18.0,
        "GAP_BREAK": 16.0,
        "DRAGON": 22.0,
    }
    sc = base_map.get(pool_key, 18.0)
    sc += 14.0 if int(hit_cnt) >= 3 else 8.0
    scr_v = _sf(s["scr"][i], 20.0)
    sc += 11.0 if scr_v <= 11.5 else (8.0 if scr_v <= 14.5 else 3.0)
    ln = int(s["lights"][i])
    if pool_key in ("LOW_QI", "DI_TO_QI"):
        sc += 11.0 if (3 <= ln <= 4) else -20.0
    elif pool_key == "TU_6L":
        sc += 10.0 if ln == 6 else -18.0
    elif pool_key == "XI_4L":
        sc += 9.0 if ln == 4 else -16.0
    else:
        sc += 6.0 if ln == 5 else (4.0 if ln == 6 else 2.0)

    ushd = _sf(s["upper_shd"][i], 0.3)
    sc += 5.0 if ushd < 0.22 else 2.0
    vr5_v = _sf(s["vr5"][i], 1.5)
    if pool_key in ("LOW_QI", "DI_TO_QI"):
        sc += 9.0 if (1.1 <= vr5_v <= 2.0) else -14.0
    elif pool_key == "TU_6L":
        sc += 9.0 if (1.1 <= vr5_v <= 2.0 or vr5_v >= 3.0) else -14.0
    elif pool_key == "XI_4L":
        sc += 6.0 if vr5_v <= 1.85 else 1.0
    else:
        sc += 4.0 if vr5_v <= 2.2 else 1.0

    # V19.0 6年单因子实证加分：获利盘<=65% / 20日振幅>=18% / 独立超额1.5~3.5%
    win_v = _sf(s["winner"][i], 50.0)
    if win_v <= 65.0:
        sc += 5.0
    box_v = _sf(s["box_amp20"][i], 20.0)
    if 18.0 <= box_v <= 28.0:
        sc += 3.0
    aid = _sf(s["alpha_id"][i], 0.0)
    sc += 5.0 if (1.5 <= aid <= 3.5) else min(max(aid, 0.0), 6.0) * 0.7

    zf = _sf(s["zj_flow"][i], 0.0)
    sc += 4.0 if zf >= 10.0 else (2.0 if zf > 0.0 else 0.0)
    if is_low_val:
        sc += 3.0
    elif not is_loss:
        sc += 1.5
    if is_loss:
        sc -= 18.0
    return round(min(max(sc, 0.0), 100.0), 1)


def _v156_to_tech65(v156_score):
    """将 0~100 综合技术分无损映射至 0~65 底座技术分"""
    s100 = float(v156_score or 0.0)
    return int(min(max(round(36.0 + (s100 - 40.0) * 0.62), 0), 65))


# ==================== 副攻/观察引擎：低位龙头强板 ====================
def eval_engine_dragon(s, i, is_loss=False, is_low_val=False, market_breadth=None, mv=60.0):
    if V17_PURE_SCAN or is_loss:
        return {"passed": False, "score": 0, "reason": "V19纯四核模式或亏损股拦截"}
    if _has_common_fatal_risk(s, i) or s["big_press"][i] or s["sys_crash"][i] or s["stag3"][i]:
        return {"passed": False, "score": 0, "reason": "触发排雷或大顶压制"}
    mb = market_breadth or {}
    is_ice = bool(mb.get("is_freeze", False)) or bool(s["mkt_freeze"][i])
    ln = int(s["lights"][i])
    if ln < 5:
        return {"passed": False, "score": 0, "reason": f"龙头必过五灯(当前{ln}灯)"}
    g60 = _sf(s["gain60"][i], 99.0)
    zt_c5 = int(s["zt_cnt5"][i])
    b_cnt = int(s["board_cnt"][i]) if "board_cnt" in s else zt_c5
    r_turn = _sf(s["real_turn"][i], 0.0)
    turn_v = _sf(s["turn"][i], 0.0)
    pct_v = _sf(s["pct"][i], 0.0)
    aid = _sf(s["alpha_id"][i], 0.0)
    turn_cap = calc_dynamic_turn_cap(mv)
    is_live_bar = bool(s.get("is_live_intraday", False)) and (i == s["n"] - 1)
    from_open = int(s.get("from_open", 240)) if is_live_bar else 240
    is_one_word = abs(_sf(s["H"][i]) - _sf(s["L"][i])) <= max(0.01, _sf(s["C"][i]) * 0.001)
    if is_one_word:
        return {"passed": False, "score": 0, "reason": "一字板无换手放弃"}

    m_bo_ok = bool(
        s["m_tu"][i] or s["m_gong"][i] or s["m_qi"][i]
        or (s["box_coil"][i] and (not np.isnan(s["ref_h10"][i])) and (s["C"][i] > s["ref_h10"][i]) and s["l1"][i])
        or (s["l1"][i] and s["l2"][i] and (not np.isnan(s["ref_h20"][i])) and (s["C"][i] > s["ref_h20"][i])
            and (_sf(s["vr5"][i]) >= 1.20) and (s["H"][i] < s["up_rail"][i] * 1.02))
        or (g60 < 28.0 and zt_c5 <= 2 and s["l2"][i] and (not np.isnan(s["ref_h10"][i])) and (s["C"][i] > s["ref_h10"][i])
            and (_sf(s["vr5"][i]) >= 1.20))
    )
    is_sealed = bool(s["zt"][i] and g60 < 35.0 and b_cnt <= 2 and zt_c5 <= 2 and (2.0 <= r_turn <= turn_cap))
    is_quasi = bool(
        (not s["zt"][i]) and is_live_bar and (30 <= from_open < 240)
        and (7.5 <= pct_v <= 9.6) and g60 < 35.0 and zt_c5 <= 1
        and s["vwap_hold"][i] and (_sf(s["upper_shd"][i], 1.0) < 0.15) and (_sf(s["hold_rate"][i], 0.0) >= 0.80)
        and (_sf(s["vr5"][i], 0.0) >= 1.25) and s["liq10"][i]
        and (r_turn < 18.0) and (turn_v < 21.0)
        and (_sf(s["zj_flow"][i], 0.0) > 0.0) and (_sf(s["net_flow"][i], 0.0) >= 0.30) and (aid >= 2.5)
    )
    if not (is_sealed or is_quasi):
        return {"passed": False, "score": 0, "reason": "非低位强板或冲板形态"}
    cs = []
    if m_bo_ok:
        cs.append("主图共振")
    if s["zj_good_zt"][i] or s["zj_tu"][i] or s["zj_gong"][i] or s["zj_qi"][i] or (is_quasi and _sf(s["zj_flow"][i]) >= 5.0 and s["zj_flow"][i] > s["zj_ma"][i]):
        cs.append("资金强板")
    if s["good_zt"][i] or s["rs_tu"][i] or s["rs_gong"][i] or s["rs_di_qi"][i] or (is_quasi and _sf(s["rs_peer"][i]) > 0.0 and aid >= 3.0):
        cs.append("雷达领涨")
    if len(cs) < 2:
        return {"passed": False, "score": 0, "reason": "龙头共振不足2图"}
    if is_ice and not (len(cs) >= 3 or (ln == 6 and g60 < 32.0 and aid >= 4.5)):
        return {"passed": False, "score": 0, "reason": "冰点仅放行3图满血或6灯低位逆势真龙"}
    if (not is_ice) and not (len(cs) >= 3 or (b_cnt == 2 and g60 <= 35.0) or (zt_c5 <= 1 and g60 < 28.0 and aid >= 4.5)):
        return {"passed": False, "score": 0, "reason": "非低位二连板或3图强首板"}
    sc = 0.0
    sc += (11.0 if len(cs) >= 3 else 7.0) + (6.0 if ln == 6 else 4.0)
    sc += 9.0 if b_cnt == 2 else (6.0 if g60 < 25.0 else 3.5)
    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 6.0 if is_sealed else max(0.0, (1.0 - _sf(s["upper_shd"][i], 0.5)) * 4.5)
    sc += 6.0 if scr_v <= 15.0 else (4.0 if scr_v <= 21.0 else 1.5)
    sc += 3.5 if bs_v >= 45.0 else (2.0 if bs_v >= 32.0 else 1.0)
    sc += min(max(aid, 0.0), 8.0) * 1.4
    sc += min(max(_sf(s["down_res15"][i], 0.0), 0.0), 1.5) * 2.0
    if is_low_val:
        sc += 2.5
    score = int(min(max(round(sc), 0), 65))
    min_req = POOL_MIN_TECH_SCORE["DRAGON"]
    if score < min_req:
        return {"passed": False, "score": score, "reason": f"龙头技术分{score}低于门槛({min_req}分)"}
    hw = "二板副攻" if b_cnt == 2 else ("准龙" if is_quasi else ("逆势龙" if is_ice else "低位首板"))
    return {
        "passed": True, "pool": "DRAGON", "score": score, "hit_cnt": len(cs),
        "hit_word": hw, "hit_charts": cs, "is_quasi_dragon": is_quasi, "lamp_exempt": False, "reason": "",
    }


# ==================== V19.0 四核分级主战引擎（真6年1921主板股实测定型） ====================
def eval_engine_keyword(
    s,
    i,
    pick_flags=(True, True, False, False),
    is_loss=False,
    is_low_val=False,
    market_breadth=None,
    mv=50.0,
):
    """
    V19.0 四核分级源头提纯引擎（均严格剔除亏损股、排雷红牌、半年/年线压制 ~big_press）：
    1) 👑 SS级 LOW_QI  : 3~4灯 + 2~3图[启] + 量比1.1~2.0x + 无近底（6年裸K胜率86.5%/PF 6.47）
    2) 🚀 S级  TU_6L   : 6灯全亮 + 2~3图[突] + 量比1.1~2.0x或>=3.0x（挖掉2~3x假突破坑，胜率76.6%/卖10 PF 3.53）
    3) 🔥 S级  DI_TO_QI: 3~4灯 + 近5日底接力[启] + 量比1.1~2.0x（切掉5/6灯与2~3x坑，胜率77.3%/PF 4.19）
    4) 💧 A级  XI_4L   : 4灯 + 2图[吸]（轻仓补充，胜率64.3%/卖10 PF 2.15）
    """
    pick_3_active = bool(pick_flags[0]) if len(pick_flags) > 0 else True
    pick_2_active = bool(pick_flags[1]) if len(pick_flags) > 1 else True
    if not (pick_3_active or pick_2_active):
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "未开启V19.0四核引擎"}
    if is_loss:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "V19铁律：亏损股源头拦截"}
    if _has_common_fatal_risk(s, i) or bool(s["zt"][i]) or _sf(s["C"][i]) < 2.2:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "触发排雷或涨停不可低吸"}
    if bool(s["big_press"][i]):
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "V19硬闸：上方半年/年线向下压制拦截"}
    dyn_liq_floor = calc_dynamic_liq_floor(mv)
    if _sf(s["est_amt"][i], 0.0) < dyn_liq_floor:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "流动性低于动态市值门槛"}

    ln = int(s["lights"][i])
    vr5_v = _sf(s["vr5"][i], 1.5)
    vr_11_20 = (1.1 <= vr5_v <= 2.0)

    qi_charts = [nm for flag, nm in ((s["m_qi"][i], "主图"), (s["zj_qi"][i], "资金"), (s["rs_di_qi"][i], "雷达")) if bool(flag)]
    tu_charts = [nm for flag, nm in ((s["m_tu"][i], "主图"), (s["zj_tu"][i], "资金"), (s["rs_tu"][i], "雷达")) if bool(flag)]
    xi_charts = [nm for flag, nm in ((s["m_xi"][i], "主图"), (s["zj_xi"][i], "资金"), (s["rs_xi"][i], "雷达")) if bool(flag)]
    qi_cnt, tu_cnt, xi_cnt = len(qi_charts), len(tu_charts), len(xi_charts)
    prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)

    def _hcnt_ok(cnt):
        return (cnt >= 3 and pick_3_active) or (cnt == 2 and pick_2_active)

    cands = []

    # 1) 👑 SS级·3~4灯启（不含近底）
    if qi_cnt >= 2 and (not prev_di2) and (3 <= ln <= 4) and vr_11_20 and _hcnt_ok(qi_cnt):
        sc100 = calc_v156_pick_score(s, i, "LOW_QI", qi_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "LOW_QI", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": qi_cnt, "hit_word": "低灯启", "hit_charts": qi_charts,
            "lamp_exempt": True, "v17_tier": "SS", "reason": "",
        })

    # 2) 🚀 S级·6灯强突（挖掉2.0~3.0x假突破坑）
    if tu_cnt >= 2 and ln == 6 and (vr_11_20 or vr5_v >= 3.0) and _hcnt_ok(tu_cnt):
        sc100 = calc_v156_pick_score(s, i, "TU_6L", tu_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "TU_6L", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": tu_cnt, "hit_word": "6灯强突", "hit_charts": tu_charts,
            "lamp_exempt": False, "v17_tier": "S", "reason": "",
        })

    # 3) 🔥 S级·3~4灯底→启（切掉5/6灯与2.0~3.0x坑）
    if qi_cnt >= 2 and prev_di2 and (3 <= ln <= 4) and vr_11_20 and _hcnt_ok(qi_cnt):
        sc100 = calc_v156_pick_score(s, i, "DI_TO_QI", qi_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "DI_TO_QI", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": qi_cnt, "hit_word": "底→启", "hit_charts": qi_charts,
            "lamp_exempt": True, "v17_tier": "S", "reason": "",
        })

    # 4) V21.3 瘦身：XI_4L(4灯吸) 经6年零水分回测拉低三核整体胜率与PF，已永久移出主战选股池

    # 5) 🧪 暗盘观察保留（非四核的攻/突/吸，V17_PURE_SCAN=1 时关闭）
    if (not V17_PURE_SCAN) and (not cands):
        gong_charts = [nm for flag, nm in ((s["m_gong"][i], "主图"), (s["zj_gong"][i], "资金"), (s["rs_gong"][i], "雷达")) if bool(flag)]
        if len(gong_charts) >= 2 and _hcnt_ok(len(gong_charts)):
            sc100 = calc_v156_pick_score(s, i, "KW_RES", len(gong_charts), is_loss=is_loss, is_low_val=is_low_val)
            cands.append({
                "passed": True, "pool": "KW_RES", "score": _v156_to_tech65(sc100), "v156_score": sc100,
                "hit_cnt": len(gong_charts), "hit_word": "攻", "hit_charts": gong_charts,
                "lamp_exempt": False, "v17_tier": "WEAK", "reason": "",
            })

    if not cands:
        if qi_cnt >= 2:
            if ln <= 2 or ln >= 5:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V19毒瘤拦截：{ln}灯启(仅准3~4灯)"}
            if not vr_11_20:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V19量能拦截：量比{vr5_v:.2f}x超出1.1~2.0x黄金带"}
        if tu_cnt >= 2:
            if ln < 6:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V19毒瘤拦截：{ln}灯突(仅准6灯强突)"}
            if 2.0 < vr5_v < 3.0:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V19假突破拦截：突字量比{vr5_v:.2f}x落入2~3x亏损坑"}
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "未命中V21.3精简三核(低灯启/6灯强突/底→启)"}

    tier_prio = {"SS": 4, "S": 3, "A": 2, "WEAK": 1}
    cands.sort(key=lambda x: (tier_prio.get(x.get("v17_tier", "WEAK"), 0), x["v156_score"]), reverse=True)
    best = cands[0]
    min_req = POOL_MIN_TECH_SCORE.get(best["pool"], 50)
    if best["score"] < min_req:
        return {
            "passed": False, "score": best["score"], "v156_score": best["v156_score"],
            "reason": f"{best['hit_word']}技术分{best['score']}低于V19门槛({min_req}分)",
        }
    best["all_hits"] = cands
    return best


def classify_bar_signal(
    s,
    i,
    pick_flags=(True, True, False, False),
    engine_flags=(True, True, False, False),
    is_loss=False,
    is_low_val=False,
    pe_ttm=0.0,
    pb=0.0,
    market_breadth=None,
    mv=50.0,
):
    use_kw = bool(engine_flags[0]) if len(engine_flags) > 0 else True
    use_dragon = bool(engine_flags[1]) if len(engine_flags) > 1 else True
    has_fatal_risk = _has_common_fatal_risk(s, i)
    r_kw = eval_engine_keyword(s, i, pick_flags, is_loss, is_low_val, market_breadth, mv=mv) if use_kw else {"passed": False, "score": 0, "v156_score": 0.0, "reason": ""}
    r_dragon = eval_engine_dragon(s, i, is_loss, is_low_val, market_breadth, mv=mv) if use_dragon else {"passed": False, "score": 0, "reason": ""}
    if r_dragon.get("passed"):
        r_dragon["v156_score"] = calc_v156_pick_score(s, i, "DRAGON", r_dragon.get("hit_cnt", 2), is_loss=is_loss, is_low_val=is_low_val)
    passed_list = []
    engine_scores = {}
    if r_kw.get("passed"):
        for h in (r_kw.get("all_hits") or [r_kw]):
            if h["pool"] not in engine_scores or h["score"] > engine_scores[h["pool"]]:
                engine_scores[h["pool"]] = h["score"]
        passed_list.append(r_kw)
    if r_dragon.get("passed"):
        engine_scores["DRAGON"] = r_dragon["score"]
        passed_list.append(r_dragon)
    matched_engines = list(engine_scores.keys())
    safety_grade = calc_safety_grade(s, i, is_loss=is_loss, is_low_val=is_low_val)
    if passed_list:
        passed_list.sort(
            key=lambda x: (
                2 if x["pool"] in V19_CORE_POOLS else (1 if x["pool"] == "KW_RES" else 0),
                x.get("v156_score", 0.0),
                x["score"],
            ),
            reverse=True,
        )
        best = passed_list[0]
        pool = best["pool"]
        return {
            "pool": pool, "matched_engines": matched_engines, "engine_scores": engine_scores,
            "hit_cnt": best["hit_cnt"], "hit_word": best["hit_word"], "hit_charts": best["hit_charts"],
            "lamp_exempt": bool(best.get("lamp_exempt", False)),
            "is_quasi_dragon": bool(best.get("is_quasi_dragon", False)),
            "has_fatal_risk": has_fatal_risk, "blocked_reason": "",
            "focus_score": best["score"], "v156_score": float(best.get("v156_score", 0.0)),
            "safety_grade": safety_grade, "min_tech_score": POOL_MIN_TECH_SCORE.get(pool, 50),
            "min_total_score": POOL_MIN_TOTAL_SCORE.get(pool, 56),
            "v17_tier": best.get("v17_tier", POOL_TO_TIER.get(pool, "WEAK")),
        }
    reasons = [r["reason"] for r in (r_kw, r_dragon) if r.get("reason")]
    return {
        "pool": None, "matched_engines": [], "engine_scores": {}, "hit_cnt": 0, "hit_word": "",
        "hit_charts": [], "lamp_exempt": False, "is_quasi_dragon": False, "has_fatal_risk": has_fatal_risk,
        "blocked_reason": reasons[0] if reasons else "未通过V19.0四核门槛",
        "focus_score": max(r_dragon["score"], r_kw["score"]),
        "v156_score": float(r_kw.get("v156_score", 0.0)),
        "safety_grade": safety_grade, "min_tech_score": 0, "min_total_score": 0,
        "v17_tier": "NONE",
    }


def calc_four_color_zones(s, i, pool, tom_res_name, is_live_intraday, is_quasi_dragon=False, hit_word=""):
    """V19.0 统一四色买卖区间（-0.5%~-0.8% 浅绿低吸高原 + -4.5%防针硬止损 + 对称卖7/卖10·T+5）"""
    c_v = _sf(s["C"][i], 1.0)
    bbi_v = _sf(s["bbi"][i], c_v)
    t_def = _sf(s["today_def_final"][i] if is_live_intraday else s["tom_def"][i], bbi_v)
    dip_px = round(c_v * 0.995, 2)       # V21.3 最香重仓位：-0.5% 浅绿低吸
    dip_deep_px = round(c_v * 0.990, 2)  # V21.3 黄金带下沿：-1.0%（跌破-1.0%低开不碰）
    chase_hi = round(c_v * 1.010, 2)     # V21.3 防踏空上限：+1.0%（高开超+1.0%绝对禁区）
    stop_line = round(max(dip_px * 0.955, 0.01), 2)
    if t_def > 0 and dip_px * 0.945 <= t_def < dip_px * 0.960:
        stop_line = round(min(stop_line, t_def), 2)
    buy_lo = round(max(stop_line * 1.012, dip_deep_px), 2)
    buy_hi = round(max(buy_lo * 1.005, chase_hi), 2)
    split35_px = round(dip_px * 1.035, 2)
    tp70_px = round(dip_px * 1.070, 2)
    be_px = round(dip_px * 1.002, 2)
    sell_lo = round(max(buy_hi * 1.022, split35_px), 2)
    lock5_px = round(dip_px * 1.050, 2)
    sell_hi = round(max(sell_lo * 1.028, tp70_px), 2)
    raw_hard_res = s["hard_res"][i] if "hard_res" in s else np.nan
    hard_res_val = clean_num(raw_hard_res, 2) if (not np.isnan(raw_hard_res)) else None
    res_is_hard = bool(s["res_is_hard"][i]) if "res_is_hard" in s else False
    hard_dist_pct = clean_num(s["hard_dist_pct"][i], 2) if "hard_dist_pct" in s else 99.0
    return {
        "dip_px": dip_px, "dip20_px": dip_deep_px, "dip_deep_px": dip_deep_px, "chase_hi": chase_hi,
        "stop_line": stop_line, "buy_lo": buy_lo, "buy_hi": buy_hi,
        "split30_px": split35_px, "split25_px": split35_px, "tp70_px": tp70_px,
        "be_px": be_px, "lock5_px": lock5_px,
        "sell_lo": sell_lo, "sell_hi": sell_hi, "bo_lo": None, "bo_hi": None,
        "hard_res": hard_res_val, "res_is_hard": res_is_hard, "hard_dist_pct": hard_dist_pct,
        "zone_squeezed": bool(res_is_hard and hard_dist_pct is not None and hard_dist_pct < HARD_RES_WARN_PCT),
        "buy_timing": f"V21.3动态买带：G3季线+广度≥45%+买入日≠周五(周五选股周一买有效)！全天开盘落在-1.0%~+1.0%({buy_lo:.2f}~{buy_hi:.2f})即有效——踩浅绿{dip_px:.2f}重仓，微红<=+1%不回踩可防踏空跟进；高开超+1%或深低开<-1%绝不碰",
        "sell_timing": f"👑D2动态走好一直拿·走坏一秒不留：走坏(破-4.5%{stop_line:.2f}/次日跌超-2%压均价/破5日线/亮破雷落红牌)立刻全砍；走好冲+3.5%({split35_px:.2f})先卖半落袋，余半抬保本({be_px:.2f})顺5日线一直拿到主升结束(封涨停豁免)",
    }


def _build_why_and_risk(s, i, pool, zones, is_loss, is_quasi_dragon, tom_res_name, hit_word=""):
    g60 = _sf(s["gain60"][i], 0.0)
    bs = _sf(s["bot_support"][i], 0.0)
    aid = _sf(s["alpha_id"][i], 0.0)
    scr_v = _sf(s["scr"][i], 0.0)
    p250 = _sf(s["pos_250"][i], 50.0)
    db = _sf(s["down_beta20"][i], 1.0)
    vr5_v = _sf(s["vr5"][i], 1.5)
    ln = int(s["lights"][i])
    dip_v, deep_v, stop_v = zones["dip_px"], zones["dip_deep_px"], zones["stop_line"]
    if pool == "LOW_QI":
        why = f"[V19.0 SS级头牌·3~4灯启] {ln}灯低位拐点+量比{vr5_v:.1f}x+筹峰{scr_v:.1f}+无大均线压制，6年全牛熊实测卖7胜率86.5%/PF 6.47，须老王验资通过"
        risk = f"仅限G3季线+满血绿灯+周一~周四开仓！09:45后踩-0.5%~-0.8%({deep_v:.2f}~{dip_v:.2f})拐头低吸(稳健50%/激进60%仓)，死守-4.5%({stop_v:.2f})"
    elif pool == "TU_6L":
        why = f"[V19.0 S级主力·6灯强突] 6灯全亮真突破+避开2~3x假突破坑(量比{vr5_v:.1f}x/筹峰{scr_v:.1f})，6年实测卖7胜率76.6%/卖10 PF 3.53，须老王验资通过"
        risk = f"仅限G3季线+满血绿灯+周一~周四开仓！09:45后踩{deep_v:.2f}~{dip_v:.2f}拐头低吸(稳健35%/激进45%仓)，配卖模式推荐走卖10·T+5，死守{stop_v:.2f}"
    elif pool == "DI_TO_QI":
        why = f"[V19.0 S级主力·3~4灯底→启] 近5日多图[底]接力[启]({ln}灯/量比{vr5_v:.1f}x/筹峰{scr_v:.1f})，已切5/6灯与2~3x坑，6年实测胜率77.3%/PF 4.19"
        risk = f"仅限G3季线+满血绿灯+周一~周四开仓！09:45后踩{deep_v:.2f}~{dip_v:.2f}低吸(稳健35%/激进45%仓)，死守-4.5%({stop_v:.2f})拿满T+5"
    elif pool == "XI_4L":
        why = f"[V19.0 A级补充·4灯2图吸] 4灯健康缩量回踩2图共振(筹峰{scr_v:.1f}/底峰{bs:.0f}%)，6年实测胜率64.3%/卖10 PF 2.15，作轻仓补充"
        risk = f"严格轻仓(稳健20%/激进30%仓)，09:45后踩{deep_v:.2f}~{dip_v:.2f}低吸，配卖模式推荐走卖10·T+5，死守{stop_v:.2f}"
    elif pool == "DRAGON":
        d_lbl = "⚡低位二连板副攻" if hit_word == "二板副攻" else "低位强板(观察)"
        why = f"[涨停分层观察] {d_lbl}(60日涨{g60:.1f}%) + 五灯以上共振，独立超额{aid:+.1f}%，须经老王明暗双入终审"
        risk = f"低位首板禁重仓；仅低位二连板可轻仓15%试错，破-4.5%({stop_v:.2f})认错"
    else:
        why = f"手动自选/持仓体检：250日分位{p250:.0f}%、下行Beta={db:.2f}、底峰{bs:.0f}%，按V19.0对称T+5规则盯防"
        risk = f"当前未触发V19.0四核开仓信号，空仓管住手；持仓死守-4.5%红线({stop_v:.2f})与逃顶红牌(雷/落/破)"
    return why, risk


def calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan, pool_type="KW_RES"):
    """
    V19.4 四核波段「三档硬隔离」100分制计分（与前端JS 100%对齐）：
    - 第1档(四核主战 LOW_QI/TU_6L/DI_TO_QI/XI_4L)：技术底座36~65 + 老王-25~+35 = 最高100分（仅此档可拿70~100深绿牌）
    - 第2档(观察/蓄势池 KW_RES/BOX_BREAK/DRAGON/COIL_PREP)：硬封顶 <= 65分（补齐蓄势股双流出扣分）
    - 第3档(无四核信号的自选体检 DIAG)：技术体检底座 <= 45 + 老王最多+14，总分硬封顶 <= 59分（绝不与主战高分混淆）
    """
    pt = str(pool_type or "DIAG")
    is_core = pt in ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L")
    is_obs = pt in ("KW_RES", "BOX_BREAK", "GAP_BREAK", "DRAGON", "COIL_PREP")
    raw_base = float(focus_score or 0.0)
    if is_core:
        base = min(max(raw_base, 0.0), 65.0)
        cap_max = 100
    elif is_obs:
        base = min(max(raw_base, 0.0), 54.0)
        cap_max = 65
    else:
        base = min(max(raw_base, 0.0), 45.0)
        cap_max = 59

    if lw_mp_wan is None and lw_ap_wan is None:
        return int(min(max(round(base), 0), cap_max))

    mp = float(lw_mp_wan or 0.0)
    ap = float(lw_ap_wan or 0.0)
    tot = mp + ap
    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0
    lw_score = 0.0

    if is_core or pt in ("BOX_BREAK", "GAP_BREAK"):
        if mp > 0 and ap < 0:
            lw_score = -25.0
        elif mp > 0 and ap > 0:
            lw_score = 18.0 + (min(tot_pct * 3.0, 17.0) if has_amt else min(tot / 180.0, 17.0))
        elif ap > 0 and mp <= 0:
            lw_score = (14.0 + (min(ap_pct * 2.8, 16.0) if has_amt else min(ap / 200.0, 16.0))) if (tot >= 0 or ap >= abs(mp) * 0.55) else 2.0
        else:
            lw_score = -22.0 if ((has_amt and tot_pct <= -1.5) or tot <= -500.0) else -6.0
    elif pt == "COIL_PREP":
        if mp > 0 and ap > 0:
            lw_score = 11.0
        elif ap > 0 and mp <= 0:
            lw_score = 8.0 if tot >= 0 else 2.0
        elif mp > 0 and ap < 0:
            lw_score = -18.0
        elif mp < 0 and ap < 0:
            lw_score = -18.0
        else:
            lw_score = -8.0 if tot < 0 else 0.0
    elif pt == "DRAGON":
        if mp > 0 and ap < 0:
            lw_score = -25.0
        elif mp > 0 and ap > 0:
            lw_score = (12.0 + (min(tot_pct * 2.0, 8.0) if has_amt else min(tot / 250.0, 8.0))) if (not has_amt or tot_pct >= 1.2) else 4.0
        elif ap > 0 and mp <= 0:
            lw_score = (10.0 + (min(ap_pct * 1.8, 7.0) if has_amt else min(ap / 250.0, 7.0))) if ((tot >= 0 or ap >= abs(mp) * 0.70) and (not has_amt or ap_pct >= 1.2)) else -12.0
        else:
            lw_score = -20.0
    else:
        # 第3档自选体检：老王只做加减分修正（+14封顶），总分绝不超过59，流出压低
        if mp > 0 and ap < 0:
            lw_score = -18.0
        elif mp > 0 and ap > 0:
            lw_score = min(tot_pct * 3.0, 5.0) if (has_amt and tot_pct < 1.2) else (8.0 + (min(tot_pct * 1.5, 6.0) if has_amt else min(tot / 300.0, 6.0)))
        elif ap > 0 and mp <= 0:
            if has_amt and ap_pct < 1.2:
                lw_score = min(ap_pct * 2.5, 4.0)
            elif tot >= 0:
                lw_score = 7.0 + (min(ap_pct * 1.5, 5.0) if has_amt else min(ap / 300.0, 5.0))
            elif ap >= abs(mp) * 0.65:
                lw_score = min(3.0 + (ap_pct * 0.8 if has_amt else ap / 500.0), 6.0)
            else:
                lw_score = -10.0
        else:
            lw_score = -18.0

    return int(min(max(round(base + lw_score), 0), cap_max))

def analyze_stock_v98(
    q,
    idx_map,
    stock_to_hy,
    is_live_intraday,
    from_open,
    force_detail=False,
    pick_flags=None,
    market_breadth=None,
    engine_flags=None,
    return_series=False,
    df_override=None,
    has_real_amount_override=None,
):
    """
    V19.0 单股全量分析入口（支持传入 df_override 共享K线，方便与第二套系统零重复拉取融合！）
    """
    if pick_flags is None:
        pick_flags = (env_flag("PICK_3_ACTIVE", True), env_flag("PICK_2_ACTIVE", True), False, False)
    if engine_flags is None:
        engine_flags = (env_flag("USE_KEYWORD", True), env_flag("USE_DRAGON", True), False, False)

    if df_override is not None:
        df = df_override.copy()
        data_src = "共享K线(双系统零重复拉取)"
        has_real_amount = bool(has_real_amount_override)
    else:
        df, data_src, has_real_amount = fetch_daily_kline(q["symbol"], days=280, qfq=True)
        if df.empty:
            return (None, None) if return_series else None
        qd = q.get("date")
        if qd:
            live_row = {
                "date": qd, "open": q["open"], "high": q["high"], "low": q["low"],
                "close": q["close"], "vol": q["vol"], "amount": q["amount"],
                "turn_hist": q["turnover"] if q.get("turnover", 0) > 0 else np.nan,
            }
            if df["date"].iloc[-1] == qd:
                for k, v in live_row.items():
                    df.iloc[-1, df.columns.get_loc(k)] = v
            elif qd > df["date"].iloc[-1]:
                df = pd.concat([df, pd.DataFrame([live_row])], ignore_index=True)

    if len(df) < 60:
        return (None, None) if return_series else None

    nm = str(q.get("name", "")).upper()
    code_s = str(q.get("code", "")).strip()
    is_valid_mb = (
        (code_s.startswith("60") or code_s.startswith("00"))
        and ("ST" not in nm) and (not nm.startswith("S")) and ("退" not in nm)
    )
    peer_name, peer_close_map = get_peer_benchmark(q.get("float_mv", 50.0))
    s = compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_close_map, peer_name=peer_name,
        capital=q.get("capital", 1.0), is_valid_mb=is_valid_mb, is_live_intraday=is_live_intraday,
        from_open=from_open, has_real_amount=has_real_amount, chip_lookback=300,
    )
    n = s["n"]
    i = n - 1
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    cls = classify_bar_signal(
        s, i, pick_flags=pick_flags, engine_flags=engine_flags,
        is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth,
        mv=float(q.get("float_mv") or 50.0),
    )
    pool = cls["pool"]
    if (pool is None) and (not force_detail):
        return (None, s) if return_series else None
    if pool is None:
        pool = "DIAG"

    time_phase = get_time_phase(is_live_intraday, from_open)
    ln = int(s["lights"][i])
    mr_val = _sf(s["tom_res"][i])
    cu_val = _sf(s["chip_up"][i], -1.0)
    gp_val = _sf(s["gap_res"][i], -1.0)
    if s["m_real_res"][i] >= 900000.0:
        tom_res_name = "短压"
    elif gp_val > 0 and abs(mr_val - gp_val) < 0.003:
        tom_res_name = "跳空缺口"
    elif cu_val > 0 and abs(mr_val - cu_val) < 0.003:
        tom_res_name = "筹码主峰"
    elif abs(mr_val - _sf(s["m120"][i], -1.0)) < 0.003 or abs(mr_val - _sf(s["m250"][i], -1.0)) < 0.003:
        tom_res_name = "半年年线"
    elif abs(mr_val - _sf(s["h60"][i], -1.0)) < 0.003 or abs(mr_val - _sf(s["h120"][i], -1.0)) < 0.003:
        tom_res_name = "阶段前高"
    elif abs(mr_val - _sf(s["ma60"][i], -1.0)) < 0.003:
        tom_res_name = "60线"
    elif abs(mr_val - _sf(s["cost60"][i], -1.0)) < 0.003:
        tom_res_name = "60日成本"
    else:
        tom_res_name = "20日前高" if abs(mr_val - _sf(s["h20"][i], -1.0)) < 0.003 else "短压"

    zones = calc_four_color_zones(s, i, pool, tom_res_name, is_live_intraday, is_quasi_dragon=cls["is_quasi_dragon"], hit_word=cls.get("hit_word", ""))
    why_pick, core_risk = _build_why_and_risk(s, i, pool, zones, is_loss, cls["is_quasi_dragon"], tom_res_name, hit_word=cls.get("hit_word", ""))
    bad_red_tags, bad_yellow_tags = calc_bad_tags(s, i)
    bad_red_reasons = calc_bad_reasons(s, i)
    def_code = (
        1 if s["brk"][i] else 2 if s["nuke"][i] else 3 if s["bad_bomb"][i] else 4 if s["ho_brk"][i] else
        5 if s["fake_bo"][i] else 6 if s["mine_core"][i] else 7 if s["stag3"][i] else 8 if s["bleed"][i] else
        9 if s["good_bomb"][i] else 38 if pool == "DRAGON" else 10 if s["zt"][i] else 11 if s["touch_sell"][i] else
        13 if (s["rs_che_raw"][i] and not s["rs_xi"][i]) else 14 if (s["alert_raw"][i] and not s["rs_tu"][i]) else 0
    )
    status_code = 0 if not s["normal_mb"][i] else (def_code if def_code > 0 else (33 if s["rs_tu"][i] else (22 if s["rs_gong"][i] else (23 if s["rs_tui"][i] else (25 if s["rs_xi"][i] else (30 if s["vcp_dot"][i] else 31))))))
    C_i, vwap_i = _sf(s["C"][i]), _sf(s["vwap"][i])
    bs_i = _sf(s["bot_support"][i], 30.0)
    c1_risk = bool(cls["has_fatal_risk"] and (not s["zt"][i]) and (pool == "DIAG"))

    if pool == "LOW_QI":
        c1_cmd = "指令:【SS级·低灯启】V19.0头牌拐点启动"
    elif pool == "TU_6L":
        c1_cmd = "指令:【S级·6灯强突】V19.0放量真突破"
    elif pool == "DI_TO_QI":
        c1_cmd = "指令:【S级·底→启】V19.0底部接力启动"
    elif pool == "XI_4L":
        c1_cmd = "指令:【A级·4灯吸】V19.0缩量回踩低吸"
    elif pool == "DRAGON":
        c1_cmd = f"指令:【{cls.get('hit_word') or '低位强龙'}】共振+{ln}灯，须老王终审"
    elif s["zt"][i]:
        c1_cmd = "指令:【涨停】持仓格局守均价，空仓绝不追高"
    elif c1_risk:
        c1_cmd = "指令:【避险/排雷】触发七大风控红线"
    elif C_i >= s["bbi"][i]:
        c1_cmd = "指令:【生命线上】按V19.0对称T+5执行"
    else:
        c1_cmd = "指令:【弱势观望】生命线下方管住手"

    z_state = (
        "红柱加速流入｜" if (s["zj_flow"][i] >= 0 and s["zj_flow"][i] >= s["zj_flow"][i - 1]) else (
            "黄柱流入减速｜" if s["zj_flow"][i] >= 0 else (
                "青柱水下回升｜" if s["zj_flow"][i] > s["zj_flow"][i - 1] else "蓝柱持续流出｜"
            )
        )
    )
    s_state = "底峰厚锁仓" if (s["scr"][i] <= 18 and bs_i >= 45) else ("筹码高度锁仓" if s["scr"][i] <= 15 else ("筹码较集中" if s["scr"][i] <= 24 else "筹码较分散"))
    c2_top = f"{z_state}{s_state}｜成本比{s['cost_ratio'][i]:.2f}"
    if s["zj_po"][i]:
        c2_bot = "日线估算资金:【破】有效放量破零轴转空（终审以老王为准）"
    elif s["zj_luo"][i]:
        c2_bot = "日线估算资金:【落】高位放量派发/背离（终审以老王为准）"
    elif s["zj_che"][i]:
        c2_bot = "日线估算资金:【撤】资金断流撤退（终审以老王为准）"
    elif pool in V19_CORE_POOLS:
        c2_bot = "日线估算资金:V19.0四核多头共振，待老王明暗盘终审确认"
    else:
        c2_bot = "日线估算资金:平稳/弱势区，一切资金终审以老王明暗盘为准"

    l3_txt = "3量能亮" if s["l3"][i] else ("3量能缩" if s["vol_shrink"][i] else ("3量能热" if s["vol_hot"][i] else "3量能冷"))
    c3_top = (
        f"{'1大势亮' if s['l1'][i] else '1大势灭'} {'2多空亮' if s['l2'][i] else '2多空灭'} {l3_txt} "
        f"{'4承接亮' if s['l4'][i] else '4承接灭'} {'5动能亮' if s['l5'][i] else '5动能灭'} {'6拐点亮' if s['l6'][i] else '6拐点灭'}"
    )
    c3_bot = f"{ln}亮{6 - ln}灭｜{'👑3~4灯黄金启区' if 3 <= ln <= 4 else ('🚀6灯强突允许区' if ln == 6 else ('⚠️5灯非主战区' if ln == 5 else '🚫0~2灯极弱禁买区'))}"
    c4_top_txt = f"浅绿低吸{zones['dip_deep_px']:.2f}~{zones['dip_px']:.2f}｜防针损(-4.5%){zones['stop_line']:.2f}｜卖7半{zones['split30_px']:.2f}/卖10锁{zones['sell_hi']:.2f}({tom_res_name})"
    c4_bot_txt = f"买：{zones['buy_timing']} ｜ 卖：{zones['sell_timing']}"

    w = min(75, n)
    st = n - w
    c1_marks, c2_marks, c4_pos_bars, c4_neg_bars, c2_bars = [], [], [], [], []
    l_rows = [[] for _ in range(6)]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    for k in range(st, n):
        idx_k = k - st
        for flag, lbl, col, pos in [
            (s["m_tu"][k], "突", "#38bdf8", "low"),
            (s["m_gong"][k], "攻", "#ff3b30", "low"),
            (s["m_tui"][k], "推", "#00e5ff", "low"),
            (s["m_xi"][k], "吸", "#ffd60a", "low"),
            (s["m_qi"][k], "启", "#c084fc", "low"),
            (s["m_di"][k], "底", "#facc15" if s["di_res_cnt"][k] >= 2 else "#94a3b8", "low"),
            (s["m_luo"][k], "落", "#ff4dff", "high"),
            (s["m_po"][k], "破", "#00b34d", "high"),
        ]:
            if flag:
                c1_marks.append([idx_k, clean_num(L[k] * 0.985 if pos == "low" else H[k] * 1.015), lbl, col, pos])
        zf = _sf(s["zj_flow"][k])
        zf_p = _sf(s["zj_flow"][k - 1]) if k > 0 else zf
        zcol = "#ff3b30" if (zf >= 0 and zf >= zf_p) else ("#ffd60a" if zf >= 0 else ("#00e5ff" if zf > zf_p else "#2f7cff"))
        c2_bars.append({"value": clean_num(zf, 1), "itemStyle": {"color": zcol}})
        for flag, lbl, col, side in [
            (s["zj_tu"][k], "突", "#38bdf8", 1),
            (s["zj_gong"][k], "攻", "#ff3b30", 1),
            (s["zj_tui"][k], "推", "#00e5ff", 1),
            (s["zj_xi"][k], "吸", "#ffd60a", 1),
            (s["zj_qi"][k], "启", "#c084fc", 1),
            (s["zj_di"][k], "底", "#facc15" if s["di_res_cnt"][k] >= 2 else "#94a3b8", -1),
            (s["zj_luo"][k], "落", "#ff4dff", 1),
            (s["zj_po"][k], "破", "#00d966", -1),
            (s["zj_che"][k], "撤", "#00aa44", -1),
        ]:
            if flag:
                yv = max(zf, 0) + 6 if side > 0 else min(zf, 0) - 6
                c2_marks.append([idx_k, clean_num(yv, 1), lbl, col])
        l3c = "#ff3b30" if s["l3"][k] else ("#00e5ff" if s["vol_shrink"][k] else ("#ffd60a" if s["vol_hot"][k] else "#555555"))
        row_cols = [
            "#ff3b30" if s["l1"][k] else "#00a844",
            "#ff3b30" if s["l2"][k] else "#00a844",
            l3c,
            "#ff3b30" if s["l4"][k] else "#00a844",
            "#ff3b30" if s["l5"][k] else "#00a844",
            "#ff3b30" if s["l6"][k] else "#00a844",
        ]
        for r_i in range(6):
            l_rows[r_i].append(row_cols[r_i])
        p_val, p_lbl, p_col = 0, "", "#444"
        if s["good_zt"][k]:
            p_val, p_lbl, p_col = 5.4, "龙", "#f43f5e"
        elif s["rs_tu"][k]:
            p_val, p_lbl, p_col = 4.8, "突", "#38bdf8"
        elif s["rs_gong"][k]:
            p_val, p_lbl, p_col = 5.2, "攻", "#ff453a"
        elif s["rs_tui"][k]:
            p_val, p_lbl, p_col = 4.2, "推", "#ffd60a"
        elif s["rs_xi"][k]:
            p_val, p_lbl, p_col = 3.5, "吸", "#00e5ff"
        elif s["rs_di_qi"][k]:
            p_val, p_lbl, p_col = 3.8, "底启", "#c084fc"
        elif s["rs_di"][k]:
            p_val, p_lbl, p_col = 2.6, "底", "#facc15" if s["di_res_cnt"][k] >= 2 else "#94a3b8"
        c4_pos_bars.append({"value": p_val, "lbl": p_lbl, "itemStyle": {"color": p_col}})
        n_val, n_lbl, n_col = 0, "", "#444"
        if s["r_po"][k]:
            n_val, n_lbl, n_col = -5.0, "破", "#00d966"
        elif s["r_zha"][k]:
            n_val, n_lbl, n_col = -4.5, "炸", "#00dd00"
        elif s["r_lei"][k]:
            n_val, n_lbl, n_col = -4.0, "雷", "#00aa00"
        elif s["r_luo"][k]:
            n_val, n_lbl, n_col = -3.6, "落", "#ff4dff"
        elif s["r_yin"][k]:
            n_val, n_lbl, n_col = -3.2, "阴", "#008800"
        elif s["r_ya"][k]:
            n_val, n_lbl, n_col = -2.7, "压", "#008cff"
        elif s["r_che"][k]:
            n_val, n_lbl, n_col = -2.2, "撤", "#64d2ff"
        c4_neg_bars.append({"value": n_val, "lbl": n_lbl, "itemStyle": {"color": n_col}})

    chart_data = {
        "dates": [d[5:] for d in s["dates"][st:]],
        "ohlc": [[clean_num(O[k]), clean_num(C[k]), clean_num(L[k]), clean_num(H[k])] for k in range(st, n)],
        "ma5": [clean_num(x) for x in s["ma5"][st:]],
        "life": [clean_num(s["base_def"][k]) if C[k] >= s["bbi"][k] else None for k in range(st, n)],
        "brk_line": [clean_num(s["bbi"][k]) if C[k] < s["bbi"][k] else None for k in range(st, n)],
        "ma60": [clean_num(x) for x in s["ma60"][st:]],
        "up_rail": [clean_num(x) for x in s["up_rail"][st:]],
        "dn_rail": [clean_num(x) for x in s["dn_rail"][st:]],
        "c1_marks": c1_marks,
        "c2_bars": c2_bars,
        "c2_ma": [clean_num(x, 1) for x in s["zj_ma"][st:]],
        "c2_marks": c2_marks,
        "l_rows": l_rows,
        "c4_pos": c4_pos_bars,
        "c4_neg": c4_neg_bars,
        "squeeze": [1 if s["vcp_dot"][k] else 0 for k in range(st, n)],
        "c4_er": [clean_num(s["er10"][k] * 4.0, 2) for k in range(st, n)],
    }

    if time_phase == "CALL_AUCTION":
        v98_tag = f"集合竞价｜{ln}灯"
    elif pool == "LOW_QI":
        v98_tag = f"👑SS级[低灯启]｜{cls['hit_cnt']}图·{ln}灯·评{cls.get('v156_score', 0):.0f}"
    elif pool == "TU_6L":
        v98_tag = f"🚀S级[6灯强突]｜{cls['hit_cnt']}图·{ln}灯·评{cls.get('v156_score', 0):.0f}"
    elif pool == "DI_TO_QI":
        v98_tag = f"🔥S级[底→启]｜{cls['hit_cnt']}图·{ln}灯·评{cls.get('v156_score', 0):.0f}"
    elif pool == "XI_4L":
        v98_tag = f"💧A级[4灯吸]｜{cls['hit_cnt']}图·{ln}灯·评{cls.get('v156_score', 0):.0f}"
    elif pool == "KW_RES":
        v98_tag = f"🧪观察[{cls['hit_word']}]｜{cls['hit_cnt']}图·{ln}灯·暗盘盲测"
    elif pool == "DRAGON":
        v98_tag = f"🐉龙头[{cls['hit_word']}]｜{cls['hit_cnt']}图·{ln}灯"
    else:
        v98_tag = f"自选体检｜{ln}灯·{cls['safety_grade']}"

    pos_cons = get_v19_position_pct(pool, mode="conservative", hit_word=cls.get("hit_word", ""))
    pos_aggr = get_v19_position_pct(pool, mode="aggressive", hit_word=cls.get("hit_word", ""))
    pos_pct_out = get_v19_position_pct(pool, mode=V19_RISK_MODE, hit_word=cls.get("hit_word", ""))
    now_ts_str = get_bj_now().strftime("%Y-%m-%d %H:%M:%S")

    res_obj = {
        "sys_id": "SYS1_V190",
        "version": SYSTEM_VERSION,
        "pool": pool, "pool_type": pool, "v17_tier": cls.get("v17_tier", "NONE"),
        "matched_engines": cls["matched_engines"], "engine_scores": cls["engine_scores"],
        "tech_date": s["dates"][i], "tech_ts": now_ts_str, "tech_close": clean_num(C_i, 2),
        "v98_tag": v98_tag, "data_src": data_src,
        "hy_name": s["peer_name"], "peer_name": s["peer_name"], "hy_ok": bool(s["peer_valid"][i]), "hy_is_proxy": False,
        "is_zt": bool(s["zt"][i]), "board_cnt": int(s["board_cnt"][i]), "is_quasi_dragon": cls["is_quasi_dragon"],
        "is_loss": is_loss, "is_low_val": is_low_val, "pe_ttm": q.get("pe_ttm"), "pb": q.get("pb"),
        "safety_grade": cls["safety_grade"], "time_phase": time_phase,
        "vol_ratio": round(float(s["ratio"]), 4),
        "vol_ratio5": clean_num(s["vr5"][i], 2),
        "vwap": clean_num(vwap_i, 2), "vwap_hold": bool(s["vwap_hold"][i]),
        "hit_cnt": cls["hit_cnt"], "hit_word": cls["hit_word"],
        "hit_charts": "+".join(cls["hit_charts"]) if cls["hit_charts"] else "未达门槛",
        "lamp_exempt": False, "has_fatal_risk": cls["has_fatal_risk"],
        "bad_red_tags": bad_red_tags, "bad_yellow_tags": bad_yellow_tags, "bad_red_reasons": bad_red_reasons,
        "blocked_reason": cls["blocked_reason"],
        "focus_score": cls["focus_score"], "v156_score": clean_num(cls.get("v156_score", 0.0), 1),
        "min_tech_score": cls["min_tech_score"], "min_total_score": cls["min_total_score"],
        "featured_min_score": FEATURED_MIN_SCORE,
        "lights": ln, "scr": clean_num(s["scr"][i], 1), "bot_support": clean_num(bs_i, 1),
        "rr": clean_num(s["rr"][i], 2), "hard_res": zones.get("hard_res"),
        "res_is_hard": bool(zones.get("res_is_hard", False)), "hard_dist_pct": zones.get("hard_dist_pct"),
        "alpha_id": clean_num(s["alpha_id"][i], 2), "down_res": clean_num(s["down_res15"][i], 2),
        "beta20": clean_num(s["beta20"][i], 2), "down_beta20": clean_num(s["down_beta20"][i], 2),
        "pos_250": clean_num(s["pos_250"][i], 1), "ma_glue": clean_num(s["ma_glue"][i], 1),
        "cost_ratio": clean_num(s["cost_ratio"][i], 2),
        "box_amp20": clean_num(s["box_amp20"][i], 1), "box_pos20": clean_num(s["box_pos20"][i], 0),
        "vcr": clean_num(s["vcr"][i], 2), "er10": clean_num(s["er10"][i], 2),
        "vcp_coil": bool(s["vcp_coil"][i]), "vcp_tight": bool(s["vcp_tight"][i]), "vol_dry": bool(s["vol_dry"][i]),
        "alpha": clean_num(s["alpha_day"][i], 2), "alpha_hy": clean_num(s["alpha_id"][i], 2),
        "rs_pan": clean_num(s["rs_pan"][i], 2), "rs_hy": clean_num(s["rs_peer"][i], 2),
        "code": code_s, "name": q.get("name", code_s), "mv": clean_num(q.get("float_mv", 0), 0),
        "close": clean_num(C_i, 2), "pct": clean_num(s["pct"][i], 2),
        "turn": clean_num(s["real_turn"][i] if s["zt"][i] else s["turn"][i], 1),
        "amt_yi": clean_num(s["est_amt"][i] / 1e8, 2),
        "raw_amt_wan": clean_num(s["A"][i] / 10000.0, 1), "amt_wan": clean_num(s["A"][i] / 10000.0, 1),
        "winner": clean_num(s["winner"][i], 1), "gain60": clean_num(s["gain60"][i], 1),
        "vwap_tag": "均线上" if s["vwap_hold"][i] else "均线下",
        "status_code": status_code,
        "pos_pct": pos_pct_out,
        "pos_pct_conservative": pos_cons,
        "pos_pct_aggressive": pos_aggr,
        "rec_sell_mode_pair": get_recommended_sell_mode(pool, mode="balanced_pair"),
        "zones": zones, "why_pick": why_pick, "core_risk": core_risk,
        "price_xi": zones["dip_px"], "price_xi_deep": zones["dip_deep_px"],
        "price_bo": zones["sell_lo"], "price_sell": zones["sell_hi"], "price_stop": zones["stop_line"],
        "today_res": clean_num(s["today_res"][i], 2), "tom_def": zones["stop_line"], "def_label": "V19防针损(-4.5%)",
        "tom_res": clean_num(s["tom_res"][i], 2), "tom_res_name": tom_res_name,
        "c1_cmd": c1_cmd, "c2_top": c2_top, "c2_bot": c2_bot, "c3_top": c3_top, "c3_bot": c3_bot,
        "c4_top": c4_top_txt, "c4_bot": c4_bot_txt, "chart": chart_data,
    }
    return (res_obj, s) if return_series else res_obj



# ==============================================================================
# V19.2 插件式自描述内核层（四核波段系统 · 20人投研委员会专家锁定版）
# 设计铁律：
# 1) 全系统自动化执行：所有经6年1921主板股验证的最优参数全部集中锁定在 SYS1_PLUGIN_CONFIG 中，
#    日后微调任何参数只需改此表，网页标尺、盘中闹钟、前向追踪自动同步生效，绝不牵一发而动全身。
# 2) 四级串行一票否决漏斗：个股硬伤/老王出逃 -> 老王验资 -> 大盘/周五锁 -> 精准买点与仓位，
#    彻底杜绝“暗盘大流出还喊好票暂锁、还算买多少股”的两张皮误导！
# 3) 融合6年超短实验室唯一全指标胜出升级：卖7·T+1破位速砍·T+5闭环 + 孤狼预警 / 同业共振徽章。
# 4) 全界面纯中文大白话输出（严禁向前端泄漏英文代码缩写）。
# ==============================================================================

SYS1_PLUGIN_CONFIG = {
    "strategy_id": "sys1_quad",
    "room_name": "🏆 三核波段",
    "room_short": "三核波段",
    "room_desc": "V21.3 6年2934只主板实测瘦身定版 · 仅留低灯启/底→启/6灯强突三大王牌 · 动态买带(-1%~+1%) · 走好顺5日线一直拿/走坏秒砍",
    "quick_guide": [
        "【瘦身三大王牌】👑皇冠·低位启动(首选/胜率78.4%) ＞ 🔥火焰·底部接力(PF 2.33) ≈ 🚀火箭·放量强突(PF 2.18)；已永久砍掉弱势水滴吸与箱体倍阳。",
        "【开仓三道总闸】上证与中证1000双站20日线且至少其一站60日季线 ＋ 全主板暖盘(涨超45%且3日均超45%) ＋ 实际买入日≠周五(周五盘后选股周一买正常放行！)。",
        "【动态买带(防踏空)】不死等水下！全天开盘在 -1.0% ~ +1.0% 黄金带即有效：踩浅绿(-0.5%)重仓最优，微红(0%~+1.0%)不回踩也可防踏空跟进；高开超+1.0%或深低开<-1.0%绝对不碰！",
        "【D2动态卖法(走好一直拿·走坏一秒不留)】破-4.5%硬损/次日跌超-2%压均价/破5日线/亮破雷落红牌立刻全砍；走好冲+3.5%先卖半落袋，余半抬保本顺5日线一直吃到主升结束(封涨停豁免)。",
    ],
    "tier_meta": {
        "LOW_QI": {"priority": 1, "tier": "SS", "icon": "👑", "cn_name": "皇冠·低位启动", "hist_win": 78.4, "short_why": "底部刚亮3~4盏灯、温和放量拐头、筹码锁仓且上方无半年/年线压制"},
        "DI_TO_QI": {"priority": 2, "tier": "S", "icon": "🔥", "cn_name": "火焰·底部接力", "hist_win": 71.4, "short_why": "前5日探明底部信号后接力启动，位置低、筹码干净"},
        "TU_6L": {"priority": 2, "tier": "S", "icon": "🚀", "cn_name": "火箭·放量强突", "hist_win": 68.4, "short_why": "6盏灯全亮放量突破整理箱体，已避开假突破量能陷阱"},
        "XI_4L": {"priority": 8, "tier": "WEAK", "icon": "💧", "cn_name": "已淘汰·水滴吸", "hist_win": 50.0, "short_why": "V21.3已移出主战池，仅保留旧记录兼容"},
        "KW_RES": {"priority": 8, "tier": "WEAK", "icon": "⚡", "cn_name": "普通共振(非主战)", "hist_win": 50.0, "short_why": "非核心三核形态，不占主战仓位"},
        "BOX_BREAK": {"priority": 8, "tier": "WEAK", "icon": "📦", "cn_name": "已淘汰·箱体倍阳", "hist_win": 37.6, "short_why": "6年负期望(-0.40%)已永久淘汰"},
        "DRAGON": {"priority": 8, "tier": "WEAK", "icon": "🐉", "cn_name": "旧观察·强板", "hist_win": 52.6, "short_why": "已由系统二高换手分歧首板狙击枪接管"},
        "COIL_PREP": {"priority": 5, "tier": "PREP", "icon": "🔭", "cn_name": "蓄势预备(未点火)", "hist_win": 0.0, "short_why": "箱体压紧蓄势中，未放量站上箱顶前不提前买"},
        "DIAG": {"priority": 9, "tier": "NONE", "icon": "🩺", "cn_name": "自选体检", "hist_win": 0.0, "short_why": "当前未触发三核波段开仓信号，仅作持仓或自选体检"},
    },
    "entry": {
        "dip_ratio": 0.995,          # -0.5% 浅绿重仓最香位
        "dip_deep_ratio": 0.990,     # -1.0% 动态买带下沿(跌破<-1%不碰)
        "chase_max_ratio": 1.010,    # +1.0% 温和微红防踏空上限(>+1%绝对禁区)
        "open_min_pct": -1.0,        # 次日开盘下限 -1.0%
        "open_max_pct": 1.0,         # 次日开盘上限 +1.0%
        "buy_start_hm": "09:30",     # 全天条件触发
    },
    "exit": {
        "stop_ratio": 0.955,         # -4.5% 走坏硬损一秒不留
        "stop_pct": -4.5,
        "t1_early_cut_pct": -2.0,    # 买入次日跌超-2%压均价14:50速砍
        "t1_cut_hm": "14:50",
        "split_half_pct": 3.5,       # +3.5% 先卖半落袋
        "be_pct": 0.2,               # 余半保本底线 +0.2%
        "trend_ma_days": 5,          # 余半顺5日线一直拿，破5日线或亮红牌秒清
        "tp_full_pct": 7.0,          # 参考冲高提醒位
        "sell10_arm_be_pct": 2.5,
        "sell10_arm_lock_pct": 6.0,
        "sell10_lock_pct": 5.0,
        "max_hold_days": 30,         # 动态状态机无5天死锁，走好最长可拿30天
    },
    "laowang": {
        "t0_outflow_veto_pct": -1.8,
        "t1_yellow_pct": -1.5,
        "t1_red_veto_pct": -3.0,
        "raw_outflow_veto_wan": -500.0,
        "min_rank_score": 60,
    },
    "risk_modes": {
        "conservative": {
            "key": "conservative",
            "cn_name": "🛡️ 稳健3仓·D2顺5日线",
            "max_pos": 3,
            "weights": {"SS": 45, "S": 35, "A": 20},
            "sell_mode": "D2_SPLIT_MA5",
            "desc": "最多3仓·动态买带(-1%~+1%)·走好+3.5%卖半余半保本顺5日线一直拿，走坏秒砍(6年3槽全正收益，最大回撤仅-3.2%~-3.5%)",
        },
        "balanced_pair": {
            "key": "balanced_pair",
            "cn_name": "🎯 稳健3仓·卖7速砍T5",
            "max_pos": 3,
            "weights": {"SS": 50, "S": 35, "A": 20},
            "sell_mode": "SELL7_T1CUT_T5",
            "desc": "最多3仓·+3.5%卖半余半保本冲+7%或第5天清，6年连续全正收益、回撤仅-4.7%",
        },
        "aggressive": {
            "key": "aggressive",
            "cn_name": "🚀 激进2仓·D2集中火力",
            "max_pos": 2,
            "weights": {"SS": 50, "S": 50, "A": 25},
            "sell_mode": "D2_SPLIT_MA5",
            "desc": "最多2仓集中火力(极品重仓50%)·动态买带(-1%~+1%)·D2走好一直拿走坏秒砍，6年+106.1%、胜率72.9%、PF 4.02",
        },
    },
}


def get_sys1_plugin_manifest():
    """插件自描述清单：供调度层与手机界面自动生成房间、图例与规则小抄"""
    return {
        "strategy_id": SYS1_PLUGIN_CONFIG["strategy_id"],
        "room_name": SYS1_PLUGIN_CONFIG["room_name"],
        "room_short": SYS1_PLUGIN_CONFIG["room_short"],
        "room_desc": SYS1_PLUGIN_CONFIG["room_desc"],
        "quick_guide": list(SYS1_PLUGIN_CONFIG["quick_guide"]),
        "risk_modes": SYS1_PLUGIN_CONFIG["risk_modes"],
        "chart_kind": "quad_5charts",
    }


def build_sys1_exit_profile(pool, risk_mode="conservative"):
    """生成写入持仓保险箱的专属退出规则（买入即锁定，日后改策略不误伤老持仓）"""
    ex = SYS1_PLUGIN_CONFIG["exit"]
    rm = SYS1_PLUGIN_CONFIG["risk_modes"].get(risk_mode, SYS1_PLUGIN_CONFIG["risk_modes"]["conservative"])
    sm = rm["sell_mode"]
    if sm == "D2_SPLIT_MA5":
        rule_id = "sys1_d2_split_ma5"
        rule_cn = "三核·D2走好(+3.5%卖半顺5日线)走坏秒砍"
    else:
        rule_id = "sys1_s7_t1cut_t5"
        rule_cn = "三核·卖7卖半+次日速砍(5天)"
    return {
        "strategy_id": SYS1_PLUGIN_CONFIG["strategy_id"],
        "rule_id": rule_id,
        "rule_cn": rule_cn,
        "stop_pct": ex["stop_pct"],
        "t1_early_cut_pct": ex["t1_early_cut_pct"],
        "t1_cut_hm": ex["t1_cut_hm"],
        "split_half_pct": ex["split_half_pct"],
        "be_pct": ex["be_pct"],
        "tp_full_pct": ex["tp_full_pct"],
        "sell10_arm_be_pct": ex["sell10_arm_be_pct"],
        "sell10_arm_lock_pct": ex["sell10_arm_lock_pct"],
        "sell10_lock_pct": ex["sell10_lock_pct"],
        "max_hold_days": ex["max_hold_days"],
    }


def _fmt_wan_cn(v):
    if v is None:
        return "未查"
    f = float(v)
    sign = "+" if f > 0 else ("-" if f < 0 else "")
    af = abs(f)
    return f"{sign}{af / 10000.0:.2f}亿" if af >= 10000.0 else f"{sign}{af:.0f}万"


def build_sys1_price_ruler(cur_px, ref_close, is_holding=False, hold_cost=0.0, half_sold=False, hold_half_px=0.0, is_t1_watch=False, is_prep=False, trig_px=0.0, box_floor=0.0):
    """生成四核波段专属横向价格标尺数据（所有价位均带一键复制标签，全大白话中文）"""
    en = SYS1_PLUGIN_CONFIG["entry"]
    ex = SYS1_PLUGIN_CONFIG["exit"]
    px = round(float(cur_px or 0.0), 2)
    rc = round(float(ref_close or px or 0.0), 2)

    if is_holding and hold_cost > 0:
        hc = round(float(hold_cost), 3)
        stop_px = round(hc * ex["stop_ratio"], 2)
        t1_cut_px = round(hc * (1.0 + ex["t1_early_cut_pct"] / 100.0), 2)
        be_px = round(max(0.01, 2.0 * hc - hold_half_px * 0.998 + hc * 0.002), 2) if (half_sold and hold_half_px > 0) else round(hc * (1.0 + ex["be_pct"] / 100.0), 2)
        split_px = round(hc * (1.0 + ex["split_half_pct"] / 100.0), 2)
        tp_px = round(hc * (1.0 + ex["tp_full_pct"] / 100.0), 2)
        stage = "🚨 已破硬止损" if (px > 0 and px < stop_px) else ("🔥 冲破+7%全清线" if px >= tp_px else ("🎯 到达+3%卖半区" if px >= split_px else ("🛡️ 保本线之上" if px >= be_px else "🔵 成本防守区")))
        return {
            "mode": "holding",
            "title": f"💼 持仓防守价格尺（成本 {hc:.2f} · 现价 {px:.2f}）",
            "stage": stage,
            "cur_px": px,
            "stop_line": stop_px,
            "buy_lo": t1_cut_px,
            "buy_hi": be_px,
            "sell_lo": split_px,
            "sell_hi": tp_px,
            "items": [
                {"key": "stop", "label": "🔴 硬止损(-4.5%)", "price": stop_px, "copy": f"{stop_px:.2f}", "tone": "bad"},
                {"key": "t1cut", "label": "⚡ 次日速砍(-2%)", "price": t1_cut_px, "copy": f"{t1_cut_px:.2f}", "tone": "warn"},
                {"key": "split", "label": "🎯 先卖半(+3%)", "price": split_px, "copy": f"{split_px:.2f}", "tone": "good"},
                {"key": "tp", "label": "🔥 全清线(+7%)", "price": tp_px, "copy": f"{tp_px:.2f}", "tone": "hi"},
            ],
        }

    if is_prep and trig_px > 0:
        tp_v = round(float(trig_px), 2)
        fl_v = round(float(box_floor or tp_v * 0.94), 2)
        return {
            "mode": "prep",
            "title": f"🔭 箱体蓄势价格尺（现价 {px:.2f} · 未点火前暂不买）",
            "stage": "⚡ 触箱顶点火价" if px >= tp_v else ("🚨 破箱底淘汰" if (px > 0 and px < fl_v) else "🔭 箱内蓄势观望"),
            "cur_px": px,
            "stop_line": fl_v,
            "buy_lo": round(tp_v * 0.996, 2),
            "buy_hi": tp_v,
            "sell_lo": round(tp_v * 1.035, 2),
            "sell_hi": round(tp_v * 1.060, 2),
            "items": [
                {"key": "floor", "label": "🔴 箱底淘汰线", "price": fl_v, "copy": f"{fl_v:.2f}", "tone": "bad"},
                {"key": "trig", "label": "⚡ 箱顶点火价", "price": tp_v, "copy": f"{tp_v:.2f}", "tone": "good"},
                {"key": "t1", "label": "🎯 突破初目标", "price": round(tp_v * 1.035, 2), "copy": f"{round(tp_v * 1.035, 2):.2f}", "tone": "hi"},
                {"key": "t2", "label": "🔥 突破高目标", "price": round(tp_v * 1.060, 2), "copy": f"{round(tp_v * 1.060, 2):.2f}", "tone": "warn"},
            ],
        }

    dip_opt = round(rc * en["dip_ratio"], 2) if rc > 0 else 0.0
    dip_lo = round(rc * en["dip_deep_ratio"], 2) if rc > 0 else 0.0
    chase_hi = round(rc * en.get("chase_max_ratio", 1.010), 2) if rc > 0 else 0.0
    stop_px = round(dip_opt * ex["stop_ratio"], 2) if dip_opt > 0 else 0.0
    split_px = round(dip_opt * (1.0 + ex["split_half_pct"] / 100.0), 2) if dip_opt > 0 else 0.0
    tp_px = round(dip_opt * (1.0 + ex["tp_full_pct"] / 100.0), 2) if dip_opt > 0 else 0.0
    stage = (
        "📅 今日出信号·明日全天生效" if (not is_t1_watch)
        else ("🚨 跌破硬止损/深低开禁买" if (px > 0 and px < dip_lo * 0.998)
              else ("🟢 黄金浅绿区(最香重仓)" if (px > 0 and dip_lo <= px <= dip_opt * 1.003)
                    else ("🟢 温和微红区(防踏空可买)" if (px > 0 and dip_opt * 1.003 < px <= chase_hi * 1.001)
                          else "🔴 超+1%追高禁区·绝不碰")))
    )
    return {
        "mode": "t1_buy" if is_t1_watch else "t0_plan",
        "title": f"{'🎯 今日动态买带执行尺' if is_t1_watch else '📋 明日动态买带预案尺'}（昨收 {rc:.2f} · 现价 {px:.2f}）",
        "stage": stage,
        "cur_px": px,
        "stop_line": stop_px,
        "buy_lo": dip_lo,
        "buy_hi": chase_hi,
        "sell_lo": split_px,
        "sell_hi": tp_px,
        "items": [
            {"key": "stop", "label": "🔴 硬止损(-4.5%)", "price": stop_px, "copy": f"{stop_px:.2f}", "tone": "bad"},
            {"key": "dip_lo", "label": "🟢 浅绿最香(-0.5%)", "price": dip_opt, "copy": f"{dip_opt:.2f}", "tone": "good"},
            {"key": "dip_hi", "label": "🟢 防踏空上限(+1%)", "price": chase_hi, "copy": f"{chase_hi:.2f}", "tone": "good"},
            {"key": "split", "label": "🎯 先卖半(+3.5%)", "price": split_px, "copy": f"{split_px:.2f}", "tone": "hi"},
        ],
    }


def evaluate_sys1_plugin_card(
    res,
    g3_gate=None,
    lw_eval=None,
    lw_mp_wan=None,
    lw_ap_wan=None,
    is_t1_watch=False,
    sig_close=0.0,
    sector_info=None,
    risk_mode="conservative",
    is_holding=False,
    hold_info=None,
):
    """
    四核波段系统「四级串行一票否决漏斗」+ 纯中文大白话诊断卡片生成器：
    - 严格按顺序裁决：第1关(个股硬伤与老王出逃) -> 第2关(老王待验) -> 第3关(大盘/周五锁) -> 第4关(精准买卖与仓位)
    - 只要第1关触发（如天正电气暗盘流出-824万、综合分47分），直接判“不合格·直接放弃”，仓位强制清零，绝不误报“好票暂锁”！
    """
    cfg = SYS1_PLUGIN_CONFIG
    en = cfg["entry"]
    ex = cfg["exit"]
    lw_cfg = cfg["laowang"]

    pt = str((res or {}).get("pool_type") or (res or {}).get("pool") or "DIAG")
    tmeta = cfg["tier_meta"].get(pt, cfg["tier_meta"]["DIAG"])
    is_core = pt in V19_CORE_POOLS
    cur_px = float((res or {}).get("close") or (res or {}).get("price") or 0.0)
    ref_c = float(sig_close) if (is_t1_watch and float(sig_close or 0.0) > 0) else cur_px
    lights = int((res or {}).get("lights") or 0)
    raw_amt_wan = float((res or {}).get("raw_amt_wan") or (res or {}).get("amt_wan") or 0.0)
    rank_score = calc_final_rank_score(
        (res or {}).get("focus_score") or 0,
        lw_mp_wan, lw_ap_wan, raw_amt_wan, pool_type=pt
    )

    # 板块孤狼 / 同业共振（仅作防雷提醒与轻微提示，绝不追高潮板块）
    sec = sector_info or {}
    is_lone_wolf = bool(sec.get("is_lone_wolf", False))
    peer_res_cnt = int(sec.get("peer_sig_cnt") or 0)
    sec_badge = ""
    if peer_res_cnt >= 2:
        sec_badge = f"🤝 同业共振({peer_res_cnt}只)"
    elif is_lone_wolf:
        sec_badge = "⚠️ 弱势孤狼板块(谨防一日游)"

    # 解析老王三层透视（若外部传入 laowang_engine 结论则优先采用，否则按内置严格规则兜底）
    has_lw = (lw_mp_wan is not None) or (lw_ap_wan is not None)
    mp = float(lw_mp_wan or 0.0) if has_lw else 0.0
    ap = float(lw_ap_wan or 0.0) if has_lw else 0.0
    tot = mp + ap
    tot_pct = (tot / raw_amt_wan * 100.0) if (has_lw and raw_amt_wan > 0) else None

    lw_red = False
    lw_yellow = False
    lw_red_reason = ""
    lw_summary_cn = "尚未查老王明暗盘（准备动手前先点「验老王」确认主力真假）"

    if isinstance(lw_eval, dict) and lw_eval.get("tier"):
        lw_red = (lw_eval["tier"] == "red")
        lw_yellow = (lw_eval["tier"] == "yellow")
        lw_red_reason = str(lw_eval.get("veto_reason") or lw_eval.get("summary") or "")
        lw_summary_cn = str(lw_eval.get("summary") or lw_summary_cn)
    elif has_lw:
        if mp > 0 and ap < 0:
            lw_red = True
            lw_red_reason = f"老王明盘拉升{_fmt_wan_cn(mp)}、暗盘偷跑{_fmt_wan_cn(ap)}，典型明拉暗砸诱多出货"
        elif is_t1_watch:
            if (tot_pct is not None and tot_pct <= lw_cfg["t1_red_veto_pct"]) or (tot_pct is None and tot <= lw_cfg["raw_outflow_veto_wan"]):
                lw_red = True
                lw_red_reason = f"老王全天净流出{_fmt_wan_cn(tot)}" + (f"（占成交{tot_pct:.1f}%，已超-3%撤退红线）" if tot_pct is not None else "（主力暗盘大幅撤退）")
            elif tot_pct is not None and tot_pct <= lw_cfg["t1_yellow_pct"]:
                lw_yellow = True
        else:
            if (tot_pct is not None and tot_pct <= lw_cfg["t0_outflow_veto_pct"]) or (tot_pct is None and tot <= lw_cfg["raw_outflow_veto_wan"]):
                lw_red = True
                lw_red_reason = f"启动日老王净流出{_fmt_wan_cn(tot)}" + (f"（占成交{tot_pct:.1f}%）" if tot_pct is not None else "") + "，主力并未真金进场"
            elif not (ap > 0 and (mp > 0 or tot >= 0 or ap >= abs(mp) * 0.55)):
                lw_red = True
                lw_red_reason = f"启动日老王暗盘{_fmt_wan_cn(ap)}、明盘{_fmt_wan_cn(mp)}，未达到主力真流入标准"

        if lw_red:
            lw_summary_cn = f"🔴 {lw_red_reason}"
        elif lw_yellow:
            lw_summary_cn = f"🟡 今日全天净流出{_fmt_wan_cn(tot)}（占成交{tot_pct:.1f}%，处于分歧警戒区，未触-3%红线）"
        else:
            lw_summary_cn = f"🟢 明盘{_fmt_wan_cn(mp)} / 暗盘{_fmt_wan_cn(ap)}（合计{_fmt_wan_cn(tot)}，主力资金健康承接）"

    # 构建横向价格标尺
    hinfo = hold_info or {}
    ruler = build_sys1_price_ruler(
        cur_px=cur_px,
        ref_close=ref_c,
        is_holding=is_holding,
        hold_cost=float(hinfo.get("hold_cost") or 0.0),
        half_sold=float(hinfo.get("hold_half_sell_px") or 0.0) > 0,
        hold_half_px=float(hinfo.get("hold_half_sell_px") or 0.0),
        is_t1_watch=is_t1_watch,
        is_prep=(pt == "COIL_PREP"),
        trig_px=float((res or {}).get("trigger_price") or 0.0),
        box_floor=float((res or {}).get("box_floor") or 0.0),
    )

    exit_profile = build_sys1_exit_profile(pt, risk_mode=risk_mode)
    base_pos_cons = get_v19_position_pct(pt, mode="conservative")
    base_pos_aggr = get_v19_position_pct(pt, mode="aggressive")
    base_pos_cur = base_pos_aggr if risk_mode == "aggressive" else base_pos_cons
    # 若命中黄灯缓冲或孤狼预警，自动提示半仓谨慎
    eff_pos_cur = int(round(base_pos_cur * 0.5)) if (lw_yellow or is_lone_wolf) else base_pos_cur

    # 1) 现状大白话
    scr_v = (res or {}).get("scr")
    win_v = (res or {}).get("winner")
    status_line = (
        f"现价 {cur_px:.2f}（{float((res or {}).get('pct') or 0.0):+.2f}%），"
        f"6项强弱灯亮 {lights} 盏，形态归属「{tmeta['icon']} {tmeta['cn_name']}」——{tmeta['short_why']}。"
    )
    if scr_v is not None and win_v is not None:
        status_line += f"当前筹码集中度 {scr_v:.1f}、获利盘 {win_v:.0f}%。"
    if sec_badge:
        status_line += f" {sec_badge}。"

    # 2) 如果是持仓，直接走持仓大白话守护
    if is_holding and float(hinfo.get("hold_cost") or 0.0) > 0:
        hc = float(hinfo["hold_cost"])
        pnl = (cur_px - hc) / hc * 100.0 if (hc > 0 and cur_px > 0) else 0.0
        hd = int(hinfo.get("hold_trade_days") or 0)
        stop_px = ruler["stop_line"]
        split_px = ruler["sell_lo"]
        t1_cut_px = ruler["buy_lo"]
        if pnl <= ex["stop_pct"]:
            st_code, tone, headline = "HOLD_STOP", "stop", f"🔴 触及-4.5%硬止损({pnl:+.1f}%) · 立刻砍仓"
            action_line = f"现价 {cur_px:.2f} 已跌破硬止损线 {stop_px:.2f}，严格执行止损纪律立刻市价卖出，保住本金！"
        elif hd == 1 and pnl <= ex["t1_early_cut_pct"] and (not bool((res or {}).get("vwap_hold", True))):
            st_code, tone, headline = "HOLD_T1_CUT", "stop", f"⚡ 触发次日破位速砍({pnl:+.1f}%) · 尾盘清仓"
            action_line = f"买入第1天跌超-2%(破{t1_cut_px:.2f})且压在分时均价下方，说明点火失败；6年实测14:50提前速砍可显著降低回撤，果断换现金！"
        elif bool((res or {}).get("bad_red_tags")) and (not bool((res or {}).get("is_zt"))):
            rtags = "/".join(list((res or {}).get("bad_red_tags") or []))
            st_code, tone, headline = "HOLD_BAD_RED", "stop", f"🔴 形态走坏亮【{rtags}】红牌({pnl:+.1f}%) · 一秒不留立刻清"
            action_line = f"四联图触发【{rtags}】走坏信号，严格执行“走坏一秒不留”纪律立刻清仓落袋/避险！"
        elif pnl >= ex["split_half_pct"] and not (float(hinfo.get("hold_half_sell_px") or 0.0) > 0):
            st_code, tone, headline = "HOLD_SPLIT", "warn", f"🎯 达到+3.5%卖半线({pnl:+.1f}%) · 先卖一半落袋"
            action_line = f"现价已冲上 {split_px:.2f}，先卖一半把安全垫揣兜里；余半把止损抬到保本成本线，只要不破5日线且无红牌就一直拿着吃主升！"
        elif hd >= ex["max_hold_days"]:
            st_code, tone, headline = "HOLD_T5", "warn", f"⏰ 趋势已拿满{hd}天 · 尾盘顺势闭环"
            action_line = f"已顺势持有{hd}天（当前{pnl:+.1f}%），若未封涨停则在尾盘兑现利润。"
        else:
            st_code, tone, headline = "HOLD_SAFE", "hold", f"💼 趋势走好持有中（第{hd}天 · {pnl:+.1f}%）"
            action_line = f"走好就一直拿着不设死天数！下守硬止损 {stop_px:.2f}（次日跌超-2%压均价14:50速砍，破5日线或亮破/雷/落红牌立刻走）；上冲 {split_px:.2f}(+3.5%)先卖一半。"
        return {
            "strategy_id": cfg["strategy_id"],
            "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"],
            "tier_cn": tmeta["cn_name"],
            "priority": tmeta["priority"],
            "hist_win": tmeta["hist_win"],
            "status": st_code,
            "tone": tone,
            "allow_buy": False,
            "show_position": False,
            "suggested_pos_pct": 0,
            "pos_cons_pct": base_pos_cons,
            "pos_aggr_pct": base_pos_aggr,
            "rank_score": rank_score,
            "headline": headline,
            "sec_badge": sec_badge,
            "ruler": ruler,
            "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": lw_summary_cn,
                "action_line": action_line,
            },
        }

    # ==================== 四级串行一票否决漏斗（非持仓） ====================
    # 第 1 关：非四核 / 个股硬伤 / 老王出逃 -> 直接一票否决，强制不显示股数！
    hard_reasons = []
    if not is_core:
        hard_reasons.append(f"当前形态为「{tmeta['cn_name']}」，未命中四核主战形态")
    if bool((res or {}).get("is_loss")):
        hard_reasons.append("业绩亏损股，系统硬铁律一票否决")
    red_tags = list((res or {}).get("bad_red_tags") or [])
    if bool((res or {}).get("has_fatal_risk")) or red_tags:
        hard_reasons.append(f"盘面触发排雷红牌【{'/'.join(red_tags) if red_tags else '风险'}】")
    if lw_red:
        hard_reasons.append(lw_red_reason)
    if has_lw and rank_score < lw_cfg["min_rank_score"]:
        hard_reasons.append(f"验资后综合得分仅 {rank_score} 分（低于 {lw_cfg['min_rank_score']} 分及格线）")

    if hard_reasons:
        first_why = hard_reasons[0]
        has_red_kill = bool(lw_red or (res or {}).get("is_loss") or (res or {}).get("has_fatal_risk") or red_tags)
        if has_red_kill:
            rank_score = min(rank_score, 40 if is_core else 35)
        return {
            "strategy_id": cfg["strategy_id"],
            "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"],
            "tier_cn": tmeta["cn_name"],
            "priority": tmeta["priority"],
            "hist_win": tmeta["hist_win"],
            "status": "REJECT",
            "tone": "stop",
            "allow_buy": False,
            "show_position": False,
            "suggested_pos_pct": 0,
            "pos_cons_pct": 0,
            "pos_aggr_pct": 0,
            "rank_score": rank_score,
            "headline": f"❌ 不合格·直接放弃（{'主力暗盘出逃' if lw_red else ('亏损/红牌' if (res or {}).get('is_loss') or red_tags else '未达主战标准')}）",
            "sec_badge": sec_badge,
            "ruler": ruler,
            "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": lw_summary_cn,
                "action_line": f"直接放弃，绝不买进！否决原因：{'；'.join(hard_reasons)}。",
            },
        }

    # 第 2 关：老王尚未验资 -> 暂存待验区，不进今日可买
    if not has_lw:
        return {
            "strategy_id": cfg["strategy_id"],
            "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"],
            "tier_cn": tmeta["cn_name"],
            "priority": tmeta["priority"],
            "hist_win": tmeta["hist_win"],
            "status": "WAIT_LW",
            "tone": "warn",
            "allow_buy": False,
            "show_position": False,
            "suggested_pos_pct": 0,
            "pos_cons_pct": base_pos_cons,
            "pos_aggr_pct": base_pos_aggr,
            "rank_score": rank_score,
            "headline": f"⏳ 形态达标({tmeta['icon']}{tmeta['cn_name']}) · 待点「验老王」终审",
            "sec_badge": sec_badge,
            "ruler": ruler,
            "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": lw_summary_cn,
                "action_line": "形态已过四核门槛，但还没查老王明暗盘。请先点「验老王」，确认主力不是明拉暗砸、大额出逃后再放行买点。",
            },
        }

    # 第 3 关：股票和老王都过关，再查大盘季线/满血绿灯/周五锁
    gate = g3_gate or {}
    if not bool(gate.get("allow_open", True)):
        lock_list = list(gate.get("lock_reasons") or ["当前大盘或周五禁开新仓"])
        lock_cn = " ＋ ".join(lock_list)
        return {
            "strategy_id": cfg["strategy_id"],
            "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"],
            "tier_cn": tmeta["cn_name"],
            "priority": tmeta["priority"],
            "hist_win": tmeta["hist_win"],
            "status": "MACRO_LOCK",
            "tone": "warn",
            "allow_buy": False,
            "show_position": False,
            "suggested_pos_pct": 0,
            "pos_cons_pct": base_pos_cons,
            "pos_aggr_pct": base_pos_aggr,
            "rank_score": rank_score,
            "headline": f"🚫 股票与资金合格 · 遇今日大盘/时间红锁暂不开仓",
            "sec_badge": sec_badge,
            "ruler": ruler,
            "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": lw_summary_cn,
                "action_line": f"个股与老王资金均已合格，但今日触发总闸拦截（{lock_cn}），严守纪律今日管住手不开新仓，等下个暖盘周一至周四再做。",
            },
        }

    # 第 4 关：全关通过 -> 精准区分 今日新选(明日吸) vs 次日T+1低吸执行
    dip_lo, dip_hi, stop_px, split_px = ruler["buy_lo"], ruler["buy_hi"], ruler["stop_line"], ruler["sell_lo"]
    caution_note = ""
    if lw_yellow:
        caution_note = "（今日资金处于黄灯分歧带，仓位已自动减半谨慎试吸）"
    elif is_lone_wolf:
        caution_note = "（所在板块偏弱无涨停助攻，仓位已自动减半防一日游）"

    # 质量分级标注（V21.2 6年实测：获利盘<=65% 或 换手<=5.0% 为极品重仓区，大亏率仅2.6%）
    is_prime_q = bool((win_v is not None and float(win_v) <= 65.0) or (float((res or {}).get("turn") or 9.9) <= 5.0))
    prime_tag = "【👑极品重仓达标】" if is_prime_q else "【标准三核】"

    if not is_t1_watch:
        return {
            "strategy_id": cfg["strategy_id"],
            "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"],
            "tier_cn": tmeta["cn_name"],
            "priority": tmeta["priority"],
            "hist_win": tmeta["hist_win"],
            "status": "T0_READY",
            "tone": "wait",
            "allow_buy": False,
            "show_position": True,
            "suggested_pos_pct": eff_pos_cur,
            "pos_cons_pct": base_pos_cons,
            "pos_aggr_pct": base_pos_aggr,
            "rank_score": rank_score,
            "headline": f"📋 今日新选过关{prime_tag} · 明日动态买带 {dip_lo:.2f}~{dip_hi:.2f}",
            "sec_badge": sec_badge,
            "ruler": ruler,
            "exit_profile": exit_profile,
            "plain_diag": {
                "status_line": status_line,
                "money_line": lw_summary_cn,
                "action_line": f"今日收盘 {ref_c:.2f}，严禁尾盘追买！明日全天落在 -1.0%~+1.0% 动态买带（{dip_lo:.2f}~{dip_hi:.2f}）即有效：踩浅绿重仓，微红不回踩可防踏空跟进，超+1.0%或低于-1.0%绝不碰！建议 {eff_pos_cur}% 仓位{caution_note}；买后挂硬损 {stop_px:.2f}，走好+3.5%卖半顺5日线一直拿。",
            },
        }

    # T+1 全天动态买带执行判定（-1.0% ~ +1.0% 黄金带全放行，> +1.0% 或 < -1.0% 严格拦截）
    in_golden_band = (cur_px > 0 and dip_lo <= cur_px <= dip_hi * 1.001)
    too_high = (cur_px > dip_hi * 1.001)
    too_low = (cur_px > 0 and cur_px < dip_lo)
    st_code = "BUY_TRIGGER" if in_golden_band else "T1_WAIT_DIP"
    tone = "buy" if in_golden_band else ("warn" if too_high else "stop" if too_low else "wait")
    if in_golden_band:
        is_green_opt = cur_px <= ref_c * 0.998
        headline = f"🟢 已入动态买带({dip_lo:.2f}~{dip_hi:.2f}·{'浅绿最香' if is_green_opt else '微红防踏空'}) · {eff_pos_cur}%仓"
        action_line = f"现价 {cur_px:.2f} 正处于 -1.0%~+1.0% 黄金动态买带内（{dip_lo:.2f}~{dip_hi:.2f}）！老王主力健康即可全天介入 {eff_pos_cur}% 仓位{caution_note}；买后挂硬损 {stop_px:.2f}，走坏一秒不留、走好冲 {split_px:.2f}(+3.5%)先卖半余半顺5日线一直拿。"
    elif too_high:
        headline = f"🚫 已高开超+1%禁区(>{dip_hi:.2f}) · 绝不追高，等回落"
        action_line = f"现价 {cur_px:.2f} 已超出 +1.0% 安全上限（6年实测 +1%~+2.5% 追高大亏率42.9%），严禁追高！只有回落进 {dip_lo:.2f}~{dip_hi:.2f} 再看。"
    else:
        headline = f"⚠️ 低开跌破-1%下沿(<{dip_lo:.2f}) · 谨防走弱不接飞刀"
        action_line = f"现价 {cur_px:.2f} 跌破 -1.0% 黄金带下沿，说明盘口偏弱，暂不盲接飞刀，等翻回 {dip_lo:.2f} 之上且老王暗盘翻正再评估。"
    return {
        "strategy_id": cfg["strategy_id"],
        "room_name": cfg["room_name"],
        "tier_icon": tmeta["icon"],
        "tier_cn": tmeta["cn_name"],
        "priority": tmeta["priority"],
        "hist_win": tmeta["hist_win"],
        "status": st_code,
        "tone": tone,
        "allow_buy": True,
        "show_position": True,
        "suggested_pos_pct": eff_pos_cur,
        "pos_cons_pct": base_pos_cons,
        "pos_aggr_pct": base_pos_aggr,
        "rank_score": rank_score,
        "headline": headline,
        "sec_badge": sec_badge,
        "ruler": ruler,
        "exit_profile": exit_profile,
        "plain_diag": {
            "status_line": status_line,
            "money_line": lw_summary_cn,
            "action_line": action_line,
        },
    }


# ==================== V19.4 全维度筹码与盘口深度体检引擎（两套策略 + 自选通用） ====================
def build_chip_deep_audit(
    df_ohlcv,
    res,
    lw_eval=None,
    sector_info=None,
    ruler=None,
    is_holding=False,
):
    """
    基于免费 300 日 K 线 160 档严格因果三角衰减筹码分布 + 量价结构 + 老王明暗盘 + 板块共振，
    输出有凭有据的大白话实战解剖单与 24 档横向筹码峰图数据（零未来函数、零编造）。
    """
    res = res or {}
    cur_px = float(res.get("close") or res.get("price") or 0.0)
    pct_v = float(res.get("pct") or 0.0)
    turn_v = float(res.get("turn") or 0.0)
    mv_yi = float(res.get("mv") or 0.0)
    amt_wan = float(res.get("raw_amt_wan") or res.get("amt_wan") or 0.0)
    lw = lw_eval if isinstance(lw_eval, dict) else {}
    sec = sector_info if isinstance(sector_info, dict) else {}
    ru = ruler if isinstance(ruler, dict) else {}

    if df_ohlcv is None or df_ohlcv.empty or len(df_ohlcv) < 25 or cur_px <= 0:
        return None

    O = df_ohlcv["open"].to_numpy(dtype=float)
    H = df_ohlcv["high"].to_numpy(dtype=float)
    L = df_ohlcv["low"].to_numpy(dtype=float)
    C = df_ohlcv["close"].to_numpy(dtype=float)
    V = df_ohlcv["vol"].to_numpy(dtype=float)
    n = len(C)
    cur_px = cur_px if cur_px > 0 else float(C[-1])

    # 1) 严格因果 300 日 160 档三角衰减筹码分布（与 calc_chip_metrics 完全同源）
    bins = 160
    start = max(0, n - 300)
    lo = float(np.min(L[start:])) - 0.01
    hi = float(np.max(H[start:])) + 0.01
    if hi <= lo + 1e-6:
        return None

    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=float)
    turn_hist = df_ohlcv["turn_hist"].to_numpy(dtype=float) if "turn_hist" in df_ohlcv.columns else np.full(n, np.nan)
    cap_est = (mv_yi * 1e8 / max(cur_px, 0.01) / 100.0) if mv_yi > 0 else max(float(np.mean(V[-20:])) * 35.0, 1.0)
    fallback_t = V / max(cap_est, 1.0)
    raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    t_arr = np.clip(raw_t, 0.001, 0.95)

    for i in range(start, n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        li, hi_i, ci = float(L[i]), float(H[i]), float(C[i])
        if hi_i <= li + 1e-6:
            idx = int(np.clip(np.searchsorted(grid, ci), 0, bins - 1))
            chips[idx] += t
        else:
            mid = (float(O[i]) + hi_i + li + ci) / 4.0
            mask = (grid >= li) & (grid <= hi_i)
            if np.any(mask):
                g = grid[mask]
                w = np.where(
                    g <= mid,
                    (g - li) / max(mid - li, 1e-6),
                    (hi_i - g) / max(hi_i - mid, 1e-6),
                )
                w = np.maximum(w, 0.1)
                chips[mask] += t * (w / np.sum(w))
            else:
                idx = int(np.clip(np.searchsorted(grid, mid), 0, bins - 1))
                chips[idx] += t

    tot = float(np.sum(chips))
    if tot <= 0:
        return None
    probs = chips / tot
    cdf = np.cumsum(probs)

    win_pct = round(float(np.sum(probs[grid <= cur_px])) * 100.0, 1)
    c15 = round(float(grid[int(np.clip(np.searchsorted(cdf, 0.15), 0, bins - 1))]), 2)
    c85 = round(float(grid[int(np.clip(np.searchsorted(cdf, 0.85), 0, bins - 1))]), 2)
    scr_val = round((c85 - c15) / max(c85 + c15, 0.01) * 100.0, 1)

    # 平滑寻峰：精准找到主力主峰成本价，以及是否存在“双峰对峙”
    kernel = np.array([0.15, 0.2, 0.3, 0.2, 0.15])
    smooth = np.convolve(probs, kernel, mode="same")
    peak_idx = int(np.argmax(smooth))
    main_peak_px = round(float(grid[peak_idx]), 2)
    dev_peak_pct = round((cur_px - main_peak_px) / max(main_peak_px, 0.01) * 100.0, 1)

    # 上方 +2% ~ +12% 近区套牢盘、上方全部套牢盘、脚下 -10% ~ 0% 支撑筹码厚度
    m_ov212 = (grid > cur_px * 1.02) & (grid <= cur_px * 1.12)
    ov_2_12_pct = round(float(np.sum(probs[m_ov212])) * 100.0, 1)
    ov_all_pct = round(float(np.sum(probs[grid > cur_px * 1.015])) * 100.0, 1)
    m_sup010 = (grid >= cur_px * 0.90) & (grid <= cur_px * 1.01)
    sup_0_10_pct = round(float(np.sum(probs[m_sup010])) * 100.0, 1)

    # 识别上方套牢主峰（若上方套牢占比 >= 8%）
    up_mask = grid > cur_px * 1.02
    up_peak_px = 0.0
    if np.any(up_mask) and float(np.sum(probs[up_mask])) >= 0.08:
        up_idxs = np.where(up_mask)[0]
        up_best = up_idxs[int(np.argmax(smooth[up_idxs]))]
        up_peak_px = round(float(grid[up_best]), 2)

    # 识别脚下底峰
    dn_mask = (grid >= cur_px * 0.85) & (grid <= cur_px * 1.01)
    dn_peak_px = main_peak_px
    if np.any(dn_mask) and float(np.sum(probs[dn_mask])) >= 0.10:
        dn_idxs = np.where(dn_mask)[0]
        dn_best = dn_idxs[int(np.argmax(smooth[dn_idxs]))]
        dn_peak_px = round(float(grid[dn_best]), 2)

    # 2) 精准计算第一强压位与第一硬支撑位（综合筹码峰 + 60日前高 + 60日均线 + 生命线/10日线）
    ma10_v = float(np.mean(C[-10:])) if n >= 10 else cur_px
    ma20_v = float(np.mean(C[-20:])) if n >= 20 else cur_px
    ma60_v = float(np.mean(C[-60:])) if n >= 60 else cur_px
    high60_v = round(float(np.max(H[max(0, n - 60):n - 1])), 2) if n >= 5 else round(cur_px * 1.08, 2)
    high20_v = round(float(np.max(H[max(0, n - 20):n - 1])), 2) if n >= 5 else round(cur_px * 1.05, 2)

    # 找近40日内爆量长阴高点作为套牢反压参考
    v20_avg = float(np.mean(V[max(0, n - 25):n])) if n >= 5 else 1.0
    bear_hi_px = 0.0
    for k in range(max(0, n - 40), n - 1):
        if C[k] < O[k] * 0.97 and V[k] >= v20_avg * 1.6 and H[k] > cur_px * 1.02:
            if bear_hi_px == 0.0 or H[k] < bear_hi_px:
                bear_hi_px = round(float(H[k]), 2)

    res_cands = []
    if up_peak_px > cur_px * 1.015:
        res_cands.append((up_peak_px, "头顶套牢重峰"))
    if bear_hi_px > cur_px * 1.015:
        res_cands.append((bear_hi_px, "前期放量阴线高点"))
    if ma60_v > cur_px * 1.015:
        res_cands.append((round(ma60_v, 2), "60日季线压制"))
    if high20_v > cur_px * 1.02:
        res_cands.append((high20_v, "近20日箱体前高"))
    if high60_v > cur_px * 1.025:
        res_cands.append((high60_v, "近60日波段前高"))

    if res_cands:
        res_cands.sort(key=lambda x: x[0])
        first_res_px, first_res_src = res_cands[0]
    else:
        first_res_px, first_res_src = round(cur_px * 1.12, 2), "创近期新高(头顶无历史套牢)"

    up_space_pct = round((first_res_px - cur_px) / cur_px * 100.0, 1)

    # 第一硬支撑位
    stop_line_v = float(ru.get("stop_line") or round(cur_px * 0.955, 2))
    sup_cands = []
    if dn_peak_px <= cur_px * 1.005 and dn_peak_px >= cur_px * 0.88:
        sup_cands.append((dn_peak_px, "筹码底峰成本"))
    if ma10_v <= cur_px * 1.005 and ma10_v >= cur_px * 0.90:
        sup_cands.append((round(ma10_v, 2), "10日均线"))
    if ma20_v <= cur_px * 1.005 and ma20_v >= cur_px * 0.88:
        sup_cands.append((round(ma20_v, 2), "20日生命线"))
    if sup_cands:
        sup_cands.sort(key=lambda x: x[0], reverse=True)
        first_sup_px, first_sup_src = sup_cands[0]
    else:
        first_sup_px, first_sup_src = round(stop_line_v, 2), "风控硬止损线"

    dn_risk_pct = round(max((cur_px - stop_line_v) / cur_px * 100.0, 2.5), 1)
    rr_space = round(up_space_pct / max(dn_risk_pct, 1.0), 2)

    # 3) 近 10 日涨跌吸筹量比（UDV10）
    udv10 = 1.0
    if n >= 12:
        up_vs, dn_vs = [], []
        for k in range(n - 10, n):
            if C[k] >= C[k - 1]:
                up_vs.append(float(V[k]))
            else:
                dn_vs.append(float(V[k]))
        avg_u = float(np.mean(up_vs)) if up_vs else 0.0
        avg_d = float(np.mean(dn_vs)) if dn_vs else max(avg_u * 0.5, 1.0)
        udv10 = round(avg_u / max(avg_d, 1.0), 2) if avg_u > 0 else 0.6

    # 4) 筹码形态判定
    has_dual_peak = bool(up_peak_px > cur_px * 1.04 and ov_2_12_pct >= 18.0 and sup_0_10_pct >= 25.0)
    if scr_val <= 11.5 and ov_2_12_pct <= 12.0 and dev_peak_pct <= 12.0:
        chip_shape = "低位单峰高度密集"
    elif scr_val <= 16.0 and ov_2_12_pct <= 16.0 and dev_peak_pct <= 15.0:
        chip_shape = "主力筹码较集中"
    elif has_dual_peak:
        chip_shape = "上下双峰夹击(上方压顶)"
    elif dev_peak_pct >= 16.0:
        chip_shape = "偏离主峰高位获利发散"
    elif ov_2_12_pct >= 22.0:
        chip_shape = "上方套牢筹码压顶"
    else:
        chip_shape = "筹码中等分散"

    # 5) 拉升轻重度综合评分（0~100，4维真实数据证据链）
    ease_sc = 50
    ev_good, ev_bad = [], []

    # 维度①：头顶近压套牢盘
    if ov_2_12_pct <= 8.0:
        ease_sc += 20
        ev_good.append(f"头顶+2%~+12%套牢仅{ov_2_12_pct}%（近乎真空无抛压）")
    elif ov_2_12_pct <= 15.0:
        ease_sc += 10
        ev_good.append(f"头顶+2%~+12%套牢{ov_2_12_pct}%（抛压较轻）")
    elif ov_2_12_pct >= 25.0:
        ease_sc -= 22
        ev_bad.append(f"头顶+2%~+12%压了{ov_2_12_pct}%重套牢盘（一拉就遇解套砸盘）")
    else:
        ease_sc -= 8
        ev_bad.append(f"头顶+2%~+12%存在{ov_2_12_pct}%套牢阻力")

    # 维度②：脚下锁仓 + 10日吸筹量比
    if sup_0_10_pct >= 55.0 and scr_val <= 14.0:
        ease_sc += 12
        ev_good.append(f"脚下-10%~0%堆了{sup_0_10_pct}%锁仓筹码(集中度{scr_val})")
    elif sup_0_10_pct < 25.0:
        ease_sc -= 10
        ev_bad.append(f"脚下筹码支撑偏薄(仅{sup_0_10_pct}%)，跌下来承接弱")

    if udv10 >= 1.25:
        ease_sc += 10
        ev_good.append(f"近10日阳线吸筹量比{udv10}倍（涨放量跌缩量）")
    elif udv10 < 0.85:
        ease_sc -= 10
        ev_bad.append(f"近10日吸筹量比仅{udv10}倍（下跌放量反弹无量）")

    # 维度③：盈亏空间比与主峰偏离度
    if rr_space >= 1.8:
        ease_sc += 8
        ev_good.append(f"距第一压力位({first_res_px:.2f})还有+{up_space_pct}%空间(盈亏比{rr_space}:1)")
    elif rr_space < 1.0:
        ease_sc -= 14
        ev_bad.append(f"距第一压力位({first_res_px:.2f})仅+{up_space_pct}%，盈亏比仅{rr_space}:1（空间太窄）")

    if dev_peak_pct >= 15.0:
        ease_sc -= 12
        ev_bad.append(f"现价已高于主峰成本+{dev_peak_pct}%，获利盘厚易随时兑现")

    # 维度④：老王明暗盘交叉虚实印证 + 板块活跃度
    lw_tier = str(lw.get("tier") or "none")
    has_lw = bool(lw.get("has_lw"))
    if has_lw:
        mp_w = float(lw.get("mp_wan") or 0.0)
        ap_w = float(lw.get("ap_wan") or 0.0)
        tp_v = lw.get("tot_pct")
        tp_s = f"(占成交{tp_v:+.1f}%)" if tp_v is not None else ""
        if lw_tier == "red":
            ease_sc -= 25
            ev_bad.append(f"老王明盘{_fmt_wan_cn(mp_w)}/暗盘{_fmt_wan_cn(ap_w)}{tp_s}主力撤退或明拉暗砸，严防诱多")
        elif lw_tier == "green":
            ease_sc += 14
            ev_good.append(f"老王明盘{_fmt_wan_cn(mp_w)}/暗盘{_fmt_wan_cn(ap_w)}{tp_s}真金进场锁筹")
        elif lw_tier == "yellow":
            ease_sc -= 4
            ev_bad.append(f"老王资金轻度分歧{tp_s}，需防盘中洗盘")
    else:
        ev_bad.append("尚未查老王明暗盘，主力临盘真假待确认")

    if sec.get("is_lone_wolf"):
        ease_sc -= 8
        ev_bad.append("所属行业今日偏弱孤狼，缺板块资金助攻易冲高回落")
    elif int(sec.get("peer_sig_cnt") or 0) >= 2:
        ease_sc += 6
        ev_good.append(f"同行业有{int(sec['peer_sig_cnt'])}只共振走强，有板块效应助攻")
    if 0 < amt_wan < 5000.0:
        ease_sc -= 6
        ev_bad.append(f"当日成交额仅{amt_wan/10000:.2f}亿偏冷清，谨防横盘磨人")

    ease_sc = int(min(max(ease_sc, 5), 98))
    if ease_sc >= 72 and lw_tier != "red":
        pull_grade, pull_tone = "🟢 阻力轻·容易拉升", "good"
    elif ease_sc >= 48 and lw_tier != "red":
        pull_grade, pull_tone = "🟡 阻力适中·看承接", "warn"
    else:
        pull_grade, pull_tone = "🔴 压顶/出逃·拉升困难", "bad"

    # 6) 拼接 4 段有凭有据的大白话体检正文
    dev_desc = (
        f"仅高于主峰+{dev_peak_pct}%（紧贴主力成本安全垫）" if 0 <= dev_peak_pct <= 8.0
        else (f"低于主峰{dev_peak_pct}%（处于成本下方，上攻需先过主峰）" if dev_peak_pct < 0
              else (f"已高于主峰+{dev_peak_pct}%（获利盘偏厚，追高性价比下降）" if dev_peak_pct >= 14.0
                    else f"高于主峰+{dev_peak_pct}%（处于温和脱离成本区）"))
    )
    chip_text = (
        f"【{chip_shape}】集中度 {scr_val}，获利盘 {win_pct:.0f}%。70% 核心筹码集中在 "
        f"{c15:.2f}~{c85:.2f}，主力主峰成本 {main_peak_px:.2f}；现价 {cur_px:.2f} {dev_desc}。"
    )
    pressure_text = (
        f"上方+2%~+12%套牢盘 {ov_2_12_pct}%（全上方套牢 {ov_all_pct}%），第一强压在 "
        f"{first_res_px:.2f}（{first_res_src}，距现价 +{up_space_pct}%）；"
        f"脚下-10%~0%筹码厚度 {sup_0_10_pct}%，第一硬支撑 {first_sup_px:.2f}（{first_sup_src}），"
        f"实测盈亏空间比 {rr_space}:1。"
    )
    reasons_join = []
    if ev_good:
        reasons_join.append("有利依据：" + "；".join(ev_good[:3]))
    if ev_bad:
        reasons_join.append("阻力/风险：" + "；".join(ev_bad[:3]))
    ease_text = f"【{pull_grade} · 轻重度{ease_sc}分】" + " ｜ ".join(reasons_join) + "。"

    # 价位红绿禁区（明确告诉哪里适合买、哪里绝不适合追、破哪必走）
    b_lo = float(ru.get("buy_lo") or round(max(first_sup_px, cur_px * 0.985), 2))
    b_hi = float(ru.get("buy_hi") or round(cur_px * 0.995, 2))
    chase_ban_px = round(min(first_res_px * 0.985, main_peak_px * 1.12), 2)
    if chase_ban_px <= cur_px * 1.01:
        chase_ban_px = round(cur_px * 1.03, 2)
    if lw_tier == "red" or ov_2_12_pct >= 25.0 or rr_space < 1.0:
        zone_text = (
            f"当前不适合买！{'老王资金亮红灯出逃' if lw_tier == 'red' else '上方套牢重压且空间不足'}，"
            f"强买上涨概率偏低；只有等彻底消化 {first_res_px:.2f} 压力且老王暗盘翻正后再看，破 {stop_line_v:.2f} 严禁抄底。"
        )
    else:
        zone_text = (
            f"🟢 适合低吸区：{b_lo:.2f}~{b_hi:.2f}（贴近支撑垫且盈亏比最优）；"
            f"🔴 不适合追高：{chase_ban_px:.2f} 以上（逼近 {first_res_px:.2f} 压力带，追进上涨空间变窄易回落）；"
            f"破 {stop_line_v:.2f} 说明筹码底峰失守必须离场。"
        )

    # 7) 压缩为 24 档横向筹码峰图数据（专供前端「📊 筹码峰分布图」直出）
    n_bars = 24
    # 聚焦现价上下合理视窗（包含 95% 筹码区间，避免远古极值把柱子压扁）
    c03 = float(grid[int(np.clip(np.searchsorted(cdf, 0.03), 0, bins - 1))])
    c97 = float(grid[int(np.clip(np.searchsorted(cdf, 0.97), 0, bins - 1))])
    v_lo = min(c03, cur_px * 0.92, stop_line_v * 0.98)
    v_hi = max(c97, cur_px * 1.10, first_res_px * 1.02)
    edges = np.linspace(v_lo, v_hi, n_bars + 1)
    chip_bars = []
    for bi in range(n_bars):
        e0, e1 = float(edges[bi]), float(edges[bi + 1])
        bm = (grid >= e0) & (grid < e1 if bi < n_bars - 1 else grid <= e1)
        w_pct = round(float(np.sum(probs[bm])) * 100.0, 2)
        mid_p = round((e0 + e1) / 2.0, 2)
        chip_bars.append({
            "px": mid_p,
            "pct": w_pct,
            "kind": "win" if mid_p <= cur_px else "trap",
        })

    return {
        "chip_shape": chip_shape,
        "scr": scr_val,
        "winner": win_pct,
        "main_peak_px": main_peak_px,
        "chip70_lo": c15,
        "chip70_hi": c85,
        "dev_peak_pct": dev_peak_pct,
        "ov_2_12_pct": ov_2_12_pct,
        "ov_all_pct": ov_all_pct,
        "sup_0_10_pct": sup_0_10_pct,
        "first_res_px": first_res_px,
        "first_res_src": first_res_src,
        "up_space_pct": up_space_pct,
        "first_sup_px": first_sup_px,
        "first_sup_src": first_sup_src,
        "dn_risk_pct": dn_risk_pct,
        "rr_space": rr_space,
        "udv10": udv10,
        "ease_score": ease_sc,
        "pull_grade": pull_grade,
        "pull_tone": pull_tone,
        "chase_ban_px": chase_ban_px,
        "chip_text": chip_text,
        "pressure_text": pressure_text,
        "ease_text": ease_text,
        "zone_text": zone_text,
        "chip_profile": {
            "cur_px": round(cur_px, 2),
            "main_peak_px": main_peak_px,
            "first_res_px": first_res_px,
            "first_sup_px": first_sup_px,
            "chip70_lo": c15,
            "chip70_hi": c85,
            "ov_2_12_pct": ov_2_12_pct,
            "sup_0_10_pct": sup_0_10_pct,
            "bars": chip_bars,
        },
    }