#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
D-WatchList V49.5 独立猎手 6 年深度全穷举 V2 × 真实龙虎榜(不限前五) × 4套退出尺PK 实验室
(lab_hunter_6y_v2_lhb.py · 100% 物理隔离实盘配置与个人账本 · 零未来函数 · IS/OOS 双段盲测)

本实验专攻解决 V49.4 留下的 4 大核心课题 + 用户「龙虎榜不限前五」实战思路：
1. 【轨道一 · 真实龙虎榜(东财 datacenter 历史明细 + 机构席位) 深度穷举（不限前五）】
   - 并发抓取真实历史龙虎榜每日全量明细(净买额/净买占比/上榜原因) + 机构席位净买卖；
   - 穷举：净买>0 / 净买>=3000万 / 净买比>=5% / 净买比>=10% / 机构净买>0 / 机构净买>=2000万 / 反面(净卖/机构净卖)；
   - 覆盖次日 09:25 竞价秒单 (深水/浅绿/温和+1~3%/强势+3~5.5%/爆空) + 盘中低吸(MA5/-2%) + 盘中急拉(+3%/+6%)；
   - 同步验证【龙虎榜板块扩散】：昨日某行业有>=2只龙虎榜净买股时，今日同行业补涨股的真实胜率与 PF！
2. 【轨道二 · 6年全主板(2021~2026·436万股日) 独立猎手 V2 深度降大面率穷举】
   - 大盘情绪分层：全天候 vs M1+总闸(剔连续3日高潮) vs 温热市(昨涨停>=45且跌停<15) vs 强情绪(昨涨停>=60) vs 冰点分歧；
   - 筹码×换手×成交额正交消融：ov05(<=10/15/20) × SCR(<=14/>=14) × winner(<=70) × turn(2~8%/<=12%) × amt20(5000万/1亿/2亿/5亿)；
   - 行业去偏（不局限前五）：无行业过滤 vs 温和启动(25~50%) vs 强主线(前25%) vs 异动聚集行业(同业>=2只涨停/大涨)；
   - 6年官方规则仿真龙虎榜（偏离>=7%/换手>=20%/振幅>=15%/3日偏离>=20%）全 6 年 IS/OOS 双段验证。
3. 【轨道三 · 4 套退出纪律正交 PK】
   - SW3 (现行3日: +3.5%半/+7%清/-3%收/-6.5%核)
   - SW2 (2日快周转: +3.5%半/+7%清/满2日清)
   - FAST_T1 (次日快刀: 竞价>=+2%或盘中冲+4%全清，次日收盘必清)
   - WIDE_DRAGON (宽止盈骑龙: +5%卖半抬+0.5%保本/+10%全清/最多3日涨停顺延)
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

MAINBOARD_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


def sf(v: Any, default: float = 0.0) -> float:
    try:
        if v in (None, "", "-", "--"):
            return default
        x = float(v)
        return default if (x != x or np.isinf(x)) else x
    except Exception:
        return default


def send_pushplus_reliable(title: str, content: str, max_attempts: int = 3) -> Tuple[bool, str]:
    raw = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw:
        return False, "未配置 PUSHPLUS_TOKEN"
    tokens = [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]
    ok_cnt = 0
    last_msg = ""
    for tok in tokens:
        for att in range(max_attempts):
            payload = json.dumps(
                {"token": tok, "title": title[:95], "content": content, "template": "markdown"},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://www.pushplus.plus/send",
                data=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=16) as resp:
                    res = json.loads(resp.read().decode("utf-8", errors="replace"))
                    last_msg = f"code={res.get('code')} msg={res.get('msg', '')}"
                    if res.get("code") == 200:
                        ok_cnt += 1
                        break
            except Exception as exc:
                last_msg = str(exc)
            if att < max_attempts - 1:
                time.sleep(35)
    return ok_cnt > 0, f"{ok_cnt}/{len(tokens)} ({last_msg})"


# ==============================================================================
# 1. 真实龙虎榜历史数据并发抓取（东财 datacenter · 45秒硬限时 + 熔断降级）
# ==============================================================================
def _fetch_em_datacenter_page(report_name: str, columns: str, page_num: int, page_size: int = 500, timeout: float = 6.0) -> Tuple[int, List[Dict[str, Any]], int]:
    params = urllib.parse.urlencode({
        "reportName": report_name,
        "columns": columns,
        "pageNumber": page_num,
        "pageSize": page_size,
        "sortColumns": "TRADE_DATE,SECURITY_CODE",
        "sortTypes": "-1,1",
        "source": "WEB",
        "client": "WEB",
    })
    url = f"https://datacenter-web.eastmoney.com/api/data/v1/get?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
            "Referer": "https://data.eastmoney.com/stock/tradedetail.html",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        obj = json.loads(resp.read().decode("utf-8", errors="replace"))
    res = obj.get("result") or {}
    data = res.get("data") or []
    pages = int(res.get("pages") or 0)
    return page_num, data if isinstance(data, list) else [], pages


def fetch_real_lhb_history(max_pages_main: int = 80, max_pages_org: int = 45, time_budget_sec: float = 50.0) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """
    拉取东财真实历史龙虎榜（不限前五，全量主板非ST）+ 机构席位净买卖明细。
    返回: (lhb_df, org_df, meta_info)
    """
    t0 = time.time()
    meta = {"main_ok": False, "org_ok": False, "main_rows": 0, "org_rows": 0, "date_min": "", "date_max": "", "err": ""}

    lhb_cols = "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,EXPLANATION,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT,DEAL_NET_RATIO,ACCUM_AMOUNT,TURNOVERRATE"
    org_cols = "SECURITY_CODE,TRADE_DATE,BUY_AMT,SELL_AMT,NET_BUY_AMT"

    main_records: List[Dict[str, Any]] = []
    org_records: List[Dict[str, Any]] = []

    try:
        _, p1_data, tot_pages = _fetch_em_datacenter_page("RPT_DAILYBILLBOARD_DETAILSNEW", lhb_cols, 1)
        if p1_data:
            main_records.extend(p1_data)
            target_pages = min(max_pages_main, max(1, tot_pages))
            if target_pages > 1 and (time.time() - t0) < time_budget_sec * 0.65:
                with ThreadPoolExecutor(max_workers=8) as ex:
                    futs = {ex.submit(_fetch_em_datacenter_page, "RPT_DAILYBILLBOARD_DETAILSNEW", lhb_cols, pn): pn for pn in range(2, target_pages + 1)}
                    for fut in as_completed(futs):
                        if (time.time() - t0) > time_budget_sec * 0.72:
                            break
                        try:
                            _, rows, _ = fut.result()
                            if rows:
                                main_records.extend(rows)
                        except Exception:
                            continue
            meta["main_ok"] = True
    except Exception as exc:
        meta["err"] = f"main_lhb:{str(exc)[:60]}"

    # 抓机构席位明细
    if (time.time() - t0) < time_budget_sec * 0.92:
        try:
            _, op1, o_pages = _fetch_em_datacenter_page("RPT_ORGANIZATION_TRADE_DETAILS", org_cols, 1)
            if op1:
                org_records.extend(op1)
                t_org_pages = min(max_pages_org, max(1, o_pages))
                if t_org_pages > 1:
                    with ThreadPoolExecutor(max_workers=8) as ex:
                        futs = {ex.submit(_fetch_em_datacenter_page, "RPT_ORGANIZATION_TRADE_DETAILS", org_cols, pn): pn for pn in range(2, t_org_pages + 1)}
                        for fut in as_completed(futs):
                            if (time.time() - t0) > time_budget_sec:
                                break
                            try:
                                _, rows, _ = fut.result()
                                if rows:
                                    org_records.extend(rows)
                            except Exception:
                                continue
                meta["org_ok"] = True
        except Exception as exc:
            meta["err"] += f" org_lhb:{str(exc)[:60]}"

    # 清洗主龙虎榜表 (按 code + date 聚合去重：同股同日可能因多条原因上榜)
    if main_records:
        raw_lhb = []
        for r in main_records:
            c = str(r.get("SECURITY_CODE") or "").strip()
            nm = str(r.get("SECURITY_NAME_ABBR") or "").strip()
            d = str(r.get("TRADE_DATE") or "")[:10]
            if len(c) != 6 or (not c.startswith(MAINBOARD_PREFIXES)) or ("ST" in nm.upper()) or len(d) != 10:
                continue
            raw_lhb.append({
                "code": c,
                "lhb_date": d,
                "lhb_net_wan": sf(r.get("BILLBOARD_NET_AMT"), 0.0) / 10000.0,
                "lhb_buy_wan": sf(r.get("BILLBOARD_BUY_AMT"), 0.0) / 10000.0,
                "lhb_sell_wan": sf(r.get("BILLBOARD_SELL_AMT"), 0.0) / 10000.0,
                "lhb_net_ratio": sf(r.get("DEAL_NET_RATIO"), 0.0),
                "lhb_reason": str(r.get("EXPLANATION") or "")[:36],
            })
        lhb_df = pd.DataFrame(raw_lhb)
        if not lhb_df.empty:
            lhb_df = lhb_df.sort_values(["lhb_date", "code", "lhb_buy_wan"], ascending=[True, True, False])
            lhb_df = lhb_df.drop_duplicates(["code", "lhb_date"], keep="first").reset_index(drop=True)
            meta["main_rows"] = int(len(lhb_df))
            meta["date_min"] = str(lhb_df["lhb_date"].min())
            meta["date_max"] = str(lhb_df["lhb_date"].max())
        else:
            lhb_df = pd.DataFrame(columns=["code", "lhb_date", "lhb_net_wan", "lhb_buy_wan", "lhb_sell_wan", "lhb_net_ratio", "lhb_reason"])
    else:
        lhb_df = pd.DataFrame(columns=["code", "lhb_date", "lhb_net_wan", "lhb_buy_wan", "lhb_sell_wan", "lhb_net_ratio", "lhb_reason"])

    # 清洗机构席位表 (按 code + date 汇总机构净买额)
    if org_records:
        raw_org = []
        for r in org_records:
            c = str(r.get("SECURITY_CODE") or "").strip()
            d = str(r.get("TRADE_DATE") or "")[:10]
            if len(c) != 6 or (not c.startswith(MAINBOARD_PREFIXES)) or len(d) != 10:
                continue
            raw_org.append({
                "code": c,
                "lhb_date": d,
                "org_net_wan": sf(r.get("NET_BUY_AMT"), 0.0) / 10000.0,
                "org_buy_wan": sf(r.get("BUY_AMT"), 0.0) / 10000.0,
                "org_sell_wan": sf(r.get("SELL_AMT"), 0.0) / 10000.0,
            })
        org_df = pd.DataFrame(raw_org)
        if not org_df.empty:
            org_df = org_df.groupby(["code", "lhb_date"], as_index=False).agg(
                org_net_wan=("org_net_wan", "sum"),
                org_buy_wan=("org_buy_wan", "sum"),
                org_sell_wan=("org_sell_wan", "sum"),
            )
            meta["org_rows"] = int(len(org_df))
        else:
            org_df = pd.DataFrame(columns=["code", "lhb_date", "org_net_wan", "org_buy_wan", "org_sell_wan"])
    else:
        org_df = pd.DataFrame(columns=["code", "lhb_date", "org_net_wan", "org_buy_wan", "org_sell_wan"])

    meta["elapsed_s"] = round(time.time() - t0, 1)
    print(
        f"🐉 真实龙虎榜历史抓取完成: 主榜={meta['main_rows']:,}条 ({meta['date_min']}~{meta['date_max']}) | "
        f"机构明细={meta['org_rows']:,}条 | 耗时 {meta['elapsed_s']}s | err={meta['err'] or '无'}",
        flush=True,
    )
    return lhb_df, org_df, meta


