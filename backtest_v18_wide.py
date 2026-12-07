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
# V24.3 「🩺 一键诊股」终极融合定版总决赛（M3+M4合体打磨 × 表3毫米阈值 × 去死水去扎堆 × 降回撤大盘闸 × 买带卖法终选）
#   Part 1: 4 套融合候选模型 1 对 1 决战（M3_V242账户王 vs M4_V242共振王 vs M5_FUSION合体版 vs M6_ELITE去死水细化版）
#           核心目标: 5日IC冲新高 + 10分/5分全单调递升 + 消除85分扎堆（精确区分真王牌）
#   Part 2: 2026年 & 熊市回撤专项排雷（诊断为何2026回撤，测试大盘20日/60日风控闸与止盈锁利对回撤的压缩效果）
#   Part 3: 最优买卖点终极对决（B_DIP[-1,+1] vs B_DIP2[-2,+1] × S_SUP_RES vs S_SUP_LOCK[+5%抬保本] vs S_SUP_12D）
#   Part 4: ¥100,000 3仓/2仓 6年全真复利总决赛（2021~2026逐年明细 + 0.40%极限滑点压测 + 严格Walk-Forward）
#   Part 5: 冠军模型 5 分步长精确校准表（直接冻结上线新阈值：过关/良好/一般/偏弱 + 前后端 1:1 统一公式）
# 零水分铁律: chip_lookback=全长真6年 · 严格零未来函数 · 流动性>=3000万 · 双边0.25%费滑 · 次日一字板严剔 · 跌停顺延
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


# ==================== V24.3 「一键诊股」终极融合定版总决赛引擎 ====================

MODELS = [
    ("M3_V242",   "上轮账户王·M3真筹码(+296%)"),
    ("M4_V242",   "上轮共振王·M4非线性交互"),
    ("M5_FUSION", "V24.3-M5·M3×M4合体+表3毫米阈值"),
    ("M6_ELITE",  "V24.3-M6·M5+去死水弹性+防扎堆"),
]
NMOD = len(MODELS)
MOD_KEYS = [x[0] for x in MODELS]

SCORE_BUCKETS_10 = ["<40", "40~49", "50~59", "60~69", "70~79", "80~85"]
SCORE_BUCKETS_5  = ["<40", "40~44", "45~49", "50~54", "55~59", "60~64", "65~69", "70~74", "75~79", "80~85"]

BUY_MODES  = ["B_DIP", "B_DIP2"]
SELL_MODES = ["S_SUP_RES", "S_SUP_LOCK", "S_SUP_12D"]

TRADE_GROUPS = [
    "M3_GE70", "M4_GE75",
    "M5_GE70", "M5_GE75", "M5_GE80",
    "M6_GE70", "M6_GE75", "M6_GE80",
    "LIQ_BASE",
]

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
    """严格因果计算第一强压(first_res)与第一硬支撑(first_sup)"""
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
    if pk > ci * 1.015:
        res_cands.append(pk)
    if m60 > ci * 1.015:
        res_cands.append(m60)
    if hi20 > ci * 1.02:
        res_cands.append(hi20)
    if hi60 > ci * 1.025:
        res_cands.append(hi60)
    first_res = min(res_cands) if res_cands else ci * 1.12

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


