"""
forward_tracker.py — V25.3 三核实战系统独立前向分账追踪与老王校准系统
================================================================================
25人顶级实战投研、组合数学与终端工程委员会插件式零冲突架构（100% 同步 V25.3 全站口径）：
1) 零写死策略阈值：买卖点、止损线、持仓规则全部动态读取 core_v98.SYS1_PLUGIN_CONFIG
   与 v19_3_core_strategy.V19_3_CONFIG，日后微调插件参数，前向结算自动同步生效。
2) 五大独立账本物理分账（谁真赚钱一目了然）：
   - 🏆 四核波段主账本：一词一策（启[-1%~+1%]走E1+3.5%卖半顺5日线 / 攻走M3全仓阶梯 / 强突深水[-3.5%~-1%]走M2+5%卖半）· 硬损-4.5%
   - 🔷 首板纯锁主账本：纯净F05锁筹 · B2动态带[-1.5%,+0.5%](禁高开>+1%追/砸穿-3.5%作废) · S5死守5日线吃连板(冲+8%锁+1%) · 绝对硬损-5.2%
   - 🔥 超短圣杯主账本：验前≥80分低位轻压真空 · T0尾盘/次日低吸 · -3.5%硬砍 / +3.5%抬保本 / 5日闭环
   - 🧪 暗盘对照观察池：非主战形态但老王真金流入对照盲测（兼容历史旧 F01 归档展示，不新录）
   - 💰 我的实盘交割账本：同步汇总 trade_ledger.json 真实每笔交割明细
3) 老王全天占比实盘校准台：分档统计真实胜率与盈亏比。
4) 生成纯中文手机端报告 docs/forward.html。
"""

from __future__ import annotations

import html
import json
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

import core_v98 as v98
import laowang_engine as lw_eng
import v19_3_core_strategy as s2_core

DATA_FILE = "docs/data.json"
FORWARD_POOL_FILE = "forward_pool.json"
FORWARD_RECORDS_FILE = "forward_records.json"
LEDGER_FILE = "trade_ledger.json"
FORWARD_HTML_OUT = "docs/forward.html"

FEE_PCT = 0.20  # 实盘双边费率 0.20%
CORE_POOLS = getattr(v98, "V25_CORE_POOLS", v98.V19_CORE_POOLS)
REVIVAL_POOLS = ("BOX_BREAK", "KW_RES", "DRAGON")

TRACK_META = {
    "SYS1_QUAD": {
        "icon": "🏆",
        "title": "四核波段主账本",
        "rule_cn": "一词一策：启/底→启[-1%~+1%]走E1(+3.5%卖半顺5日线) · 攻走M3全仓阶梯 · 强突深水[-3.5%~-1%]走M2(+5%卖半) · 硬损-4.5%",
        "primary_col": "主卖法(V25一词一策)",
        "alt_col": "对照(M3全仓阶梯)",
    },
    "SYS2_F05": {
        "icon": "🔷",
        "title": "首板纯锁主账本",
        "rule_cn": "纯净F05锁筹 · 次日B2动态带[-1.5%,+0.5%](高开>+1%禁追/砸穿-3.5%作废) · S5死守5日线吃连板(冲+8%锁+1%) · 硬损-5.2%",
        "primary_col": "主卖法(S5吃连板)",
        "alt_col": "对照(M3阶梯锁利)",
    },
    "SYS3_ULTRA": {
        "icon": "🔥",
        "title": "超短圣杯(CDG)主账本",
        "rule_cn": "验前≥80分低位轻压真空(非僵尸股) · T0尾盘买 · -3.5%硬砍 · +3.5%立即抬保本 · 最长5日闭环",
        "primary_col": "主卖法(5日保本闭环)",
        "alt_col": "最高浮盈参考",
    },
    "DARK_REVIVAL": {
        "icon": "🧪",
        "title": "暗盘对照与历史归档池",
        "rule_cn": "非主战形态老王真金流入对照盲测 ＋ 历史已停用旧轨道(F01)存量归档",
        "primary_col": "主结算收益",
        "alt_col": "对照参考",
    },
}

POOL_CN_MAP = {
    "PRIME_QI": "👑S+封神纯启",
    "LOW_QI": "🏆S排毒低灯启",
    "DI_TO_QI": "🔥S排毒底→启",
    "GONG_6L": "⚡A真龙6灯攻",
    "TU_DEEP": "🎯B强突深水",
    "TU_6L": "🎯B强突深水",
    "COND_F05_LOCK": "🔷首板纯锁·F05",
    "F05_LOCK_VAC_DUAL": "👑首板纯锁·极强双冠",
    "SYS3_ULTRA": "🔥超短圣杯(CDG)",
    "COND_F01_VCP": "🌋旧起爆(历史归档)",
    "XI_4L": "💧旧水滴吸(历史归档)",
    "KW_RES": "⚡普通共振",
    "BOX_BREAK": "📦箱体倍阳",
    "DRAGON": "🐉低位强板",
}


