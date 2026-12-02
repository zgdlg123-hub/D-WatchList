import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
import core_v98 as v98
import v13_engines as v13
DATA_FILE = "docs/data.json"
FORWARD_POOL_FILE = "forward_pool.json"
HTML_OUT = "docs/forward.html"
FEE_PCT = float(os.environ.get("BT_FEE_PCT", "0.20") or 0.20)
MAX_NEW_PER_DAY = int(os.environ.get("FWD_MAX_NEW", "25") or 25)
ENABLE_FULL_SCAN = v98.env_flag("FWD_FULL_SCAN", True)
POS_ANN_RE = re.compile(r"预增|扭亏|大幅增长|中标|重大合同|回购|增持|战略合作")
NEG_ANN_RE = re.compile(r"减持|立案|警示|预亏|问询|解禁|质押|退市|违约|处罚|违规|冻结|诉讼|亏损")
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
def classify_lw_tag(mp_val, ap_val):
    mp = parse_lw_to_wan(mp_val)
    ap = parse_lw_to_wan(ap_val)
    if mp is None and ap is None:
        return "待老王/纯技术"
    m = float(mp or 0.0)
    a = float(ap or 0.0)
    if m > 0 and a > 0:
        return "明暗双入"
    if a > 0 and m <= 0:
        return "明砸暗吸"
    if m > 0 and a < 0:
        return "明拉暗砸(诱多)"
    return "双线净流出"
def _clean_sec(s):
    return re.sub(r"[ⅠⅡ\s]", "", str(s or "")).replace("行业", "").strip()
def match_sector(ind_name, sec_name):
    a, b = _clean_sec(ind_name), _clean_sec(sec_name)
    if len(a) < 2 or len(b) < 2:
        return False
    if a == b or (a in b) or (b in a):
        return True
    for grp in SECTOR_ALIAS_GROUPS:
        ha = any((_clean_sec(k) == a or _clean_sec(k) in a or a in _clean_sec(k)) for k in grp)
        hb = any((_clean_sec(k) == b or _clean_sec(k) in b or b in _clean_sec(k)) for k in grp)
        if ha and hb:
            return True
    return False
def fetch_em_ann_signal(code, trade_date):
    """免费扫描近15天东财公告（正面催化 +5分 / 负面雷 -12分，海外受限时静默降级）"""
    url = "https://np-anotice-stock.eastmoney.com/api/security/ann"
    params = {
        "sr": -1, "page_size": 8, "page_index": 1,
        "ann_type": "A", "stock_list": str(code).strip(), "f_node": 0, "s_node": 0,
    }
    try:
        r = v98.get_session().get(url, params=params, timeout=3.5).json()
        items = ((r.get("data") or {}).get("list")) or []
    except Exception:
        return {"type": "中性", "kw": "", "title": "", "delta": 0}
    neg_hit = None
    pos_hit = None
    for it in items:
        title = str(it.get("title") or it.get("title_ch") or "").strip()
        dt = str(it.get("notice_date") or it.get("display_time") or "")[:10]
        if trade_date and dt and len(dt) == 10:
            try:
                d_gap = (
                    v98.datetime.date.fromisoformat(trade_date)
                    - v98.datetime.date.fromisoformat(dt)
                ).days
                if d_gap > 15:
                    continue
            except Exception:
                pass
        m_neg = NEG_ANN_RE.search(title)
        if m_neg and neg_hit is None:
            neg_hit = {"type": "💣公告雷", "kw": m_neg.group(0), "title": title[:40], "delta": -12}
        m_pos = POS_ANN_RE.search(title)
        if m_pos and pos_hit is None:
            pos_hit = {"type": "🌟正面催化", "kw": m_pos.group(0), "title": title[:40], "delta": 5}
    if neg_hit:
        return neg_hit
    if pos_hit:
        return pos_hit
    return {"type": "中性", "kw": "", "title": "", "delta": 0}
def score_tier_label(rec):
    if rec.get("lw_tag") == "待老王/纯技术":
        return "纯技术对照(未验老王)"
    ts = int(rec.get("total_score") or 0)
    if ts >= 85:
        return "S+级 (≥85分)"
    if ts >= 80:
        return "S级 (80~84分)"
    if ts >= 70:
        return "A级 (70~79分)"
    return "B级 (<70分)"
def calc_live_cum_avg(recs):
    vals = [float(r["cum_ret_now"]) for r in recs if r.get("cum_ret_now") is not None]
    if not vals:
        return 0.0
    return round(float(np.mean(vals)), 2)
def build_group_row(recs):
    settled = [r for r in recs if r.get("status") == "settled_3d" and r.get("ret_rule_3d") is not None]
    m = v13.calc_3d_metrics(settled)
    m["total_cnt"] = len(recs)
    m["settled_cnt"] = len(settled)
    m["live_avg"] = calc_live_cum_avg(recs)
    return m
