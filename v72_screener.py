import datetime
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
import pandas as pd
import requests


def env_flag(name, default=True):
    val = os.environ.get(name, "").strip().lower()
    if val == "":
        return default
    return val in ("true", "1", "yes", "on")


# === 四个独立自由勾选开关 ===
PICK_3_ACTIVE = env_flag("PICK_3_ACTIVE", True)
PICK_2_ACTIVE = env_flag("PICK_2_ACTIVE", True)
PICK_3_DI = env_flag("PICK_3_DI", True)
PICK_2_DI = env_flag("PICK_2_DI", True)

MV_MIN, MV_MAX = 15.0, 300.0
POOL_FILE = "stock_pool.json"
AUTO_KEEP_DAYS = 7   # 自动选出的票保留约 5 个交易日（7 个自然日）后自动清理
AUTO_POOL_MAX = 20   # 自动入池数量上限

DING_WEBHOOK = os.environ.get("DING_WEBHOOK", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0"})
ACTIVE_KEYS = ("启", "突", "攻", "推", "吸")


def get_pages_url():
    if "/" not in GITHUB_REPO:
        return ""
    owner, repo = GITHUB_REPO.split("/", 1)
    return f"https://{owner.lower()}.github.io/{repo}/"


def to_float(val, default=0.0):
    try:
        return float(val) if val not in ("", None) else default
    except Exception:
        return default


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


def gen_mainboard_symbols():
    syms = []
    for r in [(600000, 602000), (603000, 604000), (605000, 606000)]:
        syms.extend(f"sh{i:06d}" for i in range(r[0], r[1]))
    for r in [(1, 1000), (1200, 2000), (2001, 3000), (3000, 4000)]:
        syms.extend(f"sz{i:06d}" for i in range(r[0], r[1]))
    return syms


def fetch_qt_batch(symbols):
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
        }
    return out


def fetch_daily_kline(symbol, days=280, qfq=True):
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
    ]
    for url in urls:
        try:
            r = SESSION.get(url, timeout=10).json()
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
                    data.append((row[0], o, h, l, c, v, est_amt))
                return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount"])
        except Exception:
            continue
    return pd.DataFrame()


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


def calc_chip_metrics(O, H, L, C, V, cap, lookback=150, bins=100):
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
    t_arr = np.clip(V / max(cap, 1.0), 0.001, 0.95)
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


def build_index_map(idx_sym, idx_quote):
    df = fetch_daily_kline(idx_sym, days=280, qfq=False)
    if df.empty:
        return {}, None
    if idx_quote and idx_quote["date"]:
        qd = idx_quote["date"]
        row = {
            "date": qd,
            "open": idx_quote["open"],
            "high": idx_quote["high"],
            "low": idx_quote["low"],
            "close": idx_quote["close"],
            "vol": idx_quote["vol"],
            "amount": idx_quote["vol"],
        }
        if df["date"].iloc[-1] == qd:
            for k, v in row.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif qd > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    c = df["close"].to_numpy(dtype=float)
    a = df["vol"].to_numpy(dtype=float)
    ma_c20 = ma(c, 20)
    ma_a20 = ma(a, 20)
    ma_a5 = ma(a, 5)
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    pct = np.where(valid, (c - ref(c, 1)) / np.maximum(np.nan_to_num(ref(c, 1), nan=0.001), 0.001) * 100.0, 0.0)
    pct = np.nan_to_num(pct, nan=0.0)
    idx_map = {}
    for i, d in enumerate(df["date"]):
        idx_map[d] = (bool(valid[i]), bool(freeze[i]), float(pct[i]), float(c[i]))
    last_info = {
        "date": df["date"].iloc[-1],
        "close": float(c[-1]),
        "pct": float(pct[-1]),
        "freeze": bool(freeze[-1]),
        "crash": bool(valid[-1] and pct[-1] <= -1.5),
    }
    return idx_map, last_info


