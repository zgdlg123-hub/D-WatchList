import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.request

import core_v98 as v98

try:
    import v13_engines as v13
except Exception:
    v13 = None

try:
    import v19_two_cond_module as sys2_mod
except Exception:
    sys2_mod = None

# ==============================================================================
# V19.0 双系统并驾齐驱调度引擎 (watch_dashboard.py)
# 设计铁律（100%物理隔离，绝不篡改任何一套逻辑与参数）：
# 1) 系统一 (SYS1)：core_v98.py (V19.0四核：低灯启/6灯强突/底→启/4灯吸 + G3季线 + -0.5%~-0.8%浅绿 + 对称T+5)
# 2) 系统二 (SYS2)：v19_two_cond_module.py (原汁原味 F05锁筹首板 + F01底部VCP，一字不改其内部参数/买卖点/闸门)
# 3) 共享底盘：全主板行情快照、日K线、四联图渲染、手动自选、持仓保险箱只拉一次、同步刷新、零超时
# 4) 严禁自动删票：两套系统选出股票各自独立记账，所有清理完全由用户手动控制
# ==============================================================================

POOL_FILE = "stock_pool.json"
HOLDINGS_FILE = "holdings.json"
LEDGER_FILE = "trade_ledger.json"
OCR_RESULT_FILE = "ocr_last_result.json"
DIAG_REQ_FILE = "diag_req.json"
HTML_OUT = "docs/index.html"
DATA_OUT = "docs/data.json"
CHARTS_OUT = "docs/charts.json"
TEMPLATE_FILE = "dashboard_template.html"

GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
RUN_MODE = os.environ.get("RUN_MODE", "watch_only").strip()
CLEAR_OLD_AUTO = v98.env_flag("CLEAR_OLD_AUTO", False)
USE_SYS1 = v98.env_flag("USE_SYS1", True)
USE_SYS2 = v98.env_flag("USE_SYS2", True)
V19_RISK_MODE = os.environ.get("V19_RISK_MODE", "conservative").strip().lower()

FATAL_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}
V14_MIN_TECH_SCORE = 50
V19_TIER1_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L", "KW_RES", "BOX_BREAK")
V19_VALID_POOLS = ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L", "KW_RES", "BOX_BREAK", "DRAGON", "COIL_PREP")
V19_MIN_TOTAL_SCORE = {
    "LOW_QI": 56,
    "TU_6L": 56,
    "DI_TO_QI": 56,
    "XI_4L": 56,
    "KW_RES": 58,
    "BOX_BREAK": 58,
    "DRAGON": 65,
    "COIL_PREP": 46,
}

SECTOR_ALIAS_GROUPS = [
    ("房地产", "房地产开发", "房地产服务"),
    ("白酒", "酿酒行业", "酿酒"),
    ("煤炭", "煤炭开采", "煤炭开采加工", "煤炭行业", "焦炭"),
    ("电池", "能源金属", "锂电池", "新能源"),
    ("元件", "电子元件", "消费电子", "光学光电子", "半导体", "电子"),
    ("电力", "电力行业", "公用事业", "电网设备"),
    ("银行", "国有大型银行", "股份制银行", "城商行"),
    ("工业金属", "小金属", "有色金属", "贵金属", "金属新材料"),
    ("通信设备", "通信服务", "通讯行业", "通信"),
    ("计算机设备", "计算机应用", "IT服务", "软件开发", "互联网服务"),
    ("文化传媒", "影视院线", "传媒", "游戏", "广告营销"),
    ("证券", "多元金融", "保险", "券商"),
    ("医疗服务", "医药商业", "化学制药", "生物制品", "中药", "医疗器械"),
    ("通用设备", "专用设备", "机械设备", "自动化设备", "工程机械"),
    ("汽车整车", "汽车零部件", "汽车服务", "交运设备"),
    ("化学制品", "化学原料", "农化制品", "塑料", "化工"),
    ("油气开采", "石油行业", "石油石化", "燃气"),
    ("军工", "航天航空", "国防军工", "船舶制造"),
]

INVALID_IND_SET = {"", "主板", "沪深主板", "深市主板", "沪市主板", "待识别", "未知", "精准宽基", "其他", "-", "--"}


def parse_lw_to_wan(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0))
    return num * 10000.0 if "亿" in s else num


def _clean_sec_name(s):
    return re.sub(r"[ⅠⅡ\s]", "", str(s or "")).replace("行业", "").strip()


def _match_sector_name(ind_name, sec_name):
    a = _clean_sec_name(ind_name)
    b = _clean_sec_name(sec_name)
    if len(a) < 2 or len(b) < 2:
        return False
    if a == b or (a in b) or (b in a):
        return True
    for grp in SECTOR_ALIAS_GROUPS:
        ha = any((_clean_sec_name(k) == a or _clean_sec_name(k) in a or a in _clean_sec_name(k)) for k in grp)
        hb = any((_clean_sec_name(k) == b or _clean_sec_name(k) in b or b in _clean_sec_name(k)) for k in grp)
        if ha and hb:
            return True
    return False


def calc_sh_macro_lines(idx_map, sh_close):
    """
    同时计算两套系统所需的上证宏观均线指标（各自独立使用，互不干扰）：
    - sh_ma20, sh_bull20
    - sh_ma60, sh_above60, sh_ma20_slope_pct, sh_ma60_safe (系统二 F01_VCP 原版定义：站稳MA60且MA20斜率>=-0.40%)
    """
    dates = sorted(idx_map.keys())
    closes = [float(idx_map[d][4]) for d in dates if float(idx_map[d][4] or 0) > 0]
    cur_c = float(sh_close or (closes[-1] if closes else 0.0))
    if len(closes) < 20:
        return {
            "sh_ma20": round(cur_c, 2),
            "sh_bull20": True,
            "sh_ma60": round(cur_c, 2),
            "sh_above60": True,
            "sh_ma20_slope_pct": 0.0,
            "sh_ma60_safe": True,
        }
    ma20_now = sum(closes[-20:]) / 20.0
    sh_bull20 = bool(cur_c >= ma20_now)
    if len(closes) >= 25:
        ma20_prev5 = sum(closes[-25:-5]) / 20.0
        ma20_slope = ((ma20_now - ma20_prev5) / ma20_prev5 * 100.0) if ma20_prev5 > 0 else 0.0
    elif len(closes) >= 21:
        ma20_prev1 = sum(closes[-21:-1]) / 20.0
        ma20_slope = ((ma20_now - ma20_prev1) / ma20_prev1 * 100.0) if ma20_prev1 > 0 else 0.0
    else:
        ma20_slope = 0.0

    if len(closes) >= 60:
        ma60_now = sum(closes[-60:]) / 60.0
        sh_above60 = bool(cur_c >= ma60_now)
    else:
        ma60_now = ma20_now
        sh_above60 = sh_bull20

    sh_ma60_safe = bool(sh_above60 and (ma20_slope >= -0.40))
    return {
        "sh_ma20": round(ma20_now, 2),
        "sh_bull20": sh_bull20,
        "sh_ma60": round(ma60_now, 2),
        "sh_above60": sh_above60,
        "sh_ma20_slope_pct": round(ma20_slope, 2),
        "sh_ma60_safe": sh_ma60_safe,
    }


def count_trade_days_between(d_old, d_new, idx_map):
    if not d_old or not d_new or d_old >= d_new:
        return 0
    if isinstance(idx_map, dict) and idx_map:
        cnt = sum(1 for d in idx_map.keys() if d_old < d <= d_new)
        if cnt > 0:
            return cnt
    try:
        gap = (datetime.date.fromisoformat(d_new[:10]) - datetime.date.fromisoformat(d_old[:10])).days
        return 1 if gap <= 4 else 2
    except Exception:
        return 2


def calc_hub_delta_py(code, real_industry, lw_hub, gain60=0.0, pos_250=50.0, pct=0.0):
    if not isinstance(lw_hub, dict):
        return 0, False
    delta = 0
    is_hot_nuke = False
    ind = str(real_industry or "").strip()
    top_list = lw_hub.get("top") if isinstance(lw_hub.get("top"), list) else []
    bot_list = lw_hub.get("bot") if isinstance(lw_hub.get("bot"), list) else []
    hot_list = lw_hub.get("hot") if isinstance(lw_hub.get("hot"), list) else []
    if ind:
        if any(isinstance(s, dict) and _match_sector_name(ind, s.get("n", "")) for s in top_list):
            delta += 5
        elif any(isinstance(s, dict) and _match_sector_name(ind, s.get("n", "")) for s in bot_list):
            delta -= 8
    c_str = str(code or "").strip()
    for item in hot_list:
        if not isinstance(item, dict) or str(item.get("c", "")).strip() != c_str:
            continue
        p_val = v98.to_float(item.get("p"), v98.to_float(pct, 0.0))
        nf_raw = item.get("nf")
        nf_val = v98.to_float(nf_raw, -1.0) if nf_raw is not None else -1.0
        g60 = v98.to_float(gain60, 0.0)
        p250 = v98.to_float(pos_250, 50.0)
        is_high = (g60 >= 30.0) or (p250 >= 65.0) or (p_val >= 7.0)
        if p_val <= -5.0:
            delta -= 10
            is_hot_nuke = True
        elif nf_val >= 70.0 and is_high:
            delta -= 5
        elif g60 < 38.0 and (nf_val < 0 or nf_val < 70.0):
            delta += 3
        break
    return delta, is_hot_nuke


def fetch_stock_profile_em(code: str, fallback_ind: str = ""):
    import requests
    c = str(code or "").strip()
    if not c:
        return None
    mkt = "SH" if c.startswith(("6", "9")) else "SZ"
    hdr = {"User-Agent": "Mozilla/5.0", "Referer": "https://emweb.securities.eastmoney.com/"}
    concepts = []
    ind_str = fallback_ind or ""
    main_biz = brief = org_name = province = ""
    highlights = []
    try:
        r1 = requests.get(
            f"https://emweb.securities.eastmoney.com/PC_HSF10/CoreConception/PageAjax?code={mkt}{c}",
            headers=hdr, timeout=4.5
        )
        if r1.ok:
            j1 = r1.json()
            for b in (j1.get("ssbk") or []):
                bn = str((b or {}).get("BOARD_NAME") or "").strip()
                if bn and bn not in concepts and not re.search(r"板块$|昨日|融资融券|深股通|沪股通|标准普尔|富时罗素|MSCI|转融券|机构重仓|百元股|中证500|沪深300", bn):
                    concepts.append(bn)
            for h in (j1.get("hxtc") or [])[:6]:
                mc = str((h or {}).get("MAINPOINT_CONTENT") or "").strip()
                kt = str((h or {}).get("KEYWORD") or (h or {}).get("KEY_CLASSIF") or "核心题材").strip()
                if mc:
                    highlights.append({"t": kt, "c": mc})
    except Exception:
        pass
    try:
        r2 = requests.get(
            f"https://emweb.securities.eastmoney.com/PC_HSF10/CompanySurvey/PageAjax?code={mkt}{c}",
            headers=hdr, timeout=4.5
        )
        if r2.ok:
            j2 = r2.json()
            jb = j2.get("jbzl") or {}
            if isinstance(jb, dict):
                org_name = str(jb.get("gsmc") or "").strip()
                province = str(jb.get("qy") or "").strip()
                sshy = str(jb.get("sshy") or "").strip()
                if sshy and not ind_str:
                    ind_str = sshy.split("-")[-1].strip()
                main_biz = str(jb.get("zyyw") or "").strip()
                brief = str(jb.get("gsjj") or "").strip()
    except Exception:
        pass
    if not (brief or main_biz or concepts or highlights):
        return None
    return {
        "ind": ind_str or "主板",
        "org_name": org_name,
        "province": province,
        "concepts": concepts[:18],
        "main_biz": main_biz,
        "brief": brief,
        "highlights": highlights,
    }


