#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
V28.6 真·485万根6年全主板「1~2日超短快刀止盈 × 大牛股不卖飞分仓骑龙」终极实验室
================================================================================
【29人委员会 · 1/2/9号波段与游资 × 8号资金仓位 × 12/13号反过拟合 × 17号资金曲线 × 25号组合数学】
严格贯彻「先跑6年全主板大样本测试 → 确定超短快刀与大牛骑龙最优参数 → 再做最终全栈集成」铁律！

直击实盘两大核心诉求：
1) 平时做超短线（吃肉 <=10% 就跑，1~2 天快进快出高周转），测清 +3.5% / +4.5% / +5.5% / +7.0% 哪档止盈最赚；
2) 选股器偶尔抓出大牛股（10日内涨 >=15% 或连板妖股）时，用「卖半锁利保本 + 余半顺5日线/移动回撤骑龙」
   以及「T+1强留弱走自动识别」，做到普通票 1~2 天落袋、大牛股自动拿长不卖飞！

三大核心实验模块（100% 严格因果零未来函数 · 双边实扣 0.25% 滑点与税费）：
1) 【模块一 · 18 套「1~2日超短快刀 × 大牛分仓骑龙 × 情绪自适应」卖法全对决】
   覆盖 V28.5 升级后的四大核心池（S1A温和精锐 / S1B去死水正交启 / S3超短圣杯 / S2首板纯锁），
   同台对比胜率、Wilson下界、单笔均盈、平均持股天数、大赚>=5%/暴赚>=10%占比、训(21-23)/盲(24-26)/熊三段、
   3仓6年真实复利、最大回撤、卡玛比与 500 次日聚类置换检验 p_Perm！
2) 【模块二 · 大牛股（10日最高>=+15% 或 >=2连板）买前基因画像 & 防卖飞吃肉率体检】
   对比「大牛股」vs「普通股」在买前（近0~5%套牢、温和放量、市值、250日位置、情绪广度、09:25开盘）
   的分布差异（给出大牛识别加分依据），并精确量化 18 套卖法在大牛股上的实得收益与 >=10% / >=15% 捕捉率！
3) 【模块三 · 实战三核联合账户仿真（超短快刀 + 大牛骑龙组合仓位）】
   模拟真实 3 仓实盘账户同时运行升级版 S1A + S3 + S2 的逐年收益、最大回撤与卡玛比！

