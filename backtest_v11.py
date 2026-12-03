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
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or "0.20")
SLIP_PCT = float(os.environ.get("BT_SLIP_PCT", "0.25") or "0.25")
# V15.7 全矩阵主力信号池（四大王牌 + 箱体倍阳 + 突破缺口同台打假）
POOL_ORDER = [
    "ELITE_ALL",
    "LOW_QI",
    "DI_TO_QI",
    "TU_RES",
    "XI_RES",
    "BOX_BREAK",
    "GAP_BREAK",
    "TUI_RES",
]
POOL_CN = {
    "ELITE_ALL": "🏆 四大王牌合池（低灯启/底启/突/吸）",
    "LOW_QI": "👑 低灯启（0~4灯+2~3图启）",
    "DI_TO_QI": "🔥 底→启接力（1~5日利君式）",
    "TU_RES": "🔵 突（2~3图共振）",
    "XI_RES": "🟡 吸（2~3图共振）",
    "BOX_BREAK": "📦 箱体倍阳（20日压紧出坑）",
    "GAP_BREAK": "⚡ 低位突破缺口（越60日平台）",
    "TUI_RES": "🩵 推（2~3图共振·尾盘观察）",
}
# 7 大真实买法（新增：实盘+0.25%右侧滑点打假 & 剔除⚡秒过难排队极端打假）
ENTRY_ORDER = [
    "E0_TAIL_NOW",
    "E1_OPEN_FLAT",
    "E2_DIP15_OPT",
    "E2_DIP15_REAL",
    "E2_DIP15_STRICT",
    "E3_DIP20_OPT",
    "E4_DIP15_WIDE",
]
ENTRY_CN = {
    "E0_TAIL_NOW": "⚡ 买法0·当天尾盘立马买（14:55收稳·不踏空）",
    "E1_OPEN_FLAT": "🌅 买法1·次日平低开直接买（开盘-3.0%~+1.0%）",
    "E2_DIP15_OPT": "🟢 买法2·次日温和低吸-1.5%（理论基准·0滑点）",
    "E2_DIP15_REAL": "🧪 买法2实盘·温和低吸-1.5%+0.25%滑点（右侧吃卖一打假）",
    "E2_DIP15_STRICT": "🔬 买法2严苛·扣0.25%滑点且剔除⚡秒过难排队（最硬打假）",
    "E3_DIP20_OPT": "💎 买法3·次日深绿低吸-2.0%（开盘-3.5%~+1.0%）",
    "E4_DIP15_WIDE": "📐 买法4·原版-1.5%低吸（开盘-3.5%~+3.5%·对照基准）",
}
# 14 大真实可执行卖法（新增：卖13昨板防卖飞双仓盾 & 卖14卖半等效保本防卖飞通用版）
EXIT_ORDER = [
    "X1_T1_CLOSE",
    "X2_TP20_SL35_2D",
    "X3_TP25_SL35_2D",
    "X4_TP30_SL35_2D",
    "X5_TP30_SL45_2D",
    "X6_SPLIT25_BE_2D",
    "X7_SPLIT30_BE_3D",
    "X8_ORIG_TRAIL",
    "X9_EARLY_BE_2D",
    "X10_EARLY_BE_SL45_3D",
    "X11_SMART_T2_T3",
    "X12_BAD_SIG_5D",
    "X13_ANTI_FLY_23D",
    "X14_HALF_TRAIL_3D",
]
EXIT_CN = {
    "X1_T1_CLOSE": "卖1·T+1收盘全清（1日基准）",
    "X2_TP20_SL35_2D": "卖2·极速止盈+2.0% / 止损-3.5%（T+2清·冲极限胜率）",
    "X3_TP25_SL35_2D": "卖3·快跑落袋+2.5% / 止损-3.5%（T+2清）",
    "X4_TP30_SL35_2D": "卖4·经典快肉+3.0% / 止损-3.5%（T+2清）",
    "X5_TP30_SL45_2D": "卖5·防针宽损+3.0% / 止损-4.5%（T+2清·测洗盘针）",
    "X6_SPLIT25_BE_2D": "卖6·55分批锁赢（+2.5%卖半·余半次日保本·+6%全清·T+2清）",
    "X7_SPLIT30_BE_3D": "卖7·55分批格局（+3.0%卖半·余半保本·见差词/+7%/T+3清）",
    "X8_ORIG_TRAIL": "卖8·原版卖法8（-3.5%损·T1冲3.5%收1%保本·T2冲6%锁5%·T2清）",
    "X9_EARLY_BE_2D": "卖9·早保本卖法8（-3.5%损·T1冲2.2%收0.5%保本·T2冲5.5%锁4.5%·T2清）",
    "X10_EARLY_BE_SL45_3D": "卖10·早保本防针3日版（-4.5%损·冲2.5%保本·见雷落破/T+3清）",
    "X11_SMART_T2_T3": "卖11·强留弱走智能卖（-3.5%损·T2盈<1.5%走·盈≥1.5%挂保本留T3/T4）",
    "X12_BAD_SIG_5D": "卖12·差词状态机（-3.5%损·见雷/落/破清·满5天封顶）",
    "X13_ANTI_FLY_23D": "🛡️ 卖13·昨板防卖飞双仓盾（T+1涨停则T+2水上卖半留半守0%水面·封二板延T+3）",
    "X14_HALF_TRAIL_3D": "🛡️ 卖14·卖半等效保本防卖飞（冲+2.5%卖半降底仓保本线·不破等效成本格局到T+3）",
}
ENV_ORDER = ["WARM", "MA3_UP", "MA3_NO_SCIS", "HOT"]
ENV_CN = {
    "WARM": "☀️ 20线上 + 当日暖盘(涨≥45%)",
    "MA3_UP": "📈 20线上 + 3日广度均≥45%",
    "MA3_NO_SCIS": "🧭 20线上 + 3日广度均≥45% + 剔除权重剪刀差(V15.7推荐)",
    "HOT": "🔥 20线上 + 普涨暖盘(涨≥65%)",
}
def _sf(v, d=0.0):
    try:
        f = float(v)
        return d if (np.isnan(f) or np.isinf(f)) else f
    except Exception:
        return d
# ==================== V15.6 每日综合选股评分器（100%因果、用于每日 Top-1/2/3 排序） ====================
def calc_v156_pick_score(s, i, pool_key, hit_cnt, is_loss, is_low_val):
    """给当天选股区入围标的打分（0~100），让最高分自动排在最前面"""
    base_map = {
        "TU_RES": 28.0,
        "LOW_QI": 28.0,
        "DI_TO_QI": 26.0,
        "XI_RES": 24.0,
        "TUI_RES": 20.0,
    }
    sc = base_map.get(pool_key, 20.0)
    # 1. 多图共振强度
    sc += 14.0 if hit_cnt >= 3 else 7.0
    # 2. 筹码锁仓集中度（V15.5 铁证：<=12~15 黄金锁仓）
    scr_v = _sf(s["scr"][i], 20.0)
    sc += 11.0 if scr_v <= 11.5 else (8.0 if scr_v <= 14.0 else 4.0)
    # 3. 六灯黄金匹配（低灯启爱0~4灯、吸爱4灯、突爱5~6灯）
    ln = int(s["lights"][i])
    if pool_key in ("LOW_QI", "DI_TO_QI"):
        sc += 10.0 if ln == 4 else (8.0 if ln <= 3 else 4.0)
    elif pool_key == "XI_RES":
        sc += 9.0 if ln == 4 else 6.0
    else:
        sc += 8.0 if ln == 6 else (6.0 if ln == 5 else 2.0)
    # 4. 盘口实体 & 资金强度
    ushd = _sf(s["upper_shd"][i], 0.3)
    sc += 6.0 if ushd < 0.15 else (3.0 if ushd < 0.25 else 0.0)
    vr5_v = _sf(s["vr5"][i], 1.5)
    if pool_key in ("TU_RES",):
        sc += 8.0 if vr5_v >= 3.0 else (5.0 if vr5_v >= 2.2 else 2.0)
    elif pool_key in ("LOW_QI", "DI_TO_QI"):
        sc += 7.0 if (1.2 <= vr5_v <= 2.2 or vr5_v >= 3.5) else 2.0
    else:
        sc += 6.0 if vr5_v <= 1.5 else 3.0
    # 5. 独立超额 & 资金流
    aid = _sf(s["alpha_id"][i], 0.0)
    sc += min(max(aid, 0.0), 6.0) * 1.3
    zf = _sf(s["zj_flow"][i], 0.0)
    sc += 5.0 if zf >= 10.0 else (3.0 if zf > 0.0 else 0.0)
    # 6. 换手黄金区（避开极高换手派发）
    tv = _sf(s["turn"][i], 5.0)
    sc += 5.0 if (2.5 <= tv <= 7.5) else (2.5 if tv < 2.5 else 0.0)
    # 7. 基本面排雷加减分
    if is_low_val:
        sc += 4.0
    elif not is_loss:
        sc += 2.0
    if is_loss:
        sc -= 10.0
    return round(min(max(sc, 0.0), 100.0), 1)
