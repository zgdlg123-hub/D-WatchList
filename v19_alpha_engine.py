import base64
import datetime
import hashlib
import hmac
import html
import json
import math
import os
import time
import urllib.parse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests

import core_v98 as v98

# ==================== V19.0 全维三核实盘选股与风控引擎（16人投研委员会 · 4.8年Walk-Forward验真版） ====================
# 架构定型依据（2951只全主板 × 1170交易日 2022~2026 终极决赛）：
# - 核心A [40% · 独立2槽]：F01 底部蓄势VCP + 筹码真空 + MA60刹车（单核全周期+72.6% / 回撤-16.55% / 盲测回撤-8.60% / 卡玛2.45）
# - 核心B [40% · 独立2槽]：F12 中大盘机构趋势 + 筹码真空 + MA60刹车（全样本1258笔 / 盲测胜率52.1% / 盲测均益+2.49% / 与F01相关-0.03）
# - 核心C [20% · 独立1槽]：F05 低位锁筹首板 + 筹码真空 + MA60刹车（盲测胜率60.9%~65.0% / 2023~2026连4年正收益 / 严锁1槽防挤占主仓）
# - 账户总风控：上证MA60季线总刹车 + 5槽物理分仓隔离 + 连亏3笔自动降半仓护盾 + 严禁自动删除已选池（手动清理）

POOL_FILE = "v19_pool.json"
STATE_FILE = "v19_risk_state.json"
JSON_OUT = "docs/v19_data.json"
HTML_OUT = "docs/v19_alpha.html"
LOOKBACK_DAYS = int(os.environ.get("V19_LOOKBACK_DAYS", "180"))
MAX_STOCKS = int(os.environ.get("V19_MAX_STOCKS", "5000"))

DINGTALK_WEBHOOK = os.environ.get("DINGTALK_WEBHOOK", "").strip()
DINGTALK_SECRET = os.environ.get("DINGTALK_SECRET", "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
WECOM_WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()
ENABLE_PUSH = os.environ.get("V19_ENABLE_PUSH", "true").strip().lower() in ("1", "true", "yes", "on")

CORE_META = {
    "F01_BOTTOM_VCP": {
        "short": "F01·底部VCP",
        "title": "核心A · 底部蓄势VCP起爆(筹码真空)",
        "slots": 2,
        "slot_pct": 20,
        "buy_rule": "次日开盘 -1.5%~+3.5% 内，右侧突破昨收 +1.5% 确认买",
        "sell_rule": "波段趋势退出：-6.0% 硬止损 ｜ 盈利曾超 +5% 后收盘破 MA10 落袋 ｜ 最长 T+20",
        "gate_desc": "SH≥MA60(20线不急跌) + SH≥MA20 + 广度≥45% + 3日广度≥45% + 非周五",
    },
    "F12_BIG_INST": {
        "short": "F12·机构趋势",
        "title": "核心B · 中大盘机构稳健趋势(筹码真空)",
        "slots": 2,
        "slot_pct": 20,
        "buy_rule": "次日开盘 -3.0%~+2.5% 窗口内开盘直买（中大盘好成交）",
        "sell_rule": "波段趋势退出：-6.0% 硬止损 ｜ 盈利曾超 +5% 后收盘破 MA10 落袋 ｜ 最长 T+20",
        "gate_desc": "SH≥MA60(20线不急跌) + SH≥MA20 + 全主板量比≥0.95 + 跌停<30家",
    },
    "F05_ZT1_LOCK": {
        "short": "F05·锁筹首板",
        "title": "核心C · 低位锁筹首板副攻(限1槽20%)",
        "slots": 1,
        "slot_pct": 20,
        "buy_rule": "次日开盘 -3.5%~+1.5% 内，回踩昨收 -1.5% 绿盘低吸（绝不追高开）",
        "sell_rule": "短线对称T+5卖7：-4.5% 硬损 ｜ +3% 卖半 ｜ 余半保本冲 +7% 或满 T+5 清",
        "gate_desc": "SH≥MA60(20线不急跌) + SH≥MA20 + 广度≥45% + 3日广度≥45% + 非周五",
    },
}


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _fetch_qq_kline_fast(symbol, count=200):
    """单次直连腾讯免费前复权日K，仅拉近180~200根（约0.03秒/只）"""
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{count},qfq"
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=7)
        if r.status_code != 200:
            return []
        js = r.json()
        node = (js.get("data") or {}).get(symbol) or {}
        raw = node.get("qfqday") or node.get("day") or []
        out = []
        for row in raw:
            if len(row) < 6:
                continue
            d = str(row[0])[:10]
            o, c, h, l, v = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
            if c <= 0 or h < l:
                continue
            out.append((d, o, h, l, c, v))
        return out
    except Exception:
        return []


def _rolling_mean(arr, win):
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = (cs[win:] - cs[:-win]) / float(win)
    return out


def _rolling_sum(arr, win):
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[win - 1:] = cs[win:] - cs[:-win]
    return out


