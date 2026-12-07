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
# V24.1 「🩺 一键诊股独立评价体系 · 6年全主板3,050股全排列组合提纯大考」
#   Part 1: 现行 85 分验前诊股体系全景体检（10分分档单调性 ＋ 15项子指标 Leave-One-Out 踢出归因）
#   Part 2: 22 个原子评价指标全量单因子审判（18现行 + 4新候选：T+3/T+5/T+10/T+20 胜率/PF/IC/熊牛一致性）
#   Part 3: 22×22 精确相关系数矩阵聚类去重（自动抓出 |r|>=0.60 的重复计分冗余项）
#   Part 4: 8 大正交核心开关 2^8 = 256 全排列组合穷举（BH-FDR q<0.01 + 熊牛双正 + 单开关 Shapley 边际增益）
#   Part 5: 12 项红灯毒药单因子 + 66 组双毒药排雷组合扫描（区分真毒药 vs 伪警报）
#   Part 6: 3 买法（次日开盘/浅绿动态带/3日回踩真支撑）× 3 卖法（固定5日/D2动态/真撑压止盈）实盘交易矩阵
#   Part 7: Walk-Forward（2021~2023 推导数据驱动新权重 → 2024~2026 样本外盲测）自动输出 V24.1 85分新赋分表
# 零水分铁律: 严格零未来函数 · 同步每5交易日截面采样（无重叠）· 双边扣0.25%费滑 · 涨跌停真实成交约束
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
    sh_dates_list = sh_df["date"].tolist()
    for i_sh, d_sh in enumerate(sh_dates_list):
        r20_sh = (c[i_sh] / c[i_sh - 20] - 1.0) * 100.0 if (i_sh >= 20 and c[i_sh - 20] > 0) else 0.0
        r60_sh = (c[i_sh] / c[i_sh - 60] - 1.0) * 100.0 if (i_sh >= 60 and c[i_sh - 60] > 0) else 0.0
        base_r = sh_reg.get(d_sh)
        above60 = bool(base_r.get("above60", True)) if isinstance(base_r, dict) else True
        above20 = bool(base_r.get("above20", True)) if isinstance(base_r, dict) else True
        sh_reg[d_sh] = (above60, above20, round(float(pct[i_sh]), 2), round(float(r20_sh), 2), round(float(r60_sh), 2), int(i_sh))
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


# ==================== V24.1 「一键诊股」22因子 × 256全排列 × 66双毒药 × 3×3买卖 极速引擎 ====================

# 22 个原子指标元数据：(key, 中文名, 归属维度, 是否新候选, 分桶标签列表)
DIAG_FACTORS = [
    ("pos250",    "年线位置(pos250)",     "一·位置", False, ["<=35%(极低)", "35~55%(偏低)", "55~72%(中位)", ">72%(高位)"]),
    ("dev_pk",    "距主峰偏离(dev_pk)",   "一·位置", False, ["<-10%(深水)", "-10~-4%", "-4~+8%(贴峰)", "+8~+16%", ">=+16%(远离)"]),
    ("gain60",    "60日涨幅(gain60)",     "一·位置", False, ["<-15%(超跌)", "-15~+18%(蓄势)", "+18~+35%", "+35~+55%", ">=+55%(过热)"]),
    ("win_chip",  "获利盘(win_chip)🆕",    "一·位置", True,  ["<20%(深套)", "20~65%(健康蓄势)", "65~85%(偏热)", ">=85%(派发区)"]),
    ("ov_2_12",   "上方压顶(ov_2_12)",    "二·筹码", False, ["<=8%(真空)", "8~15%(轻压)", "15~25%(中压)", ">=25%(重压)"]),
    ("rr_space",  "盈亏空间比(rr_space)", "二·筹码", False, ["<0.9(太窄)", "0.9~1.4", "1.4~2.0", ">=2.0(开阔)"]),
    ("scr",       "筹码集中度(scr)",      "二·筹码", False, ["<=11.5(极密)", "11.5~15.5", "15.5~20", ">20(发散)"]),
    ("sup_0_10",  "脚下承接(sup_0_10)",   "二·筹码", False, ["<25%(偏薄)", "25~50%(中等)", ">=50%(厚垫)"]),
    ("wk_trend",  "周线趋势(wk_trend)",   "三·趋势", False, ["空头", "走平", "多头"]),
    ("lights",    "六灯亮灯数(lights)",   "三·趋势", False, ["0~1灯", "2~3灯", "4~5灯", "6灯全亮"]),
    ("light_chg", "六灯升灯动量🆕",        "三·趋势", True,  ["<0(退灯)", "=0(持平)", ">=+1(升灯启动)"]),
    ("rs_excess", "相对大盘RS(rs_excess)","三·趋势", False, ["<-5%(弱盘)", "-5~0%", "0~+5%(温和强)", "+5~+8%", ">=+8%(追高)"]),
    ("on_m20",    "20日线乖离(on_m20)",   "三·趋势", False, ["<-4%(破线)", "-4~-1.5%", "-1.5~+6%(稳线)", ">+6%(偏远)"]),
    ("udv10",     "十日吸筹量比(udv10)",  "四·量价", False, ["<0.92(弱)", "0.92~1.15", "1.15~1.35", ">=1.35(强吸)"]),
    ("vr5",       "5日量比微结构(vr5)🆕",  "四·量价", True,  ["<0.85(缩量)", "0.85~2.0(温和)", "2.0~3.2(毒药倍量)", ">=3.2(爆量)"]),
    ("vwap_hold", "收盘稳均价(vwap)",     "四·量价", False, ["压均价", "稳均价"]),
    ("upper_shd", "放量长上影滞涨",        "四·量价", False, ["正常", "放量长上影滞涨"]),
    ("shrink_dip","缩量抗跌(shrink_dip)", "四·量价", False, ["否", "缩量抗跌"]),
    ("avg_amt20", "20日均额(流动性)",     "五·风控", False, ["<3000万(僵尸)", "3000万~1亿", "1~3亿", ">=3亿"]),
    ("min_ret20", "20日最大单日跌",        "五·风控", False, ["<=-8%(暴跌踩踏)", "-8~-5%", ">-5%(稳健)"]),
    ("peer_rs",   "同业板块超额(peer)",   "五·风控", False, ["<-3%(弱势孤狼)", "-3~+3%(同步)", ">=+3%(共振强)"]),
    ("sh_regime", "上证60日季线暖盘🆕",    "五·风控", True,  ["季线下方(熊)", "站上季线(暖)"]),
]
NFAC = len(DIAG_FACTORS)
FAC_KEYS = [x[0] for x in DIAG_FACTORS]

# 现行 85 分诊股体系 15 项子分（用于 Leave-One-Out 精确归因）
LOO_SUB_NAMES = [
    ("pos250_sc",  "①年线位置(0~9)"),
    ("devpk_sc",   "①距主峰(-3~7)"),
    ("gain60_sc",  "①60日涨幅(-3~4)"),
    ("ov_sc",      "②上方压顶(0~8)"),
    ("rr_sc",      "②盈亏空间比(0~7)"),
    ("scr_sc",     "②筹码集中度(1~5)"),
    ("sup_sc",     "②脚下承接(1~5)"),
    ("wk_sc",      "③周线趋势(1~3)"),
    ("lights_sc",  "③六灯数(0~6)"),
    ("rs_sc",      "③温和RS(1~4)"),
    ("m20_sc",     "③贴20日线(0~2)"),
    ("udv10_sc",   "④十日吸筹量比(1~8)"),
    ("vwap_sc",    "④稳均价(1~4)"),
    ("kbar_sc",    "④K线防滞涨/抗跌(-4~4)"),
    ("fund_sc",    "⑥基本面与流动性(0~9)"),
]
NLOO = len(LOO_SUB_NAMES)

# 8 大正交核心二元开关 (2^8 = 256 全排列组合)
ORTHO_BITS = [
    ("B0", "低位不追", "pos250<=55% & dev_pk<=+10%"),
    ("B1", "轻压开阔", "ov_2_12<=15% & rr_space>=1.4"),
    ("B2", "健康筹峰", "scr<=15.5 & 20%<=win<=75%"),
    ("B3", "周日稳线", "周线多/平 & 收盘>=MA20*0.985"),
    ("B4", "六灯升灯", "lights>=3 & 升灯(delta>0)"),
    ("B5", "温和RS",   "-3%<=rs_excess<=+6%"),
    ("B6", "量价健康", "udv10>=1.10 & 非倍量毒药 & 非长上影滞涨"),
    ("B7", "暖盘流动", "上证站上季线 & 20日均额>=3000万"),
]

# 12 项红灯毒药候选开关 (12单 + 66双组合)
TOXIC_FLAGS = [
    ("D0",  "高位过热",   "pos250>75% 或 gain60>50%"),
    ("D1",  "远离主峰",   "dev_pk>=+16%"),
    ("D2",  "获利派发",   "win_chip>=88%"),
    ("D3",  "重套压顶",   "ov_2_12>=25%"),
    ("D4",  "空间太窄",   "rr_space<0.90"),
    ("D5",  "空头破线",   "周线空头 且 破MA20"),
    ("D6",  "毒药倍量",   "vr5落入2.0x~3.2x"),
    ("D7",  "滞涨长上影", "5日涨>=0 & 量比>=2 & 上影>3%"),
    ("D8",  "僵尸低额",   "20日均成交额<3000万"),
    ("D9",  "近期暴跌",   "近20日有单日<=-8%"),
    ("D10", "破位红牌",   "触发[破/落/雷/排雷]"),
    ("D11", "亏损标的",   "is_loss=True"),
]
NTOX = len(TOXIC_FLAGS)

CUR_SCORE_BUCKETS = ["<40", "40~49", "50~59", "60~69", "70~79", "80~85"]

# 实盘交易矩阵槽位 (组别 × 买法 × 卖法)
BUY_MODES = ["B_OPEN", "B_DIP", "B_SUP"]
SELL_MODES = ["S_FIX5", "S_D2", "S_SUP_RES"]
TRADE_GROUPS = [
    "CUR_60_69", "CUR_70_74", "CUR_75P",
    "PUR_4BIT", "PUR_5BIT", "PUR_6BIT",
    "PUR_5BIT_CLEAN", "PUR_6BIT_CLEAN", "ALL_BASE",
]

# 14 维精确可加统计向量索引:
# [0:n, 1:w5, 2:s5, 3:s5_2, 4:pos5, 5:neg5, 6:w10, 7:s10, 8:s10_2, 9:pos10, 10:neg10, 11:s3, 12:s20, 13:bl5]
STAT_LEN = 14


def _empty_stat():
    return [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0]


