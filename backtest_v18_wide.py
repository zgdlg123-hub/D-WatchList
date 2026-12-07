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
# V24.5 「⚡ 第三套 M6 超短引擎极限降回撤专项打磨 × 群体共振排雷 × 三系统合体(四核+首板+M6超短) 6年零水分总决战」
#   Part 1: 群体共振家数门槛(K=1/2/3/5/8/12) × 4套选股排榜算法(原分数/企稳优先/止跌收阳/中大盘稳健) 降回撤矩阵
#   Part 2: 4套超短极限风控退出(U_SUP5 / U_SUP4_TIGHT / U_SUP5_SPLIT卖半锁利 / U_SUP5_TRAIL移动追踪) × 3套100%零水分买法赛马
#   Part 3: 仓位几何学(33%/25%/20%单票轻仓) × 6大风控闸(20线/双线/不冰点/广度/回撤4%刹/连亏2笔刹) 24路极限低回撤决战
#   Part 4: 严格 Walk-Forward 样本外盲测（仅用21~23熊市选出卡玛Top3 → 冻结 → 24~26牛市盲测 + 0.40%滑点压测 + 无今日财务对照）
#   Part 5: 🏆 终极三系统合体 ¥100,000 6年零水分总决战（第一套V23.0四核 + 第二套V23.0首板 + 第三套V24.5 M6超短闲资补位）
# 绝对零水分铁律: 全三套系统均剔除事后补买偏差 · 严格双边扣0.25%费滑 · 限价单未触即弃 · 流动性>=3000万 · 涨跌停真实成交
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


# ==================== V24.5 第三套 M6 超短极限降回撤 × 三系统合体引擎 ====================

def _reg_flags(reg_obj):
    """安全提取 (above60, above20)，同时兼容 6-tuple 和 dict"""
    if isinstance(reg_obj, dict):
        return bool(reg_obj.get("above60", True)), bool(reg_obj.get("above20", True))
    if isinstance(reg_obj, (tuple, list)) and len(reg_obj) >= 2:
        return bool(reg_obj[0]), bool(reg_obj[1])
    return True, True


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
    """V24.3/V24.4 验明冠军 M6_ELITE 85分验前公式"""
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


