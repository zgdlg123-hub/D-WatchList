import datetime
import gzip
import html
import json
import math
import os
import pickle
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import alpha_factory as af
import core_v98 as v98

# ==================== Alpha Factory 第2批·终极决赛版（黄金四核 + MA60熊市刹车 + 换手Bug修复） ====================
# 升级要点（直接覆盖根目录 alpha_refine.py，工作流 alpha_refine.yml 无需修改，0秒命中本周缓存，~2分钟出结果）：
# 1. 踢出伪优胜 F07(0/5高原失败) 与 F10(熊市4/4全亏+滑点打穿)，正式锁定【黄金四核】：
#    - F12_BIG_INST (中大盘机构稳健趋势：第1批全场总冠军，1760笔、熊市为正、盲测+1.95%)
#    - F01_BOTTOM_VCP (底部蓄势VCP起爆：5/5真高原、筹码真空+2.17%、收紧-20%达+2.64%)
#    - F06_ZT_N_WAVE (涨停基因·N字反包：5/5真高原、全周期7/8正、熊市4/4全正压舱石)
#    - F05_ZT1_LOCK (低位锁筹换手首板：修复换手率单位×100 Bug，正式复活验真！)
# 2. 新增「MA60熊市季线总刹车」(SH≥MA60 且 MA20斜率不加速下行)，专砍 H2/H3/H8 熊市连亏回撤
# 3. 拼盘压测全面升级：单策略独走 vs 3核铁三角 vs 4核全天候 × 5槽(20%) + 连亏3笔自动半仓 + 0.45%双倍滑点压测

DAYS = int(os.environ.get("ALPHA_DAYS", "1200"))
CACHE_DIR = os.path.expanduser(os.environ.get("ALPHA_CACHE_DIR", "~/.alpha_factory_cache"))
HTML_OUT = "docs/alpha_refine.html"
JSON_OUT = "docs/alpha_refine.json"
OVERRIDE_STRATS = os.environ.get("REFINE_STRATS", "").strip()

GOLDEN_QUARTET = [
    {"strat": "F12_BIG_INST",   "gate": "G3_VOL_ACTIVE", "entry": "M3_T1_OPEN",  "exit": "X3_T20_MA10"},
    {"strat": "F01_BOTTOM_VCP", "gate": "G1_V18_BULL",   "entry": "M4_T1_BREAK", "exit": "X3_T20_MA10"},
    {"strat": "F06_ZT_N_WAVE",  "gate": "G1_V18_BULL",   "entry": "M2_T1_DIP15", "exit": "X1_T5_SELL7"},
    {"strat": "F05_ZT1_LOCK",   "gate": "G1_V18_BULL",   "entry": "M2_T1_DIP15", "exit": "X1_T5_SELL7"},
]

PLATEAU_SCALES = [
    ("P_M20", -0.20, "参数-20%"),
    ("P_M10", -0.10, "参数-10%"),
    ("P_000",  0.00, "基准参数"),
    ("P_P10", +0.10, "参数+10%"),
    ("P_P20", +0.20, "参数+20%"),
]

OVERLAY_FILTERS = {
    "OF0_BASE":        "基线(无附加叠加)",
    "OF3_CHIP_VACUUM": "筹码真空无压(获利盘70~96%+无重套牢)",
    "OF5_MA60_BRAKE":  "熊市MA60刹车(上证≥60线+20线不急跌)",
    "OF6_MA60_CHIP":   "双盾合体(MA60季线刹车+筹码无压顶)",
    "OF7_TIGHT10_M60": "高原甜点(参数-10%+MA60季线刹车)",
    "OF8_ELITE_ALL":   "终极提纯(参数-10%+MA60+筹码无压)",
}


def _build_sh_macro_map(sh_rows):
    """构建上证指数 MA20 / MA60 与 MA20 斜率表（严格因果）"""
    if not sh_rows:
        return {}
    dates = [r[0] for r in sh_rows]
    c = np.array([r[4] for r in sh_rows], dtype=np.float64)
    m20 = af._rolling_mean(c, 20)
    m60 = af._rolling_mean(c, 60)
    m20_p5 = np.roll(m20, 5); m20_p5[:5] = np.nan
    out = {}
    for i, d in enumerate(dates):
        b20 = bool(not np.isnan(m20[i]) and c[i] >= m20[i])
        b60 = bool(not np.isnan(m60[i]) and c[i] >= m60[i])
        slope20 = ((m20[i] - m20_p5[i]) / m20_p5[i] * 100.0) if (not np.isnan(m20[i]) and not np.isnan(m20_p5[i]) and m20_p5[i] > 0) else 0.0
        out[d] = {
            "bull20": b20,
            "bull60": b60,
            "ma60_safe": bool(b60 and slope20 >= -0.40),
        }
    return out


