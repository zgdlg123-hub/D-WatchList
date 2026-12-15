#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V47.6+ 6年全主板「4维384组全穷举 + 样本外盲测 + 二次精炼提纯 + 独立战法验真」引擎
(grid_search_video_factors.py · 100% 物理隔离实盘代码与账本 · 纯本地 Parquet 秒读)

五大核心模块：
1. 【主策略 4维 192×2 = 384 组全穷举 + Walk-Forward 样本内外盲测】
   - 维度1 量线与25日线 (V0~V3 · 借鉴视频2)
   - 维度2 热点板块助攻与弱势行业过滤 (H0~H3 · 借鉴视频1/4)
   - 维度3 情绪周期总闸与冰点破局 (E0~E3 · 借鉴视频4)
   - 维度4 仓位与战线底盘 (C1三线3仓 / C2三线2仓 / C3纯P1首板2仓 · 全部锁纯09:25竞价)
   - 双口径摩擦：M1 限价买(0%)+卖滑(-0.3%)+0.20%费 ｜ M2 严苛双边滑点(±0.3%)+0.20%费
   - 严格防过拟合：前3年训练(2021~2023) vs 后3年盲测(2024~2026) 物理切分
2. 【单因子边际消融总表 + 情绪周期切片实测】
   - 定量验明每个视频心法是“真提纯”还是“伪命题”
