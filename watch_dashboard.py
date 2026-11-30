import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import core_v98 as v98

POOL_FILE = "stock_pool.json"
OCR_RESULT_FILE = "ocr_last_result.json"
HTML_OUT = "docs/index.html"
DATA_OUT = "docs/data.json"
CHARTS_OUT = "docs/charts.json"

GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
RUN_MODE = os.environ.get("RUN_MODE", "watch_only").strip()
CLEAR_OLD_AUTO = v98.env_flag("CLEAR_OLD_AUTO", EVENT_NAME == "schedule")

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V10.3 全天候五维正交 + 持仓回撤守护终端</title>
  <script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>
  <script>
    (function fallbackEcharts(urls, idx) {
      if (window.echarts || idx >= urls.length) return;
      var s = document.createElement("script");
      s.src = urls[idx];
      s.onerror = function() { fallbackEcharts(urls, idx + 1); };
      document.head.appendChild(s);
    })([
      "https://cdn.staticfile.net/echarts/5.5.0/echarts.min.js",
      "https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"
    ], 0);
  </script>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #f1f5f9; color: #1e293b; padding: 10px; }
    .wrap { max-width: 1640px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }
    h1 { font-size: 18px; margin: 0; }
    .meta { font-size: 12px; color: #64748b; line-height: 1.5; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .btn { border: none; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; text-decoration: none; }
    .btn-purple { background: #7c3aed; color: #fff; }
    .btn-primary { background: #2563eb; color: #fff; }
    .btn-amber { background: #d97706; color: #fff; }
    .btn-green { background: #059669; color: #fff; }
    .btn-teal { background: #0d9488; color: #fff; }
    .btn-red { background: #dc2626; color: #fff; }
    .btn-gray { background: #e2e8f0; color: #334155; }
    .btn-mini { padding: 4px 7px; font-size: 11.5px; border-radius: 6px; border: none; cursor: pointer; font-weight: 600; }
    .btn-brief { background: #7c3aed; color: #fff; }
    .btn-chart { background: #1e293b; color: #ffd60a; }
    .btn-hold { background: #0284c7; color: #fff; }
    .btn-hold.has-pos { background: #b45309; color: #fef08a; }
    .btn-del { background: #fee2e2; color: #b91c1c; }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .status-bar { display: none; background: #eff6ff; border: 1px solid #bfdbfe; color: #1d4ed8; padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-bottom: 10px; line-height: 1.5; }
    .status-bar.show { display: block; }
    .status-bar.err { background: #fef2f2; border-color: #fecaca; color: #b91c1c; }
    .status-bar.warn { background: #fffbeb; border-color: #fde68a; color: #b45309; }
    .hold-alarm { display: none; background: #fef2f2; border: 2px solid #ef4444; color: #991b1b; padding: 9px 12px; border-radius: 10px; font-size: 12.8px; font-weight: 700; margin-bottom: 10px; line-height: 1.6; }
    .hold-alarm.show { display: block; }
    .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    .card { background: #f8fafc; border-radius: 10px; padding: 9px 6px; text-align: center; border: 2px solid #e2e8f0; cursor: pointer; transition: all .15s ease; user-select: none; }
    .card:active { transform: scale(0.98); }
    .card.active { border-color: #0f172a; background: #fff; box-shadow: 0 3px 10px rgba(15,23,42,0.12); }
    .card.card-buy.active { border-color: #15803d; background: #f0fdf4; }
    .card.card-wait.active { border-color: #1d4ed8; background: #eff6ff; }
    .card.card-kick.active { border-color: #b91c1c; background: #fef2f2; }
    .card .num { font-size: 19px; font-weight: 800; margin-top: 2px; }
    .card .lbl { font-size: 11px; color: #475569; font-weight: 600; }
    .card .hint { font-size: 10px; color: #94a3b8; margin-top: 2px; }
    .c-green { color: #15803d; } .c-amber { color: #b45309; } .c-red { color: #b91c1c; } .c-blue { color: #1d4ed8; }
    .view-tabs { display: flex; gap: 7px; margin-bottom: 10px; flex-wrap: wrap; }
    .vtab { border: 1px solid #cbd5e1; background: #f8fafc; color: #475569; border-radius: 999px; padding: 6px 12px; font-size: 12px; font-weight: 600; cursor: pointer; }
    .vtab.active { background: #0f172a; color: #ffd60a; border-color: #0f172a; }
    .vtab-gold { border-color: #eab308; background: #fefce8; color: #854d0e; }
    .vtab-gold.active { background: #854d0e; color: #fef08a; border-color: #854d0e; }
    .vtab-hold { border-color: #0284c7; background: #f0f9ff; color: #0369a1; }
    .vtab-hold.active { background: #0369a1; color: #fff; border-color: #0369a1; }
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #e2e8f0; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 1320px; font-size: 12.5px; }
    th, td { padding: 8px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; position: sticky; top: 0; }
    th.col-lw { background: #eef2ff; color: #3730a3; }
    th.col-v98 { background: #fdf4ff; color: #7e22ce; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; }
    th:first-child { background: #f1f5f9; z-index: 2; }
    .stk-cell { display: flex; align-items: center; gap: 7px; }
    .stk-chk { width: 16px; height: 16px; margin: 0; accent-color: #dc2626; cursor: pointer; flex-shrink: 0; }
    .stk-link { cursor: pointer; }
    .top-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #fef08a; color: #854d0e; border: 1px solid #eab308; margin-left: 4px; vertical-align: middle; }
    .dragon-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #ffe4e6; color: #be123c; border: 1px solid #fb7185; margin-left: 4px; vertical-align: middle; }
    .hold-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #dbeafe; color: #1d4ed8; border: 1px solid #60a5fa; margin-left: 4px; vertical-align: middle; }
    .hold-pill.danger { background: #fee2e2; color: #b91c1c; border-color: #ef4444; }
    .hold-pill.profit { background: #fef9c3; color: #854d0e; border-color: #eab308; }
    .score-pill { display: inline-block; font-size: 11px; font-weight: 800; padding: 2px 6px; border-radius: 6px; background: #0f172a; color: #ffd60a; }
    tr.row-green td { background: #e8f8ec; }
    tr.row-dragon td { background: #fff1f2; }
    tr.row-yellow td { background: #fef9db; }
    tr.row-blue td { background: #eff6ff; }
    tr.row-manual td { background: #f8fafc; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 700; color: #0f172a; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .tag { font-size: 11px; color: #7e22ce; font-weight: 700; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; max-width: 245px; overflow: hidden; text-overflow: ellipsis; }
    .up { color: #dc2626; font-weight: 600; }
    .down { color: #16a34a; font-weight: 600; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; background: rgba(255,255,255,0.92); }
    .foot { margin-top: 10px; font-size: 11px; color: #94a3b8; text-align: right; line-height: 1.6; }

    /* 修复遮挡Bug：所有二级功能弹窗 z-index=160，始终高于黑色四图/研判弹窗(120) */
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.62); z-index: 160; align-items: center; justify-content: center; padding: 12px; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 16px; width: 100%; max-width: 440px; box-shadow: 0 10px 30px rgba(0,0,0,0.28); max-height: 92vh; overflow-y: auto; }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal p { margin: 0 0 10px 0; font-size: 12px; color: #64748b; line-height: 1.5; }
    .modal label.fld-lbl { display: block; font-size: 12px; font-weight: 700; color: #334155; margin-bottom: 4px; }
    .modal textarea, .modal input[type="text"], .modal input[type="number"], .modal input[type="password"] { width: 100%; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 10px; }
    .chk-row { display: flex; align-items: center; gap: 8px; padding: 7px 4px; font-size: 13px; border-bottom: 1px solid #f1f5f9; }
    .chk-row input { width: 18px; height: 18px; }
    .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
    .test-box { font-size: 12px; padding: 8px 10px; border-radius: 8px; background: #f8fafc; border: 1px solid #e2e8f0; margin-bottom: 8px; display: none; line-height: 1.5; }

    /* 双模式专业看盘弹窗（z-index=120，低于 .modal-bg=160） */
    .chart-modal-bg { display: none; position: fixed; inset: 0; background: rgba(5,8,15,0.90); z-index: 120; overflow-y: auto; padding: 8px; }
    .chart-modal-bg.show { display: block; }
    .chart-sheet { max-width: 980px; margin: 0 auto; background: #0b0e14; color: #e6edf3; border: 1px solid #263147; border-radius: 14px; padding: 12px; }
    .cs-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; border-bottom: 1px solid #1f2937; padding-bottom: 8px; margin-bottom: 8px; }
    .cs-title { font-size: 16px; font-weight: 700; color: #fff; }
    .cs-sub { font-size: 11px; color: #8b949e; margin-top: 2px; }
    .cs-close { background: #334155; color: #fff; border: none; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 700; cursor: pointer; }
    .m-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
    .m-tab { border: 1px solid #334155; background: #141c2b; color: #94a3b8; padding: 8px 10px; border-radius: 9px; font-size: 13px; font-weight: 700; cursor: pointer; text-align: center; }
    .m-tab.active { background: #ffd60a; color: #0f172a; border-color: #ffd60a; }
    .verdict-banner { background: #161f30; border-left: 4px solid #ffd60a; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 12.5px; line-height: 1.55; }
    .hold-banner { background: #172554; border: 1px solid #3b82f6; color: #dbeafe; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 12.5px; line-height: 1.55; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; }
    .hold-banner.danger { background: #450a0a; border-color: #ef4444; color: #fecaca; }
    .hold-banner.profit { background: #422006; border-color: #eab308; color: #fef08a; }
    .kv-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 8px; }
    .kv { background: #141c2b; border: 1px solid #1f2a3e; padding: 6px; border-radius: 7px; text-align: center; }
    .kv .k { font-size: 10px; color: #8b949e; }
    .kv .v { font-size: 12.5px; font-weight: 700; margin-top: 2px; }
    .pane-box { background: #0e131d; border: 1px solid #1f2937; border-radius: 8px; margin-bottom: 8px; padding: 6px 8px; }
    .pane-txt { font-size: 11.5px; line-height: 1.45; margin-bottom: 4px; }
    .pane-bot { font-size: 11.5px; line-height: 1.45; margin-top: 4px; padding-top: 4px; border-top: 1px dashed #253046; }
    .c-main { height: 245px; width: 100%; }
    .c-sub { height: 145px; width: 100%; }
    .c-lights { height: 115px; width: 100%; }
    .c-rad { height: 155px; width: 100%; }

    .brief-card { background: #111827; border: 1px solid #243047; border-radius: 10px; padding: 11px 12px; margin-bottom: 9px; }
    .brief-hd { font-size: 13.5px; font-weight: 800; color: #ffd60a; margin-bottom: 6px; display: flex; align-items: center; justify-content: space-between; gap: 6px; }
    .brief-p { font-size: 13px; line-height: 1.65; color: #e2e8f0; margin: 0; }
    .brief-ul { margin: 0; padding-left: 18px; font-size: 12.8px; line-height: 1.65; color: #e2e8f0; }
    .brief-ul li { margin-bottom: 4px; }
    .b-good { color: #4ade80; font-weight: 700; }
    .b-warn { color: #fbbf24; font-weight: 700; }
    .b-bad { color: #f87171; font-weight: 700; }
    .b-hi { color: #38bdf8; font-weight: 700; }
    .intel-bar { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 8px; }
    .intel-btn { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 7px 11px; font-size: 12px; font-weight: 700; text-decoration: none; display: inline-flex; align-items: center; gap: 4px; cursor: pointer; }
    .intel-btn:hover { background: #334155; }
    .intel-alert { background: #3b1319; border: 1px solid #991b1b; color: #fecaca; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; line-height: 1.55; margin-bottom: 8px; }
    .v10-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
    .v10-pill { background: #141c2b; border: 1px solid #26354d; border-radius: 6px; padding: 4px 8px; font-size: 11.5px; color: #cbd5e1; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📋 V10.3 全天候五维正交 + 持仓回撤守护终端</h1>
        <div class="meta" id="metaLine">更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 9px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 全天候选股</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 一键去老王验资</button>
      <button class="btn btn-green" id="btnLocalRefresh" onclick="refreshLocalFourCharts()">🔄 刷新四图(免遥控)</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 批量加股</button>
      <button class="btn btn-gray" onclick="selectKickCandidates()">🧹 勾选待踢票</button>
      <button class="btn btn-red" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 批量删除</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
      <button class="btn btn-gray" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在用 V10.3 全天候引擎重算280天全量四图...')">☁️ 云端重算</button>
      <button class="btn btn-gray" onclick="openImportModal()">📋 手动粘贴</button>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>

    <div id="statusBar" class="status-bar"></div>
    <div id="holdAlarmBar" class="hold-alarm"></div>

    <!-- 4 个顶部数字卡片全部可点击筛选 -->
    <div class="cards">
      <div class="card card-buy" id="cardBuy" onclick="setViewTab('buy')">
        <div class="lbl">实操可买/强板</div>
        <div class="num c-green" id="cntBuy">0</div>
        <div class="hint">不含未启动底苗</div>
      </div>
      <div class="card card-wait" id="cardWait" onclick="setViewTab('wait')">
        <div class="lbl">竞价/早盘/待验</div>
        <div class="num c-blue" id="cntWait">0</div>
        <div class="hint">点击看待确认</div>
      </div>
      <div class="card card-kick" id="cardKick" onclick="setViewTab('kick')">
        <div class="lbl">老王不合/待踢</div>
        <div class="num c-red" id="cntKick">0</div>
        <div class="hint">点击看淘汰票</div>
      </div>
      <div class="card card-all" id="cardAll" onclick="setViewTab('all')">
        <div class="lbl">监控总池</div>
        <div class="num" id="cntTotal">0</div>
        <div class="hint">点击看全部</div>
      </div>
    </div>

    <div class="view-tabs">
      <button class="vtab vtab-gold" id="tabFocus" onclick="setViewTab('focus')">🏆 今日精选(可买Top3+强板2) (<span id="tCntFocus">0</span>)</button>
      <button class="vtab vtab-hold" id="tabHold" onclick="setViewTab('hold')">💼 我的持仓 (<span id="tCntHold">0</span>)</button>
      <button class="vtab" id="tabStrict" onclick="setViewTab('strict')">✅ 留池(实操+潜伏+待验+自选) (<span id="tCntStrict">0</span>)</button>
      <button class="vtab" id="tabDragon" onclick="setViewTab('dragon')">🚀 龙头强板 (<span id="tCntDragon">0</span>)</button>
      <button class="vtab" id="tabSeed" onclick="setViewTab('seed')">🟡 底部潜伏 (<span id="tCntSeed">0</span>)</button>
      <button class="vtab" id="tabManual" onclick="setViewTab('manual')">📌 我的手动自选 (<span id="tCntManual">0</span>)</button>
      <button class="vtab" id="tabAll" onclick="setViewTab('all')">📋 全部 (<span id="tCntAll">0</span>)</button>
    </div>

    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>
              <div class="stk-cell">
                <input type="checkbox" class="stk-chk" id="chkAll" onchange="toggleSelectAll(this.checked)">
                <span>股票（点名称看深度研判）</span>
              </div>
            </th>
            <th>客观总分</th>
            <th class="col-v98">严格赛道 / 精准宽基</th>
            <th>现价 / 涨幅</th>
            <th>换手 / 获利%</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘</th>
            <th>终筛裁决 / 持仓回撤守护</th>
            <th class="col-v98">V10.3指令 &amp; VCP/ER/抗跌</th>
            <th>低吸 / 突破</th>
            <th>高抛 / 止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      V10.3 已彻底静音选股钉钉提醒（钉钉仅由独立后台 hold_monitor.py 为持仓异动/高点回撤/破止损触发）；点每行或弹窗内「记入持仓」即可开启云端+券商条件单双轨风控。
    </div>
  </div>

  <!-- 双模式专业看盘弹窗（🧠大白话研判 | 📊四联图） -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <div class="chart-sheet" id="chartSheet"></div>
  </div>

  <!-- 录入/修改持仓成本与移动回撤线弹窗（z-index=160，彻底解决弹窗遮挡） -->
  <div class="modal-bg" id="holdModal">
    <div class="modal">
      <h3 id="holdModalTitle">💼 设置持仓成本与移动回撤线</h3>
      <p>保存后会同步到云端 <code>stock_pool.json</code>，后台 <b>hold_monitor.py</b> 会自动在盘中为你钉钉盯防：<b>上涨里程碑 / 高点移动回撤线 / 保本底线 / 破止损位</b>。</p>
      <label class="fld-lbl">1. 你的买入成本价（元）*</label>
      <input id="holdCostInput" type="number" step="0.001" placeholder="例如：9.76">
      <label class="fld-lbl">2. 最高价移动回撤止盈线（%，默认 3.5%）</label>
      <input id="holdDdInput" type="number" step="0.1" value="3.5" placeholder="浮盈超4%后，从最高点回落超过该比例立即钉钉报警">
      <label class="fld-lbl">3. 买入后最高价（可选，留空自动按成本与现价较大值起步）</label>
      <input id="holdPeakInput" type="number" step="0.001" placeholder="若前几天已买入且创过更高价，可手动填入">
      <div class="modal-actions">
        <button class="btn btn-red" onclick="clearHoldingCost()">清除持仓(已卖出)</button>
        <button class="btn btn-gray" onclick="closeModal('holdModal')">取消</button>
        <button class="btn btn-primary" onclick="saveHoldingCost()">保存并开启钉钉守护</button>
      </div>
    </div>
  </div>

  <!-- 删除确认弹窗 -->
  <div class="modal-bg" id="deleteModal">
    <div class="modal">
      <h3>🗑️ 确认移出关注池</h3>
      <p id="delConfirmText">确定移出选中的股票吗？</p>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('deleteModal')">取消</button>
        <button class="btn btn-red" id="btnConfirmDel" onclick="executeDelete()">确认删除</button>
      </div>
    </div>
  </div>

  <!-- 手动粘贴老王弹窗 -->
  <div class="modal-bg" id="importModal">
    <div class="modal">
      <h3>📋 手动粘贴老王数据（备用）</h3>
      <p>如未自动跳回，可粘贴多行内容（每行：<code>代码,明盘,暗盘</code>）：</p>
      <textarea id="importText" rows="6" placeholder="粘贴多行 代码,明盘,暗盘 ..."></textarea>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('importModal')">取消</button>
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并终筛</button>
      </div>
    </div>
  </div>

  <!-- 跑 V10.3 全天候选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V10.3 全天候零估算选股</h3>
      <p>选股完全静默不发钉钉（钉钉仅报持仓）；9:30-15:00 及盘后全畅通；<b>底/底启</b>豁免六灯；<b>手动自选与持仓股永久保留</b>：</p>
      <label class="chk-row"><input type="checkbox" id="chk3Act" checked> 条件一：真3图共振（强板 / 底启 / 中启 / 右侧）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Act" checked> 条件二：真2图共振（强板 / 底启 / 中启 / 右侧）</label>
      <label class="chk-row"><input type="checkbox" id="chk3Di" checked> 条件三：真3图同[底]抗跌潜伏（0灯豁免）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Di" checked> 条件四：真2图同[底]抗跌潜伏（0灯豁免）</label>
      <label class="chk-row" style="border-bottom:none;color:#b45309;font-weight:600;">
        <input type="checkbox" id="chkClearOldAuto" checked> 选股前先清空旧的自动选股（保留手动自选与持仓）
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即全天候选股</button>
      </div>
    </div>
  </div>

  <!-- 批量加股弹窗 -->
  <div class="modal-bg" id="addModal">
    <div class="modal">
      <h3>➕ 批量新增手动自选股（永不自动踢）</h3>
      <p>可一次输入多只，用空格、逗号或换行隔开。手动加入的票哪怕未过买点也会永久保留，由你自行决定删除：<br><b>贵州茅台 平安银行 000001</b></p>
      <textarea id="addInput" rows="4" placeholder="输入股票名称或6位代码..."></textarea>
      <input id="addGroup" type="text" value="手动自选" placeholder="分组名称（默认：手动自选）">
      <label class="chk-row" style="border-bottom:none;">
        <input type="checkbox" id="chkAutoLwAfterAdd" checked>
        入池并算完四图后，自动跳去老王补抓新股暗盘
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('addModal')">取消</button>
        <button class="btn btn-primary" id="btnDoAdd" onclick="submitAddStocks()">识别并加入</button>
      </div>
    </div>
  </div>

  <!-- 绑定钥匙弹窗 -->
  <div class="modal-bg" id="patModal">
    <div class="modal">
      <h3>⚙️ 绑定 GitHub 遥控钥匙（自动提纯）</h3>
      <p>粘贴你的 GitHub 个人钥匙（<code>ghp_</code> 开头，需勾选 <b>repo</b> 与 <b>workflow</b> 权限）。程序会自动剔除混入的中文或空格。</p>
      <input id="patInput" type="password" placeholder="粘贴 ghp_ 开头的遥控钥匙...">
      <div id="patTestResult" class="test-box"></div>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="clearPat()">清除</button>
        <button class="btn btn-teal" onclick="testRemoteConnection()">🔍 测试连接</button>
        <button class="btn btn-gray" onclick="closeModal('patModal')">取消</button>
        <button class="btn btn-primary" onclick="savePat()">保存钥匙</button>
      </div>
    </div>
  </div>

<script>
let REPO = "__REPO_FULL_NAME__";
if (!REPO || REPO.indexOf("/") === -1) {
  const hp = location.hostname.split(".");
  const pp = location.pathname.split("/").filter(Boolean);
  if (hp.length >= 3 && hp[1] === "github" && pp.length >= 1) {
    REPO = hp[0] + "/" + pp[0];
  }
}
const LW_CACHE_KEY = "DWL_LW_CACHE_V3";
const HOLD_CACHE_KEY = "DWL_HOLDINGS_V2";
const OLD_HOLD_KEY = "DWL_HOLDINGS_V1";
try { localStorage.removeItem("DWL_LW_CACHE_V1"); localStorage.removeItem("DWL_LW_CACHE_V2"); } catch (_) {}

let STATE = __INITIAL_DATA_JSON__;
if (!STATE.tech_date) STATE.tech_date = STATE.trade_date || "";
if (!STATE.lw_date) STATE.lw_date = STATE.trade_date || "";

let LIVE_MKT = { shPct: null, shClose: null, cybPct: null, zz1000Pct: null };

let CHARTS_MAP = {};
let CHARTS_LOADED = false;
let CHARTS_LOADING_PROMISE = null;
let AUTO_LIVE = true;
let LIVE_TIMER = null;
let LAST_LIVE_TIME = "等待刷新";
let LIVE_QUOTE_DATE = "";
let STALE_WARNED = false;
let SELECTED_CODES = new Set();
let PENDING_DEL_CODES = [];
let EDIT_HOLD_CODE = null;
let ACTIVE_CHARTS = [];
let OPEN_CHART_CODE = null;
let MODAL_TAB = "brief";
let VIEW_TAB = "strict";
let USER_CHOSE_TAB = false;

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function utf8ToB64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}
function b64ToUtf8(b64) {
  const bin = atob(b64.replace(/\s/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

function expectedVolRatioJs(m) {
  let r;
  if (m <= 5) r = 0.0325 + 0.0125 * m;
  else if (m <= 15) r = 0.095 + (m - 5) * 0.01;
  else if (m <= 30) r = 0.195 + (m - 15) * 0.007;
  else if (m <= 60) r = 0.30 + (m - 30) * 0.005;
  else if (m <= 120) r = 0.45 + (m - 60) * 0.002833;
  else if (m <= 180) r = 0.62 + (m - 120) * 0.0025;
  else r = 0.77 + (m - 180) * 0.003833;
  return Math.max(r, 0.045);
}

function getLiveTimeContext() {
  const bj = new Date(Date.now() + 8 * 3600000);
  const y = bj.getUTCFullYear();
  const mo = String(bj.getUTCMonth() + 1).padStart(2, "0");
  const d = String(bj.getUTCDate()).padStart(2, "0");
  const bjDate = `${y}-${mo}-${d}`;
  const dow = bj.getUTCDay();
  const hm = bj.getUTCHours() * 60 + bj.getUTCMinutes();
  const isWeekday = dow >= 1 && dow <= 5;
  const inSession = isWeekday && hm >= (9 * 60 + 25) && hm < (15 * 60);
  const isHoliday = Boolean(LIVE_QUOTE_DATE && LIVE_QUOTE_DATE < bjDate);

  if (inSession && !isHoliday) {
    let fromOpen = 240;
    if (hm < 9 * 60 + 30) fromOpen = 0;
    else if (hm <= 11 * 60 + 30) fromOpen = Math.max(1, hm - (9 * 60 + 30));
    else if (hm < 13 * 60) fromOpen = 120;
    else fromOpen = Math.min(240, 120 + (hm - 13 * 60));

    const phase = fromOpen <= 0 ? "CALL_AUCTION" : (fromOpen < 30 ? "EARLY_BAN" : (fromOpen < 210 ? "INTRADAY" : "TAIL_CONFIRM"));
    return { bjDate, timePhase: phase, volRatio: expectedVolRatioJs(fromOpen), isLive: true };
  }
  return { bjDate, timePhase: "AFTER_HOURS", volRatio: 1.0, isLive: false };
}

function sanitizePat(raw) {
  const s = String(raw || "").trim();
  const m = s.match(/(?:ghp|github_pat)_[A-Za-z0-9_]+/);
  if (m) return m[0];
  return s.replace(/[^\x21-\x7E]/g, "");
}
function getPat() {
  const raw = localStorage.getItem("DWL_GH_PAT") || "";
  const clean = sanitizePat(raw);
  if (raw && clean !== raw) localStorage.setItem("DWL_GH_PAT", clean);
  return clean;
}

function explainGhError(e) {
  const msg = String((e && e.message) || e || "");
  const st = e && e.status;
  if (st === 401 || /Bad credentials/i.test(msg)) return "钥匙无效、过期或已被 GitHub 自动作废，请重新生成勾选 repo+workflow 的钥匙";
  if (st === 403 || /Resource not accessible/i.test(msg)) return "钥匙权限不足（创建钥匙时必须同时勾选 repo 和 workflow 两项）";
  if (st === 404 || /Not Found/i.test(msg)) return `未找到目标资源（当前仓库：${REPO || "未识别"}），请检查工作流或钥匙权限`;
  if (st === 422) return "工作流输入参数不匹配，请确认仓库 .github/workflows/ 下的文件已更新";
  if (/Failed to fetch|NetworkError|Load failed/i.test(msg)) return "手机当前网络连不上 api.github.com（请检查网络/加速节点后重试）";
  return msg;
}

function showStatus(msg, level) {
  const el = document.getElementById("statusBar");
  el.innerHTML = msg;
  const cls = level === true || level === "err" ? " err" : (level === "warn" ? " warn" : "");
  el.className = "status-bar show" + cls;
}
function openModal(id) { document.getElementById(id).classList.add("show"); }
function closeModal(id) { document.getElementById(id).classList.remove("show"); }

function updateBindBtn() {
  document.getElementById("btnBind").textContent = getPat() ? "🔑 遥控已绑定" : "⚙️ 绑定遥控器";
}
function openPatModal() {
  document.getElementById("patInput").value = getPat();
  const box = document.getElementById("patTestResult");
  if (box) { box.style.display = "none"; box.innerHTML = ""; }
  openModal("patModal");
}
function savePat() {
  const clean = sanitizePat(document.getElementById("patInput").value);
  if (!clean || clean.length < 15) return alert("未识别到有效的英文数字钥匙（需 ghp_ 或 github_pat_ 开头）");
  localStorage.setItem("DWL_GH_PAT", clean);
  updateBindBtn();
  closeModal("patModal");
  showStatus("✅ 遥控钥匙已提纯并保存在本机！", false);
  syncLatestDataFromGh();
}
function clearPat() {
  localStorage.removeItem("DWL_GH_PAT");
  updateBindBtn();
  closeModal("patModal");
  showStatus("已清除本机保存的遥控钥匙。", false);
}
function requirePat() {
  if (!getPat()) {
    showStatus("⚠️ 该操作需要写入 GitHub，请先点「⚙️ 绑定遥控器」填入 ghp_ 钥匙。", "err");
    openPatModal();
    return false;
  }
  return true;
}

async function testRemoteConnection() {
  const box = document.getElementById("patTestResult");
  const clean = sanitizePat(document.getElementById("patInput").value || getPat());
  box.style.display = "block";
  if (!clean) {
    box.style.color = "#b91c1c";
    box.innerHTML = "❌ 请先在上方粘贴 ghp_ 开头的钥匙再测试。";
    return;
  }
  localStorage.setItem("DWL_GH_PAT", clean);
  updateBindBtn();
  box.style.color = "#1d4ed8";
  box.innerHTML = `⏳ 正在检测仓库 <b>${esc(REPO || "未知")}</b> 与工作流权限...`;
  try {
    const repoInfo = await ghReq("");
    const wf = await resolveWorkflowInfo();
    const canPush = repoInfo && repoInfo.permissions && repoInfo.permissions.push;
    box.style.color = "#15803d";
    box.innerHTML = `✅ 连接成功！<br>仓库：<b>${esc(repoInfo.full_name || REPO)}</b>（写入权：${canPush ? "正常" : "未知"}）<br>识别到工作流：<b>${esc(wf.name)}</b>（${esc(wf.path)}）`;
  } catch (e) {
    box.style.color = "#b91c1c";
    box.innerHTML = `❌ 检测失败：${esc(explainGhError(e))}`;
  }
}

// ==================== 持仓成本 + 高水位移动回撤线 + 保本上移 4层状态机 ====================
function getHoldCache() {
  let out = {};
  try {
    const raw2 = JSON.parse(localStorage.getItem(HOLD_CACHE_KEY) || "null");
    if (raw2 && typeof raw2 === "object") out = raw2;
  } catch (_) {}
  // 平滑迁移旧版 V1 缓存，不丢已录成本
  try {
    const raw1 = JSON.parse(localStorage.getItem(OLD_HOLD_KEY) || "null");
    if (raw1 && typeof raw1 === "object") {
      let migrated = false;
      Object.entries(raw1).forEach(([k, v]) => {
        if (!(k in out)) {
          if (v === -1) out[k] = { cleared: true };
          else if (Number(v) > 0) out[k] = { cost: Number(v), peak: Number(v), dd: 3.5 };
          migrated = true;
        }
      });
      if (migrated) saveHoldCache(out);
      localStorage.removeItem(OLD_HOLD_KEY);
    }
  } catch (_) {}
  return out;
}
function saveHoldCache(mapObj) {
  try { localStorage.setItem(HOLD_CACHE_KEY, JSON.stringify(mapObj || {})); } catch (_) {}
}

function evaluateHoldingAlert(r) {
  const cost = Number(r.hold_cost || 0);
  if (!(cost > 0)) return null;
  const ddLimit = Math.min(Math.max(Number(r.hold_dd_pct || 3.5), 1.0), 15.0);
  const price = Number(r.price || 0);
  const peak = Math.max(Number(r.hold_peak || 0), cost, price > 0 ? price : 0);
  const peakPnl = (peak - cost) / cost * 100.0;
  const ddFromPeak = (peak > 0 && price > 0) ? Math.max(0.0, (peak - price) / peak * 100.0) : 0.0;
  const trailPrice = peak * (1.0 - ddLimit / 100.0);

  if (!(price > 0)) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak: 0, trailPrice, pnl: 0, level: "ok", label: "🛡️ 持仓守防线", tip: "等待行情同步" };
  }
  const pnl = (price - cost) / cost * 100.0;
  const pStop = Number(r.price_stop || 0);
  const pSell = Number(r.price_sell || 0);
  const vwapHold = (r.vwap_hold !== false);

  // Layer 1: 保命硬止损 / 致命排雷
  if (r.has_fatal_risk) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: "🚨 持仓风控快走", tip: "触发破/炸/雷/落/阴/撤或核按，优先保命离场" };
  }
  if (pStop > 0 && price < pStop) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: `🚨 破止损位(${pStop.toFixed(2)})`, tip: "现价已跌破结构止损底线，纪律清仓不幻想" };
  }
  if (pnl <= -5.0) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: "🛑 触-5%硬止损", tip: `当前浮亏 ${pnl.toFixed(2)}%，严控单笔最大亏损` };
  }

  // Layer 2: 最高价移动回撤线（最高浮盈曾经 >= 4% 后启动追踪）
  if (peakPnl >= 4.0 && ddFromPeak >= ddLimit && !r.is_zt) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: pnl >= 0 ? "profit" : "danger",
      label: `⚠️ 触回撤线(-${ddFromPeak.toFixed(1)}%)`,
      tip: `较最高点 ${peak.toFixed(2)} 回撤超 ${ddLimit}%（线位 ${trailPrice.toFixed(2)}），保住剩余 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}% 利润立刻止盈！`
    };
  }

  // Layer 3: 保本底线保护（曾浮盈 >= 5% 后绝不允许盈利变亏损）
  if (peakPnl >= 5.0 && pnl <= 0.5 && !r.is_zt) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "danger",
      label: "🛡️ 触保本底线",
      tip: `最高曾浮盈 +${peakPnl.toFixed(1)}% 现已回落至成本附近，严禁盈利变亏损！`
    };
  }

  // Layer 4: 上涨里程碑 & 结构高抛提醒
  if (pSell > 0 && price >= pSell * 0.992 && !r.is_zt) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "profit",
      label: `💰 触高抛位(${pSell.toFixed(2)})`,
      tip: `浮盈 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}% 冲到结构强压，建议分批落袋减半，剩仓守回撤线 ${trailPrice.toFixed(2)}`
    };
  }
  if (pnl >= 8.0 && !vwapHold && !r.is_zt) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "profit",
      label: "💰 高盈破均止盈",
      tip: `浮盈 +${pnl.toFixed(1)}% 且跌破分时均价，先锁定一半利润`
    };
  }
  if (pnl >= 5.0) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "ok",
      label: `📈 浮盈+${pnl.toFixed(1)}%(保本)`,
      tip: `已脱离成本！止损上移至成本 ${cost.toFixed(2)} 保本｜回撤线 ${trailPrice.toFixed(2)}(高点${peak.toFixed(2)}-${ddLimit}%)`
    };
  }

  return {
    cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
    level: "ok",
    label: `🛡️ 持仓 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%`,
    tip: `成本 ${cost.toFixed(2)}｜止损 ${pStop > 0 ? pStop.toFixed(2) : "-"}｜回撤线 ${peakPnl >= 4 ? trailPrice.toFixed(2) : "浮盈4%激活"}`
  };
}

function openHoldModal(code) {
  const cStr = String(code).trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return;
  EDIT_HOLD_CODE = cStr;
  document.getElementById("holdModalTitle").textContent = `💼 持仓守护设置：${s.name}(${cStr})`;
  document.getElementById("holdCostInput").value = s.hold_cost > 0 ? s.hold_cost : "";
  document.getElementById("holdDdInput").value = s.hold_dd_pct > 0 ? s.hold_dd_pct : 3.5;
  document.getElementById("holdPeakInput").value = s.hold_peak > 0 ? s.hold_peak : "";
  openModal("holdModal");
}

async function syncHoldingToPool(code, costVal, peakVal, ddVal, holdDate) {
  if (!getPat() || !REPO) return { ok: false, err: "未绑定遥控钥匙" };
  try {
    await ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [];
      list.forEach(x => {
        if (String(x.code).trim() === code) {
          if (costVal > 0) {
            x.hold_cost = costVal;
            x.hold_peak = peakVal;
            x.hold_dd_pct = ddVal;
            x.hold_date = x.hold_date || holdDate;
            x.source = "manual";
          } else {
            delete x.hold_cost;
            delete x.hold_peak;
            delete x.hold_dd_pct;
            delete x.hold_date;
          }
        }
      });
      return list;
    }, costVal > 0 ? `设置持仓守护 ${code}` : `清除持仓 ${code}`, []);
    return { ok: true };
  } catch (e) {
    return { ok: false, err: explainGhError(e) };
  }
}

async function saveHoldingCost() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const costVal = parseFloat(document.getElementById("holdCostInput").value);
  if (isNaN(costVal) || costVal <= 0) return alert("请输入大于 0 的有效成本价");
  let ddVal = parseFloat(document.getElementById("holdDdInput").value);
  if (isNaN(ddVal) || ddVal < 1.0 || ddVal > 15.0) ddVal = 3.5;
  ddVal = Math.round(ddVal * 10) / 10;

  const code = EDIT_HOLD_CODE;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === code);
  const curPx = r ? Number(r.price || 0) : 0;
  const rawPeak = parseFloat(document.getElementById("holdPeakInput").value);
  const peakVal = Math.round(Math.max(costVal, curPx > 0 ? curPx : 0, (!isNaN(rawPeak) && rawPeak > 0) ? rawPeak : 0) * 1000) / 1000;
  const todayStr = getEffectiveTradeDate() || new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);

  const cache = getHoldCache();
  cache[code] = { cost: costVal, peak: peakVal, dd: ddVal, date: (r && r.hold_date) || todayStr };
  saveHoldCache(cache);
  if (r) {
    r.hold_cost = costVal;
    r.hold_peak = peakVal;
    r.hold_dd_pct = ddVal;
    r.hold_date = r.hold_date || todayStr;
    r.source = "manual";
  }
  closeModal("holdModal");
  recomputeAndSortAll();
  renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();
  showStatus(`⏳ 已记录 ${code} 持仓成本 ${costVal.toFixed(2)}（回撤线 ${ddVal}%），正在同步到云端开启钉钉后台守护...`, false);
  const res = await syncHoldingToPool(code, costVal, peakVal, ddVal, todayStr);
  const dOk = await persistStateToGitHub();
  if (res.ok && dOk) {
    showStatus(`✅ ${code} 持仓已同步云端（成本 ${costVal.toFixed(2)} / 最高价 ${peakVal.toFixed(2)} / 回撤线 ${ddVal}%），盘中后台将自动钉钉守护！`, false);
  } else {
    showStatus(`⚠️ ${code} 持仓已保存在本机，但云端同步失败（${esc(res.err || "未绑定遥控器")}），请先绑定遥控器并重存，否则后台钉钉无法读取！`, "warn");
  }
}

async function clearHoldingCost() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const code = EDIT_HOLD_CODE;
  const cache = getHoldCache();
  cache[code] = { cleared: true };
  saveHoldCache(cache);
  const r = (STATE.rows || []).find(x => String(x.code).trim() === code);
  if (r) {
    r.hold_cost = null;
    r.hold_peak = null;
    r.hold_dd_pct = null;
    r.hold_date = null;
  }
  closeModal("holdModal");
  recomputeAndSortAll();
  renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();
  showStatus(`⏳ 已在本机清除 ${code} 持仓标记，正在同步云端停止钉钉监控...`, false);
  const res = await syncHoldingToPool(code, 0, 0, 0, "");
  const dOk = await persistStateToGitHub();
  if (res.ok && dOk) {
    const c2 = getHoldCache();
    delete c2[code];
    saveHoldCache(c2);
    showStatus(`✅ 已彻底清除 ${code} 持仓并同步云端，后台不再监控该票。`, false);
  } else {
    showStatus(`⚠️ ${code} 持仓已在本机清除，但云端 stock_pool.json 未同步（${esc(res.err || "网络超时")}），请稍后再清一次。`, "warn");
  }
}

function getEffectiveTradeDate() {
  const ctx = getLiveTimeContext();
  if (LIVE_QUOTE_DATE) return LIVE_QUOTE_DATE;
  if (ctx.isLive) return ctx.bjDate;
  return String(STATE.trade_date || STATE.tech_date || "").trim();
}

function isRowStaleTech(r) {
  const td = String((r && r.tech_date) || STATE.tech_date || STATE.trade_date || "").trim();
  return Boolean(LIVE_QUOTE_DATE && td && LIVE_QUOTE_DATE > td);
}

function isRowIntradayBroken(r, ctx) {
  if (!ctx || !ctx.isLive || ctx.timePhase === "CALL_AUCTION" || isRowStaleTech(r)) return false;
  const tc = Number(r.tech_close || 0);
  const p = Number(r.price || 0);
  if (!(tc > 0) || !(p > 0)) return false;
  const validPools = ["DRAGON_BOARD", "BOTTOM_START", "MID_START", "RIGHT"];
  if (!validPools.includes(r.pool_type)) return false;
  if (r.pool_type === "DRAGON_BOARD" && p < tc * 0.992) return true;
  if ((p - tc) / tc <= -0.025) return true;
  return false;
}

function getLwCache() {
  const td = getEffectiveTradeDate();
  try {
    const obj = JSON.parse(localStorage.getItem(LW_CACHE_KEY) || "null");
    if (!obj || typeof obj !== "object") return {};
    if (td && obj.date && obj.date !== td) {
      localStorage.removeItem(LW_CACHE_KEY);
      return {};
    }
    return (obj.map && typeof obj.map === "object") ? obj.map : {};
  } catch (_) {
    return {};
  }
}
function saveLwCache(mapObj) {
  const td = getEffectiveTradeDate();
  try {
    localStorage.setItem(LW_CACHE_KEY, JSON.stringify({ date: td, map: mapObj || {} }));
  } catch (_) {}
}

function parseToWan(str) {
  if (str === null || str === undefined) return NaN;
  const s = String(str).trim().replace(/,/g, "");
  if (!s) return NaN;
  const n = parseFloat(s.replace(/[万亿元]/g, ""));
  if (isNaN(n)) return NaN;
  if (s.includes("亿")) return n * 10000;
  return n;
}
function fmtWanOrYi(valOrStr) {
  if (valOrStr === null || valOrStr === undefined || String(valOrStr).trim() === "") {
    return `<span style="color:#94a3b8;">-</span>`;
  }
  const s = String(valOrStr).trim();
  const n = parseToWan(s);
  if (isNaN(n)) return `<span>${esc(s)}</span>`;
  const cls = n > 0 ? "up" : (n < 0 ? "down" : "");
  const sign = n > 0 ? "+" : (n < 0 ? "-" : "");
  const absW = Math.abs(n);
  const outTxt = absW >= 10000 ? `${sign}${(absW / 10000).toFixed(2)}亿` : `${sign}${absW.toFixed(2)}万`;
  return `<span class="${cls}">${outTxt}</span>`;
}
function fmtSigned(v, suffix="") {
  if (v === null || v === undefined || isNaN(Number(v))) return "-";
  const n = Number(v);
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}${suffix}`;
}

function calcFinalRankScoreJs(r) {
  const base = Number(r.focus_score || 0);
  const mpW = parseToWan(r.lw_mingpan);
  const apW = parseToWan(r.lw_anpan);
  if (isNaN(mpW) && isNaN(apW)) return Math.round(base);

  const mp = isNaN(mpW) ? 0 : mpW;
  const ap = isNaN(apW) ? 0 : apW;
  const tot = mp + ap;
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0);
  const hasAmt = rawAmt > 0;
  const amt = Math.max(rawAmt, 1.0);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0;
  const totPct = hasAmt ? (tot / amt * 100.0) : 0.0;

  let lwScore = 0.0;
  if (mp > 0 && ap > 0) {
    if (hasAmt && totPct < 1.2) lwScore = Math.min(totPct * 4.0, 5.0);
    else lwScore = 15.0 + (hasAmt ? Math.min(totPct * 3.0, 20.0) : Math.min(tot / 200.0, 20.0));
  } else if (ap > 0 && mp <= 0) {
    if (hasAmt && apPct < 1.2) lwScore = Math.min(apPct * 3.0, 4.0);
    else if (tot >= 0) lwScore = 12.0 + (hasAmt ? Math.min(apPct * 2.5, 18.0) : Math.min(ap / 200.0, 18.0));
    else if (ap >= Math.abs(mp) * 0.65) lwScore = Math.min(4.0 + (hasAmt ? apPct * 1.2 : ap / 400.0), 12.0);
    else lwScore = -10.0;
  } else if (mp > 0 && ap < 0) {
    lwScore = -20.0;
  } else {
    lwScore = -15.0;
  }
  return Math.max(0, Math.min(100, Math.round(base + lwScore)));
}

function combineV98AndLaowang(r, ctx) {
  const isManual = (r.source === "manual") || (Number(r.hold_cost || 0) > 0);
  if (isRowStaleTech(r)) {
    if (isManual) return ["📌 自选·昨日图待重算", "新交易日已开盘，请点「☁️ 云端重算」更新今日四图后再判", true, 0];
    return ["⏳ 昨日图过期·待重算", "新交易日严禁拿昨日形态配今日老王，请点「☁️ 云端重算」", true, 0];
  }
  if (isRowIntradayBroken(r, ctx)) {
    if (isManual) return ["📌 自选·盘中大回撤", "现价较上次重算明显回落，旧买点已失效，请点「☁️ 云端重算」复核", true, 0];
    return ["⚠️ 盘中走坏·待重算", "现价较上午重算大幅回落，禁止沿用旧买点，请点「☁️ 云端重算」", true, 0];
  }
  if (r.has_fatal_risk) {
    if (isManual) return ["📌 自选保留·风控预警", "手动自选不自动踢｜触发破/炸/雷/落/阴/撤或低开核按，注意防险", true, 0];
    return ["❌ 踢出·风控排雷", "触发破/炸/雷/落/阴/撤或低开核按，无条件淘汰", false, 0];
  }
  if (ctx.timePhase === "CALL_AUCTION") {
    return ["🔔 9:25集合竞价·待开盘", "竞价期无K线实体，盯紧持仓防核按，9:30开盘走稳(建议9:35后)再选股", true, 0];
  }

  const timePhase = ctx.timePhase;
  const volRatio = ctx.volRatio;
  const vwapHold = (r.vwap_hold !== false);
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0);
  const hasAmt = rawAmt > 0;

  const mpW = parseToWan(r.lw_mingpan);
  const apW = parseToWan(r.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0;
  const ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0;
  const tot = mp + ap;

  const rScale = Math.max(Math.min(volRatio, 1.0), 0.25);
  const minResWan = Math.max(100.0, 250.0 * rScale);
  const minXiWan = Math.max(100.0, 250.0 * rScale);

  const amt = Math.max(rawAmt, 1.0);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0;
  const totPct = hasAmt ? (tot / amt * 100.0) : 0.0;

  let lwRes = false, lwXi = false, lwWeakNoise = false;
  if (hasAmt) {
    lwRes = hasLw && mp > 0 && ap > 0 && tot >= minResWan && totPct >= 1.2;
    lwXi = hasLw && ap > 0 && mp <= 0 && ap >= minXiWan && ap >= Math.abs(mp) * 0.65 && apPct >= 1.2;
    lwWeakNoise = hasLw && ap > 0 && !lwRes && !lwXi;
  } else {
    lwRes = hasLw && mp > 0 && ap > 0 && tot >= minResWan;
    lwXi = hasLw && ap > 0 && mp <= 0 && ap >= minXiWan && ap >= Math.abs(mp) * 0.65;
    lwWeakNoise = hasLw && ap > 0 && !lwRes && !lwXi;
  }
  const lwTrap = hasLw && mp > 0 && ap < 0;

  const pt = r.pool_type || "DIAG";
  const validPools = ["DRAGON_BOARD", "BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED"];
  if (!validPools.includes(pt)) {
    const tip = r.blocked_reason || "今日非新起爆买点(仅观望体检)";
    if (isManual) {
      if (lwRes || lwXi) {
        const lwTxt = lwRes ? "老王真明暗双入" : "老王真明砸暗吸";
        return ["📌 自选保留·暗盘观察", `手动自选不自动踢｜今日非新买点但${lwTxt}，继续盯盘`, true, 0];
      }
      if (lwTrap) return ["📌 自选保留·防诱多", "手动自选不自动踢｜今日非新买点且老王明拉暗砸，防回落", true, 0];
      return ["📌 自选保留·观望体检", `手动自选不自动踢｜${tip}`, true, 0];
    }
    return ["❌ 踢出·未过验证", `${tip}，不进入今日新买池`, false, 0];
  }

  const hitCnt = Number(r.hit_cnt || 0);
  const lights = Number(r.lights || 0);
  const basePos = Number(r.pos_pct || 0);
  const tag = r.hit_word || pt;

  const reject = (tAuto, tManual, reason) => {
    if (isManual) return [`📌 自选保留·${tManual}`, `手动自选不自动踢｜${reason}`, true, 0];
    return [`❌ 踢出·${tAuto}`, reason, false, 0];
  };

  if (timePhase === "EARLY_BAN") {
    if (!hasLw) return [`🔍 早盘异动·${tag}(待验/10点定)`, "9:30-10:00全天候选出票｜可先点老王验资或等10点确认", true, 0];
    if (lwTrap) return reject("早盘诱多", "早盘防诱多", "早盘冲高但老王明拉暗砸，严防高开套人");
    if ((lwRes || lwXi) && vwapHold) {
      const mode = lwRes ? "明暗共振" : "真暗吸";
      return [`🔍 早盘真资·${tag}(限5%试)`, `早盘${hitCnt}图[${tag}] + 老王${mode}且站均价｜最多极轻试5%，10点确认再加`, true, 5];
    }
    if (!vwapHold) return reject("早盘破均", "早盘破均价", "早盘已跌破分时均价，暂不试错");
    return [`🔍 早盘观察·${tag}(10点定)`, "早盘资金暂未达双卡门槛，先盯盘等10点后再定", true, 0];
  }

  if (!hasLw) {
    if (pt === "DRAGON_BOARD") return ["⏳ 待老王验资·强板", `${hitCnt}图[强板](${lights}灯)·需老王确认真封单`, true, 0];
    if (pt === "BOTTOM_START") return ["⏳ 待老王验资·底启", `${hitCnt}图[底启](0灯豁免)·需暗盘真吸才可买`, true, 0];
    if (pt === "BOTTOM_SEED") return ["⏳ 待老王验资·底", `${hitCnt}图[底](0灯豁免)·需真暗吸防接飞刀`, true, 0];
    if (pt === "MID_START") return ["⏳ 待老王验资·中启", `${hitCnt}图[中启]+4锁全过·需老王验资防派发`, true, 0];
    return [`⏳ 待老王验资·${tag}`, `${hitCnt}图[${tag}](${lights}灯)·点去老王终审`, true, 0];
  }

  const capIntraday = (p) => (timePhase === "INTRADAY" ? Math.max(5, Math.floor((p * 0.5) / 5) * 5) : p);
  const maxPct = Math.max(totPct, apPct).toFixed(1);
  const fmtPair = () => `明${mp >= 0 ? "+" : ""}${Math.round(mp)}/暗${ap >= 0 ? "+" : ""}${Math.round(ap)}万·占${maxPct}%`;

  if (pt === "DRAGON_BOARD") {
    if (lwRes || lwXi) {
      const mode = lwRes ? "明暗共振" : "真暗盘承接";
      const p = Math.min(Math.max(basePos, 10), 15);
      if (timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") {
        return [`🚀 龙头强板·可排板(${p}%)`, `${hitCnt}图优质板 + 老王${mode}(占${maxPct}%)｜可排/回封跟，破均撤`, true, p];
      }
      return [`🚀 龙头强板·明日接力(${p}%)`, `已封死强板 + 老王${mode}(占${maxPct}%)｜明平~+3%跟，高开>6%不追`, true, p];
    }
    if (lwTrap) return reject("诱多烂板", "强板防炸", "涨停但老王明拉暗砸，空仓慎排防次日低开");
    if (lwWeakNoise) return reject("板资偏弱", "强板量弱", `资金未过双卡(${fmtPair()})`);
    return reject("板资净出", "强板分歧", "涨停但老王双线净出，不建议排板");
  }

  if (pt === "BOTTOM_SEED") {
    if (lwXi || lwRes) {
      const mode = lwRes ? "明暗双入" : "真明砸暗吸";
      const p = capIntraday(10);
      const pfx = timePhase === "INTRADAY" ? "🟡 盘中潜伏" : "🟡 潜伏埋伏";
      return [`${pfx}·底+暗吸(${p}%)`, `${hitCnt}图[底] + 老王${mode}(暗占${apPct.toFixed(1)}%)，轻仓潜伏等底启`, true, p];
    }
    if (lwTrap) return reject("假底诱多", "底防诱多", "老王明拉暗砸，防二次探底");
    if (lwWeakNoise) return reject("假暗吸/量小", "底资不足", `未过双卡门槛(明${mp >= 0 ? "+" : ""}${Math.round(mp)}/暗${ap >= 0 ? "+" : ""}${Math.round(ap)}万·暗占${apPct.toFixed(1)}%)`);
    return reject("底无真资", "底待资金", "老王双线净出无吸筹，严防接飞刀");
  }

  if ((timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") && !vwapHold) {
    return reject("破分时均价", "跌破分时均价", "盘中/尾盘已跌破分时均价，严禁买进防回落");
  }

  if (pt === "BOTTOM_START") {
    if (lwRes || lwXi) {
      const mode = lwRes ? "明暗共振" : "真明砸暗吸";
      const p = capIntraday(hitCnt >= 3 ? 15 : 10);
      if (timePhase === "INTRADAY") return [`⚡ 盘中试错·底启(${p}%)`, `${hitCnt}图[底启] + 老王${mode}(占${maxPct}%)｜限半仓防回落，破今低撤`, true, p];
      return [`✅ 实操可买·底启(${p}%)`, `${hitCnt}图[底启](免六灯) + 老王${mode}(占${maxPct}%)，破今低必撤`, true, p];
    }
    if (lwTrap) return reject("底部诱多", "底启诱多", "底部拉阳但老王明拉暗砸，防一日游假启");
    if (lwWeakNoise) return reject("假暗吸/量弱", "底启资弱", `未过双卡门槛(${fmtPair()})`);
    return reject("假启无资", "底启无资", "老王双线净出无真金点火，淘汰");
  }

  if (pt === "MID_START") {
    if (lwRes) {
      const p = capIntraday(Math.min(Math.max(basePos, 15), 20));
      if (timePhase === "INTRADAY") return [`⚡ 盘中试错·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王明暗双入(占${totPct.toFixed(1)}%)｜限半仓防回落`, true, p];
      return [`🔥 实操优选·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王明暗双入(占${totPct.toFixed(1)}%)`, true, p];
    }
    if (lwXi) {
      const p = capIntraday(15);
      if (timePhase === "INTRADAY") return [`⚡ 盘中试错·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王真暗吸(占${apPct.toFixed(1)}%)｜限半仓防回落`, true, p];
      return [`✅ 实操可买·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王真暗吸承接(占${apPct.toFixed(1)}%)`, true, p];
    }
    if (lwTrap) return reject("中部派发", "中部诱多", "中部再启遇老王明拉暗砸，坚决不接盘");
    if (lwWeakNoise) return reject("中部资弱", "中部量不足", `未过双卡门槛(${fmtPair()})`);
    return reject("中部无资", "中部背离", "老王双线净出，中部无承接淘汰");
  }

  if (lwRes) {
    const p = capIntraday(Math.min(Math.max(basePos, 15), 25));
    if (timePhase === "INTRADAY") return [`⚡ 盘中试错·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王明暗双入(占${totPct.toFixed(1)}%)｜限半仓防回落`, true, p];
    return [`🔥 满血共振·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王明暗双入(占${totPct.toFixed(1)}%)`, true, p];
  }
  if (lwXi) {
    const p = capIntraday(Math.min(Math.max(basePos, 10), 20));
    if (timePhase === "INTRADAY") return [`⚡ 盘中试错·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王真暗吸(占${apPct.toFixed(1)}%)｜限半仓防回落`, true, p];
    return [`✅ 暗吸共振·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王真明砸暗吸(占${apPct.toFixed(1)}%)`, true, p];
  }
  if (lwTrap) return reject("高位诱多", "防诱多", "形态好看但老王明拉暗砸，严防追高被套");
  if (lwWeakNoise) return reject("假暗吸/量弱", "资金偏弱", `未过双卡门槛(${fmtPair()})`);
  return reject("资金背离", "资金背离", "技术达标但老王双线净出，淘汰");
}

function isDragonAction(r) { return (r.signal || "").includes("🚀"); }
function isBuyableAction(r) {
  const s = r.signal || "";
  return !s.includes("🚀") && !s.includes("🟡") && (s.includes("🔥") || s.includes("✅") || s.includes("⚡"));
}
function isSeedAction(r) { return (r.signal || "").includes("🟡"); }
function isRowBuy(r) { return isBuyableAction(r) || isDragonAction(r); }
function isRowWait(r) { const s = r.signal || ""; return s.includes("⏳") || s.includes("🔍") || s.includes("⚠️") || s.includes("🔔"); }
function isRowKick(r) { return (r.signal || "").includes("❌"); }
function isRowFocus(r) { return (r.buy_rank >= 1 && r.buy_rank <= 3) || (r.dragon_rank >= 1 && r.dragon_rank <= 2); }
function isRowHold(r) { return Number(r.hold_cost || 0) > 0; }

function tierGroupJs(r) {
  if (isRowBuy(r)) return 5;
  if (isSeedAction(r)) return 4;
  if (isRowWait(r)) return 3;
  if ((r.signal || "").includes("📌")) return 2;
  return 1;
}

function recomputeAndSortAll() {
  const ctx = getLiveTimeContext();
  STATE.time_phase = ctx.timePhase;
  STATE.vol_ratio = ctx.volRatio;
  const rows = STATE.rows || [];
  let anyStale = false;
  rows.forEach(r => {
    if (isRowStaleTech(r)) anyStale = true;
    const [sig, tip, keep, finalPos] = combineV98AndLaowang(r, ctx);
    r.signal = sig;
    r.signal_tip = tip;
    r.lw_keep = keep;
    r.final_pos = finalPos;
    r.rank_score = calcFinalRankScoreJs(r);
    r.buy_rank = 0;
    r.dragon_rank = 0;
    r._hold = evaluateHoldingAlert(r);
  });

  rows.sort((a, b) => {
    const ta = tierGroupJs(a), tb = tierGroupJs(b);
    if (tb !== ta) return tb - ta;
    if ((b.rank_score || 0) !== (a.rank_score || 0)) return (b.rank_score || 0) - (a.rank_score || 0);
    if (Number(b.hit_cnt || 0) !== Number(a.hit_cnt || 0)) return Number(b.hit_cnt || 0) - Number(a.hit_cnt || 0);
    if (Number(b.rr || 0) !== Number(a.rr || 0)) return Number(b.rr || 0) - Number(a.rr || 0);
    return Number(a.gain60 || 99) - Number(b.gain60 || 99);
  });

  let bRank = 1, dRank = 1;
  rows.forEach(r => {
    if (isBuyableAction(r) && bRank <= 3) r.buy_rank = bRank++;
    else if (isDragonAction(r) && dRank <= 3) r.dragon_rank = dRank++;
  });

  if (anyStale && !STALE_WARNED) {
    STALE_WARNED = true;
    showStatus(`⚠️ 检测到已跨入新交易日（${LIVE_QUOTE_DATE}），当前四图仍为 ${STATE.tech_date || "昨日"} 数据，已自动隔离防误买。请先点「☁️ 云端重算」或「🎯 全天候选股」！`, "warn");
  }

  if (!USER_CHOSE_TAB) {
    const hasFocus = rows.some(isRowFocus);
    VIEW_TAB = hasFocus ? "focus" : "strict";
  }
}

function mergeCachedLaowangIntoState() {
  const cache = getLwCache();
  const holdCache = getHoldCache();
  const rows = STATE.rows || [];
  let hasLwCnt = 0;
  let cacheChanged = false;
  let holdChanged = false;
  rows.forEach(r => {
    const code = String(r.code).trim();
    const hasRowLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "")
      || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
    if (hasRowLw) {
      cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan };
      cacheChanged = true;
      hasLwCnt++;
    } else if (cache[code]) {
      r.lw_mingpan = cache[code].mp;
      r.lw_anpan = cache[code].ap;
      hasLwCnt++;
    }

    const hc = holdCache[code];
    if (hc && hc.cleared) {
      r.hold_cost = null;
      r.hold_peak = null;
      r.hold_dd_pct = null;
      r.hold_date = null;
    } else if (Number(r.hold_cost || 0) > 0) {
      const mergedPeak = Math.max(Number(r.hold_peak || 0), Number(r.hold_cost), (hc && Number(hc.peak || 0)) || 0);
      const ddV = Number(r.hold_dd_pct || (hc && hc.dd) || 3.5);
      r.hold_peak = mergedPeak;
      r.hold_dd_pct = ddV;
      holdCache[code] = { cost: Number(r.hold_cost), peak: mergedPeak, dd: ddV, date: r.hold_date || (hc && hc.date) || "" };
      holdChanged = true;
    } else if (hc && Number(hc.cost || 0) > 0) {
      r.hold_cost = Number(hc.cost);
      r.hold_peak = Math.max(Number(hc.peak || 0), Number(hc.cost));
      r.hold_dd_pct = Number(hc.dd || 3.5);
      r.hold_date = hc.date || "";
      r.source = "manual";
    }
  });
  if (cacheChanged) saveLwCache(cache);
  if (holdChanged) saveHoldCache(holdCache);
  STATE.lw_status = hasLwCnt > 0 ? `老王 ${hasLwCnt}/${rows.length}` : "待抓老王";
  recomputeAndSortAll();
}

function updateFilterHighlights() {
  const cardMap = { buy: "cardBuy", wait: "cardWait", kick: "cardKick", all: "cardAll" };
  Object.entries(cardMap).forEach(([k, id]) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", VIEW_TAB === k);
  });
  const tabMap = { focus: "tabFocus", hold: "tabHold", strict: "tabStrict", dragon: "tabDragon", seed: "tabSeed", manual: "tabManual", all: "tabAll" };
  Object.entries(tabMap).forEach(([k, id]) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", VIEW_TAB === k);
  });
}

function setViewTab(tab) {
  USER_CHOSE_TAB = true;
  VIEW_TAB = tab;
  updateFilterHighlights();
  renderTable();
}

function getVisibleRows() {
  const rows = STATE.rows || [];
  if (VIEW_TAB === "focus") return rows.filter(isRowFocus);
  if (VIEW_TAB === "hold") return rows.filter(isRowHold);
  if (VIEW_TAB === "buy") return rows.filter(isRowBuy);
  if (VIEW_TAB === "wait") return rows.filter(isRowWait);
  if (VIEW_TAB === "kick") return rows.filter(isRowKick);
  if (VIEW_TAB === "dragon") return rows.filter(r => r.pool_type === "DRAGON_BOARD" || isDragonAction(r));
  if (VIEW_TAB === "seed") return rows.filter(r => r.pool_type === "BOTTOM_SEED" || isSeedAction(r));
  if (VIEW_TAB === "manual") return rows.filter(r => r.source === "manual");
  if (VIEW_TAB === "strict") return rows.filter(r => r.lw_keep === true);
  return rows;
}

async function ensureChartsLoaded(forceReload=false) {
  if (CHARTS_LOADED && !forceReload) return CHARTS_MAP;
  if (CHARTS_LOADING_PROMISE && !forceReload) return CHARTS_LOADING_PROMISE;
  CHARTS_LOADING_PROMISE = (async () => {
    try {
      const resp = await fetch("./charts.json?_=" + Date.now(), { cache: "no-store" });
      if (resp.ok) {
        const c = await resp.json();
        if (c && typeof c === "object") {
          CHARTS_MAP = c;
          CHARTS_LOADED = true;
          return CHARTS_MAP;
        }
      }
    } catch (_) {}
    if (getPat() && REPO) {
      try {
        const { data: chData } = await ghGetJsonFile("docs/charts.json");
        if (chData && typeof chData === "object") {
          CHARTS_MAP = chData;
          CHARTS_LOADED = true;
        }
      } catch (_) {}
    }
    return CHARTS_MAP;
  })();
  try {
    return await CHARTS_LOADING_PROMISE;
  } finally {
    CHARTS_LOADING_PROMISE = null;
  }
}

async function refreshLocalFourCharts() {
  const btn = document.getElementById("btnLocalRefresh");
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 刷新中..."; }
  try {
    try {
      const r1 = await fetch("./data.json?_=" + Date.now(), { cache: "no-store" });
      if (r1.ok) {
        const d = await r1.json();
        if (d && Array.isArray(d.rows)) {
          STATE = d;
          if (!STATE.tech_date) STATE.tech_date = STATE.trade_date || "";
          if (!STATE.lw_date) STATE.lw_date = STATE.trade_date || "";
          STALE_WARNED = false;
        }
      }
    } catch (_) {}
    await ensureChartsLoaded(true);
    mergeCachedLaowangIntoState();
    refreshLiveQuotes(true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "🔄 刷新四图(免遥控)"; }
  }
}

function goFetchLaowang(customCodes) {
  const rows = STATE.rows || [];
  const codes = Array.isArray(customCodes) && customCodes.length
    ? customCodes.map(c => String(c).trim()).filter(Boolean)
    : rows.map(r => String(r.code).trim()).filter(Boolean);
  if (!codes.length) return alert("当前股票池为空，请先选股或加股");
  const backUrl = location.origin + location.pathname;
  const target = `https://stock.ossec.cn/tools#dwl_codes=${encodeURIComponent(codes.join(","))}&dwl_back=${encodeURIComponent(backUrl)}`;
  showStatus(`🚀 正在携带 ${codes.length} 只股票前往老王极速抓取暗盘...`, false);
  location.href = target;
}

function openImportModal() {
  document.getElementById("importText").value = "";
  openModal("importModal");
}

async function ghReq(path, method="GET", body=null) {
  const pat = getPat();
  if (!pat) throw new Error("未绑定遥控钥匙");
  if (!REPO || REPO.indexOf("/") === -1) throw new Error("未识别到 GitHub 仓库名");
  const suffix = path ? "/" + path.replace(/^\/+/, "") : "";
  const sep = suffix.includes("?") ? "&" : "?";
  const url = `https://api.github.com/repos/${REPO}${suffix}${method === "GET" ? sep + "_=" + Date.now() : ""}`;
  const opts = {
    method,
    headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json" }
  };
  if (body) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(url, opts);
  if (resp.status === 204) return {};
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.message || ("HTTP " + resp.status));
    err.status = resp.status;
    throw err;
  }
  return data;
}

async function resolveWorkflowInfo() {
  const res = await ghReq("actions/workflows");
  const wfs = (res.workflows || []).filter(w => w.state === "active");
  if (!wfs.length) throw new Error("仓库 .github/workflows/ 下没有已启用的工作流文件");
  const exact = wfs.find(w => (w.path || "").endsWith("/system.yml"));
  if (exact) return exact;
  const byName = wfs.find(w => /V9\.8|V9\.9|V10|选股|盯盘/i.test(w.name || ""));
  if (byName) return byName;
  return wfs[0];
}

async function ghGetJsonFile(filePath) {
  const res = await ghReq(`contents/${filePath}?ref=main`);
  return { sha: res.sha, data: JSON.parse(b64ToUtf8(res.content)) };
}
async function ghPutFile(filePath, contentB64, message, sha=null) {
  const payload = { message, content: contentB64, branch: "main" };
  if (sha) payload.sha = sha;
  return await ghReq(`contents/${filePath}`, "PUT", payload);
}
async function ghUpdateJsonWithRetry(filePath, modifierFn, commitMsg, defaultVal=[]) {
  for (let attempt = 0; attempt < 2; attempt++) {
    let sha = null;
    let data = defaultVal;
    try {
      const res = await ghGetJsonFile(filePath);
      sha = res.sha;
      data = res.data;
    } catch (e) {
      if (e.status !== 404) throw e;
    }
    const nextData = modifierFn(data);
    try {
      await ghPutFile(filePath, utf8ToB64(JSON.stringify(nextData, null, 2)), commitMsg, sha);
      return nextData;
    } catch (e) {
      if (e.status === 409 && attempt === 0) continue;
      throw e;
    }
  }
}

async function persistStateToGitHub() {
  if (!getPat() || !REPO) return false;
  try {
    const cleanRows = (STATE.rows || []).map(r => {
      const copy = Object.assign({}, r);
      delete copy._hold;
      return copy;
    });
    const cleanState = Object.assign({}, STATE, { rows: cleanRows });
    await ghUpdateJsonWithRetry("docs/data.json", () => cleanState, "同步看板最新状态", {});
    return true;
  } catch (e) {
    console.log("同步data.json失败:", e.message);
    return false;
  }
}

async function importLaowangText(raw, isAuto) {
  const rows = STATE.rows || [];
  const mapByCode = {};
  rows.forEach(r => { mapByCode[String(r.code).trim()] = r; });
  const cache = getLwCache();

  let matched = 0;
  String(raw || "").split(/[\r\n;]+/).forEach(line => {
    const clean = line.trim();
    if (!clean) return;
    const parts = clean.split(/[\s,，\t]+/);
    const code = (parts[0] || "").trim();
    const r = mapByCode[code];
    if (!r) return;
    const mpStr = (parts[1] || "").trim();
    const apStr = (parts[2] || "").trim();
    if (mpStr && mpStr !== "ERR") r.lw_mingpan = mpStr;
    if (apStr && apStr !== "ERR") r.lw_anpan = apStr;
    cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan };
    matched++;
  });

  if (matched > 0) {
    STATE.lw_date = getEffectiveTradeDate();
    saveLwCache(cache);
    recomputeAndSortAll();
    const anyStale = rows.some(isRowStaleTech);
    const focusCnt = rows.filter(isRowFocus).length;
    if (focusCnt > 0 && !anyStale) {
      VIEW_TAB = "focus";
      USER_CHOSE_TAB = true;
    }
    const totalLw = rows.filter(r => r.lw_mingpan != null || r.lw_anpan != null).length;
    const kickCnt = rows.filter(isRowKick).length;
    const buyCnt = rows.filter(isRowBuy).length;
    STATE.lw_status = `老王 ${totalLw}/${rows.length}`;
    STATE.update_time = new Date().toTimeString().slice(0, 5);
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const tip = cloudSaved ? "并已同步云端与本机" : "并已保存在本机";
    if (anyStale) {
      showStatus(`⚠️ 已保存 ${matched} 只老王数据${tip}，但四图仍为 ${STATE.tech_date} 旧数据，请点「☁️ 云端重算」更新今日四图后即可出精选！`, "warn");
    } else {
      const kickHint = kickCnt > 0 ? ` 筛出 ${kickCnt} 只待踢票（点「🧹 勾选待踢票」清理）。` : "";
      showStatus(`✅ ${isAuto ? "老王终筛完成！" : "导入并终筛完成！"}更新 ${matched} 只 → 今日精选 ${focusCnt} 只（可买/强板 ${buyCnt} 只）${tip}。${kickHint}`, false);
    }
  }
  return matched;
}

async function applyBatchImport() {
  const raw = document.getElementById("importText").value.trim();
  if (!raw) return alert("请先粘贴老王数据");
  const matched = await importLaowangText(raw, false);
  if (matched > 0) closeModal("importModal");
  else alert("未匹配到监控池股票代码，请检查格式：代码,明盘,暗盘");
}

async function receiveLaowangFromHash() {
  const h = location.hash || "";
  if (!h.includes("dwl_lw=")) return false;
  const params = new URLSearchParams(h.replace(/^#/, ""));
  const payload = params.get("dwl_lw") || "";
  try { history.replaceState(null, "", location.pathname + location.search); } catch (_) {}
  if (!payload) return false;
  return (await importLaowangText(payload, true)) > 0;
}

function updateSelectUI() {
  const rows = STATE.rows || [];
  const validSet = new Set(rows.map(r => String(r.code).trim()));
  for (const c of Array.from(SELECTED_CODES)) if (!validSet.has(c)) SELECTED_CODES.delete(c);
  const cnt = SELECTED_CODES.size;
  const btn = document.getElementById("btnBatchDel");
  if (btn) btn.textContent = cnt > 0 ? `🗑️ 批量删除(${cnt})` : "🗑️ 批量删除";
  const vis = getVisibleRows();
  const chkAll = document.getElementById("chkAll");
  if (chkAll) chkAll.checked = vis.length > 0 && vis.every(r => SELECTED_CODES.has(String(r.code).trim()));
}
function toggleRowSelect(code, checked) {
  const c = String(code).trim();
  if (checked) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c);
  updateSelectUI();
}
function toggleSelectAll(checked) {
  const vis = getVisibleRows();
  vis.forEach(r => {
    const c = String(r.code).trim();
    if (checked) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c);
  });
  document.querySelectorAll(".row-chk").forEach(el => { el.checked = checked; });
  updateSelectUI();
}
function selectKickCandidates() {
  SELECTED_CODES.clear();
  const rows = STATE.rows || [];
  rows.forEach(r => {
    if (isRowKick(r) && r.source !== "manual" && !isRowHold(r)) SELECTED_CODES.add(String(r.code).trim());
  });
  if (SELECTED_CODES.size > 0) {
    USER_CHOSE_TAB = true;
    VIEW_TAB = "kick";
    updateFilterHighlights();
    renderTable();
    showStatus(`🧹 已自动勾选 ${SELECTED_CODES.size} 只待踢淘汰票（手动自选与持仓股已全程保护未勾选），核对后点「🗑️ 批量删除」即可清理。`, false);
  } else {
    renderTable();
    showStatus("✅ 当前没有待踢的自动选股淘汰票。", false);
  }
}

function openSingleDeleteModal(code, name) {
  if (!requirePat()) return;
  PENDING_DEL_CODES = [String(code).trim()];
  document.getElementById("delConfirmText").innerHTML = `确定将 <b>${esc(name)}(${esc(code)})</b> 移出关注清单吗？`;
  openModal("deleteModal");
}
function openBatchDeleteModal() {
  if (!requirePat()) return;
  const list = Array.from(SELECTED_CODES);
  if (!list.length) return showStatus("ℹ️ 请先勾选股票左侧方框（或点「🧹 勾选待踢票」），再点批量删除。", false);
  PENDING_DEL_CODES = list;
  const names = (STATE.rows || [])
    .filter(r => SELECTED_CODES.has(String(r.code).trim()))
    .map(r => `${r.name}(${r.code})`);
  const preview = names.slice(0, 6).join("、") + (names.length > 6 ? ` 等共 ${names.length} 只` : "");
  document.getElementById("delConfirmText").innerHTML = `确定批量移出以下 <b>${list.length}</b> 只股票吗？<br><span style="color:#0f172a;">${esc(preview)}</span>`;
  openModal("deleteModal");
}
async function executeDelete() {
  if (!PENDING_DEL_CODES.length) return closeModal("deleteModal");
  const delSet = new Set(PENDING_DEL_CODES);
  const btn = document.getElementById("btnConfirmDel");
  btn.disabled = true; btn.textContent = "删除中...";
  showStatus(`正在移出 ${delSet.size} 只股票...`, false);
  try {
    await ghUpdateJsonWithRetry(
      "stock_pool.json",
      pool => (Array.isArray(pool) ? pool.filter(x => !delSet.has(String(x.code).trim())) : []),
      `网页删除股票 ${delSet.size} 只`,
      []
    );
    STATE.rows = (STATE.rows || []).filter(r => !delSet.has(String(r.code).trim()));
    const cache = getLwCache();
    const hCache = getHoldCache();
    delSet.forEach(c => { delete cache[c]; delete hCache[c]; SELECTED_CODES.delete(c); });
    saveLwCache(cache);
    saveHoldCache(hCache);
    recomputeAndSortAll();
    renderTable();
    closeModal("deleteModal");
    await persistStateToGitHub();
    showStatus(`✅ 已移出 ${delSet.size} 只股票并同步云端保存！`, false);
  } catch (e) {
    closeModal("deleteModal");
    showStatus(`❌ 删除失败：${esc(explainGhError(e))}`, "err");
  } finally {
    btn.disabled = false; btn.textContent = "确认删除"; PENDING_DEL_CODES = [];
  }
}

// ==================== 🧠 V10.3 零估算大白话研判 + 移动回撤线与券商条件单预案 ====================
function buildMktMoodHtml() {
  if (LIVE_MKT.shPct !== null && LIVE_MKT.zz1000Pct !== null) {
    const sh = LIVE_MKT.shPct, z1000 = LIVE_MKT.zz1000Pct, cyb = LIVE_MKT.cybPct;
    const idxBar = `上证 <span class="${sh >= 0 ? 'b-bad' : 'b-good'}">${sh >= 0 ? '+' : ''}${sh.toFixed(2)}%</span> ｜ 创业板 <span class="${(cyb||0) >= 0 ? 'b-bad' : 'b-good'}">${(cyb||0) >= 0 ? '+' : ''}${(cyb||0).toFixed(2)}%</span> ｜ 中证1000 <span class="${z1000 >= 0 ? 'b-bad' : 'b-good'}">${z1000 >= 0 ? '+' : ''}${z1000.toFixed(2)}%</span>`;
    let mood = "";
    if (sh >= 0.8 && z1000 >= 1.2) mood = "大盘与中小盘齐涨，属于<span class='b-good'>普涨顺风局</span>，但普涨日次日极易分化，只干前排最硬的 Top3。";
    else if (sh >= 0.3 && z1000 <= -0.3) mood = "典型的<span class='b-warn'>拉权重、砸小盘（抽血行情）</span>！指数红着但题材股挨揍，千万别追高。";
    else if (sh <= -0.3 && z1000 >= 0.4) mood = "指数压着但中小盘题材活跃，属于<span class='b-hi'>轻指数重个股的游资行情</span>，重点看有独立抗跌和老王暗吸的票。";
    else if (sh <= -1.0 || z1000 <= -1.5) mood = "大盘与题材都在<span class='b-bad'>泥沙俱下（冰点/恐慌）</span>，系统性补跌风险极大，管住手控轻仓。";
    else mood = "市场处于<span class='b-warn'>存量震荡分化期</span>，轮动快，只做老王真金进场+筹码锁死的票。";
    return `${idxBar}<br>${mood}`;
  }
  return `当前大盘环境：<b>${esc(STATE.env || "正常")}</b>（上证 ${esc(STATE.sh_pct || "--")}%），等待 15 秒实时情绪同步。`;
}

function buildHoldBannerHtml(s) {
  const h = s._hold || evaluateHoldingAlert(s);
  if (!h) {
    return `<div id="csHoldBanner" class="hold-banner" style="background:#111827;border-color:#263147;color:#94a3b8;">
      <span>💼 未录入持仓成本（点右侧记入成本与回撤线，开启云端后台钉钉专属守护）</span>
      <button class="btn-mini btn-hold" onclick="openHoldModal('${esc(s.code)}')">记入持仓</button>
    </div>`;
  }
  const cls = h.level === "danger" ? "danger" : (h.level === "profit" ? "profit" : "");
  const pnlTxt = `${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(2)}%`;
  const trailTxt = h.peakPnl >= 4.0
    ? `回撤线 <b>${h.trailPrice.toFixed(2)}</b>(高点${h.peak.toFixed(2)}-${h.ddLimit}%)`
    : `最高 ${h.peak.toFixed(2)} · 浮盈4%激活回撤线(-${h.ddLimit}%)`;
  return `<div id="csHoldBanner" class="hold-banner ${cls}">
    <div><b>${esc(h.label)}</b> ｜ 成本 ${h.cost.toFixed(2)} ｜ 浮盈 <b>${pnlTxt}</b> ｜ ${trailTxt}<br><span style="font-size:11.5px;opacity:0.92;">${esc(h.tip)}</span></div>
    <button class="btn-mini btn-hold has-pos" onclick="openHoldModal('${esc(s.code)}')">改成本/回撤线</button>
  </div>`;
}

function buildHoldingStrategyCardHtml(s) {
  const h = s._hold || evaluateHoldingAlert(s);
  const price = Number(s.price || 0);
  const pStop = Number(s.price_stop || 0);
  const pSell = Number(s.price_sell || 0);
  const basePx = h ? h.cost : price;
  const ddPct = h ? h.ddLimit : 3.5;

  if (!(basePx > 0)) return "";
  const stopPx = (pStop > 0 && pStop < basePx) ? pStop : (basePx * 0.95);
  const beTrigger = basePx * 1.05;
  const trailActTrigger = basePx * 1.04;
  const sellTarget = (pSell > basePx) ? pSell : (basePx * 1.08);

  if (h) {
    const peak = h.peak;
    const trailPx = h.trailPrice;
    const isTrailActive = h.peakPnl >= 4.0;
    const isBeActive = h.peakPnl >= 5.0;
    return `
      <div class="brief-card" style="border-left:4px solid #38bdf8;">
        <div class="brief-hd"><span>🛡️ 持仓高水位回撤守护 & 券商条件单挂单参数</span><span style="font-size:11px;color:#38bdf8;">钉钉后台已接管</span></div>
        <ul class="brief-ul">
          <li><b>① 初始保命止损线：</b>当前结构止损 <b>${stopPx.toFixed(2)}</b>（或浮亏 -5% = <b>${(basePx * 0.95).toFixed(2)}</b>），跌破绝不扛单。</li>
          <li><b>② 保本上移线（+5% = ${beTrigger.toFixed(2)}）：</b>${isBeActive ? `<span class="b-good">✅ 已激活！</span>最高曾盈 +${h.peakPnl.toFixed(1)}%，止损底线已强制上移至成本 <b>${basePx.toFixed(2)}</b>，严禁盈利变亏损！` : `尚未触发；一旦涨破 <b>${beTrigger.toFixed(2)}</b> 立刻把止损上移到成本价 <b>${basePx.toFixed(2)}</b> 保本，不卖飞也不做电梯。`}</li>
          <li><b>③ 高点移动回撤线（-${ddPct}%）：</b>当前记录最高价 <b>${peak.toFixed(2)}</b>，${isTrailActive ? `已激活动态回撤止盈位 <b class="b-warn">${trailPx.toFixed(2)}</b>（当前已回撤 ${h.ddFromPeak.toFixed(1)}%），跌破即锁定利润！` : `待浮盈过 +4%（<b>${trailActTrigger.toFixed(2)}</b>）自动激活，从最高点回撤超 <b>${ddPct}%</b> 立即钉钉报警。`}</li>
          <li><b>④ 券商 APP 毫秒级双保险（建议 15 秒挂好）：</b>GitHub 后台巡检有 5~10 分钟延迟，防闪崩请直接在券商 APP 挂两张免费单：<br>
            <span class="b-hi">• 止损条件单：</span>跌破 <b>${(isBeActive ? basePx : stopPx).toFixed(2)}</b> 自动提醒/卖出；<br>
            <span class="b-hi">• 回落卖出单：</span>${isTrailActive ? `最新价从最高 <b>${peak.toFixed(2)}</b> 回落 <b>${ddPct}%</b>（触及 <b>${trailPx.toFixed(2)}</b>）卖出` : `涨至 <b>${beTrigger.toFixed(2)}</b> 以上后，拐头回落 <b>${ddPct}%</b> 自动卖出`}（冲 <b>${sellTarget.toFixed(2)}</b> 压力位可先止盈一半）。
          </li>
        </ul>
      </div>
    `;
  }

  return `
    <div class="brief-card" style="border-left:4px solid #38bdf8;">
      <div class="brief-hd"><span>🛡️ 若在现价(${basePx.toFixed(2)})买入 · 持仓回撤与条件单预案</span><span style="font-size:11px;color:#94a3b8;">买后点上方「记入持仓」自动盯</span></div>
      <ul class="brief-ul">
        <li><b>切忌涨 1%~2% 就乱动卖飞：</b>不盯微幅波动，买入后只守 4 条硬线——<b>初始止损 ${stopPx.toFixed(2)}</b> / <b>+5%保本线 ${beTrigger.toFixed(2)}</b> / <b>压力高抛 ${sellTarget.toFixed(2)}</b> / <b>高点移动回撤 -${ddPct}%</b>。</li>
        <li><b>双轨最优执行法：</b>买完后立刻点上方「<b>记入持仓</b>」让 GitHub 后台自动追踪最高价推钉钉；同时在券商 APP 顺手挂上「<b>跌破 ${stopPx.toFixed(2)} 止损</b>」+「<b>涨破 ${beTrigger.toFixed(2)} 后回落 ${ddPct}% 卖出</b>」免费条件单，兼顾毫秒防闪崩与吃满主升浪。</li>
      </ul>
    </div>
  `;
}

function buildPlainBriefHtml(s) {
  const ctx = getLiveTimeContext();
  const stale = isRowStaleTech(s);
  const broken = isRowIntradayBroken(s, ctx);
  const code = String(s.code).trim();
  const pt = s.pool_type || "DIAG";
  const gain60 = s.gain60 != null ? Number(s.gain60) : null;
  const winner = s.winner != null ? Number(s.winner) : null;
  const scr = s.scr != null ? Number(s.scr) : null;
  const rr = s.rr != null ? Number(s.rr) : null;
  const alphaId = s.alpha_id != null ? Number(s.alpha_id) : (s.alpha_hy != null ? Number(s.alpha_hy) : null);
  const downRes = s.down_res != null ? Number(s.down_res) : null;
  const vcr = s.vcr != null ? Number(s.vcr) : null;
  const er10 = s.er10 != null ? Number(s.er10) : null;
  const beta20 = s.beta20 != null ? Number(s.beta20) : null;
  const peerName = s.peer_name || s.hy_name || "精准宽基";
  const lights = Number(s.lights || 0);
  const rawAmt = Number(s.raw_amt_wan || s.amt_wan || 0);
  const mpW = parseToWan(s.lw_mingpan);
  const apW = parseToWan(s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0;
  const ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0;
  const tot = mp + ap;
  const apPct = rawAmt > 0 ? (ap / rawAmt * 100) : 0;
  const totPct = rawAmt > 0 ? (tot / rawAmt * 100) : 0;
  const isLoss = String(s.c4_top || "").includes("[亏查F10]");
  const vwapHold = (s.vwap_hold !== false);
  const isBottomStyle = (pt === "BOTTOM_START" || pt === "BOTTOM_SEED");

  let headline = "", summary = "";
  if (stale) {
    headline = "⏳ 昨日四图已过期 · 严禁拿旧图配今日资金瞎买";
    summary = `行情已经跨入新交易日（${LIVE_QUOTE_DATE}），但四联图和支撑压力位还停留在 ${s.tech_date || STATE.tech_date}。请先点顶部「☁️ 云端重算」更新今日结构。`;
  } else if (broken) {
    headline = "⚠️ 盘中走势已大幅回撤 · 上午旧买点已熔断失效";
    summary = `上次云端重算时现价为 ${s.tech_close}，当前已回落至 ${Number(s.price || 0).toFixed(2)}，盘口承接明显转弱。系统已自动熔断拦截旧买点，请点「☁️ 云端重算」核实最新形态后再做决定。`;
  } else if (s.has_fatal_risk) {
    headline = "🛑 触发致命排雷信号 · 防守第一，管住手别抄底";
    summary = `这票已经亮出风控排雷柱（破位/炸板/高换出货/连阴割肉/竞价核按），空仓绝不伸手接飞刀；持仓反抽不过均价或破止损位 ${s.price_stop || "-"} 立刻走。`;
  } else if (ctx.timePhase === "CALL_AUCTION") {
    headline = "🔔 9:25 集合竞价期 · 先盯持仓防核按，开盘再看买点";
    summary = "集合竞价期间尚未形成连续 K 线波动，系统已对持仓股开启低开核按钮监控，新开仓请等 9:30 开盘走稳（建议 9:35 后）再执行全天候选股。";
  } else if (pt === "DRAGON_BOARD") {
    headline = ctx.isLive ? "🚀 低位龙头强板起爆 · 高弹性高风险，适合排板/回封" : "🚀 低位优质龙头板 · 已封死，重点盯明日弱转强接力";
    summary = `近60天只涨了 ${gain60 ?? "-"}%，滞后Beta剥离后的真独立超额高达 ${fmtSigned(alphaId, "%")}，属于资金主动抢筹定龙头的走法。做强板博高溢价，最怕次日一致高开被砸，严控仓位。`;
  } else if (pt === "BOTTOM_START") {
    headline = "⚡ 底部破冰首启 · 赔率划算，破今低就认错";
    summary = `趴在底部区（60日仅涨 ${gain60 ?? "-"}%、获利盘 ${winner ?? "-"}%），虽然均线还没全走多（${lights}灯，已豁免），但今天打出真独立超额 ${fmtSigned(alphaId, "%")}，属于“拿小止损博大反转”的高性价比位置。`;
  } else if (pt === "MID_START") {
    headline = "🔥 中部平台二次主升 · 4锁+向上流畅走势全过";
    summary = `已站稳趋势线（60日涨 ${gain60 ?? "-"}%、获利盘 ${winner ?? "-"}%），有符号走势效率 ER=${fmtSigned(er10)} 证明是向上流畅推进、绝非阴跌反抽，洗盘后放量再启。`;
  } else if (pt === "RIGHT") {
    headline = `📈 右侧趋势[${s.hit_word || "共振"}] · 顺风车行情，盯紧承接`;
    summary = `目前亮了 ${lights} 盏灯，处于多头主导的右侧通道（${s.hit_word === "突" ? "标准VCP弹簧爆破" : "独立强弱验证达标"}）。忌讳大涨追高，顺着节奏低吸或放量过压跟进，破生命线 ${s.tom_def || s.price_stop || "-"} 立刻走。`;
  } else if (pt === "BOTTOM_SEED") {
    headline = "🟡 抗跌大底苗头 · 还没正式启动，只宜轻仓潜伏";
    summary = `股价跌到低位（获利盘 ${winner ?? "-"}%），下跌日抗跌度 ${fmtSigned(downRes, "%")} 显示跌不动且有资金托底，但还没打出放量阳线确认反转。有老王真暗吸最多轻仓潜伏等【底启】。`;
  } else {
    headline = "👀 今日非新起爆买点 · 持仓守防线，空仓先观望";
    summary = `今天没有触发 2~3 图同步新买点（原因：${s.blocked_reason || "可能昨日已触发处于冷却期，或当前仅单图异动"}）。若是已持仓股，不触发排雷柱即可按下方动态止损/回撤线安心持有；若是空仓，宁可错过也别硬上。`;
  }

  let vcpRead = "";
  if (vcr !== null) {
    if (s.vcp_coil) vcpRead = `<span class="b-good">弹簧压到极致！</span>波动率压缩比 VCR=<b>${vcr}</b>${s.vol_dry ? " + 地量洗盘" : ""}，想卖的筹码基本洗干了，一点火就容易爆破。`;
    else if (vcr <= 0.78) vcpRead = `<span class="b-hi">波动正在收窄</span>（VCR=<b>${vcr}</b>），浮筹逐步沉淀，处于变盘蓄势窗口。`;
    else if (vcr <= 1.05) vcpRead = `波动率正常（VCR=<b>${vcr}</b>），常规换手节奏。`;
    else vcpRead = `<span class="b-warn">近期波动放大</span>（VCR=<b>${vcr}</b>），筹码换手剧烈，切忌盲目追高防宽幅震荡。`;
  }
  let alphaRead = "";
  if (alphaId !== null) {
    const drTxt = downRes !== null
      ? (downRes >= 0.5 ? `近15天指数下跌日平均<span class="b-good">逆势抗跌 ${fmtSigned(downRes, "%")}</span>，明显有独立资金护盘。`
        : (downRes <= -0.5 ? `近15天指数下跌日平均<span class="b-bad">比基准多跌 ${downRes.toFixed(2)}%</span>，一遇大盘调整就带头挨揍。`
          : `近15天下跌日表现居中（${fmtSigned(downRes, "%")}），随大流为主。`))
      : "";
    alphaRead = `精准对标 <b>${esc(peerName)}</b>（昨日滞后Beta=${beta20 ?? "-"}），剥离大盘后今日真独立超额 <b class="${alphaId >= 0 ? 'b-good' : 'b-bad'}">${fmtSigned(alphaId, "%")}</b>；${drTxt}`;
  }
  let erRead = "";
  if (er10 !== null) {
    if (isBottomStyle) {
      erRead = `有符号效率 ER=<b>${fmtSigned(er10)}</b>（底部刚拐头时 ER 天然偏低甚至微负，底部赛道核心看 VCP 缩量与下跌抗跌，不拿 ER 误杀底启）。`;
    } else if (er10 >= 0.45) {
      erRead = `有符号效率 ER=<b>${fmtSigned(er10)}</b>：<span class="b-good">机构控盘级向上流畅推升！</span>少走回头路、毛刺极少，拿在手里体验最舒服。`;
    } else if (er10 >= 0.25) {
      erRead = `有符号效率 ER=<b>${fmtSigned(er10)}</b>：向上方向清晰，趋势纯净度达标。`;
    } else if (er10 <= -0.25) {
      erRead = `有符号效率 ER=<b>${fmtSigned(er10)}</b>：<span class="b-bad">警告！典型向下流畅阴跌通道</span>（负值越深跌得越顺），千万别把阴跌反抽当成主升浪！`;
    } else {
      erRead = `有符号效率 ER=<b>${fmtSigned(er10)}</b>：<span class="b-warn">毛刺拉锯偏重！</span>近10天上下折腾原地踏步，容易来回打脸洗盘，务必卡紧止损位。`;
    }
  }

  let lwRead = "";
  if (!hasLw) {
    lwRead = `<span class="b-warn">还没抓老王明暗盘！</span>纯看 K 线容易中主力画线诱多的计，下单前务必点「⚡ 一键去老王验资」确认真金白银。`;
  } else if (mp > 0 && ap > 0) {
    lwRead = totPct >= 1.2
      ? `<span class="b-good">明暗双线真干活！</span>明盘 ${fmtWanOrYi(s.lw_mingpan)} + 暗盘 ${fmtWanOrYi(s.lw_anpan)}，合计净流入占成交额 <b>${totPct.toFixed(1)}%</b>，主力摆明车马在做多。`
      : `<span class="b-warn">双红但资金太碎：</span>合计仅占成交额 <b>${totPct.toFixed(1)}%</b>（低于1.2%双卡线），属于微弱噪音流入。`;
  } else if (ap > 0 && mp <= 0) {
    if (tot >= 0 && apPct >= 1.2) {
      lwRead = `<span class="b-good">教科书级“明砸暗吸”！</span>明盘砸出 ${fmtWanOrYi(s.lw_mingpan)} 吓散户，暗盘反手吃进 ${fmtWanOrYi(s.lw_anpan)}（占成交额 <b>${apPct.toFixed(1)}%</b>），全天实际净流入。`;
    } else if (ap >= Math.abs(mp) * 0.65 && apPct >= 1.2) {
      lwRead = `<span class="b-hi">暗盘强承接：</span>明盘抛压 ${fmtWanOrYi(s.lw_mingpan)}，暗盘硬吃回 ${fmtWanOrYi(s.lw_anpan)}（占成交额 <b>${apPct.toFixed(1)}%</b>），大资金在悄悄托底，但全天仍有小幅净流出，仓位别太重。`;
    } else {
      lwRead = `<span class="b-bad">警惕“假暗吸”！</span>明盘砸了 ${fmtWanOrYi(s.lw_mingpan)}，暗盘只接了 ${fmtWanOrYi(s.lw_anpan)}（占 <b>${apPct.toFixed(1)}%</b>），盖不住抛压，别被暗盘红字忽悠接盘。`;
    }
  } else if (mp > 0 && ap < 0) {
    lwRead = `<span class="b-bad">头号陷阱“明拉暗砸”！</span>明盘拉出 ${fmtWanOrYi(s.lw_mingpan)} 把 K 线画得漂亮，暗盘却偷偷出货 ${fmtWanOrYi(s.lw_anpan)}，谁追谁站岗！`;
  } else {
    lwRead = `<span class="b-bad">明暗双线都在撤退：</span>明盘 ${fmtWanOrYi(s.lw_mingpan)} / 暗盘 ${fmtWanOrYi(s.lw_anpan)}，没有大资金买单，坚决不碰。`;
  }

  const pros = [], cons = [];
  if (scr !== null) {
    if (scr <= 15) pros.push(`筹码锁得极死（筹峰 <b>${scr}</b>），浮筹极少，拉升阻力轻。`);
    else if (scr <= 24) pros.push(`筹码较集中（筹峰 <b>${scr}</b>），拉升阻力可控。`);
    else cons.push(`筹码偏分散（筹峰 <b>${scr}</b>），容易遇各路套牢盘砸盘。`);
  }
  if (gain60 !== null) {
    if (gain60 < 20) pros.push(`位置极低（60日仅涨 <b>${gain60}%</b>），向下砸盘空间有限，赔率占优。`);
    else if (gain60 >= 50) cons.push(`60日已涨 <b>${gain60}%</b>，身位偏高，谨防获利盘随时兑现。`);
  }
  if (s.vcp_coil) pros.push(`具备标准 <b>VCP 弹簧蓄势</b>（VCR=${vcr}），洗盘充分。`);
  if (alphaId !== null && alphaId >= 1.5) pros.push(`剥离大盘后真独立超额 <b>+${alphaId}%</b>，不是蹭指数跟风。`);
  if (downRes !== null && downRes >= 0.5) pros.push(`大盘下跌日平均逆势抗跌 <b>+${downRes}%</b>，背后有真护盘资金。`);
  if (alphaId !== null && alphaId < -0.5) cons.push(`今日剥离大盘后跑输同市值基准（<b>${alphaId}%</b>），盘口偏弱。`);
  if (!isBottomStyle && er10 !== null && er10 <= -0.25) cons.push(`处于向下流畅阴跌趋势（ER=<b>${fmtSigned(er10)}</b>），严防下跌中继接飞刀。`);
  else if (!isBottomStyle && er10 !== null && er10 < 0.25) cons.push(`走势毛刺偏多（ER=<b>${fmtSigned(er10)}</b>），拉锯严重易打止损。`);
  if (rr !== null) {
    if (rr >= 1.8) pros.push(`盈亏比划算（<b>${rr}</b>），上方空间明显大于止损幅度。`);
    else if (rr < 0.9) cons.push(`盈亏比偏低（<b>${rr}</b>），头顶离压力位太近，赚少亏多。`);
  }
  if (lights >= 5) pros.push(`六灯体检 <b>${lights}/6 亮</b>，多头趋势结构健康。`);
  else if (lights <= 2) cons.push(`目前仅 <b>${lights} 灯亮</b>，大趋势还在水下，只宜当反弹/首启做，不可死拿。`);
  if (!vwapHold && ctx.isLive && ctx.timePhase !== "CALL_AUCTION") cons.push(`盘中/尾盘现价已跌破分时均价，拉高承接转弱，严防冲高回落。`);
  if (!pros.length) pros.push("暂无突出技术加分项，以观察为主。");
  if (!cons.length) cons.push("盘面暂无明显结构硬伤，重点防范次日大盘突发情绪跳水与盘外公告雷。");

  const pXi = s.price_xi || "-", pBo = s.price_bo || "-", pSell = s.price_sell || "-", pStop = s.price_stop || "-", pos = s.final_pos || 0;
  let scStrong = "", scMid = "", scWeak = "";
  if (pt === "DRAGON_BOARD") {
    scStrong = ctx.isLive
      ? `<b>排板/回封剧本：</b>封单稳且老王暗盘持续流入，可按 <b>${pos || 10}%</b> 轻仓排板或炸板回封瞬间跟进；若反复烂板炸开破均价立刻撤单/止损。`
      : `<b>明日弱转强剧本：</b>明早平开至 <b>+3%</b> 内、半小时放量承接强可按 <b>${pos || 10}%</b> 接力；竞价顶高开 <b>&gt;6%</b> 坚决不追。`;
    scMid = `<b>分歧低吸剧本：</b>明日小幅低开或早盘快速洗盘但不破防守位 <b>${pStop}</b> 且分时翻红，才是更安全的低吸点。`;
    scWeak = `<b>核按钮撤退剧本：</b>明早大幅低开且反抽过不了分时均价，说明资金兑现离场，空仓放弃，持仓立刻止盈/止损。`;
  } else {
    scStrong = ctx.timePhase === "EARLY_BAN"
      ? `<b>早盘全天候剧本：</b>9:30~10:00 仅在站稳均价且老王真资流入时极轻试 <b>5%</b>，等 10:00 后放量站稳突破位 <b>${pBo}</b> 再加回标准仓。`
      : `<b>走强突破剧本（干）：</b>${ctx.isLive ? "守住分时均价" : "明早平开至 +2.5% 内"}、放量站稳突破位 <b>${pBo}</b>，按 <b>${pos || 10}%</b> 仓位跟进，冲高抛位 <b>${pSell}</b> 附近分批落袋。`;
    scMid = `<b>洗盘低吸剧本（吸）：</b>缩量回踩低吸位 <b>${pXi}</b> 附近且不破止损线 <b>${pStop}</b>、分时企稳翻红，属于良性换手，可轻仓低吸。`;
    scWeak = `<b>走弱撤退剧本（撤）：</b>次日高开超 <b>+4%</b> 谁追谁接盘，直接放弃；盘中一旦有效跌破止损底线 <b>${pStop}</b>，说明假启动成立，立刻认赔走人。`;
  }

  const lossWarnHtml = isLoss
    ? `<div class="intel-alert">🚨 <b>情报员红灯警报：该股当前市盈率为负（业绩亏损股）！</b>买前必须花 5 秒点下方按钮查清 ST 风险、业绩预亏暴雷或交易所问询函！</div>`
    : "";

  const emNoticeUrl = `https://data.eastmoney.com/notices/stock/${code}.html`;
  const cninfoUrl = `https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord=${code}`;
  const gubaUrl = `https://guba.eastmoney.com/list,${code}.html`;

  return `
    ${lossWarnHtml}
    <div class="v10-pills">
      <div class="v10-pill">精准对标：<b>${esc(peerName)}</b></div>
      <div class="v10-pill">滞后Beta独超：<b class="${(alphaId||0)>=0?'b-good':'b-bad'}">${fmtSigned(alphaId, "%")}</b></div>
      <div class="v10-pill">15日跌抗：<b class="${(downRes||0)>=0?'b-good':'b-bad'}">${fmtSigned(downRes, "%")}</b></div>
      <div class="v10-pill">VCP压缩(VCR)：<b class="${(vcr||1)<=0.78?'b-good':'b-hi'}">${vcr ?? "-"}</b></div>
      <div class="v10-pill">有符号ER：<b class="${(er10||0)>=0.35?'b-good':((er10||0)<=-0.2?'b-bad':'b-hi')}">${fmtSigned(er10)}</b></div>
    </div>

    <div class="brief-card" style="border-left:4px solid #ffd60a;">
      <div class="brief-hd"><span>🎯 一句话大白话定性</span><span style="font-size:11px;color:#94a3b8;">15秒无闪屏全同步 · ${LAST_LIVE_TIME}</span></div>
      <div style="font-size:14.5px;font-weight:800;color:#fff;margin-bottom:5px;">${headline}</div>
      <p class="brief-p">${summary}</p>
    </div>

    ${buildHoldingStrategyCardHtml(s)}

    <div class="brief-card">
      <div class="brief-hd"><span>🔬 V10.3 三核零估算机构体检</span></div>
      <ul class="brief-ul">
        <li><b>独立抗跌：</b>${alphaRead || "-"}</li>
        <li><b>VCP 蓄势：</b>${vcpRead || "-"}</li>
        <li><b>路径方向：</b>${erRead || "-"}</li>
      </ul>
    </div>

    <div class="brief-card">
      <div class="brief-hd"><span>🌡️ 实时市场情绪 & 老王资金真相</span></div>
      <p class="brief-p" style="margin-bottom:7px;">${buildMktMoodHtml()}</p>
      <p class="brief-p" style="padding-top:7px;border-top:1px dashed #253046;"><b>老王暗盘拆解：</b>${lwRead}</p>
    </div>

    <div class="brief-card">
      <div class="brief-hd"><span>⚖️ 硬核加分项 vs 丑话说前头</span></div>
      <div style="margin-bottom:6px;"><span class="b-good">✅ 为什么值得看：</span>
        <ul class="brief-ul">${pros.map(x => `<li>${x}</li>`).join("")}</ul>
      </div>
      <div><span class="b-warn">⚠️ 必须盯紧的坑：</span>
        <ul class="brief-ul">${cons.map(x => `<li>${x}</li>`).join("")}</ul>
      </div>
    </div>

    <div class="brief-card">
      <div class="brief-hd"><span>🧭 接下来怎么干（三套死剧本，照着执行）</span></div>
      <ul class="brief-ul">
        <li><span class="b-good">🔥 </span>${scStrong}</li>
        <li><span class="b-hi">🟡 </span>${scMid}</li>
        <li><span class="b-bad">🛑 </span>${scWeak}</li>
      </ul>
    </div>

    <div class="brief-card">
      <div class="brief-hd"><span>🕵️ 情报员 5 秒盘外排雷（补齐技术面盲区）</span></div>
      <p class="brief-p" style="font-size:12px;color:#94a3b8;">任何指标都看不到昨晚突发的大股东减持、问询函或限售解禁。下单前点一下，5 秒扫清暗雷：</p>
      <div class="intel-bar">
        <a class="intel-btn" href="${emNoticeUrl}" target="_blank" rel="noopener">📄 东财最新公告</a>
        <a class="intel-btn" href="${cninfoUrl}" target="_blank" rel="noopener">🏛️ 巨潮官方公告</a>
        <a class="intel-btn" href="${gubaUrl}" target="_blank" rel="noopener">💬 股吧/F10排雷</a>
      </div>
    </div>
  `;
}

// ==================== 双模式弹窗 ====================
function disposeCharts() {
  ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch (_) {} });
  ACTIVE_CHARTS = [];
}
function closeChartModal() {
  OPEN_CHART_CODE = null;
  disposeCharts();
  document.getElementById("chartModal").classList.remove("show");
}
function switchModalTab(tab) {
  MODAL_TAB = tab;
  if (OPEN_CHART_CODE) openStockModal(OPEN_CHART_CODE, tab);
}
function openFourCharts(code) { openStockModal(code, "charts"); }
function openBriefModal(code) { openStockModal(code, "brief"); }

function updateOpenModalLiveDom() {
  if (!OPEN_CHART_CODE) return;
  const s = (STATE.rows || []).find(x => String(x.code).trim() === OPEN_CHART_CODE);
  if (!s) return;
  const modalEl = document.getElementById("chartModal");
  const prevScroll = modalEl ? modalEl.scrollTop : 0;

  const pct = Number(s.change_pct || 0);
  const pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const priceEl = document.getElementById("csLivePrice");
  if (priceEl) {
    priceEl.style.color = pctColor;
    priceEl.textContent = `${Number(s.price || 0).toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)`;
  }
  const vMain = document.getElementById("csVerdictMain");
  if (vMain) vMain.innerHTML = `<b>终筛裁决：${esc(s.signal)}</b>（${esc(s.signal_tip)}）`;
  const kvPos = document.getElementById("csKvPos");
  if (kvPos) kvPos.textContent = `${s.final_pos || 0}%`;

  const hb = document.getElementById("csHoldBanner");
  if (hb) {
    const tmp = document.createElement("div");
    tmp.innerHTML = buildHoldBannerHtml(s);
    if (tmp.firstElementChild) hb.replaceWith(tmp.firstElementChild);
  }

  if (MODAL_TAB === "brief") {
    const bc = document.getElementById("csBriefContainer");
    if (bc) {
      bc.innerHTML = buildPlainBriefHtml(s);
      if (modalEl) modalEl.scrollTop = prevScroll;
    }
  } else if (MODAL_TAB === "charts" && ACTIVE_CHARTS[0] && CHARTS_MAP[OPEN_CHART_CODE]) {
    try {
      ACTIVE_CHARTS[0].setOption({ series: [{ name: "K线", data: CHARTS_MAP[OPEN_CHART_CODE].ohlc }] });
    } catch (_) {}
  }
}

async function openStockModal(code, tab="brief") {
  const cStr = String(code).trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return;
  OPEN_CHART_CODE = cStr;
  MODAL_TAB = tab;

  const pct = Number(s.change_pct || 0);
  const pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const lwLine = `老王明盘 ${fmtWanOrYi(s.lw_mingpan)} ｜ 暗盘 ${fmtWanOrYi(s.lw_anpan)}`;
  const peerLabel = s.peer_name || s.hy_name || "精准宽基";
  const alphaId = s.alpha_id != null ? s.alpha_id : s.alpha_hy;
  const peerStatus = `${esc(peerLabel)} · 独超${fmtSigned(alphaId, "%")} · 跌抗${fmtSigned(s.down_res, "%")}`;
  const topMark = s.buy_rank === 1 ? " 🥇可买1" : (s.buy_rank === 2 ? " 🥈可买2" : (s.buy_rank === 3 ? " 🥉可买3" : (s.dragon_rank ? ` 🚀强板${s.dragon_rank}` : "")));

  const headHtml = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(s.code)} ${esc(s.name)}${topMark} <span id="csLivePrice" style="color:${pctColor};margin-left:6px;">${Number(s.price||0).toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">${peerStatus}｜${s.mv || "-"}亿｜${esc(s.v98_tag || "")}｜图日 ${esc(s.tech_date || STATE.tech_date || "-")}</div>
      </div>
      <button class="cs-close" onclick="closeChartModal()">关闭 ✕</button>
    </div>
    <div class="m-tabs">
      <button class="m-tab ${tab === 'brief' ? 'active' : ''}" onclick="switchModalTab('brief')">🧠 大白话深度研判 & 剧本</button>
      <button class="m-tab ${tab === 'charts' ? 'active' : ''}" onclick="switchModalTab('charts')">📊 一主三副四联图</button>
    </div>
    ${buildHoldBannerHtml(s)}
    <div class="verdict-banner">
      <div id="csVerdictMain"><b>终筛裁决：${esc(s.signal)}</b>（${esc(s.signal_tip)}）</div>
      <div style="margin-top:4px;color:#cbd5e1;">${lwLine} ｜ 客观总分 <b>${s.rank_score ?? s.focus_score ?? "-"}</b>(技术${s.focus_score ?? "-"}) ｜ VCR ${s.vcr ?? "-"} / ER ${fmtSigned(s.er10)} / 60日涨 ${s.gain60 ?? "-"}%</div>
    </div>
    <div class="kv-grid">
      <div class="kv"><div class="k">终审仓位</div><div id="csKvPos" class="v" style="color:#ffd60a">${s.final_pos || 0}%</div></div>
      <div class="kv"><div class="k">低吸 / 突破</div><div class="v" style="color:#64d2ff">${s.price_xi || "-"} / ${s.price_bo || "-"}</div></div>
      <div class="kv"><div class="k">高抛 / 止损</div><div class="v" style="color:#ff8a80">${s.price_sell || "-"} / ${s.price_stop || "-"}</div></div>
      <div class="kv"><div class="k">获利% / 盈亏比</div><div class="v" style="color:#fff">${s.winner ?? "-"}% / ${s.rr ?? "-"}</div></div>
    </div>
  `;

  if (tab === "brief") {
    disposeCharts();
    document.getElementById("chartSheet").innerHTML = headHtml + `<div id="csBriefContainer">${buildPlainBriefHtml(s)}</div>`;
    document.getElementById("chartModal").classList.add("show");
    return;
  }

  if (!CHARTS_LOADED) {
    document.getElementById("chartSheet").innerHTML = headHtml + `<div style="padding:36px;text-align:center;color:#94a3b8;">⏳ 正在按需加载四联图历史数据包...</div>`;
    document.getElementById("chartModal").classList.add("show");
    await ensureChartsLoaded(false);
    if (OPEN_CHART_CODE !== cStr || MODAL_TAB !== "charts") return;
  }

  const chartData = CHARTS_MAP[cStr];
  document.getElementById("chartSheet").innerHTML = headHtml + `
    <div class="pane-box">
      <div class="pane-txt" style="color:#ffd60a"><b>图1·V9.8融通主图：</b>${esc(s.c1_cmd || "-")}｜${esc(s.def_label || "明防")}${s.tom_def ?? "-"} / 明压${s.tom_res ?? "-"}</div>
      <div id="ch1" class="c-main"></div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ff8a80"><b>图2·真量资庄控：</b>${esc(s.c2_top || "-")}（筹峰${s.scr ?? "-"}）</div>
      <div id="ch2" class="c-sub"></div>
      <div class="pane-bot" style="color:#ffd60a">${esc(s.c2_bot || "-")}</div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ff8a80"><b>图3·六灯体检：</b>${esc(s.c3_top || "-")}</div>
      <div id="ch3" class="c-lights"></div>
      <div class="pane-bot" style="color:#ffd60a">${esc(s.c3_bot || "-")}</div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ffd60a"><b>图4·V10.3蓄势抗跌结构雷达(零估算)：</b>${esc(s.c4_top || "-")} <span style="color:#c084fc;">[紫线=有符号ER(0上多/0下空) · 金点=VCP压紧]</span></div>
      <div id="ch4" class="c-rad"></div>
      <div class="pane-bot" style="color:#64d2ff"><b>明日预案：</b>${esc(s.c4_bot || "-")}</div>
    </div>
  `;

  document.getElementById("chartModal").classList.add("show");
  if (!chartData) {
    document.getElementById("ch1").innerHTML = '<div style="padding:30px;text-align:center;color:#94a3b8;">该股票暂无四图历史包，请点顶部「🔄 刷新四图(免遥控)」或「☁️ 云端重算」</div>';
    return;
  }
  if (typeof echarts === "undefined") {
    document.getElementById("ch1").innerHTML = '<div style="padding:30px;text-align:center;color:#f87171;">图表库仍在加载或网络受限，请稍等 2 秒后关闭重开此图</div>';
    return;
  }

  setTimeout(() => {
    disposeCharts();
    const d = chartData;
    const grid = { left: 44, right: 10, top: 14, bottom: 20 };

    const c1 = echarts.init(document.getElementById("ch1"));
    c1.setOption({
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#6e7681", fontSize: 10 } },
      series: [
        {
          name: "K线", type: "candlestick", data: d.ohlc,
          itemStyle: { color: "#ff3b30", color0: "#00c853", borderColor: "#ff3b30", borderColor0: "#00c853" },
          markPoint: {
            symbol: "circle", symbolSize: 1,
            data: (d.c1_marks || []).map(m => ({
              coord: [m[0], m[1]], value: m[2],
              label: { show: true, formatter: m[2], color: m[3], fontSize: 11, fontWeight: "bold", position: m[4] === "low" ? "bottom" : "top" }
            }))
          }
        },
        { name: "MA5", type: "line", data: d.ma5, showSymbol: false, lineStyle: { width: 1, color: "#ffffff" } },
        { name: "生命线", type: "line", data: d.life, showSymbol: false, lineStyle: { width: 2, color: "#ffd60a" } },
        { name: "破防线", type: "line", data: d.brk_line, showSymbol: false, lineStyle: { width: 1, type: "dashed", color: "#00d966" } },
        { name: "MA60", type: "line", data: d.ma60, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#888888" } },
        { name: "上轨", type: "line", data: d.up_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#ff9933" } },
        { name: "下轨", type: "line", data: d.dn_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#0077aa" } },
      ]
    });

    const c2 = echarts.init(document.getElementById("ch2"));
    c2.setOption({
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#6e7681", fontSize: 10 } },
      series: [
        {
          name: "资金流", type: "bar", data: d.c2_bars,
          markPoint: {
            symbol: "circle", symbolSize: 1,
            data: (d.c2_marks || []).map(m => ({
              coord: [m[0], m[1]],
              label: { show: true, formatter: m[2], color: m[3], fontSize: 11, fontWeight: "bold" }
            }))
          }
        },
        { name: "资金均", type: "line", data: d.c2_ma, showSymbol: false, lineStyle: { width: 1, type: "dashed", color: "#9ca3af" } }
      ]
    });

    const c3 = echarts.init(document.getElementById("ch3"));
    const lNames = ["6拐点","5动能","4承接","3量能","2多空","1大势"];
    const lCells = [];
    for (let r = 0; r < 6; r++) {
      const srcRow = 5 - r;
      for (let x = 0; x < d.dates.length; x++) {
        lCells.push({ value: [x, r, 1], itemStyle: { color: d.l_rows[srcRow][x], borderColor: "#0b0e14", borderWidth: 1 } });
      }
    }
    c3.setOption({
      backgroundColor: "#0b0e14", animation: false, grid: { left: 44, right: 10, top: 6, bottom: 18 },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { type: "category", data: lNames, axisLabel: { color: "#9da7b3", fontSize: 10 } },
      series: [{ type: "heatmap", data: lCells }]
    });

    const c4 = echarts.init(document.getElementById("ch4"));
    const c4Series = [
      { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => p.data.lbl || "", color: "#ffd60a", fontSize: 10, fontWeight: "bold" } },
      { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => p.data.lbl || "", color: "#00d966", fontSize: 10, fontWeight: "bold" } },
      { name: "VCP压紧", type: "scatter", symbolSize: 5, data: (d.squeeze || []).map((v, idx) => v ? [idx, 0] : null).filter(Boolean), itemStyle: { color: "#ffd60a" } }
    ];
    if (Array.isArray(d.c4_er) && d.c4_er.length) {
      c4Series.push({
        name: "有符号ER", type: "line", data: d.c4_er, showSymbol: false, smooth: true,
        lineStyle: { width: 1.6, color: "#a855f7", opacity: 0.9 },
        markLine: { silent: true, symbol: "none", lineStyle: { color: "#334155", type: "dashed" }, data: [{ yAxis: 0 }] }
      });
    }
    c4.setOption({
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: {
        trigger: "axis",
        formatter: function(params) {
          if (!params || !params.length) return "";
          const idx = params[0].dataIndex;
          const lines = [`<b>${d.dates[idx] || ""}</b>`];
          const posObj = d.c4_pos && d.c4_pos[idx];
          const negObj = d.c4_neg && d.c4_neg[idx];
          if (posObj && posObj.lbl) lines.push(`积极信号：<b style="color:#ffd60a">${posObj.lbl}</b>`);
          if (negObj && negObj.lbl) lines.push(`风控排雷：<b style="color:#00d966">${negObj.lbl}</b>`);
          if (d.squeeze && d.squeeze[idx]) lines.push(`VCP状态：<b style="color:#ffd60a">弹簧压缩蓄势</b>`);
          if (Array.isArray(d.c4_er) && d.c4_er[idx] != null) {
            const erv = Number(d.c4_er[idx]) / 4.0;
            const ecol = erv >= 0.25 ? "#4ade80" : (erv <= -0.25 ? "#f87171" : "#e2e8f0");
            lines.push(`有符号效率 ER：<b style="color:${ecol}">${erv >= 0 ? "+" : ""}${erv.toFixed(2)}</b>`);
          }
          return lines.join("<br>");
        }
      },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } },
      series: c4Series
    });

    ACTIVE_CHARTS = [c1, c2, c3, c4];
    echarts.connect(ACTIVE_CHARTS);
  }, 60);
}

function getPrefix(code) {
  if (code.startsWith("6") || code.startsWith("9")) return "sh";
  if (code.startsWith("0") || code.startsWith("3")) return "sz";
  return "bj";
}

function renderTable() {
  const allRows = STATE.rows || [];
  let buyCnt = 0, waitCnt = 0, kickCnt = 0, strictCnt = 0, manualCnt = 0, dragonCnt = 0, seedCnt = 0, focusCnt = 0, holdCnt = 0;
  const urgentAlarms = [];

  allRows.forEach(r => {
    if (r.lw_keep === true) strictCnt++;
    if (r.source === "manual") manualCnt++;
    if (r.pool_type === "DRAGON_BOARD" || isDragonAction(r)) dragonCnt++;
    if (r.pool_type === "BOTTOM_SEED" || isSeedAction(r)) seedCnt++;
    if (isRowFocus(r)) focusCnt++;
    if (isRowHold(r)) {
      holdCnt++;
      if (r._hold && (r._hold.level === "danger" || r._hold.level === "profit")) {
        urgentAlarms.push(`${r.name}(${r.code})：${r._hold.label}（盈亏 ${r._hold.pnl >= 0 ? "+" : ""}${r._hold.pnl.toFixed(1)}%）`);
      }
    }
    if (isRowBuy(r)) buyCnt++;
    else if (isRowWait(r)) waitCnt++;
    else if (isRowKick(r)) kickCnt++;
  });

  const alarmEl = document.getElementById("holdAlarmBar");
  if (urgentAlarms.length) {
    alarmEl.innerHTML = `🔔 <b>持仓卖出/回撤实时报警：</b><br>` + urgentAlarms.map(x => `• ${esc(x)}`).join("<br>");
    alarmEl.className = "hold-alarm show";
  } else {
    alarmEl.className = "hold-alarm";
  }

  const visRows = getVisibleRows();
  const htmlList = visRows.map(r => {
    const codeStr = String(r.code).trim();
    const sig = r.signal || "❌ 踢出·未过验证";
    let rowCls = "row-normal";
    if (sig.includes("🚀")) rowCls = "row-dragon";
    else if (sig.includes("🔥") || sig.includes("✅") || sig.includes("⚡")) rowCls = "row-green";
    else if (sig.includes("🟡")) rowCls = "row-yellow";
    else if (sig.includes("⏳") || sig.includes("🔍") || sig.includes("⚠️") || sig.includes("🔔")) rowCls = "row-blue";
    else if (sig.includes("📌")) rowCls = "row-manual";
    else if (sig.includes("❌")) rowCls = "row-red";

    const chg = Number(r.change_pct || 0);
    const chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    const srcTag = isRowHold(r) ? "💼持仓" : (r.source === "manual" ? "📌手动" : ("🤖" + String(r.added_date || "").slice(5)));
    const peerLabel = (r.peer_name || r.hy_name || "宽基").replace("(精准)", "");
    const alphaId = r.alpha_id != null ? r.alpha_id : r.alpha_hy;
    const peerSub = `${peerLabel}·独超${fmtSigned(alphaId, "%")}`;

    let rankBadge = "";
    if (r.buy_rank === 1) rankBadge = '<span class="top-pill">🥇可买1</span>';
    else if (r.buy_rank === 2) rankBadge = '<span class="top-pill">🥈可买2</span>';
    else if (r.buy_rank === 3) rankBadge = '<span class="top-pill">🥉可买3</span>';
    else if (r.dragon_rank >= 1 && r.dragon_rank <= 3) rankBadge = `<span class="dragon-pill">🚀强板${r.dragon_rank}</span>`;

    let holdBadge = "";
    if (r._hold) {
      const hCls = r._hold.level === "danger" ? "danger" : (r._hold.level === "profit" ? "profit" : "");
      holdBadge = `<span class="hold-pill ${hCls}">${esc(r._hold.label)}</span>`;
    }

    const scoreCell = `<span class="score-pill">${r.rank_score ?? r.focus_score ?? 0}</span><span class="sub">技${r.focus_score ?? 0}</span>`;
    const v98Cell = `<span class="tag">${esc(r.v98_tag || "-")}</span><span class="sub">${esc(peerSub)} · ${esc(srcTag)}</span>`;
    const priceCell = `<b>${Number(r.price || 0).toFixed(2)}</b><span class="sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</span>`;
    const turnCell = `${Number(r.hsl || 0).toFixed(1)}%<span class="sub">获利 ${r.winner != null ? r.winner + "%" : "-"}</span>`;
    const buyPair = (r.price_xi || r.price_bo) ? `吸 ${r.price_xi || "-"}<span class="sub">破 ${r.price_bo || "-"}</span>` : "-";
    const sellPair = (r.price_sell || r.price_stop) ? `抛 ${r.price_sell || "-"}<span class="sub">止 ${r.price_stop || "-"}</span>` : "-";
    const v10Metrics = `VCR${r.vcr ?? "-"} · ER${fmtSigned(r.er10)} · 跌抗${fmtSigned(r.down_res, "%")}`;
    const cmdCell = `<span style="font-weight:600;">${esc((r.c4_top || "-").slice(0, 22))}</span><span class="sub">${esc(v10Metrics)}</span>`;
    const isChecked = SELECTED_CODES.has(codeStr) ? "checked" : "";
    const holdBtnCls = isRowHold(r) ? "btn-mini btn-hold has-pos" : "btn-mini btn-hold";

    return `<tr class="${rowCls}" data-code="${esc(codeStr)}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${isChecked} onchange="toggleRowSelect('${esc(codeStr)}', this.checked)">
          <div class="stk-link" onclick="openBriefModal('${esc(codeStr)}')">
            <span class="name">${esc(r.name)}${rankBadge}${holdBadge}</span>
            <span class="code">${esc(codeStr)} · ${r.lights ?? "-"}灯</span>
          </div>
        </div>
      </td>
      <td>${scoreCell}</td>
      <td>${v98Cell}</td>
      <td>${priceCell}</td>
      <td>${turnCell}</td>
      <td>${fmtWanOrYi(r.lw_mingpan)}</td>
      <td>${fmtWanOrYi(r.lw_anpan)}</td>
      <td><span class="badge">${esc(sig)}</span><span class="sub">${esc(r._hold ? r._hold.tip : (r.signal_tip || ""))}</span></td>
      <td style="text-align:left;">${cmdCell}</td>
      <td>${buyPair}</td>
      <td>${sellPair}</td>
      <td>
        <button class="btn-mini btn-brief" onclick="openBriefModal('${esc(codeStr)}')">🧠研判</button>
        <button class="btn-mini btn-chart" onclick="openFourCharts('${esc(codeStr)}')">📊四图</button>
        <button class="${holdBtnCls}" onclick="openHoldModal('${esc(codeStr)}')">💼持仓</button>
        <button class="btn-mini btn-del" onclick="openSingleDeleteModal('${esc(codeStr)}','${esc(r.name)}')">删</button>
      </td>
    </tr>`;
  });

  const emptyMap = {
    focus: "尚无通过双卡验资的今日精选（请点「⚡ 一键去老王验资」，或跨日后先点「☁️ 云端重算」）",
    hold: "尚未录入任何持仓股（在买入的股票行尾点「💼持仓」录入成本与回撤线，开启云端钉钉后台守护）",
    buy: "当前暂无【实操可买/强板】标的（未启动大底已单独放「🟡 底部潜伏」）",
    wait: "当前没有【竞价/早盘/待验】待确认股票",
    kick: "当前没有【老王不合/待踢】的淘汰股票",
    dragon: "当前监控池中没有通过严格共振的低位【龙头强板】",
    seed: "当前监控池中没有【底部潜伏】抗跌大底苗头",
    manual: "当前还没有手动添加的自选股（点上方「➕ 批量加股」添加）",
    strict: "当前无留池标的（点「🎯 全天候选股」或「➕ 批量加股」）",
    all: "当前股票池为空，点上方「🎯 全天候选股」或「➕ 批量加股」",
  };
  const emptyTip = emptyMap[VIEW_TAB] || emptyMap.all;

  document.getElementById("tbody").innerHTML = htmlList.length ? htmlList.join("") : `<tr><td colspan="12" style="padding:24px;color:#64748b;">${emptyTip}</td></tr>`;
  document.getElementById("cntBuy").textContent = buyCnt;
  document.getElementById("cntWait").textContent = waitCnt;
  document.getElementById("cntKick").textContent = kickCnt;
  document.getElementById("cntTotal").textContent = allRows.length;
  document.getElementById("tCntFocus").textContent = focusCnt;
  document.getElementById("tCntHold").textContent = holdCnt;
  document.getElementById("tCntStrict").textContent = strictCnt;
  document.getElementById("tCntDragon").textContent = dragonCnt;
  document.getElementById("tCntSeed").textContent = seedCnt;
  document.getElementById("tCntManual").textContent = manualCnt;
  document.getElementById("tCntAll").textContent = allRows.length;

  const phaseLabelMap = { CALL_AUCTION: "9:25集合竞价(防核按)", EARLY_BAN: "9:30早盘异动(限5%试)", INTRADAY: "盘中参考(限半仓)", TAIL_CONFIRM: "尾盘确认(守均价)", AFTER_HOURS: "盘后预案" };
  const phaseTxt = phaseLabelMap[STATE.time_phase] || "盘后预案";
  const staleTag = (LIVE_QUOTE_DATE && STATE.tech_date && LIVE_QUOTE_DATE > STATE.tech_date) ? ` ⚠️图旧(${STATE.tech_date})` : "";
  const shDisp = LIVE_MKT.shClose != null ? `${LIVE_MKT.shClose.toFixed(2)} (${LIVE_MKT.shPct >= 0 ? "+" : ""}${LIVE_MKT.shPct.toFixed(2)}%)` : `${STATE.sh_close || "--"} (${STATE.sh_pct || "--"}%)`;
  const z1000Disp = LIVE_MKT.zz1000Pct != null ? ` ｜ 中证1000 ${LIVE_MKT.zz1000Pct >= 0 ? "+" : ""}${LIVE_MKT.zz1000Pct.toFixed(2)}%` : "";
  document.getElementById("metaLine").textContent =
    `上证 ${shDisp}${z1000Disp} ｜ ${phaseTxt}${staleTag} ｜ 精准对标 ${STATE.hy_cover || "--"} ｜ ${STATE.lw_status || "待抓老王"} ｜ 现价：${LAST_LIVE_TIME}`;
  updateFilterHighlights();
  updateSelectUI();
}

function parseQtIndexPct(sym) {
  const raw = window["v_" + sym];
  if (!raw) return null;
  const p = raw.split("~");
  if (p.length < 35) return null;
  const price = parseFloat(p[3]);
  const prev = parseFloat(p[4]);
  if (price > 0 && prev > 0) return { close: price, pct: (price - prev) / prev * 100 };
  return null;
}

function refreshLiveQuotes(manual) {
  const rows = STATE.rows || [];
  const syms = ["sh000001", "sz399006", "sh000852"].concat(rows.map(r => getPrefix(r.code) + r.code));
  const old = document.getElementById("qqQuoteScript");
  if (old) old.remove();

  const sc = document.createElement("script");
  sc.id = "qqQuoteScript";
  sc.charset = "gbk";
  sc.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
  sc.onload = () => {
    const shObj = parseQtIndexPct("sh000001");
    const cybObj = parseQtIndexPct("sz399006");
    const z1000Obj = parseQtIndexPct("sh000852");
    if (shObj) { LIVE_MKT.shClose = shObj.close; LIVE_MKT.shPct = shObj.pct; }
    if (cybObj) LIVE_MKT.cybPct = cybObj.pct;
    if (z1000Obj) LIVE_MKT.zz1000Pct = z1000Obj.pct;

    let updated = 0;
    let detectedDate = "";
    const shRaw = window["v_sh000001"] || "";
    const shParts = shRaw.split("~");
    if (shParts.length > 30 && /^\d{8}/.test(shParts[30])) {
      detectedDate = `${shParts[30].slice(0, 4)}-${shParts[30].slice(4, 6)}-${shParts[30].slice(6, 8)}`;
    }
    rows.forEach(r => {
      const codeStr = String(r.code).trim();
      const sym = getPrefix(codeStr) + codeStr;
      const raw = window["v_" + sym];
      if (!raw) return;
      const p = raw.split("~");
      if (p.length < 40) return;
      const ts = String(p[30] || "");
      if (ts.length >= 8 && /^\d{8}/.test(ts)) {
        const dStr = `${ts.slice(0, 4)}-${ts.slice(4, 6)}-${ts.slice(6, 8)}`;
        if (dStr > detectedDate) detectedDate = dStr;
      }
    });

    if (detectedDate) {
      LIVE_QUOTE_DATE = detectedDate;
      if (STATE.lw_date && detectedDate > STATE.lw_date) {
        STATE.lw_date = detectedDate;
        const todayCache = getLwCache();
        let keptToday = 0;
        rows.forEach(r => {
          const c = String(r.code).trim();
          if (todayCache[c]) {
            r.lw_mingpan = todayCache[c].mp;
            r.lw_anpan = todayCache[c].ap;
            keptToday++;
          } else {
            r.lw_mingpan = null;
            r.lw_anpan = null;
          }
        });
        STATE.lw_status = keptToday > 0 ? `老王 ${keptToday}/${rows.length}` : "新交易日·待抓老王";
      }
    }

    const holdCache = getHoldCache();
    let holdPeakUpdated = false;
    rows.forEach(r => {
      const codeStr = String(r.code).trim();
      const sym = getPrefix(codeStr) + codeStr;
      const raw = window["v_" + sym];
      if (!raw) return;
      const p = raw.split("~");
      if (p.length < 40) return;
      const price = parseFloat(p[3]);
      const prev = parseFloat(p[4]);
      const openP = parseFloat(p[5]);
      const vol = parseFloat(p[6]);
      const highP = parseFloat(p[33]);
      const lowP = parseFloat(p[34]);
      const amtWan = parseFloat(p[37]);
      const hsl = parseFloat(p[38]);
      const ts = String(p[30] || "");
      const mmdd = ts.length >= 8 ? (ts.slice(4, 6) + "-" + ts.slice(6, 8)) : "";
      if (price > 0) {
        r.price = price;
        if (prev > 0) r.change_pct = (price - prev) / prev * 100;
        if (!isNaN(hsl)) r.hsl = hsl;
        if (!isNaN(amtWan) && amtWan > 0) {
          r.raw_amt_wan = amtWan;
          r.amt_wan = amtWan;
          if (!isNaN(vol) && vol > 0) {
            const liveVwap = (amtWan * 10000.0) / (vol * 100.0);
            if (liveVwap >= lowP * 0.99 && liveVwap <= highP * 1.01) {
              r.vwap_hold = (price >= liveVwap);
            }
          }
        }
        if (p[1]) r.name = p[1];
        // 持仓自动推高最高价：建仓次日及之后用日内最高价，建仓当日仅用实时现价防误计买入前尖刺
        if (Number(r.hold_cost || 0) > 0) {
          const boughtEarlier = Boolean(r.hold_date && detectedDate && r.hold_date < detectedDate);
          const candPeak = boughtEarlier && highP > 0 ? Math.max(price, highP) : price;
          const oldPeak = Number(r.hold_peak || r.hold_cost);
          if (candPeak > oldPeak) {
            r.hold_peak = Math.round(candPeak * 1000) / 1000;
            if (holdCache[codeStr] && !holdCache[codeStr].cleared) {
              holdCache[codeStr].peak = r.hold_peak;
              holdPeakUpdated = true;
            }
          }
        }
        const ch = CHARTS_MAP[codeStr];
        if (ch && Array.isArray(ch.dates) && Array.isArray(ch.ohlc) && ch.dates.length) {
          const lastIdx = ch.dates.length - 1;
          if (mmdd && ch.dates[lastIdx] === mmdd && openP > 0 && highP > 0 && lowP > 0) {
            ch.ohlc[lastIdx] = [openP, price, lowP, highP];
          }
        }
        updated++;
      }
    });
    if (holdPeakUpdated) saveHoldCache(holdCache);
    recomputeAndSortAll();
    LAST_LIVE_TIME = new Date().toTimeString().slice(0, 8);
    renderTable();
    updateOpenModalLiveDom();
    if (manual) showStatus(`✅ 免遥控刷新完成：已同步 ${updated} 只股票现价、实时情绪与持仓回撤线（${LAST_LIVE_TIME}）`, false);
  };
  sc.onerror = () => {
    if (manual) showStatus("⚠️ 实时行情拉取超时，请稍后再试。", "err");
  };
  document.body.appendChild(sc);
}

function toggleAutoLive() {
  AUTO_LIVE = !AUTO_LIVE;
  const pill = document.getElementById("livePill");
  if (AUTO_LIVE) {
    pill.textContent = "🟢 现价15秒自动刷新";
    pill.style.background = "#ecfdf5"; pill.style.color = "#059669";
    refreshLiveQuotes(false); startLiveLoop();
  } else {
    pill.textContent = "⏸ 自动刷新已暂停";
    pill.style.background = "#f1f5f9"; pill.style.color = "#64748b";
    if (LIVE_TIMER) clearInterval(LIVE_TIMER);
  }
}
function startLiveLoop() {
  if (LIVE_TIMER) clearInterval(LIVE_TIMER);
  LIVE_TIMER = setInterval(() => { if (AUTO_LIVE && !document.hidden) refreshLiveQuotes(false); }, 15000);
}

async function syncLatestDataFromGh() {
  if (!getPat() || !REPO) return;
  try {
    const { data } = await ghGetJsonFile("docs/data.json");
    if (data && Array.isArray(data.rows)) {
      STATE = data;
      if (!STATE.tech_date) STATE.tech_date = STATE.trade_date || "";
      if (!STATE.lw_date) STATE.lw_date = STATE.trade_date || "";
      STALE_WARNED = false;
      mergeCachedLaowangIntoState();
      renderTable();
      refreshLiveQuotes(false);
    }
    CHARTS_LOADED = false;
    ensureChartsLoaded(true);
  } catch (e) {
    console.log("同步data.json跳过:", e.message);
  }
}

async function triggerCloudWatch(runMode, tipMsg, extraInputs={}) {
  if (!requirePat()) return false;
  const b1 = document.getElementById("btnRefreshFund");
  const b2 = document.getElementById("btnScreen");
  if (b1) b1.disabled = true;
  if (b2) b2.disabled = true;
  showStatus("🚀 " + tipMsg, false);
  try {
    const startTs = Date.now();
    const wf = await resolveWorkflowInfo();
    const wfId = wf.id;

    try {
      await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", {
        ref: "main",
        inputs: Object.assign({ run_mode: runMode }, extraInputs)
      });
    } catch (e) {
      if (e.status === 422) {
        try {
          await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", {
            ref: "main",
            inputs: { run_mode: runMode }
          });
        } catch (e2) {
          if (e2.status === 422) {
            await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main" });
          } else {
            throw e2;
          }
        }
      } else {
        throw e;
      }
    }

    let done = false, isSuccess = false;
    for (let i = 0; i < 75; i++) {
      await new Promise(r => setTimeout(r, 4000));
      const runs = await ghReq(`actions/workflows/${wfId}/runs?per_page=1`);
      const run = (runs.workflow_runs || [])[0];
      if (!run) continue;
      if (new Date(run.created_at).getTime() < startTs - 15000) continue;
      const sec = Math.round((Date.now() - startTs) / 1000);
      if (run.status === "completed") {
        done = true;
        if (run.conclusion === "success") {
          USER_CHOSE_TAB = false;
          await syncLatestDataFromGh();
          showStatus(`✅ 云端 V10.3 全天候引擎完成（耗时 ${sec} 秒），今日四联图与排座已同步！`, false);
          isSuccess = true;
        } else {
          showStatus(`⚠️ 云端任务失败（${run.conclusion}），请查看 GitHub Actions 日志。`, "err");
        }
        break;
      } else {
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}）`, false);
      }
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后点「🔄 刷新四图(免遥控)」即可看到最新结果。", false);
    return isSuccess;
  } catch (e) {
    showStatus("❌ 遥控触发失败：" + esc(explainGhError(e)), "err");
    return false;
  } finally {
    if (b1) b1.disabled = false;
    if (b2) b2.disabled = false;
  }
}

function openScreenModal() {
  if (!requirePat()) return;
  openModal("screenModal");
}
async function submitRunScreener() {
  const ctx = getLiveTimeContext();
  if (ctx.timePhase === "CALL_AUCTION") {
    closeModal("screenModal");
    return showStatus("🔔 当前为 9:25-9:29 集合竞价期（无连续波动），请等 9:30 开盘走稳（建议 9:35 后）再点「🎯 全天候选股」；竞价核按监测已自动运行。", "warn");
  }
  const inputs = {
    pick_3_active: document.getElementById("chk3Act").checked ? "true" : "false",
    pick_2_active: document.getElementById("chk2Act").checked ? "true" : "false",
    pick_3_di: document.getElementById("chk3Di").checked ? "true" : "false",
    pick_2_di: document.getElementById("chk2Di").checked ? "true" : "false",
    clear_old_auto: document.getElementById("chkClearOldAuto").checked ? "true" : "false",
  };
  if (inputs.pick_3_active === "false" && inputs.pick_2_active === "false" && inputs.pick_3_di === "false" && inputs.pick_2_di === "false") {
    return alert("请至少勾选 1 个选股条件");
  }
  closeModal("screenModal");
  await triggerCloudWatch("screen_and_watch", "正在用 V10.3 全天候引擎扫全主板并按客观分排座（约 75 秒）...", inputs);
}

function resolveNameByQt(code) {
  return new Promise(resolve => {
    const sym = getPrefix(code) + code;
    const sc = document.createElement("script");
    sc.charset = "gbk";
    sc.src = "https://qt.gtimg.cn/q=" + sym + "&_=" + Date.now();
    const timer = setTimeout(() => { sc.remove(); resolve(code); }, 3000);
    sc.onload = () => {
      clearTimeout(timer);
      const raw = window["v_" + sym] || "";
      const p = raw.split("~");
      sc.remove();
      resolve((p.length > 2 && p[1]) ? p[1] : code);
    };
    sc.onerror = () => { clearTimeout(timer); sc.remove(); resolve(code); };
    document.body.appendChild(sc);
  });
}

function resolveStockBySmartbox(keyword) {
  return new Promise(resolve => {
    const kw = keyword.trim();
    if (!kw) return resolve(null);
    const old = document.getElementById("qqSmartScript");
    if (old) old.remove();
    window.v_hint = "";
    const sc = document.createElement("script");
    sc.id = "qqSmartScript";
    sc.src = "https://smartbox.gtimg.cn/s3/?v=2&q=" + encodeURIComponent(kw) + "&t=gp&_=" + Date.now();
    const timer = setTimeout(() => finish(), 4000);
    async function finish() {
      clearTimeout(timer);
      const raw = String(window.v_hint || "");
      if (raw && raw !== "N") {
        const items = raw.split("^").map(x => x.split("~")).filter(p => p.length >= 3 && (p[0] === "sh" || p[0] === "sz") && /^\d{6}$/.test(p[1]));
        if (items.length) {
          const exact = items.find(p => p[1] === kw || p[2] === kw) || items[0];
          return resolve({ code: exact[1], name: exact[2] });
        }
      }
      if (/^(60|00)\d{4}$/.test(kw)) {
        const nm = await resolveNameByQt(kw);
        return resolve({ code: kw, name: nm });
      }
      resolve(null);
    }
    sc.onload = finish; sc.onerror = finish;
    document.body.appendChild(sc);
  });
}

function openAddModal() {
  if (!requirePat()) return;
  document.getElementById("addInput").value = "";
  openModal("addModal");
}
async function submitAddStocks() {
  const raw = document.getElementById("addInput").value.trim();
  const group = document.getElementById("addGroup").value.trim() || "手动自选";
  const autoLw = document.getElementById("chkAutoLwAfterAdd").checked;
  if (!raw) return alert("请输入股票名称或代码");

  const btn = document.getElementById("btnDoAdd");
  btn.disabled = true; btn.textContent = "识别中...";
  try {
    const tokens = raw.split(/[\s,，、;；\n]+/).filter(Boolean);
    const resolved = [], failed = [];
    for (const t of tokens) {
      const item = await resolveStockBySmartbox(t);
      if (item) resolved.push(item); else failed.push(t);
    }
    if (!resolved.length) return alert("未能识别有效主板 A 股：" + failed.join("、"));

    closeModal("addModal");
    showStatus(`正在加入 ${resolved.map(x => x.name + "(" + x.code + ")").join("、")}（设为手动自选·永不自动踢）...`, false);
    const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
    const addedCodes = [];
    const upgradedManual = [];

    await ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [];
      const byCode = {};
      list.forEach(x => { byCode[String(x.code).trim()] = x; });
      for (const s of resolved) {
        if (!byCode[s.code]) {
          list.unshift({ code: s.code, name: s.name, group, source: "manual", added_date: today });
          byCode[s.code] = list[0];
          addedCodes.push(s.code);
        } else if (byCode[s.code].source !== "manual") {
          byCode[s.code].source = "manual";
          byCode[s.code].group = group;
          upgradedManual.push(s.code);
        }
      }
      return list;
    }, `网页批量新增手动自选 ${resolved.length} 只`, []);

    const targetCodes = addedCodes.concat(upgradedManual);
    if (targetCodes.length > 0) {
      const failTip = failed.length ? `（未识别：${failed.join("、")}）` : "";
      const ok = await triggerCloudWatch("watch_only", `已加入/保护 ${targetCodes.length} 只手动自选${failTip}，正在算四联图...`);
      if (ok && autoLw) {
        showStatus(`✅ 四图已算完！即将自动跳去老王，只补抓这 ${targetCodes.length} 只新股暗盘...`, false);
        setTimeout(() => goFetchLaowang(targetCodes), 800);
      }
    } else {
      showStatus("所选股票已在你的手动自选池中，无需重复添加。", false);
    }
  } catch (e) {
    showStatus("❌ 新增股票失败：" + esc(explainGhError(e)), "err");
  } finally {
    btn.disabled = false; btn.textContent = "识别并加入";
  }
}

function triggerFilePick() {
  if (!requirePat()) return;
  document.getElementById("ocrFileInput").value = "";
  document.getElementById("ocrFileInput").click();
}
function compressImageToB64(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const maxW = 1400;
      let w = img.width, h = img.height;
      if (w > maxW) { h = Math.round(h * maxW / w); w = maxW; }
      const canvas = document.createElement("canvas");
      canvas.width = w; canvas.height = h;
      canvas.getContext("2d").drawImage(img, 0, 0, w, h);
      resolve(canvas.toDataURL("image/jpeg", 0.85).split(",")[1]);
    };
    img.onerror = () => reject(new Error("图片读取失败"));
    img.src = URL.createObjectURL(file);
  });
}
async function handleOcrFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  if (!file) return;
  showStatus("📷 正在压缩并上传截图到云端 OCR 识别...", false);
  try {
    const b64 = await compressImageToB64(file);
    await ghPutFile(`ocr_inbox/img_${Date.now()}.jpg`, b64, "上传截图进行OCR识股");
    await triggerCloudWatch("ocr_and_watch", "截图已上传，云端正在 OCR 识别股票并算四图（约 45 秒）...");
  } catch (e) {
    showStatus("❌ 截图上传失败：" + esc(explainGhError(e)), "err");
  }
}

window.addEventListener("resize", () => ACTIVE_CHARTS.forEach(c => { try { c.resize(); } catch (_) {} }));

(async () => {
  updateBindBtn();
  mergeCachedLaowangIntoState();
  renderTable();
  refreshLiveQuotes(false);
  startLiveLoop();
  setTimeout(() => { ensureChartsLoaded(false); }, 300);
  await syncLatestDataFromGh();
  await receiveLaowangFromHash();
})();
</script>
</body>
</html>
"""

FATAL_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}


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


def load_prev_lw(trade_date: str):
    if not os.path.exists(DATA_OUT):
        return {}
    try:
        with open(DATA_OUT, "r", encoding="utf-8") as f:
            prev = json.load(f)
        lw_d = prev.get("lw_date") or prev.get("trade_date")
        if lw_d != trade_date:
            return {}
        out = {}
        for r in prev.get("rows", []):
            code = str(r.get("code", "")).strip()
            mp = r.get("lw_mingpan")
            ap = r.get("lw_anpan")
            if code and (mp not in (None, "") or ap not in (None, "")):
                out[code] = (mp, ap)
        return out
    except Exception:
        return {}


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


def normalize_pool_type(res):
    pt = res.get("pool_type") or res.get("pool") or "DIAG"
    if pt in ("DRAGON_BOARD", "BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED", "DIAG"):
        return pt
    if pt == "DI":
        return "BOTTOM_SEED"
    if pt == "ACTIVE":
        hw = str(res.get("hit_word") or "")
        if hw in ("底启", "启"):
            winner = res.get("winner")
            gain60 = res.get("gain60")
            if (winner is not None and winner <= 45.0) and (gain60 is None or gain60 < 30.0):
                return "BOTTOM_START"
            return "MID_START"
        return "RIGHT"
    return "DIAG"


def merge_screener_into_pool(pool, screen_items, trade_date, clear_old_auto=False):
    if clear_old_auto:
        pool = [x for x in pool if x.get("source") == "manual" or v98.to_float(x.get("hold_cost"), 0.0) > 0]

    by_code = {str(x.get("code", "")).strip(): x for x in pool}
    new_add = []
    grp_map = {
        "DRAGON_BOARD": "V10强板",
        "BOTTOM_START": "V10底启",
        "MID_START": "V10中启",
        "RIGHT": "V10右侧",
        "BOTTOM_SEED": "V10抗跌底",
    }

    for s in screen_items:
        code = str(s["code"]).strip()
        pt = normalize_pool_type(s)
        grp = grp_map.get(pt, "V10严格")
        if code in by_code:
            item = by_code[code]
            if item.get("added_date") != trade_date:
                item["hit_times"] = int(item.get("hit_times", 1)) + 1
                item["added_date"] = trade_date
            item["v98_tag"] = s.get("v98_tag", "")
            item["def_price"] = s.get("tom_def")
            item["res_price"] = s.get("tom_res")
            if item.get("source") != "manual":
                item["group"] = grp
        else:
            entry = {
                "code": code,
                "name": s["name"],
                "group": grp,
                "source": "auto",
                "added_date": trade_date,
                "hit_times": 1,
                "v98_tag": s.get("v98_tag", ""),
                "def_price": s.get("tom_def"),
                "res_price": s.get("tom_res"),
            }
            new_add.append(entry)
            by_code[code] = entry

    merged = new_add + pool
    save_pool(merged)
    return merged


def is_dragon_action(row) -> bool:
    return "🚀" in str(row.get("signal") or "")


def is_buyable_action(row) -> bool:
    s = str(row.get("signal") or "")
    return ("🚀" not in s) and ("🟡" not in s) and any(k in s for k in ("🔥", "✅", "⚡"))


def is_seed_action(row) -> bool:
    return "🟡" in str(row.get("signal") or "")


def tier_group_py(row) -> int:
    s = str(row.get("signal") or "")
    if is_buyable_action(row) or is_dragon_action(row):
        return 5
    if is_seed_action(row):
        return 4
    if ("⏳" in s) or ("🔍" in s) or ("⚠️" in s) or ("🔔" in s):
        return 3
    if "📌" in s:
        return 2
    return 1


def render_outputs(state_obj, charts_map):
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(DATA_OUT, "w", encoding="utf-8") as f:
        json.dump(state_obj, f, ensure_ascii=False, indent=2)
    with open(CHARTS_OUT, "w", encoding="utf-8") as f:
        json.dump(charts_map, f, ensure_ascii=False)

    data_str = json.dumps(state_obj, ensure_ascii=False).replace("</", "<\\/")
    page = (
        HTML_TEMPLATE
        .replace("__REPO_FULL_NAME__", GITHUB_REPO)
        .replace("__INITIAL_DATA_JSON__", data_str)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已静默生成 V10.3 全天候终端 {HTML_OUT}、{DATA_OUT} 与轻量分离包 {CHARTS_OUT}（选股不发钉钉）", flush=True)


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")
    from_open = v98.calc_from_open(now_bj)

    ocr_info = pop_ocr_summary()
    sh_quote = v98.fetch_qt_batch(["sh000001"]).get("sh000001")
    idx_map, idx_info = v98.build_index_map(sh_quote)
    if not idx_info:
        print("获取上证指数失败，退出。", flush=True)
        return

    trade_date = idx_info["date"]
    if EVENT_NAME == "schedule" and trade_date != today_str:
        print(f"今日({today_str})非交易日（最近交易日 {trade_date}），跳过定时执行。", flush=True)
        return

    is_live_intraday = (trade_date == today_str) and (0 <= from_open < 240)
    time_phase = v98.get_time_phase(is_live_intraday, from_open)
    vol_ratio = v98.expected_vol_ratio(from_open) if is_live_intraday else 1.0
    env_txt = "冰点" if idx_info["freeze"] else ("急跌" if idx_info["crash"] else ("分化" if idx_info["diverge"] else "正常"))
    stock_to_hy = v98.fetch_em_industry_maps()
    prev_lw = load_prev_lw(trade_date)

    pool = load_pool()
    precomputed = {}

    do_screen = (RUN_MODE == "screen_and_watch") or (EVENT_NAME == "schedule")
    if do_screen:
        active_list, di_list, stat = v98.run_full_screener(
            idx_map, stock_to_hy, is_live_intraday, from_open
        )
        if stat.get("auction_skip"):
            print("9:25-9:29集合竞价跳过全市场扫股（保留原池，已执行持仓低开核按体检）", flush=True)
        else:
            picked = active_list[:12] + di_list[:6]
            for s in picked:
                precomputed[s["code"]] = s
            pool = merge_screener_into_pool(pool, picked, trade_date, clear_old_auto=CLEAR_OLD_AUTO)
            print(f"V10.3全天候选股完成：强板/启动/右侧 {len(active_list)} 只（入池{min(12,len(active_list))}） / 抗跌大底 {len(di_list)} 只（入池{min(6,len(di_list))}）", flush=True)

    if ocr_info:
        print(f"截图识股新入池：{'、'.join(ocr_info.get('added', [])) or '无'}", flush=True)

    if not pool:
        render_outputs({
            "update_time": now_str, "trade_date": trade_date, "tech_date": trade_date, "lw_date": trade_date,
            "time_phase": time_phase, "vol_ratio": round(float(vol_ratio), 4),
            "sh_close": f"{idx_info['close']:.2f}", "sh_pct": f"{idx_info['pct']:+.2f}",
            "env": env_txt, "data_src": idx_info["src"], "hy_cover": "0/0",
            "lw_status": "空池", "rows": [],
        }, {})
        return

    symbols = [v98.code_to_symbol(item["code"]) for item in pool]
    qt_map = v98.fetch_qt_batch(symbols)

    need_calc = []
    for item in pool:
        code = str(item["code"]).strip()
        if code not in precomputed:
            q = qt_map.get(v98.code_to_symbol(code))
            if q:
                need_calc.append(q)

    if need_calc:
        print(f"使用 V10.3 core_v98 计算池内 {len(need_calc)} 只股票四联图...", flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [
                ex.submit(v98.analyze_stock_v98, q, idx_map, stock_to_hy, is_live_intraday, from_open, True)
                for q in need_calc
            ]
            for fut in as_completed(futs):
                res = fut.result()
                if res:
                    precomputed[res["code"]] = res

    rows = []
    charts_map = {}
    lw_kept = 0
    peer_ok_cnt = 0
    pool_dirty = False
    data_src_label = idx_info["src"]

    for item in pool:
        code = str(item["code"]).strip()
        sym = v98.code_to_symbol(code)
        rt = qt_map.get(sym)
        res = precomputed.get(code)
        if not rt and not res:
            continue

        hold_cost = v98.to_float(item.get("hold_cost"), 0.0)
        hold_cost_val = round(hold_cost, 3) if hold_cost > 0 else None
        hold_dd_val = None
        hold_peak_val = None
        hold_date_val = str(item.get("hold_date") or "").strip() or None

        if hold_cost_val is not None:
            raw_dd = v98.to_float(item.get("hold_dd_pct"), 3.5)
            hold_dd_val = round(min(max(raw_dd, 1.0), 15.0), 1)
            prev_peak = v98.to_float(item.get("hold_peak"), hold_cost_val)
            cur_px = (rt["close"] if rt else (res["close"] if res else hold_cost_val)) or hold_cost_val
            cur_hi = (rt["high"] if rt else cur_px) or cur_px
            # 建仓次日及之后允许使用当日最高价推高 peak；建仓当日仅用当前现价防误计买入前冲高
            bought_earlier = bool(hold_date_val and trade_date and hold_date_val < trade_date)
            cand_peak = max(hold_cost_val, prev_peak, cur_px, cur_hi if bought_earlier else cur_px)
            hold_peak_val = round(cand_peak, 3)
            if hold_peak_val > prev_peak + 1e-4 or item.get("hold_peak") is None or item.get("hold_dd_pct") is None:
                item["hold_peak"] = hold_peak_val
                item["hold_dd_pct"] = hold_dd_val
                if not hold_date_val:
                    item["hold_date"] = trade_date
                    hold_date_val = trade_date
                pool_dirty = True

        is_manual = (item.get("source") == "manual") or (hold_cost_val is not None)
        lw_mp, lw_ap = prev_lw.get(code, (None, None))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
        mp_w = parse_lw_to_wan(lw_mp)
        ap_w = parse_lw_to_wan(lw_ap)

        if res:
            data_src_label = res.get("data_src", data_src_label)
            if res.get("hy_ok"):
                peer_ok_cnt += 1
            if "chart" in res:
                charts_map[code] = res["chart"]

            pt = normalize_pool_type(res)
            sc = int(res.get("status_code") or 0)
            has_risk = bool(res.get("has_fatal_risk", sc in FATAL_RISK_CODES))
            hit_word = res.get("hit_word", "")
            hit_cnt = int(res.get("hit_cnt") or 0)
            lights = int(res.get("lights") or 0)
            pos_pct = int(res.get("pos_pct") or 0)
            blocked_reason = res.get("blocked_reason", "")
            raw_amt_wan = res.get("raw_amt_wan") if res.get("raw_amt_wan") is not None else res.get("amt_wan")
            vwap_hold = bool(res.get("vwap_hold", True))
            r_phase = res.get("time_phase") or time_phase
            r_ratio = float(res.get("vol_ratio") or vol_ratio)
            focus_sc = int(res.get("focus_score") or 0)
            r_tech_date = res.get("tech_date") or trade_date
            r_tech_close = res.get("tech_close") if res.get("tech_close") is not None else res.get("close")

            sig, sig_tip, lw_keep, final_pos = v98.combine_v98_and_laowang(
                pt, hit_word, hit_cnt, lights, pos_pct, has_risk, blocked_reason,
                mp_w, ap_w, is_manual=is_manual, raw_amt_wan=raw_amt_wan,
                time_phase=r_phase, vol_ratio=r_ratio, vwap_hold=vwap_hold,
                is_stale_tech=False, is_intraday_broken=False,
            )
            rank_sc = v98.calc_final_rank_score(focus_sc, mp_w, ap_w, raw_amt_wan)

            rows.append({
                "code": code,
                "name": res["name"],
                "group": item.get("group", "观察"),
                "source": "manual" if is_manual else "auto",
                "hold_cost": hold_cost_val,
                "hold_peak": hold_peak_val,
                "hold_dd_pct": hold_dd_val,
                "hold_date": hold_date_val,
                "added_date": item.get("added_date", trade_date),
                "tech_date": r_tech_date,
                "tech_close": r_tech_close,
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": pt,
                "v98_tag": res.get("v98_tag", ""),
                "hit_cnt": hit_cnt,
                "hit_word": hit_word,
                "hit_charts": res.get("hit_charts", "单票全检"),
                "hy_name": res.get("hy_name", "精准宽基"),
                "peer_name": res.get("peer_name", res.get("hy_name", "精准宽基")),
                "hy_ok": bool(res.get("hy_ok", False)),
                "hy_is_proxy": False,
                "is_zt": bool(res.get("is_zt", False)),
                "data_src": res.get("data_src", data_src_label),
                "time_phase": r_phase,
                "vol_ratio": r_ratio,
                "vwap_hold": vwap_hold,
                "focus_score": focus_sc,
                "rank_score": rank_sc,
                "buy_rank": 0,
                "dragon_rank": 0,
                "mv": res.get("mv"),
                "price": res.get("close"),
                "change_pct": res.get("pct"),
                "hsl": res.get("turn"),
                "raw_amt_wan": raw_amt_wan,
                "amt_wan": raw_amt_wan,
                "winner": res.get("winner"),
                "scr": res.get("scr"),
                "lights": lights,
                "rr": res.get("rr"),
                "alpha_id": res.get("alpha_id"),
                "down_res": res.get("down_res"),
                "beta20": res.get("beta20"),
                "vcr": res.get("vcr"),
                "er10": res.get("er10"),
                "vcp_coil": bool(res.get("vcp_coil", False)),
                "vcp_tight": bool(res.get("vcp_tight", False)),
                "vol_dry": bool(res.get("vol_dry", False)),
                "alpha_hy": res.get("alpha_hy"),
                "rs_pan": res.get("rs_pan"),
                "rs_hy": res.get("rs_hy"),
                "gain60": res.get("gain60"),
                "status_code": sc,
                "pos_pct": pos_pct,
                "final_pos": final_pos,
                "price_xi": res.get("price_xi"),
                "price_bo": res.get("price_bo"),
                "price_sell": res.get("price_sell"),
                "price_stop": res.get("price_stop"),
                "tom_def": res.get("tom_def"),
                "def_label": res.get("def_label", "明防"),
                "tom_res": res.get("tom_res"),
                "c1_cmd": res.get("c1_cmd", "-"),
                "c2_top": res.get("c2_top", "-"),
                "c2_bot": res.get("c2_bot", "-"),
                "c3_top": res.get("c3_top", "-"),
                "c3_bot": res.get("c3_bot", "-"),
                "c4_top": res.get("c4_top", "-"),
                "c4_bot": res.get("c4_bot", "-"),
                "has_fatal_risk": has_risk,
                "blocked_reason": blocked_reason,
                "lw_mingpan": lw_mp,
                "lw_anpan": lw_ap,
                "signal": sig,
                "signal_tip": sig_tip,
                "lw_keep": lw_keep,
            })
        else:
            chg = ((rt["close"] - rt["prev_close"]) / rt["prev_close"] * 100.0) if rt["prev_close"] > 0 else 0.0
            fb_sig = "📌 自选保留·数据不足" if is_manual else "❌ 踢出·未过验证"
            fb_tip = "手动自选不自动踢｜K线不足60日或非主板" if is_manual else "K线不足60日或非主板"
            raw_amt = round(rt["amount"] / 10000.0, 1)
            rows.append({
                "code": code,
                "name": rt["name"] or item.get("name", code),
                "group": item.get("group", "观察"),
                "source": "manual" if is_manual else "auto",
                "hold_cost": hold_cost_val,
                "hold_peak": hold_peak_val,
                "hold_dd_pct": hold_dd_val,
                "hold_date": hold_date_val,
                "added_date": item.get("added_date", trade_date),
                "tech_date": trade_date,
                "tech_close": round(rt["close"], 2),
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": "DIAG",
                "v98_tag": "次新/非主板",
                "hit_cnt": 0, "hit_word": "", "hit_charts": "基础行情",
                "hy_name": "缺失", "peer_name": "缺失", "hy_ok": False, "hy_is_proxy": False, "is_zt": False, "data_src": "基础快照",
                "time_phase": time_phase, "vol_ratio": vol_ratio, "vwap_hold": True,
                "focus_score": 0, "rank_score": 0, "buy_rank": 0, "dragon_rank": 0,
                "mv": round(rt["float_mv"], 0),
                "price": round(rt["close"], 2),
                "change_pct": round(chg, 2),
                "hsl": round(rt["turnover"], 1),
                "raw_amt_wan": raw_amt, "amt_wan": raw_amt,
                "winner": None, "scr": None, "lights": 0, "rr": None,
                "alpha_id": None, "down_res": None, "beta20": None,
                "vcr": None, "er10": None, "vcp_coil": False, "vcp_tight": False, "vol_dry": False,
                "alpha_hy": None, "rs_pan": None, "rs_hy": None, "gain60": None,
                "status_code": 0, "pos_pct": 0, "final_pos": 0,
                "price_xi": 0, "price_bo": 0, "price_sell": 0, "price_stop": 0,
                "tom_def": None, "def_label": "明防", "tom_res": None,
                "c1_cmd": "K线不足60日或非主板", "c2_top": "-", "c2_bot": "-",
                "c3_top": "-", "c3_bot": "-", "c4_top": "今天不买｜数据不足", "c4_bot": "-",
                "has_fatal_risk": False, "blocked_reason": "K线不足60日或非主板",
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap,
                "signal": fb_sig, "signal_tip": fb_tip, "lw_keep": is_manual,
            })

    if pool_dirty:
        save_pool(pool)

    rows.sort(
        key=lambda r: (
            tier_group_py(r),
            r.get("rank_score") or 0,
            r.get("hit_cnt") or 0,
            r.get("rr") or 0,
            -(r.get("gain60") if r.get("gain60") is not None else 99.0),
        ),
        reverse=True,
    )

    b_rank, d_rank = 1, 1
    for r in rows:
        if is_buyable_action(r) and b_rank <= 3:
            r["buy_rank"] = b_rank
            b_rank += 1
        elif is_dragon_action(r) and d_rank <= 3:
            r["dragon_rank"] = d_rank
            d_rank += 1

    state_obj = {
        "update_time": now_str,
        "trade_date": trade_date,
        "tech_date": trade_date,
        "lw_date": trade_date,
        "time_phase": time_phase,
        "vol_ratio": round(float(vol_ratio), 4),
        "sh_close": f"{idx_info['close']:.2f}",
        "sh_pct": f"{idx_info['pct']:+.2f}",
        "env": env_txt,
        "data_src": data_src_label,
        "hy_cover": f"{peer_ok_cnt}/{len(rows)}",
        "lw_status": f"老王 {lw_kept}/{len(rows)}" if lw_kept > 0 else "待抓老王",
        "rows": rows,
    }
    render_outputs(state_obj, charts_map)


if __name__ == "__main__":
    main()