import datetime
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
import core_v98 as v98
import v13_engines as v13

HTML_OUT = "docs/backtest.html"
JSON_OUT = "docs/keyword_audit.json"
BT_MAX_STOCKS = int(os.environ.get("BT_MAX_STOCKS", "1600") or "1600")
BT_DAYS = int(os.environ.get("BT_DAYS", "520") or "520")
FEE_PCT = 0.20

# 核心好词池（用于买法PK与广度检验）
SHORT_KW_ORDER = [
    "QI_RES23",
    "DI_TO_QI",
    "TU_RES23",
    "GONG_RES23",
    "TUI_RES23",
    "XI_RES23",
    "LOW_LAMP_QI",
    "HIGH_LAMP_GOOD",
    "BOX_DYN",
    "DRAGON_DYN",
]
SHORT_KW_CN = {
    "QI_RES23": "🟣 启/底启（2~3图共振）",
    "DI_TO_QI": "🔥 底→启接力（1~5日利君式）",
    "TU_RES23": "🔵 突（2~3图共振）",
    "GONG_RES23": "🔴 攻（2~3图共振）",
    "TUI_RES23": "🩵 推（2~3图共振）",
    "XI_RES23": "🟡 吸（2~3图共振）",
    "LOW_LAMP_QI": "👑 低灯启（0~4灯+2~3图启）",
    "HIGH_LAMP_GOOD": "🔥 高灯多头（5~6灯+2~3图好字）",
    "BOX_DYN": "📦 箱体倍阳（动态120日分位）",
    "DRAGON_DYN": "🚀 低位强板（动态换手/流动）",
}

# 显微镜重点解剖的 7 个好词（含单图触发样本，用来反向提纯每张图的公式）
MICRO_GOOD_KEYS = [
    ("QI", "🟣 启 / 底启"),
    ("DI_QI", "🔥 底→启接力"),
    ("TU", "🔵 突"),
    ("GONG", "🔴 攻"),
    ("TUI", "🩵 推"),
    ("XI", "🟡 吸"),
    ("BOX", "📦 箱体倍阳"),
]

# 差词 4 兄弟
RISK_KW_ORDER = ["LEI_MINE", "LUO_TOP", "CHE_EXIT", "PO_BRK"]
RISK_KW_CN = {
    "LEI_MINE": "💣 雷（诱多/高开低走排雷）",
    "LUO_TOP": "🟣 落（高位派发逃顶字）",
    "CHE_EXIT": "🩵 撤（资金断流撤退字）",
    "PO_BRK": "🟢 破（破生命线排雷字）",
}

# 状态机对比策略
SM_STRATS = [
    ("SM_LOW_QI", "👑 低灯启(0~4灯+2~3图启)"),
    ("SM_DI_TO_QI", "🟣 利君式底→启(1~5日)"),
    ("SM_TUI", "🩵 推(2~3图共振)"),
    ("SM_ALL_GOOD", "🌟 全好词共振(不限灯)"),
    ("SM_BOX_CLEAN", "📦 干净箱体倍阳(10日无差词)"),
]

# 市场广度象限标签
REGIME_ORDER = [
    "BULL_HOT",     # 20线上 + 普涨(>=65%)
    "BULL_WARM",    # 20线上 + 暖盘(45~65%)
    "BULL_DIV",     # 20线上 + 分化(28~45%)
    "BULL_ICE",     # 20线上 + 冰点(<28%或跌停>=0.6%)
    "BEAR_ALL",     # 20线下(空头)
]
REGIME_CN = {
    "BULL_HOT": "🔥 20线上 × 普涨(涨≥65%)",
    "BULL_WARM": "☀️ 20线上 × 暖盘(45~65%)",
    "BULL_DIV": "🌀 20线上 × 分化(28~45%)",
    "BULL_ICE": "🧊 20线上 × 冰点(<28%/跌停多)",
    "BEAR_ALL": "🚫 20线下 × 空头总闸",
}

OPEN_BUCKETS = [
    ("OP_LT_M35", "<-3.5% (核按接飞刀)"),
    ("OP_M35_M15", "-3.5%~-1.5% (直接低开绿区)"),
    ("OP_M15_P10", "-1.5%~+1.0% (平开回踩-1.5%)"),
    ("OP_P10_P35", "+1.0%~+3.5% (小高开回踩-1.5%)"),
    ("OP_GT_P35", ">+3.5% (高开砸回-1.5%)"),
]


def _sf(v, d=0.0):
    try:
        f = float(v)
        return d if (np.isnan(f) or np.isinf(f)) else f
    except Exception:
        return d


# ==================== 轻量级无损聚合器（极低内存、精确算胜率/均益/盈亏比） ====================
# Good Acc: [cnt, sum_x8, win_x8, sum_pos_x8, sum_neg_x8, sum_t1, sum_t2, sum_t3, sum_t5, pop3_cnt, pit3_cnt]
def _new_gacc():
    return [0, 0.0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0]


def _add_gacc(acc, x8, t1, t2, t3, t5, max3, min3):
    acc[0] += 1
    acc[1] += x8
    if x8 > 0.0:
        acc[2] += 1
        acc[3] += x8
    else:
        acc[4] += abs(x8)
    acc[5] += t1
    acc[6] += t2
    acc[7] += t3
    acc[8] += t5
    if max3 >= 3.0:
        acc[9] += 1
    if min3 <= -3.5:
        acc[10] += 1


def _merge_gacc(dst, src):
    for k in range(11):
        dst[k] += src[k]


def _fin_gacc(acc):
    cnt = int(acc[0])
    if cnt <= 0:
        return {
            "cnt": 0, "x8": 0.0, "win": 0.0, "pl": 0.0,
            "t1": 0.0, "t2": 0.0, "t3": 0.0, "t5": 0.0, "pop3": 0.0, "pit3": 0.0,
        }
    wins = int(acc[2])
    losses = cnt - wins
    aw = (acc[3] / wins) if wins > 0 else 0.0
    al = (acc[4] / losses) if losses > 0 else 0.0
    pl = round(aw / al, 2) if al > 1e-6 else (9.99 if aw > 0 else 0.0)
    return {
        "cnt": cnt,
        "x8": round(acc[1] / cnt, 2),
        "win": round(wins / cnt * 100.0, 1),
        "pl": pl,
        "t1": round(acc[5] / cnt, 2),
        "t2": round(acc[6] / cnt, 2),
        "t3": round(acc[7] / cnt, 2),
        "t5": round(acc[8] / cnt, 2),
        "pop3": round(acc[9] / cnt * 100.0, 1),
        "pit3": round(acc[10] / cnt * 100.0, 1),
    }


# Bad Acc: [cnt, dn1_cnt, esc3_cnt, save4_cnt, fly3_cnt, sum_c1, sum_c3]
def _new_bacc():
    return [0, 0, 0, 0, 0, 0.0, 0.0]


def _add_bacc(acc, c1, c3, mx3, mn3):
    acc[0] += 1
    if c1 < 0.0:
        acc[1] += 1
    if (mn3 <= -2.5) or (c3 < 0.0):
        acc[2] += 1
    if mn3 <= -4.0:
        acc[3] += 1
    if (mx3 >= 4.0) and (c3 >= 2.0):
        acc[4] += 1
    acc[5] += c1
    acc[6] += c3


def _merge_bacc(dst, src):
    for k in range(7):
        dst[k] += src[k]


def _fin_bacc(acc):
    cnt = int(acc[0])
    if cnt <= 0:
        return {"cnt": 0, "dn1": 0.0, "esc3": 0.0, "save4": 0.0, "fly3": 0.0, "c1": 0.0, "c3": 0.0}
    return {
        "cnt": cnt,
        "dn1": round(acc[1] / cnt * 100.0, 1),
        "esc3": round(acc[2] / cnt * 100.0, 1),
        "save4": round(acc[3] / cnt * 100.0, 1),
        "fly3": round(acc[4] / cnt * 100.0, 1),
        "c1": round(acc[5] / cnt, 2),
        "c3": round(acc[6] / cnt, 2),
    }


def _bump_dict_gacc(d, key, x8, t1, t2, t3, t5, max3, min3):
    acc = d.get(key)
    if acc is None:
        acc = _new_gacc()
        d[key] = acc
    _add_gacc(acc, x8, t1, t2, t3, t5, max3, min3)


def _bump_dict_bacc(d, key, c1, c3, mx3, mn3):
    acc = d.get(key)
    if acc is None:
        acc = _new_bacc()
        d[key] = acc
    _add_bacc(acc, c1, c3, mx3, mn3)