# ==================== 12 大卖法严格因果模拟器（零同K线偷看，同日先判止损） ====================
def sim_exits_12(entry, s, buy_bar, bad_core_arr, fee_pct=0.20):
    """
    严格遵守 A 股 T+1 交易制度（买入日 buy_bar 不可卖出，从 k1=buy_bar+1 开始）：
    - 保守撮合铁律：同一根 K 线上若止损与止盈同时触及，无条件先按止损成交（绝不乐观注水）！
    - 保本激活铁律：仅在当日未触发止损且收盘确认强势后，才从「次日」起上移保本止损线（绝不假设日内先涨后跌）。
    """
    n = s["n"]
    if entry <= 0 or buy_bar + 5 >= n:
        return None
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    def _ret(px):
        return round((px / entry - 1.0) * 100.0 - fee_pct, 2)
    o1, h1, l1, c1 = float(O[buy_bar + 1]), float(H[buy_bar + 1]), float(L[buy_bar + 1]), float(C[buy_bar + 1])
    o2, h2, l2, c2 = float(O[buy_bar + 2]), float(H[buy_bar + 2]), float(L[buy_bar + 2]), float(C[buy_bar + 2])
    o3, h3, l3, c3 = float(O[buy_bar + 3]), float(H[buy_bar + 3]), float(L[buy_bar + 3]), float(C[buy_bar + 3])
    o4, h4, l4, c4 = float(O[buy_bar + 4]), float(H[buy_bar + 4]), float(L[buy_bar + 4]), float(C[buy_bar + 4])
    b1 = bool(bad_core_arr[buy_bar + 1])
    b2 = bool(bad_core_arr[buy_bar + 2])
    b3 = bool(bad_core_arr[buy_bar + 3])
    sl35 = round(entry * 0.965, 2)
    sl45 = round(entry * 0.955, 2)
    be02 = round(entry * 1.002, 2)
    tp20 = round(entry * 1.020, 2)
    tp22 = round(entry * 1.022, 2)
    tp25 = round(entry * 1.025, 2)
    tp30 = round(entry * 1.030, 2)
    tp35 = round(entry * 1.035, 2)
    tp45 = round(entry * 1.045, 2)
    tp50 = round(entry * 1.050, 2)
    tp55 = round(entry * 1.055, 2)
    tp60 = round(entry * 1.060, 2)
    tp70 = round(entry * 1.070, 2)
    def _fixed_tp_sl_2d(tp_px, sl_px):
        if l1 <= sl_px:
            return _ret(min(o1, sl_px))
        if h1 >= tp_px:
            return _ret(max(o1, tp_px))
        if l2 <= sl_px:
            return _ret(min(o2, sl_px))
        if h2 >= tp_px:
            return _ret(max(o2, tp_px))
        return _ret(c2)
    # X1: T+1收盘全清
    x1 = _ret(c1)
    # X2~X5: 固定目标止盈 + 固定止损（T+2尾盘清）
    x2 = _fixed_tp_sl_2d(tp20, sl35)
    x3 = _fixed_tp_sl_2d(tp25, sl35)
    x4 = _fixed_tp_sl_2d(tp30, sl35)
    x5 = _fixed_tp_sl_2d(tp30, sl45)
    # X6: 55分批锁赢（冲+2.5%卖半，余半次日移保本+0.2%，冲+6%全清，T+2清）
    if l1 <= sl35:
        x6 = _ret(min(o1, sl35))
    elif h1 >= tp25:
        r_a = _ret(max(o1, tp25))
        if l2 <= be02:
            r_b = _ret(min(o2, be02))
        elif h2 >= tp60:
            r_b = _ret(max(o2, tp60))
        else:
            r_b = _ret(c2)
        x6 = round(0.5 * r_a + 0.5 * r_b, 2)
    else:
        if l2 <= sl35:
            x6 = _ret(min(o2, sl35))
        elif h2 >= tp25:
            r_a = _ret(max(o2, tp25))
            r_b = _ret(max(o2, tp60)) if h2 >= tp60 else _ret(c2)
            x6 = round(0.5 * r_a + 0.5 * r_b, 2)
        else:
            x6 = _ret(c2)
    # X7: 55分批格局3日版（冲+3.0%卖半，余半次日保本，见雷落破/+7%/T+3清）
    if l1 <= sl35:
        x7 = _ret(min(o1, sl35))
    else:
        sold_half = False
        r_a = 0.0
        if h1 >= tp30:
            sold_half = True
            r_a = _ret(max(o1, tp30))
        if b1 and (not sold_half):
            x7 = _ret(c1)
        elif b1 and sold_half:
            x7 = round(0.5 * r_a + 0.5 * _ret(c1), 2)
        else:
            fl2 = be02 if sold_half else sl35
            if l2 <= fl2:
                r_b = _ret(min(o2, fl2))
                x7 = round(0.5 * r_a + 0.5 * r_b, 2) if sold_half else r_b
            else:
                if (not sold_half) and h2 >= tp30:
                    sold_half = True
                    r_a = _ret(max(o2, tp30))
                if sold_half and h2 >= tp70:
                    x7 = round(0.5 * r_a + 0.5 * _ret(max(o2, tp70)), 2)
                elif b2:
                    x7 = round(0.5 * r_a + 0.5 * _ret(c2), 2) if sold_half else _ret(c2)
                else:
                    fl3 = be02 if sold_half else sl35
                    if l3 <= fl3:
                        r_b = _ret(min(o3, fl3))
                    elif h3 >= tp70:
                        r_b = _ret(max(o3, tp70))
                    else:
                        r_b = _ret(c3)
                    x7 = round(0.5 * r_a + 0.5 * r_b, 2) if sold_half else r_b
    # X8: 原版卖法8（-3.5%损，T+1冲+3.5%且收+1%激活次日保本，T+2冲+6%锁+5%，T+2清）
    if l1 <= sl35:
        x8 = _ret(min(o1, sl35))
    else:
        armed8 = (h1 >= tp35) and (c1 >= entry * 1.01)
        fl2 = be02 if armed8 else sl35
        if l2 <= fl2:
            x8 = _ret(min(o2, fl2))
        elif h2 >= tp60:
            x8 = _ret(max(o2, tp50 if c2 < tp50 else c2))
        else:
            x8 = _ret(c2)
    # X9: 早保本卖法8（-3.5%损，T+1冲+2.2%且收+0.5%即激活次日保本，T+2冲+5.5%锁+4.5%，T+2清）
    if l1 <= sl35:
        x9 = _ret(min(o1, sl35))
    else:
        armed9 = (h1 >= tp22) and (c1 >= entry * 1.005)
        fl2 = be02 if armed9 else sl35
        if l2 <= fl2:
            x9 = _ret(min(o2, fl2))
        elif h2 >= tp55:
            x9 = _ret(max(o2, tp45 if c2 < tp45 else c2))
        else:
            x9 = _ret(c2)
    # X10: 早保本防针3日版（-4.5%防针止损，冲+2.5%收+0.5%激活保本，见雷落破清，冲+6%锁+5%，T+3清）
    if l1 <= sl45:
        x10 = _ret(min(o1, sl45))
    elif b1:
        x10 = _ret(c1)
    else:
        arm = (h1 >= tp25) and (c1 >= entry * 1.005)
        fl2 = be02 if arm else sl45
        if l2 <= fl2:
            x10 = _ret(min(o2, fl2))
        elif h2 >= tp60:
            x10 = _ret(max(o2, tp50 if c2 < tp50 else c2))
        elif b2:
            x10 = _ret(c2)
        else:
            arm2 = arm or ((h2 >= tp25) and (c2 >= entry * 1.005))
            fl3 = be02 if arm2 else sl45
            if l3 <= fl3:
                x10 = _ret(min(o3, fl3))
            elif h3 >= tp60:
                x10 = _ret(max(o3, tp50 if c3 < tp50 else c3))
            else:
                x10 = _ret(c3)
    # X11: 强留弱走智能卖法（-3.5%损；见雷落破走；T+2收盘浮盈<+1.5%认输闭环；浮盈>=+1.5%挂保本留至T+3/T+4吃主升）
    if l1 <= sl35:
        x11 = _ret(min(o1, sl35))
    elif b1:
        x11 = _ret(c1)
    else:
        arm11 = (h1 >= tp30) and (c1 >= entry * 1.008)
        fl2 = be02 if arm11 else sl35
        if l2 <= fl2:
            x11 = _ret(min(o2, fl2))
        elif b2:
            x11 = _ret(c2)
        elif c2 < entry * 1.015:
            x11 = _ret(c2)
        else:
            fl3 = max(be02, round(entry * 1.050, 2) if h2 >= tp60 else be02)
            if l3 <= fl3:
                x11 = _ret(min(o3, fl3))
            elif b3 or (c3 < entry * 1.030):
                x11 = _ret(c3)
            else:
                fl4 = max(round(entry * 1.020, 2), round(entry * 1.050, 2) if max(h2, h3) >= tp60 else round(entry * 1.020, 2))
                if l4 <= fl4:
                    x11 = _ret(min(o4, fl4))
                else:
                    x11 = _ret(c4)
    # X12: 差词状态机卖法（-3.5%损，见雷/落/破清，满5天封顶）
    x12 = None
    for d_off in range(1, 6):
        ko = buy_bar + d_off
        od, ld, cd = float(O[ko]), float(L[ko]), float(C[ko])
        if ld <= sl35:
            x12 = _ret(min(od, sl35))
            break
        if bool(bad_core_arr[ko]) or d_off == 5:
            x12 = _ret(cd)
            break
    # X13: 昨涨停防卖飞双仓盾（严格因果验真红太阳类走势：若买后T+1封涨停，T+2不乱全清，水上卖半留半守0%水面，封二板顺延T+3！）
    t1_zt = bool(s["zt"][buy_bar + 1])
    t2_zt = bool(s["zt"][buy_bar + 2])
    if (not (l1 <= sl35)) and t1_zt:
        if o2 < c1 * 0.995:
            # 次日直接水下低开防核按：开盘直接落袋
            x13 = _ret(o2)
        else:
            # 首半仓：高开或盘中冲高>=昨收+3%时卖半锁利，否则收盘兑现
            h1_px = max(o2, round(c1 * 1.030, 2)) if h2 >= c1 * 1.030 else c2
            # 剩半底仓：T+2未封板但破0%水面则水面撤退；T+2封二板则延至T+3守0%水面/收盘兑现
            if t2_zt:
                h2_px = c3 if l3 >= c2 * 0.998 else min(o3, round(c2 * 0.998, 2))
            elif l2 >= c1 * 0.998:
                h2_px = c2
            else:
                h2_px = min(o2, round(c1 * 0.998, 2))
            x13 = round(0.5 * _ret(h1_px) + 0.5 * _ret(h2_px), 2)
    else:
        x13 = x8

    # X14: 卖半等效保本防卖飞通用版（冲+2.5%卖半后，底仓按等效保本价 2*entry - half_px 托底，容忍正常洗盘不轻易洗飞，强阳/封板顺延T+3）
    if l1 <= sl35:
        x14 = _ret(min(o1, sl35))
    elif t1_zt:
        x14 = x13
    elif h1 >= tp25:
        half_px14 = max(o1, tp25)
        r_a14 = _ret(half_px14)
        eff_be14 = round(max(sl35, 2.0 * entry - half_px14 * 0.998 + entry * 0.002), 2)
        if l2 <= eff_be14:
            r_b14 = _ret(min(o2, eff_be14))
        elif b2:
            r_b14 = _ret(c2)
        elif t2_zt or (c2 >= entry * 1.040):
            fl3_14 = round(c2 * 0.998, 2) if t2_zt else max(be02, round(entry * 1.020, 2))
            r_b14 = _ret(min(o3, fl3_14)) if l3 <= fl3_14 else _ret(c3)
        else:
            r_b14 = _ret(c2)
        x14 = round(0.5 * r_a14 + 0.5 * r_b14, 2)
    else:
        x14 = x8

    return {
        "X1_T1_CLOSE": x1,
        "X2_TP20_SL35_2D": x2,
        "X3_TP25_SL35_2D": x3,
        "X4_TP30_SL35_2D": x4,
        "X5_TP30_SL45_2D": x5,
        "X6_SPLIT25_BE_2D": x6,
        "X7_SPLIT30_BE_3D": x7,
        "X8_ORIG_TRAIL": x8,
        "X9_EARLY_BE_2D": x9,
        "X10_EARLY_BE_SL45_3D": x10,
        "X11_SMART_T2_T3": x11,
        "X12_BAD_SIG_5D": x12,
        "X13_ANTI_FLY_23D": x13,
        "X14_HALF_TRAIL_3D": x14,
    }
