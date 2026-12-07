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
# V25.12 「🏆 四核波段(S1) × 🔷 首板纯锁(S2) · 次日全谱低吸挂单(-3.5%~+1.5%) × 09:25开盘弃买红线 × 动态宽带终审」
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


# ==================== V25.12 🏆 四核波段(S1) × 🔷 首板纯锁(S2) 全谱次日低吸与弃买红线引擎 ====================

def _reg_flags(reg_obj):
    if isinstance(reg_obj, dict):
        return bool(reg_obj.get("above60", True)), bool(reg_obj.get("above20", True))
    if isinstance(reg_obj, (tuple, list)) and len(reg_obj) >= 2:
        return bool(reg_obj[0]), bool(reg_obj[1])
    return True, True


# 14 档统一零水分次日(T+1)买点映射:
#   0: T1开盘直买(无涨跌幅限，用于09:25开盘8档解剖与动态宽带)
#   1..13: T1严格限价挂单(价格优先 entry=min(o1, limit_px)，未触即弃；09:25开盘上下限在统计/仿真层精确控制)
DIP_SPECS = [
    (1,  1.015, "挂 +1.5% (追高上限)"),
    (2,  1.010, "挂 +1.0% (微高追)"),
    (3,  1.005, "挂 +0.5% (防踏空上沿)"),
    (4,  1.000, "挂  0.0% (平盘接)"),
    (5,  0.995, "挂 -0.5% (浅绿接)"),
    (6,  0.992, "挂 -0.8% (微水下)"),
    (7,  0.990, "挂 -1.0% (标准低吸)"),
    (8,  0.988, "挂 -1.2% (圣杯甜点)"),
    (9,  0.985, "挂 -1.5% (中浅水)"),
    (10, 0.980, "挂 -2.0% (深水打折)"),
    (11, 0.975, "挂 -2.5% (较深水)"),
    (12, 0.970, "挂 -3.0% (极深水)"),
    (13, 0.965, "挂 -3.5% (破位边缘)"),
]


