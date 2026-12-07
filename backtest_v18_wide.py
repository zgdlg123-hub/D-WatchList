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
# V23.0 「双系统终极提纯复测大考」
#   Part A: 🏆 第一套「四核波段 V23.0」提纯复核（S+封神纯启 × 排毒低灯启/底→启 × 新增6灯升灯攻 × 强突深水 × 一词一策卖法）
#   Part B: 🔷 第二套「首板与起爆」万级全排列组合穷举提纯（全主板自然首板 & F05锁筹首板 × 10维解体 × 5买×5卖 × F01底部起爆复活打假）
#   Part C: 💰 双系统合体 ¥100,000 6年真实复利决战 + Walk-Forward(21~23选规则→24~26盲测) + 0.40%极限滑点压测
# 零水分铁律: 严格零未来函数 · 双边扣0.25%费滑 · 次日一字涨停严剔不计成交 · 跌停顺延 · 封涨停无条件豁免卖出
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

DOW_CN = ["周一买", "周二买", "周三买", "周四买", "周五买"]
POP6 = [bin(i).count("1") for i in range(64)]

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


def _fetch_qq_chunk_fast(symbol: str, start_d: str, end_d: str, qfq: bool = True, timeout_s: float = 4.5, is_index: bool = False):
    fq = "qfq" if qfq else ""
    sess = _get_fast_session()
    pool = list(QQ_HOSTS) if is_index else _next_rr_list(_ACTIVE_QQ or QQ_HOSTS)
    for nm, base in pool:
        try:
            resp = sess.get(f"{base}?param={symbol},day,{start_d},{end_d},640,{fq}", timeout=timeout_s)
            if resp.status_code != 200:
                _mark_link_err(nm, trip_limit=16)
                continue
            r = resp.json()
            if not isinstance(r, dict) or (r.get("code") not in (0, "0", None)):
                _mark_link_err(nm, trip_limit=16)
                continue
            data_root = r.get("data")
            if not isinstance(data_root, dict) or symbol not in data_root:
                # 并发限流时腾讯常返回空 data={}，必须切备用节点重试，严禁误判为无数据！
                _mark_link_err(nm, trip_limit=16)
                continue
            node = data_root.get(symbol) or {}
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
            elif is_index:
                # 大盘指数不可能无历史K线，继续尝试下一个备用节点
                continue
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


def _fetch_em_6y_all_hosts(symbol: str, qfq: bool = True, timeout_s: float = 5.0):
    secid = v98.symbol_to_secid(symbol)
    params = {
        "secid": secid, "klt": 101, "fqt": 1 if qfq else 0, "lmt": 1550, "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    sess = _get_fast_session()
    for nm, host in EM_HOSTS:
        try:
            r = sess.get(f"{host}/api/qt/stock/kline/get", params=params, timeout=timeout_s).json()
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
            if len(rows) >= 120:
                _mark_link_ok(nm)
                return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            pass
    return pd.DataFrame()


def fetch_kline_6y_multilink(symbol: str, qfq: bool = True, is_index: bool = False):
    if _ACTIVE_EM:
        df_em = _fetch_em_6y_once(symbol, qfq=qfq)
        if not df_em.empty and len(df_em) >= 120:
            return df_em, True
    dfs = []
    for sd, ed in QQ_DATE_CHUNKS:
        dc = _fetch_qq_chunk_fast(symbol, sd, ed, qfq=qfq, timeout_s=(6.5 if is_index else 4.5), is_index=is_index)
        if not dc.empty:
            dfs.append(dc)
    if dfs:
        stitched = stitch_qfq_chunks(dfs)
        if not is_index or len(stitched) >= 120:
            return stitched, False
    if is_index:
        df_em_all = _fetch_em_6y_all_hosts(symbol, qfq=qfq, timeout_s=6.0)
        if not df_em_all.empty:
            return df_em_all, True
    return pd.DataFrame(), False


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


def _fetch_index_resilient(sym: str, max_retries: int = 4):
    """大盘/基准指数专用高可靠拉取：20路并发防限流退避重试 + 东财/腾讯全6链路强制轮询"""
    for attempt in range(max_retries):
        df_x, _ = fetch_kline_6y_multilink(sym, qfq=False, is_index=True)
        if not df_x.empty and len(df_x) >= 120:
            return df_x
        # 若遭遇 20 路瞬时限流，指数退避后换全链路重拉
        time.sleep(1.2 * (attempt + 1))
    return pd.DataFrame()


def build_index_and_peers_6y():
    syms = ["sh000001"] + [s for s, _ in v98.PEER_BENCHMARKS]
    loaded = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_fetch_index_resilient, sym, 4 if sym == "sh000001" else 2): sym for sym in syms}
        for f in futs:
            sym = futs[f]
            try:
                loaded[sym] = f.result()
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


# ==================== 六灯精确位掩码(6-bit) ====================
def _extract_six_lights_bitmask(s):
    n = int(s["n"])
    if all((k in s and s[k] is not None and len(s[k]) == n) for k in ("l1", "l2", "l3", "l4", "l5", "l6")):
        mask = np.zeros(n, dtype=int)
        for bi, k in enumerate(("l1", "l2", "l3", "l4", "l5", "l6")):
            mask |= (np.asarray(s[k], dtype=bool).astype(int) << bi)
        return mask
    # 兜底：若无单灯键，用 lights 数量低位填充
    ln = np.asarray(s["lights"], dtype=int)
    return np.array([(1 << min(max(int(x), 0), 6)) - 1 for x in ln], dtype=int)


# ==================== 统一零水分退出模拟器（支持 E1 / E2 / M2 / M3 / S5_MA5 / MA10） ====================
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


def _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, buy_idx: int, entry: float, mode: str, stop_ratio: float = 0.955):
    """
    6 套零水分退出规则（双边扣 0.25% 费滑 · 跌停顺延 · 封涨停无条件豁免卖出）：
      E1      : 现行 D2 标杆（+3.5%卖半·余半保本顺5日线·破/落/雷清，不含炸板）
      E2      : D2 + 炸板必跑（+3.5%卖半·余半保本顺5日线·含touch_fail炸板）
      M2      : +5.0% 高抛卖半 + 顺5日线 + 含炸板（防大肉卖飞）
      M3      : 全仓阶梯锁利（+3.5%保本 / +7%锁4.5% / +12%回撤5% + 必跑红牌死命令）
      S5_MA5  : 全仓不卖半死守 5 日线 + 必跑红牌（专吃首板连板大妖）
      S6_MA10 : 全仓死守 10 日线 + 20日上限（专供底部起爆 F01 测试）
    返回 [ret_pct, hold_days, exit_date, max_gain_pct]
    """
    n = int(s["n"])
    if buy_idx + 1 >= n or entry <= 0:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    ma5, ma10 = s["ma5"], s["ma10"]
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

    max_step = 20 if mode == "S6_MA10" else 35
    for step in range(1, max_step + 1):
        k = buy_idx + step
        if k >= n:
            break
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        if hk > peak_px:
            peak_px = hk
        mg = round((peak_px / entry - 1.0) * 100.0, 1)
        is_zt = _is_zt_bar(H, C, k)

        if _is_one_word_dt(O, H, L, C, k):
            continue

        if ok <= cur_stop:
            return [_blend(_ret(ok)), step, dates[k], mg]
        if lk <= cur_stop and not _is_close_dt(C, L, k):
            return [_blend(_ret(cur_stop)), step, dates[k], mg]

        gain_pk = (peak_px / entry - 1.0) * 100.0
        if mode == "M3":
            if gain_pk >= 12.0:
                cur_stop = max(cur_stop, round(max(entry * 1.060, peak_px * 0.950), 2))
            elif gain_pk >= 7.0:
                cur_stop = max(cur_stop, round(max(entry * 1.045, peak_px * 0.960), 2))
            elif gain_pk >= 3.5:
                cur_stop = max(cur_stop, round(entry * 1.003, 2))
        elif mode in ("E1", "E2", "M2"):
            if (not sold_half) and hk >= split_px:
                sold_half = True
                r_locked = _ret(max(ok, split_px))
                cur_stop = be_px
                if lk <= cur_stop and ok < split_px and not _is_close_dt(C, L, k):
                    return [_blend(_ret(cur_stop)), step, dates[k], mg]
        elif mode == "S5_MA5":
            if gain_pk >= 8.0:
                cur_stop = max(cur_stop, round(entry * 1.010, 2))

        if is_zt:
            continue

        if mode in ("E1", "E2", "M2", "M3") and step == 1 and (not sold_half) and ((ck / entry - 1.0) * 100.0 <= -2.0) and (not bool(vwap_hold[k])):
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_ret(sp), sk - buy_idx, dates[sk], mg]

        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        m10 = float(ma10[k]) if not np.isnan(ma10[k]) else 0.0
        brk5 = (m5 > 0 and ck < m5 * 0.998)
        brk10 = (m10 > 0 and ck < m10 * 0.998)

        if mode == "E1":
            should_exit = brk5 or bool(bad_e1[k])
        elif mode in ("E2", "M2"):
            should_exit = brk5 or bool(bad_e2[k])
        elif mode == "M3":
            should_exit = bool(bad_kill[k]) or (gain_pk < 3.5 and (brk5 or bool(bad_e2[k])))
        elif mode == "S5_MA5":
            should_exit = brk5 or bool(bad_kill[k])
        else:  # S6_MA10
            should_exit = brk10 or bool(bad_kill[k])

        if should_exit or step == max_step:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return [_blend(_ret(sp)), sk - buy_idx, dates[sk], mg]

    sp, sk = _resolve_sellable_close(O, H, L, C, n - 1)
    return [_blend(_ret(sp)), sk - buy_idx, dates[sk], round((peak_px / entry - 1.0) * 100.0, 1)]


