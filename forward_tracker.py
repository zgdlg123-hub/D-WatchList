"""
forward_tracker.py — V26.2 三核实战系统独立前向分账与明暗盘校准台
================================================================================
100% 同步 V26.2 全矩阵 6 年实测口径（已彻底删除废弃 F01 / GONG_6L / XI_4L / BOX_BREAK 逻辑）：
1) 三大独立主账本 + 我的真实实盘交割账本（物理分账，谁真赚钱一目了然）：
   - 🏆 四核波段主账本（1~4级：低灯/底转启 · 正交启 · 强突深水 · 封神纯启）：
     09:25 开-3.5%~-0.8%直买 / 否则挂-1.2%(>+1.5%弃) · 硬损-3.5% · +5.0%高抛 · 4日闭环
   - 🔷 首板纯锁主账本（1~3级）：
     09:25 挂-2.0%(>+1.0%或<-3.5%弃) · 硬损-3.5% · +3.5%抬保本+0.3% · 4~5日撑压闭环
   - 🔥 超短圣杯主账本（1~3级 · 80~83甜蜜分优先）：
     09:25 开-3.5%~-0.5%直买 / 否则挂-1.5%(>+0.5%弃) · 主卖法隔夜落袋(破-3.5%硬砍) / 对照4日撑压
   - 💰 我的实盘交割账本：同步汇总 trade_ledger.json 真实每笔交割明细
2) 明暗盘资金占比实盘校准台：按全天占比分档统计真实胜率与盈亏比。
3) 生成纯中文手机端报告 docs/forward.html（全站统一术语，零历史杂词）。
"""

from __future__ import annotations

import html
import json
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

import core_v98 as v98
import laowang_engine as lw_eng
try:
    import sys2_core as s2_core
except ImportError:
    import v19_3_core_strategy as s2_core

DATA_FILE = "docs/data.json"
FORWARD_POOL_FILE = "forward_pool.json"
FORWARD_RECORDS_FILE = "forward_records.json"
LEDGER_FILE = "trade_ledger.json"
FORWARD_HTML_OUT = "docs/forward.html"

FEE_PCT = 0.20  # 实盘双边费率 0.20%
CORE_POOLS = ("LOW_QI", "DI_TO_QI", "ORTHO_QI", "TU_DEEP", "TU_6L", "PRIME_QI")

TRACK_META = {
    "SYS1_QUAD": {
        "icon": "🏆",
        "title": "四核波段主账本（1~4级）",
        "rule_cn": "09:25开-3.5%~-0.8%直买/否则挂-1.2%(>+1.5%弃·避周五) · 硬损-3.5% · +5.0%高抛 · 4日闭环",
        "primary_col": "主卖法(+5%高抛·4日)",
        "alt_col": "对照(4日撑压)",
    },
    "SYS2_F05": {
        "icon": "🔷",
        "title": "首板纯锁主账本（1~3级·轻仓20%）",
        "rule_cn": "09:25挂-2.0%(>+1.0%或<-3.5%弃·避周一) · 硬损-3.5% · +3.5%抬保本 · 5日闭环",
        "primary_col": "主卖法(4~5日撑压)",
        "alt_col": "对照(5日均线)",
    },
    "SYS3_ULTRA": {
        "icon": "🔥",
        "title": "超短圣杯主账本（1~3级）",
        "rule_cn": "09:25开-3.5%~-0.5%直买/否则挂-1.5%(>+0.5%弃·周四五最赚) · 隔夜落袋(破-3.5%硬砍) / 4日撑压",
        "primary_col": "主卖法(隔夜落袋)",
        "alt_col": "对照(4日撑压)",
    },
}

POOL_CN_MAP = {
    "LOW_QI": "🥇四核1级·低灯启",
    "DI_TO_QI": "🥇四核1级·底转启",
    "ORTHO_QI": "🥈四核2级·正交启",
    "TU_DEEP": "🥉四核3级·强突深水",
    "TU_6L": "🥉四核3级·强突深水",
    "PRIME_QI": "🏅四核4级·封神纯启",
    "COND_F05_LOCK": "🔷首板纯锁·F05",
    "SYS3_ULTRA": "🔥超短圣杯",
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
        tr = str(rec.get("track") or "")
        if tr not in TRACK_META:
            pt = str(rec.get("pool_type") or rec.get("cond_id") or "")
            if pt == "COND_F05_LOCK":
                tr = "SYS2_F05"
            elif pt == "SYS3_ULTRA":
                tr = "SYS3_ULTRA"
            elif pt in CORE_POOLS:
                tr = "SYS1_QUAD"
            else:
                return
        rec["track"] = tr
        rid = str(rec.get("id") or k_hint or f"{tr}|{sig_d}|{code}").strip()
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
            if k not in ("records", "items", "rows") and isinstance(v, dict):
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
    ("G_STRONG", "🔥 暗盘强吸筹（全天占比 ≥ +2.0%）"),
    ("G_MILD", "🟢 明暗盘温和承接（0% ~ +2.0%）"),
    ("Y_WASH", "🟡 正常洗盘分歧（-3.0% ~ 0%）"),
    ("R_OUT", "🔴 异常重度出逃（< -3.0%）"),
    ("NA", "⚪ 未刷明暗盘（纯形态入库）"),
]


