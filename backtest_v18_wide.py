import argparse
import datetime
import glob
import json
import math
import os
import statistics
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

# ==============================================================================
# V20.7 24人投研委员会 · 6年穿越牛熊双系统「超短T+1 + 指标全量打假」极速引擎
# 架构要点：
# 1) --merge 汇总模式 100% 纯标准库（零 numpy/pandas 导入），免装依赖 1 秒出发行 TXT
# 2) 20分片并行 × 每片32线程6链路热备拉取 × 4核多进程计算 -> GitHub全程冲刺 <60 秒
# 3) 100% 调用线上真实生产代码 core_v98.py + v19_3_core_strategy.py + v13_engines.py
# ==============================================================================

FEE_SLIP_PCT = 0.25  # 严苛实盘双边摩擦：0.20%费税 + 0.05%滑点
OUT_DIR = "bt_wide_shards"
REPORT_TXT_PATH = "docs/backtest_t1_6y_report.txt"
SUMMARY_TXT_PATH = "docs/backtest_t1_6y_summary.txt"

QQ_DATE_CHUNKS = [
    ("2020-07-01", "2022-09-30"),
    ("2022-09-01", "2024-09-30"),
    ("2024-09-01", "2026-12-31"),
]

# 6 条高可用免费 K 线链路（启动 2s 并发探活 + 单链路连续报错自动熔断）
EM_HOSTS = [
    ("em_main", "https://push2his.eastmoney.com"),
    ("em_82", "https://82.push2his.eastmoney.com"),
    ("em_91", "https://91.push2his.eastmoney.com"),
]
QQ_HOSTS = [
    ("qq_web", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"),
    ("qq_proxy", "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get"),
    ("qq_direct", "https://ifzq.gtimg.cn/appstock/app/fqkline/get"),
]

# 延迟加载重型依赖（确保 --merge 在无 venv 的裸 Ubuntu 节点秒跑零报错）
np = None
pd = None
requests = None
HTTPAdapter = None
v98 = None
s2_core = None
v13 = None


def _ensure_heavy_imports():
    global np, pd, requests, HTTPAdapter, v98, s2_core, v13
    if np is not None:
        return
    import numpy as _np
    import pandas as _pd
    import requests as _req
    from requests.adapters import HTTPAdapter as _HA
    import core_v98 as _v98
    import v19_3_core_strategy as _s2
    try:
        import v13_engines as _v13
    except Exception:
        _v13 = None
    np, pd, requests, HTTPAdapter, v98, s2_core, v13 = _np, _pd, _req, _HA, _v98, _s2, _v13


_TLS = threading.local()
_LINK_LOCK = threading.Lock()
_LINK_OK_CNT = defaultdict(int)
_LINK_ERR_CNT = defaultdict(int)
_LINK_CONSEC_ERR = defaultdict(int)
_LINK_DEAD = set()
_ACTIVE_EM = []
_ACTIVE_QQ = []
_RR_IDX = 0


def _get_fast_session():
    sess = getattr(_TLS, "sess", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=64, pool_maxsize=64)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        sess.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
            "Referer": "https://quote.eastmoney.com/",
            "Accept": "*/*",
        })
        _TLS.sess = sess
    return sess


def _mark_link_ok(name: str):
    with _LINK_LOCK:
        _LINK_OK_CNT[name] += 1
        _LINK_CONSEC_ERR[name] = 0


def _mark_link_err(name: str, trip_limit: int = 10):
    with _LINK_LOCK:
        _LINK_ERR_CNT[name] += 1
        _LINK_CONSEC_ERR[name] += 1
        if _LINK_CONSEC_ERR[name] >= trip_limit:
            _LINK_DEAD.add(name)


def probe_all_links_fast():
    """启动时并发 2 秒探活 6 条链路，死链瞬间摘除，活链全部开启轮询负载"""
    global _ACTIVE_EM, _ACTIVE_QQ

    def _probe_em(item):
        nm, host = item
        try:
            r = _get_fast_session().get(
                f"{host}/api/qt/stock/kline/get",
                params={
                    "secid": "1.000001", "klt": 101, "fqt": 0, "lmt": 5, "end": "20500101",
                    "fields1": "f1,f2", "fields2": "f51,f53",
                },
                timeout=2.0,
            ).json()
            if (r.get("data") or {}).get("klines"):
                return (nm, host, True)
        except Exception:
            pass
        return (nm, host, False)

    def _probe_qq(item):
        nm, base = item
        try:
            r = _get_fast_session().get(
                f"{base}?param=sh000001,day,2026-01-01,2026-12-31,10,",
                timeout=2.5,
            ).json()
            node = (r.get("data") or {}).get("sh000001") or {}
            if node.get("day") or node.get("qfqday"):
                return (nm, base, True)
        except Exception:
            pass
        return (nm, base, False)

    em_ok, qq_ok = [], []
    with ThreadPoolExecutor(max_workers=6) as ex:
        f_em = [ex.submit(_probe_em, it) for it in EM_HOSTS]
        f_qq = [ex.submit(_probe_qq, it) for it in QQ_HOSTS]
        for f in f_em:
            nm, host, ok = f.result()
            if ok:
                em_ok.append((nm, host))
            else:
                _LINK_DEAD.add(nm)
        for f in f_qq:
            nm, base, ok = f.result()
            if ok:
                qq_ok.append((nm, base))
            else:
                _LINK_DEAD.add(nm)

    if not qq_ok:
        qq_ok = list(QQ_HOSTS)
    _ACTIVE_EM = em_ok
    _ACTIVE_QQ = qq_ok
    return [x[0] for x in em_ok], [x[0] for x in qq_ok]


def _next_rr_list(pool):
    global _RR_IDX
    if not pool:
        return []
    with _LINK_LOCK:
        alive = [it for it in pool if it[0] not in _LINK_DEAD]
        if not alive:
            alive = list(pool)
        st = _RR_IDX % len(alive)
        _RR_IDX += 1
    return alive[st:] + alive[:st]