def _worker_scan_latest(args):
    """多核单股扫描：严格 1:1 复现 Alpha Factory 终极决赛验真的 F01 / F12 / F05 与筹码真空判定"""
    item, rows = args
    n = len(rows)
    if n < 130:
        return None
    dates = [r[0] for r in rows]
    O = np.array([r[1] for r in rows], dtype=np.float64)
    H = np.array([r[2] for r in rows], dtype=np.float64)
    L = np.array([r[3] for r in rows], dtype=np.float64)
    C = np.array([r[4] for r in rows], dtype=np.float64)
    V = np.array([r[5] for r in rows], dtype=np.float64)

    prev_C = np.roll(C, 1); prev_C[0] = np.nan
    pct = (C - prev_C) / np.where(prev_C > 0, prev_C, np.nan) * 100.0

    # 涨停/跌停/一字板/炸板
    zt_px = np.round(prev_C * 1.10 + 1e-8, 2)
    dt_px = np.round(prev_C * 0.90 + 1e-8, 2)
    zt = (C >= zt_px - 0.005) & (pct >= 9.5)
    dt = (C <= dt_px + 0.005) & (pct <= -9.5)
    touch_fail = (H >= zt_px - 0.005) & (~zt)
    is_flat = np.abs(H - L) <= np.maximum(0.01, C * 0.001)
    one_word_zt = zt & is_flat

    # 近 25 日统计贡献（用于精确计算全市场当日广度、3日均广度、20日全市场量比、跌停家数）
    est_amt_wan = C * V * 100.0 / 10000.0
    tail_start = max(1, n - 25)
    mkt_tail = []
    for k in range(tail_start, n):
        mkt_tail.append((
            dates[k],
            1 if (not np.isnan(pct[k]) and pct[k] > 0.05) else 0,
            1 if bool(dt[k]) else 0,
            float(est_amt_wan[k]) if not np.isnan(est_amt_wan[k]) else 0.0,
        ))

    i = n - 1
    c_i = float(C[i])
    ret60_i = float((C[i] - C[i - 60]) / C[i - 60] * 100.0) if C[i - 60] > 0 else np.nan
    if c_i < 2.2 or np.isnan(pct[i]) or np.isnan(ret60_i):
        return (dates[i], ret60_i, mkt_tail, [])

    # 流动性硬过滤（日成交额 >= 1500 万，手机端好进好出）
    if est_amt_wan[i] < 1500.0:
        return (dates[i], ret60_i, mkt_tail, [])

    ma5 = _rolling_mean(C, 5)
    ma10 = _rolling_mean(C, 10)
    ma20 = _rolling_mean(C, 20)
    ma60 = _rolling_mean(C, 60)
    m5, m10, m20, m60_v = float(ma5[i]), float(ma10[i]), float(ma20[i]), float(ma60[i])
    if any(np.isnan(x) for x in (m5, m10, m20, m60_v)):
        return (dates[i], ret60_i, mkt_tail, [])

    ma20_up = (not np.isnan(ma20[i - 5])) and (m20 > float(ma20[i - 5]))
    pct_i = float(pct[i])
    hl_rng = max(float(H[i] - L[i]), 1e-6)
    ch_i = float((C[i] - L[i]) / hl_rng)
    ma5_v = float(np.mean(V[i - 4:i + 1]))
    vr5_i = float(V[i] / max(ma5_v, 1e-6))

    # 近10日上涨日均量 ÷ 下跌日均量（免费类暗盘吸筹因子）
    sub_c = C[i - 9:i + 1]
    sub_pc = prev_C[i - 9:i + 1]
    sub_v = V[i - 9:i + 1]
    up_m = sub_c >= sub_pc
    dn_m = sub_c < sub_pc
    up_av = float(np.sum(sub_v[up_m])) / max(int(np.sum(up_m)), 1)
    dn_av = float(np.sum(sub_v[dn_m])) / max(int(np.sum(dn_m)), 1)
    udv_i = up_av / max(dn_av, 1e-6)

    # Kaufman 路径效率比 ER(20)
    diff_c = np.abs(np.diff(C[i - 20:i + 1]))
    er_i = abs(float(C[i] - C[i - 20])) / max(float(np.sum(diff_c)), 1e-6)

    # 20日振幅 & 120日位置
    amp_i = float((np.max(H[i - 19:i + 1]) - np.min(L[i - 19:i + 1])) / max(float(np.min(L[i - 19:i + 1])), 1e-6) * 100.0)
    prev_amp = float((np.max(H[i - 20:i]) - np.min(L[i - 20:i])) / max(float(np.min(L[i - 20:i])), 1e-6) * 100.0)
    hhv120 = float(np.max(H[i - 119:i + 1]))
    llv120 = float(np.min(L[i - 119:i + 1]))
    p120_i = (c_i - llv120) / max(hhv120 - llv120, 1e-6)

    # 精确换手率（流通市值 ÷ 现价 还原流通手数）
    float_mv = float(item.get("float_mv") or 0.0)
    capital = float(item.get("capital") or 0.0)
    if float_mv > 0.5:
        float_lots = (float_mv * 1e6) / c_i
        t_i = float(V[i] / max(float_lots, 1.0) * 100.0)
    elif capital > 0:
        t_i = float(V[i] / max(capital, 1.0) * 100.0)
    else:
        t_i = 5.0
    t_i = min(max(t_i, 0.0), 80.0)

    # 近60日筹码获利盘比例 + 上方2~12%重套牢压顶判定（OF3/OF6核心护城河）
    w_v = V[i - 59:i + 1]
    tot_v = float(np.sum(w_v))
    typ_p = (H[i - 59:i + 1] + L[i - 59:i + 1] + 2.0 * C[i - 59:i + 1]) / 4.0
    if tot_v > 0:
        win_chip = float(np.sum(w_v[typ_p <= c_i * 1.005])) / tot_v * 100.0
        ov_ratio = float(np.sum(w_v[(typ_p > c_i * 1.02) & (typ_p <= c_i * 1.12)])) / tot_v * 100.0
    else:
        win_chip, ov_ratio = 50.0, 0.0
    chip_vacuum_ok = (70.0 <= win_chip <= 96.5) and (ov_ratio < 35.0)

    hits = []

    # 1) 核心A：F01 底部蓄势 VCP 起爆 + 筹码真空无压顶
    ma_spread = (max(m5, m10, m20) - min(m5, m10, m20)) / max(m20, 1e-6)
    if (not bool(zt[i])) and chip_vacuum_ok and p120_i <= 0.40 and ret60_i <= 22.0 and amp_i <= 18.0 and ma_spread <= 0.045:
        if (3.0 <= pct_i <= 8.8) and (1.4 <= vr5_i <= 3.8) and ch_i >= 0.70 and c_i > m20:
            sc = round(85.0 - amp_i + udv_i * 5.0 + pct_i, 1)
            hits.append({
                "core": "F01_BOTTOM_VCP", "score": sc, "need_rps60": False,
                "buy_trigger_px": round(c_i * 1.015, 2),
                "open_range": f"{round(c_i * 0.985, 2)} ~ {round(c_i * 1.035, 2)}",
                "stop_px": round(c_i * 1.015 * 0.94, 2),
                "tp_hint": f"盈超+5%({round(c_i * 1.015 * 1.05, 2)})后收盘破MA10({round(m10, 2)})走",
            })

    # 2) 核心B：F12 中大盘机构稳健趋势 + 筹码真空无压顶（主进程再叠 RPS60 前30%）
    if (not bool(zt[i])) and chip_vacuum_ok and (float_mv >= 100.0) and (m10 > m20 > m60_v) and ma20_up and er_i >= 0.32 and udv_i >= 1.15:
        if (float(L[i]) <= m10 * 1.015) and (c_i >= m20 * 0.99) and (-2.5 <= pct_i <= 3.5) and (vr5_i <= 1.1):
            sc = round(84.0 + er_i * 25.0 + udv_i * 5.0, 1)
            hits.append({
                "core": "F12_BIG_INST", "score": sc, "need_rps60": True,
                "buy_trigger_px": round(c_i, 2),
                "open_range": f"{round(c_i * 0.97, 2)} ~ {round(c_i * 1.025, 2)} 开盘直买",
                "stop_px": round(c_i * 0.94, 2),
                "tp_hint": f"盈超+5%({round(c_i * 1.05, 2)})后收盘破MA10({round(m10, 2)})走",
            })

    # 3) 核心C：F05 低位锁筹换手首板 + 筹码真空无压顶（限独立1槽20%）
    if bool(zt[i]) and (not bool(zt[i - 1])) and (not bool(one_word_zt[i])) and chip_vacuum_ok and ret60_i <= 38.0 and (2.0 <= t_i <= 16.0):
        if prev_amp <= 24.0 and (not bool(touch_fail[i])) and c_i > m20:
            sc = round(88.0 - prev_amp * 0.4 + udv_i * 4.0, 1)
            dip_px = round(c_i * 0.985, 2)
            hits.append({
                "core": "F05_ZT1_LOCK", "score": sc, "need_rps60": False,
                "buy_trigger_px": dip_px,
                "open_range": f"{round(c_i * 0.965, 2)} ~ {round(c_i * 1.015, 2)} 踩 {dip_px}",
                "stop_px": round(dip_px * 0.955, 2),
                "tp_hint": f"+3%({round(dip_px * 1.03, 2)})卖半 · +7%({round(dip_px * 1.07, 2)})清或T+5",
            })

    out_hits = []
    for h in hits:
        h.update({
            "code": str(item["code"]),
            "name": str(item["name"]),
            "date": dates[i],
            "close": round(c_i, 2),
            "pct": round(pct_i, 2),
            "float_mv": round(float_mv, 1),
            "turn": round(t_i, 2),
            "vr5": round(vr5_i, 2),
            "er20": round(er_i, 2),
            "udv10": round(udv_i, 2),
            "amp20": round(amp_i, 1),
            "ret60": round(ret60_i, 1),
            "win_chip": round(win_chip, 1),
            "ov_ratio": round(ov_ratio, 1),
            "ma10": round(m10, 2),
            "est_amt_yi": round(float(est_amt_wan[i]) / 10000.0, 2),
            "is_loss": bool(item.get("is_loss", False)),
        })
        out_hits.append(h)

    return (dates[i], ret60_i, mkt_tail, out_hits)


