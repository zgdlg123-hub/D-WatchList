import argparse
import datetime
import glob
import json
import os
import threading
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

# ==============================================================================
# 24人投研与终端工程委员会 · 「关键词【突】6年全主板3000+股专项盈利能力解体审计」
# 严格零未来函数 · 双边扣0.25%摩擦 · 跌停顺延 · 涨停无条件豁免卖出 · 21~23熊市 vs 24~26牛市双盲验证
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


# ==================== 卖出模拟器（支持 5 种不同持股/卖出策略横向对比） ====================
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


def _sim_tu_exit(s, dates, buy_idx: int, entry: float, mode: str, stop_ratio: float = 0.955):
    """
    针对「突」信号专用 5 种退出模式对比（双边扣 0.25% 摩擦 · 跌停顺延 · 涨停无条件豁免）：
      M1_D2_ZHA      : 现行 D2+炸板（+3.5%卖半·余半保本顺5日线·破/落/炸/雷秒清）
      M2_D2_HALF_5   : D2卖半+5%（+5.0%卖半·余半保本顺5日线·防过早卖飞主升）
      M3_TRAIL_KILL  : 全仓阶梯锁利+真逃命死命令（+3.5%保本 / +7%锁4.5% / +12%回撤5%）
      M4_HOLD_3D     : 固定持仓 3 天（硬止损-4.5%，不看中途震荡）
      M5_HOLD_5D     : 固定持仓 5 天（硬止损-4.5%，不看中途震荡）
    返回 [ret_pct, hold_days, exit_date, max_gain_pct]
    """
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s["ma5"]
    vwap_hold = s["vwap_hold"]

    m_po = _get_bool_arr(s, "m_po", n)
    zj_po = _get_bool_arr(s, "zj_po", n)
    r_po = _get_bool_arr(s, "r_po", n)
    m_luo = _get_bool_arr(s, "m_luo", n)
    zj_luo = _get_bool_arr(s, "zj_luo", n)
    r_luo = _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n)
    mine_all = _get_bool_arr(s, "mine_all", n)
    touch_fail = _get_bool_arr(s, "touch_fail", n)

    po_cnt = m_po.astype(int) + zj_po.astype(int) + r_po.astype(int)
    luo_any = m_luo | zj_luo | r_luo
    bad_e2 = (po_cnt >= 1) | luo_any | r_lei | mine_all | touch_fail
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all

    stop_px = round(entry * stop_ratio, 2)
    split_thr = 1.050 if mode == "M2_D2_HALF_5" else 1.035
    split_px = round(entry * split_thr, 2)
    be_px = round(entry * 1.002, 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    peak_px = entry
    sold_half = False
    r_locked = 0.0
    cur_stop = stop_px

    def _blend(r_rem):
        return round(0.5 * r_locked + 0.5 * r_rem, 3) if sold_half else r_rem

    max_steps = 3 if mode == "M4_HOLD_3D" else (5 if mode == "M5_HOLD_5D" else 35)
    for step in range(1, max_steps + 1):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if hk > peak_px:
            peak_px = hk
        max_gain = round((peak_px / entry - 1.0) * 100.0, 2)
        is_zt = _is_zt_bar(H, C, k)

        if _is_one_word_dt(O, H, L, C, k):
            continue

        if ok <= cur_stop:
            return [_blend(_ret(ok)), step, dates[k], max_gain]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            return [_blend(_ret(cur_stop)), step, dates[k], max_gain]

        if mode in ("M4_HOLD_3D", "M5_HOLD_5D"):
            if step == max_steps:
                if is_zt:
                    continue
                sp, sk = _resolve_sellable_close(O, H, L, C, k)
                return [_ret(sp), sk - buy_idx, dates[sk], max_gain]
            continue

        gain_pk = (peak_px / entry - 1.0) * 100.0
        if mode == "M3_TRAIL_KILL":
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
                    return [_blend(_ret(cur_stop)), step, dates[k], max_gain]

        if is_zt:
            continue

        if step == 1 and (not sold_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk], max_gain]

        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        brk5 = (m5 > 0 and ck < m5 * 0.998)
        should_exit = (bool(bad_kill[k]) or (gain_pk < 3.5 and (brk5 or bool(bad_e2[k])))) if mode == "M3_TRAIL_KILL" else (brk5 or bool(bad_e2[k]))
        if should_exit or step == max_steps:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_blend(_ret(sp)), sk - buy_idx, dates[sk], max_gain]

    sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
    return [_blend(_ret(sp)), sk - buy_idx, dates[sk], round((peak_px / entry - 1.0) * 100.0, 2)]