def scan_today_v13_candidates(quotes, idx_map, market_breadth, lw_hub, data_rows_map):
    """
    全主板扫描 V15.6 王牌形态 + 老王主线反向捞低位补涨（SECTOR_CATCHUP）
    """
    top_secs = []
    if isinstance(lw_hub, dict) and isinstance(lw_hub.get("top"), list):
        for s in lw_hub["top"][:3]:
            if isinstance(s, dict) and s.get("n"):
                if float(s.get("f") or 0) >= 10.0 or int(s.get("zt") or 0) >= 3:
                    top_secs.append(str(s["n"]).strip())
    cands = []
    for q in quotes.values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q["close"] < 2.5 or q["prev_close"] <= 0:
            continue
        mv = float(q.get("float_mv") or 0.0)
        if mv < 15.0 or mv > 500.0:
            continue
        pct_v = (q["close"] - q["prev_close"]) / q["prev_close"] * 100.0
        if pct_v < -3.0:
            continue
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and not is_zt_now:
            continue
        min_amt = 600000000.0 if mv > 500.0 else 80000000.0
        if (not is_zt_now) and q["amount"] < min_amt:
            continue
        cands.append(q)
    print(f"前向追踪扫描：主板初筛 {len(cands)} 只，启动 V15.6 王牌形态并发精算...", flush=True)
    enrolled = []
    def _eval_one(q):
        df = v98.fetch_qq_kline(q["symbol"], days=160, qfq=True)
        if df.empty or len(df) < 65:
            return []
        qd = q["date"]
        if qd:
            live_row = {
                "date": qd, "open": q["open"], "high": q["high"], "low": q["low"],
                "close": q["close"], "vol": q["vol"], "amount": q["amount"],
                "turn_hist": q["turnover"] if q["turnover"] > 0 else np.nan,
            }
            if df["date"].iloc[-1] == qd:
                for k, v in live_row.items():
                    df.iloc[-1, df.columns.get_loc(k)] = v
            elif qd > df["date"].iloc[-1]:
                df = v98.pd.concat([df, v98.pd.DataFrame([live_row])], ignore_index=True)
        mv = float(q.get("float_mv") or 50.0)
        peer_name, peer_map = v98.get_peer_benchmark(mv, days=180)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=q["capital"], is_valid_mb=True, is_live_intraday=False,
            from_open=240, has_real_amount=False, chip_lookback=160,
        )
        i = s["n"] - 1
        hits = v13.evaluate_all_v13_patterns(
            s, i, mv=mv, is_loss=bool(q.get("is_loss")), is_low_val=bool(q.get("is_low_val")),
            market_breadth=market_breadth,
        )
        # 附加轨道二专属：老王主线板块反向捞低位补涨苗子（SECTOR_CATCHUP）
        code = str(q["code"]).strip()
        row_ref = data_rows_map.get(code) or {}
        real_ind = str(row_ref.get("real_industry") or "").strip()
        if top_secs and real_ind and (25.0 <= mv <= 150.0) and (not v98._has_common_fatal_risk(s, i)):
            hit_top_sec = next((sn for sn in top_secs if match_sector(real_ind, sn)), "")
            pct_i = v13._sf(s["pct"][i])
            g60_i = v13._sf(s["gain60"][i], 99.0)
            vr5_i = v13._sf(s["vr5"][i])
            if hit_top_sec and g60_i < 20.0 and (2.0 <= pct_i <= 5.5) and bool(s["vwap_hold"][i]) and vr5_i >= 1.2:
                c_i = v13._sf(s["C"][i])
                l_i = v13._sf(s["L"][i], c_i)
                sc_cu = int(min(max(round(45 + min(vr5_i * 3.0, 9.0) + max(0.0, v13._sf(s["alpha_id"][i])) * 2.0), 42), 62))
                hits.append({
                    "pool": "SECTOR_CATCHUP",
                    "score": sc_cu,
                    "hit_word": f"主线补涨({hit_top_sec})",
                    "stop_line": round(max(l_i * 0.99, c_i * 0.955), 2),
                    "buy_lo": round(c_i * 0.99, 2),
                    "buy_hi": round(c_i * 1.008, 2),
                    "sell_lo": round(c_i * 1.035, 2),
                    "sell_hi": round(c_i * 1.06, 2),
                    "next_open_entry": False,
                    "reason": f"命中老王前3主线【{hit_top_sec}】低位首启补涨",
                })
        out = []
        for h in hits:
            if int(h.get("score", 0)) >= v13.FORWARD_MIN_TECH_SCORE or h["pool"] == "SECTOR_CATCHUP":
                h["code"] = code
                h["name"] = q["name"]
                h["mv"] = round(mv, 0)
                h["close"] = round(float(q["close"]), 2)
                h["raw_amt_wan"] = round(float(q["amount"]) / 10000.0, 1)
                h["real_industry"] = real_ind
                out.append(h)
        return out
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_eval_one, q) for q in cands]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                enrolled.extend(res)
    enrolled.sort(key=lambda x: x.get("score", 0), reverse=True)
    return enrolled[:MAX_NEW_PER_DAY]