def _calc_metrics_list(rets):
    cnt = len(rets)
    if cnt == 0:
        return {"cnt": 0, "win": 0.0, "avg": 0.0, "pl": 0.0, "sum": 0.0, "max_loss": 0.0, "max_cl": 0}
    arr = np.array(rets, dtype=float)
    wins = arr[arr > 0.0]
    losses = arr[arr <= 0.0]
    aw = float(np.mean(wins)) if len(wins) else 0.0
    al = float(np.mean(np.abs(losses))) if len(losses) else 0.0
    pl = round(aw / al, 2) if al > 1e-6 else (9.99 if aw > 0 else 0.0)
    max_cl = cur_cl = 0
    for v in rets:
        if v <= 0.0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        else:
            cur_cl = 0
    return {
        "cnt": cnt,
        "win": round(float(np.mean(arr > 0.0)) * 100.0, 1),
        "avg": round(float(np.mean(arr)), 2),
        "pl": pl,
        "sum": round(float(np.sum(arr)), 1),
        "max_loss": round(float(np.min(arr)), 2),
        "max_cl": int(max_cl),
    }
# ==================== 单股提取 V15.5 封版信号 + 5买 × 12卖全矩阵事件 ====================
def analyze_stock_v156(q, df, idx_map, sh_bull20_map, breadth_map, split_date, scissor_map=None):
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
        return []
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    dates = s["dates"]
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    dyn_liq_floor = v98.calc_dynamic_liq_floor(mv)
    qi_cnt = s["qi_res_cnt"]
    di_cnt = s["di_res_cnt"]
    tu_cnt = s["m_tu"].astype(int) + s["zj_tu"].astype(int) + s["rs_tu"].astype(int)
    xi_cnt = s["m_xi"].astype(int) + s["zj_xi"].astype(int) + s["rs_xi"].astype(int)
    tui_cnt = s["m_tui"].astype(int) + s["zj_tui"].astype(int) + s["rs_tui"].astype(int)
    bad_core = (s["r_lei"] | s["m_luo"] | s["zj_luo"] | s["r_luo"] | s["m_po"] | s["zj_po"] | s["r_po"]).astype(bool)
    events = []
    for i in range(65, n - 7):
        c_i = float(C[i])
        if c_i < 2.2 or bool(s["zt"][i]):
            continue
        est_amt = _sf(s["est_amt"][i], 0.0)
        if est_amt < dyn_liq_floor:
            continue
        d_str = dates[i]
        if not bool(sh_bull20_map.get(d_str, True)):
            continue
        up_r, dt_r, ma3_r = breadth_map.get(d_str, (50.0, 0.0, 50.0))
        if up_r < v98.BREADTH_DIVERGE_UP_RATIO or dt_r >= 0.60:
            continue  # 只保留 20线上 + 暖盘(>=45%) 的黄金开仓窗
        ln = int(s["lights"][i])
        qi_i = int(qi_cnt[i])
        tu_i = int(tu_cnt[i])
        xi_i = int(xi_cnt[i])
        tui_i = int(tui_cnt[i])
        prev_di2 = int(np.max(di_cnt[max(0, i - 5):i])) >= 2
        hit_pools = []
        if qi_i >= 2 and ln <= 4:
            hit_pools.append(("LOW_QI", qi_i))
        if qi_i >= 2 and prev_di2:
            hit_pools.append(("DI_TO_QI", qi_i))
        if tu_i >= 2:
            hit_pools.append(("TU_RES", tu_i))
        if xi_i >= 2:
            hit_pools.append(("XI_RES", xi_i))
        if tui_i >= 2:
            hit_pools.append(("TUI_RES", tui_i))
        r_bb = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_bb.get("passed"):
            hit_pools.append(("BOX_BREAK", 2))
        r_gb = v13.eval_gap_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
        if r_gb.get("passed"):
            hit_pools.append(("GAP_BREAK", 2))
        if not hit_pools:
            continue
        best_sc = -1.0
        pool_list = []
        for pk, hcnt in hit_pools:
            pool_list.append(pk)
            sc = calc_v156_pick_score(s, i, pk, hcnt, is_loss, is_low_val)
            if pk in ("LOW_QI", "DI_TO_QI", "TU_RES", "XI_RES") and sc > best_sc:
                best_sc = sc
        is_elite = best_sc >= 0.0
        # 7 大真实买法撮合（含实盘+0.25%滑点打假 & 剔除⚡秒过难排队严苛打假）
        nb = i + 1
        o1, h1, l1, c1_bar = float(O[nb]), float(H[nb]), float(L[nb]), float(C[nb])
        zt1, op1 = float(s["zt_price"][nb]), float(s["open_pct"][nb])
        not_one_line = (o1 > 0) and (not (zt1 > 0 and l1 >= zt1 - 1e-4))
        dip15 = round(c_i * 0.985, 2)
        dip20 = round(c_i * 0.980, 2)
        entry_res = {}
        dip15_quality = ""
        t1_zt_after_dip = False
        # E0: 当天尾盘立马买
        r0 = sim_exits_12(c_i, s, i, bad_core, fee_pct=FEE_PCT)
        if r0 is not None:
            entry_res["E0_TAIL_NOW"] = r0
        # E1: 次日平低开直接买（开盘 -3.0%~+1.0%）
        if not_one_line and (-3.0 <= op1 <= 1.0):
            r1 = sim_exits_12(o1, s, nb, bad_core, fee_pct=FEE_PCT)
            if r1 is not None:
                entry_res["E1_OPEN_FLAT"] = r1
        # E2: 次日温和绿盘低吸 -1.5%（理论 / 实盘+0.25%滑点 / 严苛剔除秒过难排队）
        if not_one_line and (-3.0 <= op1 <= 1.0) and (l1 <= dip15):
            e2_px = min(o1, dip15)
            e2_real_px = min(h1, round(e2_px * (1.0 + SLIP_PCT / 100.0), 2))
            dip15_quality = v13.classify_dip_fill_quality(c_i, e2_px, dip15, l1, c1_bar)
            t1_zt_after_dip = bool(nb + 1 < n and s["zt"][nb + 1])
            r2 = sim_exits_12(e2_px, s, nb, bad_core, fee_pct=FEE_PCT)
            if r2 is not None:
                entry_res["E2_DIP15_OPT"] = r2
            r2_real = sim_exits_12(e2_real_px, s, nb, bad_core, fee_pct=FEE_PCT)
            if r2_real is not None:
                entry_res["E2_DIP15_REAL"] = r2_real
                if dip15_quality != "⚡秒过难排队":
                    entry_res["E2_DIP15_STRICT"] = r2_real
        # E3: 次日深绿低吸 -2.0%（开盘 -3.5%~+1.0%）
        if not_one_line and (-3.5 <= op1 <= 1.0) and (l1 <= dip20):
            r3 = sim_exits_12(min(o1, dip20), s, nb, bad_core, fee_pct=FEE_PCT)
            if r3 is not None:
                entry_res["E3_DIP20_OPT"] = r3
        # E4: 原版 -1.5% 低吸（开盘 -3.5%~+3.5%）
        if not_one_line and (-3.5 <= op1 <= 3.5) and (l1 <= dip15):
            r4 = sim_exits_12(min(o1, dip15), s, nb, bad_core, fee_pct=FEE_PCT)
            if r4 is not None:
                entry_res["E4_DIP15_WIDE"] = r4
        anom_info = v13.calc_anomaly_risk_py(s, i)
        is_scis_day = bool((scissor_map or {}).get(d_str, False))
        events.append({
            "date": d_str,
            "code": q["code"],
            "half": 0 if d_str < split_date else 1,
            "is_ma3": bool(ma3_r >= 45.0),
            "is_hot": bool(up_r >= 65.0),
            "is_scissor": is_scis_day,
            "anom_level": anom_info["level"],
            "dip_quality": dip15_quality,
            "t1_zt_after_dip": t1_zt_after_dip,
            "pools": pool_list,
            "is_elite": is_elite,
            "score": best_sc if is_elite else calc_v156_pick_score(s, i, hit_pools[0][0], hit_pools[0][1], is_loss, is_low_val),
            "is_loss": is_loss,
            "entries": entry_res,
        })
    return events
