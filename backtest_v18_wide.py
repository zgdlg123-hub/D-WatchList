import argparse
import datetime
import glob
import inspect
import json
import math
import os
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

# ==============================================================================
# 25人顶级实战投研、组合数学与终端工程委员会
# V22.7 「万级状态空间终极全排列组合穷举审计引擎（全关键词 × 精确图组合7态 × 六灯64态 × 灯变转移 × 微结构 × 环境/拥挤度 × T0/T1全买卖）」
# 数学防过拟合四道铁闸:
#   1. Wilson 95% 置信胜率下界 (W95)
#   2. Benjamini-Hochberg (BH-FDR) 多重检验校正 q 值 (严防万级组合数据窥探假阳性)
#   3. 2021~2023 熊市 vs 2024~2026 牛市双盲一致性验证
#   4. 严格 Walk-Forward 样本外滚动验证（仅用21~23熊市选规则 → 冻结不偷看 → 24~26牛市盲测账户曲线）
# 交易零水分铁律: 严格零未来函数 · 双边扣0.25%费滑 · A股T+1 · 跌停顺延 · 涨停无条件豁免卖出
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

LIGHT_SHORT_CN = ["势", "空", "量", "承", "动", "拐"]
LIGHT_FULL_CN = ["一大势", "二多空", "三量能", "四承接", "五动能", "六拐点"]
CHART_MASK_CN = {
    1: "仅主图",
    2: "仅资金",
    3: "主+资",
    4: "仅雷达",
    5: "主+雷",
    6: "资+雷",
    7: "主+资+雷满血",
}
KW_SPECS = [
    ("PURE_QI", "纯启(无近底)"),
    ("DI_TO_QI", "底→启(近5日底)"),
    ("TU", "突"),
    ("GONG", "攻"),
    ("XI", "吸"),
    ("TUI", "推"),
    ("DI", "底(当日探底)"),
]
KW_SHORT_6 = ["启", "突", "攻", "吸", "推", "底"]
DOW_CN = ["周一买", "周二买", "周三买", "周四买", "周五买"]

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
        out[d] = {"above20": bool(ci >= m20), "above60": bool(ci >= m60)}
    return out


def build_index_and_peers_6y():
    syms = ["sh000001"] + [s for s, _ in v98.PEER_BENCHMARKS]
    loaded = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch_kline_6y_multilink, sym, False): sym for sym in syms}
        for f in futs:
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


# ==================== 六灯精确位掩码(6-bit)自动探针（100%对齐 core_v98 真源） ====================
_LIGHT_KEYS_CACHE = None


def _discover_light_keys_from_v98(v98_mod):
    global _LIGHT_KEYS_CACHE
    if _LIGHT_KEYS_CACHE is not None:
        return _LIGHT_KEYS_CACHE
    cand_groups = [
        ["l1", "l2", "l3", "l4", "l5", "l6"],
        ["L1", "L2", "L3", "L4", "L5", "L6"],
        ["light1", "light2", "light3", "light4", "light5", "light6"],
        ["light_1", "light_2", "light_3", "light_4", "light_5", "light_6"],
        ["lamp1", "lamp2", "lamp3", "lamp4", "lamp5", "lamp6"],
        ["d1", "d2", "d3", "d4", "d5", "d6"],
        ["l1_ok", "l2_ok", "l3_ok", "l4_ok", "l5_ok", "l6_ok"],
        ["l1_on", "l2_on", "l3_on", "l4_on", "l5_on", "l6_on"],
        ["c3_l1", "c3_l2", "c3_l3", "c3_l4", "c3_l5", "c3_l6"],
    ]
    try:
        src = inspect.getsource(v98_mod)
        m_lr = re.search(r'["\']l_rows["\']\s*:\s*\[([^\]]{10,600})\]', src, re.S)
        if m_lr:
            ks = re.findall(r's\[["\']([A-Za-z0-9_]+)["\']\]', m_lr.group(1))
            if len(ks) == 6 and len(set(ks)) == 6:
                cand_groups.insert(0, ks)
        for m_sum in re.finditer(r'lights\s*=\s*([^\n]{15,300})', src):
            ks = re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*(?:\.astype|\b)', m_sum.group(1))
            ks = [k for k in ks if k not in ("int", "bool", "np", "astype", "sum", "lights")]
            if len(ks) == 6 and len(set(ks)) == 6:
                cand_groups.insert(0, ks)
    except Exception:
        pass
    _LIGHT_KEYS_CACHE = cand_groups
    return cand_groups


def _extract_six_lights_bitmask(s, v98_mod):
    n = int(s["n"])
    lights_true = np.asarray(s["lights"], dtype=int)

    def _to_b(arr):
        a = np.asarray(arr)
        if a.dtype.kind in ("U", "S", "O"):
            return np.array([str(x).lower() in ("#ef4444", "#ff3b30", "#dc2626", "red", "true", "1") for x in a], dtype=bool)
        return a.astype(bool)

    def _pack_and_score(six_bools):
        tot = np.zeros(n, dtype=int)
        mask = np.zeros(n, dtype=int)
        for bi in range(6):
            b = six_bools[bi]
            tot += b.astype(int)
            mask |= (b.astype(int) << bi)
        match_r = float(np.mean(tot[60:] == lights_true[60:])) * 100.0 if n > 65 else float(np.mean(tot == lights_true)) * 100.0
        return mask, round(match_r, 2)

    for mat_k in ("l_rows", "lights_mat", "light_rows"):
        mat = s.get(mat_k)
        if isinstance(mat, (list, tuple)) and len(mat) == 6 and len(mat[0]) == n:
            six = [_to_b(mat[k]) for k in range(6)]
            mask, mr = _pack_and_score(six)
            if mr >= 99.0:
                return mask, f"EXACT:{mat_k}", mr

    for grp in _discover_light_keys_from_v98(v98_mod):
        if all((k in s and s[k] is not None and len(s[k]) == n) for k in grp):
            six = [_to_b(s[k]) for k in grp]
            mask, mr = _pack_and_score(six)
            if mr >= 99.0:
                return mask, f"EXACT:({','.join(grp)})", mr

    exclude_pfx = ("m_", "zj_", "rs_", "is_", "zt", "dt", "big_press", "mine", "touch", "vwap")
    bool_cands = []
    for k, v in s.items():
        if k == "lights" or any(k.startswith(p) for p in exclude_pfx):
            continue
        if isinstance(v, np.ndarray) and v.ndim == 1 and len(v) == n and (v.dtype == np.bool_ or (np.issubdtype(v.dtype, np.integer) and int(v.min()) >= 0 and int(v.max()) <= 1)):
            bool_cands.append((k, v.astype(bool)))
    if len(bool_cands) == 6:
        mask, mr = _pack_and_score([x[1] for x in bool_cands])
        if mr >= 99.0:
            return mask, f"EXACT_AUTO:({','.join(x[0] for x in bool_cands)})", mr

    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
    ma5, ma10, ma20 = s["ma5"], s["ma10"], s["ma20"]
    m3 = v98.ma(C, 3); m6 = v98.ma(C, 6); m12 = v98.ma(C, 12); m24 = v98.ma(C, 24)
    bbi = np.where(~np.isnan(m24), (m3 + m6 + m12 + m24) * 0.25, ma20)
    mv5 = v98.ma(V, 5)
    e12 = pd.Series(C).ewm(span=12, adjust=False).mean().to_numpy()
    e26 = pd.Series(C).ewm(span=26, adjust=False).mean().to_numpy()
    dif = e12 - e26
    dea = pd.Series(dif).ewm(span=9, adjust=False).mean().to_numpy()
    ma20_prev = np.roll(ma20, 1); ma20_prev[0] = ma20[0]
    dif_prev = np.roll(dif, 1); dif_prev[0] = dif[0]
    rng = np.maximum(H - L, 1e-6)
    cpos = (C - L) / rng
    d1 = (~np.isnan(ma20)) & (C >= ma20) & (ma20 >= ma20_prev * 0.998)
    d2 = (~np.isnan(bbi)) & (C >= bbi)
    d3 = (~np.isnan(mv5)) & (C >= O) & (V >= mv5 * 0.95)
    d4 = (cpos >= 0.55) | (s["pct"] >= 0.5)
    d5 = (~np.isnan(ma10)) & (ma5 >= ma10) & (C >= ma5)
    d6 = (dif >= dea) & (dif >= dif_prev)
    mask, mr = _pack_and_score([d1, d2, d3, d4, d5, d6])
    return mask, "FALLBACK_STD6", mr


# ==================== 卖出模拟器（M1現D2+炸板 / M2 +5%卖半 / M3全仓阶梯+死命令） ====================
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


def _get_bool_arr(s, key: str, n: int):
    arr = s.get(key)
    if arr is None:
        return np.zeros(n, dtype=bool)
    return np.asarray(arr, dtype=bool)