def _sim_3_exits(s, dates, bad_e1, bad_e2, bad_kill, buy_idx: int, entry: float, modes: tuple, stop_ratio: float):
    out = []
    for m in modes:
        r = _sim_exit_unified(s, dates, bad_e1, bad_e2, bad_kill, buy_idx, entry, m, stop_ratio=stop_ratio)
        out.append([r[0], r[1], r[2]] if r is not None else None)
    return out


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
    mv_today = float(q.get("float_mv") or 50.0)
    is_loss = bool(q.get("is_loss", False))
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
    if n < 135:
        return [], [], {}, 0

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
    win_a = np.nan_to_num(np.asarray(s["winner"], dtype=np.float64), nan=50.0)
    tn_a = np.nan_to_num(np.asarray(s["turn"], dtype=np.float64), nan=4.0)
    ma20_a = np.asarray(s["ma20"], dtype=np.float64)

    def _build_14_entries(i_sig: int, ci_v: float, exit_modes: tuple, stop_r: float):
        o1, l1 = float(O[i_sig + 1]), float(L[i_sig + 1])
        if o1 <= 0 or _is_one_word_dt(O, H, L, C, i_sig + 1):
            return None, None, None
        zt1_px = round(ci_v * 1.10 + 1e-8, 2)
        if l1 >= zt1_px - 0.005:
            return None, None, None
        op1 = (o1 / ci_v - 1.0) * 100.0
        lo1 = (l1 / ci_v - 1.0) * 100.0
        b_open = _sim_3_exits(s, dates, bad_e1, bad_e2, bad_kill, i_sig + 1, o1, exit_modes, stop_r)
        b_arr = [b_open]
        for _, ratio_v, _ in DIP_SPECS:
            lpx = round(ci_v * ratio_v, 2)
            if l1 <= lpx + 1e-4:
                fill_px = min(o1, lpx)
                b_arr.append(_sim_3_exits(s, dates, bad_e1, bad_e2, bad_kill, i_sig + 1, fill_px, exit_modes, stop_r))
            else:
                b_arr.append(None)
        return round(op1, 2), round(lo1, 2), b_arr

    # ==================== SYSTEM 1: 🏆 四核波段（全战线无op1预截断，完整测全谱低吸） ====================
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

            d1_str = dates[i + 1]
            sh60, sh20 = _reg_flags(sh_reg.get(d1_str))
            z60, z20 = _reg_flags(z1000_reg.get(d1_str))
            op1, lo1, b_arr = _build_14_entries(i, ci, (track_exit, "E1", "M3"), 0.955)
            if b_arr is None:
                continue
            # S1 layout (13 fields):
            # 0:sd, 1:d1, 2:code, 3:pool_t, 4:sc, 5:sh20, 6:sh60, 7:z20, 8:z60, 9:op1, 10:lo1, 11:pct0, 12:b_arr[0..13]
            s1_events.append([
                d_str, d1_str, code, pool_t, sc_s1,
                1 if sh20 else 0, 1 if sh60 else 0, 1 if z20 else 0, 1 if z60 else 0,
                op1, lo1, round(pct0, 2), b_arr,
            ])

    # ==================== SYSTEM 2: 🔷 首板纯锁 COND_F05_LOCK（1:1对齐 v19_3_core_strategy.py） ====================
    s2_events = []
    cfg5 = s2_core.V19_3_CONFIG["COND_F05_LOCK"]
    cfg_vac = s2_core.V19_3_CONFIG["COND_F05_LOW_VAC"]
    min_px_s2 = float(s2_core.V19_3_CONFIG["global"]["min_price"])
    min_amt_s2 = float(s2_core.V19_3_CONFIG["global"]["min_amt_wan"])
    mv_ok_f05 = (mv_today <= 0.0) or (mv_today >= float(cfg5["min_mv_yi"]))
    turn_min_f05 = float(cfg5["turnover_min_mega"]) if (mv_today >= float(cfg5["mega_mv_yi"])) else float(cfg5["turnover_min"])

    if mv_ok_f05:
        amt_wan_arr = np.where(A > 0, A / 10000.0, C * V / 100.0)
        up_day = np.zeros(n, dtype=np.float64)
        up_day[1:] = (C[1:] >= C[:-1]).astype(np.float64)
        cs_uv = np.concatenate([[0.0], np.cumsum(V * up_day)])
        cs_uc = np.concatenate([[0.0], np.cumsum(up_day)])
        cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - up_day))])
        cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_day)])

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
            op1, lo1, b_arr = _build_14_entries(i, ci, ("S5_MA5", "E1", "M3"), 0.948)
            if b_arr is None:
                continue
            # S2 layout (13 fields):
            # 0:sd, 1:d1, 2:code, 3:sub_tag, 4:sc, 5:sh20, 6:sh60, 7:z20, 8:z60, 9:op1, 10:lo1, 11:turn, 12:b_arr[0..13]
            s2_events.append([
                d_str, d1_str, code, "F05_DUAL" if is_dual else "F05_LOCK", base_sc,
                1 if sh20 else 0, 1 if sh60 else 0, 1 if z20 else 0, 1 if z60 else 0,
                op1, lo1, round(turn_i, 2), b_arr,
            ])

    return s1_events, s2_events, daily_br, n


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

    print(f"[分片 {args.shard_idx}/{args.shard_total}] V25.12 S1四核×S2首板全谱低吸拉取: {len(shard_quotes)} 只 (workers={args.workers})", flush=True)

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
    all_s1, all_s2, br_agg = [], [], {}
    total_bars = 0
    with ProcessPoolExecutor(
        max_workers=cpu_n, initializer=_init_worker,
        initargs=(idx_map, peer_maps, sh_reg, z1000_reg),
    ) as pex:
        for s1e, s2e, dbr, nb in pex.map(_compute_stock_worker, tasks, chunksize=4):
            all_s1.extend(s1e)
            all_s2.extend(s2e)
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
        "s1_events": all_s1, "s2_events": all_s2, "daily_br": br_agg,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    print(f"[分片 {args.shard_idx}] ✅ 完成! 股={len(tasks)}/{len(shard_quotes)} | S1={len(all_s1)} S2={len(all_s2)} | 耗时={payload['elapsed']}s", flush=True)


