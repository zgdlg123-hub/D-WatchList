import datetime
import math
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests

ACTIVE_KEYS = ("启", "突", "攻", "推", "吸")
V98_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}
V98_BUY_CODES = {20, 21, 22, 23, 24, 25, 33, 34, 36}

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
})

_EM_LOCK = threading.Lock()
_EM_FAILS = 0
_EM_DISABLED = False
_HY_CACHE = {}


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


def safe_val(v, default=0.0):
    try:
        if v is None:
            return default
        f = float(v)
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


def calc_from_open(now_bj):
    hm = now_bj.hour * 60 + now_bj.minute
    if hm < 9 * 60 + 30 or hm >= 15 * 60:
        return 240
    if hm <= 11 * 60 + 30:
        return max(1, hm - (9 * 60 + 30))
    if hm < 13 * 60:
        return 120
    return min(240, 120 + (hm - 13 * 60))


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
    """仅生成沪深主板 60xxxx / 00xxxx 代码（严格剔除创业板/科创板/北交所）"""
    syms = []
    for r in [(600000, 602000), (603000, 604000), (605000, 606000)]:
        syms.extend(f"sh{i:06d}" for i in range(r[0], r[1]))
    for r in [(1, 1000), (1200, 2000), (2001, 3000), (3000, 4000)]:
        syms.extend(f"sz{i:06d}" for i in range(r[0], r[1]))
    return syms


# ==================== 数据源层（东财全真源 + 腾讯自动兜底） ====================

def fetch_qt_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    out = {}
    try:
        resp = SESSION.get(url, timeout=10)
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
        pe_ttm = to_float(parts[39], default=1.0)
        float_mv = to_float(parts[44])
        zt_p = to_float(parts[47])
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
            "is_loss": pe_ttm < 0,
        }
    return out


def fetch_em_industry_maps():
    board_name_to_bk = {}
    stock_to_hy = {}
    try:
        r1 = SESSION.get(
            "https://push2.eastmoney.com/api/qt/clist/get",
            params={
                "pn": 1, "pz": 200, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                "fid": "f3", "fs": "m:90+t:2+f:!50", "fields": "f12,f14",
            },
            timeout=8,
        ).json()
        for item in (r1.get("data") or {}).get("diff") or []:
            bk = str(item.get("f12", "")).strip()
            nm = str(item.get("f14", "")).strip()
            if bk and nm:
                board_name_to_bk[nm] = bk
        for pn in range(1, 10):
            r2 = SESSION.get(
                "https://push2.eastmoney.com/api/qt/clist/get",
                params={
                    "pn": pn, "pz": 500, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                    "fid": "f12", "fs": "m:1+t:2,m:0+t:6", "fields": "f12,f100",
                },
                timeout=8,
            ).json()
            diffs = (r2.get("data") or {}).get("diff") or []
            if not diffs:
                break
            for item in diffs:
                code = str(item.get("f12", "")).strip()
                hy_name = str(item.get("f100", "")).strip()
                if code and hy_name and hy_name in board_name_to_bk:
                    stock_to_hy[code] = (hy_name, board_name_to_bk[hy_name])
            if len(diffs) < 500:
                break
        print(f"行业板块映射加载成功：{len(board_name_to_bk)} 个行业，覆盖 {len(stock_to_hy)} 只主板股", flush=True)
    except Exception as e:
        print(f"东财行业映射拉取跳过（将启用备用模式）：{e}", flush=True)
    return stock_to_hy


def fetch_em_kline(secid, limit=280, fqt=1):
    global _EM_FAILS, _EM_DISABLED
    if _EM_DISABLED:
        return pd.DataFrame()
    try:
        r = SESSION.get(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params={
                "secid": secid, "klt": 101, "fqt": fqt, "lmt": limit, "end": "20500101",
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            },
            timeout=7,
        ).json()
        klines = (r.get("data") or {}).get("klines") or []
        if not klines:
            return pd.DataFrame()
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
            return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    except Exception:
        with _EM_LOCK:
            _EM_FAILS += 1
            if _EM_FAILS >= 8:
                _EM_DISABLED = True
                print("东财接口连续超时，已自动切换腾讯备用K线源。", flush=True)
    return pd.DataFrame()


def fetch_qq_kline(symbol, days=280, qfq=True):
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
    ]
    for url in urls:
        try:
            r = SESSION.get(url, timeout=9).json()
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


def fetch_daily_kline(symbol, days=280, qfq=True):
    df = fetch_em_kline(symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
    if not df.empty:
        return df, "东财全真源"
    df2 = fetch_qq_kline(symbol, days=days, qfq=qfq)
    return df2, "腾讯备用源"


def get_board_close_map(bk_code):
    if not bk_code:
        return {}
    with _EM_LOCK:
        if bk_code in _HY_CACHE:
            return _HY_CACHE[bk_code]
    df = fetch_em_kline(f"90.{bk_code}", limit=280, fqt=0)
    mp = {}
    if not df.empty:
        for d, c in zip(df["date"], df["close"]):
            mp[d] = float(c)
    with _EM_LOCK:
        _HY_CACHE[bk_code] = mp
    return mp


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


def calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=250, bins=120):
    n = len(C)
    start = max(0, n - lookback)
    lo = float(np.min(L[start:])) - 0.01
    hi = float(np.max(H[start:])) + 0.01
    if hi <= lo + 1e-6:
        return np.full(n, 50.0, dtype=float), np.full(n, 30.0, dtype=float)
    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=float)
    winners = np.full(n, 50.0, dtype=float)
    scr = np.full(n, 30.0, dtype=float)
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
    return winners, scr


def build_index_map(sh_quote):
    df, src = fetch_daily_kline("sh000001", days=280, qfq=False)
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


def _any_win(arr, idx, days=3):
    st = max(0, idx - days + 1)
    return bool(np.any(arr[st:idx + 1]))


# ==================== V9.8 一主三副 1:1 唯一核心大脑 + 三赛道严选 ====================