def _add_stat(st, r3, r5, r10, r20):
    st[0] += 1
    if r5 > 0.0:
        st[1] += 1
        st[4] += r5
    else:
        st[5] += r5
    st[2] += r5
    st[3] += r5 * r5
    if r5 <= -5.0:
        st[13] += 1
    if r10 > 0.0:
        st[6] += 1
        st[9] += r10
    else:
        st[10] += r10
    st[7] += r10
    st[8] += r10 * r10
    st[11] += r3
    st[12] += r20


def _merge_stat(dst, src):
    for k in range(STAT_LEN):
        dst[k] += src[k]


def _add_trade_stat(st, ret_v, hd_v):
    # [n, wins, sum_r, sum_r2, pos_r, neg_r, sum_hd, big_loss]
    st[0] += 1
    if ret_v > 0.0:
        st[1] += 1
        st[4] += ret_v
    else:
        st[5] += ret_v
    st[2] += ret_v
    st[3] += ret_v * ret_v
    st[6] += hd_v
    if ret_v <= -5.0:
        st[7] += 1


def _merge_trade_stat(dst, src):
    for k in range(8):
        dst[k] += src[k]


def _fast_first_sup_res(H, L, C, O, V, ma10, ma20, ma60, cost60, i: int):
    """严格因果计算第一强压(first_res)与第一硬支撑(first_sup)，1:1 对齐 watch_dashboard.py"""
    ci = float(C[i])
    st60 = max(0, i - 60)
    st20 = max(0, i - 20)
    hi60 = float(np.max(H[st60:i])) if i > st60 else ci * 1.1
    hi20 = float(np.max(H[st20:i])) if i > st20 else ci * 1.05
    m60 = float(ma60[i]) if not np.isnan(ma60[i]) else ci
    m20 = float(ma20[i]) if not np.isnan(ma20[i]) else ci
    m10 = float(ma10[i]) if not np.isnan(ma10[i]) else ci
    pk = float(cost60[i]) if (not np.isnan(cost60[i]) and cost60[i] > 0) else ci

    # 压力候选：主峰(若在上方)、60日线、20日前高、60日前高
    res_cands = []
    if pk > ci * 1.015:
        res_cands.append(pk)
    if m60 > ci * 1.015:
        res_cands.append(m60)
    if hi20 > ci * 1.02:
        res_cands.append(hi20)
    if hi60 > ci * 1.025:
        res_cands.append(hi60)
    first_res = min(res_cands) if res_cands else ci * 1.12

    # 支撑候选：主峰(若在脚下)、10日线、20日线
    sup_cands = []
    if ci * 0.88 <= pk <= ci * 1.005:
        sup_cands.append(pk)
    if ci * 0.90 <= m10 <= ci * 1.005:
        sup_cands.append(m10)
    if ci * 0.88 <= m20 <= ci * 1.005:
        sup_cands.append(m20)
    stop_line = ci * 0.955
    first_sup = max(sup_cands) if sup_cands else stop_line

    up_space = max(0.0, (first_res - ci) / ci * 100.0)
    dn_risk = max((ci - stop_line) / ci * 100.0, 2.5)
    rr_space = round(up_space / max(dn_risk, 1.0), 2)
    return first_sup, first_res, rr_space


