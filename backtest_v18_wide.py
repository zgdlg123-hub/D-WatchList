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
# V21.6 24人投研委员会 · 「T0潜伏 → T+1盘中脉冲挂单止盈(+1%~+3%) × 死拿等冲高专项打假」6年回测器
# 严格悲观路径防作弊：同一天既触止损又触脉冲目标时，一律按先打止损计亏（跳空高开直接达标除外）！
# ==============================================================================

FEE_SLIP_PCT = 0.25  # 严苛双边费税 + 滑点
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


def _json_default(obj):
    if hasattr(obj, "item"):
        return obj.item()
    return str(obj)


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
        r20 = round((ci / float(c[i - 20]) - 1.0) * 100.0, 2) if (i >= 20 and c[i - 20] > 0) else 0.0
        r60 = round((ci / float(c[i - 60]) - 1.0) * 100.0, 2) if (i >= 60 and c[i - 60] > 0) else 0.0
        out[d] = {"above20": bool(ci >= m20), "above60": bool(ci >= m60), "ret20": r20, "ret60": r60}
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


# ==================== 6 套动态状态机(走好一直拿·走坏一秒不留) vs 死天数 模拟器 ====================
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


def _resolve_sellable_close(O, H, L, C, k_target: int):
    n = len(C)
    k = min(int(k_target), n - 1)
    while k < n - 1 and _is_close_dt(C, L, k):
        k += 1
    return float(C[k]), int(k)


def _sim_d2_exit(s, dates, buy_idx: int, entry: float, stop_ratio: float = 0.955, custom_stop_px: float = 0.0):
    """现行 V21.4 D2 卖法（+3.5%先卖半+余半保本顺5日线一直拿，走坏一秒不留 · 双边扣0.25%摩擦）"""
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s["ma5"]
    vwap_hold = s["vwap_hold"]
    bad_red = (
        s["m_po"] | s["zj_po"] | s["r_po"] | s["r_lei"]
        | s["m_luo"] | s["zj_luo"] | s["r_luo"] | s["mine_all"]
    )
    stop_px = round(custom_stop_px, 2) if (custom_stop_px > 0 and custom_stop_px < entry * 0.99) else round(entry * stop_ratio, 2)
    split_d2 = round(entry * 1.035, 2)
    be_px = round(entry * 1.002, 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    d2_half = False
    d2_r1 = 0.0
    for step in range(1, 31):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        cur_stop = be_px if d2_half else stop_px
        if ok <= cur_stop:
            r_now = _ret(ok)
            return [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, step, dates[k]]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            r_now = _ret(cur_stop)
            return [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, step, dates[k]]
        if (not d2_half) and hk >= split_d2:
            d2_half = True
            d2_r1 = _ret(max(ok, split_d2))
            if lk <= be_px and ok < split_d2 and not _is_close_dt(C, L, k):
                return [round(0.5 * d2_r1 + 0.5 * _ret(be_px), 3), step, dates[k]]
        if is_zt:
            continue
        if step == 1 and (not d2_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk]]
        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        if (m5 > 0 and ck < m5 * 0.998) or bool(bad_red[k]) or step == 30:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            r_now = _ret(sp)
            return [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, sk - buy_idx, dates[sk]]
    sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
    r_now = _ret(sp)
    return [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, sk - buy_idx, dates[sk]]


def _sim_d3_trail_exit(s, dates, buy_idx: int, entry: float, stop_ratio: float = 0.948):
    """D3 阶梯锁利卖法（V21.2 F05换手>10%封神搭档：+3.5%抬保本，+7%锁+5%，此后顺最高点回撤-3.5%离场，涨停豁免）"""
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    bad_red = s["m_po"] | s["zj_po"] | s["r_po"] | s["r_lei"] | s["mine_all"]
    cur_stop = round(entry * stop_ratio, 2)
    peak_px = entry

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    for step in range(1, 31):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            return [_ret(ok), step, dates[k]]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            return [_ret(cur_stop), step, dates[k]]
        if hk > peak_px:
            peak_px = hk
        gain_pk = (peak_px / entry - 1.0) * 100.0
        if gain_pk >= 7.0:
            cur_stop = max(cur_stop, round(max(entry * 1.050, peak_px * 0.965), 2))
        elif gain_pk >= 3.5:
            cur_stop = max(cur_stop, round(entry * 1.003, 2))
        if is_zt:
            continue
        if bool(bad_red[k]) or step == 30:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk]]
    sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
    return [_ret(sp), sk - buy_idx, dates[sk]]


