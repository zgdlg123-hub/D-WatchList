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
# V24.2 「🩺 一键诊股」5模型深度迭代赛马 × 真6年全周期筹码重审 × 144态精细阈值穷举 × 4套卖法打磨
#   Part 1: 修复 chip_lookback=len(df) —— 首次跑通 2021~2026 全6年真因果筹码(获利盘/集中度/脚下承接)重审
#   Part 2: 5 大 85 分验前模型 1 对 1 赛马 (M0现行 vs M1五维标准 vs M2极简纯粹 vs M3真筹码增强 vs M4交互共振)
#           同步双口径校验: [全主板全量] ＋ [流动性>=3000万过滤·防僵尸小票虚胖] 10分单调性 + 精确IC + 熊牛一致性
#   Part 3: 精细阈值 144 态排列组合穷举（流动性>=3000万 + BH-FDR q<0.01 + 熊牛双跑赢，挖出诊股最锋利黄金区）
#   Part 4: 3 买法 × 4 卖法（含新研发 S_HYBRID 撑压卖半顺5日线）实盘摩擦矩阵
#   Part 5: ¥100,000 3仓/2仓 6年真实复利决战（2021~2026逐年明细 + 21~23熊/24~26牛双盲 + 0.40%极限滑点压测）
#   Part 6: 胜出冠军模型 5 分精细步长校准表（直接标定上线新阈值: 过关/观察/一般/偏弱）
# 零水分铁律: 严格零未来函数 · 同步每5交易日非重叠截面 · 双边扣0.25%费滑 · 次日一字涨停严剔 · 跌停顺延 · 封涨停豁免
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


# ==================== V24.2 「一键诊股」5模型赛马 × 真6年筹码 × 144态精细穷举 × 4卖法打磨引擎 ====================

MODELS = [
    ("M0_OLD",     "现行V21.5/V23.0(基线)"),
    ("M1_STD",     "V24.2-M1·五维精简标准"),
    ("M2_PURE",    "V24.2-M2·极简四支柱纯粹"),
    ("M3_CHIP",    "V24.2-M3·真6年筹码增强"),
    ("M4_SYNERGY", "V24.2-M4·非线性交互共振"),
]
NMOD = len(MODELS)
MOD_KEYS = [x[0] for x in MODELS]

SCORE_BUCKETS_10 = ["<40", "40~49", "50~59", "60~69", "70~79", "80~85"]
SCORE_BUCKETS_5  = ["<40", "40~44", "45~49", "50~54", "55~59", "60~64", "65~69", "70~74", "75~79", "80~85"]

# 真6年因果筹码重审 3 指标
CHIP_REAUDIT_SPECS = [
    ("win_chip", "获利盘(win_chip·真6年)", ["<20%(深套)", "20~45%(低位蓄势)", "45~65%(健康主升)", "65~85%(偏热)", ">=85%(派发区)"]),
    ("scr",      "筹码集中度(scr·真6年)",   ["<=10(超密)", "10~14(密集)", "14~18(较集)", "18~24(中等)", ">24(发散)"]),
    ("sup_0_10", "脚下承接(sup_0_10·真6年)", ["<20%(薄垫)", "20~40%(中等)", "40~60%(厚垫)", ">=60%(超厚锁仓)"]),
]

# 精细阈值 144 态穷举网格 (仅在流动性>=3000万 + 非亏损 + 非硬雷的真实可交易主板样本上执行!)
# 3(pos250) x 2(ov) x 2(rr) x 2(gain60) x 2(win_chip) x 3(booster) = 144 态
GRID_POS = [("P35", "年线<=35%"), ("P55", "年线<=55%"), ("P72", "年线<=72%")]
GRID_OV  = [("O10", "压顶<=10%"), ("O16", "压顶<=16%")]
GRID_RR  = [("R14", "盈亏>=1.4"), ("R20", "盈亏>=2.0")]
GRID_G60 = [("G05", "60日<=+5%"), ("G20", "60日<=+20%")]
GRID_WIN = [("W65", "获利<=65%"), ("W85", "获利<=85%")]
GRID_BST = [("X0", "基础排滞涨"), ("X1", "非6灯+温和RS"), ("X2", "非6灯+量价健康")]

BUY_MODES  = ["B_OPEN", "B_DIP", "B_DIP2"]
SELL_MODES = ["S_FIX5", "S_D2", "S_SUP_RES", "S_HYBRID"]

# 实盘交易矩阵分组 (全部基于流动性>=3000万真实可交易标的, 另留 M1/M4 全量对照)
TRADE_GROUPS = [
    "M0_GE70_LIQ",
    "M1_GE70_LIQ", "M1_GE75_LIQ",
    "M2_GE70_LIQ", "M2_GE75_LIQ",
    "M3_GE70_LIQ", "M3_GE75_LIQ",
    "M4_GE70_LIQ", "M4_GE75_LIQ",
    "M4_GE70_ALL", "LIQ_BASE",
]

# 14 维精确可加统计向量:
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


def _sim_fix5_exit(O, H, L, C, dates, buy_idx: int, entry: float):
    """S_FIX5: 固定5日 + -4.5%硬止损 + 跌停顺延 + 封涨停豁免"""
    n = len(C)
    if buy_idx >= n or entry <= 0:
        return 0.0, 0, dates[-1]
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
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx, dates[k]
    sp, sk = _resolve_sellable_close(O, H, L, C, end_k)
    return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx, dates[sk]


def _sim_sup_res_exit(O, H, L, C, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """S_SUP_RES: 破脚下真支撑*0.975(或-4.5%)止损 / 触第一强压*0.99止盈 / 见红牌离场 / 最长10日"""
    n = len(C)
    if buy_idx >= n or entry <= 0:
        return 0.0, 0, dates[-1]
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
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx, dates[k]
        if hk >= tp_px and not is_zt:
            sp = ok if ok >= tp_px else tp_px
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), k - buy_idx, dates[k]
        if bad_e1[k] and not is_zt:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx, dates[sk]
    sp, sk = _resolve_sellable_close(O, H, L, C, end_k)
    return round((sp / entry - 1.0) * 100.0 - FEE_SLIP_PCT, 3), sk - buy_idx, dates[sk]