def evaluate_stock(q, sh_idx_map, sz_idx_map, is_live_intraday, from_open):
    df = fetch_daily_kline(q["symbol"], days=280, qfq=True)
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
        }
        if df["date"].iloc[-1] == qd:
            for k, v in live_row.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif qd > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([live_row])], ignore_index=True)
    n = len(df)
    if n < 60:
        return None

    idx_map = sh_idx_map if q["symbol"].startswith("sh") else (sz_idx_map or sh_idx_map)
    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    V = df["vol"].to_numpy(dtype=float)
    A = df["amount"].to_numpy(dtype=float)
    dates = df["date"].tolist()
    bars_cnt = np.arange(1, n + 1)
    normal_mb = bars_cnt >= 60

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
    vol_stable = (~intraday_arr) | (from_open >= 30)

    ma_v5 = ma(V, 5)
    ma_v20 = ma(V, 20)
    ref_mav5 = ref(ma_v5, 1)
    steady_vol = np.where(intraday_arr & (from_open < 30), np.where(np.isnan(ref_mav5), V, ref_mav5), est_vol)
    liq15 = zt | (est_amt >= 150000000.0)
    liq10 = zt | (est_amt >= 100000000.0)
    liq08 = zt | (est_amt >= 80000000.0)
    liq06 = zt | (est_amt >= 60000000.0)

    idx_valid = np.array([idx_map.get(d, (False, False, 0.0, np.nan))[0] for d in dates], dtype=bool)
    mkt_freeze = np.array([idx_map.get(d, (False, False, 0.0, np.nan))[1] for d in dates], dtype=bool)
    idx_pct = np.array([idx_map.get(d, (False, False, 0.0, np.nan))[2] for d in dates], dtype=float)
    idx_c_raw = np.array([idx_map.get(d, (False, False, 0.0, np.nan))[3] for d in dates], dtype=float)
    idx_c = pd.Series(idx_c_raw).ffill().bfill().to_numpy(dtype=float)

    alpha_day = pct - idx_pct
    not_lag = pct >= np.minimum(idx_pct, 2.5) - 0.6
    sys_crash = idx_valid & (idx_pct <= -1.5)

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
    winner, scr = calc_chip_metrics(O, H, L, C, est_vol, cap, lookback=150, bins=100)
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
    real_turn = V / max(cap, 1.0) * 100.0
    turn = est_vol / max(cap, 1.0) * 100.0

    base_def = np.where(C > bbi + 1.8 * atr14, np.maximum(bbi, hhv(C, 5) - 1.8 * atr14), bbi)
    today_def = np.where(ref_c1 >= ref(bbi, 1), ref(base_def, 1), ref(L, 1))
    tom_def = np.where(C >= bbi, base_def, L)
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
        [ref(bbi, 1), ref(ma20, 1), ref(ma60, 1), ref(m120, 1), ref(m250, 1),
         ref(hhv(H, 20), 1), ref(hhv(H, 60), 1), ref(hhv(H, 120), 1), ref(cost20, 1), ref(cost60, 1)],
        t_thresh,
    )
    today_res = np.where(
        t_real_res < 900000.0,
        t_real_res,
        np.maximum(2.0 * ref((H + L + C) / 3.0, 1) - ref(L, 1), ref_c1 + atr_y),
    )
    m_thresh = C + np.maximum(atr14 * 0.8, C * 0.03)
    m_real_res = min_above(
        [bbi, ma20, ma60, m120, m250, hhv(H, 20), hhv(H, 60), hhv(H, 120), cost20, cost60],
        m_thresh,
    )
    tom_res = np.where(
        m_real_res < 900000.0,
        m_real_res,
        np.maximum(2.0 * (H + L + C) / 3.0 - L, C + atr14),
    )

    # ================= 图 3：六灯体检 V9.4 =================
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

    need_active = PICK_3_ACTIVE or PICK_2_ACTIVE
    need_di = PICK_3_DI or PICK_2_DI
    if (not need_di) and lights[-1] < 5:
        return None

    # ================= 全套排雷防线 =================
    brk = normal_mb & (cross(bbi, C) | ((ref_c1 >= ref(bbi, 1)) & (ref_c1 >= today_def) & (C < today_def)))
    nuke = normal_mb & (ref_c1 >= ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)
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
    mine_all = normal_mb & (~zt) & (~touch_fail) & (
        high_open_dump | ho_brk | fake_bo | stag3 | ((L <= ref_c1 * 0.955) & (turn >= 15.0)) | div1 | div2
    )
    bleed = (
        normal_mb & (~zt)
        & (count_cond((C < vwap) & ((C < ref_c1) | (C < O)), 3) == 3)
        & (C < ma5) & (ma5 < ref(ma5, 1)) & (C < ref(C, 3) * 0.985) & (~brk)
    )
    high_win_dump = normal_mb & (~zt) & (~touch_fail) & (winner >= 92.0) & (
        (real_turn >= 15.0) | (vol_stable & ((turn >= 16.0) | ((turn >= 12.0) & (upper_shd >= 0.38))))
    )
    p_rush = (
        (H >= today_res * 0.992) & ((H - C) / np.maximum(H, 0.001) >= 0.020)
        & ((upper_shd >= 0.40) | (C < vwap))
        & ((~intraday_arr) | (from_open < 30) | (est_vol >= ref_mav5 * 1.15))
    )
    p_vol = vol_stable & (H / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) >= 1.045) & (C < vwap) & (est_vol >= ref_mav5 * 1.4)
    touch_sell = normal_mb & (~zt) & (~touch_fail) & (p_rush | p_vol)
    reduce = normal_mb & ((cross(ma5, C) & (lights <= 3)) | ((ref(lights.astype(float), 1) >= 5) & (lights <= 3) & (C < ref_c1)))
    stop_dist = np.maximum((C - tom_def) / np.maximum(C, 0.001) * 100.0, np.minimum(np.maximum(vol_rate * 1.35, 3.2), 5.5))
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)

    # ================= 图 1：主图 V9.8 =================
    strong_gene = count_cond(zt | ((pct >= 4.0) & (vr5 >= 1.25) & vwap_hold), 8) >= 1
    yang_days = barslast(~((C >= O) & (C > ref_c1)))
    ma5_safe = np.maximum(np.nan_to_num(ma5, nan=0.001), 0.001)
    llv10_safe = np.maximum(np.nan_to_num(llv(L, 10), nan=0.001), 0.001)
    box_amp10 = (hhv(H, 10) - llv(L, 10)) / llv10_safe * 100.0
    tie60 = (C >= ma60 * 0.92) & (C <= ma60 * 1.10) & (np.abs(C - ma5) / ma5_safe <= 0.06)
    box_coil = ref(count_cond(tie60, 10) >= 7, 1) & (ref(box_amp10, 1) <= 22.0) & (ma60 >= ref(ma60, 10) * 0.985)
    xi_clean = (
        normal_mb & (H > L) & (C >= 2.2) & (~mkt_freeze) & (~sys_crash) & (~brk)
        & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~touch_sell) & (~high_win_dump)
    )
    base_clean = xi_clean & (~reduce)
    tu_raw = (
        base_clean & liq10 & vol_stable & l2 & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & box_coil & (C > ref(hhv(H, 10), 1)) & (C >= ma60) & (C > O) & vwap_hold
        & (pct >= 3.0) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.30) & (vr5 <= 6.0)
        & (winner >= 45.0) & (winner <= 92.0) & (gain60 < 45.0) & (H < up_rail * 1.02) & (rr >= 0.9)
    )
    gong_raw = (
        base_clean & liq15 & vol_stable & l1 & l2 & l4 & (l5 | l6) & (~vol_hot) & (C >= cost20)
        & (~big_press) & (C > ref_c1) & (C > O) & (upper_shd < 0.35) & (pct >= 2.8) & (pct <= 7.8)
        & not_lag & (vr5 >= 1.10) & (vr5 <= 3.8) & (turn < 18.0) & (winner >= 50.0) & (winner <= 92.0)
        & (H < up_rail * 1.01) & (gain60 < 65.0) & (dev5 <= 1.85) & (rr >= 0.9) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & vol_stable & l1 & l2 & l4 & (~vol_hot) & (ma10 >= ma20)
        & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4) & (pct >= 0.6) & (pct <= 3.5)
        & (upper_shd < 0.32) & (L >= ref_c1 * 0.985) & (vr5 >= 0.85) & (vr5 <= 2.2) & (turn < 13.0)
        & (winner <= 92.0) & (H < up_rail * 1.01) & (dev5 <= 1.25) & (gain60 < 55.0) & (rr >= 0.9)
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
        & (((winner >= 90.0) & (touch_fail | (turn >= 18.0) | ((turn >= 12.0) & ((upper_shd >= 0.38) | (C < vwap)))))
           | ((hhv(ctrl, 10) >= 6.0) & cross(ctrl_ma, ctrl) & ((C < ma5) | (C < vwap)))
           | ((winner >= 70.0) & (C < O) & (C < vwap) & (vr5 >= 1.5) & (pct <= -2.0))),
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
        normal_mb & vol_stable & (~touch_fail) & (count_cond((zj_flow > 0.0) & (zj_flow >= ref(zj_flow, 1)), 3) == 3)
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
    zj_qi = tdx_filter(normal_mb & vol_stable & (~touch_fail) & zj_break & zj_in & zj_lock & (winner < 90.0), 8)
    zj_buy = zj_qi | zj_tu | zj_gong | zj_tui | zj_xi
    zj_di = tdx_filter(
        normal_mb & (winner <= 30.0) & (llv(L, 5) <= llv(L, 20) * 1.03) & (zj_flow < 8.0) & (zj_flow > ref(zj_flow, 1))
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

    # ================= 图 4：RS 结构风控雷达 V9.8 =================
    pan_ratio = np.where(idx_valid & (idx_c > 0), C / np.maximum(idx_c, 0.001) * 1000.0, 1.0)
    rs_pan = (pan_ratio / np.maximum(np.nan_to_num(ma(pan_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    ref_ic5 = ref(idx_c, 5)
    rs_pan5 = np.where(
        idx_valid & (np.nan_to_num(ref_ic5, nan=0.0) > 0),
        (C / np.maximum(np.nan_to_num(ref(C, 5), nan=1.0), 0.001) - idx_c / np.maximum(np.nan_to_num(ref_ic5, nan=1.0), 0.001)) * 100.0,
        0.0,
    )
    bb_w = 2.0 * rstd(C, 20)
    squeeze = bb_w <= 1.65 * atr20
    squeeze_bo = ref(count_cond(squeeze, 8) >= 4, 1) & (bb_w > ref(bb_w, 1)) & (C > ma20 + bb_w * 0.60) & (C > ref(hhv(H, 8), 1))
    rs_top_div = normal_mb & (~zt) & (~touch_fail) & (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(rs_pan, 15) >= 5.0) & (rs_pan < hhv(rs_pan, 15) * 0.65) & (alpha_day <= -1.0) & ((C < vwap) | (C < O))
    rs_luo = high_win_dump | rs_top_div
    rs_weak = normal_mb & (~zt) & (ref(rs_pan, 1) > 0.0) & cross(np.zeros(n), rs_pan) & (alpha_day <= -1.5)
    radar_clean = normal_mb & (H > L) & vol_stable & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~rs_luo)

    rs_tu = tdx_filter(
        radar_clean & (~touch_sell) & (~reduce) & liq10 & (C >= 2.2) & (~mkt_freeze) & (~sys_crash)
        & (real_turn < 15.0) & (turn < 15.0) & (~big_press) & squeeze_bo & (alpha_day >= 1.0) & (C > O)
        & vwap_hold & (pct >= 2.8) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.25) & (H < up_rail * 1.02) & (rr >= 0.85),
        5,
    )
    rs_gong = tdx_filter(
        radar_clean & (~touch_sell) & (~reduce) & liq15 & (C >= 2.2) & (~mkt_freeze) & (~sys_crash) & l2
        & (~vol_hot) & (~big_press) & (pan_ratio >= hhv(pan_ratio, 20) * 0.995) & (alpha_day >= 1.5) & (rs_pan5 >= 2.0)
        & (C > O) & vwap_hold & (pct >= 2.8) & (pct <= 8.2) & (upper_shd < 0.35) & (vr5 >= 1.10) & (turn < 18.0)
        & (winner <= 92.0) & (H < up_rail * 1.02) & (rr >= 0.85) & (~rs_tu),
        3,
    )
    rs_tui = tdx_filter(
        radar_clean & (~touch_sell) & (~reduce) & liq10 & (C >= 2.2) & (~mkt_freeze) & (~sys_crash) & l1 & l2
        & (~vol_hot) & (rs_pan > 0.0) & (count_cond(rs_pan > ref(rs_pan, 1), 3) == 3) & (rs_pan5 >= 2.5)
        & (C >= O) & vwap_hold & (pct >= 0.5) & (pct <= 3.5) & (upper_shd < 0.35) & (turn < 13.0)
        & (winner <= 92.0) & (H < up_rail * 1.01) & (rr >= 0.85) & (~(rs_tu | rs_gong)),
        4,
    )
    anti_fall = ((idx_pct <= 0.2) & (alpha_day >= 0.8)) | ((rs_pan > 0.0) & (rs_pan >= ma(rs_pan, 5)) & (est_vol < ref(V, 1) * 0.85))
    rs_xi = tdx_filter(
        radar_clean & (~touch_sell) & liq08 & (C >= 2.2) & (~mkt_freeze) & (~sys_crash) & l2 & (~vol_hot)
        & (~big_press) & (rs_pan5 >= 1.5) & anti_fall & (turn < 15.0) & (winner <= 90.0)
        & ((C >= O) | (hold_rate >= 0.52)) & (pct >= -3.0) & (pct <= 2.8) & (rr >= 0.75) & (~(rs_tu | rs_gong | rs_tui)),
        3,
    )
    rs_qi = tdx_filter(
        radar_clean & liq06 & (C >= 2.2) & (count_cond(rs_pan < 0.0, 15) >= 6) & (rs_pan > ref(rs_pan, 1))
        & (cross(rs_pan, np.zeros(n)) | (rs_pan5 >= 2.5)) & (alpha_day >= 1.0) & (C > O) & vwap_hold
        & (pct >= 1.8) & solid_yang & (vr5 >= 1.15) & (turn < 18.0) & (winner < 88.0) & (H < up_rail * 1.02),
        8,
    )
    rs_di = tdx_filter(
        normal_mb & (H > L) & (~brk) & (~nuke) & (~touch_fail) & (winner <= 35.0)
        & (llv(L, 5) <= llv(L, 20) * 1.03) & (rs_pan < 0.0) & (rs_pan > ref(rs_pan, 1))
        & ((llv(rs_pan, 5) > llv(rs_pan, 20) + 1.5) | (alpha_day >= 1.0)) & ((C > O) | (hold_rate >= 0.52)),
        6,
    ) & (~(rs_tu | rs_gong | rs_tui | rs_xi | rs_qi))
    rs_qiju = barslast(rs_qi)
    rs_che = reduce | rs_weak | (normal_mb & (~zt) & (rs_qiju >= 1) & (rs_qiju <= 6) & (C < np.nan_to_num(valuewhen(rs_qi, L), nan=0.0) * 0.995))

    good_zt = (
        zt & (gain60 < 45.0) & (count_cond(zt, 5) <= 2) & (real_turn >= 2.0) & (real_turn <= 15.0)
        & (lights >= 5) & (alpha_day >= 3.0) & (~big_press) & (~mkt_freeze) & (~sys_crash)
        & (~stag3) & (zj_flow > 0.0) & (scr <= 26.0)
    )

    # ================= 分流 1：积极同字池 =================
    if need_active and lights[-1] >= 5:
        off_veto = bool(
            brk[-1] or nuke[-1] or touch_fail[-1] or mine_all[-1] or bleed[-1] or touch_sell[-1]
            or m_luo[-1] or m_che[-1] or zj_luo[-1] or zj_po[-1] or zj_che[-1] or zj_blue[-1]
            or rs_luo[-1] or (rs_che[-1] and not (m_xi[-1] or zj_xi[-1] or rs_xi[-1]))
            or ((not zt[-1]) and (H[-1] >= up_rail[-1] * 1.02))
        )
        if not off_veto:
            c1_map = {"启": m_qi[-1], "突": m_tu[-1], "攻": m_gong[-1], "推": m_tui[-1], "吸": m_xi[-1]}
            c2_map = {"启": zj_qi[-1], "突": zj_tu[-1], "攻": zj_gong[-1], "推": zj_tui[-1], "吸": zj_xi[-1]}
            c4_map = {"启": rs_qi[-1], "突": rs_tu[-1], "攻": rs_gong[-1], "推": rs_tui[-1], "吸": rs_xi[-1]}
            matches = []
            for k in ACTIVE_KEYS:
                charts = []
                if c1_map[k]:
                    charts.append("主图")
                if c2_map[k]:
                    charts.append("资金")
                if c4_map[k]:
                    charts.append("RS雷达")
                if len(charts) < 2:
                    continue
                if k == "吸":
                    if upper_shd[-1] >= 0.45:
                        continue
                else:
                    if (not zt[-1]) and upper_shd[-1] >= 0.35:
                        continue
                    if net_flow[-1] < 0.05:
                        continue
                pure_mz = (len(charts) == 3) or ("RS雷达" not in charts)
                if len(charts) == 2 and "RS雷达" in charts:
                    if k == "吸":
                        if rs_pan5[-1] < 2.5 or alpha_day[-1] < 0.5:
                            continue
                    else:
                        if alpha_day[-1] < 1.8 or rs_pan5[-1] < 3.0 or net_flow[-1] < 0.15:
                            continue
                matches.append((len(charts), int(pure_mz), k, charts, pure_mz))
            if matches:
                matches.sort(key=lambda x: (x[0], x[1]), reverse=True)
                hit_cnt, _, hit_word, charts, pure_mz = matches[0]
                if (hit_cnt == 3 and PICK_3_ACTIVE) or (hit_cnt == 2 and PICK_2_ACTIVE):
                    is_qi = hit_word == "启"
                    return {
                        "pool": "ACTIVE",
                        "is_zt": bool(zt[-1]),
                        "is_good_zt": bool(good_zt[-1]),
                        "hit_cnt": hit_cnt,
                        "pure_mz": pure_mz,
                        "hit_word": hit_word,
                        "hit_charts": "+".join(charts),
                        "lights": int(lights[-1]),
                        "scr": float(scr[-1]),
                        "rr": float(rr[-1]),
                        "code": q["code"],
                        "name": q["name"],
                        "mv": float(q["float_mv"]),
                        "close": float(C[-1]),
                        "pct": float(pct[-1]),
                        "turn": float(real_turn[-1]) if zt[-1] else float(turn[-1]),
                        "winner": float(winner[-1]),
                        "amt_yi": float(est_amt[-1]) / 1e8,
                        "alpha": float(alpha_day[-1]),
                        "tom_def": float(L[-1]) if is_qi else float(tom_def[-1]),
                        "def_label": "撤位(今低)" if is_qi else "明防",
                        "tom_res": float(tom_res[-1]),
                    }

    # ================= 分流 2：低位同底潜伏池 =================
    if need_di:
        di_veto = bool(
            brk[-1] or nuke[-1] or touch_fail[-1] or mine_all[-1] or zj_blue[-1]
            or ((not zt[-1]) and est_amt[-1] < 40000000.0)
            or ((not zt[-1]) and upper_shd[-1] >= 0.45)
        )
        if not di_veto:
            di_charts = []
            if m_di[-1]:
                di_charts.append("主图")
            if zj_di[-1]:
                di_charts.append("资金")
            if rs_di[-1]:
                di_charts.append("RS雷达")
            di_cnt = len(di_charts)
            if (di_cnt == 3 and PICK_3_DI) or (di_cnt == 2 and PICK_2_DI):
                pure_mz = (di_cnt == 3) or ("RS雷达" not in di_charts)
                if di_cnt == 2 and "RS雷达" in di_charts:
                    if alpha_day[-1] < 1.0 or net_flow[-1] < 0.10:
                        return None
                return {
                    "pool": "DI",
                    "is_zt": bool(zt[-1]),
                    "is_good_zt": False,
                    "hit_cnt": di_cnt,
                    "pure_mz": pure_mz,
                    "hit_word": "底",
                    "hit_charts": "+".join(di_charts),
                    "lights": int(lights[-1]),
                    "scr": float(scr[-1]),
                    "rr": float(rr[-1]),
                    "code": q["code"],
                    "name": q["name"],
                    "mv": float(q["float_mv"]),
                    "close": float(C[-1]),
                    "pct": float(pct[-1]),
                    "turn": float(turn[-1]),
                    "winner": float(winner[-1]),
                    "amt_yi": float(est_amt[-1]) / 1e8,
                    "alpha": float(alpha_day[-1]),
                    "tom_def": float(L[-1]),
                    "def_label": "底防(今低)",
                    "tom_res": float(tom_res[-1]),
                }
    return None


def sync_to_stock_pool(show_act, show_di, trade_date):
    try:
        with open(POOL_FILE, "r", encoding="utf-8") as f:
            old_pool = json.load(f)
    except Exception:
        old_pool = []

    try:
        t_dt = datetime.datetime.strptime(trade_date, "%Y-%m-%d").date()
    except Exception:
        t_dt = get_bj_now().date()

    manual_map = {}
    auto_map = {}
    for item in old_pool:
        code = str(item.get("code", "")).strip()
        if not code:
            continue
        if item.get("source", "manual") == "manual":
            manual_map[code] = item
        else:
            add_s = item.get("added_date", trade_date)
            try:
                add_dt = datetime.datetime.strptime(add_s, "%Y-%m-%d").date()
                if (t_dt - add_dt).days <= AUTO_KEEP_DAYS:
                    auto_map[code] = item
            except Exception:
                auto_map[code] = item

    picked = show_act[:12] + show_di[:6]
    added_cnt = 0
    repeat_cnt = 0

    for s in picked:
        code = s["code"]
        tag_prefix = "进攻" if s["pool"] == "ACTIVE" else "筑底"
        v98_tag = f"{s['hit_cnt']}图同[{s['hit_word']}]·{s['lights']}灯"
        group_name = f"V9.8{tag_prefix}"

        meta_patch = {
            "name": s["name"],
            "v98_tag": v98_tag,
            "def_label": s["def_label"],
            "def_price": round(s["tom_def"], 2),
            "res_price": round(s["tom_res"], 2),
            "rr": round(s["rr"], 2),
            "last_hit_date": trade_date,
        }

        if code in manual_map:
            manual_map[code].update(meta_patch)
            continue

        if code in auto_map:
            prev = auto_map[code]
            prev_date = prev.get("last_hit_date", "")
            hit_times = int(prev.get("hit_times", 1))
            if prev_date != trade_date:
                hit_times += 1
                repeat_cnt += 1
            prev.update(meta_patch)
            prev["group"] = group_name
            prev["added_date"] = trade_date
            prev["hit_times"] = hit_times
            prev["priority"] = 2 if s["pool"] == "ACTIVE" else 1
        else:
            auto_map[code] = {
                "code": code,
                "group": group_name,
                "source": "auto",
                "added_date": trade_date,
                "hit_times": 1,
                "priority": 2 if s["pool"] == "ACTIVE" else 1,
                **meta_patch,
            }
            added_cnt += 1

    auto_list = sorted(
        auto_map.values(),
        key=lambda x: (x.get("added_date", ""), int(x.get("hit_times", 1)), int(x.get("priority", 1))),
        reverse=True,
    )[:AUTO_POOL_MAX]

    final_pool = list(manual_map.values()) + auto_list
    with open(POOL_FILE, "w", encoding="utf-8") as f:
        json.dump(final_pool, f, ensure_ascii=False, indent=2)

    print(f"✅ 股票池同步完成：手动 {len(manual_map)} 只 + 自动 {len(auto_list)} 只（今日新入 {added_cnt} 只，复选 {repeat_cnt} 只）")
    return added_cnt, repeat_cnt, len(final_pool)


def push_dingtalk(title, md_text):
    if not DING_WEBHOOK:
        print("未配置 DING_WEBHOOK，仅在日志中输出。")
        return
    if "盯盘" not in md_text:
        md_text = f"【盯盘选股】\n\n{md_text}"
    try:
        r = requests.post(
            DING_WEBHOOK,
            json={"msgtype": "markdown", "markdown": {"title": title, "text": md_text}},
            timeout=15,
        )
        print("钉钉选股推送返回:", r.status_code, r.text)
    except Exception as e:
        print("钉钉推送失败:", e)


def main():
    selected_tags = []
    if PICK_3_ACTIVE:
        selected_tags.append("3图进攻")
    if PICK_2_ACTIVE:
        selected_tags.append("2图进攻")
    if PICK_3_DI:
        selected_tags.append("3底潜伏")
    if PICK_2_DI:
        selected_tags.append("2底潜伏")
    if not selected_tags:
        print("4个选股开关均未勾选，请至少开启1个条件后重新运行。")
        return

    now_bj = get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    from_open = calc_from_open(now_bj)

    idx_quotes = fetch_qt_batch(["sh000001", "sz399001"])
    sh_idx_map, sh_info = build_index_map("sh000001", idx_quotes.get("sh000001"))
    sz_idx_map, sz_info = build_index_map("sz399001", idx_quotes.get("sz399001"))
    if not sh_info:
        print("获取上证指数失败，退出。")
        return
    if not sz_idx_map:
        sz_idx_map = sh_idx_map

    trade_date = sh_info["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过定时选股。")
        return

    is_live_intraday = (trade_date == today_str) and (0 < from_open < 240)
    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    mode_summary = " + ".join(selected_tags)
    print(f"V9.8选股(沪深分指版) | 已勾:[{mode_summary}] | 市值:{MV_MIN}-{MV_MAX}亿 | 交易日:{trade_date}")

    all_syms = gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(fetch_qt_batch, batches):
            quotes.update(res)

    candidates = []
    need_di = PICK_3_DI or PICK_2_DI
    min_amt_pre = 35000000.0 if need_di else 55000000.0
    min_pct_pre = -4.5 if need_di else -3.8

    for q in quotes.values():
        nm = q["name"].upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q["close"] < 2.2 or q["prev_close"] <= 0:
            continue
        mv = q["float_mv"]
        if mv > 0 and (mv < MV_MIN or mv > MV_MAX):
            continue
        pct = (q["close"] - q["prev_close"]) / q["prev_close"] * 100.0
        if pct < min_pct_pre:
            continue
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and not is_zt_now:
            continue
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        if (not is_zt_now) and est_amt < min_amt_pre:
            continue
        est_turn = q["turnover"] / ratio if is_live_intraday else q["turnover"]
        if (not is_zt_now) and q["turnover"] > 0 and est_turn >= 19.0:
            continue
        candidates.append(q)

    print(f"主板有效标的: {len(quotes)} | 进入精算: {len(candidates)}")

    active_list, di_list = [], []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(evaluate_stock, q, sh_idx_map, sz_idx_map, is_live_intraday, from_open) for q in candidates]
        for fut in as_completed(futs):
            res = fut.result()
            if not res:
                continue
            if res["pool"] == "ACTIVE":
                active_list.append(res)
            else:
                di_list.append(res)

    active_list.sort(
        key=lambda x: (
            x["hit_cnt"],
            int(x["pure_mz"]),
            x["lights"],
            2 if (not x["is_zt"]) else (1 if x["is_good_zt"] else 0),
            int(x["scr"] <= 20.0),
            x["rr"],
        ),
        reverse=True,
    )
    di_list.sort(
        key=lambda x: (x["hit_cnt"], int(x["pure_mz"]), int(x["scr"] <= 22.0), -x["winner"]),
        reverse=True,
    )

    show_act, show_di = active_list[:15], di_list[:10]
    added_cnt, repeat_cnt, total_pool = sync_to_stock_pool(show_act, show_di, trade_date)

    cnt3 = sum(1 for x in active_list if x["hit_cnt"] == 3)
    cnt2 = sum(1 for x in active_list if x["hit_cnt"] == 2)
    di3 = sum(1 for x in di_list if x["hit_cnt"] == 3)
    di2 = sum(1 for x in di_list if x["hit_cnt"] == 2)
    status = "冰点" if sh_info["freeze"] else ("急跌" if sh_info["crash"] else "正常")
    sz_str = f" | 深证 `{sz_info['close']:.2f}`({sz_info['pct']:+.2f}%)" if sz_info else ""

    title = f"V9.8 盯盘选股({trade_date}) 进攻{len(active_list)} 筑底{len(di_list)}"
    md = [
        f"### 🎯 V9.8 盯盘选股报告（{trade_date}）",
        f"> 时间：{now_bj.strftime('%H:%M')} | 环境：**{status}**  \n"
        f"> 上证 `{sh_info['close']:.2f}`({sh_info['pct']:+.2f}%){sz_str}  \n"
        f"> 进攻 {len(active_list)} 只(3图:{cnt3}/2图:{cnt2}) | 筑底 {len(di_list)} 只(3底:{di3}/2底:{di2})  \n"
        f"> 股票池已自动更新：新入 **{added_cnt}** 只 / 复选 **{repeat_cnt}** 只（当前监控共 {total_pool} 只）",
    ]

    if not show_act and not show_di:
        md.append(f"今日无满足已勾条件（{mode_summary}）的沪深主板标的，宁缺毋滥，空仓等待。")

    if show_act:
        md.append(f"#### 一、积极同字精选（前 {len(show_act)} 只）")
        for s in show_act:
            lv = "S级·3图" if s["hit_cnt"] == 3 else "A级·2图"
            zt_s = " `[优质强板]`" if (s["is_zt"] and s["is_good_zt"]) else (" `[高位板慎追]`" if s["is_zt"] else "")
            purity = " **[高纯主资]**" if (s["hit_cnt"] == 2 and s["pure_mz"]) else (" `[含RS]`" if s["hit_cnt"] == 2 else "")
            lock_s = f" `[锁仓{s['scr']:.0f}]`" if s["scr"] <= 20.0 else ""
            md.append(
                f"- **{s['code']} {s['name']}**（{s['mv']:.0f}亿）【{lv}[{s['hit_word']}]|{s['lights']}灯】{zt_s}{purity}{lock_s}  \n"
                f"  现价 `{s['close']:.2f}`({s['pct']:+.2f}%) | 换手 `{s['turn']:.1f}%` | 盈亏比 **{s['rr']:.2f}**  \n"
                f"  {s['def_label']} `{s['tom_def']:.2f}` / 压 `{s['tom_res']:.2f}` | 命中：{s['hit_charts']}"
            )

    if show_di:
        md.append(f"#### 二、低位同底潜伏（前 {len(show_di)} 只）")
        for s in show_di:
            purity = " **[高纯主资]**" if (s["hit_cnt"] == 2 and s["pure_mz"]) else (" `[含RS]`" if s["hit_cnt"] == 2 else "")
            md.append(
                f"- **{s['code']} {s['name']}**（{s['mv']:.0f}亿）【{s['hit_cnt']}图同[底]|{s['lights']}灯】{purity}  \n"
                f"  现价 `{s['close']:.2f}`({s['pct']:+.2f}%) | 获利 `{s['winner']:.0f}%` | 筹峰 `{s['scr']:.0f}` | 底防 `{s['tom_def']:.2f}`"
            )

    pages_url = get_pages_url()
    if pages_url:
        md.append(f"🌐 [点此打开手机彩色盯盘网页]({pages_url})")

    md_text = "\n\n".join(md)
    print(title)
    push_dingtalk(title, md_text)


if __name__ == "__main__":
    main()
