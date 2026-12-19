#!/usr/bin/env python3
"""
D-WatchList V4.5 交易日 09:26 竞价微信秒报 (纯09:25竞价主战 × E3情绪总闸 × 五档压单墙与量比体检)
- 纯 Python 标准库，0 外部依赖，~2 秒完成
- 1) 锁死纯 09:25 竞价直入带为唯一主战；盘中回踩降级为灰阶警示区（6年盲测含滑点纯竞价+192% vs 含回踩-33%）
- 2) 接入 E3 情绪总闸（连续高潮第3天 / 退潮防守期自动亮红闸停买；冰点次日破局亮金标重拳）
- 3) 解析腾讯实时五档买卖盘与竞价成交额，自动体检「竞价量比占比」与「卖一二压单巨墙」
- 4) 标明机械/电子器件弱势行业提醒、ov05<=15% 轻套优选标、2仓/3仓仓位与 09:26~09:29 限价单口诀
- 5) 内置 PushPlus 3 次自动退避重试（防频控漏发）
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

WEAK_IND_KEYWORDS = ("机械", "电子器件")


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def code_to_tx(code: str) -> str:
    c = str(code).strip()
    if c.startswith(("sh", "sz", "bj")):
        return c
    if c.startswith(("6", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def _sf(val, default: float = 0.0) -> float:
    try:
        if val in (None, "", "--"):
            return default
        return float(val)
    except Exception:
        return default


def parse_tx_quote_line(line: str) -> dict | None:
    if '="' not in line:
        return None
    lhs, rhs = line.split('="', 1)
    rhs = rhs.rstrip('"; \r\n')
    parts = rhs.split("~")
    if len(parts) < 38:
        return None
    sym = lhs.replace("v_", "").strip()
    code6 = parts[2].strip() or sym[2:]
    name = parts[1].strip()
    price = _sf(parts[3], 0.0)
    prev_close = _sf(parts[4], 0.0)
    open_px = _sf(parts[5], 0.0)
    vol_hands = _sf(parts[6], 0.0)
    outer_vol = _sf(parts[7], 0.0)
    inner_vol = _sf(parts[8], 0.0)
    # 腾讯五档：买1~买5 价/手 = parts[9..18]，卖1~卖5 价/手 = parts[19..28]
    bid_pxs = [_sf(parts[idx], 0.0) for idx in (9, 11, 13, 15, 17)]
    bid_vols = [_sf(parts[idx], 0.0) for idx in (10, 12, 14, 16, 18)]
    ask_pxs = [_sf(parts[idx], 0.0) for idx in (19, 21, 23, 25, 27)]
    ask_vols = [_sf(parts[idx], 0.0) for idx in (20, 22, 24, 26, 28)]
    ts_raw = parts[30].strip()
    pct = _sf(parts[32], 0.0)
    high_px = _sf(parts[33], 0.0)
    low_px = _sf(parts[34], 0.0)
    amt_wan = _sf(parts[37], 0.0)
    vol_ratio = _sf(parts[49], 0.0) if len(parts) > 49 else 0.0
    tot_oi = outer_vol + inner_vol
    outer_ratio = round(outer_vol / tot_oi * 100.0, 1) if tot_oi > 0 else 50.0
    eff_open = open_px if open_px > 0 else price
    eff_high = high_px if high_px > 0 else price
    eff_low = low_px if low_px > 0 else price
    if vol_hands > 0 and amt_wan > 0:
        vwap = (amt_wan * 10000.0) / (vol_hands * 100.0)
        if vwap < eff_low * 0.985 or vwap > eff_high * 1.015:
            vwap = (eff_open + eff_high + eff_low + price) / 4.0
    else:
        vwap = (eff_open + eff_high + eff_low + price) / 4.0
    qdate = f"{ts_raw[0:4]}-{ts_raw[4:6]}-{ts_raw[6:8]}" if len(ts_raw) >= 8 else ""
    return {
        "sym": sym,
        "code": code6,
        "name": name,
        "price": price,
        "prev_close": prev_close,
        "open": eff_open,
        "high": eff_high,
        "low": eff_low,
        "pct": pct,
        "vol_hands": vol_hands,
        "amt_wan": amt_wan,
        "outer_vol": outer_vol,
        "inner_vol": inner_vol,
        "outer_ratio": outer_ratio,
        "vol_ratio": vol_ratio,
        "vwap": round(vwap, 4),
        "bid1_px": bid_pxs[0],
        "bid2_px": bid_pxs[1],
        "bid3_px": bid_pxs[2],
        "ask1_px": ask_pxs[0],
        "ask2_px": ask_pxs[1],
        "bid1_vol": bid_vols[0],
        "bid2_vol": bid_vols[1],
        "bid3_vol": bid_vols[2],
        "bid5_vol": sum(bid_vols),
        "ask1_vol": ask_vols[0],
        "ask2_vol": ask_vols[1],
        "ask5_vol": sum(ask_vols),
        "bids": list(zip(bid_pxs, bid_vols)),
        "asks": list(zip(ask_pxs, ask_vols)),
        "date": qdate,
        "ts": ts_raw,
    }


def _http_get_json_stdlib(url: str, headers: dict | None = None, timeout: float = 4.0) -> dict:
    """V49.7: 100%纯标准库 urllib.request JSON 拉取，彻底零外部依赖零崩溃"""
    hdrs = {"User-Agent": "Mozilla/5.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def format_ob5_buy_ladder_0926(q: dict | None, target_px: float = 0.0) -> str:
    """V49.7: 五档买单阶梯价 + 防误成交护栏"""
    if not q:
        return "五档读取中"
    b1 = _sf(q.get("bid1_px"), 0.0)
    a1 = _sf(q.get("ask1_px"), 0.0)
    a2 = _sf(q.get("ask2_px"), 0.0)
    a1v = int(_sf(q.get("ask1_vol"), 0.0))
    a2v = int(_sf(q.get("ask2_vol"), 0.0))
    px = _sf(q.get("open") or q.get("price"), 0.0)
    q_px = b1 if b1 > 0 else px
    if a1 > 0:
        # 优先卖二若滑点<=0.3%，否则卖一
        fast_px = a2 if (a2 > 0 and ((a2 - a1) / a1 * 100.0) <= 0.30) else a1
    else:
        fast_px = round(px * 1.002, 2) if px > 0 else 0.0
    ask12_vol = a1v + a2v
    base = f"买一排队价(零滑) **{q_px:.2f}** ｜ 卖一/二极速成交价 **{fast_px:.2f}** (卖1~2共{ask12_vol}手·滑≤0.3%)"
    if target_px > 0 and a1 > 0 and target_px > a1 + 0.005:
        base += f" ｜ ⚠️目标价{target_px:.2f}>现卖一{a1:.2f}，**勿挂普通限价单，请用条件单或等触价**"
    return base


def fetch_tx_quotes(codes: list[str]) -> dict[str, dict]:
    if not codes:
        return {}
    tx_syms = list(dict.fromkeys(code_to_tx(c) for c in codes if str(c).strip()))
    out: dict[str, dict] = {}
    for i in range(0, len(tx_syms), 40):
        batch = tx_syms[i : i + 40]
        url = "http://qt.gtimg.cn/q=" + ",".join(batch)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("gbk", errors="replace")
            for line in raw.splitlines():
                rec = parse_tx_quote_line(line)
                if rec:
                    out[rec["code"]] = rec
                    out[rec["sym"]] = rec
        except Exception as exc:
            print(f"[warn] 腾讯行情拉取异常: {exc}")
    return out


def send_pushplus(token: str, title: str, content: str, topic: str = "001") -> bool:
    url = "https://www.pushplus.plus/send"
    body_obj = {"token": token.strip(), "title": title[:95], "content": content, "template": "markdown"}
    if topic:
        body_obj["topic"] = str(topic).strip()
    payload = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json; charset=utf-8"}, method="POST"
    )
    for att in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                res = json.loads(resp.read().decode("utf-8", errors="replace"))
            code = res.get("code")
            print(f"[PushPlus] att={att + 1}/3 code={code} msg={res.get('msg', '')}")
            if code == 200:
                return True
            if att < 2:
                time.sleep(38)
        except Exception as exc:
            print(f"[PushPlus] att={att + 1}/3 发送异常: {exc}")
            if att < 2:
                time.sleep(20)
    return False


def load_json_safe(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def get_line_band_pct(line_key: str, overrides: dict) -> tuple[float, float, str]:
    if line_key == "P1_ZT_LOW":
        lo = float(overrides.get("p1_buy_low_pct", -2.5))
        hi = float(overrides.get("p1_buy_high_pct", -1.0))
        lock_hm = str(overrides.get("p1_clock_lock_time", "10:15"))
        return lo, hi, lock_hm
    if line_key == "P2_GAP_K3":
        lock_hm = str(overrides.get("p2_p4_clock_lock_time", "10:30"))
        return -3.5, 0.0, lock_hm
    lock_hm = str(overrides.get("p2_p4_clock_lock_time", "10:30"))
    return -3.5, -1.0, lock_hm


def line_display_name(line_key: str) -> str:
    return {
        "P1_ZT_LOW": "P1首板(高开接力/水下试错)",
        "P2_GAP_K3": "P2跳空·黄金主战",
        "P4_QUAD_K3": "P3起势(3~4灯轻套)",
    }.get(line_key, "自选观察")


def is_weak_industry(ind: str) -> bool:
    s = str(ind or "").strip()
    return any(k in s for k in WEAK_IND_KEYWORDS)


def norm_industry_key_0926(ind: str) -> str:
    """归一化细分行业名称，用于同板块最多占 1 仓防撞去重"""
    s = re.sub(r"\(精准\)|（精准）|\s+", "", str(ind or "")).strip()
    if s.endswith("行业") and len(s) > 2:
        s = s[:-2].strip()
    if s in {"", "主板", "沪深主板", "深市主板", "沪市主板", "未知", "待识别", "精准宽基", "其他", "-", "--"}:
        return ""
    return s


def check_v50_vol_break_vwap_lock(
    q: dict | None,
    now_dt: datetime,
    lock_cfg: dict | None = None,
) -> tuple[bool, str]:
    """
    V50.0 09:32 放量破均出货锁：
    量比 >= 1.8 且 现价 < 分时均价 * 0.996 且 主动外盘 < 50%，直接锁死禁接（6年被拦样本大面25.8%/PF0.33）
    """
    if not q:
        return False, ""
    cfg = lock_cfg or {}
    eff_hm = str(cfg.get("effective_from", "09:32"))
    now_hm = now_dt.strftime("%H:%M")
    force_chk = os.environ.get("FORCE_V50_LOCK_CHECK", "").strip() == "1"
    if not force_chk and not (eff_hm <= now_hm < "15:00"):
        return False, ""
    vr_min = _sf(cfg.get("vol_ratio_min"), 1.8)
    vwap_mult = _sf(cfg.get("vwap_break_mult"), 0.996)
    outer_max = _sf(cfg.get("outer_ratio_max_exclusive"), 50.0)
    vr = _sf(q.get("vol_ratio"), 0.0)
    px = _sf(q.get("price"), 0.0)
    vwap = _sf(q.get("vwap"), 0.0)
    outer = _sf(q.get("outer_ratio"), 50.0)
    if vr >= vr_min and vwap > 0 and px > 0 and px < vwap * vwap_mult and outer < outer_max:
        return True, (
            f"🔴触发V50放量破均出货锁(量比{vr:.2f}>={vr_min:.1f}/现价{px:.2f}<均价{vwap:.2f}×{vwap_mult:.3f}/"
            f"外盘{outer:.0f}%<{outer_max:.0f}%·6年大面25.8%/PF0.33禁接)"
        )
    return False, ""


def fetch_auction_hot_sectors(top_n: int = 5) -> str:
    """拉取 09:25 东财行业板块涨幅前排（看盘核心②：锁定当日主线方向，超时4秒优雅降级）"""
    url = (
        "https://push2.eastmoney.com/api/qt/clist/get"
        "?pn=1&pz=12&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2+f:!50&fields=f14,f3,f104,f105"
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            obj = json.loads(resp.read().decode("utf-8", errors="replace"))
        diff = ((obj.get("data") or {}).get("diff")) or []
        parts = []
        for it in diff[:top_n]:
            nm = str(it.get("f14") or "").strip()
            pct = _sf(it.get("f3"), 0.0)
            up_n = int(_sf(it.get("f104"), 0))
            if nm:
                parts.append(f"{nm}({pct:+.2f}%·涨{up_n}家)" if up_n > 0 else f"{nm}({pct:+.2f}%)")
        return " ｜ ".join(parts)
    except Exception:
        return ""


def resolve_e3_emotion_gate(data: dict) -> dict:
    """读取 docs/data.json 的 E3 情绪总闸；若尚未生成则从 breadth_history + market_breadth + g3_gate 实时推算"""
    saved = data.get("e3_emotion_gate")
    if isinstance(saved, dict) and saved.get("regime"):
        return saved

    mb = data.get("market_breadth") or {}
    g3 = data.get("g3_gate") or {}
    bh = [x for x in (data.get("breadth_history") or []) if isinstance(x, dict) and x.get("date")]
    bh.sort(key=lambda x: str(x.get("date")))

    dt_cnt = int(_sf(g3.get("dt_cnt", mb.get("dt_cnt", 0)), 0))
    up_ratio = _sf(g3.get("up_ratio", mb.get("up_ratio", 50.0)), 50.0)
    zt_cnt = int(_sf(mb.get("zt_cnt"), len(mb.get("zt_codes") or [])))

    def _is_hot_day(rec: dict) -> bool:
        ur = _sf(rec.get("up_ratio"), 50.0)
        zn = int(_sf(rec.get("zt_cnt"), len(rec.get("zt_codes") or [])))
        return ur >= 58.0 or zn >= 60

    is_climax3 = bool(len(bh) >= 3 and _is_hot_day(bh[-1]) and _is_hot_day(bh[-2]) and _is_hot_day(bh[-3]))
    had_recent_ice = False
    for prev in bh[:-1][-3:]:
        p_ur = _sf(prev.get("up_ratio"), 50.0)
        p_dt = int(_sf(prev.get("dt_cnt"), 0))
        if p_ur <= 32.0 or p_dt >= 20 or bool(prev.get("is_ice_point", False)):
            had_recent_ice = True
            break
    is_ice_break = bool(had_recent_ice and up_ratio >= 45.0 and dt_cnt < 15)
    is_retreat = bool(dt_cnt >= 15 or up_ratio < 35.0)

    if is_climax3:
        regime, allow_buy = "CLIMAX3", False
        banner = f"🔴 **E3情绪总闸拦截【高潮第3天】**（连续3日普涨/涨停潮 · 6年盲测PF仅0.42）：**今日全线停买防接最后一棒！**"
    elif is_ice_break:
        regime, allow_buy = "ICE_BREAK", True
        banner = f"🔥 **E3黄金窗口【冰点次日破局】**（昨涨{up_ratio:.1f}% / 跌停{dt_cnt}家 · 6年严苛滑点6/6全红）：**优先主战出击！**"
    elif is_retreat:
        _mg48_a = ((data.get("strategy_rules") or {}).get("macro_gate_v48") or {}); _dt_hs_a = bool(_mg48_a.get("crash_dt_hard_stop", False)); _dt_wm_a = int(_mg48_a.get("crash_dt_warn_min", 30)); _dt_rm_a = int(_mg48_a.get("crash_dt_red_min", 999)); regime, allow_buy = (("CRASH_DT30", False) if (_dt_hs_a and dt_cnt >= _dt_rm_a) else (("ICE_WARN30", True) if dt_cnt >= _dt_wm_a else ("RETREAT", not bool(_mg48_a.get("retreat_hard_stop", False)))))
        banner = (f"🔴 **M1+情绪总闸拦截【极端股灾】**（跌停{dt_cnt}家）：**今日全线停买避险！**" if not allow_buy else f"🟡 **M1+弱市分歧低吸窗**（昨涨{up_ratio:.1f}% / 跌停{dt_cnt}家）：**废除冰点一刀切停手，严选前排09:25水下低吸照常执行！**")
    else:
        regime, allow_buy = "NORMAL", True
        banner = f"🟢 **M1+情绪正常暖盘**（昨涨{up_ratio:.1f}% / 跌停{dt_cnt}家 / 涨停{zt_cnt}家）：按V48.0纯09:25竞价纪律执行。"

    return {
        "regime": regime,
        "allow_buy": allow_buy,
        "dt_cnt": dt_cnt,
        "up_ratio": round(up_ratio, 1),
        "zt_cnt": zt_cnt,
        "banner": banner,
    }


def diagnose_auction_orderbook(q: dict | None, prev_amt_wan: float) -> tuple[str, bool]:
    """
    体检 09:25 竞价盘口：
    1) 竞价成交额占比（对比昨日全天成交额）：3%~10% 温和 / >15% 绿开爆量踩踏 / <1% 无量死水
    2) 五档委比与卖一二巨墙：卖一二压单 >= 2000手且 >= 买一二 3 倍 -> 亮红警
    返回: (体检摘要文案, 是否触盘口红警)
    """
    if not q:
        return "盘口待刷新", False

    tags = []
    red_flag = False

    auc_amt = _sf(q.get("amt_wan"), 0.0)
    if prev_amt_wan > 100.0 and auc_amt > 0.0:
        ratio_pct = auc_amt / prev_amt_wan * 100.0
        if ratio_pct > 15.0:
            tags.append(f"🔴爆量砸盘({ratio_pct:.1f}%·慎接)")
            red_flag = True
        elif ratio_pct >= 10.0:
            tags.append(f"🟡量比偏大({ratio_pct:.1f}%)")
        elif ratio_pct >= 3.0:
            tags.append(f"🟢温和换手({ratio_pct:.1f}%)")
        elif ratio_pct >= 1.0:
            tags.append(f"🟡量能偏轻({ratio_pct:.1f}%)")
        else:
            tags.append(f"⚪无量死水({ratio_pct:.1f}%)")
    elif auc_amt > 0.0:
        tags.append(f"竞价额{auc_amt:.0f}万")

    b12 = _sf(q.get("bid1_vol"), 0.0) + _sf(q.get("bid2_vol"), 0.0)
    a12 = _sf(q.get("ask1_vol"), 0.0) + _sf(q.get("ask2_vol"), 0.0)
    b5 = _sf(q.get("bid5_vol"), 0.0)
    a5 = _sf(q.get("ask5_vol"), 0.0)
    tot5 = b5 + a5
    if tot5 > 0:
        weibi = (b5 - a5) / tot5 * 100.0
        wall_ratio = a12 / max(b12, 1.0)
        if a12 >= 2000.0 and wall_ratio >= 3.0:
            tags.append(f"🔴卖一二巨墙({wall_ratio:.1f}倍压单·防秒砸)")
            red_flag = True
        elif weibi <= -40.0:
            tags.append(f"🟠卖盘偏重(委比{weibi:+.0f}%)")
        elif weibi >= 20.0:
            tags.append(f"🟢买盘扎实(委比{weibi:+.0f}%)")
        else:
            tags.append(f"🟡五档均衡(委比{weibi:+.0f}%)")

    return (" ｜ ".join(tags) if tags else "五档待撮合"), red_flag



def fetch_em_auction_candidates_0925(max_n: int = 80) -> list[dict]:
    """拉取 09:25 沪深主板非ST竞价活跃前排（东财，带超时降级）"""
    url = (
        "https://push2.eastmoney.com/api/qt/clist/get?"
        "pn=1&pz=120&po=1&np=1&fltt=2&invt=2&fid=f3"
        "&fs=m:0+t:6,m:0+t:13,m:1+t:2"
        "&fields=f12,f14,f2,f3,f5,f6,f8,f10,f15,f16,f17,f18,f100"
    )
    out: list[dict] = []
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
        )
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            js = json.loads(resp.read().decode("utf-8", errors="ignore"))
        diffs = (js.get("data") or {}).get("diff") or []
        for d in diffs:
            code = str(d.get("f12", "")).zfill(6)
            name = str(d.get("f14", "")).strip()
            if not (code.startswith(("000", "001", "002", "003", "600", "601", "603", "605"))):
                continue
            if "ST" in name.upper() or "退" in name:
                continue
            open_px = _sf(d.get("f17"), _sf(d.get("f2"), 0.0))
            prev_c = _sf(d.get("f18"), 0.0)
            if open_px <= 1.5 or prev_c <= 0:
                continue
            open_pct = (open_px / prev_c - 1.0) * 100.0
            if open_pct < 0.8 or open_pct > 8.6:
                continue
            out.append({
                "code": code,
                "name": name,
                "open_px": open_px,
                "prev_c": prev_c,
                "open_pct": open_pct,
                "amt_wan": _sf(d.get("f6"), 0.0) / 10000.0,
                "vr": _sf(d.get("f10"), 1.0),
                "ind": str(d.get("f100", "")).strip(),
            })
            if len(out) >= max_n:
                break
    except Exception:
        pass
    return out



_V496_STOCK_HARD_NEG_RE = re.compile(
    r"立案|调查|退市|风险警示|\*ST|财务造假|实控人被留置|实控人被采取强制措施|"
    r"清仓减持|大额减持|业绩暴雷|巨亏|预亏|涉嫌违法违规|被证监会|停产|违约|被列为失信"
)
_V496_IND_HARD_NEG_RE = re.compile(
    r"集采大幅降价|出口管制|加征关税|全面整顿|监管叫停|限产停工|反倾销裁定|行业严监管|暂停审批"
)
_V496_POS_CATALYST_RE = re.compile(
    r"业绩预增|净利润同比增长|大额回购|回购股份|增持计划|中标|重大合同|政策利好|"
    r"产品涨价|提价|获批上市|订单饱满|景气度回升|扭亏为盈"
)


def fetch_realtime_telegraph_0926(max_items: int = 80) -> list[dict]:
    """V49.7: 纯标准库抓取财联社 7x24 + 东财 7x24 实时电报（运行前必扫）"""
    items: list[dict] = []
    try:
        js = _http_get_json_stdlib(
            "https://www.cls.cn/nodeapi/updateTelegraphList?app=CailianpressWeb&os=web&rn=45",
            headers={"Referer": "https://www.cls.cn/"},
            timeout=3.5,
        )
        for x in (((js or {}).get("data") or {}).get("roll_data") or []):
            title = str(x.get("title") or "").strip()
            content = str(x.get("content") or x.get("brief") or "").strip()
            txt = (title + " " + content).strip()
            if txt:
                items.append({"src": "财联社", "title": title or content[:42], "text": txt[:320], "ctime": x.get("ctime", 0)})
    except Exception:
        pass
    try:
        js2 = _http_get_json_stdlib(
            "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns"
            "?client=web&biz=web_news_col&column=350&order=1&needInteractData=0&page_index=1&page_size=45",
            headers={"Referer": "https://kuaixun.eastmoney.com/"},
            timeout=3.5,
        )
        for x in (((js2 or {}).get("data") or {}).get("list") or []):
            title = str(x.get("title") or "").strip()
            summary = str(x.get("summary") or "").strip()
            txt = (title + " " + summary).strip()
            if txt:
                items.append({"src": "东财7x24", "title": title or summary[:42], "text": txt[:320], "ctime": x.get("showTime", "")})
    except Exception:
        pass
    return items[:max_items]


def eval_news_for_stock_0926(code: str, name: str, ind: str, telegraphs: list[dict]) -> dict:
    """判定个股黑天鹅 / 行业一级重磅利空 / 利好催化"""
    res = {"hard_neg": False, "neg_badge": "", "neg_title": "", "pos_hit": False, "pos_badge": "", "pos_title": ""}
    if not telegraphs:
        return res
    nm = str(name or "").replace("*", "").replace("ST", "").strip()
    ind_clean = re.sub(r"\(.*?\)|（.*?）", "", str(ind or "")).strip()
    for it in telegraphs:
        txt = it.get("text", "")
        hit_stock = (code and code in txt) or (len(nm) >= 2 and nm in txt)
        hit_ind = (len(ind_clean) >= 2 and ind_clean in txt)
        if not (hit_stock or hit_ind):
            continue
        if hit_stock and _V496_STOCK_HARD_NEG_RE.search(txt):
            res["hard_neg"] = True
            res["neg_badge"] = "🚨个股黑天鹅"
            res["neg_title"] = it.get("title", "")[:46]
            return res
        if hit_ind and _V496_IND_HARD_NEG_RE.search(txt):
            res["hard_neg"] = True
            res["neg_badge"] = f"🚨行业利空({ind_clean})"
            res["neg_title"] = it.get("title", "")[:46]
            return res
        if (not res["pos_hit"]) and _V496_POS_CATALYST_RE.search(txt):
            res["pos_hit"] = True
            res["pos_badge"] = "🔥利好催化"
            res["pos_title"] = it.get("title", "")[:42]
    return res


def fetch_eastmoney_lhb_mines_0926() -> dict[str, dict]:
    """V49.7: 纯标准库拉取东财龙虎榜主榜 + 机构席位，识别净卖<0 或 机构净卖<-2000万排雷红标"""
    mines: dict[str, dict] = {}
    headers = {"Referer": "https://data.eastmoney.com/"}
    try:
        url = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?sortColumns=TRADE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=120&pageNumber=1"
            "&reportName=RPT_DAILYBILLBOARD_DETAILSNEW"
            "&columns=SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,BILLBOARD_NET_AMT"
        )
        js = _http_get_json_stdlib(url, headers=headers, timeout=4.0)
        rows = (((js or {}).get("result") or {}).get("data") or [])
        latest_dt = str(rows[0].get("TRADE_DATE", ""))[:10] if rows else ""
        for x in rows:
            dt = str(x.get("TRADE_DATE", ""))[:10]
            if latest_dt and dt != latest_dt:
                continue
            c = str(x.get("SECURITY_CODE") or "").strip()[:6]
            net_wan = _sf(x.get("BILLBOARD_NET_AMT"), 0.0) / 10000.0
            if c and net_wan < 0:
                mines[c] = {
                    "date": dt, "net_wan": round(net_wan, 1), "org_net_wan": 0.0,
                    "badge": f"⚠️龙虎榜净卖排雷({net_wan:+.0f}万)",
                }
    except Exception:
        pass
    try:
        url2 = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            "?sortColumns=TRADE_DATE,SECURITY_CODE&sortTypes=-1,1&pageSize=120&pageNumber=1"
            "&reportName=RPT_ORGANIZATION_TRADE_DETAILS"
            "&columns=SECURITY_CODE,TRADE_DATE,NET_BUY_AMT"
        )
        js2 = _http_get_json_stdlib(url2, headers=headers, timeout=4.0)
        rows2 = (((js2 or {}).get("result") or {}).get("data") or [])
        latest_dt2 = str(rows2[0].get("TRADE_DATE", ""))[:10] if rows2 else ""
        org_sum: dict[str, float] = {}
        for x in rows2:
            dt = str(x.get("TRADE_DATE", ""))[:10]
            if latest_dt2 and dt != latest_dt2:
                continue
            c = str(x.get("SECURITY_CODE") or "").strip()[:6]
            if c:
                org_sum[c] = org_sum.get(c, 0.0) + _sf(x.get("NET_BUY_AMT"), 0.0) / 10000.0
        for c, onet in org_sum.items():
            if onet < -2000.0:
                cur = mines.get(c) or {"date": latest_dt2, "net_wan": 0.0, "org_net_wan": 0.0, "badge": ""}
                cur["org_net_wan"] = round(onet, 1)
                cur["badge"] = f"⚠️龙虎榜净卖排雷(机构{onet:+.0f}万)"
                mines[c] = cur
    except Exception:
        pass
    return mines


def fetch_industry_rank_top50_0926() -> set[str]:
    """纯标准库拉取东财行业涨幅榜前50%行业集合（供低位大阴反包 S 级配方过滤）"""
    top50: set[str] = set()
    try:
        url = (
            "https://push2.eastmoney.com/api/qt/clist/get"
            "?pn=1&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2+f:!50&fields=f14,f3"
        )
        js = _http_get_json_stdlib(url, timeout=3.5)
        diff = (((js or {}).get("data") or {}).get("diff") or [])
        half = max(1, len(diff) // 2)
        for d in diff[:half]:
            nm = str(d.get("f14") or "").strip()
            if nm:
                top50.add(nm)
    except Exception:
        pass
    return top50


def fetch_em_deep_water_candidates_0925(max_n: int = 80) -> list[dict]:
    """V49.7: 抓取 09:25 深水错杀 [-5.5%, -1.8%] 主板非ST候选池（供温热/强市低位深水错杀支撑直吸）"""
    out: list[dict] = []
    try:
        url = (
            "https://push2.eastmoney.com/api/qt/clist/get"
            "?pn=1&pz=200&po=0&np=1&fltt=2&invt=2&fid=f3"
            "&fs=m:0+t:6,m:1+t:2&fields=f12,f14,f2,f3,f17,f18,f10,f100"
        )
        js = _http_get_json_stdlib(url, timeout=4.5)
        diff = (((js or {}).get("data") or {}).get("diff") or [])
        for d in diff:
            c = str(d.get("f12") or "").strip()
            nm = str(d.get("f14") or "").strip()
            if not c or len(c) != 6 or not (c.startswith("60") or c.startswith("00")):
                continue
            if "ST" in nm.upper() or "退" in nm:
                continue
            prev_c = _sf(d.get("f18"), 0.0)
            op = _sf(d.get("f17"), _sf(d.get("f2"), 0.0))
            if prev_c <= 0 or op <= 0:
                continue
            op_pct = (op - prev_c) / prev_c * 100.0
            if -5.5 <= op_pct <= -1.8:
                out.append({
                    "code": c, "name": nm, "prev_c": prev_c, "open_px": op,
                    "open_pct": round(op_pct, 2), "vr": _sf(d.get("f10"), 0.0),
                    "ind": str(d.get("f100") or "").strip(),
                })
                if len(out) >= max_n:
                    break
    except Exception:
        pass
    return out


def scan_independent_hunters_0925(
    sh_open_pct: float,
    e3_gate: dict,
    data_obj: dict | None = None,
    telegraphs: list[dict] | None = None,
    lhb_mines: dict[str, dict] | None = None,
) -> list[str]:
    """
    V49.7 下半栏：独立猎手 09:25 竞价秒单（仅推 6年 IS+OOS 双段 S/A 级真买点 + 龙虎榜与新闻排雷 + 五档阶梯价）
      1) 👑温热/强市·低位深水错杀支撑直吸 (V49.7 新S级 · SW3 · 冰点自动关闸)
      2) 👑低位大阴反包 (S级 · FAST_T1)
      3) 🔥强市首板抢筹 / ⚡强市炸板反核 (仅昨涨停>=60&涨家>=50%开启 · SW2)
      4) ✅首板回踩5日线 (A级盘中盯MA5承接 · SW3)
    """
    if not e3_gate.get("allow_buy", True):
        return []
    anchor_obj = load_json_safe(Path("docs/daily_anchor_lite.json"), {})
    anc_map = anchor_obj.get("map") if isinstance(anchor_obj, dict) else {}
    fields = anchor_obj.get("fields") if isinstance(anchor_obj, dict) else []
    if not isinstance(anc_map, dict) or not anc_map or not isinstance(fields, list):
        return []
    fidx = {k: i for i, k in enumerate(fields)}

    def _af(arr, key, default=0.0):
        idx = fidx.get(key)
        if idx is None or idx >= len(arr):
            return default
        return _sf(arr[idx], default)

    mb = (data_obj or {}).get("market_breadth") or {}
    prev_zt = int(_sf(mb.get("zt_cnt", mb.get("limit_up_cnt", mb.get("zt", 0))), 0))
    prev_dt = int(_sf(mb.get("dt_cnt", mb.get("limit_down_cnt", mb.get("dt", 0))), 0))
    prev_up = _sf(mb.get("up_cnt", mb.get("up", 0)), 0.0)
    prev_dn = _sf(mb.get("down_cnt", mb.get("down", 0)), 0.0)
    up_ratio = (prev_up / (prev_up + prev_dn) * 100.0) if (prev_up + prev_dn) > 0 else _sf(mb.get("up_ratio", 0.0), 0.0)

    is_ice_mkt = (0 < up_ratio < 35.0) or (prev_dt >= 15)
    is_warm_mkt = (not is_ice_mkt) and (prev_zt >= 45) and (prev_dt < 15)
    is_strong_emotion = (prev_zt >= 60) and (up_ratio >= 50.0)

    telegraphs = telegraphs if telegraphs is not None else []
    lhb_mines = lhb_mines if lhb_mines is not None else {}
    top50_inds = fetch_industry_rank_top50_0926()

    # V49.8: 彻底摆脱东财 push2 熔断依赖！优先直读 docs/daily_anchor_lite.json 0ms 筛低位轻套活跃主板种子，
    # 分批并发走 100% 畅通的腾讯 qt（纯标准库 urllib.request）拿全量真实竞价与五档盘口！
    cands_map: dict[str, dict] = {}
    seed_codes = []
    for ac, arr in anc_map.items():
        if not isinstance(arr, list) or len(ac) != 6 or not (ac.startswith("60") or ac.startswith("00")):
            continue
        if _af(arr, "g60", 99.0) < 45.0 and _af(arr, "ov05", 99.0) <= 20.0 and _af(arr, "amt20", 0.0) >= 6000.0:
            seed_codes.append((_af(arr, "amt20", 0.0), ac))
    seed_codes.sort(reverse=True)
    qmap = fetch_tx_quotes([x[1] for x in seed_codes[:300]])
    cands = []
    for _, ac in seed_codes[:300]:
        q = qmap.get(ac)
        if not q or q["prev_close"] <= 0 or q["open"] <= 0:
            continue
        nm_q = str(q.get("name") or "")
        if "ST" in nm_q.upper() or "退" in nm_q:
            continue
        op_pct = (q["open"] - q["prev_close"]) / q["prev_close"] * 100.0
        if (-5.2 <= op_pct <= -2.0 and is_warm_mkt) or (-2.0 <= op_pct <= 3.2):
            arr = anc_map.get(ac) or []
            ind_s = str(arr[fidx["ind"]]) if "ind" in fidx and len(arr) > fidx["ind"] else ""
            cands_map[ac] = {
                "code": ac, "name": nm_q or ac, "ind": ind_s,
                "price": q["price"], "open": q["open"], "open_px": q["open"],
                "prev_close": q["prev_close"], "prev_c": q["prev_close"],
                "open_pct": round(op_pct, 2), "vr": _sf(q.get("vr"), 0.0), "tx_q": q,
            }
            cands.append(cands_map[ac])
    # 东财 push2 仅作可选补充（即使全面熔断也绝不影响全市场 300 只高活跃主板种子扫描）
    try:
        for x in fetch_em_auction_candidates_0925(max_n=40):
            if x["code"] not in cands_map:
                x.setdefault("open_px", _sf(x.get("open"), 0.0))
                x.setdefault("prev_c", _sf(x.get("prev_close"), 0.0))
                x.setdefault("vr", 0.0)
                cands_map[x["code"]] = x
                cands.append(x)
    except Exception:
        pass

    if not cands:
        return []

    need_tx = [x["code"] for x in cands[:140] if x["code"] not in qmap]
    tx_map = dict(qmap)
    if need_tx:
        tx_map.update(fetch_tx_quotes(need_tx))
    hits: list[tuple[float, str]] = []

    for it in cands[:140]:
        code = it["code"]
        arr = anc_map.get(code)
        if not isinstance(arr, list):
            continue
        g60 = _af(arr, "g60", 50.0)
        ov05 = _af(arr, "ov05", 25.0)
        scr = _af(arr, "scr", 0.0)
        amt20 = _af(arr, "amt20", 0.0)
        ma5 = _af(arr, "ma5", 0.0)
        ma10 = _af(arr, "ma10", 0.0)
        ma20 = _af(arr, "ma20", 0.0)
        prev_c = _sf(it.get("prev_c"), _sf(it.get("prev_close"), 0.0))
        open_px = _sf(it.get("open_px"), _sf(it.get("open"), 0.0))
        open_pct = _sf(it.get("open_pct"), ((open_px - prev_c) / prev_c * 100.0) if (prev_c > 0 and open_px > 0) else 0.0)
        if prev_c <= 0 or open_px <= 0:
            continue
        ind_str = str(it.get("ind") or (arr[fidx["ind"]] if "ind" in fidx and len(arr) > fidx["ind"] else ""))

        if g60 >= 15.0 or amt20 < 6000 or open_pct > 3.5 or open_pct < -5.2:
            continue

        nv = eval_news_for_stock_0926(code, it["name"], ind_str, telegraphs)
        if nv["hard_neg"]:
            continue
        if code in lhb_mines:
            continue

        b5 = ((prev_c / ma5 - 1.0) * 100.0) if ma5 > 0 else 0.0
        recipe = ""
        exit_tip = ""
        pf_score = 0.0
        target_buy_px = open_px

        # 检测是否砸在 MA5 / MA10 / MA20 均线支撑 ±3% 内
        near_ma_sup = False
        sup_label = ""
        for m_name, m_val in (("MA5", ma5), ("MA10", ma10), ("MA20", ma20)):
            if m_val > 0 and abs((open_px - m_val) / m_val) * 100.0 <= 3.0:
                near_ma_sup = True
                sup_label = f"{m_name}({m_val:.2f})"
                break

        # ① 👑温热/强市·低位深水错杀支撑直吸 (V49.7 新S级 · SW3 · 冰点自动关闸)
        if is_warm_mkt and (-5.0 <= open_pct <= -2.0) and ov05 <= 15.0 and amt20 >= 8000.0 and near_ma_sup:
            mkt_lbl = "强市" if is_strong_emotion else "温热市"
            recipe = f"👑{mkt_lbl}·低位深水错杀支撑直吸(V49.7新S级·OOS胜64~66%/PF1.64~2.17/大面仅10%)"
            exit_tip = f"砸中{sup_label}支撑直吸 · 退出尺: SW3(+3.5%卖半抬+0.3%/+7%全清/尾盘-3%砍)"
            pf_score = 2.45 if is_strong_emotion else 2.15
        # ② 👑低位大阴反包 (S级 · FAST_T1)
        elif 1.0 <= open_pct <= 3.0 and b5 <= -2.5 and ov05 <= 15.0 and ((not top50_inds) or (ind_str in top50_inds)):
            recipe = "👑低位大阴反包(S级·OOS胜67.1%/PF1.76)"
            exit_tip = "勿09:25盲买！须09:35后站稳均价黄线+不破开盘价+外盘>=52%+换手<10%再买 ｜ 退出尺: FAST_T1(次日竞价>=+2%或冲+4%全清，次日收盘清，封涨停顺延)"
            pf_score = 2.36 if (ov05 <= 12.0) else 1.76
        # ③ 🔥强市首板抢筹 (强情绪专属 · SW2)
        elif is_strong_emotion and 1.0 <= open_pct <= 3.0 and b5 >= 4.5 and ov05 <= 18.0:
            recipe = "🔥强市首板抢筹(强情绪专属·OOS PF2.05)"
            exit_tip = "勿09:25盲买！须09:35后站稳均价黄线+不破开盘价+外盘>=52%+换手<10%再买 ｜ 退出尺: SW2(两日快周转·+3.5%卖半/+7%清)"
            pf_score = 2.05
        # ④ ⚡强市炸板反核 (强情绪专属 · SW2)
        elif is_strong_emotion and 1.0 <= open_pct <= 3.0 and -2.5 < b5 < 4.5 and ov05 <= 18.0:
            recipe = "⚡强市炸板反核(强情绪专属·OOS PF2.03)"
            exit_tip = "勿09:25盲买！须09:35后站稳均价黄线+不破开盘价+外盘>=52%+换手<10%再买 ｜ 退出尺: SW2(两日快周转·+3.5%卖半/+7%清)"
            pf_score = 2.03
        # ⑤ ✅首板回踩5日线 (A级盘中盯MA5承接 · SW3)
        elif b5 >= 4.5 and scr >= 14.0 and ov05 <= 15.0 and -2.0 <= open_pct <= 2.5 and ma5 > 0:
            recipe = "✅首板回踩5日线(A级盘中·盯MA5承接)"
            exit_tip = f"盯MA5({ma5:.2f})承接 · 退出尺: SW3(+3.5%卖半抬+0.3%/+7%清)"
            pf_score = 1.27
            target_buy_px = ma5

        if not recipe:
            continue

        q = tx_map.get(code)
        ob_diag, ob_red = diagnose_auction_orderbook(q, max(amt20, 6000.0))
        if ob_red:
            continue
        ob5_ladder = format_ob5_buy_ladder_0926(q, target_px=target_buy_px)
        cat_tag = f" {nv['pos_badge']}" if nv["pos_hit"] else ""
        _vr_val = _sf(it.get("vr"), 0.0)
        vr_str = f"量比{_vr_val:.1f}" if _vr_val > 0 else ""
        line = (
            f"- 🎯 **{it['name']} (`{code}`)** [{recipe}]{cat_tag}\n"
            f"  - 竞价：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ 60日涨{g60:+.1f}% ｜ 近套{ov05:.1f}% ｜ 20日均额{amt20/10000:.2f}亿 ｜ {ind_str} {vr_str}\n"
            f"  - 挂单阶梯：{ob5_ladder}\n"
            f"  - {exit_tip} ｜ 五档体检：{ob_diag}"
        )
        hits.append((pf_score + (0.12 if nv["pos_hit"] else 0.0), norm_industry_key_0926(ind_str), line))

    hits.sort(key=lambda x: x[0], reverse=True)
    deduped_lines: list[str] = []
    seen_ind_h: set[str] = set()
    for _, ik_h, ln_h in hits:
        if ik_h and ik_h in seen_ind_h:
            continue
        if ik_h:
            seen_ind_h.add(ik_h)
        deduped_lines.append(ln_h)
        if len(deduped_lines) >= 8:
            break
    return deduped_lines


def run_auction_brief() -> int:
    now_dt = bj_now()
    today_str = now_dt.strftime("%Y-%m-%d")
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S CST")
    event_name = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    is_schedule = event_name == "schedule"

    panel = load_json_safe(Path("user_control_panel.json"), {})
    switches = panel.get("switches", {})
    if is_schedule and switches.get("auction_brief_enabled", True) is False:
        print("[skip] Google 表格控盘台已关闭 09:26 竞价秒报开关，静默退出。")
        return 0

    data = load_json_safe(Path("docs/data.json"), {})
    rows = data.get("rows") or []
    if not rows:
        print("[warn] docs/data.json 无股票数据，跳过 09:26 竞价播报。")
        return 0

    blacklist = {str(x.get("code", "")).strip() for x in (panel.get("blacklist") or []) if x.get("code")}
    custom_watch = {str(x.get("code", "")).strip() for x in (panel.get("custom_watch") or []) if x.get("code")}
    overrides = panel.get("param_overrides") or {}
    max_open_gap = float(overrides.get("max_open_gap_pct", 0.5))

    telegraphs = fetch_realtime_telegraph_0926(max_items=80)
    lhb_mines = fetch_eastmoney_lhb_mines_0926()
    idx_quotes = fetch_tx_quotes(["sh000001", "sh000852"])
    sh_q = idx_quotes.get("sh000001") or {}
    if is_schedule and sh_q.get("date") and sh_q.get("date") != today_str:
        print(f"[skip] 今日 {today_str} 非A股交易日（上证最新行情日={sh_q.get('date')}），静默跳过。")
        return 0

    data_date = str(data.get("trade_date") or (data.get("market_clock") or {}).get("data_date") or "")
    time_phase = str(data.get("time_phase") or "").upper()
    if data_date == today_str and time_phase != "AFTER_HOURS" and (now_dt.hour, now_dt.minute) < (15, 0):
        target_cohort = "YESTERDAY_T1"
    else:
        target_cohort = "TODAY_T0"

    candidates = []
    for r in rows:
        code = str(r.get("code", "")).strip()
        if not code or code in blacklist:
            continue
        fl = r.get("four_lines") or {}
        primary = str(fl.get("primary") or "")
        if primary not in ("P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3") and code not in custom_watch:
            continue
        if fl.get("promoted_2b") or (primary == "P1_ZT_LOW" and int(fl.get("board_cnt") or r.get("board_cnt") or 0) >= 2):
            continue
        cohort = str(r.get("pool_cohort") or "")
        row_exec = str(r.get("exec_date") or "").strip()[:10]
        if row_exec:
            if row_exec != today_str and cohort != "T2_WASH_BACKUP" and code not in custom_watch:
                continue
        elif cohort not in (target_cohort, "T2_WASH_BACKUP") and code not in custom_watch:
            continue
        uv = r.get("unified_verdict") or {}
        if uv.get("is_blocked") and code not in custom_watch:
            continue
        lw_tier = str((r.get("lw_3layer") or {}).get("tier") or "")
        if lw_tier == "red":
            continue
        candidates.append(r)

    radar_cfg = load_json_safe(Path("radar_rules_v1.json"), {})
    v50_lock_cfg = ((radar_cfg.get("v500_vol_break_vwap_lock_6y_ssot") or {}).get("lock_rule")) or {}
    sr_cfg = (data.get("strategy_rules") if isinstance(data.get("strategy_rules"), dict) else None) or load_json_safe(Path("strategy_rules.json"), {})
    us43 = (sr_cfg.get("unified_scoring_v43") or {}) if isinstance(sr_cfg, dict) else {}
    v51_ssot = (sr_cfg.get("v51_unified_combat_ssot") or {}) if isinstance(sr_cfg, dict) else {}
    _low_g60_lim = _sf(v51_ssot.get("pos_tier_low_max_g60"), 15.0)
    _mid_g60_lim = _sf(v51_ssot.get("pos_tier_mid_max_g60"), 35.0)
    _p3_ban_g60 = _sf(v51_ssot.get("p3_high_pos_ban_g60"), 35.0)
    _p1_zt_min = int(_sf(v51_ssot.get("p1_warm_zt_min"), 45))
    _p1_dt_max = int(_sf(v51_ssot.get("p1_warm_dt_max"), 15))
    _p1_ho_min = _sf(v51_ssot.get("p1_high_open_min_pct"), 1.0)
    _p1_ho_max = _sf(v51_ssot.get("p1_high_open_max_pct"), 5.5)
    _p1_cf_mult = _sf(v51_ssot.get("p1_confirm_mult"), 1.015)
    _p1_cf_max_chg = _sf(v51_ssot.get("p1_confirm_max_chg_pct"), 6.2)
    _ho_outer_min = _sf(v51_ssot.get("high_open_outer_min"), 52.0)
    _ho_hsl_max = _sf(v51_ssot.get("high_open_hsl_max"), 10.0)
    _p2_tail_start = str(v51_ssot.get("p2_tail_start_hm") or "14:45")
    _plan_b_end = str(v51_ssot.get("plan_b_golden_end_hm") or "09:45")
    golden_ov05_max = _sf(overrides.get("golden_slot_ov05_max", v51_ssot.get("ov05_light_max", us43.get("golden_slot_ov05_max"))), 15.0)
    max_per_ind = max(1, int(_sf(overrides.get("golden_slot_max_per_industry", us43.get("golden_slot_max_per_industry")), 1)))

    candidates.sort(
        key=lambda x: (
            1 if _sf((x.get("deep_audit") or {}).get("ov_0_5_pct"), _sf(x.get("ov05_pct"), 99.0)) <= golden_ov05_max else 0,
            float((x.get("four_lines") or {}).get("r0_score") or 0),
        ),
        reverse=True,
    )
    candidates = candidates[:10]

    live_quotes = fetch_tx_quotes([str(r.get("code", "")) for r in candidates])
    e3_gate = resolve_e3_emotion_gate(data)
    g3 = data.get("g3_gate") or {}
    gate_level = str(g3.get("gate_level") or "GREEN").upper()

    sh_open_pct = 0.0
    if sh_q.get("prev_close", 0) > 0:
        sh_open_pct = (sh_q["open"] - sh_q["prev_close"]) / sh_q["prev_close"] * 100.0

    green_hits = []
    p1_relay_hits = []
    pullback_demoted = []
    banned_list = []
    seen_green_inds: dict[str, int] = {}
    seen_relay_inds: dict[str, int] = {}

    # V51.2 P1 高开合法接力口市场前提（直读 v51_unified_combat_ssot）
    _relay_wds = set(int(w) for w in (v51_ssot.get("p1_relay_weekdays") or [1, 2, 3, 4]))
    is_mon_thu = ((now_dt.weekday() + 1) in _relay_wds)
    p1_relay_mkt_ok = bool(
        is_mon_thu
        and e3_gate.get("allow_buy", True)
        and int(e3_gate.get("zt_cnt", 0)) >= _p1_zt_min
        and int(e3_gate.get("dt_cnt", 0)) < _p1_dt_max
    )

    for r in candidates:
        code = str(r.get("code", ""))
        name = str(r.get("name", ""))
        fl = r.get("four_lines") or {}
        primary = str(fl.get("primary") or "")
        plan = fl.get("plan") or {}
        lo_pct, hi_pct, lock_hm = get_line_band_pct(primary, overrides)
        badge = line_display_name(primary)

        q = live_quotes.get(code)
        prev_c = _sf((q or {}).get("prev_close"), _sf(plan.get("ref_close"), _sf(r.get("price"), 0.0)))
        if prev_c <= 0:
            continue
        open_px = _sf((q or {}).get("open"), prev_c)
        open_pct = (open_px - prev_c) / prev_c * 100.0
        buy_lo = round(prev_c * (1.0 + lo_pct / 100.0), 2)
        buy_hi = round(prev_c * (1.0 + hi_pct / 100.0), 2)
        ref_buy = open_px if (lo_pct <= open_pct <= hi_pct) else buy_hi
        stop_px = round(ref_buy * 0.97, 2)
        nuke_px = round(ref_buy * 0.935, 2)
        split_px = round(ref_buy * 1.035, 2)
        full_tp_px = round(ref_buy * 1.07, 2)

        score = int(round(_sf((r.get("unified_verdict") or {}).get("score_100"), _sf(fl.get("r0_score"), 0.0))))
        ind = str(r.get("real_industry") or "").strip()
        ov05 = _sf((r.get("deep_audit") or {}).get("ov_0_5_pct"), _sf(r.get("ov05_pct"), 99.0))
        prev_amt_wan = _sf(r.get("raw_amt_wan"), _sf(r.get("amt_wan"), 0.0))

        ob_diag, ob_red = diagnose_auction_orderbook(q, prev_amt_wan)

        tags = []
        if ov05 <= 15.0 and score >= 52:
            tags.append(f"💎轻套优选(ov{ov05:.0f}%)")
        if is_weak_industry(ind):
            tags.append(f"⚠️弱势行业({ind}·慎/减半)")
        nv_3l = eval_news_for_stock_0926(code, name, ind, telegraphs)
        if nv_3l["hard_neg"] and (code not in custom_watch):
            banned_list.append(f"- 🚫 **{name} (`{code}`)** [{badge}]：命中{nv_3l['neg_badge']}（{nv_3l['neg_title']}），**自动排除不入选**")
            continue
        if nv_3l["hard_neg"] and (code in custom_watch):
            tags.append(f"{nv_3l['neg_badge']}")
        if nv_3l["pos_hit"]:
            tags.append(nv_3l["pos_badge"])
        lhb_m = lhb_mines.get(code)
        if lhb_m:
            tags.append(lhb_m["badge"])
        if r.get("is_loss"):
            tags.append("⚠️财报亏")
        g60_v = _sf(r.get("gain60"), _sf((r.get("deep_audit") or {}).get("gain60"), 0.0))
        _pos_bdg = "🟢低位" if g60_v < _low_g60_lim else ("🟡中位" if g60_v < _mid_g60_lim else "🔴高位")
        tags.append(f"{_pos_bdg}({g60_v:.0f}%)")
        if g60_v >= 45.0:
            tags.append(f"⚠️高位警戒(60日+{g60_v:.0f}%)")
        ma5_v = _sf(r.get("ma5"), 0.0)
        ma10_v = _sf(r.get("ma10"), 0.0)
        b5_v = ((prev_c / ma5_v - 1.0) * 100.0) if ma5_v > 0 else 0.0
        b10_v = ((prev_c / ma10_v - 1.0) * 100.0) if ma10_v > 0 else 0.0
        if b5_v >= 7.0 or b10_v >= 9.0:
            tags.append(f"⚠️高乖离(5日{b5_v:+.1f}%/10日{b10_v:+.1f}%)")
        tag_str = (" " + " ".join(tags)) if tags else ""

        ob5_ladder = format_ob5_buy_ladder_0926(q, target_px=ref_buy)
        lights_n = int(_sf(r.get("lights"), 0))
        p2_micro_note = " ｜ 🟡P2微绿平开(-1.0%~+0.5%)控仓可选(6年大面仅7%)" if (primary == "P2_GAP_K3" and -1.0 <= open_pct <= 0.5) else ""
        p1_dip_note = " ｜ 🟡P1水下仅轻仓试错(6年水下OOS 49.4%，P1主战看温热高开+1.5%)" if primary == "P1_ZT_LOW" else ""
        item_line = (
            f"**{name} (`{code}`)** [{badge} · {score}分]{tag_str}{p2_micro_note}{p1_dip_note}\n"
            f"  - 竞价开盘：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ 昨收 {prev_c:.2f} ｜ 纯竞价带 **{buy_lo:.2f}~{buy_hi:.2f}**\n"
            f"  - 挂单阶梯：{ob5_ladder}\n"
            f"  - 盘口体检：{ob_diag}\n"
            f"  - 纪律尺：挂限价买 **{ref_buy:.2f}** ｜ 次日卖半 **{split_px:.2f}**(+3.5%) ｜ 机械全清 **{full_tp_px:.2f}**(+7%) ｜ 低开<-3%破开盘-0.5%提前砍 ｜ 尾盘损 **{stop_px:.2f}**(-3%) ｜ 核损 {nuke_px:.2f}"
        )

        # V51.2 P1 纯首板高开合法接力口判定（全参数直读 v51_unified_combat_ssot）
        p1_relay_eligible = bool(
            primary == "P1_ZT_LOW"
            and p1_relay_mkt_ok
            and g60_v < _low_g60_lim
            and ov05 <= golden_ov05_max
            and (not lhb_m)
            and (not ob_red)
            and (not nv_3l["hard_neg"])
            and (_p1_ho_min <= open_pct <= _p1_ho_max)
        )

        if p1_relay_eligible:
            ind_key_r = norm_industry_key_0926(ind)
            if ind_key_r and seen_relay_inds.get(ind_key_r, 0) >= max_per_ind:
                pullback_demoted.append(
                    f"- ⚠️ **{name} (`{code}`)** [{badge} · {score}分]：⚠️同行业防撞顺延（【{ind_key_r}】已有更高分高开接力仓，每日同板块最多占{max_per_ind}仓防团灭）"
                )
                continue
            if ind_key_r:
                seen_relay_inds[ind_key_r] = seen_relay_inds.get(ind_key_r, 0) + 1
            confirm_px = round(open_px * _p1_cf_mult, 2)
            max_chase_px = round(prev_c * (1.0 + _p1_cf_max_chg / 100.0), 2)
            _cf_pct_s = f"+{(_p1_cf_mult - 1.0) * 100:.1f}%"
            ob5_relay = format_ob5_buy_ladder_0926(q, target_px=confirm_px)
            if open_pct <= 3.0:
                p1_relay_hits.append(
                    f"- ⚡ **[P1温热高开等{_cf_pct_s}确认·+1%~+3%]** **{name} (`{code}`)** [{badge} · {score}分]{tag_str}\n"
                    f"  - 竞价开盘：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ {_pos_bdg}g60 `{g60_v:+.1f}%` ｜ 近套 `{ov05:.1f}%` ｜ 确认价 **`{confirm_px:.2f}`**({_cf_pct_s})\n"
                    f"  - 操作口诀：**取消09:25盲买**，设条件单等 **09:35后站稳均价黄线 + 外盘 ≥ {_ho_outer_min:.0f}% + 换手 < {_ho_hsl_max:.0f}%** 并上攻触及 **`{confirm_px:.2f}`** ({_cf_pct_s}确认买，退出 WIDE_DRAGON 或 SW3)；砸回 0% (`{prev_c:.2f}`) 立即取消！\n"
                    f"  - 挂单阶梯：{ob5_relay} ｜ 盘口体检：{ob_diag}"
                )
            else:
                p1_relay_hits.append(
                    f"- ⚡ **[P1强高开等{_cf_pct_s}确认·+3%~+5.5%]** **{name} (`{code}`)** [{badge} · {score}分]{tag_str}\n"
                    f"  - 竞价开盘：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ {_pos_bdg}g60 `{g60_v:+.1f}%` ｜ 近套 `{ov05:.1f}%` ｜ 确认价 **`{confirm_px:.2f}`** (追高上限 `{max_chase_px:.2f}`)\n"
                    f"  - 操作口诀：**勿09:25盲追(大面21%)**，等 09:35 后稳站均价 + 外盘≥{_ho_outer_min:.0f}% + 换手<{_ho_hsl_max:.0f}% 且上攻至 **`{confirm_px:.2f}`** (`open×{_p1_cf_mult:.3f}`) 再买（退出 SW3 或 WIDE_DRAGON）；砸回0%({prev_c:.2f})永久拉黑禁接\n"
                    f"  - 挂单阶梯：{ob5_relay} ｜ 盘口体检：{ob_diag}"
                )
        elif primary == "P1_ZT_LOW" and g60_v >= _mid_g60_lim and (code not in custom_watch):
            banned_list.append(
                f"- 🚫 **{name} (`{code}`)** [{badge}]：近60日涨幅 **{g60_v:.1f}%** ≥{_mid_g60_lim:.0f}%，**6年高位首板大面率32.2%/PF仅0.76，按新条件直接弃买**"
            )
        elif primary == "P4_QUAD_K3" and g60_v >= _p3_ban_g60 and (code not in custom_watch):
            banned_list.append(
                f"- 🚫 **{name} (`{code}`)** [{badge}]：P3高位(g60 **{g60_v:.1f}%** ≥{_p3_ban_g60:.0f}%)，**6年实测大面率28.0%/IS PF仅0.97，纪律弃买**"
            )
        elif primary == "P4_QUAD_K3" and lights_n >= 5 and (code not in custom_watch):
            banned_list.append(
                f"- ⚪ **{name} (`{code}`)** [{badge}]：亮 **{lights_n}灯** 过热（6年5~6灯OOS PF仅0.81/大面20.6%），**按新条件仅做3~4灯起势，满灯弃买**"
            )
        elif open_pct > max_open_gap:
            banned_list.append(
                f"- 🚫 **{name} (`{code}`)** [{badge}]：开盘 **{open_pct:+.2f}%** > +{max_open_gap:.1f}%，**🔴红开纪律放弃，严禁盘中跳水接刀(6年P3 PF仅0.38)**"
            )
        elif open_pct < lo_pct:
            p2_tail_tip = f" ｜ ⏳P2未进带可等 {_p2_tail_start} 尾盘缩量守MA10云端提醒(6年OOS胜69.6%/PF2.88/大面仅3.4%)" if primary == "P2_GAP_K3" else ""
            banned_list.append(f"- ⛔ **{name} (`{code}`)** [{badge}]：开盘 **{open_pct:+.2f}%** < {lo_pct:+.1f}% 下沿，**低开破带弃买**{p2_tail_tip}")
        elif lo_pct <= open_pct <= hi_pct:
            v50_locked, v50_reason = check_v50_vol_break_vwap_lock(q, now_dt, v50_lock_cfg)
            ind_key_g = norm_industry_key_0926(ind)
            if lhb_m:
                pullback_demoted.append(f"- ⚠️ **{name} (`{code}`)** [{badge}]：命中{lhb_m['badge']}，**已从直入带降级拦截防追高**")
            elif v50_locked:
                pullback_demoted.append(f"- 🚫 **{name} (`{code}`)** [{badge} · {score}分]：{v50_reason}")
            elif ov05 > golden_ov05_max and (code not in custom_watch):
                pullback_demoted.append(
                    f"- ⚠️ **{name} (`{code}`)** [{badge} · {score}分]：⚠️近套ov05={ov05:.1f}% > {golden_ov05_max:.0f}%黄金仓轻套硬门槛，已降级观察（防套牢盘压顶）"
                )
            elif ind_key_g and seen_green_inds.get(ind_key_g, 0) >= max_per_ind and (code not in custom_watch):
                pullback_demoted.append(
                    f"- ⚠️ **{name} (`{code}`)** [{badge} · {score}分]：⚠️同行业防撞顺延（【{ind_key_g}】已有更高分主战仓，每日同板块最多占{max_per_ind}仓防团灭）"
                )
            else:
                if ind_key_g:
                    seen_green_inds[ind_key_g] = seen_green_inds.get(ind_key_g, 0) + 1
                prefix = "- 🟠 [盘口红警慎接] " if ob_red else "- 🟢 "
                green_hits.append(prefix + item_line)
        else:
            if primary == "P2_GAP_K3" and -1.0 <= open_pct <= 0.5:
                if lhb_m:
                    pullback_demoted.append(f"- ⚠️ **{name} (`{code}`)** [{badge}]：命中{lhb_m['badge']}，已拦截")
                else:
                    pullback_demoted.append(
                        f"- 🟡 **[P2微绿平开控仓可选·6年大面仅7%]** {item_line}\n"
                        f"  - ⏳若早盘未进带，可静候 **14:45 尾盘缩量守MA10云端提醒**（6年SW3 OOS胜63.4%/PF1.96/大面仅3.0%）"
                    )
            else:
                p2_tail_tip = " ｜ ⏳P2可等 14:45 尾盘缩量守MA10云端提醒" if primary == "P2_GAP_K3" else " → **已降级观察，不接盘中假回踩**"
                pullback_demoted.append(
                    f"- ⚪ **{name} (`{code}`)** [{badge} · {score}分]：开盘 **{open_pct:+.2f}%**（未一步到位落进 {lo_pct:+.1f}%~{hi_pct:+.1f}%）"
                    f" ｜ 盘口：{ob_diag}{p2_tail_tip}"
                )

    mode_tag = (" 【⚠️冰点防炸·亮色放行】" if e3_gate.get("regime") == "ICE_WARN30" else "") + ("" if is_schedule else " [手动预览]")
    e3_stop_tag = "【🔴M1+停买】" if not e3_gate.get("allow_buy", True) else ("【🔥冰点破局】" if e3_gate.get("regime") == "ICE_BREAK" else "")
    sh_line = f"上证开盘 {sh_q.get('open', 0):.2f} ({sh_open_pct:+.2f}%)" if sh_q else "上证竞价读取中"
    _relay_t = f" / P1高开接力{len(p1_relay_hits)}只" if p1_relay_hits else ""
    title = f"⏰ 09:26纯竞价秒报{e3_stop_tag}：直入带{len(green_hits)}只{_relay_t} / 降级回踩{len(pullback_demoted)}只{mode_tag}"

    md_parts = [
        f"### {title}",
        f"- **时间**：{now_str} ｜ {sh_line}",
        f"- **E3情绪总闸**：{e3_gate.get('banner', '')}",
        f"- **V48.0 M1+大盘状态**：{'🔴极端股灾/高潮红闸停买' if (gate_level == 'RED' or not e3_gate.get('allow_buy', True)) else '🟢满火力放行(已废除破20日线与普通冰点红锁)'}",
        *([f"- **9:25 行业主线前排**：{hot_sec_line}"] if (hot_sec_line := fetch_auction_hot_sectors(top_n=5)) else []),
        "",
    ]

    if not e3_gate.get("allow_buy", True):
        md_parts.append("> 🛑 **今日触发 V48.0 M1+ 情绪总闸停买（仅拦连续3日高潮或>=30家跌停股灾）**：下方标的仅供盘面观察，**严格空仓管住手即赢大盘！**\n")

    if green_hits:
        md_parts.append("#### 🟢 一、纯 09:25 竞价直入带（主战低吸 · 限价挂单 0 买滑）")
        md_parts.extend(green_hits)
        md_parts.append("")
    if p1_relay_hits:
        md_parts.append("#### 🔥 一B、P1 纯首板高开合法接力口（V49.9 6年盲测过关 · 温热周一~四低位轻套专属）")
        md_parts.extend(p1_relay_hits)
        md_parts.append("")
    if pullback_demoted:
        md_parts.append("#### ⚪ 二、开盘未进带（盘中回踩已降级警示 · 实测含滑点负期望 -33%）")
        md_parts.extend(pullback_demoted)
        md_parts.append("")
    if banned_list:
        md_parts.append("#### 🚫 三、超红线 / 破下沿按纪律弃买")
        md_parts.extend(banned_list)
        md_parts.append("")
    if not (green_hits or p1_relay_hits or pullback_demoted or banned_list):
        md_parts.append("今日无通过防雷与2板隔离后的合规作战标的，**今日空仓管住手（系统准点在线）**。\n")

    md_parts.append(
        f"> **实战执行口诀（方案B两段式）**：①**09:25~{_plan_b_end} 黄金窗**：竞价一步到位进带直接限价挂单；②**09:46~10:15(P1)/10:30(P2·P3) 尾段轻仓**：仅限开盘≤+0.5%且未触发09:32放量破均出货锁的标的可轻仓回踩接；**严禁红开>+0.5%后砸绿接刀**；"
        "③仓位选 **稳健3仓(各1/3)** 或 **主战2仓(各1/2)**；④次日提前挂 **+3.5% 卖半**与 **+7.0% 机械全清**限价单（涨停锁仓），盘中防核 **-6.5%**，尾盘收破 **-3.0%** 坚决砍。"
    )
    # V49.5 下半栏：独立猎手 09:25 竞价秒单（脱离三线·高低通吃·6年实证胜出配方）
    indep_hits = scan_independent_hunters_0925(sh_open_pct, e3_gate, data_obj=data, telegraphs=telegraphs, lhb_mines=lhb_mines)
    md_parts.append("")
    md_parts.append("#### 🎯 四、独立猎手 09:25 竞价秒单（脱离三线·高低通吃·6年实证胜出配方）")
    if indep_hits:
        md_parts.extend(indep_hits)
        md_parts.append("> 铁律：实装 V49.7 6年双段S/A级真买点（温热/强市低位深水错杀支撑SW3 / 低位大阴反包FAST_T1 / 强市炸板反核SW2 / 强市首板抢筹SW2 / 首板回踩5日线SW3）；已物理剔除中位放量阳强势与高位连板急拉扫板，并接入龙虎榜净卖与7x24新闻排雷。")
    else:
        md_parts.append("- 今日 09:25 暂未出现同时过五档体检与 6 年实证胜出配方的独立猎手竞价秒单。")
    md_parts.append("")
    if indep_hits:
        title = f"{title}｜猎手秒单{len(indep_hits)}只"
    elif not (green_hits or p1_relay_hits):
        title = f"☕ 09:26 晨报·今日空仓管住手（系统准点在线）"

    # 附加当前在持股简报（无论当日是否有新买点，保底汇报在持股开盘状态）
    try:
        h_obj = load_json_safe(Path("holdings.json"), {})
        if isinstance(h_obj, dict) and h_obj:
            h_codes = [c for c, v in h_obj.items() if isinstance(v, dict) and _sf(v.get("hold_cost"), 0) > 0]
            if h_codes:
                hq_map = fetch_tx_quotes(h_codes)
                md_parts.append("#### 💼 五、当前实盘在持股 09:25 竞价简报")
                for hc in h_codes:
                    hv = h_obj[hc]
                    hq = hq_map.get(hc) or {}
                    hc_cost = _sf(hv.get("hold_cost"), 0.0)
                    hc_op = _sf(hq.get("open") or hq.get("price"), 0.0)
                    hc_pnl = ((hc_op - hc_cost) / hc_cost * 100.0) if (hc_cost > 0 and hc_op > 0) else 0.0
                    hc_nm = str(hv.get("name") or hq.get("name") or hc)
                    md_parts.append(f"- **{hc_nm}({hc})**：成本 `{hc_cost:.2f}` ｜ 今开 `{hc_op:.2f}`（相对成本 `{hc_pnl:+.2f}%`）")
                md_parts.append("")
    except Exception:
        pass

    report_md = "\n".join(md_parts) + "\n"

    dry_run = os.environ.get("AUCTION_DRY_RUN", "").strip().lower() in ("1", "true", "yes")
    if dry_run:
        print(report_md)
        print("[dry-run] AUCTION_DRY_RUN=1：已跳过写入 docs/auction_brief_0926_latest.txt 与微信推送。")
        return 0

    out_path = Path("docs/auction_brief_0926_latest.txt")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report_md, encoding="utf-8")
    print(report_md)

    raw_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if raw_token:
        for tok in [t.strip() for t in raw_token.replace(";", ",").split(",") if t.strip()]:
            send_pushplus(tok, title, report_md)
    else:
        print("[warn] 未配置 PUSHPLUS_TOKEN，仅写入本地报告。")
    return 0


if __name__ == "__main__":
    sys.exit(run_auction_brief())
