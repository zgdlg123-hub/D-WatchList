import numpy as np
import pandas as pd

# ==================== V19.1 双条件融合模块（仅保留 6年全牛熊验真最稳的 2 个条件） ====================
# 20人投研委员会 2020~2026（2951只全主板×1470日）实测精简版：
# - 去掉低频 F07 与拖累 2026 年的 F12，只留最核心、最高胜率/低位高赔率的 2 个条件：
# 1) COND_F05_LOCK：低位锁筹真龙首板（近60日获利盘 75%~96.5% + 上方2~12%套牢压顶 < 15% + 10日吸筹比 UDV10 >= 1.20 + 股价>=4元/日额>=3000万 + 首板非一字/无炸板/换手2~16%）
# 2) COND_F01_VCP：底部蓄势 VCP 起爆（基础筹码获利70~96.5%且压顶<35% + 120日低位<=0.42 + 近60日涨幅<=22% + 20日振幅<=15.5% + 均线粘合<=4.5% + 放量1.4~3.2x + 股价>=4元/日额>=3000万）
# - 买法与卖法建议（附在每条命中结果中，可直接接入你的主引擎与钉钉/Watch）：
# * COND_F05_LOCK：次日 -3.5%~+1.5% 内回踩昨收 -1.5% 绿吸；-4.5% 止损，+3% 卖半，保本冲 +7% 或 T+5 清
# * COND_F01_VCP：次日 -1.5%~+3.5% 内突破昨收 +1.5% 买；-6.0% 止损，盈利超 +5% 后收盘破 MA10 走，最长 T+20


def _rmean(arr, win):
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = (cs[win:] - cs[:-win]) / float(win)
    return out


def _rsum(arr, win):
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = cs[win:] - cs[:-win]
    return out


