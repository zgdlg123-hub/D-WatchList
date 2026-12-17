#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V48.0 前置科学定标 · 6年全主板「全24项人为死条件大普查 × 大盘冰点9模型去一刀切 × 320组宽进严出盲测」引擎
========================================================================================================
核心目标（100% 用 2021~2026 全主板 3278 股 × 1442 交易日真金白银数据说话，拒绝拍脑袋微调）：
1. 【揪出“选股池空空如也”的真凶】：
   - 量化统计每条战线在「现役18道死闸」vs「逐一拆除/松绑24项人为条件」下的【日均选出股数】、【有票可盯交易日占比%】与【真实账户净复利/盲测PF】。
   - 直接验证代码中发现的历史叠加矛盾：
     * P3 起势 `scr >= 14.0` 反向 Bug（把真正单峰密集锁仓好票全拦在门外，只放行发散筹码）；
     * P2 跳空 `L >= prev_H * 0.999` 昨高1分钱死锁 + `need_k >= 3` 同日共振死锁；
     * 星期死限行（P1禁周五 / P2禁周一）、`3~4灯` 窄缝、`4.2%~8.5%` 涨幅窄缝、`6.0%` 空间与 `ov05` 套牢阈值。
2. 【大盘冰点“去一刀切” 9 种风控模型正交 PK】：
   - 对比：M0(零大盘限制) / M1(仅避高潮第3天) / M2(仅跌停>=30股灾熔断+避高潮3) / M3(严冰点跌停>=25或涨<25%+避高潮3) /
     M4(柔性半仓不断炊：退潮/冰点日不关停，单仓50%->25%半仓出击+避高潮3) / M5(弱市仅掐尖R0>=60半仓) /
     M6(现役E3涨<35%或跌停>=15一刀切全停) / M7(旧代码残留G3指数破MA20一刀切红锁) / M8(解除P3冰点专属休战锁)。
3. 【320 组“有票选 + 高胜率 + 样本外真赚钱”帕累托前沿全网格穷举】：
   - 同时考核【有票可盯天数占比% / 日均备战池股数】与【2021-2023训练期 -> 2024-2026样本外盲测PF / 6年复利 / MaxDD】，
     用严格数学穷举定出 V48.0 彻底净仓重构的唯一科学规则！
