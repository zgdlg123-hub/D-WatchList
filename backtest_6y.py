#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''
V42.6-Stage5 · 36人委员会【终极铁证打假与五方同台独立盲测引擎】
- 100% 兼容现有 .github/workflows/backtest_wide.yml（20路并发分片 + 纯标准库 --merge 合并 + Releases 发布）
- 彻底堵死并正面量化 5 大回测虚高水分：
  1) 一字跌停/尾盘跌停锁死禁卖，强制锁仓至开板日真实价格割肉；
  2) 锁槽账户严格执行 xd < d 隔日腾槽，杜绝同日 14:55 卖钱穿越回 09:25 买票；
  3) 主榜并列展示 09:25 理想开盘价 vs 09:30 连续竞价 +0.30% 逆向抢筹滑点；
  4) SW3/SW5 同日冲高 >=+3.5% 卖半后若回落跌破 +0.3% 保本线，当日尾盘按真实收盘价结算并计双次摩擦；
  5) 还原现存 ST 股在 2021-2026 未戴帽期间的真实历史样本（仅屏蔽历史+-5%戴帽期及今日实盘选股），消除幸存者偏差。
- 内置海外节点腾讯 3 段重叠拼接（2020-2026 全周期 510万+ 根日K）+ 不复权真实成交额校准 + 除权日防假跌停保护 + CRC32 分片零重票。
'''

import argparse
import datetime
import glob
import json
import math
import os
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

NL = chr(10)
VERSION_TAG = 'V42.6_STAGE5_STRICT_FORENSIC_4CAMP_AUDIT_6Y'
DAYS_FETCH = int(os.environ.get('BT_DAYS', '1800'))
DEFAULT_WORKERS = int(os.environ.get('BT_WORKERS', '24'))
DEFAULT_SHARDS_DIR = 'bt_wide_shards'
DEFAULT_REPORT_OUT = 'backtest_t1_6y_report.txt'
DOCS_REPORT_OUT = 'docs/backtest_t1_6y_report.txt'
FIXED_STAGE5_REPORT = 'docs/BT_V42_6_STAGE5_FORENSIC_AUDIT_6Y.txt'

FEE_1X = 0.26
FEE_STOP = 0.33
FEE_SPLIT_EXTRA = 0.08
FEE_2X = 0.50
FEE_2X_STOP = 0.65
YEARS_TRACK = ['2021', '2022', '2023', '2024', '2025', '2026']

QQ_6Y_WINDOWS_DESC = (
    ('2024-06-01', '2026-12-31'),
    ('2021-12-01', '2024-06-25'),
    ('2019-07-01', '2021-12-25'),
)


def bj_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def bj_now_str():
    return bj_now().strftime('%Y-%m-%d %H:%M:%S')


def wilson_lo(wins, n, z=1.96):
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def fetch_qq_window(symbol, start_d, end_d, qfq, v98, pd, np):
    fq = 'qfq' if qfq else ''
    urls = (
        f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}',
        f'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}',
    )
    sess = v98.get_session()
    for url in urls:
        try:
            resp = sess.get(url, timeout=3.8)
            if resp.status_code != 200:
                continue
            r = resp.json()
            if not isinstance(r, dict):
                continue
            data_obj = r.get('data')
            if not isinstance(data_obj, dict):
                return pd.DataFrame()
            node = data_obj.get(symbol)
            if not isinstance(node, dict):
                return pd.DataFrame()
            rows = (node.get('qfqday') or node.get('day') or []) if qfq else (node.get('day') or node.get('qfqday') or [])
            if not rows:
                return pd.DataFrame()
            data = []
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) < 6:
                    continue
                o, c, h, l, v = map(v98.to_float, row[1:6])
                if c <= 0:
                    continue
                est_amt = ((o + h + l + c) * 0.25) * v * 100.0
                data.append((str(row[0]), o, h, l, c, v, est_amt, np.nan))
            return pd.DataFrame(data, columns=['date', 'open', 'high', 'low', 'close', 'vol', 'amount', 'turn_hist']) if data else pd.DataFrame()
        except Exception:
            continue
    return pd.DataFrame()


def stitch_kline_segments(segs_desc, qfq, np, pd):
    valid_segs = [df for df in segs_desc if df is not None and not df.empty]
    if not valid_segs:
        return pd.DataFrame()
    acc = valid_segs[0].copy()
    for older in valid_segs[1:]:
        old_df = older.copy()
        if qfq:
            acc_map = dict(zip(acc['date'], acc['close']))
            ratios = []
            for r in old_df.itertuples(index=False):
                c_new = acc_map.get(r.date)
                if c_new is not None and c_new > 0 and r.close > 0:
                    ratios.append(float(c_new) / float(r.close))
            if ratios:
                scale = float(np.median(ratios))
                if abs(scale - 1.0) > 1e-4 and 0.05 < scale < 20.0:
                    for col in ('open', 'high', 'low', 'close'):
                        old_df[col] = old_df[col] * scale
        acc = pd.concat([old_df, acc], ignore_index=True)
        acc = acc.drop_duplicates(subset=['date'], keep='last').sort_values('date').reset_index(drop=True)
    return acc


def fetch_full_6y_kline(symbol, days, qfq, v98, pd, np, min_date_hint=None):
    if not v98.is_em_disabled():
        df_em = v98.fetch_em_kline(v98.symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
        if df_em is not None and not df_em.empty and len(df_em) >= 700:
            return df_em
        if df_em is not None and not df_em.empty and str(df_em['date'].iloc[0]) > '2024-08-01':
            return df_em
    segs = []
    for w_idx, (st_d, ed_d) in enumerate(QQ_6Y_WINDOWS_DESC):
        if min_date_hint and ed_d < min_date_hint:
            break
        seg = fetch_qq_window(symbol, st_d, ed_d, qfq, v98, pd, np)
        if seg.empty:
            if w_idx == 0:
                return v98.fetch_qq_kline(symbol, days=days, qfq=qfq)
            break
        segs.append(seg)
        first_dt = str(seg['date'].iloc[0])
        if w_idx == 0 and first_dt > '2024-10-01':
            break
        if w_idx == 1 and first_dt > '2022-04-01':
            break
    return stitch_kline_segments(segs, qfq=qfq, np=np, pd=pd)


def build_full_6y_peer_maps(v98, pd, np):
    peer_syms = ('sh000300', 'sh000905', 'sh000852')
    peer_maps = {}
    for sym in peer_syms:
        df_p = fetch_full_6y_kline(sym, DAYS_FETCH, qfq=False, v98=v98, pd=pd, np=np)
        mp = {}
        if df_p is not None and not df_p.empty:
            mp = {str(r.date): float(r.close) for r in df_p.itertuples(index=False) if float(r.close) > 0}
        peer_maps[sym] = mp

    def _pick_peer(fmv):
        try:
            mv = float(fmv or 50.0)
        except Exception:
            mv = 50.0
        sym = 'sh000300' if mv >= 300.0 else ('sh000905' if mv >= 100.0 else 'sh000852')
        if peer_maps.get(sym):
            return peer_maps[sym]
        for fb in peer_syms:
            if peer_maps.get(fb):
                return peer_maps[fb]
        return {}

    return _pick_peer


def extend_index_map_6y(idx_map, v98, pd, np):
    try:
        df_sh = fetch_full_6y_kline('sh000001', DAYS_FETCH, qfq=False, v98=v98, pd=pd, np=np)
        if df_sh is None or df_sh.empty or not isinstance(idx_map, dict):
            return idx_map
        if not idx_map:
            return {str(r.date): float(r.close) for r in df_sh.itertuples(index=False) if float(r.close) > 0}
        sample_v = next(iter(idx_map.values()))
        if isinstance(sample_v, (int, float)):
            for r in df_sh.itertuples(index=False):
                ds = str(r.date)
                if ds not in idx_map and float(r.close) > 0:
                    idx_map[ds] = float(r.close)
        elif isinstance(sample_v, dict):
            rows = list(df_sh.itertuples(index=False))
            for i_r, r in enumerate(rows):
                ds = str(r.date)
                if ds in idx_map or float(r.close) <= 0:
                    continue
                pc = float(rows[i_r - 1].close) if i_r > 0 and float(rows[i_r - 1].close) > 0 else float(r.close)
                pct_v = (float(r.close) / pc - 1.0) * 100.0
                op_v = (float(r.open) / pc - 1.0) * 100.0
                item = {}
                for k_s in sample_v.keys():
                    if k_s in ('close', 'c'):
                        item[k_s] = float(r.close)
                    elif k_s in ('open', 'o'):
                        item[k_s] = float(r.open)
                    elif k_s in ('high', 'h'):
                        item[k_s] = float(r.high)
                    elif k_s in ('low', 'l'):
                        item[k_s] = float(r.low)
                    elif k_s in ('pct', 'chg_pct', 'change_pct'):
                        item[k_s] = pct_v
                    elif k_s in ('open_pct',):
                        item[k_s] = op_v
                    else:
                        item[k_s] = sample_v[k_s]
                idx_map[ds] = item
    except Exception:
        pass
    return idx_map


def fast_strict_causal_chips_6y(O, H, L, C, V, cap, turn_hist, np):
    n = len(C)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 30.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    bot_support = np.full(n, 30.0, dtype=np.float64)
    if n < 60:
        return winners, scr, peak_up, bot_support

    p0 = max(float(C[0]), 0.5)
    g_lo = max(0.05, p0 / 40.0)
    g_hi = p0 * 80.0
    nb = 1000
    grid = np.geomspace(g_lo, g_hi, nb)
    log_lo = math.log(g_lo)
    inv_step = (nb - 1) / (math.log(g_hi) - log_lo)
    chips = np.zeros(nb, dtype=np.float64)

    fallback_t = V / max(float(cap or 1.0), 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)

    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        ci, hi_i, li = float(C[i]), float(H[i]), float(L[i])
        if ci <= 0 or li <= 0 or hi_i <= 0:
            continue
        i0 = max(0, min(nb - 1, int((math.log(max(li, g_lo)) - log_lo) * inv_step)))
        i1 = max(i0, min(nb - 1, int(math.ceil((math.log(min(hi_i, g_hi)) - log_lo) * inv_step))))
        if i1 <= i0 or hi_i <= li + 1e-6:
            ic = max(0, min(nb - 1, int(round((math.log(min(max(ci, g_lo), g_hi)) - log_lo) * inv_step))))
            chips[ic] += t
        else:
            mid = (float(O[i]) + hi_i + li + ci) * 0.25
            g_sl = grid[i0:i1 + 1]
            w = np.where(g_sl <= mid, (g_sl - li) / max(mid - li, 1e-6), (hi_i - g_sl) / max(hi_i - mid, 1e-6))
            w = np.maximum(w, 0.1)
            chips[i0:i1 + 1] += t * (w / float(w.sum()))

        if i >= 59:
            tot = float(chips.sum())
            if tot <= 1e-12:
                continue
            inv_tot = 1.0 / tot
            cs = np.cumsum(chips)
            ic = max(0, min(nb - 1, int((math.log(min(max(ci, g_lo), g_hi)) - log_lo) * inv_step)))
            winners[i] = cs[ic] * inv_tot * 100.0
            c15 = grid[min(int(np.searchsorted(cs, 0.15 * tot)), nb - 1)]
            c85 = grid[min(int(np.searchsorted(cs, 0.85 * tot)), nb - 1)]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
            i_up = max(0, min(nb - 1, int((math.log(min(max(ci * 1.015, g_lo), g_hi)) - log_lo) * inv_step) + 1))
            if i_up < nb:
                up_s = tot - (cs[i_up - 1] if i_up > 0 else 0.0)
                if up_s * inv_tot >= 0.10:
                    up_density = chips[i_up:] / grid[i_up:]
                    peak_up[i] = grid[i_up + int(np.argmax(up_density))]
            i_blo = max(0, min(nb - 1, int((math.log(min(max(ci * 0.85, g_lo), g_hi)) - log_lo) * inv_step)))
            b_hi_s = cs[i_up - 1] if i_up > 0 else 0.0
            b_lo_s = cs[i_blo - 1] if i_blo > 0 else 0.0
            bot_support[i] = max(0.0, b_hi_s - b_lo_s) * inv_tot * 100.0

    return winners, scr, peak_up, bot_support


def exact_ov60_all_bars(H, L, C, V, np, st_k=15):
    n = len(C)
    ov05 = np.full(n, 15.0, dtype=np.float64)
    ov60 = np.full(n, 15.0, dtype=np.float64)
    sup60 = np.full(n, 35.0, dtype=np.float64)
    if n <= st_k:
        return ov05, ov60, sup60
    ks = np.arange(st_k, n, dtype=int)
    s0s = np.maximum(0, ks - 59)
    spans = np.maximum(ks - s0s + 1, 1)
    offs = np.arange(60, dtype=int)[None, :]
    j_mat = s0s[:, None] + offs
    valid_j = (j_mat <= ks[:, None])
    j_safe = np.minimum(j_mat, n - 1)
    vj_m = np.where(valid_j & (V[j_safe] > 0.0), V[j_safe], 0.0)
    wv_m = vj_m * (0.5 + 0.5 * ((j_mat - s0s[:, None] + 1) / spans[:, None]))
    hj_m, lj_m = H[j_safe], L[j_safe]
    flat_m = (hj_m <= lj_m + 1e-6)
    rng_m = np.where(flat_m, 1.0, hj_m - lj_m)
    ck = C[ks][:, None]

    def _band_vol(lo_b, hi_b):
        flat_hit = (hj_m >= lo_b) & (hj_m <= hi_b)
        ov_len = np.maximum(0.0, np.minimum(hj_m, hi_b) - np.maximum(lj_m, lo_b)) / rng_m
        frac = np.where(flat_m, flat_hit.astype(np.float64), ov_len)
        return (wv_m * frac).sum(axis=1)

    tot_vs = wv_m.sum(axis=1)
    ok_k = (C[ks] > 0.0) & (tot_vs > 0.0)
    if np.any(ok_k):
        v05 = _band_vol(ck * 1.005, ck * 1.05)
        vov = _band_vol(ck * 1.02, ck * 1.12)
        vsp = _band_vol(ck * 0.90, ck * 1.01)
        k_ok, t_ok = ks[ok_k], tot_vs[ok_k]
        ov05[k_ok] = np.round(v05[ok_k] / t_ok * 100.0, 1)
        ov60[k_ok] = np.round(vov[ok_k] / t_ok * 100.0, 1)
        sup60[k_ok] = np.round(vsp[ok_k] / t_ok * 100.0, 1)
    return ov05, ov60, sup60


def sim_exits_stage5(O, H, L, C, ma5, zt, dt_ow, dt_close, dates, t1_idx, buy_px):
    n = len(C)

    def _e4_loose(bpx, tp=5.0, auc_tp=2.5, c_stop=-3.0, h_stop=-6.5, max_d=2):
        d = 1
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                raw = (float(C[idx]) / bpx - 1.0) * 100.0
                return round(raw - FEE_1X, 3), dates[idx]
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            if o_r <= h_stop:
                return round(o_r - FEE_STOP, 3), dates[idx]
            if o_r >= auc_tp:
                return round(o_r - FEE_1X, 3), dates[idx]
            if l_r <= h_stop:
                return round(h_stop - FEE_STOP, 3), dates[idx]
            if h_r >= tp:
                return round(max(o_r, tp) - FEE_1X, 3), dates[idx]
            if c_r <= c_stop:
                return round(c_r - FEE_STOP, 3), dates[idx]
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                return round(c_r - FEE_1X, 3), dates[idx]
            d += 1

    def _e4_strict(bpx, tp=5.0, auc_tp=2.5, c_stop=-3.0, h_stop=-6.5, max_d=2):
        d = 1
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                raw = (float(C[idx]) / bpx - 1.0) * 100.0
                return round(raw - FEE_1X, 3), round(raw - FEE_2X, 3), dates[idx], 'END'
            if bool(dt_ow[idx]) and idx < n - 1:
                d += 1
                continue
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            if o_r <= h_stop:
                return round(o_r - FEE_STOP, 3), round(o_r - FEE_2X_STOP, 3), dates[idx], '竞核砍'
            if o_r >= auc_tp:
                return round(o_r - FEE_1X, 3), round(o_r - FEE_2X, 3), dates[idx], '竞高盈'
            if l_r <= h_stop:
                fill_stop = max(l_r, h_stop - 0.4) if l_r < h_stop else h_stop
                return round(fill_stop - FEE_STOP, 3), round(fill_stop - FEE_2X_STOP, 3), dates[idx], '盘中核'
            if h_r >= tp:
                px_r = max(o_r, tp)
                return round(px_r - FEE_1X, 3), round(px_r - FEE_2X, 3), dates[idx], '盘中盈'
            if c_r <= c_stop:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - FEE_STOP, 3), round(c_r - FEE_2X_STOP, 3), dates[idx], '尾盘砍'
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - FEE_1X, 3), round(c_r - FEE_2X, 3), dates[idx], '到期平'
            d += 1

    def _sw_loose(bpx, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / bpx - 1.0) * 100.0
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                return round(raw - FEE_1X, 3), dates[idx]
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            eff_h = 0.3 if half_done else h_stop
            if o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
                return round(raw - FEE_STOP, 3), dates[idx]
            if (not half_done) and o_r >= 7.0:
                return round(o_r - FEE_1X, 3), dates[idx]
            if l_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * eff_h) if half_done else eff_h
                return round(raw - FEE_STOP, 3), dates[idx]
            if (not half_done) and h_r >= split_p:
                half_done = True
                half_ret = max(o_r, split_p)
            if h_r >= tp_p:
                px_r = max(o_r, tp_p)
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - FEE_1X, 3), dates[idx]
            if (not half_done) and c_r <= c_stop:
                return round(c_r - FEE_STOP, 3), dates[idx]
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_1X, 3), dates[idx]
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                return round(raw - FEE_1X, 3), dates[idx]
            d += 1

    def _sw_strict(bpx, split_p=3.5, tp_p=10.0, c_stop=-3.0, h_stop=-6.5, max_d=3):
        d = 1
        half_done = False
        half_ret = 0.0
        while True:
            idx = t1_idx + d
            if idx >= n:
                idx = n - 1
                c_r = (float(C[idx]) / bpx - 1.0) * 100.0
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_1X - ex_fee, 3), round(raw - FEE_2X - ex_fee, 3), dates[idx], 'END'
            if bool(dt_ow[idx]) and idx < n - 1:
                d += 1
                continue
            o_r = (float(O[idx]) / bpx - 1.0) * 100.0
            h_r = (float(H[idx]) / bpx - 1.0) * 100.0
            l_r = (float(L[idx]) / bpx - 1.0) * 100.0
            c_r = (float(C[idx]) / bpx - 1.0) * 100.0
            eff_h = 0.3 if half_done else h_stop
            if o_r <= eff_h:
                raw = (0.5 * half_ret + 0.5 * o_r) if half_done else o_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_STOP - ex_fee, 3), round(raw - FEE_2X_STOP - ex_fee, 3), dates[idx], ('保本跳砍' if half_done else '竞核砍')
            if (not half_done) and o_r >= 7.0:
                return round(o_r - FEE_1X, 3), round(o_r - FEE_2X, 3), dates[idx], '竞暴盈'
            if l_r <= eff_h:
                fill_h = max(l_r, eff_h - 0.3) if (not half_done) else eff_h
                raw = (0.5 * half_ret + 0.5 * fill_h) if half_done else fill_h
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_STOP - ex_fee, 3), round(raw - FEE_2X_STOP - ex_fee, 3), dates[idx], ('保本盈' if half_done else '盘中核')
            just_split = False
            if (not half_done) and h_r >= split_p:
                half_done = True
                just_split = True
                half_ret = max(o_r, split_p)
            if h_r >= tp_p:
                px_r = max(o_r, tp_p)
                raw = (0.5 * half_ret + 0.5 * px_r) if half_done else px_r
                return round(raw - FEE_1X - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X - FEE_SPLIT_EXTRA, 3), dates[idx], '骑龙满盈'
            if just_split and c_r <= 0.3:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_STOP - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X_STOP - FEE_SPLIT_EXTRA, 3), dates[idx], '同日炸回平'
            if (not half_done) and c_r <= c_stop:
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                return round(c_r - FEE_STOP, 3), round(c_r - FEE_2X_STOP, 3), dates[idx], '尾盘砍'
            m5_v = float(ma5[idx])
            if half_done and (not math.isnan(m5_v)) and float(C[idx]) < m5_v and (not bool(zt[idx])):
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = 0.5 * half_ret + 0.5 * c_r
                return round(raw - FEE_1X - FEE_SPLIT_EXTRA, 3), round(raw - FEE_2X - FEE_SPLIT_EXTRA, 3), dates[idx], '破MA5平'
            if d >= max_d:
                if bool(zt[idx]) and d < max_d + 5:
                    d += 1
                    continue
                if bool(dt_close[idx]) and idx < n - 1:
                    d += 1
                    continue
                raw = (0.5 * half_ret + 0.5 * c_r) if half_done else c_r
                ex_fee = FEE_SPLIT_EXTRA if half_done else 0.0
                return round(raw - FEE_1X - ex_fee, 3), round(raw - FEE_2X - ex_fee, 3), dates[idx], '到期平'
            d += 1

    e4_2d_old, e4_2d_old_xd = _e4_loose(buy_px, tp=5.0, auc_tp=2.5, max_d=2)
    sw3_old, sw3_old_xd = _sw_loose(buy_px, split_p=3.5, tp_p=10.0, max_d=3)

    e4_2d_s1, e4_2d_s2, e4_2d_xd, e4_2d_tag = _e4_strict(buy_px, tp=5.0, auc_tp=2.5, max_d=2)
    e4_3d_s1, e4_3d_s2, e4_3d_xd, e4_3d_tag = _e4_strict(buy_px, tp=6.0, auc_tp=3.0, max_d=3)
    sw3_s1, sw3_s2, sw3_xd, sw3_tag = _sw_strict(buy_px, split_p=3.5, tp_p=10.0, max_d=3)
    sw5_s1, sw5_s2, sw5_xd, _ = _sw_strict(buy_px, split_p=3.5, tp_p=12.0, max_d=5)

    adv_bpx = buy_px * 1.003 if (float(C[t1_idx]) >= buy_px or float(H[t1_idx]) >= buy_px * 1.006) else buy_px
    e4_2d_adv1, e4_2d_adv2, e4_2d_adv_xd, e4_2d_adv_tag = _e4_strict(adv_bpx, tp=5.0, auc_tp=2.5, max_d=2)
    e4_3d_adv1, e4_3d_adv2, e4_3d_adv_xd, e4_3d_adv_tag = _e4_strict(adv_bpx, tp=6.0, auc_tp=3.0, max_d=3)
    sw3_adv1, sw3_adv2, sw3_adv_xd, sw3_adv_tag = _sw_strict(adv_bpx, split_p=3.5, tp_p=10.0, max_d=3)

    return [
        e4_2d_old, e4_2d_old_xd,
        sw3_old, sw3_old_xd,
        e4_2d_s1, e4_2d_s2, e4_2d_xd, e4_2d_tag,
        e4_3d_s1, e4_3d_s2, e4_3d_xd, e4_3d_tag,
        sw3_s1, sw3_s2, sw3_xd, sw3_tag,
        sw5_s1, sw5_s2, sw5_xd,
        e4_2d_adv1, e4_2d_adv2, e4_2d_adv_xd, e4_2d_adv_tag,
        e4_3d_adv1, e4_3d_adv2, e4_3d_adv_xd, e4_3d_adv_tag,
        sw3_adv1, sw3_adv2, sw3_adv_xd, sw3_adv_tag,
    ]


def scan_stock_stage5(q, df_qfq, df_raw, idx_map, peer_map, np, pd, v98, mkt_tape):
    n = len(df_qfq)
    if n < 120:
        return None

    code_s = str(q.get('code', '')).strip()
    nm_s = str(q.get('name', '')).strip()
    nm_up = nm_s.upper()
    is_curr_st = 1 if (('ST' in nm_up) or nm_up.startswith('S') or ('退' in nm_up)) else 0
    mv_now = float(q.get('float_mv') or 50.0)
    cap_now = max(float(q.get('capital') or 1.0), 1.0)
    is_loss_now = 1 if bool(q.get('is_loss', False)) else 0

    raw_map = {}
    raw_amt_map = {}
    if df_raw is not None and (not df_raw.empty):
        r_dates = df_raw['date'].tolist()
        r_O = df_raw['open'].to_numpy(dtype=np.float64)
        r_H = df_raw['high'].to_numpy(dtype=np.float64)
        r_L = df_raw['low'].to_numpy(dtype=np.float64)
        r_C = df_raw['close'].to_numpy(dtype=np.float64)
        r_V = df_raw['vol'].to_numpy(dtype=np.float64)
        for k_r in range(len(r_dates)):
            pc_r = r_C[k_r - 1] if k_r > 0 else 0.0
            raw_map[str(r_dates[k_r])] = (r_O[k_r], r_H[k_r], r_L[k_r], r_C[k_r], pc_r)
            if r_C[k_r] > 0 and r_V[k_r] > 0:
                raw_amt_map[str(r_dates[k_r])] = ((r_O[k_r] + r_H[k_r] + r_L[k_r] + r_C[k_r]) * 0.25) * r_V[k_r] * 100.0

    df_work = df_qfq
    if raw_amt_map and ('turn_hist' in df_qfq.columns) and bool(df_qfq['turn_hist'].isna().all()):
        df_work = df_qfq.copy()
        q_dates = df_work['date'].tolist()
        q_amts = df_work['amount'].to_numpy(dtype=np.float64).copy()
        for idx_a, d_a in enumerate(q_dates):
            ra = raw_amt_map.get(str(d_a))
            if ra is not None and ra > 0:
                q_amts[idx_a] = ra
        df_work['amount'] = q_amts

    orig_chip_fn = v98.calc_chip_metrics
    try:
        v98.calc_chip_metrics = lambda O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160: fast_strict_causal_chips_6y(
            O, H, L, C, V, cap, turn_hist, np
        )
        s = v98.compute_v10_series(
            df=df_work, idx_map=idx_map, peer_close_map=peer_map, peer_name='对标宽基',
            capital=cap_now, is_valid_mb=True, is_live_intraday=False, from_open=240,
            has_real_amount=True, chip_lookback=300,
        )
    finally:
        v98.calc_chip_metrics = orig_chip_fn

    O, H, L, C, V, A = s['O'], s['H'], s['L'], s['C'], s['V'], s['A']
    dates = [str(x) for x in s['dates']]
    yrs_seen = sorted({d[:4] for d in dates if len(d) >= 4})
    ov05_full, ov60_full, sup60_full = exact_ov60_all_bars(H, L, C, V, np, st_k=15)

    zt_true = s['zt'].copy()
    dt_true = np.zeros(n, dtype=bool)
    tf_true = s['touch_fail'].copy()
    not_ow_true = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    px25_true = C >= 2.5
    real_gap_pct = np.zeros(n, dtype=np.float64)
    real_hold_prev_h = np.zeros(n, dtype=bool)
    st_cap5_hit = np.zeros(n, dtype=bool)
    last_c_q = float(C[-1]) if float(C[-1]) > 0 else 10.0
    hist_mv_yi = np.round(mv_now * (C / last_c_q), 1)
    raw_open_arr = O.copy()

    for k in range(1, n):
        rm = raw_map.get(dates[k])
        q_ret = float(C[k]) / max(float(C[k - 1]), 0.001)
        if rm is not None and rm[3] > 0:
            raw_open_arr[k] = rm[0]
            px25_true[k] = (rm[3] >= 2.5)
            if cap_now > 10.0:
                hist_mv_yi[k] = round(cap_now * 100.0 * rm[3] / 1e8, 1)
        if rm is not None and rm[4] > 0:
            ro, rh, rl, rc, rpc = rm
            r_ret = rc / rpc
            is_split = abs(q_ret - r_ret) > 0.025
            if not is_split:
                not_ow_true[k] = ((rh - rl) >= 0.01 - 1e-6)
                zt10 = math.floor(rpc * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
                dt10 = math.floor(rpc * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
                zt5 = math.floor(rpc * 1.05 * 100.0 + 0.5 + 1e-8) / 100.0
                dt5 = math.floor(rpc * 0.95 * 100.0 + 0.5 + 1e-8) / 100.0
                zt_true[k] = (rc >= zt10 - 1e-4) and (abs(rc - rh) < 1.5e-3)
                dt_true[k] = (rc <= dt10 + 1e-4) and (abs(rc - rl) < 1.5e-3)
                tf_true[k] = (rh >= zt10 - 1e-4) and (rc < zt10 - 1e-4)
                if ((abs(rc - zt5) < 1.5e-3 and abs(rh - zt5) < 1.5e-3) or (abs(rc - dt5) < 1.5e-3 and abs(rl - dt5) < 1.5e-3)):
                    st_cap5_hit[k] = True
                rm_prev = raw_map.get(dates[k - 1])
                if rm_prev is not None and rm_prev[1] > 0:
                    rph = rm_prev[1]
                    real_gap_pct[k] = (ro / rph - 1.0) * 100.0
                    real_hold_prev_h[k] = (rl >= rph - 1e-4)
                else:
                    ph = float(H[k - 1])
                    if ph > 0:
                        real_gap_pct[k] = (float(O[k]) / ph - 1.0) * 100.0
                        real_hold_prev_h[k] = (float(L[k]) >= ph * 0.9995)
                continue
        ph = float(H[k - 1])
        if ph > 0:
            real_gap_pct[k] = (float(O[k]) / ph - 1.0) * 100.0
            real_hold_prev_h[k] = (float(L[k]) >= ph * 0.9995)
        zt_true[k] = (float(s['pct'][k]) >= 9.82) and (abs(float(C[k]) - float(H[k])) <= max(0.01, float(C[k]) * 0.0015))
        dt_true[k] = (float(s['pct'][k]) <= -9.82) and (abs(float(C[k]) - float(L[k])) <= max(0.01, float(C[k]) * 0.0015))

    hist_st_period = v98.count_cond(st_cap5_hit, 25) >= 2
    if is_curr_st and n >= 20:
        hist_st_period[-5:] = True

    zt_true = zt_true & (~hist_st_period)
    dt_true = dt_true & (~hist_st_period)
    tf_true = tf_true & (~hist_st_period)
    dt_ow = dt_true & (~not_ow_true)
    ma5, ma10, ma20 = s['ma5'], s['ma10'], s['ma20']
    pct_arr = s['pct']
    open_pct_arr = s['open_pct']

    for k in range(60, n):
        dk = dates[k]
        if dk < '2020-12-15' or bool(hist_st_period[k]):
            continue
        row = mkt_tape.get(dk)
        if row is None:
            row = [0, 0, 0, 0, 0, 0, 0, 0.0, 0.0]
            mkt_tape[dk] = row
        row[0] += 1
        if float(pct_arr[k]) > 0.05:
            row[1] += 1
        if (not math.isnan(float(ma20[k]))) and float(C[k]) >= float(ma20[k]):
            row[2] += 1
        if bool(zt_true[k]):
            row[3] += 1
        if bool(dt_true[k]):
            row[4] += 1
        if bool(tf_true[k]):
            row[5] += 1
        if k >= 1 and bool(zt_true[k - 1]):
            row[6] += 1
            row[7] += float(open_pct_arr[k])
            row[8] += float(pct_arr[k])

    z_bool = np.zeros(n, dtype=bool)
    z_int = np.zeros(n, dtype=int)
    avg_a20 = v98.ma(A, 20)
    bad_g = (
        s['brk'] | s['nuke'] | s.get('mine_all', z_bool) | s.get('bad_bomb', z_bool)
        | s.get('ho_brk', z_bool) | s.get('fake_bo', z_bool)
        | s.get('r_lei', z_bool) | s.get('r_zha', z_bool) | s.get('r_po', z_bool)
    )
    prev_zt = v98.ref(zt_true, 1)
    ret5d = np.where(np.arange(n) >= 5, (C / np.maximum(v98.ref(C, 5), 0.001) - 1.0) * 100.0, 0.0)
    abv_short = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    tu_res_cnt = s.get('m_tu', z_bool).astype(int) + s.get('zj_tu', z_bool).astype(int) + s.get('rs_tu', z_bool).astype(int)
    clash_g = (s.get('qi_res_cnt', z_int) > 0) & (tu_res_cnt > 0)

    zt_prev90 = v98.ref(v98.count_cond(zt_true, 90), 1)
    ma20_up = (~np.isnan(ma20)) & (ma20 >= np.nan_to_num(v98.ref(ma20, 5), nan=0.0) * 0.998)
    recent_trap_bar = ((pct_arr <= -4.0) & (s['vr5'] >= 1.6)) | ((C < O) & (s['upper_shd'] >= 0.48) & (s['vr5'] >= 1.8))
    trap10_prev = v98.ref(v98.count_cond(recent_trap_bar, 10), 1) >= 1
    main_di = s.get('o1_di', z_bool) | (s.get('o2_di', z_bool) & s.get('o4_di', z_bool)) | (s.get('di_res_cnt', z_int) >= 2)
    di5_flag = v98.count_cond(main_di, 6) >= 1
    gong_flag = s.get('o1_gong', z_bool) | s.get('o2_gong', z_bool) | s.get('o4_gong', z_bool)
    h60_prev = v98.ref(s['h60'], 1)

    hh25_prev = pd.Series(H, dtype=float).shift(1).rolling(25, min_periods=20).max().to_numpy()
    ll25_prev = pd.Series(L, dtype=float).shift(1).rolling(25, min_periods=20).min().to_numpy()
    c8_amp25 = np.where((~np.isnan(ll25_prev)) & (ll25_prev > 0), (hh25_prev / np.maximum(np.nan_to_num(ll25_prev, nan=1.0), 0.001) - 1.0) * 100.0, 999.0)
    c8_silent_flag = (c8_amp25 <= 22.0) & (s['vr5'] >= 1.8)

    c3_pure_mask = (
        (np.nan_to_num(avg_a20, nan=0.0) >= 4.0e7) & px25_true & (~hist_st_period) & (~zt_true) & (~dt_true)
        & (~np.isnan(ma20)) & (C >= ma20 * 0.985) & (s['pos_250'] <= 60.0)
        & (s['vr5'] <= 0.72) & (pct_arr >= -3.0) & (pct_arr <= 2.5) & (ret5d <= 3.0) & (ret5d >= -6.5)
    )
    c8_pure_mask = (
        (np.nan_to_num(avg_a20, nan=0.0) >= 4.0e7) & px25_true & (~hist_st_period)
        & zt_true & not_ow_true & (~prev_zt) & c8_silent_flag & (s['pos_250'] <= 65.0)
    )

    eff_rd = s.get('eff_res_dist_arr', np.full(n, 10.0, dtype=np.float64))
    pos250 = s['pos_250']
    scr_arr = s['scr']
    r0_v1 = s.get('r0_score_arr', 100.0 - ov05_full * 2.5 + np.minimum(eff_rd, 12.0) * 1.8 - pos250 * 0.25)
    net_flow_arr = s.get('net_flow', np.zeros(n, dtype=np.float64))

    base_sup = (np.nan_to_num(avg_a20, nan=0.0) >= 3.5e7) & (A >= 3.0e7) & px25_true & (~bad_g) & (~hist_st_period)
    sup_p1 = base_sup & zt_true & not_ow_true & (~prev_zt) & (s['gain60'] <= 38.0) & (ov05_full <= 22.0) & (s['turn'] >= 1.5) & (s['turn'] <= 16.0)
    sup_p2 = base_sup & (~zt_true) & (real_gap_pct >= 0.5) & (L >= np.maximum(v98.ref(H, 1), 0.001) * 0.998) & (C >= O * 0.975) & (pos250 <= 65.0) & (s['winner'] <= 82.0) & (ov05_full <= 18.0) & (s['turn'] >= 1.5) & (s['turn'] <= 11.0)
    sup_p3 = base_sup & (~zt_true) & (pos250 <= 65.0) & (s['gain60'] <= 30.0) & (s['lights'] <= 4) & (pct_arr >= -4.5) & (pct_arr <= 4.5) & (ov05_full <= 15.0) & (ret5d >= -6.0) & (ret5d <= 6.0)
    sup_p4 = base_sup & (~zt_true) & (~s['big_press']) & (~clash_g) & (C > O) & s['vwap_hold'] & abv_short & (pos250 <= 65.0) & (s['gain60'] < 42.0) & (pct_arr >= 2.5) & (pct_arr <= 9.0) & (s['lights'] >= 3) & (s['lights'] <= 5) & (s['vr5'] >= 0.95) & (s['vr5'] <= 2.8) & (s['turn'] >= 1.5) & (s['turn'] <= 8.5)

    sup_list = [
        ('P1', sup_p1, -6.5, 2.5),
        ('P2', sup_p2, -5.0, 2.0),
        ('P3', sup_p3, -4.5, 1.0),
        ('P4', sup_p4, -4.5, 2.0),
        ('EXT_C8', c8_pure_mask, -8.0, 8.5),
        ('EXT_C3', c3_pure_mask, -5.0, 4.0),
    ]

    events = []
    k_std = {'P2': {}, 'P4': {}}

    for pk, smask, op_min, op_max in sup_list:
        idxs = np.where(smask)[0]
        for idx_raw in idxs:
            i = int(idx_raw)
            if i < 65 or i >= n - 2:
                continue
            t1 = i + 1
            d_t0 = dates[i]
            d_t1 = dates[t1]
            if d_t1 < '2021-01-01':
                continue
            if bool(zt_true[t1]) and (not bool(not_ow_true[t1])):
                continue
            c0 = float(C[i])
            o1 = float(O[t1])
            if c0 <= 0 or o1 <= 0:
                continue
            op1 = (o1 / c0 - 1.0) * 100.0
            if not (op_min <= op1 <= op_max):
                continue
            try:
                wd = datetime.date.fromisoformat(d_t1[:10]).isoweekday()
            except Exception:
                continue

            a20_5000 = (float(avg_a20[i]) >= 5e7) and (float(A[i]) >= 4e7)
            rd_v = float(eff_rd[i])
            g60_v = float(s['gain60'][i])
            ov05_v = float(ov05_full[i])
            tn_v = float(s['turn'][i])
            p250_v = float(pos250[i])
            win_v = float(s['winner'][i])
            scr_v = float(scr_arr[i])
            ln_v = int(s['lights'][i])
            vr5_v = float(s['vr5'][i])
            pct_v = float(pct_arr[i])

            is_std_t0 = False
            if pk == 'P1':
                is_std_t0 = a20_5000 and (g60_v <= 25.0) and (ov05_v <= 15.0) and (3.0 <= tn_v <= 10.0) and (rd_v > 3.0)
            elif pk == 'P2':
                is_std_t0 = a20_5000 and (float(real_gap_pct[i]) >= 1.0) and bool(real_hold_prev_h[i]) and (float(C[i]) >= float(O[i]) * 0.98) and (p250_v <= 50.0) and (win_v <= 70.0) and (ov05_v <= 12.0) and (2.0 <= tn_v <= 8.0) and (rd_v > 3.0)
                if is_std_t0 and (wd in (2, 3, 4, 5)) and (-3.5 <= op1 <= 0.0) and (not is_curr_st):
                    k_std['P2'][d_t1] = k_std['P2'].get(d_t1, 0) + 1
            elif pk == 'P3':
                is_std_t0 = a20_5000 and (p250_v <= 60.0) and (g60_v <= 25.0) and (ln_v <= 4) and (-4.0 <= pct_v <= 4.0) and (ov05_v <= 10.0) and (scr_v >= 14.0) and (-5.0 <= float(ret5d[i]) <= 5.0) and (rd_v > 3.0)
            elif pk == 'P4':
                is_std_t0 = a20_5000 and (p250_v <= 60.0) and (g60_v < 38.0) and (3.0 <= pct_v <= 8.5) and (scr_v >= 14.0) and (3 <= ln_v <= 4) and (1.05 <= vr5_v <= 2.0) and (2.0 <= tn_v <= 6.0) and (rd_v > 3.0)
                if is_std_t0 and (-3.5 <= op1 <= 0.5) and (not is_curr_st):
                    k_std['P4'][d_t1] = k_std['P4'].get(d_t1, 0) + 1

            ex_res = sim_exits_stage5(O, H, L, C, ma5, zt_true, dt_ow, dt_true, dates, t1, o1)
            is_nh60 = (not math.isnan(float(h60_prev[i]))) and (c0 > float(h60_prev[i]))
            zt90_i = int(zt_prev90[i]) if not math.isnan(float(zt_prev90[i])) else 0
            fbits = (
                (1 if is_std_t0 else 0)
                | (2 if a20_5000 else 0)
                | (4 if bool(di5_flag[i]) else 0)
                | (8 if bool(gong_flag[i]) else 0)
                | (16 if bool(ma20_up[i]) else 0)
                | (32 if bool(trap10_prev[i]) else 0)
                | (64 if bool(c8_silent_flag[i]) else 0)
                | (128 if bool(real_hold_prev_h[i]) else 0)
                | (256 if is_nh60 else 0)
                | (512 if is_loss_now else 0)
                | (1024 if bool(bad_g[i]) else 0)
                | (2048 if is_curr_st else 0)
            )
            nf_v = float(net_flow_arr[i])
            raw_bpx = round(float(raw_open_arr[t1]), 2)
            events.append([
                pk, code_s, d_t0, d_t1, wd, fbits,
                round(op1, 2),
                round(g60_v, 1),
                round(ov05_v, 1),
                round(tn_v, 1),
                round(rd_v, 2),
                round(p250_v, 1),
                round(win_v, 1),
                round(scr_v, 1),
                round(vr5_v, 2),
                round(float(real_gap_pct[i]), 2),
                round(float(c8_amp25[i]), 1),
                zt90_i,
                round(float(hist_mv_yi[i]), 1),
                ln_v,
                round(float(r0_v1[i]), 1),
                round(nf_v, 3),
                raw_bpx,
                ex_res,
            ])

    latest_picks = []
    i_last = n - 1
    if i_last >= 65 and (not is_curr_st):
        d_last = dates[i_last]
        c_last = float(raw_map[d_last][3]) if (d_last in raw_map and raw_map[d_last][3] > 0) else float(C[i_last])
        a20_ok_l = (float(avg_a20[i_last]) >= 5e7) and (float(A[i_last]) >= 4e7)
        if a20_ok_l and c_last > 0 and (not bool(hist_st_period[i_last])) and bool(px25_true[i_last]):
            rd_l = round(float(eff_rd[i_last]), 1)
            g60_l = round(float(s['gain60'][i_last]), 1)
            ov05_l = round(float(ov05_full[i_last]), 1)
            tn_l = round(float(s['turn'][i_last]), 1)
            p250_l = round(float(pos250[i_last]), 1)
            win_l = round(float(s['winner'][i_last]), 1)
            scr_l = round(float(scr_arr[i_last]), 1)
            ln_l = int(s['lights'][i_last])
            vr5_l = round(float(s['vr5'][i_last]), 2)
            pct_l = round(float(pct_arr[i_last]), 2)
            nf_l = round(float(net_flow_arr[i_last]), 3)
            r0_1_l = round(float(r0_v1[i_last]), 1)
            di5_l = int(bool(di5_flag[i_last]))
            gong_l = int(bool(gong_flag[i_last]))
            nh60_l = int((not math.isnan(float(h60_prev[i_last]))) and (float(C[i_last]) > float(h60_prev[i_last])))
            zt90_l = int(zt_prev90[i_last]) if not math.isnan(float(zt_prev90[i_last])) else 0
            c8_l = int(bool(c8_silent_flag[i_last]))
            mv_l = round(float(hist_mv_yi[i_last]), 1)

            if not bool(bad_g[i_last]):
                if bool(sup_p1[i_last]) and (g60_l <= 25.0) and (ov05_l <= 15.0) and (3.0 <= tn_l <= 10.0) and (rd_l > 5.0) and (zt90_l >= 1) and (not nh60_l):
                    latest_picks.append(['P1', code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, mv_l, r0_1_l, nf_l, di5_l, is_loss_now, c8_l])
                if bool(sup_p2[i_last]) and (float(real_gap_pct[i_last]) >= 1.0) and bool(real_hold_prev_h[i_last]) and (float(C[i_last]) >= float(O[i_last]) * 0.98) and (p250_l <= 50.0) and (win_l <= 70.0) and (ov05_l <= 12.0) and (2.0 <= tn_l <= 8.0) and (rd_l > 1.5) and (not gong_l):
                    latest_picks.append(['P2', code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, mv_l, r0_1_l, nf_l, di5_l, is_loss_now, c8_l])
                if bool(sup_p3[i_last]) and (p250_l <= 60.0) and (g60_l <= 25.0) and (ln_l <= 4) and (-4.0 <= pct_l <= 4.0) and (ov05_l <= 10.0) and (scr_l >= 14.0) and (-5.0 <= float(ret5d[i_last]) <= 5.0) and (rd_l > 1.5):
                    latest_picks.append(['P3', code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, mv_l, r0_1_l, nf_l, di5_l, is_loss_now, c8_l])
                if bool(sup_p4[i_last]) and (p250_l <= 60.0) and (g60_l < 38.0) and (3.0 <= pct_l <= 8.5) and (scr_l >= 14.0) and (3 <= ln_l <= 4) and (1.05 <= vr5_l <= 2.0) and (2.0 <= tn_l <= 6.0) and (rd_l > 1.5) and (not gong_l):
                    latest_picks.append(['P4', code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, mv_l, r0_1_l, nf_l, di5_l, is_loss_now, c8_l])
            if bool(c8_pure_mask[i_last]):
                latest_picks.append(['EXT_C8', code_s, nm_s, d_last, round(c_last, 2), pct_l, tn_l, rd_l, mv_l, r0_1_l, nf_l, di5_l, is_loss_now, 1])

    return {'bars': n, 'years': yrs_seen, 'code': code_s, 'name': nm_s, 'events': events, 'k_std': k_std, 'latest_picks': latest_picks}


def run_shard_worker(shard_idx, shard_total, shards_dir, max_stocks=0, workers=24):
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    print(f'🚀 [{VERSION_TAG}] 启动分片 {shard_idx}/{shard_total} | 零幸存者偏差全主板(含现存ST还原) × 腾讯3段7年真K × 五方盲测...', flush=True)
    v98.probe_em_once()
    pick_peer_fn = build_full_6y_peer_maps(v98, pd, np)
    idx_map, _ = v98.build_index_map(None, days=DAYS_FETCH)
    idx_map = extend_index_map_6y(idx_map, v98, pd, np)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    seen_codes = set()
    valid_q = []
    curr_st_cnt = 0
    for q in quotes.values():
        nm = str(q.get('name', '')).strip()
        code = str(q.get('code', '')).strip()
        if (not nm) or (not code) or (code in seen_codes):
            continue
        if not (code.startswith('60') or code.startswith('00')):
            continue
        seen_codes.add(code)
        nm_u = nm.upper()
        if ('ST' in nm_u) or nm_u.startswith('S') or ('退' in nm_u):
            curr_st_cnt += 1
        valid_q.append(q)

    valid_q.sort(key=lambda x: str(x.get('code', '')))
    if max_stocks > 0:
        valid_q = valid_q[:max_stocks]

    if shard_total <= 1:
        my_q = valid_q
    else:
        my_q = [q for q in valid_q if (zlib.crc32(str(q['code']).encode('utf-8')) % shard_total) == shard_idx]
    print(f'📋 分片 {shard_idx}/{shard_total}: 全主板 {len(valid_q)} 只(含现存ST历史还原 {curr_st_cnt} 只) -> CRC32本片分配 {len(my_q)} 只', flush=True)

    def _fetch_pair(q):
        try:
            sym = q['symbol']
            df_qfq = fetch_full_6y_kline(sym, DAYS_FETCH, qfq=True, v98=v98, pd=pd, np=np)
            if df_qfq is None or df_qfq.empty or len(df_qfq) < 120:
                return None
            min_dt_hint = str(df_qfq['date'].iloc[0])
            df_raw = fetch_full_6y_kline(sym, DAYS_FETCH, qfq=False, v98=v98, pd=pd, np=np, min_date_hint=min_dt_hint)
            pmap = pick_peer_fn(q.get('float_mv', 50.0))
            return q, df_qfq, df_raw, pmap
        except Exception:
            return None

    mkt_tape = {}
    all_events = []
    latest_picks_all = []
    name_map = {}
    k_std = {'P2': {}, 'P4': {}}
    yr_stock_cnt = {}
    ok_stocks = 0
    total_bars = 0
    err_cnt = 0

    eff_w = max(4, min(int(workers or DEFAULT_WORKERS), 32))
    with ThreadPoolExecutor(max_workers=eff_w) as ex:
        futs = [ex.submit(_fetch_pair, q) for q in my_q]
        for fut in as_completed(futs):
            item = fut.result()
            if not item:
                continue
            q_i, df_q, df_r, pmap = item
            try:
                res = scan_stock_stage5(q_i, df_q, df_r, idx_map, pmap, np, pd, v98, mkt_tape)
                if res:
                    ok_stocks += 1
                    total_bars += res['bars']
                    for y_s in res.get('years', []):
                        if '2020' <= y_s <= '2026':
                            yr_stock_cnt[y_s] = yr_stock_cnt.get(y_s, 0) + 1
                    name_map[res['code']] = res['name']
                    all_events.extend(res['events'])
                    latest_picks_all.extend(res.get('latest_picks') or [])
                    for pk, dmap in res['k_std'].items():
                        for dk, cnt in dmap.items():
                            k_std[pk][dk] = k_std[pk].get(dk, 0) + cnt
            except Exception as exc:
                err_cnt += 1
                if err_cnt <= 3:
                    print(f'⚠️ scan_stock_stage5 异常({q_i.get("code", "?") if isinstance(q_i, dict) else "?"}): {exc}', flush=True)
                continue

    elapsed = round(time.time() - t0, 1)
    clean_tape = {dk: [v[0], v[1], v[2], v[3], v[4], v[5], v[6], round(v[7], 2), round(v[8], 2)] for dk, v in mkt_tape.items()}
    payload = {
        'version': VERSION_TAG,
        'shard_idx': shard_idx,
        'shard_total': shard_total,
        'ok_stocks': ok_stocks,
        'total_bars': total_bars,
        'yr_stock_cnt': yr_stock_cnt,
        'elapsed_s': elapsed,
        'mkt_tape': clean_tape,
        'k_std': k_std,
        'name_map': name_map,
        'events': all_events,
        'latest_picks': latest_picks_all,
    }
    os.makedirs(shards_dir, exist_ok=True)
    out_path = os.path.join(shards_dir, f'shard_{shard_idx}.json')
    with open(out_path, 'w', encoding='utf-8') as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(',', ':'))
    print(f'✅ 分片 {shard_idx} 完成: {ok_stocks}只 / {total_bars:,}根K线 / {len(all_events)}条事件 / {elapsed}s', flush=True)
    return out_path


def calc_ev_stats(evs, ret_fn):
    n = len(evs)
    if n == 0:
        return {'n': 0, 'win': 0.0, 'wlo': 0.0, 'avg': 0.0, 'pf': 0.0, 'tr': 0.0, 'bl': 0.0, 'bl_n': 0, 'bl_win': 0.0, 'pos_y': 0, 'tot_y': 0, 'yr_s': '-'}
    wins = 0
    s_ret = 0.0
    s_pos = 0.0
    s_neg = 0.0
    tr_n = bl_n = bl_w = 0
    tr_s = bl_s = 0.0
    yr_map = {}
    for e in evs:
        r = float(ret_fn(e))
        yr = e[3][:4]
        s_ret += r
        if r > 0.0:
            wins += 1
            s_pos += r
        elif r < 0.0:
            s_neg += (-r)
        if yr <= '2023':
            tr_n += 1
            tr_s += r
        else:
            bl_n += 1
            bl_s += r
            if r > 0.0:
                bl_w += 1
        ym = yr_map.setdefault(yr, [0, 0, 0.0])
        ym[0] += 1
        if r > 0.0:
            ym[1] += 1
        ym[2] += r
    pf = min((s_pos / s_neg) if s_neg > 1e-9 else (99.0 if s_pos > 0 else 0.0), 99.0)
    pos_y = sum(1 for y, v in yr_map.items() if y in YEARS_TRACK and v[2] > 0.0)
    tot_y = sum(1 for y in yr_map.keys() if y in YEARS_TRACK)
    yr_s = ' '.join(f'{y[2:]}:{yr_map[y][1]/yr_map[y][0]*100:.0f}%({yr_map[y][2]/yr_map[y][0]:+.2f})' for y in YEARS_TRACK if y in yr_map and yr_map[y][0] > 0)
    return {
        'n': n,
        'win': round(wins / n * 100.0, 1),
        'wlo': round(wilson_lo(wins, n), 1),
        'avg': round(s_ret / n, 2),
        'pf': round(pf, 2),
        'tr': round(tr_s / tr_n, 2) if tr_n > 0 else 0.0,
        'bl': round(bl_s / bl_n, 2) if bl_n > 0 else 0.0,
        'bl_n': bl_n,
        'bl_win': round(bl_w / bl_n * 100.0, 1) if bl_n > 0 else 0.0,
        'pos_y': pos_y,
        'tot_y': tot_y,
        'yr_s': yr_s,
    }


def sim_locked_portfolio(trades, slots=3, line_caps=None, strict_next_day_slot=True):
    if not trades:
        return {'tot': 0.0, 'ann': 0.0, 'dd': 0.0, 'calmar': 0.0, 'exec_n': 0, 'win': 0.0, 'bl_win': 0.0, 'pos_y': '0/0', 'yr_s': '-', 'ledger': []}
    caps = line_caps or {}
    by_ed = {}
    all_d = set()
    for t in trades:
        by_ed.setdefault(t[0], []).append(t)
        all_d.add(t[0])
        all_d.add(t[1])
    s_dates = sorted(all_d)

    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []
    ledger = []
    yr_st = {}
    yr_en = {}
    exec_n = 0
    wins = 0
    bl_n = 0
    bl_w = 0

    def _settle_one(item):
        nonlocal eq, wins, bl_n, bl_w
        xd, rp, w, c_held, pk_held, ed_held, meta = item
        eq *= (1.0 + w * (rp / 100.0))
        if rp > 0.0:
            wins += 1
        if ed_held >= '2024-01-01':
            bl_n += 1
            if rp > 0.0:
                bl_w += 1
        ledger.append({
            'ed': ed_held, 'xd': xd, 'ret': rp, 'code': c_held, 'pk': pk_held,
            'eq_after': round(eq, 4), 'meta': meta or {},
        })

    for d in s_dates:
        yr = d[:4]
        if yr not in yr_st:
            yr_st[yr] = eq

        still_morning = []
        closing_today_afternoon = []
        for item in active:
            xd_i = item[0]
            if strict_next_day_slot:
                if xd_i < d:
                    _settle_one(item)
                elif xd_i == d:
                    still_morning.append(item)
                    closing_today_afternoon.append(item)
                else:
                    still_morning.append(item)
            else:
                if xd_i <= d:
                    _settle_one(item)
                else:
                    still_morning.append(item)
        active = still_morning

        free = slots - len(active)
        if free > 0 and d in by_ed:
            held_codes = {x[3] for x in active}
            line_cnt = {}
            for x in active:
                line_cnt[x[4]] = line_cnt.get(x[4], 0) + 1
            cands = [c for c in by_ed[d] if c[4] not in held_codes]
            cands.sort(key=lambda x: x[3], reverse=True)
            picked_codes = set()
            for c in cands:
                if c[4] in picked_codes:
                    continue
                pk_c = c[5] if len(c) > 5 else 'ALL'
                cap_lim = caps.get(pk_c, slots)
                if line_cnt.get(pk_c, 0) >= cap_lim:
                    continue
                picked_codes.add(c[4])
                line_cnt[pk_c] = line_cnt.get(pk_c, 0) + 1
                meta_c = c[6] if len(c) > 6 else {}
                active.append((c[1], float(c[2]), 1.0 / slots, c[4], pk_c, c[0], meta_c))
                exec_n += 1
                if len(active) >= slots:
                    break

        if strict_next_day_slot and closing_today_afternoon:
            after_close = []
            for item in active:
                if item[0] <= d:
                    _settle_one(item)
                else:
                    after_close.append(item)
            active = after_close

        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        yr_en[yr] = eq

    for item in active:
        _settle_one(item)
    if s_dates:
        yr_en[s_dates[-1][:4]] = eq

    yearly = {}
    pos_c = 0
    for yr in sorted(yr_st.keys()):
        ry = round((yr_en.get(yr, yr_st[yr]) / max(yr_st[yr], 1e-9) - 1.0) * 100.0, 1)
        yearly[yr] = ry
        if ry > 0.0:
            pos_c += 1
    n_yrs = max(len(yearly), 1)
    tot = round((eq - 1.0) * 100.0, 1)
    ann = round(((eq ** (1.0 / n_yrs)) - 1.0) * 100.0, 1) if eq > 0 else -100.0
    calmar = round(ann / max(abs(max_dd), 0.5), 2)
    yr_s = ' '.join(f'{y}:{v:+.1f}%' for y, v in sorted(yearly.items()))
    return {
        'tot': tot, 'ann': ann, 'dd': round(max_dd, 1), 'calmar': calmar,
        'exec_n': exec_n, 'win': round(wins / max(exec_n, 1) * 100.0, 1),
        'bl_win': round(bl_w / max(bl_n, 1) * 100.0, 1),
        'pos_y': f'{pos_c}/{len(yearly)}', 'yr_s': yr_s,
        'ledger': ledger,
    }


def _fmt_ev_row(lbl, st, w_lbl=48):
    if st['n'] == 0:
        return f'{lbl:<{w_lbl}} | {"0":>5} | {"-":>11} | {"-":>7} | {"-":>5} | {"-":>6} | {"-":>7} | {"-":>5} | -'
    return (
        f'{lbl:<{w_lbl}} | {st["n"]:>5} | {st["win"]:>4.1f}%({st["wlo"]:>4.1f}) | {st["avg"]:>+7.2f} | {st["pf"]:>5.2f} | '
        f'{st["tr"]:>+6.2f} | {st["bl"]:>+7.2f} | {st["pos_y"]}/{st["tot_y"]}年 | {st["yr_s"]}'
    )


def merge_shards_and_report(shards_dir, out_path):
    cand_files = sorted(glob.glob(os.path.join(shards_dir, '**', 'shard_*.json'), recursive=True))
    if not cand_files:
        cand_files = sorted(glob.glob(os.path.join(shards_dir, 'shard_*.json')))
    if not cand_files:
        raise FileNotFoundError(f'未在 {shards_dir} 下找到任何 shard_*.json 分片文件！')

    total_stocks = 0
    total_bars = 0
    max_elapsed = 0.0
    yr_cov = {}
    mkt_raw = {}
    k_std = {'P2': {}, 'P4': {}}
    name_map = {}
    all_evs = []
    all_latest_picks = []

    for fp_path in cand_files:
        with open(fp_path, 'r', encoding='utf-8') as fp:
            d = json.load(fp)
        total_stocks += int(d.get('ok_stocks') or 0)
        total_bars += int(d.get('total_bars') or 0)
        max_elapsed = max(max_elapsed, float(d.get('elapsed_s') or 0.0))
        for y_k, y_c in (d.get('yr_stock_cnt') or {}).items():
            yr_cov[y_k] = yr_cov.get(y_k, 0) + int(y_c)
        name_map.update(d.get('name_map') or {})
        for dk, arr in (d.get('mkt_tape') or {}).items():
            dst = mkt_raw.get(dk)
            if dst is None:
                mkt_raw[dk] = [arr[0], arr[1], arr[2], arr[3], arr[4], arr[5], arr[6], float(arr[7]), float(arr[8])]
            else:
                for idx_a in range(9):
                    dst[idx_a] += arr[idx_a]
        for pk, dmap in (d.get('k_std') or {}).items():
            tgt = k_std.setdefault(pk, {})
            for dk, cnt in dmap.items():
                tgt[dk] = tgt.get(dk, 0) + int(cnt)
        all_evs.extend(d.get('events') or [])
        all_latest_picks.extend(d.get('latest_picks') or [])

    mkt_info = {}
    for dk, r in mkt_raw.items():
        tot = max(int(r[0]), 1)
        zt_c, dt_c, b_c = int(r[3]), int(r[4]), int(r[5])
        pzt_n = int(r[6])
        mkt_info[dk] = {
            'tot': tot,
            'up_r': round(r[1] / tot * 100.0, 1),
            'ma20_r': round(r[2] / tot * 100.0, 1),
            'zt': zt_c,
            'dt': dt_c,
            'bomb_r': round(b_c / max(zt_c + b_c, 1) * 100.0, 1),
            'pzt_op': round(r[7] / pzt_n, 2) if pzt_n >= 3 else 0.0,
            'pzt_cl': round(r[8] / pzt_n, 2) if pzt_n >= 3 else 0.0,
        }

    if all_evs and len(all_evs[0][23]) < 31:
        raise RuntimeError('检测到旧版分片缓存，请重新运行20分片扫描后再执行 --merge！')

    by_pk = {'P1': [], 'P2': [], 'P3': [], 'P4': [], 'EXT_C8': [], 'EXT_C3': []}
    for e in all_evs:
        if e[0] in by_pk:
            by_pk[e[0]].append(e)

    fn_e4_old = lambda e: e[23][0]
    fn_sw3_old = lambda e: e[23][2]
    fn_e4_s25 = lambda e: e[23][4]
    fn_sw3_s25 = lambda e: e[23][12]
    fn_e4_adv30 = lambda e: e[23][19]
    fn_e4_3d_adv30 = lambda e: e[23][23]
    fn_sw3_adv30 = lambda e: e[23][27]

    def _is_non_freeze(e):
        m = mkt_info.get(e[2], {})
        return (m.get('dt', 0) < 15) and (m.get('up_r', 50.0) >= 28.0) and (m.get('ma20_r', 50.0) >= 25.0)

    def _is_non_nuke(e):
        m = mkt_info.get(e[2], {})
        return (m.get('dt', 0) < 15) and (m.get('pzt_cl', 1.0) >= -0.8)

    ext_c8_all_open = by_pk['EXT_C8']
    ext_c8_chase_hi = [e for e in by_pk['EXT_C8'] if e[6] > 1.0]
    ext_c8_dip_only = [e for e in by_pk['EXT_C8'] if -4.5 <= e[6] <= -1.0]
    ext_c3_all_open = by_pk['EXT_C3']
    ext_c3_dip_only = [e for e in by_pk['EXT_C3'] if -3.5 <= e[6] <= -0.5]

    k_std_all = {'P2': {}, 'P4': {}}
    for e in by_pk['P2']:
        if (e[5] & 1) and (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0):
            k_std_all['P2'][e[3]] = k_std_all['P2'].get(e[3], 0) + 1
    for e in by_pk['P4']:
        if (e[5] & 1) and (-3.5 <= e[6] <= 0.5):
            k_std_all['P4'][e[3]] = k_std_all['P4'].get(e[3], 0) + 1

    std_p1 = [e for e in by_pk['P1'] if (e[5] & 1) and (-4.5 <= e[6] <= -1.0)]
    std_p2 = [e for e in by_pk['P2'] if (e[5] & 1) and (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0) and (k_std_all['P2'].get(e[3], 0) >= 3)]
    std_p3 = [e for e in by_pk['P3'] if (e[5] & 1) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0)]
    std_p4 = [e for e in by_pk['P4'] if (e[5] & 1) and (-3.5 <= e[6] <= 0.5) and (k_std_all['P4'].get(e[3], 0) >= 3)]

    k_p2_15 = {}
    for e in by_pk['P2']:
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0) and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (not bool(e[5] & 8)):
            if (e[4] in (2, 3, 4, 5)) and (-3.5 <= e[6] <= 0.0):
                k_p2_15[e[3]] = k_p2_15.get(e[3], 0) + 1

    p4_base_t0 = [
        e for e in by_pk['P4']
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] < 38.0) and (e[13] >= 14.0)
        and (3 <= e[19] <= 4) and (1.05 <= e[14] <= 2.0) and (2.0 <= e[9] <= 6.0)
        and (e[10] > 1.5) and (not bool(e[5] & 8))
    ]
    k_p4_deep = {}
    k_p4_v421_k3 = {}
    k_p4_dumb = {}
    for e in p4_base_t0:
        if -3.5 <= e[6] <= -1.0:
            k_p4_deep[e[3]] = k_p4_deep.get(e[3], 0) + 1
            if e[21] >= 0.0:
                k_p4_v421_k3[e[3]] = k_p4_v421_k3.get(e[3], 0) + 1
        if (-3.5 <= e[6] <= -1.0) or (0.0 <= e[6] <= 1.5):
            k_p4_dumb[e[3]] = k_p4_dumb.get(e[3], 0) + 1

    p2_full = [
        e for e in by_pk['P2']
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0)
        and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (e[4] in (2, 3, 4, 5))
        and (-3.5 <= e[6] <= 0.0) and (not bool(e[5] & 8)) and (k_p2_15.get(e[3], 0) >= 3) and (e[21] > -0.25)
    ]
    p2_v421 = [
        e for e in by_pk['P2']
        if (e[5] & 2) and (e[5] & 128) and (e[15] >= 1.0) and (e[11] <= 50.0) and (e[12] <= 70.0)
        and (e[8] <= 12.0) and (2.0 <= e[9] <= 8.0) and (e[10] > 1.5) and (e[4] in (2, 3, 4, 5))
        and (-3.5 <= e[6] <= 0.0) and (not bool(e[5] & 8)) and (k_p2_15.get(e[3], 0) >= 3)
    ]
    p1_gold = [
        e for e in by_pk['P1']
        if (e[5] & 2) and (e[4] in (1, 2, 3, 4)) and (-2.5 <= e[6] <= -1.0)
        and (e[7] <= 25.0) and (e[8] <= 15.0) and (3.0 <= e[9] <= 10.0)
        and (e[10] > 5.0) and (e[17] >= 1) and (not bool(e[5] & 256))
    ]
    p1_c8_fusion = [
        e for e in by_pk['P1']
        if (e[5] & 2) and bool(e[5] & 64) and (-4.5 <= e[6] <= -1.0)
        and (e[7] <= 28.0) and (e[8] <= 16.0) and (e[10] > 3.0)
    ]
    p4_deep_strict_k = [
        e for e in p4_base_t0
        if (-3.5 <= e[6] <= -1.0) and _is_non_freeze(e) and (k_p4_deep.get(e[3], 0) >= 2) and (e[21] >= 0.0)
    ]
    p4_v421_k3 = [
        e for e in p4_base_t0
        if (-3.5 <= e[6] <= -1.0) and _is_non_freeze(e) and (k_p4_v421_k3.get(e[3], 0) >= 3) and (e[21] >= 0.0)
    ]
    p4_dumbbell = [
        e for e in p4_base_t0
        if ((-3.5 <= e[6] <= -1.0) or (0.0 <= e[6] <= 1.5)) and _is_non_freeze(e) and (k_p4_dumb.get(e[3], 0) >= 3) and (e[21] >= 0.0)
    ]
    p3_shield = [
        e for e in by_pk['P3']
        if (e[5] & 2) and (e[11] <= 60.0) and (e[7] <= 25.0) and (e[19] <= 4) and (e[8] <= 10.0)
        and (e[13] >= 14.0) and (e[10] > 1.5) and (e[4] in (4, 5)) and (-2.8 <= e[6] <= -1.0)
        and _is_non_nuke(e) and (e[21] >= 0.0)
    ]
    p2_no_curr_st = [e for e in p2_full if not bool(e[5] & 2048)]

    now_dt = bj_now()
    ts_slug = now_dt.strftime('%Y%m%d_%H%M%S')
    unique_rep_name = f'docs/BT_REPORT_V42_6_STAGE5_FORENSIC_{ts_slug}.txt'
    yr_cov_s = ' | '.join(f'{yk}:{yr_cov[yk]}股' for yk in sorted(yr_cov.keys())) if yr_cov else '全周期合并'

    lines = []
    W = 166
    lines.append('=' * W)
    lines.append(f'⚖️ {VERSION_TAG} · 【终极铁证打假与五方同台盲测报告】挤干5大回测水分 × 独立拆解外部C8/C3 vs 老V41.1 vs 当前线上V42.1 vs 融合版 × 真实股票交割晒单')
    lines.append(f'生成时间：{now_dt.strftime("%Y-%m-%d %H:%M:%S")} | 唯一报告名：{os.path.basename(unique_rep_name)} | 分片：{len(cand_files)}片(最慢{max_elapsed:.1f}s) | 全主板(含现存ST还原)：{total_stocks}只 | 总K线：{total_bars:,}根')
    lines.append(f'年度覆盖：{yr_cov_s}')
    lines.append('打假标准：①一字跌停/尾盘跌停锁死禁卖 ②同日冲高卖半后跳水按真实收盘结算 ③恢复现存ST未戴帽期历史防幸存者偏差 ④锁槽严格隔日腾槽(xd<d) ⑤计入09:30连续竞价+0.30%逆向抢筹滑点')
    lines.append('=' * W)

    hdr = f'{"阵营 / 策略与撮合严苛度对照":<48} | {"样本N":>5} | {"胜率(W下界)":>11} | {"单笔均%":>7} | {"PF":>5} | {"训<=23":>6} | {"盲24-26":>7} | {"正年":>5} | 21-26逐年胜率(均盈)'

    lines.append(NL + '🔬 【模块一 · 挤水分打假显微镜：同一批信号在「旧版宽松撮合」vs「严苛跌停锁死」vs「严苛+09:30逆向滑点」下的真实胜率掉幅】')
    lines.append(hdr)
    lines.append('-' * len(hdr))
    for lbl_p, pool_p in [
        ('P2跳空圣杯(含现存ST历史·零幸存者偏差)', p2_full),
        ('P2跳空圣杯(旧版剔除现存ST·检验幸存者偏差)', p2_no_curr_st),
        ('P1首板金刀(V42.1距压>5%+浅绿低开)', p1_gold),
        ('P1×C8静默合体首板(25日窄幅锁筹+无压低开)', p1_c8_fusion),
        ('P4深绿错杀甜区(V42.1严苛K>=3)', p4_v421_k3),
        ('P4深绿错杀甜区(独立严苛共振K>=2)', p4_deep_strict_k),
        ('P4哑铃双甜区([-3.5~-1]U[0~+1.5])', p4_dumbbell),
        ('P3周四五缩量护盾(V42.1资金净流入)', p3_shield),
    ]:
        lines.append(_fmt_ev_row(f'{lbl_p[:26]} | ①旧版宽松E4_2D', calc_ev_stats(pool_p, fn_e4_old), w_lbl=48))
        lines.append(_fmt_ev_row(f'{lbl_p[:26]} | ②严苛锁跌停@09:25', calc_ev_stats(pool_p, fn_e4_s25), w_lbl=48))
        lines.append(_fmt_ev_row(f'{lbl_p[:26]} | ③严苛+09:30滑点E4', calc_ev_stats(pool_p, fn_e4_adv30), w_lbl=48))
        lines.append(_fmt_ev_row(f'{lbl_p[:26]} | ④严苛+09:30滑点SW3卖半', calc_ev_stats(pool_p, fn_sw3_adv30), w_lbl=48))
        lines.append('-' * len(hdr))

    lines.append(NL + '🧪 【模块二 · 纯外部基因独立验真：彻底剥离你的P1~P4/六灯/筹码临压底座，单跑外部 C8 与 C3 到底赚还是亏？】')
    lines.append(hdr)
    lines.append('-' * len(hdr))
    for e_lbl, e_pool, e_fn in [
        ('纯外部C8(25日静默首板) | 原版不挑开盘全买(严苛E4)', ext_c8_all_open, fn_e4_adv30),
        ('纯外部C8(25日静默首板) | 原版高开>+1%追涨(必亏雷区!)', ext_c8_chase_hi, fn_e4_adv30),
        ('纯外部C8(25日静默首板) | 仅加低开[-4.5~-1%]无筹码峰', ext_c8_dip_only, fn_e4_adv30),
        ('对比->P1×C8合体(加上你的筹码无压+排雷底座!)', p1_c8_fusion, fn_e4_adv30),
        ('纯外部C3(极度缩量企稳) | 原版不挑开盘全买(严苛E4)', ext_c3_all_open, fn_e4_adv30),
        ('纯外部C3(极度缩量企稳) | 仅加低开[-3.5~-0.5%]无六灯', ext_c3_dip_only, fn_e4_adv30),
        ('对比->你的P3护盾(加上六灯低位+净流+非核日底座!)', p3_shield, fn_e4_adv30),
    ]:
        lines.append(_fmt_ev_row(e_lbl, calc_ev_stats(e_pool, e_fn), w_lbl=48))
    lines.append('-' * len(hdr))

    lines.append(NL + '🏆 【模块三 · 五大阵营 T+1 严格隔日腾槽(xd<d) × 严苛跌停锁死 × 09:30逆向滑点 真实账户6年净值总决选】')

    def _mk_trades(evs, pk_tag, prio_num, mode='e4_2d_adv', use_2x=False):
        out = []
        for e in evs:
            ex = e[23]
            if mode == 'e4_2d_old':
                rp, xd, tag = ex[0], ex[1], '旧E4'
            elif mode == 'sw3_old':
                rp, xd, tag = ex[2], ex[3], '旧SW3'
            elif mode == 'e4_2d_s25':
                rp, xd, tag = (ex[5] if use_2x else ex[4]), ex[6], ex[7]
            elif mode == 'sw3_s25':
                rp, xd, tag = (ex[13] if use_2x else ex[12]), ex[14], ex[15]
            elif mode == 'e4_3d_adv':
                rp, xd, tag = (ex[24] if use_2x else ex[23]), ex[25], ex[26]
            elif mode == 'sw3_adv':
                rp, xd, tag = (ex[28] if use_2x else ex[27]), ex[29], ex[30]
            else:
                rp, xd, tag = (ex[20] if use_2x else ex[19]), ex[21], ex[22]
            di_bonus = 1.5 if bool(e[5] & 4) else 0.0
            sc = round(float(e[20]) + di_bonus, 2)
            meta = {
                'nm': name_map.get(e[1], ''),
                't0': e[2],
                'op': e[6],
                'bpx': e[22],
                'mv': e[18],
                'rd': e[10],
                'r0': e[20],
                'tag': tag,
                'loss': bool(e[5] & 512),
                'curr_st': bool(e[5] & 2048),
            }
            out.append((e[3], xd, rp, (prio_num, sc), e[1], pk_tag, meta))
        return out

    camp_a = _mk_trades(ext_c8_all_open, 'EXT_C8', 80, 'e4_2d_adv') + _mk_trades(ext_c3_all_open, 'EXT_C3', 70, 'e4_2d_adv')
    camp_b = _mk_trades(ext_c8_dip_only, 'EXT_C8_DIP', 80, 'e4_2d_adv') + _mk_trades(ext_c3_dip_only, 'EXT_C3_DIP', 70, 'e4_2d_adv')
    camp_c1_v41 = (
        _mk_trades(std_p1, 'OLD_P1', 90, 'e4_2d_adv')
        + _mk_trades(std_p2, 'OLD_P2', 80, 'e4_2d_adv')
        + _mk_trades(std_p3, 'OLD_P3', 70, 'e4_2d_adv')
        + _mk_trades(std_p4, 'OLD_P4', 60, 'e4_2d_adv')
    )
    camp_c2_v421_sw3 = (
        _mk_trades(p2_v421, 'P2跳空', 95, 'sw3_adv')
        + _mk_trades(p4_v421_k3, 'P4深绿', 88, 'sw3_adv')
        + _mk_trades(p1_gold, 'P1金刀', 82, 'sw3_adv')
        + _mk_trades(p3_shield, 'P3护盾', 65, 'sw3_adv')
    )
    camp_c2_v421_e4 = (
        _mk_trades(p2_v421, 'P2跳空', 95, 'e4_2d_adv')
        + _mk_trades(p4_v421_k3, 'P4深绿', 88, 'e4_2d_adv')
        + _mk_trades(p1_gold, 'P1金刀', 82, 'e4_2d_adv')
        + _mk_trades(p3_shield, 'P3护盾', 65, 'e4_2d_adv')
    )
    camp_d1_e4_adv = (
        _mk_trades(p2_full, 'P2跳空', 95, 'e4_2d_adv')
        + _mk_trades(p1_gold, 'P1金刀', 88, 'e4_2d_adv')
        + _mk_trades(p1_c8_fusion, 'P1×C8静默', 84, 'e4_2d_adv')
        + _mk_trades(p4_dumbbell, 'P4哑铃', 76, 'e4_3d_adv')
        + _mk_trades(p3_shield, 'P3护盾', 65, 'e4_2d_adv')
    )
    camp_d1_e4_s25 = (
        _mk_trades(p2_full, 'P2跳空', 95, 'e4_2d_s25')
        + _mk_trades(p1_gold, 'P1金刀', 88, 'e4_2d_s25')
        + _mk_trades(p1_c8_fusion, 'P1×C8静默', 84, 'e4_2d_s25')
        + _mk_trades(p4_dumbbell, 'P4哑铃', 76, 'e4_2d_s25')
        + _mk_trades(p3_shield, 'P3护盾', 65, 'e4_2d_s25')
    )
    camp_d2_sw3_adv = (
        _mk_trades(p2_full, 'P2跳空', 95, 'sw3_adv')
        + _mk_trades(p4_deep_strict_k, 'P4深绿', 88, 'sw3_adv')
        + _mk_trades(p1_gold, 'P1金刀', 84, 'sw3_adv')
        + _mk_trades(p1_c8_fusion, 'P1×C8静默', 80, 'sw3_adv')
        + _mk_trades(p3_shield, 'P3护盾', 65, 'sw3_adv')
    )
    camp_stage4_loose = (
        _mk_trades(p2_full, 'P2跳空', 95, 'sw3_old')
        + _mk_trades(p4_deep_strict_k, 'P4深绿', 88, 'sw3_old')
        + _mk_trades(p1_gold, 'P1金刀', 84, 'sw3_old')
        + _mk_trades(p3_shield, 'P3护盾', 65, 'sw3_old')
    )

    arena_configs = [
        ('【阵营A · 纯外部原版裸跑】纯 C8 + C3 不挑开盘直买 (严苛锁槽+09:30滑点)', camp_a, None, True),
        ('【阵营B · 纯外部独立低吸】纯 C8低开 + C3低开 · 0借用你的P1~P4筹码底座', camp_b, None, True),
        ('【阵营C1 · 原版老V41.1基线】老 P1>P2>P3>P4 · 0外部因子 (严苛锁槽+09:30滑点)', camp_c1_v41, None, True),
        ('【阵营C2 · 当前线上V42.1纯自家四线(严苛SW3)】P2>P4深绿>P1金刀>P3限1槽 · 0外模 (严苛SW3+09:30滑点+隔日腾槽)', camp_c2_v421_sw3, {'P3护盾': 1}, True),
        ('【阵营C2 · 当前线上V42.1纯自家四线(纯E4快刀)】P2>P4深绿>P1金刀>P3限1槽 · 0外模 (纯E4一笔清+09:30滑点+隔日腾槽)', camp_c2_v421_e4, {'P3护盾': 1}, True),
        ('【阵营D1 · 融合严苛快刀版】P2>P1金刀>P1×C8>P4限2槽>P3限1槽 (纯E4一笔清+09:30滑点+隔日腾槽)', camp_d1_e4_adv, {'P4哑铃': 2, 'P3护盾': 1}, True),
        ('【阵营D1 · 09:25竞价卡位价】同上D1但在09:25开盘价成交 (严格隔日腾槽+跌停锁死)', camp_d1_e4_s25, {'P4哑铃': 2, 'P3护盾': 1}, True),
        ('【阵营D2 · 融合严苛卖半版】P2>P4深绿>P1金刀>P1×C8>P3限1槽 (严苛SW3卖半+09:30滑点+隔日腾槽)', camp_d2_sw3_adv, {'P3护盾': 1}, True),
        ('【水分对照基准 · 旧版宽松口径】放开同日腾槽(xd<=d)+无09:30滑点+旧SW3 (看旧回测虚高了多少!)', camp_stage4_loose, {'P3护盾': 1}, False),
    ]

    v421_ledger = []
    champ_ledger = []
    for title_a, tr_list, lcaps, strict_slot in arena_configs:
        res3 = sim_locked_portfolio(tr_list, slots=3, line_caps=lcaps, strict_next_day_slot=strict_slot)
        res2 = sim_locked_portfolio(tr_list, slots=2, line_caps=lcaps, strict_next_day_slot=strict_slot)
        if '当前线上V42.1纯自家四线(严苛SW3)' in title_a:
            v421_ledger = res3['ledger']
        if '阵营D1 · 融合严苛快刀版' in title_a:
            champ_ledger = res3['ledger']
        lines.append(
            f'• {title_a}' + NL
            + f'   ├─ 3仓实盘: 成交{res3["exec_n"]:>4}笔 | 真实胜率 {res3["win"]:>5.1f}% (24-26盲测胜率 {res3["bl_win"]:>5.1f}%) | 6年净赚 {res3["tot"]:>+7.1f}% (年化{res3["ann"]:>+5.1f}% · 最大回撤{res3["dd"]:>+5.1f}% · 卡玛{res3["calmar"]:>5.2f} · {res3["pos_y"]}正)' + NL
            + f'   ├─ 2仓实盘: 成交{res2["exec_n"]:>4}笔 | 真实胜率 {res2["win"]:>5.1f}% (24-26盲测胜率 {res2["bl_win"]:>5.1f}%) | 6年净赚 {res2["tot"]:>+7.1f}% (年化{res2["ann"]:>+5.1f}% · 最大回撤{res2["dd"]:>+5.1f}% · 卡玛{res2["calmar"]:>5.2f} · {res2["pos_y"]}正)' + NL
            + f'   └─ 3仓逐年: {res3["yr_s"]}'
        )

    if all_latest_picks:
        max_dt_lp = max(x[3] for x in all_latest_picks)
        lp_today = [x for x in all_latest_picks if x[3] == max_dt_lp]
        m_last = mkt_info.get(max_dt_lp, {})
        lines.append(
            NL + f'🎯 【模块四 · 最新收盘截面 ({max_dt_lp} | 上涨广度={m_last.get("up_r", 0):.1f}% MA20广度={m_last.get("ma20_r", 0):.1f}% '
            + f'涨停={m_last.get("zt", 0)}家 跌停={m_last.get("dt", 0)}家) 真实候选股名单】'
        )
        for pk_show, pk_title, op_hint in [
            ('P2', '👑 P2跳空圣杯(周二~五作战)', '09:25绿开 -3.5%~0.0% & K>=3'),
            ('P4', '🥈 P4四核起势(净流>=0)', '深绿-3.5%~-1.0% / 微红0~+1.5%'),
            ('P1', '🥇 P1首板金刀(距压>5%+活跃股)', '09:25浅绿 -2.5%~-1.0%'),
            ('EXT_C8', '🗡️ 外部纯C8(25日静默首板对照)', '观察是否命中筹码临压'),
            ('P3', '🥉 P3钻石护盾(周四五补位)', '09:25低开 -2.8%~-1.0%'),
        ]:
            sub_lp = [x for x in lp_today if x[0] == pk_show and (pk_show not in ('P4', 'P3') or x[10] >= 0.0)]
            sub_lp.sort(key=lambda x: x[9], reverse=True)
            if not sub_lp:
                lines.append(f'• {pk_title:<34}: 当日 0 只')
            else:
                items_s = ' | '.join(
                    f'{x[1]} {x[2]}({"[C8静默]" if x[13] else ""}{"⚠️亏 " if x[12] else ""}收{x[4]:.2f} 涨{x[5]:+.1f}% 市值{x[8]:.0f}亿 距压{x[7]:.1f}% R0={x[9]:.1f})'
                    for x in sub_lp[:10]
                )
                lines.append(f'• {pk_title:<34} (共{len(sub_lp):>2}只 | {op_hint}): {items_s}')

    def _dump_ledger_block(blk_title, ldg):
        if not ldg:
            return
        lines.append(NL + f'📜 {blk_title}')
        t_hdr = f'{"买入日期":<10} -> {"卖出日期":<10} | {"战线":<10} | {"代码":<6} {"股票名称":<8} | {"当时市值":>7} | {"竞价开幅":>7} | {"买价(元)":>8} | {"平仓原因":<8} | {"扣费滑点净盈亏":>10} | {"组合净值":>8}'
        lines.append('👉 [A] 最近 40 笔真实成交股票逐笔交割单：')
        lines.append(t_hdr)
        lines.append('-' * len(t_hdr))
        for tr in ldg[-40:]:
            mt = tr['meta']
            st_tag = '(后ST)' if mt.get('curr_st') else ''
            nm_disp = (str(mt.get('nm', '')) + st_tag)[:8]
            lines.append(
                f'{tr["ed"]:<10} -> {tr["xd"]:<10} | {tr["pk"]:<10} | {tr["code"]:<6} {nm_disp:<8} | '
                f'{mt.get("mv", 0):>5.0f}亿 | {mt.get("op", 0):>+6.2f}% | {mt.get("bpx", 0):>8.2f} | '
                f'{mt.get("tag", "-"):<8} | {tr["ret"]:>+9.2f}% | {tr["eq_after"]:>7.3f}x'
            )
        worst_10 = sorted(ldg, key=lambda x: x['ret'])[:10]
        lines.append(NL + '⚠️ [B] 绝不藏恶：6年最惨 10 笔黑天鹅/一字跌停锁仓大面真实明细：')
        lines.append(t_hdr)
        lines.append('-' * len(t_hdr))
        for tr in worst_10:
            mt = tr['meta']
            st_tag = '(后ST)' if mt.get('curr_st') else ''
            nm_disp = (str(mt.get('nm', '')) + st_tag)[:8]
            lines.append(
                f'{tr["ed"]:<10} -> {tr["xd"]:<10} | {tr["pk"]:<10} | {tr["code"]:<6} {nm_disp:<8} | '
                f'{mt.get("mv", 0):>5.0f}亿 | {mt.get("op", 0):>+6.2f}% | {mt.get("bpx", 0):>8.2f} | '
                f'{mt.get("tag", "-"):<8} | {tr["ret"]:>+9.2f}% | {tr["eq_after"]:>7.3f}x'
            )

    _dump_ledger_block('【模块五A · 当前线上 V42.1 纯自家四线(严苛SW3+09:30滑点) 真实股票交割单全透明抽检】', v421_ledger)
    _dump_ledger_block('【模块五B · 阵营D1 融合严苛快刀版(纯E4一笔清+09:30滑点) 真实股票交割单全透明抽检】', champ_ledger)

    lines.append(NL + '=' * W)
    lines.append(f'✅ 【Stage-5 终极打假与五方盲测】生成完毕（唯一文件名：{os.path.basename(unique_rep_name)}）！把跑出的这份真账复制回对话框，看清真实底牌再定最终方案！')
    report_txt = NL.join(lines) + NL

    for p in (out_path, DOCS_REPORT_OUT, DEFAULT_REPORT_OUT, FIXED_STAGE5_REPORT, unique_rep_name):
        p_dir = os.path.dirname(os.path.abspath(p))
        if p_dir:
            os.makedirs(p_dir, exist_ok=True)
        with open(p, 'w', encoding='utf-8') as fp:
            fp.write(report_txt)

    summary_txt = (
        f'## ⚖️ {VERSION_TAG} · 终极打假与五方同台独立盲测摘要' + NL
        + f'- 唯一报告文件名：`{os.path.basename(unique_rep_name)}`' + NL
        + f'- 生成时间：{now_dt.strftime("%Y-%m-%d %H:%M:%S")} | 分片：{len(cand_files)} 片 | 全主板(含现存ST还原)：{total_stocks} 只 | 日K：{total_bars:,} 根' + NL
        + f'- 年度覆盖：{yr_cov_s}' + NL
        + '- 涵盖：5大回测水分挤干前后对比 + 纯外部C8/C3独立跑 vs 老V41.1 vs 当前线上V42.1纯自家四线 vs D1/D2融合版 + 最近40笔与历史最惨10笔真实股票交割单晒单' + NL
    )
    for sp in ('docs/backtest_t1_6y_summary.txt', 'backtest_t1_6y_summary.txt'):
        s_dir = os.path.dirname(os.path.abspath(sp))
        if s_dir:
            os.makedirs(s_dir, exist_ok=True)
        with open(sp, 'w', encoding='utf-8') as fp:
            fp.write(summary_txt)

    print(report_txt, flush=True)
    return report_txt


def parse_args():
    p = argparse.ArgumentParser(description='V42.6 Stage-5 终极打假与五方同台独立盲测引擎')
    p.add_argument('--shard-idx', '--shard', dest='shard_idx', type=int, default=None)
    p.add_argument('--shard-total', '--shards', dest='shard_total', type=int, default=20)
    p.add_argument('--workers', dest='workers', type=int, default=DEFAULT_WORKERS)
    p.add_argument('--merge', action='store_true')
    p.add_argument('--shards-dir', '--out-dir', dest='shards_dir', type=str, default=DEFAULT_SHARDS_DIR)
    p.add_argument('--out', '--report', dest='out_path', type=str, default=DEFAULT_REPORT_OUT)
    p.add_argument('--max-stocks', type=int, default=int(os.environ.get('BT_MAX_STOCKS', '0')))
    args, _ = p.parse_known_args()
    if args.shard_idx is None and os.environ.get('SHARD_IDX', '').strip() != '':
        args.shard_idx = int(os.environ['SHARD_IDX'])
    if os.environ.get('SHARD_TOTAL', '').strip() != '':
        args.shard_total = int(os.environ['SHARD_TOTAL'])
    return args


def main():
    args = parse_args()
    if args.merge:
        merge_shards_and_report(args.shards_dir, args.out_path)
    elif args.shard_idx is not None:
        run_shard_worker(args.shard_idx, args.shard_total, args.shards_dir, max_stocks=args.max_stocks, workers=args.workers)
    else:
        run_shard_worker(0, 1, args.shards_dir, max_stocks=args.max_stocks, workers=args.workers)
        merge_shards_and_report(args.shards_dir, args.out_path)


if __name__ == '__main__':
    main()