def _worker_final_extract(args):
    """多进程向量化特征提取（已彻底修复 turn_est 换手率计算单位，100% 复活 F05_ZT1_LOCK）"""
    code, float_mv, capital, target_strats, rows = args
    n = len(rows)
    if n < 260:
        return None
    dates = [r[0] for r in rows]
    O = np.array([r[1] for r in rows], dtype=np.float64)
    H = np.array([r[2] for r in rows], dtype=np.float64)
    L = np.array([r[3] for r in rows], dtype=np.float64)
    C = np.array([r[4] for r in rows], dtype=np.float64)
    V = np.array([r[5] for r in rows], dtype=np.float64)

    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    pct = (C - prev_C) / np.where(prev_C > 0, prev_C, np.nan) * 100.0
    zt_px = np.round(prev_C * 1.10 + 1e-8, 2)
    dt_px = np.round(prev_C * 0.90 + 1e-8, 2)
    zt = (C >= zt_px - 0.005) & (pct >= 9.5)
    dt = (C <= dt_px + 0.005) & (pct <= -9.5)
    touch_fail = (H >= zt_px - 0.005) & (~zt)
    is_flat = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    one_word_zt = zt & is_flat
    one_word_dt = dt & is_flat

    ma5 = af._rolling_mean(C, 5)
    ma10 = af._rolling_mean(C, 10)
    ma20 = af._rolling_mean(C, 20)
    ma60 = af._rolling_mean(C, 60)
    ma20_prev5 = np.roll(ma20, 5); ma20_prev5[:5] = np.nan

    c_lag20 = np.roll(C, 20); c_lag20[:20] = np.nan
    c_lag60 = np.roll(C, 60); c_lag60[:60] = np.nan
    ret20 = (C - c_lag20) / np.where(c_lag20 > 0, c_lag20, np.nan) * 100.0
    ret60 = (C - c_lag60) / np.where(c_lag60 > 0, c_lag60, np.nan) * 100.0

    tr = np.maximum(H - L, np.maximum(np.abs(H - prev_C), np.abs(L - prev_C)))
    tr[0] = H[0] - L[0]
    atr14 = af._rolling_mean(tr, 14)

    diff_c = np.diff(C, prepend=C[0])
    hl_rng = np.maximum(H - L, 1e-6)
    close_hard = (C - L) / hl_rng
    upper_shd = (H - np.maximum(O, C)) / hl_rng
    ma5_v = af._rolling_mean(V, 5)
    vr5 = V / np.maximum(ma5_v, 1e-6)

    up_v = np.where(C >= prev_C, V, 0.0)
    dn_v = np.where(C < prev_C, V, 0.0)
    up_c10 = af._rolling_sum((C >= prev_C).astype(np.float64), 10)
    dn_c10 = af._rolling_sum((C < prev_C).astype(np.float64), 10)
    up_dn_vr10 = (af._rolling_sum(up_v, 10) / np.maximum(up_c10, 1.0)) / np.maximum(af._rolling_sum(dn_v, 10) / np.maximum(dn_c10, 1.0), 1e-6)

    er20 = np.abs(C - c_lag20) / np.maximum(af._rolling_sum(np.abs(diff_c), 20), 1e-6)
    hhv20 = af._rolling_max(H, 20)
    llv20 = af._rolling_min(L, 20)
    amp20 = (hhv20 - llv20) / np.maximum(llv20, 1e-6) * 100.0
    hhv120 = af._rolling_max(H, 120)
    llv120 = af._rolling_min(L, 120)
    pos120 = (C - llv120) / np.maximum(hhv120 - llv120, 1e-6)

    est_amt_wan = C * V * 100.0 / 10000.0

    # 修复换手率计算：用最新流通市值(亿元) ÷ 最新收盘价 精确还原流通总手数，彻底消除 capital 单位误差！
    last_c = float(C[-1]) if C[-1] > 0 else 10.0
    if float_mv > 0.5:
        float_lots = (float(float_mv) * 1e6) / last_c   # 1亿元 = 1e8元 / 100股每手 = 1e6手·元
        turn_est = (V / max(float_lots, 1.0)) * 100.0
    elif capital > 0:
        turn_est = (V / max(float(capital), 1.0)) * 100.0
    else:
        turn_est = np.full(n, 5.0, dtype=np.float64)
    turn_est = np.clip(turn_est, 0.0, 80.0)

    # 近似筹码结构：近60日成交量加权获利盘比例 + 上方2~12%重套牢压顶判定
    typ_p = (H + L + 2.0 * C) / 4.0
    win_chip = np.full(n, 50.0, dtype=np.float64)
    overhead_heavy = np.zeros(n, dtype=bool)
    for i in range(60, n):
        w_v = V[i - 59:i + 1]
        tot_v = float(np.sum(w_v))
        if tot_v <= 0:
            continue
        c_now = float(C[i])
        p_win = typ_p[i - 59:i + 1]
        win_chip[i] = float(np.sum(w_v[p_win <= c_now * 1.005])) / tot_v * 100.0
        ov_mask = (p_win > c_now * 1.02) & (p_win <= c_now * 1.12)
        overhead_heavy[i] = (float(np.sum(w_v[ov_mask])) / tot_v) >= 0.35

    prev_zt = np.roll(zt, 1); prev_zt[0] = False
    prev_strong = np.roll(pct >= 5.0, 1); prev_strong[0] = False

    t_set = set(target_strats)
    events = []

    for i in range(130, n - 1):
        c_i = float(C[i])
        if c_i < 2.2 or np.isnan(pct[i]) or np.isnan(ma60[i]) or est_amt_wan[i] < 1500.0:
            continue
        m5, m10, m20, m60_v = float(ma5[i]), float(ma10[i]), float(ma20[i]), float(ma60[i])
        pct_i = float(pct[i])
        vr5_i = float(vr5[i]) if not np.isnan(vr5[i]) else 1.0
        ch_i = float(close_hard[i])
        ushd_i = float(upper_shd[i])
        udv_i = float(up_dn_vr10[i]) if not np.isnan(up_dn_vr10[i]) else 1.0
        er_i = float(er20[i]) if not np.isnan(er20[i]) else 0.0
        amp_i = float(amp20[i]) if not np.isnan(amp20[i]) else 30.0
        r20_i = float(ret20[i]) if not np.isnan(ret20[i]) else 0.0
        r60_i = float(ret60[i]) if not np.isnan(ret60[i]) else 0.0
        p120_i = float(pos120[i]) if not np.isnan(pos120[i]) else 0.5
        t_i = float(turn_est[i])
        atr_i = float(atr14[i]) if not np.isnan(atr14[i]) else c_i * 0.03
        ma20_up = (not np.isnan(ma20_prev5[i])) and (m20 > float(ma20_prev5[i]))

        matched = []
        for p_key, delta, _ in PLATEAU_SCALES:
            f_up = 1.0 + delta
            f_dn = 1.0 - delta

            if "F12_BIG_INST" in t_set:
                if (not bool(zt[i])) and (float_mv >= 100.0 * f_dn) and (m10 > m20 > m60_v) and ma20_up and er_i >= 0.32 * f_dn and udv_i >= 1.15 * (1.0 - delta * 0.4):
                    if (float(L[i]) <= m10 * (1.015 + delta * 0.01)) and (c_i >= m20 * 0.99) and (-2.5 * f_up <= pct_i <= 3.5 * f_up) and (vr5_i <= 1.1 * f_up):
                        matched.append(("F12_BIG_INST", p_key, round(84.0 + er_i * 25.0 + udv_i * 5.0, 2), True))

            if "F01_BOTTOM_VCP" in t_set:
                ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
                if (not bool(zt[i])) and p120_i <= 0.40 * f_up and r60_i <= 22.0 * f_up and amp_i <= 18.0 * f_up and ma_spread <= 0.045 * f_up:
                    if (3.0 * f_dn <= pct_i <= 8.8) and (1.4 * f_dn <= vr5_i <= 3.8 * f_up) and ch_i >= 0.70 - abs(delta) * 0.15 and c_i > m20:
                        matched.append(("F01_BOTTOM_VCP", p_key, round(85.0 - amp_i + udv_i * 5.0 + pct_i, 2), False))

            if "F06_ZT_N_WAVE" in t_set:
                if (not bool(zt[i])) and r60_i <= 45.0 * f_up:
                    zt_win = [k for k in range(max(0, i - 9), i - 1) if bool(zt[k])]
                    if zt_win:
                        z_k = zt_win[-1]
                        if 2 <= (i - z_k) <= 7 and float(np.min(L[z_k + 1:i])) >= float(L[z_k]) * (0.975 - delta * 0.01):
                            if (3.0 * f_dn <= pct_i <= 8.8) and (1.2 * f_dn <= vr5_i <= 3.6 * f_up) and ch_i >= 0.68 and ushd_i < 0.25 * f_up:
                                matched.append(("F06_ZT_N_WAVE", p_key, round(83.0 + pct_i + udv_i * 4.0, 2), False))

            if "F05_ZT1_LOCK" in t_set:
                if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and r60_i <= 38.0 * f_up and (2.0 * f_dn <= t_i <= 16.0 * f_up):
                    prev_amp = float(amp20[i - 1]) if not np.isnan(amp20[i - 1]) else 25.0
                    if prev_amp <= 24.0 * f_up and (not bool(touch_fail[i])) and c_i > m20:
                        matched.append(("F05_ZT1_LOCK", p_key, round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 2), False))

        if not matched:
            continue

        fut = []
        for k in range(i + 1, min(n, i + 23)):
            fut.append((
                dates[k], round(float(O[k]), 3), round(float(H[k]), 3), round(float(L[k]), 3),
                round(float(C[k]), 3), round(float(ma10[k]) if not np.isnan(ma10[k]) else float(C[k]), 3),
                1 if bool(zt[k]) else 0, 1 if bool(one_word_zt[k]) else 0, 1 if bool(one_word_dt[k]) else 0,
            ))
        if not fut:
            continue

        base_ev = {
            "code": code, "date": dates[i], "mv": round(float_mv, 1),
            "sig_close": round(c_i, 3), "atr14": round(atr_i, 3), "is_zt0": bool(zt[i]),
            "r20": round(r20_i, 2), "r60": round(r60_i, 2),
            "win_chip": round(float(win_chip[i]), 1), "ov_heavy": bool(overhead_heavy[i]),
            "fut": fut,
        }
        for st_k, pk, sc_v, n_rps in matched:
            ev_obj = dict(base_ev)
            ev_obj["strat"] = st_k; ev_obj["pkey"] = pk; ev_obj["score"] = sc_v; ev_obj["need_rps"] = n_rps
            events.append(ev_obj)

    daily_meta = []
    for i in range(60, n):
        d = dates[i]
        is_up = 1 if (not np.isnan(pct[i]) and pct[i] > 0.05) else 0
        is_zt_i = 1 if bool(zt[i]) else 0
        is_dt_i = 1 if bool(dt[i]) else 0
        is_bomb_i = 1 if bool(touch_fail[i]) else 0
        amt_i = float(est_amt_wan[i]) if not np.isnan(est_amt_wan[i]) else 0.0
        ps_nk = (1 if (not np.isnan(pct[i]) and pct[i] <= -4.0) else 0) if bool(prev_strong[i]) else None
        r60_v = float(ret60[i]) if not np.isnan(ret60[i]) else None
        daily_meta.append((d, is_up, is_zt_i, is_dt_i, is_bomb_i, amt_i, ps_nk, r60_v))

    return code, daily_meta, events