# ==================== 1. 三核独立自动归档 ====================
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
        close_px = v98.to_float(r.get("price") or r.get("tech_close"), 0.0)
        if (not code) or close_px <= 0:
            continue
        if isinstance(r.get("black_swan"), dict) and r["black_swan"].get("hit"):
            continue

        mp_w = lw_eng.parse_wan(r.get("lw_mingpan"))
        ap_w = lw_eng.parse_wan(r.get("lw_anpan"))
        has_lw = (mp_w is not None) or (ap_w is not None)
        tot_w = round(float(mp_w or 0.0) + float(ap_w or 0.0), 2) if has_lw else None
        raw_amt = v98.to_float(r.get("raw_amt_wan") or r.get("amt_wan"), 0.0)
        lw_tot_pct = round(tot_w / raw_amt * 100.0, 2) if (tot_w is not None and raw_amt > 0) else None
        lw3 = r.get("lw_3layer") if isinstance(r.get("lw_3layer"), dict) else {}
        lw_tier = str(lw3.get("tier") or ("none" if not has_lw else "green"))
        pmeta = r.get("priority_meta") if isinstance(r.get("priority_meta"), dict) else {}

        # 1) 🏆 四核波段（1~4级）
        s1_card = r.get("sys1_card") if isinstance(r.get("sys1_card"), dict) else {}
        pt = str(r.get("pool_type") or "")
        if r.get("sys1_active") and pt in CORE_POOLS and (not r.get("is_t1_dip_watch")):
            if str(s1_card.get("status") or "") in ("T0_READY", "BUY_TRIGGER", "T1_WAIT_DIP", "WAIT_LW"):
                rid = f"SYS1_QUAD|{trade_date}|{code}"
                if rid not in records:
                    p1_lbl = (pmeta.get("s1") or {}).get("badge") or POOL_CN_MAP.get(pt, pt)
                    records[rid] = {
                        "id": rid, "track": "SYS1_QUAD", "code": code, "name": name,
                        "signal_date": trade_date, "signal_close": round(close_px, 2),
                        "sub_tag": p1_lbl, "pool_type": pt,
                        "score": int(v98.to_float(r.get("rank_score") or s1_card.get("rank_score"), 0)),
                        "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                        "lw_tier": lw_tier, "status": "PENDING", "archived_at": now_ts,
                    }
                    added += 1

        # 2) 🔷 首板纯锁（1~3级）
        s2_card = r.get("sys2_card") if isinstance(r.get("sys2_card"), dict) else {}
        s2_hits = r.get("sys2_hits") if isinstance(r.get("sys2_hits"), list) else []
        s2_sig_d = str(r.get("sys2_signal_date") or trade_date).strip()
        if r.get("sys2_active") and s2_hits and (not r.get("sys2_t1_watch")) and s2_sig_d == trade_date:
            if str(s2_card.get("status") or "") in ("T0_READY", "BUY_TRIGGER", "T1_WAIT_DIP", "WAIT_LW"):
                h0 = s2_hits[0] if isinstance(s2_hits[0], dict) else {}
                rid = f"SYS2_F05|{trade_date}|{code}"
                if rid not in records:
                    p2_lbl = (pmeta.get("s2") or {}).get("badge") or POOL_CN_MAP["COND_F05_LOCK"]
                    records[rid] = {
                        "id": rid, "track": "SYS2_F05", "code": code, "name": name,
                        "signal_date": trade_date, "signal_close": round(v98.to_float(h0.get("close"), close_px), 2),
                        "sub_tag": p2_lbl, "pool_type": "COND_F05_LOCK",
                        "score": round(v98.to_float(h0.get("final_score") or h0.get("score") or s2_card.get("score"), 0.0), 1),
                        "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                        "lw_tier": lw_tier, "status": "PENDING", "archived_at": now_ts,
                    }
                    added += 1

        # 3) 🔥 超短圣杯（1~3级 · 次日09:25挂-1.5%低吸，严禁T0尾盘抢买）
        d6 = r.get("diag_6d") if isinstance(r.get("diag_6d"), dict) else {}
        pre_s3 = v98.to_float(d6.get("pre_total"), 0.0)
        if pre_s3 >= 80.0 and (not d6.get("is_zombie")) and (not r.get("is_loss")) and (not r.get("has_fatal_risk")) and lw_tier != "red":
            rid = f"SYS3_ULTRA|{trade_date}|{code}"
            if rid not in records:
                p3_lbl = (pmeta.get("s3") or {}).get("badge") or ("🥇圣杯1级·最强" if d6.get("is_stable") else "🥈圣杯2级·次强")
                records[rid] = {
                    "id": rid, "track": "SYS3_ULTRA", "code": code, "name": name,
                    "signal_date": trade_date, "signal_close": round(close_px, 2),
                    "sub_tag": p3_lbl, "pool_type": "SYS3_ULTRA",
                    "score": int(v98.to_float(d6.get("total") or pre_s3, pre_s3)),
                    "lw_mp_wan": mp_w, "lw_ap_wan": ap_w, "lw_tot_wan": tot_w, "lw_tot_pct": lw_tot_pct,
                    "lw_tier": lw_tier, "status": "PENDING", "archived_at": now_ts,
                }
                added += 1

    return added


