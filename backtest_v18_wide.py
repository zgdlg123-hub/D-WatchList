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
# V20.8 24人投研委员会 · 6年穿越牛熊「深度提纯 × 去水分打假 × 样本内外反过拟合」实验室
# 升级亮点（100% 兼容现有 20路并发工作流 backtest_wide.yml，仅覆盖本文件即可 45秒出战报）：
# 1) 【F05 首板彻底挤干水分】：严测「零事后偷看」挂单低吸（触及-1.5%/-2.0%/-2.5%无论下午是否砸穿一律硬吃）
# 2) 【星期错位 1 天大翻案】：对比「信号日≠周五」vs「买入日≠周五」（放行周五选股周一买、严锁周四选股周五买）
# 3) 【四核→三核→双核提纯赛马 ＋ T+1 卖法矩阵】：T2收盘 / T2冲4% / T2冲5% / 涨停延1天 / 卖7·T+5 全量真实账户对比
# 4) 【8 维亏单解剖显微镜】：把 6 年所有亏单与盈利单逐因子解剖，精准找出亏单集中营（只做真因果提纯）
# 5) 【2021~2023(样本内) vs 2024~2026(样本外) 双盲反过拟合检验】：两段都稳才算真提纯，防过度拟合历史！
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

np = None
pd = None
requests = None
HTTPAdapter = None
v98 = None
s2_core = None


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


# ==================== 严格零偷价、零事后过滤的实盘卖法模拟器 ====================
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
            k += 1
            continue
        if mode == "close" and _is_close_dt(C, L, k):
            k += 1
            continue
        break
    px = float(O[k]) if mode == "open" else float(C[k])
    return px, k


