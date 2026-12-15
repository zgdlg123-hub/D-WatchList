#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ 单票 P1 首板 12 项硬闸精确诊断脚本 (diag_p1_gates.py)
100% 物理隔离实盘代码、stock_pool.json 与个人持仓账本，只读排查输出报告并直推微信。
排查目标：巨轮智能(002031)、春兰股份(600854)，附镇海股份(603637)作参照。
"""

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import core_v98 as v98
import watch_dashboard as wd

TARGETS = [
    ("002031", "巨轮智能"),
    ("600854", "春兰股份"),
    ("603637", "镇海股份(对照)"),
]


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def send_pushplus(title: str, content: str) -> str:
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        return "未配置 PUSHPLUS_TOKEN（跳过微信推送）"
    tokens = [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]
    ok_cnt = 0
    last_msg = ""
    for tok in tokens:
        for att in range(3):
            try:
                body = json.dumps(
                    {"token": tok, "title": title[:95], "content": content, "template": "markdown"},
                    ensure_ascii=False,
                ).encode("utf-8")
                req = urllib.request.Request(
                    "https://www.pushplus.plus/send",
                    data=body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    res = json.loads(resp.read().decode("utf-8", errors="replace"))
                    code = res.get("code")
                    msg = str(res.get("msg") or "")
                    last_msg = f"code={code} msg={msg}"
                    if code == 200:
                        ok_cnt += 1
                        break
            except Exception as e:
                last_msg = str(e)
            if att < 2:
                time.sleep(38)
    return f"送达 {ok_cnt}/{len(tokens)} 个微信通道 ({last_msg})"


def hydrate_quote_if_preopen(q: dict, code: str, lv) -> tuple[dict, str]:
    q_use = dict(q or {})
    note = "腾讯原始快照"
    if (not q_use) or q_use.get("is_pre_open") or float(q_use.get("vol") or 0.0) <= 0.0:
        if lv is not None:
            lv._ensure_recent_loaded(days=60)
            gdf = lv._kline_by_code.get(code)
            if gdf is not None and len(gdf) >= 2:
                r1 = gdf.iloc[-1]
                r0 = gdf.iloc[-2]
                c1 = round(float(r1["close_raw"]), 2)
                c0 = round(float(r0["close_raw"]), 2)
                q_use["symbol"] = v98.code_to_symbol(code)
                q_use["code"] = code
                q_use.setdefault("name", code)
                q_use["open"] = round(float(r1["open_raw"]), 2)
                q_use["high"] = round(float(r1["high_raw"]), 2)
                q_use["low"] = round(float(r1["low_raw"]), 2)
                q_use["close"] = c1
                q_use["prev_close"] = c0
                q_use["vol"] = float(r1["vol"] or 0.0)
                q_use["amount"] = float(r1["amount"] or 0.0)
                q_use["date"] = str(r1["date"])[:10]
                q_use["zt_price"] = int(c0 * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0 if c0 > 0 else 0.0
                q_use["dt_price"] = int(c0 * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0 if c0 > 0 else 0.0
                ind_h = lv.latest_indicators_by_code.get(code) or {}
                tn_h = float(ind_h.get("turn_pct") or 0.0)
                if tn_h > 0 and float(q_use.get("turnover") or 0.0) <= 0.0:
                    q_use["turnover"] = round(tn_h, 2)
                meta_h = lv.meta_by_code.get(code) or {}
                if float(q_use.get("capital") or 0.0) <= 1.0 and float(meta_h.get("capital") or 0.0) > 1.0:
                    q_use["capital"] = float(meta_h["capital"])
                if float(q_use.get("float_mv") or 0.0) <= 0.0 and float(meta_h.get("float_mv") or 0.0) > 0.0:
                    q_use["float_mv"] = float(meta_h["float_mv"])
                q_use["is_pre_open"] = False
                note = f"盘前清零->本地库自愈({q_use['date']}, turn_snap={tn_h:.2f}%)"
    return q_use, note


def check_p1_pre(q: dict, p1_p: dict) -> tuple[bool, str]:
    c = float(q.get("close") or 0.0)
    pc = float(q.get("prev_close") or 0.0)
    h = float(q.get("high") or 0.0)
    l = float(q.get("low") or 0.0)
    zt_p = float(q.get("zt_price") or 0.0)
    amt = float(q.get("amount") or 0.0)
    t_raw = float(q.get("turnover") or 0.0)
    pct_v = (c - pc) / pc * 100.0 if pc > 0 else 0.0
    is_ow = abs(h - l) <= max(0.01, c * 0.001)
    is_zt_now = (
        (zt_p > 0 and c >= zt_p - 1e-4 and abs(c - h) < 1e-4)
        or (zt_p <= 0 and pct_v >= 9.45 and abs(c - h) <= max(0.01, c * 0.001))
    )
    min_px = float(p1_p.get("min_price", 2.5))
    min_amt = float(p1_p.get("min_amt_wan", 4000.0)) * 0.85e4
    t_lo = max(1.0, float(p1_p.get("turn_min", 3.0)) - 1.2)
    t_hi = float(p1_p.get("turn_max", 10.0)) + 2.0
    t_ok = (t_raw <= 0.0) or (t_lo <= t_raw <= t_hi)
    ok = bool(is_zt_now and (not is_ow) and c >= min_px and amt >= min_amt and t_ok)
    detail = (
        f"zt={is_zt_now}(C={c:.2f}/H={h:.2f}/ztP={zt_p:.2f}/pct={pct_v:.2f}%) | "
        f"notOW={not is_ow} | amt={amt/1e4:.0f}万(需>={min_amt/1e4:.0f}万) | "
        f"turn_raw={t_raw:.2f}%([{t_lo:.1f}~{t_hi:.1f}%] ok={t_ok})"
    )
    return ok, detail


def audit_p1_12_gates(df_in: pd.DataFrame, q: dict, idx_map: dict, has_real_amt: bool, overwrite_turn: bool, mode_name: str):
    df = df_in.copy()
    df = wd._append_live_quote_to_df(df, q)
    if overwrite_turn and float(q.get("turnover") or 0.0) > 0.0 and len(df) > 0:
        qd_chk = str(q.get("date") or "").strip()[:10]
        if (not qd_chk) or (qd_chk == str(df["date"].iloc[-1])[:10]):
            df.iloc[-1, df.columns.get_loc("turn_hist")] = float(q["turnover"])

    mv = float(q.get("float_mv") or 50.0)
    cap = float(q.get("capital") or 1.0)
    peer_name, peer_map = v98.get_peer_benchmark(mv)
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=cap,
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=has_real_amt,
        chip_lookback=300,
    )
    i = s["n"] - 1
    p1_cfg = v98.get_four_line_screener_params("P1_ZT_LOW")
    lc_d = ((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P1_ZT_LOW") or {}

    O, H, L, C, V, A = s["O"], s["H"], s["L"], s["C"], s["V"], s["A"]
    ref_c1 = float(C[i - 1]) if i >= 1 else 0.0
    ci, hi, li = float(C[i]), float(H[i]), float(L[i])
    zt_px = float(s["zt_price"][i])
    pct_i = float(s["pct"][i])
    avg_a20 = float(np.nan_to_num(v98.ma(A, 20)[i], nan=0.0))
    est_amt = float(s["est_amt"][i])
    a20_min = float(p1_cfg.get("min_avg_amt20_wan", 5000.0)) * 1e4
    amt_min = float(p1_cfg.get("min_amt_wan", 4000.0)) * 1e4
    px_min = float(p1_cfg.get("min_price", 2.5))

    bad_flags = {
        k: bool(s[k][i])
        for k in ("brk", "nuke", "mine_all", "bad_bomb", "ho_brk", "fake_bo", "r_lei", "r_zha", "r_po")
    }
    bad_hits = [k for k, v in bad_flags.items() if v]
    bad_g = bool(s["bad_arr"][i])
    liq_ok = bool((avg_a20 >= a20_min) and (est_amt >= amt_min) and (ci >= px_min) and (not bad_g))

    zt_strict = bool(s["zt"][i])
    not_ow = bool(abs(hi - li) > max(0.01, ci * 0.001))
    prev_zt = bool(s["zt"][i - 1]) if i >= 1 else False
    prev_pct = float(s["prev_pct_arr"][i])
    b_cnt = int(s["board_cnt"][i])
    zt3 = int(s["zt_cnt3"][i])
    ban_prev_pct = float(p1_cfg.get("ban_prev_pct_ge", 9.5))
    max_zt3 = int(p1_cfg.get("max_zt_cnt3", 1))
    pure1b_ok = bool((not prev_zt) and (b_cnt == 1) and (prev_pct < ban_prev_pct) and (zt3 <= max_zt3))

    g60 = float(s["gain60"][i])
    g60_max = float(p1_cfg.get("gain60_max", 25.0))
    g60_ok = bool(g60 <= g60_max)

    ov05 = float(s["ov05_fast"][i])
    ov05_max = float(p1_cfg.get("ov05_max", 15.0))
    ov05_ok = bool(ov05 <= ov05_max)

    turn_v = float(s["turn"][i])
    rturn_v = float(s["real_turn"][i])
    thist_last = float(df["turn_hist"].iloc[-1]) if pd.notna(df["turn_hist"].iloc[-1]) else float("nan")
    cap_turn_v = float(V[i] / max(cap, 1.0) * 100.0)
    t_min = float(p1_cfg.get("turn_min", 3.0))
    t_max = float(p1_cfg.get("turn_max", 10.0))
    turn_min_ok = bool(turn_v >= t_min)
    turn_max_ok = bool(turn_v <= t_max)

    eff_rd = float(s["eff_res_dist_arr"][i])
    b_lo = float(lc_d.get("buy_lo_pct", -2.5))
    b_hi = float(lc_d.get("buy_hi_pct", -1.0))
    mid_ratio = max(0.85, 1.0 + (b_lo + b_hi) / 200.0)
    dip_sp = round((100.0 + eff_rd) / mid_ratio - 100.0, 1)
    min_rd = float(p1_cfg.get("near_res_min_pct", lc_d.get("near_res_veto_pct", 4.0)))
    min_dip = float(p1_cfg.get("dip_real_space_min_pct", lc_d.get("dip_real_space_min_pct", 6.0)))
    space_ok = bool((round(eff_rd, 1) >= min_rd) and (dip_sp >= min_dip))

    # 拆解压力位组成
    tom_res = float(s["tom_res"][i])
    dist_res = (tom_res - ci) / max(ci, 0.001) * 100.0 if np.isfinite(tom_res) else 99.0
    hard_res = float(s["hard_res"][i]) if np.isfinite(s["hard_res"][i]) else float("nan")
    hard_dist = float(s["hard_dist_pct"][i]) if np.isfinite(s["hard_dist_pct"][i]) else 99.0
    ma60_i = float(s["ma60"][i]) if np.isfinite(s["ma60"][i]) else float("nan")
    ref_h20_i = float(s["ref_h20"][i]) if np.isfinite(s["ref_h20"][i]) else float("nan")
    chip_up_i = float(s["chip_up"][i]) if np.isfinite(s["chip_up"][i]) else float("nan")
    m120_i = float(s["m120"][i])
    m250_i = float(s["m250"][i])
    h60_i = float(s["h60"][i]) if np.isfinite(s["h60"][i]) else float("nan")
    ref_h60_i = float(s["h60"][i - 1]) if (i >= 1 and np.isfinite(s["h60"][i - 1])) else float("nan")

    zt90 = int(s["zt_prev90_arr"][i])
    scr_v = float(s["scr"][i])
    nf_v = float(s["net_flow"][i])
    min_zt90 = int(p1_cfg.get("min_zt90", 1))
    allow_brk0 = bool(p1_cfg.get("allow_scr_breakout_zt0", True))
    brk_scr = float(p1_cfg.get("breakout_scr_max", 16.0))
    gene_ok = bool((zt90 >= min_zt90) or (allow_brk0 and ((scr_v <= brk_scr) or (nf_v > 0.0))))

    new_hi60 = bool(s["new_hi60_arr"][i])
    pos250 = float(s["pos_250"][i])
    ban_nh60 = bool(p1_cfg.get("ban_new_high60", True))
    nh60_ok = bool((not new_hi60) or ((pos250 <= 52.0) and (scr_v <= brk_scr))) if ban_nh60 else True

    final_mask = bool(s["line_p1_zt_mask"][i])
    r0_val = float(s["r0_score_arr"][i])

    # 旧 F05_LOCK 对照
    f05_hits = wd._builtin_eval_f05_lock(
        df_ohlcv=df,
        code=str(q.get("code") or ""),
        name=str(q.get("name") or ""),
        float_mv=mv,
        free_turnover_pct=(float(q["turnover"]) if float(q.get("turnover") or 0.0) > 0 else None),
    )

    # deep_audit 压力对照
    res_stub = {
        "close": ci, "price": ci, "pct": pct_i, "turn": turn_v, "mv": mv,
        "raw_amt_wan": est_amt / 1e4, "amt_wan": est_amt / 1e4,
    }
    da = v98.build_chip_deep_audit(df_ohlcv=df, res=res_stub) or {}

    gates = [
        ("G01_流动性与排雷", liq_ok, f"20日均额={avg_a20/1e4:.0f}万(>={a20_min/1e4:.0f}) | 当日额={est_amt/1e4:.0f}万(>={amt_min/1e4:.0f}) | 价={ci:.4f}(>={px_min}) | bad={bad_hits or '无'}"),
        ("G02_严格涨停zt", zt_strict, f"C={ci:.4f} H={hi:.4f} prevC={ref_c1:.4f} zt_px={zt_px:.2f} (C-zt={ci-zt_px:+.5f}, |C-H|={abs(ci-hi):.5f}, pct={pct_i:.2f}%)"),
        ("G03_非一字板", not_ow, f"H-L={hi-li:.4f} (需>{max(0.01, ci*0.001):.4f})"),
        ("G04_四重纯首板", pure1b_ok, f"prev_zt={prev_zt} | board_cnt={b_cnt}(=1) | prev_pct={prev_pct:.2f}%(<{ban_prev_pct}) | zt_cnt3={zt3}(<={max_zt3})"),
        ("G05_60日涨幅", g60_ok, f"gain60={g60:.2f}% (需<={g60_max:.1f}%)"),
        ("G06_近0~5%套牢", ov05_ok, f"ov05_fast={ov05:.1f}% (需<={ov05_max:.1f}%)"),
        ("G07_换手下限", turn_min_ok, f"turn={turn_v:.3f}% (需>={t_min:.1f}%)"),
        ("G08_换手上限", turn_max_ok, f"turn={turn_v:.3f}% (需<={t_max:.1f}%) | real_turn={rturn_v:.3f}% | turn_hist={thist_last} | q_turn={q.get('turnover')} | V/cap={cap_turn_v:.3f}%"),
        ("G09_距压双硬闸", space_ok, f"eff_rd={eff_rd:.2f}%(>={min_rd:.1f}%) & dip_sp={dip_sp:.1f}%(>={min_dip:.1f}%) | dist_res={dist_res:.2f}%(tom={tom_res:.2f}) hard_dist={hard_dist:.2f}%(hard={hard_res:.2f}) ma60={ma60_i:.2f} ref_h20={ref_h20_i:.2f} chip_up={chip_up_i:.2f} m120={m120_i:.2f} m250={m250_i:.2f}"),
        ("G10_涨停基因/锁仓", gene_ok, f"zt_prev90={zt90}(>={min_zt90}) | scr={scr_v:.2f}(<={brk_scr}) | net_flow={nf_v:+.3f}(>0)"),
        ("G11_60日新高闸", nh60_ok, f"new_hi60={new_hi60} (C={ci:.4f} vs ref_h60={ref_h60_i:.4f}) | 豁免: pos250={pos250:.1f}%(<=52) & scr={scr_v:.2f}(<={brk_scr})"),
        ("G12_终审掩码", final_mask, f"line_p1_zt_mask={final_mask} | r0_score={r0_val:.1f} | 旧F05_LOCK={bool(f05_hits)} | deep_audit首压={da.get('first_res_px')}({da.get('first_res_src')}, +{da.get('up_space_pct')}%)"),
    ]
    failed = [g[0] for g in gates[:11] if not g[1]]
    return {
        "mode": mode_name,
        "last_date": str(df["date"].iloc[-1]),
        "bars": len(df),
        "final_mask": final_mask,
        "r0": r0_val,
        "f05_ok": bool(f05_hits),
        "failed": failed,
        "gates": gates,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-report", default="docs/diag_p1_gates_report.txt")
    ap.add_argument("--skip-push", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    v98.probe_em_once()
    v98.preload_peer_benchmarks(days=280)
    lv = v98.get_local_vault()

    idx_qts = v98.fetch_qt_batch(["sh000001"], allow_pre_open=True)
    idx_map, idx_info = v98.build_index_map(idx_qts.get("sh000001"))
    p1_p = v98.get_four_line_screener_params("P1_ZT_LOW")

    syms = [v98.code_to_symbol(c) for c, _ in TARGETS]
    raw_qts = v98.fetch_qt_batch(syms, allow_pre_open=True)

    lines = [
        "========================================================================",
        "🩺 D-WatchList V47.6+ 单票 P1 首板 12 项硬闸精确诊断报告",
        "========================================================================",
        f"生成时间(北京) : {bj_now_str()}",
        f"上证最新基准日 : {(idx_info or {}).get('date')} | 本地库存在={lv is not None} | 库最大日={(lv.manifest.get('trade_date_max') if lv else '无')}",
        f"P1 硬闸配置    : {json.dumps(p1_p, ensure_ascii=False)}",
        "",
    ]

    wx_bullets = []
    for code, label in TARGETS:
        sym = v98.code_to_symbol(code)
        q_raw = raw_qts.get(sym) or {}
        q_use, q_note = hydrate_quote_if_preopen(q_raw, code, lv)
        pre_ok, pre_detail = check_p1_pre(q_use, p1_p)

        lines.append("------------------------------------------------------------------------")
        lines.append(f"【{code} {label}】 快照来源: {q_note}")
        lines.append(
            f"  快照关键值 : date={q_use.get('date')} C={q_use.get('close')} prevC={q_use.get('prev_close')} "
            f"H={q_use.get('high')} L={q_use.get('low')} ztP={q_use.get('zt_price')} "
            f"turn={q_use.get('turnover')}% amt={float(q_use.get('amount') or 0)/1e4:.0f}万 "
            f"mv={q_use.get('float_mv')}亿 cap={float(q_use.get('capital') or 0):.0f}"
        )
        lines.append(f"  初筛 p1_pre: {'✅ PASS' if pre_ok else '❌ FAIL'} | {pre_detail}")

        # 分别取本地库 K 线 和 纯腾讯网络 K 线
        df_vault, src_v, has_amt_v = v98.fetch_daily_kline(sym, days=280, qfq=True)
        df_qq = v98.fetch_qq_kline(sym, days=280, qfq=True)

        runs = []
        if df_vault is not None and not df_vault.empty:
            runs.append(audit_p1_12_gates(df_vault, q_use, idx_map, has_amt_v, overwrite_turn=True, mode_name=f"M1_现役实盘口径({src_v}+覆写turn_hist)"))
            runs.append(audit_p1_12_gates(df_vault, q_use, idx_map, has_amt_v, overwrite_turn=False, mode_name=f"M2_02:25补丁前口径({src_v}+不覆写turn_hist)"))
        if df_qq is not None and not df_qq.empty:
            runs.append(audit_p1_12_gates(df_qq, q_use, idx_map, False, overwrite_turn=True, mode_name="M3_纯腾讯网络前复权(无float32库+覆写turn_hist)"))
            runs.append(audit_p1_12_gates(df_qq, q_use, idx_map, False, overwrite_turn=False, mode_name="M4_纯腾讯网络前复权(无float32库+不覆写turn_hist)"))

        wx_parts = []
        for r in runs:
            tag = "✅入池" if r["final_mask"] else f"❌卡在:{','.join(r['failed']) or '未知'}"
            lines.append(f"\n  >>> [{r['mode']}] bars={r['bars']} last={r['last_date']} => {tag} (r0={r['r0']:.1f}, 旧F05={r['f05_ok']})")
            for gname, gok, gval in r["gates"]:
                lines.append(f"      [{'PASS' if gok else 'FAIL'}] {gname:<14} | {gval}")
            wx_parts.append(f"{r['mode'][:2]}:{tag}")
        wx_bullets.append(f"- **{code} {label}**（`p1_pre={'PASS' if pre_ok else 'FAIL'}`）：" + " ｜ ".join(wx_parts))
        lines.append("")

    elapsed = time.time() - t0
    lines.append(f"诊断完成，耗时 {elapsed:.1f}s。")
    report_txt = "\n".join(lines) + "\n"

    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(report_txt, encoding="utf-8")
    print(report_txt, flush=True)

    wx_md = (
        "### 🩺 巨轮智能(002031) & 春兰股份(600854) P1 12项硬闸实测诊断\n"
        f"> 基准日 `{(idx_info or {}).get('date')}` | 耗时 **{elapsed:.1f}s** | M1=现役实盘 / M2=不覆写换手 / M3=纯腾讯+覆写 / M4=纯腾讯不覆写\n\n"
        + "\n".join(wx_bullets)
        + "\n\n> 👉 完整 12 项实测数值明细已入库 `docs/diag_p1_gates_report.txt` 并同步云盘，回 Gemini 发 **「看报告」** 立即逐项核对！"
    )
    if not args.skip_push:
        st = send_pushplus("🩺 002031/600854 P1首板12项硬闸实测卡点出炉", wx_md)
        print(f"[PushPlus] {st}", flush=True)


if __name__ == "__main__":
    main()