def _sim_res_target_exit(s, dates, buy_idx: int, entry: float, res_px: float, stop_ratio: float = 0.955):
    """对照卖法：按诊股「头顶第一强压位 first_res_px * 0.995」挂单止盈，硬止损 -4.5%，最多拿10天"""
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    stop_px = round(entry * stop_ratio, 2)
    tgt_px = round(max(res_px * 0.995, entry * 1.025), 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    for step in range(1, 11):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= stop_px:
            return [_ret(ok), step, dates[k]]
        if ok >= tgt_px:
            return [_ret(ok), step, dates[k]]
        if lk <= stop_px and not _is_close_dt(C, L, k):
            return [_ret(stop_px), step, dates[k]]
        if hk >= tgt_px:
            return [_ret(tgt_px), step, dates[k]]
        if step == 10:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk]]
    sp, sk = _resolve_sellable_close(O, H, L, C, min(buy_idx + 10, n - 1))
    return [_ret(sp), sk - buy_idx, dates[sk]]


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
        return [], [], [], {}, 0

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
    )

    n = int(s["n"])
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    pct_arr = s["pct"]
    T_hist = df["turn_hist"].to_numpy(dtype=np.float64)
    c_last = float(C[-1]) if C[-1] > 0 else 1.0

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

    # ==================== 1) 🩺 一键诊股 V21.5 融合六维（满分85验前底分）全主板6年采样打假 ====================
    # 采用全主板每周交错采样（step=5, offset=int(code)%5 -> 每个交易日全市场均匀覆盖 ~600 只主板股！）
    # 用一次 120 档增量因果三角衰减筹码循环（每只股仅 ~25ms），100% 复现线上 watch_dashboard_v215_final 公式！
    diag_events = []
    bins = 120
    lo_all = float(np.min(L)) - 0.01
    hi_all = float(np.max(H)) + 0.01
    if hi_all > lo_all + 1e-6:
        grid = np.linspace(lo_all, hi_all, bins)
        g_step = (hi_all - lo_all) / (bins - 1)
        chips = np.zeros(bins, dtype=np.float64)
        cap_est = (mv_today * 1e8 / max(c_last, 0.01) / 100.0) if mv_today > 0 else max(float(np.mean(V[-20:])) * 35.0, 1.0)
        raw_t = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist / 100.0, V / max(cap_est, 1.0))
        t_arr = np.clip(raw_t, 0.001, 0.95)
        kernel = np.array([0.15, 0.20, 0.30, 0.20, 0.15])

        ma10_a, ma20_a, ma60_a = s["ma10"], s["ma20"], s["ma60"]
        pos250_a, gain60_a, lights_a = s["pos_250"], s["gain60"], s["lights"]
        vwap_hold_a, zt_a = s["vwap_hold"], s["zt"]
        amt_wan_a = np.where(A > 0, A / 10000.0, C * V / 100.0)
        v_ma20_a = v98.ma(V, 20)
        v_ma5_a = v98.ma(V, 5)
        amt_ma20_a = v98.ma(amt_wan_a, 20)

        code_off = int(code[-2:]) % 5 if code[-2:].isdigit() else 0

        for i in range(n - 3):
            # 因果筹码衰减更新（每天都更新，零未来函数）
            t = float(t_arr[i])
            chips *= (1.0 - t)
            li, hi_i, ci, oi = float(L[i]), float(H[i]), float(C[i]), float(O[i])
            if hi_i <= li + 1e-6:
                idx_b = int(min(max(round((ci - lo_all) / g_step), 0), bins - 1))
                chips[idx_b] += t
            else:
                b0 = int(max(0, np.floor((li - lo_all) / g_step)))
                b1 = int(min(bins - 1, np.ceil((hi_i - lo_all) / g_step)))
                g_sub = grid[b0:b1 + 1]
                mid = (oi + hi_i + li + ci) * 0.25
                w = np.where(g_sub <= mid, (g_sub - li) / max(mid - li, 1e-6), (hi_i - g_sub) / max(hi_i - mid, 1e-6))
                w = np.where((g_sub >= li) & (g_sub <= hi_i), np.maximum(w, 0.1), 0.0)
                ws = float(w.sum())
                if ws > 0:
                    chips[b0:b1 + 1] += t * (w / ws)
                else:
                    idx_b = int(min(max(round((mid - lo_all) / g_step), 0), bins - 1))
                    chips[idx_b] += t

            if i < 65 or (i % 5 != code_off):
                continue
            d_str = dates[i]
            if d_str < "2021-01-01" or ci < 2.2 or bool(zt_a[i]):
                continue
            tot_ch = float(chips.sum())
            if tot_ch <= 0:
                continue

            # 提取精准筹码分布指标
            p_ch = chips / tot_ch
            cdf = np.cumsum(p_ch)
            c15 = float(grid[min(int(np.searchsorted(cdf, 0.15)), bins - 1)])
            c85 = float(grid[min(int(np.searchsorted(cdf, 0.85)), bins - 1)])
            scr_v = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
            ov_v = float(p_ch[(grid > ci * 1.02) & (grid <= ci * 1.12)].sum()) * 100.0
            ov_all_v = float(p_ch[grid > ci * 1.015].sum()) * 100.0
            sup_v = float(p_ch[(grid >= ci * 0.90) & (grid <= ci * 1.01)].sum()) * 100.0
            sm = np.convolve(p_ch, kernel, mode="same")
            main_pk = float(grid[int(np.argmax(sm))])
            dev_pk = (ci - main_pk) / max(main_pk, 0.01) * 100.0

            up_pk = 0.0
            if ov_all_v >= 8.0:
                up_m = grid > ci * 1.02
                if np.any(up_m):
                    up_pk = float(grid[up_m][int(np.argmax(sm[up_m]))])
            dn_pk = ci
            dn_m = (grid >= ci * 0.85) & (grid <= ci * 1.01)
            if np.any(dn_m):
                dn_pk = float(grid[dn_m][int(np.argmax(sm[dn_m]))])

            # 精确计算第一强压位 first_res_px 与第一硬支撑位 first_sup_px（1:1 对齐前端/后端代码！）
            m10_i = float(ma10_a[i]) if not np.isnan(ma10_a[i]) else ci
            m20_i = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else ci
            m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else ci
            avg_v20 = float(v_ma20_a[i]) if not np.isnan(v_ma20_a[i]) else float(V[i])
            hi20 = float(np.max(H[max(0, i - 20):i])) if i > 0 else ci
            hi60 = float(np.max(H[max(0, i - 60):i])) if i > 0 else ci
            bear_hi = 0.0
            for kk in range(max(0, i - 40), i):
                if C[kk] < O[kk] * 0.97 and V[kk] >= avg_v20 * 1.6 and H[kk] > ci * 1.02:
                    if bear_hi == 0.0 or H[kk] < bear_hi:
                        bear_hi = float(H[kk])
            res_cands = []
            if up_pk > ci * 1.015: res_cands.append(up_pk)
            if bear_hi > ci * 1.015: res_cands.append(bear_hi)
            if m60_i > ci * 1.015: res_cands.append(m60_i)
            if hi20 > ci * 1.02: res_cands.append(hi20)
            if hi60 > ci * 1.025: res_cands.append(hi60)
            first_res = round(min(res_cands), 2) if res_cands else round(ci * 1.12, 2)
            up_sp = (first_res - ci) / ci * 100.0

            stop_line = round(ci * 0.955, 2)
            sup_cands = []
            if ci * 0.88 <= dn_pk <= ci * 1.005: sup_cands.append(dn_pk)
            if ci * 0.90 <= m10_i <= ci * 1.005: sup_cands.append(m10_i)
            if ci * 0.88 <= m20_i <= ci * 1.005: sup_cands.append(m20_i)
            first_sup = round(max(sup_cands), 2) if sup_cands else stop_line
            dn_risk = max((ci - stop_line) / ci * 100.0, 2.5)
            rr_sp = up_sp / max(dn_risk, 1.0)

            # 近10日吸筹量比 udv10
            u_s = d_s = 0.0
            u_c = d_c = 0
            for kk in range(i - 9, i + 1):
                if C[kk] >= C[kk - 1]:
                    u_s += float(V[kk]); u_c += 1
                else:
                    d_s += float(V[kk]); d_c += 1
            avg_u = (u_s / u_c) if u_c > 0 else 0.0
            avg_d = (d_s / d_c) if d_c > 0 else max(avg_u * 0.5, 1.0)
            udv10 = (avg_u / max(avg_d, 1.0)) if avg_u > 0 else 0.6

            # 1) 低位安全垫 (20分)
            p250 = float(pos250_a[i]) if not np.isnan(pos250_a[i]) else 50.0
            g60 = float(gain60_a[i]) if not np.isnan(gain60_a[i]) else 0.0
            s1_sc = (9 if p250 <= 35 else (7 if p250 <= 55 else (4 if p250 <= 72 else 1)))
            s1_sc += (7 if -4.0 <= dev_pk <= 8.0 else (4 if -10.0 <= dev_pk <= 13.0 else (-3 if dev_pk >= 16.0 else 2)))
            s1_sc += (4 if -15.0 <= g60 <= 18.0 else (2 if g60 <= 35.0 else (-3 if g60 >= 55.0 else 0)))
            s1_sc = max(0, min(20, int(round(s1_sc))))

            # 2) 筹码与盈亏比 (25分)
            s2_sc = (8 if ov_v <= 8.0 else (6 if ov_v <= 15.0 else (3 if ov_v <= 22.0 else 0)))
            s2_sc += (7 if rr_sp >= 2.0 else (5 if rr_sp >= 1.4 else (3 if rr_sp >= 1.0 else 0)))
            s2_sc += (5 if scr_v <= 11.5 else (4 if scr_v <= 15.5 else (2 if scr_v <= 20.0 else 1)))
            s2_sc += (5 if sup_v >= 50.0 else (3 if sup_v >= 28.0 else 1))
            if ov_v >= 25.0 or rr_sp < 0.85:
                s2_sc = min(s2_sc, 6)
            s2_sc = max(0, min(25, int(round(s2_sc))))

            # 3) 周日趋势与相对大盘 RS (15分)
            wk_bull, wk_flat = False, True
            if i >= 49:
                wk_c = C[i - 45:i + 1:5]
                if len(wk_c) >= 10:
                    w5 = float(np.mean(wk_c[-5:]))
                    w10 = float(np.mean(wk_c[-10:]))
                    wk_bull = bool(ci >= w5 and w5 >= w10 * 0.992)
                    wk_flat = bool(ci >= w10 * 0.97)
            sr = sh_reg.get(d_str) or {"above20": True, "above60": True, "ret20": 0.0, "ret60": 0.0}
            ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
            ret60_s = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else ret20_s
            rs_ex = round(0.65 * (ret20_s - sr["ret20"]) + 0.35 * (ret60_s - sr["ret60"]), 1)
            rs_sc = 4 if rs_ex >= 5.0 else (3 if rs_ex >= 0.0 else (2 if rs_ex >= -5.0 else (1 if rs_ex >= -10.0 else 0)))
            ln_i = int(lights_a[i])
            s3_sc = max(0, min(15, (5 if wk_bull else (3 if wk_flat else 1)) + min(max(ln_i, 0), 6) + rs_sc))

            # 4) 量价与防滞涨 (15分)
            vh_i = bool(vwap_hold_a[i])
            ret5d = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
            up_shd = max(0.0, (hi_i - max(oi, ci)) / ci * 100.0)
            vr5_20 = (float(v_ma5_a[i]) / avg_v20) if (avg_v20 > 0 and not np.isnan(v_ma5_a[i])) else 1.0
            vr1_20 = (float(V[i]) / avg_v20) if avg_v20 > 0 else 1.0
            is_upper_stall = bool(ret5d >= 0.0 and max(vr5_20, vr1_20) >= 2.0 and up_shd > 3.0)
            is_shrink_hold = bool(-3.0 <= ret5d < 0.0 and vr5_20 < 0.90)
            s4_sc = (8 if udv10 >= 1.35 else (6 if udv10 >= 1.15 else (4 if udv10 >= 0.92 else 1)))
            s4_sc += (4 if vh_i else 1) + (2 if (ln_i >= 4 and udv10 >= 1.15) else 0)
            if is_upper_stall:
                s4_sc -= 4
            elif is_shrink_hold:
                s4_sc += 2
            s4_sc = max(0, min(15, int(round(s4_sc))))

            # 6) 基本面·流动性·防踩踏 (10分)
            has_fatal = bool(v98._has_common_fatal_risk(s, i))
            avg_amt20 = float(amt_ma20_a[i]) if not np.isnan(amt_ma20_a[i]) else float(amt_wan_a[i])
            min_r20 = float(np.nanmin(pct_arr[i - 19:i + 1])) if i >= 20 else 0.0
            is_zombie = bool(0.0 < avg_amt20 < 3000.0)
            has_crash20 = bool(min_r20 <= -8.0)
            if is_loss or has_fatal:
                s6_sc = 0
            else:
                s6_sc = 7
                if is_zombie:
                    s6_sc = 1
                elif avg_amt20 >= 30000.0:
                    s6_sc += 2
                elif avg_amt20 >= 10000.0:
                    s6_sc += 1
                if has_crash20:
                    s6_sc -= 3
            s6_sc = max(0, min(10, int(round(s6_sc))))

            pre_tot = max(5, min(85, s1_sc + s2_sc + s3_sc + s4_sc + s6_sc))
            if is_zombie:
                pre_tot = min(pre_tot, 45)
            if is_loss or has_fatal:
                pre_tot = min(pre_tot, 35)

            # 分层抽样保大小：>=68分全部保留（用于真实账户与高精度细分），<68分按 1/4 均匀抽样（保6年全分布打假）
            if pre_tot < 68 and ((i // 5) % 4 != 0):
                continue

            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            d1_str = dates[i + 1]
            dow0 = int(datetime.date.fromisoformat(d_str).weekday())
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())

            # 4 套买法 + 强压止盈对照（严格因果零水分！）
            o1, h1, l1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            op1 = (o1 / ci - 1.0) * 100.0
            ow_zt1 = (l1 >= zt1_px - 0.005)

            ex_t0 = _sim_d2_exit(s, dates, buy_idx=i, entry=ci)
            ex_narrow = ex_sup1 = ex_sup3 = ex_t1d = ex_res = None

            if not ow_zt1:
                # 买法1：现行自选条窄幅低吸 (-0.4%~-0.8%，不接<-3.5%跳空飞刀)
                b_hi_n = round(ci * 0.996, 2)
                if (-3.5 <= op1 <= 1.0) and (l1 <= b_hi_n + 1e-4):
                    ex_narrow = _sim_d2_exit(s, dates, buy_idx=i + 1, entry=min(o1, b_hi_n))

                # 买法3：四核同款 T1 动态买带 (-1.0%~+1.0%) + D2 / 头顶强压止盈
                if -1.0 <= op1 <= 1.0:
                    dip05 = round(ci * 0.995, 2)
                    fill_d = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
                    ex_t1d = _sim_d2_exit(s, dates, buy_idx=i + 1, entry=fill_d)
                    ex_res = _sim_res_target_exit(s, dates, buy_idx=i + 1, entry=fill_d, res_px=first_res)

                # 买法2a：拟改新版 · 锚定脚下真实第一支撑位 ±0.8%（次日 T+1 回踩买）
                sup_hi = round(min(first_sup * 1.008, ci * 0.996), 2)
                sup_stp = round(first_sup * 0.975, 2)
                if sup_hi > sup_stp and (o1 > sup_stp) and (l1 <= sup_hi + 1e-4) and (l1 > sup_stp):
                    fill_s = min(o1, sup_hi)
                    ex_sup1 = _sim_d2_exit(s, dates, buy_idx=i + 1, entry=fill_s, custom_stop_px=max(sup_stp, round(fill_s * 0.955, 2)))

            # 买法2b：锚定真实第一支撑位（耐心等 1~3 天回踩到脚下支撑再接！）
            sup_hi3 = round(min(first_sup * 1.008, ci * 0.996), 2)
            sup_stp3 = round(first_sup * 0.975, 2)
            if sup_hi3 > sup_stp3:
                for step_w in range(1, 4):
                    kw = i + step_w
                    if kw + 1 >= n:
                        break
                    ow, lw_k = float(O[kw]), float(L[kw])
                    if ow <= sup_stp3 or lw_k <= sup_stp3:
                        break  # 砸穿支撑作废，不接飞刀
                    if lw_k <= sup_hi3 + 1e-4:
                        fill_s3 = min(ow, sup_hi3)
                        ex_sup3 = _sim_d2_exit(s, dates, buy_idx=kw, entry=fill_s3, custom_stop_px=max(sup_stp3, round(fill_s3 * 0.955, 2)))
                        if ex_sup3:
                            ex_sup3 = [ex_sup3[0], ex_sup3[1], ex_sup3[2], dates[kw]]
                        break

            # 标志位打包：bit0=wk_bull, bit1=upper_stall, bit2=shrink_hold, bit3=zombie, bit4=crash20, bit5=rs>=5, bit6=rs<0
            f_bits = (
                (1 if wk_bull else 0)
                | (2 if is_upper_stall else 0)
                | (4 if is_shrink_hold else 0)
                | (8 if is_zombie else 0)
                | (16 if has_crash20 else 0)
                | (32 if rs_ex >= 5.0 else 0)
                | (64 if rs_ex < 0.0 else 0)
            )
            diag_events.append([
                d_str, d1_str, code, pre_tot, s1_sc, s2_sc, s3_sc, s4_sc, s6_sc,
                g3_ok, dow0, dow1, f_bits,
                ex_t0, ex_narrow, ex_sup1, ex_sup3, ex_t1d, ex_res,
            ])

    # ==================== 2) 🏆 第一套标杆：精简三核王牌 (LOW_QI / TU_6L / DI_TO_QI) ====================
    s1_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        qi_c = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
        tu_c = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
        cand_s1 = [int(x) for x in np.where((qi_c >= 2) | (tu_c >= 2))[0] if 65 <= int(x) < n - 3]
        for i in cand_s1:
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            ci = float(C[i])
            if ci <= 0:
                continue
            r_kw = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
            if not r_kw.get("passed") or r_kw["pool"] not in ("LOW_QI", "TU_6L", "DI_TO_QI"):
                continue
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            op1 = (o1 / ci - 1.0) * 100.0
            if l1 >= zt1_px - 0.005 or not (-1.0 <= op1 <= 1.0):
                continue
            dip05 = round(ci * 0.995, 2)
            fill_px = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
            ex_d2 = _sim_d2_exit(s, dates, buy_idx=i + 1, entry=fill_px)
            if not ex_d2:
                continue
            sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            d1_str = dates[i + 1]
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
            s1_events.append([d_str, d1_str, code, round(float(r_kw.get("v156_score") or r_kw["score"]), 1), g3_ok, dow1, ex_d2])

    # ==================== 3) 🔷 第二套复核：精锐高换手分歧首板狙击枪 (F05 >6% & >10%) ====================
    f05_events = []
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    zt_px2 = np.round(np.nan_to_num(prev_C, nan=0.0) * 1.10 + 1e-8, 2)
    is_zt2 = (C >= zt_px2 - 0.005) & (pct_arr >= 9.5)
    is_flat2 = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    prev_zt2 = np.roll(is_zt2, 1); prev_zt2[0] = False
    cand_f05 = [int(x) for x in np.where(is_zt2 & (~prev_zt2) & (~is_flat2) & (C >= min_px))[0] if 130 <= int(x) < n - 3]
    for i in cand_f05:
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        mv_hist = mv_today * (ci / c_last) if (mv_today > 0 and c_last > 0) else 0.0
        th_val = float(T_hist[i]) if (not np.isnan(T_hist[i]) and T_hist[i] > 0) else None
        res2 = s2_core.eval_v19_3_two_conditions(
            df.iloc[max(0, i - 134): i + 1], code=code, name=name,
            float_mv=mv_hist, capital=cap, free_turnover_pct=th_val,
            sh_bull20=True, sh_ma60_safe=True, mkt_up_ok=True, nuke_safe=True,
        )
        f05_hits = [h for h in res2 if h["cond_id"] == "COND_F05_LOCK"]
        if not f05_hits:
            continue
        h2 = f05_hits[0]
        turn2 = float(h2["turnover_pct"])
        ov2 = float(h2["ov_ratio"])
        if turn2 <= 6.0:
            continue
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            continue
        op1 = (o1 / ci - 1.0) * 100.0
        # 买法A：经典水下 -1.5% 挂单低吸
        ex_dip_d2 = ex_dip_d3 = ex_band_d2 = ex_band_d3 = None
        dp15 = round(ci * 0.985, 2)
        if -3.5 <= op1 <= 1.5 and l1 <= dp15 + 1e-4:
            px_a = min(o1, dp15)
            ex_dip_d2 = _sim_d2_exit(s, dates, buy_idx=i + 1, entry=px_a, stop_ratio=0.948)
            ex_dip_d3 = _sim_d3_trail_exit(s, dates, buy_idx=i + 1, entry=px_a, stop_ratio=0.948)
        # 买法B：动态买带 (-1.5% ~ +0.5%) 防踏空
        if -1.5 <= op1 <= 0.5:
            px_b = min(o1, dp15) if (l1 <= dp15 + 1e-4) else o1
            ex_band_d2 = _sim_d2_exit(s, dates, buy_idx=i + 1, entry=px_b, stop_ratio=0.948)
            ex_band_d3 = _sim_d3_trail_exit(s, dates, buy_idx=i + 1, entry=px_b, stop_ratio=0.948)
        if not (ex_dip_d2 or ex_band_d2):
            continue
        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        d1_str = dates[i + 1]
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
        f05_events.append([
            d_str, d1_str, code, round(float(h2["score"]), 1), 1 if sr["above20"] else 0, dow1,
            round(turn2, 1), round(ov2, 1), ex_dip_d2, ex_dip_d3, ex_band_d2, ex_band_d3,
        ])

    return diag_events, s1_events, f05_events, daily_br, n


def run_shard(args):
    _ensure_heavy_imports()
    t0 = time.time()
    probe_all_links_fast()
    idx_map, idx_info, peer_maps, sh_reg, z1000_reg = build_index_and_peers_6y()
    if not idx_map:
        raise RuntimeError("大盘指数6年K线拉取失败，请重试")
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_list = []
    for sym in sorted(quotes.keys()):
        q = quotes[sym]
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        code_s = str(q.get("code") or "").strip()
        if not s2_core.is_mainboard_code(code_s):
            continue
        if q["close"] <= 0 or q["prev_close"] <= 0:
            continue
        valid_list.append(q)

    shard_quotes = [q for idx_i, q in enumerate(valid_list) if idx_i % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_quotes = shard_quotes[:args.max_stocks]

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V21.7 一键诊股打假×三体系联测拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
    t_dl0 = time.time()

    def _dl_one(q):
        df, has_amt = fetch_kline_6y_multilink(q["symbol"], qfq=True)
        if df.empty or len(df) < 135:
            return None
        return (q, list(df.itertuples(index=False, name=None)), has_amt)

    tasks = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for res in ex.map(_dl_one, shard_quotes):
            if res is not None:
                tasks.append(res)
    dl_sec = round(time.time() - t_dl0, 1)

    t_cmp0 = time.time()
    cpu_n = max(1, min(os.cpu_count() or 2, 4))
    all_diag, all_s1, all_f05, br_agg = [], [], [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for de, s1e, f5e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_diag.extend(de)
            all_s1.extend(s1e)
            all_f05.extend(f5e)
            total_bars += nb
            for dk, tup in dbr.items():
                prev = br_agg.get(dk)
                if prev is None:
                    br_agg[dk] = [tup[0], tup[1], tup[2], tup[3]]
                else:
                    prev[0] += tup[0]; prev[1] += tup[1]; prev[2] += tup[2]; prev[3] += tup[3]

    cmp_sec = round(time.time() - t_cmp0, 1)
    os.makedirs(args.out_dir, exist_ok=True)
    out_path = os.path.join(args.out_dir, f"shard_{args.shard_idx}.json")
    payload = {
        "shard_idx": args.shard_idx,
        "stocks_total": len(shard_quotes),
        "stocks_ok": len(tasks),
        "bars": total_bars,
        "dl_sec": dl_sec,
        "cmp_sec": cmp_sec,
        "elapsed": round(time.time() - t0, 1),
        "diag_events": all_diag,
        "s1_events": all_s1,
        "f05_events": all_f05,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 诊股={len(all_diag)} 三核={len(all_s1)} F05={len(all_f05)} | 耗时={payload['elapsed']}s (拉{dl_sec}s+算{cmp_sec}s)", flush=True)


# ==================== 纯标库极速汇总器（--merge） ====================
def _calc_stats_tuples(vals):
    m = len(vals)
    if m == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "big_w": 0.0, "big_l": 0.0, "hd": 0.0}
    rets = [v[0] for v in vals]
    hds = [v[1] for v in vals]
    win_r = sum(1 for r in rets if r > 0) / m * 100.0
    avg_r = sum(rets) / m
    gp = sum(r for r in rets if r > 0)
    gl = abs(sum(r for r in rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    big_w = sum(1 for r in rets if r >= 8.0) / m * 100.0
    big_l = sum(1 for r in rets if r <= -3.5) / m * 100.0
    return {
        "n": m, "win": round(win_r, 1), "avg": round(avg_r, 3), "pf": round(min(pf, 99.9), 2),
        "big_w": round(big_w, 1), "big_l": round(big_l, 1), "hd": round(sum(hds) / m, 1),
    }


def _sim_account_curve(trades, max_slots=3, default_w=0.333):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_eq": 100000.0, "yearly": {}, "avg_hd": 0.0}
    by_day = {}
    for tr in trades:
        by_day.setdefault(tr["ed"], []).append(tr)
    equity = 100000.0
    peak_eq = 100000.0
    max_dd = 0.0
    active = []
    closed_rets = []
    closed_hds = []
    yr_start, yr_peak, yr_mdd, yr_cnt, yr_end = {}, {}, {}, {}, {}

    all_days = sorted(set(list(by_day.keys()) + [t["xd"] for t in trades]))
    for d in all_days:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = equity; yr_peak[yr] = equity; yr_mdd[yr] = 0.0; yr_cnt[yr] = 0

        still = []
        for pos in active:
            if pos["xd"] <= d:
                equity += pos["alloc"] * (pos["ret"] / 100.0)
                closed_rets.append(pos["ret"]); closed_hds.append(pos["hd"])
                if equity > peak_eq:
                    peak_eq = equity
                dd = (peak_eq - equity) / peak_eq * 100.0
                if dd > max_dd:
                    max_dd = dd
                if equity > yr_peak[yr]:
                    yr_peak[yr] = equity
                ydd = (yr_peak[yr] - equity) / yr_peak[yr] * 100.0
                if ydd > yr_mdd[yr]:
                    yr_mdd[yr] = ydd
            else:
                still.append(pos)
        active = still
        yr_end[yr] = equity

        cands = by_day.get(d)
        if not cands:
            continue
        cands.sort(key=lambda x: x["sc"], reverse=True)
        for tr in cands:
            if any(p["c"] == tr["c"] for p in active):
                continue
            if len(active) >= max_slots:
                break
            used_cash = sum(p["alloc"] for p in active)
            free_cash = max(0.0, equity - used_cash)
            alloc = min(equity * float(tr.get("w", default_w)), free_cash)
            if alloc < 1000.0:
                continue
            active.append({"c": tr["c"], "xd": tr["xd"], "ret": tr["ret"], "hd": tr["hd"], "alloc": alloc})
            yr_cnt[yr] = yr_cnt.get(yr, 0) + 1

    for pos in sorted(active, key=lambda x: x["xd"]):
        yr = pos["xd"][:4]
        yr_start.setdefault(yr, equity); yr_peak.setdefault(yr, equity); yr_mdd.setdefault(yr, 0.0); yr_cnt.setdefault(yr, 0)
        equity += pos["alloc"] * (pos["ret"] / 100.0)
        closed_rets.append(pos["ret"]); closed_hds.append(pos["hd"])
        if equity > peak_eq:
            peak_eq = equity
        dd = (peak_eq - equity) / peak_eq * 100.0
        if dd > max_dd:
            max_dd = dd
        if equity > yr_peak[yr]:
            yr_peak[yr] = equity
        ydd = (yr_peak[yr] - equity) / yr_peak[yr] * 100.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        yr_end[yr] = equity

    tot_ret = (equity / 100000.0 - 1.0) * 100.0
    cagr = ((equity / 100000.0) ** (1.0 / 5.92) - 1.0) * 100.0 if equity > 0 else -99.0
    calmar = (cagr / max_dd) if max_dd > 0.1 else cagr
    gp = sum(r for r in closed_rets if r > 0)
    gl = abs(sum(r for r in closed_rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    win_r = sum(1 for r in closed_rets if r > 0) / len(closed_rets) * 100.0 if closed_rets else 0.0
    yearly = {}
    for yr in sorted(yr_start.keys()):
        st_e = yr_start[yr]; en_e = yr_end.get(yr, st_e)
        yearly[yr] = {"ret": round((en_e / st_e - 1.0) * 100.0, 1), "mdd": round(yr_mdd.get(yr, 0.0), 1), "n": yr_cnt.get(yr, 0)}
    return {
        "n": len(closed_rets), "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1),
        "mdd": round(max_dd, 1), "calmar": round(calmar, 2), "win": round(win_r, 1),
        "pf": round(min(pf, 99.9), 2), "end_eq": round(equity, 0), "yearly": yearly,
        "avg_hd": round(sum(closed_hds) / len(closed_hds), 1) if closed_hds else 0.0,
    }


def merge_and_generate_txt():
    files = sorted(glob.glob("bt_wide_shards/shard_*.json"))
    if not files:
        print("❌ 未找到任何分片文件！", flush=True)
        return

    all_diag, all_s1, all_f05, br_tot = [], [], [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
        all_diag.extend(d.get("diag_events") or [])
        all_s1.extend(d.get("s1_events") or [])
        all_f05.extend(d.get("f05_events") or [])
        for dk, arr in (d.get("daily_br") or {}).items():
            prev = br_tot.get(dk)
            if prev is None:
                br_tot[dk] = list(arr)
            else:
                prev[0] += arr[0]; prev[1] += arr[1]; prev[2] += arr[2]; prev[3] += arr[3]

    dates_s = sorted(br_tot.keys())
    up_r_map, ma3_map, dt_map = {}, {}, {}
    hist = []
    for dk in dates_s:
        tot, up, zt, dt = br_tot[dk]
        ur = (up / tot * 100.0) if tot > 0 else 50.0
        up_r_map[dk] = ur
        dt_map[dk] = dt
        hist.append(ur)
        ma3_map[dk] = sum(hist[-3:]) / len(hist[-3:])

    def _is_warm_s1(sd, g3_ok):
        return bool(g3_ok == 1 and up_r_map.get(sd, 0.0) >= 45.0 and ma3_map.get(sd, 0.0) >= 45.0)

    def _is_warm_f05(sd, sh20):
        return bool(sh20 == 1 and up_r_map.get(sd, 0.0) >= 45.0 and ma3_map.get(sd, 0.0) >= 45.0 and dt_map.get(sd, 0) < 25)

    # diag_events tuple layout:
    # 0:sd, 1:d1, 2:code, 3:pre_tot, 4:s1, 5:s2, 6:s3, 7:s4, 8:s6,
    # 9:g3, 10:dow0, 11:dow1, 12:f_bits, 13:ex_t0, 14:ex_narrow, 15:ex_sup1, 16:ex_sup3, 17:ex_t1d, 18:ex_res
    diag_warm = [e for e in all_diag if _is_warm_s1(e[0], e[9]) and e[11] != 4]

    def _fmt_st(nm, st):
        if st["n"] == 0:
            return f"  {nm:<38s} | 无样本"
        grade = (
            "👑极香大胜" if (st["n"] >= 30 and st["pf"] >= 2.2 and st["win"] >= 60.0)
            else ("🟢正期望可做" if (st["n"] >= 30 and st["pf"] >= 1.5 and st["win"] >= 54.0)
                  else ("🟡微正偏弱" if (st["n"] >= 20 and st["pf"] >= 1.15)
                        else ("⚠️样本少" if st["n"] < 20 else "🔴负期望别买")))
        )
        return (
            f"  {nm:<38s} | 笔:{st['n']:6d} | 胜率:{st['win']:4.1f}% | 均益:{st['avg']:+.3f}% | "
            f"PF:{st['pf']:4.2f} | 大肉:{st['big_w']:4.1f}% | 大亏:{st['big_l']:4.1f}% | 均持:{st['hd']:3.1f}天 | {grade}"
        )

    def _fmt_oo(nm, evs, idx_ex):
        in_v = [e[idx_ex] for e in evs if e[0] <= "2023-12-31" and e[idx_ex]]
        out_v = [e[idx_ex] for e in evs if e[0] >= "2024-01-01" and e[idx_ex]]
        all_v = [e[idx_ex] for e in evs if e[idx_ex]]
        si, so, sa = _calc_stats_tuples(in_v), _calc_stats_tuples(out_v), _calc_stats_tuples(all_v)
        if sa["n"] == 0:
            return f"  {nm:<40s} | 无样本"
        ok_in = (si["n"] >= 10 and si["pf"] >= 1.6 and si["avg"] > 0.35)
        ok_out = (so["n"] >= 10 and so["pf"] >= 1.6 and so["avg"] > 0.35)
        god = (si["n"] >= 10 and so["n"] >= 10 and si["pf"] >= 2.2 and so["pf"] >= 2.2 and sa["win"] >= 58.0)
        tag = "👑双盲封神" if god else ("✅双盲通过" if (ok_in and ok_out) else ("🟡偏弱待调" if (si["avg"] > 0 and so["avg"] > 0 and sa["n"] >= 20) else "❌双盲淘汰"))
        si_s = f"{si['n']:4d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "   0笔"
        so_s = f"{so['n']:4d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "   0笔"
        return (
            f"  {nm:<40s} | 6年:{sa['n']:5d}笔 胜{sa['win']:4.1f}% 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} | "
            f"21~23内: {si_s} | 24~26外: {so_s} | {tag}"
        )

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 155,
        "  24人顶级实战投研委员会 · V21.7「一键诊股V21.5融合六维打假 × 真实支撑低吸vs窄幅低吸 × F05复核 × 三体系6年决战」报告",
        "=" * 155,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"采样样本量: 一键诊股 {len(all_diag)} 股日(暖盘非周五 {len(diag_warm)}) | 第一套三核 {len(all_s1)} 次 | 第二套F05 {len(all_f05)} 次",
        "说明: 历史无老王明暗盘，本报告打假「验前五维底分(满分85分)」的真实区分度与买卖价位；实盘叠加老王15分+一票否决后风控更严。",
        "",
    ]

    # ==================== 【一、🩺 一键诊股 V21.5 验前底分(满分85) 全分段单调性打假】 ====================
    lines.append("-" * 155)
    lines.append("【一、🩺 一键诊股 V21.5 验前底分(满分85分) 全分段 6 年打假（检验：是不是分数越高越赚钱？几分以上才值得买？）】")
    lines.append("-" * 155)
    score_bands = [
        ("≥76分 (超级高分金矿带)", lambda e: e[3] >= 76),
        ("72~75分 (优等高分带)", lambda e: 72 <= e[3] <= 75),
        ("68~71分 (中上良好带)", lambda e: 68 <= e[3] <= 71),
        ("62~67分 (中等观察带)", lambda e: 62 <= e[3] <= 67),
        ("55~61分 (一般偏平带)", lambda e: 55 <= e[3] <= 61),
        ("46~54分 (偏弱慎碰带)", lambda e: 46 <= e[3] <= 54),
        ("≤45分 (僵尸股/亏损硬伤否决带)", lambda e: e[3] <= 45),
    ]
    lines.append("  A) 全样本(2021~2026穿越牛熊 · 统一按 T1动态买带 + D2卖法 检验纯粹打分区分度):")
    for nm, fn in score_bands:
        vals = [e[17] for e in all_diag if fn(e) and e[17]]
        lines.append(_fmt_st(nm, _calc_stats_tuples(vals)))
    lines.append("  B) 叠加暖盘总闸(G3季线 + 全主板广度>=45% + 非周五买 · 同按 T1动态买带 + D2):")
    for nm, fn in score_bands:
        vals = [e[17] for e in diag_warm if fn(e) and e[17]]
        lines.append(_fmt_st(nm, _calc_stats_tuples(vals)))
    lines.append("")

    # ==================== 【二、🎯 自选诊股 4 套买点 × 2 套卖法 1对1 大比拼】 ====================
    lines.append("-" * 155)
    lines.append("【二、🎯 自选诊股 4 套买点大比拼（现行窄幅-0.4%~-0.8% vs 锚定真实第一支撑位±0.8% vs T1动态买带 vs 当天买）× D2/头顶强压卖】")
    lines.append("-" * 155)
    buy_pools = [
        ("全样本 · 诊股底分 ≥ 72分", [e for e in all_diag if e[3] >= 72]),
        ("全样本 · 诊股底分 ≥ 76分", [e for e in all_diag if e[3] >= 76]),
        ("暖盘总闸 · 诊股底分 ≥ 70分", [e for e in diag_warm if e[3] >= 70]),
        ("暖盘总闸 · 诊股底分 ≥ 74分", [e for e in diag_warm if e[3] >= 74]),
        ("暖盘总闸 · 诊股底分 ≥ 76分", [e for e in diag_warm if e[3] >= 76]),
    ]
    for grp_nm, sub in buy_pools:
        lines.append(f"  ▶ {grp_nm} (总候选 {len(sub)} 次):")
        lines.append(_fmt_st("  1) 现行自选条·次日窄幅低吸(-0.4%~-0.8%)+D2", _calc_stats_tuples([e[14] for e in sub if e[14]])))
        lines.append(_fmt_st("  2a) 新版拟改·次日锚定真实支撑位(±0.8%)+D2", _calc_stats_tuples([e[15] for e in sub if e[15]])))
        lines.append(_fmt_st("  2b) 新版拟改·3天内耐心等真实支撑位+D2", _calc_stats_tuples([e[16] for e in sub if e[16]])))
        lines.append(_fmt_st("  3) 四核同款·次日动态买带(-1%~+1%)+D2", _calc_stats_tuples([e[17] for e in sub if e[17]])))
        lines.append(_fmt_st("  4) T0当天尾盘直接买+D2", _calc_stats_tuples([e[13] for e in sub if e[13]])))
        lines.append(_fmt_st("  ★ 卖法对照·次日动态买带 → 头顶第一强压止盈", _calc_stats_tuples([e[18] for e in sub if e[18]])))
    lines.append("")

    # ==================== 【三、🔬 六维诊股“五项技术因子＋本次新加3因子”单因子逐项打假】 ====================
    lines.append("-" * 155)
    lines.append("【三、🔬 诊股单因子逐项打假（全样本统一用 T1动态买带+D2 · 验明哪项真有效、哪项是噪音，尤其检验刚加入的RS/防滞涨/僵尸/踩踏！）】")
    lines.append("-" * 155)
    factor_specs = [
        ("维度1·低位安全垫 高分(>=15/20)", lambda e: e[4] >= 15),
        ("维度1·低位安全垫 中分(10~14/20)", lambda e: 10 <= e[4] <= 14),
        ("维度1·低位安全垫 低分(<10/20·高位)", lambda e: e[4] < 10),
        ("维度2·筹码与盈亏比 高分(>=18/25)", lambda e: e[5] >= 18),
        ("维度2·筹码与盈亏比 中分(12~17/25)", lambda e: 12 <= e[5] <= 17),
        ("维度2·筹码与盈亏比 低分(<12/25·压顶)", lambda e: e[5] < 12),
        ("维度3·周线多头(wk_bull)", lambda e: (e[12] & 1) != 0),
        ("维度3·周线非多头", lambda e: (e[12] & 1) == 0),
        ("🆕新加·相对大盘 RS >= +5% (领涨强势)", lambda e: (e[12] & 32) != 0),
        ("🆕新加·相对大盘 RS 0% ~ +5% (温和跑赢)", lambda e: (e[12] & 32) == 0 and (e[12] & 64) == 0),
        ("🆕新加·相对大盘 RS < 0% (跑输大盘)", lambda e: (e[12] & 64) != 0),
        ("维度4·量价吸筹 高分(>=12/15)", lambda e: e[7] >= 12),
        ("维度4·量价吸筹 低分(<=6/15)", lambda e: e[7] <= 6),
        ("🆕新加·放量长上影滞涨(扣4分项)", lambda e: (e[12] & 2) != 0),
        ("🆕新加·近5日缩量抗跌(加2分项)", lambda e: (e[12] & 4) != 0),
        ("🆕新加·20日均额<3000万 僵尸股(硬封顶)", lambda e: (e[12] & 8) != 0),
        ("🆕新加·20日均额>=3000万 正常流动性", lambda e: (e[12] & 8) == 0),
        ("🆕新加·近20日出现<=-8% 暴跌踩踏(扣3分)", lambda e: (e[12] & 16) != 0),
        ("🆕新加·近20日无单日暴跌踩踏", lambda e: (e[12] & 16) == 0),
    ]
    for nm, fn in factor_specs:
        vals = [e[17] for e in all_diag if fn(e) and e[17]]
        lines.append(_fmt_st(nm, _calc_stats_tuples(vals)))
    lines.append("")

    # ==================== 【四、⚖️ 一键诊股高分策略 21~23熊市 vs 24~26牛市 双盲反过拟合核验】 ====================
    lines.append("-" * 155)
    lines.append("【四、⚖️ 一键诊股高分策略 2021~2023 熊震市 vs 2024~2026 震荡牛 双盲核验】")
    lines.append("-" * 155)
    oo_specs = [
        ("暖盘·诊>=72分 × 现行窄幅低吸(-0.4%~-0.8%)", [e for e in diag_warm if e[3] >= 72], 14),
        ("暖盘·诊>=72分 × 新版次日真实支撑低吸", [e for e in diag_warm if e[3] >= 72], 15),
        ("暖盘·诊>=72分 × 新版3日内等真实支撑低吸", [e for e in diag_warm if e[3] >= 72], 16),
        ("暖盘·诊>=72分 × 四核同款T1动态买带(-1~+1%)", [e for e in diag_warm if e[3] >= 72], 17),
        ("暖盘·诊>=76分 × 现行窄幅低吸(-0.4%~-0.8%)", [e for e in diag_warm if e[3] >= 76], 14),
        ("暖盘·诊>=76分 × 新版次日真实支撑低吸", [e for e in diag_warm if e[3] >= 76], 15),
        ("暖盘·诊>=76分 × 新版3日内等真实支撑低吸", [e for e in diag_warm if e[3] >= 76], 16),
        ("暖盘·诊>=76分 × 四核同款T1动态买带(-1~+1%)", [e for e in diag_warm if e[3] >= 76], 17),
        ("暖盘·诊>=76分 × T1买带 → 头顶第一强压止盈", [e for e in diag_warm if e[3] >= 76], 18),
        ("全样本·诊>=76分 × 新版次日真实支撑低吸", [e for e in all_diag if e[3] >= 76], 15),
        ("全样本·诊>=76分 × 四核同款T1动态买带", [e for e in all_diag if e[3] >= 76], 17),
    ]
    for nm, sub, ix in oo_specs:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【五、🎯 第二套「精锐分歧首板狙击枪 F05」二次交叉复核】 ====================
    lines.append("-" * 155)
    lines.append("【五、🎯 第二套「首板与起爆 · 精锐分歧首板狙击枪 F05」二次交叉双盲复核（含不同买法 × D2/D3 对比）】")
    lines.append("-" * 155)
    # f05 layout: 0:sd, 1:d1, 2:c, 3:sc, 4:sh20, 5:dow1, 6:turn, 7:ov, 8:dip_d2, 9:dip_d3, 10:band_d2, 11:band_d3
    f05_warm = [e for e in all_f05 if _is_warm_f05(e[0], e[4]) and e[5] != 4]
    f05_specs = [
        ("F05王牌(换手>10%·暖盘) × 水下-1.5% + D2", [e for e in f05_warm if e[6] > 10.0], 8),
        ("F05王牌(换手>10%·暖盘) × 水下-1.5% + D3锁利", [e for e in f05_warm if e[6] > 10.0], 9),
        ("F05王牌(换手>10%·暖盘) × 动态带(-1.5~+0.5)+D2", [e for e in f05_warm if e[6] > 10.0], 10),
        ("F05王牌(换手>10%·暖盘) × 动态带(-1.5~+0.5)+D3", [e for e in f05_warm if e[6] > 10.0], 11),
        ("F05真空(换手>6%+压顶<=5%·暖盘) × -1.5%+D2", [e for e in f05_warm if e[6] > 6.0 and e[7] <= 5.0], 8),
        ("F05真空(换手>6%+压顶<=5%·暖盘) × 动态带+D2", [e for e in f05_warm if e[6] > 6.0 and e[7] <= 5.0], 10),
        ("F05全部(换手>6%·暖盘) × 水下-1.5% + D2", f05_warm, 8),
        ("F05全部(换手>6%·暖盘) × 动态带(-1.5~+0.5)+D2", f05_warm, 10),
    ]
    for nm, sub, ix in f05_specs:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【六、💰 三套评价体系 ¥100,000 真实复利账户 6 年同场大比武】 ====================
    lines.append("-" * 155)
    lines.append("【六、💰 三套评价体系 ¥100,000 真实复利账户 6 年同场大比武（扣0.25%双边摩擦 · 逐年盈亏与回撤）】")
    lines.append("-" * 155)

    def _tr_s1(w_b):
        out = []
        for e in all_s1:
            if not (_is_warm_s1(e[0], e[4]) and e[5] != 4):
                continue
            r, hd, xd = e[6]
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": e[3], "w": w_b})
        return out

    def _tr_f05(sub, ix, w_b):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix]
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": e[3], "w": w_b})
        return out

    def _tr_diag(sub, ix, w_b, is_sup3=False):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            if is_sup3:
                r, hd, xd, ed_u = e[ix]
            else:
                r, hd, xd = e[ix]
                ed_u = e[1] if ix != 13 else e[0]
            out.append({"c": e[2], "ed": ed_u, "xd": xd, "ret": r, "hd": hd, "sc": e[3] * 10 + e[5], "w": w_b})
        return out

    acct_specs = [
        ("🏆第一套·四核波段(精简三核·T1动态带+D2) [2槽]", _tr_s1(0.500), 2, 0.500),
        ("🏆第一套·四核波段(精简三核·T1动态带+D2) [3槽]", _tr_s1(0.333), 3, 0.333),
        ("🔷第二套·F05精锐狙击枪(换手>10%·-1.5%+D3) [2槽]", _tr_f05([e for e in f05_warm if e[6] > 10.0], 9, 0.500), 2, 0.500),
        ("🔷第二套·F05精锐狙击枪(换手>10%·动态带+D3) [2槽]", _tr_f05([e for e in f05_warm if e[6] > 10.0], 11, 0.500), 2, 0.500),
        ("🔷第二套·F05双核(换>10%或压顶<=5%·动态带+D2) [2槽]", _tr_f05([e for e in f05_warm if e[6] > 10.0 or e[7] <= 5.0], 10, 0.500), 2, 0.500),
        ("🩺第三套·诊股>=76分(现行窄幅-0.4%~-0.8%+D2) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 76], 14, 0.333), 3, 0.333),
        ("🩺第三套·诊股>=76分(新版次日真实支撑位+D2) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 76], 15, 0.333), 3, 0.333),
        ("🩺第三套·诊股>=76分(新版3日内等真实支撑+D2) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 76], 16, 0.333, True), 3, 0.333),
        ("🩺第三套·诊股>=76分(T1动态买带-1%~+1%+D2) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 76], 17, 0.333), 3, 0.333),
        ("🩺第三套·诊股>=72分(新版次日真实支撑位+D2) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 72], 15, 0.333), 3, 0.333),
        ("🩺第三套·诊股>=72分(T1动态买带-1%~+1%+D2) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 72], 17, 0.333), 3, 0.333),
        ("🩺第三套·诊股>=76分(T1动态带→头顶强压止盈) [3槽]", _tr_diag([e for e in diag_warm if e[3] >= 76], 18, 0.333), 3, 0.333),
    ]
    summ_accts = []
    for nm, trs, m_s, dw in acct_specs:
        ac = _sim_account_curve(trs, max_slots=m_s, default_w=dw)
        lines.append(f"{nm}")
        lines.append(
            f"  ▶ 6年总收益: {ac['tot_ret']:+6.1f}% (期末 ¥{ac['end_eq']:,.0f}) | 年化CAGR: {ac['cagr']:+5.1f}% | "
            f"最大回撤: -{ac['mdd']:4.1f}% | 卡玛比: {ac['calmar']:4.2f} | 成交:{ac['n']:4d}笔 | 胜率:{ac['win']:4.1f}% | PF:{ac['pf']:4.2f} | 均持:{ac['avg_hd']:.1f}天"
        )
        yr_s = " | ".join(f"{yr}年:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"    逐年明细: {yr_s}")
        summ_accts.append((nm, ac))

    lines.append("=" * 155)

    os.makedirs("docs", exist_ok=True)
    with open("docs/backtest_t1_6y_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🩺 V21.7「一键诊股V21.5融合六维打假 × 真实支撑低吸 × 三体系同场决战」6年回测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 诊股采样: **{len(all_diag)} 股日** | 三核: **{len(all_s1)}** | F05: **{len(all_f05)}** | 最慢分片: **{max_elapsed:.1f}s**",
        "### 💰 三体系核心账户对比（¥100,000起 · 扣0.25%双边摩擦）",
    ]
    for nm, ac in summ_accts[:9]:
        s_lines.append(f"- **{nm}**: 总收益 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | 胜率 {ac['win']:.1f}% | PF {ac['pf']:.2f}")
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整6年诊股打假与三体系比武报告。")
    with open("docs/backtest_t1_6y_summary.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(s_lines) + "\n")
    print("✅ 已生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--shard-idx", type=int, default=0)
    p.add_argument("--shard-total", type=int, default=1)
    p.add_argument("--workers", type=int, default=32)
    p.add_argument("--max-stocks", type=int, default=0)
    p.add_argument("--out-dir", type=str, default="bt_wide_shards")
    p.add_argument("--merge", action="store_true")
    args = p.parse_args()
    if args.merge:
        merge_and_generate_txt()
    else:
        run_shard(args)


if __name__ == "__main__":
    main()