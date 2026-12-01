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

# V10.7 极简五赛道双阶分数闸门（严格先打分过线才能入池；持仓与手动自选永远 0 分豁免）
POOL_MIN_TECH_SCORE = {
    "RIGHT": 38,
    "TREND_BULL": 40,
    "T_SWING": 38,
    "BOTTOM_START": 34,
    "BOTTOM_SEED": 32,
}
POOL_MIN_TOTAL_SCORE = {
    "RIGHT": 60,
    "TREND_BULL": 60,
    "T_SWING": 58,
    "BOTTOM_START": 54,
    "BOTTOM_SEED": 48,
}
FEATURED_MIN_SCORE = 65
LW_WARN_TRADE_MINS = 60
LW_EXPIRE_TRADE_MINS = 90
TECH_WARN_TRADE_MINS = 45
SCAN_WARN_TRADE_MINS = 60
BREADTH_FREEZE_UP_RATIO = 28.0
BREADTH_FREEZE_DT_CNT = 15
BREADTH_DIVERGE_UP_RATIO = 45.0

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
    print(f"V10.7 精准市值对标指数就绪：{ok_cnt}/3（days={days}）", flush=True)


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


# ==================== 通达信函数 1:1 数学算子 ====================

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


def calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=360, bins=160):
    """360日严格因果三角衰减筹码分布：输出获利比(winners)、集中度(scr)、头顶主峰(peak_up)与脚下底峰承接率(bot_support)"""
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
            up_m = grid > ci * 1.012
            if np.any(up_m) and (np.sum(chips[up_m]) / tot >= 0.08):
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


