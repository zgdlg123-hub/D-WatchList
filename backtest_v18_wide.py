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
# V25.9 「🔥 超短圣杯 (V25.8现行实盘口径) 6年全主板零水分专项盈亏复测 × 4买×5卖全矩阵 × 亏损股打假 × 2026逐月解剖」
#   Part 1: 手术刀⑤ 病灶根治 —— S3(M6超短) 接入中证1000(sh000852)双指数暖盘闸 + 拒当日大阴杀跌(pct0>-4%) + U_SUP4_TIGHT(-3%/4日)
#           彻底解决 2026 年「权重护沪指、小盘杀跌」导致的单闸回撤，冲击回撤 < 8% & 6年全正！
#   Part 2: 手术刀⑥ 动态群体共振仓位(K自适应：K=1~4轻仓防孤雷 / K=5~7中仓 / K>=8大共振满火力) vs 固定K 全面决战
#   Part 3: S2(第二套首板) 零水分排毒专项重审（拆解 V24.5 为何出现 -35.3% 回撤，对比严限-1.5% / E1退出 / 双指数暖盘闸）
#   Part 4: 严格 Walk-Forward 样本外盲测（21~23训练选Top3 → 冻结 → 24~26牛市盲测 + 无今日财务纯量价打假对照）
#   Part 5: 🏆 终极合体总决赛 —— 剔除毒S2后的「S1四核 + S3终极M6超短」双剑合璧 vs「S1 + 净S2 + S3」三剑合璧
#           冲击终极圣杯：6年 +300%~+500% · 最大回撤压进 -7%~-11% · 卡玛冲上 2.5~3.5+ · 2021~2026连续6年全正！
# 绝对零水分铁律: 全三套系统均100%零事后补买偏差 · 双边扣0.25%费滑 · 限价单未触即弃 · 流动性>=3000万 · 涨跌停真实成交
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
        futs = {ex.submit(_fetch_index_resilient, sym, 4 if sym in ("sh000001", "sh000852") else 2): sym for sym in syms}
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


# ==================== V24.6 双指数降回撤 × 动态共振仓 × S2排毒 × S1+S3终极合体引擎 ====================

def _reg_flags(reg_obj):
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



def _calc_m6_v258_triple(
    pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
    wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
    stall_flag, is_loss, has_risk, bad_red_now
):
    """
    同帧返回三套完全对齐的 M6 验前底分 (满分85):
      - sc_v258  : V25.8 现行实盘口径（普通亏损仅扣4分、给2/6分、不硬锁35；仅has_risk锁35）
      - sc_strict: V24.6 严格排亏口径（普通亏损与排雷均给0/6分且硬锁<=35）
      - sc_nofin : 完全剔除今日财务字段 is_loss 的纯量价打假基准（防未来函数）
    """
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

    base3 = d1 + d2 + syn + (0 if stall_flag == 1 else 6)

    def _cap(raw_sc, hard_cap_35: bool):
        sc = max(5, min(85, int(raw_sc)))
        if has_double_toxic:
            sc = min(sc, 40)
        elif is_far_pk or is_win_dump or stall_flag == 1:
            sc = min(sc, 50)
        if hard_cap_35:
            sc = min(sc, 35)
        return sc

    # 1) V25.8 现行：普通亏损给 2/6 分且不硬锁35；仅 has_risk 锁35
    d4_v258 = 0 if has_risk else (2 if is_loss else 6)
    sc_v258 = _cap(base3 + d4_v258, has_risk)
    # 2) V24.6 严格排亏：亏损或排雷均 0/6 且硬锁<=35
    fin_bad = bool(is_loss or has_risk)
    sc_strict = _cap(base3 + (0 if fin_bad else 6), fin_bad)
    # 3) 无今财纯量价打假：忽略 is_loss，仅看 has_risk
    sc_nofin = _cap(base3 + (0 if has_risk else 6), has_risk)
    return sc_v258, sc_strict, sc_nofin


