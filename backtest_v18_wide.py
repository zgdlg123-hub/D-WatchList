import argparse
import json
import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import core_v98 as v98

# ==================== V19.1 20人专家委员会·超短四维专项实验室（真6年 2021~2026） ====================
# 在 V19.0 四核稳健底座（零修改生产代码）之上，严格因果、零未来函数实测 4 大超短优化假设：
# 维度1 [股性弹性基因]：近60日至少1次涨停或>=7%大阳(act_gene) / 温和股性(act_soft) vs 呆滞织布机对照
# 维度2 [板块梯队抱团]：免费多源抓取全主板行业分类，反算历史每日行业涨停家数/上涨率/同日同行业信号共振
# 维度3 [超短时间止损]：同笔交易 1:1 对比原版卖7·T+5 / 卖10·T+5 vs T+1弱势速砍 / T+2浮亏换仓 / T+2不及+1%换仓 / T+3快周转
# 维度4 [冰点首日修复]：保留非G3与非满血日事件标签(g3/sh20)，由合并器基于全市场广度精确检验“冰点后首日暴力修复”
# =================================================================================================
FEE_SLIP_PCT = 0.30  # 0.20%双边费率 + 0.10%实盘滑点冲击成本
OUT_DIR = "bt_wide_shards"

QQ_DATE_CHUNKS = [
    ("2020-07-01", "2022-09-30"),
    ("2022-09-01", "2024-09-30"),
    ("2024-09-01", "2026-12-31"),
]


def _fetch_qq_chunk(symbol: str, start_d: str, end_d: str, qfq: bool = True) -> pd.DataFrame:
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{start_d},{end_d},640,{fq}",
    ]
    sess = v98.get_session()
    for url in urls:
        try:
            r = sess.get(url, timeout=9).json()
            node = r.get("data", {}).get(symbol, {})
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(v98.to_float, row[1:6])
                    if c <= 0:
                        continue
                    est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                    data.append((str(row[0])[:10], o, h, l, c, v, est_amt, np.nan))
                if data:
                    return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            continue
    return pd.DataFrame()


def stitch_qfq_chunks(dfs: list) -> pd.DataFrame:
    """从最新分段向历史分段逐段无缝前复权拼接（零未来函数）"""
    valid = [d.sort_values("date").drop_duplicates("date").reset_index(drop=True) for d in dfs if d is not None and not d.empty]
    if not valid:
        return pd.DataFrame()
    if len(valid) == 1:
        return valid[0]

    merged = valid[-1].copy()
    for prev_df in reversed(valid[:-1]):
        p = prev_df.copy()
        overlap = set(p["date"]).intersection(set(merged["date"]))
        factor = 1.0
        if overlap:
            od = sorted(overlap)[-1]
            c_new = float(merged.loc[merged["date"] == od, "close"].iloc[0])
            c_old = float(p.loc[p["date"] == od, "close"].iloc[0])
            if c_old > 0 and c_new > 0:
                factor = c_new / c_old
        if abs(factor - 1.0) > 1e-4:
            for col in ("open", "high", "low", "close"):
                p[col] = (p[col] * factor).round(4)
        min_d = merged["date"].iloc[0]
        p = p[p["date"] < min_d]
        if not p.empty:
            merged = pd.concat([p, merged], ignore_index=True)

    return merged.sort_values("date").drop_duplicates("date").reset_index(drop=True)


def fetch_kline_true_5y(symbol: str, qfq: bool = True):
    dfs = []
    for sd, ed in QQ_DATE_CHUNKS:
        df_c = _fetch_qq_chunk(symbol, sd, ed, qfq=qfq)
        if not df_c.empty:
            dfs.append(df_c)
    if not dfs:
        return pd.DataFrame(), False
    return stitch_qfq_chunks(dfs), False