def update_records_performance(records, quotes, trade_date):
    """
    1) 对尚未结案(status != settled_3d)且入池日 < trade_date 的记录，拉近25日K线精准核算3日确定性
    2) 对全部永久记录，用实时行情 quotes 更新最新价与「入池至今累计盈亏」(cum_ret_now)
    """
    need_kline_codes = sorted({
        str(r["code"]).strip()
        for r in records
        if r.get("status") != "settled_3d" and str(r.get("date", "")) < trade_date
    })
    kline_map = {}
    if need_kline_codes:
        def _fetch_k(code):
            sym = v98.code_to_symbol(code)
            df = v98.fetch_qq_kline(sym, days=25, qfq=True)
            if df.empty:
                return code, []
            rows = []
            for _, row in df.iterrows():
                rows.append((
                    str(row["date"]),
                    float(row["open"]), float(row["high"]),
                    float(row["low"]), float(row["close"]),
                ))
            return code, rows
        with ThreadPoolExecutor(max_workers=8) as ex:
            for code, krows in ex.map(_fetch_k, need_kline_codes):
                if krows:
                    kline_map[code] = krows
    for rec in records:
        code = str(rec["code"]).strip()
        sym = v98.code_to_symbol(code)
        q = quotes.get(sym)
        # 更新尚未结案的 3 日确定性轨迹
        if rec.get("status") != "settled_3d" and str(rec.get("date", "")) < trade_date:
            krows = kline_map.get(code) or []
            sig_date = str(rec["date"])
            after_bars = [b for b in krows if b[0] > sig_date]
            # 若为涨停隔日开盘接力型（next_open_entry=True），第一根开盘价作为真实买入价
            if rec.get("next_open_entry") and not rec.get("entry_locked"):
                if after_bars:
                    o_next = after_bars[0][1]
                    if o_next > 0:
                        rec["entry"] = round(o_next, 2)
                        rec["stop_line"] = round(o_next * 0.945, 2)
                        rec["sell_target"] = round(o_next * 1.035, 2)
                        rec["entry_locked"] = True
                    after_bars = after_bars[1:]
            elif rec.get("next_open_entry") and rec.get("entry_locked"):
                after_bars = after_bars[1:] if len(after_bars) >= 1 else []
            entry = float(rec.get("entry") or 0.0)
            stop_eff = float(rec.get("stop_line") or 0.0)
            sell_eff = float(rec.get("sell_target") or 0.0)
            rec["tracked_days"] = min(len(after_bars), 3)
            if entry > 0 and len(after_bars) >= 1:
                rec["ret_t1"] = round((after_bars[0][4] / entry - 1.0) * 100.0 - FEE_PCT, 2)
            if entry > 0 and len(after_bars) >= 2:
                rec["ret_t2"] = round((after_bars[1][4] / entry - 1.0) * 100.0 - FEE_PCT, 2)
            if entry > 0 and len(after_bars) >= 3:
                bars_3d = [(b[1], b[2], b[3], b[4]) for b in after_bars[:3]]
                sim = v13.simulate_3d_certainty(entry, stop_eff, sell_eff, bars_3d, fee_pct=FEE_PCT)
                if sim:
                    rec.update(sim)
                    rec["status"] = "settled_3d"
                    rec["settled_date"] = after_bars[2][0]
                # V15.6 同步结算实盘温和绿盘低吸(-1.5%, 开盘-3.0%~+1.0%) 方案A(卖6) 与 方案B(卖8)
                sig_c_ref = float(rec.get("sig_close") or rec.get("entry") or 0.0)
                if sig_c_ref > 0 and (not rec.get("next_open_entry")):
                    dip_sim = v13.simulate_v156_dip_trade(sig_c_ref, bars_3d, fee_pct=FEE_PCT)
                    if dip_sim:
                        rec["v156_dip_filled"] = bool(dip_sim["filled"])
                        rec["v156_dip_entry"] = dip_sim["entry"]
                        rec["v156_ret_x6"] = dip_sim["ret_x6"]
                        rec["v156_ret_x8"] = dip_sim["ret_x8"]
                        rec["v156_dip_tag"] = dip_sim["tag"]
        # 永久记录全量刷新「入池至今最新盈亏」
        entry_px = float(rec.get("entry") or 0.0)
        if q and q.get("close", 0.0) > 0 and entry_px > 0:
            cur_px = float(q["close"])
            rec["latest_price"] = round(cur_px, 2)
            rec["latest_date"] = q.get("date") or trade_date
            rec["cum_ret_now"] = round((cur_px / entry_px - 1.0) * 100.0 - FEE_PCT, 2)