# ==================== V10.7 瘦身提纯引擎（安全垫算子 + 初段慢牛 + 黄金做T + 破底翻 + 圆弧底） ====================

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

    # --- 大盘环境 + 精准市值基准 + 滞后Beta + 下行Beta(正凸性安全垫) ---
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

    # V10.7 下行 Beta（仅统计宽基下跌日跟跌比例，滞后1日零未来函数；越低说明大盘跌它越抗跌）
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

    # V10.7 安全垫核心指标：250日价格分位 + 4均线粘合度 + 10日振幅(做T核心)
    h250 = pd.Series(H, dtype=float).rolling(250, min_periods=60).max().to_numpy()
    l250 = pd.Series(L, dtype=float).rolling(250, min_periods=60).min().to_numpy()
    pos_250 = np.clip(np.nan_to_num((C - l250) / np.maximum(h250 - l250, 0.001) * 100.0, nan=50.0), 0.0, 100.0)

    ma_hi4 = np.maximum(np.maximum(ma5, ma10), np.maximum(ma20, ma60))
    ma_lo4 = np.minimum(np.minimum(ma5, ma10), np.minimum(ma20, ma60))
    ma_glue = np.nan_to_num((ma_hi4 - ma_lo4) / np.maximum(np.nan_to_num(ma60, nan=0.001), 0.001) * 100.0, nan=20.0)

    day_amp = (H - L) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    avg_amp10 = np.nan_to_num(ma(day_amp, 10), nan=0.0)
    t_days10 = count_cond(day_amp >= 2.8, 10)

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

    # VCP 波动率压缩与有符号走势效率 ER(10)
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
        ref_c1 * 1.015,
    )
    t_soft = min_above(
        [ref(bbi, 1), ref(ma20, 1), ref(ma60, 1), ref_h20, ref(cost20, 1), ref(cost60, 1)],
        ref_c1 + np.maximum(atr_y * 0.6, ref_c1 * 0.025),
    )
    t_real_res = np.minimum(t_hard, t_soft)
    today_res = np.where(
        t_real_res < 900000.0,
        t_real_res,
        np.maximum(2.0 * ref((H + L + C) / 3.0, 1) - ref(L, 1), ref_c1 + atr_y),
    )

    m_hard = min_above([m120, m250, h60, h120, chip_up, gap_res], C * 1.015)
    m_soft = min_above([bbi, ma20, ma60, h20, cost20, cost60], C + np.maximum(atr14 * 0.6, C * 0.025))
    m_real_res = np.minimum(m_hard, m_soft)
    tom_res = np.where(m_real_res < 900000.0, m_real_res, np.maximum(2.0 * (H + L + C) / 3.0 - L, C + atr14))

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

    # ================= 全套风控排雷防线 =================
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
    stop_dist = np.maximum((C - tom_def) / np.maximum(C, 0.001) * 100.0, np.minimum(np.maximum(vol_rate * 1.35, 3.2), 5.5))
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)

    # ================= 图 1：主图（右侧突攻推吸 + 威科夫破底翻 + 圆弧大底） =================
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
        & (winner >= 45.0) & (winner <= 95.0) & (gain60 < 45.0) & (H < up_rail * 1.02) & (rr >= 0.9)
    )
    gong_raw = (
        base_clean & liq15 & l1 & l2 & l4 & (l5 | l6) & (~vol_hot)
        & (C >= cost20) & (~big_press) & (C > ref_c1) & (C > O) & (upper_shd < 0.35)
        & (pct >= 2.8) & (pct <= 8.2) & not_lag & (vr5 >= 1.10) & (early_arr | (vr5 <= gong_vr_max))
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 95.0) & (H < up_rail * 1.02)
        & (gain60 < 65.0) & (dev5 <= gong_dev_max) & (rr >= 0.85) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & l1 & l2 & l4 & (~vol_hot)
        & (ma10 >= ma20) & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4)
        & (pct >= 0.6) & (pct <= 3.5) & (upper_shd < 0.32) & (L >= ref_c1 * 0.985)
        & (vr5 >= 0.85) & (early_arr | (vr5 <= 2.2)) & (turn < 13.0) & (winner <= 94.0)
        & (H < up_rail * 1.01) & (dev5 <= 1.25) & (gain60 < 55.0) & (rr >= 0.9)
        & (~tu_raw) & (~gong_raw)
    )
    xi_raw = (
        xi_clean & xi_vol_ready & liq08 & l1 & l2 & (~vol_hot) & (~big_press) & strong_gene
        & (est_vol < ref(V, 1) * 0.85) & (turn < 15.0) & (winner <= 90.0) & (gain60 < 65.0)
        & ((L <= ma5 * 1.02) | (L <= dn_rail * 1.01)) & ((C >= O) | (hold_rate >= 0.48))
        & (pct >= -3.5) & (pct <= 2.5) & (rr >= 0.75) & (~tu_raw) & (~gong_raw) & (~tui_raw)
    )

    # V10.7 威科夫破底翻（砸破前20日箱底诱空，5日内放量拉回箱体上方且站均价）
    llv20_prev = ref(l20, 1)
    broke_box_5d = count_cond((~np.isnan(llv20_prev)) & (L < llv20_prev * 0.996), 5) >= 1
    wyckoff_spring = (
        normal_mb & (~auction_arr) & (~touch_fail) & (~big_press) & broke_box_5d
        & (~np.isnan(llv20_prev)) & (C >= llv20_prev * 1.003) & (C > O) & vwap_hold
        & (pct >= 1.5) & (vr5 >= 1.10) & (upper_shd < 0.32)
        & (gain60 < 35.0) & (pos_250 <= 48.0) & liq06
    )

    tsi = 100.0 * ema(ema(dc, 6), 6) / np.maximum(ema(ema(np.abs(dc), 6), 6), 1e-4)
    tsi_rev = (llv(tsi, 2) == llv(tsi, 7)) & (count_cond(tsi < 0.0, 2) >= 1) & cross(tsi, ma(tsi, 2))
    ctrl_core = ema(ema(C, 9), 9)
    ctrl = (ctrl_core - ref(ctrl_core, 1)) / np.maximum(np.nan_to_num(ref(ctrl_core, 1), nan=0.001), 0.001) * 1000.0
    ctrl_ma = ema(np.nan_to_num(ctrl, nan=0.0), 5)

    # 融合圆弧底单峰（250日低位 + 4均线粘合 + 底峰厚）
    round_bot_ok = (pos_250 <= 35.0) & (ma_glue <= 7.5) & (bot_support >= 45.0) & (gain60 < 22.0) & (er10 > -0.25)
    m_di = tdx_filter(
        normal_mb & (~auction_arr)
        & (
            ((winner <= 25.0) & (llv(L, 5) <= l20 * 1.03))
            | ((L <= dn_rail) & (winner <= 30.0))
            | round_bot_ok
        )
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

    # ================= 图 2：真量资庄控 V10.7 =================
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

    # ================= 图 4：蓄势抗跌雷达 + 两大连续状态赛道（初段安全慢牛 & 黄金做T） =================
    rs_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(rs_peer, 15) >= 5.0) & (rs_peer < hhv(rs_peer, 15) * 0.65)
    rs_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(rs_peer, 40) >= 8.0) & (rs_peer < hhv(rs_peer, 40) * 0.55) & (rs_peer < ref(rs_peer, 1))
    rs_top_div = normal_mb & (~zt) & (~touch_fail) & (rs_top_div15 | rs_top_div40) & (alpha_id <= -1.2) & ((C < vwap) | (C < O))
    rs_luo_raw = high_win_dump | rs_top_div
    rs_weak = normal_mb & (~zt) & (ref(rs_peer, 1) > 0.0) & cross(np.zeros(n), rs_peer) & (alpha_id <= -1.5)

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
    tu_pass = tu_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)

    gong_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l2 & (~vol_hot) & (~big_press)
        & (peer_ratio >= hhv(peer_ratio, 20) * 0.995)
        & (alpha_id >= 1.8) & (rs_peer5 >= 2.5) & (er10 >= 0.35)
        & (C > O) & vwap_hold & (pct >= 2.8) & (pct <= 8.2) & (upper_shd < 0.35)
        & (vr5 >= 1.10) & (turn < 18.0) & (winner <= 95.0) & (H < up_rail * 1.02) & (~tu_pass)
    )
    gong_pass = gong_draft & liq15 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)

    tui_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l1 & l2 & (~vol_hot)
        & (rs_peer > 0.0) & (count_cond(rs_peer > ref(rs_peer, 1), 3) == 3)
        & (rs_peer5 >= 2.0) & (er10 >= 0.45) & (alpha_id >= 0.3)
        & (C >= O) & vwap_hold & (pct >= 0.5) & (pct <= 3.5) & (upper_shd < 0.35)
        & (turn < 13.0) & (winner <= 94.0) & (H < up_rail * 1.01) & (~tu_pass) & (~gong_pass)
    )
    tui_pass = tui_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)

    anti_fall = (
        ((peer_pct <= 0.2) & (alpha_id >= 0.8))
        | ((down_res15 >= 0.4) & (rs_peer > 0.0) & (est_vol < ref(V, 1) * 0.85))
    )
    xi_draft = (
        radar_clean & xi_vol_ready & (~touch_sell) & l2 & (~vol_hot) & (~big_press) & (rs_peer5 >= 1.5) & anti_fall
        & (er10 >= 0.20) & (turn < 15.0) & (winner <= 90.0) & ((C >= O) | (hold_rate >= 0.52))
        & (pct >= -3.0) & (pct <= 2.8) & (~tu_pass) & (~gong_pass) & (~tui_pass)
    )
    xi_pass = xi_draft & liq08 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.75)

    rs_tu = tdx_filter(tu_pass, 5)
    rs_gong = tdx_filter(gong_pass, 3) & (~rs_tu)
    rs_tui = tdx_filter(tui_pass, 4) & (~(rs_tu | rs_gong))
    rs_xi = tdx_filter(xi_pass, 3) & (~(rs_tu | rs_gong | rs_tui))
    rs_right = rs_tu | rs_gong | rs_tui | rs_xi

    # V10.7 连续状态赛道 A：初段安全慢牛（无关键字依赖，贴5线+贴60日主力成本+低位+低防下行Beta）
    trend_bull_ok = (
        radar_clean & (~touch_sell) & (~reduce) & (~zt) & (~big_press) & (~low_price_mine)
        & (~mkt_freeze) & (~sys_crash) & (~vol_hot) & liq08
        & l1 & l2 & (count_cond(C >= bbi, 5) == 5)
        & (ma5 >= ma10) & (ma10 >= ma20) & (ma5 >= ref(ma5, 1))
        & (dev5 >= -0.35) & (dev5 <= 0.90) & (pct >= -1.8) & (pct <= 3.8)
        & (gain60 < 28.0) & (cost_ratio >= 0.96) & (cost_ratio <= 1.09)
        & (er10 >= 0.35) & (rs_peer > 0.0) & (rs_peer5 >= 1.2)
        & (down_res15 >= 0.15) & (down_beta20 <= 0.85)
        & (scr <= 24.0) & (bot_support >= 38.0)
        & (turn >= 1.2) & (turn <= 10.5) & (zj_flow > 0.0)
        & ((lights >= 5) | ((lights >= 4) & vol_shrink))
        & (rr >= 1.05)
    )

    # V10.7 连续状态赛道 B：黄金做 T 网格票（高流动性 + 天天有振幅 + 清晰箱体不阴跌 + 厚安全垫）
    t_swing_ok = (
        radar_clean & (~touch_sell) & (~zt) & (~big_press) & (~low_price_mine)
        & (~mkt_freeze) & (~sys_crash) & (~vol_hot) & liq15
        & (avg_amp10 >= 3.2) & (avg_amp10 <= 7.8) & (t_days10 >= 6)
        & (box_amp20 <= 20.0) & (gain60 < 32.0)
        & (l1 | (pos_250 <= 45.0)) & (C >= bbi * 0.97)
        & (er10 >= -0.15) & (er10 <= 0.45)
        & (down_beta20 <= 0.95) & (bot_support >= 35.0)
        & (turn >= 2.2) & (turn <= 11.0)
        & (pct >= -2.5) & (pct <= 3.0) & (upper_shd < 0.45)
        & (zj_flow > -5.0)
    )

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
        "normal_mb": normal_mb, "zt": zt, "zt_price": zt_price,
        "touch_fail": touch_fail, "pct": pct, "open_pct": open_pct,
        "ratio": ratio, "est_vol": est_vol, "est_amt": est_amt,
        "liq15": liq15, "liq10": liq10, "liq08": liq08, "liq06": liq06,
        "low_price_mine": low_price_mine, "mkt_freeze": mkt_freeze, "mkt_diverge": mkt_diverge,
        "peer_valid": peer_valid, "peer_pct": peer_pct, "alpha_id": alpha_id, "alpha_day": alpha_day,
        "rs_pan": rs_pan, "rs_peer": rs_peer, "down_res15": down_res15, "beta20": beta20,
        "down_beta20": down_beta20, "pos_250": pos_250, "ma_glue": ma_glue, "cost_ratio": cost_ratio,
        "avg_amp10": avg_amp10, "t_days10": t_days10, "box_amp20": box_amp20, "l20": l20,
        "wyckoff_spring": wyckoff_spring, "round_bot_ok": round_bot_ok,
        "trend_bull_ok": trend_bull_ok, "t_swing_ok": t_swing_ok,
        "sys_crash": sys_crash, "vwap": vwap, "vwap_hold": vwap_hold, "hold_rate": hold_rate,
        "bbi": bbi, "ma5": ma5, "ma20": ma20, "ma60": ma60, "m120": m120, "m250": m250,
        "cost20": cost20, "cost60": cost60, "h20": h20, "h60": h60, "h120": h120,
        "ref_h10": ref_h10, "ref_h20": ref_h20, "up_rail": up_rail, "dn_rail": dn_rail,
        "winner": winner, "scr": scr, "chip_up": chip_up, "bot_support": bot_support, "gap_res": gap_res,
        "atr14": atr14, "atr_y": atr_y, "dev5": dev5, "upper_shd": upper_shd, "weak_bar": weak_bar,
        "gain60": gain60, "vr5": vr5, "real_turn": real_turn, "turn": turn,
        "vcr": vcr, "vcp_tight": vcp_tight, "vcp_dot": vcp_dot, "vcp_coil": vcp_coil,
        "vol_dry": vol_dry, "er10": er10, "box_coil": box_coil,
        "base_def": base_def, "today_def": today_def, "tom_def": tom_def, "today_def_final": today_def_final,
        "big_press": big_press, "today_res": today_res, "tom_res": tom_res, "m_real_res": m_real_res,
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
        "zj_blue": zj_blue, "zj_top_div": zj_top_div, "zj_high_dump": zj_high_dump,
        "rs_luo_raw": rs_luo_raw, "momentum_over": momentum_over, "alert_raw": alert_raw,
        "tu_draft": tu_draft, "gong_draft": gong_draft, "tui_draft": tui_draft, "xi_draft": xi_draft,
        "rs_tu": rs_tu, "rs_gong": rs_gong, "rs_tui": rs_tui, "rs_xi": rs_xi, "rs_right": rs_right,
        "zone_bottom": zone_bottom, "rs_di_qi": rs_di_qi, "rs_qi": rs_qi, "rs_qi_blocked": rs_qi_blocked,
        "rs_di": rs_di, "rs_che_raw": rs_che_raw,
        "r_po": r_po, "r_zha": r_zha, "r_lei": r_lei, "r_luo": r_luo, "r_yin": r_yin, "r_ya": r_ya, "r_che": r_che,
    }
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
    """V10.7 安全垫综合评级（正凸性：低位 + 贴成本 + 低防下行Beta + 厚底峰 + 盈利）"""
    if is_loss:
        return "亏损慎碰"
    pts = 0
    if float(s["pos_250"][i]) <= 38.0:
        pts += 2
    elif float(s["pos_250"][i]) <= 55.0:
        pts += 1
    if float(s["down_beta20"][i]) <= 0.78:
        pts += 2
    elif float(s["down_beta20"][i]) <= 0.95:
        pts += 1
    cr = float(s["cost_ratio"][i])
    if 0.95 <= cr <= 1.07:
        pts += 2
    elif cr <= 1.13:
        pts += 1
    if float(s["bot_support"][i]) >= 42.0:
        pts += 2
    elif float(s["bot_support"][i]) >= 30.0:
        pts += 1
    if is_low_val:
        pts += 1
    if pts >= 7:
        return "厚安全垫"
    if pts >= 4:
        return "中安全垫"
    return "偏薄防回撤"