def eval_v19_two_conditions(df_ohlcv, float_mv=0.0, capital=0.0, sh_bull20=True, sh_ma60_safe=True):
    """输入单只股票前复权日K DataFrame（需含 date/open/high/low/close/volume，列名不区分大小写）， 返回最新一根K线命中的条件列表（0个、1个或2个）。 Parameters ---------- df_ohlcv : pd.DataFrame 至少 130 行日K数据 float_mv : float 流通市值（单位：亿元），可选；若传入则用于精确估算换手率 capital : float 流通股本（单位：手），可选兜底 sh_bull20 : bool 大盘（上证）是否站稳 MA20（默认 True，建议由主引擎传入真实大盘状态） sh_ma60_safe : bool 大盘（上证）是否站稳 MA60 季线且 MA20 斜率 >= -0.40%（默认 True，建议由主引擎传入） Returns ------- list[dict] 每项包含 cond_id, cond_name, score, gate_ok, close, pct, buy_range, stop_px, tp_hint, win_chip, ov_ratio, udv10 """
    if df_ohlcv is None or len(df_ohlcv) < 130:
        return []

    col_map = {str(c).lower(): c for c in df_ohlcv.columns}
    c_date = col_map.get("date") or col_map.get("trade_date") or col_map.get("time")
    c_open = col_map.get("open") or col_map.get("o")
    c_high = col_map.get("high") or col_map.get("h")
    c_low = col_map.get("low") or col_map.get("l")
    c_close = col_map.get("close") or col_map.get("c")
    c_vol = col_map.get("volume") or col_map.get("vol") or col_map.get("v")
    if not all([c_open, c_high, c_low, c_close, c_vol]):
        return []

    dates = [str(x)[:10] for x in df_ohlcv[c_date]] if c_date else [""] * len(df_ohlcv)
    O = df_ohlcv[c_open].to_numpy(dtype=np.float64)
    H = df_ohlcv[c_high].to_numpy(dtype=np.float64)
    L = df_ohlcv[c_low].to_numpy(dtype=np.float64)
    C = df_ohlcv[c_close].to_numpy(dtype=np.float64)
    V = df_ohlcv[c_vol].to_numpy(dtype=np.float64)

    n = len(C)
    i = n - 1
    c_i = float(C[i])
    prev_c_i = float(C[i - 1]) if C[i - 1] > 0 else np.nan
    pct_i = float((c_i - prev_c_i) / prev_c_i * 100.0) if (not np.isnan(prev_c_i) and prev_c_i > 0) else np.nan
    amt_wan_i = float(c_i * V[i] * 100.0 / 10000.0)

    # 基础安全与流动性底线（股价 >= 4元，日成交额 >= 3000万）
    if np.isnan(pct_i) or c_i < 4.0 or amt_wan_i < 3000.0:
        return []

    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    pct_all = (C - prev_C) / np.where(prev_C > 0, prev_C, np.nan) * 100.0
    zt_px = np.round(prev_c_i * 1.10 + 1e-8, 2) if not np.isnan(prev_c_i) else 0.0
    is_zt_i = bool(c_i >= zt_px - 0.005 and pct_i >= 9.5)
    is_flat_i = bool(abs(float(H[i]) - float(L[i])) <= max(0.01, c_i * 0.001))
    one_word_zt_i = bool(is_zt_i and is_flat_i)
    touch_fail_i = bool(float(H[i]) >= zt_px - 0.005 and (not is_zt_i))

    prev_prev_c = float(C[i - 2]) if C[i - 2] > 0 else np.nan
    prev_pct_i = float((prev_c_i - prev_prev_c) / prev_prev_c * 100.0) if (not np.isnan(prev_prev_c) and prev_prev_c > 0) else 0.0
    prev_zt_px = np.round(prev_prev_c * 1.10 + 1e-8, 2) if not np.isnan(prev_prev_c) else 0.0
    prev_zt_i = bool(prev_c_i >= prev_zt_px - 0.005 and prev_pct_i >= 9.5)

    ma5 = _rmean(C, 5)
    ma10 = _rmean(C, 10)
    ma20 = _rmean(C, 20)
    m5, m10, m20 = float(ma5[i]), float(ma10[i]), float(ma20[i])
    if any(np.isnan(x) for x in (m5, m10, m20)):
        return []

    ret60_i = float((c_i - float(C[i - 60])) / float(C[i - 60]) * 100.0) if C[i - 60] > 0 else 0.0
    hl_rng = max(float(H[i] - L[i]), 1e-6)
    ch_i = float((c_i - float(L[i])) / hl_rng)
    vr5_i = float(V[i] / max(float(np.mean(V[i - 4:i + 1])), 1e-6))

    # 近10日上涨日均量 ÷ 下跌日均量（免费版类暗盘吸筹比）
    sub_c = C[i - 9:i + 1]
    sub_pc = prev_C[i - 9:i + 1]
    sub_v = V[i - 9:i + 1]
    up_m = sub_c >= sub_pc
    dn_m = sub_c < sub_pc
    up_av = float(np.sum(sub_v[up_m])) / max(int(np.sum(up_m)), 1)
    dn_av = float(np.sum(sub_v[dn_m])) / max(int(np.sum(dn_m)), 1)
    udv_i = up_av / max(dn_av, 1e-6)

    # 20日振幅 & 120日位置
    amp_i = float((np.max(H[i - 19:i + 1]) - np.min(L[i - 19:i + 1])) / max(float(np.min(L[i - 19:i + 1])), 1e-6) * 100.0)
    prev_amp = float((np.max(H[i - 20:i]) - np.min(L[i - 20:i])) / max(float(np.min(L[i - 20:i])), 1e-6) * 100.0)
    hhv120 = float(np.max(H[i - 119:i + 1]))
    llv120 = float(np.min(L[i - 119:i + 1]))
    p120_i = (c_i - llv120) / max(hhv120 - llv120, 1e-6)

    # 换手率估算
    if float_mv > 0.5:
        turn_i = min(max(float(V[i] / max((float_mv * 1e6) / c_i, 1.0) * 100.0), 0.0), 80.0)
    elif capital > 0:
        turn_i = min(max(float(V[i] / max(float(capital), 1.0) * 100.0), 0.0), 80.0)
    else:
        turn_i = 5.0

    # 近60日成交量加权获利盘 & 上方2~12%密集成交套牢压顶比例
    w_v = V[i - 59:i + 1]
    tot_v = float(np.sum(w_v))
    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) / 4.0
    if tot_v > 0:
        win_chip = float(np.sum(w_v[typ_p <= c_i * 1.005])) / tot_v * 100.0
        ov_ratio = float(np.sum(w_v[(typ_p > c_i * 1.02) & (typ_p <= c_i * 1.12)])) / tot_v * 100.0
    else:
        win_chip, ov_ratio = 50.0, 50.0

    ultra_chip_ok = (75.0 <= win_chip <= 96.5) and (ov_ratio < 15.0)
    base_chip_ok = (70.0 <= win_chip <= 96.5) and (ov_ratio < 35.0)

    out = []

    # 条件 1：F05 锁筹真龙首板（极纯筹码 + 吸筹比>=1.20 + 首板非一字/无炸板/换手2~16%）
    if (
        ultra_chip_ok and is_zt_i and (not prev_zt_i) and (not one_word_zt_i)
        and ret60_i <= 38.0 and (2.0 <= turn_i <= 16.0) and prev_amp <= 24.0
        and (not touch_fail_i) and c_i > m20 and udv_i >= 1.20
    ):
        dip_px = round(c_i * 0.985, 2)
        out.append({
            "cond_id": "COND_F05_LOCK",
            "cond_name": "条件1·锁筹真龙首板(极纯筹码)",
            "score": round(88.0 - prev_amp * 0.4 + udv_i * 4.0 - ov_ratio * 0.3, 1),
            "gate_ok": bool(sh_bull20),
            "date": dates[i],
            "close": round(c_i, 2),
            "pct": round(pct_i, 2),
            "buy_range": f"{round(c_i * 0.965, 2)}~{round(c_i * 1.015, 2)} 踩 {dip_px} 绿吸",
            "stop_px": round(dip_px * 0.955, 2),
            "tp_hint": f"+3%({round(dip_px * 1.03, 2)})卖半 · 保本冲+7%或T+5清",
            "win_chip": round(win_chip, 1),
            "ov_ratio": round(ov_ratio, 1),
            "udv10": round(udv_i, 2),
        })

    # 条件 2：F01 底部蓄势 VCP 起爆（形态提纯 + 基础筹码真空 + MA60大盘季线闸）
    ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
    if (
        base_chip_ok and (not is_zt_i) and p120_i <= 0.42 and ret60_i <= 22.0
        and amp_i <= 15.5 and ma_spread <= 0.045
        and (3.0 <= pct_i <= 8.2) and (1.4 <= vr5_i <= 3.2) and ch_i >= 0.75 and c_i > m20
    ):
        trig = round(c_i * 1.015, 2)
        out.append({
            "cond_id": "COND_F01_VCP",
            "cond_name": "条件2·底部蓄势VCP起爆(季线闸)",
            "score": round(86.0 - amp_i + udv_i * 5.0 + pct_i - ov_ratio * 0.25, 1),
            "gate_ok": bool(sh_bull20 and sh_ma60_safe),
            "date": dates[i],
            "close": round(c_i, 2),
            "pct": round(pct_i, 2),
            "buy_range": f"{round(c_i * 0.985, 2)}~{round(c_i * 1.035, 2)} 破 {trig} 买",
            "stop_px": round(trig * 0.94, 2),
            "tp_hint": f"盈超+5%({round(trig * 1.05, 2)})后收盘破MA10({round(m10, 2)})走",
            "win_chip": round(win_chip, 1),
            "ov_ratio": round(ov_ratio, 1),
            "udv10": round(udv_i, 2),
        })

    return out