def fetch_free_industry_map() -> dict:
    """
    第15号(免费数据源容灾) + 第4号(板块轮动)：
    100% 免费抓取沪深主板个股行业分类（优先新浪49行业 -> 备用东财行业板块 -> 零崩溃兜底）
    返回 { "600519": "酿酒行业", ... }
    """
    sess = v98.get_session()
    code_to_ind = {}

    try:
        r = sess.get("https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php", timeout=6)
        txt = r.content.decode("gbk", errors="ignore")
        boards = re.findall(r'"(new_[a-z0-9_]+)"\s*:\s*"([^"]+)"', txt)
        board_list = []
        for bcode, bval in boards:
            parts = bval.split(",")
            if len(parts) >= 2 and parts[1].strip():
                board_list.append((bcode.strip(), parts[1].strip()))

        def _fetch_sina_board(tup):
            bc, bn = tup
            found = []
            for pg in range(1, 5):
                try:
                    u = (
                        "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                        f"Market_Center.getHQNodeData?page={pg}&num=80&sort=symbol&asc=1&node={bc}"
                    )
                    resp = sess.get(u, timeout=5)
                    arr = resp.json()
                    if not isinstance(arr, list) or not arr:
                        break
                    for item in arr:
                        c = str(item.get("code") or "").strip()
                        if len(c) == 6 and (c.startswith("60") or c.startswith("00")):
                            found.append((c, bn))
                    if len(arr) < 80:
                        break
                except Exception:
                    break
            return found

        if board_list:
            with ThreadPoolExecutor(max_workers=8) as ex:
                for res in ex.map(_fetch_sina_board, board_list):
                    for c, bn in res:
                        code_to_ind.setdefault(c, bn)
    except Exception:
        pass

    if len(code_to_ind) >= 500:
        return code_to_ind

    try:
        hdr = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
        r = sess.get(
            "https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2&fields=f12,f14",
            headers=hdr, timeout=5,
        )
        diff = ((r.json().get("data") or {}).get("diff")) or []
        bk_list = [(str(x.get("f12") or "").strip(), str(x.get("f14") or "").strip()) for x in diff if x.get("f12") and x.get("f14")]

        def _fetch_em_bk(tup):
            bk, bn = tup
            found = []
            try:
                u = (
                    "https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=200&po=1&np=1&fltt=2&invt=2"
                    f"&fid=f12&fs=b:{bk}&fields=f12"
                )
                rj = sess.get(u, headers=hdr, timeout=4).json()
                for it in ((rj.get("data") or {}).get("diff") or []):
                    c = str(it.get("f12") or "").strip()
                    if len(c) == 6 and (c.startswith("60") or c.startswith("00")):
                        found.append((c, bn))
            except Exception:
                pass
            return found

        if bk_list:
            with ThreadPoolExecutor(max_workers=8) as ex:
                for res in ex.map(_fetch_em_bk, bk_list):
                    for c, bn in res:
                        code_to_ind.setdefault(c, bn)
    except Exception:
        pass

    return code_to_ind