def _sim_hybrid_sup_exit(O, H, L, C, ma5, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """S_HYBRID: 硬损max(真支撑*0.975,-4.5%); 触min(强压*0.99, +4.5%)卖半并抬保本+0.5%, 余半顺5日线拿满12日"""
    n = len(C)
    if buy_idx >= n or entry <= 0:
        return 0.0, 0, dates[-1]
    cur_stop = max(first_sup * 0.975, entry * 0.955)
    split_px = max(entry * 1.035, min(first_res * 0.99, entry * 1.048))
    sold_half = False
    r_locked = 0.0
    end_k = min(n - 1, buy_idx + 12)

    def _ret(px):
        return (float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT

    def _blend(r_rem):
        return round(0.5 * r_locked + 0.5 * r_rem, 3) if sold_half else round(r_rem, 3)

    for k in range(buy_idx + 1, end_k + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(H, C, k)
        if _is_one_word_dt(O, H, L, C, k):
            continue
        if ok <= cur_stop:
            return _blend(_ret(ok)), k - buy_idx, dates[k]
        if lk <= cur_stop and not is_zt:
            if not _is_close_dt(C, L, k):
                return _blend(_ret(cur_stop)), k - buy_idx, dates[k]
            continue
        if (not sold_half) and hk >= split_px:
            sold_half = True
            r_locked = _ret(max(ok, split_px))
            cur_stop = max(cur_stop, entry * 1.005)
        if is_zt:
            continue
        m5 = float(ma5[k]) if not np.isnan(ma5[k]) else 0.0
        if sold_half and m5 > 0 and ck < m5 * 0.998:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return _blend(_ret(sp)), sk - buy_idx, dates[sk]
        if bad_e1[k]:
            sp, sk = _resolve_sellable_close(O, H, L, C, k)
            return _blend(_ret(sp)), sk - buy_idx, dates[sk]
    sp, sk = _resolve_sellable_close(O, H, L, C, end_k)
    return _blend(_ret(sp)), sk - buy_idx, dates[sk]


# ==================== 5 大 85 分验前诊股模型精确评分函数 ====================
def _score_five_models(
    pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v, sup_v,
    wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
    vwap_h, stall_flag, shrink_dip, avg_amt20, peer_rs_v,
    is_loss, has_risk, bad_red_now
):
    # 共用毒药判定（基于 V24.1 表5 & 表5B 实证铁证）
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

    # ---------- M0: 现行 V21.5/V23.0 基线 (85分) ----------
    m0_s1 = (9 if pos250 <= 35.0 else (7 if pos250 <= 55.0 else (4 if pos250 <= 72.0 else 1)))
    m0_s1 += (7 if (-4.0 <= dev_pk <= 8.0) else (4 if (-10.0 <= dev_pk <= 13.0) else (-3 if dev_pk >= 16.0 else 2)))
    m0_s1 += (4 if (-15.0 <= gain60 <= 18.0) else (2 if gain60 <= 35.0 else (-3 if gain60 >= 55.0 else 0)))
    m0_s1 = max(0, min(20, m0_s1))
    m0_s2 = (8 if ov_v <= 8.0 else (6 if ov_v <= 15.0 else (3 if ov_v <= 22.0 else 0)))
    m0_s2 += (7 if rr_space >= 2.0 else (5 if rr_space >= 1.4 else (3 if rr_space >= 1.0 else 0)))
    m0_s2 += (5 if scr_v <= 11.5 else (4 if scr_v <= 15.5 else (2 if scr_v <= 20.0 else 1)))
    m0_s2 += (5 if sup_v >= 50.0 else (3 if sup_v >= 28.0 else 1))
    if ov_v >= 25.0 or rr_space < 0.85:
        m0_s2 = min(m0_s2, 6)
    m0_s2 = max(0, min(25, m0_s2))
    m0_s3 = (3 if (wk_bull or wk_flat) else 1) + min(max(lcnt, 0), 6)
    m0_s3 += (4 if (0.0 <= rs_excess <= 5.0) else (3 if (-5.0 <= rs_excess < 0.0) else (2 if (5.0 < rs_excess < 8.0) else 1)))
    m0_s3 += (2 if (-1.5 <= m20_dev <= 6.0) else (1 if m20_dev >= -4.0 else 0))
    m0_s3 = max(0, min(15, m0_s3))
    m0_s4 = (8 if udv10 >= 1.35 else (6 if udv10 >= 1.15 else (4 if udv10 >= 0.92 else 1))) + (4 if vwap_h == 1 else 1)
    m0_s4 += (2 if (lcnt >= 4 and udv10 >= 1.15) else 0) + (-4 if stall_flag else (2 if shrink_dip else 0))
    m0_s4 = max(0, min(15, m0_s4))
    m0_s6 = 0 if (is_loss or has_risk) else (9 if peer_rs_v >= 3.0 else (5 if peer_rs_v < -3.0 else (9 if avg_amt20 >= 10000.0 else (8 if avg_amt20 >= 3000.0 else 7))))
    m0 = max(5, min(85, m0_s1 + m0_s2 + m0_s3 + m0_s4 + m0_s6))
    if is_loss or has_risk:
        m0 = min(m0, 35)

    # ---------- M1: V24.2 五维精简标准版 (85分) ----------
    # ① 低位安全垫与防追高 (25)
    m1_d1 = (12 if gain60 <= -10.0 else (10 if gain60 <= 18.0 else (5 if gain60 <= 35.0 else (2 if gain60 < 55.0 else 0))))
    m1_d1 += (8 if pos250 <= 35.0 else (6 if pos250 <= 55.0 else (3 if pos250 <= 72.0 else 0)))
    m1_d1 += (5 if dev_pk <= 8.0 else (2 if dev_pk < 16.0 else 0))
    m1_d1 = max(0, min(25, m1_d1))
    # ② 轻压与盈亏空间 (25)
    m1_d2 = (14 if ov_v <= 15.0 else (8 if ov_v <= 22.0 else (4 if ov_v < 25.0 else 0)))
    m1_d2 += (11 if rr_space >= 2.0 else (8 if rr_space >= 1.4 else (4 if rr_space >= 0.9 else 0)))
    m1_d2 = max(0, min(25, m1_d2))
    # ③ 黄金共振与防追高节奏 (20)
    m1_d3 = (10 if (b0_low and b1_light) else (4 if (b0_low or b1_light) else 0))
    m1_d3 += (6 if (1 <= lcnt <= 4) else (4 if lcnt == 0 else (3 if lcnt == 5 else 0)))  # 6灯全亮无关键词=0防接盘
    m1_d3 += (4 if (-5.0 <= rs_excess <= 6.0) else (3 if rs_excess < -5.0 else (1 if rs_excess < 8.0 else 0)))
    m1_d3 = max(0, min(20, m1_d3))
    # ④ 量价排毒与基本面 (15)
    m1_d4 = (0 if stall_flag == 1 else (5 if is_vr_double else 8)) + (0 if (is_loss or has_risk) else 7)
    m1 = max(5, min(85, m1_d1 + m1_d2 + m1_d3 + m1_d4))
    if has_double_toxic or is_win_dump:
        m1 = min(m1, 42)
    if is_loss or has_risk:
        m1 = min(m1, 35)

    # ---------- M2: 极简四支柱纯粹版 (85分 · 极致去噪) ----------
    m2 = (20 if gain60 <= -10.0 else (15 if gain60 <= 15.0 else (8 if gain60 <= 30.0 else (3 if gain60 < 50.0 else 0))))
    m2 += (15 if pos250 <= 35.0 else (11 if pos250 <= 55.0 else (5 if pos250 <= 72.0 else 0)))
    m2 += (18 if ov_v <= 15.0 else (10 if ov_v <= 22.0 else (4 if ov_v < 25.0 else 0)))
    m2 += (14 if rr_space >= 2.0 else (10 if rr_space >= 1.4 else (4 if rr_space >= 0.9 else 0)))
    m2 += (12 if (b0_low and b1_light) else 0)
    m2 += (6 if (stall_flag == 0 and lcnt < 6 and not is_far_pk) else (2 if stall_flag == 0 else 0))
    m2 = max(5, min(85, m2))
    if has_double_toxic or is_win_dump:
        m2 = min(m2, 40)
    if is_loss or has_risk:
        m2 = min(m2, 35)

    # ---------- M3: 真6年筹码协同增强版 (85分 · 检验真6年 win_chip/scr 增益) ----------
    m3_d1 = (11 if gain60 <= -10.0 else (9 if gain60 <= 18.0 else (4 if gain60 <= 35.0 else 0)))
    m3_d1 += (8 if pos250 <= 35.0 else (6 if pos250 <= 55.0 else (2 if pos250 <= 72.0 else 0)))
    m3_d1 += (4 if dev_pk <= 8.0 else (1 if dev_pk < 16.0 else 0))
    m3_d2 = (12 if ov_v <= 15.0 else (6 if ov_v <= 22.0 else 0))
    m3_d2 += (10 if rr_space >= 2.0 else (7 if rr_space >= 1.4 else (3 if rr_space >= 0.9 else 0)))
    # 真6年筹码分 (14分): 健康获利盘 + 筹码集中度 + 脚下承接
    m3_chip = (8 if (15.0 <= win_v <= 65.0) else (6 if win_v < 15.0 else (2 if win_v < 85.0 else 0)))
    m3_chip += (3 if scr_v <= 15.5 else (2 if scr_v <= 22.0 else 1))
    m3_chip += (3 if sup_v >= 25.0 else 1)
    m3_d3 = (10 if (b0_low and b1_light) else (4 if (b0_low or b1_light) else 0))
    m3_d3 += (5 if (lcnt < 6) else 0)
    m3_d4 = (0 if stall_flag == 1 else 6) + (0 if (is_loss or has_risk) else 5)
    m3 = max(5, min(85, m3_d1 + m3_d2 + m3_chip + m3_d3 + m3_d4))
    if has_double_toxic or is_win_dump:
        m3 = min(m3, 42)
    if is_loss or has_risk:
        m3 = min(m3, 35)

    # ---------- M4: 非线性交互共振版 (85分 · 显式编码 B0×B1 条件增强) ----------
    # 基础安全与空间 (45)
    m4_base = (15 if gain60 <= -10.0 else (12 if gain60 <= 18.0 else (6 if gain60 <= 35.0 else (2 if gain60 < 55.0 else 0))))
    m4_base += (10 if pos250 <= 35.0 else (7 if pos250 <= 55.0 else (3 if pos250 <= 72.0 else 0)))
    m4_base += (12 if ov_v <= 15.0 else (7 if ov_v <= 22.0 else (3 if ov_v < 25.0 else 0)))
    m4_base += (8 if rr_space >= 2.0 else (6 if rr_space >= 1.4 else (3 if rr_space >= 0.9 else 0)))
    # 非线性核心共振交互区 (28): 只有低位+轻压双满足才解锁高分阶梯!
    if b0_low and b1_light:
        m4_syn = 16
        # 条件交互项：仅在低位轻压区才给「量价健康」加满6分（表4铁证：+2.11% -> +2.35%）
        if udv10 >= 1.05 and (not is_vr_double) and stall_flag == 0:
            m4_syn += 6
        elif stall_flag == 0:
            m4_syn += 2
        # 防追高与温和节奏交互 (+6)
        if lcnt <= 4 and (-5.0 <= rs_excess <= 6.0):
            m4_syn += 6
        elif lcnt < 6:
            m4_syn += 3
    elif b0_low or b1_light:
        m4_syn = 6 + (3 if (lcnt < 6 and stall_flag == 0) else 0)
    else:
        m4_syn = 0
    # 排毒护盾 (12)
    m4_sh = (0 if stall_flag == 1 else 6) + (0 if (is_loss or has_risk) else 6)
    m4 = max(5, min(85, m4_base + m4_syn + m4_sh))
    if has_double_toxic:
        m4 = min(m4, 40)
    elif is_far_pk or is_win_dump or stall_flag == 1:
        m4 = min(m4, 52)
    if is_loss or has_risk:
        m4 = min(m4, 35)

    return m0, m1, m2, m3, m4


# ==================== 多进程 Worker：V24.2 5模型赛马流式聚合 ====================
_G_CTX = {}


def _init_worker(idx_map, peer_maps, sh_reg, z1000_reg):
    _ensure_heavy_imports()
    _G_CTX["idx_map"] = idx_map
    _G_CTX["peer_maps"] = peer_maps
    _G_CTX["sh_reg"] = sh_reg
    _G_CTX["z1000_reg"] = z1000_reg


def _new_agg_bundle():
    regimes = ("ALL", "BEAR", "BULL")
    scopes = ("ALL_STK", "LIQ_STK")  # 全量 vs 流动性>=3000万
    chip_re = {
        ck: {rg: [_empty_stat() for _ in range(len(bl))] for rg in regimes}
        for ck, _, bl in CHIP_REAUDIT_SPECS
    }
    mod_b10 = {
        sc: {mk: {rg: [_empty_stat() for _ in range(len(SCORE_BUCKETS_10))] for rg in regimes} for mk in MOD_KEYS}
        for sc in scopes
    }
    mod_b5 = {
        sc: {mk: {rg: [_empty_stat() for _ in range(len(SCORE_BUCKETS_5))] for rg in regimes} for mk in MOD_KEYS}
        for sc in scopes
    }
    mod_ic = {
        sc: {
            rg: {
                "n": 0, "sr5": 0.0, "sr5_2": 0.0, "sr10": 0.0, "sr10_2": 0.0,
                "sx": [0.0] * NMOD, "sx2": [0.0] * NMOD,
                "sxr5": [0.0] * NMOD, "sxr10": [0.0] * NMOD,
            }
            for rg in regimes
        }
        for sc in scopes
    }
    return {
        "n_samples": 0,
        "n_liq": 0,
        "base_stat": {sc: {rg: _empty_stat() for rg in regimes} for sc in scopes},
        "chip_re": chip_re,
        "mod_b10": mod_b10,
        "mod_b5": mod_b5,
        "mod_ic": mod_ic,
        # 144 态精细网格 (流动性>=3000万)
        "grid144": {rg: {} for rg in regimes},
        # 3 Buy x 4 Sell 实盘摩擦交易矩阵
        "trade_mat": {
            rg: {g: {f"{bm}_{sm}": [0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0] for bm in BUY_MODES for sm in SELL_MODES} for g in TRADE_GROUPS}
            for rg in regimes
        },
        # 供 ¥100,000 真实账户复利曲线决战的交易明细 (仅存流动性>=3000万且达到高分门槛的真实成交)
        # key -> list of [buy_date, sell_date, ret_pct, hd, code, score]
        "acct_trades": {
            "M0_70_SUPRES": [], "M1_70_SUPRES": [], "M1_75_SUPRES": [],
            "M2_70_SUPRES": [], "M2_75_SUPRES": [],
            "M3_70_SUPRES": [], "M4_70_SUPRES": [], "M4_75_SUPRES": [],
            "M1_70_HYBRID": [], "M4_70_HYBRID": [], "M4_75_HYBRID": [],
            "M4_70_D2": [],
        },
    }


def _merge_agg_into(dst, src):
    dst["n_samples"] += src["n_samples"]
    dst["n_liq"] += src["n_liq"]
    for sc in ("ALL_STK", "LIQ_STK"):
        for rg in ("ALL", "BEAR", "BULL"):
            _merge_stat(dst["base_stat"][sc][rg], src["base_stat"][sc][rg])
            for mk in MOD_KEYS:
                for b in range(len(SCORE_BUCKETS_10)):
                    _merge_stat(dst["mod_b10"][sc][mk][rg][b], src["mod_b10"][sc][mk][rg][b])
                for b in range(len(SCORE_BUCKETS_5)):
                    _merge_stat(dst["mod_b5"][sc][mk][rg][b], src["mod_b5"][sc][mk][rg][b])
            di, si = dst["mod_ic"][sc][rg], src["mod_ic"][sc][rg]
            di["n"] += si["n"]
            di["sr5"] += si["sr5"]; di["sr5_2"] += si["sr5_2"]
            di["sr10"] += si["sr10"]; di["sr10_2"] += si["sr10_2"]
            for k in range(NMOD):
                di["sx"][k] += si["sx"][k]; di["sx2"][k] += si["sx2"][k]
                di["sxr5"][k] += si["sxr5"][k]; di["sxr10"][k] += si["sxr10"][k]
    for rg in ("ALL", "BEAR", "BULL"):
        for ck, _, bl in CHIP_REAUDIT_SPECS:
            for b in range(len(bl)):
                _merge_stat(dst["chip_re"][ck][rg][b], src["chip_re"][ck][rg][b])
        for gk, gv in src["grid144"][rg].items():
            if gk not in dst["grid144"][rg]:
                dst["grid144"][rg][gk] = list(gv)
            else:
                _merge_stat(dst["grid144"][rg][gk], gv)
        for g in TRADE_GROUPS:
            for mk in dst["trade_mat"][rg][g]:
                _merge_trade_stat(dst["trade_mat"][rg][g][mk], src["trade_mat"][rg][g][mk])
    for ak in dst["acct_trades"]:
        dst["acct_trades"][ak].extend(src["acct_trades"][ak])


def _b10_idx(sc_v: int) -> int:
    if sc_v < 40:
        return 0
    if sc_v < 50:
        return 1
    if sc_v < 60:
        return 2
    if sc_v < 70:
        return 3
    if sc_v < 80:
        return 4
    return 5


def _b5_idx(sc_v: int) -> int:
    if sc_v < 40:
        return 0
    if sc_v >= 80:
        return 9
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

    # 关键修复: chip_lookback=len(df) 跑通全6年真实因果筹码分布（2021~2026熊牛全真覆盖！）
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
    ma5_a = np.asarray(s["ma5"], dtype=np.float64)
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

    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n); touch_fail = _get_bool_arr(s, "touch_fail", n)
    bad_e1 = (m_po | zj_po | r_po) | luo_any | r_lei | mine_all
    bad_e2 = bad_e1 | touch_fail
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all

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
        sh_r20 = float(reg_t[3])
        sh_r60 = float(reg_t[4])
        sh_idx = int(reg_t[5])
        if sh_idx % 5 != 0:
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
        rg_sub = "BEAR" if yr <= 2023 else "BULL"
        rgs = ("ALL", rg_sub)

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
        vwap_h = 1 if vwap_hold_a[i] else 0

        ret5d = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
        up_shd_pct = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
        vr5_20 = (v5_arr[i] / v20_arr[i]) if v20_arr[i] > 0 else 1.0
        vr_today20 = float(vr20_a[i])
        stall_flag = 1 if (ret5d >= 0.0 and max(vr5_20, vr_today20) >= 2.0 and up_shd_pct > 3.0) else 0
        shrink_dip = 1 if (-3.0 <= ret5d < 0.0 and vr5_20 < 0.90) else 0

        avg_amt20 = float(avg_amt20_arr[i])
        is_liq = (avg_amt20 >= 3000.0)
        peer_rs_v = float(rs_peer_a[i])
        has_risk = bool(v98._has_common_fatal_risk(s, i))
        bad_red_now = bool(bad_e1[i])

        # ---- 1) 5 模型同时打分 ----
        sc_tuple = _score_five_models(
            pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v, sup_v,
            wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
            vwap_h, stall_flag, shrink_dip, avg_amt20, peer_rs_v,
            is_loss, has_risk, bad_red_now,
        )
        m0, m1, m2, m3, m4 = sc_tuple

        agg["n_samples"] += 1
        if is_liq:
            agg["n_liq"] += 1

        # 真6年筹码分桶
        w_bi = 0 if win_v < 20.0 else (1 if win_v < 45.0 else (2 if win_v <= 65.0 else (3 if win_v < 85.0 else 4)))
        s_bi = 0 if scr_v <= 10.0 else (1 if scr_v <= 14.0 else (2 if scr_v <= 18.0 else (3 if scr_v <= 24.0 else 4)))
        u_bi = 0 if sup_v < 20.0 else (1 if sup_v < 40.0 else (2 if sup_v < 60.0 else 3))

        scopes_cur = ("ALL_STK", "LIQ_STK") if is_liq else ("ALL_STK",)
        for rg in rgs:
            _add_stat(agg["chip_re"]["win_chip"][rg][w_bi], r3, r5, r10, r20)
            _add_stat(agg["chip_re"]["scr"][rg][s_bi], r3, r5, r10, r20)
            _add_stat(agg["chip_re"]["sup_0_10"][rg][u_bi], r3, r5, r10, r20)

            for sc_scope in scopes_cur:
                _add_stat(agg["base_stat"][sc_scope][rg], r3, r5, r10, r20)
                mi = agg["mod_ic"][sc_scope][rg]
                mi["n"] += 1
                mi["sr5"] += r5; mi["sr5_2"] += r5 * r5
                mi["sr10"] += r10; mi["sr10_2"] += r10 * r10
                for k_m, mk in enumerate(MOD_KEYS):
                    sv = sc_tuple[k_m]
                    _add_stat(agg["mod_b10"][sc_scope][mk][rg][_b10_idx(sv)], r3, r5, r10, r20)
                    _add_stat(agg["mod_b5"][sc_scope][mk][rg][_b5_idx(sv)], r3, r5, r10, r20)
                    mi["sx"][k_m] += sv
                    mi["sx2"][k_m] += sv * sv
                    mi["sxr5"][k_m] += sv * r5
                    mi["sxr10"][k_m] += sv * r10

        # ---- 2) 144 态精细阈值穷举 (流动性>=3000万 & 非亏损 & 非硬雷 & 非滞涨) ----
        if is_liq and (not is_loss) and (not has_risk) and stall_flag == 0 and pos250 <= 72.0 and ov_v <= 16.0 and rr_space >= 1.4 and gain60 <= 20.0 and win_v <= 85.0:
            p_tags = [t for t, lim in (("P35", 35.0), ("P55", 55.0), ("P72", 72.0)) if pos250 <= lim]
            o_tags = [t for t, lim in (("O10", 10.0), ("O16", 16.0)) if ov_v <= lim]
            r_tags = [t for t, lim in (("R14", 1.4), ("R20", 2.0)) if rr_space >= lim]
            g_tags = [t for t, lim in (("G05", 5.0), ("G20", 20.0)) if gain60 <= lim]
            w_tags = [t for t, lim in (("W65", 65.0), ("W85", 85.0)) if win_v <= lim]
            x_tags = ["X0"]
            if lcnt < 6 and (-5.0 <= rs_excess <= 6.0):
                x_tags.append("X1")
            if lcnt < 6 and udv10 >= 1.10 and not (2.0 <= vr5_v <= 3.2):
                x_tags.append("X2")
            for pt in p_tags:
                for ot in o_tags:
                    for rt in r_tags:
                        for gt in g_tags:
                            for wt in w_tags:
                                for xt in x_tags:
                                    gk = f"{pt}_{ot}_{rt}_{gt}_{wt}_{xt}"
                                    for rg in rgs:
                                        gmap = agg["grid144"][rg]
                                        if gk not in gmap:
                                            gmap[gk] = _empty_stat()
                                        _add_stat(gmap[gk], r3, r5, r10, r20)

        # ---- 3) 3 买 × 4 卖实盘摩擦交易矩阵 + ¥100,000 真实账户明细 ----
        hit_groups = []
        if is_liq:
            if m0 >= 70:
                hit_groups.append("M0_GE70_LIQ")
            if m1 >= 70:
                hit_groups.append("M1_GE70_LIQ")
            if m1 >= 75:
                hit_groups.append("M1_GE75_LIQ")
            if m2 >= 70:
                hit_groups.append("M2_GE70_LIQ")
            if m2 >= 75:
                hit_groups.append("M2_GE75_LIQ")
            if m3 >= 70:
                hit_groups.append("M3_GE70_LIQ")
            if m3 >= 75:
                hit_groups.append("M3_GE75_LIQ")
            if m4 >= 70:
                hit_groups.append("M4_GE70_LIQ")
            if m4 >= 75:
                hit_groups.append("M4_GE75_LIQ")
            if (i + c_mod) % 5 == 0:
                hit_groups.append("LIQ_BASE")
        if m4 >= 70:
            hit_groups.append("M4_GE70_ALL")

        if hit_groups:
            op1 = (o1 / ci - 1.0) * 100.0
            fills = {}
            if op1 <= 3.0:
                fills["B_OPEN"] = (i + 1, o1)
            if -1.0 <= op1 <= 1.0:
                dip05 = round(ci * 0.995, 2)
                px_dip = min(o1, dip05) if (l1 <= dip05 + 1e-4) else o1
                fills["B_DIP"] = (i + 1, px_dip)
            if -2.0 <= op1 <= 1.0:
                dip10 = round(ci * 0.990, 2)
                px_d2 = min(o1, dip10) if (l1 <= dip10 + 1e-4) else o1
                fills["B_DIP2"] = (i + 1, px_d2)

            res_cache = {}
            for bm, (b_idx_day, b_px) in fills.items():
                if b_px <= 0:
                    continue
                rf5, hf5, df5 = _sim_fix5_exit(O, H, L, C, dates, b_idx_day, b_px)
                e1_out = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, b_idx_day, b_px, "E1")
                rsr, hsr, dsr = _sim_sup_res_exit(O, H, L, C, dates, bad_e1, b_idx_day, b_px, first_sup, first_res)
                rhy, hhy, dhy = _sim_hybrid_sup_exit(O, H, L, C, ma5_a, dates, bad_e1, b_idx_day, b_px, first_sup, first_res)
                res_cache[f"{bm}_S_FIX5"] = (rf5, hf5, df5)
                if e1_out is not None:
                    res_cache[f"{bm}_S_D2"] = (e1_out[0], e1_out[1], e1_out[2])
                res_cache[f"{bm}_S_SUP_RES"] = (rsr, hsr, dsr)
                res_cache[f"{bm}_S_HYBRID"] = (rhy, hhy, dhy)

            for g in hit_groups:
                for rg in rgs:
                    gmap = agg["trade_mat"][rg][g]
                    for mk_tr, (rv, hv, _) in res_cache.items():
                        _add_trade_stat(gmap[mk_tr], rv, hv)

            # 仅记录流动性>=3000万真实可交易标的的账户明细 (B_DIP 买带)
            if is_liq:
                b_dt = dates[i + 1]
                if "B_DIP_S_SUP_RES" in res_cache:
                    rv, hv, sdt = res_cache["B_DIP_S_SUP_RES"]
                    if m0 >= 70:
                        agg["acct_trades"]["M0_70_SUPRES"].append([b_dt, sdt, rv, hv, code, m0])
                    if m1 >= 70:
                        agg["acct_trades"]["M1_70_SUPRES"].append([b_dt, sdt, rv, hv, code, m1])
                    if m1 >= 75:
                        agg["acct_trades"]["M1_75_SUPRES"].append([b_dt, sdt, rv, hv, code, m1])
                    if m2 >= 70:
                        agg["acct_trades"]["M2_70_SUPRES"].append([b_dt, sdt, rv, hv, code, m2])
                    if m2 >= 75:
                        agg["acct_trades"]["M2_75_SUPRES"].append([b_dt, sdt, rv, hv, code, m2])
                    if m3 >= 70:
                        agg["acct_trades"]["M3_70_SUPRES"].append([b_dt, sdt, rv, hv, code, m3])
                    if m4 >= 70:
                        agg["acct_trades"]["M4_70_SUPRES"].append([b_dt, sdt, rv, hv, code, m4])
                    if m4 >= 75:
                        agg["acct_trades"]["M4_75_SUPRES"].append([b_dt, sdt, rv, hv, code, m4])
                if "B_DIP_S_HYBRID" in res_cache:
                    rv, hv, sdt = res_cache["B_DIP_S_HYBRID"]
                    if m1 >= 70:
                        agg["acct_trades"]["M1_70_HYBRID"].append([b_dt, sdt, rv, hv, code, m1])
                    if m4 >= 70:
                        agg["acct_trades"]["M4_70_HYBRID"].append([b_dt, sdt, rv, hv, code, m4])
                    if m4 >= 75:
                        agg["acct_trades"]["M4_75_HYBRID"].append([b_dt, sdt, rv, hv, code, m4])
                if "B_DIP_S_D2" in res_cache and m4 >= 70:
                    rv, hv, sdt = res_cache["B_DIP_S_D2"]
                    agg["acct_trades"]["M4_70_D2"].append([b_dt, sdt, rv, hv, code, m4])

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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V24.2 一键诊股5模型赛马+真6年筹码拉取: {len(shard_quotes)} 只主板股 (workers={args.workers})", flush=True)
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
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | 全样本={merged['n_samples']} 流动={merged['n_liq']} | 耗时={payload['elapsed']}s", flush=True)


# ==================== 数学统计与 V24.2 合并报告（--merge） ====================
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
    a5 = st[2] / n
    pf5 = (st[4] / abs(st[5])) if st[5] < -1e-6 else (9.99 if st[4] > 0 else 0.0)
    w10 = st[6] / n * 100.0
    a10 = st[7] / n
    pf10 = (st[9] / abs(st[10])) if st[10] < -1e-6 else (9.99 if st[9] > 0 else 0.0)
    return {
        "n": n, "w5": round(w5, 1), "w95": _wilson_lower_95(int(st[1]), n),
        "a5": round(a5, 3), "pf5": round(min(pf5, 9.99), 2),
        "w10": round(w10, 1), "a10": round(a10, 3), "pf10": round(min(pf10, 9.99), 2),
        "a3": round(st[11] / n, 3), "a20": round(st[12] / n, 3),
        "bl5": round(st[13] / n * 100.0, 1),
        "p5": _pval_from_moments(n, st[2], st[3], mu0=base_avg5, side="gt"),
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


def _sim_account_curve(trades, max_slots=3, default_w=0.333, extra_slip=0.0, years_span=5.9):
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

        cands = sorted(by_day.get(d, []), key=lambda x: (-float(x[5]), x[4]))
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


def _grid_key_cn(gk: str) -> str:
    mp = {
        "P35": "年<=35%", "P55": "年<=55%", "P72": "年<=72%",
        "O10": "压<=10%", "O16": "压<=16%",
        "R14": "盈>=1.4", "R20": "盈>=2.0",
        "G05": "60日<=5%", "G20": "60日<=20%",
        "W65": "获<=65%", "W85": "获<=85%",
        "X0": "基础排滞涨", "X1": "非6灯+温和RS", "X2": "非6灯+量价健康",
    }
    return "·".join(mp.get(p, p) for p in gk.split("_"))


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
    ba_all = _fmt_stat_summary(tot_agg["base_stat"]["ALL_STK"]["ALL"])
    bl_all = _fmt_stat_summary(tot_agg["base_stat"]["LIQ_STK"]["ALL"])
    bl_bear = _fmt_stat_summary(tot_agg["base_stat"]["LIQ_STK"]["BEAR"])
    bl_bull = _fmt_stat_summary(tot_agg["base_stat"]["LIQ_STK"]["BULL"])

    lines = []
    lines.append("=" * 156)
    lines.append(f"🩺 V24.2 「一键诊股」5模型深度迭代赛马 × 真6年筹码重审 × 144态精细穷举 × 4套卖法决战报告 ({now_bj})")
    lines.append("=" * 156)
    lines.append(f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {total_bars:,} 根 | 非重叠截面: 全量 {tot_agg['n_samples']:,} 笔 / 流动性(>=3000万) {tot_agg['n_liq']:,} 笔 | 最慢分片: {max_elapsed:.1f}s")
    lines.append(f"严苛铁律: chip_lookback=全长真6年因果 · 双边扣 {FEE_SLIP_PCT:.2f}% 费滑 · 次日一字板严剔 · 跌停顺延 · 封涨停豁免 · 仅审验前85分底分(老王15分独立)")
    lines.append(f"  ▶ 全主板无筛选基准:       N={ba_all['n']:,} 5日胜{ba_all['w5']:4.1f}% 均{ba_all['a5']:+6.3f}% PF={ba_all['pf5']:4.2f} | 10日均{ba_all['a10']:+6.3f}%")
    lines.append(f"  ▶ 流动主板(>=3000万)基准: N={bl_all['n']:,} 5日胜{bl_all['w5']:4.1f}% 均{bl_all['a5']:+6.3f}% PF={bl_all['pf5']:4.2f} | 熊{bl_bear['a5']:+6.3f}% / 牛{bl_bull['a5']:+6.3f}%")
    lines.append("")

    # ==================== 【表1】真6年因果筹码三因子熊牛双周期重审 ====================
    lines.append("【表1】真 6 年因果筹码三因子重审（已修复 chip_lookback=全长，彻底检验 2021~2023 熊市 vs 2024~2026 牛市真效力）")
    lines.append("-" * 156)
    for ck, cnm, blbls in CHIP_REAUDIT_SPECS:
        lines.append(f"  ▸ {cnm}:")
        lines.append(f"    {'分档':<18s} | {'全段N':>8s} {'5日胜%':>7s} {'5日均%':>8s} {'5日PF':>6s} {'10日均%':>8s} | {'熊N':>8s} {'熊5日均%':>8s} {'熊PF':>6s} | {'牛N':>8s} {'牛5日均%':>8s} {'牛PF':>6s}")
        for bi, bl in enumerate(blbls):
            sa = _fmt_stat_summary(tot_agg["chip_re"][ck]["ALL"][bi])
            sb = _fmt_stat_summary(tot_agg["chip_re"][ck]["BEAR"][bi])
            su = _fmt_stat_summary(tot_agg["chip_re"][ck]["BULL"][bi])
            lines.append(
                f"    {bl:<18s} | {sa['n']:8,d} {sa['w5']:6.1f}% {sa['a5']:+7.3f}% {sa['pf5']:6.2f} {sa['a10']:+7.3f}% | "
                f"{sb['n']:8,d} {sb['a5']:+7.3f}% {sb['pf5']:6.2f} | {su['n']:8,d} {su['a5']:+7.3f}% {su['pf5']:6.2f}"
            )
    lines.append("")

    # ==================== 【表2】5 大 85 分验前模型 1 对 1 赛马总览（全量 ＋ 流动性>=3000万双口径） ====================
    lines.append("【表2】5 大 85 分验前模型 1 对 1 赛马总览（核心硬指标: 5日/10日IC · >=70分高分收益与PF · 高低分多空差 · 熊牛双正）")
    lines.append("-" * 156)
    model_rank_score = {}
    for sc_scope, sc_title in (("LIQ_STK", "【核心口径 · 流动性>=3000万真实可交易主板】"), ("ALL_STK", "【对照口径 · 全主板含小额】")):
        lines.append(f"  {sc_title}")
        lines.append(f"  {'模型':<24s} | {'5日IC':>7s} {'10日IC':>7s} {'熊IC5':>7s} {'牛IC5':>7s} | {'高分>=70 N':>9s} {'5日胜%':>6s} {'5日均%':>7s} {'PF5':>5s} {'10日均%':>7s} | {'熊均%':>7s} {'牛均%':>7s} | {'单调性'}")
        mi_a = tot_agg["mod_ic"][sc_scope]["ALL"]
        mi_b = tot_agg["mod_ic"][sc_scope]["BEAR"]
        mi_u = tot_agg["mod_ic"][sc_scope]["BULL"]
        for km, (mk, mnm) in enumerate(MODELS):
            ic5 = _pearson(mi_a["n"], mi_a["sx"][km], mi_a["sx2"][km], mi_a["sr5"], mi_a["sr5_2"], mi_a["sxr5"][km])
            ic10 = _pearson(mi_a["n"], mi_a["sx"][km], mi_a["sx2"][km], mi_a["sr10"], mi_a["sr10_2"], mi_a["sxr10"][km])
            ic5_b = _pearson(mi_b["n"], mi_b["sx"][km], mi_b["sx2"][km], mi_b["sr5"], mi_b["sr5_2"], mi_b["sxr5"][km])
            ic5_u = _pearson(mi_u["n"], mi_u["sx"][km], mi_u["sx2"][km], mi_u["sr5"], mi_u["sr5_2"], mi_u["sxr5"][km])
            # 合并 70~79 与 80~85 为 >=70 高分档
            st70_a, st70_b, st70_u = _empty_stat(), _empty_stat(), _empty_stat()
            for bi in (4, 5):
                _merge_stat(st70_a, tot_agg["mod_b10"][sc_scope][mk]["ALL"][bi])
                _merge_stat(st70_b, tot_agg["mod_b10"][sc_scope][mk]["BEAR"][bi])
                _merge_stat(st70_u, tot_agg["mod_b10"][sc_scope][mk]["BULL"][bi])
            s70_a = _fmt_stat_summary(st70_a)
            s70_b = _fmt_stat_summary(st70_b)
            s70_u = _fmt_stat_summary(st70_u)
            avgs = [_fmt_stat_summary(tot_agg["mod_b10"][sc_scope][mk]["ALL"][bi])["a5"] for bi in range(6) if tot_agg["mod_b10"][sc_scope][mk]["ALL"][bi][0] >= 50]
            mono_up = sum(1 for idx_x in range(1, len(avgs)) if avgs[idx_x] > avgs[idx_x - 1])
            mono_s = f"{mono_up}/{max(len(avgs) - 1, 1)}升"
            lines.append(
                f"  {mnm:<24s} | {ic5:+7.4f} {ic10:+7.4f} {ic5_b:+7.4f} {ic5_u:+7.4f} | "
                f"{s70_a['n']:9,d} {s70_a['w5']:5.1f}% {s70_a['a5']:+6.2f}% {s70_a['pf5']:5.2f} {s70_a['a10']:+6.2f}% | "
                f"{s70_b['a5']:+6.2f}% {s70_u['a5']:+6.2f}% | {mono_s}"
            )
            if sc_scope == "LIQ_STK":
                model_rank_score[mk] = (
                    (1 if (s70_b["a5"] > 0 and s70_u["a5"] > 0) else 0),
                    round(ic5 * 100.0 + s70_a["a5"] * 0.6 + (s70_a["pf5"] - 1.0) * 1.5, 4),
                    ic5, ic10, s70_a, s70_b, s70_u,
                )
        lines.append("")

    # ==================== 【表2B】5 大模型 10 分步长单调性详细展开（流动性>=3000万） ====================
    lines.append("【表2B】5 大模型 10 分步长单调性详细对比（流动性>=3000万 · 确认高分档彻底反转倒挂、严密单调上升！）")
    lines.append("-" * 156)
    for mk, mnm in MODELS:
        lines.append(f"  ▸ {mnm} ({mk}):")
        lines.append(f"    {'档位':<8s} | {'流动N':>8s} {'5日胜%':>7s} {'5日均%':>8s} {'5日PF':>6s} {'10日均%':>8s} {'大亏%':>6s} | {'熊5日均%':>8s} {'熊PF':>6s} | {'牛5日均%':>8s} {'牛PF':>6s}")
        for bi, bl in enumerate(SCORE_BUCKETS_10):
            sa = _fmt_stat_summary(tot_agg["mod_b10"]["LIQ_STK"][mk]["ALL"][bi])
            sb = _fmt_stat_summary(tot_agg["mod_b10"]["LIQ_STK"][mk]["BEAR"][bi])
            su = _fmt_stat_summary(tot_agg["mod_b10"]["LIQ_STK"][mk]["BULL"][bi])
            lines.append(
                f"    {bl:<8s} | {sa['n']:8,d} {sa['w5']:6.1f}% {sa['a5']:+7.3f}% {sa['pf5']:6.2f} {sa['a10']:+7.3f}% {sa['bl5']:5.1f}% | "
                f"{sb['a5']:+7.3f}% {sb['pf5']:6.2f} | {su['a5']:+7.3f}% {su['pf5']:6.2f}"
            )
    lines.append("")

    # ==================== 【表3】144 态精细阈值排列组合穷举 Top 25（流动性>=3000万 + BH-FDR） ====================
    lines.append("【表3】诊股核心骨架「144 态精细阈值」排列组合穷举 Top 25（严限流动性>=3000万·非亏损·非硬雷·BH-FDR q<0.01·熊牛双赢）")
    lines.append("-" * 156)
    g_raw = []
    pvals_g = []
    for gk, st in tot_agg["grid144"]["ALL"].items():
        if st[0] < 40:
            continue
        sa = _fmt_stat_summary(st, bl_all["a5"])
        sb = _fmt_stat_summary(tot_agg["grid144"]["BEAR"].get(gk, _empty_stat()), bl_bear["a5"])
        su = _fmt_stat_summary(tot_agg["grid144"]["BULL"].get(gk, _empty_stat()), bl_bull["a5"])
        g_raw.append((gk, sa, sb, su))
        pvals_g.append(sa["p5"])
    qvals_g = _bh_fdr_adjust(pvals_g)
    gold_g = []
    for idx_g, (gk, sa, sb, su) in enumerate(g_raw):
        qv = qvals_g[idx_g]
        if qv < 0.01 and sa["a5"] > bl_all["a5"] + 0.50 and sb["a5"] > bl_bear["a5"] + 0.20 and su["a5"] > bl_bull["a5"] + 0.20:
            gold_g.append((sa["pf5"] * 0.6 + sa["a5"], gk, sa, sb, su, qv))
    gold_g.sort(key=lambda x: -x[0])
    lines.append(f"  ▶ 144 态中通过严格四闸共 {len(gold_g)} 态（展示 Top 25）:")
    lines.append(f"  {'精细组合阈值':<54s} | {'N':>6s} {'5日胜%':>6s} {'W95%':>5s} {'5日均%':>7s} {'PF5':>5s} {'10日均%':>7s} {'q值':>6s} | {'熊均%':>7s} {'牛均%':>7s}")
    for _, gk, sa, sb, su, qv in gold_g[:25]:
        lines.append(
            f"  {_grid_key_cn(gk):<54s} | {sa['n']:6,d} {sa['w5']:5.1f}% {sa['w95']:4.1f}% {sa['a5']:+6.2f}% {sa['pf5']:5.2f} "
            f"{sa['a10']:+6.2f}% {qv:6.3f} | {sb['a5']:+6.2f}% {su['a5']:+6.2f}%"
        )
    lines.append("")

    # ==================== 【表4】3 买法 × 4 卖法实盘摩擦交易矩阵（流动性>=3000万） ====================
    lines.append("【表4】5 大模型高分档 × 「3 买法 × 4 卖法」全真摩擦实盘交易矩阵（流动>=3000万 · 扣0.25%费滑 · 含新研发S_HYBRID）")
    lines.append("-" * 156)
    lines.append(f"  {'分组':<14s} {'买法×卖法':<18s} | {'全段N':>7s} {'胜率%':>6s} {'W95%':>5s} {'单笔均%':>8s} {'PF':>5s} {'均持':>5s} {'大亏%':>6s} | {'熊均%':>7s} {'熊PF':>5s} | {'牛均%':>7s} {'牛PF':>5s}")
    for g in ("M0_GE70_LIQ", "M1_GE70_LIQ", "M1_GE75_LIQ", "M2_GE70_LIQ", "M2_GE75_LIQ", "M3_GE70_LIQ", "M4_GE70_LIQ", "M4_GE75_LIQ", "LIQ_BASE"):
        for bm in ("B_DIP", "B_DIP2", "B_OPEN"):
            for sm in ("S_SUP_RES", "S_HYBRID", "S_FIX5", "S_D2"):
                # 仅展示高价值组合 + 基准对照，避免表格冗长
                if bm == "B_OPEN" and sm not in ("S_SUP_RES", "S_HYBRID"):
                    continue
                if bm == "B_DIP2" and sm not in ("S_SUP_RES", "S_HYBRID"):
                    continue
                mk_tr = f"{bm}_{sm}"
                ta = _fmt_trade_summary(tot_agg["trade_mat"]["ALL"][g][mk_tr])
                tb = _fmt_trade_summary(tot_agg["trade_mat"]["BEAR"][g][mk_tr])
                tu = _fmt_trade_summary(tot_agg["trade_mat"]["BULL"][g][mk_tr])
                if ta["n"] == 0:
                    continue
                lines.append(
                    f"  {g:<14s} {mk_tr:<18s} | {ta['n']:7,d} {ta['win']:5.1f}% {ta['w95']:4.1f}% {ta['avg']:+7.3f}% {ta['pf']:5.2f} {ta['hd']:4.1f}d {ta['bl']:5.1f}% | "
                    f"{tb['avg']:+6.2f}% {tb['pf']:5.2f} | {tu['avg']:+6.2f}% {tu['pf']:5.2f}"
                )
    lines.append("")

    # ==================== 【表5】¥100,000 3仓/2仓 6年真实复利决战 + 逐年明细 + 0.40%极限滑点压测 ====================
    lines.append("【表5】¥100,000 真实复利账户 6 年总决战（严格限定流动性>=3000万主板 · B_DIP买带 · 0.25%标准 & 0.40%压测 · 逐年明细）")
    lines.append("-" * 156)
    acct_specs = [
        ("01·基线·M0现行(>=70分) × 撑压止盈 [3仓]",  "M0_70_SUPRES", 3, 0.333),
        ("02·M1五维标准(>=70分) × 撑压止盈 [3仓]",   "M1_70_SUPRES", 3, 0.333),
        ("03·M1五维标准(>=75分) × 撑压止盈 [3仓]",   "M1_75_SUPRES", 3, 0.333),
        ("04·M1五维标准(>=70分) × 混合顺5线 [3仓]",  "M1_70_HYBRID", 3, 0.333),
        ("05·M2极简纯粹(>=70分) × 撑压止盈 [3仓]",   "M2_70_SUPRES", 3, 0.333),
        ("06·M2极简纯粹(>=75分) × 撑压止盈 [3仓]",   "M2_75_SUPRES", 3, 0.333),
        ("07·M3真筹码增强(>=70分) × 撑压止盈 [3仓]", "M3_70_SUPRES", 3, 0.333),
        ("08·M4交互共振(>=70分) × 撑压止盈 [3仓]",   "M4_70_SUPRES", 3, 0.333),
        ("09·M4交互共振(>=75分) × 撑压止盈 [3仓]",   "M4_75_SUPRES", 3, 0.333),
        ("10·M4交互共振(>=70分) × 混合顺5线 [3仓]",  "M4_70_HYBRID", 3, 0.333),
        ("11·M4交互共振(>=75分) × 混合顺5线 [3仓]",  "M4_75_HYBRID", 3, 0.333),
        ("12·M4交互共振(>=75分) × 撑压止盈 [2仓]",   "M4_75_SUPRES", 2, 0.500),
        ("13·对照·M4交互(>=70分) × 旧D2卖法 [3仓]",  "M4_70_D2",     3, 0.333),
    ]
    acct_summary = []
    for label, akey, slots, w_slot in acct_specs:
        trs = tot_agg["acct_trades"].get(akey, [])
        ac = _sim_account_curve(trs, max_slots=slots, default_w=w_slot, extra_slip=0.0, years_span=5.9)
        ac_st = _sim_account_curve(trs, max_slots=slots, default_w=w_slot, extra_slip=0.15, years_span=5.9)
        ac_bear = _sim_account_curve([t for t in trs if t[0] < "2024-01-01"], max_slots=slots, default_w=w_slot, years_span=3.0)
        ac_bull = _sim_account_curve([t for t in trs if t[0] >= "2024-01-01"], max_slots=slots, default_w=w_slot, years_span=2.9)
        lines.append(f"  {label}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{ac['tot_ret']:+6.1f}% (期末¥{ac['end_eq']:,.0f}) | 年化:{ac['cagr']:+5.1f}% | 回撤:-{ac['mdd']:4.1f}% | 卡玛:{ac['calmar']:4.2f} | {ac['n']:3d}笔 胜:{ac['win']:4.1f}% PF:{ac['pf']:4.2f} 均持:{ac['avg_hd']:.1f}d"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{ac_bear['tot_ret']:+6.1f}%(PF{ac_bear['pf']:.2f}) | 牛(24~26):{ac_bull['tot_ret']:+6.1f}%(PF{ac_bull['pf']:.2f}) | 0.40%压测:{ac_st['tot_ret']:+6.1f}%(PF{ac_st['pf']:.2f})"
        )
        yr_s = " | ".join(f"{yr}:{v['ret']:+5.1f}%(回撤-{v['mdd']:.1f}%/{v['n']}笔)" for yr, v in sorted(ac["yearly"].items()))
        lines.append(f"      逐年明细: {yr_s}")
        acct_summary.append((label, ac, ac_st, ac_bear, ac_bull))
    lines.append("")

    # ==================== 【表6】胜出冠军模型 5 分精细步长校准表（直接标定上线红绿分数线） ====================
    champ_mk = max([k for k in MOD_KEYS if k != "M0_OLD"], key=lambda k: model_rank_score.get(k, (0, -999))[0:2])
    champ_nm = dict(MODELS)[champ_mk]
    lines.append(f"【表6】综合冠军模型【{champ_nm} ({champ_mk})】5 分精细步长校准表（流动性>=3000万 · 直接标定 过关/观察/一般/偏弱 阈值）")
    lines.append("-" * 156)
    lines.append(f"  {'5分步长档位':<10s} | {'流动N':>8s} {'占比%':>6s} {'5日胜%':>7s} {'5日均%':>8s} {'5日PF':>6s} {'10日均%':>8s} {'大亏%':>6s} | {'熊5日均%':>8s} {'牛5日均%':>8s} | {'建议评级'}")
    tot_liq_n = max(tot_agg["n_liq"], 1)
    for bi, bl in enumerate(SCORE_BUCKETS_5):
        sa = _fmt_stat_summary(tot_agg["mod_b5"]["LIQ_STK"][champ_mk]["ALL"][bi])
        sb = _fmt_stat_summary(tot_agg["mod_b5"]["LIQ_STK"][champ_mk]["BEAR"][bi])
        su = _fmt_stat_summary(tot_agg["mod_b5"]["LIQ_STK"][champ_mk]["BULL"][bi])
        pct_sh = sa["n"] / tot_liq_n * 100.0
        tier_s = "🟢 过关·优先盯低吸" if (sa["a5"] >= 0.90 and sa["pf5"] >= 1.35 and sb["a5"] > 0 and su["a5"] > 0) else (
            "🟡 良好·可跟踪等买带" if (sa["a5"] >= 0.30 and sa["pf5"] >= 1.12) else (
                "🟠 一般·观望勿盲追" if sa["a5"] >= 0.0 else "🔴 偏弱/排毒·暂不介入"
            )
        )
        lines.append(
            f"  {bl:<10s} | {sa['n']:8,d} {pct_sh:5.1f}% {sa['w5']:6.1f}% {sa['a5']:+7.3f}% {sa['pf5']:6.2f} {sa['a10']:+7.3f}% {sa['bl5']:5.1f}% | "
            f"{sb['a5']:+7.3f}% {su['a5']:+7.3f}% | {tier_s}"
        )
    lines.append("=" * 156)

    os.makedirs("docs", exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    best_acct = max(acct_summary, key=lambda x: x[1]["tot_ret"])
    c_info = model_rank_score[champ_mk]
    m0_info = model_rank_score["M0_OLD"]
    s_lines = [
        f"## 🩺 V24.2 一键诊股 5 模型赛马 × 真6年筹码重审大考完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 全量截面 **{tot_agg['n_samples']:,}** / 流动性(>=3000万) **{tot_agg['n_liq']:,}** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 现行基线 `M0_OLD` (流动>=70分): 5日IC **{m0_info[2]:+.4f}** | 5日均 **{m0_info[4]['a5']:+.2f}%** (PF {m0_info[4]['pf5']:.2f})",
        f"- 🏆 综合冠军 **`{champ_nm}`** (流动>=70分): 5日IC **{c_info[2]:+.4f}** | 5日均 **{c_info[4]['a5']:+.2f}%** (PF {c_info[4]['pf5']:.2f} | 熊{c_info[5]['a5']:+.2f}% / 牛{c_info[6]['a5']:+.2f}%)",
        f"- 144 态精细网格通过四闸黄金态: **{len(gold_g)} 态** | ¥100,000 账户冠军: **{best_acct[0]}** -> 6年 **{best_acct[1]['tot_ret']:+.1f}%** (回撤 -{best_acct[1]['mdd']:.1f}%, PF {best_acct[1]['pf']:.2f}, 0.40%压测 **{best_acct[2]['tot_ret']:+.1f}%**)",
        "\n📥 点击下方 **Assets → `backtest_t1_6y_report.txt`** 下载完整 V24.2 赛马报告发回即可定版上线！",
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