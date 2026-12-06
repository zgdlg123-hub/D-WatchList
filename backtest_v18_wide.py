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


def sim_t0_and_t1_exits(s, dates, buy_idx: int, entry: float):
    """
    严格零水分 A 股 T+1 极速因果撮合器（双边扣 0.25% 摩擦 · 跌停锁死顺延 · 涨停豁免卖出）：
    返回紧凑 dict：
      - op1 : 次日开盘涨跌幅(%)（衡量隔夜溢价）
      - hi1 : 次日盘中最高冲高(%)（衡量次日冲高给肉率）
      - t1c : [ret, hd, ed] 超短 T+1 次日收盘卖（涨停延1天，-4.5%硬损）
      - d2  : [ret, hd, ed] 👑 D2 走好一直拿(+3.5%卖半+余半保本顺5日线) · 走坏一秒不留(-4.5%损/次日-2%压均价/破5日线/亮破雷落红牌)
      - s7  : [ret, hd, ed] 卖7+次日速砍·T+5闭环标杆
    """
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
    split_s7 = round(entry * 1.030, 2)
    be_px = round(entry * 1.002, 2)
    tp7_px = round(entry * 1.070, 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    # 1) 次日开盘溢价 & 盘中最高冲高（不扣摩擦的裸涨幅，用于直观评估“第二天涨得好不好”）
    k1 = buy_idx + 1
    op1_pct = round((float(O[k1]) / entry - 1.0) * 100.0, 2)
    hi1_pct = round((float(H[k1]) / entry - 1.0) * 100.0, 2)

    # 2) 超短 T+1 次日收盘（涨停延1天，-4.5%硬损）
    t1c_res = None
    for step in range(1, 4):
        k = buy_idx + step
        if k >= n:
            break
        ok, lk, ck = float(O[k]), float(L[k]), float(C[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= stop_px:
            t1c_res = [_ret(ok), step, dates[k]]; break
        if lk <= stop_px and not _is_close_dt(C, L, k):
            t1c_res = [_ret(stop_px), step, dates[k]]; break
        if _is_zt_bar(H, C, k) and step < 3:
            continue
        sp, sk = _resolve_sellable_close(O, H, L, C, k)
        t1c_res = [_ret(sp), sk - buy_idx, dates[sk]]; break
    if t1c_res is None:
        sp, sk = _resolve_sellable_close(O, H, L, C, min(buy_idx + 1, n - 1))
        t1c_res = [_ret(sp), sk - buy_idx, dates[sk]]

    # 3) D2 动态状态机：+3.5%先卖半落袋 + 余半保本顺5日线一直拿，走坏一秒不留
    d2_half = False
    d2_r1 = 0.0
    d2_res = None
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
            d2_res = [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, step, dates[k]]; break
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            r_now = _ret(cur_stop)
            d2_res = [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, step, dates[k]]; break
        if (not d2_half) and hk >= split_d2:
            d2_half = True
            d2_r1 = _ret(max(ok, split_d2))
            if lk <= be_px and ok < split_d2 and not _is_close_dt(C, L, k):
                d2_res = [round(0.5 * d2_r1 + 0.5 * _ret(be_px), 3), step, dates[k]]; break
        if is_zt:
            continue
        if step == 1 and (not d2_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            d2_res = [_ret(sp), sk - buy_idx, dates[sk]]; break
        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        if (m5 > 0 and ck < m5 * 0.998) or bool(bad_red[k]) or step == 30:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            r_now = _ret(sp)
            d2_res = [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, sk - buy_idx, dates[sk]]; break
    if d2_res is None:
        sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
        r_now = _ret(sp)
        d2_res = [round(0.5 * d2_r1 + 0.5 * r_now, 3) if d2_half else r_now, sk - buy_idx, dates[sk]]

    # 4) 卖7 + T+1速砍 · T+5 闭环标杆
    s7_half = False
    s7_r1 = 0.0
    s7_res = None
    for step in range(1, 6):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        cur_stop = be_px if s7_half else stop_px
        if ok <= cur_stop:
            r_now = _ret(ok)
            s7_res = [round(0.5 * s7_r1 + 0.5 * r_now, 3) if s7_half else r_now, step, dates[k]]; break
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            r_now = _ret(cur_stop)
            s7_res = [round(0.5 * s7_r1 + 0.5 * r_now, 3) if s7_half else r_now, step, dates[k]]; break
        if (not s7_half) and hk >= split_s7:
            s7_half = True
            s7_r1 = _ret(max(ok, split_s7))
        if s7_half and hk >= tp7_px and not is_zt:
            s7_res = [round(0.5 * s7_r1 + 0.5 * _ret(max(ok, tp7_px)), 3), step, dates[k]]; break
        if is_zt:
            continue
        if step == 1 and (not s7_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            s7_res = [_ret(sp), sk - buy_idx, dates[sk]]; break
        if step == 5:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            r_now = _ret(sp)
            s7_res = [round(0.5 * s7_r1 + 0.5 * r_now, 3) if s7_half else r_now, sk - buy_idx, dates[sk]]; break
    if s7_res is None:
        sp, sk = _resolve_sellable_close(O, H, L, C, min(buy_idx + 5, n - 1))
        r_now = _ret(sp)
        s7_res = [round(0.5 * s7_r1 + 0.5 * r_now, 3) if s7_half else r_now, sk - buy_idx, dates[sk]]

    return {"op1": op1_pct, "hi1": hi1_pct, "t1c": t1c_res, "d2": d2_res, "s7": s7_res}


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

    # 全关键词三图位掩码（bit0=1主图, bit1=2资金, bit2=4雷达 -> 7=3图全亮！）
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

    # 覆盖全部可能：任一主攻词(启/突/攻)无压制1图及以上 + 任一关键词2图及以上 + 任意多词总亮>=2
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

        # T0 当天尾盘收盘买撮合
        ex_t0 = sim_t0_and_t1_exits(s, dates, buy_idx=i, entry=ci)
        if ex_t0 is None:
            continue

        # 精确检验是否命中现行 V21.4 精简三核王牌
        r_kw = v98.eval_engine_keyword(
            s, i, (True, True, False, False),
            is_loss=is_loss, is_low_val=is_low_val, mv=mv_today,
        )
        eng_v21 = r_kw["pool"] if (r_kw.get("passed") and r_kw.get("pool") in ("LOW_QI", "TU_6L", "DI_TO_QI")) else ""

        # 同批股票同步算 T1 动态买带(-1.0%~+1.0%)配 D2，做 1对1 公平对决！
        o1, h1, l1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        op1 = round((o1 / ci - 1.0) * 100.0, 2)
        t1d_d2 = None
        if l1 < zt1_px - 0.005 and (-1.0 <= op1 <= 1.0):
            dip05 = round(ci * 0.995, 2)
            fill_px = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
            ex_t1 = sim_t0_and_t1_exits(s, dates, buy_idx=i + 1, entry=fill_px)
            if ex_t1 is not None:
                t1d_d2 = ex_t1["d2"]

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        d1_str = dates[i + 1]
        dow0 = int(datetime.date.fromisoformat(d_str).weekday())
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
        prev_di2 = 1 if (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2) else 0

        pct0 = round(float(pct_arr[i]) if not np.isnan(pct_arr[i]) else 0.0, 2)
        vr5_v = round(float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.0, 2)
        win_v = round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1)
        turn_v = round(float(s["turn"][i]) if not np.isnan(s["turn"][i]) else 4.0, 2)
        scr_v = round(float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 15.0, 1)
        hd_v = round(float(s["hard_dist_pct"][i]) if not np.isnan(s["hard_dist_pct"][i]) else 99.0, 1)
        vcp_ok = 1 if (bool(s["vcp_coil"][i]) or bool(s["vcp_tight"][i])) else 0
        sc_v = round(float(r_kw.get("v156_score") or 50.0), 1) if eng_v21 else round(50.0 + float(tot_c[i]) * 5.0 - scr_v * 0.5, 1)

        events.append({
            "sd": d_str, "ed1": d1_str, "c": code, "eng": eng_v21, "sc": sc_v,
            "g3": g3_ok, "dow0": dow0, "dow1": dow1,
            "q": int(qm[i]), "t": int(tm[i]), "g": int(gm[i]),
            "u": int(um[i]), "x": int(xm[i]), "b": int(bm[i]),
            "pd": prev_di2, "ln": int(s["lights"][i]), "bp": 1 if bool(bp_arr[i]) else 0,
            "p0": pct0, "vr": vr5_v, "win": win_v, "tn": turn_v, "scr": scr_v, "hd": hd_v, "vcp": vcp_ok,
            "op1": ex_t0["op1"], "hi1": ex_t0["hi1"],
            "t1c": ex_t0["t1c"], "d2": ex_t0["d2"], "s7": ex_t0["s7"], "t1d": t1d_d2,
        })

    return events, daily_br, n


def run_shard(args):
    _ensure_heavy_imports()
    t0 = time.time()
    probe_all_links_fast()
    idx_map, peer_maps, sh_reg, z1000_reg = build_index_and_peers_6y()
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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V21.5 T0全关键词细分拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 全关键词事件={len(all_ev)} | 耗时={payload['elapsed']}s (拉{dl_sec}s+算{cmp_sec}s)", flush=True)


# ==================== 纯标库极速汇总器（--merge） ====================
_BIT_CNT = [0, 1, 1, 2, 1, 2, 2, 3]


def _calc_t0_stats(evs, exit_key="d2"):
    n = len(evs)
    if n == 0:
        return {"n": 0, "op_pos": 0.0, "avg_op": 0.0, "hi3": 0.0, "hi5": 0.0, "t1_avg": 0.0, "t1_pf": 0.0, "win": 0.0, "avg": 0.0, "pf": 0.0, "big_w": 0.0, "big_l": 0.0, "min_r": 0.0, "hd": 0.0}
    op_pos = sum(1 for e in evs if e["op1"] > 0.0) / n * 100.0
    avg_op = sum(e["op1"] for e in evs) / n
    hi3 = sum(1 for e in evs if e["hi1"] >= 3.0) / n * 100.0
    hi5 = sum(1 for e in evs if e["hi1"] >= 5.0) / n * 100.0

    # T+1 收盘口径
    t1_rets = [e["t1c"][0] for e in evs if e.get("t1c")]
    t1_avg = sum(t1_rets) / len(t1_rets) if t1_rets else 0.0
    t1_gp = sum(r for r in t1_rets if r > 0)
    t1_gl = abs(sum(r for r in t1_rets if r < 0))
    t1_pf = (t1_gp / t1_gl) if t1_gl > 1e-6 else (99.0 if t1_gp > 0 else 0.0)

    # 主卖法口径（默认 D2）
    vals = [e[exit_key] for e in evs if e.get(exit_key)]
    if not vals:
        return {"n": 0, "op_pos": 0.0, "avg_op": 0.0, "hi3": 0.0, "hi5": 0.0, "t1_avg": 0.0, "t1_pf": 0.0, "win": 0.0, "avg": 0.0, "pf": 0.0, "big_w": 0.0, "big_l": 0.0, "min_r": 0.0, "hd": 0.0}
    rets = [v[0] for v in vals]
    hds = [v[1] for v in vals]
    m = len(rets)
    win_r = sum(1 for r in rets if r > 0) / m * 100.0
    avg_r = sum(rets) / m
    gp = sum(r for r in rets if r > 0)
    gl = abs(sum(r for r in rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    big_w = sum(1 for r in rets if r >= 8.0) / m * 100.0
    big_l = sum(1 for r in rets if r <= -3.5) / m * 100.0
    min_r = min(rets)
    avg_hd = sum(hds) / m
    return {
        "n": m, "op_pos": round(op_pos, 1), "avg_op": round(avg_op, 2),
        "hi3": round(hi3, 1), "hi5": round(hi5, 1),
        "t1_avg": round(t1_avg, 2), "t1_pf": round(min(t1_pf, 99.9), 2),
        "win": round(win_r, 1), "avg": round(avg_r, 3), "pf": round(min(pf, 99.9), 2),
        "big_w": round(big_w, 1), "big_l": round(big_l, 1), "min_r": round(min_r, 2),
        "hd": round(avg_hd, 1),
    }


def _calc_pair_stats(vals):
    if not vals:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "big_w": 0.0, "big_l": 0.0, "hd": 0.0}
    rets = [v[0] for v in vals]
    hds = [v[1] for v in vals]
    m = len(rets)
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
    """严格因果资金曲线仿真（支持每笔自定义权重，如T0底仓半仓+T1补半仓！）"""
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
    yr_start = {}
    yr_peak = {}
    yr_mdd = {}
    yr_cnt = {}
    yr_end = {}

    all_days = sorted(set(list(by_day.keys()) + [t["xd"] for t in trades]))
    for d in all_days:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = equity; yr_peak[yr] = equity; yr_mdd[yr] = 0.0; yr_cnt[yr] = 0

        still = []
        for pos in active:
            if pos["xd"] <= d:
                equity += pos["alloc"] * (pos["ret"] / 100.0)
                closed_rets.append(pos["ret"])
                closed_hds.append(pos["hd"])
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
            # 同一只股允许 T0底仓+T1补仓合并计入同一槽位，不重复占槽！
            same_code_active = [p for p in active if p["c"] == tr["c"]]
            used_cash = sum(p["alloc"] for p in active)
            free_cash = max(0.0, equity - used_cash)
            if free_cash < 1000.0:
                continue
            if not same_code_active:
                uniq_codes = len({p["c"] for p in active})
                if uniq_codes >= max_slots:
                    continue
            elif not tr.get("allow_add", False):
                continue
            w_use = float(tr.get("w", default_w))
            alloc = min(equity * w_use, free_cash)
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

    # 预计算每条事件的宏观暖盘与图数标签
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
        # T0 尾盘上升期极品特例（5条铁条件）：3~4灯启/底→启 + 无压制 + 涨幅3.6%~5.0% + 获利盘<=65% + 换手<=5.0%
        e["t0_prime5"] = 1 if (
            e["eng"] in ("LOW_QI", "DI_TO_QI")
            and (3.6 <= e["p0"] <= 5.0)
            and (e["win"] <= 65.0)
            and (e["tn"] <= 5.0)
        ) else 0

    warm_ev = [e for e in all_ev if e["warm"] == 1]
    warm_nofri_t0 = [e for e in warm_ev if e["dow0"] != 4]  # T0 当天不是周五买入
    warm_s1_t1 = [e for e in warm_ev if e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and e["dow1"] != 4]
    warm_s1_all = [e for e in warm_ev if e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI")]

    def _fmt_t0(nm, st):
        if st["n"] == 0:
            return f"  {nm:<38s} | 无样本"
        grade = (
            "👑极香大胜" if (st["n"] >= 15 and st["pf"] >= 2.8 and st["win"] >= 62.0)
            else ("🟢可做" if (st["n"] >= 15 and st["pf"] >= 2.0 and st["win"] >= 55.0)
                  else ("🟡偏弱" if (st["n"] >= 10 and st["pf"] >= 1.35)
                        else ("⚠️样本少" if st["n"] < 15 else "🔴别追")))
        )
        return (
            f"  {nm:<38s} | 笔:{st['n']:4d} | 次红开:{st['op_pos']:4.1f}%(均{st['avg_op']:+.2f}%) | "
            f"次冲>=3%:{st['hi3']:4.1f}% >=5%:{st['hi5']:4.1f}% | "
            f"T+1均:{st['t1_avg']:+.2f}%(PF{st['t1_pf']:4.2f}) | "
            f"D2胜:{st['win']:4.1f}% 均:{st['avg']:+.3f}% PF:{st['pf']:4.2f} 大肉:{st['big_w']:4.1f}% 大亏:{st['big_l']:4.1f}% | {grade}"
        )

    def _fmt_oo_t0(nm, evs):
        in_e = [e for e in evs if e["sd"] <= "2023-12-31"]
        out_e = [e for e in evs if e["sd"] >= "2024-01-01"]
        si, so, sa = _calc_t0_stats(in_e, "d2"), _calc_t0_stats(out_e, "d2"), _calc_t0_stats(evs, "d2")
        if sa["n"] == 0:
            return f"  {nm:<40s} | 无样本", 0.0, False
        ok_in = (si["n"] >= 5 and si["pf"] >= 2.0 and si["avg"] > 0.6)
        ok_out = (so["n"] >= 8 and so["pf"] >= 2.0 and so["avg"] > 0.6)
        god = (si["n"] >= 6 and so["n"] >= 10 and si["pf"] >= 2.6 and so["pf"] >= 2.6 and sa["win"] >= 60.0)
        tag = "👑双盲封神" if god else ("✅双盲通过" if (ok_in and ok_out) else ("🟡单边偏弱" if (si["n"] >= 5 and so["n"] >= 5 and si["avg"] > 0 and so["avg"] > 0) else ("⚠️样本偏少" if sa["n"] < 15 else "❌双盲淘汰")))
        si_s = f"{si['n']:3d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "  0笔"
        so_s = f"{so['n']:3d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "  0笔"
        ln = (
            f"  {nm:<40s} | 6年:{sa['n']:4d}笔 次冲>=3%:{sa['hi3']:4.1f}% D2胜{sa['win']:4.1f}% 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} | "
            f"21~23内: {si_s} | 24~26外: {so_s} | {tag}"
        )
        score = min(si.get("pf", 0.0), so.get("pf", 0.0)) * 10.0 + sa["avg"] * 5.0 + (20.0 if god else (10.0 if (ok_in and ok_out) else 0.0))
        return ln, score, (ok_in and ok_out)

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 150,
        "  24人顶级实战投研委员会 · V21.5「T0当天上车全关键词×图数×灯数×涨幅×筹码细分大胜矩阵 × 双盲打假」6年报告",
        "=" * 150,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"全主板合规关键词总事件: {len(all_ev)} 次 | 其中暖盘(G3季线+广度>=45%): {len(warm_ev)} 次 | 暖盘三核王牌: {len(warm_s1_all)} 次",
        "说明: T0买法=出信号当天尾盘(收盘价)上车(双边扣0.25%摩擦,A股T+1次日起可卖,跌停顺延,涨停豁免); D2=+3.5%卖半+余半保本顺5日线(走坏秒砍)",
        "",
    ]

    # ==================== 【一、单个关键词 × 命中几张图（1图 / 2图 / 3图全亮）T0当天买全统计】 ====================
    lines.append("-" * 150)
    lines.append("【一、🎯 单个关键词 × 命中几张图（1图 / 2图 / 3图满血共振）T0 当天尾盘买全统计 · 全样本 vs 暖盘总闸】")
    lines.append("-" * 150)
    kw_specs = [
        ("纯启(无近底) · 1图独亮(~压制)", lambda e: e["qc"] == 1 and e["pd"] == 0 and e["bp"] == 0),
        ("纯启(无近底) · 2图共振(~压制)", lambda e: e["qc"] == 2 and e["pd"] == 0 and e["bp"] == 0),
        ("纯启(无近底) · 3图满血(~压制)", lambda e: e["qc"] == 3 and e["pd"] == 0 and e["bp"] == 0),
        ("底→启(近5日底接力) · 2图共振(~压制)", lambda e: e["qc"] == 2 and e["pd"] == 1 and e["bp"] == 0),
        ("底→启(近5日底接力) · 3图满血(~压制)", lambda e: e["qc"] == 3 and e["pd"] == 1 and e["bp"] == 0),
        ("突 · 1图独亮(~压制)", lambda e: e["tc"] == 1 and e["bp"] == 0),
        ("突 · 2图共振(~压制)", lambda e: e["tc"] == 2 and e["bp"] == 0),
        ("突 · 3图满血(~压制)", lambda e: e["tc"] == 3 and e["bp"] == 0),
        ("攻 · 1图独亮(~压制)", lambda e: e["gc"] == 1 and e["bp"] == 0),
        ("攻 · 2图共振(~压制)", lambda e: e["gc"] == 2 and e["bp"] == 0),
        ("攻 · 3图满血(~压制)", lambda e: e["gc"] == 3 and e["bp"] == 0),
        ("推 · 2图共振", lambda e: e["uc"] == 2),
        ("推 · 3图满血", lambda e: e["uc"] == 3),
        ("吸 · 2图共振", lambda e: e["xc"] == 2),
        ("吸 · 3图满血", lambda e: e["xc"] == 3),
        ("底(当日探底) · 2图共振", lambda e: e["dc"] == 2),
        ("底(当日探底) · 3图满血", lambda e: e["dc"] == 3),
    ]
    lines.append("  A) 全样本(不限大盘，2021~2026穿越牛熊裸K T0当天买):")
    for nm, fn in kw_specs:
        lines.append(_fmt_t0(nm, _calc_t0_stats([e for e in all_ev if fn(e)])))
    lines.append("  B) 暖盘总闸(G3季线 + 全主板广度>=45% + 非周五T0买):")
    for nm, fn in kw_specs:
        lines.append(_fmt_t0(nm, _calc_t0_stats([e for e in warm_nofri_t0 if fn(e)])))
    lines.append("")

    # ==================== 【二、具体三图组合（主/资/雷）＋ 多关键词叠加组合全解剖】 ====================
    lines.append("-" * 150)
    lines.append("【二、🧩 具体三图组合（主图 / 资金 / 雷达）＋ 多关键词同日叠加组合全解剖（T0 当天尾盘买 · 全样本）】")
    lines.append("-" * 150)
    lines.append("  A) 核心关键词【启 / 突】精确到哪几张图亮（主图=1 / 资金=2 / 雷达=4）:")
    chart_specs = [
        ("启 · 仅主图(1图)", lambda e: e["q"] == 1 and e["bp"] == 0),
        ("启 · 仅资金(1图)", lambda e: e["q"] == 2 and e["bp"] == 0),
        ("启 · 仅雷达底启(1图)", lambda e: e["q"] == 4 and e["bp"] == 0),
        ("启 · 主图+资金(2图)", lambda e: e["q"] == 3 and e["bp"] == 0),
        ("启 · 主图+雷达(2图)", lambda e: e["q"] == 5 and e["bp"] == 0),
        ("启 · 资金+雷达(2图)", lambda e: e["q"] == 6 and e["bp"] == 0),
        ("启 · 主图+资金+雷达(3图满血)", lambda e: e["q"] == 7 and e["bp"] == 0),
        ("突 · 仅主图(1图)", lambda e: e["t"] == 1 and e["bp"] == 0),
        ("突 · 仅资金(1图)", lambda e: e["t"] == 2 and e["bp"] == 0),
        ("突 · 仅雷达(1图)", lambda e: e["t"] == 4 and e["bp"] == 0),
        ("突 · 主图+资金(2图)", lambda e: e["t"] == 3 and e["bp"] == 0),
        ("突 · 主图+雷达(2图)", lambda e: e["t"] == 5 and e["bp"] == 0),
        ("突 · 资金+雷达(2图)", lambda e: e["t"] == 6 and e["bp"] == 0),
        ("突 · 主图+资金+雷达(3图满血)", lambda e: e["t"] == 7 and e["bp"] == 0),
    ]
    for nm, fn in chart_specs:
        lines.append(_fmt_t0(nm, _calc_t0_stats([e for e in all_ev if fn(e)])))

    lines.append("  B) 当日四联图「总亮词个数」与「多关键词同日叠加」统计（到底亮几个词大胜概率最大？）:")
    combo_specs = [
        ("当日总亮 1 个主攻词", lambda e: e["tot_c"] == 1),
        ("当日总亮 2 个词", lambda e: e["tot_c"] == 2),
        ("当日总亮 3 个词", lambda e: e["tot_c"] == 3),
        ("当日总亮 4 个词", lambda e: e["tot_c"] == 4),
        ("当日总亮 >=5 个词(超级多图共振)", lambda e: e["tot_c"] >= 5),
        ("叠加 · 启(>=1) + 突(>=1) 双核同亮", lambda e: e["qc"] >= 1 and e["tc"] >= 1),
        ("叠加 · 启(>=2) + 推(>=1)", lambda e: e["qc"] >= 2 and e["uc"] >= 1),
        ("叠加 · 突(>=2) + 攻(>=1)", lambda e: e["tc"] >= 2 and e["gc"] >= 1),
        ("叠加 · 突(>=2) + 推(>=1)", lambda e: e["tc"] >= 2 and e["uc"] >= 1),
        ("叠加 · 攻(>=2) + 推(>=1)", lambda e: e["gc"] >= 2 and e["uc"] >= 1),
        ("叠加 · 底(当日>=1) + 启(>=1)", lambda e: e["dc"] >= 1 and e["qc"] >= 1),
        ("叠加 · 底(当日>=1) + 吸(>=1)", lambda e: e["dc"] >= 1 and e["xc"] >= 1),
        ("叠加 · 推(>=1) + 吸(>=1)", lambda e: e["uc"] >= 1 and e["xc"] >= 1),
    ]
    for nm, fn in combo_specs:
        lines.append(_fmt_t0(nm, _calc_t0_stats([e for e in all_ev if fn(e)])))
    lines.append("")

    # ==================== 【三、T0 当天上车“大胜因子”五维精细切片】 ====================
    lines.append("-" * 150)
    lines.append("【三、🔬 T0 当天上车“大胜因子”五维切片（在全部 2+图 启/底→启/突 信号内部，找出哪档最容易次日大涨！）】")
    lines.append("-" * 150)
    base_qt2 = [e for e in all_ev if (e["qc"] >= 2 or e["tc"] >= 2)]
    base_qt2_w = [e for e in warm_nofri_t0 if (e["qc"] >= 2 or e["tc"] >= 2)]

    slice_groups = [
        ("1) 六灯亮灯数切片 (全样本 2+图 启/突):", base_qt2, [
            ("0~2灯 (弱势底灯)", lambda e: e["ln"] <= 2),
            ("3灯 (低位刚拐头)", lambda e: e["ln"] == 3),
            ("4灯 (底部转强黄金灯)", lambda e: e["ln"] == 4),
            ("5灯 (中位多头)", lambda e: e["ln"] == 5),
            ("6灯全亮 (满血强突)", lambda e: e["ln"] == 6),
        ]),
        ("2) T0 当天涨幅区间切片 (全样本 2+图 启/突 · 测追高临界线!):", base_qt2, [
            ("T0涨幅 < 3.6%", lambda e: e["p0"] < 3.6),
            ("T0涨幅 3.6% ~ 5.0% (刚起步黄金区)", lambda e: 3.6 <= e["p0"] <= 5.0),
            ("T0涨幅 5.0% ~ 6.5% (中阳区)", lambda e: 5.0 < e["p0"] <= 6.5),
            ("T0涨幅 6.5% ~ 8.0% (大阳区)", lambda e: 6.5 < e["p0"] <= 8.0),
            ("T0涨幅 > 8.0% (逼近涨停追高区)", lambda e: e["p0"] > 8.0),
        ]),
        ("3) 量比 vr5 区间切片 (全样本 2+图 启/突):", base_qt2, [
            ("量比 < 1.1x (缩量)", lambda e: e["vr"] < 1.1),
            ("量比 1.1x ~ 1.6x (温和放量)", lambda e: 1.1 <= e["vr"] <= 1.6),
            ("量比 1.6x ~ 2.0x (标准放量)", lambda e: 1.6 < e["vr"] <= 2.0),
            ("量比 2.0x ~ 3.0x (疑似假突破区)", lambda e: 2.0 < e["vr"] < 3.0),
            ("量比 >= 3.0x (爆量强突)", lambda e: e["vr"] >= 3.0),
        ]),
        ("4) 筹码 / 换手 / 压顶 / VCP 切片 (全样本 2+图 启/突):", base_qt2, [
            ("获利盘 <= 65% (低位锁筹)", lambda e: e["win"] <= 65.0),
            ("获利盘 > 65% (高位获利盘厚)", lambda e: e["win"] > 65.0),
            ("换手率 <= 5.0% (锁筹温和)", lambda e: e["tn"] <= 5.0),
            ("换手率 5.0% ~ 8.0% (活跃分歧)", lambda e: 5.0 < e["tn"] <= 8.0),
            ("换手率 > 8.0% (高换手博弈)", lambda e: e["tn"] > 8.0),
            ("集中度 SCR <= 12.0 (极度密集)", lambda e: e["scr"] <= 12.0),
            ("集中度 SCR > 12.0", lambda e: e["scr"] > 12.0),
            ("无半年/年线压制 (~big_press)", lambda e: e["bp"] == 0),
            ("有半年/年线压制 (big_press)", lambda e: e["bp"] == 1),
            ("头顶硬压距离 >= 6% (空间开阔)", lambda e: e["hd"] >= 6.0),
            ("头顶硬压距离 < 6% (近压顶)", lambda e: e["hd"] < 6.0),
            ("VCP 缩量压紧后点火", lambda e: e["vcp"] == 1),
            ("非 VCP 普通形态", lambda e: e["vcp"] == 0),
        ]),
        ("5) 同上核心切片在「暖盘总闸(G3+广度>=45%+非周五)」下验证:", base_qt2_w, [
            ("暖盘 · 3~4灯", lambda e: 3 <= e["ln"] <= 4),
            ("暖盘 · 6灯全亮", lambda e: e["ln"] == 6),
            ("暖盘 · T0涨幅 3.6% ~ 5.0%", lambda e: 3.6 <= e["p0"] <= 5.0),
            ("暖盘 · T0涨幅 > 5.0%", lambda e: e["p0"] > 5.0),
            ("暖盘 · 获利盘<=65% 且 换手<=5%", lambda e: e["win"] <= 65.0 and e["tn"] <= 5.0),
        ]),
    ]
    for grp_title, pool_g, sub_specs in slice_groups:
        lines.append(f"  {grp_title}")
        for nm, fn in sub_specs:
            lines.append(_fmt_t0(nm, _calc_t0_stats([e for e in pool_g if fn(e)])))
    lines.append("")

    # ==================== 【四、👑 T0 当天上车“大胜金矿组合”自动排行榜 ＋ 双盲反过拟合打假】 ====================
    lines.append("-" * 150)
    lines.append("【四、👑 T0 当天尾盘买“大胜金矿组合”全排列排行 ＋ 2021~2023 熊市 vs 2024~2026 牛市双盲核验】")
    lines.append("-" * 150)
    gold_cands = [
        ("裸K·3~4灯低灯启(2+图·量1.1~2x)", all_ev, lambda e: e["eng"] == "LOW_QI"),
        ("裸K·3~4灯低灯启·3图满血全亮", all_ev, lambda e: e["eng"] == "LOW_QI" and e["qc"] == 3),
        ("裸K·3~4灯低灯启 + 涨幅3.6~5.0%", all_ev, lambda e: e["eng"] == "LOW_QI" and 3.6 <= e["p0"] <= 5.0),
        ("裸K·3~4灯低灯启 + 获利<=65% + 换手<=5%", all_ev, lambda e: e["eng"] == "LOW_QI" and e["win"] <= 65.0 and e["tn"] <= 5.0),
        ("裸K·低灯启+涨幅3.6~5%+获利<=65%+换<=5%(极品5条)", all_ev, lambda e: e["eng"] == "LOW_QI" and e["t0_prime5"] == 1),
        ("裸K·3~4灯底→启(2+图·量1.1~2x)", all_ev, lambda e: e["eng"] == "DI_TO_QI"),
        ("裸K·3~4灯底→启·3图满血全亮", all_ev, lambda e: e["eng"] == "DI_TO_QI" and e["qc"] == 3),
        ("裸K·3~4灯底→启 + 涨幅3.6~5.0%", all_ev, lambda e: e["eng"] == "DI_TO_QI" and 3.6 <= e["p0"] <= 5.0),
        ("裸K·3~4灯启/底→启·极品5条特例", all_ev, lambda e: e["t0_prime5"] == 1),
        ("裸K·3~4灯启/底→启 + SCR<=12 + 换<=5%", all_ev, lambda e: e["eng"] in ("LOW_QI", "DI_TO_QI") and e["scr"] <= 12.0 and e["tn"] <= 5.0),
        ("裸K·3~4灯启/底→启 + 空间>=6% + 获<=65%", all_ev, lambda e: e["eng"] in ("LOW_QI", "DI_TO_QI") and e["hd"] >= 6.0 and e["win"] <= 65.0),
        ("裸K·6灯强突(2+图)", all_ev, lambda e: e["eng"] == "TU_6L"),
        ("裸K·6灯强突·3图满血全亮", all_ev, lambda e: e["eng"] == "TU_6L" and e["tc"] == 3),
        ("裸K·6灯强突 + 涨幅3.8~5.2% + 换<=5%", all_ev, lambda e: e["eng"] == "TU_6L" and e["p0"] <= 5.2 and e["tn"] <= 5.0),
        ("裸K·6灯强突 + VCP缩量压紧", all_ev, lambda e: e["eng"] == "TU_6L" and e["vcp"] == 1),
        ("裸K·精简三核任意·3图满血全亮", all_ev, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and (e["qc"] == 3 or e["tc"] == 3)),
        ("裸K·精简三核任意·涨幅3.6~5.0%", all_ev, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and 3.6 <= e["p0"] <= 5.0),
        ("裸K·精简三核任意·获<=65%+换<=5%", all_ev, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and e["win"] <= 65.0 and e["tn"] <= 5.0),
        ("裸K·4灯2+图吸 + 换手<=5%", all_ev, lambda e: e["xc"] >= 2 and e["ln"] == 4 and e["tn"] <= 5.0 and e["bp"] == 0),
        ("裸K·3图满血推(>=5灯)", all_ev, lambda e: e["uc"] == 3 and e["ln"] >= 5 and e["bp"] == 0),
        ("裸K·3图满血攻(>=5灯)", all_ev, lambda e: e["gc"] == 3 and e["ln"] >= 5 and e["bp"] == 0),
        ("裸K·3图满血底(当日探底)", all_ev, lambda e: e["dc"] == 3),
        ("裸K·2+图底 + 获利<=25% + 缩量vr<1", all_ev, lambda e: e["dc"] >= 2 and e["win"] <= 25.0 and e["vr"] < 1.0),
        ("暖盘·精简三核全部(T0当天买)", warm_nofri_t0, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI")),
        ("暖盘·低灯启(LOW_QI·T0当天买)", warm_nofri_t0, lambda e: e["eng"] == "LOW_QI"),
        ("暖盘·底→启(DI_TO_QI·T0当天买)", warm_nofri_t0, lambda e: e["eng"] == "DI_TO_QI"),
        ("暖盘·6灯强突(TU_6L·T0当天买)", warm_nofri_t0, lambda e: e["eng"] == "TU_6L"),
        ("暖盘·三核·3图满血全亮(T0买)", warm_nofri_t0, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and (e["qc"] == 3 or e["tc"] == 3)),
        ("暖盘·三核·极品5条特例(T0买)", warm_nofri_t0, lambda e: e["t0_prime5"] == 1),
        ("暖盘·三核·涨幅3.6~5.0%(T0买)", warm_nofri_t0, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and 3.6 <= e["p0"] <= 5.0),
        ("暖盘·三核·获<=65%+换<=5%(T0买)", warm_nofri_t0, lambda e: e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and e["win"] <= 65.0 and e["tn"] <= 5.0),
        ("暖盘·2+图底(当日探底·T0抄底)", warm_nofri_t0, lambda e: e["dc"] >= 2),
        ("暖盘·2+图吸(回踩吸·T0买)", warm_nofri_t0, lambda e: e["xc"] >= 2 and e["bp"] == 0),
        ("暖盘·2+图推(推升·T0买)", warm_nofri_t0, lambda e: e["uc"] >= 2 and e["bp"] == 0),
    ]
    ranked = []
    for nm, src_pool, fn in gold_cands:
        sub = [e for e in src_pool if fn(e)]
        ln, sc_r, passed = _fmt_oo_t0(nm, sub)
        ranked.append((sc_r, ln))
    ranked.sort(key=lambda x: x[0], reverse=True)
    for _, ln in ranked:
        lines.append(ln)
    lines.append("")

    # ==================== 【五、⚡ 同批股票 1对1 公平对决：T0 当天买 vs T1 动态买带(-1%~+1%) vs T0半仓底仓+T1补半仓】 ====================
    lines.append("-" * 150)
    lines.append("【五、⚡ 同批股票 1对1 公平对决：T0 当天尾盘买 vs T1 动态买带(-1%~+1%) vs T0半仓底仓+T1补半仓（均用 D2 卖法）】")
    lines.append("-" * 150)
    vs_groups = [
        ("全样本·精简三核全部", [e for e in all_ev if e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI")]),
        ("全样本·低灯启(LOW_QI)", [e for e in all_ev if e["eng"] == "LOW_QI"]),
        ("全样本·底→启(DI_TO_QI)", [e for e in all_ev if e["eng"] == "DI_TO_QI"]),
        ("全样本·6灯强突(TU_6L)", [e for e in all_ev if e["eng"] == "TU_6L"]),
        ("全样本·三核3图满血全亮", [e for e in all_ev if e["eng"] in ("LOW_QI", "TU_6L", "DI_TO_QI") and (e["qc"] == 3 or e["tc"] == 3)]),
        ("全样本·T0极品5条特例", [e for e in all_ev if e["t0_prime5"] == 1]),
        ("暖盘·精简三核全部", warm_s1_all),
        ("暖盘·低灯启(LOW_QI)", [e for e in warm_s1_all if e["eng"] == "LOW_QI"]),
        ("暖盘·T0极品5条特例", [e for e in warm_s1_all if e["t0_prime5"] == 1]),
        ("暖盘·三核3图满血全亮", [e for e in warm_s1_all if (e["qc"] == 3 or e["tc"] == 3)]),
    ]
    for nm, sub in vs_groups:
        st0 = _calc_pair_stats([e["d2"] for e in sub if e.get("d2")])
        st1 = _calc_pair_stats([e["t1d"] for e in sub if e.get("t1d")])
        # 半仓底仓+T1补半仓（未入T1带则仅吃T0半仓）
        hyb = []
        for e in sub:
            if not e.get("d2"):
                continue
            if e.get("t1d"):
                hyb.append([round(0.5 * e["d2"][0] + 0.5 * e["t1d"][0], 3), max(e["d2"][1], e["t1d"][1])])
            else:
                hyb.append([round(0.5 * e["d2"][0], 3), e["d2"][1]])
        sth = _calc_pair_stats(hyb)
        if st0["n"] == 0:
            continue
        lines.append(
            f"  {nm:<24s} | T0全买({st0['n']:4d}笔): 胜{st0['win']:4.1f}% 均{st0['avg']:+.3f}% PF{st0['pf']:4.2f} 大亏{st0['big_l']:4.1f}% || "
            f"T1动态带({st1['n']:4d}笔): 胜{st1['win']:4.1f}% 均{st1['avg']:+.3f}% PF{st1['pf']:4.2f} 大亏{st1['big_l']:4.1f}% || "
            f"T0半+T1半: 胜{sth['win']:4.1f}% 均{sth['avg']:+.3f}% PF{sth['pf']:4.2f}"
        )
    lines.append("")

    # ==================== 【六、💰 真实 ¥100,000 复利账户 6 年大决战（纯T1 vs T0特例 vs T0底仓+T1补仓）】 ====================
    lines.append("-" * 150)
    lines.append("【六、💰 真实 ¥100,000 复利账户 6 年实战决战（均配 D2 走好顺5日线·走坏秒砍 · 扣0.25%双边摩擦）】")
    lines.append("-" * 150)

    def _tr_t1_dyn(pool, w_base):
        out = []
        for e in pool:
            if e["dow1"] == 4 or not e.get("t1d"):
                continue
            r, hd, xd = e["t1d"]
            out.append({"c": e["c"], "ed": e["ed1"], "xd": xd, "ret": r, "hd": hd, "sc": e["sc"], "w": w_base})
        return out

    def _tr_t0_all(pool, w_base):
        out = []
        for e in pool:
            if e["dow0"] == 4 or not e.get("d2"):
                continue
            r, hd, xd = e["d2"]
            out.append({"c": e["c"], "ed": e["sd"], "xd": xd, "ret": r, "hd": hd, "sc": e["sc"], "w": w_base})
        return out

    def _tr_t0_special_full(pool, cond_fn, w_base):
        out = []
        for e in pool:
            if cond_fn(e) and e["dow0"] != 4 and e.get("d2"):
                r, hd, xd = e["d2"]
                out.append({"c": e["c"], "ed": e["sd"], "xd": xd, "ret": r, "hd": hd, "sc": e["sc"] + 15.0, "w": w_base})
            elif e["dow1"] != 4 and e.get("t1d"):
                r, hd, xd = e["t1d"]
                out.append({"c": e["c"], "ed": e["ed1"], "xd": xd, "ret": r, "hd": hd, "sc": e["sc"], "w": w_base})
        return out

    def _tr_t0_half_t1_half(pool, cond_fn, w_base):
        out = []
        for e in pool:
            if cond_fn(e) and e["dow0"] != 4 and e.get("d2"):
                r0, hd0, xd0 = e["d2"]
                out.append({"c": e["c"], "ed": e["sd"], "xd": xd0, "ret": r0, "hd": hd0, "sc": e["sc"] + 15.0, "w": w_base * 0.5})
                if e["dow1"] != 4 and e.get("t1d"):
                    r1, hd1, xd1 = e["t1d"]
                    out.append({"c": e["c"], "ed": e["ed1"], "xd": xd1, "ret": r1, "hd": hd1, "sc": e["sc"] + 10.0, "w": w_base * 0.5, "allow_add": True})
            elif e["dow1"] != 4 and e.get("t1d"):
                r1, hd1, xd1 = e["t1d"]
                out.append({"c": e["c"], "ed": e["ed1"], "xd": xd1, "ret": r1, "hd": hd1, "sc": e["sc"], "w": w_base})
        return out

    acct_specs = [
        ("标杆A·现行V21.4 纯T1动态带(-1%~+1%) [3槽]", _tr_t1_dyn(warm_s1_all, 0.333), 3, 0.333),
        ("标杆A2·现行V21.4 纯T1动态带(-1%~+1%) [2槽]", _tr_t1_dyn(warm_s1_all, 0.500), 2, 0.500),
        ("方案B·T0极品5条特例全仓 + 其余T1动态带 [3槽]", _tr_t0_special_full(warm_s1_all, lambda e: e["t0_prime5"] == 1, 0.333), 3, 0.333),
        ("方案B2·T0极品5条特例全仓 + 其余T1动态带 [2槽]", _tr_t0_special_full(warm_s1_all, lambda e: e["t0_prime5"] == 1, 0.500), 2, 0.500),
        ("方案C·T0极品5条拿半仓底仓+T1补半仓 [3槽]", _tr_t0_half_t1_half(warm_s1_all, lambda e: e["t0_prime5"] == 1, 0.333), 3, 0.333),
        ("方案C2·T0极品5条拿半仓底仓+T1补半仓 [2槽]", _tr_t0_half_t1_half(warm_s1_all, lambda e: e["t0_prime5"] == 1, 0.500), 2, 0.500),
        ("方案D·3图满血共振T0上车 + 2图走T1带 [3槽]", _tr_t0_special_full(warm_s1_all, lambda e: (e["qc"] == 3 or e["tc"] == 3), 0.333), 3, 0.333),
        ("方案E·低灯启/底→启(涨幅3.6~5%)T0半仓+T1半仓 [2槽]", _tr_t0_half_t1_half(warm_s1_all, lambda e: e["eng"] in ("LOW_QI", "DI_TO_QI") and 3.6 <= e["p0"] <= 5.0, 0.500), 2, 0.500),
        ("反面对照·全部三核不加区分 T0当天盲买 [3槽]", _tr_t0_all(warm_s1_all, 0.333), 3, 0.333),
        ("反面对照·全部三核不加区分 T0当天盲买 [2槽]", _tr_t0_all(warm_s1_all, 0.500), 2, 0.500),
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

    lines.append("=" * 150)

    os.makedirs("docs", exist_ok=True)
    with open("docs/backtest_t1_6y_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🧭 V21.5「T0当天上车全关键词细分大胜矩阵」6年回测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 全关键词合规事件: **{len(all_ev)} 次** | 暖盘三核: **{len(warm_s1_all)} 次** | 最慢分片: **{max_elapsed:.1f}s**",
        "### 💰 核心账户对比（¥100,000起 · D2走好一直拿走坏秒砍）",
    ]
    for nm, ac in summ_accts[:6]:
        s_lines.append(f"- **{nm}**: 总收益 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | 胜率 {ac['win']:.1f}% | PF {ac['pf']:.2f}")
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整6年细分统计报告。")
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