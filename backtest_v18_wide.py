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
# V21.8 24人投研委员会 · 「四核全积极关键词T1打假 × 负面词真逃命vs洗盘卖飞审计 × 8套持股防卖飞状态机6年赛马」
# 严格零未来函数 · 双边扣0.25%摩擦 · 跌停顺延 · 涨停无条件豁免卖出 · 21~23熊市vs24~26牛市双盲验证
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


def _get_bool_arr(s, key: str, n: int):
    arr = s.get(key)
    if arr is None:
        return np.zeros(n, dtype=bool)
    return np.asarray(arr, dtype=bool)


def _sim_exit_v219(s, dates, buy_idx: int, entry: float, mode: str, stop_ratio: float = 0.955, custom_stop_px: float = 0.0):
    """
    V21.9 6套升级版「逃命词 × 防卖飞」状态机（双边扣 0.25% 摩擦 · 跌停顺延 · 涨停豁免）：
    返回 [ret_pct, hold_days, exit_date, max_gain_pct]
      E1_S1_BASE        : 现行 D2 标杆（+3.5%卖半 · 余半保本顺5日线 · 破/落/雷/mine_all清）
      E2_S1_ZHA         : D2 + 炸板回落(touch_fail)必跑死命令
      E3_S1_PROFIT_FILT : D2 + 炸板 + 卖半后豁免单图主/雷假破（只认zj_po/luo/touch_fail/r_lei/mine_all/破5日线）
      E4_S6_BASE        : 全仓阶梯追踪原版（+3.5%保本 / +7%锁4.5% / +12%回撤5%，仅硬破/雷）
      E5_S6_KILL        : 全仓阶梯追踪终极版（E4 + 补齐 luo/zj_po/touch_fail/r_lei/mine_all 全部必跑死命令）
      E6_HYB_SPLIT      : 卖半+阶梯+真逃命融合版（+3.5%卖半，余半+7%锁4.5%/+12%回撤5% + 必跑死命令）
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

    bad_e1 = (po_cnt >= 1) | luo_any | r_lei | mine_all
    bad_e2 = bad_e1 | touch_fail
    # V21.8 实测出来的「绝对必跑死命令集合」：资金破(-4.09%) / 任意落(-2.7~-3.5%) / 炸板(-2.83%) / 雷与排雷(-1.8%)
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all
    bad_hard_s6 = (po_cnt >= 2) | r_lei | mine_all

    stop_px = round(custom_stop_px, 2) if (custom_stop_px > 0 and custom_stop_px < entry * 0.99) else round(entry * stop_ratio, 2)
    split_px = round(entry * 1.035, 2)
    be_px = round(entry * 1.002, 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    peak_px = entry
    sold_half = False
    r_locked = 0.0
    cur_stop = stop_px

    def _blend(r_rem):
        return round(0.5 * r_locked + 0.5 * r_rem, 3) if sold_half else r_rem

    for step in range(1, 36):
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

        # 1) 止损 / 保本 / 阶梯回撤止盈触发
        if ok <= cur_stop:
            return [_blend(_ret(ok)), step, dates[k], max_gain]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            return [_blend(_ret(cur_stop)), step, dates[k], max_gain]

        # 2) 分批卖半或阶梯上移止盈线
        gain_pk = (peak_px / entry - 1.0) * 100.0
        if mode in ("E4_S6_BASE", "E5_S6_KILL"):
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
            if sold_half and mode == "E6_HYB_SPLIT":
                if gain_pk >= 12.0:
                    cur_stop = max(cur_stop, round(max(entry * 1.060, peak_px * 0.950), 2))
                elif gain_pk >= 7.0:
                    cur_stop = max(cur_stop, round(max(entry * 1.045, peak_px * 0.960), 2))

        if is_zt:
            continue

        # 3) 次日走坏一秒不留
        if step == 1 and (not sold_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk], max_gain]

        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        brk5 = (m5 > 0 and ck < m5 * 0.998)

        should_exit = False
        if mode == "E1_S1_BASE":
            should_exit = brk5 or bool(bad_e1[k])
        elif mode == "E2_S1_ZHA":
            should_exit = brk5 or bool(bad_e2[k])
        elif mode == "E3_S1_PROFIT_FILT":
            should_exit = (brk5 or bool(bad_kill[k])) if sold_half else (brk5 or bool(bad_e2[k]))
        elif mode == "E4_S6_BASE":
            should_exit = bool(bad_hard_s6[k]) or (gain_pk < 3.5 and brk5)
        elif mode == "E5_S6_KILL":
            should_exit = bool(bad_kill[k]) or (gain_pk < 3.5 and (brk5 or bool(bad_e2[k])))
        elif mode == "E6_HYB_SPLIT":
            should_exit = bool(bad_kill[k]) if sold_half else (brk5 or bool(bad_e2[k]))

        if should_exit or step == 35:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_blend(_ret(sp)), sk - buy_idx, dates[sk], max_gain]

    sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
    return [_blend(_ret(sp)), sk - buy_idx, dates[sk], round((peak_px / entry - 1.0) * 100.0, 2)]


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

    # ==================== PART 1: 🏆 四核精简三核 + 扩军候选（纯启3图满血 / 突2图共振 / 攻）全要素事件 ====================
    s1_exp_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        qm = _get_bool_arr(s, "m_qi", n).astype(int) + 2 * _get_bool_arr(s, "zj_qi", n).astype(int) + 4 * _get_bool_arr(s, "rs_di_qi", n).astype(int)
        tm = _get_bool_arr(s, "m_tu", n).astype(int) + 2 * _get_bool_arr(s, "zj_tu", n).astype(int) + 4 * _get_bool_arr(s, "rs_tu", n).astype(int)
        gm = _get_bool_arr(s, "m_gong", n).astype(int) + 2 * _get_bool_arr(s, "zj_gong", n).astype(int) + 4 * _get_bool_arr(s, "rs_gong", n).astype(int)
        bp_arr = _get_bool_arr(s, "big_press", n)
        bc = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=int)
        qc, tc, gc = bc[qm], bc[tm], bc[gm]

        cand_idx = [int(x) for x in np.where((~bp_arr) & ((qc >= 2) | (tc >= 2) | (gc >= 1)))[0] if 65 <= int(x) < n - 3]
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

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            op1 = (o1 / ci - 1.0) * 100.0
            if l1 >= zt1_px - 0.005 or not (-1.0 <= op1 <= 1.0):
                continue

            r_kw = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
            eng_v21 = r_kw["pool"] if (r_kw.get("passed") and r_kw.get("pool") in ("LOW_QI", "TU_6L", "DI_TO_QI")) else ""
            prev_di2 = 1 if (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2) else 0
            is_pqi3 = 1 if (int(qc[i]) == 3 and prev_di2 == 0) else 0
            is_tu2 = 1 if (int(tc[i]) == 2) else 0
            is_gong = 1 if (int(gc[i]) >= 1) else 0

            if not (eng_v21 or is_pqi3 or is_tu2 or is_gong):
                continue

            dip05 = round(ci * 0.995, 2)
            fill_px = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
            e1 = _sim_exit_v219(s, dates, i + 1, fill_px, "E1_S1_BASE")
            if not e1:
                continue
            e2 = _sim_exit_v219(s, dates, i + 1, fill_px, "E2_S1_ZHA")
            e3 = _sim_exit_v219(s, dates, i + 1, fill_px, "E3_S1_PROFIT_FILT")
            e4 = _sim_exit_v219(s, dates, i + 1, fill_px, "E4_S6_BASE")
            e5 = _sim_exit_v219(s, dates, i + 1, fill_px, "E5_S6_KILL")
            e6 = _sim_exit_v219(s, dates, i + 1, fill_px, "E6_HYB_SPLIT")

            sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            d1_str = dates[i + 1]
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())

            pct0 = round(float(pct_arr[i]) if not np.isnan(pct_arr[i]) else 0.0, 2)
            vr5_v = round(float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.0, 2)
            win_v = round(float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0, 1)
            tn_v = round(float(s["turn"][i]) if not np.isnan(s["turn"][i]) else 4.0, 2)
            ln_v = int(s["lights"][i])
            p5_ok = 1 if (eng_v21 in ("LOW_QI", "DI_TO_QI") and (3.6 <= pct0 <= 5.0) and (win_v <= 65.0) and (0.0 < tn_v <= 5.0)) else 0
            sc_v = round(float(r_kw.get("v156_score") or r_kw.get("score") or 55.0), 1) if eng_v21 else round(58.0 + (4.0 if is_pqi3 else 0.0) + (3.0 if is_tu2 else 0.0) - tn_v * 0.4, 1)

            # s1_exp layout:
            # 0:sd, 1:d1, 2:c, 3:eng, 4:sc, 5:g3, 6:dow1, 7:is_pqi3, 8:is_tu2, 9:is_gong, 10:p5_ok,
            # 11:ln, 12:pct0, 13:vr5, 14:win, 15:tn, 16:e1, 17:e2, 18:e3, 19:e4, 20:e5, 21:e6
            s1_exp_events.append([
                d_str, d1_str, code, eng_v21, sc_v, g3_ok, dow1,
                is_pqi3, is_tu2, is_gong, p5_ok,
                ln_v, pct0, vr5_v, win_v, tn_v,
                e1, e2, e3, e4, e5, e6,
            ])

    # ==================== PART 2: 🔷 第二套 F05 精锐分歧首板狙击枪（配新逃命词 E1/E2/E5） ====================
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
        turn2, ov2 = float(h2["turnover_pct"]), float(h2["ov_ratio"])
        if turn2 <= 6.0:
            continue
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            continue
        op1 = (o1 / ci - 1.0) * 100.0
        dp15 = round(ci * 0.985, 2)

        dip_e1 = dip_e2 = dip_e5 = band_e2 = band_e5 = None
        if -3.5 <= op1 <= 1.5 and l1 <= dp15 + 1e-4:
            px_a = min(o1, dp15)
            dip_e1 = _sim_exit_v219(s, dates, i + 1, px_a, "E1_S1_BASE", stop_ratio=0.948)
            dip_e2 = _sim_exit_v219(s, dates, i + 1, px_a, "E2_S1_ZHA", stop_ratio=0.948)
            dip_e5 = _sim_exit_v219(s, dates, i + 1, px_a, "E5_S6_KILL", stop_ratio=0.948)
        if -1.5 <= op1 <= 0.5:
            px_b = min(o1, dp15) if (l1 <= dp15 + 1e-4) else o1
            band_e2 = _sim_exit_v219(s, dates, i + 1, px_b, "E2_S1_ZHA", stop_ratio=0.948)
            band_e5 = _sim_exit_v219(s, dates, i + 1, px_b, "E5_S6_KILL", stop_ratio=0.948)
        if not (dip_e1 or band_e2):
            continue
        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        d1_str = dates[i + 1]
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
        f05_events.append([
            d_str, d1_str, code, round(float(h2["score"]), 1), 1 if sr["above20"] else 0, dow1,
            round(turn2, 1), round(ov2, 1), dip_e1, dip_e2, dip_e5, band_e2, band_e5,
        ])

    # ==================== PART 3: 🩺 一键诊股「V21.9 纠偏新版」vs「V21.5 旧版」6年复测 ====================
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

            m10_i = float(ma10_a[i]) if not np.isnan(ma10_a[i]) else ci
            m20_i = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else ci
            m60_i = float(ma60_a[i]) if not np.isnan(ma60_a[i]) else ci
            avg_v20 = float(v_ma20_a[i]) if not np.isnan(v_ma20_a[i]) else float(V[i])
            hi20 = float(np.max(H[max(0, i - 20):i])) if i > 0 else ci
            hi60 = float(np.max(H[max(0, i - 60):i])) if i > 0 else ci
            res_cands = []
            if up_pk > ci * 1.015: res_cands.append(up_pk)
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

            u_s = d_s = 0.0; u_c = d_c = 0
            for kk in range(i - 9, i + 1):
                if C[kk] >= C[kk - 1]: u_s += float(V[kk]); u_c += 1
                else: d_s += float(V[kk]); d_c += 1
            avg_u = (u_s / u_c) if u_c > 0 else 0.0
            avg_d = (d_s / d_c) if d_c > 0 else max(avg_u * 0.5, 1.0)
            udv10 = (avg_u / max(avg_d, 1.0)) if avg_u > 0 else 0.6

            # 维度1: 低位安全垫 (20分)
            p250 = float(pos250_a[i]) if not np.isnan(pos250_a[i]) else 50.0
            g60 = float(gain60_a[i]) if not np.isnan(gain60_a[i]) else 0.0
            s1_sc = (9 if p250 <= 35 else (7 if p250 <= 55 else (4 if p250 <= 72 else 1)))
            s1_sc += (7 if -4.0 <= dev_pk <= 8.0 else (4 if -10.0 <= dev_pk <= 13.0 else (-3 if dev_pk >= 16.0 else 2)))
            s1_sc += (4 if -15.0 <= g60 <= 18.0 else (2 if g60 <= 35.0 else (-3 if g60 >= 55.0 else 0)))
            s1_sc = max(0, min(20, int(round(s1_sc))))

            # 维度2: 筹码与盈亏比 (25分)
            s2_sc = (8 if ov_v <= 8.0 else (6 if ov_v <= 15.0 else (3 if ov_v <= 22.0 else 0)))
            s2_sc += (7 if rr_sp >= 2.0 else (5 if rr_sp >= 1.4 else (3 if rr_sp >= 1.0 else 0)))
            s2_sc += (5 if scr_v <= 11.5 else (4 if scr_v <= 15.5 else (2 if scr_v <= 20.0 else 1)))
            s2_sc += (5 if sup_v >= 50.0 else (3 if sup_v >= 28.0 else 1))
            if ov_v >= 25.0 or rr_sp < 0.85:
                s2_sc = min(s2_sc, 6)
            s2_sc = max(0, min(25, int(round(s2_sc))))

            # 维度3(纠偏版): 撤销 RS>=5% 追高加分 & 降周线追高权重，奖励「温和跑赢 0~+5% + 低位稳生命线」
            wk_bull, wk_flat = False, True
            if i >= 49:
                wk_c = C[i - 45:i + 1:5]
                if len(wk_c) >= 10:
                    w5, w10 = float(np.mean(wk_c[-5:])), float(np.mean(wk_c[-10:]))
                    wk_bull = bool(ci >= w5 and w5 >= w10 * 0.992)
                    wk_flat = bool(ci >= w10 * 0.97)
            sr = sh_reg.get(d_str) or {"above20": True, "above60": True, "ret20": 0.0, "ret60": 0.0}
            ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
            ret60_s = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else ret20_s
            rs_ex = round(0.65 * (ret20_s - sr["ret20"]) + 0.35 * (ret60_s - sr["ret60"]), 1)
            ln_i = int(lights_a[i])
            # 纠偏 RS 分：温和跑赢(0~5%)最香给4分，小幅落后(-5~0%)给3分，严重超涨(>=8%)防追高仅给1分！
            rs_new = 4 if (0.0 <= rs_ex <= 5.0) else (3 if (-5.0 <= rs_ex < 0.0) else (2 if (5.0 < rs_ex < 8.0) else 1))
            on_m20 = 2 if (ci >= m20_i * 0.985 and ci <= m20_i * 1.06) else (1 if ci >= m20_i * 0.96 else 0)
            s3_new = max(0, min(15, (3 if wk_bull else (3 if wk_flat else 1)) + min(max(ln_i, 0), 6) + rs_new + on_m20))

            # 维度4: 量价吸筹 + 放量长上影重扣4分 + 缩量抗跌加2分
            vh_i = bool(vwap_hold_a[i])
            ret5d = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
            up_shd = max(0.0, (hi_i - max(oi, ci)) / ci * 100.0)
            vr5_20 = (float(v_ma5_a[i]) / avg_v20) if (avg_v20 > 0 and not np.isnan(v_ma5_a[i])) else 1.0
            vr1_20 = (float(V[i]) / avg_v20) if avg_v20 > 0 else 1.0
            is_upper_stall = bool(ret5d >= 0.0 and max(vr5_20, vr1_20) >= 2.0 and up_shd > 3.0)
            is_shrink_hold = bool(-3.0 <= ret5d < 0.0 and vr5_20 < 0.90)
            s4_new = (8 if udv10 >= 1.35 else (6 if udv10 >= 1.15 else (4 if udv10 >= 0.92 else 1)))
            s4_new += (4 if vh_i else 1) + (2 if (ln_i >= 4 and udv10 >= 1.15) else 0)
            if is_upper_stall:
                s4_new -= 4
            elif is_shrink_hold:
                s4_new += 2
            s4_new = max(0, min(15, int(round(s4_new))))

            # 维度6(纠偏版): 撤销僵尸股硬封顶45与20日暴跌误扣分，仅对亏损/致命排雷归0
            has_fatal = bool(v98._has_common_fatal_risk(s, i))
            avg_amt20 = float(amt_ma20_a[i]) if not np.isnan(amt_ma20_a[i]) else float(amt_wan_a[i])
            is_zombie = bool(0.0 < avg_amt20 < 3000.0)
            s6_new = 0 if (is_loss or has_fatal) else (9 if avg_amt20 >= 10000.0 else (8 if avg_amt20 >= 3000.0 else 7))

            sc_new = max(5, min(85, s1_sc + s2_sc + s3_new + s4_new + s6_new))
            if is_loss or has_fatal:
                sc_new = min(sc_new, 35)

            if sc_new < 68 and ((i // 5) % 4 != 0):
                continue

            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            d1_str = dates[i + 1]
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            op1 = (o1 / ci - 1.0) * 100.0

            ex_sup = ex_t1 = None
            if l1 < zt1_px - 0.005:
                sup_hi = round(min(first_sup * 1.008, ci * 0.996), 2)
                sup_stp = round(first_sup * 0.975, 2)
                if sup_hi > sup_stp and (o1 > sup_stp) and (l1 <= sup_hi + 1e-4) and (l1 > sup_stp):
                    fill_s = min(o1, sup_hi)
                    ex_sup = _sim_exit_v219(s, dates, i + 1, fill_s, "E2_S1_ZHA", custom_stop_px=max(sup_stp, round(fill_s * 0.955, 2)))
                if -1.0 <= op1 <= 1.0:
                    dip05 = round(ci * 0.995, 2)
                    fill_d = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
                    ex_t1 = _sim_exit_v219(s, dates, i + 1, fill_d, "E2_S1_ZHA")

            if ex_sup or ex_t1:
                diag_events.append([d_str, d1_str, code, sc_new, g3_ok, dow1, 1 if is_zombie else 0, ex_sup, ex_t1])

    return s1_exp_events, f05_events, diag_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V21.9 终极全要素联测拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    all_s1, all_f05, all_diag, br_agg = [], [], [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, f5e, de, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
            all_f05.extend(f5e)
            all_diag.extend(de)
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
        "s1_events": all_s1,
        "f05_events": all_f05,
        "diag_events": all_diag,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 四核扩军={len(all_s1)} F05={len(all_f05)} 诊股={len(all_diag)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 纯标库极速汇总器（--merge） ====================
def _calc_trade_stats(vals, extra_slip: float = 0.0):
    m = len(vals)
    if m == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "g10": 0.0, "big_l": 0.0, "hd": 0.0}
    rets = [v[0] - extra_slip for v in vals]
    hds = [v[1] for v in vals]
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

    all_s1, all_f05, all_diag, br_tot = [], [], [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
        all_s1.extend(d.get("s1_events") or [])
        all_f05.extend(d.get("f05_events") or [])
        all_diag.extend(d.get("diag_events") or [])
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

    s1_warm = [e for e in all_s1 if _is_warm_s1(e[0], e[5]) and e[6] != 4]
    f05_warm = [e for e in all_f05 if _is_warm_f05(e[0], e[4]) and e[5] != 4]
    diag_warm = [e for e in all_diag if _is_warm_s1(e[0], e[4]) and e[5] != 4]

    def _fmt_oo(nm, evs, ix, min_in=6):
        in_v = [e[ix] for e in evs if e[0] <= "2023-12-31" and e[ix]]
        out_v = [e[ix] for e in evs if e[0] >= "2024-01-01" and e[ix]]
        all_v = [e[ix] for e in evs if e[ix]]
        si, so, sa = _calc_trade_stats(in_v), _calc_trade_stats(out_v), _calc_trade_stats(all_v)
        if sa["n"] == 0:
            return f"  {nm:<44s} | 无样本"
        ok_in = (si["n"] >= min_in and si["pf"] >= 1.6 and si["avg"] > 0.35)
        ok_out = (so["n"] >= min_in and so["pf"] >= 1.6 and so["avg"] > 0.35)
        god = (si["n"] >= min_in and so["n"] >= min_in and si["pf"] >= 2.2 and so["pf"] >= 2.2 and sa["win"] >= 60.0)
        tag = "👑双盲封神" if god else ("✅双盲通过" if (ok_in and ok_out) else ("🟡偏弱待调" if (si["avg"] > 0 and so["avg"] > 0 and sa["n"] >= 15) else ("⚠️样本少" if sa["n"] < 15 else "❌淘汰")))
        si_s = f"{si['n']:3d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "  0笔"
        so_s = f"{so['n']:3d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "  0笔"
        return (
            f"  {nm:<44s} | 6年:{sa['n']:4d}笔 胜{sa['win']:4.1f}% 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} 大亏:{sa['big_l']:4.1f}% | "
            f"熊: {si_s} | 牛: {so_s} | {tag}"
        )

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 160,
        "  24人顶级实战投研委员会 · V21.9「全要素终极联合大考：四核扩军纯净增量 × 6套逃命防卖飞 × 诊股纠偏复测 × 双系统联合 × 滑点压测」",
        "=" * 160,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"样本池: 四核+扩军候选 {len(all_s1)} (暖盘 {len(s1_warm)}) | F05狙击 {len(all_f05)} (暖盘 {len(f05_warm)}) | 诊股纠偏采样 {len(all_diag)} (暖盘 {len(diag_warm)})",
        "",
    ]

    # ==================== 【一、🏆 四核扩军「纯净增量」与精细切片打假】 ====================
    lines.append("-" * 160)
    lines.append("【一、🏆 四核扩军「纯净增量」解剖（把已命中老三核的票剔除后，纯启3图满血 / 突2图共振 / 攻 到底能不能独立挣钱？）】")
    lines.append("-" * 160)
    # s1_exp: 3:eng, 7:pqi3, 8:tu2, 9:gong, 10:p5, 11:ln, 12:pct0, 13:vr5, 14:win, 15:tn, 16:e1, 17:e2
    inc_specs = [
        ("标杆·现行精简三核全部(LOW_QI/DI_TO_QI/TU_6L)", lambda e: e[3] != ""),
        ("👑标杆·极品5条(3~4灯启/底→启·涨3.6~5%·低换)", lambda e: e[10] == 1),
        ("候选1全量·纯启3图满血(~压制)", lambda e: e[7] == 1),
        ("🔥候选1纯净增量·纯启3图满血(剔除老三核!)", lambda e: e[7] == 1 and e[3] == ""),
        ("  ↳ 增量纯启3图 · 仅5~6灯(中高位)", lambda e: e[7] == 1 and e[3] == "" and e[11] >= 5),
        ("  ↳ 增量纯启3图 · 仅换手<=5%且获利<=65%", lambda e: e[7] == 1 and e[3] == "" and e[15] <= 5.0 and e[14] <= 65.0),
        ("  ↳ 增量纯启3图 · 仅量比1.1~2.0x", lambda e: e[7] == 1 and e[3] == "" and 1.1 <= e[13] <= 2.0),
        ("候选2全量·突2图共振(~压制)", lambda e: e[8] == 1),
        ("🔥候选2纯净增量·突2图共振(剔除老三核!)", lambda e: e[8] == 1 and e[3] == ""),
        ("  ↳ 增量突2图 · 仅4~5灯", lambda e: e[8] == 1 and e[3] == "" and 4 <= e[11] <= 5),
        ("  ↳ 增量突2图 · 仅6灯(量比>2x等老三核漏网)", lambda e: e[8] == 1 and e[3] == "" and e[11] == 6),
        ("  ↳ 增量突2图 · 仅换手<=5.5%且涨幅<=6%", lambda e: e[8] == 1 and e[3] == "" and e[15] <= 5.5 and e[12] <= 6.0),
        ("候选3纯净增量·攻(1+图·剔除老三核)", lambda e: e[9] == 1 and e[3] == ""),
        ("联合池A·精简三核 + 纯启3图满血", lambda e: e[3] != "" or e[7] == 1),
        ("联合池B·精简三核 + 突2图共振", lambda e: e[3] != "" or e[8] == 1),
        ("联合池AB·精简三核 + 纯启3图 + 突2图", lambda e: e[3] != "" or e[7] == 1 or e[8] == 1),
    ]
    for nm, fn in inc_specs:
        lines.append(_fmt_oo(nm, [e for e in s1_warm if fn(e)], 17))
    lines.append("")

    # ==================== 【二、🚨 6 套升级版「逃命词 × 防卖飞」卖法终极赛马】 ====================
    lines.append("-" * 160)
    lines.append("【二、🚨 6 套升级版「逃命词(含炸板/资金破/落) × 防卖飞」卖法 1对1 赛马（分别在 精简三核 & 扩军AB池 上验证！）】")
    lines.append("-" * 160)
    exit_modes = [
        (16, "E1·现行D2标杆(+3.5%卖半·5日线·破/落/雷)"),
        (17, "E2·D2+炸板必跑(补touch_fail炸板一秒清)"),
        (18, "E3·D2+炸板+卖半后豁免单图主/雷假破"),
        (19, "E4·全仓阶梯追踪原版(不卖半·仅硬破/雷)"),
        (20, "E5·全仓阶梯+真逃命死命令(补落/资金破/炸板)"),
        (21, "E6·卖半+阶梯锁利+真逃命死命令融合版"),
    ]
    core_only_w = [e for e in s1_warm if e[3] != ""]
    exp_ab_w = [e for e in s1_warm if e[3] != "" or e[7] == 1 or e[8] == 1]
    lines.append("  A) 在【精简三核王牌】上 1 对 1 对比:")
    for ix, nm in exit_modes:
        lines.append(_fmt_oo(nm, core_only_w, ix))
    lines.append("  B) 在【扩军AB池（精简三核 + 纯启3图 + 突2图）】上 1 对 1 对比:")
    for ix, nm in exit_modes:
        lines.append(_fmt_oo(nm, exp_ab_w, ix))
    lines.append("")

    # ==================== 【三、🩺 一键诊股「V21.9 纠偏新版」6 年全主板复测】 ====================
    lines.append("-" * 160)
    lines.append("【三、🩺 一键诊股「V21.9 纠偏新版」（撤RS>=5%追高加分+撤僵尸/踩踏误扣分+留长上影重扣4分）6 年单调性与双盲复测】")
    lines.append("-" * 160)
    # diag_events: 0:sd, 1:d1, 2:c, 3:sc_new, 4:g3, 5:dow1, 6:is_zombie, 7:ex_sup, 8:ex_t1
    d_bands = [
        ("纠偏≥76分 (超级高分)", lambda e: e[3] >= 76),
        ("纠偏72~75分 (优等高分)", lambda e: 72 <= e[3] <= 75),
        ("纠偏68~71分 (中上良好)", lambda e: 68 <= e[3] <= 71),
        ("纠偏62~67分 (中等观察)", lambda e: 62 <= e[3] <= 67),
        ("纠偏55~61分 (一般偏平)", lambda e: 55 <= e[3] <= 61),
        ("纠偏≤54分 (偏弱慎碰)", lambda e: e[3] <= 54),
    ]
    lines.append("  A) 暖盘非周五 · 按「锚定脚下真实第一支撑位(±0.8%) + E2」测试各分数段单调性:")
    for nm, fn in d_bands:
        lines.append(_fmt_oo(nm, [e for e in diag_warm if fn(e)], 7))
    lines.append("  B) 暖盘非周五 · 剔除僵尸股(<3000万)后高分带双盲核验（真实支撑低吸 vs T1动态买带）:")
    lines.append(_fmt_oo("纠偏>=74分(非僵尸) × 次日真实支撑低吸+E2", [e for e in diag_warm if e[3] >= 74 and e[6] == 0], 7))
    lines.append(_fmt_oo("纠偏>=72分(非僵尸) × 次日真实支撑低吸+E2", [e for e in diag_warm if e[3] >= 72 and e[6] == 0], 7))
    lines.append(_fmt_oo("纠偏>=74分(非僵尸) × T1动态买带+E2", [e for e in diag_warm if e[3] >= 74 and e[6] == 0], 8))
    lines.append("")

    # ==================== 【四、🔷 第二套 F05 狙击枪配新逃命词 E2/E5 复核】 ====================
    lines.append("-" * 160)
    lines.append("【四、🔷 第二套「F05 精锐分歧首板狙击枪」配新逃命词（E2/E5 补炸板/落/资金破）复核】")
    lines.append("-" * 160)
    # f05: 0:sd, 1:d1, 2:c, 3:sc, 4:sh20, 5:dow1, 6:turn, 7:ov, 8:dip_e1, 9:dip_e2, 10:dip_e5, 11:band_e2, 12:band_e5
    f05_king = [e for e in f05_warm if e[6] > 10.0]
    f05_vac = [e for e in f05_warm if e[6] > 6.0 and e[7] <= 5.0]
    lines.append(_fmt_oo("F05王牌(换手>10%) × -1.5% + E1标杆", f05_king, 8, min_in=4))
    lines.append(_fmt_oo("F05王牌(换手>10%) × -1.5% + E2(加炸板)", f05_king, 9, min_in=4))
    lines.append(_fmt_oo("F05王牌(换手>10%) × -1.5% + E5(阶梯+死命令)", f05_king, 10, min_in=4))
    lines.append(_fmt_oo("F05王牌(换手>10%) × 动态带 + E5(阶梯+死命令)", f05_king, 12, min_in=4))
    lines.append(_fmt_oo("F05真空(换手>6%+压顶<=5%) × -1.5% + E1标杆", f05_vac, 8, min_in=4))
    lines.append(_fmt_oo("F05真空(换手>6%+压顶<=5%) × -1.5% + E2(加炸板)", f05_vac, 9, min_in=4))
    lines.append(_fmt_oo("F05真空(换手>6%+压顶<=5%) × -1.5% + E5(阶梯+死命令)", f05_vac, 10, min_in=4))
    lines.append("")

    # ==================== 【五、💰 终极 ¥100,000 真实复利账户 6 年全家桶大决战 + 0.40% 极限滑点压测】 ====================
    lines.append("-" * 160)
    lines.append("【五、💰 终极 ¥100,000 真实复利账户 6 年全家桶大决战（含 0.25% 标准摩擦 & 0.40% 极限滑点压力测试！）】")
    lines.append("-" * 160)

    def _mk_s1_tr(sub, ix, w_base, boost_p5=False, dyn_w=False):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            sc = float(e[4]) + (30.0 if (boost_p5 and e[10] == 1) else 0.0) + (15.0 if e[3] != "" else 0.0)
            w = w_base
            if dyn_w:
                w = 0.500 if e[10] == 1 else (0.333 if e[3] != "" else 0.250)
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": sc, "w": w})
        return out

    def _mk_f05_tr(sub, ix, w_base):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": float(e[3]) - 5.0, "w": w_base})
        return out

    def _mk_diag_tr(sub, ix, w_base):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": float(e[3]), "w": w_base})
        return out

    pool_a = [e for e in s1_warm if e[3] != "" or e[7] == 1]
    pool_b = [e for e in s1_warm if e[3] != "" or e[8] == 1]
    f05_best_tr_3 = _mk_f05_tr([e for e in f05_warm if e[6] > 10.0], 12, 0.333) + _mk_f05_tr([e for e in f05_warm if e[6] <= 10.0 and e[7] <= 5.0], 9, 0.333)
    f05_best_tr_2 = _mk_f05_tr([e for e in f05_warm if e[6] > 10.0], 12, 0.500) + _mk_f05_tr([e for e in f05_warm if e[6] <= 10.0 and e[7] <= 5.0], 9, 0.500)
    f05_best_tr_25 = _mk_f05_tr([e for e in f05_warm if e[6] > 10.0], 12, 0.250) + _mk_f05_tr([e for e in f05_warm if e[6] <= 10.0 and e[7] <= 5.0], 9, 0.250)

    acct_specs = [
        ("01·标杆·精简三核 + E1现行D2 [2槽]", _mk_s1_tr(core_only_w, 16, 0.500), 2, 0.500),
        ("02·标杆·精简三核 + E1现行D2 [3槽]", _mk_s1_tr(core_only_w, 16, 0.333), 3, 0.333),
        ("03·精简三核 + E2(D2+炸板必跑) [2槽]", _mk_s1_tr(core_only_w, 17, 0.500, boost_p5=True), 2, 0.500),
        ("04·精简三核 + E3(D2+炸板+浮盈豁免假破) [2槽]", _mk_s1_tr(core_only_w, 18, 0.500, boost_p5=True), 2, 0.500),
        ("05·精简三核 + E5(全仓阶梯+真逃命死命令) [2槽]", _mk_s1_tr(core_only_w, 20, 0.500, boost_p5=True), 2, 0.500),
        ("06·精简三核 + E5(全仓阶梯+真逃命死命令) [3槽]", _mk_s1_tr(core_only_w, 20, 0.333, boost_p5=True), 3, 0.333),
        ("07·精简三核 + E6(卖半+阶梯+真逃命) [2槽]", _mk_s1_tr(core_only_w, 21, 0.500, boost_p5=True), 2, 0.500),
        ("08·扩军A(三核+纯启3图满血) + E2 [2槽]", _mk_s1_tr(pool_a, 17, 0.500, boost_p5=True), 2, 0.500),
        ("09·扩军B(三核+突2图共振) + E2 [2槽]", _mk_s1_tr(pool_b, 17, 0.500, boost_p5=True), 2, 0.500),
        ("10·扩军AB(三核+纯启3图+突2图) + E2 [2槽]", _mk_s1_tr(exp_ab_w, 17, 0.500, boost_p5=True), 2, 0.500),
        ("11·扩军AB(三核+纯启3图+突2图) + E2 [3槽]", _mk_s1_tr(exp_ab_w, 17, 0.333, boost_p5=True), 3, 0.333),
        ("12·扩军AB(三核+纯启3图+突2图) + E5(阶梯+死命令) [2槽]", _mk_s1_tr(exp_ab_w, 20, 0.500, boost_p5=True), 2, 0.500),
        ("13·👑联合A(精简三核E2 + F05双精锐) [2槽]", _mk_s1_tr(core_only_w, 17, 0.500, boost_p5=True) + f05_best_tr_2, 2, 0.500),
        ("14·👑联合A(精简三核E2 + F05双精锐) [3槽]", _mk_s1_tr(core_only_w, 17, 0.333, boost_p5=True) + f05_best_tr_3, 3, 0.333),
        ("15·👑联合B(扩军ABE2 + F05双精锐) [2槽]", _mk_s1_tr(exp_ab_w, 17, 0.500, boost_p5=True) + f05_best_tr_2, 2, 0.500),
        ("16·👑联合B(扩军ABE2 + F05双精锐) [3槽]", _mk_s1_tr(exp_ab_w, 17, 0.333, boost_p5=True) + f05_best_tr_3, 3, 0.333),
        ("17·👑分级重仓(极品5条50%+三核33%+扩军/F05各25%) [3槽]", _mk_s1_tr(exp_ab_w, 17, 0.333, boost_p5=True, dyn_w=True) + f05_best_tr_25, 3, 0.333),
        ("18·🩺诊股纠偏新版>=72分(非僵尸·真实支撑+E2) [3槽]", _mk_diag_tr([e for e in diag_warm if e[3] >= 72 and e[6] == 0], 7, 0.333), 3, 0.333),
    ]

    summ_accts = []
    for nm, trs, m_s, dw in acct_specs:
        ac = _sim_account_curve(trs, max_slots=m_s, default_w=dw, extra_slip=0.0)
        ac_stress = _sim_account_curve(trs, max_slots=m_s, default_w=dw, extra_slip=0.15)  # 0.25% + 0.15% = 0.40% 极限压测
        lines.append(f"{nm}")
        lines.append(
            f"  ▶ [0.25%标准] 总收益:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | {ac['n']:3d}笔 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f} 均持:{ac['avg_hd']:.1f}天"
        )
        lines.append(
            f"  ▶ [0.40%压测] 总收益:{ac_stress['tot_ret']:+6.1f}% (年化{ac_stress['cagr']:+5.1f}% / 回撤-{ac_stress['mdd']:4.1f}% / 卡玛{ac_stress['calmar']:4.2f} / PF{ac_stress['pf']:4.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"    逐年明细: {yr_s}")
        summ_accts.append((nm, ac, ac_stress))

    lines.append("=" * 160)

    os.makedirs("docs", exist_ok=True)
    with open("docs/backtest_t1_6y_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🏆 V21.9「全要素终极联合大考」6年回测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 四核+扩军: **{len(all_s1)}** | F05: **{len(all_f05)}** | 诊股纠偏: **{len(all_diag)}** | 最慢分片: **{max_elapsed:.1f}s**",
        "### 💰 终极账户榜单（按 6 年总收益与卡玛比）",
    ]
    for nm, ac, ac_st in sorted(summ_accts, key=lambda x: x[1]["tot_ret"], reverse=True)[:10]:
        s_lines.append(
            f"- **{nm}**: 6年 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | PF {ac['pf']:.2f} | 0.40%压测 **{ac_st['tot_ret']:+.1f}%**"
        )
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整6年全要素终极报告。")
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