# ==============================================================================
# 2. 加载 6 年全主板量化数据库 & 融合大盘情绪 + 真实龙虎榜(T-1 因果对齐!) + 6年仿真龙虎榜
# ==============================================================================
def load_6y_v2_dataset(vault_dir: Path, lhb_df: pd.DataFrame, org_df: pd.DataFrame) -> pd.DataFrame:
    t0 = time.time()
    k_files = sorted(vault_dir.glob("kline_*.parquet"))
    ind_files = sorted(vault_dir.glob("indicators_*.parquet"))
    if not k_files or not ind_files:
        raise FileNotFoundError(f"在 {vault_dir} 未找到 kline_*.parquet 或 indicators_*.parquet")

    k_cols = ["code", "date", "open_qfq", "high_qfq", "low_qfq", "close_qfq", "vol", "amount", "turn_hist", "is_zt", "is_dt", "is_st_day"]
    k_parts = []
    for f in k_files:
        yr_m = "".join(ch for ch in f.stem if ch.isdigit())[:4]
        if yr_m and int(yr_m) < 2020:
            continue
        k_parts.append(pd.read_parquet(f, columns=k_cols))
    kdf = pd.concat(k_parts, ignore_index=True)
    kdf["code"] = kdf["code"].astype(str).str.strip()
    kdf["date"] = kdf["date"].astype(str).str.slice(0, 10)
    kdf = kdf[kdf["code"].str.startswith(MAINBOARD_PREFIXES) & (kdf["code"].str.len() == 6)]
    kdf = kdf.sort_values(["code", "date"]).drop_duplicates(["code", "date"], keep="last")

    i_cols = ["code", "date", "ma5", "ma10", "ma20", "gain60", "vr5", "udv10", "rs_peer", "winner", "scr", "ov05", "eff_res_dist"]
    idf = pd.concat([pd.read_parquet(f, columns=i_cols) for f in ind_files], ignore_index=True)
    idf["code"] = idf["code"].astype(str).str.strip()
    idf["date"] = idf["date"].astype(str).str.slice(0, 10)
    idf = idf.drop_duplicates(["code", "date"], keep="last")

    df = kdf.merge(idf, on=["code", "date"], how="inner")

    fund_p = vault_dir / "stock_fundamentals.parquet"
    if fund_p.exists():
        fdf = pd.read_parquet(fund_p, columns=["code", "industry"])
        fdf["code"] = fdf["code"].astype(str).str.strip()
        fdf["industry"] = fdf["industry"].fillna("未知行业").astype(str).str.strip()
        fdf = fdf.drop_duplicates("code", keep="last")
        df = df.merge(fdf, on="code", how="left")
        df["industry"] = df["industry"].fillna("未知行业")
    else:
        df["industry"] = "未知行业"

    df = df[~df["is_st_day"].fillna(False)].copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)

    # 先计算每日全市场情绪指标（严格按交易日截面统计，随后 shift(1) 供 T0 开盘前因果使用！）
    g0 = df.groupby("code", sort=False)
    df["_pc_tmp"] = g0["close_qfq"].shift(1)
    df["_chg_tmp"] = np.where(df["_pc_tmp"] > 0, (df["close_qfq"] / df["_pc_tmp"] - 1.0) * 100.0, 0.0)
    df["_amp_tmp"] = np.where(df["_pc_tmp"] > 0, (df["high_qfq"] - df["low_qfq"]) / df["_pc_tmp"] * 100.0, 0.0)
    df["_pc3_tmp"] = g0["close_qfq"].shift(3)
    df["_chg3_tmp"] = np.where(df["_pc3_tmp"] > 0, (df["close_qfq"] / df["_pc3_tmp"] - 1.0) * 100.0, 0.0)

    mkt_day = df.groupby("date", as_index=False).agg(
        mkt_avg_chg=("_chg_tmp", "mean"),
        mkt_up_ratio=("_chg_tmp", lambda s: float((s > 0).mean() * 100.0)),
        mkt_zt_cnt=("is_zt", lambda s: int(s.fillna(False).sum())),
        mkt_dt_cnt=("is_dt", lambda s: int(s.fillna(False).sum())),
        mkt_amt_yi=("amount", lambda s: float(s.fillna(0.0).sum() / 1e8)),
    ).sort_values("date").reset_index(drop=True)
    # 连续3日高潮标记 (M1+情绪总闸)
    hot_d = (mkt_day["mkt_up_ratio"] >= 58.0) | (mkt_day["mkt_zt_cnt"] >= 60)
    mkt_day["is_climax3_day"] = hot_d & hot_d.shift(1).fillna(False) & hot_d.shift(2).fillna(False)
    # 全部向后 shift(1)，形成 T0 早上 09:25 已知的“昨日大盘情绪”！
    for col in ("mkt_avg_chg", "mkt_up_ratio", "mkt_zt_cnt", "mkt_dt_cnt", "mkt_amt_yi", "is_climax3_day"):
        mkt_day["prev_" + col] = mkt_day[col].shift(1)
    df = df.merge(
        mkt_day[["date", "mkt_avg_chg", "prev_mkt_up_ratio", "prev_mkt_zt_cnt", "prev_mkt_dt_cnt", "prev_mkt_amt_yi", "prev_is_climax3_day"]],
        on="date", how="left",
    )

    # 6 年官方交易所规则仿真龙虎榜（不限前五）：单日偏离大盘>=7% 或 换手>=20% 或 振幅>=15% 或 3日偏离>=20%
    df["_sim_lhb_day"] = (
        (np.abs(df["_chg_tmp"] - df["mkt_avg_chg"].fillna(0.0)) >= 7.0)
        | (df["turn_hist"].fillna(0.0) >= 20.0)
        | (df["_amp_tmp"] >= 15.0)
        | (df["_chg3_tmp"] >= 20.0)
    )
    # 同行业当日异动/上榜家数（用于测试板块扩散效应）
    df["_ind_sim_lhb_cnt"] = df.groupby(["date", "industry"], sort=False)["_sim_lhb_day"].transform("sum")

    # 合并东财真实历史龙虎榜 (先把 lhb_date 挂在当日，再统一 shift(1) 保证 T0 09:25 只看到 T-1 盘后公告的龙虎榜！)
    if not lhb_df.empty:
        lhb_m = lhb_df.rename(columns={"lhb_date": "date"})[["code", "date", "lhb_net_wan", "lhb_buy_wan", "lhb_net_ratio"]].copy()
        lhb_m["is_real_lhb"] = True
        df = df.merge(lhb_m, on=["code", "date"], how="left")
        df["is_real_lhb"] = df["is_real_lhb"].fillna(False)
        df["lhb_net_wan"] = df["lhb_net_wan"].fillna(0.0)
        df["lhb_net_ratio"] = df["lhb_net_ratio"].fillna(0.0)
    else:
        df["is_real_lhb"] = False
        df["lhb_net_wan"] = 0.0
        df["lhb_net_ratio"] = 0.0

    if not org_df.empty:
        org_m = org_df.rename(columns={"lhb_date": "date"})[["code", "date", "org_net_wan"]].copy()
        df = df.merge(org_m, on=["code", "date"], how="left")
        df["org_net_wan"] = df["org_net_wan"].fillna(0.0)
        df["has_org_seat"] = df["org_net_wan"] != 0.0
    else:
        df["org_net_wan"] = 0.0
        df["has_org_seat"] = False

    # 同行业当日真实龙虎榜净买股家数 & 净买总额（用于验证龙虎榜板块扩散！）
    df["_lhb_pos_flag"] = df["is_real_lhb"] & (df["lhb_net_wan"] > 0.0)
    df["_ind_real_lhb_pos_cnt"] = df.groupby(["date", "industry"], sort=False)["_lhb_pos_flag"].transform("sum")
    df["_ind_real_lhb_net_sum"] = df.groupby(["date", "industry"], sort=False)["lhb_net_wan"].transform("sum")

    # 严格 shift(1) 生成所有 T-1 已知因果特征！
    df = df.sort_values(["code", "date"]).reset_index(drop=True)
    g = df.groupby("code", sort=False)

    df["prev_c"] = g["close_qfq"].shift(1)
    df["prev_o"] = g["open_qfq"].shift(1)
    df["prev_h"] = g["high_qfq"].shift(1)
    df["prev_l"] = g["low_qfq"].shift(1)
    df["prev_zt"] = g["is_zt"].shift(1).fillna(False)
    df["prev2_zt"] = g["is_zt"].shift(2).fillna(False)
    df["prev3_zt"] = g["is_zt"].shift(3).fillna(False)
    df["prev2_c"] = g["close_qfq"].shift(2)
    df["prev_ma5"] = g["ma5"].shift(1)
    df["prev_ma10"] = g["ma10"].shift(1)
    df["prev_g60"] = g["gain60"].shift(1).fillna(0.0)
    df["prev_ov05"] = g["ov05"].shift(1).fillna(15.0)
    df["prev_scr"] = g["scr"].shift(1).fillna(18.0)
    df["prev_winner"] = g["winner"].shift(1).fillna(50.0)
    df["prev_vr5"] = g["vr5"].shift(1).fillna(1.0)
    df["prev_udv10"] = g["udv10"].shift(1).fillna(1.0)
    df["prev_turn"] = g["turn_hist"].shift(1).fillna(3.0)
    df["prev_res_dist"] = g["eff_res_dist"].shift(1).fillna(5.0)
    df["prev_chg"] = g["_chg_tmp"].shift(1).fillna(0.0)
    df["prev_hi_chg"] = np.where(df["prev2_c"] > 0, (df["prev_h"] / df["prev2_c"] - 1.0) * 100.0, 0.0)
    df["prev_body"] = np.where(df["prev_o"] > 0, (df["prev_c"] / df["prev_o"] - 1.0) * 100.0, 0.0)
    df["prev_cpos"] = np.where((df["prev_h"] - df["prev_l"]) > 1e-6, (df["prev_c"] - df["prev_l"]) / (df["prev_h"] - df["prev_l"]), 0.5)
    df["prev_ma5_bias"] = np.where(df["prev_ma5"] > 0, (df["prev_c"] / df["prev_ma5"] - 1.0) * 100.0, 0.0)
    df["prev_ma10_bias"] = np.where(df["prev_ma10"] > 0, (df["prev_c"] / df["prev_ma10"] - 1.0) * 100.0, 0.0)

    # 昨日龙虎榜（真实 + 6年仿真）与板块扩散（严格 shift(1)）
    df["prev_real_lhb"] = g["is_real_lhb"].shift(1).fillna(False)
    df["prev_lhb_net_wan"] = g["lhb_net_wan"].shift(1).fillna(0.0)
    df["prev_lhb_net_ratio"] = g["lhb_net_ratio"].shift(1).fillna(0.0)
    df["prev_org_net_wan"] = g["org_net_wan"].shift(1).fillna(0.0)
    df["prev_has_org"] = g["has_org_seat"].shift(1).fillna(False)
    df["prev_ind_real_lhb_pos_cnt"] = g["_ind_real_lhb_pos_cnt"].shift(1).fillna(0)
    df["prev_ind_real_lhb_net_sum"] = g["_ind_real_lhb_net_sum"].shift(1).fillna(0.0)
    df["prev_sim_lhb"] = g["_sim_lhb_day"].shift(1).fillna(False)
    df["prev_ind_sim_lhb_cnt"] = g["_ind_sim_lhb_cnt"].shift(1).fillna(0)

    # 昨日形态基因
    df["prev_is_flat_zt"] = df["prev_zt"] & ((df["prev_h"] - df["prev_l"]) <= np.maximum(0.01, df["prev_c"] * 0.0015))
    df["prev_pure_1b"] = df["prev_zt"] & (~df["prev2_zt"]) & (~df["prev3_zt"]) & (~df["prev_is_flat_zt"])
    df["prev_2b_plus"] = df["prev_zt"] & df["prev2_zt"]
    df["prev_zha_ban"] = (df["prev_hi_chg"] >= 9.5) & (~df["prev_zt"])
    df["prev_big_yang"] = (~df["prev_zt"]) & (df["prev_chg"] >= 4.0) & (df["prev_body"] >= 2.5) & (df["prev_vr5"] >= 1.2)
    df["prev_big_yin"] = (df["prev_chg"] <= -4.0) & (df["prev_body"] <= -2.5)

    # 昨日行业强弱分位 (0~100, 严格 T-1 已知)
    sec_prev = df.groupby(["date", "industry"], sort=False)["prev_chg"].transform("mean")
    df["prev_sec_chg"] = sec_prev
    sec_day = df.groupby(["date", "industry"], as_index=False)["prev_sec_chg"].first()
    sec_day["prev_sec_rk"] = sec_day.groupby("date")["prev_sec_chg"].rank(pct=True) * 100.0
    df = df.merge(sec_day[["date", "industry", "prev_sec_rk"]], on=["date", "industry"], how="left")

    df["amt20"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=10).mean().shift(1)) / 10000.0
    df["res_px_t1"] = np.where(df["prev_c"] > 0, df["prev_c"] * (1.0 + np.maximum(0.038, df["prev_res_dist"] / 100.0)), 0.0)

    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    c = df["close_qfq"].to_numpy(dtype=np.float64)
    pc = df["prev_c"].to_numpy(dtype=np.float64)
    df["open_pct"] = np.where(pc > 0, (o / pc - 1.0) * 100.0, 0.0)
    df["is_t0_unbuyable_zt"] = df["is_zt"].fillna(False) & ((h - l) <= np.maximum(0.01, c * 0.0015)) & (df["open_pct"] >= 9.5)

    g2 = df.groupby("code", sort=False)
    for k in (1, 2, 3):
        df[f"n{k}_o"] = g2["open_qfq"].shift(-k)
        df[f"n{k}_h"] = g2["high_qfq"].shift(-k)
        df[f"n{k}_l"] = g2["low_qfq"].shift(-k)
        df[f"n{k}_c"] = g2["close_qfq"].shift(-k)
        df[f"n{k}_zt"] = g2["is_zt"].shift(-k).fillna(False)

    df = df[(df["date"] >= "2021-01-01") & (df["prev_c"] > 0) & (df["open_qfq"] > 0) & (df["n1_c"] > 0) & (~df["is_t0_unbuyable_zt"])].copy()
    df["year"] = df["date"].str.slice(0, 4).astype(int)
    df["is_oos"] = df["year"] >= 2024
    print(f"✅ 6年V2+龙虎榜融合底座就绪: {len(df):,} 股日 | 含真实昨龙虎榜={int(df['prev_real_lhb'].sum()):,}条 | 6年仿真龙虎榜={int(df['prev_sim_lhb'].sum()):,}条 | 耗时 {time.time() - t0:.1f}s", flush=True)
    return df


