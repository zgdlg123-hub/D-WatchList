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
# V25.15 「🔬 全三套策略(S1四核 × S2首板 × S3圣杯) 不含老王裸分单调性大考 × Spearman Rank-IC × 同日排序买法正反打假终审」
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


def _fast_sup_0_10_60d(H, L, C, V, i: int) -> float:
    """快速计算近60日脚下 [ci*0.90, ci*1.01] 筹码承接厚度(%)（严格因果）"""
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


def _calc_s1_naked_score(s, i: int, pool_t: str, mv_today: float, ov_v: float, rr_v: float, sup_v: float, lcnt: int, win0: float, scr0: float):
    """
    1:1 复刻生产环境 core_v98 + watch_dashboard 的 S1「不含老王裸分」：
      base = min(65, eval_engine_keyword()["score"]) + V25.5 筹码三因子阶梯加减分
    """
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
        # 兜底连续底座（若个别bar未触发v98内部硬门）
        base_kw = (62.0 if pool_t == "PRIME_QI" else (58.0 if pool_t in ("LOW_QI", "DI_TO_QI") else 55.0))
        base_kw += (2.0 if scr0 <= 12.0 else (1.0 if scr0 <= 16.0 else 0.0))
        base_kw += (1.0 if win0 <= 65.0 else (-1.0 if win0 >= 80.0 else 0.0))
    base_kw = min(max(base_kw, 30.0), 65.0)

    # V25.5 筹码三因子阶梯加减分（与 core_v98.apply_sys1_chip_adjustment 完全一致）
    delta = 0.0
    cap_ov = None
    if ov_v >= 25.0:
        delta -= 18.0
        cap_ov = 74.0
    elif ov_v >= 16.0:
        delta -= 6.0
    elif ov_v <= 10.0:
        delta += 4.0
    if rr_v >= 1.8:
        delta += 2.0
    elif rr_v < 0.9:
        delta -= 6.0
    if sup_v >= 50.0:
        delta += 2.0
    elif sup_v < 25.0:
        delta -= 4.0
    if cap_ov is None:
        delta = max(-14.0, min(6.0, delta))
    naked = max(20.0, min(71.0 if cap_ov is None else min(71.0, cap_ov), round(base_kw + delta, 1)))
    return round(base_kw, 1), naked


def _s3_score_bucket(sc: int) -> str:
    if sc < 65: return "B0:<65"
    if sc < 70: return "B1:65-69"
    if sc < 75: return "B2:70-74"
    if sc < 78: return "B3:75-77"
    if sc < 80: return "B4:78-79"
    if sc == 80: return "B5:80"
    if sc == 81: return "B6:81"
    if sc == 82: return "B7:82"
    if sc == 83: return "B8:83"
    return "B9:84-85"