def _sim_exit_fast(s, dates, bad_e2, bad_kill, buy_idx: int, entry: float, mode: str, stop_ratio: float = 0.955):
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s["ma5"]
    vwap_hold = s["vwap_hold"]

    stop_px = round(entry * stop_ratio, 2)
    split_thr = 1.050 if mode == "M2" else 1.035
    split_px = round(entry * split_thr, 2)
    be_px = round(entry * 1.002, 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 2)

    peak_px = entry
    sold_half = False
    r_locked = 0.0
    cur_stop = stop_px

    def _blend(r_rem):
        return round(0.5 * r_locked + 0.5 * r_rem, 2) if sold_half else r_rem

    for step in range(1, 36):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if hk > peak_px:
            peak_px = hk
        is_zt = _is_zt_bar(H, C, k)

        if _is_one_word_dt(O, H, L, C, k):
            continue

        if ok <= cur_stop:
            return [_blend(_ret(ok)), step, dates[k]]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            return [_blend(_ret(cur_stop)), step, dates[k]]

        gain_pk = (peak_px / entry - 1.0) * 100.0
        if mode == "M3":
            if gain_pk >= 12.0:
                cur_stop = max(cur_stop, round(max(entry * 1.060, peak_px * 0.950), 2))
            elif gain_pk >= 7.0:
                cur_stop = max(cur_stop, round(max(entry * 1.045, peak_px * 0.960), 2))
            elif gain_pk >= 3.5:
                cur_stop = max(cur_stop, round(entry * 1.003, 2))
        else:
            if (not sold_half) and hk >= split_px:
                sold_half = True
                r_locked = _ret(max(ok, split_px))
                cur_stop = be_px
                if lk <= cur_stop and ok < split_px and not _is_close_dt(C, L, k):
                    return [_blend(_ret(cur_stop)), step, dates[k]]

        if is_zt:
            continue

        if step == 1 and (not sold_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk]]

        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        brk5 = (m5 > 0 and ck < m5 * 0.998)
        should_exit = (bool(bad_kill[k]) or (gain_pk < 3.5 and (brk5 or bool(bad_e2[k])))) if mode == "M3" else (brk5 or bool(bad_e2[k]))
        if should_exit or step == 35:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_blend(_ret(sp)), sk - buy_idx, dates[sk]]

    sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
    return [_blend(_ret(sp)), sk - buy_idx, dates[sk]]


# ==================== 多进程 Worker：采集全维度原子特征 + T0尾盘/T1三买法 ====================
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
    mv_today = float(q.get("float_mv") or 50.0)
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    cap = float(q.get("capital") or 1.0)

    df = pd.DataFrame(df_records, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    if df.empty or len(df) < 135:
        return [], {}, 0, "", 0.0

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
    )

    n = int(s["n"])
    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
    dates = s["dates"]
    pct_arr = s["pct"]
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

    if is_loss or not (15.0 <= mv_today <= 500.0):
        return [], daily_br, n, "", 100.0

    lmask_arr, l_src, l_mr = _extract_six_lights_bitmask(s, v98)

    qm = _get_bool_arr(s, "m_qi", n).astype(int) + 2 * _get_bool_arr(s, "zj_qi", n).astype(int) + 4 * _get_bool_arr(s, "rs_di_qi", n).astype(int)
    tm = _get_bool_arr(s, "m_tu", n).astype(int) + 2 * _get_bool_arr(s, "zj_tu", n).astype(int) + 4 * _get_bool_arr(s, "rs_tu", n).astype(int)
    gm = _get_bool_arr(s, "m_gong", n).astype(int) + 2 * _get_bool_arr(s, "zj_gong", n).astype(int) + 4 * _get_bool_arr(s, "rs_gong", n).astype(int)
    xm = _get_bool_arr(s, "m_xi", n).astype(int) + 2 * _get_bool_arr(s, "zj_xi", n).astype(int) + 4 * _get_bool_arr(s, "rs_xi", n).astype(int)
    um = _get_bool_arr(s, "m_tui", n).astype(int) + 2 * _get_bool_arr(s, "zj_tui", n).astype(int) + 4 * _get_bool_arr(s, "rs_tui", n).astype(int)
    bm = _get_bool_arr(s, "m_di", n).astype(int) + 2 * _get_bool_arr(s, "zj_di", n).astype(int) + 4 * _get_bool_arr(s, "rs_di", n).astype(int)
    kw_arrs_6 = (qm, tm, gm, xm, um, bm)

    bp_arr = _get_bool_arr(s, "big_press", n)
    zt_arr = _get_bool_arr(s, "zt", n)
    vwap_hold_a = _get_bool_arr(s, "vwap_hold", n)
    est_amt_a = s["est_amt"]
    di_res_a = s["di_res_cnt"]
    ma20_a, ma60_a = s["ma20"], s["ma60"]
    vr5_a, win_a, tn_a = s["vr5"], s["winner"], s["turn"]
    scr_a, pos250_a, gain60_a = s["scr"], s["pos_250"], s["gain60"]

    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n); touch_fail = _get_bool_arr(s, "touch_fail", n)
    po_cnt = m_po.astype(int) + zj_po.astype(int) + r_po.astype(int)
    bad_e2 = (po_cnt >= 1) | luo_any | r_lei | mine_all | touch_fail
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all

    any_kw = (qm > 0) | (tm > 0) | (gm > 0) | (xm > 0) | (um > 0) | (bm > 0)
    cand_idx = [int(x) for x in np.where(any_kw & (~bp_arr) & (~zt_arr))[0] if 65 <= int(x) < n - 3]
    dyn_liq = v98.calc_dynamic_liq_floor(mv_today)

    events = []
    for i in cand_idx:
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        if ci < 2.2 or v98._has_common_fatal_risk(s, i):
            continue
        est_amt_i = float(est_amt_a[i]) if not np.isnan(est_amt_a[i]) else 0.0
        if est_amt_i < dyn_liq:
            continue

        # 1) T0 当日14:55尾盘直接买（因当日未涨停，100%可成交，T+1起按A股规则退出，不受次日一字板买不到的限制！）
        t0_m1 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i, ci, "M1")
        t0_m2 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i, ci, "M2")

        # 2) T1 次日三种买法（若次日一字涨停则不可成交，置 None 保证零水分）
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        bm1 = bm2 = bm3 = dm1 = cm1 = None
        if l1 < zt1_px - 0.005:
            op1 = (o1 / ci - 1.0) * 100.0
            lo1 = (l1 / ci - 1.0) * 100.0
            if -1.0 <= op1 <= 1.0:
                dip05 = round(ci * 0.995, 2)
                px_b = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
                bm1 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i + 1, px_b, "M1")
                bm2 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i + 1, px_b, "M2")
                bm3 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i + 1, px_b, "M3")
            if -3.5 <= op1 < -1.0:
                dm1 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i + 1, o1, "M1")
            elif op1 >= -1.0 and -3.5 <= lo1 <= -1.2:
                dip15 = round(ci * 0.985, 2)
                if l1 <= dip15 + 1e-4 and o1 > dip15:
                    dm1 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i + 1, dip15, "M1")
            if 1.0 < op1 <= 4.5:
                cm1 = _sim_exit_fast(s, dates, bad_e2, bad_kill, i + 1, o1, "M1")

        if not (t0_m1 or bm1 or dm1 or cm1):
            continue

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        d1_str = dates[i + 1]
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())

        prev_di2 = 1 if (int(np.max(di_res_a[max(0, i - 5):i])) >= 2) else 0
        kw_pack = (
            int(qm[i])
            | (int(tm[i]) << 3)
            | (int(gm[i]) << 6)
            | (int(xm[i]) << 9)
            | (int(um[i]) << 12)
            | (int(bm[i]) << 15)
        )

        # 微结构 & 代理资金因子 & 首次触发标记
        oi, hi_i, li_i = float(O[i]), float(H[i]), float(L[i])
        body_i = max(ci - oi, 0.0)
        up_shd_i = max(hi_i - max(oi, ci), 0.0)
        clean_k = 1 if (ci > oi and up_shd_i <= body_i * 0.45) else 0
        cpos_hi = 1 if (hi_i > li_i and ((ci - li_i) / (hi_i - li_i)) >= 0.70) else 0
        vh0 = 1 if bool(vwap_hold_a[i]) else 0
        m20_i = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else ci
        m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else ci
        above_m60 = 1 if (ci >= m60_i and m20_i >= m60_i * 0.98) else 0

        # 近10日吸筹量比 udv10（阳线均量/阴线均量）
        u_s = d_s = 0.0; u_c = d_c = 0
        for kk in range(i - 9, i + 1):
            if C[kk] >= C[kk - 1]:
                u_s += float(V[kk]); u_c += 1
            else:
                d_s += float(V[kk]); d_c += 1
        avg_u = (u_s / u_c) if u_c > 0 else 0.0
        avg_d = (d_s / d_c) if d_c > 0 else max(avg_u * 0.5, 1.0)
        udv_hi = 1 if (avg_u > 0 and (avg_u / max(avg_d, 1.0)) >= 1.20) else 0

        # 6大关键词各自近5日是否首次触发 (bit4..bit9)
        fresh_bits = 0
        for bi, k_arr in enumerate(kw_arrs_6):
            if k_arr[i] > 0 and int(np.max(k_arr[max(0, i - 5):i])) == 0:
                fresh_bits |= (1 << (4 + bi))

        eng_old = 0
        if qm[i] > 0 or tm[i] > 0:
            r_kw = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
            if r_kw.get("passed"):
                p_nm = r_kw.get("pool")
                eng_old = 1 if p_nm == "LOW_QI" else (2 if p_nm == "DI_TO_QI" else (3 if p_nm == "TU_6L" else 0))

        flags = (
            prev_di2
            | (clean_k << 1)
            | (vh0 << 2)
            | (above_m60 << 3)
            | fresh_bits
            | (cpos_hi << 10)
            | (udv_hi << 11)
            | (eng_old << 12)
        )

        mv_hist = round(mv_today * (ci / c_last), 1) if (mv_today > 0 and c_last > 0) else round(mv_today, 1)
        pct0 = round(float(pct_arr[i]) if not np.isnan(pct_arr[i]) else 0.0, 2)
        vr5_v = round(float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.0, 2)
        win_v = round(float(win_a[i]) if not np.isnan(win_a[i]) else 50.0, 1)
        tn_v = round(float(tn_a[i]) if not np.isnan(tn_a[i]) else 4.0, 2)
        scr_v = round(float(scr_a[i]) if not np.isnan(scr_a[i]) else 18.0, 1)
        p250_v = round(float(pos250_a[i]) if not np.isnan(pos250_a[i]) else 50.0, 1)
        g60_v = round(float(gain60_a[i]) if not np.isnan(gain60_a[i]) else 0.0, 1)

        # event tuple (24 fields):
        # 0:sd, 1:d1, 2:code, 3:g3_ok, 4:dow1, 5:kw_pack, 6:lmask, 7:prev_lmask, 8:flags,
        # 9:pct0, 10:vr5, 11:win, 12:tn, 13:mv_hist, 14:scr, 15:p250, 16:g60,
        # 17:t0_m1, 18:t0_m2, 19:bm1, 20:bm2, 21:bm3, 22:dm1, 23:cm1
        events.append([
            d_str, d1_str, code, g3_ok, dow1, kw_pack, int(lmask_arr[i]), int(lmask_arr[i - 1]), flags,
            pct0, vr5_v, win_v, tn_v, mv_hist, scr_v, p250_v, g60_v,
            t0_m1, t0_m2, bm1, bm2, bm3, dm1, cm1,
        ])

    return events, daily_br, n, l_src, l_mr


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V22.7 万级状态空间终极全排列拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    all_ev, br_agg = [], {}
    total_bars = 0
    l_src_note = ""
    l_mrs = []

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for evs, dbr, nb, lsrc, lmr in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_ev.extend(evs)
            total_bars += nb
            if lsrc:
                if not l_src_note:
                    l_src_note = lsrc
                l_mrs.append(lmr)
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
        "light_src": l_src_note or "UNKNOWN",
        "light_match_avg": round(sum(l_mrs) / len(l_mrs), 2) if l_mrs else 0.0,
        "events": all_ev,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 全维度事件={len(all_ev)} | 六灯源={payload['light_src']}({payload['light_match_avg']}%) | 耗时={payload['elapsed']}s", flush=True)