def _env_match(ev, env_k):
    if env_k == "WARM":
        return True
    if env_k == "MA3_UP":
        return ev["is_ma3"]
    if env_k == "MA3_NO_SCIS":
        return ev["is_ma3"] and (not ev.get("is_scissor", False))
    return ev["is_hot"]
def build_report_v156(all_events, stock_cnt, date_min, date_max, split_date, elapsed_s):
    # 按日期排序以保证最大连亏按真实时间序统计
    all_events.sort(key=lambda x: (x["date"], x["code"]))
    matrix = {}
    fill_rates = {}
    for env_k in ENV_ORDER:
        matrix[env_k] = {}
        fill_rates[env_k] = {}
        env_evs = [e for e in all_events if _env_match(e, env_k)]
        for pk in POOL_ORDER:
            if pk == "ELITE_ALL":
                p_evs = [e for e in env_evs if e["is_elite"]]
            else:
                p_evs = [e for e in env_evs if pk in e["pools"]]
            sig_n = len(p_evs)
            matrix[env_k][pk] = {}
            fill_rates[env_k][pk] = {"sig_n": sig_n}
            for ek in ENTRY_ORDER:
                filled_evs = [e for e in p_evs if ek in e["entries"]]
                fill_rates[env_k][pk][ek] = round(len(filled_evs) / sig_n * 100.0, 1) if sig_n > 0 else 0.0
                ex_map = {}
                for xk in EXIT_ORDER:
                    r_all = [e["entries"][ek][xk] for e in filled_evs]
                    r_h1 = [e["entries"][ek][xk] for e in filled_evs if e["half"] == 0]
                    r_h2 = [e["entries"][ek][xk] for e in filled_evs if e["half"] == 1]
                    ex_map[xk] = {
                        "all": _calc_metrics_list(r_all),
                        "h1": _calc_metrics_list(r_h1),
                        "h2": _calc_metrics_list(r_h2),
                    }
                matrix[env_k][pk][ek] = ex_map
    # 维度二：每日选股区「最高分 Top-1 / Top-2 / Top-3 / 极品评分>=72」实战限额模拟
    topn_table = {}
    key_exits_topn = [
        ("X6_SPLIT25_BE_2D", "卖6·55分批+2.5%"),
        ("X8_ORIG_TRAIL", "卖8·原版卖法8"),
        ("X13_ANTI_FLY_23D", "🛡️卖13·昨板防卖飞"),
        ("X14_HALF_TRAIL_3D", "🛡️卖14·卖半等效保本"),
        ("X11_SMART_T2_T3", "卖11·强留弱走"),
    ]
    for env_k in ("WARM", "MA3_UP", "MA3_NO_SCIS"):
        topn_table[env_k] = []
        by_day = {}
        for e in all_events:
            if e["is_elite"] and _env_match(e, env_k):
                by_day.setdefault(e["date"], []).append(e)
        for d in by_day:
            by_day[d].sort(key=lambda x: (x["score"], not x["is_loss"]), reverse=True)
        configs = [
            ("TOP1_NONLOSS", "🥇 每日最高分 Top 1（剔除亏损股）", 1, True),
            ("TOP2_NONLOSS", "🥈 每日最高分 Top 2（剔除亏损股）", 2, True),
            ("TOP3_NONLOSS", "🥉 每日最高分 Top 3（剔除亏损股）", 3, True),
            ("TOP2_SCORE72", "💎 每日 Top 2 且评分≥72（极品精选）", 2, True),
            ("ALL_ELITE", "📋 全池不限只数（基线对照）", 999, False),
        ]
        for cid, clbl, lim_n, no_loss in configs:
            for ek in ("E0_TAIL_NOW", "E2_DIP15_OPT", "E2_DIP15_REAL", "E2_DIP15_STRICT", "E3_DIP20_OPT"):
                row_exits = {}
                picked_days = 0
                for d, evs in sorted(by_day.items()):
                    cands = [x for x in evs if (not no_loss or not x["is_loss"])]
                    if cid == "TOP2_SCORE72":
                        cands = [x for x in cands if x["score"] >= 72.0]
                    if cands[:lim_n]:
                        picked_days += 1
                for xk, _ in key_exits_topn:
                    r_all, r_h1, r_h2 = [], [], []
                    for d in sorted(by_day.keys()):
                        cands = [x for x in by_day[d] if (not no_loss or not x["is_loss"])]
                        if cid == "TOP2_SCORE72":
                            cands = [x for x in cands if x["score"] >= 72.0]
                        for ev in cands[:lim_n]:
                            if ek in ev["entries"]:
                                v = ev["entries"][ek][xk]
                                r_all.append(v)
                                if ev["half"] == 0:
                                    r_h1.append(v)
                                else:
                                    r_h2.append(v)
                    row_exits[xk] = {
                        "all": _calc_metrics_list(r_all),
                        "h1": _calc_metrics_list(r_h1),
                        "h2": _calc_metrics_list(r_h2),
                    }
                topn_table[env_k].append({
                    "cid": cid, "label": clbl, "entry": ek, "entry_cn": ENTRY_CN[ek],
                    "days": picked_days, "exits": row_exits,
                })
    # 维度三：各王牌池双半场稳赢冠军（最高胜率 & 最高均益）
    champions = []
    for pk in ("ELITE_ALL", "LOW_QI", "DI_TO_QI", "TU_RES", "XI_RES", "BOX_BREAK", "GAP_BREAK"):
        best_win = None
        best_avg = None
        for env_k in ("WARM", "MA3_UP", "MA3_NO_SCIS"):
            for ek in ("E0_TAIL_NOW", "E1_OPEN_FLAT", "E2_DIP15_REAL", "E2_DIP15_STRICT", "E2_DIP15_OPT", "E3_DIP20_OPT"):
                for xk in EXIT_ORDER:
                    cell = matrix[env_k][pk][ek][xk]
                    a, h1, h2 = cell["all"], cell["h1"], cell["h2"]
                    if a["cnt"] < 35 or h1["avg"] <= 0.0 or h2["avg"] <= 0.0 or a["avg"] < 0.40:
                        continue
                    rec = {
                        "env": env_k, "entry": ek, "exit": xk,
                        "cnt": a["cnt"], "win": a["win"], "avg": a["avg"], "pl": a["pl"],
                        "h1_avg": h1["avg"], "h2_avg": h2["avg"], "h1_win": h1["win"], "h2_win": h2["win"],
                        "max_cl": a["max_cl"], "fill": fill_rates[env_k][pk][ek],
                    }
                    if best_win is None or (rec["win"], rec["avg"]) > (best_win["win"], best_win["avg"]):
                        best_win = rec
                    if best_avg is None or (rec["avg"], rec["win"]) > (best_avg["avg"], best_avg["win"]):
                        best_avg = rec
        champions.append({"pool": pk, "name": POOL_CN[pk], "best_win": best_win, "best_avg": best_avg})
    # 维度四：16人委员会四大硬指标打假专项（逆向选择 / 红太阳类昨板防卖飞 / 异动监管红线 / 剪刀差假暖盘）
    elite_ma3_real = [e for e in all_events if e["is_elite"] and e["is_ma3"] and "E2_DIP15_REAL" in e["entries"]]
    # 1) 逆向选择成交质量拆解
    fill_qual_audit = []
    for fq in ("✅温和可吸", "⚡秒过难排队", "⚠️逆向飞刀"):
        sub = [e for e in elite_ma3_real if e.get("dip_quality") == fq]
        share = round(len(sub) / len(elite_ma3_real) * 100.0, 1) if elite_ma3_real else 0.0
        fill_qual_audit.append({
            "label": fq, "cnt": len(sub), "share": share,
            "x8_real": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"]["X8_ORIG_TRAIL"] for e in sub]),
            "x13_af": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"]["X13_ANTI_FLY_23D"] for e in sub]),
        })
    # 2) 红太阳类专场：买进后 T+1 封涨停样本（对比卖6 / 卖8 / 卖13防卖飞 / 卖14卖半等效保本）
    zt_samples = [e for e in all_events if e["is_elite"] and "E2_DIP15_REAL" in e["entries"] and e.get("t1_zt_after_dip")]
    zt_anti_fly_pk = []
    for xk in ("X6_SPLIT25_BE_2D", "X8_ORIG_TRAIL", "X13_ANTI_FLY_23D", "X14_HALF_TRAIL_3D", "X11_SMART_T2_T3"):
        zt_anti_fly_pk.append({
            "exit": xk, "label": EXIT_CN[xk],
            "all": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"][xk] for e in zt_samples]),
            "h1": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"][xk] for e in zt_samples if e["half"] == 0]),
            "h2": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"][xk] for e in zt_samples if e["half"] == 1]),
        })
    # 3) 主板异动监管红线打假
    anom_audit = []
    for alvl, albl in (("none", "✅ 正常安全区（远离异动线）"), ("warn", "⚠️ 异动预警区（3日≥18%/10日≥65%）"), ("high", "🚨 监管红线区（3日≥23%/10日≥85%）")):
        sub = [e for e in elite_ma3_real if e.get("anom_level") == alvl]
        anom_audit.append({
            "level": alvl, "label": albl,
            "x8_real": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"]["X8_ORIG_TRAIL"] for e in sub]),
            "x13_af": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"]["X13_ANTI_FLY_23D"] for e in sub]),
        })
    # 4) 权重护盘剪刀差打假
    scis_audit = []
    for sflag, slbl in ((False, "☀️ 正常暖盘日（无剪刀差）"), (True, "⚠️ 权重护盘剪刀差日（上证托盘/中证1000失血）")):
        sub = [e for e in elite_ma3_real if bool(e.get("is_scissor", False)) is sflag]
        scis_audit.append({
            "scissor": sflag, "label": slbl,
            "x8_real": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"]["X8_ORIG_TRAIL"] for e in sub]),
            "x13_af": _calc_metrics_list([e["entries"]["E2_DIP15_REAL"]["X13_ANTI_FLY_23D"] for e in sub]),
        })
    truth_audit = {
        "slip_pct": SLIP_PCT,
        "fill_qual": fill_qual_audit,
        "zt_sample_cnt": len(zt_samples),
        "zt_anti_fly_pk": zt_anti_fly_pk,
        "anom_audit": anom_audit,
        "scis_audit": scis_audit,
    }
    return {
        "meta": {
            "update_time": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
            "stock_cnt": stock_cnt,
            "event_cnt": len(all_events),
            "date_range": f"{date_min} ~ {date_max}",
            "split_date": split_date,
            "slip_pct": SLIP_PCT,
            "elapsed_s": round(elapsed_s, 1),
        },
        "truth_audit": truth_audit,
        "pool_order": POOL_ORDER,
        "pool_cn": POOL_CN,
        "entry_order": ENTRY_ORDER,
        "entry_cn": ENTRY_CN,
        "exit_order": EXIT_ORDER,
        "exit_cn": EXIT_CN,
        "env_order": ENV_ORDER,
        "env_cn": ENV_CN,
        "fill_rates": fill_rates,
        "matrix": matrix,
        "topn_table": topn_table,
        "key_exits_topn": key_exits_topn,
        "champions": champions,
    }