def load_pool():
    try:
        with open(POOL_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def save_pool(pool_list):
    with open(POOL_FILE, "w", encoding="utf-8") as f:
        json.dump(pool_list, f, ensure_ascii=False, indent=2)


def load_holdings_vault():
    if not os.path.exists(HOLDINGS_FILE):
        return {}
    try:
        with open(HOLDINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_holdings_vault(h_map):
    with open(HOLDINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(h_map, f, ensure_ascii=False, indent=2)


def is_valid_industry_py(ind: str) -> bool:
    s = str(ind or "").strip()
    return len(s) >= 2 and (s not in INVALID_IND_SET)


def fetch_em_industry_one(code: str) -> str:
    c = str(code or "").strip()
    if not c:
        return ""
    secid = f"{'1' if c.startswith(('6', '9')) else '0'}.{c}"
    url = f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}&fields=f57,f58,f127"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            obj = json.loads(resp.read().decode("utf-8", errors="ignore"))
        ind = str((obj.get("data") or {}).get("f127") or "").strip()
        return ind if is_valid_industry_py(ind) else ""
    except Exception:
        return ""


def fetch_em_industry_batch(codes) -> dict:
    clean = sorted({str(c or "").strip() for c in (codes or []) if str(c or "").strip()})
    if not clean:
        return {}
    out = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch_em_industry_one, c): c for c in clean}
        for fut in as_completed(futs):
            c = futs[fut]
            try:
                ind = fut.result()
                if is_valid_industry_py(ind):
                    out[c] = ind
            except Exception:
                pass
    return out


def fetch_em_sector_flow_top_bot():
    url = "https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=95&po=1&np=1&fltt=2&invt=2&fid=f62&fs=m:90+t:2&fields=f12,f14,f3,f62"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"})
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            obj = json.loads(resp.read().decode("utf-8", errors="ignore"))
        diff = (obj.get("data") or {}).get("diff") or []
        items = []
        for x in diff:
            nm = str(x.get("f14") or "").strip()
            if not nm:
                continue
            try:
                flow_yi = round(float(x.get("f62") or 0.0) / 1e8, 2)
                pct = round(float(x.get("f3") or 0.0), 2)
            except Exception:
                continue
            items.append({"n": nm, "f": flow_yi, "p": pct, "zt": 0})
        if not items:
            return [], []
        items.sort(key=lambda z: z["f"], reverse=True)
        top8 = [x for x in items[:8] if x["f"] > 0]
        bot5 = [x for x in sorted(items, key=lambda z: z["f"])[:5] if x["f"] < 0]
        return top8, bot5
    except Exception:
        return [], []


def calc_continuous_health_score_py(res: dict) -> int:
    if not isinstance(res, dict):
        return 0
    lights = int(res.get("lights") or 0)
    scr = res.get("scr")
    bs = res.get("bot_support")
    winner = res.get("winner")
    alpha_id = v98.to_float(res.get("alpha_id"), 0.0)
    vwap_hold = bool(res.get("vwap_hold", True))
    is_loss = bool(res.get("is_loss", False))
    has_risk = bool(res.get("has_fatal_risk", False))
    cur_px = v98.to_float(res.get("close"), 0.0)
    sc = min(max(lights, 0), 6) * 3.0
    ch = res.get("chart") if isinstance(res.get("chart"), dict) else {}
    life_arr = ch.get("life") if isinstance(ch.get("life"), list) else []
    brk_arr = ch.get("brk_line") if isinstance(ch.get("brk_line"), list) else []
    last_life = next((v98.to_float(v, 0.0) for v in reversed(life_arr) if v not in (None, "")), 0.0)
    last_brk = next((v98.to_float(v, 0.0) for v in reversed(brk_arr) if v not in (None, "")), 0.0)
    bbi = last_life if last_life > 0 else last_brk
    if bbi > 0 and cur_px > 0:
        if cur_px >= bbi * 0.998:
            sc += 10.0
        elif cur_px >= bbi * 0.975:
            sc += 5.0
    elif lights >= 4:
        sc += 6.0
    if scr is not None:
        sv = v98.to_float(scr, 25.0)
        sc += 11.0 if sv <= 12.0 else (8.0 if sv <= 15.0 else (4.0 if sv <= 20.0 else 0.0))
    else:
        sc += 4.0
    if bs is not None:
        bv = v98.to_float(bs, 0.0)
        sc += 8.0 if bv >= 30.0 else (5.0 if bv >= 15.0 else (2.0 if bv >= 8.0 else 0.0))
    if vwap_hold:
        sc += 4.0
    if alpha_id > 0:
        sc += min(alpha_id * 1.2, 5.0)
    if winner is not None:
        wv = v98.to_float(winner, 50.0)
        if 35.0 <= wv <= 88.0:
            sc += 4.0
    if is_loss:
        sc -= 6.0
    out = int(min(max(round(sc), 5), 62))
    return min(out, 22) if has_risk else out


def load_prev_state(trade_date: str):
    if not os.path.exists(DATA_OUT):
        return {}, "", None, None, {}, [], {}, {}
    try:
        with open(DATA_OUT, "r", encoding="utf-8") as f:
            prev = json.load(f)
        prev_br_hist = prev.get("breadth_history") if isinstance(prev.get("breadth_history"), list) else []
        prev_ind_map = {}
        prev_prof_map = {}
        for r in prev.get("rows", []):
            code = str(r.get("code", "")).strip()
            ind = str(r.get("real_industry") or "").strip()
            if code and ind:
                prev_ind_map[code] = ind
            prof = r.get("profile")
            if code and isinstance(prof, dict) and (prof.get("brief") or prof.get("concepts")):
                prev_prof_map[code] = prof
        prev_lw = {}
        lw_d = str(prev.get("lw_date") or prev.get("trade_date") or "").strip()
        if lw_d and lw_d >= trade_date:
            for r in prev.get("rows", []):
                code = str(r.get("code", "")).strip()
                mp = r.get("lw_mingpan")
                ap = r.get("lw_anpan")
                lw_ts = str(r.get("lw_ts") or "").strip()
                if code and (mp not in (None, "") or ap not in (None, "")):
                    prev_lw[code] = (mp, ap, lw_ts)
        prev_scan_ts = ""
        prev_breadth = None
        prev_td = str(prev.get("trade_date") or "").strip()
        if prev_td and prev_td >= trade_date:
            prev_scan_ts = str(prev.get("scan_ts") or "").strip()
            mb = prev.get("market_breadth")
            if isinstance(mb, dict) and mb.get("total"):
                prev_breadth = mb
        prev_lw_hub = None
        hub_obj = prev.get("lw_hub")
        if isinstance(hub_obj, dict):
            hub_d = str(hub_obj.get("d") or "").strip()
            if (hub_d and hub_d >= trade_date) or (not hub_d and lw_d and lw_d >= trade_date):
                has_hub_val = bool(
                    hub_obj.get("m") or hub_obj.get("z")
                    or (isinstance(hub_obj.get("us"), list) and hub_obj.get("us"))
                    or (isinstance(hub_obj.get("top"), list) and hub_obj.get("top"))
                    or (isinstance(hub_obj.get("bot"), list) and hub_obj.get("bot"))
                    or (isinstance(hub_obj.get("hot"), list) and hub_obj.get("hot"))
                )
                if has_hub_val:
                    prev_lw_hub = hub_obj
        prev_snap_map = {}
        for r in prev.get("rows", []):
            code = str(r.get("code", "")).strip()
            if not code:
                continue
            rk_v = int(v98.to_float(r.get("rank_score"), v98.to_float(r.get("focus_score"), 0)))
            mp_v, ap_v, lts_v = r.get("lw_mingpan"), r.get("lw_anpan"), str(r.get("lw_ts") or "").strip()
            if rk_v > 0 or mp_v not in (None, "") or ap_v not in (None, ""):
                prev_snap_map[code] = {
                    "rank_score": rk_v, "lw_mp": mp_v, "lw_ap": ap_v, "lw_ts": lts_v, "date": lw_d or prev_td,
                }
        return prev_lw, prev_scan_ts, prev_breadth, prev_lw_hub, prev_ind_map, prev_br_hist, prev_prof_map, prev_snap_map
    except Exception:
        return {}, "", None, None, {}, [], {}, {}