def _send_push_notifications(title, md_text):
    """复刻现网双通道通知（钉钉 + 微信 PushPlus / 企业微信），未配置密钥则静默跳过"""
    if not ENABLE_PUSH:
        return
    if DINGTALK_WEBHOOK:
        try:
            url = DINGTALK_WEBHOOK
            if DINGTALK_SECRET:
                ts = str(round(time.time() * 1000))
                s2s = f"{ts}\n{DINGTALK_SECRET}"
                sign = urllib.parse.quote_plus(base64.b64encode(hmac.new(DINGTALK_SECRET.encode("utf-8"), s2s.encode("utf-8"), digestmod=hashlib.sha256).digest()))
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}timestamp={ts}&sign={sign}"
            requests.post(url, json={"msgtype": "markdown", "markdown": {"title": title, "text": md_text}}, timeout=8)
        except Exception as e:
            print(f"⚠️ 钉钉推送跳过：{e}", flush=True)
    if PUSHPLUS_TOKEN:
        try:
            requests.post("http://www.pushplus.plus/send", json={"token": PUSHPLUS_TOKEN, "title": title, "content": md_text, "template": "markdown"}, timeout=8)
        except Exception as e:
            print(f"⚠️ PushPlus 推送跳过：{e}", flush=True)
    if WECOM_WEBHOOK:
        try:
            requests.post(WECOM_WEBHOOK, json={"msgtype": "markdown", "markdown": {"content": md_text}}, timeout=8)
        except Exception as e:
            print(f"⚠️ 企微推送跳过：{e}", flush=True)