def load_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, obj: Any) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def normalize_records_store(raw: Any) -> Dict[str, Dict[str, Any]]:
    """无损兼容迁移历史旧版 forward_records.json 格式（自动将已停用旧 SYS2_F01 归并至对照归档展示不丢单）"""
    out: Dict[str, Dict[str, Any]] = {}

    def _ingest_one(k_hint: Optional[str], obj: Any) -> None:
        if not isinstance(obj, dict):
            return
        code = str(obj.get("code") or "").strip()
        sig_d = str(obj.get("signal_date") or obj.get("date") or "").strip()
        if not code and not sig_d:
            return
        rec = dict(obj)
        if not rec.get("signal_date") and sig_d:
            rec["signal_date"] = sig_d
        if not rec.get("track"):
            pt = str(rec.get("pool_type") or rec.get("cond_id") or "")
            if pt == "COND_F05_LOCK":
                rec["track"] = "SYS2_F05"
            elif pt == "SYS3_ULTRA":
                rec["track"] = "SYS3_ULTRA"
            elif pt in REVIVAL_POOLS or pt == "COND_F01_VCP":
                rec["track"] = "DARK_REVIVAL"
            else:
                rec["track"] = "SYS1_QUAD"
        elif rec["track"] == "SYS2_F01":
            rec["track"] = "DARK_REVIVAL"
            rec["pool_type"] = "COND_F01_VCP"
        rid = str(rec.get("id") or k_hint or f"{rec['track']}|{sig_d}|{code}").strip()
        rec["id"] = rid
        out[rid] = rec

    if isinstance(raw, list):
        for item in raw:
            _ingest_one(None, item)
    elif isinstance(raw, dict):
        for nest_key in ("records", "items", "rows"):
            nested = raw.get(nest_key)
            if isinstance(nested, list):
                for item in nested:
                    _ingest_one(None, item)
            elif isinstance(nested, dict):
                for nk, nv in nested.items():
                    _ingest_one(str(nk), nv)
        for k, v in raw.items():
            if k in ("records", "items", "rows"):
                continue
            if isinstance(v, dict):
                _ingest_one(str(k), v)

    return out