# ==================== 多进程 Worker：全量捕获「突」信号并记录多维上下文特征 ====================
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
    cap = float(q.get("capital") or 1.0)

    df = pd.DataFrame(df_records, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    if df.empty or len(df) < 135:
        return [], {}, 0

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

    # 提取三图「突」原子信号：m_tu(主图突) / zj_tu(资金突) / rs_tu(共振雷达突)
    m_tu = _get_bool_arr(s, "m_tu", n)
    zj_tu = _get_bool_arr(s, "zj_tu", n)
    rs_tu = _get_bool_arr(s, "rs_tu", n)
    m_qi = _get_bool_arr(s, "m_qi", n)
    zj_qi = _get_bool_arr(s, "zj_qi", n)
    rs_di_qi = _get_bool_arr(s, "rs_di_qi", n)
    m_gong = _get_bool_arr(s, "m_gong", n)
    zj_gong = _get_bool_arr(s, "zj_gong", n)
    rs_gong = _get_bool_arr(s, "rs_gong", n)
    m_xi = _get_bool_arr(s, "m_xi", n)
    zj_xi = _get_bool_arr(s, "zj_xi", n)
    bp_arr = _get_bool_arr(s, "big_press", n)

    tu_cnt_arr = m_tu.astype(int) + zj_tu.astype(int) + rs_tu.astype(int)
    qi_cnt_arr = m_qi.astype(int) + zj_qi.astype(int) + rs_di_qi.astype(int)
    gong_cnt_arr = m_gong.astype(int) + zj_gong.astype(int) + rs_gong.astype(int)
    xi_cnt_arr = m_xi.astype(int) + zj_xi.astype(int)

    ma20_a = s["ma20"]
    ma60_a = s["ma60"]
    lights_a = s["lights"]
    winner_a = s["winner"]
    scr_a = s["scr"]
    turn_a = s["turn"]
    vr5_a = s["vr5"]
    pos250_a = s["pos_250"]
    gain60_a = s["gain60"]
    vwap_hold_a = s["vwap_hold"]
    zt_a = s["zt"]
    est_amt_a = s["est_amt"]

    tu_events = []
    # 全量捕获：任意至少1张图出现「突」(tu_cnt >= 1)，不设主观硬砍，全部留给切片器透明统计！
    cand_idx = [int(x) for x in np.where(tu_cnt_arr >= 1)[0] if 65 <= int(x) < n - 3]
    for i in cand_idx:
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        if ci < 2.2:
            continue

        o1, h1, l1, c1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1]), float(C[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            # 次日一字涨停买不到，剔除保证零水分
            continue

        op1 = round((o1 / ci - 1.0) * 100.0, 2)
        lo1 = round((l1 / ci - 1.0) * 100.0, 2)
        hi1 = round((h1 / ci - 1.0) * 100.0, 2)

        # 计算 4 种典型次日买入方式下的真实表现：
        # A) 动态买带 [-1%, +1%]（现行实战口径：开盘在-1~+1%内，有浅绿-0.5%则按-0.5%吸，否则开盘吸）
        ex_band_m1 = ex_band_m2 = ex_band_m3 = ex_band_m4 = ex_band_m5 = None
        if -1.0 <= op1 <= 1.0:
            dip05 = round(ci * 0.995, 2)
            px_band = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
            ex_band_m1 = _sim_tu_exit(s, dates, i + 1, px_band, "M1_D2_ZHA")
            ex_band_m2 = _sim_tu_exit(s, dates, i + 1, px_band, "M2_D2_HALF_5")
            ex_band_m3 = _sim_tu_exit(s, dates, i + 1, px_band, "M3_TRAIL_KILL")
            ex_band_m4 = _sim_tu_exit(s, dates, i + 1, px_band, "M4_HOLD_3D")
            ex_band_m5 = _sim_tu_exit(s, dates, i + 1, px_band, "M5_HOLD_5D")

        # B) 次日开盘直接买（不挑高开低开，除一字板外全部开盘买，反映信号最原始纯度）
        ex_open_m1 = _sim_tu_exit(s, dates, i + 1, o1, "M1_D2_ZHA")

        # C) 次日深水低吸 [-3.0%, -1.0%]（专测“突”后大幅低开/深回踩接飞刀还是捡便宜）
        ex_deep_m1 = None
        if -3.5 <= op1 < -1.0:
            ex_deep_m1 = _sim_tu_exit(s, dates, i + 1, o1, "M1_D2_ZHA")
        elif op1 >= -1.0 and -3.5 <= lo1 <= -1.2:
            dip15 = round(ci * 0.985, 2)
            if l1 <= dip15 + 1e-4 and o1 > dip15:
                ex_deep_m1 = _sim_tu_exit(s, dates, i + 1, dip15, "M1_D2_ZHA")

        # D) 次日高开追突破 (+1.0%, +4.5%]（专测“突”后高开追涨是吃肉还是吃面）
        ex_chase_m1 = None
        if 1.0 < op1 <= 4.5:
            ex_chase_m1 = _sim_tu_exit(s, dates, i + 1, o1, "M1_D2_ZHA")

        if not (ex_band_m1 or ex_open_m1):
            continue

        # 收集当日多维上下文特征
        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        d1_str = dates[i + 1]
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())

        has_fatal = 1 if (is_loss or v98._has_common_fatal_risk(s, i)) else 0
        mv_hist = mv_today * (ci / c_last) if (mv_today > 0 and c_last > 0) else mv_today
        dyn_liq = v98.calc_dynamic_liq_floor(mv_hist if mv_hist > 0 else mv_today)
        est_amt_i = float(est_amt_a[i]) if not np.isnan(est_amt_a[i]) else 0.0
        liq_ok = 1 if (est_amt_i >= dyn_liq and (15.0 <= (mv_hist if mv_hist > 0 else mv_today) <= 500.0)) else 0

        # K线形态特征：实体上影比、是否首次突破（前5日无突）
        oi, hi_i, li_i = float(O[i]), float(H[i]), float(L[i])
        body_i = max(ci - oi, 0.0)
        up_shd_i = max(hi_i - max(oi, ci), 0.0)
        clean_candle = 1 if (ci > oi and up_shd_i <= body_i * 0.45) else 0
        first_tu_5d = 1 if (int(np.max(tu_cnt_arr[max(0, i - 5):i])) == 0) else 0
        prev_xi_or_di = 1 if (int(np.max(xi_cnt_arr[max(0, i - 5):i])) >= 1 or int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 1) else 0

        m20_i = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else ci
        m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else ci
        above_m60 = 1 if (ci >= m60_i and m20_i >= m60_i * 0.98) else 0
        ln_i = int(lights_a[i])
        pct0 = round(float(pct_arr[i]) if not np.isnan(pct_arr[i]) else 0.0, 2)
        vr5_v = round(float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.0, 2)
        win_v = round(float(winner_a[i]) if not np.isnan(winner_a[i]) else 50.0, 1)
        scr_v = round(float(scr_a[i]) if not np.isnan(scr_a[i]) else 20.0, 1)
        tn_v = round(float(turn_a[i]) if not np.isnan(turn_a[i]) else 4.0, 2)
        p250_v = round(float(pos250_a[i]) if not np.isnan(pos250_a[i]) else 50.0, 1)
        g60_v = round(float(gain60_a[i]) if not np.isnan(gain60_a[i]) else 0.0, 1)
        is_zt0 = 1 if bool(zt_a[i]) else 0
        vh0 = 1 if bool(vwap_hold_a[i]) else 0

        # tuple layout (32 fields):
        # 0:sd, 1:d1, 2:code, 3:tu_cnt, 4:m_tu, 5:zj_tu, 6:rs_tu,
        # 7:qi_cnt, 8:gong_cnt, 9:big_press, 10:has_fatal, 11:liq_ok,
        # 12:g3_ok, 13:dow1, 14:ln, 15:pct0, 16:vr5, 17:win, 18:scr, 19:tn, 20:p250, 21:g60,
        # 22:is_zt0, 23:vh0, 24:clean_candle, 25:first_tu_5d, 26:prev_xi_or_di, 27:above_m60, 28:op1,
        # 29:ex_band_m1, 30:ex_band_m2, 31:ex_band_m3, 32:ex_band_m4, 33:ex_band_m5,
        # 34:ex_open_m1, 35:ex_deep_m1, 36:ex_chase_m1
        tu_events.append([
            d_str, d1_str, code,
            int(tu_cnt_arr[i]), int(m_tu[i]), int(zj_tu[i]), int(rs_tu[i]),
            int(qi_cnt_arr[i]), int(gong_cnt_arr[i]), int(bp_arr[i]), has_fatal, liq_ok,
            g3_ok, dow1, ln_i, pct0, vr5_v, win_v, scr_v, tn_v, p250_v, g60_v,
            is_zt0, vh0, clean_candle, first_tu_5d, prev_xi_or_di, above_m60, op1,
            ex_band_m1, ex_band_m2, ex_band_m3, ex_band_m4, ex_band_m5,
            ex_open_m1, ex_deep_m1, ex_chase_m1,
        ])

    return tu_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] 关键词【突】6年全维度解体拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    all_tu, br_agg = [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for tue, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_tu.extend(tue)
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
        "tu_events": all_tu,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 全量【突】信号={len(all_tu)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 8大维度全透明解体统计与复利账户汇总（--merge） ====================
def _calc_trade_stats(vals, extra_slip: float = 0.0):
    m = len(vals)
    if m == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "g10": 0.0, "big_l": 0.0, "hd": 0.0, "pk": 0.0}
    rets = [v[0] - extra_slip for v in vals]
    hds = [v[1] for v in vals]
    pks = [v[3] for v in vals if len(v) >= 4]
    win_r = sum(1 for r in rets if r > 0) / m * 100.0
    avg_r = sum(rets) / m
    gp = sum(r for r in rets if r > 0)
    gl = abs(sum(r for r in rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    g10 = sum(1 for r in rets if r >= 10.0) / m * 100.0
    big_l = sum(1 for r in rets if r <= -3.5) / m * 100.0
    return {
        "n": m, "win": round(win_r, 1), "avg": round(avg_r, 3), "pf": round(min(pf, 99.9), 2),
        "g10": round(g10, 1), "big_l": round(big_l, 1), "hd": round(sum(hds) / m, 1),
        "pk": round(sum(pks) / len(pks), 2) if pks else 0.0,
    }


def _sim_account_curve(trades, max_slots=3, default_w=0.333, extra_slip=0.0):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "end_eq": 100000.0, "yearly": {}, "avg_hd": 0.0}
    by_day = {}
    for tr in trades:
        by_day.setdefault(tr["ed"], []).append(tr)
    equity = 100000.0
    peak_eq = 100000.0
    max_dd = 0.0
    active = []
    closed_rets, closed_hds = [], []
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

    all_tu, br_tot = [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
        all_tu.extend(d.get("tu_events") or [])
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

    def _fmt_oo(nm, evs, ix=29, min_in=6):
        in_v = [e[ix] for e in evs if e[0] <= "2023-12-31" and e[ix]]
        out_v = [e[ix] for e in evs if e[0] >= "2024-01-01" and e[ix]]
        all_v = [e[ix] for e in evs if e[ix]]
        si, so, sa = _calc_trade_stats(in_v), _calc_trade_stats(out_v), _calc_trade_stats(all_v)
        if sa["n"] == 0:
            return f"  {nm:<46s} | 无样本"
        ok_in = (si["n"] >= min_in and si["pf"] >= 1.6 and si["avg"] > 0.35)
        ok_out = (so["n"] >= min_in and so["pf"] >= 1.6 and so["avg"] > 0.35)
        god = (si["n"] >= min_in and so["n"] >= min_in and si["pf"] >= 2.2 and so["pf"] >= 2.2 and sa["win"] >= 60.0)
        tag = "👑双盲封神" if god else ("✅双盲通过" if (ok_in and ok_out) else ("🟡偏弱待调" if (si["avg"] > 0 and so["avg"] > 0 and sa["n"] >= 15) else ("⚠️样本少" if sa["n"] < 15 else "❌淘汰")))
        si_s = f"{si['n']:3d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "  0笔"
        so_s = f"{so['n']:3d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "  0笔"
        return (
            f"  {nm:<46s} | 6年:{sa['n']:4d}笔 胜{sa['win']:4.1f}% 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} 大亏:{sa['big_l']:4.1f}% 均峰:+{sa['pk']:.1f}% | "
            f"熊: {si_s} | 牛: {so_s} | {tag}"
        )

    # 基础安全池：非亏损排雷 + 流动性市值达标 + 无头顶强压(~big_press) + 未涨停(突当日未封死)
    tu_clean = [e for e in all_tu if e[9] == 0 and e[10] == 0 and e[11] == 1 and e[22] == 0]
    tu_warm = [e for e in tu_clean if _is_warm(e[0], e[12]) and e[13] != 4]

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 168,
        "  24人顶级实战投研委员会 · 关键词【突】6年全主板3000+股「全维度盈利能力解体审计报告」",
        "=" * 168,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"全量【突】原始触发: {len(all_tu)} 次 -> 排雷&无强压&未封死: {len(tu_clean)} 次 -> 暖盘非周五合规池: {len(tu_warm)} 次",
        "字段索引说明: 3:tu_cnt(几图突), 4:m_tu, 5:zj_tu, 6:rs_tu, 7:qi_cnt, 8:gong_cnt, 14:灯数, 15:涨幅, 16:量比, 17:获利盘, 18:集中度, 19:换手, 20:年线位, 21:60日涨幅",
        "",
    ]

    # ==================== 【维度一：几张图亮「突」& 哪张图亮「突」最能挣钱？】 ====================
    lines.append("-" * 168)
    lines.append("【维度一、🖼️ 几张图亮「突」& 哪张图组合亮「突」最能挣钱？（暖盘非周五 · 动态买带[-1%,+1%] + M1卖法）】")
    lines.append("-" * 168)
    dim1 = [
        ("1. 全量【突】裸奔(含冰点/周五/压制/排雷·直接开盘买)", all_tu, 34),
        ("2. 全量【突】暖盘非周五 · 动态买带[-1%,+1%]", [e for e in all_tu if _is_warm(e[0], e[12]) and e[13] != 4], 29),
        ("3. 排雷&无强压 · 暖盘非周五总池(1~3图突全部)", tu_warm, 29),
        ("  ├─ 仅 1 张图亮「突」(单图孤立突)", [e for e in tu_warm if e[3] == 1], 29),
        ("  │    ├─ 仅图2(主图日线)单独亮「突」", [e for e in tu_warm if e[3] == 1 and e[4] == 1], 29),
        ("  │    ├─ 仅图4(资金流)单独亮「突」", [e for e in tu_warm if e[3] == 1 and e[5] == 1], 29),
        ("  │    └─ 仅图3(共振雷达)单独亮「突」", [e for e in tu_warm if e[3] == 1 and e[6] == 1], 29),
        ("  ├─ 任意 2 张图共振亮「突」", [e for e in tu_warm if e[3] == 2], 29),
        ("  │    ├─ 图2(主图) + 图4(资金) 双突", [e for e in tu_warm if e[3] == 2 and e[4] == 1 and e[5] == 1], 29),
        ("  │    ├─ 图2(主图) + 图3(雷达) 双突", [e for e in tu_warm if e[3] == 2 and e[4] == 1 and e[6] == 1], 29),
        ("  │    └─ 图4(资金) + 图3(雷达) 双突", [e for e in tu_warm if e[3] == 2 and e[5] == 1 and e[6] == 1], 29),
        ("  └─ 👑 3 张图满血共振亮「突」(主图+资金+雷达全突)", [e for e in tu_warm if e[3] == 3], 29),
    ]
    for nm, sub, ix in dim1:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度二：大盘环境 & 星期几对「突」的生死影响】 ====================
    lines.append("-" * 168)
    lines.append("【维度二、🌡️ 大盘环境（G3季线 + 暖盘45%）& 星期几对「突」(2~3图突) 的生死影响】")
    lines.append("-" * 168)
    tu23_clean = [e for e in tu_clean if e[3] >= 2]
    dim2 = [
        ("A. 2~3图突 · 不限大盘与星期(全天候盲买)", tu23_clean, 29),
        ("B. 2~3图突 · 仅大盘暖盘(G3+涨跌比>=45%)", [e for e in tu23_clean if _is_warm(e[0], e[12])], 29),
        ("C. 2~3图突 · 大盘冰点/弱势(不满足暖盘)", [e for e in tu23_clean if not _is_warm(e[0], e[12])], 29),
        ("D. 2~3图突 · 暖盘 + 买日=周一(周五信号)", [e for e in tu23_clean if _is_warm(e[0], e[12]) and e[13] == 0], 29),
        ("E. 2~3图突 · 暖盘 + 买日=周二~周四", [e for e in tu23_clean if _is_warm(e[0], e[12]) and e[13] in (1, 2, 3)], 29),
        ("F. 2~3图突 · 暖盘 + 买日=周五(周四信号)", [e for e in tu23_clean if _is_warm(e[0], e[12]) and e[13] == 4], 29),
    ]
    for nm, sub, ix in dim2:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度三：六灯数量 & 同日共振词（「突+启」「突+攻」「首突」vs「连突」）】 ====================
    lines.append("-" * 168)
    lines.append("【维度三、💡 六灯数量 & 共振词叠加（「突+启」「突+攻」「首次突破」vs「连续突破」）】")
    lines.append("-" * 168)
    tu23_w = [e for e in tu_warm if e[3] >= 2]
    dim3 = [
        ("1. 2~3图突 · 六灯全亮 (6灯)", [e for e in tu23_w if e[14] == 6], 29),
        ("2. 2~3图突 · 5灯亮 (5灯)", [e for e in tu23_w if e[14] == 5], 29),
        ("3. 2~3图突 · 3~4灯亮 (低位初突)", [e for e in tu23_w if 3 <= e[14] <= 4], 29),
        ("4. 2~3图突 · 同时伴随「启」(2+图启)", [e for e in tu23_w if e[7] >= 2], 29),
        ("5. 2~3图突 · 纯「突」不含「启」(启<=1)", [e for e in tu23_w if e[7] <= 1], 29),
        ("6. 2~3图突 · 同时伴随「攻」(1+图攻)", [e for e in tu23_w if e[8] >= 1], 29),
        ("7. 2~3图突 · 首次突破(前5日无突)", [e for e in tu23_w if e[25] == 1], 29),
        ("8. 2~3图突 · 连续突破(前5日已有突)", [e for e in tu23_w if e[25] == 0], 29),
        ("9. 2~3图突 · 前5日有「吸/底」蓄势铺垫", [e for e in tu23_w if e[26] == 1], 29),
        ("10. 2~3图突 · 站稳60日季线多头趋势", [e for e in tu23_w if e[27] == 1], 29),
    ]
    for nm, sub, ix in dim3:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度四：量价微结构解剖（涨幅 / 量比 / 换手率 / K线实体上影）】 ====================
    lines.append("-" * 168)
    lines.append("【维度四、📊 量价微结构解剖（突破当日涨幅 / 5日量比 / 换手率 / 光头大阳线 vs 长上影）】")
    lines.append("-" * 168)
    dim4 = [
        ("涨幅区间 · 温和突破 (+2.5% ~ +5.0%)", [e for e in tu23_w if 2.5 <= e[15] <= 5.0], 29),
        ("涨幅区间 · 中阳突破 (+5.0% ~ +7.5%)", [e for e in tu23_w if 5.0 < e[15] <= 7.5], 29),
        ("涨幅区间 · 冲板大阳 (> +7.5%未封死)", [e for e in tu23_w if e[15] > 7.5], 29),
        ("量比区间 · 温和放量 (1.35x ~ 2.0x)", [e for e in tu23_w if 1.35 <= e[16] <= 2.0], 29),
        ("量比区间 · 显著倍量 (2.0x ~ 3.2x)", [e for e in tu23_w if 2.0 < e[16] <= 3.2], 29),
        ("量比区间 · 巨量爆量 (> 3.2x)", [e for e in tu23_w if e[16] > 3.2], 29),
        ("换手区间 · 低换手锁筹 (<= 5.0%)", [e for e in tu23_w if e[19] <= 5.0], 29),
        ("换手区间 · 适中换手 (5.0% ~ 9.0%)", [e for e in tu23_w if 5.0 < e[19] <= 9.0], 29),
        ("换手区间 · 高换手分歧 (> 9.0%)", [e for e in tu23_w if e[19] > 9.0], 29),
        ("K线形态 · 饱满光头阳(上影<=实体45%)", [e for e in tu23_w if e[24] == 1], 29),
        ("K线形态 · 冲高回落长上影(上影>实体45%)", [e for e in tu23_w if e[24] == 0], 29),
    ]
    for nm, sub, ix in dim4:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度五：筹码位置与安全垫（获利盘 / 集中度 / 250日年线位 / 60日涨幅）】 ====================
    lines.append("-" * 168)
    lines.append("【维度五、🧱 筹码位置与安全垫解剖（获利盘比例 / 筹码集中度 / 250日年线位置 / 60日累计涨幅）】")
    lines.append("-" * 168)
    dim5 = [
        ("获利盘 · <= 65% (低位刚脱离成本区)", [e for e in tu23_w if e[17] <= 65.0], 29),
        ("获利盘 · 65% ~ 85% (中位突破区)", [e for e in tu23_w if 65.0 < e[17] <= 85.0], 29),
        ("获利盘 · > 85% (全员获利·谨防兑现)", [e for e in tu23_w if e[17] > 85.0], 29),
        ("集中度 · <= 12.0 (单峰高度密集)", [e for e in tu23_w if e[18] <= 12.0], 29),
        ("集中度 · 12.0 ~ 18.0 (中等集中)", [e for e in tu23_w if 12.0 < e[18] <= 18.0], 29),
        ("集中度 · > 18.0 (筹码发散)", [e for e in tu23_w if e[18] > 18.0], 29),
        ("年线位置 · <= 45% (底部低位首突)", [e for e in tu23_w if e[20] <= 45.0], 29),
        ("年线位置 · 45% ~ 75% (腰部主升突)", [e for e in tu23_w if 45.0 < e[20] <= 75.0], 29),
        ("年线位置 · > 75% (高位箱体突破)", [e for e in tu23_w if e[20] > 75.0], 29),
        ("60日涨幅 · <= 15% (未透支波段空间)", [e for e in tu23_w if e[21] <= 15.0], 29),
        ("60日涨幅 · > 25% (短期已涨多追突)", [e for e in tu23_w if e[21] > 25.0], 29),
    ]
    for nm, sub, ix in dim5:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度六：次日怎么买最赚钱？（开盘直买 vs -1%~+1%动态买带 vs 深水低吸 vs 高开追涨）】 ====================
    lines.append("-" * 168)
    lines.append("【维度六、🎯 次日买入方式 1 对 1 对比（2~3图突 · 暖盘非周五）】")
    lines.append("-" * 168)
    dim6 = [
        ("买法A · 动态买带 [-1.0%, +1.0%] (踩浅绿-0.5%优先)", tu23_w, 29),
        ("买法B · 次日集合竞价开盘直接全买(不设开盘涨跌限制)", tu23_w, 34),
        ("买法C · 次日深水低吸 [-3.5%, -1.0%] (专接深回踩)", tu23_w, 35),
        ("买法D · 次日高开追涨 (+1.0%, +4.5%] (专追强势高开)", tu23_w, 36),
    ]
    for nm, sub, ix in dim6:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度七：拿到手里后怎么卖最赚钱？（5套持股与卖出规则赛马）】 ====================
    lines.append("-" * 168)
    lines.append("【维度七、🛡️ 卖出与持股防卖飞 5 套规则赛马（2~3图突 · 暖盘非周五 · 动态买带）】")
    lines.append("-" * 168)
    dim7 = [
        ("卖法M1 · 现行D2+炸板(+3.5%卖半·余半保本顺5日线·破/落/炸秒清)", tu23_w, 29),
        ("卖法M2 · D2高抛卖半(+5.0%再卖半·余半保本顺5日线)", tu23_w, 30),
        ("卖法M3 · 全仓阶梯锁利(+3.5%保本/+7%锁4.5%/+12%回撤5%+死命令)", tu23_w, 31),
        ("卖法M4 · 死拿 3 天收盘走(-4.5%硬止损)", tu23_w, 32),
        ("卖法M5 · 死拿 5 天收盘走(-4.5%硬止损)", tu23_w, 33),
    ]
    for nm, sub, ix in dim7:
        lines.append(_fmt_oo(nm, sub, ix))
    lines.append("")

    # ==================== 【维度八：提纯配方黄金组合 × ¥100,000 真实复利账户 6 年实测】 ====================
    lines.append("-" * 168)
    lines.append("【维度八、🏆 关键词【突】黄金提纯配方 × ¥100,000 真实复利账户 6 年曲线（含 0.25% 标准 & 0.40% 极限滑点压测）】")
    lines.append("-" * 168)

    # 提纯配方组
    f_tu3 = [e for e in tu_warm if e[3] == 3]  # 三图满血突
    f_tu23_low_tn = [e for e in tu23_w if e[19] <= 5.5 and e[15] <= 6.0]  # 2~3图突 + 低换手<=5.5% + 温和涨幅<=6%
    f_tu23_clean_k = [e for e in tu23_w if e[24] == 1 and e[17] <= 75.0 and e[19] <= 6.5]  # 饱满光头阳 + 获利<=75% + 换手<=6.5%
    f_tu23_first_sup = [e for e in tu23_w if e[25] == 1 and e[26] == 1 and e[19] <= 7.0]  # 首次突破 + 前5日有吸/底铺垫 + 换手<=7%
    f_tu23_gold_mix = [e for e in tu23_w if (e[3] == 3) or (e[19] <= 5.5 and e[15] <= 6.0 and e[24] == 1)]  # 黄金复合：三图满血突 OR (低换温和光头双突)

    lines.append("  A) 单笔交易胜率与盈亏比对比（动态买带[-1%,+1%] + M1）：")
    for nm, sub in [
        ("配方1 · 三图满血「突」(主图+资金+雷达全突)", f_tu3),
        ("配方2 · 2~3图「突」+ 低换手<=5.5% + 涨幅<=6%", f_tu23_low_tn),
        ("配方3 · 2~3图「突」+ 饱满光头阳 + 获利<=75% + 换<=6.5%", f_tu23_clean_k),
        ("配方4 · 2~3图「突」+ 首次突破 + 前5日吸/底铺垫", f_tu23_first_sup),
        ("👑配方5 · 【突】黄金复合(三图满血突 OR 低换温和光头双突)", f_tu23_gold_mix),
    ]:
        lines.append(_fmt_oo(nm, sub, 29))
    lines.append("")

    def _mk_acct_trades(sub, ix=29, w=0.333):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            sc = 60.0 + e[3] * 6.0 + (4.0 if e[24] == 1 else 0.0) - e[19] * 0.4
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": sc, "w": w})
        return out

    acct_cases = [
        ("账户1 · 2~3图「突」全量(不提纯) + M1 [3槽]", _mk_acct_trades(tu23_w, 29, 0.333), 3, 0.333),
        ("账户2 · 三图满血「突」+ M1 [2槽]", _mk_acct_trades(f_tu3, 29, 0.500), 2, 0.500),
        ("账户3 · 2~3图「突」+ 低换<=5.5% + 涨幅<=6% + M1 [2槽]", _mk_acct_trades(f_tu23_low_tn, 29, 0.500), 2, 0.500),
        ("账户4 · 2~3图「突」+ 饱满光头阳 + 获利<=75% + M1 [2槽]", _mk_acct_trades(f_tu23_clean_k, 29, 0.500), 2, 0.500),
        ("账户5 · 👑【突】黄金复合配方 + M1(D2+炸板) [2槽]", _mk_acct_trades(f_tu23_gold_mix, 29, 0.500), 2, 0.500),
        ("账户6 · 👑【突】黄金复合配方 + M2(+5%卖半) [2槽]", _mk_acct_trades(f_tu23_gold_mix, 30, 0.500), 2, 0.500),
        ("账户7 · 👑【突】黄金复合配方 + M3(全仓阶梯+死命令) [2槽]", _mk_acct_trades(f_tu23_gold_mix, 31, 0.500), 2, 0.500),
    ]

    summ_list = []
    for nm, trs, ms, dw in acct_cases:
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

    lines.append("=" * 168)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🔬 关键词【突】6年全主板3000+股专项盈利能力解体审计完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 全量【突】触发: **{len(all_tu)} 次** | 暖盘非周五合规池: **{len(tu_warm)} 次** | 最慢分片: **{max_elapsed:.1f}s**",
        "### 🏆 【突】专项复利账户 Top 榜单（按 6 年总收益）",
    ]
    for nm, ac, ac_st in sorted(summ_list, key=lambda x: x[1]["tot_ret"], reverse=True)[:5]:
        s_lines.append(
            f"- **{nm}**: 6年 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | PF {ac['pf']:.2f} | 0.40%压测 **{ac_st['tot_ret']:+.1f}%**"
        )
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整 8 维度「突」解体报告。")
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