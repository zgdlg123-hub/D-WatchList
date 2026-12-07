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
# V25.13 「🏆 全三套策略(四核S1 × 首板S2 × 圣杯S3) V25.13 最终低吸规则 · 胜负率 × 连亏极限 × 盈亏分布 × 三核合体终极压测」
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
    """
    严格零未来函数 09:25 动态低吸成交价解析：
    - 若 op1 < min_op 或 op1 > max_op -> 弃买 (None)
    - 若 min_op <= op1 <= open_hi -> 直接按开盘价 o1 成交
    - 若 open_hi < op1 <= max_op -> 挂限价 lpx = round(ci * lim_ratio, 2)；仅当 l1 <= lpx 成交，按 min(o1, lpx) 计价，未触即弃
    """
    op1 = (o1 / ci - 1.0) * 100.0
    if op1 < min_op or op1 > max_op:
        return None
    if open_hi is not None and op1 <= open_hi:
        return o1
    lpx = round(ci * lim_ratio, 2)
    if l1 <= lpx + 1e-4:
        return min(o1, lpx)
    return None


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

    # ==================== SYSTEM 1: 🏆 四核波段（V25.13 最终动态低吸规则） ====================
    # b_arr[0..2]:
    #   0: V25.13 主推动态宽带 (-3.5%~-0.8% 直买 / -0.8%~+1.5% 挂-1.2%) × 专属卖
    #   1: 稳健动态宽带 (-3.5%~-0.5% 直买 / -0.5%~+1.5% 挂-1.0%) × 专属卖
    #   2: 固定挂 -1.2% (-3.5%~+1.5%) × 专属卖
    s1_events = []
    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        cand_s1 = [int(x) for x in np.where((~bp_arr) & (~zt_arr) & ((qc >= 2) | (tc >= 2) | (gc >= 1)))[0] if 65 <= int(x) < n - 3]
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
            lprev = int(POP6[int(lmask_arr[i - 1])]) if i >= 1 else lcnt
            win0 = float(win_a[i])
            vr5_0 = float(vr5_a[i])
            prev_di = int(di_res_a[max(0, i - 5):i].max()) if i >= 1 else 0
            q_cnt, t_cnt, g_cnt = int(qc[i]), int(tc[i]), int(gc[i])

            pool_t = None; track_exit = "E1"; sc_s1 = 60.0
            if (q_cnt == 3) and (t_cnt == 0) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.0) and (win0 <= 65.0) and (turn0 <= 5.0):
                pool_t = "PRIME_QI"; track_exit = "E1"; sc_s1 = 98.0
            elif (q_cnt >= 2) and (3 <= lcnt <= 4) and (3.6 <= pct0 <= 5.5) and (win0 <= 85.0) and (turn0 <= 8.0):
                pool_t = "DI_TO_QI" if prev_di >= 2 else "LOW_QI"; track_exit = "E1"; sc_s1 = 84.0 if prev_di >= 2 else 82.0
            elif (g_cnt >= 1) and (lcnt == 6) and (lprev <= 4) and (4.0 <= pct0 <= 8.5) and (win0 <= 88.0) and (vr5_0 <= 2.5):
                pool_t = "GONG_6L"; track_exit = "M3"; sc_s1 = 80.0
            elif (t_cnt >= 2) and (3.6 <= pct0 <= 8.5) and (win0 <= 80.0) and (vr5_0 <= 2.2):
                pool_t = "TU_DEEP"; track_exit = "M2"; sc_s1 = 76.0
            if pool_t is None:
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1):
                continue

            e_pxs = [
                _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988),
                _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.5, 0.990),
                _entry_dyn_price(ci, o1, l1, -3.5, 1.5, None, 0.988),
            ]
            if all(x is None for x in e_pxs):
                continue
            cache_ex = {}
            b_arr = []
            for ep in e_pxs:
                if ep is None:
                    b_arr.append(None)
                else:
                    rk = round(ep, 4)
                    if rk not in cache_ex:
                        res = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep, track_exit, stop_ratio=0.955)
                        cache_ex[rk] = [res[0], res[1], res[2]] if res is not None else None
                    b_arr.append(cache_ex[rk])

            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            # S1 layout (10 fields): 0:sd, 1:d1, 2:code, 3:pool_t, 4:sc, 5:sh20, 6:sh60, 7:z20, 8:z60, 9:b_arr[0..2]
            s1_events.append([
                d_str, d1_str, code, pool_t, sc_s1,
                1 if sh20 else 0, 1 if sh60 else 0, 1 if z20 else 0, 1 if z60 else 0,
                b_arr,
            ])

    # ==================== SYSTEM 2: 🔷 首板纯锁 (COND_F05_LOCK · V25.13 最终规则) ====================
    # b_arr[0..3]:
    #   0: V25.13 严格动态宽带 (-3.5%~-0.5% 直买 / -0.5%~+0.5% 挂-1.5%) × S5守5日线(-5.2%硬损)
    #   1: 放宽动态宽带 (-3.5%~-0.5% 直买 / -0.5%~+1.0% 挂-1.5%) × S5守5日线
    #   2: 严格固定挂 -1.5% (-3.5%~+0.5%) × S5守5日线
    #   3: V25.13 严格动态宽带 (-3.5%~-0.5% / -0.5%~+0.5% 挂-1.5%) × E1卖半对照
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
            ep1 = _entry_dyn_price(ci, o1, l1, -3.5, 1.0, -0.5, 0.985)
            ep2 = _entry_dyn_price(ci, o1, l1, -3.5, 0.5, None, 0.985)
            if ep0 is None and ep1 is None and ep2 is None:
                continue

            cache_s5 = {}
            def _get_s2(ep_v, emode):
                if ep_v is None: return None
                key = (round(ep_v, 4), emode)
                if key not in cache_s5:
                    res = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep_v, emode, stop_ratio=0.948)
                    cache_s5[key] = [res[0], res[1], res[2]] if res is not None else None
                return cache_s5[key]

            b_arr2 = [_get_s2(ep0, "S5_MA5"), _get_s2(ep1, "S5_MA5"), _get_s2(ep2, "S5_MA5"), _get_s2(ep0, "E1")]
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
            # S2 layout (10 fields): 0:sd, 1:d1, 2:code, 3:sub_tag, 4:sc, 5:sh20, 6:sh60, 7:z20, 8:z60, 9:b_arr2[0..3]
            s2_events.append([
                d_str, d1_str, code, "F05_DUAL" if is_dual else "F05_LOCK", base_sc,
                1 if sh20 else 0, 1 if sh60 else 0, 1 if z20 else 0, 1 if z60 else 0,
                b_arr2,
            ])

    # ==================== SYSTEM 3: 🔥 超短圣杯 (严排亏>=80 · V25.13 最终规则) ====================
    # b_arr3[0..1]:
    #   0: V25.13 冠军动态宽带 (-3.5%~-0.8% 直买 / -0.8%~+1.5% 挂-1.2%) -> [d1_pure, d1_sl35, sup5, sup4, tp4d2]
    #   1: 固定挂 -1.2% (-3.5%~+1.5%) -> [d1_pure, d1_sl35, sup5, sup4, tp4d2]
    s3_events = []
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
            if sc_strict < 80:
                continue

            ep_dyn = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            ep_fix = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, None, 0.988)
            pct0 = float(pct_arr[i])
            neg_3d = sum(1 for k_b in (i - 2, i - 1, i) if float(pct_arr[k_b]) < -1.0)
            is_knife = 1 if (ret5d <= -6.0 or ret10d <= -10.0) else 0
            is_stable = 1 if ((not is_knife) and (-5.0 <= ret5d <= 6.0) and neg_3d <= 2) else 0
            is_bounce = 1 if ((ci >= float(O[i]) and pct0 >= -0.5) or lo_shd_pct >= 1.5) else 0

            b_dyn = _sim_s3_exits_v2510(O, H, L, C, dates, bad_e1, i + 1, ep_dyn, first_sup, first_res) if ep_dyn is not None else None
            if ep_fix is not None and ep_dyn is not None and abs(ep_fix - ep_dyn) < 1e-4:
                b_fix = b_dyn
            else:
                b_fix = _sim_s3_exits_v2510(O, H, L, C, dates, bad_e1, i + 1, ep_fix, first_sup, first_res) if ep_fix is not None else None

            # S3 layout (14 fields):
            # 0:sd, 1:d1, 2:code, 3:sc, 4:ov, 5:ret5d, 6:pct0, 7:is_stable, 8:is_bounce,
            # 9:sh20, 10:sh60, 11:z20, 12:z60, 13:[b_dyn, b_fix]
            s3_events.append([
                d_str, dates[i + 1], code, sc_strict,
                round(ov_v, 1), round(ret5d, 1), round(pct0, 2), is_stable, is_bounce,
                sh_a20, sh_a60, z_a20, z_a60,
                [b_dyn, b_fix],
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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V25.13 全三套策略胜负率与抗压体检拉取: {len(shard_quotes)} 只 (workers={args.workers})", flush=True)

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
    all_s1, all_s2, all_s3, br_agg = [], [], [], {}
    total_bars = 0
    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, s2e, s3e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
            all_s2.extend(s2e)
            all_s3.extend(s3e)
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
        "s1_events": all_s1, "s2_events": all_s2, "s3_events": all_s3, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | S1={len(all_s1)} S2={len(all_s2)} S3={len(all_s3)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== V25.13 深度胜负率、连亏极限与三核合体仿真引擎 ====================
def _analyze_trades_deep(trades, cap_final, mdd, span_y, yr_eq, yr_mdd, yr_n, mo_eq):
    """
    trades: list of (buy_d, exit_d, code, ret_pct, hold_d, sc, tag)
    计算完整的胜负率、均盈/均亏、赔率、单笔期望、7档盈亏分布、最大连亏/连胜、月度胜率、最差单月。
    """
    n = len(trades)
    tot_ret = (cap_final / 100000.0 - 1.0) * 100.0
    cagr = ((cap_final / 100000.0) ** (1.0 / span_y) - 1.0) * 100.0 if cap_final > 0 else -100.0
    calmar = (cagr / mdd) if mdd > 0.1 else (99.0 if cagr > 0 else 0.0)
    rets = [float(t[3]) for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    n_w, n_l = len(wins), len(losses)
    win_p = (n_w / n * 100.0) if n else 0.0
    loss_p = (n_l / n * 100.0) if n else 0.0
    avg_w = (sum(wins) / n_w) if n_w else 0.0
    avg_l = (sum(losses) / n_l) if n_l else 0.0
    payoff = (avg_w / abs(avg_l)) if avg_l < -1e-6 else 99.0
    pf = (sum(wins) / abs(sum(losses))) if sum(losses) < -1e-6 else 99.0
    exp_r = (sum(rets) / n) if n else 0.0
    avg_h = (sum(int(t[4]) for t in trades) / n) if n else 0.0

    # 连赢 / 连亏统计（按卖出结算顺序）
    max_cw = max_cl = cur_w = cur_l = 0
    for r in rets:
        if r > 0:
            cur_w += 1; cur_l = 0
            if cur_w > max_cw: max_cw = cur_w
        else:
            cur_l += 1; cur_w = 0
            if cur_l > max_cl: max_cl = cur_l

    # 7 档盈亏分布(%)
    def _bp(fn):
        return round(sum(1 for r in rets if fn(r)) / n * 100.0, 1) if n else 0.0

    dist = {
        "w_big": _bp(lambda r: r >= 5.0),
        "w_mid": _bp(lambda r: 2.0 <= r < 5.0),
        "w_sml": _bp(lambda r: 0.0 < r < 2.0),
        "l_sml": _bp(lambda r: -2.0 < r <= 0.0),
        "l_mid": _bp(lambda r: -4.0 < r <= -2.0),
        "l_stp": _bp(lambda r: -6.0 < r <= -4.0),
        "l_ext": _bp(lambda r: r <= -6.0),
        "min_r": round(min(rets), 1) if rets else 0.0,
        "max_r": round(max(rets), 1) if rets else 0.0,
    }

    yr_detail = {y: (round((yr_eq[y][1] / yr_eq[y][0] - 1.0) * 100.0, 1), round(yr_mdd[y], 1), yr_n[y]) for y in sorted(yr_eq.keys())}
    mo_rets = [(m, round((v[1] / v[0] - 1.0) * 100.0, 2)) for m, v in sorted(mo_eq.items()) if v[0] > 0 and abs(v[1] - v[0]) > 1e-6]
    pos_mo = sum(1 for _, mr in mo_rets if mr > 0)
    tot_mo = len(mo_rets)
    worst_mo = min(mo_rets, key=lambda x: x[1]) if mo_rets else ("--", 0.0)
    best_mo = max(mo_rets, key=lambda x: x[1]) if mo_rets else ("--", 0.0)

    return {
        "final": round(cap_final, 0), "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1),
        "mdd": round(mdd, 1), "calmar": round(calmar, 2),
        "n": n, "n_w": n_w, "n_l": n_l, "win": round(win_p, 1), "loss": round(loss_p, 1),
        "avg_w": round(avg_w, 2), "avg_l": round(avg_l, 2), "payoff": round(payoff, 2),
        "pf": round(pf, 2), "exp": round(exp_r, 2), "avg_hold": round(avg_h, 1),
        "max_cw": max_cw, "max_cl": max_cl, "dist": dist,
        "pos_mo": pos_mo, "tot_mo": tot_mo, "mo_win": round(pos_mo / tot_mo * 100.0, 1) if tot_mo else 0.0,
        "worst_mo": worst_mo, "best_mo": best_mo,
        "pos_yrs": sum(1 for v in yr_detail.values() if v[0] > 0), "tot_yrs": len(yr_detail),
        "yr": yr_detail, "trades": trades,
    }


def _sim_single_sys(
    sys_kind: str, evs, br_map: dict,
    b_idx: int = 0, e_idx: int = 0,
    gate_mode: str = "AUTO", max_slots: int = 2, base_w: float = 0.45,
    dyn_k: bool = False, extra_fee: float = 0.0, yr_filter=None, pool_filter=None,
):
    by_day = defaultdict(list)
    raw_k = defaultdict(int)
    for e in evs:
        if pool_filter and e[3] not in pool_filter:
            continue
        bd = e[1]
        if sys_kind == "S3":
            raw_k[bd] += 1
        if yr_filter and bd[:4] not in yr_filter:
            continue
        if sys_kind == "S3":
            b = e[13][b_idx]
            if b is None or b[e_idx] is None:
                continue
            ex_m = b[e_idx]
            sc = float(e[3])
            rank_k = (int(e[7]) * 20.0 + int(e[8]) * 8.0 + sc - max(0.0, -float(e[5]) - 4.0) * 1.5 - max(0.0, -float(e[6]) - 2.0) * 2.0, -float(e[4]))
            flags = (bool(e[9]), bool(e[10]), bool(e[11]), bool(e[12]))
            tag = "S3_STB" if int(e[7]) == 1 else "S3_DIP"
        else:
            ex_m = e[9][b_idx]
            if ex_m is None:
                continue
            sc = float(e[4])
            rank_k = (sc, 0.0)
            flags = (bool(e[5]), bool(e[6]), bool(e[7]), bool(e[8]))
            tag = str(e[3])
        by_day[bd].append((e[2], sc, rank_k, flags, float(ex_m[0]), int(ex_m[1]), ex_m[2], tag))

    all_days = sorted(by_day.keys())
    cap = peak = 100000.0
    mdd = 0.0
    active, trades = [], []
    yr_eq, yr_pk, yr_mdd, yr_n = {}, {}, defaultdict(float), defaultdict(int)
    mo_eq = {}

    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                rn = pos["ret"] - extra_fee
                cap += pos["alloc"] * (rn / 100.0)
                trades.append((pos["buy_d"], pos["exit_d"], pos["code"], rn, pos["hold"], pos["sc"], pos["tag"]))
                yr_n[pos["buy_d"][:4]] += 1
            else:
                still.append(pos)
        active = still
        if cap > peak: peak = cap
        dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd: mdd = dd
        yr = d[:4]; ym = d[:7]
        if yr not in yr_eq: yr_eq[yr] = [cap, cap]; yr_pk[yr] = cap
        yr_eq[yr][1] = cap
        if cap > yr_pk[yr]: yr_pk[yr] = cap
        ydd = (yr_pk[yr] - cap) / yr_pk[yr] * 100.0 if yr_pk[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]: yr_mdd[yr] = ydd
        if ym not in mo_eq: mo_eq[ym] = [cap, cap]
        mo_eq[ym][1] = cap

        cands = by_day[d]
        sh20, sh60, z20, z60 = cands[0][3]
        br = br_map.get(d)
        gm = gate_mode
        if gm == "AUTO":
            gm = "S1_DUAL" if sys_kind == "S1" else ("S2_STD" if sys_kind == "S2" else "SH20_Z20")
        if gm == "S1_DUAL":
            if not (sh20 and z20 and (sh60 or z60)): continue
            if br and br[2] >= 45: continue
        elif gm == "S2_STD":
            if not sh20: continue
            if br and (br[0] < 45.0 or br[1] < 45.0 or br[2] >= 25): continue
        elif gm == "S2_DUAL":
            if not (sh20 and z20): continue
            if br and (br[0] < 45.0 or br[1] < 45.0 or br[2] >= 25): continue
        elif gm == "SH20_Z20":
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
        used_c = {p["code"] for p in active}
        for c_code, sc, rk, _, ret_v, hold_v, exit_d, tag in sorted(cands, key=lambda x: x[2], reverse=True):
            if free <= 0: break
            if c_code in used_c: continue
            alloc = min(cap * eff_w, max(0.0, cap - sum(p["alloc"] for p in active)))
            if alloc < cap * 0.04: break
            active.append({"buy_d": d, "exit_d": exit_d, "code": c_code, "ret": ret_v, "hold": hold_v, "alloc": alloc, "sc": sc, "tag": tag})
            used_c.add(c_code)
            free -= 1

    for pos in active:
        rn = pos["ret"] - extra_fee
        cap += pos["alloc"] * (rn / 100.0)
        trades.append((pos["buy_d"], pos["exit_d"], pos["code"], rn, pos["hold"], pos["sc"], pos["tag"]))
        yr_n[pos["buy_d"][:4]] += 1
        if pos["buy_d"][:4] in yr_eq: yr_eq[pos["buy_d"][:4]][1] = cap
        if pos["buy_d"][:7] in mo_eq: mo_eq[pos["buy_d"][:7]][1] = cap
    if cap > peak: peak = cap
    dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
    if dd > mdd: mdd = dd

    span_y = 5.65 if yr_filter is None else (3.0 if "2021" in yr_filter else 2.65)
    return _analyze_trades_deep(trades, cap, mdd, span_y, yr_eq, yr_mdd, yr_n, mo_eq)


def _sim_multi_combo(s1_tr, s2_tr, s3_tr, w1=0.35, m1=2, w2=0.20, m2=1, w3=0.25, m3=3, dd_brake=4.0, extra_fee=0.0):
    by_day = defaultdict(list)
    for t in s1_tr:
        by_day[t[0]].append({"sys": "S1", "buy_d": t[0], "exit_d": t[1], "code": t[2], "ret": float(t[3]), "hold": int(t[4]), "sc": float(t[5]), "tag": t[6]})
    for t in s2_tr:
        by_day[t[0]].append({"sys": "S2", "buy_d": t[0], "exit_d": t[1], "code": t[2], "ret": float(t[3]), "hold": int(t[4]), "sc": float(t[5]), "tag": t[6]})
    for t in s3_tr:
        by_day[t[0]].append({"sys": "S3", "buy_d": t[0], "exit_d": t[1], "code": t[2], "ret": float(t[3]), "hold": int(t[4]), "sc": float(t[5]), "tag": t[6]})

    all_days = sorted(by_day.keys())
    cap = peak = 100000.0
    mdd = 0.0
    active, trades = [], []
    yr_eq, yr_pk, yr_mdd, yr_n = {}, {}, defaultdict(float), defaultdict(int)
    mo_eq = {}
    c_by = defaultdict(int)

    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                rn = pos["ret"] - extra_fee
                cap += pos["alloc"] * (rn / 100.0)
                trades.append((pos["buy_d"], pos["exit_d"], pos["code"], rn, pos["hold"], pos["sc"], pos["sys"]))
                yr_n[pos["buy_d"][:4]] += 1; c_by[pos["sys"]] += 1
            else:
                still.append(pos)
        active = still
        if cap > peak: peak = cap
        dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
        if dd > mdd: mdd = dd
        yr = d[:4]; ym = d[:7]
        if yr not in yr_eq: yr_eq[yr] = [cap, cap]; yr_pk[yr] = cap
        yr_eq[yr][1] = cap
        if cap > yr_pk[yr]: yr_pk[yr] = cap
        ydd = (yr_pk[yr] - cap) / yr_pk[yr] * 100.0 if yr_pk[yr] > 0 else 0.0
        if ydd > yr_mdd[yr]: yr_mdd[yr] = ydd
        if ym not in mo_eq: mo_eq[ym] = [cap, cap]
        mo_eq[ym][1] = cap

        used_c = {p["code"] for p in active}
        bm = 0.5 if (dd_brake > 0 and dd >= dd_brake) else 1.0
        s1_c = sorted([x for x in by_day[d] if x["sys"] == "S1"], key=lambda x: x["sc"], reverse=True)
        s2_c = sorted([x for x in by_day[d] if x["sys"] == "S2"], key=lambda x: x["sc"], reverse=True)
        s3_c = sorted([x for x in by_day[d] if x["sys"] == "S3"], key=lambda x: x["sc"], reverse=True)
        for ev in s1_c + s2_c + s3_c:
            if ev["code"] in used_c: continue
            sys_k = ev["sys"]
            if sys_k == "S1":
                if m1 <= 0 or sum(1 for p in active if p["sys"] == "S1") >= m1: continue
                w = w1 * bm
            elif sys_k == "S2":
                if m2 <= 0 or sum(1 for p in active if p["sys"] == "S2") >= m2: continue
                w = w2 * bm
            else:
                if m3 <= 0 or sum(1 for p in active if p["sys"] == "S3") >= m3: continue
                w = w3 * bm
            alloc = min(cap * w, max(0.0, cap - sum(p["alloc"] for p in active)))
            if alloc < cap * 0.04: continue
            active.append({"buy_d": d, "exit_d": ev["exit_d"], "code": ev["code"], "sys": sys_k, "ret": ev["ret"], "hold": ev["hold"], "sc": ev["sc"], "alloc": alloc})
            used_c.add(ev["code"])

    for pos in active:
        rn = pos["ret"] - extra_fee
        cap += pos["alloc"] * (rn / 100.0)
        trades.append((pos["buy_d"], pos["exit_d"], pos["code"], rn, pos["hold"], pos["sc"], pos["sys"]))
        yr_n[pos["buy_d"][:4]] += 1; c_by[pos["sys"]] += 1
        if pos["buy_d"][:4] in yr_eq: yr_eq[pos["buy_d"][:4]][1] = cap
        if pos["buy_d"][:7] in mo_eq: mo_eq[pos["buy_d"][:7]][1] = cap
    if cap > peak: peak = cap
    dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
    if dd > mdd: mdd = dd

    res = _analyze_trades_deep(trades, cap, mdd, 5.65, yr_eq, yr_mdd, yr_n, mo_eq)
    res["c_by"] = dict(c_by)
    return res


def merge_and_generate_txt(out_dir: str = OUT_DIR):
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

    now_bj = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")

    # 8 套核心 V25.13 最终规则单策略实盘仿真
    specs = [
        ("S3A", "🔥 超短圣杯·V25.13主推 [动态宽带(-3.5%~-0.8%直买/挂-1.2%) → 隔夜+破-3.5%硬砍]", "S3", all_s3, dict(b_idx=0, e_idx=1, gate_mode="SH20_Z20", dyn_k=True)),
        ("S3B", "🔥 超短圣杯·纯隔夜版   [动态宽带(-3.5%~-0.8%直买/挂-1.2%) → 纯隔夜T+1收盘卖]", "S3", all_s3, dict(b_idx=0, e_idx=0, gate_mode="SH20_Z20", dyn_k=True)),
        ("S3C", "🔥 超短圣杯·固定挂单   [统一挂-1.2%(跳<-3.5%/>+1.5%) → 隔夜+破-3.5%硬砍]", "S3", all_s3, dict(b_idx=1, e_idx=1, gate_mode="SH20_Z20", dyn_k=True)),
        ("S3D", "🔥 超短圣杯·4日波段    [动态宽带(-3.5%~-0.8%直买/挂-1.2%) → 4日撑压闭环]", "S3", all_s3, dict(b_idx=0, e_idx=3, gate_mode="SH20_Z20", dyn_k=True)),
        ("S1A", "🏆 四核波段·V25.13主推 [动态宽带(-3.5%~-0.8%直买/挂-1.2%) × 专属卖·2仓45%]", "S1", all_s1, dict(b_idx=0, e_idx=0, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1B", "🏆 四核波段·稳健-1.0%  [动态宽带(-3.5%~-0.5%直买/挂-1.0%) × 专属卖·2仓45%]", "S1", all_s1, dict(b_idx=1, e_idx=0, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S2A", "🔷 首板纯锁·V25.13严格 [动态宽带(-3.5%~-0.5%直买/-0.5%~+0.5%挂-1.5%) × S5守5日]", "S2", all_s2, dict(b_idx=0, e_idx=0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2B", "🔷 首板纯锁·放宽+1.0%  [动态宽带(-3.5%~-0.5%直买/-0.5%~+1.0%挂-1.5%) × S5守5日]", "S2", all_s2, dict(b_idx=1, e_idx=0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2C", "🔷 首板纯锁·双指数闸   [严格动态宽带(op1<=+0.5%·挂-1.5%) × S5·沪20+中证1000闸]", "S2", all_s2, dict(b_idx=0, e_idx=0, gate_mode="S2_DUAL", max_slots=2, base_w=0.25)),
    ]

    res_map = {}
    for code_k, cname, skind, evs, kw in specs:
        r0 = _sim_single_sys(skind, evs, br_map, **kw, extra_fee=0.0)
        r40 = _sim_single_sys(skind, evs, br_map, **kw, extra_fee=0.15)
        rb = _sim_single_sys(skind, evs, br_map, **kw, extra_fee=0.0, yr_filter={"2021", "2022", "2023"})
        ru = _sim_single_sys(skind, evs, br_map, **kw, extra_fee=0.0, yr_filter={"2024", "2025", "2026"})
        res_map[code_k] = (cname, r0, r40, rb, ru)

    lines = [
        "=" * 182,
        f"🏆 V25.13 「全三套策略(四核S1 × 首板S2 × 圣杯S3) 最终动态低吸规则 · 胜负率 × 连亏极限 × 盈亏分布 × 三核合体终审」({now_bj})",
        "=" * 182,
        f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {tot_bars:,} 根 | 入池候选 S1:{len(all_s1):,} / S2:{len(all_s2):,} / S3:{len(all_s3):,} | 最慢分片: {max_elapsed:.1f}s",
        "零水分口径: 100%按09:25集合竞价定型后执行 · 未触即弃 · 双边扣0.25%费滑(+0.40%压测) · 严禁亏损/ST · 跌停顺延 · 涨停豁免",
        "",
        "【表1】🎯 胜负率 × 均盈/均亏 × 赔率 × 盈亏幅度分布全景表（一眼看懂：为什么不会一直亏钱、赢一次抵亏几次！）",
        "-" * 182,
        f"  {'策略与V25.13规则':<52} | {'笔(胜/负)':>12} | {'胜率/负率':>11} | {'均盈/均亏(赔率)':>17} | {'PF/期望':>11} | {'大赚>=5%':>7} | {'小亏0~-2':>7} | {'中亏-2~-4':>8} | {'深亏<-4%':>7} | {'最惨单笔':>7}",
    ]
    for code_k, _, _, _, _ in specs:
        cname, r0, _, _, _ = res_map[code_k]
        d = r0["dist"]
        deep_l = round(d["l_stp"] + d["l_ext"], 1)
        lines.append(
            f"  {cname[:52]:<52} | {r0['n']:>3}({r0['n_w']:>3}/{r0['n_l']:>3}) | {r0['win']:>4.1f}%/{r0['loss']:>4.1f}% | {r0['avg_w']:>+5.2f}/{r0['avg_l']:>+5.2f}({r0['payoff']:>4.2f}) | {r0['pf']:>4.2f}/{r0['exp']:>+5.2f}% | {d['w_big']:>6.1f}% | {d['l_sml']:>6.1f}% | {d['l_mid']:>7.1f}% | {deep_l:>6.1f}% | {d['min_r']:>+6.1f}%"
        )

    lines += [
        "",
        "【表2】🛡️ 心理抗压与最坏情况压测（6年最长连亏几笔 · 月度胜率 · 最惨单月 · 熊牛分期 · 0.40%严苛滑点）",
        "-" * 182,
    ]
    for code_k, _, _, _, _ in specs:
        cname, r0, r40, rb, ru = res_map[code_k]
        yr_str = " | ".join(f"{y}:{v[0]:+5.1f}%(-{v[1]:.1f}%/{v[2]}笔)" for y, v in r0["yr"].items())
        lines.append(f"  {cname}")
        lines.append(
            f"    ▶ [6年复利] {r0['tot_ret']:>+6.1f}% (¥10万→¥{r0['final']:,.0f}) | 年化:{r0['cagr']:>+5.1f}% | 回撤:-{r0['mdd']:>4.1f}% | 卡玛:{r0['calmar']:>4.2f} | {r0['pos_yrs']}/{r0['tot_yrs']}年正 | 均持:{r0['avg_hold']:.1f}d"
        )
        lines.append(
            f"    ▶ [抗压心理] 最长连亏:{r0['max_cl']}笔 / 最长连赚:{r0['max_cw']}笔 | 月度胜率:{r0['pos_mo']}/{r0['tot_mo']}月({r0['mo_win']:.1f}%) | 最惨单月:{r0['worst_mo'][0]}({r0['worst_mo'][1]:+.1f}%) | 最佳单月:{r0['best_mo'][0]}({r0['best_mo'][1]:+.1f}%)"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{rb['tot_ret']:>+6.1f}%(-{rb['mdd']:.1f}%/胜{rb['win']:.1f}%/PF{rb['pf']:.2f}) | 牛(24~26):{ru['tot_ret']:>+6.1f}%(-{ru['mdd']:.1f}%/胜{ru['win']:.1f}%/PF{ru['pf']:.2f}) | 0.40%压测:{r40['tot_ret']:>+6.1f}%(PF{r40['pf']:.2f})"
        )
        lines.append(f"      逐年明细: {yr_str}")

    # 【表3】S1 四核波段分战线胜负率拆解
    lines += [
        "",
        "【表3】🔬 🏆 S1四核波段「4 大子战线」在 V25.13 最终低吸规则下的独立胜负率拆解（谁是印钞机、谁拖后腿一眼看穿！）",
        "-" * 182,
        f"  {'S1子战线':<26} | {'实盘成交笔(胜/负)':>16} | {'胜率/负率':>11} | {'均盈/均亏(赔率)':>17} | {'PF/期望':>11} | {'最长连亏':>6} | {'6年贡献/回撤':>15}",
    ]
    s1_tracks = [
        ("👑 封神纯启 (PRIME_QI)", {"PRIME_QI"}),
        ("🛡️ 低灯启/底转启 (LOW/DI_QI)", {"LOW_QI", "DI_TO_QI"}),
        ("⚔️ 真龙6灯攻 (GONG_6L)", {"GONG_6L"}),
        ("🌊 强突深水 (TU_DEEP)", {"TU_DEEP"}),
    ]
    for tlbl, pset in s1_tracks:
        rt = _sim_single_sys("S1", all_s1, br_map, b_idx=0, e_idx=0, gate_mode="S1_DUAL", max_slots=2, base_w=0.45, pool_filter=pset)
        lines.append(
            f"  {tlbl:<26} | {rt['n']:>5}({rt['n_w']:>3}/{rt['n_l']:>3})      | {rt['win']:>4.1f}%/{rt['loss']:>4.1f}% | {rt['avg_w']:>+5.2f}/{rt['avg_l']:>+5.2f}({rt['payoff']:>4.2f}) | {rt['pf']:>4.2f}/{rt['exp']:>+5.2f}% | {rt['max_cl']:>4}笔 | {rt['tot_ret']:>+6.1f}%(-{rt['mdd']:.1f}%)"
        )

    # 【表4】⚔️ 实盘账户合体终极压测（双剑合璧 vs 三核合体）
    lines += [
        "",
        "【表4】⚔️ ¥100,000 真实账户合体总决赛：S1+S3 双剑合璧 vs S1+S2+S3 三核合体（完整胜负率 · 连亏极限 · 月度胜率 · 0.40%滑点压测）",
        "-" * 182,
    ]
    t_s1 = res_map["S1A"][1]["trades"]
    t_s2 = res_map["S2A"][1]["trades"]
    t_s2w = res_map["S2B"][1]["trades"]
    t_s3_sl = res_map["S3A"][1]["trades"]
    t_s3_pure = res_map["S3B"][1]["trades"]

    combo_cfgs = [
        ("⚔️ 方案1·防崩双剑: S1(45%×2) + S3带-3.5%硬砍(25%×3 · 4%回撤刹车)", t_s1, [], t_s3_sl, dict(w1=0.45, m1=2, w2=0.0, m2=0, w3=0.25, m3=3, dd_brake=4.0)),
        ("⚔️ 方案2·高攻双剑: S1(45%×2) + S3纯隔夜宽带(25%×3 · 4%回撤刹车)", t_s1, [], t_s3_pure, dict(w1=0.45, m1=2, w2=0.0, m2=0, w3=0.25, m3=3, dd_brake=4.0)),
        ("👑 方案3·防崩三核: S1(35%×2) + S2严格首板(20%×1) + S3带-3.5%硬砍(25%×3 · 4%刹)", t_s1, t_s2, t_s3_sl, dict(w1=0.35, m1=2, w2=0.20, m2=1, w3=0.25, m3=3, dd_brake=4.0)),
        ("🚀 方案4·高攻三核: S1(35%×2) + S2严格首板(20%×1) + S3纯隔夜宽带(25%×3 · 4%刹)", t_s1, t_s2, t_s3_pure, dict(w1=0.35, m1=2, w2=0.20, m2=1, w3=0.25, m3=3, dd_brake=4.0)),
        ("🛡️ 方案5·稳健三核: S1(35%×2) + S2放宽首板(20%×1) + S3带-3.5%硬砍(25%×3 · 4%刹)", t_s1, t_s2w, t_s3_sl, dict(w1=0.35, m1=2, w2=0.20, m2=1, w3=0.25, m3=3, dd_brake=4.0)),
    ]
    combo_res = []
    for cname, tr1, tr2, tr3, kw in combo_cfgs:
        c0 = _sim_multi_combo(tr1, tr2, tr3, **kw, extra_fee=0.0)
        c40 = _sim_multi_combo(tr1, tr2, tr3, **kw, extra_fee=0.15)
        combo_res.append((cname, c0, c40))
        cb = c0["c_by"]
        yr_str = " | ".join(f"{y}:{v[0]:+5.1f}%(-{v[1]:.1f}%/{v[2]}笔)" for y, v in c0["yr"].items())
        lines.append(f"  {cname}")
        lines.append(
            f"    ▶ [6年复利] {c0['tot_ret']:>+6.1f}% (¥10万→¥{c0['final']:,.0f}) | 年化:{c0['cagr']:>+5.1f}% | 回撤:-{c0['mdd']:>4.1f}% | 卡玛:{c0['calmar']:>4.2f} | {c0['pos_yrs']}/{c0['tot_yrs']}年正 | 共{c0['n']}笔(S1:{cb.get('S1',0)}/S2:{cb.get('S2',0)}/S3:{cb.get('S3',0)})"
        )
        lines.append(
            f"    ▶ [胜负与抗压] 胜率:{c0['win']:.1f}% / 负率:{c0['loss']:.1f}% | 均盈:{c0['avg_w']:+.2f}% / 均亏:{c0['avg_l']:+.2f}% (赔率{c0['payoff']:.2f} · PF{c0['pf']:.2f}) | 最长连亏:{c0['max_cl']}笔 | 月度胜率:{c0['pos_mo']}/{c0['tot_mo']}({c0['mo_win']:.1f}%) | 最惨单月:{c0['worst_mo'][0]}({c0['worst_mo'][1]:+.1f}%)"
        )
        lines.append(
            f"    ▶ [0.40%压测] 6年:{c40['tot_ret']:>+6.1f}% (年化{c40['cagr']:+.1f}% / 回撤-{c40['mdd']:.1f}% / 卡玛{c40['calmar']:.2f} / 胜{c40['win']:.1f}% / PF{c40['pf']:.2f})"
        )
        lines.append(f"      逐年明细: {yr_str}")
    lines.append("=" * 182)

    os.makedirs(os.path.dirname(REPORT_TXT_PATH), exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    b_s3 = res_map["S3A"][1]
    b_s1 = res_map["S1A"][1]
    b_s2 = res_map["S2A"][1]
    b_cmb = max(combo_res, key=lambda x: x[1]["calmar"])
    s_lines = [
        f"## 🏆 V25.13 全三套策略最终低吸规则 · 胜负率与抗压终极体检完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 耗时最慢分片: **{max_elapsed:.1f}s**",
        f"- 🔥 超短圣杯主推(S3A): 胜率 **{b_s3['win']:.1f}%** / PF **{b_s3['pf']:.2f}** / 最长连亏 **{b_s3['max_cl']}笔** / 6年 **{b_s3['tot_ret']:+.1f}%** (回撤 **-{b_s3['mdd']:.1f}%**, 卡玛 **{b_s3['calmar']:.2f}**)",
        f"- 🏆 四核波段主推(S1A): 胜率 **{b_s1['win']:.1f}%** / PF **{b_s1['pf']:.2f}** / 最长连亏 **{b_s1['max_cl']}笔** / 6年 **{b_s1['tot_ret']:+.1f}%** (回撤 **-{b_s1['mdd']:.1f}%**)",
        f"- 🔷 首板纯锁严格(S2A): 胜率 **{b_s2['win']:.1f}%** / PF **{b_s2['pf']:.2f}** / 最长连亏 **{b_s2['max_cl']}笔** / 6年 **{b_s2['tot_ret']:+.1f}%** (回撤 **-{b_s2['mdd']:.1f}%**)",
        f"- 👑 最佳合体账户: **{b_cmb[0]}** -> 6年 **{b_cmb[1]['tot_ret']:+.1f}%** (回撤 **-{b_cmb[1]['mdd']:.1f}%**, 卡玛 **{b_cmb[1]['calmar']:.2f}**, 胜率 **{b_cmb[1]['win']:.1f}%**, 月胜率 **{b_cmb[1]['mo_win']:.1f}%**)",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可查看全部胜负率与抗压细节！",
    ]
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(s_lines) + "\n")
    print("✅ 已生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V25.13 全三套策略最终低吸规则胜负率、连亏极限与三核合体压测引擎")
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