def build_v19_copy_text(rep):
    m = rep["market"]
    rs = rep["risk_state"]
    slot_cap = rs["effective_slot_pct"]
    lines = [
        f"【🚀 V19.0 三核分仓实盘战报 · {rep['trade_date']}】",
        f"生成时间：{rep['generated_at']} | 全主板扫描：{rep['stock_count']}只",
        f"大盘总闸：上证 {m['sh_close']} | MA20={m['sh_ma20']}({'站上' if m['sh_bull20'] else '跌破'}) | MA60={m['sh_ma60']}({'站上' if m['sh_bull60'] else '跌破'}) | MA20斜率={m['sh_slope20']:+.2f}%",
        f"市场水位：上涨广度 {m['up_ratio']}% (3日均 {m['ma3_up']}%) | 全主板量比 {m['vol_ratio']}x | 跌停 {m['dt_cnt']} 家 | {'周五(G1避险)' if m['is_friday'] else '交易日可买'}",
        f"各核绿灯状态：F01/F05={'🟢绿灯可开仓' if m['gate_g1_m60'] else '🔴红灯空仓'} | F12={'🟢绿灯可开仓' if m['gate_g3_m60'] else '🔴红灯空仓'}",
        f"账户风控护盾：当前连亏 {rs['consec_losses']} 笔 -> 单槽上限 {slot_cap}% ({'⚠️半仓护盾生效中' if rs['half_mode'] else '✅标准满槽20%'}) | 独立配额：F01(2槽) + F12(2槽) + F05(1槽)",
        "",
    ]
    for ck in ("F01_BOTTOM_VCP", "F12_BIG_INST", "F05_ZT1_LOCK"):
        meta = CORE_META[ck]
        c_gate = m["gate_g3_m60"] if ck == "F12_BIG_INST" else m["gate_g1_m60"]
        items = [x for x in rep["today_picks"] if x["core"] == ck]
        lines.append(f"=== {meta['title']} [{'🟢可执行' if c_gate else '🔴总闸拦截·仅观察'}] ({len(items)}只) ===")
        if not items:
            lines.append("  （今日无符合严选门槛标的，宁缺毋滥）")
        for it in items[:8]:
            loss_t = "[亏]" if it["is_loss"] else ""
            lines.append(
                f"  - {it['code']} {it['name']}{loss_t} | 现价{it['close']}({it['pct']:+.1f}%) | 市值{it['float_mv']}亿 | 获利盘{it['win_chip']}%/压顶{it['ov_ratio']}% | 评{it['score']}"
                f" | 买点:{it['open_range']} | 损:{it['stop_px']} | 卖:{it['tp_hint']}"
            )
    lines.append("")
    lines.append("请16人投研委员会复核今日 V19.0 三核信号与次日手机挂单计划（含老王资金/题材主线二次把关）！")
    return "\n".join(lines)


