import datetime
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import core_v98 as v98

# ==============================================================================
# V32.1 临界潜伏池（Pre-Breakout Critical Pool）零水分全主板历史回测验证引擎
# 29人委员会严格铁律：先 4~6 年全主板真实摩擦回测验证 → 再决定是否写入实盘系统！
#
# 核心防造假底线：
# 1) 严格因果（T0 收盘仅用 <= T0 数据选进临界池；T1 用条件单/开盘/击穿价真实撮合）
# 2) 真实摩擦：正常单边+印花+滑点合计 0.26%，止损/追击额外滑点，总扣费 0.33%~0.41%
# 3) 物理锁死：一字涨停买不进、一字跌停卖不出、低流动性(<5000万)直接拦截
# 4) 样本外切分：训练期(<=2023) vs 盲测期(>=2024) + 熊市(2022~2023) 独立统计
# ==============================================================================

DAYS = int(os.environ.get("BT_DAYS", "1500"))          # 默认约6年(1500交易日)
MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "0")) # 0=全主板不限量
WORKERS = int(os.environ.get("BT_WORKERS", "24"))
REPORT_OUT = os.environ.get("BT_REPORT_OUT", "backtest_t1_6y_report.txt")

FRIC_NORMAL = 0.0026   # 正常买卖双边真实成本(佣金+印花+正常滑点)
FRIC_STOP = 0.0033     # 止损盘口冲击摩擦
CHASE_SLIP = 0.0015    # 盘中条件单突破追击额外滑点(+0.15%)
DIP_PIERCE = 0.0010    # 低吸挂单必须击穿0.10%才算真实成交


def wilson_lower(wins: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        return 0.0
    p = wins / total
    denom = 1.0 + z * z / total
    center = p + z * z / (2.0 * total)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - rad) / denom) * 100.0


def calc_fast_ov_sup_udv(O, H, L, C, V, start_idx=60):
    """严格因果计算每日近0~5%套牢(ov05)、+2~12%套牢(ov212)、脚下承接(sup010)与10日吸筹量比(udv10)"""
    n = len(C)
    ov05 = np.full(n, 20.0, dtype=float)
    ov212 = np.full(n, 20.0, dtype=float)
    sup010 = np.full(n, 30.0, dtype=float)
    udv10 = np.ones(n, dtype=float)

    up_d = np.zeros(n, dtype=float)
    up_d[1:] = (C[1:] >= C[:-1]).astype(float)
    cs_uv = np.concatenate([[0.0], np.cumsum(V * up_d)])
    cs_uc = np.concatenate([[0.0], np.cumsum(up_d)])
    cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - up_d))])
    cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - up_d)])

    for k in range(max(12, start_idx), n):
        uc = cs_uc[k + 1] - cs_uc[k - 9]
        dc = cs_dc[k + 1] - cs_dc[k - 9]
        au = (cs_uv[k + 1] - cs_uv[k - 9]) / uc if uc > 0 else 0.0
        ad = (cs_dv[k + 1] - cs_dv[k - 9]) / dc if dc > 0 else max(au * 0.5, 1.0)
        udv10[k] = (au / max(ad, 1.0)) if au > 0 else 0.6

    for k in range(max(60, start_idx), n):
        ci = float(C[k])
        if ci <= 0:
            continue
        s0 = max(0, k - 59)
        lo05, hi05 = ci * 1.005, ci * 1.05
        lo12, hi12 = ci * 1.02, ci * 1.12
        losp, hisp = ci * 0.90, ci * 1.01
        tot_v = v05 = v12 = vsp = 0.0
        span = max(k - s0 + 1, 1)
        for j in range(s0, k + 1):
            vj = float(V[j])
            if vj <= 0:
                continue
            wv = vj * (0.5 + 0.5 * ((j - s0 + 1) / span))
            tot_v += wv
            hj, lj = float(H[j]), float(L[j])
            if hj <= lj + 1e-6:
                if lo05 <= hj <= hi05:
                    v05 += wv
                if lo12 <= hj <= hi12:
                    v12 += wv
                if losp <= hj <= hisp:
                    vsp += wv
            else:
                rng = hj - lj
                if not (hj < lo05 or lj > hi05):
                    v05 += wv * (max(0.0, min(hj, hi05) - max(lj, lo05)) / rng)
                if not (hj < lo12 or lj > hi12):
                    v12 += wv * (max(0.0, min(hj, hi12) - max(lj, lo12)) / rng)
                if not (hj < losp or lj > hisp):
                    vsp += wv * (max(0.0, min(hj, hisp) - max(lj, losp)) / rng)
        if tot_v > 0:
            ov05[k] = v05 / tot_v * 100.0
            ov212[k] = v12 / tot_v * 100.0
            sup010[k] = vsp / tot_v * 100.0
    return ov05, ov212, sup010, udv10


