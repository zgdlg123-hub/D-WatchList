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
    # 腾讯五档：买1~买5 价/手 = parts[9..18]，卖1~卖5 价/手 = parts[19..28]
    bid_vols = [_sf(parts[idx], 0.0) for idx in (10, 12, 14, 16, 18)]
    ask_vols = [_sf(parts[idx], 0.0) for idx in (20, 22, 24, 26, 28)]
    ts_raw = parts[30].strip()
    pct = _sf(parts[32], 0.0)
    high_px = _sf(parts[33], 0.0)
    low_px = _sf(parts[34], 0.0)
    amt_wan = _sf(parts[37], 0.0)
    qdate = f"{ts_raw[0:4]}-{ts_raw[4:6]}-{ts_raw[6:8]}" if len(ts_raw) >= 8 else ""
    return {
        "sym": sym,
        "code": code6,
        "name": name,
        "price": price,
        "prev_close": prev_close,
        "open": open_px if open_px > 0 else price,
        "high": high_px if high_px > 0 else price,
        "low": low_px if low_px > 0 else price,
        "pct": pct,
        "vol_hands": vol_hands,
        "amt_wan": amt_wan,
        "bid1_vol": bid_vols[0],
        "bid2_vol": bid_vols[1],
        "bid5_vol": sum(bid_vols),
        "ask1_vol": ask_vols[0],
        "ask2_vol": ask_vols[1],
        "ask5_vol": sum(ask_vols),
        "date": qdate,
        "ts": ts_raw,
    }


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


def send_pushplus(token: str, title: str, content: str) -> bool:
    url = "https://www.pushplus.plus/send"
    payload = json.dumps(
        {"token": token.strip(), "title": title[:95], "content": content, "template": "markdown"},
        ensure_ascii=False,
    ).encode("utf-8")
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
        "P1_ZT_LOW": "P1首板回踩",
        "P2_GAP_K3": "P2跳空强势",
        "P4_QUAD_K3": "P3起势",
    }.get(line_key, "自选观察")


def is_weak_industry(ind: str) -> bool:
    s = str(ind or "").strip()
    return any(k in s for k in WEAK_IND_KEYWORDS)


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