"""

import argparse
import json
import os
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd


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


def sim_exit_plan_b_fast(st_tuple, buy_lidx: int, buy_gidx: int, entry_px: float, sell_slip: float = 0.30, friction: float = 0.20):
    o, h, l, c, ma5, is_zt, is_dt = st_tuple
    n = len(c)
    rem, gross, half_sold = 1.0, 0.0, False
    be_px = entry_px * 1.003
    auc_px = entry_px * 1.070
    sp_px = entry_px * 1.035
    nk_px = entry_px * 0.935
    st_px = entry_px * 0.970
    sm = max(0.92, 1.0 - sell_slip / 100.0)

    mtm = {0: c[buy_lidx] / entry_px}
    exit_local = buy_lidx

    for step in range(1, 10):
        idx = buy_lidx + step
        if idx >= n:
            gross += rem * (c[n - 1] * sm / entry_px - 1.0)
            rem, exit_local = 0.0, n - 1
            break
        exit_local = idx
        oi, hi, li, ci = o[idx], h[idx], l[idx], c[idx]
        m5 = ma5[idx] if not np.isnan(ma5[idx]) else 0.0
        zt_now, dt_now = bool(is_zt[idx]), bool(is_dt[idx])
        if dt_now and abs(hi - li) <= max(0.01, ci * 0.001):
            mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)
            continue

        if not half_sold:
            if oi <= nk_px:
                gross += rem * (oi * sm / entry_px - 1.0); rem = 0.0; break
            if (oi <= entry_px * 0.970) and (li <= oi * 0.995):
                gross += rem * (oi * 0.995 * sm / entry_px - 1.0); rem = 0.0; break
            if li <= nk_px and oi < sp_px:
                gross += rem * (nk_px * sm / entry_px - 1.0); rem = 0.0; break
            if hi >= auc_px:
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0); rem = 0.0; break
            if hi >= sp_px:
                gross += 0.5 * (max(oi, sp_px) * sm / entry_px - 1.0)
                rem, half_sold = 0.5, True

            if not half_sold:
                if (not zt_now) and (ci <= st_px or step >= 3):
                    gross += rem * (ci * sm / entry_px - 1.0); rem = 0.0; break
            else:
                if (not zt_now) and (step >= 3 or ci <= be_px or (m5 > 0 and ci < m5)):
                    gross += rem * (ci * sm / entry_px - 1.0); rem = 0.0; break
        else:
            if oi <= be_px:
                gross += rem * (oi * sm / entry_px - 1.0); rem = 0.0; break
            if li <= be_px:
                gross += rem * (be_px * sm / entry_px - 1.0); rem = 0.0; break
            if hi >= auc_px:
                gross += rem * (max(oi, auc_px) * sm / entry_px - 1.0); rem = 0.0; break
            if (not zt_now) and (step >= 3 or (m5 > 0 and ci < m5)):
                gross += rem * (ci * sm / entry_px - 1.0); rem = 0.0; break

        mtm[step] = 1.0 + gross + rem * (ci / entry_px - 1.0)

    if rem > 0:
        gross += rem * (c[exit_local] * sm / entry_px - 1.0)
    return buy_gidx + (exit_local - buy_lidx), gross * 100.0 - friction, mtm




def calibrate_hunters_6y_from_vault(
    merged: pd.DataFrame,
    all_dates: list,
    date_to_idx: dict,
    day_climax3: np.ndarray,
    tr_end_idx: int,
    out_radar_rules_path: str = "radar_rules_v1.json",
) -> tuple:
    """
    V49.0 盘中六大猎手形态 6 年全主板（2021~2026）零前视偏差真实胜率与盈亏比定标引擎：
    - 严格遵守 A 股 T+1 交割制度（T0 盘中触发买入后不可当日卖出，隔夜持至 T+1~T+3 走 SW3_MA5_H35 机械退出）；
    - 严格因果零偷看未来：所有触发条件仅依赖 T-1 收盘已知筹码/均线锚点 + T0 开盘价 o[t] + 盘中触及的确定性触发线 trig_px (h[t] >= trig_px)，
      一切触发后当日冲高回落、炸板大面、撬板失败再封跌停样本 100% 计入实盘成交，绝不用当日收盘 c[t] 事后筛赢家！
    - 双边摩擦：买入 +0.30% 滑点，卖出 -0.30% 滑点 + 0.20% 印花税佣金（复用 sim_exit_plan_b_fast）。
    """
    pat_specs = [
        ("AUCTION_GAP_GRAB", 1, "① 竞价爆量越峰", "09:26~09:38"),
        ("OPEN_DEEP_V_FLASH", 2, "② 早盘深V秒拉", "09:31~10:00"),
        ("BULLDOZER_W_BOTTOM", 3, "③ 推土机与W双底", "09:45~14:34"),
        ("COILED_BOX_BREAK", 4, "④ 窄箱横盘破顶", "10:00~14:34"),
        ("NEAR_BOARD_IGNITE", 5, "⑤ 临板倍量点火", "09:35~14:30"),
        ("DEEP_WATER_PRY", 6, "⑥ 深水撬板", "09:40~14:25"),
    ]
    raw_rets = {k: [] for k, _, _, _ in pat_specs}
    gated_rets = {k: [] for k, _, _, _ in pat_specs}
    gated_tr = {k: [] for k, _, _, _ in pat_specs}
    gated_oos = {k: [] for k, _, _, _ in pat_specs}

    for code, g in merged.groupby("code", sort=False):
        c_str = str(code).strip()
        if len(c_str) != 6 or not c_str.startswith(("600", "601", "603", "605", "000", "001", "002", "003")):
            continue
        dates = g["date"].to_numpy()
        n = len(dates)
        if n < 65:
            continue

        o = g["open_qfq"].to_numpy(dtype=np.float64)
        h = g["high_qfq"].to_numpy(dtype=np.float64)
        l = g["low_qfq"].to_numpy(dtype=np.float64)
        c = g["close_qfq"].to_numpy(dtype=np.float64)
        c_raw = g["close_raw"].to_numpy(dtype=np.float64)
        amt = g["amount"].fillna(0.0).to_numpy(dtype=np.float64)
        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        ma10 = g["ma10"].to_numpy(dtype=np.float64)
        ma20 = g["ma20"].to_numpy(dtype=np.float64)
        gain60 = g["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
        vr5 = g["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
        scr = g["scr"].fillna(20.0).to_numpy(dtype=np.float64)
        ov05 = g["ov05"].fillna(20.0).to_numpy(dtype=np.float64)
        eff_rd = g["eff_res_dist"].fillna(0.0).to_numpy(dtype=np.float64)
        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)

        st_tuple = (o, h, l, c, ma5, is_zt, is_dt)
        amt_wan = amt / 10000.0
        avg_amt20 = pd.Series(amt_wan).rolling(20, min_periods=20).mean().fillna(0.0).to_numpy(dtype=np.float64)

        prev_c = np.zeros(n, dtype=np.float64); prev_c[1:] = c[:-1]
        prev_h = np.zeros(n, dtype=np.float64); prev_h[1:] = h[:-1]
        prev_l = np.zeros(n, dtype=np.float64); prev_l[1:] = l[:-1]
        prev_ma5 = np.zeros(n, dtype=np.float64); prev_ma5[1:] = ma5[:-1]
        prev_ma10 = np.zeros(n, dtype=np.float64); prev_ma10[1:] = ma10[:-1]
        prev_ma20 = np.zeros(n, dtype=np.float64); prev_ma20[1:] = ma20[:-1]
        prev_ov05 = np.full(n, 99.0, dtype=np.float64); prev_ov05[1:] = ov05[:-1]
        prev_scr = np.full(n, 30.0, dtype=np.float64); prev_scr[1:] = scr[:-1]
        prev_g60 = np.zeros(n, dtype=np.float64); prev_g60[1:] = gain60[:-1]
        prev_vr5 = np.ones(n, dtype=np.float64); prev_vr5[1:] = vr5[:-1]
        prev_a20 = np.zeros(n, dtype=np.float64); prev_a20[1:] = avg_amt20[:-1]
        prev_rd = np.zeros(n, dtype=np.float64); prev_rd[1:] = eff_rd[:-1]
        prev_zt = np.zeros(n, dtype=bool); prev_zt[1:] = is_zt[:-1]
        prev_dt = np.zeros(n, dtype=bool); prev_dt[1:] = is_dt[:-1]

        pct = np.where(prev_c > 1e-6, (c - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        prev_pct = np.zeros(n, dtype=np.float64); prev_pct[1:] = pct[:-1]
        open_pct = np.where(prev_c > 1e-6, (o - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)

        # T-1 已知的 3.8% 因果第一压力位价格锚点
        prev_res_px = np.where(prev_rd > 0.1, prev_c * (1.0 + prev_rd / 100.0), prev_c * 1.12)
        hhv10_h = pd.Series(h).shift(1).rolling(10, min_periods=10).max().fillna(999999.0).to_numpy(dtype=np.float64)
        llv10_l = pd.Series(l).shift(1).rolling(10, min_periods=10).min().fillna(0.0).to_numpy(dtype=np.float64)
        box10_amp = np.where(llv10_l > 1e-6, (hhv10_h - llv10_l) / np.maximum(llv10_l, 1e-6) * 100.0, 99.0)

        not_ow_up = ~((is_zt) & (np.abs(h - l) <= np.maximum(0.01, c * 0.001)))
        not_ow_dn = ~((is_dt) & (np.abs(h - l) <= np.maximum(0.01, c * 0.001)))
        base_ok = (~is_st) & (c_raw >= 2.5) & (prev_c > 0) & (o > 0) & (prev_a20 >= 3500.0)

        # 6 大猎手零前视因果触发掩码与触发执行价 trig_px
        m_auc = base_ok & not_ow_up & (~prev_zt) & (open_pct >= 1.2) & (open_pct <= 6.8) & (o >= prev_h * 1.001) & (prev_pct >= 1.2) & (prev_vr5 >= 1.15)
        m_dv = base_ok & not_ow_up & (open_pct >= -4.5) & (open_pct <= -1.5) & (prev_c >= prev_ma20) & (h >= prev_c * 1.012)
        m_bdz = base_ok & not_ow_up & (~prev_zt) & (prev_c >= prev_ma10) & (prev_ma10 >= prev_ma20 * 0.995) & (prev_l >= prev_ma20 * 0.985) & (prev_pct >= -3.2) & (prev_pct <= 3.5) & (open_pct >= -1.0) & (open_pct <= 2.0) & (h >= np.maximum(o * 1.018, prev_c * 1.026))
        m_box = base_ok & not_ow_up & (~prev_zt) & (box10_amp <= 9.5) & (o <= hhv10_h * 1.015) & (open_pct >= -1.5) & (h >= np.maximum(o * 1.005, hhv10_h * 1.004))
        m_ign = base_ok & not_ow_up & (~prev_zt) & (open_pct >= -1.5) & (open_pct <= 4.5) & (prev_c >= prev_ma5) & (h >= prev_c * 1.072)
        m_pry = base_ok & not_ow_dn & (open_pct >= -9.9) & (open_pct <= -6.2) & (h >= o * 1.042)

        pat_masks = [
            ("AUCTION_GAP_GRAB", m_auc, o),
            ("OPEN_DEEP_V_FLASH", m_dv, prev_c * 1.012),
            ("BULLDOZER_W_BOTTOM", m_bdz, np.maximum(o * 1.018, prev_c * 1.026)),
            ("COILED_BOX_BREAK", m_box, np.maximum(o * 1.005, hhv10_h * 1.004)),
            ("NEAR_BOARD_IGNITE", m_ign, prev_c * 1.072),
            ("DEEP_WATER_PRY", m_pry, o * 1.042),
        ]

        for p_key, p_mask, p_trig_arr in pat_masks:
            idxs = np.where(p_mask)[0]
            if len(idxs) == 0:
                continue
            for t in idxs:
                if t < 60 or t >= n - 1:
                    continue
                gi = date_to_idx.get(str(dates[t]))
                if gi is None:
                    continue
                trig_px = float(p_trig_arr[t])
                if trig_px <= 0 or h[t] < trig_px - 1e-6:
                    continue
                entry_px = trig_px * 1.003
                _, net_ret, _ = sim_exit_plan_b_fast(st_tuple, int(t), int(gi), entry_px, sell_slip=0.30, friction=0.20)
                ret_pct = float(net_ret)
                raw_rets[p_key].append(ret_pct)

                # 严格因果检验【防飞刀 4 道硬闸】（仅用 T-1 已知锚点 + 触发点价位 + M1+ 总闸，零未来函数）
                # 硬闸1：距因果压力空间 >=3.8% & ov05<=18%（或越峰突破压力且 ov05<=20%）& 20日均额>=6000万
                if prev_a20[t] < 6000.0:
                    continue
                res_t = float(prev_res_px[t])
                crossed = trig_px >= res_t * 1.003
                sp_res = ((res_t - trig_px) / trig_px * 100.0) if res_t > trig_px else 12.0
                if crossed:
                    if prev_ov05[t] > 20.0:
                        continue
                else:
                    if sp_res < 3.8 or prev_ov05[t] > 18.0:
                        continue

                # 硬闸2：60日涨幅<=52% & 距MA10乖离<=11.5% & T-1非跌停连杀核按钮
                m10_t = float(prev_ma10[t]) if not np.isnan(prev_ma10[t]) else 0.0
                m10_bias = ((trig_px - m10_t) / m10_t * 100.0) if m10_t > 0 else 0.0
                if prev_g60[t] > 52.0 or m10_bias > 11.5 or prev_dt[t]:
                    continue

                # 硬闸3 & 硬闸4：趋势与承接结构健康（T-1收盘站在MA20上方或窄箱筹码SCR<=16，且 M1+ 非高潮第3天硬停）
                if bool(day_climax3[gi]):
                    continue
                if p_key != "DEEP_WATER_PRY":
                    if np.isnan(prev_ma20[t]) or prev_c[t] < prev_ma20[t] * 0.985:
                        continue
                else:
                    if np.isnan(prev_ma20[t]) or prev_c[t] < prev_ma20[t] * 1.01 or prev_scr[t] > 16.5:
                        continue

                gated_rets[p_key].append(ret_pct)
                if gi <= tr_end_idx:
                    gated_tr[p_key].append(ret_pct)
                else:
                    gated_oos[p_key].append(ret_pct)

    def _calc_stats(arr_list: list) -> dict:
        if not arr_list:
            return {"n": 0, "wr": 0.0, "avg_w": 0.0, "avg_l": 0.0, "plr": 0.0, "pf": 0.0, "exp": 0.0}
        a = np.array(arr_list, dtype=np.float64)
        wins = a[a > 0]
        losses = a[a <= 0]
        wr = float(len(wins)) / float(len(a)) * 100.0
        avg_w = float(wins.mean()) if len(wins) > 0 else 0.0
        avg_l_abs = float(np.abs(losses[losses < 0]).mean()) if np.any(losses < 0) else 0.01
        plr = (avg_w / avg_l_abs) if avg_l_abs > 1e-6 else 0.0
        sum_w = float(wins.sum()) if len(wins) > 0 else 0.0
        sum_l = float(np.abs(losses.sum())) if len(losses) > 0 else 0.01
        pf = (sum_w / sum_l) if sum_l > 1e-6 else 0.0
        exp = float(a.mean())
        return {
            "n": int(len(a)),
            "wr": round(wr, 2),
            "avg_w": round(avg_w, 2),
            "avg_l": round(-avg_l_abs, 2),
            "plr": round(plr, 2),
            "pf": round(pf, 2),
            "exp": round(exp, 2),
        }

    table_rows = []
    out_patterns = {}
    for p_key, p_id, p_cn, p_win in pat_specs:
        st_raw = _calc_stats(raw_rets[p_key])
        st_gat = _calc_stats(gated_rets[p_key])
        st_tr = _calc_stats(gated_tr[p_key])
        st_oos = _calc_stats(gated_oos[p_key])
        pf_lift = round(st_gat["pf"] - st_raw["pf"], 2)
        wr_lift = round(st_gat["wr"] - st_raw["wr"], 2)
        is_core_right = p_key in ("AUCTION_GAP_GRAB", "OPEN_DEEP_V_FLASH", "BULLDOZER_W_BOTTOM", "COILED_BOX_BREAK")
        if st_gat["pf"] >= 1.20 and st_oos["pf"] >= 1.08:
            tier = "S_CORE_RIGHT_SIDE"
            push_ok = True
        elif st_gat["pf"] >= 1.02 and st_gat["exp"] > 0.0:
            tier = "A_POSITIVE_RIGHT_SIDE"
            push_ok = True
        elif is_core_right or (p_key == "NEAR_BOARD_IGNITE" and st_gat["pf"] >= 0.90):
            tier = "B_FLOW_CONFIRMED_RIGHT_SIDE"
            push_ok = True
        else:
            tier = "C_HIGH_RISK_KNIFE_GUARD"
            push_ok = False

        out_patterns[p_key] = {
            "id": p_id,
            "name_cn": p_cn,
            "window_cst": p_win,
            "n_trades_6y": st_gat["n"],
            "win_rate_pct": st_gat["wr"],
            "avg_win_pct": st_gat["avg_w"],
            "avg_loss_pct": st_gat["avg_l"],
            "profit_loss_ratio": st_gat["plr"],
            "profit_factor": st_gat["pf"],
            "avg_net_ret_pct": st_gat["exp"],
            "train_21_23_n": st_tr["n"],
            "train_21_23_win_rate_pct": st_tr["wr"],
            "train_21_23_pf": st_tr["pf"],
            "oos_24_26_n": st_oos["n"],
            "oos_24_26_win_rate_pct": st_oos["wr"],
            "oos_24_26_pf": st_oos["pf"],
            "raw_no_gate_n": st_raw["n"],
            "raw_no_gate_win_rate_pct": st_raw["wr"],
            "raw_no_gate_plr": st_raw["plr"],
            "raw_no_gate_pf": st_raw["pf"],
            "gate_lift_win_rate_pct": wr_lift,
            "gate_lift_pf_delta": pf_lift,
            "tier": tier,
            "push_eligible": push_ok,
        }
        table_rows.append({
            "猎手形态": p_cn,
            "裸追样本": st_raw["n"],
            "裸追胜率%": st_raw["wr"],
            "裸追PF": st_raw["pf"],
            "4闸样本": st_gat["n"],
            "基准胜率%": st_gat["wr"],
            "均盈%": st_gat["avg_w"],
            "均亏%": st_gat["avg_l"],
            "盈亏比": st_gat["plr"],
            "4闸PF": st_gat["pf"],
            "单笔期望%": st_gat["exp"],
            "盲测胜率%": st_oos["wr"],
            "盲测PF": st_oos["pf"],
            "定级": "🟢准推" if push_ok else "🔴禁推排雷",
        })

    df_hunters = pd.DataFrame(table_rows)

    if out_radar_rules_path and os.path.isfile(out_radar_rules_path):
        try:
            with open(out_radar_rules_path, "r", encoding="utf-8") as rf:
                rr_obj = json.load(rf)
            n_mb = int(merged["code"].astype(str).str.startswith(("600", "601", "603", "605", "000", "001", "002", "003")).sum() > 0 and merged["code"].nunique() or 0)
            rr_obj["updated_at"] = bj_now_str()
            rr_obj["hunter_6y_benchmarks"] = {
                "calibration_status": "VERIFIED_6Y_MAINBOARD_VAULT",
                "calibration_engine": "quick_lab_6y.py#calibrate_hunters_6y_from_vault (zero-lookahead causal trigger + T+1 SW3 exit)",
                "friction_model": "T+1 settlement + SW3_MA5_H35 mechanical exit + bilateral 0.30% slippage + 0.20% fee",
                "calibrated_at": bj_now_str(),
                "vault_date_range": f"{all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)} trade days)",
                "vault_mainboard_stocks": n_mb,
                "patterns": out_patterns,
            }
            with open(out_radar_rules_path, "w", encoding="utf-8") as wf:
                json.dump(rr_obj, wf, ensure_ascii=False, indent=2)
                wf.write("\n")
        except Exception as exc:
            print(f"[warn] 写入 {out_radar_rules_path} 失败: {exc}", flush=True)

    return df_hunters, out_patterns


def load_wide_vectorized_features(vault_dir: Path, start_year: int = 2021, out_radar_rules: str = 'radar_rules_v1.json'):
    """
    构建超宽底座并转成连续 1D NumPy 向量矩阵，使单次 6 年全市场选股+仿真仅需 ~1 毫秒！
    """
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    k_files = [f for f in k_files if int(f.stem.replace("kline_", "")[:4]) >= start_year - 1]
    if not k_files:
        raise FileNotFoundError(f"未在 {vault_dir} 找到 kline_*.parquet")

    k_cols = [
        "code", "date",
        "open_raw", "high_raw", "low_raw", "close_raw",
        "open_qfq", "high_qfq", "low_qfq", "close_qfq",
        "vol", "amount", "is_zt", "is_dt", "is_st_day",
    ]
    kdf = pd.concat([pd.read_parquet(f, columns=k_cols) for f in k_files], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)

    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not ind_files:
        raise FileNotFoundError(f"未在 {vault_dir} 找到 indicators_*.parquet")
    ind_cols = [
        "code", "date",
        "ma5", "ma10", "ma20", "ma60", "ma120", "ma250", "bbi",
        "pos_250", "gain60", "amp20",
        "vr5", "turn_pct", "alpha_id",
        "winner", "scr", "ov05", "lights", "r0_score", "eff_res_dist", "sig_bits",
    ]
    idf = pd.concat([pd.read_parquet(f, columns=ind_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(subset=["code", "date"], keep="last")

    merged = kdf.merge(idf, on=["code", "date"], how="left").sort_values(["code", "date"]).reset_index(drop=True)

    all_dates = sorted(d for d in merged["date"].unique().tolist() if d >= f"{start_year}-01-01")
    n_days = len(all_dates)
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    wd_by_idx = np.array([datetime.strptime(d, "%Y-%m-%d").isoweekday() for d in all_dates], dtype=np.int16)

    # 构建逐日大盘情绪向量 (长度 n_days)
    day_climax3 = np.zeros(n_days, dtype=bool)
    day_ice_break = np.zeros(n_days, dtype=bool)
    day_retreat35 = np.zeros(n_days, dtype=bool)
    day_sev25 = np.zeros(n_days, dtype=bool)
    day_crash30 = np.zeros(n_days, dtype=bool)
    day_g3_frz = np.zeros(n_days, dtype=bool)
    day_ice_raw = np.zeros(n_days, dtype=bool)
    day_below_ma20 = np.zeros(n_days, dtype=bool)

    bp = vault_dir / "market_breadth_6y.parquet"
    if bp.exists():
        bdf = pd.read_parquet(bp).sort_values("date").reset_index(drop=True)
        b_dates = bdf["date"].astype(str).str.slice(0, 10).tolist()
        dt_arr = bdf["dt_cnt"].fillna(0).to_numpy(dtype=int) if "dt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        zt_arr = bdf["zt_cnt"].fillna(0).to_numpy(dtype=int) if "zt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        up_arr = bdf["up_ratio"].fillna(50.0).to_numpy(dtype=float) if "up_ratio" in bdf.columns else np.full(len(bdf), 50.0)
        ice_arr = bdf["is_ice_point"].fillna(False).to_numpy(dtype=bool) if "is_ice_point" in bdf.columns else ((dt_arr >= 25) | (up_arr <= 30.0))
        for i, d_s in enumerate(b_dates):
            gi = date_to_idx.get(d_s)
            if gi is None:
                continue
            is_hot = lambda j: (j >= 0) and (up_arr[j] >= 58.0 or zt_arr[j] >= 60)
            day_climax3[gi] = bool(i >= 2 and is_hot(i) and is_hot(i - 1) and is_hot(i - 2))
            had_ice = any((i - lag >= 0) and (ice_arr[i - lag] or dt_arr[i - lag] >= 20 or up_arr[i - lag] <= 32.0) for lag in (1, 2, 3))
            day_ice_break[gi] = bool(had_ice and (up_arr[i] >= 45.0) and (dt_arr[i] < 15))
            day_retreat35[gi] = bool(dt_arr[i] >= 15 or up_arr[i] < 35.0)
            day_sev25[gi] = bool(dt_arr[i] >= 25 or up_arr[i] < 25.0)
            day_crash30[gi] = bool(dt_arr[i] >= 30)
            day_g3_frz[gi] = bool(up_arr[i] < 30.0 or dt_arr[i] >= 21)
            day_ice_raw[gi] = bool(ice_arr[i] or dt_arr[i] >= 25 or up_arr[i] <= 30.0)

    # 估算双指数破 MA20 状态（优先读 benchmarks_6y.parquet，否则用全主板等权指数 MA20 精确还原）
    bmp = vault_dir / "benchmarks_6y.parquet"
    got_bmk = False
    if bmp.exists():
        try:
            bmk = pd.read_parquet(bmp)
            c_col = next((c for c in ("symbol", "code") if c in bmk.columns), None)
            p_col = next((c for c in ("close", "close_raw", "close_qfq") if c in bmk.columns), None)
            if c_col and p_col:
                for sym_k in ("000001", "000852"):
                    sub = bmk[bmk[c_col].astype(str).str.contains(sym_k)].sort_values("date")
                    if len(sub) >= 30:
                        sc = sub[p_col].to_numpy(dtype=np.float64)
                        sma20 = pd.Series(sc).rolling(20, min_periods=20).mean().bfill().to_numpy(dtype=np.float64)
                        for ds, cv, mv in zip(sub["date"].astype(str).str.slice(0, 10), sc, sma20):
                            gi = date_to_idx.get(ds)
                            if gi is not None and cv < mv:
                                day_below_ma20[gi] = True
                        got_bmk = True
        except Exception:
            pass
    if not got_bmk:
        # 用全主板每日均价曲线还原市场 20 日均线破位日
        mkt_s = kdf.groupby("date")["close_qfq"].mean().sort_index()
        mkt_ma20 = mkt_s.rolling(20, min_periods=10).mean()
        for ds, is_blw in (mkt_s < mkt_ma20).items():
            gi = date_to_idx.get(str(ds)[:10])
            if gi is not None and bool(is_blw):
                day_below_ma20[gi] = True

    stock_arrays = {}
    wide_cands = []

    for code, g in merged.groupby("code", sort=False):
        dates = g["date"].to_numpy()
        n = len(dates)
        if n < 65:
            continue

        o = g["open_qfq"].to_numpy(dtype=np.float64)
        h = g["high_qfq"].to_numpy(dtype=np.float64)
        l = g["low_qfq"].to_numpy(dtype=np.float64)
        c = g["close_qfq"].to_numpy(dtype=np.float64)
        c_raw = g["close_raw"].to_numpy(dtype=np.float64)
        h_raw = g["high_raw"].to_numpy(dtype=np.float64)
        vol = g["vol"].fillna(0.0).to_numpy(dtype=np.float64)
        amt = g["amount"].fillna(0.0).to_numpy(dtype=np.float64)

        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        ma10 = g["ma10"].to_numpy(dtype=np.float64)
        ma20 = g["ma20"].to_numpy(dtype=np.float64)
        ma120 = g["ma120"].fillna(0.0).to_numpy(dtype=np.float64)
        ma250 = g["ma250"].fillna(0.0).to_numpy(dtype=np.float64)
        bbi = g["bbi"].to_numpy(dtype=np.float64)

        pos250 = g["pos_250"].fillna(50.0).to_numpy(dtype=np.float64)
        gain60 = g["gain60"].fillna(0.0).to_numpy(dtype=np.float64)
        amp20 = g["amp20"].fillna(0.0).to_numpy(dtype=np.float64)
        vr5 = g["vr5"].fillna(1.0).to_numpy(dtype=np.float64)
        turn = g["turn_pct"].fillna(0.0).to_numpy(dtype=np.float64)
        winner = g["winner"].fillna(50.0).to_numpy(dtype=np.float64)
        scr = g["scr"].fillna(20.0).to_numpy(dtype=np.float64)
        ov05 = g["ov05"].fillna(20.0).to_numpy(dtype=np.float64)
        lights = g["lights"].fillna(0).to_numpy(dtype=np.int16)
        r0 = g["r0_score"].fillna(50.0).to_numpy(dtype=np.float64)
        eff_rd = g["eff_res_dist"].fillna(0.0).to_numpy(dtype=np.float64)
        sig_bits = g["sig_bits"].fillna(0).to_numpy(dtype=np.int32)

        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)

        stock_arrays[code] = (o, h, l, c, ma5, is_zt, is_dt)

        amt_wan = amt / 10000.0
        avg_amt20_wan = pd.Series(amt_wan).rolling(20, min_periods=20).mean().fillna(0.0).to_numpy(dtype=np.float64)

        prev_c = np.zeros(n, dtype=np.float64); prev_c[1:] = c[:-1]
        prev_h = np.zeros(n, dtype=np.float64); prev_h[1:] = h[:-1]
        pct = np.where(prev_c > 1e-6, (c - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        prev_pct = np.zeros(n, dtype=np.float64); prev_pct[1:] = pct[:-1]
        open_pct_t0 = np.where(prev_c > 1e-6, (o - prev_c) / np.maximum(prev_c, 1e-6) * 100.0, 0.0)
        gap_vs_prev_h = np.where(prev_h > 1e-6, (o / np.maximum(prev_h, 1e-6) - 1.0) * 100.0, -99.0)
        gap_vs_prev_c = open_pct_t0

        amp_diff = np.maximum(h - l, 0.001)
        hold_rate = (c - l) / amp_diff
        upper_shd = (h - np.maximum(o, c)) / amp_diff
        raw_vwap = np.where((vol > 0) & (amt > 0), amt / np.maximum(vol * 100.0, 1e-6), -1.0)
        vwap = np.where((raw_vwap >= l * 0.99) & (raw_vwap <= h * 1.01), raw_vwap, (h + l + o + c) * 0.25)

        pos_flow = np.where(h > l, ((c - l) - (h - c)) / amp_diff, np.where(c >= prev_c, 1.0, -1.0))
        vwap_flow = np.where(h > l, np.clip((c - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(c >= prev_c, 1.0, -1.0))
        net_flow = pos_flow * 0.6 + vwap_flow * 0.4

        zt_like = is_zt | ((pct >= 9.5) & (np.abs(c - h) <= np.maximum(0.02, c * 0.002)))
        zt_cnt3 = pd.Series(zt_like.astype(np.int16)).rolling(3, min_periods=1).sum().to_numpy(dtype=np.int16)
        zt_prev90 = pd.Series(is_zt.astype(np.int16)).shift(1).rolling(90, min_periods=1).sum().fillna(0).to_numpy(dtype=np.int16)

        ref_h60 = pd.Series(h).shift(1).rolling(60, min_periods=20).max().fillna(999999.0).to_numpy(dtype=np.float64)
        ref_h20 = pd.Series(h).shift(1).rolling(20, min_periods=10).max().fillna(999999.0).to_numpy(dtype=np.float64)
        ref_hhv_c5 = pd.Series(c).shift(1).rolling(5, min_periods=3).max().fillna(999999.0).to_numpy(dtype=np.float64)
        new_hi60 = c > ref_h60

        prev_c_raw = np.zeros(n, dtype=np.float64); prev_c_raw[1:] = c_raw[:-1]
        zt_px_raw = np.floor(prev_c_raw * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
        touch_fail = (prev_c_raw > 0) & (h_raw >= zt_px_raw - 1e-4) & (c_raw < zt_px_raw - 1e-4)
        prev_bbi = np.zeros(n, dtype=np.float64); prev_bbi[1:] = bbi[:-1]
        brk = (prev_c >= prev_bbi) & (c < bbi) & (c < o) & ((pct <= -2.0) | ((c < bbi * 0.982) & (vr5 >= 1.35)))
        nuke = (prev_c >= prev_bbi) & (open_pct_t0 <= -2.5) & (c < vwap) & (c < prev_c * 0.985)
        ho_brk = (~is_zt) & (~touch_fail) & (open_pct_t0 >= 4.0) & (c < o) & (c < vwap)
        div1 = (~is_zt) & (turn >= 20.0) & ((c < o) | (upper_shd >= 0.38) | (pct < 3.0))
        div2 = (~is_zt) & ((((h - l) / np.maximum(prev_c, 0.001) * 100.0 >= 4.5) & (upper_shd >= 0.48) & (c < vwap) & (vr5 >= 1.5)) | ((c < o) & (pct <= -2.5) & (vr5 >= 1.4) & (c < vwap)))
        bad_g = brk | nuke | touch_fail | ho_brk | div1 | div2

        has_gong = (~is_zt) & (c > o) & (pct >= 4.5) & (upper_shd < 0.22) & (hold_rate >= 0.72) & (c > ref_hhv_c5) & (c > ma5) & (ma5 >= ma10) & (ma10 >= ma20)
        has_tu = (~is_zt) & (c > o) & (pct >= 2.5) & (pct <= 6.8) & (upper_shd < 0.25) & (c > ref_h20) & (gain60 <= 32.0)
        m120_prev5 = np.concatenate((ma120[:5], ma120[:-5])) if n > 5 else ma120.copy()
        m250_prev5 = np.concatenate((ma250[:5], ma250[:-5])) if n > 5 else ma250.copy()
        big_press = (
            ((ma120 > c) & (ma120 < m120_prev5) & ((ma120 - c) / np.maximum(c, 0.01) < 0.05))
            | ((ma250 > c) & (ma250 < m250_prev5) & ((ma250 - c) / np.maximum(c, 0.01) < 0.05))
        )

        not_ow = np.abs(h - l) > np.maximum(0.01, c * 0.001)
        prev_zt = np.zeros(n, dtype=bool); prev_zt[1:] = zt_like[:-1]
        abv_short = ((~np.isnan(ma5)) & (c >= ma5)) | ((~np.isnan(ma10)) & (c >= ma10))

        # 客观物理底线（已由 440 组流动性穷举锁定 >=5000/4000万）
        phys_base = (~is_st) & (c_raw >= 2.5) & (avg_amt20_wan >= 5000.0) & (amt_wan >= 4000.0) & (~bad_g)

        p1_wide = phys_base & is_zt & not_ow & (~prev_zt) & (prev_pct < 9.5) & (zt_cnt3 <= 1) & (turn >= 1.5) & (turn <= 16.0)
        p2_wide = phys_base & (~is_zt) & (prev_h > 0) & (
            ((gap_vs_prev_h >= 0.3) & (l >= prev_h * 0.992))
            | ((gap_vs_prev_c >= 1.5) & (l >= prev_c * 1.002))
        ) & (c >= o * 0.98) & (turn >= 1.5) & (turn <= 14.0)
        p3_wide = phys_base & (~is_zt) & (c > o) & (c >= vwap) & abv_short & (pct >= 2.5) & (pct <= 9.3) & (turn >= 1.8) & (turn <= 10.0) & (vr5 >= 0.85) & (vr5 <= 3.20)

        any_wide = np.where(p1_wide | p2_wide | p3_wide)[0]
        if len(any_wide) == 0:
            continue

        st_ref = stock_arrays[code]
        for k in any_wide:
            if k < 60 or k >= n - 1:
                continue
            d_sig = str(dates[k])
            gi_sig = date_to_idx.get(d_sig)
            if gi_sig is None:
                continue
            d_buy = str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None or (gi_buy - gi_sig) > 3:
                continue
            o1, h1, l1, c1 = o[k + 1], h[k + 1], l[k + 1], c[k + 1]
            if o1 <= 0 or c1 <= 0 or c[k] <= 0:
                continue
            is_ow_next = abs(h1 - l1) <= max(0.01, c1 * 0.001) and (is_zt[k + 1] or is_dt[k + 1])
            open_pct_next = (o1 / c[k] - 1.0) * 100.0
            can_exec = (not is_ow_next) and (-4.2 <= open_pct_next <= 0.5)
            eg_v, ret_v, mtm_v = 0, 0.0, None
            if can_exec:
                eg_raw, ret_v, mtm_v = sim_exit_plan_b_fast(st_ref, k + 1, gi_buy, float(o1) * 1.003, sell_slip=0.30)
                eg_v = min(n_days - 1, eg_raw)

            wide_cands.append({
                "code": code,
                "gi_sig": gi_sig,
                "gi_buy": gi_buy,
                "wd_buy": int(wd_by_idx[gi_buy]),
                "open_next": float(open_pct_next),
                "can_exec": can_exec,
                "eg": eg_v,
                "ret": ret_v,
                "mtm": mtm_v,
                "a20": float(avg_amt20_wan[k]),
                "a0": float(amt_wan[k]),
                "r0": float(r0[k]),
                "w_p1": bool(p1_wide[k]),
                "w_p2": bool(p2_wide[k]),
                "w_p3": bool(p3_wide[k]),
                "sb_frz": bool((sig_bits[k] & 32) != 0) or bool(day_ice_raw[gi_sig]),
                "pct": float(pct[k]),
                "turn": float(turn[k]),
                "vr5": float(vr5[k]),
                "amp20": float(amp20[k]),
                "gain60": float(gain60[k]),
                "pos250": float(pos250[k]),
                "winner": float(winner[k]),
                "scr": float(scr[k]),
                "ov05": float(ov05[k]),
                "eff_rd": float(eff_rd[k]),
                "lights": int(lights[k]),
                "hold_rate": float(hold_rate[k]),
                "net_flow": float(net_flow[k]),
                "zt90": int(zt_prev90[k]),
                "new_hi60": bool(new_hi60[k]),
                "gap_h": float(gap_vs_prev_h[k]),
                "gap_c": float(gap_vs_prev_c[k]),
                "hold_prev_h_strict": bool(l[k] >= prev_h[k] * 0.999),
                "hold_prev_h_loose": bool(l[k] >= prev_h[k] * 0.995),
                "hold_prev_c_gap": bool(l[k] >= prev_c[k] * 1.003),
                "has_gong": bool(has_gong[k]),
                "has_tu": bool(has_tu[k]),
                "big_press": bool(big_press[k]),
            })

    # 打包为结构化连续 1D NumPy 向量，实现 0.3ms 超高速全量掩码过滤！
    m = len(wide_cands)
    vec = {
        "m": m,
        "codes": [x["code"] for x in wide_cands],
        "eg": [x["eg"] for x in wide_cands],
        "ret": [x["ret"] for x in wide_cands],
        "mtm": [x["mtm"] for x in wide_cands],
        "gi_sig": np.array([x["gi_sig"] for x in wide_cands], dtype=np.int32),
        "gi_buy": np.array([x["gi_buy"] for x in wide_cands], dtype=np.int32),
        "wd_buy": np.array([x["wd_buy"] for x in wide_cands], dtype=np.int16),
        "open_next": np.array([x["open_next"] for x in wide_cands], dtype=np.float64),
        "can_exec": np.array([x["can_exec"] for x in wide_cands], dtype=bool),
        "a20": np.array([x["a20"] for x in wide_cands], dtype=np.float64),
        "a0": np.array([x["a0"] for x in wide_cands], dtype=np.float64),
        "r0": np.array([x["r0"] for x in wide_cands], dtype=np.float64),
        "w_p1": np.array([x["w_p1"] for x in wide_cands], dtype=bool),
        "w_p2": np.array([x["w_p2"] for x in wide_cands], dtype=bool),
        "w_p3": np.array([x["w_p3"] for x in wide_cands], dtype=bool),
        "sb_frz": np.array([x["sb_frz"] for x in wide_cands], dtype=bool),
        "pct": np.array([x["pct"] for x in wide_cands], dtype=np.float64),
        "turn": np.array([x["turn"] for x in wide_cands], dtype=np.float64),
        "vr5": np.array([x["vr5"] for x in wide_cands], dtype=np.float64),
        "amp20": np.array([x["amp20"] for x in wide_cands], dtype=np.float64),
        "gain60": np.array([x["gain60"] for x in wide_cands], dtype=np.float64),
        "pos250": np.array([x["pos250"] for x in wide_cands], dtype=np.float64),
        "winner": np.array([x["winner"] for x in wide_cands], dtype=np.float64),
        "scr": np.array([x["scr"] for x in wide_cands], dtype=np.float64),
        "ov05": np.array([x["ov05"] for x in wide_cands], dtype=np.float64),
        "eff_rd": np.array([x["eff_rd"] for x in wide_cands], dtype=np.float64),
        "rd_r": np.round(np.array([x["eff_rd"] for x in wide_cands], dtype=np.float64), 1),
        "lights": np.array([x["lights"] for x in wide_cands], dtype=np.int16),
        "hold_rate": np.array([x["hold_rate"] for x in wide_cands], dtype=np.float64),
        "net_flow": np.array([x["net_flow"] for x in wide_cands], dtype=np.float64),
        "zt90": np.array([x["zt90"] for x in wide_cands], dtype=np.int16),
        "new_hi60": np.array([x["new_hi60"] for x in wide_cands], dtype=bool),
        "gap_h": np.array([x["gap_h"] for x in wide_cands], dtype=np.float64),
        "gap_c": np.array([x["gap_c"] for x in wide_cands], dtype=np.float64),
        "hold_prev_h_strict": np.array([x["hold_prev_h_strict"] for x in wide_cands], dtype=bool),
        "hold_prev_h_loose": np.array([x["hold_prev_h_loose"] for x in wide_cands], dtype=bool),
        "hold_prev_c_gap": np.array([x["hold_prev_c_gap"] for x in wide_cands], dtype=bool),
        "has_gong": np.array([x["has_gong"] for x in wide_cands], dtype=bool),
        "has_tu": np.array([x["has_tu"] for x in wide_cands], dtype=bool),
        "big_press": np.array([x["big_press"] for x in wide_cands], dtype=bool),
    }

    day_macro = {
        "climax3": day_climax3,
        "ice_break": day_ice_break,
        "retreat35": day_retreat35,
        "sev25": day_sev25,
        "crash30": day_crash30,
        "g3_frz": day_g3_frz,
        "below_ma20": day_below_ma20,
    }

    print(
        f"✅ 向量化原子特征矩阵就绪: {len(stock_arrays)}只主板 / {n_days}交易日 | "
        f"宽候选={m}条 (含预计算退出轨迹={int(vec['can_exec'].sum())}条) | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    tr_end_for_h = max([i for i, d in enumerate(all_dates) if d <= "2023-12-31"], default=int(len(all_dates) * 0.5))
    df_hunters_6y, hunter_pats_6y = calibrate_hunters_6y_from_vault(
        merged=merged,
        all_dates=all_dates,
        date_to_idx=date_to_idx,
        day_climax3=day_climax3,
        tr_end_idx=tr_end_for_h,
        out_radar_rules_path=out_radar_rules,
    )
    return all_dates, len(stock_arrays), vec, day_macro, df_hunters_6y, hunter_pats_6y


def default_cfg() -> dict:
    return {
        "p1_a20": 5000.0, "p1_a0": 4000.0,
        "p2_a20": 5000.0, "p2_a0": 4000.0,
        "p3_a20": 5000.0, "p3_a0": 4000.0,
        "weekday_lock": True,
        "need_k_p2": 0,
        "need_k_p3": 0,
        "rd_min": 4.0,
        "dip_sp_min": 6.0,
        "p1_band": (-2.5, -1.0),
        "p2_band": (-3.5, 0.0),
        "p3_band": (-3.5, -1.0),
        "p1_gain60_max": 25.0,
        "p1_ov05_max": 15.0,
        "p1_turn_min": 3.0,
        "p1_turn_max": 10.0,
        "p1_gene_req": True,
        "p1_ban_nh60": True,
        "p2_gap_mode": "STRICT_H10",
        "p2_pos250_max": 50.0,
        "p2_winner_max": 70.0,
        "p2_ov05_max": 12.0,
        "p2_turn_min": 2.0,
        "p2_turn_max": 8.0,
        "p2_ban_gt": True,
        "p2_hold_rate_min": 0.60,
        "p3_pct_min": 4.2,
        "p3_pct_max": 8.5,
        "p3_scr_mode": "BUG_GE14",
        "p3_lights_range": (3, 4),
        "p3_vr5_range": (1.05, 2.00),
        "p3_turn_range": (3.0, 6.0),
        "p3_amp20_min": 4.0,
        "p3_pos250_max": 60.0,
        "p3_gain60_max": 38.0,
        "p3_ban_gong": True,
        "p3_ban_big_press": True,
        "p3_pos_nf": True,
        "p3_hold_rate_min": 0.60,
        "p3_freeze_ban": True,
        "macro_mode": "M6_E3_HARD",
    }


def run_fast_vector_sim(all_dates: list, vec: dict, day_macro: dict, cfg: dict, slots: int = 2, tr_end_idx: int = 727, return_curve: bool = False) -> dict:
    """毫秒级纯 NumPy 向量过滤 + 2仓锁槽账户真实盯市仿真"""
    n_days = len(all_dates)
    m = vec["m"]
    if m == 0:
        return {
            "daily_pool": 0.0, "non_empty_pct": 0.0, "p1_tot": 0, "p2_tot": 0, "p3_tot": 0,
            "n": 0, "wr": 0.0, "pf": 0.0, "ret": 0.0, "max_dd": 0.0,
            "tr_ret": 0.0, "tr_pf": 0.0, "oos_ret": 0.0, "oos_pf": 0.0, "pos_yrs": "0/6", "pos_yrs_n": 0, **({"eq": np.full(n_days, 100000.0, dtype=np.float64), "rets": []} if return_curve else {}),
        }

    rd = vec["eff_rd"]
    rd_r = vec["rd_r"]
    rd_min, sp_min = cfg["rd_min"], cfg["dip_sp_min"]

    # 1) P1 向量掩码
    mid1 = 1.0 + (cfg["p1_band"][0] + cfg["p1_band"][1]) / 200.0
    sp1 = np.round((100.0 + rd) / mid1 - 100.0, 1)
    ok1 = (
        vec["w_p1"]
        & (vec["a20"] >= cfg["p1_a20"]) & (vec["a0"] >= cfg["p1_a0"])
        & (vec["gain60"] <= cfg["p1_gain60_max"])
        & (vec["ov05"] <= cfg["p1_ov05_max"])
        & (vec["turn"] >= cfg["p1_turn_min"]) & (vec["turn"] <= cfg["p1_turn_max"])
        & (rd_r >= rd_min) & (sp1 >= sp_min)
    )
    if cfg["p1_gene_req"]:
        ok1 = ok1 & ((vec["zt90"] >= 1) | (vec["scr"] <= 16.0) | (vec["net_flow"] > 0.0))
    if cfg["p1_ban_nh60"]:
        ok1 = ok1 & ((~vec["new_hi60"]) | ((vec["pos250"] <= 52.0) & (vec["scr"] <= 16.0)))

    # 2) P2 向量掩码
    gm = cfg["p2_gap_mode"]
    if gm == "STRICT_H10":
        gap_ok = (vec["gap_h"] >= 1.0) & vec["hold_prev_h_strict"]
    elif gm == "LOOSE_H05":
        gap_ok = (vec["gap_h"] >= 0.5) & vec["hold_prev_h_loose"]
    else:
        gap_ok = ((vec["gap_h"] >= 0.5) & vec["hold_prev_h_loose"]) | ((vec["gap_c"] >= 1.8) & vec["hold_prev_c_gap"])
    mid2 = 1.0 + (cfg["p2_band"][0] + cfg["p2_band"][1]) / 200.0
    sp2 = np.round((100.0 + rd) / mid2 - 100.0, 1)
    ok2 = (
        vec["w_p2"] & gap_ok
        & (vec["a20"] >= cfg["p2_a20"]) & (vec["a0"] >= cfg["p2_a0"])
        & (vec["pos250"] <= cfg["p2_pos250_max"])
        & (vec["winner"] <= cfg["p2_winner_max"])
        & (vec["ov05"] <= cfg["p2_ov05_max"])
        & (vec["turn"] >= cfg["p2_turn_min"]) & (vec["turn"] <= cfg["p2_turn_max"])
        & (rd_r >= rd_min) & (sp2 >= sp_min)
        & (vec["net_flow"] > -0.25)
        & (vec["hold_rate"] >= cfg["p2_hold_rate_min"])
    )
    if cfg["p2_ban_gt"]:
        ok2 = ok2 & (~(vec["has_gong"] | vec["has_tu"]))

    # 3) P3 向量掩码
    mid3 = 1.0 + (cfg["p3_band"][0] + cfg["p3_band"][1]) / 200.0
    sp3 = np.round((100.0 + rd) / mid3 - 100.0, 1)
    l_lo, l_hi = cfg["p3_lights_range"]
    v_lo, v_hi = cfg["p3_vr5_range"]
    t_lo, t_hi = cfg["p3_turn_range"]
    ok3 = (
        vec["w_p3"]
        & (vec["a20"] >= cfg["p3_a20"]) & (vec["a0"] >= cfg["p3_a0"])
        & (vec["pct"] >= cfg["p3_pct_min"]) & (vec["pct"] <= cfg["p3_pct_max"])
        & (vec["lights"] >= l_lo) & (vec["lights"] <= l_hi)
        & (vec["vr5"] >= v_lo) & (vec["vr5"] <= v_hi)
        & (vec["turn"] >= t_lo) & (vec["turn"] <= t_hi)
        & (vec["amp20"] >= cfg["p3_amp20_min"])
        & (vec["pos250"] <= cfg["p3_pos250_max"])
        & (vec["gain60"] < cfg["p3_gain60_max"])
        & (rd_r >= rd_min) & (sp3 >= sp_min)
        & (vec["hold_rate"] >= cfg["p3_hold_rate_min"])
    )
    sm = cfg["p3_scr_mode"]
    if sm == "BUG_GE14":
        ok3 = ok3 & (vec["scr"] >= 14.0)
    elif sm == "FIX_LE18":
        ok3 = ok3 & (vec["scr"] <= 18.0)
    if cfg["p3_ban_gong"]:
        ok3 = ok3 & (~vec["has_gong"])
    if cfg["p3_ban_big_press"]:
        ok3 = ok3 & (~vec["big_press"])
    if cfg["p3_pos_nf"]:
        ok3 = ok3 & (vec["net_flow"] >= 0.0)
    if cfg["p3_freeze_ban"]:
        ok3 = ok3 & (~vec["sb_frz"])

    # 星期可用性
    if cfg["weekday_lock"]:
        u1 = ok1 & (vec["wd_buy"] <= 4)
        u2 = ok2 & (vec["wd_buy"] >= 2)
    else:
        u1, u2 = ok1, ok2
    u3 = ok3

    any_pool = u1 | u2 | u3
    pool_counts = np.bincount(vec["gi_sig"][any_pool], minlength=n_days)
    eff_days = max(1, n_days - 1)
    non_empty_pct = round(float((pool_counts[:-1] > 0).sum()) / eff_days * 100.0, 1)
    avg_daily_pool = round(float(pool_counts[:-1].sum()) / eff_days, 2)
    p1_tot, p2_tot, p3_tot = int(u1.sum()), int(u2.sum()), int(u3.sum())

    # 大盘冰点/情绪日向量决策
    mm = cfg["macro_mode"]
    c3 = day_macro["climax3"]
    ib = day_macro["ice_break"]
    r35 = day_macro["retreat35"]
    s25 = day_macro["sev25"]
    cr30 = day_macro["crash30"]

    day_pos_scale = np.ones(n_days, dtype=np.float64)
    day_min_r0 = np.zeros(n_days, dtype=np.float64)

    if mm == "M0_NONE":
        day_allow = np.ones(n_days, dtype=bool)
    elif mm == "M1_CLIMAX3_ONLY":
        day_allow = ~c3
    elif mm == "M2_CRASH30_CLIMAX3":
        day_allow = ~(c3 | (cr30 & (~ib)))
    elif mm == "M3_SEV25_CLIMAX3":
        day_allow = ~(c3 | (s25 & (~ib)))
    elif mm == "M4_SOFT_HALF_POS":
        day_allow = ~(c3 | (cr30 & (~ib)))
        weak_mask = r35 & (~ib)
        day_pos_scale[weak_mask] = 0.5
    elif mm == "M5_SOFT_HALF_R0_60":
        day_allow = ~(c3 | (cr30 & (~ib)))
        weak_mask = r35 & (~ib)
        day_pos_scale[weak_mask] = 0.5
        day_min_r0[weak_mask] = 60.0
    elif mm == "M7_OLD_G3_MA20":
        day_allow = ~(day_macro["below_ma20"] | day_macro["g3_frz"])
    else:  # M6_E3_HARD
        day_allow = ~(c3 | (r35 & (~ib)))

    gs = vec["gi_sig"]
    macro_ok = day_allow[gs] & (vec["r0"] >= day_min_r0[gs])

    op = vec["open_next"]
    b1_lo, b1_hi = cfg["p1_band"]
    b2_lo, b2_hi = cfg["p2_band"]
    b3_lo, b3_hi = cfg["p3_band"]
    ce = vec["can_exec"] & macro_ok

    e1 = ce & u1 & (op >= b1_lo) & (op <= b1_hi)
    e2 = ce & u2 & (op >= b2_lo) & (op <= b2_hi)
    e3 = ce & u3 & (op >= b3_lo) & (op <= b3_hi)

    hit_idxs = np.flatnonzero(e1 | e2 | e3)
    exec_by_buy = defaultdict(list)
    gi_buy_arr = vec["gi_buy"]
    for idx in hit_idxs:
        exec_by_buy[int(gi_buy_arr[idx])].append(int(idx))

    init_cap = 100000.0
    cash = init_cap
    active = []
    rets, tr_rets, oos_rets = [], [], []
    eq = np.full(n_days, init_cap, dtype=np.float64)
    nk2, nk3 = cfg["need_k_p2"], cfg["need_k_p3"]

    codes_l = vec["codes"]
    eg_l = vec["eg"]
    ret_l = vec["ret"]
    mtm_l = vec["mtm"]
    r0_arr = vec["r0"]
    gap_h_arr = vec["gap_h"]
    h_strict_arr = vec["hold_prev_h_strict"]
    p250_arr = vec["pos250"]
    ov05_arr = vec["ov05"]

    for t in range(n_days):
        if active:
            still = []
            for pos in active:
                if t >= pos[2]:
                    cash += pos[1] * (1.0 + pos[3] / 100.0)
                else:
                    still.append(pos)
            active = still

        free = slots - len(active)
        if free > 0 and t in exec_by_buy:
            d_idxs = exec_by_buy[t]
            cnt_p2 = sum(1 for ix in d_idxs if e2[ix]) if nk2 > 0 else 99
            cnt_p3 = sum(1 for ix in d_idxs if e3[ix]) if nk3 > 0 else 99
            held = {pos[0] for pos in active}
            p0 = []
            for ix in d_idxs:
                cd_code = codes_l[ix]
                if cd_code in held:
                    continue
                v2 = bool(e2[ix]) and (cnt_p2 >= nk2)
                v3 = bool(e3[ix]) and (cnt_p3 >= nk3)
                v1 = bool(e1[ix])
                if not (v1 or v2 or v3):
                    continue
                is_dual = v1 and (gap_h_arr[ix] >= 1.0) and bool(h_strict_arr[ix]) and (p250_arr[ix] <= 50.0) and (ov05_arr[ix] <= 12.0)
                prio = 0 if is_dual else (1 if v2 else (2 if v3 else 3))
                gs_i = int(gs[ix])
                rank = float(r0_arr[ix]) + (20.0 if ib[gs_i] else 0.0)
                p0.append((prio, -rank, ix, float(day_pos_scale[gs_i])))

            if p0:
                p0.sort(key=lambda x: (x[0], x[1]))
                for _, _, ix, p_scale in p0:
                    if free <= 0:
                        break
                    alloc = (cash / free) * p_scale
                    if alloc <= 100.0:
                        break
                    cd_code = codes_l[ix]
                    eg_i, ret_i, mtm_i = eg_l[ix], ret_l[ix], mtm_l[ix]
                    cash -= alloc
                    free -= 1
                    held.add(cd_code)
                    active.append((cd_code, alloc, eg_i + 1, ret_i, t, eg_i, mtm_i))
                    rets.append(ret_i)
                    if t <= tr_end_idx:
                        tr_rets.append(ret_i)
                    else:
                        oos_rets.append(ret_i)

        pv = 0.0
        for pos in active:
            if t >= pos[5]:
                pv += pos[1] * (1.0 + pos[3] / 100.0)
            else:
                off = t - pos[4]
                mtm = pos[6]
                r = mtm.get(off)
                if r is None:
                    ks = [k for k in mtm if k <= off]
                    r = mtm[max(ks)] if ks else 1.0
                pv += pos[1] * r
        eq[t] = cash + pv

    peaks = np.maximum.accumulate(eq)
    max_dd = float(((eq / np.maximum(peaks, 1.0) - 1.0) * 100.0).min())
    tot_ret = (eq[-1] / init_cap - 1.0) * 100.0
    tr_eq = eq[tr_end_idx]
    tr_ret = (tr_eq / init_cap - 1.0) * 100.0
    oos_ret = (eq[-1] / max(tr_eq, 1.0) - 1.0) * 100.0

    def _stats(arr_l):
        if not arr_l:
            return 0.0, 0.0
        a = np.asarray(arr_l, dtype=np.float64)
        w, ls = a[a > 0], a[a <= 0]
        wr = len(w) / len(a) * 100.0
        pf = float(w.sum() / abs(ls.sum())) if (len(ls) and ls.sum() < 0) else (9.99 if len(w) else 0.0)
        return round(wr, 1), round(pf, 2)

    wr, pf = _stats(rets)
    _, tr_pf = _stats(tr_rets)
    oos_wr, oos_pf = _stats(oos_rets)

    pos_yrs = 0
    prev_e = init_cap
    for yr in ("2021", "2022", "2023", "2024", "2025", "2026"):
        idxs = [i for i, d in enumerate(all_dates) if d.startswith(yr)]
        if not idxs:
            continue
        end_e = eq[idxs[-1]]
        if (end_e / prev_e - 1.0) > 0:
            pos_yrs += 1
        prev_e = end_e

    return {
        "daily_pool": avg_daily_pool,
        "non_empty_pct": non_empty_pct,
        "p1_tot": p1_tot,
        "p2_tot": p2_tot,
        "p3_tot": p3_tot,
        "n": len(rets),
        "wr": wr,
        "pf": pf,
        "ret": round(tot_ret, 1),
        "max_dd": round(max_dd, 1),
        "tr_ret": round(tr_ret, 1),
        "tr_pf": tr_pf,
        "oos_ret": round(oos_ret, 1),
        "oos_pf": oos_pf,
        "pos_yrs": f"{pos_yrs}/6",
        "pos_yrs_n": pos_yrs,
        **({"eq": eq, "rets": rets} if return_curve else {}),
    }


def render_quick_lab_chart(
    out_png: Path,
    vault_dir: Path,
    all_dates: list,
    curves: list,
    champ_eq: np.ndarray,
    champ_rets: list,
    champ_title: str,
) -> bool:
    """GitHub 量化实验室自动高清 4 联图（净值曲线 / 逐日盯市回撤 / 月度热力图 / 单笔盈亏分布）"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        from matplotlib.colors import TwoSlopeNorm
    except Exception as exc:
        print(f"ℹ️ matplotlib 不可用，跳过出图: {exc}", flush=True)
        return False

    try:
        avail_fonts = {f.name for f in font_manager.fontManager.ttflist}
        cjk_candidates = [
            "WenQuanYi Zen Hei",
            "WenQuanYi Micro Hei",
            "Noto Sans CJK SC",
            "Noto Sans CJK JP",
            "Droid Sans Fallback",
            "SimHei",
            "Microsoft YaHei",
            "PingFang SC",
        ]
        chosen_font = next((fn for fn in cjk_candidates if fn in avail_fonts), None)
        if chosen_font:
            plt.rcParams["font.sans-serif"] = [chosen_font, "DejaVu Sans"]
        else:
            plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

        dates_dt = pd.to_datetime(all_dates)
        bg_fig = "#0b0f17"
        bg_ax = "#121826"
        fg_txt = "#f3efe2"
        fg_sub = "#9aa6b8"
        grid_c = "#243045"

        fig, axes = plt.subplots(2, 2, figsize=(16, 10), dpi=180, facecolor=bg_fig)
        fig.suptitle(
            f"D-WatchList 6年全主板量化实验室终审图谱 · {champ_title} (含±0.3%滑点+0.2%费)",
            fontsize=14,
            fontweight="bold",
            color="#f8cf5c",
            y=0.985,
        )

        sh_norm = None
        bmp = vault_dir / "benchmarks_6y.parquet"
        if bmp.exists():
            try:
                bmk = pd.read_parquet(bmp)
                c_col = next((c for c in ("symbol", "code") if c in bmk.columns), None)
                p_col = next((c for c in ("close", "close_raw", "close_qfq") if c in bmk.columns), None)
                if c_col and p_col:
                    sh = bmk[bmk[c_col].astype(str).str.contains("000001")].copy()
                    sh["date"] = sh["date"].astype(str).str.slice(0, 10)
                    sh_map = dict(zip(sh["date"], sh[p_col].astype(float)))
                    raw_sh = [sh_map.get(d, np.nan) for d in all_dates]
                    sh_s = pd.Series(raw_sh, dtype=float).ffill().bfill()
                    if len(sh_s) == len(all_dates) and sh_s.iloc[0] > 0:
                        sh_norm = (sh_s / sh_s.iloc[0]).to_numpy(dtype=np.float64)
            except Exception:
                sh_norm = None

        ax1 = axes[0, 0]
        ax1.set_facecolor(bg_ax)
        for lbl, eq_arr, color, lw, ls in curves:
            nav = eq_arr / max(float(eq_arr[0]), 1.0)
            ax1.plot(dates_dt, nav, label=lbl, color=color, linewidth=lw, linestyle=ls)
        if sh_norm is not None:
            sh_ret = (sh_norm[-1] - 1.0) * 100.0
            ax1.plot(dates_dt, sh_norm, label=f"上证指数 ({sh_ret:+.1f}%)", color="#7c8a9e", linewidth=1.2, linestyle="--", alpha=0.85)
        ax1.axhline(1.0, color="#475569", linewidth=0.8, linestyle=":")
        ax1.set_title("1. 6年全主板复利净值曲线对比（初始=1.0）", color=fg_txt, fontsize=11, fontweight="bold", pad=8)
        ax1.set_ylabel("账户净值倍数", color=fg_sub, fontsize=9.5)
        ax1.grid(True, color=grid_c, linestyle="--", linewidth=0.6, alpha=0.7)
        ax1.tick_params(colors=fg_sub, labelsize=8.5)
        ax1.legend(loc="upper left", fontsize=8.2, facecolor="#0e1420", edgecolor="#334155", labelcolor=fg_txt)

        ax2 = axes[0, 1]
        ax2.set_facecolor(bg_ax)
        for idx_c, (lbl, eq_arr, color, lw, ls) in enumerate(curves):
            peaks = np.maximum.accumulate(eq_arr)
            dd = (eq_arr / np.maximum(peaks, 1.0) - 1.0) * 100.0
            short_lbl = lbl.split("(")[0].strip() + f" (MaxDD {dd.min():.1f}%)"
            ax2.plot(dates_dt, dd, label=short_lbl, color=color, linewidth=lw, linestyle=ls)
            if idx_c == 0:
                ax2.fill_between(dates_dt, dd, 0.0, color=color, alpha=0.14)
        ax2.axhline(0.0, color="#475569", linewidth=0.8)
        ax2.set_title("2. 逐日收盘盯市最大回撤对比 (%)", color=fg_txt, fontsize=11, fontweight="bold", pad=8)
        ax2.set_ylabel("回撤幅度 (%)", color=fg_sub, fontsize=9.5)
        ax2.grid(True, color=grid_c, linestyle="--", linewidth=0.6, alpha=0.7)
        ax2.tick_params(colors=fg_sub, labelsize=8.5)
        ax2.legend(loc="lower left", fontsize=8.2, facecolor="#0e1420", edgecolor="#334155", labelcolor=fg_txt)

        ax3 = axes[1, 0]
        ax3.set_facecolor(bg_ax)
        eq_s = pd.Series(champ_eq, index=all_dates)
        years = sorted({d[:4] for d in all_dates})
        mat = np.full((len(years), 12), np.nan, dtype=np.float64)
        prev_m_eq = float(champ_eq[0])
        for yi, yr in enumerate(years):
            for mo in range(1, 13):
                ym = f"{yr}-{mo:02d}"
                sub = eq_s[eq_s.index.str.startswith(ym)]
                if len(sub) > 0:
                    end_e = float(sub.iloc[-1])
                    mat[yi, mo - 1] = (end_e / max(prev_m_eq, 1.0) - 1.0) * 100.0
                    prev_m_eq = end_e
        vmax = max(8.0, float(np.nanmax(np.abs(mat)))) if np.any(~np.isnan(mat)) else 12.0
        vmax = min(vmax, 25.0)
        norm = TwoSlopeNorm(vmin=-vmax, vcenter=0.0, vmax=vmax)
        cmap = plt.get_cmap("RdYlGn_r").copy()
        cmap.set_bad(color="#1a2234")
        ax3.imshow(mat, cmap=cmap, norm=norm, aspect="auto")
        ax3.set_xticks(range(12))
        ax3.set_xticklabels([f"{m}月" for m in range(1, 13)], color=fg_sub, fontsize=8.5)
        ax3.set_yticks(range(len(years)))
        ax3.set_yticklabels(years, color=fg_txt, fontsize=9, fontweight="bold")
        for yi in range(len(years)):
            for mo in range(12):
                val = mat[yi, mo]
                if not np.isnan(val):
                    txt_col = "#ffffff" if abs(val) >= vmax * 0.45 else "#111827"
                    ax3.text(mo, yi, f"{val:+.1f}", ha="center", va="center", color=txt_col, fontsize=7.6, fontweight="bold")
        ax3.set_title("3. 总冠军逐月收益热力图 (% · 红赚绿亏)", color=fg_txt, fontsize=11, fontweight="bold", pad=8)

        ax4 = axes[1, 1]
        ax4.set_facecolor(bg_ax)
        r_arr = np.asarray(champ_rets, dtype=np.float64) if champ_rets else np.array([0.0])
        pos_r = r_arr[r_arr > 0]
        neg_r = r_arr[r_arr <= 0]
        lo_b = max(-15.0, float(np.floor(r_arr.min() - 1.0)))
        hi_b = min(35.0, float(np.ceil(r_arr.max() + 1.0)))
        bins = np.linspace(lo_b, max(hi_b, lo_b + 2.0), 32)
        if len(pos_r) > 0:
            ax4.hist(pos_r, bins=bins, color="#ef4444", alpha=0.82, edgecolor="#7f1d1d", label=f"盈利单 ({len(pos_r)}笔 · 均+{pos_r.mean():.2f}%)")
        if len(neg_r) > 0:
            ax4.hist(neg_r, bins=bins, color="#22c55e", alpha=0.80, edgecolor="#14532d", label=f"亏损单 ({len(neg_r)}笔 · 均{neg_r.mean():.2f}%)")
        ax4.axvline(0.0, color="#f8cf5c", linewidth=1.2, linestyle="--")
        ax4.axvline(float(r_arr.mean()), color="#38bdf8", linewidth=1.2, linestyle="-", label=f"全笔均值 ({r_arr.mean():+.2f}%)")
        ax4.set_title("4. 总冠军单笔净盈亏分布 (% · 含双边滑点与费)", color=fg_txt, fontsize=11, fontweight="bold", pad=8)
        ax4.set_xlabel("单笔净收益率 (%)", color=fg_sub, fontsize=9.5)
        ax4.set_ylabel("成交笔数", color=fg_sub, fontsize=9.5)
        ax4.grid(True, color=grid_c, linestyle="--", linewidth=0.6, alpha=0.7)
        ax4.tick_params(colors=fg_sub, labelsize=8.5)
        ax4.legend(loc="upper right", fontsize=8.2, facecolor="#0e1420", edgecolor="#334155", labelcolor=fg_txt)

        for ax in axes.flat:
            for sp in ax.spines.values():
                sp.set_color("#334155")

        fig.tight_layout(rect=[0.0, 0.01, 1.0, 0.955])
        out_png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_png, dpi=180, facecolor=bg_fig)
        plt.close(fig)
        print(f"📊 高清 4 联量化图表已生成: {out_png}", flush=True)
        return True
    except Exception as exc:
        print(f"⚠️ 自动出图异常(不影响战报): {exc}", flush=True)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault-dir", default="market_data_vault")
    ap.add_argument("--out-report", default="docs/quick_lab_6y_report.txt")
    ap.add_argument("--out-chart", default="docs/quick_lab_6y_chart.png")
    ap.add_argument("--out-radar-rules", default="radar_rules_v1.json")
    ap.add_argument("--start-year", type=int, default=2021)
    ap.add_argument("--skip-push", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    all_dates, n_stocks, vec, day_macro, df_hunters_6y, hunter_pats_6y = load_wide_vectorized_features(Path(args.vault_dir), args.start_year, out_radar_rules=args.out_radar_rules)
    tr_end_idx = max(i for i, d in enumerate(all_dates) if d <= "2023-12-31")

    base_cfg = default_cfg()
    base_res = run_fast_vector_sim(all_dates, vec, day_macro, base_cfg, tr_end_idx=tr_end_idx)

    # 1) 实验一：大盘冰点“去一刀切” 9 种风控模型正交 PK
    macro_specs = [
        ("M0_零大盘限制(纯个股09:25自证·绝不停手)", {"macro_mode": "M0_NONE", "p3_freeze_ban": False}),
        ("M1_仅避高潮第3天(不禁任何冰点与退潮日)", {"macro_mode": "M1_CLIMAX3_ONLY", "p3_freeze_ban": False}),
        ("M2_仅股灾熔断(跌停>=30+避高潮3·冰点照做)", {"macro_mode": "M2_CRASH30_CLIMAX3", "p3_freeze_ban": False}),
        ("M3_严冰点熔断(跌停>=25或涨<25%+避高潮3)", {"macro_mode": "M3_SEV25_CLIMAX3", "p3_freeze_ban": True}),
        ("M4_柔性半仓不断炊(弱市/冰点半仓25%+避高潮3)", {"macro_mode": "M4_SOFT_HALF_POS", "p3_freeze_ban": False}),
        ("M5_弱市掐尖半仓(弱市仅做R0>=60半仓+避高潮3)", {"macro_mode": "M5_SOFT_HALF_R0_60", "p3_freeze_ban": False}),
        ("M6_📌现役E3一刀切(涨<35%或跌停>=15全停)", {"macro_mode": "M6_E3_HARD", "p3_freeze_ban": True}),
        ("M7_❌旧代码G3残留(破20日线一刀切红锁)", {"macro_mode": "M7_OLD_G3_MA20", "p3_freeze_ban": True}),
        ("M8_E3下解除P3冰点专属休战锁", {"macro_mode": "M6_E3_HARD", "p3_freeze_ban": False}),
    ]
    macro_rows = []
    for m_name, m_over in macro_specs:
        c_tmp = dict(base_cfg)
        c_tmp.update(m_over)
        r = run_fast_vector_sim(all_dates, vec, day_macro, c_tmp, tr_end_idx=tr_end_idx)
        macro_rows.append({
            "大盘冰点/情绪模型": m_name,
            "有票日%": r["non_empty_pct"],
            "成交笔": r["n"],
            "净胜%": r["wr"],
            "PF": r["pf"],
            "6年复利%": r["ret"],
            "MaxDD%": r["max_dd"],
            "训练21-23%": r["tr_ret"],
            "盲测24-26%": r["oos_ret"],
            "盲测PF": r["oos_pf"],
            "正年": r["pos_yrs"],
        })
    df_macro = pd.DataFrame(macro_rows)

    # 2) 实验二：24 项人为死条件逐一松绑 / 拆除 / Bug纠错消融审计
    ablation_specs = [
        ("G00_📌现役V47.6全死闸基准(对照锚点)", {}),
        ("G01_❌加回看板P2/P3共振家数锁(need_k=3/2)", {"need_k_p2": 3, "need_k_p3": 2}),
        ("G02_废除星期死限行(P1周五/P2周一全开放)", {"weekday_lock": False}),
        ("G03_松绑距压双硬闸(4%/6% -> 3.0%/5.0%)", {"rd_min": 3.0, "dip_sp_min": 5.0}),
        ("G04_松绑距压双硬闸(4%/6% -> 2.0%/4.0%)", {"rd_min": 2.0, "dip_sp_min": 4.0}),
        ("G05_彻底废除距压双硬闸(0%/0%反面测试)", {"rd_min": 0.0, "dip_sp_min": 0.0}),
        ("G06_放宽09:25绿开买带(P1:-3~-0.5 / P3:-3.5~-0.3)", {"p1_band": (-3.0, -0.5), "p3_band": (-3.5, -0.3)}),
        ("G07_三线统一宽绿买带(-3.5% ~ 0.0%)", {"p1_band": (-3.5, 0.0), "p2_band": (-3.5, 0.0), "p3_band": (-3.5, 0.0)}),
        ("G08_P1放宽近套牢ov05(15% -> 22%)", {"p1_ov05_max": 22.0}),
        ("G09_P1彻底不卡ov05套牢盘(99%)", {"p1_ov05_max": 99.0}),
        ("G10_P1放宽60日涨幅(25% -> 40%)", {"p1_gain60_max": 40.0}),
        ("G11_P1放宽换手率(3~10% -> 2.0~13.0%)", {"p1_turn_min": 2.0, "p1_turn_max": 13.0}),
        ("G12_P1废除禁创60日新高锁", {"p1_ban_nh60": False}),
        ("G13_P1废除90日涨停基因锁", {"p1_gene_req": False}),
        ("G14_P2松绑昨高1分钱锁(跳空>=0.5%&容忍回踩0.5%)", {"p2_gap_mode": "LOOSE_H05"}),
        ("G15_P2改按昨收缺口(高开>=1.8%不补昨收)", {"p2_gap_mode": "GAP_C18"}),
        ("G16_P2放宽位置与获利盘(pos<=65/win<=85/ov<=20)", {"p2_pos250_max": 65.0, "p2_winner_max": 85.0, "p2_ov05_max": 20.0}),
        ("G17_P2废除剔除[攻]/[突]限制", {"p2_ban_gt": False}),
        ("G18_P2废除强收盘>=0.60限制", {"p2_hold_rate_min": 0.0}),
        ("G19_🔧P3修复SCR反向Bug(scr>=14改为scr<=18真锁仓)", {"p3_scr_mode": "FIX_LE18"}),
        ("G20_🔧P3彻底废除SCR硬卡(改交R0连续打分)", {"p3_scr_mode": "NONE"}),
        ("G21_P3松绑涨幅/换手/量比窄缝(3~9%/2~8%/0.9~2.5x)", {"p3_pct_min": 3.0, "p3_pct_max": 9.0, "p3_turn_range": (2.0, 8.0), "p3_vr5_range": (0.90, 2.50)}),
        ("G22_P3废除3~4灯窄缝(放宽至2~6灯)", {"p3_lights_range": (2, 6)}),
        ("G23_P3废除20日均振幅>=4%与剔[攻]限制", {"p3_amp20_min": 0.0, "p3_ban_gong": False}),
        ("G24_分线高流动性提纯(P1守5000万+P2/P3均额8000万)", {"p2_a20": 8000.0, "p3_a20": 8000.0}),
    ]
    ab_rows = []
    for g_name, g_over in ablation_specs:
        c_tmp = dict(base_cfg)
        c_tmp.update(g_over)
        r = run_fast_vector_sim(all_dates, vec, day_macro, c_tmp, tr_end_idx=tr_end_idx)
        ab_rows.append({
            "单条件松绑/纠错实验": g_name,
            "日均选股": r["daily_pool"],
            "有票日%": r["non_empty_pct"],
            "P1/P2/P3池": f"{r['p1_tot']}/{r['p2_tot']}/{r['p3_tot']}",
            "成交笔": r["n"],
            "净胜%": r["wr"],
            "PF": r["pf"],
            "6年%": r["ret"],
            "MaxDD%": r["max_dd"],
            "训练%": r["tr_ret"],
            "盲测%": r["oos_ret"],
            "盲测PF": r["oos_pf"],
            "正年": r["pos_yrs"],
        })
    df_ablation = pd.DataFrame(ab_rows)

    # 3) 实验三：320 组「去人为死框框 · 宽进严出」全网格穷举
    screener_tiers = [
        ("S0_现役严苛18闸", {}),
        ("S1_修SCR反向+废星期锁+P3微松", {
            "weekday_lock": False, "p3_scr_mode": "NONE",
            "p3_pct_min": 3.2, "p3_pct_max": 8.8, "p3_turn_range": (2.2, 7.5),
            "p3_vr5_range": (0.95, 2.40), "p3_lights_range": (2, 5), "p3_amp20_min": 3.2,
        }),
        ("S2_三线科学松绑(P1宽换手涨幅+P2松昨高+P3去窄缝)", {
            "weekday_lock": False,
            "p1_gain60_max": 35.0, "p1_turn_min": 2.2, "p1_turn_max": 12.0, "p1_ban_nh60": False,
            "p2_gap_mode": "LOOSE_H05", "p2_pos250_max": 60.0, "p2_winner_max": 80.0, "p2_turn_max": 10.0,
            "p3_scr_mode": "NONE", "p3_pct_min": 3.0, "p3_pct_max": 9.0,
            "p3_turn_range": (2.0, 8.0), "p3_vr5_range": (0.90, 2.50), "p3_lights_range": (2, 5), "p3_amp20_min": 3.0,
        }),
        ("S3_宽进高流动性掐尖(S2松绑+P2/P3均额8000万)", {
            "weekday_lock": False,
            "p2_a20": 8000.0, "p3_a20": 8000.0,
            "p1_gain60_max": 35.0, "p1_turn_min": 2.2, "p1_turn_max": 12.0, "p1_ban_nh60": False,
            "p2_gap_mode": "LOOSE_H05", "p2_pos250_max": 60.0, "p2_winner_max": 80.0, "p2_turn_max": 10.0,
            "p3_scr_mode": "NONE", "p3_pct_min": 3.0, "p3_pct_max": 9.0,
            "p3_turn_range": (2.0, 8.0), "p3_vr5_range": (0.90, 2.50), "p3_lights_range": (2, 5), "p3_amp20_min": 3.0,
        }),
        ("S4_极简核心骨架(砍掉80%人为副闸+高流动性)", {
            "weekday_lock": False,
            "p2_a20": 8000.0, "p3_a20": 8000.0,
            "p1_gain60_max": 45.0, "p1_turn_min": 2.0, "p1_turn_max": 13.0, "p1_ban_nh60": False, "p1_gene_req": False,
            "p2_gap_mode": "GAP_C18", "p2_pos250_max": 68.0, "p2_winner_max": 85.0, "p2_turn_max": 11.0, "p2_ban_gt": False, "p2_hold_rate_min": 0.50,
            "p3_scr_mode": "NONE", "p3_pct_min": 2.8, "p3_pct_max": 9.2,
            "p3_turn_range": (2.0, 9.0), "p3_vr5_range": (0.85, 2.80), "p3_lights_range": (1, 6), "p3_amp20_min": 0.0, "p3_ban_gong": False, "p3_hold_rate_min": 0.50,
        }),
    ]

    space_ov_tiers = [
        ("P0_严距压(4/6+ov15)", {"rd_min": 4.0, "dip_sp_min": 6.0, "p1_ov05_max": 15.0, "p2_ov05_max": 12.0}),
        ("P1_松套牢(4/6+ov22)", {"rd_min": 4.0, "dip_sp_min": 6.0, "p1_ov05_max": 22.0, "p2_ov05_max": 18.0}),
        ("P2_均衡(3/5+ov20)", {"rd_min": 3.0, "dip_sp_min": 5.0, "p1_ov05_max": 20.0, "p2_ov05_max": 16.0}),
        ("P3_宽空间(2.5/4.5+ov25)", {"rd_min": 2.5, "dip_sp_min": 4.5, "p1_ov05_max": 25.0, "p2_ov05_max": 22.0}),
    ]

    band_tiers = [
        ("B0_现役带", {"p1_band": (-2.5, -1.0), "p2_band": (-3.5, 0.0), "p3_band": (-3.5, -1.0)}),
        ("B1_微宽带", {"p1_band": (-3.0, -0.5), "p2_band": (-3.5, 0.0), "p3_band": (-3.5, -0.5)}),
        ("B2_全绿带", {"p1_band": (-3.5, 0.0), "p2_band": (-3.5, 0.0), "p3_band": (-3.5, 0.0)}),
        ("B3_精浅带", {"p1_band": (-2.8, -0.8), "p2_band": (-3.2, 0.0), "p3_band": (-3.2, -0.8)}),
    ]

    macro_grid_tiers = [
        ("M1_仅避高潮3", {"macro_mode": "M1_CLIMAX3_ONLY", "p3_freeze_ban": False}),
        ("M4_弱市半仓不断炊", {"macro_mode": "M4_SOFT_HALF_POS", "p3_freeze_ban": False}),
        ("M5_弱市R0>=60半仓", {"macro_mode": "M5_SOFT_HALF_R0_60", "p3_freeze_ban": False}),
        ("M6_现役E3一刀切", {"macro_mode": "M6_E3_HARD", "p3_freeze_ban": True}),
    ]

    t_grid = time.time()
    grid_rows = []
    cfg_by_id = {}
    for s_tag, s_ov in screener_tiers:
        for p_tag, p_ov in space_ov_tiers:
            for b_tag, b_ov in band_tiers:
                for m_tag, m_ov in macro_grid_tiers:
                    c_g = dict(base_cfg)
                    c_g.update(s_ov)
                    c_g.update(p_ov)
                    c_g.update(b_ov)
                    c_g.update(m_ov)
                    cfg_by_id[f"{s_tag[:2]}_{p_tag[:2]}_{b_tag[:2]}_{m_tag[:2]}"] = c_g
                    r = run_fast_vector_sim(all_dates, vec, day_macro, c_g, tr_end_idx=tr_end_idx)
                    grid_rows.append({
                        "组合ID": f"{s_tag[:2]}_{p_tag[:2]}_{b_tag[:2]}_{m_tag[:2]}",
                        "选股档": s_tag.split("_")[1][:10],
                        "空间档": p_tag.split("_")[1][:10],
                        "买带": b_tag,
                        "大盘闸": m_tag.split("_")[1][:8],
                        "日均池": r["daily_pool"],
                        "有票日%": r["non_empty_pct"],
                        "成交笔": r["n"],
                        "净胜%": r["wr"],
                        "PF": r["pf"],
                        "6年%": r["ret"],
                        "MaxDD%": r["max_dd"],
                        "训练%": r["tr_ret"],
                        "训练PF": r["tr_pf"],
                        "盲测%": r["oos_ret"],
                        "盲测PF": r["oos_pf"],
                        "正年": r["pos_yrs"],
                        "pos_yrs_n": r["pos_yrs_n"],
                    })
    print(f"⚡ 320 组全网格 6 年仿真跑完: {time.time() - t_grid:.2f}s", flush=True)

    df_grid = pd.DataFrame(grid_rows)

    # 0) 5 档选股宽严度 & 4 档大盘冰点闸 边际均值总表（零主观偏好，一眼看清宽进严出最优档）
    tier_sum_rows = []
    for col_k, grp_lbl in (("选股档", "选股松绑档"), ("空间档", "距压套牢档"), ("买带", "09:25买带档"), ("大盘闸", "大盘冰点档")):
        for val_k, g_sub in df_grid.groupby(col_k, sort=False):
            tier_sum_rows.append({
                "维度": grp_lbl,
                "档位": val_k,
                "组数": len(g_sub),
                "均日选股": round(float(g_sub["日均池"].mean()), 2),
                "均有票日%": round(float(g_sub["有票日%"].mean()), 1),
                "均笔数": round(float(g_sub["成交笔"].mean()), 1),
                "均胜率%": round(float(g_sub["净胜%"].mean()), 1),
                "均PF": round(float(g_sub["PF"].mean()), 2),
                "均6年%": round(float(g_sub["6年%"].mean()), 1),
                "均MaxDD%": round(float(g_sub["MaxDD%"].mean()), 1),
                "均盲测%": round(float(g_sub["盲测%"].mean()), 1),
                "均盲测PF": round(float(g_sub["盲测PF"].mean()), 2),
                "6/6全红组数": int((g_sub["pos_yrs_n"] >= 6).sum()),
            })
    df_tier_summary = pd.DataFrame(tier_sum_rows)

    # 自适应覆盖率门禁：要求有票日占比显著高于现役基准（取现役基准+8% 或 全网格中位数，绝不再人为拍死数字）
    cov_floor = min(float(df_grid["有票日%"].max()), max(base_res["non_empty_pct"] + 6.0, float(df_grid["有票日%"].median())))

    # 1) 训练期无偏 Walk-Forward 选出「高覆盖不空池 + 训练高PF」Top 15（严禁偷看24-26盲测数据）
    df_wf_cand = df_grid[(df_grid["有票日%"] >= cov_floor) & (df_grid["训练PF"] >= 1.45)].copy()
    if df_wf_cand.empty:
        df_wf_cand = df_grid[df_grid["训练PF"] >= 1.35].copy()
    if df_wf_cand.empty:
        df_wf_cand = df_grid.copy()
    df_wf_cand["_wf_sc"] = df_wf_cand["训练%"] + df_wf_cand["训练PF"] * 30.0 + df_wf_cand["有票日%"] * 0.35
    df_wf_top = df_wf_cand.sort_values("_wf_sc", ascending=False).drop(columns=["_wf_sc", "pos_yrs_n"]).head(15)

    # 2) 全周期「高有票率不空池 × 6/6年全红 × MaxDD>=-19% × 盲测PF>=1.40」帕累托前沿 Top 15
    df_pareto = df_grid[
        (df_grid["有票日%"] >= cov_floor)
        & (df_grid["MaxDD%"] >= -19.0)
        & (df_grid["盲测PF"] >= 1.40)
        & (df_grid["pos_yrs_n"] >= 6)
    ].copy()
    if df_pareto.empty:
        df_pareto = df_grid[(df_grid["有票日%"] >= cov_floor) & (df_grid["盲测PF"] >= 1.30)].copy()
    if df_pareto.empty:
        df_pareto = df_grid.copy()
    df_pareto = df_pareto.sort_values(["6年%", "盲测%"], ascending=False).drop(columns=["pos_yrs_n"]).head(15)

    elapsed = time.time() - t0
    best_wf = df_wf_top.iloc[0]
    best_pr = df_pareto.iloc[0]

    pr_id = str(best_pr["组合ID"])
    wf_id = str(best_wf["组合ID"])
    pr_c = run_fast_vector_sim(all_dates, vec, day_macro, cfg_by_id.get(pr_id, base_cfg), tr_end_idx=tr_end_idx, return_curve=True)
    wf_c = run_fast_vector_sim(all_dates, vec, day_macro, cfg_by_id.get(wf_id, base_cfg), tr_end_idx=tr_end_idx, return_curve=True)
    m1_cfg = dict(base_cfg)
    m1_cfg.update({"macro_mode": "M1_CLIMAX3_ONLY", "p3_freeze_ban": False})
    m1_c = run_fast_vector_sim(all_dates, vec, day_macro, m1_cfg, tr_end_idx=tr_end_idx, return_curve=True)
    bs_c = run_fast_vector_sim(all_dates, vec, day_macro, base_cfg, tr_end_idx=tr_end_idx, return_curve=True)
    chart_curves = [
        (f"帕累托总冠军 {pr_id} ({pr_c['ret']:+.1f}%)", pr_c["eq"], "#f8cf5c", 2.3, "-"),
        (f"M1+仅避高潮3 ({m1_c['ret']:+.1f}%)", m1_c["eq"], "#ff5c6c", 1.8, "-"),
        (f"现役V47.6基准 ({bs_c['ret']:+.1f}%)", bs_c["eq"], "#38bdf8", 1.5, "-"),
    ]
    if wf_id != pr_id:
        chart_curves.insert(1, (f"训练无偏冠军 {wf_id} ({wf_c['ret']:+.1f}%)", wf_c["eq"], "#34d399", 1.8, "--"))
    chart_ok = bool(args.out_chart) and render_quick_lab_chart(
        out_png=Path(args.out_chart),
        vault_dir=Path(args.vault_dir),
        all_dates=all_dates,
        curves=chart_curves,
        champ_eq=pr_c["eq"],
        champ_rets=pr_c["rets"],
        champ_title=f"{pr_id} (6年{pr_c['ret']:+.1f}% / PF {pr_c['pf']} / DD {pr_c['max_dd']}%)",
    )
    elapsed = time.time() - t0

    wx_lines = [
        "### 🔬 全24项人为死条件拆解 × 大盘冰点去一刀切 × 320组宽进严出盲测出炉",
        f"> {n_stocks}只主板 × {len(all_dates)}交易日 | 含±0.3%双边滑点+0.2%费 | 共跑完 **354 组** 6年仿真 | 耗时 **{elapsed:.1f}s**",
        "",
        f"- **📌 现役V47.6全死闸基准**：日均选股 `{base_res['daily_pool']}只`(有票日 `{base_res['non_empty_pct']}%`) ｜ `{base_res['n']}笔` ｜ PF `{base_res['pf']}` ｜ **6年 `{base_res['ret']:+.1f}%`** ｜ DD `{base_res['max_dd']}%` ｜ 盲测 `{base_res['oos_ret']:+.1f}%`(PF `{base_res['oos_pf']}`)",
        f"- **🧭 训练期无偏选优冠军 (`{best_wf['组合ID']}`)**：日均选股 **`{best_wf['日均池']}只`**(有票日 **`{best_wf['有票日%']}%`**) ｜ `{int(best_wf['成交笔'])}笔` ｜ PF `{best_wf['PF']}` ｜ **6年 `{best_wf['6年%']:+.1f}%`** ｜ DD `{best_wf['MaxDD%']}%` ｜ **盲测 `{best_wf['盲测%']:+.1f}%`**(PF `{best_wf['盲测PF']}`)",
        f"- **👑 帕累托高覆盖总冠军 (`{best_pr['组合ID']}`)**：日均选股 **`{best_pr['日均池']}只`**(有票日 **`{best_pr['有票日%']}%`**) ｜ `{int(best_pr['成交笔'])}笔` ｜ PF `{best_pr['PF']}` ｜ **6年 `{best_pr['6年%']:+.1f}%`** ｜ DD `{best_pr['MaxDD%']}%` ｜ **盲测 `{best_pr['盲测%']:+.1f}%`**(PF `{best_pr['盲测PF']}`)",
        "",
        "- **📡 V49.0 六大猎手6年实测定标(4道防飞刀硬闸)**：" + " ｜ ".join(
            f"{v['name_cn'].split(' ')[-1]} 胜率`{v['win_rate_pct']}%`/盈亏比`{v['profit_loss_ratio']}`(PF`{v['profit_factor']}`)"
            for v in hunter_pats_6y.values()
        ),
        "- **📊 高清资金曲线与热力图**：[点此直看高清4联图](https://zgdlg123-hub.github.io/D-WatchList/quick_lab_6y_chart.png)（同步云盘 05 目录）\n\n> 👉 完整战报与高清 4 联图已由云盘快通道 1 分钟直拉落盘，回 Gemini 发 **「看报告」** 即可审阅！",
    ]
    wx_status = "跳过推送" if args.skip_push else send_pushplus(
        f"🔬 24项死条件拆解&冰点去一刀切：有票日{base_res['non_empty_pct']}%->{best_pr['有票日%']}% 6年{best_pr['6年%']:+.0f}%",
        "\n".join(wx_lines),
    )

    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 240)
    report_lines = [
        "====================================================================================================",
        "🔬 D-WatchList V48.0 前置科学定标 · 6年全主板「全24项死条件拆解 × 冰点去一刀切 × 320组宽进严出盲测」战报",
        "====================================================================================================",
        f"生成时间(北京) : {bj_now_str()} | 总耗时 {elapsed:.1f}s (共跑 354 组完整6年2仓现金守恒锁槽仿真)",
        f"数据区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}交易日) | {n_stocks}只主板 | 宽候选池={vec['m']}条",
        "统一打假约束   : 纯09:25竞价入带 + 双边±0.30%滑点+0.20%费 + 次晨腾槽 + 一字板禁买/顺延 + 逐日盯市MaxDD",
        f"微信推送回执   : {wx_status}",
        "",
        "【一、大盘冰点“去一刀切” 9 种风控模型正交 PK（检验硬停手 vs 柔性半仓不断炊 vs 旧G3破20日线锁）】",
        df_macro.to_string(index=False),
        "",
        "【二、全 24 项人为死条件逐一松绑 / 拆除 / Bug纠错消融总表（看清谁掐死了选股池、谁是真护城河）】",
        df_ablation.to_string(index=False),
        "",
        "【三、320 组全网格四维边际均值总表（客观检验：框框到底是越严越好，还是宽进严出更好？）】",
        df_tier_summary.to_string(index=False),
        "",
        "【四、严格 Walk-Forward 样本外盲测 Top 15（仅按 2021-2023 训练期 + 高有票覆盖率选出，盲测验真）】",
        df_wf_top.to_string(index=False),
        "",
        "【五、高有票覆盖率 × 6/6年全红 × 低回撤 帕累托前沿 Top 15（彻底告别选股池空空如也！）】",
        df_pareto.to_string(index=False),
        "",
        "【六、V49.0 盘中六大猎手形态 6 年全主板真实胜率与盈亏比实证定标表（裸追对照 vs 防飞刀4道硬闸 · 已自动写入 radar_rules_v1.json）】",
        df_hunters_6y.to_string(index=False),
    ]

    report_lines.insert(5, f"高清图表路径   : {args.out_chart} ({'✅ 已自动生成' if chart_ok else '跳过'})")
    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print("\n".join(report_lines), flush=True)


if __name__ == "__main__":
    main()
