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
  <title>V10.4 全天候价位博弈 · 3秒交易驾驶舱</title>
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
    h1 { font-size: 18px; margin: 0; letter-spacing: -0.2px; }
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

    /* 顶部 4 筛选卡片 */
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

    /* 主列表表格 */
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
    tr.row-orange td { background: #fff7ed; }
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

    /* 二级功能弹窗（z-index=160，始终高于黑曜石详情驾驶舱 120） */
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.65); z-index: 160; align-items: center; justify-content: center; padding: 12px; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 16px; width: 100%; max-width: 440px; box-shadow: 0 12px 32px rgba(0,0,0,0.30); max-height: 92vh; overflow-y: auto; }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal p { margin: 0 0 10px 0; font-size: 12px; color: #64748b; line-height: 1.5; }
    .modal label.fld-lbl { display: block; font-size: 12px; font-weight: 700; color: #334155; margin-bottom: 4px; }
    .modal textarea, .modal input[type="text"], .modal input[type="number"], .modal input[type="password"] { width: 100%; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 10px; }
    .chk-row { display: flex; align-items: center; gap: 8px; padding: 7px 4px; font-size: 13px; border-bottom: 1px solid #f1f5f9; }
    .chk-row input { width: 18px; height: 18px; }
    .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
    .test-box { font-size: 12px; padding: 8px 10px; border-radius: 8px; background: #f8fafc; border: 1px solid #e2e8f0; margin-bottom: 8px; display: none; line-height: 1.5; }

    /* ==================== V10.4 美工级黑曜石 3 秒交易驾驶舱 ==================== */
    .chart-modal-bg { display: none; position: fixed; inset: 0; background: rgba(3,7,14,0.92); backdrop-filter: blur(4px); z-index: 120; overflow-y: auto; padding: 8px; }
    .chart-modal-bg.show { display: block; }
    .chart-sheet { max-width: 960px; margin: 0 auto; background: #090d16; color: #e2e8f0; border: 1px solid #1e293b; border-radius: 16px; padding: 14px; box-shadow: 0 20px 50px rgba(0,0,0,0.65); }
    .cs-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; padding-bottom: 10px; margin-bottom: 10px; border-bottom: 1px solid rgba(148,163,184,0.14); }
    .cs-title { font-size: 17px; font-weight: 800; color: #f8fafc; letter-spacing: -0.2px; }
    .cs-sub { font-size: 11.5px; color: #94a3b8; margin-top: 3px; }
    .cs-close { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 9px; padding: 6px 12px; font-size: 12.5px; font-weight: 700; cursor: pointer; flex-shrink: 0; }
    .m-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; background: #0f1624; padding: 4px; border-radius: 11px; border: 1px solid #1e293b; }
    .m-tab { border: none; background: transparent; color: #94a3b8; padding: 8px 10px; border-radius: 8px; font-size: 13px; font-weight: 700; cursor: pointer; text-align: center; transition: all .15s; }
    .m-tab.active { background: linear-gradient(135deg, #facc15, #eab308); color: #0f172a; box-shadow: 0 2px 10px rgba(234,179,8,0.28); }

    /* 1. 红绿灯决策头灯 */
    .hero-box { border-radius: 13px; padding: 13px 14px; margin-bottom: 10px; border: 1px solid rgba(255,255,255,0.1); position: relative; overflow: hidden; }
    .hero-buy { background: linear-gradient(135deg, rgba(22,163,74,0.24), rgba(15,23,42,0.92)); border-color: rgba(74,222,128,0.45); }
    .hero-breakout { background: linear-gradient(135deg, rgba(234,88,12,0.28), rgba(15,23,42,0.92)); border-color: rgba(251,146,60,0.5); }
    .hero-warn { background: linear-gradient(135deg, rgba(217,119,6,0.26), rgba(15,23,42,0.92)); border-color: rgba(251,191,36,0.45); }
    .hero-wait { background: linear-gradient(135deg, rgba(37,99,235,0.22), rgba(15,23,42,0.92)); border-color: rgba(96,165,250,0.4); }
    .hero-danger { background: linear-gradient(135deg, rgba(220,38,38,0.28), rgba(15,23,42,0.94)); border-color: rgba(248,113,113,0.55); }
    .hero-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
    .hero-badge { font-size: 16px; font-weight: 900; color: #fff; letter-spacing: 0.2px; }
    .hero-meta { font-size: 11px; color: #cbd5e1; background: rgba(15,23,42,0.72); padding: 3px 8px; border-radius: 999px; border: 1px solid rgba(148,163,184,0.2); }
    .hero-desc { font-size: 13px; line-height: 1.6; color: #f1f5f9; margin: 0; }

    /* 2. 可视化价位空间标尺（一眼看清肉和坑） */
    .ruler-card { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .ruler-hd { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; font-size: 12.5px; font-weight: 800; color: #f8fafc; }
    .ruler-stage { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: #1e293b; color: #38bdf8; }
    .ruler-wrap { position: relative; padding: 22px 4px 8px 4px; }
    .ruler-track { position: relative; height: 10px; border-radius: 999px; background: #1e293b; overflow: visible; }
    .ruler-seg { position: absolute; top: 0; height: 10px; border-radius: 999px; }
    .ruler-tick { position: absolute; top: -4px; width: 2px; height: 18px; background: rgba(226,232,240,0.45); transform: translateX(-50%); }
    .ruler-dot { position: absolute; top: 50%; width: 16px; height: 16px; border-radius: 50%; background: #fff; border: 3px solid #facc15; box-shadow: 0 0 12px rgba(250,204,21,0.85); transform: translate(-50%, -50%); z-index: 4; }
    .ruler-dot-lbl { position: absolute; top: -24px; transform: translateX(-50%); font-size: 11px; font-weight: 800; color: #0f172a; background: #facc15; padding: 1px 6px; border-radius: 5px; white-space: nowrap; z-index: 5; }
    .ruler-labels { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 10px; }
    .rl-item { background: #141d2e; border: 1px solid #1f2b42; border-radius: 8px; padding: 6px 5px; text-align: center; }
    .rl-item .k { font-size: 10.5px; color: #94a3b8; }
    .rl-item .v { font-size: 13px; font-weight: 800; margin-top: 2px; }
    .rl-item .d { font-size: 10.5px; margin-top: 1px; font-weight: 600; }
    .ruler-kpi { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 8px; padding-top: 8px; border-top: 1px dashed #24324a; }
    .rk-pill { background: #0b111e; border: 1px solid #1e293b; border-radius: 8px; padding: 6px; text-align: center; }
    .rk-pill .k { font-size: 10.5px; color: #94a3b8; }
    .rk-pill .v { font-size: 13px; font-weight: 800; margin-top: 2px; }

    /* 3. 空仓 / 持仓唯一行动指令卡 */
    .act-card { background: #0f1624; border: 1px solid #1e293b; border-left: 4px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 10px; }
    .act-card.hold-danger { border-left-color: #ef4444; background: linear-gradient(135deg, rgba(127,29,29,0.35), #0f1624); }
    .act-card.hold-profit { border-left-color: #facc15; background: linear-gradient(135deg, rgba(113,63,18,0.32), #0f1624); }
    .act-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 7px; font-size: 13px; font-weight: 800; color: #f8fafc; flex-wrap: wrap; }
    .act-steps { margin: 0; padding-left: 17px; font-size: 12.8px; line-height: 1.65; color: #e2e8f0; }
    .act-steps li { margin-bottom: 4px; }
    .cond-box { margin-top: 8px; background: #090e1a; border: 1px dashed #334155; border-radius: 9px; padding: 8px 10px; font-size: 12px; line-height: 1.6; color: #cbd5e1; }

    /* 4. 零重复 2x2 极简底牌网格 */
    .intel-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 10px; }
    .ig-card { background: #0f1624; border: 1px solid #1e293b; border-radius: 11px; padding: 10px 11px; }
    .ig-t { font-size: 11.5px; font-weight: 800; color: #94a3b8; margin-bottom: 5px; display: flex; justify-content: space-between; align-items: center; }
    .ig-main { font-size: 12.8px; font-weight: 700; color: #f8fafc; line-height: 1.5; }
    .ig-sub { font-size: 11.8px; color: #cbd5e1; line-height: 1.55; margin-top: 3px; }
    @media (max-width: 560px) { .intel-grid { grid-template-columns: 1fr; } }

    /* 5. 可折叠深度明细 & 排雷区 */
    .fold-box { background: #0f1624; border: 1px solid #1e293b; border-radius: 11px; margin-bottom: 10px; overflow: hidden; }
    .fold-box summary { list-style: none; padding: 10px 12px; font-size: 12.8px; font-weight: 800; color: #cbd5e1; cursor: pointer; display: flex; justify-content: space-between; align-items: center; user-select: none; }
    .fold-box summary::-webkit-details-marker { display: none; }
    .fold-box[open] summary { border-bottom: 1px solid #1e293b; color: #facc15; }
    .fold-body { padding: 10px 12px; font-size: 12.5px; line-height: 1.65; color: #e2e8f0; }
    .brief-ul { margin: 4px 0 8px 0; padding-left: 18px; }
    .brief-ul li { margin-bottom: 3px; }

    .b-good { color: #4ade80; font-weight: 700; }
    .b-warn { color: #fbbf24; font-weight: 700; }
    .b-bad { color: #f87171; font-weight: 700; }
    .b-hi { color: #38bdf8; font-weight: 700; }
    .intel-bar { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 6px; }
    .intel-btn { background: #162033; color: #e2e8f0; border: 1px solid #2b3b55; border-radius: 8px; padding: 7px 11px; font-size: 12px; font-weight: 700; text-decoration: none; display: inline-flex; align-items: center; gap: 4px; cursor: pointer; }
    .intel-btn:hover { background: #24324a; }
    .intel-alert { background: #3b1319; border: 1px solid #991b1b; color: #fecaca; border-radius: 9px; padding: 8px 11px; font-size: 12.5px; line-height: 1.55; margin-bottom: 10px; }

    /* 四联图区域 */
    .pane-box { background: #0e131d; border: 1px solid #1f2937; border-radius: 10px; margin-bottom: 8px; padding: 7px 9px; }
    .pane-txt { font-size: 11.5px; line-height: 1.45; margin-bottom: 4px; }
    .pane-bot { font-size: 11.5px; line-height: 1.45; margin-top: 4px; padding-top: 4px; border-top: 1px dashed #253046; }
    .c-main { height: 245px; width: 100%; }
    .c-sub { height: 145px; width: 100%; }
    .c-lights { height: 115px; width: 100%; }
    .c-rad { height: 155px; width: 100%; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📋 V10.4 价位博弈 · 3秒交易驾驶舱</h1>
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
      <button class="btn btn-gray" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在用 V10.4 引擎重算280天全量四图...')">☁️ 云端重算</button>
      <button class="btn btn-gray" onclick="openImportModal()">📋 手动粘贴</button>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>

    <div id="statusBar" class="status-bar"></div>
    <div id="holdAlarmBar" class="hold-alarm"></div>

    <!-- 4 个顶部数字卡片全部可点击筛选 -->
    <div class="cards">
      <div class="card card-buy" id="cardBuy" onclick="setViewTab('buy')">
        <div class="lbl">现价可买/强板</div>
        <div class="num c-green" id="cntBuy">0</div>
        <div class="hint">实时赔率合格</div>
      </div>
      <div class="card card-wait" id="cardWait" onclick="setViewTab('wait')">
        <div class="lbl">偏高/早盘/待验</div>
        <div class="num c-blue" id="cntWait">0</div>
        <div class="hint">含好票等低吸</div>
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
      <button class="vtab" id="tabStrict" onclick="setViewTab('strict')">✅ 留池(实操+等吸+待验+自选) (<span id="tCntStrict">0</span>)</button>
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
                <span>股票（点名称进3秒驾驶舱）</span>
              </div>
            </th>
            <th>客观总分</th>
            <th class="col-v98">严格赛道 / 精准宽基</th>
            <th>现价 / 涨幅</th>
            <th>换手 / 实时赔率</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘</th>
            <th>实时价位裁决 / 持仓守护</th>
            <th class="col-v98">价位态 &amp; VCP/ER/抗跌</th>
            <th>低吸 / 突破</th>
            <th>压力 / 止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      V10.4 实装 15 秒实时价位空间闸门（顶压/正乖离自动标橙防追高，拒绝赔率倒挂）；选股全程静音，钉钉仅由 hold_monitor.py 为持仓异动报警。
    </div>
  </div>

  <!-- V10.4 黑曜石 3 秒交易驾驶舱弹窗 -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <div class="chart-sheet" id="chartSheet"></div>
  </div>

  <!-- 录入/修改持仓成本与移动回撤线弹窗（z-index=160） -->
  <div class="modal-bg" id="holdModal">
    <div class="modal">
      <h3 id="holdModalTitle">💼 设置持仓成本与移动回撤线</h3>
      <p>保存后会同步到云端 <code>stock_pool.json</code>，后台 <b>hold_monitor.py</b> 会自动在盘中为你钉钉盯防：<b>压力位突破/滞涨、移动回撤线、保本底线、破止损位</b>。</p>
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

  <!-- 跑 V10.4 全天候选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V10.4 全天候零估算选股</h3>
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