def build_ai_static_digest_v156(report):
    m = report["meta"]
    def _f(v):
        return f"{float(v or 0.0):+.2f}%"
    lines = []
    lines.append(
        f"<h3>[V15.6 胜率冲刺与买卖全矩阵静态总表] 更新:{m['update_time']} | 股票:{m['stock_cnt']}只 | "
        f"暖盘主力信号:{m['event_cnt']}笔 | 区间:{m['date_range']} | 切分:{m['split_date']}</h3>"
    )
    lines.append("<h4>[总览: 各王牌池双半场稳赢冠军组合(样本>=35且均益>=0.40%且前后双正)]</h4><ul>")
    for ch in report["champions"]:
        bw, ba = ch["best_win"], ch["best_avg"]
        bw_s = f"{bw['env']}+{bw['entry']}+{bw['exit']} -> 胜{bw['win']}%/均{_f(bw['avg'])}/比{bw['pl']}/成{bw['fill']}%/连亏{bw['max_cl']}(前胜{bw['h1_win']}%{_f(bw['h1_avg'])}/后胜{bw['h2_win']}%{_f(bw['h2_avg'])}/{bw['cnt']}笔)" if bw else "无"
        ba_s = f"{ba['env']}+{ba['entry']}+{ba['exit']} -> 均{_f(ba['avg'])}/胜{ba['win']}%/比{ba['pl']}/成{ba['fill']}%/连亏{ba['max_cl']}(前{_f(ba['h1_avg'])}/后{_f(ba['h2_avg'])}/{ba['cnt']}笔)" if ba else "无"
        lines.append(f"<li>{ch['name']} | 最高胜率冠军: {bw_s} | 最高均益冠军: {ba_s}</li>")
    lines.append("</ul>")
    for env_k in ("MA3_UP", "WARM"):
        lines.append(f"<h4>[维度1-{env_k}: {ENV_CN[env_k]} · 四大王牌合池(ELITE_ALL) 5买法 × 12卖法完整PK]</h4><ul>")
        fr = report["fill_rates"][env_k]["ELITE_ALL"]
        for ek in ENTRY_ORDER:
            pts = []
            for xk in EXIT_ORDER:
                c = report["matrix"][env_k]["ELITE_ALL"][ek][xk]
                a, h1, h2 = c["all"], c["h1"], c["h2"]
                pts.append(f"{xk}:胜{a['win']}%/均{_f(a['avg'])}/比{a['pl']}/前{_f(h1['avg'])}/后{_f(h2['avg'])}")
            lines.append(f"<li>{ENTRY_CN[ek]}(成{fr[ek]}%/{report['matrix'][env_k]['ELITE_ALL'][ek]['X8_ORIG_TRAIL']['all']['cnt']}笔) | " + " | ".join(pts) + "</li>")
        lines.append("</ul>")
    lines.append("<h4>[维度2: 分信号池(MA3_UP) · 当天尾盘(E0) vs 次日温和低吸-1.5%(E2) vs 深绿-2.0%(E3)]</h4><ul>")
    for pk in ("LOW_QI", "DI_TO_QI", "TU_RES", "XI_RES", "TUI_RES"):
        fr = report["fill_rates"]["MA3_UP"][pk]
        for ek in ("E0_TAIL_NOW", "E2_DIP15_OPT", "E3_DIP20_OPT"):
            pts = []
            for xk in ("X2_TP20_SL35_2D", "X3_TP25_SL35_2D", "X5_TP30_SL45_2D", "X6_SPLIT25_BE_2D", "X8_ORIG_TRAIL", "X9_EARLY_BE_2D", "X11_SMART_T2_T3"):
                c = report["matrix"]["MA3_UP"][pk][ek][xk]
                a, h1, h2 = c["all"], c["h1"], c["h2"]
                pts.append(f"{xk}:胜{a['win']}%/均{_f(a['avg'])}/前{_f(h1['avg'])}/后{_f(h2['avg'])}")
            cnt_n = report["matrix"]["MA3_UP"][pk][ek]["X8_ORIG_TRAIL"]["all"]["cnt"]
            lines.append(f"<li>{POOL_CN[pk]}×{ek}(信号{fr['sig_n']}/成{fr[ek]}%/{cnt_n}笔) | " + " | ".join(pts) + "</li>")
    lines.append("</ul>")
    for env_k in ("MA3_UP", "WARM"):
        lines.append(f"<h4>[维度3-{env_k}: 每日选股区最高分 Top-1 / Top-2 / Top-3 实战限额模拟]</h4><ul>")
        for r in report["topn_table"][env_k]:
            pts = []
            for xk, xlbl in report["key_exits_topn"]:
                c = r["exits"][xk]
                a, h1, h2 = c["all"], c["h1"], c["h2"]
                pts.append(f"{xlbl}:胜{a['win']}%/均{_f(a['avg'])}/比{a['pl']}/累{_f(a['sum'])}/连亏{a['max_cl']}(前胜{h1['win']}%{_f(h1['avg'])}/后胜{h2['win']}%{_f(h2['avg'])}/{a['cnt']}笔)")
            lines.append(f"<li>{r['label']} × {r['entry']}(活跃{r['days']}天) | " + " | ".join(pts) + "</li>")
        lines.append("</ul>")
    ta = report.get("truth_audit") or {}
    lines.append(f"<h4>[维度4: 16人委员会四大硬指标打假专项（实盘扣滑点 {ta.get('slip_pct', SLIP_PCT)}%）]</h4><ul>")
    for fq in (ta.get("fill_qual") or []):
        m8, m13 = fq["x8_real"], fq["x13_af"]
        lines.append(f"<li>逆向选择-{fq['label']}(占比{fq['share']}%/{fq['cnt']}笔): 实盘卖8胜{m8['win']}%/均{_f(m8['avg'])} | 卖13防卖飞胜{m13['win']}%/均{_f(m13['avg'])}</li>")
    lines.append(f"<li>红太阳类专场(买后T+1封涨停共{ta.get('zt_sample_cnt', 0)}笔): " + " | ".join(
        f"{x['exit']}:胜{x['all']['win']}%/均{_f(x['all']['avg'])}(前{_f(x['h1']['avg'])}/后{_f(x['h2']['avg'])})"
        for x in (ta.get("zt_anti_fly_pk") or [])
    ) + "</li>")
    for aa in (ta.get("anom_audit") or []):
        m8 = aa["x8_real"]
        lines.append(f"<li>异动红线-{aa['label']}({m8['cnt']}笔): 实盘卖8胜{m8['win']}%/均{_f(m8['avg'])}/最差{_f(m8['max_loss'])}</li>")
    for sa in (ta.get("scis_audit") or []):
        m8 = sa["x8_real"]
        lines.append(f"<li>剪刀差-{sa['label']}({m8['cnt']}笔): 实盘卖8胜{m8['win']}%/均{_f(m8['avg'])}</li>")
    lines.append("</ul>")
    return "\n".join(lines)