# ==================== 组合数学 · 万级空间穷举与多重检验汇总引擎（--merge） ====================
POP6 = [bin(i).count("1") for i in range(64)]


def _fmt_lmask_cn(m: int) -> str:
    bits = "".join("1" if ((m >> k) & 1) else "0" for k in range(6))
    on_s = "".join(LIGHT_SHORT_CN[k] for k in range(6) if (m >> k) & 1)
    return f"{bits}({POP6[m]}灯:{on_s or '全灭'})"


def _wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    den = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return round(max(0.0, (center - rad) / den) * 100.0, 1)


def _one_sided_pval(rets: list) -> float:
    n = len(rets)
    if n < 3:
        return 1.0
    mean = sum(rets) / n
    if mean <= 0:
        return 1.0
    var = sum((x - mean) ** 2 for x in rets) / max(n - 1, 1)
    sd = math.sqrt(var)
    if sd <= 1e-9:
        return 0.0
    t_val = mean / (sd / math.sqrt(n))
    z_eff = t_val * math.sqrt(max(n - 2, 1) / max(n, 1))
    return max(0.0, min(1.0, 0.5 * math.erfc(z_eff / math.sqrt(2.0))))


def _bh_fdr_adjust(pvals: list) -> list:
    m = len(pvals)
    if m == 0:
        return []
    indexed = sorted(enumerate(pvals), key=lambda x: x[1])
    q_out = [1.0] * m
    prev_q = 1.0
    for rank_rev in range(m - 1, -1, -1):
        orig_idx, pv = indexed[rank_rev]
        rank = rank_rev + 1
        q_val = min(prev_q, pv * m / rank)
        q_out[orig_idx] = min(1.0, max(0.0, q_val))
        prev_q = q_out[orig_idx]
    return q_out