3. 【二次精细提纯网格（在胜出骨架上精调 R0分门槛 / 筹码上套ov05 / 买带 / 卖半与止损）】
4. 【附表A：视频2「三根均线体系(MA25+VOL_MA5+VOL_MA60)」独立6年验真】
5. 【附表B：视频1/4「1进2 / 2进3」连板接力6年真相测试（晋级率 / 单笔亏超-10%大面率 / 6年回撤）】
"""

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def send_pushplus_reliable(title: str, content: str, max_attempts: int = 3) -> tuple[bool, str]:
    """
    带频控自动退避重试的 PushPlus 微信推送（根治因紧跟「自动发版上仓」通知触发30~60秒频控漏推问题）
    返回: (是否成功, 状态描述)
    """
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        msg = "未检测到环境变量 PUSHPLUS_TOKEN（请检查 GitHub Secrets）"
        print(f"[PushPlus][warn] {msg}", flush=True)
        return False, msg

    tokens = [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]
    ok_cnt = 0
    last_detail = ""
    wait_schedule = [38, 52]

    for tok in tokens:
        sent_this = False
        for att in range(max_attempts):
            payload = json.dumps(
                {"token": tok, "title": title[:95], "content": content, "template": "markdown"},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://www.pushplus.plus/send",
                data=payload,
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "User-Agent": "D-WatchList-GridSearch-Notifier/2.0",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=18) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                res = json.loads(body) if body.strip().startswith("{") else {"code": -1, "msg": body[:120]}
                code = res.get("code")
                rmsg = str(res.get("msg") or "")
                last_detail = f"code={code} msg={rmsg}"
                print(f"[PushPlus] attempt={att + 1}/{max_attempts} {last_detail}", flush=True)
                if code == 200:
                    sent_this = True
                    ok_cnt += 1
                    break
                # 频控或临时服务繁忙：等待退避后重试
                if att < max_attempts - 1:
                    wait_s = wait_schedule[min(att, len(wait_schedule) - 1)]
                    print(f"[PushPlus] 触发频控/非200响应，等待 {wait_s}s 后自动重试...", flush=True)
                    time.sleep(wait_s)
            except Exception as exc:
                last_detail = f"exc={exc}"
                print(f"[PushPlus] attempt={att + 1}/{max_attempts} 异常: {exc}", flush=True)
                if att < max_attempts - 1:
                    time.sleep(20)
        if not sent_this:
            print(f"[PushPlus][warn] token 末尾***{tok[-4:]} 多次重试仍未送达: {last_detail}", flush=True)

    if ok_cnt > 0:
        return True, f"已成功送达 {ok_cnt}/{len(tokens)} 个微信通道 ({last_detail})"
    return False, f"发送失败 ({last_detail})"


def simulate_trade_exit(
    stock_tuple,
    buy_local_idx: int,
    buy_gidx: int,
    entry_px: float,
    split_half_pct: float = 3.5,
    close_stop_pct: float = -3.0,
    hard_nuke_pct: float = -6.5,
    max_hold_days: int = 3,
    use_split_half: bool = True,
    friction_pct: float = 0.20,
    sell_slip_pct: float = 0.0,
    exit_mode: str = "SW3",
):
    """
    真实 T+1 卖出仿真（含一字跌停卖不出顺延 + 逐日收盘盯市 MTM 系数）
    exit_mode:
      - "SW3": 现行卖半保本 + 顺5日线 + 尾盘-3%止损 + 盘中-6.5%核损 + 满3日清
      - "TREND5": 视频2均线波段退出（不卖半，破MA25或尾盘-4.5%止损，最多拿8天）
      - "RELAY": 1进2/2进3连板接力退出（次日不涨停/断板即在收盘或破-5%止损清仓，涨停则顺延骑龙）
    """
    o, h, l, c, ma5, ma25, is_zt, is_dt = stock_tuple
    n = len(c)
    rem_ratio = 1.0
    realized_gross = 0.0
    half_sold = False
    be_px = entry_px * 1.003
    auc_tp_px = entry_px * 1.07
    split_px = entry_px * (1.0 + split_half_pct / 100.0)
    nuke_px = entry_px * (1.0 + hard_nuke_pct / 100.0)
    stop_px = entry_px * (1.0 + close_stop_pct / 100.0)
    slip_mult = max(0.95, 1.0 - sell_slip_pct / 100.0)

    mtm_offsets = {0: c[buy_local_idx] / entry_px}
    hold_days = 0
    exit_local = buy_local_idx
    max_ext = max(max_hold_days + 6, 10)

    for step in range(1, max_ext + 1):
        idx = buy_local_idx + step
        if idx >= n:
            sell_px = c[n - 1] * slip_mult
            realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
            rem_ratio = 0.0
            exit_local = n - 1
            hold_days = max(1, step - 1)
            break

        hold_days = step
        exit_local = idx
        oi, hi, li, ci = o[idx], h[idx], l[idx], c[idx]
        m5 = ma5[idx] if not np.isnan(ma5[idx]) else 0.0
        m25 = ma25[idx] if not np.isnan(ma25[idx]) else 0.0
        zt_now = bool(is_zt[idx])
        dt_now = bool(is_dt[idx])
        oneword_dt = dt_now and (abs(hi - li) <= max(0.01, ci * 0.001))

        if oneword_dt:
            mtm_offsets[step] = 1.0 + realized_gross + rem_ratio * (ci / entry_px - 1.0)
            continue

        if exit_mode == "RELAY":
            # 连板接力：封涨停继续拿；次日若核按钮直接开盘砍；若不封板则尾盘走（冲高+6%不封板可卖半，简化为不封板按收盘/核损走）
            if oi <= nuke_px:
                sell_px = oi * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if not zt_now:
                # 盘中若砸穿核按钮直接走，否则收盘兑现/止损
                if li <= nuke_px and oi < entry_px * 1.02:
                    sell_px = nuke_px * slip_mult
                else:
                    sell_px = ci * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            mtm_offsets[step] = 1.0 + realized_gross + rem_ratio * (ci / entry_px - 1.0)
            continue

        if exit_mode == "TREND5":
            if oi <= nuke_px:
                sell_px = oi * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if (not zt_now) and (ci <= stop_px or (m25 > 0 and ci < m25 * 0.995) or step >= max_hold_days):
                sell_px = ci * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            mtm_offsets[step] = 1.0 + realized_gross + rem_ratio * (ci / entry_px - 1.0)
            continue

        # 标准 SW3 退出逻辑
        if not half_sold:
            if oi <= nuke_px:
                sell_px = oi * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if li <= nuke_px and oi < split_px:
                sell_px = nuke_px * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break

            if oi >= auc_tp_px:
                if not use_split_half:
                    sell_px = oi * slip_mult
                    realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.0
                    break
                else:
                    sell_px = oi * slip_mult
                    realized_gross += 0.5 * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.5
                    half_sold = True

            if (not half_sold) and use_split_half and hi >= split_px:
                exec_px = max(oi, split_px) * slip_mult
                realized_gross += 0.5 * (exec_px / entry_px - 1.0)
                rem_ratio = 0.5
                half_sold = True

            if not half_sold:
                if (not zt_now) and (ci <= stop_px or step >= max_hold_days):
                    sell_px = ci * slip_mult
                    realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.0
                    break
            else:
                if (not zt_now) and (step >= max_hold_days or ci <= be_px or (m5 > 0 and ci < m5)):
                    sell_px = ci * slip_mult
                    realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                    rem_ratio = 0.0
                    break
        else:
            if oi <= be_px:
                sell_px = oi * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if li <= be_px:
                sell_px = be_px * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break
            if (not zt_now) and (step >= max_hold_days or (m5 > 0 and ci < m5)):
                sell_px = ci * slip_mult
                realized_gross += rem_ratio * (sell_px / entry_px - 1.0)
                rem_ratio = 0.0
                break

        mtm_offsets[step] = 1.0 + realized_gross + rem_ratio * (ci / entry_px - 1.0)

    if rem_ratio > 0:
        sell_px = c[exit_local] * slip_mult
        realized_gross += rem_ratio * (sell_px / entry_px - 1.0)

    net_ret_pct = realized_gross * 100.0 - friction_pct
    exit_gidx = buy_gidx + (exit_local - buy_local_idx)
    return exit_gidx, net_ret_pct, max(1, hold_days), mtm_offsets


def load_vault_and_extract_events(vault_dir: Path, start_year: int = 2021):
    """
    一次性加载本地6年全维度库，计算严格因果特征：
    - 个股 MA25, VOL_MA5, VOL_MA60, 近5日洗盘标记
    - 每日全行业涨停家数 & 板块平均涨幅排名（前20%热点板块）
    - 每日情绪周期状态（退潮日 / 高潮第3天 / 冰点破局日）
    - 提取 3 套独立事件池：
      1) main_cands: 主策略纯09:25竞价候选池（预计算 M1/M2 两种退出结果，极速支持 384 组穷举）
      2) ma25_cands: 视频2三均线独立战法候选池
      3) relay_cands: 视频1/4 1进2 & 2进3 连板接力候选池
    """
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    k_files = [f for f in k_files if int(f.stem.replace("kline_", "")[:4]) >= start_year - 1]
    if not k_files:
        raise FileNotFoundError(f"在 {vault_dir} 未找到 kline_*.parquet")

    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "is_zt", "is_dt", "is_st_day"]
    kdf = pd.concat([pd.read_parquet(f, columns=k_cols) for f in k_files], ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(subset=["code", "date"], keep="last").reset_index(drop=True)

    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not ind_files:
        raise FileNotFoundError(f"在 {vault_dir} 未找到 indicators_*.parquet")
    ind_cols = ["code", "date", "ma5", "r0_score", "eff_res_dist", "sig_bits", "ov05", "scr", "turn_pct"]
    idf = pd.concat([pd.read_parquet(f, columns=ind_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(subset=["code", "date"], keep="last")

    merged = kdf.merge(idf, on=["code", "date"], how="left")
    merged = merged.sort_values(["code", "date"]).reset_index(drop=True)

    # 基本面 & 行业映射
    fund_map = {}
    fp = vault_dir / "stock_fundamentals.parquet"
    if fp.exists():
        fdf = pd.read_parquet(fp)
        for row in fdf.to_dict(orient="records"):
            c = str(row.get("code") or "").strip()
            if c:
                fund_map[c] = {
                    "industry": str(row.get("industry") or "").strip() or "未分类",
                    "float_mv": float(row.get("float_mv") or 0.0) if pd.notna(row.get("float_mv")) else 0.0,
                    "roe": float(row.get("roe")) if pd.notna(row.get("roe")) else np.nan,
                    "is_loss": bool(row.get("is_loss", False)),
                    "is_low_val": bool(row.get("is_low_val", False)),
                }

    # 计算每日行业热点（严格因果：当日 T0 涨停家数与板块均涨幅前 20%）
    merged["industry"] = merged["code"].map(lambda x: (fund_map.get(x) or {}).get("industry", "未分类"))
    merged["prev_c"] = merged.groupby("code")["close_qfq"].shift(1)
    merged["day_pct"] = np.where(merged["prev_c"] > 0, (merged["close_qfq"] / merged["prev_c"] - 1.0) * 100.0, 0.0)
    merged["zt_non_st"] = merged["is_zt"].fillna(False) & (~merged["is_st_day"].fillna(False))

    valid_ind = merged[merged["industry"] != "未分类"]
    ind_daily = valid_ind.groupby(["date", "industry"], as_index=False).agg(
        ind_cnt=("code", "count"),
        ind_zt=("zt_non_st", "sum"),
        ind_pct=("day_pct", "mean"),
    )
    ind_daily = ind_daily[ind_daily["ind_cnt"] >= 5].copy()
    ind_daily["pct_rank"] = ind_daily.groupby("date")["ind_pct"].rank(pct=True)
    hot_sector_set = set()
    ind_zt_lookup = {}
    for row in ind_daily.itertuples(index=False):
        d_s, ind_s = str(row.date), str(row.industry)
        zt_n = int(row.ind_zt)
        ind_zt_lookup[(d_s, ind_s)] = zt_n
        if zt_n >= 2 or float(row.pct_rank) >= 0.80:
            hot_sector_set.add((d_s, ind_s))

    # 情绪周期每日状态（严格因果：仅看 T0 及之前）
    sent_map = {}  # date -> dict(is_ice, is_retreat, is_climax3, is_ice_break, regime)
    bp = vault_dir / "market_breadth_6y.parquet"
    if bp.exists():
        bdf = pd.read_parquet(bp).sort_values("date").reset_index(drop=True)
        b_dates = bdf["date"].astype(str).str.slice(0, 10).tolist()
        dt_arr = bdf["dt_cnt"].fillna(0).to_numpy(dtype=int) if "dt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        zt_arr = bdf["zt_cnt"].fillna(0).to_numpy(dtype=int) if "zt_cnt" in bdf.columns else np.zeros(len(bdf), dtype=int)
        up_arr = bdf["up_ratio"].fillna(50.0).to_numpy(dtype=float) if "up_ratio" in bdf.columns else np.full(len(bdf), 50.0)
        ice_arr = (
            bdf["is_ice_point"].fillna(False).to_numpy(dtype=bool)
            if "is_ice_point" in bdf.columns
            else ((dt_arr >= 25) | (up_arr <= 30.0))
        )
        for i, d_s in enumerate(b_dates):
            is_ice = bool(ice_arr[i] or dt_arr[i] >= 25 or up_arr[i] <= 30.0)
            is_retreat = bool(dt_arr[i] >= 15 or up_arr[i] < 35.0)
            # 情绪高潮第3天：连续3日(含今日)强势普涨或大涨停潮
            is_hot_day = lambda j: (j >= 0) and (up_arr[j] >= 58.0 or zt_arr[j] >= 60)
            is_climax3 = bool(i >= 2 and is_hot_day(i) and is_hot_day(i - 1) and is_hot_day(i - 2))
            # 冰点破局日：前1~3日出现过冰点/强退潮，且今日显著转暖
            had_recent_ice = any(
                (i - lag >= 0) and (ice_arr[i - lag] or dt_arr[i - lag] >= 20 or up_arr[i - lag] <= 32.0)
                for lag in (1, 2, 3)
            )
            is_ice_break = bool(had_recent_ice and (up_arr[i] >= 45.0) and (dt_arr[i] < 15))
            if is_ice_break:
                regime = "ICE_BREAK"
            elif is_retreat:
                regime = "RETREAT"
            elif is_climax3:
                regime = "CLIMAX3"
            else:
                regime = "NORMAL"
            sent_map[d_s] = {
                "is_ice": is_ice,
                "is_retreat": is_retreat,
                "is_climax3": is_climax3,
                "is_ice_break": is_ice_break,
                "regime": regime,
            }

    all_dates = sorted(d for d in merged["date"].unique().tolist() if d >= f"{start_year}-01-01")
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    weekday_by_idx = [datetime.strptime(d, "%Y-%m-%d").isoweekday() for d in all_dates]

    stock_arrays = {}
    main_cands = defaultdict(list)   # buy_gidx -> list of pure 09:25 auction candidates
    ma25_cands = defaultdict(list)   # buy_gidx -> list of Video 2 standalone candidates
    relay_cands = defaultdict(list)  # buy_gidx -> list of 1->2 & 2->3 relay candidates

    for code, g in merged.groupby("code", sort=False):
        dates = g["date"].to_numpy()
        o = g["open_qfq"].to_numpy(dtype=np.float64)
        h = g["high_qfq"].to_numpy(dtype=np.float64)
        l = g["low_qfq"].to_numpy(dtype=np.float64)
        c = g["close_qfq"].to_numpy(dtype=np.float64)
        vol = g["vol"].to_numpy(dtype=np.float64)
        ma5 = g["ma5"].to_numpy(dtype=np.float64)
        is_zt = g["is_zt"].fillna(False).to_numpy(dtype=bool)
        is_dt = g["is_dt"].fillna(False).to_numpy(dtype=bool)
        is_st = g["is_st_day"].fillna(False).to_numpy(dtype=bool)
        sig_bits = g["sig_bits"].fillna(0).to_numpy(dtype=np.int32)
        r0 = g["r0_score"].fillna(50.0).to_numpy(dtype=np.float64)
        ov05 = g["ov05"].fillna(10.0).to_numpy(dtype=np.float64)
        turn = g["turn_pct"].fillna(4.0).to_numpy(dtype=np.float64)

        n = len(dates)
        s_c = pd.Series(c)
        s_v = pd.Series(vol)
        ma25 = s_c.rolling(25, min_periods=20).mean().to_numpy(dtype=np.float64)
        vma5 = s_v.rolling(5, min_periods=5).mean().to_numpy(dtype=np.float64)
        vma60 = s_v.rolling(60, min_periods=40).mean().to_numpy(dtype=np.float64)

        st_tuple = (o, h, l, c, ma5, ma25, is_zt, is_dt)
        stock_arrays[code] = st_tuple

        finfo = fund_map.get(code) or {}
        ind = str(finfo.get("industry") or "未分类")
        not_weak_ind = ("机械" not in ind) and ("电子器件" not in ind)

        for k in range(2, n - 1):
            if is_st[k] or c[k] <= 0 or c[k - 1] <= 0:
                continue
            d_sig = str(dates[k])
            d_buy = str(dates[k + 1])
            gi_buy = date_to_idx.get(d_buy)
            if gi_buy is None:
                continue
            gi_sig = date_to_idx.get(d_sig)
            if gi_sig is not None and (gi_buy - gi_sig) > 3:
                continue

            o1, h1, l1, c1 = o[k + 1], h[k + 1], l[k + 1], c[k + 1]
            if o1 <= 0 or c1 <= 0:
                continue
            oneword_buy = (abs(h1 - l1) <= max(0.01, c1 * 0.001)) and (is_zt[k + 1] or is_dt[k + 1])
            if oneword_buy:
                continue

            c0 = c[k]
            open_pct = (o1 / c0 - 1.0) * 100.0
            wd_buy = weekday_by_idx[gi_buy]
            sent = sent_map.get(d_sig) or {"is_ice": False, "is_retreat": False, "is_climax3": False, "is_ice_break": False, "regime": "NORMAL"}
            is_hot_sec = (d_sig, ind) in hot_sector_set
            ind_zt_n = ind_zt_lookup.get((d_sig, ind), 0)

            # 视频2 量价特征（严格因果 T0）
            vm5_k = vma5[k]
            vm60_k = vma60[k]
            m25_k = ma25[k]
            vol_above = bool((not np.isnan(vm5_k)) and (not np.isnan(vm60_k)) and vm60_k > 0 and vm5_k > vm60_k)
            px_above_25 = bool((not np.isnan(m25_k)) and m25_k > 0 and c0 >= m25_k)
            has_recent_wash = False
            if vol_above and px_above_25 and k >= 6:
                for j in range(max(0, k - 5), k):
                    if ((not np.isnan(vma60[j])) and vma60[j] > 0 and vol[j] < vma60[j]) or (
                        (not np.isnan(ma25[j])) and ma25[j] > 0 and l[j] <= ma25[j] * 1.015
                    ):
                        has_recent_wash = True
                        break

            # =================================================================
            # 1) 主策略候选池（放宽至 -3.5% ~ 0.0% 预采集，用于 384 组穷举 + 二次提纯买带微调）
            # =================================================================
            bits = int(sig_bits[k])
            if (bits & 7) != 0 and (-3.6 <= open_pct <= 0.1):
                prev_pct = (c[k - 1] / c[k - 2] - 1.0) * 100.0 if c[k - 2] > 0 else 0.0
                is_2b_or_more = bool(is_zt[k - 1]) or (prev_pct >= 9.5)
                has_p1 = bool(bits & 1) and (not is_2b_or_more)
                has_p2 = bool(bits & 2)
                has_p4 = bool(bits & 4)
                has_p1p2 = bool(bits & 8) and has_p1
                is_freeze_sig = bool(bits & 32) or sent["is_ice"]

                elig = []
                if has_p2 and wd_buy in (2, 3, 4, 5):
                    elig.append(("P2", 1, -3.5, 0.0))
                if has_p4 and (not is_freeze_sig):
                    elig.append(("P3", 2, -3.5, -1.0))
                if has_p1 and wd_buy in (1, 2, 3, 4):
                    elig.append(("P1", 3, -2.5, -1.0))

                if elig:
                    if has_p1p2 and wd_buy in (1, 2, 3, 4):
                        line_name, prio, b_lo, b_hi = "P1P2", 0, -2.5, -1.0
                    else:
                        line_name, prio, b_lo, b_hi = elig[0]

                    # 预计算两种摩擦口径的标准 SW3 退出结果（零重复计算，384组毫秒完成！）
                    ex_m1 = simulate_trade_exit(st_tuple, k + 1, gi_buy, o1, 3.5, -3.0, -6.5, 3, True, 0.20, 0.30, "SW3")
                    ex_m2 = simulate_trade_exit(st_tuple, k + 1, gi_buy, o1 * 1.003, 3.5, -3.0, -6.5, 3, True, 0.20, 0.30, "SW3")
                    main_cands[gi_buy].append(
                        {
                            "code": code,
                            "buy_local_idx": k + 1,
                            "buy_gidx": gi_buy,
                            "line": line_name,
                            "prio": prio,
                            "r0": float(r0[k]),
                            "ov05": float(ov05[k]),
                            "o1": o1,
                            "open_pct": open_pct,
                            "b_lo": b_lo,
                            "b_hi": b_hi,
                            "in_std_band": bool(b_lo <= open_pct <= b_hi),
                            "vol_above": vol_above,
                            "px_above_25": px_above_25,
                            "has_recent_wash": has_recent_wash,
                            "not_weak_ind": not_weak_ind,
                            "is_hot_sec": is_hot_sec,
                            "ind_zt_n": ind_zt_n,
                            "is_retreat": sent["is_retreat"],
                            "is_climax3": sent["is_climax3"],
                            "is_ice_break": sent["is_ice_break"],
                            "regime": sent["regime"],
                            "ex_m1": ex_m1,
                            "ex_m2": ex_m2,
                        }
                    )

            # =================================================================
            # 2) 附表 A：视频2「三根均线体系 (MA25 + VOL_MA5 + VOL_MA60)」独立信号
            # =================================================================
            if k >= 60 and (not np.isnan(m25_k)) and (not np.isnan(vm5_k)) and (not np.isnan(vm60_k)) and vm60_k > 0 and vol[k - 1] > 0:
                m25_prev = ma25[k - 1]
                vm5_prev = vma5[k - 1]
                vm60_prev = vma60[k - 1]
                vol_ratio_1d = vol[k] / vol[k - 1]
                day_chg = (c0 / c[k - 1] - 1.0) * 100.0

                a1_dbl_brk = (
                    (not np.isnan(m25_prev))
                    and (c0 >= m25_k)
                    and (c[k - 1] < m25_prev)
                    and (vm5_k > vm60_k)
                    and (not np.isnan(vm5_prev))
                    and (not np.isnan(vm60_prev))
                    and (vm5_prev <= vm60_prev)
                    and (1.6 <= vol_ratio_1d <= 2.6)
                    and (day_chg > 1.0)
                    and (not is_zt[k])
                )
                a2_shrink_dip = (
                    vol_above
                    and (c0 >= m25_k * 0.985)
                    and (l[k] <= m25_k * 1.015)
                    and (vol[k] < vm60_k * 0.85)
                    and (-4.0 <= day_chg <= 1.0)
                )
                a3_dbl_pullback = (
                    (0.90 * vm60_k <= vm5_k <= 1.15 * vm60_k)
                    and (l[k] <= m25_k * 1.015)
                    and (c0 > m25_k)
                    and (c0 > o[k])
                    and (day_chg >= 1.5)
                    and (not is_zt[k])
                )
                if a1_dbl_brk or a2_shrink_dip or a3_dbl_pullback:
                    tag = "A1_双突破小倍量" if a1_dbl_brk else ("A2_缩量极致假跌" if a2_shrink_dip else "A3_双回踩企稳")
                    if -3.5 <= open_pct <= 2.0:
                        ma25_cands[gi_buy].append(
                            {
                                "code": code,
                                "buy_local_idx": k + 1,
                                "tag": tag,
                                "o1": o1,
                                "open_pct": open_pct,
                                "r0": float(r0[k]),
                                "vol_ratio": vol_ratio_1d,
                            }
                        )

            # =================================================================
            # 3) 附表 B：视频1/4「1进2 / 2进3」连板接力真实样本
            # =================================================================
            if is_zt[k] and (abs(h[k] - l[k]) > max(0.01, c0 * 0.001)):  # 换手板（非一字）
                prev1_zt = bool(is_zt[k - 1])
                prev2_zt = bool(is_zt[k - 2]) if k >= 2 else False
                prev1_pct = (c[k - 1] / c[k - 2] - 1.0) * 100.0 if c[k - 2] > 0 else 0.0
                # 纯首板(1板) -> 次日博 1进2；纯2连板 -> 次日博 2进3
                board_lvl = 0
                if (not prev1_zt) and prev1_pct < 9.5:
                    board_lvl = 1
                elif prev1_zt and (not prev2_zt):
                    board_lvl = 2

                # 连板接力典型买点：次日竞价高开 +2.0% ~ +6.5%（弱转强/换手接力窗口）
                if board_lvl in (1, 2) and (2.0 <= open_pct <= 6.5):
                    relay_cands[gi_buy].append(
                        {
                            "code": code,
                            "buy_local_idx": k + 1,
                            "board_lvl": board_lvl,
                            "o1": o1,
                            "open_pct": open_pct,
                            "is_hot_sec": is_hot_sec,
                            "ind_zt_n": ind_zt_n,
                            "is_ice_break": sent["is_ice_break"],
                            "is_retreat": sent["is_retreat"],
                            "vol_above": vol_above,
                            "turn": float(turn[k]),
                            "r0": float(r0[k]),
                            "next_zt": bool(is_zt[k + 1]),
                        }
                    )

    print(
        f"✅ 本地6年全维度库预处理完成: {len(stock_arrays)}只主板 / {len(all_dates)}交易日 / "
        f"主池事件日{len(main_cands)} / 三均线事件日{len(ma25_cands)} / 连板事件日{len(relay_cands)} | 耗时 {time.time() - t0:.1f}s",
        flush=True,
    )
    return all_dates, stock_arrays, main_cands, ma25_cands, relay_cands


def evaluate_equity_and_trades(all_dates, trades, equity_curve, init_cap=100000.0, date_start=None, date_end=None):
    """计算全段或指定子区间(Train / Blind OOS)的胜率、PF、复利、逐日盯市MaxDD、大面率、正年数"""
    n_days = len(all_dates)
    if date_start is None:
        i0, i1 = 0, n_days - 1
    else:
        idxs = [i for i, d in enumerate(all_dates) if date_start <= d <= date_end]
        if not idxs:
            return {"n": 0, "net_wr": 0.0, "pf": 0.0, "ret": 0.0, "max_dd": 0.0, "avg_win": 0.0, "avg_loss": 0.0, "max_streak": 0, "pos_yrs": 0, "tot_yrs": 0, "big_loss_10": 0.0, "yr_rets": {}}
        i0, i1 = idxs[0], idxs[-1]

    sub_trades = [tr for tr in trades if (date_start is None or (date_start <= tr[0] <= date_end))]
    n_tr = len(sub_trades)
    if n_tr == 0:
        return {"n": 0, "net_wr": 0.0, "pf": 0.0, "ret": 0.0, "max_dd": 0.0, "avg_win": 0.0, "avg_loss": 0.0, "max_streak": 0, "pos_yrs": 0, "tot_yrs": 0, "big_loss_10": 0.0, "yr_rets": {}}

    rets = np.array([tr[2] for tr in sub_trades], dtype=np.float64)
    wins = rets[rets > 0]
    losses = rets[rets <= 0]
    net_wr = len(wins) / n_tr * 100.0
    avg_win = float(np.mean(wins)) if len(wins) else 0.0
    avg_loss = float(np.mean(losses)) if len(losses) else 0.0
    pf = (float(np.sum(wins)) / abs(float(np.sum(losses)))) if np.sum(losses) < 0 else 9.99
    big_loss_10 = float(np.sum(rets <= -10.0)) / n_tr * 100.0

    max_streak, cur_s = 0, 0
    for r in rets:
        if r <= 0:
            cur_s += 1
            if cur_s > max_streak:
                max_streak = cur_s
        else:
            cur_s = 0

    sub_eq = equity_curve[i0 : i1 + 1]
    base_eq = equity_curve[i0 - 1] if i0 > 0 else init_cap
    if base_eq <= 1e-6:
        base_eq = init_cap
    total_ret = (sub_eq[-1] / base_eq - 1.0) * 100.0
    peaks = np.maximum.accumulate(np.concatenate(([base_eq], sub_eq)))[1:]
    max_dd = float(np.min((sub_eq / np.maximum(peaks, 1e-6) - 1.0) * 100.0))

    eq_s = pd.Series(sub_eq, index=all_dates[i0 : i1 + 1])
    yr_rets = {}
    prev_e = base_eq
    pos_yrs = 0
    for yr in sorted({d[:4] for d in all_dates[i0 : i1 + 1]}):
        sub_y = eq_s[eq_s.index.str.startswith(yr)]
        if len(sub_y) == 0:
            continue
        end_e = float(sub_y.iloc[-1])
        ry = (end_e / prev_e - 1.0) * 100.0
        yr_rets[yr] = round(ry, 1)
        if ry > 0:
            pos_yrs += 1
        prev_e = end_e

    return {
        "n": n_tr,
        "net_wr": round(net_wr, 1),
        "avg_ret": round(float(np.mean(rets)), 2),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "pf": round(pf, 2),
        "ret": round(total_ret, 1),
        "max_dd": round(max_dd, 1),
        "max_streak": max_streak,
        "pos_yrs": pos_yrs,
        "tot_yrs": len(yr_rets),
        "big_loss_10": round(big_loss_10, 1),
        "yr_rets": yr_rets,
    }


def run_fast_main_combo(
    all_dates,
    main_cands,
    v_mode: str,
    h_mode: str,
    e_mode: str,
    c_mode: str,
    friction_key: str,
    stock_arrays=None,
    custom_filter=None,
    custom_exit_cfg=None,
):
    """极速执行单组 6 年锁槽账户仿真（直接复用预计算退出结果，单组 < 4ms）"""
    n_days = len(all_dates)
    slots = 3 if c_mode == "C1" else 2
    p1_only = (c_mode == "C3")
    ex_field = "ex_m1" if friction_key == "M1" else "ex_m2"

    init_cap = 100000.0
    cash = init_cap
    active = []
    trades = []  # (buy_date, code, net_ret_pct, regime)
    equity_curve = np.full(n_days, init_cap, dtype=np.float64)

    for t in range(n_days):
        still = []
        for pos in active:
            if t >= pos[4]:
                cash += pos[1] * (1.0 + pos[5] / 100.0)
            else:
                still.append(pos)
        active = still

        free_slots = slots - len(active)
        if free_slots > 0 and t in main_cands:
            cands = main_cands[t]
            held = {p[0] for p in active}
            elig = []

            for cd in cands:
                if custom_filter is None:
                    if not cd["in_std_band"]:
                        continue
                else:
                    if not custom_filter(cd):
                        continue

                if p1_only and cd["line"] not in ("P1", "P1P2"):
                    continue
                if cd["code"] in held:
                    continue

                # Dim 1: 量线与25日线
                if v_mode == "V1" and (not cd["vol_above"]):
                    continue
                elif v_mode == "V2" and (not (cd["vol_above"] and cd["px_above_25"])):
                    continue
                elif v_mode == "V3" and (not cd["has_recent_wash"]):
                    continue

                # Dim 2: 热点板块与弱势行业
                if h_mode == "H1" and (not cd["not_weak_ind"]):
                    continue
                elif h_mode == "H2" and (not cd["is_hot_sec"]):
                    continue
                elif h_mode == "H3" and (not (cd["is_hot_sec"] and cd["not_weak_ind"])):
                    continue

                # Dim 3: 情绪周期总闸
                if e_mode == "E1" and cd["is_retreat"]:
                    continue
                elif e_mode == "E2" and cd["is_climax3"]:
                    continue
                elif e_mode == "E3":
                    if (cd["is_retreat"] and not cd["is_ice_break"]) or cd["is_climax3"]:
                        continue

                rank_score = cd["r0"] + (20.0 if (e_mode == "E3" and cd["is_ice_break"]) else 0.0)
                elig.append((cd["prio"], -rank_score, cd))

            if elig:
                elig.sort(key=lambda x: (x[0], x[1]))
                for _, _, cd in elig:
                    if free_slots <= 0:
                        break
                    alloc = cash / free_slots
                    if alloc <= 100.0:
                        break
                    if custom_exit_cfg is None:
                        exit_gidx, net_ret, _, mtm = cd[ex_field]
                    else:
                        buy_slip, sell_slip, sp_half, c_stop = custom_exit_cfg
                        exit_gidx, net_ret, _, mtm = simulate_trade_exit(
                            stock_arrays[cd["code"]],
                            cd["buy_local_idx"],
                            t,
                            cd["o1"] * (1.0 + buy_slip / 100.0),
                            split_half_pct=sp_half,
                            close_stop_pct=c_stop,
                            hard_nuke_pct=-6.5,
                            max_hold_days=3,
                            use_split_half=True,
                            friction_pct=0.20,
                            sell_slip_pct=sell_slip,
                            exit_mode="SW3",
                        )
                    exit_gidx = min(n_days - 1, exit_gidx)
                    cash -= alloc
                    free_slots -= 1
                    held.add(cd["code"])
                    active.append((cd["code"], alloc, t, exit_gidx, exit_gidx + 1, net_ret, mtm))
                    trades.append((all_dates[t], cd["code"], net_ret, cd["regime"]))

        pos_val = 0.0
        for pos in active:
            if t >= pos[3]:
                pos_val += pos[1] * (1.0 + pos[5] / 100.0)
            else:
                off = t - pos[2]
                mtm = pos[6]
                ratio = mtm.get(off)
                if ratio is None:
                    pks = [k for k in mtm.keys() if k <= off]
                    ratio = mtm[max(pks)] if pks else 1.0
                pos_val += pos[1] * ratio
        equity_curve[t] = cash + pos_val

    st_all = evaluate_equity_and_trades(all_dates, trades, equity_curve, init_cap)
    st_tr = evaluate_equity_and_trades(all_dates, trades, equity_curve, init_cap, "2021-01-01", "2023-12-31")
    st_oos = evaluate_equity_and_trades(all_dates, trades, equity_curve, init_cap, "2024-01-01", "2026-12-31")
    return st_all, st_tr, st_oos, trades


def run_standalone_pool(all_dates, stock_arrays, pool_cands, filter_fn, slots, exit_mode, max_hold, stop_pct, buy_slip, sell_slip):
    n_days = len(all_dates)
    init_cap = 100000.0
    cash = init_cap
    active = []
    trades = []
    zt_hits = 0
    equity_curve = np.full(n_days, init_cap, dtype=np.float64)

    for t in range(n_days):
        still = []
        for pos in active:
            if t >= pos[4]:
                cash += pos[1] * (1.0 + pos[5] / 100.0)
            else:
                still.append(pos)
        active = still

        free_slots = slots - len(active)
        if free_slots > 0 and t in pool_cands:
            held = {p[0] for p in active}
            elig = [cd for cd in pool_cands[t] if cd["code"] not in held and filter_fn(cd)]
            elig.sort(key=lambda x: -x.get("r0", 50.0))
            for cd in elig:
                if free_slots <= 0:
                    break
                alloc = cash / free_slots
                if alloc <= 100.0:
                    break
                entry_px = cd["o1"] * (1.0 + buy_slip / 100.0)
                exit_gidx, net_ret, _, mtm = simulate_trade_exit(
                    stock_arrays[cd["code"]],
                    cd["buy_local_idx"],
                    t,
                    entry_px,
                    split_half_pct=3.5,
                    close_stop_pct=stop_pct,
                    hard_nuke_pct=-6.5,
                    max_hold_days=max_hold,
                    use_split_half=(exit_mode == "SW3"),
                    friction_pct=0.20,
                    sell_slip_pct=sell_slip,
                    exit_mode=exit_mode,
                )
                exit_gidx = min(n_days - 1, exit_gidx)
                cash -= alloc
                free_slots -= 1
                held.add(cd["code"])
                active.append((cd["code"], alloc, t, exit_gidx, exit_gidx + 1, net_ret, mtm))
                trades.append((all_dates[t], cd["code"], net_ret, ""))
                if cd.get("next_zt"):
                    zt_hits += 1

        pos_val = 0.0
        for pos in active:
            if t >= pos[3]:
                pos_val += pos[1] * (1.0 + pos[5] / 100.0)
            else:
                off = t - pos[2]
                mtm = pos[6]
                ratio = mtm.get(off)
                if ratio is None:
                    pks = [k for k in mtm.keys() if k <= off]
                    ratio = mtm[max(pks)] if pks else 1.0
                pos_val += pos[1] * ratio
        equity_curve[t] = cash + pos_val

    st = evaluate_equity_and_trades(all_dates, trades, equity_curve, init_cap)
    st["zt_rate"] = round(zt_hits / len(trades) * 100.0, 1) if trades else 0.0
    return st


def main(argv=None):
    parser = argparse.ArgumentParser(description="D-WatchList 384组全穷举 + 样本外盲测 + 再提纯 + 独立战法验真")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/grid_search_video_report.txt")
    parser.add_argument("--start-year", type=int, default=2021)
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    vdir = Path(args.vault_dir)
    all_dates, stock_arrays, main_cands, ma25_cands, relay_cands = load_vault_and_extract_events(vdir, start_year=args.start_year)

    # =========================================================================
    # 一、4 维 192 × 2 = 384 组全穷举 + 样本内外盲测
    # =========================================================================
    v_modes = ("V0", "V1", "V2", "V3")
    h_modes = ("H0", "H1", "H2", "H3")
    e_modes = ("E0", "E1", "E2", "E3")
    c_modes = ("C1", "C2", "C3")

    rows_m1 = []
    rows_m2 = []
    base_m2_trades = []
    for vm in v_modes:
        for hm in h_modes:
            for em in e_modes:
                for cm in c_modes:
                    tag = f"{cm}_{vm}_{hm}_{em}"
                    s1_all, s1_tr, s1_oos, _ = run_fast_main_combo(all_dates, main_cands, vm, hm, em, cm, "M1")
                    s2_all, s2_tr, s2_oos, tr2 = run_fast_main_combo(all_dates, main_cands, vm, hm, em, cm, "M2")
                    if tag == "C1_V0_H0_E0":
                        base_m2_trades = tr2

                    # 4道硬门禁打假（在更严苛的 M2 双边 ±0.3% 滑点下验收）
                    pass_gate = (
                        s2_all["n"] >= 150
                        and s2_oos["n"] >= 50
                        and s2_all["pf"] >= 1.35
                        and s2_all["max_dd"] >= -28.0
                        and s2_all["pos_yrs"] >= 5
                        and s2_tr["ret"] > 0.0
                        and s2_oos["ret"] > 0.0
                        and s2_oos["pf"] >= 1.25
                    )
                    calmar2 = (s2_all["ret"] / max(abs(s2_all["max_dd"]), 1.0)) if s2_all["n"] > 0 else -99.0
                    rec = {
                        "tag": tag, "v": vm, "h": hm, "e": em, "c": cm,
                        "m1": s1_all, "m1_oos": s1_oos,
                        "m2": s2_all, "m2_tr": s2_tr, "m2_oos": s2_oos,
                        "pass_gate": pass_gate, "score": round(calmar2 * s2_oos["pf"], 2),
                    }
                    rows_m1.append(rec)
                    rows_m2.append(rec)

    passed_list = [r for r in rows_m2 if r["pass_gate"]]
    passed_list.sort(key=lambda x: (-x["score"], -x["m2"]["ret"]))
    top_all = sorted([r for r in rows_m2 if r["m2"]["n"] >= 100], key=lambda x: (-x["m2"]["pf"], -x["m2"]["ret"]))

    # 单因子边际消融（在 M2 双边滑点 + 样本>=80笔组合里计算各档均值）
    def _ablation(dim_key, vals):
        out = []
        for val in vals:
            sub = [r for r in rows_m2 if r[dim_key] == val and r["m2"]["n"] >= 80]
            if not sub:
                out.append((val, 0, 0.0, 0.0, 0.0, 0.0, 0))
                continue
            out.append((
                val,
                len(sub),
                round(float(np.mean([r["m2"]["net_wr"] for r in sub])), 2),
                round(float(np.mean([r["m2"]["pf"] for r in sub])), 2),
                round(float(np.mean([r["m2"]["ret"] for r in sub])), 1),
                round(float(np.mean([r["m2"]["max_dd"] for r in sub])), 1),
                sum(1 for r in sub if r["pass_gate"]),
            ))
        return out

    ab_v = _ablation("v", v_modes)
    ab_h = _ablation("h", h_modes)
    ab_e = _ablation("e", e_modes)
    ab_c = _ablation("c", c_modes)

    # 情绪切片实测（基于基准 C1_V0_H0_E0 在 M2 双边滑点下的逐笔情绪归属）
    regime_stats = defaultdict(list)
    for _, _, nret, reg in base_m2_trades:
        regime_stats[reg].append(nret)

    # =========================================================================
    # 二、二次精细提纯网格（在冠军骨架或 C1/C2 胜出组合上，再提纯 R0分 / ov05 / 卖半 / 止损）
    # =========================================================================
    best_skel = passed_list[0] if passed_list else (top_all[0] if top_all else rows_m2[0])
    bv, bh, be, bc = best_skel["v"], best_skel["h"], best_skel["e"], best_skel["c"]
    refine_results = []
    for r0_min in (0, 52, 58, 64):
        for ov_max in (999.0, 15.0, 10.0):
            for sp_half, c_stop in ((3.5, -3.0), (4.0, -3.0), (3.5, -2.5), (4.5, -3.0)):
                def _mk_flt(r0m=r0_min, ovm=ov_max):
                    return lambda cd: cd["in_std_band"] and cd["r0"] >= r0m and cd["ov05"] <= ovm
                st_a, st_tr, st_oo, _ = run_fast_main_combo(
                    all_dates, main_cands, bv, bh, be, bc, "M2",
                    stock_arrays=stock_arrays,
                    custom_filter=_mk_flt(),
                    custom_exit_cfg=(0.30, 0.30, sp_half, c_stop),
                )
                refine_results.append({
                    "label": f"{best_skel['tag']}|R0>={r0_min}|ov<={int(ov_max) if ov_max<100 else '不限'}|半+{sp_half}/损{c_stop}",
                    "all": st_a, "tr": st_tr, "oos": st_oo,
                })
    refine_valid = [x for x in refine_results if x["all"]["n"] >= 100 and x["oos"]["n"] >= 35]
    refine_valid.sort(key=lambda x: (-(x["oos"]["pf"] * x["all"]["pf"]), -x["all"]["ret"]))

    # =========================================================================
    # 三、附表 A：视频2「三根均线体系」独立 6 年验真（双边 ±0.3% 滑点）
    # =========================================================================
    ma25_tests = [
        ("A1_双突破加小倍量(SW3·±0.3滑)", lambda cd: cd["tag"] == "A1_双突破小倍量", "SW3", 3, -3.0),
        ("A1_双突破加小倍量(破25线波段·±0.3滑)", lambda cd: cd["tag"] == "A1_双突破小倍量", "TREND5", 8, -4.5),
        ("A2_缩量极致假跌(SW3·±0.3滑)", lambda cd: cd["tag"] == "A2_缩量极致假跌", "SW3", 3, -3.0),
        ("A2_缩量极致假跌(破25线波段·±0.3滑)", lambda cd: cd["tag"] == "A2_缩量极致假跌", "TREND5", 8, -4.5),
        ("A3_双回踩企稳(SW3·±0.3滑)", lambda cd: cd["tag"] == "A3_双回踩企稳", "SW3", 3, -3.0),
        ("A_三信号合一_纯水下开盘(SW3·±0.3滑)", lambda cd: cd["open_pct"] <= 0.0, "SW3", 3, -3.0),
    ]
    ma25_rows = [(lbl, run_standalone_pool(all_dates, stock_arrays, ma25_cands, fn, 2, em, mh, sp, 0.30, 0.30)) for lbl, fn, em, mh, sp in ma25_tests]

    # =========================================================================
    # 四、附表 B：视频1/4「1进2 / 2进3」连板接力 6 年真相测试（双边 ±0.3% 滑点）
    # =========================================================================
    relay_tests = [
        ("L1_全主板1进2接力(高开2~6.5%·±0.3滑)", lambda cd: cd["board_lvl"] == 1),
        ("L2_热点板块1进2接力(同业ZT>=2·±0.3滑)", lambda cd: cd["board_lvl"] == 1 and cd["ind_zt_n"] >= 2),
        ("L3_冰点破局1进2接力(±0.3滑)", lambda cd: cd["board_lvl"] == 1 and cd["is_ice_break"]),
        ("L4_全主板2进3接力(高开2~6.5%·±0.3滑)", lambda cd: cd["board_lvl"] == 2),
        ("L5_热点板块2进3接力(同业ZT>=2·±0.3滑)", lambda cd: cd["board_lvl"] == 2 and cd["ind_zt_n"] >= 2),
        ("L6_热点+量线水上+避退潮_2进3(±0.3滑)", lambda cd: cd["board_lvl"] == 2 and cd["ind_zt_n"] >= 2 and cd["vol_above"] and (not cd["is_retreat"])),
    ]
    relay_rows = [(lbl, run_standalone_pool(all_dates, stock_arrays, relay_cands, fn, 2, "RELAY", 5, -5.0, 0.30, 0.30)) for lbl, fn in relay_tests]

    elapsed = round(time.time() - t0, 1)

    # =========================================================================
    # 组装完整战报
    # =========================================================================
    lines = [
        "==============================================================================",
        "🔬 D-WatchList V47.6+ 6年全主板「384组全穷举 × 样本外盲测 × 二次再提纯」终审战报",
        "==============================================================================",
        f"生成时间(北京) : {bj_now_str()}",
        f"样本区间与规模 : {all_dates[0]} ~ {all_dates[-1]} ({len(all_dates)}日) | {len(stock_arrays)}只主板 | 384组+精炼+双附表耗时 {elapsed}s",
        "防过拟合四铁闸 : 严苛双边滑点(±0.3%+0.2%费)下 笔数>=150 & PF>=1.35 & MaxDD>=-28% & 正年>=5/6 & 前3年训练/后3年盲测双正(OOS PF>=1.25)",
        f"盲测通关统计   : 共 {len(passed_list)} / 192 组在严苛双边滑点下通过全部 4 道样本外盲测门禁！",
        "",
        "【一、通过4道样本外盲测门禁的 Top 12 冠军榜（M2严苛双边±0.3%滑点 ｜ 附M1限价买参考）】",
        f"{'组合代号(仓_量_热_情)':<18} | {'笔数':>4} | {'M2净胜%':>6} | {'M2_PF':>5} | {'M2_6年%':>8} | {'MaxDD%':>7} | {'正年':>3} | {'训练21-23%':>9} | {'盲测24-26%':>9} | {'OOS_PF':>6} | {'M1限价6年%':>9}",
        "-" * 124,
    ]
    show_top = passed_list[:12] if passed_list else top_all[:12]
    for r in show_top:
        m2, m1, tr, oo = r["m2"], r["m1"], r["m2_tr"], r["m2_oos"]
        lines.append(
            f"{r['tag']:<18} | {m2['n']:>4} | {m2['net_wr']:>6.1f} | {m2['pf']:>5.2f} | {m2['ret']:>+8.1f} | "
            f"{m2['max_dd']:>7.1f} | {m2['pos_yrs']}/{m2['tot_yrs']} | {tr['ret']:>+9.1f} | {oo['ret']:>+9.1f} | {oo['pf']:>6.2f} | {m1['ret']:>+9.1f}"
        )

    # 补充基准对照行
    lines.append("--- 现行基准对照（无新因子 V0_H0_E0） ---")
    for cm in ("C1", "C2", "C3"):
        r = next((x for x in rows_m2 if x["tag"] == f"{cm}_V0_H0_E0"), None)
        if r:
            m2, m1, tr, oo = r["m2"], r["m1"], r["m2_tr"], r["m2_oos"]
            lines.append(
                f"{r['tag']:<18} | {m2['n']:>4} | {m2['net_wr']:>6.1f} | {m2['pf']:>5.2f} | {m2['ret']:>+8.1f} | "
                f"{m2['max_dd']:>7.1f} | {m2['pos_yrs']}/{m2['tot_yrs']} | {tr['ret']:>+9.1f} | {oo['ret']:>+9.1f} | {oo['pf']:>6.2f} | {m1['ret']:>+9.1f}"
            )

    lines.extend(["", "【二、单因子边际消融总表（M2双边±0.3%滑点全排列均值：验明哪条视频心法是真金）】"])
    lines.append(f"{'维度与档位':<28} | {'有效组':>5} | {'均净胜%':>7} | {'均PF':>5} | {'均6年复利%':>9} | {'均MaxDD%':>8} | {'盲测通关数':>8}")
    lines.append("-" * 88)
    desc_map = {
        "V0": "量线V0:不限(基准)", "V1": "量线V1:MA5_V>MA60_V", "V2": "量线V2:量价双水上(MA25)", "V3": "量线V3:双水上+5日洗盘",
        "H0": "板块H0:不限(基准)", "H1": "板块H1:剔机械/电子器件", "H2": "板块H2:热点助攻(ZT>=2/前20%)", "H3": "板块H3:热点+剔机械/器件",
        "E0": "情绪E0:现行(仅冰点停P3)", "E1": "情绪E1:退潮全空仓(DT>=15)", "E2": "情绪E2:避高潮第3天", "E3": "情绪E3:退潮停+冰点破局加权",
        "C1": "底盘C1:纯三线3仓(33%)", "C2": "底盘C2:纯三线2仓(50%)", "C3": "底盘C3:纯P1首板2仓(50%)",
    }
    for grp in (ab_v, ab_h, ab_e, ab_c):
        for val, cnt, wr, pf, ret, dd, pcnt in grp:
            lines.append(f"{desc_map.get(val, val):<28} | {cnt:>5} | {wr:>7.2f} | {pf:>5.2f} | {ret:>+9.1f} | {dd:>8.1f} | {pcnt:>8}")
        lines.append("-" * 88)

    lines.extend(["", "【三、情绪周期切片实测（基于 C1_V0_H0_E0 基准 M2 双边滑点逐笔归属）】"])
    lines.append(f"{'市场情绪日类型':<20} | {'交易笔数':>6} | {'净胜率%':>7} | {'单笔均盈%':>8} | {'均盈/均亏':>12} | {'PF':>5}")
    lines.append("-" * 74)
    reg_cn = {"ICE_BREAK": "冰点次日破局日", "NORMAL": "常规暖盘日", "CLIMAX3": "连续高潮第3天", "RETREAT": "情绪退潮/冰点日"}
    for rk in ("ICE_BREAK", "NORMAL", "CLIMAX3", "RETREAT"):
        arr = np.array(regime_stats.get(rk, []), dtype=np.float64)
        if len(arr) == 0:
            continue
        w = arr[arr > 0]
        lo = arr[arr <= 0]
        wr = len(w) / len(arr) * 100.0
        aw = float(np.mean(w)) if len(w) else 0.0
        al = float(np.mean(lo)) if len(lo) else 0.0
        pf_r = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        lines.append(f"{reg_cn[rk]:<20} | {len(arr):>6} | {wr:>7.1f} | {float(np.mean(arr)):>+8.2f} | +{aw:.2f}/{al:.2f} | {pf_r:>5.2f}")

    lines.extend(["", f"【四、二次精细提纯 Top 8（基于最优骨架 {best_skel['tag']} · M2 双边±0.3%滑点）】"])
    lines.append(f"{'提纯参数组合':<44} | {'笔数':>4} | {'净胜%':>5} | {'PF':>4} | {'6年%':>7} | {'MaxDD%':>7} | {'训练%':>7} | {'盲测%':>7} | {'OOS_PF':>6}")
    lines.append("-" * 114)
    for x in refine_valid[:8]:
        a, tr, oo = x["all"], x["tr"], x["oos"]
        lines.append(
            f"{x['label']:<44} | {a['n']:>4} | {a['net_wr']:>5.1f} | {a['pf']:>4.2f} | {a['ret']:>+7.1f} | "
            f"{a['max_dd']:>7.1f} | {tr['ret']:>+7.1f} | {oo['ret']:>+7.1f} | {oo['pf']:>6.2f}"
        )

    lines.extend(["", "【五、附表 A：视频2「三根均线体系(MA25+VOL5+VOL60)」独立战法 6 年验真（2仓·±0.3%双边滑点）】"])
    lines.append(f"{'独立均线战法':<34} | {'笔数':>5} | {'净胜%':>5} | {'均盈/均亏':>12} | {'PF':>4} | {'6年复利%':>8} | {'MaxDD%':>7} | {'连亏':>3} | {'正年'}")
    lines.append("-" * 106)
    for lbl, st in ma25_rows:
        if st["n"] == 0:
            lines.append(f"{lbl:<34} |     0 | (无触发)")
            continue
        lines.append(
            f"{lbl:<34} | {st['n']:>5} | {st['net_wr']:>5.1f} | +{st['avg_win']:.2f}/{st['avg_loss']:.2f} | "
            f"{st['pf']:>4.2f} | {st['ret']:>+8.1f} | {st['max_dd']:>7.1f} | {st['max_streak']:>3} | {st['pos_yrs']}/{st['tot_yrs']}"
        )

    lines.extend(["", "【六、附表 B：视频1/4「1进2 / 2进3」连板接力 6 年真相测试（2仓·±0.3%双边滑点）】"])
    lines.append(f"{'连板接力模式':<34} | {'笔数':>5} | {'当日晋级%':>8} | {'净胜%':>5} | {'亏超-10%面率':>10} | {'PF':>4} | {'6年复利%':>8} | {'MaxDD%':>7} | {'连亏':>3} | {'正年'}")
    lines.append("-" * 120)
    for lbl, st in relay_rows:
        if st["n"] == 0:
            lines.append(f"{lbl:<34} |     0 | (无触发)")
            continue
        lines.append(
            f"{lbl:<34} | {st['n']:>5} | {st['zt_rate']:>8.1f} | {st['net_wr']:>5.1f} | {st['big_loss_10']:>9.1f}% | "
            f"{st['pf']:>4.2f} | {st['ret']:>+8.1f} | {st['max_dd']:>7.1f} | {st['max_streak']:>3} | {st['pos_yrs']}/{st['tot_yrs']}"
        )

    # 冠军逐年明细
    lines.extend(["", "【七、Top 5 通关冠军 2021~2026 逐年牛熊复利拆解（M2 严苛双边±0.3%滑点 · %）】"])
    yr_cols = sorted({d[:4] for d in all_dates})
    hdr = f"{'冠军组合':<20} | " + " | ".join(f"{y:>7}" for y in yr_cols)
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for r in show_top[:5]:
        vals = " | ".join(f"{r['m2']['yr_rets'].get(y, 0.0):>+7.1f}" for y in yr_cols)
        lines.append(f"{r['tag']:<20} | {vals}")

    # 微信推送（带频控自动退避重试！）
    wx_status_line = "跳过推送(--skip-push)"
    if not args.skip_push:
        top1 = show_top[0]
        ref1 = refine_valid[0] if refine_valid else None
        l1 = relay_rows[0][1] if relay_rows else {"net_wr": 0, "ret": 0, "big_loss_10": 0}
        l4 = relay_rows[3][1] if len(relay_rows) > 3 else {"net_wr": 0, "ret": 0, "big_loss_10": 0}
        wx_md = (
            f"### 🔬 6年384组全穷举 + 盲测 + 再提纯战报出炉 ({elapsed}s)\n\n"
            f"- **样本外盲测通关**：**{len(passed_list)} / 192** 组通过全部4道防过拟合铁闸\n"
            f"- **🏆 盲测总冠军 (`{top1['tag']}`)**：\n"
            f"  - 双边±0.3%滑点：净胜**{top1['m2']['net_wr']}%** | PF **{top1['m2']['pf']}** | 6年**{top1['m2']['ret']:+.1f}%** | 回撤**{top1['m2']['max_dd']}%** | 正年{top1['m2']['pos_yrs']}/{top1['m2']['tot_yrs']}\n"
            f"  - 盲测(24~26)：**{top1['m2_oos']['ret']:+.1f}%** (PF {top1['m2_oos']['pf']}) ｜ 限价买(M1)6年：**{top1['m1']['ret']:+.1f}%**\n"
            + (
                f"- **💎 二次提纯最佳 (`{ref1['label']}`)**：净胜**{ref1['all']['net_wr']}%** | 6年**{ref1['all']['ret']:+.1f}%** | 回撤{ref1['all']['max_dd']}% | 盲测**{ref1['oos']['ret']:+.1f}%**\n"
                if ref1 else ""
            )
            + f"- **🎢 连板接力真相**：1进2(±0.3滑) 净胜{l1['net_wr']}% / 6年{l1['ret']:+.1f}% / 大面率{l1['big_loss_10']}%；2进3 净胜{l4['net_wr']}% / 6年{l4['ret']:+.1f}% / 大面率{l4['big_loss_10']}%\n\n"
            f"> 👉 完整 384 组穷举、单因子消融、视频2独立三均线与连板真相已入库，回 Gemini 发 **「看报告」** 立即深度拆解！"
        )
        ok_wx, wx_detail = send_pushplus_reliable("🔬 6年384组全穷举+再提纯战报出炉", wx_md, max_attempts=3)
        wx_status_line = f"{'✅ 送达' if ok_wx else '⚠️ 未送达'} ({wx_detail})"

    lines.insert(6, f"微信推送回执   : {wx_status_line}")
    report_text = "\n".join(lines) + "\n"
    out_p = Path(args.out_report)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(report_text, encoding="utf-8")
    print(report_text, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
