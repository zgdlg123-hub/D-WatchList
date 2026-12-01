import datetime
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

ACTIVE_KEYS = ("突", "攻", "推", "吸")

# V11.1 四核独立双阶分数闸门（T+1隔日超短精锐版；持仓与手动自选永远 0 分豁免）
POOL_MIN_TECH_SCORE = {
    "DRAGON": 42,
    "KW_RES": 38,
    "KW_START": 34,
    "KW_SEED": 32,
    "SLOW_BULL": 38,
    "T_SWING": 38,
}
POOL_MIN_TOTAL_SCORE = {
    "DRAGON": 65,
    "KW_RES": 60,
    "KW_START": 55,
    "KW_SEED": 50,
    "SLOW_BULL": 60,
    "T_SWING": 58,
}
ENGINE_CN = {
    "DRAGON": "低位龙头",
    "KW_RES": "关键词共振",
    "KW_START": "底部启动",
    "KW_SEED": "圆弧大底",
    "SLOW_BULL": "稳健慢牛",
    "T_SWING": "T+1隔日做T",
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

# T+1 赔率分级标准（解除软均线误杀：>=1.2 高赔率划算 / 0.75~1.2 正常可博 / <0.65 真正倒挂）
RR_HIGH_GOOD = 1.20
RR_NORMAL_OK = 0.75
RR_HARD_BLOCK = 0.65
HARD_RES_WARN_PCT = 2.0

EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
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

_PEER_LOCK = threading.Lock()
_PEER_LOADED = False
_PEER_CLOSE_MAP = {}
_PEER_NAME_MAP = {sym: nm for sym, nm in PEER_BENCHMARKS}


def get_session():
    sess = getattr(_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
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


# ==================== 数据源层（免费抓取 PE / PB 基本面硬底 + 腾讯高可用通道） ====================

def fetch_qt_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    out = {}
    try:
        resp = get_session().get(url, timeout=10)
        text = resp.content.decode("gbk", errors="ignore")
    except Exception:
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
        is_loss = pe_ttm < 0
        is_low_val = (0.0 < pe_ttm <= 35.0) and (0.0 < pb <= 3.5)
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
            "is_loss": is_loss,
            "is_low_val": is_low_val,
        }
    return out


def fetch_qq_kline(symbol, days=280, qfq=True):
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
    ]
    sess = get_session()
    for url in urls:
        try:
            r = sess.get(url, timeout=9).json()
            node = r.get("data", {}).get(symbol, {})
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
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
            continue
    return pd.DataFrame()


def probe_em_once():
    global _EM_PROBED, _EM_DISABLED
    with _EM_LOCK:
        if _EM_PROBED:
            return
        _EM_PROBED = True
    try:
        r = get_session().get(
            f"{EM_HIS_HOSTS[0]}/api/qt/stock/kline/get",
            params={
                "secid": "1.000001", "klt": 101, "fqt": 0, "lmt": 5, "end": "20500101",
                "fields1": "f1,f2", "fields2": "f51,f53",
            },
            timeout=3,
        ).json()
        klines = (r.get("data") or {}).get("klines") or []
        if klines:
            print("东财历史K线探活畅通，优先使用真实历史成交额与换手率。", flush=True)
            return
    except Exception:
        pass
    with _EM_LOCK:
        _EM_DISABLED = True
    print("海外节点东财接口受限，已极速切换腾讯零估算通道。", flush=True)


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
    print(f"V11.1 精准市值对标指数就绪：{ok_cnt}/3（days={days}）", flush=True)