def classify_bar_signal(
    s,
    i,
    pick_flags=(True, True, True, True),
    is_loss=False,
    is_low_val=False,
    market_breadth=None,
):
    """V10.7 极简五赛道路由（脉冲2日错峰 + 初段安全慢牛 + 黄金做T + 破底翻 + 圆弧大底 + 先打分过线入池）"""
    pick_3_active, pick_2_active, pick_3_di, pick_2_di = pick_flags
    need_active = pick_3_active or pick_2_active
    need_di = pick_3_di or pick_2_di
    ln = int(s["lights"][i])
    has_prev = i >= 1

    has_fatal_risk = bool(
        s["brk"][i] or s["nuke"][i] or s["touch_fail"][i] or s["mine_all"][i] or s["bleed"][i] or s["touch_sell"][i]
        or s["m_luo"][i] or s["m_che"][i] or s["zj_luo"][i] or s["zj_po"][i] or s["zj_che"][i] or s["zj_blue"][i]
        or s["rs_luo_raw"][i] or s["r_po"][i] or s["r_zha"][i] or s["r_lei"][i] or s["r_luo"][i] or s["r_yin"][i]
        or (s["rs_che_raw"][i] and not (s["m_xi"][i] or s["zj_xi"][i] or s["rs_xi"][i]))
    )

    not_zt_buyable = (not s["zt"][i]) and (s["pct"][i] < 8.8)
    stagger_ok = bool(s["vwap_hold"][i] and (s["dev5"][i] <= 1.85) and (s["upper_shd"][i] < 0.35))

    pool = None
    hit_cnt = 0
    hit_word = ""
    hit_charts = []
    lamp_exempt = False
    blocked_reason = ""

    if (not has_fatal_risk) and need_active and not_zt_buyable:
        # 1. 底部启动 / 威科夫破底翻（支持2日错峰共振，至少1图今天命中）
        if (
            s["zone_bottom"][i] and (not s["big_press"][i]) and (not s["sys_crash"][i])
            and (s["upper_shd"][i] < 0.35) and (s["net_flow"][i] >= 0.05) and (s["alpha_id"][i] >= 0.5)
        ):
            m_now = bool(s["m_qi"][i] or s["wyckoff_spring"][i])
            z_now = bool(s["zj_qi"][i])
            r_now = bool(s["rs_di_qi"][i])
            m_2d = m_now or (has_prev and stagger_ok and bool(s["m_qi"][i - 1] or s["wyckoff_spring"][i - 1]))
            z_2d = z_now or (has_prev and stagger_ok and bool(s["zj_qi"][i - 1]))
            r_2d = r_now or (has_prev and stagger_ok and bool(s["rs_di_qi"][i - 1]))
            today_any = m_now or z_now or r_now
            if today_any:
                q_cs = []
                if m_2d:
                    q_cs.append("破底翻" if s["wyckoff_spring"][i] else ("主图" if m_now else "主图(昨)"))
                if z_2d:
                    q_cs.append("资金" if z_now else "资金(昨)")
                if r_2d:
                    q_cs.append("底启雷达" if r_now else "底启雷达(昨)")
                q_cnt = len(q_cs)
                if (q_cnt == 3 and pick_3_active) or (q_cnt == 2 and pick_2_active):
                    hw = "破底翻" if s["wyckoff_spring"][i] else "底启"
                    pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "BOTTOM_START", q_cnt, hw, q_cs, True

        # 2. 右侧共振（突/攻/推/吸，含2日错峰容错，至少1图今天命中）
        if pool is None and (s["H"][i] < s["up_rail"][i] * 1.02):
            c1_map = {"突": s["m_tu"], "攻": s["m_gong"], "推": s["m_tui"], "吸": s["m_xi"]}
            c2_map = {"突": s["zj_tu"], "攻": s["zj_gong"], "推": s["zj_tui"], "吸": s["zj_xi"]}
            c4_map = {"突": s["rs_tu"], "攻": s["rs_gong"], "推": s["rs_tui"], "吸": s["rs_xi"]}
            matches = []
            for k in ACTIVE_KEYS:
                if k == "吸":
                    lamp_ok = (ln >= 5) or (ln >= 4 and bool(s["l1"][i] and s["l2"][i]) and bool(s["l3"][i] or s["vol_shrink"][i]))
                    if (not lamp_ok) or s["upper_shd"][i] >= 0.45:
                        continue
                else:
                    if ln < 5 or s["upper_shd"][i] >= 0.35 or s["net_flow"][i] < 0.05 or s["alpha_id"][i] < 0.0:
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
                same_day_cnt = int(b1_n) + int(b2_n) + int(b4_n)
                matches.append((len(cs), same_day_cnt, int(b4_n), k, cs))
            if matches:
                matches.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
                hc, _, _, hw, cs = matches[0]
                if (hc == 3 and pick_3_active) or (hc == 2 and pick_2_active):
                    pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "RIGHT", hc, hw, cs, False

        # 3. 连续状态赛道 A：初段安全慢牛（不要求脉冲关键字，禁亏损股）
        if pool is None and (not is_loss) and bool(s["trend_bull_ok"][i]):
            tb_cs = ["贴5线多头", "低防下行Beta"]
            if float(s["bot_support"][i]) >= 45.0 or is_low_val:
                tb_cs.append("厚底峰/低估")
            pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "TREND_BULL", len(tb_cs), "慢牛", tb_cs, False

        # 4. 连续状态赛道 B：黄金做 T 网格票（高流动性 + 天天有振幅 + 箱体不阴跌，禁亏损股）
        if pool is None and (not is_loss) and bool(s["t_swing_ok"][i]):
            ts_cs = [f"10日均振{s['avg_amp10'][i]:.1f}%", f"活T{int(s['t_days10'][i])}/10天"]
            if float(s["bot_support"][i]) >= 42.0 or float(s["down_beta20"][i]) <= 0.80:
                ts_cs.append("厚底峰护盘")
            pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "T_SWING", len(ts_cs), "做T", ts_cs, True

    # 5. 左侧大底 / 圆弧底单峰潜伏（250日低位 + 四均线粘合 + 底峰厚）
    if pool is None and need_di and (not s["zt"][i]):
        di_veto = bool(
            s["brk"][i] or s["nuke"][i] or s["touch_fail"][i] or s["mine_all"][i] or s["bleed"][i] or s["touch_sell"][i]
            or s["m_luo"][i] or s["zj_luo"][i] or s["zj_po"][i] or s["zj_blue"][i] or s["rs_luo_raw"][i]
            or (s["est_amt"][i] < 40000000.0) or (s["upper_shd"][i] >= 0.45)
        )
        if not di_veto:
            dcs = []
            if s["m_di"][i]:
                dcs.append("圆弧底" if s["round_bot_ok"][i] else "主图")
            if s["zj_di"][i]:
                dcs.append("资金")
            if s["rs_di"][i]:
                dcs.append("抗跌底")
            dcnt = len(dcs)
            if (dcnt == 3 and pick_3_di) or (dcnt == 2 and pick_2_di):
                hw = "圆弧底" if s["round_bot_ok"][i] else "底"
                pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "BOTTOM_SEED", dcnt, hw, dcs, True

    if pool is None:
        if s["zt"][i]:
            blocked_reason = "涨停板已精简退出本低风险体系"
        elif s["big_press"][i]:
            blocked_reason = "头顶紧贴半年/年线大顶死压"
        elif is_loss and (bool(s["trend_bull_ok"][i]) or bool(s["t_swing_ok"][i])):
            blocked_reason = "亏损股(PE<0)禁止进入慢牛/做T赛道"
        elif s["rs_qi_blocked"][i]:
            blocked_reason = f"非底部位置伪启已过滤(获利{s['winner'][i]:.0f}%/60日涨{s['gain60'][i]:.0f}%)"

    if pool == "BOTTOM_SEED":
        has_fatal_risk = False

    # V10.7 安全垫导向客观技术打分（满分 65 分：重奖低位、厚底峰、低防下行Beta、贴成本与盈利低估）
    tech_score = 0.0
    valid_pools = ("RIGHT", "TREND_BULL", "T_SWING", "BOTTOM_START", "BOTTOM_SEED")
    if pool in valid_pools:
        # 1) 筹码集中 + 脚下厚底峰（满分 15）
        scr_v = float(s["scr"][i])
        tech_score += 9.0 if scr_v <= 14.0 else (6.5 if scr_v <= 20.0 else (3.5 if scr_v <= 26.0 else 1.0))
        bs_v = float(s["bot_support"][i])
        tech_score += 6.0 if bs_v >= 50.0 else (4.0 if bs_v >= 38.0 else (2.0 if bs_v >= 26.0 else 0.0))

        # 2) 低位安全边际 + 贴近60日主力成本（满分 14）
        g60_v = float(s["gain60"][i])
        tech_score += 7.0 if g60_v < 15.0 else (5.0 if g60_v < 28.0 else (2.5 if g60_v < 42.0 else 0.5))
        p250_v = float(s["pos_250"][i])
        tech_score += 4.0 if p250_v <= 30.0 else (2.5 if p250_v <= 48.0 else (1.0 if p250_v <= 65.0 else 0.0))
        cr_v = float(s["cost_ratio"][i])
        tech_score += 3.0 if (0.96 <= cr_v <= 1.06) else (1.5 if (0.92 <= cr_v <= 1.12) else 0.0)

        # 3) 正凸性核心：下行 Beta + 15日下跌抗跌度（满分 11）
        db_v = float(s["down_beta20"][i])
        tech_score += 6.0 if db_v <= 0.60 else (4.5 if db_v <= 0.80 else (2.5 if db_v <= 0.95 else 0.0))
        tech_score += max(0.0, min(float(s["down_res15"][i]), 2.0)) * 2.5

        # 4) 赛道专属结构分（满分 12）
        er_v = float(s["er10"][i])
        vcp_pts = 6.0 if s["vcp_coil"][i] else (4.0 if s["vcr"][i] <= 0.78 else (2.0 if s["vcr"][i] <= 0.90 else 0.0))
        if pool == "T_SWING":
            amp_v = float(s["avg_amp10"][i])
            t_pts = 6.0 if (3.8 <= amp_v <= 6.8) else 4.0
            t_pts += 3.0 if int(s["t_days10"][i]) >= 7 else 1.5
            t_pts += 3.0 if float(s["box_amp20"][i]) <= 16.0 else 1.5
            tech_score += min(t_pts, 12.0)
        elif pool in ("BOTTOM_START", "BOTTOM_SEED"):
            glue_pts = 4.0 if float(s["ma_glue"][i]) <= 6.5 else (2.0 if float(s["ma_glue"][i]) <= 9.0 else 0.0)
            spr_pts = 4.0 if bool(s["wyckoff_spring"][i]) else 0.0
            tech_score += min(vcp_pts + glue_pts + spr_pts + (2.0 if er_v >= 0.0 else 0.0), 12.0)
        else:
            er_pts = 6.5 if er_v >= 0.48 else (4.5 if er_v >= 0.35 else (2.0 if er_v >= 0.18 else (-4.0 if er_v <= -0.25 else 0.0)))
            tech_score += min(max(vcp_pts + er_pts, 0.0), 12.0)

        # 5) 共振 + 独立超额 + 赔率（满分 13）
        tech_score += 5.0 if hit_cnt >= 3 else 3.0
        tech_score += max(0.0, min(float(s["alpha_id"][i]), 4.0)) * 0.75
        tech_score += min(max(float(s["rr"][i]), 0.0), 2.5) * 2.0

        # 6) 基本面硬底加减分
        if is_low_val:
            tech_score += 4.0
        if is_loss:
            tech_score -= 8.0

    focus_score = int(min(max(round(tech_score), 0), 65))
    safety_grade = calc_safety_grade(s, i, is_loss=is_loss, is_low_val=is_low_val)

    # 第一阶硬门槛：未过该赛道技术分门槛直接拦截，严防垃圾股进池
    pool_cn_map = {
        "RIGHT": "右侧共振",
        "TREND_BULL": "初段慢牛",
        "T_SWING": "黄金做T",
        "BOTTOM_START": "底部启动",
        "BOTTOM_SEED": "圆弧大底",
    }
    min_tech_req = POOL_MIN_TECH_SCORE.get(pool, 0) if pool else 0
    if pool in POOL_MIN_TECH_SCORE and focus_score < min_tech_req:
        loss_note = "(含亏损-8分)" if is_loss else ""
        blocked_reason = f"{pool_cn_map.get(pool, pool)}技术分{focus_score}{loss_note}低于入池门槛({min_tech_req}分)"
        pool = None
        hit_cnt = 0
        hit_word = ""
        hit_charts = []

    return {
        "pool": pool,
        "hit_cnt": hit_cnt,
        "hit_word": hit_word,
        "hit_charts": hit_charts,
        "lamp_exempt": lamp_exempt,
        "has_fatal_risk": has_fatal_risk,
        "blocked_reason": blocked_reason,
        "focus_score": focus_score,
        "safety_grade": safety_grade,
        "min_tech_score": POOL_MIN_TECH_SCORE.get(pool, 0) if pool else 0,
        "min_total_score": POOL_MIN_TOTAL_SCORE.get(pool, 0) if pool else 0,
    }


