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


def _sim_hold_variant(s, dates, buy_idx: int, entry: float, mode: str):
    """
    8 套「持股防卖飞」状态机统一零水分撮合器（双边扣 0.25% 摩擦 · 跌停顺延 · 涨停豁免卖出）：
    返回 [ret_pct, hold_days, exit_date, max_gain_pct]
      S1_D2_STD    : 现行 D2 标杆（+3.5%卖半+余半保本顺5日线，见破/落/雷任意红牌清）
      S2_NO_LUO1   : D2 忽略单图「落」（仅真破/雷/2+图落/破5日线才走，专测单图落是不是卖飞元凶）
      S3_PURE_MA5  : D2 极简纯均线版（无视所有落与单图红牌，仅守-4.5%硬损/次日-2%压均价/破5日线/mine_all）
      S4_MA10_PRO  : 盈利垫切10日线防卖飞（+3.5%卖半后，余半改顺10日线拿+保本+1%，容忍洗破5日线）
      S5_SPLIT3_M10: 只卖1/3留2/3骑大牛（+3.5%先卖1/3，余2/3保本顺10日线；浮盈>=8%抬利润垫+4%）
      S6_D3_TRAIL  : 全仓阶梯回撤追踪不提前卖半（+3.5%保本，+7%锁+4.5%，+12%后高点回撤-5%离场，仅认硬破/雷）
      S7_MA5_2DAY  : 破5日线防假摔双确认（破5日线需压均价/大阴-2%或连破2天才走，过滤尾盘骗筹码）
      S8_SMART_HYB : 智能双轨（+3.5%卖半，余半浮盈<8%守5日线，浮盈>=8%切10日线，且忽略单图落）
    """
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5 = s["ma5"]
    ma10 = s["ma10"]
    vwap_hold = s["vwap_hold"]

    po_cnt = _get_bool_arr(s, "m_po", n).astype(int) + _get_bool_arr(s, "zj_po", n).astype(int) + _get_bool_arr(s, "r_po", n).astype(int)
    luo_cnt = _get_bool_arr(s, "m_luo", n).astype(int) + _get_bool_arr(s, "zj_luo", n).astype(int) + _get_bool_arr(s, "r_luo", n).astype(int)
    r_lei = _get_bool_arr(s, "r_lei", n)
    mine_all = _get_bool_arr(s, "mine_all", n)

    bad_all = (po_cnt >= 1) | (luo_cnt >= 1) | r_lei | mine_all
    bad_no_luo1 = (po_cnt >= 1) | (luo_cnt >= 2) | r_lei | mine_all
    bad_hard_only = (po_cnt >= 2) | r_lei | mine_all

    stop_px = round(entry * 0.955, 2)
    split_px = round(entry * 1.035, 2)
    be_px = round(entry * 1.002, 2)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    peak_px = entry
    sold_frac = 0.0
    r_locked = 0.0
    cur_stop = stop_px
    ma5_brk_streak = 0

    def _blend(r_rem):
        if sold_frac > 0.0:
            return round(sold_frac * r_locked + (1.0 - sold_frac) * r_rem, 3)
        return r_rem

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

        # 1) 止损/保本/阶梯回撤止盈触发
        if ok <= cur_stop:
            return [_blend(_ret(ok)), step, dates[k], max_gain]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            return [_blend(_ret(cur_stop)), step, dates[k], max_gain]

        # 2) 分批卖半/卖1/3 或 阶梯上移止盈线
        gain_pk = (peak_px / entry - 1.0) * 100.0
        if mode == "S6_D3_TRAIL":
            if gain_pk >= 12.0:
                cur_stop = max(cur_stop, round(max(entry * 1.060, peak_px * 0.950), 2))
            elif gain_pk >= 7.0:
                cur_stop = max(cur_stop, round(max(entry * 1.045, peak_px * 0.960), 2))
            elif gain_pk >= 3.5:
                cur_stop = max(cur_stop, round(entry * 1.003, 2))
        else:
            if sold_frac == 0.0 and hk >= split_px:
                sold_frac = (1.0 / 3.0) if mode == "S5_SPLIT3_M10" else 0.5
                r_locked = _ret(max(ok, split_px))
                cur_stop = round(entry * 1.010, 2) if mode == "S4_MA10_PRO" else be_px
                if lk <= cur_stop and ok < split_px and not _is_close_dt(C, L, k):
                    return [_blend(_ret(cur_stop)), step, dates[k], max_gain]
            if sold_frac > 0.0 and mode in ("S5_SPLIT3_M10", "S8_SMART_HYB") and gain_pk >= 8.0:
                cur_stop = max(cur_stop, round(entry * 1.040, 2))

        # 涨停封板无条件豁免卖出（绝不卖飞连板妖股！）
        if is_zt:
            ma5_brk_streak = 0
            continue

        # 3) 次日走坏一秒不留（买后次日收盘跌超-2%且压在均价线下）
        if step == 1 and sold_frac == 0.0 and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk], max_gain]

        # 4) 均线与负面关键词离场判断
        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        m10 = float(ma10[k]) if not np.isnan(ma10[k]) else 0.0
        brk5 = (m5 > 0 and ck < m5 * 0.998)
        brk10 = (m10 > 0 and ck < m10 * 0.998)
        pct_k = (ck / float(C[k - 1]) - 1.0) * 100.0 if C[k - 1] > 0 else 0.0
        ma5_brk_streak = (ma5_brk_streak + 1) if brk5 else 0

        should_exit = False
        if mode == "S1_D2_STD":
            should_exit = brk5 or bool(bad_all[k])
        elif mode == "S2_NO_LUO1":
            should_exit = brk5 or bool(bad_no_luo1[k])
        elif mode == "S3_PURE_MA5":
            should_exit = brk5 or bool(mine_all[k]) or bool(r_lei[k])
        elif mode == "S4_MA10_PRO":
            should_exit = (brk10 or bool(bad_hard_only[k])) if sold_frac > 0.0 else (brk5 or bool(bad_no_luo1[k]))
        elif mode == "S5_SPLIT3_M10":
            should_exit = (brk10 or bool(bad_hard_only[k])) if sold_frac > 0.0 else (brk5 or bool(bad_no_luo1[k]))
        elif mode == "S6_D3_TRAIL":
            should_exit = bool(bad_hard_only[k]) or (gain_pk < 3.5 and brk5)
        elif mode == "S7_MA5_2DAY":
            confirm_brk5 = (ma5_brk_streak >= 2) or (brk5 and (pct_k <= -2.0 or (not bool(vwap_hold[k]))))
            should_exit = confirm_brk5 or bool(bad_no_luo1[k])
        elif mode == "S8_SMART_HYB":
            if sold_frac > 0.0 and gain_pk >= 8.0:
                should_exit = brk10 or bool(bad_hard_only[k])
            else:
                should_exit = brk5 or bool(bad_no_luo1[k])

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
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    pct_arr = s["pct"]
    ma5, ma10, ma20 = s["ma5"], s["ma10"], s["ma20"]
    lights_arr = s["lights"]
    vwap_hold_arr = s["vwap_hold"]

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
        return [], [], [], daily_br, n

    # 全积极关键词三图位掩码 (bit0=主图, bit1=资金, bit2=雷达)
    qm = _get_bool_arr(s, "m_qi", n).astype(int) + 2 * _get_bool_arr(s, "zj_qi", n).astype(int) + 4 * _get_bool_arr(s, "rs_di_qi", n).astype(int)
    tm = _get_bool_arr(s, "m_tu", n).astype(int) + 2 * _get_bool_arr(s, "zj_tu", n).astype(int) + 4 * _get_bool_arr(s, "rs_tu", n).astype(int)
    gm = _get_bool_arr(s, "m_gong", n).astype(int) + 2 * _get_bool_arr(s, "zj_gong", n).astype(int) + 4 * _get_bool_arr(s, "rs_gong", n).astype(int)
    um = _get_bool_arr(s, "m_tui", n).astype(int) + 2 * _get_bool_arr(s, "zj_tui", n).astype(int) + 4 * _get_bool_arr(s, "rs_tui", n).astype(int)
    xm = _get_bool_arr(s, "m_xi", n).astype(int) + 2 * _get_bool_arr(s, "zj_xi", n).astype(int) + 4 * _get_bool_arr(s, "rs_xi", n).astype(int)
    bm = _get_bool_arr(s, "m_di", n).astype(int) + 2 * _get_bool_arr(s, "zj_di", n).astype(int) + 4 * _get_bool_arr(s, "rs_di", n).astype(int)

    # 全负面关键词数组（逐一独立拆解！）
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
    luo_cnt = m_luo.astype(int) + zj_luo.astype(int) + r_luo.astype(int)
    bp_arr = _get_bool_arr(s, "big_press", n)

    bc = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=int)
    qc, tc, gc, uc, xc, dc = bc[qm], bc[tm], bc[gm], bc[um], bc[xm], bc[bm]

    # ==================== PART A: 全积极关键词 T1 动态买带(-1%~+1%) 谁赚钱、谁亏钱 ====================
    cand_mask = (
        ((qc >= 1) & (~bp_arr)) | ((tc >= 1) & (~bp_arr)) | ((gc >= 1) & (~bp_arr))
        | (qc >= 2) | (tc >= 2) | (gc >= 2) | (uc >= 2) | (xc >= 2) | (dc >= 2)
    )
    cand_idx = [int(x) for x in np.where(cand_mask)[0] if 65 <= int(x) < n - 6]
    dyn_liq = v98.calc_dynamic_liq_floor(mv_today)

    pos_kw_events = []
    hold_race_events = []
    neg_exit_events = []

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
        dip05 = round(ci * 0.995, 2)
        fill_px = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1

        ex_s1 = _sim_hold_variant(s, dates, buy_idx=i + 1, entry=fill_px, mode="S1_D2_STD")
        if not ex_s1:
            continue

        r_kw = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
        eng_v21 = r_kw["pool"] if (r_kw.get("passed") and r_kw.get("pool") in ("LOW_QI", "TU_6L", "DI_TO_QI")) else ""

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        d1_str = dates[i + 1]
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
        prev_di2 = 1 if (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2) else 0
        sc_v = round(float(r_kw.get("v156_score") or r_kw.get("score") or 50.0), 1) if eng_v21 else 50.0

        # 紧凑数组存全积极关键词事件
        # 0:sd, 1:d1, 2:c, 3:eng, 4:g3, 5:dow1, 6:q, 7:t, 8:g, 9:u, 10:x, 11:b, 12:pd, 13:ln, 14:bp, 15:ex_s1
        pos_kw_events.append([
            d_str, d1_str, code, eng_v21, g3_ok, dow1,
            int(qm[i]), int(tm[i]), int(gm[i]), int(um[i]), int(xm[i]), int(bm[i]),
            prev_di2, int(lights_arr[i]), 1 if bool(bp_arr[i]) else 0, ex_s1,
        ])

        # ==================== PART B: 8 套持股防卖飞状态机 1对1 赛马（在现行精简三核王牌上实测！） ====================
        if eng_v21 in ("LOW_QI", "TU_6L", "DI_TO_QI"):
            ex_s2 = _sim_hold_variant(s, dates, i + 1, fill_px, "S2_NO_LUO1")
            ex_s3 = _sim_hold_variant(s, dates, i + 1, fill_px, "S3_PURE_MA5")
            ex_s4 = _sim_hold_variant(s, dates, i + 1, fill_px, "S4_MA10_PRO")
            ex_s5 = _sim_hold_variant(s, dates, i + 1, fill_px, "S5_SPLIT3_M10")
            ex_s6 = _sim_hold_variant(s, dates, i + 1, fill_px, "S6_D3_TRAIL")
            ex_s7 = _sim_hold_variant(s, dates, i + 1, fill_px, "S7_MA5_2DAY")
            ex_s8 = _sim_hold_variant(s, dates, i + 1, fill_px, "S8_SMART_HYB")
            hold_race_events.append([
                d_str, d1_str, code, eng_v21, sc_v, g3_ok, dow1,
                ex_s1, ex_s2, ex_s3, ex_s4, ex_s5, ex_s6, ex_s7, ex_s8,
            ])

        # ==================== PART C: 持仓期间「负面关键词 & 破位信号」真逃命 vs 假摔卖飞审计 ====================
        # 对所有 2+图 启/突 买进后的持仓第 1~10 天逐日追踪，首次出现各类负面/破位信号时，测量往后3天和5天的真实走势！
        if (qc[i] >= 2 or tc[i] >= 2) and (not bool(bp_arr[i])):
            seen_sig = set()
            for step in range(1, 11):
                k = i + 1 + step
                if k + 5 >= n:
                    break
                ck = float(C[k])
                if ck <= 0:
                    continue
                if _is_zt_bar(H, C, k):
                    continue
                # 如果已经跌破-6%说明早就该硬止损了，不再计入中继负面词统计
                cur_pnl = (ck / fill_px - 1.0) * 100.0
                if cur_pnl <= -6.0:
                    break

                # 计算若当天收盘没跑，往后 3 天 & 5 天的真实收益、最大回撤与最高反拉（卖飞）！
                c_k3 = float(C[k + 3])
                c_k5 = float(C[k + 5])
                ret3 = round((c_k3 / ck - 1.0) * 100.0, 2)
                ret5 = round((c_k5 / ck - 1.0) * 100.0, 2)
                max_hi5 = round((float(np.max(H[k + 1: k + 6])) / ck - 1.0) * 100.0, 2)
                min_lo5 = round((float(np.min(L[k + 1: k + 6])) / ck - 1.0) * 100.0, 2)

                m5_k = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
                m10_k = float(ma10[k]) if not np.isnan(ma10[k]) else 0.0
                m20_k = float(ma20[k]) if not np.isnan(ma20[k]) else 0.0
                ln_drop = int(lights_arr[k - 1]) - int(lights_arr[k])

                # 枚举当天触发的所有负面/破位信号
                fired = []
                if bool(m_po[k]): fired.append("m_po")
                if bool(zj_po[k]): fired.append("zj_po")
                if bool(r_po[k]): fired.append("r_po")
                if int(po_cnt[k]) == 1: fired.append("po_1")
                if int(po_cnt[k]) >= 2: fired.append("po_2p")
                if bool(m_luo[k]): fired.append("m_luo")
                if bool(zj_luo[k]): fired.append("zj_luo")
                if bool(r_luo[k]): fired.append("r_luo")
                if int(luo_cnt[k]) == 1: fired.append("luo_1")
                if int(luo_cnt[k]) >= 2: fired.append("luo_2p")
                if bool(r_lei[k]): fired.append("r_lei")
                if bool(mine_all[k]): fired.append("mine_all")
                if bool(touch_fail[k]): fired.append("touch_fail")
                if m5_k > 0 and ck < m5_k * 0.998: fired.append("brk_ma5")
                if m10_k > 0 and ck < m10_k * 0.998: fired.append("brk_ma10")
                if m20_k > 0 and ck < m20_k * 0.998: fired.append("brk_ma20")
                if ln_drop >= 2: fired.append("lights_drop2")
                if (not bool(vwap_hold_arr[k])) and (float(pct_arr[k]) <= -2.0): fired.append("vwap_weak_dn2")

                has_profit = 1 if cur_pnl >= 3.0 else 0
                for sig_k in fired:
                    if sig_k in seen_sig:
                        continue
                    seen_sig.add(sig_k)
                    neg_exit_events.append([dates[k], sig_k, g3_ok, has_profit, ret3, ret5, max_hi5, min_lo5])

    return pos_kw_events, hold_race_events, neg_exit_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V21.8 四核积极词×负面逃命词×8套防卖飞拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    all_pos, all_race, all_neg, br_agg = [], [], [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for pe, re_l, ne, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_pos.extend(pe)
            all_race.extend(re_l)
            all_neg.extend(ne)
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
        "pos_events": all_pos,
        "race_events": all_race,
        "neg_events": all_neg,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 积极词={len(all_pos)} 赛马={len(all_race)} 负面词={len(all_neg)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 纯标库极速汇总器（--merge） ====================
_BIT_CNT = [0, 1, 1, 2, 1, 2, 2, 3]


def _calc_trade_stats(vals):
    m = len(vals)
    if m == 0:
        return {"n": 0, "win": 0.0, "avg": 0.0, "pf": 0.0, "g10": 0.0, "g20": 0.0, "big_l": 0.0, "hd": 0.0, "avg_max": 0.0}
    rets = [v[0] for v in vals]
    hds = [v[1] for v in vals]
    mxs = [v[3] for v in vals if len(v) >= 4]
    win_r = sum(1 for r in rets if r > 0) / m * 100.0
    avg_r = sum(rets) / m
    gp = sum(r for r in rets if r > 0)
    gl = abs(sum(r for r in rets if r < 0))
    pf = (gp / gl) if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    g10 = sum(1 for r in rets if r >= 10.0) / m * 100.0
    g20 = sum(1 for r in rets if r >= 20.0) / m * 100.0
    big_l = sum(1 for r in rets if r <= -3.5) / m * 100.0
    avg_max = (sum(mxs) / len(mxs)) if mxs else 0.0
    return {
        "n": m, "win": round(win_r, 1), "avg": round(avg_r, 3), "pf": round(min(pf, 99.9), 2),
        "g10": round(g10, 1), "g20": round(g20, 1), "big_l": round(big_l, 1),
        "hd": round(sum(hds) / m, 1), "avg_max": round(avg_max, 2),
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

    all_pos, all_race, all_neg, br_tot = [], [], [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
        all_pos.extend(d.get("pos_events") or [])
        all_race.extend(d.get("race_events") or [])
        all_neg.extend(d.get("neg_events") or [])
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

    # pos_events: 0:sd, 1:d1, 2:c, 3:eng, 4:g3, 5:dow1, 6:q, 7:t, 8:g, 9:u, 10:x, 11:b, 12:pd, 13:ln, 14:bp, 15:ex_s1
    pos_warm = [e for e in all_pos if _is_warm(e[0], e[4]) and e[5] != 4]
    # race_events: 0:sd, 1:d1, 2:c, 3:eng, 4:sc, 5:g3, 6:dow1, 7..14: S1..S8
    race_warm = [e for e in all_race if _is_warm(e[0], e[5]) and e[6] != 4]

    def _fmt_kw_oo(nm, evs):
        in_v = [e[15] for e in evs if e[0] <= "2023-12-31"]
        out_v = [e[15] for e in evs if e[0] >= "2024-01-01"]
        all_v = [e[15] for e in evs]
        si, so, sa = _calc_trade_stats(in_v), _calc_trade_stats(out_v), _calc_trade_stats(all_v)
        if sa["n"] == 0:
            return f"  {nm:<36s} | 无样本"
        ok_in = (si["n"] >= 8 and si["pf"] >= 1.6 and si["avg"] > 0.35)
        ok_out = (so["n"] >= 8 and so["pf"] >= 1.6 and so["avg"] > 0.35)
        god = (si["n"] >= 8 and so["n"] >= 8 and si["pf"] >= 2.2 and so["pf"] >= 2.2 and sa["win"] >= 60.0)
        tag = "👑真能赚钱·封神" if god else ("✅能赚钱·双盲过" if (ok_in and ok_out) else ("🟡微正偏弱" if (si["avg"] > 0 and so["avg"] > 0 and sa["n"] >= 20) else ("⚠️样本少" if sa["n"] < 20 else "🔴不能买·淘汰")))
        si_s = f"{si['n']:3d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "  0笔"
        so_s = f"{so['n']:3d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "  0笔"
        return (
            f"  {nm:<36s} | 6年:{sa['n']:4d}笔 胜{sa['win']:4.1f}% 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} 破10%:{sa['g10']:4.1f}% | "
            f"21~23内: {si_s} | 24~26外: {so_s} | {tag}"
        )

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 158,
        "  24人顶级实战投研委员会 · V21.8「四核积极关键词T1打假 × 负面词真逃命vs洗盘卖飞审计 × 8套持股防卖飞赛马」6年报告",
        "=" * 158,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"样本规模: 积极关键词T1进买带 {len(all_pos)} 次(暖盘非周五 {len(pos_warm)}) | 三核防卖飞赛马 {len(all_race)} 次(暖盘 {len(race_warm)}) | 持仓负面词事件 {len(all_neg)} 次",
        "统一交易口径: 次日T1动态买带(-1.0%~+1.0%)成交 · 双边扣0.25%费税滑点 · 跌停顺延 · 涨停无条件豁免卖出",
        "",
    ]

    # ==================== 【一、🟢 积极关键词 T1 次日进买带打假：哪些真能挣钱、哪些不行？】 ====================
    lines.append("-" * 158)
    lines.append("【一、🟢 全部积极关键词（次日 T1 动态买带 -1%~+1% + D2 卖法）6 年打假：哪些真能挣钱、哪些不行？】")
    lines.append("-" * 158)
    kw_specs = [
        ("🏆精简三核·低灯启(LOW_QI·3~4灯)", lambda e: e[3] == "LOW_QI"),
        ("🏆精简三核·底→启(DI_TO_QI·3~4灯)", lambda e: e[3] == "DI_TO_QI"),
        ("🏆精简三核·6灯强突(TU_6L·6灯)", lambda e: e[3] == "TU_6L"),
        ("纯启(无近底)·1图独亮(~压制)", lambda e: _BIT_CNT[e[6]] == 1 and e[12] == 0 and e[14] == 0),
        ("纯启(无近底)·2图共振(~压制)", lambda e: _BIT_CNT[e[6]] == 2 and e[12] == 0 and e[14] == 0),
        ("纯启(无近底)·3图满血(~压制)", lambda e: _BIT_CNT[e[6]] == 3 and e[12] == 0 and e[14] == 0),
        ("底→启(近5日底)·2图共振(~压制)", lambda e: _BIT_CNT[e[6]] == 2 and e[12] == 1 and e[14] == 0),
        ("底→启(近5日底)·3图满血(~压制)", lambda e: _BIT_CNT[e[6]] == 3 and e[12] == 1 and e[14] == 0),
        ("突·1图独亮(~压制)", lambda e: _BIT_CNT[e[7]] == 1 and e[14] == 0),
        ("突·2图共振(~压制)", lambda e: _BIT_CNT[e[7]] == 2 and e[14] == 0),
        ("突·3图满血(~压制)", lambda e: _BIT_CNT[e[7]] == 3 and e[14] == 0),
        ("攻·1图独亮(~压制)", lambda e: _BIT_CNT[e[8]] == 1 and e[14] == 0),
        ("攻·2+图共振(~压制)", lambda e: _BIT_CNT[e[8]] >= 2 and e[14] == 0),
        ("推·2图共振", lambda e: _BIT_CNT[e[9]] == 2),
        ("推·3图满血", lambda e: _BIT_CNT[e[9]] == 3),
        ("吸·2图共振(含4灯水滴吸)", lambda e: _BIT_CNT[e[10]] == 2),
        ("吸·3图满血", lambda e: _BIT_CNT[e[10]] == 3),
        ("吸·4灯2+图(~压制·旧水滴吸)", lambda e: _BIT_CNT[e[10]] >= 2 and e[13] == 4 and e[14] == 0),
        ("底(当日探底)·2图共振", lambda e: _BIT_CNT[e[11]] == 2),
        ("底(当日探底)·3图满血", lambda e: _BIT_CNT[e[11]] == 3),
        ("叠加·启(>=1)+突(>=1)双核同亮", lambda e: _BIT_CNT[e[6]] >= 1 and _BIT_CNT[e[7]] >= 1),
    ]
    lines.append("  A) 暖盘总闸下（G3季线 + 广度>=45% + 非周五买 · 实盘真正开仓口径）:")
    for nm, fn in kw_specs:
        lines.append(_fmt_kw_oo(nm, [e for e in pos_warm if fn(e)]))
    lines.append("  B) 全样本裸K（2021~2026不限大盘，测纯关键词本身硬实力）:")
    for nm, fn in kw_specs:
        lines.append(_fmt_kw_oo(nm, [e for e in all_pos if fn(e)]))
    lines.append("")

    # ==================== 【二、🚨 持仓负面关键词 & 破位信号审计：哪些真该立刻跑、哪些一跑就卖飞？】 ====================
    lines.append("-" * 158)
    lines.append("【二、🚨 持仓中出现负面关键词 / 破位信号审计（衡量“如果当天收盘不跑，往后3天/5天是继续大跌还是反拉卖飞？”）】")
    lines.append("-" * 158)
    neg_meta = [
        ("po_2p", "🔴 2+图「破」共振 (多图破位)"),
        ("m_po", "主图「破」"),
        ("zj_po", "资金「破」"),
        ("r_po", "雷达「破」"),
        ("po_1", "单图「破」(仅1张图亮破)"),
        ("luo_2p", "🟠 2+图「落」共振 (多图冲高回落)"),
        ("m_luo", "主图「落」"),
        ("zj_luo", "资金「落」"),
        ("r_luo", "雷达「落」"),
        ("luo_1", "单图「落」(仅1张图亮落)"),
        ("r_lei", "⚡ 雷达「雷」"),
        ("mine_all", "💣 排雷全集 (mine_all)"),
        ("touch_fail", "💥 盘中炸板回落 (touch_fail)"),
        ("brk_ma5", "📉 收盘跌破 5 日均线"),
        ("brk_ma10", "📉 收盘跌破 10 日均线"),
        ("brk_ma20", "📉 收盘跌破 20 日生命线"),
        ("lights_drop2", "💡 六灯单日骤灭 >=2 盏"),
        ("vwap_weak_dn2", "🌊 当日大跌<=-2% 且压在均价线下"),
    ]
    by_sig = defaultdict(list)
    for ev in all_neg:
        by_sig[ev[1]].append(ev)

    def _fmt_neg_row(lbl, arr):
        m = len(arr)
        if m == 0:
            return f"  {lbl:<34s} | 无样本"
        a3 = sum(x[4] for x in arr) / m
        a5 = sum(x[5] for x in arr) / m
        dn3_rate = sum(1 for x in arr if x[5] <= -3.0) / m * 100.0
        drop_prob = sum(1 for x in arr if x[5] < 0.0) / m * 100.0
        # 卖飞定义：如果你今天跑了，结果后5天没跌破-3%且冲高反拉 >= +5%！
        fly_rate = sum(1 for x in arr if (x[6] >= 5.0 and x[7] > -3.0)) / m * 100.0
        avg_hi5 = sum(x[6] for x in arr) / m
        avg_lo5 = sum(x[7] for x in arr) / m
        if a5 <= -0.60 or (dn3_rate >= 34.0 and a5 < 0):
            verdict = "🔴 必跑死命令(不跑吃面)"
        elif a5 < -0.10:
            verdict = "🟠 偏空减仓/收紧止损"
        elif fly_rate >= 22.0 and a5 >= 0.25:
            verdict = "🟢 洗盘假摔(别一亮就卖飞!)"
        else:
            verdict = "🟡 中性看浮盈决定"
        return (
            f"  {lbl:<34s} | 次:{m:5d} | 不跑后3日均:{a3:+.2f}% 后5日均:{a5:+.2f}% | "
            f"继续跌概率:{drop_prob:4.1f}% 再跌>=3%:{dn3_rate:4.1f}% | "
            f"一跑就卖飞(>=+5%):{fly_rate:4.1f}% (均高{avg_hi5:+.1f}%/均低{avg_lo5:+.1f}%) | {verdict}"
        )

    lines.append("  A) 全部持仓情景（含微亏/平盘/浮盈）:")
    for sk, slbl in neg_meta:
        lines.append(_fmt_neg_row(slbl, by_sig.get(sk, [])))
    lines.append("  B) 已有安全浮盈垫(当时浮盈 >= +3%)时亮出上述负面词 —— 检验有肉之后该不该扛洗盘防卖飞！:")
    for sk, slbl in neg_meta:
        sub_p = [x for x in by_sig.get(sk, []) if x[3] == 1]
        lines.append(_fmt_neg_row(slbl, sub_p))
    lines.append("")

    # ==================== 【三、🛡️ 8 套「持股防卖飞」状态机 1对1 终极赛马】 ====================
    lines.append("-" * 158)
    lines.append("【三、🛡️ 8 套「持股防卖飞」状态机 1对1 终极赛马（同一批 暖盘精简三核王牌 · 统计大牛股捕获率 + 双盲核验）】")
    lines.append("-" * 158)
    hold_modes = [
        (7, "S1·现行D2标杆(+3.5%卖半·5日线·见破/落/雷清)"),
        (8, "S2·D2忽略单图「落」(仅真破/雷/2+落/破5日线清)"),
        (9, "S3·D2极简纯5日线(无视落与小红牌·只认破5日线/雷)"),
        (10, "S4·盈利垫切10日线(+3.5%卖半后余半改顺10日线+保本1%)"),
        (11, "S5·只卖1/3留2/3顺10日线(浮盈>=8%锁+4%垫)"),
        (12, "S6·全仓阶梯回撤追踪(不提前卖半·+7%锁4.5%·+12%回撤5%)"),
        (13, "S7·破5日线双确认防假摔(破5日线需压均价/连破2日)"),
        (14, "S8·智能双轨(+3.5%卖半·<8%守5日线·>=8%切10日线·去单落)"),
    ]
    for ix, mlbl in hold_modes:
        in_v = [e[ix] for e in race_warm if e[0] <= "2023-12-31" and e[ix]]
        out_v = [e[ix] for e in race_warm if e[0] >= "2024-01-01" and e[ix]]
        all_v = [e[ix] for e in race_warm if e[ix]]
        si, so, sa = _calc_trade_stats(in_v), _calc_trade_stats(out_v), _calc_trade_stats(all_v)
        if sa["n"] == 0:
            continue
        lines.append(
            f"  {mlbl:<52s} | {sa['n']:3d}笔 胜{sa['win']:4.1f}% 均{sa['avg']:+.3f}% PF{sa['pf']:4.2f} "
            f"吃>=10%:{sa['g10']:4.1f}% >=20%:{sa['g20']:4.1f}% 大亏:{sa['big_l']:4.1f}% 均持:{sa['hd']:3.1f}天 | "
            f"熊PF{si['pf']:4.2f} / 牛PF{so['pf']:4.2f}"
        )
    lines.append("")

    # ==================== 【四、💰 8 套持股防卖飞方案 ¥100,000 真实复利账户 6 年决战】 ====================
    lines.append("-" * 158)
    lines.append("【四、💰 8 套「持股防卖飞」方案 ¥100,000 真实复利账户 6 年终极决战（2槽主力 & 3槽稳健同场对比）】")
    lines.append("-" * 158)

    def _mk_race_tr(ix, w_b):
        out = []
        for e in race_warm:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": e[4], "w": w_b})
        return out

    summ_accts = []
    for ix, mlbl in hold_modes:
        ac2 = _sim_account_curve(_mk_race_tr(ix, 0.500), max_slots=2, default_w=0.500)
        ac3 = _sim_account_curve(_mk_race_tr(ix, 0.333), max_slots=3, default_w=0.333)
        lines.append(f"{mlbl}")
        lines.append(
            f"  ▶ [2槽主力] 总收益:{ac2['tot_ret']:+6.1f}% (期末¥{ac2['end_eq']:,.0f}) | 年化:{ac2['cagr']:+5.1f}% | 回撤:-{ac2['mdd']:4.1f}% | 卡玛:{ac2['calmar']:4.2f} | 胜:{ac2['win']:4.1f}% PF:{ac2['pf']:4.2f} 均持:{ac2['avg_hd']:.1f}天"
        )
        lines.append(
            f"  ▶ [3槽稳健] 总收益:{ac3['tot_ret']:+6.1f}% (期末¥{ac3['end_eq']:,.0f}) | 年化:{ac3['cagr']:+5.1f}% | 回撤:-{ac3['mdd']:4.1f}% | 卡玛:{ac3['calmar']:4.2f} | 胜:{ac3['win']:4.1f}% PF:{ac3['pf']:4.2f} 均持:{ac3['avg_hd']:.1f}天"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%)" for yr, v in sorted(ac2["yearly"].items()))
        lines.append(f"    2槽逐年: {yr_s}")
        summ_accts.append((mlbl, ac2, ac3))

    lines.append("=" * 158)

    os.makedirs("docs", exist_ok=True)
    with open("docs/backtest_t1_6y_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🛡️ V21.8「四核积极词打假 × 负面逃命词vs卖飞审计 × 8套防卖飞赛马」6年回测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 积极词T1事件: **{len(all_pos)}** | 负面词审计: **{len(all_neg)}** | 最慢分片: **{max_elapsed:.1f}s**",
        "### 💰 8套防卖飞持股方案核心对比（¥100,000起 · 2槽主力 / 3槽稳健）",
    ]
    for mlbl, ac2, ac3 in summ_accts:
        s_lines.append(
            f"- **{mlbl}**: 2槽 **{ac2['tot_ret']:+.1f}%** (回撤-{ac2['mdd']:.1f}%/卡玛{ac2['calmar']:.2f}) ｜ 3槽 **{ac3['tot_ret']:+.1f}%** (回撤-{ac3['mdd']:.1f}%/卡玛{ac3['calmar']:.2f})"
        )
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整6年积极词/逃命词/防卖飞赛马报告。")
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