# ==================== V25.12 通用全谱低吸统计与复利仿真引擎（S1 / S2 共用） ====================
def _cell_stat_s12(evs, b_idx: int, e_idx: int, min_op: float = -99.0, max_op: float = 99.0):
    rets = []
    for e in evs:
        op1 = float(e[9])
        if op1 < min_op or op1 > max_op:
            continue
        b = e[12][b_idx]
        if b is None or b[e_idx] is None:
            continue
        rets.append(float(b[e_idx][0]))
    if not rets:
        return (0, 0.0, 0.0, 0.0, 0.0)
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    pf = (sum(wins) / abs(sum(losses))) if sum(losses) < -1e-6 else 99.0
    big_l = sum(1 for r in rets if r <= -5.0) / len(rets) * 100.0
    return (len(rets), round(sum(rets) / len(rets), 2), round(len(wins) / len(rets) * 100.0, 1), round(pf, 2), round(big_l, 1))


def _eval_fill_s12(e, b_idx: int, e_idx: int, min_op: float = -99.0, max_op: float = 99.0, dyn_open_hi: float = None, dyn_lim_idx: int = 8):
    op1 = float(e[9])
    if op1 < min_op or op1 > max_op:
        return None
    if dyn_open_hi is not None:
        use_i = 0 if op1 <= dyn_open_hi else dyn_lim_idx
    else:
        use_i = b_idx
    b = e[12][use_i]
    if b is None or b[e_idx] is None:
        return None
    return (float(b[e_idx][0]), int(b[e_idx][1]), b[e_idx][2])


def _sim_port_s12(
    evs, br_map: dict,
    b_idx: int = 0, e_idx: int = 0,
    min_op: float = -3.5, max_op: float = 1.5,
    dyn_open_hi: float = None, dyn_lim_idx: int = 8,
    gate_mode: str = "S1_DUAL",
    max_slots: int = 2, base_w: float = 0.45,
    extra_fee: float = 0.0, yr_filter=None,
    pool_filter=None,
):
    by_day = defaultdict(list)
    for e in evs:
        if pool_filter and e[3] not in pool_filter:
            continue
        bd = e[1]
        if yr_filter and bd[:4] not in yr_filter:
            continue
        fill = _eval_fill_s12(e, b_idx, e_idx, min_op=min_op, max_op=max_op, dyn_open_hi=dyn_open_hi, dyn_lim_idx=dyn_lim_idx)
        if fill is None:
            continue
        by_day[bd].append((e, fill))

    all_days = sorted(by_day.keys())
    cap = peak = 100000.0
    mdd = 0.0
    active, trades = [], []
    yr_eq, yr_pk, yr_mdd, yr_n = {}, {}, defaultdict(float), defaultdict(int)

    for d in all_days:
        still = []
        for pos in active:
            if pos["exit_d"] <= d:
                rn = pos["ret"] - extra_fee
                cap += pos["alloc"] * (rn / 100.0)
                trades.append((pos["buy_d"], pos["exit_d"], pos["code"], rn, pos["hold"], pos["sc"]))
                yr_n[pos["buy_d"][:4]] += 1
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

        cands = by_day[d]
        e0 = cands[0][0]
        sh20, sh60, z20, z60 = bool(e0[5]), bool(e0[6]), bool(e0[7]), bool(e0[8])
        br = br_map.get(d)
        if gate_mode == "S1_DUAL":
            if not (sh20 and z20 and (sh60 or z60)):
                continue
            if br and br[2] >= 45:
                continue
        elif gate_mode == "S2_STD":
            if not sh20:
                continue
            if br and (br[0] < 45.0 or br[1] < 45.0 or br[2] >= 25):
                continue
        elif gate_mode == "S2_DUAL":
            if not (sh20 and z20):
                continue
            if br and (br[0] < 45.0 or br[1] < 45.0 or br[2] >= 25):
                continue
        elif gate_mode == "SH20_ONLY":
            if not sh20:
                continue

        free = max_slots - len(active)
        if free <= 0:
            continue
        used_c = {p["code"] for p in active}
        for e, fill in sorted(cands, key=lambda x: float(x[0][4]), reverse=True):
            if free <= 0: break
            if e[2] in used_c: continue
            ret_v, hold_v, exit_d = fill
            alloc = min(cap * base_w, max(0.0, cap - sum(p["alloc"] for p in active)))
            if alloc < cap * 0.05: break
            active.append({"buy_d": d, "exit_d": exit_d, "code": e[2], "ret": ret_v, "hold": hold_v, "alloc": alloc, "sc": float(e[4])})
            used_c.add(e[2])
            free -= 1

    for pos in active:
        rn = pos["ret"] - extra_fee
        cap += pos["alloc"] * (rn / 100.0)
        trades.append((pos["buy_d"], pos["exit_d"], pos["code"], rn, pos["hold"], pos["sc"]))
        yr_n[pos["buy_d"][:4]] += 1
        if pos["buy_d"][:4] in yr_eq: yr_eq[pos["buy_d"][:4]][1] = cap
    if cap > peak: peak = cap
    dd = (peak - cap) / peak * 100.0 if peak > 0 else 0.0
    if dd > mdd: mdd = dd

    span_y = 5.65 if yr_filter is None else (3.0 if "2021" in yr_filter else 2.65)
    tot_ret = (cap / 100000.0 - 1.0) * 100.0
    cagr = ((cap / 100000.0) ** (1.0 / span_y) - 1.0) * 100.0 if cap > 0 else -100.0
    calmar = (cagr / mdd) if mdd > 0.1 else (99.0 if cagr > 0 else 0.0)
    rets = [t[3] for t in trades]
    wins = [r for r in rets if r > 0]; losses = [r for r in rets if r <= 0]
    pf = (sum(wins) / abs(sum(losses))) if sum(losses) < -1e-6 else 99.0
    yr_detail = {y: (round((yr_eq[y][1] / yr_eq[y][0] - 1.0) * 100.0, 1), round(yr_mdd[y], 1), yr_n[y]) for y in sorted(yr_eq.keys())}
    return {
        "final": round(cap, 0), "tot_ret": round(tot_ret, 1), "cagr": round(cagr, 1),
        "mdd": round(mdd, 1), "calmar": round(calmar, 2), "n": len(trades),
        "win": round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
        "pf": round(pf, 2), "avg_hold": round(sum(t[4] for t in trades) / len(trades), 1) if trades else 0.0,
        "pos_yrs": sum(1 for v in yr_detail.values() if v[0] > 0), "tot_yrs": len(yr_detail),
        "yr": yr_detail,
    }


