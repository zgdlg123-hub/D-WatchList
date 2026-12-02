import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98

POOL_FILE = "sniper_pool.json"
HTML_OUT = "docs/sniper.html"
DATA_OUT = "docs/sniper_data.json"
CHARTS_OUT = "docs/sniper_charts.json"

GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
RUN_MODE = os.environ.get("RUN_MODE", "watch_only").strip()
CLEAR_OLD_AUTO = v98.env_flag("CLEAR_OLD_AUTO", True)

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V12.1 狙击手极简版 · 纯血双核独立驾驶舱</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <script>
    (function fb(urls, i) {
      if (window.echarts || i >= urls.length) return;
      var s = document.createElement("script"); s.src = urls[i];
      s.onerror = function() { fb(urls, i + 1); }; document.head.appendChild(s);
    })([
      "https://cdn.staticfile.net/echarts/5.5.0/echarts.min.js",
      "https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"
    ], 0);
  </script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
    body { margin: 0; background: #f1f5f9; color: #1e293b; padding: 10px; }
    .wrap { max-width: 1480px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    h1 { font-size: 18px; margin: 0; }
    .meta { font-size: 12px; color: #64748b; line-height: 1.5; }
    .fresh-bar { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 8px; }
    @media (max-width: 720px) { .fresh-bar { grid-template-columns: repeat(2, 1fr); } }
    .fr-chip { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 7px 9px; border-radius: 9px; border: 1px solid #cbd5e1; background: #f8fafc; color: #1e293b; font-size: 11.8px; font-weight: 600; cursor: pointer; text-align: left; }
    .fr-chip.ok { background: #f0fdf4; border-color: #86efac; color: #166534; }
    .fr-chip.warn { background: #fffbeb; border-color: #fcd34d; color: #92400e; }
    .fr-chip.danger { background: #fef2f2; border-color: #fca5a5; color: #991b1b; }
    .fr-chip.busy { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
    .fr-act { font-size: 10.5px; font-weight: 800; padding: 2px 6px; border-radius: 999px; background: rgba(255,255,255,0.9); border: 1px solid rgba(15,23,42,0.1); white-space: nowrap; }
    .breadth-bar { display: none; padding: 8px 11px; border-radius: 9px; font-size: 12.2px; font-weight: 700; margin-bottom: 8px; line-height: 1.5; border: 2px solid #e2e8f0; }
    .breadth-bar.show { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; }
    .breadth-bar.warm { background: #f0fdf4; border-color: #4ade80; color: #166534; }
    .breadth-bar.diverge { background: #fef2f2; border-color: #ef4444; color: #991b1b; }
    .breadth-bar.freeze { background: #eff6ff; border-color: #2563eb; color: #1e3a8a; }
    .hub-bar { display: none; border-radius: 11px; padding: 9px 11px; margin-bottom: 9px; background: #0f172a; color: #e2e8f0; border: 1px solid #334155; font-size: 12px; line-height: 1.55; }
    .hub-bar.show { display: block; }
    .hub-bar.retreat { border: 2px solid #ef4444; background: linear-gradient(135deg, #2b1015, #0f172a); }
    .hub-bar.warm { border-color: #22c55e; background: linear-gradient(135deg, #0b2419, #0f172a); }
    .hub-bar.diverge { border-color: #f59e0b; background: linear-gradient(135deg, #271c0a, #0f172a); }
    .hub-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 5px; }
    .hub-title { font-size: 12.6px; font-weight: 800; color: #facc15; }
    .hub-macro { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 5px; }
    .hm-chip { background: rgba(30,41,59,0.88); border: 1px solid #334155; border-radius: 7px; padding: 3px 8px; font-size: 11.5px; color: #f1f5f9; }
    .hm-chip b.red { color: #f87171; } .hm-chip b.grn { color: #4ade80; } .hm-chip b.ylw { color: #facc15; }
    .hub-sec-row { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin-top: 4px; font-size: 11.2px; }
    .sec-tag { display: inline-block; padding: 1px 6px; border-radius: 5px; font-size: 11px; font-weight: 700; }
    .sec-tag.in { background: rgba(22,163,74,0.22); color: #86efac; border: 1px solid rgba(74,222,128,0.38); }
    .sec-tag.out { background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid rgba(248,113,113,0.38); }
    .toolbar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .btn { border: none; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; text-decoration: none; }
    .btn-purple { background: #7c3aed; color: #fff; } .btn-teal { background: #0d9488; color: #fff; }
    .btn-amber { background: #d97706; color: #fff; } .btn-primary { background: #2563eb; color: #fff; }
    .btn-green { background: #059669; color: #fff; } .btn-red { background: #dc2626; color: #fff; }
    .btn-gray { background: #e2e8f0; color: #334155; } .btn-dark { background: #0f172a; color: #facc15; }
    .btn-mini { padding: 4px 7px; font-size: 11.5px; border-radius: 6px; border: none; cursor: pointer; font-weight: 600; }
    .btn-brief { background: #7c3aed; color: #fff; } .btn-chart { background: #1e293b; color: #ffd60a; }
    .btn-hold { background: #0284c7; color: #fff; } .btn-hold.has-pos { background: #b45309; color: #fef08a; }
    .btn-del { background: #fee2e2; color: #b91c1c; } .btn:disabled { opacity: 0.55; }
    .status-bar { display: none; background: #eff6ff; border: 1px solid #bfdbfe; color: #1d4ed8; padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-bottom: 10px; }
    .status-bar.show { display: block; } .status-bar.err { background: #fef2f2; border-color: #fecaca; color: #b91c1c; }
    .status-bar.warn { background: #fffbeb; border-color: #fde68a; color: #b45309; }
    .view-tabs { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
    .vtab { border: 1px solid #cbd5e1; background: #f8fafc; color: #475569; border-radius: 999px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; cursor: pointer; }
    .vtab.active { background: #0f172a; color: #ffd60a; border-color: #0f172a; }
    .vtab-gold { border-color: #eab308; background: #fefce8; color: #854d0e; }
    .vtab-gold.active { background: #854d0e; color: #fef08a; border-color: #854d0e; }
    .vtab-hold { border-color: #0284c7; background: #f0f9ff; color: #0369a1; }
    .vtab-hold.active { background: #0369a1; color: #fff; }
    .vtab-dragon { border-color: #f43f5e; background: #fff1f2; color: #be123c; }
    .vtab-dragon.active { background: #e11d48; color: #fff; }
    .vtab-kw { border-color: #8b5cf6; background: #f5f3ff; color: #6d28d9; }
    .vtab-kw.active { background: #7c3aed; color: #fff; }
    .table-box { overflow-x: auto; border: 1px solid #e2e8f0; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 1180px; font-size: 12.5px; }
    th, td { padding: 8px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; background: inherit; }
    th:first-child { background: #f1f5f9; z-index: 2; }
    tr.row-dragon td { background: #fff1f2; } tr.row-green td { background: #e8f8ec; }
    tr.row-orange td { background: #fff7ed; } tr.row-blue td { background: #eff6ff; }
    tr.row-red td { background: #fdeaea; } tr.row-normal td { background: #fff; }
    .name { font-weight: 700; color: #0f172a; cursor: pointer; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; max-width: 240px; overflow: hidden; text-overflow: ellipsis; }
    .up { color: #dc2626; font-weight: 600; } .down { color: #16a34a; font-weight: 600; }
    .pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; margin-left: 3px; }
    .pill.gold { background: #fef08a; color: #854d0e; border: 1px solid #eab308; }
    .pill.drg { background: #ffe4e6; color: #be123c; border: 1px solid #fb7185; }
    .pill.wind { background: #dcfce7; color: #15803d; border: 1px solid #4ade80; }
    .pill.bad { background: #fee2e2; color: #b91c1c; border: 1px solid #f87171; }
    .z-pill { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 11.5px; font-weight: 700; }
    .z-buy { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
    .z-sell { background: #ffedd5; color: #9a3412; border: 1px solid #fdba74; }
    .z-stop { display: block; font-size: 11px; color: #b91c1c; font-weight: 700; margin-top: 2px; }
    .score-pill { display: inline-block; font-size: 11.5px; font-weight: 800; padding: 2px 6px; border-radius: 6px; background: #0f172a; color: #ffd60a; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; background: rgba(255,255,255,0.92); }
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.65); z-index: 160; align-items: center; justify-content: center; padding: 12px; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 16px; width: 100%; max-width: 440px; }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal textarea, .modal input { width: 100%; padding: 9px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 10px; }
    .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }
    .chart-modal-bg { display: none; position: fixed; inset: 0; background: rgba(3,7,14,0.92); z-index: 120; overflow-y: auto; padding: 8px; }
    .chart-modal-bg.show { display: block; }
    .chart-sheet { max-width: 920px; margin: 0 auto; background: #090d16; color: #e2e8f0; border: 1px solid #1e293b; border-radius: 16px; padding: 14px; }
    .cs-head { display: flex; justify-content: space-between; align-items: center; padding-bottom: 10px; margin-bottom: 10px; border-bottom: 1px solid #1e293b; }
    .cs-close { background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 8px; padding: 6px 12px; font-weight: 700; cursor: pointer; }
    .m-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; background: #0f1624; padding: 4px; border-radius: 10px; }
    .m-tab { border: none; background: transparent; color: #94a3b8; padding: 8px; border-radius: 8px; font-weight: 700; cursor: pointer; }
    .m-tab.active { background: #eab308; color: #0f172a; }
    .card-dark { background: #0f1624; border: 1px solid #1e293b; border-radius: 12px; padding: 12px; margin-bottom: 10px; font-size: 12.5px; line-height: 1.65; }
    .b-good { color: #4ade80; font-weight: 700; } .b-warn { color: #fbbf24; font-weight: 700; } .b-bad { color: #f87171; font-weight: 700; } .b-hi { color: #38bdf8; font-weight: 700; }
    .c-main { height: 240px; width: 100%; } .c-sub { height: 140px; width: 100%; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🎯 V12.1 狙击手极简版（纯血双核 · 独立运行）</h1>
        <div class="meta" id="metaLine">更新：--</div>
      </div>
      <div style="display:flex;gap:6px;align-items:center;">
        <a class="btn btn-gray" href="./index.html">↩ 返回旧版全功能</a>
        <a class="btn btn-dark" href="./backtest.html">🔬 2年回测</a>
      </div>
    </div>
    <div class="fresh-bar">
      <button class="fr-chip ok" id="frQuoteBtn" onclick="refreshLiveQuotes(true)"><span id="frQuoteTxt">🟢 现价 等待</span><span class="fr-act">强刷</span></button>
      <button class="fr-chip" id="frScanBtn" onclick="triggerCloud('screen_and_watch','正在运行 V12.1 纯血双核选股...')"><span id="frScanTxt">🟣 全扫 --</span><span class="fr-act">重扫</span></button>
      <button class="fr-chip" id="frTechBtn" onclick="triggerCloud('watch_only','正在重算 V12.1 极简池四图...')"><span id="frTechTxt">☁️ 四图 --</span><span class="fr-act">重算</span></button>
      <button class="fr-chip" id="frLwBtn" onclick="goFetchLaowang()"><span id="frLwTxt">⚡ 老王 待检</span><span class="fr-act">去验资</span></button>
    </div>
    <div id="breadthBar" class="breadth-bar"></div>
    <div id="hubBar" class="hub-bar"></div>
    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="triggerCloud('screen_and_watch','正在运行 V12.1 纯血双核选股（只选低位龙头+纯右侧共振，已硬卡技分≥54、赔率<1.20、非亏损）...')">🎯 纯血双核选股</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 去老王验资(自动清杂毛)</button>
      <button class="btn btn-green" onclick="refreshLocal()">🔄 刷新本地</button>
      <button class="btn btn-primary" onclick="openModal('addModal')">➕ 手动加股</button>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
    </div>
    <div id="statusBar" class="status-bar"></div>
    <div class="view-tabs">
      <button class="vtab vtab-gold" id="tabFocus" onclick="setTab('focus')">🏆 今日精选 (<span id="cFocus">0</span>)</button>
      <button class="vtab vtab-hold" id="tabHold" onclick="setTab('hold')">💼 我的持仓 (<span id="cHold">0</span>)</button>
      <button class="vtab vtab-dragon" id="tabDragon" onclick="setTab('dragon')">🚀 低位龙头 (<span id="cDragon">0</span>)</button>
      <button class="vtab vtab-kw" id="tabKw" onclick="setTab('kw')">⚡ 纯右侧共振 (<span id="cKw">0</span>)</button>
      <button class="vtab" id="tabManual" onclick="setTab('manual')">📌 手动自选 (<span id="cManual">0</span>)</button>
    </div>
    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>股票（点名称看四色说明书）</th>
            <th>总分 / 技分</th>
            <th>引擎 / 行业</th>
            <th>现价 / 涨幅</th>
            <th>换手 / 动量赔率</th>
            <th>老王明盘 / 暗盘</th>
            <th>V12.1 实时裁决</th>
            <th>🟢 绿买区间</th>
            <th>🟠 橙卖 / 🔴 红止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="meta" style="margin-top:8px;text-align:right;">独立数据文件：sniper_pool.json / sniper_data.json，与旧版完全隔离互不干扰。</div>
  </div>
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()"><div class="chart-sheet" id="chartSheet"></div></div>
  <div class="modal-bg" id="addModal"><div class="modal"><h3>➕ 手动加股（独立池）</h3><textarea id="addInput" rows="3" placeholder="输入6位代码或名称，空格隔开"></textarea><div class="modal-actions"><button class="btn btn-gray" onclick="closeModal('addModal')">取消</button><button class="btn btn-primary" onclick="submitAdd()">加入</button></div></div></div>
  <div class="modal-bg" id="holdModal"><div class="modal"><h3 id="holdTitle">💼 记录持仓成本</h3><input id="holdCost" type="number" step="0.001" placeholder="买入成本价（元）"><div class="modal-actions"><button class="btn btn-red" onclick="saveHold(true)">清仓</button><button class="btn btn-gray" onclick="closeModal('holdModal')">取消</button><button class="btn btn-primary" onclick="saveHold(false)">保存</button></div></div></div>
  <div class="modal-bg" id="patModal"><div class="modal"><h3>⚙️ 绑定 GitHub 遥控钥匙</h3><input id="patInput" type="password" placeholder="粘贴 ghp_ 开头的钥匙"><div class="modal-actions"><button class="btn btn-gray" onclick="closeModal('patModal')">取消</button><button class="btn btn-primary" onclick="savePat()">保存</button></div></div></div>
<script>
let REPO = "__REPO_FULL_NAME__";
if (!REPO || REPO.indexOf("/") === -1) {
  const hp = location.hostname.split("."), pp = location.pathname.split("/").filter(Boolean);
  if (hp.length >= 3 && hp[1] === "github" && pp.length >= 1) REPO = hp[0] + "/" + pp[0];
}
const LW_KEY = "DWL_SNIPER_LW_V1", HUB_KEY = "DWL_SNIPER_HUB_V1", HOLD_KEY = "DWL_SNIPER_HOLD_V1";
const IND_KEY = "DWL_IND_MAP_V1", ANN_KEY = "DWL_ANN_MINE_V1";
const ANN_MINE_RE = /减持|立案|警示|预亏|问询|解禁|质押|退市|违约|处罚|违规|冻结|诉讼|亏损/;
let STATE = __INITIAL_DATA_JSON__;
let CHARTS_MAP = {}, CHARTS_LOADED = false, ACTIVE_CHARTS = [];
let LAST_LIVE_TIME = "等待", LIVE_QUOTE_DATE = "", VIEW_TAB = "focus", USER_TAB = false, EDIT_CODE = null, OPEN_CODE = null;

function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function utf8ToB64(str) { const b = new TextEncoder().encode(str); let s = ""; for (let i = 0; i < b.length; i++) s += String.fromCharCode(b[i]); return btoa(s); }
function b64ToUtf8(b64) { const s = atob(b64.replace(/\s/g, "")), b = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i); return new TextDecoder().decode(b); }
function getBj() {
  const d = new Date(Date.now() + 8 * 3600000);
  const pad = n => String(n).padStart(2, "0");
  return { dateStr: `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())}`, timeStr: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`, hmStr: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`, fullStr: `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`, dow: d.getUTCDay(), hm: d.getUTCHours()*60 + d.getUTCMinutes() };
}
function hmToTm(hm) { return hm <= 570 ? 0 : (hm <= 690 ? hm - 570 : (hm < 780 ? 120 : (hm < 900 ? 120 + hm - 780 : 240))); }
function parseTs(ts) {
  if (!ts) return null;
  const m = String(ts).trim().replace(/\//g, "-").match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})/);
  return m ? { dateStr: m[1], hmStr: `${m[2]}:${m[3]}`, hm: parseInt(m[2],10)*60 + parseInt(m[3],10) } : null;
}
function getLiveCtx() {
  const p = getBj(), isWd = p.dow >= 1 && p.dow <= 5;
  const inSess = isWd && p.hm >= 565 && p.hm < 900;
  const isHol = Boolean(LIVE_QUOTE_DATE && LIVE_QUOTE_DATE < p.dateStr);
  if (inSess && !isHol) {
    const fm = p.hm < 570 ? 0 : (p.hm <= 690 ? p.hm - 570 : (p.hm < 780 ? 120 : Math.min(240, 120 + p.hm - 780)));
    return { isLive: true, phase: fm <= 0 ? "CALL_AUCTION" : (fm < 30 ? "EARLY_BAN" : (fm < 210 ? "INTRADAY" : "TAIL_CONFIRM")), bjDate: p.dateStr };
  }
  return { isLive: false, phase: "AFTER_HOURS", bjDate: p.dateStr };
}
function getRefDate() { const c = getLiveCtx(); return LIVE_QUOTE_DATE || (c.isLive ? c.bjDate : String(STATE.trade_date || "")); }
function calcTm(ts) {
  const p = parseTs(ts); if (!p) return null;
  const ref = getRefDate() || getBj().dateStr, c = getLiveCtx();
  if (p.dateStr < ref) return 9999;
  if (!c.isLive) return p.dateStr > ref ? 0 : Math.max(0, 240 - hmToTm(p.hm));
  if (p.dateStr === ref && p.hm < 565) return 9999;
  return Math.max(0, hmToTm(getBj().hm) - hmToTm(p.hm));
}
function getPat() { const m = (localStorage.getItem("DWL_GH_PAT") || "").match(/(?:ghp|github_pat)_[A-Za-z0-9_]+/); return m ? m[0] : ""; }
function openModal(id) { document.getElementById(id).classList.add("show"); }
function closeModal(id) { document.getElementById(id).classList.remove("show"); }
function openPatModal() { document.getElementById("patInput").value = getPat(); openModal("patModal"); }
function savePat() { const v = (document.getElementById("patInput").value || "").trim(); if (v.length < 15) return alert("无效钥匙"); localStorage.setItem("DWL_GH_PAT", v); closeModal("patModal"); updateBind(); }
function updateBind() { document.getElementById("btnBind").textContent = getPat() ? "🔑 遥控已绑" : "⚙️ 绑定遥控器"; }
function showStatus(msg, lv) { const e = document.getElementById("statusBar"); e.innerHTML = msg; e.className = "status-bar show" + (lv ? " " + lv : ""); }
function parseWan(s) { if (s == null || String(s).trim() === "") return NaN; const t = String(s).replace(/,/g,""), n = parseFloat(t.replace(/[万亿元]/g,"")); return isNaN(n) ? NaN : (t.includes("亿") ? n*10000 : n); }
function fmtWan(s) { const n = parseWan(s); if (isNaN(n)) return "-"; const sg = n > 0 ? "+" : (n < 0 ? "-" : ""), a = Math.abs(n); return `<span class="${n>0?'up':(n<0?'down':'')}">${a>=10000 ? sg+(a/10000).toFixed(2)+"亿" : sg+a.toFixed(0)+"万"}</span>`; }
function getPrefix(c) { return (c.startsWith("6") || c.startsWith("9")) ? "sh" : "sz"; }

function getCache(k) { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (_) { return null; } }
function setCache(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) {} }
function getLwMap() { const o = getCache(LW_KEY), ref = getRefDate(); if (!o || (ref && o.d && o.d < ref)) return {}; return o.map || {}; }
function getHub() {
  const ref = getRefDate(), c = getLiveCtx();
  const ok = h => h && (!ref || !h.d || h.d >= ref) && (!c.isLive || !h.ts || (calcTm(h.ts) || 0) < 9999);
  const s = ok(STATE.lw_hub) ? STATE.lw_hub : null, l = ok(getCache(HUB_KEY)) ? getCache(HUB_KEY) : null;
  return (s && l) ? (String(l.ts||"") >= String(s.ts||"") ? l : s) : (l || s || null);
}

function getZones(r) {
  const p = Number(r.price || 0), z = r.zones || {};
  const stop = Number(z.stop_line || r.price_stop || p*0.95);
  const blo = Number(z.buy_lo || stop*1.015), bhi = Number(z.buy_hi || blo*1.02);
  const slo = Number(z.sell_lo || r.price_sell || bhi*1.04), shi = Number(z.sell_hi || slo*1.02);
  return { stop_line: stop, buy_lo: blo, buy_hi: bhi, sell_lo: slo, sell_hi: shi };
}

function recomputeAll() {
  const ctx = getLiveCtx(), hub = getHub(), mb = STATE.market_breadth || {};
  const topList = (hub && Array.isArray(hub.top)) ? hub.top : [];
  const botList = (hub && Array.isArray(hub.bot)) ? hub.bot : [];
  const rows = STATE.rows || [];
  const indCnt = {};
  rows.forEach(r => { if (r.real_industry && Number(r.focus_score||0) >= 54) indCnt[r.real_industry] = (indCnt[r.real_industry]||0) + 1; });

  rows.forEach(r => {
    const pt = r.pool_type || "DIAG", isH = Number(r.hold_cost||0) > 0, isM = r.source === "manual" || isH;
    const z = getZones(r), p = Number(r.price || 0);
    const up = p > 0 ? (z.sell_lo - p)/p*100 : null, dn = p > 0 ? (p - z.stop_line)/p*100 : null;
    const rr = (up != null && dn != null) ? (dn <= 0.1 || up <= 0 ? 0 : Math.round((up/Math.max(dn,1.5))*100)/100) : (r.rr != null ? Number(r.rr) : null);
    r._z = z; r._rr = rr;
    r._weak = (pt !== "DRAGON" && rr !== null && rr >= 1.20);

    let hDelta = 0; const badges = [];
    const ind = String(r.real_industry || "");
    const hitTop = ind && topList.some(s => ind.includes(s.n) || s.n.includes(ind));
    const hitBot = ind && !hitTop && botList.some(s => ind.includes(s.n) || s.n.includes(ind));
    if (hitTop) { hDelta += 5; badges.push({c:"wind", t:"🔥主线+5"}); }
    else if (hitBot) { hDelta -= 8; badges.push({c:"bad", t:"⚠️失血-8"}); }
    if (ind && (indCnt[ind]||0) >= 2 && !hitBot) {
      if (!hitTop) hDelta += 5;
      badges.push({c:"wind", t:`🔥抱团×${indCnt[ind]}`});
    }
    if (r._weak) badges.push({c:"bad", t:"⚠️弱动量"});
    if (r._ann && r._ann.hit) badges.push({c:"bad", t:"💣公告雷"});
    r._isMain = Boolean(hitTop || (ind && (indCnt[ind]||0) >= 2));
    r._badges = badges;

    const mp = parseWan(r.lw_mingpan), ap = parseWan(r.lw_anpan), hasLw = !isNaN(mp) || !isNaN(ap);
    const lwAge = (hasLw && r.lw_ts) ? calcTm(r.lw_ts) : null;
    const lwExp = Boolean(hasLw && lwAge !== null && (lwAge >= 9999 || (ctx.isLive && lwAge >= 90)));
    r._lwExp = lwExp;
    const mpV = isNaN(mp)?0:mp, apV = isNaN(ap)?0:ap, tot = mpV + apV;
    const lwOk = hasLw && !lwExp && ((mpV > 0 && apV > 0) || (apV > 0 && apV >= Math.abs(mpV)*0.65));
    const lwTrap = hasLw && mpV > 0 && apV < 0;
    const lwSc = !hasLw ? 0 : (lwTrap ? -20 : (lwOk ? 22 : -15));
    r.rank_score = Math.max(0, Math.min(100, Math.round(Number(r.focus_score||0) + lwSc + hDelta)));

    let sig = "⏳ 待老王验资", tip = "点击去老王验资", buyable = false, kick = false;
    if (r.has_fatal_risk) { sig = isM ? "💼 持仓风控预警" : "❌ 踢出·风控排雷"; tip = "触发日线硬排雷"; kick = !isM; }
    else if (!isM && Number(r.focus_score||0) < 54) { sig = "❌ 踢出·技分<54"; tip = "V12.1硬闸：技术分<54杂毛"; kick = true; }
    else if (!isM && mb.is_diverge) { sig = "🚫 分化市·锁死绿买区"; tip = "分化绞肉机禁开新仓"; }
    else if (lwExp) { sig = "⏳ 老王已过期·复验"; tip = "点击去老王刷新"; }
    else if (!hasLw) { sig = "⏳ 待老王验资"; tip = "点上方去老王终审"; }
    else if (lwTrap || !lwOk) { sig = isM ? "📌 自选·资金偏弱" : "❌ 踢出·老王未过"; tip = lwTrap ? "明拉暗砸诱多" : "资金未达标"; kick = !isM; }
    else if (r.rank_score < (pt === "DRAGON" ? 65 : 60)) { sig = isM ? "📌 自选·总分未达标" : "❌ 踢出·总分偏低"; tip = `总分${r.rank_score}未过线`; kick = !isM; }
    else if (p >= z.sell_lo * 1.005 && !r.is_zt) { sig = "🟠 已入橙卖区·勿追"; tip = "等回踩绿买区再吸"; }
    else {
      buyable = true;
      const pos = mb.is_freeze ? "15%(冰点1.3x)" : "10%(暖盘)";
      sig = pt === "DRAGON" ? (mb.is_freeze || r._isMain ? `🚀 龙头·55格局(${pos})` : `🚀 龙头·次日短跑(${pos})`) : `⚡ 共振·次日短跑(${pos})`;
      tip = pt === "DRAGON" && (mb.is_freeze || r._isMain) ? "次日冲≥2.5%先卖一半，余仓守5日线/保本" : "次日冲≥2%落袋，尾盘走弱全清不扛第3天";
    }
    r.signal = sig; r.signal_tip = tip; r._buyable = buyable; r._kick = kick; r.buy_rank = 0; r.dragon_rank = 0;
  });

  rows.sort((a, b) => (b._buyable - a._buyable) || ((b.rank_score + (b.pool_type==="DRAGON"?5:0)) - (a.rank_score + (a.pool_type==="DRAGON"?5:0))));
  let dR = 1, bR = 1;
  rows.forEach(r => {
    const ok = r._buyable && !mb.is_diverge && !r.is_loss && !(r._ann && r._ann.hit) && !r._weak && Number(r.focus_score||0) >= 54 && Number(r.rank_score||0) >= 66;
    if (!ok) return;
    if (r.pool_type === "DRAGON" && dR <= 3) r.dragon_rank = dR++;
    else if (r.pool_type === "KW_RES" && bR <= 2) r.buy_rank = bR++;
  });
  if (!USER_TAB) VIEW_TAB = rows.some(r => r.dragon_rank > 0 || r.buy_rank > 0) ? "focus" : "dragon";
}

function renderAll() {
  const rows = STATE.rows || [], ctx = getLiveCtx(), mb = STATE.market_breadth || {}, hub = getHub();
  document.getElementById("frQuoteTxt").textContent = `🟢 现价 ${LAST_LIVE_TIME}`;
  const sAge = calcTm(STATE.scan_ts), sp = parseTs(STATE.scan_ts);
  document.getElementById("frScanTxt").textContent = sp ? (sAge >= 9999 ? `🔴 全扫 跨日` : `🟣 全扫 ${sp.hmStr}${ctx.isLive?"":"(定格)"}`) : "🟣 全扫 未跑";
  document.getElementById("frScanBtn").className = "fr-chip " + (sAge >= 9999 ? "danger" : "ok");
  const tAge = calcTm(STATE.tech_ts), tp = parseTs(STATE.tech_ts);
  document.getElementById("frTechTxt").textContent = tp ? (tAge >= 9999 ? `🔴 四图 跨日` : `☁️ 四图 ${tp.hmStr}${ctx.isLive?"":"(定格)"}`) : "☁️ 四图 --";
  document.getElementById("frTechBtn").className = "fr-chip " + (tAge >= 9999 ? "danger" : "ok");
  const miss = rows.filter(r => !r.lw_mingpan && !r.lw_anpan).length, exp = rows.filter(r => r._lwExp).length;
  document.getElementById("frLwTxt").textContent = exp > 0 ? `🔴 老王 ${exp}过期` : (miss > 0 ? `🟡 老王 ${miss}待验` : `🟢 老王 ${rows.length}/${rows.length}新鲜`);
  document.getElementById("frLwBtn").className = "fr-chip " + (exp > 0 ? "danger" : (miss > 0 ? "warn" : "ok"));

  const bEl = document.getElementById("breadthBar");
  if (mb && mb.total) {
    if (mb.is_freeze) { bEl.className = "breadth-bar show freeze"; bEl.innerHTML = `<span>🥶 <b>冰点重拳窗口(仓位1.3x)</b>：涨${mb.up_cnt}/跌${mb.down_cnt} (涨${mb.up_ratio}%) · 跌停${mb.dt_cnt}家</span><span>🔥 V12.1验真均益+1.02%：低位龙头开放55分批格局</span>`; }
    else if (mb.is_diverge) { bEl.className = "breadth-bar show diverge"; bEl.innerHTML = `<span>🚫 <b>分化绞肉机·禁开新仓</b>：涨${mb.up_cnt}/跌${mb.down_cnt} (涨${mb.up_ratio}%)</span><span>🛑 V12.1验真均亏-0.28%：已自动锁死绿买区，管住手空仓</span>`; }
    else { bEl.className = "breadth-bar show warm"; bEl.innerHTML = `<span>☀️ <b>暖盘短跑窗口(正常仓位)</b>：涨${mb.up_cnt}/跌${mb.down_cnt} (涨${mb.up_ratio}%)</span><span>✅ 聚焦低位龙头/共振，次日冲高落袋不扛第3天</span>`; }
  } else bEl.className = "breadth-bar";

  const hEl = document.getElementById("hubBar");
  if (hub && (hub.m || (hub.top && hub.top.length))) {
    const m = hub.m || {};
    hEl.className = "hub-bar show warm";
    const topH = (hub.top||[]).map(s => `<span class="sec-tag in">${esc(s.n)} +${s.f}亿</span>`).join("");
    const botH = (hub.bot||[]).map(s => `<span class="sec-tag out">${esc(s.n)} ${s.f}亿</span>`).join("");
    hEl.innerHTML = `<div class="hub-top"><div class="hub-title">📡 老王行情中枢已联动</div><a href="https://stock.ossec.cn/" style="color:#38bdf8;font-size:11px;">去更新</a></div>
      <div class="hub-macro">${m.mf!=null?`<span class="hm-chip">主力 <b class="${m.mf>=0?'red':'grn'}">${m.mf}亿</b></span>`:""}${m.amt!=null?`<span class="hm-chip">成交 <b class="ylw">${m.amt}亿</b></span>`:""}</div>
      ${topH?`<div class="hub-sec-row">🔥主线(+5)：${topH}</div>`:""}${botH?`<div class="hub-sec-row">⚠️失血(-8)：${botH}</div>`:""}`;
  } else {
    hEl.className = "hub-bar show";
    hEl.innerHTML = `<div class="hub-top"><span>📡 老王中枢未同步（点去老王验资自动带回）</span><button class="btn-mini btn-teal" onclick="goFetchLaowang()">去同步 ↗</button></div>`;
  }

  const vis = rows.filter(r => VIEW_TAB==="focus" ? (r.dragon_rank>0||r.buy_rank>0) : (VIEW_TAB==="hold" ? Number(r.hold_cost||0)>0 : (VIEW_TAB==="dragon" ? r.pool_type==="DRAGON" : (VIEW_TAB==="kw" ? r.pool_type==="KW_RES" : r.source==="manual"))));
  document.getElementById("cFocus").textContent = rows.filter(r => r.dragon_rank>0||r.buy_rank>0).length;
  document.getElementById("cHold").textContent = rows.filter(r => Number(r.hold_cost||0)>0).length;
  document.getElementById("cDragon").textContent = rows.filter(r => r.pool_type==="DRAGON").length;
  document.getElementById("cKw").textContent = rows.filter(r => r.pool_type==="KW_RES").length;
  document.getElementById("cManual").textContent = rows.filter(r => r.source==="manual").length;
  ["focus","hold","dragon","kw","manual"].forEach(k => document.getElementById("tab"+k[0].toUpperCase()+k.slice(1)).classList.toggle("active", VIEW_TAB===k));

  document.getElementById("tbody").innerHTML = vis.length ? vis.map(r => {
    const z = r._z, chg = Number(r.change_pct||0), cls = r._kick ? "row-red" : (r.dragon_rank ? "row-dragon" : (r._buyable ? "row-green" : "row-normal"));
    const rk = r.dragon_rank ? `<span class="pill drg">🚀龙${r.dragon_rank}</span>` : (r.buy_rank ? `<span class="pill gold">🥇精${r.buy_rank}</span>` : "");
    const bgs = (r._badges||[]).map(b => `<span class="pill ${b.c}">${esc(b.t)}</span>`).join("");
    const rrClr = r._rr == null ? "" : (r._rr >= 1.2 ? "color:#dc2626;font-weight:700;" : "color:#15803d;font-weight:700;");
    return `<tr class="${cls}">
      <td><div class="name" onclick="openBox('${esc(r.code)}','brief')">${esc(r.name)}${r.is_loss?'<span class="pill bad">亏</span>':''}${rk}${bgs}</div><span class="code">${esc(r.code)} · ${r.lights||0}灯</span></td>
      <td><span class="score-pill">${r.rank_score||0}</span><span class="sub">技${r.focus_score||0}</span></td>
      <td>${r.pool_type==="DRAGON"?"🚀低位龙头":(r.pool_type==="KW_RES"?"⚡右侧共振":"📌自选")}<span class="sub">${esc(r.real_industry||"主板")}</span></td>
      <td><b>${Number(r.price||0).toFixed(2)}</b><span class="sub ${chg>=0?'up':'down'}">${chg>=0?'+':''}${chg.toFixed(2)}%</span></td>
      <td>${Number(r.hsl||0).toFixed(1)}%<span class="sub" style="${rrClr}">赔率 ${r._rr!=null?r._rr.toFixed(2):"-"}</span></td>
      <td>${fmtWan(r.lw_mingpan)}<br>${fmtWan(r.lw_anpan)}</td>
      <td><span class="badge">${esc(r.signal)}</span><span class="sub">${esc(r.signal_tip)}</span></td>
      <td><span class="z-pill z-buy">${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}</span></td>
      <td><span class="z-pill z-sell">${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}</span><span class="z-stop">🔴止 ${z.stop_line.toFixed(2)}</span></td>
      <td>
        <button class="btn-mini btn-brief" onclick="openBox('${esc(r.code)}','brief')">📖书</button>
        <button class="btn-mini btn-chart" onclick="openBox('${esc(r.code)}','charts')">📊图</button>
        <button class="btn-mini btn-hold ${Number(r.hold_cost||0)>0?'has-pos':''}" onclick="openHold('${esc(r.code)}')">💼仓</button>
        <button class="btn-mini btn-del" onclick="delOne('${esc(r.code)}')">删</button>
      </td>
    </tr>`;
  }).join("") : `<tr><td colspan="10" style="padding:24px;color:#64748b;">当前标签暂无符合 V12.1 严苛门槛的标的</td></tr>`;
  document.getElementById("metaLine").textContent = `上证 ${STATE.sh_close||"--"} (${STATE.sh_pct||"--"}%) ｜ 行情日 ${STATE.trade_date||"--"} ｜ 池内 ${rows.length} 只`;
}

function setTab(t) { USER_TAB = true; VIEW_TAB = t; renderAll(); }
function closeChartModal() { OPEN_CODE = null; ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch(_){} }); ACTIVE_CHARTS = []; document.getElementById("chartModal").classList.remove("show"); }

async function openBox(code, tab) {
  const s = (STATE.rows||[]).find(x => x.code === code); if (!s) return;
  OPEN_CODE = code; const z = s._z, mb = STATE.market_breadth || {};
  const is55 = s.pool_type === "DRAGON" && (Boolean(mb.is_freeze) || s._isMain);
  const head = `<div class="cs-head"><div><b>${esc(s.code)} ${esc(s.name)}</b> <span class="${s.change_pct>=0?'b-bad':'b-good'}">${Number(s.price||0).toFixed(2)} (${Number(s.change_pct||0).toFixed(2)}%)</span></div><button class="cs-close" onclick="closeChartModal()">关闭 ✕</button></div>
    <div class="m-tabs"><button class="m-tab ${tab==='brief'?'active':''}" onclick="openBox('${esc(code)}','brief')">📖 四色买卖说明书</button><button class="m-tab ${tab==='charts'?'active':''}" onclick="openBox('${esc(code)}','charts')">📊 K线与资金图</button></div>`;
  if (tab === "brief") {
    document.getElementById("chartSheet").innerHTML = head + `
      <div class="card-dark"><b>【当前裁决】</b>${esc(s.signal)}<br><b>【核心逻辑】</b>${esc(s.signal_tip)}</div>
      <div class="card-dark">
        <div>🟢 <b>绿买区</b>：<span class="b-good">${z.buy_lo.toFixed(2)} ~ ${z.buy_hi.toFixed(2)}</span>（${mb.is_diverge?"🚫分化市锁死禁买":"仅在冰点/暖盘且不追高时低吸"}）</div>
        <div>🔵 <b>蓝持股区</b>：<span class="b-hi">${z.buy_hi.toFixed(2)} ~ ${z.sell_lo.toFixed(2)}</span>（次日盘中不被小震荡轻易洗飞，看分时均价承接）</div>
        <div>🟠 <b>橙卖区（${is55?"55分批格局轨":"次日短跑轨"}）</b>：<span class="b-warn">${z.sell_lo.toFixed(2)} ~ ${z.sell_hi.toFixed(2)}</span>（${is55?"次日冲高≥2.5%先卖一半，余仓守5日均线与成本保本博3~5日主升":"次日冲高≥2%分批落袋，尾盘不封板或走弱全清，不扛第3天"}）</div>
        <div>🔴 <b>红止损区</b>：<span class="b-bad">&lt; ${z.stop_line.toFixed(2)}</span>（破位或格局余仓尾盘破5日线，无条件认错清仓）</div>
      </div>`;
    document.getElementById("chartModal").classList.add("show"); return;
  }
  if (!CHARTS_LOADED) {
    try { const r = await fetch("./sniper_charts.json?_="+Date.now()); if (r.ok) { CHARTS_MAP = await r.json(); CHARTS_LOADED = true; } } catch(_) {}
  }
  const d = CHARTS_MAP[code];
  document.getElementById("chartSheet").innerHTML = head + (d ? `<div class="card-dark"><div id="ch1" class="c-main"></div></div><div class="card-dark"><div id="ch2" class="c-sub"></div></div>` : `<div class="card-dark">暂无图表数据，请点云端重算</div>`);
  document.getElementById("chartModal").classList.add("show");
  if (d && window.echarts) setTimeout(() => {
    const c1 = echarts.init(document.getElementById("ch1"));
    c1.setOption({ backgroundColor:"#0b0e14", animation:false, grid:{left:44,right:10,top:14,bottom:20}, xAxis:{type:"category",data:d.dates}, yAxis:{scale:true,splitLine:{lineStyle:{color:"#1b2230"}}}, series:[{type:"candlestick",data:d.ohlc,itemStyle:{color:"#ff3b30",color0:"#00c853",borderColor:"#ff3b30",borderColor0:"#00c853"}},{type:"line",data:d.ma5,showSymbol:false,lineStyle:{width:1.2,color:"#fff"}}] });
    const c2 = echarts.init(document.getElementById("ch2"));
    c2.setOption({ backgroundColor:"#0b0e14", animation:false, grid:{left:44,right:10,top:10,bottom:20}, xAxis:{type:"category",data:d.dates}, yAxis:{splitLine:{lineStyle:{color:"#1b2230"}}}, series:[{type:"bar",data:d.c2_bars}] });
    ACTIVE_CHARTS = [c1, c2];
  }, 50);
}

async function ghReq(path, method="GET", body=null) {
  const pat = getPat(); if (!pat) { openPatModal(); throw new Error("请先绑定钥匙"); }
  const url = `https://api.github.com/repos/${REPO}/${path.replace(/^\/+/,"")}${method==="GET"?(path.includes("?")?"&":"?")+"_="+Date.now():""}`;
  const opt = { method, headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json" } };
  if (body) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt); if (r.status === 204) return {};
  const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.message || r.status);
  return d;
}
async function ghUpdateJson(file, fn, msg) {
  let sha = null, data = [];
  try { const r = await ghReq(`contents/${file}?ref=main`); sha = r.sha; data = JSON.parse(b64ToUtf8(r.content)); } catch(_) {}
  const next = fn(data);
  const p = { message: msg, content: utf8ToB64(JSON.stringify(next, null, 2)), branch: "main" }; if (sha) p.sha = sha;
  await ghReq(`contents/${file}`, "PUT", p); return next;
}
async function triggerCloud(mode, tip) {
  showStatus("🚀 " + tip);
  try {
    const wfs = (await ghReq("actions/workflows")).workflows || [];
    const wf = wfs.find(w => (w.path||"").endsWith("/sniper_v12.yml"));
    if (!wf) return showStatus("❌ 未找到 .github/workflows/sniper_v12.yml，请先上传工作流文件", "err");
    await ghReq(`actions/workflows/${wf.id}/dispatches`, "POST", { ref: "main", inputs: { run_mode: mode } });
    showStatus("⏳ 云端独立任务已启动，约 45~75 秒后点「🔄 刷新本地」查看最新结果");
  } catch (e) { showStatus("❌ 触发失败：" + e.message, "err"); }
}
function goFetchLaowang() {
  const codes = (STATE.rows||[]).map(r => r.code).filter(Boolean);
  if (!codes.length) return alert("当前独立池为空，请先点「🎯 纯血双核选股」");
  location.href = `https://stock.ossec.cn/tools#dwl_codes=${encodeURIComponent(codes.join(","))}&dwl_back=${encodeURIComponent(location.origin + location.pathname)}`;
}
function openHold(code) { EDIT_CODE = code; const r = (STATE.rows||[]).find(x => x.code===code); document.getElementById("holdCost").value = r && r.hold_cost ? r.hold_cost : ""; openModal("holdModal"); }
async function saveHold(clear) {
  const c = EDIT_CODE, v = clear ? 0 : parseFloat(document.getElementById("holdCost").value);
  if (!clear && !(v > 0)) return alert("请输入有效成本");
  const hc = getCache(HOLD_KEY) || {}; hc[c] = clear ? { cleared: true } : { cost: v }; setCache(HOLD_KEY, hc);
  const r = (STATE.rows||[]).find(x => x.code===c); if (r) { r.hold_cost = clear ? null : v; if (!clear) r.source = "manual"; }
  closeModal("holdModal"); recomputeAll(); renderAll();
  if (getPat()) await ghUpdateJson("sniper_pool.json", l => (Array.isArray(l)?l:[]).map(x => x.code===c ? Object.assign(x, clear?{hold_cost:null}:{hold_cost:v,source:"manual"}) : x), "更新V12.1持仓");
}
async function delOne(code) {
  STATE.rows = (STATE.rows||[]).filter(r => r.code !== code); recomputeAll(); renderAll();
  if (getPat()) await ghUpdateJson("sniper_pool.json", l => (Array.isArray(l)?l:[]).filter(x => x.code !== code), "删除V12.1股票");
}
async function submitAdd() {
  const codes = (document.getElementById("addInput").value || "").match(/\b(?:60|00)\d{4}\b/g) || [];
  if (!codes.length) return alert("请输入6位沪深主板代码（60或00开头）");
  closeModal("addModal");
  await ghUpdateJson("sniper_pool.json", l => {
    const arr = Array.isArray(l) ? l : [], ex = new Set(arr.map(x => x.code));
    codes.forEach(c => { if (!ex.has(c)) arr.unshift({ code: c, name: c, source: "manual", added_date: getBj().dateStr }); });
    return arr;
  }, "V12.1手动加股");
  triggerCloud("watch_only", "已加入手动自选，正在重算四图...");
}
function refreshLiveQuotes(manual) {
  const rows = STATE.rows || [], syms = ["sh000001"].concat(rows.map(r => getPrefix(r.code) + r.code));
  const s = document.createElement("script"); s.charset = "gbk"; s.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
  s.onload = () => {
    const sh = (window["v_sh000001"]||"").split("~");
    if (sh.length > 30 && /^\d{8}/.test(sh[30])) LIVE_QUOTE_DATE = `${sh[30].slice(0,4)}-${sh[30].slice(4,6)}-${sh[30].slice(6,8)}`;
    rows.forEach(r => {
      const p = (window["v_" + getPrefix(r.code) + r.code] || "").split("~");
      if (p.length >= 40 && parseFloat(p[3]) > 0) {
        r.price = parseFloat(p[3]); const prev = parseFloat(p[4]);
        if (prev > 0) r.change_pct = (r.price - prev) / prev * 100;
        if (!isNaN(parseFloat(p[38]))) r.hsl = parseFloat(p[38]);
        if (p[1]) r.name = p[1];
      }
    });
    LAST_LIVE_TIME = getBj().timeStr; recomputeAll(); renderAll();
    if (manual) showStatus("✅ 现价已强刷：" + LAST_LIVE_TIME);
    s.remove();
  };
  document.body.appendChild(s);
}
async function refreshLocal() {
  try { const r = await fetch("./sniper_data.json?_="+Date.now(), {cache:"no-store"}); if (r.ok) STATE = await r.json(); } catch(_) {}
  mergeCaches(); refreshLiveQuotes(true);
}
function mergeCaches() {
  const lm = getLwMap(), hc = getCache(HOLD_KEY) || {}, ic = getCache(IND_KEY) || {}, ac = getCache(ANN_KEY) || {};
  (STATE.rows||[]).forEach(r => {
    if (lm[r.code]) { r.lw_mingpan = lm[r.code].mp; r.lw_anpan = lm[r.code].ap; r.lw_ts = lm[r.code].ts; }
    if (hc[r.code]) { r.hold_cost = hc[r.code].cleared ? null : hc[r.code].cost; }
    if (!r.real_industry && ic[r.code]) r.real_industry = ic[r.code].ind;
    if (ac[r.code]) r._ann = ac[r.code].val;
  });
  recomputeAll(); renderAll();
}
async function receiveHash() {
  const h = location.hash || ""; if (!h.includes("dwl_lw=") && !h.includes("dwl_hub=")) return;
  const p = new URLSearchParams(h.replace(/^#/, "")); try { history.replaceState(null, "", location.pathname); } catch(_) {}
  const hp = p.get("dwl_hub"), lp = p.get("dwl_lw");
  if (hp) { try { const o = JSON.parse(hp); o.d = getRefDate() || getBj().dateStr; o.ts = getBj().fullStr; STATE.lw_hub = o; setCache(HUB_KEY, o); } catch(_) {} }
  if (lp) {
    const lm = getLwMap(), now = getBj().fullStr, byC = {}; (STATE.rows||[]).forEach(r => byC[r.code] = r);
    lp.split(/[\r\n;]+/).forEach(line => {
      const a = line.trim().split(/[\s,，\t]+/); const r = byC[a[0]];
      if (r) { if (a[1]&&a[1]!=="ERR") r.lw_mingpan = a[1]; if (a[2]&&a[2]!=="ERR") r.lw_anpan = a[2]; r.lw_ts = now; lm[r.code] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: now }; }
    });
    setCache(LW_KEY, { d: getRefDate() || getBj().dateStr, map: lm });
    recomputeAll();
    const kicks = new Set((STATE.rows||[]).filter(r => r._kick).map(r => r.code));
    if (kicks.size) {
      STATE.rows = (STATE.rows||[]).filter(r => !kicks.has(r.code));
      if (getPat()) await ghUpdateJson("sniper_pool.json", l => (Array.isArray(l)?l:[]).filter(x => !kicks.has(x.code)), "V12.1自动清淘汰票");
    }
    recomputeAll(); renderAll();
    showStatus(`✅ 老王终审完成！已自动静默删除 ${kicks.size} 只杂毛，精选已亮灯。`);
  }
}
(async () => { updateBind(); mergeCaches(); refreshLiveQuotes(false); await receiveHash(); setInterval(() => { if (!document.hidden) refreshLiveQuotes(false); }, 15000); })();
</script>
</body>
</html>
"""

FATAL_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def normalize_pt(res):
    pt = str(res.get("pool_type") or res.get("pool") or "DIAG")
    if pt in ("DRAGON", "DRAGON_BOARD", "QUASI_BOARD"):
        return "DRAGON"
    if pt in ("KW_RES", "RIGHT", "MID_START"):
        return "KW_RES"
    return "DIAG"


def pick_pure_dual_core(active_list):
    """V12.1 纯血双核选股：只留低位龙头(8) + 纯右侧关键词共振(4)，入池前硬卡技分>=54、非亏损、赔率<1.20"""
    picked = []
    seen = set()

    def _ok_gate(x, is_dragon):
        if int(x.get("focus_score") or 0) < 54:
            return False
        if bool(x.get("is_loss", False)):
            return False
        if not is_dragon:
            rr = v98.to_float(x.get("rr"), 0.0)
            if rr >= 1.20:
                return False
            hsl = v98.to_float(x.get("turn"), 0.0)
            if 0 < hsl < 1.5:
                return False
        return True

    dragons = sorted(
        [x for x in active_list if normalize_pt(x) == "DRAGON" and _ok_gate(x, True)],
        key=lambda x: (int(x.get("focus_score") or 0), v98.to_float(x.get("alpha_id"), 0.0)),
        reverse=True,
    )
    kw_res = sorted(
        [x for x in active_list if normalize_pt(x) == "KW_RES" and _ok_gate(x, False)],
        key=lambda x: (int(x.get("focus_score") or 0), v98.to_float(x.get("alpha_id"), 0.0)),
        reverse=True,
    )

    for arr, limit in ((dragons, 8), (kw_res, 4)):
        cnt = 0
        for x in arr:
            c = str(x["code"]).strip()
            if c in seen:
                continue
            seen.add(c)
            picked.append(x)
            cnt += 1
            if cnt >= limit:
                break
    return picked


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")
    now_full = now_bj.strftime("%Y-%m-%d %H:%M:%S")
    from_open = v98.calc_from_open(now_bj)

    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return

    trade_date = idx_info["date"]
    is_live = (trade_date == today_str) and (0 <= from_open < 240)
    time_phase = v98.get_time_phase(is_live, from_open)
    vol_ratio = v98.expected_vol_ratio(from_open) if is_live else 1.0
    stock_to_hy = v98.fetch_em_industry_maps()

    prev = load_json(DATA_OUT, {})
    prev_lw = {}
    lw_d = str(prev.get("lw_date") or prev.get("trade_date") or "")
    if lw_d and lw_d >= trade_date:
        for r in (prev.get("rows") or []):
            c = str(r.get("code", "")).strip()
            if c and (r.get("lw_mingpan") or r.get("lw_anpan")):
                prev_lw[c] = (r.get("lw_mingpan"), r.get("lw_anpan"), str(r.get("lw_ts") or ""))
    prev_hub = prev.get("lw_hub") if isinstance(prev.get("lw_hub"), dict) and str(prev.get("lw_hub", {}).get("d") or "") >= trade_date else None
    market_breadth = prev.get("market_breadth") if prev.get("trade_date") == trade_date else None
    scan_ts = str(prev.get("scan_ts") or "") if prev.get("trade_date") == trade_date else ""

    pool = load_json(POOL_FILE, [])
    if not isinstance(pool, list):
        pool = []
    precomputed = {}

    if RUN_MODE == "screen_and_watch" or EVENT_NAME == "schedule":
        active_list, _, stat = v98.run_full_screener(
            idx_map, stock_to_hy, is_live, from_open, engine_flags=(True, True, False, False)
        )
        if stat.get("market_breadth"):
            market_breadth = stat["market_breadth"]
        if stat.get("scan_ts"):
            scan_ts = stat["scan_ts"]
        if not stat.get("auction_skip"):
            picked = pick_pure_dual_core(active_list)
            for s in picked:
                precomputed[s["code"]] = s
            if CLEAR_OLD_AUTO:
                pool = [x for x in pool if x.get("source") == "manual" or v98.to_float(x.get("hold_cost"), 0.0) > 0]
            by_c = {str(x["code"]).strip(): x for x in pool}
            new_entries = []
            for s in picked:
                c = str(s["code"]).strip()
                if c not in by_c:
                    new_entries.append({"code": c, "name": s["name"], "source": "auto", "added_date": trade_date})
            pool = new_entries + pool
            save_json(POOL_FILE, pool)

    syms = [v98.code_to_symbol(x["code"]) for x in pool]
    qt_map = v98.fetch_qt_batch(syms) if syms else {}
    need_calc = [qt_map[v98.code_to_symbol(x["code"])] for x in pool if x["code"] not in precomputed and v98.code_to_symbol(x["code"]) in qt_map]
    if need_calc:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(v98.analyze_stock_v98, q, idx_map, stock_to_hy, is_live, from_open, True, None, market_breadth, (True, True, False, False)) for q in need_calc]
            for fut in as_completed(futs):
                res = fut.result()
                if res:
                    precomputed[res["code"]] = res

    rows, charts_map = [], {}
    for item in pool:
        c = str(item["code"]).strip()
        res = precomputed.get(c)
        if not res:
            continue
        if "chart" in res:
            charts_map[c] = res["chart"]
        pt = normalize_pt(res)
        lw_mp, lw_ap, lw_ts = prev_lw.get(c, (None, None, ""))
        rows.append({
            "code": c, "name": res["name"], "source": item.get("source", "auto"),
            "hold_cost": item.get("hold_cost"), "pool_type": pt, "real_industry": item.get("real_industry", ""),
            "price": res.get("close"), "change_pct": res.get("pct"), "hsl": res.get("turn"),
            "focus_score": int(res.get("focus_score") or 0), "rank_score": int(res.get("focus_score") or 0),
            "lights": int(res.get("lights") or 0), "rr": res.get("rr"),
            "is_zt": bool(res.get("is_zt", False)), "is_loss": bool(res.get("is_loss", False)),
            "has_fatal_risk": bool(res.get("has_fatal_risk", int(res.get("status_code") or 0) in FATAL_RISK_CODES)),
            "zones": res.get("zones") or {}, "price_stop": res.get("price_stop"), "price_sell": res.get("price_sell"),
            "lw_mingpan": lw_mp, "lw_anpan": lw_ap, "lw_ts": lw_ts,
        })

    state_obj = {
        "update_time": now_str, "trade_date": trade_date, "tech_date": trade_date,
        "tech_ts": now_full, "scan_ts": scan_ts, "lw_date": trade_date,
        "lw_hub": prev_hub, "time_phase": time_phase, "vol_ratio": round(float(vol_ratio), 4),
        "sh_close": f"{idx_info['close']:.2f}", "sh_pct": f"{idx_info['pct']:+.2f}",
        "market_breadth": market_breadth, "rows": rows,
    }
    save_json(DATA_OUT, state_obj)
    os.makedirs(os.path.dirname(CHARTS_OUT), exist_ok=True)
    with open(CHARTS_OUT, "w", encoding="utf-8") as f:
        json.dump(charts_map, f, ensure_ascii=False)
    data_str = json.dumps(state_obj, ensure_ascii=False).replace("</", "<\\/")
    html = HTML_TEMPLATE.replace("__REPO_FULL_NAME__", GITHUB_REPO).replace("__INITIAL_DATA_JSON__", data_str)
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ V12.1 独立极简版已生成：{HTML_OUT}（池内 {len(rows)} 只）", flush=True)


if __name__ == "__main__":
    main()