# ==================== 严格因果状态机（支持尾盘买 vs 次日-1.5%低吸 + 广度滤网） ====================
def _sim_state_machine_v152(
    s,
    good_mask,
    bad_mask,
    env_mask,
    split_idx,
    use_dip_buy=False,
    max_hold_days=5,
    stop_pct=3.5,
    require_cool2=False,
    require_clean10=False,
):
    n = s["n"]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    zt = s["zt"]
    zt_p = s["zt_price"]
    open_pct = s["open_pct"]
    trades = []
    pos = False
    entry = 0.0
    buy_bar = -1
    entry_half = 0
    last_bad_bar = -999
    had_bad_since_flat = False
    i = 65
    while i < n - 3:
        if not pos:
            if bad_mask[i]:
                last_bad_bar = i
                had_bad_since_flat = True
            if good_mask[i] and (not bad_mask[i]) and env_mask[i]:
                cool_gap = i - last_bad_bar
                if require_cool2 and (not (had_bad_since_flat and cool_gap >= 2)):
                    i += 1
                    continue
                if require_clean10 and cool_gap <= 10:
                    i += 1
                    continue
                if use_dip_buy:
                    nb = i + 1
                    if nb >= n - 2:
                        break
                    c0 = float(C[i])
                    o1, l1, zt1, op1 = float(O[nb]), float(L[nb]), float(zt_p[nb]), float(open_pct[nb])
                    target_dip = round(c0 * 0.985, 2)
                    if o1 <= 0 or (zt1 > 0 and l1 >= zt1 - 1e-4) or op1 < -3.5 or op1 > 3.5 or l1 > target_dip:
                        i += 1
                        continue
                    buy_bar = nb
                    entry = min(o1, target_dip)
                else:
                    if bool(zt[i]):
                        nb = i + 1
                        if nb >= n - 2:
                            break
                        o1, l1, zt1, op1 = float(O[nb]), float(L[nb]), float(zt_p[nb]), float(open_pct[nb])
                        if o1 <= 0 or (zt1 > 0 and l1 >= zt1 - 1e-4) or op1 > 6.0 or op1 < -4.0:
                            i += 1
                            continue
                        buy_bar = nb
                        entry = o1
                    else:
                        c0 = float(C[i])
                        if c0 <= 0:
                            i += 1
                            continue
                        buy_bar = i
                        entry = c0
                pos = True
                entry_half = 0 if i < split_idx else 1
                i = buy_bar + 1
                continue
            i += 1
        else:
            hold_days = i - buy_bar
            o_i, h_i, l_i, c_i = float(O[i]), float(H[i]), float(L[i]), float(C[i])
            exit_px = None
            if stop_pct is not None:
                stop_px = round(entry * (1.0 - stop_pct / 100.0), 2)
                if l_i <= stop_px:
                    exit_px = min(o_i, stop_px)
            if exit_px is None and bad_mask[i]:
                exit_px = c_i
            if exit_px is None and max_hold_days > 0 and hold_days >= max_hold_days:
                exit_px = c_i
            if exit_px is None and i >= n - 2:
                exit_px = c_i
            if exit_px is not None:
                ret = round((exit_px / entry - 1.0) * 100.0 - FEE_PCT, 2)
                trades.append((ret, hold_days, entry_half))
                pos = False
                if bad_mask[i]:
                    last_bad_bar = i
                    had_bad_since_flat = True
                else:
                    had_bad_since_flat = False
                i += 1
                continue
            i += 1
    return trades


# ==================== 切片分桶函数（全可 1:1 翻译为通达信公式） ====================
def _b_lamp(ln):
    return "0~3灯" if ln <= 3 else ("4灯" if ln == 4 else "5~6灯")


def _b_pos250(v):
    return "低位≤30%" if v <= 30.0 else ("中低30~55%" if v <= 55.0 else "中高>55%")


def _b_winner(v):
    if v <= 35.0:
        return "获利≤35%"
    if v <= 70.0:
        return "获利35~70%"
    if v <= 90.0:
        return "获利70~90%"
    return "获利>90%"


def _b_scr(v):
    return "极集中≤15" if v <= 15.0 else ("集中15~24" if v <= 24.0 else "分散>24")


def _b_pct(v):
    if v < 2.0:
        return "涨<2%"
    if v < 4.5:
        return "涨2~4.5%"
    if v < 7.5:
        return "涨4.5~7.5%"
    return "涨≥7.5%"


def _b_shd(v):
    return "光头<15%" if v < 15.0 else ("短影15~30%" if v < 30.0 else "长影≥30%")


def _b_vr5(v):
    if v < 1.2:
        return "缩平量<1.2"
    if v < 2.2:
        return "温和1.2~2.2"
    if v < 3.5:
        return "倍量2.2~3.5"
    return "爆量≥3.5"


def _b_turn(v):
    if v < 3.0:
        return "换手<3%"
    if v < 8.0:
        return "换手3~8%"
    if v < 15.0:
        return "换手8~15%"
    return "换手≥15%"


def _b_dev5(v):
    return "贴5线≤0.6" if v <= 0.6 else ("正常0.6~1.5" if v <= 1.5 else "乖离>1.5")


def _b_cool(gap):
    if gap <= 2:
        return "刚出差词1~2日"
    if gap <= 15:
        return "冷却3~15日再启"
    return "干净>15日无差词"


def _b_bad_pct(v):
    if v <= -2.0:
        return "阴跌≤-2%"
    if v < 0.0:
        return "微绿-2~0%"
    return "收红≥0%"


def _b_bad_vr5(v):
    return "缩量<1.0" if v < 1.0 else ("平量1.0~1.8" if v < 1.8 else "放量≥1.8")


def _b_open(op1):
    if op1 < -3.5:
        return "OP_LT_M35"
    if op1 < -1.5:
        return "OP_M35_M15"
    if op1 <= 1.0:
        return "OP_M15_P10"
    if op1 <= 3.5:
        return "OP_P10_P35"
    return "OP_GT_P35"


def _regime_code(bull20, up_ratio, dt_ratio):
    if not bull20:
        return "BEAR_ALL"
    if up_ratio < v98.BREADTH_FREEZE_UP_RATIO or dt_ratio >= 0.60:
        return "BULL_ICE"
    if up_ratio < v98.BREADTH_DIVERGE_UP_RATIO:
        return "BULL_DIV"
    if up_ratio < 65.0:
        return "BULL_WARM"
    return "BULL_HOT"