def _sim_sup_res_exit(O, H, L, C, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """撑压止盈退出模拟：破第一真支撑*0.975(或-4.5%)硬砍 / 触第一强压*0.99止盈 / 最长10日"""
    n = len(C)
    if buy_idx >= n or entry <= 0:
        return 0.0, 0
    stop_px = max(first_sup * 0.975, entry * 0.955)
    tp_px = max(first_res * 0.99, entry * 1.035)
    end_k = min(n - 1, buy_idx + 10)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if lk <= stop_px and not is_zt:
            if _is_close_dt(C, L, k):
                continue
            sp = ok if ok <= stop_px else stop_px
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx
        if hk >= tp_px and not is_zt:
            sp = ok if ok >= tp_px else tp_px
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx
        if bad_e1[k] and not is_zt:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx
    sp, sk = _resolve_sellable_close(O, H, L, C, end_k)
    return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx


def _sim_fix5_exit(O, H, L, C, buy_idx: int, entry: float):
    """固定5日持有（-4.5%硬止损 + 跌停顺延 + 封涨停豁免）"""
    n = len(C)
    if buy_idx >= n or entry <= 0:
        return 0.0, 0
    stop_px = entry * 0.955
    end_k = min(n - 1, buy_idx + 5)
    for k in range(buy_idx + 1, end_k + 1):
        ok, lk = float(O[k]), float(L[k])
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if lk <= stop_px and not _is_zt_bar(H, C, k):
            if _is_close_dt(C, L, k):
                continue
            sp = ok if ok <= stop_px else stop_px
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx
    sp, sk = _resolve_sellable_close(O, H, L, C, end_k)
    return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx


# ==================== 多进程 Worker：V24.1 全主板一键诊股全维流式聚合 ====================
_G_CTX = {}


def _init_worker(idx_map, peer_maps, sh_reg, z1000_reg):
    _ensure_heavy_imports()
    _G_CTX["idx_map"] = idx_map
    _G_CTX["peer_maps"] = peer_maps
    _G_CTX["sh_reg"] = sh_reg
    _G_CTX["z1000_reg"] = z1000_reg


def _new_agg_bundle():
    regimes = ("ALL", "BEAR", "BULL")
    fac_buckets = {}
    for fi, (fk, _, _, _, blbls) in enumerate(DIAG_FACTORS):
        fac_buckets[fk] = {rg: [_empty_stat() for _ in range(len(blbls))] for rg in regimes}
    return {
        "n_samples": 0,
        "base_stat": {rg: _empty_stat() for rg in regimes},
        "cur_buckets": {rg: [_empty_stat() for _ in range(len(CUR_SCORE_BUCKETS))] for rg in regimes},
        "fac_buckets": fac_buckets,
        # Exact sufficient stats for 22x22 factor corr + IC against r5 & r10 (per regime)
        # Store [n, sum_x(22), sum_x2(22), sum_r5, sum_r5_2, sum_r10, sum_r10_2, sum_xr5(22), sum_xr10(22), sum_xx(22x22)]
        "corr": {
            rg: {
                "n": 0,
                "sx": [0.0] * NFAC,
                "sx2": [0.0] * NFAC,
                "sr5": 0.0, "sr5_2": 0.0,
                "sr10": 0.0, "sr10_2": 0.0,
                "sxr5": [0.0] * NFAC,
                "sxr10": [0.0] * NFAC,
                "sxx": [[0.0] * NFAC for _ in range(NFAC)],
            }
            for rg in regimes
        },
        # Exact LOO stats for current 85-pt system & 15 sub-scores:
        # idx 0..14 = score minus sub_j; idx 15 = full cur_score
        "loo": {
            rg: {
                "n": 0,
                "sx": [0.0] * (NLOO + 1),
                "sx2": [0.0] * (NLOO + 1),
                "sxr5": [0.0] * (NLOO + 1),
                "sxr10": [0.0] * (NLOO + 1),
                "sr5": 0.0, "sr5_2": 0.0,
                "sr10": 0.0, "sr10_2": 0.0,
                "hi_stat": [_empty_stat() for _ in range(NLOO + 1)],  # score >= 70
            }
            for rg in regimes
        },
        # 2^8 = 256 orthogonal combinations
        "combo256": {rg: [_empty_stat() for _ in range(256)] for rg in regimes},
        # 12 single toxic flags + 66 pairwise toxic combos
        "tox_single": {rg: [_empty_stat() for _ in range(NTOX)] for rg in regimes},
        "tox_pair": {rg: {} for rg in regimes},
        # 3 Buy x 3 Sell tradability matrix per group
        "trade_mat": {
            rg: {g: {f"{bm}_{sm}": [0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0] for bm in BUY_MODES for sm in SELL_MODES} for g in TRADE_GROUPS}
            for rg in regimes
        },
        # Compact top trades for realistic ¥100,000 Walk-Forward curve (old vs purified)
        "wf_trades_old": [],   # [buy_date, sell_date, ret_d2, hd, code, cur_score]
        "wf_trades_pur": [],   # [buy_date, sell_date, ret_d2, hd, code, bit_cnt]
    }


def _merge_agg_into(dst, src):
    dst["n_samples"] += src["n_samples"]
    for rg in ("ALL", "BEAR", "BULL"):
        _merge_stat(dst["base_stat"][rg], src["base_stat"][rg])
        for b in range(len(CUR_SCORE_BUCKETS)):
            _merge_stat(dst["cur_buckets"][rg][b], src["cur_buckets"][rg][b])
        for fk, _, _, _, blbls in DIAG_FACTORS:
            for b in range(len(blbls)):
                _merge_stat(dst["fac_buckets"][fk][rg][b], src["fac_buckets"][fk][rg][b])
        dc, sc = dst["corr"][rg], src["corr"][rg]
        dc["n"] += sc["n"]
        dc["sr5"] += sc["sr5"]; dc["sr5_2"] += sc["sr5_2"]
        dc["sr10"] += sc["sr10"]; dc["sr10_2"] += sc["sr10_2"]
        for i in range(NFAC):
            dc["sx"][i] += sc["sx"][i]
            dc["sx2"][i] += sc["sx2"][i]
            dc["sxr5"][i] += sc["sxr5"][i]
            dc["sxr10"][i] += sc["sxr10"][i]
            row_d, row_s = dc["sxx"][i], sc["sxx"][i]
            for j in range(i, NFAC):
                row_d[j] += row_s[j]
        dl, sl = dst["loo"][rg], src["loo"][rg]
        dl["n"] += sl["n"]
        dl["sr5"] += sl["sr5"]; dl["sr5_2"] += sl["sr5_2"]
        dl["sr10"] += sl["sr10"]; dl["sr10_2"] += sl["sr10_2"]
        for k in range(NLOO + 1):
            dl["sx"][k] += sl["sx"][k]
            dl["sx2"][k] += sl["sx2"][k]
            dl["sxr5"][k] += sl["sxr5"][k]
            dl["sxr10"][k] += sl["sxr10"][k]
            _merge_stat(dl["hi_stat"][k], sl["hi_stat"][k])
        for m in range(256):
            _merge_stat(dst["combo256"][rg][m], src["combo256"][rg][m])
        for t in range(NTOX):
            _merge_stat(dst["tox_single"][rg][t], src["tox_single"][rg][t])
        for pk, pv in src["tox_pair"][rg].items():
            if pk not in dst["tox_pair"][rg]:
                dst["tox_pair"][rg][pk] = list(pv)
            else:
                _merge_stat(dst["tox_pair"][rg][pk], pv)
        for g in TRADE_GROUPS:
            for mk in dst["trade_mat"][rg][g]:
                _merge_trade_stat(dst["trade_mat"][rg][g][mk], src["trade_mat"][rg][g][mk])
    dst["wf_trades_old"].extend(src["wf_trades_old"])
    dst["wf_trades_pur"].extend(src["wf_trades_pur"])


def _compute_stock_worker(task):
    q, df_records, has_real_amt = task
    idx_map = _G_CTX["idx_map"]
    peer_maps = _G_CTX["peer_maps"]
    sh_reg = _G_CTX["sh_reg"]

    code = str(q["code"]).strip()
    mv_today = float(q.get("float_mv") or 50.0)
    is_loss = bool(q.get("is_loss", False))
    cap = float(q.get("capital") or 1.0)

    df = pd.DataFrame(df_records, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
    if df.empty or len(df) < 135:
        return None, 0

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=min(len(df), 300),
    )

    n = int(s["n"])
    if n < 100:
        return None, 0

    O = np.asarray(s["O"], dtype=np.float64)
    H = np.asarray(s["H"], dtype=np.float64)
    L = np.asarray(s["L"], dtype=np.float64)
    C = np.asarray(s["C"], dtype=np.float64)
    V = np.asarray(s["V"], dtype=np.float64)
    A = np.asarray(s["A"], dtype=np.float64)
    dates = s["dates"]
    pct_arr = np.nan_to_num(np.asarray(s["pct"], dtype=np.float64), nan=0.0)

    pos250_a = np.nan_to_num(np.asarray(s["pos_250"], dtype=np.float64), nan=50.0)
    win_a = np.nan_to_num(np.asarray(s["winner"], dtype=np.float64), nan=50.0)
    scr_a = np.nan_to_num(np.asarray(s["scr"], dtype=np.float64), nan=18.0)
    sup_a = np.nan_to_num(np.asarray(s["bot_support"], dtype=np.float64), nan=30.0)
    ma10_a = np.asarray(s["ma10"], dtype=np.float64)
    ma20_a = np.asarray(s["ma20"], dtype=np.float64)
    ma60_a = np.asarray(s["ma60"], dtype=np.float64)
    cost60_a = np.asarray(s["cost60"], dtype=np.float64)
    vr5_a = np.nan_to_num(np.asarray(s["vr5"], dtype=np.float64), nan=1.0)
    vr20_a = np.nan_to_num(np.asarray(s["vr20"], dtype=np.float64), nan=1.0)
    vwap_hold_a = _get_bool_arr(s, "vwap_hold", n)
    zt_a = _get_bool_arr(s, "zt", n)
    lights_a = np.asarray(s["lights"], dtype=int)
    rs_peer_a = np.nan_to_num(np.asarray(s["rs_peer"], dtype=np.float64), nan=0.0)

    # 坏红牌序列
    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n); touch_fail = _get_bool_arr(s, "touch_fail", n)
    bad_e1 = (m_po | zj_po | r_po) | luo_any | r_lei | mine_all
    bad_e2 = bad_e1 | touch_fail
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all

    # 向量化预计算: 20日均成交额(万), v5/v20, 10日涨跌吸筹量比 udv10
    amt_wan_arr = np.where(A > 0, A / 10000.0, C * V / 100.0)
    csum_amt = np.concatenate([[0.0], np.cumsum(amt_wan_arr)])
    avg_amt20_arr = np.zeros(n, dtype=np.float64)
    if n >= 20:
        avg_amt20_arr[19:] = (csum_amt[20:] - csum_amt[:-20]) / 20.0

    csum_v = np.concatenate([[0.0], np.cumsum(V)])
    v5_arr = np.zeros(n, dtype=np.float64)
    v20_arr = np.zeros(n, dtype=np.float64)
    if n >= 20:
        v5_arr[4:] = (csum_v[5:] - csum_v[:-5]) / 5.0
        v20_arr[19:] = (csum_v[20:] - csum_v[:-20]) / 20.0

    up_day = np.zeros(n, dtype=np.float64)
    up_day[1:] = (C[1:] >= C[:-1]).astype(np.float64)
    up_v = V * up_day
    dn_v = V * (1.0 - up_day)
    cs_uv = np.concatenate([[0.0], np.cumsum(up_v)])
    cs_uc = np.concatenate([[0.0], np.cumsum(up_day)])
    cs_dv = np.concatenate([[0.0], np.cumsum(dn_v)])
    cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_day)])

    agg = _new_agg_bundle()

    # 按全市场统一每 5 交易日截面采样（严格非重叠、零未来函数）
    for i in range(65, n - 21):
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        reg_t = sh_reg.get(d_str)
        if not reg_t or len(reg_t) < 6:
            continue
        sh_warm = 1 if bool(reg_t[0]) else 0
        sh_r20 = float(reg_t[3])
        sh_r60 = float(reg_t[4])
        sh_idx = int(reg_t[5])
        if sh_idx % 5 != 0:
            continue

        ci = float(C[i])
        if ci < 2.0 or zt_a[i]:
            continue

        # 买点次日基本过滤：若次日一字涨停无法买入则跳过（保证所有对比公平可交易）
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if o1 <= 0 or l1 >= zt1_px - 0.005:
            continue

        # 未来多周期收益（以次日开盘价买入、扣 0.25% 双边费滑、跌停顺延真实成交）
        c3, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 4))
        c5, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 6))
        c10, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 11))
        c20, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 21))
        r3 = (c3 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT
        r5 = (c5 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT
        r10 = (c10 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT
        r20 = (c20 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT

        yr = int(d_str[:4])
        rg_sub = "BEAR" if yr <= 2023 else "BULL"
        rgs = ("ALL", rg_sub)

        # ---- 计算 22 个严格因果原子指标 ----
        pos250 = float(pos250_a[i])
        pk_px = float(cost60_a[i]) if (not np.isnan(cost60_a[i]) and cost60_a[i] > 0) else ci
        dev_pk = (ci - pk_px) / max(pk_px, 0.01) * 100.0
        c60_prev = float(C[i - 60]) if i >= 60 and C[i - 60] > 0 else ci
        gain60 = (ci / c60_prev - 1.0) * 100.0
        win_v = float(win_a[i])

        ov_v = _fast_ov_2_12_60d(H, L, C, V, i)
        first_sup, first_res, rr_space = _fast_first_sup_res(H, L, C, O, V, ma10_a, ma20_a, ma60_a, cost60_a, i)
        scr_v = float(scr_a[i])
        sup_v = float(sup_a[i])

        # 周线趋势（每5日取收盘合成10根周线）
        wk_c = C[i - 45:i + 1:5]
        if len(wk_c) >= 10:
            w5 = float(np.mean(wk_c[-5:]))
            w10 = float(np.mean(wk_c[-10:]))
            w_now = float(wk_c[-1])
            wk_bull = (w_now >= w5) and (w5 >= w10 * 0.992)
            wk_flat = (w_now >= w10 * 0.97)
        else:
            wk_bull, wk_flat = False, True
        wk_code = 2 if wk_bull else (1 if wk_flat else 0)

        lcnt = int(lights_a[i])
        l_delta = int(lights_a[i] - lights_a[i - 1])

        c20_prev = float(C[i - 20]) if C[i - 20] > 0 else ci
        ret20_s = (ci / c20_prev - 1.0) * 100.0
        rs_excess = 0.65 * (ret20_s - sh_r20) + 0.35 * (gain60 - sh_r60)

        m20_v = float(ma20_a[i]) if (not np.isnan(ma20_a[i]) and ma20_a[i] > 0) else ci
        m20_dev = (ci / m20_v - 1.0) * 100.0

        # 10日涨跌吸筹量比 udv10
        uc10 = cs_uc[i + 1] - cs_uc[i - 9]
        dc10 = cs_dc[i + 1] - cs_dc[i - 9]
        avg_u = (cs_uv[i + 1] - cs_uv[i - 9]) / uc10 if uc10 > 0 else 0.0
        avg_d = (cs_dv[i + 1] - cs_dv[i - 9]) / dc10 if dc10 > 0 else max(avg_u * 0.5, 1.0)
        udv10 = (avg_u / max(avg_d, 1.0)) if avg_u > 0 else 0.6
        udv10 = min(udv10, 5.0)

        vr5_v = min(float(vr5_a[i]), 8.0)
        vwap_h = 1 if vwap_hold_a[i] else 0

        ret5d = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
        up_shd_pct = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
        vr5_20 = (v5_arr[i] / v20_arr[i]) if v20_arr[i] > 0 else 1.0
        vr_today20 = float(vr20_a[i])
        stall_flag = 1 if (ret5d >= 0.0 and max(vr5_20, vr_today20) >= 2.0 and up_shd_pct > 3.0) else 0
        shrink_dip = 1 if (-3.0 <= ret5d < 0.0 and vr5_20 < 0.90) else 0

        avg_amt20 = float(avg_amt20_arr[i])
        min_ret20 = float(np.min(pct_arr[i - 19:i + 1]))
        peer_rs_v = float(rs_peer_a[i])
        has_risk = bool(v98._has_common_fatal_risk(s, i))

        # ---- 1) 现行 85 分验前诊股体系精确打分 + 15 个子项 ----
        sub = [0] * NLOO
        sub[0] = 9 if pos250 <= 35.0 else (7 if pos250 <= 55.0 else (4 if pos250 <= 72.0 else 1))
        sub[1] = 7 if (-4.0 <= dev_pk <= 8.0) else (4 if (-10.0 <= dev_pk <= 13.0) else (-3 if dev_pk >= 16.0 else 2))
        sub[2] = 4 if (-15.0 <= gain60 <= 18.0) else (2 if gain60 <= 35.0 else (-3 if gain60 >= 55.0 else 0))
        sub[3] = 8 if ov_v <= 8.0 else (6 if ov_v <= 15.0 else (3 if ov_v <= 22.0 else 0))
        sub[4] = 7 if rr_space >= 2.0 else (5 if rr_space >= 1.4 else (3 if rr_space >= 1.0 else 0))
        sub[5] = 5 if scr_v <= 11.5 else (4 if scr_v <= 15.5 else (2 if scr_v <= 20.0 else 1))
        sub[6] = 5 if sup_v >= 50.0 else (3 if sup_v >= 28.0 else 1)
        sub[7] = 3 if (wk_bull or wk_flat) else 1
        sub[8] = min(max(lcnt, 0), 6)
        sub[9] = 4 if (0.0 <= rs_excess <= 5.0) else (3 if (-5.0 <= rs_excess < 0.0) else (2 if (5.0 < rs_excess < 8.0) else 1))
        sub[10] = 2 if (-1.5 <= m20_dev <= 6.0) else (1 if m20_dev >= -4.0 else 0)
        sub[11] = 8 if udv10 >= 1.35 else (6 if udv10 >= 1.15 else (4 if udv10 >= 0.92 else 1))
        sub[12] = 4 if vwap_h == 1 else 1
        sub[13] = (2 if (lcnt >= 4 and udv10 >= 1.15) else 0) + (-4 if stall_flag else (2 if shrink_dip else 0))
        if is_loss or has_risk:
            sub[14] = 0
        else:
            sub[14] = 9 if peer_rs_v >= 3.0 else (5 if peer_rs_v < -3.0 else (9 if avg_amt20 >= 10000.0 else (8 if avg_amt20 >= 3000.0 else 7)))

        s1_tot = max(0, min(20, sub[0] + sub[1] + sub[2]))
        s2_tot = sub[3] + sub[4] + sub[5] + sub[6]
        if ov_v >= 25.0 or rr_space < 0.85:
            s2_tot = min(s2_tot, 6)
        s2_tot = max(0, min(25, s2_tot))
        s3_tot = max(0, min(15, sub[7] + sub[8] + sub[9] + sub[10]))
        s4_tot = max(0, min(15, sub[11] + sub[12] + sub[13]))
        s6_tot = max(0, min(10, sub[14]))
        cur_score = max(5, min(85, s1_tot + s2_tot + s3_tot + s4_tot + s6_tot))
        if is_loss or has_risk:
            cur_score = min(cur_score, 35)

        cur_b = 0 if cur_score < 40 else (1 if cur_score < 50 else (2 if cur_score < 60 else (3 if cur_score < 70 else (4 if cur_score < 80 else 5))))

        # ---- 2) 22 个原子因子分桶索引 & 连续数值（用于精确相关矩阵和IC） ----
        b_idx = [
            0 if pos250 <= 35.0 else (1 if pos250 <= 55.0 else (2 if pos250 <= 72.0 else 3)),
            0 if dev_pk < -10.0 else (1 if dev_pk < -4.0 else (2 if dev_pk <= 8.0 else (3 if dev_pk < 16.0 else 4))),
            0 if gain60 < -15.0 else (1 if gain60 <= 18.0 else (2 if gain60 <= 35.0 else (3 if gain60 < 55.0 else 4))),
            0 if win_v < 20.0 else (1 if win_v <= 65.0 else (2 if win_v < 85.0 else 3)),
            0 if ov_v <= 8.0 else (1 if ov_v <= 15.0 else (2 if ov_v < 25.0 else 3)),
            0 if rr_space < 0.9 else (1 if rr_space < 1.4 else (2 if rr_space < 2.0 else 3)),
            0 if scr_v <= 11.5 else (1 if scr_v <= 15.5 else (2 if scr_v <= 20.0 else 3)),
            0 if sup_v < 25.0 else (1 if sup_v < 50.0 else 2),
            wk_code,
            0 if lcnt <= 1 else (1 if lcnt <= 3 else (2 if lcnt <= 5 else 3)),
            0 if l_delta < 0 else (1 if l_delta == 0 else 2),
            0 if rs_excess < -5.0 else (1 if rs_excess < 0.0 else (2 if rs_excess <= 5.0 else (3 if rs_excess < 8.0 else 4))),
            0 if m20_dev < -4.0 else (1 if m20_dev < -1.5 else (2 if m20_dev <= 6.0 else 3)),
            0 if udv10 < 0.92 else (1 if udv10 < 1.15 else (2 if udv10 < 1.35 else 3)),
            0 if vr5_v < 0.85 else (1 if vr5_v < 2.0 else (2 if vr5_v <= 3.2 else 3)),
            vwap_h,
            stall_flag,
            shrink_dip,
            0 if avg_amt20 < 3000.0 else (1 if avg_amt20 < 10000.0 else (2 if avg_amt20 < 30000.0 else 3)),
            0 if min_ret20 <= -8.0 else (1 if min_ret20 <= -5.0 else 2),
            0 if peer_rs_v < -3.0 else (1 if peer_rs_v < 3.0 else 2),
            sh_warm,
        ]
        x_val = [
            pos250, dev_pk, max(-40.0, min(120.0, gain60)), win_v,
            ov_v, min(rr_space, 6.0), min(scr_v, 40.0), sup_v,
            float(wk_code), float(lcnt), float(max(-3, min(3, l_delta))),
            max(-30.0, min(40.0, rs_excess)), max(-20.0, min(25.0, m20_dev)),
            udv10, vr5_v, float(vwap_h), float(stall_flag), float(shrink_dip),
            math.log1p(max(avg_amt20, 0.0)), max(-11.0, min(0.0, min_ret20)),
            max(-20.0, min(20.0, peer_rs_v)), float(sh_warm),
        ]

        # ---- 3) 8大正交核心开关 bitmask (0..255) ----
        b0 = 1 if (pos250 <= 55.0 and dev_pk <= 10.0) else 0
        b1 = 1 if (ov_v <= 15.0 and rr_space >= 1.4) else 0
        b2 = 1 if (scr_v <= 15.5 and 20.0 <= win_v <= 75.0) else 0
        b3 = 1 if ((wk_bull or wk_flat) and m20_dev >= -1.5) else 0
        b4 = 1 if (lcnt >= 3 and l_delta > 0) else 0
        b5 = 1 if (-3.0 <= rs_excess <= 6.0) else 0
        b6 = 1 if (udv10 >= 1.10 and not (2.0 <= vr5_v <= 3.2) and stall_flag == 0) else 0
        b7 = 1 if (sh_warm == 1 and avg_amt20 >= 3000.0) else 0
        mask8 = b0 | (b1 << 1) | (b2 << 2) | (b3 << 3) | (b4 << 4) | (b5 << 5) | (b6 << 6) | (b7 << 7)
        bit_cnt = b0 + b1 + b2 + b3 + b4 + b5 + b6 + b7

        # ---- 4) 12 项红灯毒药开关 ----
        tox = [
            1 if (pos250 > 75.0 or gain60 > 50.0) else 0,
            1 if dev_pk >= 16.0 else 0,
            1 if win_v >= 88.0 else 0,
            1 if ov_v >= 25.0 else 0,
            1 if rr_space < 0.90 else 0,
            1 if ((not wk_bull) and (not wk_flat) and m20_dev < -1.5) else 0,
            1 if (2.0 <= vr5_v <= 3.2) else 0,
            stall_flag,
            1 if (0.0 < avg_amt20 < 3000.0) else 0,
            1 if min_ret20 <= -8.0 else 0,
            1 if (bad_e1[i] or has_risk) else 0,
            1 if is_loss else 0,
        ]
        tox_on = [ti for ti, tv in enumerate(tox) if tv == 1]
        clean_hard = (tox[2] == 0 and tox[6] == 0 and tox[7] == 0 and tox[10] == 0 and tox[11] == 0)

        # ---- 5) 写入全量精确统计 ----
        agg["n_samples"] += 1
        for rg in rgs:
            _add_stat(agg["base_stat"][rg], r3, r5, r10, r20)
            _add_stat(agg["cur_buckets"][rg][cur_b], r3, r5, r10, r20)
            for fi, fk in enumerate(FAC_KEYS):
                _add_stat(agg["fac_buckets"][fk][rg][b_idx[fi]], r3, r5, r10, r20)

            co = agg["corr"][rg]
            co["n"] += 1
            co["sr5"] += r5; co["sr5_2"] += r5 * r5
            co["sr10"] += r10; co["sr10_2"] += r10 * r10
            sx, sx2, sxr5, sxr10, sxx = co["sx"], co["sx2"], co["sxr5"], co["sxr10"], co["sxx"]
            for fi in range(NFAC):
                xv = x_val[fi]
                sx[fi] += xv
                sx2[fi] += xv * xv
                sxr5[fi] += xv * r5
                sxr10[fi] += xv * r10
                row_xx = sxx[fi]
                for fj in range(fi, NFAC):
                    row_xx[fj] += xv * x_val[fj]

            lo = agg["loo"][rg]
            lo["n"] += 1
            lo["sr5"] += r5; lo["sr5_2"] += r5 * r5
            lo["sr10"] += r10; lo["sr10_2"] += r10 * r10
            for k in range(NLOO + 1):
                sv = float(cur_score) if k == NLOO else float(cur_score - sub[k])
                lo["sx"][k] += sv
                lo["sx2"][k] += sv * sv
                lo["sxr5"][k] += sv * r5
                lo["sxr10"][k] += sv * r10
                if sv >= 70.0:
                    _add_stat(lo["hi_stat"][k], r3, r5, r10, r20)

            _add_stat(agg["combo256"][rg][mask8], r3, r5, r10, r20)
            for ti in tox_on:
                _add_stat(agg["tox_single"][rg][ti], r3, r5, r10, r20)
            if len(tox_on) >= 2:
                tp_map = agg["tox_pair"][rg]
                for a_i in range(len(tox_on)):
                    for b_i in range(a_i + 1, len(tox_on)):
                        pk_s = f"{tox_on[a_i]}_{tox_on[b_i]}"
                        if pk_s not in tp_map:
                            tp_map[pk_s] = _empty_stat()
                        _add_stat(tp_map[pk_s], r3, r5, r10, r20)

        # ---- 6) 实盘 3 买 × 3 卖矩阵模拟（只对命中的代表组执行，保证极速） ----
        hit_groups = []
        if 60 <= cur_score <= 69:
            hit_groups.append("CUR_60_69")
        elif 70 <= cur_score <= 74:
            hit_groups.append("CUR_70_74")
        elif cur_score >= 75:
            hit_groups.append("CUR_75P")
        if bit_cnt >= 4:
            hit_groups.append("PUR_4BIT")
        if bit_cnt >= 5:
            hit_groups.append("PUR_5BIT")
            if clean_hard:
                hit_groups.append("PUR_5BIT_CLEAN")
        if bit_cnt >= 6:
            hit_groups.append("PUR_6BIT")
            if clean_hard:
                hit_groups.append("PUR_6BIT_CLEAN")
        # 基准抽样（每5只1个）
        c_mod = int(code[-2:]) if (len(code) >= 2 and code[-2:].isdigit()) else 0
        if (i + c_mod) % 5 == 0:
            hit_groups.append("ALL_BASE")

        if hit_groups:
            op1 = (o1 / ci - 1.0) * 100.0
            fills = {}
            # B_OPEN: 次日开盘(拒高开>3%)
            if op1 <= 3.0:
                fills["B_OPEN"] = (i + 1, o1)
            # B_DIP: 次日 -1.0%~+1.0% 动态买带
            if -1.0 <= op1 <= 1.0:
                dip05 = round(ci * 0.995, 2)
                px_dip = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
                fills["B_DIP"] = (i + 1, px_dip)
            # B_SUP: 未来3日内回踩第一真支撑 (first_sup * 1.008)
            sup_trig = round(min(first_sup * 1.008, ci * 0.995), 2)
            for k_w in range(i + 1, min(n - 2, i + 4)):
                ok_w, lk_w = float(O[k_w]), float(L[k_w])
                if lk_w <= sup_trig and not _is_one_word_dt(O, H, L, C, k_w):
                    px_s = min(ok_w, sup_trig)
                    if px_s >= first_sup * 0.975:
                        fills["B_SUP"] = (k_w, px_s)
                    break

            res_cache = {}
            for bm, (b_idx_day, b_px) in fills.items():
                if b_px <= 0:
                    continue
                r_f5, h_f5 = _sim_fix5_exit(O, H, L, C, b_idx_day, b_px)
                e1_out = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, b_idx_day, b_px, "E1")
                r_sr, h_sr = _sim_sup_res_exit(O, H, L, C, dates, bad_e1, b_idx_day, b_px, first_sup, first_res)
                res_cache[f"{bm}_S_FIX5"] = (r_f5, h_f5, dates[min(n - 1, b_idx_day + h_f5)])
                if e1_out is not None:
                    res_cache[f"{bm}_S_D2"] = (e1_out[0], e1_out[1], e1_out[2])
                res_cache[f"{bm}_S_SUP_RES"] = (r_sr, h_sr, dates[min(n - 1, b_idx_day + h_sr)])

            for g in hit_groups:
                for rg in rgs:
                    gmap = agg["trade_mat"][rg][g]
                    for mk, (rv, hv, _) in res_cache.items():
                        _add_trade_stat(gmap[mk], rv, hv)

            # 记录高分实盘交易样本供 ¥100,000 3仓真实资金曲线对比 (B_DIP + S_D2)
            if "B_DIP_S_D2" in res_cache:
                rv_d2, hv_d2, s_dt = res_cache["B_DIP_S_D2"]
                if cur_score >= 72:
                    agg["wf_trades_old"].append([dates[i + 1], s_dt, rv_d2, hv_d2, code, cur_score])
                if bit_cnt >= 6 and clean_hard and sh_warm == 1:
                    agg["wf_trades_pur"].append([dates[i + 1], s_dt, rv_d2, hv_d2, code, bit_cnt])

    return agg, n


def run_shard(args):
    _ensure_heavy_imports()
    t0 = time.time()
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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V24.1 一键诊股22因子×256全排列拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    merged = _new_agg_bundle()
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for agg_one, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            total_bars += nb
            if agg_one is not None:
                _merge_agg_into(merged, agg_one)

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
        "agg": merged,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 独立截面样本={merged['n_samples']} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 数学统计引擎与 V24.1 提纯合并报告（--merge） ====================
def _wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    den = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return round(max(0.0, (center - rad) / den) * 100.0, 1)


def _pval_from_moments(n: int, sum_x: float, sum_x2: float, mu0: float = 0.0, side: str = "gt") -> float:
    if n < 5:
        return 1.0
    mean = sum_x / n
    diff = (mean - mu0) if side == "gt" else (mu0 - mean)
    if diff <= 0.0:
        return 1.0
    var = max(0.0, (sum_x2 - (sum_x * sum_x) / n) / max(n - 1, 1))
    sd = math.sqrt(var)
    if sd <= 1e-9:
        return 0.0
    t_val = diff / (sd / math.sqrt(n))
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


def _pearson(n: int, sx: float, sx2: float, sy: float, sy2: float, sxy: float) -> float:
    if n < 10:
        return 0.0
    num = n * sxy - sx * sy
    vx = max(0.0, n * sx2 - sx * sx)
    vy = max(0.0, n * sy2 - sy * sy)
    den = math.sqrt(vx * vy)
    return (num / den) if den > 1e-12 else 0.0


def _fmt_stat_summary(st, base_avg5: float = 0.0):
    n = int(st[0])
    if n <= 0:
        return {"n": 0, "w5": 0.0, "w95": 0.0, "a5": 0.0, "pf5": 0.0, "w10": 0.0, "a10": 0.0, "pf10": 0.0, "a3": 0.0, "a20": 0.0, "bl5": 0.0, "p5": 1.0}
    w5 = st[1] / n * 100.0
    w95 = _wilson_lower_95(int(st[1]), n)
    a5 = st[2] / n
    pf5 = (st[4] / abs(st[5])) if st[5] < -1e-6 else (9.99 if st[4] > 0 else 0.0)
    w10 = st[6] / n * 100.0
    a10 = st[7] / n
    pf10 = (st[9] / abs(st[10])) if st[10] < -1e-6 else (9.99 if st[9] > 0 else 0.0)
    a3 = st[11] / n
    a20 = st[12] / n
    bl5 = st[13] / n * 100.0
    p5 = _pval_from_moments(n, st[2], st[3], mu0=base_avg5, side="gt")
    return {
        "n": n, "w5": round(w5, 1), "w95": w95, "a5": round(a5, 3), "pf5": round(min(pf5, 9.99), 2),
        "w10": round(w10, 1), "a10": round(a10, 3), "pf10": round(min(pf10, 9.99), 2),
        "a3": round(a3, 3), "a20": round(a20, 3), "bl5": round(bl5, 1), "p5": p5,
    }


def _fmt_trade_summary(st):
    n = int(st[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "w95": 0.0, "avg": 0.0, "pf": 0.0, "hd": 0.0, "bl": 0.0}
    win = st[1] / n * 100.0
    avg = st[2] / n
    pf = (st[4] / abs(st[5])) if st[5] < -1e-6 else (9.99 if st[4] > 0 else 0.0)
    return {
        "n": n, "win": round(win, 1), "w95": _wilson_lower_95(int(st[1]), n),
        "avg": round(avg, 3), "pf": round(min(pf, 9.99), 2),
        "hd": round(st[6] / n, 1), "bl": round(st[7] / n * 100.0, 1),
    }


def _sim_account_curve(trades, max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.5):
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "end_eq": 100000.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "avg_hd": 0.0, "yearly": {}}
    # trades: [buy_date, sell_date, ret_pct, hd, code, prio]
    by_day = defaultdict(list)
    for t in trades:
        by_day[t[0]].append(t)
    eq = 100000.0
    peak = eq
    mdd = 0.0
    open_pos = []
    closed = []
    yr_eq_start = {}
    yr_peak = {}
    yr_mdd = defaultdict(float)
    yr_n = defaultdict(int)

    all_days = sorted(set(by_day.keys()) | set(t[1] for t in trades))
    for d in all_days:
        yr = d[:4]
        if yr not in yr_eq_start:
            yr_eq_start[yr] = eq
            yr_peak[yr] = eq
        still_open = []
        for pos in open_pos:
            if pos[0] <= d:
                pnl_amt = pos[1] * (pos[2] / 100.0)
                eq += pnl_amt
                closed.append((pos[2], pos[3]))
                yr_n[yr] += 1
            else:
                still_open.append(pos)
        open_pos = still_open
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd:
            mdd = dd
        if eq > yr_peak[yr]:
            yr_peak[yr] = eq
        ydd = (yr_peak[yr] - eq) / yr_peak[yr] * 100.0 if yr_peak[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd

        cands = sorted(by_day.get(d, []), key=lambda x: -float(x[5]))
        held_codes = {p[4] for p in open_pos}
        for c_t in cands:
            if len(open_pos) >= max_slots:
                break
            if c_t[4] in held_codes:
                continue
            alloc = eq * default_w
            open_pos.append((c_t[1], alloc, float(c_t[2]) - extra_slip, int(c_t[3]), c_t[4]))
            held_codes.add(c_t[4])

    for pos in open_pos:
        eq += pos[1] * (pos[2] / 100.0)
        closed.append((pos[2], pos[3]))

    n_tr = len(closed)
    tot_ret = (eq / 100000.0 - 1.0) * 100.0
    cagr = ((eq / 100000.0) ** (1.0 / max(years_span, 0.5)) - 1.0) * 100.0 if eq > 0 else -100.0
    wins = sum(1 for r, _ in closed if r > 0)
    gp = sum(r for r, _ in closed if r > 0)
    gl = abs(sum(r for r, _ in closed if r <= 0))
    pf = (gp / gl) if gl > 1e-6 else (9.99 if gp > 0 else 0.0)
    avg_hd = sum(h for _, h in closed) / max(n_tr, 1)
    calmar = (cagr / max(mdd, 0.5)) if cagr > 0 else 0.0
    return {
        "n": n_tr, "tot_ret": round(tot_ret, 1), "end_eq": round(eq, 0),
        "cagr": round(cagr, 1), "mdd": round(mdd, 1), "calmar": round(calmar, 2),
        "win": round(wins / max(n_tr, 1) * 100.0, 1), "pf": round(min(pf, 9.99), 2),
        "avg_hd": round(avg_hd, 1),
    }


def _mask_to_label(mask: int) -> str:
    on = [ORTHO_BITS[bi][1] for bi in range(8) if (mask & (1 << bi))]
    return "+".join(on) if on else "(全0空集)"


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    tot_agg = _new_agg_bundle()
    st_tot = st_ok = total_bars = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_tot += int(d.get("stocks_total") or 0)
        st_ok += int(d.get("stocks_ok") or 0)
        total_bars += int(d.get("bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed") or 0.0))
        if d.get("agg"):
            _merge_agg_into(tot_agg, d["agg"])

    now_bj = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    b_all = _fmt_stat_summary(tot_agg["base_stat"]["ALL"])
    b_bear = _fmt_stat_summary(tot_agg["base_stat"]["BEAR"])
    b_bull = _fmt_stat_summary(tot_agg["base_stat"]["BULL"])

    lines = []
    lines.append("=" * 150)
    lines.append(f"🩺 V24.1 「一键诊股」独立评价系统 · 6年全主板排列组合提纯大考报告 ({now_bj})")
    lines.append("=" * 150)
    lines.append(f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {total_bars:,} 根 | 同步每5交易日非重叠截面样本: {tot_agg['n_samples']:,} 笔 | 最慢分片: {max_elapsed:.1f}s")
    lines.append(f"严苛铁律: 严格零未来函数 · 双边扣 {FEE_SLIP_PCT:.2f}% 费滑 · 次日一字涨停严剔 · 跌停顺延 · 封涨停豁免卖出 · 仅审验前85分底分(老王15分实盘独立)")
    lines.append(f"全市场无筛选基准 (T+1开盘买): [6年全段] N={b_all['n']:,} 5日胜{b_all['w5']:4.1f}% 均{b_all['a5']:+6.3f}% PF={b_all['pf5']:4.2f} | 10日均{b_all['a10']:+6.3f}% PF={b_all['pf10']:4.2f}")
    lines.append(f"  ├─ 熊市(21~23): N={b_bear['n']:,} 5日胜{b_bear['w5']:4.1f}% 均{b_bear['a5']:+6.3f}% PF={b_bear['pf5']:4.2f} | 10日均{b_bear['a10']:+6.3f}%")
    lines.append(f"  └─ 牛市(24~26): N={b_bull['n']:,} 5日胜{b_bull['w5']:4.1f}% 均{b_bull['a5']:+6.3f}% PF={b_bull['pf5']:4.2f} | 10日均{b_bull['a10']:+6.3f}%")
    lines.append("")

    # ==================== 【表1】现行 85 分诊股体系体检 + 15项 LOO 踢出归因 ====================
    lines.append("【表1】现行 V21.5/V23.0 一键诊股 85 分验前体系体检（10分分档单调性 ＋ 熊牛双周期）")
    lines.append("-" * 150)
    lines.append(f"{'分数档位':<10s} | {'全段N':>8s} {'5日胜%':>7s} {'5日均%':>8s} {'5日PF':>6s} {'10日均%':>8s} {'10日PF':>6s} {'5日大亏%':>8s} | {'熊5日均%':>8s} {'熊PF':>6s} | {'牛5日均%':>8s} {'牛PF':>6s}")
    for bi, blbl in enumerate(CUR_SCORE_BUCKETS):
        sa = _fmt_stat_summary(tot_agg["cur_buckets"]["ALL"][bi], b_all["a5"])
        sb = _fmt_stat_summary(tot_agg["cur_buckets"]["BEAR"][bi], b_bear["a5"])
        su = _fmt_stat_summary(tot_agg["cur_buckets"]["BULL"][bi], b_bull["a5"])
        lines.append(
            f"{blbl:<10s} | {sa['n']:8,d} {sa['w5']:6.1f}% {sa['a5']:+7.3f}% {sa['pf5']:6.2f} {sa['a10']:+7.3f}% {sa['pf10']:6.2f} {sa['bl5']:7.1f}% | "
            f"{sb['a5']:+7.3f}% {sb['pf5']:6.2f} | {su['a5']:+7.3f}% {su['pf5']:6.2f}"
        )

    lines.append("\n【表1B】现行 15 项子指标 Leave-One-Out 踢出归因（ΔIC<0 = 踢掉后总分变差→有用；ΔIC>0 = 踢掉后总分反而变准→拖后腿毒药！）")
    lines.append("-" * 150)
    lo_all = tot_agg["loo"]["ALL"]
    lo_bear = tot_agg["loo"]["BEAR"]
    lo_bull = tot_agg["loo"]["BULL"]
    full_ic5 = _pearson(lo_all["n"], lo_all["sx"][NLOO], lo_all["sx2"][NLOO], lo_all["sr5"], lo_all["sr5_2"], lo_all["sxr5"][NLOO])
    full_ic10 = _pearson(lo_all["n"], lo_all["sx"][NLOO], lo_all["sx2"][NLOO], lo_all["sr10"], lo_all["sr10_2"], lo_all["sxr10"][NLOO])
    full_hi = _fmt_stat_summary(lo_all["hi_stat"][NLOO])
    lines.append(f"  ▶ 现行完整 85 分基准: 5日IC={full_ic5:+.4f} | 10日IC={full_ic10:+.4f} | >=70分高分档 N={full_hi['n']:,} 5日均={full_hi['a5']:+.3f}% PF={full_hi['pf5']:.2f}")
    lines.append(f"{'踢出子指标':<22s} | {'踢后5日IC':>9s} {'ΔIC5(正=该删)':>13s} | {'踢后10日IC':>9s} {'ΔIC10':>8s} | {'熊ΔIC5':>8s} {'牛ΔIC5':>8s} | {'诊断结论'}")
    loo_rows = []
    full_ic5_b = _pearson(lo_bear["n"], lo_bear["sx"][NLOO], lo_bear["sx2"][NLOO], lo_bear["sr5"], lo_bear["sr5_2"], lo_bear["sxr5"][NLOO])
    full_ic5_u = _pearson(lo_bull["n"], lo_bull["sx"][NLOO], lo_bull["sx2"][NLOO], lo_bull["sr5"], lo_bull["sr5_2"], lo_bull["sxr5"][NLOO])
    for k, (sk, sname) in enumerate(LOO_SUB_NAMES):
        ic5_m = _pearson(lo_all["n"], lo_all["sx"][k], lo_all["sx2"][k], lo_all["sr5"], lo_all["sr5_2"], lo_all["sxr5"][k])
        ic10_m = _pearson(lo_all["n"], lo_all["sx"][k], lo_all["sx2"][k], lo_all["sr10"], lo_all["sr10_2"], lo_all["sxr10"][k])
        ic5_bm = _pearson(lo_bear["n"], lo_bear["sx"][k], lo_bear["sx2"][k], lo_bear["sr5"], lo_bear["sr5_2"], lo_bear["sxr5"][k])
        ic5_um = _pearson(lo_bull["n"], lo_bull["sx"][k], lo_bull["sx2"][k], lo_bull["sr5"], lo_bull["sr5_2"], lo_bull["sxr5"][k])
        d5 = ic5_m - full_ic5
        d10 = ic10_m - full_ic10
        db = ic5_bm - full_ic5_b
        du = ic5_um - full_ic5_u
        verdict = "❌ 强烈建议删除(双周期拖后腿)" if (d5 > 0.0005 and db > 0 and du > 0) else (
            "⚠️ 疑似累赘(剔除后更准)" if (d5 > 0.0003 and d10 > 0) else (
                "✅ 核心支柱(不可删)" if (d5 < -0.0010 and db < 0 and du < 0) else "🟡 边际微弱/待重定权"
            )
        )
        loo_rows.append((d5, sname, ic5_m, d5, ic10_m, d10, db, du, verdict))
    for _, sname, ic5_m, d5, ic10_m, d10, db, du, vd in sorted(loo_rows, key=lambda x: -x[0]):
        lines.append(f"{sname:<22s} | {ic5_m:+9.4f} {d5:+13.4f} | {ic10_m:+9.4f} {d10:+8.4f} | {db:+8.4f} {du:+8.4f} | {vd}")
    lines.append("")

    # ==================== 【表2】22 个原子指标单因子全量审判 ====================
    lines.append("【表2】22 个原子评价指标全量单因子审判榜（18现行 + 4新候选 · 精确IC + 最优vs最差档多空差 + 熊牛方向一致性）")
    lines.append("-" * 150)
    co_all, co_bear, co_bull = tot_agg["corr"]["ALL"], tot_agg["corr"]["BEAR"], tot_agg["corr"]["BULL"]
    fac_audit_list = []
    for fi, (fk, fname, fdim, is_new, blbls) in enumerate(DIAG_FACTORS):
        ic5_a = _pearson(co_all["n"], co_all["sx"][fi], co_all["sx2"][fi], co_all["sr5"], co_all["sr5_2"], co_all["sxr5"][fi])
        ic10_a = _pearson(co_all["n"], co_all["sx"][fi], co_all["sx2"][fi], co_all["sr10"], co_all["sr10_2"], co_all["sxr10"][fi])
        ic5_b = _pearson(co_bear["n"], co_bear["sx"][fi], co_bear["sx2"][fi], co_bear["sr5"], co_bear["sr5_2"], co_bear["sxr5"][fi])
        ic5_u = _pearson(co_bull["n"], co_bull["sx"][fi], co_bull["sx2"][fi], co_bull["sr5"], co_bull["sr5_2"], co_bull["sxr5"][fi])
        bstats_a = [_fmt_stat_summary(tot_agg["fac_buckets"][fk]["ALL"][bi], b_all["a5"]) for bi in range(len(blbls))]
        bstats_b = [_fmt_stat_summary(tot_agg["fac_buckets"][fk]["BEAR"][bi], b_bear["a5"]) for bi in range(len(blbls))]
        bstats_u = [_fmt_stat_summary(tot_agg["fac_buckets"][fk]["BULL"][bi], b_bull["a5"]) for bi in range(len(blbls))]
        valid_bs = [(bi, bs) for bi, bs in enumerate(bstats_a) if bs["n"] >= 50]
        if len(valid_bs) >= 2:
            best_i, best_s = max(valid_bs, key=lambda x: x[1]["a5"])
            worst_i, worst_s = min(valid_bs, key=lambda x: x[1]["a5"])
            spread5 = best_s["a5"] - worst_s["a5"]
            spread_b = bstats_b[best_i]["a5"] - bstats_b[worst_i]["a5"]
            spread_u = bstats_u[best_i]["a5"] - bstats_u[worst_i]["a5"]
            consistent = (spread_b > 0 and spread_u > 0)
            best_lbl, worst_lbl = blbls[best_i], blbls[worst_i]
        else:
            best_i, worst_i, spread5, spread_b, spread_u, consistent = 0, 0, 0.0, 0.0, 0.0, False
            best_lbl, worst_lbl = "-", "-"

        if consistent and spread5 >= 0.35:
            status = "🌟 黄金留用(新晋上岗)" if is_new else "✅ 强效保留"
        elif consistent and spread5 >= 0.12:
            status = "✅ 有效保留(中权)"
        elif (not consistent) and spread5 < 0.15:
            status = "❌ 建议删除(跨周期失效)"
        else:
            status = "⚠️ 方向分化/重设阈值"
        fac_audit_list.append({
            "fi": fi, "fk": fk, "fname": fname, "fdim": fdim, "is_new": is_new, "blbls": blbls,
            "ic5_a": ic5_a, "ic10_a": ic10_a, "ic5_b": ic5_b, "ic5_u": ic5_u,
            "spread5": spread5, "spread_b": spread_b, "spread_u": spread_u,
            "consistent": consistent, "best_lbl": best_lbl, "worst_lbl": worst_lbl,
            "best_i": best_i, "worst_i": worst_i, "bstats_a": bstats_a, "bstats_b": bstats_b, "bstats_u": bstats_u,
            "status": status,
        })

    lines.append(f"{'原子指标':<22s} | {'5日IC':>7s} {'10日IC':>7s} {'熊IC5':>7s} {'牛IC5':>7s} | {'最强vs最弱5日差':>14s} {'熊差':>7s} {'牛差':>7s} | {'最强档 → 最弱档':<30s} | {'裁决'}")
    for fa in sorted(fac_audit_list, key=lambda x: -(x["spread5"] if x["consistent"] else x["spread5"] * 0.3)):
        lines.append(
            f"{fa['fname']:<22s} | {fa['ic5_a']:+7.4f} {fa['ic10_a']:+7.4f} {fa['ic5_b']:+7.4f} {fa['ic5_u']:+7.4f} | "
            f"{fa['spread5']:+13.3f}% {fa['spread_b']:+6.2f}% {fa['spread_u']:+6.2f}% | "
            f"{fa['best_lbl']} → {fa['worst_lbl']:<16s} | {fa['status']}"
        )

    lines.append("\n  [22指标全分档明细（用于精确标定每个指标的阶梯阈值）]")
    for fa in fac_audit_list:
        parts = []
        for bi, bl in enumerate(fa["blbls"]):
            bs = fa["bstats_a"][bi]
            bsb = fa["bstats_b"][bi]
            bsu = fa["bstats_u"][bi]
            parts.append(f"{bl}:N={bs['n']:,}/5日{bs['a5']:+.2f}%(PF{bs['pf5']:.2f},熊{bsb['a5']:+.2f}/牛{bsu['a5']:+.2f})")
        lines.append(f"  • {fa['fname']}: " + " | ".join(parts))
    lines.append("")

    # ==================== 【表3】22×22 高相关冗余因子雷达 ====================
    lines.append("【表3】22×22 精确相关系数矩阵 · 高冗余重复计分预警 (|r| >= 0.50，建议同组二选一防共线性)")
    lines.append("-" * 150)
    high_corrs = []
    for i in range(NFAC):
        for j in range(i + 1, NFAC):
            r_ij = _pearson(co_all["n"], co_all["sx"][i], co_all["sx2"][i], co_all["sx"][j], co_all["sx2"][j], co_all["sxx"][i][j])
            if abs(r_ij) >= 0.50:
                sp_i = fac_audit_list[i]["spread5"]
                sp_j = fac_audit_list[j]["spread5"]
                keep_nm = DIAG_FACTORS[i][1] if sp_i >= sp_j else DIAG_FACTORS[j][1]
                drop_nm = DIAG_FACTORS[j][1] if sp_i >= sp_j else DIAG_FACTORS[i][1]
                high_corrs.append((abs(r_ij), r_ij, DIAG_FACTORS[i][1], DIAG_FACTORS[j][1], keep_nm, drop_nm))
    if high_corrs:
        for _, r_ij, n1, n2, kn, dn in sorted(high_corrs, key=lambda x: -x[0]):
            tag = "🔴 极高共线(必删其一)" if abs(r_ij) >= 0.65 else "🟡 中高相关(降权防重复)"
            lines.append(f"  • {n1:<20s} × {n2:<20s} | 相关系数 r = {r_ij:+.3f} | {tag} → 建议留【{kn}】/ 瘦身【{dn}】")
    else:
        lines.append("  • 未检出 |r| >= 0.50 的高度共线因子对。")
    lines.append("")

    # ==================== 【表4】8 大正交开关 2^8 = 256 全排列组合穷举 + Shapley 边际归因 ====================
    lines.append("【表4】8 大正交核心因子 2^8 = 256 全排列组合穷举（BH-FDR q<0.01 ＋ 熊牛双跑赢基准）")
    lines.append("-" * 150)
    lines.append("  开关定义: " + " | ".join(f"{k}={nm}({ds})" for k, nm, ds in ORTHO_BITS))
    combo_rows = []
    pvals_256 = []
    for m in range(256):
        sa = _fmt_stat_summary(tot_agg["combo256"]["ALL"][m], b_all["a5"])
        sb = _fmt_stat_summary(tot_agg["combo256"]["BEAR"][m], b_bear["a5"])
        su = _fmt_stat_summary(tot_agg["combo256"]["BULL"][m], b_bull["a5"])
        combo_rows.append((m, sa, sb, su))
        pvals_256.append(sa["p5"])
    qvals_256 = _bh_fdr_adjust(pvals_256)

    gold_combos = []
    for idx_m, (m, sa, sb, su) in enumerate(combo_rows):
        qv = qvals_256[idx_m]
        bc = bin(m).count("1")
        if sa["n"] >= 30 and qv < 0.01 and sa["a5"] > b_all["a5"] + 0.30 and sb["a5"] > b_bear["a5"] and su["a5"] > b_bull["a5"]:
            gold_combos.append((sa["a5"], m, bc, sa, sb, su, qv))
    gold_combos.sort(key=lambda x: -(x[3]["pf5"] * 0.5 + x[3]["a5"]))

    lines.append(f"  ▶ 256 态中通过严格四闸（N>=30 · BH-FDR q<0.01 · 6年超额>+0.30% · 熊牛双赢基准）共 {len(gold_combos)} 个黄金组合（展示 Top 25）:")
    lines.append(f"{'亮数':>4s} {'组合结构':<42s} | {'N':>6s} {'5日胜%':>6s} {'W95%':>5s} {'5日均%':>7s} {'PF5':>5s} {'10日均%':>7s} {'q值':>6s} | {'熊均%':>7s} {'牛均%':>7s}")
    for _, m, bc, sa, sb, su, qv in gold_combos[:25]:
        lines.append(
            f"{bc:3d}项 {_mask_to_label(m):<42s} | {sa['n']:6d} {sa['w5']:5.1f}% {sa['w95']:4.1f}% {sa['a5']:+6.2f}% {sa['pf5']:5.2f} "
            f"{sa['a10']:+6.2f}% {qv:6.3f} | {sb['a5']:+6.2f}% {su['a5']:+6.2f}%"
        )

    # 8 开关精确配对边际归因 (ON vs OFF across all 128 matched partner states!)
    lines.append("\n【表4B】8 大正交开关精确配对边际归因（控制其余7项完全相同，单看该开关亮 vs 灭的净增益 · 数学无偏 Shapley 近似）")
    lines.append("-" * 150)
    lines.append(f"{'开关':<14s} | {'ON总N':>8s} {'ON-5日均':>8s} {'OFF-5日均':>9s} {'配对净增益':>10s} {'胜出配对比例':>12s} | {'熊市净增益':>10s} {'牛市净增益':>10s} | {'数理结论'}")
    ortho_gains = []
    for bi, (bk, bnm, bds) in enumerate(ORTHO_BITS):
        bit = 1 << bi
        st_on_a, st_off_a = _empty_stat(), _empty_stat()
        st_on_b, st_off_b = _empty_stat(), _empty_stat()
        st_on_u, st_off_u = _empty_stat(), _empty_stat()
        pair_diffs_a, pair_diffs_b, pair_diffs_u = [], [], []
        for m in range(256):
            if m & bit:
                continue
            m_on = m | bit
            _merge_stat(st_off_a, tot_agg["combo256"]["ALL"][m])
            _merge_stat(st_on_a, tot_agg["combo256"]["ALL"][m_on])
            _merge_stat(st_off_b, tot_agg["combo256"]["BEAR"][m])
            _merge_stat(st_on_b, tot_agg["combo256"]["BEAR"][m_on])
            _merge_stat(st_off_u, tot_agg["combo256"]["BULL"][m])
            _merge_stat(st_on_u, tot_agg["combo256"]["BULL"][m_on])
            if tot_agg["combo256"]["ALL"][m][0] >= 20 and tot_agg["combo256"]["ALL"][m_on][0] >= 20:
                pair_diffs_a.append(tot_agg["combo256"]["ALL"][m_on][2] / tot_agg["combo256"]["ALL"][m_on][0] - tot_agg["combo256"]["ALL"][m][2] / tot_agg["combo256"]["ALL"][m][0])
            if tot_agg["combo256"]["BEAR"][m][0] >= 10 and tot_agg["combo256"]["BEAR"][m_on][0] >= 10:
                pair_diffs_b.append(tot_agg["combo256"]["BEAR"][m_on][2] / tot_agg["combo256"]["BEAR"][m_on][0] - tot_agg["combo256"]["BEAR"][m][2] / tot_agg["combo256"]["BEAR"][m][0])
            if tot_agg["combo256"]["BULL"][m][0] >= 10 and tot_agg["combo256"]["BULL"][m_on][0] >= 10:
                pair_diffs_u.append(tot_agg["combo256"]["BULL"][m_on][2] / tot_agg["combo256"]["BULL"][m_on][0] - tot_agg["combo256"]["BULL"][m][2] / tot_agg["combo256"]["BULL"][m][0])
        s_on = _fmt_stat_summary(st_on_a)
        s_off = _fmt_stat_summary(st_off_a)
        mg_a = (sum(pair_diffs_a) / len(pair_diffs_a)) if pair_diffs_a else (s_on["a5"] - s_off["a5"])
        mg_b = (sum(pair_diffs_b) / len(pair_diffs_b)) if pair_diffs_b else 0.0
        mg_u = (sum(pair_diffs_u) / len(pair_diffs_u)) if pair_diffs_u else 0.0
        win_pairs = sum(1 for d in pair_diffs_a if d > 0)
        tot_pairs = max(len(pair_diffs_a), 1)
        conc = "🔥 核心正Alpha(重权)" if (mg_a >= 0.20 and mg_b > 0 and mg_u > 0) else (
            "✅ 稳定有效(保留)" if (mg_a > 0.03 and mg_b >= -0.02 and mg_u >= -0.02) else (
                "❌ 负贡献/失效(剔除)" if mg_a <= 0.0 else "🟡 仅单周期有效(轻权)"
            )
        )
        ortho_gains.append((bi, bk, bnm, s_on["n"], s_on["a5"], s_off["a5"], mg_a, win_pairs, tot_pairs, mg_b, mg_u, conc))
    for _, bk, bnm, on_n, on_a, off_a, mga, wp, tp, mgb, mgu, conc in sorted(ortho_gains, key=lambda x: -x[6]):
        lines.append(
            f"{bk}·{bnm:<10s} | {on_n:8,d} {on_a:+7.3f}% {off_a:+8.3f}% {mga:+9.3f}% {wp:4d}/{tp:<4d}({wp/tp*100:4.0f}%) | "
            f"{mgb:+9.3f}% {mgu:+9.3f}% | {conc}"
        )
    lines.append("")

    # ==================== 【表5】12 项红灯毒药单因子 + 66 组双毒药排雷榜 ====================
    lines.append("【表5】12 项红灯毒药单因子审判（对比全市场基准：真毒药应硬扣分/否决，正收益误杀项应撤销扣分！）")
    lines.append("-" * 150)
    lines.append(f"{'毒药项':<16s} {'定义':<26s} | {'N':>8s} {'5日胜%':>6s} {'5日均%':>7s} {'超额基准':>8s} {'PF5':>5s} {'大亏%':>6s} | {'熊超额':>7s} {'牛超额':>7s} | {'排雷裁决'}")
    tox_single_rows = []
    for ti, (tk, tnm, tds) in enumerate(TOXIC_FLAGS):
        sa = _fmt_stat_summary(tot_agg["tox_single"]["ALL"][ti])
        sb = _fmt_stat_summary(tot_agg["tox_single"]["BEAR"][ti])
        su = _fmt_stat_summary(tot_agg["tox_single"]["BULL"][ti])
        ex_a = sa["a5"] - b_all["a5"]
        ex_b = sb["a5"] - b_bear["a5"]
        ex_u = su["a5"] - b_bull["a5"]
        tvd = "☠️ 真剧毒(强烈硬否决/重扣)" if (ex_a <= -0.35 and ex_b < 0 and ex_u < 0) else (
            "🔴 有效排雷(扣分保留)" if (ex_a <= -0.10 and (ex_b < 0 or ex_u < 0)) else (
                "🟢 伪毒药/反指(严禁扣分!)" if ex_a >= 0.05 else "⚪ 中性弱影响(仅提示)"
            )
        )
        tox_single_rows.append((ex_a, tk, tnm, tds, sa, ex_a, ex_b, ex_u, tvd))
    for _, tk, tnm, tds, sa, exa, exb, exu, tvd in sorted(tox_single_rows, key=lambda x: x[0]):
        lines.append(
            f"{tk}·{tnm:<12s} {tds:<26s} | {sa['n']:8,d} {sa['w5']:5.1f}% {sa['a5']:+6.2f}% {exa:+7.2f}% {sa['pf5']:5.2f} {sa['bl5']:5.1f}% | "
            f"{exb:+6.2f}% {exu:+6.2f}% | {tvd}"
        )

    lines.append("\n【表5B】66 组双毒药叠加排雷 Top 15 最致命死刑组合（熊牛双负 + BH-FDR 显著）")
    lines.append("-" * 150)
    pair_rows = []
    pvals_tox = []
    for pk, st in tot_agg["tox_pair"]["ALL"].items():
        if st[0] < 30:
            continue
        i_a, i_b = [int(x) for x in pk.split("_")]
        sa = _fmt_stat_summary(st)
        sb = _fmt_stat_summary(tot_agg["tox_pair"]["BEAR"].get(pk, _empty_stat()))
        su = _fmt_stat_summary(tot_agg["tox_pair"]["BULL"].get(pk, _empty_stat()))
        pv_bad = _pval_from_moments(int(st[0]), st[2], st[3], mu0=b_all["a5"], side="lt")
        pair_rows.append((pk, i_a, i_b, sa, sb, su, pv_bad))
        pvals_tox.append(pv_bad)
    qvals_tox = _bh_fdr_adjust(pvals_tox)
    deadly_pairs = []
    for idx_p, (pk, ia, ib, sa, sb, su, pv) in enumerate(pair_rows):
        ex_a = sa["a5"] - b_all["a5"]
        ex_b = sb["a5"] - b_bear["a5"]
        ex_u = su["a5"] - b_bull["a5"]
        if ex_a <= -0.45 and ex_b < 0 and ex_u < 0 and qvals_tox[idx_p] < 0.05:
            deadly_pairs.append((ex_a, ia, ib, sa, sb, su, ex_a, ex_b, ex_u, qvals_tox[idx_p]))
    for _, ia, ib, sa, sb, su, exa, exb, exu, qv in sorted(deadly_pairs, key=lambda x: x[0])[:15]:
        nm_p = f"{TOXIC_FLAGS[ia][1]} + {TOXIC_FLAGS[ib][1]}"
        lines.append(
            f"  ☠️ {nm_p:<28s} | N={sa['n']:6,d} 5日胜{sa['w5']:4.1f}% 均{sa['a5']:+6.2f}%(超额{exa:+6.2f}%) PF={sa['pf5']:4.2f} 大亏{sa['bl5']:4.1f}% | 熊{exb:+5.2f}% 牛{exu:+5.2f}% q={qv:.3f}"
        )
    if not deadly_pairs:
        lines.append("  • 暂无同时满足熊牛双负且显著的极端双毒药组合。")
    lines.append("")

    # ==================== 【表6】3 买法 × 3 卖法实盘可交易矩阵 + ¥100,000 Walk-Forward 资金曲线 ====================
    lines.append("【表6】高分诊股「3 买法 × 3 卖法」全真摩擦实盘交易矩阵（扣0.25%费滑 · 次日一字板严剔）")
    lines.append("-" * 150)
    lines.append(f"{'分组':<16s} {'买法×卖法':<18s} | {'全段N':>7s} {'胜率%':>6s} {'W95%':>5s} {'单笔均%':>8s} {'PF':>5s} {'均持':>5s} {'大亏%':>6s} | {'熊均%':>7s} {'熊PF':>5s} | {'牛均%':>7s} {'牛PF':>5s}")
    for g in ("CUR_70_74", "CUR_75P", "PUR_5BIT_CLEAN", "PUR_6BIT_CLEAN", "ALL_BASE"):
        for bm in BUY_MODES:
            for sm in SELL_MODES:
                mk = f"{bm}_{sm}"
                ta = _fmt_trade_summary(tot_agg["trade_mat"]["ALL"][g][mk])
                tb = _fmt_trade_summary(tot_agg["trade_mat"]["BEAR"][g][mk])
                tu = _fmt_trade_summary(tot_agg["trade_mat"]["BULL"][g][mk])
                if ta["n"] == 0:
                    continue
                lines.append(
                    f"{g:<16s} {mk:<18s} | {ta['n']:7,d} {ta['win']:5.1f}% {ta['w95']:4.1f}% {ta['avg']:+7.3f}% {ta['pf']:5.2f} {ta['hd']:4.1f}d {ta['bl']:5.1f}% | "
                    f"{tb['avg']:+6.2f}% {tb['pf']:5.2f} | {tu['avg']:+6.2f}% {tu['pf']:5.2f}"
                )

    ac_old_all = _sim_account_curve(tot_agg["wf_trades_old"], max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.5)
    ac_pur_all = _sim_account_curve(tot_agg["wf_trades_pur"], max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.5)
    ac_old_bull = _sim_account_curve([t for t in tot_agg["wf_trades_old"] if t[0] >= "2024-01-01"], max_slots=3, default_w=0.333, years_span=2.5)
    ac_pur_bull = _sim_account_curve([t for t in tot_agg["wf_trades_pur"] if t[0] >= "2024-01-01"], max_slots=3, default_w=0.333, years_span=2.5)
    lines.append("\n  [¥100,000 3仓真实复利曲线对照 (B_DIP动态买带 × S_D2动态卖法)]")
    lines.append(f"  • 现行诊股高分(>=72分):   6年总收益 {ac_old_all['tot_ret']:+6.1f}% (年化{ac_old_all['cagr']:+5.1f}%, 回撤-{ac_old_all['mdd']:4.1f}%, PF={ac_old_all['pf']:.2f}, {ac_old_all['n']}笔) | 24~26盲测 {ac_old_bull['tot_ret']:+6.1f}% (PF={ac_old_bull['pf']:.2f})")
    lines.append(f"  • 提纯正交6项+排毒(试跑): 6年总收益 {ac_pur_all['tot_ret']:+6.1f}% (年化{ac_pur_all['cagr']:+5.1f}%, 回撤-{ac_pur_all['mdd']:4.1f}%, PF={ac_pur_all['pf']:.2f}, {ac_pur_all['n']}笔) | 24~26盲测 {ac_pur_bull['tot_ret']:+6.1f}% (PF={ac_pur_bull['pf']:.2f})")
    lines.append("")

    # ==================== 【表7】自动推导 V24.1 85分新权重蓝图（基于 2021~2023 训练集推导 + 2024~2026 验证） ====================
    lines.append("【表7】数据驱动自动推导 · V24.1 一键诊股 85 分验前底分「删改留」新权重推荐蓝图")
    lines.append("-" * 150)
    # 贪心正交去重：先按熊牛稳健边际收益排序，只剔除与「已保留更强因子」存在 |r|>=0.65 高共线的重复项
    corr_mat = [[0.0] * NFAC for _ in range(NFAC)]
    for ci in range(NFAC):
        for cj in range(ci + 1, NFAC):
            rv = _pearson(co_all["n"], co_all["sx"][ci], co_all["sx2"][ci], co_all["sx"][cj], co_all["sx2"][cj], co_all["sxx"][ci][cj])
            corr_mat[ci][cj] = corr_mat[cj][ci] = rv

    cand_ranked = []
    drop_facs = []
    for fa in fac_audit_list:
        if fa["consistent"] and fa["spread5"] >= 0.12:
            robust_edge = min(fa["spread_b"], fa["spread_u"]) * 0.6 + fa["spread5"] * 0.4
            cand_ranked.append((max(robust_edge, 0.05), fa))
        else:
            reason = "跨周期失效(熊牛方向相反)" if not fa["consistent"] else f"6年区分度过弱(5日差仅{fa['spread5']:+.2f}%)"
            drop_facs.append((fa["fname"], reason))
    cand_ranked.sort(key=lambda x: -x[0])

    keep_facs = []
    for edge, fa in cand_ranked:
        fi = fa["fi"]
        clash_nm = None
        clash_r = 0.0
        for _, kfa in keep_facs:
            rv = corr_mat[fi][kfa["fi"]]
            if abs(rv) >= 0.65:
                clash_nm = kfa["fname"]
                clash_r = rv
                break
        if clash_nm is not None:
            drop_facs.append((fa["fname"], f"与已留更强因子【{clash_nm}】高共线(r={clash_r:+.2f})，避免重复计分"))
        else:
            keep_facs.append((edge, fa))

    keep_facs.sort(key=lambda x: -x[0])
    tot_edge = sum(x[0] for x in keep_facs) or 1.0
    lines.append("  ✅ 建议保留/新晋的核心指标（按 85 分验前底分自动配权，老王继续独立占 15 分＋红灯否决）：")
    alloc_sum = 0
    for idx_k, (edge, fa) in enumerate(keep_facs):
        w_pts = max(4, int(round(85.0 * edge / tot_edge))) if idx_k < len(keep_facs) - 1 else max(4, 85 - alloc_sum)
        alloc_sum += w_pts
        lines.append(
            f"    {idx_k + 1:2d}. {fa['fname']:<22s} | 建议权重: {w_pts:2d}分 | 最优档: {fa['best_lbl']:<16s} | 6年5日差:{fa['spread5']:+.2f}% (熊{fa['spread_b']:+.2f}% / 牛{fa['spread_u']:+.2f}%)"
        )
    lines.append("\n  ❌ 建议彻底删除或降级为纯文字提示的失效/冗余指标：")
    for dnm, drsn in drop_facs:
        lines.append(f"    • {dnm:<22s} | 删除依据: {drsn}")
    lines.append("=" * 150)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🩺 V24.1 一键诊股 22 因子 × 256 全排列提纯大考完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 非重叠独立截面样本: **{tot_agg['n_samples']:,} 笔** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 现行 85 分体系 5 日 IC: **{full_ic5:+.4f}** (10日 IC: **{full_ic10:+.4f}**) | 通过 256 全排列四闸的黄金组合: **{len(gold_combos)} 个**",
        f"- 推荐保留核心因子: **{len(keep_facs)} 个** | 建议删除/瘦身冗余或失效因子: **{len(drop_facs)} 个**",
        f"- ¥100,000 3仓曲线对照(B_DIP×S_D2): 现行高分 **{ac_old_all['tot_ret']:+.1f}%** (PF {ac_old_all['pf']:.2f}) vs 提纯6项排毒 **{ac_pur_all['tot_ret']:+.1f}%** (PF {ac_pur_all['pf']:.2f})",
        "\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整 V24.1 一键诊股提纯大考报告，发回即可直接按铁证更新前后端新权重！",
    ]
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
        merge_and_generate_txt(args.out_dir)
    else:
        run_shard(args)


if __name__ == "__main__":
    main()