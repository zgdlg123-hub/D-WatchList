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


def _sim_d2_only(s, dates, buy_idx: int, entry: float):
    """现行 V21.4 D2 卖法（+3.5%卖半+余半保本顺5日线，走坏秒砍），作为 T1 动态买带标杆对照"""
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
    stop_px = round(entry * 0.955, 2)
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


def sim_t0_pulse_and_hold_exits(s, dates, buy_idx: int, entry: float):
    """
    V21.6 T0尾盘潜伏专项撮合器（绝对悲观路径防作弊 · 双边扣 0.25% 摩擦 · 跌停顺延 · 涨停延卖）：
    1) 次日 T+1 盘中5档挂单吃脉冲（+1.0% / +1.5% / +2.0% / +2.5% / +3.0%）：
       - 高开直接>=目标价 -> 竞价开盘价成交；
       - 低开<=止损(-4.5%) -> 开盘价止损；
       - 同日盘中既碰止损又碰目标 -> 悲观判定先打止损（杜绝先杀后拉虚假盈利！）；
       - 盘中干净冲过目标(低点未破止损) -> 挂单目标价落袋（哪怕下午砸绿盘收！）；
       - 全天既没冲到目标也没破止损 -> T+1 尾盘收盘清仓（涨停顺延1天）。
    2) “当天买进去一直拿着、等它冲高再卖”3档专项打假（不设5日线洗盘）：
       - w25  : 最多拿5天，等冲高 +2.5% 挂单卖，硬止损 -4.5%
       - w35  : 最多拿5天，等冲高 +3.5% 挂单卖，硬止损 -4.5%
       - w35w : 最多拿10天，等冲高 +3.5% 挂单卖，宽止损 -7.0%（模拟“扛洗盘等冲高”）
    """
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    k1 = buy_idx + 1
    op1_pct = round((float(O[k1]) / entry - 1.0) * 100.0, 2)
    hi1_pct = round((float(H[k1]) / entry - 1.0) * 100.0, 2)
    lo1_pct = round((float(L[k1]) / entry - 1.0) * 100.0, 2)
    cl1_pct = round((float(C[k1]) / entry - 1.0) * 100.0, 2)

    def _run_limit_pulse(target_pct: float, max_days: int, stop_pct: float):
        tgt_px = round(entry * (1.0 + target_pct / 100.0), 2)
        stp_px = round(entry * (1.0 - stop_pct / 100.0), 2)
        for step in range(1, max_days + 1):
            k = buy_idx + step
            if k >= n:
                break
            ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
            if _is_one_word_dt(O, H, L, C, k):
                continue
            # 1) 集合竞价直接达标高开 -> 开盘成交落袋（hit=1）
            if ok >= tgt_px:
                return [_ret(ok), step, dates[k], 1]
            # 2) 集合竞价直接砸穿止损 -> 开盘止损（hit=0）
            if ok <= stp_px:
                return [_ret(ok), step, dates[k], 0]
            # 3) 悲观路径防作弊：只要盘中触及止损，无论最高价是否摸到目标，一律先判打止损！
            if lk <= stp_px and not _is_close_dt(C, L, k):
                return [_ret(stp_px), step, dates[k], 0]
            # 4) 干净冲过挂单目标价 -> 挂单成交落袋（哪怕尾盘砸绿盘！）
            if hk >= tgt_px:
                return [_ret(tgt_px), step, dates[k], 1]
            # 5) 若到最后一天仍未触发 -> 涨停可顺延1天，否则尾盘收盘清仓
            if step == max_days:
                if _is_zt_bar(H, C, k) and (k + 1) < n:
                    sp, sk = _resolve_sellable_close(O, H, L, C, k + 1)
                    return [_ret(sp), sk - buy_idx, dates[sk], 1]
                sp, sk = _resolve_sellable_close(O, H, L, C, k)
                return [_ret(sp), sk - buy_idx, dates[sk], 0]
        sp, sk = _resolve_sellable_close(O, H, L, C, min(buy_idx + max_days, n - 1))
        return [_ret(sp), sk - buy_idx, dates[sk], 0]

    return {
        "op1": op1_pct, "hi1": hi1_pct, "lo1": lo1_pct, "cl1": cl1_pct,
        "p10": _run_limit_pulse(1.0, 1, 4.5),
        "p15": _run_limit_pulse(1.5, 1, 4.5),
        "p20": _run_limit_pulse(2.0, 1, 4.5),
        "p25": _run_limit_pulse(2.5, 1, 4.5),
        "p30": _run_limit_pulse(3.0, 1, 4.5),
        "w25": _run_limit_pulse(2.5, 5, 4.5),
        "w35": _run_limit_pulse(3.5, 5, 4.5),
        "w35w": _run_limit_pulse(3.5, 10, 7.0),
    }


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
    mv_today = float(q.get("float_mv") or 50.0)
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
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
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    pct_arr = s["pct"]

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

    events = []
    if is_loss or not (15.0 <= mv_today <= 500.0):
        return events, daily_br, n

    qm = s["m_qi"].astype(int) + 2 * s["zj_qi"].astype(int) + 4 * s["rs_di_qi"].astype(int)
    tm = s["m_tu"].astype(int) + 2 * s["zj_tu"].astype(int) + 4 * s["rs_tu"].astype(int)
    gm = s["m_gong"].astype(int) + 2 * s["zj_gong"].astype(int) + 4 * s["rs_gong"].astype(int)
    um = s["m_tui"].astype(int) + 2 * s["zj_tui"].astype(int) + 4 * s["rs_tui"].astype(int)
    xm = s["m_xi"].astype(int) + 2 * s["zj_xi"].astype(int) + 4 * s["rs_xi"].astype(int)
    bm = s["m_di"].astype(int) + 2 * s["zj_di"].astype(int) + 4 * s["rs_di"].astype(int)

    bc = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=int)
    qc, tc, gc, uc, xc, dc = bc[qm], bc[tm], bc[gm], bc[um], bc[xm], bc[bm]
    tot_c = qc + tc + gc + uc + xc + dc
    bp_arr = s["big_press"].astype(bool)

    cand_mask = (
        ((qc >= 1) & (~bp_arr)) | ((tc >= 1) & (~bp_arr)) | ((gc >= 1) & (~bp_arr))
        | (qc >= 2) | (tc >= 2) | (gc >= 2) | (uc >= 2) | (xc >= 2) | (dc >= 2)
        | (tot_c >= 2)
    )
    cand_idx = [int(x) for x in np.where(cand_mask)[0] if 65 <= int(x) < n - 3]
    dyn_liq = v98.calc_dynamic_liq_floor(mv_today)

    for i in cand_idx:
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        if ci < 2.2 or bool(s["zt"][i]) or v98._has_common_fatal_risk(s, i):
            continue
        est_amt_i = float(s["est_amt"][i]) if not np.isnan(s["est_amt"][i]) else 0.0
        if est_amt_i < dyn_liq:
            continue

        px_res = sim_t0_pulse_and_hold_exits(s, dates, buy_idx=i, entry=ci)
        if px_res is None:
            continue

        r_kw = v98.eval_engine_keyword(
            s, i, (True, True, False, False),
            is_loss=is_loss, is_low_val=is_low_val, mv=mv_today,
        )
        eng_v21 = r_kw["pool"] if (r_kw.get("passed") and r_kw.get("pool") in ("LOW_QI", "TU_6L", "DI_TO_QI")) else ""

        # T1 动态买带(-1.0%~+1.0%) + D2 标杆对照
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        op1 = round((o1 / ci - 1.0) * 100.0, 2)
        t1d_d2 = None
        if l1 < zt1_px - 0.005 and (-1.0 <= op1 <= 1.0):
            dip05 = round(ci * 0.995, 2)
            fill_px = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
            t1d_d2 = _sim_d2_only(s, dates, buy_idx=i + 1, entry=fill_px)

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        d1_str = dates[i + 1]
        dow0 = int(datetime.date.fromisoformat(d_str).weekday())
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
        prev_di2 = 1 if (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2) else 0

        pct0 = round(float(pct_arr[i]) if not np.isnan(pct_arr[i]) else 0.0, 2)
        win_v = round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1)
        turn_v = round(float(s["turn"][i]) if not np.isnan(s["turn"][i]) else 4.0, 2)
        scr_v = round(float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 15.0, 1)
        sc_v = round(float(r_kw.get("v156_score") or 50.0), 1) if eng_v21 else round(50.0 + float(tot_c[i]) * 5.0 - scr_v * 0.5, 1)

        events.append({
            "sd": d_str, "ed1": d1_str, "c": code, "eng": eng_v21, "sc": sc_v,
            "g3": g3_ok, "dow0": dow0, "dow1": dow1,
            "q": int(qm[i]), "t": int(tm[i]), "g": int(gm[i]),
            "u": int(um[i]), "x": int(xm[i]), "b": int(bm[i]),
            "pd": prev_di2, "ln": int(s["lights"][i]), "bp": 1 if bool(bp_arr[i]) else 0,
            "p0": pct0, "win": win_v, "tn": turn_v,
            "op1": px_res["op1"], "hi1": px_res["hi1"], "lo1": px_res["lo1"], "cl1": px_res["cl1"],
            "p10": px_res["p10"], "p15": px_res["p15"], "p20": px_res["p20"],
            "p25": px_res["p25"], "p30": px_res["p30"],
            "w25": px_res["w25"], "w35": px_res["w35"], "w35w": px_res["w35w"],
            "t1d": t1d_d2,
        })

    return events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V21.6 T0脉冲挂单+死拿等冲高拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for evs, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_ev.extend(evs)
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
        "events": all_ev,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 事件={len(all_ev)} | 耗时={payload['elapsed']}s (拉{dl_sec}s+算{cmp_sec}s)", flush=True)


