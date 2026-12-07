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
# V24.4 「🩺 一键诊股 / 第三套超短选股引擎 · 零水分真打假 × T+1~T+5 逐日解体 × 极限降回撤大考」
#   Part 1: 零水分真打假 X 光解剖（彻底剔除B_DIP事后最优价偏差！全用100%实盘可执行买法：T0尾盘/T1开盘/T1严格限价单未触即弃）
#           同步剥离「暴跌接飞刀型」vs「低位企稳蓄势型」vs「无今日财务纯量价因果对照」，看清真Alpha来源！
#   Part 2: 超短线 T+1 / T+2 / T+3 / T+4 / T+5 逐日收益、胜率、PF、边际单日增量与熊牛双周期全景表
#   Part 3: 超短线专属「4套真买法 × 6套超短卖法（T1/T2/T3/快枪+3.5%-3%/锁利破昨低/紧凑撑压5日）」全摩擦矩阵
#   Part 4: 每日全主板独立选股实战模拟（非5日抽样！每日实盘扫描全主板3050股）× 6大极限降回撤风控闸总决战：
#           [无闸 / 上证20日线 / 破60线降1仓 / 市场广度冰点熔断 / 上证20+广度双闸 / 账户回撤>6%自动半仓刹车]
#   Part 5: 严格 Walk-Forward（2021~2023熊市 vs 2024~2026牛市）+ 0.40%极限滑点压测，终审能否独立成「第三套超短选股系统」
# 零水分铁律: chip_lookback=全长 · 严格零未来函数 · 零事后限价补买 · 流动性>=3000万 · 双边扣0.25%费滑 · 涨跌停真实成交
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


# ==================== V24.4 「一键诊股 / 第三套超短选股」零水分打假 × T1~T5 × 极限降回撤引擎 ====================

# 4 套 100% 真实可执行零水分买法（严禁事后按开盘价补买！）
#   B_T0_CLOSE : T0 当日 14:55 尾盘收盘价 C[i] 直买（次日即可 T+1 卖出）
#   B_T1_OPEN  : T1 次日开盘价 O[i+1] 直买（仅拒高开 > +2.5%）
#   B_LIM_M1   : T1 挂 -1.0% 严格限价单（仅当 L[i+1] <= C[i]*0.99 才按 min(O[i+1], C[i]*0.99) 成交；未触及直接放弃！）
#   B_LIM_M2   : T1 挂 -2.0% 严格限价单（仅当 L[i+1] <= C[i]*0.98 才成交；未触及直接放弃！）
BUY_MODES = ["B_T0_CLOSE", "B_T1_OPEN", "B_LIM_M1", "B_LIM_M2"]

# 6 套超短线专属退出规则（双边扣 0.25% 费滑 · 跌停顺延 · 封涨停豁免）
#   U_T1      : 持1日尾盘清 + -3.5%硬止损
#   U_T2      : 持2日尾盘清 + -3.5%硬止损
#   U_T3      : 持3日尾盘清 + -3.5%硬止损
#   U_TP3_SL3 : 超短快枪（盘中触+3.5%止盈 / 破-3.0%硬砍 / 最长3日）
#   U_LOCK3   : 超短锁利（触+3.0%卖半抬保本，余半破前日最低价或第4日清 / -3.5%硬损）
#   U_SUP5    : 紧凑撑压5日（破max(真撑*0.98, -3.5%)硬砍 / 触第一强压止盈 / +3.5%抬保本 / 最长5日）
SELL_MODES = ["U_T1", "U_T2", "U_T3", "U_TP3_SL3", "U_LOCK3", "U_SUP5"]

# X光解剖分组（全在流动性>=3000万主板，含「飞刀反抽」vs「低位企稳」vs「无今日财务纯量价」对比）
XRAY_GROUPS = [
    ("LIQ_BASE",        "全流动主板基准(无筛选)"),
    ("M6_75_ALL",       "M6>=75 完整池(含飞刀)"),
    ("M6_80_ALL",       "M6>=80 极品池(含飞刀)"),
    ("M6_75_KNIFE",     "M6>=75 拆解·暴跌飞刀型(5日<=-6%或10日<=-10%)"),
    ("M6_75_STABLE",    "M6>=75 拆解·低位企稳型(5日-5~+6%且非连阴)"),
    ("M6_75_YANG",      "M6>=75 拆解·企稳收阳/长下影止跌型"),
    ("M6_80_KNIFE",     "M6>=80 拆解·暴跌飞刀型"),
    ("M6_80_STABLE",    "M6>=80 拆解·低位企稳型"),
    ("M6_80_YANG",      "M6>=80 拆解·企稳收阳止跌型"),
    ("M6_75_NOFIN",     "M6>=75 打假·剔除今日财务is_loss纯量价"),
    ("M6_80_NOFIN",     "M6>=80 打假·剔除今日财务is_loss纯量价"),
]
XRAY_KEYS = [x[0] for x in XRAY_GROUPS]

# 8 维可加统计: [0:n, 1:wins, 2:sum_r, 3:sum_r2, 4:pos_r, 5:neg_r, 6:sum_hd, 7:big_loss(<=-4%)]
TSTAT_LEN = 8


def _empty_ts():
    return [0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0]


def _add_ts(st, ret_v: float, hd_v: float = 1.0):
    st[0] += 1
    if ret_v > 0.0:
        st[1] += 1
        st[4] += ret_v
    else:
        st[5] += ret_v
    st[2] += ret_v
    st[3] += ret_v * ret_v
    st[6] += hd_v
    if ret_v <= -4.0:
        st[7] += 1


def _merge_ts(dst, src):
    for k in range(TSTAT_LEN):
        dst[k] += src[k]


def _fast_first_sup_res(H, L, C, ma10, ma20, ma60, cost60, i: int):
    ci = float(C[i])
    st60 = max(0, i - 60)
    st20 = max(0, i - 20)
    hi60 = float(np.max(H[st60:i])) if i > st60 else ci * 1.1
    hi20 = float(np.max(H[st20:i])) if i > st20 else ci * 1.05
    m60 = float(ma60[i]) if not np.isnan(ma60[i]) else ci
    m20 = float(ma20[i]) if not np.isnan(ma20[i]) else ci
    m10 = float(ma10[i]) if not np.isnan(ma10[i]) else ci
    pk = float(cost60[i]) if (not np.isnan(cost60[i]) and cost60[i] > 0) else ci

    res_cands = []
    if pk > ci * 1.015: res_cands.append(pk)
    if m60 > ci * 1.015: res_cands.append(m60)
    if hi20 > ci * 1.02: res_cands.append(hi20)
    if hi60 > ci * 1.025: res_cands.append(hi60)
    first_res = min(res_cands) if res_cands else ci * 1.12

    sup_cands = []
    if ci * 0.88 <= pk <= ci * 1.005: sup_cands.append(pk)
    if ci * 0.90 <= m10 <= ci * 1.005: sup_cands.append(m10)
    if ci * 0.88 <= m20 <= ci * 1.005: sup_cands.append(m20)
    stop_line = ci * 0.955
    first_sup = max(sup_cands) if sup_cands else stop_line

    up_space = max(0.0, (first_res - ci) / ci * 100.0)
    dn_risk = max((ci - stop_line) / ci * 100.0, 2.5)
    rr_space = round(up_space / max(dn_risk, 1.0), 2)
    return first_sup, first_res, rr_space


