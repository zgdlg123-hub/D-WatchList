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
# V20.9 24人投研委员会 · 6年穿越牛熊「三核极致提纯 × 温和扩频 × F05生死解剖」定案实验室
# 100% 兼容 20路并发工作流 backtest_wide.yml（仅覆盖本文件即可 ~40秒出发行版 TXT）
# 1) 【三核终极提纯组合赛马】：实测 winner<=65% / turn<=5.5% / op1>=-1% 单项与组合的收益、回撤与双盲过关率
# 2) 【安全扩频测试】：在提纯后的高质量信号上测试广度 45% vs 40% vs 35%，看能否提升年化而不放大回撤
# 3) 【F05 首板 8 维生死解剖显微镜】：100% 零水分硬吃，解剖 F05 到底死在哪，能否救活还是直接降级
# 4) 【最终生产级账户决战】：¥100,000 复利实盘仿真（2槽×50% / 3槽×33% / 含2021~2026逐年回撤与笔数）
# ==============================================================================

FEE_SLIP_PCT = 0.25  # 严苛双边费税+滑点
OUT_DIR = "bt_wide_shards"
REPORT_TXT_PATH = "docs/backtest_t1_6y_report.txt"
SUMMARY_TXT_PATH = "docs/backtest_t1_6y_summary.txt"

QQ_DATE_CHUNKS = [
    ("2020-07-01", "2022-09-30"),
    ("2022-09-01", "2024-09-30"),
    ("2024-09-01", "2026-12-31"),
]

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

np = pd = requests = HTTPAdapter = v98 = s2_core = None


def _ensure_heavy_imports():
    global np, pd, requests, HTTPAdapter, v98, s2_core
    if np is not None:
        return
    import numpy as _np
    import pandas as _pd
    import requests as _req
    from requests.adapters import HTTPAdapter as _HA
    import core_v98 as _v98
    import v19_3_core_strategy as _s2
    np, pd, requests, HTTPAdapter, v98, s2_core = _np, _pd, _req, _HA, _v98, _s2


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
    global _ACTIVE_EM, _ACTIVE_QQ

    def _probe_em(item):
        nm, host = item
        try:
            r = _get_fast_session().get(
                f"{host}/api/qt/stock/kline/get",
                params={"secid": "1.000001", "klt": 101, "fqt": 0, "lmt": 5, "end": "20500101", "fields1": "f1,f2", "fields2": "f51,f53"},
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
            r = _get_fast_session().get(f"{base}?param=sh000001,day,2026-01-01,2026-12-31,10,", timeout=2.5).json()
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
    _ACTIVE_EM, _ACTIVE_QQ = em_ok, qq_ok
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
            r = sess.get(f"{host}/api/qt/stock/kline/get", params=params, timeout=3.2).json()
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
        out[d] = {"above20": bool(ci >= m20), "above60": bool(ci >= m60)}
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
    idx_map = {d: (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i])) for i, d in enumerate(sh_df["date"])}
    sh_reg = _calc_index_regime_map(sh_df)
    info = {"date": sh_df["date"].iloc[-1], "bars": len(sh_df), "start": sh_df["date"].iloc[0]}
    peer_maps, z1000_reg = {}, {}
    for sym, nm in v98.PEER_BENCHMARKS:
        pdf = loaded.get(sym, pd.DataFrame())
        if not pdf.empty:
            peer_maps[sym] = (nm, {d: float(cv) for d, cv in zip(pdf["date"], pdf["close"]) if cv > 0})
            if sym == "sh000852":
                z1000_reg = _calc_index_regime_map(pdf)
    if not z1000_reg:
        z1000_reg = sh_reg
    return idx_map, info, peer_maps, sh_reg, z1000_reg


# ==================== 严格零偷价卖法模拟器 ====================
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
    while k < n - 1:
        if mode == "open" and _is_one_word_dt(O, H, L, C, k):
            k += 1; continue
        if mode == "close" and _is_close_dt(C, L, k):
            k += 1; continue
        break
    return (float(O[k]) if mode == "open" else float(C[k])), k