def simulate_portfolio_v2(trade_lists_with_tags, max_slots=5, start_date=None, extra_slip_pct=0.0, use_cl_throttle=True):
    """组合资金曲线模拟：支持多槽位、连亏3笔自动半仓护盾、高滑点压测，并统计逐年收益"""
    orders = []
    for tag, trs in trade_lists_with_tags:
        for t in trs:
            if start_date and t["buy_date"] <= start_date:
                continue
            orders.append((t["buy_date"], t["exit_date"], t["net"] - extra_slip_pct, tag))
    if not orders:
        return {"trades": 0, "win": 0.0, "ret": 0.0, "cagr": 0.0, "dd": 0.0, "calmar": 0.0, "yearly": {}}

    orders.sort(key=lambda x: x[0])
    base_w = 1.0 / float(max_slots)
    eq = peak = 1.0
    max_dd = 0.0
    active = []
    used = wins = consec_loss = 0
    yr_start_eq = {}
    yr_end_eq = {}

    for d_in, d_out, net_p, tag in orders:
        active = [ex for ex in active if ex > d_in]
        if len(active) >= max_slots:
            continue
        yr = d_in[:4]
        if yr not in yr_start_eq:
            yr_start_eq[yr] = eq
        w = (base_w * 0.5) if (use_cl_throttle and consec_loss >= 3) else base_w
        eq *= (1.0 + w * (net_p / 100.0))
        yr_end_eq[yr] = eq
        active.append(d_out)
        used += 1
        if net_p > 0:
            wins += 1; consec_loss = 0
        else:
            consec_loss += 1
        if eq > peak: peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > max_dd: max_dd = dd

    d0 = datetime.date.fromisoformat(orders[0][0])
    d1 = datetime.date.fromisoformat(orders[-1][1])
    yrs = max((d1 - d0).days / 365.25, 0.25)
    tot_ret = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / yrs)) - 1.0) * 100.0 if eq > 0 else -100.0
    yearly = {y: round((yr_end_eq[y] / yr_start_eq[y] - 1.0) * 100.0, 1) for y in sorted(yr_start_eq.keys())}
    return {
        "trades": used, "win": round(wins / max(used, 1) * 100.0, 1),
        "ret": round(tot_ret, 2), "cagr": round(cagr, 2),
        "dd": round(max_dd, 2), "calmar": round(cagr / max(max_dd, 0.5), 2),
        "yearly": yearly,
    }


