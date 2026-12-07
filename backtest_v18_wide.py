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
# V26.0 「🔬 25人委员会 · 独立正交四图 × 12单字(6正+6负) 全主板6年实测审计与反过拟合打假引擎」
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



# ==================== V26.0 严格正交独立四图 × 12单字(6正+6负) 纯因果公式 ====================
POS_KW_CN = ["底", "启", "吸", "推", "突", "攻"]
NEG_KW_CN = ["压", "撤", "落", "雷", "炸", "破"]
MASK_CN = {
    1: "仅图1(主图价)",
    2: "仅图2(量资筹)",
    4: "仅图4(强弱RS)",
    3: "双图(主+资)",
    5: "双图(主+雷)",
    6: "双图(资+雷)",
    7: "三图满血(主+资+雷)",
}


def _compute_v26_orthogonal_charts(s, ov60_arr, sup60_arr, udv10_arr):
    """
    严格物理隔离的独立四图 12 单字引擎（零未来函数 · 严禁跨图抄指标）：
      - 图1 (主图K线结构): 仅用 O/H/L/C、均线(MA5/10/20/60/BBI)、上下轨、箱体振幅/突破、K线实体/上下影
      - 图2 (量资筹动力学): 仅用 V/A/换手、vr5/vr20、UDV10吸筹量比、zj_flow/zj_ma/net_flow、300日筹码(winner/win_chg/scr/ov/sup)
      - 图3 (六灯排座矩阵): 保留原 l1..l6 及灯数/灯变(升灯/稳灯/掉灯)
      - 图4 (强弱效率雷达): 仅用 peer_ratio、rs_peer/rs_peer5、alpha_id、down_res15、down_beta20、Kaufman ER10
    返回: (pos_masks[6, n], neg_masks[6, n])，其中每个元素为 3-bit 位掩码 (bit0=图1, bit1=图2, bit2=图4)
    """
    n = int(s["n"])
    O = np.asarray(s["O"], dtype=np.float64)
    H = np.asarray(s["H"], dtype=np.float64)
    L = np.asarray(s["L"], dtype=np.float64)
    C = np.asarray(s["C"], dtype=np.float64)
    V = np.asarray(s["V"], dtype=np.float64)
    normal_mb = _get_bool_arr(s, "normal_mb", n)
    zt = _get_bool_arr(s, "zt", n)
    touch_fail = _get_bool_arr(s, "touch_fail", n)
    pct = np.nan_to_num(np.asarray(s["pct"], dtype=np.float64), nan=0.0)
    open_pct = np.nan_to_num(np.asarray(s["open_pct"], dtype=np.float64), nan=0.0)
    upper_shd = np.nan_to_num(np.asarray(s["upper_shd"], dtype=np.float64), nan=0.0)
    lower_shd = np.nan_to_num(np.asarray(s["lower_shd"], dtype=np.float64), nan=0.0)
    hold_rate = np.nan_to_num(np.asarray(s["hold_rate"], dtype=np.float64), nan=0.5)

    ma5 = np.nan_to_num(np.asarray(s["ma5"], dtype=np.float64), nan=C)
    ma10 = np.nan_to_num(np.asarray(s["ma10"], dtype=np.float64), nan=C)
    ma20 = np.nan_to_num(np.asarray(s["ma20"], dtype=np.float64), nan=C)
    ma60 = np.nan_to_num(np.asarray(s["ma60"], dtype=np.float64), nan=C)
    bbi = np.nan_to_num(np.asarray(s["bbi"], dtype=np.float64), nan=C)
    up_rail = np.nan_to_num(np.asarray(s["up_rail"], dtype=np.float64), nan=C * 1.1)
    dn_rail = np.nan_to_num(np.asarray(s["dn_rail"], dtype=np.float64), nan=C * 0.9)
    dev5 = np.nan_to_num(np.asarray(s["dev5"], dtype=np.float64), nan=0.0)
    gain60 = np.nan_to_num(np.asarray(s["gain60"], dtype=np.float64), nan=0.0)
    ref_h10 = np.nan_to_num(np.asarray(s["ref_h10"], dtype=np.float64), nan=H * 1.1)
    ref_h20 = np.nan_to_num(np.asarray(s["ref_h20"], dtype=np.float64), nan=H * 1.1)
    today_res = np.nan_to_num(np.asarray(s["today_res"], dtype=np.float64), nan=H * 1.1)
    today_def = np.nan_to_num(np.asarray(s["today_def"], dtype=np.float64), nan=bbi)
    box_amp20 = np.nan_to_num(np.asarray(s["box_amp20"], dtype=np.float64), nan=30.0)
    vcp_tight = _get_bool_arr(s, "vcp_tight", n)

    ref_c1 = v98.ref(C, 1)
    ref_o1 = v98.ref(O, 1)
    ref_l1 = v98.ref(L, 1)
    ref_h1 = v98.ref(H, 1)
    ref_bbi1 = v98.ref(bbi, 1)
    ref_ma5_1 = v98.ref(ma5, 1)
    ref_ma20_5 = v98.ref(ma20, 5)
    ref_c3 = v98.ref(C, 3)
    gain3 = np.nan_to_num((C - ref_c3) / np.maximum(np.nan_to_num(ref_c3, nan=0.01), 0.01) * 100.0, nan=0.0)
    h60 = v98.hhv(H, 60)
    l60 = v98.llv(L, 60)
    pos60 = np.clip(np.nan_to_num((C - l60) / np.maximum(h60 - l60, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    h10 = v98.hhv(H, 10)
    l10 = v98.llv(L, 10)
    box_amp10 = np.nan_to_num((h10 - l10) / np.maximum(l10, 0.001) * 100.0, nan=25.0)
    ref_amp10 = np.nan_to_num(v98.ref(box_amp10, 1), nan=25.0)
    ref_amp20 = np.nan_to_num(v98.ref(box_amp20, 1), nan=30.0)
    ref_hhv_c5 = np.nan_to_num(v98.ref(v98.hhv(C, 5), 1), nan=C * 1.1)

    base_ok = normal_mb & (C >= 2.2) & (H > L)

    # ==================== 【图 1】主图纯价格结构与 K 线几何（零量/零筹/零资金/零RS/零灯） ====================
    p1_di_raw = (
        base_ok & (~zt)
        & ((pos60 <= 32.0) | (L <= dn_rail * 1.02) | (C < ma20 * 0.96))
        & (
            ((lower_shd >= 0.42) & (hold_rate >= 0.55) & (pct >= -1.5))
            | ((C > O) & (C >= np.nan_to_num(ref_o1, nan=C)) & (L >= np.nan_to_num(ref_l1, nan=0.0) * 0.992) & (pct >= 1.5))
        )
    )
    p1_qi_raw = (
        base_ok & (~zt)
        & (np.nan_to_num(ref_c1, nan=C) <= np.nan_to_num(ref_bbi1, nan=C) * 1.015)
        & (C > bbi) & (C >= ma5) & (C >= ma10)
        & (C > O) & (pct >= 2.5) & (pct <= 7.5) & (upper_shd < 0.28)
        & (dev5 <= 1.65) & (gain60 < 40.0)
    )
    p1_xi_raw = (
        base_ok & (~zt)
        & (C >= bbi * 0.99) & (ma10 >= ma20 * 0.995) & (ma20 >= np.nan_to_num(ref_ma20_5, nan=ma20) * 0.995)
        & (L <= np.maximum(ma5, ma10) * 1.012) & (L >= ma20 * 0.985)
        & (pct >= -3.0) & (pct <= 1.8) & (dev5 <= 0.85)
        & ((C >= O) | (hold_rate >= 0.55) | (lower_shd >= 0.35))
    )
    p1_tui_raw = (
        base_ok & (~zt)
        & (C >= ma5) & (ma5 > ma10) & (ma10 >= ma20) & (ma5 > np.nan_to_num(ref_ma5_1, nan=ma5))
        & (C > O) & (pct >= 0.8) & (pct <= 4.0) & (upper_shd < 0.28)
        & (dev5 >= 0.15) & (dev5 <= 1.45) & (gain3 <= 8.5)
        & (L >= np.nan_to_num(ref_l1, nan=0.0) * 0.99)
    )
    p1_tu_raw = (
        base_ok & (~zt)
        & ((ref_amp10 <= 20.0) | (ref_amp20 <= 28.0) | vcp_tight)
        & ((C > ref_h20) | ((C > ref_h10) & (C >= ma60)))
        & (C > O) & (pct >= 2.5) & (pct <= 9.2) & (upper_shd < 0.30) & (H < up_rail * 1.04)
    )
    p1_gong_raw = (
        base_ok & (~zt)
        & (C > ma5) & (ma5 >= ma10) & (ma10 >= ma20) & (C >= ma60 * 0.99)
        & (C > O) & (pct >= 4.0) & (pct <= 9.5) & (upper_shd < 0.25) & (hold_rate >= 0.68)
        & (C >= ref_hhv_c5) & (gain60 < 60.0)
    )

    c1_pos = [
        v98.tdx_filter(p1_di_raw, 4),
        v98.tdx_filter(p1_qi_raw, 4),
        v98.tdx_filter(p1_xi_raw, 3),
        v98.tdx_filter(p1_tui_raw, 3),
        v98.tdx_filter(p1_tu_raw, 5),
        v98.tdx_filter(p1_gong_raw, 3),
    ]
    c1_any_pos = c1_pos[0] | c1_pos[1] | c1_pos[2] | c1_pos[3] | c1_pos[4] | c1_pos[5]

    n1_ya_raw = base_ok & (~zt) & (~touch_fail) & (H >= today_res * 0.992) & (upper_shd >= 0.42) & ((H - C) / np.maximum(H, 0.01) >= 0.022)
    n1_che_raw = base_ok & (~zt) & (
        (v98.cross(ma5, C) & (C < O) & (pct <= -1.5))
        | ((v98.count_cond((C < O) & (C < np.nan_to_num(ref_c1, nan=C)), 3) == 3) & (C < ma5))
    )
    n1_luo_raw = base_ok & (~zt) & ((gain60 >= 25.0) | (dev5 >= 1.5)) & (
        ((C < O) & (pct <= -2.5)) | ((upper_shd >= 0.48) & (pct <= 1.0))
    )
    n1_lei_raw = base_ok & (~zt) & (~touch_fail) & (
        ((open_pct >= 3.5) & (C < O) & (pct <= 0.5))
        | ((H > ref_h20) & (C < ref_h20 * 0.99) & (C < O))
    )
    n1_zha_raw = base_ok & (
        (touch_fail & ((H - C) / np.maximum(H, 0.01) >= 0.03))
        | ((open_pct <= -3.5) & (C < O))
    )
    n1_po_raw = base_ok & (~zt) & (
        (v98.cross(bbi, C) & (C < O) & (pct <= -2.0))
        | ((np.nan_to_num(ref_c1, nan=0.0) >= np.nan_to_num(ref_bbi1, nan=0.0)) & (C < today_def) & (pct <= -2.5))
    )
    c1_neg = [
        v98.tdx_filter(n1_ya_raw & (~c1_any_pos), 2),
        v98.tdx_filter(n1_che_raw & (~c1_any_pos), 3),
        v98.tdx_filter(n1_luo_raw & (~c1_any_pos), 3),
        v98.tdx_filter(n1_lei_raw & (~c1_any_pos), 2),
        v98.tdx_filter(n1_zha_raw, 2),
        v98.tdx_filter(n1_po_raw, 2),
    ]

    # ==================== 【图 2】量能、资金流与 300 日筹码动力学（零均线/零箱体/零RS/零灯） ====================
    zj_flow = np.nan_to_num(np.asarray(s["zj_flow"], dtype=np.float64), nan=0.0)
    zj_ma = np.nan_to_num(np.asarray(s["zj_ma"], dtype=np.float64), nan=0.0)
    net_flow = np.nan_to_num(np.asarray(s["net_flow"], dtype=np.float64), nan=0.0)
    winner = np.nan_to_num(np.asarray(s["winner"], dtype=np.float64), nan=50.0)
    win_chg = np.nan_to_num(winner - v98.ref(winner, 1), nan=0.0)
    scr = np.nan_to_num(np.asarray(s["scr"], dtype=np.float64), nan=20.0)
    vr5 = np.nan_to_num(np.asarray(s["vr5"], dtype=np.float64), nan=1.0)
    vr20 = np.nan_to_num(np.asarray(s["vr20"], dtype=np.float64), nan=1.0)
    turn = np.nan_to_num(np.asarray(s["turn"], dtype=np.float64), nan=3.0)
    est_vol = np.nan_to_num(np.asarray(s["est_vol"], dtype=np.float64), nan=V)
    est_amt = np.nan_to_num(np.asarray(s["est_amt"], dtype=np.float64), nan=0.0)
    stag3 = _get_bool_arr(s, "stag3", n)

    ref_zj1 = np.nan_to_num(v98.ref(zj_flow, 1), nan=0.0)
    ref_v1 = np.nan_to_num(v98.ref(V, 1), nan=1.0)
    ref_hhv_zj10 = np.nan_to_num(v98.ref(v98.hhv(zj_flow, 10), 1), nan=999.0)
    toxic_vr = (vr5 >= 2.0) & (vr5 <= 3.2)

    p2_di_raw = (
        base_ok & (~zt)
        & (winner <= 35.0)
        & (zj_flow < 0.0) & ((zj_flow > ref_zj1) | (net_flow >= 0.05))
        & ((vr20 <= 0.90) | (net_flow >= 0.25))
    )
    p2_qi_raw = (
        base_ok & (~zt)
        & (winner <= 75.0) & (scr <= 20.0) & (ov60_arr <= 20.0)
        & (zj_flow > ref_zj1) & (v98.cross(zj_flow, zj_ma) | v98.cross(zj_flow, np.zeros(n)) | ((zj_flow >= 0.0) & (net_flow >= 0.20)))
        & (vr5 >= 1.05) & (vr5 < 2.0) & (est_amt >= 3.5e7)
    )
    p2_xi_raw = (
        base_ok & (~zt)
        & (est_vol < ref_v1 * 0.85) & (vr5 <= 1.25) & (turn <= 8.5)
        & (zj_flow > 0.0) & (net_flow >= -0.15)
        & (udv10_arr >= 1.08) & (winner >= 20.0) & (winner <= 78.0) & (sup60_arr >= 22.0)
    )
    p2_tui_raw = (
        base_ok & (~zt)
        & (zj_flow > 0.0) & (v98.count_cond(zj_flow >= ref_zj1, 3) >= 2) & (net_flow >= 0.15)
        & (vr5 >= 0.85) & (vr5 <= 1.95) & (udv10_arr >= 1.12) & (scr <= 20.0) & (winner <= 84.0)
    )
    p2_tu_raw = (
        base_ok & (~zt)
        & (win_chg >= 5.0) & (ov60_arr <= 22.0) & (winner <= 86.0)
        & (zj_flow > 0.0) & (zj_flow >= ref_hhv_zj10 * 0.92) & (net_flow >= 0.25)
        & (vr5 >= 1.30) & (~toxic_vr) & (est_amt >= 4.0e7)
    )
    p2_gong_raw = (
        base_ok & (~zt)
        & (zj_flow >= 5.0) & (zj_flow > zj_ma) & (zj_flow > ref_zj1) & (net_flow >= 0.35)
        & (vr5 >= 1.40) & (turn < 15.0) & (winner <= 88.0) & (est_amt >= 5.0e7)
    )
    c2_pos = [
        v98.tdx_filter(p2_di_raw, 4),
        v98.tdx_filter(p2_qi_raw, 4),
        v98.tdx_filter(p2_xi_raw, 3),
        v98.tdx_filter(p2_tui_raw, 3),
        v98.tdx_filter(p2_tu_raw, 5),
        v98.tdx_filter(p2_gong_raw, 3),
    ]
    c2_any_pos = c2_pos[0] | c2_pos[1] | c2_pos[2] | c2_pos[3] | c2_pos[4] | c2_pos[5]

    zj_top_div = (
        (v98.hhv(H, 3) >= v98.hhv(H, 20) * 0.99)
        & (v98.hhv(zj_flow, 20) >= 16.0)
        & (zj_flow < v98.hhv(zj_flow, 20) * 0.65)
        & (net_flow < 0.0)
    )
    n2_ya_raw = base_ok & (~zt) & (ov60_arr >= 22.0) & (vr5 >= 1.35) & (net_flow < 0.05)
    n2_che_raw = base_ok & (~zt) & v98.cross(zj_ma, zj_flow) & (zj_flow > 0.0) & (net_flow < -0.10)
    n2_luo_raw = base_ok & (~zt) & (winner >= 82.0) & (zj_top_div | ((vr5 >= 1.40) & (net_flow <= -0.20)))
    n2_lei_raw = base_ok & (~zt) & (stag3 | ((turn >= 16.0) & (net_flow < 0.0)))
    n2_zha_raw = base_ok & (((vr5 >= 1.80) & (net_flow <= -0.35) & (turn >= 6.0)) | (touch_fail & (net_flow <= -0.20)))
    n2_po_raw = base_ok & (~zt) & v98.cross(np.zeros(n), zj_flow) & (net_flow <= -0.25) & (vr5 >= 1.05)
    c2_neg = [
        v98.tdx_filter(n2_ya_raw & (~c2_any_pos), 2),
        v98.tdx_filter(n2_che_raw & (~c2_any_pos), 3),
        v98.tdx_filter(n2_luo_raw & (~c2_any_pos), 3),
        v98.tdx_filter(n2_lei_raw & (~c2_any_pos), 2),
        v98.tdx_filter(n2_zha_raw, 2),
        v98.tdx_filter(n2_po_raw, 2),
    ]

    # ==================== 【图 4】相对强弱 Alpha、抗跌韧性与趋势效率雷达（零均线/零箱体/零筹码/零资金/零灯） ====================
    peer_valid = _get_bool_arr(s, "peer_valid", n)
    rs_peer = np.nan_to_num(np.asarray(s["rs_peer"], dtype=np.float64), nan=0.0)
    rs_peer5 = np.nan_to_num(np.asarray(s["rs_peer5"], dtype=np.float64), nan=0.0)
    alpha_id = np.nan_to_num(np.asarray(s["alpha_id"], dtype=np.float64), nan=0.0)
    peer_pct = np.nan_to_num(np.asarray(s["peer_pct"], dtype=np.float64), nan=0.0)
    down_res15 = np.nan_to_num(np.asarray(s["down_res15"], dtype=np.float64), nan=0.0)
    down_beta20 = np.nan_to_num(np.asarray(s["down_beta20"], dtype=np.float64), nan=1.0)
    er10 = np.nan_to_num(np.asarray(s["er10"], dtype=np.float64), nan=0.0)

    ref_rs1 = np.nan_to_num(v98.ref(rs_peer, 1), nan=0.0)
    # 相对比价新高（严格仅用 rs_peer 代理或重算 peer_ratio 无需回看）
    rs_hi20 = np.nan_to_num(v98.ref(v98.hhv(rs_peer, 20), 1), nan=999.0)
    hi_pct_day = np.nan_to_num((H / np.maximum(np.nan_to_num(ref_c1, nan=C), 0.01) - 1.0) * 100.0, nan=0.0)
    p4_ok = base_ok & peer_valid

    p4_di_raw = (
        p4_ok & (~zt)
        & (rs_peer < 0.0) & (rs_peer > ref_rs1)
        & ((down_res15 >= 0.20) | ((peer_pct <= -0.30) & (alpha_id >= 0.80)))
    )
    p4_qi_raw = (
        p4_ok & (~zt)
        & (rs_peer > ref_rs1) & (v98.cross(rs_peer, np.zeros(n)) | (ref_rs1 <= 1.5))
        & (alpha_id >= 1.20) & (er10 >= 0.0)
    )
    p4_xi_raw = (
        p4_ok & (~zt)
        & (rs_peer > 0.0) & (rs_peer5 >= 0.5) & (down_res15 >= 0.35)
        & (((peer_pct <= 0.20) & (alpha_id >= 0.50)) | ((alpha_id >= -2.0) & (alpha_id <= 1.2) & (down_beta20 <= 0.95)))
    )
    p4_tui_raw = (
        p4_ok & (~zt)
        & (rs_peer > 0.0) & (v98.count_cond(rs_peer > ref_rs1, 3) == 3) & (rs_peer5 >= 1.5)
        & (er10 >= 0.35) & (alpha_id >= 0.20) & (alpha_id <= 3.5)
    )
    p4_tu_raw = (
        p4_ok & (~zt)
        & (rs_peer > rs_hi20) & (rs_peer > 0.0)
        & (alpha_id >= 1.50) & (er10 >= 0.25)
    )
    p4_gong_raw = (
        p4_ok & (~zt)
        & (rs_peer >= rs_hi20 * 0.98) & (rs_peer5 >= 4.0)
        & (alpha_id >= 2.50) & (er10 >= 0.40)
    )
    c4_pos = [
        v98.tdx_filter(p4_di_raw, 4),
        v98.tdx_filter(p4_qi_raw, 4),
        v98.tdx_filter(p4_xi_raw, 3),
        v98.tdx_filter(p4_tui_raw, 3),
        v98.tdx_filter(p4_tu_raw, 5),
        v98.tdx_filter(p4_gong_raw, 3),
    ]
    c4_any_pos = c4_pos[0] | c4_pos[1] | c4_pos[2] | c4_pos[3] | c4_pos[4] | c4_pos[5]

    rs_top_div = (
        (v98.hhv(H, 3) >= v98.hhv(H, 20) * 0.99)
        & (v98.hhv(rs_peer, 20) >= 5.0)
        & (rs_peer < v98.hhv(rs_peer, 20) * 0.65)
        & (alpha_id <= -1.2)
    )
    n4_ya_raw = p4_ok & (~zt) & ((hi_pct_day - peer_pct) >= 3.5) & (alpha_id <= 0.5)
    n4_che_raw = p4_ok & (~zt) & (ref_rs1 > 0.0) & v98.cross(np.zeros(n), rs_peer) & (alpha_id <= -1.0)
    n4_luo_raw = p4_ok & (~zt) & rs_top_div
    n4_lei_raw = p4_ok & (~zt) & (alpha_id <= -3.5) & (peer_pct >= -0.5)
    n4_zha_raw = p4_ok & (rs_peer5 >= 3.0) & (alpha_id <= -3.5)
    n4_po_raw = p4_ok & (~zt) & (rs_peer <= -2.5) & (er10 <= -0.35) & (alpha_id <= -1.5)
    c4_neg = [
        v98.tdx_filter(n4_ya_raw & (~c4_any_pos), 2),
        v98.tdx_filter(n4_che_raw & (~c4_any_pos), 3),
        v98.tdx_filter(n4_luo_raw & (~c4_any_pos), 3),
        v98.tdx_filter(n4_lei_raw & (~c4_any_pos), 2),
        v98.tdx_filter(n4_zha_raw, 2),
        v98.tdx_filter(n4_po_raw, 2),
    ]

    pos_masks = np.zeros((6, n), dtype=np.int8)
    neg_masks = np.zeros((6, n), dtype=np.int8)
    for k in range(6):
        pos_masks[k] = c1_pos[k].astype(np.int8) + 2 * c2_pos[k].astype(np.int8) + 4 * c4_pos[k].astype(np.int8)
        neg_masks[k] = c1_neg[k].astype(np.int8) + 2 * c2_neg[k].astype(np.int8) + 4 * c4_neg[k].astype(np.int8)
    return pos_masks, neg_masks


def _acc_pos_stat(d: dict, key: str, ret: float, hold: int):
    v = d.get(key)
    if v is None:
        v = [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0]
        d[key] = v
    v[0] += 1
    if ret > 0:
        v[1] += 1
        v[4] += ret
    elif ret < 0:
        v[5] += (-ret)
    v[2] += ret
    v[3] += ret * ret
    if ret >= 5.0:
        v[6] += 1
    if ret <= -4.0:
        v[7] += 1
    v[8] += int(hold)


def _acc_neg_stat(d: dict, key: str, r3: float, r5: float, mdd5: float):
    v = d.get(key)
    if v is None:
        v = [0, 0, 0.0, 0, 0, 0.0, 0, 0.0]
        d[key] = v
    v[0] += 1
    if r3 < 0: v[1] += 1
    v[2] += r3
    if r3 <= -5.0: v[3] += 1
    if r5 < 0: v[4] += 1
    v[5] += r5
    if r5 <= -5.0: v[6] += 1
    v[7] += mdd5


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
        return {}, {}, {}, [], [], {}, 0

    p_sym = "sh000300" if mv_today >= 300.0 else ("sh000905" if mv_today >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=cap, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
    )
    n = int(s["n"])
    if n < 135:
        return {}, {}, {}, [], [], {}, 0

    O = np.asarray(s["O"], dtype=np.float64)
    H = np.asarray(s["H"], dtype=np.float64)
    L = np.asarray(s["L"], dtype=np.float64)
    C = np.asarray(s["C"], dtype=np.float64)
    V = np.asarray(s["V"], dtype=np.float64)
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

    # 预计算向量化 UDV10 + 快速近60日套牢压顶/脚下承接（供图2严格因果使用）
    up_day = np.zeros(n, dtype=np.float64)
    up_day[1:] = (C[1:] >= C[:-1]).astype(np.float64)
    cs_uv = np.concatenate([[0.0], np.cumsum(V * up_day)])
    cs_uc = np.concatenate([[0.0], np.cumsum(up_day)])
    cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - up_day))])
    cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_day)])
    udv10_arr = np.ones(n, dtype=np.float64)
    for k in range(11, n):
        uc = cs_uc[k + 1] - cs_uc[k - 9]
        dc = cs_dc[k + 1] - cs_dc[k - 9]
        au = (cs_uv[k + 1] - cs_uv[k - 9]) / uc if uc > 0 else 0.0
        ad = (cs_dv[k + 1] - cs_dv[k - 9]) / dc if dc > 0 else max(au * 0.5, 1.0)
        udv10_arr[k] = round(au / max(ad, 1.0), 2) if au > 0 else 0.6

    # 轻量向量化 ov60 / sup60（仅在65..n-1算，每只股<2ms）
    ov60_arr = np.full(n, 15.0, dtype=np.float64)
    sup60_arr = np.full(n, 35.0, dtype=np.float64)
    for k in range(65, n):
        ov60_arr[k] = _fast_ov_2_12_60d(H, L, C, V, k)
        sup60_arr[k] = _fast_sup_0_10_60d(H, L, C, V, k)

    pos_masks, neg_masks = _compute_v26_orthogonal_charts(s, ov60_arr, sup60_arr, udv10_arr)

    lmask_arr = _extract_six_lights_bitmask(s)
    m_po = _get_bool_arr(s, "m_po", n); zj_po = _get_bool_arr(s, "zj_po", n); r_po = _get_bool_arr(s, "r_po", n)
    luo_any = _get_bool_arr(s, "m_luo", n) | _get_bool_arr(s, "zj_luo", n) | _get_bool_arr(s, "r_luo", n)
    r_lei = _get_bool_arr(s, "r_lei", n); mine_all = _get_bool_arr(s, "mine_all", n); touch_fail = _get_bool_arr(s, "touch_fail", n)
    bad_e1 = (m_po | zj_po | r_po) | luo_any | r_lei | mine_all
    bad_e2 = bad_e1 | touch_fail
    bad_kill = zj_po | luo_any | touch_fail | r_lei | mine_all

    # 同步叠加 V26 新负面多图共振报警作为可选出场基准检验
    v26_neg_cnt = np.zeros(n, dtype=np.int8)
    for nk in (2, 3, 4, 5):  # 落/雷/炸/破
        v26_neg_cnt += ((neg_masks[nk] & 1) > 0).astype(np.int8) + ((neg_masks[nk] & 2) > 0).astype(np.int8) + ((neg_masks[nk] & 4) > 0).astype(np.int8)
    bad_v26 = bad_e1 | (v26_neg_cnt >= 2)

    est_amt_a = s["est_amt"]
    bp_arr = _get_bool_arr(s, "big_press", n)
    zt_arr = _get_bool_arr(s, "zt", n)
    tn_a = np.nan_to_num(np.asarray(s["turn"], dtype=np.float64), nan=4.0)
    win_a = np.nan_to_num(np.asarray(s["winner"], dtype=np.float64), nan=50.0)
    vr5_a = np.nan_to_num(np.asarray(s["vr5"], dtype=np.float64), nan=1.0)
    scr_a = np.nan_to_num(np.asarray(s["scr"], dtype=np.float64), nan=18.0)
    ma10_a = np.asarray(s["ma10"], dtype=np.float64)
    ma20_a = np.asarray(s["ma20"], dtype=np.float64)
    ma60_a = np.asarray(s["ma60"], dtype=np.float64)
    cost60_a = np.asarray(s["cost60"], dtype=np.float64)
    di_res_a = s["di_res_cnt"]
    qm = _get_bool_arr(s, "m_qi", n).astype(int) + 2 * _get_bool_arr(s, "zj_qi", n).astype(int) + 4 * _get_bool_arr(s, "rs_di_qi", n).astype(int)
    tm = _get_bool_arr(s, "m_tu", n).astype(int) + 2 * _get_bool_arr(s, "zj_tu", n).astype(int) + 4 * _get_bool_arr(s, "rs_tu", n).astype(int)
    bc = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=int)
    qc, tc = bc[qm], bc[tm]

    # 1) 统计图间正交性 (ortho_cnts) + 负面单字排雷效力 (neg_stats)
    ortho_cnts = {}
    neg_stats = {}
    for k in range(65, n - 6):
        if dates[k] < "2021-01-01":
            continue
        ck = float(C[k])
        if ck < 2.2:
            continue
        # 正面6字逐字掩码计数 + 任意正面三图重合计数
        any_p_m = 0
        for j in range(6):
            mj = int(pos_masks[j, k])
            if mj > 0:
                any_p_m |= mj
                okey = f"p{j}_{mj}"
                ortho_cnts[okey] = ortho_cnts.get(okey, 0) + 1
        if any_p_m > 0:
            akey = f"pA_{any_p_m}"
            ortho_cnts[akey] = ortho_cnts.get(akey, 0) + 1

        # 未来3/5日无条件基准 & 负面单字排雷检验
        r3 = (float(C[k + 3]) / ck - 1.0) * 100.0
        r5 = (float(C[k + 5]) / ck - 1.0) * 100.0
        mdd5 = (float(np.min(L[k + 1:k + 6])) / ck - 1.0) * 100.0
        if k % 5 == 0:  # 1/5 抽样做无条件全市场基准，速度极快且样本>80万根零误差
            _acc_neg_stat(neg_stats, "BASE", r3, r5, mdd5)
        any_n_m = 0
        for j in range(6):
            nmj = int(neg_masks[j, k])
            if nmj > 0:
                any_n_m |= nmj
                _acc_neg_stat(neg_stats, f"n{j}_{nmj}", r3, r5, mdd5)
                if nmj & 1: _acc_neg_stat(neg_stats, f"n{j}_C1", r3, r5, mdd5)
                if nmj & 2: _acc_neg_stat(neg_stats, f"n{j}_C2", r3, r5, mdd5)
                if nmj & 4: _acc_neg_stat(neg_stats, f"n{j}_C4", r3, r5, mdd5)
                if nmj in (3, 5, 6, 7): _acc_neg_stat(neg_stats, f"n{j}_M2P", r3, r5, mdd5)
        if any_n_m > 0:
            okey = f"nA_{any_n_m}"
            ortho_cnts[okey] = ortho_cnts.get(okey, 0) + 1

    # 2) 正面 6 单字 × 7 种三图共振 × 六灯排座 全量严格因果交易测试（仅非亏损主板 + 流动性 + 暖盘G3 + 动态低吸-1.2%）
    pos_stats = {}
    v26_res_events = []
    v25_s1_events = []

    if (not is_loss) and (15.0 <= mv_today <= 500.0):
        dyn_liq = v98.calc_dynamic_liq_floor(mv_today)

        # (A) V26.0 独立四图 6 正面单字测试
        any_pos_bar = (pos_masks[0] | pos_masks[1] | pos_masks[2] | pos_masks[3] | pos_masks[4] | pos_masks[5]) > 0
        cand_v26 = [int(x) for x in np.where((~zt_arr) & any_pos_bar)[0] if 65 <= int(x) < n - 3]
        for i in cand_v26:
            d_str = dates[i]
            if d_str < "2021-01-01": continue
            ci = float(C[i])
            if ci < 2.2 or float(est_amt_a[i]) < dyn_liq: continue
            turn0 = float(tn_a[i])
            if turn0 <= 0 or turn0 < 1.2 or turn0 >= 20.0: continue

            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            if not (sh20 and z20 and (sh60 or z60)):
                continue

            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1):
                continue
            ep = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            if ep is None:
                continue

            # 同日共用一次 E1 出场仿真，保证 6 个字完全同口径零偏差
            res_e1 = _sim_exit_unified(s, dates, bad_v26, bad_e2, bad_kill, i + 1, ep, "E1", stop_ratio=0.955)
            if res_e1 is None:
                continue
            ret_e1, hold_e1, exit_d1 = float(res_e1[0]), int(res_e1[1]), res_e1[2]

            lcnt = int(POP6[int(lmask_arr[i])])
            plcnt = int(POP6[int(lmask_arr[i - 1])]) if i >= 1 else lcnt
            is_up_l = 1 if lcnt > plcnt else 0
            lb = 0 if lcnt <= 2 else (1 if lcnt <= 4 else 2)  # 0:1-2灯, 1:3-4灯, 2:5-6灯
            yr_b = 0 if d_str < "2024-01-01" else 1  # 0:熊21-23, 1:牛24-26

            # 统计负字同日是否出现（净空无雷）
            has_any_neg_hard = int((neg_masks[2, i] | neg_masks[3, i] | neg_masks[4, i] | neg_masks[5, i]) > 0)
            ov_v = float(ov60_arr[i])
            sup_v = float(sup60_arr[i])
            _, _, rr_v = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)

            for j in range(6):
                mj = int(pos_masks[j, i])
                if mj == 0:
                    continue
                # 1) 精确 7 掩码 × 熊牛
                _acc_pos_stat(pos_stats, f"M_{j}_{mj}_{yr_b}", ret_e1, hold_e1)
                # 2) 单图独立口径（图1 / 图2 / 图4 各自独立命中统计）
                if mj & 1: _acc_pos_stat(pos_stats, f"C_{j}_1_{yr_b}", ret_e1, hold_e1)
                if mj & 2: _acc_pos_stat(pos_stats, f"C_{j}_2_{yr_b}", ret_e1, hold_e1)
                if mj & 4: _acc_pos_stat(pos_stats, f"C_{j}_4_{yr_b}", ret_e1, hold_e1)
                # 3) 双图+共振口径 × 六灯(lb) × 升灯(is_up_l) × 熊牛
                if mj in (3, 5, 6, 7):
                    _acc_pos_stat(pos_stats, f"L_{j}_{lb}_{is_up_l}_{yr_b}", ret_e1, hold_e1)
                    if not has_any_neg_hard:
                        # 简易透明验前技术分（仅供排序对比：轻压顶 + 盈亏比 + 脚下承接 + 共振图数）
                        n_ch = 3 if mj == 7 else 2
                        sc_v26 = round(
                            46.0 + (6.0 if n_ch == 3 else 0.0)
                            + (6.0 if ov_v <= 10.0 else (2.0 if ov_v <= 16.0 else (-8.0 if ov_v >= 25.0 else -2.0)))
                            + (4.0 if rr_v >= 1.8 else (1.0 if rr_v >= 1.2 else -3.0))
                            + (3.0 if sup_v >= 45.0 else (0.0 if sup_v >= 25.0 else -3.0)),
                            1,
                        )
                        v26_res_events.append([
                            d_str, d1_str, code, j, mj, lcnt, is_up_l,
                            round(ret_e1, 3), hold_e1, exit_d1, sc_v26, round(ov_v, 1), round(rr_v, 2),
                        ])

        # (B) 现行 V25.14 S1 四核对照基准（完全同口径 apples-to-apples PK）
        cand_s1 = [int(x) for x in np.where((~bp_arr) & (~zt_arr) & ((qc >= 2) | (tc >= 2)))[0] if 65 <= int(x) < n - 3]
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

            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            if not (sh20 and z20 and (sh60 or z60)): continue
            o1, l1 = float(O[i + 1]), float(L[i + 1])
            zt1_px = round(ci * 1.10 + 1e-8, 2)
            if o1 <= 0 or l1 >= zt1_px - 0.005 or _is_one_word_dt(O, H, L, C, i + 1): continue
            ep = _entry_dyn_price(ci, o1, l1, -3.5, 1.5, -0.8, 0.988)
            if ep is None: continue
            res = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, i + 1, ep, track_exit, stop_ratio=0.955)
            if res is None: continue
            ov_v = float(ov60_arr[i]); sup_v = float(sup60_arr[i])
            _, _, rr_v = _fast_first_sup_res(H, L, C, ma10_a, ma20_a, ma60_a, cost60_a, i)
            old_sc = _calc_s1_old_naked_score(s, i, pool_t, mv_today, ov_v, rr_v, sup_v, win0, scr0)
            v25_s1_events.append([d_str, d1_str, code, pool_t, old_sc, round(float(res[0]), 3), int(res[1]), res[2]])

    return ortho_cnts, pos_stats, neg_stats, v26_res_events, v25_s1_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V26.0 独立四图12单字全主板审计: {len(shard_quotes)} 只", flush=True)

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
    ortho_agg, pos_agg, neg_agg, br_agg = {}, {}, {}, {}
    all_v26_res, all_v25_s1 = [], []
    total_bars = 0
    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for oc, ps, ns, e26, e25, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            total_bars += nb
            for k, v in oc.items():
                ortho_agg[k] = ortho_agg.get(k, 0) + v
            for k, v in ps.items():
                p = pos_agg.get(k)
                if p is None: pos_agg[k] = list(v)
                else:
                    for idx_v in range(len(v)): p[idx_v] += v[idx_v]
            for k, v in ns.items():
                p = neg_agg.get(k)
                if p is None: neg_agg[k] = list(v)
                else:
                    for idx_v in range(len(v)): p[idx_v] += v[idx_v]
            all_v26_res.extend(e26)
            all_v25_s1.extend(e25)
            for dk, tup in dbr.items():
                prev = br_agg.get(dk)
                if prev is None: br_agg[dk] = [tup[0], tup[1], tup[2], tup[3]]
                else:
                    for idx_v in range(4): prev[idx_v] += tup[idx_v]

    os.makedirs(args.out_dir, exist_ok=True)
    out_path = os.path.join(args.out_dir, f"shard_{args.shard_idx}.json")
    payload = {
        "shard_idx": args.shard_idx, "stocks_total": len(shard_quotes), "stocks_ok": len(tasks),
        "bars": total_bars, "elapsed": round(time.time() - t0, 1),
        "ortho_agg": ortho_agg, "pos_agg": pos_agg, "neg_agg": neg_agg,
        "v26_res_events": all_v26_res, "v25_s1_events": all_v25_s1, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! V26多图共振={len(all_v26_res)} | V25现行S1={len(all_v25_s1)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== V26.0 纯 Python 合并与统计学检验引擎 (零 numpy 依赖) ====================
def _wilson_lb95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / float(n)
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def _t_pval_two_sided(mean_v: float, var_v: float, n: int) -> float:
    if n < 5 or var_v <= 1e-12:
        return 1.0
    se = math.sqrt(var_v / n)
    if se <= 1e-12:
        return 1.0
    z = abs(mean_v / se)
    return max(1e-12, math.erfc(z / math.sqrt(2.0)))


def _bh_fdr_q(p_vals):
    m = len(p_vals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: p_vals[i])
    q = [1.0] * m
    prev = 1.0
    for rank_rev in range(m - 1, -1, -1):
        idx = order[rank_rev]
        val = min(prev, p_vals[idx] * m / float(rank_rev + 1))
        q[idx] = val
        prev = val
    return q


def _sum_pos_buckets(pos_agg: dict, keys):
    out = [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0]
    for k in keys:
        v = pos_agg.get(k)
        if v:
            for j in range(9):
                out[j] += v[j]
    return out


def _fmt_pos_metrics(v):
    n = int(v[0])
    if n <= 0:
        return {"n": 0, "win": 0.0, "exp": 0.0, "pf": 0.0, "aw": 0.0, "al": 0.0, "bw": 0.0, "bl": 0.0, "hold": 0.0, "wlb": 0.0, "p": 1.0}
    wins = int(v[1])
    mean_r = v[2] / n
    var_r = max(0.0, v[3] / n - mean_r * mean_r)
    pf = (v[4] / v[5]) if v[5] > 1e-9 else (99.0 if v[4] > 0 else 0.0)
    aw = (v[4] / wins) if wins > 0 else 0.0
    losses = n - wins
    al = (v[5] / losses) if losses > 0 else 0.0
    return {
        "n": n, "win": wins / n * 100.0, "exp": mean_r, "pf": min(pf, 99.0),
        "aw": aw, "al": al, "bw": v[6] / n * 100.0, "bl": v[7] / n * 100.0,
        "hold": v[8] / n, "wlb": _wilson_lb95(wins, n),
        "p": _t_pval_two_sided(mean_r, var_r, n),
    }


def _sim_portfolio_v26(evs, br_map: dict, filter_fn, score_fn, max_slots: int = 3, base_w: float = 0.33, extra_fee: float = 0.0):
    by_day = defaultdict(list)
    for e in evs:
        if filter_fn(e):
            by_day[e[1]].append(e)
    all_days = sorted(by_day.keys())
    if not all_days:
        return {"tot": 0.0, "cagr": 0.0, "mdd": 0.0, "calmar": 0.0, "n": 0, "n_yr": 0.0, "win": 0.0, "pf": 0.0, "pos_y": 0, "tot_y": 0, "bear": 0.0, "bull": 0.0}

    eq = 100000.0
    peak = eq
    mdd = 0.0
    active = []  # [exit_d, alloc, ret_net]
    yr_eq_start = {}
    yr_eq_end = {}
    rets_all, rets_bear, rets_bull = [], [], []

    for d1 in all_days:
        # 1) 结算到期持仓
        still = []
        for ex_d, alloc, rn in active:
            if ex_d <= d1:
                eq += alloc * (rn / 100.0)
            else:
                still.append((ex_d, alloc, rn))
        active = still
        if eq > peak: peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > mdd: mdd = dd

        yr = d1[:4]
        if yr not in yr_eq_start:
            yr_eq_start[yr] = eq

        # 广度硬闸（与实盘一致：暖盘 >= 45%）
        br = br_map.get(d1)
        if br and br[0] >= 300 and (br[1] / br[0] * 100.0) < 45.0:
            yr_eq_end[yr] = eq
            continue

        slots_free = max_slots - len(active)
        if slots_free <= 0:
            yr_eq_end[yr] = eq
            continue

        day_cands = sorted(by_day[d1], key=score_fn, reverse=True)
        used_codes = set()
        for e in day_cands:
            if slots_free <= 0: break
            cd = e[2]
            if cd in used_codes: continue
            used_codes.add(cd)
            alloc = eq * base_w
            # e format: V25=[sd, d1, code, pool_t, old_sc, ret, hold, exit_d] (len 8)
            #           V26=[sd, d1, code, j, mj, lcnt, is_up_l, ret, hold, exit_d, sc_v26, ov, rr] (len 13)
            if len(e) == 8:
                rn = float(e[5]) - extra_fee
                ex_d = e[7]
            else:
                rn = float(e[7]) - extra_fee
                ex_d = e[9]
            active.append((ex_d, alloc, rn))
            rets_all.append(rn)
            if d1 < "2024-01-01": rets_bear.append(rn)
            else: rets_bull.append(rn)
            slots_free -= 1
        yr_eq_end[yr] = eq

    for ex_d, alloc, rn in active:
        eq += alloc * (rn / 100.0)
    if eq > peak: peak = eq
    mdd = max(mdd, (peak - eq) / peak * 100.0)
    if all_days:
        yr_eq_end[all_days[-1][:4]] = eq

    tot = (eq / 100000.0 - 1.0) * 100.0
    yrs = sorted(yr_eq_start.keys())
    n_yrs = max(len(yrs), 1)
    cagr = ((eq / 100000.0) ** (1.0 / max(n_yrs, 1)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = cagr / max(mdd, 0.5)
    pos_y = sum(1 for y in yrs if yr_eq_end.get(y, yr_eq_start[y]) > yr_eq_start[y] * 1.0001)
    wins = sum(1 for r in rets_all if r > 0)
    gp = sum(r for r in rets_all if r > 0)
    gl = sum(-r for r in rets_all if r < 0)
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "tot": tot, "cagr": cagr, "mdd": mdd, "calmar": calmar,
        "n": len(rets_all), "n_yr": len(rets_all) / float(n_yrs),
        "win": (wins / len(rets_all) * 100.0) if rets_all else 0.0,
        "pf": min(pf, 99.0), "pos_y": pos_y, "tot_y": len(yrs),
        "bear": (sum(rets_bear) / len(rets_bear)) if rets_bear else 0.0,
        "bull": (sum(rets_bull) / len(rets_bull)) if rets_bull else 0.0,
    }


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    st_tot = st_ok = tot_bars = 0
    max_el = 0.0
    ortho_agg, pos_agg, neg_agg, br_map = {}, {}, {}, {}
    v26_res_evs, v25_s1_evs = [], []

    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_tot += int(d.get("stocks_total", 0))
        st_ok += int(d.get("stocks_ok", 0))
        tot_bars += int(d.get("bars", 0))
        max_el = max(max_el, float(d.get("elapsed", 0.0)))
        for k, v in (d.get("ortho_agg") or {}).items():
            ortho_agg[k] = ortho_agg.get(k, 0) + int(v)
        for k, v in (d.get("pos_agg") or {}).items():
            p = pos_agg.get(k)
            if p is None: pos_agg[k] = list(v)
            else:
                for i in range(len(v)): p[i] += v[i]
        for k, v in (d.get("neg_agg") or {}).items():
            p = neg_agg.get(k)
            if p is None: neg_agg[k] = list(v)
            else:
                for i in range(len(v)): p[i] += v[i]
        v26_res_evs.extend(d.get("v26_res_events") or [])
        v25_s1_evs.extend(d.get("v25_s1_events") or [])
        for dk, tup in (d.get("daily_br") or {}).items():
            prev = br_map.get(dk)
            if prev is None: br_map[dk] = list(tup)
            else:
                for i in range(4): prev[i] += tup[i]

    now_bj = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    lines = []
    lines.append("=" * 176)
    lines.append(f"🔬 V26.0 25人委员会「独立正交四图 × 12单字(6正+6负) · 6年全主板实测审计与反过拟合打假总报告」({now_bj})")
    lines.append("=" * 176)
    lines.append(f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {tot_bars:,} 根 | 最慢分片: {max_el:.1f}s | V26多图共振样本: {len(v26_res_evs):,} | V25现行S1对照: {len(v25_s1_evs):,}")
    lines.append("零水分铁律: 100%严格因果 · 图1纯价格结构 / 图2纯量资筹 / 图3六灯 / 图4纯相对强弱与效率(零跨图抄作业) · 暖盘G3 · 09:25动态挂-1.2% · 双边扣0.25%费滑 · 严禁ST/亏损")
    lines.append("")

    # ==================== 【表0】独立四图正交性打假矩阵 (Jaccard 重叠率) ====================
    lines.append("【表0】🧪 独立四图「正交性 / 伪独立打假矩阵」（Jaccard重合率越低=越真独立；<25%为高度独立，>60%说明抄作业）")
    lines.append("-" * 176)
    lines.append(f"  {'检测维度':<22} | {'图1(主图价)次':>12} | {'图2(量资筹)次':>12} | {'图4(强弱RS)次':>12} | {'图1∩图2重合':>11} | {'图1∩图4重合':>11} | {'图2∩图4重合':>11} | {'三图共振次':>10} | {'独立性裁决'}")
    def _jaccard_row(prefix, label):
        m = {x: ortho_agg.get(f"{prefix}_{x}", 0) for x in range(1, 8)}
        c1 = m[1] + m[3] + m[5] + m[7]
        c2 = m[2] + m[3] + m[6] + m[7]
        c4 = m[4] + m[5] + m[6] + m[7]
        i12 = m[3] + m[7]; u12 = c1 + c2 - i12
        i14 = m[5] + m[7]; u14 = c1 + c4 - i14
        i24 = m[6] + m[7]; u24 = c2 + c4 - i24
        j12 = (i12 / u12 * 100.0) if u12 > 0 else 0.0
        j14 = (i14 / u14 * 100.0) if u14 > 0 else 0.0
        j24 = (i24 / u24 * 100.0) if u24 > 0 else 0.0
        mx = max(j12, j14, j24)
        verdict = "✅ 高度独立正交" if mx < 25.0 else ("🟢 独立良好" if mx < 45.0 else "⚠️ 重合偏高需审查")
        lines.append(f"  {label:<22} | {c1:>12,} | {c2:>12,} | {c4:>12,} | {j12:>10.1f}% | {j14:>10.1f}% | {j24:>10.1f}% | {m[7]:>10,} | {verdict}")
    _jaccard_row("pA", "全部正面单字(总计)")
    for j, kw in enumerate(POS_KW_CN):
        _jaccard_row(f"p{j}", f"正面单字【{kw}】")
    _jaccard_row("nA", "全部负面单字(总计)")
    lines.append("")

    # ==================== 【表1】单图独立 6 正面单字大考 (3图 × 6字 = 18路) ====================
    lines.append("【表1】📊 三图各自独立 6 个正面单字（底/启/吸/推/突/攻）6年全主板单图表现（检验每个图自身技术面是否扎实、不滥竽充数）")
    lines.append("-" * 176)
    lines.append(f"  {'图别 × 单字':<24} | {'6年次数':>8} | {'年均次':>6} | {'胜率':>6} | {'Wilson下界':>9} | {'单笔期望':>8} | {'PF':>5} | {'均盈/均亏':>11} | {'熊(21-23)期望/PF':>17} | {'牛(24-26)期望/PF':>17} | {'BH-FDR q':>8} | {'技术面评级'}")
    t1_rows = []
    for ch_id, ch_nm in [(1, "图1·主图价"), (2, "图2·量资筹"), (4, "图4·强弱RS")]:
        for j, kw in enumerate(POS_KW_CN):
            b0 = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"C_{j}_{ch_id}_0"]))
            b1 = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"C_{j}_{ch_id}_1"]))
            ba = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"C_{j}_{ch_id}_0", f"C_{j}_{ch_id}_1"]))
            t1_rows.append((f"{ch_nm} · 【{kw}】", ba, b0, b1))
    qs1 = _bh_fdr_q([r[1]["p"] for r in t1_rows])
    for (lbl, ba, b0, b1), qv in zip(t1_rows, qs1):
        grade = "🌟 扎实真边际" if (ba["n"] >= 60 and ba["exp"] >= 0.45 and ba["pf"] >= 1.30 and b0["exp"] > 0 and b1["exp"] > 0 and qv < 0.05) else (
            "🟢 有效辅助" if (ba["n"] >= 30 and ba["exp"] >= 0.15 and ba["pf"] >= 1.12 and qv < 0.10) else (
                "🟡 偏弱仅参考" if ba["exp"] >= 0 else "❌ 负期望需重写"
            )
        )
        lines.append(
            f"  {lbl:<24} | {ba['n']:>8,} | {ba['n']/6.0:>6.1f} | {ba['win']:>5.1f}% | {ba['wlb']:>8.1f}% | {ba['exp']:>+7.2f}% | {ba['pf']:>5.2f} | "
            f"+{ba['aw']:>4.2f}/-{ba['al']:<4.2f} | {b0['exp']:>+6.2f}%({b0['pf']:>4.2f})   | {b1['exp']:>+6.2f}%({b1['pf']:>4.2f})   | {qv:>8.4f} | {grade}"
        )
    lines.append("")

    # ==================== 【表2】6 正面单字 × 7 种三图共振掩码全排列穷举 (42组合 + BH-FDR) ====================
    lines.append("【表2】🧮 组合数学全排列穷举：6 正面单字 × 7 种三图共振位掩码（检验单图 vs 双图独立共振 vs 三图满血共振，BH-FDR防假阳性）")
    lines.append("-" * 176)
    lines.append(f"  {'单字 × 三图共振组合':<28} | {'6年次数':>7} | {'年均':>5} | {'胜率':>6} | {'W95下界':>7} | {'单笔期望':>8} | {'PF':>5} | {'大赚>=5':>7} | {'深亏<-4':>7} | {'熊(21-23)期望/PF':>17} | {'牛(24-26)期望/PF':>17} | {'FDR q':>7} | {'入池裁决'}")
    t2_rows = []
    for j, kw in enumerate(POS_KW_CN):
        for mj in (1, 2, 4, 3, 5, 6, 7):
            b0 = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"M_{j}_{mj}_0"]))
            b1 = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"M_{j}_{mj}_1"]))
            ba = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"M_{j}_{mj}_0", f"M_{j}_{mj}_1"]))
            t2_rows.append((j, kw, mj, ba, b0, b1))
    qs2 = _bh_fdr_q([r[3]["p"] for r in t2_rows])
    pass_combos = []
    for (j, kw, mj, ba, b0, b1), qv in zip(t2_rows, qs2):
        if ba["n"] < 15:
            vd = "⚪ 样本<15跳过"
        elif ba["exp"] >= 0.70 and ba["pf"] >= 1.50 and b0["exp"] > 0 and b1["exp"] > 0 and qv < 0.05:
            vd = "🏆 S级·主战入选"
            pass_combos.append((j, kw, mj, ba, qv))
        elif ba["exp"] >= 0.35 and ba["pf"] >= 1.25 and b0["exp"] > 0 and b1["exp"] > 0 and qv < 0.10:
            vd = "🟢 A级·合规入选"
            pass_combos.append((j, kw, mj, ba, qv))
        elif ba["exp"] > 0:
            vd = "🟡 仅留图上看"
        else:
            vd = "❌ 剔出选股"
        lbl = f"【{kw}】· {MASK_CN[mj]}"
        lines.append(
            f"  {lbl:<28} | {ba['n']:>7,} | {ba['n']/6.0:>5.1f} | {ba['win']:>5.1f}% | {ba['wlb']:>6.1f}% | {ba['exp']:>+7.2f}% | {ba['pf']:>5.2f} | "
            f"{ba['bw']:>6.1f}% | {ba['bl']:>6.1f}% | {b0['exp']:>+6.2f}%({b0['pf']:>4.2f})   | {b1['exp']:>+6.2f}%({b1['pf']:>4.2f})   | {qv:>7.4f} | {vd}"
        )
    lines.append("")

    # ==================== 【表3】双图+共振单字 × 图3六灯排座(灯数 × 升灯) 交互精算 ====================
    lines.append("【表3】💡 双图+共振正面单字 × 图3六灯排座（1~2灯 / 3~4灯 / 5~6灯 × 升灯/非升灯）精准配灯表")
    lines.append("-" * 176)
    lines.append(f"  {'单字(>=2图共振) × 六灯状态':<32} | {'6年次数':>7} | {'胜率':>6} | {'单笔期望':>8} | {'PF':>5} | {'熊(21-23)期望/PF':>17} | {'牛(24-26)期望/PF':>17}")
    lb_nm = {0: "1~2灯(低灯)", 1: "3~4灯(中灯)", 2: "5~6灯(高灯)"}
    for j, kw in enumerate(POS_KW_CN):
        for lb in (0, 1, 2):
            for up_f in (1, 0):
                b0 = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"L_{j}_{lb}_{up_f}_0"]))
                b1 = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"L_{j}_{lb}_{up_f}_1"]))
                ba = _fmt_pos_metrics(_sum_pos_buckets(pos_agg, [f"L_{j}_{lb}_{up_f}_0", f"L_{j}_{lb}_{up_f}_1"]))
                if ba["n"] < 20:
                    continue
                lbl = f"【{kw}】· {lb_nm[lb]} · {'↗升灯' if up_f else '→稳/掉'}"
                lines.append(
                    f"  {lbl:<32} | {ba['n']:>7,} | {ba['win']:>5.1f}% | {ba['exp']:>+7.2f}% | {ba['pf']:>5.2f} | "
                    f"{b0['exp']:>+6.2f}%({b0['pf']:>4.2f})   | {b1['exp']:>+6.2f}%({b1['pf']:>4.2f})"
                )
    lines.append("")

    # ==================== 【表4】6 负面单字(压/撤/落/雷/炸/破) 逃命排雷准确率大考 ====================
    lines.append("【表4】🚨 6 个负面单字（压/撤/落/雷/炸/破）在三图上的「排雷逃命效力大考」（未来3日/5日下跌率与大跌捕获率 vs 全市场基准）")
    lines.append("-" * 176)
    lines.append(f"  {'负面单字 × 触发维度':<28} | {'触发次数':>9} | {'3日下跌率':>8} | {'3日均涨跌':>8} | {'3日大跌<-5':>9} | {'5日下跌率':>8} | {'5日均涨跌':>8} | {'5日最大回撤':>10} | {'排雷有效性'}")
    base_n = neg_agg.get("BASE") or [1, 0, 0.0, 0, 0, 0.0, 0, 0.0]
    b_r5 = base_n[5] / max(base_n[0], 1)
    def _print_neg_line(lbl, v):
        if not v or v[0] <= 0: return
        nn = v[0]
        dn3, mr3, c3 = v[1] / nn * 100.0, v[2] / nn, v[3] / nn * 100.0
        dn5, mr5, c5, mdd5 = v[4] / nn * 100.0, v[5] / nn, v[6] / nn * 100.0, v[7] / nn
        if lbl.startswith("【全市场"):
            vd = "— 无条件基准"
        else:
            diff5 = mr5 - b_r5
            vd = "🔥 强逃命真雷" if (diff5 <= -0.60 or c5 >= 22.0) else ("🟢 有效预警" if (diff5 <= -0.20 or dn5 >= 53.0) else "🟡 偏弱警戒")
        lines.append(f"  {lbl:<28} | {nn:>9,} | {dn3:>7.1f}% | {mr3:>+7.2f}% | {c3:>8.1f}% | {dn5:>7.1f}% | {mr5:>+7.2f}% | {mdd5:>+9.2f}% | {vd}")
    _print_neg_line("【全市场无条件基准】", base_n)
    for j, nkw in enumerate(NEG_KW_CN):
        for tag, tnm in [("C1", "图1·主图价"), ("C2", "图2·量资筹"), ("C4", "图4·强弱RS"), ("M2P", "🔥>=2图共振")]:
            _print_neg_line(f"负面【{nkw}】· {tnm}", neg_agg.get(f"n{j}_{tag}"))
    lines.append("")

    # ==================== 【表5】¥100,000 真实账户资金曲线对比 (V25.14现行S1 vs V26.0正交新四核) ====================
    lines.append("【表5】⚔️ ¥100,000 实盘资金曲线大对决：V25.14 现行四核(低频) vs V26.0 正交四图新战线（双边0.25%费滑 + 额外+0.15%滑点压测）")
    lines.append("-" * 176)
    lines.append(f"  {'策略方案':<44} | {'6年复利':>8} | {'年化':>6} | {'回撤':>6} | {'卡玛':>5} | {'总笔(年均)':>11} | {'胜率':>6} | {'PF':>5} | {'年正':>4} | {'熊/牛单笔期望':>15} | {'+0.15%滑点后'}")
    # 自动挑出通过 BH-FDR 检验的双图+正交黄金组合集合
    gold_pairs = set((j, mj) for (j, kw, mj, ba, qv) in pass_combos if mj in (3, 5, 6, 7))
    duels = [
        ("🏆 V25.14 现行四核(原三战线 · 裸分>=50)", v25_s1_evs, lambda e: True, lambda e: (3 if e[3] in ("LOW_QI", "DI_TO_QI") else 2, float(e[4])), 2, 0.45),
        ("🔬 V26.0 正交全双图+(6字全收 · 不挑字对照)", v26_res_evs, lambda e: True, lambda e: (1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("🔥 V26.0 正交【启】>=2图共振(3~4灯优先)", v26_res_evs, lambda e: e[3] == 1, lambda e: (1 if 3 <= e[5] <= 4 else 0, 1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("🔥 V26.0 正交【吸】>=2图共振(低位去毒新吸)", v26_res_evs, lambda e: e[3] == 2, lambda e: (1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("🔥 V26.0 正交【推】>=2图共振(贴线温和推升)", v26_res_evs, lambda e: e[3] == 3, lambda e: (1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("🔥 V26.0 正交【突】>=2图共振(含低位平台突)", v26_res_evs, lambda e: e[3] == 4, lambda e: (e[6], 1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("🔥 V26.0 正交【攻】>=2图共振(去毒强攻)", v26_res_evs, lambda e: e[3] == 5, lambda e: (e[6], 1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("👑 V26.0 正交【启+吸+突】三主线组合(裸分>=50)", v26_res_evs, lambda e: e[3] in (1, 2, 4) and float(e[10]) >= 50.0, lambda e: (1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("👑 V26.0 正交【FDR过关黄金组合】(仅严选真边际)", v26_res_evs, lambda e: (e[3], e[4]) in gold_pairs and float(e[10]) >= 48.0, lambda e: (1 if e[4] == 7 else 0, float(e[10])), 3, 0.33),
        ("👑 V26.0 正交【三图满血(主+资+雷)全字精锐】", v26_res_evs, lambda e: e[4] == 7, lambda e: (float(e[10]), -float(e[11])), 3, 0.33),
    ]
    for lbl, evs, ffn, sfn, ms, bw in duels:
        r0 = _sim_portfolio_v26(evs, br_map, ffn, sfn, max_slots=ms, base_w=bw, extra_fee=0.0)
        r1 = _sim_portfolio_v26(evs, br_map, ffn, sfn, max_slots=ms, base_w=bw, extra_fee=0.15)
        lines.append(
            f"  {lbl:<44} | {r0['tot']:>+7.1f}% | {r0['cagr']:>+5.1f}% | -{r0['mdd']:>4.1f}% | {r0['calmar']:>5.2f} | "
            f"{r0['n']:>4}({r0['n_yr']:>4.0f}/y) | {r0['win']:>5.1f}% | {r0['pf']:>5.2f} | {r0['pos_y']}/{r0['tot_y']} | "
            f"{r0['bear']:>+5.2f}/{r0['bull']:>+5.2f}% | {r1['tot']:>+10.1f}%"
        )
    lines.append("=" * 176)

    os.makedirs(os.path.dirname(REPORT_TXT_PATH), exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    s_lines = [
        f"## 🔬 V26.0 独立正交四图 × 12单字(6正+6负) 6年全主板大考完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | 历史K线: **{tot_bars:,} 根** | V26多图共振样本: **{len(v26_res_evs):,}** vs V25现行S1: **{len(v25_s1_evs):,}**",
        f"- 通过 BH-FDR + 熊牛双正严选的黄金单字共振组合数: **{len(pass_combos)}** 组",
        "\n📥 请下载 **Assets → `backtest_t1_6y_report.txt`** 发回给我，委员会将按实测胜率、正交度与逃命准确率最终定版，再一次性同步写入 `core_v98.py`、`watch_dashboard.py` 与 `dashboard_template.html`！",
    ]
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(s_lines) + "\n")
    print("✅ 已生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V26.0 独立正交四图 × 12单字(6正+6负) 6年全主板回测审计引擎")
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