工程特性：100% 兼容现有 backtest_wide.yml 20路并发分片（--shard-idx / --shard-total / --merge），
--merge 阶段纯 Python 标准库零依赖，自动生成 docs/backtest_t1_6y_report.txt 与 docs/backtest_t1_6y_summary.txt！
================================================================================
"""

import argparse
import datetime
import glob
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

SHARD_DIR = "bt_wide_shards"
REPORT_OUT = "docs/backtest_t1_6y_report.txt"
SUMMARY_OUT = "docs/backtest_t1_6y_summary.txt"
ROUND_TRIP_COST_PCT = 0.25  # 双边滑点+印花税+佣金共 0.25%（零水分）
START_DATE = "2021-01-01"
TRAIN_END_DATE = "2023-12-31"
OOS_START_DATE = "2024-01-01"
BEAR_START = "2022-01-01"
BEAR_END = "2024-09-23"
KLINE_DAYS = 1680

FOCUS_CODES = ("002788", "002296")

EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]


def _fetch_focus_em_flow(sess, code):
    secid = f"{'1' if str(code).startswith(('6', '9')) else '0'}.{code}"
    for host in EM_HIS_HOSTS[:2]:
        try:
            r = sess.get(
                f"{host}/api/qt/stock/fflow/daykline/get",
                params={"lmt": 10, "klt": 101, "fields1": "f1,f2", "fields2": "f51,f52,f55,f56,f57,f60,f61", "secid": secid},
                timeout=4,
            )
            kl = ((r.json() or {}).get("data") or {}).get("klines") or []
            if kl:
                rows = []
                for ln in kl[-5:]:
                    ps = str(ln).split(",")
                    if len(ps) >= 7:
                        rows.append({
                            "d": ps[0][:10],
                            "main_wan": round(float(ps[1]) / 10000.0, 1),
                            "large_wan": round(float(ps[2]) / 10000.0, 1),
                            "super_wan": round(float(ps[3]) / 10000.0, 1),
                            "main_pct": round(float(ps[4]), 2),
                        })
                if rows:
                    m5_wan = round(sum(x["main_wan"] for x in rows), 1)
                    last = rows[-1]
                    return {"ok": True, "last_d": last["d"], "today_wan": last["main_wan"], "today_pct": last["main_pct"], "d5_wan": m5_wan, "days": rows}
        except Exception:
            continue
    return {"ok": False}


def _fetch_focus_5d_vwap(sess, sym):
    try:
        r = sess.get(f"https://web.ifzq.gtimg.cn/appstock/app/day/query?code={sym}", timeout=5)
        js = r.json() or {}
        node = ((js.get("data") or {}).get(sym) or {}).get("data") or []
        if node:
            last_d = node[-1]
            pts = last_d.get("data") or []
            if pts:
                sp = str(pts[-1]).split()
                if len(sp) >= 4:
                    px = float(sp[1])
                    cvol = float(sp[2])
                    camt = float(sp[3])
                    vw = (camt / (cvol * 100.0)) if (cvol > 0 and camt > 0) else px
                    dist = round((px - vw) / vw * 100.0, 2) if vw > 0 else 0.0
                    raw_d = str(last_d.get("date") or "")
                    d_fmt = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}" if len(raw_d) == 8 else raw_d
                    return {"ok": True, "date": d_fmt, "close": round(px, 2), "vwap": round(vw, 2), "dist_pct": dist}
    except Exception:
        pass
    return {"ok": False}


QQ_SEGMENTS = [
    ("2020-01-01", "2022-04-30"),
    ("2022-05-01", "2024-08-31"),
    ("2024-09-01", "2027-12-31"),
]

EXIT_18_SPECS = [
    ("u01_ovn_1d",           "超短1日 · T+1收盘全清隔夜落袋(-3.5%硬损/涨停延)"),
    ("u02_tp35_2d",          "2日快刀A · 冲+3.5%全卖 / -3.0%硬损 / 满2日收盘清(涨停延)"),
    ("u03_tp45_2d",          "2日快刀B · 冲+4.5%全卖 / -3.0%硬损 / 满2日收盘清(涨停延)"),
    ("u04_tp55_2d",          "2日快刀C · 冲+5.5%全卖 / -3.0%硬损 / 满2日收盘清(涨停延)"),
    ("u05_tp70_2d",          "2日快刀D · 冲+7.0%全卖 / -3.0%硬损 / 满2日收盘清(涨停延)"),
    ("u06_supres_4d",        "现行基准 · 4日撑压闭环(-3.0%损 / +3%保本 / 触压或+6%全卖)"),
    ("u07_half35_trail25",   "👑卖半骑龙A · +3.5%卖半保本 + 余半自高点回撤2.5%止盈(最长10日)"),
    ("u08_half45_trail30",   "👑卖半骑龙B · +4.5%卖半保本 + 余半自高点回撤3.0%止盈(最长10日)"),
    ("u09_half50_ma5",       "👑卖半骑龙C · +5.0%卖半保本 + 余半顺5日线不封顶(最长12日)"),
    ("u10_half50_bbi",       "👑卖半骑龙D · +5.0%卖半保本 + 余半顺BBI生命线不封顶(最长12日)"),
    ("u11_half60_ma5",       "👑卖半骑龙E · +6.0%卖半保本 + 余半顺5日线不封顶(最长12日)"),
    ("u12_dragon_switch_1d", "⚡强留弱走1号 · T+1涨停或大阳>=4.5%站5日线切骑龙(12日) / 余隔夜"),
    ("u13_dragon_switch_2d", "⚡强留弱走2号 · 2日内+5%卖半保本，出涨停/大阳>=5%切顺5日线(12日) / 余2日清"),
    ("u14_step_ultra",       "阶梯锁利 · +3%保本 / +5%锁3% / +8%锁6% / +12%锁9.5%(最长10日)"),
    ("u15_t1buf_half5_ma5",  "🛡️防假摔+卖半骑龙 · T+1宽-5%核(收-3.5%破BBI清) + +5%卖半顺5日线(12日)"),
    ("u16_t1buf_quick45_2d", "🛡️防假摔+2日快刀 · T+1宽-5%核(收-3.5%破BBI清) + 冲+4.5%全卖/2日清"),
    ("u17_emo_adaptive",     "🌡️情绪自适应 · 暖盘(广度>=45%)走+5%卖半顺5日线骑龙 / 震荡走2日+4.5%快刀"),
    ("u18_no_stop_ctrl",     "【反向对照】不设止损死扛10日对照"),
]


# ==============================================================================
# 第一部分：纯标准库统计、置换检验与账户仿真（--merge 零三方依赖）
# ==============================================================================

def wilson_lower_95(wins: int, n: int) -> float:
    if n <= 0:
        return 0.0
    z = 1.96
    p = wins / n
    denom = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    rad = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return max(0.0, (center - rad) / denom) * 100.0


def calc_stats_from_rets(rets):
    n = len(rets)
    if n == 0:
        return {
            "n": 0, "win": 0.0, "w_lo": 0.0, "avg": 0.0, "pf": 0.0,
            "big5": 0.0, "big10": 0.0, "deep_l": 0.0,
        }
    wins = sum(1 for r in rets if r > 0.0)
    gp = sum(r for r in rets if r > 0.0)
    gl = abs(sum(r for r in rets if r < 0.0))
    pf = (gp / gl) if gl > 1e-9 else (99.0 if gp > 0 else 0.0)
    return {
        "n": n,
        "win": round(wins / n * 100.0, 1),
        "w_lo": round(wilson_lower_95(wins, n), 1),
        "avg": round(sum(rets) / n, 2),
        "pf": round(min(pf, 99.0), 2),
        "big5": round(sum(1 for r in rets if r >= 5.0) / n * 100.0, 1),
        "big10": round(sum(1 for r in rets if r >= 10.0) / n * 100.0, 1),
        "deep_l": round(sum(1 for r in rets if r <= -4.5) / n * 100.0, 1),
    }


def paired_day_perm_p(items, cand_key, base_key, n_perm=500, seed=42):
    by_day = defaultdict(list)
    diffs = []
    for it in items:
        rc = it["ex"].get(cand_key)
        rb = it["ex"].get(base_key)
        if rc is None or rb is None:
            continue
        d = float(rc[0]) - float(rb[0])
        by_day[it["d1"]].append(d)
        diffs.append(d)
    if len(diffs) < 15:
        return 1.0
    obs = sum(diffs) / len(diffs)
    if obs <= 0.0:
        return 1.0
    day_sums = [sum(v) for v in by_day.values()]
    tot_n = len(diffs)
    rng = random.Random(seed)
    exceed = 0
    for _ in range(n_perm):
        sv = 0.0
        for ds in day_sums:
            sv += ds if rng.random() < 0.5 else -ds
        if (sv / tot_n) >= obs:
            exceed += 1
    return round((exceed + 1) / (n_perm + 1), 4)


def simulate_portfolio(items, tactic_key, cal_dates, cal_pos, max_slots=3, slot_weight=1.0 / 3.0):
    by_buy = defaultdict(list)
    n_cal = len(cal_dates)
    hds = []
    for it in items:
        res = it["ex"].get(tactic_key)
        if res is None:
            continue
        rv, hd = float(res[0]), int(res[1])
        bd = it["d1"]
        if bd not in cal_pos:
            continue
        by_buy[bd].append((float(it.get("sc", 0.0)), rv, hd))

    active = []
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    yr_start = {}
    yr_end = {}
    trades_done = 0

    for d in cal_dates:
        yr = d[:4]
        if yr not in yr_start:
            yr_start[yr] = eq
        if active:
            still = []
            for ex_d, r_pct, hd in active:
                if ex_d <= d:
                    eq *= (1.0 + slot_weight * (r_pct / 100.0))
                    trades_done += 1
                    hds.append(hd)
                else:
                    still.append((ex_d, r_pct, hd))
            active = still
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

        cands = by_buy.get(d)
        if cands and len(active) < max_slots:
            cands_sorted = sorted(cands, key=lambda x: x[0], reverse=True)
            free = max_slots - len(active)
            bi = cal_pos[d]
            for _, rv, hd in cands_sorted[:free]:
                ei = min(bi + max(hd, 1), n_cal - 1)
                active.append((cal_dates[ei], rv, hd))
        yr_end[yr] = eq

    for _, r_pct, hd in active:
        eq *= (1.0 + slot_weight * (r_pct / 100.0))
        trades_done += 1
        hds.append(hd)
    if cal_dates:
        yr_end[cal_dates[-1][:4]] = eq
    if eq > peak:
        peak = eq
    dd = (eq / peak - 1.0) * 100.0
    if dd < max_dd:
        max_dd = dd

    yr_rets = {}
    pos_yrs = 0
    for yr in sorted(yr_start.keys()):
        if "2021" <= yr <= "2026" and yr_start[yr] > 0:
            ry = round((yr_end[yr] / yr_start[yr] - 1.0) * 100.0, 1)
            yr_rets[yr] = ry
            if ry > 0:
                pos_yrs += 1
    tot_ret = round((eq - 1.0) * 100.0, 1)
    n_yrs = max(len(yr_rets), 1)
    cagr = ((eq ** (1.0 / n_yrs)) - 1.0) * 100.0 if eq > 0 else -99.0
    calmar = round(cagr / max(abs(max_dd), 1.0), 2)
    avg_hd = round(sum(hds) / len(hds), 2) if hds else 0.0
    return {
        "trades": trades_done,
        "tot": tot_ret,
        "cagr": round(cagr, 1),
        "dd": round(max_dd, 1),
        "calmar": calmar,
        "pos_yrs": f"{pos_yrs}/{len(yr_rets)}",
        "yr_rets": yr_rets,
        "avg_hd": avg_hd,
    }


def merge_and_generate_report():
    shard_files = sorted(glob.glob(os.path.join(SHARD_DIR, "shard_*.json")))
    if not shard_files:
        print(f"❌ 未找到任何分片文件：{SHARD_DIR}/shard_*.json", flush=True)
        sys.exit(1)

    total_stocks = 0
    total_bars = 0
    year_cov = defaultdict(int)
    daily_mkt = defaultdict(lambda: [0, 0, 0, 0, 0.0])  # tot, up, dt, zt_prev_cnt, zt_prev_prem_sum
    pools = {"S1A": [], "S1B": [], "S3": [], "S2": []}
    focus_reports = {}

    for sf in shard_files:
        try:
            with open(sf, "r", encoding="utf-8") as f:
                obj = json.load(f)
            total_stocks += int(obj.get("stocks_ok") or 0)
            total_bars += int(obj.get("bars_total") or 0)
            for yr, cnt in (obj.get("year_cov") or {}).items():
                year_cov[yr] += int(cnt)
            for d, vec in (obj.get("daily_mkt") or {}).items():
                acc = daily_mkt[d]
                for k in range(5):
                    acc[k] += vec[k]
            for pk in ("S1A", "S1B", "S3", "S2"):
                pools[pk].extend(obj.get(pk) or [])
            for fc, fobj in (obj.get("focus_reports") or {}).items():
                if fobj:
                    focus_reports[fc] = fobj
        except Exception as e:
            print(f"⚠️ 跳过异常分片 {sf}: {e}", flush=True)

    cal_dates = sorted(daily_mkt.keys())
    cal_pos = {d: idx for idx, d in enumerate(cal_dates)}
    mkt_emo = {}
    for d in cal_dates:
        tot_n, up_n, dt_n, zc, zsum = daily_mkt[d]
        brd = (up_n / tot_n * 100.0) if tot_n > 0 else 50.0
        zprem = (zsum / zc) if zc > 0 else 0.0
        mkt_emo[d] = {"brd": round(brd, 1), "dt": int(dt_n), "zprem": round(zprem, 2)}

    # 回填情绪自适应出口 u17_emo_adaptive
    for pk in ("S1A", "S1B", "S3", "S2"):
        for it in pools[pk]:
            em = mkt_emo.get(it["d0"], {"brd": 50.0})
            if em["brd"] >= 45.0:
                it["ex"]["u17_emo_adaptive"] = it["ex"].get("u09_half50_ma5")
            else:
                it["ex"]["u17_emo_adaptive"] = it["ex"].get("u03_tp45_2d")

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    yr_cov_str = " | ".join(f"{yr}:{year_cov[yr]}股" for yr in sorted(year_cov.keys()) if "2020" <= yr <= "2027")

    rep = []
    summ = []
    rep.append("=" * 120)
    rep.append("V29.2 全套系统最新胜率验证（485万根6年）＋ 002788/002296 专题深度体检战报")
    rep.append(f"生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} (北京时间) | 有效主板股：{total_stocks} 只 | 累计日K线：{total_bars:,} 根")
    rep.append(f"逐年覆盖：{yr_cov_str}")
    rep.append(f"样本内(训)：{START_DATE}~{TRAIN_END_DATE} | 样本外(盲)：{OOS_START_DATE}~最新 | 熊市段：{BEAR_START}~{BEAR_END}")
    rep.append("严苛底线：双边实扣 0.25% 滑点与税费 · V28.5实测升级入池底盘 · 盘中触发严格因果 · 零未来函数")
    rep.append("=" * 120)
    summ.append("V29.2 全套系统最新胜率 ＋ 002788/002296 专题体检 · 决策摘要")
    summ.append(f"有效主板股={total_stocks} | K线={total_bars:,} | 时间={now_bj.strftime('%Y-%m-%d %H:%M:%S')}")

    # ==================== 专题模块：002788 鹭燕医药 & 002296 辉煌科技 6年逐笔回放 + 最新体检 ====================
    focus_lines = [
        "",
        "#" * 120,
        "🎯 专题实测 · 指定个股（002788 鹭燕医药 / 002296 辉煌科技）6年历史信号胜率逐笔回放 ＋ 最新盘面体检",
        "#" * 120,
    ]
    for fc in FOCUS_CODES:
        fobj = focus_reports.get(fc)
        if not fobj:
            focus_lines.append(f"\n【{fc}】未在本次分片中命中数据（请确认非停牌/非ST）")
            continue
        snap = fobj.get("latest") or {}
        em = fobj.get("em_flow") or {}
        vw = fobj.get("vwap_info") or {}
        focus_lines.append(f"\n▶ {fc} {fobj.get('name', '')} | 流通市值 {fobj.get('mv', 0):.1f}亿 | 覆盖K线 {fobj.get('bars', 0)} 根（{fobj.get('date_span', '')}）")
        focus_lines.append(
            f"  [最新交易日 {snap.get('date', '-')}] 收盘 {snap.get('close', 0):.2f} ({snap.get('pct', 0):+.2f}%) | "
            f"换手 {snap.get('turn', 0):.2f}% | 量比5日 {snap.get('vr5', 0):.2f}x | 六灯 {snap.get('lights', 0)}/6 | "
            f"250日位置 {snap.get('pos250', 0):.1f}% | 站均价={'是' if snap.get('vwap_hold') else '否'}"
        )
        focus_lines.append(
            f"  [筹码与压力] 获利盘 {snap.get('win', 0):.1f}% | 近0~5%套牢 {snap.get('ov05', 0):.1f}% | 远5~12%套牢 {snap.get('ov512', 0):.1f}% | "
            f"第一压力 {snap.get('res_px', 0):.2f} (距压 {snap.get('dist_res_pct', 0):+.1f}%)"
        )
        focus_lines.append(
            f"  [最新选股判定] 四核={snap.get('s1_status', '-')} | 圣杯底分={snap.get('s3_pre', 0)}/85 ({snap.get('s3_status', '-')}) | 首板={snap.get('s2_status', '-')}"
        )
        if em.get("ok"):
            em_flag = "🔴借高派发避坑" if (em["d5_wan"] > 0 and em["today_pct"] <= -3.0) else ("🟠爆买过热(>=10%)别追高" if em["today_pct"] >= 10.0 else "🟢无排雷红灯")
            focus_lines.append(
                f"  [东财官方主力({em.get('last_d', '')})] 今日主力 {em['today_wan']:+.1f}万 (净比 {em['today_pct']:+.2f}%) | "
                f"5日主力 {em['d5_wan']:+.1f}万 | V29.2排雷判定：{em_flag}"
            )
        if vw.get("ok"):
            focus_lines.append(
                f"  [最新分时均价({vw.get('date', '')})] 收盘 {vw['close']:.2f} vs 均价 {vw['vwap']:.2f} (均价差 {vw['dist_pct']:+.2f}%) | "
                f"10:30 S5防守线(-0.8%)={round(vw['vwap'] * 0.992, 2):.2f}"
            )
        hist_tr = fobj.get("trades") or []
        raw_cnt = int(fobj.get("raw_signal_cnt") or 0)
        if not hist_tr:
            focus_lines.append(f"  [6年历史回放] 2021~2026 共触发原始信号 {raw_cnt} 次，符合09:25买带与大盘闸成交 0 笔。")
        else:
            focus_lines.append(f"  [6年历史成交统计] 原始信号 {raw_cnt} 次 → 符合09:25纪律成交 {len(hist_tr)} 笔：")
            for ek_s, elbl in [
                ("u01_ovn_1d", "1日隔夜"),
                ("u03_tp45_2d", "2日+4.5%快刀"),
                ("u16_t1buf_quick45_2d", "防假摔+2日快刀"),
                ("u13_dragon_switch_2d", "强留弱走2号"),
                ("u08_half45_trail30", "+4.5%卖半回撤3%"),
            ]:
                rv = [float(t["ex"][ek_s][0]) for t in hist_tr if ek_s in t.get("ex", {})]
                st_f = calc_stats_from_rets(rv)
                focus_lines.append(
                    f"    · {elbl:<14} | 胜率 {st_f['win']:>5.1f}% | 均盈 {st_f['avg']:>+6.2f}% | PF {st_f['pf']:>5.2f} | "
                    f"大赚5+ {st_f['big5']:>4.1f}% | 暴赚10+ {st_f['big10']:>4.1f}%"
                )
            focus_lines.append("  [逐笔明细（最近最多20笔）]")
            focus_lines.append("    池子 | 信号日     | 买入日     | 买价   | 开盘%  | 10日最高 | 隔夜    | 2日快刀 | 强留弱走 | 卖半回撤3%")
            for t in hist_tr[-20:]:
                exm = t.get("ex") or {}
                r_ov = exm.get("u01_ovn_1d", [0.0])[0]
                r_f45 = exm.get("u03_tp45_2d", [0.0])[0]
                r_drg = exm.get("u13_dragon_switch_2d", [0.0])[0]
                r_tr = exm.get("u08_half45_trail30", [0.0])[0]
                focus_lines.append(
                    f"    {t['pool']:<4} | {t['d0']} | {t['d1']} | {t['bp']:>6.2f} | {t['op']:>+5.1f}% | "
                    f"{t['m10']:>+7.1f}% | {r_ov:>+6.2f}% | {r_f45:>+6.2f}% | {r_drg:>+7.2f}% | {r_tr:>+7.2f}%"
                )
    rep.extend(focus_lines)
    summ.extend(focus_lines)

    pool_cfg = [
        ("S1A", "🏆 一、四核精锐池（V28.5升级：温和放量1.2~2.0x + 站均价饱满阳）", "u06_supres_4d", 3, 1.0 / 3.0),
        ("S1B", "🥈 二、正交高频【启】池（V28.5升级：硬剔换手<2%死水股）", "u06_supres_4d", 3, 1.0 / 3.0),
        ("S3",  "🔥 三、超短圣杯池（80~83分甜蜜带 + 避红开与大盘>+0.4%）", "u01_ovn_1d", 3, 1.0 / 3.0),
        ("S2",  "🔷 四、首板纯锁池（85~93分 + 换手3~10% + 挂-2.5%深吸）", "u09_half50_ma5", 2, 0.20),
    ]

    for pk, p_title, base_ek, slots, sw in pool_cfg:
        items = pools[pk]
        rep.append("\n" + "#" * 120)
        rep.append(f"{p_title} | 有效成交样本={len(items)} 笔 | 基准={base_ek}")
        rep.append("#" * 120)
        summ.append(f"\n【{p_title} | n={len(items)}】")
        if not items:
            continue

        # 表1：18套卖法全指标大PK
        rep.append("【模块一 · 18 套超短快刀止盈 × 大牛骑龙卖法全对决】")
        rep.append(
            f"{'卖法代码':<21} | {'胜率':>5} | {'W下界':>5} | {'均盈':>6} | {'PF':>5} | {'大赚5+':>6} | {'暴赚10+':>7} | "
            f"{'深亏':>5} | {'训均':>6} | {'盲均':>6} | {'熊均':>6} | {'均持':>4} | {'6年复利':>8} | {'回撤':>6} | {'卡玛':>5} | {'正年':>4} | {'p_Perm':>6} | 规则"
        )
        rep.append("-" * 172)

        ranked_ex = []
        for idx_e, (ek, e_desc) in enumerate(EXIT_18_SPECS):
            rets = [float(x["ex"][ek][0]) for x in items if ek in x["ex"]]
            st = calc_stats_from_rets(rets)
            tr_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and x["d1"] <= TRAIN_END_DATE]
            oo_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and x["d1"] >= OOS_START_DATE]
            br_r = [float(x["ex"][ek][0]) for x in items if ek in x["ex"] and BEAR_START <= x["d1"] <= BEAR_END]
            tr_a = round(sum(tr_r) / len(tr_r), 2) if tr_r else 0.0
            oo_a = round(sum(oo_r) / len(oo_r), 2) if oo_r else 0.0
            br_a = round(sum(br_r) / len(br_r), 2) if br_r else 0.0
            sim = simulate_portfolio(items, ek, cal_dates, cal_pos, max_slots=slots, slot_weight=sw)
            pv = 1.0 if ek in (base_ek, "u18_no_stop_ctrl") else paired_day_perm_p(items, ek, base_ek, n_perm=500, seed=400 + idx_e)
            tag_b = " [基准]" if ek == base_ek else ""
            rep.append(
                f"{ek:<21} | {st['win']:>4.1f}% | {st['w_lo']:>4.1f}% | {st['avg']:>+5.2f}% | {st['pf']:>5.2f} | "
                f"{st['big5']:>5.1f}% | {st['big10']:>6.1f}% | {st['deep_l']:>4.1f}% | "
                f"{tr_a:>+5.2f}% | {oo_a:>+5.2f}% | {br_a:>+5.2f}% | {sim['avg_hd']:>4.1f} | "
                f"{sim['tot']:>+7.1f}% | {sim['dd']:>+5.1f}% | {sim['calmar']:>5.2f} | {sim['pos_yrs']:>4} | {pv:>6.4f} | {e_desc}{tag_b}"
            )
            if ek != "u18_no_stop_ctrl":
                ranked_ex.append((sim["calmar"], st["win"], st["avg"], ek, st, sim, tr_a, oo_a, pv, e_desc))

        ranked_ex.sort(key=lambda z: (1 if (z[6] > 0 and z[7] > 0) else 0, z[0], z[1]), reverse=True)
        for rk_i, (_, _, _, ek, st, sim, tr_a, oo_a, pv, e_desc) in enumerate(ranked_ex[:4], 1):
            summ.append(
                f"  #{rk_i} {ek:<20} | 胜{st['win']}% / 均{st['avg']:+.2f}% / PF{st['pf']} / 均持{sim['avg_hd']:.1f}天 "
                f"| 6年{sim['tot']:+.1f}% / 回撤{sim['dd']:+.1f}% / 卡玛{sim['calmar']:.2f} / 正年{sim['pos_yrs']} | 训{tr_a:+.2f}%/盲{oo_a:+.2f}%"
            )

        # 表2：大牛股（10日最高>=+15% 或 >=2连板）专场画像与卖飞率体检
        bulls = [x for x in items if x["m10"] >= 15.0 or x["zt10"] >= 2]
        norms = [x for x in items if x["m10"] < 8.0]
        rep.append(f"\n【模块二 · 大牛股基因画像 & 防卖飞吃肉率体检】大牛股={len(bulls)}/{len(items)}笔({len(bulls)/max(len(items),1)*100:.1f}%) | 普通股(<8%)={len(norms)}笔")
        if bulls and norms:
            def _mean_f(arr, k):
                return round(sum(float(z[k]) for z in arr) / max(len(arr), 1), 2)
            def _pct_cond(arr, fn):
                return round(sum(1 for z in arr if fn(z)) / max(len(arr), 1) * 100.0, 1)

            rep.append("  ▸ 买前基因对比（大牛股 vs 普通股，直接在选股排序里给大牛基因加分）：")
            rep.append(f"    · 10日理论最高均幅：大牛 {_mean_f(bulls, 'm10'):+.1f}% vs 普通 {_mean_f(norms, 'm10'):+.1f}%")
            rep.append(f"    · 近0~5%吃肉套牢<=8%占比：大牛 {_pct_cond(bulls, lambda z: z['o5'] <= 8.0):.1f}% vs 普通 {_pct_cond(norms, lambda z: z['o5'] <= 8.0):.1f}%（均值 {_mean_f(bulls, 'o5'):.1f}% vs {_mean_f(norms, 'o5'):.1f}%）")
            rep.append(f"    · 250日结构位置<=45%占比：大牛 {_pct_cond(bulls, lambda z: z['p250'] <= 45.0):.1f}% vs 普通 {_pct_cond(norms, lambda z: z['p250'] <= 45.0):.1f}%（均值 {_mean_f(bulls, 'p250'):.1f}% vs {_mean_f(norms, 'p250'):.1f}%）")
            rep.append(f"    · 流通市值<=80亿占比：大牛 {_pct_cond(bulls, lambda z: z['mv'] <= 80.0):.1f}% vs 普通 {_pct_cond(norms, lambda z: z['mv'] <= 80.0):.1f}%（均值 {_mean_f(bulls, 'mv'):.0f}亿 vs {_mean_f(norms, 'mv'):.0f}亿）")
            rep.append(f"    · 温和放量(1.2~2.0x)占比：大牛 {_pct_cond(bulls, lambda z: 1.2 <= z['vr5'] < 2.0):.1f}% vs 普通 {_pct_cond(norms, lambda z: 1.2 <= z['vr5'] < 2.0):.1f}%")
            rep.append(f"    · 暖盘广度(>=45%)占比：大牛 {_pct_cond(bulls, lambda z: mkt_emo.get(z['d0'], {}).get('brd', 50) >= 45.0):.1f}% vs 普通 {_pct_cond(norms, lambda z: mkt_emo.get(z['d0'], {}).get('brd', 50) >= 45.0):.1f}%")

            rep.append("  ▸ 18 套卖法在大牛股上的真实吃肉率（防卖飞大PK）：")
            rep.append(f"    {'卖法代码':<21} | {'大牛实得均盈':>10} | {'吃到>=10%占比':>11} | {'吃到>=15%占比':>11} | {'被洗亏出局占比':>11} | {'大牛均持天数':>10}")
            rep.append("    " + "-" * 92)
            for ek, _ in EXIT_18_SPECS:
                if ek == "u18_no_stop_ctrl":
                    continue
                brets = [float(x["ex"][ek][0]) for x in bulls if ek in x["ex"]]
                bhds = [int(x["ex"][ek][1]) for x in bulls if ek in x["ex"]]
                if not brets:
                    continue
                b_avg = sum(brets) / len(brets)
                b_10 = sum(1 for r in brets if r >= 10.0) / len(brets) * 100.0
                b_15 = sum(1 for r in brets if r >= 15.0) / len(brets) * 100.0
                b_neg = sum(1 for r in brets if r <= 0.0) / len(brets) * 100.0
                b_hd = sum(bhds) / len(bhds)
                rep.append(f"    {ek:<21} | {b_avg:>+9.2f}% | {b_10:>10.1f}% | {b_15:>10.1f}% | {b_neg:>10.1f}% | {b_hd:>9.1f}天")

    # 模块三：三池联合真实账户资金曲线（超短快刀 + 卖半骑龙混编）
    rep.append("\n" + "#" * 120)
    rep.append("💰 模块三 · 实战三池联合账户 6 年资金曲线仿真（固定3仓位槽 · 严格因果不超仓）")
    rep.append("#" * 120)
    summ.append("\n【三、实战三池联合 3 仓位槽 6 年真实资金曲线】")

    combo_configs = [
        ("C1_all_quick45_2d", "全池统一 2日+4.5%快刀止盈", {"S1A": "u03_tp45_2d", "S1B": "u03_tp45_2d", "S3": "u03_tp45_2d", "S2": "u03_tp45_2d"}),
        ("C2_all_half5_ma5",  "全池统一 +5%卖半保本余半顺5日线骑龙", {"S1A": "u09_half50_ma5", "S1B": "u09_half50_ma5", "S3": "u09_half50_ma5", "S2": "u09_half50_ma5"}),
        ("C3_split_smart",    "🏆分池智配：S1A防假摔卖半骑龙 + S1B快刀4.5% + S3强留弱走 + S2卖半骑龙", {"S1A": "u15_t1buf_half5_ma5", "S1B": "u03_tp45_2d", "S3": "u12_dragon_switch_1d", "S2": "u09_half50_ma5"}),
        ("C4_split_trail",    "🏆分池移动回撤：S1A卖半回撤3% + S1B快刀4.5% + S3隔夜 + S2卖半顺5日线", {"S1A": "u08_half45_trail30", "S1B": "u03_tp45_2d", "S3": "u01_ovn_1d", "S2": "u09_half50_ma5"}),
        ("C5_V292_FAST",      "🚀V29.2现行快刀：S1A防假摔2日快刀 + S1B快刀4.5% + S3强留弱走1号 + S2卖半回撤3%", {"S1A": "u16_t1buf_quick45_2d", "S1B": "u03_tp45_2d", "S3": "u12_dragon_switch_1d", "S2": "u08_half45_trail30"}),
        ("C6_V292_DRAGON",    "🐉V29.2现行骑龙：S1A强留弱走2号 + S1B卖半回撤3% + S3强留弱走1号 + S2卖半回撤3%", {"S1A": "u13_dragon_switch_2d", "S1B": "u08_half45_trail30", "S3": "u12_dragon_switch_1d", "S2": "u08_half45_trail30"}),
    ]
    for cid, cdesc, map_ek in combo_configs:
        merged_items = []
        for pk, ek in map_ek.items():
            for x in pools[pk]:
                if ek in x["ex"]:
                    merged_items.append({
                        "d1": x["d1"],
                        "sc": x["sc"] + (15.0 if pk in ("S1A", "S2") else (5.0 if pk == "S3" else 0.0)),
                        "ex": {"combo": x["ex"][ek]},
                    })
        sim_c = simulate_portfolio(merged_items, "combo", cal_dates, cal_pos, max_slots=3, slot_weight=1.0 / 3.0)
        rets_c = [float(x["ex"]["combo"][0]) for x in merged_items]
        st_c = calc_stats_from_rets(rets_c)
        line = (
            f"  {cid:<18} | 成交{sim_c['trades']:>4}笔 | 胜率{st_c['win']:>4.1f}% | 均盈{st_c['avg']:>+5.2f}% | "
            f"均持{sim_c['avg_hd']:>4.1f}天 | 6年复利{sim_c['tot']:>+7.1f}% | 回撤{sim_c['dd']:>+5.1f}% | "
            f"卡玛{sim_c['calmar']:>5.2f} | 正年{sim_c['pos_yrs']} | 逐年={sim_c['yr_rets']} | {cdesc}"
        )
        rep.append(line)
        summ.append(line)

    os.makedirs(os.path.dirname(REPORT_OUT), exist_ok=True)
    with open(REPORT_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(summ) + "\n")
    print("\n".join(summ), flush=True)
    print(f"\n✅ V29.2 全套胜率+002788/002296专题实验室战报已生成：{REPORT_OUT}（{len(rep)} 行）", flush=True)


# ==============================================================================
# 第二部分：全历史160档因果筹码 + 3段满血6年抓取 + 18套卖法模拟引擎
# ==============================================================================

def _make_full6y_qq_fetcher(v98):
    import numpy as np
    import pandas as pd

    def _fetch_one_seg(symbol, s_date, e_date, limit, fq):
        urls = [
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{s_date},{e_date},{limit},{fq}",
            f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{s_date},{e_date},{limit},{fq}",
        ]
        sess = v98.get_session()
        for url in urls:
            try:
                r = sess.get(url, timeout=8).json()
                node = (r.get("data") or {}).get(symbol) or {}
                rows = node.get("qfqday") or node.get("day") or []
                if rows:
                    out = []
                    for row in rows:
                        if len(row) < 6:
                            continue
                        o, c, h, l, v = map(v98.to_float, row[1:6])
                        if c <= 0:
                            continue
                        est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                        out.append((str(row[0])[:10], o, h, l, c, v, est_amt, np.nan))
                    return out
            except Exception:
                continue
        return []

    def _fetch_qq_kline_full6y(symbol, days=280, qfq=True):
        fq = "qfq" if qfq else ""
        if days <= 600:
            rows = _fetch_one_seg(symbol, "", "", days, fq)
            if not rows:
                return pd.DataFrame()
            return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

        merged = {}
        for s_d, e_d in QQ_SEGMENTS:
            seg_rows = _fetch_one_seg(symbol, s_d, e_d, 640, fq)
            for row in seg_rows:
                merged[row[0]] = row
        if not merged:
            return pd.DataFrame()
        ordered = [merged[d] for d in sorted(merged.keys())]
        if len(ordered) > days:
            ordered = ordered[-days:]
        return pd.DataFrame(ordered, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

    return _fetch_qq_kline_full6y


def _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=None, bins=160):
    import numpy as np
    n = len(C)
    lo = float(np.min(L)) - 0.01
    hi = float(np.max(H)) + 0.01
    if hi <= lo + 1e-6:
        z50 = np.full(n, 50.0, dtype=float)
        z15 = np.full(n, 15.0, dtype=float)
        return z50, np.full(n, 25.0), np.full(n, np.nan), z50, z15, z15, z15, z50, C.copy()

    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=np.float64)
    winners = np.full(n, 50.0, dtype=np.float64)
    scr = np.full(n, 25.0, dtype=np.float64)
    peak_up = np.full(n, np.nan, dtype=np.float64)
    bot_sup = np.full(n, 30.0, dtype=np.float64)
    ov05 = np.full(n, 10.0, dtype=np.float64)
    ov512 = np.full(n, 12.0, dtype=np.float64)
    ov212 = np.full(n, 15.0, dtype=np.float64)
    sup010 = np.full(n, 35.0, dtype=np.float64)
    main_pk = C.copy()

    fallback_t = V / max(float(cap), 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)
    step = (hi - lo) / (bins - 1)
    inv_step = 1.0 / max(step, 1e-9)

    for i in range(n):
        t = float(t_arr[i])
        chips *= (1.0 - t)
        li, hii, ci, oi = float(L[i]), float(H[i]), float(C[i]), float(O[i])
        if hii <= li + 1e-6:
            idx = int(min(max(round((ci - lo) * inv_step), 0), bins - 1))
            chips[idx] += t
        else:
            mid = (oi + hii + li + ci) * 0.25
            b0 = int(min(max(math.floor((li - lo) * inv_step), 0), bins - 1))
            b1 = int(min(max(math.ceil((hii - lo) * inv_step), 0), bins - 1))
            if b1 <= b0:
                chips[b0] += t
            else:
                g = grid[b0:b1 + 1]
                w = np.where(
                    g <= mid,
                    (g - li) / max(mid - li, 1e-6),
                    (hii - g) / max(hii - mid, 1e-6),
                )
                w = np.maximum(w, 0.1)
                chips[b0:b1 + 1] += t * (w / float(np.sum(w)))

        if i < 55:
            continue
        tot = float(np.sum(chips))
        if tot <= 0:
            continue
        inv_tot = 100.0 / tot

        i_c = int(min(max(math.floor((ci - lo) * inv_step), 0), bins - 1))
        i_005 = int(min(max(math.ceil((ci * 1.005 - lo) * inv_step), 0), bins))
        i_015 = int(min(max(math.ceil((ci * 1.015 - lo) * inv_step), 0), bins))
        i_02 = int(min(max(math.ceil((ci * 1.02 - lo) * inv_step), 0), bins))
        i_05 = int(min(max(math.floor((ci * 1.05 - lo) * inv_step), -1), bins - 1))
        i_12 = int(min(max(math.floor((ci * 1.12 - lo) * inv_step), -1), bins - 1))
        i_85 = int(min(max(math.ceil((ci * 0.85 - lo) * inv_step), 0), bins))
        i_90 = int(min(max(math.ceil((ci * 0.90 - lo) * inv_step), 0), bins))
        i_101 = int(min(max(math.floor((ci * 1.01 - lo) * inv_step), -1), bins - 1))
        i_1015 = int(min(max(math.floor((ci * 1.015 - lo) * inv_step), -1), bins - 1))

        winners[i] = float(np.sum(chips[:i_c + 1])) * inv_tot
        ov05[i] = float(np.sum(chips[i_005:i_05 + 1])) * inv_tot if i_05 >= i_005 else 0.0
        ov512[i] = float(np.sum(chips[max(i_05 + 1, 0):i_12 + 1])) * inv_tot if i_12 > i_05 else 0.0
        ov212[i] = float(np.sum(chips[i_02:i_12 + 1])) * inv_tot if i_12 >= i_02 else 0.0
        sup010[i] = float(np.sum(chips[i_90:i_101 + 1])) * inv_tot if i_101 >= i_90 else 0.0
        bot_sup[i] = float(np.sum(chips[i_85:i_1015 + 1])) * inv_tot if i_1015 >= i_85 else 0.0

        cdf = np.cumsum(chips) / tot
        c15 = float(grid[int(min(np.searchsorted(cdf, 0.15), bins - 1))])
        c85 = float(grid[int(min(np.searchsorted(cdf, 0.85), bins - 1))])
        scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
        main_pk[i] = float(grid[int(np.argmax(chips))])
        if i_015 < bins and float(np.sum(chips[i_015:])) / tot >= 0.10:
            peak_up[i] = float(grid[i_015 + int(np.argmax(chips[i_015:]))])

    return winners, scr, peak_up, bot_sup, ov05, ov512, ov212, sup010, main_pk


def _calc_first_res_px(i, ci, H, ma60_v, up_pk_v):
    cands = []
    if not math.isnan(up_pk_v) and up_pk_v > ci * 1.015:
        cands.append(up_pk_v)
    if ma60_v > ci * 1.015:
        cands.append(ma60_v)
    if i >= 21:
        h20 = float(H[i - 20:i].max())
        if h20 > ci * 1.02:
            cands.append(h20)
    if i >= 61:
        h60 = float(H[i - 60:i].max())
        if h60 > ci * 1.025:
            cands.append(h60)
    return min(cands) if cands else ci * 1.12


def _is_zt_day(c_j, h_j, prev_c):
    return bool(prev_c > 0 and c_j >= round(prev_c * 1.10 + 1e-8, 2) - 0.005 and abs(c_j - h_j) < 0.005)


def _net_pct(exit_px, buy_px):
    return round((exit_px / buy_px - 1.0) * 100.0 - ROUND_TRIP_COST_PCT, 2)


def _sim_all_18_exits(O, H, L, C, ma5_a, bbi_a, buy_idx, buy_px, res_px):
    """
    严格因果零未来函数 · 一次遍历精确计算 18 套超短快刀止盈 & 大牛股分仓骑龙规则！
    每套返回 [净收益率%, 实际持股天数]（双边实扣 0.25% 成本）。
    """
    n = len(C)
    if buy_idx + 1 >= n or buy_px <= 0:
        return {}
    out = {}

    def _safe(arr, idx, fb):
        v = float(arr[idx])
        return fb if (math.isnan(v) or v <= 0) else v

    # 1) u01_ovn_1d: T+1收盘全清(-3.5%硬损/涨停延最多3日)
    def run_ovn():
        s_px = buy_px * 0.965
        last_j = min(buy_idx + 4, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            if oj <= s_px:
                return [_net_pct(oj, buy_px), hd]
            if lj <= s_px:
                return [_net_pct(s_px, buy_px), hd]
            if _is_zt_day(cj, hj, float(C[j - 1])) and j < last_j:
                continue
            return [_net_pct(cj, buy_px), hd]
        return [_net_pct(float(C[last_j]), buy_px), last_j - buy_idx]

    out["u01_ovn_1d"] = run_ovn()

    # 2) 2日快刀系列 (u02~u05 & u16)
    def run_quick_2d(tp_pct, t1_buf=False):
        base_s = buy_px * 0.970
        nuke_s = buy_px * 0.950
        t1c_s = buy_px * 0.965
        t_px = buy_px * (1.0 + tp_pct / 100.0)
        last_j = min(buy_idx + 2, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = nuke_s if (t1_buf and hd == 1) else base_s
            if oj <= cur_s:
                return [_net_pct(oj, buy_px), hd]
            if lj <= cur_s:
                return [_net_pct(cur_s, buy_px), hd]
            if hj >= t_px:
                return [_net_pct(max(oj, t_px), buy_px), hd]
            if t1_buf and hd == 1:
                bbij = _safe(bbi_a, j, buy_px)
                if cj <= t1c_s and cj < bbij:
                    return [_net_pct(cj, buy_px), hd]
            if j == last_j:
                if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n and hd < 4:
                    last_j = min(last_j + 1, n - 1)
                    continue
                return [_net_pct(cj, buy_px), hd]
        return [_net_pct(float(C[last_j]), buy_px), last_j - buy_idx]

    out["u02_tp35_2d"] = run_quick_2d(3.5, False)
    out["u03_tp45_2d"] = run_quick_2d(4.5, False)
    out["u04_tp55_2d"] = run_quick_2d(5.5, False)
    out["u05_tp70_2d"] = run_quick_2d(7.0, False)
    out["u16_t1buf_quick45_2d"] = run_quick_2d(4.5, True)

    # 3) u06_supres_4d: 现行4日撑压闭环
    def run_supres_4d():
        base_s = buy_px * 0.970
        be_arm = buy_px * 1.030
        be_px = buy_px * 1.003
        tp_px = min(res_px * 0.995, buy_px * 1.060) if (res_px > buy_px * 1.030) else (buy_px * 1.060)
        armed = False
        last_j = min(buy_idx + 4, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = be_px if armed else base_s
            if oj <= cur_s:
                return [_net_pct(oj, buy_px), hd]
            if lj <= cur_s:
                return [_net_pct(cur_s, buy_px), hd]
            if hj >= tp_px:
                return [_net_pct(max(oj, tp_px), buy_px), hd]
            if hj >= be_arm:
                armed = True
            if j == last_j:
                if _is_zt_day(cj, hj, float(C[j - 1])) and j + 1 < n:
                    last_j = min(last_j + 1, n - 1)
                    continue
                return [_net_pct(cj, buy_px), hd]
        return [_net_pct(float(C[last_j]), buy_px), last_j - buy_idx]

    out["u06_supres_4d"] = run_supres_4d()

    # 4) 卖半锁利保本 + 余半骑龙系列 (u07~u11 & u15)
    def run_half_ride(half_pct, ride_mode, trail_dd=3.0, max_d=12, t1_buf=False):
        base_s = buy_px * 0.965
        nuke_s = buy_px * 0.950
        t1c_s = buy_px * 0.965
        h_px = buy_px * (1.0 + half_pct / 100.0)
        be_px = buy_px * 1.003
        half_ret = None
        peak_px = buy_px
        last_j = min(buy_idx + max_d, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            if half_ret is not None:
                if ride_mode == "trail":
                    cur_s = max(be_px, peak_px * (1.0 - trail_dd / 100.0))
                else:
                    cur_s = be_px
            else:
                cur_s = nuke_s if (t1_buf and hd == 1) else base_s

            if oj <= cur_s:
                r2 = _net_pct(oj, buy_px)
                return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]
            if lj <= cur_s:
                r2 = _net_pct(cur_s, buy_px)
                return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]

            if half_ret is None and hj >= h_px:
                half_ret = _net_pct(max(oj, h_px), buy_px)
            if hj > peak_px:
                peak_px = hj

            if t1_buf and hd == 1 and half_ret is None:
                bbij = _safe(bbi_a, j, buy_px)
                if cj <= t1c_s and cj < bbij:
                    return [_net_pct(cj, buy_px), hd]

            # 若满4日仍未触及卖半线且非涨停，说明非大牛，第4日收盘落袋避免死水占用仓位
            if half_ret is None and hd >= 4 and (not _is_zt_day(cj, hj, float(C[j - 1]))):
                return [_net_pct(cj, buy_px), hd]

            if half_ret is not None and ride_mode in ("ma5", "bbi"):
                line_px = _safe(ma5_a if ride_mode == "ma5" else bbi_a, j, 0.0)
                if line_px > 0 and cj < line_px and (not _is_zt_day(cj, hj, float(C[j - 1]))):
                    r2 = _net_pct(cj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2), hd]

            if j == last_j:
                r2 = _net_pct(cj, buy_px)
                return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]
        r2 = _net_pct(float(C[last_j]), buy_px)
        return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, last_j - buy_idx]

    out["u07_half35_trail25"] = run_half_ride(3.5, "trail", trail_dd=2.5, max_d=10, t1_buf=False)
    out["u08_half45_trail30"] = run_half_ride(4.5, "trail", trail_dd=3.0, max_d=10, t1_buf=False)
    out["u09_half50_ma5"] = run_half_ride(5.0, "ma5", max_d=12, t1_buf=False)
    out["u10_half50_bbi"] = run_half_ride(5.0, "bbi", max_d=12, t1_buf=False)
    out["u11_half60_ma5"] = run_half_ride(6.0, "ma5", max_d=12, t1_buf=False)
    out["u15_t1buf_half5_ma5"] = run_half_ride(5.0, "ma5", max_d=12, t1_buf=True)

    # 5) u12_dragon_switch_1d: T+1涨停或大阳>=4.5%站5日线切骑龙 / 其余隔夜
    def run_dragon_1d():
        s_px = buy_px * 0.965
        riding = False
        peak_px = buy_px
        last_j = min(buy_idx + 12, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = max(buy_px * 1.003, peak_px * 0.965) if riding else s_px
            if oj <= cur_s:
                return [_net_pct(oj, buy_px), hd]
            if lj <= cur_s:
                return [_net_pct(cur_s, buy_px), hd]
            if hj > peak_px:
                peak_px = hj
            m5j = _safe(ma5_a, j, 0.0)
            is_ztj = _is_zt_day(cj, hj, float(C[j - 1]))
            if hd == 1:
                if is_ztj or ((cj / buy_px - 1.0) * 100.0 >= 4.5 and (m5j <= 0 or cj >= m5j)):
                    riding = True
                    continue
                return [_net_pct(cj, buy_px), hd]
            else:
                if ((m5j > 0 and cj < m5j) and (not is_ztj)) or j == last_j:
                    return [_net_pct(cj, buy_px), hd]
        return [_net_pct(float(C[last_j]), buy_px), last_j - buy_idx]

    out["u12_dragon_switch_1d"] = run_dragon_1d()

    # 6) u13_dragon_switch_2d: 2日内+5%卖半保本，出涨停或大阳>=5%切顺5日线骑龙(12日)，否则满2日全清
    def run_dragon_2d():
        s_px = buy_px * 0.965
        h_px = buy_px * 1.050
        be_px = buy_px * 1.003
        half_ret = None
        riding = False
        last_j = min(buy_idx + 12, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            cur_s = be_px if half_ret is not None else s_px
            if oj <= cur_s:
                r2 = _net_pct(oj, buy_px)
                return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]
            if lj <= cur_s:
                r2 = _net_pct(cur_s, buy_px)
                return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]
            if half_ret is None and hj >= h_px:
                half_ret = _net_pct(max(oj, h_px), buy_px)
            is_ztj = _is_zt_day(cj, hj, float(C[j - 1]))
            m5j = _safe(ma5_a, j, 0.0)
            if hd <= 2:
                if is_ztj or ((cj / buy_px - 1.0) * 100.0 >= 5.0 and (m5j <= 0 or cj >= m5j)):
                    riding = True
                if hd == 2 and (not riding):
                    r2 = _net_pct(cj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]
            else:
                if ((m5j > 0 and cj < m5j) and (not is_ztj)) or j == last_j:
                    r2 = _net_pct(cj, buy_px)
                    return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, hd]
        r2 = _net_pct(float(C[last_j]), buy_px)
        return [round(0.5 * half_ret + 0.5 * r2, 2) if half_ret is not None else r2, last_j - buy_idx]

    out["u13_dragon_switch_2d"] = run_dragon_2d()

    # 7) u14_step_ultra: 阶梯锁利超短
    def run_step():
        cur_s = buy_px * 0.965
        last_j = min(buy_idx + 10, n - 1)
        for j in range(buy_idx + 1, last_j + 1):
            oj, hj, lj, cj = float(O[j]), float(H[j]), float(L[j]), float(C[j])
            hd = j - buy_idx
            if oj <= cur_s:
                return [_net_pct(oj, buy_px), hd]
            if lj <= cur_s:
                return [_net_pct(cur_s, buy_px), hd]
            if hj >= buy_px * 1.12:
                cur_s = max(cur_s, buy_px * 1.095)
            elif hj >= buy_px * 1.08:
                cur_s = max(cur_s, buy_px * 1.060)
            elif hj >= buy_px * 1.05:
                cur_s = max(cur_s, buy_px * 1.030)
            elif hj >= buy_px * 1.03:
                cur_s = max(cur_s, buy_px * 1.003)
            if j == last_j:
                return [_net_pct(cj, buy_px), hd]
        return [_net_pct(float(C[last_j]), buy_px), last_j - buy_idx]

    out["u14_step_ultra"] = run_step()

    # 8) u18_no_stop_ctrl: 不设止损死扛10日对照
    j_end = min(buy_idx + 10, n - 1)
    out["u18_no_stop_ctrl"] = [_net_pct(float(C[j_end]), buy_px), j_end - buy_idx]
    return out


def _build_idx_open_and_ma_map(sym, days=KLINE_DAYS):
    import numpy as np
    import core_v98 as v98
    df, _, _ = v98.fetch_daily_kline(sym, days=days, qfq=False)
    if df.empty:
        return {}, {}
    dates = df["date"].tolist()
    O = df["open"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(C, 20)
    ma60 = v98.ma(C, 60)
    info, cmap = {}, {}
    for i, d in enumerate(dates):
        ci = float(C[i])
        cmap[d] = ci
        pc = float(C[i - 1]) if i >= 1 and C[i - 1] > 0 else ci
        op = ((float(O[i]) / pc - 1.0) * 100.0) if pc > 0 else 0.0
        dpct = ((ci / pc - 1.0) * 100.0) if pc > 0 else 0.0
        r20 = ((ci / float(C[i - 20]) - 1.0) * 100.0) if i >= 20 and C[i - 20] > 0 else 0.0
        r60 = ((ci / float(C[i - 60]) - 1.0) * 100.0) if i >= 60 and C[i - 60] > 0 else 0.0
        info[d] = {
            "open_pct": round(op, 2),
            "pct": round(dpct, 2),
            "above20": bool(not np.isnan(ma20[i]) and ci >= float(ma20[i])),
            "above60": bool(not np.isnan(ma60[i]) and ci >= float(ma60[i])),
            "ret20": round(r20, 2),
            "ret60": round(r60, 2),
        }
    return info, cmap


# ==============================================================================
# 第三部分：20 路分片并发扫描主核（run_shard）
# ==============================================================================

def run_shard(shard_idx: int, shard_total: int, workers: int = 32, max_stocks: int = 0):
    import numpy as np
    import core_v98 as v98
    try:
        import sys2_core as s2_core
    except ImportError:
        import v19_3_core_strategy as s2_core

    t0 = time.time()

    def _patched_calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
        w, sc, pu, bs, _, _, _, _, _ = _calc_full_causal_chips_fast(O, H, L, C, V, cap, turn_hist=turn_hist, bins=bins)
        return w, sc, pu, bs

    v98.calc_chip_metrics = _patched_calc_chip_metrics
    qq_full6y = _make_full6y_qq_fetcher(v98)
    v98.fetch_qq_kline = qq_full6y
    _orig_fetch_daily = v98.fetch_daily_kline

    def _patched_fetch_daily_kline(symbol, days=280, qfq=True):
        df, src, has_amt = _orig_fetch_daily(symbol, days=days, qfq=qfq)
        if days > 600 and (df.empty or (len(df) < 950 and str(df["date"].iloc[0]) > "2021-01-15")):
            df2 = qq_full6y(symbol, days=days, qfq=qfq)
            if not df2.empty and len(df2) > len(df) + 40:
                return df2, "腾讯3段满血6年", False
        return df, src, has_amt

    v98.fetch_daily_kline = _patched_fetch_daily_kline
    v98.probe_em_once()

    sh_qt = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_qt, days=KLINE_DAYS)
    sh_info, _ = _build_idx_open_and_ma_map("sh000001", days=KLINE_DAYS)
    z1k_info, _ = _build_idx_open_and_ma_map("sh000852", days=KLINE_DAYS)
    v98.preload_peer_benchmarks(days=KLINE_DAYS)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_qs = []
    for sym in sorted(quotes.keys()):
        q = quotes[sym]
        nm = str(q.get("name") or "").upper()
        c = str(q.get("code") or "").strip()
        if ("ST" in nm) or nm.startswith("S") or ("退" in nm):
            continue
        if not s2_core.is_mainboard_code(c):
            continue
        if q.get("close", 0) <= 0:
            continue
        valid_qs.append(q)

    shard_qs = [q for idx, q in enumerate(valid_qs) if (idx % shard_total) == shard_idx]
    if max_stocks > 0:
        shard_qs = shard_qs[:max_stocks]
    print(f"🚀 V29.2 全套胜率+002788/002296专题实验室 分片 {shard_idx}/{shard_total} 启动：待测主板股 {len(shard_qs)} 只", flush=True)

    pick_kw_flags = (True, True, False, False)

    def _eval_one_stock(q):
        sym = q["symbol"]
        mv = float(q.get("float_mv") or 50.0)
        cap = float(q.get("capital") or 1.0)
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))

        df, _, has_real_amt = v98.fetch_daily_kline(sym, days=KLINE_DAYS, qfq=True)
        if df.empty or len(df) < 160:
            return None

        peer_name, peer_map = v98.get_peer_benchmark(mv, days=KLINE_DAYS)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=cap, is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=has_real_amt, chip_lookback=len(df),
        )
        n = s["n"]
        O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
        dates = s["dates"]
        yrs_present = {d[:4] for d in dates}
        turn_hist = df["turn_hist"].to_numpy(dtype=float)

        win_a, scr_a, upk_a, _, ov05_a, ov512_a, ov212_a, _, mpk_a = _calc_full_causal_chips_fast(
            O, H, L, C, V, cap, turn_hist=turn_hist, bins=160
        )

        udv10_a = s["udv10_fast"]
        amt20_w = np.zeros(n, dtype=float)
        cs_a = np.concatenate([[0.0], np.cumsum(A)])
        for k in range(20, n):
            amt20_w[k] = (cs_a[k + 1] - cs_a[k - 19]) / 200000.0

        ma5_a, ma20_a, ma60_a, bbi_a = s["ma5"], s["ma20"], s["ma60"], s["bbi"]
        pos250_a, gain60_a, vr5_a, turn_a = s["pos_250"], s["gain60"], s["vr5"], s["turn"]
        lights_a, zt_a, pct_a = s["lights"], s["zt"], s["pct"]
        vwh_a, ush_a = s["vwap_hold"], s["upper_shd"]
        v5_a = v98.ma(V, 5)
        v20_a = v98.ma(V, 20)

        code_c = str(q.get("code") or "").strip()
        is_focus = (code_c in FOCUS_CODES)
        local_mkt = {}
        s1a_tr, s1b_tr, s3_tr, s2_tr = [], [], [], []
        focus_trades = []
        focus_raw_cnt = 0

        def _pack_18(i, sc_v, bp, res_px):
            ex_d = _sim_all_18_exits(O, H, L, C, ma5_a, bbi_a, i + 1, bp, res_px)
            if not ex_d:
                return None
            end10 = min(i + 11, n - 1)
            m10 = round((float(H[i + 1:end10 + 1].max()) / bp - 1.0) * 100.0, 2) if end10 >= i + 1 else 0.0
            zt10 = sum(1 for k in range(i + 1, end10 + 1) if _is_zt_day(float(C[k]), float(H[k]), float(C[k - 1])))
            return {
                "d0": dates[i],
                "d1": dates[i + 1],
                "sc": round(float(sc_v), 1),
                "o5": round(float(ov05_a[i]), 1),
                "p250": round(float(pos250_a[i]), 1),
                "mv": round(mv, 1),
                "vr5": round(float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0, 2),
                "m10": m10,
                "zt10": zt10,
                "ex": ex_d,
            }

        for i in range(130, n - 3):
            d0 = dates[i]
            if d0 < START_DATE:
                continue
            ci = float(C[i])
            if ci < 2.2:
                continue
            pct_i = float(pct_a[i]) if not math.isnan(pct_a[i]) else 0.0
            mk = local_mkt.get(d0)
            if mk is None:
                mk = [0, 0, 0, 0, 0.0]
                local_mkt[d0] = mk
            mk[0] += 1
            if pct_i > 0.0:
                mk[1] += 1
            if pct_i <= -9.5:
                mk[2] += 1
            if bool(zt_a[i - 1]) and float(C[i - 1]) > 0:
                mk[3] += 1
                mk[4] += (ci / float(C[i - 1]) - 1.0) * 100.0

            if is_loss or amt20_w[i] < 3000.0 or mv < 15.0 or mv > 500.0:
                continue

            d1 = dates[i + 1]
            sh0, z0 = sh_info.get(d0), z1k_info.get(d0)
            if not sh0 or not z0 or not (sh0["above20"] and z0["above20"]):
                continue
            sh1 = sh_info.get(d1) or {}
            sh_op = float(sh1.get("open_pct") or 0.0)
            try:
                wd1 = datetime.date.fromisoformat(d1).weekday()
            except Exception:
                wd1 = 2

            oi1, hi1, li1 = float(O[i + 1]), float(H[i + 1]), float(L[i + 1])
            if oi1 <= 0 or li1 <= 0:
                continue
            op_pct = (oi1 / ci - 1.0) * 100.0
            rel_sh = op_pct - sh_op
            is_zt_i = bool(zt_a[i])
            is_flat_i = abs(float(H[i]) - float(L[i])) <= max(0.01, ci * 0.001)
            is_flat_zt1 = _is_zt_day(oi1, hi1, ci) and abs(hi1 - li1) <= max(0.01, oi1 * 0.001)
            if is_flat_zt1:
                continue

            vr5_i = float(vr5_a[i]) if not math.isnan(vr5_a[i]) else 1.0
            tn_i = float(turn_a[i]) if not math.isnan(turn_a[i]) else 3.0
            udv_i = float(udv10_a[i]) if not math.isnan(udv10_a[i]) else 1.0
            vh_i = bool(vwh_a[i])
            ush_i = float(ush_a[i]) if not math.isnan(ush_a[i]) else 0.3
            p250_i = float(pos250_a[i])
            win_i = float(win_a[i])
            m60_i = float(ma60_a[i]) if not math.isnan(ma60_a[i]) else 0.0
            res_px = _calc_first_res_px(i, ci, H, m60_i, float(upk_a[i]))

            # 1) S1A（V28.5升级：温和放量1.2~2.0x + 站均价饱满阳） & S1B（V28.5升级：硬剔换手<2%死水）
            if (not is_zt_i) and wd1 != 4 and win_i <= 78.0:
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=False, is_low_val=is_low_val, mv=mv)
                if rk.get("passed") and rk["pool"] in v98.V25_CORE_POOLS:
                    if rk["pool"] != "ORTHO_QI":
                        if (1.2 <= vr5_i < 2.0) and vh_i and (ush_i < 0.25):
                            bp1 = oi1 if (-3.5 <= op_pct <= 1.0) else (min(oi1, round(ci * 0.988, 2)) if (1.0 < op_pct <= 1.5 and li1 <= round(ci * 0.988, 2)) else 0.0)
                            if bp1 > 0:
                                rec = _pack_18(i, rk.get("v156_score") or rk["score"], bp1, res_px)
                                if rec:
                                    s1a_tr.append(rec)
                                    if is_focus:
                                        focus_trades.append({"pool": "S1A", "d0": d0, "d1": d1, "bp": round(bp1, 2), "op": round(op_pct, 2), "m10": rec["m10"], "ex": rec["ex"]})
                    else:
                        if (tn_i >= 2.0) and (-3.5 <= op_pct <= 1.5) and (rel_sh >= -2.0):
                            bp1b = oi1 if op_pct <= -0.8 else (min(oi1, round(ci * 0.988, 2)) if li1 <= round(ci * 0.988, 2) else 0.0)
                            if bp1b > 0:
                                rec = _pack_18(i, rk.get("v156_score") or rk["score"], bp1b, res_px)
                                if rec:
                                    s1b_tr.append(rec)
                                    if is_focus:
                                        focus_trades.append({"pool": "S1B", "d0": d0, "d1": d1, "bp": round(bp1b, 2), "op": round(op_pct, 2), "m10": rec["m10"], "ex": rec["ex"]})

            # 2) S3 超短圣杯（80~83分）
            if (not is_zt_i) and (20.0 <= mv <= 500.0) and p250_i <= 55.0 and float(gain60_a[i]) <= 20.0 and sh_op <= 0.4 and (-3.5 <= op_pct <= 0.0):
                g60 = float(gain60_a[i])
                pk_i = float(mpk_a[i])
                dev_pk = ((ci - pk_i) / max(pk_i, 0.01) * 100.0) if pk_i > 0 else 0.0
                ov_i = float(ov212_a[i])
                rr_i = ((res_px / ci - 1.0) * 100.0) / 4.5
                scr_i = float(scr_a[i])
                lcnt_i = int(lights_a[i])
                ret5_i = (ci / float(C[i - 5]) - 1.0) * 100.0 if C[i - 5] > 0 else 0.0
                ret60_c = (ci / float(C[i - 60]) - 1.0) * 100.0 if C[i - 60] > 0 else 0.0
                g60_eff = min(g60, ret60_c)
                up_shd_p = max(0.0, (float(H[i]) - max(float(O[i]), ci)) / ci * 100.0)
                vr520 = (float(v5_a[i]) / float(v20_a[i])) if (not math.isnan(v5_a[i]) and not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                vt20 = (float(V[i]) / float(v20_a[i])) if (not math.isnan(v20_a[i]) and v20_a[i] > 0) else 1.0
                stall = bool(ret5_i >= 0.0 and max(vr520, vt20) >= 2.0 and up_shd_p > 3.0)
                ret20_s = (ci / float(C[i - 20]) - 1.0) * 100.0 if C[i - 20] > 0 else 0.0
                rs_ex = 0.65 * (ret20_s - sh0["ret20"]) + 0.35 * (ret60_c - sh0["ret60"])
                is_vr_dbl = (2.0 <= vr5_i <= 3.2)

                d1_s = (10 if g60_eff <= -10 else (8 if g60_eff <= 5 else (5 if g60_eff <= 20 else 2))) + (8 if p250_i <= 35 else 5) + (3 if dev_pk <= 0 else (2 if dev_pk <= 8 else (1 if dev_pk < 16 else 0)))
                d2_s = (9 if ov_i <= 10 else (6 if ov_i <= 16 else (2 if ov_i < 25 else 0))) + (7 if rr_i >= 2.0 else (4 if rr_i >= 1.4 else (2 if rr_i >= 0.9 else 0))) + (6 if win_i <= 45 else (4 if win_i <= 65 else (1 if win_i < 85 else 0))) + (6 if scr_i > 18 else (4 if scr_i > 14 else (2 if scr_i > 10 else 0)))
                b0 = (p250_i <= 55.0 and dev_pk <= 10.0 and g60 <= 20.0)
                b1 = (ov_i <= 16.0 and rr_i >= 1.4)
                if b0 and b1:
                    d3_s = 12 + (4 if (p250_i <= 35 and ov_i <= 10 and rr_i >= 2.0 and win_i <= 65) else (2 if (ov_i <= 10 and win_i <= 65) else 0)) + (4 if (udv_i >= 1.10 and not is_vr_dbl and not stall) else (1 if not stall else 0)) + (4 if (lcnt_i <= 4 and -5.0 <= rs_ex <= 6.0) else (2 if lcnt_i < 6 else 0))
                elif b0 or b1:
                    d3_s = 4 + (2 if (lcnt_i < 6 and not stall) else 0)
                else:
                    d3_s = 0
                pre_tot = min(85, d1_s + d2_s + d3_s + ((0 if stall else 6) + 6))
                if dev_pk >= 16.0 or win_i >= 88.0 or stall:
                    pre_tot = min(pre_tot, 50)
                if 80 <= pre_tot <= 83:
                    bp3 = oi1 if op_pct <= -0.5 else (min(oi1, round(ci * 0.985, 2)) if li1 <= round(ci * 0.985, 2) else 0.0)
                    if bp3 > 0:
                        rec = _pack_18(i, pre_tot, bp3, res_px)
                        if rec:
                            s3_tr.append(rec)
                            if is_focus:
                                focus_trades.append({"pool": "S3", "d0": d0, "d1": d1, "bp": round(bp3, 2), "op": round(op_pct, 2), "m10": rec["m10"], "ex": rec["ex"]})

            # 3) S2 首板纯锁（85~93分 + 换手3~10% + 挂-2.5%深吸）
            if is_zt_i and wd1 != 0 and (mv >= 19.0) and (A[i] / 10000.0 >= 8000.0) and (not is_flat_i) and (not bool(zt_a[i - 1])) and (not s2_core.is_f05_report_mine_date(d0)):
                m20_i = float(ma20_a[i]) if not math.isnan(ma20_a[i]) else ci * 2.0
                if ci > m20_i and (3.0 <= tn_i <= 10.0) and p250_i <= 78.0 and float(gain60_a[i]) <= 30.0:
                    prev_amp = (float(H[i - 20:i].max()) - float(L[i - 20:i].min())) / max(float(L[i - 20:i].min()), 1e-6) * 100.0
                    w_v = V[i - 59:i + 1]
                    tot_v = float(np.sum(w_v))
                    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) * 0.25
                    wc60 = (float(np.sum(w_v[typ_p <= ci * 1.005])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    ov60 = (float(np.sum(w_v[(typ_p > ci * 1.02) & (typ_p <= ci * 1.12)])) / tot_v * 100.0) if tot_v > 0 else 50.0
                    if (75.0 <= wc60 <= 96.5) and ov60 < 15.0 and prev_amp <= 26.0 and udv_i >= 1.15:
                        sc2 = min(round(90.0 - prev_amp * 0.35 + udv_i * 4.0 - ov60 * 0.35, 2), 99.0)
                        if (85.0 <= sc2 < 93.0) and (-3.5 <= op_pct <= 0.5) and (rel_sh <= 0.5) and li1 <= round(ci * 0.975, 2):
                            bp2 = min(oi1, round(ci * 0.975, 2))
                            rec = _pack_18(i, sc2, bp2, res_px)
                            if rec:
                                s2_tr.append(rec)
                                if is_focus:
                                    focus_trades.append({"pool": "S2", "d0": d0, "d1": d1, "bp": round(bp2, 2), "op": round(op_pct, 2), "m10": rec["m10"], "ex": rec["ex"]})

        focus_payload = None
        if is_focus and n >= 135:
            for _fi in range(130, n):
                if dates[_fi] < START_DATE:
                    continue
                _rk_f = v98.eval_engine_keyword(s, _fi, pick_kw_flags, is_loss=is_loss, is_low_val=is_low_val, mv=mv)
                if _rk_f.get("passed") and _rk_f["pool"] in v98.V25_CORE_POOLS:
                    focus_raw_cnt += 1
            li = n - 1
            ci_l = float(C[li])
            m60_l = float(ma60_a[li]) if not math.isnan(ma60_a[li]) else 0.0
            res_l = _calc_first_res_px(li, ci_l, H, m60_l, float(upk_a[li]))
            rk_l = v98.eval_engine_keyword(s, li, pick_kw_flags, is_loss=is_loss, is_low_val=is_low_val, mv=mv)
            s1_st = f"命中[{rk_l['pool']}] 分={rk_l.get('score', 0)}" if rk_l.get("passed") else f"未中({rk_l.get('reason', '-')[:24]})"
            p250_l = float(pos250_a[li])
            g60_l = float(gain60_a[li])
            pk_l = float(mpk_a[li])
            dev_pk_l = ((ci_l - pk_l) / max(pk_l, 0.01) * 100.0) if pk_l > 0 else 0.0
            ov_l = float(ov212_a[li])
            rr_l = ((res_l / ci_l - 1.0) * 100.0) / 4.5 if ci_l > 0 else 0.0
            win_l = float(win_a[li])
            scr_l = float(scr_a[li])
            lcnt_l = int(lights_a[li])
            vr5_l = float(vr5_a[li]) if not math.isnan(vr5_a[li]) else 1.0
            udv_l = float(udv10_a[li]) if not math.isnan(udv10_a[li]) else 1.0
            d1_l = (10 if g60_l <= -10 else (8 if g60_l <= 5 else (5 if g60_l <= 20 else 2))) + (8 if p250_l <= 35 else (5 if p250_l <= 55 else 2)) + (3 if dev_pk_l <= 0 else (2 if dev_pk_l <= 8 else (1 if dev_pk_l < 16 else 0)))
            d2_l = (9 if ov_l <= 10 else (6 if ov_l <= 16 else (2 if ov_l < 25 else 0))) + (7 if rr_l >= 2.0 else (4 if rr_l >= 1.4 else (2 if rr_l >= 0.9 else 0))) + (6 if win_l <= 45 else (4 if win_l <= 65 else (1 if win_l < 85 else 0))) + (6 if scr_l > 18 else (4 if scr_l > 14 else (2 if scr_l > 10 else 0)))
            b0_l = (p250_l <= 55.0 and dev_pk_l <= 10.0 and g60_l <= 20.0)
            b1_l = (ov_l <= 16.0 and rr_l >= 1.4)
            d3_l = (12 + (4 if (p250_l <= 35 and ov_l <= 10 and rr_l >= 2.0 and win_l <= 65) else 2) + (4 if udv_l >= 1.1 else 1) + (4 if lcnt_l <= 4 else 2)) if (b0_l and b1_l) else (4 if (b0_l or b1_l) else 0)
            s3_pre_l = min(85, d1_l + d2_l + d3_l + (0 if is_loss else 12))
            if is_loss:
                s3_pre_l = min(s3_pre_l, 35)
            sess_f = v98.get_session()
            focus_payload = (code_c, {
                "code": code_c,
                "name": str(q.get("name") or code_c),
                "mv": round(mv, 1),
                "bars": n,
                "date_span": f"{dates[0]}~{dates[-1]}",
                "raw_signal_cnt": focus_raw_cnt,
                "trades": focus_trades,
                "em_flow": _fetch_focus_em_flow(sess_f, code_c),
                "vwap_info": _fetch_focus_5d_vwap(sess_f, sym),
                "latest": {
                    "date": dates[li],
                    "close": round(ci_l, 2),
                    "pct": round(float(pct_a[li]) if not math.isnan(pct_a[li]) else 0.0, 2),
                    "turn": round(float(turn_a[li]) if not math.isnan(turn_a[li]) else 0.0, 2),
                    "vr5": round(vr5_l, 2),
                    "lights": lcnt_l,
                    "pos250": round(p250_l, 1),
                    "vwap_hold": bool(vwh_a[li]),
                    "win": round(win_l, 1),
                    "ov05": round(float(ov05_a[li]), 1),
                    "ov512": round(float(ov512_a[li]), 1),
                    "res_px": round(res_l, 2),
                    "dist_res_pct": round((res_l / ci_l - 1.0) * 100.0, 1) if ci_l > 0 else 0.0,
                    "s1_status": s1_st,
                    "s3_pre": int(s3_pre_l),
                    "s3_status": "入甜蜜带(80~83)" if (80 <= s3_pre_l <= 83) else ("84~85死水警戒" if s3_pre_l >= 84 else "未达80分"),
                    "s2_status": "今日涨停首板" if bool(zt_a[li]) else "非涨停",
                },
            })

        return (n, yrs_present, local_mkt, s1a_tr, s1b_tr, s3_tr, s2_tr, focus_payload)

    s1a_all, s1b_all, s3_all, s2_all = [], [], [], []
    shard_focus = {}
    shard_mkt = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    year_cov = defaultdict(int)
    stocks_ok = 0
    bars_total = 0

    with ThreadPoolExecutor(max_workers=max(4, workers)) as ex:
        futs = [ex.submit(_eval_one_stock, q) for q in shard_qs]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res is None:
                    continue
                nb, yset, lmkt, r1a, r1b, r3, r2, f_pay = res
                if f_pay is not None:
                    shard_focus[f_pay[0]] = f_pay[1]
                stocks_ok += 1
                bars_total += nb
                for yr in yset:
                    year_cov[yr] += 1
                for d, vec in lmkt.items():
                    acc = shard_mkt[d]
                    for k in range(5):
                        acc[k] += vec[k]
                s1a_all.extend(r1a)
                s1b_all.extend(r1b)
                s3_all.extend(r3)
                s2_all.extend(r2)
            except Exception:
                pass

    os.makedirs(SHARD_DIR, exist_ok=True)
    out_path = os.path.join(SHARD_DIR, f"shard_{shard_idx}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "shard_idx": shard_idx,
            "stocks_ok": stocks_ok,
            "bars_total": bars_total,
            "year_cov": dict(year_cov),
            "daily_mkt": dict(shard_mkt),
            "S1A": s1a_all,
            "S1B": s1b_all,
            "S3": s3_all,
            "S2": s2_all,
            "focus_reports": shard_focus,
        }, f, ensure_ascii=False)
    print(
        f"✅ V29.2 全套胜率+002788/002296专题分片 {shard_idx}/{shard_total} 完成（{time.time() - t0:.1f}s）| "
        f"股={stocks_ok} | K线={bars_total:,} | S1A={len(s1a_all)} / S1B={len(s1b_all)} / S3={len(s3_all)} / S2={len(s2_all)}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="V28.6 485万根6年全主板1~2日超短快刀×大牛骑龙实验室")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=20)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--max-stocks", type=int, default=0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()

    if args.merge:
        merge_and_generate_report()
    else:
        run_shard(args.shard_idx, args.shard_total, workers=args.workers, max_stocks=args.max_stocks)


if __name__ == "__main__":
    main()