def get_peer_benchmark(float_mv, days=280):
    if not _PEER_LOADED:
        preload_peer_benchmarks(days=days)
    mv = float(float_mv or 0.0)
    if mv >= 300.0:
        sym = "sh000300"
    elif mv >= 100.0:
        sym = "sh000905"
    else:
        sym = "sh000852"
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
    global _EM_FAILS, _EM_DISABLED, _ACTIVE_HIS_IDX
    if _EM_DISABLED:
        return pd.DataFrame()
    with _EM_LOCK:
        start_idx = _ACTIVE_HIS_IDX
    params = {
        "secid": secid, "klt": 101, "fqt": fqt, "lmt": limit, "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    sess = get_session()
    for step in range(len(EM_HIS_HOSTS)):
        idx = (start_idx + step) % len(EM_HIS_HOSTS)
        host = EM_HIS_HOSTS[idx]
        try:
            r = sess.get(f"{host}/api/qt/stock/kline/get", params=params, timeout=4).json()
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
                with _EM_LOCK:
                    _ACTIVE_HIS_IDX = idx
                return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            continue
    with _EM_LOCK:
        _EM_FAILS += 1
        if _EM_FAILS >= 4:
            _EM_DISABLED = True
    return pd.DataFrame()


def fetch_daily_kline(symbol, days=280, qfq=True):
    df = fetch_em_kline(symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
    if not df.empty:
        return df, "东财全真+精准宽基", True
    df2 = fetch_qq_kline(symbol, days=days, qfq=qfq)
    return df2, "腾讯全真+精准宽基", False


# ==================== 通达信与机构量化数学算子（零未来函数） ====================

def ref(arr, n=1):
    if arr.dtype == bool:
        out = np.zeros(len(arr), dtype=bool)
    else:
        out = np.full(len(arr), np.nan, dtype=float)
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


def calc_rolling_r2_and_dd(C, window=20):
    """严格因果计算滚动20日对数收盘价向上趋势拟合度 R^2 与区间最大回撤(%)"""
    n = len(C)
    r2_arr = np.zeros(n, dtype=float)
    dd_arr = np.full(n, 20.0, dtype=float)
    if n < window:
        return r2_arr, dd_arr
    x = np.arange(window, dtype=float)
    xm = x - x.mean()
    ss_x = float(np.sum(xm * xm))
    log_c = np.log(np.maximum(C, 1e-4))
    for i in range(window - 1, n):
        seg_c = C[i - window + 1:i + 1]
        seg_l = log_c[i - window + 1:i + 1]
        ym = seg_l - seg_l.mean()
        cov = float(np.sum(xm * ym))
        ss_y = float(np.sum(ym * ym))
        if cov > 0.0 and ss_y > 1e-10:
            r2_arr[i] = min(max((cov * cov) / (ss_x * ss_y), 0.0), 1.0)
        peaks = np.maximum.accumulate(seg_c)
        dds = (peaks - seg_c) / np.maximum(peaks, 1e-4) * 100.0
        dd_arr[i] = float(np.max(dds))
    return r2_arr, dd_arr


def calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=360, bins=160):
    """360日严格因果三角衰减筹码分布：输出获利比、集中度(scr)、头顶主峰(peak_up)、脚下底峰承接率(bot_support)"""
    n = len(C)
    start = max(0, n - max(lookback, 250))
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
    last_info = {
        "date": df["date"].iloc[-1],
        "close": float(c[-1]),
        "pct": float(pct[-1]),
        "freeze": bool(freeze[-1]),
        "diverge": bool(diverge[-1]),
        "crash": bool(valid[-1] and pct[-1] <= -1.5),
        "src": src,
    }
    return idx_map, last_info


# ==================== V11.1 统一底层特征序列（共用排雷底座 + 压力分级 + T+1赔率校准） ====================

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
    chip_lookback=360,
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
    liq06 = zt | (est_amt >= 60000000.0)
    low_price_mine = C < 2.2

    # --- 大盘环境 + 精准宽基 + 滞后Beta + 下行Beta ---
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
    vwap_hold = np.where(has_real_amount | (bars_cnt == n), C >= vwap, (C >= vwap) & (hold_rate >= 0.60))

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

    # --- V11.1 机构级慢牛与T+1做T核心指标 ---
    r2_20, max_dd_20 = calc_rolling_r2_and_dd(C, window=20)
    up_day_m = C >= O
    up_v_sum = pd.Series(np.where(up_day_m, est_vol, 0.0), dtype=float).rolling(20, min_periods=10).sum().to_numpy()
    dn_v_sum = pd.Series(np.where(~up_day_m, est_vol, 0.0), dtype=float).rolling(20, min_periods=10).sum().to_numpy()
    up_d_cnt = np.maximum(count_cond(up_day_m, 20), 1.0)
    dn_d_cnt = np.maximum(count_cond(~up_day_m, 20), 1.0)
    up_dn_vol20 = np.nan_to_num((up_v_sum / up_d_cnt) / np.maximum(dn_v_sum / dn_d_cnt, 1e-4), nan=1.0)

    h250 = pd.Series(H, dtype=float).rolling(250, min_periods=60).max().to_numpy()
    l250 = pd.Series(L, dtype=float).rolling(250, min_periods=60).min().to_numpy()
    pos_250 = np.clip(np.nan_to_num((C - l250) / np.maximum(h250 - l250, 0.001) * 100.0, nan=50.0), 0.0, 100.0)

    ma_hi4 = np.maximum(np.maximum(ma5, ma10), np.maximum(ma20, ma60))
    ma_lo4 = np.minimum(np.minimum(ma5, ma10), np.minimum(ma20, ma60))
    ma_glue = np.nan_to_num((ma_hi4 - ma_lo4) / np.maximum(np.nan_to_num(ma60, nan=0.001), 0.001) * 100.0, nan=20.0)

    day_amp = (H - L) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    avg_amp10 = np.nan_to_num(ma(day_amp, 10), nan=0.0)
    med_amp10 = np.nan_to_num(pd.Series(day_amp, dtype=float).rolling(10, min_periods=10).median().to_numpy(), nan=0.0)
    t_days10 = count_cond(day_amp >= 2.8, 10)
    day_rev = np.clip((H - L - np.abs(C - O)) / amp_diff, 0.0, 1.0)
    reversion10 = np.nan_to_num(ma(day_rev, 10), nan=0.0)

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
    body_rate = (C - O) / amp_diff
    solid_yang = zt | ((upper_shd < 0.30) & (hold_rate >= 0.65) & (body_rate >= 0.45))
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
    box_floor_hits20 = count_cond((~np.isnan(l20)) & (L <= l20 * 1.022) & (C > L * 1.005), 20)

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

    # V11.1 压力分级（硬天花板 vs 软阻力）：彻底解决附近普通均线压扁赔率分子导致的误杀
    # 硬天花板：半年线 / 年线 / 60-120日前高 / 筹码主峰 / 未补跳空缺口
    t_hard = min_above(
        [ref(m120, 1), ref(m250, 1), ref(h60, 1), ref(h120, 1), ref(chip_up, 1), ref(gap_res, 1)],
        ref_c1 * 1.018,
    )
    # 软阻力：只取 60线 / 20日前高 / 60日套牢成本，且至少高于昨收 3.8% 才计入阻力带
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
    hard_dist_pct = np.where(
        ~np.isnan(hard_res),
        (hard_res - C) / np.maximum(C, 0.001) * 100.0,
        99.0,
    )
    tom_res = np.where(
        m_real_res < 900000.0,
        m_real_res,
        np.maximum(2.0 * (H + L + C) / 3.0 - L, C + np.maximum(np.nan_to_num(atr14, nan=0.0) * 1.25, C * 0.045)),
    )

    # ================= 六灯排座体检仪（供关键词共振 & 龙头强板使用） =================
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

    # ================= 共用排雷底座（七大硬风控防线） =================
    brk = normal_mb & (cross(bbi, C) | ((ref_c1 >= ref(bbi, 1)) & (ref_c1 >= today_def) & (C < today_def)))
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
    mine_core = normal_mb & (~zt) & (~touch_fail) & (
        high_open_dump | ((L <= ref_c1 * 0.955) & (turn >= 15.0)) | div1 | div2
    )
    mine_all = mine_core | ho_brk | fake_bo | stag3
    bleed = (
        normal_mb & (~zt)
        & (count_cond((C < vwap) & ((C < ref_c1) | (C < O)), 3) == 3)
        & (C < ma5) & (ma5 < ref(ma5, 1)) & (C < ref(C, 3) * 0.985) & (~brk)
    )
    high_win_dump = normal_mb & (~zt) & (~touch_fail) & (winner >= 92.0) & weak_bar & (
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

    # V11.1 T+1 赔率分母校准：贴近真实紧凑止损带 (2.5% ~ 4.5%)，不再虚高垫厚分母
    stop_dist = np.maximum(
        (C - tom_def) / np.maximum(C, 0.001) * 100.0,
        np.minimum(np.maximum(np.nan_to_num(vol_rate, nan=2.5) * 1.10, 2.5), 4.5),
    )
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)

    # ================= 图 1：主图关键字（突/攻/推/吸/底启/破底翻/圆弧底） =================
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
    low_bo_ok = (gain60 < 35.0) & (~np.isnan(ref_h20)) & (C > ref_h20)
    gong_vr_max = np.where(low_bo_ok, 5.5, 3.8)
    gong_dev_max = np.where(low_bo_ok, 2.30, 1.85)

    tu_raw = (
        base_clean & liq10 & l2 & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & box_coil & (C > ref_h10) & (C >= ma60) & (C > O) & vwap_hold
        & (pct >= 3.0) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.30) & (early_arr | (vr5 <= 6.0))
        & (winner >= 45.0) & (winner <= 95.0) & (gain60 < 45.0) & (H < up_rail * 1.02) & (rr >= 0.75)
    )
    gong_raw = (
        base_clean & liq15 & l1 & l2 & l4 & (l5 | l6) & (~vol_hot)
        & (C >= cost20) & (~big_press) & (C > ref_c1) & (C > O) & (upper_shd < 0.35)
        & (pct >= 2.8) & (pct <= 8.2) & not_lag & (vr5 >= 1.10) & (early_arr | (vr5 <= gong_vr_max))
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 95.0) & (H < up_rail * 1.02)
        & (gain60 < 65.0) & (dev5 <= gong_dev_max) & (rr >= 0.75) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & l1 & l2 & l4 & (~vol_hot)
        & (ma10 >= ma20) & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4)
        & (pct >= 0.6) & (pct <= 3.5) & (upper_shd < 0.32) & (L >= ref_c1 * 0.985)
        & (vr5 >= 0.85) & (early_arr | (vr5 <= 2.2)) & (turn < 13.0) & (winner <= 94.0)
        & (H < up_rail * 1.01) & (dev5 <= 1.25) & (gain60 < 55.0) & (rr >= 0.75)
        & (~tu_raw) & (~gong_raw)
    )
    xi_raw = (
        xi_clean & xi_vol_ready & liq08 & l1 & l2 & (~vol_hot) & (~big_press) & strong_gene
        & (est_vol < ref(V, 1) * 0.85) & (turn < 15.0) & (winner <= 90.0) & (gain60 < 65.0)
        & ((L <= ma5 * 1.02) | (L <= dn_rail * 1.01)) & ((C >= O) | (hold_rate >= 0.48))
        & (pct >= -3.5) & (pct <= 2.5) & (rr >= 0.70) & (~tu_raw) & (~gong_raw) & (~tui_raw)
    )

    llv20_prev = ref(l20, 1)
    broke_box_5d = count_cond((~np.isnan(llv20_prev)) & (L < llv20_prev * 0.996), 5) >= 1
    wyckoff_spring = (
        normal_mb & (~auction_arr) & (~touch_fail) & (~big_press) & broke_box_5d
        & (~np.isnan(llv20_prev)) & (C >= llv20_prev * 1.003) & (C > O) & vwap_hold
        & (pct >= 1.5) & (vr5 >= 1.10) & (upper_shd < 0.32)
        & (gain60 < 35.0) & (pos_250 <= 48.0) & liq06
    )
    round_bot_ok = (pos_250 <= 35.0) & (ma_glue <= 7.5) & (bot_support >= 45.0) & (gain60 < 22.0) & (er10 > -0.25)

    tsi = 100.0 * ema(ema(dc, 6), 6) / np.maximum(ema(ema(np.abs(dc), 6), 6), 1e-4)
    tsi_rev = (llv(tsi, 2) == llv(tsi, 7)) & (count_cond(tsi < 0.0, 2) >= 1) & cross(tsi, ma(tsi, 2))
    ctrl_core = ema(ema(C, 9), 9)
    ctrl = (ctrl_core - ref(ctrl_core, 1)) / np.maximum(np.nan_to_num(ref(ctrl_core, 1), nan=0.001), 0.001) * 1000.0
    ctrl_ma = ema(np.nan_to_num(ctrl, nan=0.0), 5)

    m_di = tdx_filter(
        normal_mb & (~auction_arr)
        & (((winner <= 25.0) & (llv(L, 5) <= l20 * 1.03)) | ((L <= dn_rail) & (winner <= 30.0)) | round_bot_ok)
        & (((ctrl < 0.0) & (ctrl > ref(ctrl, 1)) & ((ref(ctrl, 1) <= ref(ctrl, 2)) | (llv(ctrl, 5) > llv(ctrl, 20) + 1.0))) | tsi_rev | round_bot_ok)
        & ((C > O) | (hold_rate >= 0.55)) & (C >= vwap * 0.99) & ((C > O) | (est_vol <= ma_v20 * 1.2)),
        6,
    )
    ctrl_turn = (
        (ctrl > ref(ctrl, 1)) & (ctrl > ctrl_ma)
        & (cross(ctrl, np.zeros(n)) | ((ctrl > 0.0) & (ref(ctrl, 1) <= 3.0)) | ((ctrl > -4.0) & ((ctrl - ref(ctrl, 1)) >= 3.0)))
    )
    m_qi_base = (
        normal_mb & (~auction_arr) & (~touch_fail) & (C >= ma5) & (C >= ma10) & ((C >= bbi) | (C >= ma20))
        & ctrl_turn & (tsi > ref(tsi, 1)) & (tsi > -15.0) & (C > O) & vwap_hold & (pct >= 1.8)
        & solid_yang & (vr5 >= 1.15) & (turn < 18.0) & liq06
        & (count_cond((winner <= 35.0) | (ctrl < 0.0) | (L <= dn_rail), 20) >= 5)
        & (winner < 88.0) & (H < up_rail * 1.02)
    )
    m_qi = tdx_filter(m_qi_base | wyckoff_spring, 8)
    m_qiju = barslast(m_qi)
    m_luo = tdx_filter(
        normal_mb & (~zt) & (~m_qi) & ((ctrl > 0.0) | ((m_qiju >= 1) & (m_qiju <= 25)))
        & (
            ((winner >= 90.0) & (touch_fail | (weak_bar & ((turn >= 18.0) | ((turn >= 12.0) & ((upper_shd >= 0.38) | (C < vwap))) | rel_t_boom))))
            | ((hhv(ctrl, 10) >= 6.0) & cross(ctrl_ma, ctrl) & ((C < ma5) | (C < vwap)))
            | ((winner >= 70.0) & (C < O) & (C < vwap) & (vr5 >= 1.5) & (pct <= -2.0))
        ),
        4,
    )
    m_qilow = valuewhen(m_qi, L)
    m_che = tdx_filter(
        normal_mb & (~zt) & (m_qiju >= 1) & (m_qiju <= 6)
        & ((C < np.nan_to_num(m_qilow, nan=0.0)) | ((C < bbi) & (ctrl < ref(ctrl, 1)))),
        6,
    )
    m_tu = tdx_filter(tu_raw, 5)
    m_gong = tdx_filter(gong_raw, 3) & (~m_tu)
    m_tui = tdx_filter(tui_raw, 4) & (~(m_tu | m_gong))
    m_xi = tdx_filter(xi_raw, 3) & (~(m_tu | m_gong | m_tui))
    m_po = tdx_filter(brk, 3) & (~(m_luo | m_che))
    m_right = m_tu | m_gong | m_tui | m_xi

    # ================= 图 2：真量资庄控 =================
    pos_flow = np.where(H > L, ((C - L) - (H - C)) / amp_diff, np.where(C >= ref_c1, 1.0, -1.0))
    vwap_flow = np.where(H > L, np.clip((C - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(C >= ref_c1, 1.0, -1.0))
    net_flow = pos_flow * 0.6 + vwap_flow * 0.4
    zj_raw = rsum(net_flow * est_vol, 10) / np.maximum(np.nan_to_num(rsum(est_vol, 10), nan=1.0), 1.0) * 100.0
    zj_flow = ema(np.nan_to_num(zj_raw, nan=0.0), 3)
    zj_ma = ema(zj_flow, 8)
    elasticity = pct / np.maximum(turn, 0.5)

    zj_break = (
        (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (cross(zj_flow, np.zeros(n)) | ((zj_flow > 0.0) & (ref(zj_flow, 1) <= 10.0)) | ((zj_flow > -10.0) & ((zj_flow - ref(zj_flow, 1)) >= 8.0)))
    )
    zj_in = (net_flow >= 0.25) & ((C > O) | zt) & vwap_hold & (pct >= 1.5) & (zt | (hold_rate >= 0.60)) & (vr5 >= 1.12) & (turn < 18.0) & liq06
    zj_lock = ((scr <= 26.0) & (winner >= 45.0)) | (elasticity >= 0.65) | ((count_cond((winner <= 35.0) | (zj_flow < 0.0), 20) >= 5) & (winner < 88.0))

    zj_tu_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (scr <= 26.0) & (zj_flow > 0.0) & (zj_flow > ref(zj_flow, 1))
        & (net_flow >= 0.20) & (ref(winner, 1) >= 28.0) & (winner >= 45.0) & (winner <= 95.0) & (win_chg >= 8.0)
        & ((C > O) | zt) & vwap_hold & (vr5 >= 1.25) & (turn < 16.0) & (zt | (est_amt >= 100000000.0))
    )
    zj_gong_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (zj_flow >= 5.0) & (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (net_flow >= 0.30) & ((elasticity >= 0.60) | (vr5 >= 1.25)) & (pct >= 2.8) & (C > O) & vwap_hold
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 95.0) & (zt | (est_amt >= 120000000.0)) & (~zj_tu_raw)
    )
    zj_tui_raw = (
        normal_mb & (~auction_arr) & (~touch_fail)
        & (count_cond((zj_flow > 0.0) & (zj_flow >= ref(zj_flow, 1)), 3) == 3)
        & (net_flow >= 0.15) & (scr <= 28.0) & (pct >= 0.5) & (pct <= 3.5) & (C >= O) & vwap_hold
        & (turn < 14.0) & (winner <= 94.0) & (zt | (est_amt >= 80000000.0)) & (~zj_tu_raw) & (~zj_gong_raw)
    )
    zj_xi_raw = (
        normal_mb & (~auction_arr) & xi_vol_ready & (~touch_fail) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 10.0)
        & (est_vol < ref(V, 1) * 0.85) & (net_flow >= -0.10) & (pct >= -3.5) & (pct <= 2.5)
        & ((C >= O) | (hold_rate >= 0.48)) & (turn < 15.0) & (winner <= 90.0) & (est_amt >= 70000000.0)
        & (~zj_tu_raw) & (~zj_gong_raw) & (~zj_tui_raw)
    )

    zj_tu = tdx_filter(zj_tu_raw, 5)
    zj_gong = tdx_filter(zj_gong_raw, 3) & (~zj_tu)
    zj_tui = tdx_filter(zj_tui_raw, 4) & (~(zj_tu | zj_gong))
    zj_xi = tdx_filter(zj_xi_raw, 3) & (~(zj_tu | zj_gong | zj_tui))
    zj_right = zj_tu | zj_gong | zj_tui | zj_xi
    zj_qi = tdx_filter(normal_mb & (~auction_arr) & (~touch_fail) & zj_break & zj_in & zj_lock & (winner < 90.0), 8)
    zj_buy = zj_qi | zj_right
    zj_di = tdx_filter(
        normal_mb & (~auction_arr) & ((winner <= 30.0) | round_bot_ok) & (llv(L, 5) <= l20 * 1.03)
        & (zj_flow < 10.0) & (zj_flow > ref(zj_flow, 1))
        & ((ref(zj_flow, 1) <= ref(zj_flow, 2)) | ((llv(L, 5) <= l20 * 1.02) & (llv(zj_flow, 5) > llv(zj_flow, 20) + 5.0)) | round_bot_ok)
        & (net_flow >= 0.15) & ((C > O) | (hold_rate >= 0.55)),
        6,
    ) & (~zj_buy)

    zj_buyju = barslast(zj_qi | zj_tu | zj_gong)
    zj_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(zj_flow, 15) >= 18.0) & (zj_flow < hhv(zj_flow, 15) * 0.65)
    zj_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(zj_flow, 40) >= 22.0) & (zj_flow < hhv(zj_flow, 40) * 0.55) & (zj_flow < ref(zj_flow, 1))
    zj_top_div = (zj_top_div15 | zj_top_div40) & (net_flow < 0.0) & ((C < vwap) | (C < O))
    zj_high_dump = (winner >= 90.0) & (touch_fail | (weak_bar & (((turn >= 15.0) | rel_t_boom) & (net_flow < 0.15))) | ((turn >= 12.0) & (net_flow < -0.20)))
    zj_escape = (hhv(zj_flow, 10) >= 12.0) & (cross(np.zeros(n), zj_flow) | (cross(zj_ma, zj_flow) & (net_flow < -0.25) & (C < vwap)))
    zj_luo = tdx_filter(normal_mb & (~zt) & (~zj_buy) & ((zj_flow > 0.0) | ((zj_buyju >= 1) & (zj_buyju <= 25))) & (zj_top_div | zj_high_dump | zj_escape), 4)
    zj_po = tdx_filter(normal_mb & (~zt) & (~zj_buy) & (~zj_luo) & cross(np.zeros(n), zj_flow) & (net_flow <= -0.20) & (zj_flow < zj_ma), 4)
    zj_buylow = valuewhen(zj_qi | zj_tu | zj_gong, L)
    zj_luoju = barslast(zj_luo)
    zj_unluo = (count_cond(zj_luo, 6) == 0) | (zj_luoju > zj_buyju)
    zj_che = tdx_filter(
        normal_mb & (~zt) & (~zj_buy) & (~zj_luo) & (~zj_po) & (zj_buyju >= 1) & (zj_buyju <= 6) & zj_unluo
        & (((zj_flow < ref(zj_flow, 1)) & (net_flow <= -0.25) & (C < vwap)) | (C < np.nan_to_num(zj_buylow, nan=0.0) * 0.995)),
        6,
    )
    zj_blue = (zj_flow < 0.0) & (zj_flow <= ref(zj_flow, 1))
    zj_good_zt = zt & (gain60 < 45.0) & (zt_cnt5 <= 2) & (real_turn >= 2.0) & (real_turn <= 16.0) & (zj_flow > 0.0) & (scr <= 26.0)

    # ================= 图 4：蓄势抗跌雷达（关键词共振 + 低位龙头强板） =================
    rs_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(rs_peer, 15) >= 5.0) & (rs_peer < hhv(rs_peer, 15) * 0.65)
    rs_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(rs_peer, 40) >= 8.0) & (rs_peer < hhv(rs_peer, 40) * 0.55) & (rs_peer < ref(rs_peer, 1))
    rs_top_div = normal_mb & (~zt) & (~touch_fail) & (rs_top_div15 | rs_top_div40) & (alpha_id <= -1.2) & ((C < vwap) | (C < O))
    rs_luo_raw = high_win_dump | rs_top_div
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

    tu_draft = (
        radar_clean & (~touch_sell) & (~reduce) & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & vcp_bo & (alpha_id >= 1.2) & (C > O) & vwap_hold
        & (pct >= 2.8) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.25) & (gain60 < 50.0) & (H < up_rail * 1.02)
    )
    tu_pass = tu_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.75)

    gong_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l2 & (~vol_hot) & (~big_press)
        & (peer_ratio >= hhv(peer_ratio, 20) * 0.995)
        & (alpha_id >= 1.8) & (rs_peer5 >= 2.5) & (er10 >= 0.35)
        & (C > O) & vwap_hold & (pct >= 2.8) & (pct <= 8.2) & (upper_shd < 0.35)
        & (vr5 >= 1.10) & (turn < 18.0) & (winner <= 95.0) & (H < up_rail * 1.02) & (~tu_pass)
    )
    gong_pass = gong_draft & liq15 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.75)

    tui_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l1 & l2 & (~vol_hot)
        & (rs_peer > 0.0) & (count_cond(rs_peer > ref(rs_peer, 1), 3) == 3)
        & (rs_peer5 >= 2.0) & (er10 >= 0.45) & (alpha_id >= 0.3)
        & (C >= O) & vwap_hold & (pct >= 0.5) & (pct <= 3.5) & (upper_shd < 0.35)
        & (turn < 13.0) & (winner <= 94.0) & (H < up_rail * 1.01) & (~tu_pass) & (~gong_pass)
    )
    tui_pass = tui_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.75)

    anti_fall = (
        ((peer_pct <= 0.2) & (alpha_id >= 0.8))
        | ((down_res15 >= 0.4) & (rs_peer > 0.0) & (est_vol < ref(V, 1) * 0.85))
    )
    xi_draft = (
        radar_clean & xi_vol_ready & (~touch_sell) & l2 & (~vol_hot) & (~big_press) & (rs_peer5 >= 1.5) & anti_fall
        & (er10 >= 0.20) & (turn < 15.0) & (winner <= 90.0) & ((C >= O) | (hold_rate >= 0.52))
        & (pct >= -3.0) & (pct <= 2.8) & (~tu_pass) & (~gong_pass) & (~tui_pass)
    )
    xi_pass = xi_draft & liq08 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.70)

    rs_tu = tdx_filter(tu_pass, 5)
    rs_gong = tdx_filter(gong_pass, 3) & (~rs_tu)
    rs_tui = tdx_filter(tui_pass, 4) & (~(rs_tu | rs_gong))
    rs_xi = tdx_filter(xi_pass, 3) & (~(rs_tu | rs_gong | rs_tui))
    rs_right = rs_tu | rs_gong | rs_tui | rs_xi

    rs_qi_cond = (
        radar_clean & liq06 & (~low_price_mine)
        & ((count_cond(rs_peer < 0.0, 15) >= 5) | ref(count_cond(vcp_tight | vol_dry, 12) >= 3, 1) | wyckoff_spring)
        & (rs_peer > ref(rs_peer, 1))
        & (cross(rs_peer, np.zeros(n)) | (rs_peer5 >= 2.2) | (alpha_id >= 2.0) | wyckoff_spring)
        & (alpha_id >= 1.0)
        & (C > O) & vwap_hold & (pct >= 1.5) & (solid_yang | wyckoff_spring)
        & (vr5 >= 1.10) & (turn < 18.0) & (winner < 88.0) & (H < up_rail * 1.02)
    )
    zone_bottom = ((((~l1) & (winner <= 60.0)) | (winner <= 45.0)) & (gain60 < 32.0)) | wyckoff_spring
    rs_di_qi_cond = rs_qi_cond & zone_bottom & (~touch_sell) & (~big_press) & (~sys_crash)
    rs_di_qi = tdx_filter(rs_di_qi_cond, 8)
    rs_qi = rs_di_qi
    rs_qi_blocked = rs_qi_cond & (~rs_di_qi_cond)

    rs_di = tdx_filter(
        normal_mb & (~auction_arr) & peer_valid & (H > L) & (~brk) & (~nuke) & (~bad_bomb) & (~mine_all) & (~touch_sell)
        & ((winner <= 35.0) | round_bot_ok) & (llv(L, 5) <= l20 * 1.03)
        & ((rs_peer < 0.0) | round_bot_ok) & (rs_peer > ref(rs_peer, 1))
        & ((down_res15 >= 0.4) | (alpha_id >= 1.0) | (llv(rs_peer, 5) > llv(rs_peer, 20) + 1.5) | round_bot_ok)
        & ((vcr <= 0.88) | vol_dry | (C > O))
        & ((C > O) | (hold_rate >= 0.52)),
        6,
    ) & (~(rs_right | rs_qi))

    # 历史四联图辅助标记序列（同步 V11.1 双轨稳健慢牛 & T+1 隔日做T）
    slow_bull_bar = (
        radar_clean & (~touch_sell) & (~zt) & (~big_press) & (~low_price_mine) & (~sys_crash) & liq08
        & l1 & l2 & (count_cond(C >= bbi, 5) >= 4)
        & (ma10 >= ma20 * 0.995) & (ma20 >= ref(ma20, 5) * 0.995)
        & (r2_20 >= 0.55) & (max_dd_20 <= 9.5) & (down_beta20 <= 0.92)
        & (gain60 < 55.0) & (cost_ratio >= 0.95) & (cost_ratio <= 1.18)
        & (dev5 >= -0.95) & (dev5 <= 1.15) & (pct >= -2.8) & (pct <= 4.2)
        & (turn >= 0.9) & (turn <= 11.5) & (vr5 < 3.2) & (zj_flow > -2.0)
    )
    t_swing_bar = (
        radar_clean & (~touch_sell) & (~zt) & (~big_press) & (~sys_crash) & (est_amt >= 120000000.0)
        & (C >= 4.5) & (med_amp10 >= 3.0) & (med_amp10 <= 7.5) & (t_days10 >= 6) & (reversion10 >= 0.38)
        & (box_amp20 >= 8.0) & (box_amp20 <= 22.0) & (box_pos20 <= 58.0) & (gain60 < 38.0)
        & (er10 >= -0.15) & (er10 <= 0.45) & (down_beta20 <= 0.96) & (bot_support >= 32.0)
        & (turn >= 1.8) & (turn <= 12.0) & (pct >= -2.8) & (pct <= 3.5)
        & (vwap_hold | (hold_rate >= 0.45)) & (zj_flow > -6.0)
    )

    rs_qiju = barslast(rs_qi)
    rs_che_raw = reduce | rs_weak | (
        normal_mb & (~zt) & (rs_qiju >= 1) & (rs_qiju <= 6)
        & (C < np.nan_to_num(valuewhen(rs_qi, L), nan=0.0) * 0.995)
    )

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
        "normal_mb": normal_mb, "zt": zt, "zt_price": zt_price, "zt_cnt5": zt_cnt5,
        "touch_fail": touch_fail, "pct": pct, "open_pct": open_pct,
        "ratio": ratio, "est_vol": est_vol, "est_amt": est_amt,
        "liq15": liq15, "liq10": liq10, "liq08": liq08, "liq06": liq06,
        "low_price_mine": low_price_mine, "mkt_freeze": mkt_freeze, "mkt_diverge": mkt_diverge,
        "peer_valid": peer_valid, "peer_pct": peer_pct, "alpha_id": alpha_id, "alpha_day": alpha_day,
        "rs_pan": rs_pan, "rs_peer": rs_peer, "rs_peer5": rs_peer5, "down_res15": down_res15,
        "beta20": beta20, "down_beta20": down_beta20,
        "r2_20": r2_20, "max_dd_20": max_dd_20, "up_dn_vol20": up_dn_vol20,
        "pos_250": pos_250, "ma_glue": ma_glue, "cost_ratio": cost_ratio,
        "avg_amp10": avg_amp10, "med_amp10": med_amp10, "t_days10": t_days10, "reversion10": reversion10,
        "box_amp20": box_amp20, "box_pos20": box_pos20, "box_floor_hits20": box_floor_hits20,
        "wyckoff_spring": wyckoff_spring, "round_bot_ok": round_bot_ok,
        "slow_bull_bar": slow_bull_bar, "t_swing_bar": t_swing_bar,
        "sys_crash": sys_crash, "vwap": vwap, "vwap_hold": vwap_hold, "hold_rate": hold_rate,
        "bbi": bbi, "ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": ma60, "m120": m120, "m250": m250,
        "cost20": cost20, "cost60": cost60, "h20": h20, "h60": h60, "h120": h120, "l20": l20,
        "ref_h10": ref_h10, "ref_h20": ref_h20, "up_rail": up_rail, "dn_rail": dn_rail,
        "winner": winner, "scr": scr, "chip_up": chip_up, "bot_support": bot_support, "gap_res": gap_res,
        "atr14": atr14, "atr_y": atr_y, "dev5": dev5, "upper_shd": upper_shd, "weak_bar": weak_bar,
        "gain60": gain60, "vr5": vr5, "real_turn": real_turn, "turn": turn,
        "vcr": vcr, "vcp_tight": vcp_tight, "vcp_dot": vcp_dot, "vcp_coil": vcp_coil,
        "vol_dry": vol_dry, "er10": er10, "box_coil": box_coil,
        "base_def": base_def, "today_def": today_def, "tom_def": tom_def, "today_def_final": today_def_final,
        "big_press": big_press, "today_res": today_res, "tom_res": tom_res, "m_real_res": m_real_res,
        "t_hard": t_hard, "m_hard": m_hard, "hard_res": hard_res, "res_is_hard": res_is_hard, "hard_dist_pct": hard_dist_pct,
        "l1": l1, "l2": l2, "l3": l3, "l4": l4, "l5": l5, "l6": l6, "lights": lights,
        "vol_hot": vol_hot, "vol_shrink": vol_shrink,
        "brk": brk, "nuke": nuke, "good_bomb": good_bomb, "bad_bomb": bad_bomb,
        "ho_brk": ho_brk, "fake_bo": fake_bo, "stag3": stag3, "mine_core": mine_core,
        "mine_all": mine_all, "bleed": bleed, "high_win_dump": high_win_dump,
        "touch_sell": touch_sell, "reduce": reduce, "stop_dist": stop_dist, "rr": rr,
        "m_di": m_di, "m_qi": m_qi, "m_luo": m_luo, "m_che": m_che, "m_po": m_po,
        "m_tu": m_tu, "m_gong": m_gong, "m_tui": m_tui, "m_xi": m_xi, "m_right": m_right,
        "net_flow": net_flow, "zj_flow": zj_flow, "zj_ma": zj_ma, "elasticity": elasticity,
        "zj_di": zj_di, "zj_qi": zj_qi, "zj_luo": zj_luo, "zj_po": zj_po, "zj_che": zj_che,
        "zj_tu": zj_tu, "zj_gong": zj_gong, "zj_tui": zj_tui, "zj_xi": zj_xi, "zj_right": zj_right,
        "zj_blue": zj_blue, "zj_good_zt": zj_good_zt, "zj_top_div": zj_top_div, "zj_high_dump": zj_high_dump,
        "rs_luo_raw": rs_luo_raw, "good_zt": good_zt, "momentum_over": momentum_over, "alert_raw": alert_raw,
        "tu_draft": tu_draft, "gong_draft": gong_draft, "tui_draft": tui_draft, "xi_draft": xi_draft,
        "rs_tu": rs_tu, "rs_gong": rs_gong, "rs_tui": rs_tui, "rs_xi": rs_xi, "rs_right": rs_right,
        "zone_bottom": zone_bottom, "rs_di_qi": rs_di_qi, "rs_qi": rs_qi, "rs_qi_blocked": rs_qi_blocked,
        "rs_di": rs_di, "rs_che_raw": rs_che_raw,
        "r_po": r_po, "r_zha": r_zha, "r_lei": r_lei, "r_luo": r_luo, "r_yin": r_yin, "r_ya": r_ya, "r_che": r_che,
    }