def analyze_stock_v98(
    q,
    idx_map,
    stock_to_hy,
    is_live_intraday,
    from_open,
    force_detail=False,
    pick_flags=None,
):
    if pick_flags is None:
        pick_3_active = env_flag("PICK_3_ACTIVE", True)
        pick_2_active = env_flag("PICK_2_ACTIVE", True)
        pick_3_di = env_flag("PICK_3_DI", True)
        pick_2_di = env_flag("PICK_2_DI", True)
    else:
        pick_3_active, pick_2_active, pick_3_di, pick_2_di = pick_flags

    df, data_src = fetch_daily_kline(q["symbol"], days=280, qfq=True)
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

    n = len(df)
    if n < 60:
        return None

    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    V = df["vol"].to_numpy(dtype=float)
    A = df["amount"].to_numpy(dtype=float)
    T_hist = df["turn_hist"].to_numpy(dtype=float)
    dates = df["date"].tolist()

    nm = q["name"].upper()
    is_valid_mb = (
        (q["code"].startswith("60") or q["code"].startswith("00"))
        and ("ST" not in nm)
        and (not nm.startswith("S"))
        and ("退" not in nm)
    )
    bars_cnt = np.arange(1, n + 1)
    normal_mb = (bars_cnt >= 60) & is_valid_mb

    ref_c1 = ref(C, 1)
    zt_price = np.floor(np.nan_to_num(ref_c1) * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    zt = normal_mb & (C >= zt_price - 1e-4) & (np.abs(C - H) < 1e-4) & (zt_price > 0)
    touch_fail = normal_mb & (H >= zt_price - 1e-4) & (C < zt_price - 1e-4) & (zt_price > 0)
    amp_diff = np.maximum(H - L, 0.001)
    pct = (C - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    open_pct = (O - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0

    intraday_arr = np.zeros(n, dtype=bool)
    intraday_arr[-1] = is_live_intraday
    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    est_vol = np.where(intraday_arr, V / ratio, V)
    est_amt = np.where(intraday_arr, A / ratio, A)

    early_ban = is_live_intraday and (from_open < 30)
    am_attack = is_live_intraday and (30 <= from_open <= 120)
    pm_turn = is_live_intraday and (120 < from_open < 210)
    intraday_obs = am_attack or pm_turn
    vol_stable = (~intraday_arr) | (from_open >= 30)

    ma_v5 = ma(V, 5)
    ma_v20 = ma(V, 20)
    ref_mav5 = ref(ma_v5, 1)
    steady_vol = np.where(
        intraday_arr & (from_open < 30),
        np.where(np.isnan(ref_mav5), V, ref_mav5),
        est_vol,
    )

    liq15 = zt | (est_amt >= 150000000.0)
    liq10 = zt | (est_amt >= 100000000.0)
    liq08 = zt | (est_amt >= 80000000.0)
    liq06 = zt | (est_amt >= 60000000.0)
    low_price_mine = C < 2.2

    idx_valid = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[0] for d in dates], dtype=bool)
    mkt_freeze = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[1] for d in dates], dtype=bool)
    mkt_diverge = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[2] for d in dates], dtype=bool)
    idx_pct = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[3] for d in dates], dtype=float)
    idx_c_raw = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[4] for d in dates], dtype=float)
    idx_c = pd.Series(idx_c_raw).ffill().bfill().to_numpy(dtype=float)

    hy_name, bk_code = stock_to_hy.get(q["code"], ("", ""))
    hy_close_map = get_board_close_map(bk_code) if bk_code else {}
    if hy_close_map:
        hy_raw = np.array([hy_close_map.get(d, np.nan) for d in dates], dtype=float)
        hy_c = pd.Series(hy_raw).ffill().bfill().to_numpy(dtype=float)
        hy_valid = (~np.isnan(hy_c)) & (hy_c > 0) & (~np.isnan(ref(hy_c, 20))) & (np.nan_to_num(ref(hy_c, 20)) > 0)
        hy_pct = np.where(
            hy_valid,
            (hy_c - ref(hy_c, 1)) / np.maximum(np.nan_to_num(ref(hy_c, 1), nan=0.001), 0.001) * 100.0,
            idx_pct,
        )
        hy_pct = np.nan_to_num(hy_pct, nan=0.0)
    else:
        hy_c = idx_c.copy()
        hy_valid = np.zeros(n, dtype=bool)
        hy_pct = idx_pct.copy()

    alpha_day = pct - idx_pct
    alpha_hy = pct - hy_pct
    not_lag = (pct >= np.minimum(idx_pct, 2.5) - 0.6) & (
        (hy_pct <= 2.0) | (pct >= np.minimum(hy_pct, 5.0) * 0.45)
    )
    sys_crash = (idx_valid & (idx_pct <= -1.5)) | (hy_valid & (hy_pct <= -2.5))

    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (H + L + O + C) / 4.0)
    vwap_hold = C >= vwap

    tp = (H + L + C * 2.0) / 4.0
    rel_vol = np.minimum(steady_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001), 4.0)
    c20_raw = rsum(tp * rel_vol, 20) / np.maximum(np.nan_to_num(rsum(rel_vol, 20), nan=0.001), 0.001)
    cost20 = np.where((bars_cnt >= 20) & (~np.isnan(c20_raw)), c20_raw, C)
    c60_raw = rsum(tp * rel_vol, 60) / np.maximum(np.nan_to_num(rsum(rel_vol, 60), nan=0.001), 0.001)
    cost60 = np.where((bars_cnt >= 60) & (~np.isnan(c60_raw)), c60_raw, cost20)

    bbi = (ma(C, 3) + ma(C, 6) + ma(C, 12) + ma(C, 24)) / 4.0
    ma5, ma10, ma20, ma60 = ma(C, 5), ma(C, 10), ma(C, 20), ma(C, 60)
    m120 = np.where(bars_cnt >= 120, np.nan_to_num(ma(C, 120), nan=0.0), 0.0)
    m250 = np.where(bars_cnt >= 250, np.nan_to_num(ma(C, 250), nan=0.0), 0.0)
    eh25 = ema(ema(H, 25), 25)
    el25 = ema(ema(L, 25), 25)
    up_rail = eh25 + (eh25 - el25)
    dn_rail = el25 - (eh25 - el25)

    cap = q["capital"]
    t_hist_est = T_hist.copy()
    if is_live_intraday and (not np.isnan(t_hist_est[-1])) and (not zt[-1]):
        t_hist_est[-1] = t_hist_est[-1] / ratio
    winner, scr = calc_chip_metrics(O, H, L, C, est_vol, cap, turn_hist=t_hist_est, lookback=250, bins=120)
    win_chg = winner - ref(winner, 1)

    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr14 = ma(tr1, 14)
    atr20 = ma(tr1, 20)
    atr_y = np.where(bars_cnt >= 15, ref(atr14, 1), ref(H - L, 1))
    vol_rate = atr14 / np.maximum(C, 0.01) * 100.0
    dev5 = (C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01)

    upper_shd = (H - np.maximum(O, C)) / amp_diff
    hold_rate = (C - L) / amp_diff
    body_rate = (C - O) / amp_diff
    solid_yang = zt | ((upper_shd < 0.30) & (hold_rate >= 0.65) & (body_rate >= 0.45))

    llv60 = llv(L, 60)
    gain60 = (C - llv60) / np.maximum(np.nan_to_num(llv60, nan=0.001), 0.001) * 100.0
    vr5 = est_vol / np.maximum(np.nan_to_num(ref_mav5, nan=0.001), 0.001)
    vr20 = est_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001)
    real_turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, V / max(cap, 1.0) * 100.0)
    turn = np.where(intraday_arr, real_turn / ratio, real_turn)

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

    t_thresh = ref_c1 + np.maximum(atr_y * 0.8, ref_c1 * 0.03)
    t_real_res = min_above(
        [
            ref(bbi, 1), ref(ma20, 1), ref(ma60, 1), ref(m120, 1), ref(m250, 1),
            ref(hhv(H, 20), 1), ref(hhv(H, 60), 1), ref(hhv(H, 120), 1),
            ref(cost20, 1), ref(cost60, 1),
        ],
        t_thresh,
    )
    today_res = np.where(
        t_real_res < 900000.0,
        t_real_res,
        np.maximum(2.0 * ref((H + L + C) / 3.0, 1) - ref(L, 1), ref_c1 + atr_y),
    )

    m_thresh = C + np.maximum(atr14 * 0.8, C * 0.03)
    h20, h60, h120 = hhv(H, 20), hhv(H, 60), hhv(H, 120)
    m_real_res = min_above([bbi, ma20, ma60, m120, m250, h20, h60, h120, cost20, cost60], m_thresh)
    tom_res = np.where(m_real_res < 900000.0, m_real_res, np.maximum(2.0 * (H + L + C) / 3.0 - L, C + atr14))

    mr_val = float(tom_res[-1])
    if m_real_res[-1] >= 900000.0:
        tom_res_name = "短压"
    elif abs(mr_val - ma60[-1]) < 0.003:
        tom_res_name = "60线"
    elif abs(mr_val - m120[-1]) < 0.003 or abs(mr_val - m250[-1]) < 0.003:
        tom_res_name = "半年年线"
    elif abs(mr_val - cost20[-1]) < 0.003 or abs(mr_val - cost60[-1]) < 0.003:
        tom_res_name = "套牢成本"
    elif abs(mr_val - h20[-1]) < 0.003 or abs(mr_val - h60[-1]) < 0.003 or abs(mr_val - h120[-1]) < 0.003:
        tom_res_name = "前高"
    else:
        tom_res_name = "均线"

    # ================= 图 3：六灯排座体检仪 V9.4 =================
    diff = ema(C, 8) - ema(C, 13)
    dea = ema(diff, 5)
    rsv = (C - llv(L, 8)) / np.maximum(np.nan_to_num(hhv(H, 8) - llv(L, 8), nan=0.001), 0.001) * 100.0
    k1 = tdx_sma(rsv, 3, 1)
    d1 = tdx_sma(k1, 3, 1)
    high_open_dump = normal_mb & (~zt) & (open_pct >= 3.5) & (C < vwap) & ((H - C) / np.maximum(H, 0.001) >= 0.025)

    l1 = C >= ma60
    l2 = C >= bbi
    good_vol = (C > O) & vwap_hold & (real_turn < 15.0) & (turn < 15.0) & (upper_shd < 0.35) & (vr5 < 6.0)
    vol_hot = (~zt) & ((real_turn >= 18.0) | (vol_stable & ((turn >= 20.0) | ((vr5 >= 4.0) & (~good_vol)))))
    vol_shrink = liq10 & (~vol_hot) & (vr20 < 0.85)
    l3 = liq10 & (~vol_hot) & (~vol_shrink)
    l4 = zt | ((C >= vwap) & (upper_shd < 0.40) & (L >= ref_c1 * 0.96) & (~high_open_dump))
    l5 = diff >= dea
    l6 = k1 >= d1
    lights = l1.astype(int) + l2.astype(int) + l3.astype(int) + l4.astype(int) + l5.astype(int) + l6.astype(int)

    # ================= 全套风控排雷防线（1:1 还原） =================
    brk = normal_mb & (cross(bbi, C) | ((ref_c1 >= ref(bbi, 1)) & (ref_c1 >= today_def) & (C < today_def)))
    nuke = normal_mb & (ref_c1 >= ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)
    good_bomb = touch_fail & vwap_hold & ((H - C) / np.maximum(H, 0.001) < 0.035) & (turn < 22.0) & (gain60 < 50.0)
    bad_bomb = touch_fail & (~good_bomb)
    ho_brk = normal_mb & (~zt) & (~touch_fail) & (open_pct >= 4.0) & (C < O) & (C < vwap)
    fake_bo = normal_mb & (~zt) & (~touch_fail) & (H > today_res * 1.005) & (C < today_res) & (C < vwap)
    stag3 = (
        normal_mb & (~zt) & vol_stable & (rsum(turn, 3) >= 40.0)
        & ((C - ref(C, 3)) / np.maximum(np.nan_to_num(ref(C, 3), nan=0.001), 0.001) * 100.0 < 5.0)
    )
    div1 = vol_stable & (turn >= 20.0) & ((C < O) | (upper_shd >= 0.38) | (pct < 3.0))
    div2 = vol_stable & (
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
    high_win_dump = normal_mb & (~zt) & (~touch_fail) & (winner >= 92.0) & (
        (real_turn >= 15.0) | (vol_stable & ((turn >= 16.0) | ((turn >= 12.0) & (upper_shd >= 0.38))))
    )
    p_rush = (
        (H >= today_res * 0.992)
        & ((H - C) / np.maximum(H, 0.001) >= 0.020)
        & ((upper_shd >= 0.40) | (C < vwap))
        & ((~intraday_arr) | (from_open < 30) | (est_vol >= ref_mav5 * 1.15))
    )
    p_vol = vol_stable & (H / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) >= 1.045) & (C < vwap) & (est_vol >= ref_mav5 * 1.4)
    touch_sell = normal_mb & (~zt) & (~touch_fail) & (p_rush | p_vol)
    reduce = normal_mb & (
        (cross(ma5, C) & (lights <= 3))
        | ((ref(lights.astype(float), 1) >= 5) & (lights <= 3) & (C < ref_c1))
    )
    stop_dist = np.maximum((C - tom_def) / np.maximum(C, 0.001) * 100.0, np.minimum(np.maximum(vol_rate * 1.35, 3.2), 5.5))
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)

    # ================= 图 1：V9.8 融通主图 =================
    strong_gene = count_cond(zt | ((pct >= 4.0) & (vr5 >= 1.25) & vwap_hold), 8) >= 1
    yang_days = barslast(~((C >= O) & (C > ref_c1)))
    ma5_safe = np.maximum(np.nan_to_num(ma5, nan=0.001), 0.001)
    llv10_safe = np.maximum(np.nan_to_num(llv(L, 10), nan=0.001), 0.001)
    box_amp10 = (hhv(H, 10) - llv(L, 10)) / llv10_safe * 100.0
    tie60 = (C >= ma60 * 0.92) & (C <= ma60 * 1.10) & (np.abs(C - ma5) / ma5_safe <= 0.06)
    box_coil = ref(count_cond(tie60, 10) >= 7, 1) & (ref(box_amp10, 1) <= 22.0) & (ma60 >= ref(ma60, 10) * 0.985)

    xi_clean = (
        normal_mb & (H > L) & (C >= 2.2) & (~mkt_freeze) & (~sys_crash)
        & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~touch_sell) & (~high_win_dump)
    )
    base_clean = xi_clean & (~reduce)

    tu_raw = (
        base_clean & liq10 & vol_stable & l2 & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & box_coil & (C > ref(hhv(H, 10), 1)) & (C >= ma60) & (C > O) & vwap_hold
        & (pct >= 3.0) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.30) & (vr5 <= 6.0)
        & (winner >= 45.0) & (winner <= 92.0) & (gain60 < 45.0) & (H < up_rail * 1.02) & (rr >= 0.9)
    )
    gong_raw = (
        base_clean & liq15 & vol_stable & l1 & l2 & l4 & (l5 | l6) & (~vol_hot)
        & (C >= cost20) & (~big_press) & (C > ref_c1) & (C > O) & (upper_shd < 0.35)
        & (pct >= 2.8) & (pct <= 7.8) & not_lag & (vr5 >= 1.10) & (vr5 <= 3.8)
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 92.0) & (H < up_rail * 1.01)
        & (gain60 < 65.0) & (dev5 <= 1.85) & (rr >= 0.9) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & vol_stable & l1 & l2 & l4 & (~vol_hot)
        & (ma10 >= ma20) & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4)
        & (pct >= 0.6) & (pct <= 3.5) & (upper_shd < 0.32) & (L >= ref_c1 * 0.985)
        & (vr5 >= 0.85) & (vr5 <= 2.2) & (turn < 13.0) & (winner <= 92.0)
        & (H < up_rail * 1.01) & (dev5 <= 1.25) & (gain60 < 55.0) & (rr >= 0.9)
        & (~tu_raw) & (~gong_raw)
    )
    xi_raw = (
        xi_clean & liq08 & vol_stable & l1 & l2 & (~vol_hot) & (~big_press) & strong_gene
        & (est_vol < ref(V, 1) * 0.85) & (turn < 15.0) & (winner <= 90.0) & (gain60 < 65.0)
        & ((L <= ma5 * 1.02) | (L <= dn_rail * 1.01)) & ((C >= O) | (hold_rate >= 0.48))
        & (pct >= -3.5) & (pct <= 2.5) & (rr >= 0.75) & (~tu_raw) & (~gong_raw) & (~tui_raw)
    )

    dc = np.nan_to_num(C - ref_c1, nan=0.0)
    tsi = 100.0 * ema(ema(dc, 6), 6) / np.maximum(ema(ema(np.abs(dc), 6), 6), 1e-4)
    tsi_rev = (llv(tsi, 2) == llv(tsi, 7)) & (count_cond(tsi < 0.0, 2) >= 1) & cross(tsi, ma(tsi, 2))
    ctrl_core = ema(ema(C, 9), 9)
    ctrl = (ctrl_core - ref(ctrl_core, 1)) / np.maximum(np.nan_to_num(ref(ctrl_core, 1), nan=0.001), 0.001) * 1000.0
    ctrl_ma = ema(np.nan_to_num(ctrl, nan=0.0), 5)

    m_di = tdx_filter(
        normal_mb
        & (((winner <= 25.0) & (llv(L, 5) <= llv(L, 20) * 1.03)) | ((L <= dn_rail) & (winner <= 30.0)))
        & (((ctrl < 0.0) & (ctrl > ref(ctrl, 1)) & ((ref(ctrl, 1) <= ref(ctrl, 2)) | (llv(ctrl, 5) > llv(ctrl, 20) + 1.0))) | tsi_rev)
        & ((C > O) | (hold_rate >= 0.55)) & (C >= vwap * 0.99) & ((C > O) | (est_vol <= ma_v20 * 1.2)),
        6,
    )
    ctrl_turn = (
        (ctrl > ref(ctrl, 1)) & (ctrl > ctrl_ma)
        & (cross(ctrl, np.zeros(n)) | ((ctrl > 0.0) & (ref(ctrl, 1) <= 3.0)) | ((ctrl > -4.0) & ((ctrl - ref(ctrl, 1)) >= 3.0)))
    )
    m_qi = tdx_filter(
        normal_mb & vol_stable & (~touch_fail) & (C >= ma5) & (C >= ma10) & ((C >= bbi) | (C >= ma20))
        & ctrl_turn & (tsi > ref(tsi, 1)) & (tsi > -15.0) & (C > O) & vwap_hold & (pct >= 1.8)
        & solid_yang & (vr5 >= 1.15) & (turn < 18.0) & liq06
        & (count_cond((winner <= 35.0) | (ctrl < 0.0) | (L <= dn_rail), 20) >= 5)
        & (winner < 88.0) & (H < up_rail * 1.02),
        8,
    )
    m_qiju = barslast(m_qi)
    m_luo = tdx_filter(
        normal_mb & (~zt) & (~m_qi) & ((ctrl > 0.0) | ((m_qiju >= 1) & (m_qiju <= 25)))
        & (
            ((winner >= 90.0) & (touch_fail | (turn >= 18.0) | ((turn >= 12.0) & ((upper_shd >= 0.38) | (C < vwap)))))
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

    # ================= 图 2：真量资庄控 V9.8 =================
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
        normal_mb & vol_stable & (~touch_fail) & (scr <= 26.0) & (zj_flow > 0.0) & (zj_flow > ref(zj_flow, 1))
        & (net_flow >= 0.20) & (ref(winner, 1) >= 28.0) & (winner >= 45.0) & (winner <= 92.0) & (win_chg >= 8.0)
        & ((C > O) | zt) & vwap_hold & (vr5 >= 1.25) & (turn < 16.0) & (zt | (est_amt >= 100000000.0))
    )
    zj_gong_raw = (
        normal_mb & vol_stable & (~touch_fail) & (zj_flow >= 5.0) & (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (net_flow >= 0.30) & ((elasticity >= 0.60) | (vr5 >= 1.25)) & (pct >= 2.8) & (C > O) & vwap_hold
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 92.0) & (zt | (est_amt >= 120000000.0)) & (~zj_tu_raw)
    )
    zj_tui_raw = (
        normal_mb & vol_stable & (~touch_fail)
        & (count_cond((zj_flow > 0.0) & (zj_flow >= ref(zj_flow, 1)), 3) == 3)
        & (net_flow >= 0.15) & (scr <= 28.0) & (pct >= 0.5) & (pct <= 3.5) & (C >= O) & vwap_hold
        & (turn < 14.0) & (winner <= 92.0) & (zt | (est_amt >= 80000000.0)) & (~zj_tu_raw) & (~zj_gong_raw)
    )
    zj_xi_raw = (
        normal_mb & vol_stable & (~touch_fail) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 10.0)
        & (est_vol < ref(V, 1) * 0.85) & (net_flow >= -0.10) & (pct >= -3.5) & (pct <= 2.5)
        & ((C >= O) | (hold_rate >= 0.48)) & (turn < 15.0) & (winner <= 90.0) & (est_amt >= 70000000.0)
        & (~zj_tu_raw) & (~zj_gong_raw) & (~zj_tui_raw)
    )

    zj_tu = tdx_filter(zj_tu_raw, 5)
    zj_gong = tdx_filter(zj_gong_raw, 3) & (~zj_tu)
    zj_tui = tdx_filter(zj_tui_raw, 4) & (~(zj_tu | zj_gong))
    zj_xi = tdx_filter(zj_xi_raw, 3) & (~(zj_tu | zj_gong | zj_tui))
    zj_right = zj_tu | zj_gong | zj_tui | zj_xi
    zj_qi = tdx_filter(normal_mb & vol_stable & (~touch_fail) & zj_break & zj_in & zj_lock & (winner < 90.0), 8)
    zj_buy = zj_qi | zj_right
    zj_di = tdx_filter(
        normal_mb & (winner <= 30.0) & (llv(L, 5) <= llv(L, 20) * 1.03)
        & (zj_flow < 8.0) & (zj_flow > ref(zj_flow, 1))
        & ((ref(zj_flow, 1) <= ref(zj_flow, 2)) | ((llv(L, 5) <= llv(L, 20) * 1.02) & (llv(zj_flow, 5) > llv(zj_flow, 20) + 5.0)))
        & (net_flow >= 0.15) & ((C > O) | (hold_rate >= 0.55)),
        6,
    ) & (~zj_buy)

    zj_buyju = barslast(zj_qi | zj_tu | zj_gong)
    zj_top_div = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(zj_flow, 15) >= 18.0) & (zj_flow < hhv(zj_flow, 15) * 0.65) & (net_flow < 0.0) & ((C < vwap) | (C < O))
    zj_high_dump = (winner >= 90.0) & (touch_fail | ((turn >= 15.0) & (net_flow < 0.15)) | ((turn >= 12.0) & (net_flow < -0.20)))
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
    zj_good_zt = zt & (gain60 < 45.0) & (count_cond(zt, 5) <= 2) & (real_turn >= 2.0) & (real_turn <= 15.0) & (zj_flow > 0.0) & (scr <= 26.0)

    # ================= 图 4：RS 结构风控雷达 V9.8 =================
    pan_ratio = np.where(idx_valid & (idx_c > 0), C / np.maximum(idx_c, 0.001) * 1000.0, 1.0)
    hy_ratio = np.where(hy_valid & (hy_c > 0), C / np.maximum(hy_c, 0.001) * 1000.0, pan_ratio)
    rs_pan = (pan_ratio / np.maximum(np.nan_to_num(ma(pan_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    rs_hy = (hy_ratio / np.maximum(np.nan_to_num(ma(hy_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    ref_ic5 = ref(idx_c, 5)
    rs_pan5 = np.where(
        idx_valid & (np.nan_to_num(ref_ic5, nan=0.0) > 0),
        (C / np.maximum(np.nan_to_num(ref(C, 5), nan=1.0), 0.001) - idx_c / np.maximum(np.nan_to_num(ref_ic5, nan=1.0), 0.001)) * 100.0,
        0.0,
    )
    bb_w = 2.0 * rstd(C, 20)
    squeeze = bb_w <= 1.65 * atr20
    squeeze_bo = ref(count_cond(squeeze, 8) >= 4, 1) & (bb_w > ref(bb_w, 1)) & (C > ma20 + bb_w * 0.60) & (C > ref(hhv(H, 8), 1))
    rs_top_div = (
        normal_mb & (~zt) & (~touch_fail) & (hhv(H, 3) >= hhv(H, 15) * 0.99)
        & (hhv(rs_pan, 15) >= 5.0) & (rs_pan < hhv(rs_pan, 15) * 0.65)
        & (alpha_hy <= -1.0) & ((C < vwap) | (C < O))
    )
    rs_luo_raw = high_win_dump | rs_top_div
    rs_weak = normal_mb & (~zt) & (ref(rs_pan, 1) > 0.0) & cross(np.zeros(n), rs_pan) & (alpha_hy <= -1.5)
    good_zt = (
        zt & (gain60 < 45.0) & (count_cond(zt, 5) <= 2) & (real_turn >= 2.0) & (real_turn <= 15.0)
        & (lights >= 5) & (alpha_day >= 3.0) & (alpha_hy >= 0.0) & (~big_press) & (~mkt_freeze) & (~sys_crash) & (~stag3)
    )
    momentum_over = (
        ((C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) > 1.85)
        | ((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) > 3.0)
        | (H >= up_rail * 1.01)
        | (((C - ref_c1) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 2.2) & (~zt))
    )
    alert_raw = rs_luo_raw | (
        normal_mb & (~zt) & (~touch_fail) & (
            (vol_stable & (lights >= 4) & (
                (((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 3.5) & (vr5 >= 2.0) & ((C < O) | (upper_shd >= 0.40)))
                | ((gain60 >= 75.0) & (C < O))
            ))
            | ((C >= bbi) & (H >= hhv(H, 15)) & (diff > 0.0) & (diff < hhv(diff, 15) * 0.90))
        )
    )

    radar_clean = normal_mb & (H > L) & vol_stable & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~rs_luo_raw)
    tu_draft = (
        radar_clean & (~touch_sell) & (~reduce) & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & squeeze_bo & (alpha_day >= 1.0) & (alpha_hy >= 0.0) & (C > O) & vwap_hold
        & (pct >= 2.8) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.25) & (H < up_rail * 1.02)
    )
    tu_pass = tu_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    gong_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l2 & (~vol_hot) & (~big_press)
        & (pan_ratio >= hhv(pan_ratio, 20) * 0.995)
        & ((~hy_valid) | (hy_ratio >= hhv(hy_ratio, 20) * 0.995) | (alpha_hy >= 1.0))
        & (alpha_day >= 1.5) & (alpha_hy >= 0.5) & (rs_pan5 >= 2.0) & (C > O) & vwap_hold
        & (pct >= 2.8) & (pct <= 8.2) & (upper_shd < 0.35) & (vr5 >= 1.10) & (turn < 18.0)
        & (winner <= 92.0) & (H < up_rail * 1.02) & (~tu_pass)
    )
    gong_pass = gong_draft & liq15 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    tui_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l1 & l2 & (~vol_hot) & (rs_pan > 0.0) & (rs_hy >= 0.0)
        & (count_cond(rs_pan > ref(rs_pan, 1), 3) == 3) & (count_cond(rs_hy >= ref(rs_hy, 1), 2) == 2)
        & (rs_pan5 >= 2.5) & (C >= O) & vwap_hold & (pct >= 0.5) & (pct <= 3.5) & (upper_shd < 0.35)
        & (turn < 13.0) & (winner <= 92.0) & (H < up_rail * 1.01) & (~tu_pass) & (~gong_pass)
    )
    tui_pass = tui_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    anti_fall = (
        (((idx_pct <= 0.2) | (hy_pct <= 0.2)) & (alpha_day >= 0.8) & (alpha_hy >= 0.5))
        | ((rs_pan > 0.0) & (rs_pan >= ma(rs_pan, 5)) & (est_vol < ref(V, 1) * 0.85))
    )
    xi_draft = (
        radar_clean & (~touch_sell) & l2 & (~vol_hot) & (~big_press) & (rs_pan5 >= 1.5) & anti_fall
        & (turn < 15.0) & (winner <= 90.0) & ((C >= O) | (hold_rate >= 0.52)) & (pct >= -3.0) & (pct <= 2.8)
        & (~tu_pass) & (~gong_pass) & (~tui_pass)
    )
    xi_pass = xi_draft & liq08 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.75)

    rs_tu = tdx_filter(tu_pass, 5)
    rs_gong = tdx_filter(gong_pass, 3) & (~rs_tu)
    rs_tui = tdx_filter(tui_pass, 4) & (~(rs_tu | rs_gong))
    rs_xi = tdx_filter(xi_pass, 3) & (~(rs_tu | rs_gong | rs_tui))
    rs_right = rs_tu | rs_gong | rs_tui | rs_xi
    rs_qi = tdx_filter(
        radar_clean & liq06 & (~low_price_mine) & (count_cond(rs_pan < 0.0, 15) >= 6)
        & (rs_pan > ref(rs_pan, 1)) & (cross(rs_pan, np.zeros(n)) | (rs_pan5 >= 2.5))
        & (alpha_day >= 1.0) & (alpha_hy >= 0.0) & (C > O) & vwap_hold & (pct >= 1.8)
        & solid_yang & (vr5 >= 1.15) & (turn < 18.0) & (winner < 88.0) & (H < up_rail * 1.02),
        8,
    )
    rs_di = tdx_filter(
        normal_mb & (H > L) & (~brk) & (~nuke) & (~bad_bomb) & (winner <= 35.0)
        & (llv(L, 5) <= llv(L, 20) * 1.03) & (rs_pan < 0.0) & (rs_pan > ref(rs_pan, 1))
        & ((llv(rs_pan, 5) > llv(rs_pan, 20) + 1.5) | ((alpha_day >= 1.0) & (alpha_hy >= 0.5)))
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

    # ================= 先算 36 状态码与价位 =================
    i = n - 1
    trend_ok = bool(
        normal_mb[i] and l1[i] and l2[i] and liq10[i] and (not low_price_mine[i])
        and (not mkt_freeze[i]) and (not brk[i]) and (not nuke[i])
        and (not bad_bomb[i]) and (not mine_all[i]) and (not bleed[i])
    )
    eff_bo = bool(
        intraday_obs and trend_ok and vol_stable[i] and (C[i] > today_res[i]) and vwap_hold[i]
        and (vr5[i] >= 1.20) and (turn[i] < 18.0) and (upper_shd[i] < 0.32) and (pct[i] <= 7.8)
        and (not zt[i]) and (not touch_fail[i]) and (not big_press[i]) and (not momentum_over[i])
        and (alpha_day[i] >= 0.5) and (alpha_hy[i] >= 0.0)
    )
    near_res = bool(
        normal_mb[i] and (not zt[i]) and (not touch_fail[i])
        and (today_res[i] * 0.985 <= C[i] <= today_res[i] * 1.008)
        and vwap_hold[i] and (not touch_sell[i]) and (not eff_bo)
    )
    weak_reason = (
        "破BBI趋势坏" if not l2[i] else (
            "破5线盘口弱" if C[i] < ma5[i] else (
                "压均价下抛压重" if not vwap_hold[i] else (
                    "明显跑输板块偏弱" if alpha_hy[i] < -1.5 else "缺超额资金推动"
                )
            )
        )
    )
    has_draft = bool(tu_draft[i] or gong_draft[i] or tui_draft[i] or xi_draft[i])
    liq_short = bool(
        (tu_draft[i] and not liq10[i])
        or (gong_draft[i] and not liq15[i])
        or (tui_draft[i] and not liq10[i])
        or (xi_draft[i] and not liq08[i])
    )
    prev_plan = bool(rs_tu[i - 1] or rs_gong[i - 1] or rs_tui[i - 1] or rs_xi[i - 1] or rs_qi[i - 1]) if i > 0 else False

    def_code = (
        1 if brk[i] else 2 if nuke[i] else 3 if bad_bomb[i] else 4 if ho_brk[i] else
        5 if fake_bo[i] else 6 if mine_core[i] else 7 if stag3[i] else 8 if bleed[i] else
        9 if good_bomb[i] else 36 if good_zt[i] else 10 if zt[i] else 11 if touch_sell[i] else
        12 if (near_res and not rs_qi[i]) else 13 if (rs_che_raw[i] and not rs_xi[i]) else
        14 if (alert_raw[i] and not rs_tu[i]) else 0
    )
    disc_code = (
        15 if ((low_price_mine[i] and has_draft) or liq_short) else
        16 if (mkt_freeze[i] and has_draft) else
        17 if (sys_crash[i] and (has_draft or eff_bo)) else
        18 if (early_ban and (prev_plan or (lights[i] >= 5 and vwap_hold[i]))) else
        19 if ((tu_draft[i] and rr[i] < 0.85) or (gong_draft[i] and rr[i] < 0.85) or (tui_draft[i] and rr[i] < 0.85) or (xi_draft[i] and rr[i] < 0.75)) else
        20 if (intraday_obs and (rs_tu[i] or rs_gong[i] or rs_tui[i] or rs_qi[i]) and not eff_bo) else
        0
    )
    off_code = (
        21 if eff_bo else 33 if rs_tu[i] else 22 if rs_gong[i] else 23 if rs_tui[i] else
        24 if (rs_xi[i] and intraday_obs) else 25 if rs_xi[i] else 34 if rs_qi[i] else 0
    )
    norm_code = (
        35 if rs_di[i] else 26 if not l2[i] else 27 if not l1[i] else 28 if big_press[i] else
        29 if momentum_over[i] else 30 if (squeeze[i] and l1[i] and l2[i]) else 31 if trend_ok else 32
    )
    status_code = 0 if not normal_mb[i] else (
        def_code if def_code > 0 else (
            disc_code if disc_code > 0 else (
                off_code if off_code > 0 else norm_code
            )
        )
    )

    # ================= 第一道闸：全套保守严选（0红线 + 三赛道分灯 + 3日阶梯共振） =================
    rr_now = safe_val(rr[i], 0.0)
    win_now = safe_val(winner[i], 50.0)
    scr_now = safe_val(scr[i], 30.0)
    pct_now = safe_val(pct[i], 0.0)
    turn_now = safe_val(real_turn[i] if zt[i] else turn[i], 0.0)
    amt_now = safe_val(est_amt[i], 0.0)
    ahy_now = safe_val(alpha_hy[i], 0.0)
    aday_now = safe_val(alpha_day[i], 0.0)
    ushd_now = safe_val(upper_shd[i], 0.0)
    nf_now = safe_val(net_flow[i], 0.0)
    ln = int(lights[i])

    # 通用一票否决红线
    veto_reasons = []
    if not normal_mb[i] or low_price_mine[i]:
        veto_reasons.append("非主板/低价股")
    if (
        brk[i] or nuke[i] or touch_fail[i] or mine_all[i] or bleed[i] or touch_sell[i]
        or high_win_dump[i] or m_luo[i] or m_che[i] or zj_luo[i] or zj_po[i] or zj_che[i]
        or zj_blue[i] or rs_luo_raw[i] or (status_code in V98_RISK_CODES)
    ):
        veto_reasons.append("触发结构风控/排雷柱")
    if not vwap_hold[i]:
        veto_reasons.append("跌破分时均价线")
    if (not good_zt[i]) and (pct_now >= 7.5):
        veto_reasons.append("当日涨幅过高禁追")
    if (not good_zt[i]) and (win_now >= 90.0):
        veto_reasons.append("获利盘过高(>=90%)")
    if rr_now < 0.95:
        veto_reasons.append(f"盈亏比不足({rr_now:.2f})")

    strict_tech_pass = False
    track = ""
    pool = None
    hit_cnt = 0
    pure_mz = False
    hit_word = ""
    hit_charts = []
    resonance_desc = ""
    reject_reason = veto_reasons[0] if veto_reasons else ""

    if not veto_reasons:
        # 1) 赛道三：右侧进攻（突 / 攻 / 推 / 优质强板）
        t3_c1 = bool(m_tu[i] or m_gong[i] or m_tui[i] or good_zt[i])
        t3_c2 = bool(zj_tu[i] or zj_gong[i] or zj_tui[i] or zj_good_zt[i])
        t3_c4 = bool(rs_tu[i] or rs_gong[i] or rs_tui[i] or good_zt[i])
        t3_today_any = t3_c1 or t3_c2 or t3_c4

        if t3_today_any and (pick_3_active or pick_2_active):
            # 同日多图或 3 日阶梯共振（近 3 天 >=2 张图亮启/突/攻/推）
            r3_c1 = _any_win(m_tu | m_gong | m_tui | m_qi | good_zt, i, 3)
            r3_c2 = _any_win(zj_tu | zj_gong | zj_tui | zj_qi | zj_good_zt, i, 3)
            r3_c4 = _any_win(rs_tu | rs_gong | rs_tui | rs_qi | good_zt, i, 3)
            t3_charts = []
            if r3_c1:
                t3_charts.append("主图")
            if r3_c2:
                t3_charts.append("资金")
            if r3_c4:
                t3_charts.append("RS雷达")

            same_day_cnt = int(t3_c1) + int(t3_c2) + int(t3_c4)
            t3_cnt = max(same_day_cnt, len(t3_charts))
            t3_word = "板" if good_zt[i] else ("突" if (m_tu[i] or zj_tu[i] or rs_tu[i]) else ("攻" if (m_gong[i] or zj_gong[i] or rs_gong[i]) else "推"))

            t3_fails = []
            if mkt_freeze[i] or sys_crash[i]:
                t3_fails.append("大盘冰点/急跌禁右侧")
            if ln < 5:
                t3_fails.append(f"右侧需5~6灯(现{ln}灯)")
            if (hy_valid[i] and ahy_now < 0.0) or ((not hy_valid[i]) and aday_now < 1.0):
                t3_fails.append("跑输板块/大盘")
            if rr_now < 1.2:
                t3_fails.append(f"右侧盈亏比<1.2({rr_now:.2f})")
            if scr_now > 25.0:
                t3_fails.append(f"筹码偏散({scr_now:.1f})")
            if (not good_zt[i]) and win_now > 85.0:
                t3_fails.append(f"获利盘偏高({win_now:.0f}%)")
            if (not good_zt[i]) and (turn_now < 2.0 or turn_now > 14.0):
                t3_fails.append(f"换手不健康({turn_now:.1f}%)")
            if (not zt[i]) and (ushd_now >= 0.35 or nf_now < 0.05):
                t3_fails.append("上影/盘口承接弱")
            if status_code not in {20, 21, 22, 23, 33, 36}:
                t3_fails.append(f"雷达状态未达买点(码{status_code})")
            if t3_cnt < 2:
                t3_fails.append("仅单图孤立信号")
            if not ((t3_cnt >= 3 and pick_3_active) or (t3_cnt == 2 and pick_2_active)):
                t3_fails.append("未勾选对应共振档位")

            if not t3_fails:
                strict_tech_pass = True
                track = "右侧进攻"
                pool = "ACTIVE"
                hit_cnt = t3_cnt
                hit_word = t3_word
                hit_charts = t3_charts
                pure_mz = (t3_cnt >= 3) or bool(hy_valid[i])
                resonance_desc = "同日多图" if same_day_cnt >= 2 else "3日阶梯共振"
            elif not reject_reason:
                reject_reason = t3_fails[0]

        # 2) 赛道二：趋势回踩（吸，豁免3灯缩量与6灯KDJ）
        t2_c1, t2_c2, t2_c4 = bool(m_xi[i]), bool(zj_xi[i]), bool(rs_xi[i])
        if (not strict_tech_pass) and (t2_c1 or t2_c2 or t2_c4) and (pick_3_active or pick_2_active):
            r2_c1 = t2_c1 or _any_win(m_tu | m_gong | m_tui | m_qi, i - 1, 2) if i > 0 else t2_c1
            r2_c2 = t2_c2 or _any_win(zj_tu | zj_gong | zj_tui | zj_qi, i - 1, 2) if i > 0 else t2_c2
            r2_c4 = t2_c4 or _any_win(rs_tu | rs_gong | rs_tui | rs_qi, i - 1, 2) if i > 0 else t2_c4
            t2_charts = []
            if r2_c1:
                t2_charts.append("主图")
            if r2_c2:
                t2_charts.append("资金")
            if r2_c4:
                t2_charts.append("RS雷达")

            same_day_cnt = int(t2_c1) + int(t2_c2) + int(t2_c4)
            t2_cnt = max(same_day_cnt, len(t2_charts))

            t2_fails = []
            if mkt_freeze[i] or sys_crash[i]:
                t2_fails.append("大盘冰点/急跌暂缓低吸")
            if not (l1[i] and l2[i] and l4[i]):
                t2_fails.append("回踩缺1/2/4必亮灯")
            if rr_now < 1.0:
                t2_fails.append(f"回踩盈亏比<1.0({rr_now:.2f})")
            if scr_now > 26.0:
                t2_fails.append(f"筹码偏散({scr_now:.1f})")
            if win_now > 85.0:
                t2_fails.append(f"获利盘偏高({win_now:.0f}%)")
            if ushd_now >= 0.40:
                t2_fails.append("上影过长抛压重")
            if t2_cnt < 2:
                t2_fails.append("仅单图回踩无前序配合")
            if not ((t2_cnt >= 3 and pick_3_active) or (t2_cnt == 2 and pick_2_active)):
                t2_fails.append("未勾选对应共振档位")

            if not t2_fails:
                strict_tech_pass = True
                track = "趋势回踩"
                pool = "ACTIVE"
                hit_cnt = t2_cnt
                hit_word = "吸"
                hit_charts = t2_charts
                pure_mz = (t2_cnt >= 3) or bool(hy_valid[i])
                resonance_desc = "同日回踩" if same_day_cnt >= 2 else "突破后缩量接力"
            elif not reject_reason:
                reject_reason = t2_fails[0]

        # 3) 赛道一 A：底部首启（启，豁免1灯60线与3灯1亿）
        t1q_c1, t1q_c2, t1q_c4 = bool(m_qi[i]), bool(zj_qi[i]), bool(rs_qi[i])
        if (not strict_tech_pass) and (t1q_c1 or t1q_c2 or t1q_c4) and (pick_3_active or pick_2_active):
            r1_c1 = t1q_c1 or (_any_win(m_di, i - 1, 2) if i > 0 else False)
            r1_c2 = t1q_c2 or (_any_win(zj_di, i - 1, 2) if i > 0 else False)
            r1_c4 = t1q_c4 or (_any_win(rs_di, i - 1, 2) if i > 0 else False)
            t1_charts = []
            if r1_c1:
                t1_charts.append("主图")
            if r1_c2:
                t1_charts.append("资金")
            if r1_c4:
                t1_charts.append("RS雷达")

            same_day_cnt = int(t1q_c1) + int(t1q_c2) + int(t1q_c4)
            t1_cnt = max(same_day_cnt, len(t1_charts))

            t1_fails = []
            if not (l4[i] and (l5[i] or l6[i])):
                t1_fails.append("底部启需4灯+5/6灯亮")
            if win_now > 45.0:
                t1_fails.append(f"非真低位(获利{win_now:.0f}%>45%)")
            if (not zt[i]) and amt_now < 60000000.0:
                t1_fails.append("成交额不足6000万")
            if ushd_now >= 0.35 or nf_now < 0.05:
                t1_fails.append("盘口承接不够扎实")
            if t1_cnt < 2:
                t1_fails.append("仅单图启动无底部共振")
            if not ((t1_cnt >= 3 and pick_3_active) or (t1_cnt == 2 and pick_2_active)):
                t1_fails.append("未勾选对应共振档位")

            if not t1_fails:
                strict_tech_pass = True
                track = "底部首启"
                pool = "ACTIVE"
                hit_cnt = t1_cnt
                hit_word = "启"
                hit_charts = t1_charts
                pure_mz = (t1_cnt >= 3) or bool(hy_valid[i])
                resonance_desc = "同日首启" if same_day_cnt >= 2 else "底→启阶梯启动"
            elif not reject_reason:
                reject_reason = t1_fails[0]

        # 4) 赛道一 B：底部暗吸（底，严格要求同日2~3图同底，受底开关控制）
        t1d_c1, t1d_c2, t1d_c4 = bool(m_di[i]), bool(zj_di[i]), bool(rs_di[i])
        if (not strict_tech_pass) and (t1d_c1 or t1d_c2 or t1d_c4) and (pick_3_di or pick_2_di):
            d_charts = []
            if t1d_c1:
                d_charts.append("主图")
            if t1d_c2:
                d_charts.append("资金")
            if t1d_c4:
                d_charts.append("RS雷达")
            d_cnt = len(d_charts)

            td_fails = []
            if d_cnt < 2:
                td_fails.append("仅单图见底")
            if not (l4[i] and (l5[i] or l6[i])):
                td_fails.append("底部需4灯+5/6灯止跌")
            if win_now > 35.0:
                td_fails.append(f"获利盘>35%({win_now:.0f}%)")
            if (not zt[i]) and amt_now < 40000000.0:
                td_fails.append("成交额不足4000万")
            if ushd_now >= 0.40:
                td_fails.append("上影线过长")
            if not ((d_cnt >= 3 and pick_3_di) or (d_cnt == 2 and pick_2_di)):
                td_fails.append("未勾选对应底部档位")

            if not td_fails:
                strict_tech_pass = True
                track = "底部反转"
                pool = "DI"
                hit_cnt = d_cnt
                hit_word = "底"
                hit_charts = d_charts
                pure_mz = (d_cnt >= 3) or bool(hy_valid[i])
                resonance_desc = "同日多图筑底"
            elif not reject_reason:
                reject_reason = td_fails[0]

        if (not strict_tech_pass) and (not reject_reason):
            reject_reason = "未触发三赛道共振买点"

    # 选股模式：未 100% 通过第一道严选闸的，直接淘汰不返回
    if (not strict_tech_pass) and (not force_detail):
        return None
    if pool is None:
        pool = "DIAG"

    # ================= 仓位与价位计算 =================
    env_k = (
        (0.7 if rs_qi[i] else 0.0) if (mkt_freeze[i] or sys_crash[i]) else (
            0.85 if (mkt_diverge[i] and rs_pan[i] > 0 and rs_hy[i] >= 0) else (
                0.65 if mkt_diverge[i] else 1.0
            )
        )
    )
    base_pos = (
        30.0 if (rs_gong[i] or eff_bo) else (
            25.0 if (rs_tu[i] or rs_xi[i]) else (
                20.0 if rs_tui[i] else (
                    15.0 if (rs_qi[i] or status_code == 36 or track in ("底部首启", "趋势回踩")) else (
                        10.0 if track == "底部反转" else 0.0
                    )
                )
            )
        )
    )
    rr_k = 1.1 if rr_now >= 2.0 else (0.75 if rr_now < 1.2 else 1.0)
    raw_pos = min(base_pos * env_k * rr_k, 1.5 / max(safe_val(stop_dist[i], 4.0), 0.1) * 100.0) * (
        0.5 if status_code == 24 else (0.7 if status_code == 21 else 1.0)
    )
    if (not strict_tech_pass) and (status_code not in V98_BUY_CODES or base_pos == 0):
        pos_pct = 0
    else:
        floor_pos = 10 if (strict_tech_pass or status_code == 36) else 0
        cap_pos = 25 if track == "右侧进攻" else (20 if track == "趋势回踩" else (15 if track == "底部首启" else 10))
        pos_pct = int(min(max(int(raw_pos // 5) * 5, floor_pos), cap_pos))

    struct_sell = min(today_res[i], up_rail[i]) if up_rail[i] > C[i] * 1.015 else today_res[i]
    price_xi = (
        (min(C[i], max(today_def[i], min(ma5[i], vwap[i]))) if is_live_intraday else min(C[i], max(tom_def[i], ma5[i])))
        if (trend_ok or rs_right[i] or strict_tech_pass) else 0.0
    )
    price_bo = (today_res[i] if is_live_intraday else tom_res[i]) if (trend_ok or rs_right[i] or strict_tech_pass) else 0.0
    if zt[i]:
        price_sell = zt_price[i]
    elif C[i] < vwap[i]:
        price_sell = vwap[i]
    elif C[i] >= today_res[i]:
        cand_hi = min(tom_res[i], up_rail[i]) if up_rail[i] > C[i] * 1.015 else tom_res[i]
        price_sell = min(zt_price[i], max(today_res[i] + atr_y[i] * 1.2, cand_hi))
    else:
        price_sell = min(zt_price[i], struct_sell)
    price_stop = L[i] if (status_code == 34 or track in ("底部首启", "底部反转")) else (today_def_final[i] if is_live_intraday else tom_def[i])

    # 图 1~4 大白话指令
    c1_risk = bool(
        (brk[i] or nuke[i] or touch_fail[i] or mine_all[i] or bleed[i] or touch_sell[i]
         or reduce[i] or high_win_dump[i] or m_luo[i] or m_che[i])
        and (not zt[i]) and (not (m_right[i] or m_qi[i]))
    )
    if good_zt[i]:
        c1_cmd = "指令:【强板】低位优质首/二板(可排/次日接)"
    elif zt[i]:
        c1_cmd = "指令:【高位/弱板】持仓格局(空仓慎追)"
    elif m_right[i] and m_qi[i]:
        c1_cmd = "指令:【共振】底部启动+右侧突破"
    elif m_tu[i]:
        c1_cmd = "指令:【突】低位平台首破"
    elif m_gong[i]:
        c1_cmd = "指令:【攻】强势突破"
    elif m_tui[i]:
        c1_cmd = "指令:【推】连阳推升"
    elif m_xi[i]:
        c1_cmd = "指令:【吸】缩量回踩"
    elif m_qi[i]:
        c1_cmd = "指令:【启】底部启动(破今低撤)"
    elif m_luo[i]:
        c1_cmd = "指令:【落】高位派发/退潮止盈"
    elif m_che[i]:
        c1_cmd = "指令:【撤】假启动触发止损"
    elif c1_risk:
        c1_cmd = "指令:【避险/兑现】触发风控看雷达"
    elif m_di[i]:
        c1_cmd = "指令:【底】低位衰竭观察(等启)"
    elif C[i] >= bbi[i]:
        c1_cmd = "指令:【持股】守止盈/生命线"
    else:
        c1_cmd = "指令:【空仓观望】弱势区"

    z_state = (
        "红柱加速流入｜" if (zj_flow[i] >= 0 and zj_flow[i] >= zj_flow[i - 1]) else (
            "黄柱流入减速｜" if zj_flow[i] >= 0 else (
                "青柱水下暗吸｜" if zj_flow[i] > zj_flow[i - 1] else "蓝柱持续流出｜"
            )
        )
    )
    s_state = "筹码高度锁仓" if scr_now <= 15 else ("筹码较集中" if scr_now <= 24 else "筹码较分散")
    e_state = (
        "(轻筹易拉)" if (elasticity[i] >= 0.65 and pct_now >= 2.5) else (
            "(高换对倒)" if (turn_now >= 18 and nf_now < 0.15) else ""
        )
    )
    c2_top = z_state + s_state + e_state

    if not normal_mb[i]:
        c2_bot = "非沪深主板或次新股,不适用本套资金模型"
    elif zj_good_zt[i]:
        c2_bot = "资金结论:【强板锁仓】低位筹码健康!可排板或次日接力"
    elif zt[i]:
        c2_bot = "资金结论:高位/爆量涨停!持仓格局防炸,空仓切勿盲追"
    elif zj_qi[i] and zj_right[i]:
        c2_bot = "资金结论:【共振】破冰点火+右侧穿峰强攻!主力主升"
    elif zj_qi[i]:
        c2_bot = "资金结论:【启】真资破冰点火!配合主图/六灯可做"
    elif zj_tu[i]:
        c2_bot = "资金结论:【突】放量穿筹码峰解放!真资突破信号"
    elif zj_gong[i]:
        c2_bot = "资金结论:【攻】高弹性锁仓强攻!主力真金主升"
    elif zj_tui[i]:
        c2_bot = "资金结论:【推】资金连红递增推升!筹码稳步上移"
    elif zj_xi[i]:
        c2_bot = "资金结论:【吸】缩量洗盘资金未出!健康锁仓回踩"
    elif zj_po[i]:
        c2_bot = "资金结论:【破】资金放量破零轴转空!坚决清仓避险"
    elif zj_luo[i]:
        c2_bot = "资金结论:【落】资金偷跑/高位派发!逢高分批落袋"
    elif zj_che[i]:
        c2_bot = "资金结论:【撤】资金断流或破买低!短线假启快撤"
    elif zj_di[i]:
        c2_bot = "资金结论:【底】低位暗吸现底背离,先盯盘等【启】"
    elif zj_top_div[i] or zj_high_dump[i]:
        c2_bot = "资金结论:获利盘松动/暗中出货,别追高防砸盘"
    elif zj_flow[i] >= 0 and zj_flow[i] >= zj_flow[i - 1] and nf_now >= 0:
        c2_bot = "资金结论:主力持续净流入,资金面健康持股为主"
    elif zj_flow[i] >= 0 and zj_flow[i] >= zj_flow[i - 1]:
        c2_bot = "资金结论:虽处红柱但今日盘口分歧,切勿盲目追"
    elif zj_flow[i] >= 0:
        c2_bot = "资金结论:红转黄流入减速,防冲高回落先控仓"
    elif zj_flow[i] > zj_flow[i - 1]:
        c2_bot = "资金结论:水下青柱暗吸试探,未翻红前先观望"
    else:
        c2_bot = "资金结论:蓝柱持续净流出,弱势抽血期管住手"

    l3_txt = "3量能亮" if l3[i] else ("3量能缩" if vol_shrink[i] else ("3量能热" if vol_hot[i] else "3量能冷"))
    c3_top = (
        f"{'1大势亮' if l1[i] else '1大势灭'} {'2多空亮' if l2[i] else '2多空灭'} {l3_txt} "
        f"{'4承接亮' if l4[i] else '4承接灭'} {'5动能亮' if l5[i] else '5动能灭'} {'6拐点亮' if l6[i] else '6拐点灭'}"
    )
    prev_ln = int(lights[i - 1]) if i > 0 else 0
    if not normal_mb[i]:
        c3_suffix = "非沪深主板/次新股不适用"
    elif ln == 6 and prev_ln < 6:
        c3_suffix = "首日六灯全亮转强!优先看雷达买点"
    elif ln == 6:
        c3_suffix = "持续六灯全亮多头强!持股守防线勿追高"
    elif ln == 5:
        c3_suffix = "五灯达标偏强!配合同字共振可做"
    elif ln == 4:
        c3_suffix = "四灯震荡分化!底部/回踩看专属灯豁免"
    elif ln == 3:
        c3_suffix = "三灯多空胶着!仅底部反转看4+5/6灯"
    else:
        c3_suffix = "两灯及以下弱势区!坚决管住手"
    c3_bot = f"{ln}亮{6 - ln}灭｜{c3_suffix}"

    loss_tag = "[亏查F10]" if q.get("is_loss") else ""
    s_jun = f"{vwap[i]:.2f}"
    s_xi = f"{price_xi:.2f}"
    s_tu = f"{today_res[i]:.2f}"
    s_pao = f"{price_sell:.2f}"
    s_fang = f"{price_stop:.2f}"
    s_mya = f"{tom_res[i]:.2f}"
    s_mfang = f"{tom_def[i]:.2f}"
    s_low = f"{L[i]:.2f}"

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
        10: "高位/弱板不追｜持仓封死格局,炸板破均价立刻走",
        11: f"今天不买(卖半)｜撞压{s_tu}回落先卖半,破{s_jun}清",
        12: f"今天不追｜顶压{s_tu},持仓破{s_jun}卖半",
        13: f"今天不买(撤退)｜{weak_reason},先减半破{s_fang}清",
        14: f"今天不买(落袋)｜高获利派发/RS背离,冲{s_pao}卖半破{s_jun}清",
        15: "今天不买｜股价<2.2或成交额不足,冷门放弃",
        16: "今天不买｜大盘缩量冰点期,空仓休息",
        17: f"今天慎买｜大盘/板块急跌防补跌!持仓破{s_fang}清",
        18: (
            "昨预案作废｜高开太猛严禁追!破均价先卖" if (prev_plan and open_pct[i] >= 3.5) else (
                "昨预案作废｜低开走弱严禁接!破防守快走" if (prev_plan and open_pct[i] <= -2.5) else
                f"10点前不买｜持仓冲{s_pao}抛半,破{s_fang}清"
            )
        ),
        19: f"今天不买｜离{tom_res_name}{s_mya}太近,赚少亏多不做",
        20: f"今天等14:30买｜守{s_jun}买{pos_pct}%｜破{s_fang}清",
        21: f"今天能买(双强破{pos_pct}%)｜踩{s_tu}跟｜冲{s_pao}抛半",
        22: f"今天能买(龙头攻{pos_pct}%)｜RS新高{s_jun}上买{loss_tag}｜抛{s_pao}",
        23: f"今天能买(抱团推{pos_pct}%)｜RS爬坡{s_jun}上买{loss_tag}｜防{s_fang}",
        24: f"今天抗跌试半({pos_pct}%)｜{s_xi}吸｜破{s_fang}清",
        25: f"今天抗跌低吸({pos_pct}%)｜踩{s_xi}吸{loss_tag}｜防{s_fang}",
        26: f"今天不买｜破BBI趋势坏,持仓反抽{s_pao}减/清",
        27: f"今天不买｜压60线{ma60[i]:.2f}下｜卖:冲{s_pao}抛破{s_fang}清",
        28: f"今天不买｜紧贴{tom_res_name}{s_mya},冲{s_pao}先卖半",
        29: f"今天不追｜触上轨/离5线远!冲{s_pao}卖半破{s_fang}清",
        30: f"波动率挤压蓄势｜盯放量过{s_tu}跟｜破{s_fang}清",
        31: (
            f"跑输板块属跟风｜勿追高!持仓守{s_fang}防分歧" if ahy_now < 0 else
            f"趋势健康·勿追｜踩{s_xi}吸或过{s_tu}跟｜破{s_fang}清"
        ),
        32: f"今天不买｜{weak_reason},持仓破{s_fang}清",
        33: f"今天能买(挤压突{pos_pct}%)｜{s_jun}上买{loss_tag}｜抛{s_pao}",
        34: f"今天可试(独立启{pos_pct}%)｜超额反转{loss_tag}｜破今低{s_low}撤",
        35: "今日观察(RS底)｜先于大盘/板块止跌,结合老王暗吸轻试",
        36: f"强板可排({pos_pct}%)｜低位健康封板可排/回封跟,破均撤",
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
        10: f"明日[防兑现]:空仓勿盲追!高开破均价兑现,不破守{s_mfang}",
        11: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        12: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        13: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        14: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        15: "明日[待确认]:大盘冰点或太冷门,明天继续空仓观望",
        16: "明日[待确认]:大盘冰点或太冷门,明天继续空仓观望",
        17: f"明日[待确认]:板块大跌防补跌!明企稳过{s_mya}再看,破{s_mfang}走",
        18: f"盘中预案:10点后看承接!过{s_tu}放量跟,破{s_fang}立刻清",
        19: f"明日[待确认]:卡{tom_res_name}{s_mya},明放量过再买,破{s_mfang}清",
        20: f"盘中预案:14:30守均{s_jun}买{pos_pct}%｜破{s_fang}清",
        21: f"明日[领涨延续]:平~+2%买{pos_pct}%｜高开>3.5%不追｜破{s_mfang}弃",
        22: f"明日[领涨延续]:平~+2%买{pos_pct}%｜高开>3.5%不追｜破{s_mfang}弃",
        23: f"明日[抱团延续]:慢牛平开买{pos_pct}%｜急拉>4%不追｜破{s_mfang}弃",
        24: f"明日[抗跌待认]:不破今低+强于板块低吸{pos_pct}%｜破{s_mfang}放弃",
        25: f"明日[抗跌待认]:不破今低+强于板块低吸{pos_pct}%｜破{s_mfang}放弃",
        26: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        27: f"明日[待确认]:站稳60线{ma60[i]:.2f}前不买!持仓破{s_mfang}必清",
        28: f"明日[待确认]:卡{tom_res_name}{s_mya},明放量过再买,破{s_mfang}清",
        29: f"明日[分歧震荡]:不追高!持仓冲{s_pao}分批卖,空仓等踩5线",
        30: f"明日[变盘在即]:弹簧已压紧!放量破{s_mya}直接跟,破{s_mfang}弃",
        31: (
            f"明日[防补跌]:今日跑输板块,明看分歧能否抗跌,破{s_mfang}清" if ahy_now < 0 else
            f"明日[待确认]:放量站稳{tom_res_name}{s_mya}可跟,持仓破{s_mfang}清"
        ),
        32: f"明日[待确认]:多看少动!明过{s_mya}转强,破{s_mfang}清",
        33: f"明日[领涨延续]:平~+2%买{pos_pct}%｜高开>3.5%不追｜破{s_mfang}弃",
        34: f"明日[独立反转]:不破{s_low}且强于板块轻试{pos_pct}%｜破{s_low}必撤",
        35: f"明日[底部反转]:守今低{s_low}试错，放量出【启】再加仓",
        36: f"明日[强板接力]:平~+3%承接强可轻追｜高开>6%不追｜防{s_mfang}",
    }

    w = min(75, n)
    st = n - w
    c1_marks, c2_marks, c4_pos_bars, c4_neg_bars = [], [], [], []
    c2_bars = []
    l_rows = [[] for _ in range(6)]

    for k in range(st, n):
        idx_k = k - st
        for flag, lbl, col, pos in [
            (m_tu[k], "突", "#0088ff", "low"), (m_gong[k], "攻", "#ff3b30", "low"),
            (m_tui[k], "推", "#00e5ff", "low"), (m_xi[k], "吸", "#ffd60a", "low"),
            (m_qi[k], "启", "#ff2df7", "low"), (m_di[k], "底", "#ffd60a", "low"),
            (m_luo[k], "落", "#ff4dff", "high"), (m_che[k], "撤", "#00d966", "high"),
            (m_po[k], "破", "#00b34d", "high"),
        ]:
            if flag:
                c1_marks.append([idx_k, clean_num(L[k] * 0.985 if pos == "low" else H[k] * 1.015), lbl, col, pos])

        zf = float(zj_flow[k])
        zf_p = float(zj_flow[k - 1]) if k > 0 else zf
        zcol = "#ff3b30" if (zf >= 0 and zf >= zf_p) else ("#ffd60a" if zf >= 0 else ("#00e5ff" if zf > zf_p else "#2f7cff"))
        c2_bars.append({"value": clean_num(zf, 1), "itemStyle": {"color": zcol}})

        for flag, lbl, col, side in [
            (zj_tu[k], "突", "#0088ff", 1), (zj_gong[k], "攻", "#ff3b30", 1),
            (zj_tui[k], "推", "#00e5ff", 1), (zj_xi[k], "吸", "#ffd60a", 1),
            (zj_qi[k], "启", "#ff2df7", 1), (zj_luo[k], "落", "#ff4dff", 1),
            (zj_po[k], "破", "#00d966", -1), (zj_che[k], "撤", "#00aa44", -1),
            (zj_di[k], "底", "#ffd60a", -1),
        ]:
            if flag:
                yv = max(zf, 0) + 6 if side > 0 else min(zf, 0) - 6
                c2_marks.append([idx_k, clean_num(yv, 1), lbl, col])

        l3c = "#ff3b30" if l3[k] else ("#00e5ff" if vol_shrink[k] else ("#ffd60a" if vol_hot[k] else "#555555"))
        row_cols = [
            "#ff3b30" if l1[k] else "#00a844", "#ff3b30" if l2[k] else "#00a844",
            l3c, "#ff3b30" if l4[k] else "#00a844",
            "#ff3b30" if l5[k] else "#00a844", "#ff3b30" if l6[k] else "#00a844",
        ]
        for r_i in range(6):
            l_rows[r_i].append(row_cols[r_i])

        p_val, p_lbl, p_col = 0, "", "#444"
        if rs_tu[k]:
            p_val, p_lbl, p_col = 4.8, "突", "#0088ff"
        elif rs_gong[k]:
            p_val, p_lbl, p_col = 5.2, "攻", "#ff453a"
        elif rs_tui[k]:
            p_val, p_lbl, p_col = 4.2, "推", "#ffd60a"
        elif rs_xi[k]:
            p_val, p_lbl, p_col = 3.5, "吸", "#00e5ff"
        elif rs_qi[k]:
            p_val, p_lbl, p_col = 4.6, "启", "#ff2df7"
        elif rs_di[k]:
            p_val, p_lbl, p_col = 2.6, "底", "#ffd60a"
        if rs_qi[k] and rs_right[k]:
            p_lbl = p_lbl + "启"
        c4_pos_bars.append({"value": p_val, "lbl": p_lbl, "itemStyle": {"color": p_col}})

        n_val, n_lbl, n_col = 0, "", "#444"
        if r_po[k]:
            n_val, n_lbl, n_col = -5.0, "破", "#00d966"
        elif r_zha[k]:
            n_val, n_lbl, n_col = -4.5, "炸", "#00dd00"
        elif r_lei[k]:
            n_val, n_lbl, n_col = -4.0, "雷", "#00aa00"
        elif r_luo[k]:
            n_val, n_lbl, n_col = -3.6, "落", "#ff4dff"
        elif r_yin[k]:
            n_val, n_lbl, n_col = -3.2, "阴", "#008800"
        elif r_ya[k]:
            n_val, n_lbl, n_col = -2.7, "压", "#008cff"
        elif r_che[k]:
            n_val, n_lbl, n_col = -2.2, "撤", "#64d2ff"
        c4_neg_bars.append({"value": n_val, "lbl": n_lbl, "itemStyle": {"color": n_col}})

    chart_data = {
        "dates": [d[5:] for d in dates[st:]],
        "ohlc": [[clean_num(O[k]), clean_num(C[k]), clean_num(L[k]), clean_num(H[k])] for k in range(st, n)],
        "ma5": [clean_num(x) for x in ma5[st:]],
        "life": [clean_num(base_def[k]) if C[k] >= bbi[k] else None for k in range(st, n)],
        "brk_line": [clean_num(bbi[k]) if C[k] < bbi[k] else None for k in range(st, n)],
        "ma60": [clean_num(x) for x in ma60[st:]],
        "up_rail": [clean_num(x) for x in up_rail[st:]],
        "dn_rail": [clean_num(x) for x in dn_rail[st:]],
        "c1_marks": c1_marks,
        "c2_bars": c2_bars,
        "c2_ma": [clean_num(x, 1) for x in zj_ma[st:]],
        "c2_marks": c2_marks,
        "l_rows": l_rows,
        "c4_pos": c4_pos_bars,
        "c4_neg": c4_neg_bars,
        "squeeze": [1 if squeeze[k] else 0 for k in range(st, n)],
    }

    is_low_stop = track in ("底部首启", "底部反转")
    v98_tag = (
        f"{track}·{hit_cnt}图[{hit_word}]｜{ln}灯" if strict_tech_pass else f"未过严选｜{ln}灯·码{status_code}"
    )

    return {
        "pool": pool,
        "strict_tech_pass": strict_tech_pass,
        "track": track,
        "resonance_desc": resonance_desc,
        "reject_reason": reject_reason,
        "v98_tag": v98_tag,
        "data_src": data_src,
        "hy_name": hy_name or "大盘基准",
        "hy_ok": bool(hy_valid[i]),
        "is_zt": bool(zt[i]),
        "is_good_zt": bool(good_zt[i]),
        "hit_cnt": hit_cnt,
        "pure_mz": pure_mz,
        "hit_word": hit_word,
        "hit_charts": "+".join(hit_charts) if hit_charts else "单票全检",
        "lights": ln,
        "scr": clean_num(scr_now, 1),
        "rr": clean_num(rr_now, 2),
        "code": q["code"],
        "name": q["name"],
        "mv": clean_num(q["float_mv"], 0),
        "close": clean_num(C[i], 2),
        "pct": clean_num(pct_now, 2),
        "turn": clean_num(turn_now, 1),
        "winner": clean_num(win_now, 1),
        "amt_wan": clean_num(amt_now / 10000.0, 1),
        "amt_yi": clean_num(amt_now / 1e8, 2),
        "alpha": clean_num(aday_now, 2),
        "alpha_hy": clean_num(ahy_now, 2),
        "vwap_tag": "均线上" if vwap_hold[i] else "均线下",
        "status_code": status_code,
        "pos_pct": pos_pct,
        "price_xi": clean_num(price_xi, 2),
        "price_bo": clean_num(price_bo, 2),
        "price_sell": clean_num(price_sell, 2),
        "price_stop": clean_num(price_stop, 2),
        "tom_def": clean_num(L[i] if is_low_stop else tom_def[i], 2),
        "def_label": "撤位(今低)" if is_low_stop else "明防",
        "tom_res": clean_num(tom_res[i], 2),
        "c1_cmd": c1_cmd,
        "c2_top": c2_top,
        "c2_bot": c2_bot,
        "c3_top": c3_top,
        "c3_bot": c3_bot,
        "c4_top": top_map.get(status_code, ""),
        "c4_bot": bot_map.get(status_code, ""),
        "chart": chart_data,
    }


def run_full_screener(idx_map, stock_to_hy, is_live_intraday, from_open, pick_flags=None, mv_min=15.0, mv_max=300.0):
    """全主板严选扫描：只输出 100% 通过第一道技术全检的实操候选股"""
    if pick_flags is None:
        pick_flags = (
            env_flag("PICK_3_ACTIVE", True),
            env_flag("PICK_2_ACTIVE", True),
            env_flag("PICK_3_DI", True),
            env_flag("PICK_2_DI", True),
        )
    p3a, p2a, p3d, p2d = pick_flags
    if not any(pick_flags):
        return [], [], {"scanned": 0, "candidates": 0}

    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    all_syms = gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(fetch_qt_batch, batches):
            quotes.update(res)

    candidates = []
    need_di = p3d or p2d
    min_amt_pre = 35000000.0 if need_di else 55000000.0
    min_pct_pre = -4.0 if need_di else -3.5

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
        if pct_v < min_pct_pre:
            continue
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and not is_zt_now:
            continue
        if (not is_zt_now) and pct_v >= 7.5:
            continue
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        if (not is_zt_now) and est_amt < min_amt_pre:
            continue
        est_turn = q["turnover"] / ratio if is_live_intraday else q["turnover"]
        if (not is_zt_now) and q["turnover"] > 0 and est_turn >= 18.0:
            continue
        candidates.append(q)

    print(f"V9.8严选引擎扫主板 | 有效:{len(quotes)} | 进入精算:{len(candidates)}", flush=True)
    active_list, di_list = [], []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [
            ex.submit(analyze_stock_v98, q, idx_map, stock_to_hy, is_live_intraday, from_open, False, pick_flags)
            for q in candidates
        ]
        for fut in as_completed(futs):
            res = fut.result()
            if not res or (not res.get("strict_tech_pass")):
                continue
            if res["pool"] == "ACTIVE":
                active_list.append(res)
            elif res["pool"] == "DI":
                di_list.append(res)

    track_order = {"右侧进攻": 4, "趋势回踩": 3, "底部首启": 2, "底部反转": 1}
    active_list.sort(
        key=lambda x: (
            track_order.get(x["track"], 0),
            x["hit_cnt"],
            int(x["pure_mz"]),
            x["lights"],
            x["rr"] or 0,
        ),
        reverse=True,
    )
    di_list.sort(
        key=lambda x: (x["hit_cnt"], int(x["pure_mz"]), -(x["winner"] or 50)),
        reverse=True,
    )
    return active_list, di_list, {"scanned": len(quotes), "candidates": len(candidates)}


# ==================== 第二道闸：V9.8 + 老王占成交额比例 严格终审 ====================

def combine_v98_and_laowang(
    strict_tech_pass,
    track,
    status_code,
    pos_pct,
    amt_wan,
    lw_mp_wan,
    lw_ap_wan,
    reject_reason="",
):
    """
    返回: (signal_label, signal_tip, final_pass_bool, pending_lw_bool, final_pos_pct)
    只有 V9.8 全检通过 且 老王暗盘按成交额比例达标，final_pass_bool 才为 True。
    """
    has_lw = (lw_mp_wan is not None) or (lw_ap_wan is not None)
    amt_base = max(safe_val(amt_wan, 10000.0), 1000.0)
    mp = safe_val(lw_mp_wan, 0.0) if lw_mp_wan is not None else 0.0
    ap = safe_val(lw_ap_wan, 0.0) if lw_ap_wan is not None else 0.0
    tot = mp + ap
    tot_ratio = tot / amt_base * 100.0
    ap_ratio = ap / amt_base * 100.0

    # 第一道闸未通过：直接淘汰，绝不给买点
    if not strict_tech_pass:
        if status_code in V98_RISK_CODES:
            return "❌ 风控破位·严禁买", reject_reason or "四图触发风控排雷", False, False, 0
        if has_lw and mp > 0 and ap < 0 and (abs(ap) >= 150.0 or abs(ap_ratio) >= 1.2):
            return "⚠️ 诱多排雷·禁追", "技术未过关且老王明拉暗砸", False, False, 0
        return "⛔ 未过严选·已滤除", reject_reason or "未通过V9.8三赛道全检", False, False, 0

    # 第一道闸已过，但还没抓老王数据：标为待终审（提示去老王3秒核验）
    if not has_lw:
        return "⏳ 待老王暗盘终审", f"{track}技术全过·点「去老王」验真金", False, True, 0

    # 老王通用一票否决（明拉暗砸 / 暗盘大出）
    if mp > 0 and ap < 0 and (abs(ap) >= 150.0 or abs(ap_ratio) >= 1.2):
        return "⚠️ 终审否决·明拉暗砸", f"暗盘出{ap:.0f}万({ap_ratio:.1f}%)·防诱多", False, False, 0
    if ap <= -200.0 and abs(ap_ratio) >= 1.5:
        return "⚠️ 终审否决·暗盘出货", f"暗盘净出{ap:.0f}万({ap_ratio:.1f}%)", False, False, 0

    # 赛道三：右侧进攻（最严）
    if track == "右侧进攻":
        if mp > 0 and ap > 0 and tot >= 300.0 and tot_ratio >= 2.0:
            fp = min(max(int(pos_pct or 20), 15), 25)
            return f"🏆 S级·共振可买({fp}%)", f"明暗双入+{tot:.0f}万(占额{tot_ratio:.1f}%)", True, False, fp
        if ap >= 250.0 and ap_ratio >= 2.0 and (mp >= 0 or ap >= abs(mp) * 0.55):
            fp = min(max((int((pos_pct or 20) * 0.75) // 5) * 5, 10), 15)
            return f"✅ A级·暗吸可买({fp}%)", f"强暗吸+{ap:.0f}万(占额{ap_ratio:.1f}%)", True, False, fp
        return "⛔ 终审淘汰·老王力度不足", f"右侧需双入>=300万或强暗吸>=2%(现{tot_ratio:+.1f}%)", False, False, 0

    # 赛道二：趋势回踩（严防真出货）
    if track == "趋势回踩":
        if ap >= 120.0 and ap_ratio >= 1.2 and (mp >= 0 or ap >= abs(mp) * 0.5):
            fp = min(max(int(pos_pct or 15), 10), 20)
            return f"✅ 缩量低吸买({fp}%)", f"暗盘承接+{ap:.0f}万(占额{ap_ratio:.1f}%)·挂低吸", True, False, fp
        return "⛔ 终审淘汰·回踩缺暗盘承接", f"暗盘仅{ap:+.0f}万({ap_ratio:+.1f}%)未达1.2%", False, False, 0

    # 赛道一：底部首启 / 底部反转
    if track == "底部首启":
        if ap >= 150.0 and ap_ratio >= 1.5 and (tot >= 200.0 or (mp < 0 and ap >= abs(mp) * 0.6)):
            fp = min(max(int(pos_pct or 15), 10), 15)
            return f"✅ 底部首启买({fp}%)", f"暗盘点火+{ap:.0f}万(占额{ap_ratio:.1f}%)·破今低撤", True, False, fp
        return "⛔ 终审淘汰·首启缺暗盘点火", f"暗盘{ap:+.0f}万({ap_ratio:+.1f}%)未达1.5%", False, False, 0

    if track == "底部反转":
        if ap >= 150.0 and ap_ratio >= 1.5 and (mp >= 0 or ap >= abs(mp) * 0.6):
            return "✅ 底部暗吸轻试(10%)", f"强暗吸+{ap:.0f}万(占额{ap_ratio:.1f}%)·破今低止损", True, False, 10
        return "⛔ 终审淘汰·底部无真暗吸", f"暗盘{ap:+.0f}万({ap_ratio:+.1f}%)未达1.5%", False, False, 0

    return "⛔ 未过终审·已滤除", "不符合实操买入条件", False, False, 0