def _add_agg(agg_map: dict, key: str, ret_v: float):
    cur = agg_map.get(key)
    is_w = 1 if ret_v > 0 else 0
    w_sum = ret_v if ret_v > 0 else 0.0
    l_sum = ret_v if ret_v <= 0 else 0.0
    big5 = 1 if ret_v >= 5.0 else 0
    deep4 = 1 if ret_v <= -4.0 else 0
    if cur is None:
        agg_map[key] = [1, is_w, ret_v, w_sum, l_sum, big5, deep4]
    else:
        cur[0] += 1
        cur[1] += is_w
        cur[2] += ret_v
        cur[3] += w_sum
        cur[4] += l_sum
        cur[5] += big5
        cur[6] += deep4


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
        return [], [], [], {}, {}, {}, 0

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
    )
    n = int(s["n"])
    if n < 135:
        return [], [], [], {}, {}, {}, 0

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

    # ==================== SYSTEM 1: 🏆 四核波段（V25.14 已砍GONG_6L · 真实裸分+筹码调整） ====================
    s1_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        cand_s1 = [int(x) for x in np.where((~bp_arr) & (~zt_arr) & ((qc >= 2) | (tc >= 2)))[0] if 65 <= int(x) < n - 3]
        dyn_liq = v98.calc_dynamic_liq_floor(mv_today)
        for i in cand_s1:
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            ci = float(C[i])
            if ci < 2.2 or float(est_amt_a[i]) < dyn_liq:
                continue
            pct0 = float(pct_arr[i])
            turn0 = float(tn_a[i])
            if turn0 <= 0 or turn0 < 1.2 or turn0 >= 20.0:
                continue
            if v98._has_common_fatal_risk(s, i):
                continue

            lcnt = int(POP6[int(lmask_arr[i])])
            win0 = float(win_a[i])
            vr5_0 = float(vr5_a[i])
            scr0 = float(scr_a[i])
            prev_di = int(di_res_a[max(0, i - 5):i].max()) if i >= 1 else 0
            q_cnt, t_cnt = int(qc[i]), int(tc[i])

            pool_t = None; track_exit = "E1"
            if (q_cnt == 3) and (t_cnt == 0) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.0) and (win0 <= 65.0) and (turn0 <= 5.0):
                pool_t = "PRIME_QI"; track_exit = "E1"
            elif (q_cnt >= 2) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.5) and (win0 <= 85.0) and (turn0 <= 8.0):
                pool_t = "DI_TO_QI" if prev_di >= 2 else "LOW_QI"; track_exit = "E1"
            elif (t_cnt >= 2) and (3.6 <= pct0 <= 8.5) and (win0 <= 80.0) and (vr5_0 <= 2.2):
                pool_t = "TU_DEEP"; track_exit = "M2"
            if pool_t is None:
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1):
                continue

            ep = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            if ep is None:
                continue
            res = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep, track_exit, stop_ratio=0.955)
            if res is None:
                continue

            ov_v = _fast_ov_2_12_60d(H, L, C, V, i)
            _, _, rr_v = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)
            sup_v = _fast_sup_0_10_60d(H, L, C, V, i)
            raw_kw_sc, naked_sc = _calc_s1_naked_score(s, i, pool_t, mv_today, ov_v, rr_v, sup_v, lcnt, win0, scr0)
            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            # S1 layout (15 fields):
            # 0:sd, 1:d1, 2:code, 3:pool_t, 4:naked_sc, 5:raw_kw_sc,
            # 6:ov, 7:rr, 8:sup, 9:pos250,
            # 10:sh20, 11:sh60, 12:z20, 13:z60, 14:[ret, hold, exit_d]
            s1_events.append([
                d_str, d1_str, code, pool_t, naked_sc, raw_kw_sc,
                ov_v, rr_v, sup_v, round(float(pos250_a[i]), 1),
                1 if sh20 else 0, 1 if sh60 else 0, 1 if z20 else 0, 1 if z60 else 0,
                [res[0], res[1], res[2]],
            ])

    # ==================== SYSTEM 2: 🔷 首板纯锁 (COND_F05_LOCK · 严格op1<=+0.5% 挂-1.5%) ====================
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
            if i < 65 or i >= n - 3:
                continue
            d_str = dates[i]
            if d_str < "2021-01-01":
                continue
            ci = float(C[i])
            if ci < min_px_s2 or float(amt_wan_arr[i]) < min_amt_s2:
                continue
            prev_c = float(C[i - 1])
            if prev_c <= 0:
                continue
            zt_px = round(prev_c * 1.10 + 1e-8, 2)
            is_zt_i = (ci >= zt_px - 0.005) and (float(pct_arr[i]) >= 9.5)
            is_flat_i = abs(float(H[i]) - float(L[i])) <= max(0.01, ci * 0.001)
            if (not is_zt_i) or is_flat_i:
                continue
            prev2_c = float(C[i - 2]) if C[i - 2] > 0 else 0.0
            if prev2_c > 0:
                p_zt_px = round(prev2_c * 1.10 + 1e-8, 2)
                if prev_c >= p_zt_px - 0.005 and ((prev_c - prev2_c) / prev2_c * 100.0) >= 9.5:
                    continue
            if s2_core.is_f05_report_mine_date(d_str):
                continue
            m20_v = float(ma20_a[i]) if not np.isnan(ma20_a[i]) else 0.0
            if m20_v <= 0 or ci <= m20_v:
                continue
            c60_prev = float(C[i - 60])
            if c60_prev <= 0:
                continue
            ret60_i = (ci - c60_prev) / c60_prev * 100.0
            if ret60_i > float(cfg5["ret60_max"]):
                continue
            lo20 = float(np.min(L[i - 20:i]))
            hi20 = float(np.max(H[i - 20:i]))
            prev_amp = (hi20 - lo20) / max(lo20, 1e-6) * 100.0
            if prev_amp > float(cfg5["prev_amp20_max"]):
                continue
            turn_i = float(tn_a[i])
            if turn_i <= 0 and mv_today > 0.5:
                turn_i = min(max(float(V[i] / max((mv_today * 1e6) / ci, 1.0) * 100.0), 0.0), 80.0)
            if turn_i < turn_min_f05 or turn_i > float(cfg5["turnover_max"]):
                continue
            st250 = max(0, i - 249)
            hhv250 = float(np.max(H[st250:i + 1]))
            llv250 = float(np.min(L[st250:i + 1]))
            pos250_i = (ci - llv250) / max(hhv250 - llv250, 1e-6) * 100.0
            if pos250_i > 78.0 or (pos250_i > 75.0 and turn_i > 16.0):
                continue
            uc10 = cs_uc[i + 1] - cs_uc[i - 9]
            dc10 = cs_dc[i + 1] - cs_dc[i - 9]
            avg_u = (cs_uv[i + 1] - cs_uv[i - 9]) / max(uc10, 1.0)
            avg_d = (cs_dv[i + 1] - cs_dv[i - 9]) / max(dc10, 1.0)
            udv_i = avg_u / max(avg_d, 1e-6)
            if udv_i < float(cfg5["udv10_min"]):
                continue
            w_v = V[i - 59:i + 1]
            tot_v = float(np.sum(w_v))
            if tot_v <= 0:
                continue
            typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) / 4.0
            win_chip = float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0
            ov_ratio = float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0
            if not (float(cfg5["win_chip_min"]) <= win_chip <= float(cfg5["win_chip_max"]) and ov_ratio < float(cfg5["overhead_max"])):
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1):
                continue

            ep0 = _entry_dyn_price(ci, o1, l1, -3.5, 0.5, -0.5, 0.985)
            if ep0 is None:
                continue
            res2 = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep0, "S5_MA5", stop_ratio=0.948)
            if res2 is None:
                continue

            ret20_pre = (prev_c - float(C[i - 20])) / max(float(C[i - 20]), 1e-6) * 100.0
            is_dual = 1 if (
                float(cfg_vac["turnover_min"]) <= turn_i <= float(cfg_vac["turnover_max"])
                and ov_ratio <= float(cfg_vac["overhead_max"])
                and pos250_i <= float(cfg_vac["pos250_max"])
                and ret20_pre <= float(cfg_vac["ret20_pre_max"])
            ) else 0
            base_sc = min(99.0, round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov_ratio * 0.35 + (4.0 if is_dual else 0.0), 2))
            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            # S2 layout (14 fields):
            # 0:sd, 1:d1, 2:code, 3:sub_tag, 4:base_sc, 5:ov_ratio, 6:udv_i, 7:turn_i, 8:pos250_i,
            # 9:sh20, 10:sh60, 11:z20, 12:z60, 13:[ret, hold, exit_d]
            s2_events.append([
                d_str, d1_str, code, "F05_DUAL" if is_dual else "F05_LOCK", base_sc,
                round(ov_ratio, 1), round(udv_i, 2), round(turn_i, 1), round(pos250_i, 1),
                1 if sh20 else 0, 1 if sh60 else 0, 1 if z20 else 0, 1 if z60 else 0,
                [res2[0], res2[1], res2[2]],
            ])

    # ==================== SYSTEM 3: 🔥 超短圣杯 / 诊股全谱裸分单调性大考 ====================
    # - 全部低位轻压候选 (sc_strict >= 40) 实时写入 s3_agg_sl35 / s3_agg_sup4（全谱零采样误差、零JSON膨胀）
    # - sc_strict >= 80 完整输出 s3_events 用于 ¥100,000 真实账户 4 大排序法正反打假！
    s3_events = []
    s3_agg_sl35 = {}
    s3_agg_sup4 = {}
    if not is_loss:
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

            if float(avg_amt20_arr[i]) < 3000.0:
                continue
            ci = float(C[i])
            if ci < 2.0 or zt_arr[i]:
                continue
            pos250 = float(pos250_a[i])
            c60_prev = float(C[i - 60]) if C[i - 60] > 0 else ci
            gain60 = (ci / c60_prev - 1.0) * 100.0
            win_v = float(win_a[i])
            if pos250 > 55.0 or gain60 > 20.0 or win_v >= 88.0:
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1):
                continue

            ep_dyn = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            if ep_dyn is None:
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

            _, sc_strict, _ = _calc_m6_v258_triple(
                pos250, dev_pk, gain60, win_v, ov_v, rr_space, scr_v,
                wk_bull, wk_flat, lcnt, rs_excess, m20_dev, udv10, vr5_v,
                stall_flag, False, has_risk, bad_red_now,
            )

            b_dyn = _sim_s3_exits_v2510(O, H, L, C, dates, bad_e1, i + 1, ep_dyn, first_sup, first_res)
            if b_dyn is None:
                continue

            pct0 = float(pct_arr[i])
            neg_3d = sum(1 for k_b in (i - 2, i - 1, i) if float(pct_arr[k_b]) < -1.0)
            is_knife = 1 if (ret5d <= -6.0 or ret10d <= -10.0) else 0
            is_stable = 1 if ((not is_knife) and (-5.0 <= ret5d <= 6.0) and neg_3d <= 2) else 0
            is_bounce = 1 if ((ci >= float(O[i]) and pct0 >= -0.5) or lo_shd_pct >= 1.5) else 0

            # 全谱裸分分档聚合（仅在双指数暖盘日统计，与实盘完全同口径；同时区分全样本 vs 企稳 vs 飞刀，熊 vs 牛）
            if sh_a20 and z_a20:
                bk = _s3_score_bucket(sc_strict)
                per = "BEAR" if d_str[:4] <= "2023" else "BULL"
                stb_k = "STB" if is_stable else "KNF"
                r_sl35 = float(b_dyn[1][0])
                r_sup4 = float(b_dyn[3][0])
                for gk in (f"{bk}|ALL|ALL", f"{bk}|ALL|{per}", f"{bk}|{stb_k}|ALL"):
                    _add_agg(s3_agg_sl35, gk, r_sl35)
                    _add_agg(s3_agg_sup4, gk, r_sup4)

            if sc_strict >= 80:
                # S3 layout (16 fields):
                # 0:sd, 1:d1, 2:code, 3:sc_strict, 4:ov, 5:rr, 6:pos250, 7:ret5d, 8:pct0,
                # 9:is_stable, 10:is_bounce, 11:sh20, 12:sh60, 13:z20, 14:z60, 15:[r_sl35, r_pure, r_sup4]
                s3_events.append([
                    d_str, dates[i + 1], code, sc_strict,
                    round(ov_v, 1), round(rr_space, 2), round(pos250, 1), round(ret5d, 1), round(pct0, 2),
                    is_stable, is_bounce, sh_a20, sh_a60, z_a20, z_a60,
                    [b_dyn[1], b_dyn[0], b_dyn[3]],
                ])

    return s1_events, s2_events, s3_events, s3_agg_sl35, s3_agg_sup4, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V25.15 裸分单调性与排序打假大考: {len(shard_quotes)} 只 (workers={args.workers})", flush=True)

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

    cpu_n = max(1, min(os.cpu_count() or 2, 4))
    all_s1, all_s2, all_s3 = [], [], []
    agg_sl35, agg_sup4, br_agg = {}, {}, {}
    total_bars = 0

    def _merge_agg_into(dst, src):
        for k, v in src.items():
            cur = dst.get(k)
            if cur is None: dst[k] = list(v)
            else:
                for idx_j in range(len(v)):
                    cur[idx_j] += v[idx_j]

    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, s2e, s3e, a1, a2, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
            all_s2.extend(s2e)
            all_s3.extend(s3e)
            _merge_agg_into(agg_sl35, a1)
            _merge_agg_into(agg_sup4, a2)
            total_bars += nb
            for dk, tup in dbr.items():
                prev = br_agg.get(dk)
                if prev is None: br_agg[dk] = [tup[0], tup[1], tup[2], tup[3]]
                else: prev[0] += tup[0]; prev[1] += tup[1]; prev[2] += tup[2]; prev[3] += tup[3]

    os.makedirs(args.out_dir, exist_ok=True)
    out_path = os.path.join(args.out_dir, f"shard_{args.shard_idx}.json")
    payload = {
        "shard_idx": args.shard_idx, "stocks_total": len(shard_quotes), "stocks_ok": len(tasks),
        "bars": total_bars, "elapsed": round(time.time() - t0, 1),
        "s1_events": all_s1, "s2_events": all_s2, "s3_events": all_s3,
        "s3_agg_sl35": agg_sl35, "s3_agg_sup4": agg_sup4, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | S1={len(all_s1)} S2={len(all_s2)} S3={len(all_s3)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== V25.15 裸分单调性、Spearman Rank-IC 与排序打假统计引擎 ====================
def _avg_ranks(vals):
    n = len(vals)
    order = sorted(range(n), key=lambda k: vals[k])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg_r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_r
        i = j + 1
    return ranks


def _pearson(xs, ys):
    n = len(xs)
    if n < 5:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return round(num / (dx * dy), 4) if (dx > 1e-12 and dy > 1e-12) else 0.0


def _spearman(xs, ys):
    if len(xs) < 5:
        return 0.0
    return _pearson(_avg_ranks(xs), _avg_ranks(ys))


def _fmt_agg_row(lbl: str, a_all, a_bear=None, a_bull=None):
    def _stat(a):
        if not a or a[0] <= 0:
            return (0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        n, nw, s_ret, s_w, s_l, b5, d4 = a
        nl = n - nw
        win = nw / n * 100.0
        exp = s_ret / n
        aw = (s_w / nw) if nw > 0 else 0.0
        al = (s_l / nl) if nl > 0 else 0.0
        pf = (s_w / abs(s_l)) if s_l < -1e-6 else (99.0 if s_w > 0 else 0.0)
        return (n, win, exp, pf, aw, al, b5 / n * 100.0, d4 / n * 100.0)
    n, win, exp, pf, aw, al, p5, d4 = _stat(a_all)
    b_txt = ""
    if a_bear is not None and a_bull is not None:
        nb, wb, eb, pfb, *_ = _stat(a_bear)
        nu, wu, eu, pfu, *_ = _stat(a_bull)
        b_txt = f" | {eb:>+5.2f}%({wb:>4.1f}/{pfb:>4.2f}) | {eu:>+5.2f}%({wu:>4.1f}/{pfu:>4.2f})"
    return f"  {lbl:<24} | {n:>6} | {win:>5.1f}% | {exp:>+6.2f}% | {pf:>5.2f} | {aw:>+5.2f}/{al:>+5.2f} | {p5:>5.1f}% | {d4:>5.1f}%{b_txt}"


def _agg_from_rets(rets):
    a = [0, 0, 0.0, 0.0, 0.0, 0, 0]
    for r in rets:
        a[0] += 1
        if r > 0: a[1] += 1; a[3] += r
        else: a[4] += r
        a[2] += r
        if r >= 5.0: a[5] += 1
        if r <= -4.0: a[6] += 1
    return a


def _det_hash_key(d_str: str, code: str) -> int:
    h = 2166136261
    for ch in f"{d_str}_{code}":
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return h


def _sim_rank_test(sys_kind: str, evs, br_map: dict, rank_mode: str, e_idx: int = 0, max_slots: int = 2, base_w: float = 0.45, dyn_k: bool = False):
    """
    同日多票挑票排序法正面对决：
      - HIGH_SCORE : 裸分从高到低买
      - LOW_SCORE  : 裸分从低到高买（反向打假！）
      - RANDOM     : 确定性伪随机盲选
      - V2514_RULE : 实盘 V25.14 规则（S3=企稳优先+高分 / S1=🥇低灯启>🥈强突/纯启+同牌高分 / S2=👑双冠+高分）
      - STB_LOW    : S3 专用：企稳优先 + 同档内故意低分优先（检验企稳内部裸分是否还有效）
    """
    by_day = defaultdict(list)
    raw_k = defaultdict(int)
    for e in evs:
        bd = e[1]
        if sys_kind == "S3":
            raw_k[bd] += 1
            ex_m = e[15][e_idx]
            if ex_m is None: continue
            sc = float(e[3])
            is_stb = int(e[9]); is_bnc = int(e[10]); ret5d = float(e[7]); pct0 = float(e[8]); ov = float(e[4])
            flags = (bool(e[11]), bool(e[12]), bool(e[13]), bool(e[14]))
            if rank_mode == "HIGH_SCORE":
                rk = (sc, -ov)
            elif rank_mode == "LOW_SCORE":
                rk = (-sc, ov)
            elif rank_mode == "RANDOM":
                rk = (_det_hash_key(bd, e[2]),)
            elif rank_mode == "STB_LOW":
                rk = (is_stb, -sc)
            else:  # V2514_RULE
                rk = (is_stb * 20.0 + is_bnc * 8.0 + sc - max(0.0, -ret5d - 4.0) * 1.5 - max(0.0, -pct0 - 2.0) * 2.0, -ov)
            by_day[bd].append((e[2], sc, rk, flags, float(ex_m[0]), int(ex_m[1]), ex_m[2]))
        elif sys_kind == "S1":
            ex_m = e[14]
            sc = float(e[4]); pt = str(e[3])
            flags = (bool(e[10]), bool(e[11]), bool(e[12]), bool(e[13]))
            medal_w = 3 if pt in ("LOW_QI", "DI_TO_QI") else (2 if pt == "TU_DEEP" else 1)
            if rank_mode == "HIGH_SCORE":
                rk = (sc, -float(e[6]))
            elif rank_mode == "LOW_SCORE":
                rk = (-sc, float(e[6]))
            elif rank_mode == "RANDOM":
                rk = (_det_hash_key(bd, e[2]),)
            else:  # V2514_RULE
                rk = (medal_w, sc, -float(e[6]))
            by_day[bd].append((e[2], sc, rk, flags, float(ex_m[0]), int(ex_m[1]), ex_m[2]))
        else:  # S2
            ex_m = e[13]
            sc = float(e[4]); is_d = 1 if str(e[3]) == "F05_DUAL" else 0
            flags = (bool(e[9]), bool(e[10]), bool(e[11]), bool(e[12]))
            if rank_mode == "HIGH_SCORE":
                rk = (sc, -float(e[5]))
            elif rank_mode == "LOW_SCORE":
                rk = (-sc, float(e[5]))
            elif rank_mode == "RANDOM":
                rk = (_det_hash_key(bd, e[2]),)
            else:  # V2514_RULE
                rk = (is_d, sc, -float(e[5]))
            by_day[bd].append((e[2], sc, rk, flags, float(ex_m[0]), int(ex_m[1]), ex_m[2]))

    all_days = sorted(by_day.keys())
    cap = peak = 100000.0
    mdd = 0.0
    active, trades = [], []
    yr_eq = {}
    multi_days = 0
    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                cap += pos["alloc"] * (pos["ret"] / 100.0)
                trades.append((pos["buy_d"], pos["ret"], pos["sc"]))
            else:
                still.append(pos)
        active = still
        if cap > peak: peak = cap
        dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd: mdd = dd
        yr = d[:4]
        if yr not in yr_eq: yr_eq[yr] = [cap, cap]
        yr_eq[yr][1] = cap

        cands = by_day[d]
        sh20, sh60, z20, z60 = cands[0][3]
        br = br_map.get(d)
        if sys_kind == "S1":
            if not (sh20 and z20 and (sh60 or z60)): continue
            if br and br[2] >= 45: continue
        elif sys_kind == "S2":
            if not sh20: continue
            if br and (br[0] < 45.0 or br[1] < 45.0 or br[2] >= 25): continue
        else:
            if not (sh20 and z20): continue
            if br and br[2] >= 45: continue

        eff_slots, eff_w = max_slots, base_w
        if dyn_k:
            k_cnt = max(len(cands), raw_k[d])
            if k_cnt >= 8: eff_slots, eff_w = 3, 0.33
            elif k_cnt >= 5: eff_slots, eff_w = 2, 0.30
            else: eff_slots, eff_w = 1, 0.22

        free = eff_slots - len(active)
        if free <= 0:
            continue
        if len(cands) > free:
            multi_days += 1
        used_c = {p["code"] for p in active}
        for c_code, sc, rk, _, ret_v, hold_v, exit_d in sorted(cands, key=lambda x: x[2], reverse=True):
            if free <= 0: break
            if c_code in used_c: continue
            alloc = min(cap * eff_w, max(0.0, cap - sum(p["alloc"] for p in active)))
            if alloc < cap * 0.04: break
            active.append({"buy_d": d, "exit_d": exit_d, "code": c_code, "ret": ret_v, "sc": sc, "alloc": alloc})
            used_c.add(c_code)
            free -= 1

    for pos in active:
        cap += pos["alloc"] * (pos["ret"] / 100.0)
        trades.append((pos["buy_d"], pos["ret"], pos["sc"]))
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
    pos_y = sum(1 for v in yr_eq.values() if v[1] > v[0])
    bear_r = [t[1] for t in trades if t[0][:4] <= "2023"]
    bull_r = [t[1] for t in trades if t[0][:4] >= "2024"]
    return {
        "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1), "mdd": round(mdd, 1), "calmar": round(calmar, 2),
        "n": n, "win": round(len(wins) / n * 100.0, 1) if n else 0.0, "pf": round(pf, 2),
        "exp": round(sum(rets) / n, 2) if n else 0.0, "avg_sc": round(sum(t[2] for t in trades) / n, 1) if n else 0.0,
        "pos_y": pos_y, "tot_y": len(yr_eq), "multi_days": multi_days,
        "bear_exp": round(sum(bear_r) / len(bear_r), 2) if bear_r else 0.0,
        "bull_exp": round(sum(bull_r) / len(bull_r), 2) if bull_r else 0.0,
    }


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    shard_files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not shard_files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    st_tot = st_ok = tot_bars = 0
    max_elapsed = 0.0
    all_s1, all_s2, all_s3 = [], [], []
    agg_sl35, agg_sup4, br_raw = {}, {}, {}

    def _m_agg(dst, src):
        for k, v in (src or {}).items():
            cur = dst.get(k)
            if cur is None: dst[k] = list(v)
            else:
                for idx_j in range(len(v)):
                    cur[idx_j] += v[idx_j]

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
        _m_agg(agg_sl35, d.get("s3_agg_sl35"))
        _m_agg(agg_sup4, d.get("s3_agg_sup4"))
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

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")

    # 仅保留暖盘有效买点样本做截面打分相关性审计（与实盘总闸完全一致）
    s1_warm = [e for e in all_s1 if e[10] and e[12] and (e[11] or e[13]) and (br_map.get(e[1], (50, 50, 0))[2] < 45)]
    s2_warm = [e for e in all_s2 if e[9] and (br_map.get(e[1], (50, 50, 0))[0] >= 45.0) and (br_map.get(e[1], (50, 50, 0))[1] >= 45.0) and (br_map.get(e[1], (50, 50, 0))[2] < 25)]
    s3_warm = [e for e in all_s3 if e[11] and e[13] and (br_map.get(e[1], (50, 50, 0))[2] < 45)]

    ic_s1 = _spearman([e[4] for e in s1_warm], [e[14][0] for e in s1_warm])
    ic_s1_raw = _spearman([e[5] for e in s1_warm], [e[14][0] for e in s1_warm])
    ic_s2 = _spearman([e[4] for e in s2_warm], [e[13][0] for e in s2_warm])
    ic_s3_sl = _spearman([e[3] for e in s3_warm], [e[15][0][0] for e in s3_warm])
    ic_s3_stb = _spearman([e[3] for e in s3_warm if e[9] == 1], [e[15][0][0] for e in s3_warm if e[9] == 1])
    ic_s3_s4 = _spearman([e[3] for e in s3_warm], [e[15][2][0] for e in s3_warm])

    lines = [
        "=" * 176,
        f"🔬 V25.15 「全三套策略不含老王裸分单调性大考 × Spearman Rank-IC × 同日排序买法正反打假终审」({now_bj})",
        "=" * 176,
        f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {tot_bars:,} 根 | 暖盘成交样本 S1:{len(s1_warm):,} / S2:{len(s2_warm):,} / S3(>=80):{len(s3_warm):,} | 最慢分片: {max_elapsed:.1f}s",
        "统一V25.14零水分规则: 09:25动态低吸(未触即弃) · 双边扣0.25%费滑 · 严禁亏损/ST · 全部在各自大盘暖盘闸开启日内检验！",
        "",
        "【表1】🔥 S3 超短圣杯/诊股「不含老王裸分 (满分85) 全谱单调性大考」[动态挂-1.2% → 隔夜+破-3.5%硬砍]",
        f"  入池(>=80)裸分 Rank-IC: 全池={ic_s3_sl:+.4f} ｜ 仅企稳={ic_s3_stb:+.4f} ｜ 4日波段={ic_s3_s4:+.4f}",
        "-" * 176,
        f"  {'S3不含老王裸分分档':<24} | {'样本数':>6} | {'胜率':>6} | {'单笔期望':>7} | {'PF':>5} | {'均盈/均亏':>11} | {'大赚>=5':>6} | {'深亏<-4':>6} | {'熊(21-23)期望/胜/PF':>19} | {'牛(24-26)期望/胜/PF':>19}",
    ]
    s3_bks = [
        ("B0:<65", "<65分 (未达标弱股)"),
        ("B1:65-69", "65~69分 (普通观察)"),
        ("B2:70-74", "70~74分 (中等池)"),
        ("B3:75-77", "75~77分 (次优边缘)"),
        ("B4:78-79", "78~79分 (门外准圣杯)"),
        ("B5:80", "80分 (圣杯门槛)"),
        ("B6:81", "81分 (圣杯中档)"),
        ("B7:82", "82分 (圣杯高档)"),
        ("B8:83", "83分 (圣杯极高)"),
        ("B9:84-85", "84~85分 (满血封顶)"),
    ]
    _z = [0, 0, 0.0, 0.0, 0.0, 0, 0]
    for bk, blbl in s3_bks:
        lines.append(_fmt_agg_row(blbl, agg_sl35.get(f"{bk}|ALL|ALL") or _z, agg_sl35.get(f"{bk}|ALL|BEAR") or _z, agg_sl35.get(f"{bk}|ALL|BULL") or _z))

    lines += [
        "",
        "  ▶ 【表1B】剥离「暴跌飞刀」后，只看 🛡️ 企稳非飞刀 vs ⚡ 暴跌飞刀 在 80~85 分内部，是不是越靠近 85 分越赚钱？",
        "-" * 176,
        f"  {'S3入池细分(企稳 vs 飞刀)':<24} | {'样本数':>6} | {'胜率':>6} | {'单笔期望':>7} | {'PF':>5} | {'均盈/均亏':>11} | {'大赚>=5':>6} | {'深亏<-4':>6}",
    ]
    for bk, blbl in s3_bks[5:]:
        sn = blbl.split(" ")[0]
        lines.append(_fmt_agg_row(f"🛡️企稳 · {sn}", agg_sl35.get(f"{bk}|STB|ALL") or _z))
    for bk, blbl in s3_bks[5:]:
        sn = blbl.split(" ")[0]
        lines.append(_fmt_agg_row(f"⚡飞刀 · {sn}", agg_sl35.get(f"{bk}|KNF|ALL") or _z))

    lines += [
        "",
        "  ▶ 【表1C】对照验证：S3 走「4日撑压闭环」时的全谱裸分单调性（检验长拿几天是不是同样分越高越强）",
        "-" * 176,
        f"  {'S3裸分分档(4日闭环)':<24} | {'样本数':>6} | {'胜率':>6} | {'单笔期望':>7} | {'PF':>5} | {'均盈/均亏':>11} | {'大赚>=5':>6} | {'深亏<-4':>6} | {'熊(21-23)期望/胜/PF':>19} | {'牛(24-26)期望/胜/PF':>19}",
    ]
    for bk, blbl in s3_bks:
        lines.append(_fmt_agg_row(blbl, agg_sup4.get(f"{bk}|ALL|ALL") or _z, agg_sup4.get(f"{bk}|ALL|BEAR") or _z, agg_sup4.get(f"{bk}|ALL|BULL") or _z))

    # 【表2】🏆 S1 四核波段不含老王裸分单调性
    lines += [
        "",
        "【表2】🏆 S1 四核波段「不含老王裸分（关键词底座+V25.5筹码三因子调整）」单调性大考 [已砍6灯攻 · 暖盘动态挂-1.2%]",
        f"  S1 裸分(含筹码调) Rank-IC = {ic_s1:+.4f} ｜ 纯关键词底座(无筹码调) Rank-IC = {ic_s1_raw:+.4f}",
        "-" * 176,
        f"  {'S1裸分分档 / 子战线':<24} | {'样本数':>6} | {'胜率':>6} | {'单笔期望':>7} | {'PF':>5} | {'均盈/均亏':>11} | {'大赚>=5':>6} | {'深亏<-4':>6} | {'熊(21-23)期望/胜/PF':>19} | {'牛(24-26)期望/胜/PF':>19}",
    ]
    s1_buckets = [
        ("<=54分 (含重压扣分)", lambda e: e[4] <= 54.0),
        ("55~59分 (中低裸分)", lambda e: 54.0 < e[4] <= 59.0),
        ("60~63分 (中档裸分)", lambda e: 59.0 < e[4] <= 63.0),
        ("64~67分 (高档裸分)", lambda e: 63.0 < e[4] <= 67.0),
        (">=68分 (顶配裸分)", lambda e: e[4] > 67.0),
        ("— 子战线:低灯/底转(高分)", lambda e: e[3] in ("LOW_QI", "DI_TO_QI") and e[4] >= 62.0),
        ("— 子战线:低灯/底转(低分)", lambda e: e[3] in ("LOW_QI", "DI_TO_QI") and e[4] < 62.0),
        ("— 子战线:强突深水(高分)", lambda e: e[3] == "TU_DEEP" and e[4] >= 60.0),
        ("— 子战线:强突深水(低分)", lambda e: e[3] == "TU_DEEP" and e[4] < 60.0),
        ("— 子战线:封神纯启(全部)", lambda e: e[3] == "PRIME_QI"),
    ]
    for lbl, pred in s1_buckets:
        sub = [e for e in s1_warm if pred(e)]
        lines.append(_fmt_agg_row(
            lbl,
            _agg_from_rets([e[14][0] for e in sub]),
            _agg_from_rets([e[14][0] for e in sub if e[1][:4] <= "2023"]),
            _agg_from_rets([e[14][0] for e in sub if e[1][:4] >= "2024"]),
        ))

    # 【表3】🔷 S2 首板纯锁不含老王裸分单调性
    lines += [
        "",
        "【表3】🔷 S2 首板纯锁「不含老王裸分 (`base_sc`)」单调性大考 [暖盘严格op1<=+0.5% 挂-1.5% × S5守5日线]",
        f"  S2 裸分 Rank-IC = {ic_s2:+.4f}",
        "-" * 176,
        f"  {'S2裸分分档 / 双冠对照':<24} | {'样本数':>6} | {'胜率':>6} | {'单笔期望':>7} | {'PF':>5} | {'均盈/均亏':>11} | {'大赚>=5':>6} | {'深亏<-4':>6} | {'熊(21-23)期望/胜/PF':>19} | {'牛(24-26)期望/胜/PF':>19}",
    ]
    s2_buckets = [
        ("<91分 (偏低裸分)", lambda e: e[4] < 91.0),
        ("91~93分 (中低裸分)", lambda e: 91.0 <= e[4] < 93.0),
        ("93~95分 (中高裸分)", lambda e: 93.0 <= e[4] < 95.0),
        (">=95分 (顶配高分)", lambda e: e[4] >= 95.0),
        ("— 👑双冠(F05_DUAL)", lambda e: e[3] == "F05_DUAL"),
        ("— 🛡️单锁(F05_LOCK)", lambda e: e[3] == "F05_LOCK"),
    ]
    for lbl, pred in s2_buckets:
        sub = [e for e in s2_warm if pred(e)]
        lines.append(_fmt_agg_row(
            lbl,
            _agg_from_rets([e[13][0] for e in sub]),
            _agg_from_rets([e[13][0] for e in sub if e[1][:4] <= "2023"]),
            _agg_from_rets([e[13][0] for e in sub if e[1][:4] >= "2024"]),
        ))

    # 【表4】⚔️ ¥100,000 实盘同日多票「挑票排序法」正反打假总决赛！
    lines += [
        "",
        "【表4】⚔️ ¥100,000 实盘同日多票「挑票排序法」正反打假总决赛（钱不够全买时：高分优先 vs 故意低分优先 vs 随机盲选 vs V25.14现行排序）",
        "-" * 176,
        f"  {'系统 × 同日挑票排序法':<44} | {'6年复利':>8} | {'年化':>6} | {'回撤':>6} | {'卡玛':>5} | {'笔数(多票日)':>11} | {'胜率':>5} | {'PF':>5} | {'均分':>5} | {'年正':>4} | {'熊期望/牛期望':>13}",
    ]
    rank_tests = [
        ("🔥S3圣杯(隔夜硬砍) · 📈 纯高分优先", "S3", all_s3, "HIGH_SCORE", 0, 3, 0.33, True),
        ("🔥S3圣杯(隔夜硬砍) · 📉 故意低分优先(打假)", "S3", all_s3, "LOW_SCORE", 0, 3, 0.33, True),
        ("🔥S3圣杯(隔夜硬砍) · 🎲 随机盲选对照", "S3", all_s3, "RANDOM", 0, 3, 0.33, True),
        ("🔥S3圣杯(隔夜硬砍) · 🛡️ V25.14企稳优先+高分", "S3", all_s3, "V2514_RULE", 0, 3, 0.33, True),
        ("🔥S3圣杯(隔夜硬砍) · 🔬 企稳优先+故意低分", "S3", all_s3, "STB_LOW", 0, 3, 0.33, True),
        ("🏆S1四核(动态-1.2) · 📈 纯裸分从高到低", "S1", all_s1, "HIGH_SCORE", 0, 2, 0.45, False),
        ("🏆S1四核(动态-1.2) · 📉 故意裸分从低到高", "S1", all_s1, "LOW_SCORE", 0, 2, 0.45, False),
        ("🏆S1四核(动态-1.2) · 🎲 随机盲选对照", "S1", all_s1, "RANDOM", 0, 2, 0.45, False),
        ("🏆S1四核(动态-1.2) · 🥇 V25.14奖牌顺位+高分", "S1", all_s1, "V2514_RULE", 0, 2, 0.45, False),
        ("🔷S2首板(严挂-1.5) · 📈 纯裸分从高到低", "S2", all_s2, "HIGH_SCORE", 0, 2, 0.25, False),
        ("🔷S2首板(严挂-1.5) · 📉 故意裸分从低到高", "S2", all_s2, "LOW_SCORE", 0, 2, 0.25, False),
        ("🔷S2首板(严挂-1.5) · 🎲 随机盲选对照", "S2", all_s2, "RANDOM", 0, 2, 0.25, False),
        ("🔷S2首板(严挂-1.5) · 👑 V25.14双冠+高分", "S2", all_s2, "V2514_RULE", 0, 2, 0.25, False),
    ]
    rk_res = {}
    for lbl, sk, evs, rm, eidx, ms, bw, dk in rank_tests:
        rr = _sim_rank_test(sk, evs, br_map, rm, e_idx=eidx, max_slots=ms, base_w=bw, dyn_k=dk)
        rk_res[lbl] = rr
        lines.append(
            f"  {lbl:<44} | {rr['tot_ret']:>+7.1f}% | {rr['cagr']:>+5.1f}% | -{rr['mdd']:>4.1f}% | {rr['calmar']:>5.2f} | {rr['n']:>4}({rr['multi_days']:>3}d) | {rr['win']:>4.1f}% | {rr['pf']:>5.2f} | {rr['avg_sc']:>5.1f} | {rr['pos_y']}/{rr['tot_y']} | {rr['bear_exp']:>+5.2f}/{rr['bull_exp']:>+5.2f}%"
        )

    # 【表5】🔬 单因子秩相关 (Spearman Rank-IC) 体检表：裸分里到底谁在真正赚钱？
    lines += [
        "",
        "【表5】🔬 裸分内部核心单因子 Spearman Rank-IC 透视（正数=越大越赚，负数=越小越赚，绝对值<0.02=几乎无效）",
        "-" * 176,
    ]
    f_rows = [
        ("🔥S3圣杯(>=80)", [
            ("不含老王裸分", [e[3] for e in s3_warm]),
            ("上方压顶ov%", [e[4] for e in s3_warm]),
            ("真实盈亏比rr", [e[5] for e in s3_warm]),
            ("年线位置pos250", [e[6] for e in s3_warm]),
            ("近5日涨幅ret5d", [e[7] for e in s3_warm]),
            ("信号日涨幅pct0", [e[8] for e in s3_warm]),
        ], [e[15][0][0] for e in s3_warm]),
        ("🏆S1四核波段", [
            ("裸分(含筹码调)", [e[4] for e in s1_warm]),
            ("纯关键词底座分", [e[5] for e in s1_warm]),
            ("上方压顶ov%", [e[6] for e in s1_warm]),
            ("真实盈亏比rr", [e[7] for e in s1_warm]),
            ("脚下承接sup%", [e[8] for e in s1_warm]),
            ("年线位置pos250", [e[9] for e in s1_warm]),
        ], [e[14][0] for e in s1_warm]),
        ("🔷S2首板纯锁", [
            ("不含老王裸分", [e[4] for e in s2_warm]),
            ("近60日压顶ov%", [e[5] for e in s2_warm]),
            ("10日吸筹量比udv", [e[6] for e in s2_warm]),
            ("首板换手率turn%", [e[7] for e in s2_warm]),
            ("年线位置pos250", [e[8] for e in s2_warm]),
        ], [e[13][0] for e in s2_warm]),
    ]
    for s_lbl, f_list, y_arr in f_rows:
        parts = [f"{fn}:{_spearman(xs, y_arr):+.4f}" for fn, xs in f_list]
        lines.append(f"  {s_lbl:<16} (N={len(y_arr):>5}) ｜ " + " ｜ ".join(parts))
    lines.append("=" * 176)

    os.makedirs(os.path.dirname(REPORT_TXT_PATH), exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🔬 V25.15 全三套策略「不含老王裸分单调性 × 排序买法正反打假」体检完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 暖盘成交样本 S1={len(s1_warm)} / S2={len(s2_warm)} / S3={len(s3_warm)}",
        f"- 裸分 Spearman Rank-IC: 🔥圣杯=`{ic_s3_sl:+.4f}`(企稳=`{ic_s3_stb:+.4f}`) ｜ 🏆四核=`{ic_s1:+.4f}` ｜ 🔷首板=`{ic_s2:+.4f}`",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回，即可逐档拆解“分数越高是不是越赚钱”！",
    ]
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(s_lines) + "\n")
    print("✅ 已生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V25.15 全三套策略不含老王裸分单调性与排序打假大考")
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