def _sf(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def calc_market_breadth(quotes):
    """零成本计算全主板真实涨跌广度（利用已拉取的2000+只实时行情，防指数失真）"""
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
    is_freeze = bool(total >= 300 and (up_ratio < BREADTH_FREEZE_UP_RATIO or dt_cnt >= BREADTH_FREEZE_DT_CNT))
    is_diverge = bool((not is_freeze) and total >= 300 and up_ratio < BREADTH_DIVERGE_UP_RATIO)
    label = "冰点" if is_freeze else ("分化" if is_diverge else "暖盘")
    return {
        "total": total,
        "up_cnt": up_cnt,
        "down_cnt": dn_cnt,
        "flat_cnt": flat_cnt,
        "up_ratio": up_ratio,
        "zt_cnt": zt_cnt,
        "dt_cnt": dt_cnt,
        "is_freeze": is_freeze,
        "is_diverge": is_diverge,
        "label": label,
        "ts": get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def calc_safety_grade(s, i, is_loss=False, is_low_val=False):
    """安全垫综合评级（正凸性：低位 + 贴主力成本 + 低防下行Beta + 厚底峰 + 盈利）"""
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
    if pts >= 7:
        return "厚安全垫"
    if pts >= 4:
        return "中安全垫"
    return "偏薄防回撤"


def _has_common_fatal_risk(s, i):
    """共用排雷底座：七大硬风控一票否决（四套引擎共同遵守）"""
    return bool(
        s["brk"][i] or s["nuke"][i] or s["touch_fail"][i] or s["mine_all"][i] or s["bleed"][i] or s["touch_sell"][i]
        or s["m_luo"][i] or s["m_che"][i] or s["zj_luo"][i] or s["zj_po"][i] or s["zj_che"][i] or s["zj_blue"][i]
        or s["rs_luo_raw"][i] or s["r_po"][i] or s["r_zha"][i] or s["r_lei"][i] or s["r_luo"][i] or s["r_yin"][i]
        or (s["rs_che_raw"][i] and not (s["m_xi"][i] or s["zj_xi"][i] or s["rs_xi"][i]))
    )


# ==================== 引擎 1：低位龙头强板（V11.2：分化市严选防电风扇 + 冰点放行逆势真龙） ====================

def eval_engine_dragon(s, i, is_loss=False, is_low_val=False, market_breadth=None):
    """
    V11.2 低位龙头（DRAGON · T+1超短主力）：
    - 回测验证：次日冲高>=2%达50.6%、>=3%达44%，但分化电风扇市杂毛板易被埋
    - 升级：分化市要求 3图满血 或 (低位首板60日涨<30%且独超>=5%)；冰点放行3图或6灯极低位逆势真龙
    """
    if _has_common_fatal_risk(s, i) or s["big_press"][i] or s["sys_crash"][i] or s["stag3"][i]:
        return {"passed": False, "score": 0, "reason": "触发排雷或大顶压制"}

    mb = market_breadth or {}
    is_ice = bool(mb.get("is_freeze", False)) or bool(s["mkt_freeze"][i])
    is_div = (not is_ice) and (bool(mb.get("is_diverge", False)) or bool(s["mkt_diverge"][i]))
    ln = int(s["lights"][i])
    if ln < 5:
        return {"passed": False, "score": 0, "reason": f"龙头必过五灯(当前{ln}灯)"}

    g60 = _sf(s["gain60"][i], 99.0)
    zt_c5 = int(s["zt_cnt5"][i])
    r_turn = _sf(s["real_turn"][i], 0.0)
    turn_v = _sf(s["turn"][i], 0.0)
    pct_v = _sf(s["pct"][i], 0.0)
    aid = _sf(s["alpha_id"][i], 0.0)
    is_live_bar = bool(s.get("is_live_intraday", False)) and (i == s["n"] - 1)
    from_open = int(s.get("from_open", 240)) if is_live_bar else 240

    m_bo_ok = bool(
        s["m_qi"][i] or s["m_tu"][i] or s["m_gong"][i]
        or (s["box_coil"][i] and (not np.isnan(s["ref_h10"][i])) and (s["C"][i] > s["ref_h10"][i]) and s["l1"][i])
        or (s["l1"][i] and s["l2"][i] and (not np.isnan(s["ref_h20"][i])) and (s["C"][i] > s["ref_h20"][i])
            and (_sf(s["vr5"][i]) >= 1.20) and (s["H"][i] < s["up_rail"][i] * 1.02))
    )

    is_sealed = bool(s["zt"][i] and g60 < 42.0 and zt_c5 <= 2 and (2.2 <= r_turn <= 15.0))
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
    if s["zj_good_zt"][i] or s["zj_qi"][i] or s["zj_tu"][i] or s["zj_gong"][i] or (is_quasi and _sf(s["zj_flow"][i]) >= 5.0 and s["zj_flow"][i] > s["zj_ma"][i]):
        cs.append("资金强板")
    if s["good_zt"][i] or s["rs_tu"][i] or s["rs_gong"][i] or s["rs_qi"][i] or (is_quasi and _sf(s["rs_peer"][i]) > 0.0 and aid >= 3.0):
        cs.append("雷达领涨")

    if len(cs) < 2:
        return {"passed": False, "score": 0, "reason": "龙头共振不足2图"}
    if is_ice and not (len(cs) >= 3 or (ln == 6 and g60 < 32.0 and aid >= 4.5)):
        return {"passed": False, "score": 0, "reason": "冰点仅放行3图满血或6灯低位逆势真龙"}
    if is_div and not (len(cs) >= 3 or (zt_c5 <= 1 and g60 < 30.0 and aid >= 5.0)):
        return {"passed": False, "score": 0, "reason": "分化电风扇市仅放行3图满血或极低位强首板"}

    # 独立 65 分龙头专业赋分（V11.2：强化首板/共振/独立超额/筹码锁仓权重）
    sc = 0.0
    sc += (11.0 if len(cs) >= 3 else 7.0) + (6.0 if ln == 6 else 4.0)
    sc += (8.0 if g60 < 20.0 else (5.5 if g60 < 32.0 else 3.0))
    sc += (8.0 if zt_c5 <= 1 else 4.0)
    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 6.0 if is_sealed else max(0.0, (1.0 - _sf(s["upper_shd"][i], 0.5)) * 4.5)
    sc += 6.0 if scr_v <= 15.0 else (4.0 if scr_v <= 21.0 else 1.5)
    sc += 3.5 if bs_v >= 45.0 else (2.0 if bs_v >= 32.0 else 1.0)
    sc += min(max(aid, 0.0), 8.0) * 1.5
    sc += min(max(_sf(s["down_res15"][i], 0.0), 0.0), 1.5) * 2.0
    if is_ice and aid >= 5.0:
        sc += 3.0
    if is_low_val:
        sc += 2.5
    elif not is_loss:
        sc += 1.0
    if is_loss:
        sc -= 10.0

    score = int(min(max(round(sc), 0), 65))
    min_req = POOL_MIN_TECH_SCORE["DRAGON"] + (3 if is_div else 0)
    if score < min_req:
        return {"passed": False, "score": score, "reason": f"龙头技术分{score}低于入池线({min_req}分)"}

    return {
        "passed": True,
        "pool": "DRAGON",
        "score": score,
        "hit_cnt": len(cs),
        "hit_word": "准龙" if is_quasi else ("逆势龙" if is_ice else "强板"),
        "hit_charts": cs,
        "is_quasi_dragon": is_quasi,
        "lamp_exempt": False,
        "reason": "",
    }


# ==================== 引擎 2：关键词共振（V11.2：右侧主力重赋动量权 + 分化市严滤底启假启动） ====================

def eval_engine_keyword(s, i, pick_flags=(True, True, True, True), is_loss=False, is_low_val=False, market_breadth=None):
    """
    V11.2 独立评估关键词共振引擎（KW_RES / KW_START / KW_SEED）：
    - KW_RES（右侧突/攻/推/吸）：2年回测唯一裸跑扣费正期望引擎，核心强化动量/VCP/资金流区分度，去掉静态高赔率稀释
    - KW_START（底启/破底翻）：分化电风扇市加严过滤一日游假启动，冰点保留高赔率破底翻修复
    - KW_SEED（圆弧大底）：明确定位为3~5日左侧潜伏池
    """
    pick_3_active, pick_2_active, pick_3_di, pick_2_di = pick_flags
    need_active = pick_3_active or pick_2_active
    need_di = pick_3_di or pick_2_di
    ln = int(s["lights"][i])
    has_prev = i >= 1
    has_risk = _has_common_fatal_risk(s, i)
    not_zt_buyable = (not s["zt"][i]) and (_sf(s["pct"][i]) < 8.8)
    stagger_ok = bool(s["vwap_hold"][i] and (_sf(s["dev5"][i], 0.0) <= 1.85) and (_sf(s["upper_shd"][i], 1.0) < 0.35))

    mb = market_breadth or {}
    is_ice = bool(mb.get("is_freeze", False)) or bool(s["mkt_freeze"][i])
    is_div = (not is_ice) and (bool(mb.get("is_diverge", False)) or bool(s["mkt_diverge"][i]))

    pool = None
    hit_cnt = 0
    hit_word = ""
    hit_charts = []
    lamp_exempt = False
    same_day_cnt = 0

    if (not has_risk) and need_active and not_zt_buyable:
        # 1) 底部启动 / 破底翻（豁免六灯；分化电风扇市需3图或破底翻或独超>=2.2%）
        if (
            s["zone_bottom"][i] and (not s["big_press"][i]) and (not s["sys_crash"][i])
            and (_sf(s["upper_shd"][i], 1.0) < 0.32) and (_sf(s["net_flow"][i], -1.0) >= 0.10) and (_sf(s["alpha_id"][i], -9.0) >= 0.8)
        ):
            m_now = bool(s["m_qi"][i] or s["wyckoff_spring"][i])
            z_now = bool(s["zj_qi"][i])
            r_now = bool(s["rs_di_qi"][i])
            if m_now or z_now or r_now:
                m_2d = m_now or (has_prev and stagger_ok and bool(s["m_qi"][i - 1] or s["wyckoff_spring"][i - 1]))
                z_2d = z_now or (has_prev and stagger_ok and bool(s["zj_qi"][i - 1]))
                r_2d = r_now or (has_prev and stagger_ok and bool(s["rs_di_qi"][i - 1]))
                q_cs = []
                if m_2d:
                    q_cs.append("破底翻" if s["wyckoff_spring"][i] else ("主图" if m_now else "主图(昨)"))
                if z_2d:
                    q_cs.append("资金" if z_now else "资金(昨)")
                if r_2d:
                    q_cs.append("底启雷达" if r_now else "底启雷达(昨)")
                div_start_ok = (not is_div) or (len(q_cs) >= 3) or bool(s["wyckoff_spring"][i]) or (_sf(s["alpha_id"][i], 0.0) >= 2.2)
                if div_start_ok and ((len(q_cs) == 3 and pick_3_active) or (len(q_cs) == 2 and pick_2_active)):
                    pool = "KW_START"
                    hit_cnt = len(q_cs)
                    hit_word = "破底翻" if s["wyckoff_spring"][i] else "底启"
                    hit_charts = q_cs
                    lamp_exempt = True
                    same_day_cnt = int(m_now) + int(z_now) + int(r_now)

        # 2) 右侧共振（突/攻/推/吸，T+1第一主力：严格卡五灯，缩量吸允许四灯）
        if pool is None and (s["H"][i] < s["up_rail"][i] * 1.02):
            c1_map = {"突": s["m_tu"], "攻": s["m_gong"], "推": s["m_tui"], "吸": s["m_xi"]}
            c2_map = {"突": s["zj_tu"], "攻": s["zj_gong"], "推": s["zj_tui"], "吸": s["zj_xi"]}
            c4_map = {"突": s["rs_tu"], "攻": s["rs_gong"], "推": s["rs_tui"], "吸": s["rs_xi"]}
            matches = []
            for k in ACTIVE_KEYS:
                if k == "吸":
                    lamp_ok = (ln >= 5) or (ln >= 4 and bool(s["l1"][i] and s["l2"][i]) and bool(s["l3"][i] or s["vol_shrink"][i]))
                    if (not lamp_ok) or _sf(s["upper_shd"][i], 1.0) >= 0.45:
                        continue
                else:
                    if ln < 5 or _sf(s["upper_shd"][i], 1.0) >= 0.35 or _sf(s["net_flow"][i], -1.0) < 0.05 or _sf(s["alpha_id"][i], -9.0) < 0.0:
                        continue
                b1_n, b2_n, b4_n = bool(c1_map[k][i]), bool(c2_map[k][i]), bool(c4_map[k][i])
                if not (b1_n or b2_n or b4_n):
                    continue
                b1_2 = b1_n or (has_prev and stagger_ok and bool(c1_map[k][i - 1]))
                b2_2 = b2_n or (has_prev and stagger_ok and bool(c2_map[k][i - 1]))
                b4_2 = b4_n or (has_prev and stagger_ok and bool(c4_map[k][i - 1]))
                cs = []
                if b1_2:
                    cs.append("主图" if b1_n else "主图(昨)")
                if b2_2:
                    cs.append("资金" if b2_n else "资金(昨)")
                if b4_2:
                    cs.append("V10雷达" if b4_n else "V10雷达(昨)")
                if len(cs) < 2:
                    continue
                matches.append((len(cs), int(b1_n) + int(b2_n) + int(b4_n), int(b4_n), k, cs))
            if matches:
                matches.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
                hc, sdc, _, hw, cs = matches[0]
                if (hc == 3 and pick_3_active) or (hc == 2 and pick_2_active):
                    pool, hit_cnt, hit_word, hit_charts, lamp_exempt, same_day_cnt = "KW_RES", hc, hw, cs, False, sdc

    # 3) 圆弧大底潜伏（3~5日左侧潜伏池，豁免六灯）
    if pool is None and need_di and (not s["zt"][i]):
        di_veto = bool(
            s["brk"][i] or s["nuke"][i] or s["touch_fail"][i] or s["mine_all"][i] or s["bleed"][i] or s["touch_sell"][i]
            or s["m_luo"][i] or s["zj_luo"][i] or s["zj_po"][i] or s["zj_blue"][i] or s["rs_luo_raw"][i]
            or (_sf(s["est_amt"][i], 0.0) < 40000000.0) or (_sf(s["upper_shd"][i], 1.0) >= 0.45)
        )
        if not di_veto:
            dcs = []
            if s["m_di"][i]:
                dcs.append("圆弧底" if s["round_bot_ok"][i] else "主图")
            if s["zj_di"][i]:
                dcs.append("资金")
            if s["rs_di"][i]:
                dcs.append("抗跌底")
            if (len(dcs) == 3 and pick_3_di) or (len(dcs) == 2 and pick_2_di):
                pool = "KW_SEED"
                hit_cnt = len(dcs)
                hit_word = "圆弧底" if s["round_bot_ok"][i] else "底"
                hit_charts = dcs
                lamp_exempt = True
                same_day_cnt = len(dcs)

    if pool is None:
        return {"passed": False, "score": 0, "reason": "未命中关键词共振或六灯未达标"}

    # V11.2 独立 65 分重赋权：把区分度集中到【同日共振(16) + 动量/资金/VCP(24) + 筹码锁仓(15) + 位置/抗跌(10)】
    sc = 0.0
    if hit_cnt >= 3 and same_day_cnt >= 3:
        sc += 16.0
    elif hit_cnt >= 3:
        sc += 12.5
    elif same_day_cnt >= 2:
        sc += 10.0
    else:
        sc += 7.0

    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 9.5 if scr_v <= 14.0 else (7.0 if scr_v <= 20.0 else (4.0 if scr_v <= 26.0 else 1.0))
    sc += 5.5 if bs_v >= 45.0 else (3.5 if bs_v >= 32.0 else 1.5)

    aid_v = _sf(s["alpha_id"][i], 0.0)
    zj_v = _sf(s["zj_flow"][i], 0.0)
    er_v = _sf(s["er10"][i], 0.0)
    vcp_pts = 8.0 if s["vcp_coil"][i] else (5.0 if _sf(s["vcr"][i], 1.0) <= 0.78 else (2.5 if _sf(s["vcr"][i], 1.0) <= 0.90 else 0.0))

    if pool == "KW_RES":
        sc += min(max(aid_v, 0.0), 5.0) * 1.6
        sc += 5.0 if zj_v >= 12.0 else (3.5 if zj_v >= 5.0 else (1.5 if zj_v > 0.0 else 0.0))
        er_pts = 5.0 if er_v >= 0.45 else (3.0 if er_v >= 0.25 else (-2.0 if er_v <= -0.20 else 0.0))
        sc += min(max(vcp_pts + er_pts, 0.0), 11.0)
    elif pool == "KW_START":
        sc += min(max(aid_v, 0.0), 5.0) * 1.5
        sc += 5.0 if bool(s["wyckoff_spring"][i]) else 2.0
        sc += 4.5 if zj_v >= 6.0 else (2.5 if zj_v > 0.0 else 0.0)
        sc += min(vcp_pts, 7.0)
    else:
        sc += 6.0 if bool(s["round_bot_ok"][i]) else 2.5
        sc += 4.5 if _sf(s["ma_glue"][i], 20.0) <= 6.5 else 2.0
        sc += min(vcp_pts, 6.0)
        sc += min(max(_sf(s["down_res15"][i], 0.0), 0.0), 2.0) * 2.5

    g60_v = _sf(s["gain60"][i], 50.0)
    sc += 5.5 if g60_v < 22.0 else (3.5 if g60_v < 38.0 else 1.5)
    sc += min(max(_sf(s["down_res15"][i], 0.0), 0.0), 1.5) * 1.5
    if is_low_val:
        sc += 2.0
    if is_loss:
        sc -= 8.0

    score = int(min(max(round(sc), 0), 65))
    min_req = POOL_MIN_TECH_SCORE[pool] + (3 if (is_div and pool == "KW_START") else 0)
    if score < min_req:
        return {"passed": False, "score": score, "reason": f"{ENGINE_CN[pool]}技术分{score}低于入池线({min_req}分)"}

    return {
        "passed": True,
        "pool": pool,
        "score": score,
        "hit_cnt": hit_cnt,
        "hit_word": hit_word,
        "hit_charts": hit_charts,
        "lamp_exempt": lamp_exempt,
        "reason": "",
    }


# ==================== 引擎 3：稳健慢牛（初段 + 中段双轨 · 定位 3~5 日小波段低吸） ====================

def eval_engine_slow_bull(s, i, is_loss=False, is_low_val=False, pe_ttm=0.0, pb=0.0):
    """
    V11.2 稳健慢牛（初段 + 中段双轨并行 · 明确归入 3~5 日波段池）：
    - 适合回踩5/10线低吸拿 3~5 个交易日吃波段，不强求次日一进一出
    """
    if is_loss:
        return {"passed": False, "score": 0, "reason": "慢牛禁亏损股(PE<0)"}
    if _has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["low_price_mine"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发排雷或大顶压制"}
    if not (s["normal_mb"][i] and s["liq08"][i] and s["l1"][i] and s["l2"][i]):
        return {"passed": False, "score": 0, "reason": "未站稳60线与生命线"}

    ma10_i, ma20_i = _sf(s["ma10"][i]), _sf(s["ma20"][i])
    ma20_prev = _sf(s["ma20"][max(0, i - 5)], ma20_i)
    bbi_ok4 = sum(1 for k in range(max(0, i - 4), i + 1) if s["C"][k] >= s["bbi"][k]) >= 4
    if not (bbi_ok4 and ma10_i >= ma20_i * 0.995 and ma20_i >= ma20_prev * 0.995):
        return {"passed": False, "score": 0, "reason": "中期均线未维持上升通道"}

    r2 = _sf(s["r2_20"][i], 0.0)
    mdd = _sf(s["max_dd_20"][i], 20.0)
    db = _sf(s["down_beta20"][i], 1.2)
    g60 = _sf(s["gain60"][i], 99.0)
    cr = _sf(s["cost_ratio"][i], 1.5)
    dev5 = _sf(s["dev5"][i], 2.0)
    pct_v = _sf(s["pct"][i], 0.0)
    turn_v = _sf(s["turn"][i], 0.0)
    vr5_v = _sf(s["vr5"][i], 0.0)
    ud_v = _sf(s["up_dn_vol20"][i], 1.0)
    bs_v = _sf(s["bot_support"][i], 0.0)
    scr_v = _sf(s["scr"][i], 40.0)
    p250_v = _sf(s["pos_250"][i], 100.0)
    rr_v = _sf(s["rr"][i], 0.0)

    cond_ok = (
        r2 >= 0.55 and mdd <= 9.5 and db <= 0.92
        and g60 < 55.0 and (0.95 <= cr <= 1.18) and p250_v <= 85.0
        and (-0.95 <= dev5 <= 1.15) and (-2.8 <= pct_v <= 4.2)
        and (0.9 <= turn_v <= 11.5) and (vr5_v < 3.2)
        and (bs_v >= 28.0) and (scr_v <= 28.0)
        and (_sf(s["zj_flow"][i], -5.0) > -2.0)
        and (rr_v >= RR_NORMAL_OK)
    )
    if not cond_ok:
        return {"passed": False, "score": 0, "reason": f"未过慢牛指标(R²={r2:.2f}/回撤{mdd:.1f}%/下行β={db:.2f})"}

    stage = "初段慢牛" if g60 < 28.0 else "中段稳牛"
    sc = 0.0
    sc += 11.0 if r2 >= 0.80 else (8.5 if r2 >= 0.68 else 6.0)
    sc += 9.0 if mdd <= 4.5 else (6.5 if mdd <= 6.8 else 4.0)
    sc += 8.0 if db <= 0.60 else (6.0 if db <= 0.78 else 3.5)
    sc += 7.0 if (0.98 <= cr <= 1.06) else (5.0 if cr <= 1.12 else 3.0)
    sc += 5.0 if g60 < 22.0 else (3.5 if g60 < 35.0 else 2.0)
    sc += 6.0 if ud_v >= 1.25 else (4.0 if ud_v >= 1.05 else 2.0)
    sc += 5.0 if bs_v >= 45.0 else (3.5 if bs_v >= 35.0 else 2.0)
    sc += 4.0 if scr_v <= 18.0 else (2.5 if scr_v <= 24.0 else 1.0)
    if is_low_val:
        sc += 10.0
    elif (0.0 < pe_ttm <= 50.0) and (0.0 < pb <= 5.0):
        sc += 6.5
    else:
        sc += 3.5

    score = int(min(max(round(sc), 0), 65))
    min_req = POOL_MIN_TECH_SCORE["SLOW_BULL"]
    if score < min_req:
        return {"passed": False, "score": score, "reason": f"慢牛技术分{score}低于入池线({min_req}分)"}

    return {
        "passed": True,
        "pool": "SLOW_BULL",
        "score": score,
        "hit_cnt": 3 if (r2 >= 0.72 and db <= 0.78) else 2,
        "hit_word": stage,
        "hit_charts": [stage, f"R²={r2:.2f}", f"回撤{mdd:.1f}%"],
        "lamp_exempt": True,
        "reason": "",
    }


# ==================== 引擎 4：V11.2 彻底重构为「强势回踩反包 · T+1隔日低吸」 ====================

def eval_engine_tswing(s, i, is_loss=False, is_low_val=False, market_breadth=None):
    """
    V11.2 强势回踩反包引擎（替换原亏损黑洞箱体抄底，专攻 T+1 高胜率隔日反抽）：
    1. 强势基因硬锁：近 7 日内(不含今日)出过涨停板 或 放量强势中阳(涨幅>=4.5%+量比>=1.35+站均价)
    2. 多头通道完整：站稳 60线/20线/BBI 生命线之上，60日涨幅 < 48%（拒绝高位接盘与阴跌飞刀）
    3. 缩量回踩支撑：回踩贴近 5日/10日线（-3.5% <= 涨幅 <= 2.5%、乖离 dev5 <= 0.85），且较前日缩量或温和量
    4. 盘口企稳承接：长下影止跌(下影>=28%) 或 收盘承接强(hold_rate>=0.52) 或 站稳分时均价，且主力资金流 zj_flow > 0 未出逃
    5. 紧止损大弹性：10日中位振幅 >= 2.8%，次日反包冲高 +3%~+5% 空间充足
    """
    if is_loss:
        return {"passed": False, "score": 0, "reason": "T+1反包禁亏损股(防隔夜暴雷)"}
    if _has_common_fatal_risk(s, i) or s["zt"][i] or s["big_press"][i] or s["sys_crash"][i]:
        return {"passed": False, "score": 0, "reason": "触发排雷或大顶压制"}
    if i < 10:
        return {"passed": False, "score": 0, "reason": "K线不足"}

    c_v = _sf(s["C"][i], 0.0)
    o_v = _sf(s["O"][i], c_v)
    h_v = _sf(s["H"][i], c_v)
    l_v = _sf(s["L"][i], c_v)
    if c_v < 4.0:
        return {"passed": False, "score": 0, "reason": f"股价{c_v:.2f}<4.0元点差偏高"}
    est_amt_v = _sf(s["est_amt"][i], 0.0)
    if not (s["normal_mb"][i] and est_amt_v >= 100000000.0):
        return {"passed": False, "score": 0, "reason": "成交额不足1亿防次日滑点"}

    # 1) 近 7 日强势基因检测（不含今日）
    lb_st = max(0, i - 7)
    zt_recent = 0
    surge_recent = 0
    best_surge_pct = 0.0
    for k in range(lb_st, i):
        if bool(s["zt"][k]):
            zt_recent += 1
            best_surge_pct = max(best_surge_pct, _sf(s["pct"][k], 10.0))
        elif _sf(s["pct"][k], 0.0) >= 4.5 and _sf(s["vr5"][k], 0.0) >= 1.30 and bool(s["vwap_hold"][k]):
            surge_recent += 1
            best_surge_pct = max(best_surge_pct, _sf(s["pct"][k], 0.0))
    if (zt_recent == 0) and (surge_recent == 0):
        return {"passed": False, "score": 0, "reason": "近7日无涨停/强势放量阳基因，非反包标的"}

    # 2) 多头结构与低位防追高
    ma5_v = _sf(s["ma5"][i], c_v)
    ma10_v = _sf(s["ma10"][i], c_v)
    ma20_v = _sf(s["ma20"][i], c_v)
    bbi_v = _sf(s["bbi"][i], c_v)
    g60 = _sf(s["gain60"][i], 99.0)
    if not (s["l1"][i] and c_v >= bbi_v and c_v >= ma20_v and c_v >= ma10_v * 0.985 and g60 < 48.0):
        return {"passed": False, "score": 0, "reason": "未守住5/10/生命线多头结构或位置偏高"}

    # 3) 缩量回踩贴线（拒绝追拉与放量派发）
    pct_v = _sf(s["pct"][i], 0.0)
    dev5_v = _sf(s["dev5"][i], 2.0)
    vr5_v = _sf(s["vr5"][i], 2.0)
    est_v = _sf(s["est_vol"][i], 0.0)
    prev_v = max(_sf(s["V"][i - 1], 1.0), 1.0)
    vol_ratio_prev = est_v / prev_v
    turn_v = _sf(s["turn"][i], 0.0)
    near_support = (l_v <= ma5_v * 1.018) or (l_v <= ma10_v * 1.022) or (l_v <= bbi_v * 1.02)
    shrink_ok = (vol_ratio_prev <= 0.92) or (vr5_v <= 1.10) or bool(s["vol_shrink"][i])
    if not (near_support and shrink_ok and (-3.5 <= pct_v <= 2.5) and (dev5_v <= 0.85) and (1.5 <= turn_v <= 14.0)):
        return {"passed": False, "score": 0, "reason": "非缩量回踩5/10线企稳形态"}

    # 4) 盘口承接与主力未逃
    amp_d = max(h_v - l_v, 0.001)
    lower_shd = (min(o_v, c_v) - l_v) / amp_d
    upper_shd = _sf(s["upper_shd"][i], 1.0)
    hr_v = _sf(s["hold_rate"][i], 0.0)
    vwap_ok = bool(s["vwap_hold"][i])
    zj_v = _sf(s["zj_flow"][i], -10.0)
    aid_v = _sf(s["alpha_id"][i], 0.0)
    dr_v = _sf(s["down_res15"][i], 0.0)
    med_amp = _sf(s["med_amp10"][i], 0.0)
    bs_v = _sf(s["bot_support"][i], 0.0)
    scr_v = _sf(s["scr"][i], 30.0)

    demand_ok = (vwap_ok or hr_v >= 0.52 or lower_shd >= 0.28) and (upper_shd < 0.35) and (zj_v > 0.0) and (med_amp >= 2.8)
    if not demand_ok:
        return {"passed": False, "score": 0, "reason": "回踩缺下影/均价承接或主力资金已翻绿"}

    # 分化电风扇市加严：必须带涨停基因 或 显著抗跌/独立超额
    mb = market_breadth or {}
    is_ice = bool(mb.get("is_freeze", False)) or bool(s["mkt_freeze"][i])
    is_div = (not is_ice) and (bool(mb.get("is_diverge", False)) or bool(s["mkt_diverge"][i]))
    if is_div and not (zt_recent >= 1 or aid_v >= 0.5 or dr_v >= 0.5):
        return {"passed": False, "score": 0, "reason": "分化市反包需涨停基因或明显抗跌超额"}

    # 独立 65 分强势反包 T+1 赋分
    sc = 0.0
    # A. 强势基因强度（18分）
    sc += 12.0 if zt_recent >= 1 else (8.5 if best_surge_pct >= 6.0 else 6.0)
    sc += 6.0 if (3.5 <= med_amp <= 7.5) else 3.5
    # B. 缩量洗盘与盘口承接（19分）
    sc += 7.0 if vol_ratio_prev <= 0.72 else (5.0 if vol_ratio_prev <= 0.85 else 3.0)
    sc += 6.0 if (vwap_ok and hr_v >= 0.60) else (4.5 if (lower_shd >= 0.35 or hr_v >= 0.55) else 2.5)
    sc += 6.0 if (c_v >= o_v) else (3.5 if lower_shd >= 0.35 else 1.5)
    # C. 主力资金与筹码锁仓（15分）
    sc += 6.0 if zj_v >= 12.0 else (4.0 if zj_v >= 5.0 else 2.0)
    sc += 5.0 if scr_v <= 18.0 else (3.0 if scr_v <= 24.0 else 1.0)
    sc += 4.0 if bs_v >= 40.0 else (2.5 if bs_v >= 28.0 else 1.0)
    # D. 抗跌超额与低位安全（13分）
    sc += 5.0 if g60 < 25.0 else (3.0 if g60 < 38.0 else 1.5)
    sc += min(max(aid_v, 0.0), 3.0) * 1.2
    sc += min(max(dr_v, 0.0), 2.0) * 1.5
    if is_low_val:
        sc += 1.5

    score = int(min(max(round(sc), 0), 65))
    min_req = POOL_MIN_TECH_SCORE["T_SWING"] + (3 if is_div else 0)
    if score < min_req:
        return {"passed": False, "score": score, "reason": f"T+1强势反包技术分{score}低于入池线({min_req}分)"}

    gene_tag = "涨停回踩" if zt_recent >= 1 else "强阳反包"
    return {
        "passed": True,
        "pool": "T_SWING",
        "score": score,
        "hit_cnt": 3 if (zt_recent >= 1 and vol_ratio_prev <= 0.82 and vwap_ok) else 2,
        "hit_word": "T+1低吸",
        "hit_charts": [gene_tag, f"缩量{vol_ratio_prev:.2f}", f"中位振{med_amp:.1f}%"],
        "lamp_exempt": True,
        "reason": "",
    }


def classify_bar_signal(
    s,
    i,
    pick_flags=(True, True, True, True),
    engine_flags=(True, True, True, True),
    is_loss=False,
    is_low_val=False,
    pe_ttm=0.0,
    pb=0.0,
    market_breadth=None,
):
    """
    V11.2 四核并行路由（彻底拆开运行、互不吞票、独立打分）：
    - T+1 超短三核主力：DRAGON（低位龙头） / KW_RES（右侧共振） / T_SWING（强势回踩反包）
    - 波段与潜伏辅助：KW_START（底部启动） / SLOW_BULL（3-5日慢牛） / KW_SEED（3-5日圆弧大底）
    """
    use_kw, use_dragon, use_sb, use_ts = engine_flags
    has_fatal_risk = _has_common_fatal_risk(s, i)

    r_dragon = eval_engine_dragon(s, i, is_loss, is_low_val, market_breadth) if use_dragon else {"passed": False, "score": 0, "reason": ""}
    r_kw = eval_engine_keyword(s, i, pick_flags, is_loss, is_low_val, market_breadth) if use_kw else {"passed": False, "score": 0, "reason": ""}
    r_sb = eval_engine_slow_bull(s, i, is_loss, is_low_val, pe_ttm, pb) if use_sb else {"passed": False, "score": 0, "reason": ""}
    r_ts = eval_engine_tswing(s, i, is_loss, is_low_val, market_breadth) if use_ts else {"passed": False, "score": 0, "reason": ""}

    passed_list = []
    engine_scores = {}
    for res in (r_dragon, r_kw, r_sb, r_ts):
        if res.get("passed"):
            p = res["pool"]
            passed_list.append(res)
            engine_scores[p] = res["score"]

    matched_engines = [x["pool"] for x in passed_list]
    safety_grade = calc_safety_grade(s, i, is_loss=is_loss, is_low_val=is_low_val)

    if passed_list:
        prio_order = {"KW_RES": 5, "DRAGON": 5, "T_SWING": 4, "KW_START": 3, "SLOW_BULL": 2, "KW_SEED": 1}
        passed_list.sort(
            key=lambda x: (x["score"] - POOL_MIN_TECH_SCORE.get(x["pool"], 35), prio_order.get(x["pool"], 0), x["score"]),
            reverse=True,
        )
        best = passed_list[0]
        pool = best["pool"]
        if pool == "KW_SEED":
            has_fatal_risk = False
        return {
            "pool": pool,
            "matched_engines": matched_engines,
            "engine_scores": engine_scores,
            "hit_cnt": best["hit_cnt"],
            "hit_word": best["hit_word"],
            "hit_charts": best["hit_charts"],
            "lamp_exempt": best["lamp_exempt"],
            "is_quasi_dragon": bool(best.get("is_quasi_dragon", False)),
            "has_fatal_risk": has_fatal_risk,
            "blocked_reason": "",
            "focus_score": best["score"],
            "safety_grade": safety_grade,
            "min_tech_score": POOL_MIN_TECH_SCORE.get(pool, 0),
            "min_total_score": POOL_MIN_TOTAL_SCORE.get(pool, 0),
        }

    reasons = [r["reason"] for r in (r_dragon, r_kw, r_sb, r_ts) if r.get("reason")]
    best_diag_score = max(r_dragon["score"], r_kw["score"], r_sb["score"], r_ts["score"])
    return {
        "pool": None,
        "matched_engines": [],
        "engine_scores": {},
        "hit_cnt": 0,
        "hit_word": "",
        "hit_charts": [],
        "lamp_exempt": False,
        "is_quasi_dragon": False,
        "has_fatal_risk": has_fatal_risk,
        "blocked_reason": reasons[0] if reasons else "未通过V11.2四核独立入池门槛",
        "focus_score": best_diag_score,
        "safety_grade": safety_grade,
        "min_tech_score": 0,
        "min_total_score": 0,
    }


# ==================== V11.2 全池统一「四色买卖区间地图」（龙头+3.5%阶梯锁利 + 强势反包紧凑止损） ====================

def calc_four_color_zones(s, i, pool, tom_res_name, is_live_intraday, is_quasi_dragon=False):
    """
    V11.2 全池统一四色买卖区间（基于2年4340笔回测结果精准校准）：
    - DRAGON：次日第一止盈目标由 +5% 下调至 +3.5% ~ +6.5%，把 44% 冲高>=3% 的溢价真正锁进兜里
    - T_SWING（强势回踩反包）：止损紧贴今日低点/10日线（防深套），次日反抽目标 +3.2% ~ +5.8%
    - SLOW_BULL / KW_SEED：明确为 3~5 日小波段/潜伏节奏
    """
    c_v = _sf(s["C"][i], 1.0)
    l_v = _sf(s["L"][i], c_v)
    vwap_v = _sf(s["vwap"][i], c_v)
    atr_v = max(_sf(s["atr14"][i], c_v * 0.025), c_v * 0.012)
    ma5_v = _sf(s["ma5"][i], c_v)
    ma10_v = _sf(s["ma10"][i], ma5_v)
    bbi_v = _sf(s["bbi"][i], ma10_v)
    up_v = _sf(s["up_rail"][i], c_v * 1.08)
    zt_p = _sf(s["zt_price"][i], c_v * 1.1)
    t_def = _sf(s["today_def_final"][i] if is_live_intraday else s["tom_def"][i], bbi_v)
    t_res = _sf(s["today_res"][i] if is_live_intraday else s["tom_res"][i], c_v * 1.05)
    m_res = _sf(s["tom_res"][i], c_v * 1.05)

    raw_hard_res = s["hard_res"][i] if "hard_res" in s else np.nan
    hard_res_val = clean_num(raw_hard_res, 2) if (not np.isnan(raw_hard_res)) else None
    res_is_hard = bool(s["res_is_hard"][i]) if "res_is_hard" in s else False
    hard_dist_pct = clean_num(s["hard_dist_pct"][i], 2) if "hard_dist_pct" in s else 99.0

    t_buy_lo = t_buy_hi = t_sell_lo = t_sell_hi = None
    bo_lo = bo_hi = None

    if pool == "DRAGON":
        stop_line = vwap_v if is_quasi_dragon else max(t_def, c_v * 0.945)
        buy_lo = round(c_v * 0.995, 2) if is_quasi_dragon else round(c_v * 1.00, 2)
        buy_hi = round(zt_p, 2) if is_quasi_dragon else round(c_v * 1.03, 2)
        sell_lo = round(zt_p, 2) if is_quasi_dragon else round(c_v * 1.035, 2)
        sell_hi = round(zt_p, 2) if is_quasi_dragon else round(c_v * 1.065, 2)
        buy_timing = "盘中守分时均价可轻排/回封跟" if is_live_intraday else "明早9:35-10:00平~+3%强承接可轻跟，高开>6%坚决不追"
        sell_timing = "T+1次日早盘冲高+3.5%~+6.5%遇滞涨立刻先落袋大半（不贪连板吐利润）；炸板破均价立刻走"
    elif pool == "SLOW_BULL":
        stop_line = min(ma10_v * 0.99, bbi_v)
        anchor = min(ma5_v, c_v)
        buy_lo = max(stop_line * 1.008, max(ma10_v, anchor - 0.40 * atr_v))
        buy_hi = max(buy_lo * 1.008, ma5_v + 0.30 * atr_v)
        sell_lo = max(buy_hi * 1.035, min(m_res, ma5_v + 1.40 * atr_v))
        sell_hi = max(sell_lo * 1.015, min(zt_p, max(m_res * 1.01, up_v)))
        buy_timing = "3~5日小波段节奏：尾盘或盘中缩量回踩5/10线绿区低吸（严禁早盘急拉追高）"
        sell_timing = "拿3~5天等急拉入橙区滞涨分批落袋（不强求明天必卖），跌破10线/红线认错"
    elif pool == "T_SWING":
        # V11.2 强势回踩反包：以今日回调低点与10日线构筑紧止损，次日反抽目标 +3.2%~+5.8%
        med_a = min(max(_sf(s["med_amp10"][i], 4.2), 3.0), 7.2) / 100.0
        stop_line = max(min(l_v * 0.992, ma10_v * 0.99, bbi_v), c_v * 0.955)
        anchor = min(c_v, max(l_v * 1.008, min(ma5_v, vwap_v)))
        buy_lo = max(stop_line * 1.008, min(l_v * 1.005, anchor - 0.25 * atr_v))
        buy_hi = max(buy_lo * 1.008, min(c_v * 1.01, anchor + 0.30 * atr_v))
        sell_lo = max(buy_hi * 1.032, min(m_res, buy_hi * (1.0 + max(0.032, med_a * 0.78))))
        sell_hi = max(sell_lo * 1.015, min(zt_p, buy_hi * (1.0 + max(0.055, med_a * 1.15))))
        t_buy_lo = round(buy_lo, 2)
        t_buy_hi = round(buy_hi, 2)
        t_sell_lo = round(sell_lo, 2)
        t_sell_hi = round(sell_hi, 2)
        buy_timing = "T日14:30尾盘确认缩量止跌在5/10线绿区低吸（放量砸破均线绝不接飞刀）"
        sell_timing = "T+1次日早盘9:35-10:15反包冲入橙区(+3.2%~+5.8%)直接落袋走人；次日不反弹破均价果断换股，破红线认错"
    elif pool in ("KW_START", "KW_SEED"):
        pit_low = float(np.min(s["L"][max(0, i - 4):i + 1])) if bool(s["wyckoff_spring"][i]) else l_v
        stop_line = pit_low * 0.995
        anchor = min(c_v, max(pit_low * 1.015, min(ma5_v, vwap_v)))
        buy_lo = max(stop_line * 1.01, anchor - 0.30 * atr_v)
        buy_hi = max(buy_lo * 1.01, min(c_v * 1.012, anchor + 0.35 * atr_v))
        sell_lo = max(buy_hi * 1.03, m_res - 0.25 * atr_v)
        sell_hi = max(sell_lo * 1.015, min(zt_p, m_res * 1.01))
        if pool == "KW_SEED":
            buy_timing = "3~5日左侧潜伏：仅限轻仓在绿区埋伏并配合老王暗吸确认（不适合硬做隔日一进一出）"
            sell_timing = f"耐心拿3~5天等放量点火冲抵({tom_res_name})橙区落袋；有效跌破坑底红线立刻认错"
        else:
            buy_timing = "T日14:30尾盘或10:00后回踩绿区守均价试错（冰点修复胜率高，分化市慎追）"
            sell_timing = f"T+1~T+2冲抵头顶阻力({tom_res_name})橙区逢滞涨落袋；破坑底红线立刻认错"
    else:
        stop_line = t_def
        anchor = min(c_v, max(stop_line * 1.008, min(ma5_v, vwap_v)))
        buy_lo = max(stop_line * 1.008, anchor - 0.35 * atr_v)
        buy_hi = max(buy_lo * 1.008, anchor + 0.35 * atr_v)
        res_base = m_res if c_v >= t_res * 0.99 else t_res
        sell_lo = max(buy_hi * 1.028, res_base - 0.25 * atr_v)
        sell_hi = max(sell_lo * 1.012, min(zt_p, res_base * 1.012))
        bo_lo = round(res_base, 2)
        bo_hi = round(min(zt_p, res_base * 1.015), 2)
        buy_timing = "T+1第一主力：14:30尾盘确认或10:00后回踩绿区站均价低吸（赔率<0.65或距硬压<2%不追）"
        sell_timing = f"T+1次日早盘冲入阻力({tom_res_name})橙区遇滞涨直接落袋；放量站稳上沿才格局"

    stop_line = round(max(stop_line, 0.01), 2)
    buy_lo = round(max(buy_lo, stop_line * 1.005), 2)
    buy_hi = round(max(buy_hi, buy_lo * 1.005), 2)
    sell_lo = round(max(sell_lo, buy_hi * 1.005), 2)
    sell_hi = round(max(sell_hi, sell_lo * 1.005), 2)
    meat_pct = (sell_lo - buy_hi) / max(buy_hi, 0.01) * 100.0
    zone_squeezed = bool(pool != "DRAGON" and res_is_hard and meat_pct < HARD_RES_WARN_PCT)

    return {
        "stop_line": stop_line,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": sell_lo,
        "sell_hi": sell_hi,
        "bo_lo": bo_lo,
        "bo_hi": bo_hi,
        "t_buy_lo": t_buy_lo,
        "t_buy_hi": t_buy_hi,
        "t_sell_lo": t_sell_lo,
        "t_sell_hi": t_sell_hi,
        "hard_res": hard_res_val,
        "res_is_hard": res_is_hard,
        "hard_dist_pct": hard_dist_pct,
        "zone_squeezed": zone_squeezed,
        "buy_timing": buy_timing,
        "sell_timing": sell_timing,
    }


def _build_why_and_risk(s, i, pool, zones, is_loss, is_low_val, is_quasi_dragon, tom_res_name):
    """按独立引擎生成大白话【核心机会】与【核心风险】（V11.2 · Python 3.11 零反斜杠安全写法）"""
    g60 = _sf(s["gain60"][i], 0.0)
    bs = _sf(s["bot_support"][i], 0.0)
    db = _sf(s["down_beta20"][i], 1.0)
    r2 = _sf(s["r2_20"][i], 0.0)
    mdd = _sf(s["max_dd_20"][i], 0.0)
    med_a = _sf(s["med_amp10"][i], 0.0)
    p250 = _sf(s["pos_250"][i], 50.0)
    cr = _sf(s["cost_ratio"][i], 1.0)
    aid = _sf(s["alpha_id"][i], 0.0)
    glue_v = _sf(s["ma_glue"][i], 0.0)
    scr_v = _sf(s["scr"][i], 0.0)
    sell_lo_v = zones["sell_lo"]
    stop_v = zones["stop_line"]
    res_grade = "硬天花板" if zones.get("res_is_hard") else "软阻力"

    if pool == "DRAGON":
        d_lbl = "冲板准龙" if is_quasi_dragon else "低位首/二板强龙"
        why = f"[T+1主力] {d_lbl}（60日涨{g60:.1f}%）+ 五灯以上共振，独立超额{aid:+.1f}%，2年回测次日冲高>=2%超50%"
        loss_tail = "（且为亏损股，禁入精选）" if is_loss else ""
        risk = f"高波动博弈：次日冲高+3.5%~+6.5%不贪连板及时锁利；炸板破均价或高开>6%盲追易吃大面{loss_tail}"
    elif pool == "SLOW_BULL":
        stage = "初段慢牛" if g60 < 28.0 else "中段稳牛"
        val_tail = " + 盈利低估硬底" if is_low_val else ""
        why = f"[3~5日波段] {stage}回踩低吸：趋势拟合R²={r2:.2f}、最大回撤{mdd:.1f}%、下行Beta={db:.2f}，底峰托底{bs:.0f}%{val_tail}"
        risk = "慢牛靠多日小阳复利，天生不适合硬做隔日一进一出；最怕急拉追高与老王「慢拉暗出」，破10线止损"
    elif pool == "T_SWING":
        why = f"[T+1主力·强势反包] 近7日具涨停/强阳基因 + 今日缩量回踩5/10线获下影/均价承接，中位振{med_a:.1f}%、底峰{bs:.0f}%，博明天早盘反包冲高+3.2%~+5.8%"
        risk = f"最怕次日开盘不反包反而放量砸破支撑（次日早盘压均价下果断平盘换股）；有效跌破红线{stop_v:.2f}立刻认错绝不拖成长线"
    elif pool == "KW_START":
        st_lbl = "破底翻（假跌破箱底洗盘后放量拉回）" if s["wyckoff_spring"][i] else "底部放量破冰首启"
        why = f"[T+1~T+2修复] {st_lbl}，60日低位({g60:.1f}%) + 坑底止损极近，冰点修复胜率更高"
        risk = f"分化电风扇市最怕一日游假启动，必须经老王真资确认；冲抵{tom_res_name}[{res_grade}]({sell_lo_v:.2f})滞涨先走，破{stop_v:.2f}认错"
    elif pool == "KW_SEED":
        seed_head = f"250日圆弧大底(年内分位{p250:.0f}%·四线粘合{glue_v:.1f}%)" if s["round_bot_ok"][i] else "低位抗跌大底"
        why = f"[3~5日潜伏] {seed_head}，底峰托底{bs:.0f}%，老王真暗吸确认后可绿区轻仓拿先手"
        risk = "左侧潜伏未点火，拿来做隔日T+1容易横盘白交手续费；需耐心持3~5日博启动，破坑底必撤"
    elif pool == "KW_RES":
        why = f"[T+1第一主力] 多图同字共振 + 五灯以上 + 独立超额{aid:+.1f}%，筹码锁仓(筹峰{scr_v:.1f})、底峰{bs:.0f}%，2年回测裸跑唯一正期望引擎"
        sq_tail = "上方硬天花板较近，等回踩绿区再动手" if zones["zone_squeezed"] else "高开>3.5%不追，次日早盘冲入橙区滞涨先落袋"
        risk = f"紧盯头顶{tom_res_name}[{res_grade}]({sell_lo_v:.2f})抛压与老王明拉暗砸；{sq_tail}"
    else:
        why = f"手动自选/持仓体检：250日分位{p250:.0f}%、下行Beta={db:.2f}、脚下底峰{bs:.0f}%，按四色区间与T+1纪律盯防"
        risk = f"当前未触发四大引擎新开仓信号，空仓多看少动；持仓重点防头顶{tom_res_name}[{res_grade}]({sell_lo_v:.2f})回落与红线{stop_v:.2f}"

    return why, risk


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
):
    if pick_flags is None:
        pick_flags = (
            env_flag("PICK_3_ACTIVE", True),
            env_flag("PICK_2_ACTIVE", True),
            env_flag("PICK_3_DI", True),
            env_flag("PICK_2_DI", True),
        )
    if engine_flags is None:
        engine_flags = (
            env_flag("USE_KEYWORD", True),
            env_flag("USE_DRAGON", True),
            env_flag("USE_SLOW_BULL", True),
            env_flag("USE_TSWING", True),
        )

    df, data_src, has_real_amount = fetch_daily_kline(q["symbol"], days=280, qfq=True)
    if df.empty:
        return None
    qd = q["date"]
    if qd:
        live_row = {
            "date": qd,
            "open": q["open"],
            "high": q["high"],
            "low": q["low"],
            "close": q["close"],
            "vol": q["vol"],
            "amount": q["amount"],
            "turn_hist": q["turnover"] if q["turnover"] > 0 else np.nan,
        }
        if df["date"].iloc[-1] == qd:
            for k, v in live_row.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif qd > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([live_row])], ignore_index=True)

    if len(df) < 60:
        return None

    nm = q["name"].upper()
    is_valid_mb = (
        (q["code"].startswith("60") or q["code"].startswith("00"))
        and ("ST" not in nm)
        and (not nm.startswith("S"))
        and ("退" not in nm)
    )
    peer_name, peer_close_map = get_peer_benchmark(q.get("float_mv", 50.0))

    s = compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_close_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=is_valid_mb,
        is_live_intraday=is_live_intraday,
        from_open=from_open,
        has_real_amount=has_real_amount,
        chip_lookback=300,
    )

    n = s["n"]
    i = n - 1
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    pe_ttm = to_float(q.get("pe_ttm"), 0.0)
    pb = to_float(q.get("pb"), 0.0)

    cls = classify_bar_signal(
        s, i,
        pick_flags=pick_flags,
        engine_flags=engine_flags,
        is_loss=is_loss,
        is_low_val=is_low_val,
        pe_ttm=pe_ttm,
        pb=pb,
        market_breadth=market_breadth,
    )
    pool = cls["pool"]
    if (pool is None) and (not force_detail):
        return None
    if pool is None:
        pool = "DIAG"

    matched_engines = cls["matched_engines"]
    engine_scores = cls["engine_scores"]
    hit_cnt = cls["hit_cnt"]
    hit_word = cls["hit_word"]
    hit_charts = cls["hit_charts"]
    lamp_exempt = cls["lamp_exempt"]
    is_quasi_dragon = cls["is_quasi_dragon"]
    has_fatal_risk = cls["has_fatal_risk"]
    blocked_reason = cls["blocked_reason"]
    focus_score = cls["focus_score"]
    safety_grade = cls["safety_grade"]

    time_phase = get_time_phase(is_live_intraday, from_open)
    is_call_auction = (time_phase == "CALL_AUCTION")
    early_ban = (time_phase == "EARLY_BAN")
    intraday_obs = is_live_intraday and (30 <= from_open < 210)
    ln = int(s["lights"][i])
    breadth_freeze = bool((market_breadth or {}).get("is_freeze", False))
    breadth_diverge = bool((market_breadth or {}).get("is_diverge", False))

    mr_val = _sf(s["tom_res"][i])
    cu_val = _sf(s["chip_up"][i], -1.0)
    gp_val = _sf(s["gap_res"][i], -1.0)
    if pool == "T_SWING":
        tom_res_name = "反包目标"
    elif s["m_real_res"][i] >= 900000.0:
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
    elif abs(mr_val - _sf(s["h20"][i], -1.0)) < 0.003:
        tom_res_name = "20日前高"
    else:
        tom_res_name = "短压"

    zones = calc_four_color_zones(s, i, pool, tom_res_name, is_live_intraday, is_quasi_dragon=is_quasi_dragon)
    why_pick, core_risk = _build_why_and_risk(s, i, pool, zones, is_loss, is_low_val, is_quasi_dragon, tom_res_name)

    trend_ok = bool(
        s["normal_mb"][i] and s["l1"][i] and s["l2"][i] and s["liq10"][i] and (not s["low_price_mine"][i])
        and (not s["mkt_freeze"][i]) and (not s["brk"][i]) and (not s["nuke"][i])
        and (not s["bad_bomb"][i]) and (not s["mine_all"][i]) and (not s["bleed"][i])
    )
    eff_bo = bool(
        intraday_obs and trend_ok and s["peer_valid"][i] and (s["C"][i] > s["today_res"][i]) and s["vwap_hold"][i]
        and (_sf(s["vr5"][i]) >= 1.20) and (_sf(s["turn"][i]) < 18.0) and (_sf(s["upper_shd"][i]) < 0.32) and (_sf(s["pct"][i]) <= 7.8)
        and (not s["zt"][i]) and (not s["touch_fail"][i]) and (not s["big_press"][i]) and (not s["momentum_over"][i])
        and (_sf(s["alpha_id"][i]) >= 1.0) and (_sf(s["er10"][i]) >= 0.25)
    )
    near_res = bool(
        s["normal_mb"][i] and (not s["zt"][i]) and (not s["touch_fail"][i])
        and (s["today_res"][i] * 0.985 <= s["C"][i] <= s["today_res"][i] * 1.008)
        and s["vwap_hold"][i] and (not s["touch_sell"][i]) and (not eff_bo)
    )
    has_draft = bool(s["tu_draft"][i] or s["gong_draft"][i] or s["tui_draft"][i] or s["xi_draft"][i])
    liq_short = bool(
        (s["tu_draft"][i] and not s["liq10"][i])
        or (s["gong_draft"][i] and not s["liq15"][i])
        or (s["tui_draft"][i] and not s["liq10"][i])
        or (s["xi_draft"][i] and not s["liq08"][i])
    )
    prev_plan = bool(s["rs_tu"][i - 1] or s["rs_gong"][i - 1] or s["rs_tui"][i - 1] or s["rs_xi"][i - 1] or s["rs_qi"][i - 1]) if i > 0 else False

    def_code = (
        1 if s["brk"][i] else 2 if s["nuke"][i] else 3 if s["bad_bomb"][i] else 4 if s["ho_brk"][i] else
        5 if s["fake_bo"][i] else 6 if s["mine_core"][i] else 7 if s["stag3"][i] else 8 if s["bleed"][i] else
        9 if s["good_bomb"][i] else 38 if pool == "DRAGON" else 10 if s["zt"][i] else 11 if s["touch_sell"][i] else
        12 if (near_res and pool not in ("SLOW_BULL", "T_SWING", "KW_START")) else
        13 if (s["rs_che_raw"][i] and not s["rs_xi"][i] and pool not in ("SLOW_BULL", "T_SWING")) else
        14 if (s["alert_raw"][i] and not s["rs_tu"][i]) else 0
    )
    disc_code = (
        15 if ((s["low_price_mine"][i] and has_draft) or liq_short) else
        16 if (s["mkt_freeze"][i] and has_draft) else
        17 if (s["sys_crash"][i] and (has_draft or eff_bo)) else
        18 if (is_call_auction or (early_ban and (prev_plan or (ln >= 5 and s["vwap_hold"][i]) or pool != "DIAG"))) else
        19 if ((s["tu_draft"][i] and s["rr"][i] < 0.75) or (s["gong_draft"][i] and s["rr"][i] < 0.75) or (s["tui_draft"][i] and s["rr"][i] < 0.75) or (s["xi_draft"][i] and s["rr"][i] < 0.70)) else
        20 if (intraday_obs and (s["rs_tu"][i] or s["rs_gong"][i] or s["rs_tui"][i] or s["rs_qi"][i]) and not eff_bo) else 0
    )
    off_code = (
        36 if pool == "SLOW_BULL" else
        37 if pool == "T_SWING" else
        21 if eff_bo else 33 if s["rs_tu"][i] else 22 if s["rs_gong"][i] else 23 if s["rs_tui"][i] else
        24 if (s["rs_xi"][i] and intraday_obs) else 25 if s["rs_xi"][i] else 34 if (s["rs_qi"][i] or pool == "KW_START") else 0
    )
    norm_code = (
        35 if (s["rs_di"][i] or pool == "KW_SEED") else 26 if not s["l2"][i] else 27 if not s["l1"][i] else
        28 if s["big_press"][i] else 29 if s["momentum_over"][i] else
        30 if (s["vcp_dot"][i] and s["l1"][i] and s["l2"][i]) else 31 if trend_ok else 32
    )
    status_code = 0 if not s["normal_mb"][i] else (
        def_code if def_code > 0 else (
            disc_code if disc_code > 0 else (
                off_code if off_code > 0 else norm_code
            )
        )
    )

    # V11.2 回测验证择时：分化电风扇市严控仓位(0.60x)，冰点恐慌修复允许轻仓精选低吸(0.75x)
    env_k = (
        (0.75 if pool in ("KW_START", "DRAGON", "T_SWING") else 0.50) if (s["mkt_freeze"][i] or s["sys_crash"][i]) else (
            0.65 if s["mkt_diverge"][i] else 1.0
        )
    )
    if breadth_diverge:
        env_k *= 0.70
    elif breadth_freeze:
        env_k *= 0.75

    base_pos = (
        10.0 if (pool == "DRAGON" and is_quasi_dragon) else (
            15.0 if pool in ("DRAGON", "T_SWING", "KW_START") else (
                20.0 if (pool == "SLOW_BULL" or s["rs_tu"][i] or s["rs_xi"][i]) else (
                    25.0 if (s["rs_gong"][i] or eff_bo) else (
                        15.0 if s["rs_tui"][i] else (
                            10.0 if pool == "KW_SEED" else 0.0
                        )
                    )
                )
            )
        )
    )
    rr_k = 1.0 if pool == "DRAGON" else (1.05 if s["rr"][i] >= 1.2 else (0.90 if s["rr"][i] < 0.75 else 1.0))
    raw_pos = min(base_pos * env_k * rr_k, 1.5 / max(_sf(s["stop_dist"][i], 4.0), 0.1) * 100.0) * (
        0.5 if status_code == 24 else (0.7 if status_code == 21 else 1.0)
    )
    cap_max = 10 if (pool == "DRAGON" and is_quasi_dragon) else (15 if pool in ("DRAGON", "T_SWING") else 25)
    min_floor = 5 if (breadth_freeze or breadth_diverge or (pool == "DRAGON" and is_quasi_dragon)) else 10
    pos_pct = int(min(max(int(raw_pos // 5) * 5, min_floor if base_pos > 0 else 0), cap_max)) if base_pos > 0 else 0

    C_i, vwap_i = _sf(s["C"][i]), _sf(s["vwap"][i])
    price_xi = round((zones["buy_lo"] + zones["buy_hi"]) / 2.0, 2)
    price_bo = zones["bo_lo"] if zones["bo_lo"] is not None else zones["sell_lo"]
    price_sell = zones["sell_lo"]
    price_stop = zones["stop_line"]

    # 图 1~4 大白话
    c1_risk = bool(has_fatal_risk and (not s["zt"][i]) and (pool == "DIAG"))
    if pool == "DRAGON":
        d_tag_cn = "准龙冲锋" if is_quasi_dragon else ("冰点逆势龙" if hit_word == "逆势龙" else "低位龙头")
        c1_cmd = f"指令:【{d_tag_cn}】共振+{ln}灯，{'破均撤' if is_quasi_dragon else '博T+1冲高+3.5%~+6.5%落袋'}"
    elif pool == "SLOW_BULL":
        c1_cmd = f"指令:【{hit_word or '稳健慢牛'}·3-5日波段】R²={s['r2_20'][i]:.2f}/回撤{s['max_dd_20'][i]:.1f}%，绿区{zones['buy_lo']:.2f}~{zones['buy_hi']:.2f}低吸"
    elif pool == "T_SWING":
        c1_cmd = f"指令:【T+1强势反包】近7日强阳基因+缩量回踩5/10线，绿区{zones['buy_lo']:.2f}~{zones['buy_hi']:.2f}吸/次日橙区{zones['sell_lo']:.2f}走"
    elif s["zt"][i]:
        c1_cmd = "指令:【高位/弱板】持仓格局守均价，空仓慎排"
    elif s["wyckoff_spring"][i]:
        c1_cmd = f"指令:【破底翻】砸破箱底诱空拉回(破坑底{price_stop:.2f}撤)"
    elif s["m_tu"][i]:
        c1_cmd = "指令:【突】低位平台首破"
    elif s["m_gong"][i]:
        c1_cmd = "指令:【攻】强势突破"
    elif s["m_tui"][i]:
        c1_cmd = "指令:【推】连阳推升"
    elif s["m_xi"][i]:
        c1_cmd = "指令:【吸】缩量回踩"
    elif s["m_qi"][i]:
        c1_cmd = "指令:【底启】底部启动(破坑底撤)" if s["zone_bottom"][i] else "指令:【高位伪启】慎追"
    elif s["m_luo"][i]:
        c1_cmd = "指令:【落】高位派发/退潮止盈"
    elif s["m_che"][i]:
        c1_cmd = "指令:【撤】假启动触发止损"
    elif c1_risk:
        c1_cmd = "指令:【避险/兑现】触发风控看雷达"
    elif s["round_bot_ok"][i]:
        c1_cmd = "指令:【圆弧底·3-5日潜伏】250日低位四线粘合厚底峰(待老王暗吸)"
    elif s["m_di"][i]:
        c1_cmd = "指令:【底】低位衰竭观察(待老王验资)"
    elif C_i >= s["bbi"][i]:
        c1_cmd = "指令:【持股】守止盈/生命线"
    else:
        c1_cmd = "指令:【空仓观望】弱势区"

    z_state = (
        "红柱加速流入｜" if (s["zj_flow"][i] >= 0 and s["zj_flow"][i] >= s["zj_flow"][i - 1]) else (
            "黄柱流入减速｜" if s["zj_flow"][i] >= 0 else (
                "青柱水下暗吸｜" if s["zj_flow"][i] > s["zj_flow"][i - 1] else "蓝柱持续流出｜"
            )
        )
    )
    bs_i = _sf(s["bot_support"][i], 30.0)
    s_state = "底峰厚锁仓" if (s["scr"][i] <= 18 and bs_i >= 45) else ("筹码高度锁仓" if s["scr"][i] <= 15 else ("筹码较集中" if s["scr"][i] <= 24 else "筹码较分散"))
    c2_top = f"{z_state}{s_state}｜成本比{s['cost_ratio'][i]:.2f}"

    if not s["normal_mb"][i]:
        c2_bot = "非沪深主板或次新股,不适用本套资金模型"
    elif pool == "DRAGON":
        c2_bot = "资金结论:【低位强龙】需老王确认真封单/双入，明拉暗砸立刻弃"
    elif pool == "SLOW_BULL":
        c2_bot = f"资金结论:【稳健慢牛·波段】涨跌量比{s['up_dn_vol20'][i]:.2f}、下行Beta{s['down_beta20'][i]:.2f}，老王无派发即贴线吸"
    elif pool == "T_SWING":
        c2_bot = f"资金结论:【T+1强势反包】缩量洗盘主力资金未出(zj={s['zj_flow'][i]:.1f})，老王无大额出逃即可低吸博次日反包"
    elif s["zj_qi"][i]:
        c2_bot = "资金结论:【启】真资破冰点火!待老王暗盘终验"
    elif s["zj_tu"][i]:
        c2_bot = "资金结论:【突】放量穿筹码峰解放!真资突破信号"
    elif s["zj_gong"][i]:
        c2_bot = "资金结论:【攻】高弹性锁仓强攻!主力真金主升"
    elif s["zj_tui"][i]:
        c2_bot = "资金结论:【推】资金连红递增推升!筹码稳步上移"
    elif s["zj_xi"][i]:
        c2_bot = "资金结论:【吸】缩量洗盘资金未出!健康锁仓回踩"
    elif s["zj_po"][i]:
        c2_bot = "资金结论:【破】资金放量破零轴转空!坚决清仓避险"
    elif s["zj_luo"][i]:
        c2_bot = "资金结论:【落】资金偷跑/高位派发!逢高分批落袋"
    elif s["zj_che"][i]:
        c2_bot = "资金结论:【撤】资金断流或破买低!短线假启快撤"
    elif s["zj_di"][i]:
        c2_bot = "资金结论:【底】低位暗吸现底背离,待老王暗盘确认"
    elif s["zj_flow"][i] >= 0:
        c2_bot = "资金结论:主力净流入区间,严守四色买卖区间执行"
    else:
        c2_bot = "资金结论:蓝柱持续净流出,弱势抽血期管住手"

    l3_txt = "3量能亮" if s["l3"][i] else ("3量能缩" if s["vol_shrink"][i] else ("3量能热" if s["vol_hot"][i] else "3量能冷"))
    c3_top = (
        f"{'1大势亮' if s['l1'][i] else '1大势灭'} {'2多空亮' if s['l2'][i] else '2多空灭'} {l3_txt} "
        f"{'4承接亮' if s['l4'][i] else '4承接灭'} {'5动能亮' if s['l5'][i] else '5动能灭'} {'6拐点亮' if s['l6'][i] else '6拐点灭'}"
    )
    if pool in ("SLOW_BULL", "T_SWING"):
        c3_bot = f"{ln}亮{6 - ln}灭｜{ENGINE_CN[pool]}独立评价(不卡六灯)，看强势基因与缩量承接"
    elif lamp_exempt:
        c3_bot = f"{ln}亮{6 - ln}灭｜底部赛道豁免六灯，核心看坑底止损与老王暗盘"
    elif ln >= 5:
        c3_bot = f"{ln}亮{6 - ln}灭｜五灯以上多头强!配合关键词共振或低位龙头可做"
    else:
        c3_bot = f"{ln}亮{6 - ln}灭｜四灯及以下震荡弱势，右侧共振与龙头不参与"

    res_lvl_tag = "硬压" if zones.get("res_is_hard") else "软压"
    c4_top_txt = f"买区{zones['buy_lo']:.2f}~{zones['buy_hi']:.2f}｜卖区{zones['sell_lo']:.2f}~{zones['sell_hi']:.2f}({tom_res_name}·{res_lvl_tag})｜止损{zones['stop_line']:.2f}"
    if blocked_reason and pool == "DIAG":
        c4_top_txt = f"[{blocked_reason}] {c4_top_txt}"
    c4_bot_txt = f"买：{zones['buy_timing']} ｜ 卖：{zones['sell_timing']}"

    # 打包最近 75 个交易日四联图绘图序列
    w = min(75, n)
    st = n - w
    c1_marks, c2_marks, c4_pos_bars, c4_neg_bars = [], [], [], []
    c2_bars = []
    l_rows = [[] for _ in range(6)]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]

    for k in range(st, n):
        idx_k = k - st
        for flag, lbl, col, pos in [
            (s["m_tu"][k], "突", "#0088ff", "low"),
            (s["m_gong"][k], "攻", "#ff3b30", "low"),
            (s["m_tui"][k], "推", "#00e5ff", "low"),
            (s["m_xi"][k], "吸", "#ffd60a", "low"),
            (s["m_qi"][k], "破翻" if s["wyckoff_spring"][k] else "启", "#ff2df7", "low"),
            (s["m_di"][k], "底", "#ffd60a", "low"),
            (s["m_luo"][k], "落", "#ff4dff", "high"),
            (s["m_che"][k], "撤", "#00d966", "high"),
            (s["m_po"][k], "破", "#00b34d", "high"),
        ]:
            if flag:
                c1_marks.append([idx_k, clean_num(L[k] * 0.985 if pos == "low" else H[k] * 1.015), lbl, col, pos])

        zf = _sf(s["zj_flow"][k])
        zf_p = _sf(s["zj_flow"][k - 1]) if k > 0 else zf
        zcol = "#ff3b30" if (zf >= 0 and zf >= zf_p) else ("#ffd60a" if zf >= 0 else ("#00e5ff" if zf > zf_p else "#2f7cff"))
        c2_bars.append({"value": clean_num(zf, 1), "itemStyle": {"color": zcol}})

        for flag, lbl, col, side in [
            (s["zj_tu"][k], "突", "#0088ff", 1),
            (s["zj_gong"][k], "攻", "#ff3b30", 1),
            (s["zj_tui"][k], "推", "#00e5ff", 1),
            (s["zj_xi"][k], "吸", "#ffd60a", 1),
            (s["zj_qi"][k], "启", "#ff2df7", 1),
            (s["zj_luo"][k], "落", "#ff4dff", 1),
            (s["zj_po"][k], "破", "#00d966", -1),
            (s["zj_che"][k], "撤", "#00aa44", -1),
            (s["zj_di"][k], "底", "#ffd60a", -1),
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
            p_val, p_lbl, p_col = 4.8, "突", "#0088ff"
        elif s["rs_gong"][k]:
            p_val, p_lbl, p_col = 5.2, "攻", "#ff453a"
        elif s["rs_tui"][k]:
            p_val, p_lbl, p_col = 4.2, "推", "#ffd60a"
        elif s["rs_xi"][k]:
            p_val, p_lbl, p_col = 3.5, "吸", "#00e5ff"
        elif s["rs_di_qi"][k] or s["wyckoff_spring"][k]:
            p_val, p_lbl, p_col = 4.6, "破翻" if s["wyckoff_spring"][k] else "底启", "#ff2df7"
        elif s["slow_bull_bar"][k]:
            p_val, p_lbl, p_col = 3.6, "慢", "#22c55e"
        elif s["t_swing_bar"][k]:
            p_val, p_lbl, p_col = 3.0, "T", "#38bdf8"
        elif s["rs_di"][k]:
            p_val, p_lbl, p_col = 2.6, "底", "#ffd60a"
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

    if is_call_auction:
        v98_tag = f"集合竞价｜{ln}灯"
    elif pool == "DRAGON":
        v98_tag = f"龙头[{hit_word}]｜{hit_cnt}图·{ln}灯"
    elif pool == "SLOW_BULL":
        v98_tag = f"{hit_word or '稳健慢牛'}[3-5日]｜R²={s['r2_20'][i]:.2f}"
    elif pool == "T_SWING":
        v98_tag = f"T+1反包[{hit_charts[0] if hit_charts else '回踩'}]｜振{s['med_amp10'][i]:.1f}%"
    elif pool == "KW_START":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜{ln}灯(豁免)"
    elif pool == "KW_RES":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜{ln}灯(主力)"
    elif pool == "KW_SEED":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜3-5日潜伏"
    else:
        v98_tag = f"自选体检｜{ln}灯·{safety_grade}"

    now_ts_str = get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    def_lbl = "回踩止损" if pool == "T_SWING" else ("坑底止损" if pool in ("KW_START", "KW_SEED") else ("破均撤" if is_quasi_dragon else "防守止损"))

    return {
        "pool": pool,
        "pool_type": pool,
        "matched_engines": matched_engines,
        "engine_scores": engine_scores,
        "tech_date": s["dates"][i],
        "tech_ts": now_ts_str,
        "tech_close": clean_num(C_i, 2),
        "v98_tag": v98_tag,
        "data_src": data_src,
        "hy_name": s["peer_name"],
        "peer_name": s["peer_name"],
        "hy_ok": bool(s["peer_valid"][i]),
        "hy_is_proxy": False,
        "is_zt": bool(s["zt"][i]),
        "is_quasi_dragon": is_quasi_dragon,
        "is_loss": is_loss,
        "is_low_val": is_low_val,
        "pe_ttm": q.get("pe_ttm"),
        "pb": q.get("pb"),
        "safety_grade": safety_grade,
        "wyckoff_spring": bool(s["wyckoff_spring"][i]),
        "round_bot_ok": bool(s["round_bot_ok"][i]),
        "time_phase": time_phase,
        "vol_ratio": round(float(s["ratio"]), 4),
        "vwap": clean_num(vwap_i, 2),
        "vwap_hold": bool(s["vwap_hold"][i]),
        "hit_cnt": hit_cnt,
        "hit_word": hit_word,
        "hit_charts": "+".join(hit_charts) if hit_charts else "未达门槛",
        "lamp_exempt": lamp_exempt,
        "has_fatal_risk": has_fatal_risk,
        "blocked_reason": blocked_reason,
        "focus_score": focus_score,
        "min_tech_score": cls["min_tech_score"],
        "min_total_score": cls["min_total_score"],
        "featured_min_score": FEATURED_MIN_SCORE,
        "lights": ln,
        "scr": clean_num(s["scr"][i], 1),
        "bot_support": clean_num(bs_i, 1),
        "rr": clean_num(s["rr"][i], 2),
        "hard_res": zones.get("hard_res"),
        "res_is_hard": bool(zones.get("res_is_hard", False)),
        "hard_dist_pct": zones.get("hard_dist_pct"),
        "alpha_id": clean_num(s["alpha_id"][i], 2),
        "down_res": clean_num(s["down_res15"][i], 2),
        "beta20": clean_num(s["beta20"][i], 2),
        "down_beta20": clean_num(s["down_beta20"][i], 2),
        "r2_20": clean_num(s["r2_20"][i], 2),
        "max_dd_20": clean_num(s["max_dd_20"][i], 1),
        "up_dn_vol20": clean_num(s["up_dn_vol20"][i], 2),
        "pos_250": clean_num(s["pos_250"][i], 1),
        "ma_glue": clean_num(s["ma_glue"][i], 1),
        "cost_ratio": clean_num(s["cost_ratio"][i], 2),
        "avg_amp10": clean_num(s["avg_amp10"][i], 1),
        "med_amp10": clean_num(s["med_amp10"][i], 1),
        "t_days10": int(s["t_days10"][i]),
        "reversion10": clean_num(s["reversion10"][i] * 100.0, 0),
        "box_amp20": clean_num(s["box_amp20"][i], 1),
        "box_pos20": clean_num(s["box_pos20"][i], 0),
        "vcr": clean_num(s["vcr"][i], 2),
        "er10": clean_num(s["er10"][i], 2),
        "vcp_coil": bool(s["vcp_coil"][i]),
        "vcp_tight": bool(s["vcp_tight"][i]),
        "vol_dry": bool(s["vol_dry"][i]),
        "alpha": clean_num(s["alpha_day"][i], 2),
        "alpha_hy": clean_num(s["alpha_id"][i], 2),
        "rs_pan": clean_num(s["rs_pan"][i], 2),
        "rs_hy": clean_num(s["rs_peer"][i], 2),
        "code": q["code"],
        "name": q["name"],
        "mv": clean_num(q["float_mv"], 0),
        "close": clean_num(C_i, 2),
        "pct": clean_num(s["pct"][i], 2),
        "turn": clean_num(s["real_turn"][i] if s["zt"][i] else s["turn"][i], 1),
        "amt_yi": clean_num(s["est_amt"][i] / 1e8, 2),
        "raw_amt_wan": clean_num(s["A"][i] / 10000.0, 1),
        "amt_wan": clean_num(s["A"][i] / 10000.0, 1),
        "winner": clean_num(s["winner"][i], 1),
        "gain60": clean_num(s["gain60"][i], 1),
        "vwap_tag": "均线上" if s["vwap_hold"][i] else "均线下",
        "status_code": status_code,
        "pos_pct": pos_pct,
        "zones": zones,
        "why_pick": why_pick,
        "core_risk": core_risk,
        "price_xi": price_xi,
        "price_bo": price_bo,
        "price_sell": price_sell,
        "price_stop": price_stop,
        "today_res": clean_num(s["today_res"][i], 2),
        "tom_def": price_stop,
        "def_label": def_lbl,
        "tom_res": clean_num(s["tom_res"][i], 2),
        "tom_res_name": tom_res_name,
        "c1_cmd": c1_cmd,
        "c2_top": c2_top,
        "c2_bot": c2_bot,
        "c3_top": c3_top,
        "c3_bot": c3_bot,
        "c4_top": c4_top_txt,
        "c4_bot": c4_bot_txt,
        "chart": chart_data,
    }


def run_full_screener(
    idx_map,
    stock_to_hy,
    is_live_intraday,
    from_open,
    pick_flags=None,
    mv_min=None,
    mv_max=None,
    engine_flags=None,
):
    """V11.2 四核独立并行全市场扫描（低位龙头 / 关键词共振 / 强势反包T+1 / 稳健慢牛）"""
    if mv_min is None:
        mv_min = to_float(os.environ.get("MV_MIN"), 15.0)
    if mv_max is None:
        mv_max = to_float(os.environ.get("MV_MAX"), 500.0)
    if pick_flags is None:
        pick_flags = (
            env_flag("PICK_3_ACTIVE", True),
            env_flag("PICK_2_ACTIVE", True),
            env_flag("PICK_3_DI", True),
            env_flag("PICK_2_DI", True),
        )
    if engine_flags is None:
        engine_flags = (
            env_flag("USE_KEYWORD", True),
            env_flag("USE_DRAGON", True),
            env_flag("USE_SLOW_BULL", True),
            env_flag("USE_TSWING", True),
        )
    use_kw, use_dragon, use_sb, use_ts = engine_flags
    if not any(engine_flags):
        return [], [], {"scanned": 0, "candidates": 0, "market_breadth": None}

    if is_live_intraday and from_open <= 0:
        print("当前处于 9:25-9:29 集合竞价期，跳过全市场扫描，请 9:30 开盘后(建议9:35后)再跑全天候选股。", flush=True)
        return [], [], {"scanned": 0, "candidates": 0, "auction_skip": True, "market_breadth": None}

    is_early = is_live_intraday and (0 < from_open < 30)
    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0

    all_syms = gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(fetch_qt_batch, batches):
            quotes.update(res)

    market_breadth = calc_market_breadth(quotes)

    candidates = []
    need_di = use_kw and (pick_flags[2] or pick_flags[3])
    min_amt_pre = (30000000.0 if need_di else 45000000.0) if is_early else (35000000.0 if need_di else 55000000.0)

    for q in quotes.values():
        nm = q["name"].upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q["close"] < 2.2 or q["prev_close"] <= 0:
            continue
        mv = q["float_mv"]
        if mv > 0 and (mv < mv_min or mv > mv_max):
            continue
        pct_v = (q["close"] - q["prev_close"]) / q["prev_close"] * 100.0
        if pct_v < -4.5:
            continue
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and not is_zt_now:
            continue
        if (not use_dragon) and (is_zt_now or pct_v >= 8.8):
            continue
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        if (not is_zt_now) and est_amt < min_amt_pre:
            continue
        if (not is_zt_now) and q["turnover"] > 0:
            if is_early and q["turnover"] >= 12.0:
                continue
            if (not is_early) and (q["turnover"] / ratio) >= 21.0:
                continue
        candidates.append(q)

    phase_tag = get_time_phase(is_live_intraday, from_open)
    print(
        f"V11.2四核引擎[{phase_tag}]扫主板({mv_min:.0f}-{mv_max:.0f}亿) | 广度:{market_breadth['label']}(涨{market_breadth['up_ratio']}%/跌停{market_breadth['dt_cnt']}) | 有效:{len(quotes)} | 精算:{len(candidates)}",
        flush=True,
    )
    active_list, di_list = [], []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [
            ex.submit(
                analyze_stock_v98, q, idx_map, stock_to_hy,
                is_live_intraday, from_open, False, pick_flags, market_breadth, engine_flags
            )
            for q in candidates
        ]
        for fut in as_completed(futs):
            res = fut.result()
            if not res:
                continue
            if res["pool"] == "KW_SEED":
                di_list.append(res)
            elif res["pool"] in ("DRAGON", "KW_RES", "KW_START", "SLOW_BULL", "T_SWING"):
                active_list.append(res)

    active_list.sort(
        key=lambda x: (
            (x.get("focus_score") or 0) - POOL_MIN_TECH_SCORE.get(x.get("pool"), 35),
            x.get("focus_score") or 0,
            x["rr"] or 0,
        ),
        reverse=True,
    )
    di_list.sort(
        key=lambda x: (x.get("focus_score") or 0, x.get("bot_support") or 0, x.get("down_res") or 0),
        reverse=True,
    )
    return active_list, di_list, {
        "scanned": len(quotes),
        "candidates": len(candidates),
        "dragon_cnt": sum(1 for x in active_list if "DRAGON" in (x.get("matched_engines") or [])),
        "kw_cnt": sum(1 for x in active_list if x.get("pool") in ("KW_RES", "KW_START")),
        "slow_bull_cnt": sum(1 for x in active_list if "SLOW_BULL" in (x.get("matched_engines") or [])),
        "tswing_cnt": sum(1 for x in active_list if "T_SWING" in (x.get("matched_engines") or [])),
        "seed_cnt": len(di_list),
        "market_breadth": market_breadth,
        "scan_ts": get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


# ==================== 分引擎老王 35 分适配模型（技术 65 分 + 老王 35 分 = 100 分） ====================

def calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan, pool_type="KW_RES"):
    base = float(focus_score or 0.0)
    if lw_mp_wan is None and lw_ap_wan is None:
        return int(round(base))

    mp = float(lw_mp_wan or 0.0)
    ap = float(lw_ap_wan or 0.0)
    tot = mp + ap
    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0

    lw_score = 0.0
    if pool_type == "SLOW_BULL":
        if mp > 0 and ap < 0:
            lw_score = -25.0
        elif mp <= 0 and ap <= 0:
            lw_score = -18.0
        elif mp > 0 and ap > 0:
            lw_score = 18.0 + (min(tot_pct * 4.0, 17.0) if has_amt else min(tot / 150.0, 17.0)) if (not has_amt or tot_pct >= 0.8) else min(tot_pct * 10.0, 10.0)
        elif ap > 0:
            if tot >= 0 and (not has_amt or ap_pct >= 0.8):
                lw_score = 16.0 + (min(ap_pct * 3.5, 19.0) if has_amt else min(ap / 150.0, 19.0))
            elif ap >= abs(mp) * 0.55 and (not has_amt or ap_pct >= 0.8):
                lw_score = 10.0 + (min(ap_pct * 2.5, 12.0) if has_amt else min(ap / 250.0, 12.0))
            else:
                lw_score = -8.0
    elif pool_type == "T_SWING":
        # 强势反包低吸：偏好暗盘托底或明暗双入，严打明拉暗砸
        if mp > 0 and ap < 0:
            lw_score = -24.0
        elif mp <= 0 and ap <= 0:
            lw_score = -18.0 if (has_amt and abs(tot_pct) >= 1.2) else 4.0
        elif mp > 0 and ap > 0:
            lw_score = 20.0 + (min(tot_pct * 3.5, 15.0) if has_amt else min(tot / 180.0, 15.0))
        elif ap > 0:
            if tot >= 0 or ap >= abs(mp) * 0.55:
                lw_score = 18.0 + (min(ap_pct * 3.2, 17.0) if has_amt else min(ap / 180.0, 17.0))
            else:
                lw_score = 4.0
    elif pool_type == "DRAGON":
        if mp > 0 and ap < 0:
            lw_score = -25.0
        elif mp > 0 and ap > 0:
            lw_score = 16.0 + (min(tot_pct * 3.0, 19.0) if has_amt else min(tot / 200.0, 19.0)) if (not has_amt or tot_pct >= 1.2) else 4.0
        elif ap > 0 and mp <= 0:
            if (tot >= 0 or ap >= abs(mp) * 0.70) and (not has_amt or ap_pct >= 1.2):
                lw_score = 14.0 + (min(ap_pct * 2.5, 18.0) if has_amt else min(ap / 200.0, 18.0))
            else:
                lw_score = -12.0
        else:
            lw_score = -20.0
    else:
        if mp > 0 and ap > 0:
            if has_amt and tot_pct < 1.2:
                lw_score = min(tot_pct * 4.0, 5.0)
            else:
                lw_score = 15.0 + (min(tot_pct * 3.0, 20.0) if has_amt else min(tot / 200.0, 20.0))
        elif ap > 0 and mp <= 0:
            if has_amt and ap_pct < 1.2:
                lw_score = min(ap_pct * 3.0, 4.0)
            elif tot >= 0:
                lw_score = 12.0 + (min(ap_pct * 2.5, 18.0) if has_amt else min(ap / 200.0, 18.0))
            elif ap >= abs(mp) * 0.65:
                lw_score = min(4.0 + (ap_pct * 1.2 if has_amt else ap / 400.0), 12.0)
            else:
                lw_score = -10.0
        elif mp > 0 and ap < 0:
            lw_score = -20.0
        else:
            lw_score = -15.0

    return int(min(max(round(base + lw_score), 0), 100))


# ==================== V11.2 五级漏斗终审裁决（分化严控仓位 + 冰点精选修复 + 强势反包） ====================

def combine_v98_and_laowang(
    pool_type,
    hit_word,
    hit_cnt,
    lights,
    pos_pct,
    has_fatal_risk,
    blocked_reason,
    lw_mp_wan,
    lw_ap_wan,
    is_manual=False,
    raw_amt_wan=None,
    time_phase="AFTER_HOURS",
    vol_ratio=1.0,
    vwap_hold=True,
    is_stale_tech=False,
    is_intraday_broken=False,
    focus_score=None,
    lw_ts=None,
    is_loss=False,
    market_breadth=None,
    is_holding=False,
    is_quasi_dragon=False,
    now_bj=None,
):
    keep_protected = bool(is_manual or is_holding)
    keep_pfx = "💼 持仓守护" if is_holding else "📌 自选保留"

    if is_stale_tech:
        if keep_protected:
            return f"{keep_pfx}·昨日图待重算", "新交易日已开盘，请点「☁️ 云端重算」更新今日四图后再判", True, 0
        return "⏳ 昨日图过期·待重算", "新交易日严禁拿昨日形态配今日老王，请点「☁️ 云端重算」", True, 0

    if is_intraday_broken:
        if keep_protected:
            return f"{keep_pfx}·盘中大回撤", "现价较上次重算明显回落，旧买点已失效，请点「☁️ 云端重算」复核", True, 0
        return "⚠️ 盘中走坏·待重算", "现价较上午重算大幅回落，禁止沿用旧买点，请点「☁️ 云端重算」", True, 0

    if has_fatal_risk:
        if keep_protected:
            return f"{keep_pfx}·风控预警", "持仓/自选不自动踢｜触发破/炸/雷/落/阴/撤或低开核按，立刻看防守位", True, 0
        return "❌ 踢出·风控排雷", "触发破/炸/雷/落/阴/撤或低开核按，无条件淘汰", False, 0

    if time_phase == "CALL_AUCTION":
        return "🔔 9:25集合竞价·待开盘", "竞价期无K线实体，盯紧持仓防核按，9:30开盘走稳(建议9:35后)再选股", True, 0

    has_lw = (lw_mp_wan is not None) or (lw_ap_wan is not None)
    lw_age = calc_trading_minutes_between(lw_ts, now_bj=now_bj) if (has_lw and lw_ts) else None
    lw_expired = bool(
        has_lw and lw_age is not None and (
            lw_age >= 9999 or (time_phase in ("EARLY_BAN", "INTRADAY", "TAIL_CONFIRM") and lw_age >= LW_EXPIRE_TRADE_MINS)
        )
    )
    lw_warn_note = (
        f"｜⚠️老王已过{lw_age}分建议复验"
        if (has_lw and (not lw_expired) and lw_age is not None and time_phase in ("INTRADAY", "TAIL_CONFIRM") and lw_age >= LW_WARN_TRADE_MINS)
        else ""
    )

    if lw_expired:
        exp_txt = "跨日已过期" if lw_age >= 9999 else f"已超{lw_age}交易分过期"
        return f"⏳ 老王{exp_txt}·待复验", f"老王明暗盘{exp_txt}，严禁拿旧资金下单，点去老王复验后再定", True, 0

    mp = float(lw_mp_wan or 0.0) if has_lw else 0.0
    ap = float(lw_ap_wan or 0.0) if has_lw else 0.0
    tot = mp + ap

    r_scale = max(min(float(vol_ratio or 1.0), 1.0), 0.25)
    min_res_wan = max(100.0, 250.0 * r_scale)
    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0

    pct_gate = 0.8 if pool_type in ("SLOW_BULL", "T_SWING") else 1.2
    wan_gate = min_res_wan * (0.65 if pool_type in ("SLOW_BULL", "T_SWING") else 1.0)

    if has_amt:
        lw_res = has_lw and (mp > 0 and ap > 0) and (tot >= wan_gate) and (tot_pct >= pct_gate)
        lw_xi = has_lw and (ap > 0 and mp <= 0) and (ap >= wan_gate) and (ap >= abs(mp) * (0.55 if pool_type in ("SLOW_BULL", "T_SWING") else 0.65)) and (ap_pct >= pct_gate)
        lw_weak_noise = has_lw and (ap > 0) and (not lw_res) and (not lw_xi)
    else:
        lw_res = has_lw and (mp > 0 and ap > 0) and (tot >= wan_gate)
        lw_xi = has_lw and (ap > 0 and mp <= 0) and (ap >= wan_gate) and (ap >= abs(mp) * 0.60)
        lw_weak_noise = has_lw and (ap > 0) and (not lw_res) and (not lw_xi)
    lw_trap = has_lw and (mp > 0 and ap < 0)

    def _reject(title_auto, title_manual, reason):
        if keep_protected:
            return f"{keep_pfx}·{title_manual}", f"持仓/自选不自动踢｜{reason}", True, 0
        return f"❌ 踢出·{title_auto}", reason, False, 0

    valid_pools = ("DRAGON", "KW_RES", "KW_START", "KW_SEED", "SLOW_BULL", "T_SWING")
    if pool_type not in valid_pools:
        tip = blocked_reason if blocked_reason else "未通过V11.2四核独立入池门槛"
        if keep_protected:
            if lw_res or lw_xi:
                lw_txt = "老王真明暗双入" if lw_res else "老王真明砸暗吸"
                return f"{keep_pfx}·暗盘观察", f"持仓/自选不自动踢｜未触发新买点但{lw_txt}，按四色区间盯盘{lw_warn_note}", True, 0
            if lw_trap:
                return f"{keep_pfx}·防诱多", "持仓/自选不自动踢｜未过买点且老王明拉暗砸，防回落", True, 0
            return f"{keep_pfx}·区间体检", f"持仓/自选不自动踢｜{tip}", True, 0
        return "❌ 踢出·未过验证", f"{tip}，不进入实操池", False, 0

    mb_obj = market_breadth or {}
    breadth_freeze = bool(mb_obj.get("is_freeze", False))
    breadth_diverge = bool(mb_obj.get("is_diverge", False))
    breadth_note = (
        f"｜🥶主板冰点(涨{mb_obj.get('up_ratio', 0):.0f}%·跌停{mb_obj.get('dt_cnt', 0)}家)轻仓博修复" if breadth_freeze
        else (f"｜🌀分化轮动市(涨{mb_obj.get('up_ratio', 0):.0f}%)严控轻仓防电风扇" if breadth_diverge else "")
    )
    if pool_type == "DRAGON" and is_quasi_dragon and time_phase == "AFTER_HOURS":
        return _reject("准龙未封失效", "未封板失效", "收盘未能封死涨停，盘中准龙信号自动失效")

    tag = hit_word or ENGINE_CN.get(pool_type, pool_type)

    if time_phase == "EARLY_BAN":
        if not has_lw:
            return f"🔍 早盘异动·{tag}(待验/10点定)", "9:30-10:00全天候选出票｜可先点老王验资或等10点确认", True, 0
        if lw_trap:
            return _reject("早盘诱多", "早盘防诱多", "早盘冲高但老王明拉暗砸，严防高开套人")
        if (lw_res or lw_xi) and (vwap_hold or pool_type == "T_SWING"):
            mode = "明暗共振" if lw_res else "真暗吸"
            return f"🔍 早盘真资·{tag}(限5%试)", f"早盘[{tag}] + 老王{mode}｜最多极轻试5%，10点确认再加", True, 5
        if not vwap_hold:
            return _reject("早盘破均", "早盘破均价", "早盘已跌破分时均价，暂不试错")
        return f"🔍 早盘观察·{tag}(10点定)", "早盘资金暂未达双卡门槛，先盯盘等10点后再定", True, 0

    if not has_lw:
        return f"⏳ 待老王验资·{tag}", f"{ENGINE_CN.get(pool_type, '')}技术分{focus_score}过线·点去老王终审验资", True, 0

    final_score = calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan, pool_type=pool_type) if focus_score is not None else None
    min_tot_req = POOL_MIN_TOTAL_SCORE.get(pool_type, 60)
    score_tag = f"｜总分{final_score}/线{min_tot_req}" if final_score is not None else ""
    loss_warn = "｜[亏股禁精选]" if is_loss else ""

    def _check_score_gate():
        if final_score is not None and final_score < min_tot_req:
            return _reject("分低淘汰", "综合分未达标", f"{ENGINE_CN.get(pool_type, '')}总分{final_score}低于留池门槛({min_tot_req}分)，淘汰")
        return None

    def _cap_pos(p):
        p_out = p
        if time_phase == "INTRADAY":
            p_out = max(5, int((p_out * 0.5) // 5) * 5)
        if breadth_diverge:
            p_out = max(5, int((p_out * 0.65) // 5) * 5)
        elif breadth_freeze:
            p_out = max(5, int((p_out * 0.70) // 5) * 5)
        return p_out

    # 1. 低位龙头（DRAGON）
    if pool_type == "DRAGON":
        if is_quasi_dragon and (not vwap_hold):
            return _reject("准龙破均", "冲板破均价", "盘中跌破分时均价，冲板失败立刻放弃")
        if breadth_freeze:
            if lw_res and (hit_cnt >= 3 or lights >= 6):
                gate = _check_score_gate()
                if gate is not None:
                    return gate
                p = 5 if (is_quasi_dragon or time_phase == "INTRADAY") else 10
                return f"🚀 冰点逆势龙·轻试({p}%)", f"冰点活口！{hit_cnt}图强龙({lights}灯) + 老王双入(占{tot_pct:.1f}%){score_tag}｜次日冲+3.5%先锁利{loss_warn}{lw_warn_note}", True, p
            return _reject("冰点弱龙淘汰", "冰点慎做弱龙", "主板冰点只认「3图/6灯+老王明暗双入」逆势真龙，防诱多核按")
        if lw_res or (lw_xi and not is_quasi_dragon):
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗双入" if lw_res else "真暗盘承接"
            p = _cap_pos(10 if is_quasi_dragon else min(max(pos_pct, 10), 15))
            if is_quasi_dragon:
                return f"🚀 准龙冲锋·轻试({p}%)", f"{hit_cnt}图准龙({lights}灯) + 老王{mode}(占{tot_pct:.1f}%){score_tag}｜破均立刻弃{loss_warn}{lw_warn_note}", True, p
            if time_phase in ("INTRADAY", "TAIL_CONFIRM"):
                return f"🚀 低位龙头·可排板({p}%)", f"{hit_cnt}图强龙({lights}灯) + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜可排/回封跟{loss_warn}{breadth_note}{lw_warn_note}", True, p
            return f"🚀 低位龙头·明日接力({p}%)", f"已封低位强板({lights}灯) + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜平~+3%跟，次日冲+3.5%~+6.5%落袋{loss_warn}{breadth_note}", True, p
        if lw_trap:
            return _reject("诱多烂板", "龙头防炸", "拉板但老王明拉暗砸，严防次日核按")
        if lw_weak_noise or lw_xi:
            return _reject("龙资偏弱", "龙头合资不足", f"资金未过龙头严选门槛(明{mp:+.0f}/暗{ap:+.0f}万)")
        return _reject("龙资净出", "龙头分歧", "拉板但老王双线净出，淘汰")

    # 2. T+1 强势回踩反包（T_SWING）
    if pool_type == "T_SWING":
        if lw_trap:
            return _reject("反包诱多", "反包防派发", "回踩拉升但老王明拉暗砸，防次日低开闷杀")
        if (not lw_res) and (not lw_xi) and has_amt and tot < 0 and abs(tot_pct) >= 1.2:
            return _reject("反包资金出逃", "反包资金出逃", f"老王净流出({tot_pct:.1f}%)，主力未护盘严禁接飞刀")
        gate = _check_score_gate()
        if gate is not None:
            return gate
        mode = "明暗双入" if lw_res else ("真暗盘托底" if lw_xi else "缩量锁仓平稳")
        p = _cap_pos(15)
        return f"🔄 T+1反包可买({p}%)", f"强阳基因+缩量回踩5/10线 + 老王{mode}{score_tag}｜尾盘绿区低吸·次日冲高+3.2%~+5.8%走{breadth_note}{lw_warn_note}", True, p

    # 3. 圆弧大底（KW_SEED · 3~5日左侧潜伏）
    if pool_type == "KW_SEED":
        if lw_xi or lw_res:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗双入" if lw_res else "真明砸暗吸"
            p = _cap_pos(10)
            pfx = "🟡 3-5日潜伏"
            return f"{pfx}·{tag}({p}%)", f"{hit_cnt}图[{tag}] + 老王{mode}(暗占{ap_pct:.1f}%){score_tag}，绿区轻仓拿3~5日等启动{loss_warn}{breadth_note}{lw_warn_note}", True, p
        if lw_trap:
            return _reject("假底诱多", "底防诱多", "老王明拉暗砸，防二次探底")
        if lw_weak_noise:
            return _reject("假暗吸/量小", "底资不足", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万)")
        return _reject("底无真资", "底待资金", "老王双线净出无吸筹，严防接飞刀")

    # 4. 稳健慢牛（SLOW_BULL · 3~5日波段）
    if pool_type == "SLOW_BULL":
        if lw_trap:
            return _reject("慢拉暗出", "慢牛防派发", "走势看似慢牛但老王明拉暗砸，谨防温水煮青蛙")
        if lw_res or lw_xi:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗双入" if lw_res else "温和暗盘护盘"
            p = _cap_pos(min(max(pos_pct, 15), 20))
            return f"📈 {tag}·波段吸({p}%)", f"低回撤慢牛 + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜贴5/10线吸拿3~5日波段{breadth_note}{lw_warn_note}", True, p
        if lw_weak_noise:
            return _reject("慢牛资弱", "慢牛量弱", f"温和流入占比不足0.8%(明{mp:+.0f}/暗{ap:+.0f}万)")
        return _reject("慢牛净出", "慢牛背离", "老王双线净出，淘汰")

    # 5. 关键词共振（KW_START / KW_RES）：盘中/尾盘必守均价
    if time_phase in ("INTRADAY", "TAIL_CONFIRM") and (not vwap_hold):
        return _reject("破分时均价", "跌破分时均价", "盘中/尾盘已跌破分时均价，严禁买进防回落")

    if pool_type == "KW_START":
        if lw_res or lw_xi:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗共振" if lw_res else "真明砸暗吸"
            p = _cap_pos(15 if hit_cnt >= 3 else 10)
            if time_phase == "INTRADAY":
                return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}] + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜限半仓防回落{loss_warn}{breadth_note}{lw_warn_note}", True, p
            return f"✅ 实操可买·{tag}({p}%)", f"{hit_cnt}图[{tag}](免六灯) + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}，破坑底必撤{loss_warn}{breadth_note}", True, p
        if lw_trap:
            return _reject("底部诱多", "底启诱多", "底部拉阳但老王明拉暗砸，防一日游假启")
        if lw_weak_noise:
            return _reject("假暗吸/量弱", "底启资弱", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万)")
        return _reject("假启无资", "底启无资", "老王双线净出无真金点火，淘汰")

    # KW_RES 右侧关键词共振（T+1 第一主力）
    if lw_res:
        gate = _check_score_gate()
        if gate is not None:
            return gate
        p = _cap_pos(min(max(pos_pct, 15), 25))
        if time_phase == "INTRADAY":
            return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王明暗双入(占{tot_pct:.1f}%){score_tag}｜限半仓{loss_warn}{breadth_note}{lw_warn_note}", True, p
        return f"🔥 满血共振·{tag}({p}%)", f"[T+1第一主力] {hit_cnt}图[{tag}]({lights}灯) + 老王明暗双入(占{tot_pct:.1f}%){score_tag}{loss_warn}{breadth_note}", True, p
    if lw_xi:
        gate = _check_score_gate()
        if gate is not None:
            return gate
        p = _cap_pos(min(max(pos_pct, 10), 20))
        if time_phase == "INTRADAY":
            return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王真暗吸(占{ap_pct:.1f}%){score_tag}｜限半仓{loss_warn}{breadth_note}{lw_warn_note}", True, p
        return f"✅ 暗吸共振·{tag}({p}%)", f"[T+1第一主力] {hit_cnt}图[{tag}]({lights}灯) + 老王真明砸暗吸(占{ap_pct:.1f}%){score_tag}{loss_warn}{breadth_note}", True, p
    if lw_trap:
        return _reject("高位诱多", "防诱多", "形态好看但老王明拉暗砸，严防追高被套")
    if lw_weak_noise:
        return _reject("假暗吸/量弱", "资金偏弱", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万)")
    return _reject("资金背离", "资金背离", "技术达标但老王双线净出，淘汰")