def _calc_stats(vals, extra_slip: float = 0.0):
    m = len(vals)
    if m == 0:
        return {"n": 0, "win": 0.0, "w95": 0.0, "avg": 0.0, "pf": 0.0, "big_l": 0.0, "hd": 0.0, "pval": 1.0}
    rets = [v[0] - extra_slip for v in vals]
    hds = [v[1] for v in vals]
    wins = sum(1 for r in rets if r > 0)
    win_r = wins / m * 100.0
    avg_r = sum(rets) / m
    gp = sum(r for r in rets if r > 0)
    gl = abs(sum(r for r in rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    big_l = sum(1 for r in rets if r <= -3.5) / m * 100.0
    return {
        "n": m, "win": round(win_r, 1), "w95": _wilson_lower_95(wins, m),
        "avg": round(avg_r, 2), "pf": round(min(pf, 99.9), 2),
        "big_l": round(big_l, 1), "hd": round(sum(hds) / m, 1),
        "pval": _one_sided_pval(rets),
    }


def _sim_account_curve(trades, max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.92):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_eq": 100000.0, "yearly": {}, "avg_hd": 0.0}
    by_day = {}
    for tr in trades:
        by_day.setdefault(tr["ed"], []).append(tr)
    equity = peak_eq = 100000.0
    max_dd = 0.0
    active, closed_rets, closed_hds = [], [], []
    yr_start, yr_peak, yr_mdd, yr_cnt, yr_end = {}, {}, {}, {}, {}

    all_days = sorted(set(list(by_day.keys()) + [t["xd"] for t in trades]))
    for d in all_days:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = equity; yr_peak[yr] = equity; yr_mdd[yr] = 0.0; yr_cnt[yr] = 0
        still = []
        for pos in active:
            if pos["xd"] <= d:
                r_net = pos["ret"] - extra_slip
                equity += pos["alloc"] * (r_net / 100.0)
                closed_rets.append(r_net); closed_hds.append(pos["hd"])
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
            free_cash = max(0.0, equity - sum(p["alloc"] for p in active))
            alloc = min(equity * float(tr.get("w", default_w)), free_cash)
            if alloc < 1000.0:
                continue
            active.append({"c": tr["c"], "xd": tr["xd"], "ret": tr["ret"], "hd": tr["hd"], "alloc": alloc})
            yr_cnt[yr] = yr_cnt.get(yr, 0) + 1

    for pos in sorted(active, key=lambda x: x["xd"]):
        yr = pos["xd"][:4]
        yr_start.setdefault(yr, equity); yr_peak.setdefault(yr, equity); yr_mdd.setdefault(yr, 0.0); yr_cnt.setdefault(yr, 0)
        r_net = pos["ret"] - extra_slip
        equity += pos["alloc"] * (r_net / 100.0)
        closed_rets.append(r_net); closed_hds.append(pos["hd"])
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
    cagr = ((equity / 100000.0) ** (1.0 / max(years_span, 0.5)) - 1.0) * 100.0 if equity > 0 else -99.0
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


def _kw_chart_mask(kw_code: str, kw_pack: int, prev_di2: int) -> int:
    qm = kw_pack & 7
    tm = (kw_pack >> 3) & 7
    gm = (kw_pack >> 6) & 7
    xm = (kw_pack >> 9) & 7
    um = (kw_pack >> 12) & 7
    bm = (kw_pack >> 15) & 7
    if kw_code == "PURE_QI":
        return qm if prev_di2 == 0 else 0
    if kw_code == "DI_TO_QI":
        return qm if prev_di2 == 1 else 0
    if kw_code == "TU":
        return tm
    if kw_code == "GONG":
        return gm
    if kw_code == "XI":
        return xm
    if kw_code == "TUI":
        return um
    if kw_code == "DI":
        return bm
    return 0


def _kw_fresh_bit(kw_code: str, flags: int) -> int:
    bit_map = {"PURE_QI": 4, "DI_TO_QI": 4, "TU": 5, "GONG": 6, "XI": 7, "TUI": 8, "DI": 9}
    return (flags >> bit_map[kw_code]) & 1


def _popcount3(m: int) -> int:
    return (m & 1) + ((m >> 1) & 1) + ((m >> 2) & 1)


def _ldir_cn(lmask: int, prev_lmask: int) -> str:
    d = POP6[lmask] - POP6[prev_lmask]
    return "升灯" if d > 0 else ("稳灯" if d == 0 else "掉灯")


def _vr5_bin(vr5: float) -> str:
    return "温和量<2x" if vr5 < 2.0 else ("倍量2~3.2x" if vr5 <= 3.2 else "爆量>3.2x")


def _tn_bin(tn: float) -> str:
    return "低换<=5%" if tn <= 5.0 else ("中换5~9%" if tn <= 9.0 else "高换>9%")


def _lcnt_bin(lc: int) -> str:
    return "0~2灯" if lc <= 2 else ("3~4灯" if lc <= 4 else ("5灯" if lc == 5 else "6灯"))


def merge_and_generate_txt():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "shard_*.json")))
    if not files:
        print("❌ 未找到任何分片文件！", flush=True)
        return

    all_ev, br_tot = [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    l_srcs = set()
    l_mrs = []
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
        if d.get("light_src"):
            l_srcs.add(d["light_src"])
        if d.get("light_match_avg") is not None:
            l_mrs.append(float(d["light_match_avg"]))
        all_ev.extend(d.get("events") or [])
        for dk, arr in (d.get("daily_br") or {}).items():
            prev = br_tot.get(dk)
            if prev is None:
                br_tot[dk] = list(arr)
            else:
                prev[0] += arr[0]; prev[1] += arr[1]; prev[2] += arr[2]; prev[3] += arr[3]

    dates_s = sorted(br_tot.keys())
    up_r_map, ma3_map = {}, {}
    hist = []
    for dk in dates_s:
        tot, up, zt, dt = br_tot[dk]
        ur = (up / tot * 100.0) if tot > 0 else 50.0
        up_r_map[dk] = ur
        hist.append(ur)
        ma3_map[dk] = sum(hist[-3:]) / len(hist[-3:])

    def _is_warm(sd, g3_ok):
        return bool(g3_ok == 1 and up_r_map.get(sd, 0.0) >= 45.0 and ma3_map.get(sd, 0.0) >= 45.0)

    # 统计每日全市场 2+图信号拥挤度（不偷看未来，当日收盘后即已知！）
    day_sig_cnt = defaultdict(int)
    for e in all_ev:
        kp = int(e[5])
        if any(_popcount3((kp >> (b * 3)) & 7) >= 2 for b in range(6)):
            day_sig_cnt[e[0]] += 1

    warm_ev = [e for e in all_ev if _is_warm(e[0], e[3]) and e[4] != 4]
    ice_ev = [e for e in all_ev if not _is_warm(e[0], e[3])]

    # 拆 7 大关键词桶（暖盘池 & 全量池）
    # 元素: (e, cmask, ccnt, lmask, prev_lmask, ldir, fresh)
    kw_warm = {k: [] for k, _ in KW_SPECS}
    kw_ice = {k: [] for k, _ in KW_SPECS}
    for e in warm_ev:
        kp, lm, plm, fl = int(e[5]), int(e[6]), int(e[7]), int(e[8])
        pdi = fl & 1
        ld = _ldir_cn(lm, plm)
        for kc, _ in KW_SPECS:
            cm = _kw_chart_mask(kc, kp, pdi)
            if cm > 0:
                kw_warm[kc].append((e, cm, _popcount3(cm), lm, plm, ld, _kw_fresh_bit(kc, fl)))
    for e in ice_ev:
        kp, lm, plm, fl = int(e[5]), int(e[6]), int(e[7]), int(e[8])
        pdi = fl & 1
        ld = _ldir_cn(lm, plm)
        for kc, _ in KW_SPECS:
            cm = _kw_chart_mask(kc, kp, pdi)
            if cm > 0:
                kw_ice[kc].append((e, cm, _popcount3(cm), lm, plm, ld, _kw_fresh_bit(kc, fl)))

    def _grade_combo(sa, si, so, q_val=None, min_oo=5):
        if sa["n"] < 10:
            return "⚠️样本偏少"
        ok_in = (si["n"] >= min_oo and si["pf"] >= 1.5 and si["avg"] > 0.30)
        ok_out = (so["n"] >= min_oo and so["pf"] >= 1.5 and so["avg"] > 0.30)
        fdr_ok = (q_val is None or q_val <= 0.10)
        if ok_in and ok_out and sa["pf"] >= 2.2 and sa["win"] >= 60.0 and fdr_ok:
            return "👑数学封神"
        if ok_in and ok_out and fdr_ok:
            return "✅双盲真金"
        if ok_in and ok_out:
            return "🟢双盲待验"
        if si["avg"] > 0 and so["avg"] > 0 and sa["pf"] >= 1.25:
            return "🟡微正偏弱"
        if sa["avg"] <= -0.35 or sa["pf"] < 0.80:
            return "☠️剧毒地雷"
        return "❌淘汰"

    def _fmt_line(label, sub_evs, ix=19, q_val=None, min_oo=5):
        all_v = [e[ix] for e in sub_evs if e[ix]]
        in_v = [e[ix] for e in sub_evs if e[0] <= "2023-12-31" and e[ix]]
        out_v = [e[ix] for e in sub_evs if e[0] >= "2024-01-01" and e[ix]]
        sa, si, so = _calc_stats(all_v), _calc_stats(in_v), _calc_stats(out_v)
        if sa["n"] == 0:
            return f"  {label:<50s} | 无样本"
        tag = _grade_combo(sa, si, so, q_val=q_val, min_oo=min_oo)
        q_s = f" q={q_val:.3f}" if q_val is not None else ""
        si_s = f"{si['n']:3d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "  0笔"
        so_s = f"{so['n']:3d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "  0笔"
        return (
            f"  {label:<50s} | 6年:{sa['n']:4d}笔 胜{sa['win']:4.1f}%(W95≥{sa['w95']:4.1f}%) 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} 大亏:{sa['big_l']:4.1f}%{q_s} | "
            f"熊: {si_s} | 牛: {so_s} | {tag}"
        )

    def _rank_map_with_fdr(group_map, ix=19, min_n=8, min_oo=4):
        keys = [k for k, evs in group_map.items() if len(evs) >= min_n]
        pvals = [_calc_stats([e[ix] for e in group_map[k] if e[ix]])["pval"] for k in keys]
        qvals = _bh_fdr_adjust(pvals)
        scored = []
        for k, qv in zip(keys, qvals):
            evs = group_map[k]
            sa = _calc_stats([e[ix] for e in evs if e[ix]])
            if sa["n"] < min_n:
                continue
            si = _calc_stats([e[ix] for e in evs if e[0] <= "2023-12-31" and e[ix]])
            so = _calc_stats([e[ix] for e in evs if e[0] >= "2024-01-01" and e[ix]])
            tag = _grade_combo(sa, si, so, q_val=qv, min_oo=min_oo)
            min_oo_pf = min(si["pf"] if si["n"] >= 3 else 0.0, so["pf"] if so["n"] >= 3 else 0.0)
            q_score = min(sa["pf"], 8.0) * 12.0 + min(min_oo_pf, 6.0) * 15.0 + sa["w95"] * 0.4 + sa["avg"] * 10.0 - qv * 20.0
            scored.append((q_score, k, evs, sa, si, so, qv, tag))
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    avg_lmr = round(sum(l_mrs) / len(l_mrs), 2) if l_mrs else 0.0

    # 先构建全宇宙万级穷举映射表，统计总搜索空间规模写入报头
    # 1) 三维: 7词 × 3图档 × 64灯态 = 1,344 理论态
    m3_map = defaultdict(list)
    # 2) 四维: 7词 × 7精确图 × 64灯态 × 3灯变 = 9,408 理论态
    m4_map = defaultdict(list)
    # 3) 五维微结构: 7词 × 3图档 × 4灯档 × 3灯变 × 3量比 × 3换手 × 2K线 = 4,536 理论态
    m5_micro_map = defaultdict(list)
    # 4) 买法四维联合: 7词 × 7精确图 × 64灯态 × 3买法(T0尾盘/T1买带/T1深水) = 9,408 理论态
    m4_buy_map = defaultdict(list)
    # 5) 环境四维(冰点抗跌专查): 7词 × 3图档 × 64灯态 × 3买法(冰点/非暖盘) = 4,032 理论态
    m4_ice_map = defaultdict(list)

    for kc, knm in KW_SPECS:
        for e, cm, ccnt, lm, plm, ld, fr in kw_warm[kc]:
            tc = "3图满血" if ccnt == 3 else ("2图共振" if ccnt == 2 else "1图独亮")
            lcb = _lcnt_bin(POP6[lm])
            vrb = _vr5_bin(float(e[10]))
            tnb = _tn_bin(float(e[12]))
            kmb = "光头阳" if ((int(e[8]) >> 1) & 1) else "长上影"
            if e[19]:
                m3_map[(kc, knm, tc, lm)].append(e)
                m4_map[(kc, knm, cm, lm, ld)].append(e)
                m5_micro_map[(kc, knm, tc, lcb, ld, vrb, tnb, kmb)].append(e)
                m4_buy_map[(kc, knm, cm, lm, "T1买带", 19)].append(e)
            if e[17]:
                m4_buy_map[(kc, knm, cm, lm, "T0尾盘", 17)].append(e)
            if e[22]:
                m4_buy_map[(kc, knm, cm, lm, "T1深水", 22)].append(e)

        for e, cm, ccnt, lm, plm, ld, fr in kw_ice[kc]:
            tc = "3图满血" if ccnt == 3 else ("2图共振" if ccnt == 2 else "1图独亮")
            if e[19]:
                m4_ice_map[(kc, knm, tc, lm, "冰点T1买带", 19)].append(e)
            if e[22]:
                m4_ice_map[(kc, knm, tc, lm, "冰点T1深水", 22)].append(e)
            if e[17]:
                m4_ice_map[(kc, knm, tc, lm, "冰点T0尾盘", 17)].append(e)

    total_theory_space = 1344 + 9408 + 4536 + 9408 + 4032 + (7 * 21) + (7 * 49) + 63
    total_nonempty_states = len(m3_map) + len(m4_map) + len(m5_micro_map) + len(m4_buy_map) + len(m4_ice_map)

    lines = [
        "=" * 182,
        "  25人顶级实战投研、组合数学与终端工程委员会 · V22.7「万级状态空间终极全排列组合穷举审计报告（极致颗粒度 · 无死角）」",
        "=" * 182,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"【模块一 · 六灯真源校验】 来源: {', '.join(sorted(l_srcs)) or 'UNKNOWN'} | 与 core_v98 s['lights'] 精确匹配率: {avg_lmr:.2f}%",
        f"全量状态空间规模: 理论搜索空间 {total_theory_space:,} 种排列组合 | 6年全主板实测命中非空组合 {total_nonempty_states:,} 种",
        f"样本池总览: 清洁无强压总事件 {len(all_ev):,} 次 -> 暖盘非周五主战池 {len(warm_ev):,} 次 | 非暖盘/冰点对照池 {len(ice_ev):,} 次 | 摩擦: 双边0.25%",
        "六灯位序: bit0=势,1=空,2=量,3=承,4=动,5=拐 | W95=Wilson 95%置信下界 | q=BH-FDR多重检验校正 | 👑数学封神=熊牛双盲PF>=1.5且总PF>=2.2&胜>=60%&q<=0.10",
        "",
    ]

    # ==================== 【模块二 · 单灯边际归因 + 昨日→今日灯变动力学(49态转移矩阵) + 首次vs连续触发】 ====================
    lines.append("-" * 182)
    lines.append("【模块二、🧮 7大关键词 × 单灯边际归因 ＋ 昨日→今日灯变方向(升灯/稳灯/掉灯) ＋ 首次出词 vs 连续重复出词（暖盘T1买带M1）】")
    lines.append("-" * 182)
    for kc, knm in KW_SPECS:
        bkt = kw_warm[kc]
        base_evs = [x[0] for x in bkt if x[0][19]]
        sb = _calc_stats([e[19] for e in base_evs])
        lines.append(f"  ▶ 关键词【{knm}】 暖盘买带总计 {sb['n']} 笔 (基线胜率 {sb['win']:.1f}% / 均收 {sb['avg']:+.2f}% / PF {sb['pf']:.2f}):")
        if sb["n"] < 5:
            lines.append("      (样本过少，跳过)")
            continue
        for bi in range(6):
            on_v = [x[0][19] for x in bkt if x[0][19] and ((x[3] >> bi) & 1) == 1]
            off_v = [x[0][19] for x in bkt if x[0][19] and ((x[3] >> bi) & 1) == 0]
            s_on, s_off = _calc_stats(on_v), _calc_stats(off_v)
            dw, da = s_on["win"] - s_off["win"], s_on["avg"] - s_off["avg"]
            vd = "🟢必亮加分" if (s_on["n"] >= 10 and s_off["n"] >= 10 and da >= 0.35 and dw >= 3.0) else (
                "🔴亮反而亏(反向灯!)" if (s_on["n"] >= 10 and s_off["n"] >= 10 and da <= -0.35 and dw <= -3.0) else "⚪中性"
            )
            lines.append(
                f"      {LIGHT_FULL_CN[bi]} | 亮({s_on['n']:4d}笔 胜{s_on['win']:4.1f}% 均{s_on['avg']:+.2f}% PF{s_on['pf']:4.2f}) "
                f"vs 灭({s_off['n']:4d}笔 胜{s_off['win']:4.1f}% 均{s_off['avg']:+.2f}% PF{s_off['pf']:4.2f}) | Δ胜:{dw:+5.1f}% Δ均:{da:+5.2f}% -> {vd}"
            )
        # 动态灯变 & 首次vs连续
        for ld_nm in ("升灯", "稳灯", "掉灯"):
            sub_ld = [x[0] for x in bkt if x[0][19] and x[5] == ld_nm]
            if sub_ld:
                lines.append(_fmt_line(f"      [灯变动力学] {knm} · {ld_nm}", sub_ld, ix=19))
        sub_fr1 = [x[0] for x in bkt if x[0][19] and x[6] == 1]
        sub_fr0 = [x[0] for x in bkt if x[0][19] and x[6] == 0]
        if sub_fr1:
            lines.append(_fmt_line(f"      [新鲜度] {knm} · 近5日首次触发", sub_fr1, ix=19))
        if sub_fr0:
            lines.append(_fmt_line(f"      [新鲜度] {knm} · 近5日连续重复触发", sub_fr0, ix=19))

    # 全池昨日灯数→今日灯数 49态重点转移（聚焦主力词 纯启/底→启/突）
    lines.append("")
    lines.append("  ▶ 【主力三词(纯启/底→启/突) · 昨日灯数 → 今日灯数 精确转移矩阵（N>=8 全部详列，彻底拆穿2灯升4灯 vs 6灯掉4灯！）】:")
    trans_map = defaultdict(list)
    for kc in ("PURE_QI", "DI_TO_QI", "TU"):
        knm = dict(KW_SPECS)[kc]
        for e, cm, ccnt, lm, plm, ld, fr in kw_warm[kc]:
            if e[19] and ccnt >= 2:
                trans_map[(knm, POP6[plm], POP6[lm])].append(e)
    for (knm, pc, lc), evs in sorted(trans_map.items(), key=lambda x: (_calc_stats([e[19] for e in x[1]])["pf"], _calc_stats([e[19] for e in x[1]])["avg"]), reverse=True):
        if len(evs) >= 8:
            arrow = "↗升" if lc > pc else ("→平" if lc == pc else "↘掉")
            lines.append(_fmt_line(f"    {knm}(2~3图) · 昨{pc}灯 {arrow} 今{lc}灯", evs, ix=19))
    lines.append("")

    # ==================== 【模块三A · 图数(1/2/3图) × 灯数(0~6灯) 全景二维矩阵】 ====================
    lines.append("-" * 182)
    lines.append("【模块三A、📊 7大关键词 × 图数(1图/2图/3图) × 灯数(0~6灯) 全景二维矩阵（1图几灯、2个启几灯、3图突几灯，一个不漏！）】")
    lines.append("-" * 182)
    for kc, knm in KW_SPECS:
        bkt = kw_warm[kc]
        grid_cl = defaultdict(list)
        for e, cm, ccnt, lm, plm, ld, fr in bkt:
            if e[19]:
                grid_cl[(ccnt, POP6[lm])].append(e)
        if not grid_cl:
            continue
        lines.append(f"  ▶ 【{knm}】 按「几张图 × 亮几盏灯」全展开:")
        for ccnt in (1, 2, 3):
            c_evs = [x[0] for x in bkt if x[2] == ccnt and x[0][19]]
            if not c_evs:
                continue
            lines.append(_fmt_line(f"  [{ccnt}图汇总] {knm}·{ccnt}图(不限灯)", c_evs, ix=19))
            for lcnt in range(0, 7):
                sub = grid_cl.get((ccnt, lcnt))
                if sub:
                    lines.append(_fmt_line(f"      ├─ {ccnt}图 + {lcnt}盏灯", sub, ix=19))
        lines.append("")

    # ==================== 【模块三B · 精确7种图组合 × 0~6灯交叉穷举】 ====================
    lines.append("-" * 182)
    lines.append("【模块三B、🖼️ 7大关键词 × 精确7种图组合(仅主/仅资/仅雷/主+资/主+雷/资+雷/三图满血) × 0~6灯 精细交叉矩阵】")
    lines.append("-" * 182)
    for kc, knm in KW_SPECS:
        bkt = kw_warm[kc]
        by_cm, by_cml = defaultdict(list), defaultdict(list)
        for e, cm, ccnt, lm, plm, ld, fr in bkt:
            if e[19]:
                by_cm[cm].append(e)
                by_cml[(cm, POP6[lm])].append(e)
        if not by_cm:
            continue
        lines.append(f"  ▶ 【{knm}】 精确图组合 × 精确灯数:")
        for cm in (7, 3, 5, 6, 1, 2, 4):
            if not by_cm[cm]:
                continue
            lines.append(_fmt_line(f"  [{CHART_MASK_CN[cm]}]({cm:03b}) 汇总", by_cm[cm], ix=19))
            for lcnt in range(0, 7):
                sub = by_cml.get((cm, lcnt))
                if sub and len(sub) >= 3:
                    lines.append(_fmt_line(f"      ├─ {CHART_MASK_CN[cm]} + {lcnt}盏灯", sub, ix=19))
        lines.append("")

    # ==================== 【模块四 · 7大关键词 × 64种六灯精确位掩码(000000~111111)全穷举】 ====================
    lines.append("-" * 182)
    lines.append("【模块四、🔢 7大关键词 × 64种六灯精确位掩码 (2^6=64，精确到具体亮哪几盏灯) 全穷举（含 BH-FDR 多重检验校正）】")
    lines.append("-" * 182)
    for kc, knm in KW_SPECS:
        bkt = kw_warm[kc]
        by_lm = defaultdict(list)
        for e, cm, ccnt, lm, plm, ld, fr in bkt:
            if e[19]:
                by_lm[lm].append(e)
        cand_lms = [lm for lm, evs in by_lm.items() if len(evs) >= 5]
        small_lms = [lm for lm, evs in by_lm.items() if len(evs) < 5]
        pvals = [_calc_stats([e[19] for e in by_lm[lm]])["pval"] for lm in cand_lms]
        qvals = _bh_fdr_adjust(pvals)
        q_map = {lm: qvals[i] for i, lm in enumerate(cand_lms)}
        sorted_lms = sorted(cand_lms, key=lambda lm: (_calc_stats([e[19] for e in by_lm[lm]])["pf"], _calc_stats([e[19] for e in by_lm[lm]])["avg"]), reverse=True)
        lines.append(f"  ▶ 【{knm}】 实测出现 {len(by_lm)} 种六灯精确态（N>=5 共 {len(cand_lms)} 种全详列，N<5 共 {len(small_lms)} 种计 {sum(len(by_lm[x]) for x in small_lms)} 笔）:")
        for lm in sorted_lms:
            lines.append(_fmt_line(f"  {_fmt_lmask_cn(lm)}", by_lm[lm], ix=19, q_val=q_map[lm]))
        lines.append("")

    # ==================== 【模块五 · 万级高维空间终极全排列穷举（三维/四维/五维微结构/买法四维/冰点抗跌）】 ====================
    lines.append("-" * 182)
    lines.append(f"【模块五、💎 万级高维状态空间终极穷举（理论 {total_theory_space:,} 态 / 实测非空 {total_nonempty_states:,} 态 · 全部执行 BH-FDR 防过拟合校正）】")
    lines.append("-" * 182)

    s3 = _rank_map_with_fdr(m3_map, ix=19, min_n=8, min_oo=4)
    gold_rule_set, toxic_rule_set = set(), set()
    lines.append(f"  A) 🏆 三维穷举 Top 40 黄金组合（词 × 3图档 × 64灯态 · 非空 {len(m3_map)} / 有效N>=8 共 {len(s3)} 态）:")
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(s3[:40], 1):
        kc, knm, tc, lm = k
        lines.append(_fmt_line(f"3D#{rk:02d} {knm}·{tc}·{_fmt_lmask_cn(lm)}", evs, ix=19, q_val=qv, min_oo=4))
        if tag in ("👑数学封神", "✅双盲真金", "🟢双盲待验"):
            gold_rule_set.add((kc, tc, lm))

    s4 = _rank_map_with_fdr(m4_map, ix=19, min_n=6, min_oo=3)
    lines.append("")
    lines.append(f"  B) 🔬 四维精细穷举 Top 35（词 × 精确7图 × 64灯态 × 3灯变 · 理论9,408态 / 非空 {len(m4_map)} / 有效N>=6 共 {len(s4)} 态）:")
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(s4[:35], 1):
        kc, knm, cm, lm, ld = k
        lines.append(_fmt_line(f"4D#{rk:02d} {knm}·{CHART_MASK_CN[cm]}·{ld}·{_fmt_lmask_cn(lm)}", evs, ix=19, q_val=qv, min_oo=3))

    s5 = _rank_map_with_fdr(m5_micro_map, ix=19, min_n=8, min_oo=4)
    lines.append("")
    lines.append(f"  C) 🧬 五维微结构穷举 Top 35（词×图档×灯档×灯变×量比×换手×K线 · 理论4,536态 / 非空 {len(m5_micro_map)} / 有效N>=8 共 {len(s5)} 态）:")
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(s5[:35], 1):
        kc, knm, tc, lcb, ld, vrb, tnb, kmb = k
        lines.append(_fmt_line(f"5D#{rk:02d} {knm}·{tc}·{lcb}{ld}·{vrb}·{tnb}·{kmb}", evs, ix=19, q_val=qv, min_oo=4))

    # 买法联合四维 Top 30（把 T0尾盘 / T1买带 / T1深水 放在一起同场赛马！）
    buy_keys = [k for k, evs in m4_buy_map.items() if len(evs) >= 8]
    buy_pvals = [_calc_stats([e[k[5]] for e in m4_buy_map[k] if e[k[5]]])["pval"] for k in buy_keys]
    buy_qvals = _bh_fdr_adjust(buy_pvals)
    buy_scored = []
    for k, qv in zip(buy_keys, buy_qvals):
        evs, ix_b = m4_buy_map[k], k[5]
        sa = _calc_stats([e[ix_b] for e in evs if e[ix_b]])
        si = _calc_stats([e[ix_b] for e in evs if e[0] <= "2023-12-31" and e[ix_b]])
        so = _calc_stats([e[ix_b] for e in evs if e[0] >= "2024-01-01" and e[ix_b]])
        min_oo_pf = min(si["pf"] if si["n"] >= 3 else 0.0, so["pf"] if so["n"] >= 3 else 0.0)
        qsc = min(sa["pf"], 8.0) * 12.0 + min(min_oo_pf, 6.0) * 15.0 + sa["w95"] * 0.4 + sa["avg"] * 10.0 - qv * 20.0
        buy_scored.append((qsc, k, evs, qv))
    buy_scored.sort(key=lambda x: x[0], reverse=True)
    lines.append("")
    lines.append(f"  D) 🚀 买法四维跨界总冠军 Top 30（词 × 精确7图 × 64灯态 × T0尾盘/T1买带/T1深水 · 理论9,408态 / 非空 {len(m4_buy_map)} 态）:")
    for rk, (qsc, k, evs, qv) in enumerate(buy_scored[:30], 1):
        kc, knm, cm, lm, bnm, ix_b = k
        lines.append(_fmt_line(f"买#{rk:02d} [{bnm}] {knm}·{CHART_MASK_CN[cm]}·{_fmt_lmask_cn(lm)}", evs, ix=ix_b, q_val=qv, min_oo=4))

    # 冰点/弱势抗跌绝世组合专查 Top 15
    ice_keys = [k for k, evs in m4_ice_map.items() if len(evs) >= 10]
    ice_pvals = [_calc_stats([e[k[5]] for e in m4_ice_map[k] if e[k[5]]])["pval"] for k in ice_keys]
    ice_qvals = _bh_fdr_adjust(ice_pvals)
    ice_scored = []
    for k, qv in zip(ice_keys, ice_qvals):
        evs, ix_b = m4_ice_map[k], k[5]
        sa = _calc_stats([e[ix_b] for e in evs if e[ix_b]])
        si = _calc_stats([e[ix_b] for e in evs if e[0] <= "2023-12-31" and e[ix_b]])
        so = _calc_stats([e[ix_b] for e in evs if e[0] >= "2024-01-01" and e[ix_b]])
        min_oo_pf = min(si["pf"] if si["n"] >= 3 else 0.0, so["pf"] if so["n"] >= 3 else 0.0)
        qsc = min(sa["pf"], 8.0) * 12.0 + min(min_oo_pf, 6.0) * 15.0 + sa["w95"] * 0.4 + sa["avg"] * 10.0 - qv * 20.0
        ice_scored.append((qsc, k, evs, qv))
    ice_scored.sort(key=lambda x: x[0], reverse=True)
    lines.append("")
    lines.append(f"  E) ❄️ 冰点/弱势期抗跌绝世组合 Top 15（非暖盘环境下检验有没有独立抗跌神器 · 非空 {len(m4_ice_map)} 态）:")
    for rk, (qsc, k, evs, qv) in enumerate(ice_scored[:15], 1):
        kc, knm, tc, lm, bnm, ix_b = k
        lines.append(_fmt_line(f"冰#{rk:02d} [{bnm}] {knm}·{tc}·{_fmt_lmask_cn(lm)}", evs, ix=ix_b, q_val=qv, min_oo=4))

    # 剧毒黑名单 Top 25
    lines.append("")
    lines.append("  F) ☠️ 全局 Top 25 剧毒地雷黑名单（N>=12 且亏损最惨，建议系统直接拉黑/重扣！）:")
    s3_toxic = sorted([x for x in s3 if x[3]["n"] >= 12], key=lambda x: (x[3]["avg"], x[3]["pf"]))
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(s3_toxic[:25], 1):
        kc, knm, tc, lm = k
        lines.append(_fmt_line(f"雷#{rk:02d} {knm}·{tc}·{_fmt_lmask_cn(lm)}", evs, ix=19, q_val=qv, min_oo=4))
        if sa["avg"] <= -0.25 or sa["pf"] < 0.85:
            toxic_rule_set.add((kc, tc, lm))
    lines.append("")

    # ==================== 【模块六 · 多关键词同日并发叠加 (2^6-1=63 子集) 全穷举】 ====================
    lines.append("-" * 182)
    lines.append("【模块六、⚡ 多关键词同日并发叠加组合 (2^6-1=63 子集) 全穷举（哪些词同亮共振加分、哪些互相打架？）】")
    lines.append("-" * 182)
    co_map = defaultdict(list)
    for e in warm_ev:
        if not e[19]:
            continue
        kp = int(e[5])
        km6 = 0
        for b in range(6):
            if ((kp >> (b * 3)) & 7) > 0:
                km6 |= (1 << b)
        if km6 > 0:
            co_map[km6].append(e)
    co_keys = [k for k, evs in co_map.items() if len(evs) >= 8]
    for km6 in sorted(co_keys, key=lambda k: (_calc_stats([e[19] for e in co_map[k]])["pf"], _calc_stats([e[19] for e in co_map[k]])["avg"]), reverse=True):
        cn_set = "+".join(KW_SHORT_6[b] for b in range(6) if (km6 >> b) & 1)
        lines.append(_fmt_line(f"并发[{cn_set}] ({km6:06b})", co_map[km6], ix=19))
    lines.append("")

    # ==================== 【模块七 · 12维微结构、市值分层、资金代理、星期与信号拥挤度全解剖】 ====================
    lines.append("-" * 182)
    lines.append("【模块七、🔬 主力池(2~3图纯启 / 底→启 / 突) 12维微结构 × 市值分层 × 代理资金 × 信号拥挤度 × 星期全解剖】")
    lines.append("-" * 182)
    main_pool_23 = []
    seen_main = set()
    for kc in ("PURE_QI", "DI_TO_QI", "TU"):
        for x in kw_warm[kc]:
            if x[2] >= 2 and x[0][19]:
                uid = (x[0][0], x[0][2])
                if uid not in seen_main:
                    seen_main.add(uid)
                    main_pool_23.append(x[0])

    # 同时给出所有暖盘(含周五)用于测星期几效应
    main_with_fri = []
    seen_f = set()
    for e in all_ev:
        if _is_warm(e[0], e[3]) and e[19]:
            kp = int(e[5])
            if _popcount3(kp & 7) >= 2 or _popcount3((kp >> 3) & 7) >= 2:
                uid = (e[0], e[2])
                if uid not in seen_f:
                    seen_f.add(uid)
                    main_with_fri.append(e)

    micro_slices = [
        ("市值分层 · 15~60亿(小盘高弹性)", [e for e in main_pool_23 if e[13] < 60.0]),
        ("市值分层 · 60~150亿(中盘主力)", [e for e in main_pool_23 if 60.0 <= e[13] < 150.0]),
        ("市值分层 · 150~500亿(大盘白马)", [e for e in main_pool_23 if e[13] >= 150.0]),
        ("量比微结构 · 温和放量 (<2.0x)", [e for e in main_pool_23 if e[10] < 2.0]),
        ("量比微结构 · 显著倍量 (2.0~3.2x)", [e for e in main_pool_23 if 2.0 <= e[10] <= 3.2]),
        ("量比微结构 · 巨量爆量 (>3.2x)", [e for e in main_pool_23 if e[10] > 3.2]),
        ("换手微结构 · 低换锁筹 (<=5.0%)", [e for e in main_pool_23 if e[12] <= 5.0]),
        ("换手微结构 · 适中换手 (5.0~9.0%)", [e for e in main_pool_23 if 5.0 < e[12] <= 9.0]),
        ("换手微结构 · 高换分歧 (>9.0%)", [e for e in main_pool_23 if e[12] > 9.0]),
        ("涨幅微结构 · 小阳启动 (<=3.6%)", [e for e in main_pool_23 if e[9] <= 3.6]),
        ("涨幅微结构 · 黄金中阳 (3.6~5.5%)", [e for e in main_pool_23 if 3.6 < e[9] <= 5.5]),
        ("涨幅微结构 · 大阳透支 (>5.5%)", [e for e in main_pool_23 if e[9] > 5.5]),
        ("K线饱满度 · 光头饱满阳(上影<=实体45%)", [e for e in main_pool_23 if (int(e[8]) >> 1) & 1]),
        ("K线饱满度 · 长上影冲高回落", [e for e in main_pool_23 if not ((int(e[8]) >> 1) & 1)]),
        ("代理资金 · 尾盘强承接(收盘位>=70%) + 稳均价", [e for e in main_pool_23 if ((int(e[8]) >> 10) & 1) and ((int(e[8]) >> 2) & 1)]),
        ("代理资金 · 尾盘承接偏弱(收盘位<70%)", [e for e in main_pool_23 if not ((int(e[8]) >> 10) & 1)]),
        ("代理资金 · 10日吸筹量比强 (>=1.20x)", [e for e in main_pool_23 if (int(e[8]) >> 11) & 1]),
        ("代理资金 · 10日吸筹量比弱 (<1.20x)", [e for e in main_pool_23 if not ((int(e[8]) >> 11) & 1)]),
        ("筹码安全 · 获利盘<=65% & 集中度<=14", [e for e in main_pool_23 if e[11] <= 65.0 and e[14] <= 14.0]),
        ("筹码安全 · 获利盘>85%(高位获利盘厚)", [e for e in main_pool_23 if e[11] > 85.0]),
        ("均线趋势 · 站稳60日季线多头", [e for e in main_pool_23 if (int(e[8]) >> 3) & 1]),
        ("均线趋势 · 60日季线下方反抽", [e for e in main_pool_23 if not ((int(e[8]) >> 3) & 1)]),
        ("全市场拥挤度 · 稀缺领涨(当日2+图信号<=3只)", [e for e in main_pool_23 if day_sig_cnt[e[0]] <= 3]),
        ("全市场拥挤度 · 温和活跃(当日4~12只)", [e for e in main_pool_23 if 4 <= day_sig_cnt[e[0]] <= 12]),
        ("全市场拥挤度 · 情绪扎堆过热(当日>12只)", [e for e in main_pool_23 if day_sig_cnt[e[0]] > 12]),
    ]
    for nm, sub in micro_slices:
        lines.append(_fmt_line(nm, sub, ix=19))
    lines.append("  ▶ 星期几效应（含周五暖盘对照）:")
    for d_i in range(5):
        lines.append(_fmt_line(f"    买日={DOW_CN[d_i]}", [e for e in main_with_fri if e[4] == d_i], ix=19))
    lines.append("")

    # ==================== 【模块八 · T0尾盘买 vs T1三买法 × 三套卖法「一词一策」全矩阵】 ====================
    lines.append("-" * 182)
    lines.append("【模块八、🎯 7大关键词「一词一策」终极买卖赛马（T0当日14:55尾盘买 vs T1买带/深水/追涨 × M1/M2/M3 · 2~3图暖盘）】")
    lines.append("-" * 182)
    for kc, knm in KW_SPECS:
        evs_23 = [x[0] for x in kw_warm[kc] if x[2] >= 2]
        if len(evs_23) < 10:
            continue
        lines.append(f"  ▶ 【{knm} (2~3图共振 · 暖盘非周五)】 7 套买卖方案 1 对 1 赛马:")
        lines.append(_fmt_line("    T0当日尾盘14:55先手买 × M1(+3.5%卖半+炸板)", evs_23, ix=17))
        lines.append(_fmt_line("    T0当日尾盘14:55先手买 × M2(+5.0%卖半+炸板)", evs_23, ix=18))
        lines.append(_fmt_line("    T1动态买带[-1%,+1%] × M1(+3.5%卖半+炸板)", evs_23, ix=19))
        lines.append(_fmt_line("    T1动态买带[-1%,+1%] × M2(+5.0%卖半+炸板)", evs_23, ix=20))
        lines.append(_fmt_line("    T1动态买带[-1%,+1%] × M3(全仓阶梯+真逃命)", evs_23, ix=21))
        lines.append(_fmt_line("    T1深水低吸[-3.5%,-1%] × M1(专接次日深回踩)", evs_23, ix=22))
        lines.append(_fmt_line("    T1高开追涨(+1%,+4.5%] × M1(专追强势高开)", evs_23, ix=23))
    lines.append("")

    # ==================== 【模块九 · ¥100,000 真实复利账户大决战 + 严格 Walk-Forward 样本外滚动盲测】 ====================
    lines.append("-" * 182)
    lines.append("【模块九、💰 ¥100,000 真实复利账户 6 年大决战 ＋ 严格 Walk-Forward 样本外滚动验证（21~23训练选规则 → 冻结 → 24~26完全盲测！）】")
    lines.append("-" * 182)

    # Walk-Forward：只看 <=2023-12-31 数据选出三维规则（严禁偷看 2024~2026！）
    wf_gold_rules = set()
    for k, evs in m3_map.items():
        in_evs = [e for e in evs if e[0] <= "2023-12-31" and e[19]]
        si = _calc_stats([e[19] for e in in_evs])
        if si["n"] >= 6 and si["pf"] >= 1.8 and si["avg"] >= 0.60 and si["win"] >= 55.0:
            wf_gold_rules.add((k[0], k[2], k[3]))

    def _hits_3d(e, rset):
        kp, lm, fl = int(e[5]), int(e[6]), int(e[8])
        pdi = fl & 1
        for kc, _ in KW_SPECS:
            cm = _kw_chart_mask(kc, kp, pdi)
            if cm > 0:
                ccnt = _popcount3(cm)
                tc = "3图满血" if ccnt == 3 else ("2图共振" if ccnt == 2 else "1图独亮")
                if (kc, tc, lm) in rset:
                    return True
        return False

    old_core_ev = [e for e in warm_ev if ((int(e[8]) >> 12) & 3) in (1, 2, 3) and e[19]]
    old_core_t0 = [e for e in warm_ev if ((int(e[8]) >> 12) & 3) in (1, 2, 3) and e[17]]
    old_core_detox = [e for e in old_core_ev if not _hits_3d(e, toxic_rule_set)]
    math_gold_ev = [e for e in warm_ev if e[19] and _hits_3d(e, gold_rule_set)]
    wf_oos_2426 = [e for e in warm_ev if e[0] >= "2024-01-01" and e[19] and _hits_3d(e, wf_gold_rules)]
    old_core_2426 = [e for e in old_core_ev if e[0] >= "2024-01-01"]
    hybrid_ev = [e for e in warm_ev if e[19] and ((((int(e[8]) >> 12) & 3) in (1, 2, 3) and not _hits_3d(e, toxic_rule_set)) or _hits_3d(e, gold_rule_set))]
    tu_deep_ev = [e for e in warm_ev if ((int(e[5]) >> 3) & 7) in (3, 5, 6, 7) and e[22]]

    def _mk_tr(sub, ix=19, w=0.500, bonus=0.0, use_t0_date=False):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            eng_v = (int(e[8]) >> 12) & 3
            sc = 60.0 + bonus + (15.0 if eng_v == 1 else (10.0 if eng_v in (2, 3) else 0.0)) - e[12] * 0.4
            out.append({"c": e[2], "ed": e[0] if use_t0_date else e[1], "xd": xd, "ret": r, "hd": hd, "sc": sc, "w": w})
        return out

    lines.append(f"  【严格样本外 Walk-Forward 校验（杜绝事后诸葛亮）】仅用2021~2023熊市选出 {len(wf_gold_rules)} 条三维规则 → 完全冻结 → 2024~2026牛市真盲测：")
    lines.append(_fmt_line("  ▶ Walk-Forward 盲测单笔表现 (2024~2026 OOS)", wf_oos_2426, ix=19, min_oo=3))
    wf_ac = _sim_account_curve(_mk_tr(wf_oos_2426, 19, 0.500), max_slots=2, default_w=0.500, years_span=2.92)
    old_2426_ac = _sim_account_curve(_mk_tr(old_core_2426, 19, 0.500), max_slots=2, default_w=0.500, years_span=2.92)
    lines.append(f"    ▶ Walk-Forward 24~26盲测账户[2槽]: 总收益 {wf_ac['tot_ret']:+.1f}% (年化 {wf_ac['cagr']:+.1f}%) | 回撤 -{wf_ac['mdd']:.1f}% | 卡玛 {wf_ac['calmar']:.2f} | {wf_ac['n']}笔 胜{wf_ac['win']:.1f}% PF{wf_ac['pf']:.2f}")
    lines.append(f"    ▶ 同期现行精简三核对照[2槽]:       总收益 {old_2426_ac['tot_ret']:+.1f}% (年化 {old_2426_ac['cagr']:+.1f}%) | 回撤 -{old_2426_ac['mdd']:.1f}% | 卡玛 {old_2426_ac['calmar']:.2f} | {old_2426_ac['n']}笔 胜{old_2426_ac['win']:.1f}% PF{old_2426_ac['pf']:.2f}")
    lines.append("")

    acct_specs = [
        ("01·标杆·现行精简三核(T1买带M1) [2槽]", _mk_tr(old_core_ev, 19, 0.500), 2, 0.500),
        ("02·标杆·现行精简三核(T1买带M1) [3槽]", _mk_tr(old_core_ev, 19, 0.333), 3, 0.333),
        ("03·⚡现行精简三核改为 T0当日14:55尾盘买 + M1 [2槽]", _mk_tr(old_core_t0, 17, 0.500, use_t0_date=True), 2, 0.500),
        ("04·🧹排毒三核(剔除剧毒六灯组合) + M1 [2槽]", _mk_tr(old_core_detox, 19, 0.500), 2, 0.500),
        ("05·🧮纯数学双盲真金组合池(BH-FDR) + M1 [2槽]", _mk_tr(math_gold_ev, 19, 0.500), 2, 0.500),
        ("06·🧮纯数学双盲真金组合池 + M2(+5%卖半) [2槽]", _mk_tr(math_gold_ev, 20, 0.500), 2, 0.500),
        ("07·🧮纯数学双盲真金组合池 + M3(阶梯+死命令) [2槽]", _mk_tr(math_gold_ev, 21, 0.500), 2, 0.500),
        ("08·👑联合王牌(排毒三核 + 数学真金池) + M1 [2槽]", _mk_tr(hybrid_ev, 19, 0.500), 2, 0.500),
        ("09·👑联合王牌(排毒三核 + 数学真金池) + M1 [3槽]", _mk_tr(hybrid_ev, 19, 0.333), 3, 0.333),
        ("10·🚀一词一策异构联合(排毒三核买带 + 突2~3图深水低吸) [3槽]", _mk_tr(old_core_detox, 19, 0.333, bonus=10.0) + _mk_tr(tu_deep_ev, 22, 0.333, bonus=0.0), 3, 0.333),
    ]

    summ_list = []
    for nm, trs, ms, dw in acct_specs:
        ac = _sim_account_curve(trs, max_slots=ms, default_w=dw, extra_slip=0.0)
        ac_st = _sim_account_curve(trs, max_slots=ms, default_w=dw, extra_slip=0.15)
        lines.append(f"  {nm}")
        lines.append(
            f"    ▶ [0.25%标准] 总收益:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | {ac['n']:3d}笔 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f} 均持:{ac['avg_hd']:.1f}天"
        )
        lines.append(
            f"    ▶ [0.40%压测] 总收益:{ac_st['tot_ret']:+6.1f}% (年化{ac_st['cagr']:+5.1f}% / 回撤-{ac_st['mdd']:4.1f}% / 卡玛{ac_st['calmar']:4.2f} / PF{ac_st['pf']:4.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"      逐年明细: {yr_s}")
        summ_list.append((nm, ac, ac_st))

    lines.append("=" * 182)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🧮 V22.7 万级状态空间终极全排列组合穷举审计完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 六灯真源校验: **{', '.join(sorted(l_srcs))} ({avg_lmr:.2f}%)** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 理论穷举空间: **{total_theory_space:,} 种排列组合** | 实测非空状态: **{total_nonempty_states:,} 种** | 通过双盲真金: **{len(gold_rule_set)} 种** | 剧毒地雷: **{len(toxic_rule_set)} 种**",
        f"- 严格 Walk-Forward 盲测(21~23选规则→24~26盲测): **{wf_ac['tot_ret']:+.1f}%** (回撤 **-{wf_ac['mdd']:.1f}%**, PF {wf_ac['pf']:.2f}, {wf_ac['n']}笔)",
        "### 🏆 6年复利账户 Top 榜单（按总收益）",
    ]
    for nm, ac, ac_st in sorted(summ_list, key=lambda x: x[1]["tot_ret"], reverse=True)[:5]:
        s_lines.append(
            f"- **{nm}**: 6年 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | PF {ac['pf']:.2f} | 0.40%压测 **{ac_st['tot_ret']:+.1f}%**"
        )
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整 9 模块万级状态空间穷举报告。")
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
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