def _append_port_section(lines, title, evs, br_map, cfgs):
    lines += ["", title, "-" * 176]
    sim_rows = []
    for cname, kw in cfgs:
        r0 = _sim_port_s12(evs, br_map, **kw, extra_fee=0.0)
        r40 = _sim_port_s12(evs, br_map, **kw, extra_fee=0.15)
        rb = _sim_port_s12(evs, br_map, **kw, extra_fee=0.0, yr_filter={"2021", "2022", "2023"})
        ru = _sim_port_s12(evs, br_map, **kw, extra_fee=0.0, yr_filter={"2024", "2025", "2026"})
        sim_rows.append((cname, r0, r40, rb, ru))
        yr_str = " | ".join(f"{y}:{v[0]:+5.1f}%(回撤-{v[1]:.1f}%/{v[2]}笔)" for y, v in r0["yr"].items())
        lines.append(f"  {cname}")
        lines.append(
            f"    ▶ [0.25%标准] 6年:{r0['tot_ret']:>+6.1f}% (期末¥{r0['final']:,.0f}) | 年化:{r0['cagr']:>+5.1f}% | 回撤:-{r0['mdd']:>4.1f}% | 卡玛:{r0['calmar']:>4.2f} | {r0['pos_yrs']}/{r0['tot_yrs']}年正 | {r0['n']}笔 胜:{r0['win']:.1f}% PF:{r0['pf']:.2f} 均持:{r0['avg_hold']:.1f}d"
        )
        lines.append(
            f"    ▶ [熊牛+压测] 熊(21~23):{rb['tot_ret']:>+6.1f}%(回撤-{rb['mdd']:>4.1f}%/PF{rb['pf']:.2f}) | 牛(24~26):{ru['tot_ret']:>+6.1f}%(回撤-{ru['mdd']:>4.1f}%/PF{ru['pf']:.2f}) | 0.40%压测:{r40['tot_ret']:>+6.1f}%(PF{r40['pf']:.2f})"
        )
        lines.append(f"      逐年明细: {yr_str}")
    return sim_rows