def render_v19_html(rep):
    esc = html.escape
    m = rep["market"]
    rs = rep["risk_state"]
    copy_txt = build_v19_copy_text(rep)

    def _lamp(ok, ok_t, no_t):
        return f'<span class="ok">{esc(ok_t)}</span>' if ok else f'<span class="bad">{esc(no_t)}</span>'

    sections_html = []
    for ck in ("F01_BOTTOM_VCP", "F12_BIG_INST", "F05_ZT1_LOCK"):
        meta = CORE_META[ck]
        c_gate = m["gate_g3_m60"] if ck == "F12_BIG_INST" else m["gate_g1_m60"]
        items = [x for x in rep["today_picks"] if x["core"] == ck]
        eff_pct = rs["effective_slot_pct"]
        rows = []
        for idx, it in enumerate(items[:12], 1):
            loss_b = '<span class="warn">亏</span>' if it["is_loss"] else ""
            rows.append(
                f"<tr>"
                f"<td>{idx}</td>"
                f"<td style='text-align:left;'><b>{esc(it['code'])} {esc(it['name'])}</b> {loss_b}<div class='sub'>{it['float_mv']}亿 · 额{it['est_amt_yi']}亿</div></td>"
                f"<td class='{'up' if it['pct'] >= 0 else 'dn'}'><b>{it['close']}</b><div class='sub'>{it['pct']:+.2f}%</div></td>"
                f"<td><b>{it['win_chip']}%</b><div class='sub'>压顶{it['ov_ratio']}%</div></td>"
                f"<td><b>{it['score']}</b><div class='sub'>换{it['turn']}%·量{it['vr5']}x</div></td>"
                f"<td style='text-align:left;color:#fde047;'><b>{esc(it['open_range'])}</b><div class='sub'>单槽上限 {eff_pct}%</div></td>"
                f"<td style='text-align:left;'><span class='dn'>损 {it['stop_px']}</span><div class='sub'>{esc(it['tp_hint'])}</div></td>"
                f"</tr>"
            )
        if not rows:
            rows.append("<tr><td colspan='7' style='color:#64748b;padding:14px;'>今日无同时满足「形态 + 筹码真空无压顶」的标的（宁缺毋滥，空仓也是纪律）</td></tr>")
        sections_html.append(
            f"<div class='card'>"
            f"<div class='card-hd'><div><b>{esc(meta['title'])}</b> <span class='sub'>（独立配额 {meta['slots']}槽 × 单槽{eff_pct}%）</span></div>"
            f"<div>{_lamp(c_gate, '🟢 总闸绿灯·明日可执行', '🔴 总闸红灯·仅观察不开仓')}</div></div>"
            f"<div class='rule-bar'>📌 买法：{esc(meta['buy_rule'])} ｜ 退出：{esc(meta['sell_rule'])}</div>"
            f"<div class='tbox'><table><thead><tr><th>#</th><th>股票 / 市值</th><th>收盘/涨幅</th><th>筹码真空</th><th>评分/量能</th><th>次日手机挂单区间</th><th>止损与卖出纪律</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
            f"</div>"
        )

    # 持久化追踪池（最近30条，严禁自动删票）
    pool_rows = []
    for p in rep["pool_history"][:30]:
        pool_rows.append(
            f"<tr><td>{esc(p['date'])}</td><td><b>{esc(p['core_short'])}</b></td>"
            f"<td><b>{esc(p['code'])} {esc(p['name'])}</b></td><td>{p['close']}</td>"
            f"<td>{esc(p['open_range'])}</td><td>{p['stop_px']}</td>"
            f"<td>{'🟢放行' if p.get('gate_open') else '🔴观察'}</td></tr>"
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🚀 V19.0 三核分仓实盘驾驶舱 · 4.8年验真版</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    body {{ margin: 0; background: #090d16; color: #e2e8f0; padding: 12px; }}
    .wrap {{ max-width: 1320px; margin: 0 auto; }}
    .top-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    h1 {{ font-size: 18px; color: #facc15; margin: 0; }}
    .action-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
    .btn-copy {{ border: none; border-radius: 10px; padding: 10px 15px; font-size: 13.5px; font-weight: 800; cursor: pointer; background: linear-gradient(135deg, #16a34a, #059669); color: #fff; }}
    .btn-sub {{ border: 1px solid #38bdf8; border-radius: 10px; padding: 9px 13px; font-size: 12.5px; font-weight: 700; cursor: pointer; background: #141d2e; color: #bae6fd; text-decoration: none; }}
    .copy-toast {{ display: none; margin-bottom: 10px; padding: 9px 12px; border-radius: 9px; background: rgba(22,163,74,0.22); border: 1.5px solid #22c55e; color: #86efac; font-size: 12.5px; font-weight: 800; }}
    .copy-toast.show {{ display: block; }}
    .raw-wrap {{ display: none; margin-bottom: 12px; background: #0f1624; border: 1.5px solid #38bdf8; border-radius: 10px; padding: 10px; }}
    .raw-wrap.show {{ display: block; }}
    .raw-wrap textarea {{ width: 100%; height: 220px; background: #090d16; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 8px; font-size: 11.5px; line-height: 1.5; }}
    .grid-top {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px; margin-bottom: 12px; }}
    .box {{ background: #0f1624; border: 1.5px solid #1e293b; border-radius: 12px; padding: 11px 13px; font-size: 12.5px; line-height: 1.65; }}
    .box.hl {{ border-color: #38bdf8; }}
    .card {{ background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 11px; margin-bottom: 12px; }}
    .card-hd {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 6px; font-size: 14px; color: #f8fafc; }}
    .rule-bar {{ font-size: 11.8px; color: #93c5fd; background: rgba(56,189,248,0.1); border-radius: 8px; padding: 6px 9px; margin-bottom: 8px; }}
    .tbox {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 780px; font-size: 12px; }}
    th, td {{ padding: 8px 6px; border-bottom: 1px solid #1e293b; text-align: center; white-space: nowrap; }}
    th {{ background: #141d2e; color: #94a3b8; }}
    .sub {{ font-size: 10.5px; color: #94a3b8; margin-top: 2px; }}
    .up {{ color: #f87171; }} .dn {{ color: #4ade80; }}
    .ok {{ background: #16a34a; color: #fff; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 800; }}
    .bad {{ background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid #ef4444; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; }}
    .warn {{ background: #b45309; color: #fef3c7; padding: 1px 5px; border-radius: 4px; font-size: 10px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-hd">
      <h1>🚀 V19.0 三核分仓实盘驾驶舱 · 4.8年Walk-Forward验真版</h1>
      <a class="btn-sub" href="./index.html">← 切换 V18.0 主驾驶舱</a>
    </div>
    <div class="action-bar">
      <button type="button" class="btn-copy" id="btnCopyAi" onclick="copyAiReport()">📋 一键复制今日 V19.0 战报发给委员会</button>
      <button type="button" class="btn-sub" onclick="toggleRawText()">👁️ 展开纯文本(备用手选)</button>
    </div>
    <div id="copyToast" class="copy-toast">✅ 已复制今日 V19.0 三核战报！直接粘贴发给委员会复核即可。</div>
    <div id="rawWrap" class="raw-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:#93c5fd;">
        <span>📋 如剪贴板被拦截，点全选手动复制：</span>
        <button type="button" class="btn-sub" style="padding:4px 9px;font-size:11.5px;" onclick="selectAllRaw()">全选文本</button>
      </div>
      <textarea id="aiCopyBox" readonly>{esc(copy_txt)}</textarea>
    </div>

    <div class="grid-top">
      <div class="box hl">
        <b>🚦 MA60 熊市季线总闸（{esc(rep['trade_date'])}）</b><br>
        上证：<b>{m['sh_close']}</b> ｜ MA20：<b>{m['sh_ma20']}</b>（{'✅站上' if m['sh_bull20'] else '❌跌破'}） ｜ MA60：<b>{m['sh_ma60']}</b>（{'✅站上' if m['sh_bull60'] else '❌跌破'}）<br>
        MA20斜率：<b>{m['sh_slope20']:+.2f}%</b> ｜ 季线安全：{_lamp(m['sh_ma60_safe'], '🟢 季线安全', '🔴 季线刹车触发')}
      </div>
      <div class="box">
        <b>📊 全主板真实情绪与水位（{rep['stock_count']}只）</b><br>
        上涨广度：<b>{m['up_ratio']}%</b>（3日均 <b>{m['ma3_up']}%</b>） ｜ 跌停家数：<b>{m['dt_cnt']}</b> 家<br>
        全主板量比(较20日)：<b>{m['vol_ratio']}x</b> ｜ 星期：<b>{'周五(G1避险)' if m['is_friday'] else '周一~周四'}</b>
      </div>
      <div class="box">
        <b>🛡️ 5槽物理分仓 & 连亏半仓护盾</b><br>
        独立配额：<b>F01(2槽) + F12(2槽) + F05(1槽)</b>（永不抢槽）<br>
        连亏记录：<b>{rs['consec_losses']}</b> 笔 ｜ 当前单槽上限：<b style="color:#facc15;">{rs['effective_slot_pct']}%</b>（{'⚠️半仓护盾中' if rs['half_mode'] else '✅标准满槽'}）
      </div>
    </div>

    {"".join(sections_html)}

    <div class="card">
      <div class="card-hd"><b>📚 V19.0 持久化历史选股池（严禁自动删除，由你手动清理）</b><span class="sub">共保留 {len(rep['pool_history'])} 条记录</span></div>
      <div class="tbox">
        <table>
          <thead><tr><th>选出日期</th><th>所属核心</th><th>股票</th><th>选出收盘</th><th>次日挂单区间</th><th>硬止损</th><th>当日总闸</th></tr></thead>
          <tbody>{"".join(pool_rows) if pool_rows else "<tr><td colspan='7' style='color:#64748b;'>尚无历史记录</td></tr>"}</tbody>
        </table>
      </div>
    </div>
  </div>
  <script>
    function showCopyToast(m) {{ var e = document.getElementById("copyToast"); if (!e) return; e.textContent = m; e.classList.add("show"); clearTimeout(window._t); window._t = setTimeout(function(){{ e.classList.remove("show"); }}, 6000); }}
    function fallbackCopy(t) {{ var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.top = "-9999px"; a.setAttribute("readonly", ""); document.body.appendChild(a); a.focus(); a.select(); try {{ a.setSelectionRange(0, a.value.length); }} catch(e){{}} var ok = false; try {{ ok = document.execCommand("copy"); }} catch(e){{}} document.body.removeChild(a); return ok; }}
    function copyAiReport() {{
      var box = document.getElementById("aiCopyBox"), btn = document.getElementById("btnCopyAi"), text = box ? box.value : "";
      if (!text) return;
      var okFn = function() {{ if (btn) {{ btn.textContent = "✅ 已复制！去聊天框粘贴"; setTimeout(function(){{ btn.textContent = "📋 一键复制今日 V19.0 战报发给委员会"; }}, 3500); }} showCopyToast("✅ 已复制今日 V19.0 三核战报！"); }};
      var failFn = function() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.add("show"); selectAllRaw(); showCopyToast("⚠️ 已展开下方纯文本框并全选，请手动点复制。"); }};
      if (navigator.clipboard && window.isSecureContext) {{ navigator.clipboard.writeText(text).then(okFn).catch(function(){{ if (fallbackCopy(text)) okFn(); else failFn(); }}); }}
      else {{ if (fallbackCopy(text)) okFn(); else failFn(); }}
    }}
    function toggleRawText() {{ var rw = document.getElementById("rawWrap"); if (rw) rw.classList.toggle("show"); }}
    function selectAllRaw() {{ var box = document.getElementById("aiCopyBox"); if (!box) return; box.focus(); box.select(); try {{ box.setSelectionRange(0, box.value.length); }} catch(e){{}} }}
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    t0 = time.time()
    print(f"🚀 启动 V19.0 三核分仓实盘引擎（全主板扫描，lookback={LOOKBACK_DAYS}日）...", flush=True)

    sh_rows = _fetch_qq_kline_fast("sh000001", count=100)
    if len(sh_rows) < 65:
        print("❌ 获取上证指数K线失败，退出。", flush=True)
        return
    sh_c = np.array([r[4] for r in sh_rows], dtype=np.float64)
    sh_m20 = _rolling_mean(sh_c, 20)
    sh_m60 = _rolling_mean(sh_c, 60)
    sh_close = float(sh_c[-1])
    sh_ma20_v = float(sh_m20[-1])
    sh_ma60_v = float(sh_m60[-1])
    sh_slope20 = (float(sh_m20[-1]) - float(sh_m20[-6])) / float(sh_m20[-6]) * 100.0 if sh_m20[-6] > 0 else 0.0
    sh_bull20 = sh_close >= sh_ma20_v
    sh_bull60 = sh_close >= sh_ma60_v
    sh_ma60_safe = bool(sh_bull60 and sh_slope20 >= -0.40)
    trade_date = sh_rows[-1][0]

    # 1) 全沪深主板快照
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    targets = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm or float(q.get("close") or 0) < 2.0:
            continue
        targets.append({
            "code": str(q["code"]), "symbol": str(q["symbol"]), "name": str(q.get("name", "")),
            "float_mv": float(q.get("float_mv") or 0.0), "capital": float(q.get("capital") or 0.0),
            "is_loss": bool(q.get("is_loss", False)),
        })
    targets.sort(key=lambda x: x["code"])
    targets = targets[:MAX_STOCKS]
    print(f"📊 扫描全沪深主板非ST股票 {len(targets)} 只，28线程拉取近 {LOOKBACK_DAYS} 日前复权K线...", flush=True)

    dl_tasks = []
    def _dl(it):
        rows = _fetch_qq_kline_fast(it["symbol"], count=LOOKBACK_DAYS)
        if len(rows) < 130:
            return None
        return (it, rows)

    with ThreadPoolExecutor(max_workers=28) as ex:
        for fut in as_completed([ex.submit(_dl, it) for it in targets]):
            r = fut.result()
            if r is not None:
                dl_tasks.append(r)

    # 2) 多核计算全市场广度、量能水位、RPS60前30%与三核候选
    day_mkt = {}   # d -> [tot, up, dt, amt_sum]
    latest_r60s = []
    raw_hits = []
    workers = min(4, max(1, os.cpu_count() or 2))
    with ProcessPoolExecutor(max_workers=workers) as pex:
        for res in pex.map(_worker_scan_latest, dl_tasks, chunksize=40):
            if res is None:
                continue
            d_last, r60_v, m_tail, hits = res
            if d_last == trade_date and (not np.isnan(r60_v)):
                latest_r60s.append(r60_v)
            for dk, is_u, is_d, am in m_tail:
                st = day_mkt.setdefault(dk, [0, 0, 0, 0.0])
                st[0] += 1; st[1] += is_u; st[2] += is_d; st[3] += am
            for h in hits:
                if h["date"] == trade_date:
                    raw_hits.append(h)

    rps60_q70 = float(np.percentile(np.array(latest_r60s, dtype=np.float64), 70)) if latest_r60s else 0.0

    # 精确聚合当日与近20日市场状态
    valid_days = sorted(d for d, st in day_mkt.items() if st[0] >= max(50, len(dl_tasks) * 0.4))
    up_series = [day_mkt[d][1] / max(day_mkt[d][0], 1) * 100.0 for d in valid_days]
    amt_series = [day_mkt[d][3] for d in valid_days]
    up_ratio = round(up_series[-1], 1) if up_series else 50.0
    ma3_up = round(sum(up_series[-3:]) / len(up_series[-3:]), 1) if up_series else 50.0
    ma20_amt = sum(amt_series[-20:]) / len(amt_series[-20:]) if amt_series else 1.0
    vol_ratio = round(amt_series[-1] / max(ma20_amt, 1.0), 2) if amt_series else 1.0
    dt_cnt = int(day_mkt[valid_days[-1]][2]) if valid_days else 0
    is_friday = (datetime.date.fromisoformat(trade_date).weekday() == 4)

    gate_g1_m60 = bool(sh_ma60_safe and sh_bull20 and up_ratio >= 45.0 and ma3_up >= 45.0 and (not is_friday))
    gate_g3_m60 = bool(sh_ma60_safe and sh_bull20 and vol_ratio >= 0.95 and dt_cnt < 30)

    # 过滤 F12 的 RPS60 前30%，并按核心内部评分降序排列
    today_picks = []
    for h in raw_hits:
        if h["need_rps60"] and h["ret60"] < rps60_q70:
            continue
        h["core_short"] = CORE_META[h["core"]]["short"]
        h["gate_open"] = gate_g3_m60 if h["core"] == "F12_BIG_INST" else gate_g1_m60
        today_picks.append(h)
    today_picks.sort(key=lambda x: (x["core"], -x["score"]))

    # 读取/初始化风控状态（连亏3笔自动半仓护盾，手动或由后续账本更新）
    risk_state = load_json(STATE_FILE, {"consec_losses": 0, "manual_note": "连亏>=3笔时自动切换半仓(单槽10%)，止盈1笔归零"})
    cl_n = int(risk_state.get("consec_losses", 0))
    half_mode = cl_n >= 3
    risk_state["half_mode"] = half_mode
    risk_state["effective_slot_pct"] = 10 if half_mode else 20
    save_json(STATE_FILE, risk_state)

    # 持久化选股池（铁律：严禁自动删除历史股票，去重增量写入，只由用户手动删！）
    pool_hist = load_json(POOL_FILE, [])
    existing_keys = {(p.get("date"), p.get("code"), p.get("core")) for p in pool_hist}
    new_added = 0
    for it in today_picks:
        k = (it["date"], it["code"], it["core"])
        if k not in existing_keys:
            pool_hist.insert(0, {
                "date": it["date"], "code": it["code"], "name": it["name"],
                "core": it["core"], "core_short": it["core_short"],
                "close": it["close"], "open_range": it["open_range"],
                "stop_px": it["stop_px"], "tp_hint": it["tp_hint"],
                "score": it["score"], "gate_open": it["gate_open"],
            })
            existing_keys.add(k)
            new_added += 1
    save_json(POOL_FILE, pool_hist)

    rep = {
        "generated_at": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": trade_date,
        "stock_count": len(dl_tasks),
        "rps60_q70": round(rps60_q70, 2),
        "market": {
            "sh_close": round(sh_close, 2), "sh_ma20": round(sh_ma20_v, 2), "sh_ma60": round(sh_ma60_v, 2),
            "sh_slope20": round(sh_slope20, 2), "sh_bull20": sh_bull20, "sh_bull60": sh_bull60,
            "sh_ma60_safe": sh_ma60_safe, "up_ratio": up_ratio, "ma3_up": ma3_up,
            "vol_ratio": vol_ratio, "dt_cnt": dt_cnt, "is_friday": is_friday,
            "gate_g1_m60": gate_g1_m60, "gate_g3_m60": gate_g3_m60,
        },
        "risk_state": risk_state,
        "today_picks": today_picks,
        "pool_history": pool_hist,
    }
    save_json(JSON_OUT, rep)
    render_v19_html(rep)

    # 如有绿灯放行标的，触发微信/钉钉双通道精简战报推送
    open_picks = [x for x in today_picks if x["gate_open"]]
    if open_picks:
        lines = [f"### 🚀 V19.0 三核实盘战报（{trade_date} · 单槽上限{risk_state['effective_slot_pct']}%）"]
        for it in open_picks[:8]:
            lines.append(f"- **{it['core_short']}** `{it['code']} {it['name']}` 现{it['close']} ｜ 买:`{it['open_range']}` ｜ 损:{it['stop_px']}")
        lines.append("\n👉 手机查看完整驾驶舱与一键复制：`https://zgdlg123-hub.github.io/D-WatchList/v19_alpha.html`")
        _send_push_notifications(f"V19.0 三核实盘信号({len(open_picks)}只)", "\n".join(lines))

    print(f"✅ V19.0 扫描完成（耗时 {time.time() - t0:.1f}s）：今日命中 {len(today_picks)} 只（其中总闸放行 {len(open_picks)} 只，新增入池 {new_added} 条）-> {HTML_OUT}", flush=True)


if __name__ == "__main__":
    main()