def _calc_m6_score(
    pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
    wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
    stall_flag, is_loss, has_risk, bad_red_now, ignore_fin: bool = False
) -> int:
    """V24.3 冠军 M6_ELITE 85分验前公式（ignore_fin=True 用于剔除今日财务后视偏差打假对照）"""
    is_hi_hot = (pos250 > 75.0 or gain60 > 50.0)
    is_far_pk = (dev_pk >= 16.0)
    is_win_dump = (win_v >= 88.0)
    is_vr_double = (2.0 <= vr5_v <= 3.2)
    has_double_toxic = (
        (is_far_pk and stall_flag == 1)
        or (is_hi_hot and stall_flag == 1)
        or (is_far_pk and is_vr_double)
        or (is_win_dump and (bad_red_now or is_far_pk or ((not wk_bull) and (not wk_flat) and m20_dev < -1.5)))
    )
    b0_m5 = (pos250 <= 55.0 and dev_pk <= 10.0 and gain60 <= 20.0)
    b1_m5 = (ov_v <= 16.0 and rr_space >= 1.4)

    d1 = (10 if gain60 <= -10.0 else (8 if gain60 <= 5.0 else (5 if gain60 <= 20.0 else (2 if gain60 <= 35.0 else 0))))
    d1 += (8 if pos250 <= 35.0 else (5 if pos250 <= 55.0 else (2 if pos250 <= 72.0 else 0)))
    d1 += (3 if dev_pk <= 0.0 else (2 if dev_pk <= 8.0 else (1 if dev_pk < 16.0 else 0)))

    d2 = (9 if ov_v <= 10.0 else (6 if ov_v <= 16.0 else (2 if ov_v < 25.0 else 0)))
    d2 += (7 if rr_space >= 2.0 else (4 if rr_space >= 1.4 else (2 if rr_space >= 0.9 else 0)))
    d2 += (6 if win_v <= 45.0 else (4 if win_v <= 65.0 else (1 if win_v < 85.0 else 0)))
    d2 += (6 if scr_v > 18.0 else (4 if scr_v > 14.0 else (2 if scr_v > 10.0 else 0)))

    if b0_m5 and b1_m5:
        syn = 12
        if pos250 <= 35.0 and ov_v <= 10.0 and rr_space >= 2.0 and win_v <= 65.0:
            syn += 4
        elif ov_v <= 10.0 and win_v <= 65.0:
            syn += 2
        if udv10 >= 1.10 and (not is_vr_double) and stall_flag == 0:
            syn += 4
        elif stall_flag == 0:
            syn += 1
        if lcnt <= 4 and (-5.0 <= rs_excess <= 6.0):
            syn += 4
        elif lcnt < 6:
            syn += 2
    elif b0_m5 or b1_m5:
        syn = 4 + (2 if (lcnt < 6 and stall_flag == 0) else 0)
    else:
        syn = 0

    fin_bad = has_risk if ignore_fin else (is_loss or has_risk)
    sh = (0 if stall_flag == 1 else 6) + (0 if fin_bad else 6)
    sc = max(5, min(85, d1 + d2 + syn + sh))
    if has_double_toxic:
        sc = min(sc, 40)
    elif is_far_pk or is_win_dump or stall_flag == 1:
        sc = min(sc, 50)
    if fin_bad:
        sc = min(sc, 35)
    return sc