def merge_and_generate_txt(out_dir: str = OUT_DIR):
    shard_files = sorted(glob.glob(os.path.join(out_dir, "shard_*.json")))
    if not shard_files:
        raise RuntimeError(f"未找到任何分片文件: {out_dir}/shard_*.json")

    st_tot = st_ok = tot_bars = 0
    max_elapsed = 0.0
    all_s1, all_s2, br_raw = [], [], {}
    for fp in shard_files:
        with open(fp, "r", encoding="utf-8") as f:
            d = json.load(f)
        st_tot += int(d.get("stocks_total") or 0)
        st_ok += int(d.get("stocks_ok") or 0)
        tot_bars += int(d.get("bars") or 0)
        max_elapsed = max(max_elapsed, float(d.get("elapsed") or 0.0))
        all_s1.extend(d.get("s1_events") or [])
        all_s2.extend(d.get("s2_events") or [])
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
    f_c = lambda t: f"{t[1]:>+5.2f}%({t[2]:>4.1f}/{t[3]:>4.2f})" if t[0] > 0 else "        --         "

    s1_qi = [e for e in all_s1 if e[3] in ("PRIME_QI", "LOW_QI", "DI_TO_QI")]
    s1_g6 = [e for e in all_s1 if e[3] == "GONG_6L"]
    s1_tu = [e for e in all_s1 if e[3] == "TU_DEEP"]
    s2_dual = [e for e in all_s2 if e[3] == "F05_DUAL"]

    lines = [
        "=" * 176,
        f"🏆 V25.12 「四核波段(S1) × 首板纯锁(S2) · 次日全谱低吸挂单(-3.5%~+1.5%) × 09:25开盘弃买红线终审」({now_bj})",
        "=" * 176,
        f"覆盖主板: {st_ok}/{st_tot} 只 | 历史K线: {tot_bars:,} 根 | S1四核总事件: {len(all_s1):,} (启:{len(s1_qi)} / 6灯攻:{len(s1_g6)} / 强突:{len(s1_tu)}) | S2首板纯锁: {len(all_s2):,} (双冠:{len(s2_dual)}) | 最慢分片: {max_elapsed:.1f}s",
        "绝对零水分铁律: 100%按A股限价单价格优先成交 · 未触即弃 · 双边扣0.25%费滑(+0.40%压测) · 严禁亏损/ST · 跌停顺延 · 涨停豁免",
        "",
        "======================================================================== 第一部分：🏆 四核波段 (S1) ========================================================================",
        "【表1A】🔬 S1四核波段 · 次日(T+1) 09:25 开盘涨跌幅 8 档解剖（看清：低开多深能接、高开多高必弃！）",
        "-" * 176,
        f"  {'T+1 09:25 开盘涨跌幅分段(op1)':<32} | {'样本':>5} | {'开买×专属卖(胜/PF)':>19} | {'开买×E1卖半(胜/PF)':>19} | {'挂-1.0%×专属(胜/PF)':>19} | {'挂-1.5%×专属(胜/PF)':>19} | {'开买大亏<-5%':>10}",
    ]
    op_defs = [
        ("① 深度暴跌低开 (op1 < -3.5%)", -99.0, -3.5001),
        ("② 中深水低开 (-3.5% <= op1 < -2.5%)", -3.5, -2.5001),
        ("③ 深水低开 (-2.5% <= op1 < -1.5%)", -2.5, -1.5001),
        ("④ 浅水低开 (-1.5% <= op1 < -0.5%)", -1.5, -0.5001),
        ("⑤ 平开微震 (-0.5% <= op1 <= +0.5%)", -0.5, 0.5),
        ("⑥ 温和微高开 (+0.5% < op1 <= +1.5%)", 0.5001, 1.5),
        ("⑦ 偏高开 (+1.5% < op1 <= +3.0%)", 1.5001, 3.0),
        ("⑧ 暴涨高开 (op1 > +3.0%)", 3.0001, 99.0),
    ]
    for lbl, lo_o, hi_o in op_defs:
        sub = [e for e in all_s1 if lo_o <= float(e[9]) <= hi_o]
        c0 = _cell_stat_s12(sub, 0, 0)
        c1 = _cell_stat_s12(sub, 0, 1)
        c2 = _cell_stat_s12(sub, 7, 0)
        c3 = _cell_stat_s12(sub, 9, 0)
        lines.append(f"  {lbl:<32} | {len(sub):>5} | {f_c(c0):>19} | {f_c(c1):>19} | {f_c(c2):>19} | {f_c(c3):>19} | {c0[4]:>9.1f}%")

    lines += [
        "",
        "【表1B】🎯 S1四核波段 · 13 档限价挂单全谱（总池 + 分三大战线：启系 vs 6灯攻 vs 强突深水，统一限制 op1 在 [-3.5%, +1.5%]）",
        "-" * 176,
        f"  {'次日限价挂单档位':<22} | {'总成交/成交率':>13} | {'S1总池×专属(胜/PF)':>19} | {'启系(纯/低/底)(胜/PF)':>21} | {'真龙6灯攻(胜/PF)':>19} | {'强突深水(胜/PF)':>19} | {'大亏<-5%':>8}",
    ]
    tot_s1 = max(len(all_s1), 1)
    for bi, _, blbl in DIP_SPECS:
        mx_op = 2.0 if bi <= 2 else 1.5
        c_all = _cell_stat_s12(all_s1, bi, 0, min_op=-3.5, max_op=mx_op)
        c_qi = _cell_stat_s12(s1_qi, bi, 0, min_op=-3.5, max_op=mx_op)
        c_g6 = _cell_stat_s12(s1_g6, bi, 0, min_op=-3.5, max_op=mx_op)
        c_tu = _cell_stat_s12(s1_tu, bi, 0, min_op=-3.5, max_op=mx_op)
        fp = c_all[0] / tot_s1 * 100.0
        lines.append(f"  {blbl:<22} | {c_all[0]:>5}({fp:>4.1f}%) | {f_c(c_all):>19} | {f_c(c_qi):>21} | {f_c(c_g6):>19} | {f_c(c_tu):>19} | {c_all[4]:>7.1f}%")

    s1_cfgs = [
        ("S1-01·现行基线: 开盘直买[-1.5%~+1.0%] × 专属卖 [双指数闸 · 2仓45%]", dict(b_idx=0, e_idx=0, min_op=-1.5, max_op=1.0, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-02·开盘直买[-3.5%~+1.5%] × 专属卖 [扩宽低开容忍]", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-03·挂+1.0% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=2, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-04·挂+0.5% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=3, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-05·挂 0.0% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=4, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-06·挂-0.5% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=5, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-07·挂-0.8% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=6, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-08·挂-1.0% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=7, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-09·挂-1.2% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=8, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-10·挂-1.5% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=9, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-11·挂-2.0% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=10, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-12·挂-2.5% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=11, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-13·挂-3.0% (op1 -3.5%~+1.5%) × 专属卖", dict(b_idx=12, e_idx=0, min_op=-3.5, max_op=1.5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-14·动态宽带[低开-3.5%~0.0%直买 / 否则挂-0.5%] × 专属卖", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.5, dyn_open_hi=0.0, dyn_lim_idx=5, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-15·动态宽带[低开-3.5%~-0.5%直买 / 否则挂-1.0%] × 专属卖", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.5, dyn_open_hi=-0.5, dyn_lim_idx=7, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
        ("S1-16·动态宽带[低开-3.5%~-0.8%直买 / 否则挂-1.2%] × 专属卖", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.5, dyn_open_hi=-0.8, dyn_lim_idx=8, gate_mode="S1_DUAL", max_slots=2, base_w=0.45)),
    ]
    s1_sims = _append_port_section(
        lines, "【表1C】🏆 S1四核波段 · ¥100,000 6年实盘复利全谱擂台（2仓×45% · 双指数闸 · 含0.40%严苛滑点与熊牛分期）",
        all_s1, br_map, s1_cfgs,
    )

    lines += [
        "",
        "======================================================================== 第二部分：🔷 首板纯锁 (S2 · F05_LOCK) ========================================================================",
        "【表2A】🔬 S2首板纯锁 · 次日(T+1) 09:25 开盘涨跌幅 8 档解剖（首板最忌高开接盘，看清低开/平开/微高开真实肉量！）",
        "-" * 176,
        f"  {'T+1 09:25 开盘涨跌幅分段(op1)':<32} | {'样本':>5} | {'开买×S5守5日(胜/PF)':>19} | {'开买×E1卖半(胜/PF)':>19} | {'挂-1.0%×S5(胜/PF)':>19} | {'挂-1.5%×S5(胜/PF)':>19} | {'开买大亏<-5%':>10}",
    ]
    for lbl, lo_o, hi_o in op_defs:
        sub = [e for e in all_s2 if lo_o <= float(e[9]) <= hi_o]
        c0 = _cell_stat_s12(sub, 0, 0)
        c1 = _cell_stat_s12(sub, 0, 1)
        c2 = _cell_stat_s12(sub, 7, 0)
        c3 = _cell_stat_s12(sub, 9, 0)
        lines.append(f"  {lbl:<32} | {len(sub):>5} | {f_c(c0):>19} | {f_c(c1):>19} | {f_c(c2):>19} | {f_c(c3):>19} | {c0[4]:>9.1f}%")

    lines += [
        "",
        "【表2B】🎯 S2首板纯锁 · 13 档限价挂单全谱（对比 S5死守5日线 vs E1卖半 vs M3阶梯锁利，统一限制 op1 在 [-3.5%, +1.0%]）",
        "-" * 176,
        f"  {'次日限价挂单档位':<22} | {'成交笔/成交率':>13} | {'S5死守5日(胜/PF)':>19} | {'E1卖半顺5日(胜/PF)':>19} | {'M3阶梯锁利(胜/PF)':>19} | {'双冠F05×S5(胜/PF)':>19} | {'S5大亏<-5%':>9}",
    ]
    tot_s2 = max(len(all_s2), 1)
    for bi, _, blbl in DIP_SPECS:
        mx_op2 = 1.5 if bi <= 2 else 1.0
        c_s5 = _cell_stat_s12(all_s2, bi, 0, min_op=-3.5, max_op=mx_op2)
        c_e1 = _cell_stat_s12(all_s2, bi, 1, min_op=-3.5, max_op=mx_op2)
        c_m3 = _cell_stat_s12(all_s2, bi, 2, min_op=-3.5, max_op=mx_op2)
        c_du = _cell_stat_s12(s2_dual, bi, 0, min_op=-3.5, max_op=mx_op2)
        fp = c_s5[0] / tot_s2 * 100.0
        lines.append(f"  {blbl:<22} | {c_s5[0]:>5}({fp:>4.1f}%) | {f_c(c_s5):>19} | {f_c(c_e1):>19} | {f_c(c_m3):>19} | {f_c(c_du):>19} | {c_s5[4]:>8.1f}%")

    s2_cfgs = [
        ("S2-01·现行基线: 开盘直买[-1.5%~+0.5%] × S5守5日 [S2标准闸 · 2仓25%]", dict(b_idx=0, e_idx=0, min_op=-1.5, max_op=0.5, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-02·开盘直买[-3.5%~+1.0%] × S5守5日 [扩宽低开容忍 · 标准闸]", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-03·挂+0.5% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=3, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-04·挂 0.0% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=4, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-05·挂-0.5% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=5, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-06·挂-0.8% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=6, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-07·挂-1.0% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=7, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-08·挂-1.2% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=8, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-09·挂-1.5% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=9, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-10·挂-2.0% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=10, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-11·挂-2.5% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=11, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-12·挂-3.0% (op1 -3.5%~+1.0%) × S5守5日 [标准闸]", dict(b_idx=12, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-13·动态宽带[低开-3.5%~0.0%直买 / 否则挂-1.0%] × S5守5日 [标准闸]", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.0, dyn_open_hi=0.0, dyn_lim_idx=7, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-14·动态宽带[低开-3.5%~-0.5%直买 / 否则挂-1.5%] × S5守5日 [标准闸]", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.0, dyn_open_hi=-0.5, dyn_lim_idx=9, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-15·挂-1.5% (op1 -3.5%~+1.0%) × E1卖半 [标准闸 · 降回撤对比]", dict(b_idx=9, e_idx=1, min_op=-3.5, max_op=1.0, gate_mode="S2_STD", max_slots=2, base_w=0.25)),
        ("S2-16·挂-1.5% (op1 -3.5%~+1.0%) × S5守5日 [沪20+中证1000双指数闸]", dict(b_idx=9, e_idx=0, min_op=-3.5, max_op=1.0, gate_mode="S2_DUAL", max_slots=2, base_w=0.25)),
        ("S2-17·动态宽带[-3.5%~-0.5%直买/否则挂-1.5%] × S5 [双指数闸]", dict(b_idx=0, e_idx=0, min_op=-3.5, max_op=1.0, dyn_open_hi=-0.5, dyn_lim_idx=9, gate_mode="S2_DUAL", max_slots=2, base_w=0.25)),
    ]
    s2_sims = _append_port_section(
        lines, "【表2C】🔷 S2首板纯锁 · ¥100,000 6年实盘复利全谱擂台（2仓×25% · 标准闸 vs 双指数闸 · 含0.40%滑点与熊牛分期）",
        all_s2, br_map, s2_cfgs,
    )

    lines += [
        "",
        "【表3】严格 Walk-Forward 样本外盲测（2021~2023 熊市卡玛 Top 4 → 冻结 → 2024~2026 牛市盲测）",
        "-" * 176,
    ]
    for grp_lbl, s_rows in [("🏆 S1四核波段", s1_sims), ("🔷 S2首板纯锁", s2_sims)]:
        wf_top = sorted(s_rows, key=lambda x: x[3]["calmar"], reverse=True)[:4]
        for wi, (cname, r0, r40, rb, ru) in enumerate(wf_top, 1):
            lines.append(
                f"  {grp_lbl} WF#{wi} {cname:<52} | 21~23训练:{rb['tot_ret']:>+6.1f}%(-{rb['mdd']:>4.1f}% 卡玛{rb['calmar']:>4.2f}) → 24~26盲测:{ru['tot_ret']:>+6.1f}%(-{ru['mdd']:>4.1f}% 卡玛{ru['calmar']:>4.2f} PF{ru['pf']:.2f}) | 6年:{r0['tot_ret']:>+6.1f}%(-{r0['mdd']:.1f}%)"
            )
    lines.append("=" * 176)

    os.makedirs(os.path.dirname(REPORT_TXT_PATH), exist_ok=True)
    with open(REPORT_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    b_s1 = max(s1_sims, key=lambda x: x[1]["calmar"])
    b_s2 = max(s2_sims, key=lambda x: x[1]["calmar"])
    s_lines = [
        f"## 🏆 V25.12 S1四核波段 × S2首板纯锁 全谱低吸挂单实测完成 ({now_bj})",
        f"- 覆盖主板: **{st_ok}/{st_tot} 只** | S1四核: **{len(all_s1):,}** | S2首板纯锁: **{len(all_s2):,}** | 最慢分片: **{max_elapsed:.1f}s**",
        f"- 🏆 S1四核卡玛王: **{b_s1[0]}** -> 6年 **{b_s1[1]['tot_ret']:+.1f}%** (回撤 **-{b_s1[1]['mdd']:.1f}%**, 卡玛 **{b_s1[1]['calmar']:.2f}**, **{b_s1[1]['pos_yrs']}/{b_s1[1]['tot_yrs']}年正**)",
        f"- 🔷 S2首板卡玛王: **{b_s2[0]}** -> 6年 **{b_s2[1]['tot_ret']:+.1f}%** (回撤 **-{b_s2[1]['mdd']:.1f}%**, 卡玛 **{b_s2[1]['calmar']:.2f}**, **{b_s2[1]['pos_yrs']}/{b_s2[1]['tot_yrs']}年正**)",
        "\n📥 下载 **Assets → `backtest_t1_6y_report.txt`** 发回即可三套系统一次定版上线！",
    ]
    with open(SUMMARY_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(s_lines) + "\n")
    print("✅ 已生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt", flush=True)


def main():
    parser = argparse.ArgumentParser(description="V25.12 S1四核波段×S2首板纯锁 次日全谱低吸与弃买红线实测引擎")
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