# ==================== 纯标库极速汇总器（--merge） ====================
_BIT_CNT = [0, 1, 1, 2, 1, 2, 2, 3]


def _calc_pulse_dist(evs):
    n = len(evs)
    if n == 0:
        return {"n": 0}
    return {
        "n": n,
        "op_pos": round(sum(1 for e in evs if e["op1"] > 0.0) / n * 100.0, 1),
        "hi10": round(sum(1 for e in evs if e["hi1"] >= 1.0) / n * 100.0, 1),
        "hi15": round(sum(1 for e in evs if e["hi1"] >= 1.5) / n * 100.0, 1),
        "hi20": round(sum(1 for e in evs if e["hi1"] >= 2.0) / n * 100.0, 1),
        "hi25": round(sum(1 for e in evs if e["hi1"] >= 2.5) / n * 100.0, 1),
        "hi30": round(sum(1 for e in evs if e["hi1"] >= 3.0) / n * 100.0, 1),
        "hi50": round(sum(1 for e in evs if e["hi1"] >= 5.0) / n * 100.0, 1),
        "avg_hi": round(sum(e["hi1"] for e in evs) / n, 2),
        "avg_lo": round(sum(e["lo1"] for e in evs) / n, 2),
        "avg_cl": round(sum(e["cl1"] for e in evs) / n, 2),
    }


