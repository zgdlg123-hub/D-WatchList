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
  <title>V10.6 全天候实时风控 · 3秒交易驾驶舱</title>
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
    .wrap { max-width: 1660px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    h1 { font-size: 18px; margin: 0; letter-spacing: -0.2px; }
    .meta { font-size: 12px; color: #64748b; line-height: 1.5; }

    /* V10.6 四层全链路数据时效雷达（点击即刷新） */
    .fresh-bar { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 8px; }
    @media (max-width: 720px) { .fresh-bar { grid-template-columns: repeat(2, 1fr); } }
    .fr-chip { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 7px 9px; border-radius: 9px; border: 1px solid #cbd5e1; background: #f8fafc; color: #1e293b; font-size: 11.8px; font-weight: 600; cursor: pointer; transition: all .15s; text-align: left; }
    .fr-chip:active { transform: scale(0.98); }
    .fr-chip.ok { background: #f0fdf4; border-color: #86efac; color: #166534; }
    .fr-chip.warn { background: #fffbeb; border-color: #fcd34d; color: #92400e; }
    .fr-chip.danger { background: #fef2f2; border-color: #fca5a5; color: #991b1b; }
    .fr-chip.busy { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
    .fr-chip .fr-act { font-size: 10.5px; font-weight: 800; padding: 2px 6px; border-radius: 999px; background: rgba(255,255,255,0.85); border: 1px solid rgba(15,23,42,0.1); white-space: nowrap; flex-shrink: 0; }

    /* 全主板真实广度/冰点油门横幅 */
    .breadth-bar { display: none; padding: 7px 11px; border-radius: 9px; font-size: 12px; font-weight: 700; margin-bottom: 8px; line-height: 1.5; border: 1px solid #e2e8f0; }
    .breadth-bar.show { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; }
    .breadth-bar.warm { background: #f0fdf4; border-color: #bbf7d0; color: #166534; }
    .breadth-bar.diverge { background: #fffbeb; border-color: #fde68a; color: #92400e; }
    .breadth-bar.freeze { background: #eff6ff; border-color: #60a5fa; color: #1e3a8a; border-width: 2px; }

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
    .vtab-quasi { border-color: #f97316; background: #fff7ed; color: #c2410c; }
    .vtab-quasi.active { background: #ea580c; color: #fff; border-color: #ea580c; }

    /* 主列表表格 */
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #e2e8f0; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 1380px; font-size: 12.5px; }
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
    .quasi-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #ffedd5; color: #c2410c; border: 1px solid #fb923c; margin-left: 4px; vertical-align: middle; }
    .hold-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #dbeafe; color: #1d4ed8; border: 1px solid #60a5fa; margin-left: 4px; vertical-align: middle; }
    .hold-pill.danger { background: #fee2e2; color: #b91c1c; border-color: #ef4444; }
    .hold-pill.profit { background: #fef9c3; color: #854d0e; border-color: #eab308; }
    .loss-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 4px; border-radius: 4px; background: #fef2f2; color: #b91c1c; border: 1px solid #fca5a5; margin-left: 3px; vertical-align: middle; }
    .score-pill { display: inline-block; font-size: 11px; font-weight: 800; padding: 2px 6px; border-radius: 6px; background: #0f172a; color: #ffd60a; }
    .score-pill.low { background: #e2e8f0; color: #64748b; }
    .lw-age { display: inline-block; font-size: 10.5px; margin-top: 2px; padding: 1px 5px; border-radius: 4px; cursor: pointer; text-decoration: underline; }
    .lw-age.ok { color: #0f766e; background: #f0fdfa; }
    .lw-age.warn { color: #b45309; background: #fffbeb; font-weight: 700; }
    .lw-age.exp { color: #b91c1c; background: #fef2f2; font-weight: 800; }
    tr.row-green td { background: #e8f8ec; }
    tr.row-dragon td { background: #fff1f2; }
    tr.row-quasi td { background: #fff7ed; }
    tr.row-orange td { background: #fff7ed; }
    tr.row-yellow td { background: #fef9db; }
    tr.row-blue td { background: #eff6ff; }
    tr.row-manual td { background: #f8fafc; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 700; color: #0f172a; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .tag { font-size: 11px; color: #7e22ce; font-weight: 700; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; max-width: 265px; overflow: hidden; text-overflow: ellipsis; }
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

    /* ==================== V10.6 美工级黑曜石 3 秒交易驾驶舱 ==================== */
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

    /* 1. 三段式红绿灯决策头灯 */
    .hero-box { border-radius: 13px; padding: 13px 14px; margin-bottom: 10px; border: 1px solid rgba(255,255,255,0.1); position: relative; overflow: hidden; }
    .hero-buy { background: linear-gradient(135deg, rgba(22,163,74,0.24), rgba(15,23,42,0.92)); border-color: rgba(74,222,128,0.45); }
    .hero-breakout { background: linear-gradient(135deg, rgba(234,88,12,0.28), rgba(15,23,42,0.92)); border-color: rgba(251,146,60,0.5); }
    .hero-warn { background: linear-gradient(135deg, rgba(217,119,6,0.26), rgba(15,23,42,0.92)); border-color: rgba(251,191,36,0.45); }
    .hero-wait { background: linear-gradient(135deg, rgba(37,99,235,0.22), rgba(15,23,42,0.92)); border-color: rgba(96,165,250,0.4); }
    .hero-danger { background: linear-gradient(135deg, rgba(220,38,38,0.28), rgba(15,23,42,0.94)); border-color: rgba(248,113,113,0.55); }
    .hero-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 7px; }
    .hero-badge { font-size: 16px; font-weight: 900; color: #fff; letter-spacing: 0.2px; }
    .hero-meta { font-size: 11px; color: #cbd5e1; background: rgba(15,23,42,0.72); padding: 3px 8px; border-radius: 999px; border: 1px solid rgba(148,163,184,0.2); }
    .hero-tri { display: flex; flex-direction: column; gap: 5px; font-size: 12.8px; line-height: 1.55; color: #f1f5f9; }
    .hero-tri-row b { color: #facc15; margin-right: 4px; }
    .cs-fresh-row { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .cs-fr-btn { background: #141d2e; color: #cbd5e1; border: 1px solid #2b3b55; border-radius: 7px; padding: 5px 9px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
    .cs-fr-btn.warn { border-color: #f59e0b; color: #fde68a; background: rgba(180,83,9,0.25); }
    .cs-fr-btn.danger { border-color: #ef4444; color: #fecaca; background: rgba(185,28,28,0.3); }

    /* 2. 可视化价位空间标尺 */
    .ruler-card { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .ruler-hd { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; font-size: 12.5px; font-weight: 800; color: #f8fafc; gap: 6px; flex-wrap: wrap; }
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
    .ig-t { font-size: 11.5px; font-weight: 800; color: #94a3b8; margin-bottom: 5px; display: flex; justify-content: space-between; align-items: center; gap: 4px; }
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
        <h1>📋 V10.6 实时风控 · 3秒交易驾驶舱</h1>
        <div class="meta" id="metaLine">更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 9px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <!-- V10.6 四层全链路数据时效雷达（点击即刷新） -->
    <div class="fresh-bar">
      <button class="fr-chip ok" id="frQuoteBtn" onclick="refreshLiveQuotes(true)">
        <span id="frQuoteTxt">🟢 现价 等待刷新</span>
        <span class="fr-act">点我强刷</span>
      </button>
      <button class="fr-chip" id="frScanBtn" onclick="openScreenModal()">
        <span id="frScanTxt">🟣 全扫 --</span>
        <span class="fr-act">点我重扫</span>
      </button>
      <button class="fr-chip" id="frTechBtn" onclick="triggerCloudWatch('watch_only', '正在用 V10.6 引擎重算监控池四图与风控...')">
        <span id="frTechTxt">☁️ 四图 --</span>
        <span class="fr-act">点我重算</span>
      </button>
      <button class="fr-chip" id="frLwBtn" onclick="goFetchPendingLaowang()">
        <span id="frLwTxt">⚡ 老王 待检</span>
        <span class="fr-act">一键复验</span>
      </button>
    </div>

    <!-- V10.6 全主板真实涨跌广度 & 冰点油门横幅 -->
    <div id="breadthBar" class="breadth-bar"></div>

    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 全天候选股</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 全部去老王验资</button>
      <button class="btn btn-green" id="btnLocalRefresh" onclick="refreshLocalFourCharts()">🔄 刷新四图(免遥控)</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 批量加股</button>
      <button class="btn btn-gray" onclick="selectKickCandidates()">🧹 勾选待踢票</button>
      <button class="btn btn-red" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 批量删除</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
      <button class="btn btn-gray" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在用 V10.6 引擎重算监控池四图...')">☁️ 云端重算</button>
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
        <div class="hint">实时风控+分数合格</div>
      </div>
      <div class="card card-wait" id="cardWait" onclick="setViewTab('wait')">
        <div class="lbl">偏高/过期/待验</div>
        <div class="num c-blue" id="cntWait">0</div>
        <div class="hint">含等低吸与待复验</div>
      </div>
      <div class="card card-kick" id="cardKick" onclick="setViewTab('kick')">
        <div class="lbl">淘汰/分低/待踢</div>
        <div class="num c-red" id="cntKick">0</div>
        <div class="hint">点击看可清理票</div>
      </div>
      <div class="card card-all" id="cardAll" onclick="setViewTab('all')">
        <div class="lbl">监控总池</div>
        <div class="num" id="cntTotal">0</div>
        <div class="hint">点击看全部</div>
      </div>
    </div>

    <div class="view-tabs">
      <button class="vtab vtab-gold" id="tabFocus" onclick="setViewTab('focus')">🏆 今日精选(≥65非亏) (<span id="tCntFocus">0</span>)</button>
      <button class="vtab vtab-hold" id="tabHold" onclick="setViewTab('hold')">💼 我的持仓 (<span id="tCntHold">0</span>)</button>
      <button class="vtab" id="tabStrict" onclick="setViewTab('strict')">✅ 留池(稳健+等吸+自选) (<span id="tCntStrict">0</span>)</button>
      <button class="vtab vtab-quasi" id="tabQuasi" onclick="setViewTab('quasi')">⚡ 准强板(独立进攻) (<span id="tCntQuasi">0</span>)</button>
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
            <th>总分 / 门槛</th>
            <th class="col-v98">严格赛道 / 精准宽基</th>
            <th>现价 / 涨幅</th>
            <th>换手 / 实时赔率</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘 / 时效</th>
            <th>15秒实时风控裁决 / 持仓守护</th>
            <th class="col-v98">实时盘口态 &amp; 底峰/ER</th>
            <th>低吸 / 突破</th>
            <th>压力 / 止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      V10.6 实装四层全链路时效雷达 + 15 秒实时五重风控熔断 + 全主板冰点油门 + 准强板独立隔离池 + 分池双阶分数线；选股静音，钉钉仅由 hold_monitor.py 为持仓异动报警。
    </div>
  </div>

  <!-- V10.6 黑曜石 3 秒交易驾驶舱弹窗 -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <div class="chart-sheet" id="chartSheet"></div>
  </div>

  <!-- 录入/修改持仓成本与移动回撤线弹窗（z-index=160） -->
  <div class="modal-bg" id="holdModal">
    <div class="modal">
      <h3 id="holdModalTitle">💼 设置持仓成本与移动回撤线</h3>
      <p>保存后会同步到云端 <code>stock_pool.json</code>，后台 <b>hold_monitor.py</b> 会自动在盘中为你钉钉盯防：<b>压力位突破/滞涨、移动回撤线、保本底线、破止损位</b>（持仓永不按分数自动踢出）。</p>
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
      <h3>📋 手动粘贴老王数据（自动写入当前时间戳）</h3>
      <p>如未自动跳回，可粘贴多行内容（每行：<code>代码,明盘,暗盘</code>）：</p>
      <textarea id="importText" rows="6" placeholder="粘贴多行 代码,明盘,暗盘 ..."></textarea>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('importModal')">取消</button>
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并终筛</button>
      </div>
    </div>
  </div>

  <!-- 跑 V10.6 全天候选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V10.6 全天候低风险选股（默认 15~500 亿）</h3>
      <p>选股完全静默不发钉钉；已实装<b>分池双阶分数线 + 全主板冰点广度 + 准强板独立隔离池</b>；<b>手动自选与持仓股永久 0 分豁免保留</b>：</p>
      <label class="chk-row"><input type="checkbox" id="chk3Act" checked> 条件一：真3图共振（强板 / 准强板 / 底启 / 中启 / 右侧）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Act" checked> 条件二：真2图共振（强板 / 准强板 / 底启 / 中启 / 右侧）</label>
      <label class="chk-row"><input type="checkbox" id="chk3Di" checked> 条件三：真3图同[底]抗跌潜伏（0灯豁免 · 门槛45分）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Di" checked> 条件四：真2图同[底]抗跌潜伏（0灯豁免 · 门槛45分）</label>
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
      <p>可一次输入多只，用空格、逗号或换行隔开。手动加入的票哪怕未过买点或低分也会永久保留，由你自行决定删除：<br><b>贵州茅台 平安银行 000001</b></p>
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
const LW_CACHE_KEY = "DWL_LW_CACHE_V4";
const HOLD_CACHE_KEY = "DWL_HOLDINGS_V2";
const OLD_HOLD_KEY = "DWL_HOLDINGS_V1";
try {
  localStorage.removeItem("DWL_LW_CACHE_V1");
  localStorage.removeItem("DWL_LW_CACHE_V2");
  localStorage.removeItem("DWL_LW_CACHE_V3");
} catch (_) {}

// V10.6 分池双阶分数线（与 core_v98.py 100% 同步；持仓与手动自选 0 分永不踢）
const POOL_MIN_TOTAL_SCORE = {
  RIGHT: 58,
  BOTTOM_START: 52,
  MID_START: 62,
  BOTTOM_SEED: 45,
  DRAGON_BOARD: 62,
  QUASI_BOARD: 65,
};
const FEATURED_MIN_SCORE = 65;
const LW_WARN_MINS = 60;
const LW_EXPIRE_MINS = 90;
const TECH_WARN_MINS = 45;
const SCAN_WARN_MINS = 60;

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
let LAST_LIVE_MS = 0;
let LIVE_QUOTE_DATE = "";
let STALE_WARNED = false;
let CLOUD_RUNNING_MODE = "";
let CLOUD_START_MS = 0;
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

// ==================== V10.6 A股交易分钟智能时钟（午休自动暂停 · 盘后定格） ====================
function getBjPartsNow() {
  const bj = new Date(Date.now() + 8 * 3600000);
  const y = bj.getUTCFullYear();
  const mo = String(bj.getUTCMonth() + 1).padStart(2, "0");
  const d = String(bj.getUTCDate()).padStart(2, "0");
  const h = String(bj.getUTCHours()).padStart(2, "0");
  const mi = String(bj.getUTCMinutes()).padStart(2, "0");
  const s = String(bj.getUTCSeconds()).padStart(2, "0");
  return {
    dateStr: `${y}-${mo}-${d}`,
    timeStr: `${h}:${mi}:${s}`,
    hmStr: `${h}:${mi}`,
    fullStr: `${y}-${mo}-${d} ${h}:${mi}:${s}`,
    dow: bj.getUTCDay(),
    hm: bj.getUTCHours() * 60 + bj.getUTCMinutes(),
  };
}

function hmToTradeMin(hm) {
  if (hm <= 9 * 60 + 30) return 0;
  if (hm <= 11 * 60 + 30) return hm - (9 * 60 + 30);
  if (hm < 13 * 60) return 120;
  if (hm < 15 * 60) return 120 + (hm - 13 * 60);
  return 240;
}

function parseTsParts(tsVal) {
  if (!tsVal) return null;
  if (typeof tsVal === "number" || /^\d{10,13}$/.test(String(tsVal).trim())) {
    const n = Number(tsVal);
    const ms = n > 1e11 ? n : n * 1000;
    const bj = new Date(ms + 8 * 3600000);
    const y = bj.getUTCFullYear();
    const mo = String(bj.getUTCMonth() + 1).padStart(2, "0");
    const d = String(bj.getUTCDate()).padStart(2, "0");
    const h = bj.getUTCHours();
    const mi = bj.getUTCMinutes();
    return {
      dateStr: `${y}-${mo}-${d}`,
      hmStr: `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`,
      hm: h * 60 + mi,
    };
  }
  const s = String(tsVal).trim().replace(/\//g, "-");
  const m = s.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})/);
  if (m) {
    const h = parseInt(m[2], 10), mi = parseInt(m[3], 10);
    return { dateStr: m[1], hmStr: `${m[2]}:${m[3]}`, hm: h * 60 + mi };
  }
  return null;
}

function calcTradingMinsJs(tsVal) {
  const p = parseTsParts(tsVal);
  if (!p) return null;
  const nowP = getBjPartsNow();
  const refDate = getEffectiveTradeDate() || nowP.dateStr;
  if (p.dateStr !== refDate) return 9999;
  const ctx = getLiveTimeContext();
  const curTm = ctx.isLive ? hmToTradeMin(nowP.hm) : 240;
  const pastTm = hmToTradeMin(p.hm);
  return Math.max(0, curTm - pastTm);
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
  const nowP = getBjPartsNow();
  const isWeekday = nowP.dow >= 1 && nowP.dow <= 5;
  const inSession = isWeekday && nowP.hm >= (9 * 60 + 25) && nowP.hm < (15 * 60);
  const isHoliday = Boolean(LIVE_QUOTE_DATE && LIVE_QUOTE_DATE < nowP.dateStr);

  if (inSession && !isHoliday) {
    let fromOpen = 240;
    if (nowP.hm < 9 * 60 + 30) fromOpen = 0;
    else if (nowP.hm <= 11 * 60 + 30) fromOpen = Math.max(1, nowP.hm - (9 * 60 + 30));
    else if (nowP.hm < 13 * 60) fromOpen = 120;
    else fromOpen = Math.min(240, 120 + (nowP.hm - 13 * 60));

    const phase = fromOpen <= 0 ? "CALL_AUCTION" : (fromOpen < 30 ? "EARLY_BAN" : (fromOpen < 210 ? "INTRADAY" : "TAIL_CONFIRM"));
    return { bjDate: nowP.dateStr, timePhase: phase, volRatio: expectedVolRatioJs(fromOpen), isLive: true, isLunch: (nowP.hm >= 11 * 60 + 30 && nowP.hm < 13 * 60) };
  }
  return { bjDate: nowP.dateStr, timePhase: "AFTER_HOURS", volRatio: 1.0, isLive: false, isLunch: false };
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

// ==================== V10.6 四层数据时效雷达 & 全主板真实广度横幅 ====================
function renderFreshnessBar() {
  const ctx = getLiveTimeContext();
  const rows = STATE.rows || [];
  const nowMs = Date.now();

  // 1. 实时行情心跳
  const qBtn = document.getElementById("frQuoteBtn");
  const qTxt = document.getElementById("frQuoteTxt");
  if (qBtn && qTxt) {
    const qGapSec = LAST_LIVE_MS > 0 ? Math.round((nowMs - LAST_LIVE_MS) / 1000) : 999;
    if (!AUTO_LIVE) {
      qBtn.className = "fr-chip warn";
      qTxt.textContent = `⏸ 现价暂停(${LAST_LIVE_TIME})`;
    } else if (LAST_LIVE_MS > 0 && qGapSec > 45 && ctx.isLive) {
      qBtn.className = "fr-chip warn";
      qTxt.textContent = `⚠️ 现价滞后${qGapSec}秒`;
    } else {
      qBtn.className = "fr-chip ok";
      qTxt.textContent = `🟢 现价 ${LAST_LIVE_TIME}`;
    }
  }

  // 2. 全主板选股时效
  const sBtn = document.getElementById("frScanBtn");
  const sTxt = document.getElementById("frScanTxt");
  if (sBtn && sTxt) {
    if (CLOUD_RUNNING_MODE === "screen_and_watch") {
      const sec = Math.max(1, Math.round((nowMs - CLOUD_START_MS) / 1000));
      sBtn.className = "fr-chip busy";
      sTxt.textContent = `⏳ 全扫中(${sec}秒)`;
    } else {
      const sp = parseTsParts(STATE.scan_ts);
      const sAge = calcTradingMinsJs(STATE.scan_ts);
      if (!sp) {
        sBtn.className = "fr-chip";
        sTxt.textContent = `🟣 全扫 未记录`;
      } else if (sAge >= 9999) {
        sBtn.className = "fr-chip danger";
        sTxt.textContent = `🔴 全扫 ${sp.dateStr.slice(5)} ${sp.hmStr}(跨日)`;
      } else if (!ctx.isLive) {
        sBtn.className = "fr-chip ok";
        sTxt.textContent = `🟣 全扫 ${sp.hmStr}(收盘定格)`;
      } else if (sAge >= SCAN_WARN_MINS) {
        sBtn.className = "fr-chip warn";
        sTxt.textContent = `🟠 全扫 ${sp.hmStr}(已过${sAge}分)`;
      } else {
        sBtn.className = "fr-chip ok";
        sTxt.textContent = `🟣 全扫 ${sp.hmStr}(${sAge}分前${ctx.isLunch ? "·午休" : ""})`;
      }
    }
  }

  // 3. 监控池四图重算时效
  const tBtn = document.getElementById("frTechBtn");
  const tTxt = document.getElementById("frTechTxt");
  if (tBtn && tTxt) {
    if (CLOUD_RUNNING_MODE === "watch_only" || CLOUD_RUNNING_MODE === "ocr_and_watch") {
      const sec = Math.max(1, Math.round((nowMs - CLOUD_START_MS) / 1000));
      tBtn.className = "fr-chip busy";
      tTxt.textContent = `⏳ 四图重算(${sec}秒)`;
    } else {
      const tp = parseTsParts(STATE.tech_ts);
      const tAge = calcTradingMinsJs(STATE.tech_ts);
      const anyStale = rows.some(isRowStaleTech);
      if (anyStale || (tAge !== null && tAge >= 9999)) {
        tBtn.className = "fr-chip danger";
        tTxt.textContent = `🔴 四图 ${STATE.tech_date || "昨日"}过期`;
      } else if (!tp) {
        tBtn.className = "fr-chip";
        tTxt.textContent = `☁️ 四图 ${STATE.update_time || "--"}`;
      } else if (!ctx.isLive) {
        tBtn.className = "fr-chip ok";
        tTxt.textContent = `☁️ 四图 ${tp.hmStr}(收盘定格)`;
      } else if (tAge >= TECH_WARN_MINS) {
        tBtn.className = "fr-chip warn";
        tTxt.textContent = `🟠 四图 ${tp.hmStr}(已过${tAge}分)`;
      } else {
        tBtn.className = "fr-chip ok";
        tTxt.textContent = `☁️ 四图 ${tp.hmStr}(${tAge}分前${ctx.isLunch ? "·午休" : ""})`;
      }
    }
  }

  // 4. 老王明暗盘全池时效
  const lBtn = document.getElementById("frLwBtn");
  const lTxt = document.getElementById("frLwTxt");
  if (lBtn && lTxt) {
    let missCnt = 0, expCnt = 0, warnCnt = 0, okCnt = 0;
    rows.forEach(r => {
      const hasLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
      if (!hasLw) {
        if (!isRowKick(r)) missCnt++;
      } else if (r._lwExp) {
        expCnt++;
      } else if (r._lwWarn) {
        warnCnt++;
      } else {
        okCnt++;
      }
    });
    const needCnt = missCnt + expCnt;
    if (expCnt > 0) {
      lBtn.className = "fr-chip danger";
      lTxt.textContent = `🔴 老王 ${expCnt}过期/${missCnt}待验`;
    } else if (missCnt > 0 || warnCnt > 0) {
      lBtn.className = "fr-chip warn";
      lTxt.textContent = `🟡 老王 ${missCnt}待验/${warnCnt}待复验`;
    } else if (rows.length > 0) {
      lBtn.className = "fr-chip ok";
      lTxt.textContent = `🟢 老王 ${okCnt}/${rows.length}新鲜`;
    } else {
      lBtn.className = "fr-chip";
      lTxt.textContent = `⚡ 老王 空池`;
    }
    const actEl = lBtn.querySelector(".fr-act");
    if (actEl) actEl.textContent = needCnt > 0 ? `验这${needCnt}只` : (warnCnt > 0 ? `复验${warnCnt}只` : "全部复验");
  }
}

function renderBreadthBar() {
  const el = document.getElementById("breadthBar");
  if (!el) return;
  const mb = STATE.market_breadth;
  if (!mb || !mb.total) {
    el.className = "breadth-bar";
    return;
  }
  const tp = parseTsParts(mb.ts);
  const tsTxt = tp ? tp.hmStr : "";
  if (mb.is_freeze) {
    el.className = "breadth-bar show freeze";
    el.innerHTML = `<span>🥶 <b>全主板真实冰点</b>：仅上涨 <b>${mb.up_ratio}%</b>（涨${mb.up_cnt} / 跌${mb.down_cnt} · 涨停${mb.zt_cnt} / 跌停${mb.dt_cnt}）</span><span>🛡️ 自动禁开准强板/中部再启 · 稳健池仓位已减半（${tsTxt}）</span>`;
  } else if (mb.is_diverge) {
    el.className = "breadth-bar show diverge";
    el.innerHTML = `<span>🌤️ <b>全主板分化震荡</b>：上涨 <b>${mb.up_ratio}%</b>（涨${mb.up_cnt} / 跌${mb.down_cnt} · 涨停${mb.zt_cnt} / 跌停${mb.dt_cnt}）</span><span>🎯 只认高分强抗跌票，不追跟风杂毛（${tsTxt}）</span>`;
  } else {
    el.className = "breadth-bar show warm";
    el.innerHTML = `<span>☀️ <b>全主板情绪偏暖</b>：上涨 <b>${mb.up_ratio}%</b>（涨${mb.up_cnt} / 跌${mb.down_cnt} · 涨停${mb.zt_cnt} / 跌停${mb.dt_cnt}）</span><span>✅ 正常按分池分数线与实时赔率执行（${tsTxt}）</span>`;
  }
}

// ==================== V10.6 15秒实时五重风控熔断引擎 ====================
function evaluatePriceAction(r, ctx) {
  const price = Number(r.price || 0);
  const pStop = Number(r.price_stop || 0);
  const pXi = Number(r.price_xi || 0);
  const pBo = Number(r.price_bo || 0);
  const pSell = Number(r.price_sell || 0);
  const pRes = pSell > 0 ? pSell : Number(r.tom_res || 0);
  const todayRes = Number(r.today_res || pRes || 0);
  const dayHigh = Math.max(Number(r.day_high || 0), price);
  const dayLow = Number(r.day_low || 0) > 0 ? Math.min(Number(r.day_low), price) : price;
  const openP = Number(r.day_open || 0) > 0 ? Number(r.day_open) : price;
  const chg = Number(r.change_pct || 0);
  const vwapHold = (r.vwap_hold !== false);
  const isZt = Boolean(r.is_zt) || chg >= 9.75;
  const pt = r.pool_type || "DIAG";
  const isQuasi = (pt === "QUASI_BOARD");
  const isDragon = (pt === "DRAGON_BOARD");

  const amp = Math.max(dayHigh - dayLow, 0.001);
  const liveUpperShd = (dayHigh > dayLow) ? ((dayHigh - Math.max(openP, price)) / amp) : 0;
  const dropFromHighPct = (dayHigh > 0 && price > 0) ? ((dayHigh - price) / dayHigh * 100.0) : 0;

  const upsidePct = (price > 0 && pRes > 0) ? ((pRes - price) / price * 100.0) : null;
  const downsidePct = (price > 0 && pStop > 0) ? ((price - pStop) / price * 100.0) : null;
  const distBoPct = (price > 0 && pBo > 0) ? ((price - pBo) / pBo * 100.0) : null;
  const distXiPct = (price > 0 && pXi > 0) ? ((price - pXi) / pXi * 100.0) : null;

  let liveRR = null;
  if (upsidePct !== null && downsidePct !== null) {
    if (downsidePct <= 0.1 || upsidePct <= 0) liveRR = 0.0;
    else liveRR = Math.round((upsidePct / Math.max(downsidePct, 1.5)) * 100) / 100;
  } else if (r.rr != null) {
    liveRR = Number(r.rr);
  }

  if (price <= 0) {
    return { state: "NO_DATA", tag: "等待行情", shortDesc: "-", upsidePct: null, downsidePct: null, liveRR: null, distBoPct: null, distXiPct: null, pRes, pStop, pXi, pBo, blockChase: false, liveFuse: false, fuseReason: "" };
  }

  let state = "NORMAL_GOOD";
  let tag = "✅ 空间健康";
  let shortDesc = "上方空间与下方止损配比合理";
  let blockChase = false;
  let liveFuse = false;
  let fuseReason = "";

  // 15秒五重实时风控熔断（最高优先级，不等云端重算）
  if (isQuasi) {
    if (!isZt && (!vwapHold || dropFromHighPct >= 1.8)) {
      state = "QUASI_FAIL";
      tag = "❌ 冲板失败熔断";
      shortDesc = !vwapHold ? "准强板跌破分时均价，冲板失败立刻放弃" : `距最高 ${dayHigh.toFixed(2)} 已回落 ${dropFromHighPct.toFixed(1)}%，上影拉长立刻放弃`;
      blockChase = true;
      liveFuse = true;
      fuseReason = shortDesc;
    } else {
      state = "QUASI_ATTACK";
      tag = "⚡ 准强板冲锋(免乖离)";
      shortDesc = `实盘强势紧逼涨停（上影 ${(liveUpperShd * 100).toFixed(0)}%），破均价或回落超1.8%立即放弃`;
      blockChase = false;
    }
  } else if (pStop > 0 && price < pStop) {
    state = "BELOW_STOP";
    tag = "🚨 实时破止损";
    shortDesc = `现价 ${price.toFixed(2)} 已跌破防守止损位 ${pStop.toFixed(2)}，严禁抄底，持仓立刻止损`;
    blockChase = true;
    liveFuse = true;
    fuseReason = shortDesc;
  } else if (!isZt && todayRes > 0 && dayHigh >= todayRes * 1.005 && price < todayRes && !vwapHold) {
    state = "FAKE_BO";
    tag = "🛑 实时假突破熔断";
    shortDesc = `盘中刺穿压力 ${todayRes.toFixed(2)} 后被砸回且破分时均价，典型诱多严禁接盘`;
    blockChase = true;
    liveFuse = true;
    fuseReason = shortDesc;
  } else if (!isZt && ctx && ctx.isLive && ctx.timePhase !== "CALL_AUCTION" && dropFromHighPct >= 2.5 && liveUpperShd >= 0.40) {
    state = "LONG_SHD_TRAP";
    tag = "⚠️ 实时长上影诱多";
    shortDesc = `较日高 ${dayHigh.toFixed(2)} 回落 ${dropFromHighPct.toFixed(1)}% 且上影占 ${(liveUpperShd * 100).toFixed(0)}%，抛压沉重严禁追买`;
    blockChase = true;
    liveFuse = true;
    fuseReason = shortDesc;
  } else if (isDragon) {
    state = isZt ? "DRAGON_LOCK" : "DRAGON_BOMB";
    tag = isZt ? "🚀 龙头封板(免乖离)" : (vwapHold ? "🟠 炸板回踩均价" : "🚨 炸板破均价");
    shortDesc = isZt ? "封死涨停板，豁免正乖离标橙，次日高开>6%不追" : "涨停已打开，严盯分时均价承接";
    blockChase = !isZt;
    if (!isZt && !vwapHold) { liveFuse = true; fuseReason = "炸板并跌破分时均价，立刻放弃"; }
  } else if (pRes > 0 && price >= pRes * 1.015 && (vwapHold || isZt)) {
    state = "BREAKOUT_VALID";
    tag = "🚀 有效突破(顶底互换)";
    shortDesc = `放量站稳原压力 ${pRes.toFixed(2)} 上方，旧压转新撑，场内格局、空仓等回踩吸`;
    blockChase = !isZt && chg >= 5.8;
  } else if (!isZt && pRes > 0 && (upsidePct < 2.5 || (liveRR !== null && liveRR < 0.85))) {
    state = "NEAR_PRESSURE";
    tag = "🟠 顶压倒挂(勿追高)";
    shortDesc = `距压力 ${pRes.toFixed(2)} 仅剩 ${upsidePct !== null ? Math.max(upsidePct, 0).toFixed(1) : "-"}% 肉，却扛 ${downsidePct !== null ? downsidePct.toFixed(1) : "-"}% 坑（赔率 ${liveRR !== null ? liveRR.toFixed(2) : "-"}）`;
    blockChase = true;
  } else if (!isZt && (chg >= 5.5 || (distBoPct !== null && distBoPct >= 4.8)) && (liveRR === null || liveRR < 1.25)) {
    state = "OVER_EXTENDED";
    tag = "🟠 正乖离偏大(勿追)";
    shortDesc = `已大涨 ${chg >= 0 ? "+" : ""}${chg.toFixed(1)}% 远离起爆位，极易日内回撤，等回踩低吸`;
    blockChase = true;
  } else if (pXi > 0 && distXiPct !== null && distXiPct >= -1.2 && distXiPct <= 2.4 && (liveRR === null || liveRR >= 1.35)) {
    state = "GOLDEN_DIP";
    tag = "🎯 黄金低吸区(赔率优)";
    shortDesc = `紧贴低吸支撑 ${pXi.toFixed(2)}，实时赔率 ${liveRR !== null ? liveRR.toFixed(2) : "-"}，肉多坑小`;
    blockChase = false;
  } else if (upsidePct !== null && upsidePct >= 2.5 && upsidePct <= 6.5 && (r.vcp_coil || (r.vcr != null && Number(r.vcr) <= 0.82)) && chg < 3.5) {
    state = "COIL_READY";
    tag = "👀 压下蓄势(待点火)";
    shortDesc = `在压力 ${pRes.toFixed(2)} 下方缩量压紧筹码，盯紧带量突破瞬间`;
    blockChase = false;
  } else {
    state = "NORMAL_GOOD";
    tag = "✅ 赔率健康(可跟随)";
    shortDesc = `距压力 +${upsidePct !== null ? upsidePct.toFixed(1) : "-"}% / 距止损 -${downsidePct !== null ? downsidePct.toFixed(1) : "-"}%（实时赔率 ${liveRR !== null ? liveRR.toFixed(2) : "-"}）`;
    blockChase = false;
  }

  return { state, tag, shortDesc, upsidePct, downsidePct, liveRR, distBoPct, distXiPct, pRes, pStop, pXi, pBo, blockChase, liveFuse, fuseReason, liveUpperShd, dropFromHighPct };
}

// ==================== 持仓成本 + 高水位移动回撤线 + 压力位状态机 ====================
function getHoldCache() {
  let out = {};
  try {
    const raw2 = JSON.parse(localStorage.getItem(HOLD_CACHE_KEY) || "null");
    if (raw2 && typeof raw2 === "object") out = raw2;
  } catch (_) {}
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

function evaluateHoldingAlert(r, pa) {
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
  const isZt = Boolean(r.is_zt) || Number(r.change_pct || 0) >= 9.75;

  if (r.has_fatal_risk) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: "🚨 持仓风控快走", tip: "触发破/炸/雷/落/阴/撤或核按，优先保命离场" };
  }
  if (pStop > 0 && price < pStop) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: `🚨 破止损位(${pStop.toFixed(2)})`, tip: "现价已破防守底线，按纪律认赔离场，禁止死扛" };
  }
  if (pnl <= -5.0) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: "🛑 触-5%硬止损", tip: `当前浮亏 ${pnl.toFixed(2)}%，严控单笔最大亏损` };
  }
  if (pa && (pa.state === "FAKE_BO" || pa.state === "LONG_SHD_TRAP") && !isZt) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: "🛑 冲高回落·锁利", tip: pa.shortDesc };
  }
  if (peakPnl >= 4.0 && ddFromPeak >= ddLimit && !isZt) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: pnl >= 0 ? "profit" : "danger",
      label: `⚠️ 触回撤线(-${ddFromPeak.toFixed(1)}%)`,
      tip: `较最高 ${peak.toFixed(2)} 回撤破 ${trailPrice.toFixed(2)}，立刻锁住剩余 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}% 利润！`
    };
  }
  if (peakPnl >= 5.0 && pnl <= 0.5 && !isZt) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", label: "🛡️ 触保本底线", tip: `最高曾盈 +${peakPnl.toFixed(1)}% 现回吐至成本附近，严禁盈利变亏损！` };
  }
  if (pa && pa.state === "BREAKOUT_VALID") {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "ok",
      label: `🔥 有效突破·格局(+${pnl.toFixed(1)}%)`,
      tip: `已站稳原压力 ${pSell.toFixed(2)} 上方！顶底互换，新防守位上移至 ${pSell.toFixed(2)}，切勿急着卖飞`
    };
  }
  if (pSell > 0 && price >= pSell * 0.992 && !isZt) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "profit",
      label: `💰 触压滞涨(${pSell.toFixed(2)})`,
      tip: `抵近强压力 ${pSell.toFixed(2)}，未放量站稳前先分批减半锁利，剩仓守回撤线 ${trailPrice.toFixed(2)}`
    };
  }
  if (pnl >= 8.0 && !vwapHold && !isZt) {
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "profit", label: "💰 高盈破均止盈", tip: `浮盈 +${pnl.toFixed(1)}% 且跌破分时均价，防回落先兑现一半` };
  }
  if (pnl >= 5.0) {
    return {
      cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl,
      level: "ok",
      label: `📈 浮盈+${pnl.toFixed(1)}%(保本)`,
      tip: `脱离成本区！底线上移至 ${cost.toFixed(2)} 保本｜回撤线 ${trailPrice.toFixed(2)}(高点-${ddLimit}%)`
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
  const todayStr = getEffectiveTradeDate() || getBjPartsNow().dateStr;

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
    showStatus(`⚠️ ${code} 持仓已保存在本机，但云端同步失败（${esc(res.err || "未绑定遥控器")}），请先绑定遥控器并重存！`, "warn");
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
  const validPools = ["DRAGON_BOARD", "QUASI_BOARD", "BOTTOM_START", "MID_START", "RIGHT"];
  if (!validPools.includes(r.pool_type)) return false;
  if (r.pool_type === "DRAGON_BOARD" && p < tc * 0.992) return true;
  if (r.pool_type === "QUASI_BOARD" && p < tc * 0.982) return true;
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

// ==================== V10.6 前端五级漏斗终审（与 core_v98.py + 15秒熔断 100% 统一） ====================
function combineV98AndLaowang(r, ctx, pa) {
  const isHold = Number(r.hold_cost || 0) > 0;
  const isManual = (r.source === "manual") || isHold;
  const keepPfx = isHold ? "💼 持仓守护" : "📌 自选保留";
  const reject = (tAuto, tManual, reason) => {
    if (isManual) return [`${keepPfx}·${tManual}`, `持仓/自选不自动踢｜${reason}`, true, 0];
    return [`❌ 踢出·${tAuto}`, reason, false, 0];
  };

  // 第 1 级：数据时效锁（四图过期 / 盘中大回撤）
  if (isRowStaleTech(r)) {
    if (isManual) return [`${keepPfx}·昨日图待重算`, "新交易日已开盘，请点「☁️ 云端重算」更新今日四图后再判", true, 0];
    return ["⏳ 昨日图过期·待重算", "新交易日严禁拿昨日形态配今日老王，请点「☁️ 云端重算」", true, 0];
  }
  if (isRowIntradayBroken(r, ctx)) {
    if (isManual) return [`${keepPfx}·盘中大回撤`, "现价较上次重算明显回落，旧买点已失效，请点「☁️ 云端重算」复核", true, 0];
    return ["⚠️ 盘中走坏·待重算", "现价较上午重算大幅回落，禁止沿用旧买点，请点「☁️ 云端重算」", true, 0];
  }

  // 第 2 级：实时五重风控熔断 + 日线硬排雷（保命最高权）
  if (r.has_fatal_risk) {
    if (isManual) return [`${keepPfx}·风控预警`, "持仓/自选不自动踢｜触发破/炸/雷/落/阴/撤或低开核按，立刻看防守位", true, 0];
    return ["❌ 踢出·风控排雷", "触发破/炸/雷/落/阴/撤或低开核按，无条件淘汰", false, 0];
  }
  if (pa && pa.liveFuse) {
    if (r.pool_type === "QUASI_BOARD") return reject("准强板熔断", "冲板失败", pa.fuseReason || "准强板破均价或冲高回落，立刻放弃");
    if (isManual) return [`${keepPfx}·实时熔断`, `15秒实时风控触发｜${pa.fuseReason}`, true, 0];
    return ["🚨 实时熔断·禁买", pa.fuseReason || "15秒实时风控已熔断，严禁开仓", true, 0];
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
  const lwAge = (hasLw && r.lw_ts) ? calcTradingMinsJs(r.lw_ts) : null;
  const lwExpired = Boolean(hasLw && lwAge !== null && (lwAge >= 9999 || (ctx.isLive && lwAge >= LW_EXPIRE_MINS)));
  const lwWarn = Boolean(hasLw && !lwExpired && lwAge !== null && ctx.isLive && lwAge >= LW_WARN_MINS);
  r._lwAge = lwAge;
  r._lwExp = lwExpired;
  r._lwWarn = lwWarn;

  if (lwExpired) {
    const expTxt = lwAge >= 9999 ? "跨日过期" : `超${lwAge}分过期`;
    return [`⏳ 老王${expTxt}·待复验`, `老王暗盘${expTxt}，严禁拿旧资金下单，点去老王复验后再定`, true, 0];
  }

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
  const validPools = ["DRAGON_BOARD", "QUASI_BOARD", "BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED"];
  if (!validPools.includes(pt)) {
    const tip = r.blocked_reason || "今日非新起爆买点(仅观望体检)";
    if (isManual) {
      if (lwRes || lwXi) {
        const lwTxt = lwRes ? "老王真明暗双入" : "老王真明砸暗吸";
        return [`${keepPfx}·暗盘观察`, `持仓/自选不自动踢｜今日非新买点但${lwTxt}，继续盯盘`, true, 0];
      }
      if (lwTrap) return [`${keepPfx}·防诱多`, "持仓/自选不自动踢｜今日非新买点且老王明拉暗砸，防回落", true, 0];
      return [`${keepPfx}·观望体检`, `持仓/自选不自动踢｜${tip}`, true, 0];
    }
    return ["❌ 踢出·未过验证", `${tip}，不进入今日新买池`, false, 0];
  }

  // 第 3 级：全主板真实广度“冰点油门”
  const mb = STATE.market_breadth || {};
  const breadthFreeze = Boolean(mb.is_freeze);
  const breadthNote = breadthFreeze ? `｜🥶主板冰点(涨${mb.up_ratio}%)仓位已减半` : "";
  if (breadthFreeze && (pt === "QUASI_BOARD" || pt === "MID_START")) {
    return reject("冰点禁开", "冰点慎开", `全主板普跌冰点(上涨仅${mb.up_ratio}%)，严禁开准强板/中部再启`);
  }
  if (pt === "QUASI_BOARD" && timePhase === "AFTER_HOURS") {
    return reject("准强板未封失效", "未封板回落", "收盘未能封死涨停，准强板信号已失效，严禁隔夜追高");
  }

  const hitCnt = Number(r.hit_cnt || 0);
  const lights = Number(r.lights || 0);
  const basePos = Number(r.pos_pct || 0);
  const tag = r.hit_word || pt;
  const lwWarnNote = lwWarn ? `｜⚠️老王已过${lwAge}分建议复验` : "";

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
    if (pt === "QUASI_BOARD") return ["⏳ 待老王验资·准强板", `${hitCnt}图[准强板]·仅盘中有效，需老王明暗双入才可轻试`, true, 0];
    if (pt === "BOTTOM_START") return ["⏳ 待老王验资·底启", `${hitCnt}图[底启](0灯豁免)·需暗盘真吸才可买`, true, 0];
    if (pt === "BOTTOM_SEED") return ["⏳ 待老王验资·底", `${hitCnt}图[底](0灯豁免)·需真暗吸防接飞刀`, true, 0];
    if (pt === "MID_START") return ["⏳ 待老王验资·中启", `${hitCnt}图[中启]+4锁全过·需老王验资防派发`, true, 0];
    return [`⏳ 待老王验资·${tag}`, `${hitCnt}图[${tag}](${lights}灯)·点去老王终审`, true, 0];
  }

  // 第 4 级：分池验资后总分闸门（低于及格线自动踢出；持仓与手动自选 0 分豁免）
  const finalScore = calcFinalRankScoreJs(r);
  const minTotReq = Number(r.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 55);
  const scoreTag = `｜总分${finalScore}/门槛${minTotReq}`;
  const lossWarn = r.is_loss ? "｜[亏股禁入精选]" : "";

  const checkScoreGate = () => {
    if (finalScore < minTotReq) {
      return reject("分低淘汰", "综合分偏低", `客观总分${finalScore}低于该池留存门槛(${minTotReq}分)，优选淘汰`);
    }
    return null;
  };

  const capPos = (p) => {
    let pOut = p;
    if (timePhase === "INTRADAY") pOut = Math.max(5, Math.floor((pOut * 0.5) / 5) * 5);
    if (breadthFreeze) pOut = Math.max(5, Math.floor((pOut * 0.5) / 5) * 5);
    return pOut;
  };
  const maxPct = Math.max(totPct, apPct).toFixed(1);
  const fmtPair = () => `明${mp >= 0 ? "+" : ""}${Math.round(mp)}/暗${ap >= 0 ? "+" : ""}${Math.round(ap)}万·占${maxPct}%`;

  if (pt === "QUASI_BOARD") {
    if (!vwapHold) return reject("准强板破均", "冲板破均价", "盘中已跌破分时均价，冲板失败立刻放弃");
    if (lwRes) {
      const g = checkScoreGate();
      if (g) return g;
      const p = Math.min(Math.max(capPos(10), 5), 10);
      return [`⚡ 准强板·轻仓进攻(${p}%)`, `${hitCnt}图低位冲板 + 老王明暗双入(占${totPct.toFixed(1)}%)${scoreTag}｜破均价立刻弃${lossWarn}${lwWarnNote}`, true, p];
    }
    if (lwTrap) return reject("冲板诱多", "冲板防诱多", "拉高近板但老王明拉暗砸，极易炸板大面");
    if (lwXi || lwWeakNoise) return reject("冲板缺明盘", "冲板合资不足", `准强板必须明暗双入，当前${fmtPair()}不够硬`);
    return reject("冲板净出", "冲板背离", "拉高近板但老王双线净出，严禁追高");
  }

  if (pt === "DRAGON_BOARD") {
    if (lwRes || lwXi) {
      const g = checkScoreGate();
      if (g) return g;
      const mode = lwRes ? "明暗共振" : "真暗盘承接";
      const p = Math.min(Math.max(capPos(Math.max(basePos, 10)), 5), 15);
      if (timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") {
        return [`🚀 龙头强板·可排板(${p}%)`, `${hitCnt}图优质板 + 老王${mode}(占${maxPct}%)${scoreTag}｜可排/回封跟，破均撤${lossWarn}${breadthNote}${lwWarnNote}`, true, p];
      }
      return [`🚀 龙头强板·明日接力(${p}%)`, `已封死强板 + 老王${mode}(占${maxPct}%)${scoreTag}｜明平~+3%跟，高开>6%不追${lossWarn}${breadthNote}`, true, p];
    }
    if (lwTrap) return reject("诱多烂板", "强板防炸", "涨停但老王明拉暗砸，空仓慎排防次日低开");
    if (lwWeakNoise) return reject("板资偏弱", "强板量弱", `资金未过双卡(${fmtPair()})`);
    return reject("板资净出", "强板分歧", "涨停但老王双线净出，不建议排板");
  }

  if (pt === "BOTTOM_SEED") {
    if (lwXi || lwRes) {
      const g = checkScoreGate();
      if (g) return g;
      const mode = lwRes ? "明暗双入" : "真明砸暗吸";
      const p = capPos(10);
      const pfx = timePhase === "INTRADAY" ? "🟡 盘中潜伏" : "🟡 潜伏埋伏";
      return [`${pfx}·底+暗吸(${p}%)`, `${hitCnt}图[底] + 老王${mode}(暗占${apPct.toFixed(1)}%)${scoreTag}，轻仓潜伏等底启${lossWarn}${breadthNote}${lwWarnNote}`, true, p];
    }
    if (lwTrap) return reject("假底诱多", "底防诱多", "老王明拉暗砸，防二次探底");
    if (lwWeakNoise) return reject("假暗吸/量小", "底资不足", `未过双卡门槛(明${mp >= 0 ? "+" : ""}${Math.round(mp)}/暗${ap >= 0 ? "+" : ""}${Math.round(ap)}万·暗占${apPct.toFixed(1)}%)`);
    return reject("底无真资", "底待资金", "老王双线净出无吸筹，严防接飞刀");
  }

  if ((timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") && !vwapHold) {
    return reject("实时破均价", "实时跌破均价", "15秒实时已跌破分时均价，严禁买进防回落");
  }

  // 稳健池 15 秒实时价位闸门（顶压/正乖离自动标橙防追高）
  const gateBuyable = (rawSig, rawTip, rawPos) => {
    if (!pa) return [rawSig, rawTip, true, rawPos];
    if (pa.blockChase) {
      const waitXi = pa.pXi > 0 ? `等${pa.pXi.toFixed(2)}吸` : "等回踩吸";
      return [`🟠 偏高勿追·${tag}(${waitXi})`, `质地+老王+分数达标，但${pa.shortDesc}`, true, 0];
    }
    return [rawSig, rawTip, true, rawPos];
  };

  if (pt === "BOTTOM_START") {
    if (lwRes || lwXi) {
      const g = checkScoreGate();
      if (g) return g;
      const mode = lwRes ? "明暗共振" : "真明砸暗吸";
      const p = capPos(hitCnt >= 3 ? 15 : 10);
      if (timePhase === "INTRADAY") return gateBuyable(`⚡ 盘中试错·底启(${p}%)`, `${hitCnt}图[底启] + 老王${mode}(占${maxPct}%)${scoreTag}｜限半仓防回落，破今低撤${lossWarn}${breadthNote}${lwWarnNote}`, p);
      return gateBuyable(`✅ 实操可买·底启(${p}%)`, `${hitCnt}图[底启](免六灯) + 老王${mode}(占${maxPct}%)${scoreTag}，破今低必撤${lossWarn}${breadthNote}`, p);
    }
    if (lwTrap) return reject("底部诱多", "底启诱多", "底部拉阳但老王明拉暗砸，防一日游假启");
    if (lwWeakNoise) return reject("假暗吸/量弱", "底启资弱", `未过双卡门槛(${fmtPair()})`);
    return reject("假启无资", "底启无资", "老王双线净出无真金点火，淘汰");
  }

  if (pt === "MID_START") {
    if (lwRes) {
      const g = checkScoreGate();
      if (g) return g;
      const p = capPos(Math.min(Math.max(basePos, 15), 20));
      if (timePhase === "INTRADAY") return gateBuyable(`⚡ 盘中试错·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王明暗双入(占${totPct.toFixed(1)}%)${scoreTag}｜限半仓防回落${lossWarn}${lwWarnNote}`, p);
      return gateBuyable(`🔥 实操优选·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王明暗双入(占${totPct.toFixed(1)}%)${scoreTag}${lossWarn}`, p);
    }
    if (lwXi) {
      const g = checkScoreGate();
      if (g) return g;
      const p = capPos(15);
      if (timePhase === "INTRADAY") return gateBuyable(`⚡ 盘中试错·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王真暗吸(占${apPct.toFixed(1)}%)${scoreTag}｜限半仓防回落${lossWarn}${lwWarnNote}`, p);
      return gateBuyable(`✅ 实操可买·中启(${p}%)`, `${hitCnt}图[中启]+4锁 + 老王真暗吸承接(占${apPct.toFixed(1)}%)${scoreTag}${lossWarn}`, p);
    }
    if (lwTrap) return reject("中部派发", "中部诱多", "中部再启遇老王明拉暗砸，坚决不接盘");
    if (lwWeakNoise) return reject("中部资弱", "中部量不足", `未过双卡门槛(${fmtPair()})`);
    return reject("中部无资", "中部背离", "老王双线净出，中部无承接淘汰");
  }

  if (lwRes) {
    const g = checkScoreGate();
    if (g) return g;
    const p = capPos(Math.min(Math.max(basePos, 15), 25));
    if (timePhase === "INTRADAY") return gateBuyable(`⚡ 盘中试错·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王明暗双入(占${totPct.toFixed(1)}%)${scoreTag}｜限半仓防回落${lossWarn}${breadthNote}${lwWarnNote}`, p);
    return gateBuyable(`🔥 满血共振·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王明暗双入(占${totPct.toFixed(1)}%)${scoreTag}${lossWarn}${breadthNote}`, p);
  }
  if (lwXi) {
    const g = checkScoreGate();
    if (g) return g;
    const p = capPos(Math.min(Math.max(basePos, 10), 20));
    if (timePhase === "INTRADAY") return gateBuyable(`⚡ 盘中试错·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王真暗吸(占${apPct.toFixed(1)}%)${scoreTag}｜限半仓防回落${lossWarn}${breadthNote}${lwWarnNote}`, p);
    return gateBuyable(`✅ 暗吸共振·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王真明砸暗吸(占${apPct.toFixed(1)}%)${scoreTag}${lossWarn}${breadthNote}`, p);
  }
  if (lwTrap) return reject("高位诱多", "防诱多", "形态好看但老王明拉暗砸，严防追高被套");
  if (lwWeakNoise) return reject("假暗吸/量弱", "资金偏弱", `未过双卡门槛(${fmtPair()})`);
  return reject("资金背离", "资金背离", "技术达标但老王双线净出，淘汰");
}

function isQuasiAction(r) { return r.pool_type === "QUASI_BOARD" || (r.signal || "").includes("准强板"); }
function isDragonAction(r) { return (r.signal || "").includes("🚀"); }
function isBuyableAction(r) {
  const s = r.signal || "";
  if (isDragonAction(r) || isQuasiAction(r)) return false;
  if (s.includes("🟡") || s.includes("🟠") || s.includes("⏳") || s.includes("❌") || s.includes("⚠️") || s.includes("🚨") || s.includes("🛑") || s.includes("📌") || s.includes("💼")) return false;
  return s.includes("🔥") || s.includes("✅") || s.includes("⚡");
}
function isSeedAction(r) { return (r.signal || "").includes("🟡"); }
function isRowBuy(r) { return isBuyableAction(r) || isDragonAction(r); }
function isRowWait(r) { const s = r.signal || ""; return s.includes("⏳") || s.includes("🔍") || s.includes("⚠️") || s.includes("🔔") || s.includes("🟠") || s.includes("🚨"); }
function isRowKick(r) { return (r.signal || "").includes("❌"); }
function isRowFocus(r) { return (r.buy_rank >= 1 && r.buy_rank <= 3) || (r.dragon_rank >= 1 && r.dragon_rank <= 2); }
function isRowHold(r) { return Number(r.hold_cost || 0) > 0; }

function tierGroupJs(r) {
  if (isRowBuy(r)) return 7;
  if (isQuasiAction(r) && !isRowKick(r) && !isRowWait(r)) return 6;
  if ((r.signal || "").includes("🟠")) return 5;
  if (isSeedAction(r)) return 4;
  if (isRowWait(r)) return 3;
  if ((r.signal || "").includes("📌") || (r.signal || "").includes("💼")) return 2;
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
    const pa = evaluatePriceAction(r, ctx);
    r._pa = pa;
    const [sig, tip, keep, finalPos] = combineV98AndLaowang(r, ctx, pa);
    r.signal = sig;
    r.signal_tip = tip;
    r.lw_keep = keep;
    r.final_pos = finalPos;
    r.rank_score = calcFinalRankScoreJs(r);
    r.buy_rank = 0;
    r.dragon_rank = 0;
    r._hold = evaluateHoldingAlert(r, pa);
  });

  rows.sort((a, b) => {
    const ta = tierGroupJs(a), tb = tierGroupJs(b);
    if (tb !== ta) return tb - ta;
    if ((b.rank_score || 0) !== (a.rank_score || 0)) return (b.rank_score || 0) - (a.rank_score || 0);
    if (Number(b.hit_cnt || 0) !== Number(a.hit_cnt || 0)) return Number(b.hit_cnt || 0) - Number(a.hit_cnt || 0);
    const rrA = (a._pa && a._pa.liveRR != null) ? a._pa.liveRR : Number(a.rr || 0);
    const rrB = (b._pa && b._pa.liveRR != null) ? b._pa.liveRR : Number(b.rr || 0);
    if (rrB !== rrA) return rrB - rrA;
    return Number(a.gain60 || 99) - Number(b.gain60 || 99);
  });

  // V10.6 今日精选硬门槛：总分 >= 65 + 非亏损 + 老王未过期 + 四图新鲜（准强板物理隔离不入精选）
  let bRank = 1, dRank = 1;
  rows.forEach(r => {
    const featOk = (Number(r.rank_score || 0) >= FEATURED_MIN_SCORE) && (!r.is_loss) && (!r._lwExp) && (!isRowStaleTech(r)) && (!isRowIntradayBroken(r, ctx));
    if (!featOk) return;
    if (isBuyableAction(r) && bRank <= 3) r.buy_rank = bRank++;
    else if (isDragonAction(r) && dRank <= 2) r.dragon_rank = dRank++;
  });

  if (anyStale && !STALE_WARNED) {
    STALE_WARNED = true;
    showStatus(`⚠️ 检测到已跨入新交易日（${LIVE_QUOTE_DATE}），当前四图仍为 ${STATE.tech_date || "昨日"} 数据，已自动隔离防误买。请点顶部「☁️ 四图 · 点我重算」或「🎯 全天候选股」！`, "warn");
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
    const cObj = cache[code];
    if (hasRowLw) {
      const rowTs = r.lw_ts || (cObj && cObj.ts) || "";
      if (cObj && cObj.ts && (!rowTs || cObj.ts > rowTs)) {
        r.lw_mingpan = cObj.mp;
        r.lw_anpan = cObj.ap;
        r.lw_ts = cObj.ts;
      } else {
        r.lw_ts = rowTs;
        cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: rowTs };
        cacheChanged = true;
      }
      hasLwCnt++;
    } else if (cObj) {
      r.lw_mingpan = cObj.mp;
      r.lw_anpan = cObj.ap;
      r.lw_ts = cObj.ts || "";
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
  const tabMap = { focus: "tabFocus", hold: "tabHold", strict: "tabStrict", quasi: "tabQuasi", dragon: "tabDragon", seed: "tabSeed", manual: "tabManual", all: "tabAll" };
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
  if (VIEW_TAB === "quasi") return rows.filter(r => r.pool_type === "QUASI_BOARD");
  if (VIEW_TAB === "dragon") return rows.filter(r => r.pool_type === "DRAGON_BOARD" || isDragonAction(r));
  if (VIEW_TAB === "seed") return rows.filter(r => r.pool_type === "BOTTOM_SEED" || isSeedAction(r));
  if (VIEW_TAB === "manual") return rows.filter(r => r.source === "manual");
  if (VIEW_TAB === "strict") return rows.filter(r => r.lw_keep === true && (r.pool_type !== "QUASI_BOARD" || r.source === "manual" || isRowHold(r)));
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

function goFetchPendingLaowang() {
  const rows = STATE.rows || [];
  if (!rows.length) return alert("当前股票池为空，请先选股或加股");
  const needCodes = rows.filter(r => {
    const hasLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
    if (!hasLw && !isRowKick(r)) return true;
    return Boolean(r._lwExp || r._lwWarn);
  }).map(r => String(r.code).trim());
  if (needCodes.length > 0) {
    goFetchLaowang(needCodes);
  } else {
    goFetchLaowang(rows.map(r => String(r.code).trim()));
  }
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
      delete copy._pa;
      delete copy._lwAge;
      delete copy._lwExp;
      delete copy._lwWarn;
      return copy;
    });
    const cleanState = Object.assign({}, STATE, { rows: cleanRows });
    await ghUpdateJsonWithRetry("docs/data.json", () => cleanState, "同步V10.6看板最新状态与时间戳", {});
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
  const nowFull = getBjPartsNow().fullStr;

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
    r.lw_ts = nowFull;
    cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: nowFull };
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
    STATE.update_time = getBjPartsNow().hmStr;
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const tip = cloudSaved ? "并已同步云端与本机" : "并已保存在本机";
    if (anyStale) {
      showStatus(`⚠️ 已保存 ${matched} 只老王数据（${nowFull.slice(11, 16)}）${tip}，但四图仍为 ${STATE.tech_date} 旧数据，请点顶部「☁️ 四图 · 点我重算」！`, "warn");
    } else {
      const kickHint = kickCnt > 0 ? ` 筛出 ${kickCnt} 只待踢/低分票（点「🧹 勾选待踢票」清理）。` : "";
      showStatus(`✅ ${isAuto ? "老王终筛完成！" : "导入并终筛完成！"}更新 ${matched} 只（时间戳 ${nowFull.slice(11, 16)}）→ 现价可买 ${buyCnt} 只${tip}。${kickHint}`, false);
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
    if (r.source === "manual" || isRowHold(r)) return;
    if (isRowKick(r) || r.pool_type === "DIAG") {
      SELECTED_CODES.add(String(r.code).trim());
    }
  });
  if (SELECTED_CODES.size > 0) {
    USER_CHOSE_TAB = true;
    VIEW_TAB = "kick";
    updateFilterHighlights();
    renderTable();
    showStatus(`🧹 已自动勾选 ${SELECTED_CODES.size} 只待踢票（含分低淘汰、风控排雷、盘后失效准强板及过期降级票；手动自选与持仓全程保护），核对后点「🗑️ 批量删除」清理。`, false);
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

// ==================== V10.6 美工级 3 秒交易驾驶舱（三段式透明大白话 + 快捷复验） ====================
function buildPriceRulerHtml(s, pa) {
  const price = Number(s.price || 0);
  const pStop = pa.pStop || 0;
  const pXi = pa.pXi || 0;
  const pBo = pa.pBo || 0;
  const pRes = pa.pRes || 0;
  if (!(price > 0) || !(pStop > 0) || !(pRes > 0)) return "";

  const vals = [price, pStop, pRes];
  if (pXi > 0) vals.push(pXi);
  if (pBo > 0) vals.push(pBo);
  const rawMin = Math.min(...vals);
  const rawMax = Math.max(...vals);
  const span = Math.max(rawMax - rawMin, price * 0.04);
  const minP = rawMin - span * 0.12;
  const maxP = rawMax + span * 0.12;
  const toPct = (v) => Math.max(3, Math.min(97, ((v - minP) / (maxP - minP)) * 100));

  const xStop = toPct(pStop);
  const xXi = pXi > 0 ? toPct(pXi) : xStop;
  const xBo = pBo > 0 ? toPct(pBo) : toPct((pStop + pRes) / 2);
  const xRes = toPct(pRes);
  const xCur = toPct(price);

  const fmtDist = (target) => {
    if (!(target > 0) || !(price > 0)) return "-";
    const d = (target - price) / price * 100.0;
    return `${d >= 0 ? "+" : ""}${d.toFixed(1)}%`;
  };
  const rrVal = pa.liveRR;
  const rrCls = rrVal == null ? "b-hi" : (rrVal >= 1.5 ? "b-good" : (rrVal >= 0.95 ? "b-warn" : "b-bad"));
  const rrTxt = rrVal == null ? "-" : (rrVal >= 1.5 ? `${rrVal.toFixed(2)} (划算)` : (rrVal >= 0.95 ? `${rrVal.toFixed(2)} (一般)` : `${rrVal.toFixed(2)} (倒挂)`));
  const upTxt = pa.upsidePct !== null ? `${pa.upsidePct >= 0 ? "+" : ""}${pa.upsidePct.toFixed(1)}%` : "-";
  const dnTxt = pa.downsidePct !== null ? `-${Math.max(pa.downsidePct, 0).toFixed(1)}%` : "-";
  const resSrc = s.tom_res_name ? `(${esc(s.tom_res_name)})` : "";

  return `
    <div class="ruler-card">
      <div class="ruler-hd">
        <span>📏 实时价位空间标尺（可直抄进通达信分时主图）</span>
        <span class="ruler-stage">${esc(pa.tag)}</span>
      </div>
      <div class="ruler-wrap">
        <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
        <div class="ruler-track">
          <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.45);"></div>
          <div class="ruler-seg" style="left:${xStop}%;width:${Math.max(0, Math.min(xRes, Math.max(xXi, xStop + 8)) - xStop)}%;background:rgba(34,197,94,0.55);"></div>
          <div class="ruler-seg" style="left:${Math.min(xRes, Math.max(xXi, xStop + 8))}%;width:${Math.max(0, xRes - Math.min(xRes, Math.max(xXi, xStop + 8)))}%;background:rgba(245,158,11,0.48);"></div>
          <div class="ruler-seg" style="left:${xRes}%;width:${Math.max(0, 100 - xRes)}%;background:rgba(56,189,248,0.50);"></div>
          <div class="ruler-tick" style="left:${xStop}%;background:#f87171;"></div>
          ${pXi > 0 ? `<div class="ruler-tick" style="left:${xXi}%;background:#4ade80;"></div>` : ""}
          ${pBo > 0 ? `<div class="ruler-tick" style="left:${xBo}%;background:#38bdf8;"></div>` : ""}
          <div class="ruler-tick" style="left:${xRes}%;background:#fb923c;"></div>
          <div class="ruler-dot" style="left:${xCur}%;"></div>
        </div>
      </div>
      <div class="ruler-labels">
        <div class="rl-item"><div class="k">防守止损</div><div class="v b-bad">${pStop.toFixed(2)}</div><div class="d b-bad">${fmtDist(pStop)}</div></div>
        <div class="rl-item"><div class="k">黄金低吸</div><div class="v b-good">${pXi > 0 ? pXi.toFixed(2) : "-"}</div><div class="d b-good">${fmtDist(pXi)}</div></div>
        <div class="rl-item"><div class="k">启动突破</div><div class="v b-hi">${pBo > 0 ? pBo.toFixed(2) : "-"}</div><div class="d b-hi">${fmtDist(pBo)}</div></div>
        <div class="rl-item"><div class="k">压力${resSrc}</div><div class="v b-warn">${pRes.toFixed(2)}</div><div class="d b-warn">${fmtDist(pRes)}</div></div>
      </div>
      <div class="ruler-kpi">
        <div class="rk-pill"><div class="k">上方空间(肉)</div><div class="v ${pa.upsidePct !== null && pa.upsidePct >= 4 ? 'b-good' : 'b-warn'}">${upTxt}</div></div>
        <div class="rk-pill"><div class="k">下方止损(坑)</div><div class="v ${pa.downsidePct !== null && pa.downsidePct <= 4.5 ? 'b-good' : 'b-bad'}">${dnTxt}</div></div>
        <div class="rk-pill"><div class="k">实时动态赔率</div><div class="v ${rrCls}">${rrTxt}</div></div>
      </div>
    </div>
  `;
}

function buildCockpitHtml(s, foldWasOpen=false) {
  const ctx = getLiveTimeContext();
  const pa = s._pa || evaluatePriceAction(s, ctx);
  const h = s._hold || evaluateHoldingAlert(s, pa);
  const stale = isRowStaleTech(s);
  const broken = isRowIntradayBroken(s, ctx);
  const code = String(s.code).trim();
  const pt = s.pool_type || "DIAG";
  const price = Number(s.price || 0);
  const chg = Number(s.change_pct || 0);
  const isLoss = Boolean(s.is_loss) || String(s.c4_top || "").includes("亏");
  const vwapHold = (s.vwap_hold !== false);
  const isBottomStyle = (pt === "BOTTOM_START" || pt === "BOTTOM_SEED");
  const minTot = Number(s.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 0);
  const rankSc = Number(s.rank_score ?? s.focus_score ?? 0);
  const lwPart = parseTsParts(s.lw_ts);
  const techPart = parseTsParts(s.tech_ts || STATE.tech_ts);

  // 顶部快捷时效复验按钮条
  const lwBtnCls = s._lwExp ? "danger" : (s._lwWarn ? "warn" : "");
  const lwBtnTxt = s._lwExp
    ? `🔴 老王已过期 · 点我单票复验`
    : (lwPart ? `⚡ 老王 ${lwPart.hmStr}(${s._lwAge != null ? s._lwAge + "分前" : "已录"}) · 点我复验` : `⚡ 尚未验老王 · 点我立刻验资`);
  const techBtnCls = stale ? "danger" : "";
  const techBtnTxt = stale ? `🔴 四图(${s.tech_date})已过期 · 点我重算` : `☁️ 四图 ${techPart ? techPart.hmStr : (STATE.update_time || "--")} · 点我重算`;

  // 1. 三段式透明大白话头灯（结论 / 依据 / 动作）
  let heroCls = "hero-wait";
  let heroTitle = "";
  let heroBasis = "";
  let heroAction = "";

  const pStop = pa.pStop || 0;
  const pXi = pa.pXi || 0;
  const pRes = pa.pRes || 0;
  const liveVwap = Number(s.live_vwap || s.vwap || 0);

  if (h && h.level === "danger") {
    heroCls = "hero-danger";
    heroTitle = `🚨 持仓高危警报 · ${h.label}`;
    heroBasis = h.tip;
    heroAction = `持仓反抽不过均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 或破 ${pStop > 0 ? pStop.toFixed(2) : "-"} 立刻离场；空仓严禁接刀。`;
  } else if (h && h.level === "profit") {
    heroCls = "hero-warn";
    heroTitle = `💰 持仓兑现窗口 · ${h.label}`;
    heroBasis = h.tip;
    heroAction = `逢冲高先锁利一半，剩余仓位死守回撤线 ${h.trailPrice.toFixed(2)} 或分时均价。`;
  } else if (stale || s._lwExp) {
    heroCls = "hero-warn";
    heroTitle = stale ? "⏳ 昨日四图已过期 · 禁止按旧图下单" : "⏳ 老王暗盘已过期 · 禁止按旧资金下单";
    heroBasis = stale ? `今日行情日期 ${LIVE_QUOTE_DATE}，当前四图仍为 ${s.tech_date || STATE.tech_date}` : `老王上次刷新距今已超 ${s._lwAge} 交易分钟，盘口资金可能早已反手`;
    heroAction = `先点击下方「${stale ? "☁️ 四图重算" : "⚡ 单票复验"}」更新至最新数据后再决策。`;
  } else if (pa.liveFuse || broken || s.has_fatal_risk) {
    heroCls = "hero-danger";
    heroTitle = pa.liveFuse ? `🚨 15秒实时熔断 · ${pa.tag}` : (broken ? "⚠️ 盘中大回撤 · 旧买点失效" : "🛑 触发风控排雷 · 严禁买入");
    heroBasis = pa.liveFuse ? pa.fuseReason : (broken ? `现价 ${price.toFixed(2)} 较重算价 ${s.tech_close} 明显回落` : (s.signal_tip || "触发日线硬排雷防线"));
    heroAction = `空仓坚决不买；持仓反抽不过均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 或破止损 ${pStop > 0 ? pStop.toFixed(2) : "-"} 立刻止损。`;
  } else if (pt === "QUASI_BOARD" && !isRowKick(s) && !isRowWait(s)) {
    heroCls = "hero-breakout";
    heroTitle = `⚡ 准强板进攻前哨 · 仅限轻仓 (${s.final_pos}%)`;
    heroBasis = `${s.signal_tip}｜低位冲板(60日涨${s.gain60 ?? "-"}%) + 实盘上影${(pa.liveUpperShd * 100).toFixed(0)}%`;
    heroAction = `空仓仅限 5~10% 轻仓试错，封不住或破均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 立刻弃；收盘未封自动作废。`;
  } else if ((s.signal || "").includes("🟠")) {
    heroCls = "hero-warn";
    heroTitle = `🟠 好票别追高 · 等回踩 ${pXi > 0 ? pXi.toFixed(2) : "低吸位"} 再吸`;
    heroBasis = `质地与老王合格(总分${rankSc}/${minTot})，但${pa.shortDesc}`;
    heroAction = `空仓挂低吸区 ${pXi > 0 ? pXi.toFixed(2) : "-"} 耐心等，不接解套盘；持仓到 ${pRes > 0 ? pRes.toFixed(2) : "-"} 滞涨先抛半。`;
  } else if (isDragonAction(s)) {
    heroCls = "hero-breakout";
    heroTitle = ctx.isLive ? `🚀 龙头强板 · 可轻仓排板 (${s.final_pos}%)` : `🚀 低位优质龙头板 · 盯明日接力 (${s.final_pos}%)`;
    heroBasis = `${s.signal_tip}｜60日涨 ${s.gain60 ?? "-"}% · 筹峰 ${s.scr ?? "-"}`;
    heroAction = ctx.isLive ? `守均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 可排/回封跟，炸板破均立刻撤。` : `明平~+3%承接强可跟，高开>6%坚决不追。`;
  } else if (isBuyableAction(s)) {
    heroCls = "hero-buy";
    heroTitle = `✅ 现价可买 · ${s.hit_word || "共振"} (建议 ${s.final_pos}%)`;
    heroBasis = `${s.signal_tip}｜底峰托底 ${s.bot_support ?? "-"}% · 实时赔率 ${pa.liveRR ?? "-"}`;
    heroAction = `空仓：${pXi > 0 ? pXi.toFixed(2) : price.toFixed(2)} 附近分批跟，破 ${pStop > 0 ? pStop.toFixed(2) : "-"} 认错｜上看压力 ${pRes > 0 ? pRes.toFixed(2) : "-"}。`;
  } else if (isSeedAction(s)) {
    heroCls = "hero-warn";
    heroTitle = `🟡 抗跌大底潜伏 · 极轻仓埋伏 (${s.final_pos}%)`;
    heroBasis = `${s.signal_tip}｜15日跌抗 ${fmtSigned(s.down_res, "%")}`;
    heroAction = `只宜轻仓潜伏等出【底启】加仓，有效跌破今低 ${pStop > 0 ? pStop.toFixed(2) : "-"} 立刻认错离场。`;
  } else if ((s.signal || "").includes("⏳")) {
    heroCls = "hero-wait";
    heroTitle = "⏳ 形态已达标 · 差最后一步「老王验资」";
    heroBasis = `技术分 ${s.focus_score ?? 0} 已过入池门槛，但未确认真实明暗盘资金流向`;
    heroAction = `点击下方「⚡ 立刻验资」核实老王暗盘，未验资前严禁盲目下单。`;
  } else {
    heroCls = isRowKick(s) ? "hero-danger" : "hero-wait";
    heroTitle = isRowKick(s) ? `${s.signal}` : (h ? `🛡️ 持仓平稳运行 · 浮盈 ${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%` : "👀 今日非新起爆买点 · 观望体检");
    heroBasis = s.signal_tip || s.blocked_reason || "未满足当前池子共振或总分门槛";
    heroAction = h ? `继续守住止损位 ${pStop > 0 ? pStop.toFixed(2) : "-"} 与移动回撤线安心持有。` : `空仓管住手不硬上，自动选股淘汰票可一键勾选清理。`;
  }

  // 2. 空仓 vs 持仓智能切屏作战卡
  let actionCardHtml = "";
  const pBo = pa.pBo || 0;
  if (h) {
    const actCls = h.level === "danger" ? "hold-danger" : (h.level === "profit" ? "hold-profit" : "");
    const beTrigger = h.cost * 1.05;
    const isBeActive = h.peakPnl >= 5.0;
    const isTrailActive = h.peakPnl >= 4.0;
    const effFloor = pa.state === "BREAKOUT_VALID" ? Math.max(pRes, isBeActive ? h.cost : pStop) : (isBeActive ? h.cost : (pStop > 0 ? pStop : h.cost * 0.95));
    const beNote = (pRes > h.cost && beTrigger > pRes)
      ? `保本触发价(${beTrigger.toFixed(2)})高于压力位(${pRes.toFixed(2)})，建议到压力位先减半锁利，放量站稳再格局。`
      : (isBeActive ? `<span class="b-good">已激活！</span>底线强制上移至成本 <b>${h.cost.toFixed(2)}</b>，严禁盈利变亏损。` : `涨破 <b>${beTrigger.toFixed(2)}</b> (+5%) 立刻将止损上移至成本保本。`);

    actionCardHtml = `
      <div class="act-card ${actCls}">
        <div class="act-hd">
          <span>💼 持仓作战卡 ｜ 成本 ${h.cost.toFixed(2)} ｜ 浮盈 <b class="${h.pnl >= 0 ? 'b-bad' : 'b-good'}">${h.pnl >= 0 ? '+' : ''}${h.pnl.toFixed(2)}%</b></span>
          <button class="btn-mini btn-hold has-pos" onclick="openHoldModal('${esc(code)}')">改成本/清仓</button>
        </div>
        <ul class="act-steps">
          <li><b>当下防守底线：</b><b class="b-bad">${effFloor.toFixed(2)}</b>${pa.state === "BREAKOUT_VALID" ? "（原压力转新支撑·顶底互换）" : (isBeActive ? "（已上移至成本保本）" : "（结构止损位）")}；跌破无条件离场。</li>
          <li><b>高点移动回撤（-${h.ddLimit}%）：</b>记录最高 <b>${h.peak.toFixed(2)}</b>，${isTrailActive ? `已激活回撤线 <b class="b-warn">${h.trailPrice.toFixed(2)}</b>（已回撤 ${h.ddFromPeak.toFixed(1)}%），破线立刻锁利！` : `浮盈过 +4%（<b>${(h.cost * 1.04).toFixed(2)}</b>）自动激活。`}</li>
          <li><b>保本与压力处置：</b>${beNote}</li>
        </ul>
        <div class="cond-box">
          <b>📲 券商 APP 免费条件单直抄（配合 hold_monitor.py 钉钉双保险）：</b><br>
          ① <b>止损单</b>：跌破 <b class="b-bad">${effFloor.toFixed(2)}</b> 自动提醒/卖出<br>
          ② <b>回落卖出单</b>：${isTrailActive ? `从最高 <b>${h.peak.toFixed(2)}</b> 回落 <b>${h.ddLimit}%</b>（破 <b>${h.trailPrice.toFixed(2)}</b>）卖出` : `涨超 <b>${Math.min(beTrigger, pRes > h.cost ? pRes : beTrigger).toFixed(2)}</b> 后拐头回落 <b>${h.ddLimit}%</b> 卖出`}
        </div>
      </div>
    `;
  } else {
    actionCardHtml = `
      <div class="act-card">
        <div class="act-hd">
          <span>🎯 通达信分时主图直抄参数（压 / 吸 / 止）</span>
          <button class="btn-mini btn-hold" onclick="openHoldModal('${esc(code)}')">已买入？记入持仓</button>
        </div>
        <ul class="act-steps">
          <li><b>手机通达信分时填参：</b>压力=<b class="b-warn">${pRes > 0 ? pRes.toFixed(2) : "0"}</b> ｜ 低吸=<b class="b-good">${pXi > 0 ? pXi.toFixed(2) : "0"}</b> ｜ 止损=<b class="b-bad">${pStop > 0 ? pStop.toFixed(2) : "0"}</b></li>
          <li><b>进场纪律：</b>${pt === "QUASI_BOARD" ? "仅限轻仓 5~10% 博弈封板，破分时均价或上影拉长立即放弃。" : `低吸优先 <b>${pXi > 0 ? pXi.toFixed(2) : "-"}</b> 附近，突破看 <b>${pBo > 0 ? pBo.toFixed(2) : "-"}</b>，9:45 前不追高，破 <b>${pStop > 0 ? pStop.toFixed(2) : "-"}</b> 认错。`}</li>
        </ul>
      </div>
    `;
  }

  // 3. 零重复 2x2 极简底牌网格
  const rawAmt = Number(s.raw_amt_wan || s.amt_wan || 0);
  const mpW = parseToWan(s.lw_mingpan), apW = parseToWan(s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0;
  const ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0;
  const tot = mp + ap;
  const apPct = rawAmt > 0 ? (ap / rawAmt * 100) : 0;
  const totPct = rawAmt > 0 ? (tot / rawAmt * 100) : 0;

  let lwBadge = "待抓取", lwShort = "点上方「⚡ 立刻验资」核实真金白银";
  if (hasLw) {
    if (mp > 0 && ap > 0) {
      lwBadge = totPct >= 1.2 ? `<span class="b-good">明暗双入(占${totPct.toFixed(1)}%)</span>` : `<span class="b-warn">双红量碎(${totPct.toFixed(1)}%)</span>`;
      lwShort = totPct >= 1.2 ? "主力摆明车马在做多，资金质量过关。" : "净流入占比不足1.2%，属于微弱噪音。";
    } else if (ap > 0 && mp <= 0) {
      if (tot >= 0 && apPct >= 1.2) { lwBadge = `<span class="b-good">真明砸暗吸(${apPct.toFixed(1)}%)</span>`; lwShort = "明盘故意吓散户，暗盘反手大举吃货，全天净流入。"; }
      else if (ap >= Math.abs(mp) * 0.65 && apPct >= 1.2) { lwBadge = `<span class="b-hi">暗盘强承接(${apPct.toFixed(1)}%)</span>`; lwShort = "暗盘托底护盘，但全天仍有小幅净流出，别重仓。"; }
      else { lwBadge = `<span class="b-bad">假暗吸/盖不住砸盘</span>`; lwShort = "暗盘买盘远小于明盘抛压，警惕忽悠接盘。"; }
    } else if (mp > 0 && ap < 0) {
      lwBadge = `<span class="b-bad">明拉暗砸陷阱！</span>`; lwShort = "明盘拉K线诱多、暗盘偷偷出货，谁追谁站岗！";
    } else {
      lwBadge = `<span class="b-bad">双线净流出</span>`; lwShort = "没有大资金愿意真金白银买单，坚决不碰。";
    }
  }

  const vcr = s.vcr != null ? Number(s.vcr) : null;
  const er10 = s.er10 != null ? Number(s.er10) : null;
  let vcpStateTxt = "-";
  if (vcr !== null) {
    if (chg >= 3.8 || vcr >= 1.0) vcpStateTxt = `<span class="b-hi">已放量展开</span>（VCR ${vcr}）`;
    else if (s.vcp_coil || vcr <= 0.78) vcpStateTxt = `<span class="b-good">VCP弹簧压紧</span>（VCR ${vcr}${s.vol_dry ? " + 地量" : ""}）`;
    else vcpStateTxt = `波动正常（VCR ${vcr}）`;
  }
  let erStateTxt = "-";
  if (er10 !== null) {
    if (isBottomStyle) erStateTxt = `ER ${fmtSigned(er10)}（底部拐头已豁免）`;
    else if (er10 >= 0.45) erStateTxt = `<span class="b-good">机构流畅推升</span>（ER ${fmtSigned(er10)}）`;
    else if (er10 >= 0.25) erStateTxt = `方向清晰（ER ${fmtSigned(er10)}）`;
    else if (er10 <= -0.25) erStateTxt = `<span class="b-bad">流畅阴跌</span>（ER ${fmtSigned(er10)}）`;
    else erStateTxt = `<span class="b-warn">毛刺拉锯偏重</span>（ER ${fmtSigned(er10)}）`;
  }

  const alphaId = s.alpha_id != null ? Number(s.alpha_id) : null;
  const downRes = s.down_res != null ? Number(s.down_res) : null;
  const peerShort = (s.peer_name || s.hy_name || "精准宽基").replace("(精准)", "");
  const scr = s.scr != null ? Number(s.scr) : null;
  const botSup = s.bot_support != null ? Number(s.bot_support) : null;
  const scrTxt = scr == null ? "-" : (scr <= 15 ? `<span class="b-good">${scr}(极死)</span>` : (scr <= 24 ? `<span class="b-hi">${scr}(集中)</span>` : `<span class="b-warn">${scr}(偏散)</span>`));
  const botTxt = botSup == null ? "-" : (botSup >= 45 ? `<span class="b-good">${botSup}%(厚底峰)</span>` : (botSup >= 28 ? `${botSup}%(中)` : `<span class="b-warn">${botSup}%(弱)</span>`));
  const g60 = s.gain60 != null ? Number(s.gain60) : null;
  const g60Txt = g60 == null ? "-" : (g60 < 20 ? `<span class="b-good">${g60}%(低位)</span>` : (g60 >= 50 ? `<span class="b-warn">${g60}%(偏高)</span>` : `${g60}%(中位)`));

  const lossWarnHtml = isLoss
    ? `<div class="intel-alert">🚨 <b>基本面红灯：该股为业绩亏损股（PE&lt;0），技术分已自动扣 6 分并禁止进入「今日精选」！</b>买前请务必核查下方公告雷！</div>`
    : "";

  const emNoticeUrl = `https://data.eastmoney.com/notices/stock/${code}.html`;
  const cninfoUrl = `https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord=${code}`;
  const gubaUrl = `https://guba.eastmoney.com/list,${code}.html`;

  return `
    ${lossWarnHtml}
    <div class="cs-fresh-row">
      <button class="cs-fr-btn" onclick="refreshLiveQuotes(true)">🟢 现价 ${LAST_LIVE_TIME} · 刷新</button>
      <button class="cs-fr-btn ${techBtnCls}" onclick="closeChartModal();triggerCloudWatch('watch_only','正在重算监控池四图...')">${techBtnTxt}</button>
      <button class="cs-fr-btn ${lwBtnCls}" onclick="goFetchLaowang(['${esc(code)}'])">${lwBtnTxt}</button>
    </div>

    <div class="hero-box ${heroCls}">
      <div class="hero-top">
        <div class="hero-badge">${heroTitle}</div>
        <div class="hero-meta">总分 ${rankSc}${minTot > 0 ? " / 门槛" + minTot : ""} · 实时 ${LAST_LIVE_TIME}</div>
      </div>
      <div class="hero-tri">
        <div class="hero-tri-row"><b>【依据】</b>${heroBasis}</div>
        <div class="hero-tri-row"><b>【动作】</b>${heroAction}</div>
      </div>
    </div>

    ${buildPriceRulerHtml(s, pa)}
    ${actionCardHtml}

    <div class="intel-grid">
      <div class="ig-card">
        <div class="ig-t"><span>💰 老王真金底牌</span><span>${lwBadge}</span></div>
        <div class="ig-main">明盘 ${fmtWanOrYi(s.lw_mingpan)} ｜ 暗盘 ${fmtWanOrYi(s.lw_anpan)}</div>
        <div class="ig-sub">${lwShort}</div>
      </div>
      <div class="ig-card">
        <div class="ig-t"><span>🧱 筹码底峰 &amp; 位置</span><span>${s.lights ?? "-"} / 6 灯</span></div>
        <div class="ig-main">筹峰 ${scrTxt} ｜ 底峰托底 ${botTxt}</div>
        <div class="ig-sub">获利盘 <b>${s.winner ?? "-"}%</b> ｜ 60日涨幅 ${g60Txt}</div>
      </div>
      <div class="ig-card">
        <div class="ig-t"><span>🌡️ 独立超额 &amp; 抗跌</span><span>对标 ${esc(peerShort)}</span></div>
        <div class="ig-main">独超 <span class="${(alphaId||0)>=0?'b-good':'b-bad'}">${fmtSigned(alphaId, "%")}</span> ｜ 15日跌抗 <span class="${(downRes||0)>=0?'b-good':'b-bad'}">${fmtSigned(downRes, "%")}</span></div>
        <div class="ig-sub">分时均价 <b>${liveVwap > 0 ? liveVwap.toFixed(2) : "-"}</b>（${vwapHold ? "<span class='b-good'>站稳均线上</span>" : "<span class='b-bad'>压在均线下</span>"}）</div>
      </div>
      <div class="ig-card">
        <div class="ig-t"><span>🔬 蓄势与走势纯净度</span><span>滞后Beta ${s.beta20 ?? "-"}</span></div>
        <div class="ig-main">${vcpStateTxt}</div>
        <div class="ig-sub">${erStateTxt} ｜ 命中：${esc(s.hit_charts || "-")}</div>
      </div>
    </div>

    <details id="csFoldDetail" class="fold-box" ${foldWasOpen ? "open" : ""}>
      <summary><span>🕵️ 展开官方公告 5 秒排雷 &amp; 四图原文指令</span><span style="font-size:11px;color:#64748b;">点击展开/收起 ▾</span></summary>
      <div class="fold-body">
        <div style="margin-bottom:8px;">
          <b>图1主图：</b>${esc(s.c1_cmd || "-")}<br>
          <b>图2资金：</b>${esc(s.c2_bot || "-")}<br>
          <b>图4雷达：</b>${esc(s.c4_top || "-")}<br>
          <b>明日预案：</b>${esc(s.c4_bot || "-")}
        </div>
        <div style="padding-top:8px;border-top:1px dashed #24324a;">
          <div style="font-size:11.5px;color:#94a3b8;margin-bottom:4px;">下单前 5 秒直达扫雷（防昨晚突发减持/问询函/解禁）：</div>
          <div class="intel-bar">
            <a class="intel-btn" href="${emNoticeUrl}" target="_blank" rel="noopener">📄 东财最新公告</a>
            <a class="intel-btn" href="${cninfoUrl}" target="_blank" rel="noopener">🏛️ 巨潮官方公告</a>
            <a class="intel-btn" href="${gubaUrl}" target="_blank" rel="noopener">💬 股吧/F10排雷</a>
          </div>
        </div>
      </div>
    </details>
  `;
}

// ==================== 双模式弹窗（无闪屏 + 保持滚动与折叠态） ====================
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
  const foldEl = document.getElementById("csFoldDetail");
  const foldWasOpen = Boolean(foldEl && foldEl.open);

  const pct = Number(s.change_pct || 0);
  const pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const priceEl = document.getElementById("csLivePrice");
  if (priceEl) {
    priceEl.style.color = pctColor;
    priceEl.textContent = `${Number(s.price || 0).toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)`;
  }

  if (MODAL_TAB === "brief") {
    const bc = document.getElementById("csBriefContainer");
    if (bc) {
      bc.innerHTML = buildCockpitHtml(s, foldWasOpen);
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
  const topMark = s.buy_rank === 1 ? " 🥇精选1" : (s.buy_rank === 2 ? " 🥈精选2" : (s.buy_rank === 3 ? " 🥉精选3" : (s.dragon_rank ? ` 🚀强板${s.dragon_rank}` : (s.pool_type === "QUASI_BOARD" ? " ⚡准强板" : ""))));

  const headHtml = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(s.code)} ${esc(s.name)}${topMark} <span id="csLivePrice" style="color:${pctColor};margin-left:6px;">${Number(s.price||0).toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">${esc(s.v98_tag || "")} ｜ ${s.mv || "-"}亿 ｜ 图日 ${esc(s.tech_date || STATE.tech_date || "-")}</div>
      </div>
      <button class="cs-close" onclick="closeChartModal()">关闭 ✕</button>
    </div>
    <div class="m-tabs">
      <button class="m-tab ${tab === 'brief' ? 'active' : ''}" onclick="switchModalTab('brief')">🧠 3秒交易驾驶舱</button>
      <button class="m-tab ${tab === 'charts' ? 'active' : ''}" onclick="switchModalTab('charts')">📊 一主三副四联图</button>
    </div>
  `;

  if (tab === "brief") {
    disposeCharts();
    document.getElementById("chartSheet").innerHTML = headHtml + `<div id="csBriefContainer">${buildCockpitHtml(s, false)}</div>`;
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
      <div class="pane-txt" style="color:#ffd60a"><b>图1·V10.6融通主图：</b>${esc(s.c1_cmd || "-")}｜${esc(s.def_label || "明防")}${s.tom_def ?? "-"} / 明压${s.tom_res ?? "-"}(${esc(s.tom_res_name || "压")})</div>
      <div id="ch1" class="c-main"></div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ff8a80"><b>图2·真量资庄控：</b>${esc(s.c2_top || "-")}（筹峰${s.scr ?? "-"} · 底峰${s.bot_support ?? "-"}%）</div>
      <div id="ch2" class="c-sub"></div>
      <div class="pane-bot" style="color:#ffd60a">${esc(s.c2_bot || "-")}</div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ff8a80"><b>图3·六灯体检：</b>${esc(s.c3_top || "-")}</div>
      <div id="ch3" class="c-lights"></div>
      <div class="pane-bot" style="color:#ffd60a">${esc(s.c3_bot || "-")}</div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ffd60a"><b>图4·V10.6蓄势抗跌结构雷达：</b>${esc(s.c4_top || "-")} <span style="color:#c084fc;">[紫线=有符号ER · 金点=VCP压紧]</span></div>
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
  let buyCnt = 0, waitCnt = 0, kickCnt = 0, strictCnt = 0, manualCnt = 0, quasiCnt = 0, dragonCnt = 0, seedCnt = 0, focusCnt = 0, holdCnt = 0;
  const urgentAlarms = [];

  allRows.forEach(r => {
    if (r.lw_keep === true && (r.pool_type !== "QUASI_BOARD" || r.source === "manual" || isRowHold(r))) strictCnt++;
    if (r.source === "manual") manualCnt++;
    if (r.pool_type === "QUASI_BOARD") quasiCnt++;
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
    else if (isQuasiAction(r) && !isRowKick(r)) rowCls = "row-quasi";
    else if (sig.includes("🔥") || sig.includes("✅") || sig.includes("⚡")) rowCls = "row-green";
    else if (sig.includes("🟠")) rowCls = "row-orange";
    else if (sig.includes("🟡")) rowCls = "row-yellow";
    else if (sig.includes("⏳") || sig.includes("🔍") || sig.includes("⚠️") || sig.includes("🔔")) rowCls = "row-blue";
    else if (sig.includes("📌") || sig.includes("💼")) rowCls = "row-manual";
    else if (sig.includes("❌") || sig.includes("🚨")) rowCls = "row-red";

    const chg = Number(r.change_pct || 0);
    const chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    const srcTag = isRowHold(r) ? "💼持仓" : (r.source === "manual" ? "📌手动" : ("🤖" + String(r.added_date || "").slice(5)));
    const peerLabel = (r.peer_name || r.hy_name || "宽基").replace("(精准)", "");
    const alphaId = r.alpha_id != null ? r.alpha_id : r.alpha_hy;
    const peerSub = `${peerLabel}·独超${fmtSigned(alphaId, "%")}`;

    let rankBadge = "";
    if (r.buy_rank === 1) rankBadge = '<span class="top-pill">🥇精选1</span>';
    else if (r.buy_rank === 2) rankBadge = '<span class="top-pill">🥈精选2</span>';
    else if (r.buy_rank === 3) rankBadge = '<span class="top-pill">🥉精选3</span>';
    else if (r.dragon_rank >= 1 && r.dragon_rank <= 2) rankBadge = `<span class="dragon-pill">🚀强板${r.dragon_rank}</span>`;
    else if (r.pool_type === "QUASI_BOARD") rankBadge = '<span class="quasi-pill">⚡准强板</span>';

    let holdBadge = "";
    if (r._hold) {
      const hCls = r._hold.level === "danger" ? "danger" : (r._hold.level === "profit" ? "profit" : "");
      holdBadge = `<span class="hold-pill ${hCls}">${esc(r._hold.label)}</span>`;
    }
    const lossBadge = r.is_loss ? '<span class="loss-pill">亏-6</span>' : "";

    const pa = r._pa;
    const liveRR = (pa && pa.liveRR != null) ? pa.liveRR : (r.rr != null ? Number(r.rr) : null);
    const rrStyle = liveRR == null ? "" : (liveRR >= 1.4 ? "color:#15803d;font-weight:700;" : (liveRR < 0.85 ? "color:#dc2626;font-weight:700;" : "color:#b45309;font-weight:700;"));
    const minTot = Number(r.min_total_score || POOL_MIN_TOTAL_SCORE[r.pool_type] || 0);
    const rkSc = Number(r.rank_score ?? r.focus_score ?? 0);
    const scLowCls = (minTot > 0 && rkSc < minTot) ? " low" : "";
    const scoreCell = `<span class="score-pill${scLowCls}">${rkSc}</span><span class="sub">技${r.focus_score ?? 0}${minTot > 0 ? "/线" + minTot : ""}</span>`;
    const v98Cell = `<span class="tag">${esc(r.v98_tag || "-")}</span><span class="sub">${esc(peerSub)} · ${esc(srcTag)}</span>`;
    const priceCell = `<b>${Number(r.price || 0).toFixed(2)}</b><span class="sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</span>`;
    const turnCell = `${Number(r.hsl || 0).toFixed(1)}%<span class="sub" style="${rrStyle}">赔率 ${liveRR != null ? liveRR.toFixed(2) : "-"}</span>`;

    // 老王暗盘列 + 单票可点击时效复验标签
    const lwPart = parseTsParts(r.lw_ts);
    let lwAgeHtml = `<span class="lw-age warn" onclick="goFetchLaowang(['${esc(codeStr)}'])">⚡ 点我验资</span>`;
    if (r.lw_mingpan != null || r.lw_anpan != null) {
      if (r._lwExp) {
        lwAgeHtml = `<span class="lw-age exp" onclick="goFetchLaowang(['${esc(codeStr)}'])">⏳ ${r._lwAge >= 9999 ? "跨日过期" : "超" + r._lwAge + "分"}·复验</span>`;
      } else if (r._lwWarn) {
        lwAgeHtml = `<span class="lw-age warn" onclick="goFetchLaowang(['${esc(codeStr)}'])">⏳ ${lwPart ? lwPart.hmStr : ""}(${r._lwAge}分)·复验</span>`;
      } else {
        const ageTxt = (r._lwAge != null && getLiveTimeContext().isLive) ? `${r._lwAge}分前` : "新鲜";
        lwAgeHtml = `<span class="lw-age ok" onclick="goFetchLaowang(['${esc(codeStr)}'])">✓ ${lwPart ? lwPart.hmStr : ""} ${ageTxt}</span>`;
      }
    }

    const buyPair = (r.price_xi || r.price_bo) ? `吸 ${r.price_xi || "-"}<span class="sub">破 ${r.price_bo || "-"}</span>` : "-";
    const resNm = r.tom_res_name ? `(${r.tom_res_name})` : "";
    const sellPair = (r.price_sell || r.price_stop) ? `压 ${r.price_sell || "-"}${esc(resNm)}<span class="sub">止 ${r.price_stop || "-"}</span>` : "-";
    const paTitle = pa ? pa.tag : (r.c4_top || "-").slice(0, 20);
    const v10Metrics = `底峰${r.bot_support ?? "-"}% · ER${fmtSigned(r.er10)} · 跌抗${fmtSigned(r.down_res, "%")}`;
    const cmdCell = `<span style="font-weight:700;">${esc(paTitle)}</span><span class="sub">${esc(v10Metrics)}</span>`;
    const isChecked = SELECTED_CODES.has(codeStr) ? "checked" : "";
    const holdBtnCls = isRowHold(r) ? "btn-mini btn-hold has-pos" : "btn-mini btn-hold";

    return `<tr class="${rowCls}" data-code="${esc(codeStr)}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${isChecked} onchange="toggleRowSelect('${esc(codeStr)}', this.checked)">
          <div class="stk-link" onclick="openBriefModal('${esc(codeStr)}')">
            <span class="name">${esc(r.name)}${lossBadge}${rankBadge}${holdBadge}</span>
            <span class="code">${esc(codeStr)} · ${r.lights ?? "-"}灯</span>
          </div>
        </div>
      </td>
      <td>${scoreCell}</td>
      <td>${v98Cell}</td>
      <td>${priceCell}</td>
      <td>${turnCell}</td>
      <td>${fmtWanOrYi(r.lw_mingpan)}</td>
      <td>${fmtWanOrYi(r.lw_anpan)}<br>${lwAgeHtml}</td>
      <td><span class="badge">${esc(sig)}</span><span class="sub">${esc(r._hold ? r._hold.tip : (r.signal_tip || ""))}</span></td>
      <td style="text-align:left;">${cmdCell}</td>
      <td>${buyPair}</td>
      <td>${sellPair}</td>
      <td>
        <button class="btn-mini btn-brief" onclick="openBriefModal('${esc(codeStr)}')">🧠驾驶舱</button>
        <button class="btn-mini btn-chart" onclick="openFourCharts('${esc(codeStr)}')">📊四图</button>
        <button class="${holdBtnCls}" onclick="openHoldModal('${esc(codeStr)}')">💼持仓</button>
        <button class="btn-mini btn-del" onclick="openSingleDeleteModal('${esc(codeStr)}','${esc(r.name)}')">删</button>
      </td>
    </tr>`;
  });

  const emptyMap = {
    focus: "尚无满足「≥65分 + 非亏损 + 老王新鲜 + 实时风控合格」的今日精选（宁缺毋滥，可看「留池」或「偏高/过期/待验」）",
    hold: "尚未录入任何持仓股（在买入的股票行尾点「💼持仓」录入成本与回撤线，开启云端钉钉后台守护）",
    buy: "当前暂无【现价赔率+分数合格】的稳健可买票（准强板已独立隔离在「⚡ 准强板」标签页）",
    wait: "当前没有【偏高/过期/待验】股票",
    kick: "当前没有【淘汰/分低/待踢】股票",
    quasi: "当前没有符合「盘中+7.5%~9.6% 低位光头强阳且非冰点」的独立【准强板】（收盘后自动归零）",
    dragon: "当前监控池中没有通过严格共振与分数线的低位【龙头强板】",
    seed: "当前监控池中没有通过 45 分门槛的【底部潜伏】抗跌大底苗头",
    manual: "当前还没有手动添加的自选股（点上方「➕ 批量加股」添加）",
    strict: "当前无稳健留池标的（点「🎯 全天候选股」或「➕ 批量加股」）",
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
  document.getElementById("tCntQuasi").textContent = quasiCnt;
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
    `上证 ${shDisp}${z1000Disp} ｜ ${phaseTxt}${staleTag} ｜ 精准对标 ${STATE.hy_cover || "--"} ｜ ${STATE.lw_status || "待抓老王"}`;

  renderFreshnessBar();
  renderBreadthBar();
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
            r.lw_ts = todayCache[c].ts || "";
            keptToday++;
          } else {
            r.lw_mingpan = null;
            r.lw_anpan = null;
            r.lw_ts = "";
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
      const ztP = p.length > 47 ? parseFloat(p[47]) : 0;
      const ts = String(p[30] || "");
      const mmdd = ts.length >= 8 ? (ts.slice(4, 6) + "-" + ts.slice(6, 8)) : "";
      if (price > 0) {
        r.price = price;
        if (!isNaN(openP) && openP > 0) r.day_open = openP;
        if (!isNaN(highP) && highP > 0) r.day_high = highP;
        if (!isNaN(lowP) && lowP > 0) r.day_low = lowP;
        if (prev > 0) r.change_pct = (price - prev) / prev * 100;
        if (ztP > 0 && price >= ztP - 0.005 && Math.abs(price - highP) < 0.005) r.is_zt = true;
        else if (ztP > 0) r.is_zt = false;
        if (!isNaN(hsl)) r.hsl = hsl;
        if (!isNaN(amtWan) && amtWan > 0) {
          r.raw_amt_wan = amtWan;
          r.amt_wan = amtWan;
          if (!isNaN(vol) && vol > 0) {
            const liveVwap = (amtWan * 10000.0) / (vol * 100.0);
            if (liveVwap >= lowP * 0.99 && liveVwap <= highP * 1.01) {
              r.live_vwap = Math.round(liveVwap * 100) / 100;
              r.vwap_hold = (price >= liveVwap);
            }
          }
        }
        if (p[1]) r.name = p[1];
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
    LAST_LIVE_MS = Date.now();
    LAST_LIVE_TIME = getBjPartsNow().timeStr;
    recomputeAndSortAll();
    renderTable();
    updateOpenModalLiveDom();
    if (manual) showStatus(`✅ 实时风控与行情已强刷：已同步 ${updated} 只股票均价/上影/动态赔率（${LAST_LIVE_TIME}）`, false);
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
    renderFreshnessBar();
  }
}
function startLiveLoop() {
  if (LIVE_TIMER) clearInterval(LIVE_TIMER);
  LIVE_TIMER = setInterval(() => {
    if (AUTO_LIVE && !document.hidden) refreshLiveQuotes(false);
    else renderFreshnessBar();
  }, 15000);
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
  CLOUD_RUNNING_MODE = runMode;
  CLOUD_START_MS = Date.now();
  renderFreshnessBar();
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
      renderFreshnessBar();
      const runs = await ghReq(`actions/workflows/${wfId}/runs?per_page=1`);
      const run = (runs.workflow_runs || [])[0];
      if (!run) continue;
      if (new Date(run.created_at).getTime() < startTs - 15000) continue;
      const sec = Math.round((Date.now() - startTs) / 1000);
      if (run.status === "completed") {
        done = true;
        if (run.conclusion === "success") {
          USER_CHOSE_TAB = false;
          CLOUD_RUNNING_MODE = "";
          await syncLatestDataFromGh();
          showStatus(`✅ 云端 V10.6 引擎完成（耗时 ${sec} 秒），已自动同步至 ${getBjPartsNow().hmStr} 最新四图与全主板广度！`, false);
          isSuccess = true;
        } else {
          showStatus(`⚠️ 云端任务失败（${run.conclusion}），请查看 GitHub Actions 日志。`, "err");
        }
        break;
      } else {
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}｜完成后自动刷新页面）`, false);
      }
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后点「🔄 刷新四图(免遥控)」即可看到最新结果。", false);
    return isSuccess;
  } catch (e) {
    showStatus("❌ 遥控触发失败：" + esc(explainGhError(e)), "err");
    return false;
  } finally {
    CLOUD_RUNNING_MODE = "";
    renderFreshnessBar();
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
    return showStatus("🔔 当前为 9:25-9:29 集合竞价期（无连续波动），请等 9:30 开盘走稳（建议 9:35 后）再点「🎯 全天候选股」。", "warn");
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
  await triggerCloudWatch("screen_and_watch", "正在用 V10.6 引擎全主板扫描（15-500亿 · 算广度+准强板+分池门槛，约 75 秒）...", inputs);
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
    const today = getBjPartsNow().dateStr;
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


def load_prev_state(trade_date: str):
    """继承当日老王明暗盘(含时间戳)、全扫时间戳与全主板广度，跨日自动清零"""
    if not os.path.exists(DATA_OUT):
        return {}, "", None
    try:
        with open(DATA_OUT, "r", encoding="utf-8") as f:
            prev = json.load(f)
        prev_lw = {}
        lw_d = prev.get("lw_date") or prev.get("trade_date")
        if lw_d == trade_date:
            for r in prev.get("rows", []):
                code = str(r.get("code", "")).strip()
                mp = r.get("lw_mingpan")
                ap = r.get("lw_anpan")
                lw_ts = str(r.get("lw_ts") or "").strip()
                if code and (mp not in (None, "") or ap not in (None, "")):
                    prev_lw[code] = (mp, ap, lw_ts)

        prev_scan_ts = ""
        prev_breadth = None
        if prev.get("trade_date") == trade_date:
            prev_scan_ts = str(prev.get("scan_ts") or "").strip()
            mb = prev.get("market_breadth")
            if isinstance(mb, dict) and mb.get("total"):
                prev_breadth = mb
        return prev_lw, prev_scan_ts, prev_breadth
    except Exception:
        return {}, "", None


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
    if pt in ("DRAGON_BOARD", "QUASI_BOARD", "BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED", "DIAG"):
        return pt
    if pt == "DI":
        return "BOTTOM_SEED"
    if pt == "ACTIVE":
        hw = str(res.get("hit_word") or "")
        if hw == "准强板":
            return "QUASI_BOARD"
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
        "QUASI_BOARD": "V10准强板",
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


def is_quasi_action(row) -> bool:
    return (row.get("pool_type") == "QUASI_BOARD") or ("准强板" in str(row.get("signal") or ""))


def is_dragon_action(row) -> bool:
    return "🚀" in str(row.get("signal") or "")


def is_buyable_action(row) -> bool:
    s = str(row.get("signal") or "")
    if is_dragon_action(row) or is_quasi_action(row):
        return False
    if any(k in s for k in ("🟡", "🟠", "⏳", "❌", "⚠️", "🚨", "🛑", "📌", "💼")):
        return False
    return any(k in s for k in ("🔥", "✅", "⚡"))


def is_seed_action(row) -> bool:
    return "🟡" in str(row.get("signal") or "")


def tier_group_py(row) -> int:
    s = str(row.get("signal") or "")
    if is_buyable_action(row) or is_dragon_action(row):
        return 7
    if is_quasi_action(row) and ("❌" not in s) and ("⏳" not in s) and ("⚠️" not in s):
        return 6
    if "🟠" in s:
        return 5
    if is_seed_action(row):
        return 4
    if any(k in s for k in ("⏳", "🔍", "⚠️", "🔔", "🚨")):
        return 3
    if ("📌" in s) or ("💼" in s):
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
    print(f"✅ 已静默生成 V10.6 实时风控驾驶舱 {HTML_OUT}、{DATA_OUT} 与轻量分离包 {CHARTS_OUT}（选股不发钉钉）", flush=True)


def main():
    now_bj = v98.get_bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")
    now_full_ts = now_bj.strftime("%Y-%m-%d %H:%M:%S")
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
    prev_lw, scan_ts, market_breadth = load_prev_state(trade_date)

    pool = load_pool()
    precomputed = {}

    do_screen = (RUN_MODE == "screen_and_watch") or (EVENT_NAME == "schedule")
    if do_screen:
        active_list, di_list, stat = v98.run_full_screener(
            idx_map, stock_to_hy, is_live_intraday, from_open
        )
        if stat.get("market_breadth"):
            market_breadth = stat["market_breadth"]
        if stat.get("scan_ts"):
            scan_ts = stat["scan_ts"]
        if stat.get("auction_skip"):
            print("9:25-9:29集合竞价跳过全市场扫股（保留原池，已执行持仓低开核按体检）", flush=True)
        else:
            # 稳健池与准强板分别限额入池，防止准强板挤占低风险好票名额
            steady_active = [x for x in active_list if x.get("pool") != "QUASI_BOARD"]
            quasi_active = [x for x in active_list if x.get("pool") == "QUASI_BOARD"]
            picked = steady_active[:12] + quasi_active[:5] + di_list[:6]
            for s in picked:
                precomputed[s["code"]] = s
            pool = merge_screener_into_pool(pool, picked, trade_date, clear_old_auto=CLEAR_OLD_AUTO)
            print(
                f"V10.6全天候选股完成：稳健/强板 {len(steady_active)} 只(入池{min(12, len(steady_active))}) / 准强板 {len(quasi_active)} 只(入池{min(5, len(quasi_active))}) / 抗跌大底 {len(di_list)} 只(入池{min(6, len(di_list))})",
                flush=True,
            )

    if ocr_info:
        print(f"截图识股新入池：{'、'.join(ocr_info.get('added', [])) or '无'}", flush=True)

    if not pool:
        render_outputs({
            "update_time": now_str,
            "trade_date": trade_date,
            "tech_date": trade_date,
            "tech_ts": now_full_ts,
            "scan_ts": scan_ts,
            "lw_date": trade_date,
            "time_phase": time_phase,
            "vol_ratio": round(float(vol_ratio), 4),
            "sh_close": f"{idx_info['close']:.2f}",
            "sh_pct": f"{idx_info['pct']:+.2f}",
            "env": env_txt,
            "market_breadth": market_breadth,
            "data_src": idx_info["src"],
            "hy_cover": "0/0",
            "lw_status": "空池",
            "rows": [],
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
        print(f"使用 V10.6 core_v98 计算池内 {len(need_calc)} 只股票四联图...", flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [
                ex.submit(
                    v98.analyze_stock_v98, q, idx_map, stock_to_hy,
                    is_live_intraday, from_open, True, None, market_breadth
                )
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

        is_holding = hold_cost_val is not None
        is_manual = (item.get("source") == "manual") or is_holding
        lw_mp, lw_ap, lw_ts = prev_lw.get(code, (None, None, ""))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
        mp_w = parse_lw_to_wan(lw_mp)
        ap_w = parse_lw_to_wan(lw_ap)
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
            is_loss = bool(res.get("is_loss", False))
            r_tech_date = res.get("tech_date") or trade_date
            r_tech_ts = res.get("tech_ts") or now_full_ts
            r_tech_close = res.get("tech_close") if res.get("tech_close") is not None else res.get("close")

            sig, sig_tip, lw_keep, final_pos = v98.combine_v98_and_laowang(
                pt, hit_word, hit_cnt, lights, pos_pct, has_risk, blocked_reason,
                mp_w, ap_w, is_manual=is_manual, raw_amt_wan=raw_amt_wan,
                time_phase=r_phase, vol_ratio=r_ratio, vwap_hold=vwap_hold,
                is_stale_tech=False, is_intraday_broken=False,
                focus_score=focus_sc, lw_ts=lw_ts, is_loss=is_loss,
                market_breadth=market_breadth, is_holding=is_holding, now_bj=now_bj,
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
                "tech_ts": r_tech_ts,
                "tech_close": r_tech_close,
                "day_open": day_open_val,
                "day_high": day_high_val,
                "day_low": day_low_val,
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
                "is_quasi_board": bool(res.get("is_quasi_board", pt == "QUASI_BOARD")),
                "is_loss": is_loss,
                "data_src": res.get("data_src", data_src_label),
                "time_phase": r_phase,
                "vol_ratio": r_ratio,
                "vwap": res.get("vwap"),
                "live_vwap": res.get("vwap"),
                "vwap_hold": vwap_hold,
                "focus_score": focus_sc,
                "min_tech_score": int(res.get("min_tech_score") or 0),
                "min_total_score": int(res.get("min_total_score") or v98.POOL_MIN_TOTAL_SCORE.get(pt, 0)),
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
                "bot_support": res.get("bot_support"),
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
                "today_res": res.get("today_res"),
                "tom_def": res.get("tom_def"),
                "def_label": res.get("def_label", "明防"),
                "tom_res": res.get("tom_res"),
                "tom_res_name": res.get("tom_res_name", "压"),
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
                "lw_ts": lw_ts,
                "signal": sig,
                "signal_tip": sig_tip,
                "lw_keep": lw_keep,
            })
        else:
            chg = ((rt["close"] - rt["prev_close"]) / rt["prev_close"] * 100.0) if rt["prev_close"] > 0 else 0.0
            fb_sig = ("💼 持仓守护·数据不足" if is_holding else "📌 自选保留·数据不足") if is_manual else "❌ 踢出·未过验证"
            fb_tip = "持仓/自选不自动踢｜K线不足60日或非主板" if is_manual else "K线不足60日或非主板"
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
                "tech_ts": now_full_ts,
                "tech_close": round(rt["close"], 2),
                "day_open": day_open_val,
                "day_high": day_high_val,
                "day_low": day_low_val,
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": "DIAG",
                "v98_tag": "次新/非主板",
                "hit_cnt": 0, "hit_word": "", "hit_charts": "基础行情",
                "hy_name": "缺失", "peer_name": "缺失", "hy_ok": False, "hy_is_proxy": False,
                "is_zt": False, "is_quasi_board": False, "is_loss": bool(rt.get("is_loss", False)),
                "data_src": "基础快照",
                "time_phase": time_phase, "vol_ratio": vol_ratio,
                "vwap": round(rt["close"], 2), "live_vwap": round(rt["close"], 2), "vwap_hold": True,
                "focus_score": 0, "min_tech_score": 0, "min_total_score": 0, "rank_score": 0, "buy_rank": 0, "dragon_rank": 0,
                "mv": round(rt["float_mv"], 0),
                "price": round(rt["close"], 2),
                "change_pct": round(chg, 2),
                "hsl": round(rt["turnover"], 1),
                "raw_amt_wan": raw_amt, "amt_wan": raw_amt,
                "winner": None, "scr": None, "bot_support": None, "lights": 0, "rr": None,
                "alpha_id": None, "down_res": None, "beta20": None,
                "vcr": None, "er10": None, "vcp_coil": False, "vcp_tight": False, "vol_dry": False,
                "alpha_hy": None, "rs_pan": None, "rs_hy": None, "gain60": None,
                "status_code": 0, "pos_pct": 0, "final_pos": 0,
                "price_xi": 0, "price_bo": 0, "price_sell": 0, "price_stop": 0,
                "today_res": 0, "tom_def": None, "def_label": "明防", "tom_res": None, "tom_res_name": "压",
                "c1_cmd": "K线不足60日或非主板", "c2_top": "-", "c2_bot": "-",
                "c3_top": "-", "c3_bot": "-", "c4_top": "今天不买｜数据不足", "c4_bot": "-",
                "has_fatal_risk": False, "blocked_reason": "K线不足60日或非主板",
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap, "lw_ts": lw_ts,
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

    # 今日精选硬门槛：总分 >= 65 + 非亏损 + 老王未过期 + 稳健可买/龙头强板（准强板物理隔离）
    b_rank, d_rank = 1, 1
    for r in rows:
        lw_age = v98.calc_trading_minutes_between(r.get("lw_ts"), now_bj=now_bj) if r.get("lw_ts") else None
        lw_exp = bool(
            lw_age is not None and (
                lw_age >= 9999 or (is_live_intraday and lw_age >= v98.LW_EXPIRE_TRADE_MINS)
            )
        )
        feat_ok = (int(r.get("rank_score") or 0) >= v98.FEATURED_MIN_SCORE) and (not r.get("is_loss")) and (not lw_exp)
        if not feat_ok:
            continue
        if is_buyable_action(r) and b_rank <= 3:
            r["buy_rank"] = b_rank
            b_rank += 1
        elif is_dragon_action(r) and d_rank <= 2:
            r["dragon_rank"] = d_rank
            d_rank += 1

    state_obj = {
        "update_time": now_str,
        "trade_date": trade_date,
        "tech_date": trade_date,
        "tech_ts": now_full_ts,
        "scan_ts": scan_ts,
        "lw_date": trade_date,
        "time_phase": time_phase,
        "vol_ratio": round(float(vol_ratio), 4),
        "sh_close": f"{idx_info['close']:.2f}",
        "sh_pct": f"{idx_info['pct']:+.2f}",
        "env": env_txt,
        "market_breadth": market_breadth,
        "data_src": data_src_label,
        "hy_cover": f"{peer_ok_cnt}/{len(rows)}",
        "lw_status": f"老王 {lw_kept}/{len(rows)}" if lw_kept > 0 else "待抓老王",
        "rows": rows,
    }
    render_outputs(state_obj, charts_map)


if __name__ == "__main__":
    main()