def sim_nextday_exits(O, H, L, C, dates, buy_idx: int, entry: float):
    n = len(C)
    k1 = buy_idx + 1
    if entry <= 0 or k1 >= n:
        return None
    px_o, ko = _resolve_sellable_bar(O, H, L, C, k1, "open")
    r_o = round((px_o / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    px_c, kc = _resolve_sellable_bar(O, H, L, C, k1, "close")
    r_c = round((px_c / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    # cz: 次日封涨停豁免卖出，延 1 天收盘卖
    if _is_zt_bar(H, C, k1) and (k1 + 1 < n):
        px_cz, kcz = _resolve_sellable_bar(O, H, L, C, k1 + 1, "close")
        r_cz = round((px_cz / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3)
    else:
        r_cz, kcz = r_c, kc

    # cz_sl45: 跌破 -4.5% 盘中硬损，否则次日收盘卖（封涨停延 1 天）
    sl45 = round(entry * 0.955, 2)
    o1, l1 = float(O[k1]), float(L[k1])
    if _is_one_word_dt(O, H, L, C, k1):
        r_czsl, kczsl = r_c, kc
    elif o1 <= sl45:
        r_czsl, kczsl = round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    elif l1 <= sl45:
        r_czsl, kczsl = round(-4.5 - FEE_SLIP_PCT, 3), k1
    else:
        r_czsl, kczsl = r_cz, kcz

    # tp45_sl45: 次日冲+4.5% / -4.5% / 否则收盘
    tp45 = round(entry * 1.045, 2)
    h1 = float(H[k1])
    if _is_one_word_dt(O, H, L, C, k1):
        r_tp45, ktp45 = r_c, kc
    elif o1 <= sl45:
        r_tp45, ktp45 = round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    elif o1 >= tp45:
        r_tp45, ktp45 = round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k1
    elif l1 <= sl45:
        r_tp45, ktp45 = round(-4.5 - FEE_SLIP_PCT, 3), k1
    elif h1 >= tp45:
        r_tp45, ktp45 = round(4.5 - FEE_SLIP_PCT, 3), k1
    else:
        r_tp45, ktp45 = r_c, kc

    return {
        "o": [r_o, dates[ko]],
        "c": [r_c, dates[kc]],
        "cz": [r_cz, dates[kcz]],
        "czsl": [r_czsl, dates[kczsl]],
        "tp45": [r_tp45, dates[ktp45]],
    }


def sim_sell7_t5(O, H, L, C, dates, buy_idx: int, entry: float, t1_weak_cut: bool = True):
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
                net, ex_k = (ok / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k; break
            if lk <= stop45:
                net, ex_k = -4.5 - FEE_SLIP_PCT, k; break
            if hk >= split30:
                half = True; half_px = max(ok, split30)
                if hk >= tp70:
                    net, ex_k = (((half_px + max(ok, tp70)) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k; break
        else:
            if ok <= be_px:
                net, ex_k = (((half_px + ok) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k; break
            if lk <= be_px:
                net, ex_k = (((half_px + be_px) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k; break
            if hk >= tp70:
                net, ex_k = (((half_px + tp70) / 2.0) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, k; break
        if t1_weak_cut and (not half) and k == buy_idx + 1 and (not _is_zt_bar(H, C, k)):
            day_avg = (ok + hk + lk + ck) / 4.0
            if ck <= entry * 0.980 and ck < day_avg:
                px_c, kc = _resolve_sellable_bar(O, H, L, C, k, "close")
                net, ex_k = (px_c / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc; break
        if k == end_k and (not _is_zt_bar(H, C, k)):
            px_c, kc = _resolve_sellable_bar(O, H, L, C, k, "close")
            avg_ex = ((half_px + px_c) / 2.0) if half else px_c
            net, ex_k = (avg_ex / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc; break
    if net is None:
        px_c, kc = _resolve_sellable_bar(O, H, L, C, end_k, "close")
        avg_ex = ((half_px + px_c) / 2.0) if half else px_c
        net, ex_k = (avg_ex / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc
    return [round(net, 3), dates[ex_k]]


# ==================== 多进程 Worker ====================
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
        return [], [], {}, 0

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
    )

    n = s["n"]
    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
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

    s1_events, s2_events = [], []

    # 1) 系统一：🏆 三核王牌（LOW_QI / TU_6L / DI_TO_QI）
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        qi_c = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
        tu_c = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
        cand_s1 = np.where((qi_c >= 2) | (tu_c >= 2))[0]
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
            if not r_kw.get("passed"):
                continue
            eng_name = r_kw["pool"]
            if eng_name not in ("LOW_QI", "TU_6L", "DI_TO_QI"):
                continue

            d1_str = dates[i + 1]
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if l1 >= zt1_px - 0.005:
                continue
            op1 = round((o1 / ci - 1.0) * 100.0, 2)
            if not (-3.0 <= op1 <= 1.0):
                continue

            dip05 = round(ci * 0.995, 2)
            dip08 = round(ci * 0.992, 2)
            m05 = m08 = s7c = None
            if l1 <= dip05 + 1e-4 and (i + 2 < n):
                en05 = min(o1, dip05)
                m05 = sim_nextday_exits(O, H, L, C, dates, buy_idx=i + 1, entry=en05)
                if i + 6 < n:
                    s7c = sim_sell7_t5(O, H, L, C, dates, buy_idx=i + 1, entry=en05, t1_weak_cut=True)
            if l1 <= dip08 + 1e-4 and (i + 2 < n):
                en08 = min(o1, dip08)
                m08 = sim_nextday_exits(O, H, L, C, dates, buy_idx=i + 1, entry=en08)
            if m05 is None and m08 is None:
                continue

            sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            dow1 = datetime.date.fromisoformat(d1_str).weekday()

            s1_events.append({
                "sd": d_str, "ed1": d1_str, "c": code, "eng": eng_name,
                "sc": round(float(r_kw.get("v156_score") or r_kw["score"]), 1),
                "hc": int(r_kw.get("hit_cnt") or 2),
                "g3": g3_ok, "sh20": 1 if sr["above20"] else 0, "dow1": dow1,
                "op1": op1,
                "win": round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1),
                "turn": round(float(s["turn"][i]) if not np.isnan(s["turn"][i]) else 4.0, 2),
                "p250": round(float(s["pos_250"][i]) if not np.isnan(s["pos_250"][i]) else 50.0, 1),
                "g60": round(float(s["gain60"][i]) if not np.isnan(s["gain60"][i]) else 0.0, 1),
                "m05": m05, "m08": m08, "s7c": s7c,
            })

    # 2) 系统二：🔷 F05 首板 8 维生死解剖（100% 零水分硬吃！）
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    zt_px2 = np.round(np.nan_to_num(prev_C, nan=0.0) * 1.10 + 1e-8, 2)
    is_zt2 = (C >= zt_px2 - 0.005) & (pct_arr >= 9.5)
    is_flat2 = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    prev_zt2 = np.roll(is_zt2, 1); prev_zt2[0] = False

    cand_f05 = np.where(is_zt2 & (~prev_zt2) & (~is_flat2) & (C >= min_px))[0]
    cand_f05 = cand_f05[(cand_f05 >= 130) & (cand_f05 < n - 2)]
    c_last = float(C[-1]) if C[-1] > 0 else 1.0

    for i in cand_f05:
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
        f05_hits = [h for h in res2 if h["cond_id"] == "COND_F05_LOCK"]
        if not f05_hits:
            continue
        h2 = f05_hits[0]

        d1_str = dates[i + 1]
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            continue
        op1 = round((o1 / ci - 1.0) * 100.0, 2)

        # 3 种真实零水分买法：1) 经典 -1.5% 挂单硬吃（开盘-3.5%~+3%） 2) 高开回踩0%(绿转红/平盘吸) 3) 开盘直买
        d15 = d00 = s7_f05 = None
        dp15 = round(ci * 0.985, 2)
        if (-3.5 <= op1 <= 3.0) and (l1 <= dp15 + 1e-4):
            en15 = min(o1, dp15)
            d15 = sim_nextday_exits(O, H, L, C, dates, buy_idx=i + 1, entry=en15)
            if i + 6 < n:
                s7_f05 = sim_sell7_t5(O, H, L, C, dates, buy_idx=i + 1, entry=en15, t1_weak_cut=True)
        if (0.5 <= op1 <= 4.0) and (l1 <= ci + 1e-4):
            d00 = sim_nextday_exits(O, H, L, C, dates, buy_idx=i + 1, entry=ci)

        if d15 is None and d00 is None:
            continue

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        dow0 = datetime.date.fromisoformat(d_str).weekday()
        dow1 = datetime.date.fromisoformat(d1_str).weekday()

        prev_amp20 = round(float((np.max(H[i - 20:i]) - np.min(L[i - 20:i])) / max(float(np.min(L[i - 20:i])), 1e-6) * 100.0), 1)
        ret60 = round(float((ci - float(C[i - 60])) / max(float(C[i - 60]), 1e-6) * 100.0), 1)
        vr5_f = round(float(V[i] / max(float(np.mean(V[i - 5:i])), 1e-6)), 2)

        s2_events.append({
            "sd": d_str, "ed1": d1_str, "c": code,
            "sc": float(h2["score"]), "mv": round(mv_hist, 1),
            "sh20": 1 if sr["above20"] else 0, "g3": g3_ok,
            "rep_m": 1 if h2.get("report_mine_blocked") else 0,
            "dow0": dow0, "dow1": dow1, "op1": op1,
            "ov": float(h2["ov_ratio"]), "udv": float(h2["udv10"]),
            "turn": float(h2["turnover_pct"]), "pamp": prev_amp20, "ret60": ret60, "vr5": vr5_f,
            "d15": d15, "d00": d00, "s7": s7_f05,
        })

    return s1_events, s2_events, daily_br, n


def run_shard(args):
    _ensure_heavy_imports()
    t_start = time.time()
    probe_all_links_fast()
    idx_map, idx_info, peer_maps, sh_reg, z1000_reg = build_index_and_peers_6y()
    if not idx_info:
        raise RuntimeError("上证指数历史数据拉取失败")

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
        if float(q.get("float_mv") or 0.0) < 15.0:
            continue
        valid_list.append(q)

    shard_stocks = [q for idx_q, q in enumerate(valid_list) if idx_q % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_stocks = shard_stocks[:args.max_stocks]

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

    t4 = time.time()
    s1_all, s2_all = [], []
    br_acc = defaultdict(lambda: [0, 0, 0, 0])
    bars_tot = bars_ok = 0
    n_cpu = min(max(1, os.cpu_count() or 2), 4, max(1, len(fetched_tasks)))

    if n_cpu > 1 and len(fetched_tasks) >= 8:
        with ProcessPoolExecutor(
            max_workers=n_cpu, initializer=_init_worker,
            initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
        ) as pex:
            for s1_e, s2_e, d_br, nb in pex.map(_compute_stock_worker, fetched_tasks, chunksize=4):
                if nb > 0:
                    bars_tot += nb; bars_ok += 1
                if s1_e:
                    s1_all.extend(s1_e)
                if s2_e:
                    s2_all.extend(s2_e)
                for dk, tup in d_br.items():
                    b = br_acc[dk]
                    b[0] += tup[0]; b[1] += tup[1]; b[2] += tup[2]; b[3] += tup[3]
    else:
        _init_worker(idx_map, peer_maps, sh_reg, z1000_reg)
        for task in fetched_tasks:
            s1_e, s2_e, d_br, nb = _compute_stock_worker(task)
            if nb > 0:
                bars_tot += nb; bars_ok += 1
            if s1_e:
                s1_all.extend(s1_e)
            if s2_e:
                s2_all.extend(s2_e)
            for dk, tup in d_br.items():
                b = br_acc[dk]
                b[0] += tup[0]; b[1] += tup[1]; b[2] += tup[2]; b[3] += tup[3]

    tot_sec = time.time() - t_start
    print(f"✅ 分片 {args.shard_idx+1}/{args.shard_total} 完成 | IO:{io_sec:.1f}s 总:{tot_sec:.1f}s | 三核:{len(s1_all)} F05:{len(s2_all)}", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "version": "V20.9_FINAL_PURIFY_LAB",
            "shard_idx": args.shard_idx, "shard_total": args.shard_total,
            "total_universe": len(valid_list), "ok_stocks": bars_ok,
            "avg_bars": int(bars_tot / max(bars_ok, 1)),
            "trade_start": idx_info["start"], "trade_date": idx_info["date"],
            "timing": {"total_sec": round(tot_sec, 1)},
            "s1_events": s1_all, "s2_events": s2_all, "daily_breadth": dict(br_acc),
        }, f, ensure_ascii=False)


# ==================== 纯标库极速汇总器（--merge） ====================
def _calc_stats(rets):
    n = len(rets)
    if n == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0, "min": 0.0, "bl": 0.0}
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    sum_w, sum_l = sum(wins), abs(sum(losses))
    pf = round(sum_w / sum_l, 2) if sum_l > 1e-6 else (9.99 if sum_w > 0 else 0.0)
    bl = sum(1 for r in rets if r <= -3.5) / n * 100.0
    return {
        "n": n, "win": round(len(wins) / n * 100.0, 1),
        "avg": round(sum(rets) / n, 3), "med": round(statistics.median(rets), 3),
        "pf": pf, "min": round(min(rets), 2), "bl": round(bl, 1),
    }


def _sim_account_curve(trades, max_slots=2, slot_w=0.50):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_rmb": 100000, "by_year": {}}
    by_ed = defaultdict(list)
    all_dates = set()
    for t in trades:
        if t["ed"] and t["xd"] and t["xd"] >= t["ed"]:
            by_ed[t["ed"]].append(t)
            all_dates.add(t["ed"]); all_dates.add(t["xd"])
    sorted_dates = sorted(all_dates)
    if not sorted_dates:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_rmb": 100000, "by_year": {}}

    eq = peak = 1.0
    max_dd = 0.0
    active, filled_rets = [], []
    yr_s, yr_e, yr_pk = {}, {}, {}
    yr_mdd, yr_cnt = defaultdict(float), defaultdict(int)

    for d in sorted_dates:
        yr = d[:4]
        if yr not in yr_s:
            yr_s[yr] = eq; yr_pk[yr] = eq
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
        max_dd = max(max_dd, (peak - eq) / max(peak, 1e-6) * 100.0)
        if eq > yr_pk[yr]:
            yr_pk[yr] = eq
        yr_mdd[yr] = max(yr_mdd[yr], (yr_pk[yr] - eq) / max(yr_pk[yr], 1e-6) * 100.0)
        yr_e[yr] = eq

        free = max_slots - len(active)
        if free > 0 and d in by_ed:
            held = {p["c"] for p in active}
            for cand in sorted(by_ed[d], key=lambda x: x["sc"], reverse=True):
                if free <= 0:
                    break
                if cand["c"] in held:
                    continue
                active.append({"xd": cand["xd"], "alloc": eq * slot_w, "ret": cand["ret"], "c": cand["c"]})
                held.add(cand["c"]); yr_cnt[yr] += 1; free -= 1

    for pos in active:
        eq += pos["alloc"] * (pos["ret"] / 100.0)
        filled_rets.append(pos["ret"])
    yr_e[sorted_dates[-1][:4]] = eq

    tot_ret = round((eq - 1.0) * 100.0, 1)
    years_span = max(1.0, (int(sorted_dates[-1][:4]) - int(sorted_dates[0][:4])) + 0.9)
    cagr = round(((max(eq, 0.01) ** (1.0 / years_span)) - 1.0) * 100.0, 1)
    st = _calc_stats(filled_rets)
    by_year = {
        yr: {"ret": round((yr_e.get(yr, yr_s[yr]) / max(yr_s[yr], 1e-6) - 1.0) * 100.0, 1),
             "mdd": round(yr_mdd.get(yr, 0.0), 1), "cnt": yr_cnt.get(yr, 0)}
        for yr in sorted(yr_s.keys())
    }
    return {
        "n": st["n"], "tot_ret": tot_ret, "cagr": cagr, "max_dd": round(max_dd, 1),
        "calmar": round(cagr / max(max_dd, 0.5), 2), "win": st["win"], "pf": st["pf"],
        "end_rmb": round(100000.0 * eq), "by_year": by_year,
    }


def merge_and_generate_txt():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未在 {OUT_DIR} 下找到分片文件")

    s1_all, s2_all = [], []
    br_tot = defaultdict(lambda: [0, 0, 0, 0])
    ok_stocks = total_uni = 0
    max_sec = 0.0
    t_end_d = ""

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        s1_all.extend(d.get("s1_events") or [])
        s2_all.extend(d.get("s2_events") or [])
        ok_stocks += int(d.get("ok_stocks") or 0)
        total_uni = max(total_uni, int(d.get("total_universe") or 0))
        max_sec = max(max_sec, float((d.get("timing") or {}).get("total_sec") or 0.0))
        t_end_d = d.get("trade_date") or t_end_d
        for dk, arr in (d.get("daily_breadth") or {}).items():
            b = br_tot[dk]
            b[0] += arr[0]; b[1] += arr[1]; b[2] += arr[2]; b[3] += arr[3]

    sorted_bd = sorted(br_tot.keys())
    up_map = {d: (br_tot[d][1] / br_tot[d][0] * 100.0 if br_tot[d][0] > 0 else 50.0) for d in sorted_bd}
    dt_map = {d: br_tot[d][3] for d in sorted_bd}
    ma3_map = {
        d: sum(up_map[x] for x in sorted_bd[max(0, idx - 2): idx + 1]) / len(sorted_bd[max(0, idx - 2): idx + 1])
        for idx, d in enumerate(sorted_bd)
    }

    def _s1_gate(ev, up_min=45.0, need_g3=True):
        sd = ev["sd"]
        ur = up_map.get(sd, 50.0)
        m3 = ma3_map.get(sd, ur)
        idx_ok = (ev["g3"] == 1) if need_g3 else (ev["sh20"] == 1)
        return bool(idx_ok and ur >= up_min and m3 >= up_min and ev["dow1"] != 4)

    def _f05_gate(ev):
        sd = ev["sd"]
        ur = up_map.get(sd, 50.0)
        return bool(ev["sh20"] == 1 and ev["rep_m"] == 0 and ur >= 45.0 and ma3_map.get(sd, ur) >= 45.0 and dt_map.get(sd, 0) < 25)

    def _fmt(nm, st):
        return f"  {nm:<42s} | 笔数:{st['n']:>4d} | 胜率:{st['win']:>5.1f}% | 均益:{st['avg']:>+6.3f}% | PF:{st['pf']:>4.2f} | 大亏率:{st['bl']:>4.1f}% | 极亏:{st['min']:>+6.2f}%"

    def _fmt_oo(nm, evs, rfn):
        s_in = _calc_stats([rfn(e) for e in evs if e["sd"] <= "2023-12-31"])
        s_out = _calc_stats([rfn(e) for e in evs if e["sd"] >= "2024-01-01"])
        ok = (s_in["avg"] >= 0.4 and s_out["avg"] >= 0.4 and s_in["pf"] >= 1.8 and s_out["pf"] >= 1.8)
        tag = "👑双盲封神" if (ok and s_in["pf"] >= 3.0 and s_out["pf"] >= 3.0) else ("✅双盲通过" if ok else ("🟡偏弱" if (s_in["avg"] > 0 and s_out["avg"] > 0) else "❌失效"))
        return (
            f"  {nm:<38s} | 21~23内:{s_in['n']:>3d}笔 胜{s_in['win']:>4.1f}% 均{s_in['avg']:>+5.2f}% PF{s_in['pf']:>4.2f} "
            f"| 24~26外:{s_out['n']:>3d}笔 胜{s_out['win']:>4.1f}% 均{s_out['avg']:>+5.2f}% PF{s_out['pf']:>4.2f} | {tag}"
        )

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 118,
        "  24人顶级实战投研委员会 · V20.9 6年穿越牛熊「三核极致提纯 × 温和扩频 × F05生死解剖」定案报告",
        "=" * 118,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ {t_end_d} | 覆盖主板: {ok_stocks}/{total_uni}只 | 最慢分片: {max_sec:.1f}s",
        f"严苛铁律: 双边扣费+滑点 {FEE_SLIP_PCT:.2f}% | 零未来函数 | 零事后偷看 | 全方案强制 21~23 vs 24~26 双盲检验",
        "",
    ]

    # ==================== 【一、🏆 三核王牌：单项提纯 vs 黄金组合 vs 温和扩频 双盲赛马】 ====================
    lines.append("-" * 118)
    lines.append("【一、🏆 三核波段 (LOW_QI + TU_6L + DI_TO_QI) 终极提纯 × 温和扩频 赛马（全部 T1低吸→T2涨停延1天）】")
    lines.append("-" * 118)

    s1_sets = [
        ("0. V20.8基准 | 三核 + 买日≠周五 + 广度45%", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"]], lambda e: e["m05"]["cz"]),
        ("1. 单滤A    | 三核 + 获利盘<=65%", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"] and e["win"] <= 65.0], lambda e: e["m05"]["cz"]),
        ("2. 单滤B    | 三核 + 换手<=5.5%", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"] and e["turn"] <= 5.5], lambda e: e["m05"]["cz"]),
        ("3. 单滤C    | 三核 + 换手<=5.0%", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"] and e["turn"] <= 5.0], lambda e: e["m05"]["cz"]),
        ("4. 单滤D    | 三核 + 平微开(-1~+1%)", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"] and e["op1"] >= -1.0], lambda e: e["m05"]["cz"]),
        ("5. 黄金双滤 | 三核 + 获利<=65% + 换手<=5.5%", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["m05"]["cz"]),
        ("6. 极致三滤 | 黄金双滤 + 平微开(-1~+1%)", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m05"] and e["win"] <= 65.0 and e["turn"] <= 5.5 and e["op1"] >= -1.0], lambda e: e["m05"]["cz"]),
        ("7. 深绿硬吸 | 黄金双滤 + 深绿(-0.8%)吸", [e for e in s1_all if _s1_gate(e, 45.0, True) and e["m08"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["m08"]["cz"]),
        ("8. 温和扩频A| 黄金双滤 + 广度放宽至>=40%", [e for e in s1_all if _s1_gate(e, 40.0, True) and e["m05"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["m05"]["cz"]),
        ("9. 温和扩频B| 黄金双滤 + 广度放宽至>=35%", [e for e in s1_all if _s1_gate(e, 35.0, True) and e["m05"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["m05"]["cz"]),
        ("10.扩频C    | 黄金双滤 + 仅上证>20日线+广度40%", [e for e in s1_all if _s1_gate(e, 40.0, False) and e["m05"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["m05"]["cz"]),
        ("11.卖法加损 | 黄金双滤 + 广度40% + 盘中-4.5%损", [e for e in s1_all if _s1_gate(e, 40.0, True) and e["m05"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["m05"]["czsl"]),
        ("12.波段对照 | 黄金双滤 + 广度40% + 卖7速砍T5", [e for e in s1_all if _s1_gate(e, 40.0, True) and e["s7c"] and e["win"] <= 65.0 and e["turn"] <= 5.5], lambda e: e["s7c"]),
    ]
    for nm, evs, fn in s1_sets:
        lines.append(_fmt(nm, _calc_stats([fn(e)[0] for e in evs])))
    lines.append("")

    lines.append("-" * 118)
    lines.append("【二、⚖️ 三核提纯 & 扩频方案双盲检验（2021~2023熊震 vs 2024~2026震荡牛，剔除任何过拟合）】")
    lines.append("-" * 118)
    for nm, evs, fn in s1_sets:
        lines.append(_fmt_oo(nm, evs, lambda e, _f=fn: _f(e)[0]))
    lines.append("")

    # ==================== 【三、💰 真实 ¥10万 账户 6 年逐年复利大决战（三核提纯与扩频终极比拼）】 ====================
    lines.append("-" * 118)
    lines.append("【三、💰 三核提纯 & 扩频 真实 ¥100,000 复利账户 6 年逐年大决战（100% 零水分）】")
    lines.append("-" * 118)
    acc_pick_idxs = [0, 5, 6, 8, 9, 10, 11, 12]
    summary_short = [f"V20.9 6年终极提纯定案报告 ({now_bj} | {ok_stocks}只主板 | {max_sec:.1f}s)", "-" * 92]
    for idx_s in acc_pick_idxs:
        nm, evs, fn = s1_sets[idx_s]
        tlist = [{"ed": e["ed1"], "xd": fn(e)[1], "ret": fn(e)[0], "sc": e["sc"], "c": e["c"]} for e in evs]
        ra = _sim_account_curve(tlist, max_slots=2, slot_w=0.50)
        lines.append(
            f"{nm} (2槽×50%)\n"
            f"  ▶ 6年总收益: {ra['tot_ret']:>+6.1f}% (期末 ¥{ra['end_rmb']:,}) | 年化CAGR: {ra['cagr']:>+5.1f}% | "
            f"最大回撤: -{ra['max_dd']:.1f}% | 卡玛比: {ra['calmar']:.2f} | 成交:{ra['n']}笔 | 胜率:{ra['win']:.1f}% | PF:{ra['pf']:.2f}"
        )
        summary_short.append(f"- {nm}: 6年{ra['tot_ret']:+.1f}% | 年化{ra['cagr']:+.1f}% | 回撤-{ra['max_dd']:.1f}% | 胜率{ra['win']:.1f}% | PF {ra['pf']:.2f} ({ra['n']}笔)")
        yr_str = " | ".join(f"{yr}年:{yd['ret']:+5.1f}%(回撤-{yd['mdd']:.1f}%/{yd['cnt']}笔)" for yr, yd in sorted(ra["by_year"].items()))
        if yr_str:
            lines.append("    逐年明细: " + yr_str)
    lines.append("")

    # ==================== 【四、🩺 F05 锁筹首板 8 维生死解剖显微镜（零水分到底死在哪？能不能救活？）】 ====================
    lines.append("-" * 118)
    lines.append("【四、🩺 F05 锁筹首板 8 维生死解剖显微镜（100% 零水分挂单硬吃 · 测出它能不能救活还是必须降级）】")
    lines.append("-" * 118)
    f05_base = [e for e in s2_all if _f05_gate(e) and e["d15"]]
    f05_ana = [
        ("基准 | 暖盘零水分 -1.5%硬吃 → T2收盘卖", f05_base, lambda e: e["d15"]["c"][0]),
        ("卖法 | 暖盘零水分 -1.5%硬吃 → T2冲4.5%/-4.5%", f05_base, lambda e: e["d15"]["tp45"][0]),
        ("卖法 | 暖盘零水分 -1.5%硬吃 → 卖7+T+1速砍T5", [e for e in f05_base if e["s7"]], lambda e: e["s7"][0]),
        ("买法 | 改为高开(+0.5~+4%)回踩昨收0%吸 → T2收盘", [e for e in s2_all if _f05_gate(e) and e["d00"]], lambda e: e["d00"]["c"][0]),
        ("1. T1开盘高开/微红 (op1 >= 0.0%) 后回踩-1.5%", [e for e in f05_base if e["op1"] >= 0.0], lambda e: e["d15"]["c"][0]),
        ("   T1开盘微低开 (-1.5% <= op1 < 0.0%)", [e for e in f05_base if -1.5 <= e["op1"] < 0.0], lambda e: e["d15"]["c"][0]),
        ("   T1开盘深低开 (-3.5% <= op1 < -1.5%)", [e for e in f05_base if e["op1"] < -1.5], lambda e: e["d15"]["c"][0]),
        ("2. T0涨停换手 <= 6.0% (极度缩量锁筹板)", [e for e in f05_base if e["turn"] <= 6.0], lambda e: e["d15"]["c"][0]),
        ("   T0涨停换手 6.0% ~ 10.0% (温和换手板)", [e for e in f05_base if 6.0 < e["turn"] <= 10.0], lambda e: e["d15"]["c"][0]),
        ("   T0涨停换手 > 10.0% (高换手分歧板)", [e for e in f05_base if e["turn"] > 10.0], lambda e: e["d15"]["c"][0]),
        ("3. T0上方套牢压顶 ov <= 5.0% (绝对真空)", [e for e in f05_base if e["ov"] <= 5.0], lambda e: e["d15"]["c"][0]),
        ("   T0上方套牢压顶 ov > 5.0%", [e for e in f05_base if e["ov"] > 5.0], lambda e: e["d15"]["c"][0]),
        ("4. T0前20日振幅 <= 16% (极度紧实横盘首板)", [e for e in f05_base if e["pamp"] <= 16.0], lambda e: e["d15"]["c"][0]),
        ("   T0前20日振幅 > 16%", [e for e in f05_base if e["pamp"] > 16.0], lambda e: e["d15"]["c"][0]),
        ("5. T0放量倍数 vr5 <= 2.2x (温和放量首板)", [e for e in f05_base if e["vr5"] <= 2.2], lambda e: e["d15"]["c"][0]),
        ("   T0放量倍数 vr5 > 2.2x (爆量首板)", [e for e in f05_base if e["vr5"] > 2.2], lambda e: e["d15"]["c"][0]),
        ("6. 叠加G3季线总闸 (双指数站20日+其一站60日)", [e for e in f05_base if e["g3"] == 1], lambda e: e["d15"]["c"][0]),
        ("7. 大中盘 >= 100亿 (机构首板)", [e for e in f05_base if e["mv"] >= 100.0], lambda e: e["d15"]["c"][0]),
        ("   中盘 50~100亿", [e for e in f05_base if 50.0 <= e["mv"] < 100.0], lambda e: e["d15"]["c"][0]),
        ("   小盘 30~50亿", [e for e in f05_base if e["mv"] < 50.0], lambda e: e["d15"]["c"][0]),
    ]
    for nm, evs, rfn in f05_ana:
        lines.append(_fmt(nm, _calc_stats([rfn(e) for e in evs])))
    lines.append("")

    lines.append("-" * 118)
    lines.append("【五、⚖️ F05 抢救候选方案双盲检验（看有没有任何裸K子集能跨6年稳过双盲）】")
    lines.append("-" * 118)
    f05_oo = [
        ("F05 + 卖7+T+1速砍T5", [e for e in f05_base if e["s7"]], lambda e: e["s7"][0]),
        ("F05 + T2冲4.5%/-4.5%(旧闸信号≠周五)", [e for e in f05_base if e["dow0"] != 4], lambda e: e["d15"]["tp45"][0]),
        ("F05 + 高开回踩0%吸 → T2收盘", [e for e in s2_all if _f05_gate(e) and e["d00"]], lambda e: e["d00"]["c"][0]),
        ("F05 + 缩量锁筹板(turn<=6%) → T2冲4.5%", [e for e in f05_base if e["turn"] <= 6.0], lambda e: e["d15"]["tp45"][0]),
        ("F05 + G3季线总闸 → T2冲4.5%", [e for e in f05_base if e["g3"] == 1], lambda e: e["d15"]["tp45"][0]),
    ]
    for nm, evs, rfn in f05_oo:
        lines.append(_fmt_oo(nm, evs, rfn))
    lines.append("=" * 118)

    report_txt = "\n".join(lines) + "\n"
    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write(report_txt)
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_short) + "\n\n完整明细请下载附件 `backtest_t1_6y_report.txt`。\n")

    step_sum = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_sum:
        try:
            with open(step_sum, "a", encoding="utf-8") as f:
                f.write("### 🔬 V20.9 三核极致提纯 × 温和扩频 × F05生死解剖报告\n\n```text\n")
                f.write(report_txt)
                f.write("```\n")
        except Exception:
            pass

    print(report_txt, flush=True)


def main():
    parser = argparse.ArgumentParser(description="V20.9 三核终极提纯与F05生死解剖")
    parser.add_argument("--merge", action="store_true")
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