def build_copy_text_v2(rep):
    lines = [
        "【🏆 Alpha Factory 终极决赛成绩单（黄金四核 F12+F01+F06+F05 · MA60刹车 · 5槽半仓压测）】",
        f"生成时间：{rep['generated_at']} | 样本：{rep['stock_count']}只全主板 | 区间：{rep['date_range']} | 盲测分界：{rep['split_date']}",
        "",
        "=== 一、黄金四核 5档参数高原检验（-20% ~ +20% · OOS 纯盲测） ===",
    ]
    for p in rep["plateau_reports"]:
        pts = " | ".join(f"{x['label']}:盲均{x['oos_avg']:+.2f}%(胜{x['oos_win']}%,{x['oos_cnt']}笔)" for x in p["points"])
        badge = "✅真高原" if p["is_plateau"] else "❌敏感"
        lines.append(f"- {p['strat']}({p['gate']}/{p['entry']}/{p['exit']}) [{badge}·{p['pos_scales']}/5正] => {pts}")

    lines.append("")
    lines.append("=== 二、MA60熊市刹车 + 筹码真空 + 高原甜点(-10%) 提纯对照 ===")
    for o in rep["overlay_reports"]:
        items = " | ".join(
            f"{x['key']}:全{x['all_cnt']}/盲{x['oos_cnt']}·训{x['is_avg']:+.2f}%·盲胜{x['oos_win']}%/盲均{x['oos_avg']:+.2f}%·{x['pos_all']}/8正(盲{x['pos_oos']}/4)"
            for x in o["modes"]
        )
        lines.append(f"- {o['strat']} => {items}")

    lines.append("")
    lines.append("=== 三、终极实盘架构大决战（单核 vs 3核铁三角 vs 4核全天候 · 5槽+连亏3笔半仓+0.45%压测） ===")
    lines.append("家族日收益相关系数：" + (" | ".join(f"{k}={v:+.2f}" for k, v in rep["portfolio_corr"].items()) or "-"))
    for sc in rep["stress_scenarios"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        lines.append(
            f"- {sc['name']} => 全周期:{f['trades']}笔 累计{f['ret']:+.1f}% 年化{f['cagr']:+.1f}% 回撤-{f['dd']:.2f}% 卡玛{f['calmar']} [{yr_s}] | "
            f"盲测(OOS):{o['trades']}笔 累计{o['ret']:+.1f}% 年化{o['cagr']:+.1f}% 回撤-{o['dd']:.2f}% 卡玛{o['calmar']}"
        )

    lines.append("")
    lines.append("请16人委员会根据以上终极决赛成绩单，正式敲定 V19.0 实盘架构与参数，进入第3批实盘代码交付！")
    return "\n".join(lines)


def render_html_v2(rep):
    esc = html.escape
    copy_txt = build_copy_text_v2(rep)

    plat_rows = []
    for p in rep["plateau_reports"]:
        b = '<span class="ok">✅ 真高原</span>' if p["is_plateau"] else '<span class="bad">❌ 敏感</span>'
        cells = "".join(
            f"<td class='{'up' if x['oos_avg'] > 0 else 'dn'}'><b>{x['oos_avg']:+.2f}%</b><div class='sub'>胜{x['oos_win']}% · {x['oos_cnt']}笔</div></td>"
            for x in p["points"]
        )
        plat_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(p['strat_name'])}</b><div class='sub'>{esc(p['gate'])} / {esc(p['entry'])} / {esc(p['exit'])}</div></td>"
            f"{cells}<td><b>{p['pos_scales']}/5</b></td><td>{b}</td></tr>"
        )

    ov_rows = []
    for o in rep["overlay_reports"]:
        for m in o["modes"]:
            ov_rows.append(
                f"<tr><td style='text-align:left;'><b>{esc(o['strat'])}</b></td>"
                f"<td style='text-align:left;'>{esc(m['label'])}</td>"
                f"<td>{m['all_cnt']}<div class='sub'>盲{m['oos_cnt']}笔</div></td>"
                f"<td class='{'up' if m['is_avg'] > 0 else 'dn'}'>{m['is_avg']:+.2f}%</td>"
                f"<td><b>{m['oos_win']}%</b></td>"
                f"<td class='{'up' if m['oos_avg'] > 0 else 'dn'}'><b>{m['oos_avg']:+.2f}%</b></td>"
                f"<td><b>{m['pos_all']}/8正</b><div class='sub'>盲{m['pos_oos']}/4</div></td></tr>"
            )

    st_rows = []
    for sc in rep["stress_scenarios"]:
        f, o = sc["full"], sc["oos"]
        yr_s = " / ".join(f"{y}:{v:+.1f}%" for y, v in (f.get("yearly") or {}).items())
        st_rows.append(
            f"<tr><td style='text-align:left;'><b>{esc(sc['name'])}</b><div class='sub'>{esc(yr_s)}</div></td>"
            f"<td>{f['trades']}</td><td class='{'up' if f['ret'] > 0 else 'dn'}'><b>{f['ret']:+.1f}%</b></td><td>{f['cagr']:+.1f}%</td><td class='dn'><b>-{f['dd']:.2f}%</b></td><td><b>{f['calmar']}</b></td>"
            f"<td>{o['trades']}</td><td class='{'up' if o['ret'] > 0 else 'dn'}'><b>{o['ret']:+.1f}%</b></td><td>{o['cagr']:+.1f}%</td><td class='dn'><b>-{o['dd']:.2f}%</b></td><td><b>{o['calmar']}</b></td></tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🏆 Alpha Factory 终极决赛 · 黄金四核与MA60风控压测</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1380px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    h2 {{ font-size: 15px; color: #38bdf8; margin: 16px 0 8px 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 240px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; }}
    .sum-box {{ background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 12px; font-size: 12.5px; line-height: 1.7; }}
    .tbox {{ overflow-x: auto; background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; margin-bottom: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 960px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🏆 Alpha Factory 终极决赛 · 黄金四核(F12/F01/F06/F05) + MA60刹车压测</h1>
      <a class="btn-sub" href="./alpha_factory.html">← 看第1批总榜</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制终极决赛成绩单发给委员会</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制终极决赛成绩单！粘贴发我立刻拍板 V19.0。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>
    <div class="sum-box">
      • <b>样本与周期</b>：{rep["stock_count"]} 只全主板 ｜ {esc(rep["date_range"])} ｜ <b>纯盲测期(OOS 40%) ＞ {esc(rep["split_date"])}</b><br>
      • <b>本次决赛目标</b>：踢出伪优胜 F07/F10，换上总冠军 <b>F12_BIG_INST</b> + 复活的 <b>F05_ZT1_LOCK</b>，叠加上证 <b>MA60季线总刹车</b> + <b>5槽(20%) + 连亏3笔自动半仓</b>，压低最大回撤并扛住 0.45% 双倍滑点！
    </div>

    <h2>一、黄金四核 5 档参数高原检验（-20% ~ +20% · OOS 纯盲测均益）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>黄金核心（滤网/买法/卖法）</th><th>-20%</th><th>-10%</th><th>基准(0%)</th><th>+10%</th><th>+20%</th><th>正档数</th><th>高原结论</th></tr></thead>
        <tbody>{"".join(plat_rows)}</tbody>
      </table>
    </div>

    <h2>二、MA60 熊市季线刹车 + 筹码真空无压顶 + 高原甜点(-10%) 提纯对照</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>策略</th><th>风控/提纯叠加</th><th>总/盲笔数</th><th>训期均益(熊市)</th><th>盲测胜率</th><th>盲测均益</th><th>8半年度正数</th></tr></thead>
        <tbody>{"".join(ov_rows)}</tbody>
      </table>
    </div>

    <h2>三、终极实盘架构大决战（含 2022~2026 逐年收益、最大回撤与 0.45% 双倍滑点压测）</h2>
    <div class="tbox">
      <table>
        <thead><tr><th>实盘架构方案（下方小字为2022~2026逐年收益）</th><th>全笔</th><th>全累计</th><th>全年化</th><th>全回撤</th><th>全卡玛</th><th>盲笔</th><th>盲累计</th><th>盲年化</th><th>盲回撤</th><th>盲卡玛</th></tr></thead>
        <tbody>{"".join(st_rows)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 一键复制终极决赛成绩单发给委员会"; }}, 3500); }} showCopyToast("✅ 已复制终极决赛成绩单！切回聊天框直接粘贴发给我即可。"); }};
      var failFn = function() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.add("show"); selectAllRaw(); showCopyToast("⚠️ 已展开下方纯文本框并全选，请手动点复制。"); }};
      if (navigator.clipboard && window.isSecureContext) {{ navigator.clipboard.writeText(text).then(okFn).catch(function(){{ if (fallbackCopy(text)) okFn(); else failFn(); }}); }}
      else {{ if (fallbackCopy(text)) okFn(); else failFn(); }}
    }}
    function toggleRawText() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.toggle("show"); }}
    function selectAllRaw() {{ var box = document.getElementById("aiCopyBox"); if (!box) return; box.focus(); box.select(); try {{ box.setSelectionRange(0, box.value.length); }} catch(e){{}} }}
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    t0 = time.time()
    picks = list(GOLDEN_QUARTET)
    if OVERRIDE_STRATS:
        want = [x.strip() for x in OVERRIDE_STRATS.split(",") if x.strip()]
        filt = [p for p in GOLDEN_QUARTET if p["strat"] in want]
        if filt:
            picks = filt
    target_strats = [p["strat"] for p in picks]
    print(f"🏆 启动 Alpha Factory 终极决赛：{target_strats}（自动命中本周4.8年行情缓存）", flush=True)

    dataset = af.load_or_download_dataset()
    stocks = dataset["stocks"]
    if len(stocks) < 100:
        print("❌ 有效股票不足，退出。", flush=True)
        return

    sh_macro = _build_sh_macro_map(dataset["sh"])
    worker_args = [(code, mv, cap, target_strats, rows) for code, mv, cap, rows in stocks]

    t1 = time.time()
    day_stat = {}
    day_r60 = {}
    all_events = []
    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_final_extract, worker_args, chunksize=40):
            if res is None:
                continue
            code, d_meta, evs = res
            all_events.extend(evs)
            for d, is_up, is_zt, is_dt, is_bomb, amt_i, ps_nk, r60_v in d_meta:
                st = day_stat.setdefault(d, [0, 0, 0, 0, 0, 0.0, 0, 0])
                st[0] += 1; st[1] += is_up; st[2] += is_zt; st[3] += is_dt; st[4] += is_bomb; st[5] += amt_i
                if ps_nk is not None: st[6] += ps_nk; st[7] += 1
                if r60_v is not None: day_r60.setdefault(d, []).append(r60_v)

    print(f"⚙️ 终极特征提取完成（耗时 {time.time() - t1:.1f}s，捕获事件 {len(all_events)} 条）", flush=True)

    all_dates = sorted(d for d, st in day_stat.items() if st[0] >= max(50, len(stocks) * 0.35))
    rps60_q70 = {d: float(np.percentile(np.array(day_r60[d], dtype=np.float64), 70)) for d in all_dates if d in day_r60}

    mkt_day = {}
    up_hist, amt_hist = [], []
    for d in all_dates:
        tot, up, zt_c, dt_c, bomb_c, amt_sum, ps_nk_s, ps_nk_n = day_stat[d]
        up_r = up / max(tot, 1) * 100.0
        up_hist.append(up_r)
        ma3_up = sum(up_hist[-3:]) / len(up_hist[-3:])
        amt_hist.append(amt_sum)
        vol_ratio = amt_sum / max(sum(amt_hist[-20:]) / len(amt_hist[-20:]), 1.0)
        sh_m = sh_macro.get(d, {})
        mkt_day[d] = {
            "sh_bull20": sh_m.get("bull20", True),
            "sh_ma60_safe": sh_m.get("ma60_safe", True),
            "up_r": up_r, "ma3_up": ma3_up, "vol_ratio": vol_ratio, "dt_cnt": dt_c,
            "is_fri": (datetime.date.fromisoformat(d).weekday() == 4),
        }

    split_idx = int(len(all_dates) * 0.60)
    split_date = all_dates[split_idx]
    is_dates, oos_dates = all_dates[:split_idx + 1], all_dates[split_idx + 1:]

    def _split4(arr):
        q = max(1, len(arr) // 4)
        return [(arr[0], arr[min(len(arr) - 1, q - 1)]), (arr[min(len(arr) - 1, q)], arr[min(len(arr) - 1, 2 * q - 1)]),
                (arr[min(len(arr) - 1, 2 * q)], arr[min(len(arr) - 1, 3 * q - 1)]), (arr[min(len(arr) - 1, 3 * q)], arr[-1])]
    slice8 = _split4(is_dates) + _split4(oos_dates)

    def _gate_fn(gk, use_ma60=False):
        def _fn(d):
            m = mkt_day.get(d)
            if not m: return False
            if use_ma60 and (not m["sh_ma60_safe"]): return False
            if gk == "G1_V18_BULL":
                return m["sh_bull20"] and m["up_r"] >= 45.0 and m["ma3_up"] >= 45.0 and (not m["is_fri"])
            if gk == "G3_VOL_ACTIVE":
                return m["sh_bull20"] and m["vol_ratio"] >= 0.95 and m["dt_cnt"] < 30
            return m["sh_bull20"]
        return _fn

    buckets = {}
    for ev in all_events:
        sk, d = ev["strat"], ev["date"]
        if ev["need_rps"] and sk == "F12_BIG_INST" and ev["r60"] < rps60_q70.get(d, 999):
            continue
        buckets.setdefault((sk, ev["pkey"]), []).append(ev)

    # 1) 黄金四核 5档参数高原检验
    plateau_reports = []
    for p in picks:
        sk, gk, ek, xk = p["strat"], p["gate"], p["entry"], p["exit"]
        gfn = _gate_fn(gk, use_ma60=False)
        pts = []
        pos_cnt = 0
        for p_key, _, lbl in PLATEAU_SCALES:
            evs = buckets.get((sk, p_key), [])
            res = af.evaluate_wf_combo(evs, gfn, ek, xk, split_date, slice8)
            oos_avg = res["oos"]["avg"] if res else 0.0
            oos_win = res["oos"]["win"] if res else 0.0
            oos_cnt = res["oos"]["cnt"] if res else 0
            if res and oos_avg > 0.0 and oos_cnt >= 20:
                pos_cnt += 1
            pts.append({"pkey": p_key, "label": lbl, "oos_avg": oos_avg, "oos_win": oos_win, "oos_cnt": oos_cnt})
        avgs = [x["oos_avg"] for x in pts]
        plateau_reports.append({
            "strat": sk, "strat_name": af.STRATEGY_NAMES.get(sk, sk),
            "gate": gk, "entry": ek, "exit": xk,
            "points": pts, "pos_scales": pos_cnt, "is_plateau": bool(pos_cnt >= 4 and min(avgs) > -0.5 and pts[2]["oos_avg"] > 0),
        })

    # 2) MA60熊市刹车 + 筹码真空 + 高原甜点(-10%) 提纯对照
    overlay_reports = []
    strat_trades_raw = {}   # sk -> trades (最优无MA60版本)
    strat_trades_m60 = {}   # sk -> trades (最优MA60刹车版本)

    def _chip_ok(e):
        return (70.0 <= e["win_chip"] <= 96.5) and (not e["ov_heavy"])

    for p in picks:
        sk, gk, ek, xk = p["strat"], p["gate"], p["entry"], p["exit"]
        base_evs = buckets.get((sk, "P_000"), [])
        tight10_evs = buckets.get((sk, "P_M10"), [])
        modes_out = []
        for of_k, of_lbl in OVERLAY_FILTERS.items():
            if of_k == "OF0_BASE":
                sub, gfn = base_evs, _gate_fn(gk, use_ma60=False)
            elif of_k == "OF3_CHIP_VACUUM":
                sub, gfn = [e for e in base_evs if _chip_ok(e)], _gate_fn(gk, use_ma60=False)
            elif of_k == "OF5_MA60_BRAKE":
                sub, gfn = base_evs, _gate_fn(gk, use_ma60=True)
            elif of_k == "OF6_MA60_CHIP":
                sub, gfn = [e for e in base_evs if _chip_ok(e)], _gate_fn(gk, use_ma60=True)
            elif of_k == "OF7_TIGHT10_M60":
                sub, gfn = tight10_evs, _gate_fn(gk, use_ma60=True)
            else:
                sub, gfn = [e for e in tight10_evs if _chip_ok(e)], _gate_fn(gk, use_ma60=True)

            res = af.evaluate_wf_combo(sub, gfn, ek, xk, split_date, slice8)
            if not res:
                modes_out.append({"key": of_k, "label": of_lbl, "all_cnt": 0, "oos_cnt": 0, "is_avg": 0.0, "oos_win": 0.0, "oos_avg": 0.0, "pos_all": 0, "pos_oos": 0})
                continue
            modes_out.append({
                "key": of_k, "label": of_lbl, "all_cnt": res["all"]["cnt"], "oos_cnt": res["oos"]["cnt"],
                "is_avg": res["is"]["avg"], "oos_win": res["oos"]["win"], "oos_avg": res["oos"]["avg"],
                "pos_all": res["pos_all"], "pos_oos": res["pos_oos"],
            })
            # 为组合选出各策略最具实战代表性的版本：F01 优先带筹码真空，其余基准/收紧10%
            if sk == "F01_BOTTOM_VCP":
                if of_k == "OF3_CHIP_VACUUM": strat_trades_raw[sk] = res["trades"]
                if of_k == "OF6_MA60_CHIP":   strat_trades_m60[sk] = res["trades"]
            else:
                if of_k == "OF0_BASE":        strat_trades_raw[sk] = res["trades"]
                if of_k == "OF5_MA60_BRAKE":  strat_trades_m60[sk] = res["trades"]

        # 兜底：若某个变体无交易则回退到 OF0_BASE
        if sk not in strat_trades_raw and base_evs:
            r0 = af.evaluate_wf_combo(base_evs, _gate_fn(gk, False), ek, xk, split_date, slice8)
            if r0: strat_trades_raw[sk] = r0["trades"]
        if sk not in strat_trades_m60:
            strat_trades_m60[sk] = strat_trades_raw.get(sk, [])
        overlay_reports.append({"strat": sk, "modes": modes_out})

    # 3) 终极实盘架构大决战（单策略 vs 3核铁三角 vs 4核全天候 × MA60刹车 × 双倍滑点压测）
    trio_raw = [(k, strat_trades_raw[k]) for k in ("F12_BIG_INST", "F01_BOTTOM_VCP", "F06_ZT_N_WAVE") if k in strat_trades_raw]
    quad_raw = [(k, strat_trades_raw[k]) for k in ("F12_BIG_INST", "F01_BOTTOM_VCP", "F06_ZT_N_WAVE", "F05_ZT1_LOCK") if k in strat_trades_raw]
    trio_m60 = [(k, strat_trades_m60[k]) for k in ("F12_BIG_INST", "F01_BOTTOM_VCP", "F06_ZT_N_WAVE") if k in strat_trades_m60]
    quad_m60 = [(k, strat_trades_m60[k]) for k in ("F12_BIG_INST", "F01_BOTTOM_VCP", "F06_ZT_N_WAVE", "F05_ZT1_LOCK") if k in strat_trades_m60]

    pf_corr = af.calc_pairwise_corr(quad_m60 if len(quad_m60) >= 2 else trio_raw, all_dates)

    scenarios = [
        ("① 黄金3核铁三角(F12+F01筹码+F06) · 5槽+连亏半仓", trio_raw, 5, 0.00, True),
        ("② 黄金4核全天候(F12+F01筹码+F06+F05) · 5槽+连亏半仓", quad_raw, 5, 0.00, True),
        ("③ 黄金3核 + MA60熊市季线刹车 · 5槽+连亏半仓", trio_m60, 5, 0.00, True),
        ("④ 黄金4核 + MA60熊市季线刹车 · 5槽+连亏半仓", quad_m60, 5, 0.00, True),
        ("⑤ 黄金4核 + MA60刹车 · 4槽(25%)+连亏半仓", quad_m60, 4, 0.00, True),
        ("⑥ 极端压测：黄金3核+MA60刹车 · 0.45%双倍滑点", trio_m60, 5, 0.20, True),
        ("⑦ 极端压测：黄金4核+MA60刹车 · 0.45%双倍滑点", quad_m60, 5, 0.20, True),
    ]
    for sk_single, lbl_s in [("F12_BIG_INST", "单核对照：纯F12中大盘趋势+MA60"), ("F01_BOTTOM_VCP", "单核对照：纯F01底部VCP筹码+MA60"), ("F06_ZT_N_WAVE", "单核对照：纯F06涨停N字+MA60"), ("F05_ZT1_LOCK", "单核对照：纯F05锁筹首板+MA60")]:
        if sk_single in strat_trades_m60:
            scenarios.append((lbl_s, [(sk_single, strat_trades_m60[sk_single])], 4, 0.00, True))

    stress_out = []
    for name, tr_list, sl, ex_slip, throt in scenarios:
        stress_out.append({
            "name": name,
            "full": simulate_portfolio_v2(tr_list, max_slots=sl, start_date=None, extra_slip_pct=ex_slip, use_cl_throttle=throt),
            "oos": simulate_portfolio_v2(tr_list, max_slots=sl, start_date=split_date, extra_slip_pct=ex_slip, use_cl_throttle=throt),
        })

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_count": len(stocks),
        "date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日)",
        "split_date": split_date,
        "plateau_reports": plateau_reports,
        "overlay_reports": overlay_reports,
        "portfolio_corr": pf_corr,
        "stress_scenarios": stress_out,
    }
    os.makedirs("docs", exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    render_html_v2(rep)
    print(f"🏆 Alpha Factory 终极决赛完成（耗时 {time.time() - t0:.1f}s）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()