# ==================== 2. V26.2 严格因果前向结算引擎 ====================
def _sim_supres_exit(O, H, L, C, buy_idx: int, entry: float, stop_pct: float, be_arm: float, max_d: int, tp_pct: Optional[float] = None):
    n = len(C)
    stop_px = round(entry * (1.0 + stop_pct / 100.0), 2)
    be_px = round(entry * 1.003, 2)
    tp_px = round(entry * (1.0 + tp_pct / 100.0), 2) if tp_pct is not None else None
    peak_px = max(entry, float(H[buy_idx]))
    t_end = min(buy_idx + max_d, n - 1)
    for k in range(buy_idx + 1, t_end + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        peak_pnl = (peak_px - entry) / entry * 100.0
        fl = be_px if peak_pnl >= be_arm else stop_px
        fl_why = "回踩保本垫清仓" if peak_pnl >= be_arm else f"破{stop_pct:g}%硬止损"
        if ok <= fl:
            return (ok - entry) / entry * 100.0 - FEE_PCT, k, f"低开{fl_why}"
        if lk <= fl and (not is_zt):
            return (fl - entry) / entry * 100.0 - FEE_PCT, k, fl_why
        if tp_px is not None and hk >= tp_px and (not is_zt):
            ex_px = max(ok, tp_px)
            return (ex_px - entry) / entry * 100.0 - FEE_PCT, k, f"冲破+{tp_pct:g}%高抛落袋"
        peak_px = max(peak_px, hk, ck)
        if k == buy_idx + max_d and (not is_zt):
            return (ck - entry) / entry * 100.0 - FEE_PCT, k, f"持满{max_d}日闭环收官"
    return None, t_end, ""


def _sim_sys1_quad_v262(df, sig_idx: int, sig_c: float) -> Dict[str, Any]:
    """V26.2 四核波段：09:25开-3.5%~-0.8%直买 / 否则挂-1.2%(>+1.5%弃) · 硬损-3.5% · +5.0%高抛 · 4日闭环"""
    n = len(df)
    if sig_idx + 1 >= n:
        return {"status": "PENDING", "note": "等待次日09:25挂-1.2%低吸验证"}
    O, H, L, C = [df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")]
    dates = df["date"].tolist()
    buy_idx = sig_idx + 1
    o1, l1 = float(O[buy_idx]), float(L[buy_idx])
    op_pct = (o1 - sig_c) / sig_c * 100.0
    if op_pct < -3.5 or op_pct > 1.5:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日开盘{op_pct:+.1f}%超出[-3.5%,+1.5%]放弃"}
    lim_px = round(sig_c * 0.988, 2)
    if op_pct <= -0.8:
        entry = round(o1, 2)
    elif l1 <= lim_px:
        entry = lim_px
    else:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日未触及-1.2%挂单位({lim_px:.2f})"}

    p_net, p_ex, p_why = _sim_supres_exit(O, H, L, C, buy_idx, entry, stop_pct=-3.5, be_arm=3.0, max_d=4, tp_pct=5.0)
    a_net, _, _ = _sim_supres_exit(O, H, L, C, buy_idx, entry, stop_pct=-3.0, be_arm=3.0, max_d=4, tp_pct=None)
    float_pnl = round((float(C[-1]) - entry) / entry * 100.0 - FEE_PCT, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN",
        "entry_date": dates[buy_idx], "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "",
        "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": round(a_net, 2) if a_net is not None else float_pnl,
        "note": p_why if settled else f"四核守护第{n - 1 - buy_idx}/4天（浮盈{float_pnl:+.2f}%）",
    }


def _sim_sys2_f05_v262(df, sig_idx: int, sig_c: float) -> Dict[str, Any]:
    """V26.2 首板纯锁：09:25挂-2.0%(>+1.0%或<-3.5%弃) · 硬损-3.5% · +3.5%抬保本 · 5日闭环"""
    n = len(df)
    if sig_idx + 1 >= n:
        return {"status": "PENDING", "note": "等待次日09:25挂-2.0%低吸验证"}
    O, H, L, C = [df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")]
    ma5 = v98.ma(C, 5)
    dates = df["date"].tolist()
    buy_idx = sig_idx + 1
    o1, l1 = float(O[buy_idx]), float(L[buy_idx])
    op_pct = (o1 - sig_c) / sig_c * 100.0
    if op_pct > 1.0 or op_pct < -3.5:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日开盘{op_pct:+.1f}%超出[-3.5%,+1.0%]作废"}
    lim_px = round(sig_c * 0.980, 2)
    if o1 <= lim_px:
        entry = round(o1, 2)
    elif l1 <= lim_px:
        entry = lim_px
    else:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日未触及-2.0%挂单位({lim_px:.2f})"}

    p_net, p_ex, p_why = _sim_supres_exit(O, H, L, C, buy_idx, entry, stop_pct=-3.5, be_arm=3.5, max_d=5, tp_pct=None)
    # 对照：破5日线/硬损-3.5%
    a_net = None
    stop35 = round(entry * 0.965, 2)
    for k in range(buy_idx + 1, min(buy_idx + 15, n)):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        if ok <= stop35:
            a_net = (ok - entry) / entry * 100.0 - FEE_PCT; break
        if lk <= stop35 and (not is_zt):
            a_net = -3.5 - FEE_PCT; break
        m5k = float(ma5[k]) if (not v98.np.isnan(ma5[k])) else 0.0
        if (not is_zt) and m5k > 0 and ck < m5k * 0.998:
            a_net = (ck - entry) / entry * 100.0 - FEE_PCT; break

    float_pnl = round((float(C[-1]) - entry) / entry * 100.0 - FEE_PCT, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN",
        "entry_date": dates[buy_idx], "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "",
        "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": round(a_net, 2) if a_net is not None else float_pnl,
        "note": p_why if settled else f"首板撑压第{n - 1 - buy_idx}/5天（浮盈{float_pnl:+.2f}%）",
    }


def _sim_sys3_ultra_v262(df, sig_idx: int, sig_c: float) -> Dict[str, Any]:
    """V26.2 超短圣杯：次日09:25开-3.5%~-0.5%直买 / 否则挂-1.5%(>+0.5%弃) · 主卖法隔夜落袋(破-3.5%硬砍) / 对照4日撑压"""
    n = len(df)
    if sig_idx + 1 >= n:
        return {"status": "PENDING", "note": "等待次日09:25挂-1.5%低吸验证"}
    O, H, L, C = [df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")]
    dates = df["date"].tolist()
    buy_idx = sig_idx + 1
    o1, l1 = float(O[buy_idx]), float(L[buy_idx])
    op_pct = (o1 - sig_c) / sig_c * 100.0
    if op_pct < -3.5 or op_pct > 0.5:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日开盘{op_pct:+.1f}%超出[-3.5%,+0.5%]放弃"}
    lim_px = round(sig_c * 0.985, 2)
    if op_pct <= -0.5:
        entry = round(o1, 2)
    elif l1 <= lim_px:
        entry = lim_px
    else:
        return {"status": "MISSED", "entry_date": dates[buy_idx], "note": f"次日未触及-1.5%挂单位({lim_px:.2f})"}

    # 主卖法：买后次日收盘隔夜落袋（破-3.5%硬砍，涨停豁免）
    p_net, p_ex, p_why = None, min(buy_idx + 1, n - 1), ""
    stop35 = round(entry * 0.965, 2)
    for k in range(buy_idx + 1, min(buy_idx + 6, n)):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        is_zt = _is_zt_bar(ok, hk, lk, ck, float(C[k - 1]))
        if ok <= stop35:
            p_net, p_ex, p_why = (ok - entry) / entry * 100.0 - FEE_PCT, k, "低开触-3.5%硬砍"; break
        if lk <= stop35 and (not is_zt):
            p_net, p_ex, p_why = -3.5 - FEE_PCT, k, "盘中破-3.5%硬砍"; break
        if not is_zt:
            p_net, p_ex, p_why = (ck - entry) / entry * 100.0 - FEE_PCT, k, "次日收盘隔夜落袋"; break

    a_net, _, _ = _sim_supres_exit(O, H, L, C, buy_idx, entry, stop_pct=-3.0, be_arm=3.0, max_d=4, tp_pct=None)
    float_pnl = round((float(C[-1]) - entry) / entry * 100.0 - FEE_PCT, 2)
    settled = (p_net is not None)
    return {
        "status": "CLOSED" if settled else "OPEN",
        "entry_date": dates[buy_idx], "entry_price": entry,
        "exit_date": dates[p_ex] if settled else "",
        "hold_days": int((p_ex if settled else (n - 1)) - buy_idx),
        "primary_ret": round(p_net, 2) if settled else float_pnl,
        "alt_ret": round(a_net, 2) if a_net is not None else float_pnl,
        "note": p_why if settled else f"圣杯隔夜跟踪中（浮盈{float_pnl:+.2f}%）",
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
        if tr == "SYS2_F05":
            res = _sim_sys2_f05_v262(df, sig_idx, sig_c)
        elif tr == "SYS3_ULTRA":
            res = _sim_sys3_ultra_v262(df, sig_idx, sig_c)
        else:
            res = _sim_sys1_quad_v262(df, sig_idx, sig_c)
        r.update(res)


# ==================== 3. 汇总统计与手机端前向分账报告 ====================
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
        "wr": round(w / n * 100.0, 1), "avg": round(sum(rets) / n, 2),
        "sum": round(sum(rets), 2), "pf": round(wp / max(lp, 0.01), 2),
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
        "PENDING": "<span class='tag wait'>待次日09:25</span>",
    }.get(st, "<span class='tag wait'>待更新</span>")


def render_forward_html(records: Dict[str, Dict[str, Any]], ledger: List[Dict[str, Any]], trade_date: str) -> None:
    esc = html.escape
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    all_recs = sorted([x for x in records.values() if isinstance(x, dict)], key=lambda x: (str(x.get("signal_date") or ""), str(x.get("code") or "")), reverse=True)
    track_order = ("SYS3_ULTRA", "SYS1_QUAD", "SYS2_F05")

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

    main_closed = [r for r in all_recs if r.get("track") in track_order and r.get("status") == "CLOSED"]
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
                if r.get("lw_tot_wan") is not None else "未刷"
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
            f"<thead><tr><th>股票</th><th>信号日 / 级别</th><th>成交价 / 买日</th><th>状态</th><th>{esc(meta['primary_col'])}</th><th>{esc(meta['alt_col'])}</th><th>入库明暗盘资金</th><th style='text-align:left;'>结算明细</th></tr></thead>"
            f"<tbody>{''.join(tr_html)}</tbody></table></div></div>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>📊 三核实战系统独立前向分账与实盘交割中心 (V26.2)</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1240px; margin: 0 auto; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0; color: #facc15; }}
    .back-btn {{ background: #1e293b; color: #bae6fd; border: 1px solid #38bdf8; border-radius: 8px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; text-decoration: none; }}
    .meta {{ font-size: 11.8px; color: #94a3b8; margin-top: 4px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 12px; }}
    @media (max-width: 760px) {{ .kpi-grid {{ grid-template-columns: 1fr; }} }}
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
        <h1>📊 三核实战系统独立前向分账与实盘交割中心 (V26.2)</h1>
        <div class="meta">最近交易日：{esc(trade_date)} ｜ 双边费率：{FEE_PCT}% ｜ 更新时间：{esc(now_str)} ｜ 超短圣杯 × 四核波段 × 首板纯锁 物理独立分账</div>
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
      <h2>🧪 明暗盘资金占比实盘校准台（按占成交额%分档统计真实胜率）</h2>
      <div class="tbox">
        <table>
          <thead><tr><th style="text-align:left;">入库时明暗盘全天占比分档</th><th>已结笔数</th><th>真实胜率</th><th>单笔均盈</th><th>盈亏比</th></tr></thead>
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
        "version": "V26.2",
        "updated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": trade_date,
        "tracks": {
            tk: calc_track_summary([r for r in records.values() if isinstance(r, dict) and r.get("track") == tk])
            for tk in ("SYS3_ULTRA", "SYS1_QUAD", "SYS2_F05")
        },
    }
    save_json(FORWARD_POOL_FILE, pool_summary)
    render_forward_html(records, ledger, trade_date)
    print(f"✅ V26.2 三核前向分账更新完毕：今日新增 {added} 条 | 累计跟踪 {len(records)} 条 -> {FORWARD_HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()