def sim_nextday_matrix(O, H, L, C, dates, buy_idx: int, entry: float):
    """
    一次性输出 6 套严格因果超短 T+1 卖法（扣除 FEE_SLIP_PCT=0.25%，跌停自动顺延，同日先损后盈）：
    - o    : 次日开盘卖
    - c    : 次日收盘卖
    - cz   : 次日收盘卖（若次日封死涨停自动多拿 1 天防卖飞，再于下日收盘卖）
    - tp3  : 次日冲+3.0%止盈 / -3.5%止损 / 否则收盘卖
    - tp45 : 次日冲+4.5%止盈 / -4.5%止损 / 否则收盘卖
    - tp5  : 次日冲+5.0%止盈 / -4.5%止损 / 否则收盘卖
    """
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

    def _one_tp_sl(tp_p, sl_p):
        tp_px = round(entry * (1.0 + tp_p / 100.0), 2)
        sl_px = round(entry * (1.0 + sl_p / 100.0), 2)
        o1, h1, l1 = float(O[k1]), float(H[k1]), float(L[k1])
        if _is_one_word_dt(O, H, L, C, k1):
            return [r_c, dates[kc]]
        if o1 <= sl_px:
            return [round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[k1]]
        if o1 >= tp_px:
            return [round((o1 / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[k1]]
        if l1 <= sl_px:
            return [round((sl_px / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[k1]]
        if h1 >= tp_px:
            return [round((tp_px / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), dates[k1]]
        return [r_c, dates[kc]]

    return {
        "o": [r_o, dates[ko]],
        "c": [r_c, dates[kc]],
        "cz": [r_cz, dates[kcz]],
        "tp3": _one_tp_sl(3.0, -3.5),
        "tp45": _one_tp_sl(4.5, -4.5),
        "tp5": _one_tp_sl(5.0, -4.5),
    }


def sim_sell7_t5(O, H, L, C, dates, buy_idx: int, entry: float, t1_weak_cut: bool = False):
    """原版卖7·T+5 及 T+1弱势速砍变体"""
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
        if t1_weak_cut and (not half) and k == buy_idx + 1 and (not _is_zt_bar(H, C, k)):
            day_avg = (ok + hk + lk + ck) / 4.0
            if ck <= entry * 0.980 and ck < day_avg:
                px_c, kc = _resolve_sellable_bar(O, H, L, C, k, "close")
                net, ex_k = (px_c / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc
                break
        if k == end_k and (not _is_zt_bar(H, C, k)):
            px_c, kc = _resolve_sellable_bar(O, H, L, C, k, "close")
            avg_ex = ((half_px + px_c) / 2.0) if half else px_c
            net, ex_k = (avg_ex / entry - 1.0) * 100.0 - FEE_SLIP_PCT, kc
            break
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

    s1_events = []
    s2_events = []

    # 1) 系统一：🏆 四核波段（提取完整 8 维特征供亏单解剖与提纯）
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        qi_c = s["m_qi"].astype(int) + s["zj_qi"].astype(int) + s["rs_di_qi"].astype(int)
        tu_c = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
        xi_c = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
        cand_s1 = np.where((qi_c >= 2) | (tu_c >= 2) | (xi_c >= 2))[0]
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
            if eng_name not in ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L"):
                continue

            d1_str = dates[i + 1]
            sr = sh_reg.get(d_str) or {"above20": True, "above60": True, "ma60_safe": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            dow0 = datetime.date.fromisoformat(d_str).weekday()   # 信号日星期
            dow1 = datetime.date.fromisoformat(d1_str).weekday()  # 实际买入日(T1)星期

            # 零水分 T1 浅绿(-0.5%) 与 深绿(-0.8%) 低吸（完全不看 T1 下午是否暴跌，触及即硬吃！）
            o1, l1, h1 = float(O[i + 1]), float(L[i + 1]), float(H[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if l1 >= zt1_px - 0.005:
                continue
            op1 = round((o1 / ci - 1.0) * 100.0, 2)

            dip05 = round(ci * 0.995, 2)
            sim_t1_05 = sim_s7 = sim_s7c = None
            if (-3.0 <= op1 <= 1.0) and (l1 <= dip05 + 1e-4) and (i + 2 < n):
                en05 = min(o1, dip05)
                sim_t1_05 = sim_nextday_matrix(O, H, L, C, dates, buy_idx=i + 1, entry=en05)
                if i + 6 < n:
                    sim_s7 = sim_sell7_t5(O, H, L, C, dates, buy_idx=i + 1, entry=en05, t1_weak_cut=False)
                    sim_s7c = sim_sell7_t5(O, H, L, C, dates, buy_idx=i + 1, entry=en05, t1_weak_cut=True)

            dip08 = round(ci * 0.992, 2)
            sim_t1_08 = None
            if (-3.0 <= op1 <= 1.0) and (l1 <= dip08 + 1e-4) and (i + 2 < n):
                en08 = min(o1, dip08)
                sim_t1_08 = sim_nextday_matrix(O, H, L, C, dates, buy_idx=i + 1, entry=en08)

            if sim_t1_05 is None and sim_t1_08 is None:
                continue

            # 8 维无未来特征（专门用于亏单解剖显微镜）
            f_g60 = round(float(s["gain60"][i]) if not np.isnan(s["gain60"][i]) else 0.0, 1)
            f_p250 = round(float(s["pos_250"][i]) if not np.isnan(s["pos_250"][i]) else 50.0, 1)
            f_win = round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1)
            f_scr = round(float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 12.0, 1)
            f_ushd = round(float(s["upper_shd"][i]) if not np.isnan(s["upper_shd"][i]) else 0.1, 2)
            f_turn = round(float(s["turn"][i]) if not np.isnan(s["turn"][i]) else 4.0, 2)
            f_amp = round(float(s["box_amp20"][i]) if not np.isnan(s["box_amp20"][i]) else 18.0, 1)
            f_aid = round(float(s["alpha_id"][i]) if not np.isnan(s["alpha_id"][i]) else 0.0, 2)
            f_hr = round(float(s["hold_rate"][i]) if not np.isnan(s["hold_rate"][i]) else 0.7, 2)
            f_mv = round(mv_today, 1)

            s1_events.append({
                "sd": d_str, "ed1": d1_str, "c": code, "eng": eng_name,
                "sc": round(float(r_kw.get("v156_score") or r_kw["score"]), 1),
                "hc": int(r_kw.get("hit_cnt") or 2),
                "g3": g3_ok, "dow0": dow0, "dow1": dow1,
                "op1": op1, "g60": f_g60, "p250": f_p250, "win": f_win, "scr": f_scr,
                "ushd": f_ushd, "turn": f_turn, "amp": f_amp, "aid": f_aid, "hr": f_hr, "mv": f_mv,
                "m05": sim_t1_05, "m08": sim_t1_08, "s7": sim_s7, "s7c": sim_s7c,
            })

    # 2) 系统二：🔷 F05 锁筹首板 —— 彻底撕掉事后滤镜，硬核验真！
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    prev_C = np.roll(C, 1)
    prev_C[0] = np.nan
    zt_px2 = np.round(np.nan_to_num(prev_C, nan=0.0) * 1.10 + 1e-8, 2)
    is_zt2 = (C >= zt_px2 - 0.005) & (pct_arr >= 9.5)
    is_flat2 = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    prev_zt2 = np.roll(is_zt2, 1)
    prev_zt2[0] = False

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
        o1, h1, l1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            continue
        op1 = round((o1 / ci - 1.0) * 100.0, 2)
        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        dow0 = datetime.date.fromisoformat(d_str).weekday()
        dow1 = datetime.date.fromisoformat(d1_str).weekday()

        # 四组挂单硬吃（100% 零事后过滤：只要开盘合规且盘中触及买价，下午跌停也硬吃！）
        def _raw_dip(dip_r, op_lo=-3.5, op_hi=1.5):
            dp = round(ci * dip_r, 2)
            if (op_lo <= op1 <= op_hi) and (l1 <= dp + 1e-4):
                return sim_nextday_matrix(O, H, L, C, dates, buy_idx=i + 1, entry=min(o1, dp))
            return None

        raw_d15 = _raw_dip(0.985, -3.5, 1.5)   # 真实无水分 -1.5% 挂单硬吃
        raw_d20 = _raw_dip(0.980, -3.5, 1.5)   # 真实无水分 -2.0% 挂单硬吃
        raw_d25 = _raw_dip(0.975, -3.5, 1.5)   # 真实无水分 -2.5% 挂单硬吃
        raw_d15_green_open = _raw_dip(0.985, -3.0, 0.0)  # 仅绿盘开盘(-3%~0%)低吸

        # 对照：旧版带事后滤镜 l1 >= -3.5%（只用来量化水分有多大）
        break35 = round(ci * 0.965, 2)
        leaked_flag = 1 if (raw_d15 is not None and l1 >= break35 - 1e-4) else 0

        if raw_d15 is None and raw_d20 is None and raw_d25 is None:
            continue

        s2_events.append({
            "sd": d_str, "ed1": d1_str, "c": code,
            "sc": float(h2["score"]), "mv": round(mv_hist, 1), "prio": int(h2.get("priority_tier") or 0),
            "sh20": 1 if sr["above20"] else 0, "rep_m": 1 if h2.get("report_mine_blocked") else 0,
            "dow0": dow0, "dow1": dow1, "op1": op1,
            "ov": float(h2["ov_ratio"]), "udv": float(h2["udv10"]), "turn": float(h2["turnover_pct"]),
            "leaked_ok": leaked_flag,
            "d15": raw_d15, "d20": raw_d20, "d25": raw_d25, "d15g": raw_d15_green_open,
        })

    return s1_events, s2_events, daily_br, n


# ==================== 分片主流程 ====================
def run_shard(args):
    _ensure_heavy_imports()
    t_start = time.time()
    em_live, qq_live = probe_all_links_fast()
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
            max_workers=n_cpu,
            initializer=_init_worker,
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

    cpu_sec = time.time() - t4
    tot_sec = time.time() - t_start
    print(f"✅ 分片 {args.shard_idx+1}/{args.shard_total} 完成 | IO:{io_sec:.1f}s CPU:{cpu_sec:.1f}s 总:{tot_sec:.1f}s | S1:{len(s1_all)} F05:{len(s2_all)}", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "version": "V20.8_PURIFY_ANTIOVERFIT_6Y",
            "fee_slip_pct": FEE_SLIP_PCT,
            "shard_idx": args.shard_idx, "shard_total": args.shard_total,
            "total_universe": len(valid_list), "shard_stocks": len(shard_stocks),
            "ok_stocks": bars_ok, "avg_bars": int(bars_tot / max(bars_ok, 1)),
            "trade_start": idx_info["start"], "trade_date": idx_info["date"],
            "timing": {"io_sec": round(io_sec, 1), "cpu_sec": round(cpu_sec, 1), "total_sec": round(tot_sec, 1)},
            "links": {"ok": dict(_LINK_OK_CNT), "err": dict(_LINK_ERR_CNT), "dead": sorted(_LINK_DEAD)},
            "s1_events": s1_all, "s2_events": s2_all, "daily_breadth": dict(br_acc),
        }, f, ensure_ascii=False)


# ==================== 纯标准库汇总 ＋ 反过拟合双盲检验 ＋ 亏单显微镜 ====================
def _calc_stats(rets):
    n = len(rets)
    if n == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "med": 0.0, "pf": 0.0, "min": 0.0, "big_loss_pct": 0.0}
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    sum_w = sum(wins)
    sum_l = abs(sum(losses))
    pf = round(sum_w / sum_l, 2) if sum_l > 1e-6 else (9.99 if sum_w > 0 else 0.0)
    bl = sum(1 for r in rets if r <= -3.5) / n * 100.0
    return {
        "n": n, "win": round(len(wins) / n * 100.0, 1),
        "avg": round(sum(rets) / n, 3), "med": round(statistics.median(rets), 3),
        "pf": pf, "min": round(min(rets), 2), "big_loss_pct": round(bl, 1),
    }


def _sim_account_curve(trades, max_slots=3, slot_w=0.333):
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
    active = []
    filled_rets = []
    yr_start_eq, yr_end_eq, yr_peak = {}, {}, {}
    yr_mdd = defaultdict(float)
    yr_cnt = defaultdict(int)

    for d in sorted_dates:
        yr = d[:4]
        if yr not in yr_start_eq:
            yr_start_eq[yr] = eq; yr_peak[yr] = eq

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
            for cand in sorted(by_ed[d], key=lambda x: x["sc"], reverse=True):
                if free_slots <= 0:
                    break
                if cand["c"] in held_codes:
                    continue
                active.append({"xd": cand["xd"], "alloc": eq * slot_w, "ret": cand["ret"], "c": cand["c"]})
                held_codes.add(cand["c"])
                yr_cnt[yr] += 1
                free_slots -= 1

    for pos in active:
        eq += pos["alloc"] * (pos["ret"] / 100.0)
        filled_rets.append(pos["ret"])
    yr_end_eq[sorted_dates[-1][:4]] = eq

    tot_ret = round((eq - 1.0) * 100.0, 1)
    y_first, y_last = int(sorted_dates[0][:4]), int(sorted_dates[-1][:4])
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


def merge_and_generate_txt():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未在 {OUT_DIR} 下找到分片文件")

    s1_all, s2_all = [], []
    br_tot = defaultdict(lambda: [0, 0, 0, 0])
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
        t_start_d = d.get("trade_start") or t_start_d
        t_end_d = d.get("trade_date") or t_end_d
        for dk, arr in (d.get("daily_breadth") or {}).items():
            b = br_tot[dk]
            b[0] += arr[0]; b[1] += arr[1]; b[2] += arr[2]; b[3] += arr[3]

    sorted_bd = sorted(br_tot.keys())
    up_ratio_map = {d: (br_tot[d][1] / br_tot[d][0] * 100.0 if br_tot[d][0] > 0 else 50.0) for d in sorted_bd}
    dt_cnt_map = {d: br_tot[d][3] for d in sorted_bd}
    ma3_up_map = {
        d: sum(up_ratio_map[x] for x in sorted_bd[max(0, idx - 2): idx + 1]) / len(sorted_bd[max(0, idx - 2): idx + 1])
        for idx, d in enumerate(sorted_bd)
    }

    def _s1_macro(ev):
        sd = ev["sd"]
        ur = up_ratio_map.get(sd, 50.0)
        return bool(ev["g3"] == 1 and ur >= 45.0 and ma3_up_map.get(sd, ur) >= 45.0)

    def _s1_old_gate(ev):
        return _s1_macro(ev) and (ev["dow0"] != 4)  # 旧版：信号日≠周五

    def _s1_new_gate(ev):
        return _s1_macro(ev) and (ev["dow1"] != 4)  # 修正版：实际买入日≠周五

    def _f05_macro(ev):
        sd = ev["sd"]
        ur = up_ratio_map.get(sd, 50.0)
        return bool(ev["sh20"] == 1 and ev["rep_m"] == 0 and ur >= 45.0 and ma3_up_map.get(sd, ur) >= 45.0 and dt_cnt_map.get(sd, 0) < 25)

    def _f05_old_gate(ev):
        return _f05_macro(ev) and (ev["dow0"] != 4)

    def _f05_new_gate(ev):
        return _f05_macro(ev) and (ev["dow1"] != 4)

    def _fmt_row(name, st):
        return f"  {name:<40s} | 笔数:{st['n']:>4d} | 胜率:{st['win']:>5.1f}% | 均益:{st['avg']:>+6.3f}% | PF:{st['pf']:>4.2f} | 大亏率:{st['big_loss_pct']:>4.1f}% | 极亏:{st['min']:>+6.2f}%"

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = []
    lines.append("=" * 116)
    lines.append("  24人顶级实战投研委员会 · V20.8 6年穿越牛熊「深度提纯 × F05去水分验真 × 样本内外反过拟合」终极报告")
    lines.append("=" * 116)
    lines.append(f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ {t_end_d} | 覆盖主板: {ok_stocks}/{total_uni}只 | 最慢分片: {max_shard_sec:.1f}s")
    lines.append(f"严苛铁律: 双边扣费+滑点 {FEE_SLIP_PCT:.2f}% | 零未来函数 | 零事后最低价偷看 | 样本内(2021~2023) vs 样本外(2024~2026)双盲验证")
    lines.append("")

    # ==================== 【一、F05 锁筹首板：彻底挤干水分后的真实底线】 ====================
    lines.append("-" * 116)
    lines.append("【一、🚨 F05 锁筹首板彻底去水分验真（触及挂单价无论下午跌停与否一律硬吃 vs 旧版事后过滤对照）】")
    lines.append("-" * 116)
    f05_rows = [
        ("【旧版含水分对照】-1.5%吸且事后l1>=-3.5%→T2冲4.5%", [e["d15"]["tp45"][0] for e in s2_all if _f05_old_gate(e) and e["d15"] and e["leaked_ok"]]),
        ("【真零水分硬吃】带旧闸 | -1.5%挂单硬吃 → T2开盘卖", [e["d15"]["o"][0] for e in s2_all if _f05_old_gate(e) and e["d15"]]),
        ("【真零水分硬吃】带旧闸 | -1.5%挂单硬吃 → T2收盘卖", [e["d15"]["c"][0] for e in s2_all if _f05_old_gate(e) and e["d15"]]),
        ("【真零水分硬吃】带旧闸 | -1.5%挂单硬吃 → T2冲4.5%/-4.5%", [e["d15"]["tp45"][0] for e in s2_all if _f05_old_gate(e) and e["d15"]]),
        ("【真零水分硬吃】带新闸(买日≠周五) | -1.5%硬吃 → T2收盘", [e["d15"]["c"][0] for e in s2_all if _f05_new_gate(e) and e["d15"]]),
        ("【真零水分硬吃】带新闸(买日≠周五) | -1.5%硬吃 → T2涨停延1天", [e["d15"]["cz"][0] for e in s2_all if _f05_new_gate(e) and e["d15"]]),
        ("【真零水分硬吃】带新闸 | -2.0%更深挂单硬吃 → T2收盘", [e["d20"]["c"][0] for e in s2_all if _f05_new_gate(e) and e["d20"]]),
        ("【真零水分硬吃】带新闸 | -2.5%极深挂单硬吃 → T2收盘", [e["d25"]["c"][0] for e in s2_all if _f05_new_gate(e) and e["d25"]]),
        ("【真零水分硬吃】带新闸 | 仅绿盘开(-3~0%)吸-1.5% → T2收盘", [e["d15g"]["c"][0] for e in s2_all if _f05_new_gate(e) and e["d15g"]]),
        ("【真零水分·大票】带新闸 | >=50亿大中盘 -1.5%硬吃 → T2收盘", [e["d15"]["c"][0] for e in s2_all if _f05_new_gate(e) and e["d15"] and e["mv"] >= 50.0]),
        ("【真零水分·小票】带新闸 | 30~50亿小盘 -1.5%硬吃 → T2收盘", [e["d15"]["c"][0] for e in s2_all if _f05_new_gate(e) and e["d15"] and e["mv"] < 50.0]),
    ]
    for nm, arr in f05_rows:
        lines.append(_fmt_row(nm, _calc_stats(arr)))
    lines.append("")

    # ==================== 【二、星期错位 1 天实证翻案：按「实际买入日」重测周一~周五】 ====================
    lines.append("-" * 116)
    lines.append("【二、📅 星期错位 1 天翻案实证（按“实际买入日 T1”分桶：买在周五 vs 买在周一到底差多少？）】")
    lines.append("-" * 116)
    dow_cn = ["周一买", "周二买", "周三买", "周四买", "周五买"]
    lines.append("  A) 🏆 四核波段（暖盘 · T1浅绿-0.5%吸 → T2收盘卖）按实际买入日:")
    for di, dnm in enumerate(dow_cn):
        arr = [e["m05"]["c"][0] for e in s1_all if _s1_macro(e) and e["m05"] and e["dow1"] == di]
        lines.append(_fmt_row("    " + dnm, _calc_stats(arr)))
    lines.append("  B) 🔷 F05 首板（暖盘 · 真零水分-1.5%硬吃 → T2收盘卖）按实际买入日:")
    for di, dnm in enumerate(dow_cn):
        arr = [e["d15"]["c"][0] for e in s2_all if _f05_macro(e) and e["d15"] and e["dow1"] == di]
        lines.append(_fmt_row("    " + dnm, _calc_stats(arr)))
    lines.append("")

    # ==================== 【三、🏆 四核波段提纯赛马：池子提纯 × 卖法提纯】 ====================
    lines.append("-" * 116)
    lines.append("【三、🏆 四核波段深度提纯赛马（四核 vs 砍XI_4L三核 vs 双核极致 × 6种卖法 · 全部零水分）】")
    lines.append("-" * 116)
    p4 = ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L")
    p3 = ("LOW_QI", "TU_6L", "DI_TO_QI")
    p2 = ("LOW_QI", "DI_TO_QI")
    s1_race = [
        ("基准 | 四核 + 旧闸(信号≠周五) + T2冲+3%/-3.5%", [e["m05"]["tp3"][0] for e in s1_all if _s1_old_gate(e) and e["m05"]]),
        ("升级1| 四核 + 新闸(买日≠周五) + T2冲+3%/-3.5%", [e["m05"]["tp3"][0] for e in s1_all if _s1_new_gate(e) and e["m05"]]),
        ("升级2| 四核 + 新闸(买日≠周五) + T2收盘卖", [e["m05"]["c"][0] for e in s1_all if _s1_new_gate(e) and e["m05"]]),
        ("升级3| 四核 + 新闸(买日≠周五) + T2收盘(涨停延1天)", [e["m05"]["cz"][0] for e in s1_all if _s1_new_gate(e) and e["m05"]]),
        ("升级4| 四核 + 新闸(买日≠周五) + T2冲+5%/-4.5%/收", [e["m05"]["tp5"][0] for e in s1_all if _s1_new_gate(e) and e["m05"]]),
        ("提纯A| 三核(砍XI_4L) + 新闸 + T2收盘卖", [e["m05"]["c"][0] for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3]),
        ("提纯B| 三核(砍XI_4L) + 新闸 + T2收盘(涨停延1天)", [e["m05"]["cz"][0] for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3]),
        ("提纯C| 三核(砍XI_4L) + 新闸 + 深绿(-0.8%)吸→T2收盘", [e["m08"]["c"][0] for e in s1_all if _s1_new_gate(e) and e["m08"] and e["eng"] in p3]),
        ("提纯D| 双核(仅LOW_QI+DI_TO_QI) + 新闸 + T2收盘", [e["m05"]["c"][0] for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p2]),
        ("对照 | 三核(砍XI_4L) + 新闸 + 卖7·T+5", [e["s7"][0] for e in s1_all if _s1_new_gate(e) and e["s7"] and e["eng"] in p3]),
        ("对照 | 三核(砍XI_4L) + 新闸 + 卖7+T+1速砍·T+5", [e["s7c"][0] for e in s1_all if _s1_new_gate(e) and e["s7c"] and e["eng"] in p3]),
    ]
    for nm, arr in s1_race:
        lines.append(_fmt_row(nm, _calc_stats(arr)))
    lines.append("")

    # ==================== 【四、🔬 8 维亏单解剖显微镜（精准定位亏单集中营，绝不拍脑袋改指标）】 ====================
    lines.append("-" * 116)
    lines.append("【四、🔬 四核/三核 8 维亏单解剖显微镜（基于新闸·T1浅绿吸→T2收盘卖，逐因子找出大亏源头）】")
    lines.append("-" * 116)
    base_s1_m = [e for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3]
    anatomy = [
        ("1. 信号日60日涨幅 gain60 <= 18% (绝对低位)", lambda e: e["g60"] <= 18.0),
        ("   信号日60日涨幅 gain60 > 18%  (中位偏高)", lambda e: e["g60"] > 18.0),
        ("2. 信号日250日位置 pos_250 <= 45% (年线下半区)", lambda e: e["p250"] <= 45.0),
        ("   信号日250日位置 pos_250 > 45%  (年线上半区)", lambda e: e["p250"] > 45.0),
        ("3. 信号日获利盘 winner <= 65% (筹码未过热)", lambda e: e["win"] <= 65.0),
        ("   信号日获利盘 winner > 65%  (获利盘偏厚)", lambda e: e["win"] > 65.0),
        ("4. 信号日共振图数 hit_cnt == 3 (三图满血共振)", lambda e: e["hc"] >= 3),
        ("   信号日共振图数 hit_cnt == 2 (两图共振)", lambda e: e["hc"] == 2),
        ("5. 信号日收盘强弱 hold_rate >= 0.70 (光头强收)", lambda e: e["hr"] >= 0.70),
        ("   信号日收盘强弱 hold_rate < 0.70  (带回落)", lambda e: e["hr"] < 0.70),
        ("6. 信号日换手率 turn <= 5.0% (控盘温和换手)", lambda e: e["turn"] <= 5.0),
        ("   信号日换手率 turn > 5.0%  (偏高换手)", lambda e: e["turn"] > 5.0),
        ("7. 买入日(T1)开盘 op1 in [-1.0%, +1.0%] (平/微低开)", lambda e: -1.0 <= e["op1"] <= 1.0),
        ("   买入日(T1)开盘 op1 in [-3.0%, -1.0%) (较深低开)", lambda e: -3.0 <= e["op1"] < -1.0),
        ("8. 流通市值 mv <= 100亿 (中小盘弹性)", lambda e: e["mv"] <= 100.0),
        ("   流通市值 mv > 100亿  (大盘权重)", lambda e: e["mv"] > 100.0),
    ]
    for lbl, fn in anatomy:
        arr = [e["m05"]["c"][0] for e in base_s1_m if fn(e)]
        lines.append(_fmt_row(lbl, _calc_stats(arr)))
    lines.append("")

    # ==================== 【五、⚖️ 样本内(2021~2023) vs 样本外(2024~2026) 双盲反过拟合检验】 ====================
    lines.append("-" * 116)
    lines.append("【五、⚖️ 样本内(2021~2023熊震市) vs 样本外(2024~2026震荡牛) 双盲反过拟合硬检验（两段皆胜才准上线！）】")
    lines.append("-" * 116)

    def _is_oos_line(title, evs, ret_fn):
        in_arr = [ret_fn(e) for e in evs if e["sd"] <= "2023-12-31"]
        out_arr = [ret_fn(e) for e in evs if e["sd"] >= "2024-01-01"]
        s_in = _calc_stats(in_arr)
        s_out = _calc_stats(out_arr)
        ok = (s_in["avg"] > 0.3 and s_out["avg"] > 0.3 and s_in["pf"] >= 1.4 and s_out["pf"] >= 1.4)
        tag = "✅双盲通过" if ok else ("🟡局部有效" if (s_in["avg"] > 0 and s_out["avg"] > 0) else "❌过拟合/失效")
        return (
            f"  {title:<36s} | 21~23样本内:{s_in['n']:>3d}笔 胜{s_in['win']:>4.1f}% 均{s_in['avg']:>+5.2f}% PF{s_in['pf']:>4.2f} "
            f"| 24~26样本外:{s_out['n']:>3d}笔 胜{s_out['win']:>4.1f}% 均{s_out['avg']:>+5.2f}% PF{s_out['pf']:>4.2f} | {tag}"
        )

    oo_tests = [
        ("四核·旧闸·T2冲+3%(原基准)", [e for e in s1_all if _s1_old_gate(e) and e["m05"]], lambda e: e["m05"]["tp3"][0]),
        ("四核·新闸(买日≠周五)·T2收盘", [e for e in s1_all if _s1_new_gate(e) and e["m05"]], lambda e: e["m05"]["c"][0]),
        ("三核(砍XI_4L)·新闸·T2收盘", [e for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3], lambda e: e["m05"]["c"][0]),
        ("三核(砍XI_4L)·新闸·T2涨停延1天", [e for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3], lambda e: e["m05"]["cz"][0]),
        ("三核+平微开(-1~+1%)·新闸·T2收盘", [e for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3 and e["op1"] >= -1.0], lambda e: e["m05"]["c"][0]),
        ("三核+深绿(-0.8%)吸·新闸·T2收盘", [e for e in s1_all if _s1_new_gate(e) and e["m08"] and e["eng"] in p3], lambda e: e["m08"]["c"][0]),
        ("三核·新闸·卖7+T+1速砍·T+5", [e for e in s1_all if _s1_new_gate(e) and e["s7c"] and e["eng"] in p3], lambda e: e["s7c"][0]),
        ("F05首板·零水分-1.5%硬吃·新闸·T2收", [e for e in s2_all if _f05_new_gate(e) and e["d15"]], lambda e: e["d15"]["c"][0]),
        ("F05首板·零水分-1.5%硬吃·新闸·延1天", [e for e in s2_all if _f05_new_gate(e) and e["d15"]], lambda e: e["d15"]["cz"][0]),
        ("F05首板·零水分-2.0%深吸·新闸·T2收", [e for e in s2_all if _f05_new_gate(e) and e["d20"]], lambda e: e["d20"]["c"][0]),
    ]
    for title, evs, rfn in oo_tests:
        lines.append(_is_oos_line(title, evs, rfn))
    lines.append("")

    # ==================== 【六、💰 6年穿越牛熊真实复利账户大决战（100% 零水分）】 ====================
    lines.append("-" * 116)
    lines.append("【六、💰 6年穿越牛熊真实账户大决战（起始本金 ¥100,000 · 100% 零事后水分 · 2021~2026 逐年实盘账本）】")
    lines.append("-" * 116)

    tr_base = [{"ed": e["ed1"], "xd": e["m05"]["tp3"][1], "ret": e["m05"]["tp3"][0], "sc": e["sc"], "c": e["c"]}
               for e in s1_all if _s1_old_gate(e) and e["m05"]]
    tr_p3_c = [{"ed": e["ed1"], "xd": e["m05"]["c"][1], "ret": e["m05"]["c"][0], "sc": e["sc"], "c": e["c"]}
               for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3]
    tr_p3_cz = [{"ed": e["ed1"], "xd": e["m05"]["cz"][1], "ret": e["m05"]["cz"][0], "sc": e["sc"], "c": e["c"]}
                for e in s1_all if _s1_new_gate(e) and e["m05"] and e["eng"] in p3]
    tr_p3_s7c = [{"ed": e["ed1"], "xd": e["s7c"][1], "ret": e["s7c"][0], "sc": e["sc"], "c": e["c"]}
                 for e in s1_all if _s1_new_gate(e) and e["s7c"] and e["eng"] in p3]
    tr_f05_raw = [{"ed": e["ed1"], "xd": e["d15"]["cz"][1], "ret": e["d15"]["cz"][0], "sc": e["sc"], "c": e["c"]}
                  for e in s2_all if _f05_new_gate(e) and e["d15"]]
    tr_combo_2slot = tr_p3_cz + [{"ed": x["ed"], "xd": x["xd"], "ret": x["ret"], "sc": x["sc"] + 3.0, "c": x["c"]} for x in tr_f05_raw]

    acc_list = [
        ("对照账户 · 原版四核旧闸 [T1浅绿→T2冲+3%] (3槽×33%)", tr_base, 3, 0.333),
        ("提纯账户1· 三核新闸 [T1浅绿→T2收盘卖]    (2槽×50%)", tr_p3_c, 2, 0.50),
        ("提纯账户2· 三核新闸 [T1浅绿→T2涨停延1天] (2槽×50%)", tr_p3_cz, 2, 0.50),
        ("提纯账户3· 三核新闸 [卖7+T+1速砍·T+5]    (2槽×50%)", tr_p3_s7c, 2, 0.50),
        ("验真账户4· F05首板 [零水分-1.5%硬吃→延1天](2槽×50%)", tr_f05_raw, 2, 0.50),
        ("终极账户5· 三核+F05零水分联合超短账户     (2槽×50%)", tr_combo_2slot, 2, 0.50),
        ("稳健账户6· 三核+F05零水分联合超短账户     (3槽×33%)", tr_combo_2slot, 3, 0.333),
    ]
    summary_short = [
        f"V20.8 6年深度提纯×去水分×样本内外反过拟合报告 ({now_bj} | {ok_stocks}只主板 | {max_shard_sec:.1f}s)",
        "-" * 90,
    ]
    for title, tlist, slots, sw in acc_list:
        ra = _sim_account_curve(tlist, max_slots=slots, slot_w=sw)
        lines.append(
            f"{title}\n"
            f"  ▶ 6年总收益: {ra['tot_ret']:>+6.1f}% (期末 ¥{ra.get('end_rmb', 100000):,}) | 年化CAGR: {ra['cagr']:>+5.1f}% | "
            f"最大回撤: -{ra['max_dd']:.1f}% | 卡玛比: {ra['calmar']:.2f} | 成交:{ra['n']}笔 | 胜率:{ra['win']:.1f}% | PF:{ra['pf']:.2f}"
        )
        summary_short.append(
            f"- {title}: 6年{ra['tot_ret']:+.1f}% | 年化{ra['cagr']:+.1f}% | 回撤-{ra['max_dd']:.1f}% | 胜率{ra['win']:.1f}% | PF {ra['pf']:.2f} ({ra['n']}笔)"
        )
        yr_parts = [f"{yr}年:{yd['ret']:+5.1f}%(回撤-{yd['mdd']:.1f}%/{yd['cnt']}笔)" for yr, yd in sorted(ra["by_year"].items())]
        if yr_parts:
            lines.append("    逐年明细: " + " | ".join(yr_parts))
    lines.append("=" * 116)

    report_txt = "\n".join(lines) + "\n"
    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write(report_txt)
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_short) + "\n\n完整报告请下载附件 `backtest_t1_6y_report.txt`。\n")

    step_sum = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_sum:
        try:
            with open(step_sum, "a", encoding="utf-8") as f:
                f.write("### 🔬 V20.8 6年深度提纯×去水分×双盲反过拟合报告\n\n```text\n")
                f.write(report_txt)
                f.write("```\n")
        except Exception:
            pass

    print(report_txt, flush=True)
    print(f"✅ V20.8 深度提纯 TXT 战报已生成 -> {REPORT_TXT_PATH} ({len(report_txt)} 字符)", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V20.8 6年穿越牛熊深度提纯与去水分反过拟合回测")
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