def _calc_index_regime_map(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    c = df["close"].to_numpy(dtype=float)
    ma20 = v98.ma(c, 20)
    ma60 = v98.ma(c, 60)
    out = {}
    for i, d in enumerate(df["date"]):
        c_i = float(c[i])
        m20 = float(ma20[i]) if not np.isnan(ma20[i]) else c_i
        m60 = float(ma60[i]) if not np.isnan(ma60[i]) else c_i
        out[d] = {"above20": bool(c_i >= m20), "above60": bool(c_i >= m60)}
    return out


def build_index_and_peers_5y():
    sh_df, _ = fetch_kline_true_5y("sh000001", qfq=False)
    if sh_df.empty:
        return {}, None, {}, {}, {}
    c = sh_df["close"].to_numpy(dtype=float)
    a = sh_df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = sh_df["vol"].to_numpy(dtype=float)
    ma_c20 = v98.ma(c, 20)
    ma_a20 = v98.ma(a, 20)
    ma_a5 = v98.ma(a, 5)
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    diverge = valid & ((bull & (~has_vol)) | ((~bull) & has_vol))
    pct = np.nan_to_num(
        np.where(valid, (c - v98.ref(c, 1)) / np.maximum(np.nan_to_num(v98.ref(c, 1), nan=0.001), 0.001) * 100.0, 0.0),
        nan=0.0,
    )
    idx_map = {
        d: (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
        for i, d in enumerate(sh_df["date"])
    }
    sh_reg = _calc_index_regime_map(sh_df)
    info = {"date": sh_df["date"].iloc[-1], "bars": len(sh_df), "start": sh_df["date"].iloc[0]}

    peer_maps = {}
    z1000_reg = {}
    for sym, nm in v98.PEER_BENCHMARKS:
        pdf, _ = fetch_kline_true_5y(sym, qfq=False)
        if not pdf.empty:
            peer_maps[sym] = (nm, {d: float(cv) for d, cv in zip(pdf["date"], pdf["close"]) if cv > 0})
            if sym == "sh000852":
                z1000_reg = _calc_index_regime_map(pdf)
    if not z1000_reg:
        z1000_reg = sh_reg
    return idx_map, info, peer_maps, sh_reg, z1000_reg


def _run_exits_ultrashort(O, H, L, C, entry: float, buy_idx: int, t5_idx: int):
    """
    严格因果、遵守 A 股 T+1、零偷价、含 0.30% 双边费+滑点的 6 组超短/波段卖法对比模拟器：
    - s7_t5     : 原版 V19.0 卖7·T+5 基准（-4.5%损 / +3%卖半 / 余半保本冲+7% / 最晚 t5_idx 清）
    - s10_t5    : 原版 V19.0 卖10·T+5（-4.5%损 / +2.5%抬保本 / +6%锁+5% / 最晚 t5_idx 清）
    - u_t1_cut  : 超短 T+1 破位速砍（卖7框架，T+1未触发卖半且跌超-2.0%且收于当日均价下方，尾盘直接砍）
    - u_t2_loss : 超短 T+2 浮亏换仓（卖7框架，T+2尾盘未触发卖半且收盘<=成本，尾盘直接清仓换现金）
    - u_t2_flat : 超短 T+2 不及+1%换仓（卖7框架，T+2尾盘未触发卖半且收盘<+1.0%，尾盘直接清仓换现金）
    - u_t3_cap  : 超短 T+3 快周转封顶（卖7框架，最晚 T+3 尾盘强清，涨停除外）
    """
    stop45 = round(entry * 0.955, 2)
    be_px = round(entry * 1.002, 2)
    split30 = round(entry * 1.030, 2)
    tp70 = round(entry * 1.070, 2)
    arm25 = round(entry * 1.025, 2)
    arm_c05 = round(entry * 1.005, 2)
    arm60 = round(entry * 1.060, 2)
    lock50 = round(entry * 1.050, 2)

    def _is_zt(k):
        pc = float(C[k - 1])
        if pc <= 0:
            return False
        ck, hk = float(C[k]), float(H[k])
        return ((ck - pc) / pc >= 0.095) and (abs(ck - hk) <= max(0.015, ck * 0.002))

    def _sim_s7_variant(max_end_idx: int, t1_weak_cut: bool = False, t2_cut_thr=None):
        half = False
        half_px = 0.0
        net, ex_k = None, max_end_idx
        for k in range(buy_idx + 1, max_end_idx + 1):
            ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
            if not half:
                if ok <= stop45:
                    net, ex_k = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                    break
                if lk <= stop45 and hk < split30:
                    net, ex_k = -4.5 - FEE_SLIP_PCT, k
                    break
                if hk >= split30:
                    half = True
                    half_px = max(ok, split30)
                    if hk >= tp70:
                        net, ex_k = ((half_px + max(ok, tp70)) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                        break
            else:
                if ok <= be_px:
                    net, ex_k = ((half_px + ok) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                    break
                if hk >= tp70:
                    net, ex_k = ((half_px + tp70) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                    break
                if lk <= be_px:
                    net, ex_k = ((half_px + be_px) / 2.0 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                    break

            is_zt = _is_zt(k)
            if (not is_zt) and (not half):
                if t1_weak_cut and k == buy_idx + 1:
                    day_avg = (ok + hk + lk + ck) / 4.0
                    if ck <= entry * 0.980 and ck < day_avg:
                        net, ex_k = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                        break
                if (t2_cut_thr is not None) and k == buy_idx + 2:
                    if ck <= entry * (1.0 + t2_cut_thr):
                        net, ex_k = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                        break

            if k == max_end_idx and (not is_zt):
                avg_ex = ((half_px + ck) / 2.0) if half else ck
                net, ex_k = (avg_ex - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break

        if net is None:
            ck = float(C[max_end_idx])
            net = (((half_px + ck) / 2.0 if half else ck) - entry) / entry * 100.0 - FEE_SLIP_PCT
            ex_k = max_end_idx
        return round(net, 3), int(ex_k), int(ex_k - buy_idx)

    s7_n, s7_k, s7_hd = _sim_s7_variant(t5_idx, t1_weak_cut=False, t2_cut_thr=None)
    t1c_n, t1c_k, t1c_hd = _sim_s7_variant(t5_idx, t1_weak_cut=True, t2_cut_thr=None)
    t2l_n, t2l_k, t2l_hd = _sim_s7_variant(t5_idx, t1_weak_cut=False, t2_cut_thr=0.0)
    t2f_n, t2f_k, t2f_hd = _sim_s7_variant(t5_idx, t1_weak_cut=False, t2_cut_thr=0.010)
    t3c_n, t3c_k, t3c_hd = _sim_s7_variant(min(buy_idx + 3, t5_idx), t1_weak_cut=False, t2_cut_thr=None)

    s10_be = (float(H[buy_idx]) >= arm25 and float(C[buy_idx]) >= arm_c05)
    s10_lock5 = (float(H[buy_idx]) >= arm60)
    s10_n, s10_k = None, t5_idx
    for k in range(buy_idx + 1, t5_idx + 1):
        ok, hk, lk, ck = float(O[k]), float(H[k]), float(L[k]), float(C[k])
        fl = lock50 if s10_lock5 else (be_px if s10_be else stop45)
        if ok <= fl:
            s10_n, s10_k = (ok - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if lk <= fl:
            s10_n, s10_k = (fl - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
        if hk >= arm60:
            s10_lock5 = True
            if ck <= lock50:
                s10_n, s10_k = (lock50 - entry) / entry * 100.0 - FEE_SLIP_PCT, k
                break
        if hk >= arm25 and ck >= arm_c05:
            s10_be = True
        if k == t5_idx and (not _is_zt(k)):
            s10_n, s10_k = (ck - entry) / entry * 100.0 - FEE_SLIP_PCT, k
            break
    if s10_n is None:
        s10_n = (float(C[t5_idx]) - entry) / entry * 100.0 - FEE_SLIP_PCT

    t1_hi = round((float(H[buy_idx + 1]) - entry) / entry * 100.0, 2)
    t1_cl = round((float(C[buy_idx + 1]) - entry) / entry * 100.0, 2)

    return {
        "s7_t5": [s7_n, s7_k, s7_hd],
        "s10_t5": [round(s10_n, 3), int(s10_k), int(s10_k - buy_idx)],
        "u_t1_cut": [t1c_n, t1c_k, t1c_hd],
        "u_t2_loss": [t2l_n, t2l_k, t2l_hd],
        "u_t2_flat": [t2f_n, t2f_k, t2f_hd],
        "u_t3_cap": [t3c_n, t3c_k, t3c_hd],
        "t1_hi": t1_hi,
        "t1_cl": t1_cl,
    }


def simulate_entry_ultrashort(O, H, L, C, dates, i: int, dip_ratio: float = 0.995):
    n = len(C)
    if i + 6 >= n:
        return None
    sig_c = float(C[i])
    if sig_c <= 0:
        return None
    o1, l1 = float(O[i + 1]), float(L[i + 1])
    open_pct = (o1 - sig_c) / sig_c * 100.0
    dip_px = round(sig_c * dip_ratio, 2)
    if not (-3.0 <= open_pct <= 1.0) or l1 > dip_px + 1e-4:
        return None
    entry = min(o1, dip_px)
    ex = _run_exits_ultrashort(O, H, L, C, entry, buy_idx=i + 1, t5_idx=i + 5)
    out_ex = {}
    for k in ("s7_t5", "s10_t5", "u_t1_cut", "u_t2_loss", "u_t2_flat", "u_t3_cap"):
        net_v, idx_k, hd = ex[k]
        out_ex[k] = [net_v, dates[idx_k], hd]
    return {
        "ed": dates[i + 1],
        "t1_hi": ex["t1_hi"],
        "t1_cl": ex["t1_cl"],
        "exits": out_ex,
    }


def audit_single_stock(q, idx_map, peer_maps, sh_reg, z1000_reg, ind_name: str):
    sym = q["symbol"]
    code = str(q["code"]).strip()
    df, has_real_amt = fetch_kline_true_5y(sym, qfq=True)
    if df.empty or len(df) < 120:
        return [], {}, {}, 0

    mv = float(q.get("float_mv") or 50.0)
    p_sym = "sh000300" if mv >= 300.0 else ("sh000905" if mv >= 100.0 else "sh000852")
    peer_name, peer_map = peer_maps.get(p_sym) or next(iter(peer_maps.values()), ("", {}))

    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=has_real_amt,
        chip_lookback=len(df),
    )

    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    pct_arr = s["pct"]
    dyn_liq = v98.calc_dynamic_liq_floor(mv)

    zt_bar = np.zeros(n, dtype=np.int32)
    big7_bar = np.zeros(n, dtype=np.int32)
    big5_bar = np.zeros(n, dtype=np.int32)
    daily_br = {}
    daily_ind_br = {}

    for k in range(1, n):
        pk = float(pct_arr[k]) if not np.isnan(pct_arr[k]) else 0.0
        ck, hk, lk = float(C[k]), float(H[k]), float(L[k])
        is_zt_k = 1 if (pk >= 9.75 and abs(ck - hk) <= max(0.015, ck * 0.002)) else 0
        zt_bar[k] = is_zt_k
        big7_bar[k] = 1 if pk >= 7.0 else 0
        big5_bar[k] = 1 if pk >= 5.0 else 0

        d_k = dates[k]
        if d_k < "2020-12-20":
            continue
        up_f = 1 if pk > 0.05 else 0
        dt_f = 1 if (pk <= -9.75 and abs(ck - lk) <= max(0.015, ck * 0.002)) else 0
        daily_br[d_k] = (1, up_f, is_zt_k, dt_f)
        if ind_name:
            daily_ind_br[d_k] = (1, up_f, is_zt_k)

    zt_csum = np.cumsum(zt_bar)
    b7_csum = np.cumsum(big7_bar)
    b5_csum = np.cumsum(big5_bar)

    def _win_sum(csum, i_end, win):
        j0 = i_end - win
        return int(csum[i_end] - (csum[j0] if j0 >= 0 else 0))

    ma_amt20 = v98.ma(s["est_amt"], 20)
    h120 = s["h120"]
    events = []

    for i in range(65, n - 6):
        d_str = dates[i]
        if d_str < "2021-01-01":
            continue
        ci = float(C[i])
        if bool(s["zt"][i]) or ci < 2.2 or float(s["est_amt"][i]) < dyn_liq:
            continue
        if v98._has_common_fatal_risk(s, i):
            continue
        if bool(s["big_press"][i]):
            continue

        ln = int(s["lights"][i])
        vr5 = float(s["vr5"][i]) if not np.isnan(s["vr5"][i]) else 1.5
        vr_11_20 = (1.1 <= vr5 <= 2.0)

        qi_cnt = int(s["m_qi"][i]) + int(s["zj_qi"][i]) + int(s["rs_di_qi"][i])
        prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
        tu_cnt = int(s["m_tu"][i]) + int(s["zj_tu"][i]) + int(s["rs_tu"][i])
        xi_cnt = int(s["m_xi"][i]) + int(s["zj_xi"][i]) + int(s["rs_xi"][i])

        is_low_qi = (qi_cnt >= 2) and (3 <= ln <= 4) and vr_11_20 and (not prev_di2)
        is_di_qi = (qi_cnt >= 2) and prev_di2 and (3 <= ln <= 4) and vr_11_20
        is_xi_4l = (xi_cnt == 2) and (ln == 4)
        is_tu_6l = (tu_cnt >= 2) and (ln == 6) and (vr_11_20 or vr5 >= 3.0)

        if not (is_low_qi or is_di_qi or is_xi_4l or is_tu_6l):
            continue

        sim = simulate_entry_ultrashort(O, H, L, C, dates, i, dip_ratio=0.995)
        if not sim:
            continue

        sr = sh_reg.get(d_str) or {"above20": True, "above60": True}
        zr = z1000_reg.get(d_str) or sr
        g3_ok = 1 if (sr["above20"] and zr["above20"] and (sr["above60"] or zr["above60"])) else 0
        sh20_ok = 1 if sr["above20"] else 0

        zt60 = _win_sum(zt_csum, i, 60)
        b7_60 = _win_sum(b7_csum, i, 60)
        b5_60 = _win_sum(b5_csum, i, 60)
        zt20 = _win_sum(zt_csum, i, 20)
        act_gene = 1 if (zt60 >= 1 or b7_60 >= 1) else 0
        act_soft = 1 if (zt60 >= 1 or b5_60 >= 2) else 0

        eng = "LOW_QI" if is_low_qi else ("TU_6L" if is_tu_6l else ("DI_TO_QI" if is_di_qi else "XI_4L"))
        amt20_i = float(ma_amt20[i]) if not np.isnan(ma_amt20[i]) else float(s["est_amt"][i])
        h120_i = float(h120[i]) if not np.isnan(h120[i]) else ci
        no_distress = (ci >= 3.0) and (amt20_i >= 50000000.0) and (ci >= h120_i * 0.55)

        win_v = float(s["winner"][i]) if not np.isnan(s["winner"][i]) else 50.0
        box_v = float(s["box_amp20"][i]) if not np.isnan(s["box_amp20"][i]) else 22.0
        aid_v = float(s["alpha_id"][i]) if not np.isnan(s["alpha_id"][i]) else 0.0
        scr_v = float(s["scr"][i]) if not np.isnan(s["scr"][i]) else 15.0
        rs_peer = float(s["rs_peer"][i]) if not np.isnan(s["rs_peer"][i]) else 0.0
        rs_peer5 = float(s["rs_peer5"][i]) if not np.isnan(s["rs_peer5"][i]) else 0.0

        sc_base = 60.0 + (18.0 if eng == "LOW_QI" else (14.0 if eng == "TU_6L" else (12.0 if eng == "DI_TO_QI" else 8.0)))
        if win_v <= 65.0:
            sc_base += 8.0
        if box_v >= 18.0:
            sc_base += 5.0
        if 1.5 <= aid_v <= 3.5:
            sc_base += 5.0
        sc_base += max(0.0, 15.0 - scr_v) * 0.4
        sc_rs = sc_base + float(np.clip(rs_peer, -5.0, 15.0)) * 0.6 + float(np.clip(rs_peer5, -3.0, 10.0)) * 0.5

        tier = "SS" if eng == "LOW_QI" else ("S" if eng in ("TU_6L", "DI_TO_QI") else "A")

        events.append({
            "sd": d_str,
            "ed": sim["ed"],
            "c": code,
            "ind": ind_name or "",
            "eng": eng,
            "tier": tier,
            "g3": g3_ok,
            "sh20": sh20_ok,
            "nd": 1 if no_distress else 0,
            "ag": act_gene,
            "ags": act_soft,
            "zt20": 1 if zt20 >= 1 else 0,
            "sc_base": round(sc_base, 1),
            "sc_rs": round(sc_rs, 1),
            "t1_hi": sim["t1_hi"],
            "t1_cl": sim["t1_cl"],
            "exits": sim["exits"],
        })

    return events, daily_br, daily_ind_br, n


def main():
    parser = argparse.ArgumentParser(description="V19.1 超短四维专项实验室回测")
    parser.add_argument("--shard-idx", type=int, default=0)
    parser.add_argument("--shard-total", type=int, default=1)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-stocks", type=int, default=0)
    args = parser.parse_args()

    print(f"🚀 启动 V19.1 超短四维实验室 | 分片 {args.shard_idx + 1}/{args.shard_total} | 摩擦={FEE_SLIP_PCT}%", flush=True)
    idx_map, idx_info, peer_maps, sh_reg, z1000_reg = build_index_and_peers_5y()
    print(f"📅 指数区间: {idx_info['start']} ~ {idx_info['date']} (共 {idx_info['bars']} 根)", flush=True)

    ind_map = fetch_free_industry_map()
    print(f"🏭 免费行业分类覆盖: {len(ind_map)} 只主板股", flush=True)

    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    valid_list = []
    for sym, q in sorted(quotes.items()):
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q.get("is_loss"):
            continue
        mv = float(q.get("float_mv") or 0.0)
        if mv < 15.0 or mv > 500.0:
            continue
        valid_list.append(q)

    shard_stocks = [q for idx_q, q in enumerate(valid_list) if idx_q % args.shard_total == args.shard_idx]
    if args.max_stocks > 0:
        shard_stocks = shard_stocks[:args.max_stocks]

    ind_hit_in_shard = sum(1 for q in shard_stocks if str(q.get("code") or "").strip() in ind_map)
    print(f"📊 合规主板股: {len(valid_list)} 只 | 本分片: {len(shard_stocks)} 只 (行业命中 {ind_hit_in_shard} 只)", flush=True)

    all_events = []
    breadth_acc = defaultdict(lambda: [0, 0, 0, 0])
    ind_br_acc = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    done_cnt = bars_total = bars_ok = 0

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(
                audit_single_stock, q, idx_map, peer_maps, sh_reg, z1000_reg,
                ind_map.get(str(q.get("code") or "").strip(), "")
            ): q
            for q in shard_stocks
        }
        for fut in as_completed(futs):
            done_cnt += 1
            q_done = futs[fut]
            ind_nm = ind_map.get(str(q_done.get("code") or "").strip(), "")
            try:
                evs, br_map, ind_map_d, n_bars = fut.result()
                if n_bars > 0:
                    bars_total += n_bars
                    bars_ok += 1
                if evs:
                    all_events.extend(evs)
                for dk, tup in br_map.items():
                    b = breadth_acc[dk]
                    b[0] += tup[0]
                    b[1] += tup[1]
                    b[2] += tup[2]
                    b[3] += tup[3]
                if ind_nm and ind_map_d:
                    for dk, tup3 in ind_map_d.items():
                        ib = ind_br_acc[dk][ind_nm]
                        ib[0] += tup3[0]
                        ib[1] += tup3[1]
                        ib[2] += tup3[2]
            except Exception:
                pass
            if done_cnt % 80 == 0 or done_cnt == len(shard_stocks):
                print(f"进度：{done_cnt}/{len(shard_stocks)} | 均K线：{int(bars_total / max(bars_ok, 1))} 根 | 事件:{len(all_events)}", flush=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"shard_{args.shard_idx}.json")
    payload = {
        "version": "V19.1_ULTRASHORT_LAB_6Y",
        "fee_slip_pct": FEE_SLIP_PCT,
        "shard_idx": args.shard_idx,
        "shard_total": args.shard_total,
        "total_universe": len(valid_list),
        "shard_stocks": len(shard_stocks),
        "ind_mapped_stocks": ind_hit_in_shard,
        "avg_bars": int(bars_total / max(bars_ok, 1)),
        "trade_date": idx_info["date"] if idx_info else "",
        "events": all_events,
        "daily_breadth": dict(breadth_acc),
        "daily_ind_breadth": {dk: dict(v) for dk, v in ind_br_acc.items()},
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"✅ 分片 {args.shard_idx + 1}/{args.shard_total} 完成（事件 {len(all_events)} 条）-> {out_path}", flush=True)


if __name__ == "__main__":
    main()