def _sim_sup_res_variants(O, H, L, C, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float, max_days: int = 10, lock_be: bool = False):
    """
    S_SUP_RES (max_days=10, lock_be=False): 破真支撑*0.975(或-4.5%)止损 / 触第一强压*0.99止盈 / 红牌离场 / 最长10日
    S_SUP_LOCK(max_days=10, lock_be=True) : 在S_SUP_RES基础上，盘中浮盈>=+4.5%立即将止损抬至成本+0.5%保本锁利
    S_SUP_12D (max_days=12, lock_be=True) : 放宽持有上限至12日 + 浮盈>=+4.5%抬保本
    """
    n = len(C)
    if buy_idx >= n or entry <= 0:
        return 0.0, 0, dates[-1]
    cur_stop = max(first_sup * 0.975, entry * 0.955)
    tp_px = max(first_res * 0.99, entry * 1.035)
    end_k = min(n - 1, buy_idx + max_days)
    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            return round((ok / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx, dates[k]
        if lk <= cur_stop and not is_zt:
            if _is_close_dt(C, L, k):
                continue
            return round((cur_stop / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx, dates[k]
        if hk >= tp_px and not is_zt:
            sp = ok if ok >= tp_px else tp_px
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx, dates[k]
        if lock_be and hk >= entry * 1.045:
            cur_stop = max(cur_stop, entry * 1.005)
        if bad_e1[k] and not is_zt:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx, dates[sk]
    sp, sk = _resolve_sellable_close(O, H, L, C, end_k)
    return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx, dates[sk]


# ==================== V24.3 4 套融合定版模型精确打分（85分验前底分，老王15分独立） ====================
def _score_v243_models(
    pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v, sup_v,
    wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
    stall_flag, is_loss, has_risk, bad_red_now
):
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
    b0_low = (pos250 <= 55.0 and dev_pk <= 10.0)
    b1_light = (ov_v <= 15.0 and rr_space >= 1.4)

    # ---------- 1) M3_V242: 上轮账户王(+296% · 熊+88%/牛+85%) ----------
    m3_d1 = (11 if gain60 <= -10.0 else (9 if gain60 <= 18.0 else (4 if gain60 <= 35.0 else 0)))
    m3_d1 += (8 if pos250 <= 35.0 else (6 if pos250 <= 55.0 else (2 if pos250 <= 72.0 else 0)))
    m3_d1 += (4 if dev_pk <= 8.0 else (1 if dev_pk < 16.0 else 0))
    m3_d2 = (12 if ov_v <= 15.0 else (6 if ov_v <= 22.0 else 0))
    m3_d2 += (10 if rr_space >= 2.0 else (7 if rr_space >= 1.4 else (3 if rr_space >= 0.9 else 0)))
    m3_chip = (8 if (15.0 <= win_v <= 65.0) else (6 if win_v < 15.0 else (2 if win_v < 85.0 else 0)))
    m3_chip += (3 if scr_v <= 15.5 else (2 if scr_v <= 22.0 else 1))
    m3_chip += (3 if sup_v >= 25.0 else 1)
    m3_d3 = (10 if (b0_low and b1_light) else (4 if (b0_low or b1_light) else 0)) + (5 if (lcnt < 6) else 0)
    m3_d4 = (0 if stall_flag == 1 else 6) + (0 if (is_loss or has_risk) else 5)
    m3 = max(5, min(85, m3_d1 + m3_d2 + m3_chip + m3_d3 + m3_d4))
    if has_double_toxic or is_win_dump:
        m3 = min(m3, 42)
    if is_loss or has_risk:
        m3 = min(m3, 35)

    # ---------- 2) M4_V242: 上轮共振王(80~85达+1.262%/PF1.56) ----------
    m4_base = (15 if gain60 <= -10.0 else (12 if gain60 <= 18.0 else (6 if gain60 <= 35.0 else (2 if gain60 < 55.0 else 0))))
    m4_base += (10 if pos250 <= 35.0 else (7 if pos250 <= 55.0 else (3 if pos250 <= 72.0 else 0)))
    m4_base += (12 if ov_v <= 15.0 else (7 if ov_v <= 22.0 else (3 if ov_v < 25.0 else 0)))
    m4_base += (8 if rr_space >= 2.0 else (6 if rr_space >= 1.4 else (3 if rr_space >= 0.9 else 0)))
    if b0_low and b1_light:
        m4_syn = 16 + (6 if (udv10 >= 1.05 and (not is_vr_double) and stall_flag == 0) else (2 if stall_flag == 0 else 0))
        m4_syn += (6 if (lcnt <= 4 and (-5.0 <= rs_excess <= 6.0)) else (3 if lcnt < 6 else 0))
    elif b0_low or b1_light:
        m4_syn = 6 + (3 if (lcnt < 6 and stall_flag == 0) else 0)
    else:
        m4_syn = 0
    m4_sh = (0 if stall_flag == 1 else 6) + (0 if (is_loss or has_risk) else 6)
    m4 = max(5, min(85, m4_base + m4_syn + m4_sh))
    if has_double_toxic:
        m4 = min(m4, 40)
    elif is_far_pk or is_win_dump or stall_flag == 1:
        m4 = min(m4, 52)
    if is_loss or has_risk:
        m4 = min(m4, 35)

    # ---------- 3) M5_FUSION: M3真获利盘 + M4非线性共振 + 表3毫米阈值(压<=10% / 60日<=5% / 年<=35% / 获<=65%) ----------
    # ① 低位防追高 (22分 · 吸收表3 60日<=5% 与 年线<=35% 精细分阶)
    m5_d1 = (11 if gain60 <= -10.0 else (9 if gain60 <= 5.0 else (6 if gain60 <= 20.0 else (3 if gain60 <= 35.0 else 0))))
    m5_d1 += (8 if pos250 <= 35.0 else (6 if pos250 <= 55.0 else (2 if pos250 <= 72.0 else 0)))
    m5_d1 += (3 if dev_pk <= 8.0 else (1 if dev_pk < 16.0 else 0))
    # ② 筹码真空轻压与空间 (25分 · 吸收表3 压<=10% 黄金阶 + 盈亏>=2.0 + 真6年获利盘<=65%)
    m5_d2 = (10 if ov_v <= 10.0 else (7 if ov_v <= 16.0 else (3 if ov_v < 25.0 else 0)))
    m5_d2 += (8 if rr_space >= 2.0 else (5 if rr_space >= 1.4 else (2 if rr_space >= 0.9 else 0)))
    m5_d2 += (7 if win_v <= 45.0 else (5 if win_v <= 65.0 else (2 if win_v < 85.0 else 0)))
    # ③ 非线性核心共振交互 (26分 · 仅低位+轻压双满足才解锁满血阶梯，防虚高！)
    b0_m5 = (pos250 <= 55.0 and dev_pk <= 10.0 and gain60 <= 20.0)
    b1_m5 = (ov_v <= 16.0 and rr_space >= 1.4)
    if b0_m5 and b1_m5:
        m5_syn = 14
        # 超级共振奖励（表3 Top1 核心骨架: 年<=35% & 压<=10% & 盈>=2.0 & 获<=65%）
        if pos250 <= 35.0 and ov_v <= 10.0 and rr_space >= 2.0 and win_v <= 65.0:
            m5_syn += 4
        elif ov_v <= 10.0 and win_v <= 65.0:
            m5_syn += 2
        # 条件量价健康交互 (+4)
        if udv10 >= 1.10 and (not is_vr_double) and stall_flag == 0:
            m5_syn += 4
        elif stall_flag == 0:
            m5_syn += 1
        # 反追高节奏交互 (+4: 非6灯防接盘)
        if lcnt <= 4 and (-5.0 <= rs_excess <= 6.0):
            m5_syn += 4
        elif lcnt < 6:
            m5_syn += 2
    elif b0_m5 or b1_m5:
        m5_syn = 5 + (2 if (lcnt < 6 and stall_flag == 0) else 0)
    else:
        m5_syn = 0
    # ④ 排毒护盾与基本面 (12分)
    m5_sh = (0 if stall_flag == 1 else 6) + (0 if (is_loss or has_risk) else 6)
    m5 = max(5, min(85, m5_d1 + m5_d2 + m5_syn + m5_sh))
    if has_double_toxic:
        m5 = min(m5, 40)
    elif is_far_pk or is_win_dump or stall_flag == 1:
        m5 = min(m5, 50)
    if is_loss or has_risk:
        m5 = min(m5, 35)

    # ---------- 4) M6_ELITE: M5 合体 + 表1真6年SCR去死水弹性(+6分，彻底反转旧版死水误加分!) + 连续精分防85扎堆 ----------
    # ① 低位与超跌弹性 (21分)
    m6_d1 = (10 if gain60 <= -10.0 else (8 if gain60 <= 5.0 else (5 if gain60 <= 20.0 else (2 if gain60 <= 35.0 else 0))))
    m6_d1 += (8 if pos250 <= 35.0 else (5 if pos250 <= 55.0 else (2 if pos250 <= 72.0 else 0)))
    m6_d1 += (3 if dev_pk <= 0.0 else (2 if dev_pk <= 8.0 else (1 if dev_pk < 16.0 else 0)))
    # ② 真6年筹码真空+空间+去死水弹性 (28分)
    # 实证铁律(表1): scr<=10 为横盘死水(-0.053%)给0分；14~18给3分；>18弹性充足给6分！
    m6_d2 = (9 if ov_v <= 10.0 else (6 if ov_v <= 16.0 else (2 if ov_v < 25.0 else 0)))
    m6_d2 += (7 if rr_space >= 2.0 else (4 if rr_space >= 1.4 else (2 if rr_space >= 0.9 else 0)))
    m6_d2 += (6 if win_v <= 45.0 else (4 if win_v <= 65.0 else (1 if win_v < 85.0 else 0)))
    m6_d2 += (6 if scr_v > 18.0 else (4 if scr_v > 14.0 else (2 if scr_v > 10.0 else 0)))
    # ③ 非线性核心共振交互 (24分)
    if b0_m5 and b1_m5:
        m6_syn = 12
        if pos250 <= 35.0 and ov_v <= 10.0 and rr_space >= 2.0 and win_v <= 65.0:
            m6_syn += 4
        elif ov_v <= 10.0 and win_v <= 65.0:
            m6_syn += 2
        if udv10 >= 1.10 and (not is_vr_double) and stall_flag == 0:
            m6_syn += 4
        elif stall_flag == 0:
            m6_syn += 1
        if lcnt <= 4 and (-5.0 <= rs_excess <= 6.0):
            m6_syn += 4
        elif lcnt < 6:
            m6_syn += 2
    elif b0_m5 or b1_m5:
        m6_syn = 4 + (2 if (lcnt < 6 and stall_flag == 0) else 0)
    else:
        m6_syn = 0
    # ④ 排毒护盾与基本面 (12分)
    m6_sh = (0 if stall_flag == 1 else 6) + (0 if (is_loss or has_risk) else 6)
    m6 = max(5, min(85, m6_d1 + m6_d2 + m6_syn + m6_sh))
    if has_double_toxic:
        m6 = min(m6, 40)
    elif is_far_pk or is_win_dump or stall_flag == 1:
        m6 = min(m6, 50)
    if is_loss or has_risk:
        m6 = min(m6, 35)

    return m3, m4, m5, m6


# ==================== 多进程 Worker：V24.3 融合总决赛流式聚合 ====================
_G_CTX = {}


def _init_worker(idx_map, peer_maps, sh_reg, z1000_reg):
    _ensure_heavy_imports()
    _G_CTX["idx_map"] = idx_map
    _G_CTX["peer_maps"] = peer_maps
    _G_CTX["sh_reg"] = sh_reg
    _G_CTX["z1000_reg"] = z1000_reg


def _new_agg_bundle():
    regimes = ("ALL", "BEAR", "BULL")
    mod_b10 = {mk: {rg: [_empty_stat() for _ in range(len(SCORE_BUCKETS_10))] for rg in regimes} for mk in MOD_KEYS}
    mod_b5 = {mk: {rg: [_empty_stat() for _ in range(len(SCORE_BUCKETS_5))] for rg in regimes} for mk in MOD_KEYS}
    mod_ic = {
        rg: {
            "n": 0, "sr5": 0.0, "sr5_2": 0.0, "sr10": 0.0, "sr10_2": 0.0,
            "sx": [0.0] * NMOD, "sx2": [0.0] * NMOD,
            "sxr5": [0.0] * NMOD, "sxr10": [0.0] * NMOD,
        }
        for rg in regimes
    }
    return {
        "n_liq": 0,
        "base_liq": {rg: _empty_stat() for rg in regimes},
        "mod_b10": mod_b10,
        "mod_b5": mod_b5,
        "mod_ic": mod_ic,
        "trade_mat": {
            rg: {g: {f"{bm}_{sm}": [0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0] for bm in BUY_MODES for sm in SELL_MODES} for g in TRADE_GROUPS}
            for rg in regimes
        },
        # 账户明细: [buy_date, sell_date, ret_pct, hd, code, prio, sh_above20, sh_above60]
        "acct": {
            "M3_70_D1_SR": [], "M4_75_D1_SR": [],
            "M5_70_D1_SR": [], "M5_75_D1_SR": [], "M5_80_D1_SR": [],
            "M5_75_D2_SR": [], "M5_75_D2_LK": [], "M5_75_D2_12": [],
            "M6_70_D1_SR": [], "M6_75_D1_SR": [], "M6_80_D1_SR": [],
            "M6_75_D2_SR": [], "M6_75_D2_LK": [], "M6_80_D2_SR": [],
        },
    }


def _merge_agg_into(dst, src):
    dst["n_liq"] += src["n_liq"]
    for rg in ("ALL", "BEAR", "BULL"):
        _merge_stat(dst["base_liq"][rg], src["base_liq"][rg])
        for mk in MOD_KEYS:
            for b in range(len(SCORE_BUCKETS_10)):
                _merge_stat(dst["mod_b10"][mk][rg][b], src["mod_b10"][mk][rg][b])
            for b in range(len(SCORE_BUCKETS_5)):
                _merge_stat(dst["mod_b5"][mk][rg][b], src["mod_b5"][mk][rg][b])
        di, si = dst["mod_ic"][rg], src["mod_ic"][rg]
        di["n"] += si["n"]
        di["sr5"] += si["sr5"]; di["sr5_2"] += si["sr5_2"]
        di["sr10"] += si["sr10"]; di["sr10_2"] += si["sr10_2"]
        for k in range(NMOD):
            di["sx"][k] += si["sx"][k]; di["sx2"][k] += si["sx2"][k]
            di["sxr5"][k] += si["sxr5"][k]; di["sxr10"][k] += si["sxr10"][k]
        for g in TRADE_GROUPS:
            for mk_t in dst["trade_mat"][rg][g]:
                _merge_trade_stat(dst["trade_mat"][rg][g][mk_t], src["trade_mat"][rg][g][mk_t])
    for ak in dst["acct"]:
        dst["acct"][ak].extend(src["acct"][ak])


def _b10_idx(sc_v: int) -> int:
    if sc_v < 40: return 0
    if sc_v < 50: return 1
    if sc_v < 60: return 2
    if sc_v < 70: return 3
    if sc_v < 80: return 4
    return 5


def _b5_idx(sc_v: int) -> int:
    if sc_v < 40: return 0
    if sc_v >= 80: return 9
    return 1 + (sc_v - 40) // 5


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
    c_mod = int(code[-2:]) if (len(code) >= 2 and code[-2:].isdigit()) else 0

    for i in range(65, n - 21):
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
        if sh_idx % 5 != 0:
            continue

        # V24.3 全部严格聚焦于流动性>=3000万真实可交易主板股（彻底剔除僵尸股干扰）
        avg_amt20 = float(avg_amt20_arr[i])
        if avg_amt20 < 3000.0:
            continue

        ci = float(C[i])
        if ci < 2.0 or zt_a[i]:
            continue

        o1, l1 = float(O[i + 1]), float(L[i + 1])
        zt1_px = round(ci * 1.10 + 1e-8, 2)
        if o1 <= 0 or l1 >= zt1_px - 0.005:
            continue

        c3, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 4))
        c5, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 6))
        c10, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 11))
        c20, _ = _resolve_sellable_close(O, H, L, C, min(n - 1, i + 21))
        r3 = (c3 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT
        r5 = (c5 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT
        r10 = (c10 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT
        r20 = (c20 / o1 - 1.0) * 100.0 - FEE_SLIP_PCT

        yr = int(d_str[:4])
        rgs = ("ALL", "BEAR" if yr <= 2023 else "BULL")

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
        up_shd_pct = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
        vr5_20 = (v5_arr[i] / v20_arr[i]) if v20_arr[i] > 0 else 1.0
        vr_today20 = float(vr20_a[i])
        stall_flag = 1 if (ret5d >= 0.0 and max(vr5_20, vr_today20) >= 2.0 and up_shd_pct > 3.0) else 0
        has_risk = bool(v98._has_common_fatal_risk(s, i))
        bad_red_now = bool(bad_e1[i])

        m3, m4, m5, m6 = _score_v243_models(
            pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v, sup_v,
            wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
            stall_flag, is_loss, has_risk, bad_red_now,
        )
        sc_tup = (m3, m4, m5, m6)

        agg["n_liq"] += 1
        for rg in rgs:
            _add_stat(agg["base_liq"][rg], r3, r5, r10, r20)
            mi = agg["mod_ic"][rg]
            mi["n"] += 1
            mi["sr5"] += r5; mi["sr5_2"] += r5 * r5
            mi["sr10"] += r10; mi["sr10_2"] += r10 * r10
            for km, mk in enumerate(MOD_KEYS):
                sv = sc_tup[km]
                _add_stat(agg["mod_b10"][mk][rg][_b10_idx(sv)], r3, r5, r10, r20)
                _add_stat(agg["mod_b5"][mk][rg][_b5_idx(sv)], r3, r5, r10, r20)
                mi["sx"][km] += sv; mi["sx2"][km] += sv * sv
                mi["sxr5"][km] += sv * r5; mi["sxr10"][km] += sv * r10

        hit_groups = []
        if m3 >= 70: hit_groups.append("M3_GE70")
        if m4 >= 75: hit_groups.append("M4_GE75")
        if m5 >= 70: hit_groups.append("M5_GE70")
        if m5 >= 75: hit_groups.append("M5_GE75")
        if m5 >= 80: hit_groups.append("M5_GE80")
        if m6 >= 70: hit_groups.append("M6_GE70")
        if m6 >= 75: hit_groups.append("M6_GE75")
        if m6 >= 80: hit_groups.append("M6_GE80")
        if (i + c_mod) % 5 == 0:
            hit_groups.append("LIQ_BASE")

        if hit_groups:
            op1 = (o1 / ci - 1.0) * 100.0
            fills = {}
            if -1.0 <= op1 <= 1.0:
                dip05 = round(ci * 0.995, 2)
                fills["B_DIP"] = (i + 1, min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1)
            if -2.0 <= op1 <= 1.0:
                dip10 = round(ci * 0.990, 2)
                fills["B_DIP2"] = (i + 1, min(o1, dip10) if (l1 <= dip10 + 1e-4) else o1)

            res_cache = {}
            for bm, (b_idx_day, b_px) in fills.items():
                if b_px <= 0:
                    continue
                res_cache[f"{bm}_S_SUP_RES"]  = _sim_sup_res_variants(O, H, L, C, dates, bad_e1, b_idx_day, b_px, first_sup, first_res, 10, False)
                res_cache[f"{bm}_S_SUP_LOCK"] = _sim_sup_res_variants(O, H, L, C, dates, bad_e1, b_idx_day, b_px, first_sup, first_res, 10, True)
                res_cache[f"{bm}_S_SUP_12D"]  = _sim_sup_res_variants(O, H, L, C, dates, bad_e1, b_idx_day, b_px, first_sup, first_res, 12, True)

            for g in hit_groups:
                for rg in rgs:
                    gmap = agg["trade_mat"][rg][g]
                    for mk_t, (rv, hv, _) in res_cache.items():
                        _add_trade_stat(gmap[mk_t], rv, hv)

            b_dt = dates[i + 1]
            # 精细排序微权重: 主分 + 盈亏比/轻压微调(彻底消灭同分按股票代码随机抓阄！)
            tie_bonus = min(rr_space, 4.0) * 0.05 + max(0.0, 20.0 - ov_v) * 0.01
            if "B_DIP_S_SUP_RES" in res_cache:
                rv, hv, sdt = res_cache["B_DIP_S_SUP_RES"]
                if m3 >= 70: agg["acct"]["M3_70_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m3 + tie_bonus, 3), sh_a20, sh_a60])
                if m4 >= 75: agg["acct"]["M4_75_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m4 + tie_bonus, 3), sh_a20, sh_a60])
                if m5 >= 70: agg["acct"]["M5_70_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m5 + tie_bonus, 3), sh_a20, sh_a60])
                if m5 >= 75: agg["acct"]["M5_75_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m5 + tie_bonus, 3), sh_a20, sh_a60])
                if m5 >= 80: agg["acct"]["M5_80_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m5 + tie_bonus, 3), sh_a20, sh_a60])
                if m6 >= 70: agg["acct"]["M6_70_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m6 + tie_bonus, 3), sh_a20, sh_a60])
                if m6 >= 75: agg["acct"]["M6_75_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m6 + tie_bonus, 3), sh_a20, sh_a60])
                if m6 >= 80: agg["acct"]["M6_80_D1_SR"].append([b_dt, sdt, rv, hv, code, round(m6 + tie_bonus, 3), sh_a20, sh_a60])
            if "B_DIP2_S_SUP_RES" in res_cache:
                rv, hv, sdt = res_cache["B_DIP2_S_SUP_RES"]
                if m5 >= 75: agg["acct"]["M5_75_D2_SR"].append([b_dt, sdt, rv, hv, code, round(m5 + tie_bonus, 3), sh_a20, sh_a60])
                if m6 >= 75: agg["acct"]["M6_75_D2_SR"].append([b_dt, sdt, rv, hv, code, round(m6 + tie_bonus, 3), sh_a20, sh_a60])
                if m6 >= 80: agg["acct"]["M6_80_D2_SR"].append([b_dt, sdt, rv, hv, code, round(m6 + tie_bonus, 3), sh_a20, sh_a60])
            if "B_DIP2_S_SUP_LOCK" in res_cache:
                rv, hv, sdt = res_cache["B_DIP2_S_SUP_LOCK"]
                if m5 >= 75: agg["acct"]["M5_75_D2_LK"].append([b_dt, sdt, rv, hv, code, round(m5 + tie_bonus, 3), sh_a20, sh_a60])
                if m6 >= 75: agg["acct"]["M6_75_D2_LK"].append([b_dt, sdt, rv, hv, code, round(m6 + tie_bonus, 3), sh_a20, sh_a60])
            if "B_DIP2_S_SUP_12D" in res_cache and m5 >= 75:
                rv, hv, sdt = res_cache["B_DIP2_S_SUP_12D"]
                agg["acct"]["M5_75_D2_12"].append([b_dt, sdt, rv, hv, code, round(m5 + tie_bonus, 3), sh_a20, sh_a60])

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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V24.3 一键诊股融合总决赛拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 流动样本={merged['n_liq']} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 数学统计与 V24.3 合并总决赛报告 ====================
def _wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    den = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return round(max(0.0, (center - rad) / den) * 100.0, 1)


def _pearson(n: int, sx: float, sx2: float, sy: float, sy2: float, sxy: float) -> float:
    if n < 10:
        return 0.0
    num = n * sxy - sx * sy
    vx = max(0.0, n * sx2 - sx * sx)
    vy = max(0.0, n * sy2 - sy * sy)
    den = math.sqrt(vx * vy)
    return (num / den) if den > 1e-12 else 0.0


def _fmt_stat_summary(st):
    n = int(st[0])
    if n <= 0:
        return {"n": 0, "w5": 0.0, "w95": 0.0, "a5": 0.0, "pf5": 0.0, "w10": 0.0, "a10": 0.0, "pf10": 0.0, "bl5": 0.0}
    pf5 = (st[4] / abs(st[5])) if st[5] < -1e-6 else (9.99 if st[4] > 0 else 0.0)
    pf10 = (st[9] / abs(st[10])) if st[10] < -1e-6 else (9.99 if st[9] > 0 else 0.0)
    return {
        "n": n, "w5": round(st[1] / n * 100.0, 1), "w95": _wilson_lower_95(int(st[1]), n),
        "a5": round(st[2] / n, 3), "pf5": round(min(pf5, 9.99), 2),
        "w10": round(st[6] / n * 100.0, 1), "a10": round(st[7] / n, 3), "pf10": round(min(pf10, 9.99), 2),
        "bl5": round(st[13] / n * 100.0, 1),
    }


def _fmt_trade_summary(st):
    n = int(st[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "w95": 0.0, "avg": 0.0, "pf": 0.0, "hd": 0.0, "bl": 0.0}
    pf = (st[4] / abs(st[5])) if st[5] < -1e-6 else (9.99 if st[4] > 0 else 0.0)
    return {
        "n": n, "win": round(st[1] / n * 100.0, 1), "w95": _wilson_lower_95(int(st[1]), n),
        "avg": round(st[2] / n, 3), "pf": round(min(pf, 9.99), 2),
        "hd": round(st[6] / n, 1), "bl": round(st[7] / n * 100.0, 1),
    }


def _sim_account_curve(trades, max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.9, gate_mode="none"):
    """
    gate_mode:
      "none"   : 无大盘风控闸（全天候满3槽）
      "sh60"   : 上证站上60日线满3槽，破60日线降半仓(仅1槽防大回撤)
      "sh20"   : 仅上证站上20日线开新仓（破20日线空仓避险）
      "sh60_0" : 仅上证站上60日线开新仓
    """
    if not trades:
        return {"n": 0, "tot_ret": 0.0, "end_eq": 100000.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "win": 0.0, "pf": 0.0, "avg_hd": 0.0, "yearly": {}}
    by_day = defaultdict(list)
    for t in trades:
        by_day[t[0]].append(t)
    eq = 100000.0
    peak = eq
    mdd = 0.0
    open_pos = []
    closed = []
    yr_eq_start, yr_eq_end, yr_peak = {}, {}, {}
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
        if eq > yr_peak[yr]:
            yr_peak[yr] = eq
        ydd = (yr_peak[yr] - eq) / yr_peak[yr] * 100.0 if yr_peak[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        yr_eq_end[yr] = eq

        day_cands = by_day.get(d, [])
        if not day_cands:
            continue
        sh_a20 = int(day_cands[0][6])
        sh_a60 = int(day_cands[0][7])
        eff_slots = max_slots
        if gate_mode == "sh60":
            eff_slots = max_slots if sh_a60 == 1 else 1
        elif gate_mode == "sh20":
            eff_slots = max_slots if sh_a20 == 1 else 0
        elif gate_mode == "sh60_0":
            eff_slots = max_slots if sh_a60 == 1 else 0
        if eff_slots <= 0:
            continue

        cands = sorted(day_cands, key=lambda x: (-float(x[5]), x[4]))
        held_codes = {p[4] for p in open_pos}
        for c_t in cands:
            if len(open_pos) >= eff_slots:
                break
            if c_t[4] in held_codes:
                continue
            alloc = eq * default_w
            open_pos.append((c_t[1], alloc, float(c_t[2]) - extra_slip, int(c_t[3]), c_t[4]))
            held_codes.add(c_t[4])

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
        "yearly": yearly,
    }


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
    bl_all = _fmt_stat_summary(tot_agg["base_liq"]["ALL"])
    bl_bear = _fmt_stat_summary(tot_agg["base_liq"]["BEAR"])
    bl_bull = _fmt_stat_summary(tot_agg["base_liq"]["BULL"])

    lines = []
    lines.append("=" * 158)
    lines.append(f"🩺 V24.3 「一键诊股」终极融合定版总决赛报告（M3×M4合体 · SCR去死水 · 降回撤风控闸 · 买带卖法终选）({now_bj})")
    lines.append("=" * 158)
    lines.append(f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {total_bars:,} 根 | 流动(>=3000万)非重叠截面: {tot_agg['n_liq']:,} 笔 | 最慢分片: {max_elapsed:.1f}s")
    lines.append(f"流动主板基准 (T+1开盘买·扣0.25%费滑): N={bl_all['n']:,} 5日胜{bl_all['w5']:4.1f}% 均{bl_all['a5']:+6.3f}% PF={bl_all['pf5']:4.2f} | 熊{bl_bear['a5']:+6.3f}% / 牛{bl_bull['a5']:+6.3f}%")
    lines.append("")

    # ==================== 【表1】4 套终极模型 1 对 1 总览 + 10分单调性 ====================
    lines.append("【表1】4 套融合模型 1 对 1 总览（流动>=3000万主板 · 5日/10日IC + >=75/80高分表现 + 熊牛双盲）")
    lines.append("-" * 158)
    lines.append(f"  {'模型':<28s} | {'5日IC':>7s} {'10日IC':>7s} {'熊IC5':>7s} {'牛IC5':>7s} | {'>=75分 N':>8s} {'5日胜%':>6s} {'5日均%':>7s} {'PF5':>5s} {'10日均%':>7s} | {'80~85均%':>8s} {'80PF':>5s} | {'单调性'}")
    mi_a, mi_b, mi_u = tot_agg["mod_ic"]["ALL"], tot_agg["mod_ic"]["BEAR"], tot_agg["mod_ic"]["BULL"]
    mod_meta = {}
    for km, (mk, mnm) in enumerate(MODELS):
        ic5 = _pearson(mi_a["n"], mi_a["sx"][km], mi_a["sx2"][km], mi_a["sr5"], mi_a["sr5_2"], mi_a["sxr5"][km])
        ic10 = _pearson(mi_a["n"], mi_a["sx"][km], mi_a["sx2"][km], mi_a["sr10"], mi_a["sr10_2"], mi_a["sxr10"][km])
        ic5_b = _pearson(mi_b["n"], mi_b["sx"][km], mi_b["sx2"][km], mi_b["sr5"], mi_b["sr5_2"], mi_b["sxr5"][km])
        ic5_u = _pearson(mi_u["n"], mi_u["sx"][km], mi_u["sx2"][km], mi_u["sr5"], mi_u["sr5_2"], mi_u["sxr5"][km])
        st75 = _empty_stat()
        _merge_stat(st75, tot_agg["mod_b5"][mk]["ALL"][8])
        _merge_stat(st75, tot_agg["mod_b5"][mk]["ALL"][9])
        s75 = _fmt_stat_summary(st75)
        s80 = _fmt_stat_summary(tot_agg["mod_b5"][mk]["ALL"][9])
        avgs = [_fmt_stat_summary(tot_agg["mod_b10"][mk]["ALL"][bi])["a5"] for bi in range(6) if tot_agg["mod_b10"][mk]["ALL"][bi][0] >= 50]
        mono_up = sum(1 for x in range(1, len(avgs)) if avgs[x] > avgs[x - 1])
        lines.append(
            f"  {mnm:<28s} | {ic5:+7.4f} {ic10:+7.4f} {ic5_b:+7.4f} {ic5_u:+7.4f} | "
            f"{s75['n']:8,d} {s75['w5']:5.1f}% {s75['a5']:+6.2f}% {s75['pf5']:5.2f} {s75['a10']:+6.2f}% | "
            f"{s80['a5']:+7.2f}% {s80['pf5']:5.2f} | {mono_up}/{max(len(avgs)-1,1)}升"
        )
        mod_meta[mk] = (ic5, ic10, s75, s80)
    lines.append("")

    # ==================== 【表1B】M5_FUSION vs M6_ELITE 5 分精细步长全单调校准表 ====================
    lines.append("【表1B】V24.3 两大融合新王「M5_FUSION vs M6_ELITE」5 分步长精细单调校准表（直接定案上线红绿分数线！）")
    lines.append("-" * 158)
    tot_liq = max(tot_agg["n_liq"], 1)
    for mk in ("M5_FUSION", "M6_ELITE"):
        mnm = dict(MODELS)[mk]
        lines.append(f"  ▸ {mnm} ({mk}):")
        lines.append(f"    {'5分档位':<8s} | {'流动N':>8s} {'占比%':>6s} {'5日胜%':>7s} {'5日均%':>8s} {'5日PF':>6s} {'10日均%':>8s} {'大亏%':>6s} | {'熊5日均%':>8s} {'熊PF':>5s} | {'牛5日均%':>8s} {'牛PF':>5s}")
        for bi, bl in enumerate(SCORE_BUCKETS_5):
            sa = _fmt_stat_summary(tot_agg["mod_b5"][mk]["ALL"][bi])
            sb = _fmt_stat_summary(tot_agg["mod_b5"][mk]["BEAR"][bi])
            su = _fmt_stat_summary(tot_agg["mod_b5"][mk]["BULL"][bi])
            lines.append(
                f"    {bl:<8s} | {sa['n']:8,d} {sa['n']/tot_liq*100:5.1f}% {sa['w5']:6.1f}% {sa['a5']:+7.3f}% {sa['pf5']:6.2f} {sa['a10']:+7.3f}% {sa['bl5']:5.1f}% | "
                f"{sb['a5']:+7.3f}% {sb['pf5']:5.2f} | {su['a5']:+7.3f}% {su['pf5']:5.2f}"
            )
    lines.append("")

    # ==================== 【表2】2 买带 × 3 撑压卖法 实盘摩擦矩阵 ====================
    lines.append("【表2】终极买法(B_DIP[-1,+1] vs B_DIP2[-2,+1]) × 3套撑压卖法 实盘摩擦矩阵（扣0.25%费滑 · 流动>=3000万）")
    lines.append("-" * 158)
    lines.append(f"  {'分组':<10s} {'买法×卖法':<20s} | {'全段N':>7s} {'胜率%':>6s} {'W95%':>5s} {'单笔均%':>8s} {'PF':>5s} {'均持':>5s} {'大亏%':>6s} | {'熊均%':>7s} {'熊PF':>5s} | {'牛均%':>7s} {'牛PF':>5s}")
    for g in ("M3_GE70", "M4_GE75", "M5_GE75", "M5_GE80", "M6_GE75", "M6_GE80", "LIQ_BASE"):
        for bm in BUY_MODES:
            for sm in SELL_MODES:
                mk_t = f"{bm}_{sm}"
                ta = _fmt_trade_summary(tot_agg["trade_mat"]["ALL"][g][mk_t])
                tb = _fmt_trade_summary(tot_agg["trade_mat"]["BEAR"][g][mk_t])
                tu = _fmt_trade_summary(tot_agg["trade_mat"]["BULL"][g][mk_t])
                if ta["n"] == 0:
                    continue
                lines.append(
                    f"  {g:<10s} {mk_t:<20s} | {ta['n']:7,d} {ta['win']:5.1f}% {ta['w95']:4.1f}% {ta['avg']:+7.3f}% {ta['pf']:5.2f} {ta['hd']:4.1f}d {ta['bl']:5.1f}% | "
                    f"{tb['avg']:+6.2f}% {tb['pf']:5.2f} | {tu['avg']:+6.2f}% {tu['pf']:5.2f}"
                )
    lines.append("")

    # ==================== 【表3】¥100,000 真实复利账户总决赛（含大盘风控闸降回撤对比 + 0.40%压测 + 逐年明细） ====================
    lines.append("【表3】¥100,000 真实复利账户 6 年总决赛（含精细排榜防扎堆 · 大盘风控闸降回撤对比 · 0.40%极限压测 · 逐年明细）")
    lines.append("-" * 158)
    acct_specs = [
        ("01·上轮账户王·M3(>=70) B_DIP×撑压 [3仓·无闸]",     "M3_70_D1_SR", 3, 0.333, "none"),
        ("02·上轮共振王·M4(>=75) B_DIP×撑压 [3仓·无闸]",     "M4_75_D1_SR", 3, 0.333, "none"),
        ("03·M5合体(>=70) B_DIP×撑压 [3仓·无闸]",           "M5_70_D1_SR", 3, 0.333, "none"),
        ("04·M5合体(>=75) B_DIP×撑压 [3仓·无闸]",           "M5_75_D1_SR", 3, 0.333, "none"),
        ("05·M5合体(>=80) B_DIP×撑压 [3仓·无闸]",           "M5_80_D1_SR", 3, 0.333, "none"),
        ("06·M5合体(>=75) B_DIP2×撑压 [3仓·无闸]",          "M5_75_D2_SR", 3, 0.333, "none"),
        ("07·M5合体(>=75) B_DIP2×撑压保本锁 [3仓·无闸]",    "M5_75_D2_LK", 3, 0.333, "none"),
        ("08·M5合体(>=75) B_DIP2×撑压12日锁 [3仓·无闸]",    "M5_75_D2_12", 3, 0.333, "none"),
        ("09·M5合体(>=75) B_DIP2×撑压 [3仓·破60线降1仓]",   "M5_75_D2_SR", 3, 0.333, "sh60"),
        ("10·M5合体(>=75) B_DIP2×撑压 [3仓·仅60线上开仓]",  "M5_75_D2_SR", 3, 0.333, "sh60_0"),
        ("11·M6去死水(>=70) B_DIP×撑压 [3仓·无闸]",         "M6_70_D1_SR", 3, 0.333, "none"),
        ("12·M6去死水(>=75) B_DIP×撑压 [3仓·无闸]",         "M6_75_D1_SR", 3, 0.333, "none"),
        ("13·M6去死水(>=80) B_DIP×撑压 [3仓·无闸]",         "M6_80_D1_SR", 3, 0.333, "none"),
        ("14·M6去死水(>=75) B_DIP2×撑压 [3仓·无闸]",        "M6_75_D2_SR", 3, 0.333, "none"),
        ("15·M6去死水(>=75) B_DIP2×撑压保本锁 [3仓·无闸]",  "M6_75_D2_LK", 3, 0.333, "none"),
        ("16·M6去死水(>=80) B_DIP2×撑压 [3仓·无闸]",        "M6_80_D2_SR", 3, 0.333, "none"),
        ("17·M6去死水(>=75) B_DIP2×撑压 [3仓·破60线降1仓]", "M6_75_D2_SR", 3, 0.333, "sh60"),
        ("18·M6去死水(>=80) B_DIP2×撑压 [3仓·破60线降1仓]", "M6_80_D2_SR", 3, 0.333, "sh60"),
        ("19·M6去死水(>=75) B_DIP2×撑压 [3仓·仅20线上开仓]","M6_75_D2_SR", 3, 0.333, "sh20"),
    ]
    summ_accts = []
    for lbl, akey, slots, w_slot, gm in acct_specs:
        trs = tot_agg["acct"].get(akey, [])
        ac = _sim_account_curve(trs, max_slots=slots, default_w=w_slot, extra_slip=0.0, years_span=5.9, gate_mode=gm)
        ac_st = _sim_account_curve(trs, max_slots=slots, default_w=w_slot, extra_slip=0.15, years_span=5.9, gate_mode=gm)
        ac_b = _sim_account_curve([t for t in trs if t[0] < "2024-01-01"], max_slots=slots, default_w=w_slot, years_span=3.0, gate_mode=gm)
        ac_u = _sim_account_curve([t for t in trs if t[0] >= "2024-01-01"], max_slots=slots, default_w=w_slot, years_span=2.9, gate_mode=gm)
        lines.append(f"  {lbl}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | {ac['n']:3d}笔 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f} 均持:{ac['avg_hd']:.1f}d"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{ac_b['tot_ret']:+6.1f}%(PF{ac_b['pf']:.2f}) | 牛(24~26):{ac_u['tot_ret']:+6.1f}%(PF{ac_u['pf']:.2f}) | 0.40%压测:{ac_st['tot_ret']:+6.1f}%(PF{ac_st['pf']:.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"      逐年明细: {yr_s}")
        summ_accts.append((lbl, ac, ac_st, ac_b, ac_u))
    lines.append("=" * 158)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    best_ret = max(summ_accts, key=lambda x: x[1]["tot_ret"])
    best_cal = max(summ_accts, key=lambda x: x[1]["calmar"])
    s_lines = [
        f"## 🏆 V24.3 一键诊股终极融合定版总决赛完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 流动(>=3000万)截面: **{tot_agg['n_liq']:,} 笔** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- `M5_FUSION` 5日IC **{mod_meta['M5_FUSION'][0]:+.4f}** (10日 **{mod_meta['M5_FUSION'][1]:+.4f}**) | 80~85档 5日均 **{mod_meta['M5_FUSION'][3]['a5']:+.2f}%** (PF {mod_meta['M5_FUSION'][3]['pf5']:.2f})",
        f"- `M6_ELITE` 5日IC **{mod_meta['M6_ELITE'][0]:+.4f}** (10日 **{mod_meta['M6_ELITE'][1]:+.4f}**) | 80~85档 5日均 **{mod_meta['M6_ELITE'][3]['a5']:+.2f}%** (PF {mod_meta['M6_ELITE'][3]['pf5']:.2f})",
        f"- 💰 收益冠军: **{best_ret[0]}** -> 6年 **{best_ret[1]['tot_ret']:+.1f}%** (回撤 -{best_ret[1]['mdd']:.1f}%, 卡玛 {best_ret[1]['calmar']:.2f}, 0.40%压测 **{best_ret[2]['tot_ret']:+.1f}%**)",
        f"- 🛡️ 卡玛冠军: **{best_cal[0]}** -> 6年 **{best_cal[1]['tot_ret']:+.1f}%** (回撤 -{best_cal[1]['mdd']:.1f}%, 卡玛 **{best_cal[1]['calmar']:.2f}**)",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可直接把终极冠军写进前后端正式上线！",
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