def _sim_m6_four_exits(O, H, L, C, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """
    4 套极限低回撤超短退出（双边扣0.25%费滑 · 跌停顺延 · 封涨停豁免）:
      0: U_SUP5       — V24.4 标杆(-3.5%或真撑*0.98硬砍 / +3.5%抬保本+0.4% / 触第一强压止盈 / 红牌走 / 最长5日)
      1: U_SUP4_TIGHT — 极紧风控4日(-3.0%或真撑*0.985硬砍 / +3.0%抬保本+0.3% / 触强压止盈 / 红牌走 / 最长4日)
      2: U_SUP5_SPLIT — 卖半锁利(-3.5%硬砍 / 触+3.5%卖半抬保本+0.4%, 余半触第一强压或破昨低或第5日清)
      3: U_SUP5_TRAIL — 移动追踪(-3.5%硬砍 / +3.5%抬保本 / +6.0%启动回撤2.5%追踪止盈不封顶 / 最长6日)
    返回 tuple of 4 items, each [ret_pct, hd, sell_date] or None
    """
    n = len(C)
    if buy_idx + 1 >= n or entry <= 0:
        return (None, None, None, None)

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    # 0) U_SUP5
    def _run_sup(hard_ratio, sup_mult, be_trig, be_lvl, max_d):
        cur_stop = max(first_sup * sup_mult, entry * hard_ratio)
        tp_px = max(first_res * 0.99, entry * be_trig)
        end_k = min(n - 1, buy_idx + max_d)
        for k in range(buy_idx + 1, end_k + 1):
            ok, hk, lk = float(O[k]), float(H[k]), float(L[k])
            is_zt = _is_zt_bar(H, C, k)
            if _is_one_word_dt(O, H, L, C, k):
                continue
            if ok <= cur_stop:
                return [_ret(ok), k - buy_idx, dates[k]]
            if lk <= cur_stop and not is_zt:
                if not _is_close_dt(C, L, k):
                    return [_ret(cur_stop), k - buy_idx, dates[k]]
                continue
            if hk >= tp_px and not is_zt:
                sp = ok if ok >= tp_px else tp_px
                return [_ret(sp), k - buy_idx, dates[k]]
            if hk >= entry * be_trig:
                cur_stop = max(cur_stop, entry * be_lvl)
            if bad_e1[k] and not is_zt:
                sp, sk = _resolve_sellable_close(O, H, L, C, k)
                return [_ret(sp), sk - buy_idx, dates[sk]]
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        return [_ret(sp), sk - buy_idx, dates[sk]]

    e0 = _run_sup(0.965, 0.980, 1.035, 1.004, 5)
    e1 = _run_sup(0.970, 0.985, 1.030, 1.003, 4)

    # 2) U_SUP5_SPLIT (+3.5% 卖半抬保本，余半触第一强压或破昨低或第5日清)
    cur_stop = max(first_sup * 0.980, entry * 0.965)
    split_px = entry * 1.035
    tp_px = max(first_res * 0.99, entry * 1.055)
    sold_half = False
    r_locked = 0.0
    e2 = None
    end_k = min(n - 1, buy_idx + 5)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            rv = round(0.5 * r_locked + 0.5 * _ret(ok), 3) if sold_half else _ret(ok)
            e2 = [rv, k - buy_idx, dates[k]]; break
        if lk <= cur_stop and not is_zt:
            if not _is_close_dt(C, L, k):
                rv = round(0.5 * r_locked + 0.5 * _ret(cur_stop), 3) if sold_half else _ret(cur_stop)
                e2 = [rv, k - buy_idx, dates[k]]; break
            continue
        if (not sold_half) and hk >= split_px:
            sold_half = True
            r_locked = _ret(max(ok, split_px))
            cur_stop = max(cur_stop, entry * 1.004)
        if sold_half and hk >= tp_px and not is_zt:
            sp = ok if ok >= tp_px else tp_px
            e2 = [round(0.5 * r_locked + 0.5 * _ret(sp), 3), k - buy_idx, dates[k]]; break
        if is_zt:
            continue
        if sold_half and k > buy_idx + 1 and ck < float(L[k - 1]) * 0.998:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            e2 = [round(0.5 * r_locked + 0.5 * _ret(sp), 3), sk - buy_idx, dates[sk]]; break
        if bad_e1[k]:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            rv = round(0.5 * r_locked + 0.5 * _ret(sp), 3) if sold_half else _ret(sp)
            e2 = [rv, sk - buy_idx, dates[sk]]; break
    if e2 is None:
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        rv = round(0.5 * r_locked + 0.5 * _ret(sp), 3) if sold_half else _ret(sp)
        e2 = [rv, sk - buy_idx, dates[sk]]

    # 3) U_SUP5_TRAIL (移动追踪不封顶，+3.5%抬保本 / +6%启回撤2.5%追踪 / 最长6日)
    cur_stop = max(first_sup * 0.980, entry * 0.965)
    peak_px = entry
    e3 = None
    end_k = min(n - 1, buy_idx + 6)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk = float(O[k]), float(H[k]), float(L[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            e3 = [_ret(ok), k - buy_idx, dates[k]]; break
        if lk <= cur_stop and not is_zt:
            if not _is_close_dt(C, L, k):
                e3 = [_ret(cur_stop), k - buy_idx, dates[k]]; break
            continue
        if hk > peak_px:
            peak_px = hk
        gp = (peak_px / entry - 1.0) * 100.0
        if gp >= 6.0:
            cur_stop = max(cur_stop, round(max(entry * 1.025, peak_px * 0.975), 2))
        elif gp >= 3.5:
            cur_stop = max(cur_stop, round(entry * 1.004, 2))
        if bad_e1[k] and not is_zt:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            e3 = [_ret(sp), sk - buy_idx, dates[sk]]; break
    if e3 is None:
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        e3 = [_ret(sp), sk - buy_idx, dates[sk]]

    return (e0, e1, e2, e3)


# ==================== 多进程 Worker：三系统同步零水分采样 ====================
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
    if n < 100:
        return [], [], [], {}, 0

    O = np.asarray(s["O"], dtype=np.float64)
    H = np.asarray(s["H"], dtype=np.float64)
    L = np.asarray(s["L"], dtype=np.float64)
    C = np.asarray(s["C"], dtype=np.float64)
    V = np.asarray(s["V"], dtype=np.float64)
    A = np.asarray(s["A"], dtype=np.float64)
    dates = s["dates"]
    pct_arr = np.nan_to_num(np.asarray(s["pct"], dtype=np.float64), nan=0.0)
    T_hist = df["turn_hist"].to_numpy(dtype=np.float64)
    c_last = float(C[-1]) if C[-1] > 0 else 1.0

    # 每日广度统计
    daily_br = {}
    for k in range(1, n):
        dk = dates[k]
        if dk < "2020-12-20":
            continue
        pk = float(pct_arr[k])
        ck, hk, lk = float(C[k]), float(H[k]), float(L[k])
        up_f = 1 if pk > 0.05 else 0
        zt_f = 1 if (pk >= 9.75 and abs(ck - hk) <= max(0.015, ck * 0.002)) else 0
        dt_f = 1 if (pk <= -9.75 and abs(ck - lk) <= max(0.015, ck * 0.002)) else 0
        daily_br[dk] = (1, up_f, zt_f, dt_f)

    lmask_arr = _extract_six_lights_bitmask(s)
    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n); touch_fail = _get_bool_arr(s, "touch_fail", n)
    bad_e1 = (m_po | zj_po | r_po) | luo_any | r_lei | mine_all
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
    vr5_a = np.nan_to_num(np.asarray(s["vr5"], dtype=np.float64), nan=1.0)
    vr20_a = np.nan_to_num(np.asarray(s["vr20"], dtype=np.float64), nan=1.0)
    win_a = np.nan_to_num(np.asarray(s["winner"], dtype=np.float64), nan=50.0)
    tn_a = np.nan_to_num(np.asarray(s["turn"], dtype=np.float64), nan=4.0)
    pos250_a = np.nan_to_num(np.asarray(s["pos_250"], dtype=np.float64), nan=50.0)
    scr_a = np.nan_to_num(np.asarray(s["scr"], dtype=np.float64), nan=18.0)
    ma10_a = np.asarray(s["ma10"], dtype=np.float64)
    ma20_a = np.asarray(s["ma20"], dtype=np.float64)
    ma60_a = np.asarray(s["ma60"], dtype=np.float64)
    cost60_a = np.asarray(s["cost60"], dtype=np.float64)
    lights_a = np.asarray(s["lights"], dtype=int)

    # ==================== SYSTEM 1: 🏆 第一套 V23.0 四核波段（严格零事后开盘买 + 严格深水限价） ====================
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
            if o1 <= 0 or l1 >= zt1_px - 0.005:
                continue

            r_kw = v98.eval_engine_keyword(s, i, (True, True, False, False), is_loss=is_loss, is_low_val=is_low_val, mv=mv_today)
            eng_old = r_kw["pool"] if (r_kw.get("passed") and r_kw.get("pool") in ("LOW_QI", "TU_6L", "DI_TO_QI")) else ""
            lm = int(lmask_arr[i]); plm = int(lmask_arr[i - 1])
            lcnt = POP6[lm]; plcnt = POP6[plm]
            is_up_l = 1 if lcnt > plcnt else 0
            prev_di2 = 1 if (int(np.max(di_res_a[max(0, i - 5):i])) >= 2) else 0
            oi, hi_i = float(O[i]), float(H[i])
            clean_k = 1 if (ci > oi and max(hi_i - max(oi, ci), 0.0) <= max(ci - oi, 0.0) * 0.45) else 0
            vr5_v = float(vr5_a[i]); win_v = float(win_a[i]); tn_v = float(tn_a[i])

            is_splus = (int(qc[i]) == 3 and prev_di2 == 0 and (3 <= lcnt <= 4) and is_up_l == 1 and vr5_v < 2.0 and tn_v <= 5.0 and clean_k == 1 and win_v <= 65.0)
            is_gong6 = (int(gc[i]) >= 1 and lcnt == 6 and is_up_l == 1)
            is_tu_deep = (int(tc[i]) >= 2 and is_up_l == 1 and not (plcnt == 3 and lcnt == 6) and not (2.0 <= vr5_v <= 3.2))
            is_clash = (int(qm[i]) > 0 and int(tm[i]) > 0)
            is_tox_vr = (2.0 <= vr5_v <= 3.2)
            if is_clash or is_tox_vr or win_v > 85.0:
                eng_old = ""

            d1_str = dates[i + 1]
            dow1 = int(datetime.date.fromisoformat(d1_str).weekday())
            sh60, sh20 = _reg_flags(sh_reg.get(d_str))
            z60, z20 = _reg_flags(z1000_reg.get(d_str))
            g3_ok = (sh20 and z20 and (sh60 or z60))
            if (not g3_ok) or dow1 == 4:
                continue

            op1 = (o1 / ci - 1.0) * 100.0
            ex_strict = None
            prio_s1 = 0.0
            # 严格零水分：[-1%, +1%] 统一按真实次日开盘价 o1 成交（绝不事后取 min(o1, dip05)！）
            if (is_splus or eng_old in ("LOW_QI", "DI_TO_QI")) and (-1.0 <= op1 <= 1.0):
                ex_strict = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "E1")
                prio_s1 = 100.0 if is_splus else 92.0
            elif is_gong6 and (-1.0 <= op1 <= 1.0):
                ex_strict = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "M3")
                prio_s1 = 88.0
            elif is_tu_deep:
                if -3.5 <= op1 < -1.0:
                    ex_strict = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "M2")
                    prio_s1 = 84.0
                elif op1 >= -1.0:
                    dp15 = round(ci * 0.985, 2)
                    if l1 <= dp15 + 1e-4:
                        ex_strict = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, dp15, "M2")
                        prio_s1 = 84.0
            if ex_strict is not None:
                # [buy_date, sell_date, ret_pct, hd, code, prio, "S1"]
                s1_events.append([d1_str, ex_strict[2], ex_strict[0], ex_strict[1], code, prio_s1, "S1"])

    # ==================== SYSTEM 2: 🔷 第二套 V23.0 首板狙击（F05锁筹 + 低位缩量真空板 · 严格零事后开盘买） ====================
    s2_events = []
    min_px = s2_core.V19_3_CONFIG["global"]["min_price"]
    for i in range(65, n - 3):
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i]); pc = float(C[i - 1])
        if ci < min_px or pc <= 0:
            continue
        if (ci - pc) / pc < 0.095 or abs(ci - float(H[i])) > max(0.015, ci * 0.002):
            continue
        if i >= 2 and float(C[i - 2]) > 0 and (pc - float(C[i - 2])) / float(C[i - 2]) >= 0.095:
            continue
        if abs(float(H[i]) - float(L[i])) <= max(0.015, ci * 0.002):
            continue
        if is_loss or v98._has_common_fatal_risk(s, i):
            continue
        sh60, sh20 = _reg_flags(sh_reg.get(d_str))
        if not sh20:
            continue
        d1_str = dates[i + 1]
        if int(datetime.date.fromisoformat(d1_str).weekday()) == 4:
            continue
        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if o1 <= 0 or l1 >= zt1_px - 0.005:
            continue
        op1 = (o1 / ci - 1.0) * 100.0
        if not (-1.5 <= op1 <= 0.5):
            continue

        mv_hist = round(mv_today * (ci / c_last), 1) if (mv_today > 0 and c_last > 0) else round(mv_today, 1)
        th_val = float(T_hist[i]) if (not np.isnan(T_hist[i]) and T_hist[i] > 0) else None
        res2 = s2_core.eval_v19_3_two_conditions(
            df.iloc[max(0, i - 134): i + 1], code=code, name=name,
            float_mv=mv_hist, capital=cap, free_turnover_pct=th_val,
            sh_bull20=True, sh_ma60_safe=True, mkt_up_ok=True, nuke_safe=True,
        )
        f05_hits = [h for h in res2 if h["cond_id"] == "COND_F05_LOCK"]
        is_f05 = bool(f05_hits)
        turn_v = float(f05_hits[0]["turnover_pct"]) if is_f05 else (float(th_val) if th_val else float(tn_a[i]))
        ov_v = float(f05_hits[0]["ov_ratio"]) if is_f05 else _fast_ov_2_12_60d(H, L, C, V, i)
        p250_v = float(pos250_a[i])
        is_low_vac = (turn_v <= 6.0 and ov_v <= 5.0 and p250_v <= 45.0)
        if not (is_f05 or is_low_vac):
            continue
        # 严格零事后水分：动态带 [-1.5%, +0.5%] 按真实开盘价 o1 成交 × S5_MA5 吃连板
        ex2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, o1, "S5_MA5", stop_ratio=0.948)
        if ex2 is not None:
            prio2 = 90.0 if (is_f05 and is_low_vac) else (86.0 if is_low_vac else 82.0)
            s2_events.append([d1_str, ex2[2], ex2[0], ex2[1], code, prio2, "S2"])

    # ==================== SYSTEM 3: ⚡ 第三套 M6_ELITE 超短选股池（每日全主板扫描） ====================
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

    m6_events = []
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

        avg_amt20 = float(avg_amt20_arr[i])
        if avg_amt20 < 3000.0:
            continue
        ci = float(C[i])
        if ci < 2.0 or zt_arr[i]:
            continue
        pos250 = float(pos250_a[i])
        c60_prev = float(C[i - 60]) if i >= 60 and C[i - 60] > 0 else ci
        gain60 = (ci / c60_prev - 1.0) * 100.0
        win_v = float(win_a[i])
        if pos250 > 55.0 or gain60 > 20.0 or win_v >= 88.0:
            continue

        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if o1 <= 0 or l1 >= zt1_px - 0.005:
            continue

        pk_px = float(cost60_a[i]) if (not np.isnan(cost60_a[i]) and cost60_a[i] > 0) else ci
        dev_pk = (ci - pk_px) / max(pk_px, 0.01) * 100.0
        if dev_pk > 10.0:
            continue

        ov_v = _fast_ov_2_12_60d(H, L, C, V, i)
        if ov_v > 16.0:
            continue
        first_sup, first_res, rr_space = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)
        if rr_space < 1.4:
            continue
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
        if m6 < 78 and m6_nf < 80:
            continue

        # 微结构排榜特征
        pct0 = float(pct_arr[i])
        neg_3d = sum(1 for k_b in (i - 2, i - 1, i) if float(pct_arr[k_b]) < -1.0)
        is_knife = 1 if (ret5d <= -6.0 or ret10d <= -10.0) else 0
        is_stable = 1 if ((not is_knife) and (-5.0 <= ret5d <= 6.0) and neg_3d <= 2) else 0
        is_bounce = 1 if ((ci >= float(O[i]) and pct0 >= -0.5) or lo_shd_pct >= 1.5) else 0
        # 是否大盘缩量冰点
        im_t = idx_map.get(d_str)
        mkt_freeze = 1 if (im_t and bool(im_t[1])) else 0

        # 3 套 100% 零水分买法 × 4 套降回撤超短卖法
        t0_ex = _sim_m6_four_exits(O, H, L, C, dates, bad_e1, i, ci, first_sup, first_res) if (not _is_close_dt(C, L, i)) else (None, None, None, None)
        op1 = (o1 / ci - 1.0) * 100.0
        o1_ex = _sim_m6_four_exits(O, H, L, C, dates, bad_e1, i + 1, o1, first_sup, first_res) if op1 <= 2.5 else (None, None, None, None)
        lim1_px = round(ci * 0.990, 2)
        m1_ex = _sim_m6_four_exits(O, H, L, C, dates, bad_e1, i + 1, min(o1, lim1_px), first_sup, first_res) if (op1 <= 2.5 and l1 <= lim1_px + 1e-4) else (None, None, None, None)

        # m6_events layout (18 fields):
        # 0:sig_date, 1:d1_date, 2:code, 3:m6, 4:m6_nf, 5:rr, 6:ov, 7:ret5d, 8:pct0, 9:avg_amt20_yi,
        # 10:is_stable, 11:is_bounce, 12:sh_a20, 13:sh_a60, 14:mkt_freeze,
        # 15:t0_ex(4), 16:o1_ex(4), 17:m1_ex(4)
        m6_events.append([
            d_str, dates[i + 1], code, m6, m6_nf, rr_space, ov_v, round(ret5d, 1), round(pct0, 2), round(avg_amt20 / 10000.0, 2),
            is_stable, is_bounce, sh_a20, sh_a60, mkt_freeze,
            list(t0_ex), list(o1_ex), list(m1_ex),
        ])

    return s1_events, s2_events, m6_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V24.5 极限降回撤+三系统合体拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    all_s1, all_s2, all_m6, br_agg = [], [], [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, s2e, m6e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
            all_s2.extend(s2e)
            all_m6.extend(m6e)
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
        "shard_idx": args.shard_idx, "stocks_total": len(shard_quotes), "stocks_ok": len(tasks),
        "bars": total_bars, "dl_sec": dl_sec, "cmp_sec": cmp_sec, "elapsed": round(time.time() - t0, 1),
        "s1_events": all_s1, "s2_events": all_s2, "m6_events": all_m6, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | S1={len(all_s1)} S2={len(all_s2)} M6={len(all_m6)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 高级低回撤账户仿真器（支持群体共振 K、4种排榜、6大闸、回撤刹、连亏刹、三系统合体） ====================
def _rank_key_m6(e, rank_mode: str):
    # e: 3:m6, 5:rr, 6:ov, 7:ret5d, 8:pct0, 9:amt_yi, 10:is_stable, 11:is_bounce
    m6, rr, ov, r5, p0, amt, st, bn = e[3], e[5], e[6], e[7], e[8], e[9], e[10], e[11]
    if rank_mode == "R_STABLE":
        return (st * 20.0 + bn * 8.0 + m6 - max(0.0, -r5 - 4.0) * 1.5 - max(0.0, -p0 - 2.0) * 2.0, -ov)
    if rank_mode == "R_BOUNCE":
        return (bn * 15.0 + st * 10.0 + m6 + min(p0, 3.0) * 1.5, -ov)
    if rank_mode == "R_LIQ_SAFE":
        liq_b = 10.0 if (0.8 <= amt <= 6.0) else (4.0 if amt > 6.0 else 0.0)
        return (m6 + liq_b + st * 8.0 - max(0.0, -r5 - 5.0), -ov)
    # R_SCORE (原版分数+盈亏比微调)
    return (m6 + min(rr, 4.0) * 0.05 + max(0.0, 20.0 - ov) * 0.01, -ov)


def _sim_m6_account(
    m6_events, br_map: dict,
    min_sc: int = 80, use_nofin: bool = False,
    buy_slot: int = 15, exit_idx: int = 0, use_t0: bool = True,
    cluster_min: int = 1, rank_mode: str = "R_SCORE",
    max_slots: int = 3, slot_w: float = 0.333,
    gate: str = "sh20", brake: str = "none",
    extra_slip: float = 0.0, date_lo: str = "", date_hi: str = "", years_span: float = 5.9,
):
    # 按信号日先统计当日全主板达标家数（严格当日收盘可知，零未来函数！）
    by_sig_day = defaultdict(list)
    for e in m6_events:
        sd = e[0]
        if date_lo and sd < date_lo:
            continue
        if date_hi and sd >= date_hi:
            continue
        sc = e[4] if use_nofin else e[3]
        if sc < min_sc:
            continue
        by_sig_day[sd].append(e)

    # 筛选满足 cluster_min 的交易日并映射到买日
    by_buy_day = defaultdict(list)
    sell_days = set()
    for sd, evs in by_sig_day.items():
        if len(evs) < cluster_min:
            continue
        for e in evs:
            ex = e[buy_slot][exit_idx]
            if ex is None:
                continue
            bd = sd if use_t0 else e[1]
            by_buy_day[bd].append((e, ex))
            sell_days.add(ex[2])

    if not by_buy_day:
        return {"n": 0, "tot_ret": 0.0, "end_eq": 100000.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "avg_hd": 0.0, "yearly": {}, "trades_out": []}

    eq = 100000.0
    peak = eq
    mdd = 0.0
    open_pos = []
    closed = []
    trades_out = []  # for tri-system merging if needed
    yr_eq_start, yr_eq_end, yr_peak = {}, {}, {}
    yr_mdd = defaultdict(float)
    yr_n = defaultdict(int)
    braked = False
    loss_streak = 0

    all_days = sorted(set(by_buy_day.keys()) | sell_days)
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
                if pos[2] <= 0:
                    loss_streak += 1
                else:
                    loss_streak = 0
            else:
                still_open.append(pos)
        open_pos = still_open

        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd:
            mdd = dd
        if brake == "dd4_half":
            if dd >= 4.0: braked = True
            elif dd <= 1.5: braked = False
        elif brake == "dd6_half":
            if dd >= 6.0: braked = True
            elif dd <= 2.0: braked = False
        elif brake == "streak2":
            braked = (loss_streak >= 2)

        if eq > yr_peak[yr]:
            yr_peak[yr] = eq
        ydd = (yr_peak[yr] - eq) / yr_peak[yr] * 100.0 if yr_peak[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        yr_eq_end[yr] = eq

        day_items = by_buy_day.get(d)
        if not day_items:
            continue
        e0 = day_items[0][0]
        sd0 = e0[0]
        sh_a20, sh_a60, mkt_frz = e0[12], e0[13], e0[14]
        br_up, br_dt = br_map.get(sd0, (0.50, 0))
        br_ok = (br_up >= 0.30 and br_dt < 20)

        eff_slots = max_slots
        if gate == "sh20":
            eff_slots = max_slots if sh_a20 == 1 else 0
        elif gate == "sh20_60":
            eff_slots = max_slots if (sh_a20 == 1 and sh_a60 == 1) else 0
        elif gate == "sh20_nofrz":
            eff_slots = max_slots if (sh_a20 == 1 and mkt_frz == 0) else 0
        elif gate == "sh20_br":
            eff_slots = max_slots if (sh_a20 == 1 and br_ok) else 0
        elif gate == "sh60_half":
            eff_slots = max_slots if sh_a60 == 1 else 1
        elif gate == "sh20_half60":
            eff_slots = max_slots if (sh_a20 == 1 and sh_a60 == 1) else (1 if sh_a20 == 1 else 0)
        if eff_slots <= 0:
            continue

        ranked = sorted(day_items, key=lambda x: (-_rank_key_m6(x[0], rank_mode)[0], -_rank_key_m6(x[0], rank_mode)[1], x[0][2]))
        held_codes = {p[4] for p in open_pos}
        w_eff = slot_w * (0.5 if braked else 1.0)
        for e, ex in ranked:
            if len(open_pos) >= eff_slots:
                break
            if e[2] in held_codes:
                continue
            alloc = eq * w_eff
            r_net = float(ex[0]) - extra_slip
            open_pos.append((ex[2], alloc, r_net, int(ex[1]), e[2]))
            held_codes.add(e[2])
            trades_out.append([d, ex[2], float(ex[0]), int(ex[1]), e[2], 60.0 + e[3] * 0.1, "S3"])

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
        "yearly": yearly, "trades_out": trades_out,
    }


def _sim_tri_system(
    s1_evs, s2_evs, s3_evs,
    max_slots: int = 3, w_s12: float = 0.45, w_s3: float = 0.25,
    s3_max_slots: int = 2, extra_slip: float = 0.0, years_span: float = 5.9,
    dd_brake_pct: float = 0.0,
):
    """
    三系统统一资金池优先级调度（严格零杠杆，总占用永不超100%）：
      优先级: S1(四核波段) > S2(首板狙击) > S3(M6超短闲资增强)
      单票权重: S1/S2 用 w_s12, S3 用 w_s3（且 S3 同时在持不超过 s3_max_slots）
    """
    all_evs = list(s1_evs) + list(s2_evs) + list(s3_evs)
    if not all_evs:
        return {"n": 0, "n1": 0, "n2": 0, "n3": 0, "tot_ret": 0.0, "end_eq": 100000.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "avg_hd": 0.0, "yearly": {}}

    by_day = defaultdict(list)
    sell_days = set()
    for t in all_evs:
        by_day[t[0]].append(t)
        sell_days.add(t[1])

    eq = 100000.0
    peak = eq
    mdd = 0.0
    open_pos = []  # (sell_d, alloc, ret, hd, code, sys_tag, w_used)
    closed = []
    cnt_sys = {"S1": 0, "S2": 0, "S3": 0}
    yr_eq_start, yr_eq_end, yr_peak = {}, {}, {}
    yr_mdd = defaultdict(float)
    yr_n = defaultdict(int)
    braked = False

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
                cnt_sys[pos[5]] += 1
                yr_n[yr] += 1
            else:
                still_open.append(pos)
        open_pos = still_open

        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd:
            mdd = dd
        if dd_brake_pct > 0:
            if dd >= dd_brake_pct: braked = True
            elif dd <= dd_brake_pct * 0.35: braked = False

        if eq > yr_peak[yr]:
            yr_peak[yr] = eq
        ydd = (yr_peak[yr] - eq) / yr_peak[yr] * 100.0 if yr_peak[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        yr_eq_end[yr] = eq

        cands = sorted(by_day.get(d, []), key=lambda x: (-float(x[5]), x[4]))
        held_codes = {p[4] for p in open_pos}
        used_w = sum(p[6] for p in open_pos)
        cur_s3 = sum(1 for p in open_pos if p[5] == "S3")

        for t in cands:
            if len(open_pos) >= max_slots:
                break
            sys_t = t[6]
            if t[4] in held_codes:
                continue
            if sys_t == "S3" and cur_s3 >= s3_max_slots:
                continue
            w_req = (w_s3 if sys_t == "S3" else w_s12) * (0.5 if (braked and sys_t == "S3") else 1.0)
            w_avail = max(0.0, 1.0 - used_w)
            if w_avail < 0.12:
                continue
            w_act = min(w_req, w_avail)
            alloc = eq * w_act
            open_pos.append((t[1], alloc, float(t[2]) - extra_slip, int(t[3]), t[4], sys_t, w_act))
            held_codes.add(t[4])
            used_w += w_act
            if sys_t == "S3":
                cur_s3 += 1

    for pos in open_pos:
        eq += pos[1] * (pos[2] / 100.0)
        closed.append((pos[2], pos[3]))
        cnt_sys[pos[5]] += 1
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
        "n": n_tr, "n1": cnt_sys["S1"], "n2": cnt_sys["S2"], "n3": cnt_sys["S3"],
        "tot_ret": round(tot_ret, 1), "end_eq": round(eq, 0),
        "cagr": round(cagr, 1), "mdd": round(mdd, 1),
        "calmar": round((cagr / max(mdd, 0.5)) if cagr > 0 else 0.0, 2),
        "win": round(wins / max(n_tr, 1) * 100.0, 1), "pf": round(min(pf, 9.99), 2),
        "avg_hd": round(sum(h for _, h in closed) / max(n_tr, 1), 1),
        "yearly": yearly,
    }


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    all_s1, all_s2, all_m6, br_tot = [], [], [], {}
    st_tot = st_ok = total_bars = 0
    max_elapsed = 0.0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_tot += int(d.get("stocks_total") or 0)
        st_ok += int(d.get("stocks_ok") or 0)
        total_bars += int(d.get("bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed") or 0.0))
        all_s1.extend(d.get("s1_events") or [])
        all_s2.extend(d.get("s2_events") or [])
        all_m6.extend(d.get("m6_events") or [])
        for dk, tv in (d.get("daily_br") or {}).items():
            prev = br_tot.get(dk)
            if prev is None: br_tot[dk] = [tv[0], tv[1], tv[2], tv[3]]
            else: prev[0] += tv[0]; prev[1] += tv[1]; prev[2] += tv[2]; prev[3] += tv[3]

    br_map = {dk: (tv[1] / tv[0], tv[3]) for dk, tv in br_tot.items() if tv[0] > 0}
    now_bj = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")

    lines = []
    lines.append("=" * 164)
    lines.append(f"⚡ V24.5 「第三套 M6 超短引擎极限降回撤专项打磨 × 三系统合体(四核+首板+M6超短) 6年零水分总决战」({now_bj})")
    lines.append("=" * 164)
    lines.append(f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {total_bars:,} 根 | S1四核零水分事件: {len(all_s1):,} | S2首板零水分事件: {len(all_s2):,} | M6超短池: {len(all_m6):,} | 最慢分片: {max_elapsed:.1f}s")
    lines.append(f"绝对零水分铁律: 全三套系统均100%剔除事后补买偏差 · 双边扣{FEE_SLIP_PCT:.2f}%费滑 · 限价单未触即弃 · 流动性>=3000万 · 涨跌停真实成交")
    lines.append("")

    # ==================== 【表1】群体共振家数门槛(K=1/2/3/5/8/12) × 4套排榜算法 降回撤矩阵 ====================
    lines.append("【表1】手术刀①+②：群体错杀共振家数门槛(K) × 4套排榜算法 降回撤扫描（M6>=80 · T0尾盘×U_SUP5 · 3仓33% · 上证20线闸）")
    lines.append("-" * 164)
    lines.append(f"  {'群体门槛K':<10s} {'排榜算法':<16s} | {'6年总收益':>9s} {'年化%':>7s} {'最大回撤':>8s} {'卡玛':>6s} | {'笔数':>5s} {'胜率%':>6s} {'PF':>5s} {'均持':>5s} | {'熊(21~23)':>10s} {'牛(24~26)':>10s} | {'0.40%压测':>9s}")
    rank_names = [("R_SCORE", "原分数+盈亏比"), ("R_STABLE", "企稳优先(反飞刀)"), ("R_BOUNCE", "止跌收阳优先"), ("R_LIQ_SAFE", "中大盘稳健优先")]
    t1_best = []
    for k_cl in (1, 2, 3, 5, 8, 12):
        for r_key, r_cn in rank_names:
            ac = _sim_m6_account(all_m6, br_map, 80, False, 15, 0, True, k_cl, r_key, 3, 0.333, "sh20", "none", 0.0)
            ac_st = _sim_m6_account(all_m6, br_map, 80, False, 15, 0, True, k_cl, r_key, 3, 0.333, "sh20", "none", 0.15)
            ac_b = _sim_m6_account(all_m6, br_map, 80, False, 15, 0, True, k_cl, r_key, 3, 0.333, "sh20", "none", 0.0, "", "2024-01-01", 3.0)
            ac_u = _sim_m6_account(all_m6, br_map, 80, False, 15, 0, True, k_cl, r_key, 3, 0.333, "sh20", "none", 0.0, "2024-01-01", "", 2.9)
            lines.append(
                f"  K>={k_cl:<7d} {r_cn:<16s} | {ac['tot_ret']:+8.1f}% {ac['cagr']:+6.1f}% -{ac['mdd']:6.1f}% {ac['calmar']:6.2f} | "
                f"{ac['n']:5d} {ac['win']:5.1f}% {ac['pf']:5.2f} {ac['avg_hd']:4.1f}d | {ac_b['tot_ret']:+9.1f}% {ac_u['tot_ret']:+9.1f}% | {ac_st['tot_ret']:+8.1f}%"
            )
            t1_best.append((ac["calmar"], k_cl, r_key, r_cn, ac))
    lines.append("")

    # 自动抓出表1最佳 (K, rank) 作为表2测试基准
    t1_best.sort(key=lambda x: -x[0])
    best_k, best_rk, best_rcn = t1_best[0][1], t1_best[0][2], t1_best[0][3]

    # ==================== 【表2】4套超短降回撤退出 × 3套100%零水分买法赛马 ====================
    lines.append(f"【表2】手术刀③：4套极限风控退出 × 3套零水分真买法赛马（基于表1卡玛最优 K>={best_k} · {best_rcn} · 3仓 · 上证20线闸）")
    lines.append("-" * 164)
    lines.append(f"  {'买法':<14s} {'超短退出规则':<22s} | {'6年总收益':>9s} {'年化%':>7s} {'最大回撤':>8s} {'卡玛':>6s} | {'笔数':>5s} {'胜率%':>6s} {'PF':>5s} {'均持':>5s} | {'熊(21~23)':>10s} {'牛(24~26)':>10s} | {'0.40%压测':>9s}")
    buy_specs = [(15, True, "T0尾盘直买"), (16, False, "T1开盘直买"), (17, False, "T1严限-1%单")]
    exit_specs = [(0, "U_SUP5(标杆5日-3.5%)"), (1, "U_SUP4_TIGHT(4日-3.0%)"), (2, "U_SUP5_SPLIT(+3.5卖半)"), (3, "U_SUP5_TRAIL(+6%追踪)")]
    t2_best = []
    for b_slot, is_t0, b_cn in buy_specs:
        for e_idx, e_cn in exit_specs:
            ac = _sim_m6_account(all_m6, br_map, 80, False, b_slot, e_idx, is_t0, best_k, best_rk, 3, 0.333, "sh20", "none", 0.0)
            ac_st = _sim_m6_account(all_m6, br_map, 80, False, b_slot, e_idx, is_t0, best_k, best_rk, 3, 0.333, "sh20", "none", 0.15)
            ac_b = _sim_m6_account(all_m6, br_map, 80, False, b_slot, e_idx, is_t0, best_k, best_rk, 3, 0.333, "sh20", "none", 0.0, "", "2024-01-01", 3.0)
            ac_u = _sim_m6_account(all_m6, br_map, 80, False, b_slot, e_idx, is_t0, best_k, best_rk, 3, 0.333, "sh20", "none", 0.0, "2024-01-01", "", 2.9)
            lines.append(
                f"  {b_cn:<14s} {e_cn:<22s} | {ac['tot_ret']:+8.1f}% {ac['cagr']:+6.1f}% -{ac['mdd']:6.1f}% {ac['calmar']:6.2f} | "
                f"{ac['n']:5d} {ac['win']:5.1f}% {ac['pf']:5.2f} {ac['avg_hd']:4.1f}d | {ac_b['tot_ret']:+9.1f}% {ac_u['tot_ret']:+9.1f}% | {ac_st['tot_ret']:+8.1f}%"
            )
            t2_best.append((ac["calmar"], b_slot, is_t0, b_cn, e_idx, e_cn, ac))
    lines.append("")

    # ==================== 【表3】手术刀④：仓位几何学 × 风控闸 × 动态刹车 24 路极限低回撤决战 ====================
    lines.append("【表3】手术刀④：第三套 M6 超短「仓位 × 共振门槛 × 市场闸 × 账户刹车」24 路极限降回撤总决战（冲击 回撤<10~12% + 卡玛>1.8！）")
    lines.append("-" * 164)
    # 同时纳入 T0尾盘×U_SUP5 / T0尾盘×U_SUP5_SPLIT / T0尾盘×U_SUP5_TRAIL / T1严限-1%×U_SUP5 等多维组合
    grid_24 = [
        ("01·基准对照: M6>=80 K>=1 原排榜 T0×SUP5 [3仓33%·20线]",              80, False, 15, 0, True,  1, "R_SCORE",    3, 0.333, "sh20",        "none"),
        ("02·共振K>=3 原排榜 T0×SUP5 [3仓33%·20线]",                          80, False, 15, 0, True,  3, "R_SCORE",    3, 0.333, "sh20",        "none"),
        ("03·共振K>=5 原排榜 T0×SUP5 [3仓33%·20线]",                          80, False, 15, 0, True,  5, "R_SCORE",    3, 0.333, "sh20",        "none"),
        ("04·共振K>=8 原排榜 T0×SUP5 [3仓33%·20线]",                          80, False, 15, 0, True,  8, "R_SCORE",    3, 0.333, "sh20",        "none"),
        ("05·共振K>=5 企稳排榜 T0×SUP5 [3仓33%·20线]",                        80, False, 15, 0, True,  5, "R_STABLE",   3, 0.333, "sh20",        "none"),
        ("06·共振K>=5 止跌排榜 T0×SUP5 [3仓33%·20线]",                        80, False, 15, 0, True,  5, "R_BOUNCE",   3, 0.333, "sh20",        "none"),
        ("07·共振K>=5 中大盘稳健 T0×SUP5 [3仓33%·20线]",                      80, False, 15, 0, True,  5, "R_LIQ_SAFE", 3, 0.333, "sh20",        "none"),
        ("08·共振K>=3 原排榜 T0×SUP5 [4仓25%分散·20线]",                      80, False, 15, 0, True,  3, "R_SCORE",    4, 0.250, "sh20",        "none"),
        ("09·共振K>=5 原排榜 T0×SUP5 [4仓25%分散·20线]",                      80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20",        "none"),
        ("10·共振K>=5 原排榜 T0×SUP5 [5仓20%轻分散·20线]",                    80, False, 15, 0, True,  5, "R_SCORE",    5, 0.200, "sh20",        "none"),
        ("11·共振K>=5 原排榜 T0×SUP5 [3仓20%控总仓60%·20线]",                 80, False, 15, 0, True,  5, "R_SCORE",    3, 0.200, "sh20",        "none"),
        ("12·共振K>=5 原排榜 T0×SUP5 [4仓25%·20+60双线闸]",                   80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20_60",     "none"),
        ("13·共振K>=5 原排榜 T0×SUP5 [4仓25%·20线+破60降1仓]",                80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20_half60", "none"),
        ("14·共振K>=5 原排榜 T0×SUP5 [4仓25%·20线+不冰点]",                   80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20_nofrz",  "none"),
        ("15·共振K>=5 原排榜 T0×SUP5 [4仓25%·20线+广度护盾]",                 80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20_br",     "none"),
        ("16·共振K>=5 原排榜 T0×SUP5 [4仓25%·20线+回撤4%半仓刹]",             80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20",        "dd4_half"),
        ("17·共振K>=5 原排榜 T0×SUP5 [4仓25%·20线+连亏2笔半仓刹]",            80, False, 15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20",        "streak2"),
        ("18·共振K>=5 原排榜 T0×U_SUP4极紧(-3%/4日) [4仓25%·20线]",           80, False, 15, 1, True,  5, "R_SCORE",    4, 0.250, "sh20",        "none"),
        ("19·共振K>=5 原排榜 T0×U_SUP5卖半锁利 [4仓25%·20线]",                80, False, 15, 2, True,  5, "R_SCORE",    4, 0.250, "sh20",        "none"),
        ("20·共振K>=5 原排榜 T0×U_SUP5移动追踪 [4仓25%·20线]",                80, False, 15, 3, True,  5, "R_SCORE",    4, 0.250, "sh20",        "none"),
        ("21·共振K>=5 企稳排榜 T0×SUP5 [4仓25%·20线+回撤4%刹]",               80, False, 15, 0, True,  5, "R_STABLE",   4, 0.250, "sh20",        "dd4_half"),
        ("22·共振K>=5 原排榜 T1严限-1%×SUP5 [4仓25%·20线+回撤4%刹]",          80, False, 17, 0, False, 5, "R_SCORE",    4, 0.250, "sh20",        "dd4_half"),
        ("23·M6>=78扩池 K>=8 原排榜 T0×SUP5 [4仓25%·20线+回撤4%刹]",          78, False, 15, 0, True,  8, "R_SCORE",    4, 0.250, "sh20",        "dd4_half"),
        ("24·打假对照(无今日财务!): K>=5 T0×SUP5 [4仓25%·20线+回撤4%刹]",     80, True,  15, 0, True,  5, "R_SCORE",    4, 0.250, "sh20",        "dd4_half"),
    ]

    t3_results = []
    for cfg in grid_24:
        lbl, msc, nf, bsl, eix, t0f, kcl, rk, sl, sw, gm, brk = cfg
        ac = _sim_m6_account(all_m6, br_map, msc, nf, bsl, eix, t0f, kcl, rk, sl, sw, gm, brk, 0.0)
        ac_st = _sim_m6_account(all_m6, br_map, msc, nf, bsl, eix, t0f, kcl, rk, sl, sw, gm, brk, 0.15)
        ac_b = _sim_m6_account(all_m6, br_map, msc, nf, bsl, eix, t0f, kcl, rk, sl, sw, gm, brk, 0.0, "", "2024-01-01", 3.0)
        ac_u = _sim_m6_account(all_m6, br_map, msc, nf, bsl, eix, t0f, kcl, rk, sl, sw, gm, brk, 0.0, "2024-01-01", "", 2.9)
        lines.append(f"  {lbl}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | {ac['n']:3d}笔 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f} 均持:{ac['avg_hd']:.1f}d"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{ac_b['tot_ret']:+6.1f}%(回撤-{ac_b['mdd']:4.1f}%/PF{ac_b['pf']:.2f}) | 牛(24~26):{ac_u['tot_ret']:+6.1f}%(回撤-{ac_u['mdd']:4.1f}%/PF{ac_u['pf']:.2f}) | 0.40%压测:{ac_st['tot_ret']:+6.1f}%(PF{ac_st['pf']:.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"      逐年明细: {yr_s}")
        t3_results.append((cfg, ac, ac_st, ac_b, ac_u))
    lines.append("")

    # ==================== 【表4】严格 Walk-Forward 样本外盲测（2021~2023选Top3卡玛 → 冻结 → 2024~2026盲测） ====================
    lines.append("【表4】严格 Walk-Forward 样本外盲测（仅用 2021~2023 熊市卡玛排 Top 3 → 冻结参数 → 看 2024~2026 牛市盲测成绩）")
    lines.append("-" * 164)
    wf_cands = [x for x in t3_results if not x[0][2] and x[3]["n"] >= 30]
    wf_cands.sort(key=lambda x: -x[3]["calmar"])
    for rank_i, (cfg, ac, ac_st, ac_b, ac_u) in enumerate(wf_cands[:3], 1):
        lines.append(
            f"  WF#{rank_i} {cfg[0]:<54s} | 21~23训练: {ac_b['tot_ret']:+6.1f}%(回撤-{ac_b['mdd']:4.1f}% 卡玛{ac_b['calmar']:4.2f}) → 24~26盲测: {ac_u['tot_ret']:+6.1f}%(回撤-{ac_u['mdd']:4.1f}% 卡玛{ac_u['calmar']:4.2f} PF{ac_u['pf']:.2f}) | 6年:{ac['tot_ret']:+6.1f}%"
        )
    lines.append("")

    # 挑出实盘最强低回撤 S3 候选交易流（排除无财务对照组，按熊牛双正优先 + 卡玛最高）
    real_cands = [x for x in t3_results if (not x[0][2]) and x[3]["tot_ret"] > 0 and x[4]["tot_ret"] > 0]
    if not real_cands:
        real_cands = [x for x in t3_results if not x[0][2]]
    champ_cal = max(real_cands, key=lambda x: x[1]["calmar"])
    champ_ret = max(real_cands, key=lambda x: x[1]["tot_ret"])
    s3_champ_trades = champ_cal[1]["trades_out"]
    s3_ret_trades = champ_ret[1]["trades_out"]

    # ==================== 【表5】🏆 终极三系统合体 ¥100,000 6 年零水分大决战 ====================
    lines.append("【表5】🏆 终极三系统合体 ¥100,000 6 年绝对零水分大决战（S1四核零水分 + S2首板零水分 + S3第三套M6低回撤超短）")
    lines.append("-" * 164)
    lines.append(f"  * 本表 S3(卡玛王) 采用: {champ_cal[0][0]}")
    lines.append(f"  * 本表 S3(收益王) 采用: {champ_ret[0][0]}")
    tri_specs = [
        ("01·纯第一套: V23.0四核(严格零水分开盘买) [2槽·单45%]",            all_s1, [],     [],             2, 0.45, 0.00, 0, 0.0),
        ("02·纯第二套: V23.0首板双精锐(严格零水分开盘买) [2槽·单45%]",      [],     all_s2, [],             2, 0.45, 0.00, 0, 0.0),
        ("03·现行双系统合体(S1+S2 · 严格零水分) [2槽·单45%]",               all_s1, all_s2, [],             2, 0.45, 0.00, 0, 0.0),
        ("04·现行双系统合体(S1+S2 · 严格零水分) [3槽·单33%]",               all_s1, all_s2, [],             3, 0.33, 0.00, 0, 0.0),
        ("05·纯第三套: M6低回撤卡玛王(独立运行)",                            [],     [],     s3_champ_trades,4, 0.25, 0.25, 4, 0.0),
        ("06·👑三系统合体A(保守极低回撤): S1+S2(35%) + S3卡玛王闲资补位(15%×2)", all_s1, all_s2, s3_champ_trades, 4, 0.35, 0.15, 2, 0.0),
        ("07·👑三系统合体B(黄金均衡): S1+S2(40%) + S3卡玛王闲资补位(20%×2)",     all_s1, all_s2, s3_champ_trades, 4, 0.40, 0.20, 2, 0.0),
        ("08·👑三系统合体C(黄金均衡+回撤5%刹S3): S1+S2(40%) + S3卡玛王(20%×2)",  all_s1, all_s2, s3_champ_trades, 4, 0.40, 0.20, 2, 5.0),
        ("09·👑三系统合体D(进攻高复利): S1+S2(40%) + S3卡玛王(25%×3)",           all_s1, all_s2, s3_champ_trades, 4, 0.40, 0.25, 3, 0.0),
        ("10·👑三系统合体E(收益王增强): S1+S2(40%) + S3收益王(20%×2·回撤5%刹)",  all_s1, all_s2, s3_ret_trades,   4, 0.40, 0.20, 2, 5.0),
        ("11·👑三系统合体F(全火力): S1+S2(45%) + S3收益王(25%×3)",               all_s1, all_s2, s3_ret_trades,   4, 0.45, 0.25, 3, 0.0),
    ]
    tri_summ = []
    for lbl, e1, e2, e3, msl, w12, w3, s3m, ddb in tri_specs:
        ac = _sim_tri_system(e1, e2, e3, msl, w12, w3, s3m, 0.0, 5.9, ddb)
        ac_st = _sim_tri_system(e1, e2, e3, msl, w12, w3, s3m, 0.15, 5.9, ddb)
        lines.append(f"  {lbl}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | 共{ac['n']:3d}笔(S1:{ac['n1']}/S2:{ac['n2']}/S3:{ac['n3']}) 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f}"
        )
        lines.append(
            f"    ▶ [0.40%压测] 6年:{ac_st['tot_ret']:+6.1f}% (年化{ac_st['cagr']:+5.1f}% / 回撤-{ac_st['mdd']:4.1f}% / 卡玛{ac_st['calmar']:4.2f} / PF{ac_st['pf']:.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"      逐年明细: {yr_s}")
        tri_summ.append((lbl, ac, ac_st))
    lines.append("=" * 164)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    best_tri_cal = max(tri_summ[5:], key=lambda x: x[1]["calmar"])
    best_tri_ret = max(tri_summ[5:], key=lambda x: x[1]["tot_ret"])
    s_lines = [
        f"## ⚡ V24.5 第三套超短极限降回撤 × 三系统合体 6 年零水分总决战完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | S1四核: **{len(all_s1)}** | S2首板: **{len(all_s2)}** | M6超短池: **{len(all_m6)}** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 🛡️ 第三套独立卡玛王: **{champ_cal[0][0]}** -> 6年 **{champ_cal[1]['tot_ret']:+.1f}%** (年化 {champ_cal[1]['cagr']:+.1f}%, 回撤 **-{champ_cal[1]['mdd']:.1f}%**, 卡玛 **{champ_cal[1]['calmar']:.2f}**, 0.40%压测 **{champ_cal[2]['tot_ret']:+.1f}%**)",
        f"- 👑 三系统合体卡玛王: **{best_tri_cal[0]}** -> 6年 **{best_tri_cal[1]['tot_ret']:+.1f}%** (回撤 **-{best_tri_cal[1]['mdd']:.1f}%**, 卡玛 **{best_tri_cal[1]['calmar']:.2f}**, 0.40%压测 **{best_tri_cal[2]['tot_ret']:+.1f}%**)",
        f"- 💰 三系统合体收益王: **{best_tri_ret[0]}** -> 6年 **{best_tri_ret[1]['tot_ret']:+.1f}%** (回撤 -{best_tri_ret[1]['mdd']:.1f}%, 卡玛 {best_tri_ret[1]['calmar']:.2f}, 0.40%压测 **{best_tri_ret[2]['tot_ret']:+.1f}%**)",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可进行终审与打磨！",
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