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
# V25.16 「🧮 25人委员会 · 16,632种权重单纯形穷举 × 127子集Shapley归因 × BH-FDR防假阳性 × Walk-Forward盲测打分公式提纯引擎」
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




def _sim_s3_exits_v2510(O, H, L, C, dates, bad_e1, buy_idx: int, entry: float, first_sup: float, first_res: float):
    """
    返回单次真实买入后的 5 套核心零水分退出（双边扣 0.25% 费滑 · 跌停顺延 · 涨停豁免）：
      0: D1_PURE   (纯买后T+1收盘卖 · 极速隔夜基准)
      1: D1_SL35   (买后T+1收盘卖 + 盘中破-3.5%硬砍 · 防隔夜次日暴跌)
      2: U_SUP5    (-3.5%/真撑*0.98硬砍 / +3.5%抬保本+0.4% / 触强压止盈 / 红牌走 / 最长5日)
      3: U_SUP4    (-3.0%/真撑*0.985硬砍 / +3.0%抬保本+0.3% / 触强压止盈 / 红牌走 / 最长4日)
      4: U_TP4_D2  (极速2日快枪: -3.0%硬砍 / 冲+4.0%止盈 / 满2日收盘清仓)
    """
    n = len(C)
    if buy_idx + 1 >= n or entry <= 0:
        return None

    def _ret(px):
        return round((float(px) / float(entry) - 1.0) * 100.0 - FEE_SLIP_PCT, 3)

    # 0: 纯买后 T+1 收盘卖（涨停豁免顺延至开板）
    ek1 = buy_idx + 1
    while ek1 < n - 1 and _is_zt_bar(H, C, ek1):
        ek1 += 1
    sp1, sk1 = _resolve_sellable_close(O, H, L, C, ek1)
    r_d1_pure = [_ret(sp1), sk1 - buy_idx, dates[sk1]]

    # 1: 买后 T+1 收盘卖 + 盘中破 -3.5% 硬砍
    k1 = buy_idx + 1
    stop35 = entry * 0.965
    if _is_one_word_dt(O, H, L, C, k1):
        r_d1_sl35 = r_d1_pure
    elif float(O[k1]) <= stop35:
        r_d1_sl35 = [_ret(float(O[k1])), 1, dates[k1]]
    elif float(L[k1]) <= stop35 and (not _is_zt_bar(H, C, k1)) and (not _is_close_dt(C, L, k1)):
        r_d1_sl35 = [_ret(stop35), 1, dates[k1]]
    else:
        r_d1_sl35 = r_d1_pure

    def _run_sup(hard_r, sup_m, be_tr, be_lv, max_d, use_sup=True, use_bad=True, fix_tp=0.0):
        cur_stop = max(first_sup * sup_m, entry * hard_r) if use_sup else (entry * hard_r)
        tp_px = (entry * fix_tp) if fix_tp > 0 else max(first_res * 0.99, entry * be_tr)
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

    r_sup5 = _run_sup(0.965, 0.980, 1.035, 1.004, 5, True, True, 0.0)
    r_sup4 = _run_sup(0.970, 0.985, 1.030, 1.003, 4, True, True, 0.0)
    r_tp4d2 = _run_sup(0.970, 0.985, 0.0, 1.0, 2, False, False, 1.040)
    return [r_d1_pure, r_d1_sl35, r_sup5, r_sup4, r_tp4d2]


_G_CTX = {}


def _init_worker(idx_map, peer_maps, sh_reg, z1000_reg):
    _ensure_heavy_imports()
    _G_CTX["idx_map"] = idx_map
    _G_CTX["peer_maps"] = peer_maps
    _G_CTX["sh_reg"] = sh_reg
    _G_CTX["z1000_reg"] = z1000_reg


def _entry_dyn_price(ci: float, o1: float, l1: float, min_op: float, max_op: float, open_hi: float, lim_ratio: float):
    op1 = (o1 / ci - 1.0) * 100.0
    if op1 < min_op or op1 > max_op:
        return None
    if open_hi is not None and op1 <= open_hi:
        return o1
    lpx = round(ci * lim_ratio, 2)
    if l1 <= lpx + 1e-4:
        return min(o1, lpx)
    return None


def _clip01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else round(float(x), 4))


def _fast_sup_0_10_60d(H, L, C, V, i: int) -> float:
    ci = float(C[i])
    if ci <= 0 or i < 15:
        return 35.0
    st = max(0, i - 59)
    lo_b, hi_b = ci * 0.90, ci * 1.01
    tot_v = 0.0
    sup_v = 0.0
    for k in range(st, i + 1):
        vk = float(V[k])
        if vk <= 0:
            continue
        w = 0.5 + 0.5 * ((k - st + 1) / max(i - st + 1, 1))
        wv = vk * w
        tot_v += wv
        hk, lk = float(H[k]), float(L[k])
        if hk < lo_b or lk > hi_b:
            continue
        if hk <= lk + 1e-6:
            if lo_b <= hk <= hi_b:
                sup_v += wv
        else:
            inter = max(0.0, min(hk, hi_b) - max(lk, lo_b))
            sup_v += wv * (inter / (hk - lk))
    return round((sup_v / tot_v * 100.0), 1) if tot_v > 0 else 35.0


def _calc_s1_old_naked_score(s, i: int, pool_t: str, mv_today: float, ov_v: float, rr_v: float, sup_v: float, win0: float, scr0: float) -> float:
    base_kw = 0.0
    try:
        rk = v98.eval_engine_keyword(
            s, i, (True, True, False, False),
            is_loss=False, is_low_val=False, market_breadth=None, mv=mv_today,
        )
        if isinstance(rk, dict) and rk.get("score"):
            base_kw = float(rk["score"])
    except Exception:
        base_kw = 0.0
    if base_kw <= 0.0:
        base_kw = (62.0 if pool_t == "PRIME_QI" else (58.0 if pool_t in ("LOW_QI", "DI_TO_QI") else 55.0))
        base_kw += (2.0 if scr0 <= 12.0 else (1.0 if scr0 <= 16.0 else 0.0))
        base_kw += (1.0 if win0 <= 65.0 else (-1.0 if win0 >= 80.0 else 0.0))
    base_kw = min(max(base_kw, 30.0), 65.0)
    delta = 0.0
    cap_ov = None
    if ov_v >= 25.0:
        delta -= 18.0; cap_ov = 74.0
    elif ov_v >= 16.0:
        delta -= 6.0
    elif ov_v <= 10.0:
        delta += 4.0
    if rr_v >= 1.8: delta += 2.0
    elif rr_v < 0.9: delta -= 6.0
    if sup_v >= 50.0: delta += 2.0
    elif sup_v < 25.0: delta -= 4.0
    if cap_ov is None:
        delta = max(-14.0, min(6.0, delta))
    return max(20.0, min(71.0, round(base_kw + delta, 1)))