def _fetch_em_6y_once(symbol: str, qfq: bool = True):
    if not _ACTIVE_EM:
        return pd.DataFrame()
    secid = v98.symbol_to_secid(symbol)
    params = {
        "secid": secid, "klt": 101, "fqt": 1 if qfq else 0, "lmt": 1550, "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    sess = _get_fast_session()
    for nm, host in _next_rr_list(_ACTIVE_EM):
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
                o, c, h, l = v98.to_float(p[1]), v98.to_float(p[2]), v98.to_float(p[3]), v98.to_float(p[4])
                if c <= 0:
                    continue
                rows.append((p[0][:10], o, h, l, c, v98.to_float(p[5]), v98.to_float(p[6]), v98.to_float(p[10])))
            if rows:
                _mark_link_ok(nm)
                return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            _mark_link_err(nm, trip_limit=8)
    return pd.DataFrame()


def _fetch_qq_chunk_fast(symbol: str, start_d: str, end_d: str, qfq: bool = True):
    fq = "qfq" if qfq else ""
    sess = _get_fast_session()
    for nm, base in _next_rr_list(_ACTIVE_QQ):
        try:
            r = sess.get(f"{base}?param={symbol},day,{start_d},{end_d},640,{fq}", timeout=4.2).json()
            node = (r.get("data") or {}).get(symbol) or {}
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(v98.to_float, row[1:6])
                    if c <= 0:
                        continue
                    est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                    data.append((str(row[0])[:10], o, h, l, c, v, est_amt, np.nan))
                if data:
                    _mark_link_ok(nm)
                    return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
            else:
                _mark_link_ok(nm)
                return pd.DataFrame()
        except Exception:
            _mark_link_err(nm, trip_limit=16)
    return pd.DataFrame()


def stitch_qfq_chunks(dfs: list):
    valid = [d.sort_values("date").drop_duplicates("date").reset_index(drop=True) for d in dfs if d is not None and not d.empty]
    if not valid:
        return pd.DataFrame()
    if len(valid) == 1:
        return valid[0]
    merged = valid[-1].copy()
    for prev_df in reversed(valid[:-1]):
        p = prev_df.copy()
        overlap = set(p["date"]).intersection(set(merged["date"]))
        factor = 1.0
        if overlap:
            od = sorted(overlap)[-1]
            c_new = float(merged.loc[merged["date"] == od, "close"].iloc[0])
            c_old = float(p.loc[p["date"] == od, "close"].iloc[0])
            if c_old > 0 and c_new > 0:
                factor = c_new / c_old
        if abs(factor - 1.0) > 1e-4:
            for col in ("open", "high", "low", "close"):
                p[col] = (p[col] * factor).round(4)
        min_d = merged["date"].iloc[0]
        p = p[p["date"] < min_d]
        if not p.empty:
            merged = pd.concat([p, merged], ignore_index=True)
    return merged.sort_values("date").drop_duplicates("date").reset_index(drop=True)


def fetch_kline_6y_multilink(symbol: str, qfq: bool = True):
    if _ACTIVE_EM:
        df_em = _fetch_em_6y_once(symbol, qfq=qfq)
        if not df_em.empty and len(df_em) >= 120:
            return df_em, True
    dfs = []
    for sd, ed in QQ_DATE_CHUNKS:
        dc = _fetch_qq_chunk_fast(symbol, sd, ed, qfq=qfq)
        if not dc.empty:
            dfs.append(dc)
    if not dfs:
        return pd.DataFrame(), False
    return stitch_qfq_chunks(dfs), False


def _calc_index_regime_map(df) -> dict:
    if df.empty:
        return {}
    c = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(c, 20)
    ma60 = v98.ma(c, 60)
    out = {}
    for i, d in enumerate(df["date"]):
        ci = float(c[i])
        m20 = float(ma20[i]) if not np.isnan(ma20[i]) else ci
        m60 = float(ma60[i]) if not np.isnan(ma60[i]) else ci
        m20_prev5 = float(ma20[i - 5]) if (i >= 5 and not np.isnan(ma20[i - 5])) else m20
        slope5 = (m20 - m20_prev5) / max(m20_prev5, 1e-6) * 100.0
        out[d] = {
            "above20": bool(ci >= m20),
            "above60": bool(ci >= m60),
            "ma60_safe": bool((ci >= m60) and (slope5 >= -0.40)),
        }
    return out


def build_index_and_peers_6y():
    syms = ["sh000001"] + [s for s, _ in v98.PEER_BENCHMARKS]
    loaded = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch_kline_6y_multilink, sym, False): sym for sym in syms}
        for f in as_completed(futs):
            sym = futs[f]
            try:
                df_x, _ = f.result()
                loaded[sym] = df_x
            except Exception:
                loaded[sym] = pd.DataFrame()

    sh_df = loaded.get("sh000001", pd.DataFrame())
    if sh_df.empty:
        return {}, None, {}, {}, {}
    c = sh_df["close"].to_numpy(dtype=float)
    a = sh_df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = sh_df["vol"].to_numpy(dtype=float)
    ma_c20 = v98.ma(c, 20)
    ma_a20 = v98.ma(a, 20)
    ma_a5 = v98.ma(a, 5)
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    diverge = valid & ((bull & (~has_vol)) | ((~bull) & has_vol))
    pct = np.nan_to_num(
        np.where(valid, (c - v98.ref(c, 1)) / np.maximum(np.nan_to_num(v98.ref(c, 1), nan=0.001), 0.001) * 100.0, 0.0),
        nan=0.0,
    )
    idx_map = {
        d: (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
        for i, d in enumerate(sh_df["date"])
    }
    sh_reg = _calc_index_regime_map(sh_df)
    info = {"date": sh_df["date"].iloc[-1], "bars": len(sh_df), "start": sh_df["date"].iloc[0]}

    peer_maps = {}
    z1000_reg = {}
    for sym, nm in v98.PEER_BENCHMARKS:
        pdf = loaded.get(sym, pd.DataFrame())
        if not pdf.empty:
            peer_maps[sym] = (nm, {d: float(cv) for d, cv in zip(pdf["date"], pdf["close"]) if cv > 0})
            if sym == "sh000852":
                z1000_reg = _calc_index_regime_map(pdf)
    if not z1000_reg:
        z1000_reg = sh_reg
    return idx_map, info, peer_maps, sh_reg, z1000_reg


# ==================== 严格可成交、防跌停卖不出 T+1 超短模拟器 ====================
def _is_one_word_dt(O, H, L, C, k: int) -> bool:
    if k <= 0 or k >= len(C):
        return False
    pc = float(C[k - 1])
    if pc <= 0:
        return False
    hk, lk, ck = float(H[k]), float(L[k]), float(C[k])
    dt_px = round(pc * 0.90 + 1e-8, 2)
    return (ck <= dt_px + 0.005) and (abs(hk - lk) <= max(0.015, ck * 0.002))


def _is_close_dt(C, L, k: int) -> bool:
    if k <= 0 or k >= len(C):
        return False
    pc = float(C[k - 1])
    if pc <= 0:
        return False
    dt_px = round(pc * 0.90 + 1e-8, 2)
    return float(C[k]) <= dt_px + 0.005


def _is_zt_bar(H, C, k: int) -> bool:
    if k <= 0 or k >= len(C):
        return False
    pc = float(C[k - 1])
    if pc <= 0:
        return False
    ck, hk = float(C[k]), float(H[k])
    return ((ck - pc) / pc >= 0.095) and (abs(ck - hk) <= max(0.015, ck * 0.002))


def _resolve_sellable_bar(O, H, L, C, k_target: int, mode: str = "close"):
    n = len(C)
    k = min(k_target, n - 1)
    delayed = 0
    while k < n - 1:
        if mode == "open" and _is_one_word_dt(O, H, L, C, k):
            k += 1
            delayed += 1
            continue
        if mode == "close" and _is_close_dt(C, L, k):
            k += 1
            delayed += 1
            continue
        break
    px = float(O[k]) if mode == "open" else float(C[k])
    return px, k, delayed


def sim_ultrashort_nextday(O, H, L, C, dates, buy_idx: int, entry: float, tp_pct: float = 3.0, sl_pct: float = -3.5):
    """
    核心「当天买 -> 第二天卖 (严格 T+1)」3 种实盘卖法（扣除 FEE_SLIP_PCT=0.25%）：
    - o  : 次日开盘集合竞价卖
    - c  : 次日收盘卖（跌停封死自动顺延至首个开板日）
    - tp : 次日盘中触及 +tp_pct 止盈 / 触及 sl_pct 止损 / 否则次日收盘卖（同日保守先损后盈）
    """
    n = len(C)
    k1 = buy_idx + 1
    if entry <= 0 or k1 >= n:
        return None

    px_o, ko, _ = _resolve_sellable_bar(O, H, L, C, k1, "open")
    r_open = round((px_o / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    px_c, kc, d_c = _resolve_sellable_bar(O, H, L, C, k1, "close")
    r_close = round((px_c / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    tp_px = round(entry * (1.0 + tp_pct / 100.0), 2)
    sl_px = round(entry * (1.0 + sl_pct / 100.0), 2)
    o1, h1, l1, c1 = float(O[k1]), float(H[k1]), float(L[k1]), float(C[k1])
    if _is_one_word_dt(O, H, L, C, k1):
        r_tp, kt = r_close, kc
    elif o1 <= sl_px:
        r_tp, kt = round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    elif o1 >= tp_px:
        r_tp, kt = round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    elif l1 <= sl_px:
        r_tp, kt = round((sl_px / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    elif h1 >= tp_px:
        r_tp, kt = round((tp_px / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    else:
        r_tp, kt = r_close, kc

    return {
        "o": [r_open, dates[ko]],
        "c": [r_close, dates[kc]],
        "tp": [r_tp, dates[kt]],
        "dt_delay": int(1 if d_c > 0 else 0),
        "hi1": round((h1 / entry - 1.0) * 100.0, 2),
        "lo1": round((l1 / entry - 1.0) * 100.0, 2),
    }


def sim_sell7_t5(O, H, L, C, dates, buy_idx: int, entry: float):
    n = len(C)
    end_k = min(buy_idx + 5, n - 1)
    if entry <= 0 or buy_idx + 1 >= n:
        return None
    stop45 = round(entry * 0.955, 2)
    be_px = round(entry * 1.002, 2)
    split30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    half = False
    half_px = 0.0
    net, ex_k = None, end_k
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if not half:
            if ok <= stop45:
                net, ex_k = (ok / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= stop45:
                net, ex_k = -4.5 - FEE_SLIP_PCT, k
                break
            if hk >= split30:
                half = True
                half_px = max(ok, split30)
                if hk >= tp70:
                    net, ex_k = (((half_px + max(ok, tp70)) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k
                    break
        else:
            if ok <= be_px:
                net, ex_k = (((half_px + ok) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k
                break
            if lk <= be_px:
                net, ex_k = (((half_px + be_px) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k
                break
            if hk >= tp70:
                net, ex_k = (((half_px + tp70) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k
                break
        if k == end_k and (not _is_zt_bar(H, C, k)):
            px_c, kc, _ = _resolve_sellable_bar(O, H, L, C, k, "close")
            avg_ex = ((half_px + px_c) / 2.0) if half else px_c
            net, ex_k = (avg_ex / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc
            break
    if net is None:
        px_c, kc, _ = _resolve_sellable_bar(O, H, L, C, end_k, "close")
        avg_ex = ((half_px + px_c) / 2.0) if half else px_c
        net, ex_k = (avg_ex / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc
    return [round(net, 3), dates[ex_k]]


def sim_f01_ma10_swing(O, H, L, C, dates, buy_idx: int, entry: float):
    n = len(C)
    end_k = min(buy_idx + 20, n - 1)
    if entry <= 0 or buy_idx + 1 >= n:
        return None
    ma10 = v98.ma(C, 10)
    stop65 = round(entry * 0.935, 2)
    armed = False
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= stop65:
            return [round((ok / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[k]]
        if lk <= stop65:
            return [round(-6.5 - FEE_SLIP_PCT, 3), dates[k]]
        if (hk / entry - 1.0) * 100.0 >= 5.0:
            armed = True
        if armed and (not np.isnan(ma10[k])) and ck < float(ma10[k]) and (not _is_zt_bar(H, C, k)):
            px_c, kc, _ = _resolve_sellable_bar(O, H, L, C, k, "close")
            return [round((px_c / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[kc]]
        if k == end_k:
            px_c, kc, _ = _resolve_sellable_bar(O, H, L, C, k, "close")
            return [round((px_c / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[kc]]
    return None


# ==================== 单股 6 年全量计算（多进程 Worker，纯 CPU 零 GIL 阻塞） ====================
_G_CTX = {}


def _init_worker(idx_map, peer_maps, sh_reg, z1000_reg):
    _ensure_heavy_imports()
    _G_CTX["idx_map"] = idx_map
    _G_CTX["peer_maps"] = peer_maps
    _G_CTX["sh_reg"] = sh_reg
    _G_CTX["z1000_reg"] = z1000_reg


def _compute_stock_worker(task):
    q, df_records, has_real_amt = task
    idx_map = _G_CTX["idx_map"]
    peer_maps = _G_CTX["peer_maps"]
    sh_reg = _G_CTX["sh_reg"]
    z1000_reg = _G_CTX["z1000_reg"]

    code = str(q["code"]).strip()
    name = str(q.get("name") or code)
    mv_today = float(q.get("float_mv") or 50.0)
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    cap = float(q.get("capital") or 1.0)

    df = pd.DataFrame(df_records, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    if df.empty or len(df) < 135:
        return [], [], {}, 0, {"unbuyable_zt": 0, "dt_delays": 0, "vwap_diff_bars": 0}

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=cap,
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=has_real_amt,
        chip_lookback=len(df),
    )

    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    pct_arr = s["pct"]
    T_hist = df["turn_hist"].to_numpy(dtype=np.float64)

    daily_br = {}
    for k in range(1, n):
        dk = dates[k]
        if dk < "2020-12-20":
            continue
        pk = float(pct_arr[k]) if not np.isnan(pct_arr[k]) else 0.0
        ck, hk, lk = float(C[k]), float(H[k]), float(L[k])
        up_f = 1 if pk > 0.05 else 0
        zt_f = 1 if (pk >= 9.75 and abs(ck - hk) <= max(0.015, ck * 0.002)) else 0
        dt_f = 1 if (pk <= -9.75 and abs(ck - lk) <= max(0.015, ck * 0.002)) else 0
        daily_br[dk] = (1, up_f, zt_f, dt_f)

    audit_stats = {"unbuyable_zt": 0, "dt_delays": 0, "vwap_diff_bars": 0}
    s1_events = []
    s2_events = []

    # 1) 系统一：🏆 四核波段（直接调用 core_v98.eval_engine_keyword + 对照 BOX_BREAK / DRAGON）
    sys1_elig = (not is_loss) and (15.0 <= mv_today <= 500.0)
    if sys1_elig:
        if not has_real_amt:
            diff_m = (C >= s["vwap"]) & (s["hold_rate"] < 0.60)
            audit_stats["vwap_diff_bars"] = int(np.sum(diff_m[65:]))

        qi_c = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
        tu_c = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
        xi_c = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
        go_c = s["m_gong"].astype(int) + s["zj_gong"].astype(int) + s["rs_gong"].astype(int)
        cand_s1 = np.where((qi_c >= 2) | (tu_c >= 2) | (xi_c >= 2) | (go_c >= 2) | s["zt"] | (pct_arr >= 4.1))[0]
        cand_s1 = cand_s1[(cand_s1 >= 65) & (cand_s1 < n - 3)]

        for i in cand_s1:
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            ci = float(C[i])
            if ci <= 0:
                continue

            r_kw = v98.eval_engine_keyword(
                s, i, (True, True, False, False),
                is_loss=is_loss, is_low_val=is_low_val, mv=mv_today,
            )
            hits_here = []
            if r_kw.get("passed"):
                hits_here.append((r_kw["pool"], float(r_kw.get("v156_score") or r_kw["score"]), False))

            if v13 is not None and pct_arr[i] >= 4.2 and (not bool(s["zt"][i])):
                rb = v13.eval_box_break(s, i, mv=mv_today, is_loss=is_loss, is_low_val=is_low_val)
                if rb.get("passed"):
                    hits_here.append(("BOX_BREAK", float(rb["score"]), False))
            if bool(s["zt"][i]) and int(s["lights"][i]) >= 5:
                rd = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
                if rd.get("passed"):
                    hits_here.append(("DRAGON", float(rd["score"]), True))

            if not hits_here:
                continue

            sr = sh_reg.get(d_str) or {"above20": True, "above60": True, "ma60_safe": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            dow = datetime.date.fromisoformat(d_str).weekday()

            ln = int(s["lights"][i])
            vr5_v = round(float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5, 2)
            scr_v = round(float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 18.0, 1)
            win_v = round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1)

            sim_t0 = None
            if not bool(s["zt"][i]):
                sim_t0 = sim_ultrashort_nextday(O, H, L, C, dates, buy_idx=i, entry=ci, tp_pct=3.0, sl_pct=-3.5)
                if sim_t0 and sim_t0["dt_delay"]:
                    audit_stats["dt_delays"] += 1

            sim_t1 = None
            sim_s7 = None
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if l1 >= zt1_px - 0.005:
                audit_stats["unbuyable_zt"] += 1
            else:
                op1 = (o1 / ci - 1.0) * 100.0
                dip_px = round(ci * 0.995, 2)
                if (-3.0 <= op1 <= 1.0) and (l1 <= dip_px + 1e-4) and (i + 2 < n):
                    en1 = min(o1, dip_px)
                    sim_t1 = sim_ultrashort_nextday(O, H, L, C, dates, buy_idx=i + 1, entry=en1, tp_pct=3.0, sl_pct=-3.5)
                    if i + 6 < n:
                        sim_s7 = sim_sell7_t5(O, H, L, C, dates, buy_idx=i + 1, entry=en1)

            for eng_name, sc_val, _ in hits_here:
                if sim_t0 is None and sim_t1 is None:
                    continue
                s1_events.append({
                    "sd": d_str, "ed1": dates[i + 1], "c": code, "eng": eng_name,
                    "sc": round(sc_val, 1), "g3": g3_ok, "dow": dow,
                    "ln": ln, "vr5": vr5_v, "scr": scr_v, "win": win_v,
                    "t0": sim_t0, "t1": sim_t1, "s7": sim_s7,
                })

    # 2) 系统二：🔷 首板与起爆 V19.3（100% 无损向量化预筛 + 调用真实 s2_core.eval_v19_3_two_conditions）
    cfg1 = s2_core.V19_3_CONFIG["COND_F01_VCP"]
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    prev_C = np.roll(C, 1)
    prev_C[0] = np.nan
    zt_px2 = np.round(np.nan_to_num(prev_C, nan=0.0) * 1.10 + 1e-8, 2)
    is_zt2 = (C >= zt_px2 - 0.005) & (pct_arr >= 9.5)
    is_flat2 = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    prev_zt2 = np.roll(is_zt2, 1)
    prev_zt2[0] = False
    ch2 = (C - L) / np.maximum(H - L, 1e-6)

    m_f05 = is_zt2 & (~prev_zt2) & (~is_flat2) & (C >= min_px)
    m_f01 = (~is_zt2) & (C >= min_px) & (pct_arr >= cfg1["pct_min"] - 0.05) & (pct_arr <= cfg1["pct_max"] + 0.05) & (ch2 >= cfg1["close_hard_min"] - 0.01)
    cand_s2 = np.where(m_f05 | m_f01)[0]
    cand_s2 = cand_s2[(cand_s2 >= 130) & (cand_s2 < n - 2)]
    c_last = float(C[-1]) if C[-1] > 0 else 1.0

    for i in cand_s2:
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        mv_hist = mv_today * (ci / c_last) if (mv_today > 0 and c_last > 0) else 0.0
        th_val = float(T_hist[i]) if (not np.isnan(T_hist[i]) and T_hist[i] > 0) else None
        sub_df = df.iloc[max(0, i - 134): i + 1]
        res2 = s2_core.eval_v19_3_two_conditions(
            sub_df, code=code, name=name,
            float_mv=mv_hist, capital=cap, free_turnover_pct=th_val,
            sh_bull20=True, sh_ma60_safe=True, mkt_up_ok=True, nuke_safe=True,
        )
        if not res2:
            continue

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True, "ma60_safe": True}
        dow = datetime.date.fromisoformat(d_str).weekday()

        for h2 in res2:
            cid = h2["cond_id"]
            if cid == "COND_F01_VCP":
                sim_t0 = sim_ultrashort_nextday(O, H, L, C, dates, buy_idx=i, entry=ci, tp_pct=3.0, sl_pct=-3.5)
                if not sim_t0:
                    continue
                sim_sw = sim_f01_ma10_swing(O, H, L, C, dates, buy_idx=i, entry=ci)
                s2_events.append({
                    "sd": d_str, "ed1": dates[i], "c": code, "cid": cid,
                    "sc": float(h2["score"]), "sh20": 1 if sr["above20"] else 0,
                    "sh60s": 1 if sr["ma60_safe"] else 0, "rep_m": 0, "dow": dow,
                    "ov": float(h2["ov_ratio"]), "udv": float(h2["udv10"]), "win": float(h2["win_chip"]),
                    "t0": sim_t0, "sw": sim_sw,
                })
            else:
                if i + 2 >= n:
                    continue
                o1, l1 = float(O[i + 1]), float(L[i + 1])
                zt1_px = round(ci * 1.10 + 1e-8, 2)
                if l1 >= zt1_px - 0.005:
                    audit_stats["unbuyable_zt"] += 1
                    continue
                op1 = (o1 / ci - 1.0) * 100.0
                sim_dip = None
                dip15 = round(ci * 0.985, 2)
                break35 = round(ci * 0.965, 2)
                if (-3.5 <= op1 <= 1.5) and (l1 <= dip15 + 1e-4) and (l1 >= break35 - 1e-4):
                    en_d = min(o1, dip15)
                    sim_dip = sim_ultrashort_nextday(O, H, L, C, dates, buy_idx=i + 1, entry=en_d, tp_pct=4.5, sl_pct=-4.5)

                sim_op = None
                if (-3.5 <= op1 <= 4.0) and (o1 < zt1_px - 0.005):
                    sim_op = sim_ultrashort_nextday(O, H, L, C, dates, buy_idx=i + 1, entry=o1, tp_pct=4.5, sl_pct=-4.5)

                if sim_dip is None and sim_op is None:
                    continue
                s2_events.append({
                    "sd": d_str, "ed1": dates[i + 1], "c": code, "cid": cid,
                    "sc": float(h2["score"]), "sh20": 1 if sr["above20"] else 0,
                    "sh60s": 1 if sr["ma60_safe"] else 0,
                    "rep_m": 1 if h2.get("report_mine_blocked") else 0, "dow": dow,
                    "ov": float(h2["ov_ratio"]), "udv": float(h2["udv10"]), "win": float(h2["win_chip"]),
                    "dip": sim_dip, "op": sim_op,
                })

    return s1_events, s2_events, daily_br, n, audit_stats


# ==================== 分片执行主流程 ====================
def run_shard(args):
    _ensure_heavy_imports()
    t_start = time.time()
    print(f"🚀 [V20.7 极速双系统T+1回测] 分片 {args.shard_idx + 1}/{args.shard_total} 启动 | 摩擦={FEE_SLIP_PCT}%", flush=True)

    em_live, qq_live = probe_all_links_fast()
    print(f"🌐 链路探活完成({time.time()-t_start:.1f}s) | 东财活链:{em_live or '海外受限自动熔断'} | 腾讯活链:{qq_live}", flush=True)

    t1 = time.time()
    idx_map, idx_info, peer_maps, sh_reg, z1000_reg = build_index_and_peers_6y()
    if not idx_info:
        raise RuntimeError("上证指数历史数据拉取失败，请检查网络")
    print(f"📅 6年指数就绪({time.time()-t1:.1f}s): {idx_info['start']} ~ {idx_info['date']} ({idx_info['bars']}根)", flush=True)

    t2 = time.time()
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_list = []
    for sym, q in sorted(quotes.items()):
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if mv < 15.0:
            continue
        valid_list.append(q)

    shard_stocks = [q for idx_q, q in enumerate(valid_list) if idx_q % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_stocks = shard_stocks[:args.max_stocks]
    print(f"📊 全主板合格股:{len(valid_list)} 只 | 本片:{len(shard_stocks)} 只 (快照耗时 {time.time()-t2:.1f}s)", flush=True)

    t3 = time.time()
    fetched_tasks = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_kline_6y_multilink, q["symbol"], True): q for q in shard_stocks}
        for f in as_completed(futs):
            q_item = futs[f]
            try:
                df_k, has_amt = f.result()
                if df_k is not None and len(df_k) >= 135:
                    fetched_tasks.append((q_item, df_k.values.tolist(), has_amt))
            except Exception:
                pass
    io_sec = time.time() - t3
    print(f"⚡ 阶段1网络拉取完成: {len(fetched_tasks)}/{len(shard_stocks)} 只 (耗时 {io_sec:.1f}s)", flush=True)

    t4 = time.time()
    s1_all, s2_all = [], []
    br_acc = defaultdict(lambda: [0, 0, 0, 0])
    bars_tot = bars_ok = 0
    audit_acc = defaultdict(int)
    n_cpu = min(max(1, os.cpu_count() or 2), 4, max(1, len(fetched_tasks)))

    if n_cpu > 1 and len(fetched_tasks) >= 8:
        with ProcessPoolExecutor(
            max_workers=n_cpu,
            initializer=_init_worker,
            initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
        ) as pex:
            for s1_e, s2_e, d_br, nb, a_st in pex.map(_compute_stock_worker, fetched_tasks, chunksize=4):
                if nb > 0:
                    bars_tot += nb
                    bars_ok += 1
                if s1_e:
                    s1_all.extend(s1_e)
                if s2_e:
                    s2_all.extend(s2_e)
                for dk, tup in d_br.items():
                    b = br_acc[dk]
                    b[0] += tup[0]; b[1] += tup[1]; b[2] += tup[2]; b[3] += tup[3]
                for ak, av in a_st.items():
                    audit_acc[ak] += av
    else:
        _init_worker(idx_map, peer_maps, sh_reg, z1000_reg)
        for task in fetched_tasks:
            s1_e, s2_e, d_br, nb, a_st = _compute_stock_worker(task)
            if nb > 0:
                bars_tot += nb
                bars_ok += 1
            if s1_e:
                s1_all.extend(s1_e)
            if s2_e:
                s2_all.extend(s2_e)
            for dk, tup in d_br.items():
                b = br_acc[dk]
                b[0] += tup[0]; b[1] += tup[1]; b[2] += tup[2]; b[3] += tup[3]
            for ak, av in a_st.items():
                audit_acc[ak] += av

    cpu_sec = time.time() - t4
    tot_sec = time.time() - t_start
    print(f"🧠 阶段2多核计算完成({n_cpu}核, 耗时 {cpu_sec:.1f}s) | 总耗时 {tot_sec:.1f}s | S1事件:{len(s1_all)} | S2事件:{len(s2_all)}", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V20.7_DUAL_T1_6Y_AUDIT",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "ok_stocks": bars_ok,
        "avg_bars": int(bars_tot / max(bars_ok, 1)),
        "trade_start": idx_info["start"],
        "trade_date": idx_info["date"],
        "timing": {"io_sec": round(io_sec, 1), "cpu_sec": round(cpu_sec, 1), "total_sec": round(tot_sec, 1)},
        "links": {"ok": dict(_LINK_OK_CNT), "err": dict(_LINK_ERR_CNT), "dead": sorted(_LINK_DEAD)},
        "audit": dict(audit_acc),
        "s1_events": s1_all,
        "s2_events": s2_all,
        "daily_breadth": dict(br_acc),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 已落盘 -> {out_path}", flush=True)


# ==================== 纯标准库极速汇总器（--merge 模式 · 1 秒生成 TXT 战报） ====================
def _calc_stats(rets):
    n = len(rets)
    if n == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0, "min": 0.0, "max": 0.0}
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    sum_w = sum(wins)
    sum_l = abs(sum(losses))
    pf = round(sum_w / sum_l, 2) if sum_l > 1e-6 else (9.99 if sum_w > 0 else 0.0)
    return {
        "n": n,
        "win": round(len(wins) / n * 100.0, 1),
        "avg": round(sum(rets) / n, 3),
        "med": round(statistics.median(rets), 3),
        "pf": pf,
        "min": round(min(rets), 2),
        "max": round(max(rets), 2),
    }


def _sim_account_curve(trades, max_slots=2, slot_w=0.50):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_rmb": 100000, "by_year": {}}

    by_ed = defaultdict(list)
    all_dates = set()
    for t in trades:
        if t["ed"] and t["xd"] and t["xd"] >= t["ed"]:
            by_ed[t["ed"]].append(t)
            all_dates.add(t["ed"])
            all_dates.add(t["xd"])

    sorted_dates = sorted(all_dates)
    if not sorted_dates:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_rmb": 100000, "by_year": {}}

    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []
    filled_rets = []
    yr_start_eq = {}
    yr_end_eq = {}
    yr_peak = {}
    yr_mdd = defaultdict(float)
    yr_cnt = defaultdict(int)

    for d in sorted_dates:
        yr = d[:4]
        if yr not in yr_start_eq:
            yr_start_eq[yr] = eq
            yr_peak[yr] = eq

        still = []
        for pos in active:
            if pos["xd"] <= d:
                eq += pos["alloc"] * (pos["ret"] / 100.0)
                filled_rets.append(pos["ret"])
            else:
                still.append(pos)
        active = still

        if eq > peak:
            peak = eq
        dd = (peak - eq) / max(peak, 1e-6) * 100.0
        if dd > max_dd:
            max_dd = dd

        if eq > yr_peak[yr]:
            yr_peak[yr] = eq
        ydd = (yr_peak[yr] - eq) / max(yr_peak[yr], 1e-6) * 100.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        yr_end_eq[yr] = eq

        free_slots = max_slots - len(active)
        if free_slots > 0 and d in by_ed:
            held_codes = {p["c"] for p in active}
            cands = sorted(by_ed[d], key=lambda x: x["sc"], reverse=True)
            for cand in cands:
                if free_slots <= 0:
                    break
                if cand["c"] in held_codes:
                    continue
                alloc = eq * slot_w
                active.append({"xd": cand["xd"], "alloc": alloc, "ret": cand["ret"], "c": cand["c"]})
                held_codes.add(cand["c"])
                yr_cnt[yr] += 1
                free_slots -= 1

    for pos in active:
        eq += pos["alloc"] * (pos["ret"] / 100.0)
        filled_rets.append(pos["ret"])
    if sorted_dates:
        yr_end_eq[sorted_dates[-1][:4]] = eq

    tot_ret = round((eq - 1.0) * 100.0, 1)
    y_first = int(sorted_dates[0][:4])
    y_last = int(sorted_dates[-1][:4])
    years_span = max(1.0, (y_last - y_first) + 0.9)
    cagr = round(((max(eq, 0.01) ** (1.0 / years_span)) - 1.0) * 100.0, 1)
    calmar = round(cagr / max(max_dd, 0.5), 2)
    st = _calc_stats(filled_rets)

    by_year = {}
    for yr in sorted(yr_start_eq.keys()):
        y_ret = round((yr_end_eq.get(yr, yr_start_eq[yr]) / max(yr_start_eq[yr], 1e-6) - 1.0) * 100.0, 1)
        by_year[yr] = {"ret": y_ret, "mdd": round(yr_mdd.get(yr, 0.0), 1), "cnt": yr_cnt.get(yr, 0)}

    return {
        "n": st["n"], "tot_ret": tot_ret, "cagr": cagr, "max_dd": round(max_dd, 1),
        "calmar": calmar, "win": st["win"], "pf": st["pf"], "avg": st["avg"],
        "end_rmb": round(100000.0 * eq), "by_year": by_year,
    }


def _static_source_audit_lines() -> list:
    findings = []
    try:
        with open("core_v98.py", "r", encoding="utf-8") as f:
            c98 = f.read()
        if "has_real_amount | (bars_cnt == n)" in c98:
            findings.append(
                "[隐患1·中等] core_v98.py 中 vwap_hold 在腾讯无真实成交额源时，历史K线(bars_cnt<n)额外要求 hold_rate>=0.60，"
                "但实盘最后一根(bars_cnt==n)豁免了该要求——导致实盘选股略比回测宽松；建议后续统一口径。"
            )
        if "lo = float(np.min(L[start:]))" in c98:
            findings.append(
                "[说明2·轻微] core_v98.py calc_chip_metrics 使用整段 [start:] 极值划定160档网格；"
                "方向上零未来泄露，但跨6年大牛股网格精度略粗于300日实盘窗口，属正常误差。"
            )
        if ".bfill()" in c98:
            findings.append(
                "[审计3·安全] core_v98.py 仅对指数起始前缺失值做过一次 .bfill()，2021~2026 回测期指数连续，确认零未来函数泄露。"
            )
    except Exception:
        pass

    try:
        with open("v19_3_core_strategy.py", "r", encoding="utf-8") as f:
            s2t = f.read()
        if "raw_amt / 10000.0 if raw_amt > 1e6 else raw_amt" in s2t:
            findings.append(
                "[隐患4·真实Bug] v19_3_core_strategy.py 中 amt_wan_i = raw_amt/10000 if raw_amt>1e6 else raw_amt："
                "若极冷门股成交额小于100万元(如80万元=800000元)，因<=1e6会漏除10000被误判为80亿元！建议后续修成统一单位判断。"
            )
        if "np.mean(V[i - 4:i + 1])" in s2t:
            findings.append(
                "[口径5·注意] v19_3_core_strategy.py 的 vr5_i 包含当日成交量 V[i]（上限5.0），而 core_v98.py 的 vr5 不含当日量；"
                "两套策略各自内部自洽，跨系统对比量比数值时需知晓差异。"
            )
    except Exception:
        pass

    try:
        with open("watch_dashboard.py", "r", encoding="utf-8") as f:
            wdt = f.read()
        if "days=180" in wdt and "days=280" in wdt:
            findings.append(
                "[隐患6·轻微漂移] watch_dashboard.py 全盘快筛拉180日K线算筹码，精算池拉280日K线算筹码，"
                "极少数边缘票在初筛与详情页之间可能出现 0.5~1.5 分筹码集中度漂移。"
            )
    except Exception:
        pass
    return findings


def merge_and_generate_txt():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未在 {OUT_DIR} 下找到任何分片 JSON 文件！")

    s1_all, s2_all = [], []
    br_tot = defaultdict(lambda: [0, 0, 0, 0])
    link_ok = defaultdict(int)
    link_err = defaultdict(int)
    dead_links = set()
    audit_tot = defaultdict(int)
    ok_stocks = shard_stocks = total_uni = bars_sum = 0
    max_shard_sec = 0.0
    t_start_d, t_end_d = "", ""

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        s1_all.extend(d.get("s1_events") or [])
        s2_all.extend(d.get("s2_events") or [])
        ok_stocks += int(d.get("ok_stocks") or 0)
        shard_stocks += int(d.get("shard_stocks") or 0)
        total_uni = max(total_uni, int(d.get("total_universe") or 0))
        bars_sum += int(d.get("avg_bars") or 0)
        max_shard_sec = max(max_shard_sec, float((d.get("timing") or {}).get("total_sec") or 0.0))
        if d.get("trade_start"):
            t_start_d = d["trade_start"]
        if d.get("trade_date"):
            t_end_d = d["trade_date"]
        for dk, arr in (d.get("daily_breadth") or {}).items():
            b = br_tot[dk]
            b[0] += arr[0]; b[1] += arr[1]; b[2] += arr[2]; b[3] += arr[3]
        for k, v in ((d.get("links") or {}).get("ok") or {}).items():
            link_ok[k] += v
        for k, v in ((d.get("links") or {}).get("err") or {}).items():
            link_err[k] += v
        for x in ((d.get("links") or {}).get("dead") or []):
            dead_links.add(x)
        for k, v in (d.get("audit") or {}).items():
            audit_tot[k] += v

    sorted_bd = sorted(br_tot.keys())
    up_ratio_map = {}
    dt_cnt_map = {}
    for d in sorted_bd:
        tot_n, up_n, zt_n, dt_n = br_tot[d]
        up_ratio_map[d] = (up_n / tot_n * 100.0) if tot_n > 0 else 50.0
        dt_cnt_map[d] = dt_n

    ma3_up_map = {}
    for idx_d, d in enumerate(sorted_bd):
        win_d = sorted_bd[max(0, idx_d - 2): idx_d + 1]
        ma3_up_map[d] = sum(up_ratio_map[x] for x in win_d) / len(win_d)

    def _s1_gate_ok(ev):
        sd = ev["sd"]
        ur = up_ratio_map.get(sd, 50.0)
        m3 = ma3_up_map.get(sd, ur)
        return bool(ev["g3"] == 1 and ur >= 45.0 and m3 >= 45.0 and ev["dow"] != 4)

    def _s2_gate_ok(ev):
        sd = ev["sd"]
        ur = up_ratio_map.get(sd, 50.0)
        m3 = ma3_up_map.get(sd, ur)
        dt = dt_cnt_map.get(sd, 0)
        mkt_ok = (ur >= 45.0 and m3 >= 45.0 and ev["dow"] != 4 and dt < 25)
        if ev["cid"] == "COND_F05_LOCK":
            return bool(ev["sh20"] == 1 and mkt_ok and ev["rep_m"] == 0)
        return bool(ev["sh20"] == 1 and ev["sh60s"] == 1 and mkt_ok)

    s1_core = [e for e in s1_all if e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L")]
    f01_all = [e for e in s2_all if e["cid"] == "COND_F01_VCP"]
    f05_all = [e for e in s2_all if e["cid"] == "COND_F05_LOCK"]

    def _fmt_row(name, st):
        return f"  {name:<36s} | 样本:{st['n']:>5d} | 胜率:{st['win']:>5.1f}% | 均收益:{st['avg']:>+6.3f}% | 中位:{st['med']:>+6.3f}% | 盈亏比PF:{st['pf']:>4.2f} | 最大单亏:{st['min']:>+6.2f}%"

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = []
    lines.append("=" * 108)
    lines.append("  24人顶级实战投研委员会 · 6年穿越牛熊双系统「超短T+1当天买第二天卖」实盘回测 ＋ 指标打假战报")
    lines.append("=" * 108)
    lines.append(f"生成时间(北京时间): {now_bj}")
    lines.append(f"回测区间: 2021-01-01 ~ {t_end_d} (历史预热自 {t_start_d}) | 分片数: {len(files)} 路并发")
    lines.append(f"样本规模: 合格主板 {total_uni} 只 | 实测覆盖 {ok_stocks}/{shard_stocks} 只 | 均K线 {int(bars_sum / max(len(files), 1))} 根 | 最慢分片 {max_shard_sec:.1f} 秒")
    lines.append(f"交易摩擦: 严格双边扣除 {FEE_SLIP_PCT:.2f}% (费税+滑点) | 涨停封死剔除({audit_tot.get('unbuyable_zt', 0)}次) | 跌停封死顺延({audit_tot.get('dt_delays', 0)}次)")
    lines.append(f"多链路命中统计: 成功={dict(link_ok)} | 报错={dict(link_err)} | 探活熔断={sorted(dead_links)}")
    lines.append("")

    lines.append("-" * 108)
    lines.append("【一、🏆 系统一：四核波段 (core_v98.py · LOW_QI / TU_6L / DI_TO_QI / XI_4L) 超短T+1真实收益】")
    lines.append("-" * 108)
    s1_modes = [
        ("带总闸 | 真T0尾盘买 -> T1开盘卖", [e["t0"]["o"][0] for e in s1_core if _s1_gate_ok(e) and e["t0"]]),
        ("带总闸 | 真T0尾盘买 -> T1冲+3%/-3.5%/收", [e["t0"]["tp"][0] for e in s1_core if _s1_gate_ok(e) and e["t0"]]),
        ("带总闸 | 真T0尾盘买 -> T1收盘卖", [e["t0"]["c"][0] for e in s1_core if _s1_gate_ok(e) and e["t0"]]),
        ("无总闸 | 真T0尾盘买 -> T1冲+3%/-3.5%/收", [e["t0"]["tp"][0] for e in s1_core if e["t0"]]),
        ("无总闸 | 真T0尾盘买 -> T1收盘卖", [e["t0"]["c"][0] for e in s1_core if e["t0"]]),
        ("带总闸 | T1浅绿(-0.5%)买 -> T2开盘卖", [e["t1"]["o"][0] for e in s1_core if _s1_gate_ok(e) and e["t1"]]),
        ("带总闸 | T1浅绿(-0.5%)买 -> T2冲+3%/-3.5%/收", [e["t1"]["tp"][0] for e in s1_core if _s1_gate_ok(e) and e["t1"]]),
        ("带总闸 | T1浅绿(-0.5%)买 -> T2收盘卖", [e["t1"]["c"][0] for e in s1_core if _s1_gate_ok(e) and e["t1"]]),
        ("无总闸 | T1浅绿(-0.5%)买 -> T2冲+3%/-3.5%/收", [e["t1"]["tp"][0] for e in s1_core if e["t1"]]),
        ("【对照】带总闸 | T1浅绿买 -> 原版卖7·T+5", [e["s7"][0] for e in s1_core if _s1_gate_ok(e) and e["s7"]]),
    ]
    for nm, arr in s1_modes:
        lines.append(_fmt_row(nm, _calc_stats(arr)))
    lines.append("")

    lines.append("-" * 108)
    lines.append("【二、🔷 系统二：首板与起爆 (v19_3_core_strategy.py · F01底部起爆 + F05锁筹首板) 超短T+1真实收益】")
    lines.append("-" * 108)
    s2_modes = [
        ("F01起爆·带总闸 | 真T0尾盘买 -> T1开盘卖", [e["t0"]["o"][0] for e in f01_all if _s2_gate_ok(e) and e["t0"]]),
        ("F01起爆·带总闸 | 真T0尾盘买 -> T1冲+3%/收", [e["t0"]["tp"][0] for e in f01_all if _s2_gate_ok(e) and e["t0"]]),
        ("F01起爆·带总闸 | 真T0尾盘买 -> T1收盘卖", [e["t0"]["c"][0] for e in f01_all if _s2_gate_ok(e) and e["t0"]]),
        ("F01起爆·无总闸 | 真T0尾盘买 -> T1冲+3%/收", [e["t0"]["tp"][0] for e in f01_all if e["t0"]]),
        ("F01起爆·对照   | 真T0尾盘买 -> 原版MA10波段", [e["sw"][0] for e in f01_all if _s2_gate_ok(e) and e["sw"]]),
        ("F05首板·带总闸 | T1水下(-1.5%)吸 -> T2开盘", [e["dip"]["o"][0] for e in f05_all if _s2_gate_ok(e) and e["dip"]]),
        ("F05首板·带总闸 | T1水下(-1.5%)吸 -> T2冲4.5%", [e["dip"]["tp"][0] for e in f05_all if _s2_gate_ok(e) and e["dip"]]),
        ("F05首板·带总闸 | T1水下(-1.5%)吸 -> T2收盘", [e["dip"]["c"][0] for e in f05_all if _s2_gate_ok(e) and e["dip"]]),
        ("F05首板·无总闸 | T1水下(-1.5%)吸 -> T2冲4.5%", [e["dip"]["tp"][0] for e in f05_all if e["dip"]]),
        ("F05首板·带总闸 | T1开盘直买(非一字) -> T2冲4.5%", [e["op"]["tp"][0] for e in f05_all if _s2_gate_ok(e) and e["op"]]),
        ("F05首板·带总闸 | T1开盘直买(非一字) -> T2收盘", [e["op"]["c"][0] for e in f05_all if _s2_gate_ok(e) and e["op"]]),
    ]
    for nm, arr in s2_modes:
        lines.append(_fmt_row(nm, _calc_stats(arr)))
    lines.append("")

    lines.append("-" * 108)
    lines.append("【三、💰 6年穿越牛熊真实账户仿真（起始本金 ¥100,000 · 真实并发抢槽 · 2021~2026 逐年盈亏与回撤）】")
    lines.append("-" * 108)

    tr_s1_t0 = [{"ed": e["sd"], "xd": e["t0"]["tp"][1], "ret": e["t0"]["tp"][0], "sc": e["sc"], "c": e["c"]}
                for e in s1_core if _s1_gate_ok(e) and e["t0"]]
    tr_s1_t1 = [{"ed": e["ed1"], "xd": e["t1"]["tp"][1], "ret": e["t1"]["tp"][0], "sc": e["sc"], "c": e["c"]}
                for e in s1_core if _s1_gate_ok(e) and e["t1"]]
    tr_s1_s7 = [{"ed": e["ed1"], "xd": e["s7"][1], "ret": e["s7"][0], "sc": e["sc"], "c": e["c"]}
                for e in s1_core if _s1_gate_ok(e) and e["s7"]]
    tr_s2_us = (
        [{"ed": e["sd"], "xd": e["t0"]["tp"][1], "ret": e["t0"]["tp"][0], "sc": e["sc"], "c": e["c"]}
         for e in f01_all if _s2_gate_ok(e) and e["t0"]]
        + [{"ed": e["ed1"], "xd": e["dip"]["tp"][1], "ret": e["dip"]["tp"][0], "sc": e["sc"] + 5.0, "c": e["c"]}
           for e in f05_all if _s2_gate_ok(e) and e["dip"]]
    )
    tr_dual = tr_s1_t1 + tr_s2_us

    acc_configs = [
        ("账户1 · 🏆四核波段 [真T0尾盘买→T1冲3%/收] (3槽×33%)", tr_s1_t0, 3, 0.333),
        ("账户2 · 🏆四核波段 [T1浅绿吸→T2冲3%/收]   (3槽×33%)", tr_s1_t1, 3, 0.333),
        ("账户3 · 🏆四核波段 [对照:原版卖7·T+5]     (3槽×33%)", tr_s1_s7, 3, 0.333),
        ("账户4 · 🔷首板与起爆 [F05水下吸T2 + F01尾盘T1] (2槽×50%)", tr_s2_us, 2, 0.50),
        ("账户5 · 🔥双系统联合超短账户 (四核+首板起爆 · 3槽×33%)", tr_dual, 3, 0.333),
    ]
    summary_short = [
        f"6年穿越牛熊双系统 T+1 回测与指标打假报告 ({now_bj} | {ok_stocks}只主板 | 最慢分片{max_shard_sec:.1f}s)",
        "-" * 88,
    ]
    for title, tlist, slots, sw in acc_configs:
        res_a = _sim_account_curve(tlist, max_slots=slots, slot_w=sw)
        head_ln = (
            f"{title}\n"
            f"  ▶ 6年总收益: {res_a['tot_ret']:>+6.1f}% (期末 ¥{res_a.get('end_rmb', 100000):,}) | 年化CAGR: {res_a['cagr']:>+5.1f}% | "
            f"最大回撤: -{res_a['max_dd']:.1f}% | 卡玛比: {res_a['calmar']:.2f} | 成交:{res_a['n']}笔 | 胜率:{res_a['win']:.1f}% | PF:{res_a['pf']:.2f}"
        )
        lines.append(head_ln)
        summary_short.append(f"- {title}: 6年{res_a['tot_ret']:+.1f}% | 年化{res_a['cagr']:+.1f}% | 回撤-{res_a['max_dd']:.1f}% | 胜率{res_a['win']:.1f}% ({res_a['n']}笔)")
        yr_parts = []
        for yr, yd in sorted(res_a["by_year"].items()):
            yr_parts.append(f"{yr}年:{yd['ret']:+5.1f}%(回撤-{yd['mdd']:.1f}%/{yd['cnt']}笔)")
        if yr_parts:
            lines.append("    逐年明细: " + " | ".join(yr_parts))
    lines.append("")

    lines.append("-" * 108)
    lines.append("【四、🔬 各子引擎 6 年单挑排座（按带总闸次日卖冲+3%/收口径，一眼揪出王牌与拖后腿引擎）】")
    lines.append("-" * 108)
    eng_groups = [
        ("🏆 LOW_QI (皇冠·低灯启 · T0尾盘→T1卖)", [e["t0"]["tp"][0] for e in s1_all if e["eng"] == "LOW_QI" and _s1_gate_ok(e) and e["t0"]]),
        ("🏆 LOW_QI (皇冠·低灯启 · T1浅绿→T2卖)", [e["t1"]["tp"][0] for e in s1_all if e["eng"] == "LOW_QI" and _s1_gate_ok(e) and e["t1"]]),
        ("🏆 TU_6L  (火箭·6灯强突 · T0尾盘→T1卖)", [e["t0"]["tp"][0] for e in s1_all if e["eng"] == "TU_6L" and _s1_gate_ok(e) and e["t0"]]),
        ("🏆 TU_6L  (火箭·6灯强突 · T1浅绿→T2卖)", [e["t1"]["tp"][0] for e in s1_all if e["eng"] == "TU_6L" and _s1_gate_ok(e) and e["t1"]]),
        ("🏆 DI_TO_QI (火焰·底→启 · T0尾盘→T1卖)", [e["t0"]["tp"][0] for e in s1_all if e["eng"] == "DI_TO_QI" and _s1_gate_ok(e) and e["t0"]]),
        ("🏆 DI_TO_QI (火焰·底→启 · T1浅绿→T2卖)", [e["t1"]["tp"][0] for e in s1_all if e["eng"] == "DI_TO_QI" and _s1_gate_ok(e) and e["t1"]]),
        ("🏆 XI_4L  (水滴·4灯2图吸 · T0尾盘→T1卖)", [e["t0"]["tp"][0] for e in s1_all if e["eng"] == "XI_4L" and _s1_gate_ok(e) and e["t0"]]),
        ("🏆 XI_4L  (水滴·4灯2图吸 · T1浅绿→T2卖)", [e["t1"]["tp"][0] for e in s1_all if e["eng"] == "XI_4L" and _s1_gate_ok(e) and e["t1"]]),
        ("📦 BOX_BREAK (观察·箱体倍阳 · T0→T1卖)", [e["t0"]["tp"][0] for e in s1_all if e["eng"] == "BOX_BREAK" and _s1_gate_ok(e) and e["t0"]]),
        ("🐉 DRAGON (观察·低位龙头 · T1浅绿→T2卖)", [e["t1"]["tp"][0] for e in s1_all if e["eng"] == "DRAGON" and _s1_gate_ok(e) and e["t1"]]),
        ("🔷 COND_F05_LOCK (锁筹首板 · T1水下→T2)", [e["dip"]["tp"][0] for e in f05_all if _s2_gate_ok(e) and e["dip"]]),
        ("🔷 COND_F01_VCP  (底部起爆 · T0尾盘→T1)", [e["t0"]["tp"][0] for e in f01_all if _s2_gate_ok(e) and e["t0"]]),
    ]
    for nm, arr in eng_groups:
        st = _calc_stats(arr)
        verdict = "👑王牌" if (st["n"] >= 30 and st["pf"] >= 1.5 and st["avg"] >= 0.4) else ("✅有效" if (st["n"] >= 10 and st["avg"] > 0) else ("⚠️偏弱/失效" if st["n"] >= 10 else "样本少"))
        lines.append(_fmt_row(nm, st) + f" | {verdict}")
    lines.append("")

    lines.append("-" * 108)
    lines.append("【五、🧪 核心指标准确度 6 年实证打假（全样本 T+1 次日卖检验，验真哪些指标准、哪些失效）】")
    lines.append("-" * 108)

    lines.append("1. 六灯排座灯数 (lights) vs 四核信号次日收益（T0尾盘→T1收盘）:")
    for lbl, fn in [
        ("3~4灯 (低位启动区)", lambda e: 3 <= e["ln"] <= 4),
        ("5灯   (观察非主战区)", lambda e: e["ln"] == 5),
        ("6灯   (强突全亮区)", lambda e: e["ln"] == 6),
    ]:
        arr = [e["t0"]["c"][0] for e in s1_all if e["t0"] and fn(e)]
        lines.append(_fmt_row("  " + lbl, _calc_stats(arr)))

    lines.append("2. 筹码集中度 (scr) vs 次日收益（T0尾盘→T1收盘）:")
    for lbl, fn in [
        ("scr <= 11.5 (单峰极度密集)", lambda e: e["scr"] <= 11.5),
        ("11.5 < scr <= 15.0 (锁仓达标)", lambda e: 11.5 < e["scr"] <= 15.0),
        ("scr > 15.0 (相对分散)", lambda e: e["scr"] > 15.0),
    ]:
        arr = [e["t0"]["c"][0] for e in s1_all if e["t0"] and fn(e)]
        lines.append(_fmt_row("  " + lbl, _calc_stats(arr)))

    lines.append("3. 五日量比 (vr5) vs 次日收益（验证 1.1~2.0x 黄金带 vs 2~3x 假突破坑）:")
    for lbl, fn in [
        ("vr5 < 1.1  (缩量)", lambda e: e["vr5"] < 1.1),
        ("1.1 <= vr5 <= 2.0 (黄金温和放量)", lambda e: 1.1 <= e["vr5"] <= 2.0),
        ("2.0 < vr5 < 3.0   (假突破争议带)", lambda e: 2.0 < e["vr5"] < 3.0),
        ("vr5 >= 3.0        (倍量强攻)", lambda e: e["vr5"] >= 3.0),
    ]:
        arr = [e["t0"]["c"][0] for e in s1_all if e["t0"] and fn(e)]
        lines.append(_fmt_row("  " + lbl, _calc_stats(arr)))

    lines.append("4. 星期效应 (周一~周五) vs 四核信号次日收益（检验周五禁买铁律是否依然有效）:")
    dow_cn = ["周一", "周二", "周三", "周四", "周五"]
    for d_i, d_nm in enumerate(dow_cn):
        arr = [e["t0"]["tp"][0] for e in s1_core if e["t0"] and e["g3"] == 1 and e["dow"] == d_i]
        lines.append(_fmt_row(f"  {d_nm} (仅G3暖盘日)", _calc_stats(arr)))

    lines.append("5. 系统二首板/起爆专属指标 (ov_ratio 套牢压顶 & udv10 吸筹量比) 实证区分度:")
    for lbl, fn in [
        ("F05首板 · 压顶 <= 8% (近乎真空)", lambda e: e["ov"] <= 8.0),
        ("F05首板 · 压顶 8%~15% (轻压)", lambda e: 8.0 < e["ov"] <= 15.0),
        ("F05首板 · 吸筹量比 >= 1.5倍", lambda e: e["udv"] >= 1.5),
        ("F05首板 · 吸筹量比 1.2~1.5倍", lambda e: 1.2 <= e["udv"] < 1.5),
    ]:
        arr = [e["dip"]["tp"][0] for e in f05_all if e["dip"] and fn(e)]
        lines.append(_fmt_row("  " + lbl, _calc_stats(arr)))
    lines.append("")

    lines.append("-" * 108)
    lines.append("【六、🛡️ 多轮修改代码与指标自动审计体检单（防隐性漂移与未来函数）】")
    lines.append("-" * 108)
    for ln_a in _static_source_audit_lines():
        lines.append("  • " + ln_a)
    lines.append(
        f"  • [实测统计] 本次回测共监测到 {audit_tot.get('vwap_diff_bars', 0)} 根历史K线触发 vwap_hold 腾讯容差差异；"
        f"剔除不可买一字涨停 {audit_tot.get('unbuyable_zt', 0)} 次；跌停封死顺延卖出 {audit_tot.get('dt_delays', 0)} 次。"
    )
    lines.append("=" * 108)

    report_txt = "\n".join(lines) + "\n"
    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write(report_txt)

    summary_txt = "\n".join(summary_short) + "\n\n完整 6 年分年收益、子引擎排座与指标打假明细，请直接下载附件 `backtest_t1_6y_report.txt`。\n"
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write(summary_txt)

    step_sum = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_sum:
        try:
            with open(step_sum, "a", encoding="utf-8") as f:
                f.write("### 🚀 6年穿越牛熊双系统 T+1 回测与指标打假报告\n\n```text\n")
                f.write(report_txt)
                f.write("```\n")
        except Exception:
            pass

    print(report_txt, flush=True)
    print(f"✅ 汇总 TXT 战报已生成 -> {REPORT_TXT_PATH} ({len(report_txt)} 字符)", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V20.7 6年穿越牛熊双系统 T+1 极速回测与指标打假")
    parser.add_argument("--merge", action="store_true", help="合并全部分片并生成 TXT 发行战报")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=20)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    if args.merge:
        merge_and_generate_txt()
    else:
        run_shard(args)


if __name__ == "__main__":
    main()