def _fast_ov_2_12_60d(H, L, C, V, i: int) -> float:
    """快速计算近60日成交量在 [ci*1.02, ci*1.12] 区间的筹码压顶比例(%)（严格因果，只用 <= i 数据）"""
    ci = float(C[i])
    if ci <= 0 or i < 15:
        return 15.0
    st = max(0, i - 59)
    lo_b, hi_b = ci * 1.02, ci * 1.12
    tot_v = 0.0
    ov_v = 0.0
    for k in range(st, i + 1):
        vk = float(V[k])
        if vk <= 0:
            continue
        # 轻度时间衰减（越近权重越高）
        w = 0.5 + 0.5 * ((k - st + 1) / max(i - st + 1, 1))
        wv = vk * w
        tot_v += wv
        hk, lk = float(H[k]), float(L[k])
        if hk < lo_b or lk > hi_b:
            continue
        if hk <= lk + 1e-6:
            if lo_b <= hk <= hi_b:
                ov_v += wv
        else:
            inter = max(0.0, min(hk, hi_b) - max(lk, lo_b))
            ov_v += wv * (inter / (hk - lk))
    return round((ov_v / tot_v * 100.0), 1) if tot_v > 0 else 15.0


# ==================== 多进程 Worker：双系统同步全维度采样 ====================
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
    O, H, L, C, V = s["O"], s["H"], s["L"], s["C"], s["V"]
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

    lmask_arr = _extract_six_lights_bitmask(s)

    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n); touch_fail = _get_bool_arr(s, "touch_fail", n)
    po_cnt = m_po.astype(int) + zj_po.astype(int) + r_po.astype(int)
    bad_e1 = (po_cnt >= 1) | luo_any | r_lei | mine_all
    bad_e2 = bad_e1 | touch_fail
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all

    qm = _get_bool_arr(s, "m_qi", n).astype(int) + 2 * _get_bool_arr(s, "zj_qi", n).astype(int) + 4 * _get_bool_arr(s, "rs_di_qi", n).astype(int)
    tm = _get_bool_arr(s, "m_tu", n).astype(int) + 2 * _get_bool_arr(s, "zj_tu", n).astype(int) + 4 * _get_bool_arr(s, "rs_tu", n).astype(int)
    gm = _get_bool_arr(s, "m_gong", n).astype(int) + 2 * _get_bool_arr(s, "zj_gong", n).astype(int) + 4 * _get_bool_arr(s, "rs_gong", n).astype(int)
    bc = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=int)
    qc, tc, gc = bc[qm], bc[tm], bc[gm]

    bp_arr = _get_bool_arr(s, "big_press", n)
    zt_arr = _get_bool_arr(s, "zt", n)
    est_amt_a = s["est_amt"]
    di_res_a = s["di_res_cnt"]
    vr5_a, win_a, tn_a = s["vr5"], s["winner"], s["turn"]
    pos250_a, scr_a, ma10_a = s["pos_250"], s["scr"], s["ma10"]

    # ==================== PART A: 🏆 第一套「四核波段 V23.0」提纯复核样本 ====================
    s1_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        cand_s1 = [int(x) for x in np.where((~bp_arr) & (~zt_arr) & ((qc >= 2) | (tc >= 2) | (gc >= 1)))[0] if 65 <= int(x) < n - 3]
        dyn_liq = v98.calc_dynamic_liq_floor(mv_today)
        for i in cand_s1:
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            ci = float(C[i])
            if ci < 2.2 or v98._has_common_fatal_risk(s, i):
                continue
            est_amt_i = float(est_amt_a[i]) if not np.isnan(est_amt_a[i]) else 0.0
            if est_amt_i < dyn_liq:
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if l1 >= zt1_px - 0.005:
                continue
            op1 = (o1 / ci - 1.0) * 100.0
            lo1 = (l1 / ci - 1.0) * 100.0

            r_kw = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
            eng_old = r_kw["pool"] if (r_kw.get("passed") and r_kw.get("pool") in ("LOW_QI", "TU_6L", "DI_TO_QI")) else ""

            lm = int(lmask_arr[i]); plm = int(lmask_arr[i - 1])
            lcnt = POP6[lm]; plcnt = POP6[plm]
            is_up_l = 1 if lcnt > plcnt else 0
            prev_di2 = 1 if (int(np.max(di_res_a[max(0, i - 5):i])) >= 2) else 0
            oi, hi_i = float(O[i]), float(H[i])
            body_i = max(ci - oi, 0.0)
            up_shd_i = max(hi_i - max(oi, ci), 0.0)
            clean_k = 1 if (ci > oi and up_shd_i <= body_i * 0.45) else 0

            pct0 = round(float(pct_arr[i]) if not np.isnan(pct_arr[i]) else 0.0, 2)
            vr5_v = round(float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.0, 2)
            win_v = round(float(win_a[i]) if not np.isnan(win_a[i]) else 50.0, 1)
            tn_v = round(float(tn_a[i]) if not np.isnan(tn_a[i]) else 4.0, 2)

            # 4 大新战线精准判定
            is_splus_qi = 1 if (int(qc[i]) == 3 and prev_di2 == 0 and (3 <= lcnt <= 4) and is_up_l == 1 and vr5_v < 2.0 and tn_v <= 5.0 and clean_k == 1 and win_v <= 65.0) else 0
            is_gong6 = 1 if (int(gc[i]) >= 1 and lcnt == 6 and is_up_l == 1) else 0
            is_tu_deep_cand = 1 if (int(tc[i]) >= 2 and is_up_l == 1 and not (plcnt == 3 and lcnt == 6) and not (2.0 <= vr5_v <= 3.2)) else 0
            is_qi_tu_clash = 1 if (int(qm[i]) > 0 and int(tm[i]) > 0) else 0
            is_toxic_vr = 1 if (2.0 <= vr5_v <= 3.2) else 0

            if not (eng_old or is_splus_qi or is_gong6 or is_tu_deep_cand):
                continue

            b_e1 = b_e2 = b_m2 = b_m3 = d_e1 = d_e2 = d_m2 = d_m3 = None
            if -1.0 <= op1 <= 1.0:
                dip05 = round(ci * 0.995, 2)
                px_b = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
                b_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "E1")
                b_e2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "E2")
                b_m2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "M2")
                b_m3 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "M3")
            if -3.5 <= op1 < -1.0:
                px_d = o1
                d_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_d, "E1")
                d_e2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_d, "E2")
                d_m2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_d, "M2")
                d_m3 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_d, "M3")
            elif op1 >= -1.0 and -3.5 <= lo1 <= -1.2:
                dip15 = round(ci * 0.985, 2)
                if l1 <= dip15 + 1e-4 and o1 > dip15:
                    d_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, dip15, "E1")
                    d_e2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, dip15, "E2")
                    d_m2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, dip15, "M2")
                    d_m3 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, dip15, "M3")

            if not (b_e1 or d_e1):
                continue

            sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
            zr = z1000_reg.get(d_str) or sr
            g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
            d1_str = dates[i + 1]
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
            sc_v = round(float(r_kw.get("v156_score") or r_kw.get("score") or 60.0), 1) if eng_old else 62.0

            # s1_events layout (22 fields):
            # 0:sd, 1:d1, 2:code, 3:eng_old, 4:sc, 5:g3, 6:dow1,
            # 7:is_splus_qi, 8:is_gong6, 9:is_tu_deep, 10:is_qi_tu_clash, 11:is_toxic_vr,
            # 12:win, 13:lm, 14:b_e1, 15:b_e2, 16:b_m2, 17:b_m3, 18:d_e1, 19:d_e2, 20:d_m2, 21:d_m3
            s1_events.append([
                d_str, d1_str, code, eng_old, sc_v, g3_ok, dow1,
                is_splus_qi, is_gong6, is_tu_deep_cand, is_qi_tu_clash, is_toxic_vr,
                win_v, lm, b_e1, b_e2, b_m2, b_m3, d_e1, d_e2, d_m2, d_m3,
            ])

    # ==================== PART B1: 🔷 第二套「全主板自然首板 & F05锁筹首板」全维度解体采样 ====================
    fb_events = []
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    zt_px2 = np.round(np.nan_to_num(prev_C, nan=0.0) * 1.10 + 1e-8, 2)
    is_zt2 = (C >= zt_px2 - 0.005) & (pct_arr >= 9.5)
    is_flat2 = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    prev_zt2 = np.roll(is_zt2, 1); prev_zt2[0] = False

    cand_fb = [int(x) for x in np.where(is_zt2 & (~prev_zt2) & (~is_flat2) & (C >= min_px))[0] if 130 <= int(x) < n - 3]
    for i in cand_fb:
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        pc = float(C[i - 1])
        if pc <= 0:
            continue
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            # 次日一字涨停买不到，严格剔除零水分
            continue

        mv_hist = round(mv_today * (ci / c_last), 1) if (mv_today > 0 and c_last > 0) else round(mv_today, 1)
        th_val = float(T_hist[i]) if (not np.isnan(T_hist[i]) and T_hist[i] > 0) else None
        res2 = s2_core.eval_v19_3_two_conditions(
            df.iloc[max(0, i - 134): i + 1], code=code, name=name,
            float_mv=mv_hist, capital=cap, free_turnover_pct=th_val,
            sh_bull20=True, sh_ma60_safe=True, mkt_up_ok=True, nuke_safe=True,
        )
        f05_hits = [h for h in res2 if h["cond_id"] == "COND_F05_LOCK"]
        is_f05 = 1 if f05_hits else 0
        h2 = f05_hits[0] if f05_hits else None

        turn_v = round(float(h2["turnover_pct"]), 1) if h2 else round(float(th_val) if th_val else (float(tn_a[i]) if not np.isnan(tn_a[i]) else 5.0), 1)
        ov_v = round(float(h2["ov_ratio"]), 1) if h2 else _fast_ov_2_12_60d(H, L, C, V, i)
        f05_sc = round(float(h2["score"]), 1) if h2 else 55.0

        # 首板微结构：开盘形态 / 振幅 / 板前20日涨幅 / 量比 / 获利盘 / 年线位 / 六灯 / 关键词
        oi, li_i = float(O[i]), float(L[i])
        open_pct0 = (oi / pc - 1.0) * 100.0
        amp0 = (ci - li_i) / pc * 100.0
        # k_pat: 0=低开反包板(open<-1%), 1=平开光头强板(-1~+2.5%且振幅<=11%), 2=高开强势板(open>+2.5%且振幅<=9%), 3=分歧烂板大振幅(振幅>11%且非低开)
        if open_pct0 < -1.0:
            k_pat = 0
        elif open_pct0 > 2.5 and amp0 <= 9.0:
            k_pat = 2
        elif amp0 > 11.5:
            k_pat = 3
        else:
            k_pat = 1

        ret20_pre = round((pc / float(C[i - 20]) - 1.0) * 100.0, 1) if (i >= 20 and C[i - 20] > 0) else 0.0
        vr5_v = round(float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.5, 2)
        win_v = round(float(win_a[i]) if not np.isnan(win_a[i]) else 70.0, 1)
        p250_v = round(float(pos250_a[i]) if not np.isnan(pos250_a[i]) else 50.0, 1)
        lcnt = POP6[int(lmask_arr[i])]
        ldir = 1 if lcnt > POP6[int(lmask_arr[i - 1])] else (0 if lcnt == POP6[int(lmask_arr[i - 1])] else -1)
        kw_flag = (1 if int(qm[i]) > 0 else 0) | (2 if int(tm[i]) > 0 else 0) | (4 if int(gm[i]) > 0 else 0)
        has_fatal = 1 if (is_loss or v98._has_common_fatal_risk(s, i)) else 0

        # 次日 5 种买法 × 5 套卖法（默认硬止损 -5.2%）
        op1 = (o1 / ci - 1.0) * 100.0
        dp15 = round(ci * 0.985, 2)
        dp05 = round(ci * 0.995, 2)

        # B1_DEEP: -3.5% <= op1 <= 1.5% 且回踩到 -1.5%
        b1_e1 = b1_e2 = b1_m2 = b1_m3 = b1_s5 = None
        if -3.5 <= op1 <= 1.5 and l1 <= dp15 + 1e-4:
            px1 = min(o1, dp15)
            b1_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px1, "E1", stop_ratio=0.948)
            b1_e2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px1, "E2", stop_ratio=0.948)
            b1_m2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px1, "M2", stop_ratio=0.948)
            b1_m3 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px1, "M3", stop_ratio=0.948)
            b1_s5 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px1, "S5_MA5", stop_ratio=0.948)

        # B2_BAND: 微绿/平盘动态带 [-1.5%, +0.5%]
        b2_e1 = b2_e2 = b2_m2 = b2_m3 = b2_s5 = None
        if -1.5 <= op1 <= 0.5:
            px2 = min(o1, dp15) if (l1 <= dp15 + 1e-4) else o1
            b2_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px2, "E1", stop_ratio=0.948)
            b2_e2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px2, "E2", stop_ratio=0.948)
            b2_m2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px2, "M2", stop_ratio=0.948)
            b2_m3 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px2, "M3", stop_ratio=0.948)
            b2_s5 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px2, "S5_MA5", stop_ratio=0.948)

        # B3_FLAT: [-1.0%, +1.0%] 浅水微红
        b3_e1 = None
        if -1.0 <= op1 <= 1.0:
            px3 = min(o1, dp05) if (l1 <= dp05 + 1e-4) else o1
            b3_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px3, "E1", stop_ratio=0.948)

        # B4_HIGH: 强势小高开追击 (+1.0%, +4.0%]
        b4_e1 = b4_m3 = None
        if 1.0 < op1 <= 4.0:
            b4_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "E1", stop_ratio=0.948)
            b4_m3 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "M3", stop_ratio=0.948)

        # B5_OPEN: 开盘直接全买（裸底子）
        b5_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "E1", stop_ratio=0.948)

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        d1_str = dates[i + 1]
        dow1 = int(datetime.date.fromisoformat(d1_str).weekday())

        # fb_events layout (30 fields):
        # 0:sd, 1:d1, 2:code, 3:sh20, 4:dow1, 5:is_f05, 6:f05_sc, 7:has_fatal,
        # 8:turn, 9:ov, 10:win, 11:mv, 12:p250, 13:ret20_pre, 14:vr5, 15:k_pat, 16:lcnt, 17:ldir, 18:kw_flag,
        # 19:b1_e1, 20:b1_e2, 21:b1_m2, 22:b1_m3, 23:b1_s5,
        # 24:b2_e1, 25:b2_e2, 26:b2_m2, 27:b2_m3, 28:b2_s5,
        # 29:b3_e1, 30:b4_e1, 31:b4_m3, 32:b5_e1
        fb_events.append([
            d_str, d1_str, code, 1 if sr["above20"] else 0, dow1, is_f05, f05_sc, has_fatal,
            turn_v, ov_v, win_v, mv_hist, p250_v, ret20_pre, vr5_v, k_pat, lcnt, ldir, kw_flag,
            b1_e1, b1_e2, b1_m2, b1_m3, b1_s5,
            b2_e1, b2_e2, b2_m2, b2_m3, b2_s5,
            b3_e1, b4_e1, b4_m3, b5_e1,
        ])

    # ==================== PART B2: 🌋 第二套支线 COND_F01_VCP (底部蓄势起爆) 复活打假全维测试 ====================
    f01_events = []
    if not is_loss:
        # 轻前置过滤（严格覆盖所有可能触发 COND_F01_VCP 的启动阳线，避免无谓调用）
        cand_f01 = [
            int(x) for x in np.where((~is_zt2) & (pct_arr >= 2.5) & (vr5_a >= 1.15) & (C >= min_px) & (C >= np.nan_to_num(ma10_a, nan=0.0)))[0]
            if 130 <= int(x) < n - 3
        ]
        for i in cand_f01:
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            ci = float(C[i])
            mv_hist = round(mv_today * (ci / c_last), 1) if (mv_today > 0 and c_last > 0) else round(mv_today, 1)
            th_val = float(T_hist[i]) if (not np.isnan(T_hist[i]) and T_hist[i] > 0) else None
            res2 = s2_core.eval_v19_3_two_conditions(
                df.iloc[max(0, i - 134): i + 1], code=code, name=name,
                float_mv=mv_hist, capital=cap, free_turnover_pct=th_val,
                sh_bull20=True, sh_ma60_safe=True, mkt_up_ok=True, nuke_safe=True,
            )
            f01_hits = [h for h in res2 if h["cond_id"] == "COND_F01_VCP"]
            if not f01_hits:
                continue
            h1 = f01_hits[0]
            ov1 = round(float(h1.get("ov_ratio", 10.0)), 1)
            turn1 = round(float(h1.get("turnover_pct", 3.0)), 1)
            sc1 = round(float(h1.get("score", 60.0)), 1)
            vr5_v = round(float(vr5_a[i]) if not np.isnan(vr5_a[i]) else 1.5, 2)
            lcnt = POP6[int(lmask_arr[i])]

            # 测试 3 种买法 × 3 套卖法（硬损 -6.5%）
            t0_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i, ci, "E1", stop_ratio=0.935)
            t0_ma10 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i, ci, "S6_MA10", stop_ratio=0.935)
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            b_e1 = b_m2 = b_ma10 = d_e1 = None
            if l1 < zt1_px - 0.005:
                op1 = (o1 / ci - 1.0) * 100.0
                lo1 = (l1 / ci - 1.0) * 100.0
                if -1.5 <= op1 <= 1.0:
                    px_b = min(o1, round(ci * 0.995, 2)) if (l1 <= round(ci * 0.995, 2) + 1e-4) else o1
                    b_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "E1", stop_ratio=0.935)
                    b_m2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "M2", stop_ratio=0.935)
                    b_ma10 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, px_b, "S6_MA10", stop_ratio=0.935)
                if -3.5 <= op1 < -1.0:
                    d_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "E1", stop_ratio=0.935)
                elif op1 >= -1.0 and -3.5 <= lo1 <= -1.2:
                    dp15 = round(ci * 0.985, 2)
                    if l1 <= dp15 + 1e-4 and o1 > dp15:
                        d_e1 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, dp15, "E1", stop_ratio=0.935)

            sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
            d1_str = dates[i + 1]
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
            # 0:sd, 1:d1, 2:code, 3:sh60, 4:dow1, 5:sc, 6:turn, 7:ov, 8:mv, 9:vr5, 10:lcnt,
            # 11:t0_e1, 12:t0_ma10, 13:b_e1, 14:b_m2, 15:b_ma10, 16:d_e1
            f01_events.append([
                d_str, d1_str, code, 1 if sr["above60"] else 0, dow1, sc1, turn1, ov1, mv_hist, vr5_v, lcnt,
                t0_e1, t0_ma10, b_e1, b_m2, b_ma10, d_e1,
            ])

    return s1_events, fb_events, f01_events, daily_br, n