# ==================== 单股 V15.2 全维剖析（阶段二并发执行） ====================
def analyze_stock_v152(q, df, idx_map, sh_bull20_map, breadth_map, split_date):
    mv = float(q.get("float_mv") or 50.0)
    peer_name, peer_map = v98.get_peer_benchmark(mv, days=BT_DAYS)
    s = v98.compute_v10_series(
        df=df,
        idx_map=idx_map,
        peer_close_map=peer_map,
        peer_name=peer_name,
        capital=q["capital"],
        is_valid_mb=True,
        is_live_intraday=False,
        from_open=240,
        has_real_amount=False,
        chip_lookback=BT_DAYS,
    )
    n = s["n"]
    if n < 95:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)
    dyn_turn_cap = v98.calc_dynamic_turn_cap(mv)

    sh_bull20_arr = np.array([bool(sh_bull20_map.get(d, True)) for d in dates], dtype=bool)
    br_up_arr = np.array([breadth_map.get(d, (50.0, 0.0, 50.0))[0] for d in dates], dtype=float)
    br_dt_arr = np.array([breadth_map.get(d, (50.0, 0.0, 50.0))[1] for d in dates], dtype=float)
    br_ma3_arr = np.array([breadth_map.get(d, (50.0, 0.0, 50.0))[2] for d in dates], dtype=float)
    warm_arr = sh_bull20_arr & (br_up_arr >= v98.BREADTH_DIVERGE_UP_RATIO) & (br_dt_arr < 0.60)

    split_idx = 0
    for idx_d, d in enumerate(dates):
        if d >= split_date:
            split_idx = idx_d
            break

    # 三图好词与差词序列
    m_qi, zj_qi, rs_qi = s["m_qi"].astype(bool), s["zj_qi"].astype(bool), s["rs_di_qi"].astype(bool)
    m_tu, zj_tu, rs_tu = s["m_tu"].astype(bool), s["zj_tu"].astype(bool), s["rs_tu"].astype(bool)
    m_go, zj_go, rs_go = s["m_gong"].astype(bool), s["zj_gong"].astype(bool), s["rs_gong"].astype(bool)
    m_ti, zj_ti, rs_ti = s["m_tui"].astype(bool), s["zj_tui"].astype(bool), s["rs_tui"].astype(bool)
    m_xi, zj_xi, rs_xi = s["m_xi"].astype(bool), s["zj_xi"].astype(bool), s["rs_xi"].astype(bool)

    qi_cnt = m_qi.astype(int) + zj_qi.astype(int) + rs_qi.astype(int)
    tu_cnt = m_tu.astype(int) + zj_tu.astype(int) + rs_tu.astype(int)
    go_cnt = m_go.astype(int) + zj_go.astype(int) + rs_go.astype(int)
    ti_cnt = m_ti.astype(int) + zj_ti.astype(int) + rs_ti.astype(int)
    xi_cnt = m_xi.astype(int) + zj_xi.astype(int) + rs_xi.astype(int)
    di_cnt = s["di_res_cnt"]

    bad_lei = s["r_lei"].astype(bool)
    bad_luo = (s["m_luo"] | s["zj_luo"] | s["r_luo"]).astype(bool)
    bad_che = (s["zj_che"] | s["r_che"]).astype(bool)
    bad_po = (s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)
    bad_core = bad_lei | bad_luo | bad_po
    bad_all = bad_core | bad_che

    # 局部聚合字典
    pk_close = {}   # (kw, env_tag, half) -> gacc
    pk_dip = {}     # (kw, env_tag, half) -> gacc
    dip_fill = {}   # (kw, env_tag) -> [sig_cnt, fill_cnt, miss_big_cnt]
    open_slice = {} # (grp, op_b, half) -> gacc
    regime_acc = {} # (grp, mode, reg, half) -> gacc
    micro_good = {} # (gkw, mode, dim, bucket, half) -> gacc
    micro_bad = {}  # (bkw, dim, bucket, half) -> bacc

    sm_low_qi = np.zeros(n, dtype=bool)
    sm_di_qi = np.zeros(n, dtype=bool)
    sm_tui = np.zeros(n, dtype=bool)
    sm_all_good = np.zeros(n, dtype=bool)
    sm_box = np.zeros(n, dtype=bool)

    last_core_bad = -999

    for i in range(65, n - 7):
        if bad_core[i]:
            last_core_bad = i
        c_i = float(C[i])
        if c_i < 2.2:
            continue

        is_zt_i = bool(s["zt"][i])
        ln = int(s["lights"][i])
        bull20_i = bool(sh_bull20_arr[i])
        up_r = float(br_up_arr[i])
        dt_r = float(br_dt_arr[i])
        ma3_r = float(br_ma3_arr[i])
        warm_i = bool(warm_arr[i])
        reg_i = _regime_code(bull20_i, up_r, dt_r)
        half_i = 0 if i < split_idx else 1

        est_amt = _sf(s["est_amt"][i], 0.0)
        pct_v = _sf(s["pct"][i], 0.0)
        vr5_v = _sf(s["vr5"][i], 1.0)
        turn_v = _sf(s["turn"][i], 0.0)
        ushd_v = _sf(s["upper_shd"][i], 0.0) * 100.0
        p250_v = _sf(s["pos_250"][i], 50.0)
        win_v = _sf(s["winner"][i], 50.0)
        scr_v = _sf(s["scr"][i], 25.0)
        dev5_v = _sf(s["dev5"][i], 0.0)
        cool_gap = i - last_core_bad

        # 计算 T0 尾盘买（非涨停）或次日开盘买（涨停）收益包
        res_close = None
        if is_zt_i:
            nb = i + 1
            o1, l1, zt1, op1 = float(O[nb]), float(L[nb]), float(s["zt_price"][nb]), float(s["open_pct"][nb])
            if o1 > 0 and (not (zt1 > 0 and l1 >= zt1 - 1e-4)) and (-4.0 <= op1 <= 6.0):
                ex = v13.simulate_all_exits_12d(o1, s, nb, fee_pct=FEE_PCT)
                if ex is not None:
                    t1 = round((float(C[nb + 1]) / o1 - 1.0) * 100.0 - FEE_PCT, 2)
                    t2 = round((float(C[nb + 2]) / o1 - 1.0) * 100.0 - FEE_PCT, 2)
                    t3 = round((float(C[nb + 3]) / o1 - 1.0) * 100.0 - FEE_PCT, 2)
                    t5 = round((float(C[nb + 5]) / o1 - 1.0) * 100.0 - FEE_PCT, 2)
                    mx3 = round((float(np.max(H[nb + 1:nb + 4])) / o1 - 1.0) * 100.0 - FEE_PCT, 2)
                    mn3 = round((float(np.min(L[nb + 1:nb + 4])) / o1 - 1.0) * 100.0, 2)
                    res_close = (ex["X8_T2_TRAIL"], t1, t2, t3, t5, mx3, mn3)
        else:
            ex = v13.simulate_all_exits_12d(c_i, s, i, fee_pct=FEE_PCT)
            if ex is not None:
                t1 = round((float(C[i + 1]) / c_i - 1.0) * 100.0 - FEE_PCT, 2)
                t2 = round((float(C[i + 2]) / c_i - 1.0) * 100.0 - FEE_PCT, 2)
                t3 = round((float(C[i + 3]) / c_i - 1.0) * 100.0 - FEE_PCT, 2)
                t5 = round((float(C[i + 5]) / c_i - 1.0) * 100.0 - FEE_PCT, 2)
                mx3 = round((float(np.max(H[i + 1:i + 4])) / c_i - 1.0) * 100.0 - FEE_PCT, 2)
                mn3 = round((float(np.min(L[i + 1:i + 4])) / c_i - 1.0) * 100.0, 2)
                res_close = (ex["X8_T2_TRAIL"], t1, t2, t3, t5, mx3, mn3)

        # 计算 T+1 绿盘 -1.5% 低吸收益包（含标准 -3.5%~+3.5% 过滤版 & 全开盘切片版）
        nb = i + 1
        o1, h1, l1, c1 = float(O[nb]), float(H[nb]), float(L[nb]), float(C[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        target_dip = round(c_i * 0.985, 2)
        not_one_line_zt = not (zt1 > 0 and l1 >= zt1 - 1e-4)
        res_dip_raw = None
        res_dip_std = None
        if o1 > 0 and not_one_line_zt and (l1 <= target_dip):
            entry_d = min(o1, target_dip)
            ex_d = v13.simulate_all_exits_12d(entry_d, s, nb, fee_pct=FEE_PCT)
            if ex_d is not None:
                t1d = round((float(C[nb + 1]) / entry_d - 1.0) * 100.0 - FEE_PCT, 2)
                t2d = round((float(C[nb + 2]) / entry_d - 1.0) * 100.0 - FEE_PCT, 2)
                t3d = round((float(C[nb + 3]) / entry_d - 1.0) * 100.0 - FEE_PCT, 2)
                t5d = round((float(C[nb + 5]) / entry_d - 1.0) * 100.0 - FEE_PCT, 2)
                mx3d = round((float(np.max(H[nb + 1:nb + 4])) / entry_d - 1.0) * 100.0 - FEE_PCT, 2)
                mn3d = round((float(np.min(L[nb + 1:nb + 4])) / entry_d - 1.0) * 100.0, 2)
                res_dip_raw = (ex_d["X8_T2_TRAIL"], t1d, t2d, t3d, t5d, mx3d, mn3d)
                if -3.5 <= op1 <= 3.5:
                    res_dip_std = res_dip_raw

        # 踏空判定：次日未成交 -1.5% 低吸，但未来 3 日最高较 T0 收盘涨 >= 5%
        miss_rocket = (res_dip_std is None) and ((float(np.max(H[i + 1:i + 4])) / c_i - 1.0) * 100.0 >= 5.0)

        # 识别各关键词与形态
        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        go_i = int(go_cnt[i])
        ti_i = int(ti_cnt[i])
        xi_i = int(xi_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
        max_good_res = max(qi_i, tu_i, go_i, ti_i, xi_i)

        if qi_i >= 2 and ln <= 4 and est_amt >= dyn_liq_floor:
            sm_low_qi[i] = True
        if qi_i >= 2 and prev_di2 and est_amt >= dyn_liq_floor:
            sm_di_qi[i] = True
        if ti_i >= 2 and est_amt >= dyn_liq_floor:
            sm_tui[i] = True
        if max_good_res >= 2 and est_amt >= dyn_liq_floor:
            sm_all_good[i] = True

        # 动态箱体倍阳
        box_hit = False
        q35_val = _sf(s["box_amp20_q35"][i], 14.5)
        dyn_amp_cap = min(max(q35_val, 11.0), 16.5)
        if (not v98._has_common_fatal_risk(s, i)) and (not is_zt_i) and (not s["big_press"][i]) and (not s["sys_crash"][i]):
            if est_amt >= dyn_liq_floor and _sf(s["gain60"][i], 99.0) < 35.0 and p250_v <= 65.0 and c_i >= _sf(s["ma60"][i], c_i):
                prev_h20 = float(np.max(H[i - 20:i]))
                prev_l20 = float(np.min(L[i - 20:i]))
                if prev_l20 > 0:
                    ba20 = (prev_h20 - prev_l20) / prev_l20 * 100.0
                    if ba20 <= dyn_amp_cap and _sf(s["ma_glue"][i - 1], 20.0) <= 9.0:
                        if c_i > prev_h20 * 1.002 and c_i > float(O[i]) and bool(s["vwap_hold"][i]) and (3.2 <= pct_v <= 8.2) and (1.55 <= vr5_v <= 4.5) and ushd_v < 30.0:
                            box_hit = True
                            sm_box[i] = True

        dragon_hit = False
        if is_zt_i and ln >= 5 and _sf(s["gain60"][i], 99.0) < 35.0 and int(s["zt_cnt5"][i]) <= 2:
            r_drg = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, mv=mv)
            if r_drg.get("passed") and est_amt >= dyn_liq_floor and _sf(s["real_turn"][i]) <= dyn_turn_cap:
                dragon_hit = True

        # --- 维度 1：买法 PK（20线上全盘 vs 20线上+暖盘广度） ---
        hit_short_kws = []
        if qi_i >= 2 and est_amt >= dyn_liq_floor:
            hit_short_kws.append("QI_RES23")
        if qi_i >= 2 and prev_di2 and est_amt >= dyn_liq_floor:
            hit_short_kws.append("DI_TO_QI")
        if tu_i >= 2:
            hit_short_kws.append("TU_RES23")
        if go_i >= 2:
            hit_short_kws.append("GONG_RES23")
        if ti_i >= 2:
            hit_short_kws.append("TUI_RES23")
        if xi_i >= 2:
            hit_short_kws.append("XI_RES23")
        if qi_i >= 2 and ln <= 4 and est_amt >= dyn_liq_floor:
            hit_short_kws.append("LOW_LAMP_QI")
        if max_good_res >= 2 and ln >= 5 and est_amt >= dyn_liq_floor:
            hit_short_kws.append("HIGH_LAMP_GOOD")
        if box_hit:
            hit_short_kws.append("BOX_DYN")
        if dragon_hit:
            hit_short_kws.append("DRAGON_DYN")

        env_tags = []
        if bull20_i:
            env_tags.append("BULL20")
        if warm_i:
            env_tags.append("WARM")

        for skw in hit_short_kws:
            for et in env_tags:
                if res_close is not None:
                    _bump_dict_gacc(pk_close, (skw, et, half_i), *res_close)
                df_st = dip_fill.get((skw, et))
                if df_st is None:
                    df_st = [0, 0, 0]
                    dip_fill[(skw, et)] = df_st
                df_st[0] += 1
                if res_dip_std is not None:
                    df_st[1] += 1
                    _bump_dict_gacc(pk_dip, (skw, et, half_i), *res_dip_std)
                elif miss_rocket:
                    df_st[2] += 1

        # --- 维度 1B：次日开盘涨幅切片（验证低开接飞刀熔断线） ---
        if bull20_i and res_dip_raw is not None:
            op_b = _b_open(op1)
            if max_good_res >= 2 and est_amt >= dyn_liq_floor:
                _bump_dict_gacc(open_slice, ("ALL_GOOD", op_b, half_i), *res_dip_raw)
            if qi_i >= 2 and ln <= 4 and est_amt >= dyn_liq_floor:
                _bump_dict_gacc(open_slice, ("LOW_QI", op_b, half_i), *res_dip_raw)
            if box_hit:
                _bump_dict_gacc(open_slice, ("BOX", op_b, half_i), *res_dip_raw)

        # --- 维度 2：市场广度 × 20日线 象限检验 ---
        reg_groups = []
        if max_good_res >= 2 and est_amt >= dyn_liq_floor:
            reg_groups.append("ALL_GOOD")
        if qi_i >= 2 and ln <= 4 and est_amt >= dyn_liq_floor:
            reg_groups.append("LOW_QI")
        if qi_i >= 2 and prev_di2 and est_amt >= dyn_liq_floor:
            reg_groups.append("DI_QI")
        if box_hit:
            reg_groups.append("BOX")
        for rg in reg_groups:
            if res_close is not None:
                _bump_dict_gacc(regime_acc, (rg, "CLOSE", reg_i, half_i), *res_close)
            if res_dip_std is not None:
                _bump_dict_gacc(regime_acc, (rg, "DIP", reg_i, half_i), *res_dip_std)
                if bull20_i:
                    tr_tag = "MA3_UP" if (up_r >= 45.0 and ma3_r >= 45.0) else "MA3_WEAK"
                    _bump_dict_gacc(regime_acc, (rg, "DIP", tr_tag, half_i), *res_dip_std)

        # --- 维度 3：好词 6 维精准度显微镜（仅在 20 线上统计，按前半训练 vs 后半盲测） ---
        if bull20_i and est_amt >= dyn_liq_floor:
            b_lamp = _b_lamp(ln)
            b_p250 = _b_pos250(p250_v)
            b_win = _b_winner(win_v)
            b_scr = _b_scr(scr_v)
            b_pct = _b_pct(pct_v)
            b_shd = _b_shd(ushd_v)
            b_vr5 = _b_vr5(vr5_v)
            b_turn = _b_turn(turn_v)
            b_dev5 = _b_dev5(dev5_v)
            b_cool = _b_cool(cool_gap)
            b_br = "暖盘≥45%" if warm_i else "分化/冰点<45%"

            def _record_micro(gkw, src_lbl):
                dims = [
                    ("SRC", src_lbl),
                    ("LAMP", b_lamp),
                    ("POS", b_p250),
                    ("WIN", b_win),
                    ("SCR", b_scr),
                    ("PCT", b_pct),
                    ("SHD", b_shd),
                    ("VR5", b_vr5),
                    ("TURN", b_turn),
                    ("DEV5", b_dev5),
                    ("COOL", b_cool),
                    ("BR", b_br),
                ]
                if res_dip_std is not None:
                    for dk, dv in dims:
                        _bump_dict_gacc(micro_good, (gkw, "DIP", dk, dv, half_i), *res_dip_std)
                if res_close is not None:
                    for dk, dv in dims:
                        _bump_dict_gacc(micro_good, (gkw, "CLOSE", dk, dv, half_i), *res_close)

            def _src_label(b1, b2, b4, cnt):
                if cnt >= 3:
                    return "3图满血"
                if cnt == 2:
                    if b1 and b2:
                        return "2图(主+资)"
                    if b1 and b4:
                        return "2图(主+雷)"
                    return "2图(资+雷)"
                return "仅主图" if b1 else ("仅资金" if b2 else "仅雷达")

            if qi_i >= 1:
                _record_micro("QI", _src_label(m_qi[i], zj_qi[i], rs_qi[i], qi_i))
            if qi_i >= 1 and prev_di2:
                _record_micro("DI_QI", _src_label(m_qi[i], zj_qi[i], rs_qi[i], qi_i))
            if tu_i >= 1:
                _record_micro("TU", _src_label(m_tu[i], zj_tu[i], rs_tu[i], tu_i))
            if go_i >= 1:
                _record_micro("GONG", _src_label(m_go[i], zj_go[i], rs_go[i], go_i))
            if ti_i >= 1:
                _record_micro("TUI", _src_label(m_ti[i], zj_ti[i], rs_ti[i], ti_i))
            if xi_i >= 1:
                _record_micro("XI", _src_label(m_xi[i], zj_xi[i], rs_xi[i], xi_i))
            if box_hit:
                _record_micro("BOX", "2~3图共振" if max_good_res >= 2 else "纯箱体无共振")

        # --- 维度 4：差词 4 兄弟逃顶精准度显微镜 ---
        if i + 3 < n:
            hi3_r = float(np.max(H[i + 1:i + 4]))
            lo3_r = float(np.min(L[i + 1:i + 4]))
            c1_r = round((float(C[i + 1]) / c_i - 1.0) * 100.0, 2)
            c3_r = round((float(C[i + 3]) / c_i - 1.0) * 100.0, 2)
            mx3_r = round((hi3_r / c_i - 1.0) * 100.0, 2)
            mn3_r = round((lo3_r / c_i - 1.0) * 100.0, 2)

            b_win_r = _b_winner(win_v)
            b_pos_r = _b_pos250(p250_v)
            b_pct_r = _b_bad_pct(pct_v)
            b_vr_r = _b_bad_vr5(vr5_v)

            def _rec_bad(bkw, src_b):
                for dk, dv in [("ALL", "全样本"), ("SRC", src_b), ("WIN", b_win_r), ("POS", b_pos_r), ("PCT", b_pct_r), ("VR5", b_vr_r)]:
                    _bump_dict_bacc(micro_bad, (bkw, dk, dv, half_i), c1_r, c3_r, mx3_r, mn3_r)

            if bad_lei[i]:
                src_lei = "高开砸/假破" if (s["ho_brk"][i] or s["fake_bo"][i]) else ("放量滞涨" if s["stag3"][i] else "盘口核心雷")
                _rec_bad("LEI_MINE", src_lei)
            if bad_luo[i]:
                l_cnt = int(s["m_luo"][i]) + int(s["zj_luo"][i]) + int(s["r_luo"][i])
                src_luo = "2~3图共振落" if l_cnt >= 2 else ("仅主图落" if s["m_luo"][i] else ("仅资金落" if s["zj_luo"][i] else "仅雷达落"))
                _rec_bad("LUO_TOP", src_luo)
            if bad_che[i]:
                src_che = "资金+雷达共振撤" if (s["zj_che"][i] and s["r_che"][i]) else ("仅资金撤" if s["zj_che"][i] else "仅雷达撤")
                _rec_bad("CHE_EXIT", src_che)
            if bad_po[i]:
                p_cnt = int(s["m_po"][i]) + int(s["zj_po"][i]) + int(s["r_po"][i])
                src_po = "2~3图共振破" if p_cnt >= 2 else ("仅主图破" if s["m_po"][i] else ("仅资金破" if s["zj_po"][i] else "仅雷达破"))
                _rec_bad("PO_BRK", src_po)

    # --- 维度 5：升级状态机 PK（尾盘 vs 低吸 × 20线上 vs 20线+暖盘） ---
    sm_masks = {
        "SM_LOW_QI": (sm_low_qi, True, False, bad_all),
        "SM_DI_TO_QI": (sm_di_qi, True, False, bad_core),
        "SM_TUI": (sm_tui, False, False, bad_core),
        "SM_ALL_GOOD": (sm_all_good, True, False, bad_core),
        "SM_BOX_CLEAN": (sm_box, False, True, bad_core),
    }
    sm_out = {}
    for sk, (mask, req_c2, req_cl10, bmask) in sm_masks.items():
        sm_out[sk] = {
            "close_bull": _sim_state_machine_v152(s, mask, bmask, sh_bull20_arr, split_idx, use_dip_buy=False, max_hold_days=5, stop_pct=3.5, require_cool2=req_c2, require_clean10=req_cl10),
            "dip_bull": _sim_state_machine_v152(s, mask, bmask, sh_bull20_arr, split_idx, use_dip_buy=True, max_hold_days=5, stop_pct=3.5, require_cool2=req_c2, require_clean10=req_cl10),
            "dip_warm": _sim_state_machine_v152(s, mask, bmask, warm_arr, split_idx, use_dip_buy=True, max_hold_days=5, stop_pct=3.5, require_cool2=req_c2, require_clean10=req_cl10),
        }

    return {
        "pk_close": pk_close,
        "pk_dip": pk_dip,
        "dip_fill": dip_fill,
        "open_slice": open_slice,
        "regime_acc": regime_acc,
        "micro_good": micro_good,
        "micro_bad": micro_bad,
        "sm": sm_out,
    }


def _calc_sm_t(trades):
    cnt = len(trades)
    if cnt == 0:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "pl": 0.0, "hold": 0.0}
    rets = np.array([t[0] for t in trades], dtype=float)
    holds = np.array([t[1] for t in trades], dtype=float)
    wins, losses = rets[rets > 0], rets[rets <= 0]
    aw = float(np.mean(wins)) if len(wins) else 0.0
    al = float(np.mean(np.abs(losses))) if len(losses) else 0.0
    pl = round(aw / al, 2) if al > 1e-6 else (9.99 if aw > 0 else 0.0)
    return {
        "cnt": cnt,
        "win": round(float(np.mean(rets > 0)) * 100.0, 1),
        "avg": round(float(np.mean(rets)), 2),
        "pl": pl,
        "hold": round(float(np.mean(holds)), 1),
    }


def _sum_halves_gacc(d, key_fn):
    a0 = d.get(key_fn(0))
    a1 = d.get(key_fn(1))
    tot = _new_gacc()
    if a0:
        _merge_gacc(tot, a0)
    if a1:
        _merge_gacc(tot, a1)
    return _fin_gacc(tot), _fin_gacc(a0 or _new_gacc()), _fin_gacc(a1 or _new_gacc())


def _sum_halves_bacc(d, key_fn):
    a0 = d.get(key_fn(0))
    a1 = d.get(key_fn(1))
    tot = _new_bacc()
    if a0:
        _merge_bacc(tot, a0)
    if a1:
        _merge_bacc(tot, a1)
    return _fin_bacc(tot), _fin_bacc(a0 or _new_bacc()), _fin_bacc(a1 or _new_bacc())


def build_report_v152(agg, breadth_stats, stock_cnt, date_min, date_max, split_date, elapsed_s):
    pk_close = agg["pk_close"]
    pk_dip = agg["pk_dip"]
    dip_fill = agg["dip_fill"]
    open_slice = agg["open_slice"]
    regime_acc = agg["regime_acc"]
    micro_good = agg["micro_good"]
    micro_bad = agg["micro_bad"]
    sm_agg = agg["sm"]

    # 维度 1：尾盘买 vs 次日 -1.5% 绿盘低吸 PK
    pk_tables = {}
    for et in ("BULL20", "WARM"):
        rows = []
        for kw in SHORT_KW_ORDER:
            c_all, c_h1, c_h2 = _sum_halves_gacc(pk_close, lambda h: (kw, et, h))
            d_all, d_h1, d_h2 = _sum_halves_gacc(pk_dip, lambda h: (kw, et, h))
            sig_n, fill_n, miss_n = dip_fill.get((kw, et), [0, 0, 0])
            fill_rate = round(fill_n / sig_n * 100.0, 1) if sig_n > 0 else 0.0
            unfill_n = max(sig_n - fill_n, 0)
            miss_rate = round(miss_n / unfill_n * 100.0, 1) if unfill_n > 0 else 0.0
            rows.append({
                "kw": kw, "name": SHORT_KW_CN[kw],
                "sig_n": sig_n, "fill_rate": fill_rate, "miss_rate": miss_rate,
                "c_all": c_all, "c_h1": c_h1, "c_h2": c_h2,
                "d_all": d_all, "d_h1": d_h1, "d_h2": d_h2,
            })
        pk_tables[et] = rows

    # 维度 1B：次日开盘涨幅切片
    open_rows = []
    for grp, gname in [("ALL_GOOD", "全好词共振"), ("LOW_QI", "低灯启(0~4灯)"), ("BOX", "箱体倍阳")]:
        items = []
        for ob, oname in OPEN_BUCKETS:
            o_all, o_h1, o_h2 = _sum_halves_gacc(open_slice, lambda h: (grp, ob, h))
            items.append({"ob": ob, "label": oname, "all": o_all, "h1": o_h1, "h2": o_h2})
        open_rows.append({"grp": grp, "name": gname, "items": items})

    # 维度 2：20日线 × 全主板广度象限
    regime_rows = []
    for rg, rname in [("ALL_GOOD", "全好词共振"), ("LOW_QI", "低灯启(0~4灯)"), ("DI_QI", "底→启接力"), ("BOX", "箱体倍阳")]:
        q_list = []
        for rcode in REGIME_ORDER + ["MA3_UP", "MA3_WEAK"]:
            lbl = REGIME_CN.get(rcode, "📈 暖盘+3日广度均≥45%" if rcode == "MA3_UP" else "📉 20线上但3日广度偏弱")
            c_all, c_h1, c_h2 = _sum_halves_gacc(regime_acc, lambda h: (rg, "CLOSE", rcode, h))
            d_all, d_h1, d_h2 = _sum_halves_gacc(regime_acc, lambda h: (rg, "DIP", rcode, h))
            q_list.append({
                "code": rcode, "label": lbl,
                "c_all": c_all, "c_h1": c_h1, "c_h2": c_h2,
                "d_all": d_all, "d_h1": d_h1, "d_h2": d_h2,
            })
        regime_rows.append({"grp": rg, "name": rname, "quads": q_list})

    # 维度 3：好词 6 维精准度显微镜
    dim_meta = [
        ("SRC", "1. 来源图(主/资/雷/共振)", ["仅主图", "仅资金", "仅雷达", "2图(主+资)", "2图(主+雷)", "2图(资+雷)", "3图满血", "纯箱体无共振", "2~3图共振"]),
        ("LAMP", "2. 六灯分层", ["0~3灯", "4灯", "5~6灯"]),
        ("BR", "3. 市场广度", ["暖盘≥45%", "分化/冰点<45%"]),
        ("POS", "4. 250日位置分位", ["低位≤30%", "中低30~55%", "中高>55%"]),
        ("WIN", "5. 筹码获利盘", ["获利≤35%", "获利35~70%", "获利70~90%", "获利>90%"]),
        ("SCR", "6. 筹峰集中度", ["极集中≤15", "集中15~24", "分散>24"]),
        ("PCT", "7. 触发日涨幅", ["涨<2%", "涨2~4.5%", "涨4.5~7.5%", "涨≥7.5%"]),
        ("SHD", "8. 上影线占比", ["光头<15%", "短影15~30%", "长影≥30%"]),
        ("VR5", "9. 5日量比", ["缩平量<1.2", "温和1.2~2.2", "倍量2.2~3.5", "爆量≥3.5"]),
        ("TURN", "10. 当日换手率", ["换手<3%", "换手3~8%", "换手8~15%", "换手≥15%"]),
        ("DEV5", "11. 5日线ATR乖离", ["贴5线≤0.6", "正常0.6~1.5", "乖离>1.5"]),
        ("COOL", "12. 差词空仓冷却", ["刚出差词1~2日", "冷却3~15日再启", "干净>15日无差词"]),
    ]
    micro_good_tables = {}
    for gkw, gname in MICRO_GOOD_KEYS:
        d_rows = []
        for dk, dtitle, b_order in dim_meta:
            b_items = []
            for bv in b_order:
                d_all, d_h1, d_h2 = _sum_halves_gacc(micro_good, lambda h: (gkw, "DIP", dk, bv, h))
                c_all, c_h1, c_h2 = _sum_halves_gacc(micro_good, lambda h: (gkw, "CLOSE", dk, bv, h))
                if d_all["cnt"] > 0 or c_all["cnt"] > 0:
                    b_items.append({
                        "bucket": bv,
                        "dip_all": d_all, "dip_h1": d_h1, "dip_h2": d_h2,
                        "cls_all": c_all, "cls_h1": c_h1, "cls_h2": c_h2,
                    })
            if b_items:
                d_rows.append({"dim": dk, "title": dtitle, "items": b_items})
        micro_good_tables[gkw] = {"name": gname, "dims": d_rows}

    # 维度 4：差词 4 兄弟逃顶显微镜
    bad_dim_meta = [
        ("ALL", "0. 全样本基线", ["全样本"]),
        ("SRC", "1. 来源图拆解", ["高开砸/假破", "放量滞涨", "盘口核心雷", "仅主图落", "仅资金落", "仅雷达落", "2~3图共振落", "仅资金撤", "仅雷达撤", "资金+雷达共振撤", "仅主图破", "仅资金破", "仅雷达破", "2~3图共振破"]),
        ("WIN", "2. 获利盘分位", ["获利≤35%", "获利35~70%", "获利70~90%", "获利>90%"]),
        ("POS", "3. 250日位置", ["低位≤30%", "中低30~55%", "中高>55%"]),
        ("PCT", "4. 当日涨跌", ["阴跌≤-2%", "微绿-2~0%", "收红≥0%"]),
        ("VR5", "5. 成交量比", ["缩量<1.0", "平量1.0~1.8", "放量≥1.8"]),
    ]
    micro_bad_tables = {}
    for bkw in RISK_KW_ORDER:
        d_rows = []
        for dk, dtitle, b_order in bad_dim_meta:
            b_items = []
            for bv in b_order:
                b_all, b_h1, b_h2 = _sum_halves_bacc(micro_bad, lambda h: (bkw, dk, bv, h))
                if b_all["cnt"] > 0:
                    b_items.append({"bucket": bv, "all": b_all, "h1": b_h1, "h2": b_h2})
            if b_items:
                d_rows.append({"dim": dk, "title": dtitle, "items": b_items})
        micro_bad_tables[bkw] = {"name": RISK_KW_CN[bkw], "dims": d_rows}

    # 维度 5：升级状态机 PK
    sm_rows = []
    for sk, sname in SM_STRATS:
        d = sm_agg[sk]
        sm_rows.append({
            "key": sk, "name": sname,
            "close_bull": _calc_sm_t(d["close_bull"]),
            "dip_bull": _calc_sm_t(d["dip_bull"]),
            "dip_warm": _calc_sm_t(d["dip_warm"]),
            "dip_warm_h1": _calc_sm_t([t for t in d["dip_warm"] if t[2] == 0]),
            "dip_warm_h2": _calc_sm_t([t for t in d["dip_warm"] if t[2] == 1]),
        })

    return {
        "meta": {
            "update_time": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
            "stock_cnt": stock_cnt,
            "date_range": f"{date_min} ~ {date_max}",
            "split_date": split_date,
            "elapsed_s": round(elapsed_s, 1),
            "breadth_stats": breadth_stats,
        },
        "pk_tables": pk_tables,
        "open_rows": open_rows,
        "regime_rows": regime_rows,
        "micro_good": micro_good_tables,
        "micro_bad": micro_bad_tables,
        "sm_rows": sm_rows,
    }


def build_ai_static_digest_v152(report):
    """精炼完整的静态数据总表（零截断，发链接给 AI 即可 100% 直读并敲定 V15.3 关键词提纯公式）"""
    m = report["meta"]
    bs = m["breadth_stats"]
    def _f(v):
        return f"{float(v or 0.0):+.2f}%"
    lines = []
    lines.append(
        f"<h3>[V15.2 完整静态数据总表] 更新:{m['update_time']} | 股票:{m['stock_cnt']}只 | 区间:{m['date_range']} | "
        f"训练/盲测切分:{m['split_date']} | 广度天数(普涨{bs['hot']}/暖盘{bs['warm']}/分化{bs['div']}/冰点{bs['ice']}/20线下{bs['bear']})</h3>"
    )

    # 维度 1
    for et, et_cn in [("BULL20", "20线上全盘"), ("WARM", "20线上+暖盘广度(涨≥45%)")]:
        lines.append(f"<h4>[维度1-{et}: {et_cn} · 尾盘买 vs 次日-1.5%绿盘低吸(卖法8 X8 & T3)]</h4><ul>")
        for r in report["pk_tables"][et]:
            ca, da, dh1, dh2 = r["c_all"], r["d_all"], r["d_h1"], r["d_h2"]
            lines.append(
                f"<li>{r['name']} | 信号{r['sig_n']}/低吸成交率{r['fill_rate']}%/踏空大肉{r['miss_rate']}% | "
                f"尾盘X8:{_f(ca['x8'])}(胜{ca['win']}%/比{ca['pl']}/T3 {_f(ca['t3'])}) | "
                f"低吸X8:{_f(da['x8'])}(胜{da['win']}%/比{da['pl']}/T1 {_f(da['t1'])}/T2 {_f(da['t2'])}/T3 {_f(da['t3'])}/T5 {_f(da['t5'])}/摸3:{da['pop3']}%/坑35:{da['pit3']}%) | "
                f"低吸双半场:前{_f(dh1['x8'])}({dh1['cnt']}笔)/后{_f(dh2['x8'])}({dh2['cnt']}笔)</li>"
            )
        lines.append("</ul>")

    # 维度 1B
    lines.append("<h4>[维度1B: 次日开盘涨幅切片(20线上·回踩-1.5%绿盘低吸 X8 均益)]</h4><ul>")
    for g in report["open_rows"]:
        pts = [f"{it['label']}:全{_f(it['all']['x8'])}(胜{it['all']['win']}%/{it['all']['cnt']}笔·前{_f(it['h1']['x8'])}/后{_f(it['h2']['x8'])})" for it in g["items"]]
        lines.append(f"<li>{g['name']} | " + " | ".join(pts) + "</li>")
    lines.append("</ul>")

    # 维度 2
    lines.append("<h4>[维度2: 20日线 × 全主板广度象限(尾盘X8 vs 低吸X8 · 前半训练 vs 后半盲测)]</h4><ul>")
    for g in report["regime_rows"]:
        pts = []
        for q in g["quads"]:
            ca, da = q["c_all"], q["d_all"]
            pts.append(
                f"{q['code']}:尾盘{_f(ca['x8'])}({ca['cnt']}笔) / 低吸{_f(da['x8'])}(胜{da['win']}%/前{_f(q['d_h1']['x8'])}/后{_f(q['d_h2']['x8'])}/{da['cnt']}笔)"
            )
        lines.append(f"<li>{g['name']} | " + " | ".join(pts) + "</li>")
    lines.append("</ul>")

    # 维度 3：好词 6 维显微镜（重点展示低吸 X8 与尾盘 T3 的前后半场对照）
    lines.append("<h4>[维度3: 好词6维精准度显微镜(20线上 · 低吸X8为主 / 附尾盘T3 · 前半训练 vs 后半盲测)]</h4>")
    for gkw, gname in MICRO_GOOD_KEYS:
        tbl = report["micro_good"][gkw]
        lines.append(f"<h5>{gname}</h5><ul>")
        for dim in tbl["dims"]:
            pts = []
            for it in dim["items"]:
                da, d1, d2 = it["dip_all"], it["dip_h1"], it["dip_h2"]
                ca = it["cls_all"]
                pts.append(
                    f"{it['bucket']}:低吸X8 {_f(da['x8'])}(胜{da['win']}%/前{_f(d1['x8'])}/后{_f(d2['x8'])}/{da['cnt']}笔)·尾盘T3 {_f(ca['t3'])}({ca['cnt']}笔)"
                )
            lines.append(f"<li>{dim['title']} | " + " | ".join(pts) + "</li>")
        lines.append("</ul>")

    # 维度 4：差词 4 兄弟逃顶显微镜
    lines.append("<h4>[维度4: 差词4兄弟逃顶显微镜(3日逃顶率/避大跌4%/卖飞率/3日均变动 · 前后半场)]</h4>")
    for bkw in RISK_KW_ORDER:
        tbl = report["micro_bad"][bkw]
        lines.append(f"<h5>{tbl['name']}</h5><ul>")
        for dim in tbl["dims"]:
            pts = []
            for it in dim["items"]:
                a, h1, h2 = it["all"], it["h1"], it["h2"]
                pts.append(
                    f"{it['bucket']}:逃{a['esc3']}%/避4:{a['save4']}%/卖飞{a['fly3']}%/3日{_f(a['c3'])}(前逃{h1['esc3']}%飞{h1['fly3']}%/后逃{h2['esc3']}%飞{h2['fly3']}%/{a['cnt']}笔)"
                )
            lines.append(f"<li>{dim['title']} | " + " | ".join(pts) + "</li>")
        lines.append("</ul>")

    # 维度 5：状态机升级 PK
    def _sm(o):
        return f"{_f(o['avg'])}(胜{o['win']}%/比{o['pl']}/{o['hold']}天/{o['cnt']}笔)"
    lines.append("<h4>[维度5: 状态机升级PK(5日封顶+-3.5%止损 · 尾盘20线 vs 低吸20线 vs 低吸暖盘)]</h4><ul>")
    for r in report["sm_rows"]:
        lines.append(
            f"<li>{r['name']} | 尾盘20线:{_sm(r['close_bull'])} | 低吸20线:{_sm(r['dip_bull'])} | "
            f"低吸暖盘:{_sm(r['dip_warm'])} | 暖盘双半场:前{_sm(r['dip_warm_h1'])} / 后{_sm(r['dip_warm_h2'])}</li>"
        )
    lines.append("</ul>")
    return "\n".join(lines)


HTML_TEMPLATE_V152 = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>V15.2 绿盘低吸 · 全主板广度 · 关键词6维精准度显微镜</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #090d16; color: #e2e8f0; padding: 10px; line-height: 1.5; }
    .wrap { max-width: 1580px; margin: 0 auto; }
    .hero { background: linear-gradient(135deg, #131c31, #0b111e); border: 1px solid #26344d; border-radius: 14px; padding: 14px 16px; margin-bottom: 12px; }
    .hero-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }
    h1 { margin: 0; font-size: 18px; color: #facc15; }
    .sub { font-size: 12px; color: #94a3b8; margin-top: 4px; }
    .nav-btns { display: flex; gap: 8px; flex-wrap: wrap; }
    .btn { text-decoration: none; padding: 7px 12px; border-radius: 8px; font-size: 12px; font-weight: 700; display: inline-block; border: none; cursor: pointer; }
    .btn-gold { background: #eab308; color: #0f172a; }
    .btn-blue { background: #1d4ed8; color: #fff; }
    .btn-green { background: #059669; color: #fff; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 10px; }
    @media (max-width: 680px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 9px 10px; text-align: center; }
    .kpi .k { font-size: 11px; color: #94a3b8; }
    .kpi .v { font-size: 16px; font-weight: 800; color: #38bdf8; margin-top: 2px; }
    .sec { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 14px; margin-bottom: 12px; }
    .sec h2 { margin: 0 0 6px 0; font-size: 15px; color: #facc15; }
    .sec .tip { font-size: 11.8px; color: #94a3b8; margin-bottom: 9px; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 9px; margin-bottom: 8px; }
    table { width: 100%; border-collapse: collapse; min-width: 860px; font-size: 12px; }
    th, td { padding: 7px 7px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #162033; color: #cbd5e1; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; position: sticky; left: 0; background: #131c2e; z-index: 1; font-weight: 700; }
    th:first-child { background: #162033; z-index: 2; }
    .good { color: #4ade80; font-weight: 800; }
    .bad { color: #f87171; font-weight: 800; }
    .warn { color: #fbbf24; font-weight: 800; }
    .hi { color: #38bdf8; font-weight: 800; }
    .dim { font-size: 10.5px; color: #94a3b8; display: block; }
    .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 9px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .dim-hd { font-size: 12.5px; font-weight: 800; color: #38bdf8; margin: 10px 0 5px 0; }
  </style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div class="hero-top">
      <div>
        <h1>🔬 V15.2 次日 -1.5% 绿盘低吸 · 全主板广度滤网 · 关键词 6 维精准度显微镜</h1>
        <div class="sub" id="metaSub">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="btn btn-gold" href="./index.html">← 返回实盘看板</a>
        <a class="btn btn-blue" href="./forward.html">📊 永久前向追踪池</a>
        <button class="btn btn-green" onclick="copyAiDigest(this)">📋 一键复制全表给AI</button>
      </div>
    </div>
    <div class="kpi-grid" id="kpiGrid"></div>
  </div>

  <div class="sec">
    <h2>一、买法正面 PK：T0 尾盘买 vs 次日 -1.5% 绿盘低吸（配卖法8 X8 · 严格双半场检验）</h2>
    <div class="tip">低吸严格撮合：次日开盘在 -3.5%~+3.5% 且盘中最低价触及昨收 -1.5% 才按 min(开盘, -1.5%) 成交（扣除双边 0.20% 费用），同步公开真实成交率与踏空大肉率。</div>
    <div class="tabs">
      <button class="tab active" onclick="showPk('WARM', this)">☀️ 20线上 + 暖盘广度(涨≥45%)</button>
      <button class="tab" onclick="showPk('BULL20', this)">🌐 仅20线上(不限广度)</button>
      <button class="tab" onclick="showOpenSlice(this)">🔪 次日开盘涨幅切片(测低开熔断线)</button>
    </div>
    <div class="tbl-box" id="dim1Box"></div>
  </div>

  <div class="sec">
    <h2>二、大盘 20 日线 × 全主板真实广度 四象限滤网（揪出后半段退潮元凶）</h2>
    <div class="tip">基于 1600 只主板股逐日严格因果重建历史涨跌广度，验证“权重托在20线上但全主板分化/冰点”是否正是后半段亏损根源。</div>
    <div class="tabs" id="regTabs"></div>
    <div class="tbl-box" id="dim2Box"></div>
  </div>

  <div class="sec">
    <h2>三、好词 6 维精准度显微镜（前半段训练 vs 后半段盲测 · 专供重塑通达信/Python关键词公式）</h2>
    <div class="tip">逐词解剖来源图、六灯、250日位置、获利盘、筹峰、当日涨幅、上影、量比、换手、均线乖离、差词冷却。只有<b>前半段与后半段同步变强</b>的物理边界才准写进 V15.3 关键词公式！</div>
    <div class="tabs" id="goodMicroTabs"></div>
    <div id="dim3Box"></div>
  </div>

  <div class="sec">
    <h2>四、差词（雷 / 落 / 撤 / 破）逃顶显微镜（提纯真逃顶、砍掉洗盘卖飞）</h2>
    <div class="tip">拆解每个差词在不同来源图、获利盘、位置、量比下的 3 日逃顶率、避大跌(-4%)率与卖飞率，精准区分高位真派发与低位缩量假洗盘。</div>
    <div class="tabs" id="badMicroTabs"></div>
    <div id="dim4Box"></div>
  </div>

  <div class="sec">
    <h2>五、升级版状态机 PK（尾盘 20 线 vs 低吸 20 线 vs 低吸暖盘 · 5日封顶+-3.5%止损）</h2>
    <div class="tip">结合 V15.1 冷却规律（底启/低灯启要求差词冷却≥2天；箱体倍阳要求10日无差词干净突破），验证叠加低吸与暖盘广度后的双半场表现。</div>
    <div class="tbl-box" id="dim5Box"></div>
  </div>

  <details class="sec" id="aiStaticDigest">
    <summary style="cursor:pointer;font-size:13px;font-weight:800;color:#38bdf8;">🤖 AI直读静态完整数据总表（直接发本网页链接给AI即可 100% 自动读取并定夺 V15.3 关键词公式）</summary>
    <div style="margin-top:8px;font-size:11.5px;color:#cbd5e1;line-height:1.6;">
__AI_STATIC_DIGEST__
    </div>
  </details>
</div>
<script>
const R = __REPORT_JSON__;
function clsS(v) { return v > 0 ? "good" : (v < 0 ? "bad" : ""); }
function fmtS(v) { return (v > 0 ? "+" : "") + Number(v || 0).toFixed(2) + "%"; }

(function renderHeader() {
  const m = R.meta, bs = m.breadth_stats;
  document.getElementById("metaSub").textContent =
    `更新 ${m.update_time} ｜ 主板(15~500亿) ${m.stock_cnt} 只 ｜ ${m.date_range}（前训练/后盲测切分 ${m.split_date}） ｜ 广度天数：普涨${bs.hot}/暖盘${bs.warm}/分化${bs.div}/冰点${bs.ice}/20线下${bs.bear} ｜ 耗时 ${m.elapsed_s}s`;
  const warmPk = R.pk_tables.WARM || [];
  const bestDip = [...warmPk].filter(x => x.d_all.cnt >= 50).sort((a, b) => b.d_all.x8 - a.d_all.x8)[0] || { name: "-", d_all: {} };
  const dualWin = warmPk.filter(x => x.d_all.cnt >= 50 && x.d_h1.x8 > 0 && x.d_h2.x8 > 0).length;
  const bestSm = [...(R.sm_rows || [])].sort((a, b) => (b.dip_warm.avg || -99) - (a.dip_warm.avg || -99))[0] || { name: "-", dip_warm: {} };
  document.getElementById("kpiGrid").innerHTML = `
    <div class="kpi"><div class="k">暖盘低吸冠军(卖法8 X8)</div><div class="v good">${(bestDip.name || "-").slice(0, 10)} ${fmtS(bestDip.d_all.x8)}</div></div>
    <div class="kpi"><div class="k">暖盘低吸双半场正期望词数</div><div class="v hi">${dualWin} / ${warmPk.length} 类</div></div>
    <div class="kpi"><div class="k">冠军状态机(低吸+暖盘)</div><div class="v good">${(bestSm.name || "-").slice(0, 10)} ${fmtS(bestSm.dip_warm.avg)}</div></div>
    <div class="kpi"><div class="k">20线上但广度分化/冰点占比</div><div class="v warn">${Math.round((bs.div + bs.ice) / Math.max(bs.hot + bs.warm + bs.div + bs.ice, 1) * 100)}% (${bs.div + bs.ice}天)</div></div>
  `;
})();

function showPk(et, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const rows = R.pk_tables[et] || [];
  document.getElementById("dim1Box").innerHTML = `<table><thead><tr>
    <th>好词 / 形态</th><th>信号/成交率/踏空</th>
    <th>T0尾盘买 · X8(胜/比)</th>
    <th>T+1绿盘-1.5% · X8(胜/比)</th>
    <th>低吸 T+1 / T+2 / T+3 / T+5</th>
    <th>低吸 前半段(训练)</th><th>低吸 后半段(盲测)</th><th>双半场定性</th>
  </tr></thead><tbody>${rows.map(r => {
    const dual = r.d_h1.x8 > 0 && r.d_h2.x8 > 0 && r.d_all.cnt >= 50;
    return `<tr>
      <td>${r.name}</td>
      <td>${r.sig_n}笔<span class="dim">成${r.fill_rate}% · 踏空${r.miss_rate}%</span></td>
      <td class="${clsS(r.c_all.x8)}">${fmtS(r.c_all.x8)}<span class="dim">胜${r.c_all.win}% · 比${r.c_all.pl} · ${r.c_all.cnt}笔</span></td>
      <td class="${clsS(r.d_all.x8)}">${fmtS(r.d_all.x8)}<span class="dim">胜${r.d_all.win}% · 比${r.d_all.pl} · ${r.d_all.cnt}笔</span></td>
      <td><span class="${clsS(r.d_all.t1)}">${fmtS(r.d_all.t1)}</span> / <span class="${clsS(r.d_all.t2)}">${fmtS(r.d_all.t2)}</span> / <span class="${clsS(r.d_all.t3)}">${fmtS(r.d_all.t3)}</span> / <span class="${clsS(r.d_all.t5)}">${fmtS(r.d_all.t5)}</span><span class="dim">摸3%:${r.d_all.pop3}% · 坑-3.5%:${r.d_all.pit3}%</span></td>
      <td class="${clsS(r.d_h1.x8)}">${fmtS(r.d_h1.x8)}<span class="dim">胜${r.d_h1.win}% · ${r.d_h1.cnt}笔</span></td>
      <td class="${clsS(r.d_h2.x8)}">${fmtS(r.d_h2.x8)}<span class="dim">胜${r.d_h2.win}% · ${r.d_h2.cnt}笔</span></td>
      <td class="${dual ? 'good' : 'warn'}">${dual ? '🏆 双半场稳赢' : '待提纯'}</td>
    </tr>`;
  }).join("")}</tbody></table>`;
}

function showOpenSlice(btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const rows = R.open_rows || [];
  let html = "";
  rows.forEach(g => {
    html += `<div class="dim-hd">${g.name} · 次日开盘涨幅切片（回踩-1.5%成交 · 卖法8 X8）</div><table><thead><tr>
      <th>次日开盘区间</th><th>全周期 X8(胜率/盈亏比/笔数)</th><th>前半段(训练)</th><th>后半段(盲测)</th><th>T+2 / T+3</th>
    </tr></thead><tbody>${g.items.map(it => `<tr>
      <td>${it.label}</td>
      <td class="${clsS(it.all.x8)}">${fmtS(it.all.x8)}<span class="dim">胜${it.all.win}% · 比${it.all.pl} · ${it.all.cnt}笔</span></td>
      <td class="${clsS(it.h1.x8)}">${fmtS(it.h1.x8)}<span class="dim">${it.h1.cnt}笔</span></td>
      <td class="${clsS(it.h2.x8)}">${fmtS(it.h2.x8)}<span class="dim">${it.h2.cnt}笔</span></td>
      <td><span class="${clsS(it.all.t2)}">${fmtS(it.all.t2)}</span> / <span class="${clsS(it.all.t3)}">${fmtS(it.all.t3)}</span></td>
    </tr>`).join("")}</tbody></table>`;
  });
  document.getElementById("dim1Box").innerHTML = html;
}

(function initRegime() {
  const tabs = document.getElementById("regTabs");
  tabs.innerHTML = R.regime_rows.map((g, idx) =>
    `<button class="tab ${idx === 0 ? 'active' : ''}" onclick="showRegime(${idx}, this)">${g.name}</button>`
  ).join("");
  showRegime(0);
})();

function showRegime(idx, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const g = R.regime_rows[idx];
  document.getElementById("dim2Box").innerHTML = `<table><thead><tr>
    <th>市场状态象限</th><th>尾盘买 X8(笔数)</th><th>-1.5%低吸 X8(胜率/比/笔数)</th><th>低吸 前半段(训练)</th><th>低吸 后半段(盲测)</th>
  </tr></thead><tbody>${g.quads.map(q => `<tr>
    <td>${q.label}</td>
    <td class="${clsS(q.c_all.x8)}">${fmtS(q.c_all.x8)}<span class="dim">胜${q.c_all.win}% · ${q.c_all.cnt}笔</span></td>
    <td class="${clsS(q.d_all.x8)}">${fmtS(q.d_all.x8)}<span class="dim">胜${q.d_all.win}% · 比${q.d_all.pl} · ${q.d_all.cnt}笔</span></td>
    <td class="${clsS(q.d_h1.x8)}">${fmtS(q.d_h1.x8)}<span class="dim">${q.d_h1.cnt}笔</span></td>
    <td class="${clsS(q.d_h2.x8)}">${fmtS(q.d_h2.x8)}<span class="dim">${q.d_h2.cnt}笔</span></td>
  </tr>`).join("")}</tbody></table>`;
}

(function initGoodMicro() {
  const keys = Object.keys(R.micro_good);
  document.getElementById("goodMicroTabs").innerHTML = keys.map((k, idx) =>
    `<button class="tab ${idx === 0 ? 'active' : ''}" onclick="showGoodMicro('${k}', this)">${R.micro_good[k].name}</button>`
  ).join("");
  if (keys.length) showGoodMicro(keys[0]);
})();

function showGoodMicro(gkw, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const tbl = R.micro_good[gkw];
  let html = "";
  tbl.dims.forEach(dim => {
    html += `<div class="dim-hd">${dim.title}</div><div class="tbl-box"><table><thead><tr>
      <th>物理条件切片</th><th>-1.5%低吸 X8(胜/比/笔数)</th><th>低吸 前半(训练)</th><th>低吸 后半(盲测)</th><th>低吸 T+3</th><th>尾盘买 T+3(笔数)</th>
    </tr></thead><tbody>${dim.items.map(it => {
      const da = it.dip_all, d1 = it.dip_h1, d2 = it.dip_h2, ca = it.cls_all;
      return `<tr>
        <td>${it.bucket}</td>
        <td class="${clsS(da.x8)}">${fmtS(da.x8)}<span class="dim">胜${da.win}% · 比${da.pl} · ${da.cnt}笔</span></td>
        <td class="${clsS(d1.x8)}">${fmtS(d1.x8)}<span class="dim">${d1.cnt}笔</span></td>
        <td class="${clsS(d2.x8)}">${fmtS(d2.x8)}<span class="dim">${d2.cnt}笔</span></td>
        <td class="${clsS(da.t3)}">${fmtS(da.t3)}<span class="dim">摸3%:${da.pop3}%</span></td>
        <td class="${clsS(ca.t3)}">${fmtS(ca.t3)}<span class="dim">${ca.cnt}笔</span></td>
      </tr>`;
    }).join("")}</tbody></table></div>`;
  });
  document.getElementById("dim3Box").innerHTML = html;
}

(function initBadMicro() {
  const keys = Object.keys(R.micro_bad);
  document.getElementById("badMicroTabs").innerHTML = keys.map((k, idx) =>
    `<button class="tab ${idx === 0 ? 'active' : ''}" onclick="showBadMicro('${k}', this)">${R.micro_bad[k].name}</button>`
  ).join("");
  if (keys.length) showBadMicro(keys[0]);
})();

function showBadMicro(bkw, btn) {
  if (btn) { btn.parentNode.querySelectorAll(".tab").forEach(b => b.classList.remove("active")); btn.classList.add("active"); }
  const tbl = R.micro_bad[bkw];
  let html = "";
  tbl.dims.forEach(dim => {
    html += `<div class="dim-hd">${dim.title}</div><div class="tbl-box"><table><thead><tr>
      <th>触发条件切片</th><th>样本数</th><th>次日跌率</th><th>3日真逃顶率</th><th>3日避大跌(-4%)</th><th>3日卖飞率</th><th>3日均变动</th><th>前/后半逃顶与卖飞</th>
    </tr></thead><tbody>${dim.items.map(it => {
      const a = it.all, h1 = it.h1, h2 = it.h2;
      return `<tr>
        <td>${it.bucket}</td><td>${a.cnt}</td>
        <td class="warn">${a.dn1}%</td><td class="good">${a.esc3}%</td><td class="hi">${a.save4}%</td>
        <td class="bad">${a.fly3}%</td><td class="${a.c3 < 0 ? 'good' : 'bad'}">${fmtS(a.c3)}</td>
        <td><span class="dim">前:逃${h1.esc3}%/飞${h1.fly3}% · 后:逃${h2.esc3}%/飞${h2.fly3}%</span></td>
      </tr>`;
    }).join("")}</tbody></table></div>`;
  });
  document.getElementById("dim4Box").innerHTML = html;
}

(function renderSm() {
  const cell = (o) => !o || !o.cnt ? `<span class="dim">-</span>` :
    `<span class="${clsS(o.avg)}">${fmtS(o.avg)}</span><span class="dim">胜${o.win}% · 比${o.pl} · ${o.hold}天 · ${o.cnt}笔</span>`;
  document.getElementById("dim5Box").innerHTML = `<table><thead><tr>
    <th>状态机策略（5天封顶 + -3.5%紧止损）</th><th>尾盘买(20线上)</th><th>-1.5%低吸(20线上)</th><th>-1.5%低吸(20线+暖盘)</th><th>暖盘低吸·前半(训练)</th><th>暖盘低吸·后半(盲测)</th>
  </tr></thead><tbody>${R.sm_rows.map(r => `<tr>
    <td>${r.name}</td>
    <td>${cell(r.close_bull)}</td><td>${cell(r.dip_bull)}</td><td>${cell(r.dip_warm)}</td>
    <td>${cell(r.dip_warm_h1)}</td><td>${cell(r.dip_warm_h2)}</td>
  </tr>`).join("")}</tbody></table>`;
})();

function copyAiDigest(btn) {
  const el = document.getElementById("aiStaticDigest");
  const txt = el ? el.innerText.trim() : "";
  if (!txt) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => {
      btn.textContent = "✅ 已复制！直接粘贴给AI";
      setTimeout(() => { btn.textContent = "📋 一键复制全表给AI"; }, 2500);
    }).catch(() => {});
  }
}

showPk("WARM");
</script>
</body>
</html>
"""


def main():
    t0 = time.time()
    print(f"🚀 启动 V15.2 绿盘低吸 + 全主板广度 + 关键词6维精准度显微镜（{BT_MAX_STOCKS}只 × {BT_DAYS}日）...", flush=True)
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=BT_DAYS)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return
    idx_dates = sorted(idx_map.keys())
    idx_closes = [float(idx_map[d][4]) for d in idx_dates]
    sh_bull20_map = {}
    for idx_i, d in enumerate(idx_dates):
        if idx_i < 19:
            sh_bull20_map[d] = True
        else:
            ma20 = sum(idx_closes[idx_i - 19:idx_i + 1]) / 20.0
            sh_bull20_map[d] = bool(idx_closes[idx_i] >= ma20)

    v98.preload_peer_benchmarks(days=BT_DAYS)
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)

    pool_q = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if 15.0 <= mv <= 500.0 and q.get("close", 0.0) >= 2.2:
            pool_q.append(q)
    random.Random(42).shuffle(pool_q)
    target_q = pool_q[:BT_MAX_STOCKS]

    split_date = idx_dates[len(idx_dates) // 2] if len(idx_dates) >= 20 else idx_info["date"]
    date_min = idx_dates[min(65, len(idx_dates) - 1)] if idx_dates else ""
    date_max = idx_dates[-1] if idx_dates else ""

    # ========== 阶段一：并发拉取全量 K 线，严格因果重建 2 年全主板真实广度库 ==========
    print(f"阶段一：拉取 {len(target_q)} 只主板历史 K 线并重建逐日真实广度库...", flush=True)
    loaded_pairs = []
    day_stat = {}  # date -> [total, up, dt]

    def _fetch_one(q):
        df = v98.fetch_qq_kline(q["symbol"], days=BT_DAYS, qfq=True)
        if df.empty or len(df) < 95:
            return None
        return (q, df)

    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(_fetch_one, q) for q in target_q]
        for idx_f, fut in enumerate(as_completed(futs), start=1):
            pair = fut.result()
            if pair is not None:
                q, df = pair
                loaded_pairs.append(pair)
                c_arr = df["close"].to_numpy(dtype=float)
                d_list = df["date"].tolist()
                for k in range(1, len(c_arr)):
                    pc = c_arr[k - 1]
                    if pc <= 0:
                        continue
                    pct_v = (c_arr[k] - pc) / pc * 100.0
                    d_str = d_list[k]
                    st = day_stat.get(d_str)
                    if st is None:
                        st = [0, 0, 0]
                        day_stat[d_str] = st
                    st[0] += 1
                    if pct_v > 0.05:
                        st[1] += 1
                    if pct_v <= -9.80:
                        st[2] += 1
            if idx_f % 400 == 0 or idx_f == len(target_q):
                print(f"  阶段一进度：{idx_f}/{len(target_q)} 只 ｜ 有效 {len(loaded_pairs)} 只（{time.time() - t0:.1f}s）", flush=True)

    breadth_map = {}
    breadth_stats = {"hot": 0, "warm": 0, "div": 0, "ice": 0, "bear": 0}
    up_hist = []
    for d in sorted(day_stat.keys()):
        tot, up_c, dt_c = day_stat[d]
        up_r = round(up_c / tot * 100.0, 1) if tot >= 150 else 50.0
        dt_r = round(dt_c / tot * 100.0, 2) if tot >= 150 else 0.0
        up_hist.append(up_r)
        ma3_r = round(sum(up_hist[-3:]) / len(up_hist[-3:]), 1)
        breadth_map[d] = (up_r, dt_r, ma3_r)
        if d >= date_min:
            rc = _regime_code(bool(sh_bull20_map.get(d, True)), up_r, dt_r)
            if rc == "BULL_HOT":
                breadth_stats["hot"] += 1
            elif rc == "BULL_WARM":
                breadth_stats["warm"] += 1
            elif rc == "BULL_DIV":
                breadth_stats["div"] += 1
            elif rc == "BULL_ICE":
                breadth_stats["ice"] += 1
            else:
                breadth_stats["bear"] += 1

    print(f"广度库就绪（普涨{breadth_stats['hot']}/暖盘{breadth_stats['warm']}/分化{breadth_stats['div']}/冰点{breadth_stats['ice']}/20线下{breadth_stats['bear']}），进入阶段二全维显微镜剖析...", flush=True)

    # ========== 阶段二：并发跑 6 维显微镜 + 低吸撮合 + 状态机 ==========
    agg = {
        "pk_close": {}, "pk_dip": {}, "dip_fill": {},
        "open_slice": {}, "regime_acc": {},
        "micro_good": {}, "micro_bad": {},
        "sm": {sk: {"close_bull": [], "dip_bull": [], "dip_warm": []} for sk, _ in SM_STRATS},
    }

    def _merge_dict_g(dst, src):
        for k, v in src.items():
            cur = dst.get(k)
            if cur is None:
                dst[k] = list(v)
            else:
                _merge_gacc(cur, v)

    def _merge_dict_b(dst, src):
        for k, v in src.items():
            cur = dst.get(k)
            if cur is None:
                dst[k] = list(v)
            else:
                _merge_bacc(cur, v)

    done_cnt = 0
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [
            ex.submit(analyze_stock_v152, q, df, idx_map, sh_bull20_map, breadth_map, split_date)
            for q, df in loaded_pairs
        ]
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res:
                    _merge_dict_g(agg["pk_close"], res["pk_close"])
                    _merge_dict_g(agg["pk_dip"], res["pk_dip"])
                    for k, v in res["dip_fill"].items():
                        cur = agg["dip_fill"].get(k)
                        if cur is None:
                            agg["dip_fill"][k] = list(v)
                        else:
                            cur[0] += v[0]
                            cur[1] += v[1]
                            cur[2] += v[2]
                    _merge_dict_g(agg["open_slice"], res["open_slice"])
                    _merge_dict_g(agg["regime_acc"], res["regime_acc"])
                    _merge_dict_g(agg["micro_good"], res["micro_good"])
                    _merge_dict_b(agg["micro_bad"], res["micro_bad"])
                    for sk in agg["sm"]:
                        for mk in ("close_bull", "dip_bull", "dip_warm"):
                            agg["sm"][sk][mk].extend(res["sm"][sk][mk])
            except Exception:
                pass
            done_cnt += 1
            if done_cnt % 300 == 0 or done_cnt == len(loaded_pairs):
                print(f"  阶段二进度：{done_cnt}/{len(loaded_pairs)} 只（总耗时 {time.time() - t0:.1f}s）", flush=True)

    report = build_report_v152(agg, breadth_stats, len(loaded_pairs), date_min, date_max, split_date, time.time() - t0)
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    static_digest = build_ai_static_digest_v152(report)
    html = (
        HTML_TEMPLATE_V152
        .replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
        .replace("__AI_STATIC_DIGEST__", static_digest)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V15.2 绿盘低吸 + 全主板广度 + 关键词6维显微镜报告已生成：{HTML_OUT}（总耗时 {time.time() - t0:.1f}s）", flush=True)


if __name__ == "__main__":
    main()