def is_one_word_zt(o, h, l, c, prev_c):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c >= zt_p - 1e-4) and (abs(h - l) <= max(0.01, c * 0.001))


def is_one_word_dt(o, h, l, c, prev_c):
    if prev_c <= 0:
        return False
    dt_p = math.floor(prev_c * 0.9 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c <= dt_p + 1e-4) and (abs(h - l) <= max(0.01, c * 0.001))


def is_zt_bar(h, c, prev_c):
    if prev_c <= 0:
        return False
    zt_p = math.floor(prev_c * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    return (c >= zt_p - 1e-4) and (abs(c - h) <= 1e-4)


def simulate_exit(O, H, L, C, ma5, buy_idx, buy_px, exit_mode):
    """
    严格因果逐日撮合卖法（不含买入当日 T+0 卖出，遵循 A 股 T+1 制度）：
    - X1_BITE35_2D : 2日内盘中触 +3.5% 全卖 / 触 -2.8% 硬止损 / 满2日收盘清(涨停顺延)
    - X2_AUC20_B45 : 竞价高开 >=+2.0% 直接开盘落袋 / 盘中触 +4.5% 全卖 / -2.8% 硬止损 / 满2日清(涨停顺延)
    - X3_HALF35_DRG: 触 +3.5% 卖半并将余半止损抬至 +0.3% 保本，大阳/涨停顺5日线骑龙(最多10日)，普通票满2日清
    """
    n = len(C)
    stop_px = buy_px * (1.0 - 0.028)
    half_sold = False
    half_ret = 0.0
    be_px = buy_px * 1.003
    dragon = False
    max_days = 2

    for step in range(1, 13):
        j = buy_idx + step
        if j >= n:
            break
        oj, hj, lj, cj, prev_c = float(O[j]), float(H[j]), float(L[j]), float(C[j]), float(C[j - 1])
        if is_one_word_dt(oj, hj, lj, cj, prev_c):
            continue

        cur_stop = be_px if half_sold else stop_px

        if oj <= cur_stop:
            ret_rem = (oj - buy_px) / buy_px - FRIC_STOP
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return tot_ret * 100.0, step, "OPEN_STOP"

        if exit_mode == "X2_AUC20_B45" and step == 1 and oj >= buy_px * 1.020:
            ret = (oj - buy_px) / buy_px - FRIC_NORMAL
            return ret * 100.0, step, "AUC_TP"

        # 保守盘中撮合顺序：先判是否触发止损，再判是否触发止盈
        if lj <= cur_stop:
            ret_rem = (cur_stop - buy_px) / buy_px - FRIC_STOP
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return tot_ret * 100.0, step, "HIT_STOP"

        if exit_mode == "X1_BITE35_2D":
            tp_px = buy_px * 1.035
            if hj >= tp_px:
                ret = (tp_px - buy_px) / buy_px - FRIC_NORMAL
                return ret * 100.0, step, "TP35"
        elif exit_mode == "X2_AUC20_B45":
            tp_px = buy_px * 1.045
            if hj >= tp_px:
                ret = (tp_px - buy_px) / buy_px - FRIC_NORMAL
                return ret * 100.0, step, "TP45"
        elif exit_mode == "X3_HALF35_DRG":
            if (not half_sold) and hj >= buy_px * 1.035:
                half_sold = True
                half_ret = 0.035 - FRIC_NORMAL
            day_pct = (cj - prev_c) / max(prev_c, 0.001) * 100.0
            if is_zt_bar(hj, cj, prev_c) or day_pct >= 5.0:
                dragon = True
                max_days = 10

        if is_zt_bar(hj, cj, prev_c):
            max_days = max(max_days, step + 1)
            continue

        if dragon and step >= 2 and (not np.isnan(ma5[j])) and cj < float(ma5[j]):
            ret_rem = (cj - buy_px) / buy_px - FRIC_NORMAL
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return tot_ret * 100.0, step, "DRG_MA5"

        if step >= max_days:
            ret_rem = (cj - buy_px) / buy_px - FRIC_NORMAL
            tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
            return tot_ret * 100.0, step, "TIME_OUT"

    last_c = float(C[-1])
    ret_rem = (last_c - buy_px) / buy_px - FRIC_NORMAL
    tot_ret = (0.5 * half_ret + 0.5 * ret_rem) if half_sold else ret_rem
    return tot_ret * 100.0, 1, "EOF"


def try_entry_t1(O, H, L, C, t0_idx, entry_mode):
    """
    严格因果 T+1 撮合买入（返回 buy_px 或 None）：
    - B1_BLIND_OPEN  : 盲买潜伏（次日开在 -3.5%~+1.5% 直接开盘买）
    - B2_IGNITE_15   : 早盘向上点火+1.5%条件单（开盘 <=+1.5% 且 盘中冲过 +1.65% 才买，按 +1.65% 成交）
    - B3_IGNITE_20   : 温和点火+2.0%条件单（开盘 <=+2.0% 且 盘中冲过 +2.15% 才买，按 +2.15% 成交）
    - B4_DIP_12      : 临界回踩低吸（开盘 >=-3.5% 且 盘中击穿 -1.30% 才买，按 -1.20% 成交）
    """
    t1 = t0_idx + 1
    if t1 >= len(C):
        return None
    ref_c = float(C[t0_idx])
    o1, h1, l1, c1 = float(O[t1]), float(H[t1]), float(L[t1]), float(C[t1])
    if ref_c <= 0 or o1 <= 0:
        return None
    if is_one_word_zt(o1, h1, l1, c1, ref_c):
        return None

    op_pct = (o1 - ref_c) / ref_c * 100.0
    if entry_mode == "B1_BLIND_OPEN":
        if -3.5 <= op_pct <= 1.5:
            return o1
        return None
    elif entry_mode == "B2_IGNITE_15":
        trig_px = ref_c * (1.015 + CHASE_SLIP)
        if -1.5 <= op_pct <= 1.5 and h1 >= trig_px:
            return max(o1, trig_px)
        return None
    elif entry_mode == "B3_IGNITE_20":
        trig_px = ref_c * (1.020 + CHASE_SLIP)
        if -1.0 <= op_pct <= 2.0 and h1 >= trig_px:
            return max(o1, trig_px)
        return None
    elif entry_mode == "B4_DIP_12":
        lim_px = ref_c * 0.988
        pierce_px = ref_c * (0.988 - DIP_PIERCE)
        if -3.5 <= op_pct <= 1.5 and l1 <= pierce_px:
            return min(o1, lim_px)
        return None
    return None


def eval_stock_critical_df(df, code, idx_map, sh_bull_map, z1k_bull_map, peer_name, peer_map, has_real_amt=False):
    if df is None or df.empty or len(df) < 120:
        return []
    s = v98.compute_v10_series(
        df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
        capital=1e7, is_valid_mb=True, is_live_intraday=False,
        from_open=240, has_real_amount=has_real_amt, chip_lookback=300,
    )
    n = s["n"]
    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    dates = s["dates"]
    bbi, ma5, ma10 = s["bbi"], s["ma5"], s["ma10"]
    pos250, gain60, scr, winner = s["pos_250"], s["gain60"], s["scr"], s["winner"]
    lights, pct, vr5, zt = s["lights"], s["pct"], s["vr5"], s["zt"]
    hard_dist = s["hard_dist_pct"]
    tom_res = s["tom_res"]
    est_amt = s["est_amt"]

    ov05, ov212, sup010, udv10 = calc_fast_ov_sup_udv(O, H, L, C, V, start_idx=65)
    ma_v20 = v98.ma(V, 20)
    avg_amt20 = v98.ma(A, 20)
    h10 = v98.hhv(H, 10)
    l10 = v98.llv(L, 10)
    amp10 = (h10 - l10) / np.maximum(np.nan_to_num(l10, nan=1.0), 0.001) * 100.0
    alive_bar = zt | ((pct >= 4.5) & (vr5 >= 1.35) & (C > O))
    alive_cnt20 = v98.count_cond(alive_bar, 20)
    bad_bar = s["brk"] | s["nuke"] | s["mine_all"] | s["r_zha"] | s["r_lei"] | s["r_po"]
    bad_cnt5 = v98.count_cond(bad_bar, 5)
    not_yet_burst = (pct >= -2.2) & (pct <= 2.4) & (~zt)

    liq_ok = (np.nan_to_num(avg_amt20, nan=0.0) >= 5e7) & (est_amt >= 4e7) & (C >= 2.5)
    low_base = (pos250 <= 55.0) & (gain60 <= 20.0) & (winner <= 75.0) & (~s["big_press"])
    near_bbi = (~np.isnan(bbi)) & (C >= bbi * 0.98) & (C <= bbi * 1.035)
    tight_box = (~np.isnan(amp10)) & (amp10 <= 15.0)
    clean_5d = (bad_cnt5 == 0)
    light_34 = (lights >= 3) & (lights <= 4)

    dist_res = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    eff_res_dist = np.minimum(dist_res, np.nan_to_num(hard_dist, nan=99.0))

    c1_base = liq_ok & low_base & near_bbi & tight_box & clean_5d & light_34 & not_yet_burst
    c2_light = c1_base & (ov05 <= 12.0) & (ov212 <= 18.0) & (eff_res_dist >= 4.0) & (sup010 >= 35.0)
    c3_alive = c2_light & (alive_cnt20 >= 1) & (udv10 >= 1.12) & (V <= np.nan_to_num(ma_v20, nan=1e18) * 1.15)
    c4_edge = c3_alive & (C >= bbi) & (~np.isnan(ma10)) & (C >= ma10 * 0.995) & (scr <= 16.0) & (s["zj_flow"] >= -3.0)
    sh_ok = np.array([bool(sh_bull_map.get(d, True)) for d in dates], dtype=bool)
    z1k_ok = np.array([bool(z1k_bull_map.get(d, True)) for d in dates], dtype=bool)
    c5_pro = c4_edge & sh_ok & z1k_ok & (s["rs_peer"] >= -2.0) & (s["down_res15"] >= 0.0)

    pools = {
        "C1_BASE_COIL": c1_base,
        "C2_LIGHT_PRESS": c2_light,
        "C3_ALIVE_GENE": c3_alive,
        "C4_PRE_QI_EDGE": c4_edge,
        "C5_PRO_MAINLINE": c5_pro,
    }
    entries = ("B1_BLIND_OPEN", "B2_IGNITE_15", "B3_IGNITE_20", "B4_DIP_12")
    exits = ("X1_BITE35_2D", "X2_AUC20_B45", "X3_HALF35_DRG")

    records = []
    for pname, mask in pools.items():
        last_hit = -99
        for i in range(65, n - 3):
            if not bool(mask[i]):
                continue
            if i - last_hit < 5:
                continue
            last_hit = i
            d_t1 = dates[i + 1]
            yr = d_t1[:4]
            if yr < "2020":
                continue
            score_rank = float(100.0 - ov05[i] * 2.0 + min(eff_res_dist[i], 12.0) * 1.5 + udv10[i] * 5.0 - pos250[i] * 0.3)
            for em in entries:
                bpx = try_entry_t1(O, H, L, C, i, em)
                if bpx is None:
                    continue
                for xm in exits:
                    ret_pct, hdays, reason = simulate_exit(O, H, L, C, ma5, i + 1, bpx, xm)
                    records.append((pname, em, xm, d_t1, yr, code, score_rank, ret_pct, hdays))
    return records


def eval_stock_critical(sym, idx_map, sh_bull_map, z1k_bull_map):
    df, _, has_real_amt = v98.fetch_daily_kline(sym, days=DAYS, qfq=True)
    if df is None or df.empty or len(df) < 120:
        return []
    peer_name, peer_map = v98.get_peer_benchmark(60.0, days=DAYS)
    return eval_stock_critical_df(df, sym[2:], idx_map, sh_bull_map, z1k_bull_map, peer_name, peer_map, has_real_amt)


def summarize_combo(rows, max_slots=3):
    if not rows:
        return None
    rets = np.array([r[7] for r in rows], dtype=float)
    n = len(rets)
    wins = int(np.sum(rets > 0))
    win_r = wins / n * 100.0
    w_lo = wilson_lower(wins, n)
    avg_r = float(np.mean(rets))
    g_sum = float(np.sum(rets[rets > 0]))
    l_sum = float(abs(np.sum(rets[rets <= 0])))
    pf = g_sum / max(l_sum, 1e-6)
    big5 = float(np.mean(rets >= 5.0) * 100.0)
    deep4 = float(np.mean(rets <= -4.0) * 100.0)

    train_r = [r[7] for r in rows if r[4] <= "2023"]
    blind_r = [r[7] for r in rows if r[4] >= "2024"]
    bear_r = [r[7] for r in rows if r[4] in ("2022", "2023")]
    tr_avg = float(np.mean(train_r)) if train_r else 0.0
    bl_avg = float(np.mean(blind_r)) if blind_r else 0.0
    br_avg = float(np.mean(bear_r)) if bear_r else 0.0

    by_day = {}
    for r in rows:
        by_day.setdefault(r[3], []).append(r)
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    yr_eq = {}
    pos_yrs = 0
    for d in sorted(by_day.keys()):
        day_cands = sorted(by_day[d], key=lambda x: x[6], reverse=True)[:max_slots]
        day_pnl = sum((c[7] / 100.0) * (1.0 / max_slots) for c in day_cands)
        eq *= (1.0 + day_pnl)
        peak = max(peak, eq)
        dd = (eq - peak) / peak * 100.0
        max_dd = min(max_dd, dd)
        yr = d[:4]
        yr_eq.setdefault(yr, []).append(day_pnl)
    yr_ret = {}
    for yr, arr in sorted(yr_eq.items()):
        ye = 1.0
        for v in arr:
            ye *= (1.0 + v)
        yr_ret[yr] = round((ye - 1.0) * 100.0, 1)
        if yr_ret[yr] > 0:
            pos_yrs += 1
    tot_ret = (eq - 1.0) * 100.0
    yrs_cnt = max(len(yr_ret), 1)
    cagr = ((eq ** (1.0 / yrs_cnt)) - 1.0) * 100.0 if eq > 0 else -100.0
    calmar = cagr / max(abs(max_dd), 1.0)
    return {
        "n": n, "win": win_r, "w_lo": w_lo, "avg": avg_r, "pf": pf,
        "big5": big5, "deep4": deep4, "tr": tr_avg, "bl": bl_avg, "br": br_avg,
        "tot_ret": tot_ret, "max_dd": max_dd, "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{yrs_cnt}", "yr_ret": yr_ret,
    }


def main():
    t0 = time.time()
    print(f"🚀 启动 V32.1 临界潜伏池零水分全主板回测 (DAYS={DAYS}, WORKERS={WORKERS})...", flush=True)
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=DAYS)
    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=DAYS)

    sh_dates = sorted(idx_map.keys())
    sh_c = [float(idx_map[d][4]) for d in sh_dates]
    sh_bull = {}
    for k, d in enumerate(sh_dates):
        sh_bull[d] = True if k < 19 else (sh_c[k] >= sum(sh_c[k - 19:k + 1]) / 20.0)

    _, z1k_map = v98.get_peer_benchmark(50.0, days=DAYS)
    z_dates = sorted(z1k_map.keys())
    z_c = [float(z1k_map[d]) for d in z_dates]
    z1k_bull = {}
    for k, d in enumerate(z_dates):
        z1k_bull[d] = True if k < 19 else (z_c[k] >= sum(z_c[k - 19:k + 1]) / 20.0)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    valid_syms = []
    with ThreadPoolExecutor(max_workers=16) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            for sym, q in (res or {}).items():
                nm = str(q.get("name", "")).upper()
                if "ST" in nm or nm.startswith("S") or "退" in nm or q.get("is_loss"):
                    continue
                if float(q.get("close") or 0) >= 2.5:
                    valid_syms.append(sym)
    valid_syms = sorted(set(valid_syms))
    if MAX_STOCKS > 0:
        valid_syms = valid_syms[:MAX_STOCKS]
    print(f"✅ 有效非亏损沪深主板股：{len(valid_syms)} 只，开始多线程严格因果回测...", flush=True)

    all_recs = []
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(eval_stock_critical, sym, idx_map, sh_bull, z1k_bull): sym for sym in valid_syms}
        for fut in as_completed(futs):
            done_cnt += 1
            try:
                recs = fut.result()
                if recs:
                    all_recs.extend(recs)
            except Exception:
                pass
            if done_cnt % 250 == 0 or done_cnt == len(valid_syms):
                print(f"  进度 {done_cnt}/{len(valid_syms)} | 累计撮合样本 {len(all_recs)} 条 | 耗时 {time.time() - t0:.1f}s", flush=True)

    grouped = {}
    for r in all_recs:
        grouped.setdefault((r[0], r[1], r[2]), []).append(r)

    lines = []
    lines.append("=" * 126)
    lines.append("V32.1 临界潜伏池（Pre-Breakout Critical Pool）零水分全主板真实摩擦回测战报")
    lines.append(f"生成时间：{v98.get_bj_now().strftime('%Y-%m-%d %H:%M:%S')} | 扫描非亏损主板：{len(valid_syms)} 只 | 耗时：{time.time()-t0:.1f}s")
    lines.append(f"真实摩擦：正常{FRIC_NORMAL*100:.2f}% / 止损{FRIC_STOP*100:.2f}% / 点火追击额外+{CHASE_SLIP*100:.2f}% / 挂单穿价{DIP_PIERCE*100:.2f}% / 一字涨跌停锁死")
    lines.append("=" * 126)

    pools_order = ["C1_BASE_COIL", "C2_LIGHT_PRESS", "C3_ALIVE_GENE", "C4_PRE_QI_EDGE", "C5_PRO_MAINLINE"]
    entries_order = ["B1_BLIND_OPEN", "B2_IGNITE_15", "B3_IGNITE_20", "B4_DIP_12"]
    exits_order = ["X1_BITE35_2D", "X2_AUC20_B45", "X3_HALF35_DRG"]

    for xm in exits_order:
        lines.append(f"\n【卖法视图：{xm}】")
        lines.append(f"{'临界池配方':<16} | {'买法':<14} | {'笔数':>5} | {'胜率':>6} | {'W下界':>6} | {'均盈':>7} | {'PF':>5} | {'训均':>7} | {'盲均':>7} | {'熊均':>7} | {'3仓复利':>8} | {'回撤':>7} | {'卡玛':>5} | {'正年':>4}")
        lines.append("-" * 126)
        for pm in pools_order:
            for em in entries_order:
                st = summarize_combo(grouped.get((pm, em, xm), []))
                if not st:
                    continue
                lines.append(
                    f"{pm:<16} | {em:<14} | {st['n']:>5} | {st['win']:>5.1f}% | {st['w_lo']:>5.1f}% | "
                    f"{st['avg']:>+6.2f}% | {st['pf']:>5.2f} | {st['tr']:>+6.2f}% | {st['bl']:>+6.2f}% | {st['br']:>+6.2f}% | "
                    f"{st['tot_ret']:>+7.1f}% | {st['max_dd']:>6.1f}% | {st['calmar']:>5.2f} | {st['pos_yrs']:>4}"
                )

    ranked = []
    for k, arr in grouped.items():
        st = summarize_combo(arr)
        if st and st["n"] >= 60:
            ranked.append((k, st))
    ranked.sort(key=lambda x: (x[1]["pf"], x[1]["calmar"]), reverse=True)
    lines.append("\n" + "=" * 126)
    lines.append("🏆 自动裁决 Top 5 临界池组合（要求样本 >= 60 笔，按 PF 与卡玛排序）：")
    for idx, ((pm, em, xm), st) in enumerate(ranked[:5], 1):
        lines.append(
            f"  #{idx} {pm} × {em} × {xm} | {st['n']}笔 | 胜率{st['win']:.1f}%(W下{st['w_lo']:.1f}%) | "
            f"均盈{st['avg']:+.2f}% | PF={st['pf']:.2f} | 3仓复利{st['tot_ret']:+.1f}% | 回撤{st['max_dd']:.1f}% | 逐年={st['yr_ret']}"
        )
    if not ranked:
        lines.append("  （暂无样本 >= 60 笔的组合，请查看上方全表）")
    lines.append("=" * 126)

    report = "\n".join(lines)
    with open(REPORT_OUT, "w", encoding="utf-8") as fp:
        fp.write(report)
    print(report, flush=True)


if __name__ == "__main__":
    main()