def _sim_m6_5exits(O, H, L, C, ma5, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """
    5 套零水分超短卖出规则同场打擂（严格T+1 · 扣0.25%双边费滑 · 跌停顺延 · 涨停豁免）:
      0: U_SUP5       (V25.8现行: -3.5%或真撑*0.98硬砍 / +3.5%抬保本+0.4% / 触第一强压止盈 / 红牌走 / 最长5日)
      1: U_HARD35_5D  (去窄真撑版: 纯-3.5%硬砍 / +3.5%抬保本+0.4% / 触第一强压止盈 / 红牌走 / 最长5日)
      2: U_HALF35_MA5 (防卖飞波段: -3.5%硬砍 / 达+3.5%先卖半 / 余半顺5日线+保本+0.4%拿主升 / 红牌走 / 最长15日)
      3: U_SUP4_TIGHT (极紧4日版: -3.0%或真撑*0.985硬砍 / +3.0%抬保本+0.3% / 触第一强压止盈 / 红牌走 / 最长4日)
      4: U_HOLD5_PURE (极简5日基准: 纯-3.5%硬砍 + 满5日收盘平仓，不含提前止盈/红牌)
    """
    n = len(C)
    if buy_idx + 1 >= n or entry <= 0:
        return [None, None, None, None, None]

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    def _run_std(hard_r, sup_m, be_tr, be_lv, max_d, use_sup=True, use_tp=True, use_bad=True):
        cur_stop = max(first_sup * sup_m, entry * hard_r) if use_sup else (entry * hard_r)
        tp_px = max(first_res * 0.99, entry * be_tr)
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
            if use_tp and hk >= tp_px and not is_zt:
                sp = ok if ok >= tp_px else tp_px
                return [_ret(sp), k - buy_idx, dates[k]]
            if be_tr > 0 and hk >= entry * be_tr:
                cur_stop = max(cur_stop, entry * be_lv)
            if use_bad and bad_e1[k] and not is_zt:
                sp, sk = _resolve_sellable_close(O, H, L, C, k)
                return [_ret(sp), sk - buy_idx, dates[sk]]
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        return [_ret(sp), sk - buy_idx, dates[sk]]

    def _run_half35_ma5():
        cur_stop = entry * 0.965
        half_px = entry * 1.035
        half_sold = False
        half_ret = 0.0
        end_k = min(n - 1, buy_idx + 15)
        for k in range(buy_idx + 1, end_k + 1):
            ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
            is_zt = _is_zt_bar(H, C, k)
            if _is_one_word_dt(O, H, L, C, k):
                continue
            if ok <= cur_stop:
                r2 = _ret(ok)
                tot = round(0.5 * half_ret + 0.5 * r2, 3) if half_sold else r2
                return [tot, k - buy_idx, dates[k]]
            if lk <= cur_stop and not is_zt:
                if not _is_close_dt(C, L, k):
                    r2 = _ret(cur_stop)
                    tot = round(0.5 * half_ret + 0.5 * r2, 3) if half_sold else r2
                    return [tot, k - buy_idx, dates[k]]
                continue
            if (not half_sold) and hk >= half_px:
                sp1 = ok if ok >= half_px else half_px
                half_ret = _ret(sp1)
                half_sold = True
                cur_stop = max(cur_stop, entry * 1.004)
            if bad_e1[k] and not is_zt:
                sp, sk = _resolve_sellable_close(O, H, L, C, k)
                r2 = _ret(sp)
                tot = round(0.5 * half_ret + 0.5 * r2, 3) if half_sold else r2
                return [tot, sk - buy_idx, dates[sk]]
            if half_sold and (not is_zt) and ma5[k] > 0 and ck < ma5[k]:
                sp, sk = _resolve_sellable_close(O, H, L, C, k)
                r2 = _ret(sp)
                return [round(0.5 * half_ret + 0.5 * r2, 3), sk - buy_idx, dates[sk]]
        ek = end_k
        while ek < n - 1 and _is_zt_bar(H, C, ek):
            ek += 1
        sp, sk = _resolve_sellable_close(O, H, L, C, ek)
        r2 = _ret(sp)
        tot = round(0.5 * half_ret + 0.5 * r2, 3) if half_sold else r2
        return [tot, sk - buy_idx, dates[sk]]

    return [
        _run_std(0.965, 0.980, 1.035, 1.004, 5, True, True, True),    # 0: U_SUP5 (V25.8现行)
        _run_std(0.965, 0.980, 1.035, 1.004, 5, False, True, True),   # 1: U_HARD35_5D (去窄真撑)
        _run_half35_ma5(),                                             # 2: U_HALF35_MA5 (+3.5%卖半顺5日线)
        _run_std(0.970, 0.985, 1.030, 1.003, 4, True, True, True),    # 3: U_SUP4_TIGHT (极紧4日)
        _run_std(0.965, 0.980, 0.0, 1.0, 5, False, False, False),     # 4: U_HOLD5_PURE (纯-3.5%+满5日)
    ]


# ==================== 多进程 Worker：S1四核基准 + S3超短圣杯(V25.8全量4买×5卖) ====================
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
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
    )
    n = int(s["n"])
    if n < 100:
        return [], [], {}, 0

    O = np.asarray(s["O"], dtype=np.float64)
    H = np.asarray(s["H"], dtype=np.float64)
    L = np.asarray(s["L"], dtype=np.float64)
    C = np.asarray(s["C"], dtype=np.float64)
    V = np.asarray(s["V"], dtype=np.float64)
    A = np.asarray(s["A"], dtype=np.float64)
    dates = s["dates"]
    pct_arr = np.nan_to_num(np.asarray(s["pct"], dtype=np.float64), nan=0.0)
    ma5_a = np.nan_to_num(np.asarray(s["ma5"], dtype=np.float64), nan=0.0)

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

    # ==================== SYSTEM 1: 🏆 四核波段（供 C/G 双剑合璧对照） ====================
    s1_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        cand_s1 = [int(x) for x in np.where((~bp_arr) & (~zt_arr) & ((qc >= 2) | (tc >= 2) | (gc >= 1)))[0] if 65 <= int(x) < n - 3]
        dyn_liq = v98.calc_dynamic_liq_floor(mv_today)
        for i in cand_s1:
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            if not (sh20 and z20 and (sh60 or z60)):
                continue
            ci = float(C[i])
            if ci < 2.2 or float(est_amt_a[i]) < dyn_liq:
                continue
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005:
                continue
            pct0 = float(pct_arr[i])
            turn0 = float(tn_a[i])
            if turn0 <= 0 or turn0 < 1.2 or turn0 >= 20.0:
                continue
            if v98._has_common_fatal_risk(s, i):
                continue

            lcnt = int(POP6[int(lmask_arr[i])])
            lprev = int(POP6[int(lmask_arr[i - 1])]) if i >= 1 else lcnt
            win0 = float(win_a[i])
            vr5_0 = float(vr5_a[i])
            prev_di = int(di_res_a[max(0, i - 5):i].max()) if i >= 1 else 0
            q_cnt, t_cnt, g_cnt = int(qc[i]), int(tc[i]), int(gc[i])
            op1_pct = (o1 / ci - 1.0) * 100.0

            pool_t = None
            exit_m = "E1"
            entry_px = None
            sc_s1 = 60.0

            if (q_cnt == 3) and (t_cnt == 0) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.0) and (win0 <= 65.0) and (turn0 <= 5.0):
                pool_t = "PRIME_QI"; exit_m = "E1"; sc_s1 = 98.0
                if -1.5 <= op1_pct <= 1.0: entry_px = o1
            elif (q_cnt >= 2) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.5) and (win0 <= 85.0) and (turn0 <= 8.0):
                pool_t = "DI_TO_QI" if prev_di >= 2 else "LOW_QI"
                exit_m = "E1"; sc_s1 = 84.0 if prev_di >= 2 else 82.0
                if -1.5 <= op1_pct <= 1.0: entry_px = o1
            elif (g_cnt >= 1) and (lcnt == 6) and (lprev <= 4) and (4.0 <= pct0 <= 8.5) and (win0 <= 88.0) and (vr5_0 <= 2.5):
                pool_t = "GONG_6L"; exit_m = "E5_LOCK"; sc_s1 = 80.0
                if -1.5 <= op1_pct <= 1.5: entry_px = o1
            elif (t_cnt >= 2) and (3.6 <= pct0 <= 8.5) and (win0 <= 80.0) and (vr5_0 <= 2.2):
                pool_t = "TU_DEEP"; exit_m = "E1_50"; sc_s1 = 76.0
                dp_px = round(ci * 0.985, 2)
                if -3.5 <= op1_pct <= 1.5 and l1 <= dp_px + 1e-4:
                    entry_px = min(o1, dp_px)

            if pool_t is None or entry_px is None or entry_px <= 0:
                continue
            ex_res = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, entry_px, exit_m, stop_ratio=0.955)
            if ex_res is None:
                continue
            s1_events.append([d1_str, code, pool_t, sc_s1, ex_res[0], ex_res[1], ex_res[2]])

    # ==================== SYSTEM 3: 🔥 超短圣杯 (V25.8全量口径 · 4买×5卖) ====================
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
        z_a60_b, z_a20_b = _reg_flags(z1000_reg.get(d_str))
        z_a60 = 1 if z_a60_b else 0
        z_a20 = 1 if z_a20_b else 0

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

        sc_v258, sc_strict, sc_nofin = _calc_m6_v258_triple(
            pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
            wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
            stall_flag, is_loss, has_risk, bad_red_now,
        )
        if max(sc_v258, sc_strict, sc_nofin) < 78:
            continue

        pct0 = float(pct_arr[i])
        neg_3d = sum(1 for k_b in (i - 2, i - 1, i) if float(pct_arr[k_b]) < -1.0)
        is_knife = 1 if (ret5d <= -6.0 or ret10d <= -10.0) else 0
        is_stable = 1 if ((not is_knife) and (-5.0 <= ret5d <= 6.0) and neg_3d <= 2) else 0
        is_bounce = 1 if ((ci >= float(O[i]) and pct0 >= -0.5) or lo_shd_pct >= 1.5) else 0
        # 无未来函数量价重心资金代理 (当日14:55可知, >0 代表偏强承接, <-0.35 代表尾盘放量砸盘)
        rng0 = max(float(H[i]) - float(L[i]), ci * 0.005)
        flow_proxy = round((((ci - float(O[i])) * 0.65 + ((ci - float(L[i])) - (float(H[i]) - ci)) * 0.35) / rng0) * min(vr5_v, 2.5), 2)

        # 4 种绝对零水分真实买点 × 5 种真实卖点
        op1 = (o1 / ci - 1.0) * 100.0
        t0_ex = _sim_m6_5exits(O, H, L, C, ma5_a, dates, bad_e1, i, ci, first_sup, first_res) if (not _is_close_dt(C, L, i)) else [None] * 5
        t1_op_ex = _sim_m6_5exits(O, H, L, C, ma5_a, dates, bad_e1, i + 1, o1, first_sup, first_res) if (-2.0 <= op1 <= 1.0) else [None] * 5
        lim1_px = round(ci * 0.990, 2)
        t1_m1_ex = _sim_m6_5exits(O, H, L, C, ma5_a, dates, bad_e1, i + 1, min(o1, lim1_px), first_sup, first_res) if (op1 <= 1.5 and l1 <= lim1_px + 1e-4) else [None] * 5
        lim2_px = round(ci * 0.980, 2)
        t1_m2_ex = _sim_m6_5exits(O, H, L, C, ma5_a, dates, bad_e1, i + 1, min(o1, lim2_px), first_sup, first_res) if (op1 <= 1.5 and l1 <= lim2_px + 1e-4) else [None] * 5

        dow0 = int(datetime.date.fromisoformat(d_str).weekday())
        # m6_events layout (22 fields):
        # 0:sd, 1:d1, 2:code, 3:name, 4:sc_v258, 5:sc_strict, 6:sc_nofin, 7:is_loss_i,
        # 8:rr, 9:ov, 10:ret5d, 11:pct0, 12:is_stable, 13:is_bounce, 14:flow_proxy,
        # 15:sh20, 16:sh60, 17:z20, 18:z60, 19:dow0,
        # 20:[t0_ex, t1_op_ex, t1_m1_ex, t1_m2_ex]  (4 buy modes × 5 exit modes)
        m6_events.append([
            d_str, dates[i + 1], code, name, sc_v258, sc_strict, sc_nofin, (1 if is_loss else 0),
            round(rr_space, 2), round(ov_v, 1), round(ret5d, 1), round(pct0, 2), is_stable, is_bounce, flow_proxy,
            sh_a20, sh_a60, z_a20, z_a60, dow0,
            [t0_ex, t1_op_ex, t1_m1_ex, t1_m2_ex],
        ])

    return s1_events, m6_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V25.9 超短圣杯(V25.8现行口径) 6年全主板复测拉取: {len(shard_quotes)} 只 (workers={args.workers})", flush=True)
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
    all_s1, all_m6, br_agg = [], [], {}
    total_bars = 0

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, m6e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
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
        "s1_events": all_s1, "m6_events": all_m6, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | S1={len(all_s1)} S3圣杯={len(all_m6)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== V25.9 统计与实盘复利仿真引擎 ====================
def _bare_stats(ev_list, buy_idx: int, exit_idx: int):
    rets, b_rets, u_rets = [], [], []
    for e in ev_list:
        ex_m = e[20][buy_idx][exit_idx]
        if ex_m is None:
            continue
        r = float(ex_m[0])
        rets.append(r)
        if e[0][:4] in ("2021", "2022", "2023"):
            b_rets.append(r)
        else:
            u_rets.append(r)
    cnt = len(rets)
    if cnt == 0:
        return {"n": 0, "avg": 0.0, "win": 0.0, "pf": 0.0, "avg_w": 0.0, "avg_l": 0.0, "wl": 0.0, "big_l": 0.0, "bear": 0.0, "bull": 0.0}
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    gp = sum(wins)
    gl = abs(sum(losses))
    avg_w = (gp / len(wins)) if wins else 0.0
    avg_l = (gl / len(losses)) if losses else 0.0
    return {
        "n": cnt,
        "avg": round(sum(rets) / cnt, 2),
        "win": round(len(wins) / cnt * 100.0, 1),
        "pf": round(gp / gl, 2) if gl > 1e-6 else 99.0,
        "avg_w": round(avg_w, 2),
        "avg_l": round(avg_l, 2),
        "wl": round(avg_w / avg_l, 2) if avg_l > 1e-6 else 99.0,
        "big_l": round(sum(1 for r in rets if r <= -5.0) / cnt * 100.0, 1),
        "bear": round(sum(b_rets) / len(b_rets), 2) if b_rets else 0.0,
        "bull": round(sum(u_rets) / len(u_rets), 2) if u_rets else 0.0,
    }


def _rank_s3(e, sc_col: int, rmode: str):
    sc, rr, ov, r5, p0, st, bn = e[sc_col], e[8], e[9], e[10], e[11], e[12], e[13]
    if rmode == "R_STABLE":
        return (st * 20.0 + bn * 8.0 + sc - max(0.0, -r5 - 4.0) * 1.5 - max(0.0, -p0 - 2.0) * 2.0, -ov)
    return (sc + min(rr, 4.0) * 0.05 + max(0.0, 20.0 - ov) * 0.01, -ov)


def _sim_s3_portfolio(
    m6_events, br_map: dict,
    sc_col: int = 4, min_sc: int = 80,
    buy_idx: int = 0, exit_idx: int = 0,
    cluster_min: int = 1, dyn_k_mode: str = "fixed",
    rank_mode: str = "R_SCORE",
    only_stable: bool = False, only_underwater: bool = False, only_above: bool = False,
    flow_min: float = -99.0,
    gate_mode: str = "SH20_Z20",
    max_slots: int = 3, base_w: float = 0.33,
    dd_brake: float = 0.0, extra_fee: float = 0.0,
    yr_filter=None,
):
    """独立仿真超短圣杯 ¥100,000 实盘复利资金曲线（严格无未来函数）"""
    use_t0 = (buy_idx == 0)
    by_day = defaultdict(list)
    for e in m6_events:
        if e[sc_col] < min_sc:
            continue
        if only_stable and e[12] != 1:
            continue
        if only_underwater and e[11] >= 0.0:
            continue
        if only_above and e[11] < 0.0:
            continue
        if e[14] < flow_min:
            continue
        ex_m = e[20][buy_idx][exit_idx]
        if ex_m is None:
            continue
        bd = e[0] if use_t0 else e[1]
        if yr_filter and bd[:4] not in yr_filter:
            continue
        by_day[bd].append(e)

    # 同时统计当日原始群体家数 K（不因 only_stable 改变市场共振度判断）
    raw_k_by_day = defaultdict(int)
    for e in m6_events:
        if e[sc_col] >= min_sc:
            bd = e[0] if use_t0 else e[1]
            raw_k_by_day[bd] += 1

    all_days = sorted(by_day.keys())
    cap = 100000.0
    peak = 100000.0
    mdd = 0.0
    active = []
    trades = []
    yr_eq, yr_pk, yr_mdd, yr_n = {}, {}, defaultdict(float), defaultdict(int)
    mo_eq, mo_n, mo_w = {}, defaultdict(int), defaultdict(int)

    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                r_net = pos["ret"] - extra_fee
                cap += pos["alloc"] * (r_net / 100.0)
                trades.append((pos["buy_d"], pos["exit_d"], pos["code"], pos["name"], r_net, pos["hold"], pos["sc"], pos["pct0"], pos["is_loss"]))
                yr = pos["buy_d"][:4]
                mo = pos["buy_d"][:7]
                yr_n[yr] += 1
                mo_n[mo] += 1
                if r_net > 0:
                    mo_w[mo] += 1
            else:
                still.append(pos)
        active = still
        if cap > peak:
            peak = cap
        dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd:
            mdd = dd

        yr = d[:4]
        mo = d[:7]
        if yr not in yr_eq:
            yr_eq[yr] = [cap, cap]
            yr_pk[yr] = cap
        yr_eq[yr][1] = cap
        if cap > yr_pk[yr]:
            yr_pk[yr] = cap
        ydd = (yr_pk[yr] - cap) / yr_pk[yr] * 100.0 if yr_pk[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]:
            yr_mdd[yr] = ydd
        if mo not in mo_eq:
            mo_eq[mo] = [cap, cap]
        mo_eq[mo][1] = cap

        cands = by_day[d]
        k_cnt = max(len(cands), raw_k_by_day[d])
        if k_cnt < cluster_min:
            continue
        sh20, sh60, z20, z60 = cands[0][15], cands[0][16], cands[0][17], cands[0][18]
        br = br_map.get(d)
        dt_cnt = br[2] if br else 0
        ma3_up = br[1] if br else 50.0
        if dt_cnt >= 45:
            continue
        if gate_mode == "SH20_ONLY" and not sh20:
            continue
        elif gate_mode == "SH20_Z20" and not (sh20 and z20):
            continue
        elif gate_mode == "G3_DUAL" and not (sh20 and z20 and (sh60 or z60) and ma3_up >= 45.0):
            continue

        eff_slots, eff_w = max_slots, base_w
        if dyn_k_mode == "dyn_std":
            if k_cnt >= 8:
                eff_slots, eff_w = 3, 0.33
            elif k_cnt >= 5:
                eff_slots, eff_w = 2, 0.30
            else:
                eff_slots, eff_w = 1, 0.22
        elif dyn_k_mode == "dyn_light":
            if k_cnt >= 8:
                eff_slots, eff_w = 3, 0.28
            elif k_cnt >= 5:
                eff_slots, eff_w = 2, 0.22
            else:
                eff_slots, eff_w = 1, 0.15

        if dd_brake > 0 and dd >= dd_brake:
            eff_w *= 0.5

        free = eff_slots - len(active)
        if free <= 0:
            continue
        used_c = {p["code"] for p in active}
        ranked = sorted(cands, key=lambda x: _rank_s3(x, sc_col, rank_mode), reverse=True)
        for e in ranked:
            if free <= 0:
                break
            if e[2] in used_c:
                continue
            ex_m = e[20][buy_idx][exit_idx]
            used_alloc = sum(p["alloc"] for p in active)
            alloc = min(cap * eff_w, max(0.0, cap - used_alloc))
            if alloc < cap * 0.05:
                break
            active.append({
                "buy_d": d, "exit_d": ex_m[2], "code": e[2], "name": e[3],
                "ret": float(ex_m[0]), "hold": int(ex_m[1]), "alloc": alloc,
                "sc": int(e[sc_col]), "pct0": float(e[11]), "is_loss": int(e[7]),
            })
            used_c.add(e[2])
            free -= 1

    for pos in active:
        r_net = pos["ret"] - extra_fee
        cap += pos["alloc"] * (r_net / 100.0)
        trades.append((pos["buy_d"], pos["exit_d"], pos["code"], pos["name"], r_net, pos["hold"], pos["sc"], pos["pct0"], pos["is_loss"]))
        yr = pos["buy_d"][:4]
        mo = pos["buy_d"][:7]
        yr_n[yr] += 1
        mo_n[mo] += 1
        if r_net > 0:
            mo_w[mo] += 1
        if yr in yr_eq:
            yr_eq[yr][1] = cap
        if mo in mo_eq:
            mo_eq[mo][1] = cap
    if cap > peak:
        peak = cap
    dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
    if dd > mdd:
        mdd = dd

    yrs = max(1, len(yr_eq))
    span_y = 5.65 if yr_filter is None else (3.0 if "2021" in yr_filter else 2.65)
    tot_ret = (cap / 100000.0 - 1.0) * 100.0
    cagr = ((cap / 100000.0) ** (1.0 / span_y) - 1.0) * 100.0 if cap > 0 else -100.0
    calmar = (cagr / mdd) if mdd > 0.1 else (99.0 if cagr > 0 else 0.0)
    rets = [t[4] for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    gp, gl = sum(wins), abs(sum(losses))
    pf = (gp / gl) if gl > 1e-6 else 99.0
    yr_detail = {}
    for y in sorted(yr_eq.keys()):
        s0, s1 = yr_eq[y]
        yr_detail[y] = (round((s1 / s0 - 1.0) * 100.0, 1) if s0 > 0 else 0.0, round(yr_mdd[y], 1), yr_n[y])
    mo_detail = {}
    for m in sorted(mo_eq.keys()):
        s0, s1 = mo_eq[m]
        mo_detail[m] = (round((s1 / s0 - 1.0) * 100.0, 1) if s0 > 0 else 0.0, mo_n[m], round(mo_w[m] / mo_n[m] * 100.0, 1) if mo_n[m] else 0.0)
    pos_yrs = sum(1 for v in yr_detail.values() if v[0] > 0)
    return {
        "final": round(cap, 0), "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1),
        "mdd": round(mdd, 1), "calmar": round(calmar, 2), "n": len(trades),
        "win": round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
        "pf": round(pf, 2), "avg_hold": round(sum(t[5] for t in trades) / len(trades), 1) if trades else 0.0,
        "pos_yrs": pos_yrs, "tot_yrs": len(yr_detail), "yr": yr_detail, "mo": mo_detail, "trades": trades,
    }


def _sim_s1_s3_combo(s1_events, s3_trades_src, s1_w=0.45, s3_w=0.25, s3_max=3, dd_brake=4.0, extra_fee=0.0):
    """S1四核 + S3超短圣杯 双剑合璧 ¥100,000 真实账户联合仿真"""
    by_day = defaultdict(list)
    for e in s1_events:
        # [d1_str, code, pool_t, sc_s1, ret, hold, exit_d]
        by_day[e[0]].append({"sys": "S1", "buy_d": e[0], "code": e[1], "sc": float(e[3]), "ret": float(e[4]), "hold": int(e[5]), "exit_d": e[6]})
    for t in s3_trades_src:
        # (buy_d, exit_d, code, name, r_net, hold, sc, pct0, is_loss)
        by_day[t[0]].append({"sys": "S3", "buy_d": t[0], "code": t[2], "sc": float(t[6]), "ret": float(t[4]), "hold": int(t[5]), "exit_d": t[1]})

    all_days = sorted(by_day.keys())
    cap = peak = 100000.0
    mdd = 0.0
    active, trades = [], []
    yr_eq, yr_pk, yr_mdd, yr_n = {}, {}, defaultdict(float), defaultdict(int)
    cnt_by = defaultdict(int)

    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                r_net = pos["ret"] - extra_fee
                cap += pos["alloc"] * (r_net / 100.0)
                trades.append((pos["buy_d"], pos["sys"], r_net))
                yr_n[pos["buy_d"][:4]] += 1
                cnt_by[pos["sys"]] += 1
            else:
                still.append(pos)
        active = still
        if cap > peak: peak = cap
        dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd: mdd = dd
        yr = d[:4]
        if yr not in yr_eq: yr_eq[yr] = [cap, cap]; yr_pk[yr] = cap
        yr_eq[yr][1] = cap
        if cap > yr_pk[yr]: yr_pk[yr] = cap
        ydd = (yr_pk[yr] - cap) / yr_pk[yr] * 100.0 if yr_pk[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]: yr_mdd[yr] = ydd

        used_c = {p["code"] for p in active}
        s1_c = sorted([x for x in by_day[d] if x["sys"] == "S1"], key=lambda x: x["sc"], reverse=True)
        s3_c = sorted([x for x in by_day[d] if x["sys"] == "S3"], key=lambda x: x["sc"], reverse=True)
        brake_mult = 0.5 if (dd_brake > 0 and dd >= dd_brake) else 1.0

        for ev in s1_c + s3_c:
            if ev["code"] in used_c:
                continue
            cur_s1 = sum(1 for p in active if p["sys"] == "S1")
            cur_s3 = sum(1 for p in active if p["sys"] == "S3")
            if ev["sys"] == "S1":
                if cur_s1 >= 2: continue
                w = s1_w * brake_mult
            else:
                if cur_s3 >= s3_max: continue
                w = s3_w * brake_mult
            used_alloc = sum(p["alloc"] for p in active)
            alloc = min(cap * w, max(0.0, cap - used_alloc))
            if alloc < cap * 0.05:
                continue
            active.append({"buy_d": d, "exit_d": ev["exit_d"], "code": ev["code"], "sys": ev["sys"], "ret": ev["ret"], "alloc": alloc})
            used_c.add(ev["code"])

    for pos in active:
        r_net = pos["ret"] - extra_fee
        cap += pos["alloc"] * (r_net / 100.0)
        trades.append((pos["buy_d"], pos["sys"], r_net))
        yr_n[pos["buy_d"][:4]] += 1
        cnt_by[pos["sys"]] += 1
        if pos["buy_d"][:4] in yr_eq:
            yr_eq[pos["buy_d"][:4]][1] = cap
    if cap > peak: peak = cap
    dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
    if dd > mdd: mdd = dd

    tot_ret = (cap / 100000.0 - 1.0) * 100.0
    cagr = ((cap / 100000.0) ** (1.0 / 5.65) - 1.0) * 100.0 if cap > 0 else -100.0
    calmar = (cagr / mdd) if mdd > 0.1 else (99.0 if cagr > 0 else 0.0)
    rets = [t[2] for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    pf = (sum(wins) / abs(sum(losses))) if sum(losses) < -1e-6 else 99.0
    yr_detail = {y: (round((yr_eq[y][1] / yr_eq[y][0] - 1.0) * 100.0, 1), round(yr_mdd[y], 1), yr_n[y]) for y in sorted(yr_eq.keys())}
    return {
        "final": round(cap, 0), "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1),
        "mdd": round(mdd, 1), "calmar": round(calmar, 2), "n": len(trades),
        "n_s1": cnt_by["S1"], "n_s3": cnt_by["S3"],
        "win": round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
        "pf": round(pf, 2), "pos_yrs": sum(1 for v in yr_detail.values() if v[0] > 0),
        "tot_yrs": len(yr_detail), "yr": yr_detail,
    }


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未找到任何分片结果：{out_dir}/shard_*.json")

    st_tot = st_ok = tot_bars = 0
    max_elapsed = 0.0
    all_s1, all_m6 = [], []
    br_raw = {}
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_tot += int(d.get("stocks_total") or 0)
        st_ok += int(d.get("stocks_ok") or 0)
        tot_bars += int(d.get("bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed") or 0.0))
        all_s1.extend(d.get("s1_events") or [])
        all_m6.extend(d.get("m6_events") or [])
        for dk, arr in (d.get("daily_br") or {}).items():
            prev = br_raw.get(dk)
            if prev is None:
                br_raw[dk] = [arr[0], arr[1], arr[2], arr[3]]
            else:
                prev[0] += arr[0]; prev[1] += arr[1]; prev[2] += arr[2]; prev[3] += arr[3]

    # 构建广度字典 {date: (up_pct, ma3_up_pct, dt_cnt)}
    br_days = sorted(br_raw.keys())
    up_hist = []
    br_map = {}
    for dk in br_days:
        tot_d, up_d, zt_d, dt_d = br_raw[dk]
        up_p = (up_d / tot_d * 100.0) if tot_d > 0 else 50.0
        up_hist.append(up_p)
        ma3 = sum(up_hist[-3:]) / min(3, len(up_hist))
        br_map[dk] = (round(up_p, 1), round(ma3, 1), int(dt_d))

    # 预统计每日 K 共振家数 (按 V25.8 >= 80 口径)
    k_map_v258 = defaultdict(int)
    for e in all_m6:
        if e[4] >= 80:
            k_map_v258[e[0]] += 1

    now_bj = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    lines = [
        "=" * 166,
        f"🔥 V25.9 「超短圣杯 (V25.8现行实盘口径) 6年全主板零水分专项盈亏复测总报告」({now_bj})",
        "=" * 166,
        f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {tot_bars:,} 根 | S1四核事件: {len(all_s1):,} | 超短圣杯(>=78)原始事件: {len(all_m6):,} | 最慢分片: {max_elapsed:.1f}s",
        "绝对零水分铁律: 100% 剔除事后补买偏差 · 双边扣 0.25% 费滑(+0.40%压测) · 限价单未触即弃 · 流动性>=3000万 · 一字涨停严剔 · 跌停顺延 · 涨停豁免",
        "",
        "【表1】单笔裸期望 X 光解剖（零资金曲线掩盖 · 统一采用现行 T0尾盘买 × U_SUP5卖出 · 直接看每一笔真赚还是真亏）",
        "-" * 166,
        f"  {'细分池 / 口径切片':<42} | {'笔数':>6} | {'单笔均盈':>8} | {'胜率%':>6} | {'盈亏比':>6} | {'PF':>5} | {'大亏<-5%':>7} | {'熊(21~23)':>9} | {'牛(24~26)':>9}",
    ]

    v258_80 = [e for e in all_m6 if e[4] >= 80]
    v258_78 = [e for e in all_m6 if e[4] >= 78]
    v258_82 = [e for e in all_m6 if e[4] >= 82]
    strict_80 = [e for e in all_m6 if e[5] >= 80]
    strict_78 = [e for e in all_m6 if e[5] >= 78]
    nofin_80 = [e for e in all_m6 if e[6] >= 80]
    loss_only_78 = [e for e in all_m6 if e[4] >= 78 and e[7] == 1]

    slices = [
        ("① V25.8现行口径 · 验前>=78 (含普通亏损扣4分)", v258_78),
        ("② V25.8现行口径 · 验前>=80 (核心圣杯池)", v258_80),
        ("③ V25.8现行口径 · 验前>=82 (极纯高分池)", v258_82),
        ("④ V24.6严格排亏 · 验前>=78 (一刀切禁亏损)", strict_78),
        ("⑤ V24.6严格排亏 · 验前>=80 (一刀切禁亏损)", strict_80),
        ("⑥ 打假基准·无今财纯量价 >=80 (零财务未来函数)", nofin_80),
        ("⑦ 纯亏损股X光 · V25.8放进来的亏损股(>=78)", loss_only_78),
        ("⑧ 🌊 水下错杀型 (V25.8>=80 · 信号日涨幅<0%)", [e for e in v258_80 if e[11] < 0.0]),
        ("⑨ 📈 水上企稳型 (V25.8>=80 · 信号日涨幅>=0%)", [e for e in v258_80 if e[11] >= 0.0]),
        ("⑩ 🛡️ C档企稳型 (V25.8>=80 · 非飞刀企稳)", [e for e in v258_80 if e[12] == 1]),
        ("⑪ ⚡ 暴跌飞刀型 (V25.8>=80 · 5日<=-6%或10日<=-10%)", [e for e in v258_80 if e[12] == 0]),
        ("⑫ 🧱 轻压真空组 (V25.8>=80 · 压顶<=10%)", [e for e in v258_80 if e[9] <= 10.0]),
        ("⑬ 🧱 中压正常组 (V25.8>=80 · 压顶10~16%)", [e for e in v258_80 if e[9] > 10.0]),
        ("⑭ 🟡 孤立零星共振 (V25.8>=80 · 当日K=1~4)", [e for e in v258_80 if k_map_v258[e[0]] < 5]),
        ("⑮ 🟢 中度群体共振 (V25.8>=80 · 当日K=5~7)", [e for e in v258_80 if 5 <= k_map_v258[e[0]] < 8]),
        ("⑯ 🔥 群体大共振 (V25.8>=80 · 当日K>=8)", [e for e in v258_80 if k_map_v258[e[0]] >= 8]),
        ("⑰ 💧 模拟资金承接过滤 (V25.8>=80 · 量价流>=0)", [e for e in v258_80 if e[14] >= 0.0]),
        ("⑱ 💧 模拟资金砸盘对照 (V25.8>=80 · 量价流<-0.35)", [e for e in v258_80 if e[14] < -0.35]),
    ]
    for lbl, evs in slices:
        st = _bare_stats(evs, 0, 0)
        lines.append(
            f"  {lbl:<42} | {st['n']:>6} | {st['avg']:>+7.2f}% | {st['win']:>5.1f}% | {st['wl']:>5.2f}x | {st['pf']:>5.2f} | {st['big_l']:>6.1f}% | {st['bear']:>+8.2f}% | {st['bull']:>+8.2f}%"
        )

    lines += [
        "",
        "【表2】4 种真实买点 × 5 种真实卖点 = 20 组单笔盈亏矩阵（V25.8 现行 >=80 池 · 严格零事后补买）",
        "-" * 166,
    ]
    buy_names = [
        "B0·T0尾盘直买(14:55收盘价)",
        "B1·T1开盘直买(-2%~+1%禁高追)",
        "B2·T1严限-1%低吸(未触即弃)",
        "B3·T1严限-2%深吸(未触即弃)",
    ]
    exit_names = [
        "E0·U_SUP5(现行-3.5%/真撑/强压/5日)",
        "E1·U_HARD35(去窄真撑·纯-3.5%/5日)",
        "E2·U_HALF35_MA5(+3.5%卖半顺5日线)",
        "E3·U_SUP4_TIGHT(极紧-3%/4日)",
        "E4·U_HOLD5_PURE(纯-3.5%+满5日)",
    ]
    lines.append(f"  {'买点 × 卖点组合':<58} | {'笔数':>6} | {'单笔均盈':>8} | {'胜率%':>6} | {'盈亏比':>6} | {'PF':>5} | {'大亏<-5%':>7} | {'熊/牛均盈':>15}")
    best_cell = None
    for bi, bn in enumerate(buy_names):
        for ei, en in enumerate(exit_names):
            st = _bare_stats(v258_80, bi, ei)
            tag = f"{bn} × {en}"
            lines.append(
                f"  {tag:<58} | {st['n']:>6} | {st['avg']:>+7.2f}% | {st['win']:>5.1f}% | {st['wl']:>5.2f}x | {st['pf']:>5.2f} | {st['big_l']:>6.1f}% | {st['bear']:>+6.2f}%/{st['bull']:>+6.2f}%"
            )
            if best_cell is None or (st["n"] >= 500 and st["pf"] > best_cell[1]["pf"]):
                best_cell = (tag, st)

    # ==================== 【表3】¥100,000 实盘复利资金曲线总决战 ====================
    lines += [
        "",
        "【表3】¥100,000 实盘复利资金曲线总决战（逐年 2021~2026 明细 ＋ 0.40% 恶化费滑压测 ＋ 熊/牛分拆）",
        "-" * 166,
    ]
    cfgs = [
        # (name, kwargs)
        ("01·V25.8现行 >=80 猛攻全池 · T0×SUP5 [3仓33%·仅沪20]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, gate_mode="SH20_ONLY", max_slots=3, base_w=0.33)),
        ("02·V25.8现行 >=78 猛攻全池 · T0×SUP5 [3仓33%·仅沪20]", dict(sc_col=4, min_sc=78, buy_idx=0, exit_idx=0, gate_mode="SH20_ONLY", max_slots=3, base_w=0.33)),
        ("03·V24.6严禁亏损 >=80 全池 · T0×SUP5 [3仓33%·仅沪20]", dict(sc_col=5, min_sc=80, buy_idx=0, exit_idx=0, gate_mode="SH20_ONLY", max_slots=3, base_w=0.33)),
        ("04·打假·无今财纯量价 >=80 · T0×SUP5 [3仓33%·仅沪20]", dict(sc_col=6, min_sc=80, buy_idx=0, exit_idx=0, gate_mode="SH20_ONLY", max_slots=3, base_w=0.33)),
        ("05·V25.8现行 >=80 企稳C档 · 动态共振仓 T0×SUP5 [沪20+中1000]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("06·V24.6严禁亏损 >=80 企稳C档 · 动态共振仓 T0×SUP5 [沪20+中1000]", dict(sc_col=5, min_sc=80, buy_idx=0, exit_idx=0, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("07·V25.8现行 >=80 企稳C档 · 去窄撑HARD35 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=1, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("08·V25.8现行 >=80 企稳C档 · +3.5%卖半顺5日线 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=2, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("09·V25.8现行 >=80 企稳C档 · 极紧4日SUP4 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=3, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("10·V25.8现行 >=80 次日开盘直买(-2%~+1%) × SUP5 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=1, exit_idx=0, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("11·V25.8现行 >=80 次日严限-1%低吸 × SUP5 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=2, exit_idx=0, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("12·V25.8现行 >=80 🌊纯水下错杀(<0%) · T0×SUP5 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, only_underwater=True, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("13·V25.8现行 >=80 📈纯水上企稳(>=0%) · T0×SUP5 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, only_above=True, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("14·V25.8现行 >=80 + 模拟资金承接(>=0) · T0×SUP5 [动态仓·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, flow_min=0.0, dyn_k_mode="dyn_std", rank_mode="R_STABLE", gate_mode="SH20_Z20")),
        ("15·V25.8现行 >=80 K>=5企稳 · T0×SUP5 [3仓33%·双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, cluster_min=5, rank_mode="R_STABLE", gate_mode="SH20_Z20", max_slots=3, base_w=0.33)),
        ("16·V25.8现行 >=80 轻仓稳控(15/22/28%+4%刹) · 企稳 [双闸]", dict(sc_col=4, min_sc=80, buy_idx=0, exit_idx=0, dyn_k_mode="dyn_light", rank_mode="R_STABLE", gate_mode="SH20_Z20", dd_brake=4.0)),
    ]

    sim_results = []
    for cname, kw in cfgs:
        r0 = _sim_s3_portfolio(all_m6, br_map, **kw, extra_fee=0.0)
        r40 = _sim_s3_portfolio(all_m6, br_map, **kw, extra_fee=0.15)
        r_bear = _sim_s3_portfolio(all_m6, br_map, **kw, extra_fee=0.0, yr_filter={"2021", "2022", "2023"})
        r_bull = _sim_s3_portfolio(all_m6, br_map, **kw, extra_fee=0.0, yr_filter={"2024", "2025", "2026"})
        sim_results.append((cname, r0, r40, r_bear, r_bull, kw))
        yr_str = " | ".join(f"{y}:{v[0]:+5.1f}%(回撤-{v[1]:.1f}%/{v[2]}笔)" for y, v in r0["yr"].items())
        lines.append(f"  {cname}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{r0['tot_ret']:>+6.1f}% (期末¥{r0['final']:,.0f}) | 年化:{r0['cagr']:>+5.1f}% | 回撤:-{r0['mdd']:>4.1f}% | 卡玛:{r0['calmar']:>4.2f} | {r0['pos_yrs']}/{r0['tot_yrs']}年正 | {r0['n']}笔 胜:{r0['win']:.1f}% PF:{r0['pf']:.2f} 均持:{r0['avg_hold']:.1f}d"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{r_bear['tot_ret']:>+6.1f}%(回撤-{r_bear['mdd']:>4.1f}%/PF{r_bear['pf']:.2f}) | 牛(24~26):{r_bull['tot_ret']:>+6.1f}%(回撤-{r_bull['mdd']:>4.1f}%/PF{r_bull['pf']:.2f}) | 0.40%压测:{r40['tot_ret']:>+6.1f}%(PF{r40['pf']:.2f})"
        )
        lines.append(f"      逐年明细: {yr_str}")

    # 双剑合璧 (S1四核 + V25.8超短圣杯 C档稳健 & G档猛攻复测)
    r_c_src = sim_results[4][1]   # 05·V25.8企稳C档
    r_g_src = sim_results[0][1]   # 01·V25.8猛攻G档
    r_c_strict = sim_results[5][1]  # 06·V24.6严禁亏损企稳C档
    combos = [
        ("⚔️ C档复测(V25.8允许亏损): S1四核(45%) + V25.8企稳S3(25%×3·4%刹)", _sim_s1_s3_combo(all_s1, r_c_src["trades"], 0.45, 0.25, 3, 4.0, 0.0), _sim_s1_s3_combo(all_s1, r_c_src["trades"], 0.45, 0.25, 3, 4.0, 0.15)),
        ("⚔️ C档对照(V24.6严禁亏损): S1四核(45%) + 严禁亏损S3(25%×3·4%刹)", _sim_s1_s3_combo(all_s1, r_c_strict["trades"], 0.45, 0.25, 3, 4.0, 0.0), _sim_s1_s3_combo(all_s1, r_c_strict["trades"], 0.45, 0.25, 3, 4.0, 0.15)),
        ("⚔️ G档复测(V25.8猛攻全池): S1四核(45%) + V25.8猛攻S3(25%×3·5%刹)", _sim_s1_s3_combo(all_s1, r_g_src["trades"], 0.45, 0.25, 3, 5.0, 0.0), _sim_s1_s3_combo(all_s1, r_g_src["trades"], 0.45, 0.25, 3, 5.0, 0.15)),
    ]
    lines += [
        "",
        "【表3B】⚔️ 「四核波段 + 超短圣杯(V25.8现行)」双剑合璧复测（验证 V25.8 改亏损规则后是否仍 6/6 年全正！）",
        "-" * 166,
    ]
    for cname, c0, c40 in combos:
        yr_str = " | ".join(f"{y}:{v[0]:+5.1f}%(回撤-{v[1]:.1f}%/{v[2]}笔)" for y, v in c0["yr"].items())
        lines.append(f"  {cname}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{c0['tot_ret']:>+6.1f}% (期末¥{c0['final']:,.0f}) | 年化:{c0['cagr']:>+5.1f}% | 回撤:-{c0['mdd']:>4.1f}% | 卡玛:{c0['calmar']:>4.2f} | {c0['pos_yrs']}/{c0['tot_yrs']}年正 | 共{c0['n']}笔(S1:{c0['n_s1']}/S3:{c0['n_s3']}) 胜:{c0['win']:.1f}% PF:{c0['pf']:.2f}"
        )
        lines.append(f"    ▶ [0.40%压测] 6年:{c40['tot_ret']:>+6.1f}% (年化{c40['cagr']:+.1f}% / 回撤-{c40['mdd']:.1f}% / 卡玛{c40['calmar']:.2f} / PF{c40['pf']:.2f})")
        lines.append(f"      逐年明细: {yr_str}")

    # ==================== 【表4】2026 逐月 X 光解剖 ＋ 最赚/最亏 Top 10 交易 ====================
    lines += [
        "",
        "【表4】🔬 2026 年逐月盈亏 X 光解剖（聚焦 V25.8 现行 05·企稳C档 vs 01·猛攻G档）＋ 6年最亏/最赚 Top 10 明细",
        "-" * 166,
    ]
    mo26_c = {m: v for m, v in r_c_src["mo"].items() if m.startswith("2026-")}
    mo26_g = {m: v for m, v in r_g_src["mo"].items() if m.startswith("2026-")}
    all_m26 = sorted(set(mo26_c.keys()) | set(mo26_g.keys()))
    lines.append(f"  {'月份':<10} | {'05·企稳C档 月收益(笔/胜率)':<30} | {'01·猛攻G档 月收益(笔/胜率)':<30}")
    for m in all_m26:
        vc = mo26_c.get(m, (0.0, 0, 0.0))
        vg = mo26_g.get(m, (0.0, 0, 0.0))
        sc_t = f"{vc[0]:+6.1f}% ({vc[1]:2d}笔 / 胜{vc[2]:4.1f}%)"
        sg_t = f"{vg[0]:+6.1f}% ({vg[1]:2d}笔 / 胜{vg[2]:4.1f}%)"
        lines.append(f"  {m:<10} | {sc_t:<30} | {sg_t:<30}")

    t_sorted = sorted(r_c_src["trades"], key=lambda x: x[4])
    lines.append("  ▶ 05·V25.8企稳C档 6年单笔最亏 Top 10:")
    for t in t_sorted[:10]:
        lines.append(f"    {t[0]}→{t[1]} | {t[2]} {t[3]:<8} | 净盈亏:{t[4]:>+6.2f}% | 持{t[5]}日 | 验前{t[6]}分 | T0涨{t[7]:>+5.1f}% | {'⚠️亏损股' if t[8] else '盈利股'}")
    lines.append("  ▶ 05·V25.8企稳C档 6年单笔最赚 Top 10:")
    for t in t_sorted[-10:][::-1]:
        lines.append(f"    {t[0]}→{t[1]} | {t[2]} {t[3]:<8} | 净盈亏:{t[4]:>+6.2f}% | 持{t[5]}日 | 验前{t[6]}分 | T0涨{t[7]:>+5.1f}% | {'⚠️亏损股' if t[8] else '盈利股'}")

    # ==================== 【表5】严格 Walk-Forward 样本外盲测 ====================
    lines += [
        "",
        "【表5】严格 Walk-Forward 样本外盲测（仅用 2021~2023 熊市卡玛排 Top 4 → 冻结 → 2024~2026 牛市样本外盲测）",
        "-" * 166,
    ]
    wf_rank = sorted(sim_results, key=lambda x: x[3]["calmar"], reverse=True)[:4]
    for idx_w, (cname, r0, r40, rb, ru, _) in enumerate(wf_rank, 1):
        lines.append(
            f"  WF#{idx_w} {cname:<54} | 21~23训练:{rb['tot_ret']:>+6.1f}%(回撤-{rb['mdd']:>4.1f}% 卡玛{rb['calmar']:>4.2f}) → 24~26盲测:{ru['tot_ret']:>+6.1f}%(回撤-{ru['mdd']:>4.1f}% 卡玛{ru['calmar']:>4.2f} PF{ru['pf']:.2f}) | 6年:{r0['tot_ret']:>+6.1f}%(-{r0['mdd']:.1f}%)"
        )
    lines.append("=" * 166)

    os.makedirs(os.path.dirname(REPORT_TXT_PATH), exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    best_s3_cal = max(sim_results, key=lambda x: x[1]["calmar"])
    best_s3_ret = max(sim_results, key=lambda x: x[1]["tot_ret"])
    s_lines = [
        f"## 🔥 V25.9 超短圣杯 (V25.8现行口径) 6年零水分复测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 超短圣杯(>=78)原始事件: **{len(all_m6):,}** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 🛡️ 独立卡玛王: **{best_s3_cal[0]}** -> 6年 **{best_s3_cal[1]['tot_ret']:+.1f}%** (回撤 **-{best_s3_cal[1]['mdd']:.1f}%**, 卡玛 **{best_s3_cal[1]['calmar']:.2f}**, 0.40%压测 **{best_s3_cal[2]['tot_ret']:+.1f}%**)",
        f"- 🚀 独立收益王: **{best_s3_ret[0]}** -> 6年 **{best_s3_ret[1]['tot_ret']:+.1f}%** (回撤 -{best_s3_ret[1]['mdd']:.1f}%, 卡玛 {best_s3_ret[1]['calmar']:.2f}, 0.40%压测 **{best_s3_ret[2]['tot_ret']:+.1f}%**)",
        f"- ⚔️ C档双剑复测(V25.8): 6年 **{combos[0][1]['tot_ret']:+.1f}%** / 回撤 **-{combos[0][1]['mdd']:.1f}%** / 卡玛 **{combos[0][1]['calmar']:.2f}** / **{combos[0][1]['pos_yrs']}/{combos[0][1]['tot_yrs']}年正**",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可终审定案！",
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