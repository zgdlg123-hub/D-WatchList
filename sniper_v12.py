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