HTML_TEMPLATE_V156 = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>V15.7 打假赛马场 · 7买法含滑点 × 14卖法含防卖飞 × 每日Top-N实战</title>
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
    .sec { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 14px; margin-bottom: 12px; }
    .sec h2 { margin: 0 0 6px 0; font-size: 15px; color: #facc15; }
    .sec .tip { font-size: 11.8px; color: #94a3b8; margin-bottom: 9px; }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 9px; margin-bottom: 8px; }
    table { width: 100%; border-collapse: collapse; min-width: 900px; font-size: 12px; }
    th, td { padding: 7px 7px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #162033; color: #cbd5e1; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; position: sticky; left: 0; background: #131c2e; z-index: 1; font-weight: 700; }
    th:first-child { background: #162033; z-index: 2; }
    .good { color: #4ade80; font-weight: 800; }
    .bad { color: #f87171; font-weight: 800; }
    .warn { color: #fbbf24; font-weight: 800; }
    .hi { color: #38bdf8; font-weight: 800; }
    .dim { font-size: 10.5px; color: #94a3b8; display: block; }
    .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
    .tab { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 11px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .tab.active { background: #facc15; color: #0f172a; border-color: #facc15; }
  </style>
</head>
<body>
<div class="wrap" id="btWrap">
  <div class="hero">
    <div class="hero-top">
      <div>
        <h1>🏆 V15.7 打假赛马场 · 7买法含滑点 × 14卖法含防卖飞 × 每日Top-N实战</h1>
        <div class="sub" id="metaSub">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="btn btn-gold" href="./index.html">← 返回实盘看板</a>
        <a class="btn btn-blue" href="./forward.html">📊 永久前向追踪池</a>
        <button class="btn btn-green" onclick="copyAiDigest(this)">📋 一键复制全表给AI</button>
        <button class="btn" style="background:linear-gradient(135deg,#059669,#0d9488);color:#fff;" id="btnBtShot" onclick="captureBacktestScreenshot()">📸 整页截图</button>
      </div>
    </div>
  </div>
  <div class="sec">
    <h2>一、各王牌池「最高胜率冠军」vs「最高均益冠军」（硬标准：样本≥35 + 前后半场双正 + 均益≥0.40%）</h2>
    <div class="tip">严禁靠“赢1%跑、亏8%死扛”刷假胜率！所有卖法严格遵守 A 股 T+1、双边扣费 0.20%、同K线先判止损、次日才激活保本的防造假铁律。</div>
    <div class="tbl-box" id="champBox"></div>
  </div>
  <div class="sec">
    <h2>二、7 大买法（含实盘滑点打假）× 14 大卖法深度赛马</h2>
    <div class="tip">正面对比「当天尾盘立马买」vs「次日平低开直接买」vs「次日温和绿盘低吸(-1.5% / -2.0%)」，并逐一拆解 12 套卖法的胜率、单笔均益、盈亏比与前后半场稳定性。</div>
    <div class="tabs" id="envTabs"></div>
    <div class="tabs" id="poolTabs"></div>
    <div class="tabs" id="entryTabs"></div>
    <div class="tbl-box" id="matrixBox"></div>
  </div>
  <div class="sec">
    <h2>三、每日选股区「最高分 Top 1 / Top 2 / Top 3」实战限额模拟（每天只挑最好的买）</h2>
    <div class="tip">按 V15.6 综合评分对当天选股区所有四大王牌排序，验证每天只买评分最高的 Top 1~3（并剔除亏损股）的真实胜率、累计单利与最大连亏次数。</div>
    <div class="tabs" id="topnEnvTabs"></div>
    <div class="tbl-box" id="topnBox"></div>
  </div>
  <div class="sec">
    <h2>四、16人委员会四大硬指标打假专项（实盘滑点 / 逆向选择 / 红太阳昨板防卖飞 / 剪刀差与异动）</h2>
    <div class="tip">拒绝纸面造假！全部基于实盘吃卖一滑点（+0.25%）真实核算，直接验证防卖飞双仓、剪刀差与异动红线到底值不值得保留。</div>
    <div class="tbl-box" id="truthBox"></div>
  </div>
  <details class="sec" id="aiStaticDigest">
    <summary style="cursor:pointer;font-size:13px;font-weight:800;color:#38bdf8;">🤖 AI直读静态完整数据总表（直接发本网页链接给AI即可敲定 V15.6 终极实盘买+卖+TopN规则）</summary>
    <div style="margin-top:8px;font-size:11.5px;color:#cbd5e1;line-height:1.6;">
__AI_STATIC_DIGEST__
    </div>
  </details>
</div>
<script>
const R = __REPORT_JSON__;
let curEnv = "MA3_NO_SCIS", curPool = "ELITE_ALL", curEntry = "E2_DIP15_REAL", curTopEnv = "MA3_NO_SCIS";
function clsS(v) { return v > 0 ? "good" : (v < 0 ? "bad" : ""); }
function fmtS(v) { return (v > 0 ? "+" : "") + Number(v || 0).toFixed(2) + "%"; }
(function init() {
  const m = R.meta;
  document.getElementById("metaSub").textContent =
    `更新 ${m.update_time} ｜ 主板(15~500亿) ${m.stock_cnt} 只 ｜ 暖盘主力信号 ${m.event_cnt} 笔 ｜ ${m.date_range}（训练/盲测切分 ${m.split_date}） ｜ 耗时 ${m.elapsed_s}s`;
  const fmtC = (o) => !o ? `<span class="dim">暂无双正达标组合</span>` :
    `<span class="good">胜 ${o.win}% · 均 ${fmtS(o.avg)}</span> · 比 ${o.pl}<span class="dim">${o.env} + ${o.entry} + ${o.exit}（成${o.fill}%/${o.cnt}笔/连亏${o.max_cl} · 前${fmtS(o.h1_avg)}/后${fmtS(o.h2_avg)}）</span>`;
  document.getElementById("champBox").innerHTML = `<table><thead><tr>
    <th>王牌信号池</th><th>🎯 最高胜率双赢冠军</th><th>💰 最高均益双赢冠军</th>
  </tr></thead><tbody>${R.champions.map(c => `<tr>
    <td>${c.name}</td><td>${fmtC(c.best_win)}</td><td>${fmtC(c.best_avg)}</td>
  </tr>`).join("")}</tbody></table>`;
  document.getElementById("envTabs").innerHTML = R.env_order.map(k =>
    `<button class="tab ${k===curEnv?'active':''}" onclick="curEnv='${k}';syncTabs('envTabs',this);renderMatrix()">${R.env_cn[k]}</button>`
  ).join("");
  document.getElementById("poolTabs").innerHTML = R.pool_order.map(k =>
    `<button class="tab ${k===curPool?'active':''}" onclick="curPool='${k}';syncTabs('poolTabs',this);renderMatrix()">${R.pool_cn[k]}</button>`
  ).join("");
  document.getElementById("entryTabs").innerHTML = R.entry_order.map(k =>
    `<button class="tab ${k===curEntry?'active':''}" onclick="curEntry='${k}';syncTabs('entryTabs',this);renderMatrix()">${R.entry_cn[k]}</button>`
  ).join("");
  document.getElementById("topnEnvTabs").innerHTML = ["MA3_NO_SCIS","MA3_UP","WARM"].map(k =>
    `<button class="tab ${k===curTopEnv?'active':''}" onclick="curTopEnv='${k}';syncTabs('topnEnvTabs',this);renderTopN()">${R.env_cn[k]}</button>`
  ).join("");
  renderMatrix();
  renderTopN();
  renderTruthAudit();
})();
function renderTruthAudit() {
  const ta = R.truth_audit || {};
  const box = document.getElementById("truthBox");
  if (!box) return;
  const rows1 = (ta.fill_qual || []).map(x => `<tr>
    <td>逆向选择 · ${x.label}</td><td>${x.cnt} 笔 (${x.share}%)</td>
    <td class="${x.x8_real.win>=55?'good':'warn'}">${x.x8_real.win}%</td>
    <td class="${clsS(x.x8_real.avg)}">${fmtS(x.x8_real.avg)}</td>
    <td class="${clsS(x.x13_af.avg)}">${fmtS(x.x13_af.avg)} (胜${x.x13_af.win}%)</td>
    <td class="bad">${fmtS(x.x8_real.max_loss)}</td>
  </tr>`).join("");
  const rows2 = (ta.zt_anti_fly_pk || []).map(x => `<tr>
    <td>红太阳类(T+1涨停·共${ta.zt_sample_cnt||0}笔) · ${x.label}</td><td>${x.all.cnt} 笔</td>
    <td class="${x.all.win>=55?'good':'hi'}">${x.all.win}%</td>
    <td class="${clsS(x.all.avg)}">${fmtS(x.all.avg)}</td>
    <td class="${clsS(x.h1.avg)}">前${fmtS(x.h1.avg)} / 后${fmtS(x.h2.avg)}</td>
    <td class="warn">连亏${x.all.max_cl}次</td>
  </tr>`).join("");
  const rows3 = (ta.anom_audit || []).map(x => `<tr>
    <td>异动红线 · ${x.label}</td><td>${x.x8_real.cnt} 笔</td>
    <td class="${x.x8_real.win>=55?'good':'warn'}">${x.x8_real.win}%</td>
    <td class="${clsS(x.x8_real.avg)}">${fmtS(x.x8_real.avg)}</td>
    <td class="${clsS(x.x13_af.avg)}">${fmtS(x.x13_af.avg)} (胜${x.x13_af.win}%)</td>
    <td class="bad">${fmtS(x.x8_real.max_loss)}</td>
  </tr>`).join("");
  const rows4 = (ta.scis_audit || []).map(x => `<tr>
    <td>剪刀差总闸 · ${x.label}</td><td>${x.x8_real.cnt} 笔</td>
    <td class="${x.x8_real.win>=55?'good':'warn'}">${x.x8_real.win}%</td>
    <td class="${clsS(x.x8_real.avg)}">${fmtS(x.x8_real.avg)}</td>
    <td class="${clsS(x.x13_af.avg)}">${fmtS(x.x13_af.avg)} (胜${x.x13_af.win}%)</td>
    <td class="bad">${fmtS(x.x8_real.max_loss)}</td>
  </tr>`).join("");
  box.innerHTML = `<table><thead><tr>
    <th>打假测试维度（全部基于实盘 +${ta.slip_pct || 0.25}% 滑点）</th>
    <th>样本量</th><th>胜率</th><th>卖法8实盘均益</th><th>卖13防卖飞 / 双半场对比</th><th>风控极值</th>
  </tr></thead><tbody>${rows1}${rows2}${rows3}${rows4}</tbody></table>`;
}
function syncTabs(pid, btn) {
  document.getElementById(pid).querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
}
function renderMatrix() {
  const fr = R.fill_rates[curEnv][curPool];
  const exMap = R.matrix[curEnv][curPool][curEntry];
  document.getElementById("matrixBox").innerHTML = `<table><thead><tr>
    <th>卖法规则（信号 ${fr.sig_n} 笔 · 当前买法成交率 ${fr[curEntry]}%）</th>
    <th>成交笔数</th><th>🎯 胜率</th><th>💰 扣费均益</th><th>盈亏比</th><th>最大连亏</th>
    <th>前半段(训练)</th><th>后半段(盲测)</th><th>双半场定性</th>
  </tr></thead><tbody>${R.exit_order.map(xk => {
    const c = exMap[xk], a = c.all, h1 = c.h1, h2 = c.h2;
    const dual = a.cnt >= 30 && h1.avg > 0 && h2.avg > 0;
    return `<tr>
      <td>${R.exit_cn[xk]}</td><td>${a.cnt}</td>
      <td class="${a.win>=55?'good':(a.win>=50?'hi':'warn')}">${a.win}%</td>
      <td class="${clsS(a.avg)}">${fmtS(a.avg)}</td>
      <td>${a.pl}</td><td class="warn">${a.max_cl}次</td>
      <td class="${clsS(h1.avg)}">${fmtS(h1.avg)}<span class="dim">胜${h1.win}% · ${h1.cnt}笔</span></td>
      <td class="${clsS(h2.avg)}">${fmtS(h2.avg)}<span class="dim">胜${h2.win}% · ${h2.cnt}笔</span></td>
      <td class="${dual?'good':'warn'}">${dual?'🏆 双半场稳赢':'分化/样本小'}</td>
    </tr>`;
  }).join("")}</tbody></table>`;
}
function renderTopN() {
  const rows = R.topn_table[curTopEnv] || [];
  const xcols = R.key_exits_topn || [];
  const cell = (c) => {
    const a = c.all, h1 = c.h1, h2 = c.h2;
    if (!a.cnt) return `<span class="dim">-</span>`;
    return `<span class="${a.win>=55?'good':'hi'}">胜${a.win}%</span> · <span class="${clsS(a.avg)}">${fmtS(a.avg)}</span><span class="dim">比${a.pl} · 累${fmtS(a.sum)} · 连亏${a.max_cl} · ${a.cnt}笔</span><span class="dim">前${fmtS(h1.avg)} / 后${fmtS(h2.avg)}</span>`;
  };
  document.getElementById("topnBox").innerHTML = `<table><thead><tr>
    <th>每日限额档位 × 买法</th>${xcols.map(x => `<th>${x[1]}</th>`).join("")}
  </tr></thead><tbody>${rows.map(r => `<tr>
    <td>${r.label}<span class="dim">${r.entry_cn}（触发${r.days}天）</span></td>
    ${xcols.map(x => `<td>${cell(r.exits[x[0]])}</td>`).join("")}
  </tr>`).join("")}</tbody></table>`;
}
function copyAiDigest(btn) {
  const det = document.getElementById("aiStaticDigest");
  if (!det) return;
  const wasOpen = det.open;
  if (!wasOpen) det.open = true;
  const body = det.querySelector("div");
  const txt = ((body ? body.innerText : det.innerText) || det.textContent || "").trim();
  if (!wasOpen) det.open = false;
  if (!txt) return;
  const doneTip = () => {
    btn.textContent = "✅ 已复制全表！直接粘贴给AI";
    setTimeout(() => { btn.textContent = "📋 一键复制全表给AI"; }, 2500);
  };
  const fallbackCopy = () => {
    try {
      const ta = document.createElement("textarea");
      ta.value = txt;
      ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      document.execCommand("copy");
      ta.remove();
      doneTip();
    } catch (_) {
      alert("当前浏览器限制自动复制，请展开底部静态总表后全选复制。");
    }
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(doneTip).catch(fallbackCopy);
  } else {
    fallbackCopy();
  }
}

let BT_H2C_PROMISE = null;
function loadBtHtml2Canvas() {
  if (window.html2canvas) return Promise.resolve(window.html2canvas);
  if (BT_H2C_PROMISE) return BT_H2C_PROMISE;
  const urls = [
    "https://registry.npmmirror.com/html2canvas/1.4.1/files/dist/html2canvas.min.js",
    "https://cdn.staticfile.net/html2canvas/1.4.1/html2canvas.min.js",
    "https://cdn.jsdelivr.net/npm/html2canvas@1.4.1/dist/html2canvas.min.js",
  ];
  BT_H2C_PROMISE = new Promise((resolve, reject) => {
    let idx = 0;
    const tryNext = () => {
      if (window.html2canvas) return resolve(window.html2canvas);
      if (idx >= urls.length) { BT_H2C_PROMISE = null; return reject(new Error("截图组件加载失败，请检查网络")); }
      const sc = document.createElement("script");
      sc.src = urls[idx++];
      sc.onload = () => window.html2canvas ? resolve(window.html2canvas) : tryNext();
      sc.onerror = tryNext;
      document.head.appendChild(sc);
    };
    tryNext();
  });
  return BT_H2C_PROMISE;
}
function ensureBtShotModal() {
  let bg = document.getElementById("btShotModal");
  if (bg) return bg;
  bg = document.createElement("div");
  bg.id = "btShotModal";
  bg.style.cssText = "display:none;position:fixed;inset:0;background:rgba(2,6,14,0.94);z-index:300;align-items:center;justify-content:center;padding:12px;";
  bg.onclick = (e) => { if (e.target === bg) bg.style.display = "none"; };
  bg.innerHTML = `
    <div onclick="event.stopPropagation()" style="width:100%;max-width:560px;max-height:90vh;display:flex;flex-direction:column;background:#0f172a;border:1.5px solid #34d399;border-radius:14px;padding:12px;color:#e2e8f0;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
        <span style="font-size:12px;color:#86efac;font-weight:800;">✅ 赛马回测报告长图已生成（已尝试自动下载，也可长按图片保存）</span>
        <button onclick="document.getElementById('btShotModal').style.display='none'" style="border:1px solid #475569;background:#1e293b;color:#f8fafc;border-radius:7px;padding:4px 10px;font-weight:700;cursor:pointer;">关闭 ✕</button>
      </div>
      <div style="flex:1;overflow-y:auto;-webkit-overflow-scrolling:touch;border:1px solid #1e293b;border-radius:10px;background:#090d16;padding:4px;text-align:center;">
        <img id="btShotImg" src="" alt="赛马回测长图" style="width:100%;height:auto;border-radius:8px;display:block;-webkit-touch-callout:default;user-select:auto;">
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:10px;">
        <a id="btShotDl" href="#" download="V15.7赛马报告.png" style="background:#059669;color:#fff;text-decoration:none;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;">💾 再次保存PNG</a>
        <button onclick="document.getElementById('btShotModal').style.display='none'" style="border:none;background:#334155;color:#f8fafc;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;cursor:pointer;">完成</button>
      </div>
    </div>`;
  document.body.appendChild(bg);
  return bg;
}
async function captureBacktestScreenshot() {
  const wrap = document.getElementById("btWrap");
  if (!wrap) return;
  const btn = document.getElementById("btnBtShot");
  const orig = btn ? btn.textContent : "📸 整页截图";
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 生成中..."; }
  const prevY = window.scrollY;
  const navEl = wrap.querySelector(".nav-btns");
  if (navEl) navEl.style.display = "none";
  try {
    const h2c = await loadBtHtml2Canvas();
    window.scrollTo(0, 0);
    await new Promise(r => setTimeout(r, 90));
    let capW = wrap.scrollWidth;
    wrap.querySelectorAll("table").forEach(tb => {
      if (tb.scrollWidth + 32 > capW) capW = tb.scrollWidth + 32;
    });
    const canvas = await h2c(wrap, {
      backgroundColor: "#070b14",
      scale: Math.min(window.devicePixelRatio || 2, 2),
      useCORS: true, allowTaint: true, logging: false,
      scrollX: 0, scrollY: 0,
      width: capW, height: wrap.scrollHeight,
      windowWidth: Math.max(document.documentElement.clientWidth, capW + 24),
      windowHeight: Math.max(document.documentElement.clientHeight, wrap.scrollHeight + 80),
      onclone: (clonedDoc) => {
        const cEl = clonedDoc.getElementById("btWrap");
        if (cEl) {
          cEl.style.width = capW + "px";
          cEl.style.maxWidth = "none";
          cEl.querySelectorAll("*").forEach(nd => {
            const st = clonedDoc.defaultView ? clonedDoc.defaultView.getComputedStyle(nd) : null;
            if (st && (st.overflowX === "auto" || st.overflowX === "scroll")) {
              nd.style.overflowX = "visible";
              nd.style.maxWidth = "none";
            }
          });
        }
      }
    });
    const url = canvas.toDataURL("image/png");
    const fname = `V15.7赛马回测报告_${(D && D.meta && D.meta.trade_date) || "report"}.png`;
    try { const a = document.createElement("a"); a.href = url; a.download = fname; document.body.appendChild(a); a.click(); a.remove(); } catch (_) {}
    const modal = ensureBtShotModal();
    const img = document.getElementById("btShotImg");
    const dl = document.getElementById("btShotDl");
    if (img) img.src = url;
    if (dl) { dl.href = url; dl.download = fname; }
    modal.style.display = "flex";
  } catch (e) {
    alert("截图失败：" + ((e && e.message) || e));
  } finally {
    if (navEl) navEl.style.display = "";
    window.scrollTo(0, prevY);
    if (btn) { btn.disabled = false; btn.textContent = orig; }
  }
}

</script>
</body>
</html>
"""
def main():
    t0 = time.time()
    print(f"🚀 启动 V15.7 16人委员会打假赛马场（7买法含滑点 × 14卖法含防卖飞 × 4环境含剪刀差 · {BT_MAX_STOCKS}只 × {BT_DAYS}日）...", flush=True)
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
    _, z1000_map = v98.get_peer_benchmark(50.0, days=BT_DAYS)
    scissor_map = {}
    z_dates = sorted(z1000_map.keys()) if isinstance(z1000_map, dict) else []
    z_pct_map = {}
    for zi in range(1, len(z_dates)):
        zd0, zd1 = z_dates[zi - 1], z_dates[zi]
        c0, c1 = float(z1000_map.get(zd0) or 0.0), float(z1000_map.get(zd1) or 0.0)
        if c0 > 0 and c1 > 0:
            z_pct_map[zd1] = (c1 - c0) / c0 * 100.0
    for d in idx_dates:
        sh_p = float(idx_map[d][3])
        z_p = z_pct_map.get(d)
        scissor_map[d] = v13.check_scissor_guard(sh_p, z_p) if z_p is not None else False
    scis_days = sum(1 for v in scissor_map.values() if v)
    print(f"  宏观剪刀差探测就绪：区间内共识别 {scis_days} 个权重护盘剪刀差日", flush=True)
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
    # 阶段一：并发拉取全量K线并重建逐日真实广度
    print(f"阶段一：拉取 {len(target_q)} 只主板历史K线并重建逐日广度库...", flush=True)
    loaded_pairs = []
    day_stat = {}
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
    up_hist = []
    for d in sorted(day_stat.keys()):
        tot, up_c, dt_c = day_stat[d]
        up_r = round(up_c / tot * 100.0, 1) if tot >= 150 else 50.0
        dt_r = round(dt_c / tot * 100.0, 2) if tot >= 150 else 0.0
        up_hist.append(up_r)
        ma3_r = round(sum(up_hist[-3:]) / len(up_hist[-3:]), 1)
        breadth_map[d] = (up_r, dt_r, ma3_r)
    # 阶段二：并发抽取所有 V15.5 封版主力信号并跑 5买 × 12卖模拟
    print("阶段二：对 V15.5 封版王牌池执行 5大买法 × 12大卖法 × 每日最高分 Top-N 模拟...", flush=True)
    all_events = []
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = [
            ex.submit(analyze_stock_v156, q, df, idx_map, sh_bull20_map, breadth_map, split_date, scissor_map)
            for q, df in loaded_pairs
        ]
        for fut in as_completed(futs):
            try:
                evs = fut.result()
                if evs:
                    all_events.extend(evs)
            except Exception:
                pass
            done_cnt += 1
            if done_cnt % 300 == 0 or done_cnt == len(loaded_pairs):
                print(f"  阶段二进度：{done_cnt}/{len(loaded_pairs)} 只 ｜ 收集暖盘信号 {len(all_events)} 笔（{time.time() - t0:.1f}s）", flush=True)
    report = build_report_v156(all_events, len(loaded_pairs), date_min, date_max, split_date, time.time() - t0)
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    static_digest = build_ai_static_digest_v156(report)
    html = (
        HTML_TEMPLATE_V156
        .replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False).replace("</", "<\\/"))
        .replace("__AI_STATIC_DIGEST__", static_digest)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V15.6 胜率冲刺赛马报告已生成：{HTML_OUT}（总耗时 {time.time() - t0:.1f}s）", flush=True)
if __name__ == "__main__":
    main()