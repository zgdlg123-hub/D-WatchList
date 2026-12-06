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
# V21.2 24人投研委员会 · 「动态分级买点全谱系 × 走好一直拿、走坏一秒不留」6年终极赛马
# 修复与升级：
# 1) 彻底修复 V21.1 中 numpy.int64 无法 JSON 序列化报错（所有索引强转 Python int + 兜底编码器）
# 2) 新增【动态分级买点全谱系打假表】：把次日 T1 从深低开(<-3%)到高开(>5%)切成 7 个精细价位带，
#    用 6 年零水分数据精准划出：🟢最香重仓区 / 🟡可碰防踏空区 / 🔴绝对不能碰禁区！
# 3) 完整保留 V21.1 全部「走好一直拿、走坏一秒不留」4套动态状态机 vs 2套死天数标杆 + 双盲校验
# 4) 实测「动态分级防踏空账户」（踩绿重仓50% + 温和红开中仓30% + 红线禁区0%）vs「死等低吸账户」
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


def sim_dynamic_vs_fixed_exits(s, dates, buy_idx: int, entry: float):
    """
    同笔成交 1:1 严格无未来对比 6 套真实卖出状态机（全部扣除 0.25% 双边摩擦、跌停自动顺延、强转 Python int）：
    - d1_ma5  : 五日线趋势一直拿（-4.5%硬损 / 次日跌超-2%压均价速砍 / 破5日线 / 亮破雷落红牌立刻走）
    - d2_split: +3.5%先卖半锁利润，余半保本顺5日线/红牌一路吃主升
    - d3_trail: 阶梯移动锁利（+3.5%抬保本 / +7%锁+5% / >+10%回撤4%自动走）
    - d4_bbi  : 四联图生命线(BBI) + 排雷红牌托管
    - s_t1    : 超短 T+1 次日收盘清(涨停延1天) + 盘中-4.5%硬损
    - s_t5    : 原版卖7 + T+1弱势速砍 · T+5 闭环
    """
    buy_idx = int(buy_idx)
    entry = float(entry)
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5, bbi = s["ma5"], s["bbi"]
    bad_red = s["r_po"] | s["r_lei"] | s["r_luo"] | s["m_po"] | s["m_luo"]
    n = len(C)
    if entry <= 0 or buy_idx + 1 >= n:
        return None

    stop45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    max_k = min(buy_idx + 30, n - 1)

    def _ret(px):
        return round((float(px) / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    # ---------- D1: 五日线趋势格局 + 走坏一秒不留 ----------
    d1_res = None
    for k in range(buy_idx + 1, max_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= stop45:
            d1_res = [_ret(ok), dates[k], int(k - buy_idx)]; break
        if lk <= stop45:
            d1_res = [round(-4.5 - FEE_SLIP_PCT, 3), dates[k], int(k - buy_idx)]; break
        if _is_zt_bar(H, C, k):
            continue
        if k == buy_idx + 1:
            day_avg = (ok + hk + lk + ck) / 4.0
            if ck <= entry * 0.980 and ck < day_avg:
                pxc, kc = _resolve_sellable_close(O, H, L, C, k)
                d1_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
        m5k = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        if (m5k > 0 and ck < m5k * 0.995) or bool(bad_red[k]):
            pxc, kc = _resolve_sellable_close(O, H, L, C, k)
            d1_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
    if d1_res is None:
        pxc, kc = _resolve_sellable_close(O, H, L, C, max_k)
        d1_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]

    # ---------- D2: 冲+3.5%先卖半锁安全垫，余半保本顺5日线吃主升 ----------
    tp35 = round(entry * 1.035, 2)
    half = False
    half_px = 0.0
    d2_res = None
    for k in range(buy_idx + 1, max_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if not half:
            if ok <= stop45:
                d2_res = [_ret(ok), dates[k], int(k - buy_idx)]; break
            if lk <= stop45:
                d2_res = [round(-4.5 - FEE_SLIP_PCT, 3), dates[k], int(k - buy_idx)]; break
            if hk >= tp35:
                half = True
                half_px = max(ok, tp35)
        else:
            if ok <= be02:
                d2_res = [_ret((half_px + ok) / 2.0), dates[k], int(k - buy_idx)]; break
            if lk <= be02:
                d2_res = [_ret((half_px + be02) / 2.0), dates[k], int(k - buy_idx)]; break
        if _is_zt_bar(H, C, k):
            continue
        if (not half) and k == buy_idx + 1:
            day_avg = (ok + hk + lk + ck) / 4.0
            if ck <= entry * 0.980 and ck < day_avg:
                pxc, kc = _resolve_sellable_close(O, H, L, C, k)
                d2_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
        m5k = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        if (m5k > 0 and ck < m5k * 0.995) or bool(bad_red[k]):
            pxc, kc = _resolve_sellable_close(O, H, L, C, k)
            avg_px = ((half_px + pxc) / 2.0) if half else pxc
            d2_res = [_ret(avg_px), dates[kc], int(kc - buy_idx)]; break
    if d2_res is None:
        pxc, kc = _resolve_sellable_close(O, H, L, C, max_k)
        avg_px = ((half_px + pxc) / 2.0) if half else pxc
        d2_res = [_ret(avg_px), dates[kc], int(kc - buy_idx)]

    # ---------- D3: 阶梯移动锁利 ----------
    peak_px = max(entry, float(H[buy_idx]))
    floor_px = stop45
    d3_res = None
    for k in range(buy_idx + 1, max_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= floor_px:
            d3_res = [_ret(ok), dates[k], int(k - buy_idx)]; break
        if lk <= floor_px:
            d3_res = [_ret(floor_px), dates[k], int(k - buy_idx)]; break
        if hk > peak_px:
            peak_px = hk
        peak_gain = (peak_px / entry - 1.0) * 100.0
        if peak_gain >= 10.0:
            floor_px = max(floor_px, round(peak_px * 0.960, 2))
        elif peak_gain >= 7.0:
            floor_px = max(floor_px, round(entry * 1.050, 2))
        elif peak_gain >= 3.5:
            floor_px = max(floor_px, round(entry * 1.003, 2))
        if _is_zt_bar(H, C, k):
            continue
        if ck <= floor_px:
            pxc, kc = _resolve_sellable_close(O, H, L, C, k)
            d3_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
        if k == buy_idx + 1 and peak_gain < 3.5:
            day_avg = (ok + hk + lk + ck) / 4.0
            if ck <= entry * 0.980 and ck < day_avg:
                pxc, kc = _resolve_sellable_close(O, H, L, C, k)
                d3_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
    if d3_res is None:
        pxc, kc = _resolve_sellable_close(O, H, L, C, max_k)
        d3_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]

    # ---------- D4: 四联图生命线(BBI) + 排雷红牌托管 ----------
    d4_res = None
    for k in range(buy_idx + 1, max_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= stop45:
            d4_res = [_ret(ok), dates[k], int(k - buy_idx)]; break
        if lk <= stop45:
            d4_res = [round(-4.5 - FEE_SLIP_PCT, 3), dates[k], int(k - buy_idx)]; break
        if _is_zt_bar(H, C, k):
            continue
        bbik = float(bbi[k]) if not np.isnan(bbi[k]) else 0.0
        if (bbik > 0 and ck < bbik) or bool(bad_red[k]):
            pxc, kc = _resolve_sellable_close(O, H, L, C, k)
            d4_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
    if d4_res is None:
        pxc, kc = _resolve_sellable_close(O, H, L, C, max_k)
        d4_res = [_ret(pxc), dates[kc], int(kc - buy_idx)]

    # ---------- 标杆1: S_T1 ----------
    k1 = buy_idx + 1
    o1, l1 = float(O[k1]), float(L[k1])
    if _is_one_word_dt(O, H, L, C, k1):
        pxc, kc = _resolve_sellable_close(O, H, L, C, k1)
        s_t1 = [_ret(pxc), dates[kc], int(kc - buy_idx)]
    elif o1 <= stop45:
        s_t1 = [_ret(o1), dates[k1], 1]
    elif l1 <= stop45:
        s_t1 = [round(-4.5 - FEE_SLIP_PCT, 3), dates[k1], 1]
    elif _is_zt_bar(H, C, k1) and (k1 + 1 < n):
        pxc, kc = _resolve_sellable_close(O, H, L, C, k1 + 1)
        s_t1 = [_ret(pxc), dates[kc], int(kc - buy_idx)]
    else:
        pxc, kc = _resolve_sellable_close(O, H, L, C, k1)
        s_t1 = [_ret(pxc), dates[kc], int(kc - buy_idx)]

    # ---------- 标杆2: S_T5 ----------
    end5 = min(buy_idx + 5, n - 1)
    tp30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    h5 = False; hp5 = 0.0; s_t5 = None
    for k in range(buy_idx + 1, end5 + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if not h5:
            if ok <= stop45:
                s_t5 = [_ret(ok), dates[k], int(k - buy_idx)]; break
            if lk <= stop45:
                s_t5 = [round(-4.5 - FEE_SLIP_PCT, 3), dates[k], int(k - buy_idx)]; break
            if hk >= tp30:
                h5 = True; hp5 = max(ok, tp30)
                if hk >= tp70:
                    s_t5 = [_ret((hp5 + max(ok, tp70)) / 2.0), dates[k], int(k - buy_idx)]; break
        else:
            if ok <= be02:
                s_t5 = [_ret((hp5 + ok) / 2.0), dates[k], int(k - buy_idx)]; break
            if lk <= be02:
                s_t5 = [_ret((hp5 + be02) / 2.0), dates[k], int(k - buy_idx)]; break
            if hk >= tp70:
                s_t5 = [_ret((hp5 + tp70) / 2.0), dates[k], int(k - buy_idx)]; break
        if (not h5) and k == buy_idx + 1 and (not _is_zt_bar(H, C, k)):
            day_avg = (ok + hk + lk + ck) / 4.0
            if ck <= entry * 0.980 and ck < day_avg:
                pxc, kc = _resolve_sellable_close(O, H, L, C, k)
                s_t5 = [_ret(pxc), dates[kc], int(kc - buy_idx)]; break
        if k == end5 and (not _is_zt_bar(H, C, k)):
            pxc, kc = _resolve_sellable_close(O, H, L, C, k)
            s_t5 = [_ret(((hp5 + pxc) / 2.0) if h5 else pxc), dates[kc], int(kc - buy_idx)]; break
    if s_t5 is None:
        pxc, kc = _resolve_sellable_close(O, H, L, C, end5)
        s_t5 = [_ret(((hp5 + pxc) / 2.0) if h5 else pxc), dates[kc], int(kc - buy_idx)]

    return {
        "d1_ma5": d1_res, "d2_split": d2_res, "d3_trail": d3_res,
        "d4_bbi": d4_res, "s_t1": s_t1, "s_t5": s_t5,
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

    n = int(s["n"])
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

    s1_events, f05_events = [], []

    # 1) 🏆 瘦身三核王牌（LOW_QI / TU_6L / DI_TO_QI）× 全谱系动态买点扫描 × 6套动态/固定卖法
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        qi_c = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
        tu_c = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
        cand_s1 = np.where((qi_c >= 2) | (tu_c >= 2))[0]
        cand_s1 = [int(x) for x in cand_s1 if 65 <= int(x) < n - 3]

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

            sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            d1_str = dates[i + 1]
            dow0 = int(datetime.date.fromisoformat(d_str).weekday())
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
            win_v = round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1)
            turn_v = round(float(s["turn"][i]) if not np.isnan(s["turn"][i]) else 4.0, 2)
            is_prime = 1 if (win_v <= 65.0 or turn_v <= 5.0) else 0

            # 买法 A：T0 当天形态达标即买
            ex_a = sim_dynamic_vs_fixed_exits(s, dates, buy_idx=i, entry=ci)

            # T1 全谱系开盘与低吸扫描（不漏掉任何高开/平开/低开情况！）
            o1, h1, l1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            op1 = round((o1 / ci - 1.0) * 100.0, 2)
            low1_pct = round((l1 / ci - 1.0) * 100.0, 2)
            is_one_word_zt1 = (l1 >= zt1_px - 0.005)

            ex_b = ex_c = ex_open = None
            if not is_one_word_zt1:
                # T1 开盘直接买（用于全谱系解剖：开在 -4% ~ +6% 到底哪个区间赚钱、哪个区间绝对不能碰！）
                if o1 < zt1_px - 0.005:
                    ex_open = sim_dynamic_vs_fixed_exits(s, dates, buy_idx=i + 1, entry=o1)
                # 买法 B：T1 浅绿(-0.5%)低吸
                dip05 = round(ci * 0.995, 2)
                if (-3.0 <= op1 <= 1.0) and (l1 <= dip05 + 1e-4):
                    ex_b = sim_dynamic_vs_fixed_exits(s, dates, buy_idx=i + 1, entry=min(o1, dip05))
                # 买法 C：全天双向（回踩浅绿低吸 OR 强势突破昨高确认买）
                if ex_b is not None:
                    ex_c = ex_b
                else:
                    brk_px = round(float(H[i]) * 1.003, 2)
                    if (-2.0 <= op1 <= 3.5) and (brk_px < zt1_px - 0.005) and (h1 >= brk_px):
                        ex_c = sim_dynamic_vs_fixed_exits(s, dates, buy_idx=i + 1, entry=max(o1, brk_px))

            s1_events.append({
                "sd": d_str, "ed1": d1_str, "c": code, "eng": eng_name,
                "sc": round(float(r_kw.get("v156_score") or r_kw["score"]), 1),
                "g3": g3_ok, "dow0": dow0, "dow1": dow1,
                "op1": op1, "lo1": low1_pct, "ow_zt1": 1 if is_one_word_zt1 else 0,
                "win": win_v, "turn": turn_v, "prime": is_prime,
                "ea": ex_a, "eb": ex_b, "ec": ex_c, "eo": ex_open,
            })

    # 2) 🩺 F05 反转子集（换手>6%）最后一次双盲死刑复核
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    zt_px2 = np.round(np.nan_to_num(prev_C, nan=0.0) * 1.10 + 1e-8, 2)
    is_zt2 = (C >= zt_px2 - 0.005) & (pct_arr >= 9.5)
    is_flat2 = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    prev_zt2 = np.roll(is_zt2, 1); prev_zt2[0] = False
    cand_f05 = np.where(is_zt2 & (~prev_zt2) & (~is_flat2) & (C >= min_px))[0]
    cand_f05 = [int(x) for x in cand_f05 if 130 <= int(x) < n - 3]
    c_last = float(C[-1]) if C[-1] > 0 else 1.0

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
        if float(h2["turnover_pct"]) <= 6.0:
            continue
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            continue
        op1 = (o1 / ci - 1.0) * 100.0
        dp15 = round(ci * 0.985, 2)
        if not (-3.5 <= op1 <= 1.5 and l1 <= dp15 + 1e-4):
            continue
        ex2 = sim_dynamic_vs_fixed_exits(s, dates, buy_idx=i + 1, entry=min(o1, dp15))
        if not ex2:
            continue
        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        f05_events.append({
            "sd": d_str, "ed1": dates[i + 1], "c": code, "sc": float(h2["score"]),
            "sh20": 1 if sr["above20"] else 0, "rep_m": 1 if h2.get("report_mine_blocked") else 0,
            "turn": float(h2["turnover_pct"]), "ov": float(h2["ov_ratio"]), "op1": round(op1, 2),
            "ex": ex2,
        })

    return s1_events, f05_events, daily_br, n


def run_shard(args):
    _ensure_heavy_imports()
    t_start = time.time()
    probe_all_links_fast()
    idx_map, idx_info, peer_maps, sh_reg, z1000_reg = build_index_and_peers_6y()
    if not idx_info:
        raise RuntimeError("上证指数拉取失败")

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_list = [
        q for _, q in sorted(quotes.items())
        if ("ST" not in str(q.get("name", "")).upper())
        and (not str(q.get("name", "")).upper().startswith("S"))
        and ("退" not in str(q.get("name", "")))
        and float(q.get("float_mv") or 0.0) >= 15.0
    ]
    shard_stocks = [q for idx_q, q in enumerate(valid_list) if idx_q % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_stocks = shard_stocks[:args.max_stocks]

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

    s1_all, f05_all = [], []
    br_acc = defaultdict(lambda: [0, 0, 0, 0])
    bars_ok = 0
    n_cpu = min(max(1, os.cpu_count() or 2), 4, max(1, len(fetched_tasks)))
    if n_cpu > 1 and len(fetched_tasks) >= 8:
        with ProcessPoolExecutor(
            max_workers=n_cpu, initializer=_init_worker,
            initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
        ) as pex:
            for s1_e, f05_e, d_br, nb in pex.map(_compute_stock_worker, fetched_tasks, chunksize=4):
                if nb > 0:
                    bars_ok += 1
                if s1_e:
                    s1_all.extend(s1_e)
                if f05_e:
                    f05_all.extend(f05_e)
                for dk, tup in d_br.items():
                    b = br_acc[dk]
                    b[0] += int(tup[0]); b[1] += int(tup[1]); b[2] += int(tup[2]); b[3] += int(tup[3])
    else:
        _init_worker(idx_map, peer_maps, sh_reg, z1000_reg)
        for task in fetched_tasks:
            s1_e, f05_e, d_br, nb = _compute_stock_worker(task)
            if nb > 0:
                bars_ok += 1
            if s1_e:
                s1_all.extend(s1_e)
            if f05_e:
                f05_all.extend(f05_e)
            for dk, tup in d_br.items():
                b = br_acc[dk]
                b[0] += int(tup[0]); b[1] += int(tup[1]); b[2] += int(tup[2]); b[3] += int(tup[3])

    tot_sec = time.time() - t_start
    print(f"✅ 分片 {args.shard_idx+1}/{args.shard_total} 完成 ({tot_sec:.1f}s) | 三核:{len(s1_all)} F05:{len(f05_all)}", flush=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json"), "w", encoding="utf-8") as f:
        json.dump({
            "version": "V21.2_DYNAMIC_ENTRY_EXIT", "total_universe": int(len(valid_list)), "ok_stocks": int(bars_ok),
            "trade_date": idx_info["date"], "timing": {"total_sec": round(tot_sec, 1)},
            "s1_events": s1_all, "f05_events": f05_all, "daily_breadth": dict(br_acc),
        }, f, ensure_ascii=False, default=_json_default)


# ==================== 纯标库极速汇总器（--merge） ====================
def _calc_stats(tuples):
    n = len(tuples)
    if n == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "min": 0.0, "hd": 0.0, "big_win": 0.0, "big_loss": 0.0}
    rets = [x[0] for x in tuples]
    hds = [x[1] for x in tuples]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    sw, sl = sum(wins), abs(sum(losses))
    pf = round(sw / sl, 2) if sl > 1e-6 else (9.99 if sw > 0 else 0.0)
    return {
        "n": n, "win": round(len(wins) / n * 100.0, 1),
        "avg": round(sum(rets) / n, 3), "pf": pf, "min": round(min(rets), 2),
        "hd": round(sum(hds) / n, 1),
        "big_win": round(sum(1 for r in rets if r >= 8.0) / n * 100.0, 1),
        "big_loss": round(sum(1 for r in rets if r <= -3.5) / n * 100.0, 1),
    }


def _sim_account_curve(trades, max_slots=3, default_w=0.333):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "hd": 0.0, "end_rmb": 100000, "by_year": {}}
    by_ed = defaultdict(list)
    all_dates = set()
    for t in trades:
        if t["ed"] and t["xd"] and t["xd"] >= t["ed"]:
            by_ed[t["ed"]].append(t)
            all_dates.add(t["ed"]); all_dates.add(t["xd"])
    sorted_dates = sorted(all_dates)
    if not sorted_dates:
        return {"n": 0, "tot_ret": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "hd": 0.0, "end_rmb": 100000, "by_year": {}}

    eq = peak = 1.0
    max_dd = 0.0
    active, filled = [], []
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
                filled.append((pos["ret"], pos["hd"]))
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

        used_w = sum(p["w"] for p in active)
        free_slots = max_slots - len(active)
        if free_slots > 0 and d in by_ed:
            held = {p["c"] for p in active}
            for cand in sorted(by_ed[d], key=lambda x: x["sc"], reverse=True):
                if free_slots <= 0:
                    break
                if cand["c"] in held:
                    continue
                w_req = float(cand.get("w", default_w))
                w_use = min(w_req, max(0.0, 1.0 - used_w))
                if w_use < 0.05:
                    continue
                active.append({"xd": cand["xd"], "alloc": eq * w_use, "w": w_use, "ret": cand["ret"], "hd": cand["hd"], "c": cand["c"]})
                held.add(cand["c"]); used_w += w_use; yr_cnt[yr] += 1; free_slots -= 1

    for pos in active:
        eq += pos["alloc"] * (pos["ret"] / 100.0)
        filled.append((pos["ret"], pos["hd"]))
    yr_e[sorted_dates[-1][:4]] = eq

    tot_ret = round((eq - 1.0) * 100.0, 1)
    years_span = max(1.0, (int(sorted_dates[-1][:4]) - int(sorted_dates[0][:4])) + 0.9)
    cagr = round(((max(eq, 0.01) ** (1.0 / years_span)) - 1.0) * 100.0, 1)
    st = _calc_stats(filled)
    by_year = {
        yr: {"ret": round((yr_e.get(yr, yr_s[yr]) / max(yr_s[yr], 1e-6) - 1.0) * 100.0, 1),
             "mdd": round(yr_mdd.get(yr, 0.0), 1), "cnt": yr_cnt.get(yr, 0)}
        for yr in sorted(yr_s.keys())
    }
    return {
        "n": st["n"], "tot_ret": tot_ret, "cagr": cagr, "max_dd": round(max_dd, 1),
        "calmar": round(cagr / max(max_dd, 0.5), 2), "win": st["win"], "pf": st["pf"],
        "hd": st["hd"], "end_rmb": round(100000.0 * eq), "by_year": by_year,
    }


def merge_and_generate_txt():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未在 {OUT_DIR} 下找到分片文件")

    s1_all, f05_all = [], []
    br_tot = defaultdict(lambda: [0, 0, 0, 0])
    ok_stocks = total_uni = 0
    max_sec = 0.0
    t_end_d = ""

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        s1_all.extend(d.get("s1_events") or [])
        f05_all.extend(d.get("f05_events") or [])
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

    def _s1_macro(ev):
        sd = ev["sd"]
        ur = up_map.get(sd, 50.0)
        return bool(ev["g3"] == 1 and ur >= 45.0 and ma3_map.get(sd, ur) >= 45.0)

    def _f05_ok(ev):
        sd = ev["sd"]
        ur = up_map.get(sd, 50.0)
        return bool(ev["sh20"] == 1 and ev["rep_m"] == 0 and ur >= 45.0 and ma3_map.get(sd, ur) >= 45.0 and dt_map.get(sd, 0) < 25)

    # 合规三核全量池（严格买日≠周五）
    pool_all_t1 = [e for e in s1_all if _s1_macro(e) and e["dow1"] != 4]
    pool_a = [e for e in s1_all if _s1_macro(e) and e["dow0"] != 4 and e["ea"]]
    pool_b = [e for e in pool_all_t1 if e["eb"]]
    pool_c = [e for e in pool_all_t1 if e["ec"]]

    exit_defs = [
        ("D1·五日线趋势一直拿(破5日/红牌/速砍走)", "d1_ma5"),
        ("D2·+3.5%卖半+余半保本顺5日线一直拿", "d2_split"),
        ("D3·阶梯移动锁利(+3.5%保本/+7%锁5%/回撤4%)", "d3_trail"),
        ("D4·四联图生命线(BBI)+破雷落红牌托管", "d4_bbi"),
        ("对照1·超短T+1次日收盘(涨停延1天+-4.5%损)", "s_t1"),
        ("对照2·原版卖7+T+1速砍·T+5闭环", "s_t5"),
    ]

    def _fmt(nm, st):
        return (
            f"  {nm:<44s} | 笔:{st['n']:>3d} | 胜:{st['win']:>5.1f}% | 均:{st['avg']:>+6.3f}% | "
            f"PF:{st['pf']:>4.2f} | 均持:{st['hd']:>4.1f}天 | 大肉>=8%:{st['big_win']:>4.1f}% | 大亏:{st['big_loss']:>4.1f}% | 极亏:{st['min']:>+6.2f}%"
        )

    def _fmt_oo(nm, evs, ek, k):
        s_in = _calc_stats([(e[ek][k][0], e[ek][k][2]) for e in evs if e["sd"] <= "2023-12-31"])
        s_out = _calc_stats([(e[ek][k][0], e[ek][k][2]) for e in evs if e["sd"] >= "2024-01-01"])
        ok = (s_in["avg"] >= 0.5 and s_out["avg"] >= 0.5 and s_in["pf"] >= 2.0 and s_out["pf"] >= 2.0)
        tag = "👑双盲封神" if (ok and s_in["pf"] >= 3.0 and s_out["pf"] >= 3.0) else ("✅双盲通过" if ok else ("🟡偏弱" if (s_in["avg"] > 0 and s_out["avg"] > 0) else "❌淘汰"))
        return (
            f"  {nm:<40s} | 21~23内:{s_in['n']:>3d}笔 胜{s_in['win']:>4.1f}% 均{s_in['avg']:>+5.2f}% PF{s_in['pf']:>4.2f} "
            f"| 24~26外:{s_out['n']:>3d}笔 胜{s_out['win']:>4.1f}% 均{s_out['avg']:>+5.2f}% PF{s_out['pf']:>4.2f} | {tag}"
        )

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 132,
        "  24人顶级实战投研委员会 · V21.2「动态分级买点全谱系 × 走好一直拿、走坏一秒不留」6年终极定版报告",
        "=" * 132,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ {t_end_d} | 覆盖主板: {ok_stocks}/{total_uni}只 | 最慢分片: {max_sec:.1f}s",
        f"合规范本统计: 瘦身三核暖盘总信号 {len(pool_all_t1)} 只 | 其中踩进浅绿-0.5%: {len(pool_b)} 只({len(pool_b)/max(len(pool_all_t1),1)*100:.1f}%) | 没踩绿错过的: {len(pool_all_t1)-len(pool_b)} 只",
        "",
    ]

    # ==================== 【一、🎯 动态分级买点全谱系扫描（精准划出：最香重仓区 / 可碰防踏空区 / 绝对禁区！）】 ====================
    lines.append("-" * 132)
    lines.append("【一、🎯 动态分级买点全谱系扫描（T1所有开盘区间到底哪段最香？哪段可碰不踏空？哪段绝对不能碰？·按D2卖半5日线/T+1双口径）】")
    lines.append("-" * 132)
    lines.append("  A) 按 T1 开盘直接买（不死等水下，看每个开盘区间真实能赚还是亏 · 卖法=D2卖半+余半5日线）:")
    op_bands = [
        ("区1 | 深低开 op1 < -2.0% (核按钮预警)", lambda e: e["op1"] < -2.0),
        ("区2 | 中低开 -2.0% <= op1 < -1.0%", lambda e: -2.0 <= e["op1"] < -1.0),
        ("区3 | 浅绿低开 -1.0% <= op1 <= 0.0% (黄金区)", lambda e: -1.0 <= e["op1"] <= 0.0),
        ("区4 | 温和微红 0.0% < op1 <= +1.0% (可碰区)", lambda e: 0.0 < e["op1"] <= 1.0),
        ("区5 | 中幅高开 +1.0% < op1 <= +2.5% (测防踏空)", lambda e: 1.0 < e["op1"] <= 2.5),
        ("区6 | 较高高开 +2.5% < op1 <= +4.0% (测追高线)", lambda e: 2.5 < e["op1"] <= 4.0),
        ("区7 | 暴涨高开 op1 > +4.0% (绝对禁区测试)", lambda e: e["op1"] > 4.0),
    ]
    for lbl, fn in op_bands:
        sub = [e for e in pool_all_t1 if e["eo"] and fn(e)]
        st_d2 = _calc_stats([(e["eo"]["d2_split"][0], e["eo"]["d2_split"][2]) for e in sub])
        st_t1 = _calc_stats([(e["eo"]["s_t1"][0], e["eo"]["s_t1"][2]) for e in sub])
        tag = "🟢最香重仓" if (st_d2["n"] >= 8 and st_d2["avg"] >= 1.5 and st_d2["pf"] >= 2.5) else ("🟡可碰轻仓" if (st_d2["n"] >= 5 and st_d2["avg"] >= 0.4 and st_d2["pf"] >= 1.3) else ("🔴绝对禁区" if st_d2["n"] >= 5 else "样本极少"))
        lines.append(_fmt(lbl, st_d2) + f" | T+1均:{st_t1['avg']:>+5.2f}% | {tag}")

    lines.append("  B) 对比：同一批“没踩到 -0.5% 水下”的错过票（全天最低价 > -0.5%），直接开盘买到底赚不赚？")
    missed_t1 = [e for e in pool_all_t1 if e["eo"] and (e["eb"] is None) and e["ow_zt1"] == 0]
    for lbl, fn in [
        ("错过票·全部(未踩-0.5%且非一字板)", lambda e: True),
        ("错过票·仅温和红开(0% < op1 <= +2.0%)", lambda e: 0.0 < e["op1"] <= 2.0),
        ("错过票·中幅高开(+2.0% < op1 <= +4.0%)", lambda e: 2.0 < e["op1"] <= 4.0),
        ("错过票·爆高开(op1 > +4.0%)", lambda e: e["op1"] > 4.0),
    ]:
        sub = [e for e in missed_t1 if fn(e)]
        lines.append(_fmt("    " + lbl, _calc_stats([(e["eo"]["d2_split"][0], e["eo"]["d2_split"][2]) for e in sub])))
    lines.append("")

    # ==================== 【二、3套全天买法 × 6套动态/固定卖法对比】 ====================
    for sec_title, pool, ek in [
        ("【二、买法B：T1全天踩浅绿(-0.5%)低吸 × 4套「走好一直拿·走坏秒砍」vs 2套死天数标杆】", pool_b, "eb"),
        ("【三、买法C：T1全天双向触发(踩浅绿低吸 OR 放量破昨高确认买) × 6套卖法对比】", pool_c, "ec"),
        ("【四、买法A：T0当天形态达标即买(不等次日) × 6套卖法对比】", pool_a, "ea"),
    ]:
        lines.append("-" * 132)
        lines.append(sec_title)
        lines.append("-" * 132)
        for nm, k in exit_defs:
            lines.append(_fmt(nm, _calc_stats([(e[ek][k][0], e[ek][k][2]) for e in pool])))
        lines.append("")

    # ==================== 【五、样本内(21~23) vs 样本外(24~26) 双盲考核】 ====================
    lines.append("-" * 132)
    lines.append("【五、⚖️ 2021~2023 熊震市 vs 2024~2026 震荡牛 双盲反过拟合硬考核】")
    lines.append("-" * 132)
    for nm, k in exit_defs:
        lines.append(_fmt_oo("买法B(低吸) + " + nm, pool_b, "eb", k))
    for nm, k in [("D2·+3.5%卖半+余半5日线", "d2_split"), ("D3·阶梯移动锁利", "d3_trail"), ("对照2·卖7速砍T5", "s_t5")]:
        lines.append(_fmt_oo("买法C(全天双向) + " + nm, pool_c, "ec", k))
    lines.append("")

    # ==================== 【六、💰 真实 ¥100,000 复利账户终极决战（死等低吸 vs 动态分级防踏空！）】 ====================
    lines.append("-" * 132)
    lines.append("【六、💰 真实 ¥100,000 复利账户 6 年大决战（含“动态分级防踏空买法”实盘仿真与逐年盈亏回撤）】")
    lines.append("-" * 132)

    def _mk_tr(pool, ek, k, ed_field, base_w=0.333):
        return [{
            "ed": e[ed_field], "xd": e[ek][k][1], "ret": e[ek][k][0],
            "hd": e[ek][k][2], "sc": e["sc"], "c": e["c"], "w": base_w,
        } for e in pool]

    def _mk_dynamic_ladder_tr(k, high_cap=2.0, w_dip=0.50, w_chase=0.25):
        """
        动态分级防踏空买法（绝不一棒子打死）：
        - 🟢 黄金区：踩到浅绿(-0.5%) -> 给重仓 w_dip (如50%)
        - 🟡 温和防踏空区：没踩绿但开在 0%~+high_cap% -> 开盘直接上车，给轻中仓 w_chase (如25%)
        - 🔴 绝对禁区：深低开<-2% 或 高开>+high_cap% -> 0仓绝不碰！
        """
        out = []
        for e in pool_all_t1:
            if e["eb"] and e["op1"] >= -2.0:
                out.append({
                    "ed": e["ed1"], "xd": e["eb"][k][1], "ret": e["eb"][k][0],
                    "hd": e["eb"][k][2], "sc": e["sc"] + 15.0, "c": e["c"], "w": w_dip,
                })
            elif (e["eb"] is None) and e["eo"] and (0.0 < e["op1"] <= high_cap):
                out.append({
                    "ed": e["ed1"], "xd": e["eo"][k][1], "ret": e["eo"][k][0],
                    "hd": e["eo"][k][2], "sc": e["sc"], "c": e["c"], "w": w_chase,
                })
        return out

    acc_cases = [
        ("账户1 | 死等浅绿低吸 + D1(五日线一直拿)       [3槽×33%]", _mk_tr(pool_b, "eb", "d1_ma5", "ed1", 0.333), 3, 0.333),
        ("账户2 | 死等浅绿低吸 + D2(卖半+余半5日线)     [3槽×33%]", _mk_tr(pool_b, "eb", "d2_split", "ed1", 0.333), 3, 0.333),
        ("账户3 | 死等浅绿低吸 + D3(阶梯移动锁利)       [3槽×33%]", _mk_tr(pool_b, "eb", "d3_trail", "ed1", 0.333), 3, 0.333),
        ("账户4 | 死等浅绿低吸 + D4(四联图生命线+红牌)  [3槽×33%]", _mk_tr(pool_b, "eb", "d4_bbi", "ed1", 0.333), 3, 0.333),
        ("账户5 | 死等浅绿低吸 + D2(卖半+余半5日线)     [2槽×50%]", _mk_tr(pool_b, "eb", "d2_split", "ed1", 0.50), 2, 0.50),
        ("账户6 | 死等浅绿低吸 + D3(阶梯移动锁利)       [2槽×50%]", _mk_tr(pool_b, "eb", "d3_trail", "ed1", 0.50), 2, 0.50),
        ("账户7 | 买法C(全天双向) + D2(卖半+余半5日线)  [3槽×33%]", _mk_tr(pool_c, "ec", "d2_split", "ed1", 0.333), 3, 0.333),
        ("账户8 | 买法A(T0达标即买)+ D2(卖半+余半5日线) [3槽×33%]", _mk_tr(pool_a, "ea", "d2_split", "sd", 0.333), 3, 0.333),
        ("标杆1 | 死等浅绿低吸 + 超短T+1收盘(涨停延1天) [2槽×50%]", _mk_tr(pool_b, "eb", "s_t1", "ed1", 0.50), 2, 0.50),
        ("标杆2 | 死等浅绿低吸 + 原版卖7+速砍·T+5       [2槽×50%]", _mk_tr(pool_b, "eb", "s_t5", "ed1", 0.50), 2, 0.50),
        ("🌟动态1| 动态分级防踏空(绿吸50%/微红<=2%买25%)+D2卖半5日线", _mk_dynamic_ladder_tr("d2_split", 2.0, 0.50, 0.25), 3, 0.50),
        ("🌟动态2| 动态分级防踏空(绿吸50%/微红<=2%买25%)+D3阶梯锁利", _mk_dynamic_ladder_tr("d3_trail", 2.0, 0.50, 0.25), 3, 0.50),
        ("🌟动态3| 动态分级防踏空(绿吸50%/微红<=2%买25%)+超短T+1", _mk_dynamic_ladder_tr("s_t1", 2.0, 0.50, 0.25), 3, 0.50),
        ("🌟动态4| 动态分级防踏空(绿吸50%/微红<=3%买25%)+D2卖半5日线", _mk_dynamic_ladder_tr("d2_split", 3.0, 0.50, 0.25), 3, 0.50),
    ]
    summary_short = [f"V21.2 动态分级买点×走好一直拿/走坏秒砍 6年报告 ({now_bj} | {ok_stocks}只主板 | {max_sec:.1f}s)", "-" * 96]
    for title, tlist, slots, bw in acc_cases:
        ra = _sim_account_curve(tlist, max_slots=slots, default_w=bw)
        lines.append(
            f"{title}\n"
            f"  ▶ 6年总收益: {ra['tot_ret']:>+6.1f}% (期末 ¥{ra['end_rmb']:,}) | 年化CAGR: {ra['cagr']:>+5.1f}% | "
            f"最大回撤: -{ra['max_dd']:.1f}% | 卡玛比: {ra['calmar']:.2f} | 成交:{ra['n']}笔 | 胜率:{ra['win']:.1f}% | PF:{ra['pf']:.2f} | 均持:{ra['hd']}天"
        )
        summary_short.append(f"- {title}: 6年{ra['tot_ret']:+.1f}% | 年化{ra['cagr']:+.1f}% | 回撤-{ra['max_dd']:.1f}% | 胜率{ra['win']:.1f}% | PF {ra['pf']:.2f}")
        yr_str = " | ".join(f"{yr}年:{yd['ret']:+5.1f}%(回撤-{yd['mdd']:.1f}%/{yd['cnt']}笔)" for yr, yd in sorted(ra["by_year"].items()))
        if yr_str:
            lines.append("    逐年明细: " + yr_str)
    lines.append("")

    # ==================== 【七、⚰️ F05 反转子集最后 3 行死刑复核】 ====================
    lines.append("-" * 132)
    lines.append("【七、⚰️ F05 首板反转子集(换手>6%)配动态卖法最后一次双盲死刑复核（不达标立刻连根切除瘦身！）】")
    lines.append("-" * 132)
    f05_ok = [e for e in f05_all if _f05_ok(e)]
    for nm, evs, k in [
        ("F05反转(换手>6%+压顶<=5%) + D2卖半5日线", [e for e in f05_ok if e["ov"] <= 5.0], "d2_split"),
        ("F05反转(换手>6%+T1微低开) + D2卖半5日线", [e for e in f05_ok if -1.5 <= e["op1"] < 0.0], "d2_split"),
        ("F05反转(换手>10%分歧板)   + D3阶梯锁利", [e for e in f05_ok if e["turn"] > 10.0], "d3_trail"),
    ]:
        lines.append(_fmt_oo(nm, evs, "ex", k))
    lines.append("=" * 132)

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
                f.write("### 🎯 V21.2 动态分级买点 × 走好一直拿/走坏秒砍 6年终极报告\n\n```text\n")
                f.write(report_txt)
                f.write("```\n")
        except Exception:
            pass
    print(report_txt, flush=True)


def main():
    parser = argparse.ArgumentParser(description="V21.2 动态分级买点×动态卖法6年终极赛马")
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