HTML_FORWARD_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V15.6 永久高分前向追踪池（温和低吸-1.5% + 方案A/B实盘验真）（3日确定性 + 至今盈亏）</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #090d16; color: #e2e8f0; padding: 10px; }
    .wrap { max-width: 1360px; margin: 0 auto; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; background: #0f1624; border: 1px solid #1e293b; border-radius: 14px; padding: 13px 15px; margin-bottom: 10px; }
    h1 { margin: 0; font-size: 18px; color: #facc15; }
    .meta { font-size: 12px; color: #94a3b8; margin-top: 4px; line-height: 1.5; }
    .nav-btns { display: flex; gap: 7px; flex-wrap: wrap; }
    .nav-btn { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 9px; padding: 7px 11px; font-size: 12.2px; font-weight: 700; text-decoration: none; }
    .nav-btn.blue { background: #1d4ed8; border-color: #3b82f6; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    @media (max-width: 680px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 11px 10px; text-align: center; }
    .kpi.core { border-color: #eab308; background: linear-gradient(135deg, rgba(234,179,8,0.14), #0f1624); }
    .kpi .k { font-size: 11.5px; color: #94a3b8; }
    .kpi .v { font-size: 20px; font-weight: 900; margin-top: 4px; }
    .kpi .s { font-size: 11px; color: #94a3b8; margin-top: 2px; }
    .note { background: rgba(22,163,74,0.14); border: 1px dashed #22c55e; color: #bbf7d0; border-radius: 10px; padding: 9px 12px; font-size: 12px; line-height: 1.6; margin-bottom: 10px; }
    .card { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 13px 14px; margin-bottom: 10px; }
    .card h2 { margin: 0 0 9px 0; font-size: 14.5px; color: #f8fafc; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; }
    .card h2 span { font-size: 11px; color: #94a3b8; font-weight: 500; }
    .grid2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
    @media (max-width: 860px) { .grid2 { grid-template-columns: 1fr; } }
    .tbl-box { overflow-x: auto; -webkit-overflow-scrolling: touch; }
    table { width: 100%; border-collapse: collapse; min-width: 520px; font-size: 12.2px; }
    th, td { padding: 8px 6px; text-align: center; border-bottom: 1px solid #1e293b; white-space: nowrap; }
    th { background: #141d2e; color: #94a3b8; font-weight: 700; }
    td:first-child, th:first-child { text-align: left; padding-left: 10px; position: sticky; left: 0; background: #0f1624; }
    th:first-child { background: #141d2e; }
    .up { color: #f87171; font-weight: 700; }
    .dn { color: #4ade80; font-weight: 700; }
    .pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; background: #1e293b; color: #38bdf8; }
    .pill.done { background: rgba(22,163,74,0.25); color: #86efac; }
    .pill.run { background: rgba(234,179,8,0.22); color: #fde68a; }
    .pill.mine { background: rgba(220,38,38,0.3); color: #fecaca; }
    .pill.pos { background: rgba(56,189,248,0.24); color: #bae6fd; }
    .filters { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
    .fbtn { border: 1px solid #334155; background: #141d2e; color: #cbd5e1; border-radius: 999px; padding: 5px 10px; font-size: 11.8px; font-weight: 700; cursor: pointer; }
    .fbtn.active { background: #facc15; color: #0f172a; border-color: #facc15; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📊 V15.6 永久前向追踪池 · 温和低吸与双模卖法真行情成绩单</h1>
        <div class="meta" id="metaTxt">加载中...</div>
      </div>
      <div class="nav-btns">
        <a class="nav-btn blue" href="./backtest.html">🔬 轨道一·2年赛马报告</a>
        <a class="nav-btn" href="./index.html">← 返回盯盘看板</a>
      </div>
    </div>
    <div class="note">
      📌 <b>专家定稿入池规则（永久留档·永不删除）</b>：每日收盘后自动收录<b>「总分≥70分」</b>及<b>「命中6大形态且技分≥54分 / 老王主线补涨」</b>标的，按 <b>≥85分 / 80~84分 / 70~79分 / 纯技术对照</b> 自动分档归因；满 3 个交易日自动定格<b>「3日内确定性」</b>官方成绩单，同时持续追踪<b>「入池至今累计盈亏」</b>！
    </div>
    <div class="kpis" id="kpiRow"></div>
    <div class="grid2">
      <div class="card">
        <h2>🎯 维度一：按分数段验真（打分是否真准？） <span>重点看 ≥85 / 80~84 / 70~79 差异</span></h2>
        <div class="tbl-box"><table><thead><tr><th>分数分档</th><th>收录/已结3日</th><th>3日给肉≥2.5%</th><th>3日深坑≤-3.5%</th><th>3日四色均益</th><th>入池至今均益</th></tr></thead><tbody id="tierTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>💰 维度二：老王明暗盘真金归因 <span>验证老王暗盘到底加了多少胜率</span></h2>
        <div class="tbl-box"><table><thead><tr><th>老王资金类别</th><th>收录/已结3日</th><th>3日给肉≥2.5%</th><th>3日深坑≤-3.5%</th><th>3日四色均益</th><th>入池至今均益</th></tr></thead><tbody id="lwTbody"></tbody></table></div>
      </div>
    </div>
    <div class="grid2">
      <div class="card">
        <h2>🏆 维度三：6大形态 + 主线补涨 实盘赛马 <span>全量前向样本对比</span></h2>
        <div class="tbl-box"><table><thead><tr><th>形态类别</th><th>收录/已结3日</th><th>3日给肉≥2.5%</th><th>3日胜率</th><th>3日四色均益</th><th>入池至今均益</th></tr></thead><tbody id="patTbody"></tbody></table></div>
      </div>
      <div class="card">
        <h2>🌡️ 维度四：大盘择时 &amp; 东财公告催化对照 <span>正面公告 vs 负面公告雷</span></h2>
        <div class="tbl-box"><table><thead><tr><th>环境 / 公告</th><th>收录/已结3日</th><th>3日给肉≥2.5%</th><th>3日深坑≤-3.5%</th><th>3日四色均益</th><th>入池至今均益</th></tr></thead><tbody id="envTbody"></tbody></table></div>
      </div>
    </div>
    <div class="card">
      <h2>🧾 永久前向追踪总账本（点击上方标签筛选 · 永不删历史） <span id="ledgerCnt"></span></h2>
      <div class="filters" id="filterRow"></div>
      <div class="tbl-box">
        <table style="min-width:1020px;">
          <thead>
            <tr>
              <th>入池日</th><th>股票(行业)</th><th>形态</th><th>总分(技分)</th><th>老王明暗盘</th><th>公告/大盘</th>
              <th>入池价</th><th>3日最高/最大坑</th><th>四色3日 / 低吸卖6·卖8</th><th>3日状态</th><th>最新价 / 至今盈亏</th>
            </tr>
          </thead>
          <tbody id="ledgerTbody"></tbody>
        </table>
      </div>
    </div>
  </div>
<script>
const FWD = __FWD_JSON__;
const PAT_CN = FWD.pattern_cn || {};
function clsVal(v){ return v == null ? "" : (Number(v) > 0 ? "up" : (Number(v) < 0 ? "dn" : "")); }
function fmtPct(v){ if(v == null) return "-"; const n = Number(v); return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`; }
document.getElementById("metaTxt").textContent =
  `最后更新：${FWD.meta.updated_at} ｜ 最新交易日：${FWD.meta.trade_date} ｜ 累计永久收录：${FWD.meta.total_records} 笔（已满3日结案 ${FWD.meta.settled_records} 笔 · 追踪中 ${FWD.meta.tracking_records} 笔）`;
const ov = FWD.overall;
document.getElementById("kpiRow").innerHTML = `
  <div class="kpi core"><div class="k">🏆 已结案 3日四色扣费均益</div><div class="v ${clsVal(ov.avg_3d)}">${fmtPct(ov.avg_3d)}</div><div class="s">已结案 ${ov.settled_cnt} 笔 · 胜率 ${ov.win_3d}% / 盈亏比 ${ov.pl_ratio}</div></div>
  <div class="kpi core"><div class="k">🎯 3日给肉≥2.5% / 深坑≤-3.5%</div><div class="v" style="color:#38bdf8;">${ov.pop25}% / ${ov.pit35}%</div><div class="s">给肉≥4%达 ${ov.pop40}% · 触红止损 ${ov.stop_rate}%</div></div>
  <div class="kpi"><div class="k">📈 全池入池至今累计均益</div><div class="v ${clsVal(ov.live_avg)}">${fmtPct(ov.live_avg)}</div><div class="s">共 ${ov.total_cnt} 笔永久留档实时核算</div></div>
  <div class="kpi core"><div class="k">🟢 V15.6 温和低吸-1.5% 实盘战绩</div><div class="v ${(FWD.v156_dip && FWD.v156_dip.x8 && FWD.v156_dip.x8.avg > 0) ? 'up' : 'dn'}">${(FWD.v156_dip && FWD.v156_dip.x8 && FWD.v156_dip.x8.cnt) ? ("卖8 " + fmtPct(FWD.v156_dip.x8.avg)) : "待结案"}</div><div class="s">${(FWD.v156_dip && FWD.v156_dip.x8 && FWD.v156_dip.x8.cnt) ? ("卖6胜" + FWD.v156_dip.x6.win + "%(" + fmtPct(FWD.v156_dip.x6.avg) + ") · 卖8胜" + FWD.v156_dip.x8.win + "% · " + FWD.v156_dip.x8.cnt + "笔/成" + FWD.v156_dip.x8.fill_rate + "%") : "满3交易日自动按买法2(-1.5%)结算方案A/B"}</div></div>
`;
function renderGroupTable(tbodyId, obj, showWin=false){
  const entries = Object.entries(obj || {});
  document.getElementById(tbodyId).innerHTML = entries.length ? entries.map(([k, st]) => `
    <tr>
      <td><b>${PAT_CN[k] || k}</b></td>
      <td>${st.total_cnt} / ${st.settled_cnt}</td>
      <td>${st.settled_cnt ? st.pop25 + "%" : "-"}</td>
      <td>${st.settled_cnt ? (showWin ? st.win_3d + "%" : st.pit35 + "%") : "-"}</td>
      <td class="${st.settled_cnt ? clsVal(st.avg_3d) : ''}">${st.settled_cnt ? fmtPct(st.avg_3d) : "待满3日"}</td>
      <td class="${clsVal(st.live_avg)}">${fmtPct(st.live_avg)}</td>
    </tr>
  `).join("") : `<tr><td colspan="6" style="color:#64748b;padding:16px;">暂无数据</td></tr>`;
}
renderGroupTable("tierTbody", FWD.by_tier, false);
renderGroupTable("lwTbody", FWD.by_lw, false);
renderGroupTable("patTbody", FWD.by_pattern, true);
const envMerged = {};
Object.entries(FWD.by_regime || {}).forEach(([k, v]) => envMerged["大盘·" + k] = v);
Object.entries(FWD.by_ann || {}).forEach(([k, v]) => envMerged["公告·" + k] = v);
renderGroupTable("envTbody", envMerged, false);
let CUR_FILTER = "ALL";
const FILTER_TABS = [
  ["ALL", "📋 全部永久记录"],
  ["S80", "🏆 ≥80分尖子"],
  ["A70", "✅ ≥70分达标"],
  ["LW_OK", "💰 老王真金(双入/暗吸)"],
  ["SETTLED", "🏁 已满3日结案"],
  ["TRACKING", "⏳ 3日追踪中"],
];
function renderLedger(){
  document.getElementById("filterRow").innerHTML = FILTER_TABS.map(([k, lbl]) =>
    `<button class="fbtn ${CUR_FILTER === k ? 'active' : ''}" onclick="CUR_FILTER='${k}';renderLedger()">${lbl}</button>`
  ).join("");
  const all = FWD.records || [];
  const list = all.filter(r => {
    if (CUR_FILTER === "S80") return Number(r.total_score || 0) >= 80 && r.lw_tag !== "待老王/纯技术";
    if (CUR_FILTER === "A70") return Number(r.total_score || 0) >= 70 && r.lw_tag !== "待老王/纯技术";
    if (CUR_FILTER === "LW_OK") return r.lw_tag === "明暗双入" || r.lw_tag === "明砸暗吸";
    if (CUR_FILTER === "SETTLED") return r.status === "settled_3d";
    if (CUR_FILTER === "TRACKING") return r.status !== "settled_3d";
    return true;
  });
  document.getElementById("ledgerCnt").textContent = `当前显示 ${list.length} / ${all.length} 笔`;
  document.getElementById("ledgerTbody").innerHTML = list.length ? list.map(r => {
    const annTag = r.ann_type === "💣公告雷" ? `<span class="pill mine">💣${r.ann_kw || "雷"}</span>` : (r.ann_type === "🌟正面催化" ? `<span class="pill pos">🌟${r.ann_kw || "催化"}</span>` : "中性");
    const stTag = r.status === "settled_3d"
      ? `<span class="pill done">${r.exit_tag || "已结案"}</span>`
      : `<span class="pill run">追踪第${r.tracked_days || 0}/3日</span>`;
    const scoreTxt = r.lw_tag === "待老王/纯技术" ? `技${r.tech_score} (待验)` : `<b>${r.total_score}</b> (技${r.tech_score})`;
    return `<tr>
      <td>${r.date}</td>
      <td><b>${r.name}</b> <span style="color:#64748b;">${r.code}${r.real_industry ? "·" + r.real_industry : ""}</span></td>
      <td>${PAT_CN[r.pool] || r.pool}</td>
      <td>${scoreTxt}</td>
      <td>${r.lw_tag || "-"}</td>
      <td>${annTag} · ${r.regime || "-"}</td>
      <td>${r.entry}</td>
      <td><span class="${clsVal(r.max_3d)}">${fmtPct(r.max_3d)}</span> / <span class="dn">${fmtPct(r.min_3d)}</span></td>
      <td><span class="${clsVal(r.ret_rule_3d)}">${fmtPct(r.ret_rule_3d)}</span>${r.v156_dip_filled === true ? `<br><span style="font-size:10.5px;color:#38bdf8;">吸:卖6 ${fmtPct(r.v156_ret_x6)}/卖8 ${fmtPct(r.v156_ret_x8)}</span>` : (r.v156_dip_filled === false ? `<br><span style="font-size:10px;color:#64748b;">未踩-1.5%</span>` : "")}</td>
      <td>${stTag}</td>
      <td>${r.latest_price || "-"} (<span class="${clsVal(r.cum_ret_now)}">${fmtPct(r.cum_ret_now)}</span>)</td>
    </tr>`;
  }).join("") : `<tr><td colspan="11" style="padding:22px;color:#64748b;">当前筛选下暂无记录</td></tr>`;
}
renderLedger();
</script>
</body>
</html>
"""
def render_forward_html(records, trade_date, updated_at):
    settled_all = [r for r in records if r.get("status") == "settled_3d"]
    overall = build_group_row(records)
    by_tier = {}
    for tier in ["S+级 (≥85分)", "S级 (80~84分)", "A级 (70~79分)", "纯技术对照(未验老王)", "B级 (<70分)"]:
        sub = [r for r in records if score_tier_label(r) == tier]
        if sub or tier != "B级 (<70分)":
            by_tier[tier] = build_group_row(sub)
    by_lw = {}
    for lt in ["明暗双入", "明砸暗吸", "待老王/纯技术", "明拉暗砸(诱多)", "双线净流出"]:
        sub = [r for r in records if (r.get("lw_tag") or "待老王/纯技术") == lt]
        if sub or lt in ("明暗双入", "明砸暗吸", "待老王/纯技术"):
            by_lw[lt] = build_group_row(sub)
    by_pattern = {}
    for p in v13.V13_PATTERNS + ["SECTOR_CATCHUP", "HIGH_SCORE"]:
        sub = [r for r in records if r.get("pool") == p]
        if sub or p in v13.V13_PATTERNS:
            by_pattern[p] = build_group_row(sub)
    by_regime = {
        rg: build_group_row([r for r in records if r.get("regime") == rg])
        for rg in ["冰点", "暖盘", "分化"]
    }
    by_ann = {
        at: build_group_row([r for r in records if (r.get("ann_type") or "中性") == at])
        for at in ["🌟正面催化", "中性", "💣公告雷"]
    }
    sorted_recs = sorted(records, key=lambda x: (x.get("date", ""), int(x.get("total_score") or 0)), reverse=True)
    dip_recs = [r for r in records if r.get("v156_dip_filled") is True and r.get("v156_ret_x8") is not None]
    dip_checked = [r for r in records if r.get("v156_dip_filled") in (True, False)]
    def _dip_stat(key_ret):
        arr = [float(r[key_ret]) for r in dip_recs if r.get(key_ret) is not None]
        if not arr:
            return {"cnt": 0, "win": 0.0, "avg": 0.0, "fill_rate": 0.0}
        na = np.array(arr, dtype=float)
        fr = round(len(dip_recs) / len(dip_checked) * 100.0, 1) if dip_checked else 0.0
        return {"cnt": len(arr), "win": round(float(np.mean(na > 0)) * 100.0, 1), "avg": round(float(np.mean(na)), 2), "fill_rate": fr}
    v156_dip_summary = {"x6": _dip_stat("v156_ret_x6"), "x8": _dip_stat("v156_ret_x8")}
    payload = {
        "v156_dip": v156_dip_summary,
        "meta": {
            "updated_at": updated_at,
            "trade_date": trade_date,
            "total_records": len(records),
            "settled_records": len(settled_all),
            "tracking_records": len(records) - len(settled_all),
        },
        "pattern_cn": v13.V13_PATTERN_CN,
        "overall": overall,
        "by_tier": by_tier,
        "by_lw": by_lw,
        "by_pattern": by_pattern,
        "by_regime": by_regime,
        "by_ann": by_ann,
        "records": sorted_recs[:400],
    }
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    rep_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = HTML_FORWARD_TEMPLATE.replace("__FWD_JSON__", rep_str)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V15.6 永久前向追踪成绩单已生成：{HTML_OUT}（总记录 {len(records)} 笔 / 已结3日 {len(settled_all)} 笔）", flush=True)
def run_forward_tracker():
    t0 = time.time()
    now_str = v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S")
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote, days=180)
    if not idx_info:
        print("❌ 获取上证指数失败，退出前向追踪。", flush=True)
        return
    trade_date = idx_info["date"]
    v98.preload_peer_benchmarks(days=180)
    # 拉取全主板实时行情（同时用于算广度、更新历史池实时盈亏、全形态扫描）
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)
    market_breadth = v98.calc_market_breadth(quotes)
    regime_today = market_breadth.get("label") or ("冰点" if idx_info["freeze"] else ("分化" if idx_info["diverge"] else "暖盘"))
    # 读取看板最新状态（获取已同步的老王明暗盘、行情中枢、真实行业）
    dash_data = load_json(DATA_FILE, {})
    lw_hub = dash_data.get("lw_hub") if isinstance(dash_data.get("lw_hub"), dict) else {}
    data_rows_map = {}
    for r in (dash_data.get("rows") or []):
        c = str(r.get("code", "")).strip()
        if c:
            data_rows_map[c] = r
    # 加载永久追踪池（永不删除历史）
    pool_obj = load_json(FORWARD_POOL_FILE, {"updated_at": "", "records": []})
    records = pool_obj.get("records") if isinstance(pool_obj.get("records"), list) else []
    rec_key_map = {(str(r.get("date")), str(r.get("code")), str(r.get("pool"))): r for r in records}
    # A) 回填今日老王数据（若用户在14:25之后同步了老王，把明暗盘与总分补写到今日记录）
    for r in records:
        if str(r.get("date")) != trade_date:
            continue
        dr = data_rows_map.get(str(r.get("code")))
        if not dr:
            continue
        mp_v, ap_v = dr.get("lw_mingpan"), dr.get("lw_anpan")
        if mp_v not in (None, "") or ap_v not in (None, ""):
            r["lw_mp"] = mp_v
            r["lw_ap"] = ap_v
            r["lw_tag"] = classify_lw_tag(mp_v, ap_v)
            if dr.get("rank_score") is not None:
                r["total_score"] = int(min(max(int(dr["rank_score"]) + int(r.get("ann_delta") or 0), 0), 100))
        if dr.get("real_industry") and not r.get("real_industry"):
            r["real_industry"] = dr["real_industry"]
    # B) 从看板高分/达标股直接收录（含老王已验资的高分票）
    new_added = []
    for code, dr in data_rows_map.items():
        if dr.get("has_fatal_risk"):
            continue
        rk = int(dr.get("rank_score") or 0)
        fc = int(dr.get("focus_score") or 0)
        pt = str(dr.get("pool_type") or "DIAG")
        if not (rk >= v13.FORWARD_MIN_TOTAL_SCORE or (fc >= v13.FORWARD_MIN_TECH_SCORE and pt != "DIAG")):
            continue
        pool_tag = pt if pt in v13.V13_PATTERN_CN else "HIGH_SCORE"
        key = (trade_date, code, pool_tag)
        if key in rec_key_map:
            continue
        z = dr.get("zones") if isinstance(dr.get("zones"), dict) else {}
        px = float(dr.get("price") or 0.0)
        if px <= 0:
            continue
        rec = {
            "date": trade_date,
            "code": code,
            "name": str(dr.get("name") or code),
            "mv": dr.get("mv") or 0,
            "real_industry": str(dr.get("real_industry") or ""),
            "pool": pool_tag,
            "hit_word": str(dr.get("hit_word") or ""),
            "tech_score": fc,
            "total_score": rk,
            "lw_mp": dr.get("lw_mingpan"),
            "lw_ap": dr.get("lw_anpan"),
            "lw_tag": classify_lw_tag(dr.get("lw_mingpan"), dr.get("lw_anpan")),
            "regime": regime_today,
            "sig_close": round(px, 2), "entry": round(px, 2), "v156_score": dr.get("v156_score") or 0.0,
            "stop_line": round(float(z.get("stop_line") or px * 0.95), 2),
            "sell_target": round(float(z.get("sell_lo") or px * 1.035), 2),
            "next_open_entry": (pool_tag == "DRAGON"),
            "entry_locked": (pool_tag != "DRAGON"),
            "ann_type": "中性",
            "ann_kw": "",
            "ann_delta": 0,
            "status": "tracking",
            "tracked_days": 0,
            "latest_price": round(px, 2),
            "latest_date": trade_date,
            "cum_ret_now": round(-FEE_PCT, 2),
        }
        records.append(rec)
        rec_key_map[key] = rec
        new_added.append(rec)
    # C) 全主板 V15.6 王牌形态 + 老王主线补涨扫描收录
    if ENABLE_FULL_SCAN:
        scanned_hits = scan_today_v13_candidates(quotes, idx_map, market_breadth, lw_hub, data_rows_map)
        for h in scanned_hits:
            code = h["code"]
            pool_tag = h["pool"]
            key = (trade_date, code, pool_tag)
            if key in rec_key_map:
                continue
            dr = data_rows_map.get(code) or {}
            mp_v, ap_v = dr.get("lw_mingpan"), dr.get("lw_anpan")
            lw_tag = classify_lw_tag(mp_v, ap_v)
            mp_w = parse_lw_to_wan(mp_v)
            ap_w = parse_lw_to_wan(ap_v)
            tot_sc = v98.calc_final_rank_score(h["score"], mp_w, ap_w, h.get("raw_amt_wan"), pool_type=pool_tag)
            rec = {
                "date": trade_date,
                "code": code,
                "name": h["name"],
                "mv": h["mv"],
                "real_industry": h.get("real_industry") or "",
                "pool": pool_tag,
                "hit_word": h.get("hit_word") or "",
                "tech_score": int(h["score"]),
                "total_score": int(tot_sc),
                "lw_mp": mp_v,
                "lw_ap": ap_v,
                "lw_tag": lw_tag,
                "regime": regime_today,
                "sig_close": round(float(h["close"]), 2), "entry": round(float(h["close"]), 2), "v156_score": float(h.get("v156_score") or 0.0),
                "stop_line": round(float(h["stop_line"]), 2),
                "sell_target": round(float(h["sell_lo"]), 2),
                "next_open_entry": bool(h.get("next_open_entry", False)),
                "entry_locked": not bool(h.get("next_open_entry", False)),
                "ann_type": "中性",
                "ann_kw": "",
                "ann_delta": 0,
                "status": "tracking",
                "tracked_days": 0,
                "latest_price": round(float(h["close"]), 2),
                "latest_date": trade_date,
                "cum_ret_now": round(-FEE_PCT, 2),
            }
            records.append(rec)
            rec_key_map[key] = rec
            new_added.append(rec)
    # D) 免费扫描今日新入池股票的近15天正面催化与负面公告雷
    if new_added:
        uniq_new_codes = sorted({r["code"] for r in new_added})
        ann_map = {}
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(fetch_em_ann_signal, c, trade_date): c for c in uniq_new_codes}
            for fut in as_completed(futs):
                c = futs[fut]
                ann_map[c] = fut.result()
        for r in new_added:
            a = ann_map.get(r["code"]) or {"type": "中性", "kw": "", "delta": 0}
            r["ann_type"] = a["type"]
            r["ann_kw"] = a["kw"]
            r["ann_delta"] = int(a["delta"])
            r["total_score"] = int(min(max(int(r.get("total_score") or 0) + int(a["delta"]), 0), 100))
    # E) 结算满3日成绩单 + 刷新全部历史池最新累计盈亏
    update_records_performance(records, quotes, trade_date)
    # F) 永久保存 forward_pool.json 并生成手机成绩单 docs/forward.html
    save_json(FORWARD_POOL_FILE, {"updated_at": now_str, "trade_date": trade_date, "records": records})
    render_forward_html(records, trade_date, now_str)
    print(
        f"🏁 前向追踪完成（耗时 {round(time.time() - t0, 1)}s）：今日新收录 {len(new_added)} 笔，永久总池 {len(records)} 笔。",
        flush=True,
    )
if __name__ == "__main__":
    run_forward_tracker()