def _sim_ultrashort_exits(O, H, L, C, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """一次性返回 6 套超短退出规则结果: dict[sm] -> (ret_pct, hd, sell_date)"""
    n = len(C)
    out = {}
    if buy_idx + 1 >= n or entry <= 0:
        return out

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    # 1) U_T1 / U_T2 / U_T3 (固定天数 + -3.5% 盘中硬止损 + 涨停豁免延1日)
    for sm, max_d in (("U_T1", 1), ("U_T2", 2), ("U_T3", 3)):
        stop_px = entry * 0.965
        done = False
        end_k = min(n - 1, buy_idx + max_d)
        for k in range(buy_idx + 1, end_k + 1):
            ok, lk = float(O[k]), float(L[k])
            if _is_one_word_dt(O, H, L, C, k):
                continue
            if ok <= stop_px:
                out[sm] = (_ret(ok), k - buy_idx, dates[k]); done = True; break
            if lk <= stop_px and not _is_zt_bar(H, C, k):
                if not _is_close_dt(C, L, k):
                    out[sm] = (_ret(stop_px), k - buy_idx, dates[k]); done = True; break
        if not done:
            # 若到期当日封死涨停，自动顺延到不封板日止盈（A股超短真实操作）
            ek = end_k
            while ek < n - 1 and _is_zt_bar(H, C, ek):
                ek += 1
            sp, sk = _resolve_sellable_close(O, H, L, C, ek)
            out[sm] = (_ret(sp), sk - buy_idx, dates[sk])

    # 2) U_TP3_SL3: 超短快枪（盘中触+3.5%止盈 / 破-3.0%硬砍 / 最长3日）
    stop_px = entry * 0.970
    tp_px = entry * 1.035
    done = False
    end_k = min(n - 1, buy_idx + 3)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk = float(O[k]), float(H[k]), float(L[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= stop_px:
            out["U_TP3_SL3"] = (_ret(ok), k - buy_idx, dates[k]); done = True; break
        if lk <= stop_px and not is_zt:
            if not _is_close_dt(C, L, k):
                out["U_TP3_SL3"] = (_ret(stop_px), k - buy_idx, dates[k]); done = True; break
        if hk >= tp_px and not is_zt:
            sp = ok if ok >= tp_px else tp_px
            out["U_TP3_SL3"] = (_ret(sp), k - buy_idx, dates[k]); done = True; break
    if not done:
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        out["U_TP3_SL3"] = (_ret(sp), sk - buy_idx, dates[sk])

    # 3) U_LOCK3: 超短锁利（盘中触+3.0%卖半抬保本+0.3%，余半破前日最低价或第4日清 / -3.5%硬损）
    cur_stop = entry * 0.965
    split_px = entry * 1.030
    sold_half = False
    r_locked = 0.0
    done = False
    end_k = min(n - 1, buy_idx + 4)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            rv = round(0.5 * r_locked + 0.5 * _ret(ok), 3) if sold_half else _ret(ok)
            out["U_LOCK3"] = (rv, k - buy_idx, dates[k]); done = True; break
        if lk <= cur_stop and not is_zt:
            if not _is_close_dt(C, L, k):
                rv = round(0.5 * r_locked + 0.5 * _ret(cur_stop), 3) if sold_half else _ret(cur_stop)
                out["U_LOCK3"] = (rv, k - buy_idx, dates[k]); done = True; break
        if (not sold_half) and hk >= split_px:
            sold_half = True
            r_locked = _ret(max(ok, split_px))
            cur_stop = max(cur_stop, entry * 1.003)
        if is_zt:
            continue
        if sold_half and k > buy_idx + 1 and ck < float(L[k - 1]) * 0.998:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            out["U_LOCK3"] = (round(0.5 * r_locked + 0.5 * _ret(sp), 3), sk - buy_idx, dates[sk]); done = True; break
        if bad_e1[k]:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            rv = round(0.5 * r_locked + 0.5 * _ret(sp), 3) if sold_half else _ret(sp)
            out["U_LOCK3"] = (rv, sk - buy_idx, dates[sk]); done = True; break
    if not done:
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        rv = round(0.5 * r_locked + 0.5 * _ret(sp), 3) if sold_half else _ret(sp)
        out["U_LOCK3"] = (rv, sk - buy_idx, dates[sk])

    # 4) U_SUP5: 紧凑撑压5日（破max(真撑*0.98, -3.5%)硬砍 / 触第一强压止盈 / +3.5%抬保本 / 最长5日）
    cur_stop = max(first_sup * 0.980, entry * 0.965)
    tp_px = max(first_res * 0.99, entry * 1.035)
    done = False
    end_k = min(n - 1, buy_idx + 5)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk = float(O[k]), float(H[k]), float(L[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            out["U_SUP5"] = (_ret(ok), k - buy_idx, dates[k]); done = True; break
        if lk <= cur_stop and not is_zt:
            if not _is_close_dt(C, L, k):
                out["U_SUP5"] = (_ret(cur_stop), k - buy_idx, dates[k]); done = True; break
        if hk >= tp_px and not is_zt:
            sp = ok if ok >= tp_px else tp_px
            out["U_SUP5"] = (_ret(sp), k - buy_idx, dates[k]); done = True; break
        if hk >= entry * 1.035:
            cur_stop = max(cur_stop, entry * 1.004)
        if bad_e1[k] and not is_zt:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            out["U_SUP5"] = (_ret(sp), sk - buy_idx, dates[sk]); done = True; break
    if not done:
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        out["U_SUP5"] = (_ret(sp), sk - buy_idx, dates[sk])

    return out


# ==================== 多进程 Worker：V24.4 零水分超短打假 + 每日独立选股引擎 ====================
_G_CTX = {}


def _init_worker(idx_map, peer_maps, sh_reg, z1000_reg):
    _ensure_heavy_imports()
    _G_CTX["idx_map"] = idx_map
    _G_CTX["peer_maps"] = peer_maps
    _G_CTX["sh_reg"] = sh_reg
    _G_CTX["z1000_reg"] = z1000_reg


def _new_agg_bundle():
    regimes = ("ALL", "BEAR", "BULL")
    # T+1..T+5 逐日收益表 (每组 × 3真实买法 B_T0_CLOSE / B_T1_OPEN / B_LIM_M1 × 5天)
    t15 = {
        rg: {
            gk: {
                bm: {"cand": 0, "days": [_empty_ts() for _ in range(5)]}
                for bm in ("B_T0_CLOSE", "B_T1_OPEN", "B_LIM_M1")
            }
            for gk in XRAY_KEYS
        }
        for rg in regimes
    }
    # 4买 × 6卖超短摩擦矩阵
    mat = {
        rg: {
            gk: {f"{bm}_{sm}": _empty_ts() for bm in BUY_MODES for sm in SELL_MODES}
            for gk in ("M6_75_ALL", "M6_80_ALL", "M6_75_STABLE", "M6_80_STABLE", "M6_80_NOFIN", "LIQ_BASE")
        }
        for rg in regimes
    }
    return {
        "n_liq_5d": 0,
        "t15": t15,
        "mat": mat,
        "daily_br": {},  # date -> [tot, up, zt, dt]
        # 每日真实选股事件池（非5日抽样！每日实盘全扫描 M6>=78 / M6>=75企稳，供 Table 4 降回撤 & Table 5 第三套选股大考）
        # 格式: [sig_date, buy_date, code, prio, is_stable, is_yang, m6_sc, m6_nofin, sh_a20, sh_a60,
        #        t0_t1, t0_t2, t0_t3, t0_tp3, t0_sup5,
        #        o1_t1, o1_t2, o1_t3, o1_tp3, o1_sup5,
        #        lm1_t2, lm1_tp3, lm1_sup5]  (each exit item = [ret, hd, sell_date] or None)
        "daily_cands": [],
    }


def _merge_agg_into(dst, src):
    dst["n_liq_5d"] += src["n_liq_5d"]
    for rg in ("ALL", "BEAR", "BULL"):
        for gk in XRAY_KEYS:
            for bm in ("B_T0_CLOSE", "B_T1_OPEN", "B_LIM_M1"):
                dst["t15"][rg][gk][bm]["cand"] += src["t15"][rg][gk][bm]["cand"]
                for d_i in range(5):
                    _merge_ts(dst["t15"][rg][gk][bm]["days"][d_i], src["t15"][rg][gk][bm]["days"][d_i])
        for gk in dst["mat"][rg]:
            for mk in dst["mat"][rg][gk]:
                _merge_ts(dst["mat"][rg][gk][mk], src["mat"][rg][gk][mk])
    for dk, tv in src["daily_br"].items():
        prev = dst["daily_br"].get(dk)
        if prev is None:
            dst["daily_br"][dk] = [tv[0], tv[1], tv[2], tv[3]]
        else:
            prev[0] += tv[0]; prev[1] += tv[1]; prev[2] += tv[2]; prev[3] += tv[3]
    dst["daily_cands"].extend(src["daily_cands"])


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
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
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
    ma10_a = np.asarray(s["ma10"], dtype=np.float64)
    ma20_a = np.asarray(s["ma20"], dtype=np.float64)
    ma60_a = np.asarray(s["ma60"], dtype=np.float64)
    cost60_a = np.asarray(s["cost60"], dtype=np.float64)
    vr5_a = np.nan_to_num(np.asarray(s["vr5"], dtype=np.float64), nan=1.0)
    vr20_a = np.nan_to_num(np.asarray(s["vr20"], dtype=np.float64), nan=1.0)
    zt_a = _get_bool_arr(s, "zt", n)
    lights_a = np.asarray(s["lights"], dtype=int)

    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n)
    bad_e1 = (m_po | zj_po | r_po) | luo_any | r_lei | mine_all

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
    cs_uv = np.concatenate([[0.0], np.cumsum(V * up_day)])
    cs_uc = np.concatenate([[0.0], np.cumsum(up_day)])
    cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - up_day))])
    cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_day)])

    agg = _new_agg_bundle()
    # 1) 全主板每日市场广度统计（用于零未来函数的真实冰点熔断闸）
    for k in range(1, n):
        dk = dates[k]
        if dk < "2020-12-20":
            continue
        pk = float(pct_arr[k])
        ck, hk, lk = float(C[k]), float(H[k]), float(L[k])
        up_f = 1 if pk > 0.05 else 0
        zt_f = 1 if (pk >= 9.75 and abs(ck - hk) <= max(0.015, ck * 0.002)) else 0
        dt_f = 1 if (pk <= -9.75 and abs(ck - lk) <= max(0.015, ck * 0.002)) else 0
        agg["daily_br"][dk] = [1, up_f, zt_f, dt_f]

    c_mod = int(code[-2:]) if (len(code) >= 2 and code[-2:].isdigit()) else 0

    for i in range(65, n - 8):
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        reg_t = sh_reg.get(d_str)
        if not reg_t or len(reg_t) < 6:
            continue
        sh_a60 = 1 if bool(reg_t[0]) else 0
        sh_a20 = 1 if bool(reg_t[1]) else 0
        sh_r20 = float(reg_t[3])
        sh_r60 = float(reg_t[4])
        sh_idx = int(reg_t[5])
        is_5d_sample = (sh_idx % 5 == 0)

        avg_amt20 = float(avg_amt20_arr[i])
        if avg_amt20 < 3000.0:
            continue

        ci = float(C[i])
        if ci < 2.0 or zt_a[i]:
            continue

        pos250 = float(pos250_a[i])
        c60_prev = float(C[i - 60]) if i >= 60 and C[i - 60] > 0 else ci
        gain60 = (ci / c60_prev - 1.0) * 100.0
        win_v = float(win_a[i])

        # 无损极速预筛：非5日采样日，只对可能达到 M6>=75 的高分候选做精算（数学上 M6>=75 必满足 pos250<=55 & gain60<=20 & win_v<88）
        could_be_hi = (pos250 <= 55.0 and gain60 <= 20.0 and win_v < 88.0)
        if (not is_5d_sample) and (not could_be_hi):
            continue

        o1, h1, l1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if o1 <= 0 or l1 >= zt1_px - 0.005:
            continue
        # 若当日收盘一字涨停或收盘跌停，T0 尾盘无法正常成交
        t0_can_buy = (not _is_close_dt(C, L, i))

        pk_px = float(cost60_a[i]) if (not np.isnan(cost60_a[i]) and cost60_a[i] > 0) else ci
        dev_pk = (ci - pk_px) / max(pk_px, 0.01) * 100.0
        if (not is_5d_sample) and dev_pk > 10.0:
            continue

        ov_v = _fast_ov_2_12_60d(H, L, C, V, i)
        first_sup, first_res, rr_space = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)
        scr_v = float(scr_a[i])

        wk_c = C[i - 45:i + 1:5]
        if len(wk_c) >= 10:
            w5 = float(np.mean(wk_c[-5:]))
            w10 = float(np.mean(wk_c[-10:]))
            w_now = float(wk_c[-1])
            wk_bull = (w_now >= w5) and (w5 >= w10 * 0.992)
            wk_flat = (w_now >= w10 * 0.97)
        else:
            wk_bull, wk_flat = False, True

        lcnt = int(lights_a[i])
        c20_prev = float(C[i - 20]) if C[i - 20] > 0 else ci
        ret20_s = (ci / c20_prev - 1.0) * 100.0
        rs_excess = 0.65 * (ret20_s - sh_r20) + 0.35 * (gain60 - sh_r60)

        m20_v = float(ma20_a[i]) if (not np.isnan(ma20_a[i]) and ma20_a[i] > 0) else ci
        m20_dev = (ci / m20_v - 1.0) * 100.0

        uc10 = cs_uc[i + 1] - cs_uc[i - 9]
        dc10 = cs_dc[i + 1] - cs_dc[i - 9]
        avg_u = (cs_uv[i + 1] - cs_uv[i - 9]) / uc10 if uc10 > 0 else 0.0
        avg_d = (cs_dv[i + 1] - cs_dv[i - 9]) / dc10 if dc10 > 0 else max(avg_u * 0.5, 1.0)
        udv10 = min((avg_u / max(avg_d, 1.0)) if avg_u > 0 else 0.6, 5.0)

        vr5_v = min(float(vr5_a[i]), 8.0)
        ret5d = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
        ret10d = (ci / float(C[i - 10]) - 1.0) * 100.0 if C[i - 10] > 0 else 0.0
        up_shd_pct = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
        lo_shd_pct = max(0.0, (min(float(O[i]), ci) - float(L[i])) / ci * 100.0)
        vr5_20 = (v5_arr[i] / v20_arr[i]) if v20_arr[i] > 0 else 1.0
        vr_today20 = float(vr20_a[i])
        stall_flag = 1 if (ret5d >= 0.0 and max(vr5_20, vr_today20) >= 2.0 and up_shd_pct > 3.0) else 0
        has_risk = bool(v98._has_common_fatal_risk(s, i))
        bad_red_now = bool(bad_e1[i])

        m6 = _calc_m6_score(
            pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
            wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
            stall_flag, is_loss, has_risk, bad_red_now, ignore_fin=False,
        )
        m6_nf = _calc_m6_score(
            pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
            wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
            stall_flag, is_loss, has_risk, bad_red_now, ignore_fin=True,
        )

        # 飞刀 vs 企稳 精准分类
        is_knife = (ret5d <= -6.0 or ret10d <= -10.0)
        neg_3d = sum(1 for k_b in (i - 2, i - 1, i) if float(pct_arr[k_b]) < -1.0)
        is_stable = (not is_knife) and (-5.0 <= ret5d <= 6.0) and (neg_3d <= 2)
        is_yang = is_stable and ((ci >= float(O[i]) and float(pct_arr[i]) >= -0.5) or lo_shd_pct >= 1.5)

        # 4 套 100% 真实零水分买法成交价判定（严禁事后补买！）
        op1 = (o1 / ci - 1.0) * 100.0
        fills = {}
        if t0_can_buy:
            fills["B_T0_CLOSE"] = (i, ci)
        if op1 <= 2.5:
            fills["B_T1_OPEN"] = (i + 1, o1)
        lim1_px = round(ci * 0.990, 2)
        if op1 <= 2.5 and l1 <= lim1_px + 1e-4:
            fills["B_LIM_M1"] = (i + 1, min(o1, lim1_px))
        lim2_px = round(ci * 0.980, 2)
        if op1 <= 2.5 and l1 <= lim2_px + 1e-4:
            fills["B_LIM_M2"] = (i + 1, min(o1, lim2_px))

        # ---- A) 5日非重叠截面统计 (Table 1 X光打假 + Table 2 T+1..T+5逐日 + Table 3 4买×6卖) ----
        if is_5d_sample:
            agg["n_liq_5d"] += 1
            yr = int(d_str[:4])
            rgs = ("ALL", "BEAR" if yr <= 2023 else "BULL")

            x_groups = []
            if (i + c_mod) % 5 == 0:
                x_groups.append("LIQ_BASE")
            if m6 >= 75:
                x_groups.append("M6_75_ALL")
                if is_knife: x_groups.append("M6_75_KNIFE")
                if is_stable: x_groups.append("M6_75_STABLE")
                if is_yang: x_groups.append("M6_75_YANG")
            if m6 >= 80:
                x_groups.append("M6_80_ALL")
                if is_knife: x_groups.append("M6_80_KNIFE")
                if is_stable: x_groups.append("M6_80_STABLE")
                if is_yang: x_groups.append("M6_80_YANG")
            if m6_nf >= 75:
                x_groups.append("M6_75_NOFIN")
            if m6_nf >= 80:
                x_groups.append("M6_80_NOFIN")

            if x_groups:
                # 预计算 T+1..T+5 纯收盘收益（严格扣0.25%费滑、跌停顺延）
                day_rets = {}
                for bm in ("B_T0_CLOSE", "B_T1_OPEN", "B_LIM_M1"):
                    if bm in fills:
                        b_day, b_px = fills[bm]
                        arr5 = []
                        for step_d in range(1, 6):
                            sp, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, b_day + step_d))
                            arr5.append((sp / b_px - 1.0) * 100.0 - FEE_SLIP_PCT)
                        day_rets[bm] = arr5

                for rg in rgs:
                    for gk in x_groups:
                        for bm in ("B_T0_CLOSE", "B_T1_OPEN", "B_LIM_M1"):
                            agg["t15"][rg][gk][bm]["cand"] += 1
                            if bm in day_rets:
                                for d_i in range(5):
                                    _add_ts(agg["t15"][rg][gk][bm]["days"][d_i], day_rets[bm][d_i], float(d_i + 1))

                mat_groups = [g for g in x_groups if g in ("M6_75_ALL", "M6_80_ALL", "M6_75_STABLE", "M6_80_STABLE", "M6_80_NOFIN", "LIQ_BASE")]
                if mat_groups:
                    ex_cache = {}
                    for bm, (b_day, b_px) in fills.items():
                        ex_cache[bm] = _sim_ultrashort_exits(O, H, L, C, dates, bad_e1, b_day, b_px, first_sup, first_res)
                    for rg in rgs:
                        for gk in mat_groups:
                            gmap = agg["mat"][rg][gk]
                            for bm, smap in ex_cache.items():
                                for sm, (rv, hv, _) in smap.items():
                                    _add_ts(gmap[f"{bm}_{sm}"], rv, float(hv))

        # ---- B) 每日全主板真实选股事件池（非5日抽样！每日实盘全扫描，仅保留 M6>=78 或 M6>=75企稳） ----
        if m6 >= 78 or (m6 >= 75 and is_stable) or m6_nf >= 80:
            ex_t0 = _sim_ultrashort_exits(O, H, L, C, dates, bad_e1, fills["B_T0_CLOSE"][0], fills["B_T0_CLOSE"][1], first_sup, first_res) if "B_T0_CLOSE" in fills else {}
            ex_o1 = _sim_ultrashort_exits(O, H, L, C, dates, bad_e1, fills["B_T1_OPEN"][0], fills["B_T1_OPEN"][1], first_sup, first_res) if "B_T1_OPEN" in fills else {}
            ex_m1 = _sim_ultrashort_exits(O, H, L, C, dates, bad_e1, fills["B_LIM_M1"][0], fills["B_LIM_M1"][1], first_sup, first_res) if "B_LIM_M1" in fills else {}
            prio = round(m6 + min(rr_space, 4.0) * 0.05 + max(0.0, 20.0 - ov_v) * 0.01, 3)

            def _pk(ex_d, sm):
                v = ex_d.get(sm)
                return [v[0], v[1], v[2]] if v is not None else None

            agg["daily_cands"].append([
                d_str, dates[i + 1], code, prio, 1 if is_stable else 0, 1 if is_yang else 0, m6, m6_nf, sh_a20, sh_a60,
                _pk(ex_t0, "U_T1"), _pk(ex_t0, "U_T2"), _pk(ex_t0, "U_T3"), _pk(ex_t0, "U_TP3_SL3"), _pk(ex_t0, "U_SUP5"),
                _pk(ex_o1, "U_T1"), _pk(ex_o1, "U_T2"), _pk(ex_o1, "U_T3"), _pk(ex_o1, "U_TP3_SL3"), _pk(ex_o1, "U_SUP5"),
                _pk(ex_m1, "U_T2"), _pk(ex_m1, "U_TP3_SL3"), _pk(ex_m1, "U_SUP5"),
            ])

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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V24.4 超短T1~T5零水分打假+极限降回撤拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
        "shard_idx": args.shard_idx, "stocks_total": len(shard_quotes), "stocks_ok": len(tasks),
        "bars": total_bars, "dl_sec": dl_sec, "cmp_sec": cmp_sec, "elapsed": round(time.time() - t0, 1),
        "agg": merged,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 5日截面={merged['n_liq_5d']} | 每日精选候选={len(merged['daily_cands'])} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 数学统计与 V24.4 合并大考报告 ====================