def _calc_exit_stats(evs, key):
    vals = [e[key] for e in evs if e.get(key)]
    m = len(vals)
    if m == 0:
        return {"n": 0, "hit": 0.0, "win": 0.0, "avg": 0.0, "pf": 0.0, "big_l": 0.0, "hd": 0.0, "avg_loss": 0.0}
    rets = [v[0] for v in vals]
    hds = [v[1] for v in vals]
    hits = [v[3] for v in vals if len(v) >= 4]
    win_r = sum(1 for r in rets if r > 0) / m * 100.0
    avg_r = sum(rets) / m
    gp = sum(r for r in rets if r > 0)
    gl = abs(sum(r for r in rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    big_l = sum(1 for r in rets if r <= -3.5) / m * 100.0
    neg_rets = [r for r in rets if r < 0]
    avg_loss = (sum(neg_rets) / len(neg_rets)) if neg_rets else 0.0
    return {
        "n": m,
        "hit": round(sum(hits) / len(hits) * 100.0, 1) if hits else 0.0,
        "win": round(win_r, 1),
        "avg": round(avg_r, 3),
        "pf": round(min(pf, 99.9), 2),
        "big_l": round(big_l, 1),
        "hd": round(sum(hds) / m, 1),
        "avg_loss": round(avg_loss, 2),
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

    all_ev, br_tot = [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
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

    for e in all_ev:
        sd = e["sd"]
        e["warm"] = 1 if (e["g3"] == 1 and up_r_map.get(sd, 0.0) >= 45.0 and ma3_map.get(sd, 0.0) >= 45.0) else 0
        e["qc"] = _BIT_CNT[e["q"]]
        e["tc"] = _BIT_CNT[e["t"]]
        e["gc"] = _BIT_CNT[e["g"]]
        e["uc"] = _BIT_CNT[e["u"]]
        e["xc"] = _BIT_CNT[e["x"]]
        e["dc"] = _BIT_CNT[e["b"]]
        e["tot_c"] = e["qc"] + e["tc"] + e["gc"] + e["uc"] + e["xc"] + e["dc"]
        e["t0_prime5"] = 1 if (
            e["eng"] in ("LOW_QI", "DI_TO_QI")
            and (3.6 <= e["p0"] <= 5.0)
            and (e["win"] <= 65.0)
            and (e["tn"] <= 5.0)
        ) else 0

    warm_ev = [e for e in all_ev if e["warm"] == 1]
    warm_nf0 = [e for e in warm_ev if e["dow0"] != 4]
    warm_s1_all = [e for e in warm_ev if e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI")]

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 155,
        "  24人顶级实战投研委员会 · V21.6「T0潜伏 → T+1盘中挂单吃脉冲(+1%~+3%) × 死拿等冲高专项打假」6年全主板报告",
        "=" * 155,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"全主板合规关键词事件: {len(all_ev)} 次 | 暖盘事件: {len(warm_ev)} 次 | 暖盘三核王牌: {len(warm_s1_all)} 次",
        "严苛防作弊撮合规则: 双边扣 0.25% 费税滑点; 同日既触止损又触脉冲目标一律按先打止损(高开直接达标除外); 跌停顺延; 涨停延卖",
        "",
    ]

    # 统一的核心测试分组
    core_groups = [
        ("暖盘·三核·极品5条(3~4灯+涨3.6~5%+低换)", warm_nf0, lambda e: e["t0_prime5"] == 1),
        ("暖盘·三核全部(LOW_QI/DI_TO_QI/TU_6L)", warm_nf0, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI")),
        ("暖盘·低灯启(LOW_QI)", warm_nf0, lambda e: e["eng"] == "LOW_QI"),
        ("暖盘·底→启(DI_TO_QI)", warm_nf0, lambda e: e["eng"] == "DI_TO_QI"),
        ("暖盘·6灯强突(TU_6L)", warm_nf0, lambda e: e["eng"] == "TU_6L"),
        ("暖盘·启·仅主图(1图)", warm_nf0, lambda e: e["q"] == 1 and e["bp"] == 0),
        ("暖盘·当日总亮4个词", warm_nf0, lambda e: e["tot_c"] == 4),
        ("暖盘·2+图启/突 + T0涨幅>6.5%", warm_nf0, lambda e: (e["qc"] >= 2 or e["tc"] >= 2) and e["p0"] > 6.5),
        ("暖盘·3图满血底(当日探底)", warm_nf0, lambda e: e["dc"] == 3),
        ("全样本·精简三核全部", all_ev, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI")),
        ("全样本·三核极品5条", all_ev, lambda e: e["t0_prime5"] == 1),
        ("全样本·启·仅主图(1图)", all_ev, lambda e: e["q"] == 1 and e["bp"] == 0),
        ("全样本·当日总亮4个词", all_ev, lambda e: e["tot_c"] == 4),
        ("全样本·2+图启/突 + T0涨幅>8.0%", all_ev, lambda e: (e["qc"] >= 2 or e["tc"] >= 2) and e["p0"] > 8.0),
        ("全样本·2+图启/突 + T0涨幅6.5~8.0%", all_ev, lambda e: (e["qc"] >= 2 or e["tc"] >= 2) and 6.5 < e["p0"] <= 8.0),
        ("全样本·2+图启/突 + T0涨幅3.6~5.0%", all_ev, lambda e: (e["qc"] >= 2 or e["tc"] >= 2) and 3.6 <= e["p0"] <= 5.0),
        ("全样本·3图满血底(当日探底)", all_ev, lambda e: e["dc"] == 3),
        ("全样本·2+图吸(回踩吸)", all_ev, lambda e: e["xc"] >= 2),
        ("全样本·2+图推(推升)", all_ev, lambda e: e["uc"] >= 2),
    ]

    # ==================== 【一、T+1 次日盘中脉冲高度全分布】 ====================
    lines.append("-" * 155)
    lines.append("【一、📈 T0尾盘买 → T+1 次日盘中脉冲高度全分布（裸冲高概率，含低点回撤与收盘价对照）】")
    lines.append("-" * 155)
    for nm, pool, fn in core_groups:
        sub = [e for e in pool if fn(e)]
        ds = _calc_pulse_dist(sub)
        if ds["n"] == 0:
            lines.append(f"  {nm:<36s} | 无样本")
            continue
        lines.append(
            f"  {nm:<36s} | 笔:{ds['n']:4d} | 红开:{ds['op_pos']:4.1f}% | "
            f"冲>=1%:{ds['hi10']:4.1f}% >=1.5%:{ds['hi15']:4.1f}% >=2%:{ds['hi20']:4.1f}% >=2.5%:{ds['hi25']:4.1f}% >=3%:{ds['hi30']:4.1f}% >=5%:{ds['hi50']:4.1f}% | "
            f"均高:{ds['avg_hi']:+.2f}% 均低:{ds['avg_lo']:+.2f}% 均收:{ds['avg_cl']:+.2f}%"
        )
    lines.append("")

    # ==================== 【二、T+1 当日五档挂单吃脉冲实盘净账本】 ====================
    lines.append("-" * 155)
    lines.append("【二、🎯 T+1 当日五档挂单吃脉冲(+1.0% / +1.5% / +2.0% / +2.5% / +3.0% · 止损-4.5% · 未冲到尾盘清)实盘总账】")
    lines.append("-" * 155)
    for nm, pool, fn in core_groups:
        sub = [e for e in pool if fn(e)]
        if not sub:
            continue
        s10 = _calc_exit_stats(sub, "p10")
        s15 = _calc_exit_stats(sub, "p15")
        s20 = _calc_exit_stats(sub, "p20")
        s25 = _calc_exit_stats(sub, "p25")
        s30 = _calc_exit_stats(sub, "p30")
        lines.append(
            f"  {nm:<36s}({s20['n']:4d}笔) | "
            f"+1.0%:[中{s10['hit']:4.1f}% 均{s10['avg']:+.2f}% PF{s10['pf']:4.2f}] | "
            f"+1.5%:[中{s15['hit']:4.1f}% 均{s15['avg']:+.2f}% PF{s15['pf']:4.2f}] | "
            f"+2.0%:[中{s20['hit']:4.1f}% 均{s20['avg']:+.2f}% PF{s20['pf']:4.2f}] | "
            f"+2.5%:[中{s25['hit']:4.1f}% 均{s25['avg']:+.2f}% PF{s25['pf']:4.2f}] | "
            f"+3.0%:[中{s30['hit']:4.1f}% 均{s30['avg']:+.2f}% PF{s30['pf']:4.2f}]"
        )
    lines.append("")

    # ==================== 【三、“当天上车一直拿着，等它冲高再卖”专项打假】 ====================
    lines.append("-" * 155)
    lines.append("【三、⏳ “当天买了不看5日线、一直拿着等它冲高再卖”专项实测 vs 现行 V21.4 T1动态买带(+D2)】")
    lines.append("-" * 155)
    for nm, pool, fn in core_groups:
        sub = [e for e in pool if fn(e)]
        if not sub:
            continue
        sw25 = _calc_exit_stats(sub, "w25")
        sw35 = _calc_exit_stats(sub, "w35")
        sw35w = _calc_exit_stats(sub, "w35w")
        st1 = _calc_exit_stats(sub, "t1d")
        lines.append(
            f"  {nm:<36s} | "
            f"等+2.5%(5天/-4.5%):[中{sw25['hit']:4.1f}% 胜{sw25['win']:4.1f}% 均{sw25['avg']:+.2f}% PF{sw25['pf']:4.2f} 均亏{sw25['avg_loss']:+.1f}%] || "
            f"等+3.5%(5天/-4.5%):[中{sw35['hit']:4.1f}% 胜{sw35['win']:4.1f}% 均{sw35['avg']:+.2f}% PF{sw35['pf']:4.2f}] || "
            f"扛10天等+3.5%(-7%):[中{sw35w['hit']:4.1f}% 均{sw35w['avg']:+.2f}% PF{sw35w['pf']:4.2f}] || "
            f"标杆T1带({st1['n']:4d}笔):[胜{st1['win']:4.1f}% 均{st1['avg']:+.2f}% PF{st1['pf']:4.2f}]"
        )
    lines.append("")

    # ==================== 【四、👑 T0脉冲/等冲高全组合双盲打假排行（21~23熊市 vs 24~26牛市）】 ====================
    lines.append("-" * 155)
    lines.append("【四、👑 T0潜伏吃脉冲/等冲高 全组合双盲打假排行（2021~2023熊震市 vs 2024~2026震荡牛 · 自动筛真金矿）】")
    lines.append("-" * 155)
    ranked = []
    for nm, pool, fn in core_groups[:14]:
        sub = [e for e in pool if fn(e)]
        if len(sub) < 15:
            continue
        in_e = [e for e in sub if e["sd"] <= "2023-12-31"]
        out_e = [e for e in sub if e["sd"] >= "2024-01-01"]
        for ek, elbl in [("p15", "次日挂+1.5%"), ("p20", "次日挂+2.0%"), ("p30", "次日挂+3.0%"), ("w25", "拿5天等+2.5%"), ("w35", "拿5天等+3.5%"), ("w35w", "扛10天等+3.5%")]:
            sa = _calc_exit_stats(sub, ek)
            si = _calc_exit_stats(in_e, ek)
            so = _calc_exit_stats(out_e, ek)
            ok_in = (si["n"] >= 5 and si["pf"] >= 1.8 and si["avg"] > 0.35)
            ok_out = (so["n"] >= 8 and so["pf"] >= 1.8 and so["avg"] > 0.35)
            god = (si["n"] >= 6 and so["n"] >= 10 and si["pf"] >= 2.5 and so["pf"] >= 2.5 and sa["win"] >= 62.0)
            tag = "👑双盲金矿" if god else ("✅双盲通过" if (ok_in and ok_out) else ("🟡微正偏弱" if (sa["avg"] > 0.2 and si["avg"] > 0 and so["avg"] > 0) else "❌双盲淘汰"))
            sc_r = min(si["pf"], so["pf"]) * 10.0 + sa["avg"] * 6.0 + (20.0 if god else (10.0 if (ok_in and ok_out) else 0.0))
            ln = (
                f"  {nm + ' × ' + elbl:<52s} | 6年:{sa['n']:4d}笔 中{sa['hit']:4.1f}% 胜{sa['win']:4.1f}% 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} | "
                f"21~23内:{si['n']:3d}笔 均{si['avg']:+.2f}% PF{si['pf']:4.2f} | 24~26外:{so['n']:3d}笔 均{so['avg']:+.2f}% PF{so['pf']:4.2f} | {tag}"
            )
            ranked.append((sc_r, ln))
    ranked.sort(key=lambda x: x[0], reverse=True)
    for _, ln in ranked[:28]:
        lines.append(ln)
    lines.append("")

    # ==================== 【五、💰 真实 ¥100,000 复利账户 6 年终极决战】 ====================
    lines.append("-" * 155)
    lines.append("【五、💰 真实 ¥100,000 复利账户 6 年决战（T0吃脉冲 vs T0死拿等冲高 vs 现行V21.4纯T1动态买带 · 扣0.25%摩擦）】")
    lines.append("-" * 155)

    def _mk_t0_tr(pool, ek, w_base):
        out = []
        for e in pool:
            if e["dow0"] == 4 or not e.get(ek):
                continue
            r, hd, xd = e[ek][0], e[ek][1], e[ek][2]
            out.append({"c": e["c"], "ed": e["sd"], "xd": xd, "ret": r, "hd": hd, "sc": e["sc"], "w": w_base})
        return out

    def _mk_t1_tr(pool, w_base):
        out = []
        for e in pool:
            if e["dow1"] == 4 or not e.get("t1d"):
                continue
            r, hd, xd = e["t1d"][0], e["t1d"][1], e["t1d"][2]
            out.append({"c": e["c"], "ed": e["ed1"], "xd": xd, "ret": r, "hd": hd, "sc": e["sc"], "w": w_base})
        return out

    warm_prime5 = [e for e in warm_s1_all if e["t0_prime5"] == 1]
    warm_q1 = [e for e in warm_ev if e["q"] == 1 and e["bp"] == 0]
    warm_hi65 = [e for e in warm_ev if (e["qc"] >= 2 or e["tc"] >= 2) and e["p0"] > 6.5]
    warm_di3 = [e for e in warm_ev if e["dc"] == 3]

    acct_specs = [
        ("🏆标杆·现行V21.4 纯T1动态带(-1%~+1%) + D2 [2槽]", _mk_t1_tr(warm_s1_all, 0.500), 2, 0.500),
        ("🏆标杆·现行V21.4 纯T1动态带(-1%~+1%) + D2 [3槽]", _mk_t1_tr(warm_s1_all, 0.333), 3, 0.333),
        ("脉冲1·暖盘三核全部 T0买 → 次日挂+1.5%卖 [2槽]", _mk_t0_tr(warm_s1_all, "p15", 0.500), 2, 0.500),
        ("脉冲2·暖盘三核全部 T0买 → 次日挂+2.0%卖 [2槽]", _mk_t0_tr(warm_s1_all, "p20", 0.500), 2, 0.500),
        ("脉冲3·暖盘三核全部 T0买 → 次日挂+3.0%卖 [2槽]", _mk_t0_tr(warm_s1_all, "p30", 0.500), 2, 0.500),
        ("脉冲4·暖盘三核极品5条 T0买 → 次日挂+2.0%卖 [2槽]", _mk_t0_tr(warm_prime5, "p20", 0.500), 2, 0.500),
        ("脉冲5·暖盘启(仅主图1图) T0买 → 次日挂+2.0%卖 [2槽]", _mk_t0_tr(warm_q1, "p20", 0.500), 2, 0.500),
        ("脉冲6·暖盘2+图启突(>6.5%大阳) T0买 → 次日挂+2.0% [2槽]", _mk_t0_tr(warm_hi65, "p20", 0.500), 2, 0.500),
        ("脉冲7·暖盘3图满血底 T0抄底 → 次日挂+2.0%卖 [2槽]", _mk_t0_tr(warm_di3, "p20", 0.500), 2, 0.500),
        ("死拿1·暖盘三核全部 T0买 → 拿5天等冲+2.5%(-4.5%损) [2槽]", _mk_t0_tr(warm_s1_all, "w25", 0.500), 2, 0.500),
        ("死拿2·暖盘三核全部 T0买 → 拿5天等冲+3.5%(-4.5%损) [2槽]", _mk_t0_tr(warm_s1_all, "w35", 0.500), 2, 0.500),
        ("死拿3·暖盘三核全部 T0买 → 扛10天等冲+3.5%(-7%宽损) [2槽]", _mk_t0_tr(warm_s1_all, "w35w", 0.500), 2, 0.500),
        ("死拿4·暖盘三核极品5条 T0买 → 拿5天等冲+3.5%(-4.5%损) [2槽]", _mk_t0_tr(warm_prime5, "w35", 0.500), 2, 0.500),
    ]
    summ_accts = []
    for nm, trs, m_s, dw in acct_specs:
        ac = _sim_account_curve(trs, max_slots=m_s, default_w=dw)
        lines.append(f"{nm}")
        lines.append(
            f"  ▶ 6年总收益: {ac['tot_ret']:+6.1f}% (期末 ¥{ac['end_eq']:,.0f}) | 年化CAGR: {ac['cagr']:+5.1f}% | "
            f"最大回撤: -{ac['mdd']:4.1f}% | 卡玛比: {ac['calmar']:4.2f} | 成交:{ac['n']:3d}笔 | 胜率:{ac['win']:4.1f}% | PF:{ac['pf']:4.2f} | 均持:{ac['avg_hd']:.1f}天"
        )
        yr_s = " | ".join(f"{yr}年:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"    逐年明细: {yr_s}")
        summ_accts.append((nm, ac))

    lines.append("=" * 155)

    os.makedirs("docs", exist_ok=True)
    with open("docs/backtest_t1_6y_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🧭 V21.6「T0潜伏吃脉冲(+1%~+3%) × 死拿等冲高专项打假」6年回测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 全关键词事件: **{len(all_ev)} 次** | 暖盘三核: **{len(warm_s1_all)} 次** | 最慢分片: **{max_elapsed:.1f}s**",
        "### 💰 核心账户对比（¥100,000起 · 悲观路径防作弊）",
    ]
    for nm, ac in summ_accts[:8]:
        s_lines.append(f"- **{nm}**: 总收益 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | 胜率 {ac['win']:.1f}% | PF {ac['pf']:.2f}")
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整6年脉冲与死拿实测报告。")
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