def scan_independent_hunters_0925(sh_open_pct: float, e3_gate: dict) -> list[str]:
    """
    V49.5 下半栏：独立猎手 09:25 竞价秒单（脱离三线·高低通吃·6年实证胜出配方）
    直读 docs/daily_anchor_lite.json 叠加东财竞价与腾讯五档实时盘口，过滤物理拉黑坑位。
    """
    anc_raw = load_json_safe(Path("docs/daily_anchor_lite.json"), {})
    anc_map = anc_raw.get("map") if isinstance(anc_raw, dict) else {}
    if not isinstance(anc_map, dict) or not anc_map:
        return []
    fields = anc_raw.get("fields") or ["c", "ma5", "ma10", "ma20", "res", "ov05", "scr", "amt20", "g60", "ind"]
    fidx = {k: i for i, k in enumerate(fields)}

    def _af(arr, key, default=0.0):
        idx = fidx.get(key)
        if idx is None or not isinstance(arr, list) or idx >= len(arr):
            return default
        return _sf(arr[idx], default)

    cands = fetch_em_auction_candidates_0925(max_n=90)
    if not cands:
        top_codes = sorted(
            [c for c, a in anc_map.items() if _af(a, "amt20", 0) >= 12000 and _af(a, "g60", 99) <= 45.0],
            key=lambda c: _af(anc_map[c], "amt20", 0),
            reverse=True,
        )[:60]
        tx_fb = fetch_tx_quotes(top_codes)
        for c, q in tx_fb.items():
            prev_c = _sf(q.get("prev_close"), 0.0)
            op = _sf(q.get("open"), _sf(q.get("price"), 0.0))
            if prev_c <= 0 or op <= 1.5:
                continue
            op_pct = (op / prev_c - 1.0) * 100.0
            if 0.8 <= op_pct <= 8.6 and "ST" not in str(q.get("name", "")).upper():
                cands.append({
                    "code": c, "name": q.get("name", c), "open_px": op, "prev_c": prev_c,
                    "open_pct": op_pct, "amt_wan": _sf(q.get("amt_wan"), 0.0), "vr": 1.2,
                    "ind": str(anc_map[c][fidx["ind"]]) if "ind" in fidx and len(anc_map[c]) > fidx["ind"] else "",
                })

    if not cands:
        return []

    tx_map = fetch_tx_quotes([x["code"] for x in cands[:60]])
    is_weak_mkt = (sh_open_pct <= -0.35) or (not e3_gate.get("allow_buy", True))
    hits: list[tuple[float, str]] = []

    for it in cands[:60]:
        code = it["code"]
        arr = anc_map.get(code)
        if not isinstance(arr, list):
            continue
        g60 = _af(arr, "g60", 50.0)
        ov05 = _af(arr, "ov05", 25.0)
        amt20 = _af(arr, "amt20", 0.0)
        res_px = _af(arr, "res", 0.0)
        ma5 = _af(arr, "ma5", 0.0)
        prev_c = it["prev_c"]
        open_px = it["open_px"]
        open_pct = it["open_pct"]

        # 物理拉黑：高位连板急拉+8.5%扫板(大面56.6%) & 低位放量阳爆空[+5.5,+8.5]%(大面46.2%)
        if open_pct >= 8.2 and g60 >= 30.0:
            continue
        if g60 < 15.0 and 5.5 <= open_pct <= 8.5:
            continue
        if amt20 < 6000:
            continue

        b5 = ((prev_c / ma5 - 1.0) * 100.0) if ma5 > 0 else 0.0
        recipe = ""
        pf_score = 0.0
        extra_note = ""

        # 1) 中位(15~45%)竞价越3.8%首压（均额>=2亿+近套<=15%，OOS PF 1.53）
        if 15.0 <= g60 <= 45.0 and amt20 >= 20000 and ov05 <= 15.0 and res_px > prev_c and open_px >= res_px * 0.998 and open_pct <= 6.2:
            recipe = "🏆中位竞价越3.8%首压(OOS PF 1.53)"
            pf_score = 1.53
        # 2) 中位(15~45%)昨放量中大阳[+3.0,+5.5]%（OOS PF 4.56，弱市控仓）
        elif 15.0 <= g60 <= 45.0 and 3.0 <= open_pct <= 5.5 and b5 >= 2.0 and ov05 <= 18.0:
            recipe = "🔥中位放量阳高弹[+3,+5.5]%(OOS PF 4.56·弱市控仓)"
            pf_score = 4.56 if not is_weak_mkt else 1.40
            if is_weak_mkt:
                extra_note = " ⚠️当前弱市请减半/轻仓"
        # 3) 低位(<15%)温和[+1.0,+3.0]%（昨首板 OOS PF 1.78 / 昨炸板 OOS PF 1.60 / 昨大阴砸盘 PF 1.17）
        elif g60 < 15.0 and 1.0 <= open_pct <= 3.0 and ov05 <= 20.0:
            if b5 >= 4.5:
                recipe = "🥇低位昨首板温和[+1,+3]%(OOS PF 1.78)"
                pf_score = 1.78
            elif b5 <= -2.5:
                recipe = "🛡️低位昨大阴砸盘反核[+1,+3]%(PF 1.17)"
                pf_score = 1.17
            else:
                recipe = "⚡低位昨炸板/震荡温和[+1,+3]%(OOS PF 1.60)"
                pf_score = 1.60

        if not recipe:
            continue

        q = tx_map.get(code)
        ob_diag, ob_red = diagnose_auction_orderbook(q, max(amt20, 6000.0))
        if ob_red:
            continue
        vr_str = f"量比{it['vr']:.1f}" if it["vr"] > 0 else ""
        ind_str = it["ind"] or (str(arr[fidx["ind"]]) if "ind" in fidx and len(arr) > fidx["ind"] else "")
        line = (
            f"- 🎯 **{it['name']} (`{code}`)** [{recipe}]{extra_note}\n"
            f"  - 竞价：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ 60日涨{g60:+.1f}% ｜ 近套{ov05:.1f}% ｜ 20日均额{amt20/10000:.2f}亿 ｜ {ind_str} {vr_str}\n"
            f"  - 五档体检：{ob_diag}"
        )
        hits.append((pf_score + (0.15 if ov05 <= 12.0 else 0.0), line))

    hits.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in hits[:6]]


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

    candidates.sort(key=lambda x: float((x.get("four_lines") or {}).get("r0_score") or 0), reverse=True)
    candidates = candidates[:10]

    live_quotes = fetch_tx_quotes([str(r.get("code", "")) for r in candidates])
    e3_gate = resolve_e3_emotion_gate(data)
    g3 = data.get("g3_gate") or {}
    gate_level = str(g3.get("gate_level") or "GREEN").upper()

    sh_open_pct = 0.0
    if sh_q.get("prev_close", 0) > 0:
        sh_open_pct = (sh_q["open"] - sh_q["prev_close"]) / sh_q["prev_close"] * 100.0

    green_hits = []
    pullback_demoted = []
    banned_list = []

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
        if r.get("is_loss"):
            tags.append("⚠️财报亏")
        g60_v = _sf(r.get("gain60"), _sf((r.get("deep_audit") or {}).get("gain60"), 0.0))
        if g60_v >= 45.0:
            tags.append(f"⚠️高位警戒(60日+{g60_v:.0f}%)")
        ma5_v = _sf(r.get("ma5"), 0.0)
        ma10_v = _sf(r.get("ma10"), 0.0)
        b5_v = ((prev_c / ma5_v - 1.0) * 100.0) if ma5_v > 0 else 0.0
        b10_v = ((prev_c / ma10_v - 1.0) * 100.0) if ma10_v > 0 else 0.0
        if b5_v >= 7.0 or b10_v >= 9.0:
            tags.append(f"⚠️高乖离(5日{b5_v:+.1f}%/10日{b10_v:+.1f}%)")
        tag_str = (" " + " ".join(tags)) if tags else ""

        item_line = (
            f"**{name} (`{code}`)** [{badge} · {score}分]{tag_str}\n"
            f"  - 竞价开盘：**{open_px:.2f}** ({open_pct:+.2f}%) ｜ 昨收 {prev_c:.2f} ｜ 纯竞价带 **{buy_lo:.2f}~{buy_hi:.2f}**\n"
            f"  - 盘口体检：{ob_diag}\n"
            f"  - 纪律尺：挂限价买 **{ref_buy:.2f}** ｜ 次日卖半 **{split_px:.2f}**(+3.5%) ｜ 机械全清 **{full_tp_px:.2f}**(+7%) ｜ 低开<-3%破开盘-0.5%提前砍 ｜ 尾盘损 **{stop_px:.2f}**(-3%) ｜ 核损 {nuke_px:.2f}"
        )

        if open_pct > max_open_gap:
            banned_list.append(f"- 🚫 **{name} (`{code}`)** [{badge}]：开盘 **{open_pct:+.2f}%** > +{max_open_gap:.1f}%，**高开弃买不追**")
        elif open_pct < lo_pct:
            banned_list.append(f"- ⛔ **{name} (`{code}`)** [{badge}]：开盘 **{open_pct:+.2f}%** < {lo_pct:+.1f}% 下沿，**低开破带弃买**")
        elif lo_pct <= open_pct <= hi_pct:
            prefix = "- 🟠 [盘口红警慎接] " if ob_red else "- 🟢 "
            green_hits.append(prefix + item_line)
        else:
            pullback_demoted.append(
                f"- ⚪ **{name} (`{code}`)** [{badge} · {score}分]：开盘 **{open_pct:+.2f}%**（未一步到位落进 {lo_pct:+.1f}%~{hi_pct:+.1f}%）"
                f" ｜ 盘口：{ob_diag} → **已降级观察，不接盘中假回踩**"
            )

    mode_tag = (" 【⚠️冰点防炸·亮色放行】" if e3_gate.get("regime") == "ICE_WARN30" else "") + ("" if is_schedule else " [手动预览]")
    e3_stop_tag = "【🔴M1+停买】" if not e3_gate.get("allow_buy", True) else ("【🔥冰点破局】" if e3_gate.get("regime") == "ICE_BREAK" else "")
    sh_line = f"上证开盘 {sh_q.get('open', 0):.2f} ({sh_open_pct:+.2f}%)" if sh_q else "上证竞价读取中"
    title = f"⏰ 09:26纯竞价秒报{e3_stop_tag}：直入带{len(green_hits)}只 / 降级回踩{len(pullback_demoted)}只{mode_tag}"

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
        md_parts.append("#### 🟢 一、纯 09:25 竞价直入带（唯一主战 · 限价挂单 0 买滑）")
        md_parts.extend(green_hits)
        md_parts.append("")
    if pullback_demoted:
        md_parts.append("#### ⚪ 二、开盘未进带（盘中回踩已降级警示 · 实测含滑点负期望 -33%）")
        md_parts.extend(pullback_demoted)
        md_parts.append("")
    if banned_list:
        md_parts.append("#### 🚫 三、超红线 / 破下沿按纪律弃买")
        md_parts.extend(banned_list)
        md_parts.append("")
    if not (green_hits or pullback_demoted or banned_list):
        md_parts.append("今日无通过防雷与2板隔离后的合规作战标的，**空仓管住手即赚钱**。\n")

    md_parts.append(
        "> **实战执行口诀**：①只打 **09:25 一步到位进带** 的亮绿票，盘中回踩不接；②09:26~09:29 挂带内限价单（或看 09:30~09:33 砸不穿下沿再挂），避开 🔴 卖压巨墙/爆量砸盘与最后几秒偷袭砸绿；"
        "③仓位选 **稳健3仓(各1/3·MaxDD-12.2%)** 或 **主战2仓(各1/2·6/6全红)**；④次日提前挂 **+3.5% 卖半**与 **+7.0% 机械全清**限价单（涨停锁仓），低开<-3%且破开盘价-0.5%提前砍，尾盘破 **-3.0%** 坚决砍。"
    )
    # V49.5 下半栏：独立猎手 09:25 竞价秒单（脱离三线·高低通吃·6年实证胜出配方）
    indep_hits = scan_independent_hunters_0925(sh_open_pct, e3_gate)
    md_parts.append("")
    md_parts.append("#### 🎯 四、独立猎手 09:25 竞价秒单（脱离三线·高低通吃·6年实证胜出配方）")
    if indep_hits:
        md_parts.extend(indep_hits)
        md_parts.append("> 铁律：已物理拉黑「高位连板+8.5%扫板(大面56.6%)」与「低位放量阳爆空[+5.5,+8.5]%(大面46.2%)」；中位+3~5.5%高弹单弱市减半。")
    else:
        md_parts.append("- 今日 09:25 暂未出现同时过五档体检与 6 年实证胜出配方的独立猎手竞价秒单。")
    md_parts.append("")
    if indep_hits:
        title = f"{title}｜猎手秒单{len(indep_hits)}只"

    report_md = "\n".join(md_parts) + "\n"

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