def pop_ocr_summary():
    if not os.path.exists(OCR_RESULT_FILE):
        return None
    try:
        with open(OCR_RESULT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        os.remove(OCR_RESULT_FILE)
        return data
    except Exception:
        return None


def pop_diag_req_codes():
    if not os.path.exists(DIAG_REQ_FILE):
        return []
    try:
        with open(DIAG_REQ_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        os.remove(DIAG_REQ_FILE)
        codes = data.get("codes") if isinstance(data, dict) else []
        return [str(c).strip() for c in (codes or []) if str(c).strip()]
    except Exception:
        return []


def normalize_pool_type(res):
    pt = str(res.get("pool_type") or res.get("pool") or "DIAG")
    return pt if pt in V19_VALID_POOLS else "DIAG"


def extract_hit_summary_py(s_obj, res):
    ln = int((res or {}).get("lights") or 0)
    pt = normalize_pool_type(res or {})
    red_tags = list((res or {}).get("bad_red_tags") or [])
    if s_obj is not None and s_obj.get("n", 0) >= 2:
        i = s_obj["n"] - 1
        ln = int(s_obj["lights"][i])
        qi_n = int(s_obj["qi_res_cnt"][i])
        di_n = int(s_obj["di_res_cnt"][i])
        prev_di_n = int(s_obj["di_res_cnt"][max(0, i - 5):i].max()) if i >= 1 else 0
        tu_n = int(s_obj["m_tu"][i]) + int(s_obj["zj_tu"][i]) + int(s_obj["rs_tu"][i])
        xi_n = int(s_obj["m_xi"][i]) + int(s_obj["zj_xi"][i]) + int(s_obj["rs_xi"][i])
        gong_n = int(s_obj["m_gong"][i]) + int(s_obj["zj_gong"][i]) + int(s_obj["rs_gong"][i])
        tui_n = int(s_obj["m_tui"][i]) + int(s_obj["zj_tui"][i]) + int(s_obj["rs_tui"][i])
        parts = []
        if pt == "TU_6L":
            parts.append(f"{tu_n}图6灯强突")
        elif pt == "XI_4L":
            parts.append("4灯2图吸")
        elif pt == "BOX_BREAK":
            parts.append("箱体倍阳")
        elif pt == "DRAGON":
            parts.append(f"{int((res or {}).get('hit_cnt') or 2)}图强板")
        elif pt == "COIL_PREP":
            parts.append("蓄势待点火")
        if qi_n >= 1:
            parts.append(f"{qi_n}个启动")
        if tu_n >= 1 and pt != "TU_6L":
            parts.append(f"{tu_n}个突破")
        if xi_n >= 1 and pt != "XI_4L":
            parts.append(f"{xi_n}个低吸")
        if gong_n >= 1:
            parts.append(f"{gong_n}个加速")
        if di_n >= 1:
            parts.append(f"{di_n}个底部")
        elif prev_di_n >= 2 and qi_n >= 1:
            parts.append("近5日底")
        if (not parts) and tui_n >= 1:
            parts.append(f"{tui_n}个推升")
        if red_tags and not parts:
            return f"⚠️红牌[{'/'.join(red_tags)}] · {ln}灯"
        if parts:
            txt = "+".join(parts[:2])
            if red_tags:
                txt += f"(⚠️{'/'.join(red_tags)})"
            return f"{txt} · {ln}灯亮"
    if red_tags:
        return f"⚠️红牌[{'/'.join(red_tags)}] · {ln}灯"
    if pt in ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L", "KW_RES", "DRAGON"):
        hw = str((res or {}).get("hit_word") or pt)
        hc = int((res or {}).get("hit_cnt") or 2)
        return f"{hc}图[{hw}] · {ln}灯亮"
    if pt == "BOX_BREAK":
        return f"箱体倍阳 · {ln}灯亮"
    if pt == "COIL_PREP":
        return f"蓄势待点火 · {ln}灯亮"
    return f"无SYS1信号 · {ln}灯亮"


def enrich_res_with_v14_tier1(res, tier1_hits):
    if not res or not tier1_hits:
        return res
    best = tier1_hits[0]
    pt = best["pool"]
    sc = int(best.get("score", res.get("focus_score") or 54))
    engs = list(res.get("matched_engines") or [])
    eng_scores = dict(res.get("engine_scores") or {})
    for h in tier1_hits:
        p = h["pool"]
        if p not in engs:
            engs.insert(0, p)
        eng_scores[p] = int(h["score"])
    c_px = float(res.get("close") or 0.0)
    dip_px = round(c_px * 0.995, 2) if c_px > 0 else float(best["buy_hi"])
    stop_v = round(dip_px * 0.955, 2)
    z_obj = dict(res.get("zones") or {})
    z_obj.update({
        "dip_px": dip_px, "dip_deep_px": round(c_px * 0.992, 2) if c_px > 0 else dip_px,
        "stop_line": stop_v, "buy_lo": round(max(stop_v * 1.012, dip_px * 0.997), 2),
        "buy_hi": round(max(dip_px * 1.003, dip_px), 2),
        "sell_lo": round(dip_px * 1.030, 2), "sell_hi": round(dip_px * 1.060, 2),
    })
    res["pool"] = pt
    res["pool_type"] = pt
    res["matched_engines"] = engs
    res["engine_scores"] = eng_scores
    res["focus_score"] = max(sc, int(res.get("focus_score") or 0))
    res["hit_word"] = best.get("hit_word", "箱体倍阳")
    res["hit_charts"] = best.get("reason") or res["hit_word"]
    res["v98_tag"] = f"观察[{res['hit_word']}]｜技分{res['focus_score']}"
    res["zones"] = z_obj
    res["price_xi"] = dip_px
    res["price_stop"] = stop_v
    res["tom_def"] = stop_v
    return res


def enrich_res_with_coil_prep(res, prep_hit):
    if not res or not prep_hit:
        return res
    trig = float(prep_hit["trigger_price"])
    floor = float(prep_hit["box_floor"])
    sc = int(prep_hit.get("score", 46))
    z_obj = dict(res.get("zones") or {})
    z_obj.update({
        "is_prep": True, "trigger_price": trig, "box_floor": floor, "dip_px": trig,
        "stop_line": floor, "buy_lo": round(trig * 0.996, 2), "buy_hi": trig,
        "sell_lo": round(trig * 1.035, 2), "sell_hi": round(trig * 1.060, 2),
    })
    res["pool"] = "COIL_PREP"
    res["pool_type"] = "COIL_PREP"
    res["matched_engines"] = ["COIL_PREP"]
    res["engine_scores"] = {"COIL_PREP": sc}
    res["focus_score"] = sc
    res["hit_word"] = "箱体蓄势"
    res["hit_charts"] = prep_hit.get("reason") or "箱体压紧蓄势"
    res["v98_tag"] = f"🔭 蓄势预备｜破{trig:.2f}点火"
    res["trigger_price"] = trig
    res["box_floor"] = floor
    res["zones"] = z_obj
    res["price_xi"] = trig
    res["price_bo"] = trig
    res["price_stop"] = floor
    res["tom_def"] = floor
    return res


def apply_t1_dip_watch_protection(res, item):
    """SYS1 专属 T+1 低吸守护（采用 V19.0 -0.5%~-0.8% 浅绿低吸，绝不影响 SYS2）"""
    sig_pool = str(item.get("signal_pool") or "")
    sig_close = v98.to_float(item.get("signal_close"), 0.0)
    sig_score = int(v98.to_float(item.get("signal_score"), 54))
    sig_date = str(item.get("signal_date") or "")
    sig_word = str(item.get("signal_word") or sig_pool)
    sig_reason = str(item.get("signal_reason") or sig_word)
    ref_c = sig_close if sig_close > 0 else float(res.get("close") or 0.0)
    dip_px = round(ref_c * 0.995, 2)
    dip_deep_px = round(ref_c * 0.992, 2)
    stop_v = round(dip_px * 0.955, 2)
    z_obj = dict(res.get("zones") or {})
    z_obj.update({
        "is_t1_watch": True, "sig_close": ref_c, "dip_px": dip_px, "dip_deep_px": dip_deep_px,
        "stop_line": stop_v, "buy_lo": round(max(stop_v * 1.008, dip_deep_px), 2),
        "buy_hi": round(max(dip_px * 1.003, dip_px), 2),
        "sell_lo": round(dip_px * 1.030, 2), "sell_hi": round(dip_px * 1.060, 2),
        "buy_timing": f"🎯 V19.0 T+1守护：昨收({ref_c:.2f})，09:45后回踩-0.5%~-0.8%({dip_deep_px:.2f}~{dip_px:.2f})拐头低吸",
        "sell_timing": "🎯卖7·T+5：-4.5%损/+3%卖半/余半保本冲+7%或T+5清 ｜ 👑卖10·T+5：+2.5%抬保本/+6%锁+5%/T+5清",
    })
    engs = list(res.get("matched_engines") or [])
    if sig_pool and sig_pool not in engs:
        engs.insert(0, sig_pool)
    res["pool"] = sig_pool
    res["pool_type"] = sig_pool
    res["is_t1_dip_watch"] = True
    res["signal_date"] = sig_date
    res["signal_close"] = ref_c
    res["signal_stop"] = stop_v
    res["matched_engines"] = engs
    res["focus_score"] = max(sig_score, int(res.get("focus_score") or 0))
    res["hit_word"] = sig_word
    res["hit_charts"] = f"T+1守护｜昨({sig_date[5:]}) {sig_reason}"
    res["v98_tag"] = f"🎯 T+1浅绿守护[{sig_word}]｜吸{dip_deep_px:.2f}~{dip_px:.2f}"
    res["zones"] = z_obj
    res["price_xi"] = dip_px
    res["price_xi_deep"] = dip_deep_px
    res["price_stop"] = stop_v
    res["tom_def"] = stop_v
    return res


def run_sys2_on_df(df, q, sh_macro):
    """原汁原味调用 v19_two_cond_module.eval_v19_two_conditions，绝不改动其内部参数与判断逻辑"""
    if (not USE_SYS2) or (sys2_mod is None) or df is None or len(df) < 130:
        return []
    try:
        hits = sys2_mod.eval_v19_two_conditions(
            df,
            float_mv=float(q.get("float_mv") or 0.0),
            capital=float(q.get("capital") or 0.0),
            sh_bull20=bool(sh_macro.get("sh_bull20", True)),
            sh_ma60_safe=bool(sh_macro.get("sh_ma60_safe", True)),
        )
        return hits if isinstance(hits, list) else []
    except Exception:
        return []


def _append_live_quote_to_df(df, q):
    if df is None or df.empty or not q:
        return df
    qd = q.get("date")
    if not qd:
        return df
    live_row = {
        "date": qd, "open": q["open"], "high": q["high"], "low": q["low"],
        "close": q["close"], "vol": q["vol"], "amount": q["amount"],
        "turn_hist": q["turnover"] if q.get("turnover", 0) > 0 else float("nan"),
    }
    if df["date"].iloc[-1] == qd:
        for k, v in live_row.items():
            df.iloc[-1, df.columns.get_loc(k)] = v
    elif qd > df["date"].iloc[-1]:
        df = v98.pd.concat([df, v98.pd.DataFrame([live_row])], ignore_index=True)
    return df


# ==================== V19.0 双引擎并驾齐驱全主板扫描（一次拉取，双核独立运行） ====================
def run_dual_system_screener(idx_map, stock_to_hy, is_live_intraday, from_open, use_flags, sh_macro):
    use_box, use_gap, use_dragon, use_kw, use_prep = use_flags
    if is_live_intraday and from_open <= 0:
        print("9:25-9:29集合竞价期跳过全主板扫描，保留原池。", flush=True)
        return [], [], {"auction_skip": True, "market_breadth": None, "scan_ts": ""}

    ratio = v98.expected_vol_ratio(from_open) if is_live_intraday else 1.0
    is_early = is_live_intraday and (0 < from_open < 30)
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            if res:
                quotes.update(res)

    market_breadth = v98.calc_market_breadth(quotes)
    min_amt_sys1 = 60000000.0 if use_prep else 80000000.0
    candidates = []  # (q, sys1_pre_ok, sys2_pre_ok)

    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        # 严格遵守全市场硬约束：仅沪深主板 60xxxx/00xxxx，严禁 ST/退
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        code_s = str(q.get("code") or "").strip()
        if not (code_s.startswith("60") or code_s.startswith("00")):
            continue
        if q["close"] <= 0 or q["prev_close"] <= 0:
            continue

        mv = float(q.get("float_mv") or 0.0)
        pct_v = (q["close"] - q["prev_close"]) / q["prev_close"] * 100.0
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        est_turn = (q["turnover"] / ratio) if (is_live_intraday and q["turnover"] > 0) else q["turnover"]

        # 系统一初筛（原汁原味保持 V19.0 规则）
        s1_ok = False
        if USE_SYS1 and (not q.get("is_loss")) and (15.0 <= mv <= 500.0) and q["close"] >= 2.5 and pct_v >= -4.0:
            blown_zt = q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and (not is_zt_now)
            turn_ok = is_zt_now or (q["turnover"] <= 0) or (
                est_turn >= 1.2 and ((not is_early and est_turn < 20.0) or (is_early and q["turnover"] < 12.0))
            )
            if (not blown_zt) and (is_zt_now or est_amt >= min_amt_sys1) and turn_ok:
                s1_ok = True

        # 系统二初筛（严格忠于 v19_two_cond_module.py：股价>=4元、日额>=3000万、首板涨停或涨幅>=2.8%）
        s2_ok = False
        if USE_SYS2 and (sys2_mod is not None) and q["close"] >= 4.0 and est_amt >= 30000000.0:
            if is_zt_now or (2.8 <= pct_v <= 8.5):
                s2_ok = True

        if s1_ok or s2_ok:
            candidates.append((q, s1_ok, s2_ok))

    print(
        f"V19.0 双引擎并发扫描 | 广度:{market_breadth['label']}(涨{market_breadth['up_ratio']}%) | 共享拉取精算:{len(candidates)}只 (SYS1={sum(1 for x in candidates if x[1])} / SYS2={sum(1 for x in candidates if x[2])})",
        flush=True,
    )

    pick_kw_flags = (
        v98.env_flag("PICK_3_ACTIVE", True),
        v98.env_flag("PICK_2_ACTIVE", True),
        False,
        False,
    )

    def _quick_dual_eval(tup):
        q, s1_ok, s2_ok = tup
        # 一次拉取 180 根日K（同时满足 SYS1>=65 与 SYS2>=130），绝不重复拉取！
        df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=180, qfq=True)
        if df.empty or len(df) < 65:
            return None
        df = _append_live_quote_to_df(df, q)

        # --- 1) 独立运行系统一 (SYS1 · V19.0四核) ---
        s1_hit = None
        if s1_ok:
            mv = float(q.get("float_mv") or 50.0)
            peer_name, peer_map = v98.get_peer_benchmark(mv)
            s = v98.compute_v10_series(
                df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
                capital=q["capital"], is_valid_mb=True, is_live_intraday=is_live_intraday,
                from_open=from_open, has_real_amount=has_real_amt, chip_lookback=len(df),
            )
            i = s["n"] - 1
            is_loss = bool(q.get("is_loss", False))
            is_low_val = bool(q.get("is_low_val", False))
            t1_hits = []
            if use_box and v13 is not None:
                rb = v13.eval_box_break(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
                if rb.get("passed") and int(rb.get("score", 0)) >= V14_MIN_TECH_SCORE:
                    t1_hits.append(rb)
            kw_pool = None
            kw_score = 0.0
            if use_kw:
                rk = v98.eval_engine_keyword(s, i, pick_kw_flags, is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth, mv=mv)
                if rk.get("passed") and int(rk.get("score", 0)) >= V14_MIN_TECH_SCORE:
                    kw_pool = rk["pool"]
                    kw_score = float(rk.get("v156_score") or rk["score"])
            drg_pool = None
            drg_score = 0.0
            if use_dragon:
                rd = v98.eval_engine_dragon(s, i, is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth, mv=mv)
                if rd.get("passed") and int(rd.get("score", 0)) >= 54:
                    drg_pool = "DRAGON"
                    drg_score = float(rd["score"])
            if kw_pool is not None:
                s1_hit = (q, kw_pool, kw_score, t1_hits, None)
            elif t1_hits:
                s1_hit = (q, t1_hits[0]["pool"], float(max(int(h["score"]) for h in t1_hits)), t1_hits, None)
            elif drg_pool is not None:
                s1_hit = (q, drg_pool, drg_score, [], None)
            elif use_prep and v13 is not None:
                rp = v13.eval_coil_prep(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
                if rp.get("passed"):
                    s1_hit = (q, "COIL_PREP", float(rp["score"]), [], rp)

        # --- 2) 独立运行系统二 (SYS2 · v19_two_cond_module 原版无改) ---
        s2_hits = run_sys2_on_df(df, q, sh_macro) if s2_ok else []

        if (s1_hit is None) and (not s2_hits):
            return None
        return (q, s1_hit, s2_hits)

    s1_raw_hits = []
    s2_raw_hits = []  # (q, cond_id, score, hits_list)
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(_quick_dual_eval, item) for item in candidates]
        for fut in as_completed(futs):
            res = fut.result()
            if res is None:
                continue
            q, s1_h, s2_h_list = res
            if s1_h is not None:
                s1_raw_hits.append(s1_h)
            if s2_h_list:
                best_s2 = max(s2_h_list, key=lambda x: float(x.get("score") or 0.0))
                s2_raw_hits.append((q, best_s2["cond_id"], float(best_s2.get("score") or 0.0), s2_h_list))

    # --- 系统一独立配额筛选 ---
    s1_quotas = [("LOW_QI", 6), ("TU_6L", 6), ("DI_TO_QI", 6), ("XI_4L", 5), ("KW_RES", 4), ("BOX_BREAK", 3), ("DRAGON", 3), ("COIL_PREP", 5)]
    picked_s1_tuples = []
    seen_s1 = set()
    s1_counts = {}
    for p_key, lim in s1_quotas:
        sub = [x for x in s1_raw_hits if x[1] == p_key]
        sub.sort(key=lambda x: x[2], reverse=True)
        c_n = 0
        for item in sub:
            code = str(item[0]["code"]).strip()
            if code in seen_s1:
                continue
            seen_s1.add(code)
            picked_s1_tuples.append(item)
            c_n += 1
            if c_n >= lim:
                break
        s1_counts[p_key] = c_n

    # --- 系统二独立配额筛选（绝不与系统一争抢配额） ---
    s2_quotas = [("COND_F05_LOCK", 8), ("COND_F01_VCP", 8)]
    picked_s2_tuples = []
    seen_s2 = set()
    s2_counts = {}
    for cid, lim in s2_quotas:
        sub = [x for x in s2_raw_hits if x[1] == cid]
        sub.sort(key=lambda x: x[2], reverse=True)
        c_n = 0
        for item in sub:
            code = str(item[0]["code"]).strip()
            if code in seen_s2:
                continue
            seen_s2.add(code)
            picked_s2_tuples.append(item)
            c_n += 1
            if c_n >= lim:
                break
        s2_counts[cid] = c_n

    # --- 为两套系统命中的所有股票统一构建完整四联图（去重只算一次！） ---
    s1_by_code = {str(t[0]["code"]).strip(): t for t in picked_s1_tuples}
    s2_by_code = {str(t[0]["code"]).strip(): t for t in picked_s2_tuples}
    all_picked_codes = sorted(set(s1_by_code.keys()) | set(s2_by_code.keys()))

    def _build_full_dual(code):
        q = s1_by_code[code][0] if code in s1_by_code else s2_by_code[code][0]
        res, s_obj = v98.analyze_stock_v98(
            q, idx_map, stock_to_hy, is_live_intraday, from_open,
            True, pick_kw_flags, market_breadth, (True, True, False, False), return_series=True
        )
        if not res:
            return None
        if s_obj is not None and isinstance(res.get("chart"), dict) and v13 is not None:
            res["lifecycle_stage"] = v13.attach_lifecycle_marks_to_chart(
                res["chart"], s_obj, mv=float(q.get("float_mv") or 50.0),
                is_loss=bool(q.get("is_loss")), is_low_val=bool(q.get("is_low_val")),
            )
        if code in s1_by_code:
            _, _, _, t1_hits, prep_hit = s1_by_code[code]
            if t1_hits and normalize_pool_type(res) not in ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L", "KW_RES"):
                res = enrich_res_with_v14_tier1(res, t1_hits)
            elif prep_hit:
                res = enrich_res_with_coil_prep(res, prep_hit)
        res["hit_summary"] = extract_hit_summary_py(s_obj, res)
        if code in s2_by_code:
            res["_screen_sys2_hits"] = s2_by_code[code][3]
        return res

    full_s1_picked = []
    full_s2_picked = []
    if all_picked_codes:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for res in ex.map(_build_full_dual, all_picked_codes):
                if not res:
                    continue
                c = str(res["code"]).strip()
                if c in s1_by_code:
                    full_s1_picked.append(res)
                if c in s2_by_code:
                    full_s2_picked.append((res, s2_by_code[c][3]))

    print(
        f"✅ 双引擎独立选股完成 | SYS1[低灯启 {s1_counts.get('LOW_QI', 0)} / 6灯突 {s1_counts.get('TU_6L', 0)} / 底→启 {s1_counts.get('DI_TO_QI', 0)} / 4灯吸 {s1_counts.get('XI_4L', 0)}] ｜ SYS2[F05首板 {s2_counts.get('COND_F05_LOCK', 0)} / F01_VCP {s2_counts.get('COND_F01_VCP', 0)}]",
        flush=True,
    )
    return full_s1_picked, full_s2_picked, {
        "market_breadth": market_breadth,
        "scan_ts": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def merge_dual_screener_into_pool(pool, s1_items, s2_pairs, trade_date, idx_map, clear_old_auto=False):
    """
    物理隔离合并进 stock_pool.json：
    - 严禁自动删票（除非用户显式勾选 clear_old_auto）
    - SYS1 写自己的 signal_pool / signal_date / signal_close
    - SYS2 写自己的 sys2_hits / sys2_signal_date / sys2_signal_close
    - 两套元数据互不覆盖、绝不打架！
    """
    if clear_old_auto:
        kept = []
        for x in pool:
            is_prot = (x.get("source") in ("manual", "smart")) or (x.get("group") == "一键智选") or (v98.to_float(x.get("hold_cost"), 0.0) > 0)
            is_s1_t1 = (str(x.get("signal_pool") or "") in V19_TIER1_POOLS and count_trade_days_between(str(x.get("signal_date") or ""), trade_date, idx_map) == 1)
            is_s2_t1 = (bool(x.get("sys2_hits")) and count_trade_days_between(str(x.get("sys2_signal_date") or ""), trade_date, idx_map) == 1)
            if is_prot or is_s1_t1 or is_s2_t1:
                kept.append(x)
        pool = kept

    by_code = {str(x.get("code", "")).strip(): x for x in pool}
    new_add = []
    grp_map = {
        "LOW_QI": "V19·SS级低灯启",
        "TU_6L": "V19·S级6灯强突",
        "DI_TO_QI": "V19·S级底→启",
        "XI_4L": "V19·A级4灯吸",
        "KW_RES": "V19·暗盘观察",
        "BOX_BREAK": "V19·箱体观察",
        "DRAGON": "V19·低位龙头",
        "COIL_PREP": "V19·蓄势预备",
    }

    # 1) 写入 SYS1 命中
    for s in s1_items:
        code = str(s["code"]).strip()
        pt = normalize_pool_type(s)
        grp = grp_map.get(pt, "V19·SYS1")
        t1_meta = {}
        if pt in V19_TIER1_POOLS:
            t1_meta = {
                "signal_pool": pt,
                "signal_date": trade_date,
                "signal_close": s.get("close"),
                "signal_score": s.get("focus_score"),
                "signal_stop": s.get("price_stop"),
                "signal_word": s.get("hit_word", ""),
                "signal_reason": s.get("hit_charts", ""),
            }
        if code in by_code:
            item = by_code[code]
            if item.get("added_date") != trade_date:
                item["hit_times"] = int(item.get("hit_times", 1)) + 1
                item["added_date"] = trade_date
            item["v98_tag"] = s.get("v98_tag", "")
            item["def_price"] = s.get("price_stop") or s.get("tom_def")
            item["res_price"] = s.get("price_sell") or s.get("tom_res")
            if t1_meta:
                already_t1_today = (
                    str(item.get("signal_pool") or "") in V19_TIER1_POOLS
                    and count_trade_days_between(str(item.get("signal_date") or ""), trade_date, idx_map) == 1
                )
                if not already_t1_today:
                    item.update(t1_meta)
            if item.get("source") not in ("manual", "smart") and item.get("group") != "一键智选":
                item["group"] = grp
        else:
            entry = {
                "code": code, "name": s["name"], "group": grp, "source": "auto",
                "added_date": trade_date, "hit_times": 1,
                "v98_tag": s.get("v98_tag", ""),
                "def_price": s.get("price_stop") or s.get("tom_def"),
                "res_price": s.get("price_sell") or s.get("tom_res"),
                **t1_meta,
            }
            new_add.append(entry)
            by_code[code] = entry

    # 2) 独立写入 SYS2 命中（完全不覆盖 SYS1 字段！）
    for res, hits_list in s2_pairs:
        code = str(res["code"]).strip()
        cond_ids = [h["cond_id"] for h in hits_list]
        best_h = max(hits_list, key=lambda x: float(x.get("score") or 0.0))
        s2_grp = "SYS2·锁筹首板" if best_h["cond_id"] == "COND_F05_LOCK" else "SYS2·底部VCP"
        s2_meta = {
            "sys2_hits": hits_list,
            "sys2_cond_ids": cond_ids,
            "sys2_signal_date": trade_date,
            "sys2_signal_close": best_h.get("close") or res.get("close"),
            "sys2_score": best_h.get("score"),
        }
        if code in by_code:
            item = by_code[code]
            already_s2_t1 = (
                bool(item.get("sys2_hits"))
                and count_trade_days_between(str(item.get("sys2_signal_date") or ""), trade_date, idx_map) == 1
            )
            if not already_s2_t1:
                item.update(s2_meta)
        else:
            entry = {
                "code": code, "name": res["name"], "group": s2_grp, "source": "auto_sys2",
                "added_date": trade_date, "hit_times": 1,
                "v98_tag": f"SYS2·{best_h['cond_name']}",
                "def_price": best_h.get("stop_px"),
                "res_price": res.get("tom_res"),
                **s2_meta,
            }
            new_add.append(entry)
            by_code[code] = entry

    merged = new_add + pool
    save_pool(merged)
    return merged


def calc_v19_signal_py(pt, focus_sc, mp_w, ap_w, raw_amt_wan, has_risk, is_manual, is_holding, g3_gate, market_breadth, dip_px, dip_deep_px, hit_word, is_quasi=False, vwap_hold=True, time_phase="AFTER_HOURS", is_t1_watch=False, trig_px=0.0, box_floor=0.0, cur_px=0.0, is_loss=False):
    keep_pfx = "💼 持仓守护" if is_holding else "📌 自选保留"
    if has_risk:
        return (f"{keep_pfx}·风控预警", "触发硬排雷，立刻看红止损", True, 0) if is_manual else ("❌ 踢出·风控排雷", "触发硬排雷淘汰", False, 0)
    if pt not in V19_VALID_POOLS:
        return (f"{keep_pfx}·区间体检", "非SYS1主战形态", True, 0) if is_manual else ("⚪ SYS1未命中", "仅体检或由SYS2独立选出", True, 0)
    if pt == "COIL_PREP":
        if is_loss or (box_floor > 0 and cur_px > 0 and cur_px < box_floor):
            return (f"{keep_pfx}·破箱底", "跌破箱底红线", True, 0) if is_manual else ("❌ 踢出·破箱底淘汰", f"跌破箱底{box_floor:.2f}移出预备池", False, 0)
        return (f"🔭 蓄势待点火(≥{trig_px:.2f})", f"单列观察·不进精选｜放量破箱顶{trig_px:.2f}晋升", True, 0)
    if (not is_manual) and focus_sc < V14_MIN_TECH_SCORE:
        return ("❌ 踢出·技分不足50", f"技术分{focus_sc}<50分", False, 0)

    g3_ok = bool((g3_gate or {}).get("g3_ok", True))
    br_ok = bool((g3_gate or {}).get("breadth_ok", True))
    wk_ok = bool((g3_gate or {}).get("weekday_ok", True))
    if (not is_manual) and (not g3_ok):
        return ("🚫 G3季线红锁·空仓", "上证/中证1000未满足G3季线总闸，SYS1禁开新仓", True, 0)
    if (not is_manual) and (not br_ok):
        return ("🚫 非满血绿灯·锁买区", "全主板广度/MA3未站45%，SYS1禁开新仓", True, 0)
    if (not is_manual) and (not wk_ok):
        return ("🚫 周五禁开新仓", "6年实测周五胜率骤降18.6%，SYS1下周一再买", True, 0)

    has_lw = (mp_w is not None) or (ap_w is not None)
    mp = float(mp_w or 0.0) if has_lw else 0.0
    ap = float(ap_w or 0.0) if has_lw else 0.0
    tot = mp + ap
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    lw_trap = has_lw and mp > 0 and ap < 0
    lw_res = has_lw and mp > 0 and ap > 0 and tot >= 150.0 and ((not has_amt) or tot_pct >= 1.2)
    lw_xi = has_lw and ap > 0 and mp <= 0 and ap >= 150.0 and ap >= abs(mp) * 0.65 and ((not has_amt) or ap_pct >= 1.2)

    if pt in V19_TIER1_POOLS:
        nm_map = {
            "LOW_QI": "👑 SS级低灯启",
            "TU_6L": "🚀 S级6灯强突",
            "DI_TO_QI": "🔥 S级底→启",
            "XI_4L": "💧 A级4灯吸",
            "KW_RES": f"⚡ 观察[{hit_word or '共振'}]",
            "BOX_BREAK": "📦 箱体观察",
        }
        nm = nm_map.get(pt, pt)
        if lw_trap:
            return (f"{keep_pfx}·防诱多", "老王明拉暗砸", True, 0) if is_manual else ("❌ 踢出·王牌诱多", "老王明拉暗砸淘汰", False, 0)
        outflow_gate = 3.0 if is_t1_watch else 1.8
        if has_lw and tot < 0 and has_amt and abs(tot_pct) >= outflow_gate:
            return (f"{keep_pfx}·主力出逃", f"老王大额流出({tot_pct:.1f}%)", True, 0) if is_manual else ("❌ 踢出·主力出逃", f"老王大额净流出({tot_pct:.1f}%)", False, 0)
        pos = v98.get_v19_position_pct(pt, mode=V19_RISK_MODE, hit_word=hit_word)
        lw_txt = "老王双入" if lw_res else ("老王暗吸" if lw_xi else ("资金平稳" if has_lw else "待验老王"))
        if is_t1_watch:
            if cur_px > 0 and cur_px <= dip_px * 1.003:
                return (f"🏆 {nm}·T+1浅绿吸({pos}%)", f"[V19 T+1触发] 已回踩-0.5%~-0.8%({dip_deep_px:.2f}~{dip_px:.2f})｜{lw_txt}", True, pos)
            return (f"🎯 {nm}·T+1盯浅绿({dip_px:.2f})", f"[V19 T+1守护] 09:45后等回踩{dip_deep_px:.2f}~{dip_px:.2f}拐头吸｜{lw_txt}", True, pos)
        return (f"🏆 {nm}·明日浅绿吸({pos}%)", f"[V19四核] {lw_txt}｜明日09:45后踩{dip_deep_px:.2f}~{dip_px:.2f}低吸，对称T+5", True, pos)

    if not has_lw:
        return (f"⏳ 待老王验资·{hit_word or pt}", f"技术分{focus_sc}过线，待老王终审", True, 0)
    if lw_trap:
        return (f"{keep_pfx}·防诱多", "老王明拉暗砸", True, 0) if is_manual else ("❌ 踢出·诱多出货", "老王明拉暗砸淘汰", False, 0)
    if pt == "DRAGON":
        if lw_res or (lw_xi and not is_quasi):
            return ("🚀 低位龙头·观察跟(15%)", f"老王真金确认｜回踩{dip_px:.2f}轻试", True, 15)
        return (f"{keep_pfx}·龙资偏弱", "资金不足", True, 0) if is_manual else ("❌ 踢出·龙资不足", "龙头资金未达标", False, 0)
    return (f"{keep_pfx}·观察", "待复核", True, 0)


def is_buyable_action(row) -> bool:
    if row.get("pool_type") == "COIL_PREP":
        return False
    s = str(row.get("signal") or "")
    if any(k in s for k in ("🔭", "🚫", "🟡", "🟠", "⏳", "❌", "⚠️", "🚨", "🛑", "📌", "💼", "⚪")):
        return False
    return any(k in s for k in ("🏆", "🎯", "🔥", "✅", "⚡", "🚀"))


def tier_group_py(row) -> int:
    s = str(row.get("signal") or "")
    if is_buyable_action(row):
        return 7 if row.get("pool_type") in v98.V19_CORE_POOLS else 6
    if row.get("sys2_active"):
        return 6
    if "🟠" in s:
        return 5
    if ("📌" in s) or ("💼" in s):
        return 2
    if any(k in s for k in ("🔭", "⏳", "⚠️", "🔔", "🚨", "🚫")):
        return 3
    return 1


def render_outputs(state_obj, charts_map):
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(DATA_OUT, "w", encoding="utf-8") as f:
        json.dump(state_obj, f, ensure_ascii=False, indent=2)
    with open(CHARTS_OUT, "w", encoding="utf-8") as f:
        json.dump(charts_map, f, ensure_ascii=False)
    if not os.path.exists(TEMPLATE_FILE):
        print(f"⚠️ 未找到 {TEMPLATE_FILE}，已更新 {DATA_OUT} 与 {CHARTS_OUT}", flush=True)
        return
    with open(TEMPLATE_FILE, "r", encoding="utf-8") as tf:
        html_tpl = tf.read()
    data_str = json.dumps(state_obj, ensure_ascii=False).replace("</", "<\/")
    page = (
        html_tpl
        .replace("__REPO_FULL_NAME__", GITHUB_REPO)
        .replace("__INITIAL_DATA_JSON__", data_str)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已静默生成 V19.0 双引擎并驾齐驱看板 {HTML_OUT}、{DATA_OUT} 与 {CHARTS_OUT}", flush=True)


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")
    now_full_ts = now_bj.strftime("%Y-%m-%d %H:%M:%S")
    from_open = v98.calc_from_open(now_bj)
    ocr_info = pop_ocr_summary()
    diag_req_codes = pop_diag_req_codes()

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return
    trade_date = idx_info["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过定时执行。", flush=True)
        return

    sh_macro = calc_sh_macro_lines(idx_map, idx_info["close"])
    sh_ma20, sh_bull20 = sh_macro["sh_ma20"], sh_macro["sh_bull20"]
    is_live_intraday = (trade_date == today_str) and (0 <= from_open < 240)
    time_phase = v98.get_time_phase(is_live_intraday, from_open)
    vol_ratio = v98.expected_vol_ratio(from_open) if is_live_intraday else 1.0
    env_txt = "破20线空仓" if (not sh_bull20) else ("冰点" if idx_info["freeze"] else ("分化" if idx_info["diverge"] else "暖盘"))

    prev_lw, scan_ts, market_breadth, prev_lw_hub, prev_ind_map, prev_br_hist, prev_prof_map, prev_snap_map = load_prev_state(trade_date)
    use_flags = (
        v98.env_flag("USE_BOX", True),
        v98.env_flag("USE_GAP", False),
        v98.env_flag("USE_DRAGON", True),
        v98.env_flag("USE_KEYWORD", True),
        v98.env_flag("USE_PREP", True),
    )

    pool = load_pool()
    # 独立持仓保险箱三重兜底
    holdings_vault = load_holdings_vault()
    vault_dirty = False
    if not holdings_vault and os.path.exists(DATA_OUT):
        try:
            with open(DATA_OUT, "r", encoding="utf-8") as _f:
                _prev_d = json.load(_f)
            for _r in (_prev_d.get("rows") or []):
                _hc = v98.to_float(_r.get("hold_cost"), 0.0)
                _c = str(_r.get("code") or "").strip()
                if _c and _hc > 0:
                    holdings_vault[_c] = {
                        "code": _c, "name": str(_r.get("name") or _c),
                        "hold_cost": round(_hc, 3),
                        "hold_peak": round(v98.to_float(_r.get("hold_peak"), _hc), 3),
                        "hold_dd_pct": round(v98.to_float(_r.get("hold_dd_pct"), 3.5), 1),
                        "hold_half_sell_px": (round(v98.to_float(_r.get("hold_half_sell_px"), 0.0), 3) or None),
                        "hold_date": str(_r.get("hold_date") or trade_date),
                    }
                    vault_dirty = True
        except Exception:
            pass
    pool_by_c = {str(x.get("code") or "").strip(): x for x in pool if isinstance(x, dict) and x.get("code")}
    for _c, _x in pool_by_c.items():
        _hc = v98.to_float(_x.get("hold_cost"), 0.0)
        if _hc > 0 and _c not in holdings_vault:
            holdings_vault[_c] = {
                "code": _c, "name": str(_x.get("name") or _c),
                "hold_cost": round(_hc, 3),
                "hold_peak": round(v98.to_float(_x.get("hold_peak"), _hc), 3),
                "hold_dd_pct": round(v98.to_float(_x.get("hold_dd_pct"), 3.5), 1),
                "hold_half_sell_px": (round(v98.to_float(_x.get("hold_half_sell_px"), 0.0), 3) or None),
                "hold_date": str(_x.get("hold_date") or trade_date),
            }
            vault_dirty = True
    pool_recovered = False
    for _c, _hv in holdings_vault.items():
        _hc = v98.to_float(_hv.get("hold_cost"), 0.0)
        if _hc <= 0:
            continue
        if _c in pool_by_c:
            _it = pool_by_c[_c]
            if v98.to_float(_it.get("hold_cost"), 0.0) <= 0:
                _it["hold_cost"] = round(_hc, 3)
                _it["hold_peak"] = round(v98.to_float(_hv.get("hold_peak"), _hc), 3)
                _it["hold_dd_pct"] = round(v98.to_float(_hv.get("hold_dd_pct"), 3.5), 1)
                if v98.to_float(_hv.get("hold_half_sell_px"), 0.0) > 0:
                    _it["hold_half_sell_px"] = round(v98.to_float(_hv.get("hold_half_sell_px"), 0.0), 3)
                _it["hold_date"] = str(_hv.get("hold_date") or trade_date)
                pool_recovered = True
        else:
            _new_it = {
                "code": _c, "name": str(_hv.get("name") or _c), "group": "手动自选", "source": "manual",
                "added_date": str(_hv.get("hold_date") or trade_date),
                "hold_cost": round(_hc, 3), "hold_peak": round(v98.to_float(_hv.get("hold_peak"), _hc), 3),
                "hold_dd_pct": round(v98.to_float(_hv.get("hold_dd_pct"), 3.5), 1),
                "hold_half_sell_px": (round(v98.to_float(_hv.get("hold_half_sell_px"), 0.0), 3) or None),
                "hold_date": str(_hv.get("hold_date") or trade_date),
            }
            pool.insert(0, _new_it)
            pool_by_c[_c] = _new_it
            pool_recovered = True
    if pool_recovered:
        save_pool(pool)
    if vault_dirty:
        save_holdings_vault(holdings_vault)

    precomputed = {}
    precomputed_s2 = {}
    do_screen = (RUN_MODE == "screen_and_watch") or (EVENT_NAME == "schedule")
    if do_screen or (not diag_req_codes and not ocr_info):
        stock_to_hy = v98.fetch_em_industry_maps()
    else:
        stock_to_hy = {}
    recent_trade_dates = sorted(idx_map.keys())[-15:]

    if do_screen:
        s1_picked, s2_picked_pairs, stat = run_dual_system_screener(
            idx_map, stock_to_hy, is_live_intraday, from_open, use_flags=use_flags, sh_macro=sh_macro
        )
        if stat.get("market_breadth"):
            market_breadth = stat["market_breadth"]
        if stat.get("scan_ts"):
            scan_ts = stat["scan_ts"]
        if not stat.get("auction_skip"):
            for s in s1_picked:
                precomputed[s["code"]] = s
            for res_s2, hits_s2 in s2_picked_pairs:
                precomputed.setdefault(res_s2["code"], res_s2)
                precomputed_s2[res_s2["code"]] = hits_s2
            pool = merge_dual_screener_into_pool(pool, s1_picked, s2_picked_pairs, trade_date, idx_map, clear_old_auto=CLEAR_OLD_AUTO)
    elif (not diag_req_codes) and (not ocr_info):
        try:
            live_mb = v98.fetch_fast_market_breadth()
            if isinstance(live_mb, dict) and live_mb.get("total", 0) >= 300:
                market_breadth = live_mb
                print(f"V19.0 极速广度同步：{live_mb['label']}(涨{live_mb['up_ratio']}%)", flush=True)
        except Exception as _mb_err:
            print(f"极速广度同步跳过：{_mb_err}", flush=True)

    # 维护 5 日广度历史并计算 MA3 广度
    br_hist = [x for x in (prev_br_hist or []) if isinstance(x, dict) and x.get("date") and x.get("up_ratio") is not None]
    if isinstance(market_breadth, dict) and market_breadth.get("up_ratio") is not None:
        up_now = float(market_breadth["up_ratio"])
        br_hist = [x for x in br_hist if x["date"] != trade_date]
        br_hist.append({"date": trade_date, "up_ratio": up_now})
        br_hist = sorted(br_hist, key=lambda x: x["date"])[-5:]
        recent3 = [float(x["up_ratio"]) for x in br_hist[-3:]]
        ma3_val = round(sum(recent3) / len(recent3), 1) if recent3 else up_now
        market_breadth["ma3_up_ratio"] = ma3_val
        market_breadth["ma3_ok"] = bool(ma3_val >= 45.0)
        if sh_bull20:
            env_txt = "冰点" if market_breadth.get("is_freeze") else ("分化" if market_breadth.get("is_diverge") else "暖盘")

    # 计算 SYS1 专属 G3 季线宏观总闸（SYS2 独立使用 sh_macro，互不干涉）
    g3_gate = v98.check_g3_macro_gate(idx_info=idx_info, market_breadth=market_breadth, now_bj=now_bj)

    last_ocr_codes = []
    if ocr_info:
        raw_ocr_blob = json.dumps(ocr_info, ensure_ascii=False)
        for c6 in re.findall(r"(?<!\d)(?:60|00)\d{4}(?!\d)", raw_ocr_blob):
            if c6 not in last_ocr_codes:
                last_ocr_codes.append(c6)
        if last_ocr_codes:
            ocr_pool_dirty = False
            for x in pool:
                xc = str(x.get("code") or "").strip()
                if xc in last_ocr_codes and x.get("group") != "手动自选" and v98.to_float(x.get("hold_cost"), 0.0) <= 0:
                    x["source"] = "smart"
                    x["group"] = "一键智选"
                    ocr_pool_dirty = True
            if ocr_pool_dirty:
                save_pool(pool)

    if not pool:
        render_outputs({
            "version": "V19.0_DUAL_TRACK", "update_time": now_str, "trade_date": trade_date, "tech_date": trade_date, "tech_ts": now_full_ts,
            "scan_ts": scan_ts, "lw_date": trade_date, "lw_hub": prev_lw_hub, "time_phase": time_phase,
            "vol_ratio": round(float(vol_ratio), 4), "sh_close": f"{idx_info['close']:.2f}",
            "sh_pct": f"{idx_info['pct']:+.2f}", "sh_ma20": sh_ma20, "sh_bull20": sh_bull20,
            "g3_gate": g3_gate, "sys2_gate": sh_macro, "v19_modes": v98.V19_MODE_PROFILES,
            "env": env_txt, "market_breadth": market_breadth, "breadth_history": br_hist, "recent_trade_dates": recent_trade_dates,
            "data_src": idx_info["src"], "hy_cover": "0/0", "lw_status": "空池", "sys1_count": 0, "sys2_count": 0, "both_count": 0, "rows": [],
        }, {})
        return

    fast_target_codes = set()
    if not do_screen:
        if diag_req_codes:
            fast_target_codes.update(diag_req_codes)
        elif last_ocr_codes:
            fast_target_codes.update(last_ocr_codes)

    miss_ind_codes = [
        str(x.get("code") or "").strip()
        for x in pool
        if not is_valid_industry_py(prev_ind_map.get(str(x.get("code") or "").strip(), "") or str(x.get("real_industry") or ""))
    ]
    if miss_ind_codes and (not v98.is_em_disabled()):
        fetched_inds = fetch_em_industry_batch(miss_ind_codes)
        if fetched_inds:
            prev_ind_map.update(fetched_inds)
            for x in pool:
                c_i = str(x.get("code") or "").strip()
                if c_i in fetched_inds:
                    x["real_industry"] = fetched_inds[c_i]
    if (not v98.is_em_disabled()) and not (isinstance(prev_lw_hub, dict) and prev_lw_hub.get("top") and prev_lw_hub.get("bot")):
        em_top8, em_bot5 = fetch_em_sector_flow_top_bot()
        if em_top8 or em_bot5:
            prev_lw_hub = dict(prev_lw_hub) if isinstance(prev_lw_hub, dict) else {"d": trade_date, "ts": now_full_ts}
            prev_lw_hub.setdefault("top", em_top8)
            prev_lw_hub.setdefault("bot", em_bot5)
            prev_lw_hub["d"] = trade_date
            prev_lw_hub["ts"] = prev_lw_hub.get("ts") or now_full_ts

    _t1_lock_dirty = False
    for x in pool:
        c_x = str(x.get("code") or "").strip()
        if str(x.get("signal_pool") or "") in V19_TIER1_POOLS and count_trade_days_between(str(x.get("signal_date") or ""), trade_date, idx_map) == 1:
            if not x.get("signal_rank_score") and c_x in prev_snap_map:
                sn = prev_snap_map[c_x]
                x["signal_rank_score"] = sn.get("rank_score") or x.get("signal_score") or 0
                if sn.get("lw_mp") not in (None, ""):
                    x["signal_lw_mp"] = sn.get("lw_mp")
                if sn.get("lw_ap") not in (None, ""):
                    x["signal_lw_ap"] = sn.get("lw_ap")
                if sn.get("lw_ts"):
                    x["signal_lw_ts"] = sn.get("lw_ts")
                _t1_lock_dirty = True
    if _t1_lock_dirty:
        save_pool(pool)

    prev_rows_by_code = {}
    prev_charts_map = {}
    use_fast_incremental = False
    if fast_target_codes and os.path.exists(DATA_OUT) and os.path.exists(CHARTS_OUT):
        try:
            with open(DATA_OUT, "r", encoding="utf-8") as f:
                _pd = json.load(f)
            if str(_pd.get("tech_date") or _pd.get("trade_date") or "") == trade_date:
                for _pr in (_pd.get("rows") or []):
                    _pc = str(_pr.get("code") or "").strip()
                    if _pc:
                        prev_rows_by_code[_pc] = _pr
                with open(CHARTS_OUT, "r", encoding="utf-8") as fc:
                    _cm = json.load(fc)
                if isinstance(_cm, dict):
                    prev_charts_map = _cm
                if prev_rows_by_code:
                    use_fast_incremental = True
        except Exception:
            use_fast_incremental = False

    if use_fast_incremental:
        fetch_codes = sorted({str(item["code"]).strip() for item in pool if (str(item["code"]).strip() in fast_target_codes) or (str(item["code"]).strip() not in prev_rows_by_code)})
        qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in fetch_codes]) if fetch_codes else {}
    else:
        symbols = [v98.code_to_symbol(item["code"]) for item in pool]
        qt_map = v98.fetch_qt_batch(symbols)

    need_calc = []
    for item in pool:
        code = str(item["code"]).strip()
        if use_fast_incremental and (code not in fast_target_codes) and (code in prev_rows_by_code):
            continue
        if code not in precomputed:
            q = qt_map.get(v98.code_to_symbol(code))
            if q:
                need_calc.append((q, item))

    if need_calc:
        print(f"使用 V19.0 双引擎同步刷新池内 {len(need_calc)} 只股票四联图与双系统状态...", flush=True)
        pick_kw_flags = (True, True, False, False)

        def _calc_pool_one(pair):
            q, item = pair
            # 一次拉取 280 根日K，同时喂给 SYS1 和 SYS2（绝不重复拉取！）
            df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=280, qfq=True)
            if df.empty or len(df) < 60:
                return None, []
            df = _append_live_quote_to_df(df, q)

            # 1) 系统一评估
            res, s_obj = v98.analyze_stock_v98(
                q, idx_map, stock_to_hy, is_live_intraday, from_open,
                True, pick_kw_flags, market_breadth, (True, True, False, False), return_series=True,
                df_override=df, has_real_amount_override=has_real_amt,
            )
            # 2) 系统二评估（原汁原味）
            s2_hits_live = run_sys2_on_df(df, q, sh_macro)

            if not res:
                return None, s2_hits_live
            mv_q = float(q.get("float_mv") or 50.0)
            is_l_q = bool(q.get("is_loss", False))
            is_lv_q = bool(q.get("is_low_val", False))
            t1_hits, prep_hit = [], None
            if s_obj is not None and v13 is not None:
                if isinstance(res.get("chart"), dict):
                    res["lifecycle_stage"] = v13.attach_lifecycle_marks_to_chart(
                        res["chart"], s_obj, mv=mv_q, is_loss=is_l_q, is_low_val=is_lv_q
                    )
                i_last = s_obj["n"] - 1
                rb = v13.eval_box_break(s_obj, i_last, mv=mv_q, is_loss=is_l_q, is_low_val=is_lv_q)
                if rb.get("passed") and int(rb.get("score", 0)) >= V14_MIN_TECH_SCORE:
                    t1_hits.append(rb)
                rp = v13.eval_coil_prep(s_obj, i_last, mv=mv_q, is_loss=is_l_q, is_low_val=is_lv_q)
                if rp.get("passed"):
                    prep_hit = rp

            sig_pool = str(item.get("signal_pool") or "")
            sig_date = str(item.get("signal_date") or "")
            if sig_pool in V19_TIER1_POOLS and count_trade_days_between(sig_date, trade_date, idx_map) == 1:
                res = apply_t1_dip_watch_protection(res, item)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
                return res, s2_hits_live
            if t1_hits and normalize_pool_type(res) not in ("LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L", "KW_RES"):
                res = enrich_res_with_v14_tier1(res, t1_hits)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
                return res, s2_hits_live
            if prep_hit and normalize_pool_type(res) == "DIAG":
                res = enrich_res_with_coil_prep(res, prep_hit)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
                return res, s2_hits_live
            res["hit_summary"] = extract_hit_summary_py(s_obj, res)
            return res, s2_hits_live

        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_calc_pool_one, pair) for pair in need_calc]
            for fut in as_completed(futs):
                res, s2_h = fut.result()
                if res:
                    precomputed[res["code"]] = res
                    if s2_h:
                        precomputed_s2[res["code"]] = s2_h

    rows = []
    charts_map = {}
    lw_kept = peer_ok_cnt = 0
    sys1_cnt = sys2_cnt = both_cnt = 0
    pool_dirty = False
    data_src_label = idx_info["src"]

    for item in pool:
        code = str(item["code"]).strip()
        if use_fast_incremental and (code not in fast_target_codes) and (code in prev_rows_by_code):
            cached_r = dict(prev_rows_by_code[code])
            if cached_r.get("lw_mingpan") is not None or cached_r.get("lw_anpan") is not None:
                lw_kept += 1
            if cached_r.get("hy_ok"):
                peer_ok_cnt += 1
            if cached_r.get("sys1_active"):
                sys1_cnt += 1
            if cached_r.get("sys2_active"):
                sys2_cnt += 1
            if cached_r.get("sys1_active") and cached_r.get("sys2_active"):
                both_cnt += 1
            rows.append(cached_r)
            if code in prev_charts_map:
                charts_map[code] = prev_charts_map[code]
            continue

        sym = v98.code_to_symbol(code)
        rt = qt_map.get(sym)
        res = precomputed.get(code)
        if not rt and not res:
            continue

        # 清理 SYS1 超过 T+1 的过期标记（不影响 SYS2，且绝不删票）
        if item.get("signal_pool") and count_trade_days_between(str(item.get("signal_date") or ""), trade_date, idx_map) >= 2:
            for k in ("signal_pool", "signal_date", "signal_close", "signal_score", "signal_stop", "signal_word", "signal_reason", "signal_rank_score", "signal_lw_mp", "signal_lw_ap", "signal_lw_ts"):
                item.pop(k, None)
            pool_dirty = True

        # 独立维护 SYS2 当日/T+1 状态（完全独立于 SYS1！）
        s2_live_hits = precomputed_s2.get(code) or []
        s2_saved_hits = item.get("sys2_hits") if isinstance(item.get("sys2_hits"), list) else []
        s2_sig_date = str(item.get("sys2_signal_date") or "").strip()
        s2_gap = count_trade_days_between(s2_sig_date, trade_date, idx_map) if s2_sig_date else 99
        s2_t1_watch = bool(s2_saved_hits and s2_gap == 1)
        if s2_live_hits:
            s2_active_hits = s2_live_hits
            if not s2_t1_watch:
                item["sys2_hits"] = s2_live_hits
                item["sys2_cond_ids"] = [h["cond_id"] for h in s2_live_hits]
                item["sys2_signal_date"] = trade_date
                item["sys2_signal_close"] = s2_live_hits[0].get("close")
                s2_sig_date = trade_date
                pool_dirty = True
        elif s2_t1_watch:
            s2_active_hits = s2_saved_hits
        else:
            s2_active_hits = []
            # 超过 T+1 仅清理活跃期标记，绝不删除股票本身
            if s2_saved_hits and s2_gap >= 2:
                # 保留历史记录在 sys2_last_hits 供回看
                item["sys2_last_hits"] = s2_saved_hits
                item.pop("sys2_hits", None)
                pool_dirty = True

        hold_cost = v98.to_float(item.get("hold_cost"), 0.0)
        hold_cost_val = round(hold_cost, 3) if hold_cost > 0 else None
        hold_dd_val = hold_peak_val = None
        _raw_half = v98.to_float(item.get("hold_half_sell_px"), 0.0)
        hold_half_val = round(_raw_half, 3) if _raw_half > 0 else None
        hold_date_val = str(item.get("hold_date") or "").strip() or None
        if hold_cost_val is not None:
            raw_dd = v98.to_float(item.get("hold_dd_pct"), 3.5)
            hold_dd_val = round(min(max(raw_dd, 1.0), 15.0), 1)
            prev_peak = v98.to_float(item.get("hold_peak"), hold_cost_val)
            cur_px_h = (rt["close"] if rt else (res["close"] if res else hold_cost_val)) or hold_cost_val
            cur_hi_h = (rt["high"] if rt else cur_px_h) or cur_px_h
            bought_earlier = bool(hold_date_val and trade_date and hold_date_val < trade_date)
            cand_peak = max(hold_cost_val, prev_peak, cur_px_h, cur_hi_h if bought_earlier else cur_px_h)
            hold_peak_val = round(cand_peak, 3)
            if hold_peak_val > prev_peak + 1e-4 or item.get("hold_peak") is None:
                item["hold_peak"] = hold_peak_val
                item["hold_dd_pct"] = hold_dd_val
                if not hold_date_val:
                    item["hold_date"] = trade_date
                    hold_date_val = trade_date
                pool_dirty = True

        is_holding = hold_cost_val is not None
        is_smart = (item.get("source") == "smart") or (item.get("group") == "一键智选")
        is_manual = (item.get("source") == "manual") or is_smart or is_holding
        row_source_val = "smart" if is_smart else ("manual" if is_manual else str(item.get("source") or "auto"))

        lw_mp, lw_ap, lw_ts = prev_lw.get(code, (None, None, ""))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
        mp_w, ap_w = parse_lw_to_wan(lw_mp), parse_lw_to_wan(lw_ap)
        real_ind = prev_ind_map.get(code, "") or str(item.get("real_industry") or "").strip()
        day_open_val = round(rt["open"], 2) if (rt and rt.get("open")) else None
        day_high_val = round(rt["high"], 2) if (rt and rt.get("high")) else (res.get("close") if res else None)
        day_low_val = round(rt["low"], 2) if (rt and rt.get("low")) else None

        if res:
            data_src_label = res.get("data_src", data_src_label)
            if res.get("hy_ok"):
                peer_ok_cnt += 1
            if "chart" in res:
                charts_map[code] = res["chart"]
            pt = normalize_pool_type(res)
            is_t1_watch = bool(res.get("is_t1_dip_watch", False))
            sc = int(res.get("status_code") or 0)
            has_risk = bool(res.get("has_fatal_risk", sc in FATAL_RISK_CODES))
            hit_word = res.get("hit_word", "")
            hit_cnt = int(res.get("hit_cnt") or 0)
            lights = int(res.get("lights") or 0)
            raw_amt_wan = res.get("raw_amt_wan") if res.get("raw_amt_wan") is not None else res.get("amt_wan")
            vwap_hold = bool(res.get("vwap_hold", True))
            r_phase = res.get("time_phase") or time_phase
            r_ratio = float(res.get("vol_ratio") or vol_ratio)
            raw_focus_sc = int(res.get("focus_score") or 0)
            health_sc = calc_continuous_health_score_py(res)
            focus_sc = raw_focus_sc if pt == "COIL_PREP" else (min(raw_focus_sc or health_sc, 25) if has_risk else max(raw_focus_sc, health_sc))
            is_loss = bool(res.get("is_loss", False))
            is_quasi_dragon = bool(res.get("is_quasi_dragon", False))
            r_tech_date = res.get("tech_date") or trade_date
            r_tech_ts = res.get("tech_ts") or now_full_ts
            r_tech_close = res.get("tech_close") if res.get("tech_close") is not None else res.get("close")
            z_obj = dict(res.get("zones") or {})
            sig_c = float(res.get("signal_close") or r_tech_close or res.get("close") or 0.0)
            dip_px = float(z_obj.get("dip_px") or round(sig_c * 0.995, 2))
            dip_deep_px = float(z_obj.get("dip_deep_px") or round(sig_c * 0.992, 2))
            z_obj["dip_px"] = dip_px
            z_obj["dip_deep_px"] = dip_deep_px
            trig_px = float(res.get("trigger_price") or z_obj.get("trigger_price") or 0.0)
            box_floor = float(res.get("box_floor") or z_obj.get("box_floor") or 0.0)
            cur_px = float(res.get("close") or 0.0)

            sig, sig_tip, lw_keep, final_pos = calc_v19_signal_py(
                pt, focus_sc, mp_w, ap_w, raw_amt_wan, has_risk, is_manual, is_holding,
                g3_gate, market_breadth, dip_px, dip_deep_px, hit_word, is_quasi=is_quasi_dragon,
                vwap_hold=vwap_hold, time_phase=r_phase, is_t1_watch=is_t1_watch,
                trig_px=trig_px, box_floor=box_floor, cur_px=cur_px, is_loss=is_loss,
            )
            base_rank_sc = 0 if pt == "COIL_PREP" else v98.calc_final_rank_score(focus_sc, mp_w, ap_w, raw_amt_wan, pool_type=pt)
            hub_delta, is_hot_nuke = calc_hub_delta_py(
                code, real_ind if is_valid_industry_py(real_ind) else "", prev_lw_hub,
                gain60=res.get("gain60"), pos_250=res.get("pos_250"), pct=res.get("pct"),
            )
            rank_sc = 0 if pt == "COIL_PREP" else int(min(max(base_rank_sc + hub_delta, 0), 100))

            sys1_active = bool(pt in v98.V19_CORE_POOLS)
            sys2_active = bool(len(s2_active_hits) > 0)
            systems = []
            if sys1_active:
                systems.append("SYS1")
                sys1_cnt += 1
            if sys2_active:
                systems.append("SYS2")
                sys2_cnt += 1
            if sys1_active and sys2_active:
                both_cnt += 1
            if not systems:
                systems = ["MANUAL" if is_manual else "WATCH"]

            # 若仅 SYS2 命中而 SYS1 未命中，在兼容列展示 SYS2 原生结论，同时保持 sys1 字段干净无污染
            if sys2_active and (not sys1_active) and (not is_holding):
                b2 = max(s2_active_hits, key=lambda x: float(x.get("score") or 0.0))
                gate_txt = "✅大盘闸开" if b2.get("gate_ok") else "🚫大盘闸关"
                sig = f"🔷 SYS2·{b2['cond_name']} ({gate_txt})"
                sig_tip = f"[SYS2独立运行·原版参数] 买：{b2.get('buy_range')} ｜ 损：{b2.get('stop_px')} ｜ 卖：{b2.get('tp_hint')}"

            hold_td_val = count_trade_days_between(hold_date_val, trade_date, idx_map) if (is_holding and hold_date_val) else 0
            rows.append({
                "code": code, "name": res["name"], "group": item.get("group", "观察"),
                "source": row_source_val, "real_industry": real_ind,
                "systems": systems, "sys1_active": sys1_active, "sys2_active": sys2_active,
                "sys2_hits": s2_active_hits, "sys2_t1_watch": s2_t1_watch,
                "sys2_signal_date": s2_sig_date, "sys2_signal_close": item.get("sys2_signal_close"),
                "hold_cost": hold_cost_val, "hold_peak": hold_peak_val, "hold_dd_pct": hold_dd_val,
                "hold_half_sell_px": hold_half_val, "hold_date": hold_date_val,
                "hold_time": str(item.get("hold_time") or ""), "hold_trade_days": hold_td_val,
                "board_cnt": int(res.get("board_cnt") or 0), "vol_ratio5": res.get("vol_ratio5"),
                "added_date": item.get("added_date", trade_date), "tech_date": r_tech_date,
                "tech_ts": r_tech_ts, "tech_close": r_tech_close,
                "is_t1_dip_watch": is_t1_watch, "signal_date": res.get("signal_date") or item.get("signal_date") or "",
                "signal_close": res.get("signal_close") or item.get("signal_close"),
                "signal_stop": res.get("signal_stop") or item.get("signal_stop"),
                "signal_rank_score": item.get("signal_rank_score"),
                "signal_lw_mp": item.get("signal_lw_mp"), "signal_lw_ap": item.get("signal_lw_ap"),
                "health_score": health_sc, "trigger_price": trig_px if trig_px > 0 else None,
                "box_floor": box_floor if box_floor > 0 else None,
                "day_open": day_open_val, "day_high": day_high_val, "day_low": day_low_val,
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": pt, "v17_tier": res.get("v17_tier", "NONE"),
                "matched_engines": res.get("matched_engines") or ([pt] if pt != "DIAG" else []),
                "engine_scores": res.get("engine_scores") or {}, "v98_tag": res.get("v98_tag", ""),
                "hit_cnt": hit_cnt, "hit_word": hit_word, "hit_summary": res.get("hit_summary", ""),
                "hit_charts": res.get("hit_charts", "单票全检"),
                "hy_name": res.get("hy_name", "精准宽基"), "peer_name": res.get("peer_name", "精准宽基"),
                "hy_ok": bool(res.get("hy_ok", False)), "hy_is_proxy": False,
                "is_zt": bool(res.get("is_zt", False)), "is_quasi_dragon": is_quasi_dragon, "is_loss": is_loss,
                "is_low_val": bool(res.get("is_low_val", False)), "pe_ttm": res.get("pe_ttm"), "pb": res.get("pb"),
                "safety_grade": res.get("safety_grade", "中安全垫"), "lifecycle_stage": res.get("lifecycle_stage", ""),
                "data_src": res.get("data_src", data_src_label),
                "time_phase": r_phase, "vol_ratio": r_ratio, "vwap": res.get("vwap"), "live_vwap": res.get("vwap"),
                "vwap_hold": vwap_hold, "need_calc": False, "focus_score": focus_sc,
                "v156_score": res.get("v156_score") or 0.0,
                "min_tech_score": int(res.get("min_tech_score") or V14_MIN_TECH_SCORE),
                "min_total_score": int(V19_MIN_TOTAL_SCORE.get(pt, 58)),
                "rank_score": rank_sc, "hub_nuke": is_hot_nuke, "buy_rank": 0, "dragon_rank": 0,
                "mv": res.get("mv"), "price": cur_px, "change_pct": res.get("pct"), "hsl": res.get("turn"),
                "raw_amt_wan": raw_amt_wan, "amt_wan": raw_amt_wan, "winner": res.get("winner"), "scr": res.get("scr"),
                "bot_support": res.get("bot_support"), "lights": lights, "rr": res.get("rr"),
                "hard_res": res.get("hard_res", z_obj.get("hard_res")),
                "res_is_hard": bool(res.get("res_is_hard", z_obj.get("res_is_hard", False))),
                "hard_dist_pct": res.get("hard_dist_pct", z_obj.get("hard_dist_pct")),
                "alpha_id": res.get("alpha_id"), "down_res": res.get("down_res"),
                "beta20": res.get("beta20"), "down_beta20": res.get("down_beta20"),
                "pos_250": res.get("pos_250"), "ma_glue": res.get("ma_glue"), "cost_ratio": res.get("cost_ratio"),
                "box_amp20": res.get("box_amp20"), "box_pos20": res.get("box_pos20"),
                "vcr": res.get("vcr"), "er10": res.get("er10"), "vcp_coil": bool(res.get("vcp_coil", False)),
                "vcp_tight": bool(res.get("vcp_tight", False)), "vol_dry": bool(res.get("vol_dry", False)),
                "alpha_hy": res.get("alpha_hy"), "rs_pan": res.get("rs_pan"), "rs_hy": res.get("rs_hy"),
                "gain60": res.get("gain60"), "status_code": sc,
                "pos_pct": int(res.get("pos_pct") or 0),
                "pos_pct_conservative": int(res.get("pos_pct_conservative") or 0),
                "pos_pct_aggressive": int(res.get("pos_pct_aggressive") or 0),
                "rec_sell_mode_pair": res.get("rec_sell_mode_pair", "SELL7_T5"),
                "final_pos": final_pos, "zones": z_obj,
                "why_pick": res.get("why_pick", ""), "core_risk": res.get("core_risk", ""),
                "price_xi": dip_px, "price_xi_deep": dip_deep_px,
                "price_bo": res.get("price_bo"), "price_sell": res.get("price_sell"), "price_stop": res.get("price_stop"),
                "today_res": res.get("today_res"), "tom_def": res.get("tom_def"),
                "def_label": res.get("def_label", "V19防针损(-4.5%)"),
                "tom_res": res.get("tom_res"), "tom_res_name": res.get("tom_res_name", "压"),
                "c1_cmd": res.get("c1_cmd", "-"), "c2_top": res.get("c2_top", "-"), "c2_bot": res.get("c2_bot", "-"),
                "c3_top": res.get("c3_top", "-"), "c3_bot": res.get("c3_bot", "-"),
                "c4_top": res.get("c4_top", "-"), "c4_bot": res.get("c4_bot", "-"),
                "has_fatal_risk": has_risk, "bad_red_tags": res.get("bad_red_tags") or [],
                "bad_red_reasons": res.get("bad_red_reasons") or [],
                "bad_yellow_tags": res.get("bad_yellow_tags") or [],
                "blocked_reason": res.get("blocked_reason", ""),
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap,
                "lw_total": (round(float(mp_w or 0.0) + float(ap_w or 0.0), 2) if (mp_w is not None or ap_w is not None) else None),
                "lw_ts": lw_ts, "signal": sig, "signal_tip": sig_tip, "lw_keep": lw_keep,
            })

    if pool_dirty:
        save_pool(pool)

    vault_sync_dirty = False
    for r in rows:
        c_h = str(r.get("code") or "").strip()
        if r.get("hold_cost") and c_h in holdings_vault:
            new_pk = v98.to_float(r.get("hold_peak"), 0.0)
            if new_pk > v98.to_float(holdings_vault[c_h].get("hold_peak"), 0.0) + 1e-4:
                holdings_vault[c_h]["hold_peak"] = round(new_pk, 3)
                vault_sync_dirty = True
    if vault_sync_dirty:
        save_holdings_vault(holdings_vault)

    eng_bonus_map = {"LOW_QI": 15, "TU_6L": 12, "DI_TO_QI": 12, "XI_4L": 9, "KW_RES": 6, "BOX_BREAK": 5, "DRAGON": 4, "COIL_PREP": 0}
    rows.sort(
        key=lambda r: (
            tier_group_py(r),
            (r.get("rank_score") or 0) + float(r.get("v156_score") or 0.0) * 0.25 + eng_bonus_map.get(r.get("pool_type"), 0),
            int(r.get("focus_score") or 0),
        ),
        reverse=True,
    )

    miss_prof_codes = []
    for r in rows:
        c = str(r.get("code") or "").strip()
        if not r.get("profile") and c in prev_prof_map:
            r["profile"] = prev_prof_map[c]
            if not r.get("real_industry") and prev_prof_map[c].get("ind"):
                r["real_industry"] = prev_prof_map[c]["ind"]
        if not r.get("profile"):
            miss_prof_codes.append((c, str(r.get("real_industry") or "")))
    if miss_prof_codes and (not v98.is_em_disabled()):
        fetched_profs = {}
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(fetch_stock_profile_em, c, ind): c for c, ind in miss_prof_codes[:20]}
            for fut in as_completed(futs):
                c = futs[fut]
                try:
                    p_res = fut.result()
                    if p_res:
                        fetched_profs[c] = p_res
                except Exception:
                    pass
        for r in rows:
            c = str(r.get("code") or "").strip()
            if c in fetched_profs:
                r["profile"] = fetched_profs[c]

    recent_consec_losses = 0
    if os.path.exists(LEDGER_FILE):
        try:
            with open(LEDGER_FILE, "r", encoding="utf-8") as _lf:
                _ld = json.load(_lf)
            if isinstance(_ld, list):
                for _tr in _ld:
                    if v98.to_float(_tr.get("net_pct"), 0.0) <= 0:
                        recent_consec_losses += 1
                    else:
                        break
        except Exception:
            pass

    state_obj = {
        "version": "V19.0_DUAL_TRACK",
        "update_time": now_str,
        "recent_consec_losses": recent_consec_losses,
        "trade_date": trade_date,
        "tech_date": trade_date,
        "tech_ts": now_full_ts,
        "scan_ts": scan_ts,
        "lw_date": trade_date,
        "lw_hub": prev_lw_hub,
        "time_phase": time_phase,
        "vol_ratio": round(float(vol_ratio), 4),
        "sh_close": f"{idx_info['close']:.2f}",
        "sh_pct": f"{idx_info['pct']:+.2f}",
        "sh_ma20": sh_ma20,
        "sh_bull20": sh_bull20,
        "g3_gate": g3_gate,
        "sys2_gate": sh_macro,
        "v19_modes": v98.V19_MODE_PROFILES,
        "default_risk_mode": V19_RISK_MODE,
        "env": env_txt,
        "market_breadth": market_breadth,
        "breadth_history": br_hist,
        "recent_trade_dates": recent_trade_dates,
        "data_src": data_src_label,
        "hy_cover": f"{peer_ok_cnt}/{len(rows)}",
        "lw_status": f"老王 {lw_kept}/{len(rows)}" if lw_kept > 0 else "待抓老王",
        "sys1_count": sys1_cnt,
        "sys2_count": sys2_cnt,
        "both_count": both_cnt,
        "last_ocr_codes": last_ocr_codes,
        "rows": rows,
    }
    render_outputs(state_obj, charts_map)


if __name__ == "__main__":
    main()