# ==============================================================================
# 3. 支持 4 套专属退出纪律的精确入场价向量化结算器 (SW3 / SW2 / FAST_T1 / WIDE_DRAGON)
# ==============================================================================
EXIT_MODES = {
    "SW3": {"half": 1.035, "full": 1.070, "be": 1.003, "nuke": 0.935, "stop": 0.970, "max_d": 3, "fast_t1": False},
    "SW2": {"half": 1.035, "full": 1.070, "be": 1.003, "nuke": 0.935, "stop": 0.970, "max_d": 2, "fast_t1": False},
    "FAST_T1": {"half": 1.040, "full": 1.040, "be": 1.000, "nuke": 0.935, "stop": 0.970, "max_d": 1, "fast_t1": True},
    "WIDE_DRAGON": {"half": 1.050, "full": 1.100, "be": 1.005, "nuke": 0.935, "stop": 0.965, "max_d": 3, "fast_t1": False},
}


def eval_entry_with_exit(
    df: pd.DataFrame,
    mask: np.ndarray,
    entry_px_arr: np.ndarray,
    exit_mode: str = "SW3",
    buy_slip: float = 0.20,
    sell_slip: float = 0.20,
    fee: float = 0.20,
) -> Dict[str, Any]:
    idx = np.flatnonzero(np.asarray(mask, dtype=bool))
    n = len(idx)
    if n == 0:
        return {"n": 0, "t0_zt": 0.0, "t0_avg": 0.0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    raw_e = entry_px_arr[idx]
    ve = np.isfinite(raw_e) & (raw_e > 0.0)
    if not np.all(ve):
        idx = idx[ve]
        raw_e = raw_e[ve]
        n = len(idx)
        if n == 0:
            return {"n": 0, "t0_zt": 0.0, "t0_avg": 0.0, "wr": 0.0, "avg": 0.0, "pf": 0.0, "is_n": 0, "is_wr": 0.0, "is_pf": 0.0, "oos_n": 0, "oos_wr": 0.0, "oos_avg": 0.0, "oos_pf": 0.0, "bl5": 0.0}

    cfg = EXIT_MODES[exit_mode]
    entry = raw_e * (1.0 + buy_slip / 100.0)
    slip_s = 1.0 - sell_slip / 100.0
    c0 = df["close_qfq"].to_numpy(dtype=np.float64)[idx]
    zt0 = df["is_zt"].fillna(False).to_numpy(dtype=bool)[idx]
    oos_f = df["is_oos"].to_numpy(dtype=bool)[idx]

    t0_zt = round(float(np.mean(zt0)) * 100.0, 1)
    t0_avg = round(float(np.mean((c0 / entry - 1.0) * 100.0)), 2)

    split_px = entry * cfg["half"]
    full_px = entry * cfg["full"]
    be_px = entry * cfg["be"]
    nuke_px = entry * cfg["nuke"]
    stop_px = entry * cfg["stop"]
    low_open_px = entry * 0.970
    max_d = int(cfg["max_d"])

    rem = np.ones(n, dtype=np.float64)
    realized = np.zeros(n, dtype=np.float64)
    half_sold = np.zeros(n, dtype=bool)

    if cfg["fast_t1"]:
        oi = df["n1_o"].to_numpy(dtype=np.float64)[idx]
        hi = df["n1_h"].to_numpy(dtype=np.float64)[idx]
        li = df["n1_l"].to_numpy(dtype=np.float64)[idx]
        ci = df["n1_c"].to_numpy(dtype=np.float64)[idx]
        is_zt = df["n1_zt"].to_numpy(dtype=bool)[idx]
        # 次日竞价 >= +2.0% 直接兑现，否则盘中冲 +4.0% 全清，破 -6.5% 核砍，否则次日收盘清（涨停顺延1天到n2_o）
        c_auc = oi >= entry * 1.020
        realized = np.where(c_auc, oi * slip_s / entry - 1.0, realized)
        rem = np.where(c_auc, 0.0, rem)
        c_nk = (rem > 0) & (li <= nuke_px)
        realized = np.where(c_nk, np.minimum(oi, nuke_px) * slip_s / entry - 1.0, realized)
        rem = np.where(c_nk, 0.0, rem)
        c_tp = (rem > 0) & (hi >= full_px) & (~is_zt)
        realized = np.where(c_tp, np.maximum(oi, full_px) * slip_s / entry - 1.0, realized)
        rem = np.where(c_tp, 0.0, rem)
        c_zt_hold = (rem > 0) & is_zt
        n2o = df["n2_o"].to_numpy(dtype=np.float64)[idx]
        n2o_safe = np.where(np.isfinite(n2o) & (n2o > 0), n2o, ci)
        realized = np.where(c_zt_hold, n2o_safe * slip_s / entry - 1.0, realized)
        rem = np.where(c_zt_hold, 0.0, rem)
        c_end = rem > 0
        realized = np.where(c_end, ci * slip_s / entry - 1.0, realized)
        rem = np.where(c_end, 0.0, rem)
    else:
        for step in range(1, max_d + 1):
            oi = df[f"n{step}_o"].to_numpy(dtype=np.float64)[idx]
            hi = df[f"n{step}_h"].to_numpy(dtype=np.float64)[idx]
            li = df[f"n{step}_l"].to_numpy(dtype=np.float64)[idx]
            ci = df[f"n{step}_c"].to_numpy(dtype=np.float64)[idx]
            is_zt = df[f"n{step}_zt"].to_numpy(dtype=bool)[idx]
            valid = (rem > 0.0) & np.isfinite(ci) & (ci > 0.0)
            if not np.any(valid):
                break

            m0 = valid & (~half_sold)
            if np.any(m0):
                c1 = m0 & (oi <= nuke_px)
                realized = np.where(c1, realized + rem * (oi * slip_s / entry - 1.0), realized)
                rem = np.where(c1, 0.0, rem)

                m0 = (rem > 0) & valid & (~half_sold)
                c2 = m0 & (oi <= low_open_px) & (li <= oi * 0.995)
                realized = np.where(c2, realized + rem * (np.maximum(nuke_px, oi * 0.995) * slip_s / entry - 1.0), realized)
                rem = np.where(c2, 0.0, rem)

                m0 = (rem > 0) & valid & (~half_sold)
                c3 = m0 & (li <= nuke_px) & (oi < split_px)
                realized = np.where(c3, realized + rem * (nuke_px * slip_s / entry - 1.0), realized)
                rem = np.where(c3, 0.0, rem)

                m0 = (rem > 0) & valid & (~half_sold)
                c4 = m0 & (hi >= full_px) & (~is_zt)
                realized = np.where(c4, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
                rem = np.where(c4, 0.0, rem)

                m0 = (rem > 0) & valid & (~half_sold)
                c5 = m0 & (hi >= split_px)
                realized = np.where(c5, realized + 0.5 * (np.maximum(oi, split_px) * slip_s / entry - 1.0), realized)
                rem = np.where(c5, 0.5, rem)
                half_sold = np.where(c5, True, half_sold)

                m0e = (rem > 0) & valid & (~half_sold) & (~is_zt) & ((ci <= stop_px) | (step == max_d))
                realized = np.where(m0e, realized + rem * (ci * slip_s / entry - 1.0), realized)
                rem = np.where(m0e, 0.0, rem)

            m1 = (rem > 0) & valid & half_sold
            if np.any(m1):
                cb1 = m1 & (oi <= be_px)
                realized = np.where(cb1, realized + rem * (oi * slip_s / entry - 1.0), realized)
                rem = np.where(cb1, 0.0, rem)
                m1 = (rem > 0) & valid & half_sold
                cb2 = m1 & (li <= be_px)
                realized = np.where(cb2, realized + rem * (be_px * slip_s / entry - 1.0), realized)
                rem = np.where(cb2, 0.0, rem)
                m1 = (rem > 0) & valid & half_sold
                cb3 = m1 & (hi >= full_px) & (~is_zt)
                realized = np.where(cb3, realized + rem * (np.maximum(oi, full_px) * slip_s / entry - 1.0), realized)
                rem = np.where(cb3, 0.0, rem)
                if step == max_d:
                    m1 = (rem > 0) & valid & half_sold
                    realized = np.where(m1, realized + rem * (ci * slip_s / entry - 1.0), realized)
                    rem = np.where(m1, 0.0, rem)

        left = rem > 0.0
        if np.any(left):
            c_last = df["n1_c"].to_numpy(dtype=np.float64)[idx]
            realized = np.where(left, realized + rem * (c_last * slip_s / entry - 1.0), realized)

    r_all = np.round(realized * 100.0 - fee, 2)

    def _s(arr: np.ndarray) -> Tuple[int, float, float, float]:
        m = len(arr)
        if m == 0:
            return 0, 0.0, 0.0, 0.0
        w = arr[arr > 0]
        lo = arr[arr <= 0]
        pf = float(np.sum(w)) / abs(float(np.sum(lo))) if np.sum(lo) < 0 else 9.99
        return m, round(len(w) / m * 100.0, 1), round(float(np.mean(arr)), 2), round(pf, 2)

    _, wr, avg, pf = _s(r_all)
    is_n, is_wr, _, is_pf = _s(r_all[~oos_f])
    oos_n, oos_wr, oos_avg, oos_pf = _s(r_all[oos_f])
    bl5 = round(float(np.mean(r_all <= -5.0)) * 100.0, 1)
    return {
        "n": n, "t0_zt": t0_zt, "t0_avg": t0_avg, "wr": wr, "avg": avg, "pf": pf,
        "is_n": is_n, "is_wr": is_wr, "is_pf": is_pf,
        "oos_n": oos_n, "oos_wr": oos_wr, "oos_avg": oos_avg, "oos_pf": oos_pf,
        "bl5": bl5,
    }


def grade_v2(st: Dict[str, Any], require_is: bool = True) -> str:
    if st["n"] < 40 or st["oos_n"] < 20:
        return "⚪样本小"
    is_ok = (not require_is) or (st["is_n"] < 15) or (st["is_pf"] >= 1.15)
    if is_ok and st["pf"] >= 1.55 and st["oos_pf"] >= 1.50 and st["oos_wr"] >= 58.0 and st["bl5"] <= 15.0:
        return "👑S级(低大面+双段强)"
    if is_ok and st["pf"] >= 1.30 and st["oos_pf"] >= 1.25 and st["oos_wr"] >= 54.0 and st["bl5"] <= 19.0:
        return "✅A级(双段主战)"
    if st["pf"] >= 1.05 and st["oos_pf"] >= 1.05:
        return "🟡B级(辅看/高波)"
    return "❌X级(负期望/大面)"


# ==============================================================================
# 4. 三大核心穷举实验
# ==============================================================================
def run_track1_real_lhb_grid(df: pd.DataFrame) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """轨道一：东财真实龙虎榜（不限前五）个股穷举 + 龙虎榜板块扩散穷举"""
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    pc = df["prev_c"].to_numpy(dtype=np.float64)
    op = df["open_pct"].to_numpy(dtype=np.float64)
    ma5_p = df["prev_ma5"].fillna(0.0).to_numpy(dtype=np.float64)
    amt20 = df["amt20"].fillna(0.0).to_numpy(dtype=np.float64)

    is_lhb = df["prev_real_lhb"].to_numpy(dtype=bool)
    net_w = df["prev_lhb_net_wan"].to_numpy(dtype=np.float64)
    net_r = df["prev_lhb_net_ratio"].to_numpy(dtype=np.float64)
    org_w = df["prev_org_net_wan"].to_numpy(dtype=np.float64)
    has_org = df["prev_has_org"].to_numpy(dtype=bool)
    ov05 = df["prev_ov05"].to_numpy(dtype=np.float64)
    g60 = df["prev_g60"].to_numpy(dtype=np.float64)
    ind_lhb_cnt = df["prev_ind_real_lhb_pos_cnt"].to_numpy(dtype=np.float64)

    lhb_res: List[Dict[str, Any]] = []
    if int(np.sum(is_lhb)) >= 30:
        lhb_tiers = [
            ("全量龙虎榜(不限前五)", is_lhb),
            ("龙虎榜净买>0", is_lhb & (net_w > 0.0)),
            ("龙虎榜净买>=3000万", is_lhb & (net_w >= 3000.0)),
            ("龙虎榜净买比>=5%", is_lhb & (net_r >= 5.0)),
            ("龙虎榜净买比>=10%", is_lhb & (net_r >= 10.0)),
            ("龙虎榜净买>0+低中位g60<45%", is_lhb & (net_w > 0.0) & (g60 < 45.0)),
            ("龙虎榜净买>0+轻套ov05<=15%", is_lhb & (net_w > 0.0) & (ov05 <= 15.0)),
            ("机构席位净买>0", is_lhb & has_org & (org_w > 0.0)),
            ("机构席位净买>=2000万", is_lhb & has_org & (org_w >= 2000.0)),
            ("反面:龙虎榜净卖出<0", is_lhb & (net_w < 0.0)),
            ("反面:机构席位净卖<-2000万", is_lhb & has_org & (org_w <= -2000.0)),
        ]
        # 09:25 竞价 5 档 + 盘中低吸/急拉 3 档
        for t_lbl, t_m in lhb_tiers:
            for ob_lbl, lo_p, hi_p in [
                ("09:25深水[-5,-2]%", -5.0, -2.0),
                ("09:25浅绿[-2,0]%", -2.0, 0.0),
                ("09:25温和[+1,+3]%", 1.0, 3.0),
                ("09:25强势[+3,+5.5]%", 3.0, 5.5),
                ("09:25爆空[+5.5,+8.5]%", 5.5, 8.5),
            ]:
                m = t_m & (op >= lo_p) & (op <= hi_p)
                st = eval_entry_with_exit(df, m, o, "SW3", buy_slip=0.20)
                if st["n"] >= 20:
                    lhb_res.append({"mode": "真实龙虎榜·09:25竞价", "label": f"{t_lbl} | {ob_lbl}", "stats": st, "grade": grade_v2(st, require_is=False)})

            # 盘中回踩昨收-2%
            p_dip = pc * 0.980
            m_dip = t_m & (op >= -1.0) & (op <= 2.5) & (o > p_dip) & (l <= p_dip)
            st_d = eval_entry_with_exit(df, m_dip, p_dip, "SW3", buy_slip=0.15)
            if st_d["n"] >= 20:
                lhb_res.append({"mode": "真实龙虎榜·盘中低吸", "label": f"{t_lbl} | 盘中回踩-2%", "stats": st_d, "grade": grade_v2(st_d, require_is=False)})

            # 盘中急拉+3.5%
            p_up = pc * 1.035
            m_up = t_m & (op >= -2.0) & (op <= 2.0) & (o < p_up) & (h >= p_up)
            st_u = eval_entry_with_exit(df, m_up, p_up, "SW3", buy_slip=0.30)
            if st_u["n"] >= 20:
                lhb_res.append({"mode": "真实龙虎榜·盘中急拉", "label": f"{t_lbl} | 盘中急拉+3.5%", "stats": st_u, "grade": grade_v2(st_u, require_is=False)})

    lhb_res.sort(key=lambda x: (x["stats"]["n"] >= 40, x["stats"]["pf"], -x["stats"]["bl5"]), reverse=True)

    # 龙虎榜板块扩散效应（不局限前五：凡昨日该行业有 >=2 只真实龙虎榜净买股，今日同行业补涨股表现）
    spread_res: List[Dict[str, Any]] = []
    has_real_window = df["date"] >= (df.loc[is_lhb, "date"].min() if np.any(is_lhb) else "2099-01-01")
    if int(np.sum(has_real_window)) >= 1000:
        for lbl, m, e_px, slip in [
            ("龙虎榜行业(>=2只净买) | 同业低位补涨股 09:25浅绿[-2,0]%", has_real_window & (~is_lhb) & (ind_lhb_cnt >= 2) & (g60 < 25.0) & (ov05 <= 15.0) & (amt20 >= 8000) & (op >= -2.0) & (op <= 0.0), o, 0.20),
            ("龙虎榜行业(>=2只净买) | 同业低位补涨股 09:25温和[+1,+3]%", has_real_window & (~is_lhb) & (ind_lhb_cnt >= 2) & (g60 < 25.0) & (ov05 <= 15.0) & (amt20 >= 8000) & (op >= 1.0) & (op <= 3.0), o, 0.20),
            ("龙虎榜行业(>=2只净买) | 同业昨强阳 09:25温和[+1,+3]%", has_real_window & (~is_lhb) & (ind_lhb_cnt >= 2) & df["prev_big_yang"].to_numpy(bool) & (amt20 >= 8000) & (op >= 1.0) & (op <= 3.0), o, 0.20),
            ("龙虎榜行业(>=2只净买) | 同业低位轻套 盘中急拉+3.5%", has_real_window & (~is_lhb) & (ind_lhb_cnt >= 2) & (g60 < 25.0) & (ov05 <= 12.0) & (amt20 >= 8000) & (op >= -2.0) & (op <= 2.0) & (o < pc * 1.035) & (h >= pc * 1.035), pc * 1.035, 0.30),
            ("对照组:非龙虎榜聚集行业 | 同条件低位温和[+1,+3]%", has_real_window & (~is_lhb) & (ind_lhb_cnt == 0) & (g60 < 25.0) & (ov05 <= 15.0) & (amt20 >= 8000) & (op >= 1.0) & (op <= 3.0), o, 0.20),
        ]:
            st = eval_entry_with_exit(df, m, e_px, "SW3", buy_slip=slip)
            if st["n"] >= 15:
                spread_res.append({"label": lbl, "stats": st, "grade": grade_v2(st, require_is=False)})

    return lhb_res, spread_res


def run_track2_deep_6y_v2_grid(df: pd.DataFrame) -> Dict[str, Any]:
    """轨道二：6 年全主板大样本深度降大面率穷举（大盘情绪 × 筹码换手成交额 × 行业去偏 × 6年仿真龙虎榜 × 4套退出尺）"""
    o = df["open_qfq"].to_numpy(dtype=np.float64)
    h = df["high_qfq"].to_numpy(dtype=np.float64)
    l = df["low_qfq"].to_numpy(dtype=np.float64)
    pc = df["prev_c"].to_numpy(dtype=np.float64)
    op = df["open_pct"].to_numpy(dtype=np.float64)
    g60 = df["prev_g60"].to_numpy(dtype=np.float64)
    ov05 = df["prev_ov05"].to_numpy(dtype=np.float64)
    scr = df["prev_scr"].to_numpy(dtype=np.float64)
    win = df["prev_winner"].to_numpy(dtype=np.float64)
    turn = df["prev_turn"].to_numpy(dtype=np.float64)
    amt20 = df["amt20"].fillna(0.0).to_numpy(dtype=np.float64)
    ma5_p = df["prev_ma5"].fillna(0.0).to_numpy(dtype=np.float64)
    ma5_b = df["prev_ma5_bias"].to_numpy(dtype=np.float64)
    sec_rk = df["prev_sec_rk"].fillna(50.0).to_numpy(dtype=np.float64)
    res_px = df["res_px_t1"].to_numpy(dtype=np.float64)

    zt_cnt = df["prev_mkt_zt_cnt"].fillna(40.0).to_numpy(dtype=np.float64)
    dt_cnt = df["prev_mkt_dt_cnt"].fillna(5.0).to_numpy(dtype=np.float64)
    up_r = df["prev_mkt_up_ratio"].fillna(50.0).to_numpy(dtype=np.float64)
    climax3 = df["prev_is_climax3_day"].fillna(False).to_numpy(dtype=bool)

    sim_lhb = df["prev_sim_lhb"].to_numpy(dtype=bool)
    ind_sim_cnt = df["prev_ind_sim_lhb_cnt"].to_numpy(dtype=np.float64)
    prev_cpos = df["prev_cpos"].to_numpy(dtype=np.float64)
    prev_udv = df["prev_udv10"].to_numpy(dtype=np.float64)

    # 5 套大盘情绪总闸
    macro_gates = [
        ("全天候无闸", np.ones(len(df), bool)),
        ("M1+总闸(剔连续3日高潮)", ~climax3),
        ("温热市(昨涨停>=45&跌停<15)", (zt_cnt >= 45) & (dt_cnt < 15) & (~climax3)),
        ("强情绪(昨涨停>=60&涨家>=50%)", (zt_cnt >= 60) & (up_r >= 50.0)),
        ("冰点分歧(昨涨家<35%或跌停>=15)", (up_r < 35.0) | (dt_cnt >= 15)),
    ]

    # 6 个核心猎手母体（涵盖 V49.4 胜出配方 + 6年仿真龙虎榜）
    base_hunters = [
        ("A1_低位昨炸板反核[+1,+3]%", (g60 < 15.0) & df["prev_zha_ban"].to_numpy(bool) & (op >= 1.0) & (op <= 3.0), o, 0.20),
        ("A2_低位昨大阴反包[+1,+3]%", (g60 < 15.0) & df["prev_big_yin"].to_numpy(bool) & (op >= 1.0) & (op <= 3.0), o, 0.20),
        ("A3_低位昨纯首板[+1,+3]%", (g60 < 15.0) & df["prev_pure_1b"].to_numpy(bool) & (op >= 1.0) & (op <= 3.0), o, 0.20),
        ("A4_中位放量阳强势[+3,+5.5]%", (g60 >= 15.0) & (g60 < 45.0) & df["prev_big_yang"].to_numpy(bool) & (op >= 3.0) & (op <= 5.5), o, 0.20),
        ("A5_6年仿真龙虎榜强承接[+1,+3]%", sim_lhb & (prev_cpos >= 0.65) & (prev_udv >= 1.1) & (g60 < 45.0) & (op >= 1.0) & (op <= 3.0), o, 0.20),
        ("B1_低位昨首板盘中回踩5日线", (g60 < 15.0) & df["prev_pure_1b"].to_numpy(bool) & (ma5_p > 0) & (o >= ma5_p * 1.005) & (o <= ma5_p * 1.045) & (l <= ma5_p), ma5_p, 0.15),
        ("B2_低位昨炸板反核盘中急拉+3%", (g60 < 15.0) & df["prev_zha_ban"].to_numpy(bool) & (op >= -2.0) & (op <= 2.0) & (o < pc * 1.03) & (h >= pc * 1.03), pc * 1.03, 0.30),
        ("B3_6年仿真龙虎榜盘中回踩-2%", sim_lhb & (prev_cpos >= 0.60) & (g60 < 35.0) & (op >= -1.0) & (op <= 2.0) & (o > pc * 0.98) & (l <= pc * 0.98), pc * 0.98, 0.15),
    ]

    # 实验 2.1：大盘情绪分层消融（重点看能否修复 A4 牛熊撕裂！）
    macro_table = []
    for h_lbl, h_m, e_px, slip in base_hunters[:6]:
        for mg_lbl, mg_m in macro_gates:
            st = eval_entry_with_exit(df, h_m & mg_m & (amt20 >= 8000.0), e_px, "SW3", buy_slip=slip)
            if st["n"] >= 30:
                macro_table.append({"hunter": h_lbl, "macro": mg_lbl, "label": f"{h_lbl} | {mg_lbl}", "stats": st, "grade": grade_v2(st)})

    # 实验 2.2：精细因子降大面率穷举 (成交额4档 × 筹码换手乖离 × 行业去偏，共 ~240 组)
    fine_filters = [
        ("基线(均额>=8000万)", amt20 >= 8000.0),
        ("均额>=5000万", amt20 >= 5000.0),
        ("均额>=1亿", amt20 >= 10000.0),
        ("均额>=2亿", amt20 >= 20000.0),
        ("均额>=5亿(大中盘)", amt20 >= 50000.0),
        ("轻套ov05<=12%+均额>=8000万", (amt20 >= 8000.0) & (ov05 <= 12.0)),
        ("轻套<=15%+低获利<=70%+换手<=10%", (amt20 >= 8000.0) & (ov05 <= 15.0) & (win <= 70.0) & (turn <= 10.0)),
        ("高集中SCR<=14+轻套<=15%+低乖离<=8%", (amt20 >= 8000.0) & (scr <= 14.0) & (ov05 <= 15.0) & (ma5_b <= 8.0)),
        ("去死水SCR>=14+轻套<=15%+换手2~10%", (amt20 >= 8000.0) & (scr >= 14.0) & (ov05 <= 15.0) & (turn >= 2.0) & (turn <= 10.0)),
        ("行业温和启动(前25~50%)+轻套<=15%", (amt20 >= 8000.0) & (sec_rk >= 50.0) & (sec_rk <= 75.0) & (ov05 <= 15.0)),
        ("行业强主线(前25%)+轻套<=15%", (amt20 >= 8000.0) & (sec_rk >= 75.0) & (ov05 <= 15.0)),
        ("龙虎榜聚集行业(同业>=2只异动)+轻套<=15%", (amt20 >= 8000.0) & (ind_sim_cnt >= 2) & (ov05 <= 15.0)),
        ("大盘M1+温热+轻套<=15%+低乖离<=8%+换手<=10%", (amt20 >= 8000.0) & (~climax3) & (dt_cnt < 15) & (ov05 <= 15.0) & (ma5_b <= 8.0) & (turn <= 10.0)),
    ]

    fine_results: List[Dict[str, Any]] = []
    for h_lbl, h_m, e_px, slip in base_hunters:
        for f_lbl, f_m in fine_filters:
            st = eval_entry_with_exit(df, h_m & f_m, e_px, "SW3", buy_slip=slip)
            if st["n"] >= 40:
                fine_results.append({
                    "hunter": h_lbl, "filter": f_lbl,
                    "label": f"{h_lbl} | {f_lbl}",
                    "stats": st, "grade": grade_v2(st),
                })

    # 按 双段稳健 + 低大面率 排序
    fine_results.sort(
        key=lambda x: (
            "S级" in x["grade"],
            "A级" in x["grade"],
            min(x["stats"]["is_pf"], x["stats"]["oos_pf"]) if x["stats"]["is_n"] >= 15 else x["stats"]["oos_pf"],
            -x["stats"]["bl5"],
        ),
        reverse=True,
    )

    # 实验 2.3：4 套专属退出纪律正交 PK（在 6 个核心猎手母体上直接横向对决）
    exit_pk_rows = []
    for h_lbl, h_m, e_px, slip in base_hunters[:6]:
        base_m = h_m & (amt20 >= 8000.0) & (~climax3) & (ov05 <= 18.0)
        row_rec = {"hunter": h_lbl, "modes": {}}
        for em in ("SW3", "SW2", "FAST_T1", "WIDE_DRAGON"):
            row_rec["modes"][em] = eval_entry_with_exit(df, base_m, e_px, em, buy_slip=slip)
        exit_pk_rows.append(row_rec)

    return {"macro_table": macro_table, "fine_results": fine_results, "exit_pk": exit_pk_rows}


# ==============================================================================
# 5. 生成高清 4 联实证图表
# ==============================================================================
def render_v2_lhb_chart(lhb_res: List[Dict[str, Any]], track2: Dict[str, Any], out_png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(16, 11), facecolor="#0a0e17")
    fig.suptitle("D-WatchList V49.5 独立猎手 6年V2降大面穷举 × 真实龙虎榜(不限前五) × 4套退出尺PK", color="#f8cf5c", fontsize=15, fontweight="bold", y=0.975)

    for ax in axes.flat:
        ax.set_facecolor("#111726")
        ax.tick_params(colors="#cbd5e1", labelsize=8.5)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        ax.grid(True, linestyle="--", alpha=0.18, color="#94a3b8")

    # Panel 1: 真实龙虎榜 Top 10 (净买/机构席位 vs 反面净卖)
    ax1 = axes[0, 0]
    top_l = lhb_res[:9]
    neg_l = [x for x in lhb_res if "反面" in x["label"]][-1:]
    show_l = top_l + neg_l
    if show_l:
        y1 = np.arange(len(show_l))
        pfs = [x["stats"]["pf"] for x in show_l]
        cols = ["#ff4d5a" if "反面" in x["label"] else ("#22e58b" if x["stats"]["pf"] >= 1.3 else "#f8cf5c") for x in show_l]
        ax1.barh(y1, pfs, color=cols)
        ax1.axvline(1.0, color="#94a3b8", linestyle="--", linewidth=1)
        ax1.set_yticks(y1)
        ax1.set_yticklabels([x["label"][:26] for x in show_l], color="#fbf8f0", fontsize=8)
        ax1.invert_yaxis()
        for i, x in enumerate(show_l):
            ax1.text(x["stats"]["pf"] + 0.03, i, f"胜{x['stats']['wr']:.0f}%/大面{x['stats']['bl5']:.0f}%", va="center", color="#e2e8f0", fontsize=7.5)
    ax1.set_title("① 真实龙虎榜(不限前五) 净买/机构席位 vs 净卖反面 PF", color="#f8cf5c", fontsize=11, fontweight="bold")

    # Panel 2: 6年V2精细降大面 Top 10 (IS PF vs OOS PF)
    ax2 = axes[0, 1]
    top_f = track2["fine_results"][:10]
    if top_f:
        y2 = np.arange(len(top_f))
        ax2.barh(y2 - 0.18, [x["stats"]["is_pf"] for x in top_f], height=0.34, color="#38bdf8", label="样本内IS(21~23) PF")
        ax2.barh(y2 + 0.18, [x["stats"]["oos_pf"] for x in top_f], height=0.34, color="#f8cf5c", label="样本外OOS(24~26) PF")
        ax2.axvline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
        ax2.set_yticks(y2)
        ax2.set_yticklabels([x["label"][:26] for x in top_f], color="#fbf8f0", fontsize=7.8)
        ax2.invert_yaxis()
        for i, x in enumerate(top_f):
            ax2.text(max(x["stats"]["is_pf"], x["stats"]["oos_pf"]) + 0.03, i, f"面{x['stats']['bl5']:.0f}%", va="center", color="#e2e8f0", fontsize=7.5)
    ax2.set_title("② 6年独立猎手V2双段稳健 Top 10 (IS vs OOS PF & 大面率)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax2.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    # Panel 3: 4 套退出纪律正交 PK (平均 OOS PF & 大面率)
    ax3 = axes[1, 0]
    ems = ["SW3", "SW2", "FAST_T1", "WIDE_DRAGON"]
    avg_pf = []
    avg_bl5 = []
    for em in ems:
        vals_pf = [r["modes"][em]["oos_pf"] for r in track2["exit_pk"] if r["modes"][em]["oos_n"] >= 20]
        vals_bl = [r["modes"][em]["bl5"] for r in track2["exit_pk"] if r["modes"][em]["oos_n"] >= 20]
        avg_pf.append(float(np.mean(vals_pf)) if vals_pf else 0.0)
        avg_bl5.append(float(np.mean(vals_bl)) if vals_bl else 0.0)
    x3 = np.arange(len(ems))
    ax3.bar(x3, avg_pf, width=0.5, color=["#f8cf5c", "#38bdf8", "#22e58b", "#c084fc"])
    ax3.axhline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
    ax3.set_xticks(x3)
    ax3.set_xticklabels(ems, color="#fbf8f0", fontsize=9.5, fontweight="bold")
    for i, (p, b) in enumerate(zip(avg_pf, avg_bl5)):
        ax3.text(i, p + 0.03, f"PF {p:.2f}\n大面{b:.1f}%", ha="center", va="bottom", color="#fbf8f0", fontsize=8.5)
    ax3.set_title("③ 4 套退出纪律在 6 大猎手母体上的平均 OOS PF 与大面率 PK", color="#f8cf5c", fontsize=11, fontweight="bold")

    # Panel 4: 大盘情绪分层对 A4(中位放量阳) 牛熊撕裂的修复效果
    ax4 = axes[1, 1]
    a4_rows = [r for r in track2["macro_table"] if r["hunter"].startswith("A4_")]
    if a4_rows:
        y4 = np.arange(len(a4_rows))
        ax4.barh(y4 - 0.18, [x["stats"]["is_pf"] for x in a4_rows], height=0.34, color="#38bdf8", label="IS(21~23) PF")
        ax4.barh(y4 + 0.18, [x["stats"]["oos_pf"] for x in a4_rows], height=0.34, color="#f8cf5c", label="OOS(24~26) PF")
        ax4.axvline(1.0, color="#ff4d5a", linestyle="--", linewidth=1)
        ax4.set_yticks(y4)
        ax4.set_yticklabels([x["macro"] for x in a4_rows], color="#fbf8f0", fontsize=8.5)
        ax4.invert_yaxis()
    ax4.set_title("④ 大盘情绪总闸分层消融 (A4 中位放量阳强势[+3,+5.5]%)", color="#f8cf5c", fontsize=11, fontweight="bold")
    ax4.legend(facecolor="#0a0e17", labelcolor="#e2e8f0", fontsize=8.5)

    plt.tight_layout(rect=[0, 0.01, 1, 0.945])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D-WatchList V49.5 独立猎手 6 年 V2 + 真实龙虎榜穷举实验室")
    parser.add_argument("--vault-dir", default=os.environ.get("DWL_VAULT_DIR", "market_data_vault"))
    parser.add_argument("--out-report", default="docs/lab_hunter_6y_v2_lhb_report.txt")
    parser.add_argument("--out-chart", default="docs/lab_hunter_6y_v2_lhb_chart.png")
    parser.add_argument("--out-json", default="docs/lab_hunter_6y_v2_lhb_optimal.json")
    parser.add_argument("--skip-lhb-fetch", action="store_true")
    parser.add_argument("--skip-push", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.time()
    if args.skip_lhb_fetch:
        lhb_df = pd.DataFrame(columns=["code", "lhb_date", "lhb_net_wan", "lhb_buy_wan", "lhb_sell_wan", "lhb_net_ratio", "lhb_reason"])
        org_df = pd.DataFrame(columns=["code", "lhb_date", "org_net_wan", "org_buy_wan", "org_sell_wan"])
        lhb_meta = {"main_ok": False, "org_ok": False, "main_rows": 0, "org_rows": 0, "date_min": "", "date_max": "", "err": "skipped"}
    else:
        lhb_df, org_df, lhb_meta = fetch_real_lhb_history(max_pages_main=85, max_pages_org=45, time_budget_sec=50.0)

    df = load_6y_v2_dataset(Path(args.vault_dir), lhb_df, org_df)
    lhb_res, spread_res = run_track1_real_lhb_grid(df)
    track2 = run_track2_deep_6y_v2_grid(df)
    elapsed = round(time.time() - t0, 1)

    try:
        render_v2_lhb_chart(lhb_res, track2, Path(args.out_chart))
    except Exception as exc:
        print(f"[warn] 出图异常: {exc}", flush=True)

    opt_obj = {
        "generated_at": bj_now_str(),
        "elapsed_s": elapsed,
        "total_stock_days": int(len(df)),
        "lhb_meta": lhb_meta,
        "real_lhb_top15": lhb_res[:15],
        "real_lhb_spread": spread_res,
        "v2_fine_top20": track2["fine_results"][:20],
        "exit_pk": track2["exit_pk"],
    }
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(opt_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 组装精炼且数据完备的终审战报
    lines = [
        "==================================================================================================",
        "🐉 D-WatchList V49.5 独立猎手 6年V2降大面穷举 × 真实龙虎榜(不限前五) × 4套退出尺PK 终审战报",
        "==================================================================================================",
        f"生成时间(北京) : {bj_now_str()} (总耗时 {elapsed}s)",
        f"6年全主板底座  : {len(df):,} 股日 ({df['code'].nunique():,} 只主板非ST · {df['date'].min()} ~ {df['date'].max()})",
        f"真实龙虎榜覆盖 : 主榜 {lhb_meta['main_rows']:,} 条 ({lhb_meta['date_min']} ~ {lhb_meta['date_max']}) | 机构席位 {lhb_meta['org_rows']:,} 条",
        "",
        "【一、轨道一 · 真实龙虎榜(不限前五·全量主板非ST) 净买/机构席位 精确入场穷举 Top 15 + 反面排雷】",
        f"{'真实龙虎榜配方':<50} | {'笔数':>5} | {'T0板%':>5} | {'T0均%':>6} | {'胜率%':>5} | {'均盈%':>6} | {'PF':>5} | {'大面5%':>6} | {'定级'}",
        "-" * 130,
    ]
    if lhb_res:
        for x in lhb_res[:15]:
            st = x["stats"]
            lines.append(
                f"{x['label'][:50]:<50} | {st['n']:>5} | {st['t0_zt']:>4.1f}% | {st['t0_avg']:>+5.2f}% | "
                f"{st['wr']:>4.1f}% | {st['avg']:>+5.2f}% | {st['pf']:>5.2f} | {st['bl5']:>5.1f}% | {x['grade']}"
            )
        neg_hits = [x for x in lhb_res if "反面:" in x["label"]][:4]
        if neg_hits:
            lines.append("-" * 130)
            for x in neg_hits:
                st = x["stats"]
                lines.append(
                    f"[反面对照] {x['label'][:40]:<40} | {st['n']:>5} | {st['t0_zt']:>4.1f}% | {st['t0_avg']:>+5.2f}% | "
                    f"{st['wr']:>4.1f}% | {st['avg']:>+5.2f}% | {st['pf']:>5.2f} | {st['bl5']:>5.1f}% | {x['grade']}"
                )
    else:
        lines.append("  (本次真实龙虎榜接口受限，已自动切换至下方 6 年交易所官方规则仿真龙虎榜完整验证)")

    if spread_res:
        lines.extend(["", "  ▶ 龙虎榜板块扩散效应（不局限前五：昨日行业>=2只龙虎榜净买股 -> 今日同业未上榜补涨股）："])
        for x in spread_res:
            st = x["stats"]
            lines.append(f"    - {x['label']:<52} | n={st['n']:>5} | 胜{st['wr']:>4.1f}% | 均{st['avg']:>+5.2f}% | PF {st['pf']:>4.2f} | 大面{st['bl5']:>4.1f}% | {x['grade']}")

    lines.extend([
        "",
        "【二、轨道二 · 6年独立猎手 V2 精细因子降大面穷举 Top 18（强要求 IS 21~23 + OOS 24~26 双段过关）】",
        f"{'独立猎手 × 精细因子组合':<54} | {'6年笔':>5} | {'IS胜/PF':>11} | {'OOS笔':>5} | {'OOS胜%':>6} | {'OOS均%':>6} | {'OOS_PF':>6} | {'大面5%':>6} | {'定级'}",
        "-" * 145,
    ])
    for x in track2["fine_results"][:18]:
        st = x["stats"]
        lines.append(
            f"{x['label'][:54]:<54} | {st['n']:>5} | {st['is_wr']:>4.1f}%/{st['is_pf']:>4.2f} | "
            f"{st['oos_n']:>5} | {st['oos_wr']:>5.1f}% | {st['oos_avg']:>+5.2f}% | {st['oos_pf']:>6.2f} | {st['bl5']:>5.1f}% | {x['grade']}"
        )

    lines.extend(["", "【三、轨道二 · 4 套专属退出纪律正交 PK（SW3 vs SW2 vs FAST_T1次日快刀 vs WIDE_DRAGON宽止盈骑龙）】"])
    lines.append(f"{'猎手母体(基线:均额>=8000万+M1+非高潮+ov05<=18%)':<38} | {'SW3(OOS胜/PF/面)':<19} | {'SW2(OOS胜/PF/面)':<19} | {'FAST_T1(胜/PF/面)':<19} | {'WIDE_DRAG(胜/PF/面)':<19}")
    lines.append("-" * 126)
    for rec in track2["exit_pk"]:
        def _f(em):
            s = rec["modes"][em]
            return f"{s['oos_wr']:>4.1f}%/{s['oos_pf']:>4.2f}/{s['bl5']:>4.1f}%"
        lines.append(f"{rec['hunter']:<38} | {_f('SW3'):<19} | {_f('SW2'):<19} | {_f('FAST_T1'):<19} | {_f('WIDE_DRAGON'):<19}")

    lines.extend(["", "【四、大盘情绪总闸分层消融（重点检验牛熊一致性）】"])
    for h_pref in ("A1_", "A2_", "A3_", "A4_", "A5_"):
        sub = [r for r in track2["macro_table"] if r["hunter"].startswith(h_pref)]
        if not sub:
            continue
        lines.append(f"  ▶ {sub[0]['hunter']}")
        for r in sub:
            st = r["stats"]
            lines.append(f"    - {r['macro']:<28} | n={st['n']:>5} | IS胜{st['is_wr']:>4.1f}%/PF{st['is_pf']:>4.2f} | OOS胜{st['oos_wr']:>4.1f}%/均{st['oos_avg']:>+5.2f}%/PF{st['oos_pf']:>4.2f} | 大面{st['bl5']:>4.1f}%")

    rep_txt = "\n".join(lines) + "\n"
    Path(args.out_report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_report).write_text(rep_txt, encoding="utf-8")
    print(rep_txt, flush=True)

    if not args.skip_push:
        s_cnt = sum(1 for x in track2["fine_results"] if "S级" in x["grade"])
        a_cnt = sum(1 for x in track2["fine_results"] if "A级" in x["grade"])
        f0 = track2["fine_results"][0] if track2["fine_results"] else None
        l0 = lhb_res[0] if lhb_res else None
        wx_md = (
            f"### 🐉 独立猎手6年V2 × 真实龙虎榜(不限前五) 穷举终审出炉 ({elapsed}s)\n"
            f"- **真实龙虎榜**：拉取 `{lhb_meta['main_rows']:,}` 条主榜 + `{lhb_meta['org_rows']:,}` 条机构明细\n"
            f"- **龙虎榜榜首**：`{l0['label'] if l0 else '见6年仿真龙虎榜'}` -> 胜 **{l0['stats']['wr'] if l0 else 0}%** / PF **{l0['stats']['pf'] if l0 else 0}** / 大面 **{l0['stats']['bl5'] if l0 else 0}%**\n"
            f"- **6年V2双段过关**：发现 **{s_cnt}** 组 S 级、**{a_cnt}** 组 A 级！榜首：`{f0['label'] if f0 else '--'}` -> IS PF **{f0['stats']['is_pf'] if f0 else 0}** / OOS PF **{f0['stats']['oos_pf'] if f0 else 0}** / 大面 **{f0['stats']['bl5'] if f0 else 0}%**\n\n"
            f"> 👉 战报与4联图表已自动同步云盘，回 Gemini 发 **「看龙虎榜与V2战报并打包上线」** 即可连同昨日回顾+行业排雷+阶梯哨舱一次落地！"
        )
        send_pushplus_reliable("🐉 独立猎手6年V2×真实龙虎榜穷举终审战报出炉", wx_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