def analyze_stock_v98(
    q,
    idx_map,
    stock_to_hy,
    is_live_intraday,
    from_open,
    force_detail=False,
    pick_flags=None,
    market_breadth=None,
):
    if pick_flags is None:
        pick_flags = (
            env_flag("PICK_3_ACTIVE", True),
            env_flag("PICK_2_ACTIVE", True),
            env_flag("PICK_3_DI", True),
            env_flag("PICK_2_DI", True),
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
    cls = classify_bar_signal(
        s, i, pick_flags=pick_flags, is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth
    )
    pool = cls["pool"]
    if (pool is None) and (not force_detail):
        return None
    if pool is None:
        pool = "DIAG"

    hit_cnt = cls["hit_cnt"]
    hit_word = cls["hit_word"]
    hit_charts = cls["hit_charts"]
    lamp_exempt = cls["lamp_exempt"]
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

    mr_val = float(s["tom_res"][i])
    cu_val = float(s["chip_up"][i]) if not np.isnan(s["chip_up"][i]) else -1.0
    gp_val = float(s["gap_res"][i]) if not np.isnan(s["gap_res"][i]) else -1.0
    if s["m_real_res"][i] >= 900000.0:
        tom_res_name = "短压"
    elif gp_val > 0 and abs(mr_val - gp_val) < 0.003:
        tom_res_name = "跳空缺口"
    elif cu_val > 0 and abs(mr_val - cu_val) < 0.003:
        tom_res_name = "筹码主峰"
    elif abs(mr_val - s["ma60"][i]) < 0.003:
        tom_res_name = "60线"
    elif abs(mr_val - s["m120"][i]) < 0.003 or abs(mr_val - s["m250"][i]) < 0.003:
        tom_res_name = "半年年线"
    elif abs(mr_val - s["cost20"][i]) < 0.003 or abs(mr_val - s["cost60"][i]) < 0.003:
        tom_res_name = "套牢成本"
    elif abs(mr_val - s["h20"][i]) < 0.003 or abs(mr_val - s["h60"][i]) < 0.003 or abs(mr_val - s["h120"][i]) < 0.003:
        tom_res_name = "前高"
    else:
        tom_res_name = "均线"

    trend_ok = bool(
        s["normal_mb"][i] and s["l1"][i] and s["l2"][i] and s["liq10"][i] and (not s["low_price_mine"][i])
        and (not s["mkt_freeze"][i]) and (not s["brk"][i]) and (not s["nuke"][i])
        and (not s["bad_bomb"][i]) and (not s["mine_all"][i]) and (not s["bleed"][i])
    )
    eff_bo = bool(
        intraday_obs and trend_ok and s["peer_valid"][i] and (s["C"][i] > s["today_res"][i]) and s["vwap_hold"][i]
        and (s["vr5"][i] >= 1.20) and (s["turn"][i] < 18.0) and (s["upper_shd"][i] < 0.32) and (s["pct"][i] <= 7.8)
        and (not s["zt"][i]) and (not s["touch_fail"][i]) and (not s["big_press"][i]) and (not s["momentum_over"][i])
        and (s["alpha_id"][i] >= 1.0) and (s["er10"][i] >= 0.25)
    )
    near_res = bool(
        s["normal_mb"][i] and (not s["zt"][i]) and (not s["touch_fail"][i])
        and (s["today_res"][i] * 0.985 <= s["C"][i] <= s["today_res"][i] * 1.008)
        and s["vwap_hold"][i] and (not s["touch_sell"][i]) and (not eff_bo)
    )
    weak_reason = (
        "破BBI趋势坏" if not s["l2"][i] else (
            "破5线盘口弱" if s["C"][i] < s["ma5"][i] else (
                "压均价下抛压重" if not s["vwap_hold"][i] else (
                    "跑输同市值基准" if s["alpha_id"][i] < -1.2 else (
                        "向下阴跌/毛刺重" if s["er10"][i] < 0.15 else "缺独立超额资金推动"
                    )
                )
            )
        )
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
        9 if s["good_bomb"][i] else 10 if s["zt"][i] else 11 if s["touch_sell"][i] else
        12 if (near_res and not s["rs_qi"][i] and pool not in ("TREND_BULL", "T_SWING")) else
        13 if (s["rs_che_raw"][i] and not s["rs_xi"][i] and pool != "T_SWING") else
        14 if (s["alert_raw"][i] and not s["rs_tu"][i]) else 0
    )
    disc_code = (
        15 if ((s["low_price_mine"][i] and has_draft) or liq_short) else
        16 if (s["mkt_freeze"][i] and has_draft) else
        17 if (s["sys_crash"][i] and (has_draft or eff_bo)) else
        18 if (is_call_auction or (early_ban and (prev_plan or (ln >= 5 and s["vwap_hold"][i]) or pool in ("RIGHT", "TREND_BULL", "T_SWING", "BOTTOM_START")))) else
        19 if ((s["tu_draft"][i] and s["rr"][i] < 0.85) or (s["gong_draft"][i] and s["rr"][i] < 0.85) or (s["tui_draft"][i] and s["rr"][i] < 0.85) or (s["xi_draft"][i] and s["rr"][i] < 0.75)) else
        20 if (intraday_obs and (s["rs_tu"][i] or s["rs_gong"][i] or s["rs_tui"][i] or s["rs_qi"][i]) and not eff_bo) else 0
    )
    off_code = (
        36 if pool == "TREND_BULL" else
        37 if pool == "T_SWING" else
        21 if eff_bo else 33 if s["rs_tu"][i] else 22 if s["rs_gong"][i] else 23 if s["rs_tui"][i] else
        24 if (s["rs_xi"][i] and intraday_obs) else 25 if s["rs_xi"][i] else 34 if (s["rs_qi"][i] or pool == "BOTTOM_START") else 0
    )
    norm_code = (
        35 if (s["rs_di"][i] or pool == "BOTTOM_SEED") else 26 if not s["l2"][i] else 27 if not s["l1"][i] else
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

    env_k = (
        (0.7 if (s["rs_qi"][i] or pool == "BOTTOM_START") else 0.0) if (s["mkt_freeze"][i] or s["sys_crash"][i]) else (
            0.85 if (s["mkt_diverge"][i] and s["rs_peer"][i] > 0 and s["down_res15"][i] >= 0) else (
                0.65 if s["mkt_diverge"][i] else 1.0
            )
        )
    )
    if breadth_freeze:
        env_k *= 0.5
    elif breadth_diverge:
        env_k *= 0.85

    base_pos = (
        20.0 if (pool in ("TREND_BULL", "T_SWING") or s["rs_tu"][i] or s["rs_xi"][i]) else (
            25.0 if (s["rs_gong"][i] or eff_bo) else (
                15.0 if (s["rs_tui"][i] or pool == "BOTTOM_START" or s["rs_di_qi"][i]) else (
                    10.0 if (s["rs_di"][i] or pool == "BOTTOM_SEED") else 0.0
                )
            )
        )
    )
    rr_k = 1.1 if s["rr"][i] >= 2.0 else (0.75 if s["rr"][i] < 1.2 else 1.0)
    raw_pos = min(base_pos * env_k * rr_k, 1.5 / max(s["stop_dist"][i], 0.1) * 100.0) * (
        0.5 if status_code == 24 else (0.7 if status_code == 21 else 1.0)
    )
    min_floor_pos = 5 if breadth_freeze else 10
    pos_pct = int(min(max(int(raw_pos // 5) * 5, min_floor_pos if base_pos > 0 else 0), 25)) if base_pos > 0 else 0

    C_i, L_i, vwap_i = float(s["C"][i]), float(s["L"][i]), float(s["vwap"][i])
    l20_i = float(s["l20"][i]) if not np.isnan(s["l20"][i]) else L_i
    h20_i = float(s["h20"][i]) if not np.isnan(s["h20"][i]) else float(s["tom_res"][i])
    struct_sell = min(s["today_res"][i], s["up_rail"][i]) if s["up_rail"][i] > C_i * 1.015 else s["today_res"][i]

    if pool == "T_SWING":
        t_floor = max(l20_i, float(s["dn_rail"][i]) if not np.isnan(s["dn_rail"][i]) else l20_i)
        price_xi = min(C_i, max(t_floor, min(float(s["ma5"][i]), vwap_i)))
        price_bo = h20_i
        price_sell = min(float(s["zt_price"][i]), max(h20_i * 0.995, C_i * 1.032))
        price_stop = min(l20_i * 0.985, float(s["tom_def"][i]))
    else:
        price_xi = (
            (min(C_i, max(s["today_def"][i], min(s["ma5"][i], vwap_i))) if is_live_intraday else min(C_i, max(s["tom_def"][i], s["ma5"][i])))
            if (trend_ok or s["rs_right"][i] or pool in ("TREND_BULL", "BOTTOM_START", "BOTTOM_SEED")) else 0.0
        )
        price_bo = (s["today_res"][i] if is_live_intraday else s["tom_res"][i]) if (trend_ok or s["rs_right"][i] or pool in ("TREND_BULL", "BOTTOM_START")) else 0.0
        if s["zt"][i]:
            price_sell = s["zt_price"][i]
        elif C_i < vwap_i:
            price_sell = vwap_i
        elif C_i >= s["today_res"][i]:
            cand_hi = min(s["tom_res"][i], s["up_rail"][i]) if s["up_rail"][i] > C_i * 1.015 else s["tom_res"][i]
            price_sell = min(s["zt_price"][i], max(s["today_res"][i] + s["atr_y"][i] * 1.2, cand_hi))
        else:
            price_sell = min(s["zt_price"][i], struct_sell)

        is_bottom_track = pool in ("BOTTOM_START", "BOTTOM_SEED") or bool(s["rs_di_qi"][i])
        pit_low = float(np.min(s["L"][max(0, i - 4):i + 1])) if bool(s["wyckoff_spring"][i]) else L_i
        price_stop = pit_low if (is_bottom_track or status_code == 34) else (s["today_def_final"][i] if is_live_intraday else s["tom_def"][i])

    is_bottom_track = pool in ("BOTTOM_START", "BOTTOM_SEED") or bool(s["rs_di_qi"][i])

    # 图 1~4 大白话
    c1_risk = bool(
        (s["brk"][i] or s["nuke"][i] or s["touch_fail"][i] or s["mine_all"][i] or s["bleed"][i] or s["touch_sell"][i]
         or s["reduce"][i] or s["high_win_dump"][i] or s["m_luo"][i] or s["m_che"][i])
        and (not s["zt"][i]) and (not (s["m_right"][i] or s["m_qi"][i] or pool in ("TREND_BULL", "T_SWING")))
    )
    if pool == "TREND_BULL":
        c1_cmd = f"指令:【初段慢牛】无异动字但沿5线流畅慢涨({safety_grade})，贴5线低吸"
    elif pool == "T_SWING":
        c1_cmd = f"指令:【黄金做T】10日均振{s['avg_amp10'][i]:.1f}%箱体活跃({safety_grade})，下沿吸上沿T"
    elif s["zt"][i]:
        c1_cmd = "指令:【涨停】持仓格局守均价，空仓不追板"
    elif s["m_right"][i] and s["m_qi"][i]:
        c1_cmd = "指令:【共振】底部启动+右侧突破"
    elif s["wyckoff_spring"][i]:
        c1_cmd = "指令:【破底翻】砸破箱底诱空拉回(破坑底撤)"
    elif s["m_tu"][i]:
        c1_cmd = "指令:【突】低位平台首破"
    elif s["m_gong"][i]:
        c1_cmd = "指令:【攻】强势突破"
    elif s["m_tui"][i]:
        c1_cmd = "指令:【推】连阳推升"
    elif s["m_xi"][i]:
        c1_cmd = "指令:【吸】缩量回踩"
    elif s["m_qi"][i]:
        c1_cmd = "指令:【底启】底部启动(破今低撤)" if s["zone_bottom"][i] else "指令:【高位伪启】慎追"
    elif s["m_luo"][i]:
        c1_cmd = "指令:【落】高位派发/退潮止盈"
    elif s["m_che"][i]:
        c1_cmd = "指令:【撤】假启动触发止损"
    elif c1_risk and pool != "BOTTOM_SEED":
        c1_cmd = "指令:【避险/兑现】触发风控看雷达"
    elif s["round_bot_ok"][i]:
        c1_cmd = "指令:【圆弧底】250日低位四线粘合厚底峰(待老王暗吸)"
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
    bs_i = float(s["bot_support"][i])
    s_state = "底峰厚锁仓" if (s["scr"][i] <= 18 and bs_i >= 45) else ("筹码高度锁仓" if s["scr"][i] <= 15 else ("筹码较集中" if s["scr"][i] <= 24 else "筹码较分散"))
    c2_top = f"{z_state}{s_state}｜成本比{s['cost_ratio'][i]:.2f}"

    if not s["normal_mb"][i]:
        c2_bot = "非沪深主板或次新股,不适用本套资金模型"
    elif pool == "TREND_BULL":
        c2_bot = f"资金结论:【慢牛稳推】贴近60日成本+下行Beta仅{s['down_beta20'][i]:.2f}，老王确认后可贴5线低吸"
    elif pool == "T_SWING":
        c2_bot = f"资金结论:【活跃做T】成交活跃+日均振幅{s['avg_amp10'][i]:.1f}%，逢急跌下沿吸、急拉上沿抛"
    elif s["zt"][i]:
        c2_bot = "资金结论:涨停持仓守均价格局，空仓不盲追"
    elif s["zj_qi"][i] and s["zj_right"][i]:
        c2_bot = "资金结论:【共振】破冰点火+右侧穿峰强攻!主力主升"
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
    elif s["zj_top_div"][i] or s["zj_high_dump"][i]:
        c2_bot = "资金结论:获利盘松动/暗中出货,别追高防砸盘"
    elif s["zj_flow"][i] >= 0 and s["zj_flow"][i] >= s["zj_flow"][i - 1] and s["net_flow"][i] >= 0:
        c2_bot = "资金结论:主力持续净流入,资金面健康持股为主"
    elif s["zj_flow"][i] >= 0:
        c2_bot = "资金结论:流入减速或盘口分歧,切勿追高"
    elif s["zj_flow"][i] > s["zj_flow"][i - 1]:
        c2_bot = "资金结论:水下青柱暗吸试探,未翻红前先观望"
    else:
        c2_bot = "资金结论:蓝柱持续净流出,弱势抽血期管住手"

    l3_txt = "3量能亮" if s["l3"][i] else ("3量能缩" if s["vol_shrink"][i] else ("3量能热" if s["vol_hot"][i] else "3量能冷"))
    c3_top = (
        f"{'1大势亮' if s['l1'][i] else '1大势灭'} {'2多空亮' if s['l2'][i] else '2多空灭'} {l3_txt} "
        f"{'4承接亮' if s['l4'][i] else '4承接灭'} {'5动能亮' if s['l5'][i] else '5动能灭'} {'6拐点亮' if s['l6'][i] else '6拐点灭'}"
    )
    prev_ln = int(s["lights"][i - 1]) if i > 0 else 0
    if not s["normal_mb"][i]:
        c3_suffix = "非沪深主板/次新股不适用"
    elif lamp_exempt:
        c3_suffix = f"底部/做T赛道豁免六灯({ln}灯也认)，核心看安全垫与老王暗盘"
    elif ln == 6 and prev_ln < 6:
        c3_suffix = "首日六灯全亮转强!优先看共振/慢牛买点"
    elif ln == 6:
        c3_suffix = "持续六灯全亮多头强!贴线低吸勿追高"
    elif ln == 5:
        c3_suffix = "五灯达标偏强!配合共振或初段慢牛可做"
    elif ln == 4:
        c3_suffix = "四灯震荡分化!缩量低吸/慢牛可用"
    else:
        c3_suffix = "三灯及以下弱势区!仅底部潜伏看，右侧坚决管住手"
    c3_bot = f"{ln}亮{6 - ln}灭｜{c3_suffix}"

    val_tag = "[低估+4]" if is_low_val else ("[亏-8·禁精选]" if is_loss else "")
    s_jun, s_xi, s_tu = f"{vwap_i:.2f}", f"{price_xi:.2f}", f"{s['today_res'][i]:.2f}"
    s_pao, s_fang = f"{price_sell:.2f}", f"{price_stop:.2f}"
    s_mya, s_mfang, s_low = f"{s['tom_res'][i]:.2f}", f"{s['tom_def'][i]:.2f}", f"{L_i:.2f}"

    top_map = {
        0: "今天不买｜非主板/次新股,直接跳过",
        1: f"今天不买(破清)｜破防守{s_fang},立刻全清别扛",
        2: f"今天不买(快清)｜低开核按,不过{s_jun}全清",
        3: f"今天不买(快清)｜恶性炸板!立刻清,反抽不过{s_jun}走",
        4: f"今天不买(止盈)｜高开破均价{s_jun},立刻锁利走",
        5: f"今天不买(减清)｜假突破回落,破均{s_jun}先减/清",
        6: f"今天不买(有坑)｜砸盘/高换分歧!不过{s_jun}快走",
        7: f"今天不买(出货)｜3日爆量滞涨!持仓破{s_jun}先走",
        8: f"今天不买(阴跌)｜3连阴割肉!不过{s_jun}先撤",
        9: f"今天不追(卖半)｜良性炸板先卖半,剩半守{s_jun}",
        10: "涨停不追｜持仓封死格局,炸板破均价立刻走",
        11: f"今天不买(卖半)｜撞压{s_tu}回落先卖半,破{s_jun}清",
        12: f"今天不追｜顶压{s_tu},持仓破{s_jun}卖半",
        13: f"今天不买(撤退)｜{weak_reason},先减半破{s_fang}清",
        14: f"今天不买(落袋)｜高获利派发/顶背离预警,冲{s_pao}卖半破{s_jun}清",
        15: "今天不买｜股价<2.2或成交额不足,冷门放弃",
        16: "今天不买｜大盘缩量冰点期,空仓休息",
        17: f"今天慎买｜大盘/同盘基准急跌防补跌!持仓破{s_fang}清",
        18: f"集合竞价/早盘异动｜守均{s_jun}盯紧，10点定型再定｜防{s_fang}",
        19: f"今天不买｜离{tom_res_name}{s_mya}太近,赚少亏多不做",
        20: f"盘中参考｜守{s_jun}可试半仓｜尾盘确认｜破{s_fang}清",
        21: f"独立强破｜踩{s_tu}跟｜冲{s_pao}抛半(待老王验资)",
        22: f"独立主攻(ER{s['er10'][i]:+.2f})｜{safety_grade}{val_tag}｜抛{s_pao}",
        23: f"机构流畅推(ER{s['er10'][i]:+.2f})｜{safety_grade}{val_tag}｜防{s_fang}",
        24: f"抗跌缩量试半｜{s_xi}吸｜破{s_fang}清(待验资)",
        25: f"抗跌低吸(下行Beta{s['down_beta20'][i]:.2f})｜踩{s_xi}吸{val_tag}｜防{s_fang}",
        26: f"今天不买｜破BBI趋势坏,持仓反抽{s_pao}减/清",
        27: f"60线下观察｜若出【底/破底翻】看老王暗盘｜防{s_fang}",
        28: f"今天不买｜紧贴{tom_res_name}{s_mya},冲{s_pao}先卖半",
        29: f"今天不追｜触上轨/离5线远!冲{s_pao}卖半破{s_fang}清",
        30: f"VCP弹簧压紧(VCR{s['vcr'][i]:.2f})｜盯放量过{s_tu}跟｜破{s_fang}清",
        31: f"趋势健康·勿追｜踩{s_xi}吸或过{s_tu}跟｜破{s_fang}清",
        32: f"今天不买｜{weak_reason},持仓破{s_fang}清",
        33: f"VCP弹簧爆破(VCR{s['vcr'][i]:.2f})｜{safety_grade}{val_tag}｜抛{s_pao}",
        34: f"{'威科夫破底翻' if s['wyckoff_spring'][i] else '底部破冰首启'}({safety_grade})｜破坑底{s_fang}撤{val_tag}",
        35: f"{'250日圆弧大底' if s['round_bot_ok'][i] else '抗跌大底苗头'}({safety_grade}·四线粘合{s['ma_glue'][i]:.1f}%)｜防{s_low}",
        36: f"📈 初段安全慢牛({safety_grade}·下行Beta{s['down_beta20'][i]:.2f})｜贴5线{s_xi}吸｜防{s_fang}{val_tag}",
        37: f"🔄 黄金做T({safety_grade}·10日均振{s['avg_amp10'][i]:.1f}%)｜下沿{s_xi}吸 / 上沿{s_pao}高抛｜防{s_fang}",
    }
    bot_map = {
        0: "明日[不适用]:仅限沪深主板非ST满60日个股",
        1: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        2: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        3: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        4: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        5: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        6: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        7: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        8: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        9: f"明日[分歧待确认]:明平高开翻红看反包,低开破今均{s_jun}立刻清",
        10: f"明日[涨停防兑现]:空仓勿盲追!持仓破均价兑现,不破守{s_mfang}",
        11: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        12: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        13: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        14: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        15: "明日[待确认]:大盘冰点或太冷门,明天继续空仓观望",
        16: "明日[待确认]:大盘冰点或太冷门,明天继续空仓观望",
        17: f"明日[待确认]:基准大跌防补跌!明企稳过{s_mya}再看,破{s_mfang}走",
        18: f"盘中预案:9:35-10:00看承接!过{s_tu}放量跟,破{s_fang}立刻清",
        19: f"明日[待确认]:卡{tom_res_name}{s_mya},明放量过再买,破{s_mfang}清",
        20: f"盘中预案:14:30守均{s_jun}确认加仓｜破{s_fang}清",
        21: f"明日[领涨延续]:平~+2%跟｜高开>3.5%不追｜破{s_mfang}弃",
        22: f"明日[主攻延续]:平~+2%跟｜高开>3.5%不追｜破{s_mfang}弃",
        23: f"明日[流畅慢牛]:平开沿5线跟｜急拉>4%不追｜破{s_mfang}弃",
        24: f"明日[抗跌低吸]:不破今低+强于基准低吸｜破{s_mfang}放弃",
        25: f"明日[抗跌低吸]:不破今低+强于基准低吸｜破{s_mfang}放弃",
        26: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        27: f"明日[待确认]:60线{s['ma60'][i]:.2f}下方，无【圆弧底/破底翻】+真暗吸不买",
        28: f"明日[待确认]:卡{tom_res_name}{s_mya},明放量过再买,破{s_mfang}清",
        29: f"明日[分歧震荡]:不追高!持仓冲{s_pao}分批卖,空仓等踩5线",
        30: f"明日[VCP变盘]:弹簧压紧地量枯竭!放量破{s_mya}直接跟,破{s_mfang}弃",
        31: f"明日[待确认]:放量站稳{tom_res_name}{s_mya}可跟,持仓破{s_mfang}清",
        32: f"明日[待确认]:多看少动!明过{s_mya}转强,破{s_mfang}清",
        33: f"明日[VCP爆破延续]:平~+2%跟｜高开>3.5%不追｜破{s_mfang}弃",
        34: f"明日[底部启动验证]:不破坑底{s_fang}且跑赢基准轻试｜破必撤",
        35: "明日[贴地潜伏]:老王真暗吸留池埋伏，等放量出【底启/破底翻】加仓",
        36: f"明日[慢牛贴线]:沿5日线{s_xi}分批低吸，急拉>3.5%不追，破{s_fang}认错",
        37: f"明日[滚T节奏]:急跌靠{s_xi}接回，急拉近{s_pao}高抛，底仓破{s_fang}止损",
    }

    c4_top_txt = top_map.get(status_code, "")
    if blocked_reason and not is_call_auction:
        c4_top_txt = f"[{blocked_reason}] {c4_top_txt}"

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

        zf = float(s["zj_flow"][k])
        zf_p = float(s["zj_flow"][k - 1]) if k > 0 else zf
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
        if s["rs_tu"][k]:
            p_val, p_lbl, p_col = 4.8, "突", "#0088ff"
        elif s["rs_gong"][k]:
            p_val, p_lbl, p_col = 5.2, "攻", "#ff453a"
        elif s["rs_tui"][k]:
            p_val, p_lbl, p_col = 4.2, "推", "#ffd60a"
        elif s["rs_xi"][k]:
            p_val, p_lbl, p_col = 3.5, "吸", "#00e5ff"
        elif s["rs_di_qi"][k] or s["wyckoff_spring"][k]:
            p_val, p_lbl, p_col = 4.6, "破翻" if s["wyckoff_spring"][k] else "底启", "#ff2df7"
        elif s["trend_bull_ok"][k]:
            p_val, p_lbl, p_col = 3.6, "慢", "#22c55e"
        elif s["t_swing_ok"][k]:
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
    elif pool == "TREND_BULL":
        v98_tag = f"慢牛[贴5线]｜{ln}灯·{safety_grade}"
    elif pool == "T_SWING":
        v98_tag = f"做T[振{s['avg_amp10'][i]:.1f}%]｜{ln}灯·{safety_grade}"
    elif pool == "BOTTOM_START":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜{ln}灯(豁免)"
    elif pool == "RIGHT":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜{ln}灯"
    elif pool == "BOTTOM_SEED":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜{ln}灯(潜伏)"
    else:
        v98_tag = f"未过门槛｜{ln}灯·码{status_code}"

    now_ts_str = get_bj_now().strftime("%Y-%m-%d %H:%M:%S")

    return {
        "pool": pool,
        "pool_type": pool,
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
        "alpha_id": clean_num(s["alpha_id"][i], 2),
        "down_res": clean_num(s["down_res15"][i], 2),
        "beta20": clean_num(s["beta20"][i], 2),
        "down_beta20": clean_num(s["down_beta20"][i], 2),
        "pos_250": clean_num(s["pos_250"][i], 1),
        "ma_glue": clean_num(s["ma_glue"][i], 1),
        "cost_ratio": clean_num(s["cost_ratio"][i], 2),
        "avg_amp10": clean_num(s["avg_amp10"][i], 1),
        "t_days10": int(s["t_days10"][i]),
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
        "price_xi": clean_num(price_xi, 2),
        "price_bo": clean_num(price_bo, 2),
        "price_sell": clean_num(price_sell, 2),
        "price_stop": clean_num(price_stop, 2),
        "today_res": clean_num(s["today_res"][i], 2),
        "tom_def": clean_num(price_stop if (is_bottom_track or pool == "T_SWING") else s["tom_def"][i], 2),
        "def_label": "坑底止损" if is_bottom_track else ("箱底止损" if pool == "T_SWING" else "明防"),
        "tom_res": clean_num(s["tom_res"][i], 2),
        "tom_res_name": "箱顶" if pool == "T_SWING" else tom_res_name,
        "c1_cmd": c1_cmd,
        "c2_top": c2_top,
        "c2_bot": c2_bot,
        "c3_top": c3_top,
        "c3_bot": c3_bot,
        "c4_top": c4_top_txt,
        "c4_bot": bot_map.get(status_code, ""),
        "chart": chart_data,
    }


def run_full_screener(idx_map, stock_to_hy, is_live_intraday, from_open, pick_flags=None, mv_min=None, mv_max=None):
    """V10.7 全主板低风险瘦身扫描（默认15-500亿 · 剔除打板噪音 · 严格过技术分才入池）"""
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
    p3a, p2a, p3d, p2d = pick_flags
    if not any(pick_flags):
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
    need_di = p3d or p2d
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
        # 剔除涨停/准涨停及暴跌票，集中算力在安全垫+做T+慢牛+低位起爆票
        if pct_v < -4.5 or pct_v >= 8.8:
            continue
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4:
            continue
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        if est_amt < min_amt_pre:
            continue
        if q["turnover"] > 0:
            if is_early and q["turnover"] >= 10.0:
                continue
            if (not is_early) and (q["turnover"] / ratio) >= 19.0:
                continue
        candidates.append(q)

    phase_tag = get_time_phase(is_live_intraday, from_open)
    print(
        f"V10.7瘦身引擎[{phase_tag}]扫主板({mv_min:.0f}-{mv_max:.0f}亿) | 广度:{market_breadth['label']}(涨{market_breadth['up_ratio']}%/跌停{market_breadth['dt_cnt']}) | 有效:{len(quotes)} | 精算:{len(candidates)}",
        flush=True,
    )
    active_list, di_list = [], []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [
            ex.submit(analyze_stock_v98, q, idx_map, stock_to_hy, is_live_intraday, from_open, False, pick_flags, market_breadth)
            for q in candidates
        ]
        for fut in as_completed(futs):
            res = fut.result()
            if not res:
                continue
            if res["pool"] in ("RIGHT", "TREND_BULL", "T_SWING", "BOTTOM_START"):
                active_list.append(res)
            elif res["pool"] == "BOTTOM_SEED":
                di_list.append(res)

    active_list.sort(
        key=lambda x: (
            x.get("focus_score") or 0,
            -(x.get("down_beta20") if x.get("down_beta20") is not None else 1.0),
            x["rr"] or 0,
            -(x["gain60"] or 50),
        ),
        reverse=True,
    )
    di_list.sort(
        key=lambda x: (x.get("focus_score") or 0, x.get("bot_support") or 0, x.get("down_res") or 0, -(x["pos_250"] or 50)),
        reverse=True,
    )
    return active_list, di_list, {
        "scanned": len(quotes),
        "candidates": len(candidates),
        "trend_cnt": sum(1 for x in active_list if x.get("pool") == "TREND_BULL"),
        "tswing_cnt": sum(1 for x in active_list if x.get("pool") == "T_SWING"),
        "market_breadth": market_breadth,
        "scan_ts": get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


# ==================== 客观综合打分（安全垫技术65分 + 老王真金35分） ====================

def calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan):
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


# ==================== V10.7 五级漏斗终审（时效锁 + 硬排雷 + 冰点油门 + 五赛道过分留池） ====================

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
    min_xi_wan = max(100.0, 250.0 * r_scale)

    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0

    if has_amt:
        lw_res = has_lw and (mp > 0 and ap > 0) and (tot >= min_res_wan) and (tot_pct >= 1.2)
        lw_xi = has_lw and (ap > 0 and mp <= 0) and (ap >= min_xi_wan) and (ap >= abs(mp) * 0.65) and (ap_pct >= 1.2)
        lw_weak_noise = has_lw and (ap > 0) and (not lw_res) and (not lw_xi)
    else:
        lw_res = has_lw and (mp > 0 and ap > 0) and (tot >= min_res_wan)
        lw_xi = has_lw and (ap > 0 and mp <= 0) and (ap >= min_xi_wan) and (ap >= abs(mp) * 0.65)
        lw_weak_noise = has_lw and (ap > 0) and (not lw_res) and (not lw_xi)
    lw_trap = has_lw and (mp > 0 and ap < 0)

    def _reject(title_auto, title_manual, reason):
        if keep_protected:
            return f"{keep_pfx}·{title_manual}", f"持仓/自选不自动踢｜{reason}", True, 0
        return f"❌ 踢出·{title_auto}", reason, False, 0

    valid_pools = ("RIGHT", "TREND_BULL", "T_SWING", "BOTTOM_START", "BOTTOM_SEED")
    if pool_type not in valid_pools:
        tip = blocked_reason if blocked_reason else "未通过V10.7五赛道入池门槛"
        if keep_protected:
            if lw_res or lw_xi:
                lw_txt = "老王真明暗双入" if lw_res else "老王真明砸暗吸"
                return f"{keep_pfx}·暗盘观察", f"持仓/自选不自动踢｜未过买点但{lw_txt}，继续盯盘{lw_warn_note}", True, 0
            if lw_trap:
                return f"{keep_pfx}·防诱多", "持仓/自选不自动踢｜未过买点且老王明拉暗砸，防回落", True, 0
            return f"{keep_pfx}·观望体检", f"持仓/自选不自动踢｜{tip}", True, 0
        return "❌ 踢出·未过验证", f"{tip}，不进入实操池", False, 0

    breadth_freeze = bool((market_breadth or {}).get("is_freeze", False))
    breadth_note = f"｜🥶主板冰点(涨{(market_breadth or {}).get('up_ratio', 0):.0f}%)仓位减半" if breadth_freeze else ""
    tag = hit_word or pool_type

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
        if pool_type == "TREND_BULL":
            return "⏳ 待老王验资·慢牛", f"初段安全慢牛({lights}灯)·需老王确认真机构推升防慢拉暗出", True, 0
        if pool_type == "T_SWING":
            return "⏳ 待老王验资·做T", f"黄金做T活跃箱体·需老王确认无持续派发才滚T", True, 0
        if pool_type == "BOTTOM_START":
            return f"⏳ 待老王验资·{tag}", f"{hit_cnt}图[{tag}](0灯豁免)·需暗盘真吸才可买", True, 0
        if pool_type == "BOTTOM_SEED":
            return f"⏳ 待老王验资·{tag}", f"{hit_cnt}图[{tag}](0灯豁免)·需真暗吸防接飞刀", True, 0
        return f"⏳ 待老王验资·{tag}", f"{hit_cnt}图[{tag}]({lights}灯)·点去老王终审", True, 0

    final_score = calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan) if focus_score is not None else None
    min_tot_req = POOL_MIN_TOTAL_SCORE.get(pool_type, 58)
    score_tag = f"｜总分{final_score}/门槛{min_tot_req}" if final_score is not None else ""
    loss_warn = "｜[亏股禁入精选]" if is_loss else ""

    def _check_score_gate():
        if final_score is not None and final_score < min_tot_req:
            return _reject("分低淘汰", "综合分偏低", f"客观总分{final_score}低于该池留存门槛({min_tot_req}分)，优选淘汰")
        return None

    def _cap_pos(p):
        p_out = p
        if time_phase == "INTRADAY":
            p_out = max(5, int((p_out * 0.5) // 5) * 5)
        if breadth_freeze:
            p_out = max(5, int((p_out * 0.5) // 5) * 5)
        return p_out

    # 1. 圆弧大底 / 贴地潜伏
    if pool_type == "BOTTOM_SEED":
        if lw_xi or lw_res:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗双入" if lw_res else "真明砸暗吸"
            p = _cap_pos(10)
            pfx = "🟡 盘中潜伏" if time_phase == "INTRADAY" else "🟡 贴地潜伏"
            return f"{pfx}·{tag}({p}%)", f"{hit_cnt}图[{tag}] + 老王{mode}(暗占{ap_pct:.1f}%){score_tag}，轻仓埋伏等启动{loss_warn}{breadth_note}{lw_warn_note}", True, p
        if lw_trap:
            return _reject("假底诱多", "底防诱多", "老王明拉暗砸，防二次探底")
        if lw_weak_noise:
            return _reject("假暗吸/量小", "底资不足", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·暗占{ap_pct:.1f}%)")
        return _reject("底无真资", "底待资金", "老王双线净出无吸筹，严防接飞刀")

    # 2. 黄金做 T 网格票（允许绿盘急跌贴箱底低吸，但不允许明拉暗砸或双线出逃）
    if pool_type == "T_SWING":
        if lw_res or lw_xi:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗双入" if lw_res else "真暗吸承接"
            p = _cap_pos(15)
            return f"🔄 黄金做T·可滚T({p}%)", f"高活箱体 + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜下沿低吸上沿高抛{breadth_note}{lw_warn_note}", True, p
        if lw_trap:
            return _reject("做T诱多", "做T防派发", "箱体拉高但老王明拉暗砸，防破箱底")
        if lw_weak_noise:
            return _reject("做T资弱", "做T量弱", f"资金未过双卡(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
        return _reject("做T净出", "做T资金出逃", "老王双线净出，禁止做T防越T越套")

    # 3. 其余进攻/慢牛赛道盘中/尾盘必须守住分时均价
    if time_phase in ("INTRADAY", "TAIL_CONFIRM") and (not vwap_hold):
        return _reject("破分时均价", "跌破分时均价", "盘中/尾盘已跌破分时均价，严禁买进防回落")

    # 4. 初段安全慢牛
    if pool_type == "TREND_BULL":
        if lw_res or lw_xi:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗双入" if lw_res else "真暗盘承接"
            p = _cap_pos(min(max(pos_pct, 15), 20))
            return f"📈 慢牛低吸·贴5线({p}%)", f"初段流畅慢牛 + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜贴5线低吸不追高{breadth_note}{lw_warn_note}", True, p
        if lw_trap:
            return _reject("慢拉暗出", "慢牛防派发", "走势看似慢牛但老王明拉暗砸，谨防温水煮青蛙")
        if lw_weak_noise:
            return _reject("慢牛资弱", "慢牛量弱", f"资金未过双卡(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
        return _reject("慢牛净出", "慢牛背离", "老王双线净出，淘汰")

    # 5. 底部启动 / 威科夫破底翻
    if pool_type == "BOTTOM_START":
        if lw_res or lw_xi:
            gate = _check_score_gate()
            if gate is not None:
                return gate
            mode = "明暗共振" if lw_res else "真明砸暗吸"
            base_p = 15 if hit_cnt >= 3 else 10
            p = _cap_pos(base_p)
            if time_phase == "INTRADAY":
                return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}] + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}｜限半仓防回落，破坑底撤{loss_warn}{breadth_note}{lw_warn_note}", True, p
            return f"✅ 实操可买·{tag}({p}%)", f"{hit_cnt}图[{tag}](免六灯) + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%){score_tag}，破坑底必撤{loss_warn}{breadth_note}", True, p
        if lw_trap:
            return _reject("底部诱多", "底启诱多", "底部拉阳但老王明拉暗砸，防一日游假启")
        if lw_weak_noise:
            return _reject("假暗吸/量弱", "底启资弱", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
        return _reject("假启无资", "底启无资", "老王双线净出无真金点火，淘汰")

    # 6. 右侧共振（突/攻/推/吸）
    if lw_res:
        gate = _check_score_gate()
        if gate is not None:
            return gate
        p = _cap_pos(min(max(pos_pct, 15), 25))
        if time_phase == "INTRADAY":
            return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王明暗双入(占{tot_pct:.1f}%){score_tag}｜限半仓防回落{loss_warn}{breadth_note}{lw_warn_note}", True, p
        return f"🔥 满血共振·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王明暗双入(占{tot_pct:.1f}%){score_tag}{loss_warn}{breadth_note}", True, p
    if lw_xi:
        gate = _check_score_gate()
        if gate is not None:
            return gate
        p = _cap_pos(min(max(pos_pct, 10), 20))
        if time_phase == "INTRADAY":
            return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王真暗吸(占{ap_pct:.1f}%){score_tag}｜限半仓防回落{loss_warn}{breadth_note}{lw_warn_note}", True, p
        return f"✅ 暗吸共振·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王真明砸暗吸(占{ap_pct:.1f}%){score_tag}{loss_warn}{breadth_note}", True, p
    if lw_trap:
        return _reject("高位诱多", "防诱多", "形态好看但老王明拉暗砸，严防追高被套")
    if lw_weak_noise:
        return _reject("假暗吸/量弱", "资金偏弱", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
    return _reject("资金背离", "资金背离", "技术达标但老王双线净出，淘汰")