def run_shard(args):
    _ensure_heavy_imports()
    t0 = time.time()
    # 20路并发错峰抖动（0~3.8秒），彻底避免20台机器同一毫秒撞击 sh000001 触发瞬时限流
    stagger = (int(args.shard_idx) % 10) * 0.35 + (int(args.shard_idx) // 10) * 0.18
    if stagger > 0:
        time.sleep(stagger)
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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V23.0 双系统复测与首板/起爆全排列提纯拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    all_s1, all_fb, all_f01, br_agg = [], [], [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, fbe, f1e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
            all_fb.extend(fbe)
            all_f01.extend(f1e)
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
        "fb_events": all_fb,
        "f01_events": all_f01,
        "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 四核={len(all_s1)} 全首板={len(all_fb)} F01={len(all_f01)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 数学统计与双系统合并报告（--merge） ====================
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
        return {"n": 0, "win": 0.0, "w95": 0.0, "avg": 0.0, "pf": 0.0, "big_l": 0.0, "hd": 0.0, "pk": 0.0, "pval": 1.0}
    rets = [v[0] - extra_slip for v in vals]
    hds = [v[1] for v in vals]
    pks = [v[3] for v in vals if len(v) >= 4]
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
        "pk": round(sum(pks) / len(pks), 1) if pks else 0.0,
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


def merge_and_generate_txt():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "shard_*.json")))
    if not files:
        print("❌ 未找到任何分片文件！", flush=True)
        return

    all_s1, all_fb, all_f01, br_tot = [], [], [], {}
    st_ok = st_tot = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_ok += int(d.get("stocks_ok", 0))
        st_tot += int(d.get("stocks_total", 0))
        max_elapsed = max(max_elapsed, float(d.get("elapsed", 0.0)))
        all_s1.extend(d.get("s1_events") or [])
        all_fb.extend(d.get("fb_events") or [])
        all_f01.extend(d.get("f01_events") or [])
        for dk, arr in (d.get("daily_br") or {}).items():
            prev = br_tot.get(dk)
            if prev is None:
                br_tot[dk] = list(arr)
            else:
                prev[0] += arr[0]; prev[1] += arr[1]; prev[2] += arr[2]; prev[3] += arr[3]

    dates_s = sorted(br_tot.keys())
    up_r_map, ma3_map, zt_map, dt_map = {}, {}, {}, {}
    hist = []
    for dk in dates_s:
        tot, up, zt, dt = br_tot[dk]
        ur = (up / tot * 100.0) if tot > 0 else 50.0
        up_r_map[dk] = ur
        zt_map[dk] = zt
        dt_map[dk] = dt
        hist.append(ur)
        ma3_map[dk] = sum(hist[-3:]) / len(hist[-3:])

    def _is_warm_s1(sd, g3_ok):
        return bool(g3_ok == 1 and up_r_map.get(sd, 0.0) >= 45.0 and ma3_map.get(sd, 0.0) >= 45.0)

    def _is_warm_s2(sd, sh20):
        return bool(sh20 == 1 and up_r_map.get(sd, 0.0) >= 45.0 and ma3_map.get(sd, 0.0) >= 45.0 and dt_map.get(sd, 0) < 25)

    def _grade(sa, si, so, q_val=None, min_oo=5):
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

    def _fmt_line(label, sub_evs, ix, q_val=None, min_oo=5):
        all_v = [e[ix] for e in sub_evs if e[ix]]
        in_v = [e[ix] for e in sub_evs if e[0] <= "2023-12-31" and e[ix]]
        out_v = [e[ix] for e in sub_evs if e[0] >= "2024-01-01" and e[ix]]
        sa, si, so = _calc_stats(all_v), _calc_stats(in_v), _calc_stats(out_v)
        if sa["n"] == 0:
            return f"  {label:<50s} | 无样本"
        tag = _grade(sa, si, so, q_val=q_val, min_oo=min_oo)
        q_s = f" q={q_val:.3f}" if q_val is not None else ""
        si_s = f"{si['n']:3d}笔 胜{si['win']:4.1f}% 均{si['avg']:+.2f}% PF{si['pf']:4.2f}" if si["n"] else "  0笔"
        so_s = f"{so['n']:3d}笔 胜{so['win']:4.1f}% 均{so['avg']:+.2f}% PF{so['pf']:4.2f}" if so["n"] else "  0笔"
        return (
            f"  {label:<50s} | 6年:{sa['n']:4d}笔 胜{sa['win']:4.1f}%(W95≥{sa['w95']:4.1f}%) 均{sa['avg']:+.2f}% PF{sa['pf']:4.2f} 大亏:{sa['big_l']:4.1f}% 峰:+{sa['pk']:.1f}%{q_s} | "
            f"熊: {si_s} | 牛: {so_s} | {tag}"
        )

    s1_warm = [e for e in all_s1 if _is_warm_s1(e[0], e[5]) and e[6] != 4]
    fb_clean = [e for e in all_fb if e[7] == 0]
    fb_warm = [e for e in fb_clean if _is_warm_s2(e[0], e[3]) and e[4] != 4]
    fb_ice = [e for e in fb_clean if not _is_warm_s2(e[0], e[3])]
    f01_warm = [e for e in all_f01 if e[3] == 1 and up_r_map.get(e[0], 0.0) >= 45.0 and e[4] != 4]

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 184,
        "  25人顶级实战投研、组合数学与终端工程委员会 · V23.0「第一套四核复测 × 第二套首板与起爆全排列提纯 × 双系统合体6年决战报告」",
        "=" * 184,
        f"生成时间(北京时间): {now_bj} | 回测区间: 2021-01-01 ~ 2026-12-04 | 覆盖主板: {st_ok}/{st_tot}只 | 最慢分片: {max_elapsed:.1f}s",
        f"样本池总览: 四核候选 {len(all_s1):,}(暖盘 {len(s1_warm):,}) | 全主板自然首板 {len(all_fb):,}(排雷暖盘 {len(fb_warm):,} / 冰点 {len(fb_ice):,}) | F01底部起爆 {len(all_f01):,}(暖盘 {len(f01_warm):,})",
        "零水分硬口径: 双边扣 0.25% 费滑 · 次日一字涨停严剔 · 跌停顺延 · 封涨停无条件豁免卖出 · 熊(21~23) vs 牛(24~26)双盲验证 + Walk-Forward 样本外滚动盲测",
        "",
    ]

    # ==================== 【模块一 · 🏆 第一套「四核波段 V23.0」提纯复核】 ====================
    lines.append("-" * 184)
    lines.append("【模块一、🏆 第一套「四核波段 V23.0」提纯复核（精简三核 vs 排毒三核 vs 4大精锐新战线 · 一词一策 E1/E2/M2/M3 对比）】")
    lines.append("-" * 184)
    # s1: 3:eng_old, 7:splus_qi, 8:gong6, 9:tu_deep, 10:qi_tu_clash, 11:toxic_vr, 12:win, 13:lm
    # 14:b_e1, 15:b_e2, 16:b_m2, 17:b_m3, 18:d_e1, 19:d_e2, 20:d_m2, 21:d_m3
    s1_old = [e for e in s1_warm if e[3] != ""]
    s1_detox = [e for e in s1_old if e[10] == 0 and e[11] == 0 and e[12] <= 85.0]
    s1_splus = [e for e in s1_warm if e[7] == 1]
    s1_gong6 = [e for e in s1_warm if e[8] == 1]
    s1_tu_dp = [e for e in s1_warm if e[9] == 1]

    m1_rows = [
        ("标杆·现行精简三核(LOW_QI/DI_TO_QI/TU_6L) × E1标杆", s1_old, 14),
        ("标杆·现行精简三核 × E2(加炸板)", s1_old, 15),
        ("🧹排毒三核(剔2~3.2x倍量/启+突打架/获利>85%) × E1标杆", s1_detox, 14),
        ("🧹排毒三核 × E2(加炸板)", s1_detox, 15),
        ("🧹排毒三核 × M2(+5%卖半)", s1_detox, 16),
        ("🧹排毒三核 × M3(阶梯+死命令)", s1_detox, 17),
        ("👑战线1·S+封神纯启(5D#01) × E1标杆", s1_splus, 14),
        ("👑战线1·S+封神纯启(5D#01) × E2(加炸板)", s1_splus, 15),
        ("🔥战线3·A级真龙攻(6灯升灯) × E1标杆", s1_gong6, 14),
        ("🔥战线3·A级真龙攻(6灯升灯) × E2(加炸板)", s1_gong6, 15),
        ("🔥战线3·A级真龙攻(6灯升灯) × M2(+5%卖半)", s1_gong6, 16),
        ("🔥战线3·A级真龙攻(6灯升灯) × M3(阶梯+死命令)", s1_gong6, 17),
        ("🎯战线4·B级强突深水(升灯避倍量) × 深水E1", s1_tu_dp, 18),
        ("🎯战线4·B级强突深水(升灯避倍量) × 深水M2(+5%卖半)", s1_tu_dp, 20),
        ("🎯战线4·B级强突深水(升灯避倍量) × 深水M3(阶梯)", s1_tu_dp, 21),
    ]
    for nm, sub, ix in m1_rows:
        lines.append(_fmt_line(nm, sub, ix))
    lines.append("")

    # ==================== 【模块二 · 🔷 第二套「全主板自然首板 & F05」10维解体 + 5买×5卖赛马】 ====================
    lines.append("-" * 184)
    lines.append("【模块二、🔷 第二套「全主板自然首板 & F05锁筹首板」10维单因子解体 × 5种买法 × 5套卖法 1对1赛马】")
    lines.append("-" * 184)
    # fb: 5:is_f05, 8:turn, 9:ov, 10:win, 11:mv, 12:p250, 13:ret20, 14:vr5, 15:k_pat, 16:lcnt, 17:ldir, 18:kw_flag
    # 19:b1_e1, 20:b1_e2, 21:b1_m2, 22:b1_m3, 23:b1_s5, 24:b2_e1, 25:b2_e2, 26:b2_m2, 27:b2_m3, 28:b2_s5, 29:b3_e1, 30:b4_e1, 31:b4_m3, 32:b5_e1
    f05_w = [e for e in fb_warm if e[5] == 1]
    fb_w_with_fri = [e for e in fb_clean if _is_warm_s2(e[0], e[3])]

    lines.append("  A) 全主板自然首板 vs 现行 F05 锁筹首板 —— 5种次日买法 × 5套卖法全景赛马:")
    for grp_nm, grp_evs in [("全主板排雷自然首板(暖盘非周五)", fb_warm), ("现行F05锁筹首板(暖盘非周五)", f05_w)]:
        lines.append(f"    ▶ {grp_nm}:")
        lines.append(_fmt_line("      买法B1·深水[-3.5%,-1.5%] × E1标杆(+3.5%卖半)", grp_evs, 19))
        lines.append(_fmt_line("      买法B1·深水[-3.5%,-1.5%] × E2(加炸板)", grp_evs, 20))
        lines.append(_fmt_line("      买法B1·深水[-3.5%,-1.5%] × M2(+5.0%卖半)", grp_evs, 21))
        lines.append(_fmt_line("      买法B1·深水[-3.5%,-1.5%] × M3(阶梯锁利)", grp_evs, 22))
        lines.append(_fmt_line("      买法B1·深水[-3.5%,-1.5%] × S5(死守5日线吃连板)", grp_evs, 23))
        lines.append(_fmt_line("      买法B2·动态带[-1.5%,+0.5%] × E1标杆", grp_evs, 24))
        lines.append(_fmt_line("      买法B2·动态带[-1.5%,+0.5%] × M2(+5.0%卖半)", grp_evs, 26))
        lines.append(_fmt_line("      买法B2·动态带[-1.5%,+0.5%] × M3(阶梯锁利)", grp_evs, 27))
        lines.append(_fmt_line("      买法B2·动态带[-1.5%,+0.5%] × S5(死守5日线吃连板)", grp_evs, 28))
        lines.append(_fmt_line("      买法B3·浅水微红[-1.0%,+1.0%] × E1标杆", grp_evs, 29))
        lines.append(_fmt_line("      买法B4·强势小高开追击(+1.0%,+4.0%] × E1标杆", grp_evs, 30))
        lines.append(_fmt_line("      买法B4·强势小高开追击(+1.0%,+4.0%] × M3阶梯", grp_evs, 31))
        lines.append(_fmt_line("      买法B5·次日开盘全买(裸底子) × E1标杆", grp_evs, 32))

    lines.append("")
    lines.append("  B) 全主板排雷自然首板 10 大维度单因子解剖（统一用 B1深水-1.5% × E1标杆，看哪些首板因子决定生死！）:")
    kpat_nm = {0: "低开反包板(open<-1%)", 1: "平开光头强板", 2: "高开强势秒板(open>+2.5%)", 3: "大振幅分歧烂板(>11.5%)"}
    fb_slices = [
        ("基准 · 是否命中现行F05=是", [e for e in fb_warm if e[5] == 1]),
        ("基准 · 未命中F05的普通自然首板", [e for e in fb_warm if e[5] == 0]),
        ("换手分层 · 缩量板 (<=6.0%)", [e for e in fb_warm if e[8] <= 6.0]),
        ("换手分层 · 温和分歧 (6.0%~10.0%)", [e for e in fb_warm if 6.0 < e[8] <= 10.0]),
        ("换手分层 · 充分换手 (10.0%~16.0%)", [e for e in fb_warm if 10.0 < e[8] <= 16.0]),
        ("换手分层 · 爆量分歧 (>16.0%)", [e for e in fb_warm if e[8] > 16.0]),
        ("套牢压顶 · 真空无压 (<=5.0%)", [e for e in fb_warm if e[9] <= 5.0]),
        ("套牢压顶 · 轻压 (5.0%~12.0%)", [e for e in fb_warm if 5.0 < e[9] <= 12.0]),
        ("套牢压顶 · 中压 (12.0%~22.0%)", [e for e in fb_warm if 12.0 < e[9] <= 22.0]),
        ("套牢压顶 · 重压顶 (>22.0%)", [e for e in fb_warm if e[9] > 22.0]),
        ("获利盘 · 低位首板 (<=65%)", [e for e in fb_warm if e[10] <= 65.0]),
        ("获利盘 · 中位首板 (65%~85%)", [e for e in fb_warm if 65.0 < e[10] <= 85.0]),
        ("获利盘 · 高位全盈首板 (>85%)", [e for e in fb_warm if e[10] > 85.0]),
        ("市值分层 · 15~50亿(小盘妖股)", [e for e in fb_warm if 15.0 <= e[11] < 50.0]),
        ("市值分层 · 50~120亿(中盘主力)", [e for e in fb_warm if 50.0 <= e[11] < 120.0]),
        ("市值分层 · >=120亿(大盘趋势板)", [e for e in fb_warm if e[11] >= 120.0]),
        ("年线位置 · 底部低位首板 (<=45%)", [e for e in fb_warm if e[12] <= 45.0]),
        ("年线位置 · 腰部突破首板 (45%~75%)", [e for e in fb_warm if 45.0 < e[12] <= 75.0]),
        ("年线位置 · 高位箱体首板 (>75%)", [e for e in fb_warm if e[12] > 75.0]),
        ("板前20日涨幅 · 超跌/横盘 (<=5%)", [e for e in fb_warm if e[13] <= 5.0]),
        ("板前20日涨幅 · 温和抬升 (5%~18%)", [e for e in fb_warm if 5.0 < e[13] <= 18.0]),
        ("板前20日涨幅 · 涨多补涨 (>18%)", [e for e in fb_warm if e[13] > 18.0]),
        ("量比微结构 · 温和放量 (<2.0x)", [e for e in fb_warm if e[14] < 2.0]),
        ("量比微结构 · 显著倍量 (2.0~3.2x)", [e for e in fb_warm if 2.0 <= e[14] <= 3.2]),
        ("量比微结构 · 巨量爆量 (>3.2x)", [e for e in fb_warm if e[14] > 3.2]),
        (f"K线开盘 · {kpat_nm[0]}", [e for e in fb_warm if e[15] == 0]),
        (f"K线开盘 · {kpat_nm[1]}", [e for e in fb_warm if e[15] == 1]),
        (f"K线开盘 · {kpat_nm[2]}", [e for e in fb_warm if e[15] == 2]),
        (f"K线开盘 · {kpat_nm[3]}", [e for e in fb_warm if e[15] == 3]),
        ("跨系统六灯 · 6灯全亮首板", [e for e in fb_warm if e[16] == 6]),
        ("跨系统六灯 · 5灯首板", [e for e in fb_warm if e[16] == 5]),
        ("跨系统六灯 · <=4灯低位首板", [e for e in fb_warm if e[16] <= 4]),
        ("跨系统灯变 · 升灯首板", [e for e in fb_warm if e[17] == 1]),
        ("跨系统灯变 · 稳灯首板", [e for e in fb_warm if e[17] == 0]),
        ("跨系统共振 · 首板叠加「启/突/攻」任意关键词", [e for e in fb_warm if e[18] > 0]),
        ("涨停情绪周期 · 冰点稀缺(当日主板涨停<=25只)", [e for e in fb_warm if zt_map.get(e[0], 30) <= 25]),
        ("涨停情绪周期 · 温和活跃(当日主板涨停26~60只)", [e for e in fb_warm if 26 <= zt_map.get(e[0], 30) <= 60]),
        ("涨停情绪周期 · 涨停高潮(当日主板涨停>60只)", [e for e in fb_warm if zt_map.get(e[0], 30) > 60]),
    ]
    for nm, sub in fb_slices:
        lines.append(_fmt_line(nm, sub, 19))
    lines.append("  ▶ 首板买日星期几效应（暖盘含周五对照）:")
    for di in range(5):
        lines.append(_fmt_line(f"    买日={DOW_CN[di]}", [e for e in fb_w_with_fri if e[4] == di], 19))
    lines.append("")

    # ==================== 【模块三 · 🧮 第二套首板「万级全排列组合穷举」红黑榜（BH-FDR + 冰点对照）】 ====================
    lines.append("-" * 184)
    lines.append("【模块三、🧮 第二套首板「全排列组合穷举」红黑榜（换手4×压顶4×年线3×市值3×K线4×买法4 · 全量BH-FDR多重检验校正）】")
    lines.append("-" * 184)

    def _fb_tn_b(v): return "换<=6%" if v <= 6.0 else ("换6~10%" if v <= 10.0 else ("换10~16%" if v <= 16.0 else "换>16%"))
    def _fb_ov_b(v): return "压<=5%" if v <= 5.0 else ("压5~12%" if v <= 12.0 else ("压12~22%" if v <= 22.0 else "压>22%"))
    def _fb_p250_b(v): return "低位<=45%" if v <= 45.0 else ("腰部45~75%" if v <= 75.0 else "高位>75%")
    def _fb_mv_b(v): return "小盘<50亿" if v < 50.0 else ("中盘50~120亿" if v < 120.0 else "大盘>=120亿")
    def _fb_kp_b(v): return ["低开反包", "平开强板", "高开秒板", "大振烂板"][v]

    # 空间A (3D核心): 换手4 × 压顶4 × 年线位3 × 买法4 (B1深水/B2动态/B4高开/B1_M3阶梯) = 192 态
    fb_3d_map = defaultdict(list)
    # 空间B (5D超细): 换手4 × 压顶4 × 年线3 × 市值3 × K线4 × 买法3 = 1,728 态
    fb_5d_map = defaultdict(list)
    # 空间C (冰点抗跌): 非暖盘 换手4 × 压顶4 × 年线3 × 买法2 = 96 态
    fb_ice_map = defaultdict(list)

    buy_ix_specs = [("B1深水E1", 19), ("B1深水S5连板", 23), ("B2动态E1", 24), ("B2动态M3阶梯", 27), ("B4高开E1", 30)]
    for e in fb_warm:
        tb, ob, pb, mb, kb = _fb_tn_b(e[8]), _fb_ov_b(e[9]), _fb_p250_b(e[12]), _fb_mv_b(e[11]), _fb_kp_b(e[15])
        for bnm, bix in buy_ix_specs:
            if e[bix]:
                fb_3d_map[(bnm, bix, tb, ob, pb)].append(e)
        for bnm, bix in (("B1深水E1", 19), ("B2动态E1", 24), ("B4高开E1", 30)):
            if e[bix]:
                fb_5d_map[(bnm, bix, tb, ob, pb, mb, kb)].append(e)

    for e in fb_ice:
        tb, ob, pb = _fb_tn_b(e[8]), _fb_ov_b(e[9]), _fb_p250_b(e[12])
        for bnm, bix in (("冰点B1深水", 19), ("冰点B2动态", 24)):
            if e[bix]:
                fb_ice_map[(bnm, bix, tb, ob, pb)].append(e)

    def _rank_fb_map(gmap, min_n=12, min_oo=4):
        ks = [k for k, evs in gmap.items() if len(evs) >= min_n]
        pvs = [_calc_stats([e[k[1]] for e in gmap[k] if e[k[1]]])["pval"] for k in ks]
        qvs = _bh_fdr_adjust(pvs)
        out = []
        for k, qv in zip(ks, qvs):
            evs, bix = gmap[k], k[1]
            sa = _calc_stats([e[bix] for e in evs if e[bix]])
            if sa["n"] < min_n:
                continue
            si = _calc_stats([e[bix] for e in evs if e[0] <= "2023-12-31" and e[bix]])
            so = _calc_stats([e[bix] for e in evs if e[0] >= "2024-01-01" and e[bix]])
            tag = _grade(sa, si, so, q_val=qv, min_oo=min_oo)
            min_oo_pf = min(si["pf"] if si["n"] >= 3 else 0.0, so["pf"] if so["n"] >= 3 else 0.0)
            qsc = min(sa["pf"], 8.0) * 12.0 + min(min_oo_pf, 6.0) * 15.0 + sa["w95"] * 0.4 + sa["avg"] * 10.0 - qv * 20.0
            out.append((qsc, k, evs, sa, si, so, qv, tag))
        out.sort(key=lambda x: x[0], reverse=True)
        return out

    fb3_ranked = _rank_fb_map(fb_3d_map, min_n=12, min_oo=4)
    fb5_ranked = _rank_fb_map(fb_5d_map, min_n=10, min_oo=3)
    fb_ice_ranked = _rank_fb_map(fb_ice_map, min_n=15, min_oo=5)

    fb_gold_set = set()
    lines.append(f"  A) 🏆 首板核心三维穷举 Top 30 黄金组合（买法×换手×压顶×年线位 · 非空 {len(fb_3d_map)} / 有效N>=12 共 {len(fb3_ranked)} 态）:")
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(fb3_ranked[:30], 1):
        bnm, bix, tb, ob, pb = k
        lines.append(_fmt_line(f"首3D#{rk:02d} [{bnm}] {tb}·{ob}·{pb}", evs, bix, q_val=qv, min_oo=4))
        if tag in ("👑数学封神", "✅双盲真金", "🟢双盲待验") and bix in (19, 24):
            fb_gold_set.add((bix, tb, ob, pb))

    lines.append("")
    lines.append(f"  B) 🔬 首板五维超细穷举 Top 25（买法×换手×压顶×年线×市值×K线形态 · 非空 {len(fb_5d_map)} / 有效N>=10 共 {len(fb5_ranked)} 态）:")
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(fb5_ranked[:25], 1):
        bnm, bix, tb, ob, pb, mb, kb = k
        lines.append(_fmt_line(f"首5D#{rk:02d} [{bnm}] {tb}·{ob}·{pb}·{mb}·{kb}", evs, bix, q_val=qv, min_oo=3))

    lines.append("")
    lines.append(f"  C) ❄️ 冰点/弱势期首板抗跌神器 Top 10（非暖盘环境 · 非空 {len(fb_ice_map)} 态）:")
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(fb_ice_ranked[:10], 1):
        bnm, bix, tb, ob, pb = k
        lines.append(_fmt_line(f"冰首#{rk:02d} [{bnm}] {tb}·{ob}·{pb}", evs, bix, q_val=qv, min_oo=5))

    lines.append("")
    lines.append("  D) ☠️ 首板 Top 20 剧毒炸板绞肉机黑名单（N>=15 且亏损最惨，直接拉黑！）:")
    fb_toxic = sorted([x for x in fb3_ranked if x[3]["n"] >= 15], key=lambda x: (x[3]["avg"], x[3]["pf"]))
    for rk, (qsc, k, evs, sa, si, so, qv, tag) in enumerate(fb_toxic[:20], 1):
        bnm, bix, tb, ob, pb = k
        lines.append(_fmt_line(f"首雷#{rk:02d} [{bnm}] {tb}·{ob}·{pb}", evs, bix, q_val=qv, min_oo=4))
    lines.append("")

    # ==================== 【模块四 · 🌋 第二套支线 COND_F01_VCP 底部起爆复活打假】 ====================
    lines.append("-" * 184)
    lines.append("【模块四、🌋 第二套支线 COND_F01_VCP（底部蓄势起爆）复活打假全维提纯（T0/T1/深水 × E1/M2/破10日线 × 微结构切片）】")
    lines.append("-" * 184)
    # f01: 6:turn, 7:ov, 8:mv, 9:vr5, 10:lcnt, 11:t0_e1, 12:t0_ma10, 13:b_e1, 14:b_m2, 15:b_ma10, 16:d_e1
    f01_rows = [
        ("F01全量(暖盘非周五) × T0当日尾盘 + E1标杆", f01_warm, 11),
        ("F01全量(暖盘非周五) × T0当日尾盘 + 破10日线", f01_warm, 12),
        ("F01全量(暖盘非周五) × T1动态买带 + E1标杆", f01_warm, 13),
        ("F01全量(暖盘非周五) × T1动态买带 + M2(+5%卖半)", f01_warm, 14),
        ("F01全量(暖盘非周五) × T1动态买带 + 破10日线", f01_warm, 15),
        ("F01全量(暖盘非周五) × T1深水低吸 + E1标杆", f01_warm, 16),
        ("F01切片 · 压顶<=5%真空 × T1动态买带E1", [e for e in f01_warm if e[7] <= 5.0], 13),
        ("F01切片 · 温和放量<2.0x × T1动态买带E1", [e for e in f01_warm if e[9] < 2.0], 13),
        ("F01切片 · 毒药倍量2.0~3.2x × T1动态买带E1", [e for e in f01_warm if 2.0 <= e[9] <= 3.2], 13),
        ("F01切片 · 低换<=5% × T1动态买带E1", [e for e in f01_warm if e[6] <= 5.0], 13),
        ("F01切片 · 6灯全亮 × T1动态买带E1", [e for e in f01_warm if e[10] == 6], 13),
        ("F01切片 · 3~5灯低中位 × T1动态买带E1", [e for e in f01_warm if 3 <= e[10] <= 5], 13),
    ]
    for nm, sub, ix in f01_rows:
        lines.append(_fmt_line(nm, sub, ix))
    lines.append("")

    # ==================== 【模块五 · 💰 终极 ¥100,000 双系统合体复利决战 + Walk-Forward 样本外严格盲测】 ====================
    lines.append("-" * 184)
    lines.append("【模块五、💰 终极 ¥100,000 真实复利账户 6 年总决战 ＋ 双系统严格 Walk-Forward 样本外盲测（0.25%标准 & 0.40%压测）】")
    lines.append("-" * 184)

    # 第二套首板严格 Walk-Forward：仅用 2021~2023 熊市选出首板 3D 规则 → 冻结 → 2024~2026 盲测
    wf_fb_rules = set()
    for k, evs in fb_3d_map.items():
        if k[1] not in (19, 24):
            continue
        in_v = [e[k[1]] for e in evs if e[0] <= "2023-12-31" and e[k[1]]]
        si = _calc_stats(in_v)
        if si["n"] >= 6 and si["pf"] >= 1.8 and si["avg"] >= 0.70 and si["win"] >= 55.0:
            wf_fb_rules.add((k[1], k[2], k[3], k[4]))

    wf_fb_oos_trs = []
    seen_wf = set()
    for e in fb_warm:
        if e[0] < "2024-01-01":
            continue
        tb, ob, pb = _fb_tn_b(e[8]), _fb_ov_b(e[9]), _fb_p250_b(e[12])
        for bix in (19, 24):
            if e[bix] and (bix, tb, ob, pb) in wf_fb_rules:
                uid = (e[1], e[2])
                if uid not in seen_wf:
                    seen_wf.add(uid)
                    wf_fb_oos_trs.append({"c": e[2], "ed": e[1], "xd": e[bix][2], "ret": e[bix][0], "hd": e[bix][1], "sc": e[6], "w": 0.500})
                break

    wf_fb_ac = _sim_account_curve(wf_fb_oos_trs, max_slots=2, default_w=0.500, years_span=2.92)
    lines.append(f"  【首板 Walk-Forward 严格样本外盲测】仅用21~23熊市选出 {len(wf_fb_rules)} 条首板规则 → 冻结 → 24~26牛市盲测:")
    lines.append(f"    ▶ 首板 Walk-Forward 24~26盲测[2槽]: 总收益 {wf_fb_ac['tot_ret']:+.1f}% (年化 {wf_fb_ac['cagr']:+.1f}%) | 回撤 -{wf_fb_ac['mdd']:.1f}% | 卡玛 {wf_fb_ac['calmar']:.2f} | {wf_fb_ac['n']}笔 胜{wf_fb_ac['win']:.1f}% PF{wf_fb_ac['pf']:.2f}")
    lines.append("")

    def _mk_s1(sub, ix, w, sc_bonus=0.0, dyn_w=False):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            wt = (0.500 if e[7] == 1 else (0.350 if e[3] != "" else 0.250)) if dyn_w else w
            sc = float(e[4]) + sc_bonus + (25.0 if e[7] == 1 else 0.0)
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": sc, "w": wt})
        return out

    def _mk_fb(sub, ix, w, sc_bonus=0.0):
        out = []
        for e in sub:
            if not e[ix]:
                continue
            r, hd, xd = e[ix][0], e[ix][1], e[ix][2]
            sc = float(e[6]) + sc_bonus + (10.0 if e[5] == 1 else 0.0) - e[9] * 0.2
            out.append({"c": e[2], "ed": e[1], "xd": xd, "ret": r, "hd": hd, "sc": sc, "w": w})
        return out

    # 构建各策略交易集合
    s1_old_tr2 = _mk_s1(s1_old, 14, 0.500)
    s1_old_tr3 = _mk_s1(s1_old, 14, 0.333)
    s1_detox_tr2 = _mk_s1(s1_detox, 14, 0.500)
    # V23.0 四核一词一策联合：排毒三核(E1) + 封神纯启(E1) + 6灯升灯攻(M2) + 强突深水(M2)
    s1_v23_tr2 = _mk_s1(s1_detox, 14, 0.500, sc_bonus=10.0) + _mk_s1(s1_gong6, 16, 0.500, sc_bonus=5.0) + _mk_s1(s1_tu_dp, 20, 0.500, sc_bonus=0.0)
    s1_v23_tr3 = _mk_s1(s1_detox, 14, 0.333, sc_bonus=10.0) + _mk_s1(s1_gong6, 16, 0.333, sc_bonus=5.0) + _mk_s1(s1_tu_dp, 20, 0.333, sc_bonus=0.0)
    s1_v23_nogong_tr2 = _mk_s1(s1_detox, 14, 0.500, sc_bonus=10.0) + _mk_s1(s1_gong6, 16, 0.500, sc_bonus=5.0)

    # 第二套 F05 现行双精锐 (换>10% OR 换>6%+压<=5%)
    f05_elite = [e for e in f05_w if e[8] > 10.0 or (e[8] > 6.0 and e[9] <= 5.0)]
    f05_old_tr2 = _mk_fb(f05_elite, 19, 0.500)
    f05_old_tr3 = _mk_fb(f05_elite, 19, 0.333)
    # 第二套提纯自然首板（全主板自然首板：压顶<=5%真空 + 换手6~16% + 非高位<=75%）
    fb_pure_vac = [e for e in fb_warm if e[9] <= 5.0 and (6.0 < e[8] <= 16.0) and e[12] <= 75.0]
    fb_pure_tr2 = _mk_fb(fb_pure_vac, 19, 0.500)
    fb_pure_tr3 = _mk_fb(fb_pure_vac, 19, 0.333)
    fb_pure_s5_tr2 = _mk_fb(fb_pure_vac, 23, 0.500)

    # 第二套 BH-FDR 双盲首板真金池
    fb_fdr_trs2, fb_fdr_trs3 = [], []
    seen_fdr = set()
    for e in fb_warm:
        tb, ob, pb = _fb_tn_b(e[8]), _fb_ov_b(e[9]), _fb_p250_b(e[12])
        for bix in (19, 24):
            if e[bix] and (bix, tb, ob, pb) in fb_gold_set:
                uid = (e[1], e[2])
                if uid not in seen_fdr:
                    seen_fdr.add(uid)
                    fb_fdr_trs2.append({"c": e[2], "ed": e[1], "xd": e[bix][2], "ret": e[bix][0], "hd": e[bix][1], "sc": e[6], "w": 0.500})
                    fb_fdr_trs3.append({"c": e[2], "ed": e[1], "xd": e[bix][2], "ret": e[bix][0], "hd": e[bix][1], "sc": e[6], "w": 0.333})
                break

    acct_specs = [
        ("01·标杆·第一套现行精简三核(E1) [2槽]", s1_old_tr2, 2, 0.500),
        ("02·标杆·第一套现行精简三核(E1) [3槽]", s1_old_tr3, 3, 0.333),
        ("03·🧹第一套排毒三核(砍毒药倍量/启突打架/获利>85%) [2槽]", s1_detox_tr2, 2, 0.500),
        ("04·🔥第一套V23.0精锐(排毒三核E1 + 6灯升灯攻M2) [2槽]", s1_v23_nogong_tr2, 2, 0.500),
        ("05·🔥第一套V23.0全四核(排毒三核E1 + 攻M2 + 强突深水M2) [2槽]", s1_v23_tr2, 2, 0.500),
        ("06·🔥第一套V23.0全四核(排毒三核E1 + 攻M2 + 强突深水M2) [3槽]", s1_v23_tr3, 3, 0.333),
        ("07·🔷第二套标杆·现行F05双精锐(B1深水E1) [2槽]", f05_old_tr2, 2, 0.500),
        ("08·🔷第二套提纯·全主板自然首板真空分歧(压<=5%·换6~16%·<=75%位) B1E1 [2槽]", fb_pure_tr2, 2, 0.500),
        ("09·🔷第二套提纯·全主板自然首板真空分歧 × S5(死守5日线吃连板) [2槽]", fb_pure_s5_tr2, 2, 0.500),
        ("10·🧮第二套纯数学双盲首板真金池(BH-FDR) [2槽]", fb_fdr_trs2, 2, 0.500),
        ("11·👑双系统合体A(第一套V23.0全四核 + 现行F05双精锐) [2槽]", s1_v23_tr2 + f05_old_tr2, 2, 0.500),
        ("12·👑双系统合体A(第一套V23.0全四核 + 现行F05双精锐) [3槽]", s1_v23_tr3 + f05_old_tr3, 3, 0.333),
        ("13·👑双系统合体B(第一套V23.0全四核 + 提纯自然首板真空分歧) [3槽]", s1_v23_tr3 + fb_pure_tr3, 3, 0.333),
        ("14·👑双系统合体C(第一套V23.0全四核 + 数学双盲首板真金池) [3槽]", s1_v23_tr3 + fb_fdr_trs3, 3, 0.333),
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

    lines.append("=" * 184)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🏆 V23.0 双系统终极提纯复测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 四核暖盘: **{len(s1_warm)}** | 全自然首板暖盘: **{len(fb_warm)}** (F05: **{len(f05_w)}**) | F01暖盘: **{len(f01_warm)}** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 首板全排列非空状态: **3D {len(fb_3d_map)} / 5D {len(fb_5d_map)} / 冰点 {len(fb_ice_map)}** | 首板双盲真金: **{len(fb_gold_set)} 态** | 首板 Walk-Forward 24~26盲测: **{wf_fb_ac['tot_ret']:+.1f}%** (回撤 -{wf_fb_ac['mdd']:.1f}%, PF {wf_fb_ac['pf']:.2f})",
        "### 💰 6年复利账户 Top 榜单（按总收益）",
    ]
    for nm, ac, ac_st in sorted(summ_list, key=lambda x: x[1]["tot_ret"], reverse=True)[:6]:
        s_lines.append(
            f"- **{nm}**: 6年 **{ac['tot_ret']:+.1f}%** (年化 {ac['cagr']:+.1f}%) | 回撤 **-{ac['mdd']:.1f}%** | 卡玛 **{ac['calmar']:.2f}** | PF {ac['pf']:.2f} | 0.40%压测 **{ac_st['tot_ret']:+.1f}%**"
        )
    s_lines.append("\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整 V23.0 双系统提纯复测报告。")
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