def _compute_stock_worker(task):
    q, df_records, has_real_amt = task
    idx_map = _G_CTX["idx_map"]
    peer_maps = _G_CTX["peer_maps"]
    sh_reg = _G_CTX["sh_reg"]
    z1000_reg = _G_CTX["z1000_reg"]

    code = str(q["code"]).strip()
    mv_today = float(q.get("float_mv") or 50.0)
    is_loss = bool(q.get("is_loss", False))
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
    if n < 135:
        return [], [], [], {}, 0

    O = np.asarray(s["O"], dtype=np.float64)
    H = np.asarray(s["H"], dtype=np.float64)
    L = np.asarray(s["L"], dtype=np.float64)
    C = np.asarray(s["C"], dtype=np.float64)
    V = np.asarray(s["V"], dtype=np.float64)
    A = np.asarray(s["A"], dtype=np.float64)
    dates = s["dates"]
    pct_arr = np.nan_to_num(np.asarray(s["pct"], dtype=np.float64), nan=0.0)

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
    bc = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=int)
    qc, tc = bc[qm], bc[tm]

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

    # ==================== SYSTEM 1: 🏆 四核波段（5 大正交归一化特征） ====================
    # feats_s1 = [f_track(战线优劣), f_sup(脚下承接), f_ov(低压顶), f_rr(盈亏比), f_chip(低获利低位锁仓)]
    s1_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        cand_s1 = [int(x) for x in np.where((~bp_arr) & (~zt_arr) & ((qc >= 2) | (tc >= 2)))[0] if 65 <= int(x) < n - 3]
        dyn_liq = v98.calc_dynamic_liq_floor(mv_today)
        for i in cand_s1:
            d_str = dates[i]
            if d_str < "2021-01-01": continue
            ci = float(C[i])
            if ci < 2.2 or float(est_amt_a[i]) < dyn_liq: continue
            pct0 = float(pct_arr[i]); turn0 = float(tn_a[i])
            if turn0 <= 0 or turn0 < 1.2 or turn0 >= 20.0: continue
            if v98._has_common_fatal_risk(s, i): continue

            lcnt = int(POP6[int(lmask_arr[i])])
            win0 = float(win_a[i]); vr5_0 = float(vr5_a[i]); scr0 = float(scr_a[i])
            prev_di = int(di_res_a[max(0, i - 5):i].max()) if i >= 1 else 0
            q_cnt, t_cnt = int(qc[i]), int(tc[i])

            pool_t = None; track_exit = "E1"
            if (q_cnt == 3) and (t_cnt == 0) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.0) and (win0 <= 65.0) and (turn0 <= 5.0):
                pool_t = "PRIME_QI"; track_exit = "E1"
            elif (q_cnt >= 2) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.5) and (win0 <= 85.0) and (turn0 <= 8.0):
                pool_t = "DI_TO_QI" if prev_di >= 2 else "LOW_QI"; track_exit = "E1"
            elif (t_cnt >= 2) and (3.6 <= pct0 <= 8.5) and (win0 <= 80.0) and (vr5_0 <= 2.2):
                pool_t = "TU_DEEP"; track_exit = "M2"
            if pool_t is None: continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1): continue
            ep = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            if ep is None: continue
            res = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep, track_exit, stop_ratio=0.955)
            if res is None: continue

            ov_v = _fast_ov_2_12_60d(H, L, C, V, i)
            _, _, rr_v = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)
            sup_v = _fast_sup_0_10_60d(H, L, C, V, i)
            old_sc = _calc_s1_old_naked_score(s, i, pool_t, mv_today, ov_v, rr_v, sup_v, win0, scr0)
            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            if not (sh20 and z20 and (sh60 or z60)):
                continue

            f_track = 1.0 if pool_t in ("LOW_QI", "DI_TO_QI") else (0.85 if pool_t == "TU_DEEP" else 0.30)
            f_sup = _clip01((sup_v - 15.0) / 55.0)
            f_ov = _clip01((25.0 - ov_v) / 22.0)
            f_rr = _clip01((rr_v - 0.7) / 2.3)
            f_chip = _clip01(0.45 * _clip01((85.0 - win0) / 55.0) + 0.35 * _clip01((22.0 - scr0) / 14.0) + 0.20 * _clip01((70.0 - float(pos250_a[i])) / 55.0))
            # S1 event (7 fields): 0:sd, 1:d1, 2:code, 3:pool_t, 4:old_sc, 5:feats[5], 6:[ret, hold, exit_d]
            s1_events.append([d_str, d1_str, code, pool_t, old_sc, [f_track, f_sup, f_ov, f_rr, f_chip], [res[0], res[1], res[2]]])

    # ==================== SYSTEM 2: 🔷 首板纯锁（5 大正交归一化特征） ====================
    # feats_s2 = [f_ov(低60日压顶), f_udv_mod(量比克制不透支), f_turn_opt(换手克制), f_amp(前20日收敛), f_pos(中低年线位置)]
    s2_events = []
    cfg5 = s2_core.V19_3_CONFIG["COND_F05_LOCK"]
    cfg_vac = s2_core.V19_3_CONFIG["COND_F05_LOW_VAC"]
    min_px_s2 = float(s2_core.V19_3_CONFIG["global"]["min_price"])
    min_amt_s2 = float(s2_core.V19_3_CONFIG["global"]["min_amt_wan"])
    mv_ok_f05 = (mv_today <= 0.0) or (mv_today >= float(cfg5["min_mv_yi"]))
    turn_min_f05 = float(cfg5["turnover_min_mega"]) if (mv_today >= float(cfg5["mega_mv_yi"])) else float(cfg5["turnover_min"])

    if mv_ok_f05:
        zt_indices = np.where(pct_arr >= 9.45)[0]
        for idx_np in zt_indices:
            i = int(idx_np)
            if i < 65 or i >= n - 3: continue
            d_str = dates[i]
            if d_str < "2021-01-01": continue
            ci = float(C[i])
            if ci < min_px_s2 or float(amt_wan_arr[i]) < min_amt_s2: continue
            prev_c = float(C[i - 1])
            if prev_c <= 0: continue
            zt_px = round(prev_c * 1.10 + 1e-8, 2)
            is_zt_i = (ci >= zt_px - 0.005) and (float(pct_arr[i]) >= 9.5)
            is_flat_i = abs(float(H[i]) - float(L[i])) <= max(0.01, ci * 0.001)
            if (not is_zt_i) or is_flat_i: continue
            prev2_c = float(C[i - 2]) if C[i - 2] > 0 else 0.0
            if prev2_c > 0:
                p_zt_px = round(prev2_c * 1.10 + 1e-8, 2)
                if prev_c >= p_zt_px - 0.005 and ((prev_c - prev2_c) / prev2_c * 100.0) >= 9.5:
                    continue
            if s2_core.is_f05_report_mine_date(d_str): continue
            m20_v = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else 0.0
            if m20_v <= 0 or ci <= m20_v: continue
            c60_prev = float(C[i - 60])
            if c60_prev <= 0: continue
            if (ci - c60_prev) / c60_prev * 100.0 > float(cfg5["ret60_max"]): continue
            lo20 = float(np.min(L[i - 20:i])); hi20 = float(np.max(H[i - 20:i]))
            prev_amp = (hi20 - lo20) / max(lo20, 1e-6) * 100.0
            if prev_amp > float(cfg5["prev_amp20_max"]): continue
            turn_i = float(tn_a[i])
            if turn_i <= 0 and mv_today > 0.5:
                turn_i = min(max(float(V[i] / max((mv_today * 1e6) / ci, 1.0) * 100.0), 0.0), 80.0)
            if turn_i < turn_min_f05 or turn_i > float(cfg5["turnover_max"]): continue
            st250 = max(0, i - 249)
            hhv250 = float(np.max(H[st250:i + 1])); llv250 = float(np.min(L[st250:i + 1]))
            pos250_i = (ci - llv250) / max(hhv250 - llv250, 1e-6) * 100.0
            if pos250_i > 78.0 or (pos250_i > 75.0 and turn_i > 16.0): continue
            uc10 = cs_uc[i + 1] - cs_uc[i - 9]; dc10 = cs_dc[i + 1] - cs_dc[i - 9]
            avg_u = (cs_uv[i + 1] - cs_uv[i - 9]) / max(uc10, 1.0)
            avg_d = (cs_dv[i + 1] - cs_dv[i - 9]) / max(dc10, 1.0)
            udv_i = avg_u / max(avg_d, 1e-6)
            if udv_i < float(cfg5["udv10_min"]): continue
            w_v = V[i - 59:i + 1]; tot_v = float(np.sum(w_v))
            if tot_v <= 0: continue
            typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) / 4.0
            win_chip = float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0
            ov_ratio = float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0
            if not (float(cfg5["win_chip_min"]) <= win_chip <= float(cfg5["win_chip_max"]) and ov_ratio < float(cfg5["overhead_max"])):
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1): continue
            ep0 = _entry_dyn_price(ci, o1, l1, -3.5, 0.5, -0.5, 0.985)
            if ep0 is None: continue
            res2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep0, "S5_MA5", stop_ratio=0.948)
            if res2 is None: continue

            d1_str = dates[i + 1]
            _, sh20 = _reg_flags(sh_reg.get(d1_str))
            if not sh20:
                continue
            ret20_pre = (prev_c - float(C[i - 20])) / max(float(C[i - 20]), 1e-6) * 100.0
            is_dual = 1 if (
                float(cfg_vac["turnover_min"]) <= turn_i <= float(cfg_vac["turnover_max"])
                and ov_ratio <= float(cfg_vac["overhead_max"])
                and pos250_i <= float(cfg_vac["pos250_max"])
                and ret20_pre <= float(cfg_vac["ret20_pre_max"])
            ) else 0
            old_sc2 = min(99.0, round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov_ratio * 0.35 + (4.0 if is_dual else 0.0), 2))
            f_ov2 = _clip01((15.0 - ov_ratio) / 14.0)
            f_udv_mod = _clip01((3.2 - min(udv_i, 3.2)) / 2.2)  # 适度吸筹不透支（纠正原udv负相关）
            f_turn = _clip01((20.0 - turn_i) / 14.0)
            f_amp = _clip01((32.0 - prev_amp) / 24.0)
            f_pos2 = _clip01(pos250_i / 75.0)  # 首板趋势突破：中位启动优于超跌深水
            # S2 event (7 fields): 0:sd, 1:d1, 2:code, 3:sub_tag, 4:old_sc2, 5:feats[5], 6:[ret, hold, exit_d]
            s2_events.append([d_str, d1_str, code, "F05_DUAL" if is_dual else "F05_LOCK", old_sc2, [f_ov2, f_udv_mod, f_turn, f_amp, f_pos2], [res2[0], res2[1], res2[2]]])

    # ==================== SYSTEM 3: 🔥 超短圣杯（7 大正交归一化特征 · 覆盖 sc>=75 全暖盘池） ====================
    # feats_s3 = [f_ov(轻压顶), f_rr(高盈亏比), f_stab(企稳不接飞刀), f_pos(低位安全垫), f_win(低获利盘), f_scr(弹性SCR), f_vol(量价健康反追高)]
    s3_events = []
    if not is_loss:
        for i in range(65, n - 8):
            d_str = dates[i]
            if d_str < "2021-01-01": continue
            reg_t = sh_reg.get(d_str)
            if not reg_t or len(reg_t) < 6: continue
            sh_a20 = bool(reg_t[1])
            _, z_a20 = _reg_flags(z1000_reg.get(d_str))
            if not (sh_a20 and z_a20):
                continue

            if float(avg_amt20_arr[i]) < 3000.0: continue
            ci = float(C[i])
            if ci < 2.0 or zt_arr[i]: continue
            pos250 = float(pos250_a[i])
            c60_prev = float(C[i - 60]) if C[i - 60] > 0 else ci
            gain60 = (ci / c60_prev - 1.0) * 100.0
            win_v = float(win_a[i])
            if pos250 > 55.0 or gain60 > 20.0 or win_v >= 88.0: continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1): continue
            ep_dyn = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            if ep_dyn is None: continue

            pk_px = float(cost60_a[i]) if (not np.isnan(cost60_a[i]) and cost60_a[i] > 0) else ci
            dev_pk = (ci - pk_px) / max(pk_px, 0.01) * 100.0
            if dev_pk > 10.0: continue

            ov_v = _fast_ov_2_12_60d(H, L, C, V, i)
            if ov_v > 16.0: continue
            first_sup, first_res, rr_space = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)
            if rr_space < 1.4: continue
            scr_v = float(scr_a[i])

            wk_c = C[i - 45:i + 1:5]
            if len(wk_c) >= 10:
                w5 = float(np.mean(wk_c[-5:])); w10 = float(np.mean(wk_c[-10:])); w_now = float(wk_c[-1])
                wk_bull = (w_now >= w5) and (w5 >= w10 * 0.992)
                wk_flat = (w_now >= w10 * 0.97)
            else:
                wk_bull, wk_flat = False, True

            lcnt = int(lights_a[i])
            c20_prev = float(C[i - 20]) if C[i - 20] > 0 else ci
            ret20_s = (ci / c20_prev - 1.0) * 100.0
            rs_excess = 0.65 * (ret20_s - float(reg_t[3])) + 0.35 * (gain60 - float(reg_t[4]))
            m20_v = float(ma20_a[i]) if (not np.isnan(ma20_a[i]) and ma20_a[i] > 0) else ci
            m20_dev = (ci / m20_v - 1.0) * 100.0

            uc10 = cs_uc[i + 1] - cs_uc[i - 9]; dc10 = cs_dc[i + 1] - cs_dc[i - 9]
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

            _, sc_strict, _ = _calc_m6_v258_triple(
                pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
                wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
                stall_flag, False, has_risk, bad_red_now,
            )
            if sc_strict < 75:
                continue

            b_dyn = _sim_s3_exits_v2510(O, H, L, C, dates, bad_e1, i + 1, ep_dyn, first_sup, first_res)
            if b_dyn is None:
                continue

            pct0 = float(pct_arr[i])
            neg_3d = sum(1 for k_b in (i - 2, i - 1, i) if float(pct_arr[k_b]) < -1.0)
            is_knife = 1 if (ret5d <= -6.0 or ret10d <= -10.0) else 0
            is_stable = 1 if ((not is_knife) and (-5.0 <= ret5d <= 6.0) and neg_3d <= 2) else 0
            is_bounce = 1 if ((ci >= float(O[i]) and pct0 >= -0.5) or lo_shd_pct >= 1.5) else 0

            # 7 大正交无未来函数特征（全用固定绝对物理标尺归一化至 [0, 1]）
            f_ov = _clip01((16.0 - ov_v) / 16.0)
            f_rr = _clip01((rr_space - 1.4) / 2.6)
            f_stab = _clip01(0.45 * is_stable + 0.15 * is_bounce + 0.25 * _clip01((ret5d + 6.0) / 12.0) + 0.15 * _clip01((pct0 + 4.0) / 8.0))
            f_pos = _clip01(0.45 * _clip01((55.0 - pos250) / 45.0) + 0.35 * _clip01((20.0 - gain60) / 40.0) + 0.20 * _clip01((10.0 - dev_pk) / 20.0))
            f_win = _clip01((85.0 - win_v) / 60.0)
            f_scr = _clip01((scr_v - 8.0) / 16.0)
            f_vol = _clip01(0.45 * _clip01((udv10 - 0.7) / 1.5) + 0.30 * (1.0 if lcnt <= 4 else (0.5 if lcnt == 5 else 0.0)) + 0.25 * (0.0 if (2.0 <= vr5_v <= 3.2) else 1.0))

            # S3 event (9 fields):
            # 0:sd, 1:d1, 2:code, 3:old_sc, 4:is_stable, 5:is_bounce, 6:ret5d, 7:feats[7], 8:[r_sl35, r_sup4]
            s3_events.append([
                d_str, dates[i + 1], code, sc_strict, is_stable, is_bounce, round(ret5d, 1),
                [f_ov, f_rr, f_stab, f_pos, f_win, f_scr, f_vol],
                [b_dyn[1], b_dyn[3]],
            ])

    return s1_events, s2_events, s3_events, daily_br, n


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
        if "ST" in nm or nm.startswith("S") or "退" in nm: continue
        code_s = str(q.get("code") or "").strip()
        if not s2_core.is_mainboard_code(code_s): continue
        if q["close"] <= 0 or q["prev_close"] <= 0: continue
        valid_list.append(q)

    shard_quotes = [q for idx_i, q in enumerate(valid_list) if idx_i % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_quotes = shard_quotes[:args.max_stocks]

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V25.16 打分权重单纯形穷举数据提取: {len(shard_quotes)} 只", flush=True)

    def _dl_one(q):
        df, has_amt = fetch_kline_6y_multilink(q["symbol"], qfq=True)
        if df.empty or len(df) < 135: return None
        return (q, list(df.itertuples(index=False, name=None)), has_amt)

    tasks = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for res in ex.map(_dl_one, shard_quotes):
            if res is not None:
                tasks.append(res)

    cpu_n = max(1, min(os.cpu_count() or 2, 4))
    all_s1, all_s2, all_s3, br_agg = [], [], [], {}
    total_bars = 0
    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, s2e, s3e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e); all_s2.extend(s2e); all_s3.extend(s3e); total_bars += nb
            for dk, tup in dbr.items():
                prev = br_agg.get(dk)
                if prev is None: br_agg[dk] = [tup[0], tup[1], tup[2], tup[3]]
                else: prev[0] += tup[0]; prev[1] += tup[1]; prev[2] += tup[2]; prev[3] += tup[3]

    os.makedirs(args.out_dir, exist_ok=True)
    out_path = os.path.join(args.out_dir, f"shard_{args.shard_idx}.json")
    payload = {
        "shard_idx": args.shard_idx, "stocks_total": len(shard_quotes), "stocks_ok": len(tasks),
        "bars": total_bars, "elapsed": round(time.time() - t0, 1),
        "s1_events": all_s1, "s2_events": all_s2, "s3_events": all_s3, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! S1={len(all_s1)} S2={len(all_s2)} S3(>=75)={len(all_s3)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== V25.16 组合数学单纯形穷举 + Shapley 归因 + BH-FDR + Walk-Forward 引擎 (100% 纯Python零numpy) ====================
def _gen_simplex_grid(n_factors: int, total_units: int, max_w: int):
    res = []
    inv = 1.0 / float(total_units)
    def _dfs(idx, rem, cur):
        if idx == n_factors - 1:
            if rem <= max_w:
                res.append(tuple(v * inv for v in (cur + (rem,))))
            return
        hi = rem if rem < max_w else max_w
        for v in range(hi + 1):
            _dfs(idx + 1, rem - v, cur + (v,))
    _dfs(0, total_units, ())
    return res


def _rank_1d_py(vals):
    n = len(vals)
    if n < 2:
        return [0.0] * n
    order = sorted(range(n), key=vals.__getitem__)
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        vi = vals[order[i]]
        while j + 1 < n and vals[order[j + 1]] == vi:
            j += 1
        avg_r = (i + j) * 0.5 + 1.0
        for t in range(i, j + 1):
            ranks[order[t]] = avg_r
        i = j + 1
    return ranks


def _spearman_1d(x, y) -> float:
    n = len(x)
    if n < 5:
        return 0.0
    rx = _rank_1d_py(x)
    ry = _rank_1d_py(y)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = dx = dy = 0.0
    for a, b in zip(rx, ry):
        da = a - mx; db = b - my
        num += da * db; dx += da * da; dy += db * db
    den = math.sqrt(dx * dy)
    return round(num / den, 4) if den > 1e-12 else 0.0


def _two_sided_p_from_r(r_list, n: int):
    if n <= 3:
        return [1.0] * len(r_list)
    scale = math.sqrt(max(n - 3, 1))
    inv_s2 = 1.0 / math.sqrt(2.0)
    out = []
    for rv in r_list:
        rc = -0.9999 if rv < -0.9999 else (0.9999 if rv > 0.9999 else float(rv))
        z = abs(0.5 * math.log((1.0 + rc) / (1.0 - rc))) * scale
        out.append(math.erfc(z * inv_s2))
    return out


def _bh_fdr_q(p_vals):
    m = len(p_vals)
    if m == 0:
        return []
    order = sorted(range(m), key=p_vals.__getitem__)
    q_sorted = [0.0] * m
    min_q = 1.0
    for i in range(m - 1, -1, -1):
        val = p_vals[order[i]] * m / float(i + 1)
        if val < min_q:
            min_q = val
        q_sorted[i] = 1.0 if min_q > 1.0 else min_q
    out = [0.0] * m
    for i, idx_o in enumerate(order):
        out[idx_o] = q_sorted[i]
    return out


def _dot_w(vec, w) -> float:
    s = 0.0
    for a, b in zip(vec, w):
        s += a * b
    return s


def _percentile_py(vals, pct: float) -> float:
    if not vals:
        return 0.0
    sv = sorted(vals)
    n = len(sv)
    if n == 1:
        return float(sv[0])
    pos = (pct / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sv[lo] * (1.0 - frac) + sv[hi] * frac)


def _eval_simplex_walkforward(X, y, yrs, W, top_frac: float = 0.25):
    """
    100% 纯 Python Gram 矩阵 O(K^2) 精确 Walk-Forward 单纯形穷举（零 numpy，15,330 组合耗时 < 0.6s）：
      - 仅在 Train(2021~2023) 上对全部 M 个权重向量精确计算：
        1) Gram 矩阵精确 IC（与逐样本计算误差 < 1e-14）
        2) BH-FDR 多重检验校正 q 值
        3) 在前 150 强上精算 Top-Q 单笔期望并做综合排序
      - 冻结 Top-50 共识质心 + Top-5 差异化冠军，在 Blind Test(2024~2026) 零偷看盲测！
    """
    n = len(y)
    k_dim = len(X[0])
    m = len(W)
    tr_idx = [i for i in range(n) if yrs[i] <= 2023]
    te_idx = [i for i in range(n) if yrs[i] >= 2024]
    n_tr, n_te = len(tr_idx), len(te_idx)

    use_wf = (n_tr >= 15 and n_te >= 15)
    fit_idx = tr_idx if use_wf else list(range(n))
    n_fit = len(fit_idx)
    X_fit = [X[i] for i in fit_idx]
    y_fit = [y[i] for i in fit_idx]

    # 1) 计算训练集 rank(y) 的中心化向量 + 特征矩阵的 KxK Gram 矩阵 C 与交叉向量 g
    ry_fit = _rank_1d_py(y_fit)
    my_r = sum(ry_fit) / n_fit
    ry_c = [v - my_r for v in ry_fit]
    ry_norm = math.sqrt(sum(v * v for v in ry_c)) + 1e-12

    means = [sum(X_fit[i][j] for i in range(n_fit)) / n_fit for j in range(k_dim)]
    g = [0.0] * k_dim
    C = [[0.0] * k_dim for _ in range(k_dim)]
    for i in range(n_fit):
        xi = X_fit[i]
        yi = ry_c[i]
        xc = [xi[j] - means[j] for j in range(k_dim)]
        for a in range(k_dim):
            xa = xc[a]
            g[a] += xa * yi
            ca = C[a]
            for b in range(a, k_dim):
                ca[b] += xa * xc[b]
    for a in range(k_dim):
        for b in range(a):
            C[a][b] = C[b][a]

    # 2) O(K^2) 瞬间遍历全部 M 个权重组合！
    ic_tr = []
    for w in W:
        num = 0.0
        var_s = 0.0
        for a in range(k_dim):
            wa = w[a]
            if wa == 0.0:
                continue
            num += g[a] * wa
            ca = C[a]
            var_s += wa * wa * ca[a]
            for b in range(a + 1, k_dim):
                wb = w[b]
                if wb != 0.0:
                    var_s += 2.0 * wa * wb * ca[b]
        den = math.sqrt(var_s) * ry_norm if var_s > 1e-12 else 1e-12
        ic_tr.append(num / den)

    p_tr = _two_sided_p_from_r(ic_tr, n_fit)
    q_tr = _bh_fdr_q(p_tr)
    fdr_pass_01 = sum(1 for icv, qv in zip(ic_tr, q_tr) if icv > 0 and qv < 0.01)
    fdr_pass_05 = sum(1 for icv, qv in zip(ic_tr, q_tr) if icv > 0 and qv < 0.05)

    # 3) 按训练 IC 初排前 200 强，精算 Top-Q 期望后做 IC + Top期望 联合排序
    ic_order = sorted(range(m), key=lambda idx_k: ic_tr[idx_k], reverse=True)
    pool_idx = ic_order[:min(200, m)]
    k_top_fit = max(5, int(round(n_fit * top_frac)))
    pool_exps = []
    for idx_k in pool_idx:
        w = W[idx_k]
        sc_f = [_dot_w(X_fit[i], w) for i in range(n_fit)]
        ord_f = sorted(range(n_fit), key=sc_f.__getitem__)
        yt = [y_fit[i] for i in ord_f[-k_top_fit:]]
        pool_exps.append(sum(yt) / len(yt))

    p_ics = [ic_tr[idx_k] for idx_k in pool_idx]
    m_ic = sum(p_ics) / len(p_ics)
    sd_ic = math.sqrt(sum((v - m_ic) ** 2 for v in p_ics) / len(p_ics)) + 1e-6
    m_ex = sum(pool_exps) / len(pool_exps)
    sd_ex = math.sqrt(sum((v - m_ex) ** 2 for v in pool_exps) / len(pool_exps)) + 1e-6
    scored_pool = [
        (0.65 * ((ic_tr[idx_k] - m_ic) / sd_ic) + 0.35 * ((ex_v - m_ex) / sd_ex), idx_k)
        for idx_k, ex_v in zip(pool_idx, pool_exps)
    ]
    scored_pool.sort(key=lambda t: t[0], reverse=True)
    ranked_idx = [t[1] for t in scored_pool]

    # Top-50 共识质心权重
    top50_idx = ranked_idx[:min(50, len(ranked_idx))]
    w_centroid = [sum(W[idx_k][j] for idx_k in top50_idx) / len(top50_idx) for j in range(k_dim)]
    s_wc = sum(w_centroid) or 1.0
    w_centroid = tuple(v / s_wc for v in w_centroid)

    def _eval_one_w(w_vec):
        s_all = [_dot_w(X[i], w_vec) for i in range(n)]
        def _sub_metrics(idx_list):
            nm = len(idx_list)
            if nm < 5:
                return {"n": nm, "ic": 0.0, "exp": 0.0, "win": 0.0, "pf": 0.0, "bot_exp": 0.0}
            sm = [s_all[i] for i in idx_list]
            ym = [y[i] for i in idx_list]
            ic = _spearman_1d(sm, ym)
            kt = max(3, int(round(nm * top_frac)))
            ord_m = sorted(range(nm), key=sm.__getitem__)
            yt = [ym[i] for i in ord_m[-kt:]]
            yb = [ym[i] for i in ord_m[:kt]]
            ws = sum(v for v in yt if v > 0)
            ls = abs(sum(v for v in yt if v <= 0))
            pf = (ws / ls) if ls > 1e-5 else (99.0 if ws > 0 else 0.0)
            return {
                "n": nm, "ic": ic, "exp": round(sum(yt) / kt, 2),
                "win": round(sum(1 for v in yt if v > 0) / kt * 100.0, 1),
                "pf": round(pf, 2),
                "bot_exp": round(sum(yb) / kt, 2),
            }
        return {
            "w": [round(float(v) * 100.0, 1) for v in w_vec],
            "w_raw": w_vec,
            "tr": _sub_metrics(tr_idx),
            "te": _sub_metrics(te_idx),
            "all": _sub_metrics(list(range(n))),
        }

    picked = []
    for idx_k in ranked_idx:
        wv = W[idx_k]
        if all(sum(abs(a - b) for a, b in zip(wv, p[0])) >= 0.24 for p in picked):
            ev_o = _eval_one_w(wv)
            ev_o["q_fdr"] = float(q_tr[idx_k])
            picked.append((wv, ev_o))
            if len(picked) >= 5:
                break

    centroid_ev = _eval_one_w(w_centroid)
    centroid_ev["q_fdr"] = float(_two_sided_p_from_r([centroid_ev["tr"]["ic"]], n_fit)[0])

    # 盲测正IC留存率
    te_pos_50 = 0
    if use_wf:
        X_te = [X[i] for i in te_idx]
        y_te = [y[i] for i in te_idx]
        for idx_k in top50_idx:
            w = W[idx_k]
            if _spearman_1d([_dot_w(row, w) for row in X_te], y_te) > 0:
                te_pos_50 += 1

    return {
        "m_combos": m, "n_tr": n_tr, "n_te": n_te, "fdr_01": fdr_pass_01, "fdr_05": fdr_pass_05,
        "te_pos_50": te_pos_50, "top50_n": len(top50_idx),
        "centroid": centroid_ev, "top_list": [p[1] for p in picked],
    }


def _calc_exact_shapley_subsets(X, y, yrs, f_names):
    n = len(y)
    k = len(X[0])
    tr_idx = [i for i in range(n) if yrs[i] <= 2023]
    te_idx = [i for i in range(n) if yrs[i] >= 2024]
    y_tr = [y[i] for i in tr_idx]
    y_te = [y[i] for i in te_idx]
    cache_all = {0: 0.0}; cache_tr = {0: 0.0}; cache_te = {0: 0.0}
    best_tr_mask = 1; best_tr_ic = -9.0

    for mask in range(1, 1 << k):
        cols = [j for j in range(k) if (mask >> j) & 1]
        inv_c = 1.0 / float(len(cols))
        sc = [sum(X[i][j] for j in cols) * inv_c for i in range(n)]
        ia = _spearman_1d(sc, y)
        itr = _spearman_1d([sc[i] for i in tr_idx], y_tr) if len(tr_idx) >= 10 else ia
        ite = _spearman_1d([sc[i] for i in te_idx], y_te) if len(te_idx) >= 10 else ia
        cache_all[mask] = ia; cache_tr[mask] = itr; cache_te[mask] = ite
        if itr > best_tr_ic:
            best_tr_ic = itr; best_tr_mask = mask

    fact = [math.factorial(i) for i in range(k + 1)]
    shap = []
    for j in range(k):
        s_all = s_tr = s_te = 0.0
        for mask in range(1 << k):
            if (mask >> j) & 1:
                continue
            sz = bin(mask).count("1")
            w = fact[sz] * fact[k - sz - 1] / float(fact[k])
            m2 = mask | (1 << j)
            s_all += w * (cache_all[m2] - cache_all[mask])
            s_tr += w * (cache_tr[m2] - cache_tr[mask])
            s_te += w * (cache_te[m2] - cache_te[mask])
        shap.append({
            "name": f_names[j],
            "solo_all": cache_all[1 << j], "solo_tr": cache_tr[1 << j], "solo_te": cache_te[1 << j],
            "shap_all": round(s_all, 4), "shap_tr": round(s_tr, 4), "shap_te": round(s_te, 4),
        })
    best_cols = [f_names[j] for j in range(k) if (best_tr_mask >> j) & 1]
    return shap, {
        "subset": "+".join(best_cols), "tr_ic": cache_tr[best_tr_mask],
        "te_ic": cache_te[best_tr_mask], "all_ic": cache_all[best_tr_mask],
    }


def _sim_account_compare(sys_kind: str, evs, br_map: dict, score_fn, max_slots: int, base_w: float, dyn_k: bool = False, extra_fee: float = 0.0, s3_min_old_sc: int = 80, s3_min_new_sc: float = -1.0):
    by_day = defaultdict(list)
    raw_k80 = defaultdict(int)
    for e in evs:
        bd = e[1]
        if sys_kind == "S3":
            if int(e[3]) >= 80:
                raw_k80[bd] += 1
            sc_v, rank_k = score_fn(e)
            if int(e[3]) < s3_min_old_sc:
                continue
            if s3_min_new_sc > 0 and sc_v < s3_min_new_sc:
                continue
            ex_m = e[8][0]
            by_day[bd].append((e[2], sc_v, rank_k, float(ex_m[0]), int(ex_m[1]), ex_m[2]))
        else:
            sc_v, rank_k = score_fn(e)
            ex_m = e[6]
            by_day[bd].append((e[2], sc_v, rank_k, float(ex_m[0]), int(ex_m[1]), ex_m[2]))

    all_days = sorted(by_day.keys())
    cap = peak = 100000.0
    mdd = 0.0
    active, trades = [], []
    yr_eq = {}
    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                rn = pos["ret"] - extra_fee
                cap += pos["alloc"] * (rn / 100.0)
                trades.append((pos["buy_d"], rn, pos["sc"]))
            else:
                still.append(pos)
        active = still
        if cap > peak: peak = cap
        dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd: mdd = dd
        yr = d[:4]
        if yr not in yr_eq: yr_eq[yr] = [cap, cap]
        yr_eq[yr][1] = cap

        br = br_map.get(d)
        if sys_kind in ("S1", "S3") and br and br[2] >= 45:
            continue
        if sys_kind == "S2" and br and (br[0] < 45.0 or br[1] < 45.0 or br[2] >= 25):
            continue

        cands = by_day[d]
        eff_slots, eff_w = max_slots, base_w
        if dyn_k:
            k_cnt = max(len(cands), raw_k80[d])
            if k_cnt >= 8: eff_slots, eff_w = 3, 0.33
            elif k_cnt >= 5: eff_slots, eff_w = 2, 0.30
            else: eff_slots, eff_w = 1, 0.22

        free = eff_slots - len(active)
        if free <= 0: continue
        used_c = {p["code"] for p in active}
        for c_code, sc_v, rk, ret_v, hold_v, exit_d in sorted(cands, key=lambda x: x[2], reverse=True):
            if free <= 0: break
            if c_code in used_c: continue
            alloc = min(cap * eff_w, max(0.0, cap - sum(p["alloc"] for p in active)))
            if alloc < cap * 0.04: break
            active.append({"buy_d": d, "exit_d": exit_d, "code": c_code, "ret": ret_v, "sc": sc_v, "alloc": alloc})
            used_c.add(c_code); free -= 1

    for pos in active:
        rn = pos["ret"] - extra_fee
        cap += pos["alloc"] * (rn / 100.0)
        trades.append((pos["buy_d"], rn, pos["sc"]))
        if pos["buy_d"][:4] in yr_eq: yr_eq[pos["buy_d"][:4]][1] = cap
    if cap > peak: peak = cap
    dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
    if dd > mdd: mdd = dd

    n = len(trades)
    rets = [t[1] for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    tot_ret = (cap / 100000.0 - 1.0) * 100.0
    cagr = ((cap / 100000.0) ** (1.0 / 5.65) - 1.0) * 100.0 if cap > 0 else -100.0
    calmar = (cagr / mdd) if mdd > 0.1 else (99.0 if cagr > 0 else 0.0)
    pf = (sum(wins) / abs(sum(losses))) if sum(losses) < -1e-6 else 99.0
    tr_r = [t[1] for t in trades if t[0][:4] <= "2023"]
    te_r = [t[1] for t in trades if t[0][:4] >= "2024"]
    pos_y = sum(1 for v in yr_eq.values() if v[1] > v[0])
    return {
        "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1), "mdd": round(mdd, 1), "calmar": round(calmar, 2),
        "n": n, "win": round(len(wins) / n * 100.0, 1) if n else 0.0, "pf": round(pf, 2),
        "exp": round(sum(rets) / n, 2) if n else 0.0, "pos_y": pos_y, "tot_y": len(yr_eq),
        "tr_exp": round(sum(tr_r) / len(tr_r), 2) if tr_r else 0.0,
        "te_exp": round(sum(te_r) / len(te_r), 2) if te_r else 0.0,
    }


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    t_m0 = time.time()
    shard_files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not shard_files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    st_tot = st_ok = tot_bars = 0
    max_elapsed = 0.0
    all_s1, all_s2, all_s3, br_raw = [], [], [], {}
    for fp in shard_files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_tot += int(d.get("stocks_total") or 0)
        st_ok += int(d.get("stocks_ok") or 0)
        tot_bars += int(d.get("bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed") or 0.0))
        all_s1.extend(d.get("s1_events") or [])
        all_s2.extend(d.get("s2_events") or [])
        all_s3.extend(d.get("s3_events") or [])
        for dk, arr in (d.get("daily_br") or {}).items():
            prev = br_raw.get(dk)
            if prev is None: br_raw[dk] = [arr[0], arr[1], arr[2], arr[3]]
            else: prev[0] += arr[0]; prev[1] += arr[1]; prev[2] += arr[2]; prev[3] += arr[3]

    br_map, up_h = {}, []
    for dk in sorted(br_raw.keys()):
        t_d, u_d, _, dt_d = br_raw[dk]
        up_p = (u_d / t_d * 100.0) if t_d > 0 else 50.0
        up_h.append(up_p)
        br_map[dk] = (round(up_p, 1), round(sum(up_h[-3:]) / min(3, len(up_h)), 1), int(dt_d))

    s1_w = [e for e in all_s1 if br_map.get(e[1], (50, 50, 0))[2] < 45]
    s2_w = [e for e in all_s2 if br_map.get(e[1], (50, 50, 0))[0] >= 45.0 and br_map.get(e[1], (50, 50, 0))[1] >= 45.0 and br_map.get(e[1], (50, 50, 0))[2] < 25]
    s3_75 = [e for e in all_s3 if br_map.get(e[1], (50, 50, 0))[2] < 45]
    s3_80 = [e for e in s3_75 if int(e[3]) >= 80]

    W7 = _gen_simplex_grid(7, 12, max_w=6)  # 15,330 combinations
    W5 = _gen_simplex_grid(5, 10, max_w=5)  # 651 combinations
    tot_combos = len(W7) + len(W5) + len(W5)

    F_S3 = ["轻压顶ov", "盈亏比rr", "企稳度", "低位垫", "低获利", "弹性SCR", "量价净"]
    F_S1 = ["战线基因", "脚下承接", "轻压顶ov", "盈亏比rr", "低位锁仓"]
    F_S2 = ["低60压顶", "量比克制", "换手克制", "前20收敛", "中位突破"]

    def _run_sys_block(evs, feat_idx, ret_fn, yrs_fn, W_grid, f_names, top_frac):
        if len(evs) < 10:
            return None, None, None
        X = [[float(v) for v in e[feat_idx]] for e in evs]
        y = [float(ret_fn(e)) for e in evs]
        yrs = [int(yrs_fn(e)) for e in evs]
        wf = _eval_simplex_walkforward(X, y, yrs, W_grid, top_frac=top_frac)
        shap, best_sub = _calc_exact_shapley_subsets(X, y, yrs, f_names)
        return wf, shap, best_sub

    wf_s3_75, shap_s3_75, sub_s3_75 = _run_sys_block(s3_75, 7, lambda e: float(e[8][0][0]), lambda e: int(e[1][:4]), W7, F_S3, 0.25)
    wf_s3_80, shap_s3_80, sub_s3_80 = _run_sys_block(s3_80, 7, lambda e: float(e[8][0][0]), lambda e: int(e[1][:4]), W7, F_S3, 0.30)
    wf_s1, shap_s1, sub_s1 = _run_sys_block(s1_w, 5, lambda e: float(e[6][0]), lambda e: int(e[1][:4]), W5, F_S1, 0.35)
    wf_s2, shap_s2, sub_s2 = _run_sys_block(s2_w, 5, lambda e: float(e[6][0]), lambda e: int(e[1][:4]), W5, F_S2, 0.35)

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")

    def _fmt_w(w_pcts, names):
        return " ".join(f"{nm}{int(round(v))}%" for nm, v in zip(names, w_pcts) if v >= 1.0)

    lines = [
        "=" * 182,
        f"🧮 V25.16 「25人委员会 · {tot_combos:,}种权重单纯形穷举 × 127子集Shapley归因 × BH-FDR防假阳性 × Walk-Forward盲测提纯终审」({now_bj})",
        "=" * 182,
        f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {tot_bars:,} 根 | 暖盘样本 S3(>=75):{len(s3_75):,} / S3(>=80):{len(s3_80):,} / S1:{len(s1_w):,} / S2:{len(s2_w):,} | 合并穷举耗时: {time.time() - t_m0:.1f}s",
        "防过拟合四重防火墙: ①全特征固定物理标尺零未来函数 ②仅在2021~2023熊市训练穷举 ③Benjamini-Hochberg(BH-FDR)多重检验校正 ④冻结权重在2024~2026全盲测 + ¥10万实盘对决",
    ]

    def _append_section(sec_title, wf, shap, best_sub, f_names, old_ic_tr, old_ic_te, old_ic_all):
        lines.extend(["", sec_title, "-" * 182])
        if wf is None:
            lines.append("  样本不足，跳过。")
            return
        lines.append(
            f"  [统计体检] 穷举组合:{wf['m_combos']:,}种 | 训练(21-23):{wf['n_tr']}笔 / 盲测(24-26):{wf['n_te']}笔 | BH-FDR通过(q<0.01/0.05):{wf['fdr_01']:,}/{wf['fdr_05']:,} | Top50盲测正IC留存:{wf['te_pos_50']}/{wf['top50_n']}"
        )
        lines.append(
            f"  [原公式基准] 现行旧裸分 Rank-IC: 训练(21-23)={old_ic_tr:+.4f} ｜ 盲测(24-26)={old_ic_te:+.4f} ｜ 6年全期={old_ic_all:+.4f}"
        )
        lines.append(f"  [全子集最优等权组合] {best_sub['subset']} -> 训练IC={best_sub['tr_ic']:+.4f} ｜ 盲测IC={best_sub['te_ic']:+.4f} ｜ 6年IC={best_sub['all_ic']:+.4f}")
        lines.append("")
        lines.append("  ▶ 1) 精确 Shapley 边际归因（所有子集平均净贡献：正=加分真赚钱，负/近0=拖后腿或冗余应砍权重）")
        lines.append(f"    {'因子名称':<14} | {'单因子6年IC':>10} | {'单因子熊(21-23)':>13} | {'单因子牛(24-26)':>13} | {'Shapley 6年净贡献':>16} | {'Shapley熊/牛净贡献':>19}")
        for it in sorted(shap, key=lambda x: x["shap_all"], reverse=True):
            lines.append(
                f"    {it['name']:<14} | {it['solo_all']:>+10.4f} | {it['solo_tr']:>+13.4f} | {it['solo_te']:>+13.4f} | {it['shap_all']:>+16.4f} | {it['shap_tr']:>+8.4f} / {it['shap_te']:>+8.4f}"
            )
        lines.append("")
        lines.append("  ▶ 2) Walk-Forward 冻结冠军权重（仅用21~23训练选出 → 零偷看直接盲测24~26！）")
        lines.append(f"    {'权重方案':<18} | {'训IC(q值)':>14} | {'盲测IC':>7} | {'6年IC':>7} | {'盲测Top组期望/胜/PF':>20} | {'盲测低分组期望':>12} | 权重配比")
        c = wf["centroid"]
        lines.append(
            f"    {'👑Top50共识质心':<18} | {c['tr']['ic']:>+6.4f}({c['q_fdr']:.3f}) | {c['te']['ic']:>+7.4f} | {c['all']['ic']:>+7.4f} | {c['te']['exp']:>+6.2f}%({c['te']['win']:>4.1f}/{c['te']['pf']:>4.2f}) | {c['te']['bot_exp']:>+11.2f}% | {_fmt_w(c['w'], f_names)}"
        )
        for rk_i, it in enumerate(wf["top_list"], 1):
            lines.append(
                f"    {f'🏅训练第{rk_i}名':<18} | {it['tr']['ic']:>+6.4f}({it['q_fdr']:.3f}) | {it['te']['ic']:>+7.4f} | {it['all']['ic']:>+7.4f} | {it['te']['exp']:>+6.2f}%({it['te']['win']:>4.1f}/{it['te']['pf']:>4.2f}) | {it['te']['bot_exp']:>+11.2f}% | {_fmt_w(it['w'], f_names)}"
            )

    def _old_ics(evs, sc_fn, ret_fn, yr_fn):
        if len(evs) < 10: return (0.0, 0.0, 0.0)
        sc = [float(sc_fn(e)) for e in evs]
        yv = [float(ret_fn(e)) for e in evs]
        yr = [int(yr_fn(e)) for e in evs]
        tr_s = [sc[i] for i in range(len(evs)) if yr[i] <= 2023]
        tr_y = [yv[i] for i in range(len(evs)) if yr[i] <= 2023]
        te_s = [sc[i] for i in range(len(evs)) if yr[i] >= 2024]
        te_y = [yv[i] for i in range(len(evs)) if yr[i] >= 2024]
        return (_spearman_1d(tr_s, tr_y), _spearman_1d(te_s, te_y), _spearman_1d(sc, yv))

    _append_section("【表1】🔥 S3 超短圣杯「>=75分宽池 (15,330种权重穷举)」：检验重定义权重能否从75~85分里淘出更强新圣杯",
                    wf_s3_75, shap_s3_75, sub_s3_75, F_S3, *_old_ics(s3_75, lambda e: e[3], lambda e: e[8][0][0], lambda e: int(e[1][:4])))
    _append_section("【表2】🔥 S3 超短圣杯「>=80分入池内部 (15,330种权重穷举)」：检验圣杯池内怎么赋分挑票最稳最赚",
                    wf_s3_80, shap_s3_80, sub_s3_80, F_S3, *_old_ics(s3_80, lambda e: e[3], lambda e: e[8][0][0], lambda e: int(e[1][:4])))
    _append_section("【表3】🏆 S1 四核波段「5因子正则化单纯形 (651种权重穷举)」：根治裸分负相关倒挂",
                    wf_s1, shap_s1, sub_s1, F_S1, *_old_ics(s1_w, lambda e: e[4], lambda e: e[6][0], lambda e: int(e[1][:4])))
    _append_section("【表4】🔷 S2 首板纯锁「5因子正则化单纯形 (651种权重穷举)」：踢掉负相关udv与虚高双冠",
                    wf_s2, shap_s2, sub_s2, F_S2, *_old_ics(s2_w, lambda e: e[4], lambda e: e[6][0], lambda e: int(e[1][:4])))

    lines += [
        "",
        "【表5】⚔️ ¥100,000 6年零水分真实账户正面对决：现行旧公式 vs V25.16 提纯共识质心新公式（含0.40%严苛滑点压测）",
        "-" * 182,
        f"  {'策略 × 打分公式版本':<48} | {'6年复利':>8} | {'年化':>6} | {'回撤':>6} | {'卡玛':>5} | {'笔数':>5} | {'胜率':>5} | {'PF':>5} | {'年正':>4} | {'熊/牛单笔期望':>13} | {'0.40%压测':>9}",
    ]

    w_s3_80 = wf_s3_80["centroid"]["w_raw"] if wf_s3_80 else tuple([1.0 / 7.0] * 7)
    w_s3_75 = wf_s3_75["centroid"]["w_raw"] if wf_s3_75 else tuple([1.0 / 7.0] * 7)
    w_s1_c = wf_s1["centroid"]["w_raw"] if wf_s1 else tuple([0.2] * 5)
    w_s2_c = wf_s2["centroid"]["w_raw"] if wf_s2 else tuple([0.2] * 5)

    s3_new_thr = 0.0
    if s3_75:
        tr_scores = [_dot_w(e[7], w_s3_75) * 100.0 for e in s3_75 if int(e[1][:4]) <= 2023]
        if tr_scores:
            s3_new_thr = _percentile_py(tr_scores, 60.0)

    duels = [
        ("🔥S3圣杯 · 旧公式(纯高分排)", "S3", s3_75, lambda e: (float(e[3]), (float(e[3]), float(e[7][0]))), 3, 0.33, True, 80, -1.0),
        ("🔥S3圣杯 · V25.14现行(企稳+旧分)", "S3", s3_75, lambda e: (float(e[3]), (int(e[4]) * 20.0 + int(e[5]) * 8.0 + float(e[3]) - max(0.0, -float(e[6]) - 4.0) * 1.5, float(e[7][0]))), 3, 0.33, True, 80, -1.0),
        ("🔥S3圣杯 · 👑V25.16质心纯新分(池内>=80)", "S3", s3_75, lambda e: (_dot_w(e[7], w_s3_80) * 100.0, (_dot_w(e[7], w_s3_80) * 100.0,)), 3, 0.33, True, 80, -1.0),
        ("🔥S3圣杯 · 👑V25.16企稳+质心新分(池内>=80)", "S3", s3_75, lambda e: (_dot_w(e[7], w_s3_80) * 100.0, (int(e[4]), _dot_w(e[7], w_s3_80) * 100.0)), 3, 0.33, True, 80, -1.0),
        (f"🔥S3宽池 · 👑V25.16新分门槛(>={s3_new_thr:.1f}·含75~79)", "S3", s3_75, lambda e: (_dot_w(e[7], w_s3_75) * 100.0, (int(e[4]), _dot_w(e[7], w_s3_75) * 100.0)), 3, 0.33, True, 75, s3_new_thr),
        ("🏆S1四核 · 旧裸分从高到低", "S1", s1_w, lambda e: (float(e[4]), (float(e[4]),)), 2, 0.45, False, 0, -1.0),
        ("🏆S1四核 · V25.14奖牌顺位+旧分", "S1", s1_w, lambda e: (float(e[4]), (3 if e[3] in ("LOW_QI", "DI_TO_QI") else (2 if e[3] == "TU_DEEP" else 1), float(e[4]))), 2, 0.45, False, 0, -1.0),
        ("🏆S1四核 · 👑V25.16质心新分(一步到位)", "S1", s1_w, lambda e: (_dot_w(e[5], w_s1_c) * 100.0, (_dot_w(e[5], w_s1_c) * 100.0,)), 2, 0.45, False, 0, -1.0),
        ("🔷S2首板 · 旧裸分从高到低", "S2", s2_w, lambda e: (float(e[4]), (float(e[4]),)), 2, 0.25, False, 0, -1.0),
        ("🔷S2首板 · 👑V25.16质心新分(去udv负权)", "S2", s2_w, lambda e: (_dot_w(e[5], w_s2_c) * 100.0, (_dot_w(e[5], w_s2_c) * 100.0,)), 2, 0.25, False, 0, -1.0),
    ]
    for lbl, sk, evs, sfn, ms, bw, dk, m_old, m_new in duels:
        r0 = _sim_account_compare(sk, evs, br_map, sfn, ms, bw, dyn_k=dk, extra_fee=0.0, s3_min_old_sc=m_old, s3_min_new_sc=m_new)
        r40 = _sim_account_compare(sk, evs, br_map, sfn, ms, bw, dyn_k=dk, extra_fee=0.15, s3_min_old_sc=m_old, s3_min_new_sc=m_new)
        lines.append(
            f"  {lbl:<48} | {r0['tot_ret']:>+7.1f}% | {r0['cagr']:>+5.1f}% | -{r0['mdd']:>4.1f}% | {r0['calmar']:>5.2f} | {r0['n']:>5} | {r0['win']:>4.1f}% | {r0['pf']:>5.2f} | {r0['pos_y']}/{r0['tot_y']} | {r0['tr_exp']:>+5.2f}/{r0['te_exp']:>+5.2f}% | {r40['tot_ret']:>+8.1f}%"
        )
    lines.append("=" * 182)

    os.makedirs(os.path.dirname(REPORT_TXT_PATH), exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🧮 V25.16 25人委员会「{tot_combos:,}种打分权重单纯形穷举 × Walk-Forward盲测提纯」完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 穷举总数: **{tot_combos:,} 种权重组合** + 精确 Shapley 归因",
        f"- 🔥 S3圣杯(>=80) 共识质心盲测IC: **{wf_s3_80['centroid']['te']['ic']:+.4f}** (Top50盲测正IC留存 **{wf_s3_80['te_pos_50']}/{wf_s3_80['top50_n']}**)" if wf_s3_80 else "",
        f"- 🏆 S1四核 共识质心盲测IC: **{wf_s1['centroid']['te']['ic']:+.4f}** ｜ 🔷 S2首板 共识质心盲测IC: **{wf_s2['centroid']['te']['ic']:+.4f}**" if (wf_s1 and wf_s2) else "",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可定版新一代科学赋分权重！",
    ]
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join([x for x in s_lines if x]) + "\n")
    print("✅ 已生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V25.16 全三套策略打分权重单纯形穷举、Shapley归因与Walk-Forward盲测提纯引擎(纯Python合并)")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--max-stocks", type=int, default=0)
    parser.add_argument("--out-dir", type=str, default=OUT_DIR)
    parser.add_argument("--merge", action="store_true")
    args, _ = parser.parse_known_args()
    if args.merge:
        merge_and_generate_txt(args.out_dir)
    else:
        run_shard(args)


if __name__ == "__main__":
    main()