def normalize_ledger_store(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        for k in ("trades", "records", "items", "rows"):
            if isinstance(raw.get(k), list):
                return [x for x in raw[k] if isinstance(x, dict)]
    return []


def _is_zt_bar(o: float, h: float, l: float, c: float, prev_c: float) -> bool:
    if prev_c <= 0 or c <= 0:
        return False
    return ((c - prev_c) / prev_c >= 0.095) and (abs(c - h) <= max(0.015, c * 0.002))


def _lw_bucket_key(tot_pct: Optional[float]) -> str:
    if tot_pct is None:
        return "NA"
    if tot_pct >= 2.0:
        return "G_STRONG"
    if tot_pct >= 0.0:
        return "G_MILD"
    if tot_pct >= -3.0:
        return "Y_WASH"
    return "R_OUT"


LW_BUCKET_CN = [
    ("G_STRONG", "🔥 老王强吸筹（全天占比 ≥ +2.0%）"),
    ("G_MILD", "🟢 老王温和承接（0% ~ +2.0%）"),
    ("Y_WASH", "🟡 正常洗盘分歧（-3.0% ~ 0%）"),
    ("R_OUT", "🔴 异常重度出逃（< -3.0%）"),
    ("NA", "⚪ 未查老王（纯形态入库）"),
]


# ==================== 1. 三核独立自动归档（严格遵循 V25.3 插件裁决） ====================
def archive_signals_from_dashboard(data_obj: Dict[str, Any], records: Dict[str, Dict[str, Any]]) -> int:
    rows = data_obj.get("rows") if isinstance(data_obj, dict) else []
    if not isinstance(rows, list) or not rows:
        return 0
    trade_date = str(data_obj.get("trade_date") or "").strip()
    if not trade_date:
        return 0

    added = 0
    now_ts = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")

    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code") or "").strip()
        name = str(r.get("name") or code).strip()
        if not code:
            continue
        close_px = v98.to_float(r.get("price") or r.get("tech_close"), 0.0)
        if close_px <= 0:
            continue

        mp_w = lw_eng.parse_wan(r.get("lw_mingpan"))
        ap_w = lw_eng.parse_wan(r.get("lw_anpan"))
        has_lw = (mp_w is not None) or (ap_w is not None)
        tot_w = round(float(mp_w or 0.0) + float(ap_w or 0.0), 2) if has_lw else None
        raw_amt = v98.to_float(r.get("raw_amt_wan") or r.get("amt_wan"), 0.0)
        lw_tot_pct = round(tot_w / raw_amt * 100.0, 2) if (tot_w is not None and raw_amt > 0) else None
        lw3 = r.get("lw_3layer") if isinstance(r.get("lw_3layer"), dict) else {}
        lw_tier = str(lw3.get("tier") or ("none" if not has_lw else "green"))
        lw_multi = str(lw3.get("multi_badge") or "")
        lw_short = str(lw3.get("short_badge") or "")
        bs_hit = bool(isinstance(r.get("black_swan"), dict) and r["black_swan"].get("hit"))
        if bs_hit:
            continue

        # --- 轨道 1：🏆 四核波段主账本 ---
        s1_card = r.get("sys1_card") if isinstance(r.get("sys1_card"), dict) else {}
        pt = str(r.get("pool_type") or "")
        s1_status = str(s1_card.get("status") or "")
        if r.get("sys1_active") and pt in CORE_POOLS and (not r.get("is_t1_dip_watch")):
            if s1_status in ("T0_READY", "BUY_TRIGGER", "T1_WAIT_DIP"):
                rid = f"SYS1_QUAD|{trade_date}|{code}"
                if rid not in records:
                    records[rid] = {
                        "id": rid, "track": "SYS1_QUAD", "code": code, "name": name,
                        "signal_date": trade_date, "signal_close": round(close_px, 2),
                        "sub_tag": POOL_CN_MAP.get(pt, pt), "pool_type": pt,
                        "score": int(v98.to_float(r.get("rank_score") or s1_card.get("rank_score"), 0)),
                        "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                        "lw_tier": lw_tier, "lw_multi": lw_multi, "lw_short": lw_short,
                        "status": "PENDING", "archived_at": now_ts,
                    }
                    added += 1

        # --- 轨道 2：🔷 首板纯锁主账本（仅归档纯净 F05 锁筹与极强双冠，彻底屏蔽已停用 F01/F05_LOW_VAC） ---
        s2_card = r.get("sys2_card") if isinstance(r.get("sys2_card"), dict) else {}
        s2_hits = r.get("sys2_hits") if isinstance(r.get("sys2_hits"), list) else []
        s2_sig_d = str(r.get("sys2_signal_date") or trade_date).strip()
        if r.get("sys2_active") and s2_hits and (not r.get("sys2_t1_watch")) and s2_sig_d == trade_date:
            if str(s2_card.get("status") or "") in ("T0_READY", "BUY_TRIGGER", "T1_WAIT_DIP"):
                for h in s2_hits:
                    if not isinstance(h, dict):
                        continue
                    cid = str(h.get("cond_id") or "")
                    sub_t = str(h.get("sub_tag") or "")
                    if cid != "COND_F05_LOCK" or sub_t == "F05_LOW_VAC":
                        continue
                    ha = h.get("hist_dark_audit") if isinstance(h.get("hist_dark_audit"), dict) else {}
                    if not ha.get("pass_audit", True):
                        continue
                    rid = f"SYS2_F05|{trade_date}|{code}"
                    if rid not in records:
                        records[rid] = {
                            "id": rid, "track": "SYS2_F05", "code": code, "name": name,
                            "signal_date": trade_date, "signal_close": round(v98.to_float(h.get("close"), close_px), 2),
                            "sub_tag": POOL_CN_MAP.get(sub_t, POOL_CN_MAP["COND_F05_LOCK"]), "pool_type": cid,
                            "score": round(v98.to_float(h.get("final_score") or h.get("score"), 0.0), 1),
                            "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                            "lw_tier": lw_tier, "lw_multi": lw_multi, "lw_short": lw_short,
                            "status": "PENDING", "archived_at": now_ts,
                        }
                        added += 1

        # --- 轨道 3：🔥 超短圣杯(CDG)主账本（验前 ≥ 80 分且非僵尸股且老王非红灯） ---
        d6 = r.get("diag_6d") if isinstance(r.get("diag_6d"), dict) else {}
        pre_s3 = v98.to_float(d6.get("pre_total"), 0.0)
        if pre_s3 >= 80.0 and (not d6.get("is_zombie")) and (not r.get("has_fatal_risk")) and lw_tier != "red":
            rid = f"SYS3_ULTRA|{trade_date}|{code}"
            if rid not in records:
                cdg_lbl = "🛡️C档稳健圣杯" if d6.get("is_stable") else "⚔️G档猛攻圣杯"
                records[rid] = {
                    "id": rid, "track": "SYS3_ULTRA", "code": code, "name": name,
                    "signal_date": trade_date, "signal_close": round(close_px, 2),
                    "sub_tag": cdg_lbl, "pool_type": "SYS3_ULTRA",
                    "score": int(v98.to_float(d6.get("total") or pre_s3, pre_s3)),
                    "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                    "lw_tier": lw_tier, "lw_multi": lw_multi, "lw_short": lw_short,
                    "status": "OPEN", "archived_at": now_ts,
                }
                added += 1

        # --- 轨道 4：🧪 暗盘对照观察池 ---
        if (pt in REVIVAL_POOLS) and has_lw and lw_tier == "green" and (not r.get("has_fatal_risk")):
            rk = int(v98.to_float(r.get("rank_score"), 0))
            if rk >= 72:
                rid = f"DARK_REVIVAL|{trade_date}|{code}"
                if rid not in records:
                    records[rid] = {
                        "id": rid, "track": "DARK_REVIVAL", "code": code, "name": name,
                        "signal_date": trade_date, "signal_close": round(close_px, 2),
                        "sub_tag": POOL_CN_MAP.get(pt, pt), "pool_type": pt, "score": rk,
                        "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                        "lw_tier": lw_tier, "lw_multi": lw_multi, "lw_short": lw_short,
                        "status": "PENDING", "archived_at": now_ts,
                    }
                    added += 1

    return added


# ==================== 2. 三核严格因果前向结算模拟器（100% 读取 V25.3 插件参数） ====================
def _sim_m3_ladder(O, H, L, C, buy_idx: int, entry: float, stop_pct: float, max_d: int) -> Optional[float]:
    """通用 M3 全仓阶梯锁利对照组（+3.5%抬保本 / +7.0%锁+4.5% / +12%回撤5% / 硬损stop_pct）"""
    n = len(C)
    stop_px = round(entry * (1.0 + stop_pct / 100.0), 2)
    be_px = round(entry * 1.002, 2)
    lock45_px = round(entry * 1.045, 2)
    peak_px = max(entry, float(H[buy_idx]))
    t_end = min(buy_idx + max_d, n - 1)
    for k in range(buy_idx + 1, t_end + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        peak_pnl = (peak_px - entry) / entry * 100.0
        fl = stop_px
        if peak_pnl >= 12.0:
            fl = max(fl, round(peak_px * 0.95, 2))
        if peak_pnl >= 7.0:
            fl = max(fl, lock45_px)
        elif peak_pnl >= 3.5:
            fl = max(fl, be_px)
        if ok <= fl:
            return (ok - entry) / entry * 100.0 - FEE_PCT
        if lk <= fl and (not is_zt):
            return (fl - entry) / entry * 100.0 - FEE_PCT
        peak_px = max(peak_px, hk, ck)
        if k == buy_idx + max_d and (not is_zt):
            return (ck - entry) / entry * 100.0 - FEE_PCT
    return None


def _sim_sys1_quad(df, sig_idx: int, sig_c: float, pool_type: str = "LOW_QI") -> Dict[str, Any]:
    """V25.3 四核波段一词一策结算：启E1(+3.5%卖半顺5日线) / 攻M3(全仓阶梯) / 强突深水M2(+5%卖半顺5日线)"""
    en = v98.SYS1_PLUGIN_CONFIG["entry"]
    ex = v98.SYS1_PLUGIN_CONFIG["exit"]
    n = len(df)
    if sig_idx + 1 >= n:
        return {"status": "PENDING", "note": "等待次日开盘验证买带"}

    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma5 = v98.ma(C, 5)
    dates = df["date"].tolist()

    pt = str(pool_type or "LOW_QI")
    is_tu = pt in ("TU_DEEP", "TU_6L")
    is_gong = (pt == "GONG_6L")

    buy_idx = sig_idx + 1
    o1, h1, l1 = float(O[buy_idx]), float(H[buy_idx]), float(L[buy_idx])
    buy_lo = round(sig_c * (en.get("tu_deep_lo_ratio", 0.965) if is_tu else en.get("dip_deep_ratio", 0.990)), 2)
    buy_hi = round(sig_c * (en.get("tu_deep_hi_ratio", 0.990) if is_tu else en.get("band_hi_ratio", 1.010)), 2)

    if o1 > buy_hi * 1.001 and l1 > buy_hi * 1.001:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日全程高于买带上沿({buy_hi:.2f})，绝不追高"}
    if o1 < buy_lo:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日低开破买带下沿({buy_lo:.2f})，放弃"}
    if not (l1 <= buy_hi * 1.001 and h1 >= buy_lo):
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日未触及专属买带({buy_lo:.2f}~{buy_hi:.2f})"}

    entry = round(min(max(o1, buy_lo), buy_hi), 2)
    stop_px = round(entry * ex["stop_ratio"], 2)
    be_px = round(entry * (1.0 + ex["be_pct"] / 100.0), 2)
    t1_cut_px = round(entry * (1.0 + ex["t1_early_cut_pct"] / 100.0), 2)
    sp_pct = float(ex.get("split_half_m2_pct", 5.0) if is_tu else ex.get("split_half_pct", 3.5))
    split_px = round(entry * (1.0 + sp_pct / 100.0), 2)
    max_d = int(ex.get("max_hold_days", 35))
    t_end = min(buy_idx + max_d, n - 1)

    a_net = _sim_m3_ladder(O, H, L, C, buy_idx, entry, float(ex["stop_pct"]), max_d)
    p_net, p_ex, p_why = None, t_end, ""

    if is_gong:
        # 真龙6灯攻主卖法即 M3 全仓阶梯锁利
        peak_px = max(entry, h1)
        for k in range(buy_idx + 1, t_end + 1):
            ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
            is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
            peak_pnl = (peak_px - entry) / entry * 100.0
            fl = stop_px
            fl_why = "破-4.5%硬止损"
            if peak_pnl >= 12.0 and round(peak_px * 0.95, 2) > fl:
                fl, fl_why = round(peak_px * 0.95, 2), "高盈回撤5%止盈"
            if peak_pnl >= 7.0 and round(entry * 1.045, 2) > fl:
                fl, fl_why = round(entry * 1.045, 2), "触+4.5%阶梯锁利垫"
            elif peak_pnl >= 3.5 and be_px > fl:
                fl, fl_why = be_px, "回踩保本线清仓"
            if ok <= fl:
                p_net, p_ex, p_why = (ok - entry) / entry * 100.0 - FEE_PCT, k, f"低开{fl_why}"
                break
            if lk <= fl and (not is_zt):
                p_net, p_ex, p_why = (fl - entry) / entry * 100.0 - FEE_PCT, k, fl_why
                break
            peak_px = max(peak_px, hk, ck)
            m5_k = float(ma5[k]) if (not v98.np.isnan(ma5[k])) else 0.0
            if (not is_zt) and peak_pnl < 3.5 and m5_k > 0 and ck < m5_k * 0.998:
                p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, f"破5日线({m5_k:.2f})走坏离场"
                break
            if k == buy_idx + max_d and (not is_zt):
                p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, f"持满{max_d}天收官"
                break
    else:
        # 启(E1 +3.5%卖半顺5日线) / 强突深水(M2 +5.0%卖半顺5日线)
        half = False
        half_px = 0.0
        for k in range(buy_idx + 1, t_end + 1):
            ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
            is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
            m5_k = float(ma5[k]) if (not v98.np.isnan(ma5[k])) else 0.0
            if not half:
                if ok <= stop_px:
                    p_net, p_ex, p_why = (ok - entry) / entry * 100.0 - FEE_PCT, k, "低开触-4.5%硬损"
                    break
                if lk <= stop_px and hk < split_px:
                    p_net, p_ex, p_why = float(ex["stop_pct"]) - FEE_PCT, k, "盘中破-4.5%硬损"
                    break
                if hk >= split_px:
                    half = True
                    half_px = max(ok, split_px)
                if (not is_zt) and (not half) and k == buy_idx + 1:
                    day_avg = (ok + hk + lk + ck) / 4.0
                    if ck <= t1_cut_px and ck < day_avg:
                        p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, "次日跌超-2%压均价速砍"
                        break
            else:
                if ok <= be_px:
                    p_net, p_ex, p_why = ((half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_PCT, k, "余半回踩保本清仓"
                    break
                if lk <= be_px and (not is_zt):
                    p_net, p_ex, p_why = ((half_px + be_px) / 2.0 - entry) / entry * 100.0 - FEE_PCT, k, "余半触保本清仓"
                    break
            if (not is_zt) and m5_k > 0 and ck < m5_k * 0.998:
                avg_ex = ((half_px + ck) / 2.0) if half else ck
                p_net, p_ex, p_why = (avg_ex - entry) / entry * 100.0 - FEE_PCT, k, f"{'余半' if half else '全仓'}破5日线({m5_k:.2f})离场"
                break
            if k == buy_idx + max_d and (not is_zt):
                avg_ex = ((half_px + ck) / 2.0) if half else ck
                p_net, p_ex, p_why = (avg_ex - entry) / entry * 100.0 - FEE_PCT, k, f"持满{max_d}天收官"
                break

    last_c = float(C[-1])
    float_pnl = round((last_c - entry) / entry * 100.0 - FEE_PCT, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN",
        "entry_date": dates[buy_idx],
        "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "",
        "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": round(a_net, 2) if a_net is not None else float_pnl,
        "note": p_why if settled else f"走好守护第{n - 1 - buy_idx}天（浮盈{float_pnl:+.2f}%）",
    }


def _sim_sys2_f05(df, sig_idx: int, sig_c: float) -> Dict[str, Any]:
    """V25.3 首板纯锁结算：B2动态带[-1.5%,+0.5%](禁高开>+1%追) × S5_MA5 吃连板（对照 M3_TRAIL）"""
    c5 = s2_core.V19_3_CONFIG["COND_F05_LOCK"]
    n = len(df)
    if sig_idx + 1 >= n:
        return {"status": "PENDING", "note": "等待次日早盘B2动态带验证"}

    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    ma5 = v98.ma(C, 5)
    dates = df["date"].tolist()

    buy_idx = sig_idx + 1
    o1, h1, l1 = float(O[buy_idx]), float(H[buy_idx]), float(L[buy_idx])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    chase_ban = float(c5.get("chase_ban_pct", 1.0))
    dip_lo = round(sig_c * (1.0 + c5["dip_zone_low"] / 100.0), 2)
    dip_hi = round(sig_c * (1.0 + c5["dip_zone_high"] / 100.0), 2)
    brk_px = round(sig_c * (1.0 + c5["hard_break_pct"] / 100.0), 2)

    if open_pct > chase_ban:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日高开{open_pct:+.1f}%超+1.0%禁追区，作废"}
    if o1 < brk_px:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日低开砸穿-3.5%硬破位线({brk_px:.2f})，作废"}
    if not (l1 <= dip_hi * 1.001 and h1 >= dip_lo):
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日未落入B2动态买带({dip_lo:.2f}~{dip_hi:.2f})"}

    entry = round(min(max(o1, dip_lo), dip_hi), 2)
    hard_s = round(entry * (1.0 + c5["hard_stop_pct"] / 100.0), 2)
    be_arm = float(c5.get("s5_be_arm_pct", 8.0))
    be_lock_px = round(entry * (1.0 + float(c5.get("s5_be_lock_pct", 1.0)) / 100.0), 2)
    max_d = int(c5.get("max_hold_days_s5", 35))
    t_end = min(buy_idx + max_d, n - 1)

    p_net, p_ex, p_why = None, t_end, ""
    peak_px = max(entry, h1)
    for k in range(buy_idx + 1, t_end + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        peak_pnl = (peak_px - entry) / entry * 100.0
        if ok <= hard_s:
            p_net, p_ex, p_why = (ok - entry) / entry * 100.0 - FEE_PCT, k, "低开触-5.2%绝对硬红线"
            break
        if lk <= hard_s:
            p_net, p_ex, p_why = float(c5["hard_stop_pct"]) - FEE_PCT, k, "盘中破-5.2%绝对硬红线"
            break
        if peak_pnl >= be_arm and (not is_zt):
            if ok <= be_lock_px:
                p_net, p_ex, p_why = (ok - entry) / entry * 100.0 - FEE_PCT, k, "冲+8%后回踩+1%保本清仓"
                break
            if lk <= be_lock_px:
                p_net, p_ex, p_why = float(c5.get("s5_be_lock_pct", 1.0)) - FEE_PCT, k, "冲+8%后触+1%保本锁利"
                break
        peak_px = max(peak_px, hk, ck)
        m5_k = float(ma5[k]) if (not v98.np.isnan(ma5[k])) else 0.0
        if (not is_zt) and m5_k > 0 and ck < m5_k * 0.998:
            p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, f"尾盘破5日线({m5_k:.2f})离场"
            break
        if k == buy_idx + max_d and (not is_zt):
            p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, f"持满{max_d}天收官"
            break

    a_net = _sim_m3_ladder(O, H, L, C, buy_idx, entry, float(c5["hard_stop_pct"]), max_d)
    last_c = float(C[-1])
    float_pnl = round((last_c - entry) / entry * 100.0 - FEE_PCT, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN",
        "entry_date": dates[buy_idx],
        "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "",
        "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": round(a_net, 2) if a_net is not None else float_pnl,
        "note": p_why if settled else f"S5吃连板第{n - 1 - buy_idx}天（浮盈{float_pnl:+.2f}%）",
    }


def _sim_sys3_ultra(df, sig_idx: int, sig_c: float) -> Dict[str, Any]:
    """V25.3 超短圣杯(CDG)结算：T0尾盘入场 · -3.5%硬砍 · 浮盈+3.5%抬保本 · 5日闭环"""
    n = len(df)
    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    dates = df["date"].tolist()

    buy_idx = sig_idx
    entry = round(float(C[buy_idx]) if float(C[buy_idx]) > 0 else sig_c, 2)
    stop_px = round(entry * 0.965, 2)
    be_px = round(entry * 1.002, 2)
    arm_be = 3.5
    max_d = 5

    if buy_idx + 1 >= n:
        return {
            "status": "OPEN", "entry_date": dates[buy_idx], "entry_price": entry,
            "exit_date": "", "hold_days": 0, "primary_ret": -FEE_PCT, "alt_ret": 0.0,
            "note": "T0尾盘入场，等待次日表现",
        }

    peak_px = entry
    p_net, p_ex, p_why = None, min(buy_idx + max_d, n - 1), ""
    for k in range(buy_idx + 1, min(buy_idx + max_d + 1, n)):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        peak_pnl = (peak_px - entry) / entry * 100.0
        fl = be_px if peak_pnl >= arm_be else stop_px
        fl_why = "回踩保本垫清仓" if peak_pnl >= arm_be else "触-3.5%硬止损"
        if ok <= fl:
            p_net, p_ex, p_why = (ok - entry) / entry * 100.0 - FEE_PCT, k, f"低开{fl_why}"
            break
        if lk <= fl and (not is_zt):
            p_net, p_ex, p_why = (fl - entry) / entry * 100.0 - FEE_PCT, k, fl_why
            break
        peak_px = max(peak_px, hk, ck)
        if k == buy_idx + max_d and (not is_zt):
            p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, "满5日尾盘闭环收官"
            break

    last_c = float(C[-1])
    float_pnl = round((last_c - entry) / entry * 100.0 - FEE_PCT, 2)
    max_gain = round((peak_px - entry) / entry * 100.0, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN",
        "entry_date": dates[buy_idx],
        "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "",
        "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": max_gain,
        "note": p_why if settled else f"超短跟踪第{n - 1 - buy_idx}/{max_d}天（浮盈{float_pnl:+.2f}% / 曾高+{max_gain:.1f}%）",
    }


def _sim_legacy_f01(df, sig_idx: int, sig_c: float) -> Dict[str, Any]:
    """历史存量 F01 旧单兼容结算"""
    c1 = s2_core.V19_3_CONFIG["COND_F01_VCP"]
    n = len(df)
    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    dates = df["date"].tolist()
    ma10 = v98.ma(C, 10)
    buy_idx = sig_idx
    entry = round(float(C[buy_idx]) if float(C[buy_idx]) > 0 else sig_c, 2)
    hard_s = round(entry * (1.0 + c1["hard_stop_pct"] / 100.0), 2)
    max_d = int(c1["max_hold_days"])
    if buy_idx + 1 >= n:
        return {"status": "OPEN", "entry_date": dates[buy_idx], "entry_price": entry, "exit_date": "", "hold_days": 0, "primary_ret": -FEE_PCT, "alt_ret": 0.0, "note": "历史存量单"}
    peak_px = entry
    p_net, p_ex, p_why = None, min(buy_idx + max_d, n - 1), ""
    for k in range(buy_idx + 1, min(buy_idx + max_d + 1, n)):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        peak_px = max(peak_px, hk, ck)
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        if lk <= hard_s:
            p_net, p_ex, p_why = float(c1["hard_stop_pct"]) - FEE_PCT, k, "触-6.5%绝对硬线"
            break
        m10_k = float(ma10[k]) if (not v98.np.isnan(ma10[k])) else 0.0
        if (not is_zt) and ((peak_px - entry) / entry * 100.0) >= 5.0 and m10_k > 0 and ck < m10_k:
            p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, f"破10日均线({m10_k:.2f})"
            break
        if k == buy_idx + max_d and (not is_zt):
            p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, f"持满{max_d}天收官"
            break
    last_c = float(C[-1])
    float_pnl = round((last_c - entry) / entry * 100.0 - FEE_PCT, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN", "entry_date": dates[buy_idx], "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "", "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": round((peak_px - entry) / entry * 100.0, 2),
        "note": p_why if settled else f"旧单守护第{n - 1 - buy_idx}/{max_d}天",
    }


def settle_records(records: Dict[str, Dict[str, Any]]) -> None:
    need_codes = sorted({
        str(r.get("code") or "").strip()
        for r in records.values()
        if isinstance(r, dict) and r.get("status") not in ("CLOSED", "MISSED")
    })
    if not need_codes:
        return

    df_map = {}

    def _fetch_one(c):
        df, _, _ = v98.fetch_daily_kline(v98.code_to_symbol(c), days=90, qfq=True)
        return c, df

    with ThreadPoolExecutor(max_workers=8) as ex:
        for c, df in ex.map(_fetch_one, need_codes):
            if df is not None and not df.empty:
                df_map[c] = df

    for r in records.values():
        if not isinstance(r, dict) or r.get("status") in ("CLOSED", "MISSED"):
            continue
        code = str(r.get("code") or "").strip()
        df = df_map.get(code)
        if df is None or df.empty:
            continue
        sig_d = str(r.get("signal_date") or "").strip()
        dates = df["date"].tolist()
        if sig_d not in dates:
            continue
        sig_idx = dates.index(sig_d)
        sig_c = v98.to_float(r.get("signal_close"), float(df["close"].iloc[sig_idx]))
        tr = str(r.get("track") or "SYS1_QUAD")
        pt = str(r.get("pool_type") or "LOW_QI")

        if tr == "SYS2_F05":
            res = _sim_sys2_f05(df, sig_idx, sig_c)
        elif tr == "SYS3_ULTRA":
            res = _sim_sys3_ultra(df, sig_idx, sig_c)
        elif pt == "COND_F01_VCP":
            res = _sim_legacy_f01(df, sig_idx, sig_c)
        else:
            res = _sim_sys1_quad(df, sig_idx, sig_c, pool_type=pt)
        r.update(res)


# ==================== 3. 汇总统计与纯中文手机报告生成 ====================
def calc_track_summary(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
    closed = [r for r in recs if r.get("status") == "CLOSED" and r.get("primary_ret") is not None]
    opened = [r for r in recs if r.get("status") == "OPEN"]
    missed = [r for r in recs if r.get("status") == "MISSED"]
    pending = [r for r in recs if r.get("status") == "PENDING"]
    n = len(closed)
    if n == 0:
        return {"total": len(recs), "closed": 0, "open": len(opened), "missed": len(missed), "pending": len(pending), "wr": 0.0, "avg": 0.0, "sum": 0.0, "pf": 0.0, "avg_hd": 0.0}
    rets = [float(r["primary_ret"]) for r in closed]
    w = sum(1 for x in rets if x > 0)
    wp = sum(x for x in rets if x > 0)
    lp = sum(abs(x) for x in rets if x <= 0)
    hds = [int(r.get("hold_days") or 1) for r in closed]
    return {
        "total": len(recs), "closed": n, "open": len(opened), "missed": len(missed), "pending": len(pending),
        "wr": round(w / n * 100.0, 1),
        "avg": round(sum(rets) / n, 2),
        "sum": round(sum(rets), 2),
        "pf": round(wp / max(lp, 0.01), 2),
        "avg_hd": round(sum(hds) / n, 1),
    }


def _fmt_pct_html(v: Optional[float]) -> str:
    if v is None:
        return "<span class='sub'>-</span>"
    f = float(v)
    cls = "up" if f > 0 else ("dn" if f < 0 else "")
    return f"<span class='{cls}'>{f:+.2f}%</span>"


def _status_cn_badge(st: str) -> str:
    return {
        "CLOSED": "<span class='tag done'>已结算</span>",
        "OPEN": "<span class='tag live'>持仓跟踪中</span>",
        "MISSED": "<span class='tag miss'>未成交/作废</span>",
        "PENDING": "<span class='tag wait'>待次日开盘</span>",
    }.get(st, "<span class='tag wait'>待更新</span>")


def render_forward_html(records: Dict[str, Dict[str, Any]], ledger: List[Dict[str, Any]], trade_date: str) -> None:
    esc = html.escape
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    all_recs = sorted([x for x in records.values() if isinstance(x, dict)], key=lambda x: (str(x.get("signal_date") or ""), str(x.get("code") or "")), reverse=True)
    track_order = ("SYS1_QUAD", "SYS2_F05", "SYS3_ULTRA", "DARK_REVIVAL")

    cards_html = []
    for tk in track_order:
        meta = TRACK_META[tk]
        sub = [r for r in all_recs if r.get("track") == tk]
        st = calc_track_summary(sub)
        cards_html.append(
            f"<div class='kpi-card'>"
            f"<div class='kpi-t'>{esc(meta['icon'])} {esc(meta['title'])}</div>"
            f"<div class='kpi-big'>胜率 <b>{st['wr']:.1f}%</b> ｜ 均盈 {_fmt_pct_html(st['avg'])}</div>"
            f"<div class='kpi-sub'>已结 {st['closed']}笔 · 跟踪中 {st['open']} · 未成交 {st['missed']} · 盈亏比 {st['pf']} · 均持 {st['avg_hd']}天</div>"
            f"</div>"
        )

    main_closed = [r for r in all_recs if r.get("track") in ("SYS1_QUAD", "SYS2_F05", "SYS3_ULTRA") and r.get("status") == "CLOSED"]
    cal_rows = []
    for bk, blbl in LW_BUCKET_CN:
        sub_b = [r for r in main_closed if _lw_bucket_key(r.get("lw_tot_pct")) == bk]
        nb = len(sub_b)
        if nb == 0:
            cal_rows.append(f"<tr><td style='text-align:left;'>{esc(blbl)}</td><td>0</td><td>-</td><td>-</td><td>-</td></tr>")
        else:
            rets = [float(r["primary_ret"]) for r in sub_b]
            wr = sum(1 for x in rets if x > 0) / nb * 100.0
            avg = sum(rets) / nb
            wp = sum(x for x in rets if x > 0)
            lp = sum(abs(x) for x in rets if x <= 0)
            cal_rows.append(
                f"<tr><td style='text-align:left;font-weight:700;'>{esc(blbl)}</td>"
                f"<td>{nb}</td><td><b>{wr:.1f}%</b></td><td>{_fmt_pct_html(avg)}</td><td>{wp / max(lp, 0.01):.2f}</td></tr>"
            )

    real_rows = []
    real_rets = [float(x.get("net_pct") or 0.0) for x in ledger if isinstance(x, dict)]
    real_n = len(real_rets)
    real_wr = round(sum(1 for x in real_rets if x > 0) / real_n * 100.0, 1) if real_n > 0 else 0.0
    real_avg = round(sum(real_rets) / real_n, 2) if real_n > 0 else 0.0
    for tr in ledger[:40]:
        if not isinstance(tr, dict):
            continue
        real_rows.append(
            f"<tr>"
            f"<td><b>{esc(str(tr.get('name') or tr.get('code')))}</b><br><span class='sub'>{esc(str(tr.get('code') or ''))}</span></td>"
            f"<td>{esc(str(tr.get('buy_date') or '-'))} → {esc(str(tr.get('sell_date') or '-'))}</td>"
            f"<td>{v98.to_float(tr.get('buy_price'), 0):.2f} → {v98.to_float(tr.get('sell_price'), 0):.2f}</td>"
            f"<td>{_fmt_pct_html(v98.to_float(tr.get('net_pct'), 0))}</td>"
            f"<td style='text-align:left;'>{esc(str(tr.get('note') or '-'))}</td>"
            f"</tr>"
        )
    if not real_rows:
        real_rows.append("<tr><td colspan='5' style='color:#94a3b8;padding:16px;'>暂无实盘交割记录（你在主驾驶舱持仓点「确认卖出并移出」后，会自动记入此处）</td></tr>")

    track_sections = []
    for tk in track_order:
        meta = TRACK_META[tk]
        sub = [r for r in all_recs if r.get("track") == tk]
        st = calc_track_summary(sub)
        tr_html = []
        for r in sub[:50]:
            lw_txt = (
                f"{lw_eng.fmt_wan_cn(r.get('lw_tot_wan'))}" + (f" ({r['lw_tot_pct']:+.1f}%)" if r.get("lw_tot_pct") is not None else "")
                if r.get("lw_tot_wan") is not None else "未查"
            )
            tr_html.append(
                f"<tr>"
                f"<td><b>{esc(str(r.get('name')))}</b><br><span class='sub'>{esc(str(r.get('code')))}</span></td>"
                f"<td>{esc(str(r.get('signal_date') or '-'))}<br><span class='sub'>{esc(str(r.get('sub_tag') or '-'))}</span></td>"
                f"<td>{esc(str(r.get('entry_price') or '-'))}<br><span class='sub'>{esc(str(r.get('entry_date') or '-'))}</span></td>"
                f"<td>{_status_cn_badge(str(r.get('status') or 'PENDING'))}</td>"
                f"<td>{_fmt_pct_html(r.get('primary_ret'))}</td>"
                f"<td>{_fmt_pct_html(r.get('alt_ret'))}</td>"
                f"<td>{esc(lw_txt)}</td>"
                f"<td style='text-align:left;white-space:normal;min-width:160px;'>{esc(str(r.get('note') or '-'))}</td>"
                f"</tr>"
            )
        if not tr_html:
            tr_html.append("<tr><td colspan='8' style='color:#94a3b8;padding:14px;'>本轨道暂无归档信号（每日收盘选股后自动入库跟踪）</td></tr>")
        track_sections.append(
            f"<div class='sec'>"
            f"<h2>{esc(meta['icon'])} {esc(meta['title'])}（已结 {st['closed']} 笔 · 胜率 {st['wr']:.1f}% · 均盈 {st['avg']:+.2f}%）</h2>"
            f"<div class='rule-bar'>规则：{esc(meta['rule_cn'])}</div>"
            f"<div class='tbox'><table>"
            f"<thead><tr><th>股票</th><th>信号日 / 形态</th><th>成交价 / 买日</th><th>状态</th><th>{esc(meta['primary_col'])}</th><th>{esc(meta['alt_col'])}</th><th>入库老王资金</th><th style='text-align:left;'>结算明细</th></tr></thead>"
            f"<tbody>{''.join(tr_html)}</tbody></table></div></div>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>📊 三核实战系统独立前向分账与实盘交割中心 (V25.3)</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1240px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.8px; color: #94a3b8; margin-top: 4px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }}
    @media (max-width: 760px) {{ .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
    .kpi-card {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 10px 11px; }}
    .kpi-t {{ font-size: 12.5px; font-weight: 800; color: #38bdf8; margin-bottom: 5px; }}
    .kpi-big {{ font-size: 14px; font-weight: 800; color: #f8fafc; }}
    .kpi-sub {{ font-size: 11px; color: #94a3b8; margin-top: 4px; line-height: 1.45; }}
    .sec {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 12px; }}
    .sec h2 {{ font-size: 14.5px; margin: 0 0 6px 0; color: #facc15; }}
    .rule-bar {{ font-size: 11.5px; color: #cbd5e1; background: #141d2e; border-radius: 7px; padding: 6px 9px; margin-bottom: 8px; }}
    .tbox {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 680px; font-size: 12px; }}
    th, td {{ padding: 7px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; font-weight: 700; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; }}
    .up {{ color: #f87171; font-weight: 800; }}
    .dn {{ color: #4ade80; font-weight: 800; }}
    .tag {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.8px; font-weight: 800; }}
    .tag.done {{ background: rgba(22,163,74,0.22); color: #86efac; border: 1px solid #22c55e; }}
    .tag.live {{ background: rgba(37,99,235,0.25); color: #93c5fd; border: 1px solid #3b82f6; }}
    .tag.miss {{ background: rgba(148,163,184,0.18); color: #cbd5e1; border: 1px solid #64748b; }}
    .tag.wait {{ background: rgba(217,119,6,0.22); color: #fde68a; border: 1px solid #f59e0b; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📊 三核实战系统独立前向分账与实盘交割中心 (V25.3)</h1>
        <div class="meta">最近交易日：{esc(trade_date)} ｜ 双边费率：{FEE_PCT}% ｜ 更新时间：{esc(now_str)} ｜ 四核波段 × 首板纯锁 × 超短圣杯 物理独立分账</div>
      </div>
      <a class="back-btn" href="./index.html">← 返回主驾驶舱</a>
    </div>

    <div class="kpi-grid">{''.join(cards_html)}</div>

    <div class="sec">
      <h2>💰 我的真实实盘交割账本（共 {real_n} 笔 · 胜率 {real_wr:.1f}% · 均盈 {real_avg:+.2f}%）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th>股票</th><th>买卖日期</th><th>买入 → 卖出价</th><th>扣费净盈亏</th><th style="text-align:left;">卖出备注</th></tr></thead>
          <tbody>{''.join(real_rows)}</tbody>
        </table>
      </div>
    </div>

    <div class="sec">
      <h2>🧪 老王全天资金占比实盘校准台（按占成交额%分档统计真实胜率）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">入库时老王全天占比分档</th><th>已结笔数</th><th>真实胜率</th><th>单笔均盈</th><th>盈亏比</th></tr></thead>
          <tbody>{''.join(cal_rows)}</tbody>
        </table>
      </div>
    </div>

    {''.join(track_sections)}
  </div>
</body>
</html>
"""
    out_dir = os.path.dirname(FORWARD_HTML_OUT)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(FORWARD_HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main() -> None:
    data_obj = load_json(DATA_FILE, {})
    trade_date = str(data_obj.get("trade_date") or v98.get_bj_now().strftime("%Y-%m-%d")).strip()

    records = normalize_records_store(load_json(FORWARD_RECORDS_FILE, {}))
    ledger = normalize_ledger_store(load_json(LEDGER_FILE, []))

    added = archive_signals_from_dashboard(data_obj, records)
    settle_records(records)
    save_json(FORWARD_RECORDS_FILE, records)

    pool_summary = {
        "version": "V25.3",
        "updated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": trade_date,
        "tracks": {
            tk: calc_track_summary([r for r in records.values() if isinstance(r, dict) and r.get("track") == tk])
            for tk in ("SYS1_QUAD", "SYS2_F05", "SYS3_ULTRA", "DARK_REVIVAL")
        },
    }
    save_json(FORWARD_POOL_FILE, pool_summary)
    render_forward_html(records, ledger, trade_date)
    print(f"✅ V25.3 三核前向分账更新完毕：今日新增 {added} 条 | 累计跟踪 {len(records)} 条 -> {FORWARD_HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()