def _wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    den = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return round(max(0.0, (center - rad) / den) * 100.0, 1)


def _fmt_ts(st):
    n = int(st[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "w95": 0.0, "avg": 0.0, "pf": 0.0, "hd": 0.0, "bl": 0.0}
    pf = (st[4] / abs(st[5])) if st[5] < -1e-6 else (9.99 if st[4] > 0 else 0.0)
    return {
        "n": n, "win": round(st[1] / n * 100.0, 1), "w95": _wilson_lower_95(int(st[1]), n),
        "avg": round(st[2] / n, 3), "pf": round(min(pf, 9.99), 2),
        "hd": round(st[6] / n, 1), "bl": round(st[7] / n * 100.0, 1),
    }


def _sim_daily_account(
    cands, exit_col: int, use_t0_date: bool, br_map: dict,
    max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.9,
    gate="none", dd_brake=False
):
    """
    严格每日实盘选股复利模拟器（零未来函数）:
      gate:
        "none"       : 无风控闸
        "sh20"       : 仅上证站上20日线开仓
        "sh60_half"  : 上证破60日线降为1仓（单槽仍default_w）
        "br_guard"   : 信号日全主板广度上涨率>=30% 且 跌停<20只才开仓
        "sh20_br"    : 上证20日线 + 广度双闸
      dd_brake=True  : 账户距净值高点回撤>6%时仓位减半(单笔权重*0.5)，回撤收复至<2%恢复满仓
    """
    by_day = defaultdict(list)
    sell_days = set()
    for c in cands:
        ex = c[exit_col]
        if ex is None:
            continue
        sig_d = c[0]
        buy_d = sig_d if use_t0_date else c[1]
        by_day[buy_d].append((sig_d, buy_d, ex[2], float(ex[0]), int(ex[1]), c[2], float(c[3]), int(c[8]), int(c[9])))
        sell_days.add(ex[2])

    if not by_day:
        return {"n": 0, "tot_ret": 0.0, "end_eq": 100000.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "avg_hd": 0.0, "yearly": {}, "sig_days": 0}

    eq = 100000.0
    peak = eq
    mdd = 0.0
    open_pos = []
    closed = []
    yr_eq_start, yr_eq_end, yr_peak = {}, {}, {}
    yr_mdd = defaultdict(float)
    yr_n = defaultdict(int)
    braked = False
    active_buy_days = 0

    all_days = sorted(set(by_day.keys()) | sell_days)
    for d in all_days:
        yr = d[:4]
        if yr not in yr_eq_start:
            yr_eq_start[yr] = eq
            yr_peak[yr] = eq
        still_open = []
        for pos in open_pos:
            if pos[0] <= d:
                eq += pos[1] * (pos[2] / 100.0)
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
        if dd_brake:
            if dd >= 6.0:
                braked = True
            elif dd <= 2.0:
                braked = False

        if eq > yr_peak[yr]:
            yr_peak[yr] = eq
        ydd = (yr_peak[yr] - eq) / yr_peak[yr] * 100.0 if yr_peak[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        yr_eq_end[yr] = eq

        day_list = by_day.get(d)
        if not day_list:
            continue
        sig_d = day_list[0][0]
        sh_a20 = day_list[0][7]
        sh_a60 = day_list[0][8]
        br_info = br_map.get(sig_d, (0.50, 0))
        br_ok = (br_info[0] >= 0.30 and br_info[1] < 20)

        eff_slots = max_slots
        if gate == "sh20":
            eff_slots = max_slots if sh_a20 == 1 else 0
        elif gate == "sh60_half":
            eff_slots = max_slots if sh_a60 == 1 else 1
        elif gate == "br_guard":
            eff_slots = max_slots if br_ok else 0
        elif gate == "sh20_br":
            eff_slots = max_slots if (sh_a20 == 1 and br_ok) else 0
        if eff_slots <= 0:
            continue

        day_sorted = sorted(day_list, key=lambda x: (-x[6], x[5]))
        held_codes = {p[4] for p in open_pos}
        w_eff = default_w * (0.5 if braked else 1.0)
        opened_today = False
        for item in day_sorted:
            if len(open_pos) >= eff_slots:
                break
            if item[5] in held_codes:
                continue
            alloc = eq * w_eff
            open_pos.append((item[2], alloc, item[3] - extra_slip, item[4], item[5]))
            held_codes.add(item[5])
            opened_today = True
        if opened_today:
            active_buy_days += 1

    for pos in open_pos:
        eq += pos[1] * (pos[2] / 100.0)
        closed.append((pos[2], pos[3]))
    if all_days:
        yr_eq_end[all_days[-1][:4]] = eq

    yearly = {}
    for yr in sorted(yr_eq_start.keys()):
        st_e = yr_eq_start[yr]
        en_e = yr_eq_end.get(yr, st_e)
        yearly[yr] = {"ret": round((en_e / max(st_e, 1.0) - 1.0) * 100.0, 1), "mdd": round(yr_mdd[yr], 1), "n": yr_n[yr]}

    n_tr = len(closed)
    tot_ret = (eq / 100000.0 - 1.0) * 100.0
    cagr = ((eq / 100000.0) ** (1.0 / max(years_span, 0.5)) - 1.0) * 100.0 if eq > 0 else -100.0
    wins = sum(1 for r, _ in closed if r > 0)
    gp = sum(r for r, _ in closed if r > 0)
    gl = abs(sum(r for r, _ in closed if r <= 0))
    pf = (gp / gl) if gl > 1e-6 else (9.99 if gp > 0 else 0.0)
    return {
        "n": n_tr, "tot_ret": round(tot_ret, 1), "end_eq": round(eq, 0),
        "cagr": round(cagr, 1), "mdd": round(mdd, 1),
        "calmar": round((cagr / max(mdd, 0.5)) if cagr > 0 else 0.0, 2),
        "win": round(wins / max(n_tr, 1) * 100.0, 1), "pf": round(min(pf, 9.99), 2),
        "avg_hd": round(sum(h for _, h in closed) / max(n_tr, 1), 1),
        "yearly": yearly, "sig_days": active_buy_days,
    }


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    tot = _new_agg_bundle()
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
            _merge_agg_into(tot, d["agg"])

    br_map = {}
    for dk, tv in tot["daily_br"].items():
        if tv[0] > 0:
            br_map[dk] = (tv[1] / tv[0], tv[3])  # (up_ratio, dt_cnt)

    now_bj = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    lines = []
    lines.append("=" * 162)
    lines.append(f"🩺 V24.4 「一键诊股 / 第三套超短选股」零水分真打假 × T+1~T+5 逐日解体 × 极限降回撤总决战报告 ({now_bj})")
    lines.append("=" * 162)
    lines.append(f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {total_bars:,} 根 | 5日流动截面: {tot['n_liq_5d']:,} 笔 | 每日实盘全扫描精选事件: {len(tot['daily_cands']):,} 笔 | 最慢分片: {max_elapsed:.1f}s")
    lines.append(f"绝对零水分口径: 彻底删除B_DIP事后补买偏差 · 严格双边扣{FEE_SLIP_PCT:.2f}%费滑 · 限价单未触即弃 · 流动性>=3000万 · 次日一字板严剔 · 跌停顺延 · 涨停豁免")
    lines.append("")

    # ==================== 【表1】T+1 / T+2 / T+3 / T+4 / T+5 逐日超短曲线 + 飞刀vs企稳vs无财务 X光打假 ====================
    lines.append("【表1】超短线 T+1 → T+5 逐日收益/胜率/PF 全景表 ＋ 飞刀/企稳/剔除今日财务 X 光打假（绝对零事后价差水分）")
    lines.append("-" * 162)
    for bm, b_title in (
        ("B_T1_OPEN",  "① 次日9:30开盘直买(拒高开>2.5% · 绝对零限价偏差)"),
        ("B_T0_CLOSE", "② 当日14:55尾盘直买(T0买→次日T+1即可卖 · 最贴合超短线)"),
        ("B_LIM_M1",   "③ 次日挂-1.0%严格限价单(触及成交·未触及直接放弃！)"),
    ):
        lines.append(f"  ▶ {b_title}")
        lines.append(f"  {'分组':<40s} | {'成交率':>6s} | {'T+1均(胜/PF)':<19s} | {'T+2均(胜/PF)':<19s} | {'T+3均(胜/PF)':<19s} | {'T+4均(胜/PF)':<19s} | {'T+5均(胜/PF)':<19s} | {'熊T2/牛T2'}")
        for gk, gnm in XRAY_GROUPS:
            node_a = tot["t15"]["ALL"][gk][bm]
            node_b = tot["t15"]["BEAR"][gk][bm]
            node_u = tot["t15"]["BULL"][gk][bm]
            cand_n = max(node_a["cand"], 1)
            fill_n = node_a["days"][0][0]
            fr = fill_n / cand_n * 100.0
            cells = []
            for di in range(5):
                s_d = _fmt_ts(node_a["days"][di])
                cells.append(f"{s_d['avg']:+5.2f}%({s_d['win']:4.1f}/{s_d['pf']:4.2f})")
            sb2 = _fmt_ts(node_b["days"][1])
            su2 = _fmt_ts(node_u["days"][1])
            lines.append(
                f"  {gnm:<40s} | {fr:5.1f}% | {cells[0]:<19s} | {cells[1]:<19s} | {cells[2]:<19s} | {cells[3]:<19s} | {cells[4]:<19s} | {sb2['avg']:+5.2f}/{su2['avg']:+5.2f}"
            )
        lines.append("")

    # ==================== 【表2】T+1 到 T+5 单日边际收益增量（看第几天最肥、第几天该止盈落袋！） ====================
    lines.append("【表2】超短线资金效率体检：T+1 → T+5 逐日边际增量（ΔDay_k = 第k天净赚多少 · 看哪天效率最高、何时最该落袋）")
    lines.append("-" * 162)
    for gk, gnm in (("M6_80_ALL", "M6>=80 完整极品"), ("M6_80_STABLE", "M6>=80 低位企稳"), ("M6_80_NOFIN", "M6>=80 无今日财务"), ("M6_75_STABLE", "M6>=75 低位企稳")):
        for bm in ("B_T0_CLOSE", "B_T1_OPEN", "B_LIM_M1"):
            ds = [_fmt_ts(tot["t15"]["ALL"][gk][bm]["days"][di]) for di in range(5)]
            if ds[0]["n"] == 0:
                continue
            dlt = [ds[0]["avg"]] + [round(ds[k]["avg"] - ds[k - 1]["avg"], 3) for k in range(1, 5)]
            per_day = [round(ds[k]["avg"] / (k + 1), 3) for k in range(5)]
            lines.append(
                f"  {gnm:<16s} [{bm:<10s}] N={ds[0]['n']:5,d} | "
                f"单日增量: D1{dlt[0]:+5.2f}% → D2{dlt[1]:+5.2f}% → D3{dlt[2]:+5.2f}% → D4{dlt[3]:+5.2f}% → D5{dlt[4]:+5.2f}% | "
                f"日均效率: T1:{per_day[0]:+.2f} T2:{per_day[1]:+.2f} T3:{per_day[2]:+.2f} T5:{per_day[4]:+.2f}%/天"
            )
    lines.append("")

    # ==================== 【表3】4套零水分真买法 × 6套超短卖法 全摩擦赛马矩阵 ====================
    lines.append("【表3】超短线专属「4套零水分真买法 × 6套超短卖法」全摩擦赛马矩阵（扣0.25%费滑 · 流动>=3000万）")
    lines.append("-" * 162)
    lines.append(f"  {'分组':<14s} {'买法×卖法':<22s} | {'全段N':>6s} {'胜率%':>6s} {'W95%':>5s} {'单笔均%':>7s} {'PF':>5s} {'均持':>5s} {'大亏%':>6s} | {'熊均%':>7s} {'熊PF':>5s} | {'牛均%':>7s} {'牛PF':>5s}")
    for gk in ("M6_80_ALL", "M6_80_STABLE", "M6_80_NOFIN", "M6_75_STABLE", "LIQ_BASE"):
        for bm in BUY_MODES:
            for sm in SELL_MODES:
                if gk == "LIQ_BASE" and sm not in ("U_T2", "U_TP3_SL3", "U_SUP5"):
                    continue
                mk = f"{bm}_{sm}"
                ta = _fmt_ts(tot["mat"]["ALL"][gk][mk])
                tb = _fmt_ts(tot["mat"]["BEAR"][gk][mk])
                tu = _fmt_ts(tot["mat"]["BULL"][gk][mk])
                if ta["n"] == 0:
                    continue
                lines.append(
                    f"  {gk:<14s} {mk:<22s} | {ta['n']:6,d} {ta['win']:5.1f}% {ta['w95']:4.1f}% {ta['avg']:+6.2f}% {ta['pf']:5.2f} {ta['hd']:4.1f}d {ta['bl']:5.1f}% | "
                    f"{tb['avg']:+6.2f}% {tb['pf']:5.2f} | {tu['avg']:+6.2f}% {tu['pf']:5.2f}"
                )
    lines.append("")

    # ==================== 【表4】每日独立选股实战模拟 × 6 大降回撤风控闸 ¥100,000 总决战 ====================
    lines.append("【表4】每日全主板实时选股模拟 × 6 大降回撤风控闸 ¥100,000 6年真实复利决战（100%零水分买法 · 0.25%标准 & 0.40%压测）")
    lines.append("-" * 162)
    all_dc = tot["daily_cands"]
    dc_m80 = [c for c in all_dc if c[6] >= 80]
    dc_m80_st = [c for c in all_dc if c[6] >= 80 and c[4] == 1]
    dc_m80_nf = [c for c in all_dc if c[7] >= 80]
    dc_m78_st = [c for c in all_dc if c[6] >= 78 and c[4] == 1]
    dc_m75_yg = [c for c in all_dc if c[6] >= 75 and c[5] == 1]

    # daily_cands 索引: 10:t0_t1, 11:t0_t2, 12:t0_t3, 13:t0_tp3, 14:t0_sup5,
    #                   15:o1_t1, 16:o1_t2, 17:o1_t3, 18:o1_tp3, 19:o1_sup5,
    #                   20:lm1_t2, 21:lm1_tp3, 22:lm1_sup5
    acct_specs = [
        # --- T0尾盘直买超短线 (100%零踏空零水分) ---
        ("01·M6>=80(全) T0尾盘×T+1快进快出 [3仓·无闸]",            dc_m80,    10, True,  3, 0.333, "none",      False),
        ("02·M6>=80(全) T0尾盘×T+2超短 [3仓·无闸]",                dc_m80,    11, True,  3, 0.333, "none",      False),
        ("03·M6>=80(全) T0尾盘×快枪+3.5/-3% [3仓·无闸]",           dc_m80,    13, True,  3, 0.333, "none",      False),
        ("04·M6>=80(全) T0尾盘×紧凑撑压5日 [3仓·无闸]",            dc_m80,    14, True,  3, 0.333, "none",      False),
        ("05·M6>=80(全) T0尾盘×紧凑撑压5日 [3仓·上证20线闸]",      dc_m80,    14, True,  3, 0.333, "sh20",      False),
        ("06·M6>=80(全) T0尾盘×紧凑撑压5日 [3仓·广度冰点熔断]",    dc_m80,    14, True,  3, 0.333, "br_guard",  False),
        ("07·M6>=80(全) T0尾盘×紧凑撑压5日 [3仓·上证20+广度+回撤刹]", dc_m80, 14, True,  3, 0.333, "sh20_br",   True),
        ("08·M6>=80(无今财打假!) T0尾盘×紧凑撑压5日 [3仓·20+广度+刹]", dc_m80_nf, 14, True, 3, 0.333, "sh20_br", True),
        # --- T1开盘直买超短线 (100%零水分) ---
        ("09·M6>=80(全) T1开盘×T+2超短 [3仓·无闸]",                dc_m80,    16, False, 3, 0.333, "none",      False),
        ("10·M6>=80(全) T1开盘×紧凑撑压5日 [3仓·无闸]",            dc_m80,    19, False, 3, 0.333, "none",      False),
        ("11·M6>=80(全) T1开盘×紧凑撑压5日 [3仓·破60降1仓+刹]",    dc_m80,    19, False, 3, 0.333, "sh60_half", True),
        ("12·M6>=80(全) T1开盘×紧凑撑压5日 [3仓·上证20+广度+刹]",  dc_m80,    19, False, 3, 0.333, "sh20_br",   True),
        ("13·M6>=80(无今财打假!) T1开盘×紧凑撑压5日 [3仓·20+广度+刹]", dc_m80_nf, 19, False, 3, 0.333, "sh20_br", True),
        # --- T1严格-1%限价单(未触即弃·绝对零事后补买) ---
        ("14·M6>=80(全) T1严限-1%×T+2超短 [3仓·上证20+广度]",      dc_m80,    20, False, 3, 0.333, "sh20_br",   False),
        ("15·M6>=80(全) T1严限-1%×快枪+3.5/-3% [3仓·20+广度+刹]",  dc_m80,    21, False, 3, 0.333, "sh20_br",   True),
        ("16·M6>=80(全) T1严限-1%×紧凑撑压5日 [3仓·无闸]",         dc_m80,    22, False, 3, 0.333, "none",      False),
        ("17·M6>=80(全) T1严限-1%×紧凑撑压5日 [3仓·20+广度+刹]",   dc_m80,    22, False, 3, 0.333, "sh20_br",   True),
        ("18·M6>=80(全) T1严限-1%×紧凑撑压5日 [4仓·20+广度+刹]",   dc_m80,    22, False, 4, 0.250, "sh20_br",   True),
        # --- 低位企稳型（彻底拒接暴跌飞刀，测极低回撤上限！） ---
        ("19·M6>=80(低位企稳·拒飞刀) T0尾盘×紧凑撑压5日 [3仓·20+广度]", dc_m80_st, 14, True, 3, 0.333, "sh20_br", True),
        ("20·M6>=78(低位企稳·拒飞刀) T1严限-1%×紧凑撑压5日 [3仓·20+广度]", dc_m78_st, 22, False, 3, 0.333, "sh20_br", True),
        ("21·M6>=75(企稳收阳·拒飞刀) T0尾盘×紧凑撑压5日 [3仓·20+广度]", dc_m75_yg, 14, True, 3, 0.333, "sh20_br", True),
    ]

    summ_list = []
    for lbl, pool, ecol, is_t0, sl, dw, gm, ddb in acct_specs:
        ac = _sim_daily_account(pool, ecol, is_t0, br_map, sl, dw, 0.0, 5.9, gm, ddb)
        ac_st = _sim_daily_account(pool, ecol, is_t0, br_map, sl, dw, 0.15, 5.9, gm, ddb)
        ac_b = _sim_daily_account([c for c in pool if c[0] < "2024-01-01"], ecol, is_t0, br_map, sl, dw, 0.0, 3.0, gm, ddb)
        ac_u = _sim_daily_account([c for c in pool if c[0] >= "2024-01-01"], ecol, is_t0, br_map, sl, dw, 0.0, 2.9, gm, ddb)
        lines.append(f"  {lbl}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | {ac['n']:4d}笔 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f} 均持:{ac['avg_hd']:.1f}d"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{ac_b['tot_ret']:+6.1f}%(回撤-{ac_b['mdd']:4.1f}%/PF{ac_b['pf']:.2f}) | 牛(24~26):{ac_u['tot_ret']:+6.1f}%(回撤-{ac_u['mdd']:4.1f}%/PF{ac_u['pf']:.2f}) | 0.40%压测:{ac_st['tot_ret']:+6.1f}%(PF{ac_st['pf']:.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"      逐年明细: {yr_s}")
        summ_list.append((lbl, ac, ac_st, ac_b, ac_u))
    lines.append("=" * 162)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    best_cal = max(summ_list, key=lambda x: x[1]["calmar"])
    best_ret = max(summ_list, key=lambda x: x[1]["tot_ret"])
    s_lines = [
        f"## 🩺 V24.4 超短线 T+1~T+5 零水分真打假 × 极限降回撤总决战完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 5日流动截面: **{tot['n_liq_5d']:,}** | 每日全扫描候选: **{len(all_dc):,}** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 🛡️ 卡玛低回撤冠军: **{best_cal[0]}** -> 6年 **{best_cal[1]['tot_ret']:+.1f}%** (年化 {best_cal[1]['cagr']:+.1f}%, 回撤 **-{best_cal[1]['mdd']:.1f}%**, 卡玛 **{best_cal[1]['calmar']:.2f}**, 0.40%压测 **{best_cal[2]['tot_ret']:+.1f}%**)",
        f"- 💰 收益总冠军: **{best_ret[0]}** -> 6年 **{best_ret[1]['tot_ret']:+.1f}%** (回撤 -{best_ret[1]['mdd']:.1f}%, 卡玛 {best_ret[1]['calmar']:.2f}, PF {best_ret[1]['pf']:.2f})",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可最终定案：一键诊股上线 + 是否立项第三套超短选股引擎！",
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